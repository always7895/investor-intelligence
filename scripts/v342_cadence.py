#!/usr/bin/env python3
"""B37 installed runtime R2: deterministic UTC-day admission throttle for SEC sealed publication.
This adds a NON-REFUNDABLE scheduling ceiling; original ranking 400/market 600
partitions and the UTC-day PUT ledger (v342_put_ledger) remain separate mandatory gates.
"""
from __future__ import annotations
import argparse,hashlib,json,os,sys,tempfile
from datetime import datetime,timezone
from pathlib import Path
from typing import Literal
import ranking_write_policy as old_budget

SCHEMA="V342_SEC_CADENCE_V1"
UTC_SLOTS=(1,9,17)                       # three verified publication windows/day
SCHEDULED_MAX=3
RECOVERY_MAX=2                             # two attempts/day requiring original signed allowance
EAGER_KEYS=14                              # 13 core + macro
SEAL_KEYS=1
POINTER_KEYS=1
RETRY_ATTEMPTS=3
OPTION_BLOBS=4                             # up to three options shards plus the coverage object (market partition)
# ONE constant source for every per-cycle PUT figure (V343-R2): ranking 16 objects x 3 tries = 48, option blobs
# 4 x 3 tries = 12 (market partition), 60 retry-inclusive launches per cycle in total.
RANKING_PUTS_PER_CYCLE=(EAGER_KEYS+SEAL_KEYS+POINTER_KEYS)*RETRY_ATTEMPTS
MARKET_PUTS_PER_CYCLE=OPTION_BLOBS*RETRY_ATTEMPTS
PUTS_PER_CYCLE=RANKING_PUTS_PER_CYCLE+MARKET_PUTS_PER_CYCLE
RANKING_WORST=(SCHEDULED_MAX+RECOVERY_MAX)*RANKING_PUTS_PER_CYCLE   # ranking partition only
RESERVED_WORST=(SCHEDULED_MAX+RECOVERY_MAX)*PUTS_PER_CYCLE           # reserved_tries ceiling (all partitions)
PUT_LEDGER_CAP=240                         # UTC-day PUT ledger cap (v342_put_ledger.DAY_CAP); recovery is disabled
OTHER_PARTITIONS_WORST=600                 # unchanged B8.2 cap
ACCOUNT_WORST=RANKING_WORST+OTHER_PARTITIONS_WORST
ACCOUNT_CEILING=950
MARGIN=ACCOUNT_CEILING-ACCOUNT_WORST
assert (RANKING_PUTS_PER_CYCLE,MARKET_PUTS_PER_CYCLE,PUTS_PER_CYCLE)==(48,12,60)
assert RANKING_WORST==240 and ACCOUNT_WORST==840 and MARGIN==110 and RESERVED_WORST==300
# Only the three scheduled slots can spend (recovery is disabled): 3 x 60 = 180 <= ledger cap 240. Re-enabling
# recovery would need 5 x 60 = 300, so the ledger cap must be raised together with it.
assert SCHEDULED_MAX*PUTS_PER_CYCLE<=PUT_LEDGER_CAP
assert RANKING_WORST<=400                # original B8.2 ranking partition

class CadenceDenied(ValueError):pass
def utc(now:datetime)->datetime:
 if not isinstance(now,datetime) or now.tzinfo is None or now.utcoffset() is None:
  raise CadenceDenied("UTC_CLOCK_INVALID")
 return now.astimezone(timezone.utc)
def slot(now:datetime)->int|None:
 u=utc(now)
 return u.hour if u.hour in UTC_SLOTS and u.minute<10 else None
def empty(day:str)->dict:
 return {"schema":SCHEMA,"utc_day":day,"scheduled_slots":[],"recovery_count":0,"reserved_tries":0}
def read_state(path:Path,now:datetime)->dict:
 today=utc(now).strftime("%Y-%m-%d")
 old_budget._safe_path(path)
 if not path.exists():return empty(today)
 if path.stat().st_size>2048:raise CadenceDenied("CADENCE_LEDGER_INVALID")
 try:
  x=json.loads(path.read_text(encoding="utf-8"))
  assert isinstance(x,dict) and set(x)=={"schema","utc_day","scheduled_slots","recovery_count","reserved_tries"}
  assert x["schema"]==SCHEMA and isinstance(x["utc_day"],str)
  assert datetime.strptime(x["utc_day"],"%Y-%m-%d").strftime("%Y-%m-%d")==x["utc_day"]
  assert x["utc_day"]<=today
  assert isinstance(x["scheduled_slots"],list) and all(type(i)==int and i in UTC_SLOTS for i in x["scheduled_slots"])
  assert x["scheduled_slots"]==sorted(set(x["scheduled_slots"]))
  assert type(x["recovery_count"])==int and 0<=x["recovery_count"]<=RECOVERY_MAX
  assert len(x["scheduled_slots"])<=SCHEDULED_MAX
  if x["utc_day"]==today:
   spent=len(x["scheduled_slots"])+x["recovery_count"]
   assert type(x["reserved_tries"])==int
   # A same-day state written by v3.4.2 reserved 48 per slot; it is lifted to the 60 now spent per slot.
   assert x["reserved_tries"] in (spent*PUTS_PER_CYCLE,spent*RANKING_PUTS_PER_CYCLE)
   x["reserved_tries"]=spent*PUTS_PER_CYCLE
 except (ValueError,TypeError,KeyError,AssertionError,OverflowError):
  raise CadenceDenied("CADENCE_LEDGER_INVALID") from None
 return empty(today) if x["utc_day"]<today else x
def evaluate(state:dict,now:datetime,mode:Literal["scheduled","recovery"],*,signed_allowance:bool=False)->tuple[str,dict]:
 u=utc(now)
 if state["utc_day"]!=u.strftime("%Y-%m-%d"):raise CadenceDenied("DAY_STATE_MISMATCH")
 result={**state,"scheduled_slots":list(state["scheduled_slots"])}
 if mode=="scheduled":
  s=slot(u)
  if s is None:return "OUTSIDE_PUBLICATION_WINDOW",state
  if s in state["scheduled_slots"]:return "DUPLICATE_SCHEDULED_SLOT",state
  if len(state["scheduled_slots"])>=SCHEDULED_MAX:return "SCHEDULED_DAILY_LIMIT",state
  result["scheduled_slots"].append(s);result["scheduled_slots"].sort()
 elif mode=="recovery":
  if not signed_allowance:return "SIGNED_RECOVERY_ALLOWANCE_REQUIRED",state
  if state["recovery_count"]>=RECOVERY_MAX:return "RECOVERY_DAILY_LIMIT",state
  result["recovery_count"]+=1
 else:raise CadenceDenied("MODE_INVALID")
 result["reserved_tries"]+=PUTS_PER_CYCLE
 if result["reserved_tries"]>RESERVED_WORST or result["reserved_tries"]>400:
  raise CadenceDenied("RANKING_CADENCE_OVER_BUDGET")
 spent=len(result["scheduled_slots"])+result["recovery_count"]
 if spent*RANKING_PUTS_PER_CYCLE+OTHER_PARTITIONS_WORST>ACCOUNT_CEILING-MARGIN:
  raise CadenceDenied("ACCOUNT_CADENCE_OVER_BUDGET")
 return "ADMITTED_RESERVED",result
def write_atomic(path:Path,state:dict)->None:
 old_budget._safe_path(path)
 path.parent.mkdir(parents=True,exist_ok=True)
 temp=None
 try:
  with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=str(path.parent),prefix=path.name+".",suffix=".tmp",delete=False) as f:
   temp=Path(f.name);f.write(json.dumps(state,sort_keys=True,separators=(",",":")));f.flush();os.fsync(f.fileno())
  os.replace(str(temp),str(path));temp=None
 finally:
  if temp is not None:
   try:temp.unlink()
   except FileNotFoundError:pass
def admit(path:Path,now:datetime,mode:Literal["scheduled","recovery"],
         *,signed_allowance:bool=False,commit:bool=False)->tuple[str,dict]:
 # A caller MUST also pass the unchanged original signed counter/allowance
 # and partition budget gates; this reservation does NOT create authority.
 now=utc(now)
 old_budget._safe_path(path)
 lock=path.with_name(path.name+".lock")
 old_budget._safe_path(lock)
 if commit:
  path.parent.mkdir(parents=True,exist_ok=True)
  with old_budget._locked(lock):
   state=read_state(path,now)
   decision,updated=evaluate(state,now,mode,signed_allowance=signed_allowance)
   if decision=="ADMITTED_RESERVED":write_atomic(path,updated)
   return decision,updated
 state=read_state(path,now)
 return evaluate(state,now,mode,signed_allowance=signed_allowance)
def proof()->dict:
 return {"schema":"B36_DETERMINISTIC_KV_DAILY_WORST_V1",
  "scheduled_windows_utc":list(UTC_SLOTS),"scheduled_runs_per_day":SCHEDULED_MAX,
  "recovery_runs_per_day":RECOVERY_MAX,"total_max_cycles":SCHEDULED_MAX+RECOVERY_MAX,
  "eager_objects":EAGER_KEYS,"seal_objects":SEAL_KEYS,"pointer_objects":POINTER_KEYS,
  "objects_per_cycle":EAGER_KEYS+SEAL_KEYS+POINTER_KEYS,"retry_attempts":RETRY_ATTEMPTS,
  "retry_inclusive_puts_per_cycle":PUTS_PER_CYCLE,
  "ranking_puts_per_cycle":RANKING_PUTS_PER_CYCLE,"market_option_blob_puts_per_cycle":MARKET_PUTS_PER_CYCLE,
  "ranking_max_attempts_day":RANKING_WORST,
  "unchanged_ranking_partition_limit":400,
  "unchanged_other_products_partition_limit":OTHER_PARTITIONS_WORST,
  "deterministic_partition_worst_case_daily":ACCOUNT_WORST,
  "account_target":ACCOUNT_CEILING,"headroom_margin":MARGIN,
  "put_ledger":"V342_UTC_DAY_PUT_LEDGER_V1_RESERVED_BEFORE_EVERY_PUT","put_ledger_cap":PUT_LEDGER_CAP,
  "signed_allowance":"NOT_USED_V342_UNSIGNED_SCHEDULED_MODE","recovery_mode":"DISABLED",
  "cadence_state_nonrefundable":True,
  "real_cloudflare_kv_puts":0}
if __name__=="__main__":
 ap=argparse.ArgumentParser()
 ap.add_argument("--preflight-only",action="store_true")
 ap.add_argument("--mode",choices=["scheduled","recovery"],default="scheduled")
 ap.add_argument("--ledger")
 ap.add_argument("--approved-allowance")
 args=ap.parse_args()
 if not args.preflight_only:
  raise SystemExit("V342_EXECUTE_ONLY_THROUGH_MASTER_SIGNED_WRAPPER")
 if args.ledger:
  try:
   decision,_=admit(Path(args.ledger),datetime.now(timezone.utc),args.mode,
          signed_allowance=bool(args.approved_allowance),commit=False)
  except (CadenceDenied,OSError,ValueError):decision="PRECHECK_REFUSED"
 else:decision="NO_LEDGER_PRECHECK"
 print(json.dumps({"decision":decision,"proof":proof()},sort_keys=True))
