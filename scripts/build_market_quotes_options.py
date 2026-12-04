#!/usr/bin/env python3
"""Quotes and listed-option observations for the watch universe (LINE stock lookup and options queries)."""
from __future__ import annotations
import argparse, json, math, os, re, sys, threading, time, urllib.parse, urllib.request
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable, Iterable
import nasdaq_open, option_delta_model as delta_math, option_delta_side_model as side_math
import option_historical_volatility as history_vol, option_recommendation_rules as rules, options_carry_forward as carry_forward, options_core as core

ROOT = Path(__file__).resolve().parents[1]
OUTPUT, BROAD = ROOT / "data/cache/market_quotes_options.json", ROOT / "data/cache/options_universe.json"
V3, LAYERS, ADR_MAP, TOP20 = ROOT / "data/cache/bottleneck_top20_v3.json", ROOT / "config/bottleneck-layers-v3.json", ROOT / "config/option-adr-map-v1.json", ROOT / "data/cache/top20-lkg"
NORDIC_SEARCH, NORDIC_CHAIN = "https://api.nasdaq.com/api/nordic/search?searchText={symbol}", "https://api.nasdaq.com/api/nordic/instruments/{orderbook}/option-chain"
US_SCREENER, STOCKHOLM_LARGE_CAP = "https://api.nasdaq.com/api/screener/stocks?tableonly=true&download=true", "https://api.nasdaq.com/api/nordic/screener/shares?category=MAIN_MARKET&tableonly=false&market=STO&segment=LARGE_CAP"
NASDAQ_US_CHAIN = "https://api.nasdaq.com/api/quote/{symbol}/option-chain?assetclass=stocks&limit=5000&fromdate={start}&todate={end}&excode=oprac&callput=callput&money=all&type=all"
ALPHA_VANTAGE_QUOTE, ALPHA_VANTAGE_DAILY_BUDGET, ALPHA_VANTAGE_BUDGET, ALPHA_VANTAGE_KEY_FILE = "https://www.alphavantage.co/query?function=GLOBAL_QUOTE&symbol={symbol}", 20, ROOT / "data/cache/alphavantage-budget.json", "alphavantage-key.local.txt"
US_LARGEST, BROAD_MAX_AGE_HOURS, BROAD_MAX_STALE_DAYS, WORKERS = 200, 24, 7, 4
COLLECTION_DEADLINE_SECONDS, DISCOVERY_SHARE, REQUEST_TIMEOUT_SECONDS, MIN_COMPLETED_SHARE = 20 * 60, 0.25, 20, 0.5
_DEADLINE, _LOCAL, _CARRY, _BUDGET_LOCK = [math.inf], threading.local(), [None], threading.Lock()
CYCLES = {"weekly": rules.WEEKLY_DTE_BUCKET, "monthly": rules.MONTHLY_DTE_BUCKET}
MAX_HIGH_STRIKE_DELTA, BALANCED_DELTA, BALANCED_MONEYNESS, MIDDLE_DELTA, MIDDLE_MONEYNESS, TICK = 0.20, 0.30, 1.05, rules.MIDDLE_DELTA, rules.MIDDLE_MONEYNESS, 0.01
_BASE_OPT = {"instrument_kind": "equity_option", "publication_scope": "public_line_quote"}
YAHOO_OPTION_IDENTITY = {"provider_id": "yahoo_finance_option_chain", "jurisdiction": "US", "venue": "US_LISTED_OPTIONS", **_BASE_OPT}
NORDIC_OPTION_IDENTITY = {"provider_id": "nasdaq_nordic_option_chain", "jurisdiction": "SE", "venue": "NASDAQ_STOCKHOLM_OPTIONS", **_BASE_OPT}
NASDAQ_US_OPTION_IDENTITY = {"provider_id": "nasdaq_public_option_chain", "jurisdiction": "US", "venue": "US_LISTED_OPTIONS", **_BASE_OPT}
YAHOO_RIGHTS_LABEL = NORDIC_RIGHTS_LABEL = NASDAQ_US_RIGHTS_LABEL = "operator_accepted_unlicensed"
NASDAQ_US_MAX_ASOF_AGE_DAYS, NASDAQ_US_STALE_TEXT = 4, "Nasdaq 報價日期過舊或無法確認"
_ASOF_RE = re.compile(r"\bAS OF\s+([A-Za-z]{3,9})\.?\s+(\d{1,2}),?\s+(\d{4})(?=[\s)]|$)", re.I)
_ASOF_MONTHS = {n: num for num, names in enumerate((("JAN", "JANUARY"), ("FEB", "FEBRUARY"), ("MAR", "MARCH"), ("APR", "APRIL"), ("MAY",), ("JUN", "JUNE"), ("JUL", "JULY"), ("AUG", "AUGUST"), ("SEP", "SEPT", "SEPTEMBER"), ("OCT", "OCTOBER"), ("NOV", "NOVEMBER"), ("DEC", "DECEMBER")), 1) for n in names}
OPTION_TWO_SIDED_COVERAGE_RATIO_NUMERATOR, OPTION_TWO_SIDED_COVERAGE_RATIO_DENOMINATOR = 1, 10
OPTION_TWO_SIDED_COVERAGE_THRESHOLD = OPTION_TWO_SIDED_COVERAGE_RATIO_NUMERATOR / OPTION_TWO_SIDED_COVERAGE_RATIO_DENOMINATOR
SEK, _NO_SEARCH, _ABSENT, NORDIC_SOURCE, NORDIC_BLANK_CURRENCY = "SEK", object(), object(), "Nasdaq Nordic option chain (exchange public web API, delayed)", "BLANK_FOLLOWS_UNDERLYING"
_NORDIC_PUT_NAME = re.compile(r"^([A-Z0-9]{1,12}) ([0-3][0-9])([A-Z]{3})([0-9]{2}) ([0-9]{1,6}(?:\.[0-9]{1,4})?)P$")
_NORDIC_CALL_NAME = re.compile(r"^([A-Z0-9]{1,12}) ([0-3][0-9])([A-Z]{3})([0-9]{2}) ([0-9]{1,6}(?:\.[0-9]{1,4})?)C$")
_MONTH_NUMBER = {n: i for i, n in enumerate(("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"), 1)}
_CANONICAL_DECIMAL, _MAX_DECIMAL_TEXT, _HUNDRED = re.compile(r"(?:0|[1-9][0-9]*)(?:\.[0-9]+)?"), 32, Decimal(100)
_CALL_MONTH_LETTERS, _PUT_MONTH_LETTERS, _SUPPORTED_WEEKLY_TAG = "ABCDEFGHIJKL", "MNOPQRSTUVWX", "Y"
_STRIKE_TEXT = r"(?:0|[1-9][0-9]{0,5})(?:\.[0-9]{1,4})?"
_NORDIC_STRIKE_FIELD = re.compile(r"(?:" + _STRIKE_TEXT + r"|[1-9][0-9]{0,2},[0-9]{3}\.[0-9]{1,4})")
_NATIVE_SYMBOL_SUFFIX = re.compile(r"([0-9])([A-L])(?:([0-9]{2})" + _SUPPORTED_WEEKLY_TAG + r")?(" + _STRIKE_TEXT + r")")
_NATIVE_PUT_SUFFIX = re.compile(r"([0-9])([M-X])(?:([0-9]{2})" + _SUPPORTED_WEEKLY_TAG + r")?(" + _STRIKE_TEXT + r")")
_is_finite_positive, _is_two_sided, _cent_exact = core.is_positive, core.is_two_sided, core.cent_exact
utc_now, iso, _nasdaq_open = core.utc_now, core.iso_utc, nasdaq_open.open_nasdaq
_int, _float = core.parse_int, (lambda v: core.parse_float(v, strip_commas=True))
_sell_limit, _buy_limit = (lambda b, a: core.quote_limit_price(b, a, buy=False)), (lambda b, a: core.quote_limit_price(b, a, buy=True))
_diag = lambda text: text if len(text) <= 180 else text[:180]
_nearest = lambda rows, target: min(rows, key=lambda r: (abs(r["delta_exact"] - target), r["strike"]))
_in_band = lambda row, band: row.get("delta_exact") is not None and band[0] - 1e-12 <= row["delta_exact"] <= band[1] + 1e-12
_valid_model_tick = lambda row, spot, dte, put=False, buy=False: row.get("delta_basis") != "HISTORICAL_VOL" or side_math.limit_from_computed(row, spot, dte, put=put, buy=buy) is not None
_leg = lambda row, limit: {"strike": row["strike"], "bid": row["bid"], "ask": row["ask"], "limit_price": limit, "delta": row.get("delta"), "delta_basis": row.get("delta_basis")}
_leg_limit = lambda row, spot, dte, *, put, buy: lm if (lm := side_math.limit_from_computed(row, spot, dte, put=put, buy=buy)) is not None else (_buy_limit if buy else _sell_limit)(row["bid"], row["ask"])
_market_cap = lambda row: _float(row.get("marketCap")) or 0.0
_is_actual_date = lambda text: core.iso_date(text) is not None and core.iso_date(text).isoformat() == text
_standard_yahoo_us_contract = lambda row: isinstance(s := getattr(row, "contractSize", None), str) and isinstance(c := getattr(row, "currency", None), str) and s == "REGULAR" and c == "USD"
is_venue_coverage_depleted = lambda r, h: r > 0 and h * OPTION_TWO_SIDED_COVERAGE_RATIO_DENOMINATOR < r * OPTION_TWO_SIDED_COVERAGE_RATIO_NUMERATOR
_ranking_rows = lambda rows, spot, *, put, cent_exact_only=True: [r for r in rows if _is_finite_positive(r.get("strike")) and (r["strike"] < spot if put else r["strike"] > spot) and _is_two_sided(r.get("bid"), r.get("ask")) and (not cent_exact_only or _cent_exact(r["strike"]))]
http_json = lambda url: json.loads(_http_bytes(url).decode("utf-8"))
cached_universe = lambda now, path=None: _read_broad(path or BROAD, now) or {"us": [], "sweden": {}}
covered_call_suggestions = lambda rows, spot, dte, *, cent_exact_only=True, model=None: covered_call_tiers(rows, spot, dte, cent_exact_only=cent_exact_only, model=model)[0]

class CyclesResult(dict):
    def __init__(self, *args, health: list[dict[str, Any]] | None = None, **kwargs):
        super().__init__(*args, **kwargs); self.health: list[dict[str, Any]] = list(health or [])

class Observation(tuple):
    def __new__(cls, quote: dict[str, Any], symbol: str, cycles: dict[str, Any], health: list[dict[str, Any]] | None = None):
        return super().__new__(cls, (quote, symbol, cycles))
    def __init__(self, quote: dict[str, Any], symbol: str, cycles: dict[str, Any], health: list[dict[str, Any]] | None = None):
        self.quote, self.symbol, self.cycles = quote, symbol, cycles
        self.health: list[dict[str, Any]] = list(health if health is not None else getattr(cycles, "health", []))

def _request_until() -> float:
    now = time.monotonic(); until = min(now + REQUEST_TIMEOUT_SECONDS, getattr(_LOCAL, "deadline", _DEADLINE[0]))
    core.req(until > now, "COLLECTION_DEADLINE", TimeoutError); return until

def _http_bytes(url: str, *, max_bytes: int | None = None, opener: Callable[..., Any] | None = None) -> bytes:
    req_obj, until = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (InvestorIntelligence public observation)"}), _request_until()
    opener = opener or (_nasdaq_open if urllib.parse.urlsplit(url).hostname == "api.nasdaq.com" else urllib.request.urlopen)
    with opener(req_obj, timeout=until - time.monotonic()) as resp:  # noqa: S310
        body = bytearray()
        while chunk := resp.read(65536):
            body += chunk; core.req(max_bytes is None or len(body) <= max_bytes, "PUBLIC_RESPONSE_SIZE_LIMIT"); core.req(time.monotonic() <= until, "RESPONSE_BODY_DEADLINE", TimeoutError)
        return bytes(body)

class _HistoryRedirectDenied(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl): raise ValueError("PRICE_HISTORY_REDIRECT_DENIED")

def load_historical_volatility(symbol: str, currency: str, stamp: str) -> dict[str, Any] | None:
    if currency not in ("USD", "SEK") or not re.fullmatch(r"[A-Z0-9][A-Z0-9.\-]{0,31}", symbol) or ".." in symbol: return None
    try:
        cap, src, root = rules.exchange_date(rules.parse_utc_instant(stamp), "STOCKHOLM" if currency == "SEK" else "US"), f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}", ROOT / "data" / "cache"
        for folder in (root / "yahoo/chart", root / "v3/yahoo/chart"):
            for fn in (symbol, symbol + ".json"):
                path = folder / fn
                try:
                    if any(p.is_symlink() or (hasattr(p, "is_junction") and p.is_junction()) for p in (path, *path.parents)): continue
                    if path.is_file() and path.stat().st_size <= 8 * 1024 * 1024 and (val := history_vol.from_yahoo_chart(path.read_bytes(), symbol, currency, cap, src)) is not None: return val
                except OSError: continue
        end = int(datetime(cap.year, cap.month, cap.day, tzinfo=timezone.utc).timestamp())
        url = f"{src}?period1={end - 120 * 86400}&period2={end}&interval=1d&events=div%2Csplits&includeAdjustedClose=true"
        return history_vol.from_yahoo_chart(_http_bytes(url, max_bytes=8 * 1024 * 1024, opener=urllib.request.build_opener(urllib.request.ProxyHandler({}), _HistoryRedirectDenied()).open), symbol, currency, cap, url)
    except (OSError, ValueError, TypeError, OverflowError, TimeoutError): return None

def _checked_history(value: Any, ticker: str, currency: str, stamp: str) -> dict[str, Any] | None:
    try: return None if value is None else (value if history_vol.valid_historical_volatility(value, ticker, currency, rules.exchange_date(rules.parse_utc_instant(stamp), "STOCKHOLM" if currency == "SEK" else "US")) else None)
    except (TypeError, ValueError): return None

def universe() -> list[str]:
    symbols: list[str] = []
    try: doc = json.loads(V3.read_text("utf-8")); symbols += [r["symbol"] for r in doc["top"]] + [r["symbol"] for r in doc.get("watch", [])]
    except (OSError, ValueError, KeyError): pass
    try:
        import active_pool
        symbols += [r["symbol"] for layer in active_pool.layers_doc(ROOT, LAYERS)["layers"] for r in layer["capturers"]]
        symbols += [s for s in active_pool.symbols(ROOT, LAYERS) if "." not in s]
        symbols += [s for s in sorted(active_pool.evicted(ROOT, date.today())) if "." not in s][:20]
    except (OSError, ValueError, KeyError): pass
    try:
        import top20_carry_forward
        if newest := top20_carry_forward.newest_lkg(TOP20): symbols += [r["ticker"] for r in json.loads(json.loads(newest.read_text("utf-8"))["payloads"]["top20_json"])]
    except (OSError, ValueError, KeyError, IndexError): pass
    try: symbols += [r["adr"] for r in json.loads(ADR_MAP.read_text("utf-8"))["listings"].values()]
    except (OSError, ValueError, KeyError, TypeError): pass
    return list(dict.fromkeys(str(s).upper() for s in symbols))

def _has_listed_options(orderbook: str) -> bool | None:
    try: return any(r.get("assetClass") == "OPTIONS" for r in (((http_json(NORDIC_CHAIN.format(orderbook=orderbook)).get("data") or {}).get("instrumentListing") or {}).get("rows") or []))
    except Exception: return None

def build_broad(now: datetime) -> dict[str, Any]:
    us = [str(r["symbol"]).strip().upper().replace("/", "-") for r in sorted((r for r in http_json(US_SCREENER)["data"]["rows"] if _market_cap(r) > 0), key=_market_cap, reverse=True)[:US_LARGEST]]
    shares = [r for r in http_json(STOCKHOLM_LARGE_CAP)["data"]["instrumentListing"]["rows"] if r.get("assetClass") == "SHARES" and r.get("currency") == "SEK" and r.get("orderbookId")]
    checked = collect([r["orderbookId"] for r in shares], _has_listed_options, getattr(_LOCAL, "deadline", _DEADLINE[0]))
    listed = [checked.get(r["orderbookId"]) for r in shares]; core.req(sum(1 for ok in listed if ok is None) * 10 <= len(shares), "BROAD_OPTION_CHECK_FAILED")
    sweden = {str(r["symbol"]).strip().upper().replace(" ", "-") + ".ST": r["orderbookId"] for r, ok in zip(shares, listed) if ok}
    core.req(len(us) >= US_LARGEST // 2 and sweden, "BROAD_UNIVERSE_TOO_SMALL")
    return {"schema": "v213-options-universe-v1", "generated_at": iso(now), "us": us, "sweden": sweden, "sources": [US_SCREENER, STOCKHOLM_LARGE_CAP, NORDIC_CHAIN]}

def _read_broad(path: Path, now: datetime, *, max_hours: float | None = None) -> dict[str, Any] | None:
    try:
        c = json.loads(path.read_text("utf-8")); age = now - datetime.strptime(c["generated_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        if c.get("schema") == "v213-options-universe-v1" and isinstance(c.get("us"), list) and isinstance(c.get("sweden"), dict) and age.days < BROAD_MAX_STALE_DAYS and (max_hours is None or (c["us"] and c["sweden"] and age.total_seconds() < max_hours * 3600)): return c
    except (OSError, ValueError, KeyError, TypeError): pass
    return None

def broad_universe(now: datetime, path: Path | None = None) -> dict[str, Any]:
    path = path or BROAD
    if fresh := _read_broad(path, now, max_hours=BROAD_MAX_AGE_HOURS): return fresh
    cached = c if (c := _read_broad(path, now)) and c.get("us") and c.get("sweden") else None
    try: doc = build_broad(now)
    except Exception: return cached or {"us": [], "sweden": {}}
    try: core.atomic_write_json(path, doc, ensure_ascii=False)
    except OSError: pass
    return doc

def _quote_value(value: Any, parser: Callable[[Any], float | None] = _float) -> Any:
    if value is None or (isinstance(value, str) and value.strip() in ("", "-", "--", "N/A")): return None
    return value if (parsed := parser(value)) is None else (None if parsed == 0 else parsed)

def _prepare_side(rows: list[dict[str, Any]], spot: float, dte: int, *, put: bool = False, buy: bool = False, band: tuple[float, float] | None = None,
                  model: dict[str, Any] | None = None, prepared: list[dict[str, Any]] | None = None, cent_exact_only: bool = True, need_reason: bool = False):
    if prepared is not None: usable, reason = prepared, None
    elif model is not None: raise ValueError("STAGE1F_PRODUCER_LEGACY_COMMON_SIGMA_MODEL_REJECTED")
    else: res = side_math.calculate_side(rows, spot, dte, None, put=put, cent_exact_only=cent_exact_only); usable, reason = res["computed"], res["reason"]
    if band is not None: usable = [r for r in usable if _in_band(r, band)]
    usable = [r for r in usable if _valid_model_tick(r, spot, dte, put=put, buy=buy)]
    return (usable, reason) if need_reason else usable

def _suggestion(role: str, row: dict[str, Any], spot: float, dte: int) -> dict[str, Any]:
    days, bid, ask = rules.effective_days(dte), row["bid"], row["ask"]
    mid, limit = ((bid + ask) / 2 if ask is not None else None), _leg_limit(row, spot, dte, put=False, buy=False); py = limit / spot
    return {"role": role, "strike": row["strike"], "bid": bid, "ask": ask, "mid": mid, "limit_price": limit, "premium_per_contract": round(limit * 100, 2),
            "period_yield": round(py, 6), "annualized_yield": round(py * 365 / days, 6), "upside_to_strike": round(row["strike"] / spot - 1, 6),
            "delta": row.get("delta"), "delta_basis": row.get("delta_basis"), "iv": row.get("iv") or None, "oi": row.get("oi"), "volume": row.get("volume"),
            "spread_pct": round((ask - bid) / mid, 4) if mid is not None else None}

def covered_call_tiers(rows: list[dict[str, Any]], spot: float, dte: int, *, cent_exact_only: bool = True,
                       model: dict[str, Any] | None = None, prepared: list[dict[str, Any]] | None = None) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    if dte < 0: return [], None
    usable = _prepare_side(rows, spot, dte, put=False, model=model, prepared=prepared, cent_exact_only=cent_exact_only)
    if not usable or not (high := [r for r in usable if r.get("delta_exact") is not None and r["delta_exact"] <= MAX_HIGH_STRIKE_DELTA]): return [], None
    days, first = rules.effective_days(dte), max(high, key=lambda r: r["strike"]); suggestions, middle = [_suggestion("HIGH_STRIKE", first, spot, dte)], None
    if lower := [r for r in usable if r["strike"] < first["strike"] and r["bid"] / spot * 365 / days > first["bid"] / spot * 365 / days]:
        second = min(lower, key=lambda r: abs(r["delta_exact"] - BALANCED_DELTA)); suggestions.append(_suggestion("BALANCED", second, spot, dte))
        if (between := rules.pick_middle(lower, first["strike"], second["strike"], spot)) is not None: middle = _suggestion("MIDDLE", between, spot, dte)
    return suggestions, middle

def _leg_quote_unavailable(rows: list[dict[str, Any]], spot: float, *, put: bool, buy: bool = False, cent_exact_only: bool = True) -> str | None:
    side = "賣權" if put else "買權"
    if not rows: return f"本次回應無該到期的{side}報價"
    if not (otm := [r for r in rows if _is_finite_positive(r.get("strike")) and (r["strike"] < spot if put else r["strike"] > spot)]): return f"所選到期無有效履約價的價外{side}"
    if not (exact := [r for r in otm if not cent_exact_only or _cent_exact(r["strike"])]): return f"所選到期價外{side}履約價含超過兩位小數，顯示無法如實呈現；不提供建議"
    if not any(_is_two_sided(r.get("bid"), r.get("ask")) for r in exact) and any((_is_finite_positive(r.get("bid")) and r.get("ask") in (None, 0)) or (_is_finite_positive(r.get("ask")) and r.get("bid") in (None, 0)) for r in exact):
        return f"所選到期價外{side}僅有單邊報價，缺少買賣報價 IV 區間；不提供建議"
    if not (executable := [r for r in exact if _is_finite_positive(r.get("ask" if buy else "bid"))]): return f"所選到期價外{side}缺少有效{'買入 Ask' if buy else '賣出 Bid'}（須為有限正數）"
    return f"所選到期價外{side}報價格式無效、非有限值、負值或買賣價倒掛" if not any(_is_two_sided(r.get("bid"), r.get("ask")) for r in executable) else None

_conservative_pair = lambda band, low, high, *, higher: [("CONSERVATIVE", first := _nearest(band, low)), *([("BALANCED", _nearest(rest, high))] if (rest := [r for r in band if (r["strike"] > first["strike"] if higher else r["strike"] < first["strike"])]) else [])]

def cash_secured_put_tiers(puts: list[dict[str, Any]], spot: float, dte: int, *, cent_exact_only: bool = True, model: dict[str, Any] | None = None, prepared: list[dict[str, Any]] | None = None) -> tuple[list[dict[str, Any]], str | None]:
    if dte < 0: return [], "所選到期已過期，不提供現金擔保賣權建議"
    if reason := _leg_quote_unavailable(puts, spot, put=True, cent_exact_only=cent_exact_only): return [], reason
    usable, reason = _prepare_side(puts, spot, dte, put=True, model=model, prepared=prepared, need_reason=True)
    if not usable and reason: return [], reason
    low, high = rules.CONSERVATIVE_DELTA_BAND
    if not (band := [r for r in usable if _in_band(r, (low, high))]): return [], f"所選到期價外賣權中，沒有 delta 絕對值介於 {low:.2f}–{high:.2f} 的履約價"
    days = rules.effective_days(dte)
    return [{"role": role, **_leg(row, limit := _leg_limit(row, spot, dte, put=True, buy=False)), "premium_per_contract": round(limit * 100, 2), "cash_required": round(row["strike"] * 100, 2),
             "annualized_yield": round(limit / row["strike"] * 365 / days, 6), "breakeven": round(row["strike"] - limit, 4), "downside_buffer": round(1 - row["strike"] / spot, 6)} for role, row in _conservative_pair(band, low, high, higher=True)], None

def collar_tiers(calls: list[dict[str, Any]], puts: list[dict[str, Any]], spot: float, dte: int, *, cent_exact_only: bool = True,
                 model: dict[str, Any] | None = None, prepared_calls: list[dict[str, Any]] | None = None, prepared_puts: list[dict[str, Any]] | None = None) -> tuple[dict[str, Any] | None, str | None]:
    if dte < 0: return None, "所選到期已過期，不提供領口策略建議"
    if reason := _leg_quote_unavailable(puts, spot, put=True, buy=True, cent_exact_only=cent_exact_only): return None, reason
    window, (low, high) = rules.PROTECTIVE_PUT_DELTA_BAND, rules.CONSERVATIVE_DELTA_BAND
    if not (protective := _prepare_side(puts, spot, dte, put=True, buy=True, band=window, model=model, prepared=prepared_puts)):
        return None, f"所選到期價外賣權中，沒有 delta 絕對值約 {rules.PROTECTIVE_PUT_DELTA:.2f}（{window[0]:.2f}–{window[1]:.2f}）的履約價"
    if reason := _leg_quote_unavailable(calls, spot, put=False, cent_exact_only=cent_exact_only): return None, reason
    if not (band := _prepare_side(calls, spot, dte, put=False, band=(low, high), model=model, prepared=prepared_calls)):
        return None, f"所選到期價外買權中，沒有 delta 介於 {low:.2f}–{high:.2f} 的履約價"
    put_row = _nearest(protective, rules.PROTECTIVE_PUT_DELTA); put_leg = _leg(put_row, _leg_limit(put_row, spot, dte, put=True, buy=True))
    items = [{"role": role, "call": (cl := _leg(row, _leg_limit(row, spot, dte, put=False, buy=False))), "net_premium_per_share": (net := round(cl["limit_price"] - put_leg["limit_price"], 4)),
              "max_loss_per_share": round(spot - put_leg["strike"] - net, 4), "max_gain_per_share": round(cl["strike"] - spot + net, 4),
              "break_even": round(spot - net, 4), "worst_case_net_per_share": round(cl["bid"] - put_leg["ask"], 4)} for role, row in _conservative_pair(band, low, high, higher=False)]
    return {"put": put_leg, "items": items}, None

def strategy_blocks(calls: list[dict[str, Any]], puts: list[dict[str, Any]], spot: float, dte: int, label: dict[str, Any], *, model: dict[str, Any] | None = None,
                    prepared_calls: list[dict[str, Any]] | None = None, prepared_puts: list[dict[str, Any]] | None = None, call_reason: str | None = None, put_reason: str | None = None) -> dict[str, Any]:
    csp, csp_r = cash_secured_put_tiers(puts, spot, dte, model=model, prepared=prepared_puts)
    collar, col_r = collar_tiers(calls, puts, spot, dte, model=model, prepared_calls=prepared_calls, prepared_puts=prepared_puts)
    if not csp and put_reason: csp_r = put_reason
    if not collar and put_reason: col_r = put_reason
    elif not collar and call_reason and not prepared_calls: col_r = call_reason
    return {"csp": {"suggestions": csp, **label} if csp else {"unavailable": _diag(csp_r or "")}, "collar": {**collar, **label} if collar else {"unavailable": _diag(col_r or "")}}

def _covered_call_unavailable(rows: list[dict[str, Any]], spot: float, dte: int, expiry: str, *, model: dict[str, Any] | None, model_reason: str | None = None) -> str:
    if dte < 0: return f"{expiry} 到期已過期，不提供備兌買權建議"
    if not rows: return f"{expiry} 到期未取得可核驗買權報價，不提供備兌買權建議"
    if reason := _leg_quote_unavailable(rows, spot, put=False):
        return _diag(f"{expiry}：{reason}{f'；{carry_forward.NO_TWO_SIDED_REASON}' if not any(_is_two_sided(r.get('bid'), r.get('ask')) for r in rows) else ''}")
    return _diag(f"{expiry}：{model_reason or '缺少可核驗的共同 Delta 模型'}；不提供備兌買權建議") if model is None else f"{expiry} 到期的價外買權中，沒有 Delta 不超過 {MAX_HIGH_STRIKE_DELTA:.2f} 的履約價"

def _collect_strategy_rows(strategies: dict[str, Any] | None, call_side: dict[str, Any], put_side: dict[str, Any], initial_calls: Iterable[dict[str, Any]] = (), *, strict: bool = True) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    def find(analysis: dict[str, Any], q: dict[str, Any]) -> list[dict[str, Any]]:
        matches = [r for r in analysis["computed"] if r["strike"] == q["strike"] and r["bid"] == q["bid"] and r["ask"] == q["ask"]]
        core.req(not strict or len(matches) == 1, "STAGE1E_SELECTED_LEG_HAS_NO_UNIQUE_SOURCE"); return matches
    calls, puts = [row for item in initial_calls for row in find(call_side, item)], []
    if strategies is not None:
        if "suggestions" in (csp := strategies.get("csp", {})): puts.extend(row for item in csp["suggestions"] for row in find(put_side, item))
        if "items" in (collar := strategies.get("collar", {})):
            puts.extend(find(put_side, collar["put"])); calls.extend(row for item in collar["items"] for row in find(call_side, item["call"]))
    return calls, puts

def cycle_result(ticker: str, expiry: str, dte: int, spot: float, rows: list[dict[str, Any]], *, currency: str, source: str, provenance: str, rights: str, stamp: str,
                 asof: str | None = None, week: str | None = None, identity: dict[str, str] | None = None, puts: list[dict[str, Any]] | None = None,
                 monthly_rule: str | None = None, historical_volatility: dict[str, Any] | None = None) -> dict[str, Any]:
    history = _checked_history(historical_volatility, ticker, currency, stamp)
    call_side, put_side = side_math.calculate_side(rows, spot, dte, history), side_math.calculate_side(puts or [], spot, dte, history, put=True)
    suggestions, middle = covered_call_tiers(rows, spot, dte, prepared=call_side["computed"])
    strategies = strategy_blocks(rows, puts, spot, dte, {"rights_status": rights, "provider_id": identity["provider_id"], "quote_basis": "delayed", "timestamp": stamp},
                                 prepared_calls=call_side["computed"], prepared_puts=put_side["computed"], call_reason=call_side["reason"], put_reason=put_side["reason"]) if puts is not None and identity is not None else None
    cc_reason = ""
    if not suggestions:
        cc_reason = (f"{expiry} 到期的價外買權中，沒有 Delta 不超過 {MAX_HIGH_STRIKE_DELTA:.2f} 的履約價" if call_side["computed"]
                     else _covered_call_unavailable(rows, spot, dte, expiry, model=None, model_reason=call_side["reason"] or "本側缺少可核驗的有效雙邊期權腿"))
        if strategies is None: return {"unavailable": cc_reason}
        if all("unavailable" in b for b in strategies.values()):
            return {"unavailable": "本到期日三種期權策略均未符合條件；各策略拒絕原因分別列示", "strategy_reasons": {"cc": _diag(cc_reason), "csp": _diag(strategies["csp"]["unavailable"]), "collar": _diag(strategies["collar"]["unavailable"])}}
    sc, sp = _collect_strategy_rows(strategies, call_side, put_side, [*suggestions, *([middle] if middle is not None else [])], strict=True)
    result = {"ticker": ticker, "strategy": "COVERED_CALL", "expiry": expiry, "dte": dte, "spot": spot, "currency": currency, "multiplier": 100, "quote_basis": "delayed",
              "timestamp": stamp, "source": source, "provenance": provenance, "rights_status": rights, "suggestions": suggestions, "delta_model": side_math.cycle_model_wire(call_side, put_side, sc, sp)}
    if strategies is not None: result["strategies"] = {"cc": {"unavailable": cc_reason}, **strategies} if not suggestions else strategies
    if identity is not None: result.update(identity)
    for k, v in (("middle_suggestion", middle), ("asof_date", asof), ("weekly_week", week), ("monthly_rule", monthly_rule), ("historical_volatility", history)):
        if v is not None: result[k] = v
    return result

def _missing_text(template: str, cycle: str, low: int, high: int) -> str:
    text = template.format(low=low, high=high)
    return text.replace(f" {low}-{high} 天", "本週或下週") if cycle == "weekly" else (text.replace(f" {low}-{high} 天", "標準月選") if cycle == "monthly" else text)

def _parse_expiries(expiries: Iterable[str]) -> set[date]:
    days: set[date] = set()
    for text in expiries:
        try: days.add(date.fromisoformat(str(text)))
        except ValueError: continue
    return days

_weekly_choice = lambda expiries, today, stamp, venue: None if today is None else rules.select_weekly_expiry(_parse_expiries(expiries), today, expiry_day_open_now=rules.expiry_day_open(rules.parse_utc_instant(stamp), venue))
_monthly_choice = lambda expiries, today, stamp, venue, verified_monthly_expiries=(): None if today is None else rules.select_monthly(_parse_expiries(expiries), today, expiry_day_open_now=rules.expiry_day_open(rules.parse_utc_instant(stamp), venue), verified_monthly_expiries=verified_monthly_expiries)
_monthly_candidates = lambda expiries, today, stamp, venue, verified_monthly_expiries=(): [c] if (c := _monthly_choice(expiries, today, stamp, venue, verified_monthly_expiries)) else []

def _calendar_standard_monthlies(today: date, stamp: str, venue: str) -> list[tuple[str, int]]:
    for offset in range(4):
        year, month_zero = divmod(today.year * 12 + today.month - 1 + offset, 12)
        third = rules.third_friday(year, month_zero + 1); dte = (third - today).days
        if dte > 0 or (dte == 0 and rules.expiry_day_open(rules.parse_utc_instant(stamp), venue)): return [(third.isoformat(), dte)] if dte <= rules.MONTHLY_DTE_BUCKET[1] else []
    return []

def _missing_monthly_date(today: date | None, stamp: str, venue: str) -> str:
    t = _calendar_standard_monthlies(today, stamp, venue) if today is not None else []
    return f"最近標準月選 {t[0][0]} 未取得可核驗合約資料" if t else "最近標準月選未取得可核驗合約資料"

def _monthly_quote_observation(ticker: str, spot: float, choices: list["rules.MonthlyChoice"], calls: list[dict[str, Any]], stamp: str, today: date, *,
                               currency: str, source: str, provenance: str, rights: str, identity: dict[str, str] | None, cc_reason: str,
                               puts: list[dict[str, Any]] | None = None, historical_volatility: dict[str, Any] | None = None) -> dict[str, Any] | None:
    if not _is_finite_positive(spot) or not choices: return None
    by_expiry = {c.expiry.isoformat(): c for c in choices}
    if not (available := [r for r in calls if r.get("expiry") in by_expiry and r.get("size") == 100 and _cent_exact(r.get("strike")) and r["strike"] > spot and isinstance(r.get("dte"), int) and 0 <= r["dte"] <= 60]): return None
    both = [r for r in available if _is_two_sided(r.get("bid"), r.get("ask"))]
    best = (max(both, key=lambda r: r["bid"] / spot * 365 / rules.effective_days(r["dte"])) if both
            else (max(wl, key=lambda r: r["last"] / spot * 365 / rules.effective_days(r["dte"])) if (wl := [r for r in available if _is_finite_positive(r.get("last"))]) else min(available, key=lambda r: (r["dte"], r["strike"]))))
    dte, is_both, last = best["dte"], best in both, (best.get("last") if _is_finite_positive(best.get("last")) else None); annual = best["bid"] if is_both else last
    obs = {"kind": "TWO_SIDED" if is_both else "NO_TWO_SIDED", "strike": best["strike"], "bid": best["bid"] if is_both else None, "ask": best["ask"] if is_both else None,
           "last": last if not is_both else None, "annualized_yield": round(annual / spot * 365 / rules.effective_days(dte), 6) if annual is not None else None,
           "oi": best.get("oi") if isinstance(best.get("oi"), int) and best["oi"] >= 0 else None, "volume": best.get("volume") if isinstance(best.get("volume"), int) and best["volume"] >= 0 else None}
    result = {"ticker": ticker, "strategy": "COVERED_CALL", "expiry": best["expiry"], "dte": dte, "spot": spot, "currency": currency, "multiplier": 100, "quote_basis": "delayed",
              "timestamp": stamp, "source": source, "provenance": provenance, "rights_status": rights, "suggestions": [], "quote_observation": obs, "asof_date": today.isoformat(), "monthly_rule": by_expiry[best["expiry"]].rule}
    if identity is not None: result.update(identity)
    same_calls, same_puts = [r for r in calls if r.get("expiry") == best["expiry"] and r.get("size") == 100], [r for r in (puts or []) if r.get("expiry") == best["expiry"] and r.get("size") == 100]
    if identity is not None and puts is not None:
        label, history = {"rights_status": rights, "provider_id": identity["provider_id"], "quote_basis": "delayed", "timestamp": stamp}, _checked_history(historical_volatility, ticker, currency, stamp)
        cs, ps = side_math.calculate_side(same_calls, spot, dte, history), side_math.calculate_side(same_puts, spot, dte, history, put=True)
        blocks = strategy_blocks(same_calls, same_puts, spot, dte, label, prepared_calls=cs["computed"], prepared_puts=ps["computed"], call_reason=cs["reason"], put_reason=ps["reason"])
        sc, sp = _collect_strategy_rows(blocks, cs, ps, strict=False)
        if sc or sp: result["delta_model"] = side_math.cycle_model_wire(cs, ps, sc, sp)
        if history is not None: result["historical_volatility"] = history
    else: blocks = {name: {"unavailable": "本輪來源未提供可核驗的賣權資料，無法判定賣權鏈是否缺漏" if puts is None else "本輪來源缺少策略報價身分標記，無法核驗賣權策略"} for name in ("csp", "collar")}
    result["strategies"] = {"cc": {"unavailable": cc_reason}, **blocks}; return result

def _cycles_from_calls(calls: list[dict[str, Any]], ticker: str, spot: float, stamp: str, *, currency: str, source: str, provenance: str,
                       rights: str, missing: str, venue: str = "US", underlying: str | None = None, no_window: Callable[[str, int, int], tuple[str, str]] | None = None,
                       today: date | None = None, week_expiries: Iterable[str] | None = None, identity: dict[str, str] | None = None,
                       puts: list[dict[str, Any]] | None = None, verified_monthly_expiries: Iterable[date] = (), historical_volatility: dict[str, Any] | None = None) -> CyclesResult:
    out: dict[str, Any] = {}; health_records: list[dict[str, Any]] = []; und = underlying or ticker; history = _checked_history(historical_volatility, ticker, currency, stamp)
    if today is None and calls: today = date.fromisoformat(calls[0]["expiry"]) - timedelta(days=int(calls[0]["dte"]))
    for cycle, (low, high) in CYCLES.items():
        week = monthly_rule = monthly = None
        if cycle == "weekly":
            choice = _weekly_choice(week_expiries if week_expiries is not None else [r["expiry"] for r in calls if r["strike"] and r["size"] == 100], today, stamp, venue)
            exp_iso, week = (choice.expiry.isoformat() if choice else None), (choice.week if choice else None)
        else:
            mc = _monthly_candidates(week_expiries if week_expiries is not None else [r["expiry"] for r in calls + (puts or [])], today, stamp, venue, verified_monthly_expiries)
            monthly = mc[0] if mc else None; exp_iso, monthly_rule = (monthly.expiry.isoformat() if monthly else None), (monthly.rule if monthly else None)
        window = [r for r in calls if exp_iso and r["expiry"] == exp_iso and r["strike"] and r["size"] == 100]
        if not window and cycle == "monthly" and monthly is not None and puts is not None:
            if put_rows := [r for r in puts if r.get("expiry") == exp_iso and r.get("size") == 100]:
                out[cycle] = cycle_result(ticker, exp_iso, (monthly.expiry - today).days, spot, [], currency=currency, source=source, provenance=provenance, rights=rights, stamp=stamp, asof=today.isoformat(), identity=identity, puts=put_rows, monthly_rule=monthly_rule, historical_volatility=history)
                health_records.append(core.health_entry(venue, und, cycle, "READ", expiry=exp_iso, read=True, two_sided=any(_is_two_sided(r.get("bid"), r.get("ask")) for r in put_rows))); continue
        if not window:
            message, status = no_window(cycle, low, high) if no_window else (_missing_text(missing, cycle, low, high), "NO_EXPIRY")
            if cycle == "monthly": message = f"{(f'最近標準月選 {exp_iso} 未取得可核驗合約資料' if monthly else _missing_monthly_date(today, stamp, venue))}；{message}"
            health_records.append(core.health_entry(venue, und, cycle, status)); out[cycle] = {"unavailable": _diag(message)}; continue
        target, chosen_expiry = window[0]["dte"], window[0]["expiry"]; chosen = [r for r in window if r["dte"] == target]
        if not (eligible := [r for r in chosen if _is_finite_positive(r.get("strike")) and r.get("size") == 100]):
            health_records.append(core.health_entry(venue, und, cycle, "EMPTY", expiry=chosen_expiry)); out[cycle] = {"unavailable": _diag(f"{chosen_expiry} 到期之上市買權無有效履約價")}; continue
        health_records.append(core.health_entry(venue, und, cycle, "READ", expiry=chosen_expiry, read=True, two_sided=any(_is_two_sided(r.get("bid"), r.get("ask")) for r in eligible), eligible_rows=len(eligible)))
        out[cycle] = cycle_result(ticker, chosen_expiry, target, spot, chosen, currency=currency, source=source, provenance=provenance, rights=rights, stamp=stamp, asof=today.isoformat() if today else None,
                                  week=week, identity=identity, puts=None if puts is None else [r for r in puts if r.get("expiry") == chosen_expiry and r.get("size") == 100], monthly_rule=monthly_rule, historical_volatility=history)
        if cycle == "monthly" and monthly is not None and not out[cycle].get("suggestions"):
            cc_b = out[cycle].get("strategies", {}).get("cc") if isinstance(out[cycle].get("strategies"), dict) else None
            cc_r = (cc_b.get("unavailable") if isinstance(cc_b, dict) else None) or out[cycle].get("strategy_reasons", {}).get("cc") or out[cycle].get("unavailable")
            if (obs := _monthly_quote_observation(ticker, spot, [monthly], calls, stamp, today, currency=currency, source=source, provenance=provenance, rights=rights, identity=identity, cc_reason=cc_r, puts=puts, historical_volatility=history)) is not None:
                out[cycle] = obs; health_records[-1]["two_sided"] = obs["quote_observation"]["kind"] == "TWO_SIDED"
    return CyclesResult(out, health=health_records)

def _nasdaq_us_asof(payload: Any) -> date | None:
    try:
        data, days = payload["data"], set()
        for idx, text in enumerate((data.get("lastTrade"), (data.get("table") or {}).get("asOf"))):
            if text in (None, ""): continue
            if not isinstance(text, str) or len(text) > 180: return None
            markers = re.findall(r"\bAS OF\b", text, re.I)
            if idx == 0 and not markers and not re.match(r"^\d{4}-", text): continue
            if len(ms := list(_ASOF_RE.finditer(text))) == 1 and len(markers) == 1:
                if (m := _ASOF_MONTHS.get(ms[0].group(1).upper())) is None: return None
                days.add(date(int(ms[0].group(3)), m, int(ms[0].group(2))))
            elif _is_actual_date(text): days.add(date.fromisoformat(text))
            else: return None
        return next(iter(days)) if len(days) == 1 else None
    except (KeyError, TypeError, ValueError, AttributeError): return None

def _nasdaq_us_group_date(value: Any) -> date | None:
    if not isinstance(value, str) or not 8 <= len(text := value.strip()) <= 40: return None
    for fmt in ("%B %d, %Y", "%b %d, %Y", "%Y-%m-%d"):
        try: return datetime.strptime(text, fmt).date()
        except ValueError: continue
    return None

def _nasdaq_us_quote(value: Any) -> float | None:
    if isinstance(value, str):
        if len(t := value.strip()) > 32 or not re.fullmatch(r"\$?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]{1,4})?", t): return None
        value = t.lstrip("$").replace(",", "")
    return _float(value)

def _monthly_refetch_failure(result: CyclesResult, today: date, stamp: str, venue: str) -> CyclesResult:
    if "unavailable" in result.get("monthly", {}):
        result["monthly"] = {"unavailable": _diag(f"{_missing_monthly_date(today, stamp, venue)}；補查讀取失敗；是否上市未確認")}
        for h in result.health:
            if h["cycle"] == "monthly": h.update(status="READ_ERROR", read=False, two_sided=False)
    return result

def _nasdaq_us_fetch(url: str) -> tuple[list, date | None]:
    payload = http_json(url); rows = [] if payload["data"]["table"]["rows"] is None else payload["data"]["table"]["rows"]
    core.req(isinstance(rows, list), "UNREADABLE_OPTION_ROWS"); return rows, _nasdaq_us_asof(payload)

def nasdaq_us_options(symbol: str, spot: float, today: date, stamp: str, *, historical_volatility: dict[str, Any] | None = None) -> CyclesResult:
    low, high = min(w[0] for w in CYCLES.values()), max(w[1] for w in CYCLES.values()); qsym = urllib.parse.quote(symbol.replace("-", ".").lower())
    try: rows, asof = _nasdaq_us_fetch(NASDAQ_US_CHAIN.format(symbol=qsym, start=(today + timedelta(days=low)).isoformat(), end=(today + timedelta(days=high)).isoformat()))
    except Exception: return CyclesResult({c: {"unavailable": "Nasdaq 期權鏈讀取失敗"} for c in CYCLES}, health=[core.health_entry("US", symbol, c, "READ_ERROR") for c in CYCLES])
    capture_day = rules.exchange_date(rules.parse_utc_instant(stamp), "US"); valid_asof = lambda d: d is not None and d <= capture_day and 0 <= (today - d).days <= NASDAQ_US_MAX_ASOF_AGE_DAYS
    if rows and not valid_asof(asof): return CyclesResult({c: {"unavailable": NASDAQ_US_STALE_TEXT} for c in CYCLES}, health=[core.health_entry("US", symbol, c, "STALE_ASOF") for c in CYCLES])
    calls: list[dict[str, Any]] = []; puts: list[dict[str, Any]] = []; saw_put_side, saw_source_rows, source_dates, refetch_failed = False, bool(rows), {}, False

    def decode_rows(src_rows: list, src_day: date | None, expected_expiry: str | None = None) -> None:
        nonlocal saw_put_side; active: date | None = None
        for row in src_rows:
            if not isinstance(row, dict): continue
            if row.get("expirygroup"): active = _nasdaq_us_group_date(row["expirygroup"]); continue
            resolved = _nasdaq_us_group_date(row.get("expirationDate")) or active
            if resolved is None or (expected_expiry is not None and resolved.isoformat() != expected_expiry) or not _is_finite_positive(strike := _nasdaq_us_quote(row.get("strike"))): continue
            exp_s, dte = resolved.isoformat(), (resolved - today).days
            if src_day is not None: source_dates[exp_s] = src_day.isoformat()
            base_leg = lambda s: {"expiry": exp_s, "dte": dte, "strike": strike, "bid": _quote_value(row.get(f"{s}_Bid"), _nasdaq_us_quote), "ask": _quote_value(row.get(f"{s}_Ask"), _nasdaq_us_quote), "iv": None, "oi": _int(row.get(f"{s}_Openinterest")), "volume": _int(row.get(f"{s}_Volume")), "size": 100}
            calls.append({**base_leg("c"), "last": _nasdaq_us_quote(row.get("c_Last")), "delta": None})
            if "p_Bid" in row or "p_Ask" in row: saw_put_side = True; puts.append(base_leg("p"))

    decode_rows(rows, asof)
    if not _monthly_candidates([r["expiry"] for r in calls + puts], today, stamp, "US"):
        for std_day, _ in _calendar_standard_monthlies(today, stamp, "US"):
            if any(r["expiry"] == std_day for r in calls + puts): break
            try:
                src_rows, src_asof = _nasdaq_us_fetch(NASDAQ_US_CHAIN.format(symbol=qsym, start=std_day, end=std_day)); saw_source_rows = saw_source_rows or bool(src_rows)
                if valid_asof(src_asof): decode_rows(src_rows, src_asof, expected_expiry=std_day)
            except (ValueError, TypeError, KeyError, AttributeError, OSError): refetch_failed = True; continue
            if any(r["expiry"] == std_day for r in calls + puts): break
    if not calls and not puts:
        msg = "Nasdaq US 已回應鏈資料，但到期日／履約價／買賣欄位無法解析為經核驗標準契約（非證明未上市）" if saw_source_rows else "Nasdaq US 本次回應無期權鏈資料；是否上市未確認"
        res = CyclesResult({c: {"unavailable": _diag(f"{_missing_monthly_date(today, stamp, 'US')}；{msg}") if c == "monthly" else msg} for c in CYCLES}, health=[core.health_entry("US", symbol, c, "SOURCE_ROWS_NOT_TYPED" if saw_source_rows else "EMPTY_RESPONSE") for c in CYCLES])
        return _monthly_refetch_failure(res, today, stamp, "US") if refetch_failed else res
    res = _cycles_from_calls(calls, symbol, spot, stamp, currency="USD", source="Nasdaq US option chain (public quote page API, delayed; Yahoo fallback)",
                             provenance=f"https://www.nasdaq.com/market-activity/stocks/{symbol.replace('-', '.').lower()}/option-chain", rights=NASDAQ_US_RIGHTS_LABEL, missing="Nasdaq 無 {low}-{high} 天到期的上市期權",
                             venue="US", underlying=symbol, today=today, identity=NASDAQ_US_OPTION_IDENTITY, puts=puts if saw_put_side else None, historical_volatility=historical_volatility)
    for c in res.values():
        if "unavailable" not in c and c.get("expiry") in source_dates: c["source_quote_date"] = source_dates[c["expiry"]]
    return _monthly_refetch_failure(res, today, stamp, "US") if refetch_failed else res

_yahoo_unread = lambda value: any(tok in str((value or {"unavailable": "讀取失敗"}).get("unavailable", "")) for tok in ("讀取失敗", "Yahoo Finance 期權到期日清單", "標準月選鏈無可驗證合約資料"))

def us_cycles(symbol: str, spot: float, today: date, stamp: str, *, historical_volatility: dict[str, Any] | None = None) -> CyclesResult:
    try: out = us_options(symbol, spot, today, stamp, historical_volatility=historical_volatility)
    except Exception: out = CyclesResult({c: {"unavailable": "期權鏈讀取失敗"} for c in CYCLES}, health=[core.health_entry("US", symbol, c, "READ_ERROR") for c in CYCLES])
    yh = list(getattr(out, "health", []) or [])
    if not (retry := [c for c in CYCLES if _yahoo_unread(out.get(c))]): return out if isinstance(out, CyclesResult) else CyclesResult(out, health=yh)
    fb = nasdaq_us_options(symbol, spot, today, stamp, historical_volatility=historical_volatility); fh = list(getattr(fb, "health", []) or [])
    combined = [h for h in yh if h.get("cycle") not in retry] + [h for h in fh if h.get("cycle") in retry]
    for c in retry:
        val = fb.get(c) or {"unavailable": ""}
        if "unavailable" not in val: out[c] = val
        elif any(h.get("cycle") == c and h.get("status") in ("READ_ERROR", "EXPIRY_LIST_ERROR") for h in yh) and any(h.get("cycle") == c and h.get("status") == "READ_ERROR" for h in fh): out[c] = {"unavailable": "期權鏈讀取失敗（Yahoo 與 Nasdaq 備援）"}
        else: out[c] = {"unavailable": str(val["unavailable"])}
    return CyclesResult(out, health=combined)

def _dpapi_unprotect(blob: bytes) -> str:
    import ctypes; from ctypes import wintypes
    class Blob(ctypes.Structure): _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]
    buf = ctypes.create_string_buffer(blob, len(blob)); src, tgt = Blob(len(blob), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), Blob()
    core.req(ctypes.windll.crypt32.CryptUnprotectData(ctypes.byref(src), None, None, None, None, 0, ctypes.byref(tgt)), "DPAPI_UNPROTECT_FAILED", OSError)
    try: return ctypes.string_at(tgt.pbData, tgt.cbData).decode("utf-16-le")
    finally: ctypes.windll.kernel32.LocalFree(tgt.pbData)

def alpha_vantage_key() -> str | None:
    if explicit := os.getenv("ALPHAVANTAGE_API_KEY", "").strip(): return explicit
    try: return _dpapi_unprotect(bytes.fromhex((Path(json.loads(Path(os.environ["LOCALAPPDATA"], "InvestorIntelligence", "install-state.json").read_text("utf-8-sig"))["user_config_root"]) / ALPHA_VANTAGE_KEY_FILE).read_text("utf-8-sig").strip())).strip() or None
    except Exception: return None

def _alpha_vantage_budget(day: str, exhaust: bool = False) -> bool:
    with _BUDGET_LOCK:
        try: state = json.loads(ALPHA_VANTAGE_BUDGET.read_text("utf-8"))
        except (OSError, ValueError): state = {}
        used = int(state.get("calls", 0)) if isinstance(state, dict) and state.get("date") == day else 0
        if not exhaust and used >= ALPHA_VANTAGE_DAILY_BUDGET: return False
        ALPHA_VANTAGE_BUDGET.parent.mkdir(parents=True, exist_ok=True); ALPHA_VANTAGE_BUDGET.write_text(json.dumps({"date": day, "calls": ALPHA_VANTAGE_DAILY_BUDGET if exhaust else used + 1}), "utf-8"); return True

def alpha_vantage_quote(symbol: str, stamp: str) -> dict[str, Any] | None:
    if not (key := alpha_vantage_key()) or not _alpha_vantage_budget(stamp[:10]): return None
    public_url = ALPHA_VANTAGE_QUOTE.format(symbol=urllib.parse.quote(symbol))
    try: doc = http_json(public_url + "&" + urllib.parse.urlencode({"apikey": key}))
    except Exception: return None
    if not isinstance(doc, dict): return None
    if "Information" in doc or "Note" in doc: _alpha_vantage_budget(stamp[:10], exhaust=True); return None
    row = doc.get("Global Quote") or {}; price, previous, day = _float(row.get("05. price")), _float(row.get("08. previous close")), row.get("07. latest trading day")
    if core.iso_date(day) is None or not price or price <= 0: return None
    return {"symbol": symbol, "display": symbol, "price": price, "previous_close": previous, "change_pct": (price / previous - 1) if previous else None,
            "currency": "USD", "asof": day, "fetched_at": iso(utc_now()), "source": "Alpha Vantage GLOBAL_QUOTE（免費金鑰，最近交易日；Yahoo 備援）", "source_url": public_url}

def _yahoo_rows(table: Any, *, expiry: str | None = None, dte: int | None = None, include_last: bool = False) -> list[dict[str, Any]]:
    out = []
    for row in table.itertuples():
        if not _standard_yahoo_us_contract(row) or (strike := _float(getattr(row, "strike", None))) is None or not _is_finite_positive(strike): continue
        item: dict[str, Any] = {"strike": float(strike), "bid": _quote_value(getattr(row, "bid", None)), "ask": _quote_value(getattr(row, "ask", None)), "iv": _float(getattr(row, "impliedVolatility", None)), "oi": _int(getattr(row, "openInterest", None)), "volume": _int(getattr(row, "volume", None))}
        if include_last: item["last"] = _float(getattr(row, "lastPrice", None))
        if expiry is not None: item.update(expiry=expiry, dte=dte, size=100)
        out.append(item)
    return out

def _yahoo_put_rows(option_chain: Any) -> list[dict[str, Any]] | None:
    try: return None if (t := getattr(option_chain, "puts", None)) is None else _yahoo_rows(t)
    except Exception: return None

def us_options(symbol: str, spot: float, today: date, stamp: str, *, historical_volatility: dict[str, Any] | None = None) -> CyclesResult:
    import yfinance as yf
    ticker, out, health_records = yf.Ticker(symbol), {}, []
    try: raw_exp = ticker.options; expiries, expiry_list_error = (list(raw_exp) if raw_exp is not None else []), False
    except Exception: expiries, expiry_list_error = [], True
    src, prov = "Yahoo Finance option chain (unofficial, delayed)", f"https://finance.yahoo.com/quote/{symbol}/options"
    for cycle, (low, high) in CYCLES.items():
        if cycle == "weekly" and (expiry_list_error or not expiries):
            health_records.append(core.health_entry("US", symbol, cycle, "EXPIRY_LIST_ERROR" if expiry_list_error else "EMPTY_RESPONSE"))
            out[cycle] = {"unavailable": "Yahoo 週選到期日清單讀取失敗；是否上市尚無法驗證" if expiry_list_error else _missing_text("無 {low}-{high} 天到期的上市期權（Yahoo Finance 期權到期日清單）", cycle, low, high)}; continue
        week = monthly_rule = None; candidates = []
        if cycle == "weekly":
            if choice := _weekly_choice(expiries, today, stamp, "US"): week, candidates = choice.week, [(choice.expiry.isoformat(), (choice.expiry - today).days)]
        else:
            mc = _monthly_candidates(expiries, today, stamp, "US"); candidates = [(s.expiry.isoformat(), (s.expiry - today).days) for s in mc] or _calendar_standard_monthlies(today, stamp, "US")
            if mc: monthly_rule = mc[0].rule
        if not candidates: health_records.append(core.health_entry("US", symbol, cycle, "NO_EXPIRY")); out[cycle] = {"unavailable": _missing_text("無 {low}-{high} 天到期的上市期權（Yahoo Finance 期權到期日清單）", cycle, low, high)}; continue
        if cycle == "monthly":
            all_calls: list[dict[str, Any]] = []; all_puts: list[dict[str, Any]] = []; put_seen, fails = False, 0
            for m_exp, m_dte in candidates:
                try: chain_obj = ticker.option_chain(m_exp); all_calls.extend(_yahoo_rows(chain_obj.calls, expiry=m_exp, dte=m_dte, include_last=True))
                except Exception: fails += 1; continue
                if (puts := _yahoo_put_rows(chain_obj)) is not None: put_seen = True; all_puts.extend({**r, "expiry": m_exp, "dte": m_dte, "size": 100} for r in puts)
            if not all_calls and not all_puts:
                known = any(_is_actual_date(r) and 0 <= (date.fromisoformat(r) - today).days <= 60 for r in expiries)
                st = "EXPIRY_LIST_ERROR" if expiry_list_error else ("EMPTY_RESPONSE" if not expiries else "NO_EXPIRY" if not known else "READ_ERROR" if fails > 0 else "EMPTY_RESPONSE")
                health_records.append(core.health_entry("US", symbol, "monthly", st, expiry=None if st in ("EXPIRY_LIST_ERROR", "NO_EXPIRY") or not expiries else candidates[0][0]))
                reason = "Yahoo 到期日清單讀取失敗；已獨立補查標準月到期日但未取得可核驗合約" if expiry_list_error else "Yahoo 標準月選鏈無可驗證合約資料；已補查標準到期日但來源未回傳可核驗合約（不能推定未上市）"
                out["monthly"] = {"unavailable": f"{_missing_monthly_date(today, stamp, 'US')}；{reason}"}; continue
            mr = _cycles_from_calls(all_calls, symbol, spot, stamp, currency="USD", source=src, provenance=prov, rights=YAHOO_RIGHTS_LABEL, missing="Yahoo 交易所到期清單沒有最近標準月選", venue="US", underlying=symbol, today=today, week_expiries=sorted({r["expiry"] for r in all_calls + all_puts}), identity=YAHOO_OPTION_IDENTITY, puts=all_puts if put_seen else None, historical_volatility=historical_volatility)
            out["monthly"] = mr["monthly"]; health_records.extend(h for h in mr.health if h.get("cycle") == "monthly"); continue
        expiry, dte = candidates[0]
        try: option_chain = ticker.option_chain(expiry); rows = _yahoo_rows(option_chain.calls)
        except Exception: health_records.append(core.health_entry("US", symbol, cycle, "READ_ERROR", expiry=expiry)); out[cycle] = {"unavailable": "期權鏈讀取失敗"}; continue
        put_rows = _yahoo_put_rows(option_chain)
        if not rows: health_records.append(core.health_entry("US", symbol, cycle, "EMPTY_RESPONSE", expiry=expiry)); out[cycle] = {"unavailable": "Yahoo 本次有鏈回應但買權欄位／標準100股美元合約無法解析（非證明未上市）"}; continue
        health_records.append(core.health_entry("US", symbol, cycle, "READ", expiry=expiry, read=True, two_sided=any(_is_two_sided(r["bid"], r["ask"]) for r in rows), eligible_rows=len(rows)))
        out[cycle] = cycle_result(symbol, expiry, dte, spot, rows, currency="USD", source=src, provenance=f"{prov}?date={expiry}", rights=YAHOO_RIGHTS_LABEL, stamp=stamp, asof=today.isoformat(), week=week, identity=YAHOO_OPTION_IDENTITY, puts=put_rows, monthly_rule=monthly_rule, historical_volatility=historical_volatility)
    return CyclesResult(out, health=health_records)

_typed_currency = lambda v: "UNKNOWN" if not isinstance(v, str) or not v.strip() else ("OK" if v == SEK else ("CONFLICT" if re.fullmatch(r"[A-Z]{3}", v) else "UNKNOWN"))
_nordic_contract_currency = lambda value: NORDIC_BLANK_CURRENCY if value is _ABSENT or (isinstance(value, str) and value == "") else _typed_currency(value)
_nordic_row_evidence = lambda row, root, today: _nordic_side_evidence(row, root, today, put=False)
_nordic_put_evidence = lambda row, root, today: d if (td := _nordic_side_evidence(row, root, today, put=True))[0] == "OK" and (d := td[1]) is not None else td[0]
_nordic_unavailable = lambda symbol, status, message: CyclesResult({c: {"unavailable": _diag(message)} for c in CYCLES}, health=[core.health_entry("STOCKHOLM", symbol, c, status) for c in CYCLES])

def _typed_size(value: Any) -> str:
    if value is None or isinstance(value, bool): return "UNKNOWN"
    if isinstance(value, int): return "OK" if value == 100 else ("NONSTANDARD" if value > 0 else "UNKNOWN")
    if isinstance(value, float): return "UNKNOWN" if not math.isfinite(value) or value <= 0 else ("OK" if value == 100.0 else "NONSTANDARD")
    if isinstance(value, str) and len(value) <= _MAX_DECIMAL_TEXT and _CANONICAL_DECIMAL.fullmatch(value): return "UNKNOWN" if (n := Decimal(value)) <= 0 else ("OK" if n == _HUNDRED else "NONSTANDARD")
    return "UNKNOWN"

def _native_symbol_matches(symbol: str, root: str, expiry: date, strike: Decimal, *, put: bool = False) -> bool:
    if not symbol.startswith(root) or not (m := (_NATIVE_PUT_SUFFIX if put else _NATIVE_SYMBOL_SUFFIX).fullmatch(symbol[len(root):])): return False
    yr, mo, day, st = m.groups(); return int(yr) == expiry.year % 10 and mo == (_PUT_MONTH_LETTERS if put else _CALL_MONTH_LETTERS)[expiry.month - 1] and (day is None or int(day) == expiry.day) and Decimal(st) == strike

def _nordic_price(value: Any) -> float | None:
    if isinstance(value, str) and "," in value:
        if "." in value or len(value) > 24 or not re.fullmatch(r"(?:0|[1-9][0-9]{0,6}),[0-9]{1,4}", value): return None
        value = value.replace(",", ".")
    return _float(value)

def _nordic_strike(value: Any) -> Decimal | None:
    if isinstance(value, bool): return None
    if isinstance(value, int): return Decimal(value) if 0 < value < 1_000_000 else None
    return s if isinstance(value, str) and len(value) <= 12 and _NORDIC_STRIKE_FIELD.fullmatch(value) and (s := Decimal(value.replace(",", ""))) > 0 else None

def _nordic_contract_identity(row: Any, *, put: bool = False) -> tuple[str, date, Decimal] | None:
    if not isinstance(row, dict) or not isinstance(row.get("assetClass"), str) or row["assetClass"].strip().upper() != "OPTIONS": return None
    if not isinstance(name := row.get("fullName"), str) or len(name) > 120 or not (m := (_NORDIC_PUT_NAME if put else _NORDIC_CALL_NAME).fullmatch(name)) or m.group(3) not in _MONTH_NUMBER: return None
    if (strike := _nordic_strike(row.get("strikePrice"))) is None or strike != Decimal(m.group(5)) or not isinstance(exp_s := row.get("expirationDate"), str) or len(exp_s) != 10: return None
    try: name_date, expiry = date(2000 + int(m.group(4)), _MONTH_NUMBER[m.group(3)], int(m.group(2))), date.fromisoformat(exp_s)
    except ValueError: return None
    root, native = m.group(1), row.get("symbol")
    return (root, expiry, strike) if expiry == name_date and isinstance(native, str) and _native_symbol_matches(native, root, expiry, strike, put=put) else None

def _nordic_chain_root(rows: Iterable[Any]) -> str | None:
    root = None
    for row in rows:
        if (ident := _nordic_contract_identity(row) or _nordic_contract_identity(row, put=True)) is None: continue
        if root is not None and root != ident[0]: return None
        root = ident[0]
    return root

def _nordic_side_evidence(row: Any, root: str | None, today: date, *, put: bool) -> tuple[str, dict[str, Any] | None]:
    other = "NONE" if put else "IGNORE"
    if not isinstance(row, dict): return ("NONE" if put else "MALFORMED"), None
    if not isinstance(row.get("assetClass"), str) or row["assetClass"].strip().upper() != "OPTIONS": return other, None
    if not isinstance(name := row.get("fullName"), str) or len(name) > 120: return "MALFORMED", None
    if not name.endswith("P" if put else "C") or name.endswith("FUTP" if put else "FUTC"): return other, None
    if (ident := _nordic_contract_identity(row, put=put)) is None or ident[0] != root: return "MALFORMED", None
    _, expiry, strike_exact = ident
    data: dict[str, Any] = {"expiry": row["expirationDate"], "dte": (expiry - today).days, "strike": float(strike_exact), "ccy": _nordic_contract_currency(row.get("currency", _ABSENT)),
                            "size": _typed_size(row.get("contractSize")), "bid": _quote_value(row.get("bidPrice"), _nordic_price), "ask": _quote_value(row.get("askPrice"), _nordic_price),
                            "oi": _int(row.get("openInterest")), "volume": _int(row.get("volume"))}
    if not put: data["last"] = _nordic_price(row.get("lastPrice") or row.get("lastSalePrice"))
    return ("OK" if put else "CALL"), data

def _nordic_x_refusals(result: CyclesResult, rows: list[Any], listed: list[dict[str, Any]], root: str | None, spot: float, today: date, stamp: str) -> CyclesResult:
    if root is None and any(_nordic_contract_identity(r) or _nordic_contract_identity(r, put=True) for r in rows): return result
    x_dates = {ident[1].isoformat() for r in rows if isinstance(r, dict) and isinstance(nat := r.get("symbol"), str) and nat.endswith("X")
               and (ident := _nordic_contract_identity({**r, "symbol": nat[:-1]})) is not None and (root is None or ident[0] == root) and float(ident[2]) > spot}
    x_dates.difference_update(c["expiry"] for c in listed if c["strike"] > spot); dates, reason = x_dates | {c["expiry"] for c in listed}, "價外買權僅有原生代號帶X之系列，未核驗是否為調整後系列；不提供建議"
    for period, cycle in result.items():
        if (choice := (_weekly_choice if period == "weekly" else _monthly_choice)(dates, today, stamp, "STOCKHOLM")) is None or choice.expiry.isoformat() not in x_dates or cycle.get("suggestions"): continue
        if "unavailable" in cycle: cycle["unavailable"] = reason
        elif isinstance(cycle.get("strategies"), dict):
            cycle["strategies"]["cc"] = {"unavailable": reason}
            if "unavailable" in cycle["strategies"].get("collar", {}): cycle["strategies"]["collar"] = {"unavailable": reason}
    return result

def _fetch_nordic_rows(orderbook: str, *, strict_no_inst: bool = False) -> tuple[list | None, str | None, str | None]:
    resp = http_json(NORDIC_CHAIN.format(orderbook=orderbook)); rows, msg = resp["data"]["instrumentListing"]["rows"], resp.get("messages")
    no_inst = isinstance(msg, dict) and msg.get("code") == "NO_INST_FOUND"
    if strict_no_inst and no_inst: return None, ("NO_INST_FOUND" if not rows else "READ_ERROR"), ("Nasdaq Nordic 回應查無此標的期權商品；是否上市未確認" if not rows else "Nasdaq Nordic 回應狀態與期權鏈內容矛盾，無法核驗")
    if rows is None and no_inst: rows = []
    return (None, "READ_ERROR", "Nasdaq Nordic 期權鏈回應格式無效（讀取或解析失敗）") if not isinstance(rows, list) else (rows, None, None)

def nordic_options(symbol: str, base: str, spot: float, today: date, stamp: str, orderbook: str | None = None, *,
                   spot_currency: Any = None, historical_volatility: dict[str, Any] | None = None) -> CyclesResult:
    native, share_currency = base.replace("-", " "), _NO_SEARCH
    try:
        if not orderbook:
            groups = http_json(NORDIC_SEARCH.format(symbol=urllib.parse.quote(native)))["data"] or []
            share = next(i for g in groups for i in g["instruments"] if i.get("assetClass") == "SHARES" and i.get("symbol", "").upper() == native.upper())
            orderbook, share_currency = share["orderbookId"], share.get("currency")
        rows, err_st, err_msg = _fetch_nordic_rows(orderbook, strict_no_inst=True)
    except StopIteration: return _nordic_unavailable(symbol, "UNDERLYING_NOT_FOUND", "Nasdaq Nordic 回應未找到可核驗標的股票商品；是否上市未確認")
    except Exception: return _nordic_unavailable(symbol, "READ_ERROR", "Nasdaq Nordic 期權鏈讀取或解析失敗")
    if err_st: return _nordic_unavailable(symbol, err_st, err_msg or "")
    states = [_typed_currency(spot_currency)] + ([] if share_currency is _NO_SEARCH else [_typed_currency(share_currency)])
    if "CONFLICT" in states: return _nordic_unavailable(symbol, "UNDERLYING_CURRENCY_CONFLICT", "標的報價或上市幣別與 SEK 不符；不推薦")
    if any(s != "OK" for s in states): return _nordic_unavailable(symbol, "UNDERLYING_CURRENCY_UNCONFIRMED", "標的報價或上市幣別未確認為 SEK；不推薦")
    monthly_refetched = refetch_failed = False
    if not rows:
        monthly_refetched = True
        try: refreshed, rst, _ = _fetch_nordic_rows(orderbook); core.req(rst is None and refreshed is not None, "UNREADABLE_TARGETED_OPTION_ROWS"); rows = refreshed
        except (TypeError, ValueError, KeyError, AttributeError, OSError): refetch_failed = True
        if not rows:
            res = _nordic_unavailable(symbol, "EMPTY_RESPONSE", "本次來源回應無可用之買權紀錄；是否上市未確認")
            res["monthly"]["unavailable"] = _diag(f"{_missing_monthly_date(today, stamp, 'STOCKHOLM')}；{res['monthly']['unavailable']}")
            return _monthly_refetch_failure(res, today, stamp, "STOCKHOLM") if refetch_failed else res
    root, listed, listed_puts, saw_put, malformed = _nordic_chain_root(rows), [], [], False, 0
    for row in rows:
        if (put := _nordic_put_evidence(row, root, today)) != "NONE":
            saw_put = True
            if isinstance(put, dict): listed_puts.append(put)
        else:
            kind, call = _nordic_row_evidence(row, root, today)
            if kind == "CALL": listed.append(call)
            elif kind == "MALFORMED": malformed += 1
    if not listed:
        return (_nordic_x_refusals(_nordic_unavailable(symbol, "MALFORMED_ROWS", "Nasdaq Nordic 已回應買權列，但合約名稱／原生代號／履約價與到期日未能同時核驗；未解析者不可推定未上市"), rows, listed, root, spot, today, stamp)
                if malformed else _nordic_unavailable(symbol, "NO_EXPIRY", "本次來源回應無可用之買權紀錄；是否上市未確認"))
    std_targets = {e for e, _ in _calendar_standard_monthlies(today, stamp, "STOCKHOLM")}
    if not monthly_refetched and std_targets and not _monthly_candidates([x["expiry"] for x in listed], today, stamp, "STOCKHOLM"):
        try:
            refreshed, rst, _ = _fetch_nordic_rows(orderbook); core.req(rst is None and refreshed is not None, "UNREADABLE_TARGETED_OPTION_ROWS")
            if _nordic_chain_root([*rows, *refreshed]) != root: return _nordic_unavailable(symbol, "MALFORMED_ROWS", "Nasdaq Nordic 有互相衝突之合約根代號；同一標的訂單簿的跨次鏈回應未能同時核驗")
            used_c, used_p = {(x["expiry"], x["strike"]) for x in listed}, {(x["expiry"], x["strike"]) for x in listed_puts}
            for sr in refreshed:
                if isinstance(vp := _nordic_put_evidence(sr, root, today), dict) and vp["expiry"] in std_targets and (k := (vp["expiry"], vp["strike"])) not in used_p: listed_puts.append(vp); used_p.add(k); saw_put = True
                elif (vc := _nordic_row_evidence(sr, root, today))[0] == "CALL" and vc[1]["expiry"] in std_targets and (k := (vc[1]["expiry"], vc[1]["strike"])) not in used_c: listed.append(vc[1]); used_c.add(k)
            rows = [*rows, *refreshed]
        except (TypeError, ValueError, KeyError, AttributeError, OSError): refetch_failed = True
    session_open = rules.expiry_day_open(rules.parse_utc_instant(stamp), "STOCKHOLM")
    def no_window(cycle: str, low: int, high: int) -> tuple[str, str]:
        choice = (_weekly_choice if cycle == "weekly" else _monthly_choice)([c["expiry"] for c in listed], today, stamp, "STOCKHOLM")
        inside = [c for c in listed if choice and c["expiry"] == choice.expiry.isoformat()]
        if cycle == "weekly": low, high = 0, (rules.weekly_window_end(today) - today).days
        if inside:
            label = f"{choice.expiry.isoformat()}（{inside[0]['dte']}天）{'週選' if cycle == 'weekly' else '標準月選'}"
            parts = [m for cond, m in ((any(c["size"] == "NONSTANDARD" for c in inside), "合約單位非標準100股"), (any(c["ccy"] == "CONFLICT" for c in inside), "合約幣別與 SEK 不符"), (any(c["size"] == "UNKNOWN" or c["ccy"] == "UNKNOWN" for c in inside), "合約單位或幣別來源未確認")) if cond]
            return f"本次回應有 {label}上市買權；{'、'.join(parts)}，不推薦", "TERMS_REFUSED"
        if malformed: return f"本次來源回應含無法解析之列；無法確認{'本週或下週' if cycle == 'weekly' else '標準月選'}是否有買權", "MALFORMED_ROWS"
        nearest = sorted({c["expiry"]: c["dte"] for c in listed if c["dte"] >= (0 if session_open else 1)}.items(), key=lambda i: (min(abs(i[1] - low), abs(i[1] - high)) if cycle == "weekly" else 0, i[1]))[:2]
        ctx = "、".join(f"{e}（{d}天）" for e, d in nearest)
        return f"本次回應有上市買權；{'所列到期不在本週或下週策略範圍' if cycle == 'weekly' else '所列到期無標準月選（第三個星期五）'}" + (f"（最近到期 {ctx}）" if ctx else ""), "NO_EXPIRY"
    keep, ok_row = ("expiry", "dte", "strike", "bid", "ask", "oi", "volume"), (lambda r: r["ccy"] in ("OK", NORDIC_BLANK_CURRENCY) and r["size"] == "OK")
    usable, usable_puts = [{**{k: c[k] for k in keep}, "size": 100, "last": c.get("last")} for c in listed if ok_row(c)], [{**{k: p[k] for k in keep}, "size": 100} for p in listed_puts if ok_row(p)]
    res = _nordic_x_refusals(_cycles_from_calls(usable, symbol, spot, stamp, currency=SEK, source=NORDIC_SOURCE, provenance=NORDIC_CHAIN.format(orderbook=orderbook), rights=NORDIC_RIGHTS_LABEL,
                                                missing="", venue="STOCKHOLM", underlying=symbol, no_window=no_window, today=today, week_expiries=[c["expiry"] for c in listed], identity=NORDIC_OPTION_IDENTITY, puts=usable_puts if saw_put else None, historical_volatility=historical_volatility), rows, listed, root, spot, today, stamp)
    return _monthly_refetch_failure(res, today, stamp, "STOCKHOLM") if refetch_failed else res

def _yahoo_regular_market_time(value: Any) -> str | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0: return None
    try: return iso(datetime.fromtimestamp(value, timezone.utc))
    except (ValueError, OverflowError, OSError): return None

def observe(symbol: str, today: date, stamp: str, orderbook: str | None = None) -> Observation | None:
    import yfinance as yf
    price = previous = currency = asof = None
    try:
        ticker = yf.Ticker(symbol); info = ticker.fast_info; price, previous, currency = _float(info.get("lastPrice")), _float(info.get("previousClose")), info.get("currency")
        try:
            if (rp := _float((meta := ticker.get_history_metadata()).get("regularMarketPrice"))) and rp > 0:
                price, currency, asof = rp, meta.get("currency") or currency, _yahoo_regular_market_time(meta.get("regularMarketTime"))
        except Exception: pass
    except Exception: price = None
    base = symbol.split(".")[0] if symbol.endswith(".ST") else symbol
    if price: quote = {"symbol": symbol, "display": base, "price": price, "previous_close": previous, "change_pct": (price / previous - 1) if previous else None, "currency": currency, "asof": asof, "fetched_at": iso(utc_now()), "source": "Yahoo Finance (unofficial, delayed)", "source_url": f"https://finance.yahoo.com/quote/{symbol}"}
    else:
        if not (fb := alpha_vantage_quote(symbol, stamp) if "." not in symbol else None): return None
        quote, price = fb, fb["price"]
    try:
        if "." not in symbol: return Observation(quote, symbol, us_cycles(symbol, price, today, stamp, historical_volatility=load_historical_volatility(symbol, quote.get("currency"), stamp)))
        if symbol.endswith(".ST"): return Observation(quote, symbol, nordic_options(symbol, base, price, today, stamp, orderbook, spot_currency=quote.get("currency"), historical_volatility=load_historical_volatility(symbol, quote.get("currency"), stamp)))
    except Exception: return Observation(quote, symbol, CyclesResult({c: {"unavailable": "期權鏈讀取失敗"} for c in CYCLES}, health=[core.health_entry("STOCKHOLM" if symbol.endswith(".ST") else "US", symbol, c, "READ_ERROR") for c in CYCLES]))
    return Observation(quote, symbol, {})

def _observe_safely(symbol: str, today: date, stamp: str, orderbook: str | None, deadline: float = math.inf) -> Observation | None:
    if time.monotonic() > deadline: return None
    try: return observe(symbol, today, stamp, orderbook)
    except Exception: return None

def collect(symbols: list[str], work: Callable[[str], Any], deadline: float) -> dict[str, Any]:
    pending, results, lock = list(reversed(symbols)), {}, threading.Lock()
    def worker() -> None:
        _LOCAL.deadline = deadline
        while True:
            with lock:
                if not pending or time.monotonic() > deadline: return
                sym = pending.pop()
            res = work(sym)
            with lock:
                if time.monotonic() <= deadline: results[sym] = res
    threads = [threading.Thread(target=worker, name=f"observe-{i}", daemon=True) for i in range(min(WORKERS, len(symbols)))]
    for t in threads: t.start()
    for t in threads: t.join(None if math.isinf(deadline) else max(0.0, deadline - time.monotonic()))
    with lock: return dict(results)

def build(now: datetime, deadline_seconds: float | None = None) -> dict[str, Any]:
    try: return _build(now, COLLECTION_DEADLINE_SECONDS if deadline_seconds is None else deadline_seconds)
    finally: _DEADLINE[0] = math.inf

def _build(now: datetime, deadline_seconds: float) -> dict[str, Any]:
    carry, started = _CARRY[0], time.monotonic(); deadline = _DEADLINE[0] = started + deadline_seconds; stamp = iso(now)
    broad = collect(["universe"], lambda _: broad_universe(now), started + deadline_seconds * DISCOVERY_SHARE).get("universe") or cached_universe(now)
    orderbooks: dict[str, str] = dict(broad.get("sweden") or {})
    symbols = list(dict.fromkeys(universe() + list(broad.get("us") or []) + list(orderbooks)))
    finished = collect(symbols, lambda s: _observe_safely(s, rules.exchange_date(now, "STOCKHOLM" if s.endswith(".ST") else "US"), stamp, orderbooks.get(s), deadline), deadline)
    quotes, options, all_health = {}, {}, []
    for sym in symbols:
        if (r := finished.get(sym)) is None: continue
        quotes[sym] = r[0]
        if r[2]: options[r[1]] = r[2]
        if ih := getattr(r, "health", None) or getattr(r[2], "health", None) or (r[3] if len(r) >= 4 else None): all_health.extend(ih)
    deduped: dict[tuple[str, str, str], bool] = {}
    chain_health = {v: {"read": 0, "healthy": 0, "expiry_list_error": 0, "empty_response": 0, "no_expiry": 0, "read_error": 0, "empty": 0} for v in ("US", "STOCKHOLM")}
    for item in all_health:
        if (v := item.get("venue")) not in chain_health: continue
        if (st := item.get("status")) in ("EXPIRY_LIST_ERROR", "EMPTY_RESPONSE", "NO_EXPIRY", "READ_ERROR", "EMPTY"): chain_health[v][st.lower()] += 1
        if item.get("read") and item.get("expiry"): k = (v, item["underlying"], item["expiry"]); deduped[k] = deduped.get(k, False) or bool(item.get("two_sided"))
    for (v, _, _), two_sided in deduped.items():
        chain_health[v]["read"] += 1
        if two_sided: chain_health[v]["healthy"] += 1
    if carry is not None:
        try: carry.update(options, all_health, now)
        except Exception: pass
    return {"schema": "v213-market-observations-v2", "generated_at": stamp, "quotes": quotes, "options": options, "note": "Delayed public observations; not an order, not a recommendation to trade.",
            "collection": {"underlyings": len(symbols), "unfinished": len(symbols) - len(finished), "deadline_seconds": deadline_seconds, "chain_health": chain_health}}

def main(argv: Iterable[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--output", type=Path, default=OUTPUT); ap.add_argument("--if-older-than-hours", type=float, default=0.0)
    ap.add_argument("--carry-state", type=Path, default=None); ap.add_argument("--no-carry", action="store_true")
    args = ap.parse_args(list(argv) if argv is not None else None); output_path, now = Path(args.output), utc_now()
    carry = None if args.no_carry else carry_forward.CarryForward(args.carry_state if args.carry_state is not None else carry_forward.default_state_path(output_path))
    if args.if_older_than_hours > 0 and output_path.exists():
        try:
            if (age := (now - datetime.strptime(json.loads(output_path.read_text("utf-8"))["generated_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)).total_seconds() / 3600) < args.if_older_than_hours:
                print(json.dumps({"status": "SKIPPED_FRESH", "age_hours": round(age, 1)})); return 0
        except (OSError, ValueError, KeyError): pass
    try: _CARRY[0] = carry; document = build(now)
    except Exception as error: print(json.dumps({"status": "FAILED", "error": type(error).__name__})); return 1
    finally: _CARRY[0] = None
    col = document["collection"]
    if col["underlyings"] and col["unfinished"] > col["underlyings"] * (1 - MIN_COMPLETED_SHARE): print(json.dumps({"status": "FAILED", "error": "DEADLINE_INCOMPLETE", **col})); return 1
    if len(document["quotes"]) < 10: print(json.dumps({"status": "FAILED", "error": "TOO_FEW_QUOTES", "quotes": len(document["quotes"])})); return 1
    ch = col.get("chain_health") or {}
    venues_data = {v: {"read": (ch.get(v) or {}).get("read", 0), "healthy": (ch.get(v) or {}).get("healthy", 0)} for v in ("US", "STOCKHOLM")}
    available = sum(1 for cycles in document["options"].values() for val in cycles.values() if "unavailable" not in val)
    if affected := [v for v, d in venues_data.items() if is_venue_coverage_depleted(d["read"], d["healthy"])]:
        print(json.dumps({"status": "FAILED", "error": "OPTION_TWO_SIDED_COVERAGE_LOW", "venues": venues_data, "affected_venues": affected, "quotes": len(document["quotes"]), "available_cycles": available, "previous_file_present": output_path.exists()}, ensure_ascii=False)); return 1
    core.atomic_write_json(output_path, document, ensure_ascii=False, allow_nan=False)
    if carry is not None: carry.save(now)
    print(json.dumps({"status": "OK", **col, "quotes": len(document["quotes"]), "option_underlyings": len(document["options"]), "option_observations": available, **({"carry_forward": carry.summary} if carry is not None else {}),
                      "sive": {c: ("AVAILABLE" if "unavailable" not in v else str(v["unavailable"])[:160]) for c, v in (document["options"].get("SIVE.ST") or {}).items() if isinstance(v, dict)}}, ensure_ascii=False)[:1500])
    return 0

if __name__ == "__main__": sys.exit(main())
