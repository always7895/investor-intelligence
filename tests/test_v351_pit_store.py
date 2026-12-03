"""v3.5.1-r F5: the compact PIT store (first-filed values, window, concepts, round trip) and its write at fetch time in the sec_companyfacts job (order, resident files,
eviction). Fixture fetch only, no network."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import pit_store  # noqa: E402
import serenity_rules_r4 as r4  # noqa: E402
import v345_collect as offslot  # noqa: E402

TODAY = date(2026, 11, 28)
NOW = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)
ENDS = ["2024-12-31", "2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]


def row(end, val, filed=None, form="10-Q", days=89):
    start = (date.fromisoformat(end) - timedelta(days=days)).isoformat()
    return {"start": start, "end": end, "val": val, "filed": filed or (date.fromisoformat(end) + timedelta(days=35)).isoformat(), "form": form, "fp": "Q", "accn": "x"}


def facts(cik=1, revenue=(100, 100, 100, 100, 110, 120, 150, 400), extra=None):
    out = {"us-gaap": {"Revenues": {"units": {"USD": [row(e, v) for e, v in zip(ENDS, revenue)]}},
                       "Assets": {"units": {"USD": [{"end": e, "val": 1000, "filed": (date.fromisoformat(e) + timedelta(days=35)).isoformat(), "form": "10-Q"} for e in ENDS]}},
                       "SomethingElse": {"units": {"USD": [row(ENDS[-1], 5)]}}}}
    out["us-gaap"].update(extra or {})
    return {"cik": cik, "facts": out}


class CompactTests(unittest.TestCase):
    def test_first_filed_value_wins_and_only_the_concepts_in_the_window_are_kept(self):
        f = facts()
        restated = row(ENDS[-1], 999, filed="2027-01-15")                     # a later restatement of the last quarter
        f["facts"]["us-gaap"]["Revenues"]["units"]["USD"].append(restated)
        f["facts"]["us-gaap"]["Revenues"]["units"]["USD"].append(row("2015-03-31", 1, filed="2015-05-01"))   # far outside the 6-year window
        c = pit_store.compact_facts(f, TODAY)["facts"]
        rows = c["us-gaap"]["Revenues"]["units"]["USD"]
        self.assertEqual([r["val"] for r in rows if r["end"] == ENDS[-1]], [400])           # first filed, not 999
        self.assertEqual(min(r["end"] for r in rows), ENDS[0])
        self.assertNotIn("SomethingElse", c["us-gaap"])                                       # not a concept the rules or P1.1 read
        self.assertEqual(set(rows[0]), {"start", "end", "val", "filed", "form"})              # accn, fp and the rest are dropped
        self.assertNotIn("start", c["us-gaap"]["Assets"]["units"]["USD"][0])                  # an instant fact keeps no start

    def test_the_r4_screen_reads_the_compact_document_unchanged(self):
        f = facts()
        full = r4.evaluate(r4.features(f, 1, TODAY.isoformat()))
        compact = r4.evaluate(r4.features(pit_store.compact_facts(f, TODAY), 1, TODAY.isoformat()))
        self.assertEqual(compact["rules"], full["rules"])
        self.assertEqual(compact["rules"]["R01_REV_GROWTH_20"], "PASS")
        self.assertEqual(compact["capture_score"], full["capture_score"])

    def test_record_round_trip_listing_and_the_index_keeps_the_first_filing(self):
        f = facts()
        f["facts"]["us-gaap"]["Revenues"]["units"]["USD"].append(row("2012-03-31", 5, filed="2012-05-01"))
        rec = pit_store.record(f, 1, TODAY, 123)
        self.assertEqual(rec["i"][0], ["2012-05-01", "10-Q"])                                 # the first filing ever stays for PIT membership
        self.assertEqual(rec["r"]["R01_REV_GROWTH_20"], "PASS")
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / "sec_pit"
            size = pit_store.write(store, rec)
            self.assertGreater(size, 100)
            self.assertEqual(pit_store.read(store, 1), rec)
            self.assertEqual(sorted(pit_store.listing(store)), [1])
            self.assertEqual(pit_store.scan_all(store)["0000000001"]["r"], rec["r"])
            self.assertIsNone(pit_store.read(store, 2))
            (store / "CIK0000000003.json.gz").write_bytes(b"not gzip")
            self.assertIsNone(pit_store.read(store, 3))                                       # a damaged record reads as missing, never raises


class FetchTimeTests(unittest.TestCase):
    TICKERS = {str(i): {"cik_str": 1000 + i, "ticker": f"T{i}", "title": f"N{i}"} for i in range(6)}
    EXCHANGE = {"fields": ["cik", "name", "ticker", "exchange"], "data": [[1000 + i, f"N{i}", f"T{i}", "OTC" if i in (0, 1) else "Nasdaq"] for i in range(6)]}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.root = base / "V213Runtime"
        (self.root / "config").mkdir(parents=True)
        (self.root / "config" / "bottleneck-layers-v3.json").write_text(json.dumps({"layers": [{"capturers": [{"symbol": "T5"}]}]}), encoding="utf-8")   # cohort: CIK 1005
        self.cache = base / "Cache" / "sec_companyfacts"
        self.cache.mkdir(parents=True)
        (self.cache / "company_tickers_exchange.json").write_text(json.dumps(self.EXCHANGE), encoding="utf-8")
        self.store = base / "Cache" / "sec_pit"
        self.seen: list[int] = []
        self.limiter = offslot.SecRateLimiter(max_rps=8.0, clock_fn=lambda: 0.0, sleep_fn=lambda s: None)

    def fetch(self, url):
        if url == offslot.SEC_TICKERS_URL:
            return json.dumps(self.TICKERS).encode()
        cik = int(url.rsplit("CIK", 1)[1][:10])
        self.seen.append(cik - 1000)
        return json.dumps(facts(cik)).encode()

    def run_job(self, now=NOW, **kw):
        return offslot.collect_sec_companyfacts(self.root, now, fetch=self.fetch, limiter=self.limiter, cache_dir=self.cache, **kw)

    def test_a_record_is_written_per_fetched_file_cohort_first_then_us_listed_then_the_rest(self):
        res = self.run_job(batch_size=6)
        self.assertEqual(self.seen, [5, 2, 3, 4, 0, 1])                                       # cohort, then Nasdaq lines by CIK, then the OTC lines
        self.assertEqual((res["fetched"], res["pit_written"], res["pit_failed"]), (6, 6, 0))
        self.assertEqual(sorted(pit_store.listing(self.store)), [1000 + i for i in range(6)])
        self.assertEqual(offslot.load_fresh_cache(self.root, "sec_companyfacts", NOW)["payload"]["pit"], {"written": 6, "failed": 0, "records": 6})   # R23-08: not 12

    def test_the_universe_keeps_a_cik_after_its_bulk_file_is_evicted(self):
        self.run_job(batch_size=6, cache_max_bytes=1)                                         # every bulk file is over the cap
        resident = {p.name for p in (self.cache / "ciks").glob("CIK*.json")}
        self.assertLess(len(resident), 6)
        self.assertEqual(len(pit_store.scan_all(self.store)), 6)                              # all six records stay

    def test_a_failing_record_or_store_never_fails_the_bulk_cache_job(self):
        from unittest import mock
        for exc in (KeyError("x"), RuntimeError("boom")):
            with mock.patch.object(pit_store, "record", side_effect=exc):
                res = self.run_job(batch_size=3)
            self.assertEqual((res["status"], res["fetched"], res["failed"], res["pit_failed"]), ("OK", 3, 0, 3))   # the files are cached, the records wait
            for f in (self.cache / "ciks").glob("CIK*.json"):
                f.unlink()
            offslot_cache = offslot.cache_path(self.root, "sec_companyfacts")
            offslot_cache.unlink()
        for exc in (KeyError("x"), RuntimeError("boom")):
            with mock.patch.object(pit_store, "listing", side_effect=exc):
                res = self.run_job(batch_size=2)
            self.assertEqual((res["status"], res["pit_error"], res["fetched"]), ("OK", type(exc).__name__, 2))     # without the store: the cohort first, then the old rotating cursor, as before F5
            offslot.cache_path(self.root, "sec_companyfacts").unlink()
            for f in (self.cache / "ciks").glob("CIK*.json"):
                f.unlink()

    def test_r24_05_a_historical_cik_whose_record_failed_keeps_its_file_and_is_not_refetched(self):
        from unittest import mock
        fullindex = offslot.cache_path(self.root, "universe_prices").parent / "fullindex"
        fullindex.mkdir(parents=True)
        (fullindex / "2026Q4.json").write_text(json.dumps({"fetched": "2026-11-28T00:00:00Z", "filers": {"4242": ["2026-02-20", "10-K", "Gone Corp"]}}), encoding="utf-8")
        bulk = self.cache / "ciks" / "CIK0000004242.json"
        with mock.patch.object(pit_store, "record", side_effect=RuntimeError("boom")):
            res = self.run_job(batch_size=7)
        self.assertEqual(res["pit_failed"], 7)
        self.assertTrue(bulk.is_file())                                                       # the only copy of the data is not deleted
        self.assertIn("0000004242", offslot.load_fresh_cache(self.root, "sec_companyfacts", NOW)["payload"]["empty"])
        self.seen.clear()
        res = self.run_job(now=NOW + timedelta(hours=1), batch_size=7)
        self.assertEqual(4242 - 1000 in self.seen, False)                                     # not refetched for a week ...
        self.assertIsNotNone(pit_store.read(self.store, 4242))                                # ... the record is built from the kept file, no request
        self.assertTrue(bulk.is_file())

    def test_second_run_fetches_nothing_new_a_week_old_record_is_refreshed_oldest_first_and_resident_files_cost_no_request(self):
        self.run_job(batch_size=6)
        self.seen.clear()
        self.assertEqual(self.run_job(now=NOW + timedelta(hours=1), batch_size=6)["fetched"], 0)   # records are fresh
        # age two records past a week and drop two bulk files so the refresh really needs a request
        import os
        for cik, age_days in ((1001, 20), (1003, 10)):
            p = pit_store.path(self.store, cik)
            os.utime(p, (NOW.timestamp() - age_days * 86400, NOW.timestamp() - age_days * 86400))
            (self.cache / "ciks" / f"CIK{cik:010d}.json").unlink(missing_ok=True)
        res = self.run_job(now=NOW + timedelta(days=3), batch_size=6)
        self.assertEqual(self.seen[:2], [1, 3])                                               # oldest record first
        self.assertEqual(res["fetched"], 2)
        # a resident, fresh file without a record gets its record built from the file, no request
        pit_store.path(self.store, 1002).unlink()
        self.seen.clear()
        res = self.run_job(now=NOW + timedelta(days=3, hours=1), batch_size=6)
        self.assertEqual((self.seen, res["pit_written"]), ([], 1))
        self.assertIsNotNone(pit_store.read(self.store, 1002))


if __name__ == "__main__":
    unittest.main()
