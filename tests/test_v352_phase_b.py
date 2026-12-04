"""v3.5.2 phase B: real data behind V352_UX."""
from __future__ import annotations
import copy, json, sys, tempfile, unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT / "scripts", ROOT / "tests"): sys.path.insert(0, str(p))
import sec_filings_t12 as t12, v345_collect as oc, v345_view_models as vm, v349_seal_blocks as blocks, v351_metrics as m, v352_r5_display as r5  # noqa: E402
from test_v351_metrics import STOCKS, TODAY as M_TODAY, facts, flows  # noqa: E402

NOW = datetime(2026, 11, 28, 3, 20, tzinfo=timezone.utc); TODAY = NOW.date()
CFG = json.loads((ROOT / "config/v352-8k-items-v1.json").read_text(encoding="utf-8"))
def recent(rows): return {"form": [r[0] for r in rows], "filingDate": [r[1] for r in rows], "accessionNumber": [r[2] for r in rows], "primaryDocument": [r[3] for r in rows], "items": [r[4] for r in rows]}

class RowEstimateGrowth(unittest.TestCase):
    def test_growth_withdrawn_px_and_fact_carry(self):
        block = {"rev": {"lv": 3, "ccy": "USD", "m12": 1.2e9, "g12": 12.345}, "ord": {"lv": 2, "ccy": "USD", "m12": 5e8}, "px": {"v": "QUOTED", "h12": [-1, 18, 30]}}
        got = vm.compact_estimate(block)
        self.assertEqual((got, len(got["rev"])), ({"rev": [3, "USD", 1.2e9], "ord": [2, "USD", 5e8], "px": None, "rg": 12.345}, 3))
        for g in (None, float("nan"), True, "12", 1e9): self.assertNotIn("rg", vm.compact_estimate({**block, "rev": {**block["rev"], "g12": g}}), g)
        self.assertNotIn("rg", vm.compact_estimate({**block, "rev": {"lv": 3, "ccy": "USD", "m12": 1.0}}))
        norg = vm.compact_estimate({**block, "rev": {"lv": None, "g12": 5}})
        self.assertIsNone(norg["rev"]); self.assertNotIn("rg", norg)
        px = {"v": "QUOTED", "h12": [-32, 18, 248.5], "band": {"pct": 60, "n": 10, "scope": "pool", "h": "12M"}}
        blk2 = {"rev": {"lv": 3, "ccy": "USD", "m12": 1.2e9, "g12": 12.3}, "ord": {}, "px": px, "cov": {"rev": [1, 2], "ord": [0, 2], "px": [1, 2]}}
        g2, card = vm.compact_estimate(blk2), vm.card_block(blk2)
        self.assertEqual((g2["px"], g2["rev"]), (None, [3, "USD", 1.2e9]))
        self.assertNotIn("pb", g2); self.assertNotIn("ph", g2)
        self.assertEqual((card["px"], card["cov"]["px"], card["cov"]["rev"], len(vm.PX_WITHDRAWN) <= 60), ({"v": None, "reason": vm.PX_WITHDRAWN}, [0, 2], [1, 2], True))
        self.assertEqual((blk2["px"], vm.card_block({"pad": 1})), (px, {"pad": 1}))
        held = {"lv": None, "reason": "不外推：年增過高或屬週期性", "fy": [256.3, "T", "CAP"]}
        blk3 = {"rev": held, "ord": {"lv": None, "reason": "x"}, "px": {"v": None, "reason": "y"}, "pp": [85, 104]}
        self.assertEqual(vm.compact_estimate(blk3), {"rev": None, "ord": None, "px": None, "fy": [256.3, "T", "CAP"], "pp": 85})
        for bad in ([256.3, "Z", "CAP"], [256.3, "T", "no"], [float("nan"), "T", "CAP"], [1e9, "T", "CAP"], [1, "T"], "256"): self.assertNotIn("fy", vm.compact_estimate({**blk3, "rev": {**held, "fy": bad}}), bad)
        for bad in ([101, 50], [-1, 50], [True, 5], "85", [85]): self.assertNotIn("pp", vm.compact_estimate({**blk3, "pp": bad}), bad)
        self.assertNotIn("fy", vm.compact_estimate({**blk3, "rev": {"lv": 3, "ccy": "USD", "m12": 1.0, "fy": [1.0, "T", "CAP"]}}))

class GrossMargin(unittest.TestCase):
    GP = "GrossProfit"
    FY25, YTD26, YTD25 = ("2025-01-01", "2025-12-31"), ("2026-01-01", "2026-09-30"), ("2025-01-01", "2025-09-30")
    def test_gross_margin_fallbacks_reasons_and_range(self):
        got = m.compute(facts(flows(**{self.GP: {self.FY25: 600.0, self.YTD26: 520.0, self.YTD25: 400.0}}), STOCKS), None, M_TODAY)
        self.assertEqual((got["gm"], list(got)[-1]), ([round(720 / 1640 * 100, 1), "2026-09-30", "2026-10-30"], "gm"))
        self.assertEqual(m.compute(facts(flows(CostOfRevenue={self.FY25: 700.0, self.YTD26: 600.0, self.YTD25: 500.0}), STOCKS), None, M_TODAY)["gm"], [round(840 / 1640 * 100, 1), "2026-09-30", "2026-10-30"])
        self.assertEqual(m.compute(facts(flows(CostOfGoodsAndServicesSold={self.FY25: 700.0, self.YTD26: 600.0, self.YTD25: 500.0}), STOCKS), None, M_TODAY)["gm"][0], round(840 / 1640 * 100, 1))
        self.assertEqual(m.compute(facts(flows(GrossProfit={self.FY25: 600.0, self.YTD26: 520.0, self.YTD25: 400.0}, CostOfRevenue={self.FY25: 700.0, self.YTD26: 600.0, self.YTD25: 500.0}), STOCKS), None, M_TODAY)["gm"][0], round(720 / 1640 * 100, 1))
        self.assertEqual(m.compute(facts(flows(CostOfRevenue={("2025-04-01", "2026-03-31"): 700.0}), STOCKS), None, M_TODAY)["gm"], "NO_GROSS_PROFIT_TTM")
        self.assertEqual((m.compute(facts(flows(), STOCKS), None, M_TODAY)["gm"], m.compute(None, None, M_TODAY)["gm"], m.compute({"facts": {"ifrs-full": {}}}, None, M_TODAY)["gm"]), ("NO_GROSS_PROFIT_TTM", "NO_FACTS_FILE", "NO_US_GAAP_FACTS"))
        gp_only = flows(**{self.GP: {self.FY25: 600.0, self.YTD26: 520.0, self.YTD25: 400.0}, "RevenueFromContractWithCustomerExcludingAssessedTax": {("2023-01-01", "2023-12-31"): 0.0, self.FY25: 0.0, self.YTD26: 0.0, self.YTD25: 0.0}})
        self.assertEqual((m.compute(facts(gp_only, STOCKS), None, M_TODAY)["gm"], m.compute(facts(flows(**{self.GP: {("2022-01-01", "2022-12-31"): 500.0}}), STOCKS), None, M_TODAY)["gm"], m.compute(facts(flows(**{self.GP: {("2025-04-01", "2026-03-31"): 700.0}}), STOCKS), None, M_TODAY)["gm"]),
                         ("NO_REVENUE_TTM", "NO_GROSS_PROFIT_TTM", "NO_GROSS_PROFIT_TTM"))
        self.assertEqual(m.compute(facts(flows(**{self.GP: {self.FY25: -2.0e5, self.YTD26: -1.6e5, self.YTD25: -1.2e5}}), STOCKS), None, M_TODAY)["gm"], "GM_OUT_OF_RANGE")
        self.assertEqual(m.compute(facts(flows(**{self.GP: {self.FY25: 1639.0, self.YTD26: 1640.0, self.YTD25: 1640.0}}), STOCKS), None, M_TODAY)["gm"][0], round(1639 / 1640 * 100, 1))
        self.assertNotIn("gm", vm.ROW_METRICS)

class EightKItems(unittest.TestCase):
    def test_table_classification_cap_and_seal_passthrough(self):
        self.assertEqual(set(CFG["items"]), {"1.01", "1.02", "1.03", "2.02", "2.04", "2.05", "2.06", "3.01", "4.01", "4.02", "5.01", "5.02"})
        self.assertEqual({k: v["tag"] for k, v in CFG["items"].items()}, {"1.01": "中性", "1.02": "中性", "1.03": "利空", "2.02": "中性", "2.04": "利空", "2.05": "中性", "2.06": "利空", "3.01": "利空", "4.01": "利空", "4.02": "利空", "5.01": "中性", "5.02": "中性"})
        self.assertFalse({v["tag"] for v in CFG["items"].values()} - {"利空", "中性"}); self.assertTrue(all(v["zh"] for v in CFG["items"].values()))
        rows = recent([("8-K","2026-11-20","0000000001-26-000060","k.htm","2.02,9.01"),("8-K","2026-11-25","0000000001-26-000061","r.htm","4.02"),("8-K","2026-11-10","0000000001-26-000062","o.htm","5.02,9.01"),("8-K","2026-11-12","0000000001-26-000063","x.htm","7.01,9.01"),("10-Q","2026-11-26","0000000001-26-000064","q.htm","2.02"),("8-K","2026-09-01","0000000001-26-000065","old.htm","2.06")])
        self.assertEqual(t12.k8_events(rows, 5, TODAY), [["2026-11-25","4.02","5/000000000126000061/r.htm"],["2026-11-20","2.02","5/000000000126000060/k.htm"],["2026-11-10","5.02","5/000000000126000062/o.htm"]])
        for bad in (recent([("8-K","2026-11-20","0000000001-26-000060","k.htm","7.01,9.01")]), recent([("8-K","2026-11-20","123","k.htm","2.02")]), recent([("8-K","2026-11-20","0000000001-26-000060","k.htm","")]), {}): self.assertEqual(t12.k8_events(bad, 5, TODAY), [])
        self.assertEqual(len(t12.k8_events(recent([("8-K", f"2026-11-2{d}", f"0000000001-26-00007{d}", "k.htm", "1.01,1.02,2.02") for d in range(1, 6)]), 5, TODAY)), 3)
        prio = recent([("8-K","2026-11-01","0000000001-26-000010","r.htm","4.02"),("8-K","2026-11-20","0000000001-26-000011","a.htm","5.02"),("8-K","2026-11-21","0000000001-26-000012","b.htm","5.02"),("8-K","2026-11-22","0000000001-26-000013","c.htm","2.02"),("8-K","2026-11-23","0000000001-26-000014","d.htm","2.02"),("8-K/A","2026-11-24","0000000001-26-000015","e.htm","3.01")])
        got = t12.k8_events(prio, 5, TODAY)
        self.assertEqual((len(got), {r[1] for r in got}, got[0][:2]), (3, {"4.02", "3.01", "2.02"}, ["2026-11-24", "3.01"])); self.assertIn(["2026-11-01", "4.02", "5/000000000126000010/r.htm"], got)
        self.assertEqual(len(t12.k8_events(recent([("8-K","2026-11-20","0000000001-26-000020","o.htm","4.02"),("8-K/A","2026-11-20","0000000001-26-000021","oa.htm","4.02")]), 5, TODAY)), 1)
        self.assertEqual(t12.k8_events(recent([("8-K/A","2026-11-20","0000000001-26-000022","oa.htm","4.02")]), 5, TODAY)[0][1], "4.02")
        neutral = recent([("8-K","2026-11-02","0000000001-26-000031","a.htm","1.01"),("8-K","2026-11-03","0000000001-26-000032","b.htm","1.02"),("8-K","2026-11-04","0000000001-26-000033","c.htm","2.02"),("8-K","2026-11-25","0000000001-26-000034","d.htm","5.02")])
        self.assertEqual([r[1] for r in t12.k8_events(neutral, 5, TODAY)], ["5.02", "2.02", "1.02"])
        self.assertEqual(t12.k8_events(recent([("8-K","2026-11-10","0000000001-26-000041","o.htm","4.02"),("8-K/A","2026-11-18","0000000001-26-000042","oa.htm","4.02")]), 5, TODAY), [["2026-11-18", "4.02", "5/000000000126000042/oa.htm"]])
        self.assertEqual(t12.company_record(recent([("8-K", "2026-11-20", "0000000001-26-000060", "k.htm", "2.02")]), 5, TODAY, None)["k8"], [["2026-11-20", "2.02", "5/000000000126000060/k.htm"]])
        self.assertIn("k8", dict(blocks._filing_sources()))

class RadarHeat(unittest.TestCase):
    def runtime(self, heat, now=NOW):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); root = Path(tmp.name)
        base = oc.companyfacts_cache_dir(root); base.mkdir(parents=True, exist_ok=True)
        (base / "company_tickers.json").write_text(json.dumps({"0": {"cik_str": 5, "ticker": "MU", "title": "Micron"}, "1": {"cik_str": 6, "ticker": "AAOI", "title": "Applied Opto"}}), encoding="utf-8")
        oc.write_stamped_cache(root, "news_radar", {"heat": heat}, now=now, max_age_hours=24); return root
    def test_radar_heat_filtering_malformed_and_no_leak(self):
        heat = [{"cik": 5, "mentions": 6, "sources": ["a", "b", "c"], "n_sources": 3, "eight_k": False, "gate_ok": True, "first_seen": "2026-11-20T01:00:00Z", "last_seen": "2026-11-27T20:00:00Z"},
                {"cik": 6, "mentions": 9, "sources": ["a"], "n_sources": 1, "eight_k": False, "gate_ok": False, "first_seen": "2026-11-20T01:00:00Z", "last_seen": "2026-11-27T20:00:00Z"},
                {"cik": 99, "mentions": 4, "sources": ["a", "b"], "n_sources": 2, "eight_k": False, "gate_ok": True, "first_seen": "2026-11-20T01:00:00Z", "last_seen": "2026-11-27T20:00:00Z"}]
        self.assertEqual((blocks.radar_heat(self.runtime(heat), NOW), blocks.radar_heat(self.runtime([{**heat[0], "last_seen": "2026-11-01T20:00:00Z"}]), NOW)), ({"MU": ["2026-11-27", 6, 3, 0]}, {}))
        good = {"cik": 5, "mentions": 6, "sources": ["a", "b"], "n_sources": 2, "eight_k": False, "gate_ok": True, "last_seen": "2026-11-27T20:00:00Z"}
        self.assertEqual(blocks.radar_heat(self.runtime([{**good, "cik": 6, "mentions": "many"}, {**good, "cik": 6, "n_sources": None}, "junk", {"cik": "x"}, good]), NOW), {"MU": ["2026-11-27", 6, 2, 0]})
        got = blocks.radar_heat(self.runtime([{**good, "mentions": 2, "sources": ["sec_8k"], "n_sources": 1, "eight_k": True, "headline": "SECRET HEADLINE"}]), NOW)
        self.assertEqual(got, {"MU": ["2026-11-27", 2, 1, 1]}); self.assertNotIn("SECRET", json.dumps(got))
        with tempfile.TemporaryDirectory() as tmp: self.assertEqual((blocks.radar_heat(Path(tmp), NOW), blocks.deep_cards(Path(tmp), NOW, ["MU"])), ({}, {}))

def real_receipt(kept: bool = True) -> dict:
    return {"schema": "serenity-r5-receipt-v1", "kept": ["R01_REV_GROWTH_20"] if kept else [],
            "backtest": {"rules": {"R01_REV_GROWTH_20": {"expect": "higher", "verdict": "KEPT" if kept else "DROPPED", "outcomes": {"EXC12M": {"PRIMARY": {"test": {"enough": True, "mean_spread": 0.124, "quarters_with_spread": 4}}}}}}}}

class R5AndSealedTests(unittest.TestCase):
    def test_r5_states_filters_mean_and_file_io(self):
        with tempfile.TemporaryDirectory() as tmp: self.assertIsNone(r5.display(Path(tmp)))
        self.assertIsNone(r5.display(ROOT)); none_kept = real_receipt(kept=False); self.assertEqual(none_kept["kept"], []); self.assertIsNone(r5.display(ROOT, receipt=none_kept))
        for bad in ({}, {"schema": "other"}, {"schema": "serenity-r5-receipt-v1"}, {"schema": "serenity-r5-receipt-v1", "kept": ["R01_REV_GROWTH_20"]}, {"top20_display": {"oos": {"annualised_excess_pct": 5, "periods": 9}}}): self.assertIsNone(r5.display(ROOT, receipt=bad), bad)
        receipt = real_receipt(); test = receipt["backtest"]["rules"]["R01_REV_GROWTH_20"]["outcomes"]["EXC12M"]["PRIMARY"]["test"]
        got = r5.display(ROOT, receipt=receipt); self.assertEqual(got, {"oos": [round(test["mean_spread"] * 100, 1), test["quarters_with_spread"]]}); self.assertNotIn("pot", got)
        for mod in (lambda d: d.update(verdict="DROPPED"), lambda d: d.update(expect="lower"), lambda d: d["outcomes"]["EXC12M"]["PRIMARY"]["test"].update(enough=False), lambda d: d["outcomes"]["EXC12M"]["PRIMARY"]["test"].update(mean_spread=float("nan"))):
            t = copy.deepcopy(receipt); mod(t["backtest"]["rules"]["R01_REV_GROWTH_20"]); self.assertIsNone(r5.display(ROOT, receipt=t))
        two = copy.deepcopy(receipt); two["kept"] = ["R01_REV_GROWTH_20", "R02_REV_ACCEL_10PP"]
        other = copy.deepcopy(receipt["backtest"]["rules"]["R01_REV_GROWTH_20"]); other["outcomes"]["EXC12M"]["PRIMARY"]["test"].update(mean_spread=0.1, quarters_with_spread=3); two["backtest"]["rules"]["R02_REV_ACCEL_10PP"] = other
        self.assertEqual(r5.display(ROOT, receipt=two), {"oos": [round((test["mean_spread"] + 0.1) / 2 * 100, 1), 3]})
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); (root / "config").mkdir(); (root / r5.RECEIPT).write_text(json.dumps(real_receipt()), encoding="utf-8"); self.assertEqual(r5.display(root)["oos"][1], 4)
            (root / r5.RECEIPT).write_text("{not json", encoding="utf-8"); self.assertIsNone(r5.display(root))
    def test_view_model_and_default_flag(self):
        self.assertEqual(vm.VM_TOP20_KEY, "v213:vm:top20:v1")
        report = json.loads((ROOT / "tests/golive/fixtures/kv-prior/k013.bin").read_text(encoding="utf-8")); report["generated_at"] = "2026-11-27T01:00:00Z"
        body = vm.build_view_model_lazy(report, report_body=json.dumps(report), extras={"r5": {"oos": [12.3, 36]}})
        self.assertEqual((set(body), json.loads(body[vm.VM_TOP20_KEY])["r5"]), ({vm.VM_TOP20_KEY, vm.VM_COMPANY_KEY}, {"oos": [12.3, 36]}))
        for f in [*(ROOT / "cloud").glob("wrangler*.toml"), *(ROOT / "config").glob("*.json"), ROOT / "install-v342-runtime.ps1", *(ROOT / "tools/golive").glob("*.ps1")]:
            self.assertNotIn("V352_UX", f.read_text(encoding="utf-8"), f.name)

if __name__ == "__main__": unittest.main()
