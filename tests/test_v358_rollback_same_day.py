"""v3.5.8 same-day rollback: the cadence state a v3.5.8 runtime reserved (102 tries per slot) must be readable by the restored runtime.

The oracle is the real v3.5.7 scripts/v342_cadence.py (tests/fixtures/frozen-v357/, byte copy of c2b3275d), never the tree under test.
Offline: temp dirs only."""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tools/golive"))

import v342_cadence as head_cadence  # noqa: E402
import v342_rollback_state as rb  # noqa: E402

FROZEN = ROOT / "tests/fixtures/frozen-v357/v342_cadence.py"
HELPER = ROOT / "tools/golive/v342_rollback_state.py"
PS1 = (ROOT / "tools/golive/v342.ps1").read_text(encoding="utf-8")


def now() -> datetime:
    return datetime.now(timezone.utc)


class SameDayRollbackToV357(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.root = base / "V213Runtime"
        self.state = self.root / "data" / "v342-publication" / "cadence-state.json"
        self.state.parent.mkdir(parents=True)
        self.target = base / "restored" / "scripts"             # the restored runtime's scripts: v3.5.7 cadence + a ledger that knows cap 600
        self.target.mkdir(parents=True)
        (self.target / "v342_cadence.py").write_bytes(FROZEN.read_bytes())
        (self.target / "v342_put_ledger.py").write_text("LEGACY_CAPS = frozenset({240})\n", encoding="utf-8")
        spec = importlib.util.spec_from_file_location("frozen_v357_cadence", FROZEN)
        self.v357 = importlib.util.module_from_spec(spec)
        sys.path.insert(0, str(ROOT / "scripts"))
        spec.loader.exec_module(self.v357)

    def write_state(self, slots, per_slot):
        doc = {"schema": "V342_SEC_CADENCE_V1", "utc_day": now().strftime("%Y-%m-%d"), "scheduled_slots": slots, "recovery_count": 0,
               "reserved_tries": len(slots) * per_slot}
        self.state.write_text(json.dumps(doc, sort_keys=True, separators=(",", ":")), encoding="utf-8")

    def helper(self, *extra):
        done = subprocess.run([sys.executable, "-B", str(HELPER), "rollback-state", "--runtime-root", str(self.root),
                               "--scripts-dir", str(ROOT / "scripts"), *extra], capture_output=True, text=True, timeout=60)
        return done

    def test_the_figures_the_test_relies_on(self):
        self.assertEqual((head_cadence.PUTS_PER_CYCLE, self.v357.PUTS_PER_CYCLE), (102, 96))

    def test_v358_state_is_unreadable_by_v357_and_the_rollback_makes_it_readable(self):
        self.write_state([1, 9], 102)
        with self.assertRaisesRegex(self.v357.CadenceDenied, "CADENCE_LEDGER_INVALID"):
            self.v357.read_state(self.state, now())               # the bug: a same-day rollback left 102 per slot
        done = self.helper("--target-scripts-dir", str(self.target))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout), {"cadence": "REWRITTEN", "ledger": "KEPT_CAP600"})
        got = self.v357.read_state(self.state, now())              # v3.5.7 validator passes
        self.assertEqual((got["scheduled_slots"], got["reserved_tries"]), ([1, 9], 2 * 96))
        self.assertEqual(head_cadence.read_state(self.state, now())["reserved_tries"], 2 * 102)   # and a later forward lift is accepted again

    def test_recovery_attempts_count_too_and_a_state_already_at_96_is_left_alone(self):
        doc = {"schema": "V342_SEC_CADENCE_V1", "utc_day": now().strftime("%Y-%m-%d"), "scheduled_slots": [1], "recovery_count": 1, "reserved_tries": 204}
        self.state.write_text(json.dumps(doc, sort_keys=True, separators=(",", ":")), encoding="utf-8")
        self.assertEqual(json.loads(self.helper("--target-scripts-dir", str(self.target)).stdout)["cadence"], "REWRITTEN")
        self.assertEqual(self.v357.read_state(self.state, now())["reserved_tries"], 2 * 96)
        before = self.state.read_bytes()
        self.assertEqual(json.loads(self.helper("--target-scripts-dir", str(self.target)).stdout)["cadence"], "UNCHANGED")
        self.assertEqual(self.state.read_bytes(), before)

    def test_a_day_with_no_spent_slot_is_unchanged_not_rewritten(self):
        doc = {"schema": "V342_SEC_CADENCE_V1", "utc_day": now().strftime("%Y-%m-%d"), "scheduled_slots": [], "recovery_count": 0, "reserved_tries": 0}
        self.state.write_text(json.dumps(doc, sort_keys=True, separators=(",", ":")), encoding="utf-8")
        before = self.state.read_bytes()
        self.assertEqual(json.loads(self.helper("--target-scripts-dir", str(self.target)).stdout)["cadence"], "UNCHANGED")   # 0 in (0,) used to report REWRITTEN
        self.assertEqual(self.state.read_bytes(), before)

    def test_a_v358_target_keeps_102_and_a_v344_style_call_still_goes_to_60(self):
        self.write_state([1], 102)
        (self.target / "v342_cadence.py").write_bytes((ROOT / "scripts/v342_cadence.py").read_bytes())
        self.assertEqual(json.loads(self.helper("--target-scripts-dir", str(self.target)).stdout)["cadence"], "UNCHANGED")
        self.assertEqual(json.loads(self.state.read_text(encoding="utf-8"))["reserved_tries"], 102)
        done = self.helper()                                         # no target given: the unchanged v3.4.4 behaviour (ledger absent here)
        self.assertEqual(json.loads(done.stdout), {"cadence": "REWRITTEN", "ledger": "ABSENT"})
        self.assertEqual(json.loads(self.state.read_text(encoding="utf-8"))["reserved_tries"], 60)

    def test_an_unreadable_target_cadence_fails_closed(self):
        self.write_state([1], 102)
        (self.target / "v342_cadence.py").write_text("PUTS_PER_CYCLE = 'x'\n", encoding="utf-8")
        done = self.helper("--target-scripts-dir", str(self.target))
        self.assertEqual(done.returncode, 1)
        self.assertEqual(json.loads(self.state.read_text(encoding="utf-8"))["reserved_tries"], 102)

    def test_do_rollback_no_longer_skips_the_state_helper_for_a_cap600_runtime(self):
        do_rollback = PS1[PS1.index("function Do-Rollback {"):PS1.index("# ---------------------------------------------------------------- Verify")]
        self.assertNotIn("skipped_restored_runtime_reads_cap600", do_rollback)
        self.assertIn("Invoke-RollbackStateDowngrade $dgScripts", do_rollback)
        helper_fn = PS1[PS1.index("function Invoke-RollbackStateDowngrade"):PS1.index("function Ledger-Cmd")]
        self.assertIn("'--target-scripts-dir'", helper_fn)


if __name__ == "__main__":
    unittest.main()
