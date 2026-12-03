"""Read-only verification of a scheduled wrapper's durable rollout launch record.

The production CLI exposes no launch-time or slot override. A proof supplied
through the environment is not trusted by itself: it must be created by this
checkout's wrapper process at process start and agree with Windows process
creation time and the local Task Scheduler's currently running task. The trigger
identity is the NOMINAL trigger derived from the task definition, not LastRunTime.
Failure of any native identity probe refuses publication, never falls back.
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import subprocess
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCHEDULE_NAME = "InvestorIntelligenceSealedFreshness"
PROOF_ENV = "II_ROLLOUT_LAUNCH_PROOF"
MAX_PROOF_BYTES = 4096
NAME = re.compile(r"rollout-launch-[0-9a-f]{64}\.json\Z")


def _parse_utc(text: str) -> datetime:
    if not isinstance(text, str) or not re.fullmatch(
        r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|\+00:00)", text
    ):
        raise ValueError("UTC_REQUIRED")
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("DUPLICATE_PROOF_KEY")
        result[key] = value
    return result


def _parent_started_utc(pid: int) -> datetime:
    """OS-sourced creation instant; a JSON timestamp is not identity evidence."""
    if os.name != "nt":
        raise OSError("WINDOWS_REQUIRED")
    from ctypes import wintypes
    query_access = 0x1000
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    kernel.GetProcessTimes.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenProcess(query_access, False, pid)
    if not handle:
        raise OSError("PARENT_UNAVAILABLE")
    try:
        fields = [wintypes.FILETIME() for _ in range(4)]
        if not kernel.GetProcessTimes(handle, *(ctypes.byref(item) for item in fields)):
            raise OSError("PARENT_TIMES_UNAVAILABLE")
        ticks = (fields[0].dwHighDateTime << 32) | fields[0].dwLowDateTime
        return datetime.fromtimestamp((ticks - 116444736000000000) / 10000000, tz=timezone.utc)
    finally:
        kernel.CloseHandle(handle)


NOMINAL_INTERVAL = timedelta(hours=1)
MAX_START_JITTER_SECONDS = 60
MAX_ENTRY_SECONDS = 300
_START_BOUNDARY = re.compile(
    r"(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(Z|[+-]\d{2}:\d{2})\Z"
)


def _parse_start_boundary(text) -> datetime:
    """Task Scheduler StartBoundary with an explicit offset, normalised to UTC."""
    if not isinstance(text, str):
        raise ValueError("TRIGGER_BOUNDARY_INVALID")
    match = _START_BOUNDARY.fullmatch(text)
    if not match:
        raise ValueError("TRIGGER_BOUNDARY_INVALID")
    value = datetime.fromisoformat(text[:19] + ("+00:00" if match.group(7) == "Z" else match.group(7)))
    return value.astimezone(timezone.utc)


def derive_nominal_trigger(query: dict, last_run: datetime) -> datetime:
    """Nominal trigger of the sealed task: StartBoundary + k*PT1H, largest <= LastRunTime.

    Exactly one enabled time trigger, hourly repetition, no RandomDelay; otherwise refuse.
    Accepts only 0 <= LastRunTime - nominal <= 60 s (scheduler start jitter).
    """
    triggers = query.get("triggers") if isinstance(query, dict) else None
    if isinstance(triggers, dict):
        triggers = [triggers]
    if not isinstance(triggers, list) or len(triggers) != 1 or not isinstance(triggers[0], dict):
        raise ValueError("TRIGGER_COUNT_INVALID")
    trigger = triggers[0]
    if trigger.get("type") != "MSFT_TaskTimeTrigger" or trigger.get("enabled") is not True:
        raise ValueError("TRIGGER_KIND_INVALID")
    if trigger.get("interval") != "PT1H":
        raise ValueError("TRIGGER_INTERVAL_INVALID")
    if trigger.get("random_delay") not in (None, ""):
        raise ValueError("TRIGGER_RANDOM_DELAY")
    start = _parse_start_boundary(trigger.get("start"))
    if last_run < start:
        raise ValueError("LASTRUN_BEFORE_START")
    steps = (last_run - start) // NOMINAL_INTERVAL
    nominal = start + steps * NOMINAL_INTERVAL
    if not 0 <= (last_run - nominal).total_seconds() <= MAX_START_JITTER_SECONDS:
        raise ValueError("LASTRUN_JITTER_EXCEEDED")
    return nominal


def _task_scheduler_query() -> dict:
    """Only a read-only local Task Scheduler query; never changes a task."""
    script = (
        "$ErrorActionPreference='Stop';"
        "$t=Get-ScheduledTask -TaskName 'InvestorIntelligenceSealedFreshness' -ErrorAction Stop;"
        "if($t.State -ne 'Running'){exit 3};"
        "$i=Get-ScheduledTaskInfo -TaskName 'InvestorIntelligenceSealedFreshness' -ErrorAction Stop;"
        "$tr=@($t.Triggers | ForEach-Object { [ordered]@{type=$_.CimClass.CimClassName;enabled=[bool]$_.Enabled;"
        "start=[string]$_.StartBoundary;interval=[string]$_.Repetition.Interval;random_delay=[string]$_.RandomDelay} });"
        "ConvertTo-Json -Compress -Depth 4 -InputObject ([ordered]@{triggers=$tr;"
        "last_run=([DateTimeOffset]$i.LastRunTime).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')})"
    )
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True, text=True, timeout=12, encoding="utf-8", errors="replace"
    )
    if result.returncode:
        raise ValueError("TASK_NOT_RUNNING")
    try:
        return json.loads(result.stdout.strip())
    except ValueError as exc:
        raise ValueError("TASK_QUERY_INVALID") from exc


def _task_scheduler_identity() -> tuple[datetime, datetime]:
    """Independently re-derived (nominal trigger, LastRunTime) from the live task definition."""
    query = _task_scheduler_query()
    last_run_text = query.get("last_run") if isinstance(query, dict) else None
    if not isinstance(last_run_text, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", last_run_text):
        raise ValueError("TASK_QUERY_INVALID")
    last_run = _parse_utc(last_run_text)
    return derive_nominal_trigger(query, last_run), last_run


@dataclass(frozen=True)
class VerifiedLaunch:
    task_name: str
    trigger_utc: datetime
    launch_utc: datetime
    proof_path: Path
    proof_sha256: str


def load_verified_launch(ledger_dir: Path) -> VerifiedLaunch:
    """No caller parameters for time, slot, task or PID: all from OS-bound proof."""
    from ranking_write_policy import _safe_path
    raw_path = os.environ.get(PROOF_ENV, "")
    if not raw_path:
        raise ValueError("MISSING_LAUNCH_PROOF")
    allowed = Path(os.path.abspath(ledger_dir)) / "approved-allowances"
    path = Path(os.path.abspath(raw_path))
    if path.parent != allowed or not NAME.fullmatch(path.name):
        raise ValueError("LAUNCH_PROOF_PATH_INVALID")
    _safe_path(path)
    with path.open("rb") as file:
        raw = file.read(MAX_PROOF_BYTES + 1)
    if len(raw) > MAX_PROOF_BYTES:
        raise ValueError("LAUNCH_PROOF_TOO_LARGE")
    doc = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
    if not isinstance(doc, dict) or set(doc) != {
        "schema", "task_name", "trigger_utc", "launch_utc", "wrapper_pid",
        "wrapper_started_utc", "wrapper_path", "scheduler_last_run_utc"
    } or doc["schema"] != "rollout-wrapper-launch-v1" or doc["task_name"] != SCHEDULE_NAME:
        raise ValueError("LAUNCH_PROOF_SCHEMA_INVALID")
    pid = doc["wrapper_pid"]
    if type(pid) is not int or pid <= 0 or pid != os.getppid():
        raise ValueError("LAUNCH_PARENT_MISMATCH")
    wrapper = (Path(__file__).resolve().parent / "run_production_sealed_refresh.ps1").resolve()
    if not isinstance(doc["wrapper_path"], str) or Path(doc["wrapper_path"]).resolve() != wrapper:
        raise ValueError("LAUNCH_WRAPPER_MISMATCH")
    launched = _parse_utc(doc["launch_utc"])
    started = _parse_utc(doc["wrapper_started_utc"])
    scheduler = _parse_utc(doc["scheduler_last_run_utc"])
    trigger = _parse_utc(doc["trigger_utc"])
    native_start = _parent_started_utc(pid)
    native_nominal, native_task = _task_scheduler_identity()
    now = datetime.now(timezone.utc)
    # A caller cannot backdate the launch: OS process creation is independent
    # of the file, and Scheduler must report this same planned running trigger.
    if (abs((started - native_start).total_seconds()) > 2
        or not -2 <= (launched - native_start).total_seconds() <= 15
        or not launched <= now
        or trigger != native_nominal or trigger.microsecond
        or not 0 <= (scheduler - trigger).total_seconds() <= MAX_START_JITTER_SECONDS
        or not 0 <= (launched - trigger).total_seconds() <= MAX_ENTRY_SECONDS
        or not timedelta(0) <= launched - scheduler
        or abs((scheduler - native_task).total_seconds()) > 2):
        raise ValueError("LAUNCH_CLOCK_OR_TRIGGER_MISMATCH")
    if hashlib.sha256(raw).hexdigest() != path.stem.removeprefix("rollout-launch-"):
        raise ValueError("LAUNCH_PROOF_DIGEST_MISMATCH")
    return VerifiedLaunch(SCHEDULE_NAME, trigger, launched, path, hashlib.sha256(raw).hexdigest())
