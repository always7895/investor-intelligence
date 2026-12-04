"""v3.4.7: 13F block rides inside existing Top20 view model."""
from __future__ import annotations
import json, sys, tempfile, unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT / "scripts")); sys.path.insert(0, str(ROOT / "tests"))
import v342_cadence as cadence, v345_view_models as vm, v347_seal_blocks as blocks  # noqa: E402

NOW = datetime(2026, 11, 28, 4, 0, tzinfo=timezone.utc)
LEOPOLD = {"refresh_status": "COMPLETE", "generated_at": "2026-11-27T10:00:00Z", "filing": {"period": "2026-09-30", "filed": "2026-11-16"},
           "filing_lag": {"days": 47, "late_days": 0}, "long_book_usd": 532680878.0, "qoq_counts": {"NEW": 1, "ADD": 1, "TRIM": 3, "EXIT": 19, "UNCHANGED": 2},
           "history": {"periods": [{}] * 8, "cusip_coverage": {"map_complete": True}}, "regime": {"review_overdue": False},
           "positions": [{"ticker": "SHAZ", "qoq": {"key": "SHAZ", "ticker": "SHAZ", "action": "ADD", "shares_change_pct": 0.4957, "value_after_usd": 440e6, "value_before_usd": 300e6}},
                         {"ticker": "IREN", "qoq": {"key": "IREN", "ticker": "IREN", "action": "TRIM", "shares_change_pct": -0.2, "value_after_usd": 80e6, "value_before_usd": 100e6}},
                         {"ticker": "BE", "qoq": {"key": "BE", "ticker": "BE", "action": "EXIT", "shares_change_pct": -1.0, "value_after_usd": 0.0, "value_before_usd": 50e6, "call_after_usd": 5e6}}],
           "exits": [{"key": "MU", "ticker": "MU", "action": "EXIT", "shares_change_pct": -1.0, "value_after_usd": 0.0, "value_before_usd": 5.57e9},
                     {"key": "BE", "ticker": "BE", "action": "EXIT", "shares_change_pct": -1.0, "value_after_usd": 0.0, "value_before_usd": 50e6, "call_after_usd": 5e6},
                     {"key": "CUSIP:1", "ticker": None, "action": "EXIT", "value_before_usd": 9e12}],
           "ownership_reconciliation": [{"status": "CONSISTENT"}, {"status": "DIVERGENT"}, {"status": "CONSISTENT"}], "panel": {"filers_ok": 7, "filers_total": 7}}

class BlockTests(unittest.TestCase):
    def test_l13f_block_and_its_gates(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "leopold.json"; path.write_text(json.dumps(LEOPOLD), encoding="utf-8"); b = blocks.l13f_block(Path(tmp), NOW, path)
            self.assertEqual((b["period"], b["lag_days"], b["periods_held"], b["recon"], [m[0] for m in b["moves"]], blocks.extras(Path(tmp), NOW)), ("2026-09-30", 47, 8, {"CONSISTENT": 2, "DIVERGENT": 1}, ["MU", "SHAZ", "BE", "IREN"], {}))
            path.write_text(json.dumps({**LEOPOLD, "refresh_status": "PARTIAL"}), encoding="utf-8")
            self.assertIsNone(blocks.l13f_block(Path(tmp), NOW, path)); self.assertIsNone(blocks.l13f_block(Path(tmp), NOW, Path(tmp) / "absent.json"))
    def test_an_unexpected_cache_is_a_named_absence_never_a_raise(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "leopold.json"; reason = lambda: blocks.l13f(Path(tmp), NOW, path); self.assertEqual(reason(), (None, "CACHE_MISSING"))
            for raw, exp in (("[]", "CACHE_INVALID:AttributeError"), ("{broken", "CACHE_INVALID:JSONDecodeError"), ('{"refresh_status": "PARTIAL"}', "CACHE_NOT_COMPLETE")):
                path.write_text(raw, encoding="utf-8"); self.assertEqual(reason(), (None, exp), raw)
            path.write_text(json.dumps({**LEOPOLD, "filing": {**LEOPOLD["filing"], "period": "2026-03-31"}}), encoding="utf-8"); self.assertEqual(reason(), (None, "STALE_QUARTER"))
            path.write_text(json.dumps(LEOPOLD), encoding="utf-8"); self.assertEqual(reason()[1], "OK")
    def test_the_block_ages_on_the_filing_period_not_on_generation(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "leopold.json"; old = {**LEOPOLD, "filing": {**LEOPOLD["filing"], "period": "2026-03-31"}}
            path.write_text(json.dumps(old), encoding="utf-8"); self.assertIsNone(blocks.l13f_block(Path(tmp), NOW, path))
            path.write_text(json.dumps({**old, "filing": {**old["filing"], "period": "2026-06-30"}}), encoding="utf-8"); self.assertIsNotNone(blocks.l13f_block(Path(tmp), NOW, path))

class ViewModelTests(unittest.TestCase):
    report = lambda self: json.loads((ROOT / "tests/golive/fixtures/kv-prior/k013.bin").read_bytes())
    def test_extras_are_additive_to_the_top20_view_model_and_add_no_blob(self):
        rep, extras = self.report(), {"l13f": {"v": 1}}; plain = vm.build_view_model_lazy(rep, report_body=json.dumps(rep), option_lazy={}); rich = vm.build_view_model_lazy(rep, report_body=json.dumps(rep), option_lazy={}, extras=extras)
        self.assertEqual(set(plain), set(rich)); self.assertLessEqual(len(plain), cadence.VIEW_MODEL_BLOBS + 4); top, base = json.loads(rich[vm.VM_TOP20_KEY]), json.loads(plain[vm.VM_TOP20_KEY])
        self.assertEqual(({k: v for k, v in top.items() if k not in extras}, top["l13f"]), (base, {"v": 1}))
    def test_oversize_extras_are_dropped_before_the_blob_breaks_the_limit(self):
        rep = self.report(); got = vm.build_view_model_lazy(rep, report_body=json.dumps(rep), option_lazy={}, extras={"l13f": {"pad": "x" * (vm.VM_BLOB_MAX_BYTES + 1)}})
        self.assertNotIn("l13f", json.loads(got[vm.VM_TOP20_KEY])); self.assertLessEqual(len(got[vm.VM_TOP20_KEY].encode()), vm.VM_BLOB_MAX_BYTES)

if __name__ == "__main__": unittest.main()
