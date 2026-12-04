"""v3.5.9 dynamic pool: gates, sticky entry, idempotent ledger, active_pool readers, evicted shard rows."""
from __future__ import annotations
import json, random, re, sys, tempfile, unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import active_pool as ap, dynamic_pool as dp  # noqa: E402

CFG = dp.load_config(); SIZE = CFG["size"]["top_n"] + CFG["size"]["buffer"]
LIMITS = json.loads((ROOT / "config/thesis-phase-policy-v1.json").read_text(encoding="utf-8"))["thresholds"]
def cand(sym, score, **kw):
    return {"symbol": sym, "cik": 1, "name": sym + " INC", "market": "US", "sic": "3674", "sic_group": "36", "layer": None, "industry": "電子與電機設備（SIC 3674）", "score": score, "basis": "PARTIAL", "eligible": True, "exit_reason": None, "flags": [], "phase": None, "yoy": 0.5, "quarter": "2026-09-30", "ready": True, "wait_reason": None, "why_zh": "x", **kw}
def day_map(scores, **kw): return {s: cand(s, v, **kw.get(s, {})) for s, v in scores.items()}
def step(prev, day, scores, recent=0, **kw): return dp.advance(prev, day, day_map(scores, **kw), recent, CFG)

class Gates(unittest.TestCase):
    def test_gates_thresholds_and_liquidity(self):
        m, liq = {"stale": False, "shares_yoy": 0.01}, {"price_ok": True, "dv_ok": True}
        g = lambda **over: dp.gate_reason(over.get("metrics", m), over.get("pending", False), over.get("phase"), over.get("liq", liq), over.get("atm_pct"), LIMITS, CFG)
        self.assertEqual((LIMITS["dilution_broken_pct"], LIMITS["atm_block_pct_of_market_cap"], CFG["gates"]["min_price_usd"], CFG["gates"]["min_median_dollar_volume_usd"], CFG["gates"]["liquidity_window"]), (20.0, 50.0, 1.0, 5_000_000.0, 20))
        for kw, exp in (({}, None), ({"metrics": {"stale": True, "shares_yoy": 0}}, "STALE_FACTS"), ({"pending": True}, "DEAL_PENDING_TARGET"),
                        ({"metrics": {"stale": False, "shares_yoy": 0.2}}, "DILUTION_BLOCK"), ({"metrics": {"stale": False, "shares_yoy": 0.1999}}, None),
                        ({"atm_pct": 50.0}, "ATM_BLOCK"), ({"atm_pct": 49.9}, None), ({"phase": "BROKEN"}, "PHASE_BROKEN"), ({"phase": "CONSENSUS"}, None),
                        ({"liq": {"price_ok": None, "dv_ok": None}}, "NO_PRICE_DATA"), ({"liq": {"price_ok": False, "dv_ok": True}}, "PRICE_BELOW_MIN"), ({"liq": {"price_ok": True, "dv_ok": False}}, "ILLIQUID")):
            self.assertEqual(g(**kw), exp)
        bars = [[20261100 + i, 10.0, 5.0, 1_000_000] for i in range(1, 31)]
        l1 = dp.liquidity(bars, date(2026, 11, 30), CFG)
        self.assertEqual((l1["dv"], l1["price_ok"], l1["dv_ok"]), (5_000_000.0, True, True))
        self.assertFalse(dp.liquidity([[b[0], 10.0, 4.99, 1_000_000] for b in bars], date(2026, 11, 30), CFG)["dv_ok"])
        self.assertIsNone(dp.liquidity(bars[:19], date(2026, 11, 30), CFG)["price_ok"])
        self.assertFalse(dp.liquidity(bars, date(2026, 12, 20), CFG)["price_ok"])

class Rotation(unittest.TestCase):
    def seed(self): scores = {f"S{i:02d}": 90.0 - i for i in range(SIZE)}; return step(None, "2026-11-20", scores), scores
    def test_rotation_confirm_caps_exits_tiebreak_and_no_flip(self):
        e1, scores = self.seed(); weak = min(scores.values())
        self.assertEqual((len(e1["order"]), e1["changes"], set(e1["entered"].values()), e1["order"][0]), (SIZE, 0, {"INITIAL"}, "S00"))
        s2 = {**scores, "NEW": weak + 3.0}; e2 = step(e1, "2026-11-23", s2); e3 = step(e2, "2026-11-24", s2); e4 = step(e3, "2026-11-25", {**s2, "NEW": weak + 2.9})
        self.assertEqual(((e2["changes"], "NEW" in e2["order"], e2["streak"]), (e3["changes"], "NEW" in e3["order"], e3["entered"], e3["exited"], e4["changes"])),
                         ((0, False, {"NEW": 1}), (1, True, {"NEW": "ENTER_OUTSCORED"}, {f"S{SIZE - 1:02d}": "OUTSCORED"}, 0)))
        ed1 = step(e1, "2026-11-23", s2); ed2 = step(ed1, "2026-11-24", {**scores, "NEW": weak + 2.99}); ed3 = step(ed2, "2026-11-25", s2)
        self.assertEqual((ed2["streak"], ed3["streak"], "NEW" in ed3["order"]), ({}, {"NEW": 1}, False))
        sc = {**scores, **{f"N{i}": weak + 10.0 + i for i in range(5)}}; c2 = step(e1, "2026-11-23", sc); c3 = step(c2, "2026-11-24", sc); c4 = step(c3, "2026-11-25", sc)
        self.assertEqual((c3["changes"], c4["changes"], step(c4, "2026-11-26", sc, recent=5)["changes"], step(c4, "2026-11-26", sc, recent=6)["changes"]), (2, 2, 1, 0))
        ev = step(e1, "2026-11-23", {**scores, "WAIT": 99.0, "BEST": 50.0}, S03={"eligible": False, "exit_reason": "DILUTION_BLOCK"}, WAIT={"ready": False, "wait_reason": "COLD_START_NO_BARS"})
        self.assertEqual((ev["exited"], ev["entered"], len(ev["order"])), ({"S03": "DILUTION_BLOCK"}, {"BEST": "ENTER_VACANT"}, SIZE)); self.assertIn("WAIT", ev["waiting"])
        cm = day_map({"A": 70.0, "B": 70.0, "C": 70.0}, B={"phase": "CONSENSUS"})
        self.assertEqual(([x["symbol"] for x in sorted(cm.values(), key=lambda x: dp.rank_key(x, CFG))], cm["B"]["score"]), (["A", "C", "B"], 70.0))
        rnd, base, prev, days, members = random.Random(7), {f"S{i:02d}": 80.0 - i * 0.4 for i in range(40)}, None, [], []
        for d in range(1, 21):
            prev = step(prev, f"2026-11-{d:02d}", {s: v + rnd.uniform(-2.0, 2.0) for s, v in base.items()}, recent=sum(x["changes"] for x in members[-4:]))
            members.append(prev); days.append(f"2026-11-{d:02d}")
        res = dp.analyze({"days": {e["day"]: e for e in members}}, days); self.assertEqual(res["aba_flips"], []); self.assertLessEqual(res["max_day"], 2)

class LedgerAndReadersTests(unittest.TestCase):
    def run_it(self, out, days):
        scores = {**{f"S{i:02d}": 90.0 - i for i in range(SIZE + 3)}, "NEW": 60.0}
        fake = mock.Mock(cfg=CFG, static_layers={"OLD1": ("memory", "x"), "S00": ("memory", "x")})
        with mock.patch.object(dp, "evaluate_us", lambda inp, ids, ds: {d: day_map(scores, S00={"cik": 7}) for d in ds}), mock.patch.object(dp, "evaluate_tw", lambda inp: {}), mock.patch.object(dp, "candidate_ids", lambda inp, prev: []):
            return dp.run_days(fake, days, out)[0]
    def tree(self, with_pool):
        t = Path(tempfile.mkdtemp()); (t / "config").mkdir()
        (t / "config/bottleneck-layers-v3.json").write_text(json.dumps({"schema_version": 1, "layers": [{"id": "memory", "name_zh": "記憶體", "chain": "chips_memory", "chain_rank": 4, "capturers": [{"symbol": "MU", "role": "r", "role_zh": "r", "source_url": "u", "source_date": "d"}, {"symbol": "SNDK"}]}, {"id": "grid", "name_zh": "電網", "chain": "power", "chain_rank": 2, "capturers": [{"symbol": "GEV"}]}]}), encoding="utf-8")
        if with_pool:
            (t / "data/cache").mkdir(parents=True)
            (t / "data/cache/active_pool.json").write_text(json.dumps({"members": [{"symbol": "MU", "rank": 2, "sic": "3674", "industry": "x"}, {"symbol": "ONTO", "rank": 1, "sic": "3829", "sic_group": "38", "industry": "儀器與量測（SIC 3829）"}], "evicted_keep_days": 14, "evicted": [{"symbol": "GEV", "evicted_on": "2026-11-25", "last_rank": 28, "last_score": 63.76, "name": "GE Vernova"}, {"symbol": "OLD", "evicted_on": "2026-11-01"}]}), encoding="utf-8")
        return t
    def test_ledger_idempotent_eviction_and_keep_window(self):
        days = ["2026-11-20", "2026-11-23", "2026-11-24"]
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            self.run_it(Path(a), days); first = {n: (Path(a) / "data/cache" / n).read_bytes() for n in (dp.POOL_FILE, dp.LEDGER_FILE)}
            self.run_it(Path(a), days); self.run_it(Path(b), days)
            for n, raw in first.items(): self.assertEqual((Path(a) / "data/cache" / n).read_bytes(), raw); self.assertEqual((Path(b) / "data/cache" / n).read_bytes(), raw)
            doc = json.loads(first[dp.POOL_FILE])
            self.assertEqual(((doc["asof"], len(doc["members"]), doc["members"][0]["rank"], doc["members"][0]["entered_on"]), [(r["symbol"], r["evicted_on"], r["reason"], r["last_rank"]) for r in doc["evicted"]]),
                             (("2026-11-24", SIZE, 1, "2026-11-20"), [("OLD1", "2026-11-20", "POOL_CUTOVER", None)]))
        e1 = step(None, "2026-11-20", {f"S{i:02d}": 90.0 - i for i in range(SIZE)})
        e2 = step(e1, "2026-11-23", {f"S{i:02d}": 90.0 - i for i in range(SIZE)}, S05={"eligible": False, "exit_reason": "ATM_BLOCK"})
        e2.update(names={s: s for s in [*e2["order"], *e2["exited"]]}, last_scores={s: e1["scores"].get(s) for s in e2["exited"]}, last_ranks={s: e1["order"].index(s) + 1 for s in e2["exited"]})
        e1.update(names={}, last_scores={}, last_ranks={}); c = day_map({f"S{i:02d}": 90.0 - i for i in range(SIZE + 1)})
        self.assertEqual(([(r["symbol"], r["evicted_on"], r["reason"], r["last_rank"]) for r in dp.pool_doc(e2, c, {"days": {"2026-11-20": e1, "2026-11-23": e2}}, CFG, "2026-11-30")["evicted"]],
                          dp.pool_doc(e2, c, {"days": {"2026-11-20": e1, "2026-11-23": e2}}, CFG, "2026-12-08")["evicted"]), ([("S05", "2026-11-23", "ATM_BLOCK", 6)], []))
    def test_readers_evicted_ca_t04a_cold_start_and_shards(self):
        import corporate_actions as ca, nonus_revenue_t04a as t04a, v345_view_models as vm
        t0, t1 = self.tree(False), self.tree(True)
        self.assertEqual((ap.symbols(t0), ap.layers_doc(t0)["layers"][0]["id"], t04a.tw_issuers(t0), set(t04a.fpi_issuers(t0))), (["MU", "SNDK", "GEV"], "memory", t04a.T04A_TW_ISSUERS, set(t04a.T04A_FPI_ISSUERS)))
        doc = ap.layers_doc(t1); ev = ap.evicted(t1, date(2026, 12, 1))
        self.assertEqual((ap.symbols(t1), [(l["id"], [c["symbol"] for c in l["capturers"]]) for l in doc["layers"]], doc["layers"][0]["name_zh"], doc["layers"][1]["name_zh"], sorted(ev), ev["GEV"]["evicted_on"], ap.evicted(t1, date(2026, 12, 10))),
                         (["ONTO", "MU"], [("sic-3829", ["ONTO"]), ("memory", ["MU"])], "儀器與量測（SIC 3829）", "記憶體", ["GEV"], "2026-11-25", {}))
        p = json.loads((t1 / "data/cache/active_pool.json").read_text(encoding="utf-8"))
        p["members"] += [{"symbol": "2330.TW", "rank": 3, "sic": None, "industry": "x"}, {"symbol": "TSM", "rank": 4, "sic": None, "industry": "x"}]; p["waiting_tw"] = ["1808.TW", "5206.TWO"]
        (t1 / "data/cache/active_pool.json").write_text(json.dumps(p), encoding="utf-8")
        self.assertEqual((t04a.tw_issuers(t1), set(t04a.fpi_issuers(t1))), (("2330.TW", "1808.TW", "5206.TWO"), {"TSM"}))
        t2 = self.tree(True); p2 = json.loads((t2 / "data/cache/active_pool.json").read_text(encoding="utf-8"))
        p2["members"].append({"symbol": "2330.TW", "rank": 3, "sic": None, "industry": "x"})
        (t2 / "data/cache/active_pool.json").write_text(json.dumps(p2), encoding="utf-8")
        layers = t2 / "config/bottleneck-layers-v3.json"; other = t2 / "x.json"; other.write_text(layers.read_text(encoding="utf-8"), encoding="utf-8")
        with mock.patch.object(ca, "DEFAULT_LAYERS", layers): self.assertEqual(ca._us_layer_symbols(layers), ["MU", "ONTO"])
        self.assertEqual(ca._us_layer_symbols(other), ["GEV", "MU", "SNDK"])
        for name in ("v345_collect.py", "ladder_inputs.py", "v349_seal_blocks.py", "build_market_quotes_options.py", "v352_news_radar.py", "build_t05_prices_fx.py", "sec_core_b33.py", "v342_sec_universe.py", "public_event_research.py"):
            self.assertIn("active_pool", (ROOT / "scripts" / name).read_text(encoding="utf-8"), name)
        self.assertIsNone(re.search(r"\b(61)\b", (ROOT / "scripts/v342_sec_universe.py").read_text(encoding="utf-8").replace("the 61-name lock is gone", "")))
        self.assertNotIn("!==61", (ROOT / "cloud/src/v213/v342-sec-growth.ts").read_text(encoding="utf-8")); self.assertIn("CohortLimit = 65", (ROOT / "scripts/run_v342_sec_refresh.ps1").read_text(encoding="utf-8"))
        why = dp._why_zh({"revenue_yoy": 0.5, "revenue_acceleration": 0.2, "gross_margin_change": 0.03, "rpo_yoy": 0.4}, 88.5)
        self.assertNotIn("評分", why); self.assertNotIn("分數", why); self.assertIn("指標值", why)
        with tempfile.TemporaryDirectory() as tmp:
            rt = Path(tmp) / "rt"
            for d in ("data/cache/sec_universe", "data/cache/universe_prices/bars", "config"): (rt / d).mkdir(parents=True)
            (rt / "config/bottleneck-layers-v3.json").write_text('{"layers":[]}', encoding="utf-8")
            (rt / "data/cache/sec_universe/latest.json").write_text(json.dumps({"records": {"0000000001": {"c": 1, "t": "AAA", "n": "AAA CORP", "s": "3674"}, "0000000002": {"c": 2, "t": "BBB", "n": "", "s": "3674"}}}), encoding="utf-8")
            (rt / "data/cache/universe_prices/bars/AAA.json").write_text(json.dumps([[20261001 + i, 10.0, 10.0, 2_000_000] for i in range(25)] + [[20261201 + i, 10.0, 10.0, 2_000_000] for i in range(40)]), encoding="utf-8")
            (rt / "data/cache/universe_prices/bars/BBB.json").write_text(json.dumps([[20260801 + i, 10.0, 10.0, 2_000_000] for i in range(60)] + [[20261101 + i, 10.0, 10.0, 2_000_000] for i in range(25)]), encoding="utf-8")
            inp = dp.Inputs(rt); ends = ["2024-12-31", "2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]
            fdoc = {"cik": 1, "facts": {"us-gaap": {"Revenues": {"units": {"USD": [{"start": (date.fromisoformat(e) - timedelta(days=90)).isoformat(), "end": e, "val": v, "filed": e, "form": "10-Q", "fp": "Q", "accn": f"0-0-{i:06d}"} for i, (e, v) in enumerate(zip(ends, [100e6, 105e6, 110e6, 120e6, 140e6, 170e6, 210e6, 260e6]))]}}}}}
            inp._facts = {"0000000001": fdoc, "0000000002": {**fdoc, "cik": 2}}
            res = dp.evaluate_us(inp, ["0000000001", "0000000002"], [date(2026, 11, 30)])[date(2026, 11, 30)]
            self.assertEqual(((res["AAA"]["ready"], res["AAA"]["wait_reason"]), (res["BBB"]["ready"], res["BBB"]["wait_reason"])), ((False, "COLD_START_NO_BARS"), (False, "COLD_START_NO_NAME")))
        rows = {"AAOI": {"ev": "2026-11-25", "rk": 22, "v": 70.2, "n": "AAOI"}, "MU": {"ev": "2026-11-26", "rk": 3, "v": 99.0, "n": "MU"}}
        report = {"generated_at": "2026-12-01T01:00:00Z", "coverage": {"sec_annual_retrieved_at": "2026-12-01T00:00:00Z"}, "ranks": [], "universe": [{"ticker": f"T{i}"} for i in range(120)]}
        with mock.patch.object(vm, "_company_card_entry", lambda row, *a, **k: {"ticker": row["ticker"], "pad": "x" * 900}):
            got = vm._company_blobs(report, report_sha256="a" * 64, option_index={}, evicted=rows)
            self.assertEqual(len(got), vm.COMPANY_SHARDS); seen = {}
            for idx, body in enumerate(got.values()):
                d = json.loads(body); self.assertFalse(set(d["evicted"]) & set(d["cards"]))
                for sym, row in d["evicted"].items(): self.assertEqual(vm.company_shard_of(sym, vm.COMPANY_SHARDS), idx); seen[sym] = row
            self.assertEqual((seen, json.loads(vm._company_blobs({**report, "universe": report["universe"][:3]}, report_sha256="a" * 64, option_index={}, evicted=rows)[vm.VM_COMPANY_KEY])["evicted"]), (rows, rows))
            self.assertNotIn("evicted", json.loads(vm._company_blobs({**report, "universe": report["universe"][:3]}, report_sha256="a" * 64, option_index={})[vm.VM_COMPANY_KEY]))

if __name__ == "__main__": unittest.main()
