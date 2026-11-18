"""G1 R5 real admission path: zero-PUT negative cases and atomic slot races."""
from __future__ import annotations

import json
import multiprocessing
import os
from datetime import timedelta
from pathlib import Path
from unittest import mock
import unittest

from tests.publication_admission_fixtures import AdmissionCase, Clock, NOW, raw, stamp, sync, carry
from rollout_schedule_evidence import SCHEDULE_NAME
import publication_allowance as allowance


def _race_claim(document, run_dir, proof_path, ledger_dir, result_queue, barrier):
    """Subprocess-only durable claim race; no CLI or KV/remote transport."""
    try:
        from datetime import datetime
        import json
        from pathlib import Path
        import publication_allowance as admission
        import ranking_write_policy as write_policy
        from rollout_schedule_evidence import VerifiedLaunch
        trigger = datetime.fromisoformat("2026-11-01T11:59:30+00:00")
        instant = datetime.fromisoformat("2026-11-01T12:00:00+00:00")
        app = admission.ApprovedAllowance.load(Path(document), instant)
        app.bind_verified_launch(VerifiedLaunch(SCHEDULE_NAME, trigger, instant,
                                                Path(proof_path), admission.digest(Path(proof_path).read_bytes())))
        budget = write_policy.PublicationWriteBudget(Path(ledger_dir).parent / "ranking-kv-write-budget.json")
        run = Path(run_dir)
        objects = json.loads((run / "objects.json").read_bytes())
        pointer = (run / "pointer.raw.json").read_text(encoding="utf-8")
        barrier.wait(timeout=25)
        app.reserve_plan(run, objects, pointer, {"ranking": 1, "market": 1},
                         budget, Path(ledger_dir), instant)
        result_queue.put("SUCCESS")
    except admission.AllowanceRejected as exc:
        result_queue.put(exc.reason)
    except Exception:
        result_queue.put("UNEXPECTED_FAILURE")


class Round5AdmissionTests(AdmissionCase):
    def test_normal_once_uses_two_durable_markers(self):
        code, record = self.publish()
        self.assertEqual((code, record["status"]), (0, "SUCCEEDED"))
        receipts = list((self.ledger.parent / "approved-allowances").glob("*.consumed.json"))
        self.assertEqual(len(receipts), 2)
        doc = next(x for x in receipts if not x.name.startswith("slot-"))
        slot = next(x for x in receipts if x.name.startswith("slot-"))
        self.assertEqual(json.loads(doc.read_bytes())["slot_sha256"], json.loads(slot.read_bytes())["slot_sha256"])
        self.assertIn("schedule_slot", json.loads(slot.read_bytes()))

    def test_too_early_sign_is_zero_put(self):
        self.approval["signed_at"] = stamp(self.schedule_trigger - timedelta(seconds=601))
        self.approval["evidence_observed_at"] = stamp(self.schedule_trigger - timedelta(minutes=20))
        self.write_approval()
        self.assert_refused("ALLOWANCE_INVALID")

    def test_late_sign_is_zero_put(self):
        self.approval["signed_at"] = stamp(self.schedule_trigger + timedelta(seconds=1))
        self.approval["evidence_observed_at"] = stamp(self.schedule_trigger - timedelta(minutes=5))
        self.write_approval()
        self.assert_refused("ALLOWANCE_INVALID")

    def test_budget_evidence_older_than_1800_s_is_zero_put(self):
        self.approval["evidence_observed_at"] = stamp(
            NOW - timedelta(minutes=2, seconds=1801))
        self.write_approval()
        self.assert_refused("ALLOWANCE_INVALID")

    def test_signature_on_exact_600_and_evidence_1800_boundaries(self):
        self.approval["signed_at"] = stamp(self.schedule_trigger - timedelta(seconds=600))
        self.approval["evidence_observed_at"] = stamp(self.schedule_trigger - timedelta(seconds=2400))
        self.write_approval()
        code, record = self.publish()
        self.assertEqual((code, record["status"]), (0, "SUCCEEDED"))

    def test_nominal_trigger_at_utc_day_boundary_with_prior_day_signature_is_zero_put(self):
        # 08:12:32+08:00 is 00:12:32Z: inside the 00:00-00:30Z rollout blackout, refused by the existing day rules.
        trigger = NOW.replace(hour=0, minute=12, second=32)
        self.approval["valid_from"] = stamp(trigger)
        self.approval["valid_until"] = stamp(trigger + timedelta(seconds=4500))
        self.approval["signed_at"] = stamp(trigger - timedelta(seconds=300))
        self.approval["evidence_observed_at"] = stamp(trigger - timedelta(seconds=900))
        self.write_approval()
        self.schedule_trigger = trigger
        self.schedule_launch = trigger + timedelta(seconds=40)
        self.assert_refused("ALLOWANCE_INVALID")

    def test_illegal_name_and_path_escape_are_zero_put(self):
        for value in ("OtherScheduledTask", "../InvestorIntelligenceSealedFreshness",
                      "InvestorIntelligenceSealedFreshness/../x",
                      "InvestorIntelligenceSealedFreshness\\..\\x"):
            with self.subTest(case="invalid-task-name"):
                self.approval["schedule_slot"]["task_name"] = value
                self.write_approval(sync_slot=False)
                self.assert_refused("ALLOWANCE_SLOT_INVALID")
        self.approval["schedule_slot"]["task_name"] = SCHEDULE_NAME

    def test_mismatched_slot_trigger_is_zero_put(self):
        self.approval["schedule_slot"]["trigger_utc"] = stamp(self.schedule_trigger + timedelta(hours=1))
        self.write_approval(sync_slot=False)
        self.assert_refused("ALLOWANCE_SLOT_MISMATCH")

    def test_slot_must_be_structured_and_exact(self):
        for bad in ("name:2026-11-01T11:59:30Z", [], {}, {"task_name": SCHEDULE_NAME},
                    {"task_name": SCHEDULE_NAME, "trigger_utc": "2026-11-01T11:59:30+08:00"}):
            with self.subTest(case="bad-schema"):
                self.approval["schedule_slot"] = bad
                self.write_approval(sync_slot=False)
                self.assert_refused("ALLOWANCE_SLOT_INVALID")
        self.approval["schedule_slot"] = {"task_name": SCHEDULE_NAME, "trigger_utc": stamp(self.schedule_trigger)}

    def test_actual_scheduled_trigger_cannot_be_another_slot(self):
        self.schedule_trigger = self.schedule_trigger + timedelta(hours=1)
        self.assert_refused("ALLOWANCE_SLOT_MISMATCH")

    def test_outside_300_second_launch_window_is_zero_put(self):
        self.schedule_launch = self.schedule_trigger + timedelta(seconds=301)
        self.assert_refused("ALLOWANCE_LAUNCH_WINDOW")

    def test_forged_or_missing_native_launch_is_zero_put(self):
        with mock.patch.object(sync.rollout_evidence, "load_verified_launch",
                               side_effect=ValueError("SYNTHETIC_BAD_PARENT")):
            self.assert_refused("ALLOWANCE_LAUNCH_UNVERIFIED")

    def _reset_for_second_request(self):
        (self.snapshots / carry.CONFIRMED_NAME).write_bytes(self.old_confirmation)
        self.kv.puts.clear()

    def test_two_allowances_same_slot_second_zero_put(self):
        code, record = self.publish()
        self.assertEqual(code, 0, record)
        self._reset_for_second_request()
        other = self.tmp / "distinct-approval.json"
        changed = dict(self.approval, approved_r=999)
        other.write_bytes(raw(changed))
        self.assert_refused("ALLOWANCE_SLOT_ALREADY_CONSUMED", path=other)

    def test_copied_or_renamed_document_does_not_rearm(self):
        code, record = self.publish()
        self.assertEqual(code, 0, record)
        self._reset_for_second_request()
        other = self.tmp / "renamed-approval.json"
        other.write_bytes(self.allowance.read_bytes())
        self.assert_refused("ALLOWANCE_ALREADY_CONSUMED", path=other)

    def test_alternate_utc_serialisation_maps_to_same_slot_claim(self):
        code, record = self.publish()
        self.assertEqual(code, 0, record)
        self._reset_for_second_request()
        self.approval["schedule_slot"]["trigger_utc"] = self.approval["valid_from"].replace("Z", "+00:00")
        other = self.tmp / "alternate-json.json"
        other.write_bytes(raw(self.approval))
        self.assert_refused("ALLOWANCE_SLOT_ALREADY_CONSUMED", path=other)

    def test_replay_same_allowance_fails_at_claim_before_put(self):
        code, record = self.publish()
        self.assertEqual(code, 0, record)
        self._reset_for_second_request()
        self.assert_refused("ALLOWANCE_ALREADY_CONSUMED")

    def test_first_document_claim_fsync_failure_is_sticky_zero_put(self):
        with mock.patch.object(allowance.os, "fsync", side_effect=OSError("synthetic")):
            self.assert_refused("ALLOWANCE_CONSUMPTION_UNAVAILABLE")
        receipts = list((self.ledger.parent / "approved-allowances").glob("*.consumed.json"))
        self.assertEqual(len(receipts), 1)
        self.assertFalse(receipts[0].name.startswith("slot-"))
        self.assert_refused("ALLOWANCE_ALREADY_CONSUMED")

    def test_crash_after_first_claim_before_second_zero_put(self):
        original = Path.open
        def crash(path, *args, **kwargs):
            if path.name.startswith("slot-") and "x" in str(args[0] if args else kwargs.get("mode", "")):
                raise KeyboardInterrupt("synthetic crash")
            return original(path, *args, **kwargs)
        with mock.patch.object(Path, "open", crash), self.assertRaises(KeyboardInterrupt):
            self.publish()
        self.assertEqual(self.kv.puts, [])
        receipts = list((self.ledger.parent / "approved-allowances").glob("*.consumed.json"))
        self.assertEqual(len(receipts), 1)
        self.assert_refused("ALLOWANCE_ALREADY_CONSUMED")
        # A distinct document for the same planned slot cannot exploit the
        # crash between document and slot claims, even before slot is created.
        second = self.tmp / "second-after-claim1-crash.json"
        second.write_bytes(raw(dict(self.approval, approved_r=999)))
        self.assert_refused("ALLOWANCE_SLOT_ALREADY_CONSUMED", path=second)
        self.assertFalse(list((self.ledger.parent / "approved-allowances").glob("slot-*.consumed.json")))

    def test_slot_claim_open_failure_does_not_delete_document_claim(self):
        original = Path.open
        def denied(path, *args, **kwargs):
            if path.name.startswith("slot-") and "x" in str(args[0] if args else kwargs.get("mode", "")):
                raise PermissionError("synthetic")
            return original(path, *args, **kwargs)
        with mock.patch.object(Path, "open", denied):
            self.assert_refused("ALLOWANCE_CONSUMPTION_UNAVAILABLE")
        self.assertEqual(len(list((self.ledger.parent / "approved-allowances").glob("*.consumed.json"))), 1)
        self.assert_refused("ALLOWANCE_ALREADY_CONSUMED")

    def test_second_claim_not_durable_is_sticky_zero_put(self):
        counter = {"n": 0}
        original = allowance.os.fsync
        def fail_second(fd):
            counter["n"] += 1
            if counter["n"] == 2:
                raise OSError("synthetic")
            return original(fd)
        with mock.patch.object(allowance.os, "fsync", side_effect=fail_second):
            self.assert_refused("ALLOWANCE_CONSUMPTION_UNAVAILABLE")
        self.assertEqual(len(list((self.ledger.parent / "approved-allowances").glob("*.consumed.json"))), 2)
        self.assert_refused("ALLOWANCE_ALREADY_CONSUMED")

    def test_slot_receipt_mutation_after_first_put_blocks_followup(self):
        original = self.kv.fake_run
        def tamper(*args, **kwargs):
            result = original(*args, **kwargs)
            if "put" in args[0] and len(self.kv.puts) == 1:
                slot = next((self.ledger.parent / "approved-allowances").glob("slot-*.consumed.json"))
                slot.write_bytes(b"tampered")
            return result
        self.kv.fake_run = tamper
        code, record = self.publish()
        self.assertEqual((code, record.get("admission_reason")),
                         (1, "ALLOWANCE_SLOT_CONSUMPTION_CHANGED"))
        self.assertEqual(len(self.kv.puts), 1)

    def test_two_real_process_claim_race_exactly_one_winner(self):
        ctx = multiprocessing.get_context("spawn")
        other = self.tmp / "approval-racer.json"
        other.write_bytes(raw(dict(self.approval, approved_r=999)))
        ledger = self.ledger.parent / "approved-allowances"
        queue = ctx.Queue()
        barrier = ctx.Barrier(2)
        processes = [ctx.Process(target=_race_claim,
                      args=(str(p), str(self.candidate), str(self.proof_path), str(ledger), queue, barrier))
                     for p in (self.allowance, other)]
        for proc in processes:
            proc.start()
        for proc in processes:
            proc.join(timeout=40)
            if proc.is_alive():
                proc.terminate(); proc.join(timeout=5)
            self.assertEqual(proc.exitcode, 0)
        verdicts = [queue.get(timeout=5) for _ in processes]
        self.assertEqual(sorted(verdicts), ["ALLOWANCE_SLOT_ALREADY_CONSUMED", "SUCCESS"])
        self.assertEqual(len(list(ledger.glob("slot-*.consumed.json"))), 1)
        self.assertEqual(self.kv.puts, [])


    def test_repeated_races_preserve_one_durable_winner_per_slot(self):
        # Repeat with independent synthetic ledgers to exercise multiple
        # process interleavings; never contact KV or external services.
        ctx = multiprocessing.get_context("spawn")
        second = self.tmp / "second-racer-repeat.json"
        second.write_bytes(raw(dict(self.approval, approved_r=999)))
        for iteration in range(6):
            with self.subTest(iteration=iteration):
                ledger = self.tmp / ("claim-race-" + str(iteration)) / "approved-allowances"
                ledger.mkdir(parents=True)
                queue = ctx.Queue()
                barrier = ctx.Barrier(2)
                procs = [
                    ctx.Process(target=_race_claim,
                        args=(str(p), str(self.candidate), str(self.proof_path),
                              str(ledger), queue, barrier))
                    for p in (self.allowance, second)
                ]
                for process in procs:
                    process.start()
                for process in procs:
                    process.join(timeout=40)
                    if process.is_alive():
                        process.terminate()
                        process.join(timeout=5)
                    self.assertEqual(process.exitcode, 0)
                verdicts = sorted(queue.get(timeout=5) for _ in procs)
                self.assertEqual(verdicts, ["ALLOWANCE_SLOT_ALREADY_CONSUMED", "SUCCESS"])
                self.assertEqual(len(list(ledger.glob("slot-*.consumed.json"))), 1)
                self.assertEqual(self.kv.puts, [])


if __name__ == "__main__":
    unittest.main()
