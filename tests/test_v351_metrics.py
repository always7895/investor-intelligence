"""v3.5.1 M1: each formula of scripts/v351_metrics.py on synthetic companyfacts, including negative equity, negative EBITDA and a missing CapEx."""
from __future__ import annotations

import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import v351_metrics as m  # noqa: E402

TODAY = date(2026, 11, 29)
FY25, FY23 = ("2025-01-01", "2025-12-31"), ("2023-01-01", "2023-12-31")
YTD26, YTD25 = ("2026-01-01", "2026-09-30"), ("2025-01-01", "2025-09-30")
REV = "RevenueFromContractWithCustomerExcludingAssessedTax"


def facts(flows, stocks, end="2026-09-30", form="10-Q"):
    g: dict = {}
    for tag, per in flows.items():
        g[tag] = {"units": {"USD": [{"start": s, "end": e, "val": v, "form": "10-K" if e.endswith("12-31") else "10-Q", "filed": "2026-10-30"} for (s, e), v in per.items()]}}
    for tag, v in stocks.items():
        g[tag] = {"units": {"USD": [{"end": end, "val": v, "form": form, "filed": "2026-10-30"}]}}
    return {"facts": {"us-gaap": g}}


def flows(**over):
    base = {
        REV: {FY23: 1000.0, FY25: 1440.0, YTD26: 1200.0, YTD25: 1000.0},
        "OperatingIncomeLoss": {FY25: 300.0, YTD26: 300.0, YTD25: 200.0},
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest": {FY25: 280.0, YTD26: 280.0, YTD25: 180.0},
        "IncomeTaxExpenseBenefit": {FY25: 56.0, YTD26: 56.0, YTD25: 36.0},
        "NetIncomeLoss": {FY25: 224.0, YTD26: 224.0, YTD25: 144.0},
        "DepreciationDepletionAndAmortization": {FY25: 100.0, YTD26: 80.0, YTD25: 70.0},
        "NetCashProvidedByUsedInOperatingActivities": {FY25: 400.0, YTD26: 330.0, YTD25: 280.0},
        "PaymentsToAcquirePropertyPlantAndEquipment": {FY25: 150.0, YTD26: 120.0, YTD25: 100.0},
    }
    base.update(over)
    return {k: v for k, v in base.items() if v is not None}


STOCKS = {"Assets": 2000.0, "Liabilities": 800.0, "StockholdersEquity": 1200.0, "CashAndCashEquivalentsAtCarryingValue": 200.0,
          "LongTermDebtNoncurrent": 400.0, "DebtCurrent": 100.0}


class Formulas(unittest.TestCase):
    def test_every_formula_on_a_ytd_quarter(self):
        # TTM = FY25 + YTD26 - YTD25: revenue 1640, operating income 400, pretax 380, tax 76 (20 %), net income 304, D&A 110, CFO 450, CapEx 170
        got = m.compute(facts(flows(), STOCKS), None, TODAY)
        self.assertEqual(got["roic"], [round(400 * 0.8 / (500 + 1200 - 200) * 100, 1), "2026-09-30", "2026-10-30"])
        self.assertEqual(got["roe"][0], round(304 / 1200 * 100, 1))
        self.assertEqual(got["dr"][0], 40.0)
        self.assertEqual(got["nde"][0], round((500 - 200) / (400 + 110), 2))
        self.assertEqual(got["fcf"][0], 280)
        self.assertEqual(got["fm"][0], round(280 / 1640 * 100, 1))
        self.assertEqual(got["rc"][:2], [round(((1440 / 1000) ** 0.5 - 1) * 100, 1), "2025-12-31"])
        self.assertEqual((got["r2"], got["pc"]), ("NO_PRICE_ROW", "NO_PREPAYMENTS"))
        self.assertTrue(all(isinstance(v, str) or len(v) == 3 for v in got.values()))

    def test_an_annual_filing_is_its_own_ttm(self):
        only_fy = {t: {k: v for k, v in per.items() if k == FY25} for t, per in flows().items()}
        got = m.compute(facts(only_fy, STOCKS, end="2025-12-31", form="10-K"), None, date(2026, 3, 1))
        self.assertEqual(got["fcf"][0], 250)
        self.assertEqual(got["rc"], "REVENUE_HISTORY_UNDER_2Y")   # FY23 was filtered out of this fixture

    def test_two_year_revenue_needs_the_fiscal_year_two_back(self):
        short = flows(**{REV: {FY25: 1440.0, YTD26: 1200.0, YTD25: 1000.0}})
        self.assertEqual(m.compute(facts(short, STOCKS), None, TODAY)["rc"], "REVENUE_HISTORY_UNDER_2Y")

    def test_negative_equity(self):
        got = m.compute(facts(flows(), {**STOCKS, "StockholdersEquity": -300.0}), None, TODAY)
        self.assertEqual((got["roe"], got["roic"]), ("EQUITY_NONPOSITIVE", "INVESTED_CAPITAL_NONPOSITIVE"))   # 500 - 300 - 200 = 0
        covered = m.compute(facts(flows(), {**STOCKS, "StockholdersEquity": -100.0}), None, TODAY)   # debt still funds capital: a value
        self.assertEqual(covered["roic"][0], round(400 * 0.8 / (500 - 100 - 200) * 100, 1))
        self.assertEqual(covered["dr"][0], 40.0)

    def test_negative_ebitda_is_a_reason_and_net_cash_a_negative_ratio(self):
        loss = flows(OperatingIncomeLoss={FY25: -300.0, YTD26: -200.0, YTD25: -100.0})
        got = m.compute(facts(loss, STOCKS), None, TODAY)
        self.assertEqual(got["nde"], "EBITDA_NONPOSITIVE")   # -400 + 110
        self.assertLess(got["roic"][0], 0)   # a loss is a negative ROIC, not a missing one
        rich = m.compute(facts(flows(), {**STOCKS, "CashAndCashEquivalentsAtCarryingValue": 900.0}), None, TODAY)
        self.assertEqual(rich["nde"][0], round((500 - 900) / 510, 2))

    def test_missing_capex_is_never_read_as_zero(self):
        self.assertEqual({m.compute(facts(flows(PaymentsToAcquirePropertyPlantAndEquipment=None), STOCKS), None, TODAY)[k] for k in ("fcf", "fm")}, {"NO_CAPEX_TAG"})
        self.assertEqual({m.compute(facts(flows(NetCashProvidedByUsedInOperatingActivities=None), STOCKS), None, TODAY)[k] for k in ("fcf", "fm")}, {"NO_CFO_TTM"})

    def test_an_incomplete_ytd_is_a_reason_not_a_wrong_number(self):
        got = m.compute(facts(flows(OperatingIncomeLoss={FY25: 300.0, YTD26: 300.0}), STOCKS), None, TODAY)   # no prior-year YTD
        self.assertEqual((got["roic"], got["nde"]), ("NO_OPERATING_INCOME_TTM", "NO_OPERATING_INCOME_TTM"))

    def test_liabilities_fall_back_to_assets_minus_equity(self):
        no_liab = {k: v for k, v in STOCKS.items() if k != "Liabilities"}
        self.assertEqual(m.compute(facts(flows(), no_liab), None, TODAY)["dr"][0], 40.0)
        self.assertEqual(m.compute(facts(flows(), {k: v for k, v in no_liab.items() if k != "StockholdersEquity"}), None, TODAY)["dr"], "NO_LIABILITIES")

    def test_the_liabilities_fallback_does_not_count_noncontrolling_interest_as_a_liability(self):
        # R30 F6: Assets 2000, parent equity 1000, NCI 200 -> liabilities 800 (40 %), not 1000 (50 %)
        stocks = {k: v for k, v in STOCKS.items() if k not in ("Liabilities", "StockholdersEquity")}
        stocks.update(StockholdersEquity=1000.0, StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest=1200.0)
        self.assertEqual(m.compute(facts(flows(), stocks), None, TODAY)["dr"][0], 40.0)

    def test_only_annual_and_quarterly_filings_feed_a_metric(self):
        doc = facts(flows(), STOCKS)
        for row in doc["facts"]["us-gaap"]["OperatingIncomeLoss"]["units"]["USD"]:
            row["form"] = "DEF 14A"
        self.assertEqual(m.compute(doc, None, TODAY)["roic"], "NO_OPERATING_INCOME_TTM")

    def test_no_us_gaap_no_balance_sheet_and_stale_facts(self):
        for doc, why in ((None, "NO_FACTS_FILE"), ({"facts": {"ifrs-full": {}}}, "NO_US_GAAP_FACTS"), ({"facts": {"us-gaap": {"Revenues": {}}}}, "NO_BALANCE_SHEET")):
            self.assertEqual({v for k, v in m.compute(doc, None, TODAY).items() if k != "r2"}, {why})
        self.assertEqual(m.compute(facts(flows(), STOCKS), None, date(2029, 1, 1))["dr"], "FACTS_STALE")   # v3.5.8 U8: a filer is stale after 800 days (was 400)

    def test_an_old_tag_never_feeds_a_current_figure(self):
        # R30 F4: the newest revenue tag holds only a 3-month quarter; SalesRevenueNet ended in 2017. Its old fiscal year used to become the TTM and gave FCF margin 380 %.
        quarter = {("2026-07-01", "2026-09-30"): 500.0}
        old_fy = {("2015-01-01", "2015-12-31"): 100.0, ("2017-01-01", "2017-12-31"): 150.0}
        got = m.compute(facts(flows(**{REV: quarter, "SalesRevenueNet": old_fy}), STOCKS), None, TODAY, {"amount": 164.0, "as_of": "2026-09-30", "deposits": 0})
        self.assertEqual((got["fm"], got["pc"]), ("NO_REVENUE_TTM", "NO_REVENUE_TTM"))
        self.assertEqual(got["fcf"][0], 280)                       # the CFO and CapEx TTMs are current and stay
        self.assertEqual(got["rc"], "REVENUE_FY_STALE")
        # a stale D&A tag cannot feed net debt / EBITDA either
        stale_da = flows(DepreciationDepletionAndAmortization=None, DepreciationAndAmortization={("2015-01-01", "2015-12-31"): 90.0})
        self.assertEqual(m.compute(facts(stale_da, STOCKS), None, TODAY)["nde"], "NO_DA_TTM")
        # the current tag still wins and a TTM two weeks off the balance date is accepted
        self.assertEqual(m.compute(facts(flows(), STOCKS), None, TODAY)["fm"][0], round(280 / 1640 * 100, 1))

    def test_metrics_that_combine_ttms_need_the_same_period_end(self):
        # R31 G3: after a tag switch CapEx stops at Q2 while CFO runs to Q3; both are inside 100 days of the balance date, but they are not one period
        q2 = {("2025-01-01", "2025-12-31"): 150.0, ("2026-01-01", "2026-06-30"): 80.0, ("2025-01-01", "2025-06-30"): 60.0}
        got = m.compute(facts(flows(PaymentsToAcquirePropertyPlantAndEquipment=q2), STOCKS), None, TODAY)
        self.assertEqual((got["fcf"], got["fm"]), ("TTM_PERIOD_MISMATCH", "TTM_PERIOD_MISMATCH"))
        # revenue to Q2 against CFO / CapEx to Q3: FCF stands, the margin does not
        rev_q2 = {("2023-01-01", "2023-12-31"): 1000.0, ("2025-01-01", "2025-12-31"): 1440.0, ("2026-01-01", "2026-06-30"): 700.0, ("2025-01-01", "2025-06-30"): 600.0}
        got = m.compute(facts(flows(**{REV: rev_q2}), STOCKS), None, TODAY, {"amount": 164.0, "as_of": "2026-09-30", "deposits": 0})
        self.assertEqual((got["fcf"][0], got["fm"], got["pc"]), (280, "TTM_PERIOD_MISMATCH", "TTM_PERIOD_MISMATCH"))
        # operating income to Q2 against the balance sheet of Q3: NOPAT and capital are not one period; D&A to Q3 against it neither
        oi_q2 = {("2025-01-01", "2025-12-31"): 300.0, ("2026-01-01", "2026-06-30"): 150.0, ("2025-01-01", "2025-06-30"): 100.0}
        got = m.compute(facts(flows(OperatingIncomeLoss=oi_q2), STOCKS), None, TODAY)
        self.assertEqual((got["roic"], got["nde"]), ("TTM_PERIOD_MISMATCH", "TTM_PERIOD_MISMATCH"))
        ni_q2 = {("2025-01-01", "2025-12-31"): 224.0, ("2026-01-01", "2026-06-30"): 100.0, ("2025-01-01", "2025-06-30"): 80.0}
        self.assertEqual(m.compute(facts(flows(NetIncomeLoss=ni_q2), STOCKS), None, TODAY)["roe"], "TTM_PERIOD_MISMATCH")
        # the same end within a week is one period (a 52/53-week year end next to a calendar balance date)
        near = {("2025-01-01", "2025-12-31"): 150.0, ("2026-01-01", "2026-09-27"): 120.0, ("2025-01-01", "2025-09-27"): 100.0}
        self.assertEqual(m.compute(facts(flows(PaymentsToAcquirePropertyPlantAndEquipment=near), STOCKS), None, TODAY)["fcf"][0], 280)

    def test_two_year_price_return_comes_from_the_price_cache(self):
        row = {"price_state": "QUOTED", "cagr_2y": 0.5736, "asof": "2026-11-27", "long_term_basis": "TWO_YEAR"}
        self.assertEqual(m.compute(None, row, TODAY)["r2"], [57.4, "2026-11-27", "2026-11-27"])
        self.assertEqual(m.compute(None, {**row, "cagr_2y": None}, TODAY)["r2"], "PRICE_HISTORY_UNDER_2Y")
        self.assertEqual(m.compute(None, {**row, "price_state": "NO_QUOTE"}, TODAY)["r2"], "NO_QUOTE")
        # R30 F5: T05 names the real cause when it leaves cagr_2y empty
        self.assertEqual(m.compute(None, {**row, "cagr_2y": None, "return_reasons": {"cagr_2y": "DISTRIBUTION_IN_WINDOW"}}, TODAY)["r2"], "DISTRIBUTION_IN_WINDOW")
        self.assertEqual(m.compute(None, {**row, "cagr_2y": None, "ret_2y": -1.0}, TODAY)["r2"], "TWO_YEAR_RETURN_BELOW_MINUS_100")
        self.assertEqual(m.compute(None, {**row, "cagr_2y": None, "return_reasons": {"cagr_2y": "lowercase junk"}}, TODAY)["r2"], "PRICE_HISTORY_UNDER_2Y")

    def test_prepayment_coverage_is_against_ttm_revenue(self):
        got = m.compute(facts(flows(), STOCKS), None, TODAY, {"amount": 164.0, "as_of": "2026-09-30", "deposits": 0})
        self.assertEqual(got["pc"][:2], [10.0, "2026-09-30"])

    def test_prepayment_uses_the_revenue_ttm_ending_at_the_deposit_date(self):
        # v3.5.6 K1 (ALAB-like): the deposit is reported at Q2 while the balance sheet is Q3; revenue TTM at Q2 = 1440 + 600 - 500 = 1540
        both = {**flows()[REV], ("2026-01-01", "2026-06-30"): 600.0, ("2025-01-01", "2025-06-30"): 500.0}
        got = m.compute(facts(flows(**{REV: both}), STOCKS), None, TODAY, {"amount": 154.0, "as_of": "2026-06-30", "deposits": 0})
        self.assertEqual(got["pc"][:2], [10.0, "2026-06-30"])
        # v3.5.7 N5: a deposit tag that stopped long before the balance date is divided by the revenue TTM ending at ITS date (the cell's period end says which; the Worker words it 「截至 YYYY-MM，其後未申報」)
        got = m.compute(facts(flows(), STOCKS), None, TODAY, {"amount": 154.0, "as_of": "2025-12-31", "deposits": 0})
        self.assertEqual(got["pc"][:2], [10.7, "2025-12-31"])
        # no revenue TTM can end at the deposit date (Q1 pieces absent): the flag stays
        got = m.compute(facts(flows(), STOCKS), None, TODAY, {"amount": 154.0, "as_of": "2026-03-31", "deposits": 0})
        self.assertEqual(got["pc"], "TTM_PERIOD_MISMATCH")

    def test_build_isolates_an_unreadable_file_and_a_missing_one(self):
        good = facts(flows(), STOCKS)

        class P:
            def __init__(self, ok):
                self.ok = ok

            def is_file(self):
                return True

        def load(p):
            if not p.ok:
                raise ValueError("bad json")
            return good

        out = m.build(["aaa", "bbb", "ccc"], {"AAA": ("1", P(True)), "BBB": ("2", P(False))}, None, TODAY, load=load)
        self.assertIsInstance(out["AAA"]["dr"], list)
        self.assertEqual((out["BBB"]["dr"], out["CCC"]["dr"]), ("NO_FACTS_FILE", "NO_FACTS_FILE"))


if __name__ == "__main__":
    unittest.main()
