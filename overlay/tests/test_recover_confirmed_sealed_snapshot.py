"""Recovery is tested only with guarded in-memory transport and isolated locks."""
from __future__ import annotations

import contextlib
import json
from datetime import timedelta
from pathlib import Path
from unittest import mock
import unittest

from tests.publication_admission_fixtures import (
    AdmissionCase, Clock, NOW, POINTER_KEY, carry, raw, sha, stamp, sync,
)
import recover_confirmed_sealed_snapshot as recovery
from sealed_kv_fakes import WRITE_THEN_FAIL


class ConfirmedSealedRecoveryTests(AdmissionCase):
    def setUp(self):
        super().setUp()
        self.confirmation = self.tmp / "previous-confirmation.json"
        self.confirmation.write_bytes(self.old_confirmation)
        # Simulate a genuinely confirmed forward publication which was then
        # classified as incorrect by the controller. No real publication occurs.
        new_objects = json.loads((self.candidate / "objects.json").read_bytes())
        self.kv.store.update({key: value.encode() for key, value in new_objects.items()})
        self.kv.store[POINTER_KEY] = (self.candidate / "pointer.raw.json").read_bytes()
        carry.confirm_snapshot(self.candidate)
        self.forward_confirmation = (self.snapshots / carry.CONFIRMED_NAME).read_bytes()
        self.approval = self.allowance_document(self.old, purpose="RECOVERY")
        self.write_approval()
        self.quiescence = self.tmp / "quiescence.json"
        self.quiescence_doc = {
            "schema": "sealed-recovery-quiescence-v1", "writer_tasks_disabled": True,
            "running_writers": 0, "unclassified_processes": 0,
            "observed_at": stamp(NOW - timedelta(seconds=10)),
            "valid_until": stamp(NOW + timedelta(seconds=240)),
        }
        self.quiescence.write_bytes(raw(self.quiescence_doc))
        self.authorization = self.tmp / "recovery-approval.json"
        self.authorization_doc = {
            "schema": "sealed-recovery-approval-v1", "operator_authorized": True,
            "classification": "CONFIRMED_NEW_INCORRECT", "target_run": self.old.name,
            "forward_run": self.candidate.name,
            "remote_preimage_sha256": sha(self.kv.store[POINTER_KEY]),
            "target_confirmation_sha256": sha(self.confirmation.read_bytes()),
            "allowance_sha256": sha(self.allowance.read_bytes()),
            "source_fingerprint_sha256": recovery.source_fingerprint(),
            "utc_day": NOW.date().isoformat(), "valid_from": stamp(NOW - timedelta(seconds=20)),
            "valid_until": stamp(NOW + timedelta(minutes=25)),
        }
        self.write_authorization()

    def write_authorization(self):
        self.authorization.write_bytes(raw(self.authorization_doc))
        self.authorization_sha256 = sha(self.authorization.read_bytes())

    def update_allowance(self):
        self.write_approval()
        self.authorization_doc["allowance_sha256"] = sha(self.allowance.read_bytes())
        self.write_authorization()

    def execute(self, **changes):
        operands = dict(run_dir=self.old, confirmation_path=self.confirmation,
                        approval_path=self.authorization, approval_sha256=self.authorization_sha256,
                        quiescence_path=self.quiescence, allowance_path=self.allowance,
                        clock=lambda: Clock.instant, lock_factory=contextlib.nullcontext)
        operands.update(changes)
        with self.transport():
            return recovery.recover(**operands)

    def refused(self, reason, **changes):
        before = dict(self.kv.store)
        result = self.execute(**changes)
        self.assertEqual((result["status"], result["reason"]), ("FAILED", reason))
        self.assertEqual(result["pointer_state"], "NOT_ATTEMPTED")
        self.assertEqual(self.kv.puts, [])
        self.assertEqual(self.kv.store, before)
        self.assertEqual((self.snapshots / carry.CONFIRMED_NAME).read_bytes(), self.forward_confirmation)
        self.assertEqual(self.confirmation.read_bytes(), self.old_confirmation)
        return result

    def test_named_previous_target_is_restored_exactly_with_pointer_last_and_history(self):
        immutable = {path: path.read_bytes() for directory in (self.old, self.candidate)
                     for path in (directory / "objects.json", directory / "pointer.raw.json")}
        preview = recovery.preview(self.old, self.confirmation)
        result = self.execute()
        self.assertEqual((result["status"], result["reason"], result["pointer_state"]),
                         ("SUCCEEDED", "NONE", "READBACK_CONFIRMED"))
        objects = json.loads((self.old / "objects.json").read_bytes())
        self.assertEqual(preview["worst_case_puts"], 3 * len(objects) + 1)
        self.assertEqual(sum(preview["partition_reservations"].values()), preview["worst_case_puts"])
        self.assertEqual(result["worst_case_puts"], preview["worst_case_puts"])
        self.assertEqual(sum(result["partition_reserved"].values()), preview["worst_case_puts"])
        self.assertEqual(result["puts_attempted"], len(objects) + 1)
        self.assertEqual(result["objects_verified"], len(objects))
        self.assertEqual(self.kv.puts[-1][0], POINTER_KEY)
        self.assertEqual(sum(key == POINTER_KEY for key, _ in self.kv.puts), 1)
        self.assertEqual(self.kv.store[POINTER_KEY], (self.old / "pointer.raw.json").read_bytes())
        self.assertEqual(self.kv.store[POINTER_KEY], immutable[self.old / "pointer.raw.json"])
        for path, before in immutable.items():
            self.assertEqual(path.read_bytes(), before)
        self.assertEqual((self.snapshots / carry.CONFIRMED_NAME).read_bytes(), self.old_confirmation)
        self.assertEqual(self.confirmation.read_bytes(), self.old_confirmation)
        history = self.snapshots / ".recovery-history" / self.authorization_sha256
        self.assertEqual((history / "before-ranking-last-good.json").read_bytes(), self.forward_confirmation)
        self.assertEqual((history / "target-confirmation.json").read_bytes(), self.old_confirmation)
        self.assertEqual((history / "after-confirmation.json").read_bytes(), self.old_confirmation)
        self.assertFalse((self.snapshots / carry.AMBIGUOUS_NAME).exists())

    def test_wrong_named_target_is_zero_put(self):
        self.authorization_doc["target_run"] = self.candidate.name
        self.write_authorization()
        self.refused("RECOVERY_WRONG_TARGET")

    def test_wrong_remote_preimage_is_zero_put(self):
        self.authorization_doc["remote_preimage_sha256"] = "1" * 64
        self.write_authorization()
        self.refused("RECOVERY_REMOTE_PREIMAGE_MISMATCH")

    def test_wrong_historical_confirmation_is_zero_put(self):
        self.confirmation.write_bytes(self.forward_confirmation)
        result = self.execute()
        self.assertEqual(result["reason"], "RECOVERY_TARGET_CONFIRMATION_MISMATCH")
        self.assertEqual(self.kv.puts, [])

    def test_recovery_budget_b_short_is_zero_put(self):
        self.approval["approved_b"] = recovery.preview(self.old, self.confirmation)["worst_case_puts"] - 1
        self.update_allowance()
        self.refused("ALLOWANCE_B_EXCEEDED")

    def test_account_short_with_partition_room_is_zero_put(self):
        self.approval["account_allowance"] = recovery.preview(self.old, self.confirmation)["worst_case_puts"] - 1
        self.update_allowance()
        self.refused("ALLOWANCE_ACCOUNT_EXCEEDED")

    def test_partition_short_before_any_object_upload_is_zero_put(self):
        self.approval["partition_allowance"]["market"] = 0
        self.update_allowance()
        self.refused("ALLOWANCE_MARKET_EXCEEDED")

    def test_durable_prior_reservations_are_not_ignored(self):
        budget = sync.write_policy.PublicationWriteBudget(self.ledger.with_name("ranking-kv-write-budget.json"))
        self.assertTrue(budget.parts["ranking"].reserve(400, NOW))
        self.refused("ALLOWANCE_RANKING_LEDGER_REFUSED")

    def test_unknown_state_never_authorizes_recovery(self):
        self.authorization_doc["classification"] = "UNKNOWN"
        self.write_authorization()
        self.refused("RECOVERY_NOT_AUTHORIZED_FOR_CLASSIFIED_STATE")

    def test_false_operator_authorization_is_zero_put(self):
        self.authorization_doc["operator_authorized"] = False
        self.write_authorization()
        self.refused("RECOVERY_NOT_AUTHORIZED_FOR_CLASSIFIED_STATE")

    def test_non_quiescent_receipt_is_zero_put(self):
        self.quiescence_doc["running_writers"] = 1
        self.quiescence.write_bytes(raw(self.quiescence_doc))
        self.refused("RECOVERY_NOT_QUIESCENT")

    def test_expired_quiescence_is_zero_put(self):
        Clock.instant = NOW + timedelta(seconds=241)
        self.refused("RECOVERY_QUIESCENCE_EXPIRED")

    def test_quiescence_expired_before_pointer_requires_reclassify(self):
        original = recovery.RecoveryFence.preimage
        calls = 0
        def advance(fence):
            nonlocal calls
            calls += 1
            if calls == 3:
                Clock.instant = NOW + timedelta(seconds=250)
            return original(fence)
        with mock.patch.object(recovery.RecoveryFence, "preimage", advance):
            result = self.execute()
        self.assertEqual(calls, 3)
        self.assertEqual((result["status"], result["reason"], result["pointer_state"]),
                         ("NEEDS_RECLASSIFY", "RECOVERY_QUIESCENCE_EXPIRED", "NOT_ATTEMPTED"))
        self.assertEqual(result["next_action"], "CONTAIN_AND_RECLASSIFY")
        self.assertEqual(result["objects_verified"], len(json.loads((self.old / "objects.json").read_bytes())))
        self.assertEqual(result["puts_attempted"], result["objects_verified"])
        self.assertEqual(len(self.kv.puts), result["objects_verified"])
        self.assertFalse(any(key == POINTER_KEY for key, _ in self.kv.puts))
        self.assertEqual(self.kv.store[POINTER_KEY], (self.candidate / "pointer.raw.json").read_bytes())
        self.assertEqual((self.snapshots / carry.CONFIRMED_NAME).read_bytes(), self.forward_confirmation)

    def test_replaced_fresh_receipt_is_valid_before_pointer_without_reapproval(self):
        original = recovery.RecoveryFence.preimage
        calls = 0
        original_authorization = self.authorization.read_bytes()
        def advance(fence):
            nonlocal calls
            calls += 1
            if calls == 3:
                Clock.instant = NOW + timedelta(seconds=250)
                self.quiescence_doc["observed_at"] = stamp(Clock.instant - timedelta(seconds=10))
                self.quiescence_doc["valid_until"] = stamp(Clock.instant + timedelta(seconds=220))
                self.quiescence.write_bytes(raw(self.quiescence_doc))
            return original(fence)
        with mock.patch.object(recovery.RecoveryFence, "preimage", advance):
            result = self.execute()
        self.assertEqual((result["status"], result["pointer_state"]), ("SUCCEEDED", "READBACK_CONFIRMED"))
        self.assertEqual(self.authorization.read_bytes(), original_authorization)
        self.assertEqual(self.kv.puts[-1][0], POINTER_KEY)
        self.assertEqual(result["worst_case_cli_launches"], 5 * result["object_count"] + 6)
        self.assertGreaterEqual(result["wall_elapsed_seconds"], 0)

    def test_changed_quiescence_schema_at_pointer_never_writes_pointer(self):
        original = recovery.RecoveryFence.preimage
        calls = 0
        def invalidate(fence):
            nonlocal calls
            calls += 1
            if calls == 3:
                self.quiescence_doc["unclassified_processes"] = 1
                self.quiescence.write_bytes(raw(self.quiescence_doc))
            return original(fence)
        with mock.patch.object(recovery.RecoveryFence, "preimage", invalidate):
            result = self.execute()
        self.assertEqual(result["status"], "NEEDS_RECLASSIFY")
        self.assertEqual(result["reason"], "RECOVERY_NOT_QUIESCENT")
        self.assertFalse(any(key == POINTER_KEY for key, _ in self.kv.puts))

    def test_wrong_source_fingerprint_is_zero_put(self):
        self.authorization_doc["source_fingerprint_sha256"] = "1" * 64
        self.write_authorization()
        self.refused("RECOVERY_SOURCE_MISMATCH")

    def test_wrong_approval_digest_is_zero_put(self):
        self.refused("RECOVERY_APPROVAL_DIGEST_MISMATCH", approval_sha256="1" * 64)

    def test_busy_operation_lock_is_zero_put(self):
        @contextlib.contextmanager
        def busy():
            raise recovery.RecoveryRefused("RECOVERY_OPERATION_LOCK_BUSY")
            yield
        self.refused("RECOVERY_OPERATION_LOCK_BUSY", lock_factory=busy)

    def test_object_readback_mismatch_never_attempts_pointer(self):
        key = next(iter(json.loads((self.old / "objects.json").read_bytes())))
        self.kv.corrupt_get(key, 1, b"synthetic-corruption")
        result = self.execute()
        self.assertEqual((result["reason"], result["pointer_state"]),
                         ("RECOVERY_OBJECT_READBACK_FAILED", "NOT_ATTEMPTED"))
        self.assertFalse(any(key == POINTER_KEY for key, _ in self.kv.puts))
        self.assertEqual((self.snapshots / carry.CONFIRMED_NAME).read_bytes(), self.forward_confirmation)

    def test_changed_preimage_after_objects_never_attempts_pointer(self):
        self.kv.corrupt_get(POINTER_KEY, 3, b'{"synthetic":"changed"}')
        result = self.execute()
        self.assertEqual((result["reason"], result["pointer_state"]),
                         ("RECOVERY_REMOTE_PREIMAGE_MISMATCH", "NOT_ATTEMPTED"))
        self.assertFalse(any(key == POINTER_KEY for key, _ in self.kv.puts))

    def test_pointer_write_then_failure_is_one_attempt_and_requires_containment(self):
        self.kv.fail_put(POINTER_KEY, 1, WRITE_THEN_FAIL)
        result = self.execute()
        self.assertEqual((result["status"], result["reason"], result["pointer_state"]),
                         ("FAILED", "RECOVERY_POINTER_UNCONFIRMED", "ATTEMPTED_UNCONFIRMED"))
        self.assertEqual(sum(key == POINTER_KEY for key, _ in self.kv.puts), 1)
        self.assertTrue((self.snapshots / carry.AMBIGUOUS_NAME).exists())
        self.assertEqual((self.snapshots / carry.CONFIRMED_NAME).read_bytes(), self.forward_confirmation)
        self.assertIsNone(carry.confirmed_snapshot(self.snapshots))
        self.assertEqual(self.confirmation.read_bytes(), self.old_confirmation)

    def test_pointer_readback_failure_does_not_retry_or_claim_confirmation(self):
        self.kv.missing_get(POINTER_KEY, 4)
        result = self.execute()
        self.assertEqual((result["reason"], result["pointer_state"]),
                         ("RECOVERY_POINTER_UNCONFIRMED", "ATTEMPTED_UNCONFIRMED"))
        self.assertEqual(sum(key == POINTER_KEY for key, _ in self.kv.puts), 1)
        self.assertTrue((self.snapshots / carry.AMBIGUOUS_NAME).exists())
        self.assertEqual((self.snapshots / carry.CONFIRMED_NAME).read_bytes(), self.forward_confirmation)

    def test_normal_sync_still_refuses_the_older_ranking(self):
        with self.transport(), self.assertRaises(ValueError):
            sync.sync_run(self.old, sync._outcome("SYNC"))
        self.assertEqual(self.kv.puts, [])
        self.assertEqual((self.snapshots / carry.CONFIRMED_NAME).read_bytes(), self.forward_confirmation)

    def test_preview_is_offline_and_reports_all_objects_without_ledger_reuse(self):
        before = {p: p.read_bytes() for p in self.tmp.rglob("*") if p.is_file()}
        report = recovery.preview(self.old, self.confirmation)
        self.assertEqual(report["pointer_attempt_ceiling"], 1)
        self.assertEqual(report["object_attempt_ceiling"], 3)
        self.assertEqual(self.kv.log, [])
        self.assertEqual({p: p.read_bytes() for p in self.tmp.rglob("*") if p.is_file()}, before)


if __name__ == "__main__":
    unittest.main()
