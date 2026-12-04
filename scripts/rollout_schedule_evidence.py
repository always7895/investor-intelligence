"""Read-only verification of a scheduled wrapper's durable rollout launch record."""
from __future__ import annotations

import ctypes, hashlib, json, os, re, subprocess
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCHEDULE_NAME, PROOF_ENV, MAX_PROOF_BYTES = "InvestorIntelligenceSealedFreshness", "II_ROLLOUT_LAUNCH_PROOF", 4096
NAME = re.compile(r"rollout-launch-[0-9a-f]{64}\.json\Z")
NOMINAL_INTERVAL, MAX_START_JITTER_SECONDS, MAX_ENTRY_SECONDS = timedelta(hours=1), 60, 300
_START_BOUNDARY = re.compile(r"(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(Z|[+-]\d{2}:\d{2})\Z")

def _parse_utc(text: str) -> datetime:
    if not isinstance(text, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|\+00:00)", text): raise ValueError("UTC_REQUIRED")
    return datetime.fromisoformat(text.replace("Z", "+00:00"))
def _unique(pairs):
    res = {}
    for k, v in pairs:
        if k in res: raise ValueError("DUPLICATE_PROOF_KEY")
        res[k] = v
    return res

def _parent_started_utc(pid: int) -> datetime:
    if os.name != "nt": raise OSError("WINDOWS_REQUIRED")
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.argtypes, k.OpenProcess.restype = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD], wintypes.HANDLE
    k.GetProcessTimes.argtypes, k.GetProcessTimes.restype = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4, wintypes.BOOL
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = k.OpenProcess(0x1000, False, pid)
    if not handle: raise OSError("PARENT_UNAVAILABLE")
    try:
        fields = [wintypes.FILETIME() for _ in range(4)]
        if not k.GetProcessTimes(handle, *(ctypes.byref(i) for i in fields)): raise OSError("PARENT_TIMES_UNAVAILABLE")
        return datetime.fromtimestamp((((fields[0].dwHighDateTime << 32) | fields[0].dwLowDateTime) - 116444736000000000) / 10000000, tz=timezone.utc)
    finally: k.CloseHandle(handle)

def _parse_start_boundary(text) -> datetime:
    if not isinstance(text, str) or not (m := _START_BOUNDARY.fullmatch(text)): raise ValueError("TRIGGER_BOUNDARY_INVALID")
    return datetime.fromisoformat(text[:19] + ("+00:00" if m.group(7) == "Z" else m.group(7))).astimezone(timezone.utc)

def derive_nominal_trigger(query: dict, last_run: datetime) -> datetime:
    triggers = [t] if isinstance((t := query.get("triggers") if isinstance(query, dict) else None), dict) else t
    if not isinstance(triggers, list) or len(triggers) != 1 or not isinstance(t := triggers[0], dict): raise ValueError("TRIGGER_COUNT_INVALID")
    if t.get("type") != "MSFT_TaskTimeTrigger" or t.get("enabled") is not True: raise ValueError("TRIGGER_KIND_INVALID")
    if t.get("interval") != "PT1H": raise ValueError("TRIGGER_INTERVAL_INVALID")
    if t.get("random_delay") not in (None, ""): raise ValueError("TRIGGER_RANDOM_DELAY")
    if last_run < (start := _parse_start_boundary(t.get("start"))): raise ValueError("LASTRUN_BEFORE_START")
    nominal = start + ((last_run - start) // NOMINAL_INTERVAL) * NOMINAL_INTERVAL
    if not 0 <= (last_run - nominal).total_seconds() <= MAX_START_JITTER_SECONDS: raise ValueError("LASTRUN_JITTER_EXCEEDED")
    return nominal

def _task_scheduler_query() -> dict:
    script = ("$ErrorActionPreference='Stop';$t=Get-ScheduledTask -TaskName 'InvestorIntelligenceSealedFreshness' -ErrorAction Stop;"
              "if($t.State -ne 'Running'){exit 3};$i=Get-ScheduledTaskInfo -TaskName 'InvestorIntelligenceSealedFreshness' -ErrorAction Stop;"
              "$tr=@($t.Triggers|ForEach-Object{[ordered]@{type=$_.CimClass.CimClassName;enabled=[bool]$_.Enabled;start=[string]$_.StartBoundary;interval=[string]$_.Repetition.Interval;random_delay=[string]$_.RandomDelay}});"
              "ConvertTo-Json -Compress -Depth 4 -InputObject([ordered]@{triggers=$tr;last_run=([DateTimeOffset]$i.LastRunTime).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')})")
    res = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, text=True, timeout=12, encoding="utf-8", errors="replace")
    if res.returncode: raise ValueError("TASK_NOT_RUNNING")
    try: return json.loads(res.stdout.strip())
    except ValueError as exc: raise ValueError("TASK_QUERY_INVALID") from exc

def _task_scheduler_identity() -> tuple[datetime, datetime]:
    q = _task_scheduler_query(); txt = q.get("last_run") if isinstance(q, dict) else None
    if not isinstance(txt, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", txt): raise ValueError("TASK_QUERY_INVALID")
    lr = _parse_utc(txt); return derive_nominal_trigger(q, lr), lr

@dataclass(frozen=True)
class VerifiedLaunch:
    task_name: str; trigger_utc: datetime; launch_utc: datetime; proof_path: Path; proof_sha256: str

def load_verified_launch(ledger_dir: Path) -> VerifiedLaunch:
    from ranking_write_policy import _safe_path
    if not (raw_path := os.environ.get(PROOF_ENV, "")): raise ValueError("MISSING_LAUNCH_PROOF")
    path = Path(os.path.abspath(raw_path))
    if path.parent != Path(os.path.abspath(ledger_dir)) / "approved-allowances" or not NAME.fullmatch(path.name): raise ValueError("LAUNCH_PROOF_PATH_INVALID")
    _safe_path(path)
    with path.open("rb") as f: raw = f.read(MAX_PROOF_BYTES + 1)
    if len(raw) > MAX_PROOF_BYTES: raise ValueError("LAUNCH_PROOF_TOO_LARGE")
    doc = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
    keys = {"schema", "task_name", "trigger_utc", "launch_utc", "wrapper_pid", "wrapper_started_utc", "wrapper_path", "scheduler_last_run_utc"}
    if not isinstance(doc, dict) or set(doc) != keys or doc["schema"] != "rollout-wrapper-launch-v1" or doc["task_name"] != SCHEDULE_NAME:
        raise ValueError("LAUNCH_PROOF_SCHEMA_INVALID")
    if type(pid := doc["wrapper_pid"]) is not int or pid <= 0 or pid != os.getppid(): raise ValueError("LAUNCH_PARENT_MISMATCH")
    wrapper = (Path(__file__).resolve().parent / "run_production_sealed_refresh.ps1").resolve()
    if not isinstance(doc["wrapper_path"], str) or Path(doc["wrapper_path"]).resolve() != wrapper: raise ValueError("LAUNCH_WRAPPER_MISMATCH")
    launched, started, scheduler, trigger = _parse_utc(doc["launch_utc"]), _parse_utc(doc["wrapper_started_utc"]), _parse_utc(doc["scheduler_last_run_utc"]), _parse_utc(doc["trigger_utc"])
    native_start, (native_nominal, native_task), now = _parent_started_utc(pid), _task_scheduler_identity(), datetime.now(timezone.utc)
    if (abs((started - native_start).total_seconds()) > 2 or not -2 <= (launched - native_start).total_seconds() <= 15 or not launched <= now
            or trigger != native_nominal or trigger.microsecond or not 0 <= (scheduler - trigger).total_seconds() <= MAX_START_JITTER_SECONDS
            or not 0 <= (launched - trigger).total_seconds() <= MAX_ENTRY_SECONDS or not timedelta(0) <= launched - scheduler
            or abs((scheduler - native_task).total_seconds()) > 2): raise ValueError("LAUNCH_CLOCK_OR_TRIGGER_MISMATCH")
    digest = hashlib.sha256(raw).hexdigest()
    if digest != path.stem.removeprefix("rollout-launch-"): raise ValueError("LAUNCH_PROOF_DIGEST_MISMATCH")
    return VerifiedLaunch(SCHEDULE_NAME, trigger, launched, path, digest)
