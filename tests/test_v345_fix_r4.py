"""T02 FIX R4: reinstall after Rollback."""
from __future__ import annotations
import json, sys, tempfile, unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT / "scripts")); sys.path.insert(0, str(ROOT / "tools/golive"))
import ranking_write_policy as policy, v342_put_ledger as ledger, v342_rollback_state as rb  # noqa: E402

class ReinstallAfterRollbackLedger(unittest.TestCase):
    def test_downgraded_ledger_with_day_bak_migrates_back_to_600(self):
        now = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "V342State" / "put-ledger.json"; path.parent.mkdir()
            path.write_bytes(json.dumps({"schema": ledger.LEDGER_SCHEMA, "utc_day": "2026-11-28", "used": 300, "cap": 600}, sort_keys=True, separators=(",", ":")).encode())
            self.assertEqual(rb.downgrade_ledger(policy, path), "DOWNGRADED")
            self.assertTrue(path.with_name("put-ledger.json.cap-600.2026-11-28.bak").exists())
            self.assertEqual((json.loads(path.read_text())["cap"], ledger.init(path, now)), (240, "EXISTS"))
            got = json.loads(path.read_text())
            self.assertEqual((got["cap"], got["used"], got["utc_day"], ledger.peek(path, now)["cap"]), (600, 240, "2026-11-28", 600))
            self.assertTrue(path.with_name("put-ledger.json.cap-240.2026-11-28.bak").exists())

class ExpandZipRetry(unittest.TestCase):
    def test_retries_only_no_system_resources_ioexception(self):
        ps1 = (ROOT / "tools/golive/v342.ps1").read_text(encoding="utf-8")
        body = ps1[ps1.index("function Expand-Zip"):ps1.index("function Invoke-RollbackStateDowngrade")]
        for s in ("catch [IO.IOException]", "Insufficient system resources", "ExtractToFile($e, $target, $false)"): self.assertIn(s, body)

if __name__ == "__main__": unittest.main()
