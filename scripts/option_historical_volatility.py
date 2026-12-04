"""Pure, source-bound adjusted-close volatility for option delta estimation."""
from __future__ import annotations
import hashlib, json, math, re
from datetime import date, datetime, timezone
from typing import Any
from urllib.parse import parse_qsl, urlsplit
import option_recommendation_rules as rules, options_core as core

_KEYS = frozenset(("ticker", "currency", "hv20", "hv60", "observations", "start_date_20", "start_date_60", "asof_date", "source_url", "source_sha256", "price_basis"))
_QUERY_KEYS, _ZONES = frozenset(("period1", "period2", "interval", "events", "includeAdjustedClose", "range")), {"USD": "US", "SEK": "STOCKHOLM"}
_finite_number, _iso_date = core.is_finite, core.iso_date

def _identity(ticker: Any, currency: Any, capture_date: Any) -> bool:
    return isinstance(ticker, str) and re.fullmatch(r"[A-Z0-9][A-Z0-9.\-]{0,31}", ticker) is not None and ".." not in ticker and isinstance(currency, str) and currency in _ZONES and type(capture_date) is date

def _source_url(value: Any, ticker: str) -> bool:
    if not isinstance(value, str) or any(ord(c) <= 32 or ord(c) == 127 or c.isspace() for c in value) or "\\" in value or "#" in value or not re.match(r"^https://query1\.finance\.yahoo\.com(?::443)?/", value): return False
    try:
        p = urlsplit(value)
        return p.scheme == "https" and p.netloc in ("query1.finance.yahoo.com", "query1.finance.yahoo.com:443") and p.path == "/v8/finance/chart/" + ticker and all(k in _QUERY_KEYS for k, _ in parse_qsl(p.query, keep_blank_values=True))
    except ValueError: return False

def valid_historical_volatility(value: Any, ticker: str, currency: str, capture_date: date) -> bool:
    if not _identity(ticker, currency, capture_date) or not isinstance(value, dict) or value.keys() != _KEYS: return False
    if (value["ticker"] != ticker or value["currency"] != currency or any(not _finite_number(value[k]) or value[k] < 0 for k in ("hv20", "hv60"))
            or not _finite_number(value["observations"]) or value["observations"] != 61 or value["price_basis"] != "PROVIDER_ADJUSTED_CLOSE"
            or not _source_url(value["source_url"], ticker) or not isinstance(value["source_sha256"], str) or re.fullmatch(r"[0-9a-f]{64}", value["source_sha256"]) is None):
        return False
    start20, start60, asof = (_iso_date(value[k]) for k in ("start_date_20", "start_date_60", "asof_date"))
    if any(d is None or d.weekday() >= 5 for d in (start20, start60, asof)): return False
    return start60 < start20 < asof and 1 <= (capture_date - asof).days <= 4 and 20 <= (asof - start20).days <= 47 and 60 <= (asof - start60).days <= 127  # type: ignore[operator]

def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for k, v in pairs:
        core.req(k not in result, "duplicate JSON key")
        result[k] = v
    return result

def from_yahoo_chart(raw: bytes, ticker: str, currency: str, capture_date: date, source_url: str) -> dict[str, Any] | None:
    if not _identity(ticker, currency, capture_date) or not _source_url(source_url, ticker) or not isinstance(raw, bytes) or not raw or len(raw) > 8 * 1024 * 1024: return None
    try:
        payload = json.loads(raw, object_pairs_hook=_unique_object)
        chart = payload.get("chart") if isinstance(payload, dict) else None
        results = chart.get("result") if isinstance(chart, dict) and chart.get("error") is None else None
        result = results[0] if isinstance(results, list) and len(results) == 1 and isinstance(results[0], dict) else None
        meta = result.get("meta") if result else None
        if not isinstance(meta, dict) or meta.get("symbol") != ticker or meta.get("currency") != currency or meta.get("instrumentType") not in ("EQUITY", "ETF") or meta.get("dataGranularity") != "1d": return None
        adj = (result.get("indicators") or {}).get("adjclose") if isinstance(result.get("indicators"), dict) else None  # type: ignore[union-attr]
        closes = adj[0].get("adjclose") if isinstance(adj, list) and len(adj) == 1 and isinstance(adj[0], dict) else None
        stamps = result.get("timestamp")  # type: ignore[union-attr]
        if not isinstance(closes, list) or not isinstance(stamps, list) or len(stamps) != len(closes) or not 1 <= len(stamps) <= 4096: return None
        completed: list[tuple[date, Any]] = []; prev_stamp: int | float | None = None
        for stamp, close in zip(stamps, closes):
            if not _finite_number(stamp): return None
            day = rules.exchange_date(datetime.fromtimestamp(stamp, timezone.utc), _ZONES[currency])
            if day >= capture_date: continue
            if day.weekday() >= 5 or (prev_stamp is not None and stamp <= prev_stamp) or (completed and day <= completed[-1][0]): return None
            prev_stamp = stamp; completed.append((day, close))
        if len(completed) < 61: return None
        selected = completed[-61:]
        if any(not _finite_number(c) or c <= 0 for _, c in selected): return None
        prices = [c for _, c in selected]
        returns = [math.log(r) if math.isfinite(r := c / p) and r > 0 else math.log(c) - math.log(p) for p, c in zip(prices, prices[1:])]
        def ann(w: int) -> float:
            s = returns[-w:]; mean = math.fsum(s) / w
            return math.sqrt(math.fsum((v - mean) ** 2 for v in s) / (w - 1)) * math.sqrt(252)
        evidence = {"ticker": ticker, "currency": currency, "hv20": ann(20), "hv60": ann(60), "observations": 61, "start_date_20": selected[-21][0].isoformat(),
                    "start_date_60": selected[0][0].isoformat(), "asof_date": selected[-1][0].isoformat(), "source_url": source_url,
                    "source_sha256": hashlib.sha256(raw).hexdigest(), "price_basis": "PROVIDER_ADJUSTED_CLOSE"}
        return evidence if valid_historical_volatility(evidence, ticker, currency, capture_date) else None
    except (ValueError, TypeError, OverflowError, OSError, RecursionError): return None
