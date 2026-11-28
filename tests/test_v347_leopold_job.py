"""v3.4.7 N03: the off-slot collector job that writes the T10 cache the seal's l13f block reads: daily skip-if-fresh, deadline, SEC lock, limiter,
failure keeps the previous file, idempotent. Fixture fetch only; no network."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import leopold_13f_t10 as t10  # noqa: E402
import v345_collect as offslot  # noqa: E402
import v345_sec_lock as sec_lock  # noqa: E402
import v347_seal_blocks as blocks  # noqa: E402
from test_leopold_positions import ACC_Q1, ACC_Q2, INDEX, SNDK_CUSIP, cover, info_table, make_fetch  # noqa: E402

NOW = datetime(2026, 11, 28, 12, 0, 0, tzinfo=timezone.utc)   # outside every slot window
ACC_Q3 = "0000000001-26-000003"
FILINGS = [("13F-HR", ACC_Q3, "2026-11-16", "2026-09-30"), ("13F-HR", ACC_Q2, "2026-08-14", "2026-06-30"), ("13F-HR", ACC_Q1, "2026-05-18", "2026-03-31")]
ROWS = [("SANDISK CORP", SNDK_CUSIP, 6000000, 100, "SH", None), ("MICRON TECHNOLOGY INC", "595112103", 4000000, 50, "SH", None)]   # reconciles with cover(2, 10000000)
TABLES = dict.fromkeys((ACC_Q3, ACC_Q2, ACC_Q1), info_table(ROWS))
COVERS = dict.fromkeys(TABLES, cover(2, 10000000))


class LeopoldJobTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "V213Runtime"
        self.root.mkdir()
        self.target = self.root / "data" / "cache" / "leopold_13f_t10_latest.json"
        patcher = mock.patch.object(t10, "ticker_index", return_value=INDEX)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.calls: list[str] = []
        base = make_fetch(FILINGS, TABLES, primary=COVERS)   # the 7 panel filers are not served: each is named UNAVAILABLE, the fund's own lead stays COMPLETE

        def fetch(url: str) -> bytes:
            self.calls.append(url)
            return base(url)
        self.fetch = fetch

    def run_job(self, **kw):
        return offslot.collect_leopold_13f(self.root, kw.pop("now", NOW), fetch=kw.pop("fetch", self.fetch), sleep_fn=lambda s: None, **kw)

    def test_the_job_writes_the_cache_the_seal_block_reads(self):
        self.assertIsNone(blocks.l13f_block(self.root, NOW))   # nothing yet: the block is absent
        result = self.run_job()
        self.assertEqual((result["status"], result["period"]), ("OK", "2026-09-30"))
        self.assertEqual(blocks.extras(self.root, NOW)["l13f"]["period"], "2026-09-30")   # the seal's own default path finds it
        self.assertEqual(json.loads(self.target.read_bytes())["extras_status"]["history"], "OK")

    def test_fresh_cache_is_skipped_and_force_rewrites_the_same_bytes(self):
        self.run_job()
        first, requests = self.target.read_bytes(), len(self.calls)
        self.assertEqual(self.run_job(now=NOW.replace(hour=15))["status"], "SKIPPED_FRESH")
        self.assertEqual(len(self.calls), requests)   # zero SEC requests
        self.run_job(force=True)
        self.assertEqual(self.target.read_bytes(), first)   # idempotent
        self.assertEqual(self.run_job(now=NOW.replace(day=29, hour=12))["status"], "OK")   # older than the 20 h refresh: runs again

    def test_deadline_lock_and_request_cap(self):
        self.assertEqual(self.run_job(deadline=100.0, clock_fn=lambda: 0.0)["status"], "SKIPPED_DEADLINE")   # under 300 s left: not started
        self.assertEqual(self.calls, [])
        with sec_lock.sec_fair_access(self.root), mock.patch.object(offslot, "SEC_LOCK_WAIT_SECONDS", 0.0):
            self.assertEqual(self.run_job()["status"], "SKIPPED_SEC_BUSY")
        self.assertFalse(self.target.exists())
        with mock.patch.object(offslot, "LEOPOLD_13F_MAX_REQUESTS", 3):
            self.assertEqual(self.run_job()["status"], "FAILED_SOURCE")   # budget exhausted inside the fund build: nothing written
        self.assertFalse(self.target.exists())

    def test_a_failed_run_keeps_the_previous_file(self):
        self.run_job()
        before = self.target.read_bytes()

        def down(url: str) -> bytes:
            raise OSError("outage")
        result = self.run_job(fetch=down, force=True)
        self.assertEqual((result["status"], result["error"]), ("FAILED_SOURCE", "OSError"))
        self.assertEqual(self.target.read_bytes(), before)

    def test_limiter_spaces_requests_and_the_job_is_registered(self):
        sleeps: list[float] = []
        offslot.collect_leopold_13f(self.root, NOW, fetch=self.fetch, sleep_fn=sleeps.append, max_rps=4.0)
        self.assertTrue(sleeps and all(s <= 0.25 for s in sleeps))   # min interval 1/4 s between SEC requests
        self.assertIn("leopold_13f", offslot.COLLECTOR_ORDER)
        with mock.patch.object(offslot, "collect_leopold_13f", return_value={"collector": "leopold_13f", "status": "OK"}) as job:
            self.assertEqual(offslot.run_all(self.root, collectors=("leopold_13f",), now=NOW)["results"], [{"collector": "leopold_13f", "status": "OK"}])
        job.assert_called_once()   # run_all dispatches it (rights gate: SEC only, no catalog claim)
        self.assertTrue(offslot.offline_fresh(self.root, "leopold_13f", NOW))
        self.assertFalse(offslot.offline_fresh(self.root, "leopold_13f", NOW.replace(month=12, day=20)))   # past the 96 h max age


    def test_any_exception_before_or_inside_the_build_is_a_named_failure(self):
        import http.client
        with mock.patch.object(t10, "load_panel", side_effect=IndexError("x")):
            self.assertEqual(self.run_job(fetch=None, force=True)["error"], "IndexError")   # panel load is inside the try
        with mock.patch.object(t10, "sec_fetcher", side_effect=http.client.IncompleteRead(b"")):
            self.assertEqual(self.run_job(fetch=None, force=True)["status"], "FAILED_SOURCE")

    def test_failed_or_partial_run_backs_off_six_hours(self):
        def down(url: str) -> bytes:
            raise OSError("outage")
        self.assertEqual(self.run_job(fetch=down)["status"], "FAILED_SOURCE")
        requests = len(self.calls)
        self.assertEqual(self.run_job(now=NOW.replace(hour=17), fetch=self.fetch)["status"], "SKIPPED_BACKOFF")   # 5 h later
        self.assertEqual(len(self.calls), requests)
        self.assertEqual(self.run_job(now=NOW.replace(hour=18, minute=1))["status"], "OK")   # past 6 h: runs, and clears the stamp
        self.assertFalse(self.target.with_name("leopold_13f_t10_attempt.json").exists())

    def test_the_fetcher_does_not_sleep_inside_the_sec_lock(self):
        with mock.patch.object(t10, "sec_fetcher", return_value=self.fetch) as made, mock.patch.object(t10.time, "sleep") as nap:
            self.run_job(fetch=None)
        self.assertEqual(made.call_args.kwargs["pace"], 0.0)
        nap.assert_not_called()
        fake = mock.MagicMock()
        fake.open.return_value.__enter__.return_value.read.return_value = b"{}"
        with mock.patch.dict("os.environ", {"SEC_CONTACT_EMAIL": "no-reply@invalid.example"}),                 mock.patch.object(t10.urllib.request, "build_opener", return_value=fake), mock.patch.object(t10.time, "sleep") as nap:
            t10.sec_fetcher(pace=0.0)(t10.SUBMISSIONS)
            nap.assert_called_once_with(0.0)


if __name__ == "__main__":
    unittest.main()
