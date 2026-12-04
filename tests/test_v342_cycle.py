"""B37 SEC installed cycle runtime gates: synthetic offline only, no remote APIs."""
from __future__ import annotations
import contextlib, inspect, io, sys, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT / "scripts"))
import v342_cadence as cadence, v342_cycle as cycle, v342_put_ledger as pl

class C2CycleRunnerTests(unittest.TestCase):
    def setUp(self):
        self.sandbox = TemporaryDirectory(); self.addCleanup(self.sandbox.cleanup); self.root = Path(self.sandbox.name) / "V213Runtime"
        (self.root / "scripts").mkdir(parents=True); (self.root / "scripts/v342_put_ledger.py").write_text("#", encoding="utf-8")
        self.stage = self.root / "stage"; self.stage.mkdir(); self.now = datetime(2026, 11, 23, 1, 1, tzinfo=timezone.utc)
        self.cadence, self.calls = self.root / "data/v342-publication/cadence-state.json", []
    def ready(self, enable=True, init=True):
        if init: pl.init(pl.ledger_path(self.root), self.now)
        if enable: pl.enable(self.root, self.now)
    def run_cycle(self, mode="scheduled", sync=None, clock_values=None, plan=48):
        with patch.multiple(cycle, runtime_root=lambda *_: self.root, config=lambda *_: {}, real_refresh=lambda _: self.calls.append("refresh"), real_options=lambda _, **kw: False, real_macro=lambda _, **kw: False,
                            real_assemble=lambda _: self.calls.append("assemble") or self.stage, valid_plan=lambda *_: ({}, "synthetic", plan),
                            actual_sync=sync or (lambda r, run: self.calls.append("sync") or {"status": "PUBLISHED_READBACK_CONFIRMED", "pointer_state": "READBACK_CONFIRMED", "real_sync": True})), \
             (patch.object(cycle.clock, "now", side_effect=clock_values) if clock_values is not None else patch.object(cycle.clock, "now", return_value=self.now)): return cycle.cycle(root=self.root, mode=mode, now=self.now)
    reserved = lambda self: cadence.read_state(self.cadence, self.now)["reserved_tries"]

    def test_scheduled_publish_outside_window_and_contract(self):
        self.ready(); resp = self.run_cycle()
        self.assertEqual((resp["status"], resp["publication_attempted"], self.calls, self.reserved(), list(inspect.signature(cycle.cycle).parameters)), ("PUBLISHED_READBACK_CONFIRMED", True, ["refresh", "assemble", "sync"], cadence.PUTS_PER_CYCLE, ["root", "mode", "now"]))
        for n in ("verified_allowance", "allowance_file", "friend_reserve", "actual_signed_sync"): self.assertFalse(hasattr(cycle, n), n)
        with self.assertRaises(cycle.CycleDenied): cycle.runtime_root(self.root)
        self.now = datetime(2026, 11, 23, 5, 30, tzinfo=timezone.utc); sk = self.run_cycle(); self.assertEqual((sk["status"], sk["kv_puts"]), ("OUTSIDE_PUBLICATION_WINDOW", 0))

    def test_pre_slot_denials(self):
        self.ready(enable=False)
        with self.assertRaisesRegex(cycle.CycleDenied, "V342_PUBLICATION_NOT_ENABLED"): self.run_cycle()
        self.assertEqual((self.calls, self.cadence.exists()), ([], False)); self.ready(); pl.disable(self.root)
        with self.assertRaisesRegex(cycle.CycleDenied, "V342_PUBLICATION_NOT_ENABLED"): self.run_cycle()
        self.assertEqual(self.calls, []); self.sandbox.cleanup(); self.setUp(); self.ready(enable=False, init=False); pl.state_dir(self.root).mkdir(parents=True, exist_ok=True)
        pl.enable_path(self.root).write_text('{"runtime_root_sha256":"' + pl._root_digest(self.root) + '","schema":"V342_PUBLICATION_ENABLE_V1"}', encoding="utf-8"); self.assertTrue(pl.enabled(self.root))
        with self.assertRaisesRegex(cycle.CycleDenied, "V342_PUT_LEDGER_UNAVAILABLE"): self.run_cycle()
        self.assertEqual((self.calls, self.cadence.exists(), pl.ledger_path(self.root).exists()), ([], False, False)); self.ready(); pl.ledger_path(self.root).write_text("{broken", encoding="utf-8")
        with self.assertRaisesRegex(cycle.CycleDenied, "V342_PUT_LEDGER_UNAVAILABLE"): self.run_cycle()
        self.assertEqual((self.calls, self.cadence.exists()), ([], False)); self.sandbox.cleanup(); self.setUp(); self.ready()
        with self.assertRaisesRegex(cycle.CycleDenied, "V342_RECOVERY_DISABLED"): self.run_cycle(mode="recovery")
        self.assertEqual((self.calls, self.cadence.exists()), ([], False)); err = io.StringIO()
        with patch.multiple(cycle, runtime_root=lambda *_: self.root, verify_worker_binding=lambda *_: None, config=lambda *_: {}), patch.object(cycle.clock, "now", return_value=self.now), contextlib.redirect_stderr(err):
            self.assertEqual(cycle.main(["--runtime-root", str(self.root), "--mode", "recovery"]), 1)
        self.assertEqual(err.getvalue().strip(), "V342_SCHEDULED_CYCLE_FAILED code=V342_RECOVERY_DISABLED")

    def test_post_slot_failures_spend_slot_irrevocably(self):
        self.ready()
        with patch.multiple(cycle, runtime_root=lambda *_: self.root, config=lambda *_: {}), patch.object(cycle, "real_refresh", side_effect=RuntimeError("TEST_SYNTHETIC_SOURCE_CRASH")):
            with self.assertRaisesRegex(RuntimeError, "TEST_SYNTHETIC_SOURCE_CRASH"): cycle.cycle(root=self.root, now=self.now)
        self.assertEqual((self.reserved(), self.run_cycle()["status"], self.calls), (cadence.PUTS_PER_CYCLE, "DUPLICATE_SCHEDULED_SLOT", []))
        for extra_kw, err_re in (({"sync": lambda *_: {"status": "PUBLISHED_READBACK_CONFIRMED", "pointer_state": "UNCONFIRMED"}}, ""), ({"plan": 49, "sync": lambda *_: (_ for _ in ()).throw(AssertionError("OVER_CAP_REMOTE"))}, "V342_PLAN_OVER_CADENCE_PER_CYCLE"), ({"sync": lambda *_: (_ for _ in ()).throw(AssertionError("PUT_AFTER_ROLLOVER")), "clock_values": [self.now + timedelta(days=1)]}, "V342_SLOT_DAY_CHANGED")):
            self.sandbox.cleanup(); self.setUp(); self.ready()
            with self.assertRaisesRegex(cycle.CycleDenied, err_re): self.run_cycle(**extra_kw)
            self.assertEqual(self.reserved(), cadence.PUTS_PER_CYCLE)

class B51WorkerBindingTests(unittest.TestCase):
    def cfg(self, access="absent", push="absent", gate=True, crons=("0 2 * * *", "0 10 * * *", "0 18 * * *", "40 * * * *"), **over):
        v = {"V342_SEC_ONLY_MODE": "true", "GENERAL_QA_ENABLED": "false", "FREE_RELAY_ENABLED": "false", **({"V213_LINE_ACCESS_MODE": access} if access != "absent" else {}), **({"V21_SCHEDULED_PUSH_ENABLED": push} if push != "absent" else {}), **over}
        lines = ['main = "src/v213/v342-production-worker.ts"', "[vars]"] + [f"{k} = " + repr(val).replace("'", '"') for k, val in v.items()] + ["", "[[kv_namespaces]]", 'binding = "PUBLIC_CACHE"', f'id = "{cycle.sync.NS}"']
        if gate: lines += ["", "[[durable_objects.bindings]]", 'name = "V213_FRIEND_QA_GATE"', 'class_name = "V213FriendQaGate"']
        return "\n".join(lines + ["", "[triggers]", "crons = [" + ", ".join(f'"{c}"' for c in crons) + "]", ""])
    def check(self, text):
        with TemporaryDirectory() as d: r = Path(d); (r / "cloud").mkdir(); (r / "cloud/wrangler.v342.production.toml").write_text(text, encoding="utf-8"); cycle.verify_worker_binding(r)
    def test_binding_cases(self):
        for acc in ("owner_only", "all_friends"):
            for push in ("absent", "true", "false"): self.check(self.cfg(acc, push))
        self.check(self.cfg("absent", "absent", gate=False)); three = ("0 2 * * *", "0 10 * * *", "0 18 * * *"); self.check(self.cfg("owner_only", "true", crons=three + ("40 * * * *",)))
        bad_cfgs = [self.cfg("all_friends", "false", gate=False), self.cfg("ALL_FRIENDS", "false"), self.cfg("owner_only", "yes"), self.cfg("owner_only", "false", V342_SEC_ONLY_MODE="false"), self.cfg("all_friends", "false", GENERAL_QA_ENABLED="true"), self.cfg("all_friends", "false", FREE_RELAY_ENABLED="true")]
        bad_cfgs += [self.cfg("owner_only", "true", crons=c) for c in (three, three + ("41 * * * *",), three + ("40 * * * *", "41 * * * *"), three + ("40 * * * *", "40 * * * *"), ("40 * * * *",) + three, three[:2] + ("40 * * * *",))]
        for txt in bad_cfgs:
            with self.assertRaises(cycle.CycleDenied): self.check(txt)

class B51FriendReserveTests(unittest.TestCase):
    def test_reserve_and_validation(self):
        from ranking_write_policy import AccountPutCap; now = datetime(2026, 11, 24, 1, 0, tzinfo=timezone.utc)
        with TemporaryDirectory() as d:
            c1, c2, c3 = AccountPutCap(Path(d) / "c1.json", reserve=AccountPutCap.FRIEND_RESERVE_PUTS), AccountPutCap(Path(d) / "c2.json", reserve=AccountPutCap.FRIEND_RESERVE_PUTS), AccountPutCap(Path(d) / "c3.json")
            self.assertEqual((c1.limit, c1.claim(841, now), c3.limit), (840, False, 950))
            self.assertTrue(c2.claim(838, now) and c2.claim(838, now) and not c2.claim(838, now) and c3.claim(949, now) and not c3.claim(949, now))
        for bad in (-1, 951, True, 1.5, "110"):
            with self.assertRaises(ValueError): AccountPutCap(Path("x"), reserve=bad)

if __name__ == "__main__": unittest.main()
