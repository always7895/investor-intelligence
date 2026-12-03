#!/usr/bin/env python3
"""Installed V342 SEC-only cycle. Actual scheduled execution, not a preflight stub.

The trusted Windows schedule launches run_production_sealed_refresh.ps1 with
-V342SecOnly. This process runs the real B8.2 12-step SEC adapter, the SEC
growth report and the original v213 seal, commits the B37 nonrefundable cadence
BEFORE any PUT, then runs the unchanged sync implementation in-process.
There is no signed allowance: safety is the cadence ledger, a durable UTC-day
PUT ledger reserved before every PUT launch, and an installer-written enable
file (scripts/v342_put_ledger.py). Recovery mode is disabled in v3.4.2.
No generic model, free relay, broker or LINE call exists in this publisher.

There are no production-reachable injection points: tests patch module functions
and the only environment seam is the clock (v342_clock). Never display raw
CLI/error streams, credentials or IDs.
"""
from __future__ import annotations
import argparse
import contextlib
import tomllib
import io
import json
import os
import re
import subprocess
import sys
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path

import ranking_write_policy as write_policy
import sealed_product_policy as products
import top20_carry_forward as carry
import v342_cadence as cadence
import v342_clock as clock
import v342_put_ledger as put_ledger
import v345_collect as offslot
import v345_sec_lock as sec_lock
import sync_sealed_snapshot_kv as sync
import time

ROOT=Path(__file__).resolve().parents[1]
RUN_ID=re.compile(r"^\d{8}T\d{6}Z-[0-9a-f]{12}$")
OPTION_BLOBS_MAX=cadence.OPTION_BLOBS            # up to three options shards plus the coverage object
CYCLE_BLOBS_MAX=cadence.CYCLE_BLOBS_MAX          # active non-ranking blobs per cycle (options + view models + price shards)
MARKET_PUTS_MAX=cadence.MARKET_PUTS_PER_CYCLE    # non-ranking blobs, retry inclusive (market/other partition)
OPTIONS_STEP_SECONDS=1320
# Hard slot time budget (V343-R2). The scheduled task limit is 55 min (3300 s); refresh (600 s) + options (1320 s) +
# assemble (90 s) alone is 2010 s, so the budget bounds the optional work: the options step gets only what is left
# after reserving TAIL_RESERVE_SECONDS for assemble, blob upload and the sync with its retries, and option blobs are
# uploaded only while the elapsed time is below OPTIONS_PUBLISH_DEADLINE_SECONDS (else the SEC-only seal is published).
SLOT_BUDGET_SECONDS=3000
TAIL_RESERVE_SECONDS=1000
OPTIONS_MIN_SECONDS=120
OPTIONS_PUBLISH_DEADLINE_SECONDS=2300
# V344: the macro industry rotation runs before the options step inside the same slot budget. It only ever shortens the options
# step (options get what is left), and a missing or failed rotation seals the honest hold body (never blocks the SEC seal).
MACRO_STEP_SECONDS=600
MACRO_MIN_SECONDS=120
MACRO_REFRESH_HOURS=20
class CycleDenied(RuntimeError):pass

def runtime_root(root:Path|None=None)->Path:
    # A copied candidate is an installable root in its OWN directory. Config
    # operands cannot redirect writes to arbitrary sibling or shared runtime.
    root=(root or ROOT).resolve()
    if root!=ROOT.resolve() or not (root/"scripts/v342_cadence.py").is_file() or not (
        root/"config/v342-publication-cadence.json").is_file():
        raise CycleDenied("V342_ROOT_INVALID")
    for part in (root,*root.parents):
        if part.is_symlink() or getattr(part,"is_junction",lambda:False)():
            raise CycleDenied("V342_ROOT_REPARSE_REFUSED")
    return root

def config(root:Path)->dict:
    try:
        x=json.loads((root/"config/v342-publication-cadence.json").read_text(encoding="utf-8"))
    except (OSError,ValueError):
        raise CycleDenied("V342_CADENCE_CONFIG_UNAVAILABLE") from None
    proof=cadence.proof()
    if (x.get("schema")!="V342_PUBLICATION_CADENCE_V1" or
        x.get("publication_utc_hours")!=list(cadence.UTC_SLOTS) or
        x.get("max_scheduled_publish_slots_per_utc_day")!=3 or
        x.get("max_signed_recovery_slots_per_utc_day")!=2 or
        x.get("retry_inclusive_puts_per_cycle")!=cadence.PUTS_PER_CYCLE or
        x.get("conservative_partition_total_upper_bound")!=cadence.ACCOUNT_WORST or
        x.get("minimum_margin")!=cadence.MARGIN or
        x.get("utc_day_put_ledger_cap")!=cadence.PUT_LEDGER_CAP or
        x.get("named_other_partitions_daily_worst")!=dict(cadence.NAMED_PARTITIONS_WORST) or
        x.get("other_products_partition_limit")!=cadence.OTHER_PARTITIONS_WORST or
        x.get("other_products_partition_limit_owner_approval")!=cadence.OTHER_PARTITIONS_OWNER_APPROVAL or
        proof["deterministic_partition_worst_case_daily"]!=cadence.ACCOUNT_WORST):
        raise CycleDenied("V342_CADENCE_CONFIG_DRIFT")
    return x

def verify_worker_binding(root:Path)->None:
    """Production-only source-root check against the deployed Worker KV binding.

    The Worker must read the exact original public namespace the signed
    B8.2 publisher writes. No namespace value or credential is ever logged.
    """
    path=root/"cloud/wrangler.v342.production.toml"
    if not path.is_file():
        raise CycleDenied("V342_DEPLOYED_WORKER_CONFIG_REQUIRED")
    try:
        with path.open("rb") as stream:
            cfg=tomllib.load(stream)
        vars=cfg["vars"]
        namespaces=cfg["kv_namespaces"]
        matches=[item for item in namespaces if item.get("binding")=="PUBLIC_CACHE"]
        # v3.5.8: exactly the 3 slot crons plus the heartbeat cron (account limit 5); a 3-cron render would silently drop the heartbeat
        required_crons=["0 2 * * *","0 10 * * *","0 18 * * *","40 * * * *"]
        if (cfg.get("main")!="src/v213/v342-production-worker.ts" or
            len(matches)!=1 or matches[0].get("id")!=sync.NS or
            cfg.get("triggers",{}).get("crons")!=required_crons or
            vars.get("V342_SEC_ONLY_MODE")!="true" or
            vars.get("GENERAL_QA_ENABLED")!="false" or
            vars.get("FREE_RELAY_ENABLED")!="false"):
            raise CycleDenied("V342_DEPLOYED_WORKER_BINDING_MISMATCH")
        # The deploy tooling preserves the private access mode and the existing
        # scheduled-push toggle verbatim (presence AND value). Accept exactly
        # the preserved states: access mode absent | owner_only | all_friends,
        # push flag absent | "true" | "false". Anything else is a mismatch.
        # all_friends additionally requires the friend DO binding that the
        # Worker needs to admit friends (same rule as make_worker_config).
        if "V213_LINE_ACCESS_MODE" in vars and vars["V213_LINE_ACCESS_MODE"] not in ("owner_only","all_friends"):
            raise CycleDenied("V342_DEPLOYED_WORKER_BINDING_MISMATCH")
        if "V21_SCHEDULED_PUSH_ENABLED" in vars and vars["V21_SCHEDULED_PUSH_ENABLED"] not in ("true","false"):
            raise CycleDenied("V342_DEPLOYED_WORKER_BINDING_MISMATCH")
        if vars.get("V213_LINE_ACCESS_MODE")=="all_friends":
            bindings=cfg.get("durable_objects",{}).get("bindings",[])
            if not isinstance(bindings,list) or not any(
                isinstance(x,dict) and x.get("name")=="V213_FRIEND_QA_GATE"
                and x.get("class_name")=="V213FriendQaGate" for x in bindings):
                raise CycleDenied("V342_DEPLOYED_WORKER_BINDING_MISMATCH")
    except (OSError,ValueError,KeyError,TypeError):
        raise CycleDenied("V342_DEPLOYED_WORKER_CONFIG_INVALID") from None

def invoke_step(cmd:list[str],cwd:Path,*,seconds:int,env:dict|None=None)->None:
    # No raw stderr, stdout, system/user path or source data is exposed.
    extra={} if env is None else {"env":env}
    result=subprocess.run(cmd,cwd=cwd,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                          encoding="utf-8",errors="replace",timeout=seconds,**extra)
    if result.returncode:
        raise CycleDenied("V342_CHILD_STEP_FAILED")

def real_pool(root:Path,now:datetime)->None:
    """v3.5.9: the dynamic pool (scripts/dynamic_pool.py): the 01:00Z slot moves it by one trading day, the 09:00Z and 17:00Z slots refresh its numbers. A failure keeps the last
    sealed pool (best effort by contract: no pool defect blocks the SEC seal)."""
    try:
        import dynamic_pool
        dynamic_pool.seal_job(root,now)
    except Exception:
        pass

def real_refresh(root:Path)->None:
    command=["powershell.exe","-NoProfile","-NonInteractive","-ExecutionPolicy","Bypass",
             "-File",str(root/"scripts/run_v342_sec_refresh.ps1")]
    # R1-F4: the SEC refresh holds the shared SEC fair-access lock (also taken by the off-slot collector) for the whole step.
    try:
        with sec_lock.sec_fair_access(root):
            invoke_step(command,root,seconds=600)
    except sec_lock.SecLockBusy:
        raise CycleDenied("V342_SEC_LOCK_BUSY") from None

def macro_env()->dict:
    """Environment of the macro step: the SEC contact variables fall back to the Windows user scope (the SEC refresh script
    does the same); the SEC network guard stays confined to the SEC refresh PowerShell child process."""
    env=dict(os.environ)
    env["PYTHONUTF8"]="1"
    for name in ("SEC_CONTACT_EMAIL","SEC_CORE_USER_AGENT"):
        if not env.get(name):
            try:
                import winreg
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER,"Environment") as key:
                    value,_=winreg.QueryValueEx(key,name)
                if isinstance(value,str) and value:env[name]=value
            except (ImportError,OSError,ValueError):pass
    return env

def real_macro(root:Path,*,seconds:int=MACRO_STEP_SECONDS)->bool:
    """V344 best-effort macro industry rotation (BLS PPI + SEC XBRL frames + TWSE/TPEx monthly revenue) for the macro product.

    Runs only inside the publication slot, as its own subprocess WITHOUT the SEC network guard (BLS and TWSE are not guarded
    hosts), with a hard timeout. The rotation file is refreshed at most every MACRO_REFRESH_HOURS (public-data fair access);
    a failed refresh keeps the last good file (the seal step ignores a file older than the rotation limit). Any failure is
    swallowed: the SEC seal never depends on it. No stream, key or path is exposed."""
    # The only switches besides the clock; both can only TIGHTEN (skip the step). The offline harness sets
    # V343_OPTIONS_DISABLED so no test ever reaches a network source; production sets neither.
    if os.environ.get("V343_OPTIONS_DISABLED")=="1" or os.environ.get("V344_MACRO_DISABLED")=="1":return False
    target=root/"data/v342-macro/industry_rotation_latest.json"
    try:
        target.parent.mkdir(parents=True,exist_ok=True)
        with sec_lock.sec_fair_access(root,wait_seconds=30):      # R1-F4: same shared SEC lock; busy = best effort skip
            invoke_step([sys.executable,"-B",str(root/"scripts/industry_rotation.py"),"--refresh",
                         "--if-older-than-hours",str(MACRO_REFRESH_HOURS),"--output",str(target)],root,
                        seconds=max(1,min(MACRO_STEP_SECONDS,int(seconds))),env=macro_env())
        return target.is_file()
    except (CycleDenied,subprocess.TimeoutExpired,OSError,ValueError):
        return False

def real_options(root:Path,*,seconds:int=OPTIONS_STEP_SECONDS)->bool:
    """V343 best-effort option observations (Yahoo, Nasdaq Nordic/US, Alpha Vantage fallback) for option cards only.

    Runs only inside the publication slot, as a separate process WITHOUT the SEC network guard (the guard stays on
    for every SEC step). Any failure is swallowed: Top20 never depends on it. No stream, key or path is exposed."""
    # The only environment switch besides the clock, and it can only TIGHTEN (skip the step): the offline
    # test harness sets it so no test ever reaches an option source. Production never sets it.
    if os.environ.get("V343_OPTIONS_DISABLED")=="1":return False
    target=root/"data/v342-options/market_quotes_options.json"
    try:
        target.parent.mkdir(parents=True,exist_ok=True)
        target.unlink(missing_ok=True)
        invoke_step([sys.executable,"-B",str(root/"scripts/build_market_quotes_options.py"),
                     "--output",str(target),"--if-older-than-hours","0"],root,seconds=max(1,min(OPTIONS_STEP_SECONDS,int(seconds))))
        return target.is_file()
    except (CycleDenied,subprocess.TimeoutExpired,OSError,ValueError):
        return False

def run_object_count(run:Path)->int:
    try:return len(json.loads((run/"objects.json").read_text(encoding="utf-8")))
    except (OSError,ValueError):return 0

def fallback_run(root:Path,run:Path)->Path|None:
    """SEC-only 15-object sibling seal written next to a 17-to-19-object seal, or None."""
    try:
        info=json.loads((root/"data/v342-sec-core/output/v342-seal-latest.json").read_text(encoding="utf-8"))
        relative=info.get("fallback_seal_relative")
        if relative is None:return None
        other=(root/relative).resolve()
        if root not in other.parents or not RUN_ID.fullmatch(other.name) or other==run:return None
        return other if other.is_dir() else None
    except (OSError,ValueError,TypeError,KeyError):
        return None

def would_retain_no_change(run:Path)->bool:
    """True when the in-process sync is certain to retain the last good snapshot as NO_CHANGE (zero PUTs).
    Mirrors the sync's own decision (same previous snapshot, same candidate, same publication_due): the blob-first
    upload must not spend PUTs on view-model / option blobs whose digests changed with the seal clock when the
    ranking itself is unchanged inside the heartbeat window. Any doubt returns False (blobs are uploaded as before)."""
    try:
        objects=json.loads((run/"objects.json").read_text(encoding="utf-8"))
        pointer=json.loads((run/"pointer.raw.json").read_text(encoding="utf-8"))
        parts=products.parts(objects,pointer)
        if parts["core_run_id"]!=pointer["run_id"]:return False
        candidate=carry.ranking_from_objects(objects,pointer)
        previous=carry.confirmed_snapshot(run.parent)
        if candidate is None or previous is None:return False
        return write_policy.publication_due(previous["ranking"],candidate,datetime.now(timezone.utc))=="NO_CHANGE"
    except Exception:
        return False

def upload_option_blobs(root:Path,run:Path)->bool:
    """Blob-first: PUT and read back the option blobs under the market partition only, record them in the blob
    ledger so the main sync reuses them (still read back live). False = nothing was relied upon; drop them."""
    objects=json.loads((run/"objects.json").read_text(encoding="utf-8"))
    blobs=[(k,v) for k,v in objects.items() if k.startswith(sync.BLOB_PREFIX)]
    if not blobs:return True
    budget=write_policy.PublicationWriteBudget(sync.LEDGER.with_name("ranking-kv-write-budget.json"))
    reservation=write_policy.PublicationWriteReservation(budget,{"market":MARKET_PUTS_MAX})
    staged=run/".kv-stage-blobs"
    gate=put_ledger.PutGate(root)
    sync.ACTIVE_PUT_GATE=gate
    sync.ACTIVE_WRITE_BUDGET=budget
    sync.ACTIVE_WRITE_RESERVATION=reservation
    try:
        if not reservation.authorize(datetime.now(timezone.utc)):return False
        reservation.select("market")
        staged.mkdir(exist_ok=True)
        ledger=sync.load_ledger()
        for index,(key,body) in enumerate(blobs):
            fp=staged/("blob-%d.bin"%index)
            fp.write_bytes(body.encode("utf-8"))
            if not sync.client_put(key,fp,sync.BLOB_TTL_SECONDS):return False
            live=sync.client_get(key)
            if live is None or sync.sha(live)!=sync.sha(body):return False
            ledger[key[len(sync.BLOB_PREFIX):]]=time.time()
        sync.save_ledger(ledger)
        return True
    except (OSError,ValueError,KeyError,TypeError,sync.WriteBudgetUnavailable):
        return False
    finally:
        sync.ACTIVE_PUT_GATE=None
        sync.ACTIVE_WRITE_RESERVATION=None
        sync.ACTIVE_WRITE_BUDGET=None
        shutil.rmtree(staged,ignore_errors=True)

def real_assemble(root:Path)->Path:
    invoke_step([sys.executable,"-B",str(root/"scripts/v342_sec_universe.py")],root,seconds=45)
    invoke_step([sys.executable,"-B",str(root/"scripts/v342_sec_seal.py")],root,seconds=45)
    last=root/"data/v342-sec-core/output/v342-seal-latest.json"
    try:
        info=json.loads(last.read_text(encoding="utf-8"))
        relative=info["local_seal_relative"]
        if not isinstance(relative,str) or relative.startswith(("/",chr(92))) or ".." in Path(relative).parts:
            raise ValueError()
        run=(root/relative).resolve()
        if root not in run.parents or not RUN_ID.fullmatch(run.name):raise ValueError()
        return run
    except (OSError,KeyError,ValueError,TypeError):
        raise CycleDenied("V342_SEAL_NOT_CREATED") from None

def valid_plan(run:Path)->tuple[dict,str,int]:
    try:
        objects=json.loads((run/"objects.json").read_text(encoding="utf-8"))
        ptr=(run/"pointer.raw.json").read_text(encoding="utf-8")
        pointer=json.loads(ptr)
        if not RUN_ID.fullmatch(str(pointer.get("run_id",""))) or not (15<=len(objects)<=15+CYCLE_BLOBS_MAX):
            raise ValueError()
        parts=products.parts(objects,pointer)
        seal_key=f"snapshot:{pointer['run_id']}:{products.SEAL_KEY}"
        if set(objects)!=set(parts["physical"])|{seal_key}:
            raise ValueError()
        rank=carry.ranking_from_objects(objects,pointer)
        if rank is None or len(rank.get("records",[]))!=20:raise ValueError()
        report=json.loads(parts["core"]["v213:top20-report:latest"])
        if(report.get("schema")!="V342_SEC_GROWTH_TOP20_V2" or
           report.get("published") is not True or report.get("publication_status")!="QUALIFIED" or
           report.get("records")!=report.get("ranks")):
            raise ValueError()
        meta=report["coverage"]
        age=datetime.now(timezone.utc)
        # Production has no clock bypass. Independently acquired SEC evidence
        # must be within 90 minutes; a new seal clock cannot redate SEC evidence.
        for key in ("sec_identity_retrieved_at","sec_annual_retrieved_at"):
            source=datetime.fromisoformat(meta[key].replace("Z","+00:00"))
            if not 0 <= (age-source).total_seconds() <= 90*60:raise ValueError()
        plan=products.write_plan(objects,pointer,{},datetime.now(timezone.utc),attempts=3)
        # Partitions are checked separately: ranking keeps the v3.4.2 bound; the option blobs (market) add at most 12 retry-inclusive PUTs.
        ranking,market=plan["counts"]["ranking"],plan["counts"]["market"]
        if (ranking<=0 or ranking>cadence.RANKING_PUTS_PER_CYCLE or market>MARKET_PUTS_MAX or
            (len(objects)==15 and market!=0) or (len(objects)>15 and market!=(len(objects)-15)*cadence.RETRY_ATTEMPTS)):
            raise ValueError()
        return objects,ptr,ranking
    except (ValueError,KeyError,TypeError,OSError,OverflowError):
        raise CycleDenied("V342_SNAPSHOT_PLAN_INVALID") from None

def checked_plan(run:Path)->int:
    _,_,attempts=valid_plan(run)
    if attempts>cadence.RANKING_PUTS_PER_CYCLE:
        raise CycleDenied("V342_PLAN_OVER_CADENCE_PER_CYCLE")
    return attempts

OUTCOMES_KEPT=10     # v3.5.8: sync outcome receipts kept per runtime (L1 reads the newest); the cycle wrote one per publication and nothing deleted them
def prune_outcomes(folder:Path,keep:int=OUTCOMES_KEPT)->int:
    """Delete all but the newest `keep` receipts named <32 hex>.json (regular files, never links); a locked file is left for the next run."""
    found=[p for p in folder.glob("*.json") if re.fullmatch(r"[0-9a-f]{32}\.json",p.name) and p.is_file() and not p.is_symlink()]
    deleted=0
    for p in sorted(found,key=lambda x:(x.stat().st_mtime,x.name),reverse=True)[keep:]:
        try:p.unlink();deleted+=1
        except OSError:pass
    return deleted

def actual_sync(root:Path,run:Path)->dict:
    # IN-PROCESS unchanged sync; its PUT launches are gated by the enable file and
    # the durable UTC-day PUT ledger (no signed allowance exists in v3.4.2).
    outcome=root/"data/v342-publication/outcomes"/(uuid.uuid4().hex+".json")
    outcome.parent.mkdir(parents=True,exist_ok=True)
    prune_outcomes(outcome.parent,OUTCOMES_KEPT-1)   # the receipt about to be written is the 10th
    args=["sync_sealed_snapshot_kv.py","--run-dir",str(run),"--outcome-path",str(outcome)]
    original=sys.argv
    out=io.StringIO();err=io.StringIO()
    sync.ACTIVE_PUT_GATE=put_ledger.PutGate(root)
    try:
        sys.argv=args
        with contextlib.redirect_stdout(out),contextlib.redirect_stderr(err):
            code=sync.main()
    finally:
        sys.argv=original
        sync.ACTIVE_PUT_GATE=None
    try:
        receipt=json.loads(outcome.read_text(encoding="utf-8"))
    except (OSError,ValueError,TypeError):
        raise CycleDenied("V342_SYNC_OUTCOME_UNAVAILABLE") from None
    if code!=0 or receipt.get("status")!="SUCCEEDED" or receipt.get("phase")!="COMPLETE" or (
       receipt.get("pointer_state")!="READBACK_CONFIRMED"):
        raise CycleDenied("V342_SYNC_READBACK_NOT_CONFIRMED")
    return {"status":"PUBLISHED_READBACK_CONFIRMED",
            "objects_verified":receipt.get("objects_verified",0),
            "pointer_state":"READBACK_CONFIRMED","real_sync":True}

def cycle(root:Path|None=None,*,mode:str="scheduled",now:datetime|None=None)->dict:
    root=runtime_root(root)
    config(root)
    now=cadence.utc(now or clock.now())
    if mode=="recovery":raise CycleDenied("V342_RECOVERY_DISABLED")
    if mode!="scheduled":raise CycleDenied("V342_MODE_INVALID")
    ledger=root/"data/v342-publication/cadence-state.json"
    # Read-only check first. A missed scheduled hour is an observed skip, no SEC/
    # KV/credential action. Scheduler runs hourly.
    try:
        state=cadence.read_state(ledger,now)
        preliminary,_=cadence.evaluate(state,now,"scheduled")
    except (cadence.CadenceDenied,OSError,ValueError):
        raise CycleDenied("V342_CADENCE_PREFLIGHT_REJECTED") from None
    if preliminary!="ADMITTED_RESERVED":
        return {"status":preliminary,"publication_attempted":False,"kv_puts":0}
    # Containment and ledger health BEFORE the slot is spent or any source/KV
    # work starts: not enabled, or a missing/corrupt PUT ledger = zero PUTs.
    if not put_ledger.enabled(root):raise CycleDenied("V342_PUBLICATION_NOT_ENABLED")
    try:
        put_ledger.read(put_ledger.ledger_path(root),now)
    except (put_ledger.LedgerDenied,OSError,ValueError):
        raise CycleDenied("V342_PUT_LEDGER_UNAVAILABLE") from None
    # Reserve the UTC slot DURABLY before any lengthy acquisition. A stalled
    # refresh, crash, power loss or source failure still consumes this slot:
    # no delayed retry can bypass the daily ceiling.
    try:
        decision,_=cadence.admit(ledger,now,"scheduled",commit=True)
    except (cadence.CadenceDenied,OSError,ValueError):
        raise CycleDenied("V342_CADENCE_ADMISSION_REFUSED") from None
    if decision!="ADMITTED_RESERVED":
        raise CycleDenied("V342_CADENCE_ALREADY_SPENT")
    started=time.monotonic()
    real_pool(root,now)
    real_refresh(root)
    # T02 off-slot cache: when v345_collect.py already refreshed macro_industry within its max age,
    # skip the slow in-slot collector so the slot stays fast (assemble + seal + PUT).
    if offslot.load_fresh_cache(root,"macro_industry",now) is None:
        left=SLOT_BUDGET_SECONDS-TAIL_RESERVE_SECONDS-(time.monotonic()-started)
        if left>=MACRO_MIN_SECONDS:
            try:real_macro(root,seconds=min(MACRO_STEP_SECONDS,int(left)))
            except Exception:pass      # best effort by contract: no macro failure can block the SEC seal
    left=SLOT_BUDGET_SECONDS-TAIL_RESERVE_SECONDS-(time.monotonic()-started)
    if left>=OPTIONS_MIN_SECONDS:real_options(root,seconds=int(left))
    run=real_assemble(root)
    if not run.is_dir() or root not in run.resolve().parents:
        raise CycleDenied("V342_STAGED_RUN_OUT_OF_ROOT")
    # An option-caused rejection (object set, counts, cadence bound) must not spend the slot while a valid
    # 15-object SEC-only fallback seal exists: Top20 never depends on the options.
    try:
        attempts=checked_plan(run)
    except CycleDenied:
        other=fallback_run(root,run) if run_object_count(run)>15 else None
        if other is None:raise
        run=other
        attempts=checked_plan(run)
    # Never cross a UTC-day boundary between slot reservation and PUTs.
    if cadence.utc(clock.now()).date()!=now.date():
        raise CycleDenied("V342_SLOT_DAY_CHANGED")
    # Option blobs first (market partition). If they cannot be uploaded (or the time budget is spent), publish the
    # SEC-only 15-object seal.
    options_published=False
    if run_object_count(run)>15:
        if would_retain_no_change(run):
            pass      # unchanged ranking inside the heartbeat window: the sync retains with zero PUTs, so no blob is uploaded
        elif time.monotonic()-started<=OPTIONS_PUBLISH_DEADLINE_SECONDS and upload_option_blobs(root,run):
            options_published=True
        else:
            other=fallback_run(root,run)
            if other is None:raise CycleDenied("V342_OPTION_FALLBACK_UNAVAILABLE")
            run=other
            attempts=checked_plan(run)
    # Slot is already durably reserved. Every PUT launch re-checks the enable
    # file and reserves the UTC-day PUT ledger; partition budgets are unchanged.
    response=actual_sync(root,run)
    if response.get("status")!="PUBLISHED_READBACK_CONFIRMED" or response.get("pointer_state")!="READBACK_CONFIRMED":
        raise CycleDenied("V342_POINTER_UNCONFIRMED")
    return {"status":"PUBLISHED_READBACK_CONFIRMED","publication_attempted":True,
            "kv_plan_max":attempts,"pointer_state":"READBACK_CONFIRMED","source":"SEC_ACC_BOUND","options_published":options_published,
            "real_sync":bool(response.get("real_sync",False))}

def main(argv=None)->int:
    parser=argparse.ArgumentParser()
    parser.add_argument("--runtime-root",type=Path,default=ROOT)
    parser.add_argument("--mode",choices=["scheduled","recovery"],default="scheduled")
    parser.add_argument("--preflight-only",action="store_true")
    args=parser.parse_args(argv)
    try:
        root=runtime_root(args.runtime_root)
        if args.preflight_only:
            config(root)
            value={"status":"V342_INSTALLED_PREFLIGHT_OK","executed":False,"kv_puts":0}
        else:
            verify_worker_binding(root)
            value=cycle(root,mode=args.mode)
        # Only safe fixed status codes and counters on stdout; never user data.
        print(json.dumps(value,sort_keys=True,separators=(",",":")))
        return 0
    except CycleDenied as error:
        code=str(error)
        print("V342_SCHEDULED_CYCLE_FAILED"+(" code="+code if re.fullmatch(r"V342_[A-Z0-9_]{1,60}",code) else ""),file=sys.stderr)
        return 1
    except (subprocess.TimeoutExpired,OSError,ValueError):
        print("V342_SCHEDULED_CYCLE_FAILED",file=sys.stderr)
        return 1
if __name__=="__main__":sys.exit(main())
