"""Native, sandboxed RestorePrevious reverse for metadata the restore deleted (G1 R6, reviewer m4)."""
from __future__ import annotations

import json
import os
from pathlib import Path
import unittest

from tests.test_installer_local_source import GIT, harness
from tests.test_restore_previous_reverse_round5 import RestorePreviousReverseRound5Tests as Base

DELETE_ANCHOR = ("        elseif (Test-Path -LiteralPath $statePath -PathType Leaf) "
                 "{ Remove-Item -LiteralPath $statePath -Force }")
LEFTOVERS = ("v213-previous-" + "a" * 32 + ".json", "v213-previous-" + "b" * 32 + ".json",
             "v213-previous-" + "0" * 32 + ".json")


@unittest.skipUnless(os.name == "nt" and GIT, "Windows PowerShell native restore regression")
class RestorePreviousDeletedMetadataRound6Tests(unittest.TestCase):
    _seed_upgrade = Base._seed_upgrade
    _native = Base._native
    _injected_coordinator = Base._injected_coordinator
    _repository = Base._repository
    _export = Base._export
    _coordinator = Base._coordinator
    _install = Base._install
    _byte_tree = staticmethod(Base._byte_tree)

    def _prepare(self, shell, parent):
        _, runtime, metadata, _, tx = self._seed_upgrade(shell, parent)
        preimage = metadata / ("v213-previous-" + tx + ".json")
        document = json.loads(preimage.read_text(encoding="utf-8"))
        # The preimage lacked a state file while the current install has one: restore must delete it.
        document["state_existed"] = False
        document.pop("state_base64", None)
        preimage.write_text(json.dumps(document), encoding="utf-8", newline="\n")
        leftovers = {}
        for name in LEFTOVERS:
            (metadata / name).write_bytes(("leftover " + name).encode())
            leftovers[name] = (metadata / name).read_bytes()
        return runtime, metadata, tx, leftovers

    def _check_leftovers(self, metadata, leftovers):
        for name, value in leftovers.items():
            self.assertEqual((metadata / name).read_bytes(), value)

    def test_state_deleted_by_restore_is_written_back_exactly_on_later_failure(self):
        shell = "powershell.exe"
        with harness.persistent_fixture("g1r6-deleted-state") as directory:
            parent = Path(directory)
            runtime, metadata, tx, leftovers = self._prepare(shell, parent)
            state = metadata / "v213-runtime-state.json"
            receipt = metadata / "v213-runtime-install-receipt.json"
            before_state, before_receipt = state.read_bytes(), receipt.read_bytes()
            pre_tree = self._byte_tree(runtime)
            injected = self._injected_coordinator(parent, source_anchor=DELETE_ANCHOR, replacement=
                DELETE_ANCHOR + "\n        if (Test-Path -LiteralPath $statePath) { throw 'STATE_NOT_DELETED' }"
                "\n        throw 'SYNTHETIC_AFTER_STATE_DELETE'")
            result = self._native(shell, parent, injected, runtime, tx)
            text = result.stdout + result.stderr
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("SYNTHETIC_AFTER_STATE_DELETE", text)
            self.assertIn("reverse=PASS", text)
            self.assertEqual(state.read_bytes(), before_state)
            self.assertEqual(receipt.read_bytes(), before_receipt)
            self.assertEqual(self._byte_tree(runtime), pre_tree)
            self.assertEqual(json.loads((metadata / "v213-runtime-install.journal.json").read_bytes())["state"], "FINALIZED")
            self._check_leftovers(metadata, leftovers)
            self.assertFalse((parent / ("runtime.replaced." + tx)).exists())

    def test_state_deleted_by_restore_then_third_state_requires_recovery(self):
        shell = "powershell.exe"
        with harness.persistent_fixture("g1r6-deleted-third") as directory:
            parent = Path(directory)
            runtime, metadata, tx, leftovers = self._prepare(shell, parent)
            injected = self._injected_coordinator(parent, source_anchor=DELETE_ANCHOR, replacement=
                DELETE_ANCHOR + "\n        [IO.File]::WriteAllBytes($statePath, [Text.Encoding]::UTF8.GetBytes('THIRD_STATE'))"
                "\n        throw 'SYNTHETIC_THIRD_STATE'")
            result = self._native(shell, parent, injected, runtime, tx)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("reverse=RECOVERY_REQUIRED", result.stdout + result.stderr)
            self.assertEqual((metadata / "v213-runtime-state.json").read_bytes(), b"THIRD_STATE")
            self.assertEqual(json.loads((metadata / "v213-runtime-install.journal.json").read_bytes())["state"], "RESTORE_INTENT")
            self._check_leftovers(metadata, leftovers)

    def test_receipt_replaced_by_restore_then_state_write_failure_reverses_with_leftovers(self):
        shell = "powershell.exe"
        with harness.persistent_fixture("g1r6-replaced-receipt") as directory:
            parent = Path(directory)
            _, runtime, metadata, _, tx = self._seed_upgrade(shell, parent)
            leftovers = {}
            for name in LEFTOVERS:
                (metadata / name).write_bytes(("leftover " + name).encode())
                leftovers[name] = (metadata / name).read_bytes()
            receipt = metadata / "v213-runtime-install-receipt.json"
            state = metadata / "v213-runtime-state.json"
            before_receipt, before_state = receipt.read_bytes(), state.read_bytes()
            pre_tree = self._byte_tree(runtime)
            anchor = "        Write-V213BytesAtomic $receiptPath $receiptBytes"
            injected = self._injected_coordinator(parent, source_anchor=anchor, replacement=
                anchor + "\n        if ((Get-V213Sha256Bytes (Read-V213Bytes $receiptPath)) -eq (Get-V213Sha256Bytes $currentReceipt))"
                " { throw 'RECEIPT_NOT_REPLACED' }\n        throw 'SYNTHETIC_AFTER_RECEIPT_REPLACE'")
            result = self._native(shell, parent, injected, runtime, tx)
            text = result.stdout + result.stderr
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("SYNTHETIC_AFTER_RECEIPT_REPLACE", text)
            self.assertIn("reverse=PASS", text)
            self.assertEqual(receipt.read_bytes(), before_receipt)
            self.assertEqual(state.read_bytes(), before_state)
            self.assertEqual(self._byte_tree(runtime), pre_tree)
            self._check_leftovers(metadata, leftovers)


del Base  # imported only for its helpers; do not re-run the round-5 tests here


if __name__ == "__main__":
    unittest.main()
