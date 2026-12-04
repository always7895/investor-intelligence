"""v3.4.7 T11b: quarterly re-rank, hysteresis, stated move reasons, and BLS industry adjustment."""
from __future__ import annotations
import random, sys, unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import rotation_t11b as rot  # noqa: E402
NOW = datetime(2026, 11, 28, tzinfo=timezone.utc)
cands = lambda scores: [{"id": k, "label": k.upper(), "score": v, "base": v, "adj": 0.0, "layer": "memory", "y": 0.1} for k, v in scores.items()]
ranks = lambda state: {r["id"]: r["rank"] for r in state["rows"]}

class StickyRankTests(unittest.TestCase):
    def test_initial_noise_and_sustained_gap(self):
        s = rot.advance(None, cands({"a": 50, "b": 70, "c": 60}), "2026Q3", top_n=3)
        self.assertEqual([r["id"] for r in s["rows"]], ["b", "c", "a"]); self.assertTrue(all(r["reason"] == "INITIAL" and r["move"] == "NEW" and r["reason_zh"] for r in s["rows"]))
        rng, base = random.Random(7), {f"n{i:02d}": 90.0 - 2.0 * i for i in range(30)}
        s2 = rot.advance(None, cands(base), "2025Q1"); first = ranks(s2)
        for q in range(2, 10):
            s2 = rot.advance(s2, cands({k: v + rng.uniform(-1.4, 1.4) for k, v in base.items()}), f"{2025 + (q - 1) // 4}Q{(q - 1) % 4 + 1}")
            self.assertEqual(ranks(s2), first, q); self.assertTrue(all(r["move"] == "=" and r["reason"] == "HELD_WITHIN_DELTA" for r in s2["rows"]))
        s3 = rot.advance(rot.advance(None, cands({"a": 80.0, "b": 70.0, "c": 60.0}), "2026Q1", top_n=3), cands({"a": 80.0, "b": 70.0, "c": 85.0}), "2026Q2", top_n=3)
        row = {r["id"]: r for r in s3["rows"]}
        self.assertEqual(([r["id"] for r in s3["rows"]], row["c"]["move"], row["c"]["reason"], row["a"]["move"], row["a"]["reason"]), (["c", "a", "b"], "+2", "UP_LEADS_ABOVE", "-1", "DOWN_OVERTAKEN"))
        again = rot.advance(s3, cands({"a": 80.0, "b": 70.0, "c": 83.5}), "2026Q3", top_n=3); flip = rot.advance(again, cands({"a": 84.0, "b": 70.0, "c": 83.5}), "2026Q4", top_n=3)
        self.assertEqual(([r["id"] for r in again["rows"]], [r["id"] for r in flip["rows"]]), (["c", "a", "b"], ["c", "a", "b"]))

    def test_entrant_vacated_buffer_and_quarter_gating(self):
        scores = {f"x{i}": 100.0 - i for i in range(5)}; s = rot.advance(None, cands(scores), "2026Q1", top_n=5); weak = s["rows"][-1]["id"]
        self.assertNotIn("new", ranks(rot.advance(s, cands({**scores, "new": scores[weak] + 2.9}), "2026Q2", top_n=5)))
        far = rot.advance(s, cands({**scores, "new": scores[weak] + 3.0}), "2026Q2", top_n=5); entry = {r["id"]: r for r in far["rows"]}["new"]
        self.assertEqual((entry["reason"], entry["move"], entry["prev_rank"], [(e["id"], e["why"]) for e in far["exits"]]), ("ENTER_OUTSCORED", "NEW", None, [(weak, "OUTSCORED")]))
        nxt = rot.advance(rot.advance(None, cands({"a": 90.0, "b": 80.0, "c": 70.0}), "2026Q1", top_n=3), cands({"a": 90.0, "c": 70.0, "d": 40.0}), "2026Q2", top_n=3)
        by = {r["id"]: r for r in nxt["rows"]}
        self.assertEqual(([r["id"] for r in nxt["rows"]], by["c"]["reason"], by["c"]["move"], by["d"]["reason"], [(e["id"], e["why"]) for e in nxt["exits"]]), (["a", "c", "d"], "UP_SEAT_FREED", "+1", "ENTER_VACANT", [("b", "UNAVAILABLE")]))
        k = {f"k{i:02d}": 100.0 - i for i in range(40)}; knxt = rot.advance(rot.advance(None, cands(k), "2026Q1"), cands({**k, "k19": 10.0}), "2026Q2")
        self.assertNotIn("k19", ranks(knxt)); self.assertIn(("k19", "FELL_OUT_OF_BUFFER"), [(e["id"], e["why"]) for e in knxt["exits"]])
        st = rot.advance(None, cands({"a": 90.0, "b": 50.0}), "2026Q3", top_n=2); same = rot.advance(st, cands({"a": 10.0, "b": 99.0}), "2026Q3", top_n=2)
        self.assertEqual((same["reranked"], ranks(same), rot.advance(st, cands({"a": 10.0, "b": 99.0}), "2026Q4", top_n=2)["rows"][0]["id"], rot.quarter_label("2026-09-30"), rot.quarter_label("2026-10-31")), (False, ranks(st), "b", "2026Q3", "2026Q4"))

class IndustryTests(unittest.TestCase):
    MACRO = {"industries": [{"industry_id": "semis", "name_en": "Semis", "sic": ["3674"], "strength": 80}, {"industry_id": "utilities", "name_en": "Utilities", "sic": ["4911"], "strength": 20}, {"industry_id": "flat", "name_en": "Flat", "sic": ["3585"], "strength": 50}]}
    def test_bls_strength_and_from_records(self):
        for sic, m, exp in (("3674", self.MACRO, 1.8), ("4911", self.MACRO, -1.8), ("3585", self.MACRO, 0.0), ("9999", self.MACRO, None), ("3674", None, None)):
            self.assertEqual(rot.industry_adjustment(sic, m), exp)
        recs = {f"{i:010d}": {"c": i, "t": f"T{i}", "n": "N", "s": "3674" if i % 2 else "4911", "l": "memory", "st": "LAYERED", "sc": 60.0 + i, "sb": "FULL", "q": "2026-09-30", "y": 0.2, "stale": False, "b": "x", "h": 3, "u": "d"} for i in range(1, 30)}
        recs[f"{99:010d}"] = {**recs[f"{1:010d}"], "c": 99, "l": None, "sc": 99.0}
        out = rot.advance_from_records(recs, None, self.MACRO, NOW); companies = out["companies"]
        self.assertEqual((companies["quarter"], len(companies["rows"]), companies["rows"][0]["adj"], out["industries"]["rows"][0]["id"]), ("2026Q3", 20, 1.8, "semis"))
        self.assertNotIn(f"{99:010d}", ranks(companies)); self.assertEqual(rot.advance_from_records(recs, out, self.MACRO, NOW)["companies"]["reranked"], False)

if __name__ == "__main__": unittest.main()
