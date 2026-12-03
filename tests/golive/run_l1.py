#!/usr/bin/env python3
"""v3.4.2 go-live L1 harness. Run: python -I -B tests/golive/run_l1.py --package-zip Z --sha S --sandbox DIR

Real wrapper + real installer + real installed runner + real Windows Task Scheduler (sandbox task names
IIHarness-*), real SEC (contact read from the existing user environment, never printed), fake KV over HTTP.
Exit 0 only if every case passes.
"""
from __future__ import annotations
import argparse, ctypes, datetime as dt, json, os, re, shutil, subprocess, sys, time, traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from h_common import *  # noqa

CASES: list = []
RESULTS: list = []
OUTPUTS: list = []      # every captured child output (for the secret scan)
X: dict = {}


def case(fn):
    CASES.append(fn)
    return fn


class Cur:
    name = ""
    checks: list = []


class SkipCase(Exception):
    """Raised by a guard: the case is recorded as a named SKIP (never a PASS)."""


def check(label, cond, detail=""):
    Cur.checks.append({"label": label, "ok": bool(cond), "detail": "" if cond else str(detail)[:300]})
    return bool(cond)


def log(msg):
    sb = X.get("sb")
    line = "%s %s" % (time.strftime("%H:%M:%S"), msg)
    print(line, flush=True)


# ---------------------------------------------------------------- building blocks
def clk(day: dt.date, hm: str) -> str:
    return "%sT%s:00Z" % (day.isoformat(), hm)


def neutralize_trigger(task):
    """R08-P2-3: an installed IIHarness v342 task would fire on its own hourly trigger (observed 13:00:01Z) and take the production-named
    mutex outside the guard. Switch its trigger off (<Enabled>false</Enabled> inside the trigger): the task stays enabled and Verify still
    sees the hourly time trigger. Cases that start the task by hand do not need the trigger either."""
    ps = ("$ErrorActionPreference='Stop'" + chr(10) + "$n='%s'" + chr(10) + "$x=[string](Export-ScheduledTask -TaskName $n)" + chr(10)
          + "$x=[regex]::Replace($x,'(<TimeTrigger>[\\s\\S]*?)<Enabled>true</Enabled>','$1<Enabled>false</Enabled>',1)" + chr(10)
          + "if($x -notmatch '<TimeTrigger>[\\s\\S]*?<Enabled>false</Enabled>'){ $x=$x -replace '</TimeTrigger>','<Enabled>false</Enabled></TimeTrigger>' }" + chr(10)
          + "Register-ScheduledTask -TaskName $n -Xml $x -Force | Out-Null" + chr(10)) % task
    r = ps_text(X["sb"], ps, "neut.ps1")
    return r["rc"] == 0


COLLECTOR_CACHE_DIRS = {"sec_companyfacts", "sec_pit", "sec_filings", "sec_universe", "universe_prices"}   # what a real collector run leaves in a runtime (V353 L1: 248 companyfacts files written by the sandbox collector)


def collector_fetch_files(runtime: Path) -> list:
    """Files under <runtime>/data and <runtime>/Cache that sit in a collector cache dir: any one means the sandbox collector fetched from the public network."""
    out = []
    for sub in ("data", "Cache"):
        for dp, dn, fn in os.walk(Path(runtime) / sub):
            if COLLECTOR_CACHE_DIRS & set(Path(dp).relative_to(runtime).parts):
                out += [(Path(dp) / n).relative_to(runtime).as_posix() for n in fn]
    return sorted(out)


def start_time_refusal(now: dt.datetime, force: bool):
    """The live collector runs at :20 and the sandbox must not overlap it: start only at minute 20..25 (V353 L1 started at :22) unless --force-time. None = go."""
    return None if force or 20 <= now.minute <= 25 else "L1_START_MINUTE_%02d_NOT_IN_20_25 (use --force-time to override)" % now.minute


def trigger_enabled(task):
    r = ps_text(X["sb"], "$t=Get-ScheduledTask -TaskName '%s' -ErrorAction SilentlyContinue; if($t){ [Console]::Out.Write(@($t.Triggers | Where-Object { $_.Enabled }).Count) } else { [Console]::Out.Write('absent') }" % task, "trq.ps1")
    return r["out"].strip()


def wrapper(mode, base: Path, task, extra=None, bk=None, pkg=True, kvenv=True, env_extra=None, timeout=3000, dry=False,
            logon="Interactive", legacy=True, worker=True, popen=False, keep_trigger=False, cwd=None):
    sb: Sandbox = X["sb"]
    kv: FakeKV = X["kv"]
    a = ["-Mode", mode, "-InstallRoot", str(base), "-TaskName", task, "-LogonType", logon, "-KvBaseUrl", kv.base,
         "-SwapGuardTaskNames", X.get("swapguard", {}).get(task, "IIHarness-none-swapguard")]     # never the real Taifex task name
    if legacy:
        a += ["-LegacyTaskNames", ",".join(X["legacy"][task]), "-PackageLegacyTaskNames", ",".join(X["pkglegacy"][task])]
    if bk is not None:
        a += ["-BackupDir", str(bk)]
    if pkg:
        a += ["-PackageZip", str(X["zip"]), "-ExpectedSha256", X["sha"]]
    if worker:
        a += ["-WorkerConfig", str(X["worker"] if worker is True else worker)]
    if kvenv and mode == "Install":
        a += ["-KvEnvFile", str(X["kvenv"])]
    if dry:
        a += ["-DryRun"]
    a += (extra or [])
    if popen:
        return subprocess.Popen([PS51, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(X["wrapper"])] + [str(x) for x in a],
                                env=sb.env(env_extra), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
    if cwd is not None:
        r = run([PS51, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(X["wrapper"])] + [str(x) for x in a], sb.env(env_extra), timeout, cwd=str(cwd))
    else:
        r = ps_file(sb, X["wrapper"], a, env_extra, timeout)
    OUTPUTS.append(r)
    r["lines"] = [l for l in r["out"].splitlines() if l.startswith("V342GOLIVE")]
    r["text"] = "\n".join(r["lines"])
    # R4: failure checks print only text[-300:]; keep the FAILED / code= line visible there
    failed = [l for l in r["lines"] if l.startswith("V342GOLIVE FAILED")]
    if failed and failed[-1] not in r["text"][-300:]:
        r["text"] += "\n" + failed[-1][:280]
    if mode == "Install" and not dry and not keep_trigger and r["rc"] == 0 and "INSTALL PASS" in r["text"]:
        r["trigger_neutralized"] = neutralize_trigger(task)
    if mode in ("Install", "Rollback") and not dry:   # v3.5.4 O5: after EVERY Install / Repair (an Install) / Rollback, pass or fail: the install re-registers <task>-collect with its hourly trigger on
        X["collector_watch"] = True
        if trigger_enabled(task + "-collect") not in ("absent", "0"):   # N2: the default-enabled hourly collector must not fire real public fetches from the harness
            r["collector_neutralized"] = neutralize_trigger(task + "-collect")
    return r


def tasks_dump(names):
    sb = X["sb"]
    txt = ("$o=@{}\nforeach($n in '%s'.Split(',')){ $t=Get-ScheduledTask -TaskName $n -ErrorAction SilentlyContinue\n"
           "if($t){ $o[$n]=@{exists=$true;state=[string]$t.State;xml=[string](Export-ScheduledTask -TaskName $n)} }else{ $o[$n]=@{exists=$false} } }\n"
           "[Console]::Out.Write(($o | ConvertTo-Json -Depth 4 -Compress))" % ",".join(names))
    r = ps_text(sb, txt, "dump.ps1")
    return json.loads(r["out"])


def strip_date(xml: str) -> str:
    return re.sub(r"<Date>[^<]*</Date>", "", xml or "")


def ledger(base: Path):
    p = base / "V342State" / "put-ledger.json"
    return json.loads(p.read_text(encoding="ascii")) if p.exists() else None


def ledger_bytes(base: Path):
    p = base / "V342State" / "put-ledger.json"
    return p.read_bytes() if p.exists() else None


LEDGER_V345_CAP = 600
# R3 item 1 / v3.5.1 (R30 F1): per cycle the SEC seal is 15 objects + the pointer (16 PUTs) plus the seal-time view-model blobs (blob:v1:, estimate_blobs partition):
# Top20 + company core + company deep = 3. The L1 fixture universe (tests/golive/fixtures/kv-prior/k013.bin) has 61 names and every one has a layer in
# config/bottleneck-layers-v3.json, so v349_seal_blocks.deep_cards returns 61 dc blocks and the split (default ON) seals the deep blob:
# 16 + 3 = 19 PUTs; v342_cadence.PUTS_PER_CYCLE = 48 ranking + 54 market/other (4 options + 5 reserved view-model keys + 9 prices) = 102 retry-inclusive reserved tries (the fixture seals 3 view models, one company key).
# tests/test_v351_l1_constants.py recomputes the 3 from the fixture, so a data change cannot drift unnoticed.
VIEW_MODEL_BLOBS = 3
VIEW_MODEL_BLOBS_MAX = 5
FIRST_CYCLE_PUTS = 16 + VIEW_MODEL_BLOBS
FIRST_CYCLE_PUTS_ALLOWED = (16 + VIEW_MODEL_BLOBS, 16 + VIEW_MODEL_BLOBS_MAX)
RESERVED_TRIES_PER_SLOT = 102     # v3.5.8: 48 ranking + 54 market (4 options, 5 view-model keys reserved = top20 + company x up to 3 shards + deep, 9 prices)
LEDGER_V344_CAP = 240
_BAK_RE = re.compile(r"^put-ledger\.json\.cap-(240|600)\.\d{4}-\d{2}-\d{2}\.bak$")


WRAPPER_STATE_FILES = ("install-record.json", "package-manifest.json", "publication-enabled.json")


def state_dir_names_ok(base: Path, installed=False):
    """v3.4.5: V342State may hold the ledger, its lock and the day-named cap backups (put-ledger.json.cap-<old>.<utc_day>.bak).
    installed=True (state while an install is active) also allows the wrapper's own records and the enable file."""
    extra = WRAPPER_STATE_FILES if installed else ()
    return all(p.name in ("put-ledger.json", "put-ledger.json.lock") + extra or _BAK_RE.match(p.name) for p in (base / "V342State").iterdir())


def v344_ledger_reads(base: Path):
    """Frozen oracle: logic of f6463c5 scripts/v342_put_ledger.py _load (cap exactly 240, used <= 240, no duplicate keys,
    valid day, size <= 1024). Returns (ok, doc)."""
    p = base / "V342State" / "put-ledger.json"
    try:
        raw = p.read_bytes()
        if len(raw) > 1024:
            return False, None

        def pairs(items):
            out = {}
            for k, v in items:
                if k in out:
                    raise ValueError("dup")
                out[k] = v
            return out
        doc = json.loads(raw.decode("utf-8"), object_pairs_hook=pairs)
        if (not isinstance(doc, dict) or set(doc) != {"schema", "utc_day", "used", "cap"} or doc["schema"] != "V342_UTC_DAY_PUT_LEDGER_V1"
                or not isinstance(doc["utc_day"], str) or type(doc["used"]) is not int or type(doc["cap"]) is not int
                or doc["cap"] != LEDGER_V344_CAP or not 0 <= doc["used"] <= LEDGER_V344_CAP):
            return False, doc
        dt.datetime.strptime(doc["utc_day"], "%Y-%m-%d")
        return True, doc
    except (OSError, ValueError, TypeError, UnicodeError):
        return False, None


def v344_cadence_reads(base: Path):
    """Frozen oracle: f6463c5 v342_cadence.read_state, same-day reserved_tries must be spent*60 or spent*48. Absent file or another day is fine."""
    c = cadence(base)
    if c is None:
        return True
    if c.get("utc_day") != dt.datetime.now(dt.timezone.utc).date().isoformat():
        return True
    spent = len(c["scheduled_slots"]) + c["recovery_count"]
    return c["reserved_tries"] in (spent * 60, spent * 48)


def downgraded_ledger_ok(base: Path, before):
    """After a Rollback (manual or automatic): v3.4.4 reads it, cap 240, used = min(used, 240), same utc_day as the v3.4.5 ledger."""
    ok, doc = v344_ledger_reads(base)
    return bool(ok and before and doc["cap"] == LEDGER_V344_CAP and doc["used"] == min(before["used"], LEDGER_V344_CAP)
                and doc["utc_day"] == before["utc_day"]), doc


def cadence(base: Path):
    p = base / "V213Runtime" / "data" / "v342-publication" / "cadence-state.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def guard_or_skip(label, hold_s, max_wait_s=1500):
    """N-P1-1: every case that runs the real PowerShell runner (which takes the session-wide production operation mutex) first WAITS (bounded,
    logged) until production_window_safe() says safe; if it never does the case is a named SKIP."""
    ok, why = wait_window_safe(X["sb"], label, hold_s, max_wait_s, log=log)
    if not ok:
        raise SkipCase("%s:%s" % (label, why))


def cycle(base: Path, clock: str | None, extra_env=None, timeout=2700, direct=False):
    sb: Sandbox = X["sb"]
    kv: FakeKV = X["kv"]
    if not direct:
        guard_or_skip("runner_cycle", 150)
    R = base / "V213Runtime"
    kv.clear()
    env = {}
    if clock:
        env["V342_CLOCK_UTC"] = clock
    env.update(extra_env or {})
    t = time.time()
    if direct:
        # same python entry the runner calls (v342_cycle.py); used where the fixed error code on stderr is asserted,
        # because the PowerShell runner only forwards stdout status lines (see report: codes are not visible to the operator)
        r = run([sys.executable, "-B", str(R / "scripts" / "v342_cycle.py"), "--runtime-root", str(R), "--mode", "scheduled"], sb.env(env), timeout, cwd=str(R))
    else:
        r = ps_file(sb, R / "scripts" / "run_v342_scheduled_publication.ps1", ["-RuntimeRoot", R, "-Mode", "Scheduled"], env, timeout)
    OUTPUTS.append(r)
    lg = kv.log()
    r["log"] = lg
    r["puts"] = [e for e in lg if e["method"] == "PUT" and e["sub"] == "values"]
    r["ok_puts"] = [e for e in r["puts"] if e["status"] == 200]
    # the generic PowerShell wrapper (run_production_sealed_refresh.ps1, local_model_endpoint.py) GETs /v1/models and /models on
    # loopback listeners: recorded as a finding (X["model_probes"]), everything else must be a KV route
    probes = [e for e in lg if e["kind"] != "kv" and e["sub"] in ("/v1/models", "/models")]
    X["model_probes"] = X.get("model_probes", 0) + len(probes)
    r["others"] = [e for e in lg if e not in probes and (e["kind"] != "kv" or e["sub"] not in ("values", "keys"))]
    outs = sorted((R / "data/v342-publication/outcomes").glob("*.json"), key=lambda p: p.stat().st_mtime) if (R / "data/v342-publication/outcomes").exists() else []
    r["outcome"] = None
    if outs and outs[-1].stat().st_mtime >= t:
        try:
            o = json.loads(outs[-1].read_text(encoding="utf-8"))
            r["outcome"] = {k: o.get(k) for k in ("status", "phase", "error_category", "pointer_state", "retention_reason", "objects_verified", "cli_attempts_total")}
        except (OSError, ValueError):
            pass
    m = re.search(r"code=(V342_[A-Z0-9_]+)", r["out"] + r["err"])
    r["code"] = m.group(1) if m else None
    if direct:
        r["status"] = "COMPLETE" if r["rc"] == 0 else "FAILED"
    else:
        r["status"] = "COMPLETE" if "V342_SCHEDULED_PUBLICATION = COMPLETE" in r["out"] else ("FAILED" if "V342_SCHEDULED_PUBLICATION = FAILED" in r["out"] else "?")
    sm = re.search(r'"status":"([A-Z_]+)"', r["out"])
    r["json_status"] = sm.group(1) if sm else None
    log("cycle %s rc=%s %s code=%s puts=%d ok=%d secs=%d" % (clock, r["rc"], r["status"], r["code"], len(r["puts"]), len(r["ok_puts"]), r["secs"]))
    return r


def fresh_slot(base: Path):
    """Test setup only: a new UTC day for the cadence file and the partition budget (both ignore/lag the clock seam).
    The PUT ledger is NOT touched here; it is the guard under test."""
    R = base / "V213Runtime"
    for p in (R / "data/v342-publication/cadence-state.json", R / "data/v342-publication/cadence-state.json.lock",
              R / "data/cache/ranking-kv-write-budget.json", R / "data/cache/ranking-kv-write-budget.json.lock"):
        if p.exists():
            p.unlink()


def reseed():
    """KV back to the pre-cutover fixture AND no local last-good custody: the publisher compares the candidate with the LOCAL
    confirmed snapshot (RETAINED_LAST_GOOD / NO_CHANGE inside the 6 h heartbeat), else with the KV pointer, so every case that
    must reach the PUT stage starts from the same prior state."""
    X["kv"].start()
    # the local blob ledger says which blobs were uploaded; the reseeded KV no longer holds them (the deep blob repeats its sha256 within a UTC day): R31 G1
    prune_blob_ledger(X["base"] / "V213Runtime" / "data" / "cache" / "kv-blob-ledger.json", lambda key: X["kv"].get(key) is not None)
    snaps = X["base"] / "V213Runtime" / "data" / "v342-snapshots"
    if snaps.exists():   # local last-good custody: a fresh machine has none, so the candidate is compared with the KV pointer
        for p in snaps.iterdir():
            if p.is_dir():
                shutil.rmtree(p, ignore_errors=True)
            else:
                p.unlink()   # includes the .ranking-last-good.json receipt and the pending-pointer marker


def pointer_run(kv: FakeKV):
    raw = kv.get("snapshot:current")
    return json.loads(raw.decode())["run_id"] if raw else None


def make_old_runtime(root: Path):
    for sub in ("data/deep/er", "scripts", "cloud"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    (root / "data/state.json").write_text('{"old":true}', encoding="utf-8")
    (root / "data/deep/er/leaf.txt").write_text("leaf\r\nline2\r\n", encoding="utf-8", newline="")
    (root / "scripts/old_runner.ps1").write_text("# old runner\n", encoding="utf-8")
    (root / "blob.bin").write_bytes(bytes(range(256)) * 400)
    (root / "empty.dat").write_bytes(b"")
    (root / "unicode-é中.txt").write_text("u", encoding="utf-8")


def create_tasks(names_enabled: dict, interactive_old: str):
    sb = X["sb"]
    lines = ["$a=New-ScheduledTaskAction -Execute 'cmd.exe' -Argument '/c exit 0'",
             "$t=New-ScheduledTaskTrigger -Once -At ([datetime]'2030-01-01T00:00:00')",
             "$p=New-ScheduledTaskPrincipal -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive"]
    for n, en in names_enabled.items():
        lines.append("Register-ScheduledTask -TaskName '%s' -Action $a -Trigger $t -Principal $p -Force | Out-Null" % n)
        if not en:
            lines.append("Disable-ScheduledTask -TaskName '%s' | Out-Null" % n)
    r = ps_text(sb, "\n".join(["$ErrorActionPreference='Stop'"] + lines), "mk.ps1")
    assert r["rc"] == 0, r["err"][:200]


def cleanup_tasks(names):
    sb = X["sb"]
    # harness-prefixed names only (R3 item 7); the wrapper-derived off-slot collector task is <task>-collect
    names = [n for n in names if n.startswith("IIHarness-")]
    names = names + [n + "-collect" for n in names]
    ps_text(sb, "\n".join("Unregister-ScheduledTask -TaskName '%s' -Confirm:$false -ErrorAction SilentlyContinue" % n for n in names), "rm.ps1")


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def skip(label, reason):
    """A SKIP is recorded as such (never as a silent PASS)."""
    X.setdefault("skipped", []).append(label + ": " + reason)
    Cur.checks.append({"label": "SKIPPED:" + label, "ok": True, "detail": ""})
    log("SKIP %s (%s)" % (label, reason))


def clock_env_safe():
    """The user-scope V342_CLOCK_UTC is inherited by EVERY task of this user. Only touch it when no other task runs the v342
    runner and no real publication slot (UTC 01/09/17, minute < 10) is within 30 minutes either way."""
    now = dt.datetime.now(dt.timezone.utc)
    m = now.hour * 60 + now.minute
    for slot in (1, 9, 17):
        if abs(m - slot * 60) <= 30:
            return False, "UTC is within 30 min of the %02d:00 slot" % slot
    r = ps_text(X["sb"], "Get-ScheduledTask | ForEach-Object { $n=$_.TaskName; foreach($a in @($_.Actions)){ if(([string]$a.Arguments) -like '*run_v342_scheduled_publication*' -and $n -notlike 'IIHarness-*'){ $n } } }", "own.ps1")
    others = [l.strip() for l in r["out"].splitlines() if l.strip()]
    if others:
        return False, "another registered task runs the v342 runner (%d)" % len(others)
    return True, ""


def wait_user_env_visible(value, rid):
    """A scheduled task sees the user environment as of ITS launch: prove it with a probe task before the real run
    (broadcasts WM_SETTINGCHANGE between attempts)."""
    import ctypes
    sb = X["sb"]
    name = "IIHarness-%s-envprobe" % rid
    outf = sb.root / "tmp" / "envprobe.txt"
    script = "\n".join([
        "$a=New-ScheduledTaskAction -Execute 'cmd.exe' -Argument '/c echo %%V342_CLOCK_UTC%%> \"%s\"'" % str(outf),
        "$p=New-ScheduledTaskPrincipal -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive",
        "Register-ScheduledTask -TaskName '%s' -Action $a -Principal $p -Force | Out-Null" % name])
    ps_text(sb, script, "mkprobe.ps1")
    X.setdefault("sched_names", []).append(name)
    for attempt in range(6):
        if outf.exists():
            outf.unlink()
        try:
            ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, "Environment", 2, 5000, ctypes.byref(ctypes.c_ulong()))
        except Exception:
            pass
        ps_text(sb, "Start-ScheduledTask -TaskName '%s'" % name, "stprobe.ps1")
        for _ in range(20):
            time.sleep(1)
            if outf.exists() and outf.read_text(errors="replace").strip():
                break
        if outf.exists() and outf.read_text(errors="replace").strip() == value:
            return attempt + 1
        time.sleep(3)
    return 0


def task_info(T):
    q = ps_text(X["sb"], "$t=Get-ScheduledTask -TaskName '%s'; $i=Get-ScheduledTaskInfo -TaskName '%s'; [Console]::Out.Write(([string]$t.State)+'|'+$i.LastTaskResult+'|'+$i.LastRunTime.ToString('o'))" % (T, T), "qi.ps1")
    parts = q["out"].strip().split("|")
    return parts if len(parts) == 3 else ["?", "?", "?"]


def sched_start_and_wait(T, timeout=2400):
    """Start the task through the real scheduler and wait for THAT run (a StartWhenAvailable catch-up run right after
    registration must not be mistaken for it: wait for Ready, remember LastRunTime, start, wait for a new LastRunTime and Ready)."""
    t0 = time.time()
    while time.time() - t0 < timeout:
        st = task_info(T)
        if st[0] == "Ready":
            break
        time.sleep(5)
    base = task_info(T)[2]
    ps_text(X["sb"], "Start-ScheduledTask -TaskName '%s'" % T, "stx.ps1")
    while time.time() - t0 < timeout:
        time.sleep(5)
        st = task_info(T)
        if st[0] == "Ready" and st[2] != base:
            return st
    return None


def decision_probe(base, tag):
    """N-P2-1: proof of the cadence decision from the run's OWN output. A test-only IIHarness-* task runs the same python entry the runner
    calls (v342_cycle.py, same user environment as the scheduler gives every task) with stdout redirected into a file, and the printed status is read."""
    sb = X["sb"]
    R = base / "V213Runtime"
    out = sb.root / "tmp" / ("probe-%s.txt" % tag)
    name = "IIHarness-%s-probe-%s" % (X["rid"], tag)
    cmdline = '/c ""%s" -B "%s" --runtime-root "%s" --mode scheduled > "%s" 2>&1"' % (sys.executable, R / "scripts" / "v342_cycle.py", R, out)
    ps_text(sb, "$a=New-ScheduledTaskAction -Execute 'cmd.exe' -Argument '%s'\n$p=New-ScheduledTaskPrincipal -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive\n"
                "Register-ScheduledTask -TaskName '%s' -Action $a -Principal $p -Force | Out-Null" % (cmdline.replace("'", "''"), name), "mkprobe2.ps1")
    X.setdefault("sched_names", []).append(name)
    st = sched_start_and_wait(name, 300)
    if st is None or not out.exists():
        return None
    m = re.search(r'"status":"([A-Z_]+)"', out.read_text(encoding="utf-8", errors="replace"))
    return m.group(1) if m else None


def iih_tasks_of_this_run():
    r = ps_text(X["sb"], "Get-ScheduledTask | Where-Object { $_.TaskName -like 'IIHarness-%s-*' } | ForEach-Object { $_.TaskName }" % X["rid"], "il.ps1")
    return [l.strip() for l in r["out"].splitlines() if l.strip()]


def real_task_names():
    r = ps_text(X["sb"], "Get-ScheduledTask | Where-Object { $_.TaskName -like 'Investor*' } | ForEach-Object { $_.TaskName }", "rl.ps1")
    return [l.strip() for l in r["out"].splitlines() if l.strip()]


def real_digest():
    """Read-only fingerprint of what must not change: real task definitions (XML + disabled flag; the Running/Ready state
    legitimately flips when the real hourly task fires) and the live runtime's CODE tree (scripts/*.ps1|py file set, bytes and newest mtime);
    its data/logs keep changing under the real scheduled tasks and are not ours."""
    import hashlib
    d = tasks_dump(X["real_tasks"]) if X["real_tasks"] else {}
    norm = {k: [v.get("exists"), v.get("state") == "Disabled", hashlib.sha256((v.get("xml") or "").encode()).hexdigest()] for k, v in d.items()}
    h = hashlib.sha256(json.dumps(norm, sort_keys=True).encode()).hexdigest()
    live = Path(os.environ.get("LOCALAPPDATA", "")) / "InvestorIntelligence" / "V213Runtime" / "scripts"
    n = size = 0
    newest = 0.0
    if live.exists():
        for dp, dn, fn in os.walk(live):
            for f in fn:
                try:
                    st = (Path(dp) / f).stat()
                    n += 1
                    size += st.st_size
                    newest = max(newest, st.st_mtime)
                except OSError:
                    pass
    return {"tasks": h, "live_script_files": n, "live_script_bytes": size, "live_script_newest_mtime": newest}


# ---------------------------------------------------------------- cases
@case
def c00_setup():
    sb: Sandbox = X["sb"]
    S = sb.root
    X["kv"].start()
    (S / "kv.env").write_text(kv_env_text(X["kv"].base), encoding="utf-8")
    X["kvenv"] = S / "kv.env"
    check("kv_started", X["kv"].ctl("ping") is not None)
    base = S / "main"
    make_old_runtime(base / "V213Runtime")
    X["base"] = base
    X["pre_runtime"] = tree_hashes(base / "V213Runtime")
    rid = X["rid"]
    X["T"] = "IIHarness-%s-sealed" % rid
    X["legacy"] = {X["T"]: ["IIHarness-%s-freerelay" % rid, "IIHarness-%s-watchdog" % rid]}
    X["pkglegacy"] = {X["T"]: ["IIHarness-%s-v21m" % rid, "IIHarness-%s-v21e" % rid]}
    en = {X["T"]: True, X["legacy"][X["T"]][0]: True, X["legacy"][X["T"]][1]: True, X["pkglegacy"][X["T"]][0]: True, X["pkglegacy"][X["T"]][1]: False}
    create_tasks(en, X["T"])
    X["sbx_tasks"] = list(en)
    X["pre_tasks"] = tasks_dump(X["sbx_tasks"])
    check("sandbox_tasks_created", all(v["exists"] for v in X["pre_tasks"].values()))
    X["real_tasks"] = real_task_names()
    X["real_before"] = real_digest()
    X["clone_before"] = tree_hashes(X["clone"])
    X["pkgdir_before"] = {p.name: sha_file(p) for p in X["zip"].parent.glob(X["zip"].stem + ".*")}
    check("package_sha", sha_file(X["zip"]) == X["sha"])
    # KV snapshot of the seeded fake (the rollback fixture)
    snap = S / "snap0"
    r = run([sys.executable, "-I", "-B", str(X["clone"] / "tools/golive/kv_snapshot.py"), "capture", "--dir", str(snap),
             "--base-url", X["kv"].base, "--account-id", DUMMY_ACCOUNT], sb.env({"CLOUDFLARE_API_TOKEN": DUMMY_TOKEN}), 120)
    OUTPUTS.append(r)
    check("kv_snapshot_capture", r["rc"] == 0 and '"keys": 16' in r["out"], r["err"])
    X["snap0"] = snap
    X["listing_before"] = set()
    for sub in ("main", "bk", "tmp", "lad", "appdata", "home"):
        X["listing_before"] |= {sub + "/" + p for p in tree_paths(S / sub)}
    X["prior_run"] = pointer_run(X["kv"])
    X["D"] = [dt.datetime.now(dt.timezone.utc).date()] * 8   # the REAL UTC day: the partition budget ignores V342_CLOCK_UTC
    check("prior_pointer_present", bool(X["prior_run"]))


@case
def c01_dryrun_and_refusals():
    base, T = X["base"], X["T"]
    before = tree_hashes(base / "V213Runtime")
    tb = tasks_dump(X["sbx_tasks"])
    bk = X["sb"].root / "bk" / "dry"
    r = wrapper("Install", base, T, bk=bk, dry=True)
    check("dryrun_rc0", r["rc"] == 0 and "INSTALL DRYRUN PASS" in r["text"], r["text"][-300:])
    check("dryrun_prints_worker_commands", r["text"].count("PRINT worker_") == 4)
    pr = [l for l in r["lines"] if "PRINT worker_" in l]
    check("printed_wrangler_commands_use_installed_copy_from_runtime_cloud", len(pr) == 4 and all(" -c wrangler.v342.production.toml" in l and r"\V213Runtime\cloud" in l and "worker.private" not in l for l in pr), pr[:1])
    check("dryrun_no_backup_dir", not bk.exists())
    check("dryrun_no_mutation", tree_hashes(base / "V213Runtime") == before and tasks_dump(X["sbx_tasks"]) == tb and not (base / "V342State").exists())
    bad = X["sha"][:-1] + ("0" if X["sha"][-1] != "0" else "1")
    saved = X["sha"]
    X["sha"] = bad
    r = wrapper("Install", base, T, bk=X["sb"].root / "bk" / "badsha")
    X["sha"] = saved
    check("refuse_wrong_package_sha", r["rc"] != 0 and "V342W_PACKAGE_SHA_MISMATCH" in r["text"], r["text"][-200:])
    ex = X["sb"].root / "bk" / "exists"
    ex.mkdir()
    r = wrapper("Install", base, T, bk=ex)
    check("refuse_existing_backup_dir", r["rc"] != 0 and "V342W_BACKUP_DIR_EXISTS" in r["text"])
    r = wrapper("Install", base, T, bk=base / "V213Runtime" / "bk")
    check("refuse_backup_inside_runtime", r["rc"] != 0 and "V342W_BACKUP_DIR_INSIDE_RUNTIME" in r["text"])
    r = wrapper("Install", base, T, bk=X["sb"].root / "bk" / "x1", extra=["-KvBaseUrl", "http://example.com/client/v4"])
    # the later -KvBaseUrl wins in PowerShell? duplicate parameter is an error -> still a refusal
    check("refuse_non_loopback_http_kv", r["rc"] != 0)
    r2 = run([PS51, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(X["wrapper"]), "-Mode", "Verify", "-InstallRoot", str(base),
              "-TaskName", T, "-KvBaseUrl", "http://example.com/client/v4"], X["sb"].env(), 120)
    OUTPUTS.append(r2)
    check("refuse_non_loopback_http_kv_exact", r2["rc"] != 0 and "V342W_KV_BASE_URL_REFUSED" in (r2["out"] + r2["err"]), r2["out"][-200:])
    r3 = run([PS51, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(X["wrapper"]), "-Mode", "Verify", "-InstallRoot", str(base),
              "-TaskName", "bad name;x"], X["sb"].env(), 120)
    OUTPUTS.append(r3)
    check("refuse_invalid_task_name", r3["rc"] != 0 and "V342W_TASK_NAME_INVALID" in (r3["out"] + r3["err"]))
    r4 = run([PS51, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(X["wrapper"]), "-Mode", "Verify", "-InstallRoot", str(base),
              "-TaskName", T], X["sb"].env({"CLOUDFLARE_API_BASE_URL": "http://127.0.0.1:1/x"}), 120)
    OUTPUTS.append(r4)
    check("refuse_stray_base_url_env_in_production", r4["rc"] != 0 and "V342W_KV_BASE_URL_ENV_CONFLICT" in (r4["out"] + r4["err"]))
    r = wrapper("Install", base, T, bk=X["sb"].root / "bk" / "nw", worker=False)
    check("refuse_install_without_worker_config", r["rc"] != 0 and "V342W_WORKER_CONFIG_REQUIRED" in r["text"], r["text"][-200:])
    good = X["worker"].read_text(encoding="utf-8")
    bad1 = X["sb"].root / "worker.bad-friends.toml"
    bad1.write_text(good.replace('V21_SCHEDULED_PUSH_ENABLED', 'V213_LINE_ACCESS_MODE = "all_friends"\nV21_SCHEDULED_PUSH_ENABLED', 1)
                    .replace('name = "V213_FRIEND_QA_GATE"', 'name = "V213_OTHER"'), encoding="utf-8")
    r = wrapper("Install", base, T, bk=X["sb"].root / "bk" / "bf", worker=bad1)
    check("refuse_all_friends_config_without_friend_do_binding", r["rc"] != 0 and "V342W_WORKER_CONFIG_INVALID" in r["text"], r["text"][-200:])
    bad2 = X["sb"].root / "worker.bad-ns.toml"
    bad2.write_text(good.replace("96142af40b5d4213862d5483fe3a66da", "0" * 32), encoding="utf-8")
    r = wrapper("Install", base, T, bk=X["sb"].root / "bk" / "bn", worker=bad2)
    check("refuse_config_with_wrong_public_namespace", r["rc"] != 0 and "V342W_WORKER_CONFIG_INVALID" in r["text"])
    bad3 = X["sb"].root / "worker.bad-push.toml"
    bad3.write_text(good.replace('V21_SCHEDULED_PUSH_ENABLED = "false"', 'V21_SCHEDULED_PUSH_ENABLED = "maybe"'), encoding="utf-8")
    r = wrapper("Install", base, T, bk=X["sb"].root / "bk" / "bp", worker=bad3)
    check("refuse_config_with_bad_push_flag", r["rc"] != 0 and "V342W_WORKER_CONFIG_INVALID" in r["text"])
    check("config_refusals_make_no_backup_or_state", not (X["sb"].root / "bk" / "bf").exists() and not (X["sb"].root / "bk" / "bn").exists() and not (X["sb"].root / "bk" / "bp").exists())
    check("refusals_no_mutation", tree_hashes(base / "V213Runtime") == before and tasks_dump(X["sbx_tasks"]) == tb and not (base / "V342State").exists())
    ex.rmdir()


@case
def c02_s4u_fails_closed_without_elevation():
    base, T = X["base"], X["T"]
    if is_admin():
        check("s4u_skipped_elevated_session", True)
        return
    bk = X["sb"].root / "bk" / "s4u"
    r = wrapper("Install", base, T, bk=bk, logon="S4U")
    check("s4u_install_fails", r["rc"] != 0 and "INSTALL FAILED" in r["text"], r["text"][-300:])
    check("s4u_auto_rollback_pass", "ROLLBACK PASS" in r["text"], r["text"][-300:])
    check("s4u_runtime_byte_exact", tree_hashes(base / "V213Runtime") == X["pre_runtime"])
    post = tasks_dump(X["sbx_tasks"])
    pre = X["pre_tasks"]
    check("s4u_tasks_restored", all(post[n]["exists"] == pre[n]["exists"] and post[n]["state"] == pre[n]["state"] and post[n]["xml"] == pre[n]["xml"] for n in pre))
    check("s4u_enable_file_absent", not (base / "V342State" / "publication-enabled.json").exists())
    # leftover dirs from the failed attempt are the installer's declared names
    kids = sorted(p.name for p in base.iterdir())
    check("p0_3_failed_first_install_leaves_no_V342_dot_children", not [k for k in kids if k.startswith("V342.") or k.startswith("V342Src")], kids)
    check("failed_first_install_only_ledger_state_dir_remains", set(kids) <= {"V213Runtime", "V342State"}, kids)
    X["note_s4u"] = "S4U Register-ScheduledTask is access-denied in this non-elevated session; wrapper failed closed and restored the prior state"


@case
def c03_install_main():
    base, T = X["base"], X["T"]
    bk = X["sb"].root / "bk" / "b1"
    X["bk1"] = bk
    r = wrapper("Install", base, T, bk=bk)
    X["install1"] = r
    check("install_rc0", r["rc"] == 0, r["text"][-400:])
    check("install_verify_pass", "VERIFY PASS" in r["text"] and "INSTALL PASS" in r["text"], r["text"][-300:])
    if r["rc"] != 0:
        raise RuntimeError("install failed; later cases impossible")
    R = base / "V213Runtime"
    man = json.loads(X["zip"].with_suffix(".manifest.json").read_text(encoding="utf-8"))
    th = tree_hashes(R)
    bad = [f["path"] for f in man["files"] if th.get(f["path"]) != f["sha256"]]
    check("harness_independent_manifest_equal", not bad, bad[:3])
    extras = sorted(set(th) - {f["path"] for f in man["files"]})
    check("only_declared_extras", all(e.startswith("data/") or e in ("cloud/wrangler.v342.production.toml", "cloud/.env") for e in extras), extras[:5])
    tk = tasks_dump(X["sbx_tasks"])
    L = X["legacy"][T] + X["pkglegacy"][T]
    check("old_writers_disabled", all(tk[n]["state"] == "Disabled" for n in L), {n: tk[n]["state"] for n in L})
    check("new_task_enabled", tk[T]["exists"] and tk[T]["state"] != "Disabled")
    check("new_task_replaced_old_action", "run_v342_scheduled_publication.ps1" in tk[T]["xml"] and "cmd.exe" not in tk[T]["xml"])
    check("enable_file_present", (base / "V342State" / "publication-enabled.json").exists())
    lg = ledger(base)
    check("ledger_initialised", lg is not None and lg["used"] == 0 and lg["cap"] == LEDGER_V345_CAP and lg["utc_day"] == dt.datetime.now(dt.timezone.utc).date().isoformat(), lg)
    check("old_data_carried", (R / "data/state.json").read_text(encoding="utf-8") == '{"old":true}')
    check("old_runtime_retained_for_rollback", any(p.name.startswith("V342.previous.") for p in base.iterdir()))
    check("backup_complete", (bk / "BACKUP-COMPLETE.json").exists() and tree_hashes(bk / "runtime") == X["pre_runtime"])
    X["task_xml_after_install1"] = strip_date(tk[T]["xml"])
    X["audit_start_listing"] = X["listing_before"]


@case
def c04_verify_is_readonly_and_detects_tampering():
    base, T = X["base"], X["T"]
    R = base / "V213Runtime"
    snap = lambda: tree_hashes(base)
    before = snap()
    r = wrapper("Verify", base, T, pkg=False, legacy=True)
    check("verify_rc0", r["rc"] == 0 and "VERIFY PASS" in r["text"], r["text"][-300:])
    check("verify_wrote_nothing", snap() == before)
    r = wrapper("Verify", base, T, pkg=True)
    check("verify_with_zip_rc0", r["rc"] == 0)
    # negative cases: every one must FAIL and name the failing check, then be repaired
    target = R / "scripts" / "v342_cadence.py"
    orig = target.read_bytes()
    target.write_bytes(orig + b"\n#x")
    r = wrapper("Verify", base, T, pkg=False)
    check("verify_fails_on_modified_file", r["rc"] != 0 and "files_equal_manifest" in r["text"])
    target.write_bytes(orig)
    stray = R / "scripts" / "stray.txt"
    stray.write_text("x")
    r = wrapper("Verify", base, T, pkg=False)
    check("verify_fails_on_unexpected_file", r["rc"] != 0 and "no_unexpected_runtime_files" in r["text"])
    stray.unlink()
    # V343: wrangler's account cache subtree is exempt from the unexpected-file check, and nothing else under node_modules is
    wcache = R / "cloud" / "node_modules" / ".cache" / "wrangler"
    wcache.mkdir(parents=True, exist_ok=True)
    (wcache / "wrangler-account.json").write_text("{}")
    r = wrapper("Verify", base, T, pkg=False)
    check("verify_allows_wrangler_cache_subtree", r["rc"] == 0 and "VERIFY PASS" in r["text"], r["text"][-300:])
    other = R / "cloud" / "node_modules" / ".cache" / "other-stray.json"
    other.write_text("{}")
    r = wrapper("Verify", base, T, pkg=False)
    check("verify_still_fails_on_other_node_modules_file", r["rc"] != 0 and "no_unexpected_runtime_files" in r["text"])
    other.unlink()
    shutil.rmtree(R / "cloud" / "node_modules" / ".cache", ignore_errors=True)
    ef = base / "V342State" / "publication-enabled.json"
    keep = ef.read_bytes()
    ef.write_bytes(keep.replace(b"runtime_root_sha256", b"runtime_root_sha257"))
    r = wrapper("Verify", base, T, pkg=False)
    check("verify_fails_on_bad_enable_file", r["rc"] != 0 and "enable_file_present" in r["text"], r["text"][-200:])
    ef.write_bytes(keep)
    leg = X["legacy"][T][0]
    ps_text(X["sb"], "Enable-ScheduledTask -TaskName '%s' | Out-Null" % leg, "en.ps1")
    r = wrapper("Verify", base, T, pkg=False)
    check("verify_fails_when_old_writer_enabled", r["rc"] != 0 and "old_writer_disabled" in r["text"])
    ps_text(X["sb"], "Disable-ScheduledTask -TaskName '%s' | Out-Null" % leg, "dis.ps1")
    wc = R / "cloud" / "wrangler.v342.production.toml"
    wk = wc.read_bytes()
    wc.unlink()
    r = wrapper("Verify", base, T, pkg=False)
    check("verify_fails_when_worker_config_missing", r["rc"] != 0 and "worker_config_present" in r["text"], r["text"][-200:])
    cyc = cycle(base, clk(X["D"][0], "01:03"), timeout=300, direct=True)
    check("cycle_refuses_without_worker_config_zero_puts", cyc["rc"] != 0 and cyc["code"] == "V342_DEPLOYED_WORKER_CONFIG_REQUIRED" and not cyc["puts"], (cyc["rc"], cyc["code"]))
    check("cycle_refusal_does_not_spend_slot", cadence(base) is None)
    wc.write_bytes(wk + b"\n# drift\n")
    r = wrapper("Verify", base, T, pkg=False)
    check("verify_fails_when_worker_config_differs_from_source", r["rc"] != 0 and "worker_config_equals_source" in r["text"], r["text"][-200:])
    wc.write_bytes(wk)
    rec = base / "V342State" / "install-record.json"
    rk = rec.read_bytes()
    rec.write_bytes(rk.replace(b'"package_sha256":"', b'"package_sha256":"0'))
    r = wrapper("Verify", base, T, pkg=True)
    check("verify_fails_when_install_record_package_sha_differs", r["rc"] != 0 and "install_record_package_sha" in r["text"], r["text"][-200:])
    rec.write_bytes(rk)
    r = wrapper("Verify", base, T, pkg=False, worker=False)
    check("verify_requires_worker_config_unless_contained", r["rc"] != 0 and "V342W_WORKER_CONFIG_REQUIRED" in r["text"], r["text"][-200:])
    safe, why = clock_env_safe()
    if safe:
        old_clock = user_env("V342_CLOCK_UTC")
        set_user_env("V342_CLOCK_UTC", "2026-01-01T01:05:00Z")
        try:
            r = wrapper("Verify", base, T, pkg=False)
        finally:
            set_user_env("V342_CLOCK_UTC", old_clock)
        check("verify_fails_when_clock_override_in_user_env", r["rc"] != 0 and "no_clock_override_user_env" in r["text"], r["text"][-200:])
        check("clock_user_env_restored_after_negative_case", user_env("V342_CLOCK_UTC") == old_clock)
    else:
        skip("verify_fails_when_clock_override_in_user_env", why)
    envf = R / "cloud" / ".env"
    ek = envf.read_bytes()
    envf.write_text("CLOUDFLARE_API_BASE_URL=http://127.0.0.1:1/other\n")
    r = wrapper("Verify", base, T, pkg=False)
    check("verify_fails_on_kv_base_url_mismatch", r["rc"] != 0 and "kv_env_file_matches_base_url" in r["text"])
    envf.write_bytes(ek)
    r = wrapper("Verify", base, T, pkg=False)
    check("verify_green_again_after_repairs", r["rc"] == 0, r["text"][-200:])


@case
def c05_install_twice_idempotent():
    base, T = X["base"], X["T"]
    R = base / "V213Runtime"
    lb = ledger_bytes(base)
    data_before = tree_hashes(R / "data")
    tk1 = tasks_dump(X["sbx_tasks"])
    bk = X["sb"].root / "bk" / "b2"
    r = wrapper("Install", base, T, bk=bk)
    check("install2_rc0", r["rc"] == 0 and "VERIFY PASS" in r["text"], r["text"][-400:])
    check("install2_ledger_untouched", ledger_bytes(base) == lb)
    check("install2_data_preserved", tree_hashes(R / "data") == data_before)
    tk2 = tasks_dump(X["sbx_tasks"])
    check("install2_task_xml_same", strip_date(tk2[T]["xml"]) == X["task_xml_after_install1"])
    check("install2_states_same", all(tk2[n]["state"] == tk1[n]["state"] for n in tk1))
    check("install2_two_previous_dirs", len([p for p in base.iterdir() if p.name.startswith("V342.previous.")]) == 2)
    check("install2_backup_is_the_v342_runtime", (bk / "runtime" / "scripts" / "v342_cycle.py").exists())
    check("install2_enable_file", (base / "V342State" / "publication-enabled.json").exists())


def base_cycle_checks(r, prior_run, kv, label, expect_puts=FIRST_CYCLE_PUTS_ALLOWED):
    allowed = (expect_puts,) if isinstance(expect_puts, int) else tuple(expect_puts)
    check(label + "_rc0_complete", r["rc"] == 0 and r["status"] == "COMPLETE" and r["json_status"] == "PUBLISHED_READBACK_CONFIRMED", (r["rc"], r["status"], r["code"], r["outcome"]))
    check(label + "_19_puts_all_200_16_seal_plus_3_view_models", len(r["puts"]) in allowed and len(r["ok_puts"]) == len(r["puts"]), len(r["puts"]))
    if r["puts"]:
        last = r["puts"][-1]["key"]
        check(label + "_pointer_put_last", last == "snapshot:current" and all(e["key"] != "snapshot:current" for e in r["puts"][:-1]))
    new = pointer_run(kv)
    check(label + "_pointer_advanced", new and new != prior_run, (new, prior_run))
    check(label + "_only_kv_routes_hit", not r["others"], [(e["method"], e["sub"]) for e in r["others"]][:5])
    check(label + "_all_requests_authenticated", all(e["auth"] for e in r["log"] if e["kind"] == "kv"))
    return new


@case
def c05b_sec_failure_cold_cache():
    # A declared SEC contact that is invalid is a genuine production failure (A6 candidate 1). It only bites when SEC data must be
    # fetched, so it runs first, with a cold cache (a warm cache would legitimately not need the network).
    base, kv = X["base"], X["kv"]
    D3 = dt.datetime.now(dt.timezone.utc).date()
    X["D"] = [D3] * 8
    before = pointer_run(kv)
    fresh_slot(base)
    r = cycle(base, clk(D3, "01:03"), {"SEC_CONTACT_EMAIL": "not-a-valid-declaration", "SEC_CORE_USER_AGENT": "invalid-declaration-without-at-sign"}, timeout=1500, direct=True)
    check("sec_fail_cycle_fails", r["rc"] != 0 and r["status"] == "FAILED", (r["rc"], r["status"], r["code"], r["outcome"]))
    check("sec_fail_zero_puts_pointer_unchanged", not r["puts"] and pointer_run(kv) == before, len(r["puts"]))
    check("sec_fail_code_is_child_step", r["code"] == "V342_CHILD_STEP_FAILED", r["code"])
    cd = cadence(base)
    check("sec_fail_slot_spent_no_retry_same_slot", cd and cd["scheduled_slots"] == [1], cd)
    check("sec_fail_ledger_untouched", ledger(base)["used"] == 0, ledger(base))


@case
def c05c_offline_flag_cold_cache_fails_closed():
    # B37_OFFLINE_NO_NETWORK can only tighten: no network, so a COLD cache cannot be refreshed (a warm byte-verified cache would be
    # replayed, which needs no network and is therefore not asserted here). Tested set here and unset in every other cycle.
    base, kv = X["base"], X["kv"]
    D3 = X["D"][2]
    fresh_slot(base)
    r = cycle(base, clk(D3, "09:03"), {"B37_OFFLINE_NO_NETWORK": "1"}, timeout=1500, direct=True)
    check("offline_flag_cold_cache_cycle_fails_safe", r["rc"] != 0 and not r["puts"], (r["rc"], len(r["puts"]), r["code"]))
    check("offline_flag_no_loopback_kv_traffic", not r["log"], len(r["log"]))


@case
def c06_first_cycle_from_empty_data():
    base, kv = X["base"], X["kv"]
    D1 = X["D"][0]
    R = base / "V213Runtime"
    fresh_slot(base)
    used0 = ledger(base)["used"]
    r = cycle(base, clk(D1, "01:05"))
    X["c1"] = r
    new = base_cycle_checks(r, X["prior_run"], kv, "c1")
    lg = ledger(base)
    check("c1_ledger_day_rolled_and_counts_launches", lg["utc_day"] == D1.isoformat() and lg["used"] == len(r["puts"]), lg)
    cd = cadence(base)
    check("c1_cadence_slot_1_spent", cd and cd["scheduled_slots"] == [1] and cd["reserved_tries"] == RESERVED_TRIES_PER_SLOT, cd)
    # the objects of the new run are all present and self-consistent with the pointer
    d = kv.dump()["keys"]
    objs = [k for k in d if k.startswith("snapshot:%s:" % new)]
    check("c1_15_objects_for_new_run", len(objs) == 15, len(objs))
    check("c1_prior_run_untouched", all(d[k]["sha256"] for k in d if k.startswith("snapshot:%s:" % X["prior_run"])))
    X["run1"] = new
    X["ledger_after_c1"] = lg["used"]


@case
def c07_duplicate_slot_and_outside_window():
    base, kv = X["base"], X["kv"]
    D1 = X["D"][0]
    before = ledger_bytes(base)
    r = cycle(base, clk(D1, "01:07"), direct=True)
    check("dup_slot_rc0_no_puts", r["rc"] == 0 and r["json_status"] == "DUPLICATE_SCHEDULED_SLOT" and not r["puts"], (r["rc"], r["json_status"]))
    r = cycle(base, clk(D1, "05:30"), direct=True)
    check("outside_window_rc0_no_puts", r["rc"] == 0 and r["json_status"] == "OUTSIDE_PUBLICATION_WINDOW" and not r["puts"], (r["rc"], r["json_status"]))
    check("outside_window_ledger_unchanged", ledger_bytes(base) == before)
    check("outside_window_fast", r["secs"] < 60, r["secs"])


@case
def c08_second_slot_unchanged_data_is_retained():
    base, kv = X["base"], X["kv"]
    D1 = X["D"][0]
    u0 = ledger_bytes(base)
    # 8 h later in production (heartbeat 6 h => publishes). Minutes later here: unchanged ranking inside the heartbeat window
    # is RETAINED_LAST_GOOD (NO_CHANGE): zero PUTs, nothing to confirm, and the cycle reports it as a failure (exit 1).
    r = cycle(base, clk(D1, "09:03"), direct=True)
    check("c2_retained_no_change_zero_puts", r["rc"] != 0 and not r["puts"] and r["code"] == "V342_SYNC_READBACK_NOT_CONFIRMED", (r["rc"], r["code"], len(r["puts"])))
    check("c2_pointer_unchanged_ledger_unchanged", pointer_run(kv) == X["run1"] and ledger_bytes(base) == u0)
    check("c2_cadence_slots_1_9_spent", cadence(base)["scheduled_slots"] == [1, 9])
    # a second PUBLICATION: the live pointer differs from the candidate (KV back to the pre-cutover fixture)
    reseed()
    fresh_slot(base)
    r = cycle(base, clk(D1, "09:04"))
    new = base_cycle_checks(r, X["prior_run"], kv, "c2b")
    lg = ledger(base)
    check("c2b_ledger_accumulates", lg["utc_day"] == D1.isoformat() and lg["used"] == X["ledger_after_c1"] + len(r["puts"]), lg)
    X["run2"] = new


@case
def c09_cap_minus_one_then_stop():
    base, kv = X["base"], X["kv"]
    D1 = X["D"][0]
    reseed()
    fresh_slot(base)
    lp = base / "V342State" / "put-ledger.json"
    # The limit reserve() enforces (549 since v3.5.4), read from the installed package under test, not repo scripts/; sys.path is restored.
    saved = list(sys.path)
    sys.path.insert(0, str(base / "V213Runtime" / "scripts"))
    try:
        from v342_cadence import PUT_DAILY_LIMIT as LIMIT
    finally:
        sys.path[:] = saved
    lp.write_text(json.dumps({"cap": LEDGER_V345_CAP, "schema": "V342_UTC_DAY_PUT_LEDGER_V1", "used": LIMIT - 1, "utc_day": D1.isoformat()}, sort_keys=True, separators=(",", ":")), encoding="ascii")
    r = cycle(base, clk(D1, "17:02"))
    check("cap1_cycle_fails_closed", r["rc"] != 0 and r["status"] == "FAILED", (r["rc"], r["status"]))
    check("cap1_exactly_one_put_launched", len(r["puts"]) == 1, len(r["puts"]))
    check("cap1_pointer_not_advanced", pointer_run(kv) == X["prior_run"] and not any(e["key"] == "snapshot:current" for e in r["puts"]))
    lg = ledger(base)
    check("cap1_ledger_at_limit_not_over", lg["used"] == LIMIT and lg["cap"] == LEDGER_V345_CAP, lg)
    X["run_after_cap"] = pointer_run(kv)


@case
def c10_utc_rollover():
    base, kv = X["base"], X["kv"]
    D2 = X["D"][1]
    prev = (D2 - dt.timedelta(days=1)).isoformat()
    # rollover tested at the ledger/cadence level (the clock seam does not reach the partition budget):
    # yesterday's files are full, today's first slot must publish and today's counters start from zero.
    reseed()
    fresh_slot(base)
    (base / "V342State" / "put-ledger.json").write_text(json.dumps({"cap": LEDGER_V345_CAP, "schema": "V342_UTC_DAY_PUT_LEDGER_V1", "used": LEDGER_V345_CAP, "utc_day": prev}, sort_keys=True, separators=(",", ":")), encoding="ascii")
    cp = base / "V213Runtime/data/v342-publication/cadence-state.json"
    cp.parent.mkdir(parents=True, exist_ok=True)
    cp.write_text(json.dumps({"recovery_count": 0, "reserved_tries": 180, "scheduled_slots": [1, 9, 17], "schema": "V342_SEC_CADENCE_V1", "utc_day": prev}, sort_keys=True, separators=(",", ":")), encoding="utf-8")
    r = cycle(base, clk(D2, "01:04"))
    new = base_cycle_checks(r, X["prior_run"], kv, "roll")
    lg = ledger(base)
    check("roll_ledger_reset_to_new_day", lg["utc_day"] == D2.isoformat() and lg["used"] == len(r["puts"]), lg)
    check("roll_cadence_new_day", cadence(base)["utc_day"] == D2.isoformat() and cadence(base)["scheduled_slots"] == [1])
    X["run3"] = new


@case
def c11_transient_429_then_success():
    base, kv = X["base"], X["kv"]
    D2 = X["D"][1]
    reseed()
    fresh_slot(base)
    kv.clear()
    kv.rules([{"method": "PUT", "key_re": "top20-report", "status": 429, "count": 2}])
    u0 = ledger(base)["used"]
    saved_clear = kv.clear
    kv.clear = lambda: None   # keep the rule through cycle()'s own clear
    try:
        r = cycle(base, clk(D2, "09:02"))
    finally:
        kv.clear = saved_clear
    check("429_cycle_succeeds_after_retries", r["rc"] == 0 and r["status"] == "COMPLETE", (r["rc"], r["status"], r["code"]))
    n429 = len([e for e in r["puts"] if e["status"] == 429])
    check("429_two_throttled_attempts_seen", n429 == 2, n429)
    lg = ledger(base)
    check("429_every_launch_reserved", lg["used"] - u0 >= len(r["ok_puts"]) and lg["used"] - u0 <= len(r["puts"]) + 0, (lg["used"] - u0, len(r["puts"])))
    check("429_ledger_counts_all_launches", lg["used"] - u0 == len(r["puts"]), (lg["used"] - u0, len(r["puts"])))
    check("429_pointer_advanced", pointer_run(kv) != X["prior_run"])
    X["run4"] = pointer_run(kv)


@case
def c12_persistent_5xx_fails_closed():
    base, kv = X["base"], X["kv"]
    D2 = X["D"][1]
    reseed()
    fresh_slot(base)
    kv.rules([{"method": "PUT", "key_re": "macro-industry", "status": 503, "count": -1}])
    u0 = ledger(base)["used"]
    saved_clear = kv.clear
    kv.clear = lambda: None
    try:
        r = cycle(base, clk(D2, "17:03"))
    finally:
        kv.clear = saved_clear
    kv.rules([])
    check("5xx_cycle_fails", r["rc"] != 0 and r["status"] == "FAILED", (r["rc"], r["status"]))
    check("5xx_pointer_not_written", not any(e["key"] == "snapshot:current" for e in r["puts"]) and pointer_run(kv) == X["prior_run"])
    lg = ledger(base)
    check("5xx_ledger_counts_all_launches", lg["used"] - u0 == len(r["puts"]), (lg["used"] - u0, len(r["puts"])))
    check("5xx_bounded_by_cycle_cap", len(r["puts"]) <= RESERVED_TRIES_PER_SLOT, len(r["puts"]))


@case
def c15_lock_contention():
    base, kv = X["base"], X["kv"]
    D3 = X["D"][2]
    R = base / "V213Runtime"
    holder = (
        "import os,sys,time,msvcrt\n"
        "fd=os.open(sys.argv[1],os.O_CREAT|os.O_RDWR|os.O_BINARY,0o600)\n"
        "os.write(fd,b'0') if os.fstat(fd).st_size==0 else None\n"
        "os.lseek(fd,0,0)\nmsvcrt.locking(fd,msvcrt.LK_NBLCK,1)\nprint('LOCKED',flush=True)\ntime.sleep(float(sys.argv[2]))\n")
    hp = X["sb"].root / "tmp" / "holder.py"
    hp.write_text(holder)
    # (a) cadence lock held: fails before any source or KV work
    fresh_slot(base)
    lock = R / "data/v342-publication/cadence-state.json.lock"
    p = subprocess.Popen([sys.executable, "-I", "-B", str(hp), str(lock), "120"], stdout=subprocess.PIPE, stdin=subprocess.DEVNULL, text=True)
    p.stdout.readline()
    try:
        r = cycle(base, clk(X["D"][2], "17:03"), timeout=600, direct=True)
    finally:
        p.kill()
    check("lock_cadence_cycle_fails", r["rc"] != 0 and r["code"] == "V342_CADENCE_ADMISSION_REFUSED", (r["rc"], r["code"]))
    check("lock_cadence_no_puts_fast", not r["puts"] and r["secs"] < 120, r["secs"])
    # (b) ledger lock held: the cycle reaches the first PUT and is refused there
    lock2 = base / "V342State" / "put-ledger.json.lock"
    before = ledger_bytes(base)
    reseed()
    fresh_slot(base)
    p = subprocess.Popen([sys.executable, "-I", "-B", str(hp), str(lock2), "3000"], stdout=subprocess.PIPE, stdin=subprocess.DEVNULL, text=True)
    p.stdout.readline()
    try:
        r = cycle(base, clk(X["D"][3], "01:03"), timeout=2700)
    finally:
        p.kill()
    check("lock_ledger_cycle_fails_closed", r["rc"] != 0 and r["status"] == "FAILED", (r["rc"], r["status"]))
    check("lock_ledger_zero_puts", not r["puts"], len(r["puts"]))


@case
def c16_containment_and_missing_ledger():
    base, kv, T = X["base"], X["kv"], X["T"]
    D4 = X["D"][4]
    ef = base / "V342State" / "publication-enabled.json"
    keep = ef.read_bytes()
    fresh_slot(base)
    cad = cadence(base)
    ef.unlink()
    r = cycle(base, clk(D4, "01:03"), timeout=600, direct=True)
    check("no_enable_file_fails_before_slot", r["rc"] != 0 and r["code"] == "V342_PUBLICATION_NOT_ENABLED" and not r["puts"], (r["rc"], r["code"]))
    check("no_enable_file_slot_not_spent", cadence(base) == cad, cadence(base))
    ef.write_bytes(keep)
    lp = base / "V342State" / "put-ledger.json"
    lk = lp.read_bytes()
    lp.unlink()
    r = cycle(base, clk(D4, "01:03"), timeout=600, direct=True)
    check("missing_ledger_fails_closed", r["rc"] != 0 and r["code"] == "V342_PUT_LEDGER_UNAVAILABLE" and not r["puts"], (r["rc"], r["code"]))
    lp.write_bytes(b"{not json")
    r = cycle(base, clk(D4, "01:03"), timeout=600, direct=True)
    check("corrupt_ledger_fails_closed", r["rc"] != 0 and r["code"] == "V342_PUT_LEDGER_UNAVAILABLE" and not r["puts"], (r["rc"], r["code"]))
    lp.write_bytes(lk)
    # wrapper Contain: file removed + task disabled + readback, then Verify -ExpectContained
    c = wrapper("Contain", base, T, pkg=False)
    check("contain_pass", c["rc"] == 0 and "CONTAIN PASS enable_file=absent task=disabled" in c["text"], c["text"][-200:])
    v = wrapper("Verify", base, T, pkg=False, extra=["-ExpectContained"])
    check("verify_expect_contained_pass", v["rc"] == 0 and "mode=contained" in v["text"], v["text"][-300:])
    v2 = wrapper("Verify", base, T, pkg=False)
    check("verify_active_fails_when_contained", v2["rc"] != 0)
    r = cycle(base, clk(D4, "01:03"), timeout=600, direct=True)
    check("contained_cycle_zero_puts", not r["puts"] and r["rc"] != 0, (r["rc"], r["code"]))
    # resume = a plain reinstall (enable file is only ever written by the installer); proven in c05/c21
    # Contain also disables the collector task (Do-Contain, by design); put both back to the install record's enabled state so c18 Verify compares like with like
    ps_text(X["sb"], "Enable-ScheduledTask -TaskName '%s' | Out-Null; if(Get-ScheduledTask -TaskName '%s-collect' -ErrorAction SilentlyContinue){ Enable-ScheduledTask -TaskName '%s-collect' | Out-Null }" % (T, T, T), "en2.ps1")
    ef.write_bytes(keep)


@case
def c17_cap_reached_zero_puts():
    base, kv = X["base"], X["kv"]
    D5 = X["D"][5]
    lp = base / "V342State" / "put-ledger.json"
    lp.write_text(json.dumps({"cap": LEDGER_V345_CAP, "schema": "V342_UTC_DAY_PUT_LEDGER_V1", "used": LEDGER_V345_CAP, "utc_day": D5.isoformat()}, sort_keys=True, separators=(",", ":")), encoding="ascii")
    reseed()
    before = pointer_run(kv)
    fresh_slot(base)
    r = cycle(base, clk(D5, "09:02"), direct=True)
    check("cap_reached_cycle_fails_closed", r["rc"] != 0 and r["status"] == "FAILED", (r["rc"], r["status"], r["code"], r["outcome"], r["out"][-200:]))
    check("cap_reached_zero_puts", not r["puts"] and pointer_run(kv) == before, len(r["puts"]))
    check("cap_reached_ledger_not_over", ledger(base)["used"] == LEDGER_V345_CAP)


@case
def c18_write_audit_midpoint():
    audit("mid")
    v = wrapper("Verify", X["base"], X["T"], pkg=False)
    check("verify_green_after_install_and_cycles", v["rc"] == 0, v["text"][-300:])


def audit(tag):
    S = X["sb"].root
    allowed = [r"^main/V213Runtime/.*", r"^main/V342State/[^/]+$", r"^main/V342\.(previous|unconfirmed|stage)\.[0-9a-f]{32}/.*",
               r"^main/V342(Src|Accept)\..*", r"^bk/.*", r"^tmp/.*", r"^lad/.*", r"^appdata/.*", r"^home/.*"]
    now = set()
    for sub in ("main", "bk", "tmp", "lad", "appdata", "home"):
        now |= {sub + "/" + p for p in tree_paths(S / sub)}
    created = sorted(now - X["listing_before"])
    bad = [p for p in created if not any(re.match(a, p) for a in allowed)]
    check("audit_%s_all_created_files_in_declared_dirs" % tag, not bad, bad[:5])
    check("audit_%s_clone_unchanged" % tag, tree_hashes(X["clone"]) == X["clone_before"])
    check("audit_%s_package_dir_unchanged" % tag, {p.name: sha_file(p) for p in X["zip"].parent.glob(X["zip"].stem + ".*")} == X["pkgdir_before"])
    real_after = real_digest()
    check("audit_%s_real_tasks_and_live_runtime_untouched" % tag, real_after == X["real_before"], real_after)
    # R3 item 7: no task OUTSIDE the harness prefix may be created (the first v3.4.5 L1 run registered the real collector task name)
    stray = sorted(set(real_task_names()) - set(X["real_tasks"]))
    check("audit_%s_no_task_outside_harness_prefix_created" % tag, not stray, stray)
    # directories that production code may write inside the runtime: report them (informational in the evidence)
    R = S / "main/V213Runtime"
    if tag == "mid":
        X["runtime_data_dirs"] = sorted({p.split("/")[1] for p in tree_paths(R) if p.startswith("data/") and p.count("/") >= 2})
    X["lad_files"] = len(tree_paths(S / "lad")) + len(tree_paths(S / "appdata")) + len(tree_paths(S / "home"))
    X["runtime_cloud_dirs"] = sorted({p.split("/")[1] for p in tree_paths(R) if p.startswith("cloud/") and p.count("/") >= 2 and p.split("/")[1] in (".wrangler", "logs")})


@case
def c19_static_flag_gate():
    R = X["base"] / "V213Runtime"
    policy = json.loads((HERE / "flag-policy.json").read_text(encoding="utf-8"))
    cls = policy["classes"]
    chain_py = set()
    todo = ["v342_cycle", "sec_core_b32", "sec_core_b33", "v342_sec_universe", "v342_sec_seal"]
    S = R / "scripts"
    while todo:
        m = todo.pop()
        if m in chain_py or not (S / (m + ".py")).exists():
            continue
        chain_py.add(m)
        for g in re.findall(r"^\s*(?:import|from)\s+([A-Za-z0-9_]+)", (S / (m + ".py")).read_text(encoding="utf-8"), re.M):
            todo.append(g)
    names = {}
    for m in sorted(chain_py):
        t = (S / (m + ".py")).read_text(encoding="utf-8")
        for n in re.findall(r"os\.(?:environ\.get|getenv)\(\s*[\"']([A-Za-z0-9_]+)", t) + re.findall(r"os\.environ\[\s*[\"']([A-Za-z0-9_]+)", t):
            names.setdefault(n, set()).add(m + ".py")
    for f in ("run_v342_scheduled_publication.ps1", "run_v342_sec_refresh.ps1", "run_production_sealed_refresh.ps1"):
        t = (S / f).read_text(encoding="utf-8")
        for n in re.findall(r"\$env:([A-Za-z0-9_]+)", t) + re.findall(r"GetEnvironmentVariable\('([A-Za-z0-9_]+)'", t):
            names.setdefault(n, set()).add(f)
    t = (R / "scripts/v342_guard/sitecustomize.py").read_text(encoding="utf-8")
    for n in re.findall(r"os\.environ\.get\(\"([A-Za-z0-9_]+)", t):
        names.setdefault(n, set()).add("sitecustomize.py")
    unknown = sorted(n for n in names if n not in policy["names"])
    check("flag_gate_every_env_name_classified", not unknown, unknown)
    stale = sorted(n for n, v in policy["names"].items() if n not in names and v.get("required_in_scan"))
    check("flag_gate_policy_not_stale", not stale, stale)
    # control-flow classes must be tested both ways by a case in this run
    both = {"V342_CLOCK_UTC": ("c06_first_cycle_from_empty_data", "c27_scheduler_unset_clock"),
            "B37_OFFLINE_NO_NETWORK": ("c05c_offline_flag_cold_cache_fails_closed", "c06_first_cycle_from_empty_data")}
    ran = {x["name"] for x in RESULTS}
    for n, v in policy["names"].items():
        if v["class"] in ("control_flow_seam", "tighten_only"):
            check("flag_gate_%s_tested_both_ways" % n, n in both and all(c in ran or c == "c27_scheduler_unset_clock" for c in both[n]), both.get(n))
    # no control-flow flag may be set in the installed config (cloud/.env, cadence json)
    envtxt = (R / "cloud/.env").read_text(encoding="utf-8")
    keys = re.findall(r"^([A-Z0-9_]+)=", envtxt, re.M)
    check("flag_gate_installed_env_only_kv_keys", sorted(keys) == ["CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_API_BASE_URL", "CLOUDFLARE_API_TOKEN"], keys)
    cad = json.loads((R / "config/v342-publication-cadence.json").read_text(encoding="utf-8"))
    flagish = {k: v for k, v in cad.items() if isinstance(v, bool)}
    check("flag_gate_cadence_flags_pinned", flagish == policy["cadence_bool_flags"], flagish)
    X["flag_names"] = len(names)


@case
def c20_rollback_byte_exact_and_kv_restore():
    base, T, kv = X["base"], X["T"], X["kv"]
    lb = ledger_bytes(base)
    ledger_pre = ledger(base)
    check("rollback_precondition_ledger_is_cap_600", ledger_pre is not None and ledger_pre["cap"] == LEDGER_V345_CAP, ledger_pre)
    r = wrapper("Rollback", base, T, bk=X["bk1"], pkg=False)
    check("rollback_rc0", r["rc"] == 0 and "ROLLBACK PASS runtime=restored_byte_exact" in r["text"], r["text"][-300:])
    check("rollback_runtime_byte_exact", tree_hashes(base / "V213Runtime") == X["pre_runtime"])
    post = tasks_dump(X["sbx_tasks"])
    pre = X["pre_tasks"]
    check("rollback_task_xml_and_states_byte_exact", all(post[n]["exists"] == pre[n]["exists"] and post[n]["state"] == pre[n]["state"] and post[n]["xml"] == pre[n]["xml"] for n in pre),
          {n: (post[n]["state"], pre[n]["state"], post[n].get("xml") == pre[n].get("xml")) for n in pre})
    check("rollback_old_writers_reenabled_as_they_were", all(post[n]["state"] == pre[n]["state"] for n in X["legacy"][T] + X["pkglegacy"][T]))
    check("rollback_enable_file_absent", not (base / "V342State" / "publication-enabled.json").exists())
    check("p0_3_rollback_removed_all_V342_dot_children", not [p.name for p in base.iterdir() if p.name.startswith("V342.")], [p.name for p in base.iterdir()])
    check("p0_3_rollback_state_dir_is_ledger_plus_backup_only_by_design", state_dir_names_ok(base), sorted(p.name for p in (base / "V342State").iterdir()))
    check("rollback_pass_line_reports_enable_file_absent", "ROLLBACK PASS" in r["text"] and "enable_file=absent" in r["text"], r["text"][-300:])
    dg_ok, dg_doc = downgraded_ledger_ok(base, ledger_pre)
    check("rollback_ledger_downgraded_readable_by_v344_not_reset", dg_ok, dg_doc)
    bak = base / "V342State" / ("put-ledger.json.cap-600.%s.bak" % ledger_pre["utc_day"])
    check("rollback_cap600_ledger_kept_as_day_named_bak", bak.exists() and bak.read_bytes() == lb)
    check("rollback_cadence_state_readable_by_v344", v344_cadence_reads(base), cadence(base))
    check("rollback_text_reports_state_downgrade", "ledger_DOWNGRADED" in r["text"], r["text"][-300:])
    X["ledger_after_rollback_doc"] = dg_doc
    # KV restore of the captured pre-cutover keys (direct API, <=16 PUTs, byte compare by GET)
    kv.clear()
    rr = run([sys.executable, "-I", "-B", str(X["clone"] / "tools/golive/kv_snapshot.py"), "restore", "--dir", str(X["snap0"]), "--base-url", kv.base,
              "--account-id", DUMMY_ACCOUNT], X["sb"].env({"CLOUDFLARE_API_TOKEN": DUMMY_TOKEN}), 120)
    OUTPUTS.append(rr)
    puts = [e for e in kv.log() if e["method"] == "PUT"]
    check("kv_restore_rc0_byte_equal", rr["rc"] == 0 and "BYTE_EQUAL" in rr["out"], rr["err"][:200])
    check("kv_restore_at_most_16_puts", 0 < len(puts) <= 16, len(puts))
    check("kv_restore_pointer_last", puts and puts[-1]["key"] == "snapshot:current")
    vr = run([sys.executable, "-I", "-B", str(X["clone"] / "tools/golive/kv_snapshot.py"), "verify", "--dir", str(X["snap0"]), "--base-url", kv.base,
              "--account-id", DUMMY_ACCOUNT], X["sb"].env({"CLOUDFLARE_API_TOKEN": DUMMY_TOKEN}), 120)
    OUTPUTS.append(vr)
    check("kv_verify_matches_pre_cutover", vr["rc"] == 0 and '"mismatched": 0' in vr["out"])
    check("pointer_back_to_prior_run", pointer_run(kv) == X["prior_run"])
    bad = run([sys.executable, "-I", "-B", str(X["clone"] / "tools/golive/kv_snapshot.py"), "verify", "--dir", str(X["snap0"]), "--base-url", kv.base,
               "--account-id", DUMMY_ACCOUNT], X["sb"].env({"CLOUDFLARE_API_TOKEN": "wrong-token"}), 60)
    check("kv_snapshot_refuses_bad_credential", bad["rc"] != 0 and "HTTP_401" in bad["err"], bad["err"][:100])


@case
def c21_reinstall_after_rollback_keeps_ledger():
    base, T = X["base"], X["T"]
    dg = X.get("ledger_after_rollback_doc")
    day = X["D"][5]
    bk = X["sb"].root / "bk" / "b3"
    r = wrapper("Install", base, T, bk=bk, env_extra={"V342_CLOCK_UTC": clk(day, "12:00")})
    check("reinstall_rc0_verify_pass", r["rc"] == 0 and "VERIFY PASS" in r["text"], r["text"][-300:])
    lg = ledger(base)
    check("reinstall_ledger_migrated_to_600_not_reset", lg is not None and dg is not None and lg["cap"] == LEDGER_V345_CAP
          and lg["utc_day"] == dg["utc_day"] and lg["used"] == dg["used"], (lg, dg))
    check("reinstall_state_dir_names_ok", state_dir_names_ok(base, installed=True), sorted(p.name for p in (base / "V342State").iterdir()))


@case
def c22_uninstall_leaves_nothing():
    base, T = X["base"], X["T"]
    lb = ledger_bytes(base)
    r = wrapper("Uninstall", base, T, pkg=False)
    check("uninstall_rc0", r["rc"] == 0 and "UNINSTALL PASS" in r["text"], r["text"][-300:])
    kids = sorted(p.name for p in base.iterdir())
    # R3 item 6: the SEC companyfacts cache (InstallRoot\Cache, R1-F5, multi-GB, outside the runtime root) is DATA like V342State: Uninstall keeps it
    check("uninstall_only_v342state_and_cache_remain", kids == ["Cache", "V342State"], kids)
    st = sorted(p.name for p in (base / "V342State").iterdir())
    check("uninstall_state_is_ledger_plus_backup_only", state_dir_names_ok(base) and "put-ledger.json" in st, st)
    check("uninstall_ledger_bytes_kept", ledger_bytes(base) == lb)
    tk = tasks_dump([T] + X["legacy"][T] + X["pkglegacy"][T])
    check("uninstall_new_task_gone", not tk[T]["exists"])
    check("uninstall_old_writers_stay_disabled", all(tk[n]["state"] == "Disabled" for n in X["legacy"][T]))
    audit("end")


def mk_world(tag):
    """A separate install world: old runtime + five sandbox tasks (sealed, watchdog, freerelay, v21m enabled; v21e disabled)."""
    rid, S = X["rid"], X["sb"].root
    base = S / ("w-" + tag)
    make_old_runtime(base / "V213Runtime")
    T = "IIHarness-%s-%s-sealed" % (rid, tag)
    leg = ["IIHarness-%s-%s-watchdog" % (rid, tag), "IIHarness-%s-%s-freerelay" % (rid, tag)]
    pk = ["IIHarness-%s-%s-v21m" % (rid, tag), "IIHarness-%s-%s-v21e" % (rid, tag)]
    X["legacy"][T], X["pkglegacy"][T] = leg, pk
    tf = "IIHarness-%s-%s-taifex" % (rid, tag)                       # stands in for InvestorIntelligence-TaifexOptionsEod (R08-P2-5)
    X.setdefault("swapguard", {})[T] = tf
    create_tasks({T: True, leg[0]: True, leg[1]: True, pk[0]: True, pk[1]: False, tf: True}, T)
    names = [T] + leg + pk + [tf]
    X.setdefault("world_names", []).extend(names)
    return {"base": base, "T": T, "legacy": leg, "pk": pk, "names": names}


def states_equal(a, b, names):
    return all(a[n]["exists"] == b[n]["exists"] and (a[n].get("state") == "Disabled") == (b[n].get("state") == "Disabled") and a[n].get("xml") == b[n].get("xml") for n in names)


def kv_puts():
    return [e for e in X["kv"].log() if e["method"] == "PUT"]


def children(base):
    return sorted(p.name for p in base.iterdir())


@case
def c30_p0_1_quiesce_install_rollback_restores_old_writers():
    w = mk_world("q1")
    base, T, names = w["base"], w["T"], w["names"]
    pre = tasks_dump(names)
    pre_rt = tree_hashes(base / "V213Runtime")
    X["kv"].clear()
    bk = X["sb"].root / "bk" / "q1"
    r = wrapper("Quiesce", base, T, bk=bk, pkg=False, worker=False)
    check("quiesce_pass", r["rc"] == 0 and "QUIESCE PASS" in r["text"], r["text"][-300:])
    post = tasks_dump(names)
    check("quiesce_disabled_watchdog_freerelay_and_sealed", all(post[n]["state"] == "Disabled" for n in [T] + w["legacy"]), {n: post[n]["state"] for n in names})
    check("quiesce_left_v21_tasks_alone", all(post[n]["state"] == pre[n]["state"] for n in w["pk"]))
    check("quiesce_snapshot_complete", (bk / "quiesce" / "QUIESCE-COMPLETE.json").exists() and (bk / "quiesce" / "pre" / "tasks.json").exists())
    r2 = wrapper("Quiesce", base, T, bk=bk, pkg=False, worker=False)
    check("quiesce_rerun_only_rechecks_processes", r2["rc"] == 0 and "QUIESCE PASS" in r2["text"])
    # drift between Quiesce and Install is refused before any mutation
    ps_text(X["sb"], "Enable-ScheduledTask -TaskName '%s' | Out-Null" % w["legacy"][1], "drift.ps1")
    r = wrapper("Install", base, T, bk=bk)
    check("drift_install_refused_before_mutation", r["rc"] != 0 and "V342W_QUIESCE_DRIFT" in r["text"] and tree_hashes(base / "V213Runtime") == pre_rt
          and not (bk / "BACKUP-COMPLETE.json").exists() and not (base / "V342State").exists(), r["text"][-200:])
    ps_text(X["sb"], "Disable-ScheduledTask -TaskName '%s' | Out-Null" % w["legacy"][1], "undrift.ps1")
    r = wrapper("Install", base, T, bk=bk)
    check("install_after_quiesce_pass", r["rc"] == 0 and "VERIFY PASS" in r["text"], r["text"][-300:])
    rows = json.loads((bk / "tasks.json").read_text(encoding="utf-8"))
    rows = {x["name"]: x for x in rows}
    check("backup_records_PRE_quiesce_enabled_states", all(rows[n]["enabled"] for n in [T] + w["legacy"]), {n: rows[n]["enabled"] for n in [T] + w["legacy"]})
    r = wrapper("Rollback", base, T, bk=bk, pkg=False, worker=False)
    check("rollback_rc0", r["rc"] == 0 and "ROLLBACK PASS" in r["text"], r["text"][-300:])
    after = tasks_dump(names)
    check("p0_1_all_pre_quiesce_task_xml_and_states_back", states_equal(pre, after, names), {n: after[n]["state"] for n in names})
    check("p0_1_old_writers_enabled_again", all(after[n]["state"] != "Disabled" for n in [T] + w["legacy"]))
    check("rollback_runtime_byte_exact", tree_hashes(base / "V213Runtime") == pre_rt)
    check("rollback_no_V342_dot_children", not [c for c in children(base) if c.startswith("V342.")], children(base))
    r = wrapper("Rollback", base, T, bk=bk, pkg=False, worker=False)
    after2 = tasks_dump(names)
    check("rollback_idempotent", r["rc"] == 0 and states_equal(after, after2, names) and tree_hashes(base / "V213Runtime") == pre_rt)
    check("quiesce_flow_zero_kv_puts", not kv_puts(), len(kv_puts()))


@case
def c31_p0_1_quiesce_refusals_and_quiesce_only_rollback():
    w = mk_world("q2")
    base, T, names = w["base"], w["T"], w["names"]
    long = "$a=New-ScheduledTaskAction -Execute 'ping.exe' -Argument '-n 90 127.0.0.1'\n$p=New-ScheduledTaskPrincipal -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive\n"
    for n in (T, w["legacy"][1]):
        long += "Register-ScheduledTask -TaskName '%s' -Action $a -Principal $p -Force | Out-Null\n" % n
    ps_text(X["sb"], long, "long.ps1")
    pre = tasks_dump(names)
    pre_rt = tree_hashes(base / "V213Runtime")
    X["kv"].clear()

    def wait_state(n, want, secs=30):
        for _ in range(secs):
            q = ps_text(X["sb"], "[Console]::Out.Write([string](Get-ScheduledTask -TaskName '%s').State)" % n, "ws.ps1")
            if q["out"].strip() == want:
                return True
            time.sleep(1)
        return False
    ps_text(X["sb"], "Start-ScheduledTask -TaskName '%s'" % T, "s1.ps1")
    check("sealed_task_running", wait_state(T, "Running"))
    bk = X["sb"].root / "bk" / "q2"
    r = wrapper("Quiesce", base, T, bk=bk, pkg=False, worker=False)
    check("quiesce_refused_while_sealed_writer_running", r["rc"] != 0 and "V342W_QUIESCE_WRITER_RUNNING" in r["text"] and not bk.exists(), r["text"][-200:])
    ps_text(X["sb"], "Stop-ScheduledTask -TaskName '%s'" % T, "s2.ps1")
    check("sealed_task_stopped", wait_state(T, "Ready"))
    ps_text(X["sb"], "Start-ScheduledTask -TaskName '%s'" % w["legacy"][1], "s3.ps1")
    check("freerelay_running", wait_state(w["legacy"][1], "Running"))
    r = wrapper("Quiesce", base, T, bk=bk, pkg=False, worker=False)
    check("quiesce_stops_a_running_legacy_task", r["rc"] == 0 and "QUIESCE PASS" in r["text"], r["text"][-300:])
    st = tasks_dump(names)
    check("legacy_stopped_and_disabled", st[w["legacy"][1]]["state"] == "Disabled")
    r = wrapper("Rollback", base, T, bk=bk, pkg=False, worker=False)
    check("quiesce_only_rollback_pass", r["rc"] == 0 and "ROLLBACK PASS quiesce_only" in r["text"], r["text"][-300:])
    after = tasks_dump(names)
    check("p0_1_quiesce_only_rollback_restores_pre_quiesce_xml_and_states", states_equal(pre, after, names), {n: after[n]["state"] for n in names})
    check("quiesce_only_rollback_touches_nothing_else", tree_hashes(base / "V213Runtime") == pre_rt and children(base) == ["V213Runtime"], children(base))
    ps_text(X["sb"], "Stop-ScheduledTask -TaskName '%s' -ErrorAction SilentlyContinue" % w["legacy"][1], "s4.ps1")
    check("quiesce_only_zero_kv_puts", not kv_puts())


@case
def c32_p0_2_p0_3_reinstall_failure_and_uninstall_keep_data():
    w = mk_world("q3")
    base, T, names = w["base"], w["T"], w["names"]
    (base / "UserData" / "config").mkdir(parents=True)
    (base / "UserData" / "config" / "synthetic.json").write_text('{"synthetic":true}', encoding="utf-8")
    (base / "Other" / "deep").mkdir(parents=True)
    (base / "Other" / "deep" / "keep.txt").write_bytes(b"\x00\x01keep\r\n")
    seeded = {"UserData": tree_hashes(base / "UserData"), "Other": tree_hashes(base / "Other")}
    bk1 = X["sb"].root / "bk" / "q3a"
    r = wrapper("Install", base, T, bk=bk1)
    check("first_install_pass", r["rc"] == 0 and "VERIFY PASS" in r["text"], r["text"][-300:])
    if r["rc"] != 0:
        raise RuntimeError("install failed")
    enable_before = (base / "V342State" / "publication-enabled.json").read_bytes()
    rt_before = tree_hashes(base / "V213Runtime")
    task_before = tasks_dump([T])[T]
    kids_before = children(base)
    bk2 = X["sb"].root / "bk" / "q3b"
    r = wrapper("Install", base, T, bk=bk2, logon="S4U")          # fails: S4U without elevation, AFTER the swap
    check("failed_reinstall_over_active_install_rolls_back", r["rc"] != 0 and "INSTALL FAILED" in r["text"] and "ROLLBACK PASS" in r["text"], r["text"][-300:])
    check("p0_3_enable_file_restored_byte_exact", (base / "V342State" / "publication-enabled.json").exists() and (base / "V342State" / "publication-enabled.json").read_bytes() == enable_before)
    t2 = tasks_dump([T])[T]
    check("p0_3_v342_task_back_in_prior_state", t2["xml"] == task_before["xml"] and (t2["state"] == "Disabled") == (task_before["state"] == "Disabled"))
    check("p0_3_runtime_byte_exact", tree_hashes(base / "V213Runtime") == rt_before)
    check("p0_3_no_new_V342_dot_children", children(base) == kids_before, (children(base), kids_before))
    v = wrapper("Verify", base, T, pkg=True)
    check("p0_3_verify_green_after_failed_reinstall", v["rc"] == 0 and "VERIFY PASS" in v["text"], v["text"][-300:])
    ledger_b = ledger_bytes(base)
    u = wrapper("Uninstall", base, T, pkg=False)
    check("uninstall_pass", u["rc"] == 0 and "UNINSTALL PASS" in u["text"], u["text"][-300:])
    check("p0_2_userdata_byte_unchanged", tree_hashes(base / "UserData") == seeded["UserData"])
    check("p0_2_other_sibling_byte_unchanged", tree_hashes(base / "Other") == seeded["Other"])
    check("p0_2_only_expected_children_remain", children(base) == ["Cache", "Other", "UserData", "V342State"], children(base))
    check("uninstall_removed_runtime_task_and_V342_children", not (base / "V213Runtime").exists() and not tasks_dump([T])[T]["exists"])
    check("uninstall_ledger_untouched_enable_file_gone", ledger_bytes(base) == ledger_b and not (base / "V342State" / "publication-enabled.json").exists())
    check("uninstall_state_dir_ledger_plus_backup_only", state_dir_names_ok(base), sorted(p.name for p in (base / "V342State").iterdir()))


@case
def c34_n1_init_migrates_then_install_fails_auto_rollback_downgrades():
    """R2-N1: a v3.4.4 ledger (cap 240, used 7) exists, Install runs `init` (migrates to cap 600), then the installer fails (S4U without
    elevation, after init), the automatic rollback runs Invoke-RollbackStateDowngrade and the frozen f6463c5 loader accepts the result."""
    w = mk_world("q4n1")
    base, T, names = w["base"], w["T"], w["names"]
    today = dt.datetime.now(dt.timezone.utc).date().isoformat()
    sd = base / "V342State"
    sd.mkdir(parents=True)
    legacy_doc = {"cap": LEDGER_V344_CAP, "schema": "V342_UTC_DAY_PUT_LEDGER_V1", "used": 7, "utc_day": today}
    (sd / "put-ledger.json").write_text(json.dumps(legacy_doc, sort_keys=True, separators=(",", ":")), encoding="ascii")
    ok0, _ = v344_ledger_reads(base)
    check("n1_precondition_v344_ledger_readable", ok0)
    pre_rt = tree_hashes(base / "V213Runtime")
    pre = tasks_dump(names)
    bk = X["sb"].root / "bk" / "q4n1"
    r = wrapper("Install", base, T, bk=bk, logon="S4U")          # fails after init: S4U without elevation
    check("n1_install_fails_and_auto_rolls_back", r["rc"] != 0 and "INSTALL FAILED" in r["text"] and "ROLLBACK PASS" in r["text"], r["text"][-300:])
    check("n1_auto_rollback_reports_downgrade", "ledger_DOWNGRADED" in r["text"] or "ledger_ALREADY_LEGACY" in r["text"], r["text"][-300:])
    ok1, doc1 = v344_ledger_reads(base)
    check("n1_f6463c5_loader_accepts_ledger_after_auto_rollback", ok1 and doc1["cap"] == LEDGER_V344_CAP and doc1["used"] == 7 and doc1["utc_day"] == today, doc1)
    check("n1_state_dir_names_ok", state_dir_names_ok(base), sorted(p.name for p in sd.iterdir()))
    check("n1_cadence_state_readable_by_v344", v344_cadence_reads(base), cadence(base))
    check("n1_runtime_byte_exact", tree_hashes(base / "V213Runtime") == pre_rt)
    check("n1_tasks_back_in_prior_state", states_equal(pre, tasks_dump(names), names))
    check("n1_no_enable_file", not (sd / "publication-enabled.json").exists())


@case
def c33_p0_1_abort_after_quiesce_with_failed_install():
    w = mk_world("q4")
    base, T, names = w["base"], w["T"], w["names"]
    pre = tasks_dump(names)
    pre_rt = tree_hashes(base / "V213Runtime")
    X["kv"].clear()
    bk = X["sb"].root / "bk" / "q4"
    r = wrapper("Quiesce", base, T, bk=bk, pkg=False, worker=False)
    check("quiesce_pass", r["rc"] == 0, r["text"][-200:])
    r = wrapper("Install", base, T, bk=bk, logon="S4U")
    check("failed_install_after_quiesce_auto_rolled_back", r["rc"] != 0 and "ROLLBACK PASS" in r["text"], r["text"][-300:])
    after = tasks_dump(names)
    check("p0_1_auto_rollback_returns_pre_quiesce_states", states_equal(pre, after, names), {n: after[n]["state"] for n in names})
    check("auto_rollback_runtime_exact_no_V342_children", tree_hashes(base / "V213Runtime") == pre_rt and not [c for c in children(base) if c.startswith("V342.")], children(base))
    r = wrapper("Rollback", base, T, bk=bk, pkg=False, worker=False)
    check("explicit_rollback_after_auto_rollback_is_idempotent", r["rc"] == 0 and states_equal(pre, tasks_dump(names), names))
    check("abort_path_zero_kv_puts", not kv_puts())



def long_task_script(names_args):
    """Register long-running fake tasks whose command line names a path under the OLD runtime (a process 'under the old runtime')."""
    txt = "$p=New-ScheduledTaskPrincipal -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive\n"
    for n, arg in names_args:
        txt += "$a=New-ScheduledTaskAction -Execute 'powershell.exe' -Argument '%s'\nRegister-ScheduledTask -TaskName '%s' -Action $a -Principal $p -Force | Out-Null\n" % (arg, n)
    return txt


def wait_task_state(n, want, secs=40):
    for _ in range(secs):
        q = ps_text(X["sb"], "[Console]::Out.Write([string](Get-ScheduledTask -TaskName '%s').State)" % n, "wts.ps1")
        if q["out"].strip() == want:
            return True
        time.sleep(1)
    return False


@case
def c34_r06_n1_rollback_with_process_under_old_runtime_changes_nothing():
    w = mk_world("n1")
    base, T, names = w["base"], w["T"], w["names"]
    rtp = str(base / "V213Runtime")
    fr = w["legacy"][1]
    ps_text(X["sb"], long_task_script([(fr, "-NoProfile -NonInteractive -Command Start-Sleep 400 # %s\\scripts\\v213_free_relay_watchdog.ps1" % rtp)]), "n1mk.ps1")
    pre = tasks_dump(names)
    pre_rt = tree_hashes(base / "V213Runtime")
    X["kv"].clear()
    bk = X["sb"].root / "bk" / "n1"
    check("n1_quiesce_pass", wrapper("Quiesce", base, T, bk=bk, pkg=False, worker=False)["rc"] == 0)
    r = wrapper("Install", base, T, bk=bk, logon="S4U")
    check("n1_failed_install_auto_rolled_back", r["rc"] != 0 and "ROLLBACK PASS" in r["text"], r["text"][-300:])
    check("n1_old_writers_back_after_auto_rollback", states_equal(pre, tasks_dump(names), names))
    ps_text(X["sb"], "Start-ScheduledTask -TaskName '%s'" % fr, "n1s.ps1")
    check("n1_bridge_process_running_under_old_runtime", wait_task_state(fr, "Running"))
    before = tasks_dump(names)
    c = wrapper("Contain", base, T, pkg=False, worker=False)
    check("p1_b_standalone_contain_leaves_the_old_writer_alone", c["rc"] == 0 and "left_untouched_not_the_v342_task" in c["text"], c["text"][-200:])
    r = wrapper("Rollback", base, T, bk=bk, pkg=False, worker=False)
    check("p1_a_rollback_refused_while_process_runs", r["rc"] != 0 and "V342W_RUNTIME_PROCESS_ACTIVE" in r["text"], r["text"][-200:])
    after = tasks_dump(names)
    check("p1_a_refusal_changed_no_task_state", states_equal(before, after, names) and all(after[n]["state"] != "Disabled" for n in [T] + w["legacy"]))
    check("p1_a_refusal_left_runtime_untouched", tree_hashes(base / "V213Runtime") == pre_rt)
    ps_text(X["sb"], "Stop-ScheduledTask -TaskName '%s'" % fr, "n1x.ps1")
    check("n1_bridge_stopped", wait_task_state(fr, "Ready"))
    r = wrapper("Rollback", base, T, bk=bk, pkg=False, worker=False)
    check("n1_rollback_passes_after_stopping_it", r["rc"] == 0 and "ROLLBACK PASS" in r["text"], r["text"][-200:])
    check("n1_all_pre_quiesce_states_and_runtime_back", states_equal(pre, tasks_dump(names), names) and tree_hashes(base / "V213Runtime") == pre_rt)
    check("n1_zero_kv_puts", not kv_puts())


@case
def c35_r06_n2_rollback_then_uninstall_is_refused():
    w = mk_world("n2")
    base, T, names = w["base"], w["T"], w["names"]
    pre = tasks_dump(names)
    pre_rt = tree_hashes(base / "V213Runtime")
    bk = X["sb"].root / "bk" / "n2"
    check("n2_quiesce_pass", wrapper("Quiesce", base, T, bk=bk, pkg=False, worker=False)["rc"] == 0)
    r = wrapper("Install", base, T, bk=bk)
    check("n2_install_pass", r["rc"] == 0 and "VERIFY PASS" in r["text"], r["text"][-200:])
    check("n2_rollback_pass", wrapper("Rollback", base, T, bk=bk, pkg=False, worker=False)["rc"] == 0)
    mid = tasks_dump(names)
    u = wrapper("Uninstall", base, T, pkg=False, worker=False)
    check("p1_c_uninstall_after_rollback_refused", u["rc"] != 0 and "V342W_UNINSTALL_NOT_V342" in u["text"], u["text"][-200:])
    after = tasks_dump(names)
    check("p1_c_old_runtime_and_old_writers_intact", tree_hashes(base / "V213Runtime") == pre_rt and states_equal(pre, after, names) and states_equal(mid, after, names))
    u2 = wrapper("Uninstall", X["base"], X["T"], pkg=False, worker=False)       # a base/task that was never installed: also refused
    check("p1_c_uninstall_of_a_never_installed_task_refused", u2["rc"] != 0, u2["text"][-200:])


@case
def c36_r06_n4_refused_quiesce_then_abort_path_keeps_old_writer():
    w = mk_world("n4")
    base, T, names = w["base"], w["T"], w["names"]
    rtp = str(base / "V213Runtime")
    ps_text(X["sb"], long_task_script([(T, "-NoProfile -NonInteractive -Command Start-Sleep 300 # %s\\scripts\\old_runner.ps1" % rtp)]), "n4mk.ps1")
    pre = tasks_dump(names)
    ps_text(X["sb"], "Start-ScheduledTask -TaskName '%s'" % T, "n4s.ps1")
    check("n4_old_writer_running", wait_task_state(T, "Running"))
    bk = X["sb"].root / "bk" / "n4"
    r = wrapper("Quiesce", base, T, bk=bk, pkg=False, worker=False)
    check("n4_quiesce_refused", r["rc"] != 0 and "V342W_QUIESCE_WRITER_RUNNING" in r["text"] and not bk.exists(), r["text"][-200:])
    c = wrapper("Contain", base, T, pkg=False, worker=False)
    check("p1_b_runbook3_contain_after_refused_quiesce_leaves_old_writer_enabled", c["rc"] == 0 and "left_untouched_not_the_v342_task" in c["text"], c["text"][-200:])
    check("p1_b_old_writer_still_enabled", tasks_dump([T])[T]["state"] != "Disabled")
    r = wrapper("Rollback", base, T, bk=bk, pkg=False, worker=False)
    check("n4_rollback_without_backup_fails_closed_and_changes_nothing", r["rc"] != 0 and "V342W_BACKUP_INCOMPLETE" in r["text"] and states_equal(pre, tasks_dump(names), names))
    ps_text(X["sb"], "Stop-ScheduledTask -TaskName '%s'" % T, "n4x.ps1")
    # P2-C: Quiesce interrupted after the pre snapshot: Rollback falls back to the hashed pre snapshot
    wait_task_state(T, "Ready")
    bk2 = X["sb"].root / "bk" / "n4b"
    check("n4_quiesce_ok", wrapper("Quiesce", base, T, bk=bk2, pkg=False, worker=False)["rc"] == 0)
    (bk2 / "quiesce" / "QUIESCE-COMPLETE.json").unlink()
    shutil.rmtree(bk2 / "quiesce" / "post")
    r = wrapper("Rollback", base, T, bk=bk2, pkg=False, worker=False)
    check("p2_c_rollback_falls_back_to_pre_snapshot", r["rc"] == 0 and "quiesce_only" in r["text"] and states_equal(pre, tasks_dump(names), names), r["text"][-200:])
    check("n4_zero_kv_puts", not kv_puts())


@case
def c37_r06_junction_remove_tree_refused_outside_intact():
    w = mk_world("jn")
    base, T, names = w["base"], w["T"], w["names"]
    bk1 = X["sb"].root / "bk" / "jn"
    r = wrapper("Install", base, T, bk=bk1)
    check("jn_install_pass", r["rc"] == 0, r["text"][-200:])
    outside = X["sb"].root / "outside-keep"
    (outside / "deep").mkdir(parents=True)
    (outside / "deep" / "keep.txt").write_text("keep", encoding="utf-8")
    seeded = tree_hashes(outside)
    prev = base / ("V342.previous." + "ab" * 16)
    (prev / "inner").mkdir(parents=True)
    for j in (prev / "inner" / "link1", prev / "link2"):
        run(["cmd.exe", "/c", "mklink", "/J", str(j), str(outside)], X["sb"].env(), 30)
    check("jn_junctions_created", (prev / "link2").exists() and (prev / "inner" / "link1").exists())
    rt_before = tree_hashes(base / "V213Runtime")
    tk = tasks_dump([T])[T]
    u = wrapper("Uninstall", base, T, pkg=False, worker=False)
    check("p1_e_uninstall_refused_on_nested_junction", u["rc"] != 0 and "V342W_REPARSE_REFUSED" in u["text"], u["text"][-200:])
    check("p1_e_refusal_before_any_change", tree_hashes(base / "V213Runtime") == rt_before and tasks_dump([T])[T]["xml"] == tk["xml"] and (base / "V342State" / "publication-enabled.json").exists())
    check("p1_e_outside_folder_byte_intact", tree_hashes(outside) == seeded)
    rb = wrapper("Rollback", base, T, bk=bk1, pkg=False, worker=False)
    check("p1_e_rollback_also_refuses", rb["rc"] != 0 and "V342W_REPARSE_REFUSED" in rb["text"] and tree_hashes(outside) == seeded, rb["text"][-200:])
    for j in (prev / "inner" / "link1", prev / "link2"):
        run(["cmd.exe", "/c", "rmdir", str(j)], X["sb"].env(), 30)     # removes the link only
    check("jn_outside_still_intact_after_link_removal", tree_hashes(outside) == seeded)
    u = wrapper("Uninstall", base, T, pkg=False, worker=False)
    check("jn_uninstall_passes_once_links_are_gone", u["rc"] == 0 and "UNINSTALL PASS" in u["text"], u["text"][-200:])
    check("jn_outside_intact_at_the_end", tree_hashes(outside) == seeded)


@case
def c38_r06_n3busy_operation_mutex_busy_is_a_failed_run_and_the_slot_stays_unspent():
    # C3g product fix: in v3.4.2 mode a busy production operation mutex is a FAILED run (inner runner exit 75 with a FAILED line, outer script
    # FAILED and exit 1), writes nothing and leaves the slot unspent; released and rerun inside the window it publishes.
    # The mutex name is the production one; it is only held for the length of two failed runs and only while production is idle.
    ok_w, why_w = wait_window_safe(X["sb"], "c38", 330, 900, log=log)
    if not ok_w:
        skip("n3busy_runner_with_mutex_held", why_w)
        return
    running = ps_text(X["sb"], "Get-ScheduledTask | Where-Object { $_.TaskName -like 'Investor*' -and [string]$_.State -eq 'Running' } | ForEach-Object { $_.TaskName }", "run.ps1")["out"].split()
    if running:
        skip("n3busy_runner_with_mutex_held", "a production task is running")
        return
    w = mk_world("n3")
    base, T = w["base"], w["T"]
    X["kv"].start()
    r = wrapper("Install", base, T, bk=X["sb"].root / "bk" / "n3")
    check("n3_install_pass", r["rc"] == 0 and "VERIFY PASS" in r["text"], r["text"][-200:])
    R = base / "V213Runtime"
    day = X["D"][0]
    X["kv"].clear()
    snap_before = tree_hashes(R)
    ledger_before = ledger_bytes(base)
    with HoldMutex() as hm:
        check("n3_mutex_acquired_by_the_harness", hm.owned)
        # the inner runner exactly as the outer script calls it
        rin = ps_file(X["sb"], R / "scripts" / "run_production_sealed_refresh.ps1", ["-V342SecOnly", "-SnapshotRoot", R / "data" / "v342-snapshots"], {"V342_CLOCK_UTC": clk(day, "01:06")}, 300)
        r1 = ps_file(X["sb"], R / "scripts" / "run_v342_scheduled_publication.ps1", ["-RuntimeRoot", R, "-Mode", "Scheduled"], {"V342_CLOCK_UTC": clk(day, "01:06")}, 300)
    OUTPUTS.extend([rin, r1])
    FAILED_LINE = "V342_SCHEDULED_REFRESH_FAILED phase=LOCK code=V342_OPERATION_LOCK_BUSY pointer_state=NOT_ATTEMPTED"
    check("p1_d_inner_runner_busy_exit_75_with_the_FAILED_line", rin["rc"] == 75 and FAILED_LINE in rin["out"] and "SEALED_REFRESH_SKIPPED" not in rin["out"], (rin["rc"], rin["out"][-200:]))
    check("p1_d_outer_script_FAILED_exit_1_and_forwards_the_FAILED_line", r1["rc"] == 1 and "V342_SCHEDULED_PUBLICATION = FAILED" in r1["out"] and FAILED_LINE in r1["out"], (r1["rc"], r1["out"][-200:]))
    check("n3_busy_runs_wrote_nothing_slot_unspent", not X["kv"].log() and cadence(base) is None and not (R / "PROGRESS.log").exists()
          and tree_hashes(R) == snap_before and ledger_bytes(base) == ledger_before)
    time.sleep(1)
    r2 = cycle(base, clk(day, "01:06"), timeout=1500)
    puts = r2["puts"]
    log("C3I_OBJECT_PUT_BYTES largest_first=" + json.dumps(sorted([e.get("bytes") or 0 for e in puts], reverse=True)))     # R08-P2-2: sizes of the 16 PUTs (15 objects + pointer)
    check("n3_released_and_rerun_inside_the_window_publishes_slot_was_not_spent", r2["rc"] == 0 and len(puts) in FIRST_CYCLE_PUTS_ALLOWED and (cadence(base) or {}).get("scheduled_slots") == [1], (r2["rc"], len(puts), r2["outcome"], r2["out"][-200:]))
    wrapper("Uninstall", base, T, pkg=False, worker=False)


@case
def c39_p2_f_verify_check_functions_negative_inputs():
    """The real function bodies of the Verify environment checks, extracted from v342.ps1 by the PowerShell parser and run with
    synthetic inputs (no registry or environment change: SEC contact, base URL and PATH are shared with the live runtime)."""
    script = (
        "$ast=[Management.Automation.Language.Parser]::ParseFile('%s',[ref]$null,[ref]$null)\n"
        "$want='Test-SecContactShape','Test-KvBaseOverrideAbsent','Test-OnPath','Get-SecContact'\n"
        "foreach($f in $ast.FindAll({param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $want -contains $n.Name},$true)){ . ([scriptblock]::Create($f.Extent.Text)) }\n"
        "$o=@()\n"
        "$o+='sec_ok='+(Test-SecContactShape 'a@b.co')\n$o+='sec_empty='+(Test-SecContactShape $null)\n$o+='sec_noat='+(Test-SecContactShape 'not-an-email')\n$o+='sec_space='+(Test-SecContactShape 'a b@c.d')\n"
        "$o+='base_none='+(Test-KvBaseOverrideAbsent @($null,'',$null))\n$o+='base_user='+(Test-KvBaseOverrideAbsent @($null,'http://127.0.0.1:1/x',$null))\n$o+='base_machine='+(Test-KvBaseOverrideAbsent @($null,$null,'x'))\n"
        "$o+='path_hit='+(Test-OnPath 'cmd.exe' @($env:SystemRoot+'\\System32'))\n$o+='path_miss='+(Test-OnPath 'cmd.exe' @('C:\\definitely-not-here'))\n$o+='path_empty='+(Test-OnPath 'cmd.exe' @($null,''))\n"
        "$global:calls=@(); $null=Get-SecContact { param($s) $global:calls += $s; $null }\n"
        "$o+='sec_order='+($global:calls -join ',')\n"
        "$o+='sec_user_first='+(Get-SecContact { param($s) if($s -eq 'User'){'u@x.io'}else{'m@x.io'} })\n"
        "$o+='sec_machine_fallback='+(Get-SecContact { param($s) if($s -eq 'Machine'){'m@x.io'} })\n"
        "$o+='sec_none='+[string]((Get-SecContact { param($s) $null }) -eq $null)\n"
        "[Console]::Out.Write(($o -join ';'))\n") % str(X["wrapper"]).replace("'", "''")
    r = ps_text(X["sb"], script, "vchk.ps1")
    got = dict(x.split("=") for x in r["out"].strip().split(";") if "=" in x)
    check("verify_fn_sec_contact_shape", got.get("sec_ok") == "True" and got.get("sec_empty") == "False" and got.get("sec_noat") == "False" and got.get("sec_space") == "False", got)
    check("verify_fn_base_url_override_in_any_scope_detected", got.get("base_none") == "True" and got.get("base_user") == "False" and got.get("base_machine") == "False", got)
    check("verify_fn_get_sec_contact_scope_order_user_then_machine_never_process", got.get("sec_order") == "User,Machine" and got.get("sec_user_first") == "u@x.io"
          and got.get("sec_machine_fallback") == "m@x.io" and got.get("sec_none") == "True", got)
    check("verify_fn_path_check_hit_miss_empty", got.get("path_hit") == "True" and got.get("path_miss") == "False" and got.get("path_empty") == "False", got)



@case
def c40_n_p1_2_rollback_disables_every_managed_task_before_the_swap():
    """R07 scenario rr: after an auto-rolled-back Install the legacy tasks are enabled again; a restored bridge task whose trigger fires while
    Rollback swaps the runtime used to leave an EMPTY runtime and the writer disabled. Now every managed task is disabled before the swap."""
    w = mk_world("rr")
    base, T, names = w["base"], w["T"], w["names"]
    rt = base / "V213Runtime"
    (rt / "filler").mkdir()
    blob = bytes(range(256)) * 4096
    for i in range(120):                       # ~120 MB: the delete/copy/hash swap lasts seconds, like the live 1.1 GB runtime in miniature
        (rt / "filler" / ("f%03d.bin" % i)).write_bytes(blob)
    fr = w["legacy"][1]
    ps_text(X["sb"], long_task_script([(fr, "-NoProfile -NonInteractive -Command Start-Sleep 400 # %s\\scripts\\v213_free_relay_watchdog.ps1" % str(rt))]), "rrmk.ps1")
    pre = tasks_dump(names)
    pre_rt = tree_hashes(rt)
    X["kv"].clear()
    bk = X["sb"].root / "bk" / "rr"
    check("rr_quiesce_pass", wrapper("Quiesce", base, T, bk=bk, pkg=False, worker=False)["rc"] == 0)
    r = wrapper("Install", base, T, bk=bk, logon="S4U")
    check("rr_failed_install_auto_rolled_back_old_writers_enabled_again", r["rc"] != 0 and "ROLLBACK PASS" in r["text"] and states_equal(pre, tasks_dump(names), names), r["text"][-200:])
    # RUNBOOK 3 d) run although Install already rolled back; the bridge trigger is simulated the moment the sealed task shows Disabled
    proc = wrapper("Rollback", base, T, bk=bk, pkg=False, worker=False, popen=True)
    started, start_rc = False, None
    t0 = time.time()
    while proc.poll() is None and time.time() - t0 < 600:
        q = ps_text(X["sb"], "[Console]::Out.Write([string](Get-ScheduledTask -TaskName '%s').State)" % T, "rrq.ps1")
        if not started and q["out"].strip() == "Disabled":
            s1 = ps_text(X["sb"], "try{ Start-ScheduledTask -TaskName '%s' -ErrorAction Stop; 'started' }catch{ 'refused' }" % fr, "rrs.ps1")
            time.sleep(4)
            fq = ps_text(X["sb"], "[Console]::Out.Write([string](Get-ScheduledTask -TaskName '%s').State)" % fr, "rrfq.ps1")
            started, start_rc = True, s1["out"].strip() + "|" + fq["out"].strip()
        time.sleep(0.4)
    out, err = proc.communicate()
    text = chr(10).join(l for l in out.splitlines() if l.startswith("V342GOLIVE"))
    OUTPUTS.append({"out": out, "err": err})
    after = tasks_dump(names)
    X["collector_watch"] = True   # v3.5.4 O5: the popen path returns before wrapper()'s neutralization, so do it here (after the state snapshot above)
    if trigger_enabled(T + "-collect") not in ("absent", "0"):
        neutralize_trigger(T + "-collect")
    files_now = len(tree_paths(rt)) if rt.exists() else 0
    check("rr_simulated_trigger_fired_after_the_sealed_task_was_disabled", started, "the sealed task never showed Disabled while Rollback ran (too fast to observe)")
    check("rr_never_an_empty_runtime", files_now > 0, files_now)
    ok_pass = proc.returncode == 0 and "ROLLBACK PASS" in text and states_equal(pre, after, names) and tree_hashes(rt) == pre_rt
    ok_closed = proc.returncode != 0 and "V342W_RUNTIME_PROCESS_ACTIVE" in text and tree_hashes(rt) == pre_rt
    bridge_ran = (start_rc or "").endswith("|Running")
    # the trigger can slip in between disabling the sealed task and disabling the bridge task: then the second process check must catch it
    # (re-enable exactly what was disabled, runtime intact, nothing else changed); if the bridge was already disabled it never runs and Rollback passes
    check("rr_bridge_either_never_ran_or_rollback_failed_closed_with_every_task_re_enabled", (not bridge_ran) or (ok_closed and states_equal(pre, after, names)), (start_rc, text[-200:]))
    check("rr_rollback_passes_with_all_pre_quiesce_states_or_fails_closed_with_the_runtime_intact", ok_pass or ok_closed, text[-300:])
    check("rr_never_the_writer_disabled_on_a_broken_runtime", ok_pass or (tree_hashes(rt) == pre_rt), "")
    ps_text(X["sb"], "Stop-ScheduledTask -TaskName '%s' -ErrorAction SilentlyContinue" % fr, "rrx.ps1")
    check("rr_zero_kv_puts", not kv_puts())



@case
def c41_r06_p2_g_rollback_and_uninstall_remove_leftover_V342Src_directories():
    w = mk_world("src")
    base, T, names = w["base"], w["T"], w["names"]
    pre_rt = tree_hashes(base / "V213Runtime")
    bk = X["sb"].root / "bk" / "src"
    r = wrapper("Install", base, T, bk=bk)
    check("src_install_pass", r["rc"] == 0 and "VERIFY PASS" in r["text"], r["text"][-200:])
    outside = X["sb"].root / "src-outside"
    (outside / "d").mkdir(parents=True)
    (outside / "d" / "keep.txt").write_text("keep", encoding="utf-8")
    keep = tree_hashes(outside)
    # a killed Install leaves V342Src.<guid>: one plain, one holding a junction to an outside folder
    plain = base / ("V342Src." + "ab" * 16)
    (plain / "x").mkdir(parents=True)
    (plain / "x" / "f.txt").write_text("leftover", encoding="utf-8")
    linked = base / ("V342Src." + "cd" * 16)
    linked.mkdir()
    run(["cmd.exe", "/c", "mklink", "/J", str(linked / "link"), str(outside)], X["sb"].env(), 30)
    check("src_junction_created", (linked / "link").exists())
    rb = wrapper("Rollback", base, T, bk=bk, pkg=False, worker=False)
    check("src_rollback_refuses_a_V342Src_directory_holding_a_junction", rb["rc"] != 0 and "V342W_REPARSE_REFUSED" in rb["text"] and plain.exists() and tree_hashes(outside) == keep, rb["text"][-200:])
    run(["cmd.exe", "/c", "rmdir", str(linked / "link")], X["sb"].env(), 30)
    rb = wrapper("Rollback", base, T, bk=bk, pkg=False, worker=False)
    removed = [l for l in rb["lines"] if "REMOVED V342Src." in l]
    check("src_rollback_passes_and_reports_every_removal", rb["rc"] == 0 and "ROLLBACK PASS" in rb["text"] and len(removed) == 2, rb["text"][-300:])
    check("src_rollback_removed_both_dirs_outside_intact_runtime_back", not plain.exists() and not linked.exists() and tree_hashes(outside) == keep and tree_hashes(base / "V213Runtime") == pre_rt)
    # Uninstall of a fresh install
    bk2 = X["sb"].root / "bk" / "src2"
    r = wrapper("Install", base, T, bk=bk2)
    check("src_second_install_pass", r["rc"] == 0, r["text"][-200:])
    left = base / ("V342Src." + "ef" * 16)
    (left / "y").mkdir(parents=True)
    (left / "y" / "g.txt").write_text("leftover2", encoding="utf-8")
    u = wrapper("Uninstall", base, T, pkg=False, worker=False)
    check("src_uninstall_passes_and_reports_the_removal", u["rc"] == 0 and "UNINSTALL PASS" in u["text"] and any("REMOVED V342Src." in l for l in u["lines"]) and not left.exists(), u["text"][-300:])
    check("src_uninstall_left_only_state_dir", sorted(p.name for p in base.iterdir()) == ["Cache", "V342State"], sorted(p.name for p in base.iterdir()))



@case
def c42_r08_p1_1_cwd_inside_runtime_refused_held_runtime_never_deleted_swapguard_task():
    w = mk_world("cwd")
    base, T, names = w["base"], w["T"], w["names"]
    tf = names[-1]
    R = base / "V213Runtime"
    pre = tasks_dump(names)
    pre_rt = tree_hashes(R)
    bk = X["sb"].root / "bk" / "cwd"
    r = wrapper("Install", base, T, bk=bk)
    check("cwd_install_pass", r["rc"] == 0 and "INSTALL PASS" in r["text"], r["text"][-250:])
    check("swapguard_task_disabled_during_install_and_restored", ("SWAPGUARD disabled " + tf) in r["text"] and ("SWAPGUARD restored " + tf) in r["text"] and tasks_dump([tf])[tf]["state"] != "Disabled", r["text"][-300:])
    check("p2_3_installed_task_trigger_switched_off_task_still_enabled", r.get("trigger_neutralized") is True and trigger_enabled(T) == "0" and tasks_dump([T])[T]["state"] != "Disabled", trigger_enabled(T))
    check("n2_installed_collector_trigger_switched_off", trigger_enabled(T + "-collect") in ("absent", "0"), trigger_enabled(T + "-collect"))
    post = tasks_dump(names)
    new_rt = tree_hashes(R)
    # (1) working directory inside the install root: refused first, nothing changed
    bk_new = X["sb"].root / "bk" / "cwd-refused"
    for label, d in (("runtime_root", R), ("cloud_folder", R / "cloud")):
        rr = wrapper("Rollback", base, T, bk=bk, pkg=False, worker=False, cwd=d)
        check("cwd_%s_rollback_refused" % label, rr["rc"] != 0 and "V342W_CWD_INSIDE_INSTALL_ROOT" in rr["text"] and tree_hashes(R) == new_rt and states_equal(post, tasks_dump(names), names), rr["text"][-200:])
        ri = wrapper("Install", base, T, bk=bk_new, cwd=d)
        check("cwd_%s_install_refused_nothing_created" % label, ri["rc"] != 0 and "V342W_CWD_INSIDE_INSTALL_ROOT" in ri["text"] and not bk_new.exists() and tree_hashes(R) == new_rt, ri["text"][-200:])
    # (2) wrapper started outside, a helper process holds the runtime as ITS working directory
    helper = subprocess.Popen([sys.executable, "-I", "-c", "import time; time.sleep(900)"], cwd=str(R / "cloud"), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        time.sleep(1)
        rr = wrapper("Rollback", base, T, bk=bk, pkg=False, worker=False)
        check("held_runtime_rollback_fails_closed_runtime_in_use", rr["rc"] != 0 and "V342W_RUNTIME_IN_USE" in rr["text"] and "ROLLBACK PASS" not in rr["text"], rr["text"][-250:])
        hh = tree_hashes(R)
        check("held_runtime_intact_and_tasks_as_before_the_call", hh == new_rt and states_equal(post, tasks_dump(names), names) and not any(c.startswith("V342.previous.rbaside.") for c in children(base)),
              ([k for k in set(hh) | set(new_rt) if hh.get(k) != new_rt.get(k)][:5], children(base), {n: tasks_dump([n])[n].get("state") for n in names}))
    finally:
        helper.kill()
        helper.wait()
    rr = wrapper("Rollback", base, T, bk=bk, pkg=False, worker=False)
    check("helper_gone_rollback_pass_byte_exact", rr["rc"] == 0 and "ROLLBACK PASS" in rr["text"] and tree_hashes(R) == pre_rt and states_equal(pre, tasks_dump(names), names) and ("SWAPGUARD restored " + tf) in rr["text"], rr["text"][-300:])
    check("rollback_left_no_aside_children", not any(c.startswith("V342.previous.") for c in children(base)), children(base))
    # (3) Install while a helper holds the OLD runtime: refused before anything changes (the package installer would copy+delete)
    bk2 = X["sb"].root / "bk" / "cwd2"
    helper = subprocess.Popen([sys.executable, "-I", "-c", "import time; time.sleep(900)"], cwd=str(R / "scripts"), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        time.sleep(1)
        ri = wrapper("Install", base, T, bk=bk2)
        hh = tree_hashes(R)
        check("held_old_runtime_install_refused_runtime_in_use", ri["rc"] != 0 and "V342W_RUNTIME_IN_USE" in ri["text"] and "INSTALL PASS" not in ri["text"], ri["text"][-300:])
        check("held_old_runtime_every_old_file_intact_tasks_and_dir_untouched", hh == pre_rt and states_equal(pre, tasks_dump(names), names) and not bk2.exists() and not any(c.startswith("V342.") or c.startswith("V342Src") for c in children(base)),
              ([k for k in set(hh) | set(pre_rt) if hh.get(k) != pre_rt.get(k)][:5], children(base)))
    finally:
        helper.kill()
        helper.wait()
    ri = wrapper("Install", base, T, bk=bk2)
    check("helper_gone_install_from_outside_pass", ri["rc"] == 0 and "INSTALL PASS" in ri["text"], ri["text"][-250:])
    rr = wrapper("Rollback", base, T, bk=bk2, pkg=False, worker=False)
    check("helper_gone_rollback_restores_byte_exact_and_tasks", rr["rc"] == 0 and "ROLLBACK PASS" in rr["text"] and tree_hashes(R) == pre_rt and states_equal(pre, tasks_dump(names), names), rr["text"][-300:])
    check("no_leftover_V342_children_at_the_end", not any(c.startswith("V342.") for c in children(base)), children(base))

@case
def c23_leak_scan():
    contact = user_env("SEC_CONTACT_EMAIL") or ""
    secrets = [s for s in (contact, user_env("SEC_CORE_USER_AGENT") or "") if len(s) >= 6]
    hit = 0
    for o in OUTPUTS:
        blob = (o.get("out") or "") + (o.get("err") or "")
        if any(s in blob for s in secrets):
            hit += 1
    check("no_sec_contact_in_any_captured_output", hit == 0, hit)
    check("sec_contact_present_for_real_sec_calls", bool(contact))
    logs = 0
    for dp, dn, fn in os.walk(X["sb"].root):
        for f in fn:
            if f.lower().endswith((".log", ".out", ".err", ".txt")):
                p = Path(dp) / f
                try:
                    if p.stat().st_size < 5_000_000 and any(s in p.read_text(encoding="utf-8", errors="replace") for s in secrets):
                        logs += 1
                except OSError:
                    pass
    check("no_sec_contact_in_text_logs", logs == 0, logs)
    check("outputs_never_contain_user_profile_name", not any(Path.home().name in ((o.get("out") or "") + (o.get("err") or "")) for o in OUTPUTS if Path.home().name))


# ---------------------------------------------------------------- scheduler phase
@case
def c24_scheduler_fresh_install_and_real_run():
    sb: Sandbox = X["sb"]
    kv = X["kv"]
    safe, why = clock_env_safe()
    if not safe:
        X["sched_skipped"] = True
        skip("scheduler_run_with_user_clock", why)
        return
    ok_w, why_w = wait_window_safe(sb, "c24", 330, 900, log=log)
    if not ok_w:
        X["sched_skipped"] = True
        skip("scheduler_run_with_user_clock", why_w)
        return
    kv.start()
    rid = X["rid"]
    base = sb.root / "sched"
    T = "IIHarness-%s-sched" % rid
    X["legacy"][T] = ["IIHarness-%s-s-freerelay" % rid, "IIHarness-%s-s-watchdog" % rid]
    X["pkglegacy"][T] = ["IIHarness-%s-s-v21m" % rid, "IIHarness-%s-s-v21e" % rid]
    names = [T] + X["legacy"][T] + X["pkglegacy"][T]
    create_tasks({n: True for n in names}, T)
    X["sched_names"] = names
    X["sbase"], X["sT"] = base, T
    day = X["D"][6]
    # a leftover V342_CLOCK_UTC user variable would corrupt this case: record, set, always restore
    old = user_env("V342_CLOCK_UTC")
    check("no_preexisting_clock_user_var", old is None)
    r = wrapper("Install", base, T, bk=sb.root / "bk" / "s1")
    check("sched_install_rc0", r["rc"] == 0 and "VERIFY PASS" in r["text"], r["text"][-300:])
    if r["rc"] != 0:
        raise RuntimeError("scheduler install failed")
    # next production slot of the REAL task must be far enough away not to be disturbed (it only reads its own env, never V342_CLOCK_UTC)
    set_user_env("V342_CLOCK_UTC", clk(day, "01:06"))
    try:
        seen = wait_user_env_visible(clk(day, "01:06"), X["rid"])
        check("scheduler_sees_user_environment", seen > 0, seen)
        kv.clear()
        # R06 root cause of the earlier "did no work" runs: the live v3.3.0 writer and this runner share the session-wide operation mutex;
        # a busy holder makes the v3.4.2 runner print V342_SCHEDULED_REFRESH_FAILED phase=LOCK ... and exit 75 (outer script: FAILED, exit 1). One run, no retry.
        foreign_at_start = production_mutex_state()          # read BEFORE the run: a holder that is not this run
        res = sched_start_and_wait(T)
        no_work = cadence(base) is None
        X["sched_attempts"] = 1
        check("sched_task_finished", res is not None)
        check("sched_task_result_zero", res and res[1] == "0", res)
        lg = kv.log()
        puts = [e for e in lg if e["method"] == "PUT" and e["sub"] == "values"]
        diag = {}
        try:
            pl = (base / "V213Runtime" / "PROGRESS.log")
            diag["progress_tail"] = pl.read_text(encoding="utf-8", errors="replace").splitlines()[-4:] if pl.exists() else None
            diag["cadence"] = cadence(base)
            diag["kv_requests"] = len(lg)
            oc = sorted((base / "V213Runtime/data/v342-publication/outcomes").glob("*.json"), key=lambda q: q.stat().st_mtime) if (base / "V213Runtime/data/v342-publication/outcomes").exists() else []
            if oc:
                o = json.loads(oc[-1].read_text(encoding="utf-8"))
                diag["outcome"] = {k: o.get(k) for k in ("status", "phase", "error_category", "retention_reason")}
        except Exception as e:  # noqa
            diag["diag_error"] = type(e).__name__
        check("sched_run_did_work_cadence_decision_reached", not no_work, "no cadence file: production mutex state read before the run=%s (a later foreign holder cannot be excluded)" % foreign_at_start)
        check("sched_19_puts_pointer_last", len(puts) in FIRST_CYCLE_PUTS_ALLOWED and puts[-1]["key"] == "snapshot:current", (len(puts), diag))
        check("sched_pointer_advanced", pointer_run(kv) != X["prior_run"])
        check("sched_ledger_counts", ledger(base)["used"] == len(puts) and ledger(base)["utc_day"] == day.isoformat(), ledger(base))
        check("sched_cadence_slot_1", (cadence(base) or {}).get("scheduled_slots") == [1], cadence(base))
        # second launch through the scheduler in the same slot: no work, no PUT
        kv.clear()
        res2 = sched_start_and_wait(T)
        check("sched_second_run_finished_zero", res2 is not None and res2[1] == "0", res2)
        puts2 = [e for e in kv.log() if e["method"] == "PUT"]
        check("sched_second_run_zero_puts_ledger_unchanged", not puts2 and ledger(base)["used"] == len(puts))
        pr = decision_probe(base, "dup")
        check("sched_cadence_decision_for_the_same_slot_is_DUPLICATE_from_the_probe_own_output", pr == "DUPLICATE_SCHEDULED_SLOT", pr)
    finally:
        set_user_env("V342_CLOCK_UTC", old)
    check("clock_user_var_restored", user_env("V342_CLOCK_UTC") == old)


@case
def c27_scheduler_unset_clock():
    sb: Sandbox = X["sb"]
    if X.get("sched_skipped"):
        skip("scheduler_run_with_real_clock", "scheduler phase skipped")
        return
    safe, why = clock_env_safe()
    if not safe:
        skip("scheduler_run_with_real_clock", why)
        return
    ok_w, why_w = wait_window_safe(sb, "c27", 60, 600, log=log)
    if not ok_w:
        skip("scheduler_run_with_real_clock", why_w)
        return
    base, T, kv = X["sbase"], X["sT"], X["kv"]
    check("clock_var_unset_for_real_clock_run", user_env("V342_CLOCK_UTC") is None)
    now = dt.datetime.now(dt.timezone.utc)
    in_window = now.hour in (1, 9, 17) and now.minute < 8
    if in_window:
        skip("scheduler_run_with_real_clock", "inside_a_real_publication_slot")
        return
    kv.clear()
    q = sched_start_and_wait(T)
    q = {"out": "|".join(q) if q else ""}
    check("real_clock_run_result_zero", q["out"].split("|")[1:2] == ["0"], q["out"])
    pr = decision_probe(base, "out")
    check("real_clock_decision_is_OUTSIDE_PUBLICATION_WINDOW_from_the_probe_own_output", pr == "OUTSIDE_PUBLICATION_WINDOW", pr)
    check("real_clock_run_no_puts_outside_window", not [e for e in kv.log() if e["method"] == "PUT"])


@case
def c28_scheduler_cleanup_and_final_audit():
    sb: Sandbox = X["sb"]
    if not X.get("sched_skipped"):
        base, T = X["sbase"], X["sT"]
        r = wrapper("Uninstall", base, T, pkg=False)
        check("sched_uninstall_rc0", r["rc"] == 0, r["text"][-200:])
    cleanup_tasks(X["sbx_tasks"] + X.get("sched_names", []) + X.get("world_names", []))
    left = iih_tasks_of_this_run()
    check("no_IIHarness_task_left_of_this_run", not left, left)
    audit("final")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--package-zip", type=Path, required=True)
    ap.add_argument("--sha", required=True)
    ap.add_argument("--sandbox", type=Path, required=True)
    ap.add_argument("--only", default="")
    ap.add_argument("--skip", default="")
    ap.add_argument("--force-time", action="store_true", help="start outside minute 20..25 (the live :20 collector may overlap)")
    a = ap.parse_args()
    why = start_time_refusal(dt.datetime.now(dt.timezone.utc), a.force_time)
    if why:
        print(why, file=sys.stderr)
        return 2
    clone = HERE.parent.parent
    sb = Sandbox(a.sandbox, clone)
    port = free_port()
    X.update(sb=sb, zip=a.package_zip.resolve(), sha=a.sha, clone=clone, wrapper=clone / "tools/golive/v342.ps1", rid=a.sandbox.name[-6:],
             kv=FakeKV(sb, port, HERE / "fixtures/kv-prior", HERE / "fake_kv.py"))
    private_worker_config(Path(__file__).resolve().parents[2] / "tests/golive/fixtures/worker.template.toml", sb.root / "worker.private.toml")
    X["worker"] = sb.root / "worker.private.toml"
    only = {s for s in a.only.split(",") if s}
    skip_set = {s for s in a.skip.split(",") if s}
    ok = True
    try:
        for fn in CASES:
            nm = fn.__name__
            if (only and nm not in only) or nm in skip_set:
                continue
            Cur.name, Cur.checks = nm, []
            t = time.time()
            err = ""
            try:
                fn()
            except SkipCase as e:
                skip(nm, str(e))
            except Exception as e:  # noqa
                err = "%s: %s" % (type(e).__name__, str(e)[:300])
                Cur.checks.append({"label": "case_exception", "ok": False, "detail": err})
            good = all(c["ok"] for c in Cur.checks)
            RESULTS.append({"name": nm, "ok": good, "checks": Cur.checks, "secs": round(time.time() - t, 1)})
            log("CASE %s %s (%d checks, %.0fs)%s" % (nm, "PASS" if good else "FAIL", len(Cur.checks), time.time() - t,
                                                       "" if good else " :: " + "; ".join("%s=%s" % (c["label"], c["detail"]) for c in Cur.checks if not c["ok"])[:600]))
            ok = ok and good
    finally:
        X["kv"].stop()
        # N2: no harness collector task may have an enabled trigger at the end of the run (hourly real fetches otherwise)
        if X.get("collector_watch"):
            left = ps_text(sb, "[Console]::Out.Write((@(Get-ScheduledTask | Where-Object { $_.TaskName -like 'IIHarness-%s-*-collect' -and @($_.Triggers | Where-Object { $_.Enabled }).Count -gt 0 } | ForEach-Object { $_.TaskName }) -join ','))" % X["rid"], "colq.ps1")["out"].strip()
            RESULTS.append({"name": "n2_no_harness_collector_trigger_enabled", "ok": left == "", "checks": [{"label": "no_enabled_collector_trigger", "ok": left == "", "detail": left}], "secs": 0})
            ok = ok and left == ""
            fetched = collector_fetch_files(sb.root / "main" / "V213Runtime")   # v3.5.4 O5: no outbound fetch from the sandbox collector
            RESULTS.append({"name": "o5_no_sandbox_collector_fetch", "ok": not fetched, "checks": [{"label": "no_collector_cache_file_in_sandbox_runtime", "ok": not fetched, "detail": "%d files" % len(fetched)}], "secs": 0})
            ok = ok and not fetched
        # also for --only runs and after exceptions: every IIHarness-<rid>-* task of this run goes (nothing else is ever touched)
        ps_text(sb, "Get-ScheduledTask | Where-Object { $_.TaskName -like 'IIHarness-%s-*' } | ForEach-Object { Unregister-ScheduledTask -TaskName $_.TaskName -Confirm:$false -ErrorAction SilentlyContinue }" % X["rid"], "fin.ps1")
    total = sum(len(r["checks"]) for r in RESULTS)
    passed = sum(1 for r in RESULTS if r["ok"])
    summary = {"cases": len(RESULTS), "cases_pass": passed, "checks": total, "checks_pass": sum(1 for r in RESULTS for c in r["checks"] if c["ok"]),
               "package_sha256": a.sha, "runtime_data_dirs": X.get("runtime_data_dirs"), "profile_files_written": X.get("lad_files"), "loopback_model_probe_requests": X.get("model_probes", 0), "skipped": X.get("skipped", []), "sched_attempts": X.get("sched_attempts")}
    (a.sandbox / "l1-results.json").write_text(json.dumps({"summary": summary, "results": RESULTS}, indent=1), encoding="utf-8")
    log("SUMMARY " + json.dumps(summary))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
