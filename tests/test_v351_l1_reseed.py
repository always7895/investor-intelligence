"""R31 G1: reseeded fake KV must not mark repeating deep blob as already uploaded."""
from __future__ import annotations
import hashlib, json, sys, tempfile, unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT / "scripts")); sys.path.insert(0, str(ROOT / "tests/golive"))
import h_common, sealed_product_policy as products, sync_sealed_snapshot_kv as sync  # noqa: E402

NOW = datetime(2026, 11, 29, 9, 0, tzinfo=timezone.utc)
sha = lambda text: hashlib.sha256(text.encode()).hexdigest()

def cycle_objects(slot: str, deep: str) -> tuple[dict, dict, dict]:
    top20, core = json.dumps({"generated_at": slot, "k": "top20"}), json.dumps({"generated_at": slot, "k": "core"})
    keys = {n: "blob:v1:" + sha(b) for n, b in (("top20", top20), ("core", core), ("deep", deep))}
    return {keys["top20"]: top20, keys["core"]: core, keys["deep"]: deep}, {"run_id": "run-" + slot}, keys

class ReseedBlobLedger(unittest.TestCase):
    def test_a_reseeded_kv_must_not_leave_the_deep_blob_marked_as_uploaded(self):
        deep = json.dumps({"schema": "V351_COMPANY_DEEP_VIEW_MODEL_V1", "as_of": "2026-11-29", "cards": {"MU": {"ly": ["memory", "記憶體"]}}})
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "kv-blob-ledger.json"
            objects, pointer, keys = cycle_objects("01Z", deep)
            self.assertEqual(products.write_plan(objects, pointer, sync.load_ledger(path), NOW, 3, 20 * 86400)["reused"], set())
            ledger = sync.load_ledger(path); ledger.update({k[len("blob:v1:"):]: NOW.timestamp() for k in objects}); sync.save_ledger(ledger, path)
            h_common.prune_blob_ledger(path, lambda key: False)
            objects2, pointer2, keys2 = cycle_objects("09Z", deep)
            self.assertEqual(keys2["deep"], keys["deep"]); self.assertNotEqual(keys2["core"], keys["core"])
            plan2 = products.write_plan(objects2, pointer2, sync.load_ledger(path), NOW, 3, 20 * 86400)
            self.assertNotIn(keys2["deep"], plan2["reused"]); self.assertEqual(plan2["counts"]["market"] + plan2["counts"]["ranking"], 12)
            stale = {k[len("blob:v1:"):]: NOW.timestamp() for k in objects}
            self.assertIn(keys2["deep"], products.write_plan(objects2, pointer2, stale, NOW, 3, 20 * 86400)["reused"])

    def test_the_prune_keeps_what_the_kv_still_holds_and_survives_a_missing_or_broken_ledger(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "kv-blob-ledger.json"
            self.assertEqual(h_common.prune_blob_ledger(path, lambda key: True), 0)
            path.write_text("{not json", encoding="utf-8"); self.assertEqual(h_common.prune_blob_ledger(path, lambda key: True), 0)
            path.write_text(json.dumps({"aa": 1.0, "bb": 2.0}), encoding="utf-8")
            self.assertEqual((h_common.prune_blob_ledger(path, lambda key: key == "blob:v1:aa"), json.loads(path.read_text(encoding="utf-8"))), (1, {"aa": 1.0}))

    def test_run_l1_reseed_calls_the_prune(self):
        src = (ROOT / "tests/golive/run_l1.py").read_text(encoding="utf-8")
        self.assertIn("prune_blob_ledger(", src[src.index("def reseed():"):src.index("def pointer_run")])

if __name__ == "__main__": unittest.main()
