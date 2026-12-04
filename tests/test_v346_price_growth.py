"""v3.4.6 (2b) T08 price-growth golden tests: formula, TSM 5:1 ADR/FX, percent only, no-price variant."""
from __future__ import annotations
import json, sys, unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT / "scripts")); sys.path.insert(0, str(ROOT / "tests"))
import estimate_ladders as el  # noqa: E402
from test_v346_estimate_ladders import AS_OF, BASE, FIXTURE, one, run  # noqa: E402

class PriceGrowth(unittest.TestCase):
    closes = staticmethod(lambda: [[(date(2026, 11, 27) - timedelta(days=7 * (103 - k))).isoformat(), 100 * (1 + 0.004 * k) * (1.1 if k % 4 == 0 else 0.95)] for k in range(104)])
    def test_tsm_five_to_one_market_cap_and_ps(self):
        self.assertEqual(el.adr_ratio("TSM"), 5)
        p = {"last": 200.0, "ccy": "USD", "closes": self.closes(), "shares_common": 25.93e9, "is_ads": True, "fx": {"TWD": 0.0312}}
        inp = one(symbol="TSM", rev_ccy="TWD", price=p)
        self.assertAlmostEqual(el.market_cap_usd(inp), 200.0 * 25.93e9 / 5, delta=1e4)
        self.assertAlmostEqual(el.market_cap_usd({**inp, "price": {**p, "is_ads": False}}), 200.0 * 25.93e9, delta=1e4)
        self.assertAlmostEqual(el.ps_now_usd(inp, sum(BASE)), (200.0 * 25.93e9 / 5) / (sum(BASE) * 0.0312), delta=1e-6)
        self.assertEqual(run(inp)["px"]["adr"], 5)
    def test_formula_and_percent_only(self):
        inp = one(price={"last": 100.0, "ccy": "USD", "closes": self.closes(), "shares_common": 1e9}, shares={"basic_now": 99.0, "diluted_latest": 100.0})
        b = run(inp); px = b["px"]; self.assertEqual(px["v"], "QUOTED")
        want = (b["rev"]["m12"] / sum(BASE) * el._pct(el.ps_relative(inp, sum(BASE)), 50) * 0.99 - 1) * 100
        self.assertAlmostEqual(px["h12"][1], want, delta=abs(want) * 0.01 + 0.1)
        self.assertTrue(px["h12"][0] <= px["h12"][1] <= px["h12"][2] and px["sr_ok"])
    def test_no_price_variant_is_labelled_and_uses_the_revenue_band(self):
        px = run(one())["px"]; self.assertEqual((px["v"], px["why"], px["label"]), ("無報價情境", "NO_QUOTE", "固定倍數"))
        e, r12 = run(one())["rev"]["band"]["pct"] / 100, run(one())["rev"]["m12"] / sum(BASE)
        self.assertAlmostEqual(px["h12"][1], (r12 - 1) * 100, delta=0.5); self.assertAlmostEqual(px["h12"][2] - px["h12"][1], e * r12 * 100, delta=0.6)
        short = run(one(price={"last": 100.0, "ccy": "USD", "closes": self.closes()[-20:], "shares_common": 1e9}))["px"]
        self.assertEqual((short["v"], short["why"]), ("無報價情境", "PS_HISTORY_SHORT"))
    @staticmethod
    def long_series(drift=0.0):
        qs, v, last = [], 100.0, date(2026, 11, 27)
        for k in range(20):
            qs.append({"end": date(2021 + (k + 3) // 4, ((k + 3) % 4 + 1) * 3, 30 if ((k + 3) % 4 + 1) in (2, 3) else 31).isoformat(), "revenue": v}); v *= 1.05
        return qs, [[day.isoformat(), 0.5 * sum([q["revenue"] for q in qs if (day - date.fromisoformat(q["end"])).days >= el.FILING_LAG_DAYS][-4:] or [400.0]) * (1 + drift) ** k] for k in range(156) for day in [last - timedelta(days=7 * (155 - k))]]
    def test_price_band_is_its_own_walk_forward_backtest_not_the_revenue_band(self):
        qs, rows = self.long_series(); inp = one(quarters=qs, price={"last": rows[-1][1], "ccy": "USD", "closes": rows, "shares_common": 1e9})
        bt, px = el.px_backtest(inp), run(inp)["px"]
        self.assertGreaterEqual(bt["n"], el.PX_BACKTEST_MIN); self.assertLess(bt["pct"], 25.0)
        self.assertEqual((px["v"], px["band"]["h"], px["band"]["scope"], px["band"]["n"], px["band"]["pct"]), ("QUOTED", "12M", "股價自身3年回測", bt["n"], bt["pct"]))
        self.assertNotEqual(px["band"], run(inp)["rev"]["band"])
        short = run(one(price={"last": 100.0, "ccy": "USD", "closes": self.closes(), "shares_common": 1e9}))["px"]
        self.assertEqual((short["band"]["pct"], short["band"]["why"], run(one())["px"]["band"]["why"]), (None, "股價回測樣本不足", "無報價，無股價回測"))
    def test_implausible_growth_is_withheld_with_a_reason_instead_of_the_number(self):
        qs, rows = self.long_series()
        r_bad = [[d, c * (20.0 if i < len(rows) - 20 else 1.0)] for i, (d, c) in enumerate(rows)]
        px = run(one(quarters=qs, price={"last": r_bad[-1][1], "ccy": "USD", "closes": r_bad, "shares_common": 1e9}))["px"]
        self.assertEqual(px, {"v": None, "reason": el.PX_RANGE_REASON}); self.assertLessEqual(len(px["reason"]), 60)
        with mock.patch.object(el, "PX_SPREAD_MAX", -1.0):
            self.assertEqual(run(one(quarters=qs, price={"last": rows[-1][1], "ccy": "USD", "closes": rows, "shares_common": 1e9}))["px"]["reason"], el.PX_SPREAD_REASON)
        self.assertEqual(el.build_all({"T1": one(quarters=qs, price={"last": rows[-1][1], "ccy": "USD", "closes": rows, "shares_common": 1e9})}, AS_OF)["coverage"]["px"]["n"], 1)
    def test_no_dollar_target_text_anywhere(self):
        res = el.build_all(FIXTURE, AS_OF); self.assertNotIn("$", json.dumps(res, ensure_ascii=False)); self.assertNotIn("target", json.dumps(res).lower())
    def test_missing_shares_ratio_is_flagged_not_hidden(self):
        px = run(one())["px"]; self.assertEqual((px["sr"], px["sr_ok"]), (1.0, False))

if __name__ == "__main__": unittest.main()
