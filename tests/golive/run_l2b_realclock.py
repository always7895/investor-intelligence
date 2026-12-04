#!/usr/bin/env python3
"""L2b: observe the NATURAL real-clock scheduler trigger of the installed v3.4.2 task at a real publication slot."""
from __future__ import annotations
import argparse, datetime as dt, json, os, re, shutil, stat, sys, time, winreg
from pathlib import Path
HERE = Path(__file__).resolve().parent; sys.path.insert(0, str(HERE))
from h_common import *  # noqa
CLONE, OUT, CHECKS = HERE.parent.parent, [], []
def check(label, cond, detail=""): CHECKS.append({"label": label, "ok": bool(cond), "detail": "" if cond else str(detail)[:300]}); print(("  ok   " if cond else "  FAIL ") + label + ("" if cond else " :: " + str(detail)[:200]), flush=True); return bool(cond)
def scope_env(name, scope):
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE if scope == "Machine" else winreg.HKEY_CURRENT_USER, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment" if scope == "Machine" else "Environment") as k: return winreg.QueryValueEx(k, name)[0]
    except OSError: return None
utcnow, parse_z, in_window = lambda: dt.datetime.now(dt.timezone.utc), lambda s: dt.datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc), lambda now, lo, hi: lo[0] * 60 + lo[1] <= now.hour * 60 + now.minute <= hi[0] * 60 + hi[1]
def rm_tree(p: Path):
    def onerr(fn, path, _exc):
        try: os.chmod(path, stat.S_IWRITE); fn(path)
        except OSError: pass
    if p.exists(): shutil.rmtree(p, onerror=onerr)
def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--package-zip", type=Path, required=True); ap.add_argument("--sha", required=True); ap.add_argument("--sandbox", type=Path, required=True); ap.add_argument("--slot-utc", required=True); ap.add_argument("--no-wait", action="store_true"); ap.add_argument("--result", type=Path, default=None)
    a = ap.parse_args(); slot, now = parse_z(a.slot_utc), utcnow(); stamp = re.sub(r"[^A-Za-z0-9]", "", a.sandbox.name)[-12:] or "x"; T = "IIHarness-L2b-%s" % stamp; legacy, pk = [T + "-watchdog", T + "-freerelay"], [T + "-v21m", T + "-v21e"]; names = [T] + legacy + pk; RESULT = a.result or (a.sandbox.parent / (a.sandbox.name + "-result.json"))
    res = {"mode": "no-wait" if a.no_wait else "real-clock", "slot_utc": a.slot_utc, "started_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "task": T}
    if a.no_wait:
        if any(in_window(now, lo, hi) for lo, hi in (((0, 25), (1, 35)), ((8, 25), (9, 35)), ((16, 25), (17, 35)))): print("L2B REFUSED --no-wait inside a slot window (00:25-01:35, 08:25-09:35, 16:25-17:35 UTC)"); return 2
    elif not (slot - dt.timedelta(minutes=40) <= now <= slot - dt.timedelta(minutes=8)): print("L2B REFUSED start only between slot-40min and slot-8min (now %s, slot %s)" % (now.strftime("%H:%M:%SZ"), a.slot_utc)); return 2
    for scope in ("User", "Machine"):
        if scope_env("V342_CLOCK_UTC", scope) is not None or scope_env("CLOUDFLARE_API_BASE_URL", scope) is not None: print("L2B REFUSED V342_CLOCK_UTC or CLOUDFLARE_API_BASE_URL present in %s scope" % scope); return 2
    if os.environ.get("V342_CLOCK_UTC") is not None or os.environ.get("CLOUDFLARE_API_BASE_URL") is not None: print("L2B REFUSED V342_CLOCK_UTC or CLOUDFLARE_API_BASE_URL present in Process scope"); return 2
    if production_mutex_state() == "held": print("L2B REFUSED production_operation_mutex_held"); return 2
    _probe = Sandbox(Path(os.environ.get("TEMP", ".")) / ("l2b-guard-%d" % os.getpid()), CLONE)
    try: other = other_v342_task_names(_probe)
    finally: rm_tree(_probe.root)
    if other: print("L2B REFUSED a production task runs the v342 runner (%d registered); L2b is for the pre-cutover rehearsal only" % len(other)); return 2
    _safe, _why = production_window_safe(_probe2 := Sandbox(Path(os.environ.get("TEMP", ".")) / ("l2b-guard2-%d" % os.getpid()), CLONE), 300, at=(None if a.no_wait else slot)); rm_tree(_probe2.root)
    if not _safe: print("L2B REFUSED production_window_guard:%s" % _why); return 2
    if a.sandbox.exists() or sha_file(a.package_zip) != a.sha: print("L2B REFUSED sandbox exists or package sha mismatch"); return 2
    sb, port = Sandbox(a.sandbox, CLONE), free_port(); kv, base, wrapper_ps, worker = FakeKV(sb, port, HERE / "fixtures/kv-prior", HERE / "fake_kv.py"), sb.root / "main", CLONE / "tools/golive/v342.ps1", sb.root / "worker.private.toml"
    private_worker_config(HERE / "fixtures/worker.template.toml", worker); (sb.root / "kv.env").write_text(kv_env_text(kv.base), encoding="utf-8"); contact = [v for v in (scope_env("SEC_CONTACT_EMAIL", "User"), scope_env("SEC_CORE_USER_AGENT", "User")) if v and len(v) >= 6]; ok_all = False
    def wr(mode, extra=None, install=False, timeout=3000):
        args = ["-Mode", mode, "-InstallRoot", str(base), "-TaskName", T, "-LogonType", "Interactive", "-KvBaseUrl", kv.base, "-LegacyTaskNames", ",".join(legacy), "-PackageLegacyTaskNames", ",".join(pk)]
        if mode in ("Install", "Verify"): args += ["-PackageZip", str(a.package_zip), "-ExpectedSha256", a.sha, "-WorkerConfig", str(worker)]
        if mode == "Install": args += ["-BackupDir", str(sb.root / "bk" / "b1"), "-KvEnvFile", str(sb.root / "kv.env")]
        r = ps_file(sb, wrapper_ps, args + (extra or []), None, timeout); OUT.append(r); r["lines"] = [l for l in r["out"].splitlines() if l.startswith("V342GOLIVE")]; return r
    def task_info(): q = ps_text(sb, "$t=Get-ScheduledTask -TaskName '%s' -ErrorAction SilentlyContinue; if($t){$i=Get-ScheduledTaskInfo -TaskName '%s'; [Console]::Out.Write(([string]$t.State)+'|'+$i.LastTaskResult+'|'+$i.LastRunTime.ToString('o'))}" % (T, T), "ti.ps1"); OUT.append(q); p = q["out"].strip().split("|"); return p if len(p) == 3 else ["?", "?", "?"]
    try:
        print("L2B start %s mode=%s task=%s" % (utcnow().strftime("%H:%M:%SZ"), res["mode"], T), flush=True); kv.start(); rt = base / "V213Runtime"; (rt / "data").mkdir(parents=True); (rt / "data" / "state.json").write_text('{"old":true}', encoding="utf-8")
        mk = "$a=New-ScheduledTaskAction -Execute 'cmd.exe' -Argument '/c exit 0'\n$t=New-ScheduledTaskTrigger -Once -At ([datetime]'2030-01-01T00:00:00')\n$p=New-ScheduledTaskPrincipal -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive\n" + "".join("Register-ScheduledTask -TaskName '%s' -Action $a -Trigger $t -Principal $p -Force | Out-Null\n" % n for n in names) + ("Disable-ScheduledTask -TaskName '%s' | Out-Null\n" % pk[1])
        OUT.append(ps_text(sb, mk, "mk.ps1")); prior = json.loads(kv.get("snapshot:current").decode())["run_id"]; r = wr("Install"); check("install_pass", r["rc"] == 0 and any("INSTALL PASS" in l for l in r["lines"]), r["lines"][-2:])
        if r["rc"] != 0: raise RuntimeError("install failed")
        t_done = utcnow(); res["install_done_utc"] = t_done.strftime("%H:%M:%SZ"); v = wr("Verify"); check("verify_pass", v["rc"] == 0 and any("VERIFY PASS" in l for l in v["lines"]), v["lines"][-2:])
        info0 = task_info(); check("task_registered_interactive_and_enabled", info0[0] in ("Ready", "Running"), info0)
        if a.no_wait: res["note"] = "no-wait: installed, verified, cleaning up; the task was not started and no trigger was awaited"
        else:
            if t_done >= slot: check("install_finished_before_slot", False, t_done.strftime("%H:%M:%SZ"))
            kv.clear(); deadline, seen = slot + dt.timedelta(minutes=40), None
            while utcnow() < deadline:
                st = task_info()
                try: last = dt.datetime.fromisoformat(st[2]).astimezone(dt.timezone.utc)
                except ValueError: last = None
                if last and last >= slot - dt.timedelta(seconds=30):
                    seen = (st, last)
                    if st[0] == "Ready": res["finished_observed_utc"] = utcnow().strftime("%H:%M:%SZ"); break
                time.sleep(10)
            check("natural_trigger_fired_and_finished", seen is not None and seen[0][0] == "Ready", seen)
            if seen: st, last = seen; res.update(last_run_utc=last.strftime("%H:%M:%SZ"), last_result=st[1]); lag = (last - slot).total_seconds(); check("last_run_within_slot_plus_0_to_5_min", -30 <= lag <= 300, "lag=%ds" % lag); check("last_task_result_zero", st[1] == "0", st[1]); ("finished_observed_utc" in res) and res.__setitem__("run_seconds_approx", int((parse_z(a.slot_utc[:11] + res["finished_observed_utc"]) - last).total_seconds()))
            puts = [e for e in kv.log() if e["method"] == "PUT" and e["sub"] == "values"]; check("16_puts_all_200_pointer_last", len(puts) == 16 and all(e["status"] == 200 for e in puts) and puts[-1]["key"] == "snapshot:current", len(puts))
            ptr = json.loads(kv.get("snapshot:current").decode()); check("pointer_run_id_new", ptr["run_id"] != prior, ptr["run_id"]); led, cp = base / "V342State" / "put-ledger.json", rt / "data/v342-publication/cadence-state.json"
            lj = json.loads(led.read_text(encoding="ascii")) if led.exists() else {}; cj = json.loads(cp.read_text(encoding="utf-8")) if cp.exists() else {}
            check("ledger_used_16_for_the_utc_day", lj.get("used") == 16 and lj.get("utc_day") == a.slot_utc[:10], lj); check("cadence_slot_spent", cj.get("scheduled_slots") == [slot.hour] and cj.get("utc_day") == a.slot_utc[:10], cj)
            rep = kv.get("snapshot:%s:v213:top20-report:latest" % ptr["run_id"]); doc = json.loads(rep.decode()) if rep else {}; gen = doc.get("generated_at"); age = (utcnow() - dt.datetime.strptime(gen, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)).total_seconds() if gen else 1e9
            check("fresh_top20_present", doc.get("published") is True and len(doc.get("ranks", [])) == 20 and age < 3600, (doc.get("published"), len(doc.get("ranks", [])), int(age))); res.update(puts=len(puts), pointer_run=ptr["run_id"], ledger_used=lj.get("used"), cadence=cj.get("scheduled_slots"))
        ok_all = all(c["ok"] for c in CHECKS)
    except Exception as e: check("no_exception", False, "%s: %s" % (type(e).__name__, str(e)[:200]))
    finally:
        if not all(c["ok"] for c in CHECKS):
            d = {}
            try:
                rt = base / "V213Runtime"; pl = rt / "PROGRESS.log"; cp = rt / "data/v342-publication/cadence-state.json"; d["progress_tail"] = pl.read_text(encoding="utf-8", errors="replace").splitlines()[-6:] if pl.exists() else None
                oc = sorted((rt / "data/v342-publication/outcomes").glob("*.json"), key=lambda q: q.stat().st_mtime) if (rt / "data/v342-publication/outcomes").exists() else []
                if oc: o = json.loads(oc[-1].read_text(encoding="utf-8")); d["outcome"] = {k: o.get(k) for k in ("status", "phase", "error_category", "pointer_state", "retention_reason")}
                d["cadence"] = json.loads(cp.read_text(encoding="utf-8")) if cp.exists() else None; q = ps_text(sb, "$x=Export-ScheduledTask -TaskName '%s'; if($x -match '<MultipleInstancesPolicy>([A-Za-z]+)<'){$Matches[1]}; Get-ScheduledTask | Where-Object { $_.TaskName -like 'IIHarness-L2b-*' -and [string]$_.State -eq 'Running' } | ForEach-Object { 'RUNNING ' + $_.TaskName }" % T, "diag.ps1"); d.update(task_xml_multiple_instances_and_running=q["out"].split()[:6], task_info=task_info(), kv_requests=len(kv.log()))
            except Exception as e: d["diag_error"] = type(e).__name__
            res["diagnostics"] = d
        for mode in ("Contain", "Uninstall"):
            try: wr(mode, timeout=600)
            except Exception: pass
        ps_text(sb, "\n".join("Unregister-ScheduledTask -TaskName '%s' -Confirm:$false -ErrorAction SilentlyContinue" % n for n in names if n.startswith("IIHarness-L2b-")), "rm.ps1")
        try: kv.stop()
        except Exception: pass
        left = ps_text(sb, "Get-ScheduledTask | Where-Object { $_.TaskName -like 'IIHarness-L2b*' } | ForEach-Object { $_.TaskName }", "left.ps1")["out"].split(); leak = sum(1 for o in OUT if any(c in ((o.get("out") or "") + (o.get("err") or "")) for c in contact))
        for dp, _, fn in os.walk(sb.root):
            for f in fn:
                if f.lower().endswith((".log", ".out", ".err", ".txt", ".json")):
                    try:
                        p = Path(dp) / f
                        if p.stat().st_size < 5_000_000 and any(c in p.read_text(encoding="utf-8", errors="replace") for c in contact): leak += 1
                    except OSError: pass
        rm_tree(sb.root); check("no_IIHarness_L2b_task_left", not left, left); check("no_user_clock_or_kv_override_env_left", scope_env("V342_CLOCK_UTC", "User") is None and scope_env("CLOUDFLARE_API_BASE_URL", "User") is None)
        check("sec_contact_never_in_any_output_or_log", leak == 0, leak); check("sandbox_removed", not sb.root.exists()); ok_all = all(c["ok"] for c in CHECKS)
        res.update(verdict="PASS" if ok_all else "FAIL", checks=len(CHECKS), checks_pass=sum(1 for c in CHECKS if c["ok"]), finished_utc=utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"), detail=CHECKS); RESULT.write_text(json.dumps(res, indent=1), encoding="utf-8")
        print("L2B %s mode=%s checks=%d/%d last_run=%s result=%s puts=%s ledger=%s" % (res["verdict"], res["mode"], res["checks_pass"], res["checks"], res.get("last_run_utc", "-"), res.get("last_result", "-"), res.get("puts", "-"), res.get("ledger_used", "-")), flush=True)
    return 0 if ok_all else 1
if __name__ == "__main__": sys.exit(main())
