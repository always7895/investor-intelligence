"""Hourly sealed refresh: native stderr is logged, never fatal; the sync gets exactly the run the publisher printed;
every failure is written to the log (regression 2026-09-25 15:56Z: a stderr line under Windows PowerShell 5.1 with
ErrorActionPreference Stop aborted the run after publish with no log line, and the pointer aged).

Runs a copy of the script against stub publish/sync/lock scripts; the real operation lock is never taken.

Sync contract (commit 52c7733): the caller starts the sync with `--run-dir <run> --outcome-path <new json>` and trusts only
an outcome file that Read-SafeSyncOutcome accepts for that run. The stub syncs therefore write an outcome of the real
schema (what scripts/sync_sealed_snapshot_kv.py writes), and every row reads what the script emits now: the
SEALED_REFRESH_OUTCOME line (primary_exit, primary_phase, error_category, pointer_state, publication_confirmed,
local_maintenance), not the log lines removed in 52c7733 ('SYNC FAILED exit=', 'REFRESH OK run=... pointer last',
'GENERATE FAILED run id not printed', 'TOP20 CANDIDATE OK', 'POST_SEAL SKIPPED Top20 refresh')."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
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
PUBLISH_OK = (f'import sys\nprint("{{")\nprint(\'  "run_id": "{RUN_ID}",\')\nprint("}}")\n'
              'print("SyntheticWarning: noisy stderr line", file=sys.stderr)\n')
PUBLISH_NO_RUN = 'print("{}")\n'
PUBLISH_CRASH = 'import sys\nprint("Traceback: synthetic publish crash", file=sys.stderr)\nsys.exit(2)\n'
PUBLISH_RETAINED = "print(" + repr(json.dumps({
    "status": "RETAINED_LAST_GOOD", "retention_reason": "NO_CHANGE", "pointer_state": "NOT_ATTEMPTED",
    "run_id": RUN_ID, "retained_run_id": RUN_ID})) + ")\n"

# The stub sync parses the caller's argv (`--run-dir`, `--outcome-path`) and writes the outcome the real sync writes
# (sync_sealed_snapshot_kv.py _outcome/_finish_call: create-new file, compact JSON); the defaults are a confirmed success.
SYNC_PRELUDE = (
    "import json, sys, time\nfrom pathlib import Path\nargs = sys.argv[1:]\n"
    "run_dir = args[args.index('--run-dir') + 1]\noutcome_path = args[args.index('--outcome-path') + 1]\n"
    "def write_outcome(**override):\n"
    "    record = {'schema_version': 1, 'operation': 'SYNC', 'status': 'SUCCEEDED', 'phase': 'COMPLETE',\n"
    "              'error_category': 'NONE', 'pointer_state': 'READBACK_CONFIRMED', 'run_id': Path(run_dir).name,\n"
    "              'cli_attempts_total': 3, 'last_cli_attempts': 1, 'last_cli_exit_code': 0, 'objects_uploaded': 14,\n"
    "              'objects_reused': 0, 'objects_verified': 14}\n"
    "    record.update(override)\n"
    "    with open(outcome_path, 'x', encoding='utf-8') as stream:\n"
    "        json.dump(record, stream, separators=(',', ':'))\n"
    "    print('SYNC_OUTCOME ' + json.dumps(record, separators=(',', ':')))\n")
FAILED_PUT = dict(status="FAILED", phase="OBJECT_PUT", error_category="UNKNOWN", pointer_state="NOT_ATTEMPTED",
                  cli_attempts_total=3, last_cli_attempts=3, last_cli_exit_code=1, objects_uploaded=0, objects_verified=0)
FAILED_UNCONFIRMED = dict(status="FAILED", phase="POINTER_READBACK", error_category="READBACK_MISMATCH",
                          pointer_state="ATTEMPTED_UNCONFIRMED", last_cli_exit_code=0)


def sync_stub(code: int = 0, overrides: dict | None = None, raw: str | None = None, write: bool = True) -> str:
    """A stub sync: prints what the real one prints, writes the outcome (the overrides over a confirmed success, or the
    raw bytes) unless write is False, then exits with code."""
    body = (SYNC_PRELUDE + "print('SYNCED ' + run_dir)\nprint('SYNC_OUTCOME_PATH ' + outcome_path)\n"
            "print('wrangler notice on stderr', file=sys.stderr)\n")
    if code:
        body += "print('Traceback: synthetic failure', file=sys.stderr)\n"
    if write and raw is not None:
        body += f"open(outcome_path, 'x', encoding='utf-8').write({raw!r})\n"
    elif write:
        body += f"write_outcome(**{overrides or {}!r})\n"
    return body + f"sys.exit({code})\n"


SYNC_OK = sync_stub()
SYNC_FAIL = sync_stub(3, FAILED_PUT)  # exit 3 with a FAILED outcome, pointer not attempted
OUTCOME_LINE = "SEALED_REFRESH_OUTCOME "
OUTCOME_PATH = re.compile(r"SYNC_OUTCOME_PATH .*\\data\\cache\\sealed-sync-[0-9a-f]{32}\.json")


class Run(NamedTuple):
    code: int
    log: str
    stdout: str
    outcome: dict  # the parsed SEALED_REFRESH_OUTCOME line ({} when the script printed none)


def parse_outcome(text: str) -> dict:
    lines = [line for line in text.splitlines() if line.startswith(OUTCOME_LINE)]
    return json.loads(lines[-1][len(OUTCOME_LINE):]) if lines else {}


def run_env() -> dict:
    """The script runs `$env:PROJECT_PYTHON` (else `python` from PATH): pin it to the interpreter running this test."""
    return {**os.environ, "PROJECT_PYTHON": sys.executable}


def read_log(root: Path) -> str:
    path = root / "data" / "cache" / "sealed-refresh.log"
    return path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""


def shells() -> list[str]:
    return [shell for shell in ("powershell", "pwsh") if shutil.which(shell)]


class HourlyRefreshScriptTests(unittest.TestCase):
    def run_copy(self, shell: str, publish: str, sync: str) -> Run:
        with tempfile.TemporaryDirectory() as tmp:
            scripts = Path(tmp) / "scripts"
            scripts.mkdir()
            shutil.copy(SCRIPT, scripts / SCRIPT.name)
            (scripts / "v213_operation_lock.ps1").write_text(LOCK_STUB, encoding="utf-8")
            (scripts / "run_daily_data_refresh.ps1").write_text("exit 0\n", encoding="utf-8")
            (scripts / "publish_sealed_snapshot.py").write_text(publish, encoding="utf-8")
            (scripts / "sync_sealed_snapshot_kv.py").write_text(sync, encoding="utf-8")
            done = subprocess.run([shell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
                                   str(scripts / SCRIPT.name)], capture_output=True, timeout=180, env=run_env())
            log = read_log(Path(tmp))
            stdout = done.stdout.decode("utf-8", errors="replace")
            self.assertEqual(parse_outcome(stdout), parse_outcome(log), (shell, "host line differs from the logged line"))
            self.assertEqual(sum(line.startswith(OUTCOME_LINE) for line in log.splitlines()), 1, (shell, log))
            return Run(done.returncode, log, stdout, parse_outcome(log))

    def test_stderr_is_logged_and_the_printed_run_is_synced(self):
        if not shells():
            self.skipTest("PowerShell not available")
        for shell, run in _parallel(lambda s: (s, self.run_copy(s, PUBLISH_OK, SYNC_OK)), shells()):
            self.assertEqual(run.code, 0, (shell, run.log))
            self.assertIn("SyntheticWarning: noisy stderr line", run.log)
            self.assertIn("wrangler notice on stderr", run.log)
            self.assertIn("SYNCED ", run.log)
            self.assertIn(RUN_ID, run.log.split("SYNCED ", 1)[1].splitlines()[0])
            self.assertRegex(run.log, OUTCOME_PATH)  # the caller hands the sync a fresh sealed-sync-<guid>.json
            # replaces 'REFRESH OK run=<id> pointer last': the confirmed pointer is the only success
            self.assertEqual(run.outcome, {
                "schema_version": 1, "primary_exit": 0, "primary_phase": "COMPLETE", "error_category": "NONE",
                "pointer_state": "READBACK_CONFIRMED", "run_id": RUN_ID, "local_maintenance": None,
                "secondary_log_failure": False, "publication_confirmed": True, "publication_operation_succeeded": True},
                (shell, run.log))

    def test_sync_failure_and_missing_run_id_are_logged(self):
        if not shells():
            self.skipTest("PowerShell not available")
        shs = shells()
        tasks = [(s, "fail", PUBLISH_OK, SYNC_FAIL) for s in shs] + [(s, "norun", PUBLISH_NO_RUN, SYNC_OK) for s in shs]
        done = {(s, k): r for s, k, r in _parallel(lambda t: (t[0], t[1], self.run_copy(t[0], t[2], t[3])), tasks)}
        for shell in shs:
            run = done[(shell, "fail")]
            self.assertEqual(run.code, 3, (shell, run.log))
            self.assertIn("Traceback: synthetic failure", run.log)
            # replaces 'SYNC FAILED exit=3': the sync's exit code and its FAILED outcome, pointer never attempted
            self.assertEqual(run.outcome["primary_exit"], 3)
            self.assertEqual((run.outcome["primary_phase"], run.outcome["error_category"], run.outcome["pointer_state"]),
                             ("OBJECT_PUT", "UNKNOWN", "NOT_ATTEMPTED"))
            self.assertEqual((run.outcome["publication_confirmed"], run.outcome["publication_operation_succeeded"]), (False, False))
            self.assertEqual(run.outcome["run_id"], RUN_ID)
            run = done[(shell, "norun")]
            self.assertNotEqual(run.code, 0)
            # replaces 'GENERATE FAILED run id not printed': no run id, so the sync never starts
            self.assertEqual((run.outcome["primary_exit"], run.outcome["primary_phase"], run.outcome["error_category"],
                              run.outcome["pointer_state"], run.outcome["run_id"]),
                             (1, "GENERATE", "GENERATED_RUN_UNCONFIRMED", "NOT_ATTEMPTED", None))  # no run id: JSON null
            self.assertFalse(run.outcome["publication_confirmed"])
            self.assertNotIn("SYNCED", run.log)

    def test_a_crashing_publisher_never_reaches_the_sync(self):
        if not shells():
            self.skipTest("PowerShell not available")
        for shell, run in _parallel(lambda s: (s, self.run_copy(s, PUBLISH_CRASH, SYNC_OK)), shells()):
            self.assertEqual(run.code, 2, (shell, run.log))
            self.assertIn("Traceback: synthetic publish crash", run.log)
            self.assertEqual((run.outcome["primary_exit"], run.outcome["error_category"], run.outcome["pointer_state"]),
                             (2, "GENERATION_FAILED", "NOT_ATTEMPTED"))
            self.assertNotIn("SYNCED", run.log)

    def test_retained_publisher_never_replays_or_syncs_or_claims_readback(self):
        if not shells():
            self.skipTest("PowerShell not available")
        for shell, run in _parallel(
            lambda s: (s, self.run_copy(s, PUBLISH_RETAINED, 'raise AssertionError("sync must not start")\n')), shells()
        ):
            self.assertEqual(run.code, 0, (shell, run.log))
            self.assertEqual((run.outcome["retained_last_good"], run.outcome["retention_reason"],
                              run.outcome["pointer_state"]), (True, "NO_CHANGE", "NOT_ATTEMPTED"))
            self.assertFalse(run.outcome["publication_confirmed"])
            self.assertFalse(run.outcome["publication_operation_succeeded"])
            self.assertNotIn("SYNC_OUTCOME", run.log)

    def test_no_newest_folder_guess(self):
        text = SCRIPT.read_text(encoding="utf-8")
        self.assertNotIn("Sort-Object LastWriteTime", text)
        self.assertIn("Invoke-LoggedNative", text)


class SyncOutcomeContractTests(unittest.TestCase):
    """The caller trusts only an outcome file Read-SafeSyncOutcome accepts for ITS run (commit 52c7733): an exit 0 alone
    is never publication, so a missing, malformed or contradicting outcome fails the run and the pointer stays UNKNOWN."""

    run_copy = HourlyRefreshScriptTests.run_copy

    def setUp(self):
        if not shells():
            self.skipTest("PowerShell not available")

    def refused(self, run: Run, shell: str, code: int = 1, phase: str = "SYNC") -> None:
        self.assertEqual(run.code, code, (shell, run.log))
        self.assertEqual(run.outcome["primary_exit"], code)
        self.assertEqual((run.outcome["error_category"], run.outcome["pointer_state"], run.outcome["primary_phase"]),
                         ("SYNC_OUTCOME_UNAVAILABLE", "UNKNOWN", phase), (shell, run.log))
        self.assertEqual((run.outcome["publication_confirmed"], run.outcome["publication_operation_succeeded"]), (False, False))

    def test_exit_zero_without_an_outcome_is_refused(self):
        for shell, run in _parallel(lambda s: (s, self.run_copy(s, PUBLISH_OK, sync_stub(0, write=False))), shells()):
            self.assertIn("SYNCED ", run.log)  # the sync really ran and exited 0
            self.refused(run, shell)

    def test_a_nonzero_exit_without_an_outcome_keeps_its_exit_code(self):
        for shell, run in _parallel(lambda s: (s, self.run_copy(s, PUBLISH_OK, sync_stub(5, write=False))), shells()):
            self.refused(run, shell, code=5)

    def test_an_outcome_the_reader_rejects_is_refused_even_at_exit_zero(self):
        rejected = {
            "malformed JSON": dict(raw="{not json"),
            "oversize (> 8192 bytes)": dict(raw='{"pad":"' + "x" * 9000 + '"}'),
            "another run id": dict(overrides={"run_id": "20260926T000000Z-ffffffffffff"}),
            "another operation": dict(overrides={"operation": "WATCHDOG"}),
            "schema_version 2": dict(overrides={"schema_version": 2}),
            "unknown pointer_state": dict(overrides={"pointer_state": "MAYBE"}),
            "unknown error_category": dict(overrides={"error_category": "PARSE_FAILED"}),
            "unknown phase": dict(overrides={"phase": "POINTER_READ"}),
            "wrong case": dict(overrides={"status": "succeeded"}),
            "string counter": dict(overrides={"cli_attempts_total": "3"}),
            "last attempts above total": dict(overrides={"cli_attempts_total": 1, "last_cli_attempts": 3}),
            "retained with fake readback": dict(overrides={"status": "RETAINED_LAST_GOOD", "retention_reason": "NO_CHANGE", "retained_run_id": RUN_ID}),
            "retained without last good": dict(overrides={"status": "RETAINED_LAST_GOOD", "pointer_state": "NOT_ATTEMPTED", "retention_reason": "WRITE_BUDGET"}),
        }
        items = [(shell, name, kwargs) for shell in shells() for name, kwargs in rejected.items()]
        for shell, name, run in _parallel(lambda item: (item[0], item[1], self.run_copy(item[0], PUBLISH_OK, sync_stub(0, **item[2]))), items):
            with self.subTest(shell=shell, outcome=name):
                self.refused(run, shell)

    def test_exit_zero_with_an_unproven_outcome_is_not_success(self):
        # (name, outcome, pointer observed confirmed): a confirmed pointer with a contradicting category still fails the
        # task (primary_exit 1) but is not undone, so publication_confirmed stays true and the operation did not succeed
        cases = (
            ("failed status", FAILED_UNCONFIRMED, False),
            ("pointer only attempted", dict(pointer_state="ATTEMPTED_UNCONFIRMED", phase="POINTER_READBACK"), False),
            ("category not NONE", dict(error_category="UNKNOWN"), True),
        )
        items = [(shell, name, overrides, confirmed) for shell in shells() for name, overrides, confirmed in cases]
        for shell, name, confirmed, run in _parallel(
            lambda item: (item[0], item[1], item[3], self.run_copy(item[0], PUBLISH_OK, sync_stub(0, item[2]))), items
        ):
            with self.subTest(shell=shell, outcome=name):
                self.assertEqual(run.code, 1, (shell, run.log))
                self.assertEqual(run.outcome["error_category"], "SYNC_SUCCESS_UNPROVEN")
                self.assertEqual(run.outcome["publication_confirmed"], confirmed)
                self.assertFalse(run.outcome["publication_operation_succeeded"])

    def test_an_unconfirmed_pointer_is_reported_as_unconfirmed(self):
        for shell, run in _parallel(lambda s: (s, self.run_copy(s, PUBLISH_OK, sync_stub(1, FAILED_UNCONFIRMED))), shells()):
            self.assertEqual(run.code, 1, (shell, run.log))
            self.assertEqual((run.outcome["primary_phase"], run.outcome["error_category"], run.outcome["pointer_state"]),
                             ("POINTER_READBACK", "READBACK_MISMATCH", "ATTEMPTED_UNCONFIRMED"))
            self.assertFalse(run.outcome["publication_confirmed"])

    def test_a_failed_exit_with_category_none_is_named_a_process_failure(self):
        for shell, run in _parallel(
            lambda s: (s, self.run_copy(s, PUBLISH_OK, sync_stub(4, dict(status="FAILED", phase="INPUT", pointer_state="NOT_ATTEMPTED")))),
            shells(),
        ):
            self.assertEqual((run.code, run.outcome["error_category"]), (4, "SYNC_PROCESS_FAILED"), (shell, run.log))

    def test_a_confirmed_pointer_survives_a_later_local_failure(self):
        # Header of the script: post-readback local failure fails the task but does not undo the observed confirmation.
        for shell, run in _parallel(lambda s: (s, self.run_copy(s, PUBLISH_OK, sync_stub(4))), shells()):
            self.assertEqual((run.code, run.outcome["error_category"], run.outcome["pointer_state"]),
                             (4, "SYNC_PROCESS_FAILED", "READBACK_CONFIRMED"), (shell, run.log))
            self.assertEqual((run.outcome["publication_confirmed"], run.outcome["publication_operation_succeeded"]), (True, False))

    def test_retained_sync_is_successful_without_pointer_confirmation(self):
        retained = {"status": "RETAINED_LAST_GOOD", "pointer_state": "NOT_ATTEMPTED",
                    "retention_reason": "WRITE_BUDGET", "retained_run_id": RUN_ID}
        for shell, run in _parallel(lambda s: (s, self.run_copy(s, PUBLISH_OK, sync_stub(0, retained))), shells()):
            self.assertEqual(run.code, 0, (shell, run.log))
            self.assertTrue(run.outcome["retained_last_good"])
            self.assertEqual(run.outcome["retention_reason"], "WRITE_BUDGET")
            self.assertFalse(run.outcome["publication_confirmed"])
            self.assertFalse(run.outcome["publication_operation_succeeded"])


# Carry-forward stubs: every step appends one line to trace.txt at the stub repo root, so the tests can assert order.
TRACE = ("import sys\nfrom pathlib import Path\nroot = Path(__file__).resolve().parents[1]\n"
         "def trace(line):\n    with open(root / 'trace.txt', 'a', encoding='utf-8') as f:\n        f.write(line + '\\n')\n")
CARRY_PUBLISH = TRACE + (
    "args = sys.argv[1:]\n"
    "if '--top20-insufficient' in args:\n    run, state = 'RUN_B', 'INSUFFICIENT'\n"
    "elif '--top20-bundle' in args and args.index('--top20-bundle') + 1 < len(args) and not args[args.index('--top20-bundle') + 1].startswith('--'):\n    run, state = 'RUN_C', 'CARRIED_FORWARD'\n"
    "elif '--top20-bundle' in args and '--identity-shards' in args:\n    run, state = 'RUN_A', 'CARRIED_FORWARD'\n"
    "else:\n    run, state = 'RUN_D', 'CARRIED_FORWARD'\n"
    "trace('PUBLISH ' + run + ' ' + ' '.join(a for a in args if a.startswith('--')))\n"
    "if (root / ('publish_fail_' + run)).exists():\n    print('Traceback: synthetic crash', file=sys.stderr)\n    sys.exit(2)\n"
    "ids = {'RUN_A': '20260926T010000Z-aaaaaaaaaaaa', 'RUN_B': '20260926T010000Z-bbbbbbbbbbbb',"
    " 'RUN_C': '20260926T010000Z-cccccccccccc', 'RUN_D': '20260926T010000Z-dddddddddddd'}\n"
    "if (root / 'retain').exists():\n"
    "    import json\n"
    "    print(json.dumps({'status':'RETAINED_LAST_GOOD','run_id':ids[run],'retained_run_id':ids[run],"
    "'retention_reason':'NO_CHANGE','pointer_state':'NOT_ATTEMPTED'}))\n"
    "    sys.exit(0)\n"
    "print('{')\nprint('  \"run_id\": \"' + ids[run] + '\",')\nprint('  \"top20_state\": \"' + state + '\"')\nprint('}')\n")
CARRY_REPLAY = TRACE + (
    "run = sys.argv[-1]\nfail = (root / ('replay_fail_' + run[-4:])).exists()\n"
    "trace('REPLAY ' + run[-4:] + (' FAIL' if fail else ' PASS'))\nsys.exit(1 if fail else 0)\n")
# sync_slow: the sync takes 2.5 s (the run ages past a 1 s post-seal budget); sync_fail: pointer written but unconfirmed.
CARRY_SYNC = TRACE + SYNC_PRELUDE + (
    "trace('SYNC ' + run_dir[-4:])\nprint('SYNC_ARG ' + run_dir)\nprint('SYNC_OUTCOME_PATH ' + outcome_path)\n"
    "if (root / 'sync_slow').exists():\n    time.sleep(2.5)\n"
    f"if (root / 'sync_fail').exists():\n    write_outcome(**{FAILED_UNCONFIRMED!r})\n    sys.exit(1)\n"
    "if (root / 'sync_unreadable').exists():\n    Path(outcome_path).write_text('NOT_JSON', encoding='utf-8')\n    sys.exit(0)\n"
    "write_outcome()\n")
CARRY_LKG = TRACE + (
    "cmd = sys.argv[1]\ntrace('LKG ' + ' '.join(a for a in sys.argv[1:4] if not Path(a).is_absolute()))\n"
    "if cmd == 'due':\n    print('{\"due\": ' + ('false' if (root / 'not_due').exists() else 'true') + '}')\n")
ROTATION_STUB = "Add-Content -Path (Join-Path (Split-Path -Parent $PSScriptRoot) 'trace.txt') -Value 'ROTATION'\nexit 0\n"
REFRESH_STUB = ("param([string]$ProjectRoot, [switch]$NoModelBridge, [switch]$NoTunnel, [switch]$NoSync, [switch]$NoAutoActivation)\n"
                "Add-Content -Path (Join-Path $PSScriptRoot 'trace.txt') -Value ('REFRESH nosync=' + [bool]$NoSync)\n"
                "if (Test-Path (Join-Path $PSScriptRoot 'refresh_hang')) { Start-Sleep -Seconds 120 }\nexit 0\n")
PRIMARY_ARGS = "--live-clock --reconcile-confirmed --snapshot-root"
FIRST_SEAL = "PUBLISH RUN_A " + PRIMARY_ARGS + " --top20-bundle --identity-shards --bottleneck-v3 --market-observations --price-shards"
WITHOUT_IDENTITY_SEAL = "PUBLISH RUN_D " + PRIMARY_ARGS + " --top20-bundle --bottleneck-v3 --market-observations --price-shards"
INSUFFICIENT_SEAL = "PUBLISH RUN_B " + PRIMARY_ARGS + " --top20-insufficient --market-observations --price-shards"
DEFAULT_SEAL = "PUBLISH RUN_D " + PRIMARY_ARGS + " --identity-shards --market-observations --price-shards --bottleneck-v3"


def without_rotation(trace: list[str]) -> list[str]:
    """Rows that do not test the post-pointer daily data refresh drop its ROTATION line; that refresh has its own row,
    CarryForwardHourlyTests.test_the_daily_data_refresh_runs_after_the_pointer."""
    return [line for line in trace if line != "ROTATION"]


class CarryForwardHourlyTests(unittest.TestCase):
    """-CarryForwardTop20: seal first, replay fallback, refresh only after the pointer, bounded, backoff-gated."""

    _CARRY_RESULTS: dict = {}

    @staticmethod
    def _exec_carry(shell: str, markers: tuple[str, ...] = (), carry: bool = True,
                    extra: tuple[str, ...] = (), run_dirs: tuple[str, ...] = ()) -> tuple[int, list[str], str, float, str, dict, list[str], str]:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scripts = root / "scripts"
            scripts.mkdir()
            shutil.copy(SCRIPT, scripts / SCRIPT.name)
            (scripts / "v213_operation_lock.ps1").write_text(LOCK_STUB, encoding="utf-8")
            (scripts / "run_daily_data_refresh.ps1").write_text(ROTATION_STUB, encoding="utf-8")
            (scripts / "publish_sealed_snapshot.py").write_text(CARRY_PUBLISH, encoding="utf-8")
            (scripts / "stage_sealed_replay.py").write_text(CARRY_REPLAY, encoding="utf-8")
            (scripts / "sync_sealed_snapshot_kv.py").write_text(CARRY_SYNC, encoding="utf-8")
            (scripts / "top20_carry_forward.py").write_text(CARRY_LKG, encoding="utf-8")
            (root / "run-v213-local.ps1").write_text(REFRESH_STUB, encoding="utf-8")
            for marker in markers:
                (root / marker).write_text("1", encoding="utf-8")
            snapshots = root / "data" / "v213-snapshots"
            for name in run_dirs:
                (snapshots / name).mkdir(parents=True)
            command = [shell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(scripts / SCRIPT.name)]
            if carry:
                command += ["-CarryForwardTop20", "-RefreshTimeoutSeconds", "5", "-TabbyUrl", "http://127.0.0.1:9", *extra]
            started = time.monotonic()
            done = subprocess.run(command, capture_output=True, timeout=240, env=run_env())
            elapsed = time.monotonic() - started
            trace_path = root / "trace.txt"
            trace = trace_path.read_text(encoding="utf-8").splitlines() if trace_path.exists() else []
            log = read_log(root)
            stdout = done.stdout.decode("utf-8", errors="replace")
            outcome = parse_outcome(log)
            remaining = sorted(p.name for p in snapshots.iterdir()) if snapshots.exists() else []
            return done.returncode, trace, log, elapsed, stdout, outcome, remaining, shell

    @classmethod
    def setUpClass(cls):
        shs = shells()
        cls._CARRY_RESULTS = {}
        if not shs:
            return
        old = ("20260925T010000Z-111111111111", "20260925T020000Z-222222222222", "20260925T030000Z-333333333333", "keep-me")
        specs = [
            (("refresh_hang",), True, (), ()),  # longest (5s sleep): launch first so it overlaps everything else
            (("sync_slow",), True, ("-PostSealBudgetSeconds", "1"), ()),
            ((), True, (), ()),
            (("retain", "not_due"), True, (), ()),
            (("not_due",), True, (), ()),
            (("replay_fail_aaaa", "not_due"), True, (), ()),
            (("replay_fail_aaaa", "replay_fail_dddd", "not_due"), True, (), ()),
            (("replay_fail_aaaa", "replay_fail_dddd", "replay_fail_bbbb"), True, (), ()),
            (("replay_fail_cccc",), True, (), ()),
            (("not_due",), True, ("-SnapshotRoot", r"data\v213-snapshots"), ()),
            (("publish_fail_RUN_A", "not_due"), True, (), ()),
            (("not_due",), True, ("-SnapshotRoot", r"data\v213-snapshots", "-KeepRuns", "2"), old + ("20260926T010000Z-aaaaaaaaaaaa",)),
            (("not_due", "sync_fail"), True, ("-SnapshotRoot", r"data\v213-snapshots", "-KeepRuns", "2"), old + ("20260926T010000Z-aaaaaaaaaaaa",)),
            ((), True, ("-PostSealBudgetSeconds", "0"), ()),
            ((), False, (), ()),
        ]
        jobs = [(shell, m, c, ex, rd) for m, c, ex, rd in specs for shell in shs]
        for key, res in _parallel(lambda j: (j, cls._exec_carry(*j)), jobs, max_workers=10):
            cls._CARRY_RESULTS[key] = res

    def run_carry(self, shell: str, markers: tuple[str, ...] = (), carry: bool = True,
                  extra: tuple[str, ...] = (), run_dirs: tuple[str, ...] = ()) -> tuple[int, list[str], str, float]:
        key = (shell, markers, carry, extra, run_dirs)
        res = self._CARRY_RESULTS.get(key) or self._exec_carry(shell, markers, carry, extra, run_dirs)
        code, trace, log, elapsed, stdout, outcome, remaining, _ = res
        self.stdout = stdout
        self.outcome = outcome
        self.assertEqual(parse_outcome(self.stdout), self.outcome, (shell, "host line differs from the logged line"))
        self.remaining = remaining
        return code, trace, log, elapsed

    def setUp(self):
        if not shells():
            self.skipTest("PowerShell not available")

    def maintenance(self) -> dict:
        return self.outcome["local_maintenance"]

    def test_seals_before_refresh_and_promotes_a_replayed_candidate(self):
        for shell in shells():
            code, trace, log, _ = self.run_carry(shell)
            self.assertEqual(code, 0, (shell, log))
            trace = without_rotation(trace)
            self.assertEqual(trace[:3], [FIRST_SEAL, "REPLAY aaaa PASS", "SYNC aaaa"], trace)
            self.assertEqual(trace[3:5], ["LKG due", "REFRESH nosync=True"], trace)
            self.assertEqual(trace[5], "PUBLISH RUN_C --live-clock --top20-bundle --snapshot-root", trace)
            self.assertEqual(trace[6:], ["REPLAY cccc PASS", "LKG promote --candidate", "LKG record --result ok"], trace)
            self.assertIn("LOCAL_MODEL_UNAVAILABLE", log)  # no resolver in the fixture root
            # replaces 'TOP20 CANDIDATE OK': the candidate became the LKG, after a confirmed pointer
            self.assertEqual((self.outcome["primary_exit"], self.outcome["pointer_state"], self.outcome["publication_confirmed"]),
                             (0, "READBACK_CONFIRMED", True))
            self.assertEqual((self.maintenance()["top20_status"], self.maintenance()["top20_exit"]), ("LOCAL_LKG_PROMOTED", 0))
            self.assertEqual(self.maintenance()["prune_status"], "DONE")
            self.assertRegex(log, OUTCOME_PATH)

    def test_retained_carry_skips_replay_sync_and_fallback_tiers(self):
        for shell in shells():
            code, trace, log, _ = self.run_carry(shell, ("retain", "not_due"))
            self.assertEqual(code, 0, (shell, log))
            self.assertEqual(trace, [FIRST_SEAL, "ROTATION", "LKG due"])
            self.assertTrue(self.outcome["retained_last_good"])
            self.assertFalse(self.outcome["publication_confirmed"])
            self.assertFalse(self.outcome["publication_operation_succeeded"])

    # From 52c7733 to FIX-R1 the default (guidance-off) carry-forward run built $dailyArgs as $null, Start-Process refused the
    # null element and the catch recorded data_status LOCAL_EXCEPTION, so this daily data refresh never ran.
    def test_the_daily_data_refresh_runs_after_the_pointer(self):
        for shell in shells():
            code, trace, log, _ = self.run_carry(shell, ("not_due",))
            self.assertEqual(code, 0, (shell, log))
            self.assertEqual(trace[:5], [FIRST_SEAL, "REPLAY aaaa PASS", "SYNC aaaa", "ROTATION", "LKG due"], trace)
            self.assertEqual((self.maintenance()["data_status"], self.maintenance()["data_exit"]), ("LOCAL_REFRESH_COMPLETED", 0))

    def test_identity_replay_failure_keeps_the_carried_top20(self):
        for shell in shells():
            code, trace, log, _ = self.run_carry(shell, ("replay_fail_aaaa", "not_due"))
            self.assertEqual(code, 0, (shell, log))
            self.assertEqual(trace[:5], [FIRST_SEAL, "REPLAY aaaa FAIL",
                                         WITHOUT_IDENTITY_SEAL, "REPLAY dddd PASS", "SYNC dddd"], trace)
            self.assertIn("REPLAY FAILED run=20260926T010000Z-aaaaaaaaaaaa tier=OK", log)
            self.assertEqual((self.outcome["primary_exit"], self.outcome["run_id"], self.outcome["pointer_state"]),
                             (0, "20260926T010000Z-dddddddddddd", "READBACK_CONFIRMED"))

    def test_replay_failure_republishes_insufficient_and_still_syncs(self):
        for shell in shells():
            code, trace, log, _ = self.run_carry(shell, ("replay_fail_aaaa", "replay_fail_dddd", "not_due"))
            self.assertEqual(code, 0, (shell, log))
            self.assertEqual(trace[2:7], [WITHOUT_IDENTITY_SEAL, "REPLAY dddd FAIL",
                                          INSUFFICIENT_SEAL, "REPLAY bbbb PASS", "SYNC bbbb"], trace)
            self.assertIn("REPLAY FAILED", log)
            self.assertNotIn("REFRESH nosync=True", trace)
            self.assertEqual((self.outcome["primary_exit"], self.outcome["run_id"]), (0, "20260926T010000Z-bbbbbbbbbbbb"))

    def test_both_replays_failing_leave_the_pointer_untouched(self):
        # 52c7733 intent: local maintenance follows the publication ATTEMPT even on failure (script header), so ROTATION
        # and the Top20 refresh may run now; the guarded invariant is that no sync starts, the pointer is NOT_ATTEMPTED,
        # the run fails, and nothing is pruned against an unconfirmed pointer.
        for shell in shells():
            code, trace, log, _ = self.run_carry(shell, ("replay_fail_aaaa", "replay_fail_dddd", "replay_fail_bbbb"))
            self.assertNotEqual(code, 0)
            self.assertFalse([line for line in trace if line.startswith("SYNC")], trace)
            self.assertEqual(trace[:6], [FIRST_SEAL, "REPLAY aaaa FAIL", WITHOUT_IDENTITY_SEAL,
                                         "REPLAY dddd FAIL", INSUFFICIENT_SEAL, "REPLAY bbbb FAIL"], trace)
            # replaces 'GENERATE FAILED stage=REPLAY (pointer untouched)'
            self.assertEqual((self.outcome["primary_exit"], self.outcome["primary_phase"], self.outcome["error_category"],
                              self.outcome["pointer_state"], self.outcome["run_id"]),
                             (code, "REPLAY", "GENERATION_OR_REPLAY_FAILED", "NOT_ATTEMPTED", ""))
            self.assertEqual((self.outcome["publication_confirmed"], self.outcome["publication_operation_succeeded"]), (False, False))
            self.assertEqual(self.maintenance()["prune_status"], "SKIPPED_PUBLICATION_UNCONFIRMED")

    def test_refresh_timeout_kills_the_tree_after_the_seal_and_records_backoff(self):
        for shell in shells():
            code, trace, log, elapsed = self.run_carry(shell, ("refresh_hang",))
            self.assertEqual(code, 0, (shell, log))
            self.assertLess(trace.index("SYNC aaaa"), trace.index("REFRESH nosync=True"))
            self.assertIn("TOP20_REFRESH TIMEOUT after 5s", log)
            self.assertIn("LKG record --result fail", trace)
            self.assertNotIn("LKG promote --candidate", trace)
            self.assertLess(elapsed, 90)
            # the refresh failure (exit 124 = killed) never changes the primary result
            self.assertEqual((self.outcome["primary_exit"], self.maintenance()["top20_status"], self.maintenance()["top20_exit"]),
                             (0, "REFRESH_FAILED", 124))

    def test_backoff_or_fresh_lkg_skips_the_refresh(self):
        for shell in shells():
            code, trace, log, _ = self.run_carry(shell, ("not_due",))
            self.assertEqual(code, 0, (shell, log))
            self.assertEqual(trace[-1], "LKG due", trace)
            self.assertNotIn("REFRESH nosync=True", trace)
            self.assertEqual((self.maintenance()["top20_status"], self.maintenance()["top20_exit"]), ("NOT_DUE_OR_BACKOFF", 0))

    def test_a_failed_candidate_replay_never_replaces_the_lkg(self):
        for shell in shells():
            code, trace, log, _ = self.run_carry(shell, ("replay_fail_cccc",))
            self.assertEqual(code, 0, (shell, log))
            self.assertNotIn("LKG promote --candidate", trace)
            self.assertEqual(trace[-1], "LKG record --result fail", trace)
            self.assertEqual((self.maintenance()["top20_status"], self.maintenance()["top20_exit"]), ("CANDIDATE_FAILED", 1))

    def test_snapshot_root_moves_sealed_runs_out_of_the_attested_tree(self):
        for shell in shells():
            code, trace, log, _ = self.run_carry(shell, ("not_due",), extra=("-SnapshotRoot", r"data\v213-snapshots"))
            self.assertEqual(code, 0, (shell, log))
            self.assertRegex(log, r"SYNC_ARG .*\\data\\v213-snapshots\\20260926T010000Z-aaaaaaaaaaaa")

    def test_a_crashing_lazy_tier_falls_through_to_the_next_tier(self):
        for shell in shells():
            code, trace, log, _ = self.run_carry(shell, ("publish_fail_RUN_A", "not_due"))
            self.assertEqual(code, 0, (shell, log))
            self.assertEqual(trace[1:4], [WITHOUT_IDENTITY_SEAL, "REPLAY dddd PASS", "SYNC dddd"], trace)
            self.assertIn("GENERATE FAILED tier=", log)

    def test_old_runs_under_the_snapshot_root_are_pruned_after_the_seal(self):
        old = ("20260925T010000Z-111111111111", "20260925T020000Z-222222222222", "20260925T030000Z-333333333333", "keep-me")
        for shell in shells():
            code, trace, log, _ = self.run_carry(shell, ("not_due",), extra=("-SnapshotRoot", r"data\v213-snapshots", "-KeepRuns", "2"),
                                                 run_dirs=old + ("20260926T010000Z-aaaaaaaaaaaa",))
            self.assertEqual(code, 0, (shell, log))
            self.assertEqual(self.remaining, ["20260925T030000Z-333333333333", "20260926T010000Z-aaaaaaaaaaaa", "keep-me"])
            self.assertEqual(self.maintenance()["prune_status"], "DONE")

    def test_nothing_is_pruned_when_the_pointer_is_unconfirmed(self):
        # New under 52c7733 ("never prune against a guessed current pointer after failed/unconfirmed sync").
        old = ("20260925T010000Z-111111111111", "20260925T020000Z-222222222222", "20260925T030000Z-333333333333", "keep-me")
        for shell in shells():
            code, trace, log, _ = self.run_carry(shell, ("not_due", "sync_fail"),
                                                 extra=("-SnapshotRoot", r"data\v213-snapshots", "-KeepRuns", "2"),
                                                 run_dirs=old + ("20260926T010000Z-aaaaaaaaaaaa",))
            self.assertEqual(code, 1, (shell, log))
            self.assertEqual(self.remaining, sorted(old + ("20260926T010000Z-aaaaaaaaaaaa",)))
            self.assertEqual((self.outcome["primary_phase"], self.outcome["error_category"], self.outcome["pointer_state"]),
                             ("POINTER_READBACK", "READBACK_MISMATCH", "ATTEMPTED_UNCONFIRMED"))
            self.assertEqual(self.maintenance()["prune_status"], "SKIPPED_PUBLICATION_UNCONFIRMED")
            self.assertEqual(trace[-1], "LKG due", trace)  # maintenance still ran, within the same budget

    def test_an_exhausted_post_seal_budget_skips_the_refreshes(self):
        # 52c7733 rejects -PostSealBudgetSeconds 0 (BUDGET_INVALID, see the next row), so the budget is exhausted the way
        # the task meets it: a 1 s budget and a sync that takes 2.5 s.
        for shell in shells():
            code, trace, log, _ = self.run_carry(shell, ("sync_slow",), extra=("-PostSealBudgetSeconds", "1"))
            self.assertEqual(code, 0, (shell, log))
            self.assertEqual(trace, [FIRST_SEAL, "REPLAY aaaa PASS", "SYNC aaaa"], trace)
            # replaces 'POST_SEAL SKIPPED Top20 refresh'
            self.assertEqual((self.maintenance()["data_status"], self.maintenance()["top20_status"]), ("SKIPPED_BUDGET", "SKIPPED_BUDGET"))
            self.assertEqual((self.outcome["primary_exit"], self.outcome["publication_confirmed"]), (0, True))

    def test_a_zero_post_seal_budget_is_refused_before_any_work(self):
        for shell in shells():
            code, trace, log, _ = self.run_carry(shell, extra=("-PostSealBudgetSeconds", "0"))
            self.assertEqual(code, 1, (shell, self.stdout))
            self.assertIn("SEALED_REFRESH_FAILED phase=ROOT_OR_PREREQUISITE pointer_state=NOT_ATTEMPTED maintenance=NOT_ADMITTED", self.stdout)
            self.assertEqual((trace, log, self.outcome), ([], "", {}))  # no publish, no log, no outcome line

    def test_switch_off_keeps_the_default_flow(self):
        for shell in shells():
            code, trace, log, _ = self.run_carry(shell, carry=False)
            self.assertEqual(code, 0, (shell, log))
            self.assertEqual(trace, ["ROTATION", DEFAULT_SEAL, "SYNC dddd"])
            self.assertEqual((self.outcome["primary_exit"], self.outcome["local_maintenance"]), (0, None))  # no maintenance off-switch


class MachineIndependentProductFailureTests(unittest.TestCase):
    """Typed machine failure must not suppress a separately sealed product root."""

    def run_failure(self, shell: str, *, bad_sync: bool = False, unreadable_sync: bool = False,
                    machine_reason: str | None = None):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scripts = root / "scripts"
            scripts.mkdir()
            shutil.copy(SCRIPT, scripts / SCRIPT.name)
            (scripts / "v213_operation_lock.ps1").write_text(LOCK_STUB, encoding="utf-8")
            # No machine credentials or producer. Missing guidance prerequisites
            # deliberately trigger typed MACHINE_INPUTS_UNAVAILABLE.
            (scripts / "run_daily_data_refresh.ps1").write_text("throw 'SECOND_PRODUCER_FORBIDDEN'\n", encoding="utf-8")
            (scripts / "run_independent_product_refresh.ps1").write_text(
                "Add-Content -Path (Join-Path (Split-Path -Parent $PSScriptRoot) 'trace.txt') -Value 'PRODUCT_CACHES'\nexit 0\n",
                encoding="utf-8")
            (scripts / "publish_sealed_snapshot.py").write_text(
                'raise AssertionError("SECOND_RANKING_PRODUCER_FORBIDDEN")\n', encoding="utf-8")
            (scripts / "top20_carry_forward.py").write_text(
                'raise AssertionError("SECOND_TOP20_PRODUCER_FORBIDDEN")\n', encoding="utf-8")
            product_run = "20260926T010000Z-cccccccccccc"
            product_stage = TRACE + (
                "import json\n"
                "assert '--products-only' in sys.argv and '--snapshot-root' in sys.argv\n"
                "trace('PRODUCTS_ONLY')\n"
                f"print(json.dumps({{'status':'STAGED_INDEPENDENT_PRODUCTS','run_id':'{product_run}'}}))\n"
            )
            (scripts / "ranking_confirmed_heartbeat.py").write_text(product_stage, encoding="utf-8")
            (scripts / "stage_sealed_replay.py").write_text(CARRY_REPLAY, encoding="utf-8")
            (scripts / "sync_sealed_snapshot_kv.py").write_text(CARRY_SYNC, encoding="utf-8")
            if machine_reason is not None:
                if machine_reason not in ("MACHINE_EVIDENCE_LIMIT", "MACHINE_EXPORT_UNAVAILABLE",
                                          "GUIDANCE_MACHINE_PROVIDER_UNAVAILABLE"):
                    raise ValueError("UNSUPPORTED_TYPED_REASON")
                backend = (
                    "function Invoke-GuidanceObservedProcess { param($Label,$Executable,$Arguments,$WorkingDirectory,$RemainingMilliseconds,$MachineRunId)\n"
                    " [pscustomobject]@{Completed=$false;Attempted=$true;ExitCode=1;Status='EXIT_OBSERVED';"
                    f"MachineReason='{machine_reason}';MachineBundle=$null}}\n"
                    "}\nfunction Wait-GuidanceCustody { }\n"
                    "Export-ModuleMember -Function Invoke-GuidanceObservedProcess,Wait-GuidanceCustody\n"
                )
                (scripts / "revenue_guidance_backend.psm1").write_text(backend, encoding="utf-8")
            if bad_sync:
                (root / "sync_fail").write_text("1", encoding="utf-8")
            if unreadable_sync:
                (root / "sync_unreadable").write_text("1", encoding="utf-8")
            command = [shell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                       "-File", str(scripts / SCRIPT.name), "-GuidanceMachinePublicationEnabled"]
            if machine_reason is not None:
                command.extend(("-GuidanceAutoUpdateEnabled", "-GuidanceDirtyRebuildEnabled"))
            done = subprocess.run(command, cwd=root, capture_output=True, timeout=90, env=run_env())
            trace = (root / "trace.txt").read_text(encoding="utf-8").splitlines()
            outcome = parse_outcome(done.stdout.decode("utf-8", errors="replace"))
            return done.returncode, trace, outcome

    def test_typed_failure_still_syncs_independent_products_without_ranking_export(self):
        for shell, (code, trace, outcome) in _parallel(lambda s: (s, self.run_failure(s)), shells()):
            self.assertEqual(code, 2, (shell, trace, outcome))
            self.assertEqual(trace, ["PRODUCT_CACHES", "PRODUCTS_ONLY", "REPLAY cccc PASS", "SYNC cccc"])
            self.assertEqual((outcome["primary_exit"], outcome["error_category"],
                              outcome["primary_phase"]), (2, "MACHINE_INPUTS_UNAVAILABLE", "MACHINE_PRESEAL"))
            self.assertEqual((outcome["publication_confirmed"], outcome["publication_operation_succeeded"]),
                             (True, False))
            independent = outcome["independent_products"]
            self.assertEqual((independent["status"], independent["exit"], independent["pointer_state"]),
                             ("PRODUCTS_PUBLISHED", 0, "READBACK_CONFIRMED"))
            self.assertEqual(independent["run_id"], "20260926T010000Z-cccccccccccc")
            self.assertEqual((independent["cache_refresh"], independent["cache_refresh_exit"]), ("COMPLETED", 0))
            self.assertEqual(outcome["local_maintenance"]["top20_status"], "NOT_ADMITTED")

    def test_all_typed_machine_failures_continue_independent_products(self):
        reasons = ("MACHINE_EVIDENCE_LIMIT", "MACHINE_EXPORT_UNAVAILABLE", "GUIDANCE_MACHINE_PROVIDER_UNAVAILABLE")
        items = [(shell, reason) for shell in shells() for reason in reasons]
        for shell, reason, (code, trace, outcome) in _parallel(lambda sr: (sr[0], sr[1], self.run_failure(sr[0], machine_reason=sr[1])), items):
            with self.subTest(shell=shell, reason=reason):
                self.assertEqual(code, 2, (trace, outcome))
                self.assertEqual(outcome["error_category"], reason)
                self.assertEqual(trace, ["PRODUCT_CACHES", "PRODUCTS_ONLY", "REPLAY cccc PASS", "SYNC cccc"])
                self.assertEqual(outcome["independent_products"]["status"], "PRODUCTS_PUBLISHED")
                self.assertTrue(outcome["publication_confirmed"])
                self.assertFalse(outcome["publication_operation_succeeded"])

    def test_unreadable_product_sync_outcome_is_unknown_not_unattempted(self):
        for shell, (code, trace, outcome) in _parallel(lambda s: (s, self.run_failure(s, unreadable_sync=True)), shells()):
            self.assertEqual(code, 2, (shell, trace, outcome))
            self.assertEqual(trace, ["PRODUCT_CACHES", "PRODUCTS_ONLY", "REPLAY cccc PASS", "SYNC cccc"])
            self.assertEqual(outcome["error_category"], "MACHINE_INPUTS_UNAVAILABLE")
            self.assertEqual(outcome["pointer_state"], "UNKNOWN")
            self.assertEqual(outcome["independent_products"]["pointer_state"], "UNKNOWN")
            self.assertEqual(outcome["independent_products"]["status"], "UNAVAILABLE")
            self.assertFalse(outcome["publication_confirmed"])
            self.assertFalse(outcome["publication_operation_succeeded"])

    def test_unconfirmed_products_do_not_turn_a_machine_failure_into_success(self):
        for shell, (code, trace, outcome) in _parallel(lambda s: (s, self.run_failure(s, bad_sync=True)), shells()):
            self.assertEqual(code, 2, (shell, trace, outcome))
            self.assertEqual(trace, ["PRODUCT_CACHES", "PRODUCTS_ONLY", "REPLAY cccc PASS", "SYNC cccc"])
            self.assertEqual(outcome["error_category"], "MACHINE_INPUTS_UNAVAILABLE")
            self.assertFalse(outcome["publication_confirmed"])
            self.assertFalse(outcome["publication_operation_succeeded"])
            self.assertEqual(outcome["pointer_state"], "ATTEMPTED_UNCONFIRMED")
            self.assertEqual((outcome["independent_products"]["status"],
                              outcome["independent_products"]["pointer_state"]),
                             ("SYNC_UNCONFIRMED", "ATTEMPTED_UNCONFIRMED"))


class MachineRetainedRunnerTests(unittest.TestCase):
    def setUp(self):
        if not shells():
            self.skipTest("PowerShell not available")

    def run_machine_retained(self, shell, *, carry=True, invalid=False, bootstrap=False):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scripts = root / "scripts"
            scripts.mkdir()
            shutil.copy(SCRIPT, scripts / SCRIPT.name)
            (scripts / "v213_operation_lock.ps1").write_text(LOCK_STUB, encoding="utf-8")
            suppressed = "'true'" if invalid else "$true"
            backend = (
                "function Invoke-GuidanceObservedProcess { param($Label,$Executable,$Arguments,$WorkingDirectory,$RemainingMilliseconds,$MachineRunId)\n"
                " [pscustomobject]@{Completed=$true;Attempted=$true;ExitCode=0;Status='EXIT_OBSERVED';"
                f"PublicationSuppressed={suppressed};ServingLastGood=$true;Reason='NO_CHANGE';MachineBundle=$null;MachineReason=$null}}\n"
                "}\nfunction Wait-GuidanceCustody { }\n"
                "Export-ModuleMember -Function Invoke-GuidanceObservedProcess,Wait-GuidanceCustody\n")
            (scripts / "revenue_guidance_backend.psm1").write_text(backend, encoding="utf-8")
            for name in ("publish_sealed_snapshot.py", "stage_sealed_replay.py", "sync_sealed_snapshot_kv.py"):
                (scripts / name).write_text('raise AssertionError("suppressed path must not publish/replay/sync")\n', encoding="utf-8")
            helper = ('import sys\nprint(\'{"status":"REJECTED","reason":"BOOTSTRAP_REQUIRED"}\')\nsys.exit(2)\n'
                      if bootstrap else PUBLISH_RETAINED)
            (scripts / "ranking_confirmed_heartbeat.py").write_text(helper, encoding="utf-8")
            args = [shell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(scripts / SCRIPT.name),
                    "-GuidanceAutoUpdateEnabled", "-GuidanceDirtyRebuildEnabled", "-GuidanceMachinePublicationEnabled"]
            if carry:
                args.append("-CarryForwardTop20")
            done = subprocess.run(args, capture_output=True, timeout=60, env=run_env())
            return done.returncode, parse_outcome(done.stdout.decode("utf-8", errors="replace"))

    def test_authenticated_process_retention_skips_all_publication_without_ack(self):
        items = [(shell, carry_mode) for shell in shells() for carry_mode in (False, True)]
        for carry_mode, (code, outcome) in _parallel(lambda item: (item[1], self.run_machine_retained(item[0], carry=item[1])), items):
            self.assertEqual(code, 0, outcome)
            self.assertTrue(outcome["retained_last_good"])
            self.assertFalse(outcome["publication_confirmed"])
            self.assertFalse(outcome["publication_operation_succeeded"])
            self.assertEqual(outcome["pointer_state"], "NOT_ATTEMPTED")
            if carry_mode:
                self.assertEqual(outcome["local_maintenance"]["top20_status"], "RETAINED_LAST_GOOD")

    def test_missing_good_or_nonboolean_suppression_cannot_forge_retained_success(self):
        cases = (({"bootstrap": True}, "CONFIRMED_HEARTBEAT_UNAVAILABLE"), ({"invalid": True}, "MACHINE_EXPORT_UNAVAILABLE"))
        items = [(shell, kwargs, reason) for shell in shells() for kwargs, reason in cases]
        for reason, (code, outcome) in _parallel(lambda item: (item[2], self.run_machine_retained(item[0], carry=False, **item[1])), items):
            self.assertEqual(code, 2, outcome)
            self.assertEqual(outcome["error_category"], reason)
            self.assertNotIn("retained_last_good", outcome)
            self.assertFalse(outcome["publication_confirmed"])


if __name__ == "__main__":
    unittest.main()
