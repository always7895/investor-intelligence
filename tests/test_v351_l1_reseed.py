"""R31 G1: the deep blob has no slot stamp, so its sha256 repeats within a day; after the L1 harness reseeds the fake KV the local blob ledger must not
call it 'already uploaded'. Offline model of c1 -> reseed -> c2b with the real ledger and plan code (run_l1.py itself is not run)."""
from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests" / "golive"))

import h_common  # noqa: E402
import sealed_product_policy as products  # noqa: E402
import sync_sealed_snapshot_kv as sync  # noqa: E402

NOW = datetime(2026, 11, 29, 9, 0, tzinfo=timezone.utc)
sha = lambda text: hashlib.sha256(text.encode()).hexdigest()  # noqa: E731


def cycle_objects(slot: str, deep: str) -> tuple[dict, dict, dict]:
    """The two blobs that carry generated_at change every cycle; the deep blob does not (its as_of is a day)."""
    top20, core = json.dumps({"generated_at": slot, "k": "top20"}), json.dumps({"generated_at": slot, "k": "core"})
    keys = {name: "blob:v1:" + sha(body) for name, body in (("top20", top20), ("core", core), ("deep", deep))}
    objects = {keys["top20"]: top20, keys["core"]: core, keys["deep"]: deep}
    return objects, {"run_id": "run-" + slot}, keys


class ReseedBlobLedger(unittest.TestCase):
    def test_a_reseeded_kv_must_not_leave_the_deep_blob_marked_as_uploaded(self):
        deep = json.dumps({"schema": "V351_COMPANY_DEEP_VIEW_MODEL_V1", "as_of": "2026-11-29", "cards": {"MU": {"ly": ["memory", "記憶體"]}}})
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "kv-blob-ledger.json"
            # c1: nothing is reused, all three blobs are uploaded and the sync records them in the ledger
            objects, pointer, keys = cycle_objects("01Z", deep)
            plan = products.write_plan(objects, pointer, sync.load_ledger(path), NOW, 3, 20 * 86400)
            self.assertEqual(plan["reused"], set())
            ledger = sync.load_ledger(path)
            ledger.update({key[len("blob:v1:"):]: NOW.timestamp() for key in objects})
            sync.save_ledger(ledger, path)
            # reseed(): the fake KV restarts from its seed, which holds none of the three blobs
            in_kv: set[str] = set()
            h_common.prune_blob_ledger(path, lambda key: key in in_kv)
            # c2b, same day, next slot: the deep blob has the same sha256, the other two do not
            objects2, pointer2, keys2 = cycle_objects("09Z", deep)
            self.assertEqual(keys2["deep"], keys["deep"])
            self.assertNotEqual(keys2["core"], keys["core"])
            plan2 = products.write_plan(objects2, pointer2, sync.load_ledger(path), NOW, 3, 20 * 86400)
            self.assertNotIn(keys2["deep"], plan2["reused"])   # uploaded again, so the readback finds it
            self.assertEqual(plan2["counts"]["market"] + plan2["counts"]["ranking"], 3 * 3 + 3 * 0 + 3)   # three blobs and the pointer, three tries each
            # without the prune the plan would have skipped the PUT and the readback would fail (the R31 prediction)
            stale = {key[len("blob:v1:"):]: NOW.timestamp() for key in objects}
            self.assertIn(keys2["deep"], products.write_plan(objects2, pointer2, stale, NOW, 3, 20 * 86400)["reused"])

    def test_the_prune_keeps_what_the_kv_still_holds_and_survives_a_missing_or_broken_ledger(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "kv-blob-ledger.json"
            self.assertEqual(h_common.prune_blob_ledger(path, lambda key: True), 0)   # no ledger: nothing to do
            path.write_text("{not json", encoding="utf-8")
            self.assertEqual(h_common.prune_blob_ledger(path, lambda key: True), 0)
            path.write_text(json.dumps({"aa": 1.0, "bb": 2.0}), encoding="utf-8")
            self.assertEqual(h_common.prune_blob_ledger(path, lambda key: key == "blob:v1:aa"), 1)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {"aa": 1.0})

    def test_run_l1_reseed_calls_the_prune(self):
        src = (ROOT / "tests/golive/run_l1.py").read_text(encoding="utf-8")
        body = src[src.index("def reseed():"):src.index("def pointer_run")]
        self.assertIn("prune_blob_ledger(", body)


if __name__ == "__main__":
    unittest.main()
