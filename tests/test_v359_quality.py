"""v3.5.9 pool quality gates: tiny base, one-quarter spike, period length, acquisition-driven growth, sub-line revenue concept, and the shared tag choice of _quarter_series."""
from __future__ import annotations

import sys
import unittest
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import bottleneck_top20_v3 as top  # noqa: E402
import dynamic_pool as dp  # noqa: E402
import pool_quality as pq  # noqa: E402
import sec_universe_t11a as t11  # noqa: E402

CFG = dp.load_config()
DAY = date(2026, 12, 1)
ENDS = ["2024-12-31", "2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]
ACQ = "BusinessCombinationRevenueOfAcquireeSinceAcquisitionDateActual"
GROWING = [100e6, 105e6, 110e6, 120e6, 140e6, 170e6, 210e6, 260e6]      # TTM 840M, YoY +117 % then +62 %


def rows(vals, tag="Revenues", days=91, ends=ENDS):
    out = []
    for i, (end, val) in enumerate(zip(ends, vals)):
        e = date.fromisoformat(end)
        out.append({"start": (e - timedelta(days=days - 1)).isoformat(), "end": end, "val": val, "accn": f"0000000000-26-{i:06d}", "fy": 2026, "fp": "Q", "form": "10-Q",
                    "filed": (e + timedelta(days=35)).isoformat()})
    return {tag: {"units": {"USD": out}}}


def doc(revenue, extra=None, tag="Revenues"):
    return {"cik": 1, "facts": {"us-gaap": {**rows(revenue, tag), **(extra or {})}}}


def acquiree(val, filed="2026-11-05"):
    return {ACQ: {"units": {"USD": [{"start": "2026-01-01", "end": "2026-09-30", "val": val, "filed": filed, "form": "10-Q"}]}}}


class Gates(unittest.TestCase):
    def run_check(self, d, k8=None):
        m = t11.facts_metrics(d, 1, DAY)
        self.assertIsNotNone(m)
        return pq.check(d, m, k8, DAY, CFG)

    def test_a_clean_grower_passes(self):
        reason, flags = self.run_check(doc(GROWING))
        self.assertIsNone(reason)
        self.assertIn("ACQUISITION_UNKNOWN", flags)           # no acquiree figure and no 8-K list: shown, never read as clean

    def test_tiny_base_is_below_the_ttm_floor(self):
        self.assertEqual(self.run_check(doc([v / 100 for v in GROWING]))[0], "REVENUE_TTM_BELOW_MIN")   # TTM 8M, CYTK-like

    def test_one_quarter_spike_is_not_confirmed(self):
        spike = [100e6, 100e6, 100e6, 100e6, 105e6, 108e6, 110e6, 190e6]   # latest YoY +90 %, the quarter before only +10 % (IMAX-like)
        self.assertEqual(self.run_check(doc(spike))[0], "YOY_NOT_CONFIRMED_2Q")

    def test_period_length_must_be_three_months_on_both_sides(self):
        q = CFG["quality"]
        series = top._quarter_series(doc(GROWING), top.REVENUE_TAGS)[1]
        self.assertTrue(pq.period_consistent(series, "2026-09-30", q))
        series["2026-09-30"]["start"] = "2026-06-25"      # 97 days against 91: gap 6, allowed
        self.assertTrue(pq.period_consistent(series, "2026-09-30", q))
        series["2026-09-30"]["start"] = "2026-06-20"      # 102 days: out of the 80..100 range
        self.assertFalse(pq.period_consistent(series, "2026-09-30", q))
        series["2026-09-30"]["start"] = "2026-01-01"      # 272 days: a nine-month figure against a quarter
        self.assertFalse(pq.period_consistent(series, "2026-09-30", q))
        series["2026-09-30"]["start"] = "2026-07-01"
        series["2025-09-30"]["start"] = "2025-06-26"      # year-ago 96 days vs 91 now is fine; 99 days vs 91 (gap 8) is not
        self.assertTrue(pq.period_consistent(series, "2026-09-30", q))
        series["2025-09-30"]["start"] = "2025-06-23"
        self.assertFalse(pq.period_consistent(series, "2026-09-30", q))

    def test_acquisition_explaining_more_than_half_the_increase_is_excluded(self):
        increase = pq.revenue_increase(top._quarter_series(doc(GROWING), top.REVENUE_TAGS)[1], "2026-09-30")
        self.assertGreater(increase, 0)
        self.assertEqual(self.run_check(doc(GROWING, acquiree(increase * 0.6)))[0], "ACQUISITION_DRIVEN")
        self.assertIsNone(self.run_check(doc(GROWING, acquiree(increase * 0.4)))[0])
        self.assertIsNone(self.run_check(doc(GROWING, acquiree(increase, filed="2026-12-20")))[0])   # filed after the day: invisible (point in time)

    def test_a_quarter_on_quarter_jump_is_flagged_never_excluded(self):
        step = [100e6, 105e6, 110e6, 120e6, 125e6, 130e6, 210e6, 230e6]   # +62 % in one quarter
        reason, flags = self.run_check(doc(step))
        self.assertIsNone(reason)
        self.assertIn("REVENUE_STEP_CHANGE", flags)
        self.assertNotIn("REVENUE_STEP_CHANGE", self.run_check(doc(GROWING))[1])

    def test_item_2_01_without_a_quantity_is_flagged_not_excluded(self):
        self.assertEqual(self.run_check(doc(GROWING), k8=[["2026-05-14", "2.01,9.01", "x"]]), (None, ["ACQUISITION_UNQUANTIFIED"]))
        self.assertEqual(self.run_check(doc(GROWING), k8=[["2024-01-02", "2.01", "x"]]), (None, []))   # older than 4 quarters

    def test_a_sub_line_revenue_concept_fails(self):
        ni = rows([300e6] * 8, "NetIncomeLoss")                       # CPT-like: net income above 1.5 times the reported revenue
        self.assertEqual(self.run_check(doc(GROWING, ni))[0], "REVENUE_CONCEPT_PARTIAL")
        gp = rows([v * 1.2 for v in GROWING], "GrossProfit")
        self.assertEqual(self.run_check(doc(GROWING, gp))[0], "REVENUE_CONCEPT_PARTIAL")
        self.assertIsNone(self.run_check(doc(GROWING, rows([v * 0.2 for v in GROWING], "NetIncomeLoss")))[0])

    def test_future_filed_quarters_do_not_leak_before_their_filed_date(self):
        # 2026-09-30 filed 2026-11-04; a later 2026-12-31 quarter filed 2027-02-01 jumps +200% QoQ and would trigger REVENUE_STEP_CHANGE + high RD if leaked
        d = doc(GROWING)
        rev_rows = d["facts"]["us-gaap"]["Revenues"]["units"]["USD"]
        rev_rows.append({"start": "2026-10-01", "end": "2026-12-31", "val": 900e6, "accn": "0000000000-27-000001", "fy": 2027, "fp": "Q", "form": "10-Q", "filed": "2027-02-01"})
        rd = rows([10e6] * 7 + [200e6], "ResearchAndDevelopmentExpense")
        rd["ResearchAndDevelopmentExpense"]["units"]["USD"][-1]["filed"] = "2027-02-01"
        d["facts"]["us-gaap"].update(rd)
        early_day = date(2026, 12, 1)
        m = t11.facts_metrics(d, 1, early_day)
        self.assertEqual(m["quarter_end"], "2026-09-30")
        self.assertLess(m["rd_ratio"], 0.1)
        reason, flags = pq.check(d, m, None, early_day, CFG)
        self.assertIsNone(reason)
        self.assertNotIn("REVENUE_STEP_CHANGE", flags)

    def test_non_usd_revenue_is_rejected_and_cash_acquisition_spend_flags_unquantified(self):
        cad = {"cik": 1, "facts": {"us-gaap": {"Revenues": {"units": {"CAD": rows(GROWING)["Revenues"]["units"]["USD"]}}}}}
        self.assertEqual(self.run_check(cad)[0], "REVENUE_UNIT_NON_USD")
        spend = {"PaymentsToAcquireBusinessesNetOfCashAcquired": {"units": {"USD": [{"start": "2026-01-01", "end": "2026-09-30", "val": 120e6, "filed": "2026-11-05", "form": "10-Q"}]}}}
        reason, flags = self.run_check(doc(GROWING, spend))
        self.assertIsNone(reason)
        self.assertIn("ACQUISITION_UNQUANTIFIED", flags)
        self.assertNotIn("ACQUISITION_UNKNOWN", flags)


class SharedTagChoice(unittest.TestCase):
    def test_a_sub_line_tag_does_not_beat_the_full_revenue_series(self):
        d = {"cik": 1, "facts": {"us-gaap": {**rows([3e6] * 8, "Revenues"), **rows(GROWING, "RevenueFromContractWithCustomerExcludingAssessedTax")}}}
        tag, series = top._quarter_series(d, top.REVENUE_TAGS)
        self.assertEqual(tag, "us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax")
        self.assertEqual(sum(series[e]["val"] for e in sorted(series)[-4:]), sum(GROWING[-4:]))

    def test_usd_tag_beats_a_larger_non_usd_tag(self):
        twd_rows = {"Revenues": {"units": {"TWD": rows([v * 30 for v in GROWING])["Revenues"]["units"]["USD"]}}}
        d = {"cik": 1, "facts": {"us-gaap": {**twd_rows, **rows(GROWING, "RevenueFromContractWithCustomerExcludingAssessedTax")}}}
        tag, series = top._quarter_series(d, top.REVENUE_TAGS)
        self.assertEqual(tag, "us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax")
        self.assertEqual(series["2026-09-30"]["unit"], "USD")

    def test_a_stale_tag_is_out_of_the_window_whatever_its_size(self):
        old = rows([500e6] * 8, "SalesRevenueNet", ends=["2022-12-31", "2023-03-31", "2023-06-30", "2023-09-30", "2023-12-31", "2024-03-31", "2024-06-30", "2024-09-30"])
        d = {"cik": 1, "facts": {"us-gaap": {**old, **rows(GROWING, "Revenues")}}}
        self.assertEqual(top._quarter_series(d, top.REVENUE_TAGS)[0], "us-gaap:Revenues")


class GateOrder(unittest.TestCase):
    def test_quality_reason_comes_after_a_pending_target_and_before_dilution(self):
        limits = {"dilution_broken_pct": 20.0, "atm_block_pct_of_market_cap": 50.0}
        m = {"stale": False, "shares_yoy": 0.5}
        liq = {"price_ok": True, "dv_ok": True}
        self.assertEqual(dp.gate_reason(m, True, None, liq, None, limits, CFG, "YOY_NOT_CONFIRMED_2Q"), "DEAL_PENDING_TARGET")
        self.assertEqual(dp.gate_reason(m, False, None, liq, None, limits, CFG, "YOY_NOT_CONFIRMED_2Q"), "YOY_NOT_CONFIRMED_2Q")
        self.assertEqual(dp.gate_reason(m, False, None, liq, None, limits, CFG, None), "DILUTION_BLOCK")


if __name__ == "__main__":
    unittest.main()
