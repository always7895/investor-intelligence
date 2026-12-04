"""v3.4.6 (2b) golden tests: revenue/order ladders, band, TSM 5:1, percent-only price growth, 61-capturer coverage."""
from __future__ import annotations
import copy, json, re, sys, unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT / "scripts", ROOT / "tests", ROOT / "tests/fixtures"): sys.path.insert(0, str(p))
import estimate_ladders as el, make_v346_ladders as gen  # noqa: E402

AS_OF = date(2026, 11, 28)
FIXTURE = json.loads((ROOT / "tests/fixtures/v346-ladders-61.json").read_text(encoding="utf-8"))
ENDS = ["2023-12-31", "2024-03-31", "2024-06-30", "2024-09-30", "2024-12-31", "2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]
QS8 = [{"end": e, "revenue": r} for e, r in zip(ENDS, (60.0, 64.0, 68.0, 75.0, 80.0, 85.0, 90.0, 100.0, 110.0, 120.0, 130.0, 140.0))]
BASE = [110.0, 120.0, 130.0, 140.0]

def one(**kw): return {"symbol": "T1", "layer": "L", "rev_ccy": "USD", "quarters": QS8, "quarters_kind": "FILING", **kw}
def run(inp, peers=None): return el.build_all({"T1": inp, **(peers or {})}, AS_OF)["blocks"]["T1"]
def guide(period="Q", **kw):
    return {"period": period, "amount": 600.0 if period == "FY" else 150.0, "gaap": True, "currency": "USD", "start": "2026-10-01", "end": "2027-09-30" if period == "FY" else "2026-12-31", "published": "2026-11-05", **kw}

class RevenueLadder(unittest.TestCase):
    def test_l1_l2_l3_l4_l5_and_refusals(self):
        r = run(one(guidance=guide()))["rev"]; g = 150.0 / BASE[0] - 1; want = 150.0 + sum(b * (1 + g) for b in BASE[1:])
        self.assertEqual(r["lv"], 1); self.assertAlmostEqual(r["m12"], want, delta=want * 0.005); self.assertNotAlmostEqual(r["m12"], 4 * 150.0, delta=10.0)
        self.assertEqual(run(one(guidance=guide("FY")))["rev"]["lv"], 1)
        for bad in (guide(gaap=False), guide(amount=5.0), guide(start="2027-03-01", end="2027-05-30"), guide(currency="EUR")): self.assertEqual(run(one(guidance=bad))["rev"]["lv"], 3, bad)
        c = {"symbol": "T1", "currency": "USD", "captured_at": "2026-11-27T20:00:00Z", "quarters": [{"start": "2026-10-01", "end": "2026-12-31", "revenue": 150.0, "analysts": 4}]}
        self.assertEqual(run(one(consensus=c))["rev"]["lv"], 2)
        for mut in ({**c, "quarters": [{**c["quarters"][0], "analysts": 2}]}, {**c, "captured_at": "2026-11-20T20:00:00Z"}, {**c, "quarters": [{**c["quarters"][0], "revenue": 1500.0}]}):
            self.assertEqual(run(one(consensus=mut))["rev"]["lv"], 3)
        self.assertEqual(el._l2(one(consensus={**c, "quarters": [{**c["quarters"][0], "revenue": 1500.0}]}), BASE, el.date(2026, 9, 30), "USD", AS_OF), "CONSENSUS_OUT_OF_RANGE")
        self.assertEqual((run(one())["rev"]["lv"], run(one(quarters_kind="MARKET"))["rev"]["lv"], run(one(quarters=[], annual={"end": "2026-06-30", "revenue": 460.0, "prior": 400.0}))["rev"]["lv"]), (3, 4, 4))
        res = run(one(quarters=QS8[-4:]), {f"P{i}": one(symbol=f"P{i}") for i in range(3)})["rev"]
        self.assertEqual((res["lv"], res["label"]), (5, el.REV_LABELS[5]))
        nothing = run(one(quarters=[], why_no_data="KR_DART_KEY_MISSING"))["rev"]
        self.assertEqual((nothing["lv"], nothing["reason"], nothing["tried"][0]), (None, "KR_DART_KEY_MISSING", "L1:NO_REVENUE_BASE"))
    def test_stale_anchor_and_sig_figs(self):
        old = [{"end": q["end"].replace("2026", "2025").replace("2025-", "2024-", 1), "revenue": q["revenue"]} for q in QS8[-4:]]
        r = run(one(quarters=[{"end": e, "revenue": 1.0} for e in ("2025-12-31", "2026-03-31", "2025-09-30", "2025-06-30")]))["rev"]
        self.assertEqual((r["reason"], r["lv"], len(old)), ("ANCHOR_STALE", None, 4))
        r2 = run(one())["rev"]; self.assertEqual((r2["m12"], el.sig(1234567.0)), (float(f"{r2['m12']:.3g}"), 1230000.0))

class Band(unittest.TestCase):
    def test_band_errors_scope_and_backtest(self):
        self.assertEqual(el._own_errors([100.0] * 6 + [150.0])["L3"], [(150.0 - 100.0) / 150.0])
        bt = {"own": {"A": {"L3": [0.1, 0.2, 0.3]}, "B": {"L3": [0.5]}}, "pool": {"L3": [0.1, 0.2, 0.3, 0.5], "L4": [], "L5": []}}
        self.assertEqual(el.band(bt, "A", "L3"), {"pct": 20.0, "n": 3, "scope": "own", "h": "1Q"})
        self.assertEqual((el.band(bt, "B", "L3")["scope"], el.band(bt, "B", "L3")["n"], el.band(bt, "B", "L3", proxy=True)["scope"], el.band(bt, "A", "L4")["pct"]), ("pool", 4, "proxy_L3", None))
        errs = el._own_errors([100 * 1.02 ** k for k in range(12)])
        self.assertTrue(errs["L3"] and errs["L4"] and all(e < 1e-9 for e in errs["L3"] + errs["L4"]))
        r = run(one())["rev"]; self.assertEqual(r["band"]["h"], "1Q"); self.assertGreaterEqual(r["band"]["n"], 1)

class Orders(unittest.TestCase):
    RPO = {"kind": "RPO", "amount": 1000.0, "as_of": "2026-09-30", "scope_kind": "COMPANY", "share12": 0.4, "share6": 0.2}
    def test_orders_tiers_jump_gate_and_labels(self):
        self.assertEqual((lambda o: (o["lv"], o["m12"], o["m6"], o["m6_note"]))(run(one(orders=self.RPO))["ord"]), (1, 400.0, 200.0, None))
        self.assertEqual((lambda o: (o["m12"], o["m6"], o["m6_note"]))(run(one(orders={**self.RPO, "share6": None}))["ord"]), (400.0, 200.0, el.HALVED))
        self.assertEqual(run(one(orders={**self.RPO, "prior": 200.0}))["ord"]["lv"], 5)
        self.assertEqual(run(one(claim={"amount12": 300.0, "currency": "USD", "as_of": "2026-06-30"}))["ord"]["lv"], 2)
        peers = {f"P{i}": one(symbol=f"P{i}", orders={**self.RPO, "share12": 0.3 + 0.1 * i}) for i in range(3)}
        o3 = run(one(orders={k: v for k, v in self.RPO.items() if k not in ("share12", "share6")}), peers)["ord"]
        self.assertEqual((o3["lv"], o3["m12"]), (3, 400.0))
        liab = {"amount": 60.0, "as_of": "2026-09-30"}
        self.assertEqual((lambda o: (o["lv"], o["label"]))(run(one(contract_liability=liab))["ord"]), (4, "預收款/合約負債(不是訂單)"))
        self.assertEqual(run(one(contract_liability={**liab, "as_of": "2025-06-30"}))["ord"]["lv"], 5)
        self.assertEqual((lambda o: (o["lv"], o["label"]))(run(one(contract_liability={**liab, "amount": 5.0}))["ord"]), (5, "營收推估需求量(非已簽約訂單)"))
        self.assertEqual((lambda o: (o["lv"], o["reason"]))(run(one(quarters=[], why_no_data="JP_EDINET_KEY_MISSING"))["ord"]), (None, "JP_EDINET_KEY_MISSING"))
        self.assertEqual((el.ORD_LABELS[4], el.ORD_LABELS[5]), ("預收款/合約負債(不是訂單)", "營收推估需求量(非已簽約訂單)"))
        self.assertTrue(all("訂單" not in v for v in el.REV_LABELS.values()))
        self.assertFalse(any(re.search(r"[A-Z]+_[A-Z0-9_]+", v) for v in [*el.REV_LABELS.values(), *el.ORD_LABELS.values()]))
        seen = set()
        for b in el.build_all(FIXTURE, AS_OF)["blocks"].values():
            o = b["ord"]
            if o["lv"] in (4, 5): seen.add(o["lv"]); self.assertEqual(o["label"], el.ORD_LABELS[o["lv"]]); self.assertEqual(o["label"].replace("(不是訂單)", "").replace("(非已簽約訂單)", "").count("訂單"), 0)
            self.assertNotIn("訂單", b["rev"].get("label", ""))
        self.assertEqual(seen, {4, 5})

class Fixture61(unittest.TestCase):
    def test_zero_blank_estimates_and_determinism(self):
        self.assertEqual(len(FIXTURE), 61); res = el.build_all(FIXTURE, AS_OF)
        for name, b in res["blocks"].items():
            for part in (b["rev"], b["ord"]): self.assertTrue(part["lv"] is not None or part["reason"], name)
            self.assertTrue(b["px"]["v"] or b["px"]["reason"], name)
        for key, cov in res["coverage"].items():
            self.assertEqual((cov["N"], cov["n"] + sum(cov.get("reasons", {}).values())), (61, 61), key)
            for b in res["blocks"].values(): self.assertEqual(b["cov"][key], [cov["n"], 61])
        self.assertEqual((res["coverage"]["rev"]["n"], set(res["coverage"]["rev"]["reasons"]), set(res["coverage"]["rev"]["by_level"]), set(res["coverage"]["ord"]["by_level"])),
                         (50, {"NO_PERIODIC_REVENUE_SOURCE", "KR_DART_KEY_MISSING", "JP_EDINET_KEY_MISSING", el.REV_HOLD}, {"1", "2", "3", "4", "5"}, {"1", "2", "3", "4", "5"}))
        self.assertEqual(json.dumps(res, sort_keys=True), json.dumps(el.build_all(copy.deepcopy(FIXTURE), AS_OF), sort_keys=True))
        self.assertEqual(json.loads(json.dumps(gen.build())), FIXTURE)

class V354Honesty(unittest.TestCase):
    ENDS8 = ENDS[-8:]
    CAPPED = [{"end": e, "revenue": r} for e, r in zip(ENDS8, (10.0, 10.0, 10.0, 10.0, 35.6, 35.6, 35.6, 35.6))]
    def test_capped_inventory_memory_orders_and_ps_percentile(self):
        r, b = run(one(quarters=self.CAPPED))["rev"], run(one(quarters=self.CAPPED))
        self.assertEqual((r["lv"], r["reason"], r["fy"], b["px"]["v"], b["px"]["reason"]), (None, el.REV_HOLD, [256.0, "T", "CAP"], None, el.REV_HOLD))
        self.assertLessEqual(len(r["reason"]), 60)
        self.assertEqual((el._growth([2.56, 2.56]), el._growth([0.4, 0.44])[1], el._growth([-0.7, -0.7])), ((1.0, "CAPPED"), None, (-0.5, "CAPPED")))
        ann = run(one(quarters=None, annual={"end": "2026-06-30", "revenue": 3.0e9, "prior": 1.0e9}))["rev"]
        self.assertEqual((ann["lv"], ann["fy"]), (None, [200.0, "Y", "CAP"]))
        got = run(one(quarters=QS8[-4:], yoy=None, yoy_prev=None), {f"P{i}": one(symbol=f"P{i}", yoy=2.0, yoy_prev=2.0) for i in range(3)})["rev"]
        self.assertEqual((got["lv"], got["reason"]), (None, "NO_COHORT"))
        self.assertEqual(run(one())["rev"]["lv"], 3); self.assertNotIn("fy", run(one())["rev"]); self.assertEqual(run(one(inv_yoy=0.2))["rev"]["lv"], 3)
        self.assertEqual((run(one(inv_yoy=0.6))["rev"]["lv"], run(one(inv_yoy=0.6))["rev"]["fy"], run(one(inv_yoy=0.6, quarters=self.CAPPED))["rev"]["fy"][2]), (None, [40.8, "T", "INV"], "CAP"))
        rm = run(one(layer="memory", quarters=QS8[-6:]))["rev"]
        self.assertEqual((rm["lv"], rm["fy"][1:]), (None, ["Q", "MEM"])); self.assertAlmostEqual(rm["fy"][0], (140 / 100 - 1) * 100, delta=0.05)
        rs = run(one(layer="memory", quarters=QS8[-4:]))["rev"]; self.assertEqual(rs["tried"][0][:3], "L1:"); self.assertNotIn("fy", rs)
        self.assertEqual((run(one(layer="memory", orders={"kind": "RPO", "scope_kind": "COMPANY", "amount": 5e9, "as_of": "2026-09-30", "share12": 0.4}))["ord"]["lv"], run(one(layer="memory", orders={"kind": "RPO", "scope_kind": "COMPANY", "amount": 5e9, "as_of": "2026-09-30", "share12": 0.4}))["ord"]["m12"]), (1, 2e9))
        held = run(one(layer="memory"))["ord"]; self.assertEqual((held["lv"], held["cap"], held["hd"]), (5, True, "MEM"))
        with mock.patch.object(el, "ps_relative", return_value=[0.5, 0.8, 1.0, 1.2]): self.assertEqual(el.ps_percentile({}, 1.0), [75, 4])
        with mock.patch.object(el, "ps_relative", return_value=None): self.assertIsNone(el.ps_percentile({}, 1.0))
        pp = run(one(price={"last": 100.0, "ccy": "USD", "closes": [[(date(2026, 11, 27) - timedelta(days=7 * (103 - k))).isoformat(), 100.0 * (1 + 0.01 * k)] for k in range(104)], "shares_common": 1e9}))["pp"]
        self.assertTrue(0 <= pp[0] <= 100 and pp[1] >= el.PS_MIN_SAMPLES); self.assertNotIn("pp", run(one()))

if __name__ == "__main__": unittest.main()
