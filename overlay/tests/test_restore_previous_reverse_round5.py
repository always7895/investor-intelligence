"""Native, sandboxed RestorePrevious reverse-path regression for the G1 R5 ruling."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import unittest

from tests.test_installer_local_source import (
    ROOT, GIT, LocalSourceInstallTests, git, harness
)


@unittest.skipUnless(os.name == "nt" and GIT, "Windows PowerShell native restore regression")
class RestorePreviousReverseRound5Tests(unittest.TestCase):
    _repository = LocalSourceInstallTests._repository
    _export = LocalSourceInstallTests._export
    _coordinator = LocalSourceInstallTests._coordinator
    _install = LocalSourceInstallTests._install
    _byte_tree = staticmethod(LocalSourceInstallTests._byte_tree)

    def _seed_upgrade(self, shell, parent):
        repo = self._repository(parent)
        runtime = parent / "runtime"
        export_a = self._export(shell, repo, parent / "export-a")
        first = self._install(shell, parent, export_a, repo, runtime)
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        marker = repo / "docs/R5_SYNTHETIC_SECOND_VERSION.md"
        marker.parent.mkdir(exist_ok=True)
        marker.write_text("synthetic later version\n", encoding="utf-8")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "synthetic-next")
        export_b = self._export(shell, repo, parent / "export-b")
        second = self._install(shell, parent, export_b, repo, runtime)
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        metadata = parent / "local/InvestorIntelligence"
        tx = json.loads((metadata / "v213-runtime-install.journal.json").read_text(encoding="utf-8"))["transaction_id"]
        return repo, runtime, metadata, export_b, tx

    def _native(self, shell, parent, coordinator, runtime, transaction, *, driver=None, target=None):
        exe = dict(harness.required_hosts())[shell]
        env = harness.isolated_environment(parent, exe)
        env["PATH"] = os.pathsep.join((env["PATH"], str(Path(GIT).parent)))
        env["V213_TEST_MUTEX_MUST_BE_ISOLATED"] = "1"
        env["FIX_COORD"] = str(coordinator)
        env["FIX_RUNTIME"] = str(runtime)
        env["FIX_TX"] = transaction
        env["FIX_MUTEX"] = "Local\\G1_R5_Restore_Reverse_Test"
        if target is not None:
            env["FIX_TARGET"] = str(target)
        if driver is not None:
            command = [exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", driver]
        else:
            command = harness.isolated_installer_command(
                exe, coordinator, "-RuntimeRoot", str(runtime), "-RestorePrevious", transaction
            )
        return subprocess.run(command, cwd=parent, env=env, capture_output=True,
                              encoding="utf-8", errors="replace", timeout=300)

    def _injected_coordinator(self, parent, *, source_anchor, replacement):
        injected = parent / "r5-fault-injected"
        injected.mkdir()
        for name in ("v213_runtime_install_coordinator.ps1", "v213_runtime_restore_previous.ps1",
                     "v213_operation_lock.ps1"):
            shutil.copyfile(ROOT / "scripts" / name, injected / name)
        target = injected / "v213_runtime_restore_previous.ps1"
        text = target.read_text(encoding="utf-8")
        self.assertEqual(text.count(source_anchor), 1)
        target.write_text(text.replace(source_anchor, replacement, 1), encoding="utf-8", newline="\n")
        return injected / "v213_runtime_install_coordinator.ps1"

    def test_locked_state_then_receipt_reverse_pass_and_retry_install(self):
        shell, executable = next((name, exe) for name, exe in harness.required_hosts() if name == "powershell.exe")
        driver = r"""
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
function Get-ScheduledTask { throw 'SCHEDULER_QUERY_FORBIDDEN' }
$held=[IO.File]::Open($env:FIX_TARGET,[IO.FileMode]::Open,[IO.FileAccess]::Read,[IO.FileShare]::Read)
try {
    & $env:FIX_COORD -RuntimeRoot $env:FIX_RUNTIME -RestorePrevious $env:FIX_TX -OperationMutexName $env:FIX_MUTEX -TaskStateProvider { @() }
    throw 'UNEXPECTED_RESTORE_SUCCESS'
} catch {
    if ($_.Exception.Message -notmatch '^RUNTIME_RESTORE_FAILED;failure=[A-Z0-9_]+;reverse=PASS$') { throw 'REVERSE_NOT_VERIFIED' }
    Write-Output 'NATIVE_RESTORE_REVERSE_PASS'
} finally { $held.Dispose() }
"""
        for file in ("v213-runtime-state.json", "v213-runtime-install-receipt.json"):
            with self.subTest(metadata=file), harness.persistent_fixture("g1r5-reverse-lock") as directory:
                parent = Path(directory)
                repo, runtime, metadata, export, tx = self._seed_upgrade(shell, parent)
                pre_tree = self._byte_tree(runtime)
                before_state = (metadata / "v213-runtime-state.json").read_bytes()
                before_receipt = (metadata / "v213-runtime-install-receipt.json").read_bytes()
                attempted = self._native(shell, parent, ROOT / "scripts/v213_runtime_install_coordinator.ps1",
                                         runtime, tx, driver=driver, target=metadata / file)
                self.assertEqual(attempted.returncode, 0, attempted.stdout + attempted.stderr)
                self.assertIn("NATIVE_RESTORE_REVERSE_PASS", attempted.stdout)
                self.assertEqual(json.loads((metadata / "v213-runtime-install.journal.json").read_bytes())["state"], "FINALIZED")
                self.assertEqual(self._byte_tree(runtime), pre_tree)
                self.assertEqual((metadata / "v213-runtime-state.json").read_bytes(), before_state)
                self.assertEqual((metadata / "v213-runtime-install-receipt.json").read_bytes(), before_receipt)
                self.assertFalse((parent / ("runtime.replaced." + tx)).exists())
                self.assertTrue((parent / ("runtime.old." + tx)).is_dir())
                retry = self._coordinator(shell, parent, "-RuntimeRoot", str(runtime), "-RestorePrevious", tx)
                self.assertEqual(retry.returncode, 0, retry.stdout + retry.stderr)
                self.assertEqual(json.loads((metadata / "v213-runtime-install.journal.json").read_bytes())["state"], "RESTORED_PREVIOUS")
                new_install = self._install(shell, parent, export, repo, runtime)
                self.assertEqual(new_install.returncode, 0, new_install.stdout + new_install.stderr)

    def test_absent_current_state_is_removed_during_reverse(self):
        shell = "powershell.exe"
        with harness.persistent_fixture("g1r5-absent-state") as directory:
            parent = Path(directory)
            _, runtime, metadata, _, tx = self._seed_upgrade(shell, parent)
            state = metadata / "v213-runtime-state.json"
            state.unlink()
            original_receipt = (metadata / "v213-runtime-install-receipt.json").read_bytes()
            pre_tree = self._byte_tree(runtime)
            anchor = "        if ($null -ne $stateBytes) { Write-V213BytesAtomic $statePath $stateBytes }"
            injected = self._injected_coordinator(parent, source_anchor=anchor, replacement=
                anchor + "\n        throw 'SYNTHETIC_AFTER_STATE_WRITE'")
            result = self._native(shell, parent, injected, runtime, tx)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("reverse=PASS", result.stdout + result.stderr)
            self.assertFalse(state.exists())
            self.assertEqual((metadata / "v213-runtime-install-receipt.json").read_bytes(), original_receipt)
            self.assertEqual(self._byte_tree(runtime), pre_tree)
            self.assertEqual(json.loads((metadata / "v213-runtime-install.journal.json").read_bytes())["state"], "FINALIZED")

    def test_unknown_third_state_requires_recovery(self):
        shell = "powershell.exe"
        with harness.persistent_fixture("g1r5-reverse-third") as directory:
            parent = Path(directory)
            _, runtime, metadata, _, tx = self._seed_upgrade(shell, parent)
            anchor = "        Write-V213BytesAtomic $receiptPath $receiptBytes"
            injected = self._injected_coordinator(parent, source_anchor=anchor, replacement=
                anchor + "\n        [IO.File]::WriteAllBytes($statePath, [Text.Encoding]::UTF8.GetBytes('THIRD_STATE'))" +
                "\n        throw 'SYNTHETIC_AFTER_RECEIPT_WRITE'")
            result = self._native(shell, parent, injected, runtime, tx)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("reverse=RECOVERY_REQUIRED", result.stdout + result.stderr)
            self.assertEqual(json.loads((metadata / "v213-runtime-install.journal.json").read_bytes())["state"], "RESTORE_INTENT")
            self.assertEqual((metadata / "v213-runtime-state.json").read_bytes(), b"THIRD_STATE")
            retry = self._coordinator(shell, parent, "-RuntimeRoot", str(runtime), "-RestorePrevious", tx)
            self.assertNotEqual(retry.returncode, 0)
            self.assertIn("RESTORE_NOT_LATEST_TRANSACTION", retry.stdout + retry.stderr)


if __name__ == "__main__":
    unittest.main()
