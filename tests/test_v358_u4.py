"""v3.5.8 U4: every displayed field is a number or a labelled substitute number. Offline, synthetic inputs."""
from __future__ import annotations

import json
import math
import shutil
import sys
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import build_t05_prices_fx as t05  # noqa: E402
import estimate_ladders as el  # noqa: E402
import sec_core_b33 as b33  # noqa: E402
import v342_sec_seal as seal  # noqa: E402
import v345_view_models as vm  # noqa: E402
import v349_seal_blocks as blocks  # noqa: E402
import v351_metrics as mx  # noqa: E402
import v358_u4 as u4  # noqa: E402

TODAY = date(2026, 12, 1)


def closes(n, start=100.0, step=1.0):
    return [start + i * step for i in range(n)]


class OptionPriorityTests(unittest.TestCase):
    def test_us_top20_then_other_us_then_cohort_non_us_then_other_stockholm(self):
        report = {"ranks": [{"ticker": "BBB"}, {"ticker": "AAA"}], "universe": [{"ticker": t} for t in ("AAA", "BBB", "CCC", "SIVE.ST", "2330.TW")]}
        keys = ["ZZZ.ST", "SIVE.ST", "CCC", "AAA", "ADR", "BBB", "2330.TW", "ABB.ST"]
        self.assertEqual(seal.option_priority(report, keys), ["BBB", "AAA", "ADR", "CCC", "2330.TW", "SIVE.ST", "ABB.ST", "ZZZ.ST"])


class HistoricalVolatilityTests(unittest.TestCase):
    def test_hv_from_closes_is_the_annualised_sample_stdev_of_log_returns(self):
        c = [100 * math.exp(0.01 * (-1) ** i) for i in range(30)]
        want = round(__import__("statistics").stdev([math.log(b / a) for a, b in zip(c[-22:], c[-21:])]) * math.sqrt(252) * 100, 1)
        self.assertEqual(u4.hv_from_closes(c, 252, 21), want)
        self.assertEqual(t05.hv_from_closes(c, 252, 21), want)            # the collector uses the same arithmetic
        self.assertIsNone(u4.hv_from_closes(c[:10], 252, 21))             # not enough closes
        self.assertIsNone(u4.hv_from_closes([1.0] * 5 + [0.0] * 20, 252, 21))   # a zero close is no close

    def test_blocks_prefer_daily_bars_then_the_row_hv30_then_26_weekly_closes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "data/cache/universe_prices/bars").mkdir(parents=True)
            bars = [[20260101 + i, c, c, 1000] for i, c in enumerate(100 * math.exp(0.02 * (-1) ** i) for i in range(30))]
            (root / "data/cache/universe_prices/bars/AAA.json").write_text(json.dumps(bars), encoding="utf-8")
            weekly = [[f"2026-01-{i + 1:02d}", c] for i, c in enumerate(100 * math.exp(0.05 * (-1) ** i) for i in range(30))]
            prices = {"symbols": {"AAA": {"price_state": "QUOTED", "price": 120.5, "currency": "USD", "closes_w": weekly},
                                  "KRW1.KS": {"price_state": "QUOTED", "price": 1000.0, "currency": "KRW", "hv30": 55.5, "closes_w": weekly},
                                  "WWW.T": {"price_state": "QUOTED", "price": 3000.0, "currency": "JPY", "closes_w": weekly}}}
            got = u4.hv_blocks(root, prices, ["AAA", "KRW1.KS", "WWW.T", "NONE"])
        self.assertEqual((got["AAA"]["b"], got["AAA"]["p"], got["AAA"]["c"]), ("D", 120.5, "USD"))
        self.assertEqual((got["KRW1.KS"]["hv"], got["KRW1.KS"]["b"], got["KRW1.KS"]["c"]), (55.5, "D", "KRW"))
        self.assertEqual((got["WWW.T"]["b"], got["WWW.T"]["c"]), ("W", "JPY"))
        self.assertNotIn("NONE", got)
        cyc = u4.hv_cycle(got["WWW.T"], 7)
        self.assertEqual(cyc[:2], ["hv", 7])
        self.assertAlmostEqual(math.log(cyc[6] / 3000.0), got["WWW.T"]["hv"] / 100 * math.sqrt(7 / 365), delta=1e-3)   # the 1-sigma range is spot x exp(+/- HV x sqrt(days / 365))
        self.assertTrue(cyc[5] < 3000.0 < cyc[6])
        self.assertIsNone(u4.hv_cycle(None, 7))


def cyc(expiry, iv, bid=1.0, oi=500, role="BALANCED"):
    return {"expiry": expiry, "dte": 18, "suggestions": [{"role": role, "iv": iv, "delta": 0.3, "delta_basis": "QUOTED_IV", "bid": bid, "oi": oi}]}


class OptionBlockTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "config").mkdir()
        shutil.copy(ROOT / "config/public-options-provider-candidates.json", self.root / "config")
        (self.root / "config/option-adr-map-v1.json").write_text(json.dumps({"listings": {"2303.TW": {"adr": "UMC"}, "2330.TW": {"adr": "TSM"}}}), encoding="utf-8")
        self.bodies = {"v213:options:v2": json.dumps({"options": {
            "AAA": {"weekly": {"unavailable": "x"}, "monthly": cyc("2026-12-18", 0.5)},
            "BBB": {"weekly": {"unavailable": "x"}, "monthly": {"unavailable": "y"}},
            "UMC": {"weekly": cyc("2026-12-04", 0.4, bid=0.5, oi=300), "monthly": cyc("2026-12-18", 0.4, bid=0.0, oi=900)},
            "TSM": {"weekly": cyc("2026-12-04", 0.4, bid=0.5, oi=99)},
            "SIVE.ST": {"weekly": {"unavailable": "Nordic read failed"}, "monthly": {"unavailable": "Nordic read failed"}}}})}
        self.hv = {t: {"hv": 60.0, "b": "D", "p": 10.0, "c": "USD"} for t in ("AAA", "BBB", "2303.TW", "2330.TW", "SIVE.ST", "4062.T")}

    def test_without_hv_nothing_changes(self):
        got = blocks.options(self.root, self.bodies, ["AAA", "BBB", "4062.T"])
        self.assertEqual(got["AAA"]["w"], ["no", "x"])
        self.assertEqual(set(got["4062.T"]), {"r"})

    def test_weekly_without_a_quote_shows_the_nearest_monthly_else_the_hv30_range_monthly_without_a_quote_the_30_day_range(self):
        got = blocks.options(self.root, self.bodies, ["AAA", "BBB"], self.hv)
        self.assertEqual(got["AAA"]["w"], ["nm", "2026-12-18", 18, 0.5, 0.3, "QUOTED_IV"])
        self.assertEqual(got["AAA"]["m"][0], "ok")
        self.assertEqual(got["AAA"]["v"][:3], ["hv", 7, 60.0])                 # the standalone option card still needs the 7-day range beside the nearest monthly
        self.assertNotIn("v", got["BBB"])                                       # a weekly that already is the HV range carries no second copy
        self.assertEqual((got["BBB"]["w"][:3], got["BBB"]["m"][:3]), (["hv", 7, 60.0], ["hv", 30, 60.0]))
        self.assertLess(got["BBB"]["w"][5], 10.0)
        self.assertGreater(got["BBB"]["w"][6], 10.0)

    def test_a_non_us_name_keeps_its_rights_reason_and_takes_the_adr_chain_only_with_bid_and_oi_100_else_hv30(self):
        got = blocks.options(self.root, self.bodies, ["2303.TW", "2330.TW", "4062.T", "SIVE.ST"], self.hv)
        self.assertEqual(got["2303.TW"]["w"][:2], ["ok", "2026-12-04"])        # UMC weekly: bid 0.5, OI 300
        self.assertEqual((got["2303.TW"]["a"], got["2303.TW"]["m"][0]), ("UMC", "hv"))   # UMC monthly has no bid: the HV30 30-day range
        self.assertEqual((got["2330.TW"]["w"][0], got["2330.TW"]["m"][0], "a" in got["2330.TW"]), ("hv", "hv", False))   # TSM weekly OI 99: not enough
        self.assertEqual(got["4062.T"]["r"][0], "JP")
        self.assertEqual(got["4062.T"]["w"][0], "hv")                           # no ADR: the HV30 range in the local currency
        self.assertEqual(got["SIVE.ST"]["r"][0], "SE")

    def test_a_quoted_cycle_without_iv_carries_hv30_beside_it(self):
        self.bodies["v213:options:v2"] = json.dumps({"options": {"AAA": {"weekly": cyc("2026-12-04", None), "monthly": cyc("2026-12-18", 0.5)}}})
        got = blocks.options(self.root, self.bodies, ["AAA"], self.hv)
        self.assertEqual(got["AAA"]["h"], 60.0)


class RevenueGrowthTests(unittest.TestCase):
    def test_yoy_pick_takes_the_newest_period_and_names_its_method(self):
        fy = [("2024-12-31", 100.0), ("2025-12-31", 150.0)]
        q = [("2025-03-31", 30.0), ("2025-06-30", 35.0), ("2025-09-30", 40.0), ("2025-12-31", 45.0), ("2026-03-31", 60.0)]
        self.assertEqual(u4.yoy_pick(fy, q, TODAY), [100.0, "Q", "2026-03-31"])                  # quarter against the same quarter a year earlier
        self.assertEqual(u4.yoy_pick(fy, [], TODAY), [50.0, "A", "2025-12-31"])                  # two fiscal years
        self.assertEqual(u4.yoy_pick(fy[-1:], q[1:], TODAY), [round((35 + 40 + 45 + 60) / 150 * 100 - 100, 1), "T", "2026-03-31"])   # four quarters against the last fiscal year
        self.assertIsNone(u4.yoy_pick(fy[-1:], q[:2], TODAY))
        self.assertIsNone(u4.yoy_pick([], [], TODAY))

    def test_a_stale_pair_still_has_its_period_end_so_the_card_can_say_so(self):
        self.assertEqual(u4.yoy_pick([("2024-03-31", 10.0), ("2025-03-31", 12.0)], [], TODAY), [20.0, "A", "2025-03-31"])

    def test_taiwan_monthly_feed_gives_the_month_else_the_cumulative_figure(self):
        self.assertEqual(u4.tw_yoy({"latest_month": "2026-10", "monthly_yoy": 0.043006, "ytd_yoy": 0.035}), [4.3, "M", "2026-10"])
        self.assertEqual(u4.tw_yoy({"latest_month": "2026-10", "monthly_yoy": None, "ytd_yoy": 0.035}), [3.5, "C", "2026-10"])
        # the real parser output: the feed says 59.7 (percent), the parser stores 0.597, the card must say +59.7 %
        import nonus_revenue_t04a as t04a
        row = {"公司代號": "2330", "資料年月": "11510", "出表日期": "1151110", "營業收入-當月營收": "400000", "營業收入-上月營收": "380000", "營業收入-去年同月營收": "250000",
               "營業收入-去年同月增減(%)": "59.7098", "累計營業收入-當月累計營收": "3000000", "累計營業收入-去年累計營收": "2500000", "累計營業收入-前期比較增減(%)": "20.0"}
        parsed = t04a.parse_tw_monthly_feed(json.dumps([row], ensure_ascii=False).encode("utf-8"), source_id="TWSE", source_url=t04a.TWSE_MONTHLY_URL, symbols=["2330.TW"])["2330.TW"]
        self.assertEqual(u4.tw_yoy(parsed), [59.7, "M", "2026-10"])
        self.assertIsNone(u4.tw_yoy({"latest_month": "2026-10"}))
        self.assertIsNone(u4.tw_yoy(None))

    def test_yahoo_series_gives_growth_dso_and_fcf(self):
        rows = lambda *pairs: [{"asOfDate": e, "currencyCode": "KRW", "reportedValue": {"raw": v}} for e, v in pairs]   # noqa: E731
        series = {"annualTotalRevenue": rows(("2025-12-31", 400.0)), "annualFreeCashFlow": rows(("2025-12-31", 40.0)),
                  "quarterlyTotalRevenue": rows(("2025-12-31", 100.0), ("2026-03-31", 110.0), ("2026-06-30", 120.0), ("2026-09-30", 130.0)),
                  "quarterlyAccountsReceivable": rows(("2026-09-30", 65.0))}
        got = u4.yahoo_u4(series, TODAY)
        self.assertEqual(got["y"], [round((100 + 110 + 120 + 130) / 400 * 100 - 100, 1), "T", "2026-09-30"])
        self.assertEqual(got["d"], [round(65 / (130 * 4) * 365, 1), "Q", "2026-09-30"])
        self.assertEqual(got["f"], [10.0, "Y", "2025-12-31"])             # no quarterly cash-flow rows: the fiscal year
        series.update(quarterlyOperatingCashFlow=rows(*[(e, 20.0) for e in ("2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30")]),
                      quarterlyCapitalExpenditure=rows(*[(e, -5.0) for e in ("2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30")]))
        self.assertEqual(u4.yahoo_u4(series, TODAY)["f"], [round(60 / 460 * 100, 1), "Q", "2026-09-30"])


def facts(tax, revenue, extra=None, unit="USD"):
    """A companyfacts document: revenue rows are (start, end, value, form)."""
    f = {"facts": {tax: {}}}
    for tag, rows in {revenue[0]: revenue[1], **(extra or {})}.items():
        f["facts"][tax][tag] = {"units": {unit: [{"start": s, "end": e, "val": v, "form": form, "filed": e} if s else {"end": e, "val": v, "form": form, "filed": e} for s, e, v, form in rows]}}
    return f


class SecSubstituteTests(unittest.TestCase):
    def test_the_reporting_unit_is_the_one_of_the_newest_revenue_row(self):
        f = facts("ifrs-full", ("Revenue", [("2025-01-01", "2025-12-31", 9.0, "20-F")]))
        f["facts"]["ifrs-full"]["Revenue"]["units"]["TWD"] = [{"start": "2025-01-01", "end": "2025-12-31", "val": 300.0, "form": "20-F", "filed": "x"}] * 3
        self.assertEqual(mx.unit_of(f), "TWD")
        old = facts("us-gaap", ("Revenues", [("2022-01-01", "2022-12-31", 1.0, "20-F")]), unit="RUB")
        old["facts"]["us-gaap"]["Revenues"]["units"]["USD"] = [{"start": "2025-01-01", "end": "2025-12-31", "val": 5.0, "form": "20-F", "filed": "x"}]
        self.assertEqual(mx.unit_of(old), "USD")

    def test_an_ifrs_filer_has_its_metrics_and_a_foreign_private_issuer_6k_counts(self):
        rows = lambda a, b: [("2024-01-01", "2024-12-31", a, "20-F"), ("2025-01-01", "2025-12-31", b, "20-F")]   # noqa: E731
        f = facts("ifrs-full", ("Revenue", rows(100.0, 150.0)), {"GrossProfit": rows(40.0, 60.0), "ProfitLoss": rows(10.0, 24.0), "ProfitLossFromOperatingActivities": rows(15.0, 30.0),
                                                                  "ProfitLossBeforeTax": rows(14.0, 28.0), "IncomeTaxExpenseContinuingOperations": rows(3.0, 5.0),
                                                                  "CashFlowsFromUsedInOperatingActivities": rows(20.0, 40.0), "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities": rows(5.0, 10.0),
                                                                  "DepreciationAndAmortisationExpense": rows(4.0, 5.0)}, unit="TWD")
        for tag, v in (("Assets", 500.0), ("Equity", 300.0), ("CashAndCashEquivalents", 80.0), ("Borrowings", 50.0), ("Liabilities", 200.0)):
            f["facts"]["ifrs-full"][tag] = {"units": {"TWD": [{"end": "2025-12-31", "val": v, "form": "20-F", "filed": "2026-03-01"}]}}
        got = mx.compute(f, None, TODAY, None)
        self.assertEqual((got["gm"][0], got["fm"][0], got["roic"][0]), (40.0, round((40 - 10) / 150 * 100, 1), round(30 * (1 - 5 / 28) / (50 + 300 - 80) * 100, 1)))
        sub = u4.sec_u4(f, {"gm": got["gm"], "roic": got["roic"], "fm": got["fm"], "pc": "NO_PREPAYMENTS"}, TODAY)
        self.assertEqual(sub["y"], [50.0, "A", "2025-12-31"])
        self.assertEqual(sub["n"], [16.0, "T", "2025-12-31"])
        self.assertNotIn("g", sub)                                         # the real gross margin exists: no substitute

    def test_substitute_kinds_for_a_missing_gross_margin_roic_and_capex(self):
        rows = lambda a, b: [("2024-01-01", "2024-12-31", a, "10-K"), ("2025-01-01", "2025-12-31", b, "10-K")]   # noqa: E731
        f = facts("us-gaap", ("Revenues", rows(100.0, 200.0)), {"CostOfGoodsAndServiceExcludingDepreciationDepletionAndAmortization": rows(60.0, 120.0), "NetIncomeLoss": rows(-5.0, -10.0),
                                                              "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest": rows(-4.0, -8.0),
                                                              "NetCashProvidedByUsedInOperatingActivities": rows(10.0, 30.0), "PaymentsToAcquireProductiveAssets": rows(5.0, 10.0)})
        for tag, v in (("Assets", 500.0), ("StockholdersEquity", 300.0), ("CashAndCashEquivalentsAtCarryingValue", 80.0), ("AccountsReceivableNetCurrent", 50.0)):
            f["facts"]["us-gaap"][tag] = {"units": {"USD": [{"end": "2025-12-31", "val": v, "form": "10-K", "filed": "2026-03-01"}]}}
        sub = u4.sec_u4(f, {"gm": "NO_GROSS_PROFIT_TTM", "roic": "NO_OPERATING_INCOME_TTM", "fm": "NO_CAPEX_TAG", "pc": "PREPAY_STALE"}, TODAY)
        self.assertEqual(sub["g"], [40.0, "X", "2025-12-31"])              # (revenue - cost before depreciation) / revenue
        self.assertEqual(sub["r"][1], "E")                                 # no operating income: the pretax profit as the EBIT proxy
        self.assertEqual(sub["f"], [10.0, "Y", "2025-12-31"])
        self.assertEqual(sub["d"], [round(50 / 200 * 365, 1), "T", "2025-12-31"])

    def test_the_annual_pair_may_sit_under_another_revenue_tag_than_the_first(self):
        f = facts("us-gaap", ("RevenueFromContractWithCustomerExcludingAssessedTax", [("2023-06-01", "2024-05-31", 100.0, "10-K"), ("2024-06-01", "2025-05-31", 144.0, "10-K")]),
                  {"Revenues": [("2024-06-01", "2025-05-31", 228.0, "10-K"), ("2025-06-01", "2026-05-31", 611.0, "10-K")]})
        self.assertEqual(u4.sec_annual(f), {"end": "2026-05-31", "revenue": 611.0, "prior": 228.0, "ccy": "USD"})
        self.assertIsNone(u4.sec_annual(None))


class PrepaymentRuleTests(unittest.TestCase):
    def test_a_deposit_older_than_400_days_or_a_ratio_that_prints_zero_is_a_reason_not_a_figure(self):
        rows = lambda b: [("2025-01-01", "2025-12-31", b, "10-K")]   # noqa: E731
        f = facts("us-gaap", ("Revenues", rows(1000.0)), {"NetCashProvidedByUsedInOperatingActivities": rows(1.0), "OperatingIncomeLoss": rows(1.0)})
        for tag, v in (("Assets", 500.0), ("StockholdersEquity", 300.0)):
            f["facts"]["us-gaap"][tag] = {"units": {"USD": [{"end": "2025-12-31", "val": v, "form": "10-K", "filed": "2026-03-01"}]}}
        old = {"amount": 50.0, "as_of": "2024-12-31"}
        self.assertEqual(mx.compute(f, None, TODAY, old)["pc"], "PREPAY_STALE")
        self.assertEqual(mx.compute(f, None, TODAY, {"amount": 0.2, "as_of": "2025-12-31"})["pc"], "PREPAY_NEGLIGIBLE")
        self.assertEqual(mx.compute(f, None, TODAY, {"amount": 50.0, "as_of": "2025-12-31"})["pc"][0], 5.0)

    def test_a_capex_tag_the_filer_renamed_is_one_series(self):
        f = facts("us-gaap", ("Revenues", [("2025-01-01", "2025-12-31", 100.0, "10-K"), ("2025-01-01", "2025-09-30", 70.0, "10-Q"), ("2026-01-01", "2026-09-30", 90.0, "10-Q")]),
                  {"NetCashProvidedByUsedInOperatingActivities": [("2025-01-01", "2025-12-31", 10.0, "10-K"), ("2025-01-01", "2025-09-30", 6.0, "10-Q"), ("2026-01-01", "2026-09-30", 9.0, "10-Q")],
                   "PaymentsToAcquirePropertyPlantAndEquipment": [("2025-01-01", "2025-12-31", 4.0, "10-K"), ("2025-01-01", "2025-09-30", 3.0, "10-Q")],
                   "PaymentsToAcquireOtherPropertyPlantAndEquipment": [("2026-01-01", "2026-09-30", 5.0, "10-Q")]})
        for tag, v in (("Assets", 500.0), ("StockholdersEquity", 300.0)):
            f["facts"]["us-gaap"][tag] = {"units": {"USD": [{"end": "2026-09-30", "val": v, "form": "10-Q", "filed": "2026-11-01"}]}}
        got = mx.compute(f, None, TODAY, None)
        self.assertEqual(got["fcf"][0], (10 + 9 - 6) - (4 + 5 - 3))


class BoundPairTests(unittest.TestCase):
    """The real exact_accession_match path (no mock) on a fixture shaped like the real APLD CIK file: the FY2026 10-K carries three annual rows under Revenues in ONE accession,
    the FY2025 10-K carries two under RevenueFromContract...; only a row whose period end is its filing's report date binds."""
    A26, A25, A24 = "0001144879-26-000048", "0001144879-25-000100", "0001144879-24-000090"

    def facts(self):
        row = lambda s, e, v, accn, filed: {"start": s, "end": e, "val": v, "accn": accn, "form": "10-K", "filed": filed, "fp": "FY"}   # noqa: E731
        return {"cik": 1144879, "facts": {"us-gaap": {
            "Revenues": {"units": {"USD": [row("2023-06-01", "2024-05-31", 165.0e6, self.A26, "2026-07-29"), row("2024-06-01", "2025-05-31", 228.0e6, self.A26, "2026-07-29"), row("2025-06-01", "2026-05-31", 611.0e6, self.A26, "2026-07-29")]}},
            "RevenueFromContractWithCustomerExcludingAssessedTax": {"units": {"USD": [row("2023-06-01", "2024-05-31", 165.0e6, self.A25, "2025-07-30"), row("2024-06-01", "2025-05-31", 144.0e6, self.A25, "2025-07-30"), row("2023-06-01", "2024-05-31", 160.0e6, self.A24, "2024-08-30")]}}}}}

    def issuer(self):
        rec = lambda accn, filed, report: {"accession": accn, "form": "10-K", "filed": filed, "reportDate": report}   # noqa: E731
        return {"cik": 1144879, "recent": [rec(self.A26, "2026-07-29", "2026-05-31"), rec(self.A25, "2025-07-30", "2025-05-31"), rec(self.A24, "2024-08-30", "2024-05-31")], "history": []}

    def pick(self, facts=None, issuer=None):
        from unittest.mock import patch
        with patch.object(b33.s, "utcnow", lambda: datetime(2026, 12, 1, tzinfo=timezone.utc)):
            return b33.choose_bound_pair(b33.annual_variants(facts or self.facts()), issuer or self.issuer(), {})[0]

    def test_the_newest_bound_10k_pairs_with_the_previous_years_bound_10k_across_concepts(self):
        latest, prior = self.pick()
        self.assertEqual((latest["concept"], latest["period_end"], latest["revenue"]), ("Revenues", "2026-05-31", 611.0e6))
        self.assertEqual((prior["concept"], prior["period_end"], prior["revenue"]), ("RevenueFromContractWithCustomerExcludingAssessedTax", "2025-05-31", 144.0e6))

    def test_a_name_with_one_concept_and_two_filings_and_a_name_whose_newest_filing_is_unbound_are_unchanged(self):
        f = self.facts()
        del f["facts"]["us-gaap"]["Revenues"]
        latest, prior = self.pick(f)
        self.assertEqual((latest["period_end"], prior["period_end"]), ("2025-05-31", "2024-05-31"))
        iss = self.issuer()
        iss["recent"] = iss["recent"][1:]                                    # the FY2026 accession is not in the SEC history: it never binds
        latest, _ = self.pick(None, iss)
        self.assertEqual(latest["period_end"], "2025-05-31")


def block_inputs(**kw):
    return {"symbol": "X", "layer": "L", "rev_ccy": "USD", **kw}


class LadderFallbackTests(unittest.TestCase):
    def quarters(self, vals, start=date(2024, 3, 31)):
        out, d = [], start
        for v in vals:
            out.append({"end": d.isoformat(), "revenue": v})
            d = date(d.year + (d.month // 12), d.month % 12 + 3, 1)
            d = date(d.year, d.month, 30 if d.month in (6, 9) else 31) if d.month != 12 else date(d.year, 12, 31)
        return out

    def test_fact_yoy_falls_back_to_the_alternative_growth_and_maps_its_kind(self):
        for kind, want in (("Q", "Q"), ("A", "Y"), ("T", "X"), ("M", "M"), ("C", "C")):
            self.assertEqual(el.fact_yoy({"yoy_alt": [12.34, kind, "2026-09-30"]}), (12.3, want))
        self.assertIsNone(el.fact_yoy({"yoy_alt": [12.34, "Z", "2026-09-30"]}))
        self.assertEqual(el.fact_yoy({"annual": {"end": "2025-12-31", "revenue": 120.0, "prior": 100.0}, "yoy_alt": [99.0, "Q", "x"]}), (20.0, "Y"))   # an own figure still wins

    def test_peer_estimate_own_growth_first_else_the_layer_or_pool_median_without_clamped_peers_capped_at_30(self):
        cohorts = {"growth": {"A": 0.10, "B": 0.20, "C": 0.30, "D": 0.40, "E": 0.50, "F": 0.90, "CAPPED": 1.0}, "layer": {"A": "L", "B": "L", "C": "L", "D": "L", "E": "L", "F": "M", "CAPPED": "L", "X": "L"}}
        inp = {"symbol": "X", "layer": "L", "rev_ccy": "EUR", "annual": {"end": "2025-03-31", "revenue": 400.0}}
        got = el.peer_estimate("X", inp, cohorts)
        self.assertEqual((got["g"], got["n"], got["sc"], got["m12"], got["ccy"], got["an"]), (30.0, 5, "L", 520.0, "EUR", "2025-03-31"))   # the layer median 30 %, the name on the clamp left out, the figure capped at +30 %
        pool = el.peer_estimate("X", {**inp, "layer": "Z"}, cohorts)
        self.assertEqual((pool["sc"], pool["n"], pool["g"]), ("P", 6, 30.0))                # the pool median 35 % is capped
        self.assertEqual(sorted(el.peer_estimate("X", {"symbol": "X", "layer": "Z"}, cohorts)), ["g", "n", "sc"])   # no base of its own: the growth alone
        self.assertIsNone(el.peer_estimate("X", inp, {"growth": {"X": 0.1}, "layer": {}}))
        # an own realised YoY continues within [-50 %, +50 %] and a peer figure never overrides it (a shrinking name never gets a positive growth)
        shrink = el.peer_estimate("X", {**inp, "yoy_alt": [-33.5, "A", "2026-03-31"]}, cohorts)
        self.assertEqual((shrink["g"], shrink["sc"], shrink["n"]), (-33.5, "S", 0))
        self.assertEqual(el.peer_estimate("X", {**inp, "yoy_alt": [-80.0, "A", "2026-03-31"]}, cohorts)["g"], -50.0)
        high = el.peer_estimate("X", {**inp, "yoy_alt": [900.0, "Q", "2026-03-31"]}, cohorts)
        self.assertEqual((high["g"], high["o"]), (50.0, 900.0))                           # the clamped own figure is kept to say 已封頂
        self.assertNotIn("o", shrink)

    def test_price_percentile_needs_26_weeks_and_is_the_share_of_closes_at_or_below_the_last(self):
        inp = {"price": {"closes": [[f"2026-{i // 4 + 1:02d}-{i % 4 * 7 + 1:02d}", c] for i, c in enumerate(closes(30))], "ccy": "USD", "last": 129.0}}
        self.assertEqual(el.price_percentile(inp), [100, 30])
        inp["price"]["closes"] = inp["price"]["closes"][:20]
        self.assertIsNone(el.price_percentile(inp))

    def test_build_all_gives_a_name_without_a_forecast_the_peer_growth_price_growth_and_order_base(self):
        peers = {f"P{i}": block_inputs(symbol=f"P{i}", quarters=self.quarters([100 + i * 5 + j * 3 for j in range(10)]), quarters_kind="FILING") for i in range(6)}
        stale = block_inputs(symbol="S", layer="Z", annual={"end": "2024-06-30", "revenue": 400.0})
        stale["price"] = {"last": 10.0, "ccy": "USD", "closes": [[(date(2026, 1, 1) + __import__("datetime").timedelta(days=7 * i)).isoformat(), 10 + (i % 5)] for i in range(40)], "shares_common": None, "is_ads": False, "fx": {}}
        out = el.build_all({**peers, "S": stale}, date(2026, 12, 1))["blocks"]["S"]
        self.assertIsNone(out["rev"]["lv"])
        self.assertEqual(out["pe"]["sc"], "P")
        self.assertLessEqual(out["pe"]["g"], 30.0)
        self.assertEqual(out["pg"][0], "B")
        self.assertEqual(out["pg"][1], out["pe"]["g"])                     # price growth at the constant own P/S = the peer growth
        self.assertEqual(out["pe"]["m12"], el.sig(400.0 * (1 + out["pe"]["g"] / 100)))
        self.assertEqual(out["pk"], 1)                                     # 40 weekly closes but no quarters to rebuild P/S: the percentile of the price itself
        self.assertEqual(out["pp"][1], 40)
        self.assertEqual(vm.compact_estimate(out)["pk"], 1)


class DailyBarFallbackTests(unittest.TestCase):
    def test_a_us_name_without_a_quoted_row_gets_its_weekly_series_from_the_local_daily_bars(self):
        import ladder_inputs as li
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            shutil.copy(ROOT / "config/bottleneck-layers-v3.json", root / "config")
            (root / "data/cache/universe_prices/bars").mkdir(parents=True)
            days = [int((date(2025, 1, 1) + __import__("datetime").timedelta(days=i)).strftime("%Y%m%d")) for i in range(400)]
            (root / "data/cache/universe_prices/bars/AAA.json").write_text(json.dumps([[d, 10 + i * 0.1, 10 + i * 0.1, 1000] for i, d in enumerate(days)]), encoding="utf-8")
            now = datetime(2026, 2, 5, 12, tzinfo=timezone.utc)
            inp = li.build_inputs({"universe": [{"ticker": "AAA"}, {"ticker": "BBB"}], "ranks": []}, root, now)
        self.assertEqual(inp["AAA"]["price"]["ccy"], "USD")
        self.assertGreaterEqual(len(inp["AAA"]["price"]["closes"]), 26)
        self.assertEqual(inp["AAA"]["price"]["closes"][-1][0], "2026-02-04")
        self.assertNotIn("price", inp["BBB"])                              # no bars, no row: no price input


class L5PeerRuleTests(unittest.TestCase):
    """Neon R2 F1: the revenue ladder's L5 follows the same rule as peer_estimate (LPK.DE and XFAB.PA shaped cases)."""
    def run5(self, own_yoy, peers, annual=None, layer="L"):
        inputs = {k: block_inputs(symbol=k, layer="L", yoy=g, yoy_prev=g, quarters=[{"end": e, "revenue": 100.0} for e in ("2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30")], quarters_kind="FILING") for k, g in peers.items()}
        inputs["X"] = block_inputs(symbol="X", layer=layer, quarters=[{"end": "2026-09-30", "revenue": 100.0}], **({"yoy_alt": own_yoy} if own_yoy else {}), **({"annual": annual} if annual else {}))
        return el.build_all(inputs, date(2026, 12, 1))["blocks"]["X"]["rev"]

    def test_a_decliner_is_never_given_a_positive_peer_growth_and_a_name_with_own_growth_continues_it(self):
        peers = {f"P{i}": 0.6 for i in range(6)}                                    # every peer is strong and none is on the clamp
        dec = self.run5([-20.5, "Q", "2026-09-30"], peers, annual={"end": "2026-09-30", "revenue": 400.0})
        self.assertLessEqual(dec.get("g12", -20.5), 0)
        self.assertEqual(dec["lv"], 5)
        self.assertEqual((dec["label"], dec["g12"]), (el.OWN_LABEL, -20.5))        # LPK.DE shaped: -20.5 % stays -20.5 %
        flat = self.run5([-6.7, "A", "2026-03-31"], peers, annual={"end": "2026-09-30", "revenue": 400.0})
        self.assertEqual(flat["g12"], -6.7)                                         # XFAB.PA shaped
        high = self.run5([430.1, "M", "2026-10"], peers, annual={"end": "2026-09-30", "revenue": 400.0})
        self.assertIsNone(high["lv"])                                               # clamped to +50 %: held, the card shows the fact
        self.assertEqual(high["fy"][0:2], [430.1, "M"])

    def test_without_own_growth_the_median_leaves_clamped_peers_out_and_stops_at_30(self):
        got = self.run5(None, {**{f"P{i}": 0.6 for i in range(3)}, "CAP": 1.0, "FLOOR": -0.5}, annual={"end": "2026-09-30", "revenue": 400.0})
        self.assertEqual(got["g12"], 30.0)                                          # the 60 % median is capped, the two clamped peers are ignored
        only_clamped = self.run5(None, {"CAP": 1.0, "FLOOR": -0.5}, annual={"end": "2026-09-30", "revenue": 400.0})
        self.assertIsNone(only_clamped["lv"])
        self.assertEqual(only_clamped["reason"], "NO_COHORT")


class NameAndQuoteTests(unittest.TestCase):
    def test_the_sec_title_is_the_last_english_name(self):
        got = vm.english_name_fallback({"AAA": ["甲", "官方"]}, ["AAA", "LEU", "SEI", "ZZZ"], None, lambda t: t, None,
                                       {"LEU": "CENTRUS ENERGY CORP", "SEI": "Solaris Energy Infrastructure, Inc.", "AAA": "Aaa Inc"})
        self.assertEqual((got["AAA"], got["LEU"], got["SEI"]), (["甲", "官方"], ["Centrus Energy Corp", "EN"], ["Solaris Energy Infrastructure, Inc.", "EN"]))
        self.assertNotIn("ZZZ", got)

    def test_the_checked_jump_note_rides_the_quote_and_the_since_figure_starts_after_the_jump(self):
        row = {"price_state": "QUOTED", "price": 12.0, "currency": "USD", "asof": "2026-11-30", "outlier_note": "含 2026-03-16 單日 +74%，已查核"}
        self.assertEqual(vm.compact_quote(row)["on"], "含 2026-03-16 單日 +74%，已查核")
        self.assertNotIn("on", vm.compact_quote({**row, "outlier_note": None}))
        px = {"closes_w": [["2026-02-02", 5.0], ["2026-03-09", 6.0], ["2026-03-16", 10.0], ["2026-06-01", 12.0], ["2026-11-30", 15.0]], "outlier_jumps": [{"date": "2026-03-16", "move_pct": 74.0}]}
        self.assertEqual(mx.since_first_close(px), [25.0, "2026-11-30", "2026-06-01"])   # 15 / 12 - 1: the window starts at the first close AFTER the jump day


class BuildTests(unittest.TestCase):
    def test_a_substitute_is_sealed_only_where_the_real_figure_is_missing(self):
        fund = {"4062.T": {"annualTotalRevenue": [{"asOfDate": "2026-03-31", "reportedValue": {"raw": 100.0}}],
                           "quarterlyTotalRevenue": [{"asOfDate": e, "reportedValue": {"raw": v}} for e, v in (("2026-03-31", 25.0), ("2026-06-30", 26.0), ("2026-09-30", 27.0), ("2025-12-31", 24.0))]}}
        universe = [{"ticker": "4062.T", "state": "SEC_IDENTITY_NO_BOUND_ANNUAL_FACTS"}, {"ticker": "3006.TW", "state": "SEC_IDENTITY_NO_BOUND_ANNUAL_FACTS"},
                    {"ticker": "AAA", "state": "SEC_10K_TWO_YEAR_BOUND", "net_income_margin": 0.1}]
        tw = {"3006.TW": {"latest_month": "2026-10", "monthly_yoy": 0.043, "ytd_yoy": 0.035}}
        got = u4.build(universe, {}, {"4062.T": {"xs": ["YAHOO_NO_ITEM"] * 7, "pc": "NON_SEC"}, "AAA": {"pc": [1.0, "2026-09-30", "2026-11-01"]}}, fund, tw, TODAY)
        self.assertEqual(got["4062.T"]["y"][1], "T")
        self.assertEqual(got["3006.TW"], {"y": [4.3, "M", "2026-10"]})
        self.assertNotIn("AAA", got)                                       # bound, net margin present, prepayment ratio present: nothing to substitute


class NeonR1Tests(unittest.TestCase):
    def test_a_foreign_currency_free_cash_flow_is_converted_to_usd_or_a_reason(self):
        rows = lambda a, b: [("2024-01-01", "2024-12-31", a, "20-F"), ("2025-01-01", "2025-12-31", b, "20-F")]   # noqa: E731
        f = facts("ifrs-full", ("Revenue", rows(100.0, 150.0)), {"CashFlowsFromUsedInOperatingActivities": rows(20.0, 1000.0), "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities": rows(5.0, 200.0)}, unit="TWD")
        for tag, v in (("Assets", 500.0), ("Equity", 300.0)):
            f["facts"]["ifrs-full"][tag] = {"units": {"TWD": [{"end": "2025-12-31", "val": v, "form": "20-F", "filed": "2026-03-01"}]}}
        self.assertEqual(mx.compute(f, None, TODAY, None, {"TWD": {"usd_per_unit": 0.03}})["fcf"][0], round(800 * 0.03))
        self.assertEqual(mx.compute(f, None, TODAY, None, {})["fcf"], "NO_FX_RATE")
        self.assertEqual(mx.compute(f, None, TODAY, None, None)["fm"][0], round(800 / 150 * 100, 1))   # the ratio needs no rate
        usd = facts("us-gaap", ("Revenues", [("2025-01-01", "2025-12-31", 150.0, "10-K")]), {"NetCashProvidedByUsedInOperatingActivities": [("2025-01-01", "2025-12-31", 20.0, "10-K")], "PaymentsToAcquirePropertyPlantAndEquipment": [("2025-01-01", "2025-12-31", 5.0, "10-K")]})
        usd["facts"]["us-gaap"]["Assets"] = {"units": {"USD": [{"end": "2025-12-31", "val": 500.0, "form": "10-K", "filed": "2026-03-01"}]}}
        self.assertEqual(mx.compute(usd, None, TODAY, None, {})["fcf"][0], 15)                        # USD is never converted

    def test_dso_needs_positive_revenue_and_the_lpk_debt_must_be_older_and_within_400_days(self):
        rows = lambda *p: [{"asOfDate": e, "currencyCode": "EUR", "reportedValue": {"raw": v}} for e, v in p]   # noqa: E731
        base = {"quarterlyTotalRevenue": rows(("2026-09-30", -5.0)), "quarterlyAccountsReceivable": rows(("2026-09-30", 50.0))}
        self.assertNotIn("d", u4.yahoo_u4(base, TODAY))
        q = ("2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30")
        roic = {"quarterlyOperatingIncome": rows(*[(e, 10.0) for e in q]), "quarterlyStockholdersEquity": rows(*[(e, 300.0) for e in q]), "quarterlyCashAndCashEquivalents": rows(*[(e, 50.0) for e in q])}
        self.assertEqual(u4.yahoo_u4({**roic, "quarterlyTotalDebt": rows(("2025-12-31", 100.0))}, TODAY)["r"][1], "D")
        self.assertNotIn("r", u4.yahoo_u4({**roic, "quarterlyTotalDebt": rows(("2024-06-30", 100.0))}, TODAY))      # a debt row older than 400 days
        self.assertNotIn("r", u4.yahoo_u4({**roic, "quarterlyTotalDebt": rows(("2026-12-31", 100.0))}, TODAY))      # a later date is no earlier debt

    def test_market_cap_of_a_name_without_sec_shares_comes_from_yahoo_shares(self):
        rows = lambda *p: [{"asOfDate": e, "currencyCode": "SEK", "reportedValue": {"raw": v}} for e, v in p]   # noqa: E731
        quotes = {"SIVE.ST": {"q": {"p": 12.89, "c": "SEK", "d": "2026-12-01"}}, "MU": {"q": {"p": 1.0, "c": "USD", "d": "2026-12-01", "mc": 5}}, "NOQ.ST": {"nq": "X"}}
        prices = {"symbols": {"SIVE.ST": {"price_usd": 1.3}, "MU": {"price_usd": 1.0}}}
        got = u4.add_yahoo_caps(quotes, prices, {"SIVE.ST": {"quarterlyOrdinarySharesNumber": rows(("2026-06-30", 100.0), ("2026-09-30", 200.0))}, "MU": {"annualOrdinarySharesNumber": rows(("2026-09-30", 9.0))}})
        self.assertEqual((got["SIVE.ST"]["q"]["mc"], got["SIVE.ST"]["q"]["ms"]), (260, "Y"))
        q2 = {"A.ST": {"q": {"p": 1.0, "c": "SEK", "d": "2026-12-01"}}}
        newer = u4.add_yahoo_caps(q2, {"symbols": {"A.ST": {"price_usd": 1.0}}}, {"A.ST": {"quarterlyOrdinarySharesNumber": rows(("2026-06-30", 100.0)), "annualOrdinarySharesNumber": rows(("2026-12-31", 300.0))}})
        self.assertEqual(newer["A.ST"]["q"]["mc"], 300)                                      # the newest asOfDate wins, even from the annual series
        self.assertEqual(got["MU"]["q"], {"p": 1.0, "c": "USD", "d": "2026-12-01", "mc": 5})          # an SEC cap is never replaced
        self.assertNotIn("q", got["NOQ.ST"])

    def test_the_jump_mask_includes_a_window_that_starts_on_the_jump_day_and_the_note_names_the_latest_jump(self):
        m = {"ret_6m": 1.0, "ret_6m_start": "2026-06-02", "ret_1y": 2.0, "ret_1y_start": "2025-12-01", "ret_2y": 3.0, "ret_2y_start": "2024-12-01", "cagr_2y": 0.5, "drawdown_start": "2025-12-01", "max_drawdown_12m": -0.5}
        got = t05.mask_jump_windows(m, [{"date": "2026-03-16", "move_pct": 74.0}, {"date": "2026-06-02", "move_pct": 60.15}])
        self.assertEqual((got["ret_6m"], got["ret_1y"], got["ret_2y"], got["cagr_2y"], got["max_drawdown_12m"]), (None, None, None, None, None))
        self.assertEqual(got["outlier_note"], "含 2026-06-02 單日 +60% 等 2 次跳動，已查核")
        one = t05.mask_jump_windows(m, [{"date": "2026-03-16", "move_pct": 74.0}])
        self.assertEqual((one["ret_6m"], one["outlier_note"]), (1.0, "含 2026-03-16 單日 +74%，已查核"))
        px = {"closes_w": [["2026-05-26", 5.0], ["2026-06-02", 9.0], ["2026-06-09", 10.0], ["2026-11-30", 15.0]], "outlier_jumps": [{"date": "2026-06-02", "move_pct": 60.0}]}
        self.assertEqual(mx.since_first_close(px)[2], "2026-06-09")                                      # strictly after the jump day


class FcfRateTests(unittest.TestCase):
    def test_a_converted_free_cash_flow_carries_its_rate_day_and_source(self):
        rows = lambda a, b: [("2024-01-01", "2024-12-31", a, "20-F"), ("2025-01-01", "2025-12-31", b, "20-F")]   # noqa: E731
        f = facts("ifrs-full", ("Revenue", rows(100.0, 150.0)), {"CashFlowsFromUsedInOperatingActivities": rows(20.0, 1000.0), "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities": rows(5.0, 200.0)}, unit="TWD")
        fx = {"TWD": {"usd_per_unit": 0.0304, "as_of": "2026-12-01", "source": "yahoo_fx_fallback_unofficial"}}
        mxc = {"fcf": [24, "2025-12-31", "2026-03-01"], "fm": [1.0, "x", "y"], "gm": "NO", "roic": "NO", "pc": "NO"}
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "c.json"
            path.write_text(json.dumps(f), encoding="utf-8")
            got = u4.build([{"ticker": "TSM", "state": "SEC_IDENTITY_NO_BOUND_ANNUAL_FACTS"}], {"TSM": ("1", path)}, {"TSM": mxc}, {}, {}, TODAY, None, None, fx)
            self.assertEqual(got["TSM"]["x"], ["TWD", 0.0304, "2026-12-01", "yahoo_fx_fallback_unofficial"])
            self.assertNotIn("x", u4.build([{"ticker": "TSM", "state": "x"}], {"TSM": ("1", path)}, {"TSM": mxc}, {}, {}, TODAY, None, None, {}))


class AdrParentTests(unittest.TestCase):
    def test_the_taiwan_parent_of_an_adr_answers_with_its_monthly_growth(self):
        self.assertEqual(u4.adr_parents(ROOT), {"TSM": "2330.TW", "UMC": "2303.TW", "ASX": "3711.TW"})
        self.assertEqual(u4.adr_parents(Path("no-such-root")), {})
        got = u4.build([{"ticker": "TSM", "state": "SEC_IDENTITY_NO_BOUND_ANNUAL_FACTS"}], {}, {}, {}, {"2330.TW": {"latest_month": "2026-10", "monthly_yoy": 0.597}}, TODAY, None, {"TSM": "2330.TW"})
        self.assertEqual(got["TSM"]["y"], [59.7, "M", "2026-10"])
        self.assertEqual(u4.build([{"ticker": "TSM", "state": "x"}], {}, {}, {}, {"2330.TW": {"latest_month": "2026-10", "monthly_yoy": 0.597}}, TODAY), {})   # no parent map, no growth


if __name__ == "__main__":
    unittest.main()
