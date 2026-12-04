"""Hourly sealed refresh contract tests against stub publish/sync/lock scripts."""
from __future__ import annotations

import json, os, re, shutil, subprocess, sys, tempfile, time, unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import NamedTuple


def _parallel(fn, items, max_workers: int = 8):
    items = list(items)
    if len(items) <= 1:
        return [fn(x) for x in items]
    with ThreadPoolExecutor(max_workers=min(max_workers, len(items))) as pool:
        return list(pool.map(fn, items))


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "run_production_sealed_refresh.ps1"
RUN_ID = "20260926T000000Z-0123456789ab"
LOCK_STUB = "function Enter-V213OperationLock { param($Owner, $TimeoutSeconds) $true }\nfunction Exit-V213OperationLock { }\n"
PUBLISH_OK = f'import sys\nprint("{{\\n  \\"run_id\\": \\"{RUN_ID}\\",\\n}}")\nprint("SyntheticWarning: noisy stderr line", file=sys.stderr)\n'
PUBLISH_NO_RUN = 'print("{}")\n'
PUBLISH_CRASH = 'import sys\nprint("Traceback: synthetic publish crash", file=sys.stderr)\nsys.exit(2)\n'
PUBLISH_RETAINED = "print(" + repr(json.dumps({"status": "RETAINED_LAST_GOOD", "retention_reason": "NO_CHANGE", "pointer_state": "NOT_ATTEMPTED", "run_id": RUN_ID, "retained_run_id": RUN_ID})) + ")\n"
SYNC_PRELUDE = (
    "import json, sys, time\nfrom pathlib import Path\nargs = sys.argv[1:]\n"
    "run_dir = args[args.index('--run-dir') + 1]\noutcome_path = args[args.index('--outcome-path') + 1]\n"
    "def write_outcome(**override):\n"
    "    record = {'schema_version': 1, 'operation': 'SYNC', 'status': 'SUCCEEDED', 'phase': 'COMPLETE', 'error_category': 'NONE', 'pointer_state': 'READBACK_CONFIRMED', 'run_id': Path(run_dir).name, 'cli_attempts_total': 3, 'last_cli_attempts': 1, 'last_cli_exit_code': 0, 'objects_uploaded': 14, 'objects_reused': 0, 'objects_verified': 14}\n"
    "    record.update(override)\n"
    "    with open(outcome_path, 'x', encoding='utf-8') as stream:\n        json.dump(record, stream, separators=(',', ':'))\n"
    "    print('SYNC_OUTCOME ' + json.dumps(record, separators=(',', ':')))\n")
FAILED_PUT = dict(status="FAILED", phase="OBJECT_PUT", error_category="UNKNOWN", pointer_state="NOT_ATTEMPTED", cli_attempts_total=3, last_cli_attempts=3, last_cli_exit_code=1, objects_uploaded=0, objects_verified=0)
FAILED_UNCONFIRMED = dict(status="FAILED", phase="POINTER_READBACK", error_category="READBACK_MISMATCH", pointer_state="ATTEMPTED_UNCONFIRMED", last_cli_exit_code=0)


def sync_stub(code: int = 0, overrides: dict | None = None, raw: str | None = None, write: bool = True) -> str:
    body = SYNC_PRELUDE + "print('SYNCED ' + run_dir)\nprint('SYNC_OUTCOME_PATH ' + outcome_path)\nprint('wrangler notice on stderr', file=sys.stderr)\n"
    if code:
        body += "print('Traceback: synthetic failure', file=sys.stderr)\n"
    if write and raw is not None:
        body += f"open(outcome_path, 'x', encoding='utf-8').write({raw!r})\n"
    elif write:
        body += f"write_outcome(**{overrides or {}!r})\n"
    return body + f"sys.exit({code})\n"


SYNC_OK, SYNC_FAIL = sync_stub(), sync_stub(3, FAILED_PUT)
OUTCOME_LINE = "SEALED_REFRESH_OUTCOME "
OUTCOME_PATH = re.compile(r"SYNC_OUTCOME_PATH .*\\data\\cache\\sealed-sync-[0-9a-f]{32}\.json")


class Run(NamedTuple):
    code: int
    log: str
    stdout: str
    outcome: dict


parse_outcome = lambda text: json.loads(lines[-1][len(OUTCOME_LINE):]) if (lines := [l for l in text.splitlines() if l.startswith(OUTCOME_LINE)]) else {}
run_env = lambda: {**os.environ, "PROJECT_PYTHON": sys.executable}
read_log = lambda root: p.read_text(encoding="utf-8", errors="replace") if (p := root / "data" / "cache" / "sealed-refresh.log").exists() else ""
shells = lambda: [s for s in ("powershell", "pwsh") if shutil.which(s)]


def _ps_invoke(shell: str, script_path: Path, extra: list[str] = (), *, cwd: Path | None = None, timeout: int = 180):
    return subprocess.run([shell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(script_path), *extra], cwd=cwd, capture_output=True, timeout=timeout, env=run_env())


class HourlyRefreshScriptTests(unittest.TestCase):
    def run_copy(self, shell: str, publish: str, sync: str) -> Run:
        with tempfile.TemporaryDirectory() as tmp:
            scripts = Path(tmp) / "scripts"; scripts.mkdir(); shutil.copy(SCRIPT, scripts / SCRIPT.name)
            for fn, content in (("v213_operation_lock.ps1", LOCK_STUB), ("run_daily_data_refresh.ps1", "exit 0\n"), ("publish_sealed_snapshot.py", publish), ("sync_sealed_snapshot_kv.py", sync)):
                (scripts / fn).write_text(content, encoding="utf-8")
            done = _ps_invoke(shell, scripts / SCRIPT.name)
            log, stdout = read_log(Path(tmp)), done.stdout.decode("utf-8", errors="replace")
            self.assertEqual(parse_outcome(stdout), parse_outcome(log), (shell, "host line differs from the logged line"))
            self.assertEqual(sum(l.startswith(OUTCOME_LINE) for l in log.splitlines()), 1, (shell, log))
            return Run(done.returncode, log, stdout, parse_outcome(log))

    def test_hourly_refresh_paths_and_no_newest_guess(self):
        text = SCRIPT.read_text(encoding="utf-8")
        self.assertNotIn("Sort-Object LastWriteTime", text); self.assertIn("Invoke-LoggedNative", text)
        shs = shells() or self.skipTest("PowerShell not available")
        specs = [("ok", PUBLISH_OK, SYNC_OK), ("fail", PUBLISH_OK, SYNC_FAIL), ("norun", PUBLISH_NO_RUN, SYNC_OK), ("crash", PUBLISH_CRASH, SYNC_OK), ("retained", PUBLISH_RETAINED, 'raise AssertionError("sync must not start")\n')]
        done = {(s, k): r for s, k, r in _parallel(lambda t: (t[0], t[1], self.run_copy(t[0], t[2], t[3])), [(s, k, p, sy) for s in shs for k, p, sy in specs])}
        for s in shs:
            r = done[(s, "ok")]
            self.assertEqual((r.code, r.outcome), (0, {"schema_version": 1, "primary_exit": 0, "primary_phase": "COMPLETE", "error_category": "NONE", "pointer_state": "READBACK_CONFIRMED", "run_id": RUN_ID, "local_maintenance": None, "secondary_log_failure": False, "publication_confirmed": True, "publication_operation_succeeded": True}), (s, r.log))
            self.assertTrue("SyntheticWarning: noisy stderr line" in r.log and "wrangler notice on stderr" in r.log and RUN_ID in r.log.split("SYNCED ", 1)[1].splitlines()[0])
            self.assertRegex(r.log, OUTCOME_PATH)
            rf = done[(s, "fail")]
            self.assertEqual((rf.code, rf.outcome["primary_exit"], rf.outcome["primary_phase"], rf.outcome["error_category"], rf.outcome["pointer_state"], rf.outcome["publication_confirmed"], rf.outcome["publication_operation_succeeded"], rf.outcome["run_id"]), (3, 3, "OBJECT_PUT", "UNKNOWN", "NOT_ATTEMPTED", False, False, RUN_ID))
            self.assertIn("Traceback: synthetic failure", rf.log)
            rn = done[(s, "norun")]
            self.assertNotEqual(rn.code, 0)
            self.assertEqual((rn.outcome["primary_exit"], rn.outcome["primary_phase"], rn.outcome["error_category"], rn.outcome["pointer_state"], rn.outcome["run_id"], rn.outcome["publication_confirmed"], "SYNCED" in rn.log), (1, "GENERATE", "GENERATED_RUN_UNCONFIRMED", "NOT_ATTEMPTED", None, False, False))
            rc = done[(s, "crash")]
            self.assertEqual((rc.code, rc.outcome["primary_exit"], rc.outcome["error_category"], rc.outcome["pointer_state"], "Traceback: synthetic publish crash" in rc.log, "SYNCED" in rc.log), (2, 2, "GENERATION_FAILED", "NOT_ATTEMPTED", True, False))
            rr = done[(s, "retained")]
            self.assertEqual((rr.code, rr.outcome["retained_last_good"], rr.outcome["retention_reason"], rr.outcome["pointer_state"], rr.outcome["publication_confirmed"], rr.outcome["publication_operation_succeeded"], "SYNC_OUTCOME" in rr.log), (0, True, "NO_CHANGE", "NOT_ATTEMPTED", False, False, False))


class SyncOutcomeContractTests(unittest.TestCase):
    run_copy = HourlyRefreshScriptTests.run_copy

    def setUp(self):
        shells() or self.skipTest("PowerShell not available")

    def refused(self, run: Run, shell: str, code: int = 1, phase: str = "SYNC") -> None:
        self.assertEqual((run.code, run.outcome["primary_exit"], run.outcome["error_category"], run.outcome["pointer_state"], run.outcome["primary_phase"], run.outcome["publication_confirmed"], run.outcome["publication_operation_succeeded"]), (code, code, "SYNC_OUTCOME_UNAVAILABLE", "UNKNOWN", phase, False, False), (shell, run.log))

    def test_missing_rejected_and_unproven_outcomes(self):
        rejected = {"malformed JSON": dict(raw="{not json"), "oversize (> 8192 bytes)": dict(raw='{"pad":"' + "x" * 9000 + '"}'), "another run id": dict(overrides={"run_id": "20260926T000000Z-ffffffffffff"}), "another operation": dict(overrides={"operation": "WATCHDOG"}), "schema_version 2": dict(overrides={"schema_version": 2}), "unknown pointer_state": dict(overrides={"pointer_state": "MAYBE"}), "unknown error_category": dict(overrides={"error_category": "PARSE_FAILED"}), "unknown phase": dict(overrides={"phase": "POINTER_READ"}), "wrong case": dict(overrides={"status": "succeeded"}), "string counter": dict(overrides={"cli_attempts_total": "3"}), "last attempts above total": dict(overrides={"cli_attempts_total": 1, "last_cli_attempts": 3}), "retained with fake readback": dict(overrides={"status": "RETAINED_LAST_GOOD", "retention_reason": "NO_CHANGE", "retained_run_id": RUN_ID}), "retained without last good": dict(overrides={"status": "RETAINED_LAST_GOOD", "pointer_state": "NOT_ATTEMPTED", "retention_reason": "WRITE_BUDGET"})}
        items = [(s, n, 0, 1, kw) for s in shells() for n, kw in rejected.items()] + [(s, "miss0", 0, 1, dict(write=False)) for s in shells()] + [(s, "miss5", 5, 5, dict(write=False)) for s in shells()]
        for s, n, exp_code, run in _parallel(lambda it: (it[0], it[1], it[3], self.run_copy(it[0], PUBLISH_OK, sync_stub(it[2], **it[4]))), items):
            with self.subTest(shell=s, case=n):
                if n == "miss0":
                    self.assertIn("SYNCED ", run.log)
                self.refused(run, s, code=exp_code)
        unproven = (("failed status", FAILED_UNCONFIRMED, False), ("pointer only attempted", dict(pointer_state="ATTEMPTED_UNCONFIRMED", phase="POINTER_READBACK"), False), ("category not NONE", dict(error_category="UNKNOWN"), True))
        for s, n, conf, run in _parallel(lambda it: (it[0], it[1], it[3], self.run_copy(it[0], PUBLISH_OK, sync_stub(0, it[2]))), [(s, n, ov, c) for s in shells() for n, ov, c in unproven]):
            with self.subTest(shell=s, outcome=n):
                self.assertEqual((run.code, run.outcome["error_category"], run.outcome["publication_confirmed"], run.outcome["publication_operation_succeeded"]), (1, "SYNC_SUCCESS_UNPROVEN", conf, False), (s, run.log))
        misc = [("unconf", 1, FAILED_UNCONFIRMED), ("procfail", 4, dict(status="FAILED", phase="INPUT", pointer_state="NOT_ATTEMPTED")), ("postconf", 4, {}), ("retained", 0, {"status": "RETAINED_LAST_GOOD", "pointer_state": "NOT_ATTEMPTED", "retention_reason": "WRITE_BUDGET", "retained_run_id": RUN_ID})]
        res_m = {(s, k): r for s, k, r in _parallel(lambda it: (it[0], it[1], self.run_copy(it[0], PUBLISH_OK, sync_stub(it[2], it[3]))), [(s, k, c, ov) for s in shells() for k, c, ov in misc])}
        for s in shells():
            ru = res_m[(s, "unconf")]; rp = res_m[(s, "procfail")]; rc = res_m[(s, "postconf")]; rr = res_m[(s, "retained")]
            self.assertEqual((ru.code, ru.outcome["primary_phase"], ru.outcome["error_category"], ru.outcome["pointer_state"], ru.outcome["publication_confirmed"]), (1, "POINTER_READBACK", "READBACK_MISMATCH", "ATTEMPTED_UNCONFIRMED", False))
            self.assertEqual((rp.code, rp.outcome["error_category"]), (4, "SYNC_PROCESS_FAILED"), (s, rp.log))
            self.assertEqual((rc.code, rc.outcome["error_category"], rc.outcome["pointer_state"], rc.outcome["publication_confirmed"], rc.outcome["publication_operation_succeeded"]), (4, "SYNC_PROCESS_FAILED", "READBACK_CONFIRMED", True, False), (s, rc.log))
            self.assertEqual((rr.code, rr.outcome["retained_last_good"], rr.outcome["retention_reason"], rr.outcome["publication_confirmed"], rr.outcome["publication_operation_succeeded"]), (0, True, "WRITE_BUDGET", False, False))


TRACE = "import sys\nfrom pathlib import Path\nroot = Path(__file__).resolve().parents[1]\ndef trace(line):\n    with open(root / 'trace.txt', 'a', encoding='utf-8') as f: f.write(line + '\\n')\n"
CARRY_PUBLISH = TRACE + "args = sys.argv[1:]\nrun, state = ('RUN_B', 'INSUFFICIENT') if '--top20-insufficient' in args else (('RUN_C', 'CARRIED_FORWARD') if '--top20-bundle' in args and args.index('--top20-bundle') + 1 < len(args) and not args[args.index('--top20-bundle') + 1].startswith('--') else (('RUN_A', 'CARRIED_FORWARD') if '--top20-bundle' in args and '--identity-shards' in args else ('RUN_D', 'CARRIED_FORWARD')))\ntrace('PUBLISH ' + run + ' ' + ' '.join(a for a in args if a.startswith('--')))\nif (root / ('publish_fail_' + run)).exists(): print('Traceback: synthetic crash', file=sys.stderr); sys.exit(2)\nids = {'RUN_A': '20260926T010000Z-aaaaaaaaaaaa', 'RUN_B': '20260926T010000Z-bbbbbbbbbbbb', 'RUN_C': '20260926T010000Z-cccccccccccc', 'RUN_D': '20260926T010000Z-dddddddddddd'}\nif (root / 'retain').exists(): import json; print(json.dumps({'status':'RETAINED_LAST_GOOD','run_id':ids[run],'retained_run_id':ids[run],'retention_reason':'NO_CHANGE','pointer_state':'NOT_ATTEMPTED'})); sys.exit(0)\nprint('{\\n  \"run_id\": \"' + ids[run] + '\",\\n  \"top20_state\": \"' + state + '\"\\n}')\n"
CARRY_REPLAY = TRACE + "run = sys.argv[-1]\nfail = (root / ('replay_fail_' + run[-4:])).exists()\ntrace('REPLAY ' + run[-4:] + (' FAIL' if fail else ' PASS'))\nsys.exit(1 if fail else 0)\n"
CARRY_SYNC = TRACE + SYNC_PRELUDE + f"trace('SYNC ' + run_dir[-4:])\nprint('SYNC_ARG ' + run_dir)\nprint('SYNC_OUTCOME_PATH ' + outcome_path)\nif (root / 'sync_slow').exists(): time.sleep(2.5)\nif (root / 'sync_fail').exists(): write_outcome(**{FAILED_UNCONFIRMED!r}); sys.exit(1)\nif (root / 'sync_unreadable').exists(): Path(outcome_path).write_text('NOT_JSON', encoding='utf-8'); sys.exit(0)\nwrite_outcome()\n"
CARRY_LKG = TRACE + "cmd = sys.argv[1]\ntrace('LKG ' + ' '.join(a for a in sys.argv[1:4] if not Path(a).is_absolute()))\nif cmd == 'due': print('{\"due\": ' + ('false' if (root / 'not_due').exists() else 'true') + '}')\n"
ROTATION_STUB = "Add-Content -Path (Join-Path (Split-Path -Parent $PSScriptRoot) 'trace.txt') -Value 'ROTATION'\nexit 0\n"
REFRESH_STUB = "param([string]$ProjectRoot, [switch]$NoModelBridge, [switch]$NoTunnel, [switch]$NoSync, [switch]$NoAutoActivation)\nAdd-Content -Path (Join-Path $PSScriptRoot 'trace.txt') -Value ('REFRESH nosync=' + [bool]$NoSync)\nif (Test-Path (Join-Path $PSScriptRoot 'refresh_hang')) { Start-Sleep -Seconds 120 }\nexit 0\n"
PRIMARY_ARGS = "--live-clock --reconcile-confirmed --snapshot-root"
FIRST_SEAL = f"PUBLISH RUN_A {PRIMARY_ARGS} --top20-bundle --identity-shards --bottleneck-v3 --market-observations --price-shards"
WITHOUT_IDENTITY_SEAL = f"PUBLISH RUN_D {PRIMARY_ARGS} --top20-bundle --bottleneck-v3 --market-observations --price-shards"
INSUFFICIENT_SEAL = f"PUBLISH RUN_B {PRIMARY_ARGS} --top20-insufficient --market-observations --price-shards"
DEFAULT_SEAL = f"PUBLISH RUN_D {PRIMARY_ARGS} --identity-shards --market-observations --price-shards --bottleneck-v3"
without_rotation = lambda trace: [l for l in trace if l != "ROTATION"]


class CarryForwardHourlyTests(unittest.TestCase):
    _CARRY_RESULTS: dict = {}

    @staticmethod
    def _exec_carry(shell: str, markers: tuple[str, ...] = (), carry: bool = True, extra: tuple[str, ...] = (), run_dirs: tuple[str, ...] = ()):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); scripts = root / "scripts"; scripts.mkdir(); shutil.copy(SCRIPT, scripts / SCRIPT.name)
            for fn, content in (("v213_operation_lock.ps1", LOCK_STUB), ("run_daily_data_refresh.ps1", ROTATION_STUB), ("publish_sealed_snapshot.py", CARRY_PUBLISH), ("stage_sealed_replay.py", CARRY_REPLAY), ("sync_sealed_snapshot_kv.py", CARRY_SYNC), ("top20_carry_forward.py", CARRY_LKG)):
                (scripts / fn).write_text(content, encoding="utf-8")
            (root / "run-v213-local.ps1").write_text(REFRESH_STUB, encoding="utf-8")
            for m in markers:
                (root / m).write_text("1", encoding="utf-8")
            snapshots = root / "data" / "v213-snapshots"
            for name in run_dirs:
                (snapshots / name).mkdir(parents=True)
            ex = ["-CarryForwardTop20", "-RefreshTimeoutSeconds", "5", "-TabbyUrl", "http://127.0.0.1:9", *extra] if carry else []
            t0 = time.monotonic(); done = _ps_invoke(shell, scripts / SCRIPT.name, ex, timeout=240); el = time.monotonic() - t0
            tp = root / "trace.txt"; tr = tp.read_text(encoding="utf-8").splitlines() if tp.exists() else []
            log = read_log(root)
            return done.returncode, tr, log, el, done.stdout.decode("utf-8", errors="replace"), parse_outcome(log), sorted(p.name for p in snapshots.iterdir()) if snapshots.exists() else [], shell

    @classmethod
    def setUpClass(cls):
        shs = shells(); cls._CARRY_RESULTS = {}
        if not shs:
            return
        old = ("20260925T010000Z-111111111111", "20260925T020000Z-222222222222", "20260925T030000Z-333333333333", "keep-me")
        specs = [(("refresh_hang",), True, (), ()), (("sync_slow",), True, ("-PostSealBudgetSeconds", "1"), ()), ((), True, (), ()), (("retain", "not_due"), True, (), ()), (("not_due",), True, (), ()), (("replay_fail_aaaa", "not_due"), True, (), ()), (("replay_fail_aaaa", "replay_fail_dddd", "not_due"), True, (), ()), (("replay_fail_aaaa", "replay_fail_dddd", "replay_fail_bbbb"), True, (), ()), (("replay_fail_cccc",), True, (), ()), (("not_due",), True, ("-SnapshotRoot", r"data\v213-snapshots"), ()), (("publish_fail_RUN_A", "not_due"), True, (), ()), (("not_due",), True, ("-SnapshotRoot", r"data\v213-snapshots", "-KeepRuns", "2"), old + ("20260926T010000Z-aaaaaaaaaaaa",)), (("not_due", "sync_fail"), True, ("-SnapshotRoot", r"data\v213-snapshots", "-KeepRuns", "2"), old + ("20260926T010000Z-aaaaaaaaaaaa",)), ((), True, ("-PostSealBudgetSeconds", "0"), ()), ((), False, (), ())]
        for k, res in _parallel(lambda j: (j, cls._exec_carry(*j)), [(s, m, c, ex, rd) for m, c, ex, rd in specs for s in shs], max_workers=10):
            cls._CARRY_RESULTS[k] = res

    def run_carry(self, shell: str, markers: tuple[str, ...] = (), carry: bool = True, extra: tuple[str, ...] = (), run_dirs: tuple[str, ...] = ()):
        code, tr, log, el, stdout, outcome, rem, _ = self._CARRY_RESULTS.get((shell, markers, carry, extra, run_dirs)) or self._exec_carry(shell, markers, carry, extra, run_dirs)
        self.stdout, self.outcome, self.remaining = stdout, outcome, rem
        self.assertEqual(parse_outcome(self.stdout), self.outcome, (shell, "host line differs from the logged line"))
        return code, tr, log, el

    def setUp(self):
        shells() or self.skipTest("PowerShell not available")

    def test_carry_forward_and_maintenance_contracts(self):
        old = ("20260925T010000Z-111111111111", "20260925T020000Z-222222222222", "20260925T030000Z-333333333333", "keep-me")
        keep_ex = ("-SnapshotRoot", r"data\v213-snapshots", "-KeepRuns", "2")
        for s in shells():
            c, tr, log, _ = self.run_carry(s); tw = without_rotation(tr); m = self.outcome["local_maintenance"]
            self.assertEqual((c, tw[:5], tw[5], tw[6:], self.outcome["primary_exit"], self.outcome["pointer_state"], self.outcome["publication_confirmed"], m["top20_status"], m["top20_exit"], m["prune_status"]), (0, [FIRST_SEAL, "REPLAY aaaa PASS", "SYNC aaaa", "LKG due", "REFRESH nosync=True"], "PUBLISH RUN_C --live-clock --top20-bundle --snapshot-root", ["REPLAY cccc PASS", "LKG promote --candidate", "LKG record --result ok"], 0, "READBACK_CONFIRMED", True, "LOCAL_LKG_PROMOTED", 0, "DONE"))
            self.assertIn("LOCAL_MODEL_UNAVAILABLE", log); self.assertRegex(log, OUTCOME_PATH)
            c, tr, log, _ = self.run_carry(s, ("retain", "not_due"))
            self.assertEqual((c, tr, self.outcome["retained_last_good"], self.outcome["publication_confirmed"], self.outcome["publication_operation_succeeded"]), (0, [FIRST_SEAL, "ROTATION", "LKG due"], True, False, False))
            c, tr, log, _ = self.run_carry(s, ("not_due",)); m = self.outcome["local_maintenance"]
            self.assertEqual((c, tr[:5], tr[-1], "REFRESH nosync=True" in tr, m["data_status"], m["data_exit"], m["top20_status"], m["top20_exit"]), (0, [FIRST_SEAL, "REPLAY aaaa PASS", "SYNC aaaa", "ROTATION", "LKG due"], "LKG due", False, "LOCAL_REFRESH_COMPLETED", 0, "NOT_DUE_OR_BACKOFF", 0))
            c, tr, log, _ = self.run_carry(s, ("replay_fail_aaaa", "not_due"))
            self.assertEqual((c, tr[:5], "REPLAY FAILED run=20260926T010000Z-aaaaaaaaaaaa tier=OK" in log, self.outcome["primary_exit"], self.outcome["run_id"], self.outcome["pointer_state"]), (0, [FIRST_SEAL, "REPLAY aaaa FAIL", WITHOUT_IDENTITY_SEAL, "REPLAY dddd PASS", "SYNC dddd"], True, 0, "20260926T010000Z-dddddddddddd", "READBACK_CONFIRMED"))
            c, tr, log, _ = self.run_carry(s, ("replay_fail_aaaa", "replay_fail_dddd", "not_due"))
            self.assertEqual((c, tr[2:7], "REPLAY FAILED" in log, "REFRESH nosync=True" in tr, self.outcome["primary_exit"], self.outcome["run_id"]), (0, [WITHOUT_IDENTITY_SEAL, "REPLAY dddd FAIL", INSUFFICIENT_SEAL, "REPLAY bbbb PASS", "SYNC bbbb"], True, False, 0, "20260926T010000Z-bbbbbbbbbbbb"))
            c, tr, log, _ = self.run_carry(s, ("replay_fail_aaaa", "replay_fail_dddd", "replay_fail_bbbb"))
            self.assertTrue(c != 0 and not [l for l in tr if l.startswith("SYNC")])
            self.assertEqual((tr[:6], self.outcome["primary_exit"], self.outcome["primary_phase"], self.outcome["error_category"], self.outcome["pointer_state"], self.outcome["run_id"], self.outcome["publication_confirmed"], self.outcome["publication_operation_succeeded"], self.outcome["local_maintenance"]["prune_status"]), ([FIRST_SEAL, "REPLAY aaaa FAIL", WITHOUT_IDENTITY_SEAL, "REPLAY dddd FAIL", INSUFFICIENT_SEAL, "REPLAY bbbb FAIL"], c, "REPLAY", "GENERATION_OR_REPLAY_FAILED", "NOT_ATTEMPTED", "", False, False, "SKIPPED_PUBLICATION_UNCONFIRMED"))
            c, tr, log, el = self.run_carry(s, ("refresh_hang",)); m = self.outcome["local_maintenance"]
            self.assertTrue(c == 0 and tr.index("SYNC aaaa") < tr.index("REFRESH nosync=True") and "TOP20_REFRESH TIMEOUT after 5s" in log and "LKG record --result fail" in tr and "LKG promote --candidate" not in tr and el < 90)
            self.assertEqual((self.outcome["primary_exit"], m["top20_status"], m["top20_exit"]), (0, "REFRESH_FAILED", 124))
            c, tr, log, _ = self.run_carry(s, ("replay_fail_cccc",)); m = self.outcome["local_maintenance"]
            self.assertEqual((c, "LKG promote --candidate" in tr, tr[-1], m["top20_status"], m["top20_exit"]), (0, False, "LKG record --result fail", "CANDIDATE_FAILED", 1))
            c, tr, log, _ = self.run_carry(s, ("not_due",), extra=("-SnapshotRoot", r"data\v213-snapshots"))
            self.assertEqual(c, 0); self.assertRegex(log, r"SYNC_ARG .*\\data\\v213-snapshots\\20260926T010000Z-aaaaaaaaaaaa")
            c, tr, log, _ = self.run_carry(s, ("publish_fail_RUN_A", "not_due"))
            self.assertEqual((c, tr[1:4], "GENERATE FAILED tier=" in log), (0, [WITHOUT_IDENTITY_SEAL, "REPLAY dddd PASS", "SYNC dddd"], True))
            c, tr, log, _ = self.run_carry(s, ("not_due",), extra=keep_ex, run_dirs=old + ("20260926T010000Z-aaaaaaaaaaaa",))
            self.assertEqual((c, self.remaining, self.outcome["local_maintenance"]["prune_status"]), (0, ["20260925T030000Z-333333333333", "20260926T010000Z-aaaaaaaaaaaa", "keep-me"], "DONE"))
            c, tr, log, _ = self.run_carry(s, ("not_due", "sync_fail"), extra=keep_ex, run_dirs=old + ("20260926T010000Z-aaaaaaaaaaaa",))
            self.assertEqual((c, self.remaining, self.outcome["primary_phase"], self.outcome["error_category"], self.outcome["pointer_state"], self.outcome["local_maintenance"]["prune_status"], tr[-1]), (1, sorted(old + ("20260926T010000Z-aaaaaaaaaaaa",)), "POINTER_READBACK", "READBACK_MISMATCH", "ATTEMPTED_UNCONFIRMED", "SKIPPED_PUBLICATION_UNCONFIRMED", "LKG due"))
            c, tr, log, _ = self.run_carry(s, ("sync_slow",), extra=("-PostSealBudgetSeconds", "1")); m = self.outcome["local_maintenance"]
            self.assertEqual((c, tr, m["data_status"], m["top20_status"], self.outcome["primary_exit"], self.outcome["publication_confirmed"]), (0, [FIRST_SEAL, "REPLAY aaaa PASS", "SYNC aaaa"], "SKIPPED_BUDGET", "SKIPPED_BUDGET", 0, True))
            c, tr, log, _ = self.run_carry(s, extra=("-PostSealBudgetSeconds", "0"))
            self.assertEqual((c, "SEALED_REFRESH_FAILED phase=ROOT_OR_PREREQUISITE pointer_state=NOT_ATTEMPTED maintenance=NOT_ADMITTED" in self.stdout, tr, log, self.outcome), (1, True, [], "", {}))
            c, tr, log, _ = self.run_carry(s, carry=False)
            self.assertEqual((c, tr, self.outcome["primary_exit"], self.outcome["local_maintenance"]), (0, ["ROTATION", DEFAULT_SEAL, "SYNC dddd"], 0, None))


class MachineIndependentProductFailureTests(unittest.TestCase):
    def run_failure(self, shell: str, *, bad_sync: bool = False, unreadable_sync: bool = False, machine_reason: str | None = None):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); scripts = root / "scripts"; scripts.mkdir(); shutil.copy(SCRIPT, scripts / SCRIPT.name)
            ps_mod = (f"function Invoke-GuidanceObservedProcess {{ param($Label,$Executable,$Arguments,$WorkingDirectory,$RemainingMilliseconds,$MachineRunId)\n"
                      f" [pscustomobject]@{{Completed=$false;Attempted=$true;ExitCode=1;Status='EXIT_OBSERVED';MachineReason='{machine_reason}';MachineBundle=$null}}\n}}\nfunction Wait-GuidanceCustody {{ }}\nExport-ModuleMember -Function Invoke-GuidanceObservedProcess,Wait-GuidanceCustody\n")
            files = {"v213_operation_lock.ps1": LOCK_STUB, "run_daily_data_refresh.ps1": "throw 'SECOND_PRODUCER_FORBIDDEN'\n", "run_independent_product_refresh.ps1": "Add-Content -Path (Join-Path (Split-Path -Parent $PSScriptRoot) 'trace.txt') -Value 'PRODUCT_CACHES'\nexit 0\n", "publish_sealed_snapshot.py": 'raise AssertionError("SECOND_RANKING_PRODUCER_FORBIDDEN")\n', "top20_carry_forward.py": 'raise AssertionError("SECOND_TOP20_PRODUCER_FORBIDDEN")\n', "ranking_confirmed_heartbeat.py": TRACE + "import json\nassert '--products-only' in sys.argv and '--snapshot-root' in sys.argv\ntrace('PRODUCTS_ONLY')\nprint(json.dumps({'status':'STAGED_INDEPENDENT_PRODUCTS','run_id':'20260926T010000Z-cccccccccccc'}))\n", "stage_sealed_replay.py": CARRY_REPLAY, "sync_sealed_snapshot_kv.py": CARRY_SYNC}
            if machine_reason is not None:
                if machine_reason not in ("MACHINE_EVIDENCE_LIMIT", "MACHINE_EXPORT_UNAVAILABLE", "GUIDANCE_MACHINE_PROVIDER_UNAVAILABLE"):
                    raise ValueError("UNSUPPORTED_TYPED_REASON")
                files["revenue_guidance_backend.psm1"] = ps_mod
            for fn, txt in files.items():
                (scripts / fn).write_text(txt, encoding="utf-8")
            for flag, name in ((bad_sync, "sync_fail"), (unreadable_sync, "sync_unreadable")):
                if flag:
                    (root / name).write_text("1", encoding="utf-8")
            extra = ["-GuidanceMachinePublicationEnabled"] + (["-GuidanceAutoUpdateEnabled", "-GuidanceDirtyRebuildEnabled"] if machine_reason is not None else [])
            done = _ps_invoke(shell, scripts / SCRIPT.name, extra, cwd=root, timeout=90)
            return done.returncode, (root / "trace.txt").read_text(encoding="utf-8").splitlines(), parse_outcome(done.stdout.decode("utf-8", errors="replace"))

    def test_independent_product_failure_paths(self):
        shs = shells()
        items = [(s, "base", {}) for s in shs] + [(s, r, {"machine_reason": r}) for s in shs for r in ("MACHINE_EVIDENCE_LIMIT", "MACHINE_EXPORT_UNAVAILABLE", "GUIDANCE_MACHINE_PROVIDER_UNAVAILABLE")] + [(s, "unreadable", {"unreadable_sync": True}) for s in shs] + [(s, "bad_sync", {"bad_sync": True}) for s in shs]
        for s, k, (c, tr, out) in _parallel(lambda it: (it[0], it[1], self.run_failure(it[0], **it[2])), items):
            with self.subTest(shell=s, case=k):
                ind = out["independent_products"]
                self.assertEqual((c, tr), (2, ["PRODUCT_CACHES", "PRODUCTS_ONLY", "REPLAY cccc PASS", "SYNC cccc"]), (s, k, out))
                if k == "base":
                    self.assertEqual((out["error_category"], out["primary_phase"], out["publication_confirmed"], out["publication_operation_succeeded"], ind["status"], ind["exit"], ind["pointer_state"], ind["run_id"], ind["cache_refresh"], ind["cache_refresh_exit"], out["local_maintenance"]["top20_status"]), ("MACHINE_INPUTS_UNAVAILABLE", "MACHINE_PRESEAL", True, False, "PRODUCTS_PUBLISHED", 0, "READBACK_CONFIRMED", "20260926T010000Z-cccccccccccc", "COMPLETED", 0, "NOT_ADMITTED"))
                elif k == "unreadable":
                    self.assertEqual((out["error_category"], out["pointer_state"], ind["pointer_state"], ind["status"], out["publication_confirmed"], out["publication_operation_succeeded"]), ("MACHINE_INPUTS_UNAVAILABLE", "UNKNOWN", "UNKNOWN", "UNAVAILABLE", False, False))
                elif k == "bad_sync":
                    self.assertEqual((out["error_category"], out["pointer_state"], ind["status"], ind["pointer_state"], out["publication_confirmed"], out["publication_operation_succeeded"]), ("MACHINE_INPUTS_UNAVAILABLE", "ATTEMPTED_UNCONFIRMED", "SYNC_UNCONFIRMED", "ATTEMPTED_UNCONFIRMED", False, False))
                else:
                    self.assertEqual((out["error_category"], ind["status"], out["publication_confirmed"], out["publication_operation_succeeded"]), (k, "PRODUCTS_PUBLISHED", True, False))


class MachineRetainedRunnerTests(unittest.TestCase):
    def setUp(self):
        shells() or self.skipTest("PowerShell not available")

    def run_machine_retained(self, shell, *, carry=True, invalid=False, bootstrap=False):
        with tempfile.TemporaryDirectory() as tmp:
            scripts = Path(tmp) / "scripts"; scripts.mkdir(); shutil.copy(SCRIPT, scripts / SCRIPT.name)
            sup = "'true'" if invalid else "$true"
            files = {"v213_operation_lock.ps1": LOCK_STUB, "revenue_guidance_backend.psm1": f"function Invoke-GuidanceObservedProcess {{ param($Label,$Executable,$Arguments,$WorkingDirectory,$RemainingMilliseconds,$MachineRunId)\n [pscustomobject]@{{Completed=$true;Attempted=$true;ExitCode=0;Status='EXIT_OBSERVED';PublicationSuppressed={sup};ServingLastGood=$true;Reason='NO_CHANGE';MachineBundle=$null;MachineReason=$null}}\n}}\nfunction Wait-GuidanceCustody {{ }}\nExport-ModuleMember -Function Invoke-GuidanceObservedProcess,Wait-GuidanceCustody\n", "ranking_confirmed_heartbeat.py": ('import sys\nprint(\'{"status":"REJECTED","reason":"BOOTSTRAP_REQUIRED"}\')\nsys.exit(2)\n' if bootstrap else PUBLISH_RETAINED)}
            for n in ("publish_sealed_snapshot.py", "stage_sealed_replay.py", "sync_sealed_snapshot_kv.py"):
                files[n] = 'raise AssertionError("suppressed path must not publish/replay/sync")\n'
            for fn, txt in files.items():
                (scripts / fn).write_text(txt, encoding="utf-8")
            done = _ps_invoke(shell, scripts / SCRIPT.name, ["-GuidanceAutoUpdateEnabled", "-GuidanceDirtyRebuildEnabled", "-GuidanceMachinePublicationEnabled"] + (["-CarryForwardTop20"] if carry else []), timeout=60)
            return done.returncode, parse_outcome(done.stdout.decode("utf-8", errors="replace"))

    def test_retained_and_forged_suppression(self):
        items = [(s, "ret", cm, {}) for s in shells() for cm in (False, True)] + [(s, r, False, kw) for s in shells() for kw, r in (({"bootstrap": True}, "CONFIRMED_HEARTBEAT_UNAVAILABLE"), ({"invalid": True}, "MACHINE_EXPORT_UNAVAILABLE"))]
        for s, k, cm, (c, out) in _parallel(lambda it: (it[0], it[1], it[2], self.run_machine_retained(it[0], carry=it[2], **it[3])), items):
            if k == "ret":
                self.assertEqual((c, out["retained_last_good"], out["publication_confirmed"], out["publication_operation_succeeded"], out["pointer_state"]), (0, True, False, False, "NOT_ATTEMPTED"), out)
                if cm:
                    self.assertEqual(out["local_maintenance"]["top20_status"], "RETAINED_LAST_GOOD")
            else:
                self.assertEqual((c, out["error_category"], "retained_last_good" in out, out["publication_confirmed"]), (2, k, False, False), out)


if __name__ == "__main__":
    unittest.main()
