#!/usr/bin/env python3
"""v3.5.1-r T1 U2/U3: 3y daily close+volume backfill for the PIT universe, terminal reasons from SEC forms, liquidity floors."""
from __future__ import annotations

import argparse, json, os, re, statistics, sys, time, urllib.error, urllib.parse
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterable

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path: sys.path.insert(0, str(SCRIPT_DIR))
import build_t05_prices_fx as t05  # noqa: E402
import core_primitives as cp  # noqa: E402
import listing_lineage  # noqa: E402
import pit_store  # noqa: E402
import universe_pit as pit  # noqa: E402

MIN_PRICE, MIN_DOLLAR_VOLUME, WINDOW, MIN_WINDOW_BARS, STALE_DAYS, HISTORY_YEARS, TWO_YEARS_DAYS = 1.0, 500_000.0, 60, 20, 10, 3, 730
TIERS = {"0.3M": 300_000.0, "0.5M": MIN_DOLLAR_VOLUME, "1M": 1_000_000.0}
TERMINAL_TREATMENT = {"MERGER": "EXCLUDED_PRIMARY", "BANKRUPTCY": "MINUS_100", "DELISTED": "MINUS_100", "DEREGISTERED": "EXCLUDED_PRIMARY", "SPAC_SHELL": "EXCLUDED_PRIMARY"}
DEAL_FORMS, DELIST_FORMS = frozenset(("DEFM14A", "PREM14A", "DEFM14C", "SC TO-T", "SC 14D9")), frozenset(("25", "25-NSE", "15-12B", "15F-12B", "15F-12G", "15F-15D"))
FPI_DEAL_6K = re.compile(r"merger agreement|agreement and plan of merger|(?:scheme|plan) of arrangement|recommended (?:cash )?(?:offer|acquisition)|tender offer|to be acquired|business combination agreement", re.I)
DEREG_FORMS, EXCHANGE_DELIST_FORMS, LIVE_OTC, MAX_FAILURES = frozenset(("15-12G", "15-15D")), frozenset(("25", "25-NSE", "15-12B", "15F-12B")), "LIVE_OTC", 3
RESEARCH_SUBDIR, RESEARCH_MIN_YEARS, RESEARCH_MAX_YEARS, RESEARCH_BENCHMARKS = "universe_prices_research", 4, 15, ("QQQ", "SOXX")
REBUILD_MAX_SECONDS, TOP_N, NO_FEATURE_YEARS, _TICKER_OK = 900.0, 200, 5, frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-")

day_int = lambda d: d.year * 10000 + d.month * 100 + d.day
int_day = lambda n: date(n // 10000, n // 100 % 100, n % 100)
_load_dict = lambda path: d if isinstance(d := cp.safe_read_json(path), dict) else {}
_empty_pit = lambda cik, today: {"v": pit_store.VERSION, "cik": cik, "at": today.isoformat(), "m": None, "i": [], "r": {}, "c": None, "facts": {}}

def parse_bars_with_meta(raw: bytes) -> tuple[list[list[Any]], str | None]:
    result = ((json.loads(raw.decode("utf-8")).get("chart") or {}).get("result") or [None])[0]
    if not isinstance(result, dict): raise ValueError("YAHOO_CHART_EMPTY")
    times, ind = result.get("timestamp") or [], result.get("indicators") or {}
    q = (ind.get("quote") or [{}])[0]; close, vol, adj = q.get("close") or [], q.get("volume") or [], ((ind.get("adjclose") or [{}])[0].get("adjclose")) or []
    if len(times) > 4096 or len(close) != len(times): raise ValueError("MARKET_HISTORY_BOUND")
    by_day: dict[int, list[Any]] = {}
    for i, ts in enumerate(times):
        if type(ts) is not int or (c := t05._finite(close[i])) is None or c <= 0: continue
        a, v, d = (t05._finite(adj[i]) if i < len(adj) else None), (t05._finite(vol[i]) if i < len(vol) else None), day_int(datetime.fromtimestamp(ts, timezone.utc).date())
        by_day[d] = [d, c, a if a and a > 0 else c, int(v) if v and v > 0 else 0]
    ccy = t05.normalize_quote_currency((result.get("meta") or {}).get("currency"), "")
    return [by_day[k] for k in sorted(by_day)], (ccy or None)

def parse_bars(raw: bytes) -> list[list[Any]]:
    return parse_bars_with_meta(raw)[0]

def merge_bars(old: list[list[Any]], new: list[list[Any]], today: date) -> list[list[Any]]:
    keep = day_int(listing_lineage.request_start(today, HISTORY_YEARS) - timedelta(days=10))
    merged = {b[0]: b for b in old} | {b[0]: b for b in new}
    return [merged[k] for k in sorted(merged) if k >= keep]

def bars_file(bars_dir: Path, ticker: str) -> Path:
    if not ticker or len(ticker) > 12 or not set(ticker) <= _TICKER_OK or ticker.startswith("."): raise ValueError("UNIVERSE_TICKER_INVALID")
    return bars_dir / f"{ticker}.json"

def prune_bars(bars_dir: Path, live: set[str], now_ts: float, days: float = 30.0) -> list[str]:
    gone = []
    try: entries = list(os.scandir(bars_dir))
    except OSError: return gone
    for e in entries:
        if e.is_file() and e.name.endswith(".json") and e.name[:-5] not in live and now_ts - e.stat().st_mtime > days * 86400.0:
            Path(e.path).unlink(missing_ok=True); gone.append(e.name[:-5])
    return sorted(gone)

def load_bars(bars_dir: Path, ticker: str) -> list[list[Any]]:
    try: return json.loads(bars_file(bars_dir, ticker).read_text(encoding="utf-8"))
    except (OSError, ValueError): return []

def _fetch_bars_with_meta(ticker: str, fetch_fn: t05.FetchFn, limiter: t05.RateLimiter, start: date, end: date, sleep_fn: Callable[[float], None]) -> tuple[list[list[Any]], str | None]:
    ts = lambda d: int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp())
    return parse_bars_with_meta(t05.bounded_fetch(t05.YAHOO_CHART_URL.format(symbol=urllib.parse.quote(ticker, safe=""), period1=ts(start), period2=ts(end) + 86400), fetch_fn, limiter, sleep_fn=sleep_fn)[0])

def fetch_bars(ticker: str, fetch_fn: t05.FetchFn, limiter: t05.RateLimiter, start: date, end: date, sleep_fn: Callable[[float], None]) -> list[list[Any]]:
    return _fetch_bars_with_meta(ticker, fetch_fn, limiter, start, end, sleep_fn)[0]

_DEFAULT_FETCH_BARS = fetch_bars

def liquidity(bars: list[list[Any]], asof: date) -> dict[str, Any] | None:
    if not (rows := [b for b in bars if b[0] <= day_int(asof)]): return None
    win = rows[-WINDOW:]; dv = statistics.median(b[1] * b[3] for b in win)
    return {"last": int_day(rows[-1][0]).isoformat(), "px": rows[-1][1], "dv60": round(dv, 2), "n60": len(win), "price_ok": rows[-1][1] >= MIN_PRICE, "dv_ok": len(win) >= MIN_WINDOW_BARS and dv >= MIN_DOLLAR_VOLUME, "tiers": {k: len(win) >= MIN_WINDOW_BARS and dv >= v for k, v in TIERS.items()}}

def terminal_reason(recent: dict[str, Any], last_bar: date | None, today: date, sic: str | None = None) -> str:
    lo, hi = (last_bar or listing_lineage.request_start(today, HISTORY_YEARS)) - timedelta(days=365), (last_bar or today) + timedelta(days=120)
    rows, items, ever_items, n = [], set(), set(), len(recent.get("form", []))
    for form, filed, item, desc in zip(recent.get("form", []), recent.get("filingDate", []), recent.get("items", []) or [""] * n, recent.get("primaryDocDescription", []) or [""] * n):
        if form == "8-K": ever_items.update(str(item).split(","))
        if (day := cp.parse_iso_day(filed)) and lo <= day <= hi:
            rows.append(("6-K DEAL" if form == "6-K" and FPI_DEAL_6K.search(str(desc or "")) else form, day))
            if form == "8-K": items.update(str(item).split(","))
    if "1.03" in items: return "BANKRUPTCY"
    if sic in pit.SPAC_SIC and "2.01" not in ever_items: return "SPAC_SHELL"
    if delisted := [d for f, d in rows if f in DELIST_FORMS]:
        first = min(delisted)
        return "MERGER" if any(f in DEAL_FORMS | {"6-K DEAL"} and first - timedelta(days=365) <= d <= first for f, d in rows) else "DELISTED"
    return "DEREGISTERED" if any(f in DEREG_FORMS for f, _ in rows) else "NO_TERMINAL_FORM"

def item_day(recent: dict[str, Any], item: str) -> str | None:
    days = [d for f, d, i in zip(recent.get("form", []), recent.get("filingDate", []), recent.get("items", []) or [""] * len(recent.get("form", []))) if f == "8-K" and item in str(i).split(",") and isinstance(d, str) and pit._DAY.fullmatch(d)]
    return min(days) if days else None

def delisting_day(recent: dict[str, Any]) -> str | None:
    days = [d for f, d in zip(recent.get("form", []), recent.get("filingDate", [])) if f in EXCHANGE_DELIST_FORMS and isinstance(d, str) and pit._DAY.fullmatch(d)]
    return max(days) if days else None

def _bump_fail(state: dict[str, Any], err: Exception, terminal_errs: tuple[str, ...]) -> None:
    hard = (isinstance(err, urllib.error.HTTPError) and err.code in (400, 404, 410)) or (isinstance(err, ValueError) and str(err) in terminal_errs)
    state["f"] = MAX_FAILURES if hard else state.get("f", 0) + 1

def refresh(ticker: str, state: dict[str, Any] | None, bars_dir: Path, fetch_fn: t05.FetchFn, limiter: t05.RateLimiter, today: date, sleep_fn: Callable[[float], None]) -> dict[str, Any]:
    st, old, ccy = dict(state or {}), load_bars(bars_dir, ticker), None
    start = int_day(old[-1][0]) - timedelta(days=7) if old else listing_lineage.request_start(today, HISTORY_YEARS)
    try:
        if fetch_bars is _DEFAULT_FETCH_BARS:
            fresh_bars, ccy = _fetch_bars_with_meta(ticker, fetch_fn, limiter, start, today, sleep_fn)
        else:
            fresh_bars = fetch_bars(ticker, fetch_fn, limiter, start, today, sleep_fn)
        bars = merge_bars(old, fresh_bars, today); st["f"] = 0
    except (urllib.error.HTTPError, ValueError, OSError, urllib.error.URLError, TimeoutError) as err: bars = old; _bump_fail(st, err, ("YAHOO_CHART_EMPTY",))
    if bars:
        t05.write_cache_atomic(bars_file(bars_dir, ticker), bars)
        st.update(s="OK", first=int_day(bars[0][0]).isoformat(), n=len(bars), **{k: v for k, v in (liquidity(bars, today) or {}).items() if k in ("last", "px", "dv60", "n60")})
        if ccy: st["c"] = ccy
    else: st["s"] = "NO_YAHOO_DATA" if st.get("f", 0) >= MAX_FAILURES else "FETCH_FAILED"
    if st["s"] != "FETCH_FAILED": st["u"] = today.isoformat()
    return st

def scan_cache(ciks_dir: Path, store_dir: Path, today: date, *, max_seconds: float | None, clock_fn: Callable[[], float] = time.monotonic) -> dict[str, Any]:
    started, have = clock_fn(), pit_store.listing(store_dir)
    todo = [(int(e.name[3:13]), e) for e in sorted((e for e in os.scandir(ciks_dir) if e.is_file() and pit.CIK_FILE.fullmatch(e.name)), key=lambda e: e.name) if int(e.name[3:13]) not in have or have[int(e.name[3:13])] < e.stat().st_mtime]
    scanned = 0
    for cik, e in todo:
        if max_seconds is not None and clock_fn() - started >= max_seconds: break
        try: pit_store.write(store_dir, pit_store.record(json.loads(Path(e.path).read_bytes().decode("utf-8")), cik, today, e.stat().st_mtime_ns))
        except (OSError, ValueError, UnicodeError, AttributeError): pit_store.write(store_dir, _empty_pit(cik, today))
        scanned += 1
    return {"scan": pit_store.scan_all(store_dir), "scanned": scanned, "remaining": len(todo) - scanned, "complete": scanned == len(todo)}

def pick_candidates(members: list[dict[str, Any]], scan: dict[str, dict[str, Any]], cohort_ciks: Iterable[int], top_ciks: Iterable[int], cap: int) -> tuple[list[int], dict[str, int]]:
    current, picked, kept = {m["cik"] for m in members if not m.get("bt")}, {}, []
    for src, ciks in (("cohort", sorted(set(cohort_ciks))), ("top200", list(top_ciks))):
        for c in ciks:
            if c in current: picked.setdefault(c, src)
    for c in sorted(current - set(picked)):
        rec = scan.get(f"{c:010d}") or {}; rules = [(rec.get("r") or {}).get(r) for r in pit_store.SCAN_RULES]
        if "FAIL" not in rules and "PASS" in rules: kept.append((-rules.count("PASS"), -(rec.get("c") or 0.0), c))
    for _, _, c in sorted(kept): picked[c] = "kept_rules"
    chosen = list(picked)[:cap]
    return chosen, {**{k: sum(1 for c in chosen if picked[c] == k) for k in ("cohort", "top200", "kept_rules")}, "cap": cap, "dropped_by_cap": len(picked) - len(chosen)}

def rebuild(lines_raw: bytes, ciks_dir: Path, store_dir: Path, today: date, *, historical: dict[int, dict[str, Any]], sic: dict[int, str | None], last_tickers: dict[int, str], names: dict[int, str], cohort_tickers: Iterable[str], top_ciks: Iterable[int], cap: int, max_seconds: float | None, clock_fn: Callable[[], float] = time.monotonic, listing: dict[int, str | None] | None = None) -> dict[str, Any]:
    started, res = clock_fn(), scan_cache(ciks_dir, store_dir, today, max_seconds=max_seconds, clock_fn=clock_fn)
    if not res["complete"]: return {"complete": False, "scanned": res["scanned"], "remaining": res["remaining"], "seconds": round(clock_fn() - started, 1)}
    scan, lines = res["scan"], pit.parse_exchange_lines(lines_raw); current = {x["cik"] for x in lines}; legacy = sorted(({int(k) for k in scan} | set(historical)) - current)
    filings = {c: [tuple(x) for x in scan[f"{c:010d}"]["i"]] if f"{c:010d}" in scan else None for c in current}
    filings.update({c: [tuple(x) for x in scan[f"{c:010d}"]["i"]] if f"{c:010d}" in scan else [(historical[c]["lf"], historical[c]["form"])] for c in legacy})
    built = pit.build(today, lines, filings, sic, [{"cik": c, "ticker": last_tickers.get(c), "name": names.get(c) or (historical.get(c) or {}).get("name", "")} for c in legacy], listing)
    by_t = {x["ticker"]: x["cik"] for x in lines}; chosen, counts = pick_candidates(built["members"], scan, [by_t[t] for t in cohort_tickers if t in by_t], top_ciks, cap); cand = set(chosen)
    members = [{**{k: m[k] for k in ("cik", "filer", "lines")}, **({"bt": True, "lf": (historical.get(m["cik"]) or {}).get("lf"), **({"own": True} if m.get("own") else {}), **({"xd": m["xd"]} if m.get("xd") else {})} if m.get("bt") else {}), **({"cand": True} if m["cik"] in cand else {})} for m in built["members"]]
    return {"complete": True, "asof": built["asof"], "receipt": {**built["receipt"], "candidates": counts}, "members": members, "scanned": res["scanned"], "seconds": round(clock_fn() - started, 1)}

research_dir = lambda runtime: Path(runtime) / "data" / "cache" / RESEARCH_SUBDIR
research_bars_dir = lambda runtime: research_dir(runtime) / "bars"

def research_backfill(runtime: Path, today: date, years: int, tickers: Iterable[str], *, fetch_fn: t05.FetchFn, limiter: t05.RateLimiter, sleep_fn: Callable[[float], None], max_names: int | None = None, max_seconds: float | None = None, clock_fn: Callable[[], float] = time.monotonic) -> dict[str, Any]:
    if not RESEARCH_MIN_YEARS <= years <= RESEARCH_MAX_YEARS: raise ValueError("RESEARCH_YEARS_RANGE")
    bdir, spath = research_bars_dir(runtime), research_dir(runtime) / "state.json"; st = _load_dict(spath)
    if st.get("years") != years: st = {"years": years, "names": {}}
    names, wanted = st["names"], sorted(set(tickers)); todo = [t for t in wanted if names.get(t, {}).get("s") not in ("OK", "NO_YAHOO_DATA")]
    start, started, done = listing_lineage.request_start(today, years), clock_fn(), 0
    save = lambda: t05.write_cache_atomic(spath, {**st, "asof": today.isoformat()})
    for t in todo:
        if (max_names is not None and done >= max_names) or (max_seconds is not None and clock_fn() - started >= max_seconds): break
        e = dict(names.get(t, {}))
        try:
            bars = fetch_bars(t, fetch_fn, limiter, start, today, sleep_fn); t05.write_cache_atomic(bars_file(bdir, t), bars)
            e.update(s="OK", first=int_day(bars[0][0]).isoformat(), last=int_day(bars[-1][0]).isoformat(), n=len(bars), f=0)
        except (urllib.error.HTTPError, ValueError, OSError, urllib.error.URLError, TimeoutError) as err:
            _bump_fail(e, err, ("YAHOO_CHART_EMPTY", "UNIVERSE_TICKER_INVALID")); e["s"] = "NO_YAHOO_DATA" if e.get("f", 0) >= MAX_FAILURES else "FETCH_FAILED"
        e["u"] = today.isoformat(); names[t] = e; done += 1
        if done % 50 == 0: save()
    save(); rem = sum(names.get(t, {}).get("s") not in ("OK", "NO_YAHOO_DATA") for t in wanted)
    return {"status": "OK" if not rem else "PARTIAL", "years": years, "lines": len(wanted), "requested": done, "remaining": rem, "ok": sum(names.get(t, {}).get("s") == "OK" for t in wanted), "no_data": sum(names.get(t, {}).get("s") == "NO_YAHOO_DATA" for t in wanted)}

def research_new_members(historical: dict[int, dict[str, str]], covered_before: str | None, floor_filed: str, existing: set[int], sic: dict[int, str | None]) -> list[dict[str, Any]]:
    return [{"cik": c, "filer": "FPI" if h.get("form") in pit.FPI_FORMS else "DOMESTIC", "lines": [], "bt": True, "lf": h["lf"], "name": h.get("name") or ""} for c, h in sorted(historical.items()) if c not in existing and h["lf"] >= floor_filed and not (covered_before and h["lf"] >= covered_before) and not pit.structural_bucket(h.get("name") or "", sic.get(c))]

def run_research_universe(root: Path, now: datetime, years: int, *, sec_fetch: Callable[[str], bytes] | None = None, limiter: Any = None, max_names: int | None = None, max_seconds: float | None = None, clock_fn: Callable[[], float] = time.monotonic) -> dict[str, Any]:
    import sec_full_index, v345_collect as offslot
    runtime, today, rdir, rate, sec = Path(root).resolve(), now.date(), research_dir(Path(root).resolve()), limiter or offslot.SecRateLimiter(), sec_fetch
    def locked(url: str) -> bytes:
        nonlocal sec; sec = sec or offslot.sec_http_fetcher(); rate.acquire()
        with offslot.sec_lock.sec_fair_access(runtime, wait_seconds=offslot.SEC_LOCK_WAIT_SECONDS): return sec(url)
    n, doc, sec_doc = 4 * years, offslot.load_fresh_cache(runtime, "universe_prices", now, ignore_age=True), offslot.load_fresh_cache(runtime, "sec_universe", now, ignore_age=True)
    existing, sic = {m["cik"] for m in (((doc or {}).get("payload") or {}).get("universe") or {}).get("members") or []}, {int(k): r.get("s") for k, r in (((sec_doc or {}).get("payload") or {}).get("records") or {}).items()}
    try: idx_run = sec_full_index.refresh(rdir / "fullindex", today, now, locked, n)
    except offslot.sec_lock.SecLockBusy: return {"status": "SKIPPED_SEC_BUSY", "stage": "full_index"}
    cov, cstart = sec_full_index.coverage_start(rdir / "fullindex", today, n), sec_full_index.coverage_start(offslot.cache_path(runtime, "universe_prices").parent / "fullindex", today)
    if cov is None: return {"status": "NO_INDEX", "index": idx_run}
    spath = rdir / "universe.json"; st = _load_dict(spath)
    if st.get("years") != years: st = {"years": years, "look": {}}
    look, ffiled, no_feat = st["look"], listing_lineage.request_start(today, years).isoformat(), listing_lineage.request_start(today, NO_FEATURE_YEARS).isoformat()
    new = research_new_members(sec_full_index.load_cached(rdir / "fullindex", today, n), cstart.isoformat() if cstart else None, ffiled, existing, sic)
    started, asked, busy, settled = clock_fn(), 0, False, lambda e: bool(e.get("done")) and ("x301d" in e or bool(e.get("skipped")))
    for m in new:
        if m["lf"] < no_feat and not settled(look.get(f"{m['cik']:010d}", {})): look[f"{m['cik']:010d}"] = {"done": True, "skipped": "NO_FEATURE_WINDOW"}
    for m in new:
        if settled(look.get(k := f"{m['cik']:010d}", {})): continue
        if (max_names is not None and asked >= max_names) or (max_seconds is not None and clock_fn() - started >= max_seconds): break
        e = look.setdefault(k, {})
        try:
            if "term" not in e or "x301d" not in e:
                e.pop("done", None); sub = json.loads(locked(offslot.SEC_SUBMISSIONS_URL.format(cik=m["cik"])).decode("utf-8")); rec, sic_now = (sub.get("filings") or {}).get("recent") or {}, str(sub.get("sic") or "") or None
                e.update(term=terminal_reason(rec, date.fromisoformat(m["lf"]), today, sic_now), xd=delisting_day(rec), x301d=item_day(rec, "3.01"), x103d=item_day(rec, "1.03"), tu=today.isoformat(), tk=[str(t).upper() for t in (sub.get("tickers") or []) if isinstance(t, str)][:1], sic=sic_now)
            if not pit_store.path(rdir / "sec_pit", m["cik"]).is_file() and e.get("sic") not in pit.SPAC_SIC | pit.FUND_SIC | pit.TRUST_SIC:
                try: pit_store.write(rdir / "sec_pit", pit_store.record(json.loads(locked(offslot.SEC_COMPANYFACTS_URL.format(cik=m["cik"])).decode("utf-8")), m["cik"], today))
                except urllib.error.HTTPError as err:
                    if err.code != 404: raise
                    pit_store.write(rdir / "sec_pit", _empty_pit(m["cik"], today))
            e["done"] = True
        except offslot.sec_lock.SecLockBusy: busy = True; break
        except (OSError, ValueError, TypeError, KeyError, UnicodeError, urllib.error.URLError): e["f"] = e.get("f", 0) + 1
        asked += 1
    members = [{**m, "lines": (e := look.get(f"{m['cik']:010d}") or {}).get("tk") or [], **({"xd": e.get("xd") or e["x301d"]} if e.get("xd") or e.get("x301d") else {})} for m in new if (look.get(f"{m['cik']:010d}") or {}).get("sic") not in pit.SPAC_SIC | pit.FUND_SIC | pit.TRUST_SIC]
    done, failing = sum(settled(look.get(f"{m['cik']:010d}", {})) for m in new), sum(bool(look.get(f"{m['cik']:010d}", {}).get("f")) and not settled(look[f"{m['cik']:010d}"]) for m in new)
    spath.parent.mkdir(parents=True, exist_ok=True)
    t05.write_cache_atomic(spath, {"asof": today.isoformat(), "years": years, "quarters": n, "coverage_start": cov.isoformat(), "collector_coverage_start": cstart.isoformat() if cstart else None, "floor_filed": ffiled, "members": members, "look": look, "progress": {"new_members": len(new), "looked_up": done, "remaining": len(new) - done, "failing": failing, "complete": done == len(new), "skipped_no_feature_window": sum(look.get(f"{m['cik']:010d}", {}).get("skipped") == "NO_FEATURE_WINDOW" for m in new)}})
    return {"status": "SKIPPED_SEC_BUSY" if busy else ("OK" if done == len(new) else "PARTIAL"), "index": idx_run, "coverage_start": cov.isoformat(), "new_members": len(new), "looked_up": done, "remaining": len(new) - done, "requests_this_run": asked}

def run_research(root: Path, now: datetime, years: int, *, fetch_fn: t05.FetchFn | None = None, min_interval: float = 0.6, max_names: int | None = None, max_seconds: float | None = None, sleep_fn: Callable[[float], None] = time.sleep, universe: bool = False, sec_fetch: Callable[[str], bytes] | None = None, sec_limiter: Any = None, stage: str = "both") -> dict[str, Any]:
    import v345_collect as offslot; runtime = Path(root).resolve()
    if not t05.price_gate.price_provider_admitted(t05.PROVIDER_ID, runtime, today=now.date()): return {"status": "SKIPPED_RIGHTS_GATE", "providers": [t05.PROVIDER_ID]}
    if not (members := (((offslot.load_fresh_cache(runtime, "universe_prices", now, ignore_age=True) or {}).get("payload") or {}).get("universe") or {}).get("members")): return {"status": "NO_UNIVERSE_STATE"}
    stage1 = run_research_universe(runtime, now, years, sec_fetch=sec_fetch, limiter=sec_limiter, max_names=max_names, max_seconds=max_seconds) if universe and stage in ("both", "universe") else None
    if stage1 is not None and stage == "universe": return stage1
    if universe: members = members + (_load_dict(research_dir(runtime) / "universe.json").get("members") or [])
    res = research_backfill(runtime, now.date(), years, [t for m in members for t in m["lines"]] + list(RESEARCH_BENCHMARKS), fetch_fn=fetch_fn or t05.default_http_fetch, limiter=t05.RateLimiter(min_interval, sleep_fn=sleep_fn), sleep_fn=sleep_fn, max_names=max_names, max_seconds=max_seconds)
    return res if stage1 is None else {**res, "status": "OK" if stage1.get("status") == "OK" and res["status"] == "OK" else "PARTIAL", "universe_stage": stage1}

week_slot = lambda ticker: int(cp.sha256_hex(ticker), 16) % 7
def plan(members: Iterable[dict[str, Any]], names: dict[str, dict[str, Any]], today: date) -> list[str]:
    day, catch, due = today.isoformat(), (today - timedelta(days=8)).isoformat(), set()
    for m in members:
        cand = bool(m.get("cand"))
        for t in m["lines"]:
            u = (names.get(t) or {}).get("u") or ""
            if not u or (u < day and (cand or week_slot(t) == today.weekday() or u <= catch)): due.add((u, not cand, t))
    return [t for _, _, t in sorted(due)]
is_live = lambda s: s.get("s") == "OK" and (date.fromisoformat(s["u"]) - date.fromisoformat(s["last"])).days <= STALE_DAYS
term_known = lambda entry, today: bool(entry and entry.get("term") and (entry["term"] != "NO_TERMINAL_FORM" or entry.get("tu", "") >= (today - timedelta(days=30)).isoformat()))

def needs_terminal(m: dict[str, Any], names: dict[str, dict[str, Any]], today: date, terms: dict[str, dict[str, Any]] | None = None) -> bool:
    got = [names[t] for t in m["lines"] if t in names]
    if m.get("bt"):
        entry = (terms or {}).get(f"{m['cik']:010d}")
        if m.get("own") and (m["lines"] and not got or any(s.get("s") == "FETCH_FAILED" for s in got)): return False
        if entry and "x301d" not in entry: return True
        return (not any(is_live(s) for s in got)) if entry and entry.get("term") == LIVE_OTC else (not term_known(entry, today))
    return bool(got) and not any(term_known(s, today) for s in got) and all(s.get("s") in ("OK", "NO_YAHOO_DATA") for s in got) and not any(is_live(s) for s in got)

def settle_backtest_only(members: list[dict[str, Any]], names: dict[str, dict[str, Any]], terms: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    out, terminal = Counter(), Counter()
    for m in members:
        got = [names[t] for t in m["lines"] if t in names]
        out["PENDING" if (m["lines"] and not got or any(s.get("s") == "FETCH_FAILED" for s in got)) else "REUSED_TICKER_REJECTED" if any(is_live(s) for s in got) and not m.get("own") else "PRICED" if any(s.get("s") == "OK" for s in got) else "PRICE_MISSING"] += 1
        terminal[next((e["term"] for e in [(terms or {}).get(f"{m['cik']:010d}"), *got] if e and e.get("term")), "PENDING")] += 1
    return {"members": len(members), "outcome": dict(sorted(out.items())), "terminal": dict(sorted(terminal.items()))}

def settle(members: Iterable[dict[str, Any]], names: dict[str, dict[str, Any]], asof: date, terms: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    mlist = list(members); backtest, mlist = settle_backtest_only([m for m in mlist if m.get("bt")], names, terms), [m for m in mlist if not m.get("bt")]
    out, tiers, eligible, reasons, dupes, two_y = Counter(), Counter(), [], Counter(), 0, (asof - timedelta(days=TWO_YEARS_DAYS)).isoformat()
    for m in mlist:
        got = [(t, names[t]) for t in sorted(m["lines"]) if t in names]
        if live := [(t, s) for t, s in got if is_live(s)]:
            t, s = min(live, key=lambda x: (-x[1]["dv60"], x[0])); dupes += len(live) - 1
            if s["px"] >= MIN_PRICE: tiers.update(k for k, v in TIERS.items() if s["n60"] >= MIN_WINDOW_BARS and s["dv60"] >= v)
            bucket = "FLOOR_PRICE" if s["px"] < MIN_PRICE else "FLOOR_LIQUIDITY" if (s["n60"] < MIN_WINDOW_BARS or s["dv60"] < MIN_DOLLAR_VOLUME) else "ELIGIBLE"
            if bucket == "ELIGIBLE": eligible.append({"cik": m["cik"], "ticker": t, "px": s["px"], "dv60": s["dv60"], "first": s["first"]})
            out[bucket] += 1; reasons["HISTORY_2Y" if s["first"] <= two_y else "RECENT_LISTING"] += 1; continue
        term = next((s["term"] for _, s in got if s.get("term") and s["term"] != "NO_TERMINAL_FORM"), None); ended = [s for _, s in got if s.get("s") in ("OK", "NO_YAHOO_DATA")]
        out[f"TERMINAL_{term}" if term else ("NO_TERMINAL_FORM" if all(s.get("term") for s in ended) else "TERMINAL_PENDING") if ended else "PENDING"] += 1
        if term: reasons[f"TERMINAL_{term}"] += 1
    stated = sum(reasons.values())
    return {"asof": asof.isoformat(), "members": len(mlist), "buckets": dict(sorted(out.items())), "duplicate_lines_dropped": dupes, "eligible": len(eligible), "tier_counts_price_ok": {k: tiers[k] for k in TIERS}, "history": dict(sorted(reasons.items())), "with_2y_or_reason_pct": round(100 * stated / len(mlist), 2) if mlist else 0.0, "complete": not (out["PENDING"] or out["TERMINAL_PENDING"] or backtest["outcome"].get("PENDING") or backtest["terminal"].get("PENDING")), "floors": {"min_price": MIN_PRICE, "min_dollar_volume_60d": MIN_DOLLAR_VOLUME}, "backtest_only": backtest, "eligible_rows": eligible}

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, required=True); ap.add_argument("--limit", type=int, default=None); ap.add_argument("--min-interval", type=float, default=0.6)
    ap.add_argument("--universe-only", action="store_true"); ap.add_argument("--max-seconds", type=float, default=None); ap.add_argument("--research-stage", choices=("both", "universe", "prices"), default="both"); ap.add_argument("--research-skip-universe", action="store_true"); ap.add_argument("--research-years", type=int, default=None)
    for k in ("cache-dir", "lines-dir", "pit-dir"): ap.add_argument(f"--{k}", type=Path, default=None)
    args = ap.parse_args(argv)
    if args.research_years is not None:
        res = run_research(args.root, cp.utc_now(), args.research_years, min_interval=args.min_interval, max_names=args.limit, max_seconds=args.max_seconds, universe=not args.research_skip_universe, stage=args.research_stage)
        print(json.dumps(res, sort_keys=True, separators=(",", ":"))); return 0 if res.get("status") in ("OK", "PARTIAL") else 1
    import v345_collect as offslot
    res = offslot.collect_universe_prices(args.root.resolve(), cp.utc_now(), max_names=args.limit if args.limit is not None else 10**6, min_interval=args.min_interval, max_seconds=args.max_seconds, rebuild_seconds=args.max_seconds, universe_only=args.universe_only, cache_dir=args.cache_dir, lines_dir=args.lines_dir, pit_dir=args.pit_dir)
    print(json.dumps(res, sort_keys=True, separators=(",", ":"))); return 0 if res.get("status") in ("OK", "PARTIAL", "SKIPPED_FRESH", "UNIVERSE_OK") else 1

if __name__ == "__main__": raise SystemExit(main())
