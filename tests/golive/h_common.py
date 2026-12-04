"""Shared helpers of the v3.4.2 go-live L1 harness (stdlib only; run with python -I -B).

Nothing here is imported by production code. The harness drives the REAL wrapper
(tools/golive/v342.ps1), the REAL installer/registrar and the REAL installed runner under a
minimal environment; the only things that differ from production are install root, task names,
a KV base URL in <runtime>/cloud/.env (wrangler's own env file) and the clock seam V342_CLOCK_UTC.
"""
from __future__ import annotations
import base64, hashlib, json, os, shutil, socket, subprocess, sys, time, urllib.request, winreg
from pathlib import Path

SYSROOT = os.environ.get("SystemRoot", r"C:\Windows")
PS51 = str(Path(SYSROOT) / "System32/WindowsPowerShell/v1.0/powershell.exe")
DUMMY_TOKEN = "harness-dummy-token"
DUMMY_ACCOUNT = "harness0acct"


def sha_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def tree_hashes(root: Path) -> dict:
    out = {}
    root = Path(root)
    for dp, dn, fn in os.walk(root):
        for n in fn:
            p = Path(dp) / n
            out[p.relative_to(root).as_posix()] = sha_file(p)
    return out


def tree_paths(root: Path) -> set:
    out = set()
    root = Path(root)
    if not root.exists():
        return out
    for dp, dn, fn in os.walk(root):
        for n in fn:
            out.add((Path(dp) / n).relative_to(root).as_posix())
    return out


_FETCH_BAD_PORTS = frozenset({
    1, 7, 9, 11, 13, 15, 17, 19, 20, 21, 22, 23, 25, 37, 42, 43, 53, 69, 77, 79, 87, 95,
    101, 102, 103, 104, 109, 110, 111, 113, 115, 117, 119, 123, 135, 137, 139, 143, 161, 179,
    389, 427, 465, 512, 513, 514, 515, 526, 530, 531, 532, 540, 548, 554, 556, 563, 587, 601,
    636, 989, 990, 993, 995, 1719, 1720, 1723, 2049, 3659, 4045, 4190, 5060, 5061, 6000, 6566,
    6665, 6666, 6667, 6668, 6669, 6679, 6697, 10080,
})


def free_port() -> int:
    held = []
    try:
        for _ in range(64):
            s = socket.socket()
            held.append(s)
            s.bind(("127.0.0.1", 0))
            p = s.getsockname()[1]
            if p >= 1024 and p not in _FETCH_BAD_PORTS:
                return p
        raise RuntimeError("NO_SAFE_LOOPBACK_PORT")
    finally:
        for s in held:
            s.close()


def user_env(name: str):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return None


def set_user_env(name: str, value):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_SET_VALUE) as k:
        if value is None:
            try:
                winreg.DeleteValue(k, name)
            except OSError:
                pass
        else:
            winreg.SetValueEx(k, name, 0, winreg.REG_SZ, value)


class Sandbox:
    """Paths + minimal child environment."""

    def __init__(self, root: Path, clone: Path):
        self.root = Path(root)
        self.clone = Path(clone)
        for d in ("home", "lad", "appdata", "tmp", "tmp/psmac", "bk", "kv"):
            (self.root / d).mkdir(parents=True, exist_ok=True)

    def env(self, extra: dict | None = None, path_extra: list | None = None) -> dict:
        py = str(Path(sys.executable).parent)
        node = shutil.which("node")
        nd = str(Path(node).parent) if node else ""
        home = str(Path.home())
        e = {
            "SystemRoot": SYSROOT, "windir": SYSROOT, "SystemDrive": SYSROOT[:2],
            "ComSpec": str(Path(SYSROOT) / "System32/cmd.exe"),
            "PATH": ";".join([str(Path(SYSROOT) / "System32"), str(Path(SYSROOT)),
                              str(Path(SYSROOT) / "System32/WindowsPowerShell/v1.0"), py, nd] + (path_extra or [])),
            "PATHEXT": ".COM;.EXE;.BAT;.CMD;.PS1",
            "TEMP": str(self.root / "tmp"), "TMP": str(self.root / "tmp"),
            "LOCALAPPDATA": str(self.root / "lad"), "APPDATA": str(self.root / "appdata"),
            "USERPROFILE": str(self.root / "home"), "HOME": str(self.root / "home"),
            "PSModuleAnalysisCachePath": str(self.root / "tmp" / "psmac" / "ModuleAnalysisCache"),   # keeps the PowerShell cache out of any working directory (the clone)
            "ProgramFiles": os.environ.get("ProgramFiles", r"C:\Program Files"),
            "ProgramData": os.environ.get("ProgramData", r"C:\ProgramData"),
            "PROCESSOR_ARCHITECTURE": os.environ.get("PROCESSOR_ARCHITECTURE", "AMD64"),
            "NUMBER_OF_PROCESSORS": os.environ.get("NUMBER_OF_PROCESSORS", "4"),
            "USERNAME": os.environ.get("USERNAME", "user"), "USERDOMAIN": os.environ.get("USERDOMAIN", "."),
            "COMPUTERNAME": os.environ.get("COMPUTERNAME", "H"),
            # PowerShell 5.1 default module path (never the PowerShell 7 one)
            "PSModulePath": ";".join([home + r"\Documents\WindowsPowerShell\Modules",
                                      r"C:\Program Files\WindowsPowerShell\Modules",
                                      SYSROOT + r"\system32\WindowsPowerShell\v1.0\Modules"]),
            "V343_OPTIONS_DISABLED": "1",   # V343: the harness never reaches an option source (the cycle skips its builder step)
            "PYTHONUTF8": "1", "WRANGLER_SEND_METRICS": "false", "NO_UPDATE_NOTIFIER": "1",
        }
        if extra:
            e.update(extra)
        return e


def run(argv, env, timeout=1800, cwd=None):
    t = time.time()
    try:
        p = subprocess.run(argv, env=env, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=timeout)
        return {"rc": p.returncode, "out": p.stdout, "err": p.stderr, "secs": time.time() - t}
    except subprocess.TimeoutExpired as e:
        return {"rc": 124, "out": (e.stdout or b"").decode("utf-8", "replace") if isinstance(e.stdout, bytes) else (e.stdout or ""),
                "err": "TIMEOUT", "secs": time.time() - t}


def ps_file(sb: Sandbox, script: Path, args: list, extra_env=None, timeout=1800):
    return run([PS51, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(script)] + [str(a) for a in args],
               sb.env(extra_env), timeout)


def ps_text(sb: Sandbox, text: str, name="h.ps1", extra_env=None, timeout=300):
    p = sb.root / "tmp" / name
    p.write_text(text, encoding="utf-8")
    return ps_file(sb, p, [], extra_env, timeout)


class FakeKV:
    def __init__(self, sb: Sandbox, port: int, seed: Path, script: Path):
        self.sb, self.port, self.seed, self.script = sb, port, seed, script
        self.proc = None
        self.base = "http://127.0.0.1:%d/client/v4" % port

    def start(self):
        self.stop()
        pf = self.sb.root / "kv" / "port.txt"
        if pf.exists():
            pf.unlink()
        self.proc = subprocess.Popen([sys.executable, "-I", "-B", str(self.script), "--seed", str(self.seed), "--port", str(self.port),
                                      "--token", DUMMY_TOKEN, "--portfile", str(pf)], stdin=subprocess.DEVNULL,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            if pf.exists() and self.ctl("ping"):
                return
            time.sleep(0.1)
        raise RuntimeError("fake kv did not start")

    def stop(self):
        if self.proc and self.proc.poll() is None:
            try:
                self.ctl("shutdown")
                self.proc.wait(5)
            except Exception:
                self.proc.kill()
        self.proc = None

    def ctl(self, name, body=None):
        data = json.dumps(body).encode() if body is not None else (b"" if name != "rules" else b"[]")
        req = urllib.request.Request("http://127.0.0.1:%d/__ctl/%s" % (self.port, name), data=data, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return json.loads(r.read().decode())
        except Exception:
            return None

    def log(self):
        return self.ctl("log") or []

    def clear(self):
        self.ctl("clear-log")
        self.ctl("rules", [])

    def rules(self, rules):
        self.ctl("rules", rules)

    def dump(self):
        return self.ctl("dump")

    def get(self, key):
        r = self.ctl("get", {"key": key})
        return base64.b64decode(r["b64"]) if r and r.get("present") else None


def prune_blob_ledger(path: Path, present) -> int:
    """R31 G1: drop the entries of the local blob ledger (sha256 -> upload time) whose blob is not in the (reseeded) fake KV, so a later cycle uploads it
    again instead of planning a 'reused' blob that the readback cannot find. `present(key)` is true when blob:v1:<sha> exists. Returns how many were dropped."""
    try:
        ledger = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    if not isinstance(ledger, dict):
        return 0
    kept = {k: v for k, v in ledger.items() if present("blob:v1:" + k)}
    if len(kept) != len(ledger):
        Path(path).write_text(json.dumps(kept), encoding="utf-8")
    return len(ledger) - len(kept)


def kv_env_text(base_url: str) -> str:
    return "CLOUDFLARE_API_BASE_URL=%s\nCLOUDFLARE_API_TOKEN=%s\nCLOUDFLARE_ACCOUNT_ID=%s\n" % (base_url, DUMMY_TOKEN, DUMMY_ACCOUNT)


def private_worker_config(template: Path, dest: Path):
    t = template.read_text(encoding="utf-8")
    t = (t.replace("__V342_PUBLIC_CACHE_ID__", "96142af40b5d4213862d5483fe3a66da")
          .replace("__V342_TENANT_PRIVATE_CACHE_ID__", "11111111111111111111111111111111")
          .replace("__V342_EPHEMERAL_SECURITY_CACHE_ID__", "22222222222222222222222222222222"))
    dest.write_text(t, encoding="utf-8")


# ---------------------------------------------------------------- production operation mutex (read-only precondition)
PROD_MUTEX = r"Local\InvestorIntelligence_V213_R75_OPERATION"


def production_mutex_state(name: str = PROD_MUTEX) -> str:
    """'absent' | 'free' | 'held'. Reads the state WITHOUT acquiring (NtQueryMutant MutantBasicInformation: CurrentCount 1 = free,
    <= 0 = owned). Any failure to read counts as 'held'. The caller never holds it.
    The name is in the session-local namespace: the harness shell and the Interactive tasks run in the same logon session."""
    import ctypes
    try:
        k = ctypes.windll.kernel32
        k.OpenMutexW.restype = ctypes.c_void_p
        k.OpenMutexW.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_wchar_p]
        k.CloseHandle.argtypes = [ctypes.c_void_p]
        h = k.OpenMutexW(0x00000001, 0, name)       # MUTANT_QUERY_STATE
        if not h:
            return "absent" if k.GetLastError() == 2 else "held"
        try:
            class MBI(ctypes.Structure):
                _fields_ = [("CurrentCount", ctypes.c_long), ("OwnedByCaller", ctypes.c_ubyte), ("AbandonedState", ctypes.c_ubyte)]
            info = MBI()
            nt = ctypes.windll.ntdll
            nt.NtQueryMutant.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p]
            nt.NtQueryMutant.restype = ctypes.c_long
            ret = ctypes.c_ulong(0)
            if nt.NtQueryMutant(h, 0, ctypes.byref(info), ctypes.sizeof(info), ctypes.byref(ret)) != 0:
                return "held"
            return "free" if info.CurrentCount == 1 else "held"
        finally:
            k.CloseHandle(h)
    except Exception:
        return "held"


class HoldMutex:
    """Holds the production-named operation mutex for a short test (n3busy); only used while production is idle.
    HoldMutex(name=...) holds a differently named mutex (unit tests never take the production-named one)."""
    def __init__(self, name: str = PROD_MUTEX):
        self.name = name

    def __enter__(self):
        import ctypes
        k = ctypes.windll.kernel32
        k.CreateMutexW.restype = ctypes.c_void_p
        k.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
        self.k = k
        self.h = k.CreateMutexW(None, 1, self.name)
        err = k.GetLastError()                      # 183 = the mutex already existed: ownership was NOT granted
        self.owned = bool(self.h) and err != 183
        return self

    def __exit__(self, *a):
        if self.h:
            if self.owned:
                self.k.ReleaseMutex(self.h)
            self.k.CloseHandle(self.h)


def other_v342_task_names(sb) -> list:
    r = ps_text(sb, "Get-ScheduledTask | ForEach-Object { $n=$_.TaskName; foreach($a in @($_.Actions)){ if(([string]$a.Arguments) -like '*run_v342_scheduled_publication*' -and $n -notlike 'IIHarness-*'){ $n } } }", "own2.ps1")
    return [l.strip() for l in r["out"].splitlines() if l.strip()]


# ---------------------------------------------------------------- one guard for every case that runs the real PowerShell runner
SLOT_HOURS = (1, 9, 17)
LIVE_WRITER_START_MIN = 12.0        # the live v3.3.0 writer's hourly run starts at :12:33 and holds the operation mutex for about 9 minutes


def window_unsafe_reason(minute_of_day: float, old_writer_enabled: bool, v342_registered: bool, mutex_state: str, clock_var_set: bool,
                         hold_s: float) -> str | None:
    """Pure decision (unit-tested over all 1440 minutes in both modes). minute_of_day = when the hold would START (0..1440).
    Unsafe when: the production operation mutex is held now; user V342_CLOCK_UTC is set; an old writer is enabled and the hold
    start t lies in [:12 - (hold + 3 min), :12 + 15 min] of its hour (the live writer starts at :12:33 and holds the mutex ~9 min);
    a production v3.4.2 task is registered and t lies in [slot - 30 min - hold, slot + 30 min] of a 01/09/17Z slot."""
    if mutex_state == "held":
        return "production_operation_mutex_held"
    if clock_var_set:
        return "user_V342_CLOCK_UTC_set"
    m = minute_of_day % 60.0
    hold_min = hold_s / 60.0
    # V343: the live v3.4.2 schedule fires at :00 every hour; no case may start from :50 to :05 of any hour.
    if m >= 50.0 or m <= 5.0:
        return "hourly_task_start_window"
    if old_writer_enabled and (LIVE_WRITER_START_MIN - (hold_min + 3.0)) <= m <= (LIVE_WRITER_START_MIN + 15.0):
        return "old_writer_hourly_window"
    if v342_registered:
        for h_ in SLOT_HOURS:
            slot = h_ * 60.0
            for off in (-1440.0, 0.0, 1440.0):
                t = minute_of_day + off
                if slot - 30.0 - hold_min <= t <= slot + 30.0:
                    return "production_v342_slot_window"
    return None


def production_facts(sb) -> dict:
    """Read-only facts: old writer enabled? production v3.4.2 task registered? Tasks are only inspected, never changed."""
    lines = [
        "$o=@{old=$false;v342=$false}",
        "foreach($t in Get-ScheduledTask | Where-Object { $_.TaskName -notlike 'IIHarness-*' }){ foreach($a in @($t.Actions)){ $x=[string]$a.Arguments",
        "if($x -like '*run_v342_scheduled_publication*'){ $o.v342=$true }",
        "elseif($t.TaskName -eq 'InvestorIntelligenceSealedFreshness' -and $x -like '*run_production_sealed_refresh*' -and [string]$t.State -ne 'Disabled'){ $o.old=$true } } }",
        "[Console]::Out.Write(($o.old.ToString()+'|'+$o.v342.ToString()))",
    ]
    r = ps_text(sb, chr(10).join(lines), "facts.ps1")
    parts = r["out"].strip().split("|")
    if len(parts) != 2:
        return {"old": True, "v342": True}            # cannot read: assume both (fail safe)
    return {"old": parts[0] == "True", "v342": parts[1] == "True"}


def production_window_safe(sb, hold_s: float, at=None):
    """-> (safe, reason). `at` = start of the hold (default now, UTC)."""
    import datetime as _dt
    now = at or _dt.datetime.now(_dt.timezone.utc)
    f = production_facts(sb)
    clock_set = user_env("V342_CLOCK_UTC") is not None
    why = window_unsafe_reason(now.hour * 60 + now.minute + now.second / 60.0, f["old"], f["v342"], production_mutex_state(), clock_set, hold_s)
    return (why is None), why


def wait_window_safe(sb, label: str, hold_s: float, max_wait_s: int = 1200, log=print):
    """WAITS (bounded, logged) until the guard says safe; returns (True, None) or (False, reason) after the bound (the caller SKIPS)."""
    t0 = time.time()
    last = None
    while True:
        ok, why = production_window_safe(sb, hold_s)
        if ok:
            if last:
                log("guard %s: safe after waiting %ds" % (label, int(time.time() - t0)))
            return True, None
        if why != last:
            log("guard %s: waiting (%s)" % (label, why))
            last = why
        if time.time() - t0 >= max_wait_s:
            return False, why
        time.sleep(20)
