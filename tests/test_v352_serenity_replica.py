"""v3.5.2 T7: Serenity replica. K1 labels from fixture posts (types, windows, CIK map, consistency with the pinned post_type_timeline) and K2-K6 on a synthetic world with planted
signal: PIT candidates (lookahead trap), walk-forward (label-leak trap, relabel invariance), baselines with ties, acceptance, error guard, deterministic receipt. No network, no real cache."""
from __future__ import annotations

import copy
import json
import math
import random
import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import serenity_replica as rep  # noqa: E402
import serenity_replica_labels as lab  # noqa: E402
import serenity_rows_r5 as rows5  # noqa: E402
import serenity_signals as sig  # noqa: E402
import universe_prices as up  # noqa: E402

NOW = datetime(2026, 11, 29, tzinfo=timezone.utc)
MAPPING = {"schema_version": 1, "cashtags": {"SIVE": {"symbol": "SIVE.ST", "name": "Sivers", "exchange": "Nasdaq Stockholm", "currency": "SEK"}}, "names": {}}
US = {"AAAA", "BBBB", "CCCC", "DDDD", "EEEE"}
LAYERS = {"optics": {"keywords": ["optical transceiver", "laser"]}, "memory": {"keywords": ["hbm", "dram"]}}


def post(pid, text, day, hour=12):
    return {"id": str(pid), "text": text, "createdAtISO": f"{day}T{hour:02d}:00:00Z", "isRetweet": False, "metrics": {"likes": 10}, "sourceUrl": f"https://x.com/aleabitoreddit/status/{pid}"}


def posts_fixture():
    return [post(1, "I bought $AAAA today, the laser supply is the bottleneck.", "2025-08-01"),
            post(2, "Added more $AAAA on the dip.", "2025-09-01"),
            post(3, "Told you so, $AAAA is up 40% since I bought.", "2026-02-01"),
            post(4, "I sold $AAAA, thesis done.", "2026-03-01"),
            post(5, "Supply chain map:\n$BBBB, $CCCC, $DDDD", "2025-10-01"),
            post(6, "Long $SIVE, bought more.", "2025-11-01"),
            post(7, "Just kidding, satire: I bought $EEEE", "2025-12-01"),
            post(8, "Nothing about tickers here", "2025-12-02"),
            post(9, "I bought $BBBB", "2026-11-20")]


class LabelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.events, cls.stats = lab.build_events({"posts": posts_fixture()}, MAPPING, US, NOW, {"AAAA": 111, "BBBB": 222}, LAYERS)
        cls.by = {(e["symbol"], e["post_id"]): e for e in cls.events}

    def test_types_per_post(self):
        got = {(e["symbol"], e["post_id"]): e["type"] for e in self.events}
        self.assertEqual(got[("AAAA", "1")], "NEW_THESIS")
        self.assertEqual(got[("AAAA", "2")], "REAFFIRM")
        self.assertEqual(got[("AAAA", "3")], "VICTORY_LAP")
        self.assertEqual(got[("AAAA", "4")], "REVERSAL")
        self.assertEqual({got[(k, "5")] for k in ("BBBB", "CCCC", "DDDD")}, {"WATCHLIST"})
        self.assertEqual(got[("SIVE.ST", "6")], "NEW_THESIS")
        self.assertEqual(got[("BBBB", "9")], "NEW_THESIS")
        self.assertNotIn(("EEEE", "7"), got, "satire is not an event")

    def test_cik_market_quote_and_layer(self):
        e = self.by[("AAAA", "1")]
        self.assertEqual((e["cik"], e["market"], e["date"]), (111, "US", "2025-08-01"))
        self.assertLessEqual(len(e["quote"]), lab.QUOTE_MAX)
        self.assertTrue(e["url"].endswith("/status/1"))
        self.assertEqual(e["layers"], ["optics"])
        sive = self.by[("SIVE.ST", "6")]
        self.assertIsNone(sive["cik"])
        self.assertEqual(sive["market"], "Nasdaq Stockholm")
        self.assertEqual(self.by[("AAAA", "4")]["exit_kind"], "EXIT")
        self.assertTrue(self.by[("AAAA", "4")]["after_thesis"])
        self.assertEqual(len(lab.quote_of("x " * 300 + "$AAAA", "AAAA", MAPPING, US)), lab.QUOTE_MAX)

    def test_report_counts_per_year_and_type(self):
        r = lab.report(self.events, self.stats)
        self.assertEqual(r["per_year_type"]["2025"]["NEW_THESIS"], 2)
        self.assertEqual(r["per_year_type"]["2026"]["NEW_THESIS"], 1)
        self.assertEqual((r["per_year_type"]["2025"]["WATCHLIST"], r["per_year_type"]["2026"]["VICTORY_LAP"], r["per_year_type"]["2026"]["REVERSAL"]), (3, 1, 1))
        self.assertEqual((r["new_thesis_non_us"], r["new_thesis_usable"], r["new_thesis_us_without_cik"]), (1, 2, 0))

    def test_agrees_with_the_pinned_timeline_inside_its_window(self):
        now = datetime(2025, 12, 31, tzinfo=timezone.utc)   # 120-day window: every fixture post of 2025-09 .. 2025-12
        timeline = sig.post_type_timeline({"posts": posts_fixture()}, MAPPING, US, now)
        names = {"NEW_THESIS": "NEW_THESIS", "REAFFIRMATION": "REAFFIRM", "WATCHLIST_MAP": "WATCHLIST", "VICTORY_LAP": "VICTORY_LAP"}
        pinned = {(t["symbol"], t["post_id"]): names[t["post_type"]] for t in timeline if t["post_type"] in names}
        mine, _ = lab.build_events({"posts": posts_fixture()}, MAPPING, US, now)
        got = {(e["symbol"], e["post_id"]): e["type"] for e in mine if e["date"] >= "2025-09-02" and e["type"] != "REVERSAL"}
        self.assertEqual(got, pinned)
        self.assertEqual(set(got.values()), {"WATCHLIST", "NEW_THESIS"})

    def test_future_posts_are_ignored(self):
        ev, st = lab.build_events({"posts": posts_fixture()}, MAPPING, US, datetime(2025, 8, 15, tzinfo=timezone.utc))
        self.assertEqual({e["post_id"] for e in ev}, {"1"})
        self.assertEqual(st["future_dates_skipped"], 8)


# ---------------------------------------------------------------------------------------------------------------- synthetic world
def bars(first: date, last: date, drift: float, seed: int, jump_from: date | None = None) -> list[list]:
    rng, out, d, px = random.Random(seed), [], first, 20.0
    while d <= last:
        if d.weekday() < 5:
            px *= math.exp(drift / 252 + rng.uniform(-0.01, 0.01) + (0.2 if jump_from and d == jump_from else 0.0))
            out.append([up.day_int(d), round(px, 4), round(px, 4), 1_000_000])
        d += timedelta(days=1)
    return out


class World:
    """150 companies, quarterly filing rows 2024-02 .. 2026-08. 60 of them become picks on a date after a filing; their gross margin change is high, dilution low, and their price drifts up:
    planted signal in features the r4 rule set does not read (and momentum reads only partly)."""
    N_PICK, N = 60, 150
    FIRST, LAST = date(2023, 6, 1), date(2026, 11, 27)

    def __init__(self, seed=3):
        rng = random.Random(seed)
        self.bars, self.rows, self.events = {}, [], []
        self.bars["QQQ"] = bars(self.FIRST, self.LAST, 0.1, 999)
        pick_days = sorted(date(2025, 7, 10) + timedelta(days=int(i * 480 / self.N_PICK) + rng.randint(0, 5)) for i in range(self.N_PICK))
        for k in range(self.N):
            cik, pick = 1000 + k, k < self.N_PICK
            self.bars[f"T{k}"] = bars(self.FIRST, self.LAST, 0.7 + rng.uniform(-0.3, 0.3) if pick else rng.uniform(-0.4, 0.8), k)
            for filed in [date(2024, 2, 15) + timedelta(days=91 * q) for q in range(11)]:
                f = {"revenue_yoy": rng.uniform(-0.1, 0.6), "revenue_acceleration": rng.uniform(-0.1, 0.2), "gross_margin_change": rng.gauss(0.05 if pick else 0.0, 0.02),
                     "rpo_yoy": None if rng.random() < 0.6 else rng.uniform(0, 0.5), "shares_yoy": rng.gauss(0.0 if pick else 0.06, 0.03), "offerings_12m": 0, "late_notices_12m": 0,
                     "capture_score": rng.uniform(0, 30), "rel_qqq_6m": None, "cagr_2y": None, "rel_soxx_6m": None, "max_drawdown_12m": -0.2}
                self.rows.append({"cik": cik, "asof": filed.isoformat(), "tk": f"T{k}", "elig": True, "f": f, "semi": False, "dv60": 1e6 * (1 + k % 7), "q": "x"})
            if pick:
                self.events.append({"type": "NEW_THESIS", "symbol": f"T{k}", "cik": cik, "date": pick_days[k].isoformat(), "market": "US"})
        self.events.sort(key=lambda e: (e["date"], e["cik"]))
        self.events.append({"type": "REAFFIRM", "symbol": "T0", "cik": 1000, "date": "2026-01-05", "market": "US"})

    def series_of(self):
        s = {t: rows5.Series(b) for t, b in self.bars.items()}
        return s.get

    def universe(self, rows=None, series_of=None):
        return rep.Universe(rows or self.rows, series_of or self.series_of(), {1000 + k: ("3674" if k % 3 == 0 else "1000") for k in range(self.N)}, frozenset(["3674"]))


FAST = dict(iters=60, neg_per_date=12, min_train=15)


class CandidateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.w = World()
        cls.cfg = rows5.load_config()

    def test_row_filed_on_the_day_is_not_visible_and_the_row_is_the_newest_before_it(self):
        rows = copy.deepcopy(self.w.rows)
        target = sorted((r for r in rows if r["cik"] == 1005), key=lambda r: r["asof"])[8]
        day = date.fromisoformat(target["asof"])
        target["f"]["revenue_yoy"] = 99.0
        before = {c["cik"]: c for c in self.w.universe(rows).candidates(day - timedelta(days=1))}[1005]
        on = {c["cik"]: c for c in self.w.universe(rows).candidates(day)}[1005]
        self.assertNotEqual(before["x"]["revenue_yoy"], 99.0)
        self.assertEqual(on["x"]["revenue_yoy"], 99.0)

    def test_lookahead_trap_prices_after_the_day_do_not_move_any_feature(self):
        day = date(2026, 3, 2)
        base = self.w.universe().candidates(day)
        cut = {t: [b for b in v if b[0] <= up.day_int(day)] for t, v in self.w.bars.items()}
        trunc = self.w.universe(series_of={t: rows5.Series(b) for t, b in cut.items()}.get).candidates(day)
        wild = {t: [b[:1] + [b[1] * (50 if b[0] > up.day_int(day) else 1)] * 1 + [b[2] * (50 if b[0] > up.day_int(day) else 1), b[3]] for b in v] for t, v in self.w.bars.items()}
        spiked = self.w.universe(series_of={t: rows5.Series(b) for t, b in wild.items()}.get).candidates(day)
        self.assertEqual([c["x"] for c in base], [c["x"] for c in trunc])
        self.assertEqual([c["x"] for c in base], [c["x"] for c in spiked])
        self.assertEqual([c["rf"] for c in base], [c["rf"] for c in spiked])

    def test_stale_rows_and_ineligible_names_are_not_candidates(self):
        rows = copy.deepcopy(self.w.rows)
        for r in rows:
            if r["cik"] == 1001:
                r["elig"] = False
        cands = self.w.universe(rows).candidates(date(2026, 3, 2))
        self.assertNotIn(1001, {c["cik"] for c in cands})
        self.assertEqual(self.w.universe().candidates(date(2027, 6, 1)), [])   # every row is older than MAX_ROW_AGE
        self.assertEqual(self.w.universe().candidates(date(2024, 1, 1)), [])

    def test_features_are_the_declared_ones_and_carry_no_identity(self):
        c = self.w.universe().candidates(date(2026, 3, 2))[0]
        self.assertEqual(tuple(c["x"]), rep.FEATURES)
        self.assertFalse({"cik", "tk", "ticker", "symbol", "name"} & set(rep.FEATURES))
        self.assertEqual(c["x"]["ai_layer_sic"] in (0.0, 1.0), True)


class ModelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.w = World()
        cls.cfg = rows5.load_config()
        cls.uni = cls.w.universe()
        cls.r4c = staticmethod(rep.r4_counter())
        cls.wf = rep.walk_forward(cls.uni, cls.w.events, cls.r4c, None, cls.cfg, **FAST)

    def test_fit_is_sparse_deterministic_and_finds_the_planted_features(self):
        s, _ = rep.samples_from(self.uni, [e for e in self.w.events if e["type"] == "NEW_THESIS"], neg_per_date=20)
        a, b = rep.fit(s, iters=120), rep.fit(s, iters=120)
        self.assertEqual(a, b)
        coef = dict(zip(rep.FEATURES, a["coef"]))
        self.assertGreater(coef["gross_margin_change"], 0)
        self.assertLess(coef["shares_yoy"], 0)
        self.assertTrue(any(v == 0.0 for v in a["coef"]), "L1 zeroes irrelevant features")
        self.assertGreater(max(abs(coef["gross_margin_change"]), abs(coef["shares_yoy"])), abs(coef["late_notices_12m"]))
        self.assertEqual(a["n_pos"] + a["n_neg"], len(s))
        with self.assertRaises(ValueError):
            rep.fit([(s[0][0], 1)])

    def test_walk_forward_folds_train_only_before_they_start_and_skip_thin_ones(self):
        self.assertTrue(self.wf["folds"] and self.wf["skipped"])   # the first quarters have too few theses
        for f in self.wf["folds"]:
            self.assertGreaterEqual(f["model"]["n_pos"], FAST["min_train"])
        starts = [f["fold"] for f in self.wf["folds"]]
        self.assertEqual(starts, sorted(starts))
        for p in self.wf["picks"]:
            self.assertGreaterEqual(p["date"], p["fold"])

    def test_label_leak_trap_test_period_events_never_change_a_fold_model(self):
        first_fold = self.wf["folds"][0]
        start = first_fold["fold"]
        mutated = copy.deepcopy(self.w.events)
        for e in mutated:
            if e["date"] >= start:   # test period and later: swap the names, move the dates, drop some
                e["cik"] = 1000 + (e["cik"] + 7) % 150
        mutated = [e for i, e in enumerate(mutated) if e["date"] < start or i % 3]
        again = rep.walk_forward(self.uni, mutated, self.r4c, None, self.cfg, **FAST)
        self.assertEqual(again["folds"][0]["model"], first_fold["model"])

    def test_negatives_skip_training_picks_but_not_future_picks(self):
        train = [e for e in self.w.events if e["type"] == "NEW_THESIS" and e["date"] < "2026-01-01"]
        picked = {e["cik"] for e in train}
        days = {date.fromisoformat(e["date"]) for e in train}
        pools = [[c["cik"] for c in self.uni.candidates(d - timedelta(days=1)) if c["cik"] not in picked] for d in sorted(days)]
        samples, missing = rep.samples_from(self.uni, train, neg_per_date=10**6)
        self.assertEqual(sum(y == 0 for _, y in samples), sum(map(len, pools)))
        self.assertEqual(sum(y for _, y in samples) + missing, len(train))
        future = {e["cik"] for e in self.w.events if e["type"] == "NEW_THESIS" and e["date"] >= "2026-01-01"}
        self.assertTrue(future & {c for pool in pools for c in pool}, "a later pick stays in the negative pool of earlier days")

    def test_relabelling_every_cik_and_ticker_changes_nothing(self):
        perm = {1000 + k: 5000 + (k * 37) % 150 for k in range(150)}
        tk = {f"T{k}": f"Z{(k * 37) % 150}" for k in range(150)}
        rows = [dict(r, cik=perm[r["cik"]], tk=tk[r["tk"]]) for r in self.w.rows]
        events = [dict(e, cik=perm[e["cik"]], symbol=tk[e["symbol"]]) for e in self.w.events]
        series = {tk.get(t, t): rows5.Series(b) for t, b in self.w.bars.items()}
        uni = rep.Universe(rows, series.get, {perm[1000 + k]: ("3674" if k % 3 == 0 else "1000") for k in range(150)}, frozenset(["3674"]))
        again = rep.walk_forward(uni, events, self.r4c, None, self.cfg, **FAST)
        self.assertEqual(rep.metrics(again["picks"], ["replica", "random", "momentum", "r4"]), rep.metrics(self.wf["picks"], ["replica", "random", "momentum", "r4"]))

    def test_metrics_beat_the_baselines_on_planted_signal_and_ties_are_fair(self):
        met = rep.metrics(self.wf["picks"], ["replica", "random", "momentum", "r4"])
        m = met["methods"]
        self.assertGreater(met["covered"], 30)
        self.assertGreater(m["replica"]["recall@50"], m["momentum"]["recall@50"])
        self.assertGreater(m["replica"]["recall@50"], m["r4"]["recall@50"])
        self.assertLess(m["replica"]["median_rank"], m["random"]["median_rank"])
        self.assertAlmostEqual(m["random"]["recall@50"], 50 / met["mean_candidates"], delta=0.03)   # all tied: K / N, not an order artefact
        self.assertIn("se", m["r4"]["replica_minus_recall@50"])
        self.assertTrue(rep.acceptance(met)["accepted"], rep.acceptance(met))

    def test_acceptance_refuses_when_a_baseline_wins_or_the_sample_is_thin(self):
        base = {"covered": 40, "methods": {"replica": {"recall@50": 0.3, "median_rank": 40.0}, "r4": {"recall@50": 0.4, "median_rank": 30.0}, "momentum": {"recall@50": 0.1, "median_rank": 80.0}}}
        a = rep.acceptance(base)
        self.assertFalse(a["accepted"])
        self.assertEqual(a["reasons"], ["recall@50 not above r4", "median rank not below r4"])
        base["covered"] = 10
        self.assertIn("covered picks 10 < 30", rep.acceptance(base)["reasons"])

    def test_exp_hit_spreads_ties(self):
        self.assertEqual(rep.exp_hit(0, 1, 20), 1.0)
        self.assertEqual(rep.exp_hit(100, 1, 20), 0.0)
        self.assertEqual(rep.exp_hit(0, 200, 50), 0.25)
        self.assertEqual(rep.rank_info({1: 2.0, 2: 1.0, 3: 1.0}, 2), (1, 2, 3))

    def test_drivers_in_words_and_score_output_is_advisory_with_a_flag(self):
        model = self.wf["folds"][-1]["model"]
        cands = self.uni.candidates(date(2026, 3, 2))
        out = rep.score_candidates(model, cands)
        self.assertEqual(len(out), len(cands))
        self.assertEqual({o["r5_flag"] for o in out}, {"UNKNOWN"})
        self.assertTrue(all(o["label"] == rep.LABEL and "never the sole ranking" in o["use"] for o in out))
        self.assertTrue(out[0]["drivers"] and "（" in out[0]["drivers"][0])
        self.assertEqual([o["replica_score"] for o in out], sorted((o["replica_score"] for o in out), reverse=True))

    def test_r5_validity_flag_agree_and_disagree(self):
        receipt = {"verdicts": {"R01_REV_GROWTH_20": "KEPT", "R02_REV_ACCEL_10PP": "KEPT", "H6_NO_THESIS_KILLER": "KEPT"}}
        r5s = rep.r5_scorer(receipt, self.cfg)
        strong = {"rf": {"revenue_yoy": 0.5, "revenue_acceleration": 0.2, "late_notices_12m": 0}, "semi": False}
        weak = {"rf": {"revenue_yoy": 0.5, "revenue_acceleration": 0.0, "late_notices_12m": 0}, "semi": False}
        killer = {"rf": {"revenue_yoy": 0.5, "revenue_acceleration": 0.2, "late_notices_12m": 2}, "semi": False}
        self.assertEqual(r5s(strong, None), (2, "AGREE"))
        self.assertEqual(r5s(weak, None), (1, "AGREE"))     # one of two KEPT rules: half is enough
        self.assertEqual(r5s({"rf": {"revenue_yoy": 0.0, "revenue_acceleration": 0.0, "late_notices_12m": 0}, "semi": False}, None)[1], "DISAGREE")
        self.assertEqual(r5s(killer, None)[1], "DISAGREE")
        self.assertIsNone(rep.r5_scorer(None, self.cfg))

    def test_error_guard_forward_excess_flags_and_loser_patterns(self):
        w = World()
        # the first 30 picks lose after the post (price falls hard) and carry higher dilution than the winners
        series = dict(w.bars)
        events = [e for e in w.events if e["type"] == "NEW_THESIS"]
        for i, e in enumerate(events[:30]):
            d = date.fromisoformat(e["date"])
            series[e["symbol"]] = [b[:1] + [b[1] * (0.4 if b[0] > up.day_int(d) else 1.0), b[2] * (0.4 if b[0] > up.day_int(d) else 1.0), b[3]] for b in series[e["symbol"]]]
        s = {t: rows5.Series(b) for t, b in series.items()}
        uni = w.universe(series_of=s.get)
        r5s = rep.r5_scorer({"verdicts": {"R01_REV_GROWTH_20": "KEPT"}}, self.cfg)
        out = rep.error_guard(uni, w.events, s.get, r5s, self.cfg)
        self.assertEqual(out["theses"], 60)
        self.assertLess(out["ex12"]["mean"] if out["ex12"]["n"] else out["ex6"]["mean"], 0.2)
        self.assertGreaterEqual(out["losers"], 20)
        self.assertEqual(set(out["by_r5_flag"]), {"AGREE", "DISAGREE", "UNKNOWN", "NO_ROW"})
        self.assertGreater(out["by_r5_flag"]["AGREE"]["theses"] + out["by_r5_flag"]["DISAGREE"]["theses"], 40)
        self.assertTrue(all(0.3 <= abs(p["loser_minus_winner_std"]) for p in out["loser_patterns"]))

    def test_receipt_with_an_r5_receipt_adds_the_r5_baseline_and_the_validity_flags(self):
        r5 = {"verdicts": {"R01_REV_GROWTH_20": "KEPT", "R02_REV_ACCEL_10PP": "KEPT", "R04_RPO_GROWTH_20": "KEPT", "CAPTURE_SCORE_TOP_QUINTILE": "KEPT", "H6_NO_THESIS_KILLER": "KEPT"}}
        out = rep.build_receipt(self.uni, self.w.events, self.w.series_of(), self.cfg, "2026-11-29", {}, r5_receipt=r5, **FAST)
        self.assertIn("r5", out["metrics"]["methods"])
        self.assertTrue(out["inputs"]["r5_receipt"] and out["inputs"]["r5_receipt_sha256"])
        flags = out["error_guard"]["by_r5_flag"]
        self.assertEqual(flags["AGREE"]["theses"] + flags["DISAGREE"]["theses"] + flags["NO_ROW"]["theses"], 60)
        self.assertEqual(flags["UNKNOWN"]["theses"], 0)

    def test_receipt_is_deterministic_labelled_and_states_what_it_omits(self):
        kw = dict(FAST)
        a = rep.build_receipt(self.uni, self.w.events, self.w.series_of(), self.cfg, "2026-11-29", {"x": 1}, **kw)
        b = rep.build_receipt(self.w.universe(), self.w.events, self.w.series_of(), self.cfg, "2026-11-29", {"x": 1}, **kw)
        ja, jb = (json.dumps(r, sort_keys=True, ensure_ascii=False) for r in (a, b))
        self.assertEqual(ja, jb)
        self.assertEqual((a["schema"], a["label"]), ("serenity-replica-v1", "Serenity 邏輯重建（公開資料）"))
        self.assertIn("not a Serenity score or formula", a["non_claims"])
        self.assertEqual(set(a["features"]["omitted"]), {"capex_expansion_xbrl", "supply_wording_counts", "13f_changes", "news_heat"})
        self.assertIsNotNone(a["model"])
        self.assertEqual(a["model"]["features"], list(rep.FEATURES))
        self.assertIsNotNone(a["cut_points"])
        self.assertLess(a["cut_points"]["score_p80"], a["cut_points"]["score_p95"])
        self.assertEqual(a["training_window"]["last_thesis"], max(e["date"] for e in self.w.events if e["type"] == "NEW_THESIS"))
        self.assertNotIn("quote", ja)   # the config carries counts and metrics, never post text
        self.assertTrue(a["acceptance"]["accepted"])
        self.assertNotIn("replica_score", ja)


class CliTests(unittest.TestCase):
    def test_both_entry_points_run_offline_on_files_and_write_deterministic_output(self):
        import contextlib
        import gzip
        import io
        import tempfile
        w = World()
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "bars").mkdir()
            for t, b in w.bars.items():
                (tmp / "bars" / f"{t}.json").write_text(json.dumps(b), encoding="utf-8")
            (tmp / "archive.json").write_text(json.dumps({"sha256": "0" * 64, "posts": posts_fixture()}), encoding="utf-8")
            (tmp / "ident.json").write_text(json.dumps({"symbol_shards": {"0": {"rows": [[s, "NYSE", "US"] for s in sorted(US)]}}}), encoding="utf-8")
            (tmp / "tkcik.json").write_text(json.dumps({"AAAA": 111}), encoding="utf-8")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(lab.main(["--archive", str(tmp / "archive.json"), "--identity", str(tmp / "ident.json"), "--ticker-cik", str(tmp / "tkcik.json"), "--run-on", "2026-11-29",
                                           "--out", str(tmp / "events.json"), "--report", str(tmp / "rep.json")]), 0)
            self.assertEqual(json.loads((tmp / "rep.json").read_text(encoding="utf-8"))["totals"]["NEW_THESIS"], 3)
            (tmp / "events2.json").write_text(json.dumps(w.events), encoding="utf-8")
            with gzip.open(tmp / "rows.json.gz", "wb") as fh:
                fh.write(json.dumps(w.rows).encode("utf-8"))
            outs = []
            for n in ("a", "b"):
                with contextlib.redirect_stdout(buf):
                    self.assertEqual(rep.main(["--events", str(tmp / "events2.json"), "--rows", str(tmp / "rows.json.gz"), "--bars-dir", str(tmp / "bars"), "--run-on", "2026-11-29", "--out", str(tmp / f"{n}.json")]), 0)
                outs.append((tmp / f"{n}.json").read_bytes())
            self.assertEqual(outs[0], outs[1])
            doc = json.loads(outs[0].decode("utf-8"))
            self.assertEqual(doc["label"], rep.LABEL)
            self.assertEqual(doc["inputs"]["rows"], len(w.rows))
            self.assertFalse(doc["inputs"]["r5_receipt"])


if __name__ == "__main__":
    unittest.main()
