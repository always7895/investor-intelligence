#!/usr/bin/env python3
"""Installed V342 SEC-only cycle. Actual scheduled execution, not a preflight stub."""
from __future__ import annotations
import argparse, contextlib, io, json, os, re, shutil, subprocess, sys, time, tomllib, uuid
from datetime import datetime, timezone
from pathlib import Path
import core_primitives as core, ranking_write_policy as write_policy, sealed_product_policy as products, sync_sealed_snapshot_kv as sync
import top20_carry_forward as carry, v342_cadence as cadence, v342_clock as clock, v342_put_ledger as put_ledger, v345_collect as offslot, v345_sec_lock as sec_lock

ROOT = Path(__file__).resolve().parents[1]
RUN_ID = re.compile(r"^\d{8}T\d{6}Z-[0-9a-f]{12}$")
OPTION_BLOBS_MAX, CYCLE_BLOBS_MAX, MARKET_PUTS_MAX = cadence.OPTION_BLOBS, cadence.CYCLE_BLOBS_MAX, cadence.MARKET_PUTS_PER_CYCLE
OPTIONS_STEP_SECONDS, SLOT_BUDGET_SECONDS, TAIL_RESERVE_SECONDS = 1320, 3000, 1000
OPTIONS_MIN_SECONDS, OPTIONS_PUBLISH_DEADLINE_SECONDS = 120, 2300
MACRO_STEP_SECONDS, MACRO_MIN_SECONDS, MACRO_REFRESH_HOURS, OUTCOMES_KEPT = 600, 120, 20, 10
class CycleDenied(RuntimeError): pass

def runtime_root(root: Path | None = None) -> Path:
    root = (root or ROOT).resolve()
    if root != ROOT.resolve() or not (root / "scripts/v342_cadence.py").is_file() or not (root / "config/v342-publication-cadence.json").is_file(): raise CycleDenied("V342_ROOT_INVALID")
    try: core.assert_no_reparse(root, check_file=False)
    except ValueError: raise CycleDenied("V342_ROOT_REPARSE_REFUSED") from None
    return root

def config(root: Path) -> dict:
    try: x = json.loads((root / "config/v342-publication-cadence.json").read_text(encoding="utf-8"))
    except (OSError, ValueError): raise CycleDenied("V342_CADENCE_CONFIG_UNAVAILABLE") from None
    checks = {"schema": "V342_PUBLICATION_CADENCE_V1", "publication_utc_hours": list(cadence.UTC_SLOTS), "max_scheduled_publish_slots_per_utc_day": 3, "max_signed_recovery_slots_per_utc_day": 2,
              "retry_inclusive_puts_per_cycle": cadence.PUTS_PER_CYCLE, "conservative_partition_total_upper_bound": cadence.ACCOUNT_WORST, "minimum_margin": cadence.MARGIN, "utc_day_put_ledger_cap": cadence.PUT_LEDGER_CAP,
              "named_other_partitions_daily_worst": dict(cadence.NAMED_PARTITIONS_WORST), "other_products_partition_limit": cadence.OTHER_PARTITIONS_WORST, "other_products_partition_limit_owner_approval": cadence.OTHER_PARTITIONS_OWNER_APPROVAL}
    if any(x.get(k) != v for k, v in checks.items()) or cadence.proof()["deterministic_partition_worst_case_daily"] != cadence.ACCOUNT_WORST: raise CycleDenied("V342_CADENCE_CONFIG_DRIFT")
    return x

def verify_worker_binding(root: Path) -> None:
    if not (path := root / "cloud/wrangler.v342.production.toml").is_file(): raise CycleDenied("V342_DEPLOYED_WORKER_CONFIG_REQUIRED")
    try:
        with path.open("rb") as s: cfg = tomllib.load(s)
        v, matches = cfg["vars"], [i for i in cfg["kv_namespaces"] if i.get("binding") == "PUBLIC_CACHE"]
        if (cfg.get("main") != "src/v213/v342-production-worker.ts" or len(matches) != 1 or matches[0].get("id") != sync.NS or cfg.get("triggers", {}).get("crons") != ["0 2 * * *", "0 10 * * *", "0 18 * * *", "40 * * * *"]
                or v.get("V342_SEC_ONLY_MODE") != "true" or v.get("GENERAL_QA_ENABLED") != "false" or v.get("FREE_RELAY_ENABLED") != "false"
                or ("V213_LINE_ACCESS_MODE" in v and v["V213_LINE_ACCESS_MODE"] not in ("owner_only", "all_friends")) or ("V21_SCHEDULED_PUSH_ENABLED" in v and v["V21_SCHEDULED_PUSH_ENABLED"] not in ("true", "false"))):
            raise CycleDenied("V342_DEPLOYED_WORKER_BINDING_MISMATCH")
        if v.get("V213_LINE_ACCESS_MODE") == "all_friends" and not any(isinstance(x, dict) and x.get("name") == "V213_FRIEND_QA_GATE" and x.get("class_name") == "V213FriendQaGate" for x in (cfg.get("durable_objects", {}).get("bindings") or [])):
            raise CycleDenied("V342_DEPLOYED_WORKER_BINDING_MISMATCH")
    except (OSError, ValueError, KeyError, TypeError): raise CycleDenied("V342_DEPLOYED_WORKER_CONFIG_INVALID") from None

def invoke_step(cmd: list[str], cwd: Path, *, seconds: int, env: dict | None = None) -> None:
    if subprocess.run(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8", errors="replace", timeout=seconds, **({} if env is None else {"env": env})).returncode: raise CycleDenied("V342_CHILD_STEP_FAILED")

def real_pool(root: Path, now: datetime) -> None:
    try: import dynamic_pool; dynamic_pool.seal_job(root, now)
    except Exception: pass

def real_refresh(root: Path) -> None:
    try:
        with sec_lock.sec_fair_access(root): invoke_step(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(root / "scripts/run_v342_sec_refresh.ps1")], root, seconds=600)
    except sec_lock.SecLockBusy: raise CycleDenied("V342_SEC_LOCK_BUSY") from None

def macro_env() -> dict:
    env = {**os.environ, "PYTHONUTF8": "1"}
    for name in ("SEC_CONTACT_EMAIL", "SEC_CORE_USER_AGENT"):
        if not env.get(name):
            try:
                import winreg
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key: val, _ = winreg.QueryValueEx(key, name)
                if isinstance(val, str) and val: env[name] = val
            except (ImportError, OSError, ValueError): pass
    return env

def real_macro(root: Path, *, seconds: int = MACRO_STEP_SECONDS) -> bool:
    if os.environ.get("V343_OPTIONS_DISABLED") == "1" or os.environ.get("V344_MACRO_DISABLED") == "1": return False
    target = root / "data/v342-macro/industry_rotation_latest.json"
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with sec_lock.sec_fair_access(root, wait_seconds=30):
            invoke_step([sys.executable, "-B", str(root / "scripts/industry_rotation.py"), "--refresh", "--if-older-than-hours", str(MACRO_REFRESH_HOURS), "--output", str(target)], root, seconds=max(1, min(MACRO_STEP_SECONDS, int(seconds))), env=macro_env())
        return target.is_file()
    except (CycleDenied, subprocess.TimeoutExpired, OSError, ValueError): return False

def real_options(root: Path, *, seconds: int = OPTIONS_STEP_SECONDS) -> bool:
    if os.environ.get("V343_OPTIONS_DISABLED") == "1": return False
    target = root / "data/v342-options/market_quotes_options.json"
    try:
        target.parent.mkdir(parents=True, exist_ok=True); target.unlink(missing_ok=True)
        invoke_step([sys.executable, "-B", str(root / "scripts/build_market_quotes_options.py"), "--output", str(target), "--if-older-than-hours", "0"], root, seconds=max(1, min(OPTIONS_STEP_SECONDS, int(seconds))))
        return target.is_file()
    except (CycleDenied, subprocess.TimeoutExpired, OSError, ValueError): return False

def _j(path: Path) -> dict: return json.loads(path.read_text(encoding="utf-8"))
def run_object_count(run: Path) -> int:
    try: return len(_j(run / "objects.json"))
    except (OSError, ValueError): return 0

def fallback_run(root: Path, run: Path) -> Path | None:
    try:
        rel = _j(root / "data/v342-sec-core/output/v342-seal-latest.json").get("fallback_seal_relative")
        other = (root / rel).resolve() if rel is not None else None
        return other if other and root in other.parents and RUN_ID.fullmatch(other.name) and other != run and other.is_dir() else None
    except (OSError, ValueError, TypeError, KeyError): return None

def would_retain_no_change(run: Path) -> bool:
    try:
        objects, pointer = _j(run / "objects.json"), _j(run / "pointer.raw.json")
        if products.parts(objects, pointer)["core_run_id"] != pointer["run_id"]: return False
        cand, prev = carry.ranking_from_objects(objects, pointer), carry.confirmed_snapshot(run.parent)
        return cand is not None and prev is not None and write_policy.publication_due(prev["ranking"], cand, datetime.now(timezone.utc)) == "NO_CHANGE"
    except Exception: return False

def upload_option_blobs(root: Path, run: Path) -> bool:
    blobs = [(k, v) for k, v in _j(run / "objects.json").items() if k.startswith(sync.BLOB_PREFIX)]
    if not blobs: return True
    budget = write_policy.PublicationWriteBudget(sync.LEDGER.with_name("ranking-kv-write-budget.json"))
    res, staged = write_policy.PublicationWriteReservation(budget, {"market": MARKET_PUTS_MAX}), run / ".kv-stage-blobs"
    sync.ACTIVE_PUT_GATE, sync.ACTIVE_WRITE_BUDGET, sync.ACTIVE_WRITE_RESERVATION = put_ledger.PutGate(root), budget, res
    try:
        if not res.authorize(datetime.now(timezone.utc)): return False
        res.select("market"); staged.mkdir(exist_ok=True); ledger = sync.load_ledger()
        for i, (key, body) in enumerate(blobs):
            fp = staged / f"blob-{i}.bin"; fp.write_bytes(body.encode("utf-8"))
            if not sync.client_put(key, fp, sync.BLOB_TTL_SECONDS) or (live := sync.client_get(key)) is None or sync.sha(live) != sync.sha(body): return False
            ledger[key[len(sync.BLOB_PREFIX):]] = time.time()
        sync.save_ledger(ledger); return True
    except (OSError, ValueError, KeyError, TypeError, sync.WriteBudgetUnavailable): return False
    finally: sync.ACTIVE_PUT_GATE = sync.ACTIVE_WRITE_RESERVATION = sync.ACTIVE_WRITE_BUDGET = None; shutil.rmtree(staged, ignore_errors=True)

def real_assemble(root: Path) -> Path:
    for sc in ("scripts/v342_sec_universe.py", "scripts/v342_sec_seal.py"): invoke_step([sys.executable, "-B", str(root / sc)], root, seconds=45)
    try:
        rel = _j(root / "data/v342-sec-core/output/v342-seal-latest.json")["local_seal_relative"]
        if not isinstance(rel, str) or rel.startswith(("/", chr(92))) or ".." in Path(rel).parts: raise ValueError()
        run = (root / rel).resolve()
        if root not in run.parents or not RUN_ID.fullmatch(run.name): raise ValueError()
        return run
    except (OSError, KeyError, ValueError, TypeError): raise CycleDenied("V342_SEAL_NOT_CREATED") from None

def valid_plan(run: Path) -> tuple[dict, str, int]:
    try:
        objects, ptr = _j(run / "objects.json"), (run / "pointer.raw.json").read_text(encoding="utf-8"); pointer = json.loads(ptr)
        if not RUN_ID.fullmatch(str(pointer.get("run_id", ""))) or not (15 <= len(objects) <= 15 + CYCLE_BLOBS_MAX): raise ValueError()
        parts, rank = products.parts(objects, pointer), carry.ranking_from_objects(objects, pointer)
        if set(objects) != set(parts["physical"]) | {f"snapshot:{pointer['run_id']}:{products.SEAL_KEY}"} or rank is None or len(rank.get("records", [])) != 20: raise ValueError()
        rep = json.loads(parts["core"]["v213:top20-report:latest"])
        if rep.get("schema") != "V342_SEC_GROWTH_TOP20_V2" or rep.get("published") is not True or rep.get("publication_status") != "QUALIFIED" or rep.get("records") != rep.get("ranks"): raise ValueError()
        meta, now_utc = rep["coverage"], datetime.now(timezone.utc)
        if any(not 0 <= (now_utc - core.parse_utc_iso(meta[k])).total_seconds() <= 90 * 60 for k in ("sec_identity_retrieved_at", "sec_annual_retrieved_at")): raise ValueError()
        plan = products.write_plan(objects, pointer, {}, now_utc, attempts=3); ranking, market = plan["counts"]["ranking"], plan["counts"]["market"]
        if ranking <= 0 or ranking > cadence.RANKING_PUTS_PER_CYCLE or market > MARKET_PUTS_MAX or (len(objects) == 15 and market != 0) or (len(objects) > 15 and market != (len(objects) - 15) * cadence.RETRY_ATTEMPTS): raise ValueError()
        return objects, ptr, ranking
    except (ValueError, KeyError, TypeError, OSError, OverflowError): raise CycleDenied("V342_SNAPSHOT_PLAN_INVALID") from None

def checked_plan(run: Path) -> int:
    _, _, attempts = valid_plan(run)
    if attempts > cadence.RANKING_PUTS_PER_CYCLE: raise CycleDenied("V342_PLAN_OVER_CADENCE_PER_CYCLE")
    return attempts

def prune_outcomes(folder: Path, keep: int = OUTCOMES_KEPT) -> int:
    found = [p for p in folder.glob("*.json") if re.fullmatch(r"[0-9a-f]{32}\.json", p.name) and p.is_file() and not p.is_symlink()]
    deleted = 0
    for p in sorted(found, key=lambda x: (x.stat().st_mtime, x.name), reverse=True)[keep:]:
        try: p.unlink(); deleted += 1
        except OSError: pass
    return deleted

def actual_sync(root: Path, run: Path) -> dict:
    outcome = root / "data/v342-publication/outcomes" / (uuid.uuid4().hex + ".json"); outcome.parent.mkdir(parents=True, exist_ok=True)
    prune_outcomes(outcome.parent,OUTCOMES_KEPT-1)
    orig, out, err = sys.argv, io.StringIO(), io.StringIO(); sync.ACTIVE_PUT_GATE = put_ledger.PutGate(root)
    try:
        args=["sync_sealed_snapshot_kv.py", "--run-dir", str(run), "--outcome-path", str(outcome)]
        sys.argv = args
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err): code = sync.main()
    finally: sys.argv = orig; sync.ACTIVE_PUT_GATE = None
    try: receipt = json.loads(outcome.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError): raise CycleDenied("V342_SYNC_OUTCOME_UNAVAILABLE") from None
    if code != 0 or receipt.get("status") != "SUCCEEDED" or receipt.get("phase") != "COMPLETE" or receipt.get("pointer_state") != "READBACK_CONFIRMED":
        raise CycleDenied("V342_SYNC_READBACK_NOT_CONFIRMED")
    return {"status": "PUBLISHED_READBACK_CONFIRMED", "objects_verified": receipt.get("objects_verified", 0), "pointer_state": "READBACK_CONFIRMED", "real_sync": True}

def cycle(root: Path | None = None, *, mode: str = "scheduled", now: datetime | None = None) -> dict:
    root = runtime_root(root); config(root); now = cadence.utc(now or clock.now())
    if mode == "recovery": raise CycleDenied("V342_RECOVERY_DISABLED")
    if mode != "scheduled": raise CycleDenied("V342_MODE_INVALID")
    ledger = root / "data/v342-publication/cadence-state.json"
    try: preliminary, _ = cadence.evaluate(cadence.read_state(ledger, now), now, "scheduled")
    except (cadence.CadenceDenied, OSError, ValueError): raise CycleDenied("V342_CADENCE_PREFLIGHT_REJECTED") from None
    if preliminary != "ADMITTED_RESERVED": return {"status": preliminary, "publication_attempted": False, "kv_puts": 0}
    if not put_ledger.enabled(root): raise CycleDenied("V342_PUBLICATION_NOT_ENABLED")
    try: put_ledger.read(put_ledger.ledger_path(root), now)
    except (put_ledger.LedgerDenied, OSError, ValueError): raise CycleDenied("V342_PUT_LEDGER_UNAVAILABLE") from None
    try: decision, _ = cadence.admit(ledger, now, "scheduled", commit=True)
    except (cadence.CadenceDenied, OSError, ValueError): raise CycleDenied("V342_CADENCE_ADMISSION_REFUSED") from None
    if decision != "ADMITTED_RESERVED": raise CycleDenied("V342_CADENCE_ALREADY_SPENT")
    started = time.monotonic(); real_pool(root, now); real_refresh(root)
    if offslot.load_fresh_cache(root, "macro_industry", now) is None and (left := SLOT_BUDGET_SECONDS - TAIL_RESERVE_SECONDS - (time.monotonic() - started)) >= MACRO_MIN_SECONDS:
        try: real_macro(root, seconds=min(MACRO_STEP_SECONDS, int(left)))
        except Exception: pass
    if (left := SLOT_BUDGET_SECONDS - TAIL_RESERVE_SECONDS - (time.monotonic() - started)) >= OPTIONS_MIN_SECONDS: real_options(root, seconds=int(left))
    run = real_assemble(root)
    if not run.is_dir() or root not in run.resolve().parents: raise CycleDenied("V342_STAGED_RUN_OUT_OF_ROOT")
    try: attempts = checked_plan(run)
    except CycleDenied:
        if (other := fallback_run(root, run) if run_object_count(run) > 15 else None) is None: raise
        run = other; attempts = checked_plan(run)
    if cadence.utc(clock.now()).date() != now.date(): raise CycleDenied("V342_SLOT_DAY_CHANGED")
    options_published = False
    if run_object_count(run) > 15:
        if would_retain_no_change(run): pass
        elif time.monotonic() - started <= OPTIONS_PUBLISH_DEADLINE_SECONDS and upload_option_blobs(root,run): options_published = True
        else:
            if (other := fallback_run(root, run)) is None: raise CycleDenied("V342_OPTION_FALLBACK_UNAVAILABLE")
            run = other; attempts = checked_plan(run)
    resp = actual_sync(root, run)
    if resp.get("status") != "PUBLISHED_READBACK_CONFIRMED" or resp.get("pointer_state") != "READBACK_CONFIRMED": raise CycleDenied("V342_POINTER_UNCONFIRMED")
    return {"status": "PUBLISHED_READBACK_CONFIRMED", "publication_attempted": True, "kv_plan_max": attempts, "pointer_state": "READBACK_CONFIRMED", "source": "SEC_ACC_BOUND", "options_published": options_published, "real_sync": bool(resp.get("real_sync", False))}

def main(argv=None) -> int:
    p = argparse.ArgumentParser(); p.add_argument("--runtime-root", type=Path, default=ROOT); p.add_argument("--mode", choices=["scheduled", "recovery"], default="scheduled"); p.add_argument("--preflight-only", action="store_true")
    args = p.parse_args(argv)
    try:
        root = runtime_root(args.runtime_root)
        if args.preflight_only: config(root); val = {"status": "V342_INSTALLED_PREFLIGHT_OK", "executed": False, "kv_puts": 0}
        else: verify_worker_binding(root); val = cycle(root, mode=args.mode)
        print(json.dumps(val, sort_keys=True, separators=(",", ":"))); return 0
    except CycleDenied as e:
        code = str(e); print("V342_SCHEDULED_CYCLE_FAILED" + (" code=" + code if re.fullmatch(r"V342_[A-Z0-9_]{1,60}", code) else ""), file=sys.stderr); return 1
    except (subprocess.TimeoutExpired, OSError, ValueError): print("V342_SCHEDULED_CYCLE_FAILED", file=sys.stderr); return 1
if __name__ == "__main__": sys.exit(main())
