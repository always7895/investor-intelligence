from __future__ import annotations
import argparse, json, math, re, sys, urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Mapping
import core_primitives as cp
ROOT = Path(__file__).resolve().parents[1]; DEFAULT_CACHE_PATH = ROOT / "data" / "cache" / "revenue_consensus_quarterly.json"; YAHOO_ENDPOINT = "https://query2.finance.yahoo.com/v10/finance/quoteSummary/{symbol}?modules=earningsTrend,financialData"; USER_AGENT = "Mozilla/5.0 (InvestorIntelligence public observation revenue_consensus_v3)"; MIN_ANALYSTS, HISTORY_KEEP, MAX_AGE_HOURS, MAX_RESPONSE_BYTES, TIMEOUT_SECONDS = 3, 8, 24, 5 * 1024 * 1024, 30; CURRENCIES, _DAY_RE, _UTC_RE = ("USD", "KRW", "TWD", "SEK", "JPY", "EUR", "GBP", "HKD", "CNY"), re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$"), re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$")
class ConsensusCollectorError(Exception): pass
is_finite_number = lambda val: cp.finite_float(val) is not None; _raw_val = lambda val: val.get("raw") if isinstance(val, dict) else val; _valid_start = lambda value, end: value is None or (isinstance(value, str) and bool(_DAY_RE.match(value)) and value < end)
def load_cache(cache_path: Path | None = None) -> dict[str, Any]:
    target = cache_path or DEFAULT_CACHE_PATH
    if not target.exists() or not (raw := target.read_bytes()).strip(): return {}
    try: data = json.loads(raw.decode("utf-8"))
    except Exception as exc: raise ConsensusCollectorError(f"MALFORMED_CACHE_FILE: {target} ({exc})") from exc
    if not isinstance(data, dict): raise ConsensusCollectorError(f"INVALID_CACHE_ROOT_TYPE: {target}")
    return data
save_cache = lambda data, cache_path=None: cp.atomic_write_bytes(cache_path or DEFAULT_CACHE_PATH, json.dumps(dict(data), ensure_ascii=False, indent=2).encode("utf-8"))
def _parse_trend(trend: Mapping[str, Any], period: str, min_analysts: int, currency: str) -> dict[str, Any] | None: end, est = trend.get("endDate"), trend.get("revenueEstimate") or {}; avg, analysts = _raw_val(est.get("avg")), _raw_val(est.get("numberOfAnalysts")); return {"period": period, "end": end, "revenue": float(avg), "analysts": int(analysts), "currency": currency, "scope": "CONSOLIDATED", **({"start": start_raw} if isinstance(start_raw := trend.get("startDate"), str) and _DAY_RE.match(start_raw) else {})} if isinstance(end, str) and _DAY_RE.match(end) and is_finite_number(avg) and avg >= 0 and not isinstance(analysts, bool) and isinstance(analysts, (int, float)) and float(analysts).is_integer() and int(analysts) >= min_analysts else None
def extract_quarterly_consensus(symbol: str, raw_quote_summary: Mapping[str, Any], now: datetime) -> dict[str, Any] | None:
    result = (raw_quote_summary.get("quoteSummary") or {}).get("result")
    if not isinstance(result, list) or not result: return None
    first = result[0] if isinstance(result[0], dict) else {}; trends, fin = (first.get("earningsTrend") or {}).get("trend"), (first.get("financialData") or {}); currency, by_p = fin.get("financialCurrency") or fin.get("currency"), {}
    if not isinstance(trends, list) or not isinstance(currency, str) or currency not in CURRENCIES: return None
    for t in trends:
        if not isinstance(t, dict): continue
        if (p := t.get("period")) in ("0q", "+1q"):
            if p in by_p: return None
            by_p[p] = t
        elif isinstance(p, str) and p.endswith("q"): return None
    if "0q" not in by_p or (q0 := _parse_trend(by_p["0q"], "0q", MIN_ANALYSTS, currency)) is None: return None
    return None if '+1q' in by_p and ((q1 := _parse_trend(by_p['+1q'], '+1q', 0, currency)) is None or q1['end'] <= q0['end']) else {'symbol': symbol, 'captured_at': cp.utc_iso(now), 'currency': currency, 'scope': 'CONSOLIDATED', 'source_url': YAHOO_ENDPOINT.format(symbol=symbol), 'quarters': [q0, *([q1] if '+1q' in by_p else [])]}
def validate_consensus_entry(entry: Any, symbol: str | None = None) -> bool:
    if not isinstance(entry, dict) or (symbol and entry.get("symbol") != symbol): return False
    cap, cur, quarters = entry.get("captured_at"), entry.get("currency"), entry.get("quarters"); return False if not isinstance(cap, str) or not _UTC_RE.match(cap) or cur not in CURRENCIES or (not isinstance(quarters, list)) or (not 1 <= len(quarters) <= 2) else all((isinstance(q, dict) and isinstance(q.get('end'), str) and is_finite_number(q.get('revenue')) and (q['revenue'] >= 0) and (type(q.get('analysts')) is int) and (q['analysts'] >= (MIN_ANALYSTS if i == 0 else 0)) and _valid_start(q.get('start'), q['end']) for i, q in enumerate(quarters)))
def _check_qs_payload(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict): raise ConsensusCollectorError("RESPONSE_ROOT_NOT_OBJECT")
    if (res := (data.get("quoteSummary") or {}).get("result")) is not None and (not isinstance(res, list) or len(res) > 8): raise ConsensusCollectorError("RESPONSE_RESULT_UNBOUNDED")
    return data
def _bounded_fetch(url: str) -> dict[str, Any]:
    chunks, total = [], 0
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"}), timeout=TIMEOUT_SECONDS) as resp:
        while chunk := resp.read(64 * 1024):
            if (total := total + len(chunk)) > MAX_RESPONSE_BYTES: raise ConsensusCollectorError(f"RESPONSE_TOO_LARGE: >{MAX_RESPONSE_BYTES} bytes")
            chunks.append(chunk)
    try: return _check_qs_payload(json.loads(b"".join(chunks).decode("utf-8")))
    except (ValueError, UnicodeDecodeError) as exc: raise ConsensusCollectorError(f"RESPONSE_NOT_JSON: {type(exc).__name__}") from exc
def _session_fetch(symbol: str) -> dict[str, Any]:
    import yfinance as yf
    return _check_qs_payload(yf.Ticker(symbol)._data.get_raw_json(f"https://query2.finance.yahoo.com/v10/finance/quoteSummary/{symbol}", params={"modules": "earningsTrend,financialData", "formatted": "false"}))
history_of = lambda cache, symbol: [v] if isinstance(v := cache.get(symbol), dict) else ([e for e in v if isinstance(e, dict)] if isinstance(v, list) else [])
def refresh_symbol(symbol: str, now: datetime, max_age_hours: float = MAX_AGE_HOURS, fetch_json: Callable[[str], dict[str, Any]] | None = None, cache_path: Path | None = None) -> dict[str, Any] | None:
    cache = load_cache(cache_path); history = history_of(cache, symbol); entry = history[-1] if history else None
    if isinstance(entry, dict) and validate_consensus_entry(entry, symbol) and (cap_dt := cp.parse_utc_iso(entry["captured_at"], strict_z=True)) is not None and 0 <= (now - cap_dt).total_seconds() <= max_age_hours * 3600: return entry
    raw_data = fetch_json(YAHOO_ENDPOINT.format(symbol=symbol)) if fetch_json else _session_fetch(symbol)
    if (nbytes := len(json.dumps(raw_data).encode("utf-8"))) > MAX_RESPONSE_BYTES: raise ConsensusCollectorError(f"RESPONSE_TOO_LARGE: {nbytes} bytes exceeds {MAX_RESPONSE_BYTES}")
    if extracted := extract_quarterly_consensus(symbol, raw_data, now): cache[symbol] = (history + [extracted])[-HISTORY_KEEP:]; save_cache(cache, cache_path); return extracted
    return None
select_for_cutoff = lambda cache, cutoff: {sym: max(eligible, key=lambda e: e["captured_at"]) for stamp in (cp.utc_iso(cutoff),) for sym in cache if (eligible := [e for e in history_of(cache, sym) if validate_consensus_entry(e, sym) and isinstance(e.get("captured_at"), str) and e["captured_at"] <= stamp])}; _load_registry = lambda registry_path=None: cp.safe_read_json(registry_path or (ROOT / "config" / "revenue-guidance-v1.json"))
def registry_symbols(registry_path: Path | None = None) -> list[str]: reg = _load_registry(registry_path); return [str(r["symbol"]) for r in (reg.get("issuers") or [] if isinstance(reg, dict) else []) if isinstance(r, dict) and r.get("status") == "NOT_DISCLOSED" and isinstance(r.get("symbol"), str)]
registry_consensus_enabled = lambda registry_path=None: isinstance(reg := _load_registry(registry_path), dict) and reg.get("consensus_enabled") is True
def main() -> int:
    ap = argparse.ArgumentParser(description="Refresh quarterly revenue consensus cache"); [ap.add_argument(k, **kw) for k, kw in (("--symbols", {"nargs": "*", "default": None}), ("--if-older-than-hours", {"type": float, "default": MAX_AGE_HOURS}), ("--cache-path", {"type": Path, "default": DEFAULT_CACHE_PATH}), ("--registry-path", {"type": Path, "default": None}))]; args = ap.parse_args(); now = cp.utc_now(floor_sec=True)
    if args.if_older_than_hours < 0 or not math.isfinite(args.if_older_than_hours): return 2
    if args.symbols is None and not registry_consensus_enabled(args.registry_path): print("CONSENSUS_COLLECTION_SKIPPED: consensus_enabled is not true in the registry"); return 0
    syms, ok, unusable, failed = (registry_symbols(args.registry_path) if args.symbols is None else args.symbols), 0, 0, 0
    for sym in syms:
        try:
            if res := refresh_symbol(sym, now, max_age_hours=args.if_older_than_hours, cache_path=args.cache_path): print(f"Refreshed {sym}: {len(res.get('quarters', []))} quarters"); ok += 1
            else: print(f"No usable consensus for {sym} (fewer than {MIN_ANALYSTS} analysts or an unsupported response); no capture kept"); unusable += 1
        except Exception as exc: print(f"Error refreshing {sym}: {exc}"); failed += 1
    print(f"CONSENSUS_REFRESH symbols={len(syms)} refreshed={ok} unusable={unusable} failed={failed}"); return 0 if failed == 0 else 1
if __name__ == "__main__": sys.exit(main())
