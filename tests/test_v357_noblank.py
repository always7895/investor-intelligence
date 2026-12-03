"""v3.5.7 no-blank fields (S24): N1 since-first-close, N2 pool potential, N3 price growth A/B, N4 capped order L5, N5 prepayment tags, N6 26-week P/S fact, N7 English names, N8 stale fact."""
from __future__ import annotations

import sys
import unittest
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import estimate_ladders as el  # noqa: E402
import ladder_inputs as li  # noqa: E402
import v345_view_models as vm  # noqa: E402
import v351_metrics as m  # noqa: E402
from test_v346_estimate_ladders import AS_OF, BASE, ENDS, one, run  # noqa: E402
from test_v351_metrics import STOCKS, TODAY, facts, flows  # noqa: E402

LAST = date(2026, 11, 27)


def weekly(n: int, start: float = 100.0, step: float = 0.5) -> list[list]:
    return [[(LAST - timedelta(days=7 * (n - 1 - k))).isoformat(), start + step * k] for k in range(n)]


def price_row(n: int, **kw):
    rows = weekly(n)
    return {"price_state": "QUOTED", "asof": LAST.isoformat(), "cagr_2y": None, "ret_2y": None, "closes_w": rows, **kw}


class SinceFirstClose(unittest.TestCase):
    def test_n1_annualised_from_one_year_total_below(self):
        # 90 weekly closes = 623 days: annualised over 1.7 years; 30 weeks = 203 days: the total return
        long_ = m.compute(None, price_row(90), TODAY)
        self.assertEqual(long_["r2"], "PRICE_HISTORY_UNDER_2Y")   # r2 stays the named reason (an old Worker still prints it)
        days = 89 * 7
        want = round(((144.5 / 100.0) ** (365.25 / days) - 1) * 100, 1)
        self.assertEqual(long_["r2s"], [want, LAST.isoformat(), weekly(90)[0][0]])
        short = m.compute(None, price_row(30), TODAY)["r2s"]
        self.assertEqual(short[0], round((114.5 / 100.0 - 1) * 100, 1))
        self.assertGreater(m.compute(None, price_row(30), TODAY)["r2s"][0], 0)

    def test_n1_only_when_the_two_year_figure_is_empty_for_a_short_history(self):
        self.assertNotIn("r2s", m.compute(None, price_row(120, cagr_2y=0.3), TODAY))        # a real 2Y figure wins
        self.assertNotIn("r2s", m.compute(None, {"price_state": "NO_QUOTE"}, TODAY))      # a quarantined name has no weekly closes to use
        self.assertIsNone(m.since_first_close({"closes_w": [[LAST.isoformat(), 1.0]]}))   # one close is not a move

    def test_n1_row_form_carries_days(self):
        out = vm.row_mx({"r2s": [341.0, "2026-11-27", "2025-02-07"], "r2": "PRICE_HISTORY_UNDER_2Y"})
        self.assertEqual(out["r2s"], [341.0, 658])
        self.assertEqual(out["r2"], "PRICE_HISTORY_UNDER_2Y")


class Prepayments(unittest.TestCase):
    def test_n5_deferred_revenue_tags_are_read(self):
        f = {"facts": {"us-gaap": {"DeferredRevenueCurrent": {"units": {"USD": [{"end": "2026-05-31", "val": 40.0, "filed": "2026-07-01"}]}},
                                   "DeferredRevenueNoncurrent": {"units": {"USD": [{"end": "2026-05-31", "val": 10.0, "filed": "2026-07-01"}]}}}}}
        self.assertEqual(li.prepayments(f, "USD"), {"amount": 50.0, "as_of": "2026-05-31", "deposits": 0})
        f["facts"]["us-gaap"]["DeferredRevenue"] = {"units": {"USD": [{"end": "2026-05-31", "val": 70.0, "filed": "2026-07-01"}]}}
        self.assertEqual(li.prepayments(f, "USD")["amount"], 70.0)   # the total tag wins over its parts
        f["facts"]["us-gaap"]["ContractWithCustomerLiability"] = {"units": {"USD": [{"end": "2026-05-31", "val": 90.0, "filed": "2026-07-01"}]}}
        self.assertEqual(li.prepayments(f, "USD")["amount"], 90.0)   # and the newer tag wins over the old

    def test_n5_a_stopped_tag_is_divided_at_its_own_date_not_called_a_period_mismatch(self):
        got = m.compute(facts(flows(), STOCKS), None, TODAY, {"amount": 154.0, "as_of": "2025-12-31", "deposits": 0})
        self.assertEqual(got["pc"][:2], [10.7, "2025-12-31"])


class Pool(unittest.TestCase):
    @staticmethod
    def pool():
        out = {}
        for i in range(6):   # the YoY of the last quarter rises with i: 0.1 ... 0.6 over a flat base
            qs = [{"end": e, "revenue": 100.0} for e in ENDS[:8]] + [{"end": e, "revenue": 100.0 * (1 + 0.1 * (i + 1))} for e in ENDS[8:]]
            out[f"P{i}"] = one(symbol=f"P{i}", quarters=qs)
        return out

    def test_n2_level_is_the_pool_percentile_and_trend_the_yoy_change(self):
        pot = el.potentials(self.pool())
        self.assertEqual(pot["P5"][0], "高")
        self.assertEqual(pot["P0"][0], "低")
        self.assertIn(pot["P3"][0], ("中", "高"))
        self.assertEqual({v[1] for v in pot.values()} <= {"加速", "持平", "減速", "單期"}, True)

    def test_n2_trend_threshold_and_single_period(self):
        base = self.pool()
        base["P5"] = {**base["P5"], "yoy": 0.9, "yoy_prev": 0.88}   # +2 points
        base["P4"] = {**base["P4"], "yoy": 0.9, "yoy_prev": 0.8 - 0.06}   # +16 points above the previous one
        base["P3"] = {**base["P3"], "yoy": 0.5, "yoy_prev": 0.9}
        base["P2"] = {**base["P2"], "quarters": None, "annual": {"end": "2026-09-30", "revenue": 200.0, "prior": 100.0}}
        pot = el.potentials(base)
        self.assertEqual(pot["P5"][1], "持平")
        self.assertEqual(pot["P4"][1], "加速")
        self.assertEqual(pot["P3"][1], "減速")
        self.assertEqual(pot["P2"][1], "單期")
        self.assertEqual(el.potentials({"A": base["P0"]}), {})   # a pool under five names has no percentile

    def test_n2_rides_in_every_block(self):
        blocks = el.build_all(self.pool(), AS_OF)["blocks"]
        self.assertEqual(blocks["P5"]["pot"][0], "高")
        self.assertEqual(vm.compact_estimate(blocks["P5"])["pt"], blocks["P5"]["pot"])


class PriceGrowth(unittest.TestCase):
    def test_n3_method_b_is_revenue_growth_at_constant_ps_with_the_revenue_band(self):
        b = run(one())   # no quote: the constant multiple
        pg = b["pg"]
        ratio = b["rev"]["m12"] / sum(BASE)
        self.assertEqual(pg[0], "B")
        self.assertAlmostEqual(pg[1], (ratio - 1) * 100, delta=0.2)
        e = b["rev"]["band"]["pct"] / 100
        self.assertAlmostEqual(pg[2], (ratio * (1 - e) - 1) * 100, delta=0.2)
        self.assertAlmostEqual(pg[3], (ratio * (1 + e) - 1) * 100, delta=0.2)

    def test_n3_method_a_needs_a_narrow_band_else_b(self):
        closes = [[(LAST - timedelta(days=7 * (103 - k))).isoformat(), 100 * (1 + 0.004 * k) * (1.1 if k % 4 == 0 else 0.95)] for k in range(104)]
        b = run(one(price={"last": 100.0, "ccy": "USD", "closes": closes, "shares_common": 1e9}))
        self.assertEqual(b["px"]["v"], "QUOTED")
        lo, mid, hi = b["px"]["h12"]
        self.assertEqual(b["pg"][0], "A" if hi - lo < abs(mid) else "B")
        if b["pg"][0] == "A":
            self.assertEqual(b["pg"][1:], [mid, lo, hi])
        wide = el.price_estimate(one(), {"_f": [1.0] * 4, "_base": [1.0] * 4, "band": {"pct": None}}, {"v": "QUOTED", "h12": [-50, 10, 200]})
        self.assertEqual(wide, ["B", 0.0, None, None])   # a band wider than |base| is not method A; a missing band stays undefined

    def test_n3_capped_name_gets_the_clamped_growth(self):
        qs = [{"end": e, "revenue": 50.0} for e in ENDS[:8]] + [{"end": e, "revenue": 125.0} for e in ENDS[8:]]
        b = run(one(quarters=qs))
        self.assertIsNone(b["rev"]["lv"])
        self.assertEqual(b["rev"]["fy"][2], "CAP")
        self.assertEqual(b["pg"][0], "B")
        self.assertAlmostEqual(b["pg"][1], 100.0, delta=1.0)   # the clamp (GROWTH_CAP = +100 %), not the +150 % of the filing
        self.assertFalse([k for part in ("rev", "ord", "px") for k in b[part] if k.startswith("_")])

    def test_band_falls_back_to_one_year_volatility(self):
        closes = [[(LAST - timedelta(days=7 * (59 - k))).isoformat(), 100 * (1.03 if k % 2 else 0.97) ** 1] for k in range(60)]
        b = run(one(price={"last": 100.0, "ccy": "USD", "closes": closes, "shares_common": 1e9}))
        pg = b["pg"]
        if pg[0] == "B":   # (a revenue band exists in this fixture only when the backtest has history)
            self.assertTrue(len(pg) == 4 or pg[4] == "V")
        vol = el._vol_1y(one(price={"closes": closes}))
        self.assertAlmostEqual(vol, 100 * 0.0606 * 52 ** 0.5, delta=12)
        r = el.price_estimate(one(price={"last": 100.0, "ccy": "USD", "closes": closes}), {"_f": [1.2] * 4, "_base": [1.0] * 4, "band": {"pct": None}}, {"v": None})
        self.assertEqual((r[0], r[4]), ("B", "V"))
        self.assertAlmostEqual(r[3] - r[1], r[1] - r[2], delta=0.2)
        self.assertGreater(r[2], -100)
        self.assertEqual(el.price_estimate(one(), {"_f": [1.2] * 4, "_base": [1.0] * 4, "band": {"pct": None}}, {"v": None})[2:], [None, None])   # no closes: base only
        ok = {"rev": {"lv": None, "reason": "x"}, "ord": {"lv": None, "reason": "x"}, "px": {"v": None, "reason": "y"}}
        self.assertEqual(vm.compact_estimate({**ok, "pg": ["B", 5.0, -10.0, 20.0, "V"]})["pg"], ["B", 5.0, -10.0, 20.0, "V"])
        self.assertNotIn("pg", vm.compact_estimate({**ok, "pg": ["B", 5.0, -10.0, 20.0, "X"]}))

    def test_n3_no_revenue_base_has_no_figure(self):
        self.assertNotIn("pg", run({"symbol": "T1", "layer": "L", "rev_ccy": "USD", "why_no_data": "NO_PERIODIC_REVENUE_SOURCE"}))

    def test_n3_compact_form_is_validated(self):
        ok = {"rev": {"lv": None, "reason": "x"}, "ord": {"lv": None, "reason": "x"}, "px": {"v": None, "reason": "y"}}
        self.assertEqual(vm.compact_estimate({**ok, "pg": ["B", 12.0, 3.0, 20.0]})["pg"], ["B", 12.0, 3.0, 20.0])
        for bad in (["C", 1, 0, 2], ["B", 1, 5, 2], ["B", 1, None, 2], ["A", float("nan"), None, None], ["B", 1, 0]):
            self.assertNotIn("pg", vm.compact_estimate({**ok, "pg": bad}))


class Orders(unittest.TestCase):
    def test_n4_capped_name_runs_l5_on_the_clamped_growth(self):
        qs = [{"end": e, "revenue": 50.0} for e in ENDS[:8]] + [{"end": e, "revenue": 125.0} for e in ENDS[8:]]
        b = run(one(quarters=qs))
        o = b["ord"]
        self.assertEqual((o["lv"], o["cap"]), (5, True))
        self.assertAlmostEqual(o["m12"], 2 * sum(125.0 for _ in range(4)), delta=sum(125.0 for _ in range(4)) * 0.01 + 1)   # base x (1 + 100 %)
        self.assertEqual(vm.compact_estimate(b)["oc"], 1)
        self.assertNotIn("cap", run(one())["ord"])

    def test_a_cyclical_hold_gets_l5_on_the_held_growth_with_its_reason(self):
        o = run(one(layer="memory"))["ord"]
        self.assertEqual((o["lv"], o["cap"], o["hd"]), (5, True, "MEM"))
        self.assertEqual(vm.compact_estimate(run(one(layer="memory")))["oc"], 3)


class PsFact(unittest.TestCase):
    def test_n6_26_weeks_are_enough_for_the_fact_but_not_for_the_price_band(self):
        # 40 weekly closes against quarters known 45 days before: fewer than the 60 the band needs, more than the 26 the fact needs
        closes = [[(LAST - timedelta(days=7 * (39 - k))).isoformat(), 100 + k] for k in range(40)]
        inp = one(price={"last": 139.0, "ccy": "USD", "closes": closes, "shares_common": 1e9})
        self.assertIsNone(el.ps_relative(inp, sum(BASE)))
        pp = el.ps_percentile(inp, sum(BASE))
        self.assertIsNotNone(pp)
        self.assertEqual(pp[1], 40)
        self.assertEqual(vm.compact_estimate({"rev": {"lv": None, "reason": "x"}, "ord": {"lv": None, "reason": "x"}, "px": {"v": None, "reason": "y"}, "pp": pp})["pw"], 40)
        self.assertNotIn("pw", vm.compact_estimate({"rev": {"lv": None, "reason": "x"}, "ord": {"lv": None, "reason": "x"}, "px": {"v": None, "reason": "y"}, "pp": [50, 104]}))


class Names(unittest.TestCase):
    IDENT = {"symbol_shards": {"1": {"rows": [["FN", "NYSE", "US", "United States", "Fabrinet", None], ["MU", "NASDAQ", "US", "United States", "Micron Technology", None],
                                              ["SIVE", "NASDAQ STOCKHOLM", "SWEDEN", "Sweden", "Sivers Semiconductors", None]]}}}

    def test_n7_english_name_fills_only_the_missing(self):
        import build_zh_names as zh
        got = vm.english_name_fallback({"MU": ["美光", "x"]}, ["MU", "FN", "SIVE.ST", "ZZZZ"], self.IDENT, zh.listing_key)
        self.assertEqual(got["MU"], ["美光", "x"])
        self.assertEqual(got["FN"], ["Fabrinet", "EN"])
        self.assertEqual(got["SIVE.ST"], ["Sivers Semiconductors", "EN"])
        self.assertNotIn("ZZZZ", got)
        self.assertEqual(vm.english_name_fallback({}, ["FN"], None, zh.listing_key), {})   # a missing identity file never raises
        lk = {"v": 1, "rows": [{"s": "ENR.DE", "n": "Siemens Energy AG"}, {"s": "XFAB.PA", "n": None}, {"s": "OTHER.DE", "n": "Not In Universe"}]}
        got = vm.english_name_fallback({}, ["ENR.DE", "XFAB.PA", "SIVE.ST"], self.IDENT, zh.listing_key, lk)   # the T13 rows cover what the identity shards lack
        self.assertEqual((got["ENR.DE"], got["SIVE.ST"][0]), (["Siemens Energy AG", "EN"], "Sivers Semiconductors"))
        self.assertNotIn("XFAB.PA", got)
        self.assertNotIn("OTHER.DE", got)


class StaleFact(unittest.TestCase):
    def test_n8_a_stale_base_still_shows_the_reported_yoy(self):
        old = [{"end": e, "revenue": r} for e, r in zip(ENDS[:8], (60.0, 64.0, 68.0, 75.0, 80.0, 85.0, 90.0, 100.0))]   # newest quarter 2025-09-30: older than the anchor limit
        b = run(one(quarters=old))
        self.assertIsNone(b["rev"]["lv"])
        self.assertEqual(b["rev"]["fy"][2], "STALE")
        self.assertEqual(vm.compact_estimate(b)["fy"][2], "STALE")


if __name__ == "__main__":
    unittest.main()


class NonSec(unittest.TestCase):
    FIX = ROOT / "tests/fixtures/nonsec-fundamentals-sample.json"

    def series(self):
        import json
        return json.loads(self.FIX.read_text(encoding="utf-8"))["symbols"]["SIVE.ST"]

    def test_metrics_from_the_recorded_yahoo_series(self):
        import nonsec_fundamentals as nsf
        got = nsf.metrics(self.series(), date(2026, 11, 30))
        self.assertEqual(got["yoy"][:2], [50.0, "2026-09-30"])
        self.assertEqual(got["gm"][0], round((44 + 48 + 52 + 60) / (110 + 120 + 130 + 150) * 100, 1))
        self.assertEqual(got["nim"][0], round((-2 + 1 + 4 + 8) / 510 * 100, 1))
        self.assertEqual(got["nde"][0], round(30 / 30, 2))
        self.assertEqual(got["roic"], "YAHOO_NO_ITEM")   # fix round 3: only the FY2025 balance sheet exists here, the operating-income TTM ends 2026-09: no same-period capital
        self.assertEqual(got["fcf"], "YAHOO_NO_ITEM")   # the fixture has no free-cash-flow item
        self.assertEqual(got["pc"], "NON_SEC")
        self.assertEqual(nsf.metrics(None, date(2026, 11, 30))["gm"], "NONSEC_CACHE_MISSING")

    def test_build_reads_the_cache_only_for_names_without_sec_facts(self):
        out = m.build(["SIVE.ST"], {}, None, TODAY, fund={"SIVE.ST": self.series()})["SIVE.ST"]
        xs = out["xs"]   # [roic, nde, fcf, fm, gm, yoy, nim], values only
        self.assertEqual((xs[4], xs[5]), (round((44 + 48 + 52 + 60) / 510 * 100, 1), 50.0))
        self.assertEqual(out["roic"], "NO_FACTS_FILE")   # the SEC cells keep their reason codes
        self.assertNotIn("xgm", out)
        self.assertEqual(m.build(["SIVE.ST"], {}, None, TODAY)["SIVE.ST"]["roic"], "NO_FACTS_FILE")   # no cache: the old named reason

    def test_quarters_feed_the_revenue_ladder_inputs(self):
        import nonsec_fundamentals as nsf
        qs = nsf.quarters(self.series())
        self.assertEqual((len(qs), nsf.currency(self.series())), (5, "SEK"))
        b = run(one(quarters=qs, rev_ccy="SEK"))
        self.assertIn(b["rev"]["lv"], (3, None))
        self.assertIn("pg", b)


class AnnualBasis(unittest.TestCase):
    @staticmethod
    def ser(**kw):
        def s(rows):
            return [{"asOfDate": d, "currencyCode": "EUR", "reportedValue": {"raw": v}} for d, v in rows]
        return {k: s(v) for k, v in kw.items()}

    def test_annual_yoy_and_ttm_basis_when_there_are_no_four_quarters(self):
        import nonsec_fundamentals as nsf
        got = nsf.metrics(self.ser(annualTotalRevenue=[("2025-03-31", 200.0), ("2026-03-31", 150.0)], annualNetIncome=[("2026-03-31", 15.0)],
                                   annualGrossProfit=[("2026-03-31", 60.0)]), date(2026, 12, 1))
        self.assertEqual(got["yoy"][0], -25.0)
        self.assertEqual(got["yb"][:2], [1, "2026-03-31"])   # the Worker words it 年度 YoY（FY2026）
        self.assertEqual(got["tb"][:2], [1, "2026-03-31"])   # TTM = the annual value of that fiscal year
        self.assertEqual((got["nim"][0], got["gm"][0]), (10.0, 40.0))
        self.assertEqual(nsf.annual(self.ser(annualTotalRevenue=[("2025-03-31", 200.0), ("2026-03-31", 150.0)])), {"end": "2026-03-31", "revenue": 150.0, "prior": 200.0})

    def test_four_quarters_and_one_year_have_no_year_ago_figure_and_say_so(self):
        import nonsec_fundamentals as nsf
        q = [("2025-12-31", 10.0), ("2026-03-31", 11.0), ("2026-06-30", 12.0), ("2026-09-30", 13.0)]
        got = nsf.metrics(self.ser(quarterlyTotalRevenue=q, quarterlyNetIncome=q, annualTotalRevenue=[("2025-12-31", 40.0)]), date(2026, 12, 1))
        self.assertEqual(got["yoy"], "YAHOO_ONE_YEAR_ONLY")
        self.assertNotIn("tb", got)   # four consecutive quarters: the TTM is the quarters
        self.assertEqual(got["nim"][0], 100.0)
        qs = [("2025-06-30", 10.0), ("2025-12-31", 11.0), ("2026-03-31", 12.0), ("2026-06-30", 13.0)]   # a skipped quarter: the quarters are not consecutive
        self.assertEqual(nsf.metrics(self.ser(quarterlyTotalRevenue=qs, quarterlyNetIncome=qs, annualTotalRevenue=[("2025-12-31", 40.0)], annualNetIncome=[("2025-12-31", 4.0)]), date(2026, 12, 1))["tb"][:2], [1, "2025-12-31"])


class Round3(unittest.TestCase):
    def test_roic_uses_the_balance_sheet_of_the_ttm_end(self):
        import nonsec_fundamentals as nsf
        q = ["2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]
        s = lambda rows: [{"asOfDate": d, "currencyCode": "KRW", "reportedValue": {"raw": v}} for d, v in rows]  # noqa: E731
        ser = {"quarterlyTotalRevenue": s(zip(q, [100.0] * 4)), "quarterlyOperatingIncome": s(zip(q, [25.0] * 4)),
               "quarterlyTotalDebt": s([("2026-09-30", 100.0)]), "quarterlyCashAndCashEquivalents": s([("2026-09-30", 50.0)]), "quarterlyStockholdersEquity": s([("2026-09-30", 400.0)]),
               "annualTotalDebt": s([("2025-12-31", 10.0)]), "annualCashAndCashEquivalents": s([("2025-12-31", 10.0)]), "annualStockholdersEquity": s([("2025-12-31", 90.0)])}
        self.assertEqual(nsf.metrics(ser, date(2026, 12, 1))["roic"][0], round(100 * 0.79 / 450 * 100, 1))   # 17.6 %, not 100 x 0.79 / 90

    def test_held_price_growth_carries_its_clamped_growth(self):
        qs = [{"end": e, "revenue": 50.0} for e in ENDS[:8]] + [{"end": e, "revenue": 125.0} for e in ENDS[8:]]
        b = run(one(quarters=qs))
        self.assertEqual(b["ph"][0], "CAP")
        self.assertAlmostEqual(b["ph"][1], 100.0, delta=0.5)
        self.assertEqual(b["ph"][1], b["pg"][1])   # one share basis for label and number
        sh = run(one(qs=None, quarters=qs, shares={"basic_now": 90.0, "diluted_latest": 100.0}))
        self.assertEqual(sh["ph"][1], sh["pg"][1])
        self.assertLess(sh["pg"][1], b["pg"][1])   # the dilution-adjusted figure is the one printed
        self.assertEqual(vm.compact_estimate(b)["ph"], b["ph"])
        self.assertNotIn("ph", run(one()))   # a name with a shown estimate has no hold label


class CompanyBlobBudget(unittest.TestCase):
    """The company view model must keep its ladders: the builder falls back to the plain cards when the rich ones do not fit, which would bring every blank back."""
    REPORT = __import__("json").loads((ROOT / "tests/golive/fixtures/kv-prior/k013.bin").read_bytes())
    CAP = 60_000   # v3.5.8 O3: per shard (the whole blob was capped at 85 KB before the split)

    def test_the_builder_keeps_the_ladders_of_all_cards_with_every_new_key(self):
        import json
        from test_v346_estimate_ladders import FIXTURE
        blocks = el.build_all(FIXTURE, AS_OF)["blocks"]
        tickers = [str(r["ticker"]).upper() for r in self.REPORT["universe"]]
        block = {**blocks["MU"], "pg": ["B", 49.2, 20.7, 77.7], "ph": ["MEM", 49.2], "pot": ["中", "單期"], "pp": [57, 90]}
        sec = {k: [12.3, "2026-09-03", "2026-10-09"] for k in ("roic", "roe", "dr", "nde", "fcf", "fm", "rc", "r2", "pc", "gm")}
        nonsec = {**{k: "NO_FACTS_FILE" for k in sec}, "xs": [55.0, 0.15, 122290728000000.0, 45.4, 81.6, 23.0, 8.6],
                  "yb": [1, "2026-03-31", "2026-03-31"], "tb": [1, "2026-03-31", "2026-03-31"]}
        metrics = {t: dict(nonsec if i % 3 == 2 else sec) for i, t in enumerate(tickers)}   # a third of the pool non-SEC (the live pool has 21 of 61)
        rich = vm.build_company_view_models(self.REPORT, report_sha256="a" * 64, option_index={}, ladders={t: block for t in tickers}, metrics=metrics)
        cards = {t: c for body in rich.values() for t, c in json.loads(body)["cards"].items()}
        self.assertEqual(sorted(cards), sorted(tickers))
        self.assertLessEqual(len(rich), vm.COMPANY_SHARDS_MAX)
        self.assertTrue(all("estimate_ladders" in c and "mx" in c for c in cards.values()), "the builder dropped the ladders or the metrics")
        self.assertTrue(all(len(b.encode()) <= self.CAP for b in rich.values()))

    def test_the_replica_company_view_model_is_within_the_budget(self):
        import json, os
        path = os.environ.get("V357_REPLICA_VM")
        if not path:
            self.skipTest("V357_REPLICA_VM = the replica v213_vm_company_v1.json (live seal plus the v3.5.7 figures)")
        raw = Path(path).read_bytes()
        cards = json.loads(raw)["cards"]
        self.assertEqual(len(cards), 61)
        self.assertTrue(all("estimate_ladders" in c for c in cards.values()))
        self.assertLessEqual(len(raw), self.CAP)


class ScorecardLedger(unittest.TestCase):
    def test_a_sealed_card_still_feeds_the_t16_ledger_with_the_same_rows(self):
        import estimate_scorecard as sc
        for kw in ({}, {"guidance": __import__("test_v346_estimate_ladders").guide()}):   # trend level and L1
            block = run(one(**kw))
            sealed = vm.card_block(block)
            raw_rows, card_rows = sc.rows_from_block("T1", block, "r1"), sc.rows_from_block("T1", sealed, "r1")
            self.assertTrue(card_rows)
            self.assertEqual(card_rows, raw_rows)
            tickers = [str(r["ticker"]).upper() for r in CompanyBlobBudget.REPORT["universe"]]
            blobs = vm.build_company_view_models(CompanyBlobBudget.REPORT, report_sha256="a" * 64, option_index={}, ladders={t: block for t in tickers})
            sealed_card = __import__("json").loads(blobs[vm.VM_COMPANY_KEY])["cards"][tickers[0]]["estimate_ladders"]   # a block as the seal-time scorecard reads it back
            self.assertEqual(sc.rows_from_block("T1", sealed_card, "r1"), raw_rows)
        self.assertIn("an", vm.card_block(run(one()))["rev"])   # the anchor stays in the sealed card (the ledger reads it)
