"""v3.5.8 U4: every displayed field is a number or a labelled substitute number. Offline, synthetic inputs."""
from __future__ import annotations

import json, math, shutil, statistics, sys, tempfile, unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "tests")]
import build_t05_prices_fx as t05, estimate_ladders as el, ladder_inputs as li, nonus_revenue_t04a as t04a  # noqa: E402
import sec_core_b33 as b33, v342_sec_seal as seal, v345_view_models as vm, v349_seal_blocks as blocks, v351_metrics as mx, v358_u4 as u4  # noqa: E402

TODAY = date(2026, 12, 1)
closes = lambda n, start=100.0, step=1.0: [start + i * step for i in range(n)]
cyc = lambda expiry, iv, bid=1.0, oi=500, role="BALANCED": {"expiry": expiry, "dte": 18, "suggestions": [{"role": role, "iv": iv, "delta": 0.3, "delta_basis": "QUOTED_IV", "bid": bid, "oi": oi}]}
yrows = lambda ccy, *pairs: [{"asOfDate": e, "currencyCode": ccy, "reportedValue": {"raw": v}} for e, v in pairs]
block_inputs = lambda **kw: {"symbol": "X", "layer": "L", "rev_ccy": "USD", **kw}
fpair = lambda s, v0, v1, form="20-F": [(f"{s}-01-01", f"{s}-12-31", v0, form), (f"{int(s)+1}-01-01", f"{int(s)+1}-12-31", v1, form)]


def facts(tax, revenue, extra=None, unit="USD", inst=None):
    f = {"facts": {tax: {}}}
    for tag, rows in {revenue[0]: revenue[1], **(extra or {})}.items():
        f["facts"][tax][tag] = {"units": {unit: [{**({"start": s} if s else {}), "end": e, "val": v, "form": form, "filed": e} for s, e, v, form in rows]}}
    if inst:
        end, form, filed, vals = inst
        for tag, v in vals.items():
            f["facts"][tax][tag] = {"units": {unit: [{"end": end, "val": v, "form": form, "filed": filed}]}}
    return f


class OptionAndHvTests(unittest.TestCase):
    def test_priority_and_hv(self):
        rep = {"ranks": [{"ticker": "BBB"}, {"ticker": "AAA"}], "universe": [{"ticker": t} for t in ("AAA", "BBB", "CCC", "SIVE.ST", "2330.TW")]}
        self.assertEqual(seal.option_priority(rep, ["ZZZ.ST", "SIVE.ST", "CCC", "AAA", "ADR", "BBB", "2330.TW", "ABB.ST"]), ["BBB", "AAA", "ADR", "CCC", "2330.TW", "SIVE.ST", "ABB.ST", "ZZZ.ST"])
        c = [100 * math.exp(0.01 * (-1) ** i) for i in range(30)]
        want = round(statistics.stdev([math.log(b / a) for a, b in zip(c[-22:], c[-21:])]) * math.sqrt(252) * 100, 1)
        self.assertEqual((u4.hv_from_closes(c, 252, 21), t05.hv_from_closes(c, 252, 21)), (want, want))
        self.assertIsNone(u4.hv_from_closes(c[:10], 252, 21))
        self.assertIsNone(u4.hv_from_closes([1.0] * 5 + [0.0] * 20, 252, 21))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "data/cache/universe_prices/bars").mkdir(parents=True)
            (root / "data/cache/universe_prices/bars/AAA.json").write_text(json.dumps([[20260101 + i, 100 * math.exp(0.02 * (-1) ** i), 100 * math.exp(0.02 * (-1) ** i), 1000] for i in range(30)]), encoding="utf-8")
            weekly = [[f"2026-01-{i + 1:02d}", 100 * math.exp(0.05 * (-1) ** i)] for i in range(30)]
            prices = {"symbols": {"AAA": {"price_state": "QUOTED", "price": 120.5, "currency": "USD", "closes_w": weekly}, "KRW1.KS": {"price_state": "QUOTED", "price": 1000.0, "currency": "KRW", "hv30": 55.5, "closes_w": weekly}, "WWW.T": {"price_state": "QUOTED", "price": 3000.0, "currency": "JPY", "closes_w": weekly}}}
            got = u4.hv_blocks(root, prices, ["AAA", "KRW1.KS", "WWW.T", "NONE"])
        self.assertEqual(((got["AAA"]["b"], got["AAA"]["p"], got["AAA"]["c"]), (got["KRW1.KS"]["hv"], got["KRW1.KS"]["b"], got["KRW1.KS"]["c"]), (got["WWW.T"]["b"], got["WWW.T"]["c"])), (("D", 120.5, "USD"), (55.5, "D", "KRW"), ("W", "JPY")))
        self.assertNotIn("NONE", got)
        cyc7 = u4.hv_cycle(got["WWW.T"], 7)
        self.assertEqual(cyc7[:2], ["hv", 7])
        self.assertAlmostEqual(math.log(cyc7[6] / 3000.0), got["WWW.T"]["hv"] / 100 * math.sqrt(7 / 365), delta=1e-3)
        self.assertTrue(cyc7[5] < 3000.0 < cyc7[6])
        self.assertIsNone(u4.hv_cycle(None, 7))


class OptionBlockTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name); (self.root / "config").mkdir()
        shutil.copy(ROOT / "config/public-options-provider-candidates.json", self.root / "config")
        (self.root / "config/option-adr-map-v1.json").write_text(json.dumps({"listings": {"2303.TW": {"adr": "UMC"}, "2330.TW": {"adr": "TSM"}}}), encoding="utf-8")
        self.bodies = {"v213:options:v2": json.dumps({"options": {"AAA": {"weekly": {"unavailable": "x"}, "monthly": cyc("2026-12-18", 0.5)}, "BBB": {"weekly": {"unavailable": "x"}, "monthly": {"unavailable": "y"}}, "UMC": {"weekly": cyc("2026-12-04", 0.4, bid=0.5, oi=300), "monthly": cyc("2026-12-18", 0.4, bid=0.0, oi=900)}, "TSM": {"weekly": cyc("2026-12-04", 0.4, bid=0.5, oi=99)}, "SIVE.ST": {"weekly": {"unavailable": "Nordic read failed"}, "monthly": {"unavailable": "Nordic read failed"}}}})}
        self.hv = {t: {"hv": 60.0, "b": "D", "p": 10.0, "c": "USD"} for t in ("AAA", "BBB", "2303.TW", "2330.TW", "SIVE.ST", "4062.T")}

    def test_options_and_hv_substitutes(self):
        no_hv = blocks.options(self.root, self.bodies, ["AAA", "BBB", "4062.T"])
        self.assertEqual((no_hv["AAA"]["w"], set(no_hv["4062.T"])), (["no", "x"], {"r"}))
        got = blocks.options(self.root, self.bodies, ["AAA", "BBB", "2303.TW", "2330.TW", "4062.T", "SIVE.ST"], self.hv)
        self.assertEqual((got["AAA"]["w"], got["AAA"]["m"][0], got["AAA"]["v"][:3]), (["nm", "2026-12-18", 18, 0.5, 0.3, "QUOTED_IV"], "ok", ["hv", 7, 60.0]))
        self.assertNotIn("v", got["BBB"])
        self.assertEqual((got["BBB"]["w"][:3], got["BBB"]["m"][:3]), (["hv", 7, 60.0], ["hv", 30, 60.0]))
        self.assertTrue(got["BBB"]["w"][5] < 10.0 < got["BBB"]["w"][6])
        self.assertEqual((got["2303.TW"]["w"][:2], got["2303.TW"]["a"], got["2303.TW"]["m"][0]), (["ok", "2026-12-04"], "UMC", "hv"))
        self.assertEqual((got["2330.TW"]["w"][0], got["2330.TW"]["m"][0], "a" in got["2330.TW"]), ("hv", "hv", False))
        self.assertEqual((got["4062.T"]["r"][0], got["4062.T"]["w"][0], got["SIVE.ST"]["r"][0]), ("JP", "hv", "SE"))
        got2 = blocks.options(self.root, {"v213:options:v2": json.dumps({"options": {"AAA": {"weekly": cyc("2026-12-04", None), "monthly": cyc("2026-12-18", 0.5)}}})}, ["AAA"], self.hv)
        self.assertEqual(got2["AAA"]["h"], 60.0)


class RevenueAndSecTests(unittest.TestCase):
    def test_yoy_tw_and_yahoo(self):
        fy, q = [("2024-12-31", 100.0), ("2025-12-31", 150.0)], [("2025-03-31", 30.0), ("2025-06-30", 35.0), ("2025-09-30", 40.0), ("2025-12-31", 45.0), ("2026-03-31", 60.0)]
        self.assertEqual((u4.yoy_pick(fy, q, TODAY), u4.yoy_pick(fy, [], TODAY), u4.yoy_pick(fy[-1:], q[1:], TODAY)), ([100.0, "Q", "2026-03-31"], [50.0, "A", "2025-12-31"], [round((35 + 40 + 45 + 60) / 150 * 100 - 100, 1), "T", "2026-03-31"]))
        self.assertEqual((u4.yoy_pick(fy[-1:], q[:2], TODAY), u4.yoy_pick([], [], TODAY), u4.yoy_pick([("2024-03-31", 10.0), ("2025-03-31", 12.0)], [], TODAY)), (None, None, [20.0, "A", "2025-03-31"]))
        self.assertEqual((u4.tw_yoy({"latest_month": "2026-10", "monthly_yoy": 0.043006, "ytd_yoy": 0.035}), u4.tw_yoy({"latest_month": "2026-10", "monthly_yoy": None, "ytd_yoy": 0.035})), ([4.3, "M", "2026-10"], [3.5, "C", "2026-10"]))
        row = {"公司代號": "2330", "資料年月": "11510", "出表日期": "1151110", "營業收入-當月營收": "400000", "營業收入-上月營收": "380000", "營業收入-去年同月營收": "250000", "營業收入-去年同月增減(%)": "59.7098", "累計營業收入-當月累計營收": "3000000", "累計營業收入-去年累計營收": "2500000", "累計營業收入-前期比較增減(%)": "20.0"}
        parsed = t04a.parse_tw_monthly_feed(json.dumps([row], ensure_ascii=False).encode("utf-8"), source_id="TWSE", source_url=t04a.TWSE_MONTHLY_URL, symbols=["2330.TW"])["2330.TW"]
        self.assertEqual((u4.tw_yoy(parsed), u4.tw_yoy({"latest_month": "2026-10"}), u4.tw_yoy(None)), ([59.7, "M", "2026-10"], None, None))
        ser = {"annualTotalRevenue": yrows("KRW", ("2025-12-31", 400.0)), "annualFreeCashFlow": yrows("KRW", ("2025-12-31", 40.0)), "quarterlyTotalRevenue": yrows("KRW", ("2025-12-31", 100.0), ("2026-03-31", 110.0), ("2026-06-30", 120.0), ("2026-09-30", 130.0)), "quarterlyAccountsReceivable": yrows("KRW", ("2026-09-30", 65.0))}
        got = u4.yahoo_u4(ser, TODAY)
        self.assertEqual((got["y"], got["d"], got["f"]), ([round(460 / 400 * 100 - 100, 1), "T", "2026-09-30"], [round(65 / (130 * 4) * 365, 1), "Q", "2026-09-30"], [10.0, "Y", "2025-12-31"]))
        ser.update(quarterlyOperatingCashFlow=yrows("KRW", *[(e, 20.0) for e in ("2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30")]), quarterlyCapitalExpenditure=yrows("KRW", *[(e, -5.0) for e in ("2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30")]))
        self.assertEqual(u4.yahoo_u4(ser, TODAY)["f"], [round(60 / 460 * 100, 1), "Q", "2026-09-30"])

    def test_sec_units_substitutes_and_prepayment_and_bound_pair(self):
        f = facts("ifrs-full", ("Revenue", [("2025-01-01", "2025-12-31", 9.0, "20-F")]))
        f["facts"]["ifrs-full"]["Revenue"]["units"]["TWD"] = [{"start": "2025-01-01", "end": "2025-12-31", "val": 300.0, "form": "20-F", "filed": "x"}] * 3
        old = facts("us-gaap", ("Revenues", [("2022-01-01", "2022-12-31", 1.0, "20-F")]), unit="RUB")
        old["facts"]["us-gaap"]["Revenues"]["units"]["USD"] = [{"start": "2025-01-01", "end": "2025-12-31", "val": 5.0, "form": "20-F", "filed": "x"}]
        self.assertEqual((mx.unit_of(f), mx.unit_of(old)), ("TWD", "USD"))
        ifrs = facts("ifrs-full", ("Revenue", fpair("2024", 100.0, 150.0)), {"GrossProfit": fpair("2024", 40.0, 60.0), "ProfitLoss": fpair("2024", 10.0, 24.0), "ProfitLossFromOperatingActivities": fpair("2024", 15.0, 30.0), "ProfitLossBeforeTax": fpair("2024", 14.0, 28.0), "IncomeTaxExpenseContinuingOperations": fpair("2024", 3.0, 5.0), "CashFlowsFromUsedInOperatingActivities": fpair("2024", 20.0, 40.0), "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities": fpair("2024", 5.0, 10.0), "DepreciationAndAmortisationExpense": fpair("2024", 4.0, 5.0)}, unit="TWD", inst=("2025-12-31", "20-F", "2026-03-01", {"Assets": 500.0, "Equity": 300.0, "CashAndCashEquivalents": 80.0, "Borrowings": 50.0, "Liabilities": 200.0}))
        mgot = mx.compute(ifrs, None, TODAY, None)
        self.assertEqual((mgot["gm"][0], mgot["fm"][0], mgot["roic"][0]), (40.0, round(30 / 150 * 100, 1), round(30 * (1 - 5 / 28) / (50 + 300 - 80) * 100, 1)))
        sub = u4.sec_u4(ifrs, {"gm": mgot["gm"], "roic": mgot["roic"], "fm": mgot["fm"], "pc": "NO_PREPAYMENTS"}, TODAY)
        self.assertEqual((sub["y"], sub["n"], "g" in sub), ([50.0, "A", "2025-12-31"], [16.0, "T", "2025-12-31"], False))
        gaap = facts("us-gaap", ("Revenues", fpair("2024", 100.0, 200.0, "10-K")), {"CostOfGoodsAndServiceExcludingDepreciationDepletionAndAmortization": fpair("2024", 60.0, 120.0, "10-K"), "NetIncomeLoss": fpair("2024", -5.0, -10.0, "10-K"), "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest": fpair("2024", -4.0, -8.0, "10-K"), "NetCashProvidedByUsedInOperatingActivities": fpair("2024", 10.0, 30.0, "10-K"), "PaymentsToAcquireProductiveAssets": fpair("2024", 5.0, 10.0, "10-K")}, inst=("2025-12-31", "10-K", "2026-03-01", {"Assets": 500.0, "StockholdersEquity": 300.0, "CashAndCashEquivalentsAtCarryingValue": 80.0, "AccountsReceivableNetCurrent": 50.0}))
        gsub = u4.sec_u4(gaap, {"gm": "NO_GROSS_PROFIT_TTM", "roic": "NO_OPERATING_INCOME_TTM", "fm": "NO_CAPEX_TAG", "pc": "PREPAY_STALE"}, TODAY)
        self.assertEqual((gsub["g"], gsub["r"][1], gsub["f"], gsub["d"]), ([40.0, "X", "2025-12-31"], "E", [10.0, "Y", "2025-12-31"], [round(50 / 200 * 365, 1), "T", "2025-12-31"]))
        multi = facts("us-gaap", ("RevenueFromContractWithCustomerExcludingAssessedTax", [("2023-06-01", "2024-05-31", 100.0, "10-K"), ("2024-06-01", "2025-05-31", 144.0, "10-K")]), {"Revenues": [("2024-06-01", "2025-05-31", 228.0, "10-K"), ("2025-06-01", "2026-05-31", 611.0, "10-K")]})
        self.assertEqual((u4.sec_annual(multi), u4.sec_annual(None)), ({"end": "2026-05-31", "revenue": 611.0, "prior": 228.0, "ccy": "USD"}, None))
        pre = facts("us-gaap", ("Revenues", [("2025-01-01", "2025-12-31", 1000.0, "10-K")]), {"NetCashProvidedByUsedInOperatingActivities": [("2025-01-01", "2025-12-31", 1.0, "10-K")], "OperatingIncomeLoss": [("2025-01-01", "2025-12-31", 1.0, "10-K")]}, inst=("2025-12-31", "10-K", "2026-03-01", {"Assets": 500.0, "StockholdersEquity": 300.0}))
        self.assertEqual((mx.compute(pre, None, TODAY, {"amount": 50.0, "as_of": "2024-12-31"})["pc"], mx.compute(pre, None, TODAY, {"amount": 0.2, "as_of": "2025-12-31"})["pc"], mx.compute(pre, None, TODAY, {"amount": 50.0, "as_of": "2025-12-31"})["pc"][0]), ("PREPAY_STALE", "PREPAY_NEGLIGIBLE", 5.0))
        capex = facts("us-gaap", ("Revenues", [("2025-01-01", "2025-12-31", 100.0, "10-K"), ("2025-01-01", "2025-09-30", 70.0, "10-Q"), ("2026-01-01", "2026-09-30", 90.0, "10-Q")]), {"NetCashProvidedByUsedInOperatingActivities": [("2025-01-01", "2025-12-31", 10.0, "10-K"), ("2025-01-01", "2025-09-30", 6.0, "10-Q"), ("2026-01-01", "2026-09-30", 9.0, "10-Q")], "PaymentsToAcquirePropertyPlantAndEquipment": [("2025-01-01", "2025-12-31", 4.0, "10-K"), ("2025-01-01", "2025-09-30", 3.0, "10-Q")], "PaymentsToAcquireOtherPropertyPlantAndEquipment": [("2026-01-01", "2026-09-30", 5.0, "10-Q")]}, inst=("2026-09-30", "10-Q", "2026-11-01", {"Assets": 500.0, "StockholdersEquity": 300.0}))
        self.assertEqual(mx.compute(capex, None, TODAY, None)["fcf"][0], (10 + 9 - 6) - (4 + 5 - 3))
        row = lambda s, e, v, a, fd: {"start": s, "end": e, "val": v, "accn": a, "form": "10-K", "filed": fd, "fp": "FY"}
        bf = {"cik": 1144879, "facts": {"us-gaap": {"Revenues": {"units": {"USD": [row("2023-06-01", "2024-05-31", 165e6, "0001144879-26-000048", "2026-07-29"), row("2024-06-01", "2025-05-31", 228e6, "0001144879-26-000048", "2026-07-29"), row("2025-06-01", "2026-05-31", 611e6, "0001144879-26-000048", "2026-07-29")]}}, "RevenueFromContractWithCustomerExcludingAssessedTax": {"units": {"USD": [row("2023-06-01", "2024-05-31", 165e6, "0001144879-25-000100", "2025-07-30"), row("2024-06-01", "2025-05-31", 144e6, "0001144879-25-000100", "2025-07-30"), row("2023-06-01", "2024-05-31", 160e6, "0001144879-24-000090", "2024-08-30")]}}}}}
        iss = {"cik": 1144879, "recent": [{"accession": a, "form": "10-K", "filed": fd, "reportDate": rp} for a, fd, rp in (("0001144879-26-000048", "2026-07-29", "2026-05-31"), ("0001144879-25-000100", "2025-07-30", "2025-05-31"), ("0001144879-24-000090", "2024-08-30", "2024-05-31"))], "history": []}
        with patch.object(b33.s, "utcnow", lambda: datetime(2026, 12, 1, tzinfo=timezone.utc)):
            l1, p1 = b33.choose_bound_pair(b33.annual_variants(bf), iss, {})[0]
            bf2 = json.loads(json.dumps(bf)); del bf2["facts"]["us-gaap"]["Revenues"]
            l2, p2 = b33.choose_bound_pair(b33.annual_variants(bf2), iss, {})[0]
            l3, _ = b33.choose_bound_pair(b33.annual_variants(bf), {**iss, "recent": iss["recent"][1:]}, {})[0]
        self.assertEqual(((l1["concept"], l1["period_end"], l1["revenue"]), (p1["concept"], p1["period_end"], p1["revenue"]), (l2["period_end"], p2["period_end"]), l3["period_end"]), (("Revenues", "2026-05-31", 611e6), ("RevenueFromContractWithCustomerExcludingAssessedTax", "2025-05-31", 144e6), ("2025-05-31", "2024-05-31"), "2025-05-31"))


class LadderAndNeonTests(unittest.TestCase):
    def quarters(self, vals, start=date(2024, 3, 31)):
        out, d = [], start
        for v in vals:
            out.append({"end": d.isoformat(), "revenue": v}); d = date(d.year + (d.month // 12), d.month % 12 + 3, 1); d = date(d.year, d.month, 30 if d.month in (6, 9) else 31) if d.month != 12 else date(d.year, 12, 31)
        return out

    def test_ladders_bars_and_l5_peers(self):
        for kind, want in (("Q", "Q"), ("A", "Y"), ("T", "X"), ("M", "M"), ("C", "C")):
            self.assertEqual(el.fact_yoy({"yoy_alt": [12.34, kind, "2026-09-30"]}), (12.3, want))
        self.assertEqual((el.fact_yoy({"yoy_alt": [12.34, "Z", "2026-09-30"]}), el.fact_yoy({"annual": {"end": "2025-12-31", "revenue": 120.0, "prior": 100.0}, "yoy_alt": [99.0, "Q", "x"]})), (None, (20.0, "Y")))
        coh = {"growth": {"A": 0.1, "B": 0.2, "C": 0.3, "D": 0.4, "E": 0.5, "F": 0.9, "CAPPED": 1.0}, "layer": {"A": "L", "B": "L", "C": "L", "D": "L", "E": "L", "F": "M", "CAPPED": "L", "X": "L"}}
        inp = {"symbol": "X", "layer": "L", "rev_ccy": "EUR", "annual": {"end": "2025-03-31", "revenue": 400.0}}
        got, pool = el.peer_estimate("X", inp, coh), el.peer_estimate("X", {**inp, "layer": "Z"}, coh)
        shrink, high = el.peer_estimate("X", {**inp, "yoy_alt": [-33.5, "A", "2026-03-31"]}, coh), el.peer_estimate("X", {**inp, "yoy_alt": [900.0, "Q", "2026-03-31"]}, coh)
        self.assertEqual(((got["g"], got["n"], got["sc"], got["m12"], got["ccy"], got["an"]), (pool["sc"], pool["n"], pool["g"]), sorted(el.peer_estimate("X", {"symbol": "X", "layer": "Z"}, coh)), el.peer_estimate("X", inp, {"growth": {"X": 0.1}, "layer": {}})), ((30.0, 5, "L", 520.0, "EUR", "2025-03-31"), ("P", 6, 30.0), ["g", "n", "sc"], None))
        self.assertEqual(((shrink["g"], shrink["sc"], shrink["n"]), "o" in shrink, el.peer_estimate("X", {**inp, "yoy_alt": [-80.0, "A", "2026-03-31"]}, coh)["g"], (high["g"], high["o"])), ((-33.5, "S", 0), False, -50.0, (50.0, 900.0)))
        pinp = {"price": {"closes": [[f"2026-{i // 4 + 1:02d}-{i % 4 * 7 + 1:02d}", c] for i, c in enumerate(closes(30))], "ccy": "USD", "last": 129.0}}
        self.assertEqual(el.price_percentile(pinp), [100, 30])
        pinp["price"]["closes"] = pinp["price"]["closes"][:20]
        self.assertIsNone(el.price_percentile(pinp))
        peers = {f"P{i}": block_inputs(symbol=f"P{i}", quarters=self.quarters([100 + i * 5 + j * 3 for j in range(10)]), quarters_kind="FILING") for i in range(6)}
        stale = block_inputs(symbol="S", layer="Z", annual={"end": "2024-06-30", "revenue": 400.0}, price={"last": 10.0, "ccy": "USD", "closes": [[(date(2026, 1, 1) + timedelta(days=7 * i)).isoformat(), 10 + (i % 5)] for i in range(40)], "shares_common": None, "is_ads": False, "fx": {}})
        bout = el.build_all({**peers, "S": stale}, TODAY)["blocks"]["S"]
        self.assertEqual((bout["rev"]["lv"], bout["pe"]["sc"], bout["pg"][0], bout["pg"][1], bout["pe"]["m12"], bout["pk"], bout["pp"][1], vm.compact_estimate(bout)["pk"]), (None, "P", "B", bout["pe"]["g"], el.sig(400.0 * (1 + bout["pe"]["g"] / 100)), 1, 40, 1))
        self.assertLessEqual(bout["pe"]["g"], 30.0)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); (root / "config").mkdir(); shutil.copy(ROOT / "config/bottleneck-layers-v3.json", root / "config"); (root / "data/cache/universe_prices/bars").mkdir(parents=True)
            (root / "data/cache/universe_prices/bars/AAA.json").write_text(json.dumps([[int((date(2025, 1, 1) + timedelta(days=i)).strftime("%Y%m%d")), 10 + i * 0.1, 10 + i * 0.1, 1000] for i in range(400)]), encoding="utf-8")
            lin = li.build_inputs({"universe": [{"ticker": "AAA"}, {"ticker": "BBB"}], "ranks": []}, root, datetime(2026, 2, 5, 12, tzinfo=timezone.utc))
        self.assertEqual((lin["AAA"]["price"]["ccy"], lin["AAA"]["price"]["closes"][-1][0], "price" in lin["BBB"]), ("USD", "2026-02-04", False))
        self.assertGreaterEqual(len(lin["AAA"]["price"]["closes"]), 26)
        run5 = lambda oy, ps, ann=None: el.build_all({**{k: block_inputs(symbol=k, layer="L", yoy=g, yoy_prev=g, quarters=[{"end": e, "revenue": 100.0} for e in ("2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30")], quarters_kind="FILING") for k, g in ps.items()}, "X": block_inputs(symbol="X", layer="L", quarters=[{"end": "2026-09-30", "revenue": 100.0}], **({"yoy_alt": oy} if oy else {}), **({"annual": ann} if ann else {}))}, TODAY)["blocks"]["X"]["rev"]
        ps6, ann = {f"P{i}": 0.6 for i in range(6)}, {"end": "2026-09-30", "revenue": 400.0}
        dec, flat, rhi = run5([-20.5, "Q", "2026-09-30"], ps6, ann), run5([-6.7, "A", "2026-03-31"], ps6, ann), run5([430.1, "M", "2026-10"], ps6, ann)
        self.assertLessEqual(dec.get("g12", -20.5), 0)
        self.assertEqual(((dec["lv"], dec["label"], dec["g12"]), flat["g12"], (rhi["lv"], rhi["fy"][:2])), ((5, el.OWN_LABEL, -20.5), -6.7, (None, [430.1, "M"])))
        self.assertEqual((run5(None, {**{f"P{i}": 0.6 for i in range(3)}, "CAP": 1.0, "FLOOR": -0.5}, ann)["g12"], (run5(None, {"CAP": 1.0, "FLOOR": -0.5}, ann)["lv"], run5(None, {"CAP": 1.0, "FLOOR": -0.5}, ann)["reason"])), (30.0, (None, "NO_COHORT")))

    def test_names_quotes_build_fx_and_adr_parents(self):
        names = vm.english_name_fallback({"AAA": ["甲", "官方"]}, ["AAA", "LEU", "SEI", "ZZZ"], None, lambda t: t, None, {"LEU": "CENTRUS ENERGY CORP", "SEI": "Solaris Energy Infrastructure, Inc.", "AAA": "Aaa Inc"})
        self.assertEqual(((names["AAA"], names["LEU"], names["SEI"]), "ZZZ" in names), ((["甲", "官方"], ["Centrus Energy Corp", "EN"], ["Solaris Energy Infrastructure, Inc.", "EN"]), False))
        qrow = {"price_state": "QUOTED", "price": 12.0, "currency": "USD", "asof": "2026-11-30", "outlier_note": "含 2026-03-16 單日 +74%，已查核"}
        self.assertEqual((vm.compact_quote(qrow)["on"], "on" in vm.compact_quote({**qrow, "outlier_note": None})), ("含 2026-03-16 單日 +74%，已查核", False))
        self.assertEqual(mx.since_first_close({"closes_w": [["2026-02-02", 5.0], ["2026-03-09", 6.0], ["2026-03-16", 10.0], ["2026-06-01", 12.0], ["2026-11-30", 15.0]], "outlier_jumps": [{"date": "2026-03-16", "move_pct": 74.0}]}), [25.0, "2026-11-30", "2026-06-01"])
        bgot = u4.build([{"ticker": "4062.T", "state": "SEC_IDENTITY_NO_BOUND_ANNUAL_FACTS"}, {"ticker": "3006.TW", "state": "SEC_IDENTITY_NO_BOUND_ANNUAL_FACTS"}, {"ticker": "AAA", "state": "SEC_10K_TWO_YEAR_BOUND", "net_income_margin": 0.1}], {}, {"4062.T": {"xs": ["YAHOO_NO_ITEM"] * 7, "pc": "NON_SEC"}, "AAA": {"pc": [1.0, "2026-09-30", "2026-11-01"]}}, {"4062.T": {"annualTotalRevenue": [{"asOfDate": "2026-03-31", "reportedValue": {"raw": 100.0}}], "quarterlyTotalRevenue": [{"asOfDate": e, "reportedValue": {"raw": v}} for e, v in (("2026-03-31", 25.0), ("2026-06-30", 26.0), ("2026-09-30", 27.0), ("2025-12-31", 24.0))]}}, {"3006.TW": {"latest_month": "2026-10", "monthly_yoy": 0.043, "ytd_yoy": 0.035}}, TODAY)
        self.assertEqual((bgot["4062.T"]["y"][1], bgot["3006.TW"], "AAA" in bgot), ("T", {"y": [4.3, "M", "2026-10"]}, False))
        ff = facts("ifrs-full", ("Revenue", fpair("2024", 100.0, 150.0)), {"CashFlowsFromUsedInOperatingActivities": fpair("2024", 20.0, 1000.0), "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities": fpair("2024", 5.0, 200.0)}, unit="TWD", inst=("2025-12-31", "20-F", "2026-03-01", {"Assets": 500.0, "Equity": 300.0}))
        usd = facts("us-gaap", ("Revenues", [("2025-01-01", "2025-12-31", 150.0, "10-K")]), {"NetCashProvidedByUsedInOperatingActivities": [("2025-01-01", "2025-12-31", 20.0, "10-K")], "PaymentsToAcquirePropertyPlantAndEquipment": [("2025-01-01", "2025-12-31", 5.0, "10-K")]}, inst=("2025-12-31", "10-K", "2026-03-01", {"Assets": 500.0}))
        self.assertEqual((mx.compute(ff, None, TODAY, None, {"TWD": {"usd_per_unit": 0.03}})["fcf"][0], mx.compute(ff, None, TODAY, None, {})["fcf"], mx.compute(ff, None, TODAY, None, None)["fm"][0], mx.compute(usd, None, TODAY, None, {})["fcf"][0]), (round(800 * 0.03), "NO_FX_RATE", round(800 / 150 * 100, 1), 15))
        self.assertNotIn("d", u4.yahoo_u4({"quarterlyTotalRevenue": yrows("EUR", ("2026-09-30", -5.0)), "quarterlyAccountsReceivable": yrows("EUR", ("2026-09-30", 50.0))}, TODAY))
        qdates = ("2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30")
        roic = {"quarterlyOperatingIncome": yrows("EUR", *[(e, 10.0) for e in qdates]), "quarterlyStockholdersEquity": yrows("EUR", *[(e, 300.0) for e in qdates]), "quarterlyCashAndCashEquivalents": yrows("EUR", *[(e, 50.0) for e in qdates])}
        self.assertEqual((u4.yahoo_u4({**roic, "quarterlyTotalDebt": yrows("EUR", ("2025-12-31", 100.0))}, TODAY)["r"][1], "r" in u4.yahoo_u4({**roic, "quarterlyTotalDebt": yrows("EUR", ("2024-06-30", 100.0))}, TODAY), "r" in u4.yahoo_u4({**roic, "quarterlyTotalDebt": yrows("EUR", ("2026-12-31", 100.0))}, TODAY)), ("D", False, False))
        quotes = {"SIVE.ST": {"q": {"p": 12.89, "c": "SEK", "d": "2026-12-01"}}, "MU": {"q": {"p": 1.0, "c": "USD", "d": "2026-12-01", "mc": 5}}, "NOQ.ST": {"nq": "X"}}
        cgot = u4.add_yahoo_caps(quotes, {"symbols": {"SIVE.ST": {"price_usd": 1.3}, "MU": {"price_usd": 1.0}}}, {"SIVE.ST": {"quarterlyOrdinarySharesNumber": yrows("SEK", ("2026-06-30", 100.0), ("2026-09-30", 200.0))}, "MU": {"annualOrdinarySharesNumber": yrows("SEK", ("2026-09-30", 9.0))}})
        newer = u4.add_yahoo_caps({"A.ST": {"q": {"p": 1.0, "c": "SEK", "d": "2026-12-01"}}}, {"symbols": {"A.ST": {"price_usd": 1.0}}}, {"A.ST": {"quarterlyOrdinarySharesNumber": yrows("SEK", ("2026-06-30", 100.0)), "annualOrdinarySharesNumber": yrows("SEK", ("2026-12-31", 300.0))}})
        self.assertEqual(((cgot["SIVE.ST"]["q"]["mc"], cgot["SIVE.ST"]["q"]["ms"]), newer["A.ST"]["q"]["mc"], cgot["MU"]["q"], "q" in cgot["NOQ.ST"]), ((260, "Y"), 300, {"p": 1.0, "c": "USD", "d": "2026-12-01", "mc": 5}, False))
        jm = {"ret_6m": 1.0, "ret_6m_start": "2026-06-02", "ret_1y": 2.0, "ret_1y_start": "2025-12-01", "ret_2y": 3.0, "ret_2y_start": "2024-12-01", "cagr_2y": 0.5, "drawdown_start": "2025-12-01", "max_drawdown_12m": -0.5}
        mg = t05.mask_jump_windows(jm, [{"date": "2026-03-16", "move_pct": 74.0}, {"date": "2026-06-02", "move_pct": 60.15}])
        one = t05.mask_jump_windows(jm, [{"date": "2026-03-16", "move_pct": 74.0}])
        self.assertEqual(((mg["ret_6m"], mg["ret_1y"], mg["ret_2y"], mg["cagr_2y"], mg["max_drawdown_12m"]), mg["outlier_note"], (one["ret_6m"], one["outlier_note"])), ((None, None, None, None, None), "含 2026-06-02 單日 +60% 等 2 次跳動，已查核", (1.0, "含 2026-03-16 單日 +74%，已查核")))
        self.assertEqual(mx.since_first_close({"closes_w": [["2026-05-26", 5.0], ["2026-06-02", 9.0], ["2026-06-09", 10.0], ["2026-11-30", 15.0]], "outlier_jumps": [{"date": "2026-06-02", "move_pct": 60.0}]})[2], "2026-06-09")
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "c.json"; p.write_text(json.dumps(ff), encoding="utf-8")
            mxc = {"fcf": [24, "2025-12-31", "2026-03-01"], "fm": [1.0, "x", "y"], "gm": "NO", "roic": "NO", "pc": "NO"}
            fx = {"TWD": {"usd_per_unit": 0.0304, "as_of": "2026-12-01", "source": "yahoo_fx_fallback_unofficial"}}
            xgot = u4.build([{"ticker": "TSM", "state": "SEC_IDENTITY_NO_BOUND_ANNUAL_FACTS"}], {"TSM": ("1", p)}, {"TSM": mxc}, {}, {}, TODAY, None, None, fx)
            self.assertEqual((xgot["TSM"]["x"], "x" in u4.build([{"ticker": "TSM", "state": "x"}], {"TSM": ("1", p)}, {"TSM": mxc}, {}, {}, TODAY, None, None, {})), (["TWD", 0.0304, "2026-12-01", "yahoo_fx_fallback_unofficial"], False))
        self.assertEqual((u4.adr_parents(ROOT), u4.adr_parents(Path("no-such-root"))), ({"TSM": "2330.TW", "UMC": "2303.TW", "ASX": "3711.TW"}, {}))
        self.assertEqual((u4.build([{"ticker": "TSM", "state": "SEC_IDENTITY_NO_BOUND_ANNUAL_FACTS"}], {}, {}, {}, {"2330.TW": {"latest_month": "2026-10", "monthly_yoy": 0.597}}, TODAY, None, {"TSM": "2330.TW"})["TSM"]["y"], u4.build([{"ticker": "TSM", "state": "x"}], {}, {}, {}, {"2330.TW": {"latest_month": "2026-10", "monthly_yoy": 0.597}}, TODAY)), ([59.7, "M", "2026-10"], {}))


if __name__ == "__main__":
    unittest.main()
