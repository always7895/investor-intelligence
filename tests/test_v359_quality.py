"""v3.5.9 pool quality gates and shared tag choice of _quarter_series."""
from __future__ import annotations
import sys, unittest
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import bottleneck_top20_v3 as top, dynamic_pool as dp, pool_quality as pq, sec_universe_t11a as t11  # noqa: E402

CFG, DAY = dp.load_config(), date(2026, 12, 1)
ENDS = ["2024-12-31", "2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]
ACQ, GROWING = "BusinessCombinationRevenueOfAcquireeSinceAcquisitionDateActual", [100e6, 105e6, 110e6, 120e6, 140e6, 170e6, 210e6, 260e6]
rows = lambda vals, tag="Revenues", days=91, ends=ENDS: {tag: {"units": {"USD": [
    {"start": (date.fromisoformat(end) - timedelta(days=days - 1)).isoformat(), "end": end, "val": val, "accn": f"0000000000-26-{i:06d}", "fy": 2026, "fp": "Q", "form": "10-Q",
     "filed": (date.fromisoformat(end) + timedelta(days=35)).isoformat()} for i, (end, val) in enumerate(zip(ends, vals))]}}}
doc = lambda revenue, extra=None, tag="Revenues": {"cik": 1, "facts": {"us-gaap": {**rows(revenue, tag), **(extra or {})}}}
acquiree = lambda val, filed="2026-11-05": {ACQ: {"units": {"USD": [{"start": "2026-01-01", "end": "2026-09-30", "val": val, "filed": filed, "form": "10-Q"}]}}}

class Gates(unittest.TestCase):
    def run_check(self, d, k8=None):
        m = t11.facts_metrics(d, 1, DAY); self.assertIsNotNone(m); return pq.check(d, m, k8, DAY, CFG)

    def test_a_clean_grower_passes(self):
        reason, flags = self.run_check(doc(GROWING)); self.assertIsNone(reason); self.assertIn("ACQUISITION_UNKNOWN", flags)

    def test_tiny_base_and_spike_and_sub_line_concepts(self):
        self.assertEqual(self.run_check(doc([v / 100 for v in GROWING]))[0], "REVENUE_TTM_BELOW_MIN")
        self.assertEqual(self.run_check(doc([100e6, 100e6, 100e6, 100e6, 105e6, 108e6, 110e6, 190e6]))[0], "YOY_NOT_CONFIRMED_2Q")
        for extra, exp in ((rows([300e6] * 8, "NetIncomeLoss"), "REVENUE_CONCEPT_PARTIAL"), (rows([v * 1.2 for v in GROWING], "GrossProfit"), "REVENUE_CONCEPT_PARTIAL"), (rows([v * 0.2 for v in GROWING], "NetIncomeLoss"), None)):
            self.assertEqual(self.run_check(doc(GROWING, extra))[0], exp)

    def test_period_length_must_be_three_months_on_both_sides(self):
        q, series = CFG["quality"], top._quarter_series(doc(GROWING), top.REVENUE_TAGS)[1]
        self.assertTrue(pq.period_consistent(series, "2026-09-30", q))
        for cur, prev, exp in (("2026-06-25", None, True), ("2026-06-20", None, False), ("2026-01-01", None, False), ("2026-07-01", "2025-06-26", True), ("2026-07-01", "2025-06-23", False)):
            series["2026-09-30"]["start"] = cur
            if prev: series["2025-09-30"]["start"] = prev
            self.assertIs(pq.period_consistent(series, "2026-09-30", q), exp)

    def test_acquisition_step_change_and_item_2_01(self):
        inc = pq.revenue_increase(top._quarter_series(doc(GROWING), top.REVENUE_TAGS)[1], "2026-09-30"); self.assertGreater(inc, 0)
        self.assertEqual(self.run_check(doc(GROWING, acquiree(inc * 0.6)))[0], "ACQUISITION_DRIVEN")
        self.assertIsNone(self.run_check(doc(GROWING, acquiree(inc * 0.4)))[0])
        self.assertIsNone(self.run_check(doc(GROWING, acquiree(inc, filed="2026-12-20")))[0])
        r, f = self.run_check(doc([100e6, 105e6, 110e6, 120e6, 125e6, 130e6, 210e6, 230e6]))
        self.assertIsNone(r); self.assertIn("REVENUE_STEP_CHANGE", f); self.assertNotIn("REVENUE_STEP_CHANGE", self.run_check(doc(GROWING))[1])
        self.assertEqual(self.run_check(doc(GROWING), k8=[["2026-05-14", "2.01,9.01", "x"]]), (None, ["ACQUISITION_UNQUANTIFIED"]))
        self.assertEqual(self.run_check(doc(GROWING), k8=[["2024-01-02", "2.01", "x"]]), (None, []))

    def test_future_filed_quarters_and_non_usd_and_cash_acquisition(self):
        d = doc(GROWING); d["facts"]["us-gaap"]["Revenues"]["units"]["USD"].append({"start": "2026-10-01", "end": "2026-12-31", "val": 900e6, "accn": "0000000000-27-000001", "fy": 2027, "fp": "Q", "form": "10-Q", "filed": "2027-02-01"})
        rd = rows([10e6] * 7 + [200e6], "ResearchAndDevelopmentExpense"); rd["ResearchAndDevelopmentExpense"]["units"]["USD"][-1]["filed"] = "2027-02-01"; d["facts"]["us-gaap"].update(rd)
        m = t11.facts_metrics(d, 1, DAY); self.assertEqual(m["quarter_end"], "2026-09-30"); self.assertLess(m["rd_ratio"], 0.1)
        reason, flags = pq.check(d, m, None, DAY, CFG); self.assertIsNone(reason); self.assertNotIn("REVENUE_STEP_CHANGE", flags)
        self.assertEqual(self.run_check({"cik": 1, "facts": {"us-gaap": {"Revenues": {"units": {"CAD": rows(GROWING)["Revenues"]["units"]["USD"]}}}}})[0], "REVENUE_UNIT_NON_USD")
        r, f = self.run_check(doc(GROWING, {"PaymentsToAcquireBusinessesNetOfCashAcquired": {"units": {"USD": [{"start": "2026-01-01", "end": "2026-09-30", "val": 120e6, "filed": "2026-11-05", "form": "10-Q"}]}}}))
        self.assertIsNone(r); self.assertIn("ACQUISITION_UNQUANTIFIED", f); self.assertNotIn("ACQUISITION_UNKNOWN", f)

class SharedTagChoice(unittest.TestCase):
    def test_tag_choice_rules(self):
        d = {"cik": 1, "facts": {"us-gaap": {**rows([3e6] * 8, "Revenues"), **rows(GROWING, "RevenueFromContractWithCustomerExcludingAssessedTax")}}}
        tag, series = top._quarter_series(d, top.REVENUE_TAGS)
        self.assertEqual((tag, sum(series[e]["val"] for e in sorted(series)[-4:])), ("us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax", sum(GROWING[-4:])))
        twd = {"Revenues": {"units": {"TWD": rows([v * 30 for v in GROWING])["Revenues"]["units"]["USD"]}}}
        tag, series = top._quarter_series({"cik": 1, "facts": {"us-gaap": {**twd, **rows(GROWING, "RevenueFromContractWithCustomerExcludingAssessedTax")}}}, top.REVENUE_TAGS)
        self.assertEqual((tag, series["2026-09-30"]["unit"]), ("us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax", "USD"))
        old = rows([500e6] * 8, "SalesRevenueNet", ends=["2022-12-31", "2023-03-31", "2023-06-30", "2023-09-30", "2023-12-31", "2024-03-31", "2024-06-30", "2024-09-30"])
        self.assertEqual(top._quarter_series({"cik": 1, "facts": {"us-gaap": {**old, **rows(GROWING, "Revenues")}}}, top.REVENUE_TAGS)[0], "us-gaap:Revenues")

class GateOrder(unittest.TestCase):
    def test_quality_reason_comes_after_a_pending_target_and_before_dilution(self):
        limits, m, liq = {"dilution_broken_pct": 20.0, "atm_block_pct_of_market_cap": 50.0}, {"stale": False, "shares_yoy": 0.5}, {"price_ok": True, "dv_ok": True}
        for target, q_reason, exp in ((True, "YOY_NOT_CONFIRMED_2Q", "DEAL_PENDING_TARGET"), (False, "YOY_NOT_CONFIRMED_2Q", "YOY_NOT_CONFIRMED_2Q"), (False, None, "DILUTION_BLOCK")):
            self.assertEqual(dp.gate_reason(m, target, None, liq, None, limits, CFG, q_reason), exp)

if __name__ == "__main__": unittest.main()
