"""v3.4.8 (5b): the T11b rotation block of the seal (inside the Top20 view model, no new blob): last complete re-rank, proxy label from the stored anchor audit,
named reasons when it is absent, and dropped before the row estimates when the blob is full. Synthetic cache, no network."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import rotation_t11b as t11b  # noqa: E402
import v345_view_models as vm  # noqa: E402
import v347_seal_blocks as blocks  # noqa: E402

NOW = datetime(2026, 11, 28, 14, 0, tzinfo=timezone.utc)
REPORT = json.loads((ROOT / "tests/golive/fixtures/kv-prior/k013.bin").read_bytes())


def state():
    first = t11b.advance(None, [{"id": f"{i:010d}", "label": f"T{i}", "score": 90.0 - i, "layer": "x", "y": 1.0} for i in range(25)], "2026Q3")
    second = t11b.advance(first, [{"id": f"{i:010d}", "label": f"T{i}", "score": 90.0 - i + (6 if i == 22 else 0), "layer": "x", "y": 1.0} for i in range(25)], "2026Q4")
    inds = t11b.advance(None, [{"id": "alpha", "label": "Synthetic alpha", "score": 80.0}, {"id": "beta", "label": "Synthetic beta", "score": 60.0}], "2026Q3", top_n=10)
    return {"companies": second, "industries": inds}


class RotationBlock(unittest.TestCase):
    def write(self, root: Path, payload: dict, age=timedelta(hours=2)) -> Path:
        path = root / "data/cache/sec_universe/latest.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"collected_at": (NOW - age).strftime("%Y-%m-%dT%H:%M:%SZ"), "payload": payload}), encoding="utf-8")
        return path

    def test_block_has_the_twenty_companies_the_industries_and_the_label_of_a_failed_audit(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.write(Path(tmp), {"rotation": state(), "receipt": {"anchor_audit": {"anchors": 40, "same_layer": 12, "same_layer_pct": 30.0}}})
            block, reason = blocks.rotation(Path(tmp), NOW)
        self.assertEqual(reason, "OK")
        self.assertEqual((block["v"], block["q"], block["label"]), (1, "2026Q4", "SEC 分數代理，未經人工層級驗證"))
        self.assertEqual(len(block["co"]), 20)
        moved = [row for row in block["co"] if row[2] != "="]
        self.assertTrue(moved and all(row[3] for row in block["co"]))       # a reason on every row
        self.assertEqual([row[0] for row in block["ind"]], ["alpha", "beta"])
        self.assertLess(len(json.dumps(block, ensure_ascii=False).encode()), 4000)

    def test_a_passing_audit_or_a_missing_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.write(Path(tmp), {"rotation": state(), "receipt": {"anchor_audit": {"anchors": 40, "same_layer_pct": 75.0}}})
            self.assertIsNone(blocks.rotation(Path(tmp), NOW)[0]["label"])
        with tempfile.TemporaryDirectory() as tmp:
            self.write(Path(tmp), {"rotation": state()})                      # no audit stored: labelled, never silently clean
            self.assertEqual(blocks.rotation(Path(tmp), NOW)[0]["label"], "SEC 分數代理，未經人工層級驗證")

    def test_named_reasons_and_never_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(blocks.rotation(root, NOW), (None, "CACHE_MISSING"))
            path = self.write(root, {"records": {}})
            self.assertEqual(blocks.rotation(root, NOW), (None, "NO_COMPLETE_ROTATION"))
            path.write_text(json.dumps({"collected_at": "2026-11-01T00:00:00Z", "payload": {"rotation": state()}}), encoding="utf-8")
            self.assertEqual(blocks.rotation(root, NOW), (None, "STALE_UNIVERSE_CACHE"))
            path.write_text("{not json", encoding="utf-8")
            self.assertTrue(blocks.rotation(root, NOW)[1].startswith("CACHE_INVALID:"))

    def test_block_rides_in_the_top20_blob_and_drops_before_the_row_estimates(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.write(Path(tmp), {"rotation": state()})
            block = blocks.rotation(Path(tmp), NOW)[0]
        lazy = vm.build_view_model_lazy(REPORT, report_body=json.dumps(REPORT), option_lazy={}, extras={"rot": block})
        self.assertEqual(json.loads(lazy[vm.VM_TOP20_KEY])["rot"], block)
        self.assertEqual(set(lazy), set(vm.build_view_model_lazy(REPORT, report_body=json.dumps(REPORT), option_lazy={})))   # no new blob
        huge = vm.build_view_model_lazy(REPORT, report_body=json.dumps(REPORT), option_lazy={}, extras={"rot": {"pad": "x" * (vm.VM_BLOB_MAX_BYTES + 1)}})
        self.assertNotIn("rot", json.loads(huge[vm.VM_TOP20_KEY]))


if __name__ == "__main__":
    unittest.main()
