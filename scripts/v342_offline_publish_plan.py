#!/usr/bin/env python3
"""Installed v3.4.2 read-only SEC sealed snapshot quota diagnostics.

Loads original B8.2 seal/pointer/write_plan and the B37 enforced 3+2 cadence.
No network, Cloudflare, KV or LINE call, and NEVER creates an allowance.
"""
from __future__ import annotations
import argparse,hashlib,json,re
from datetime import datetime,timezone
from pathlib import Path
import publication_allowance as allowance
import sealed_product_policy as products
import v342_cadence as cadence
ROOT=Path(__file__).resolve().parents[1]
RUN_RE=re.compile(r"^\d{8}T\d{6}Z-[0-9a-f]{12}$")
class PlanDenied(ValueError):pass
def read_json(path:Path):
 if ROOT.resolve() not in path.resolve().parents:raise PlanDenied("INSTALLED_ROOT_REQUIRED")
 return json.loads(path.read_text(encoding="utf-8"))
def main(argv=None)->int:
 parser=argparse.ArgumentParser()
 parser.add_argument("--run-id",default="")
 parser.add_argument("--out",default="data/v342-sec-core/output/v342-zero-put-plan.json")
 args=parser.parse_args(argv)
 base=ROOT/"data/v342-snapshots"
 if args.run_id and not RUN_RE.fullmatch(args.run_id):raise PlanDenied("RUN_ID_INVALID")
 if args.run_id:run=base/args.run_id
 else:
  matches=sorted(p for p in base.glob("*") if p.is_dir() and RUN_RE.fullmatch(p.name))
  if not matches:raise PlanDenied("SNAPSHOT_MISSING")
  run=matches[-1]
 objects=read_json(run/"objects.json")
 pointer=read_json(run/"pointer.raw.json")
 if not (15<=len(objects)<=15+cadence.CYCLE_BLOBS_MAX):raise PlanDenied("OBJECT_SET_INVALID")
 sealed=products.parts(objects,pointer)
 selected=products.write_plan(objects,pointer,{},datetime.now(timezone.utc),attempts=3)
 attempts=selected["counts"]["ranking"]
 if attempts>cadence.RANKING_PUTS_PER_CYCLE or attempts<=0 or selected["counts"]["market"]>cadence.MARKET_PUTS_PER_CYCLE:raise PlanDenied("KV_ATTEMPTS_EXCEED_CADENCE")
 proof=cadence.proof()
 assert proof["ranking_max_attempts_day"]==240 and proof["deterministic_partition_worst_case_daily"]==cadence.ACCOUNT_WORST
 outcome={"schema":"V342_INSTALLED_ZERO_PUT_PLAN_V1","sealed_verified":True,
  "sealed_run_id":pointer["run_id"],"core_run_id":sealed["core_run_id"],
  "publisher":"SEC_ACC_BOUND_NO_QUOTE",
  "objects":len(objects),"pointer_write_last":True,
  "retry_inclusive_write_attempt_max":attempts,
  "enforced_scheduled_windows_UTC":list(cadence.UTC_SLOTS),
  "scheduled_max_per_day":3,"approved_recovery_max_per_day":2,
  "account_conservative_writes_max":cadence.ACCOUNT_WORST,"required_margin_to_950":cadence.MARGIN,
  "original_partition_caps_unchanged":False,"other_partition_cap":cadence.OTHER_PARTITIONS_WORST,"original_other_partition_cap":600,"other_partition_cap_owner_approval":cadence.OTHER_PARTITIONS_OWNER_APPROVAL,   # v3.5.8: +30 for the 2 extra company shards; owner-approved D2 (2026-12-01)
  "signed_go_live_account_receipt":"REQUIRED_NOT_CREATED_BY_THIS_SCRIPT",
  "real_remote_puts":0,"real_line_calls":0}
 target=(ROOT/args.out).resolve()
 if target!=ROOT.resolve() and ROOT.resolve() not in target.parents:
  raise PlanDenied("OUTPUT_OUTSIDE_RUNTIME")
 target.parent.mkdir(parents=True,exist_ok=True)
 target.write_text(json.dumps(outcome,ensure_ascii=False,sort_keys=True,indent=2)+"\n",encoding="utf-8")
 print(json.dumps({"status":"V342_READ_ONLY_QUOTA_PLAN_VERIFIED",
                   "objects":len(objects),"per_run_max":attempts,
                   "account_daily_worst":cadence.ACCOUNT_WORST,"margin":cadence.MARGIN,"remote_puts":0},sort_keys=True))
 return 0
if __name__=="__main__":
 try:raise SystemExit(main())
 except (PlanDenied,OSError,ValueError,KeyError,TypeError):
  print("V342_ZERO_PUT_PLAN_UNAVAILABLE")
  raise SystemExit(1)
