"""Offline OS-provenance tests: no Scheduler query, remote call, or live publication."""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from tests.publication_admission_fixtures import sync
import rollout_schedule_evidence as evidence

INSTANT = datetime(2026, 11, 1, 12, 0, tzinfo=timezone.utc)
TRIGGER = INSTANT - timedelta(seconds=30)
# Hourly boundary 30 days earlier, with a +08:00 offset.
START_LOCAL = "2026-10-01T19:59:30+08:00"


def stamp(value):
    return value.isoformat().replace("+00:00", "Z")


class SchedulerProofTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ledger = Path(self.tmp.name) / "cache"
        (self.ledger / "approved-allowances").mkdir(parents=True)
        self.pid = 4242
        self.proof = dict(
            schema="rollout-wrapper-launch-v1",
            task_name=evidence.SCHEDULE_NAME,
            trigger_utc=stamp(TRIGGER),
            launch_utc=stamp(INSTANT),
            wrapper_pid=self.pid,
            wrapper_started_utc=stamp(INSTANT - timedelta(seconds=5)),
            wrapper_path=str(Path(evidence.__file__).resolve().parent / "run_production_sealed_refresh.ps1"),
            scheduler_last_run_utc=stamp(TRIGGER)
        )

    def query(self, **over):
        trigger = dict(type="MSFT_TaskTimeTrigger", enabled=True, start=START_LOCAL,
                       interval="PT1H", random_delay="")
        trigger.update(over)
        return {"triggers": [trigger]}

    def verify(self, *, native_start=INSTANT - timedelta(seconds=5), jitter=0, query=None,
               task_last_run=None, entry=None):
        if query is None:
            query = self.query()
        last_run = task_last_run if task_last_run is not None else TRIGGER + timedelta(seconds=jitter)
        self.proof["scheduler_last_run_utc"] = stamp(last_run)
        if entry is not None:
            self.proof["launch_utc"] = stamp(entry)
            self.proof["wrapper_started_utc"] = stamp(entry - timedelta(seconds=5))
            native_start = entry - timedelta(seconds=5)
        return self.verify_raw(native_start, query, last_run)

    def verify_raw(self, native_start, query, last_run):
        raw = json.dumps(self.proof, sort_keys=True, separators=(",", ":")).encode("utf-8")
        name = "rollout-launch-" + hashlib.sha256(raw).hexdigest() + ".json"
        path = self.ledger / "approved-allowances" / name
        path.write_bytes(raw)
        query = dict(query, last_run=stamp(last_run))
        with mock.patch.dict(os.environ, {evidence.PROOF_ENV: str(path)}), \
             mock.patch.object(evidence.os, "getppid", return_value=self.pid), \
             mock.patch.object(evidence, "_parent_started_utc", return_value=native_start), \
             mock.patch.object(evidence, "_task_scheduler_query", return_value=query):
            return evidence.load_verified_launch(self.ledger)

    def refuse(self, reason, **kwargs):
        with self.assertRaises(ValueError) as caught:
            self.verify(**kwargs)
        self.assertEqual(str(caught.exception), reason)

    def test_matching_parent_clock_and_live_scheduler_produces_verified_launch(self):
        actual = self.verify()
        self.assertEqual(actual.trigger_utc, TRIGGER)
        self.assertEqual(actual.launch_utc, INSTANT)

    def test_jitter_0_1_and_60_seconds_accepted_trigger_is_nominal(self):
        for jitter in (0, 1, 60):
            with self.subTest(jitter=jitter):
                self.assertEqual(self.verify(jitter=jitter, entry=TRIGGER + timedelta(seconds=jitter + 5)).trigger_utc, TRIGGER)

    def test_jitter_61_seconds_refused(self):
        self.refuse("LASTRUN_JITTER_EXCEEDED", jitter=61)

    def test_start_boundary_seconds_other_than_zero_and_plus_8_offset(self):
        nominal = datetime(2026, 11, 1, 12, 12, 32, tzinfo=timezone.utc)
        query = self.query(start="2026-10-01T20:12:32+08:00")
        got = evidence.derive_nominal_trigger(query, nominal + timedelta(seconds=1))
        self.assertEqual(got, nominal)
        self.assertEqual(evidence.derive_nominal_trigger(self.query(start="2026-10-01T12:12:32Z"),
                                                         nominal + timedelta(seconds=60)), nominal)

    def test_utc_day_boundary_derivation_uses_utc(self):
        # 08:12:32+08:00 is 00:12:32Z: derivation is UTC based; day rules stay with the allowance.
        query = self.query(start="2026-10-31T08:12:32+08:00")
        last_run = datetime(2026, 11, 1, 0, 12, 33, tzinfo=timezone.utc)
        self.assertEqual(evidence.derive_nominal_trigger(query, last_run),
                         datetime(2026, 11, 1, 0, 12, 32, tzinfo=timezone.utc))

    def test_task_definition_variants_refused(self):
        two = {"triggers": self.query()["triggers"] * 2}
        for label, query, reason in (
                ("two triggers", two, "TRIGGER_COUNT_INVALID"),
                ("no trigger", {"triggers": []}, "TRIGGER_COUNT_INVALID"),
                ("disabled", self.query(enabled=False), "TRIGGER_KIND_INVALID"),
                ("not time trigger", self.query(type="MSFT_TaskLogonTrigger"), "TRIGGER_KIND_INVALID"),
                ("interval PT2H", self.query(interval="PT2H"), "TRIGGER_INTERVAL_INVALID"),
                ("no interval", self.query(interval=""), "TRIGGER_INTERVAL_INVALID"),
                ("random delay", self.query(random_delay="PT5M"), "TRIGGER_RANDOM_DELAY"),
                ("no offset", self.query(start="2026-10-01T19:59:30"), "TRIGGER_BOUNDARY_INVALID")):
            with self.subTest(label):
                self.refuse(reason, query=query)

    def test_proof_nominal_different_from_derived_refused(self):
        for delta in (timedelta(hours=1), timedelta(seconds=1), -timedelta(hours=1)):
            with self.subTest(delta=delta):
                self.proof["trigger_utc"] = stamp(TRIGGER + delta)
                self.refuse("LAUNCH_CLOCK_OR_TRIGGER_MISMATCH")
        self.proof["trigger_utc"] = stamp(TRIGGER)

    def test_proof_using_lastrun_instead_of_nominal_refused(self):
        self.proof["trigger_utc"] = stamp(TRIGGER + timedelta(seconds=33))
        self.refuse("LAUNCH_CLOCK_OR_TRIGGER_MISMATCH", jitter=33)

    def test_lastrun_earlier_than_start_boundary_refused(self):
        self.refuse("LASTRUN_BEFORE_START", task_last_run=TRIGGER - timedelta(days=60))

    def test_late_wrapper_entry_over_300_seconds_refused(self):
        self.assertEqual(self.verify(entry=TRIGGER + timedelta(seconds=300)).trigger_utc, TRIGGER)
        self.refuse("LAUNCH_CLOCK_OR_TRIGGER_MISMATCH", entry=TRIGGER + timedelta(seconds=301))

    def test_forged_early_launch_time_cannot_override_native_creation(self):
        with self.assertRaises(ValueError):
            self.verify(native_start=INSTANT + timedelta(minutes=9))

    def test_forged_scheduled_trigger_cannot_override_native_task(self):
        self.proof["trigger_utc"] = stamp(TRIGGER + timedelta(hours=1))
        with self.assertRaises(ValueError):
            self.verify()

    def test_replayed_task_time_or_unrunning_task_refuses(self):
        with self.assertRaises(ValueError):
            self.verify(task_last_run=TRIGGER - timedelta(hours=1))

    def test_wrong_parent_pid_refuses(self):
        self.proof["wrapper_pid"] = -1
        with self.assertRaises(ValueError):
            self.verify()

    def test_wrong_positive_pid_refuses(self):
        self.proof["wrapper_pid"] = self.pid + 1
        self.refuse("LAUNCH_PARENT_MISMATCH")

    def test_wrong_wrapper_path_refuses(self):
        self.proof["wrapper_path"] = str(Path(evidence.__file__).resolve().parent / "other.ps1")
        self.refuse("LAUNCH_WRAPPER_MISMATCH")

    def test_wrong_proof_digest_or_name_refuses(self):
        raw = json.dumps(self.proof, sort_keys=True, separators=(",", ":")).encode("utf-8")
        folder = self.ledger / "approved-allowances"
        bad_names = ("rollout-launch-" + "0" * 64 + ".json", "rollout-launch-" + "A" * 64 + ".json",
                     "rollout-launch-short.json", "proof.json")
        query = dict(self.query(), last_run=stamp(TRIGGER))
        for name in bad_names:
            path = folder / name
            path.write_bytes(raw)
            with self.subTest(name=name[:24]), \
                    mock.patch.dict(os.environ, {evidence.PROOF_ENV: str(path)}), \
                    mock.patch.object(evidence.os, "getppid", return_value=self.pid), \
                    mock.patch.object(evidence, "_parent_started_utc",
                                      return_value=INSTANT - timedelta(seconds=5)), \
                    mock.patch.object(evidence, "_task_scheduler_query", return_value=query):
                with self.assertRaises(ValueError):
                    evidence.load_verified_launch(self.ledger)

    def test_schema_key_mismatch_refuses(self):
        extra = dict(self.proof, unexpected="x")
        missing = {k: v for k, v in self.proof.items() if k != "wrapper_pid"}
        for label, doc in (("extra", extra), ("missing", missing)):
            with self.subTest(label):
                self.proof = doc
                self.refuse("LAUNCH_PROOF_SCHEMA_INVALID")

    def test_copied_proof_under_wrong_directory_refuses(self):
        with mock.patch.dict(os.environ, {evidence.PROOF_ENV: str(self.ledger / "copied.json")}):
            with self.assertRaises(ValueError):
                evidence.load_verified_launch(self.ledger)

    def test_production_entry_has_no_time_slot_or_test_override(self):
        import inspect
        script = Path(sync.__file__).read_text(encoding="utf-8")
        self.assertNotIn("--launch-time", script)
        self.assertNotIn("--schedule-slot", script)
        self.assertNotIn("--test-launch", script)
        wrapper = Path(evidence.__file__).resolve().parent / "run_production_sealed_refresh.ps1"
        text = wrapper.read_text(encoding="utf-8")
        self.assertLess(text.index("$script:RolloutEntryUtc"), text.index("Invoke-MachinePresealDaily"))
        self.assertLess(text.index("rollout-launch-"), text.index("Enter-V213OperationLock -Owner 'SealedRefresh'"))


    def test_wrapper_derives_nominal_trigger_and_binds_it_not_lastrun(self):
        text = (Path(evidence.__file__).resolve().parent / "run_production_sealed_refresh.ps1").read_text(encoding="utf-8")
        self.assertIn("trigger_utc=$nominalUtc.ToString", text)
        self.assertIn("scheduler_last_run_utc=$lastRunUtc.ToString", text)
        self.assertNotIn("trigger_utc=$lastRunUtc", text)
        for needle in ("ROLLOUT_TRIGGER_COUNT", "ROLLOUT_TRIGGER_KIND", "ROLLOUT_TRIGGER_INTERVAL",
                       "ROLLOUT_TRIGGER_RANDOM_DELAY", "ROLLOUT_LASTRUN_BEFORE_START",
                       "ROLLOUT_START_JITTER_EXCEEDED", "ROLLOUT_TRIGGER_OUTSIDE_WINDOW"):
            self.assertIn(needle, text)
        self.assertNotRegex(text, r"(Register|Set|Start|Stop|Enable|Disable)-ScheduledTask")

if __name__ == "__main__":
    unittest.main()
