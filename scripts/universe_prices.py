#!/usr/bin/env python3
"""v3.5.1-r T1 U2/U3: 3y daily close+volume backfill for the PIT universe, terminal reasons from SEC forms, liquidity floors.

Pure functions plus the Yahoo bar fetch (admitted provider, scripts/build_t05_prices_fx.py: rate limiter, bounded retries, rights gate in the job).
The resumable job `collect_universe_prices` lives in scripts/v345_collect.py beside the other collectors. Local cache only (data/cache/universe_prices),
never KV. Bars are [yyyymmdd, close, adj_close, volume]; Yahoo's `close` is split-adjusted, so close * volume is consistent across a split.

CLI (the full backfill, run by the operator or the hourly collector): python scripts/universe_prices.py --root <runtime root> [--limit N] [--min-interval S]
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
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

MIN_PRICE = 1.0                      # USD, last close
MIN_DOLLAR_VOLUME = 500_000.0        # USD, median of close * volume over the last 60 bars (T1 floor; shown in the footnote)
TIERS = {"0.3M": 300_000.0, "0.5M": MIN_DOLLAR_VOLUME, "1M": 1_000_000.0}   # tiered liquidity check for the T3 audit
WINDOW = 60
MIN_WINDOW_BARS = 20                 # fewer bars than this is a short history, not a liquidity verdict
STALE_DAYS = 10                      # a last bar older than this before the as-of date means the price series ended
HISTORY_YEARS = 3
TWO_YEARS_DAYS = 730
TERMINAL_TREATMENT = {"MERGER": "EXCLUDED_PRIMARY", "BANKRUPTCY": "MINUS_100", "DELISTED": "MINUS_100"}
DEAL_FORMS = frozenset(("DEFM14A", "PREM14A", "DEFM14C", "S-4", "SC TO-T", "SC 14D9"))
DEAL_ITEMS = frozenset(("2.01", "5.01"))
DELIST_FORMS = frozenset(("25", "25-NSE", "15-12B", "15-12G", "15-15D"))
MAX_FAILURES = 3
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


def terminal_reason(recent: dict[str, Any], last_bar: date | None, today: date) -> str:
    """MERGER / BANKRUPTCY / DELISTED / NO_TERMINAL_FORM from the `filings.recent` arrays of the SEC submissions JSON, in the window around the last bar.
    Delisting form (25, 25-NSE, 15-12B/G, 15-15D) after a deal filing (DEFM14A, S-4, tender offer, 8-K item 2.01 or 5.01) is a merger; 8-K item 1.03 is a
    bankruptcy; a delisting form without either is a plain delisting. shortcut: the acquirer is not named, upgrade with the 8-K text when T2 needs it."""
    lo = (last_bar or listing_lineage.request_start(today, HISTORY_YEARS)) - timedelta(days=365)
    hi = (last_bar or today) + timedelta(days=120)
    forms, items = set(), set()
    for form, filed, item in zip(recent.get("form", []), recent.get("filingDate", []), recent.get("items", []) or [""] * len(recent.get("form", []))):
        try:
            if lo <= date.fromisoformat(filed) <= hi:
                forms.add(form)
                if form == "8-K":
                    items.update(str(item).split(","))
        except (TypeError, ValueError):
            continue
    if "1.03" in items:
        return "BANKRUPTCY"
    if forms & DELIST_FORMS:
        return "MERGER" if forms & DEAL_FORMS or items & DEAL_ITEMS else "DELISTED"
    return "NO_TERMINAL_FORM"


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


def is_live(s: dict[str, Any]) -> bool:
    """A price series that still traded when it was last fetched: the last bar is within STALE_DAYS of the fetch day (so a weekly refresh is not read as ended)."""
    return s.get("s") == "OK" and (date.fromisoformat(s["u"]) - date.fromisoformat(s["last"])).days <= STALE_DAYS


def needs_terminal(m: dict[str, Any], names: dict[str, dict[str, Any]], today: date) -> bool:
    """True when the SEC forms should be asked why this CIK's price ended: every line ended or unknown to Yahoo (a backtest-only member always, even with a live series
    under its old ticker) and no reason yet (NO_TERMINAL_FORM is asked again after 30 days)."""
    got = [names[t] for t in m["lines"] if t in names]
    stale_before = (today - timedelta(days=30)).isoformat()
    known = any(s.get("term") and (s["term"] != "NO_TERMINAL_FORM" or s.get("tu", "") >= stale_before) for s in got)
    return bool(got) and not known and all(s.get("s") in ("OK", "NO_YAHOO_DATA") for s in got) and (bool(m.get("bt")) or not any(is_live(s) for s in got))


def settle_backtest_only(members: list[dict[str, Any]], names: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Backtest-only members (no current ticker): price = what the provider still has under the last known ticker, else PRICE_MISSING. A series that still trades
    under that ticker belongs to someone else (ticker reuse), so it is rejected and counted, never used."""
    out: Counter[str] = Counter()
    terminal: Counter[str] = Counter()
    for m in members:
        got = [names[t] for t in m["lines"] if t in names]
        if not got:
            out["PENDING"] += 1
            terminal["PENDING"] += 1
            continue
        if any(s.get("s") == "FETCH_FAILED" for s in got):
            out["PENDING"] += 1
        elif any(is_live(s) for s in got):
            out["REUSED_TICKER_REJECTED"] += 1
        elif any(s.get("s") == "OK" for s in got):
            out["PRICED"] += 1
        else:
            out["PRICE_MISSING"] += 1
        terminal[next((s["term"] for s in got if s.get("term")), "PENDING")] += 1
    return {"members": len(members), "outcome": dict(sorted(out.items())), "terminal": dict(sorted(terminal.items()))}


def settle(members: Iterable[dict[str, Any]], names: dict[str, dict[str, Any]], asof: date) -> dict[str, Any]:
    """Per current CIK one outcome (liquidity-dedupe of its lines, then the floors), counted; backtest-only members are settled apart and never eligible.
    Acceptance figure: share of CIKs with >= 2y of price or a stated reason."""
    out: Counter[str] = Counter()
    tiers: Counter[str] = Counter()
    eligible: list[dict[str, Any]] = []
    reasons: Counter[str] = Counter()
    duplicates = 0
    members = list(members)
    backtest = settle_backtest_only([m for m in members if m.get("bt")], names)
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
    args = parser.parse_args(argv)
    import v345_collect as offslot
    res = offslot.collect_universe_prices(args.root.resolve(), datetime.now(timezone.utc), max_names=args.limit if args.limit is not None else 10 ** 6,
                                          min_interval=args.min_interval, max_seconds=None)
    print(json.dumps(res, sort_keys=True, separators=(",", ":")))
    return 0 if res.get("status") in ("OK", "PARTIAL", "SKIPPED_FRESH") else 1


if __name__ == "__main__":
    raise SystemExit(main())
