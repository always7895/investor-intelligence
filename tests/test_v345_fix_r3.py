"""T02 FIX R3 tests (real go-live L1 run on package a2226186): unchanged ranking uploads no blobs, wrapper rollback uses the kit helper,
collector task name follows the TaskName prefix, flag gate classification. Offline: temp dirs, no network, no scheduled tasks."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import v342_cycle as cycle  # noqa: E402

PS1 = (ROOT / "tools/golive/v342.ps1").read_text(encoding="utf-8")


class NoChangeSkipsBlobUpload(unittest.TestCase):
    def _run_dir(self, tmp):
        run = Path(tmp) / "20261128T010500Z-aaaaaaaaaaaa"
        run.mkdir()
        (run / "objects.json").write_text("{}", encoding="utf-8")
        (run / "pointer.raw.json").write_text(json.dumps({"run_id": "R1"}), encoding="utf-8")
        return run

    def _decide(self, due, core="R1", previous=True, candidate=True):
        with tempfile.TemporaryDirectory() as tmp:
            run = self._run_dir(tmp)
            with mock.patch.object(cycle.products, "parts", return_value={"core_run_id": core}), \
                    mock.patch.object(cycle.carry, "ranking_from_objects", return_value={"x": 1} if candidate else None), \
                    mock.patch.object(cycle.carry, "confirmed_snapshot", return_value={"ranking": {"y": 1}} if previous else None), \
                    mock.patch.object(cycle.write_policy, "publication_due", return_value=due):
                return cycle.would_retain_no_change(run)

    def test_no_change_inside_heartbeat_is_retained(self):
        self.assertTrue(self._decide("NO_CHANGE"))

    def test_any_other_decision_or_missing_state_uploads(self):
        self.assertFalse(self._decide("HEARTBEAT"))
        self.assertFalse(self._decide("CHANGED"))
        self.assertFalse(self._decide("NO_CHANGE", previous=False))
        self.assertFalse(self._decide("NO_CHANGE", candidate=False))
        self.assertFalse(self._decide("NO_CHANGE", core="OTHER"))

    def test_unreadable_run_never_skips(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse(cycle.would_retain_no_change(Path(tmp) / "missing"))

    def test_cycle_wires_the_check_before_the_blob_upload(self):
        text = (ROOT / "scripts/v342_cycle.py").read_text(encoding="utf-8")
        self.assertLess(text.index("if would_retain_no_change(run):"), text.index("upload_option_blobs(root,run):"))


class WrapperContract(unittest.TestCase):
    def test_downgrade_helper_comes_from_the_kit_and_is_never_skipped(self):
        self.assertIn("$KitScriptsDir", PS1)
        self.assertNotIn("skipped_no_runtime_scripts", PS1)
        self.assertIn("V342W_ROLLBACK_STATE_MODULE_MISSING", PS1)
        self.assertIn("$dgScripts = @($KitScriptsDir)", PS1)

    def test_collector_task_name_follows_the_task_prefix(self):
        self.assertIn("-not $PSBoundParameters.ContainsKey('CollectorTaskName') -and $TaskName -cne 'InvestorIntelligenceSealedFreshness'", PS1)
        self.assertIn("$CollectorTaskName = $TaskName + '-collect'", PS1)

    def test_flag_gate_classifies_the_v343_v344_switches(self):
        policy = json.loads((ROOT / "tests/golive/flag-policy.json").read_text(encoding="utf-8"))
        for name in ("V343_OPTIONS_DISABLED", "V344_MACRO_DISABLED"):
            self.assertEqual(policy["names"][name]["class"], "optional_step_skip")
        self.assertIn("optional_step_skip", policy["classes"])


if __name__ == "__main__":
    unittest.main()
