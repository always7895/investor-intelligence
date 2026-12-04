"""v3.4.6 (2b) card embedding: estimate_ladders block rides in existing company view-model blobs."""
from __future__ import annotations
import copy, json, sys, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT / "scripts")); sys.path.insert(0, str(ROOT / "tests"))
import estimate_ladders as el, v342_cadence as cadence, v345_view_models as vm  # noqa: E402
from test_v35_kv_budget import PLAN_CAP, project_day  # noqa: E402
from test_v346_estimate_ladders import AS_OF, FIXTURE  # noqa: E402

class CardEmbedding(unittest.TestCase):
    REPORT = json.loads((ROOT / "tests/golive/fixtures/kv-prior/k013.bin").read_bytes())
    blobs = lambda self, ladders: vm.build_company_view_models(self.REPORT, report_sha256="a" * 64, option_index={}, ladders=ladders)
    tickers = lambda self: [str(r["ticker"]).upper() for r in self.REPORT["universe"]]
    def test_block_rides_in_existing_blobs_and_keeps_the_put_budget(self):
        block = el.build_all(FIXTURE, AS_OF)["blocks"]["MU"]; plain, rich = self.blobs(None), self.blobs({t: block for t in self.tickers()})
        self.assertEqual(set(plain), set(rich)); self.assertNotEqual(plain, rich); self.assertTrue(all(len(b.encode()) <= vm.VM_BLOB_MAX_BYTES for b in rich.values()))
        self.assertEqual(json.loads(rich[vm.VM_COMPANY_KEY])["cards"][self.tickers()[0]]["estimate_ladders"]["px"], {"v": None, "reason": vm.PX_WITHDRAWN})
        self.assertLessEqual(project_day(prices=True, weekly_identity=True), PLAN_CAP); self.assertEqual(cadence.VIEW_MODEL_BLOBS, 3)
    def test_oversized_block_is_dropped_not_sealed(self): self.assertEqual(self.blobs({t: {"pad": "x" * 60_000} for t in self.tickers()}), self.blobs(None))
    def test_idempotent_seal(self):
        block = el.build_all(FIXTURE, AS_OF)["blocks"]["MU"]
        self.assertEqual(self.blobs({t: block for t in self.tickers()}), self.blobs({t: copy.deepcopy(block) for t in self.tickers()}))
    def test_top20_rows_carry_one_compact_estimate_and_non_us_cards_carry_the_block(self):
        blocks = el.build_all(FIXTURE, AS_OF)["blocks"]
        lazy = vm.build_view_model_lazy(self.REPORT, report_body=json.dumps(self.REPORT), ladders={t: blocks["MU"] for t in self.tickers()})
        row = json.loads(lazy[vm.VM_TOP20_KEY])["rows"][0]
        self.assertEqual((set(row["est"]), row["est"]["px"], row["est"]), ({"rev", "ord", "px", "fy", "pp", "pt", "pg", "ph"}, None, vm.compact_estimate(blocks["MU"])))
        self.assertLessEqual(len(lazy[vm.VM_TOP20_KEY].encode()), vm.VM_BLOB_MAX_BYTES); self.assertNotIn("est", json.loads(vm.build_view_model_lazy(self.REPORT, report_body="x")[vm.VM_TOP20_KEY])["rows"][0])
        self.assertIsNone(vm.compact_estimate(blocks["POET"])["rev"]); cards = json.loads(lazy[vm.VM_COMPANY_KEY])["cards"]
        unv = [t for t, c in cards.items() if c["state"] == "SEC_US_LISTING_IDENTITY_UNVERIFIED"]; self.assertTrue(unv and all("estimate_ladders" in cards[t] for t in unv))
    def test_one_malformed_block_loses_only_its_own_estimate(self):
        blocks, tickers = el.build_all(FIXTURE, AS_OF)["blocks"], self.tickers(); ladders = {t: blocks["MU"] for t in tickers}; ladders[tickers[0]] = {"rev": {"lv": 1}, "ord": {}, "px": {}}
        lazy = vm.build_view_model_lazy(self.REPORT, report_body=json.dumps(self.REPORT), ladders=ladders); self.assertTrue(lazy)
        rows = {r["ticker"]: r for r in json.loads(lazy[vm.VM_TOP20_KEY])["rows"]}
        if tickers[0] in rows: self.assertNotIn("est", rows[tickers[0]])
        self.assertTrue(any("est" in r for r in rows.values()))
    def test_oversized_row_estimates_are_dropped_not_sealed(self):
        huge = {"rev": {"lv": 1, "ccy": "USD", "m12": 1.0}, "ord": {}, "px": {}, "pad": "x"}
        with mock.patch.object(vm, "compact_estimate", lambda b: {"pad": "x" * 8_000}): lazy = vm.build_view_model_lazy(self.REPORT, report_body="x", ladders={t: huge for t in self.tickers()})
        self.assertNotIn("est", json.loads(lazy[vm.VM_TOP20_KEY])["rows"][0])

if __name__ == "__main__": unittest.main()
