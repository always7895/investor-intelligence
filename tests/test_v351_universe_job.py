"""v3.5.1-r U4: universe_prices collector job."""
from __future__ import annotations
import gzip, json, os, shutil, sys, tempfile, unittest, urllib.error
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, unquote, urlparse

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT / "scripts", ROOT / "tests"): sys.path.insert(0, str(p))
import universe_prices as up, v345_collect as offslot  # noqa: E402
from test_v351_universe_prices import NOW, TODAY, chart, weekdays  # noqa: E402

class CollectorJobTests(unittest.TestCase):
    EXCHANGE = json.dumps({"fields": ["cik", "name", "ticker", "exchange"], "data": [[1, "Aaa Corp", "AAA", "Nasdaq"], [2, "Bbb Corp", "BBB", "NYSE"], [3, "Ccc Corp", "CCC", "Nasdaq"], [4, "Ddd Corp", "DDD", "Nasdaq"], [5, "Eee Corp", "EEE", "OTC"]]}).encode()
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); base = Path(self.tmp.name)
        self.root, self.cache = base / "V213Runtime", base / "Cache/sec_companyfacts"
        (self.root / "config").mkdir(parents=True); shutil.copy(ROOT / "config/public-prices-provider-candidates.json", self.root / "config")
        (self.root / "config/bottleneck-layers-v3.json").write_text(json.dumps({"layers": [{"capturers": [{"symbol": "AAA"}]}]}), encoding="utf-8")
        (self.cache / "ciks").mkdir(parents=True)
        for cik in (1, 2, 3, 4):
            (self.cache / "ciks" / f"CIK{cik:010d}.json").write_text(json.dumps({"cik": cik, "facts": {"us-gaap": {"Revenues": {"units": {"USD": [{"end": "2025-12-31", "val": 1, "form": "10-K", "filed": "2026-02-20"}]}}}}}), encoding="utf-8")
        self.yahoo, self.sec, self.index_rows, self.sleeps = [], [], [(c, f"Co {c}") for c in (1, 2, 3, 4)], []
    def fetch(self, url):
        self.yahoo.append(url); symbol = unquote(url.split("/chart/")[1].split("?")[0])
        start, end = (datetime.fromtimestamp(int(parse_qs(urlparse(url).query)[k][0]), timezone.utc).date() for k in ("period1", "period2"))
        if symbol in ("CCC", "GONE"): raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        last = date(2026, 6, 1) if symbol == "DDD" else TODAY; px, vol = (0.5, 10 ** 7) if symbol == "BBB" else (20.0, 100_000)
        return chart([(d, px, vol) for d in weekdays(max(start, date(2025, 1, 1)), min(end, last))]), "application/json"
    def sec_fetch(self, url):
        self.sec.append(url)
        if "full-index" in url:
            lines = ["Form Type   Company Name                          CIK         Date Filed  File Name", "-" * 100,
                     *(f"10-K        {name:<38}{cik:<12}2026-02-20  edgar/data/{cik}/0000000000-26-00000{cik % 10}.txt" for cik, name in self.index_rows),
                     "8-K         Other Co                              55          2026-02-21  edgar/data/55/x.txt"]
            return gzip.compress("\n".join(lines).encode())
        if url == offslot.SEC_TICKERS_EXCHANGE_URL: return self.EXCHANGE
        cik = int(url.rsplit("CIK", 1)[1].split(".")[0]); forms = {3: [("25-NSE", "2026-05-01"), ("DEFM14A", "2026-03-01")], 4: [("25", "2026-06-10")], 9: [("25-NSE", "2026-04-01")]}.get(cik, [])
        return json.dumps({"cik": cik, "filings": {"recent": {"form": [f for f, _ in forms], "filingDate": [d for _, d in forms], "items": [""] * len(forms)}}}).encode()
    def job(self, now=NOW, **kw):
        kw.setdefault("sleep_fn", self.sleeps.append); kw.setdefault("limiter", offslot.SecRateLimiter(max_rps=8.0, clock_fn=lambda: 0.0, sleep_fn=lambda s: None))
        return offslot.collect_universe_prices(self.root, now, fetch=self.fetch, sec_fetch=self.sec_fetch, cache_dir=self.cache, **kw)
    def payload(self, now=NOW): return offslot.load_fresh_cache(self.root, "universe_prices", now)["payload"]
    def add_legacy(self):
        self.index_rows += [(9, "Gone Corp"), (7777, "No Ticker Corp")]
        offslot.write_stamped_cache(self.root, "sec_companyfacts", {"ciks": {"0000000009": {"tickers": ["GONE"]}}}, now=NOW)
    def test_backfill_resume_and_settle(self):
        part = self.job(max_names=2); rate_sleeps = [s for s in self.sleeps if s > 0]
        self.assertEqual((part["status"], part["lines"], part["processed"], part["remaining"]), ("PARTIAL", 4, 2, 2))
        self.assertTrue(rate_sleeps and all(0.5 < s <= 0.6 for s in rate_sleeps))
        self.assertEqual(self.payload()["universe"]["receipt"]["buckets"]["OTC_EXCLUDED"], 1)
        first_calls = len(self.yahoo); done = self.job(); settle = self.payload()["settle"]
        self.assertEqual((done["processed"], done["remaining"], done["terminal_lookups"], len(self.yahoo) - first_calls, done["status"]), (2, 0, 2, 2, "OK"))
        self.assertEqual((settle["buckets"], settle["with_2y_or_reason_pct"], settle["complete"]), ({"ELIGIBLE": 1, "FLOOR_PRICE": 1, "TERMINAL_DELISTED": 1, "TERMINAL_MERGER": 1}, 100.0, True))
        self.assertTrue((self.root / "data/cache/universe_prices/bars/AAA.json").is_file())
        self.assertEqual([u for u in self.sec if "CIK" in u], [offslot.SEC_SUBMISSIONS_URL.format(cik=c) for c in (3, 4)])
    def test_same_day_and_next_day_cadence(self):
        self.job(); stamp = (NOW + timedelta(hours=1)).timestamp(); os.utime(self.cache / "company_tickers_exchange.json", (stamp, stamp))
        self.assertEqual(self.job(now=NOW + timedelta(hours=3))["status"], "SKIPPED_FRESH")
        self.yahoo.clear(); self.sec.clear(); tomorrow = NOW + timedelta(days=1)
        res = self.job(now=tomorrow); weekly = [t for t in ("BBB", "CCC", "DDD") if up.week_slot(t) == tomorrow.weekday()]
        starts = {u.split("/chart/")[1].split("?")[0]: datetime.fromtimestamp(int(parse_qs(urlparse(u).query)["period1"][0]), timezone.utc).date() for u in self.yahoo}
        self.assertEqual((res["processed"], res["terminal_lookups"], sorted(starts), starts["AAA"], self.sec, self.payload(tomorrow)["settle"]["buckets"]["TERMINAL_MERGER"]),
                         (1 + len(weekly), 0, sorted(["AAA", *weekly]), date(2026, 11, 20), [], 1))
    def test_week_daily_and_weekly_refresh(self):
        self.job(); per_day = {}
        for d in range(1, 8):
            self.yahoo.clear(); self.job(now=NOW + timedelta(days=d))
            per_day[(NOW + timedelta(days=d)).date().isoformat()] = sorted(unquote(u.split("/chart/")[1].split("?")[0]) for u in self.yahoo)
        self.assertTrue(all("AAA" in got for got in per_day.values()))
        for t in ("BBB", "CCC", "DDD"): self.assertEqual(sum(t in got for got in per_day.values()), 1, t)
    def test_deadline_budget_gate_and_universe_only(self):
        self.job(max_names=0); ticks = iter(range(0, 1000, 10)); res = self.job(deadline=25.0, clock_fn=lambda: float(next(ticks)))
        self.assertLess(res["processed"], 4); self.assertEqual((res["status"], self.job(max_seconds=0.0)["processed"]), ("PARTIAL", 0))
        for f in (self.cache / "ciks").iterdir(): os.utime(f, ns=(f.stat().st_atime_ns, f.stat().st_mtime_ns + 3600 * 10 ** 9))
        ticks2 = iter(range(0, 1000, 10)); fresh = self.job(now=NOW + timedelta(days=8), deadline=15.0, clock_fn=lambda: float(next(ticks2)))
        self.assertEqual((fresh["status"], self.payload(NOW + timedelta(days=8))["universe"]["asof"]), ("PARTIAL", "2026-11-28"))
        (self.root / "config/public-prices-provider-candidates.json").unlink(); self.assertEqual(self.job()["status"], "SKIPPED_RIGHTS_GATE")
    def test_universe_only_no_gate(self):
        (self.root / "config/public-prices-provider-candidates.json").unlink(); lines_dir = Path(self.tmp.name) / "lines"; u = self.job(universe_only=True, lines_dir=lines_dir)
        self.assertEqual((u["status"], u["scanned"], self.yahoo), ("UNIVERSE_OK", 4, [])); self.assertGreaterEqual(u["seconds"], 0.0)
        self.assertEqual(sorted(p.name for p in self.cache.iterdir()), ["ciks"]); self.assertTrue((lines_dir / "company_tickers_exchange.json").is_file())
        self.assertEqual((self.payload()["universe"]["receipt"]["n_eligible"], self.job(universe_only=True, lines_dir=lines_dir)["scanned"]), (4, 0))
    def test_backtest_only_and_delisting_rebuild(self):
        self.add_legacy(); self.job(); self.job(); uni, settle = self.payload()["universe"], self.payload()["settle"]
        bt = {m["cik"]: m for m in uni["members"] if m.get("bt")}
        self.assertEqual((uni["receipt"]["legacy"]["n_members"], uni["receipt"]["legacy"]["no_ticker"], uni["full_index"]["fetched"], bt[9]["lines"], bt[7777]["lines"]), (2, 1, 12, ["GONE"], []))
        self.assertEqual((settle["backtest_only"], settle["members"], settle["complete"], sum("full-index" in u for u in self.sec), uni["receipt"]["buckets"]["OTC_EXCLUDED"]),
                         ({"members": 2, "outcome": {"PRICE_MISSING": 2}, "terminal": {"DELISTED": 1, "NO_TERMINAL_FORM": 1}}, 4, True, 12, 1))
        self.assertEqual({k: v["xd"] for k, v in self.payload()["terms"].items()}, {"0000000009": "2026-04-01", "0000007777": None})
        self.job(now=NOW + timedelta(days=8)); uni2 = self.payload(NOW + timedelta(days=8))["universe"]; bt2 = {m["cik"]: m for m in uni2["members"] if m.get("bt")}
        self.assertEqual((sorted(bt2), bt2[9]["xd"], uni2["receipt"]["legacy"]["buckets"]["NO_LISTING_IN_WINDOW"]), ([9], "2026-04-01", 1))
    def test_r24_04_own_otc_live(self):
        (self.cache / "ciks/CIK0000000005.json").write_text(json.dumps({"cik": 5, "facts": {"us-gaap": {"Revenues": {"units": {"USD": [{"end": "2025-12-31", "val": 1, "form": "10-K", "filed": "2026-02-20"}]}}}}}), encoding="utf-8")
        real = self.sec_fetch
        self.sec_fetch = lambda u: (self.sec.append(u) or json.dumps({"cik": 5, "filings": {"recent": {"form": ["25-NSE"], "filingDate": ["2026-03-02"], "items": [""]}}}).encode()) if (u.endswith("CIK0000000005.json") and "submissions" in u) else real(u)
        self.job(); self.job()
        self.assertEqual(self.payload()["terms"]["0000000005"], {"term": up.LIVE_OTC, "xd": "2026-03-02", "x301d": None, "x103d": None, "tu": "2026-11-28"})
        seen = len([u for u in self.sec if u.endswith("CIK0000000005.json") and "submissions" in u]); self.job(now=NOW + timedelta(days=3))
        self.assertEqual(len([u for u in self.sec if u.endswith("CIK0000000005.json") and "submissions" in u]), seen)
    def test_error_isolation(self):
        for exc in (KeyError("asof"), RuntimeError("SEC_CONTACT_MISSING"), AssertionError("n_total")):
            with mock.patch.object(up, "rebuild", side_effect=exc): self.assertEqual(self.job(), {"collector": "universe_prices", "status": "FAILED_SOURCE", "error": type(exc).__name__})
        self.job(); doc = offslot.load_fresh_cache(self.root, "universe_prices", NOW)["payload"]; doc["universe"].pop("asof"); offslot.write_stamped_cache(self.root, "universe_prices", doc, now=NOW)
        self.assertEqual(self.job(now=NOW + timedelta(hours=1))["status"], "FAILED_SOURCE")
        with mock.patch.object(offslot, "collect_universe_prices", wraps=offslot.collect_universe_prices) as job, mock.patch.object(offslot, "collect_sec_universe", return_value={"collector": "sec_universe", "status": "OK"}) as nxt, mock.patch.object(up, "rebuild", side_effect=KeyError("x")):
            out = offslot.run_all(self.root, collectors=("universe_prices", "sec_universe"), now=NOW + timedelta(hours=2), sec_max_rps=8.0)
        job.assert_called_once(); nxt.assert_called_once(); self.assertEqual([r["status"] for r in out["results"]], ["FAILED_SOURCE", "OK"])
    def test_shared_wall_clock_budget_and_prune_and_dispatch(self):
        now_t, real_rebuild, real_fetch = [0.0], up.rebuild, self.fetch
        self.fetch = lambda u: (now_t.__setitem__(0, now_t[0] + 30.0) or real_fetch(u))
        with mock.patch.object(up, "rebuild", side_effect=lambda *a, **kw: (now_t.__setitem__(0, now_t[0] + 40.0) or real_rebuild(*a, **kw))):
            res = self.job(max_seconds=100.0, clock_fn=lambda: now_t[0], max_names=400)
        self.assertEqual((res["processed"], res["terminal_lookups"]), (2, 0)); self.assertLessEqual(now_t[0], 100.0); self.fetch = real_fetch
        bars = self.root / "data/cache/universe_prices/bars"; bars.mkdir(parents=True, exist_ok=True); gone, kept = bars / "ZOMB.json", bars / "NEWX.json"
        for f in (gone, kept): f.write_text("[]", encoding="utf-8")
        os.utime(gone, (NOW.timestamp() - 40 * 86400, NOW.timestamp() - 40 * 86400)); self.setUp(); bars = self.root / "data/cache/universe_prices/bars"; bars.mkdir(parents=True, exist_ok=True); gone, kept = bars / "ZOMB.json", bars / "NEWX.json"
        for f in (gone, kept): f.write_text("[]", encoding="utf-8")
        os.utime(gone, (NOW.timestamp() - 40 * 86400, NOW.timestamp() - 40 * 86400)); self.job(max_names=0)
        self.assertEqual((gone.exists(), kept.exists(), self.payload()["universe"]["bars_pruned"]), (False, True, 1))
        self.assertLess(offslot.COLLECTOR_ORDER.index("universe_prices"), offslot.COLLECTOR_ORDER.index("sec_universe")); self.assertIn("universe_prices", offslot.COLLECTOR_SPECS)
        with mock.patch.object(offslot, "collect_universe_prices", return_value={"collector": "universe_prices", "status": "OK"}) as job2:
            r2 = offslot.run_all(self.root, collectors=("universe_prices",), now=NOW)
        self.assertEqual((r2["results"], r2["real_kv_puts"]), ([{"collector": "universe_prices", "status": "OK"}], 0)); job2.assert_called_once()
    def test_v3502_migration(self):
        v3502 = {"names": {"AAA": {"dv60": 2e6, "f": 0, "first": "2025-01-01", "last": "2026-11-27", "n": 498, "n60": 60, "px": 20.0, "s": "OK", "u": "2026-11-28"}, "BBB": {"dv60": 5e6, "f": 0, "first": "2025-01-01", "last": "2026-11-27", "n": 498, "n60": 60, "px": 0.5, "s": "OK", "u": "2026-11-28"}, "CCC": {"f": 3, "s": "NO_YAHOO_DATA", "term": "MERGER", "tu": "2026-11-28", "u": "2026-11-28"}, "DDD": {"dv60": 2e6, "f": 0, "first": "2025-01-01", "last": "2026-06-01", "n": 369, "n60": 60, "px": 20.0, "s": "OK", "term": "DELISTED", "tu": "2026-11-28", "u": "2026-11-28"}, "GONE": {"f": 3, "s": "NO_YAHOO_DATA", "u": "2026-11-28"}}, "settle": {"asof": "2026-11-28", "backtest_only": {"members": 2, "outcome": {"PRICE_MISSING": 2}, "terminal": {"DELISTED": 1, "NO_TERMINAL_FORM": 1}}, "buckets": {"ELIGIBLE": 1, "FLOOR_PRICE": 1, "TERMINAL_DELISTED": 1, "TERMINAL_MERGER": 1}, "complete": True, "duplicate_lines_dropped": 0, "eligible": 1, "floors": {"min_dollar_volume_60d": 500000.0, "min_price": 1.0}, "history": {"RECENT_LISTING": 2, "TERMINAL_DELISTED": 1, "TERMINAL_MERGER": 1}, "members": 4, "tier_counts_price_ok": {"0.3M": 1, "0.5M": 1, "1M": 1}, "with_2y_or_reason_pct": 100.0}, "terms": {"0000000009": {"term": "DELISTED", "tu": "2026-11-28"}, "0000007777": {"term": "NO_TERMINAL_FORM", "tu": "2026-11-28"}}, "universe": {"asof": "2026-11-28", "bars_pruned": 0, "full_index": {"cached": 12, "failed": 0, "fetched": 12}, "members": [{"cand": True, "cik": 1, "filer": "DOMESTIC", "lines": ["AAA"]}, {"cik": 2, "filer": "DOMESTIC", "lines": ["BBB"]}, {"cik": 3, "filer": "DOMESTIC", "lines": ["CCC"]}, {"cik": 4, "filer": "DOMESTIC", "lines": ["DDD"]}, {"bt": True, "cik": 9, "filer": "DOMESTIC", "lf": "2026-02-20", "lines": ["GONE"]}, {"bt": True, "cik": 7777, "filer": "DOMESTIC", "lf": "2026-02-20", "lines": []}], "rebuild_seconds": 0.1, "receipt": {"asof": "2026-11-28", "buckets": {"FUND": 0, "NOT_US_LISTED": 0, "NOT_YET_FILED_AT_ASOF": 0, "NO_COMMON_LINE": 0, "NO_COMPANYFACTS": 0, "OTC_EXCLUDED": 1, "SPAC_SHELL": 0, "TRUST": 0}, "candidates": {"cap": 1000, "cohort": 1, "dropped_by_cap": 0, "kept_rules": 0, "top200": 0}, "derivative_lines_dropped": 0, "legacy": {"buckets": {"FUND": 0, "OUTSIDE_WINDOW": 1, "SPAC_SHELL": 0, "TRUST": 0}, "n_members": 2, "n_total": 3, "no_ticker": 1, "own_ticker_unlisted": 0, "ticker_reused": 0}, "lines_eligible": 4, "multi_line_ciks": 0, "n_eligible": 4, "n_total": 5, "sic_basis": "CURRENT_SUBMISSIONS", "survivorship": "CURRENT_LIST_PLUS_FULL_INDEX_PLUS_UNLISTED_AS_BACKTEST_ONLY"}}}
        offslot.write_stamped_cache(self.root, "universe_prices", v3502, now=NOW); self.add_legacy(); nxt_d = NOW + timedelta(days=1); r3 = self.job(now=nxt_d)
        self.assertIn(r3["status"], ("OK", "PARTIAL")); self.assertEqual(r3["terminal_lookups"], 2); terms3 = self.payload(nxt_d)["terms"]
        self.assertTrue(all("x301d" in v and "x103d" in v and "xd" in v for v in terms3.values()), terms3)
        self.assertEqual(({k: v["term"] for k, v in terms3.items()}, self.payload(nxt_d)["names"]["CCC"]["term"]), ({"0000000009": "DELISTED", "0000007777": "NO_TERMINAL_FORM"}, "MERGER"))
        self.assertEqual(len([u for u in self.sec if "submissions" in u and ("CIK0000000009" in u or "CIK0000007777" in u)]), 2)
        self.job(now=nxt_d + timedelta(days=1))
        self.assertEqual(len([u for u in self.sec if "submissions" in u and ("CIK0000000009" in u or "CIK0000007777" in u)]), 2)

if __name__ == "__main__": unittest.main()
