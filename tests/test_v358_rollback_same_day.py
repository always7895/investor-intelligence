"""v3.5.8 same-day rollback: cadence state reserved by v3.5.8 must remain readable after rollback to frozen v3.5.7."""
from __future__ import annotations
import importlib.util, json, subprocess, sys, tempfile, unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]; sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "tools/golive")]
import v342_cadence as head_cadence, v342_rollback_state as rb  # noqa: E402
FROZEN, HELPER, PS1 = ROOT / "tests/fixtures/frozen-v357/v342_cadence.py", ROOT / "tools/golive/v342_rollback_state.py", (ROOT / "tools/golive/v342.ps1").read_text(encoding="utf-8")
now = lambda: datetime.now(timezone.utc)

class SameDayRollbackToV357(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); base = Path(self.tmp.name)
        self.root, self.target = base / "V213Runtime", base / "restored" / "scripts"
        self.state = self.root / "data" / "v342-publication" / "cadence-state.json"; self.state.parent.mkdir(parents=True); self.target.mkdir(parents=True)
        (self.target / "v342_cadence.py").write_bytes(FROZEN.read_bytes())
        (self.target / "v342_put_ledger.py").write_text("LEGACY_CAPS = frozenset({240})\n", encoding="utf-8")
        spec = importlib.util.spec_from_file_location("frozen_v357_cadence", FROZEN); self.v357 = importlib.util.module_from_spec(spec); sys.path.insert(0, str(ROOT / "scripts")); spec.loader.exec_module(self.v357)
    def write_state(self, slots, per_slot, recovery=0, reserved=None):
        doc = {"schema": "V342_SEC_CADENCE_V1", "utc_day": now().strftime("%Y-%m-%d"), "scheduled_slots": slots, "recovery_count": recovery, "reserved_tries": len(slots) * per_slot if reserved is None else reserved}
        self.state.write_text(json.dumps(doc, sort_keys=True, separators=(",", ":")), encoding="utf-8")
    def helper(self, *extra):
        return subprocess.run([sys.executable, "-B", str(HELPER), "rollback-state", "--runtime-root", str(self.root), "--scripts-dir", str(ROOT / "scripts"), *extra], capture_output=True, text=True, timeout=60)

    def test_figures_and_v358_to_v357_and_recovery_and_empty_slot(self):
        self.assertEqual((head_cadence.PUTS_PER_CYCLE, self.v357.PUTS_PER_CYCLE), (102, 96))
        self.write_state([1, 9], 102)
        with self.assertRaisesRegex(self.v357.CadenceDenied, "CADENCE_LEDGER_INVALID"): self.v357.read_state(self.state, now())
        done = self.helper("--target-scripts-dir", str(self.target)); self.assertEqual((done.returncode, json.loads(done.stdout)), (0, {"cadence": "REWRITTEN", "ledger": "KEPT_CAP600"}))
        got = self.v357.read_state(self.state, now())
        self.assertEqual((got["scheduled_slots"], got["reserved_tries"], head_cadence.read_state(self.state, now())["reserved_tries"]), ([1, 9], 2 * 96, 2 * 102))
        self.write_state([1], 0, recovery=1, reserved=204)
        self.assertEqual((json.loads(self.helper("--target-scripts-dir", str(self.target)).stdout)["cadence"], self.v357.read_state(self.state, now())["reserved_tries"]), ("REWRITTEN", 2 * 96))
        before = self.state.read_bytes()
        self.assertEqual((json.loads(self.helper("--target-scripts-dir", str(self.target)).stdout)["cadence"], self.state.read_bytes()), ("UNCHANGED", before))
        self.write_state([], 0, recovery=0, reserved=0); before2 = self.state.read_bytes()
        self.assertEqual((json.loads(self.helper("--target-scripts-dir", str(self.target)).stdout)["cadence"], self.state.read_bytes()), ("UNCHANGED", before2))

    def test_v358_target_v344_call_unreadable_and_do_rollback_ps1(self):
        self.write_state([1], 102); (self.target / "v342_cadence.py").write_bytes((ROOT / "scripts/v342_cadence.py").read_bytes())
        self.assertEqual((json.loads(self.helper("--target-scripts-dir", str(self.target)).stdout)["cadence"], json.loads(self.state.read_text(encoding="utf-8"))["reserved_tries"]), ("UNCHANGED", 102))
        done = self.helper()
        self.assertEqual((json.loads(done.stdout), json.loads(self.state.read_text(encoding="utf-8"))["reserved_tries"]), ({"cadence": "REWRITTEN", "ledger": "ABSENT"}, 60))
        self.write_state([1], 102); (self.target / "v342_cadence.py").write_text("PUTS_PER_CYCLE = 'x'\n", encoding="utf-8")
        self.assertEqual((self.helper("--target-scripts-dir", str(self.target)).returncode, json.loads(self.state.read_text(encoding="utf-8"))["reserved_tries"]), (1, 102))
        do_rb = PS1[PS1.index("function Do-Rollback {"):PS1.index("# ---------------------------------------------------------------- Verify")]
        self.assertNotIn("skipped_restored_runtime_reads_cap600", do_rb); self.assertIn("Invoke-RollbackStateDowngrade $dgScripts", do_rb)
        self.assertIn("'--target-scripts-dir'", PS1[PS1.index("function Invoke-RollbackStateDowngrade"):PS1.index("function Ledger-Cmd")])

if __name__ == "__main__": unittest.main()
