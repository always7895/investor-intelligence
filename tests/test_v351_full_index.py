"""v3.5.1-r F6: EDGAR quarterly full-index (parse, 12 quarters, cache) and the historical (backtest-only) CIKs in the sec_companyfacts queue. Fixture fetch only, no network."""
from __future__ import annotations

import gzip
import json
import sys
import tempfile
import unittest
import urllib.error
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import pit_store  # noqa: E402
import sec_full_index as sfi  # noqa: E402
import v345_collect as offslot  # noqa: E402

TODAY = date(2026, 11, 28)
NOW = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)
IDX = "\n".join([
    "Form Type   Company Name                          CIK         Date Filed  File Name",
    "-" * 100,
    "10-K        ALPHA HOLDINGS INC                    1111        2026-02-20  edgar/data/1111/0001-26-000001.txt",
    "10-Q        ALPHA HOLDINGS INC                    1111        2026-05-08  edgar/data/1111/0001-26-000002.txt",
    "10-K        BETA  CORP  /DE/                      2222        2026-02-21  edgar/data/2222/0002-26-000001.txt",
    "20-F        GAMMA PLC                             3333        2026-03-30  edgar/data/3333/0003-26-000001.txt",
    "8-K         DELTA INC                             4444        2026-02-21  edgar/data/4444/0004-26-000001.txt",
    "10-K/A      EPSILON INC                           5555        2026-02-22  edgar/data/5555/0005-26-000001.txt",
    "SC 13G      ZETA INC                              6666        2026-02-22  edgar/data/6666/0006-26-000001.txt",
    "10-Q        BROKEN LINE CIK                       abc         2026-02-22  edgar/data/7/0007-26-000001.txt",
])


class ParseTests(unittest.TestCase):
    def test_parse_keeps_the_four_filing_families_latest_filing_per_cik_gz_or_plain(self):
        want = {1111: ["2026-05-08", "10-Q", "ALPHA HOLDINGS INC"], 2222: ["2026-02-21", "10-K", "BETA  CORP  /DE/"], 3333: ["2026-03-30", "20-F", "GAMMA PLC"]}
        self.assertEqual(sfi.parse(gzip.compress(IDX.encode())), want)
        self.assertEqual(sfi.parse(IDX.encode()), want)                                       # 8-K, 10-K/A, SC 13G and a broken CIK are not in it
        self.assertEqual(sfi.parse(b""), {})

    def test_the_window_is_the_running_quarter_and_the_eleven_before_it(self):
        q = sfi.quarters(TODAY)
        self.assertEqual((q[0], q[1], q[-1], len(q)), ((2026, 4), (2026, 3), (2024, 1), 12))
        self.assertEqual(sfi.quarters(date(2026, 2, 1))[:2], [(2026, 1), (2025, 4)])
        self.assertEqual(sfi.quarter_end(2026, 2), date(2026, 6, 30))


class RefreshTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name) / "fullindex"
        self.urls: list[str] = []

    def fetch(self, url):
        self.urls.append(url)
        if "/2024/QTR2/" in url:
            raise urllib.error.URLError("down")
        return gzip.compress(IDX.encode())

    def test_each_quarter_is_fetched_once_the_running_one_daily_and_a_failure_does_not_stop_the_rest(self):
        first = sfi.refresh(self.dir, TODAY, NOW, self.fetch)
        self.assertEqual((first["fetched"], first["failed"], first["cached"]), (11, 1, 11))
        self.assertEqual(len(self.urls), 12)
        self.assertTrue(self.urls[0].endswith("/2026/QTR4/form.gz") and self.urls[-1].endswith("/2024/QTR1/form.gz"))
        self.urls.clear()
        again = sfi.refresh(self.dir, TODAY, NOW + timedelta(hours=1), self.fetch)
        self.assertEqual(self.urls, [".../2024/QTR2/form.gz".replace("...", "https://www.sec.gov/Archives/edgar/full-index")])   # only the failed one is asked again
        self.assertEqual(again["fetched"], 0)
        self.urls.clear()
        sfi.refresh(self.dir, date(2026, 11, 29), NOW + timedelta(days=1), self.fetch)               # a day later: the running quarter again, the settled ones never
        self.assertEqual([u.split("full-index/")[1] for u in self.urls], ["2026/QTR4/form.gz", "2024/QTR2/form.gz"])

    def test_a_quarter_file_fetched_before_the_quarter_closed_is_fetched_again(self):
        sfi.refresh(self.dir, TODAY, NOW, lambda url: gzip.compress(IDX.encode()) if "2024/QTR2" not in url else b"")
        stamp = lambda name, at: (self.dir / name).write_text(json.dumps({**json.loads((self.dir / name).read_text(encoding="utf-8")), "fetched": at}), encoding="utf-8")  # noqa: E731
        stamp("2025Q2.json", "2025-06-20T10:00:00Z")      # fetched mid-quarter, then the job did not run for weeks
        stamp("2025Q3.json", "2025-10-02T10:00:00Z")      # fetched on the second day after the close: complete
        stamp("2025Q1.json", "2025-04-01T10:00:00Z")      # the day after the close is not enough (late-day filings)
        self.urls.clear()
        sfi.refresh(self.dir, TODAY, NOW + timedelta(hours=1), lambda url: (self.urls.append(url), gzip.compress(IDX.encode()))[1])
        asked = sorted(u.split("full-index/")[1].split("/form")[0] for u in self.urls)
        self.assertEqual(asked, ["2025/QTR1", "2025/QTR2"])

    def test_load_cached_merges_the_quarters_latest_filing_wins(self):
        sfi.refresh(self.dir, TODAY, NOW, lambda url: gzip.compress(IDX.encode()) if "2024/QTR2" not in url else b"")
        old = json.loads((self.dir / "2024Q1.json").read_text(encoding="utf-8"))
        old["filers"]["9999"] = ["2024-02-01", "10-K", "OLD CO"]
        (self.dir / "2024Q1.json").write_text(json.dumps(old), encoding="utf-8")
        got = sfi.load_cached(self.dir, TODAY)
        self.assertEqual(got[1111], {"lf": "2026-05-08", "form": "10-Q", "name": "ALPHA HOLDINGS INC"})
        self.assertEqual(got[9999]["lf"], "2024-02-01")
        self.assertEqual(sorted(got), [1111, 2222, 3333, 9999])
        self.assertEqual(sfi.load_cached(self.dir / "nowhere", TODAY), {})


class HistoricalInTheCompanyfactsQueueTests(unittest.TestCase):
    TICKERS = {"0": {"cik_str": 1001, "ticker": "AAA", "title": "A"}, "1": {"cik_str": 1002, "ticker": "BBB", "title": "B"}}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.root = base / "V213Runtime"
        self.root.mkdir()
        self.cache = base / "Cache" / "sec_companyfacts"
        self.cache.mkdir(parents=True)
        fi = offslot.cache_path(self.root, "universe_prices").parent / "fullindex"
        fi.mkdir(parents=True)
        (fi / "2026Q3.json").write_text(json.dumps({"fetched": "x", "filers": {"1001": ["2026-08-01", "10-Q", "A"], "5001": ["2026-02-01", "10-K", "OLD ONE"], "5002": ["2026-09-01", "10-Q", "OLD TWO"],
                                                                                "5003": ["2026-07-01", "10-K", "NO XBRL"]}}), encoding="utf-8")
        self.seen: list[int] = []

    def fetch(self, url):
        if url == offslot.SEC_TICKERS_URL:
            return json.dumps(self.TICKERS).encode()
        cik = int(url.rsplit("CIK", 1)[1][:10])
        self.seen.append(cik)
        if cik == 5003:
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        return json.dumps({"cik": cik, "facts": {"us-gaap": {}}}).encode()

    def run_job(self, **kw):
        limiter = offslot.SecRateLimiter(max_rps=8.0, clock_fn=lambda: 0.0, sleep_fn=lambda s: None)
        return offslot.collect_sec_companyfacts(self.root, NOW, fetch=self.fetch, limiter=limiter, cache_dir=self.cache, batch_size=10, **kw)

    def test_current_ticker_ciks_first_then_historical_ones_newest_filing_first_and_a_404_is_an_empty_record(self):
        res = self.run_job()
        self.assertEqual(self.seen, [1001, 1002, 5002, 5003, 5001])                          # 1001 is current (its index row is not a new CIK), then by last filing
        self.assertEqual((res["universe_count"], res["fetched"], res["failed"]), (5, 4, 0))
        store = self.cache.parent / "sec_pit"
        self.assertEqual(sorted(pit_store.listing(store)), [1001, 1002, 5001, 5002, 5003])
        self.assertEqual(pit_store.read(store, 5003)["i"], [])                               # no companyfacts: an empty record, not retried every hour
        self.seen.clear()
        self.run_job()
        self.assertEqual(self.seen, [])

    def test_a_historical_cik_keeps_only_its_record_not_the_bulk_file_and_a_404_counts_toward_the_batch(self):
        res = self.run_job()
        resident = sorted(int(p.name[3:13]) for p in (self.cache / "ciks").glob("CIK*.json"))
        self.assertEqual(resident, [1001, 1002])                                              # the two current-ticker files stay; 5001 and 5002 left no bulk file
        manifest = offslot.load_fresh_cache(self.root, "sec_companyfacts", NOW)["payload"]
        self.assertEqual(sorted(manifest["ciks"]), ["0000001001", "0000001002"])              # the bulk-cache manifest knows only the current names
        self.assertEqual(res["cached_count"], 2)
        for cik in (5001, 5002):
            self.assertIsNotNone(pit_store.read(self.cache.parent / "sec_pit", cik))
        self.seen.clear()
        self.run_job()
        self.assertEqual(self.seen, [])                                                       # the rotating pass does not refetch the historical CIKs
        offslot.cache_path(self.root, "sec_companyfacts").unlink()                           # a new batch: three requests allowed, the 404 is one of them
        import shutil
        shutil.rmtree(self.cache.parent / "sec_pit")
        self.seen.clear()
        self.run_job_batch(3)
        self.assertEqual(self.seen, [1001, 1002, 5002])

    def run_job_batch(self, n):
        limiter = offslot.SecRateLimiter(max_rps=8.0, clock_fn=lambda: 0.0, sleep_fn=lambda s: None)
        return offslot.collect_sec_companyfacts(self.root, NOW, fetch=self.fetch, limiter=limiter, cache_dir=self.cache, batch_size=n)

    def test_the_404_cik_is_one_of_the_requests_of_the_batch(self):
        self.TICKERS = {"0": {"cik_str": 1001, "ticker": "NOXB", "title": "NOX"}, "1": {"cik_str": 1002, "ticker": "BBB", "title": "B"}, "2": {"cik_str": 1003, "ticker": "CCC", "title": "C"}}
        fetch = self.fetch
        self.fetch = lambda url: (_ for _ in ()).throw(urllib.error.HTTPError(url, 404, "nf", {}, None)) if url.endswith("CIK0000001001.json") else fetch(url)
        res = self.run_job_batch(2)
        self.assertEqual(self.seen, [1002])                                                   # 1001 answered 404 (not recorded as seen), 1002 fetched: two requests, batch full
        self.assertEqual((res["fetched"], res["failed"]), (1, 0))


if __name__ == "__main__":
    unittest.main()
