"""v3.4.6 R1 F2/F3 + Carbon C5: the T04a revenue and T05 price jobs of the hourly collector, its deadline, lock and rights gate."""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build_t05_prices_fx as t05  # noqa: E402
import ladder_inputs as li  # noqa: E402
import v345_collect as offslot  # noqa: E402
import v345_sec_lock as sec_lock  # noqa: E402

GOLDEN = json.loads((ROOT / "tests/fixtures/t04a-nonus-revenue-golden.json").read_text(encoding="utf-8"))
NOW = datetime(2026, 12, 1, 12, 0, 0, tzinfo=timezone.utc)   # outside every slot window; on or after the 2026-12-01 D3 rights date, or the catalog audit sees a future review date


def fake_internet(calls: list[str]):
    """Serves the T04a golden 6-K exhibits as submissions + documents, and the TWSE/TPEx feeds."""
    pages, subs = {}, {}
    for ticker, rec in GOLDEN["fpi_6k"].items():
        rows = []
        for ex in rec["exhibits"]:
            primary = ex["url"].rsplit("/", 1)[1]
            pages[ex["url"]] = ex["html"].encode("utf-8")
            rows.append((ex["accession"], ex["filed"], primary))
        subs[f"https://data.sec.gov/submissions/CIK{rec['cik']:010d}.json"] = json.dumps({"filings": {"recent": {
            "accessionNumber": [r[0] for r in rows], "form": ["6-K"] * len(rows), "filingDate": [r[1] for r in rows],
            "primaryDocument": [r[2] for r in rows]}}}).encode()
    feeds = {"https://openapi.twse.com.tw/v1/opendata/t187ap05_L": json.dumps(GOLDEN["tw_openapi"]["twse_t187ap05_L"]).encode(),
             "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap05_O": json.dumps(GOLDEN["tw_openapi"]["tpex_mopsfin_t187ap05_O"]).encode()}

    def fetch(url: str) -> bytes:
        calls.append(url)
        for table in (subs, pages, feeds):
            if url in table:
                return table[url]
        raise OSError("404")
    return fetch


class NonUsRevenueJobTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "V213Runtime"
        self.root.mkdir()

    def run_job(self, now=NOW, calls=None, **kw):
        calls = calls if calls is not None else []
        return offslot.collect_nonus_revenue(self.root, now, fetch=fake_internet(calls), sleep_fn=lambda s: None, force=True, **kw)

    def test_6k_quarters_become_a_basis_and_reruns_only_fetch_new_filings(self):
        calls: list[str] = []
        res = self.run_job(calls=calls)
        self.assertIn(res["status"], ("OK", "PARTIAL"))
        payload = offslot.load_fresh_cache(self.root, "nonus_revenue", NOW)["payload"]
        self.assertEqual(payload["bases"]["TSM"]["quarter_end"], "2026-09-30")        # T03 shape: quarters of revenue_trend_basis
        self.assertEqual(len(payload["bases"]["TSM"]["revenue_quarters"]), 4)
        self.assertTrue({"TSM", "ASX"} <= set(payload["bases"]))
        self.assertEqual(payload["coverage"]["total"], 10)                              # 5 FPI + 5 Taiwan issuers
        self.assertTrue(set(payload["reasons"]) <= set(payload["coverage"]["missing_reasons"]))
        first = len(calls)
        calls.clear()
        self.run_job(calls=calls)
        self.assertEqual([c for c in calls if "/Archives/" in c], [])                  # every 6-K accession is in the ledger
        self.assertLess(len(calls), first)

    def test_tw_monthly_ledger_accumulates_between_runs(self):
        self.run_job()
        months = offslot.load_fresh_cache(self.root, "nonus_revenue", NOW)["payload"]["tw_months"]
        self.assertTrue(all(len(v) >= 1 for v in months.values()) and months)
        later = NOW + timedelta(days=1)
        self.run_job(now=later)
        again = offslot.load_fresh_cache(self.root, "nonus_revenue", later)["payload"]["tw_months"]
        self.assertTrue(all(set(months[s]) <= set(again[s]) for s in months))          # nothing is lost on a re-run

    def test_ledgers_older_than_the_max_age_are_kept_and_extended(self):
        self.run_job()
        before = offslot.load_fresh_cache(self.root, "nonus_revenue", NOW)["payload"]
        later = NOW + timedelta(hours=80)                                                # > 72 h max age: only the derived bases expire

        def offline(url: str) -> bytes:
            raise OSError("offline")

        offslot.collect_nonus_revenue(self.root, later, fetch=offline, sleep_fn=lambda s: None, force=True)
        after = offslot.load_fresh_cache(self.root, "nonus_revenue", later)["payload"]
        self.assertTrue(before["tw_months"] and before["sec6k"]["TSM"])
        self.assertEqual(after["tw_months"], before["tw_months"])                        # kept although the fetch failed
        self.assertEqual(after["sec6k"]["TSM"], before["sec6k"]["TSM"])

    def test_no_sleep_while_the_sec_lock_is_held(self):
        held: list[bool] = []

        def sleep(_seconds: float) -> None:
            try:                                                                       # the lock must be free whenever the limiter sleeps
                with sec_lock.sec_fair_access(self.root, wait_seconds=0):
                    held.append(False)
            except sec_lock.SecLockBusy:
                held.append(True)

        offslot.collect_nonus_revenue(self.root, NOW, fetch=fake_internet([]), sleep_fn=sleep, force=True)
        self.assertTrue(held and not any(held), held[:5])

    def test_deadline_stops_the_job_and_still_writes_a_named_reason_per_symbol(self):
        calls: list[str] = []
        res = offslot.collect_nonus_revenue(self.root, NOW, fetch=fake_internet(calls), sleep_fn=lambda s: None, force=True,
                                            deadline=0.0, clock_fn=lambda: 1.0)
        self.assertEqual(calls, [])
        payload = offslot.load_fresh_cache(self.root, "nonus_revenue", NOW)["payload"]
        self.assertEqual((payload["bases"], len(payload["reasons"])), ({}, 10))
        self.assertIn(res["status"], ("OK", "PARTIAL"))

    def test_ladder_inputs_prefers_the_collector_basis_over_the_stale_annual_anchor(self):
        self.run_job()
        bases = li.collector_bases(self.root, NOW)
        self.assertIn("TSM", bases)
        self.assertEqual(bases["TSM"]["quarter_end"], "2026-09-30")


class PricesJobAndGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "V213Runtime"
        (self.root / "config").mkdir(parents=True)
        for name in ("public-data-provider-rights-v1.json", "bottleneck-layers-v3.json"):
            shutil.copy(ROOT / "config" / name, self.root / "config" / name)

    def test_prices_job_writes_the_seal_cache_once_a_day_and_honours_the_provider_gate(self):
        doc = {"generated_at": offslot._iso(NOW), "summary": {"quoted": 3, "no_quote": 1}}
        seen = {}
        res = offslot.collect_prices_fx_job(self.root, NOW, collect=lambda **kw: seen.update(kw) or doc)
        self.assertEqual((res["status"], res["quoted"]), ("OK", 3))
        self.assertEqual(json.loads((self.root / "data/cache/prices/latest.json").read_text(encoding="utf-8"))["generated_at"], doc["generated_at"])
        self.assertEqual(offslot.collect_prices_fx_job(self.root, NOW + timedelta(hours=3), collect=lambda **kw: 1 / 0)["status"], "SKIPPED_FRESH")

        def refused(**_kw):
            raise t05.price_gate.PublicPricesProviderError("YAHOO_PRICES_PROVIDER_NOT_ADMITTED")
        res = offslot.collect_prices_fx_job(self.root, NOW + timedelta(days=2), collect=refused)
        self.assertEqual(res["status"], "SKIPPED_RIGHTS_GATE")

    def test_rights_gate_admits_the_catalog_and_fails_closed_without_it(self):
        for name in offslot.GATE_CLAIMS:
            self.assertEqual(offslot.rights_gate(self.root, name, NOW), [], name)
        self.assertEqual(offslot.rights_gate(self.root, "sec_companyfacts", NOW), [])       # SEC only: no catalog claim
        (self.root / "config/public-data-provider-rights-v1.json").unlink()
        self.assertEqual(offslot.rights_gate(self.root, "nonus_revenue", NOW), ["tpex_openapi_public", "twse_openapi_public"])

    def test_run_all_checks_the_gate_per_source_and_the_overall_deadline(self):
        (self.root / "config/public-data-provider-rights-v1.json").unlink()
        with mock.patch.multiple(offslot, collect_nonus_revenue=mock.DEFAULT, collect_macro_industry=mock.DEFAULT) as m:
            res = offslot.run_all(self.root, collectors=("macro_industry", "nonus_revenue"), now=NOW)
            m["collect_nonus_revenue"].assert_not_called()
            m["collect_macro_industry"].assert_not_called()
        self.assertEqual([r["status"] for r in res["results"]], ["SKIPPED_RIGHTS_GATE"] * 2)
        res = offslot.run_all(self.root, collectors=("sec_companyfacts", "prices_fx"), now=NOW, deadline_seconds=-1.0)
        self.assertEqual([r["status"] for r in res["results"]], ["SKIPPED_DEADLINE"] * 2)

    def test_prices_job_is_skipped_when_under_five_minutes_of_deadline_remain(self):
        res = offslot.collect_prices_fx_job(self.root, NOW, force=True, deadline=100.0, clock_fn=lambda: 0.0, collect=lambda **kw: 1 / 0)
        self.assertEqual(res["status"], "SKIPPED_DEADLINE")

if __name__ == "__main__":
    unittest.main()
