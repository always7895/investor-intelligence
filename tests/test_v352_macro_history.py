"""v3.5.2 T3 M1: the macro TOP5 remembers its last change (who entered / left, which figure moved) and seals it inside the existing macro blob."""
from __future__ import annotations
import json
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import macro_rotation_fixture as fix
import macro_top5_history as hist
import v342_sec_seal as seal


def top(*ids):
    return [{"id": i, "name": f"{i}中文 (English {i})"} for i in ids]


def row(i, ppi, rpo=None, rev=None):
    return {"industry_id": i, "price": {"yoy_pct": ppi}, "backlog": {"yoy_pct": rpo}, "revenue": {"yoy_pct": rev}}


class AdvanceTests(unittest.TestCase):
    def test_first_run_has_no_event_and_an_unchanged_top5_adds_none(self):
        s1 = hist.advance(None, top("a", "b"), [row("a", 1.0)], "2026-11-01")
        self.assertEqual((s1["since"], s1["events"]), ("2026-11-01", []))
        s2 = hist.advance(s1, top("a", "b"), [row("a", 9.0)], "2026-11-02")
        self.assertEqual((s2["since"], s2["events"]), ("2026-11-01", []))

    def test_entry_and_exit_name_the_figure_that_moved_most(self):
        s1 = hist.advance(None, top("a", "b"), [row("a", 1.0, 5.0), row("b", 4.0, 2.0), row("c", 3.0, 10.0)], "2026-11-01")
        s2 = hist.advance(s1, top("a", "c"), [row("a", 1.0, 5.0), row("b", -2.0, 2.0), row("c", 12.0, 11.0)], "2026-11-09")
        ev = s2["events"][0]
        self.assertEqual(ev["d"], "2026-11-09")
        self.assertEqual(ev["in"], [["c", "c中文", "BLS PPI 年增 +3.0%→+12.0%"]])
        self.assertEqual(ev["out"], [["b", "b中文", "BLS PPI 年增 +4.0%→-2.0%"]])
        self.assertNotIn("mv", ev)

    def test_pure_reorder_lists_the_rank_moves_and_missing_figures_are_said(self):
        s1 = hist.advance(None, top("a", "b"), [], "2026-11-01")
        s2 = hist.advance(s1, top("b", "a"), [], "2026-11-03")
        self.assertEqual(s2["events"][0]["mv"], [["b", "b中文", 2, 1], ["a", "a中文", 1, 2]])
        s3 = hist.advance(s2, top("b", "z"), [], "2026-11-04")
        self.assertEqual(s3["events"][0]["in"][0][2], "本輪無可比數據")

    def test_only_the_latest_five_events_are_kept(self):
        state = hist.advance(None, top("a"), [], "2026-11-01")
        for n in range(8):
            state = hist.advance(state, top("b" if n % 2 == 0 else "a"), [], f"2026-11-{n + 2:02d}")
        self.assertEqual(len(state["events"]), hist.KEEP)
        self.assertEqual(state["events"][0]["d"], "2026-11-09")

    def test_corrupt_state_restarts_instead_of_raising(self):
        self.assertEqual(hist.advance({"v": 9}, top("a"), [], "2026-11-01")["events"], [])


class UpdateTests(unittest.TestCase):
    def test_update_persists_and_an_empty_top5_leaves_the_state_alone(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "d/h.json"
            self.assertEqual(hist.update(path, top("a"), [], "2026-11-01"), {"v": 1, "since": "2026-11-01", "events": []})
            b = hist.update(path, top("b"), [], "2026-11-02")
            self.assertEqual(b["events"][0]["in"][0][0], "b")
            self.assertEqual(hist.update(path, [], [], "2026-11-03"), b)   # a data hole is not a rotation
            self.assertEqual(hist.update(path, top("b"), [], "2026-11-04"), b)   # idempotent: same TOP5 = same block
            self.assertNotIn("figs", b)

    def test_unreadable_target_returns_none_and_never_raises(self):
        with TemporaryDirectory() as tmp:
            blocker = Path(tmp) / "f"
            blocker.write_text("x", encoding="utf-8")
            self.assertIsNone(hist.update(blocker / "sub/h.json", top("a"), [], "2026-11-01"))


class SealTests(unittest.TestCase):
    def test_macro_body_carries_rotation_history_across_two_seals(self):
        now = datetime.now(timezone.utc).replace(microsecond=0)
        stamp, today = now.strftime("%Y-%m-%dT%H:%M:%SZ"), now.strftime("%Y-%m-%d")
        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            out = base / "data/v342-sec-core/output"
            with patch.object(seal, "SCRATCH", base), patch.object(seal, "OUT", out):
                def write(ids, ppi):
                    doc = fix.rotation(count=5, as_of=today)
                    doc["macro_candidates"] = [fix.card(n, i) for n, i in enumerate(ids)]
                    doc["deep_analyses"] = {i: fix.deep(n, i) for n, i in enumerate(ids)}
                    doc["industries"] = [row("medical_devices", ppi, 12.0, 8.0), row("data_storage", 20.0)]
                    path = seal.macro_file()
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
                ids = fix.IDS[:5]
                write(ids, 1.0)
                first = json.loads(seal.macro_body(stamp))
                self.assertEqual(first["rotation_history"], {"v": 1, "since": today, "events": []})
                write(ids[:4] + ["medical_devices"], 9.5)
                second = json.loads(seal.macro_body(stamp))
                ev = second["rotation_history"]["events"][0]
                self.assertEqual(ev["d"], today)
                self.assertEqual([e[0] for e in ev["in"]], ["medical_devices"])
                self.assertEqual([e[0] for e in ev["out"]], [ids[4]])
                self.assertIn("BLS PPI 年增", ev["in"][0][2])
                self.assertLessEqual(len(seal.macro_body(stamp).encode("utf-8")), seal.MACRO_BODY_MAX_BYTES)

    def test_builder_omits_the_key_without_history(self):
        import build_v213_macro_industry_research as mb
        self.assertNotIn("rotation_history", mb.build_macro_overview_output([], []))
        self.assertEqual(mb.build_macro_overview_output([], [], rotation_history={"v": 1})["rotation_history"], {"v": 1})


if __name__ == "__main__":
    unittest.main()
