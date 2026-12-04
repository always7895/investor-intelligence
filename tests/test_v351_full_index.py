"""v3.5.1-r F6: EDGAR quarterly full-index and historical CIKs in sec_companyfacts queue (fixture fetch only)."""
from __future__ import annotations
import gzip, json, shutil, sys, tempfile, unittest, urllib.error
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]; sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "tests")]
import pit_store, sec_full_index as sfi, v345_collect as offslot  # noqa: E402
TODAY, NOW = date(2026, 11, 28), datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)
IDX = "\n".join(["Form Type   Company Name                          CIK         Date Filed  File Name", "-" * 100,
                 "10-K        ALPHA HOLDINGS INC                    1111        2026-02-20  edgar/data/1111/0001-26-000001.txt",
                 "10-Q        ALPHA HOLDINGS INC                    1111        2026-05-08  edgar/data/1111/0001-26-000002.txt",
                 "10-K        BETA  CORP  /DE/                      2222        2026-02-21  edgar/data/2222/0002-26-000001.txt",
                 "20-F        GAMMA PLC                             3333        2026-03-30  edgar/data/3333/0003-26-000001.txt",
                 "8-K         DELTA INC                             4444        2026-02-21  edgar/data/4444/0004-26-000001.txt",
                 "10-K/A      EPSILON INC                           5555        2026-02-22  edgar/data/5555/0005-26-000001.txt",
                 "SC 13G      ZETA INC                              6666        2026-02-22  edgar/data/6666/0006-26-000001.txt",
                 "10-Q        BROKEN LINE CIK                       abc         2026-02-22  edgar/data/7/0007-26-000001.txt"])

class ParseTests(unittest.TestCase):
    def test_parse_and_quarters(self):
        want = {1111: ["2026-05-08", "10-Q", "ALPHA HOLDINGS INC"], 2222: ["2026-02-21", "10-K", "BETA  CORP  /DE/"], 3333: ["2026-03-30", "20-F", "GAMMA PLC"]}
        q = sfi.quarters(TODAY)
        self.assertEqual((sfi.parse(gzip.compress(IDX.encode())), sfi.parse(IDX.encode()), sfi.parse(b"")), (want, want, {}))
        self.assertEqual((q[0], q[1], q[-1], len(q), sfi.quarters(date(2026, 2, 1))[:2], sfi.quarter_end(2026, 2)), ((2026, 4), (2026, 3), (2024, 1), 12, [(2026, 1), (2025, 4)], date(2026, 6, 30)))

class RefreshTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); self.dir, self.urls = Path(self.tmp.name) / "fullindex", []
    def fetch(self, url):
        self.urls.append(url)
        if "/2024/QTR2/" in url: raise urllib.error.URLError("down")
        return gzip.compress(IDX.encode())

    def test_refresh_settlement_and_load_cached(self):
        first = sfi.refresh(self.dir, TODAY, NOW, self.fetch)
        self.assertEqual((first["fetched"], first["failed"], first["cached"], len(self.urls)), (11, 1, 11, 12))
        self.assertTrue(self.urls[0].endswith("/2026/QTR4/form.gz") and self.urls[-1].endswith("/2024/QTR1/form.gz")); self.urls.clear()
        again = sfi.refresh(self.dir, TODAY, NOW + timedelta(hours=1), self.fetch)
        self.assertEqual((self.urls, again["fetched"]), (["https://www.sec.gov/Archives/edgar/full-index/2024/QTR2/form.gz"], 0)); self.urls.clear()
        sfi.refresh(self.dir, date(2026, 11, 29), NOW + timedelta(days=1), self.fetch)
        self.assertEqual([u.split("full-index/")[1] for u in self.urls], ["2026/QTR4/form.gz", "2024/QTR2/form.gz"])
        sfi.refresh(self.dir, TODAY, NOW, lambda u: gzip.compress(IDX.encode()) if "2024/QTR2" not in u else b"")
        for name, at in (("2025Q2.json", "2025-06-20T10:00:00Z"), ("2025Q3.json", "2025-10-02T10:00:00Z"), ("2025Q1.json", "2025-04-01T10:00:00Z")):
            (self.dir / name).write_text(json.dumps({**json.loads((self.dir / name).read_text(encoding="utf-8")), "fetched": at}), encoding="utf-8")
        self.urls.clear(); sfi.refresh(self.dir, TODAY, NOW + timedelta(hours=1), lambda u: (self.urls.append(u), gzip.compress(IDX.encode()))[1])
        self.assertEqual(sorted(u.split("full-index/")[1].split("/form")[0] for u in self.urls), ["2025/QTR1", "2025/QTR2"])
        old = json.loads((self.dir / "2024Q1.json").read_text(encoding="utf-8")); old["filers"]["9999"] = ["2024-02-01", "10-K", "OLD CO"]
        (self.dir / "2024Q1.json").write_text(json.dumps(old), encoding="utf-8"); got = sfi.load_cached(self.dir, TODAY)
        self.assertEqual((got[1111], got[9999]["lf"], sorted(got), sfi.load_cached(self.dir / "nowhere", TODAY)), ({"lf": "2026-05-08", "form": "10-Q", "name": "ALPHA HOLDINGS INC"}, "2024-02-01", [1111, 2222, 3333, 9999], {}))

class HistoricalInTheCompanyfactsQueueTests(unittest.TestCase):
    TICKERS = {"0": {"cik_str": 1001, "ticker": "AAA", "title": "A"}, "1": {"cik_str": 1002, "ticker": "BBB", "title": "B"}}
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); base = Path(self.tmp.name)
        self.root, self.cache, self.seen = base / "V213Runtime", base / "Cache" / "sec_companyfacts", []; self.root.mkdir(); self.cache.mkdir(parents=True)
        fi = offslot.cache_path(self.root, "universe_prices").parent / "fullindex"; fi.mkdir(parents=True)
        (fi / "2026Q3.json").write_text(json.dumps({"fetched": "x", "filers": {"1001": ["2026-08-01", "10-Q", "A"], "5001": ["2026-02-01", "10-K", "OLD ONE"], "5002": ["2026-09-01", "10-Q", "OLD TWO"], "5003": ["2026-07-01", "10-K", "NO XBRL"]}}), encoding="utf-8")
    def fetch(self, url):
        if url == offslot.SEC_TICKERS_URL: return json.dumps(self.TICKERS).encode()
        cik = int(url.rsplit("CIK", 1)[1][:10]); self.seen.append(cik)
        if cik == 5003: raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        return json.dumps({"cik": cik, "facts": {"us-gaap": {}}}).encode()
    def run_job_batch(self, n=10):
        return offslot.collect_sec_companyfacts(self.root, NOW, fetch=self.fetch, limiter=offslot.SecRateLimiter(max_rps=8.0, clock_fn=lambda: 0.0, sleep_fn=lambda s: None), cache_dir=self.cache, batch_size=n)

    def test_historical_queue_order_no_bulk_file_and_404_batch_budget(self):
        res = self.run_job_batch(); store = self.cache.parent / "sec_pit"
        self.assertEqual((self.seen, res["universe_count"], res["fetched"], res["failed"]), ([1001, 1002, 5002, 5003, 5001], 5, 4, 0))
        self.assertEqual((sorted(pit_store.listing(store)), pit_store.read(store, 5003)["i"]), ([1001, 1002, 5001, 5002, 5003], []))
        self.assertEqual(sorted(int(p.name[3:13]) for p in (self.cache / "ciks").glob("CIK*.json")), [1001, 1002])
        manifest = offslot.load_fresh_cache(self.root, "sec_companyfacts", NOW)["payload"]
        self.assertEqual((sorted(manifest["ciks"]), res["cached_count"]), (["0000001001", "0000001002"], 2))
        for cik in (5001, 5002): self.assertIsNotNone(pit_store.read(store, cik))
        self.seen.clear(); self.run_job_batch(); self.assertEqual(self.seen, [])
        offslot.cache_path(self.root, "sec_companyfacts").unlink(); shutil.rmtree(store); self.seen.clear(); self.run_job_batch(3); self.assertEqual(self.seen, [1001, 1002, 5002])

    def test_the_404_cik_is_one_of_the_requests_of_the_batch(self):
        self.TICKERS = {"0": {"cik_str": 1001, "ticker": "NOXB", "title": "NOX"}, "1": {"cik_str": 1002, "ticker": "BBB", "title": "B"}, "2": {"cik_str": 1003, "ticker": "CCC", "title": "C"}}
        fetch = self.fetch; self.fetch = lambda url: (_ for _ in ()).throw(urllib.error.HTTPError(url, 404, "nf", {}, None)) if url.endswith("CIK0000001001.json") else fetch(url)
        res = self.run_job_batch(2); self.assertEqual((self.seen, res["fetched"], res["failed"]), ([1002], 1, 0))

if __name__ == "__main__": unittest.main()
