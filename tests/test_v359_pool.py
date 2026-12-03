"""v3.5.9 dynamic pool: gates, sticky entry (2 days, delta, caps), idempotent ledger, no A-B-A flip, the readers of active_pool.json, evicted rows in the company shards."""
from __future__ import annotations

import json
import random
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import active_pool as ap  # noqa: E402
import dynamic_pool as dp  # noqa: E402

CFG = dp.load_config()
SIZE = CFG["size"]["top_n"] + CFG["size"]["buffer"]
LIMITS = json.loads((ROOT / "config" / "thesis-phase-policy-v1.json").read_text(encoding="utf-8"))["thresholds"]


def cand(sym, score, **kw):
    base = {"symbol": sym, "cik": 1, "name": sym + " INC", "market": "US", "sic": "3674", "sic_group": "36", "layer": None, "industry": "電子與電機設備（SIC 3674）", "score": score,
            "basis": "PARTIAL", "eligible": True, "exit_reason": None, "flags": [], "phase": None, "yoy": 0.5, "quarter": "2026-09-30", "ready": True, "wait_reason": None, "why_zh": "x"}
    base.update(kw)
    return base


def day_map(scores, **kw):
    return {s: cand(s, v, **kw.get(s, {})) for s, v in scores.items()}


def step(prev, day, scores, recent=0, **kw):
    return dp.advance(prev, day, day_map(scores, **kw), recent, CFG)


class Gates(unittest.TestCase):
    metrics = {"stale": False, "shares_yoy": 0.01}
    liq = {"price_ok": True, "dv_ok": True}

    def gate(self, **over):
        a = {"metrics": self.metrics, "pending": False, "phase": None, "liq": self.liq, "atm_pct": None}
        a.update(over)
        return dp.gate_reason(a["metrics"], a["pending"], a["phase"], a["liq"], a["atm_pct"], LIMITS, CFG)

    def test_thresholds_are_the_serenity_policy_numbers(self):
        self.assertEqual((LIMITS["dilution_broken_pct"], LIMITS["atm_block_pct_of_market_cap"]), (20.0, 50.0))
        self.assertEqual((CFG["gates"]["min_price_usd"], CFG["gates"]["min_median_dollar_volume_usd"], CFG["gates"]["liquidity_window"]), (1.0, 5_000_000.0, 20))

    def test_each_gate(self):
        self.assertIsNone(self.gate())
        self.assertEqual(self.gate(metrics={"stale": True, "shares_yoy": 0}), "STALE_FACTS")
        self.assertEqual(self.gate(pending=True), "DEAL_PENDING_TARGET")
        self.assertEqual(self.gate(metrics={"stale": False, "shares_yoy": 0.2}), "DILUTION_BLOCK")
        self.assertIsNone(self.gate(metrics={"stale": False, "shares_yoy": 0.1999}))
        self.assertEqual(self.gate(atm_pct=50.0), "ATM_BLOCK")
        self.assertIsNone(self.gate(atm_pct=49.9))
        self.assertEqual(self.gate(phase="BROKEN"), "PHASE_BROKEN")
        self.assertIsNone(self.gate(phase="CONSENSUS"))          # CONSENSUS and RELIEVING only sort after
        self.assertEqual(self.gate(liq={"price_ok": None, "dv_ok": None}), "NO_PRICE_DATA")
        self.assertEqual(self.gate(liq={"price_ok": False, "dv_ok": True}), "PRICE_BELOW_MIN")
        self.assertEqual(self.gate(liq={"price_ok": True, "dv_ok": False}), "ILLIQUID")

    def test_liquidity_uses_adjusted_close_times_volume_and_the_last_20_bars(self):
        bars = [[20261100 + i, 10.0, 5.0, 1_000_000] for i in range(1, 31)]   # close 10, adjusted 5: the adjusted figure counts, 5M a day
        liq = dp.liquidity(bars, date(2026, 11, 30), CFG)
        self.assertEqual((liq["dv"], liq["price_ok"], liq["dv_ok"]), (5_000_000.0, True, True))
        thin = [[b[0], 10.0, 4.99, 1_000_000] for b in bars]
        self.assertFalse(dp.liquidity(thin, date(2026, 11, 30), CFG)["dv_ok"])
        self.assertIsNone(dp.liquidity(bars[:19], date(2026, 11, 30), CFG)["price_ok"])   # fewer than 20 bars is no verdict
        self.assertFalse(dp.liquidity(bars, date(2026, 12, 20), CFG)["price_ok"])        # a series that ended 20 days ago


class Rotation(unittest.TestCase):
    def seed(self):
        scores = {f"S{i:02d}": 90.0 - i for i in range(SIZE)}
        return step(None, "2026-11-20", scores), scores

    def test_initial_seed_is_the_top_thirty_with_reason_initial_and_no_change_counted(self):
        e, _ = self.seed()
        self.assertEqual(len(e["order"]), SIZE)
        self.assertEqual((e["changes"], set(e["entered"].values())), (0, {"INITIAL"}))
        self.assertEqual(e["order"][0], "S00")

    def test_a_challenger_needs_the_delta_on_two_consecutive_days(self):
        e1, scores = self.seed()
        weak = min(scores.values())
        s2 = {**scores, "NEW": weak + 3.0}
        e2 = step(e1, "2026-11-23", s2)
        self.assertEqual((e2["changes"], "NEW" in e2["order"], e2["streak"]), (0, False, {"NEW": 1}))   # first day: only counted
        e3 = step(e2, "2026-11-24", s2)
        self.assertEqual((e3["changes"], "NEW" in e3["order"], e3["entered"]), (1, True, {"NEW": "ENTER_OUTSCORED"}))
        self.assertEqual(e3["exited"], {f"S{SIZE - 1:02d}": "OUTSCORED"})
        e4 = step(e3, "2026-11-25", {**s2, "NEW": weak + 2.9})
        self.assertEqual(e4["changes"], 0)

    def test_below_the_delta_never_enters_and_a_dip_resets_the_streak(self):
        e1, scores = self.seed()
        weak = min(scores.values())
        e2 = step(e1, "2026-11-23", {**scores, "NEW": weak + 3.0})
        e3 = step(e2, "2026-11-24", {**scores, "NEW": weak + 2.99})   # misses the delta: streak back to 0
        e4 = step(e3, "2026-11-25", {**scores, "NEW": weak + 3.0})
        self.assertEqual((e3["streak"], e4["streak"], "NEW" in e4["order"]), ({}, {"NEW": 1}, False))

    def test_at_most_two_entries_a_day_and_six_in_five_days(self):
        e1, scores = self.seed()
        weak = min(scores.values())
        s2 = {**scores, **{f"N{i}": weak + 10.0 + i for i in range(5)}}
        e2 = step(e1, "2026-11-23", s2)
        e3 = step(e2, "2026-11-24", s2)
        self.assertEqual(e3["changes"], 2)                              # five challengers confirmed, two seats change
        e4 = step(e3, "2026-11-25", s2)
        self.assertEqual(e4["changes"], 2)
        self.assertEqual(step(e4, "2026-11-26", s2, recent=5)["changes"], 1)   # the week budget (6) leaves one
        self.assertEqual(step(e4, "2026-11-26", s2, recent=6)["changes"], 0)

    def test_gate_exit_is_immediate_and_the_vacancy_is_refilled_by_the_best_ready_candidate(self):
        e1, scores = self.seed()
        s2 = {**scores, "WAIT": 99.0, "BEST": 50.0}
        kw = {"S03": {"eligible": False, "exit_reason": "DILUTION_BLOCK"}, "WAIT": {"ready": False, "wait_reason": "COLD_START_NO_BARS"}}
        e2 = step(e1, "2026-11-23", s2, **kw)
        self.assertEqual(e2["exited"], {"S03": "DILUTION_BLOCK"})
        self.assertEqual(e2["entered"], {"BEST": "ENTER_VACANT"})       # the not-ready name waits, the next one enters
        self.assertIn("WAIT", e2["waiting"])
        self.assertEqual(len(e2["order"]), SIZE)

    def test_phase_tie_break_orders_consensus_after_equal_scores_and_never_adds_points(self):
        c = day_map({"A": 70.0, "B": 70.0, "C": 70.0}, B={"phase": "CONSENSUS"})
        order = sorted(c.values(), key=lambda x: dp.rank_key(x, CFG))
        self.assertEqual([x["symbol"] for x in order], ["A", "C", "B"])
        self.assertEqual(c["B"]["score"], 70.0)

    def test_noisy_scores_never_flip_a_name_in_out_in(self):
        rnd = random.Random(7)
        base = {f"S{i:02d}": 80.0 - i * 0.4 for i in range(40)}
        prev, days, members = None, [], []
        for d in range(1, 21):
            noisy = {s: v + rnd.uniform(-2.0, 2.0) for s, v in base.items()}   # noise below MIN_DELTA / 2
            prev = step(prev, f"2026-11-{d:02d}", noisy, recent=sum(x["changes"] for x in members[-4:]))
            members.append(prev)
            days.append(f"2026-11-{d:02d}")
        ledger = {"days": {e["day"]: e for e in members}}
        res = dp.analyze(ledger, days)
        self.assertEqual(res["aba_flips"], [])
        self.assertLessEqual(res["max_day"], 2)


class Ledger(unittest.TestCase):
    def run_it(self, out, days):
        scores = {f"S{i:02d}": 90.0 - i for i in range(SIZE + 3)}
        scores["NEW"] = 60.0
        fake = mock.Mock(cfg=CFG, static_layers={"OLD1": ("memory", "x"), "S00": ("memory", "x")})
        with mock.patch.object(dp, "evaluate_us", lambda inp, ids, ds: {d: day_map(scores, **{"S00": {"cik": 7}}) for d in ds}), \
                mock.patch.object(dp, "evaluate_tw", lambda inp: {}), mock.patch.object(dp, "candidate_ids", lambda inp, prev: []):
            return dp.run_days(fake, days, out)[0]

    def test_rerun_is_byte_identical_and_the_evicted_list_keeps_names_for_14_days(self):
        days = ["2026-11-20", "2026-11-23", "2026-11-24"]
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            self.run_it(Path(a), days)
            first = {n: (Path(a) / "data/cache" / n).read_bytes() for n in (dp.POOL_FILE, dp.LEDGER_FILE)}
            self.run_it(Path(a), days)                                       # same dir again: stored days are returned as stored
            self.run_it(Path(b), days)                                       # a fresh dir: recomputed
            for n, raw in first.items():
                self.assertEqual((Path(a) / "data/cache" / n).read_bytes(), raw)
                self.assertEqual((Path(b) / "data/cache" / n).read_bytes(), raw)
            doc = json.loads(first[dp.POOL_FILE])
            self.assertEqual((doc["asof"], len(doc["members"]), doc["members"][0]["rank"], doc["members"][0]["entered_on"]), ("2026-11-24", SIZE, 1, "2026-11-20"))
            self.assertEqual([(r["symbol"], r["evicted_on"], r["reason"], r["last_rank"]) for r in doc["evicted"]], [("OLD1", "2026-11-20", "POOL_CUTOVER", None)])   # the old hand-listed name outside the pool

    def test_pool_doc_lists_an_evicted_name_with_its_day_and_drops_it_after_the_keep_window(self):
        e1 = step(None, "2026-11-20", {f"S{i:02d}": 90.0 - i for i in range(SIZE)})
        e2 = step(e1, "2026-11-23", {f"S{i:02d}": 90.0 - i for i in range(SIZE)}, S05={"eligible": False, "exit_reason": "ATM_BLOCK"})
        for e, prev in ((e2, e1),):
            e["names"] = {s: s for s in list(e["order"]) + list(e["exited"])}
            e["last_scores"] = {s: prev["scores"].get(s) for s in e["exited"]}
            e["last_ranks"] = {s: prev["order"].index(s) + 1 for s in e["exited"]}
        e1["names"], e1["last_scores"], e1["last_ranks"] = {}, {}, {}
        ledger = {"days": {"2026-11-20": e1, "2026-11-23": e2}}
        c = day_map({f"S{i:02d}": 90.0 - i for i in range(SIZE + 1)})
        doc = dp.pool_doc(e2, c, ledger, CFG, "2026-11-30")
        self.assertEqual([(r["symbol"], r["evicted_on"], r["reason"], r["last_rank"]) for r in doc["evicted"]], [("S05", "2026-11-23", "ATM_BLOCK", 6)])
        self.assertEqual(dp.pool_doc(e2, c, ledger, CFG, "2026-12-08")["evicted"], [])   # 15 days later


class Readers(unittest.TestCase):
    def tree(self, with_pool):
        t = Path(tempfile.mkdtemp())
        (t / "config").mkdir()
        (t / "config/bottleneck-layers-v3.json").write_text(json.dumps({"schema_version": 1, "layers": [
            {"id": "memory", "name_zh": "記憶體", "chain": "chips_memory", "chain_rank": 4, "capturers": [{"symbol": "MU", "role": "r", "role_zh": "r", "source_url": "u", "source_date": "d"}, {"symbol": "SNDK"}]},
            {"id": "grid", "name_zh": "電網", "chain": "power", "chain_rank": 2, "capturers": [{"symbol": "GEV"}]}]}), encoding="utf-8")
        if with_pool:
            (t / "data/cache").mkdir(parents=True)
            members = [{"symbol": "MU", "rank": 2, "sic": "3674", "industry": "x"}, {"symbol": "ONTO", "rank": 1, "sic": "3829", "sic_group": "38", "industry": "儀器與量測（SIC 3829）"}]
            (t / "data/cache/active_pool.json").write_text(json.dumps({"members": members, "evicted_keep_days": 14, "evicted": [
                {"symbol": "GEV", "evicted_on": "2026-11-25", "last_rank": 28, "last_score": 63.76, "name": "GE Vernova"}, {"symbol": "OLD", "evicted_on": "2026-11-01"}]}), encoding="utf-8")
        return t

    def test_without_a_pool_the_static_layers_are_returned_unchanged(self):
        t = self.tree(False)
        self.assertEqual(ap.symbols(t), ["MU", "SNDK", "GEV"])
        self.assertEqual(ap.layers_doc(t)["layers"][0]["id"], "memory")

    def test_with_a_pool_the_members_in_rank_order_and_the_layers_are_only_labels(self):
        t = self.tree(True)
        self.assertEqual(ap.symbols(t), ["ONTO", "MU"])
        doc = ap.layers_doc(t)
        self.assertEqual([(lay["id"], [c["symbol"] for c in lay["capturers"]]) for lay in doc["layers"]], [("sic-3829", ["ONTO"]), ("memory", ["MU"])])
        self.assertEqual(doc["layers"][0]["name_zh"], "儀器與量測（SIC 3829）")   # a name without a layer shows its SIC industry
        self.assertEqual(doc["layers"][1]["name_zh"], "記憶體")                  # a name with a layer keeps the label

    def test_evicted_within_14_days_only(self):
        t = self.tree(True)
        got = ap.evicted(t, date(2026, 12, 1))
        self.assertEqual(sorted(got), ["GEV"])
        self.assertEqual(got["GEV"]["evicted_on"], "2026-11-25")
        self.assertEqual(ap.evicted(t, date(2026, 12, 10)), {})

    def test_taiwan_and_fpi_collectors_follow_the_pool_and_fall_back_to_the_static_five(self):
        import nonus_revenue_t04a as t04a
        t = self.tree(False)
        self.assertEqual(t04a.tw_issuers(t), t04a.T04A_TW_ISSUERS)
        self.assertEqual(set(t04a.fpi_issuers(t)), set(t04a.T04A_FPI_ISSUERS))
        t = self.tree(True)
        doc = json.loads((t / "data/cache/active_pool.json").read_text(encoding="utf-8"))
        doc["members"].append({"symbol": "2330.TW", "rank": 3, "sic": None, "industry": "x"})
        doc["members"].append({"symbol": "TSM", "rank": 4, "sic": None, "industry": "x"})
        doc["waiting_tw"] = ["1808.TW", "5206.TWO"]
        (t / "data/cache/active_pool.json").write_text(json.dumps(doc), encoding="utf-8")
        self.assertEqual(t04a.tw_issuers(t), ("2330.TW", "1808.TW", "5206.TWO"))     # members first, then the waiting candidates whose history must keep growing
        self.assertEqual(set(t04a.fpi_issuers(t)), {"TSM"})

    def test_corporate_actions_reads_the_pool_for_its_default_layers_only(self):
        import corporate_actions as ca
        t = self.tree(True)
        doc = json.loads((t / "data/cache/active_pool.json").read_text(encoding="utf-8"))
        doc["members"].append({"symbol": "2330.TW", "rank": 3, "sic": None, "industry": "x"})
        (t / "data/cache/active_pool.json").write_text(json.dumps(doc), encoding="utf-8")
        layers = t / "config/bottleneck-layers-v3.json"
        with mock.patch.object(ca, "DEFAULT_LAYERS", layers):
            self.assertEqual(ca._us_layer_symbols(layers), ["MU", "ONTO"])
        other = t / "x.json"
        other.write_text(layers.read_text(encoding="utf-8"), encoding="utf-8")
        self.assertEqual(ca._us_layer_symbols(other), ["GEV", "MU", "SNDK"])            # a path the caller chose is read as given

    def test_no_collector_reads_the_static_layers_file_any_more(self):
        import re
        for name in ("v345_collect.py", "ladder_inputs.py", "v349_seal_blocks.py", "build_market_quotes_options.py", "v352_news_radar.py", "build_t05_prices_fx.py",
                     "sec_core_b33.py", "v342_sec_universe.py", "public_event_research.py"):
            text = (ROOT / "scripts" / name).read_text(encoding="utf-8")
            self.assertIn("active_pool", text, name)
        self.assertIsNone(re.search(r"\b(61)\b", (ROOT / "scripts/v342_sec_universe.py").read_text(encoding="utf-8").replace("the 61-name lock is gone", "")))
        self.assertNotIn("!==61", (ROOT / "cloud/src/v213/v342-sec-growth.ts").read_text(encoding="utf-8"))
        self.assertIn("CohortLimit = 65", (ROOT / "scripts/run_v342_sec_refresh.ps1").read_text(encoding="utf-8"))

    def test_why_zh_has_no_banned_score_words(self):
        why = dp._why_zh({"revenue_yoy": 0.5, "revenue_acceleration": 0.2, "gross_margin_change": 0.03, "rpo_yoy": 0.4}, 88.5)
        self.assertNotIn("評分", why)
        self.assertNotIn("分數", why)
        self.assertIn("指標值", why)

    def test_cold_start_counts_only_bars_up_to_the_evaluation_day_and_checks_require_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            rt = Path(tmp) / "rt"
            (rt / "data/cache/sec_universe").mkdir(parents=True)
            (rt / "data/cache/universe_prices/bars").mkdir(parents=True)
            (rt / "config").mkdir(parents=True)
            (rt / "config/bottleneck-layers-v3.json").write_text(json.dumps({"layers": []}), encoding="utf-8")
            (rt / "data/cache/sec_universe/latest.json").write_text(json.dumps({"records": {
                "0000000001": {"c": 1, "t": "AAA", "n": "AAA CORP", "s": "3674"},
                "0000000002": {"c": 2, "t": "BBB", "n": "", "s": "3674"},
            }}), encoding="utf-8")
            # 25 bars up to 2026-11-30 (passes liquidity >=20, fails min_bars 60) + 40 future bars after 2026-11-30
            early = [[20261001 + i, 10.0, 10.0, 2_000_000] for i in range(25)]
            future = [[20261201 + i, 10.0, 10.0, 2_000_000] for i in range(40)]
            full = [[20260801 + i, 10.0, 10.0, 2_000_000] for i in range(60)] + [[20261101 + i, 10.0, 10.0, 2_000_000] for i in range(25)]
            (rt / "data/cache/universe_prices/bars/AAA.json").write_text(json.dumps(early + future), encoding="utf-8")
            (rt / "data/cache/universe_prices/bars/BBB.json").write_text(json.dumps(full), encoding="utf-8")
            inp = dp.Inputs(rt)
            ends = ["2024-12-31", "2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]
            vals = [100e6, 105e6, 110e6, 120e6, 140e6, 170e6, 210e6, 260e6]
            facts_doc = {"cik": 1, "facts": {"us-gaap": {"Revenues": {"units": {"USD": [
                {"start": e[:8] + "01", "end": e, "val": v, "filed": e, "form": "10-Q", "fp": "Q", "accn": f"0-0-{i:06d}"} for i, (e, v) in enumerate(zip(ends, vals))]}}}}}
            # Fix exact ~90-day starts for period_consistent
            from datetime import timedelta
            facts_doc["facts"]["us-gaap"]["Revenues"]["units"]["USD"] = [
                {"start": (date.fromisoformat(e) - timedelta(days=90)).isoformat(), "end": e, "val": v, "filed": e, "form": "10-Q", "fp": "Q", "accn": f"0-0-{i:06d}"}
                for i, (e, v) in enumerate(zip(ends, vals))]
            inp._facts = {"0000000001": facts_doc, "0000000002": {**facts_doc, "cik": 2}}
            res = dp.evaluate_us(inp, ["0000000001", "0000000002"], [date(2026, 11, 30)])[date(2026, 11, 30)]
            self.assertEqual((res["AAA"]["ready"], res["AAA"]["wait_reason"]), (False, "COLD_START_NO_BARS"))
            self.assertEqual((res["BBB"]["ready"], res["BBB"]["wait_reason"]), (False, "COLD_START_NO_NAME"))


class EvictedRowsInShards(unittest.TestCase):
    def test_rows_land_in_the_shard_of_their_symbol_and_never_as_cards(self):
        import v345_view_models as vm
        rows = {"AAOI": {"ev": "2026-11-25", "rk": 22, "v": 70.2, "n": "AAOI"}, "MU": {"ev": "2026-11-26", "rk": 3, "v": 99.0, "n": "MU"}}
        report = {"generated_at": "2026-12-01T01:00:00Z", "coverage": {"sec_annual_retrieved_at": "2026-12-01T00:00:00Z"}, "ranks": [], "universe": []}
        fake_cards = {f"T{i}": {"ticker": f"T{i}", "pad": "x" * 900} for i in range(120)}
        with mock.patch.object(vm, "_company_card_entry", lambda row, *a, **k: fake_cards[row["ticker"]]):
            report["universe"] = [{"ticker": t} for t in fake_cards]
            got = vm._company_blobs(report, report_sha256="a" * 64, option_index={}, evicted=rows)
            self.check(vm, got, rows)
            small = vm._company_blobs({**report, "universe": report["universe"][:3]}, report_sha256="a" * 64, option_index={}, evicted=rows)
            self.assertEqual(json.loads(small[vm.VM_COMPANY_KEY])["evicted"], rows)           # one key: the rows ride in it
            self.assertNotIn("evicted", json.loads(vm._company_blobs({**report, "universe": report["universe"][:3]}, report_sha256="a" * 64, option_index={})[vm.VM_COMPANY_KEY]))

    def check(self, vm, got, rows):
        self.assertEqual(len(got), vm.COMPANY_SHARDS)
        seen = {}
        for idx, body in enumerate(got.values()):
            doc = json.loads(body)
            for sym, row in doc["evicted"].items():
                self.assertEqual(vm.company_shard_of(sym, vm.COMPANY_SHARDS), idx)
                seen[sym] = row
            self.assertFalse(set(doc["evicted"]) & set(doc["cards"]))
        self.assertEqual(seen, rows)


if __name__ == "__main__":
    unittest.main()
