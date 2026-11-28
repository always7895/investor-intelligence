"""v3.4.9 (9, 10, 12): the cohort's SEC filings read from submissions and filing documents: merger notes, shelf / 424B5 / ATM sales, order announcements.
Synthetic filers, no network. The job runs under the SEC limiter (<= 8 req/s), the shared deadline and the request cap, and never writes KV."""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import sec_filings_t12 as t12  # noqa: E402
import v345_collect as offslot  # noqa: E402
import v349_seal_blocks as blocks  # noqa: E402

NOW = datetime(2026, 11, 28, 3, 20, tzinfo=timezone.utc)
TODAY = NOW.date()


def recent(rows):
    """rows: (form, filed, accession, primary document[, items])."""
    return {"form": [r[0] for r in rows], "filingDate": [r[1] for r in rows], "accessionNumber": [r[2] for r in rows],
            "primaryDocument": [r[3] for r in rows], "items": [r[4] if len(r) > 4 else "" for r in rows]}


class MergerNotes(unittest.TestCase):
    def test_a_425_gives_a_note_with_its_date_and_filing_path_and_none_gives_nothing(self):
        rows = recent([("8-K", "2026-11-20", "0000000001-26-000001", "a.htm"), ("425", "2026-11-02", "0001193125-26-442758", "d163169d425.htm"),
                       ("DEFM14A", "2026-11-10", "0001193125-26-500000", "defm.htm"), ("S-4", "2026-08-01", "0001193125-26-000002", "old.htm")])
        self.assertEqual(t12.ma_filings(rows, 1633978, TODAY), [["DEFM14A", "2026-11-10", "1633978/000119312526500000/defm.htm"],
                                                             ["425", "2026-11-02", "1633978/000119312526442758/d163169d425.htm"]])   # newest first; the August S-4 is outside 30 days
        self.assertEqual(t12.ma_filings(recent([("8-K", "2026-11-20", "0000000001-26-000001", "a.htm")]), 1, TODAY), [])
        self.assertEqual(t12.company_record(recent([("10-Q", "2026-11-01", "0000000001-26-000003", "q.htm")]), 1, TODAY, None), {})   # nothing found: no key at all

    def test_a_bad_accession_is_skipped_and_a_directory_in_the_document_name_is_cut(self):
        rows = recent([("425", "2026-11-02", "123", "x.htm"), ("425", "2026-11-03", "0001193125-26-442758", "dir/x.htm"), ("SC TO-T", "2026-11-04", "0001193125-26-442759", "tender.htm")])
        self.assertEqual(t12.ma_filings(rows, 7, TODAY), [["SC TO-T", "2026-11-04", "7/000119312526442759/tender.htm"], ["425", "2026-11-03", "7/000119312526442758/x.htm"]])


def tickers_doc(names):
    return json.dumps({str(i): {"cik_str": cik, "ticker": t, "title": t} for i, (t, cik) in enumerate(names.items())}).encode()


class JobBase(unittest.TestCase):
    NAMES = {"MU": 723125, "LITE": 1633978, "NVDA": 1045810}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "runtime"
        (self.root / "config").mkdir(parents=True)
        self.cache = Path(self.tmp.name) / "Cache" / "sec_companyfacts"
        self.cache.mkdir(parents=True)
        (self.cache / "company_tickers.json").write_bytes(tickers_doc(self.NAMES))
        symbols = [*self.NAMES, "SIVE.ST"]
        (self.root / "config" / "bottleneck-layers-v3.json").write_text(
            json.dumps({"layers": [{"id": "x", "name_zh": "測試層", "capturers": [{"symbol": s} for s in symbols]}]}), encoding="utf-8")
        self.calls: list[str] = []
        self.sleeps: list[float] = []
        self.subs = {1633978: recent([("425", "2026-11-02", "0001193125-26-442758", "d163169d425.htm")]), 723125: recent([]), 1045810: recent([])}

    def fetch(self, fail=()):
        def go(url):
            self.calls.append(url)
            if "/submissions/" in url:
                cik = int(url.rsplit("CIK", 1)[1][:10])
                if cik in fail:
                    raise OSError("HTTP 500")
                return json.dumps({"cik": cik, "filings": {"recent": self.subs[cik]}}).encode()
            raise AssertionError(url)
        return go

    def run_job(self, now=NOW, **kw):
        limiter = offslot.SecRateLimiter(max_rps=8.0, clock_fn=lambda: sum(self.sleeps), sleep_fn=self.sleeps.append)
        return offslot.collect_sec_filings(self.root, now, fetch=kw.pop("fetch", None) or self.fetch(), limiter=limiter, cache_dir=self.cache, **kw)

    def payload(self, now=NOW):
        return offslot.load_fresh_cache(self.root, "sec_filings", now)["payload"]


class Job(JobBase):
    def test_the_job_reads_each_us_name_once_under_the_limiter_and_keeps_only_found_facts(self):
        res = self.run_job()
        self.assertEqual((res["status"], res["requests"], res["names"]), ("OK", 3, 3))        # SIVE.ST (non-US) is not read
        self.assertTrue(all("/submissions/" in c for c in self.calls))
        self.assertGreaterEqual(sum(self.sleeps), 2 / 8.0 - 1e-9)                               # never faster than 8 requests a second
        recs = self.payload()["records"]
        self.assertEqual(recs["LITE"]["ma"], [["425", "2026-11-02", "1633978/000119312526442758/d163169d425.htm"]])
        self.assertNotIn("ma", recs["MU"])
        self.assertTrue(self.payload()["complete"])
        self.assertEqual(self.run_job()["status"], "SKIPPED_FRESH")

    def test_a_failure_keeps_the_last_good_record_and_three_failures_mark_it(self):
        self.run_job()
        t = NOW + timedelta(days=1)
        res = self.run_job(t, fetch=self.fetch(fail=(1633978,)))
        self.assertEqual((res["status"], res["failed"]), ("PARTIAL", 1))
        self.assertEqual(self.payload(t)["records"]["LITE"]["ma"][0][0], "425")              # the last good record stays, counted as one failure
        self.assertEqual(self.payload(t)["records"]["LITE"]["f"], 1)
        for _ in range(2):
            t += timedelta(days=1)
            self.run_job(t, fetch=self.fetch(fail=(1633978,)))
        self.assertEqual(self.payload(t)["records"]["LITE"], {"st": "FETCH_FAILED", "f": 3})

    def test_a_deadline_stops_the_run_partial_and_too_little_time_skips_it(self):
        ticks = iter(range(0, 10000, 100))
        res = self.run_job(deadline=250.0, clock_fn=lambda: float(next(ticks)))              # the third name starts after the deadline
        self.assertEqual(res["status"], "PARTIAL")
        self.assertEqual(len(self.calls), 2)
        self.assertFalse(self.payload()["complete"])
        skipped = offslot.collect_sec_filings(self.root, NOW, fetch=self.fetch(), cache_dir=self.cache, force=True, deadline=10.0, clock_fn=lambda: 0.0)
        self.assertEqual(skipped["status"], "SKIPPED_DEADLINE")

    def test_the_job_is_in_the_collector_order_before_the_long_universe_job(self):
        self.assertIn("sec_filings", offslot.COLLECTOR_ORDER)
        self.assertLess(offslot.COLLECTOR_ORDER.index("sec_filings"), offslot.COLLECTOR_ORDER.index("sec_universe"))


class Seal(JobBase):
    def test_the_ma_key_comes_from_the_fresh_cache_only(self):
        self.run_job()
        got = blocks.deep_cards(self.root, NOW, ["LITE", "MU"])
        self.assertEqual(got["LITE"]["ma"], [["425", "2026-11-02", "1633978/000119312526442758/d163169d425.htm"]])
        self.assertEqual(set(got["MU"]), {"ly"})                                              # no merger form: no 併購 key
        self.assertNotIn("ma", blocks.deep_cards(self.root, NOW + timedelta(days=5), ["LITE"]).get("LITE", {}))   # a cache older than 72 h is not sealed


if __name__ == "__main__":
    unittest.main()
