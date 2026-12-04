"""v3.4.6 R1 F2/F3 + Carbon C5: T04a revenue and T05 price jobs, deadline, lock and rights gate."""
from __future__ import annotations
import json, shutil, sys, tempfile, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT / "scripts"))
import build_t05_prices_fx as t05, ladder_inputs as li, v345_collect as offslot, v345_sec_lock as sec_lock  # noqa: E402
GOLDEN, NOW = json.loads((ROOT / "tests/fixtures/t04a-nonus-revenue-golden.json").read_text(encoding="utf-8")), datetime(2026, 12, 1, 12, 0, 0, tzinfo=timezone.utc)

def fake_internet(calls: list[str]):
    pages, subs = {}, {}
    for rec in GOLDEN["fpi_6k"].values():
        rows = [(ex["accession"], ex["filed"], ex["url"].rsplit("/", 1)[1]) for ex in rec["exhibits"]]
        for ex in rec["exhibits"]: pages[ex["url"]] = ex["html"].encode("utf-8")
        subs[f"https://data.sec.gov/submissions/CIK{rec['cik']:010d}.json"] = json.dumps({"filings": {"recent": {"accessionNumber": [r[0] for r in rows], "form": ["6-K"] * len(rows), "filingDate": [r[1] for r in rows], "primaryDocument": [r[2] for r in rows]}}}).encode()
    feeds = {"https://openapi.twse.com.tw/v1/opendata/t187ap05_L": json.dumps(GOLDEN["tw_openapi"]["twse_t187ap05_L"]).encode(),
             "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap05_O": json.dumps(GOLDEN["tw_openapi"]["tpex_mopsfin_t187ap05_O"]).encode()}
    def fetch(url: str) -> bytes:
        calls.append(url)
        for tbl in (subs, pages, feeds):
            if url in tbl: return tbl[url]
        raise OSError("404")
    return fetch

class NonUsRevenueJobTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); self.root = Path(self.tmp.name) / "V213Runtime"; self.root.mkdir()
    def run_job(self, now=NOW, calls=None, **kw):
        return offslot.collect_nonus_revenue(self.root, now, fetch=fake_internet([] if calls is None else calls), sleep_fn=lambda s: None, force=True, **kw)

    def test_6k_reruns_accumulates_and_expiry_keeps_ledgers(self):
        calls: list[str] = []; res = self.run_job(calls=calls); payload = offslot.load_fresh_cache(self.root, "nonus_revenue", NOW)["payload"]
        self.assertIn(res["status"], ("OK", "PARTIAL"))
        self.assertEqual((payload["bases"]["TSM"]["quarter_end"], len(payload["bases"]["TSM"]["revenue_quarters"]), payload["coverage"]["total"]), ("2026-09-30", 4, 10))
        self.assertEqual(li.collector_bases(self.root, NOW)["TSM"]["quarter_end"], "2026-09-30")
        self.assertTrue({"TSM", "ASX"} <= set(payload["bases"]) and set(payload["reasons"]) <= set(payload["coverage"]["missing_reasons"]))
        first = len(calls); calls.clear(); self.run_job(calls=calls); self.assertEqual([c for c in calls if "/Archives/" in c], []); self.assertLess(len(calls), first)
        months = payload["tw_months"]; self.assertTrue(months and all(len(v) >= 1 for v in months.values()))
        later = NOW + timedelta(days=1); self.run_job(now=later); again = offslot.load_fresh_cache(self.root, "nonus_revenue", later)["payload"]["tw_months"]
        self.assertTrue(all(set(months[s]) <= set(again[s]) for s in months))
        later80 = NOW + timedelta(hours=80)
        offslot.collect_nonus_revenue(self.root, later80, fetch=lambda _u: (_ for _ in ()).throw(OSError("offline")), sleep_fn=lambda s: None, force=True)
        after = offslot.load_fresh_cache(self.root, "nonus_revenue", later80)["payload"]
        self.assertTrue(months and payload["sec6k"]["TSM"]); self.assertEqual((after["tw_months"], after["sec6k"]["TSM"]), (months, payload["sec6k"]["TSM"]))

    def test_lock_and_deadline(self):
        held: list[bool] = []
        def sleep(_s: float) -> None:
            try:
                with sec_lock.sec_fair_access(self.root, wait_seconds=0): held.append(False)
            except sec_lock.SecLockBusy: held.append(True)
        offslot.collect_nonus_revenue(self.root, NOW, fetch=fake_internet([]), sleep_fn=sleep, force=True); self.assertTrue(held and not any(held), held[:5])
        shutil.rmtree(self.root / "data", ignore_errors=True); calls: list[str] = []
        res = offslot.collect_nonus_revenue(self.root, NOW, fetch=fake_internet(calls), sleep_fn=lambda s: None, force=True, deadline=0.0, clock_fn=lambda: 1.0)
        pl = offslot.load_fresh_cache(self.root, "nonus_revenue", NOW)["payload"]
        self.assertEqual((calls, pl["bases"], len(pl["reasons"])), ([], {}, 10)); self.assertIn(res["status"], ("OK", "PARTIAL"))

class PricesJobAndGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); self.root = Path(self.tmp.name) / "V213Runtime"; (self.root / "config").mkdir(parents=True)
        for name in ("public-data-provider-rights-v1.json", "bottleneck-layers-v3.json"): shutil.copy(ROOT / "config" / name, self.root / "config" / name)

    def test_prices_gate_and_run_all(self):
        doc, seen = {"generated_at": offslot._iso(NOW), "summary": {"quoted": 3, "no_quote": 1}}, {}
        res = offslot.collect_prices_fx_job(self.root, NOW, collect=lambda **kw: seen.update(kw) or doc)
        self.assertEqual((res["status"], res["quoted"], json.loads((self.root / "data/cache/prices/latest.json").read_text(encoding="utf-8"))["generated_at"]), ("OK", 3, doc["generated_at"]))
        self.assertEqual(offslot.collect_prices_fx_job(self.root, NOW + timedelta(hours=3), collect=lambda **kw: 1 / 0)["status"], "SKIPPED_FRESH")
        def refused(**_kw): raise t05.price_gate.PublicPricesProviderError("YAHOO_PRICES_PROVIDER_NOT_ADMITTED")
        self.assertEqual(offslot.collect_prices_fx_job(self.root, NOW + timedelta(days=2), collect=refused)["status"], "SKIPPED_RIGHTS_GATE")
        self.assertEqual(offslot.collect_prices_fx_job(self.root, NOW, force=True, deadline=100.0, clock_fn=lambda: 0.0, collect=lambda **kw: 1 / 0)["status"], "SKIPPED_DEADLINE")
        for name in offslot.GATE_CLAIMS: self.assertEqual(offslot.rights_gate(self.root, name, NOW), [], name)
        self.assertEqual(offslot.rights_gate(self.root, "sec_companyfacts", NOW), [])
        (self.root / "config/public-data-provider-rights-v1.json").unlink()
        self.assertEqual(offslot.rights_gate(self.root, "nonus_revenue", NOW), ["tpex_openapi_public", "twse_openapi_public"])
        with mock.patch.multiple(offslot, collect_nonus_revenue=mock.DEFAULT, collect_macro_industry=mock.DEFAULT) as m:
            res2 = offslot.run_all(self.root, collectors=("macro_industry", "nonus_revenue"), now=NOW)
            m["collect_nonus_revenue"].assert_not_called(); m["collect_macro_industry"].assert_not_called()
        self.assertEqual([r["status"] for r in res2["results"]], ["SKIPPED_RIGHTS_GATE"] * 2)
        self.assertEqual([r["status"] for r in offslot.run_all(self.root, collectors=("sec_companyfacts", "prices_fx"), now=NOW, deadline_seconds=-1.0)["results"]], ["SKIPPED_DEADLINE"] * 2)

if __name__ == "__main__": unittest.main()
