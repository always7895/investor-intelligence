#!/usr/bin/env python3
"""v3.5.1-r T1 U2/U3: 3y daily close+volume backfill for the PIT universe, terminal reasons from SEC forms, liquidity floors.

Pure functions plus the Yahoo bar fetch (admitted provider, scripts/build_t05_prices_fx.py: rate limiter, bounded retries, rights gate in the job).
The resumable job `collect_universe_prices` lives in scripts/v345_collect.py beside the other collectors. Local cache only (data/cache/universe_prices),
never KV. Bars are [yyyymmdd, close, adj_close, volume]; Yahoo's `close` is split-adjusted, so close * volume is consistent across a split.

CLI (the full backfill, run by the operator or the hourly collector): python scripts/universe_prices.py --root <runtime root> [--limit N] [--min-interval S]
Research mode (T2 r5 validation only, never the collector, which keeps 3 years): python scripts/universe_prices.py --root <runtime root> --research-years 10 [--max-seconds S]
fetches the longest daily history Yahoo has for every line of the PIT universe (plus QQQ and SOXX) once, with the same provider, rights gate and rate limit, into the separate local
cache data/cache/universe_prices_research/bars (state.json beside it; resumable; re-run after a delete to refresh). scripts/serenity_backtest_r5.py reads it when present.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import statistics
import sys
import time
import urllib.error
import urllib.parse
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterable

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))
import build_t05_prices_fx as t05  # noqa: E402
import listing_lineage  # noqa: E402
import pit_store  # noqa: E402
import universe_pit as pit  # noqa: E402

MIN_PRICE = 1.0                      # USD, last close
MIN_DOLLAR_VOLUME = 500_000.0        # USD, median of close * volume over the last 60 bars (T1 floor; shown in the footnote)
TIERS = {"0.3M": 300_000.0, "0.5M": MIN_DOLLAR_VOLUME, "1M": 1_000_000.0}   # tiered liquidity check for the T3 audit
WINDOW = 60
MIN_WINDOW_BARS = 20                 # fewer bars than this is a short history, not a liquidity verdict
STALE_DAYS = 10                      # a last bar older than this before the as-of date means the price series ended
HISTORY_YEARS = 3
TWO_YEARS_DAYS = 730
TERMINAL_TREATMENT = {"MERGER": "EXCLUDED_PRIMARY", "BANKRUPTCY": "MINUS_100", "DELISTED": "MINUS_100", "DEREGISTERED": "EXCLUDED_PRIMARY", "SPAC_SHELL": "EXCLUDED_PRIMARY"}
DEAL_FORMS = frozenset(("DEFM14A", "PREM14A", "DEFM14C", "SC TO-T", "SC 14D9"))   # target side only: an acquirer files S-4 and 8-K 2.01 for its own deals
DELIST_FORMS = frozenset(("25", "25-NSE", "15-12B", "15F-12B", "15F-12G", "15F-15D"))   # 15F-*: a foreign private issuer's exit from the Exchange Act, the counterpart of 15-12B/15-12G/15-15D
FPI_DEAL_6K = re.compile(r"merger agreement|agreement and plan of merger|(?:scheme|plan) of arrangement|recommended (?:cash )?(?:offer|acquisition)|tender offer|to be acquired|business combination agreement", re.I)
DEREG_FORMS = frozenset(("15-12G", "15-15D"))
EXCHANGE_DELIST_FORMS = frozenset(("25", "25-NSE", "15-12B", "15F-12B"))   # evidence that the CIK had an exchange listing (a deregistration form alone says nothing about an exchange)
LIVE_OTC = "LIVE_OTC"                # own (OTC) backtest member whose price still trades: no terminal event, T2 reads the price series (not in TERMINAL_TREATMENT)
MAX_FAILURES = 3
RESEARCH_SUBDIR = "universe_prices_research"
RESEARCH_MIN_YEARS, RESEARCH_MAX_YEARS = 4, 15   # parse_bars bounds one response at 4096 bars (about 16 years)
RESEARCH_BENCHMARKS = ("QQQ", "SOXX")            # R06 / R08 need their history too
REBUILD_MAX_SECONDS = 900.0
TOP_N = 200
_TICKER_OK = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-")


def day_int(d: date) -> int:
    return d.year * 10000 + d.month * 100 + d.day


def int_day(n: int) -> date:
    return date(n // 10000, n // 100 % 100, n % 100)


def parse_bars(raw: bytes) -> list[list[Any]]:
    """Yahoo v8 chart JSON -> sorted [yyyymmdd, close, adj_close, volume]; bars without a positive finite close are dropped."""
    result = ((json.loads(raw.decode("utf-8")).get("chart") or {}).get("result") or [None])[0]
    if not isinstance(result, dict):
        raise ValueError("YAHOO_CHART_EMPTY")
    times = result.get("timestamp") or []
    ind = result.get("indicators") or {}
    quote = (ind.get("quote") or [{}])[0]
    close, volume, adj = quote.get("close") or [], quote.get("volume") or [], ((ind.get("adjclose") or [{}])[0].get("adjclose")) or []
    if len(times) > 4096 or len(close) != len(times):
        raise ValueError("MARKET_HISTORY_BOUND")
    by_day: dict[int, list[Any]] = {}
    for i, ts in enumerate(times):
        c = t05._finite(close[i])
        if type(ts) is not int or c is None or c <= 0:
            continue
        a = t05._finite(adj[i]) if i < len(adj) else None
        v = t05._finite(volume[i]) if i < len(volume) else None
        day = day_int(datetime.fromtimestamp(ts, timezone.utc).date())
        by_day[day] = [day, c, a if a and a > 0 else c, int(v) if v and v > 0 else 0]
    return [by_day[k] for k in sorted(by_day)]


def merge_bars(old: list[list[Any]], new: list[list[Any]], today: date) -> list[list[Any]]:
    """New bars replace old ones of the same day (a correction wins); anything older than the 3y window is trimmed."""
    keep = day_int(listing_lineage.request_start(today, HISTORY_YEARS) - timedelta(days=10))
    merged = {b[0]: b for b in old}
    merged.update({b[0]: b for b in new})
    return [merged[k] for k in sorted(merged) if k >= keep]


def bars_file(bars_dir: Path, ticker: str) -> Path:
    if not ticker or len(ticker) > 12 or not set(ticker) <= _TICKER_OK or ticker.startswith("."):
        raise ValueError("UNIVERSE_TICKER_INVALID")
    return bars_dir / f"{ticker}.json"


def prune_bars(bars_dir: Path, live: set[str], now_ts: float, days: float = 30.0) -> list[str]:
    """Delete the bar files of tickers that left the universe more than `days` days ago (file age = the last refresh); returns the tickers removed."""
    gone = []
    try:
        entries = list(os.scandir(bars_dir))
    except OSError:
        return gone
    for e in entries:
        if e.is_file() and e.name.endswith(".json") and e.name[:-5] not in live and now_ts - e.stat().st_mtime > days * 86400.0:
            Path(e.path).unlink(missing_ok=True)
            gone.append(e.name[:-5])
    return sorted(gone)


def load_bars(bars_dir: Path, ticker: str) -> list[list[Any]]:
    try:
        return json.loads(bars_file(bars_dir, ticker).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def fetch_bars(ticker: str, fetch_fn: t05.FetchFn, limiter: t05.RateLimiter, start: date, end: date, sleep_fn: Callable[[float], None]) -> list[list[Any]]:
    url = t05.YAHOO_CHART_URL.format(symbol=urllib.parse.quote(ticker, safe=""), period1=int(datetime(start.year, start.month, start.day, tzinfo=timezone.utc).timestamp()),
                                     period2=int(datetime(end.year, end.month, end.day, tzinfo=timezone.utc).timestamp()) + 86400)
    raw, _ = t05.bounded_fetch(url, fetch_fn, limiter, sleep_fn=sleep_fn)
    return parse_bars(raw)


def liquidity(bars: list[list[Any]], asof: date) -> dict[str, Any] | None:
    """U3 on bars up to `asof` (point in time): last close, 60-bar median dollar volume, floor verdicts and the 0.3/0.5/1M tier flags; None without bars."""
    rows = [b for b in bars if b[0] <= day_int(asof)]
    if not rows:
        return None
    window = rows[-WINDOW:]
    dv = statistics.median(b[1] * b[3] for b in window)
    return {"last": int_day(rows[-1][0]).isoformat(), "px": rows[-1][1], "dv60": round(dv, 2), "n60": len(window), "price_ok": rows[-1][1] >= MIN_PRICE,
            "dv_ok": len(window) >= MIN_WINDOW_BARS and dv >= MIN_DOLLAR_VOLUME, "tiers": {k: len(window) >= MIN_WINDOW_BARS and dv >= v for k, v in TIERS.items()}}


def terminal_reason(recent: dict[str, Any], last_bar: date | None, today: date, sic: str | None = None) -> str:
    """SPAC_SHELL / BANKRUPTCY / MERGER / DELISTED / DEREGISTERED / NO_TERMINAL_FORM from the `filings.recent` arrays (and `sic`) of the SEC submissions JSON, in the window
    around the last bar. 8-K item 1.03 is a bankruptcy and wins over everything (a de-SPAC that failed is -100% even if EDGAR still shows SIC 6770). SIC 6770 is a SPAC (a liquidated
    one returned trust cash: excluded, never -100%) only while no 8-K item 2.01 (business combination completed) was ever filed: after one it is an operating company. A delisting form (25, 25-NSE, 15-12B)
    is a merger only when TARGET-side evidence precedes it within a year (DEFM14A / DEFM14C / PREM14A, SC 14D9, SC TO-T: filings about this company as the subject);
    an acquirer's own S-4 or 8-K 2.01 never counts, so an acquirer that failed is a plain delisting. A foreign private issuer files 6-K and no proxy: a deal 6-K (its
    primaryDocDescription names a merger agreement, a scheme or plan of arrangement, a recommended offer or a tender offer) counts like a proxy, and a 15F-12B / 15F-12G / 15F-15D
    is a delisting form; a plain 15F with no deal evidence is DELISTED (documented choice, -100%). A voluntary deregistration (15-12G, 15-15D) alone is DEREGISTERED
    (went dark, outcome unknown: excluded in the primary run). shortcut: a take-private with no proxy form reads as DELISTED (-100%), upgrade with the 8-K text when T2 needs it.
    shortcut: the deal 6-K is read from primaryDocDescription (absent in a thin submissions block = no deal evidence), upgrade with the 6-K exhibit text."""
    lo = (last_bar or listing_lineage.request_start(today, HISTORY_YEARS)) - timedelta(days=365)
    hi = (last_bar or today) + timedelta(days=120)
    rows, items, ever_items = [], set(), set()
    n = len(recent.get("form", []))
    for form, filed, item, desc in zip(recent.get("form", []), recent.get("filingDate", []), recent.get("items", []) or [""] * n, recent.get("primaryDocDescription", []) or [""] * n):
        if form == "8-K":
            ever_items.update(str(item).split(","))   # any date: a business combination closed years ago still makes the 6770 code stale
        try:
            day = date.fromisoformat(filed)
        except (TypeError, ValueError):
            continue
        if lo <= day <= hi:
            rows.append(("6-K DEAL" if form == "6-K" and FPI_DEAL_6K.search(str(desc or "")) else form, day))
            if form == "8-K":
                items.update(str(item).split(","))
    if "1.03" in items:
        return "BANKRUPTCY"
    if sic in pit.SPAC_SIC and "2.01" not in ever_items:
        return "SPAC_SHELL"
    delisted = [d for f, d in rows if f in DELIST_FORMS]
    if delisted:
        first = min(delisted)
        return "MERGER" if any(f in DEAL_FORMS | {"6-K DEAL"} and first - timedelta(days=365) <= d <= first for f, d in rows) else "DELISTED"
    return "DEREGISTERED" if any(f in DEREG_FORMS for f, _ in rows) else "NO_TERMINAL_FORM"


def item_day(recent: dict[str, Any], item: str) -> str | None:
    """The earliest filing day of an 8-K in the `filings.recent` block that carries `item` (3.01 = notice of delisting or failure to satisfy a listing rule: the filer had an exchange listing;
    1.03 = bankruptcy), else None. The day, not a flag: the eligibility proxy stops at it."""
    n = len(recent.get("form", []))
    days = [d for f, d, i in zip(recent.get("form", []), recent.get("filingDate", []), recent.get("items", []) or [""] * n) if f == "8-K" and item in str(i).split(",") and isinstance(d, str) and pit._DAY.fullmatch(d)]
    return min(days) if days else None


def delisting_day(recent: dict[str, Any]) -> str | None:
    """The day of the last exchange delisting form in the `filings.recent` arrays of the SEC submissions JSON (any date in the block), else None: the proof that a CIK without a
    current exchange line was exchange-listed once (universe_pit.legacy_members `listing`).
    shortcut: the block holds about the last year or 1000 filings, upgrade with the older submission files if a listing end before that matters."""
    days = [d for f, d in zip(recent.get("form", []), recent.get("filingDate", [])) if f in EXCHANGE_DELIST_FORMS and isinstance(d, str) and pit._DAY.fullmatch(d)]
    return max(days) if days else None


def refresh(ticker: str, state: dict[str, Any] | None, bars_dir: Path, fetch_fn: t05.FetchFn, limiter: t05.RateLimiter, today: date, sleep_fn: Callable[[float], None]) -> dict[str, Any]:
    """One request for one line: the 3y history the first time, then the days since the last bar. Returns the new manifest entry; never raises on a data problem."""
    state = dict(state or {})
    old = load_bars(bars_dir, ticker)
    start = int_day(old[-1][0]) - timedelta(days=7) if old else listing_lineage.request_start(today, HISTORY_YEARS)
    try:
        bars = merge_bars(old, fetch_bars(ticker, fetch_fn, limiter, start, today, sleep_fn), today)
        state["f"] = 0
    except urllib.error.HTTPError as err:
        bars = old
        state["f"] = MAX_FAILURES if err.code in (400, 404, 410) else state.get("f", 0) + 1   # 404 = Yahoo has no such symbol (delisted lines included)
    except (ValueError, OSError, urllib.error.URLError, TimeoutError) as err:
        bars = old
        state["f"] = MAX_FAILURES if isinstance(err, ValueError) and str(err) == "YAHOO_CHART_EMPTY" else state.get("f", 0) + 1
    if bars:
        t05.write_cache_atomic(bars_file(bars_dir, ticker), bars)
        state.update(s="OK", first=int_day(bars[0][0]).isoformat(), n=len(bars), **{k: v for k, v in (liquidity(bars, today) or {}).items() if k in ("last", "px", "dv60", "n60")})
    else:
        state["s"] = "NO_YAHOO_DATA" if state.get("f", 0) >= MAX_FAILURES else "FETCH_FAILED"
    if state["s"] != "FETCH_FAILED":
        state["u"] = today.isoformat()
    return state


def scan_cache(ciks_dir: Path, store_dir: Path, today: date, *, max_seconds: float | None, clock_fn: Callable[[], float] = time.monotonic) -> dict[str, Any]:
    """Make sure every resident companyfacts file has a PIT store record (a file whose record is older than the file is read again); resumable at the wall-clock cap.
    Records are normally written at fetch time (v345_collect `sec_companyfacts`); this catches up what was fetched before the store existed. Returns {"scan", "scanned",
    "remaining", "complete"}, `scan` = the universe's view of every record (pit_store.scan_all)."""
    started = clock_fn()
    have = pit_store.listing(store_dir)
    todo = []
    for e in sorted((e for e in os.scandir(ciks_dir) if e.is_file() and pit.CIK_FILE.fullmatch(e.name)), key=lambda e: e.name):
        cik = int(e.name[3:13])
        if cik not in have or have[cik] < e.stat().st_mtime:
            todo.append((cik, e))
    scanned = 0
    for cik, e in todo:
        if max_seconds is not None and clock_fn() - started >= max_seconds:
            break
        try:
            facts = json.loads(Path(e.path).read_bytes().decode("utf-8"))
            pit_store.write(store_dir, pit_store.record(facts, cik, today, e.stat().st_mtime_ns))
        except (OSError, ValueError, UnicodeError, AttributeError):
            pit_store.write(store_dir, {"v": pit_store.VERSION, "cik": cik, "at": today.isoformat(), "m": None, "i": [], "r": {}, "c": None, "facts": {}})   # unreadable: no companyfacts
        scanned += 1
    return {"scan": pit_store.scan_all(store_dir), "scanned": scanned, "remaining": len(todo) - scanned, "complete": scanned == len(todo)}


def pick_candidates(members: list[dict[str, Any]], scan: dict[str, dict[str, Any]], cohort_ciks: Iterable[int], top_ciks: Iterable[int], cap: int) -> tuple[list[int], dict[str, int]]:
    """The names that get a daily price refresh, in priority order, at most `cap`: the live cohort, the last universe top 200, then names whose r4 KEPT fundamental rules
    (R01/R02/R04, latest filing) have no FAIL and at least one PASS (UNKNOWN is neutral), best first (passes, capture score, CIK). Backtest-only members are never candidates."""
    current = {m["cik"] for m in members if not m.get("bt")}
    picked: dict[int, str] = {}
    for source, ciks in (("cohort", sorted(set(cohort_ciks))), ("top200", list(top_ciks))):
        for c in ciks:
            if c in current:
                picked.setdefault(c, source)
    kept = []
    for c in sorted(current - set(picked)):
        rules = [(scan.get(f"{c:010d}") or {}).get("r", {}).get(r) for r in pit_store.SCAN_RULES]
        if "FAIL" not in rules and "PASS" in rules:
            kept.append((-rules.count("PASS"), -((scan.get(f"{c:010d}") or {}).get("c") or 0.0), c))
    for _, _, c in sorted(kept):
        picked[c] = "kept_rules"
    chosen = list(picked)[:cap]
    counts = {k: sum(1 for c in chosen if picked[c] == k) for k in ("cohort", "top200", "kept_rules")}
    return chosen, {**counts, "cap": cap, "dropped_by_cap": len(picked) - len(chosen)}


def rebuild(lines_raw: bytes, ciks_dir: Path, store_dir: Path, today: date, *, historical: dict[int, dict[str, Any]], sic: dict[int, str | None], last_tickers: dict[int, str], names: dict[int, str],
            cohort_tickers: Iterable[str], top_ciks: Iterable[int], cap: int, max_seconds: float | None, clock_fn: Callable[[], float] = time.monotonic,
            listing: dict[int, str | None] | None = None) -> dict[str, Any]:
    """U1 on today's data, weekly: catch the PIT store up with the resident companyfacts files (resumable, wall-clock capped), then the PIT universe from the store, with its
    backtest-only members (CIKs of the 12-quarter EDGAR index `historical` = {cik: {"lf": last filed, "form", "name"}} without a current ticker) and the candidate set.
    {"complete": False, ...} when the cap stopped the catch-up: the caller keeps the previous universe and calls again."""
    started = clock_fn()
    res = scan_cache(ciks_dir, store_dir, today, max_seconds=max_seconds, clock_fn=clock_fn)
    if not res["complete"]:
        return {"complete": False, "scanned": res["scanned"], "remaining": res["remaining"], "seconds": round(clock_fn() - started, 1)}
    scan = res["scan"]
    lines = pit.parse_exchange_lines(lines_raw)
    current = {x["cik"] for x in lines}
    filings = {c: [tuple(x) for x in scan[f"{c:010d}"]["i"]] if f"{c:010d}" in scan else None for c in current}
    legacy_ciks = sorted(({int(k) for k in scan} | set(historical)) - current)
    filings.update({c: [tuple(x) for x in scan[f"{c:010d}"]["i"]] if f"{c:010d}" in scan else [(historical[c]["lf"], historical[c]["form"])] for c in legacy_ciks})
    built = pit.build(today, lines, filings, sic, [{"cik": c, "ticker": last_tickers.get(c), "name": names.get(c) or (historical.get(c) or {}).get("name", "")} for c in legacy_ciks], listing)
    by_ticker = {x["ticker"]: x["cik"] for x in lines}
    chosen, counts = pick_candidates(built["members"], scan, [by_ticker[t] for t in cohort_tickers if t in by_ticker], top_ciks, cap)
    cand = set(chosen)
    members = [{**{k: m[k] for k in ("cik", "filer", "lines")}, **({"bt": True, "lf": (historical.get(m["cik"]) or {}).get("lf"), **({"own": True} if m.get("own") else {}), **({"xd": m["xd"]} if m.get("xd") else {})} if m.get("bt") else {}), **({"cand": True} if m["cik"] in cand else {})} for m in built["members"]]
    return {"complete": True, "asof": built["asof"], "receipt": {**built["receipt"], "candidates": counts}, "members": members, "scanned": res["scanned"],
            "seconds": round(clock_fn() - started, 1)}


def research_bars_dir(runtime: Path) -> Path:
    """The research-only bar cache, a sibling of data/cache/universe_prices: the collector never reads or writes it."""
    return Path(runtime) / "data" / "cache" / RESEARCH_SUBDIR / "bars"


def research_backfill(runtime: Path, today: date, years: int, tickers: Iterable[str], *, fetch_fn: t05.FetchFn, limiter: t05.RateLimiter, sleep_fn: Callable[[float], None],
                      max_names: int | None = None, max_seconds: float | None = None, clock_fn: Callable[[], float] = time.monotonic) -> dict[str, Any]:
    """One request per line for the longest daily history up to `years` back (Yahoo returns what it has), written whole to the research cache. Lines already answered (OK or no data) are not asked
    again; a transient failure is retried on the next run up to MAX_FAILURES. Resumable at `max_names` / `max_seconds`; the state file is saved every 50 lines and at the end."""
    if not RESEARCH_MIN_YEARS <= years <= RESEARCH_MAX_YEARS:
        raise ValueError("RESEARCH_YEARS_RANGE")
    bars_dir = research_bars_dir(runtime)
    state_path = bars_dir.parent / "state.json"
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    if state.get("years") != years:
        state = {"years": years, "names": {}}   # another depth: ask again (the files are overwritten whole)
    names = state["names"]
    wanted = sorted(set(tickers))
    todo = [t for t in wanted if names.get(t, {}).get("s") not in ("OK", "NO_YAHOO_DATA")]
    start, started, done = listing_lineage.request_start(today, years), clock_fn(), 0

    def save() -> None:
        t05.write_cache_atomic(state_path, {**state, "asof": today.isoformat()})

    for t in todo:
        if (max_names is not None and done >= max_names) or (max_seconds is not None and clock_fn() - started >= max_seconds):
            break
        entry = dict(names.get(t, {}))
        try:
            bars = fetch_bars(t, fetch_fn, limiter, start, today, sleep_fn)
            t05.write_cache_atomic(bars_file(bars_dir, t), bars)
            entry.update(s="OK", first=int_day(bars[0][0]).isoformat(), last=int_day(bars[-1][0]).isoformat(), n=len(bars), f=0)
        except urllib.error.HTTPError as err:
            entry.update(f=MAX_FAILURES if err.code in (400, 404, 410) else entry.get("f", 0) + 1)
        except (ValueError, OSError, urllib.error.URLError, TimeoutError) as err:
            final = isinstance(err, ValueError) and str(err) in ("YAHOO_CHART_EMPTY", "UNIVERSE_TICKER_INVALID")
            entry.update(f=MAX_FAILURES if final else entry.get("f", 0) + 1)
        if entry.get("s") != "OK":
            entry["s"] = "NO_YAHOO_DATA" if entry.get("f", 0) >= MAX_FAILURES else "FETCH_FAILED"
        entry["u"] = today.isoformat()
        names[t] = entry
        done += 1
        if done % 50 == 0:
            save()
    save()
    remaining = sum(names.get(t, {}).get("s") not in ("OK", "NO_YAHOO_DATA") for t in wanted)
    return {"status": "OK" if not remaining else "PARTIAL", "years": years, "lines": len(wanted), "requested": done, "remaining": remaining,
            "ok": sum(names.get(t, {}).get("s") == "OK" for t in wanted), "no_data": sum(names.get(t, {}).get("s") == "NO_YAHOO_DATA" for t in wanted)}


NO_FEATURE_YEARS = 5   # a member whose last periodic report is older than this has no row: the compact facts keep 6 years and a feature needs a year-on-year comparison. It stays in the survivor list but costs no SEC request


def research_dir(runtime: Path) -> Path:
    return Path(runtime) / "data" / "cache" / RESEARCH_SUBDIR


def research_new_members(historical: dict[int, dict[str, str]], covered_before: str | None, floor_filed: str, existing: set[int], sic: dict[int, str | None]) -> list[dict[str, Any]]:
    """Backtest-only members only the research index knows: filers whose last periodic report is on or after `floor_filed` but BEFORE `covered_before` (the start of the collector's 12-quarter
    index, which already decided everything newer), not already members, not SPAC / fund / trust by SIC or name. Price line unknown until the submissions lookup names a ticker."""
    out = []
    for cik, h in sorted(historical.items()):
        if cik in existing or h["lf"] < floor_filed or (covered_before and h["lf"] >= covered_before) or pit.structural_bucket(h.get("name") or "", sic.get(cik)):
            continue
        out.append({"cik": cik, "filer": "FPI" if h.get("form") in pit.FPI_FORMS else "DOMESTIC", "lines": [], "bt": True, "lf": h["lf"], "name": h.get("name") or ""})
    return out


def run_research_universe(root: Path, now: datetime, years: int, *, sec_fetch: Callable[[str], bytes] | None = None, limiter: Any = None, max_names: int | None = None,
                          max_seconds: float | None = None, clock_fn: Callable[[], float] = time.monotonic) -> dict[str, Any]:
    """Research stage 1, SEC only: the full-index for `years` x 4 quarters (about 40 requests for 10 years, cached; the collector keeps 12), the research-only backtest members it adds,
    and for each of them one submissions request (terminal reason, delisting day, ticker) and one companyfacts request (compact PIT record into <research dir>/sec_pit), through the same
    fair-access lock and rate limiter as the collector. State: <research dir>/universe.json (resumable at max_names / max_seconds; a looked-up member is not asked again)."""
    import pit_store
    import sec_full_index
    import v345_collect as offslot
    runtime, today = Path(root).resolve(), now.date()
    rdir = research_dir(runtime)
    rate = limiter or offslot.SecRateLimiter()
    sec = sec_fetch

    def locked(url: str) -> bytes:
        nonlocal sec
        sec = sec or offslot.sec_http_fetcher()
        rate.acquire()
        with offslot.sec_lock.sec_fair_access(runtime, wait_seconds=offslot.SEC_LOCK_WAIT_SECONDS):
            return sec(url)

    n = 4 * years
    doc = offslot.load_fresh_cache(runtime, "universe_prices", now, ignore_age=True)
    payload = (doc or {}).get("payload") or {}
    existing = {m["cik"] for m in ((payload.get("universe") or {}).get("members") or [])}
    sec_doc = offslot.load_fresh_cache(runtime, "sec_universe", now, ignore_age=True)
    sic = {int(k): r.get("s") for k, r in (((sec_doc or {}).get("payload") or {}).get("records") or {}).items()}
    try:
        index_run = sec_full_index.refresh(rdir / "fullindex", today, now, locked, n)
    except offslot.sec_lock.SecLockBusy:
        return {"status": "SKIPPED_SEC_BUSY", "stage": "full_index"}
    coverage = sec_full_index.coverage_start(rdir / "fullindex", today, n)
    collector_start = sec_full_index.coverage_start(offslot.cache_path(runtime, "universe_prices").parent / "fullindex", today)
    if coverage is None:
        return {"status": "NO_INDEX", "index": index_run}
    state_path = rdir / "universe.json"
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    if state.get("years") != years:
        state = {"years": years, "look": {}}
    look = state["look"]
    floor_filed = listing_lineage.request_start(today, years).isoformat()   # the member list is as long as the research history (R27 P3-C); the survivor floor of the backtest includes it
    no_feature = listing_lineage.request_start(today, NO_FEATURE_YEARS).isoformat()
    new = research_new_members(sec_full_index.load_cached(rdir / "fullindex", today, n), collector_start.isoformat() if collector_start else None, floor_filed, existing, sic)
    started, asked, busy = clock_fn(), 0, False
    def settled(e: dict[str, Any]) -> bool:
        """Looked up with the current schema: the 8-K 3.01 / 1.03 days (x301d) are in the entry. An entry of an older schema (x301 flag only, or none) is asked again (R29 P3-H)."""
        return bool(e.get("done")) and ("x301d" in e or bool(e.get("skipped")))

    for m in new:   # no request for a member that cannot have a row; it is settled at once (and counted)
        if m["lf"] < no_feature and not settled(look.get(f"{m['cik']:010d}", {})):
            look[f"{m['cik']:010d}"] = {"done": True, "skipped": "NO_FEATURE_WINDOW"}
    for m in new:
        key = f"{m['cik']:010d}"
        if settled(look.get(key, {})):
            continue
        if (max_names is not None and asked >= max_names) or (max_seconds is not None and clock_fn() - started >= max_seconds):
            break
        entry = look.setdefault(key, {})
        try:
            if "term" not in entry or "x301d" not in entry:
                entry.pop("done", None)
                sub = json.loads(locked(offslot.SEC_SUBMISSIONS_URL.format(cik=m["cik"])).decode("utf-8"))
                recent = (sub.get("filings") or {}).get("recent") or {}
                sic_now = str(sub.get("sic") or "") or None
                entry.update(term=terminal_reason(recent, date.fromisoformat(m["lf"]), today, sic_now), xd=delisting_day(recent), x301d=item_day(recent, "3.01"), x103d=item_day(recent, "1.03"), tu=today.isoformat(),
                             tk=[str(t).upper() for t in (sub.get("tickers") or []) if isinstance(t, str)][:1], sic=sic_now)
            if not pit_store.path(rdir / "sec_pit", m["cik"]).is_file() and entry.get("sic") not in pit.SPAC_SIC and entry.get("sic") not in pit.FUND_SIC | pit.TRUST_SIC:
                try:
                    facts = json.loads(locked(offslot.SEC_COMPANYFACTS_URL.format(cik=m["cik"])).decode("utf-8"))
                    pit_store.write(rdir / "sec_pit", pit_store.record(facts, m["cik"], today))
                except urllib.error.HTTPError as err:
                    if err.code != 404:
                        raise
                    pit_store.write(rdir / "sec_pit", {"v": pit_store.VERSION, "cik": m["cik"], "at": today.isoformat(), "m": None, "i": [], "r": {}, "c": None, "facts": {}})   # no XBRL facts: an empty record
            entry["done"] = True
        except offslot.sec_lock.SecLockBusy:
            busy = True
            break
        except (OSError, ValueError, TypeError, KeyError, UnicodeError, urllib.error.URLError):
            entry["f"] = entry.get("f", 0) + 1   # transient: asked again next run
        asked += 1
    members = []
    for m in new:
        e = look.get(f"{m['cik']:010d}") or {}
        if e.get("sic") in pit.SPAC_SIC or e.get("sic") in pit.FUND_SIC | pit.TRUST_SIC:
            continue   # structural by the SIC the lookup found
        members.append({**m, "lines": e.get("tk") or [], **({"xd": e.get("xd") or e["x301d"]} if e.get("xd") or e.get("x301d") else {})})   # xd = the day the exchange listing ended (Form 25), else the first delisting notice (8-K 3.01): without it the row builder takes no row of a backtest member
    done = sum(settled(look.get(f"{m['cik']:010d}", {})) for m in new)
    failing = sum(bool(look.get(f"{m['cik']:010d}", {}).get("f")) and not settled(look[f"{m['cik']:010d}"]) for m in new)
    doc_out = {"asof": today.isoformat(), "years": years, "quarters": n, "coverage_start": coverage.isoformat(), "collector_coverage_start": collector_start.isoformat() if collector_start else None,
               "floor_filed": floor_filed, "members": members, "look": look,
               "progress": {"new_members": len(new), "looked_up": done, "remaining": len(new) - done, "failing": failing, "complete": done == len(new),
                            "skipped_no_feature_window": sum(look.get(f"{m['cik']:010d}", {}).get("skipped") == "NO_FEATURE_WINDOW" for m in new)}}   # the backtest reads `complete` (R27 P2-D)
    state_path.parent.mkdir(parents=True, exist_ok=True)
    t05.write_cache_atomic(state_path, doc_out)
    return {"status": "SKIPPED_SEC_BUSY" if busy else ("OK" if done == len(new) else "PARTIAL"), "index": index_run, "coverage_start": coverage.isoformat(), "new_members": len(new), "looked_up": done,
            "remaining": len(new) - done, "requests_this_run": asked}


def run_research(root: Path, now: datetime, years: int, *, fetch_fn: t05.FetchFn | None = None, min_interval: float = 0.6, max_names: int | None = None, max_seconds: float | None = None,
                 sleep_fn: Callable[[float], None] = time.sleep, universe: bool = False, sec_fetch: Callable[[str], bytes] | None = None, sec_limiter: Any = None,
                 stage: str = "both") -> dict[str, Any]:
    """The research run: (with `universe`) stage 1 the research-only backtest members and their SEC lookups over a full-index of `years` x 4 quarters, then the price backfill for the lines of the
    current universe_prices state (every member line, backtest-only ones included), the research-only members' tickers and the benchmarks, behind the same price rights gate."""
    import v345_collect as offslot
    runtime = Path(root).resolve()
    if not t05.price_gate.price_provider_admitted(t05.PROVIDER_ID, runtime, today=now.date()):
        return {"status": "SKIPPED_RIGHTS_GATE", "providers": [t05.PROVIDER_ID]}
    doc = offslot.load_fresh_cache(runtime, "universe_prices", now, ignore_age=True)
    members = (((doc or {}).get("payload") or {}).get("universe") or {}).get("members")
    if not members:
        return {"status": "NO_UNIVERSE_STATE"}
    stage1: dict[str, Any] | None = None
    if universe and stage in ("both", "universe"):
        stage1 = run_research_universe(runtime, now, years, sec_fetch=sec_fetch, limiter=sec_limiter, max_names=max_names, max_seconds=max_seconds)
        if stage == "universe":
            return stage1   # SEC only: the status of stage 1 is the status of the run
    if universe:
        try:
            members = members + json.loads((research_dir(runtime) / "universe.json").read_text(encoding="utf-8"))["members"]
        except (OSError, ValueError, KeyError):
            pass
    tickers = [t for m in members for t in m["lines"]] + list(RESEARCH_BENCHMARKS)
    res = research_backfill(runtime, now.date(), years, tickers, fetch_fn=fetch_fn or t05.default_http_fetch, limiter=t05.RateLimiter(min_interval, sleep_fn=sleep_fn), sleep_fn=sleep_fn,
                            max_names=max_names, max_seconds=max_seconds)
    if stage1 is None:
        return res
    return {**res, "status": "OK" if stage1.get("status") == "OK" and res["status"] == "OK" else "PARTIAL", "universe_stage": stage1}   # "repeat until OK" must not stop with stage 1 unfinished


def week_slot(ticker: str) -> int:
    """The weekday (0 = Monday) a non-candidate line is refreshed on: a stable hash, so the rest of the universe spreads evenly over the 7 days."""
    return int(hashlib.sha256(ticker.encode("utf-8")).hexdigest(), 16) % 7


def plan(members: Iterable[dict[str, Any]], names: dict[str, dict[str, Any]], today: date) -> list[str]:
    """The lines to fetch today, in order. A line never fetched is always due (the 3y fill). After that a candidate line (member flag "cand": cohort, top 200, r4 KEPT
    rule passes) is due every day, any other line once a week on its own weekday, or as soon as it is 8 days old (catch-up after missed runs). Daily request bound
    = candidate lines + about one seventh of the rest."""
    day, catch_up = today.isoformat(), (today - timedelta(days=8)).isoformat()
    due: list[tuple[str, bool, str]] = []
    for m in members:
        cand = bool(m.get("cand"))
        for t in m["lines"]:
            u = (names.get(t) or {}).get("u") or ""
            if not u or (u < day and (cand or week_slot(t) == today.weekday() or u <= catch_up)):
                due.append((u, not cand, t))
    return [t for _, _, t in sorted(set(due))]


def is_live(s: dict[str, Any]) -> bool:
    """A price series that still traded when it was last fetched: the last bar is within STALE_DAYS of the fetch day (so a weekly refresh is not read as ended)."""
    return s.get("s") == "OK" and (date.fromisoformat(s["u"]) - date.fromisoformat(s["last"])).days <= STALE_DAYS


def term_known(entry: dict[str, Any] | None, today: date) -> bool:
    return bool(entry and entry.get("term") and (entry["term"] != "NO_TERMINAL_FORM" or entry.get("tu", "") >= (today - timedelta(days=30)).isoformat()))


def needs_terminal(m: dict[str, Any], names: dict[str, dict[str, Any]], today: date, terms: dict[str, dict[str, Any]] | None = None) -> bool:
    """True when the SEC forms should be asked why a CIK's price ended and nobody has yet (NO_TERMINAL_FORM is asked again after 30 days). A current member: every line
    ended or unknown to Yahoo, reason kept on the line. A backtest-only member: always, reason kept in `terms[cik]` (it may have no line at all). An own (OTC) member waits for its
    price fetch; while its series still trades its term is LIVE_OTC (its delisting form only dates the listing, `xd`), asked again only once the series ends."""
    got = [names[t] for t in m["lines"] if t in names]
    if m.get("bt"):
        entry = (terms or {}).get(f"{m['cik']:010d}")
        if m.get("own") and (m["lines"] and not got or any(s.get("s") == "FETCH_FAILED" for s in got)):
            return False   # its own price series decides what a reason would mean: wait for the fetch
        if entry and "x301d" not in entry:
            return True   # an answer stored before the listing evidence / the 3.01 and 1.03 days existed (older `terms`): ask once more, it is cheap and one-off
        if entry and entry.get("term") == LIVE_OTC:
            return not any(is_live(s) for s in got)   # ask again only when the series has ended since
        return not term_known(entry, today)
    return bool(got) and not any(term_known(s, today) for s in got) and all(s.get("s") in ("OK", "NO_YAHOO_DATA") for s in got) and not any(is_live(s) for s in got)


def settle_backtest_only(members: list[dict[str, Any]], names: dict[str, dict[str, Any]], terms: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    """Backtest-only members (no current ticker): price = what the provider still has under the last known ticker, else PRICE_MISSING (also when no ticker is known). A series
    that still trades under that ticker belongs to someone else (ticker reuse), so it is rejected and counted, never used. Terminal reason from `terms` or the line."""
    out: Counter[str] = Counter()
    terminal: Counter[str] = Counter()
    for m in members:
        got = [names[t] for t in m["lines"] if t in names]
        if m["lines"] and not got or any(s.get("s") == "FETCH_FAILED" for s in got):
            out["PENDING"] += 1
        elif any(is_live(s) for s in got) and not m.get("own"):
            out["REUSED_TICKER_REJECTED"] += 1
        elif any(s.get("s") == "OK" for s in got):
            out["PRICED"] += 1
        else:
            out["PRICE_MISSING"] += 1
        terminal[next((e["term"] for e in [(terms or {}).get(f"{m['cik']:010d}"), *got] if e and e.get("term")), "PENDING")] += 1
    return {"members": len(members), "outcome": dict(sorted(out.items())), "terminal": dict(sorted(terminal.items()))}


def settle(members: Iterable[dict[str, Any]], names: dict[str, dict[str, Any]], asof: date, terms: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    """Per current CIK one outcome (liquidity-dedupe of its lines, then the floors), counted; backtest-only members are settled apart and never eligible.
    Acceptance figure: share of CIKs with >= 2y of price or a stated reason."""
    out: Counter[str] = Counter()
    tiers: Counter[str] = Counter()
    eligible: list[dict[str, Any]] = []
    reasons: Counter[str] = Counter()
    duplicates = 0
    members = list(members)
    backtest = settle_backtest_only([m for m in members if m.get("bt")], names, terms)
    members = [m for m in members if not m.get("bt")]
    two_years = (asof - timedelta(days=TWO_YEARS_DAYS)).isoformat()
    for m in members:
        got = [(t, names[t]) for t in sorted(m["lines"]) if t in names]
        live = [(t, s) for t, s in got if is_live(s)]
        if live:
            t, s = min(live, key=lambda x: (-x[1]["dv60"], x[0]))
            duplicates += len(live) - 1
            if s["px"] >= MIN_PRICE:
                tiers.update(k for k, v in TIERS.items() if s["n60"] >= MIN_WINDOW_BARS and s["dv60"] >= v)
            if s["px"] < MIN_PRICE:
                bucket = "FLOOR_PRICE"
            elif s["n60"] < MIN_WINDOW_BARS or s["dv60"] < MIN_DOLLAR_VOLUME:
                bucket = "FLOOR_LIQUIDITY"
            else:
                bucket = "ELIGIBLE"
                eligible.append({"cik": m["cik"], "ticker": t, "px": s["px"], "dv60": s["dv60"], "first": s["first"]})
            out[bucket] += 1
            reasons["HISTORY_2Y" if s["first"] <= two_years else "RECENT_LISTING"] += 1
            continue
        term = next((s["term"] for t, s in got if s.get("term") and s["term"] != "NO_TERMINAL_FORM"), None)
        ended = [s for _, s in got if s.get("s") in ("OK", "NO_YAHOO_DATA")]   # a price series that stopped, or one Yahoo does not have
        if term:
            bucket = f"TERMINAL_{term}"
        elif ended:
            bucket = "NO_TERMINAL_FORM" if all(s.get("term") for s in ended) else "TERMINAL_PENDING"
        else:
            bucket = "PENDING"
        out[bucket] += 1
        if term:
            reasons[f"TERMINAL_{term}"] += 1
    stated = sum(reasons.values())
    return {"asof": asof.isoformat(), "members": len(members), "buckets": dict(sorted(out.items())), "duplicate_lines_dropped": duplicates, "eligible": len(eligible), "tier_counts_price_ok": {k: tiers[k] for k in TIERS},
            "history": dict(sorted(reasons.items())), "with_2y_or_reason_pct": round(100 * stated / len(members), 2) if members else 0.0,
            "complete": not (out["PENDING"] or out["TERMINAL_PENDING"] or backtest["outcome"].get("PENDING") or backtest["terminal"].get("PENDING")), "floors": {"min_price": MIN_PRICE, "min_dollar_volume_60d": MIN_DOLLAR_VOLUME}, "backtest_only": backtest, "eligible_rows": eligible}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True, help="runtime root (data/cache/universe_prices is written under it)")
    parser.add_argument("--limit", type=int, default=None, help="names to fetch in this run (default: no limit; the whole backfill)")
    parser.add_argument("--min-interval", type=float, default=0.6, help="seconds between Yahoo requests")
    parser.add_argument("--universe-only", action="store_true", help="rebuild the PIT universe from the companyfacts cache and stop (no price fetch, no price rights gate)")
    parser.add_argument("--max-seconds", type=float, default=None, help="wall-clock cap of the universe rebuild (default 900 s; resumable) and of the price fetch (default none)")
    parser.add_argument("--cache-dir", type=Path, default=None, help="companyfacts cache dir (read only here); default <runtime parent>/Cache/sec_companyfacts")
    parser.add_argument("--lines-dir", type=Path, default=None, help="where company_tickers_exchange.json is read and refreshed; default: the cache dir")
    parser.add_argument("--pit-dir", type=Path, default=None, help="the PIT store (written by the catch-up); default <cache dir>/../sec_pit")
    parser.add_argument("--research-stage", choices=("both", "universe", "prices"), default="both", help="research mode: universe = SEC only (full-index, research members, their lookups), prices = Yahoo only (the members' lines are read from the saved universe), both = one after the other")
    parser.add_argument("--research-skip-universe", action="store_true", help="research mode: price backfill only, without the research full-index / backtest members / SEC lookups")
    parser.add_argument("--research-years", type=int, default=None, help="research mode: fetch up to this many years (4-15) of daily history per line into data/cache/universe_prices_research (never read by the collector); --limit / --max-seconds bound a run")
    args = parser.parse_args(argv)
    if args.research_years is not None:
        res = run_research(args.root, datetime.now(timezone.utc), args.research_years, min_interval=args.min_interval, max_names=args.limit, max_seconds=args.max_seconds, universe=not args.research_skip_universe, stage=args.research_stage)
        print(json.dumps(res, sort_keys=True, separators=(",", ":")))
        return 0 if res.get("status") in ("OK", "PARTIAL") else 1
    import v345_collect as offslot
    res = offslot.collect_universe_prices(args.root.resolve(), datetime.now(timezone.utc), max_names=args.limit if args.limit is not None else 10 ** 6, min_interval=args.min_interval,
                                          max_seconds=args.max_seconds, rebuild_seconds=args.max_seconds, universe_only=args.universe_only, cache_dir=args.cache_dir, lines_dir=args.lines_dir, pit_dir=args.pit_dir)
    print(json.dumps(res, sort_keys=True, separators=(",", ":")))
    return 0 if res.get("status") in ("OK", "PARTIAL", "SKIPPED_FRESH", "UNIVERSE_OK") else 1


if __name__ == "__main__":
    raise SystemExit(main())
