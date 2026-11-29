"""v3.5.1-r U4: the universe_prices collector job (resume, rate limit, daily increment, deadline, rights gate, registration). Fixture fetch only, no network."""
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
        self.cache = base / "Cache" / "sec_companyfacts"
        (self.cache / "ciks").mkdir(parents=True)
        for cik in (1, 2, 3, 4):
            rows = [{"end": "2025-12-31", "val": 1, "form": "10-K", "filed": "2026-02-20"}]
            (self.cache / "ciks" / f"CIK{cik:010d}.json").write_text(json.dumps({"cik": cik, "facts": {"us-gaap": {"Revenues": {"units": {"USD": rows}}}}}), encoding="utf-8")
        self.yahoo: list[str] = []
        self.sec: list[str] = []
        self.sleeps: list[float] = []

    def fetch(self, url):
        self.yahoo.append(url)
        symbol = unquote(url.split("/chart/")[1].split("?")[0])
        start, end = (datetime.fromtimestamp(int(parse_qs(urlparse(url).query)[k][0]), timezone.utc).date() for k in ("period1", "period2"))
        if symbol == "CCC":
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        last = date(2026, 6, 1) if symbol == "DDD" else TODAY
        price, volume = (0.5, 10 ** 7) if symbol == "BBB" else (20.0, 100_000)
        return chart([(d, price, volume) for d in weekdays(max(start, date(2025, 1, 1)), min(end, last))]), "application/json"

    def sec_fetch(self, url):
        self.sec.append(url)
        if url == offslot.SEC_TICKERS_EXCHANGE_URL:
            return self.EXCHANGE
        cik = int(url.rsplit("CIK", 1)[1].split(".")[0])
        forms = {3: [("25-NSE", "2026-05-01"), ("DEFM14A", "2026-03-01")], 4: [("15-12G", "2026-06-10")]}.get(cik, [])
        return json.dumps({"cik": cik, "filings": {"recent": {"form": [f for f, _ in forms], "filingDate": [d for _, d in forms], "items": [""] * len(forms)}}}).encode()

    def job(self, now=NOW, **kw):
        kw.setdefault("sleep_fn", self.sleeps.append)
        return offslot.collect_universe_prices(self.root, now, fetch=self.fetch, sec_fetch=self.sec_fetch, cache_dir=self.cache, **kw)

    def payload(self, now=NOW):
        return offslot.load_fresh_cache(self.root, "universe_prices", now)["payload"]

    def test_backfill_is_resumable_rate_limited_and_settles_every_member(self):
        part = self.job(max_names=2)
        self.assertEqual((part["status"], part["lines"], part["processed"], part["remaining"]), ("PARTIAL", 4, 2, 2))
        rate_sleeps = [s for s in self.sleeps if s > 0]
        self.assertTrue(rate_sleeps and all(0.5 < s <= 0.6 for s in rate_sleeps))                      # default polite spacing, 0.6 s
        self.assertEqual(self.payload()["universe"]["receipt"]["buckets"]["NOT_US_LISTED"], 1)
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
        self.assertEqual(self.job(now=NOW + timedelta(hours=3))["status"], "SKIPPED_FRESH")
        self.yahoo.clear()
        self.sec.clear()
        tomorrow = NOW + timedelta(days=1)
        res = self.job(now=tomorrow)
        self.assertEqual((res["processed"], res["terminal_lookups"]), (4, 0))
        starts = {u.split("/chart/")[1].split("?")[0]: datetime.fromtimestamp(int(parse_qs(urlparse(u).query)["period1"][0]), timezone.utc).date() for u in self.yahoo}
        self.assertEqual(starts["AAA"], date(2026, 11, 20))                                      # incremental, not 3y again
        self.assertEqual(starts["CCC"], date(2023, 11, 29))                                             # nothing stored: asks the full window again
        self.assertEqual(self.sec, [])
        self.assertEqual(self.payload(tomorrow)["settle"]["buckets"]["TERMINAL_MERGER"], 1)

    def test_deadline_and_budget_stop_the_run_and_the_gate_blocks_it(self):
        ticks = iter(range(0, 1000, 10))
        res = self.job(deadline=25.0, clock_fn=lambda: float(next(ticks)))
        self.assertLess(res["processed"], 4)
        self.assertEqual(res["status"], "PARTIAL")
        self.assertEqual(self.job(max_seconds=0.0)["processed"], 0)
        (self.root / "config" / "public-prices-provider-candidates.json").unlink()
        self.assertEqual(self.job()["status"], "SKIPPED_RIGHTS_GATE")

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


if __name__ == "__main__":
    unittest.main()
