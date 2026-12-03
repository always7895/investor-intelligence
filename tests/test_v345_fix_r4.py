"""T02 FIX R4: reinstall after Rollback. The ledger path (cap 240 + day-named .bak -> init migrates to 600) is fine; the L1 failure was a
transient ERROR_NO_SYSTEM_RESOURCES from ExtractToFile, now retried. Offline temp dirs only."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tools/golive"))

import ranking_write_policy as policy  # noqa: E402
import v342_put_ledger as ledger  # noqa: E402
import v342_rollback_state as rb  # noqa: E402


class ReinstallAfterRollbackLedger(unittest.TestCase):
    def test_downgraded_ledger_with_day_bak_migrates_back_to_600(self):
        now = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "V342State" / "put-ledger.json"
            path.parent.mkdir()
            doc = {"schema": ledger.LEDGER_SCHEMA, "utc_day": "2026-11-28", "used": 300, "cap": 600}
            path.write_bytes(json.dumps(doc, sort_keys=True, separators=(",", ":")).encode())
            self.assertEqual(rb.downgrade_ledger(policy, path), "DOWNGRADED")
            bak = path.with_name("put-ledger.json.cap-600.2026-11-28.bak")
            self.assertTrue(bak.exists())
            self.assertEqual(json.loads(path.read_text())["cap"], 240)
            self.assertEqual(ledger.init(path, now), "EXISTS")          # what the installer runs after the swap
            got = json.loads(path.read_text())
            self.assertEqual((got["cap"], got["used"], got["utc_day"]), (600, 240, "2026-11-28"))
            self.assertEqual(ledger.peek(path, now)["cap"], 600)       # Verify ledger_sane
            self.assertTrue(path.with_name("put-ledger.json.cap-240.2026-11-28.bak").exists())


class ExpandZipRetry(unittest.TestCase):
    def test_retries_only_no_system_resources_ioexception(self):
        ps1 = (ROOT / "tools/golive/v342.ps1").read_text(encoding="utf-8")
        i = ps1.index("function Expand-Zip")
        body = ps1[i:ps1.index("function Invoke-RollbackStateDowngrade")]
        self.assertIn("catch [IO.IOException]", body)
        self.assertIn("Insufficient system resources", body)
        self.assertIn("ExtractToFile($e, $target, $false)", body)       # still never overwrites


if __name__ == "__main__":
    unittest.main()
