"""Bounded collector and cache adapter for quarterly analyst revenue consensus (Yahoo earningsTrend)."""
from __future__ import annotations

import argparse, json, math, re, sys, urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping
import core_primitives as cp

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CACHE_PATH = ROOT / "data" / "cache" / "revenue_consensus_quarterly.json"
YAHOO_ENDPOINT = "https://query2.finance.yahoo.com/v10/finance/quoteSummary/{symbol}?modules=earningsTrend,financialData"
USER_AGENT = "Mozilla/5.0 (InvestorIntelligence public observation revenue_consensus_v3)"
MIN_ANALYSTS, HISTORY_KEEP, MAX_AGE_HOURS, MAX_RESPONSE_BYTES, TIMEOUT_SECONDS = 3, 8, 24, 5 * 1024 * 1024, 30
CURRENCIES = ("USD", "KRW", "TWD", "SEK", "JPY", "EUR", "GBP", "HKD", "CNY")
_DAY_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
_UTC_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$")

class ConsensusCollectorError(Exception):
    """Failure during consensus capture or validation."""

def is_finite_number(val: Any) -> bool:
    return cp.finite_float(val) is not None

def load_cache(cache_path: Path | None = None) -> dict[str, Any]:
    """Load existing cache or return empty dict if not exists. Raises on malformed JSON."""
    target = cache_path or DEFAULT_CACHE_PATH
    if not target.exists() or not (raw := target.read_bytes()).strip(): return {}
    try: data = json.loads(raw.decode("utf-8"))
    except Exception as exc: raise ConsensusCollectorError(f"MALFORMED_CACHE_FILE: {target} ({exc})") from exc
    if not isinstance(data, dict): raise ConsensusCollectorError(f"INVALID_CACHE_ROOT_TYPE: {target}")
    return data

def save_cache(data: Mapping[str, Any], cache_path: Path | None = None) -> None:
    """Atomic write to cache path."""
    cp.atomic_write_bytes(cache_path or DEFAULT_CACHE_PATH, json.dumps(dict(data), ensure_ascii=False, indent=2).encode("utf-8"))

def _raw_val(val: Any) -> Any:
    return val.get("raw") if isinstance(val, dict) else val

def _parse_trend(trend: Mapping[str, Any], period: str, min_analysts: int, currency: str) -> dict[str, Any] | None:
    end = trend.get("endDate")
    est = trend.get("revenueEstimate") or {}
    avg, analysts = _raw_val(est.get("avg")), _raw_val(est.get("numberOfAnalysts"))
    if (not isinstance(end, str) or not _DAY_RE.match(end) or not is_finite_number(avg) or avg < 0
            or isinstance(analysts, bool) or not isinstance(analysts, (int, float))
            or not float(analysts).is_integer() or int(analysts) < min_analysts):
        return None
    q: dict[str, Any] = {"period": period, "end": end, "revenue": float(avg), "analysts": int(analysts), "currency": currency, "scope": "CONSOLIDATED"}
    if isinstance(start_raw := trend.get("startDate"), str) and _DAY_RE.match(start_raw): q["start"] = start_raw
    return q

def extract_quarterly_consensus(symbol: str, raw_quote_summary: Mapping[str, Any], now: datetime) -> dict[str, Any] | None:
    """Extract and validate quarterly consensus trends from quoteSummary response."""
    result = (raw_quote_summary.get("quoteSummary") or {}).get("result")
    if not isinstance(result, list) or not result: return None
    first = result[0] if isinstance(result[0], dict) else {}
    trends, fin = (first.get("earningsTrend") or {}).get("trend"), (first.get("financialData") or {})
    currency = fin.get("financialCurrency") or fin.get("currency")
    if not isinstance(trends, list) or not isinstance(currency, str) or currency not in CURRENCIES: return None
    by_p: dict[str, Mapping[str, Any]] = {}
    for t in trends:
        if not isinstance(t, dict): continue
        p = t.get("period")
        if p in ("0q", "+1q"):
            if p in by_p: return None
            by_p[p] = t
        elif isinstance(p, str) and p.endswith("q"): return None
    if "0q" not in by_p or (q0 := _parse_trend(by_p["0q"], "0q", MIN_ANALYSTS, currency)) is None: return None
    quarters_out = [q0]
    if "+1q" in by_p:
        if (q1 := _parse_trend(by_p["+1q"], "+1q", 0, currency)) is None or q1["end"] <= q0["end"]: return None
        quarters_out.append(q1)
    return {"symbol": symbol, "captured_at": cp.utc_iso(now), "currency": currency, "scope": "CONSOLIDATED",
            "source_url": YAHOO_ENDPOINT.format(symbol=symbol), "quarters": quarters_out}

def _valid_start(value: Any, end: str) -> bool:
    return value is None or (isinstance(value, str) and bool(_DAY_RE.match(value)) and value < end)

def validate_consensus_entry(entry: Any, symbol: str | None = None) -> bool:
    """Validate that a cache entry has proper structure, valid timestamps, and quarters."""
    if not isinstance(entry, dict) or (symbol and entry.get("symbol") != symbol): return False
    cap, cur, quarters = entry.get("captured_at"), entry.get("currency"), entry.get("quarters")
    if not isinstance(cap, str) or not _UTC_RE.match(cap) or cur not in CURRENCIES or not isinstance(quarters, list) or not 1 <= len(quarters) <= 2:
        return False
    for idx, q in enumerate(quarters):
        min_a = MIN_ANALYSTS if idx == 0 else 0
        if (not isinstance(q, dict) or not isinstance(q.get("end"), str) or not is_finite_number(q.get("revenue"))
                or q["revenue"] < 0 or type(q.get("analysts")) is not int or q["analysts"] < min_a or not _valid_start(q.get("start"), q["end"])):
            return False
    return True

def _check_qs_payload(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict): raise ConsensusCollectorError("RESPONSE_ROOT_NOT_OBJECT")
    res = (data.get("quoteSummary") or {}).get("result")
    if res is not None and (not isinstance(res, list) or len(res) > 8): raise ConsensusCollectorError("RESPONSE_RESULT_UNBOUNDED")
    return data

def _bounded_fetch(url: str) -> dict[str, Any]:
    """Bounded HTTP read, refused at MAX_RESPONSE_BYTES before decoding."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:
        chunks, total = [], 0
        while chunk := resp.read(64 * 1024):
            total += len(chunk)
            if total > MAX_RESPONSE_BYTES: raise ConsensusCollectorError(f"RESPONSE_TOO_LARGE: >{MAX_RESPONSE_BYTES} bytes")
            chunks.append(chunk)
    try: data = json.loads(b"".join(chunks).decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc: raise ConsensusCollectorError(f"RESPONSE_NOT_JSON: {type(exc).__name__}") from exc
    return _check_qs_payload(data)

def _session_fetch(symbol: str) -> dict[str, Any]:
    import yfinance as yf
    data = yf.Ticker(symbol)._data.get_raw_json(f"https://query2.finance.yahoo.com/v10/finance/quoteSummary/{symbol}",
                                                 params={"modules": "earningsTrend,financialData", "formatted": "false"})
    return _check_qs_payload(data)

def history_of(cache: Mapping[str, Any], symbol: str) -> list[dict[str, Any]]:
    """The capture history of one symbol, oldest first (a single legacy entry reads as a history of one)."""
    val = cache.get(symbol)
    return [val] if isinstance(val, dict) else ([e for e in val if isinstance(e, dict)] if isinstance(val, list) else [])

def refresh_symbol(symbol: str, now: datetime, max_age_hours: float = MAX_AGE_HOURS,
                   fetch_json: Callable[[str], dict[str, Any]] | None = None, cache_path: Path | None = None) -> dict[str, Any] | None:
    """Fetch or refresh consensus for a single symbol, appending to its capture history in the local cache."""
    cache = load_cache(cache_path); history = history_of(cache, symbol)
    entry = history[-1] if history else None
    if isinstance(entry, dict) and validate_consensus_entry(entry, symbol):
        if (cap_dt := cp.parse_utc_iso(entry["captured_at"], strict_z=True)) is not None and 0 <= (now - cap_dt).total_seconds() <= max_age_hours * 3600:
            return entry
    raw_data = fetch_json(YAHOO_ENDPOINT.format(symbol=symbol)) if fetch_json else _session_fetch(symbol)
    if (nbytes := len(json.dumps(raw_data).encode("utf-8"))) > MAX_RESPONSE_BYTES:
        raise ConsensusCollectorError(f"RESPONSE_TOO_LARGE: {nbytes} bytes exceeds {MAX_RESPONSE_BYTES}")
    if extracted := extract_quarterly_consensus(symbol, raw_data, now):
        cache[symbol] = (history + [extracted])[-HISTORY_KEEP:]
        save_cache(cache, cache_path)
        return extracted
    return None

def select_for_cutoff(cache: Mapping[str, Any], cutoff: datetime) -> dict[str, Any]:
    """Per symbol the newest capture taken at or before the cutoff."""
    stamp, selected = cp.utc_iso(cutoff), {}
    for sym in cache:
        if eligible := [e for e in history_of(cache, sym) if validate_consensus_entry(e, sym) and isinstance(e.get("captured_at"), str) and e["captured_at"] <= stamp]:
            selected[sym] = max(eligible, key=lambda e: e["captured_at"])
    return selected

def _load_registry(registry_path: Path | None = None) -> Any:
    return cp.safe_read_json(registry_path or (ROOT / "config" / "revenue-guidance-v1.json"))

def registry_symbols(registry_path: Path | None = None) -> list[str]:
    reg = _load_registry(registry_path)
    return [str(r["symbol"]) for r in (reg.get("issuers") or [] if isinstance(reg, dict) else []) if isinstance(r, dict) and r.get("status") == "NOT_DISCLOSED" and isinstance(r.get("symbol"), str)]

def registry_consensus_enabled(registry_path: Path | None = None) -> bool:
    reg = _load_registry(registry_path)
    return isinstance(reg, dict) and reg.get("consensus_enabled") is True

def main() -> int:
    ap = argparse.ArgumentParser(description="Refresh quarterly revenue consensus cache")
    ap.add_argument("--symbols", nargs="*", default=None, help="Symbols to refresh (default: the registry's NOT_DISCLOSED issuers)")
    ap.add_argument("--if-older-than-hours", type=float, default=MAX_AGE_HOURS)
    ap.add_argument("--cache-path", type=Path, default=DEFAULT_CACHE_PATH)
    ap.add_argument("--registry-path", type=Path, default=None, help="Registry for the default symbols and the gate (default: config/revenue-guidance-v1.json)")
    args = ap.parse_args()
    if args.if_older_than_hours < 0 or not math.isfinite(args.if_older_than_hours): return 2
    now = cp.utc_now(floor_sec=True)
    if args.symbols is None:
        if not registry_consensus_enabled(args.registry_path):
            print("CONSENSUS_COLLECTION_SKIPPED: consensus_enabled is not true in the registry")
            return 0
        args.symbols = registry_symbols(args.registry_path)
    ok = unusable = failed = 0
    for sym in args.symbols:
        try:
            if res := refresh_symbol(sym, now, max_age_hours=args.if_older_than_hours, cache_path=args.cache_path):
                print(f"Refreshed {sym}: {len(res.get('quarters', []))} quarters"); ok += 1
            else:
                print(f"No usable consensus for {sym} (fewer than {MIN_ANALYSTS} analysts or an unsupported response); no capture kept"); unusable += 1
        except Exception as exc:
            print(f"Error refreshing {sym}: {exc}"); failed += 1
    print(f"CONSENSUS_REFRESH symbols={len(args.symbols)} refreshed={ok} unusable={unusable} failed={failed}")
    return 0 if failed == 0 else 1

if __name__ == "__main__":
    sys.exit(main())
