"""v3.5.1-r R26 P2-B: the research-only price backfill (longest daily history per line, separate local cache, same provider / gate / rate limit, never the collector) and the r5 backtest
reading it. Fixture fetch only, no network."""
from __future__ import annotations

import json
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
import build_t05_prices_fx as t05  # noqa: E402
import serenity_backtest_r5 as bt5  # noqa: E402
import universe_prices as up  # noqa: E402
import v345_collect as offslot  # noqa: E402
from test_v351_universe_prices import chart, weekdays  # noqa: E402

TODAY = date(2026, 11, 28)
NOW = datetime(2026, 11, 28, 12, tzinfo=timezone.utc)


class ResearchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "V213Runtime"
        (self.root / "config").mkdir(parents=True)
        shutil.copy(ROOT / "config" / "public-prices-provider-candidates.json", self.root / "config")
        members = [{"cik": 1, "filer": "DOMESTIC", "lines": ["AAA", "AAB"]}, {"cik": 2, "filer": "DOMESTIC", "lines": ["BBB"]}, {"cik": 3, "filer": "DOMESTIC", "lines": ["GONE"], "bt": True, "xd": "2025-01-01"}]
        offslot.write_stamped_cache(self.root, "universe_prices", {"universe": {"asof": "2026-11-28", "receipt": {}, "members": members}, "names": {}}, now=NOW - timedelta(hours=1))
        self.urls: list[str] = []
        self.sleeps: list[float] = []

    def fetch(self, url):
        self.urls.append(url)
        symbol = unquote(url.split("/chart/")[1].split("?")[0])
        if symbol == "GONE":
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        start, end = (datetime.fromtimestamp(int(parse_qs(urlparse(url).query)[k][0]), timezone.utc).date() for k in ("period1", "period2"))
        return chart([(d, 20.0, 100_000) for d in weekdays(max(start, date(2012, 1, 3)), min(end, TODAY))]), "application/json"

    def run_it(self, years=10, **kw):
        return up.run_research(self.root, NOW, years, fetch_fn=self.fetch, sleep_fn=self.sleeps.append, **kw)

    def test_the_longest_history_goes_to_a_separate_cache_one_request_per_line_plus_the_benchmarks(self):
        res = self.run_it()
        self.assertEqual((res["status"], res["lines"], res["requested"], res["ok"], res["no_data"]), ("OK", 6, 6, 5, 1))   # AAA AAB BBB GONE QQQ SOXX
        self.assertEqual(len(self.urls), 6)
        starts = {datetime.fromtimestamp(int(parse_qs(urlparse(u).query)["period1"][0]), timezone.utc).date() for u in self.urls}
        self.assertEqual(starts, {date(2016, 11, 28)})                                              # ten years back, not three
        bars = json.loads((up.research_bars_dir(self.root) / "AAA.json").read_text(encoding="utf-8"))
        self.assertLessEqual(bars[0][0], 20161201)
        self.assertGreater(len(bars), 2400)
        self.assertTrue((up.research_bars_dir(self.root) / "QQQ.json").is_file() and (up.research_bars_dir(self.root) / "SOXX.json").is_file())
        self.assertFalse((offslot.cache_path(self.root, "universe_prices").parent / "bars").exists())   # the collector's 3-year cache is untouched
        self.assertTrue(all(0.5 < s <= 0.6 for s in self.sleeps if s > 0))                           # the same polite spacing as the collector

    def test_resumable_and_a_final_answer_is_not_asked_again(self):
        part = self.run_it(max_names=2)
        self.assertEqual((part["status"], part["requested"], part["remaining"]), ("PARTIAL", 2, 4))
        self.urls.clear()
        done = self.run_it()
        self.assertEqual((done["status"], done["requested"], len(self.urls)), ("OK", 4, 4))
        self.urls.clear()
        again = self.run_it()
        self.assertEqual((again["requested"], len(self.urls)), (0, 0))                              # nothing left, GONE (404) included
        self.urls.clear()
        deeper = self.run_it(years=12)
        self.assertEqual(deeper["requested"], 6)                                                    # another depth asks again

    def test_years_range_and_the_rights_gate(self):
        with self.assertRaises(ValueError):
            self.run_it(years=2)
        with self.assertRaises(ValueError):
            self.run_it(years=40)
        (self.root / "config" / "public-prices-provider-candidates.json").unlink()
        self.assertEqual(self.run_it()["status"], "SKIPPED_RIGHTS_GATE")
        self.assertEqual(self.urls, [])

    def test_the_collector_never_reads_the_research_cache(self):
        source = Path(offslot.__file__).read_text(encoding="utf-8")
        self.assertNotIn("universe_prices_research", source)
        self.assertNotIn("research_bars_dir", source)
        self.assertNotIn("run_research", source)

    def test_ten_years_of_bars_make_the_first_backtest_bucket_eligible_three_years_do_not(self):
        from test_v351_serenity_r5 import World, weekday_bars
        short, long_ = World(), World()
        for k in range(World.N):
            long_.bars[f"T{k}"] = weekday_bars(date(2016, 11, 28), date(2026, 11, 27), 0.6 if k % 2 == 0 else 0.0, k)
        bucket = lambda world: [r for r in world.rows()[0] if r["q"] == "2023-12-31" and r["cik"] < 2000]  # noqa: E731
        self.assertTrue(bucket(short) and not any(r["elig"] for r in bucket(short)))                # the 3-year window has no 20 bars yet at the filings of the first bucket
        self.assertTrue(bucket(long_) and all(r["elig"] for r in bucket(long_)))

    def test_the_r5_backtest_prefers_the_research_bars_and_dates_the_run_by_them(self):
        from test_v351_serenity_r5 import World
        import pit_store
        world = World()
        root, pit_dir, out = self.root, Path(self.tmp.name) / "sec_pit", Path(self.tmp.name) / "r5.json"
        coll = offslot.cache_path(root, "universe_prices").parent / "bars"
        coll.mkdir(parents=True)
        for t, b in world.bars.items():
            (coll / f"{t}.json").write_text(json.dumps(b), encoding="utf-8")
        for rec in world.records.values():
            pit_store.write(pit_dir, rec)
        payload = {"universe": {"asof": "2026-11-28", "receipt": {"n_total": 48}, "members": world.members}, "names": world.names, "terms": world.terms, "settle": {"members": 40, "complete": True}}
        offslot.write_stamped_cache(root, "universe_prices", payload, now=datetime.now(timezone.utc) - timedelta(hours=1))
        cmd = ["--root", str(root), "--pit-dir", str(pit_dir), "--run-on", "2026-11-28", "--receipt", str(out)]
        self.assertEqual(bt5.main(cmd), 0)
        plain = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(plain["inputs"]["bars_source"], {"research_dir_present": False, "research": 0, "collector": 50})
        rdir = up.research_bars_dir(root)
        rdir.mkdir(parents=True)
        for t in ("T0", "QQQ", "SOXX"):                                                              # a research snapshot ended a week earlier, with ten years of bars
            long_bars = [[up.day_int(d), 20.0, 20.0, 1_000_000] for d in weekdays(date(2016, 1, 4), date(2026, 11, 20))]
            (rdir / f"{t}.json").write_text(json.dumps(long_bars), encoding="utf-8")
        self.assertEqual(bt5.main(cmd), 0)
        research = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(research["inputs"]["bars_source"], {"research_dir_present": True, "research": 3, "collector": 47})
        self.assertEqual(research["last_price_date"], "2026-11-20")


if __name__ == "__main__":
    unittest.main()
