"""Contract tests for scripts/rollback_sealed_snapshot.py (no network, fake kv).

Covers: git-tracked-only target rule, live-object sha verification, NO-OP when the
pointer already matches, dry-run never writes, --apply writes the pointer exactly
once and readback-verifies, and every failure before the pointer put leaves the pointer
untouched (a put that fails after writing is UNKNOWN: see TR-3b in test_rollback_sealed_snapshot_txn).
"""
import copy
import hashlib
import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import rollback_sealed_snapshot as rb  # noqa: E402

RUN = "20260916T092839Z-2873c2ff6316"


def sha(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class FakeKv:
    def __init__(self, store: dict):
        self.store = dict(store)
        self.puts: list[str] = []

    def get(self, key: str):
        v = self.store.get(key)
        return None if v is None else v

    def put(self, key: str, body: str):
        self.puts.append(key)
        self.store[key] = body
        return True


def committed_run():
    return rb.load_target(RUN)


class RollbackSealedSnapshotTests(unittest.TestCase):
    def setUp(self):
        self.target = committed_run()
        self.store = dict(self.target["objects"])
        self.store["snapshot:current"] = json.dumps({
            "schema_version": 2, "run_id": "20260916T999999Z-deadbeef0000",
            "transaction_id": "0" * 32, "seal_sha256": "f" * 64,
            "public_data_as_of": "2026-09-16T00:00:00Z", "promoted_at": "2026-09-16T00:00:00Z",
            "provider_scope": "public_only", "owner_watchlist_inherited": False,
        })
        self.kv = FakeKv(self.store)

    def test_target_is_git_tracked(self):
        out = subprocess.run(["git", "ls-files", f"state/v213-snapshots/{RUN}/pointer.raw.json"],
                             cwd=str(ROOT), capture_output=True, text=True)
        self.assertEqual(out.stdout.strip(), f"state/v213-snapshots/{RUN}/pointer.raw.json")

    def test_verify_objects_passes_on_intact_store(self):
        rows = rb.verify_objects(self.target, self.kv.get)
        self.assertEqual(len(rows), 14)

    def test_dry_run_never_writes_pointer(self):
        res = rb.rollback(RUN, apply=False, kv_get=self.kv.get, kv_put=self.kv.put)
        self.assertEqual(res["status"], "DRY_RUN")
        self.assertEqual(res["verified_objects"], 14)
        self.assertEqual(self.kv.puts, [])
        self.assertEqual(self.kv.store["snapshot:current"], self.store["snapshot:current"])

    def test_apply_rewrites_pointer_once_and_readback_verifies(self):
        res = rb.rollback(RUN, apply=True, kv_get=self.kv.get, kv_put=self.kv.put)
        self.assertEqual(res["status"], "ROLLED_BACK")
        self.assertTrue(res["applied"])
        self.assertEqual(self.kv.puts, ["snapshot:current"])
        self.assertEqual(self.kv.store["snapshot:current"], self.target["pointer_text"])

    def test_rollout_missing_recovery_allowance_is_zero_put(self):
        before = dict(self.kv.store)
        with self.assertRaisesRegex(rb.RollbackError, "RECOVERY_ALLOWANCE_REQUIRED_FOR_ROLLOUT"):
            rb.rollback(RUN, apply=True, kv_get=self.kv.get, kv_put=self.kv.put,
                        rollout_mode=True)
        self.assertEqual(self.kv.puts, [])
        self.assertEqual(self.kv.store, before)

    def test_rollout_mode_cannot_be_inferred_from_approval_argument(self):
        with self.assertRaisesRegex(rb.RollbackError, "RECOVERY_ALLOWANCE_MODE_REQUIRED"):
            rb.rollback(RUN, apply=True, kv_get=self.kv.get, kv_put=self.kv.put,
                        approved_allowance_path=Path("not-approved.json"))
        self.assertEqual(self.kv.puts, [])

    def test_rollout_wrong_purpose_allowance_is_zero_put(self):
        with mock.patch.object(rb.ApprovedAllowance, "load",
                               side_effect=rb.AllowanceRejected("ALLOWANCE_PURPOSE_MISMATCH")) as load:
            with self.assertRaisesRegex(rb.RollbackError, "RECOVERY_ALLOWANCE_PURPOSE_MISMATCH"):
                rb.rollback(RUN, apply=True, kv_get=self.kv.get, kv_put=self.kv.put,
                            rollout_mode=True, approved_allowance_path=Path("wrong-purpose.json"))
        load.assert_called_once()
        self.assertEqual(load.call_args.kwargs["purpose"], "RECOVERY")
        self.assertEqual(self.kv.puts, [])

    def test_rollout_recovery_one_use_allowance_before_pointer(self):
        import tempfile
        from datetime import timedelta
        import rollback_sealed_snapshot as legacy
        from tests.publication_admission_fixtures import raw, sha as sha_bytes, stamp
        now = datetime(2026, 9, 16, 9, 40, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory(prefix="rollback-admitted-") as temp:
            root = Path(temp)
            directory = root / RUN
            directory.mkdir()
            object_raw = (legacy.SNAP_DIR / RUN / "objects.json").read_bytes()
            pointer_raw = self.target["pointer_text"].encode("utf-8")
            (directory / "objects.json").write_bytes(object_raw)
            (directory / "pointer.raw.json").write_bytes(pointer_raw)
            allowance = root / "recovery-budget.json"
            allowance.write_bytes(raw({
                "schema": "publication-allowance-v1", "purpose": "RECOVERY",
                "utc_day": now.date().isoformat(),
                "valid_from": stamp(now - timedelta(minutes=1)),
                "valid_until": stamp(now + timedelta(minutes=20)),
                "approved_b": 1, "account_allowance": 1,
                "partition_allowance": {"ranking": 1, "market": 1},
                "objects_sha256": sha_bytes(object_raw),
                "pointer_sha256": sha_bytes(pointer_raw),
            }))
            with mock.patch.object(legacy, "SNAP_DIR", root), mock.patch.object(
                    legacy.sync, "LEDGER", root / "ledger.json"):
                result = legacy.rollback(
                    RUN, apply=True, kv_get=self.kv.get, kv_put=self.kv.put,
                    rollout_mode=True, approved_allowance_path=allowance,
                    clock=lambda: now)
                self.assertEqual(result["status"], "ROLLED_BACK")
                self.assertEqual(self.kv.puts, ["snapshot:current"])
                receipts = list((root / "approved-allowances").glob("*.consumed.json"))
                self.assertEqual(len(receipts), 1)
                self.assertEqual(sum(__import__("json").loads(receipts[0].read_bytes())["reserved"].values()), 1)
                self.kv.store["snapshot:current"] = self.store["snapshot:current"]
                with self.assertRaisesRegex(legacy.RollbackError, "RECOVERY_ALLOWANCE_ALREADY_CONSUMED"):
                    legacy.rollback(
                        RUN, apply=True, kv_get=self.kv.get, kv_put=self.kv.put,
                        rollout_mode=True, approved_allowance_path=allowance,
                        clock=lambda: now)
                self.assertEqual(self.kv.puts, ["snapshot:current"])

    def test_pointer_already_target_is_noop(self):
        self.kv.store["snapshot:current"] = self.target["pointer_text"]
        res = rb.rollback(RUN, apply=True, kv_get=self.kv.get, kv_put=self.kv.put)
        self.assertEqual(res["status"], "NOOP")
        self.assertEqual(self.kv.puts, [])

    def test_object_mismatch_aborts_without_pointer_write(self):
        bad = dict(self.target["objects"])
        list(bad)[0]  # any
        for k in bad:
            bad[k] = bad[k] + "x"
            break
        kv = FakeKv(bad)
        kv.store["snapshot:current"] = self.store["snapshot:current"]
        with self.assertRaises(rb.RollbackError):
            rb.rollback(RUN, apply=True, kv_get=kv.get, kv_put=kv.put)
        self.assertEqual(kv.puts, [])
        self.assertEqual(kv.store["snapshot:current"], self.store["snapshot:current"])

    def test_missing_object_key_aborts(self):
        store = dict(self.store)
        for k in list(store):
            if k.startswith("snapshot:") and k != "snapshot:current":
                del store[k]
                break
        kv = FakeKv(store)
        with self.assertRaises(rb.RollbackError):
            rb.rollback(RUN, apply=True, kv_get=kv.get, kv_put=kv.put)
        self.assertEqual(kv.puts, [])

    def test_pointer_put_failure_aborts(self):
        def bad_put(key, body):
            return False
        with self.assertRaises(rb.RollbackError):
            rb.rollback(RUN, apply=True, kv_get=self.kv.get, kv_put=bad_put)
        self.assertEqual(self.kv.store["snapshot:current"], self.store["snapshot:current"])

    def test_untracked_run_dir_is_refused(self):
        with self.assertRaises(rb.RollbackError):
            rb.load_target("20260916T000000Z-ffffffffffff")

    def test_cli_dry_run_prints_json_and_exit_0(self):
        fake = FakeKv(self.store)
        orig_g, orig_p = rb.wrangler_kv_get, rb.wrangler_kv_put
        rb.wrangler_kv_get = fake.get
        rb.wrangler_kv_put = fake.put
        try:
            code = rb.main(["--target-run", RUN])
        finally:
            rb.wrangler_kv_get, rb.wrangler_kv_put = orig_g, orig_p
        self.assertEqual(code, 0)
        self.assertEqual(fake.puts, [])


if __name__ == "__main__":
    unittest.main()