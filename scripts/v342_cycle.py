#!/usr/bin/env python3
from __future__ import annotations; import argparse, contextlib, io, json, os, re, shutil, subprocess, sys, time, tomllib, uuid; from datetime import datetime, timedelta, timezone; from pathlib import Path; import core_primitives as core, ranking_write_policy as write_policy, sync_sealed_snapshot_kv as sync; import ranking_write_policy as carry, v342_cadence as cadence, v342_put_ledger as put_ledger, v345_collect as offslot; products = sec_lock = write_policy; clock = put_ledger.clock; ROOT, RUN_ID = Path(__file__).resolve().parents[1], re.compile(r"^\d{8}T\d{6}Z-[0-9a-f]{12}$"); CYCLE_BLOBS_MAX, MARKET_PUTS_MAX = cadence.CYCLE_BLOBS_MAX, cadence.MARKET_PUTS_PER_CYCLE; POOL_STEP_SECONDS, OPTIONS_STEP_SECONDS, SLOT_BUDGET_SECONDS, TAIL_RESERVE_SECONDS, OPTIONS_MIN_SECONDS, OPTIONS_PUBLISH_DEADLINE_SECONDS = 300, 1320, 3000, 1000, 120, 2300; MACRO_STEP_SECONDS, MACRO_MIN_SECONDS, MACRO_REFRESH_HOURS, OUTCOMES_KEPT = 600, 120, 20, 10; CycleDenied = type("CycleDenied", (RuntimeError,), {}); _req = lambda cond, msg="", cls=CycleDenied: None if cond else (_ for _ in ()).throw(cls(msg)); _deny = lambda fn, exc, msg: core.try_do((lambda: fn()), (lambda: (core.throw(CycleDenied(msg), None), None)[-1]), exc); _opt = lambda fn, default=False, excs=((OSError, ValueError)): core.try_do((lambda: fn()), (lambda: default), excs); runtime_root = lambda root=None: ((root := (root or ROOT).resolve()), _req(root == ROOT.resolve() and (root / "scripts/v342_cadence.py").is_file() and (root / "config/v342-publication-cadence.json").is_file(), "V342_ROOT_INVALID"), _deny(lambda: core.assert_no_reparse(root, check_file=False), ValueError, "V342_ROOT_REPARSE_REFUSED"), root)[-1]; config = lambda root: ((x := _deny(lambda: json.loads((root / "config/v342-publication-cadence.json").read_text(encoding="utf-8")), (OSError, ValueError), "V342_CADENCE_CONFIG_UNAVAILABLE")), (checks := {"schema": "V342_PUBLICATION_CADENCE_V1", "publication_utc_hours": list(cadence.UTC_SLOTS), "max_scheduled_publish_slots_per_utc_day": 3, "max_signed_recovery_slots_per_utc_day": 2, "retry_inclusive_puts_per_cycle": cadence.PUTS_PER_CYCLE, "conservative_partition_total_upper_bound": cadence.ACCOUNT_WORST, "minimum_margin": cadence.MARGIN, "utc_day_put_ledger_cap": cadence.PUT_LEDGER_CAP, "named_other_partitions_daily_worst": dict(cadence.NAMED_PARTITIONS_WORST), "other_products_partition_limit": cadence.OTHER_PARTITIONS_WORST, "other_products_partition_limit_owner_approval": cadence.OTHER_PARTITIONS_OWNER_APPROVAL}), _req(not any(x.get(k) != v for k, v in checks.items()) and cadence.proof()["deterministic_partition_worst_case_daily"] == cadence.ACCOUNT_WORST, "V342_CADENCE_CONFIG_DRIFT"), x)[-1]
def verify_worker_binding(root):
    _req((path := root / "cloud/wrangler.v342.production.toml").is_file(), "V342_DEPLOYED_WORKER_CONFIG_REQUIRED")
    try:
        with path.open("rb") as s: cfg = tomllib.load(s)
        v, matches = cfg["vars"], [i for i in cfg["kv_namespaces"] if i.get("binding") == "PUBLIC_CACHE"]; _req(cfg.get("main") == "src/v213/v342-production-worker.ts" and len(matches) == 1 and matches[0].get("id") == sync.NS and cfg.get("triggers", {}).get("crons") == ["0 2 * * *", "0 10 * * *", "0 18 * * *", "40 * * * *"] and v.get("V342_SEC_ONLY_MODE") == "true" and v.get("GENERAL_QA_ENABLED") == "false" and v.get("FREE_RELAY_ENABLED") == "false" and ("V213_LINE_ACCESS_MODE" not in v or v["V213_LINE_ACCESS_MODE"] in ("owner_only", "all_friends")) and ("V21_SCHEDULED_PUSH_ENABLED" not in v or v["V21_SCHEDULED_PUSH_ENABLED"] in ("true", "false")), "V342_DEPLOYED_WORKER_BINDING_MISMATCH"); _req(v.get("V213_LINE_ACCESS_MODE") != "all_friends" or any(isinstance(x, dict) and x.get("name") == "V213_FRIEND_QA_GATE" and x.get("class_name") == "V213FriendQaGate" for x in (cfg.get("durable_objects", {}).get("bindings") or [])), "V342_DEPLOYED_WORKER_BINDING_MISMATCH")
    except (OSError, ValueError, KeyError, TypeError): raise CycleDenied("V342_DEPLOYED_WORKER_CONFIG_INVALID") from None
invoke_step = lambda cmd, cwd, *, seconds, env=None: _req(subprocess.run(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8", errors="replace", timeout=seconds, **({} if env is None else {"env": env})).returncode == 0, "V342_CHILD_STEP_FAILED")
def real_pool(root, now):
    try: invoke_step([sys.executable, "-B", str(root / "scripts/dynamic_pool.py"), "seal", "--root", str(root)], root, seconds=POOL_STEP_SECONDS)
    except (CycleDenied, subprocess.TimeoutExpired, OSError, ValueError) as e: cadence.append_run_log(root, "pool", "FAILED", type(e).__name__)
def real_refresh(root):
    try:
        with sec_lock.sec_fair_access(root): invoke_step(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(root / "scripts/run_v342_sec_refresh.ps1")], root, seconds=600, env=write_policy.ps_env())
    except sec_lock.SecLockBusy: raise CycleDenied("V342_SEC_LOCK_BUSY") from None
def macro_env():
    env = {**os.environ, "PYTHONUTF8": "1"}
    for name in ("SEC_CONTACT_EMAIL", "SEC_CORE_USER_AGENT"):
        if not env.get(name):
            try:
                import winreg
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key: val, _ = winreg.QueryValueEx(key, name); (env.__setitem__(name, val) if isinstance(val, str) and val else None)
            except (ImportError, OSError, ValueError): pass
    return env
_j = lambda path: json.loads(path.read_text(encoding="utf-8"))
def real_macro(root, *, seconds = MACRO_STEP_SECONDS):
    if os.environ.get("V343_OPTIONS_DISABLED") == "1" or os.environ.get("V344_MACRO_DISABLED") == "1": return False
    try:
        (target := root / "data/v342-macro/industry_rotation_latest.json").parent.mkdir(parents=True, exist_ok=True)
        with sec_lock.sec_fair_access(root, wait_seconds=30): invoke_step([sys.executable, "-B", str(root / "scripts/industry_rotation.py"), "--refresh", "--if-older-than-hours", str(MACRO_REFRESH_HOURS), "--output", str(target)], root, seconds=max(1, min(MACRO_STEP_SECONDS, int(seconds))), env=macro_env())
        return target.is_file()
    except (CycleDenied, subprocess.TimeoutExpired, OSError, ValueError): return False
def real_options(root, *, seconds = OPTIONS_STEP_SECONDS):
    if os.environ.get("V343_OPTIONS_DISABLED") == "1": return False
    def _do():
        (target := root / "data/v342-options/market_quotes_options.json").parent.mkdir(parents=True, exist_ok=True); tmp = target.with_name(target.name + ".tmp"); tmp.unlink(missing_ok=True)
        try: invoke_step([sys.executable, "-B", str(root / "scripts/build_market_quotes_options.py"), "--output", str(tmp), "--if-older-than-hours", "0"], root, seconds=max(1, min(OPTIONS_STEP_SECONDS, int(seconds)))); _req(tmp.is_file(), "V342_CHILD_STEP_FAILED"); os.replace(tmp, target); return True
        finally: tmp.unlink(missing_ok=True)
    return _opt(_do, False, (CycleDenied, subprocess.TimeoutExpired, OSError, ValueError))
run_object_count = lambda run: _opt(lambda: len(_j(run / "objects.json")), 0); fallback_run = lambda root, run: _opt(lambda: other if (rel := _j(root / "data/v342-sec-core/output/v342-seal-latest.json").get("fallback_seal_relative")) is not None and (other := (root / rel).resolve()) and root in other.parents and RUN_ID.fullmatch(other.name) and other != run and other.is_dir() else None, None, (OSError, ValueError, TypeError, KeyError))
def would_retain_no_change(run): return _opt(lambda: (detail := products.parts(objects := _j(run / "objects.json"), pointer := _j(run / "pointer.raw.json")))["core_run_id"] == pointer["run_id"] and (cand := carry.ranking_from_objects(objects, pointer)) is not None and (prev := carry.confirmed_snapshot(run.parent)) is not None and write_policy.publication_due(prev["ranking"], cand, datetime.now(timezone.utc) + timedelta(seconds=SLOT_BUDGET_SECONDS)) == "NO_CHANGE" and not products.options_restored(detail, prev), False, Exception)
def upload_option_blobs(root, run):
    if not (blobs := [(k, v) for k, v in _j(run / "objects.json").items() if k.startswith(sync.BLOB_PREFIX)]): return True
    budget = write_policy.PublicationWriteBudget(sync.LEDGER.with_name("ranking-kv-write-budget.json")); res, staged = write_policy.PublicationWriteReservation(budget, {"market": MARKET_PUTS_MAX}), run / ".kv-stage-blobs"; sync.ACTIVE_PUT_GATE, sync.ACTIVE_WRITE_BUDGET, sync.ACTIVE_WRITE_RESERVATION = put_ledger.PutGate(root), budget, res
    try:
        if not res.authorize(datetime.now(timezone.utc)): return False
        res.select("market"); staged.mkdir(exist_ok=True); ledger, now_ts = sync.load_ledger(), time.time()
        for i, (key, body) in enumerate(blobs):
            # content-addressed blob still live for over half its TTL
            if isinstance(at := ledger.get(key[len(sync.BLOB_PREFIX):]), (int, float)) and 0 <= now_ts - at < 0.5 * sync.BLOB_TTL_SECONDS: continue
            (fp := staged / f"blob-{i}.bin").write_bytes(body.encode("utf-8"))
            if not sync.client_put(key, fp, sync.BLOB_TTL_SECONDS) or (live := sync.client_get(key)) is None or sync.sha(live) != sync.sha(body): return False
            ledger[key[len(sync.BLOB_PREFIX):]] = time.time()
        sync.save_ledger(ledger); return True
    except (OSError, ValueError, KeyError, TypeError, sync.WriteBudgetUnavailable): return False
    finally: sync.ACTIVE_PUT_GATE = sync.ACTIVE_WRITE_RESERVATION = sync.ACTIVE_WRITE_BUDGET = None; shutil.rmtree(staged, ignore_errors=True)
real_assemble = lambda root: ([invoke_step([sys.executable, "-B", str(root / sc)], root, seconds=45) for sc in ("scripts/v342_sec_seal.py",)], _deny(lambda: (_req(isinstance(rel := _j(root / "data/v342-sec-core/output/v342-seal-latest.json")["local_seal_relative"], str) and not rel.startswith(("/", chr(92))) and ".." not in Path(rel).parts, "", ValueError), _req(root in (run := (root / rel).resolve()).parents and RUN_ID.fullmatch(run.name), "", ValueError), run)[2], (OSError, KeyError, ValueError, TypeError), "V342_SEAL_NOT_CREATED"))[-1]
def valid_plan(run):
    def _chk(): objects, ptr = _j(run / "objects.json"), (run / "pointer.raw.json").read_text(encoding="utf-8"); pointer = json.loads(ptr); _req(RUN_ID.fullmatch(str(pointer.get("run_id", ""))) and 15 <= len(objects) <= 15 + CYCLE_BLOBS_MAX, "", ValueError); parts, rank = products.parts(objects, pointer), carry.ranking_from_objects(objects, pointer); _req(set(objects) == set(parts["physical"]) | {f"snapshot:{pointer['run_id']}:{products.SEAL_KEY}"} and rank is not None and len(rank.get("records", [])) == 20, "", ValueError); rep = json.loads(parts["core"]["v213:top20-report:latest"]); _req(rep.get("schema") == "V342_SEC_GROWTH_TOP20_V2" and rep.get("published") is True and rep.get("publication_status") == "QUALIFIED" and rep.get("records") == rep.get("ranks"), "", ValueError); meta, now_utc = rep["coverage"], datetime.now(timezone.utc); _req(all(0 <= (now_utc - core.parse_utc_iso(meta[k])).total_seconds() <= 90 * 60 for k in ("sec_identity_retrieved_at", "sec_annual_retrieved_at")), "", ValueError); plan = products.write_plan(objects, pointer, {}, now_utc, attempts=3); ranking, market = plan["counts"]["ranking"], plan["counts"]["market"]; _req(0 < ranking <= cadence.RANKING_PUTS_PER_CYCLE and market <= MARKET_PUTS_MAX and (market == 0 if len(objects) == 15 else market == (len(objects) - 15) * cadence.RETRY_ATTEMPTS), "", ValueError); return objects, ptr, ranking
    return _deny(_chk, (ValueError, KeyError, TypeError, OSError, OverflowError), "V342_SNAPSHOT_PLAN_INVALID")
def checked_plan(run): _, _, attempts = valid_plan(run); _req(attempts <= cadence.RANKING_PUTS_PER_CYCLE, "V342_PLAN_OVER_CADENCE_PER_CYCLE"); return attempts
prune_outcomes = lambda folder, keep=OUTCOMES_KEPT: sum(_opt(lambda p=p: (p.unlink(), 1)[1], 0, OSError) for p in sorted([p for p in folder.glob("*.json") if re.fullmatch(r"[0-9a-f]{32}\.json", p.name) and p.is_file() and not p.is_symlink()], key=lambda x: (x.stat().st_mtime, x.name), reverse=True)[keep:])
def actual_sync(root, run):
    outcome = root / "data/v342-publication/outcomes" / (uuid.uuid4().hex + ".json"); outcome.parent.mkdir(parents=True, exist_ok=True); prune_outcomes(outcome.parent,OUTCOMES_KEPT-1); orig, out, err = sys.argv, io.StringIO(), io.StringIO(); sync.ACTIVE_PUT_GATE = put_ledger.PutGate(root)
    try:
        args=["sync_sealed_snapshot_kv.py", "--run-dir", str(run), "--outcome-path", str(outcome)]; sys.argv = args
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err): code = sync.main()
    finally: sys.argv = orig; sync.ACTIVE_PUT_GATE = None
    receipt = _deny(lambda: json.loads(outcome.read_text(encoding="utf-8")), (OSError, ValueError, TypeError), "V342_SYNC_OUTCOME_UNAVAILABLE"); return {"status": "RETAINED_LAST_GOOD", "retention_reason": "NO_CHANGE", "objects_verified": 0, "pointer_state": "READBACK_CONFIRMED", "real_sync": False} if (code == 0 and receipt.get("status") == "RETAINED_LAST_GOOD" and receipt.get("phase") == "COMPLETE" and receipt.get("retention_reason") == "NO_CHANGE") else (_req(code == 0 and receipt.get("status") == "SUCCEEDED" and receipt.get("phase") == "COMPLETE" and receipt.get("pointer_state") == "READBACK_CONFIRMED", "V342_SYNC_READBACK_NOT_CONFIRMED"), {"status": "PUBLISHED_READBACK_CONFIRMED", "objects_verified": receipt.get("objects_verified", 0), "pointer_state": "READBACK_CONFIRMED", "real_sync": True})[-1]
def cycle(root = None, *, mode = "scheduled", now = None):
    root = runtime_root(root); config(root); now = cadence.utc(now or clock.now()); _req(mode != "recovery", "V342_RECOVERY_DISABLED"); _req(mode == "scheduled", "V342_MODE_INVALID"); ledger = root / "data/v342-publication/cadence-state.json"; preliminary, _ = _deny(lambda: cadence.evaluate(cadence.read_state(ledger, now), now, "scheduled"), (cadence.CadenceDenied, OSError, ValueError), "V342_CADENCE_PREFLIGHT_REJECTED")
    if preliminary not in cadence.ADMITTED: return {"status": preliminary, "publication_attempted": False, "kv_puts": 0}
    if preliminary == "ADMITTED_CATCHUP" and not _opt(lambda: (put_ledger.enabled(root), put_ledger.read(put_ledger.ledger_path(root), now))[0], False, (put_ledger.LedgerDenied, OSError, ValueError)): return {"status": "CATCHUP_SKIPPED_PUBLICATION_UNAVAILABLE", "publication_attempted": False, "kv_puts": 0}  # no hourly retry storm while publication is off or the put ledger unreadable
    _req(put_ledger.enabled(root), "V342_PUBLICATION_NOT_ENABLED"); _deny(lambda: put_ledger.read(put_ledger.ledger_path(root), now), (put_ledger.LedgerDenied, OSError, ValueError), "V342_PUT_LEDGER_UNAVAILABLE"); decision, _ = _deny(lambda: cadence.admit(ledger, now, "scheduled", commit=True), (cadence.CadenceDenied, OSError, ValueError), "V342_CADENCE_ADMISSION_REFUSED"); _req(decision in cadence.ADMITTED, "V342_CADENCE_ALREADY_SPENT"); started = time.monotonic(); real_pool(root, now); real_refresh(root); _opt(lambda: real_macro(root, seconds=min(MACRO_STEP_SECONDS, int(left))), False, Exception) if (offslot.load_fresh_cache(root, "macro_industry", now) is None and (left := SLOT_BUDGET_SECONDS - TAIL_RESERVE_SECONDS - (time.monotonic() - started)) >= MACRO_MIN_SECONDS) else None; real_options(root, seconds=int(left)) if ((left := SLOT_BUDGET_SECONDS - TAIL_RESERVE_SECONDS - (time.monotonic() - started)) >= OPTIONS_MIN_SECONDS) else None; run = real_assemble(root); _req(run.is_dir() and root in run.resolve().parents, "V342_STAGED_RUN_OUT_OF_ROOT"); fell_back = False
    try: attempts = checked_plan(run)
    except CycleDenied:
        if (other := fallback_run(root, run) if run_object_count(run) > 15 else None) is None: raise
        run = other; attempts = checked_plan(run); fell_back = True
    _req(cadence.utc(clock.now()).date() == now.date(), "V342_SLOT_DAY_CHANGED"); options_published = False
    if run_object_count(run) > 15 and not fell_back:
        if would_retain_no_change(run): pass
        elif time.monotonic() - started <= OPTIONS_PUBLISH_DEADLINE_SECONDS and upload_option_blobs(root,run): options_published = True
        else: _req((other := fallback_run(root, run)) is not None, "V342_OPTION_FALLBACK_UNAVAILABLE"); run = other; attempts = checked_plan(run)
    resp = actual_sync(root, run); _req(resp.get("status") in ("PUBLISHED_READBACK_CONFIRMED", "RETAINED_LAST_GOOD") and resp.get("pointer_state") == "READBACK_CONFIRMED", "V342_POINTER_UNCONFIRMED"); return {"status": resp["status"], "publication_attempted": True, "kv_plan_max": attempts, "pointer_state": "READBACK_CONFIRMED", "source": "SEC_ACC_BOUND", "options_published": options_published, "real_sync": bool(resp.get("real_sync", False))}
def main(argv=None):
    p = argparse.ArgumentParser(); [p.add_argument(*a, **kw) for a, kw in ((("--runtime-root",), {"type": Path, "default": ROOT}), (("--mode",), {"choices": ["scheduled", "recovery"], "default": "scheduled"}), (("--preflight-only",), {"action": "store_true"}))]; args = p.parse_args(argv); root = None
    try: root = runtime_root(args.runtime_root); val = (config(root), {"status": "V342_INSTALLED_PREFLIGHT_OK", "executed": False, "kv_puts": 0})[1] if args.preflight_only else (verify_worker_binding(root), cycle(root, mode=args.mode))[1]; print(json.dumps(val, sort_keys=True, separators=(",", ":"))); (None if args.preflight_only else cadence.append_run_log(root, "cycle", "OK", str(val.get("status", "")))); return 0
    except CycleDenied as e: code = str(e); print("V342_SCHEDULED_CYCLE_FAILED" + (" code=" + code if re.fullmatch(r"V342_[A-Z0-9_]{1,60}", code) else ""), file=sys.stderr); (cadence.append_run_log(root, "cycle", "FAILED", code if re.fullmatch(r"V342_[A-Z0-9_]{1,60}", code) else "") if root is not None else None); return 1
    except (subprocess.TimeoutExpired, OSError, ValueError) as e: print("V342_SCHEDULED_CYCLE_FAILED", file=sys.stderr); (cadence.append_run_log(root, "cycle", "FAILED", type(e).__name__) if root is not None else None); return 1
    except Exception as e: (cadence.append_run_log(root, "cycle", "CRASHED", type(e).__name__) if root is not None else None); raise
sys.exit(main()) if (__name__ == "__main__") else None
