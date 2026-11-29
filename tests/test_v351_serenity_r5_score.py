"""v3.5.1-r T2 B6: the r5 Top20 score (equal-weight KEPT hits, gates, labels, 13F tie-break, invariance) and the recall / missed-winner audits. Synthetic fixtures, no network."""
from __future__ import annotations

import json
import random
import sys
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import serenity_backtest_r5 as bt5  # noqa: E402
import serenity_rows_r5 as rows5  # noqa: E402
import serenity_score_r5 as sc5  # noqa: E402
from test_v351_serenity_r5 import weekday_bars  # noqa: E402


class ScoreTests(unittest.TestCase):
    CFG = rows5.load_config()
    RECEIPT = {"verdicts": {"R01_REV_GROWTH_20": "KEPT", "R02_REV_ACCEL_10PP": "KEPT", "R04_RPO_GROWTH_20": "KEPT", "R05_DILUTION_BELOW_5": "DROPPED", "R10_ATM_MATERIAL_DILUTION": "KEPT",
                           bt5.CAPTURE: "KEPT", bt5.H6: "KEPT"}, "risk_flags": {"R05_DILUTION_BELOW_5": "FAIL"}}

    @staticmethod
    def cand(cik, ticker, yoy=0.1, accel=0.0, rpo=None, capture=10.0, late=0, shares=0.0):
        return {"cik": cik, "ticker": ticker, "semi": False, "f": {"revenue_yoy": yoy, "revenue_acceleration": accel, "gross_margin_change": 0.0, "rpo_yoy": rpo, "shares_yoy": shares,
                                                                   "offerings_12m": 0, "late_notices_12m": late, "capture_score": capture, "rel_qqq_6m": None, "cagr_2y": None,
                                                                   "rel_soxx_6m": None, "max_drawdown_12m": None}}

    def universe(self):
        c = [self.cand(i, f"N{i:02d}", capture=float(i)) for i in range(1, 31)]            # filler: no hits, captures 1..30 (top quintile = 25..30)
        c[0] = self.cand(1, "AAA", yoy=0.5, accel=0.2, rpo=0.4, capture=29.0)               # three hits, capture top
        c[1] = self.cand(2, "bbb", yoy=0.5, accel=0.2, capture=28.0)                         # two hits
        c[2] = self.cand(3, "CCC", yoy=0.5, capture=27.0)                                    # one hit
        c[3] = self.cand(4, "DDD", yoy=0.5, capture=2.0)                                     # one hit but low capture
        c[4] = self.cand(5, "EEE", yoy=0.5, capture=26.0, late=2)                            # one hit, thesis killer
        c[5] = self.cand(6, "FFF", yoy=0.5, capture=3.0, shares=0.5)                         # one hit, low capture, dilution flag
        return c

    def score(self, cands, **kw):
        return sc5.score_universe(cands, self.RECEIPT, self.CFG, **kw)

    def test_equal_weight_hits_gates_labels_and_risk_flags(self):
        out = self.score(self.universe(), layers={1: "L2", 2: "L3", 3: "L2", 4: "L2", 5: "L2"})   # 6 (FFF) has no layer
        self.assertEqual(out["kept_rules"], ["R01_REV_GROWTH_20", "R02_REV_ACCEL_10PP", "R04_RPO_GROWTH_20"])   # R10 (expect lower) and the DROPPED R05 are never scored
        by = {r["ticker"]: r for r in out["ranked"]}
        self.assertEqual((by["AAA"]["score"], by["AAA"]["hits"]), (3, ["R01_REV_GROWTH_20", "R02_REV_ACCEL_10PP", "R04_RPO_GROWTH_20"]))
        self.assertEqual(by["AAA"]["hits_text"], "R01✓ R02✓ R04✓ 捕獲Q1")
        self.assertEqual(by["BBB"]["score"], 2)                                               # ticker case is normalised
        self.assertEqual(out["excluded"], {4: "CAPTURE_NOT_TOP_QUINTILE", 5: "H6_THESIS_KILLER"})   # DDD has a layer but low capture; EEE has a killer
        self.assertEqual((by["FFF"]["layer_label"], by["FFF"]["score"], by["FFF"]["risk_flags"]), (sc5.UNDECIDED, 1, ["R05_DILUTION_BELOW_5"]))   # no layer: fundamentals only, labelled
        self.assertEqual([r["ticker"] for r in out["top"]][:3], ["AAA", "BBB", "CCC"])
        self.assertEqual(len(out["top"]), 20)
        self.assertIn("營收年增", by["AAA"]["reason"])
        self.assertEqual(by["N10"]["reason"], "無已驗證規則命中")

    def test_r25_p3_07_a_kept_inverse_rule_is_a_shown_penalty_not_dropped(self):
        cands = [self.cand(1, "CLEAN", yoy=0.5, capture=10.0), self.cand(2, "DILUTE", yoy=0.5, capture=10.0)]
        cands[1]["f"]["offerings_12m"] = 3                                                    # R10 (KEPT, expect lower) fires
        out = self.score(cands)
        self.assertEqual(out["penalty_rules"], ["R10_ATM_MATERIAL_DILUTION"])
        by = {r["ticker"]: r for r in out["ranked"]}
        self.assertEqual((by["CLEAN"]["score"], by["DILUTE"]["score"]), (1, 0))               # 1 hit, minus the penalty
        self.assertEqual(by["DILUTE"]["penalties"], ["R10_ATM_MATERIAL_DILUTION"])
        self.assertIn("R10✗", by["DILUTE"]["hits_text"])
        self.assertIn("扣分", by["DILUTE"]["reason"])
        self.assertEqual([r["ticker"] for r in out["ranked"]], ["CLEAN", "DILUTE"])

    def test_r26_p3_b_a_name_without_a_layer_is_scored_on_the_fundamental_rules_only(self):
        receipt = {**self.RECEIPT, "verdicts": {**self.RECEIPT["verdicts"], "R06_REL_MOMENTUM_6M": "KEPT"}}
        cands = [self.cand(1, "LAYERED", yoy=0.5, capture=30.0), self.cand(2, "NOLAYER", yoy=0.5, capture=30.0)] + [self.cand(10 + i, f"F{i:02d}", capture=float(i)) for i in range(12)]   # fillers give the capture cut
        for c in cands:
            c["f"]["rel_qqq_6m"] = 0.2                                                           # R06 PASS for both
        out = sc5.score_universe(cands, receipt, self.CFG, layers={1: "L2"})
        by = {r["ticker"]: r for r in out["ranked"]}
        self.assertEqual((by["LAYERED"]["score"], by["LAYERED"]["hits"]), (2, ["R01_REV_GROWTH_20", "R06_REL_MOMENTUM_6M"]))
        self.assertEqual((by["NOLAYER"]["score"], by["NOLAYER"]["hits"], by["NOLAYER"]["layer_label"]), (1, ["R01_REV_GROWTH_20"], sc5.UNDECIDED))
        self.assertEqual((by["LAYERED"]["scored_on"], by["NOLAYER"]["scored_on"]), ("all KEPT rules", "fundamental rules only"))

    def test_invariance_of_the_input_order_and_the_ticker_case(self):
        base = self.score(self.universe(), layers={1: "L2", 3: "L2"})
        shuffled = self.universe()
        random.Random(1).shuffle(shuffled)
        for c in shuffled:
            c["ticker"] = c["ticker"].lower()
        again = self.score(shuffled, layers={3: "L2", 1: "L2"})
        self.assertEqual(json.dumps(base, sort_keys=True), json.dumps(again, sort_keys=True))
        self.assertEqual(json.dumps(base, sort_keys=True), json.dumps(self.score(self.universe(), layers={1: "L2", 3: "L2"}), sort_keys=True))   # deterministic recompute

    def test_the_13f_value_only_breaks_ties_never_changes_the_score(self):
        cands = [self.cand(i, f"T{i}", yoy=0.5, capture=30.0 - i) for i in range(1, 6)]
        plain = [r["ticker"] for r in self.score(cands)["ranked"]]
        self.assertEqual(plain, sorted(plain))                                                # all tied: ticker order
        tb = [r["ticker"] for r in self.score(cands, tiebreak={4: 9.0, 2: 5.0})["ranked"]]
        self.assertEqual(tb[:2], ["T4", "T2"])
        cands[0]["f"]["revenue_acceleration"] = 0.3                                           # one more hit beats any 13F value
        self.assertEqual(self.score(cands, tiebreak={4: 9.0})["ranked"][0]["ticker"], "T1")

    def test_gates_only_apply_when_the_receipt_kept_them(self):
        loose = {"verdicts": {**self.RECEIPT["verdicts"], bt5.CAPTURE: "UNVALIDATED", bt5.H6: "DROPPED"}, "risk_flags": {}}
        out = sc5.score_universe(self.universe(), loose, self.CFG, layers={4: "L2", 5: "L2"})
        self.assertEqual(out["excluded"], {})
        self.assertEqual(out["gates"], {"CAPTURE": False, "H6": False})

    def test_recall_audit_counts_the_current_list_inside_the_top_n(self):
        ranked = [{"rank": i + 1, "ticker": f"X{i}"} for i in range(300)]
        audit = sc5.recall_audit(["x0", "X199", "X200", "ZZZ"], ranked, top_n=200)
        self.assertEqual((audit["n_current"], audit["n_in_top"], audit["share"]), (4, 2, 0.5))
        self.assertEqual(audit["missing"], [{"ticker": "X200", "rank": 201}, {"ticker": "ZZZ", "rank": None}])
        self.assertIsNone(sc5.recall_audit([], ranked)["share"])

    def test_missed_winner_audit_reports_the_point_in_time_rank_of_the_best_performers(self):
        asof = "2024-02-01"
        rows, bars = [], {}
        for i in range(10):
            hit = i < 3                                                                        # three names pass R01 and rank first
            rows.append({"cik": 100 + i, "asof": asof, "q": "2024-03-31", "tk": f"W{i}", "elig": True, "semi": False,
                         "f": self.cand(i, "x", yoy=0.5 if hit else 0.0, capture=float(i))["f"]})
            bars[f"W{i}"] = rows5.Series(weekday_bars(date(2024, 1, 1), date(2026, 3, 1), [0.1, 0.2, 0.3, 2.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.9][i], i))
        audit = sc5.winners_audit(rows, bars.get, {"verdicts": {"R01_REV_GROWTH_20": "KEPT"}, "risk_flags": {}}, self.CFG, top_n=2, rank_n=3)
        self.assertEqual([w["ticker"] for w in audit["winners"]], ["W3", "W9"])               # best two 2-year returns
        self.assertEqual([w["in_top"] for w in audit["winners"]], [False, False])             # neither passed R01: ranked 4th or later of 10 (rank_n = 3)
        self.assertEqual(audit["n_eligible_with_return"], 10)
        self.assertEqual((audit["share_in_top"], audit["n_in_top"]), (0.0, 0))
        self.assertTrue(all(w["pit_rank"] > 3 for w in audit["winners"]))


if __name__ == "__main__":
    unittest.main()
