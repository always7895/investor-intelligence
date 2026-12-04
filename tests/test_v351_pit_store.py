"""v3.5.1-r F5: compact PIT store and sec_companyfacts fetch-time writes (fixture fetch only)."""
from __future__ import annotations
import json, os, sys, tempfile, unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]; sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "tests")]
import pit_store, serenity_rules_r4 as r4, v345_collect as offslot  # noqa: E402
TODAY, NOW = date(2026, 11, 28), datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)
ENDS = ["2024-12-31", "2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]
row = lambda end, val, filed=None, form="10-Q", days=89: {"start": (date.fromisoformat(end) - timedelta(days=days)).isoformat(), "end": end, "val": val, "filed": filed or (date.fromisoformat(end) + timedelta(days=35)).isoformat(), "form": form, "fp": "Q", "accn": "x"}
def facts(cik=1, revenue=(100, 100, 100, 100, 110, 120, 150, 400)):
    return {"cik": cik, "facts": {"us-gaap": {"Revenues": {"units": {"USD": [row(e, v) for e, v in zip(ENDS, revenue)]}},
            "Assets": {"units": {"USD": [{"end": e, "val": 1000, "filed": (date.fromisoformat(e) + timedelta(days=35)).isoformat(), "form": "10-Q"} for e in ENDS]}}, "SomethingElse": {"units": {"USD": [row(ENDS[-1], 5)]}}}}}

class CompactTests(unittest.TestCase):
    def test_window_r4_and_record_round_trip(self):
        f = facts(); f["facts"]["us-gaap"]["Revenues"]["units"]["USD"] += [row(ENDS[-1], 999, filed="2027-01-15"), row("2015-03-31", 1, filed="2015-05-01")]
        c = pit_store.compact_facts(f, TODAY)["facts"]; rows = c["us-gaap"]["Revenues"]["units"]["USD"]
        self.assertEqual(([r["val"] for r in rows if r["end"] == ENDS[-1]], min(r["end"] for r in rows), set(rows[0])), ([400], ENDS[0], {"start", "end", "val", "filed", "form"}))
        self.assertNotIn("SomethingElse", c["us-gaap"]); self.assertNotIn("start", c["us-gaap"]["Assets"]["units"]["USD"][0])
        f2 = facts(); full = r4.evaluate(r4.features(f2, 1, TODAY.isoformat())); compact = r4.evaluate(r4.features(pit_store.compact_facts(f2, TODAY), 1, TODAY.isoformat()))
        self.assertEqual((compact["rules"], compact["rules"]["R01_REV_GROWTH_20"], compact["capture_score"]), (full["rules"], "PASS", full["capture_score"]))
        f2["facts"]["us-gaap"]["Revenues"]["units"]["USD"].append(row("2012-03-31", 5, filed="2012-05-01")); rec = pit_store.record(f2, 1, TODAY, 123)
        self.assertEqual((rec["i"][0], rec["r"]["R01_REV_GROWTH_20"]), (["2012-05-01", "10-Q"], "PASS"))
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / "sec_pit"; self.assertGreater(pit_store.write(store, rec), 100)
            self.assertEqual((pit_store.read(store, 1), sorted(pit_store.listing(store)), pit_store.scan_all(store)["0000000001"]["r"]), (rec, [1], rec["r"]))
            (store / "CIK0000000003.json.gz").write_bytes(b"not gzip"); self.assertIsNone(pit_store.read(store, 2)); self.assertIsNone(pit_store.read(store, 3))

class FetchTimeTests(unittest.TestCase):
    TICKERS = {str(i): {"cik_str": 1000 + i, "ticker": f"T{i}", "title": f"N{i}"} for i in range(6)}
    EXCHANGE = {"fields": ["cik", "name", "ticker", "exchange"], "data": [[1000 + i, f"N{i}", f"T{i}", "OTC" if i in (0, 1) else "Nasdaq"] for i in range(6)]}
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); base = Path(self.tmp.name)
        self.root, self.cache, self.store, self.seen = base / "V213Runtime", base / "Cache" / "sec_companyfacts", base / "Cache" / "sec_pit", []
        (self.root / "config").mkdir(parents=True); self.cache.mkdir(parents=True)
        (self.root / "config" / "bottleneck-layers-v3.json").write_text(json.dumps({"layers": [{"capturers": [{"symbol": "T5"}]}]}), encoding="utf-8")
        (self.cache / "company_tickers_exchange.json").write_text(json.dumps(self.EXCHANGE), encoding="utf-8")
        self.limiter = offslot.SecRateLimiter(max_rps=8.0, clock_fn=lambda: 0.0, sleep_fn=lambda s: None)
    def fetch(self, url):
        if url == offslot.SEC_TICKERS_URL: return json.dumps(self.TICKERS).encode()
        cik = int(url.rsplit("CIK", 1)[1][:10]); self.seen.append(cik - 1000); return json.dumps(facts(cik)).encode()
    def run_job(self, now=NOW, **kw): return offslot.collect_sec_companyfacts(self.root, now, fetch=self.fetch, limiter=self.limiter, cache_dir=self.cache, **kw)

    def test_order_eviction_and_refresh_oldest_first(self):
        res = self.run_job(batch_size=6)
        self.assertEqual((self.seen, res["fetched"], res["pit_written"], res["pit_failed"], sorted(pit_store.listing(self.store))), ([5, 2, 3, 4, 0, 1], 6, 6, 0, [1000 + i for i in range(6)]))
        self.assertEqual(offslot.load_fresh_cache(self.root, "sec_companyfacts", NOW)["payload"]["pit"], {"written": 6, "failed": 0, "records": 6}); self.seen.clear()
        self.assertEqual(self.run_job(now=NOW + timedelta(hours=1), batch_size=6)["fetched"], 0)
        for cik, age_days in ((1001, 20), (1003, 10)): os.utime(pit_store.path(self.store, cik), (NOW.timestamp() - age_days * 86400,) * 2); (self.cache / "ciks" / f"CIK{cik:010d}.json").unlink(missing_ok=True)
        res2 = self.run_job(now=NOW + timedelta(days=3), batch_size=6); self.assertEqual((self.seen[:2], res2["fetched"]), ([1, 3], 2))
        pit_store.path(self.store, 1002).unlink(); self.seen.clear(); res3 = self.run_job(now=NOW + timedelta(days=3, hours=1), batch_size=6)
        self.assertEqual((self.seen, res3["pit_written"]), ([], 1)); self.assertIsNotNone(pit_store.read(self.store, 1002))
        self.run_job(batch_size=6, cache_max_bytes=1); self.assertLess(len({p.name for p in (self.cache / "ciks").glob("CIK*.json")}), 6); self.assertEqual(len(pit_store.scan_all(self.store)), 6)

    def test_failing_record_or_store_and_r24_05(self):
        for fn, bs, key, exp in (("record", 3, "pit_failed", 3), ("listing", 2, "pit_error", "KeyError")):
            for exc in (KeyError("x"), RuntimeError("boom")):
                with mock.patch.object(pit_store, fn, side_effect=exc): res = self.run_job(batch_size=bs)
                self.assertEqual((res["status"], res["fetched"], res.get("failed", 0), res[key]), ("OK", bs, 0, type(exc).__name__ if fn == "listing" else exp))
                offslot.cache_path(self.root, "sec_companyfacts").unlink()
                for f in (self.cache / "ciks").glob("CIK*.json"): f.unlink()
        fi = offslot.cache_path(self.root, "universe_prices").parent / "fullindex"; fi.mkdir(parents=True)
        (fi / "2026Q4.json").write_text(json.dumps({"fetched": "2026-11-28T00:00:00Z", "filers": {"4242": ["2026-02-20", "10-K", "Gone Corp"]}}), encoding="utf-8")
        bulk = self.cache / "ciks" / "CIK0000004242.json"
        with mock.patch.object(pit_store, "record", side_effect=RuntimeError("boom")): res = self.run_job(batch_size=7)
        self.assertEqual(res["pit_failed"], 7); self.assertTrue(bulk.is_file()); self.assertIn("0000004242", offslot.load_fresh_cache(self.root, "sec_companyfacts", NOW)["payload"]["empty"])
        self.seen.clear(); self.run_job(now=NOW + timedelta(hours=1), batch_size=7); self.assertFalse(4242 - 1000 in self.seen); self.assertIsNotNone(pit_store.read(self.store, 4242)); self.assertTrue(bulk.is_file())

if __name__ == "__main__": unittest.main()
