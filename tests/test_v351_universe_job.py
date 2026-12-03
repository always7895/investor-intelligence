"""v3.5.1-r U4: the universe_prices collector job (resume, rate limit, daily increment, deadline, rights gate, registration). Fixture fetch only, no network."""
from __future__ import annotations

import gzip
import json
import os
import shutil
import sys
import tempfile
import unittest
import urllib.error
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import universe_prices as up  # noqa: E402
import v345_collect as offslot  # noqa: E402
from test_v351_universe_prices import NOW, TODAY, chart, weekdays  # noqa: E402


class CollectorJobTests(unittest.TestCase):
    EXCHANGE = json.dumps({"fields": ["cik", "name", "ticker", "exchange"], "data": [
        [1, "Aaa Corp", "AAA", "Nasdaq"], [2, "Bbb Corp", "BBB", "NYSE"], [3, "Ccc Corp", "CCC", "Nasdaq"], [4, "Ddd Corp", "DDD", "Nasdaq"], [5, "Eee Corp", "EEE", "OTC"]]}).encode()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.root = base / "V213Runtime"
        (self.root / "config").mkdir(parents=True)
        shutil.copy(ROOT / "config" / "public-prices-provider-candidates.json", self.root / "config")
        (self.root / "config" / "bottleneck-layers-v3.json").write_text(json.dumps({"layers": [{"capturers": [{"symbol": "AAA"}]}]}), encoding="utf-8")   # the live cohort
        self.cache = base / "Cache" / "sec_companyfacts"
        (self.cache / "ciks").mkdir(parents=True)
        for cik in (1, 2, 3, 4):
            rows = [{"end": "2025-12-31", "val": 1, "form": "10-K", "filed": "2026-02-20"}]
            (self.cache / "ciks" / f"CIK{cik:010d}.json").write_text(json.dumps({"cik": cik, "facts": {"us-gaap": {"Revenues": {"units": {"USD": rows}}}}}), encoding="utf-8")
        self.yahoo: list[str] = []
        self.sec: list[str] = []
        self.index_rows = [(c, f"Co {c}") for c in (1, 2, 3, 4)]   # who filed a 10-K in the EDGAR full-index (current tickers only, unless a test adds more)
        self.sleeps: list[float] = []

    def fetch(self, url):
        self.yahoo.append(url)
        symbol = unquote(url.split("/chart/")[1].split("?")[0])
        start, end = (datetime.fromtimestamp(int(parse_qs(urlparse(url).query)[k][0]), timezone.utc).date() for k in ("period1", "period2"))
        if symbol in ("CCC", "GONE"):
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        last = date(2026, 6, 1) if symbol == "DDD" else TODAY
        price, volume = (0.5, 10 ** 7) if symbol == "BBB" else (20.0, 100_000)
        return chart([(d, price, volume) for d in weekdays(max(start, date(2025, 1, 1)), min(end, last))]), "application/json"

    def sec_fetch(self, url):
        self.sec.append(url)
        if "full-index" in url:
            lines = ["Form Type   Company Name                          CIK         Date Filed  File Name", "-" * 100]
            lines += [f"10-K        {name:<38}{cik:<12}2026-02-20  edgar/data/{cik}/0000000000-26-00000{cik % 10}.txt" for cik, name in self.index_rows]
            lines.append("8-K         Other Co                              55          2026-02-21  edgar/data/55/x.txt")
            return gzip.compress(chr(10).join(lines).encode())
        if url == offslot.SEC_TICKERS_EXCHANGE_URL:
            return self.EXCHANGE
        cik = int(url.rsplit("CIK", 1)[1].split(".")[0])
        forms = {3: [("25-NSE", "2026-05-01"), ("DEFM14A", "2026-03-01")], 4: [("25", "2026-06-10")], 9: [("25-NSE", "2026-04-01")]}.get(cik, [])
        return json.dumps({"cik": cik, "filings": {"recent": {"form": [f for f, _ in forms], "filingDate": [d for _, d in forms], "items": [""] * len(forms)}}}).encode()

    def job(self, now=NOW, **kw):
        kw.setdefault("sleep_fn", self.sleeps.append)
        kw.setdefault("limiter", offslot.SecRateLimiter(max_rps=8.0, clock_fn=lambda: 0.0, sleep_fn=lambda s: None))   # SEC pacing is not under test here
        return offslot.collect_universe_prices(self.root, now, fetch=self.fetch, sec_fetch=self.sec_fetch, cache_dir=self.cache, **kw)

    def payload(self, now=NOW):
        return offslot.load_fresh_cache(self.root, "universe_prices", now)["payload"]

    def test_backfill_is_resumable_rate_limited_and_settles_every_member(self):
        part = self.job(max_names=2)
        self.assertEqual((part["status"], part["lines"], part["processed"], part["remaining"]), ("PARTIAL", 4, 2, 2))
        rate_sleeps = [s for s in self.sleeps if s > 0]
        self.assertTrue(rate_sleeps and all(0.5 < s <= 0.6 for s in rate_sleeps))                      # default polite spacing, 0.6 s
        self.assertEqual(self.payload()["universe"]["receipt"]["buckets"]["OTC_EXCLUDED"], 1)
        first_calls = len(self.yahoo)
        done = self.job()
        self.assertEqual((done["processed"], done["remaining"], done["terminal_lookups"]), (2, 0, 2))
        self.assertEqual(len(self.yahoo) - first_calls, 2)                                              # only the two missing lines
        self.assertEqual(done["status"], "OK")                                                          # CCC is 404 (a final answer), not a failure
        settle = self.payload()["settle"]
        self.assertEqual(settle["buckets"], {"ELIGIBLE": 1, "FLOOR_PRICE": 1, "TERMINAL_DELISTED": 1, "TERMINAL_MERGER": 1})
        self.assertEqual(settle["with_2y_or_reason_pct"], 100.0)
        self.assertTrue(settle["complete"])
        self.assertTrue((self.root / "data" / "cache" / "universe_prices" / "bars" / "AAA.json").is_file())
        self.assertEqual([u for u in self.sec if "CIK" in u], [offslot.SEC_SUBMISSIONS_URL.format(cik=c) for c in (3, 4)])

    def test_same_day_is_fresh_next_day_fetches_only_the_new_days_and_terminal_reasons_stay(self):
        self.job()
        # The SEC ticker file age is read from its real mtime against the injected clock; pin it to the fixture clock so the test does not depend on today's date.
        stamp = (NOW + timedelta(hours=1)).timestamp()
        os.utime(self.cache / "company_tickers_exchange.json", (stamp, stamp))
        self.assertEqual(self.job(now=NOW + timedelta(hours=3))["status"], "SKIPPED_FRESH")
        self.yahoo.clear()
        self.sec.clear()
        tomorrow = NOW + timedelta(days=1)
        res = self.job(now=tomorrow)
        weekly = [t for t in ("BBB", "CCC", "DDD") if up.week_slot(t) == tomorrow.weekday()]
        self.assertEqual((res["processed"], res["terminal_lookups"]), (1 + len(weekly), 0))              # the cohort name every day, the rest only on their weekday
        starts = {u.split("/chart/")[1].split("?")[0]: datetime.fromtimestamp(int(parse_qs(urlparse(u).query)["period1"][0]), timezone.utc).date() for u in self.yahoo}
        self.assertEqual(sorted(starts), sorted(["AAA", *weekly]))
        self.assertEqual(starts["AAA"], date(2026, 11, 20))                                             # incremental, not 3y again
        self.assertEqual(self.sec, [])
        self.assertEqual(self.payload(tomorrow)["settle"]["buckets"]["TERMINAL_MERGER"], 1)

    def test_a_week_of_daily_runs_fetches_the_cohort_daily_and_every_other_line_exactly_once(self):
        self.job()
        per_day: dict[str, list[str]] = {}
        for d in range(1, 8):
            self.yahoo.clear()
            self.job(now=NOW + timedelta(days=d))
            per_day[(NOW + timedelta(days=d)).date().isoformat()] = sorted(unquote(u.split("/chart/")[1].split("?")[0]) for u in self.yahoo)
        self.assertTrue(all("AAA" in got for got in per_day.values()))
        for t in ("BBB", "CCC", "DDD"):
            self.assertEqual(sum(t in got for got in per_day.values()), 1, t)                          # once in 7 days

    def test_deadline_and_budget_stop_the_run_and_the_gate_blocks_it(self):
        self.job(max_names=0)   # builds the universe first: a rebuild that does not fit the deadline is its own case (below)
        ticks = iter(range(0, 1000, 10))
        res = self.job(deadline=25.0, clock_fn=lambda: float(next(ticks)))
        self.assertLess(res["processed"], 4)
        self.assertEqual(res["status"], "PARTIAL")
        self.assertEqual(self.job(max_seconds=0.0)["processed"], 0)
        for f in (self.cache / "ciks").iterdir():
            os.utime(f, ns=(f.stat().st_atime_ns, f.stat().st_mtime_ns + 3600 * 10 ** 9))   # the companyfacts files changed: the scan has work to do
        ticks2 = iter(range(0, 1000, 10))
        fresh = self.job(now=NOW + timedelta(days=8), deadline=15.0, clock_fn=lambda: float(next(ticks2)))   # weekly rebuild due, the cap stops the scan
        self.assertEqual(fresh["status"], "PARTIAL")
        self.assertEqual(self.payload(NOW + timedelta(days=8))["universe"]["asof"], "2026-11-28")   # the previous universe stays in use
        (self.root / "config" / "public-prices-provider-candidates.json").unlink()
        self.assertEqual(self.job()["status"], "SKIPPED_RIGHTS_GATE")

    def add_legacy(self):
        """CIK 9 filed inside the window but is not on the current ticker list (the companyfacts manifest still knows its ticker); CIK 7777 left no ticker anywhere."""
        self.index_rows += [(9, "Gone Corp"), (7777, "No Ticker Corp")]
        offslot.write_stamped_cache(self.root, "sec_companyfacts", {"ciks": {"0000000009": {"tickers": ["GONE"]}}}, now=NOW)

    def test_universe_only_needs_no_price_gate_fetches_nothing_and_leaves_the_cache_dir_alone(self):
        (self.root / "config" / "public-prices-provider-candidates.json").unlink()
        lines_dir = Path(self.tmp.name) / "lines"
        res = self.job(universe_only=True, lines_dir=lines_dir)
        self.assertEqual((res["status"], res["scanned"], self.yahoo), ("UNIVERSE_OK", 4, []))
        self.assertGreaterEqual(res["seconds"], 0.0)
        self.assertEqual(sorted(p.name for p in self.cache.iterdir()), ["ciks"])                      # nothing written into the (read-only) companyfacts cache dir
        self.assertTrue((lines_dir / "company_tickers_exchange.json").is_file())
        self.assertEqual(self.payload()["universe"]["receipt"]["n_eligible"], 4)
        self.assertEqual(self.job(universe_only=True, lines_dir=lines_dir)["scanned"], 0)             # the scan is cumulative: nothing changed, nothing re-read

    def test_backtest_only_members_come_from_the_full_index_with_a_last_ticker_a_price_check_and_a_terminal_reason(self):
        self.add_legacy()
        self.job()
        self.job()
        uni = self.payload()["universe"]
        self.assertEqual((uni["receipt"]["legacy"]["n_members"], uni["receipt"]["legacy"]["no_ticker"]), (2, 1))
        self.assertEqual(uni["full_index"]["fetched"], 12)                                           # 12 quarters, one request each, the first time
        bt = {m["cik"]: m for m in uni["members"] if m.get("bt")}
        self.assertEqual((bt[9]["lines"], bt[7777]["lines"]), (["GONE"], []))
        settle = self.payload()["settle"]
        self.assertEqual(settle["backtest_only"], {"members": 2, "outcome": {"PRICE_MISSING": 2}, "terminal": {"DELISTED": 1, "NO_TERMINAL_FORM": 1}})
        self.assertEqual(settle["members"], 4)                                                        # backtest-only names are not current members
        self.assertTrue(settle["complete"])
        self.assertEqual(sum("full-index" in u for u in self.sec), 12)                                # the quarters are cached: nothing refetched on the second run
        self.assertEqual(self.payload()["universe"]["receipt"]["buckets"]["OTC_EXCLUDED"], 1)

    def test_r24_02_the_lookup_stores_the_delisting_day_and_the_next_rebuild_drops_members_that_were_never_exchange_listed(self):
        self.add_legacy()
        self.job()
        self.job()
        terms = self.payload()["terms"]
        self.assertEqual({k: v["xd"] for k, v in terms.items()}, {"0000000009": "2026-04-01", "0000007777": None})   # GONE filed a 25-NSE, No Ticker Corp never did
        self.job(now=NOW + timedelta(days=8))                                                                         # weekly rebuild: the evidence is read
        uni = self.payload(NOW + timedelta(days=8))["universe"]
        bt = {m["cik"]: m for m in uni["members"] if m.get("bt")}
        self.assertEqual((sorted(bt), bt[9]["xd"]), ([9], "2026-04-01"))
        self.assertEqual(uni["receipt"]["legacy"]["buckets"]["NO_LISTING_IN_WINDOW"], 1)

    def test_r24_04_an_own_otc_member_that_still_trades_gets_live_otc_and_its_delisting_day_never_minus_100(self):
        (self.cache / "ciks" / "CIK0000000005.json").write_text(json.dumps({"cik": 5, "facts": {"us-gaap": {"Revenues": {"units": {"USD": [{"end": "2025-12-31", "val": 1, "form": "10-K", "filed": "2026-02-20"}]}}}}}), encoding="utf-8")
        real = self.sec_fetch

        def moved_to_otc(url):
            if url.endswith("CIK0000000005.json") and "submissions" in url:
                self.sec.append(url)
                return json.dumps({"cik": 5, "filings": {"recent": {"form": ["25-NSE"], "filingDate": ["2026-03-02"], "items": [""]}}}).encode()
            return real(url)
        self.sec_fetch = moved_to_otc
        self.job()
        self.job()
        self.assertEqual(self.payload()["terms"]["0000000005"], {"term": up.LIVE_OTC, "xd": "2026-03-02", "x301d": None, "x103d": None, "tu": "2026-11-28"})   # DELISTED would be -100% for a live series
        seen = len([u for u in self.sec if u.endswith("CIK0000000005.json") and "submissions" in u])
        self.job(now=NOW + timedelta(days=3))
        self.assertEqual(len([u for u in self.sec if u.endswith("CIK0000000005.json") and "submissions" in u]), seen)               # not asked again while it trades

    def test_any_error_is_a_named_job_failure_that_never_blocks_the_next_job(self):
        from unittest import mock
        for exc in (KeyError("asof"), RuntimeError("SEC_CONTACT_MISSING"), AssertionError("n_total")):
            with mock.patch.object(up, "rebuild", side_effect=exc):
                res = self.job()
            self.assertEqual(res, {"collector": "universe_prices", "status": "FAILED_SOURCE", "error": type(exc).__name__})
        self.job()                                                                                      # a good run, then an older-schema payload (no "asof")
        doc = offslot.load_fresh_cache(self.root, "universe_prices", NOW)["payload"]
        doc["universe"].pop("asof")
        offslot.write_stamped_cache(self.root, "universe_prices", doc, now=NOW)
        self.assertEqual(self.job(now=NOW + timedelta(hours=1))["status"], "FAILED_SOURCE")
        with mock.patch.object(offslot, "collect_universe_prices", wraps=offslot.collect_universe_prices) as job,                 mock.patch.object(offslot, "collect_sec_universe", return_value={"collector": "sec_universe", "status": "OK"}) as nxt,                 mock.patch.object(up, "rebuild", side_effect=KeyError("x")):
            out = offslot.run_all(self.root, collectors=("universe_prices", "sec_universe"), now=NOW + timedelta(hours=2), sec_max_rps=8.0)
        job.assert_called_once()
        nxt.assert_called_once()                                                                         # sec_universe, behind it in the order, still ran
        self.assertEqual([r["status"] for r in out["results"]], ["FAILED_SOURCE", "OK"])

    def test_rebuild_prices_and_lookups_share_one_wall_clock_budget(self):
        from unittest import mock
        now = [0.0]
        real_rebuild = up.rebuild

        def slow_rebuild(*a, **kw):
            now[0] += 40.0                                                                              # the rebuild spends 40 s of the 100
            return real_rebuild(*a, **kw)

        fetch = self.fetch

        def slow_fetch(url):
            now[0] += 30.0
            return fetch(url)

        self.fetch = slow_fetch
        with mock.patch.object(up, "rebuild", side_effect=slow_rebuild):
            res = self.job(max_seconds=100.0, clock_fn=lambda: now[0], max_names=400)
        self.assertEqual(res["processed"], 2)                                                           # 40 + 30 + 30 = 100: nothing starts after the shared budget
        self.assertEqual(res["terminal_lookups"], 0)                                                    # and the lookups behind the fetches get no time either
        self.assertLessEqual(now[0], 100.0)

    def test_the_rebuild_prunes_bars_of_tickers_that_left_the_universe(self):
        bars = self.root / "data" / "cache" / "universe_prices" / "bars"
        bars.mkdir(parents=True)
        gone, kept = bars / "ZOMB.json", bars / "NEWX.json"
        for f in (gone, kept):
            f.write_text("[]", encoding="utf-8")
        os.utime(gone, (NOW.timestamp() - 40 * 86400, NOW.timestamp() - 40 * 86400))
        self.job(max_names=0)
        self.assertEqual((gone.exists(), kept.exists()), (False, True))
        self.assertEqual(self.payload()["universe"]["bars_pruned"], 1)

    def test_registered_before_the_resumable_sec_universe_job_and_dispatched(self):
        order = offslot.COLLECTOR_ORDER
        self.assertLess(order.index("universe_prices"), order.index("sec_universe"))
        self.assertIn("universe_prices", offslot.COLLECTOR_SPECS)
        from unittest import mock
        with mock.patch.object(offslot, "collect_universe_prices", return_value={"collector": "universe_prices", "status": "OK"}) as job:
            res = offslot.run_all(self.root, collectors=("universe_prices",), now=NOW)
        self.assertEqual(res["results"], [{"collector": "universe_prices", "status": "OK"}])
        self.assertEqual(res["real_kv_puts"], 0)
        job.assert_called_once()

    # shape of data/cache/universe_prices/latest.json as written by v3.5.0.2 (live): terms {term, tu} without xd / x301d / x103d, members without xd (generated by the 3.5.0.2 code on this fixture)
    V3502_PAYLOAD = json.loads('''{"names": {"AAA": {"dv60": 2000000.0, "f": 0, "first": "2025-01-01", "last": "2026-11-27", "n": 498, "n60": 60, "px": 20.0, "s": "OK", "u": "2026-11-28"}, "BBB": {"dv60": 5000000.0, "f": 0, "first": "2025-01-01", "last": "2026-11-27", "n": 498, "n60": 60, "px": 0.5, "s": "OK", "u": "2026-11-28"}, "CCC": {"f": 3, "s": "NO_YAHOO_DATA", "term": "MERGER", "tu": "2026-11-28", "u": "2026-11-28"}, "DDD": {"dv60": 2000000.0, "f": 0, "first": "2025-01-01", "last": "2026-06-01", "n": 369, "n60": 60, "px": 20.0, "s": "OK", "term": "DELISTED", "tu": "2026-11-28", "u": "2026-11-28"}, "GONE": {"f": 3, "s": "NO_YAHOO_DATA", "u": "2026-11-28"}}, "settle": {"asof": "2026-11-28", "backtest_only": {"members": 2, "outcome": {"PRICE_MISSING": 2}, "terminal": {"DELISTED": 1, "NO_TERMINAL_FORM": 1}}, "buckets": {"ELIGIBLE": 1, "FLOOR_PRICE": 1, "TERMINAL_DELISTED": 1, "TERMINAL_MERGER": 1}, "complete": true, "duplicate_lines_dropped": 0, "eligible": 1, "floors": {"min_dollar_volume_60d": 500000.0, "min_price": 1.0}, "history": {"RECENT_LISTING": 2, "TERMINAL_DELISTED": 1, "TERMINAL_MERGER": 1}, "members": 4, "tier_counts_price_ok": {"0.3M": 1, "0.5M": 1, "1M": 1}, "with_2y_or_reason_pct": 100.0}, "terms": {"0000000009": {"term": "DELISTED", "tu": "2026-11-28"}, "0000007777": {"term": "NO_TERMINAL_FORM", "tu": "2026-11-28"}}, "universe": {"asof": "2026-11-28", "bars_pruned": 0, "full_index": {"cached": 12, "failed": 0, "fetched": 12}, "members": [{"cand": true, "cik": 1, "filer": "DOMESTIC", "lines": ["AAA"]}, {"cik": 2, "filer": "DOMESTIC", "lines": ["BBB"]}, {"cik": 3, "filer": "DOMESTIC", "lines": ["CCC"]}, {"cik": 4, "filer": "DOMESTIC", "lines": ["DDD"]}, {"bt": true, "cik": 9, "filer": "DOMESTIC", "lf": "2026-02-20", "lines": ["GONE"]}, {"bt": true, "cik": 7777, "filer": "DOMESTIC", "lf": "2026-02-20", "lines": []}], "rebuild_seconds": 0.1, "receipt": {"asof": "2026-11-28", "buckets": {"FUND": 0, "NOT_US_LISTED": 0, "NOT_YET_FILED_AT_ASOF": 0, "NO_COMMON_LINE": 0, "NO_COMPANYFACTS": 0, "OTC_EXCLUDED": 1, "SPAC_SHELL": 0, "TRUST": 0}, "candidates": {"cap": 1000, "cohort": 1, "dropped_by_cap": 0, "kept_rules": 0, "top200": 0}, "derivative_lines_dropped": 0, "legacy": {"buckets": {"FUND": 0, "OUTSIDE_WINDOW": 1, "SPAC_SHELL": 0, "TRUST": 0}, "n_members": 2, "n_total": 3, "no_ticker": 1, "own_ticker_unlisted": 0, "ticker_reused": 0}, "lines_eligible": 4, "multi_line_ciks": 0, "n_eligible": 4, "n_total": 5, "sic_basis": "CURRENT_SUBMISSIONS", "survivorship": "CURRENT_LIST_PLUS_FULL_INDEX_PLUS_UNLISTED_AS_BACKTEST_ONLY"}}}''')

    def test_v3503_loads_the_live_v3502_cache_and_asks_the_old_terms_once(self):
        offslot.write_stamped_cache(self.root, "universe_prices", json.loads(json.dumps(self.V3502_PAYLOAD)), now=NOW)
        self.add_legacy()
        nxt = NOW + timedelta(days=1)
        res = self.job(now=nxt)
        self.assertIn(res["status"], ("OK", "PARTIAL"))                                                # not FAILED_SOURCE: the old payload is read, not rejected
        self.assertEqual(res["terminal_lookups"], 2)                                                   # the two old backtest-only `terms` are asked once more
        terms = self.payload(nxt)["terms"]
        self.assertTrue(all("x301d" in v and "x103d" in v and "xd" in v for v in terms.values()), terms)
        self.assertEqual({k: v["term"] for k, v in terms.items()}, {"0000000009": "DELISTED", "0000007777": "NO_TERMINAL_FORM"})
        self.assertEqual(self.payload(nxt)["names"]["CCC"]["term"], "MERGER")                          # a current member's stored reason is kept
        asked = len([u for u in self.sec if "submissions" in u and ("CIK0000000009" in u or "CIK0000007777" in u)])
        self.assertEqual(asked, 2)
        self.job(now=nxt + timedelta(days=1))
        self.assertEqual(len([u for u in self.sec if "submissions" in u and ("CIK0000000009" in u or "CIK0000007777" in u)]), 2)   # once, not again


if __name__ == "__main__":
    unittest.main()
