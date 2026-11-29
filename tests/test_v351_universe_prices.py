"""v3.5.1-r U2/U3/U4: PIT universe price+volume backfill (parse, floors, terminal reasons, resume, rate, collector job). Fixture fetch only, no network."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
import urllib.error
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import universe_prices as up  # noqa: E402

NOW = datetime(2026, 11, 28, 12, 0, 0, tzinfo=timezone.utc)   # outside every slot window
TODAY = NOW.date()


def ts(day: date) -> int:
    return int(datetime(day.year, day.month, day.day, 14, 30, tzinfo=timezone.utc).timestamp())


def chart(rows):
    """Yahoo v8 chart JSON for [(date, close, volume)] (adjclose = 0.9 * close)."""
    return json.dumps({"chart": {"result": [{"meta": {}, "timestamp": [ts(d) for d, _, _ in rows], "indicators": {
        "quote": [{"close": [c for _, c, _ in rows], "volume": [v for _, _, v in rows]}],
        "adjclose": [{"adjclose": [None if c is None else c * 0.9 for _, c, _ in rows]}]}}], "error": None}}).encode()


def weekdays(start: date, end: date):
    d = start
    while d <= end:
        if d.weekday() < 5:
            yield d
        d += timedelta(days=1)


class ParseAndFloorTests(unittest.TestCase):
    def test_parse_bars_keeps_volume_and_drops_bad_bars(self):
        rows = [(date(2026, 11, 2), 10.0, 1000), (date(2026, 11, 3), None, 5), (date(2026, 11, 4), 12.5, None), (date(2026, 11, 5), -1.0, 9)]
        bars = up.parse_bars(chart(rows))
        self.assertEqual(bars, [[20261102, 10.0, 9.0, 1000], [20261104, 12.5, 11.25, 0]])
        with self.assertRaises(ValueError):
            up.parse_bars(b'{"chart":{"result":null}}')

    def test_floors_are_point_in_time_and_tiered(self):
        days = list(weekdays(date(2026, 8, 1), date(2026, 11, 27)))
        bars = [[up.day_int(d), 5.0, 5.0, 100_000] for d in days]                  # 500,000 USD a day: exactly on the floor
        liq = up.liquidity(bars, TODAY)
        self.assertTrue(liq["price_ok"] and liq["dv_ok"] and liq["tiers"] == {"0.3M": True, "0.5M": True, "1M": False})
        self.assertFalse(up.liquidity([[b[0], 0.99, 0.99, 10 ** 9] for b in bars], TODAY)["price_ok"])      # under 1 USD
        self.assertFalse(up.liquidity([[b[0], 5.0, 5.0, 99_999] for b in bars], TODAY)["dv_ok"])           # 499,995 USD
        self.assertFalse(up.liquidity(bars[:19], TODAY)["dv_ok"])                                           # short history is no verdict
        spike = bars + [[up.day_int(date(2026, 11, 30)), 50.0, 50.0, 10 ** 9]]                              # a bar after the as-of date is never read
        self.assertEqual(up.liquidity(spike, TODAY), liq)
        self.assertIsNone(up.liquidity(bars, date(2026, 1, 1)))

    def test_median_not_mean_so_one_huge_day_does_not_pass_the_floor(self):
        bars = [[20260901 + i, 5.0, 5.0, 10_000] for i in range(59)] + [[20261101, 5.0, 5.0, 10 ** 9]]
        self.assertFalse(up.liquidity(bars, TODAY)["dv_ok"])


class TerminalReasonTests(unittest.TestCase):
    LAST = date(2026, 6, 1)

    def reason(self, rows):
        recent = {"form": [r[0] for r in rows], "filingDate": [r[1] for r in rows], "items": [r[2] if len(r) > 2 else "" for r in rows]}
        return up.terminal_reason(recent, self.LAST, TODAY)

    def test_merger_needs_a_delisting_form_after_a_deal_filing(self):
        self.assertEqual(self.reason([("DEFM14A", "2026-03-01"), ("25-NSE", "2026-06-05")]), "MERGER")
        self.assertEqual(self.reason([("SC 14D9", "2026-04-01"), ("15-12B", "2026-06-10")]), "MERGER")

    def test_failure_and_plain_delisting_are_not_a_merger(self):
        self.assertEqual(self.reason([("8-K", "2026-05-01", "1.03"), ("25-NSE", "2026-06-05")]), "BANKRUPTCY")
        self.assertEqual(self.reason([("25-NSE", "2026-06-05")]), "DELISTED")
        self.assertEqual(self.reason([("15-12G", "2026-06-20")]), "DEREGISTERED")                     # went dark: outcome unknown, not -100%
        self.assertEqual(self.reason([("15-15D", "2026-06-20"), ("25", "2026-06-02")]), "DELISTED")   # an exchange delisting form wins over the deregistration

    def test_events_outside_the_window_and_unrelated_filings_do_not_count(self):
        self.assertEqual(self.reason([("10-K", "2026-03-01"), ("8-K", "2026-04-01", "5.02")]), "NO_TERMINAL_FORM")
        self.assertEqual(self.reason([("25-NSE", "2024-01-01")]), "NO_TERMINAL_FORM")             # two years before the last bar
        self.assertEqual(self.reason([("DEFM14A", "2024-01-01"), ("25", "2026-06-05")]), "DELISTED")   # the deal is older than a year
        self.assertEqual(self.reason([]), "NO_TERMINAL_FORM")
        self.assertEqual(set(up.TERMINAL_TREATMENT), {"MERGER", "BANKRUPTCY", "DELISTED", "DEREGISTERED", "SPAC_SHELL"})
        self.assertEqual([up.TERMINAL_TREATMENT[k] for k in ("DELISTED", "DEREGISTERED", "SPAC_SHELL")], ["MINUS_100", "EXCLUDED_PRIMARY", "EXCLUDED_PRIMARY"])

    def test_only_target_side_evidence_makes_a_merger_an_acquirer_that_failed_is_a_failure(self):
        # the probe of review R23: an acquirer files an S-4 and an 8-K item 2.01 for its own deal, then is delisted for failing
        self.assertEqual(self.reason([("S-4", "2026-01-10"), ("8-K", "2026-02-01", "2.01,9.01"), ("25-NSE", "2026-06-01")]), "DELISTED")
        self.assertEqual(up.TERMINAL_TREATMENT[self.reason([("S-4", "2026-01-10"), ("8-K", "2026-02-01", "2.01"), ("25-NSE", "2026-06-01")])], "MINUS_100")
        self.assertEqual(self.reason([("DEFM14A", "2026-06-20"), ("25-NSE", "2026-06-01")]), "DELISTED")       # a proxy AFTER the delisting is not its cause
        self.assertEqual(self.reason([("DEFM14C", "2026-02-01"), ("25-NSE", "2026-06-01")]), "MERGER")
        self.assertEqual(self.reason([("SC TO-T", "2026-05-01"), ("25", "2026-06-01")]), "MERGER")

    def test_a_liquidated_spac_is_excluded_by_its_sic_never_minus_100(self):
        recent = {"form": ["15-12B"], "filingDate": ["2026-06-01"], "items": [""]}
        self.assertEqual(up.terminal_reason(recent, None, TODAY), "DELISTED")                         # without the SIC it reads as a delisting ...
        self.assertEqual(up.terminal_reason(recent, None, TODAY, "6770"), "SPAC_SHELL")               # ... with it, an excluded SPAC
        self.assertEqual(up.TERMINAL_TREATMENT["SPAC_SHELL"], "EXCLUDED_PRIMARY")

    def test_r24_03_a_foreign_private_issuer_takeover_is_a_merger_with_a_deal_6k_or_tender_form_and_a_plain_15f_is_a_delisting(self):
        def fpi(rows):
            recent = {"form": [r[0] for r in rows], "filingDate": [r[1] for r in rows], "items": [""] * len(rows), "primaryDocDescription": [r[2] if len(r) > 2 else "" for r in rows]}
            return up.terminal_reason(recent, date(2026, 4, 30), TODAY, "2834")
        deal = ("6-K", "2026-01-10", "Scheme of arrangement implementation deed")
        self.assertEqual(fpi([deal, ("25-NSE", "2026-05-01"), ("15F-12B", "2026-05-12")]), "MERGER")
        self.assertEqual(fpi([deal, ("15F-15D", "2026-05-12")]), "MERGER")                                    # a 15F alone is the delisting form of an FPI
        self.assertEqual(fpi([("SC TO-T", "2026-03-01"), ("15F-12G", "2026-05-12")]), "MERGER")
        self.assertEqual(fpi([("6-K", "2026-01-10", "Quarterly results"), ("25-NSE", "2026-05-01"), ("15F-12B", "2026-05-12")]), "DELISTED")   # no deal: -100%, documented
        self.assertEqual(fpi([("15F-12B", "2026-05-12")]), "DELISTED")
        self.assertEqual(fpi([("6-K", "2024-01-10", "Merger agreement signed"), ("25-NSE", "2026-05-01")]), "DELISTED")   # deal older than a year before the delisting
        self.assertEqual(fpi([("15-12G", "2026-05-12")]), "DEREGISTERED")                                     # the domestic form is unchanged

    def test_r24_02_the_exchange_delisting_day_is_the_last_form_25_or_15_12b_not_a_deregistration(self):
        recent = {"form": ["10-K", "25-NSE", "15-12G", "25", "15F-12B"], "filingDate": ["2026-02-01", "2025-03-01", "2025-05-01", "2025-04-01", "2025-06-01"]}
        self.assertEqual(up.delisting_day(recent), "2025-06-01")
        self.assertIsNone(up.delisting_day({"form": ["15-12G", "15-15D", "10-K"], "filingDate": ["2025-05-01", "2025-05-02", "2025-05-03"]}))
        self.assertIsNone(up.delisting_day({}))

    def test_r24_01_a_de_spac_that_kept_sic_6770_and_failed_is_a_bankruptcy_or_delisting_not_a_spac_shell(self):
        def term(rows):
            recent = {"form": [r[0] for r in rows], "filingDate": [r[1] for r in rows], "items": [r[2] if len(r) > 2 else "" for r in rows]}
            return up.terminal_reason(recent, date(2026, 6, 1), TODAY, "6770")
        self.assertEqual(term([("8-K", "2024-02-01", "2.01"), ("8-K", "2026-05-01", "1.03"), ("25-NSE", "2026-06-05")]), "BANKRUPTCY")
        self.assertEqual(term([("8-K", "2024-02-01", "2.01,9.01"), ("25-NSE", "2026-06-05")]), "DELISTED")        # business combination done: the code is stale
        self.assertEqual(term([("8-K", "2026-05-01", "1.03"), ("25-NSE", "2026-06-05")]), "BANKRUPTCY")           # failure evidence wins even without a 2.01
        self.assertEqual(term([("8-K", "2026-03-01", "8.01"), ("25-NSE", "2026-06-05")]), "SPAC_SHELL")          # a liquidated shell stays excluded


class RefreshTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.bars_dir = Path(self.tmp.name) / "bars"
        self.sleeps: list[float] = []
        self.urls: list[str] = []

    def run_refresh(self, ticker, state, body=None, error=None):
        def fetch(url):
            self.urls.append(url)
            if error:
                raise error
            return body, "application/json"
        return up.refresh(ticker, state, self.bars_dir, fetch, up.t05.RateLimiter(0.6, sleep_fn=self.sleeps.append), TODAY, self.sleeps.append)

    def period(self, url, key):
        return datetime.fromtimestamp(int(parse_qs(urlparse(url).query)[key][0]), timezone.utc).date()

    def test_first_fetch_is_three_years_then_only_the_days_since_the_last_bar(self):
        first = self.run_refresh("ZZZ", None, chart([(date(2026, 11, 25), 10.0, 70_000), (date(2026, 11, 27), 11.0, 80_000)]))
        self.assertEqual(self.period(self.urls[0], "period1"), date(2023, 11, 28))
        self.assertEqual((first["s"], first["n"], first["last"], first["px"], first["u"]), ("OK", 2, "2026-11-27", 11.0, "2026-11-28"))
        again = self.run_refresh("ZZZ", first, chart([(date(2026, 11, 27), 11.5, 90_000), (date(2026, 11, 30), 12.0, 1)]))
        self.assertEqual(self.period(self.urls[1], "period1"), date(2026, 11, 20))                   # last bar minus 7 days
        bars = up.load_bars(self.bars_dir, "ZZZ")
        self.assertEqual([b[0] for b in bars], [20261125, 20261127, 20261130])
        self.assertEqual(bars[1][1], 11.5)                                                           # the correction replaced the old bar
        self.assertEqual(again["n"], 3)

    def test_not_found_is_final_and_a_transient_error_keeps_the_bars_and_retries(self):
        gone = self.run_refresh("GONE", None, error=urllib.error.HTTPError("u", 404, "nf", {}, None))
        self.assertEqual((gone["s"], gone["f"]), ("NO_YAHOO_DATA", up.MAX_FAILURES))
        ok = self.run_refresh("ZZZ", None, chart([(date(2026, 11, 25), 10.0, 70_000)]))
        down = self.run_refresh("ZZZ", ok, error=urllib.error.URLError("down"))
        self.assertEqual((down["s"], down["f"], down["n"], down["u"]), ("OK", 1, 1, ok["u"]))        # bars kept
        fresh = self.run_refresh("NEW", None, error=TimeoutError())
        self.assertEqual((fresh["s"], fresh["f"], "u" in fresh), ("FETCH_FAILED", 1, False))         # no u: tried again next run
        with self.assertRaises(ValueError):
            up.bars_file(self.bars_dir, "../x")


class SettleTests(unittest.TestCase):
    def s(self, last="2026-11-27", first="2023-12-01", px=10.0, dv=2e6, n=60, u="2026-11-28", **extra):
        return {"s": "OK", "last": last, "first": first, "px": px, "dv60": dv, "n60": n, "u": u, **extra}

    def test_dedupe_keeps_the_most_liquid_line_and_every_member_gets_one_bucket(self):
        members = [{"cik": 1, "filer": "DOMESTIC", "lines": ["GOOG", "GOOGL"]}, {"cik": 2, "filer": "DOMESTIC", "lines": ["PENNY"]}, {"cik": 3, "filer": "DOMESTIC", "lines": ["THIN"]},
                   {"cik": 4, "filer": "FPI", "lines": ["NEWCO"]}, {"cik": 5, "filer": "DOMESTIC", "lines": ["MRGD"]}, {"cik": 6, "filer": "DOMESTIC", "lines": ["FAIL"]},
                   {"cik": 7, "filer": "DOMESTIC", "lines": ["TODO"]}, {"cik": 8, "filer": "DOMESTIC", "lines": ["WAIT"]}, {"cik": 9, "filer": "DOMESTIC", "lines": ["NOFORM"]}]
        names = {"GOOG": self.s(dv=5e6), "GOOGL": self.s(dv=9e6), "PENNY": self.s(px=0.5), "THIN": self.s(dv=4e5),
                 "NEWCO": self.s(first="2026-03-01", dv=3e5 * 4),
                 "MRGD": self.s(last="2026-06-01", term="MERGER"), "FAIL": {"s": "NO_YAHOO_DATA", "term": "BANKRUPTCY"},
                 "WAIT": {"s": "NO_YAHOO_DATA"}, "NOFORM": {"s": "NO_YAHOO_DATA", "term": "NO_TERMINAL_FORM"}}
        r = up.settle(members, names, TODAY)
        self.assertEqual(r["buckets"], {"ELIGIBLE": 2, "FLOOR_LIQUIDITY": 1, "FLOOR_PRICE": 1, "NO_TERMINAL_FORM": 1, "PENDING": 1,
                                         "TERMINAL_BANKRUPTCY": 1, "TERMINAL_MERGER": 1, "TERMINAL_PENDING": 1})
        self.assertEqual((r["duplicate_lines_dropped"], sum(r["buckets"].values())), (1, 9))
        self.assertEqual([(e["cik"], e["ticker"]) for e in r["eligible_rows"]], [(1, "GOOGL"), (4, "NEWCO")])
        self.assertEqual(r["tier_counts_price_ok"], {"0.3M": 3, "0.5M": 2, "1M": 2})
        self.assertEqual(r["history"], {"HISTORY_2Y": 3, "RECENT_LISTING": 1, "TERMINAL_BANKRUPTCY": 1, "TERMINAL_MERGER": 1})
        self.assertEqual(r["with_2y_or_reason_pct"], round(100 * 6 / 9, 2))
        self.assertFalse(r["complete"])

    def test_a_weekly_refresh_is_not_read_as_an_ended_series_but_a_gap_at_fetch_time_is(self):
        weekly = self.s(last="2026-11-20", u="2026-11-28")    # last bar 8 days before the fetch day: a long weekend plus a holiday, still trading
        self.assertTrue(up.is_live(weekly))
        self.assertFalse(up.is_live(self.s(last="2026-11-10", u="2026-11-28")))   # no bar for 18 days when it was fetched: ended
        self.assertFalse(up.is_live({"s": "NO_YAHOO_DATA"}))

    def test_backtest_only_members_are_settled_apart_and_never_eligible(self):
        bt = lambda t: {"cik": hash(t) % 997, "filer": "DOMESTIC", "lines": [t], "bt": True}  # noqa: E731
        members = [{"cik": 1, "filer": "DOMESTIC", "lines": ["LIVE"]}, bt("OLDA"), bt("OLDB"), bt("OLDC"), bt("OLDD"), bt("OLDE")]
        names = {"LIVE": self.s(),
                 "OLDA": self.s(last="2025-06-02", u="2026-11-28", term="MERGER"),      # the provider still has the history of the ended name
                 "OLDB": {"s": "NO_YAHOO_DATA", "term": "DELISTED"},                    # nothing left: PRICE_MISSING with its SEC reason
                 "OLDC": self.s(),                                                      # still trading under that ticker: someone else's, rejected
                 "OLDD": {"s": "FETCH_FAILED"}}
        r = up.settle(members, names, TODAY)
        self.assertEqual(r["members"], 1)
        self.assertEqual([e["cik"] for e in r["eligible_rows"]], [1])
        self.assertEqual(r["backtest_only"], {"members": 5, "outcome": {"PENDING": 2, "PRICED": 1, "PRICE_MISSING": 1, "REUSED_TICKER_REJECTED": 1},
                                              "terminal": {"DELISTED": 1, "MERGER": 1, "PENDING": 3}})
        self.assertFalse(r["complete"])

    def test_a_delisted_to_otc_member_still_trading_under_its_own_ticker_is_priced_not_rejected(self):
        own = {"cik": 2, "filer": "DOMESTIC", "lines": ["FAIL"], "bt": True, "own": True}
        reused = {"cik": 3, "filer": "DOMESTIC", "lines": ["OLDX"], "bt": True}
        r = up.settle([own, reused], {"FAIL": self.s(), "OLDX": self.s()}, TODAY)
        self.assertEqual(r["backtest_only"]["outcome"], {"PRICED": 1, "REUSED_TICKER_REJECTED": 1})

    def test_terminal_lookup_rules_for_current_and_backtest_only_members(self):
        cur = {"cik": 1, "lines": ["A"]}
        self.assertFalse(up.needs_terminal(cur, {"A": self.s()}, TODAY))                          # live: nothing to explain
        self.assertTrue(up.needs_terminal(cur, {"A": self.s(last="2026-06-01")}, TODAY))          # ended, no reason yet
        self.assertFalse(up.needs_terminal(cur, {"A": self.s(last="2026-06-01", term="MERGER")}, TODAY))
        self.assertFalse(up.needs_terminal(cur, {"A": {"s": "NO_YAHOO_DATA", "term": "NO_TERMINAL_FORM", "tu": "2026-11-20"}}, TODAY))
        self.assertTrue(up.needs_terminal(cur, {"A": {"s": "NO_YAHOO_DATA", "term": "NO_TERMINAL_FORM", "tu": "2026-10-01"}}, TODAY))   # asked again after 30 days
        self.assertTrue(up.needs_terminal({**cur, "bt": True}, {"A": self.s()}, TODAY))           # a backtest-only member always gets its reason
        self.assertFalse(up.needs_terminal(cur, {}, TODAY))

    def test_r24_04_an_own_member_waits_for_its_price_and_is_asked_again_only_when_a_live_series_ends(self):
        own = {"cik": 2, "lines": ["FAIL"], "bt": True, "own": True}
        self.assertFalse(up.needs_terminal(own, {}, TODAY))                                          # no price state yet
        self.assertFalse(up.needs_terminal(own, {"FAIL": {"s": "FETCH_FAILED"}}, TODAY))
        self.assertTrue(up.needs_terminal(own, {"FAIL": self.s()}, TODAY))                           # priced: the lookup (it also dates the listing)
        live = {"0000000002": {"term": up.LIVE_OTC, "xd": "2026-03-02", "x301d": None, "x103d": None, "tu": "2025-01-01"}}
        self.assertFalse(up.needs_terminal(own, {"FAIL": self.s()}, TODAY, live))                    # live: never re-asked, however old the answer
        self.assertTrue(up.needs_terminal(own, {"FAIL": self.s(last="2026-06-01")}, TODAY, live))    # the series ended since
        self.assertTrue(up.needs_terminal({**own, "own": False}, {}, TODAY))                         # a reused-ticker member (not own) is still always asked
        old = {"0000000002": {"term": "DELISTED", "tu": "2026-11-20"}}                                 # stored before the listing evidence existed: asked once more
        self.assertTrue(up.needs_terminal(own, {"FAIL": self.s(last="2026-06-01")}, TODAY, old))
        self.assertTrue(up.needs_terminal(own, {"FAIL": self.s(last="2026-06-01")}, TODAY, {"0000000002": {**old["0000000002"], "xd": "2026-03-02"}}))      # xd alone (the R24 schema) has no 3.01 / 1.03 days: asked again (R29 P3-H)
        self.assertFalse(up.needs_terminal(own, {"FAIL": self.s(last="2026-06-01")}, TODAY, {"0000000002": {**old["0000000002"], "xd": "2026-03-02", "x301d": None, "x103d": None}}))

    def test_a_stale_series_is_ended_not_floored(self):
        members = [{"cik": 1, "filer": "DOMESTIC", "lines": ["OLD"]}]
        r = up.settle(members, {"OLD": self.s(last="2026-10-01", px=0.1)}, TODAY)
        self.assertEqual(r["buckets"], {"TERMINAL_PENDING": 1})


def facts_doc(cik, revenue, filed="2026-11-05"):
    """Eight quarters of revenue (the r4 screen needs five), the last filed on `filed`; `revenue` = the last four quarters, the four before are 100."""
    ends = ["2024-12-31", "2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]
    vals = [100] * 4 + list(revenue)
    rows = [{"start": (date.fromisoformat(e) - timedelta(days=89)).isoformat(), "end": e, "val": v, "form": "10-Q", "filed": filed if e == ends[-1] else (date.fromisoformat(e) + timedelta(days=35)).isoformat(), "fp": "Q"}
            for e, v in zip(ends, vals)]
    return {"cik": cik, "facts": {"us-gaap": {"Revenues": {"units": {"USD": rows}}}}}


class PlanTests(unittest.TestCase):
    def members(self, n_cand, n_rest):
        return [{"cik": i, "filer": "DOMESTIC", "lines": [f"T{i}"], **({"cand": True} if i < n_cand else {})} for i in range(n_cand + n_rest)]

    def test_never_fetched_lines_are_always_due_then_candidates_daily_and_the_rest_weekly(self):
        members = self.members(1, 3)
        self.assertEqual(sorted(up.plan(members, {}, TODAY)), ["T0", "T1", "T2", "T3"])                  # the 3y fill, candidate or not
        names = {t: {"u": "2026-11-27"} for t in ("T0", "T1", "T2", "T3")}
        got = up.plan(members, names, TODAY)
        self.assertEqual(got[0], "T0")                                                                    # candidate first
        self.assertEqual(sorted(got), sorted(["T0", *[t for t in ("T1", "T2", "T3") if up.week_slot(t) == TODAY.weekday()]]))
        self.assertEqual(up.plan(members, {t: {"u": TODAY.isoformat()} for t in names}, TODAY), [])       # done today
        old = {**names, "T2": {"u": "2026-11-19"}}
        self.assertIn("T2", up.plan(members, old, TODAY))                                                 # 9 days old: caught up whatever its weekday

    def test_the_rest_spreads_evenly_and_the_daily_request_count_is_bounded(self):
        slots = [up.week_slot(f"T{i}") for i in range(2100)]
        self.assertTrue(all(250 <= slots.count(k) <= 350 for k in range(7)))                              # 300 per weekday on average
        cand, rest = 100, 2000
        members = self.members(cand, rest)
        names: dict[str, dict] = {}
        counts = []
        for d in range(30):
            day = TODAY + timedelta(days=d)
            due = up.plan(members, names, day)
            counts.append(len(due))
            names.update({t: {"u": day.isoformat()} for t in due})                                        # every due line fetched the same day
        self.assertEqual(counts[0], cand + rest)                                                          # the 3y fill
        self.assertLessEqual(max(counts[1:]), cand + 1.2 * rest / 7)                                      # steady state: candidates + a seventh of the rest
        self.assertGreater(min(counts[8:]), cand)                                                         # and the rest does get refreshed
        week = counts[8:15]
        self.assertEqual(sum(week), 7 * cand + rest)                                                      # in any 7 days: every candidate 7 times, every other line once


class ScanAndCandidateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name) / "ciks"
        self.dir.mkdir()
        self.store = Path(self.tmp.name) / "sec_pit"

    def put(self, cik, doc):
        (self.dir / f"CIK{cik:010d}.json").write_text(json.dumps(doc), encoding="utf-8")

    def test_catch_up_writes_one_record_per_resident_file_once_resumes_under_the_cap_and_survives_eviction(self):
        for c, rev in ((1, [110, 120, 150, 400]), (2, [90, 90, 90, 90]), (3, [100, 100, 100, 100])):
            self.put(c, facts_doc(c, rev))
        ticks = iter(range(0, 1000, 10))
        part = up.scan_cache(self.dir, self.store, TODAY, max_seconds=15.0, clock_fn=lambda: float(next(ticks)))
        self.assertEqual((part["scanned"], part["remaining"], part["complete"]), (1, 2, False))        # the cap stopped it
        done = up.scan_cache(self.dir, self.store, TODAY, max_seconds=None)
        self.assertEqual((done["scanned"], done["remaining"], done["complete"]), (2, 0, True))         # resumed: only the two missing records
        self.assertEqual(up.scan_cache(self.dir, self.store, TODAY, max_seconds=None)["scanned"], 0)   # records newer than their file are not rebuilt
        one = done["scan"]["0000000001"]
        self.assertEqual((one["r"]["R01_REV_GROWTH_20"], one["r"]["R02_REV_ACCEL_10PP"], len(one["i"]) > 0), ("PASS", "PASS", True))
        self.assertEqual(done["scan"]["0000000002"]["r"]["R01_REV_GROWTH_20"], "FAIL")
        (self.dir / "CIK0000000002.json").unlink()                                                      # evicted from the companyfacts cache
        self.assertIn("0000000002", up.scan_cache(self.dir, self.store, TODAY, max_seconds=None)["scan"])   # the store keeps what it saw
        self.put(4, {"cik": 4, "facts": {}})
        self.assertEqual(up.scan_cache(self.dir, self.store, TODAY, max_seconds=None)["scan"]["0000000004"]["i"], [])   # no filings: counted as no companyfacts later

    def test_candidates_are_cohort_then_top200_then_kept_rule_passes_capped_and_never_backtest_only(self):
        r = lambda r1, r2="UNKNOWN", r4="UNKNOWN", c=0.0: {"r": {"R01_REV_GROWTH_20": r1, "R02_REV_ACCEL_10PP": r2, "R04_RPO_GROWTH_20": r4}, "c": c}  # noqa: E731
        scan = {f"{c:010d}": e for c, e in {1: r("FAIL"), 2: r("PASS", c=5.0), 3: r("PASS", "PASS", c=1.0), 4: r("PASS", "FAIL"), 5: r("UNKNOWN"), 6: r("FAIL", "PASS", "PASS"),
                                            7: r("PASS", "PASS", "PASS", 9.0), 8: r("PASS"), 9: r("PASS", "PASS")}.items()}
        members = [{"cik": c, "filer": "DOMESTIC", "lines": [f"T{c}"]} for c in range(1, 10)] + [{"cik": 50, "filer": "DOMESTIC", "lines": ["OLD"], "bt": True}]
        scan["0000000050"] = r("PASS", "PASS", "PASS", 99.0)
        chosen, counts = up.pick_candidates(members, scan, cohort_ciks=[1, 50], top_ciks=[6, 99], cap=1000)
        self.assertEqual(chosen, [1, 6, 7, 3, 9, 2, 8])       # cohort 1, top200 6, then by passes (3, 2, 2, 1, 1) and capture score
        self.assertEqual(counts, {"cohort": 1, "top200": 1, "kept_rules": 5, "cap": 1000, "dropped_by_cap": 0})
        capped, capped_counts = up.pick_candidates(members, scan, cohort_ciks=[1, 50], top_ciks=[6, 99], cap=3)
        self.assertEqual((capped, capped_counts["dropped_by_cap"]), ([1, 6, 7], 4))                     # the cohort and the top 200 come first
        self.assertNotIn(5, chosen)                                                                     # UNKNOWN only is not a pass
        self.assertNotIn(4, chosen)                                                                     # a FAIL is out


class PruneBarsTests(unittest.TestCase):
    def test_bars_of_tickers_that_left_the_universe_are_pruned_after_thirty_days(self):
        import os
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            for name, age in (("KEEP", 90), ("OLD", 40), ("RECENT", 10)):
                f = d / f"{name}.json"
                f.write_text("[]", encoding="utf-8")
                os.utime(f, (NOW.timestamp() - age * 86400, NOW.timestamp() - age * 86400))
            self.assertEqual(up.prune_bars(d, {"KEEP"}, NOW.timestamp()), ["OLD"])                  # in the universe: kept whatever its age; out for under 30 days: kept
            self.assertEqual(sorted(p.stem for p in d.glob("*.json")), ["KEEP", "RECENT"])
            self.assertEqual(up.prune_bars(d / "nowhere", set(), NOW.timestamp()), [])


if __name__ == "__main__":
    unittest.main()
