"""v3.4.7 T11b: quarterly re-rank, hysteresis (flip-flop), a stated reason per rank move, BLS industry adjustment."""
from __future__ import annotations

import random
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import rotation_t11b as rot  # noqa: E402

NOW = datetime(2026, 11, 28, tzinfo=timezone.utc)


def cands(scores):
    return [{"id": k, "label": k.upper(), "score": v, "base": v, "adj": 0.0, "layer": "memory", "y": 0.1} for k, v in scores.items()]


def ranks(state):
    return {row["id"]: row["rank"] for row in state["rows"]}


class StickyRankTests(unittest.TestCase):
    def test_initial_ranking_is_by_score_with_a_reason_per_row(self):
        state = rot.advance(None, cands({"a": 50, "b": 70, "c": 60}), "2026Q3", top_n=3)
        self.assertEqual([r["id"] for r in state["rows"]], ["b", "c", "a"])
        self.assertTrue(all(r["reason"] == "INITIAL" and r["move"] == "NEW" and r["reason_zh"] for r in state["rows"]))

    def test_noise_below_min_delta_never_moves_a_rank_over_eight_quarters(self):
        rng = random.Random(7)
        base = {f"n{i:02d}": 90.0 - 2.0 * i for i in range(30)}   # neighbours are 2.0 apart, below the 3.0 delta
        state = rot.advance(None, cands(base), "2025Q1")
        first = ranks(state)
        for quarter in range(2, 10):
            jitter = {k: v + rng.uniform(-1.4, 1.4) for k, v in base.items()}   # |move| < min_delta / 2 each way
            state = rot.advance(state, cands(jitter), f"{2025 + (quarter - 1) // 4}Q{(quarter - 1) % 4 + 1}")
            self.assertEqual(ranks(state), first, quarter)
            self.assertTrue(all(r["move"] == "=" and r["reason"] == "HELD_WITHIN_DELTA" for r in state["rows"]))

    def test_a_sustained_gap_moves_once_and_then_holds(self):
        scores = {"a": 80.0, "b": 70.0, "c": 60.0}
        state = rot.advance(None, cands(scores), "2026Q1", top_n=3)
        scores["c"] = 85.0                                  # c leads a by 5 >= 3 and b by 15
        state = rot.advance(state, cands(scores), "2026Q2", top_n=3)
        self.assertEqual([r["id"] for r in state["rows"]], ["c", "a", "b"])
        row = {r["id"]: r for r in state["rows"]}
        self.assertEqual((row["c"]["move"], row["c"]["reason"], row["a"]["move"], row["a"]["reason"]), ("+2", "UP_LEADS_ABOVE", "-1", "DOWN_OVERTAKEN"))
        again = rot.advance(state, cands({"a": 80.0, "b": 70.0, "c": 83.5}), "2026Q3", top_n=3)   # c's lead over a shrinks to 3.5 but never reverses
        self.assertEqual([r["id"] for r in again["rows"]], ["c", "a", "b"])
        flip = rot.advance(again, cands({"a": 84.0, "b": 70.0, "c": 83.5}), "2026Q4", top_n=3)   # a edges c by 0.5 < 3.0: no flip back
        self.assertEqual([r["id"] for r in flip["rows"]], ["c", "a", "b"])

    def test_entrant_needs_min_delta_over_the_weakest_incumbent(self):
        scores = {f"x{i}": 100.0 - i for i in range(5)}
        state = rot.advance(None, cands(scores), "2026Q1", top_n=5)
        weak = state["rows"][-1]["id"]                       # x4 at 96
        near = rot.advance(state, cands({**scores, "new": scores[weak] + 2.9}), "2026Q2", top_n=5)
        self.assertNotIn("new", ranks(near))
        far = rot.advance(state, cands({**scores, "new": scores[weak] + 3.0}), "2026Q2", top_n=5)
        self.assertIn("new", ranks(far))
        entry = {r["id"]: r for r in far["rows"]}["new"]
        self.assertEqual((entry["reason"], entry["move"], entry["prev_rank"]), ("ENTER_OUTSCORED", "NEW", None))
        self.assertEqual([(e["id"], e["why"]) for e in far["exits"]], [(weak, "OUTSCORED")])

    def test_vacated_seat_is_filled_and_unavailable_names_exit_with_a_reason(self):
        scores = {"a": 90.0, "b": 80.0, "c": 70.0}
        state = rot.advance(None, cands(scores), "2026Q1", top_n=3)
        nxt = rot.advance(state, cands({"a": 90.0, "c": 70.0, "d": 40.0}), "2026Q2", top_n=3)    # b disappeared (stale / delisted)
        self.assertEqual([r["id"] for r in nxt["rows"]], ["a", "c", "d"])
        by = {r["id"]: r for r in nxt["rows"]}
        self.assertEqual((by["c"]["reason"], by["c"]["move"], by["d"]["reason"]), ("UP_SEAT_FREED", "+1", "ENTER_VACANT"))
        self.assertEqual([(e["id"], e["why"]) for e in nxt["exits"]], [("b", "UNAVAILABLE")])

    def test_incumbent_outside_the_buffer_loses_its_seat(self):
        scores = {f"k{i:02d}": 100.0 - i for i in range(40)}
        state = rot.advance(None, cands(scores), "2026Q1")
        sinking = {**scores, "k19": 10.0}                      # last seat falls to rank 40, beyond top 20 + buffer 10
        nxt = rot.advance(state, cands(sinking), "2026Q2")
        self.assertNotIn("k19", ranks(nxt))
        self.assertIn(("k19", "FELL_OUT_OF_BUFFER"), [(e["id"], e["why"]) for e in nxt["exits"]])

    def test_the_official_list_changes_only_when_a_new_quarter_has_landed(self):
        state = rot.advance(None, cands({"a": 90.0, "b": 50.0}), "2026Q3", top_n=2)
        same = rot.advance(state, cands({"a": 10.0, "b": 99.0}), "2026Q3", top_n=2)
        self.assertEqual((same["reranked"], ranks(same)), (False, ranks(state)))
        self.assertEqual(rot.advance(state, cands({"a": 10.0, "b": 99.0}), "2026Q4", top_n=2)["rows"][0]["id"], "b")
        self.assertEqual(rot.quarter_label("2026-09-30"), "2026Q3")
        self.assertEqual(rot.quarter_label("2026-10-31"), "2026Q4")


class IndustryTests(unittest.TestCase):
    MACRO = {"industries": [{"industry_id": "semis", "name_en": "Semis", "sic": ["3674"], "strength": 80}, {"industry_id": "utilities", "name_en": "Utilities", "sic": ["4911"], "strength": 20},
                            {"industry_id": "flat", "name_en": "Flat", "sic": ["3585"], "strength": 50}]}

    def test_bls_strength_adjusts_the_score_symmetrically(self):
        self.assertEqual(rot.industry_adjustment("3674", self.MACRO), 1.8)
        self.assertEqual(rot.industry_adjustment("4911", self.MACRO), -1.8)
        self.assertEqual(rot.industry_adjustment("3585", self.MACRO), 0.0)
        self.assertIsNone(rot.industry_adjustment("9999", self.MACRO))
        self.assertIsNone(rot.industry_adjustment("3674", None))

    def test_from_records_ranks_the_layered_universe_and_the_industry_list(self):
        recs = {f"{i:010d}": {"c": i, "t": f"T{i}", "n": "N", "s": "3674" if i % 2 else "4911", "l": "memory", "st": "LAYERED", "sc": 60.0 + i, "sb": "FULL",
                              "q": "2026-09-30", "y": 0.2, "stale": False, "b": "x", "h": 3, "u": "d"} for i in range(1, 30)}
        recs[f"{99:010d}"] = {**recs[f"{1:010d}"], "c": 99, "l": None, "sc": 99.0}      # unlayered names are scored but not in the layered Top20
        out = rot.advance_from_records(recs, None, self.MACRO, NOW)
        companies = out["companies"]
        self.assertEqual((companies["quarter"], len(companies["rows"])), ("2026Q3", 20))
        self.assertNotIn(f"{99:010d}", ranks(companies))
        self.assertEqual(companies["rows"][0]["adj"], 1.8)
        self.assertEqual(out["industries"]["rows"][0]["id"], "semis")
        nxt = rot.advance_from_records(recs, out, self.MACRO, NOW)
        self.assertEqual(nxt["companies"]["reranked"], False)                            # same quarter: the stored list


if __name__ == "__main__":
    unittest.main()
