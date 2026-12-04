#!/usr/bin/env python3
"""T05 off-slot collector: Yahoo daily adjusted closes, ECB FX, market cap, returns & R06-R09 inputs."""
from __future__ import annotations

import argparse, http.client, json, math, re, ssl, statistics, sys, time, urllib.error, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))
import core_primitives as cp  # noqa: E402
import listing_lineage  # noqa: E402
import public_prices_provider_gate as price_gate  # noqa: E402
from adapters import ecb_fx_reference  # noqa: E402

LAYERS_PATH, ADR_MAP_PATH = ROOT / "config" / "bottleneck-layers-v3.json", ROOT / "config" / "option-adr-map-v1.json"
DEFAULT_OUTPUT = ROOT / "data" / "cache" / "prices" / "latest.json"
SEC_TICKERS_PATH = ROOT / "data" / "cache" / "v21" / "company_tickers_exchange.json"
SEC_FACTS_DIR = ROOT / "data" / "cache" / "v3" / "companyfacts"
CACHE_SCHEMA, SHARD_SCHEMA, PROVIDER_ID = "v346-prices-fx-v1", "v213-price-shard-v1", "yahoo_finance_daily_prices"
PRICE_SOURCE_LABEL = "Yahoo Finance adjusted daily close (unofficial)"
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) InvestorIntelligence/3.4.6"
BENCHMARKS, TARGET_CURRENCIES = ("QQQ", "SOXX"), ("TWD", "KRW", "JPY", "EUR", "SEK", "CAD", "GBP", "HKD", "AUD", "CHF", "INR", "SGD", "DKK", "NOK", "ISK")
ECB_DAILY_XML_URL = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"
ECB_DAILY_NS = "http://www.ecb.int/vocabulary/2002-08-01/eurofxref"
YAHOO_CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?period1={period1}&period2={period2}&interval=1d&events=div%2Csplits"
YAHOO_FX_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{pair}?range=5d&interval=1d"
MAX_RPS, MIN_INTERVAL_SECONDS, MAX_RETRIES, RETRY_BACKOFF_SECONDS = 2.0, 0.55, 3, (1.0, 2.0)
OUTLIER_MOVE_THRESHOLD, PRICE_SHARD_MAX_BYTES, MAX_CACHE_AGE = 0.60, 100_000, timedelta(days=4)
COMPATIBLE_PRICE_MARKETS = ("US", "TAIWAN", "SWEDEN", "EUROPE", "JAPAN", "KOREA", "UK", "HK", "CANADA")
SUFFIX_MARKET_CURRENCY: dict[str, tuple[str, str]] = {
    "": ("US", "USD"), ".TW": ("TAIWAN", "TWD"), ".TWO": ("TAIWAN", "TWD"), ".ST": ("SWEDEN", "SEK"),
    ".PA": ("EUROPE", "EUR"), ".AS": ("EUROPE", "EUR"), ".BR": ("EUROPE", "EUR"), ".MI": ("EUROPE", "EUR"),
    ".LS": ("EUROPE", "EUR"), ".IR": ("EUROPE", "EUR"), ".HE": ("EUROPE", "EUR"),
    ".DE": ("EUROPE", "EUR"), ".T": ("JAPAN", "JPY"), ".KS": ("KOREA", "KRW"), ".KQ": ("KOREA", "KRW"),
    ".TO": ("CANADA", "CAD"), ".L": ("UK", "GBP"), ".HK": ("HK", "HKD"),
    ".AX": ("AUSTRALIA", "AUD"), ".SW": ("SWITZERLAND", "CHF"), ".NS": ("INDIA", "INR"), ".SI": ("SINGAPORE", "SGD"),
    ".CO": ("DENMARK", "DKK"), ".OL": ("NORWAY", "NOK"), ".IC": ("ICELAND", "ISK"),
}
SHARES_TAGS = (("dei", "EntityCommonStockSharesOutstanding", "common_shares"), ("us-gaap", "CommonStockSharesOutstanding", "common_shares"),
               ("ifrs-full", "NumberOfSharesIssued", "common_shares"), ("us-gaap", "WeightedAverageNumberOfDilutedSharesOutstanding", "diluted_weighted_average"))
SPLIT_FACTORS = (2, 3, 4, 5, 10)
FetchFn = Callable[[str], tuple[bytes, str]]

def _utc_now() -> datetime: return cp.utc_now(floor_sec=True)
def _iso(dt: datetime) -> str: return cp.utc_iso(dt)
def _finite(val: Any) -> float | None: return cp.finite_float(val)
def _sha256_bytes(raw: bytes) -> str: return cp.sha256_hex(raw)
def _jd(obj: Any) -> str: return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False)

def hv_from_closes(closes: Sequence[float], per_year: int, n: int) -> float | None:
    xs = [c for c in closes[-(n + 1):]]
    if len(xs) < n + 1 or any(not (isinstance(c, (int, float)) and not isinstance(c, bool) and c > 0) for c in xs): return None
    return round(statistics.stdev([math.log(b / a) for a, b in zip(xs, xs[1:])]) * math.sqrt(per_year) * 100.0, 1)

def normalize_quote_currency(raw: Any, fallback: str = "USD") -> str:
    s = str(raw if raw is not None and str(raw).strip() else fallback).strip()
    return "GBX" if s in ("GBp", "GBx", "GBX") else s.upper()

def symbol_market_currency(symbol: str) -> tuple[str, str]:
    up = symbol.strip().upper()
    return SUFFIX_MARKET_CURRENCY.get("." + up.rsplit(".", 1)[1], ("US", "USD")) if "." in up else ("US", "USD")

def load_capturer_symbols(path: Path = LAYERS_PATH) -> list[str]:
    doc = json.loads(path.read_text(encoding="utf-8"))
    seen, out = set(), []
    for layer in doc.get("layers", []):
        for row in layer.get("capturers", []):
            if (sym := str(row["symbol"]).strip().upper()) and sym not in seen: seen.add(sym); out.append(sym)
    return out

def _pool_symbols(root: Path) -> list[str]:
    import active_pool
    return active_pool.symbols(root)

def load_adr_map(path: Path = ADR_MAP_PATH) -> dict[str, dict[str, Any]]:
    doc = json.loads(path.read_text(encoding="utf-8"))
    return {adr: {"listing": listing, "ratio": ratio, "name_zh": info.get("name_zh")}
            for listing, info in (doc.get("listings") or {}).items()
            if (adr := str(info["adr"]).strip().upper()) and (ratio := int(info["ratio"])) > 0}

class RateLimiter:
    def __init__(self, min_interval: float = MIN_INTERVAL_SECONDS, *, monotonic_fn: Callable[[], float] = time.monotonic, sleep_fn: Callable[[float], None] = time.sleep) -> None:
        self.min_interval, self._monotonic, self._sleep, self._last = max(0.0, float(min_interval)), monotonic_fn, sleep_fn, None
    def wait(self) -> None:
        now = self._monotonic()
        if self._last is not None and (gap := self.min_interval - (now - self._last)) > 0:
            self._sleep(gap); now = self._monotonic()
        self._last = now

def default_http_fetch(url: str, *, timeout: float = 30.0) -> tuple[bytes, str]:
    ctx = ssl.create_default_context()
    try:
        import certifi; ctx.load_verify_locations(cafile=certifi.where())
    except ImportError: pass
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json, application/xml, text/xml, */*"})
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
        return resp.read(), resp.headers.get("Content-Type", "application/octet-stream")

def bounded_fetch(url: str, fetch_fn: FetchFn, limiter: RateLimiter, *, max_retries: int = MAX_RETRIES, sleep_fn: Callable[[float], None] = time.sleep) -> tuple[bytes, str]:
    last_exc: Exception | None = None
    for attempt in range(max(1, max_retries)):
        limiter.wait()
        try: return fetch_fn(url)
        except urllib.error.HTTPError as exc:
            last_exc = exc
            if exc.code in (400, 401, 403, 404, 410): raise
        except (urllib.error.URLError, TimeoutError, http.client.HTTPException, OSError) as exc: last_exc = exc
        if attempt + 1 < max_retries: sleep_fn(RETRY_BACKOFF_SECONDS[min(attempt, len(RETRY_BACKOFF_SECONDS) - 1)])
    assert last_exc is not None
    raise last_exc

def parse_ecb_daily_xml(raw: bytes) -> tuple[str, dict[str, float]]:
    text = raw.decode("utf-8")
    if "<!DOCTYPE" in text.upper() or "<!ENTITY" in text.upper(): raise ValueError("ECB_XML_DTD_FORBIDDEN")
    date_cube = next((el for el in ET.fromstring(text).iter(f"{{{ECB_DAILY_NS}}}Cube") if el.attrib.get("time")), None)
    if date_cube is None: raise ValueError("ECB_XML_DATE_MISSING")
    as_of = str(date_cube.attrib["time"]).strip(); date.fromisoformat(as_of)
    rates: dict[str, float] = {"EUR": 1.0}
    for ch in date_cube:
        ccy = ch.attrib.get("currency", "").strip().upper()
        if re.fullmatch(r"[A-Z]{3}", ccy) and (val := cp.pos_float(ch.attrib.get("rate", "").strip(), allow_str=True)):
            rates[ccy] = val
    if "USD" not in rates: raise ValueError("ECB_XML_USD_MISSING")
    return as_of, rates

def sync_fx_to_pit_store(fx_doc: Mapping[str, Any], *, pit_conn: Any = None, db_path: Path | None = None) -> int:
    rates = ((fx_doc.get("fx") if isinstance(fx_doc.get("fx"), Mapping) else fx_doc) or {}).get("rates") if isinstance(fx_doc, Mapping) else None
    if not isinstance(rates, Mapping) or (pit_conn is None and db_path is None): return 0
    rows = [{"ccy": str(c).upper(), "rate_date": info["as_of"], "usd_per_unit": info["usd_per_unit"], "source_id": str(info.get("source") or "t05_fx")}
            for c, info in rates.items() if isinstance(info, Mapping) and cp.canonical_day(info.get("as_of")) and cp.pos_float(info.get("usd_per_unit")) is not None]
    if not rows: return 0
    import global_pit_store as gps
    if pit_conn is not None: return gps.upsert_fx_daily(pit_conn, rows)
    conn = gps.connect(db_path)
    try: return gps.upsert_fx_daily(conn, rows)
    finally: gps.close_safely(conn)

def fetch_fx_to_usd(*, now: datetime, fetch_fn: FetchFn, limiter: RateLimiter, currencies: Sequence[str] = TARGET_CURRENCIES, sleep_fn: Callable[[float], None] = time.sleep, pit_conn: Any = None) -> dict[str, Any]:
    retrieved_at = _iso(now)
    out_rates: dict[str, dict[str, Any]] = {"USD": {"usd_per_unit": 1.0, "as_of": now.date().isoformat(), "source": "identity", "source_url": None}}
    errors: dict[str, str] = {}
    eur_usd, ecb_as_of, ecb_cross, ecb_xml_date = None, None, {}, None
    try:
        rss_bytes, ctype = bounded_fetch(ecb_fx_reference.REQUEST_URL, fetch_fn, limiter, sleep_fn=sleep_fn)
        p = ecb_fx_reference.ECBFxReferenceAdapter().parse(rss_bytes, content_type=ctype, retrieved_at=retrieved_at, context={"request_url": ecb_fx_reference.REQUEST_URL}).records[0]["payload"]
        eur_usd, ecb_as_of = float(p["value"]), str(p["period"])
        out_rates["EUR"] = {"usd_per_unit": round(eur_usd, 8), "as_of": ecb_as_of, "source": "eu_ecb_fx_reference", "source_url": ecb_fx_reference.REQUEST_URL}
    except Exception as exc: errors["ecb_rss"] = type(exc).__name__
    try:
        ecb_xml_date, ecb_cross = parse_ecb_daily_xml(bounded_fetch(ECB_DAILY_XML_URL, fetch_fn, limiter, sleep_fn=sleep_fn)[0])
        if eur_usd is None and "USD" in ecb_cross:
            eur_usd, ecb_as_of = ecb_cross["USD"], ecb_xml_date
            out_rates["EUR"] = {"usd_per_unit": round(eur_usd, 8), "as_of": ecb_xml_date, "source": "eu_ecb_eurofxref_daily", "source_url": ECB_DAILY_XML_URL}
    except Exception as exc: errors["ecb_daily_xml"] = type(exc).__name__
    if cp.pos_float(eur_usd) and ecb_cross and (xml_usd := cp.pos_float(ecb_cross.get("USD", eur_usd))):
        for ccy in sorted(set(currencies) | set(ecb_cross)):
            if ccy not in out_rates and (pe := cp.pos_float(ecb_cross.get(ccy))):
                out_rates[ccy] = {"usd_per_unit": xml_usd / pe, "as_of": ecb_xml_date or ecb_as_of, "source": "eu_ecb_fx_reference_cross", "source_url": ECB_DAILY_XML_URL}
    for ccy in currencies:
        if ccy in out_rates: continue
        pair = f"{ccy}USD=X"
        try:
            parsed = parse_yahoo_chart(bounded_fetch(YAHOO_FX_URL.format(pair=urllib.parse.quote(pair, safe="")), fetch_fn, limiter, sleep_fn=sleep_fn)[0])
            if parsed["bars"]:
                ld, lr, _ = parsed["bars"][-1]
                out_rates[ccy] = {"usd_per_unit": round(lr, 10), "as_of": ld.isoformat(), "source": "yahoo_fx_fallback_unofficial", "source_url": f"https://finance.yahoo.com/quote/{pair}"}
            else: errors[ccy] = "YAHOO_FX_EMPTY"
        except Exception as exc: errors[ccy] = type(exc).__name__
    doc = {"base": "USD", "generated_at": retrieved_at, "ecb_as_of": ecb_as_of or ecb_xml_date, "rates": out_rates, "errors": errors}
    if pit_conn is not None: sync_fx_to_pit_store(doc, pit_conn=pit_conn)
    return doc

def parse_yahoo_chart(raw: bytes) -> dict[str, Any]:
    results = (json.loads(raw.decode("utf-8")).get("chart") or {}).get("result") or []
    if not results or not isinstance(results[0], dict): raise ValueError("YAHOO_CHART_EMPTY")
    res = results[0]; times, ind = res.get("timestamp") or [], res.get("indicators") or {}
    adj_list, quote_list = (ind.get("adjclose") or [{}])[0].get("adjclose"), (ind.get("quote") or [{}])[0].get("close")
    if adj_list is None: raise ValueError("ADJUSTED_HISTORY_UNAVAILABLE")
    if len(times) != len(adj_list) or len(times) > 4096: raise ValueError("MARKET_HISTORY_BOUND")
    by_day, missing = {}, 0
    for i, ts in enumerate(times):
        adj_v = cp.pos_float(adj_list[i]) if type(ts) is int else None
        if adj_v is None: missing += 1; continue
        rv = cp.pos_float(quote_list[i]) if isinstance(quote_list, list) and i < len(quote_list) else None
        by_day[datetime.fromtimestamp(ts, timezone.utc).date()] = (adj_v, rv)
    splits = {datetime.fromtimestamp(it["date"], timezone.utc).date(): {
        "date": datetime.fromtimestamp(it["date"], timezone.utc).date().isoformat(),
        "numerator": it.get("numerator"), "denominator": it.get("denominator"), "splitRatio": it.get("splitRatio")}
        for it in (((res.get("events") or {}).get("splits") or {}).values() if isinstance((res.get("events") or {}).get("splits"), dict) else [])
        if isinstance(it, dict) and type(it.get("date")) is int}
    return {"meta": res.get("meta") or {}, "bars": [(d, v[0], v[1]) for d, v in sorted(by_day.items())], "splits": splits, "missing_bars": missing}

def _qrec(reason: str, day: date, adj_move: float, raw_move: float, split_ev: Any) -> dict[str, Any]:
    return {"reason": reason, "date": day.isoformat(), "adj_move_pct": round(adj_move * 100.0, 2), "raw_move_pct": round(raw_move * 100.0, 2), "split_event": split_ev}

def _append_splits(bars, splits, verified):
    if bars:
        seen = {s["date"] for s in verified}
        verified += [ev for sd, ev in sorted(splits.items()) if bars[0][0] <= sd <= bars[-1][0] and ev["date"] not in seen]

def check_quarantine(bars: Sequence[tuple[date, float, float | None]], splits: Mapping[date, dict[str, Any]], *, threshold: float = OUTLIER_MOVE_THRESHOLD) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    verified: list[dict[str, Any]] = []
    for i in range(1, len(bars)):
        (_, pa, pr), (day, ca, cr) = bars[i - 1], bars[i]
        adj_m = abs(ca / pa - 1.0); raw_m = abs(cr / pr - 1.0) if (pr and cr) else adj_m
        ev = next((s for sd, s in splits.items() if abs((day - sd).days) <= 1), None)
        if adj_m > threshold: return _qrec("SPLIT_UNADJUSTED_OUTLIER" if ev else "OUTLIER_MOVE_GT_60PCT_NO_SPLIT", day, adj_m, raw_m, ev), verified
        if raw_m > threshold:
            if ev: verified.append(ev)
            else: return _qrec("OUTLIER_MOVE_GT_60PCT_NO_SPLIT", day, adj_m, raw_m, None), verified
    _append_splits(bars, splits, verified)
    return None, verified

def _near_split_factor(ratio: float, tol: float = 0.05) -> bool:
    return any(abs(ratio / k - 1.0) <= tol or abs(ratio * k - 1.0) <= tol for k in SPLIT_FACTORS)

def assess_outliers(bars: Sequence[tuple[date, float, float | None]], splits: Mapping[date, dict[str, Any]], *, threshold: float = OUTLIER_MOVE_THRESHOLD) -> tuple[dict[str, Any] | None, list[dict[str, Any]], list[dict[str, Any]]]:
    jumps, verified = [], []
    for i in range(1, len(bars)):
        (_, pa, pr), (day, ca, cr) = bars[i - 1], bars[i]
        adj_m, raw_m = abs(ca / pa - 1.0), abs(cr / pr - 1.0) if (pr and cr) else abs(ca / pa - 1.0)
        ev = next((s for sd, s in splits.items() if abs((day - sd).days) <= 1), None)
        if adj_m > threshold and ev: return _qrec("SPLIT_UNADJUSTED_OUTLIER", day, adj_m, raw_m, ev), jumps, verified
        if max(adj_m, raw_m) <= threshold: continue
        if raw_m > threshold and adj_m <= threshold and ev: verified.append(ev); continue
        if any(_near_split_factor(r) for r in ([ca / pa] + ([cr / pr] if (pr and cr) else []))):
            return _qrec("SPLIT_UNADJUSTED_OUTLIER", day, adj_m, raw_m, None), jumps, verified
        jumps.append({"date": day.isoformat(), "move_pct": round(((cr / pr - 1.0) if raw_m >= adj_m and pr and cr else ca / pa - 1.0) * 100.0, 2)})
    _append_splits(bars, splits, verified)
    return None, jumps, verified

def mask_jump_windows(metrics: dict[str, Any], jumps: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    out, dates = dict(metrics), [str(j["date"]) for j in jumps]
    for k in ("ret_6m", "ret_1y", "ret_2y"):
        if (st := out.get(k + "_start")) is not None and any(st <= d for d in dates): out[k] = None
    if out.get("ret_2y") is None: out["cagr_2y"] = None
    if out.get("drawdown_start") is not None and any(out["drawdown_start"] <= d for d in dates): out["max_drawdown_12m"] = None
    last = max(jumps, key=lambda j: str(j["date"]))
    out["outlier_note"] = f"含 {last['date']} 單日 {last['move_pct']:+.0f}%{f' 等 {len(jumps)} 次跳動' if len(jumps) > 1 else ''}，已查核"
    return out

def compute_returns_and_drawdown(bars: Sequence[tuple[date, float, float | None]], *, lineage: dict[str, Any] | None = None, requested_from: date | None = None) -> dict[str, Any]:
    adj_bars = [(d, a) for d, a, _ in bars]
    empty = {"asof": None, "price": None, "previous_close": None, "change_pct": None, "ret_6m": None, "ret_6m_start": None, "ret_1y": None,
             "ret_1y_start": None, "ret_2y": None, "ret_2y_start": None, "cagr_2y": None, "max_drawdown_12m": None, "drawdown_start": None, "long_term_basis": "UNAVAILABLE"}
    if not adj_bars: return empty
    last_day, last_adj = adj_bars[-1]
    lin = listing_lineage.long_term_returns(adj_bars, lineage, requested_from or listing_lineage.request_start(last_day, years=3))
    sl = listing_lineage.parse_date(lineage["regular_way_start"]) if lineage else None
    elig = [(d, c) for d, c in adj_bars if sl is None or d >= sl]
    if not elig: return empty
    anchor = lambda days: w[-1] if (w := [(d, c) for d, c in elig if d <= last_day - timedelta(days=days)]) and (last_day - elig[0][0]).days >= days - 5 else None
    a6, a1y, a2y = anchor(182), anchor(365), anchor(730)
    r6, r1y, r2y = (_finite(last_adj / a[1] - 1.0) if a else None for a in (a6, a1y, a2y))
    cagr2 = _finite((1.0 + r2y) ** 0.5 - 1.0) if (r2y is not None and r2y > -1.0) else None
    max_dd, dd_start = None, None
    if a1y and 360 <= (last_day - a1y[0]).days <= 370:
        dd_start, peak, worst = a1y[0].isoformat(), 0.0, 0.0
        for d, c in elig:
            if d >= a1y[0]:
                peak = max(peak, c)
                if peak > 0: worst = min(worst, (c - peak) / peak)
        max_dd = round(worst, 6)
    lr, pr = bars[-1][2], bars[-2][2] if len(bars) >= 2 else None
    dp = lr if lr is not None else last_adj
    pp = pr if (lr is not None and pr is not None) else (adj_bars[-2][1] if len(adj_bars) >= 2 else None)
    return {
        "asof": last_day.isoformat(), "price": round(dp, 6), "adjusted_close": round(last_adj, 6),
        "previous_close": round(pp, 6) if pp is not None else None,
        "change_pct": round((dp / pp - 1.0) * 100.0, 3) if (pp and pp > 0) else None,
        "ret_6m": round(r6, 6) if r6 is not None else None, "ret_6m_start": a6[0].isoformat() if a6 else None,
        "ret_1y": round(r1y, 6) if r1y is not None else None, "ret_1y_start": a1y[0].isoformat() if a1y else None,
        "ret_2y": round(r2y, 6) if r2y is not None else None, "ret_2y_start": a2y[0].isoformat() if a2y else None,
        "cagr_2y": round(cagr2, 6) if cagr2 is not None else None, "max_drawdown_12m": max_dd, "drawdown_start": dd_start,
        "long_term_basis": lin["long_term_basis"], "history_start": lin["history_start"], "history_request_start": lin["history_request_start"],
    }

def extract_sec_dei_shares(facts: Mapping[str, Any]) -> dict[str, Any] | None:
    ns_map = facts.get("facts")
    if not isinstance(ns_map, Mapping): return None
    for tax, tag, basis in SHARES_TAGS:
        best = None
        for r in ((ns_map.get(tax) or {}).get(tag) or {}).get("units", {}).get("shares") or []:
            if isinstance(r, Mapping) and (val := cp.pos_float(r.get("val"))) and cp.canonical_day(end := str(r.get("end") or "")) and cp.canonical_day(filed := str(r.get("filed") or "")):
                if best is None or (end, filed, val) > best: best = (end, filed, val)
        if best is not None:
            return {"shares": best[2], "asof": best[0], "filed": best[1], "tag": f"{tax}:{tag}", "basis": basis, "source": "SEC_EDGAR_DEI"}
    return None

def load_local_sec_shares(symbols: Sequence[str], *, tickers_path: Path = SEC_TICKERS_PATH, facts_dir: Path = SEC_FACTS_DIR) -> dict[str, dict[str, Any]]:
    if not tickers_path.is_file() or not facts_dir.is_dir(): return {}
    try: cik_map = {sym: cik for cik, sym, _, _ in cp.iter_sec_tickers(json.loads(tickers_path.read_text(encoding="utf-8")))}
    except (OSError, ValueError, KeyError, TypeError): return {}
    out: dict[str, dict[str, Any]] = {}
    for sym in symbols:
        if (cik := cik_map.get(sym.upper())) is None or not (fp := facts_dir / f"CIK{cik:010d}.json").is_file(): continue
        try:
            if info := extract_sec_dei_shares(json.loads(fp.read_text(encoding="utf-8"))): out[sym.upper()] = info
        except (OSError, ValueError): continue
    return out

def compute_market_cap(price_local: float | None, fx_usd_per_unit: float | None, shares_info: Mapping[str, Any] | None, *, adr_ratio: int | None = None) -> dict[str, Any]:
    raw_sh = cp.pos_float(shares_info.get("shares")) if shares_info else None
    if price_local is None or raw_sh is None:
        return {"market_cap_local": None, "market_cap_usd": None, "shares": None, "effective_shares": None, "shares_source": None, "adr_ratio": adr_ratio}
    basis = str(shares_info.get("basis") or "common_shares")
    eff = raw_sh / adr_ratio if (adr_ratio and adr_ratio > 1 and basis != "ads") else raw_sh
    cap_loc = round(price_local * eff, 2)
    return {"market_cap_local": cap_loc, "market_cap_usd": round(cap_loc * fx_usd_per_unit, 2) if cp.pos_float(fx_usd_per_unit) else None,
            "shares": raw_sh, "effective_shares": eff, "shares_asof": shares_info.get("asof"), "shares_basis": basis,
            "shares_source": shares_info.get("source") or shares_info.get("tag"), "adr_ratio": adr_ratio}

def collect_prices_fx(*, now: datetime | None = None, symbols: Sequence[str] | None = None, fetch_fn: FetchFn = default_http_fetch,
                      shares_map: Mapping[str, Mapping[str, Any]] | None = None, lineage_map: Mapping[str, dict[str, Any]] | None = None,
                      adr_map: Mapping[str, dict[str, Any]] | None = None, min_interval: float = MIN_INTERVAL_SECONDS,
                      monotonic_fn: Callable[[], float] = time.monotonic, sleep_fn: Callable[[float], None] = time.sleep, root: Path = ROOT, pit_conn: Any = None) -> dict[str, Any]:
    run_now = (now or _utc_now()).astimezone(timezone.utc).replace(microsecond=0)
    if not price_gate.price_provider_admitted(PROVIDER_ID, root, today=run_now.date()):
        raise price_gate.PublicPricesProviderError("YAHOO_PRICES_PROVIDER_NOT_ADMITTED")
    limiter = RateLimiter(min_interval, monotonic_fn=monotonic_fn, sleep_fn=sleep_fn)
    capturers = list(symbols) if symbols is not None else _pool_symbols(root)
    adrs = dict(adr_map) if adr_map is not None else load_adr_map(root / "config" / "option-adr-map-v1.json")
    if lineage_map is None:
        try: lineage_map = listing_lineage.load(root / "config" / "listing-lineage-v1.json")
        except Exception: lineage_map = {}
    local_shares = load_local_sec_shares(capturers, tickers_path=root / "data" / "cache" / "v21" / "company_tickers_exchange.json", facts_dir=root / "data" / "cache" / "v3" / "companyfacts")
    if shares_map: local_shares.update({k.upper(): dict(v) for k, v in shares_map.items()})
    fx_doc = fetch_fx_to_usd(now=run_now, fetch_fn=fetch_fn, limiter=limiter, sleep_fn=sleep_fn, pit_conn=pit_conn)
    if pit_conn is None and Path(root).resolve() != ROOT.resolve() and (pit_db := Path(root) / "data" / "cache" / "global_pit.sqlite").is_file():
        sync_fx_to_pit_store(fx_doc, db_path=pit_db)
    fx_rates, req_start = fx_doc["rates"], listing_lineage.request_start(run_now.date(), years=3)
    p2, p1 = int(run_now.timestamp()), int(datetime(req_start.year, req_start.month, req_start.day, tzinfo=timezone.utc).timestamp())

    def _fetch_one(sym: str) -> dict[str, Any]:
        mkt, def_ccy = symbol_market_currency(sym); url = YAHOO_CHART_URL.format(symbol=urllib.parse.quote(sym, safe=""), period1=p1, period2=p2)
        base_fail = lambda ccy, st, why, **extra: {"symbol": sym, "market": mkt, "currency": ccy, "price_state": "NO_QUOTE", "status": st, "reason": why,
                                                    "source": PRICE_SOURCE_LABEL, "source_url": f"https://finance.yahoo.com/quote/{sym}", **extra}
        try: raw, _ = bounded_fetch(url, fetch_fn, limiter, sleep_fn=sleep_fn); parsed = parse_yahoo_chart(raw)
        except Exception as exc: return base_fail(def_ccy, "FETCH_FAILED", type(exc).__name__)
        bars, ccy = parsed["bars"], normalize_quote_currency(parsed["meta"].get("currency"), def_ccy)
        if not bars: return base_fail(ccy, "EMPTY_HISTORY", "NO_BARS")
        quarantine, verified = check_quarantine(bars, parsed["splits"])
        jumps, last_jump = [], None
        if quarantine is not None and quarantine["reason"] == "OUTLIER_MOVE_GT_60PCT_NO_SPLIT":
            quarantine, jumps, verified = assess_outliers(bars, parsed["splits"])
            if quarantine is None and jumps and jumps[-1]["date"] == bars[-1][0].isoformat():
                last_jump, bars = jumps.pop(), bars[:-1]
        if quarantine is not None: return base_fail(ccy, "QUARANTINED", quarantine["reason"], quarantine=quarantine)
        metrics = compute_returns_and_drawdown(bars, lineage=lineage_map.get(sym), requested_from=req_start)
        if jumps: metrics = mask_jump_windows(metrics, jumps)
        if last_jump: metrics["outlier_note"] = (metrics.get("outlier_note", "") + "；" if jumps else "") + f"最新報價跳動未確認（{last_jump['date']} 單日 {last_jump['move_pct']:+.0f}%，沿用前一日收盤）"
        if metrics["asof"] is None or metrics["price"] is None: return base_fail(ccy, "NO_ELIGIBLE_BARS", "NO_ELIGIBLE_BARS")
        fx_e = fx_rates.get("GBP" if ccy == "GBX" else ccy)
        raw_fx = fx_e["usd_per_unit"] if fx_e else None
        fx_r = (round(raw_fx * 0.01, 10) if ccy == "GBX" else raw_fx) if raw_fx is not None else None
        adr_info = adrs.get(sym)
        mcap = compute_market_cap(metrics["price"], fx_r, local_shares.get(sym), adr_ratio=adr_info["ratio"] if adr_info else None)
        return {"symbol": sym, "market": mkt, "currency": ccy, "price_state": "QUOTED", "status": "OK", "source": PRICE_SOURCE_LABEL,
                "source_url": f"https://finance.yahoo.com/quote/{sym}", "source_sha256": _sha256_bytes(raw), "retrieved_at": _iso(run_now),
                "bar_count": len(bars), "missing_bars": parsed["missing_bars"], "splits": verified,
                **({"outlier_jumps": jumps + ([last_jump] if last_jump else [])} if (jumps or last_jump) else {}),
                **({"hv30": hv} if (hv := hv_from_closes([a for _, a, _ in bars], 252, 21)) is not None else {}),
                **metrics, "fx_usd_per_unit": fx_r, "closes_w": [[d.isoformat(), round(a, 4)] for d, a, _ in bars[::-1][:5 * 156:5][::-1]],
                "fx_source": fx_e["source"] if fx_e else None, "price_usd": round(metrics["price"] * fx_r, 6) if fx_r is not None else None,
                **mcap, **({"adr_underlying": adr_info["listing"], "adr_name_zh": adr_info.get("name_zh")} if adr_info else {})}

    benchmarks = {bm: _fetch_one(bm) for bm in BENCHMARKS}
    bm_fields = ("source", "source_url", "asof", "ret_6m", "ret_6m_start", "ret_1y", "ret_2y", "cagr_2y", "max_drawdown_12m", "drawdown_start")
    symbol_rows, quarantined = {}, []
    for sym in capturers:
        row = _fetch_one(sym)
        if row["price_state"] == "QUOTED":
            row["benchmarks"] = {n: {k: bm[k] for k in bm_fields} for n in BENCHMARKS if (bm := benchmarks.get(n) or {}).get("price_state") == "QUOTED"}
            for rel_k, bm_n in (("relative_qqq_6m", "QQQ"), ("relative_soxx_6m", "SOXX")):
                bm = row["benchmarks"].get(bm_n)
                row[rel_k] = round(row["ret_6m"] - bm["ret_6m"], 6) if (row.get("ret_6m") is not None and bm and bm.get("ret_6m") is not None) else None
        elif row.get("status") == "QUARANTINED": quarantined.append({"symbol": sym, **row["quarantine"]})
        symbol_rows[sym] = row
    quoted = sum(1 for r in symbol_rows.values() if r["price_state"] == "QUOTED")
    return {"schema": CACHE_SCHEMA, "generated_at": _iso(run_now), "age_stamp_epoch": int(run_now.timestamp()), "provider_id": PROVIDER_ID,
            "rights_status": price_gate.OPERATOR_ACCEPTED_STATUS, "audience": "all_friends", "fx": fx_doc, "benchmarks": benchmarks,
            "symbols": symbol_rows, "quarantined": quarantined,
            "summary": {"total_symbols": len(symbol_rows), "quoted": quoted, "no_quote": len(symbol_rows) - quoted, "quarantined": len(quarantined),
                        "benchmarks_quoted": sum(1 for b in benchmarks.values() if b["price_state"] == "QUOTED"), "fx_currencies": sorted(fx_rates),
                        "market_cap_populated": sum(1 for r in symbol_rows.values() if r.get("market_cap_usd") is not None)}}

def write_cache_atomic(path: Path, doc: Mapping[str, Any]) -> None:
    cp.atomic_write_bytes(path, _jd(doc).encode("utf-8"), fsync_dir=False)

_COMPACT_FULL = ("price_usd", "market_cap_usd", "ret_6m", "ret_6m_start", "ret_1y", "ret_2y", "cagr_2y", "max_drawdown_12m", "drawdown_start", "relative_qqq_6m", "relative_soxx_6m", "adr_ratio")
_COMPACT_MIN = ("price_usd", "market_cap_usd", "ret_6m", "ret_1y", "cagr_2y", "max_drawdown_12m")

def _compact_metric(row: Mapping[str, Any], *, minimal: bool = False) -> dict[str, Any]:
    if row.get("price_state") != "QUOTED": return {"price_state": "NO_QUOTE", "reason": row.get("reason") or row.get("status") or "NO_QUOTE"}
    return {"price_state": "QUOTED", **{k: row.get(k) for k in (_COMPACT_MIN if minimal else _COMPACT_FULL)},
            **({"outlier_note": row["outlier_note"]} if row.get("outlier_note") else {})}

def build_sealed_price_shards(cache_doc: Mapping[str, Any], now: datetime, *, max_bytes: int = PRICE_SHARD_MAX_BYTES, include_extended_markets: bool = False) -> tuple[dict[str, str], dict[str, Any]]:
    if cache_doc.get("schema") != CACHE_SCHEMA: return {}, {"reason": "SCHEMA_INVALID"}
    gen = cp.parse_utc_iso(str(cache_doc.get("generated_at") or ""), strict_z=True)
    if gen is None: return {}, {"reason": "TIMESTAMP_INVALID"}
    if not timedelta(minutes=-5) <= now.astimezone(timezone.utc) - gen <= MAX_CACHE_AGE: return {}, {"reason": "CACHE_STALE"}
    by_market: dict[str, list[dict[str, Any]]] = {}
    for sym, row in sorted((cache_doc.get("symbols") or {}).items()):
        by_market.setdefault(str(row.get("market") or symbol_market_currency(sym)[0]).upper(), []).append(row)
    for _, row in sorted((cache_doc.get("benchmarks") or {}).items()): by_market.setdefault("US", []).append(row)
    allowed, bodies, incomp, over = set(COMPATIBLE_PRICE_MARKETS), {}, [], []
    fx_c = {c: info.get("usd_per_unit") for c, info in sorted(((cache_doc.get("fx") or {}).get("rates") or {}).items()) if isinstance(info, Mapping) and info.get("usd_per_unit") is not None}
    for mkt, rows in sorted(by_market.items()):
        if not include_extended_markets and mkt not in allowed: incomp.append(mkt); continue
        rmap = {str(r["symbol"]).upper(): [r["price"], r.get("change_pct"), r.get("asof"), r.get("currency"), 0] for r in rows if r.get("price_state") == "QUOTED" and r.get("price") is not None}
        base = {"schema": SHARD_SCHEMA, "market": mkt, "generated_at": str(cache_doc["generated_at"]), "rights_status": price_gate.OPERATOR_ACCEPTED_STATUS,
                "audience": "all_friends", "sources": [{"id": "yahoo-daily-close", "url": "https://query1.finance.yahoo.com/v8/finance/chart/", "retrieved_at": str(cache_doc["generated_at"]), "sha256": _sha256_bytes(_jd(rmap).encode("utf-8")), "rows": len(rmap)}], "rows": rmap}
        chosen = None
        for mode in ("full", "minimal", "rows_only"):
            cand = dict(base) if mode == "rows_only" else {**base, "fx_usd_per_unit": fx_c, "metrics": {str(r["symbol"]).upper(): _compact_metric(r, minimal=(mode == "minimal")) for r in rows}}
            if len((enc := _jd(cand)).encode("utf-8")) <= max_bytes: chosen = enc; break
        if chosen is None: over.append(mkt)
        else: bodies[f"v213:prices:v1:{mkt}"] = chosen
    return bodies, {"shard_count": len(bodies), "shard_bytes": {k: len(v.encode("utf-8")) for k, v in bodies.items()}, "incompatible_markets": incomp, "oversized_markets": over}

def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="T05 off-slot Yahoo daily prices + ECB FX collector")
    ap.add_argument("--output", type=Path, default=DEFAULT_OUTPUT); ap.add_argument("--if-older-than-hours", type=float, default=None)
    args = ap.parse_args(argv)
    if args.if_older_than_hours is not None and args.output.is_file() and (age := (time.time() - args.output.stat().st_mtime) / 3600.0) < args.if_older_than_hours:
        print(json.dumps({"status": "SKIPPED_FRESH", "age_hours": round(age, 2)})); return 0
    now = _utc_now(); doc = collect_prices_fx(now=now); write_cache_atomic(args.output, doc); _, meta = build_sealed_price_shards(doc, now)
    if (pit_db := ROOT / "data" / "cache" / "global_pit.sqlite").is_file(): sync_fx_to_pit_store(doc, db_path=pit_db)
    print(json.dumps({"status": "OK", "generated_at": doc["generated_at"], "summary": doc["summary"], "shards": meta}, ensure_ascii=False, sort_keys=True))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
