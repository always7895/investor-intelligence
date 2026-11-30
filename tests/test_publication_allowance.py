"""Rollout admission exercises the real sync plan, reservation and retry path."""
from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path
from unittest import mock
import unittest

from tests.publication_admission_fixtures import AdmissionCase, Clock, NOW, POINTER_KEY, raw, stamp, sync


class PublicationAllowanceTests(AdmissionCase):
    lenient_put_gate = True  # its normal-mode case PUTs without the v3.4.2 gate
    def test_rollout_missing_path_is_zero_put(self):
        self.assert_refused("ALLOWANCE_PATH_REQUIRED", path=None)

    def test_rollout_missing_file_is_zero_put(self):
        self.assert_refused("ALLOWANCE_MISSING", path=self.tmp / "does-not-exist.json")

    def test_rollout_unreadable_file_is_zero_put(self):
        original = Path.open
        def denied(path, *args, **kwargs):
            if path == self.allowance:
                raise PermissionError("synthetic denied operand")
            return original(path, *args, **kwargs)
        with mock.patch.object(Path, "open", denied):
            self.assert_refused("ALLOWANCE_UNREADABLE")

    def test_rollout_expired_file_is_zero_put(self):
        self.approval["valid_from"] = stamp(NOW - timedelta(hours=2))
        self.approval["valid_until"] = stamp(NOW - timedelta(hours=2) + timedelta(seconds=4500))
        self.approval["signed_at"] = stamp(NOW - timedelta(hours=2, minutes=2))
        self.approval["evidence_observed_at"] = stamp(NOW - timedelta(hours=2, minutes=8))
        self.write_approval()
        self.assert_refused("ALLOWANCE_EXPIRED")

    def test_rollout_wrong_utc_day_is_zero_put(self):
        self.approval["utc_day"] = (NOW - timedelta(days=1)).date().isoformat()
        self.approval["valid_from"] = stamp(NOW - timedelta(days=1, minutes=1))
        self.approval["valid_until"] = stamp(NOW - timedelta(days=1, minutes=1) + timedelta(seconds=4500))
        self.approval["signed_at"] = stamp(NOW - timedelta(days=1, minutes=3))
        self.approval["evidence_observed_at"] = stamp(NOW - timedelta(days=1, minutes=9))
        self.write_approval()
        self.assert_refused("ALLOWANCE_WRONG_UTC_DAY")

    def test_rollout_future_window_is_zero_put(self):
        self.approval["valid_from"] = stamp(NOW + timedelta(minutes=1))
        self.approval["valid_until"] = stamp(NOW + timedelta(minutes=1, seconds=4500))
        self.write_approval()
        self.assert_refused("ALLOWANCE_NOT_YET_VALID")
        self.assertFalse((self.ledger.parent / "approved-allowances").exists())
        Clock.instant = NOW + timedelta(minutes=2)
        self.schedule_trigger = NOW + timedelta(minutes=1)
        self.schedule_launch = NOW + timedelta(minutes=2)
        code, record = self.publish()
        self.assertEqual((code, record["status"]), (0, "SUCCEEDED"))

    def test_rollout_account_short_even_with_partition_room_is_zero_put(self):
        self.approval["account_allowance"] = sum(self.counts().values()) - 1
        self.write_approval()
        self.assert_refused("ALLOWANCE_ACCOUNT_EXCEEDED")

    def test_rollout_approved_r_short_even_with_account_and_partition_room_is_zero_put(self):
        self.approval["approved_r"] = sum(self.counts().values()) - 1
        self.write_approval()
        self.assert_refused("ALLOWANCE_R_EXCEEDED")

    def test_rollout_ranking_partition_short_is_zero_put(self):
        self.assertGreater(self.counts()["ranking"], 0)
        self.approval["partition_allowance"]["ranking"] = self.counts()["ranking"] - 1
        self.write_approval()
        self.assert_refused("ALLOWANCE_RANKING_EXCEEDED")

    def test_rollout_market_partition_short_is_zero_put(self):
        self.assertGreater(self.counts()["market"], 0)
        self.approval["partition_allowance"]["market"] = self.counts()["market"] - 1
        self.write_approval()
        self.assert_refused("ALLOWANCE_MARKET_EXCEEDED")

    def test_actual_durable_partition_reservations_are_not_refunded_or_ignored(self):
        budget = sync.write_policy.PublicationWriteBudget(self.ledger.with_name("ranking-kv-write-budget.json"))
        self.assertTrue(budget.parts["ranking"].reserve(400, NOW))
        self.assert_refused("ALLOWANCE_RANKING_LEDGER_REFUSED")
        self.assertFalse(budget.parts["ranking"].can_reserve(1, NOW))

    def test_rollout_requires_exact_snapshot_hashes(self):
        self.approval["objects_sha256"] = "1" * 64
        self.write_approval()
        self.assert_refused("ALLOWANCE_TARGET_MISMATCH")

    def test_argument_without_explicit_rollout_mode_cannot_fall_back(self):
        self.assert_refused("ALLOWANCE_MODE_REQUIRED", required=False)

    def test_invalid_duplicate_key_or_boolean_budget_is_zero_put(self):
        self.approval["approved_r"] = True
        self.write_approval()
        self.assert_refused("ALLOWANCE_INVALID")
        self.approval["approved_r"] = 1000
        encoded = raw(self.approval)
        self.allowance.write_bytes(encoded[:-1] + b',"approved_r":1000}')
        self.assert_refused("ALLOWANCE_INVALID")

    def test_normal_mode_preserves_pointer_last_and_has_no_admission_receipt(self):
        code, record = self.publish(required=False, path=None)
        self.assertEqual((code, record["status"], record["pointer_state"]), (0, "SUCCEEDED", "READBACK_CONFIRMED"))
        self.assertNotIn("admission_reason", record)
        self.assertFalse((self.ledger.parent / "approved-allowances").exists())
        self.assertEqual(self.kv.puts[-1][0], POINTER_KEY)
        self.assertEqual(self.kv.store[POINTER_KEY], (self.candidate / "pointer.raw.json").read_bytes())

    def test_approved_rollout_reserves_full_retry_plan_and_writes_pointer_last(self):
        counts = self.counts()
        code, record = self.publish()
        self.assertEqual((code, record["status"], record["pointer_state"]), (0, "SUCCEEDED", "READBACK_CONFIRMED"))
        self.assertEqual(record["writes_reserved"], sum(counts.values()))
        self.assertEqual(record["ranking_writes_reserved"], counts["ranking"])
        self.assertEqual(record["market_writes_reserved"], counts["market"])
        self.assertEqual(self.kv.puts[-1][0], POINTER_KEY)
        receipts = list((self.ledger.parent / "approved-allowances").glob("*.consumed.json"))
        self.assertEqual(len(receipts), 2)
        document_receipt = next(p for p in receipts if not p.name.startswith("slot-"))
        slot_receipt = next(p for p in receipts if p.name.startswith("slot-"))
        self.assertEqual(json.loads(document_receipt.read_bytes())["reserved"], counts)
        self.assertEqual(json.loads(slot_receipt.read_bytes())["slot_sha256"],
                         json.loads(document_receipt.read_bytes())["slot_sha256"])
        self.assertLess(record["writes_attempted"], record["writes_reserved"])

    def test_puts_at_trigger_plus_28_to_35_minutes_are_admitted(self):
        trigger = NOW + timedelta(minutes=12)
        self.approval["valid_from"] = stamp(trigger)
        self.approval["valid_until"] = stamp(trigger + timedelta(seconds=4500))
        self.approval["signed_at"] = stamp(trigger - timedelta(minutes=2))
        self.approval["evidence_observed_at"] = stamp(trigger - timedelta(minutes=8))
        self.write_approval()
        self.schedule_trigger = trigger
        self.schedule_launch = trigger
        Clock.instant = trigger
        original = self.kv.fake_run
        def advance(*args, **kwargs):
            result = original(*args, **kwargs)
            if "put" in args[0]:
                Clock.instant = trigger + timedelta(minutes=28 if len(self.kv.puts) == 1 else 35)
            return result
        self.kv.fake_run = advance
        code, record = self.publish()
        self.assertEqual((code, record["status"], record["pointer_state"]),
                         (0, "SUCCEEDED", "READBACK_CONFIRMED"))
        self.assertEqual(self.kv.puts[-1][0], POINTER_KEY)

    def test_window_end_after_reservation_does_not_abort_an_admitted_put(self):
        original = self.kv.fake_run
        def advance(*args, **kwargs):
            result = original(*args, **kwargs)
            if "put" in args[0]:
                Clock.instant = NOW + timedelta(minutes=100)
            return result
        self.kv.fake_run = advance
        code, record = self.publish()
        self.assertEqual((code, record["status"]), (0, "SUCCEEDED"))
        self.assertEqual(self.kv.puts[-1][0], POINTER_KEY)

    def test_reserve_after_window_end_is_zero_put(self):
        Clock.instant = NOW + timedelta(minutes=76)
        self.assert_refused("ALLOWANCE_EXPIRED")
        self.assertFalse((self.ledger.parent / "approved-allowances").exists())

    def test_stale_budget_evidence_at_signing_is_refused(self):
        self.approval["evidence_observed_at"] = stamp(NOW - timedelta(minutes=33))
        self.write_approval()
        self.assert_refused("ALLOWANCE_INVALID")

    def test_execution_window_must_match_duration_and_blackout(self):
        self.approval["valid_until"] = stamp(NOW + timedelta(hours=2))
        self.write_approval()
        self.assert_refused("ALLOWANCE_INVALID")
        self.approval["valid_from"] = stamp(NOW.replace(hour=22, minute=32))
        self.approval["valid_until"] = stamp(NOW.replace(hour=22, minute=32) + timedelta(seconds=4500))
        self.write_approval()
        self.assert_refused("ALLOWANCE_INVALID")

    def test_cross_day_after_one_put_cannot_renew_the_approved_account_allowance(self):
        original = self.kv.fake_run
        def advance(*args, **kwargs):
            result = original(*args, **kwargs)
            if "put" in args[0]:
                Clock.instant = NOW + timedelta(days=1)
            return result
        self.kv.fake_run = advance
        code, record = self.publish()
        self.assertEqual((code, record.get("admission_reason")), (1, "ALLOWANCE_WRONG_UTC_DAY"))
        self.assertEqual(len(self.kv.puts), 1)
        self.assertEqual(record["pointer_state"], "NOT_ATTEMPTED")

    def test_approval_mutation_between_puts_is_not_a_budget_extension(self):
        original = self.kv.fake_run
        def change(*args, **kwargs):
            result = original(*args, **kwargs)
            if "put" in args[0]:
                self.approval["account_allowance"] = 999
                self.write_approval()
            return result
        self.kv.fake_run = change
        code, record = self.publish()
        self.assertEqual((code, record.get("admission_reason")), (1, "ALLOWANCE_CHANGED"))
        self.assertEqual(len(self.kv.puts), 1)

    def test_presigned_rollout_window_pins_the_actual_generated_seal_before_put(self):
        self.approval.pop("objects_sha256")
        self.approval.pop("pointer_sha256")
        self.write_approval()
        code, record = self.publish()
        self.assertEqual((code, record["status"]), (0, "SUCCEEDED"))
        receipt = json.loads(next(p for p in (self.ledger.parent / "approved-allowances").glob("*.consumed.json")
                                  if not p.name.startswith("slot-")).read_bytes())
        import hashlib
        self.assertEqual(receipt["objects_sha256"], hashlib.sha256((self.candidate / "objects.json").read_bytes()).hexdigest())
        self.assertEqual(receipt["pointer_sha256"], hashlib.sha256((self.candidate / "pointer.raw.json").read_bytes()).hexdigest())

    def test_partial_optional_target_binding_is_not_a_schema_escape(self):
        self.approval.pop("pointer_sha256")
        self.write_approval()
        self.assert_refused("ALLOWANCE_INVALID")

    def test_consumption_follows_content_digest_not_an_input_filename(self):
        import publication_allowance
        budget = sync.write_policy.PublicationWriteBudget(self.ledger.with_name("ranking-kv-write-budget.json"))
        objects = json.loads((self.candidate / "objects.json").read_bytes())
        pointer = (self.candidate / "pointer.raw.json").read_text()
        approved = publication_allowance.ApprovedAllowance.load(self.allowance, NOW)
        approved.bind_verified_launch(self.verified_launch(self.ledger.parent))
        approved.reserve_plan(self.candidate, objects, pointer, self.counts(), budget,
                              self.ledger.parent / "approved-allowances", NOW)
        renamed = self.tmp / "copied-approval.json"
        renamed.write_bytes(self.allowance.read_bytes())
        self.assert_refused("ALLOWANCE_ALREADY_CONSUMED", path=renamed)


if __name__ == "__main__":
    unittest.main()
