"""v3.5.1 M1: each formula of scripts/v351_metrics.py on synthetic companyfacts."""
from __future__ import annotations

import sys, unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import v351_metrics as m  # noqa: E402

TODAY = date(2026, 11, 29)
FY25, FY23, YTD26, YTD25 = ("2025-01-01", "2025-12-31"), ("2023-01-01", "2023-12-31"), ("2026-01-01", "2026-09-30"), ("2025-01-01", "2025-09-30")
REV = "RevenueFromContractWithCustomerExcludingAssessedTax"
STOCKS = {"Assets": 2000.0, "Liabilities": 800.0, "StockholdersEquity": 1200.0, "CashAndCashEquivalentsAtCarryingValue": 200.0, "LongTermDebtNoncurrent": 400.0, "DebtCurrent": 100.0}

def facts(flows, stocks, end="2026-09-30", form="10-Q"):
    g = {t: {"units": {"USD": [{"start": s, "end": e, "val": v, "form": "10-K" if e.endswith("12-31") else "10-Q", "filed": "2026-10-30"} for (s, e), v in per.items()]}} for t, per in flows.items()}
    for t, v in stocks.items(): g[t] = {"units": {"USD": [{"end": end, "val": v, "form": form, "filed": "2026-10-30"}]}}
    return {"facts": {"us-gaap": g}}

def flows(**over):
    base = {REV: {FY23: 1000.0, FY25: 1440.0, YTD26: 1200.0, YTD25: 1000.0}, "OperatingIncomeLoss": {FY25: 300.0, YTD26: 300.0, YTD25: 200.0},
            "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest": {FY25: 280.0, YTD26: 280.0, YTD25: 180.0},
            "IncomeTaxExpenseBenefit": {FY25: 56.0, YTD26: 56.0, YTD25: 36.0}, "NetIncomeLoss": {FY25: 224.0, YTD26: 224.0, YTD25: 144.0},
            "DepreciationDepletionAndAmortization": {FY25: 100.0, YTD26: 80.0, YTD25: 70.0}, "NetCashProvidedByUsedInOperatingActivities": {FY25: 400.0, YTD26: 330.0, YTD25: 280.0},
            "PaymentsToAcquirePropertyPlantAndEquipment": {FY25: 150.0, YTD26: 120.0, YTD25: 100.0}, **over}
    return {k: v for k, v in base.items() if v is not None}

class Formulas(unittest.TestCase):
    def test_ytd_annual_and_short_revenue(self):
        got = m.compute(facts(flows(), STOCKS), None, TODAY)
        self.assertEqual((got["roic"], got["roe"][0], got["dr"][0], got["nde"][0], got["fcf"][0], got["fm"][0], got["rc"][:2], got["r2"], got["pc"]),
                         ([round(400 * 0.8 / 1500 * 100, 1), "2026-09-30", "2026-10-30"], round(304 / 1200 * 100, 1), 40.0, round(300 / 510, 2), 280, round(280 / 1640 * 100, 1), [round(((1440 / 1000) ** 0.5 - 1) * 100, 1), "2025-12-31"], "NO_PRICE_ROW", "NO_PREPAYMENTS"))
        self.assertTrue(all(isinstance(v, str) or len(v) == 3 for v in got.values()))
        only_fy = {t: {k: v for k, v in per.items() if k == FY25} for t, per in flows().items()}
        g_fy = m.compute(facts(only_fy, STOCKS, end="2025-12-31", form="10-K"), None, date(2026, 3, 1))
        self.assertEqual((g_fy["fcf"][0], g_fy["rc"], m.compute(facts(flows(**{REV: {FY25: 1440.0, YTD26: 1200.0, YTD25: 1000.0}}), STOCKS), None, TODAY)["rc"]), (250, "REVENUE_HISTORY_UNDER_2Y", "REVENUE_HISTORY_UNDER_2Y"))
    def test_edge_cases_and_fallbacks(self):
        neg = m.compute(facts(flows(), {**STOCKS, "StockholdersEquity": -300.0}), None, TODAY)
        cov = m.compute(facts(flows(), {**STOCKS, "StockholdersEquity": -100.0}), None, TODAY)
        loss = m.compute(facts(flows(OperatingIncomeLoss={FY25: -300.0, YTD26: -200.0, YTD25: -100.0}), STOCKS), None, TODAY)
        rich = m.compute(facts(flows(), {**STOCKS, "CashAndCashEquivalentsAtCarryingValue": 900.0}), None, TODAY)
        self.assertEqual((neg["roe"], neg["roic"], cov["roic"][0], cov["dr"][0], loss["nde"], rich["nde"][0]), ("EQUITY_NONPOSITIVE", "INVESTED_CAPITAL_NONPOSITIVE", round(400 * 0.8 / 200 * 100, 1), 40.0, "EBITDA_NONPOSITIVE", round((500 - 900) / 510, 2)))
        self.assertLess(loss["roic"][0], 0)
        for tag, why in (("PaymentsToAcquirePropertyPlantAndEquipment", "NO_CAPEX_TAG"), ("NetCashProvidedByUsedInOperatingActivities", "NO_CFO_TTM")):
            self.assertEqual({m.compute(facts(flows(**{tag: None}), STOCKS), None, TODAY)[k] for k in ("fcf", "fm")}, {why})
        inc = m.compute(facts(flows(OperatingIncomeLoss={FY25: 300.0, YTD26: 300.0}), STOCKS), None, TODAY)
        self.assertEqual((inc["roic"], inc["nde"]), ("NO_OPERATING_INCOME_TTM", "NO_OPERATING_INCOME_TTM"))
        no_liab = {k: v for k, v in STOCKS.items() if k != "Liabilities"}
        nci = {**{k: v for k, v in no_liab.items() if k != "StockholdersEquity"}, "StockholdersEquity": 1000.0, "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest": 1200.0}
        self.assertEqual((m.compute(facts(flows(), no_liab), None, TODAY)["dr"][0], m.compute(facts(flows(), {k: v for k, v in no_liab.items() if k != "StockholdersEquity"}), None, TODAY)["dr"], m.compute(facts(flows(), nci), None, TODAY)["dr"][0]), (40.0, "NO_LIABILITIES", 40.0))
        doc = facts(flows(), STOCKS)
        for r in doc["facts"]["us-gaap"]["OperatingIncomeLoss"]["units"]["USD"]: r["form"] = "DEF 14A"
        self.assertEqual(m.compute(doc, None, TODAY)["roic"], "NO_OPERATING_INCOME_TTM")
        for d, why in ((None, "NO_FACTS_FILE"), ({"facts": {"ifrs-full": {}}}, "NO_US_GAAP_FACTS"), ({"facts": {"us-gaap": {"Revenues": {}}}}, "NO_BALANCE_SHEET")):
            self.assertEqual({v for k, v in m.compute(d, None, TODAY).items() if k != "r2"}, {why})
        self.assertEqual(m.compute(facts(flows(), STOCKS), None, date(2029, 1, 1))["dr"], "FACTS_STALE")
    def test_stale_tags_period_mismatch_r2_prepayments_and_build(self):
        got = m.compute(facts(flows(**{REV: {("2026-07-01", "2026-09-30"): 500.0}, "SalesRevenueNet": {("2015-01-01", "2015-12-31"): 100.0, ("2017-01-01", "2017-12-31"): 150.0}}), STOCKS), None, TODAY, {"amount": 164.0, "as_of": "2026-09-30", "deposits": 0})
        self.assertEqual((got["fm"], got["pc"], got["fcf"][0], got["rc"]), ("NO_REVENUE_TTM", "NO_REVENUE_TTM", 280, "REVENUE_FY_STALE"))
        self.assertEqual(m.compute(facts(flows(DepreciationDepletionAndAmortization=None, DepreciationAndAmortization={("2015-01-01", "2015-12-31"): 90.0}), STOCKS), None, TODAY)["nde"], "NO_DA_TTM")
        q2 = lambda v1, v2, v3: {("2025-01-01", "2025-12-31"): v1, ("2026-01-01", "2026-06-30"): v2, ("2025-01-01", "2025-06-30"): v3}
        g_c = m.compute(facts(flows(PaymentsToAcquirePropertyPlantAndEquipment=q2(150.0, 80.0, 60.0)), STOCKS), None, TODAY)
        g_r = m.compute(facts(flows(**{REV: {("2023-01-01", "2023-12-31"): 1000.0, **q2(1440.0, 700.0, 600.0)}}), STOCKS), None, TODAY, {"amount": 164.0, "as_of": "2026-09-30", "deposits": 0})
        g_o = m.compute(facts(flows(OperatingIncomeLoss=q2(300.0, 150.0, 100.0)), STOCKS), None, TODAY)
        g_n = m.compute(facts(flows(NetIncomeLoss=q2(224.0, 100.0, 80.0)), STOCKS), None, TODAY)
        near = {("2025-01-01", "2025-12-31"): 150.0, ("2026-01-01", "2026-09-27"): 120.0, ("2025-01-01", "2025-09-27"): 100.0}
        self.assertEqual((g_c["fcf"], g_c["fm"], g_r["fcf"][0], g_r["fm"], g_r["pc"], g_o["roic"], g_o["nde"], g_n["roe"], m.compute(facts(flows(PaymentsToAcquirePropertyPlantAndEquipment=near), STOCKS), None, TODAY)["fcf"][0]), ("TTM_PERIOD_MISMATCH", "TTM_PERIOD_MISMATCH", 280, "TTM_PERIOD_MISMATCH", "TTM_PERIOD_MISMATCH", "TTM_PERIOD_MISMATCH", "TTM_PERIOD_MISMATCH", "TTM_PERIOD_MISMATCH", 280))
        px = {"price_state": "QUOTED", "cagr_2y": 0.5736, "asof": "2026-11-27", "long_term_basis": "TWO_YEAR"}
        for kw, exp in (({}, [57.4, "2026-11-27", "2026-11-27"]), ({"cagr_2y": None}, "PRICE_HISTORY_UNDER_2Y"), ({"price_state": "NO_QUOTE"}, "NO_QUOTE"), ({"cagr_2y": None, "return_reasons": {"cagr_2y": "DISTRIBUTION_IN_WINDOW"}}, "DISTRIBUTION_IN_WINDOW"), ({"cagr_2y": None, "ret_2y": -1.0}, "TWO_YEAR_RETURN_BELOW_MINUS_100"), ({"cagr_2y": None, "return_reasons": {"cagr_2y": "lowercase junk"}}, "PRICE_HISTORY_UNDER_2Y")):
            self.assertEqual(m.compute(None, {**px, **kw}, TODAY)["r2"], exp)
        both = {**flows()[REV], ("2026-01-01", "2026-06-30"): 600.0, ("2025-01-01", "2025-06-30"): 500.0}
        self.assertEqual((m.compute(facts(flows(), STOCKS), None, TODAY, {"amount": 164.0, "as_of": "2026-09-30", "deposits": 0})["pc"][:2], m.compute(facts(flows(**{REV: both}), STOCKS), None, TODAY, {"amount": 154.0, "as_of": "2026-06-30", "deposits": 0})["pc"][:2], m.compute(facts(flows(), STOCKS), None, TODAY, {"amount": 154.0, "as_of": "2025-12-31", "deposits": 0})["pc"][:2], m.compute(facts(flows(), STOCKS), None, TODAY, {"amount": 154.0, "as_of": "2026-03-31", "deposits": 0})["pc"]), ([10.0, "2026-09-30"], [10.0, "2026-06-30"], [10.7, "2025-12-31"], "TTM_PERIOD_MISMATCH"))
        class P:
            def __init__(self, ok): self.ok = ok
            def is_file(self): return True
        good = facts(flows(), STOCKS)
        out = m.build(["aaa", "bbb", "ccc"], {"AAA": ("1", P(True)), "BBB": ("2", P(False))}, None, TODAY, load=lambda p: good if p.ok else (_ for _ in ()).throw(ValueError("bad json")))
        self.assertTrue(isinstance(out["AAA"]["dr"], list) and (out["BBB"]["dr"], out["CCC"]["dr"]) == ("NO_FACTS_FILE", "NO_FACTS_FILE"))

if __name__ == "__main__": unittest.main()
