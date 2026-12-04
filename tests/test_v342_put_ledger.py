"""C2: UTC-day PUT ledger, enable file and sync PUT gate (offline)."""
from __future__ import annotations
import inspect, json, os, shutil, subprocess, sys, unittest
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ranking_write_policy as policy, sync_sealed_snapshot_kv as sync, v342_clock as clock, v342_put_ledger as pl  # noqa: E402
NOW = datetime(2026, 11, 24, 1, 2, tzinfo=timezone.utc)

class LedgerBase(unittest.TestCase):
    def setUp(self):
        self.sandbox = TemporaryDirectory(); self.addCleanup(self.sandbox.cleanup)
        self.root = Path(self.sandbox.name) / "V213Runtime"
        (self.root / "scripts").mkdir(parents=True); (self.root / "scripts/v342_put_ledger.py").write_text("#", encoding="utf-8")
        self.path = pl.ledger_path(self.root)
    def write(self, **over):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({"schema": pl.LEDGER_SCHEMA, "utc_day": "2026-11-24", "used": 0, "cap": pl.DAY_CAP, **over}), encoding="utf-8")
    def used(self): return json.loads(self.path.read_text(encoding="utf-8"))["used"]
    def write_canon(self, doc):
        raw = json.dumps(doc, sort_keys=True, separators=(",", ":")); self.path.parent.mkdir(parents=True, exist_ok=True); self.path.write_text(raw, encoding="utf-8"); return raw

class PutLedgerTests(LedgerBase):
    def test_state_and_reserve_counting_and_limits(self):
        self.assertEqual(pl.state_dir(self.root), self.root.parent / "V342State")
        self.assertEqual((pl.DAY_LIMIT, pl.DAY_CAP), (549, 600))
        pl.init(self.path, NOW)
        for expected in (1, 2, 3): self.assertTrue(pl.reserve(self.path, NOW)); self.assertEqual(self.used(), expected)
        self.write(used=pl.DAY_LIMIT - 1); self.assertTrue(pl.reserve(self.path, NOW)); self.assertEqual(self.used(), pl.DAY_LIMIT)
        for used in (pl.DAY_LIMIT, pl.DAY_CAP):
            self.write(used=used); self.assertFalse(pl.reserve(self.path, NOW)); self.assertEqual(self.used(), used)
    def test_legacy_cap_240_migrations_and_future_refusal(self):
        old_raw = self.write_canon({"schema": pl.LEDGER_SCHEMA, "utc_day": "2026-11-24", "used": 42, "cap": 240})
        doc = pl.read(self.path, NOW); self.assertEqual((doc["used"], doc["cap"]), (42, pl.DAY_CAP))
        backup = self.path.with_name(f"{self.path.name}.cap-240.2026-11-24.bak")
        self.assertTrue(backup.is_file()); self.assertEqual(backup.read_text(encoding="utf-8"), old_raw)
        disk = json.loads(self.path.read_text(encoding="utf-8")); self.assertEqual((disk["used"], disk["cap"]), (42, pl.DAY_CAP))
        self.assertTrue(pl.reserve(self.path, NOW)); self.assertEqual(self.used(), 43); self.assertEqual(backup.read_text(encoding="utf-8"), old_raw)
        self.write_canon({"schema": pl.LEDGER_SCHEMA, "utc_day": "2026-11-23", "used": 180, "cap": 240})
        doc2 = pl.read(self.path, NOW); self.assertEqual((doc2["utc_day"], doc2["used"], doc2["cap"]), ("2026-11-24", 0, pl.DAY_CAP))
        self.assertTrue(self.path.with_name(f"{self.path.name}.cap-240.2026-11-23.bak").is_file())
        self.assertTrue(pl.reserve(self.path, NOW)); self.assertEqual(self.used(), 1)
        backup.unlink(missing_ok=True); self.path.with_name(f"{self.path.name}.cap-240.2026-11-23.bak").unlink(missing_ok=True)
        fut = self.write_canon({"schema": pl.LEDGER_SCHEMA, "utc_day": "2026-11-25", "used": 0, "cap": 240})
        with self.assertRaisesRegex(pl.LedgerDenied, "PUT_LEDGER_CLOCK_REGRESSION"): pl.read(self.path, NOW)
        self.assertEqual(self.path.read_text(encoding="utf-8"), fut); self.assertFalse(list(self.path.parent.glob(self.path.name + ".cap-*.bak")))
    def test_no_refund_missing_and_corrupt_ledgers(self):
        pl.init(self.path, NOW); self.assertTrue(pl.reserve(self.path, NOW))
        self.assertFalse(any(hasattr(pl, n) for n in ("release", "refund", "unreserve"))); self.assertEqual(self.used(), 1)
        self.path.unlink()
        self.assertFalse(pl.reserve(self.path, NOW)); self.assertFalse(self.path.exists())
        with self.assertRaisesRegex(pl.LedgerDenied, "PUT_LEDGER_MISSING"): pl.read(self.path, NOW)
        cases = ['{"schema":', '[]', '{"schema":"V342_UTC_DAY_PUT_LEDGER_V1","utc_day":"2026-11-24","used":0,"cap":240,"x":1}',
                 '{"schema":"V342_UTC_DAY_PUT_LEDGER_V1","utc_day":"2026-11-24","used":0,"cap":999}', '{"schema":"V342_UTC_DAY_PUT_LEDGER_V1","utc_day":"2026-11-24","used":-1,"cap":240}',
                 '{"schema":"V342_UTC_DAY_PUT_LEDGER_V1","utc_day":"2026-11-24","used":true,"cap":240}', '{"schema":"V342_UTC_DAY_PUT_LEDGER_V1","utc_day":"2026-02-30","used":0,"cap":240}',
                 '{"schema":"V342_UTC_DAY_PUT_LEDGER_V1","utc_day":"2026-11-24","used":1,"used":0,"cap":240}', '{"schema":"V342_UTC_DAY_PUT_LEDGER_V1","utc_day":"2026-11-24","used":241,"cap":240}', " " * 2000]
        self.path.parent.mkdir(parents=True, exist_ok=True)
        for text in cases: self.path.write_text(text, encoding="utf-8"); self.assertFalse(pl.reserve(self.path, NOW), text[:60]); self.assertEqual(self.path.read_text(encoding="utf-8"), text)
    def test_clock_regression_utc_rollover_and_symlink(self):
        self.write(utc_day="2026-11-25", used=0); self.assertFalse(pl.reserve(self.path, NOW))
        with self.assertRaisesRegex(pl.LedgerDenied, "PUT_LEDGER_CLOCK_REGRESSION"): pl.read(self.path, NOW)
        self.write(utc_day="2026-11-24", used=pl.DAY_CAP); self.assertFalse(pl.reserve(self.path, NOW))
        self.assertTrue(pl.reserve(self.path, datetime(2026, 11, 25, 0, 0, 1, tzinfo=timezone.utc)))
        doc = json.loads(self.path.read_text(encoding="utf-8")); self.assertEqual((doc["utc_day"], doc["used"]), ("2026-11-25", 1))
        self.assertFalse(pl.reserve(self.path, NOW)); self.assertEqual(self.used(), 1)
        target = Path(self.sandbox.name) / "elsewhere.json"; target.write_text("x", encoding="utf-8"); self.path.unlink()
        try: os.symlink(str(target), str(self.path))
        except (OSError, NotImplementedError): self.skipTest("symlink unavailable")
        self.assertFalse(pl.reserve(self.path, NOW))

class InstallDayInitTests(LedgerBase):
    def test_init_reinstall_rollback_and_invalid_guards(self):
        self.assertEqual(pl.init(self.path, NOW), "CREATED"); self.assertEqual(self.used(), 0)
        self.assertTrue(pl.reserve(self.path, NOW)); self.assertEqual(pl.init(self.path, NOW), "EXISTS"); self.assertEqual(self.used(), 1)
        for _ in range(6): pl.reserve(self.path, NOW)
        shutil.rmtree(self.root); (self.root / "scripts").mkdir(parents=True); (self.root / "scripts/v342_put_ledger.py").write_text("#", encoding="utf-8")
        self.assertEqual(pl.init(self.path, NOW), "EXISTS"); self.assertEqual(self.used(), 7); pl.disable(self.root); self.assertEqual(self.used(), 7)
        self.path.write_text("garbage", encoding="utf-8")
        with self.assertRaises(pl.LedgerDenied): pl.init(self.path, NOW)
        self.assertEqual(self.path.read_text(encoding="utf-8"), "garbage"); self.write(utc_day="2026-11-25")
        with self.assertRaises(pl.LedgerDenied): pl.init(self.path, NOW)
    def test_cadence_seed_cli_and_enable_binding(self):
        cf = self.root / "data/v342-publication/cadence-state.json"; cf.parent.mkdir(parents=True)
        cf.write_text(json.dumps({"schema": "V342_SEC_CADENCE_V1", "utc_day": "2026-11-24", "scheduled_slots": [1], "recovery_count": 0, "reserved_tries": 93}, sort_keys=True, separators=(",", ":")), encoding="utf-8")
        self.assertEqual(pl.cadence_seed(self.root, NOW), 102)
        with patch.dict(os.environ, {clock.ENV: "2026-11-24T01:02:00Z"}):
            self.path.unlink(missing_ok=True); self.assertEqual(pl.main(["init", "--runtime-root", str(self.root)]), 0); self.assertEqual(self.used(), 102)
            self.path.unlink(); self.assertEqual(pl.main(["enable", "--runtime-root", str(self.root)]), 1); self.assertFalse(pl.enabled(self.root))
            for sub in ("init", "enable", "status", "disable", "disable"): self.assertEqual(pl.main([sub, "--runtime-root", str(self.root)]), 0)
            self.assertFalse(pl.enabled(self.root))
        pl.init(self.path, NOW); pl.enable(self.root, NOW); other = Path(self.sandbox.name) / "Other/V213Runtime"; other.mkdir(parents=True)
        self.assertTrue(pl.enabled(self.root)); self.assertFalse(pl.enabled(other))
        pl.enable_path(self.root).write_text('{"schema":"V342_PUBLICATION_ENABLE_V1"}', encoding="utf-8"); self.assertFalse(pl.enabled(self.root))

class ClockSeamTests(unittest.TestCase):
    def test_override_is_exact_and_malformed_values_are_refused(self):
        with patch.dict(os.environ, {clock.ENV: "2026-11-24T01:02:03Z"}): self.assertEqual(clock.now(), datetime(2026, 11, 24, 1, 2, 3, tzinfo=timezone.utc))
        for bad in ("2026-11-24", "2026-11-24T01:02:03+00:00", "", "now"):
            with patch.dict(os.environ, {clock.ENV: bad}), self.assertRaises(ValueError): clock.now()
        os.environ.pop(clock.ENV, None); self.assertLess(abs((clock.now() - datetime.now(timezone.utc)).total_seconds()), 5)

class SyncPutGateTests(LedgerBase):
    def setUp(self):
        super().setUp(); pl.init(self.path, NOW); pl.enable(self.root, NOW)
        self.budget = policy.PublicationWriteBudget(Path(self.sandbox.name) / "budget/ranking-kv-write-budget.json")
        self.launches, self.gate = [], pl.PutGate(self.root, lambda: NOW)
        self.patches = [patch.object(sync, "_cli_command", return_value=["node", "wrangler"]),
                        patch.object(sync.subprocess, "run", lambda cmd, **kw: self.launches.append(cmd) or subprocess.CompletedProcess(cmd, 0, "", "")),
                        patch.object(sync, "ACTIVE_PUT_GATE", self.gate), patch.object(sync, "ACTIVE_APPROVED_ALLOWANCE", None), patch.object(sync, "ACTIVE_WRITE_BUDGET", self.budget)]
        for p in self.patches: p.start()
        self.addCleanup(lambda: [p.stop() for p in self.patches])
    def reservation(self, count=48):
        r = policy.PublicationWriteReservation(self.budget, {"ranking": count}); self.assertTrue(r.authorize(NOW)); return r
    def put(self): return sync._run_cli(["kv", "key", "put", "k", "--path", "p", "--namespace-id", "n", "--remote"])
    def test_put_counting_reads_timeout_and_limits(self):
        with patch.object(sync, "ACTIVE_WRITE_RESERVATION", self.reservation()):
            sync._run_cli(["kv", "key", "get", "k", "--namespace-id", "n", "--remote"]); self.assertEqual((self.used(), len(self.launches)), (0, 1))
            self.put(); self.put(); self.assertEqual((len(self.launches), self.used()), (3, 2))
        def boom(cmd, **kw): raise subprocess.TimeoutExpired(cmd, 300)
        with patch.object(sync, "ACTIVE_WRITE_RESERVATION", self.reservation()), patch.object(sync.subprocess, "run", boom), self.assertRaises(subprocess.TimeoutExpired): self.put()
        self.assertEqual(self.used(), 3); self.launches.clear(); self.write(used=pl.DAY_LIMIT - 1)
        with patch.object(sync, "ACTIVE_WRITE_RESERVATION", self.reservation()):
            self.put(); self.assertEqual(len(self.launches), 1)
            with self.assertRaises(sync.WriteBudgetUnavailable): self.put()
        self.assertEqual((len(self.launches), self.used()), (1, pl.DAY_LIMIT))
    def test_refusal_branches_and_no_cli_override(self):
        pl.disable(self.root)
        with patch.object(sync, "ACTIVE_WRITE_RESERVATION", self.reservation()), self.assertRaises(sync.WriteBudgetUnavailable): self.put()
        self.assertEqual((self.launches, self.used()), ([], 0)); pl.enable(self.root, NOW)
        for op in (lambda: self.path.write_text("{bad", encoding="utf-8"), self.path.unlink):
            op()
            with patch.object(sync, "ACTIVE_WRITE_RESERVATION", self.reservation()), self.assertRaises(sync.WriteBudgetUnavailable): self.put()
        self.write(used=0); r = self.reservation(1)
        with patch.object(sync, "ACTIVE_WRITE_RESERVATION", r):
            self.put()
            with self.assertRaises(sync.WriteBudgetUnavailable): self.put()
        self.assertEqual(len(self.launches), 1); self.launches.clear()
        with patch.object(sync, "ACTIVE_WRITE_RESERVATION", None), self.assertRaises(sync.WriteBudgetUnavailable): self.put()
        with patch.object(sync, "ACTIVE_PUT_GATE", None), patch.object(sync, "ACTIVE_WRITE_RESERVATION", self.reservation()), self.assertRaisesRegex(sync.WriteBudgetUnavailable, "G2_950_SIGNED_COUNTER_REQUIRED"): self.put()
        self.assertEqual(self.launches, []); self.assertNotIn("ACTIVE_PUT_GATE", inspect.getsource(sync.main))

if __name__ == "__main__": unittest.main()
