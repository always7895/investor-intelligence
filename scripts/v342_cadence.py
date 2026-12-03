#!/usr/bin/env python3
"""B37 installed runtime R2: deterministic UTC-day admission throttle for SEC sealed publication.
This adds a NON-REFUNDABLE scheduling ceiling; original ranking 400/market 600
partitions and the UTC-day PUT ledger (v342_put_ledger) remain separate mandatory gates.
"""
from __future__ import annotations
import argparse,hashlib,json,os,sys,tempfile
from datetime import datetime,timedelta,timezone
from pathlib import Path
from typing import Literal
import ranking_write_policy as old_budget

SCHEMA="V342_SEC_CADENCE_V1"
UTC_SLOTS=(1,9,17)                       # three verified publication windows/day
SCHEDULED_MAX=3
# R1-F4: a slot occupies [start - SLOT_GUARD_BEFORE_MINUTES, start + SLOT_TASK_LIMIT_MINUTES] (the task limit is 55 min);
# the off-slot collector task has a 45 min limit and must never run inside or across that window.
SLOT_GUARD_BEFORE_MINUTES=5
SLOT_TASK_LIMIT_MINUTES=55
COLLECTOR_TASK_LIMIT_MINUTES=45
RECOVERY_MAX=2                             # two attempts/day requiring original signed allowance
EAGER_KEYS=14                              # 13 core + macro
SEAL_KEYS=1
POINTER_KEYS=1
RETRY_ATTEMPTS=3
OPTION_BLOBS=4                             # up to three options shards plus the coverage object (options partition)
VIEW_MODEL_BLOBS=3                         # v3.4.5 seal-time pre-joined Top20 + company card view models, v3.5.1 + the company-deep blob (estimate_blobs partition)
COMPANY_SHARD_EXTRA_MAX=2                  # v3.5.8: the company view model may be sealed as up to 3 hash-routed shards (v345_view_models.COMPANY_SHARDS_MAX): +2 blobs over the single key
VIEW_MODEL_BLOBS_MAX=VIEW_MODEL_BLOBS+COMPANY_SHARD_EXTRA_MAX   # top20 + company (up to 3 shards) + company deep = 5: what the budget reserves, whatever N the size picks
V351_SEAL_FLAGS=("V351_SPLIT_COMPANY","V351_SEAL_METRICS")   # v3.5.1: ON by default; =0 only for local runs and L1 (the task environment is not managed); rollback is RUNBOOK 7.2 then 7.3, never the Worker alone
V346_SEAL_FLAGS=("V346_SEAL_LADDERS","V346_SEAL_PRICES")   # v3.4.6: ON by default; env =0 disables (both must be 0 before a Worker rollback to v3.4.5)
def v346_flag(name):return os.environ.get(name,"1")!="0"
PRICE_MARKETS=("US","TAIWAN","SWEDEN","EUROPE","JAPAN","KOREA","UK","HK","CANADA")   # T05 lazy price shards (one blob per market); the one source
PRICE_BLOBS=len(PRICE_MARKETS)             # v3.4.6 seal-time price shards (market_prices partition)
CYCLE_BLOBS_MAX=OPTION_BLOBS+VIEW_MODEL_BLOBS_MAX+PRICE_BLOBS
# ONE constant source for every per-cycle PUT figure (T02 / v3.4.5, v3.4.6 adds the price shards):
# - ranking: 16 objects x 3 tries = 48
# - active non-ranking blobs per cycle: 4 options (12) + 5 view models (15: top20, company x up to 3 shards, deep) + 9 price shards (27) = 54
# - total per cycle: 102 retry-inclusive launches (v3.5.1-v3.5.7: 96, v3.5.0.x: 93, v3.4.5: 66; at most 31 normal PUTs with 3 shards, 30 with 2, fewer with blob reuse: the deep blob changes once a day).
RANKING_PUTS_PER_CYCLE=(EAGER_KEYS+SEAL_KEYS+POINTER_KEYS)*RETRY_ATTEMPTS
OPTION_PUTS_PER_CYCLE=OPTION_BLOBS*RETRY_ATTEMPTS
VIEW_MODEL_PUTS_PER_CYCLE=VIEW_MODEL_BLOBS_MAX*RETRY_ATTEMPTS
PRICE_PUTS_PER_CYCLE=PRICE_BLOBS*RETRY_ATTEMPTS
MARKET_PUTS_PER_CYCLE=CYCLE_BLOBS_MAX*RETRY_ATTEMPTS
PUTS_PER_CYCLE=RANKING_PUTS_PER_CYCLE+MARKET_PUTS_PER_CYCLE
LEGACY_PUTS_PER_CYCLE=(48,60,66,93,96)     # v3.4.2 (48), v3.4.3/v3.4.4 (60), v3.4.5 (66), v3.4.6-v3.5.0.x (93) and v3.5.1-v3.5.7 (96) same-day lift compatibility
RANKING_WORST=(SCHEDULED_MAX+RECOVERY_MAX)*RANKING_PUTS_PER_CYCLE   # ranking partition only (240 <= 400)
RESERVED_WORST=(SCHEDULED_MAX+RECOVERY_MAX)*PUTS_PER_CYCLE           # reserved_tries ceiling (all partitions)
# T02 re-partition: move the previously opaque OTHER_PARTITIONS_WORST (600) into named daily partitions
# inside the B8.2 market/other budget (600 until v3.5.7; v3.5.8 adds the 2 extra company shards: 630, ACCOUNT_WORST = 240 + 630 = 870, MARGIN = 80 for friends; the 549/day ledger limit is unchanged).
NAMED_PARTITIONS_WORST={
 "options":60,                             # current 4 blobs (12/cycle x 5 cycles); v3.5.1 moved the 15 headroom to estimate_blobs for the company-deep blob
 "market_prices":135,                      # 9 regional price shards (incl. CANADA) x 3 tries = 27/cycle x 5 cycles
 "estimate_blobs":195,                     # view models (5: top20, company x up to 3 shards, deep) + bottleneck v3 + guidance binding + scorecard (13 blobs/cycle x 3 x 5)
 "identity_shards":195,                    # weekly refresh of 61 shards x 3 tries = 183 (+12 headroom); 0/day on other 6 days via reuse
 "leopold_13f":45,                         # 3 blobs x 3 tries = 9/cycle x 5 cycles (quarterly/weekly, blob-reused)
}
OTHER_PARTITIONS_WORST=sum(NAMED_PARTITIONS_WORST.values())          # 630 (0 unallocated)
OTHER_PARTITIONS_OWNER_APPROVAL="OWNER_APPROVED_D2_2026-12-01_600_TO_630"   # the 600 -> 630 raise (2 extra company shards) is owner-approved (PLAN-V42-FINAL D2); the account worst stays 870 of 950
# UTC-day PUT ledger cap (v342_put_ledger.DAY_CAP; recovery disabled):
# Covers v3.4.5 (3x66=198), v3.4.6 (3x93=279), steady-state v3.4.6-v3.4.9 (369), and weekly identity-refresh day (552; 570 with T17),
# staying strictly below DAILY_TARGET_CEILING (800/day) and ACCOUNT_WORST (870/day).
PUT_LEDGER_CAP=600   # the cap stored in the ledger file: unchanged, so a 3.5.3 runtime and the rollback kit still read it
PUT_DAILY_LIMIT=549  # v3.5.4: the limit reserve() enforces (owner limit < 550/day); the 240 -> 600 migration path is untouched
DAILY_TARGET_CEILING=800
ACCOUNT_WORST=RANKING_WORST+OTHER_PARTITIONS_WORST
ACCOUNT_CEILING=950
MARGIN=ACCOUNT_CEILING-ACCOUNT_WORST
assert (RANKING_PUTS_PER_CYCLE,OPTION_PUTS_PER_CYCLE,VIEW_MODEL_PUTS_PER_CYCLE,PRICE_PUTS_PER_CYCLE,MARKET_PUTS_PER_CYCLE,PUTS_PER_CYCLE)==(48,12,15,27,54,102)
assert OTHER_PARTITIONS_WORST==630 and RANKING_WORST==240 and ACCOUNT_WORST==870 and MARGIN==80 and RESERVED_WORST==510
assert ACCOUNT_WORST<=870 and PUT_LEDGER_CAP<DAILY_TARGET_CEILING and PUT_LEDGER_CAP<=ACCOUNT_WORST
assert SCHEDULED_MAX*PUTS_PER_CYCLE<=PUT_DAILY_LIMIT<PUT_LEDGER_CAP and PUT_DAILY_LIMIT<550
assert NAMED_PARTITIONS_WORST["market_prices"]>=(SCHEDULED_MAX+RECOVERY_MAX)*PRICE_PUTS_PER_CYCLE and NAMED_PARTITIONS_WORST["options"]>=(SCHEDULED_MAX+RECOVERY_MAX)*OPTION_PUTS_PER_CYCLE
assert RANKING_WORST<=400                # original B8.2 ranking partition

class CadenceDenied(ValueError):pass
def utc(now:datetime)->datetime:
 if not isinstance(now,datetime) or now.tzinfo is None or now.utcoffset() is None:
  raise CadenceDenied("UTC_CLOCK_INVALID")
 return now.astimezone(timezone.utc)
def slot(now:datetime)->int|None:
 u=utc(now)
 return u.hour if u.hour in UTC_SLOTS and u.minute<10 else None
def overlaps_slot(now:datetime,run_minutes:int=COLLECTOR_TASK_LIMIT_MINUTES)->bool:
 """True when a run starting at `now` and lasting up to `run_minutes` touches any slot window (day before, same day, day after)."""
 u=utc(now);end=u+timedelta(minutes=run_minutes)
 for offset in (-1,0,1):
  day=(u+timedelta(days=offset)).replace(hour=0,minute=0,second=0,microsecond=0)
  for hour in UTC_SLOTS:
   begin=day+timedelta(hours=hour)
   if u<begin+timedelta(minutes=SLOT_TASK_LIMIT_MINUTES) and end>begin-timedelta(minutes=SLOT_GUARD_BEFORE_MINUTES):return True
 return False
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
   # A same-day state written by v3.4.2 (48/slot) or v3.4.3/v3.4.4 (60/slot) is lifted to PUTS_PER_CYCLE.
   assert x["reserved_tries"] in (spent*PUTS_PER_CYCLE,*(spent*old for old in LEGACY_PUTS_PER_CYCLE))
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
 if result["reserved_tries"]>RESERVED_WORST:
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
  "ranking_puts_per_cycle":RANKING_PUTS_PER_CYCLE,"market_option_blob_puts_per_cycle":OPTION_PUTS_PER_CYCLE,
  "view_model_blob_puts_per_cycle":VIEW_MODEL_PUTS_PER_CYCLE,"price_blob_puts_per_cycle":PRICE_PUTS_PER_CYCLE,"market_puts_per_cycle":MARKET_PUTS_PER_CYCLE,
  "ranking_max_attempts_day":RANKING_WORST,
  "unchanged_ranking_partition_limit":400,
  "other_products_partition_limit":OTHER_PARTITIONS_WORST,"other_products_partition_limit_original":600,
  "other_products_partition_limit_owner_approval":OTHER_PARTITIONS_OWNER_APPROVAL,
  "named_other_partitions_daily_worst":dict(NAMED_PARTITIONS_WORST),
  "daily_target_ceiling":DAILY_TARGET_CEILING,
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
