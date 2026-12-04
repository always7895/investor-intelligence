"""v3.5.7 no-blank fields (S24): N1-N8, nonsec series/ROIC/basis, company blob budget, scorecard parity."""
from __future__ import annotations
import json, os, sys, unittest
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT / "scripts", ROOT / "tests"): sys.path.insert(0, str(p))
import estimate_ladders as el, estimate_scorecard as sc, ladder_inputs as li, nonsec_fundamentals as nsf, v345_view_models as vm, v351_metrics as m  # noqa: E402
from test_v346_estimate_ladders import AS_OF, BASE, ENDS, FIXTURE, guide, one, run  # noqa: E402
from test_v351_metrics import STOCKS, TODAY, facts, flows  # noqa: E402

LAST = date(2026, 11, 27)
def weekly(n: int, start: float = 100.0, step: float = 0.5) -> list[list]:
    return [[(LAST - timedelta(days=7 * (n - 1 - k))).isoformat(), start + step * k] for k in range(n)]
def price_row(n: int, **kw):
    return {"price_state": "QUOTED", "asof": LAST.isoformat(), "cagr_2y": None, "ret_2y": None, "closes_w": weekly(n), **kw}

class N1ToN8Tests(unittest.TestCase):
    def test_n1_since_first_close_and_prepayments_n5(self):
        long_ = m.compute(None, price_row(90), TODAY); want = round(((144.5 / 100.0) ** (365.25 / (89 * 7)) - 1) * 100, 1)
        self.assertEqual((long_["r2"], long_["r2s"], m.compute(None, price_row(30), TODAY)["r2s"][0]), ("PRICE_HISTORY_UNDER_2Y", [want, LAST.isoformat(), weekly(90)[0][0]], round((114.5 / 100.0 - 1) * 100, 1)))
        self.assertNotIn("r2s", m.compute(None, price_row(120, cagr_2y=0.3), TODAY)); self.assertNotIn("r2s", m.compute(None, {"price_state": "NO_QUOTE"}, TODAY))
        self.assertIsNone(m.since_first_close({"closes_w": [[LAST.isoformat(), 1.0]]}))
        out = vm.row_mx({"r2s": [341.0, "2026-11-27", "2025-02-07"], "r2": "PRICE_HISTORY_UNDER_2Y"})
        self.assertEqual((out["r2s"], out["r2"]), ([341.0, 658], "PRICE_HISTORY_UNDER_2Y"))
        f = {"facts": {"us-gaap": {"DeferredRevenueCurrent": {"units": {"USD": [{"end": "2026-05-31", "val": 40.0, "filed": "2026-07-01"}]}}, "DeferredRevenueNoncurrent": {"units": {"USD": [{"end": "2026-05-31", "val": 10.0, "filed": "2026-07-01"}]}}}}}
        self.assertEqual(li.prepayments(f, "USD"), {"amount": 50.0, "as_of": "2026-05-31", "deposits": 0})
        f["facts"]["us-gaap"]["DeferredRevenue"] = {"units": {"USD": [{"end": "2026-05-31", "val": 70.0, "filed": "2026-07-01"}]}}; self.assertEqual(li.prepayments(f, "USD")["amount"], 70.0)
        f["facts"]["us-gaap"]["ContractWithCustomerLiability"] = {"units": {"USD": [{"end": "2026-05-31", "val": 90.0, "filed": "2026-07-01"}]}}; self.assertEqual(li.prepayments(f, "USD")["amount"], 90.0)
        self.assertEqual(m.compute(facts(flows(), STOCKS), None, TODAY, {"amount": 154.0, "as_of": "2025-12-31", "deposits": 0})["pc"][:2], [10.7, "2025-12-31"])
    def test_n2_pool_potentials(self):
        pool = {f"P{i}": one(symbol=f"P{i}", quarters=[{"end": e, "revenue": 100.0} for e in ENDS[:8]] + [{"end": e, "revenue": 100.0 * (1 + 0.1 * (i + 1))} for e in ENDS[8:]]) for i in range(6)}
        pot = el.potentials(pool); self.assertEqual((pot["P5"][0], pot["P0"][0]), ("高", "低")); self.assertIn(pot["P3"][0], ("中", "高"))
        self.assertTrue({v[1] for v in pot.values()} <= {"加速", "持平", "減速", "單期"})
        base = {**pool, "P5": {**pool["P5"], "yoy": 0.9, "yoy_prev": 0.88}, "P4": {**pool["P4"], "yoy": 0.9, "yoy_prev": 0.8 - 0.06}, "P3": {**pool["P3"], "yoy": 0.5, "yoy_prev": 0.9}, "P2": {**pool["P2"], "quarters": None, "annual": {"end": "2026-09-30", "revenue": 200.0, "prior": 100.0}}}
        pot2, blocks = el.potentials(base), el.build_all(pool, AS_OF)["blocks"]
        self.assertEqual((pot2["P5"][1], pot2["P4"][1], pot2["P3"][1], pot2["P2"][1], el.potentials({"A": base["P0"]}), blocks["P5"]["pot"][0], vm.compact_estimate(blocks["P5"])["pt"]),
                         ("持平", "加速", "減速", "單期", {}, "高", blocks["P5"]["pot"]))
    def test_n3_n4_n6_n7_n8_price_orders_ps_names_stale(self):
        b = run(one()); ratio, e = b["rev"]["m12"] / sum(BASE), b["rev"]["band"]["pct"] / 100
        self.assertEqual(b["pg"][0], "B"); self.assertAlmostEqual(b["pg"][1], (ratio - 1) * 100, delta=0.2)
        self.assertAlmostEqual(b["pg"][2], (ratio * (1 - e) - 1) * 100, delta=0.2); self.assertAlmostEqual(b["pg"][3], (ratio * (1 + e) - 1) * 100, delta=0.2)
        c104 = [[(LAST - timedelta(days=7 * (103 - k))).isoformat(), 100 * (1 + 0.004 * k) * (1.1 if k % 4 == 0 else 0.95)] for k in range(104)]
        ba = run(one(price={"last": 100.0, "ccy": "USD", "closes": c104, "shares_common": 1e9})); lo, mid, hi = ba["px"]["h12"]
        self.assertEqual((ba["px"]["v"], ba["pg"][0]), ("QUOTED", "A" if hi - lo < abs(mid) else "B"))
        if ba["pg"][0] == "A": self.assertEqual(ba["pg"][1:], [mid, lo, hi])
        self.assertEqual(el.price_estimate(one(), {"_f": [1.0] * 4, "_base": [1.0] * 4, "band": {"pct": None}}, {"v": "QUOTED", "h12": [-50, 10, 200]}), ["B", 0.0, None, None])
        qs_cap = [{"end": e2, "revenue": 50.0} for e2 in ENDS[:8]] + [{"end": e2, "revenue": 125.0} for e2 in ENDS[8:]]
        bc = run(one(quarters=qs_cap)); self.assertEqual((bc["rev"]["lv"], bc["rev"]["fy"][2], bc["pg"][0], bc["ord"]["lv"], bc["ord"]["cap"], vm.compact_estimate(bc)["oc"]), (None, "CAP", "B", 5, True, 1))
        self.assertAlmostEqual(bc["pg"][1], 100.0, delta=1.0); self.assertAlmostEqual(bc["ord"]["m12"], 2 * sum(125.0 for _ in range(4)), delta=sum(125.0 for _ in range(4)) * 0.01 + 1)
        self.assertFalse([k for part in ("rev", "ord", "px") for k in bc[part] if k.startswith("_")]); self.assertNotIn("cap", run(one())["ord"])
        om = run(one(layer="memory"))["ord"]; self.assertEqual((om["lv"], om["cap"], om["hd"], vm.compact_estimate(run(one(layer="memory")))["oc"]), (5, True, "MEM", 3))
        c60 = [[(LAST - timedelta(days=7 * (59 - k))).isoformat(), 100 * (1.03 if k % 2 else 0.97)] for k in range(60)]
        pg60 = run(one(price={"last": 100.0, "ccy": "USD", "closes": c60, "shares_common": 1e9}))["pg"]
        if pg60[0] == "B": self.assertTrue(len(pg60) == 4 or pg60[4] == "V")
        self.assertAlmostEqual(el._vol_1y(one(price={"closes": c60})), 100 * 0.0606 * 52 ** 0.5, delta=12)
        rv = el.price_estimate(one(price={"last": 100.0, "ccy": "USD", "closes": c60}), {"_f": [1.2] * 4, "_base": [1.0] * 4, "band": {"pct": None}}, {"v": None})
        self.assertEqual((rv[0], rv[4]), ("B", "V")); self.assertAlmostEqual(rv[3] - rv[1], rv[1] - rv[2], delta=0.2); self.assertGreater(rv[2], -100)
        self.assertEqual(el.price_estimate(one(), {"_f": [1.2] * 4, "_base": [1.0] * 4, "band": {"pct": None}}, {"v": None})[2:], [None, None])
        self.assertNotIn("pg", run({"symbol": "T1", "layer": "L", "rev_ccy": "USD", "why_no_data": "NO_PERIODIC_REVENUE_SOURCE"}))
        ok = {"rev": {"lv": None, "reason": "x"}, "ord": {"lv": None, "reason": "x"}, "px": {"v": None, "reason": "y"}}
        self.assertEqual((vm.compact_estimate({**ok, "pg": ["B", 5.0, -10.0, 20.0, "V"]})["pg"], vm.compact_estimate({**ok, "pg": ["B", 12.0, 3.0, 20.0]})["pg"]), (["B", 5.0, -10.0, 20.0, "V"], ["B", 12.0, 3.0, 20.0]))
        for bad in (["B", 5.0, -10.0, 20.0, "X"], ["C", 1, 0, 2], ["B", 1, 5, 2], ["B", 1, None, 2], ["A", float("nan"), None, None], ["B", 1, 0]): self.assertNotIn("pg", vm.compact_estimate({**ok, "pg": bad}))
        inp40 = one(price={"last": 139.0, "ccy": "USD", "closes": [[(LAST - timedelta(days=7 * (39 - k))).isoformat(), 100 + k] for k in range(40)], "shares_common": 1e9})
        pp40 = el.ps_percentile(inp40, sum(BASE))
        self.assertIsNone(el.ps_relative(inp40, sum(BASE))); self.assertIsNotNone(pp40); self.assertEqual((pp40[1], vm.compact_estimate({**ok, "pp": pp40})["pw"]), (40, 40))
        self.assertNotIn("pw", vm.compact_estimate({**ok, "pp": [50, 104]}))
        import build_zh_names as zh
        ident = {"symbol_shards": {"1": {"rows": [["FN", "NYSE", "US", "United States", "Fabrinet", None], ["MU", "NASDAQ", "US", "United States", "Micron Technology", None], ["SIVE", "NASDAQ STOCKHOLM", "SWEDEN", "Sweden", "Sivers Semiconductors", None]]}}}
        gotn = vm.english_name_fallback({"MU": ["美光", "x"]}, ["MU", "FN", "SIVE.ST", "ZZZZ"], ident, zh.listing_key)
        self.assertEqual((gotn["MU"], gotn["FN"], gotn["SIVE.ST"], vm.english_name_fallback({}, ["FN"], None, zh.listing_key)), (["美光", "x"], ["Fabrinet", "EN"], ["Sivers Semiconductors", "EN"], {})); self.assertNotIn("ZZZZ", gotn)
        lk = {"v": 1, "rows": [{"s": "ENR.DE", "n": "Siemens Energy AG"}, {"s": "XFAB.PA", "n": None}, {"s": "OTHER.DE", "n": "Not In Universe"}]}
        gotn2 = vm.english_name_fallback({}, ["ENR.DE", "XFAB.PA", "SIVE.ST"], ident, zh.listing_key, lk)
        self.assertEqual((gotn2["ENR.DE"], gotn2["SIVE.ST"][0]), (["Siemens Energy AG", "EN"], "Sivers Semiconductors")); self.assertNotIn("XFAB.PA", gotn2); self.assertNotIn("OTHER.DE", gotn2)
        bs = run(one(quarters=[{"end": e2, "revenue": r} for e2, r in zip(ENDS[:8], (60.0, 64.0, 68.0, 75.0, 80.0, 85.0, 90.0, 100.0))]))
        self.assertEqual((bs["rev"]["lv"], bs["rev"]["fy"][2], vm.compact_estimate(bs)["fy"][2]), (None, "STALE", "STALE"))

class NonSecAnnualRound3BudgetTests(unittest.TestCase):
    REPORT = json.loads((ROOT / "tests/golive/fixtures/kv-prior/k013.bin").read_bytes())
    CAP = 60_000
    def test_nonsec_series_annual_basis_and_roic(self):
        series = json.loads((ROOT / "tests/fixtures/nonsec-fundamentals-sample.json").read_text(encoding="utf-8"))["symbols"]["SIVE.ST"]
        got = nsf.metrics(series, date(2026, 11, 30))
        self.assertEqual((got["yoy"][:2], got["gm"][0], got["nim"][0], got["nde"][0], got["roic"], got["fcf"], got["pc"], nsf.metrics(None, date(2026, 11, 30))["gm"]),
                         ([50.0, "2026-09-30"], round(204 / 510 * 100, 1), round(11 / 510 * 100, 1), 1.0, "YAHOO_NO_ITEM", "YAHOO_NO_ITEM", "NON_SEC", "NONSEC_CACHE_MISSING"))
        out = m.build(["SIVE.ST"], {}, None, TODAY, fund={"SIVE.ST": series})["SIVE.ST"]
        self.assertEqual(((out["xs"][4], out["xs"][5]), out["roic"], m.build(["SIVE.ST"], {}, None, TODAY)["SIVE.ST"]["roic"]), ((round(204 / 510 * 100, 1), 50.0), "NO_FACTS_FILE", "NO_FACTS_FILE")); self.assertNotIn("xgm", out)
        qs = nsf.quarters(series); b = run(one(quarters=qs, rev_ccy="SEK"))
        self.assertEqual((len(qs), nsf.currency(series)), (5, "SEK")); self.assertIn(b["rev"]["lv"], (3, None)); self.assertIn("pg", b)
        ser = lambda **kw: {k: [{"asOfDate": d, "currencyCode": "EUR", "reportedValue": {"raw": v}} for d, v in rows] for k, rows in kw.items()}
        ga = nsf.metrics(ser(annualTotalRevenue=[("2025-03-31", 200.0), ("2026-03-31", 150.0)], annualNetIncome=[("2026-03-31", 15.0)], annualGrossProfit=[("2026-03-31", 60.0)]), date(2026, 12, 1))
        self.assertEqual((ga["yoy"][0], ga["yb"][:2], ga["tb"][:2], ga["nim"][0], ga["gm"][0], nsf.annual(ser(annualTotalRevenue=[("2025-03-31", 200.0), ("2026-03-31", 150.0)]))),
                         (-25.0, [1, "2026-03-31"], [1, "2026-03-31"], 10.0, 40.0, {"end": "2026-03-31", "revenue": 150.0, "prior": 200.0}))
        q = [("2025-12-31", 10.0), ("2026-03-31", 11.0), ("2026-06-30", 12.0), ("2026-09-30", 13.0)]
        g4 = nsf.metrics(ser(quarterlyTotalRevenue=q, quarterlyNetIncome=q, annualTotalRevenue=[("2025-12-31", 40.0)]), date(2026, 12, 1))
        self.assertEqual((g4["yoy"], g4["nim"][0]), ("YAHOO_ONE_YEAR_ONLY", 100.0)); self.assertNotIn("tb", g4)
        qg = [("2025-06-30", 10.0), ("2025-12-31", 11.0), ("2026-03-31", 12.0), ("2026-06-30", 13.0)]
        self.assertEqual(nsf.metrics(ser(quarterlyTotalRevenue=qg, quarterlyNetIncome=qg, annualTotalRevenue=[("2025-12-31", 40.0)], annualNetIncome=[("2025-12-31", 4.0)]), date(2026, 12, 1))["tb"][:2], [1, "2025-12-31"])
        qd = ["2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]
        r3 = nsf.metrics(ser(quarterlyTotalRevenue=list(zip(qd, [100.0] * 4)), quarterlyOperatingIncome=list(zip(qd, [25.0] * 4)), quarterlyTotalDebt=[("2026-09-30", 100.0)], quarterlyCashAndCashEquivalents=[("2026-09-30", 50.0)], quarterlyStockholdersEquity=[("2026-09-30", 400.0)], annualTotalDebt=[("2025-12-31", 10.0)], annualCashAndCashEquivalents=[("2025-12-31", 10.0)], annualStockholdersEquity=[("2025-12-31", 90.0)]), date(2026, 12, 1))
        self.assertEqual(r3["roic"][0], round(100 * 0.79 / 450 * 100, 1))
        qs_h = [{"end": e2, "revenue": 50.0} for e2 in ENDS[:8]] + [{"end": e2, "revenue": 125.0} for e2 in ENDS[8:]]
        bh = run(one(quarters=qs_h)); sh = run(one(qs=None, quarters=qs_h, shares={"basic_now": 90.0, "diluted_latest": 100.0}))
        self.assertEqual((bh["ph"][0], bh["ph"][1], sh["ph"][1], vm.compact_estimate(bh)["ph"]), ("CAP", bh["pg"][1], sh["pg"][1], bh["ph"]))
        self.assertAlmostEqual(bh["ph"][1], 100.0, delta=0.5); self.assertLess(sh["pg"][1], bh["pg"][1]); self.assertNotIn("ph", run(one()))
    def test_company_blob_budget_and_scorecard_parity(self):
        blocks, tickers = el.build_all(FIXTURE, AS_OF)["blocks"], [str(r["ticker"]).upper() for r in self.REPORT["universe"]]
        block = {**blocks["MU"], "pg": ["B", 49.2, 20.7, 77.7], "ph": ["MEM", 49.2], "pot": ["中", "單期"], "pp": [57, 90]}
        sec = {k: [12.3, "2026-09-03", "2026-10-09"] for k in ("roic", "roe", "dr", "nde", "fcf", "fm", "rc", "r2", "pc", "gm")}
        nonsec = {**{k: "NO_FACTS_FILE" for k in sec}, "xs": [55.0, 0.15, 122290728000000.0, 45.4, 81.6, 23.0, 8.6], "yb": [1, "2026-03-31", "2026-03-31"], "tb": [1, "2026-03-31", "2026-03-31"]}
        rich = vm.build_company_view_models(self.REPORT, report_sha256="a" * 64, option_index={}, ladders={t: block for t in tickers}, metrics={t: dict(nonsec if i % 3 == 2 else sec) for i, t in enumerate(tickers)})
        cards = {t: c for body in rich.values() for t, c in json.loads(body)["cards"].items()}
        self.assertEqual(sorted(cards), sorted(tickers)); self.assertLessEqual(len(rich), vm.COMPANY_SHARDS_MAX)
        self.assertTrue(all("estimate_ladders" in c and "mx" in c for c in cards.values())); self.assertTrue(all(len(b.encode()) <= self.CAP for b in rich.values()))
        for kw in ({}, {"guidance": guide()}):
            blk = run(one(**kw)); sealed = vm.card_block(blk); raw_rows = sc.rows_from_block("T1", blk, "r1")
            self.assertTrue(raw_rows); self.assertEqual(sc.rows_from_block("T1", sealed, "r1"), raw_rows)
            blobs = vm.build_company_view_models(self.REPORT, report_sha256="a" * 64, option_index={}, ladders={t: blk for t in tickers})
            self.assertEqual(sc.rows_from_block("T1", json.loads(blobs[vm.VM_COMPANY_KEY])["cards"][tickers[0]]["estimate_ladders"], "r1"), raw_rows)
        self.assertIn("an", vm.card_block(run(one()))["rev"])
    def test_the_replica_company_view_model_is_within_the_budget(self):
        path = os.environ.get("V357_REPLICA_VM")
        if not path: self.skipTest("V357_REPLICA_VM = the replica v213_vm_company_v1.json (live seal plus the v3.5.7 figures)")
        raw = Path(path).read_bytes(); cards = json.loads(raw)["cards"]
        self.assertEqual(len(cards), 61); self.assertTrue(all("estimate_ladders" in c for c in cards.values())); self.assertLessEqual(len(raw), self.CAP)

if __name__ == "__main__": unittest.main()
