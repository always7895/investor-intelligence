#!/usr/bin/env python3
"""T05 off-slot collector: Yahoo daily adjusted closes, ECB FX, market cap, returns & R06-R09 inputs.

Writes data/cache/prices/latest.json atomically with age stamp. Never blocks a publication slot.
- Universe: 61 capturers from config/bottleneck-layers-v3.json + benchmarks QQQ, SOXX.
- Rate limit: <= 2 req/s, bounded retries (<= 3).
- Quarantine: per-symbol outlier guard (single-day move > 60% without a split event, or unadjusted
  split jump > 60% in adjclose -> quarantined, named, NO_QUOTE in sealed output).
- FX: ECB reference rates via scripts/adapters/ecb_fx_reference.py (EUR/USD) + ECB daily XML
  cross-rates (KRW, JPY, SEK, CAD) + Yahoo TWDUSD=X fallback where ECB omits TWD.
- Market cap: price x SEC DEI shares (US) or exchange share count where available; ADR ratio from
  config/option-adr-map-v1.json applied (e.g. TSM 5:1 common shares -> ADS equivalent).
- Seal: v213:prices:v1:<MARKET> lazy shards <= 100 KB compatible with snapshot-seal.ts
  SNAPSHOT_LAZY_KEY_RE (US, TAIWAN, SWEDEN, EUROPE, JAPAN, KOREA, UK, HK; CANADA reported for T02).
"""
from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import math
import os
import re
import ssl
import statistics
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import listing_lineage  # noqa: E402
import public_prices_provider_gate as price_gate  # noqa: E402
from adapters import ecb_fx_reference  # noqa: E402

LAYERS_PATH = ROOT / "config" / "bottleneck-layers-v3.json"
ADR_MAP_PATH = ROOT / "config" / "option-adr-map-v1.json"
DEFAULT_OUTPUT = ROOT / "data" / "cache" / "prices" / "latest.json"
SEC_TICKERS_PATH = ROOT / "data" / "cache" / "v21" / "company_tickers_exchange.json"
SEC_FACTS_DIR = ROOT / "data" / "cache" / "v3" / "companyfacts"

CACHE_SCHEMA = "v346-prices-fx-v1"
SHARD_SCHEMA = "v213-price-shard-v1"
PROVIDER_ID = "yahoo_finance_daily_prices"
PRICE_SOURCE_LABEL = "Yahoo Finance adjusted daily close (unofficial)"
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) InvestorIntelligence/3.4.6"

BENCHMARKS = ("QQQ", "SOXX")
TARGET_CURRENCIES = ("TWD", "KRW", "JPY", "EUR", "SEK", "CAD")
ECB_DAILY_XML_URL = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"
ECB_DAILY_NS = "http://www.ecb.int/vocabulary/2002-08-01/eurofxref"

YAHOO_CHART_URL = (
    "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
    "?period1={period1}&period2={period2}&interval=1d&events=div%2Csplits"
)
YAHOO_FX_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{pair}?range=5d&interval=1d"

MAX_RPS = 2.0
MIN_INTERVAL_SECONDS = 0.55          # <= 2 req/s with safety cushion
MAX_RETRIES = 3
RETRY_BACKOFF_SECONDS = (1.0, 2.0)
OUTLIER_MOVE_THRESHOLD = 0.60        # day move > 60% without split -> quarantine
PRICE_SHARD_MAX_BYTES = 100_000      # hard <= 100 KB per sealed lazy shard
MAX_CACHE_AGE = timedelta(days=4)

# Exact markets accepted by cloud/src/v213/snapshot-seal.ts SNAPSHOT_LAZY_KEY_RE
COMPATIBLE_PRICE_MARKETS = ("US", "TAIWAN", "SWEDEN", "EUROPE", "JAPAN", "KOREA", "UK", "HK", "CANADA")

SUFFIX_MARKET_CURRENCY: dict[str, tuple[str, str]] = {
    "": ("US", "USD"),
    ".TW": ("TAIWAN", "TWD"),
    ".TWO": ("TAIWAN", "TWD"),
    ".ST": ("SWEDEN", "SEK"),
    ".PA": ("EUROPE", "EUR"),
    ".AS": ("EUROPE", "EUR"),
    ".BR": ("EUROPE", "EUR"),
    ".MI": ("EUROPE", "EUR"),
    ".DE": ("EUROPE", "EUR"),
    ".T": ("JAPAN", "JPY"),
    ".KS": ("KOREA", "KRW"),
    ".KQ": ("KOREA", "KRW"),
    ".TO": ("CANADA", "CAD"),
    ".L": ("UK", "GBP"),
    ".HK": ("HK", "HKD"),
}

SHARES_TAGS = (
    ("dei", "EntityCommonStockSharesOutstanding", "common_shares"),
    ("us-gaap", "CommonStockSharesOutstanding", "common_shares"),
    ("ifrs-full", "NumberOfSharesIssued", "common_shares"),
    ("us-gaap", "WeightedAverageNumberOfDilutedSharesOutstanding", "diluted_weighted_average"),
)

FetchFn = Callable[[str], tuple[bytes, str]]


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _finite(val: Any) -> float | None:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    f = float(val)
    return f if math.isfinite(f) else None


def hv_from_closes(closes: Sequence[float], per_year: int, n: int) -> float | None:
    """v3.5.8 U1: annualised sample standard deviation (percent, one decimal) of the last n log returns of positive closes; None without n + 1 of them. The same arithmetic as scripts/v358_u4.py."""
    xs = [c for c in closes[-(n + 1):]]
    if len(xs) < n + 1 or any(not (isinstance(c, (int, float)) and c > 0) for c in xs):
        return None
    r = [math.log(b / a) for a, b in zip(xs, xs[1:])]
    return round(statistics.stdev(r) * math.sqrt(per_year) * 100.0, 1)


def _sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _jd(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def symbol_market_currency(symbol: str) -> tuple[str, str]:
    up = symbol.strip().upper()
    if "." in up:
        suffix = "." + up.rsplit(".", 1)[1]
        if suffix in SUFFIX_MARKET_CURRENCY:
            return SUFFIX_MARKET_CURRENCY[suffix]
    return ("US", "USD")


def load_capturer_symbols(path: Path = LAYERS_PATH) -> list[str]:
    doc = json.loads(path.read_text(encoding="utf-8"))
    seen: set[str] = set()
    out: list[str] = []
    for layer in doc.get("layers", []):
        for row in layer.get("capturers", []):
            sym = str(row["symbol"]).strip().upper()
            if sym and sym not in seen:
                seen.add(sym)
                out.append(sym)
    return out


def _pool_symbols(root: Path) -> list[str]:
    """v3.5.9: the dynamic pool (data/cache/active_pool.json), else the static capturers; both give the same symbol list shape as load_capturer_symbols."""
    import active_pool
    return active_pool.symbols(root)


def load_adr_map(path: Path = ADR_MAP_PATH) -> dict[str, dict[str, Any]]:
    """Map ADR ticker (e.g. TSM, UMC, ASX) -> {listing, ratio, name_zh}."""
    doc = json.loads(path.read_text(encoding="utf-8"))
    out: dict[str, dict[str, Any]] = {}
    for listing, info in (doc.get("listings") or {}).items():
        adr = str(info["adr"]).strip().upper()
        ratio = int(info["ratio"])
        if adr and ratio > 0:
            out[adr] = {"listing": listing, "ratio": ratio, "name_zh": info.get("name_zh")}
    return out


class RateLimiter:
    """Enforces <= 2 req/s with injectable clock and sleeper for offline tests."""

    def __init__(
        self,
        min_interval: float = MIN_INTERVAL_SECONDS,
        *,
        monotonic_fn: Callable[[], float] = time.monotonic,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self.min_interval = max(0.0, float(min_interval))
        self._monotonic = monotonic_fn
        self._sleep = sleep_fn
        self._last: float | None = None

    def wait(self) -> None:
        now = self._monotonic()
        if self._last is not None:
            gap = self.min_interval - (now - self._last)
            if gap > 0:
                self._sleep(gap)
                now = self._monotonic()
        self._last = now


def default_http_fetch(url: str, *, timeout: float = 30.0) -> tuple[bytes, str]:
    """Stateless public HTTPS GET (no cookies, no credentials)."""
    ctx = ssl.create_default_context()
    try:
        import certifi
        ctx.load_verify_locations(cafile=certifi.where())
    except ImportError:
        pass
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/json, application/xml, text/xml, */*",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:  # noqa: S310 - fixed HTTPS endpoints
        ctype = resp.headers.get("Content-Type", "application/octet-stream")
        return resp.read(), ctype


def bounded_fetch(
    url: str,
    fetch_fn: FetchFn,
    limiter: RateLimiter,
    *,
    max_retries: int = MAX_RETRIES,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> tuple[bytes, str]:
    """Rate-limited fetch with bounded retries on transient errors only."""
    last_exc: Exception | None = None
    for attempt in range(max(1, max_retries)):
        limiter.wait()
        try:
            return fetch_fn(url)
        except urllib.error.HTTPError as exc:
            last_exc = exc
            if exc.code in (400, 401, 403, 404, 410):
                raise
        except (urllib.error.URLError, TimeoutError, http.client.HTTPException, OSError) as exc:
            last_exc = exc
        if attempt + 1 < max_retries:
            backoff = RETRY_BACKOFF_SECONDS[min(attempt, len(RETRY_BACKOFF_SECONDS) - 1)]
            sleep_fn(backoff)
    assert last_exc is not None
    raise last_exc


# --------------------------------------------------------------------------- FX (ECB + TWD fallback)
def parse_ecb_daily_xml(raw: bytes) -> tuple[str, dict[str, float]]:
    """Parse ECB eurofxref-daily.xml -> (as_of_date, {CCY: ccy_per_1_EUR})."""
    text = raw.decode("utf-8")
    upper = text.upper()
    if "<!DOCTYPE" in upper or "<!ENTITY" in upper:
        raise ValueError("ECB_XML_DTD_FORBIDDEN")
    root = ET.fromstring(text)
    date_cube = None
    for elem in root.iter(f"{{{ECB_DAILY_NS}}}Cube"):
        if elem.attrib.get("time"):
            date_cube = elem
            break
    if date_cube is None:
        raise ValueError("ECB_XML_DATE_MISSING")
    as_of = str(date_cube.attrib["time"]).strip()
    date.fromisoformat(as_of)
    rates: dict[str, float] = {"EUR": 1.0}
    for child in date_cube:
        ccy = child.attrib.get("currency", "").strip().upper()
        val_s = child.attrib.get("rate", "").strip()
        if not re.fullmatch(r"[A-Z]{3}", ccy):
            continue
        val = _finite(float(val_s))
        if val is not None and val > 0:
            rates[ccy] = val
    if "USD" not in rates:
        raise ValueError("ECB_XML_USD_MISSING")
    return as_of, rates


def fetch_fx_to_usd(
    *,
    now: datetime,
    fetch_fn: FetchFn,
    limiter: RateLimiter,
    currencies: Sequence[str] = TARGET_CURRENCIES,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Build {CCY: usd_per_1_ccy} using ECBFxReferenceAdapter (EUR/USD) + ECB daily XML cross rates.

    ECB does not publish TWD in its daily reference rates; for any requested currency missing from
    ECB (such as TWD), falls back to Yahoo FX chart (CCYUSD=X) explicitly labelled unofficial.
    """
    retrieved_at = _iso(now)
    out_rates: dict[str, dict[str, Any]] = {
        "USD": {"usd_per_unit": 1.0, "as_of": now.date().isoformat(), "source": "identity", "source_url": None},
    }
    errors: dict[str, str] = {}

    # 1. Authoritative EUR/USD via scripts/adapters/ecb_fx_reference.py
    eur_usd: float | None = None
    ecb_as_of: str | None = None
    try:
        rss_bytes, ctype = bounded_fetch(ecb_fx_reference.REQUEST_URL, fetch_fn, limiter, sleep_fn=sleep_fn)
        batch = ecb_fx_reference.ECBFxReferenceAdapter().parse(
            rss_bytes,
            content_type=ctype,
            retrieved_at=retrieved_at,
            context={"request_url": ecb_fx_reference.REQUEST_URL},
        )
        payload = batch.records[0]["payload"]
        eur_usd = float(payload["value"])
        ecb_as_of = str(payload["period"])
        out_rates["EUR"] = {
            "usd_per_unit": round(eur_usd, 8),
            "as_of": ecb_as_of,
            "source": "eu_ecb_fx_reference",
            "source_url": ecb_fx_reference.REQUEST_URL,
        }
    except Exception as exc:
        errors["ecb_rss"] = type(exc).__name__

    # 2. ECB daily XML cross rates (CCY per 1 EUR -> USD per 1 CCY = (USD/EUR) / (CCY/EUR))
    ecb_cross: dict[str, float] = {}
    ecb_xml_date: str | None = None
    try:
        xml_bytes, _ = bounded_fetch(ECB_DAILY_XML_URL, fetch_fn, limiter, sleep_fn=sleep_fn)
        ecb_xml_date, ecb_cross = parse_ecb_daily_xml(xml_bytes)
        if eur_usd is None and "USD" in ecb_cross:
            eur_usd = ecb_cross["USD"]
            ecb_as_of = ecb_xml_date
            out_rates["EUR"] = {
                "usd_per_unit": round(eur_usd, 8),
                "as_of": ecb_xml_date,
                "source": "eu_ecb_eurofxref_daily",
                "source_url": ECB_DAILY_XML_URL,
            }
    except Exception as exc:
        errors["ecb_daily_xml"] = type(exc).__name__

    if eur_usd is not None and not isinstance(eur_usd, bool) and math.isfinite(eur_usd) and eur_usd > 0 and ecb_cross:
        xml_usd = ecb_cross.get("USD", eur_usd)
        if isinstance(xml_usd, (int, float)) and not isinstance(xml_usd, bool) and math.isfinite(xml_usd) and xml_usd > 0:
            for ccy in sorted(set(currencies) | set(ecb_cross)):
                if ccy in out_rates:
                    continue
                per_eur = ecb_cross.get(ccy)
                if isinstance(per_eur, (int, float)) and not isinstance(per_eur, bool) and math.isfinite(per_eur) and per_eur > 0:
                    out_rates[ccy] = {
                        "usd_per_unit": xml_usd / per_eur,
                        "as_of": ecb_xml_date or ecb_as_of,
                        "source": "eu_ecb_fx_reference_cross",
                        "source_url": ECB_DAILY_XML_URL,
                    }

    # 3. Fallback for currencies omitted by ECB (e.g. TWD -> Yahoo TWDUSD=X)
    for ccy in currencies:
        if ccy in out_rates:
            continue
        pair = f"{ccy}USD=X"
        url = YAHOO_FX_URL.format(pair=urllib.parse.quote(pair, safe=""))
        try:
            raw, _ = bounded_fetch(url, fetch_fn, limiter, sleep_fn=sleep_fn)
            parsed = parse_yahoo_chart(raw)
            if parsed["bars"]:
                last_day, last_rate, _ = parsed["bars"][-1]
                out_rates[ccy] = {
                    "usd_per_unit": round(last_rate, 10),
                    "as_of": last_day.isoformat(),
                    "source": "yahoo_fx_fallback_unofficial",
                    "source_url": f"https://finance.yahoo.com/quote/{pair}",
                }
            else:
                errors[ccy] = "YAHOO_FX_EMPTY"
        except Exception as exc:
            errors[ccy] = type(exc).__name__

    return {
        "base": "USD",
        "generated_at": retrieved_at,
        "ecb_as_of": ecb_as_of or ecb_xml_date,
        "rates": out_rates,
        "errors": errors,
    }


# --------------------------------------------------------------------------- Yahoo Chart Parsing & Quarantine
def parse_yahoo_chart(raw: bytes) -> dict[str, Any]:
    """Parse Yahoo v8 chart JSON into sorted (date, adjclose, raw_close) bars + split events."""
    doc = json.loads(raw.decode("utf-8"))
    results = (doc.get("chart") or {}).get("result") or []
    if not results or not isinstance(results[0], dict):
        raise ValueError("YAHOO_CHART_EMPTY")
    result = results[0]
    meta = result.get("meta") or {}
    times = result.get("timestamp") or []
    indicators = result.get("indicators") or {}
    adj_list = (indicators.get("adjclose") or [{}])[0].get("adjclose")
    quote_list = (indicators.get("quote") or [{}])[0].get("close")
    if adj_list is None:
        raise ValueError("ADJUSTED_HISTORY_UNAVAILABLE")
    if len(times) != len(adj_list) or len(times) > 4096:
        raise ValueError("MARKET_HISTORY_BOUND")

    by_day: dict[date, tuple[float, float | None]] = {}
    missing_bars = 0
    for idx, ts in enumerate(times):
        if type(ts) is not int:
            missing_bars += 1
            continue
        adj_v = _finite(adj_list[idx])
        if adj_v is None or adj_v <= 0:
            missing_bars += 1
            continue
        raw_v = None
        if isinstance(quote_list, list) and idx < len(quote_list):
            rv = _finite(quote_list[idx])
            if rv is not None and rv > 0:
                raw_v = rv
        day = datetime.fromtimestamp(ts, timezone.utc).date()
        by_day[day] = (adj_v, raw_v)

    bars = [(d, vals[0], vals[1]) for d, vals in sorted(by_day.items())]

    splits: dict[date, dict[str, Any]] = {}
    raw_splits = ((result.get("events") or {}).get("splits") or {})
    if isinstance(raw_splits, dict):
        for item in raw_splits.values():
            if not isinstance(item, dict):
                continue
            st = item.get("date")
            if type(st) is int:
                sday = datetime.fromtimestamp(st, timezone.utc).date()
                splits[sday] = {
                    "date": sday.isoformat(),
                    "numerator": item.get("numerator"),
                    "denominator": item.get("denominator"),
                    "splitRatio": item.get("splitRatio"),
                }

    return {
        "meta": meta,
        "bars": bars,
        "splits": splits,
        "missing_bars": missing_bars,
    }


def check_quarantine(
    bars: Sequence[tuple[date, float, float | None]],
    splits: Mapping[date, dict[str, Any]],
    *,
    threshold: float = OUTLIER_MOVE_THRESHOLD,
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """Check consecutive trading-day moves for unsplit outliers (> 60%) or unadjusted splits.

    Returns (quarantine_record_or_None, verified_splits_list).
    """
    verified_splits: list[dict[str, Any]] = []
    split_days = list(splits.keys())

    def _split_near(day: date) -> dict[str, Any] | None:
        for sd in split_days:
            if abs((day - sd).days) <= 1:
                return splits[sd]
        return None

    for i in range(1, len(bars)):
        _, prev_adj, prev_raw = bars[i - 1]
        cur_day, cur_adj, cur_raw = bars[i]
        adj_move = abs(cur_adj / prev_adj - 1.0)
        raw_move = abs(cur_raw / prev_raw - 1.0) if (prev_raw and cur_raw) else adj_move
        split_ev = _split_near(cur_day)

        if adj_move > threshold:
            reason = "SPLIT_UNADJUSTED_OUTLIER" if split_ev else "OUTLIER_MOVE_GT_60PCT_NO_SPLIT"
            return ({
                "reason": reason,
                "date": cur_day.isoformat(),
                "adj_move_pct": round(adj_move * 100.0, 2),
                "raw_move_pct": round(raw_move * 100.0, 2),
                "split_event": split_ev,
            }, verified_splits)

        if raw_move > threshold:
            if split_ev:
                verified_splits.append(split_ev)
            else:
                return ({
                    "reason": "OUTLIER_MOVE_GT_60PCT_NO_SPLIT",
                    "date": cur_day.isoformat(),
                    "adj_move_pct": round(adj_move * 100.0, 2),
                    "raw_move_pct": round(raw_move * 100.0, 2),
                    "split_event": None,
                }, verified_splits)

    # Also include split events that occurred cleanly inside the bar span
    if bars:
        first_d, last_d = bars[0][0], bars[-1][0]
        seen_dates = {s["date"] for s in verified_splits}
        for sd, ev in sorted(splits.items()):
            if first_d <= sd <= last_d and ev["date"] not in seen_dates:
                verified_splits.append(ev)

    return None, verified_splits


SPLIT_FACTORS = (2, 3, 4, 5, 10)


def _near_split_factor(ratio: float, tol: float = 0.05) -> bool:
    """A day ratio close to k or 1/k (k in 2,3,4,5,10) reads as an unadjusted split or reverse split."""
    return any(abs(ratio / k - 1.0) <= tol or abs(ratio * k - 1.0) <= tol for k in SPLIT_FACTORS)


def assess_outliers(
    bars: Sequence[tuple[date, float, float | None]],
    splits: Mapping[date, dict[str, Any]],
    *,
    threshold: float = OUTLIER_MOVE_THRESHOLD,
) -> tuple[dict[str, Any] | None, list[dict[str, Any]], list[dict[str, Any]]]:
    """Scan ALL bars. Returns (quarantine or None, unexplained jumps, verified splits).
    Quarantine (SPLIT_UNADJUSTED_OUTLIER) when any adj move > threshold sits next to a listed split, or an unexplained jump has
    a split-factor ratio. Every other unexplained jump is returned for window masking."""
    jumps: list[dict[str, Any]] = []
    verified: list[dict[str, Any]] = []
    for i in range(1, len(bars)):
        (_, prev_adj, prev_raw), (day, adj, raw) = bars[i - 1], bars[i]
        adj_move = abs(adj / prev_adj - 1.0)
        raw_move = abs(raw / prev_raw - 1.0) if (prev_raw and raw) else adj_move
        split_ev = next((ev for sd, ev in splits.items() if abs((day - sd).days) <= 1), None)
        if adj_move > threshold and split_ev:
            return ({"reason": "SPLIT_UNADJUSTED_OUTLIER", "date": day.isoformat(), "adj_move_pct": round(adj_move * 100.0, 2),
                     "raw_move_pct": round(raw_move * 100.0, 2), "split_event": split_ev}, jumps, verified)
        if max(adj_move, raw_move) <= threshold:
            continue
        if raw_move > threshold and adj_move <= threshold and split_ev:
            verified.append(split_ev)
            continue
        ratios = [adj / prev_adj] + ([raw / prev_raw] if (prev_raw and raw) else [])
        if any(_near_split_factor(r) for r in ratios):
            return ({"reason": "SPLIT_UNADJUSTED_OUTLIER", "date": day.isoformat(), "adj_move_pct": round(adj_move * 100.0, 2),
                     "raw_move_pct": round(raw_move * 100.0, 2), "split_event": None}, jumps, verified)
        signed = (raw / prev_raw - 1.0) if raw_move >= adj_move and prev_raw and raw else adj / prev_adj - 1.0
        jumps.append({"date": day.isoformat(), "move_pct": round(signed * 100.0, 2)})
    if bars:
        seen = {v["date"] for v in verified}
        verified += [ev for sd, ev in sorted(splits.items()) if bars[0][0] <= sd <= bars[-1][0] and ev["date"] not in seen]
    return None, jumps, verified


def mask_jump_windows(metrics: dict[str, Any], jumps: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Null only the returns whose window [start, asof] contains a jump; keep price; add the 已查核 note."""
    out = dict(metrics)
    dates = [str(j["date"]) for j in jumps]
    for key in ("ret_6m", "ret_1y", "ret_2y"):
        start = out.get(key + "_start")
        if start is not None and any(start <= d for d in dates):   # a window that STARTS on a jump day holds the jump
            out[key] = None
    if out.get("ret_2y") is None:
        out["cagr_2y"] = None
    if out.get("drawdown_start") is not None and any(out["drawdown_start"] <= d for d in dates):
        out["max_drawdown_12m"] = None
    last = max(jumps, key=lambda j: str(j["date"]))   # the note names the LATEST jump (the one the since-jump return starts after), and says when there were more
    out["outlier_note"] = f"含 {last['date']} 單日 {last['move_pct']:+.0f}%{f' 等 {len(jumps)} 次跳動' if len(jumps) > 1 else ''}，已查核"
    return out


# --------------------------------------------------------------------------- Return Math & R06-R09
def compute_returns_and_drawdown(
    bars: Sequence[tuple[date, float, float | None]],
    *,
    lineage: dict[str, Any] | None = None,
    requested_from: date | None = None,
) -> dict[str, Any]:
    """Compute 6M/1Y/2Y returns, 2Y CAGR, 12M max drawdown and aligned dates from adjusted bars."""
    adj_bars = [(d, adj) for d, adj, _ in bars]
    if not adj_bars:
        return {
            "asof": None, "price": None, "previous_close": None, "change_pct": None,
            "ret_6m": None, "ret_6m_start": None, "ret_1y": None, "ret_1y_start": None,
            "ret_2y": None, "ret_2y_start": None, "cagr_2y": None,
            "max_drawdown_12m": None, "drawdown_start": None,
            "long_term_basis": "UNAVAILABLE",
        }

    last_day, last_adj = adj_bars[-1]
    req_start = requested_from or listing_lineage.request_start(last_day, years=3)
    lin = listing_lineage.long_term_returns(adj_bars, lineage, req_start)

    start_limit = listing_lineage.parse_date(lineage["regular_way_start"]) if lineage else None
    eligible = [(d, c) for d, c in adj_bars if start_limit is None or d >= start_limit]
    if not eligible:
        return {
            "asof": None, "price": None, "previous_close": None, "change_pct": None,
            "ret_6m": None, "ret_6m_start": None, "ret_1y": None, "ret_1y_start": None,
            "ret_2y": None, "ret_2y_start": None, "cagr_2y": None,
            "max_drawdown_12m": None, "drawdown_start": None,
            "long_term_basis": "UNAVAILABLE",
        }

    first_day = eligible[0][0]

    def _anchor(days: int) -> tuple[date, float] | None:
        target = last_day - timedelta(days=days)
        window = [(d, c) for d, c in eligible if d <= target]
        if not window or (last_day - first_day).days < days - 5:
            return None
        return window[-1]

    a6 = _anchor(182)
    a1y = _anchor(365)
    a2y = _anchor(730)

    ret_6m = _finite(last_adj / a6[1] - 1.0) if a6 else None
    ret_1y = _finite(last_adj / a1y[1] - 1.0) if a1y else None
    ret_2y = _finite(last_adj / a2y[1] - 1.0) if a2y else None
    cagr_2y = _finite((1.0 + ret_2y) ** 0.5 - 1.0) if (ret_2y is not None and ret_2y > -1.0) else None

    # 12M max drawdown over [drawdown_start, last_day], aligned to validated_rule_engine (360..370d)
    max_dd: float | None = None
    dd_start: str | None = None
    if a1y and 360 <= (last_day - a1y[0]).days <= 370:
        dd_start = a1y[0].isoformat()
        peak = 0.0
        worst = 0.0
        for d, c in eligible:
            if d < a1y[0]:
                continue
            if c > peak:
                peak = c
            if peak > 0:
                dd = (c - peak) / peak
                if dd < worst:
                    worst = dd
        max_dd = round(worst, 6)

    # Display price uses raw close of last day when available (exact market quote), else adjclose
    last_raw = bars[-1][2]
    prev_raw = bars[-2][2] if len(bars) >= 2 else None
    display_price = last_raw if last_raw is not None else last_adj
    prev_price = prev_raw if (last_raw is not None and prev_raw is not None) else (adj_bars[-2][1] if len(adj_bars) >= 2 else None)
    change_pct = round((display_price / prev_price - 1.0) * 100.0, 3) if (prev_price and prev_price > 0) else None

    return {
        "asof": last_day.isoformat(),
        "price": round(display_price, 6),
        "adjusted_close": round(last_adj, 6),
        "previous_close": round(prev_price, 6) if prev_price is not None else None,
        "change_pct": change_pct,
        "ret_6m": round(ret_6m, 6) if ret_6m is not None else None,
        "ret_6m_start": a6[0].isoformat() if a6 else None,
        "ret_1y": round(ret_1y, 6) if ret_1y is not None else None,
        "ret_1y_start": a1y[0].isoformat() if a1y else None,
        "ret_2y": round(ret_2y, 6) if ret_2y is not None else None,
        "ret_2y_start": a2y[0].isoformat() if a2y else None,
        "cagr_2y": round(cagr_2y, 6) if cagr_2y is not None else None,
        "max_drawdown_12m": max_dd,
        "drawdown_start": dd_start,
        "long_term_basis": lin["long_term_basis"],
        "history_start": lin["history_start"],
        "history_request_start": lin["history_request_start"],
    }


# --------------------------------------------------------------------------- SEC DEI Shares & Market Cap
def extract_sec_dei_shares(facts: Mapping[str, Any]) -> dict[str, Any] | None:
    """Extract latest valid share count from SEC EDGAR companyfacts JSON (DEI first)."""
    ns_map = facts.get("facts")
    if not isinstance(ns_map, Mapping):
        return None
    for taxonomy, tag, basis in SHARES_TAGS:
        units = ((ns_map.get(taxonomy) or {}).get(tag) or {}).get("units") or {}
        rows = units.get("shares") or []
        best: tuple[str, str, float] | None = None
        for row in rows:
            if not isinstance(row, Mapping):
                continue
            val = _finite(row.get("val"))
            end = str(row.get("end") or "")
            filed = str(row.get("filed") or "")
            if val is None or val <= 0 or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", end) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", filed):
                continue
            cand = (end, filed, val)
            if best is None or (cand[0], cand[1]) > (best[0], best[1]):
                best = cand
        if best is not None:
            return {
                "shares": best[2],
                "asof": best[0],
                "filed": best[1],
                "tag": f"{taxonomy}:{tag}",
                "basis": basis,
                "source": "SEC_EDGAR_DEI",
            }
    return None


def load_local_sec_shares(
    symbols: Sequence[str],
    *,
    tickers_path: Path = SEC_TICKERS_PATH,
    facts_dir: Path = SEC_FACTS_DIR,
) -> dict[str, dict[str, Any]]:
    """Read locally cached SEC companyfacts DEI shares (zero network)."""
    if not tickers_path.is_file() or not facts_dir.is_dir():
        return {}
    try:
        doc = json.loads(tickers_path.read_text(encoding="utf-8"))
        fields = doc["fields"]
        cik_map = {str(dict(zip(fields, r))["ticker"]).upper(): int(dict(zip(fields, r))["cik"]) for r in doc["data"]}
    except (OSError, ValueError, KeyError, TypeError):
        return {}
    out: dict[str, dict[str, Any]] = {}
    for sym in symbols:
        cik = cik_map.get(sym.upper())
        if cik is None:
            continue
        fp = facts_dir / f"CIK{cik:010d}.json"
        if not fp.is_file():
            continue
        try:
            info = extract_sec_dei_shares(json.loads(fp.read_text(encoding="utf-8")))
            if info:
                out[sym.upper()] = info
        except (OSError, ValueError):
            continue
    return out


def compute_market_cap(
    price_local: float | None,
    fx_usd_per_unit: float | None,
    shares_info: Mapping[str, Any] | None,
    *,
    adr_ratio: int | None = None,
) -> dict[str, Any]:
    """Compute market cap in local currency and USD, applying ADR ratio when SEC shares are common shares."""
    if price_local is None or not shares_info:
        return {
            "market_cap_local": None,
            "market_cap_usd": None,
            "shares": None,
            "effective_shares": None,
            "shares_source": None,
            "adr_ratio": adr_ratio,
        }
    raw_shares = _finite(shares_info.get("shares"))
    if raw_shares is None or raw_shares <= 0:
        return {
            "market_cap_local": None,
            "market_cap_usd": None,
            "shares": None,
            "effective_shares": None,
            "shares_source": None,
            "adr_ratio": adr_ratio,
        }
    basis = str(shares_info.get("basis") or "common_shares")
    # For an ADR (e.g. TSM 1 ADS = 5 common shares), SEC 20-F reports common shares while price is per ADS.
    effective_shares = raw_shares / adr_ratio if (adr_ratio and adr_ratio > 1 and basis != "ads") else raw_shares
    cap_local = round(price_local * effective_shares, 2)
    cap_usd = round(cap_local * fx_usd_per_unit, 2) if (fx_usd_per_unit is not None and fx_usd_per_unit > 0) else None
    return {
        "market_cap_local": cap_local,
        "market_cap_usd": cap_usd,
        "shares": raw_shares,
        "effective_shares": effective_shares,
        "shares_asof": shares_info.get("asof"),
        "shares_basis": basis,
        "shares_source": shares_info.get("source") or shares_info.get("tag"),
        "adr_ratio": adr_ratio,
    }


# --------------------------------------------------------------------------- Main Collection Orchestration
def collect_prices_fx(
    *,
    now: datetime | None = None,
    symbols: Sequence[str] | None = None,
    fetch_fn: FetchFn = default_http_fetch,
    shares_map: Mapping[str, Mapping[str, Any]] | None = None,
    lineage_map: Mapping[str, dict[str, Any]] | None = None,
    adr_map: Mapping[str, dict[str, Any]] | None = None,
    min_interval: float = MIN_INTERVAL_SECONDS,
    monotonic_fn: Callable[[], float] = time.monotonic,
    sleep_fn: Callable[[float], None] = time.sleep,
    root: Path = ROOT,
) -> dict[str, Any]:
    """Collect 2y daily adjusted closes, ECB FX, market caps, returns & R06-R09 inputs."""
    run_now = (now or _utc_now()).astimezone(timezone.utc).replace(microsecond=0)
    if not price_gate.price_provider_admitted(PROVIDER_ID, root, today=run_now.date()):
        raise price_gate.PublicPricesProviderError("YAHOO_PRICES_PROVIDER_NOT_ADMITTED")

    limiter = RateLimiter(min_interval, monotonic_fn=monotonic_fn, sleep_fn=sleep_fn)
    capturers = list(symbols) if symbols is not None else _pool_symbols(root)
    adrs = dict(adr_map) if adr_map is not None else load_adr_map(root / "config" / "option-adr-map-v1.json")
    if lineage_map is None:
        try:
            lineage_map = listing_lineage.load(root / "config" / "listing-lineage-v1.json")
        except Exception:
            lineage_map = {}
    local_shares = load_local_sec_shares(capturers, tickers_path=root / "data" / "cache" / "v21" / "company_tickers_exchange.json", facts_dir=root / "data" / "cache" / "v3" / "companyfacts")   # v3.5.8 (Neon R1 F4): the run root, not the module default
    if shares_map:
        for k, v in shares_map.items():
            local_shares[k.upper()] = dict(v)

    fx_doc = fetch_fx_to_usd(now=run_now, fetch_fn=fetch_fn, limiter=limiter, sleep_fn=sleep_fn)
    fx_rates = fx_doc["rates"]

    period2 = int(run_now.timestamp())
    req_start = listing_lineage.request_start(run_now.date(), years=3)
    period1 = int(datetime(req_start.year, req_start.month, req_start.day, tzinfo=timezone.utc).timestamp())

    def _fetch_one(sym: str) -> dict[str, Any]:
        market, default_ccy = symbol_market_currency(sym)
        url = YAHOO_CHART_URL.format(symbol=urllib.parse.quote(sym, safe=""), period1=period1, period2=period2)
        try:
            raw, _ = bounded_fetch(url, fetch_fn, limiter, sleep_fn=sleep_fn)
            parsed = parse_yahoo_chart(raw)
        except Exception as exc:
            return {
                "symbol": sym, "market": market, "currency": default_ccy,
                "price_state": "NO_QUOTE", "status": "FETCH_FAILED", "reason": type(exc).__name__,
                "source": PRICE_SOURCE_LABEL, "source_url": f"https://finance.yahoo.com/quote/{sym}",
            }

        bars = parsed["bars"]
        meta = parsed["meta"]
        ccy = str(meta.get("currency") or default_ccy).strip().upper()
        if not bars:
            return {
                "symbol": sym, "market": market, "currency": ccy,
                "price_state": "NO_QUOTE", "status": "EMPTY_HISTORY", "reason": "NO_BARS",
                "source": PRICE_SOURCE_LABEL, "source_url": f"https://finance.yahoo.com/quote/{sym}",
            }

        quarantine, verified_splits = check_quarantine(bars, parsed["splits"])
        jumps: list[dict[str, Any]] = []
        last_jump: dict[str, Any] | None = None
        if quarantine is not None and quarantine["reason"] == "OUTLIER_MOVE_GT_60PCT_NO_SPLIT":
            # Never drop the whole symbol for an unexplained jump: keep the last close, mask only the windows containing it.
            quarantine, jumps, verified_splits = assess_outliers(bars, parsed["splits"])
            if quarantine is None and jumps and jumps[-1]["date"] == bars[-1][0].isoformat():
                last_jump = jumps.pop()   # a jump on the latest bar is unconfirmed: price stays the previous close
                bars = bars[:-1]
        if quarantine is not None:
            return {
                "symbol": sym, "market": market, "currency": ccy,
                "price_state": "NO_QUOTE", "status": "QUARANTINED",
                "reason": quarantine["reason"], "quarantine": quarantine,
                "source": PRICE_SOURCE_LABEL, "source_url": f"https://finance.yahoo.com/quote/{sym}",
            }

        metrics = compute_returns_and_drawdown(bars, lineage=lineage_map.get(sym), requested_from=req_start)
        if jumps:
            metrics = mask_jump_windows(metrics, jumps)
        if last_jump:
            metrics["outlier_note"] = (metrics.get("outlier_note", "") + "；" if jumps else "") +                 f"最新報價跳動未確認（{last_jump['date']} 單日 {last_jump['move_pct']:+.0f}%，沿用前一日收盤）"
        if metrics["asof"] is None or metrics["price"] is None:
            return {
                "symbol": sym, "market": market, "currency": ccy,
                "price_state": "NO_QUOTE", "status": "NO_ELIGIBLE_BARS", "reason": "NO_ELIGIBLE_BARS",
                "source": PRICE_SOURCE_LABEL, "source_url": f"https://finance.yahoo.com/quote/{sym}",
            }

        fx_entry = fx_rates.get(ccy)
        fx_rate = fx_entry["usd_per_unit"] if fx_entry else None
        price_usd = round(metrics["price"] * fx_rate, 6) if fx_rate is not None else None
        adr_info = adrs.get(sym)
        adr_ratio = adr_info["ratio"] if adr_info else None
        mcap = compute_market_cap(metrics["price"], fx_rate, local_shares.get(sym), adr_ratio=adr_ratio)

        return {
            "symbol": sym,
            "market": market,
            "currency": ccy,
            "price_state": "QUOTED",
            "status": "OK",
            "source": PRICE_SOURCE_LABEL,
            "source_url": f"https://finance.yahoo.com/quote/{sym}",
            "source_sha256": _sha256_bytes(raw),
            "retrieved_at": _iso(run_now),
            "bar_count": len(bars),
            "missing_bars": parsed["missing_bars"],
            "splits": verified_splits,
            **({"outlier_jumps": jumps + ([last_jump] if last_jump else [])} if (jumps or last_jump) else {}),
            **({"hv30": hv} if (hv := hv_from_closes([a for _, a, _ in bars], 252, 21)) is not None else {}),   # v3.5.8 U1: 21 daily log returns, the HV30 of the option substitute
            **metrics,
            "fx_usd_per_unit": fx_rate,
            "closes_w": [[d.isoformat(), round(a, 4)] for d, a, _ in bars[::-1][:5 * 156:5][::-1]],  # ~3y weekly, for the P/S band (last 2y) and the price backtest (not sealed)
            "fx_source": fx_entry["source"] if fx_entry else None,
            "price_usd": price_usd,
            **mcap,
            **({"adr_underlying": adr_info["listing"], "adr_name_zh": adr_info.get("name_zh")} if adr_info else {}),
        }

    benchmarks: dict[str, dict[str, Any]] = {}
    for bm in BENCHMARKS:
        benchmarks[bm] = _fetch_one(bm)

    symbol_rows: dict[str, dict[str, Any]] = {}
    quarantined: list[dict[str, Any]] = []
    for sym in capturers:
        row = _fetch_one(sym)
        if row["price_state"] == "QUOTED":
            row["benchmarks"] = {}
            for bm_name in BENCHMARKS:
                bm = benchmarks.get(bm_name) or {}
                if bm.get("price_state") == "QUOTED":
                    row["benchmarks"][bm_name] = {
                        "source": bm["source"],
                        "source_url": bm["source_url"],
                        "asof": bm["asof"],
                        "ret_6m": bm["ret_6m"],
                        "ret_6m_start": bm["ret_6m_start"],
                        "ret_1y": bm["ret_1y"],
                        "ret_2y": bm["ret_2y"],
                        "cagr_2y": bm["cagr_2y"],
                        "max_drawdown_12m": bm["max_drawdown_12m"],
                        "drawdown_start": bm["drawdown_start"],
                    }
            qqq = row["benchmarks"].get("QQQ")
            soxx = row["benchmarks"].get("SOXX")
            row["relative_qqq_6m"] = (
                round(row["ret_6m"] - qqq["ret_6m"], 6)
                if (row.get("ret_6m") is not None and qqq and qqq.get("ret_6m") is not None)
                else None
            )
            row["relative_soxx_6m"] = (
                round(row["ret_6m"] - soxx["ret_6m"], 6)
                if (row.get("ret_6m") is not None and soxx and soxx.get("ret_6m") is not None)
                else None
            )
        elif row.get("status") == "QUARANTINED":
            quarantined.append({"symbol": sym, **row["quarantine"]})
        symbol_rows[sym] = row

    quoted_count = sum(1 for r in symbol_rows.values() if r["price_state"] == "QUOTED")
    no_quote_count = len(symbol_rows) - quoted_count
    mcap_count = sum(1 for r in symbol_rows.values() if r.get("market_cap_usd") is not None)

    return {
        "schema": CACHE_SCHEMA,
        "generated_at": _iso(run_now),
        "age_stamp_epoch": int(run_now.timestamp()),
        "provider_id": PROVIDER_ID,
        "rights_status": price_gate.OPERATOR_ACCEPTED_STATUS,
        "audience": "all_friends",
        "fx": fx_doc,
        "benchmarks": benchmarks,
        "symbols": symbol_rows,
        "quarantined": quarantined,
        "summary": {
            "total_symbols": len(symbol_rows),
            "quoted": quoted_count,
            "no_quote": no_quote_count,
            "quarantined": len(quarantined),
            "benchmarks_quoted": sum(1 for b in benchmarks.values() if b["price_state"] == "QUOTED"),
            "fx_currencies": sorted(fx_rates.keys()),
            "market_cap_populated": mcap_count,
        },
    }


def write_cache_atomic(path: Path, doc: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(doc, stream, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(str(tmp), str(path))
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


# --------------------------------------------------------------------------- Sealed Shards (v213:prices:v1:*)
def _compact_metric(row: Mapping[str, Any], *, minimal: bool = False) -> dict[str, Any]:
    if row.get("price_state") != "QUOTED":
        return {"price_state": "NO_QUOTE", "reason": row.get("reason") or row.get("status") or "NO_QUOTE"}
    if minimal:
        return {
            "price_state": "QUOTED",
            "price_usd": row.get("price_usd"),
            "market_cap_usd": row.get("market_cap_usd"),
            "ret_6m": row.get("ret_6m"),
            "ret_1y": row.get("ret_1y"),
            "cagr_2y": row.get("cagr_2y"),
            "max_drawdown_12m": row.get("max_drawdown_12m"),
            **({"outlier_note": row["outlier_note"]} if row.get("outlier_note") else {}),
        }
    return {
        "price_state": "QUOTED",
        "price_usd": row.get("price_usd"),
        "market_cap_usd": row.get("market_cap_usd"),
        "ret_6m": row.get("ret_6m"),
        "ret_6m_start": row.get("ret_6m_start"),
        "ret_1y": row.get("ret_1y"),
        "ret_2y": row.get("ret_2y"),
        "cagr_2y": row.get("cagr_2y"),
        "max_drawdown_12m": row.get("max_drawdown_12m"),
        "drawdown_start": row.get("drawdown_start"),
        "relative_qqq_6m": row.get("relative_qqq_6m"),
        "relative_soxx_6m": row.get("relative_soxx_6m"),
        "adr_ratio": row.get("adr_ratio"),
        **({"outlier_note": row["outlier_note"]} if row.get("outlier_note") else {}),
    }


def build_sealed_price_shards(
    cache_doc: Mapping[str, Any],
    now: datetime,
    *,
    max_bytes: int = PRICE_SHARD_MAX_BYTES,
    include_extended_markets: bool = False,
) -> tuple[dict[str, str], dict[str, Any]]:
    """Build v213:prices:v1:<MARKET> lazy bodies (each <= max_bytes) from a fresh cache doc.

    Compatible with snapshot-seal.ts SNAPSHOT_LAZY_KEY_RE (US, TAIWAN, SWEDEN, EUROPE, JAPAN,
    KOREA, UK, HK) and market-observations.ts loadListingPrice. Missing/quarantined symbols are
    omitted from `rows` and recorded as `NO_QUOTE` in `metrics`.
    """
    if cache_doc.get("schema") != CACHE_SCHEMA:
        return {}, {"reason": "SCHEMA_INVALID"}
    try:
        generated = datetime.strptime(str(cache_doc["generated_at"]), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (KeyError, ValueError, TypeError):
        return {}, {"reason": "TIMESTAMP_INVALID"}
    now_utc = now.astimezone(timezone.utc)
    if not timedelta(minutes=-5) <= now_utc - generated <= MAX_CACHE_AGE:
        return {}, {"reason": "CACHE_STALE"}

    by_market: dict[str, list[dict[str, Any]]] = {}
    for sym, row in sorted((cache_doc.get("symbols") or {}).items()):
        mkt = str(row.get("market") or symbol_market_currency(sym)[0]).upper()
        by_market.setdefault(mkt, []).append(row)
    # Include QQQ/SOXX in US shard
    for bm, row in sorted((cache_doc.get("benchmarks") or {}).items()):
        by_market.setdefault("US", []).append(row)

    allowed = set(COMPATIBLE_PRICE_MARKETS)
    bodies: dict[str, str] = {}
    incompatible_markets: list[str] = []
    oversized_markets: list[str] = []
    fx_rates_compact = {
        ccy: info.get("usd_per_unit")
        for ccy, info in sorted(((cache_doc.get("fx") or {}).get("rates") or {}).items())
        if isinstance(info, Mapping) and info.get("usd_per_unit") is not None
    }

    for market, rows in sorted(by_market.items()):
        if not include_extended_markets and market not in allowed:
            incompatible_markets.append(market)
            continue
        row_map: dict[str, list[Any]] = {}
        for r in rows:
            if r.get("price_state") == "QUOTED" and r.get("price") is not None:
                key = str(r["symbol"]).upper()
                row_map[key] = [r["price"], r.get("change_pct"), r.get("asof"), r.get("currency"), 0]
        source_meta = [{
            "id": "yahoo-daily-close",
            "url": "https://query1.finance.yahoo.com/v8/finance/chart/",
            "retrieved_at": str(cache_doc["generated_at"]),
            "sha256": _sha256_bytes(_jd(row_map).encode("utf-8")),
            "rows": len(row_map),
        }]
        base_doc = {
            "schema": SHARD_SCHEMA,
            "market": market,
            "generated_at": str(cache_doc["generated_at"]),
            "rights_status": price_gate.OPERATOR_ACCEPTED_STATUS,
            "audience": "all_friends",
            "sources": source_meta,
            "rows": row_map,
        }
        chosen: str | None = None
        for mode in ("full", "minimal", "rows_only"):
            candidate = dict(base_doc)
            if mode == "full":
                candidate["fx_usd_per_unit"] = fx_rates_compact
                candidate["metrics"] = {str(r["symbol"]).upper(): _compact_metric(r, minimal=False) for r in rows}
            elif mode == "minimal":
                candidate["fx_usd_per_unit"] = fx_rates_compact
                candidate["metrics"] = {str(r["symbol"]).upper(): _compact_metric(r, minimal=True) for r in rows}
            encoded = _jd(candidate)
            if len(encoded.encode("utf-8")) <= max_bytes:
                chosen = encoded
                break
        if chosen is None:
            oversized_markets.append(market)
            continue
        bodies[f"v213:prices:v1:{market}"] = chosen

    return bodies, {
        "shard_count": len(bodies),
        "shard_bytes": {k: len(v.encode("utf-8")) for k, v in bodies.items()},
        "incompatible_markets": incompatible_markets,
        "oversized_markets": oversized_markets,
    }


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="T05 off-slot Yahoo daily prices + ECB FX collector")
    ap.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    ap.add_argument("--if-older-than-hours", type=float, default=None)
    args = ap.parse_args(argv)

    if args.if_older_than_hours is not None and args.output.is_file():
        age_hours = (time.time() - args.output.stat().st_mtime) / 3600.0
        if age_hours < args.if_older_than_hours:
            print(json.dumps({"status": "SKIPPED_FRESH", "age_hours": round(age_hours, 2)}))
            return 0

    now = _utc_now()
    doc = collect_prices_fx(now=now)
    write_cache_atomic(args.output, doc)
    shards, meta = build_sealed_price_shards(doc, now)
    print(json.dumps({
        "status": "OK",
        "generated_at": doc["generated_at"],
        "summary": doc["summary"],
        "shards": meta,
    }, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
