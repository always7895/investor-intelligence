"""v3.5.1-r U2/U3/U4: PIT universe price+volume backfill (fixture fetch only)."""
from __future__ import annotations
import json, os, sys, tempfile, unittest, urllib.error
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import universe_prices as up  # noqa: E402

NOW = datetime(2026, 11, 28, 12, 0, 0, tzinfo=timezone.utc)
TODAY = NOW.date()
def ts(day: date) -> int: return int(datetime(day.year, day.month, day.day, 14, 30, tzinfo=timezone.utc).timestamp())
def chart(rows):
    return json.dumps({"chart": {"result": [{"meta": {}, "timestamp": [ts(d) for d, _, _ in rows], "indicators": {
        "quote": [{"close": [c for _, c, _ in rows], "volume": [v for _, _, v in rows]}],
        "adjclose": [{"adjclose": [None if c is None else c * 0.9 for _, c, _ in rows]}]}}], "error": None}}).encode()
def weekdays(start: date, end: date):
    d = start
    while d <= end:
        if d.weekday() < 5: yield d
        d += timedelta(days=1)

class ParseAndFloorTests(unittest.TestCase):
    def test_parse_bars_floors_pit_and_median(self):
        rows = [(date(2026, 11, 2), 10.0, 1000), (date(2026, 11, 3), None, 5), (date(2026, 11, 4), 12.5, None), (date(2026, 11, 5), -1.0, 9)]
        self.assertEqual(up.parse_bars(chart(rows)), [[20261102, 10.0, 9.0, 1000], [20261104, 12.5, 11.25, 0]])
        with self.assertRaises(ValueError): up.parse_bars(b'{"chart":{"result":null}}')
        days = list(weekdays(date(2026, 8, 1), date(2026, 11, 27)))
        bars = [[up.day_int(d), 5.0, 5.0, 100_000] for d in days]; liq = up.liquidity(bars, TODAY)
        self.assertTrue(liq["price_ok"] and liq["dv_ok"] and liq["tiers"] == {"0.3M": True, "0.5M": True, "1M": False})
        self.assertFalse(up.liquidity([[b[0], 0.99, 0.99, 10 ** 9] for b in bars], TODAY)["price_ok"])
        self.assertFalse(up.liquidity([[b[0], 5.0, 5.0, 99_999] for b in bars], TODAY)["dv_ok"])
        self.assertFalse(up.liquidity(bars[:19], TODAY)["dv_ok"])
        self.assertEqual(up.liquidity(bars + [[up.day_int(date(2026, 11, 30)), 50.0, 50.0, 10 ** 9]], TODAY), liq)
        self.assertIsNone(up.liquidity(bars, date(2026, 1, 1)))
        self.assertFalse(up.liquidity([[20260901 + i, 5.0, 5.0, 10_000] for i in range(59)] + [[20261101, 5.0, 5.0, 10 ** 9]], TODAY)["dv_ok"])

class TerminalReasonTests(unittest.TestCase):
    LAST = date(2026, 6, 1)
    def _tr(self, rows, *, last=LAST, sic=None, desc=False):
        r = {"form": [x[0] for x in rows], "filingDate": [x[1] for x in rows], "items": ["" if desc or len(x) < 3 else x[2] for x in rows]}
        if desc: r["primaryDocDescription"] = [x[2] if len(x) > 2 else "" for x in rows]
        return up.terminal_reason(r, last, TODAY, sic)
    def test_terminal_reasons_delisting_and_fpi_spac(self):
        cases = (
            ([("DEFM14A", "2026-03-01"), ("25-NSE", "2026-06-05")], "MERGER"), ([("SC 14D9", "2026-04-01"), ("15-12B", "2026-06-10")], "MERGER"),
            ([("8-K", "2026-05-01", "1.03"), ("25-NSE", "2026-06-05")], "BANKRUPTCY"), ([("25-NSE", "2026-06-05")], "DELISTED"),
            ([("15-12G", "2026-06-20")], "DEREGISTERED"), ([("15-15D", "2026-06-20"), ("25", "2026-06-02")], "DELISTED"),
            ([("10-K", "2026-03-01"), ("8-K", "2026-04-01", "5.02")], "NO_TERMINAL_FORM"), ([("25-NSE", "2024-01-01")], "NO_TERMINAL_FORM"),
            ([("DEFM14A", "2024-01-01"), ("25", "2026-06-05")], "DELISTED"), ([], "NO_TERMINAL_FORM"),
            ([("S-4", "2026-01-10"), ("8-K", "2026-02-01", "2.01,9.01"), ("25-NSE", "2026-06-01")], "DELISTED"),
            ([("DEFM14A", "2026-06-20"), ("25-NSE", "2026-06-01")], "DELISTED"), ([("DEFM14C", "2026-02-01"), ("25-NSE", "2026-06-01")], "MERGER"),
            ([("SC TO-T", "2026-05-01"), ("25", "2026-06-01")], "MERGER"),
        )
        for rows, exp in cases: self.assertEqual(self._tr(rows), exp, rows)
        self.assertEqual(set(up.TERMINAL_TREATMENT), {"MERGER", "BANKRUPTCY", "DELISTED", "DEREGISTERED", "SPAC_SHELL"})
        self.assertEqual([up.TERMINAL_TREATMENT[k] for k in ("DELISTED", "DEREGISTERED", "SPAC_SHELL")], ["MINUS_100", "EXCLUDED_PRIMARY", "EXCLUDED_PRIMARY"])
        self.assertEqual(up.TERMINAL_TREATMENT[self._tr([("S-4", "2026-01-10"), ("8-K", "2026-02-01", "2.01"), ("25-NSE", "2026-06-01")])], "MINUS_100")
        spac = {"form": ["15-12B"], "filingDate": ["2026-06-01"], "items": [""]}
        self.assertEqual((up.terminal_reason(spac, None, TODAY), up.terminal_reason(spac, None, TODAY, "6770"), up.TERMINAL_TREATMENT["SPAC_SHELL"]), ("DELISTED", "SPAC_SHELL", "EXCLUDED_PRIMARY"))
        deal = ("6-K", "2026-01-10", "Scheme of arrangement implementation deed")
        for rows, exp in (([deal, ("25-NSE", "2026-05-01"), ("15F-12B", "2026-05-12")], "MERGER"), ([deal, ("15F-15D", "2026-05-12")], "MERGER"), ([("SC TO-T", "2026-03-01"), ("15F-12G", "2026-05-12")], "MERGER"), ([("6-K", "2026-01-10", "Quarterly results"), ("25-NSE", "2026-05-01"), ("15F-12B", "2026-05-12")], "DELISTED"), ([("15F-12B", "2026-05-12")], "DELISTED"), ([("6-K", "2024-01-10", "Merger agreement signed"), ("25-NSE", "2026-05-01")], "DELISTED"), ([("15-12G", "2026-05-12")], "DEREGISTERED")):
            self.assertEqual(self._tr(rows, last=date(2026, 4, 30), sic="2834", desc=True), exp, rows)
        self.assertEqual(up.delisting_day({"form": ["10-K", "25-NSE", "15-12G", "25", "15F-12B"], "filingDate": ["2026-02-01", "2025-03-01", "2025-05-01", "2025-04-01", "2025-06-01"]}), "2025-06-01")
        self.assertIsNone(up.delisting_day({"form": ["15-12G", "15-15D", "10-K"], "filingDate": ["2025-05-01", "2025-05-02", "2025-05-03"]}))
        self.assertIsNone(up.delisting_day({}))
        for rows, exp in (([("8-K", "2024-02-01", "2.01"), ("8-K", "2026-05-01", "1.03"), ("25-NSE", "2026-06-05")], "BANKRUPTCY"), ([("8-K", "2024-02-01", "2.01,9.01"), ("25-NSE", "2026-06-05")], "DELISTED"), ([("8-K", "2026-05-01", "1.03"), ("25-NSE", "2026-06-05")], "BANKRUPTCY"), ([("8-K", "2026-03-01", "8.01"), ("25-NSE", "2026-06-05")], "SPAC_SHELL")):
            self.assertEqual(self._tr(rows, sic="6770"), exp, rows)

class RefreshTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.bars_dir, self.sleeps, self.urls = Path(self.tmp.name) / "bars", [], []
    def run_refresh(self, ticker, state, body=None, error=None):
        def fetch(url):
            self.urls.append(url)
            if error: raise error
            return body, "application/json"
        return up.refresh(ticker, state, self.bars_dir, fetch, up.t05.RateLimiter(0.6, sleep_fn=self.sleeps.append), TODAY, self.sleeps.append)
    def period(self, url, key): return datetime.fromtimestamp(int(parse_qs(urlparse(url).query)[key][0]), timezone.utc).date()
    def test_incremental_fetch_404_and_transient_retry(self):
        first = self.run_refresh("ZZZ", None, chart([(date(2026, 11, 25), 10.0, 70_000), (date(2026, 11, 27), 11.0, 80_000)]))
        self.assertEqual((self.period(self.urls[0], "period1"), first["s"], first["n"], first["last"], first["px"], first["u"]), (date(2023, 11, 28), "OK", 2, "2026-11-27", 11.0, "2026-11-28"))
        again = self.run_refresh("ZZZ", first, chart([(date(2026, 11, 27), 11.5, 90_000), (date(2026, 11, 30), 12.0, 1)]))
        bars = up.load_bars(self.bars_dir, "ZZZ")
        self.assertEqual((self.period(self.urls[1], "period1"), [b[0] for b in bars], bars[1][1], again["n"]), (date(2026, 11, 20), [20261125, 20261127, 20261130], 11.5, 3))
        gone = self.run_refresh("GONE", None, error=urllib.error.HTTPError("u", 404, "nf", {}, None))
        ok = self.run_refresh("ZZZ2", None, chart([(date(2026, 11, 25), 10.0, 70_000)]))
        down = self.run_refresh("ZZZ2", ok, error=urllib.error.URLError("down"))
        fresh = self.run_refresh("NEW", None, error=TimeoutError())
        self.assertEqual(((gone["s"], gone["f"]), (down["s"], down["f"], down["n"], down["u"]), (fresh["s"], fresh["f"], "u" in fresh)),
                         (("NO_YAHOO_DATA", up.MAX_FAILURES), ("OK", 1, 1, ok["u"]), ("FETCH_FAILED", 1, False)))
        with self.assertRaises(ValueError): up.bars_file(self.bars_dir, "../x")

class SettleTests(unittest.TestCase):
    def s(self, last="2026-11-27", first="2023-12-01", px=10.0, dv=2e6, n=60, u="2026-11-28", **extra):
        return {"s": "OK", "last": last, "first": first, "px": px, "dv60": dv, "n60": n, "u": u, **extra}
    def test_settle_buckets_live_backtest_and_terminal_lookups(self):
        members = [{"cik": 1, "filer": "DOMESTIC", "lines": ["GOOG", "GOOGL"]}, {"cik": 2, "filer": "DOMESTIC", "lines": ["PENNY"]}, {"cik": 3, "filer": "DOMESTIC", "lines": ["THIN"]},
                   {"cik": 4, "filer": "FPI", "lines": ["NEWCO"]}, {"cik": 5, "filer": "DOMESTIC", "lines": ["MRGD"]}, {"cik": 6, "filer": "DOMESTIC", "lines": ["FAIL"]},
                   {"cik": 7, "filer": "DOMESTIC", "lines": ["TODO"]}, {"cik": 8, "filer": "DOMESTIC", "lines": ["WAIT"]}, {"cik": 9, "filer": "DOMESTIC", "lines": ["NOFORM"]}]
        names = {"GOOG": self.s(dv=5e6), "GOOGL": self.s(dv=9e6), "PENNY": self.s(px=0.5), "THIN": self.s(dv=4e5), "NEWCO": self.s(first="2026-03-01", dv=3e5 * 4),
                 "MRGD": self.s(last="2026-06-01", term="MERGER"), "FAIL": {"s": "NO_YAHOO_DATA", "term": "BANKRUPTCY"}, "WAIT": {"s": "NO_YAHOO_DATA"}, "NOFORM": {"s": "NO_YAHOO_DATA", "term": "NO_TERMINAL_FORM"}}
        r = up.settle(members, names, TODAY)
        self.assertEqual((r["buckets"], r["duplicate_lines_dropped"], sum(r["buckets"].values()), [(e["cik"], e["ticker"]) for e in r["eligible_rows"]], r["tier_counts_price_ok"], r["history"], r["with_2y_or_reason_pct"], r["complete"]),
                         ({"ELIGIBLE": 2, "FLOOR_LIQUIDITY": 1, "FLOOR_PRICE": 1, "NO_TERMINAL_FORM": 1, "PENDING": 1, "TERMINAL_BANKRUPTCY": 1, "TERMINAL_MERGER": 1, "TERMINAL_PENDING": 1}, 1, 9, [(1, "GOOGL"), (4, "NEWCO")], {"0.3M": 3, "0.5M": 2, "1M": 2}, {"HISTORY_2Y": 3, "RECENT_LISTING": 1, "TERMINAL_BANKRUPTCY": 1, "TERMINAL_MERGER": 1}, round(100 * 6 / 9, 2), False))
        self.assertTrue(up.is_live(self.s(last="2026-11-20", u="2026-11-28"))); self.assertFalse(up.is_live(self.s(last="2026-11-10", u="2026-11-28"))); self.assertFalse(up.is_live({"s": "NO_YAHOO_DATA"}))
        bt = lambda t: {"cik": hash(t) % 997, "filer": "DOMESTIC", "lines": [t], "bt": True}
        rb = up.settle([{"cik": 1, "filer": "DOMESTIC", "lines": ["LIVE"]}, bt("OLDA"), bt("OLDB"), bt("OLDC"), bt("OLDD"), bt("OLDE")],
                       {"LIVE": self.s(), "OLDA": self.s(last="2025-06-02", u="2026-11-28", term="MERGER"), "OLDB": {"s": "NO_YAHOO_DATA", "term": "DELISTED"}, "OLDC": self.s(), "OLDD": {"s": "FETCH_FAILED"}}, TODAY)
        self.assertEqual((rb["members"], [e["cik"] for e in rb["eligible_rows"]], rb["backtest_only"], rb["complete"]), (1, [1], {"members": 5, "outcome": {"PENDING": 2, "PRICED": 1, "PRICE_MISSING": 1, "REUSED_TICKER_REJECTED": 1}, "terminal": {"DELISTED": 1, "MERGER": 1, "PENDING": 3}}, False))
        self.assertEqual(up.settle([{"cik": 2, "filer": "DOMESTIC", "lines": ["FAIL"], "bt": True, "own": True}, {"cik": 3, "filer": "DOMESTIC", "lines": ["OLDX"], "bt": True}], {"FAIL": self.s(), "OLDX": self.s()}, TODAY)["backtest_only"]["outcome"], {"PRICED": 1, "REUSED_TICKER_REJECTED": 1})
        cur = {"cik": 1, "lines": ["A"]}
        for n_args, exp in (((cur, {"A": self.s()}, TODAY), False), ((cur, {"A": self.s(last="2026-06-01")}, TODAY), True), ((cur, {"A": self.s(last="2026-06-01", term="MERGER")}, TODAY), False),
                            ((cur, {"A": {"s": "NO_YAHOO_DATA", "term": "NO_TERMINAL_FORM", "tu": "2026-11-20"}}, TODAY), False), ((cur, {"A": {"s": "NO_YAHOO_DATA", "term": "NO_TERMINAL_FORM", "tu": "2026-10-01"}}, TODAY), True),
                            (({**cur, "bt": True}, {"A": self.s()}, TODAY), True), ((cur, {}, TODAY), False)):
            self.assertEqual(up.needs_terminal(*n_args), exp)
        own, live, old = {"cik": 2, "lines": ["FAIL"], "bt": True, "own": True}, {"0000000002": {"term": up.LIVE_OTC, "xd": "2026-03-02", "x301d": None, "x103d": None, "tu": "2025-01-01"}}, {"0000000002": {"term": "DELISTED", "tu": "2026-11-20"}}
        for args, exp in (((own, {}, TODAY), False), ((own, {"FAIL": {"s": "FETCH_FAILED"}}, TODAY), False), ((own, {"FAIL": self.s()}, TODAY), True), ((own, {"FAIL": self.s()}, TODAY, live), False), ((own, {"FAIL": self.s(last="2026-06-01")}, TODAY, live), True), (({**own, "own": False}, {}, TODAY), True), ((own, {"FAIL": self.s(last="2026-06-01")}, TODAY, old), True), ((own, {"FAIL": self.s(last="2026-06-01")}, TODAY, {"0000000002": {**old["0000000002"], "xd": "2026-03-02"}}), True), ((own, {"FAIL": self.s(last="2026-06-01")}, TODAY, {"0000000002": {**old["0000000002"], "xd": "2026-03-02", "x301d": None, "x103d": None}}), False)):
            self.assertEqual(up.needs_terminal(*args), exp)
        self.assertEqual(up.settle([{"cik": 1, "filer": "DOMESTIC", "lines": ["OLD"]}], {"OLD": self.s(last="2026-10-01", px=0.1)}, TODAY)["buckets"], {"TERMINAL_PENDING": 1})

def facts_doc(cik, revenue, filed="2026-11-05"):
    ends = ["2024-12-31", "2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]
    rows = [{"start": (date.fromisoformat(e) - timedelta(days=89)).isoformat(), "end": e, "val": v, "form": "10-Q", "filed": filed if e == ends[-1] else (date.fromisoformat(e) + timedelta(days=35)).isoformat(), "fp": "Q"} for e, v in zip(ends, [100] * 4 + list(revenue))]
    return {"cik": cik, "facts": {"us-gaap": {"Revenues": {"units": {"USD": rows}}}}}

class PlanScanAndPruneTests(unittest.TestCase):
    def members(self, nc, nr): return [{"cik": i, "filer": "DOMESTIC", "lines": [f"T{i}"], **({"cand": True} if i < nc else {})} for i in range(nc + nr)]
    def test_plan_scan_pick_and_prune(self):
        m = self.members(1, 3); self.assertEqual(sorted(up.plan(m, {}, TODAY)), ["T0", "T1", "T2", "T3"])
        names = {t: {"u": "2026-11-27"} for t in ("T0", "T1", "T2", "T3")}; got = up.plan(m, names, TODAY)
        self.assertEqual((got[0], sorted(got), up.plan(m, {t: {"u": TODAY.isoformat()} for t in names}, TODAY)), ("T0", sorted(["T0", *[t for t in ("T1", "T2", "T3") if up.week_slot(t) == TODAY.weekday()]]), []))
        self.assertIn("T2", up.plan(m, {**names, "T2": {"u": "2026-11-19"}}, TODAY))
        slots = [up.week_slot(f"T{i}") for i in range(2100)]; self.assertTrue(all(250 <= slots.count(k) <= 350 for k in range(7)))
        cand, rest, m2, names2, counts = 100, 2000, self.members(100, 2000), {}, []
        for d in range(30):
            day = TODAY + timedelta(days=d); due = up.plan(m2, names2, day); counts.append(len(due)); names2.update({t: {"u": day.isoformat()} for t in due})
        self.assertEqual((counts[0], sum(counts[8:15])), (cand + rest, 7 * cand + rest)); self.assertLessEqual(max(counts[1:]), cand + 1.2 * rest / 7); self.assertGreater(min(counts[8:]), cand)
        with tempfile.TemporaryDirectory() as tmp:
            d_ciks, store = Path(tmp) / "ciks", Path(tmp) / "sec_pit"; d_ciks.mkdir()
            for c, rev in ((1, [110, 120, 150, 400]), (2, [90, 90, 90, 90]), (3, [100, 100, 100, 100])): (d_ciks / f"CIK{c:010d}.json").write_text(json.dumps(facts_doc(c, rev)), encoding="utf-8")
            ticks = iter(range(0, 1000, 10)); part = up.scan_cache(d_ciks, store, TODAY, max_seconds=15.0, clock_fn=lambda: float(next(ticks)))
            done = up.scan_cache(d_ciks, store, TODAY, max_seconds=None)
            self.assertEqual(((part["scanned"], part["remaining"], part["complete"]), (done["scanned"], done["remaining"], done["complete"]), up.scan_cache(d_ciks, store, TODAY, max_seconds=None)["scanned"]), ((1, 2, False), (2, 0, True), 0))
            one = done["scan"]["0000000001"]; self.assertEqual((one["r"]["R01_REV_GROWTH_20"], one["r"]["R02_REV_ACCEL_10PP"], len(one["i"]) > 0, done["scan"]["0000000002"]["r"]["R01_REV_GROWTH_20"]), ("PASS", "PASS", True, "FAIL"))
            (d_ciks / "CIK0000000002.json").unlink(); self.assertIn("0000000002", up.scan_cache(d_ciks, store, TODAY, max_seconds=None)["scan"])
            (d_ciks / "CIK0000000004.json").write_text(json.dumps({"cik": 4, "facts": {}}), encoding="utf-8"); self.assertEqual(up.scan_cache(d_ciks, store, TODAY, max_seconds=None)["scan"]["0000000004"]["i"], [])
            bd = Path(tmp) / "bars"; bd.mkdir()
            for nm, age in (("KEEP", 90), ("OLD", 40), ("RECENT", 10)):
                f = bd / f"{nm}.json"; f.write_text("[]", encoding="utf-8"); os.utime(f, (NOW.timestamp() - age * 86400, NOW.timestamp() - age * 86400))
            self.assertEqual((up.prune_bars(bd, {"KEEP"}, NOW.timestamp()), sorted(p.stem for p in bd.glob("*.json")), up.prune_bars(bd / "nowhere", set(), NOW.timestamp())), (["OLD"], ["KEEP", "RECENT"], []))
        r = lambda r1, r2="UNKNOWN", r4="UNKNOWN", c=0.0: {"r": {"R01_REV_GROWTH_20": r1, "R02_REV_ACCEL_10PP": r2, "R04_RPO_GROWTH_20": r4}, "c": c}
        scan = {f"{c:010d}": e for c, e in {1: r("FAIL"), 2: r("PASS", c=5.0), 3: r("PASS", "PASS", c=1.0), 4: r("PASS", "FAIL"), 5: r("UNKNOWN"), 6: r("FAIL", "PASS", "PASS"), 7: r("PASS", "PASS", "PASS", 9.0), 8: r("PASS"), 9: r("PASS", "PASS")}.items()}
        scan["0000000050"] = r("PASS", "PASS", "PASS", 99.0); mems = [{"cik": c, "filer": "DOMESTIC", "lines": [f"T{c}"]} for c in range(1, 10)] + [{"cik": 50, "filer": "DOMESTIC", "lines": ["OLD"], "bt": True}]
        chosen, counts_p = up.pick_candidates(mems, scan, cohort_ciks=[1, 50], top_ciks=[6, 99], cap=1000)
        capped, cc = up.pick_candidates(mems, scan, cohort_ciks=[1, 50], top_ciks=[6, 99], cap=3)
        self.assertEqual((chosen, counts_p, (capped, cc["dropped_by_cap"])), ([1, 6, 7, 3, 9, 2, 8], {"cohort": 1, "top200": 1, "kept_rules": 5, "cap": 1000, "dropped_by_cap": 0}, ([1, 6, 7], 4)))
        self.assertNotIn(5, chosen); self.assertNotIn(4, chosen)

if __name__ == "__main__": unittest.main()
