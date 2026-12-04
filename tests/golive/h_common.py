"""Shared helpers of the v3.4.2 go-live L1 harness (stdlib only; run with python -I -B)."""
from __future__ import annotations
import base64, ctypes, datetime as _dt, hashlib, json, os, shutil, socket, subprocess, sys, time, urllib.request, winreg
from pathlib import Path
SYSROOT = os.environ.get("SystemRoot", r"C:\Windows"); PS51 = str(Path(SYSROOT) / "System32/WindowsPowerShell/v1.0/powershell.exe")
DUMMY_TOKEN, DUMMY_ACCOUNT, PROD_MUTEX, SLOT_HOURS, LIVE_WRITER_START_MIN = "harness-dummy-token", "harness0acct", r"Local\InvestorIntelligence_V213_R75_OPERATION", (1, 9, 17), 12.0
_FETCH_BAD_PORTS = frozenset({1, 7, 9, 11, 13, 15, 17, 19, 20, 21, 22, 23, 25, 37, 42, 43, 53, 69, 77, 79, 87, 95, 101, 102, 103, 104, 109, 110, 111, 113, 115, 117, 119, 123, 135, 137, 139, 143, 161, 179, 389, 427, 465, 512, 513, 514, 515, 526, 530, 531, 532, 540, 548, 554, 556, 563, 587, 601, 636, 989, 990, 993, 995, 1719, 1720, 1723, 2049, 3659, 4045, 4190, 5060, 5061, 6000, 6566, 6665, 6666, 6667, 6668, 6669, 6679, 6697, 10080})
def sha_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    return h.hexdigest()
def tree_hashes(root: Path) -> dict: root = Path(root); return {(Path(dp) / n).relative_to(root).as_posix(): sha_file(Path(dp) / n) for dp, _, fn in os.walk(root) for n in fn}
def tree_paths(root: Path) -> set: root = Path(root); return {(Path(dp) / n).relative_to(root).as_posix() for dp, _, fn in os.walk(root) for n in fn} if root.exists() else set()
def free_port() -> int:
    held = []
    try:
        for _ in range(64):
            s = socket.socket(); held.append(s); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]
            if p >= 1024 and p not in _FETCH_BAD_PORTS: return p
        raise RuntimeError("NO_SAFE_LOOPBACK_PORT")
    finally:
        for s in held: s.close()
def user_env(name: str):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k: return winreg.QueryValueEx(k, name)[0]
    except OSError: return None
def set_user_env(name: str, value):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_SET_VALUE) as k:
        if value is None:
            try: winreg.DeleteValue(k, name)
            except OSError: pass
        else: winreg.SetValueEx(k, name, 0, winreg.REG_SZ, value)
class Sandbox:
    """Paths + minimal child environment."""
    def __init__(self, root: Path, clone: Path):
        self.root, self.clone = Path(root), Path(clone)
        for d in ("home", "lad", "appdata", "tmp", "tmp/psmac", "bk", "kv"): (self.root / d).mkdir(parents=True, exist_ok=True)
    def env(self, extra: dict | None = None, path_extra: list | None = None) -> dict:
        py, node, home = str(Path(sys.executable).parent), shutil.which("node"), str(Path.home())
        e = {"SystemRoot": SYSROOT, "windir": SYSROOT, "SystemDrive": SYSROOT[:2], "ComSpec": str(Path(SYSROOT) / "System32/cmd.exe"), "PATH": ";".join([str(Path(SYSROOT) / "System32"), str(Path(SYSROOT)), str(Path(SYSROOT) / "System32/WindowsPowerShell/v1.0"), py, str(Path(node).parent) if node else ""] + (path_extra or [])), "PATHEXT": ".COM;.EXE;.BAT;.CMD;.PS1", "TEMP": str(self.root / "tmp"), "TMP": str(self.root / "tmp"), "LOCALAPPDATA": str(self.root / "lad"), "APPDATA": str(self.root / "appdata"), "USERPROFILE": str(self.root / "home"), "HOME": str(self.root / "home"), "PSModuleAnalysisCachePath": str(self.root / "tmp" / "psmac" / "ModuleAnalysisCache"), "ProgramFiles": os.environ.get("ProgramFiles", r"C:\Program Files"), "ProgramData": os.environ.get("ProgramData", r"C:\ProgramData"), "PROCESSOR_ARCHITECTURE": os.environ.get("PROCESSOR_ARCHITECTURE", "AMD64"), "NUMBER_OF_PROCESSORS": os.environ.get("NUMBER_OF_PROCESSORS", "4"), "USERNAME": os.environ.get("USERNAME", "user"), "USERDOMAIN": os.environ.get("USERDOMAIN", "."), "COMPUTERNAME": os.environ.get("COMPUTERNAME", "H"), "PSModulePath": ";".join([home + r"\Documents\WindowsPowerShell\Modules", r"C:\Program Files\WindowsPowerShell\Modules", SYSROOT + r"\system32\WindowsPowerShell\v1.0\Modules"]), "V343_OPTIONS_DISABLED": "1", "PYTHONUTF8": "1", "WRANGLER_SEND_METRICS": "false", "NO_UPDATE_NOTIFIER": "1"}
        if extra: e.update(extra)
        return e
def run(argv, env, timeout=1800, cwd=None):
    t = time.time()
    try: p = subprocess.run(argv, env=env, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout); return {"rc": p.returncode, "out": p.stdout, "err": p.stderr, "secs": time.time() - t}
    except subprocess.TimeoutExpired as e: out = (e.stdout or b"").decode("utf-8", "replace") if isinstance(e.stdout, bytes) else (e.stdout or ""); return {"rc": 124, "out": out, "err": "TIMEOUT", "secs": time.time() - t}
ps_file = lambda sb, script, args, extra_env=None, timeout=1800: run([PS51, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(script)] + [str(a) for a in args], sb.env(extra_env), timeout)
def ps_text(sb: Sandbox, text: str, name="h.ps1", extra_env=None, timeout=300): p = sb.root / "tmp" / name; p.write_text(text, encoding="utf-8"); return ps_file(sb, p, [], extra_env, timeout)
class FakeKV:
    def __init__(self, sb: Sandbox, port: int, seed: Path, script: Path): self.sb, self.port, self.seed, self.script, self.proc, self.base = sb, port, seed, script, None, "http://127.0.0.1:%d/client/v4" % port
    def start(self):
        self.stop(); pf = self.sb.root / "kv" / "port.txt"
        if pf.exists(): pf.unlink()
        self.proc = subprocess.Popen([sys.executable, "-I", "-B", str(self.script), "--seed", str(self.seed), "--port", str(self.port), "--token", DUMMY_TOKEN, "--portfile", str(pf)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            if pf.exists() and self.ctl("ping"): return
            time.sleep(0.1)
        raise RuntimeError("fake kv did not start")
    def stop(self):
        if self.proc and self.proc.poll() is None:
            try: self.ctl("shutdown"); self.proc.wait(5)
            except Exception: self.proc.kill()
        self.proc = None
    def ctl(self, name, body=None):
        data = json.dumps(body).encode() if body is not None else (b"" if name != "rules" else b"[]")
        try:
            with urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:%d/__ctl/%s" % (self.port, name), data=data, method="POST"), timeout=10) as r: return json.loads(r.read().decode())
        except Exception: return None
    def log(self): return self.ctl("log") or []
    def clear(self): self.ctl("clear-log"); self.ctl("rules", [])
    def rules(self, rules): self.ctl("rules", rules)
    def dump(self): return self.ctl("dump")
    def get(self, key): r = self.ctl("get", {"key": key}); return base64.b64decode(r["b64"]) if r and r.get("present") else None
def prune_blob_ledger(path: Path, present) -> int:
    try: ledger = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError): return 0
    if not isinstance(ledger, dict): return 0
    kept = {k: v for k, v in ledger.items() if present("blob:v1:" + k)}
    if len(kept) != len(ledger): Path(path).write_text(json.dumps(kept), encoding="utf-8")
    return len(ledger) - len(kept)
kv_env_text = lambda base_url: "CLOUDFLARE_API_BASE_URL=%s\nCLOUDFLARE_API_TOKEN=%s\nCLOUDFLARE_ACCOUNT_ID=%s\n" % (base_url, DUMMY_TOKEN, DUMMY_ACCOUNT)
def private_worker_config(template: Path, dest: Path):
    t = template.read_text(encoding="utf-8")
    for k, v in (("__V342_PUBLIC_CACHE_ID__", "96142af40b5d4213862d5483fe3a66da"), ("__V342_TENANT_PRIVATE_CACHE_ID__", "1" * 32), ("__V342_EPHEMERAL_SECURITY_CACHE_ID__", "2" * 32)): t = t.replace(k, v)
    dest.write_text(t, encoding="utf-8")
def production_mutex_state(name: str = PROD_MUTEX) -> str:
    try:
        k = ctypes.windll.kernel32; k.OpenMutexW.restype, k.OpenMutexW.argtypes, k.CloseHandle.argtypes = ctypes.c_void_p, [ctypes.c_uint32, ctypes.c_int, ctypes.c_wchar_p], [ctypes.c_void_p]; h = k.OpenMutexW(0x00000001, 0, name)
        if not h: return "absent" if k.GetLastError() == 2 else "held"
        try:
            class MBI(ctypes.Structure): _fields_ = [("CurrentCount", ctypes.c_long), ("OwnedByCaller", ctypes.c_ubyte), ("AbandonedState", ctypes.c_ubyte)]
            info, nt, ret = MBI(), ctypes.windll.ntdll, ctypes.c_ulong(0); nt.NtQueryMutant.argtypes, nt.NtQueryMutant.restype = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p], ctypes.c_long
            if nt.NtQueryMutant(h, 0, ctypes.byref(info), ctypes.sizeof(info), ctypes.byref(ret)) != 0: return "held"
            return "free" if info.CurrentCount == 1 else "held"
        finally: k.CloseHandle(h)
    except Exception: return "held"
class HoldMutex:
    def __init__(self, name: str = PROD_MUTEX): self.name = name
    def __enter__(self): k = ctypes.windll.kernel32; k.CreateMutexW.restype, k.CreateMutexW.argtypes = ctypes.c_void_p, [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]; self.k, self.h = k, k.CreateMutexW(None, 1, self.name); self.owned = bool(self.h) and k.GetLastError() != 183; return self
    def __exit__(self, *a):
        if self.h:
            if self.owned: self.k.ReleaseMutex(self.h)
            self.k.CloseHandle(self.h)
def other_v342_task_names(sb) -> list: return [l.strip() for l in ps_text(sb, "Get-ScheduledTask | ForEach-Object { $n=$_.TaskName; foreach($a in @($_.Actions)){ if(([string]$a.Arguments) -like '*run_v342_scheduled_publication*' -and $n -notlike 'IIHarness-*'){ $n } } }", "own2.ps1")["out"].splitlines() if l.strip()]
def window_unsafe_reason(minute_of_day: float, old_writer_enabled: bool, v342_registered: bool, mutex_state: str, clock_var_set: bool, hold_s: float) -> str | None:
    if mutex_state == "held": return "production_operation_mutex_held"
    if clock_var_set: return "user_V342_CLOCK_UTC_set"
    m, hold_min = minute_of_day % 60.0, hold_s / 60.0
    if m >= 50.0 or m <= 5.0: return "hourly_task_start_window"
    if old_writer_enabled and (LIVE_WRITER_START_MIN - (hold_min + 3.0)) <= m <= (LIVE_WRITER_START_MIN + 15.0): return "old_writer_hourly_window"
    if v342_registered and any(h_ * 60.0 - 30.0 - hold_min <= minute_of_day + off <= h_ * 60.0 + 30.0 for h_ in SLOT_HOURS for off in (-1440.0, 0.0, 1440.0)): return "production_v342_slot_window"
    return None
def production_facts(sb) -> dict:
    parts = ps_text(sb, "$o=@{old=$false;v342=$false}\nforeach($t in Get-ScheduledTask | Where-Object { $_.TaskName -notlike 'IIHarness-*' }){ foreach($a in @($t.Actions)){ $x=[string]$a.Arguments\nif($x -like '*run_v342_scheduled_publication*'){ $o.v342=$true }\nelseif($t.TaskName -eq 'InvestorIntelligenceSealedFreshness' -and $x -like '*run_production_sealed_refresh*' -and [string]$t.State -ne 'Disabled'){ $o.old=$true } } }\n[Console]::Out.Write(($o.old.ToString()+'|'+$o.v342.ToString()))", "facts.ps1")["out"].strip().split("|")
    return {"old": True, "v342": True} if len(parts) != 2 else {"old": parts[0] == "True", "v342": parts[1] == "True"}
def production_window_safe(sb, hold_s: float, at=None): now = at or _dt.datetime.now(_dt.timezone.utc); f = production_facts(sb); why = window_unsafe_reason(now.hour * 60 + now.minute + now.second / 60.0, f["old"], f["v342"], production_mutex_state(), user_env("V342_CLOCK_UTC") is not None, hold_s); return (why is None), why
def wait_window_safe(sb, label: str, hold_s: float, max_wait_s: int = 1200, log=print):
    t0, last = time.time(), None
    while True:
        ok, why = production_window_safe(sb, hold_s)
        if ok:
            if last: log("guard %s: safe after waiting %ds" % (label, int(time.time() - t0)))
            return True, None
        if why != last: log("guard %s: waiting (%s)" % (label, why)); last = why
        if time.time() - t0 >= max_wait_s: return False, why
        time.sleep(20)
