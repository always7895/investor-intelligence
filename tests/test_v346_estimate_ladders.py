"""v3.4.6 (2b) golden tests: revenue/order ladders, band, TSM 5:1, percent-only price growth, 61-capturer coverage, card embedding."""
from __future__ import annotations

import re
import copy
import json
import sys
import unittest
from datetime import date, timedelta
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "tests/fixtures"))

import estimate_ladders as el  # noqa: E402
import make_v346_ladders as gen  # noqa: E402

AS_OF = date(2026, 11, 28)
FIXTURE = json.loads((ROOT / "tests/fixtures/v346-ladders-61.json").read_text(encoding="utf-8"))
ENDS = ["2023-12-31", "2024-03-31", "2024-06-30", "2024-09-30", "2024-12-31", "2025-03-31",
        "2025-06-30", "2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]
QS8 = [{"end": e, "revenue": r} for e, r in zip(ENDS, (60.0, 64.0, 68.0, 75.0, 80.0, 85.0, 90.0, 100.0, 110.0, 120.0, 130.0, 140.0))]  # 12 quarters
BASE = [110.0, 120.0, 130.0, 140.0]  # the last four quarters


def one(**kw):
    inp = {"symbol": "T1", "layer": "L", "rev_ccy": "USD", "quarters": QS8, "quarters_kind": "FILING"}
    inp.update(kw)
    return inp


def run(inp, peers=None):
    return el.build_all({"T1": inp, **(peers or {})}, AS_OF)["blocks"]["T1"]


def guide(period="Q", **kw):
    g = {"period": period, "amount": 150.0, "gaap": True, "currency": "USD", "start": "2026-10-01", "end": "2026-12-31", "published": "2026-11-05"}
    if period == "FY":
        g.update(end="2027-09-30", amount=600.0)
    g.update(kw)
    return g


class RevenueLadder(unittest.TestCase):
    def test_l1_guidance_quarter_is_never_times_four(self):
        r = run(one(guidance=guide()))["rev"]
        self.assertEqual(r["lv"], 1)
        g = 150.0 / BASE[0] - 1
        want = 150.0 + sum(b * (1 + g) for b in BASE[1:])
        self.assertAlmostEqual(r["m12"], want, delta=want * 0.005)
        self.assertNotAlmostEqual(r["m12"], 4 * 150.0, delta=10.0)  # 4 x the guided quarter would be 600

    def test_l1_fy_and_refusals_fall_through(self):
        self.assertEqual(run(one(guidance=guide("FY")))["rev"]["lv"], 1)
        for bad in (guide(gaap=False), guide(amount=5.0), guide(start="2027-03-01", end="2027-05-30"), guide(currency="EUR")):
            self.assertEqual(run(one(guidance=bad))["rev"]["lv"], 3, bad)

    def test_l2_consensus_needs_three_analysts_and_is_fresh(self):
        c = {"symbol": "T1", "currency": "USD", "captured_at": "2026-11-27T20:00:00Z",
             "quarters": [{"start": "2026-10-01", "end": "2026-12-31", "revenue": 150.0, "analysts": 4}]}
        self.assertEqual(run(one(consensus=c))["rev"]["lv"], 2)
        thin = copy.deepcopy(c)
        thin["quarters"][0]["analysts"] = 2
        self.assertEqual(run(one(consensus=thin))["rev"]["lv"], 3)
        self.assertEqual(run(one(consensus={**c, "captured_at": "2026-11-20T20:00:00Z"}))["rev"]["lv"], 3)
        wild = copy.deepcopy(c)
        wild["quarters"][0]["revenue"] = 1500.0     # 12x the quarterly run rate: the L1 sanity gate applies to the consensus too (F11)
        self.assertEqual(run(one(consensus=wild))["rev"]["lv"], 3)
        self.assertEqual(el._l2(one(consensus=wild), BASE, el.date(2026, 9, 30), "USD", AS_OF), "CONSENSUS_OUT_OF_RANGE")

    def test_l3_l4_l5_and_named_reason(self):
        self.assertEqual(run(one())["rev"]["lv"], 3)
        self.assertEqual(run(one(quarters_kind="MARKET"))["rev"]["lv"], 4)
        annual = one(quarters=[], annual={"end": "2026-06-30", "revenue": 460.0, "prior": 400.0})
        self.assertEqual(run(annual)["rev"]["lv"], 4)
        peers = {f"P{i}": one(symbol=f"P{i}") for i in range(3)}
        res = run(one(quarters=QS8[-4:]), peers)["rev"]  # four quarters, no yoy, no annual pair
        self.assertEqual((res["lv"], res["label"]), (5, el.REV_LABELS[5]))
        nothing = run(one(quarters=[], why_no_data="KR_DART_KEY_MISSING"))["rev"]
        self.assertIsNone(nothing["lv"])
        self.assertEqual(nothing["reason"], "KR_DART_KEY_MISSING")
        self.assertEqual(nothing["tried"][0], "L1:NO_REVENUE_BASE")

    def test_stale_anchor_is_refused_with_reason(self):
        old = [{"end": q["end"].replace("2026", "2025").replace("2025-", "2024-", 1), "revenue": q["revenue"]} for q in QS8[-4:]]
        r = run(one(quarters=[{"end": "2025-12-31", "revenue": 1.0}, {"end": "2026-03-31", "revenue": 1.0},
                              {"end": "2025-09-30", "revenue": 1.0}, {"end": "2025-06-30", "revenue": 1.0}]))["rev"]
        self.assertEqual(r["reason"], "ANCHOR_STALE")
        self.assertIsNone(r["lv"])
        self.assertEqual(len(old), 4)

    def test_values_have_three_significant_figures(self):
        r = run(one())["rev"]
        self.assertEqual(r["m12"], float(f"{r['m12']:.3g}"))
        self.assertEqual(el.sig(1234567.0), 1230000.0)


class Band(unittest.TestCase):
    def test_known_error_and_scope(self):
        self.assertEqual(el._own_errors([100.0] * 6 + [150.0])["L3"], [(150.0 - 100.0) / 150.0])
        bt = {"own": {"A": {"L3": [0.1, 0.2, 0.3]}, "B": {"L3": [0.5]}}, "pool": {"L3": [0.1, 0.2, 0.3, 0.5], "L4": [], "L5": []}}
        self.assertEqual(el.band(bt, "A", "L3"), {"pct": 20.0, "n": 3, "scope": "own", "h": "1Q"})
        self.assertEqual((el.band(bt, "B", "L3")["scope"], el.band(bt, "B", "L3")["n"]), ("pool", 4))
        self.assertEqual(el.band(bt, "B", "L3", proxy=True)["scope"], "proxy_L3")
        self.assertIsNone(el.band(bt, "A", "L4")["pct"])

    def test_constant_growth_has_zero_error(self):
        r = [100 * 1.02 ** k for k in range(12)]
        errs = el._own_errors(r)
        self.assertTrue(errs["L3"] and errs["L4"])
        self.assertTrue(all(e < 1e-9 for e in errs["L3"] + errs["L4"]))

    def test_revenue_band_comes_from_the_backtest(self):
        r = run(one())["rev"]
        self.assertEqual(r["band"]["h"], "1Q")
        self.assertGreaterEqual(r["band"]["n"], 1)


class Orders(unittest.TestCase):
    RPO = {"kind": "RPO", "amount": 1000.0, "as_of": "2026-09-30", "scope_kind": "COMPANY", "share12": 0.4, "share6": 0.2}

    def test_l1_rpo_with_stated_timing_and_linear_half(self):
        o = run(one(orders=self.RPO))["ord"]
        self.assertEqual((o["lv"], o["m12"], o["m6"], o["m6_note"]), (1, 400.0, 200.0, None))
        o = run(one(orders={**self.RPO, "share6": None}))["ord"]
        self.assertEqual((o["m12"], o["m6"], o["m6_note"]), (400.0, 200.0, el.HALVED))

    def test_jump_gate_skips_rpo_levels(self):
        self.assertEqual(run(one(orders={**self.RPO, "prior": 200.0}))["ord"]["lv"], 5)

    def test_l2_claim_l3_layer_share_l4_liability_l5_demand(self):
        claim = {"amount12": 300.0, "currency": "USD", "as_of": "2026-06-30"}
        self.assertEqual(run(one(claim=claim))["ord"]["lv"], 2)
        peers = {f"P{i}": one(symbol=f"P{i}", orders={**self.RPO, "share12": 0.3 + 0.1 * i}) for i in range(3)}
        no_timing = {k: v for k, v in self.RPO.items() if k not in ("share12", "share6")}
        o = run(one(orders=no_timing), peers)["ord"]
        self.assertEqual((o["lv"], o["m12"]), (3, 400.0))  # median of 0.3 / 0.4 / 0.5 x 1000
        liab = {"amount": 60.0, "as_of": "2026-09-30"}
        o = run(one(contract_liability=liab))["ord"]
        self.assertEqual((o["lv"], o["label"]), (4, "預收款/合約負債(不是訂單)"))
        old = run(one(contract_liability={**liab, "as_of": "2025-06-30"}))["ord"]  # a liability older than the anchor age limit is no floor (F9)
        self.assertEqual(old["lv"], 5)
        small = run(one(contract_liability={**liab, "amount": 5.0}))["ord"]  # 5 / 500 < 0.05
        self.assertEqual((small["lv"], small["label"]), (5, "營收推估需求量(非已簽約訂單)"))

    def test_no_revenue_base_gives_named_reason(self):
        o = run(one(quarters=[], why_no_data="JP_EDINET_KEY_MISSING"))["ord"]
        self.assertEqual((o["lv"], o["reason"]), (None, "JP_EDINET_KEY_MISSING"))

    def test_l4_l5_labels_say_order_only_in_the_mandated_negation(self):
        self.assertEqual(el.ORD_LABELS[4], "預收款/合約負債(不是訂單)")
        self.assertEqual(el.ORD_LABELS[5], "營收推估需求量(非已簽約訂單)")
        self.assertTrue(all("訂單" not in v for v in el.REV_LABELS.values()))
        self.assertFalse(any(re.search(r"[A-Z]+_[A-Z0-9_]+", v) for v in [*el.REV_LABELS.values(), *el.ORD_LABELS.values()]))   # v3.5.0b B1: no internal code in user text
        seen = set()
        for b in el.build_all(FIXTURE, AS_OF)["blocks"].values():
            o = b["ord"]
            if o["lv"] in (4, 5):
                seen.add(o["lv"])
                self.assertEqual(o["label"], el.ORD_LABELS[o["lv"]])
                self.assertEqual(o["label"].replace("(不是訂單)", "").replace("(非已簽約訂單)", "").count("訂單"), 0)
            self.assertNotIn("訂單", b["rev"].get("label", ""))
        self.assertEqual(seen, {4, 5})


class Fixture61(unittest.TestCase):
    def test_zero_blank_estimates_and_n_over_N(self):
        self.assertEqual(len(FIXTURE), 61)
        res = el.build_all(FIXTURE, AS_OF)
        for name, b in res["blocks"].items():
            for part in (b["rev"], b["ord"]):
                self.assertTrue(part["lv"] is not None or part["reason"], name)
            self.assertTrue(b["px"]["v"] or b["px"]["reason"], name)
        for key, cov in res["coverage"].items():
            self.assertEqual(cov["N"], 61)
            self.assertEqual(cov["n"] + sum(cov.get("reasons", {}).values()), 61, key)
            for b in res["blocks"].values():
                self.assertEqual(b["cov"][key], [cov["n"], 61])
        self.assertEqual(res["coverage"]["rev"]["n"], 50)  # 3 named key-gated / no-source names, plus the 8 memory-layer names whose estimate is withheld since v3.5.4
        self.assertEqual(set(res["coverage"]["rev"]["reasons"]), {"NO_PERIODIC_REVENUE_SOURCE", "KR_DART_KEY_MISSING", "JP_EDINET_KEY_MISSING", el.REV_HOLD})
        self.assertEqual(set(res["coverage"]["rev"]["by_level"]), {"1", "2", "3", "4", "5"})
        self.assertEqual(set(res["coverage"]["ord"]["by_level"]), {"1", "2", "3", "4", "5"})

    def test_deterministic_and_matches_generator(self):
        a, b = el.build_all(FIXTURE, AS_OF), el.build_all(copy.deepcopy(FIXTURE), AS_OF)
        self.assertEqual(json.dumps(a, sort_keys=True), json.dumps(b, sort_keys=True))
        self.assertEqual(json.loads(json.dumps(gen.build())), FIXTURE)


class V354Honesty(unittest.TestCase):
    """v3.5.4: a capped or cyclical revenue growth is not extrapolated (the reported fact stays), and the P/S percentile is a fact."""
    ENDS8 = ENDS[-8:]
    CAPPED = [{"end": e, "revenue": r} for e, r in zip(ENDS8, (10.0, 10.0, 10.0, 10.0, 35.6, 35.6, 35.6, 35.6))]   # MU-like: +256% year over year

    def test_a_capped_growth_shows_the_fact_not_the_cap(self):
        r = run(one(quarters=self.CAPPED))["rev"]
        self.assertEqual((r["lv"], r["reason"], r["fy"]), (None, el.REV_HOLD, [256.0, "T", "CAP"]))
        self.assertLessEqual(len(r["reason"]), 60)
        g, why = el._growth([2.56, 2.56])
        self.assertEqual((g, why), (1.0, "CAPPED"))   # the flag _growth carries
        self.assertEqual(el._growth([0.4, 0.44])[1], None)
        self.assertEqual(el._growth([-0.7, -0.7]), (-0.5, "CAPPED"))
        b = run(one(quarters=self.CAPPED))
        self.assertIsNone(b["px"]["v"])   # the price chain starts from the withheld revenue
        self.assertEqual(b["px"]["reason"], el.REV_HOLD)

    def test_r47_annual_only_names_are_labelled_fiscal_year_and_a_capped_layer_median_is_withheld(self):
        r = run(one(quarters=None, annual={"end": "2026-06-30", "revenue": 3.0e9, "prior": 1.0e9}))["rev"]
        self.assertEqual((r["lv"], r["fy"]), (None, [200.0, "Y", "CAP"]))   # a fiscal year, not "近 12 月"
        capped = lambda **kw: one(quarters=QS8[-4:], yoy=None, yoy_prev=None, **kw)  # noqa: E731
        peers = {f"P{i}": one(symbol=f"P{i}", yoy=2.0, yoy_prev=2.0) for i in range(3)}   # every peer grows at the cap
        got = run(capped(), peers)["rev"]
        self.assertEqual(got["lv"], None)
        self.assertEqual(got["reason"], "NO_COHORT")   # v3.5.8 (Neon R2 F1): peers on the growth clamp are left out of the layer median, so there is none

    def test_inventory_growing_faster_than_revenue_withholds_a_normal_growth(self):
        normal = run(one())["rev"]
        self.assertEqual(normal["lv"], 3)
        self.assertNotIn("fy", normal)
        built = run(one(inv_yoy=0.2))["rev"]   # revenue +40.8 %, inventory +20 %: the estimate stays
        self.assertEqual(built["lv"], 3)
        stock = run(one(inv_yoy=0.6))["rev"]   # inventory +60 % against revenue +40.8 %
        self.assertEqual((stock["lv"], stock["fy"]), (None, [40.8, "T", "INV"]))
        self.assertEqual(run(one(inv_yoy=0.6, quarters=self.CAPPED))["rev"]["fy"][2], "CAP")   # the cap is named first

    def test_the_memory_layer_is_withheld_and_a_short_history_reports_the_latest_quarter(self):
        r = run(one(layer="memory", quarters=QS8[-6:]))["rev"]
        self.assertEqual((r["lv"], r["fy"][1:]), (None, ["Q", "MEM"]))
        self.assertAlmostEqual(r["fy"][0], (140 / 100 - 1) * 100, delta=0.05)   # the newest quarter against the same quarter a year earlier
        self.assertEqual(run(one(layer="memory", quarters=QS8[-4:]))["rev"]["tried"][0][:3], "L1:")   # no year-ago quarters: still a named hold, no fact
        self.assertNotIn("fy", run(one(layer="memory", quarters=QS8[-4:]))["rev"])

    def test_order_estimates_that_do_not_come_from_revenue_survive_the_hold(self):
        o = run(one(layer="memory", orders={"kind": "RPO", "scope_kind": "COMPANY", "amount": 5e9, "as_of": "2026-09-30", "share12": 0.4}))["ord"]
        self.assertEqual((o["lv"], o["m12"]), (1, 2e9))
        held = run(one(layer="memory"))["ord"]   # fix round 1 (owner: no dash): L5 runs on the held growth and says which hold
        self.assertEqual((held["lv"], held["cap"], held["hd"]), (5, True, "MEM"))

    def test_the_ps_percentile_is_the_share_of_weeks_not_dearer_than_today(self):
        with mock.patch.object(el, "ps_relative", return_value=[0.5, 0.8, 1.0, 1.2]):
            self.assertEqual(el.ps_percentile({}, 1.0), [75, 4])
        with mock.patch.object(el, "ps_relative", return_value=None):
            self.assertIsNone(el.ps_percentile({}, 1.0))
        inp = one(price={"last": 100.0, "ccy": "USD", "closes": [[(date(2026, 11, 27) - timedelta(days=7 * (103 - k))).isoformat(), 100.0 * (1 + 0.01 * k)] for k in range(104)], "shares_common": 1e9})
        got = run(inp)["pp"]
        self.assertTrue(0 <= got[0] <= 100 and got[1] >= el.PS_MIN_SAMPLES)
        self.assertNotIn("pp", run(one()))   # no quote: no percentile


if __name__ == "__main__":
    unittest.main()
