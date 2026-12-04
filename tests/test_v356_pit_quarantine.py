"""v3.5.6: per-CIK failure record and quarantine of persistent non-retryable sec_companyfacts failures (offline)."""
from __future__ import annotations
import json, sys, tempfile, unittest, urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import v345_collect as c  # noqa: E402
T0, http = datetime(2026, 11, 30, 3, 20, tzinfo=timezone.utc), lambda code: urllib.error.HTTPError("https://x", code, "m", {}, None)

class QuarantineTests(unittest.TestCase):
    def test_reasons_state_cap_and_stall(self):
        self.assertEqual((c.fail_reason(http(410)), c.fail_reason(TimeoutError()), c.fail_reason(ValueError("SEC_PAYLOAD_TOO_LARGE"))), (("HTTP_410", False), ("TimeoutError", True), ("ValueError", False)))
        for code in (403, 429, 500, 503): self.assertTrue(c.fail_reason(http(code))[1], code)
        f = {}
        for d in range(3): c.fail_record(f, "1", "HTTP_410", False, T0 + timedelta(days=d))
        for _ in range(5): c.fail_record(f, "2", "HTTP_503", True, T0)
        c.fail_record(f, "3", "HTTP_410", False, T0); c.fail_record(f, "3", "ValueError", False, T0)
        self.assertEqual((c.fail_quarantined(f["1"]), f["1"]["count"], f["1"]["first"], c.fail_quarantined(f["2"]), f["3"]["count"]), (True, 3, T0.date().isoformat(), False, 1))
        f2 = {}
        for i in range(c.PIT_FAIL_CAP + 20): c.fail_record(f2, str(i), "HTTP_410" if i == 0 else "HTTP_503", i > 0, T0 + timedelta(seconds=i))
        self.assertEqual(len(f2), c.PIT_FAIL_CAP); self.assertIn("0", f2)
        s = c.stall_next(c.stall_next(None, T0, 3, 10, False), T0, 3, 10, False)
        self.assertEqual((c.stall_next(s, T0, 3, 10, False)["failed_streak"], c.stall_next(s, T0, 0, 10, False)["failed_streak"]), (3, 0))

class EndToEnd(unittest.TestCase):
    N = 30
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); base = Path(tmp.name)
        self.root, self.cache = base / "V213Runtime", base / "Cache" / "sec_companyfacts"; (self.root / "config").mkdir(parents=True); self.cache.mkdir(parents=True)
        self.tickers, self.mode, self.fetched = json.dumps({str(i): {"cik_str": 1000 + i, "ticker": f"T{i}", "title": f"N{i}"} for i in range(self.N)}).encode(), {}, []
    def fetch(self, url):
        if url == c.SEC_TICKERS_URL: return self.tickers
        cik = int(url.rsplit("CIK", 1)[1][:10]); self.fetched.append(cik); mode = self.mode.get(cik - 1000, self.mode.get("*"))
        if mode == "html": return b"<html>maintenance</html>"
        if mode == "503": raise urllib.error.HTTPError(url, 503, "busy", {}, None)
        return json.dumps({"cik": cik, "facts": {}}).encode()
    def run_day(self, day):
        now = T0 + timedelta(days=day); self.fetched.clear()
        res = c.collect_sec_companyfacts(self.root, now, fetch=self.fetch, limiter=c.SecRateLimiter(max_rps=8.0, clock_fn=lambda: 0.0, sleep_fn=lambda s: None), cache_dir=self.cache)
        return res, c.load_fresh_cache(self.root, "sec_companyfacts", now)["payload"], c.stale_lines(self.root, now)

    def test_mass_failure_quarantine_and_503(self):
        self.mode["*"] = "html"
        for day in range(4): res, payload, stale = self.run_day(day)
        self.assertEqual((res["failed"], payload["stall"]["failed_streak"], payload["fails"], payload["quarantined"]), (self.N, 4, {}, 0)); self.assertTrue(any("failed > 0" in x for x in stale), stale)
        self.mode.clear(); self.mode[3] = "html"; self.setUp(); self.mode[3] = "html"
        for day in range(3): res, payload, stale = self.run_day(day); self.assertEqual(payload["fails"]["0000001003"]["count"], day + 1)
        self.assertEqual((res["failed"], res["quarantined"], payload["stall"]["failed_streak"], stale, payload["quarantined_uncovered"]), (0, 1, 0, [], 1))
        res, payload, stale = self.run_day(4); self.assertNotIn(1003, self.fetched); self.assertEqual((res["quarantined"], stale), (1, []))
        res, payload, stale = self.run_day(10); self.assertEqual((self.fetched.count(1003), res["failed"], res["quarantined"], stale), (1, 0, 1, []))
        del self.mode[3]; res, payload, stale = self.run_day(18); self.assertEqual((res["quarantined"], payload["fails"], stale), (0, {}, []))
        self.setUp(); self.mode[3] = "503"
        for day in range(3): res, payload, stale = self.run_day(day)
        self.assertEqual((res["failed"], res["quarantined"], payload["stall"]["failed_streak"]), (1, 0, 3)); self.assertTrue(any("failed > 0" in x for x in stale), stale)

class StaleCoverage(unittest.TestCase):
    def test_quarantined_with_a_record_is_not_counted_twice(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, stall = Path(tmp), {"failed_streak": 0, "records": 9, "records_since": c._iso(T0 - timedelta(hours=7))}
            for uncovered, lines in ((0, 1), (1, 0)):
                c.write_stamped_cache(root, "sec_companyfacts", {"universe_count": 10, "stall": stall, "quarantined": 1, "quarantined_uncovered": uncovered}, now=T0)
                self.assertEqual(len(c.stale_lines(root, T0)), lines)

if __name__ == "__main__": unittest.main()
