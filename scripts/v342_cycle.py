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
import uuid
from datetime import datetime, timezone
from pathlib import Path

import ranking_write_policy as write_policy
import sealed_product_policy as products
import top20_carry_forward as carry
import v342_cadence as cadence
import v342_clock as clock
import v342_put_ledger as put_ledger
import sync_sealed_snapshot_kv as sync

ROOT=Path(__file__).resolve().parents[1]
RUN_ID=re.compile(r"^\d{8}T\d{6}Z-[0-9a-f]{12}$")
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
        x.get("retry_inclusive_puts_per_cycle")!=48 or
        x.get("conservative_partition_total_upper_bound")!=840 or
        x.get("minimum_margin")!=110 or
        proof["deterministic_partition_worst_case_daily"]!=840):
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
        required_crons=["0 2 * * *","0 10 * * *","0 18 * * *"]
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

def invoke_step(cmd:list[str],cwd:Path,*,seconds:int)->None:
    # No raw stderr, stdout, system/user path or source data is exposed.
    result=subprocess.run(cmd,cwd=cwd,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                          encoding="utf-8",errors="replace",timeout=seconds)
    if result.returncode:
        raise CycleDenied("V342_CHILD_STEP_FAILED")

def real_refresh(root:Path)->None:
    command=["powershell.exe","-NoProfile","-NonInteractive","-ExecutionPolicy","Bypass",
             "-File",str(root/"scripts/run_v342_sec_refresh.ps1")]
    invoke_step(command,root,seconds=600)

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
        if not RUN_ID.fullmatch(str(pointer.get("run_id",""))) or len(objects)!=15:
            raise ValueError()
        parts=products.parts(objects,pointer)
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
        attempts=sum(plan["counts"].values())
        if attempts<=0 or attempts>cadence.PUTS_PER_CYCLE:
            raise ValueError()
        return objects,ptr,attempts
    except (ValueError,KeyError,TypeError,OSError,OverflowError):
        raise CycleDenied("V342_SNAPSHOT_PLAN_INVALID") from None

def actual_sync(root:Path,run:Path)->dict:
    # IN-PROCESS unchanged sync; its PUT launches are gated by the enable file and
    # the durable UTC-day PUT ledger (no signed allowance exists in v3.4.2).
    outcome=root/"data/v342-publication/outcomes"/(uuid.uuid4().hex+".json")
    outcome.parent.mkdir(parents=True,exist_ok=True)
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
    real_refresh(root)
    run=real_assemble(root)
    if not run.is_dir() or root not in run.resolve().parents:
        raise CycleDenied("V342_STAGED_RUN_OUT_OF_ROOT")
    _,_,attempts=valid_plan(run)
    # Never cross a UTC-day boundary between slot reservation and PUTs.
    if cadence.utc(clock.now()).date()!=now.date():
        raise CycleDenied("V342_SLOT_DAY_CHANGED")
    if attempts>cadence.PUTS_PER_CYCLE:
        raise CycleDenied("V342_PLAN_OVER_CADENCE_PER_CYCLE")
    # Slot is already durably reserved. Every PUT launch re-checks the enable
    # file and reserves the UTC-day PUT ledger; partition budgets are unchanged.
    response=actual_sync(root,run)
    if response.get("status")!="PUBLISHED_READBACK_CONFIRMED" or response.get("pointer_state")!="READBACK_CONFIRMED":
        raise CycleDenied("V342_POINTER_UNCONFIRMED")
    return {"status":"PUBLISHED_READBACK_CONFIRMED","publication_attempted":True,
            "kv_plan_max":attempts,"pointer_state":"READBACK_CONFIRMED","source":"SEC_ACC_BOUND",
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
