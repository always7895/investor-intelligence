"""v3.5.2 T3 M1: macro TOP5 remembers its last change and seals it inside the macro blob."""
from __future__ import annotations
import json, sys, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT / "scripts")); sys.path.insert(0, str(ROOT / "tests"))
import macro_rotation_fixture as fix, macro_top5_history as hist, v342_sec_seal as seal
top = lambda *ids: [{"id": i, "name": f"{i}中文 (English {i})"} for i in ids]; row = lambda i, ppi, rpo=None, rev=None, tw=None, inv=None: {"industry_id": i, "price": {"yoy_pct": ppi}, "backlog": {"yoy_pct": rpo}, "revenue": {"yoy_pct": rev}, "taiwan": {"yoy_pct": tw}, "inventory_minus_revenue_pp": inv}
class AdvanceTests(unittest.TestCase):
    event = staticmethod(lambda before, after, qualified=None: hist.advance(hist.advance(None, top("a", "b"), before, "2026-11-01"), top("a", "c"), after, "2026-11-09", qualified)["events"][0])
    def test_first_unchanged_drivers_and_reasons(self): s1 = hist.advance(None, top("a", "b"), [row("a", 1.0)], "2026-11-01"); s2 = hist.advance(s1, top("a", "b"), [row("a", 9.0)], "2026-11-02"); self.assertEqual((s1["since"], s1["events"], s2["since"], s2["events"]), ("2026-11-01", [], "2026-11-01", [])); ev = self.event([row("c", 3.0, 10.0), row("b", 4.0, 2.0)], [row("c", 12.0, 12.0), row("b", -2.0, 2.0)]); self.assertEqual((ev["d"], ev["in"], ev["out"], "mv" in ev), ("2026-11-09", [["c", "c中文", "最大變動：BLS PPI 年增 +3.0%→+12.0%"]], [["b", "b中文", "最大變動：BLS PPI 年增 +4.0%→-2.0%"]], False)); self.assertIn("BLS PPI 年增 +3.0%→+12.0%", self.event([row("c", 3.0, None, 5.0), row("b", 0.0)], [row("c", 12.0, None, 35.0), row("b", 0.0)])["in"][0][2]); self.assertEqual(self.event([row("c", 25.0, None, 10.0), row("b", 0.0)], [row("c", 40.0, None, 20.0), row("b", 0.0)])["in"][0][2], "最大變動：SEC 營收年增 +10.0%→+20.0%"); ev2 = self.event([row("c", 0.0, tw=10.0), row("b", 0.0, inv=0.0)], [row("c", 0.0, tw=30.0), row("b", 0.0, inv=15.0)]); self.assertEqual((ev2["in"][0][2], ev2["out"][0][2]), ("最大變動：臺灣同業月營收年增 +10.0%→+30.0%", "最大變動：存貨成長高於營收（百分點） +0.0pp→+15.0pp")); same = [row("c", 3.0, 10.0), row("b", 4.0, 2.0)]; ev3 = self.event(same, same, qualified={"a", "b", "c"}); self.assertEqual((ev3["in"][0][2], ev3["out"][0][2], self.event(same, same, qualified={"a", "c"})["out"][0][2], self.event([row("b", 1.0)], same)["in"][0][2]), ("本身各項數字與上次相同，名次來自其他產業的變動", "本身各項數字與上次相同，名次來自其他產業的變動", "未通過發布門檻（本輪不在合格名單）", "首次記錄，無前次數字可比"))
    def test_unreadable_config_reorder_cap_and_corrupt(self):
        same = [row("c", 3.0, 10.0), row("b", 4.0, 2.0)]
        with patch.object(hist, "CONFIG", Path("does-not-exist.json")): ev = self.event(same, same, qualified={"a", "b", "c"})
        self.assertTrue(ev["in"][0][2] == ev["out"][0][2] == "無法計算變動（設定檔不可讀）" and "名次來自其他產業" not in ev["in"][0][2])
        with TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "rotation.json"
            for body in ('{"strength_formula": {}}', '{"other": 1}'):
                cfg.write_text(body, encoding="utf-8")
                with patch.object(hist, "CONFIG", cfg): ev = self.event(same, same, qualified={"a", "b", "c"})
                self.assertEqual((ev["in"][0][2], ev["out"][0][2]), ("無法計算變動（設定檔沒有計算公式）", "無法計算變動（設定檔沒有計算公式）"), body)
            cfg.write_text("{not json", encoding="utf-8")
            with patch.object(hist, "CONFIG", cfg): self.assertEqual(self.event(same, same, qualified={"a", "b", "c"})["in"][0][2], "無法計算變動（設定檔不可讀）")
        s2 = hist.advance(hist.advance(None, top("a", "b"), [], "2026-11-01"), top("b", "a"), [], "2026-11-03"); s3 = hist.advance(s2, top("b", "z"), [], "2026-11-04"); self.assertEqual((s2["events"][0]["mv"], s3["events"][0]["in"][0][2]), ([["b", "b中文", 2, 1], ["a", "a中文", 1, 2]], "本輪無此產業資料")); st = hist.advance(None, top("a"), [], "2026-11-01")
        for n in range(8): st = hist.advance(st, top("b" if n % 2 == 0 else "a"), [], f"2026-11-{n + 2:02d}")
        self.assertEqual((len(st["events"]), st["events"][0]["d"], hist.advance({"v": 9}, top("a"), [], "2026-11-01")["events"]), (hist.KEEP, "2026-11-09", []))
class UpdateAndSealTests(unittest.TestCase):
    def test_update_persistence_and_failure(self):
        with TemporaryDirectory() as tmp: p = Path(tmp) / "d/h.json"; self.assertEqual(hist.update(p, top("a"), [], "2026-11-01"), {"v": 1, "since": "2026-11-01", "events": []}); b = hist.update(p, top("b"), [], "2026-11-02"); self.assertTrue(b["events"][0]["in"][0][0] == "b" and hist.update(p, [], [], "2026-11-03") == b and hist.update(p, top("b"), [], "2026-11-04") == b and "figs" not in b); blocker = Path(tmp) / "f"; blocker.write_text("x", encoding="utf-8"); self.assertIsNone(hist.update(blocker / "sub/h.json", top("a"), [], "2026-11-01"))
    def test_seal_history_taipei_day_and_builder(self):
        now = datetime.now(timezone.utc).replace(microsecond=0); stamp, today, taipei = now.strftime("%Y-%m-%dT%H:%M:%SZ"), now.strftime("%Y-%m-%d"), (now + timedelta(hours=8)).strftime("%Y-%m-%d")
        with TemporaryDirectory() as tmp, patch.object(seal, "SCRATCH", Path(tmp)), patch.object(seal, "OUT", Path(tmp) / "data/v342-sec-core/output"):
            def write(ids, ppi): doc = fix.rotation(count=5, as_of=today); doc["macro_candidates"] = [fix.card(n, i) for n, i in enumerate(ids)]; doc["deep_analyses"] = {i: fix.deep(n, i) for n, i in enumerate(ids)}; doc["industries"] = [row("medical_devices", ppi, 12.0, 8.0), row("data_storage", 20.0)]; mp = seal.macro_file(); mp.parent.mkdir(parents=True, exist_ok=True); mp.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
            ids = fix.IDS[:5]; write(ids, 1.0); first = json.loads(seal.macro_body(stamp)); write(ids[:4] + ["medical_devices"], 9.5); second = json.loads(seal.macro_body(stamp)); ev = second["rotation_history"]["events"][0]; self.assertEqual((first["rotation_history"], ev["d"], [e[0] for e in ev["in"]], [e[0] for e in ev["out"]], ev["in"][0][2], ev["out"][0][2]), ({"v": 1, "since": taipei, "events": []}, taipei, ["medical_devices"], [ids[4]], "最大變動：BLS PPI 年增 +1.0%→+9.5%", "未通過發布門檻（本輪不在合格名單）")); self.assertLessEqual(len(seal.macro_body(stamp).encode("utf-8")), seal.MACRO_BODY_MAX_BYTES)
        with TemporaryDirectory() as tmp2, patch.object(seal, "SCRATCH", Path(tmp2)), patch.object(seal, "OUT", Path(tmp2) / "out"): mp = seal.macro_file(); mp.parent.mkdir(parents=True); mp.write_text(json.dumps(fix.rotation(count=5, as_of=today), ensure_ascii=False), encoding="utf-8"); self.assertEqual(json.loads(seal.macro_body("2026-11-26T20:30:00Z"))["rotation_history"]["since"], "2026-11-27")
        import build_v213_macro_industry_research as mb; self.assertTrue("rotation_history" not in mb.build_macro_overview_output([], []) and mb.build_macro_overview_output([], [], rotation_history={"v": 1})["rotation_history"] == {"v": 1}); q7 = mb.evaluate_candidates([{**mb.SYNTHETIC_FIVE_QUALIFIED[0], "industry_id": f"x{i}"} for i in range(7)])[0]; o7, o5 = mb.build_macro_overview_output(q7, [], deep_analyses={"x6": {"d": 1}}), mb.build_macro_overview_output(q7[:5], []); self.assertEqual((len(o7["industries"]), [(r["rank"], r["admission_status"]) for r in o7["overflow_industries"]], o7["qualified_count"], list(o7["deep_analyses"]), "overflow_industries" in o5, list(o5) == list(mb.build_macro_overview_output(q7[:5], [], deep_analyses={"x6": {}}))), (5, [(6, "ADMITTED"), (7, "ADMITTED")], 5, ["x6"], False, True))
if __name__ == "__main__": unittest.main()
