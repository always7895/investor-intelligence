#!/usr/bin/env python3
import sys as _sys_p,pathlib as _pl_p;_sd_p=str(_pl_p.Path(__file__).resolve().parent);_sd_p in _sys_p.path or _sys_p.path.insert(0,_sd_p);import argparse,functools,json,os,re,sys;from datetime import datetime,timedelta,timezone;from pathlib import Path;import ranking_write_policy as old_budget;import core_primitives as cp;from core_primitives import atomic_write_bytes;ADMITTED=('ADMITTED_RESERVED','ADMITTED_CATCHUP');SCHEMA='V342_SEC_CADENCE_V1';UTC_SLOTS=(1,9,17);SCHEDULED_MAX=3;RECOVERY_MAX=2;_g=5;SLOT_TASK_LIMIT_MINUTES=55;COLLECTOR_TASK_LIMIT_MINUTES=45;_m=14;_n=1;_i=1;RETRY_ATTEMPTS=3;OPTION_BLOBS=4;VIEW_MODEL_BLOBS=3;_h=2;VIEW_MODEL_BLOBS_MAX=VIEW_MODEL_BLOBS+_h;V351_SEAL_FLAGS=('V351_SPLIT_COMPANY','V351_SEAL_METRICS');V346_SEAL_FLAGS=('V346_SEAL_LADDERS','V346_SEAL_PRICES');V600_SEAL_FLAGS=('V600_SEAL_TAIFEX_EOD',);v346_flag=lambda name:os.environ.get(name,'1')!='0';PRICE_MARKETS=tuple('US TAIWAN SWEDEN EUROPE JAPAN KOREA UK HK CANADA'.split());_q=len(PRICE_MARKETS);CYCLE_BLOBS_MAX=OPTION_BLOBS+VIEW_MODEL_BLOBS_MAX+_q;RANKING_PUTS_PER_CYCLE=(_m+_n+_i)*RETRY_ATTEMPTS;_a=OPTION_BLOBS*RETRY_ATTEMPTS;_b=VIEW_MODEL_BLOBS_MAX*RETRY_ATTEMPTS;PRICE_PUTS_PER_CYCLE=_q*RETRY_ATTEMPTS;MARKET_PUTS_PER_CYCLE=CYCLE_BLOBS_MAX*RETRY_ATTEMPTS;PUTS_PER_CYCLE=RANKING_PUTS_PER_CYCLE+MARKET_PUTS_PER_CYCLE;_j=(48,60,66,93,96);RANKING_WORST=(SCHEDULED_MAX+RECOVERY_MAX)*RANKING_PUTS_PER_CYCLE;_l=(SCHEDULED_MAX+RECOVERY_MAX)*PUTS_PER_CYCLE;NAMED_PARTITIONS_WORST={'options':60,'market_prices':135,'estimate_blobs':195,'identity_shards':195,'leopold_13f':45};OTHER_PARTITIONS_WORST=sum(NAMED_PARTITIONS_WORST.values());OTHER_PARTITIONS_OWNER_APPROVAL='OWNER_APPROVED_D2_2026-12-01_600_TO_630';PUT_LEDGER_CAP=600;PUT_DAILY_LIMIT=549;DAILY_TARGET_CEILING=800;_e=950;ACCOUNT_WORST=RANKING_WORST+OTHER_PARTITIONS_WORST;MARGIN=_e-ACCOUNT_WORST;assert(RANKING_PUTS_PER_CYCLE,_a,_b,PRICE_PUTS_PER_CYCLE,MARKET_PUTS_PER_CYCLE,PUTS_PER_CYCLE,OTHER_PARTITIONS_WORST,RANKING_WORST,ACCOUNT_WORST,MARGIN,_l)==(48,12,15,27,54,102,630,240,870,80,510);assert ACCOUNT_WORST<=870 and SCHEDULED_MAX*PUTS_PER_CYCLE<=PUT_DAILY_LIMIT<PUT_LEDGER_CAP<DAILY_TARGET_CEILING and(PUT_DAILY_LIMIT<550)and(PUT_LEDGER_CAP<=ACCOUNT_WORST)and(RANKING_WORST<=400);assert NAMED_PARTITIONS_WORST['market_prices']>=(SCHEDULED_MAX+RECOVERY_MAX)*PRICE_PUTS_PER_CYCLE and NAMED_PARTITIONS_WORST['options']>=(SCHEDULED_MAX+RECOVERY_MAX)*_a;CadenceDenied=type('CadenceDenied',(ValueError,),{})
def utc(now):cp.req(not(not isinstance(now,datetime)or now.tzinfo is None or now.utcoffset()is None),'UTC_CLOCK_INVALID',CadenceDenied);return now.astimezone(timezone.utc)
def slot(now):return u.hour if(u:=utc(now)).hour in UTC_SLOTS and u.minute<10 else None
overlaps_slot=lambda now,run_minutes=COLLECTOR_TASK_LIMIT_MINUTES:(lambda u,c:any((u<b+timedelta(minutes=SLOT_TASK_LIMIT_MINUTES)and c>b-timedelta(minutes=_g)for d in(-1,0,1)for a in UTC_SLOTS for b in[(u+timedelta(days=d)).replace(hour=0,minute=0,second=0,microsecond=0)+timedelta(hours=a)])))(utc(now),utc(now)+timedelta(minutes=run_minutes));empty=lambda day:{'schema':SCHEMA,'utc_day':day,'scheduled_slots':[],'recovery_count':0,'reserved_tries':0};_A=re.compile('[A-Za-z][A-Za-z0-9+.-]*://\\S+');_x=re.compile('\\S+@\\S+');_z=re.compile('(?i)\\bbearer\\s+\\S+|\\beyJ[\\w-]{5,}\\.[\\w-]{5,}\\.[\\w-]*');_w=re.compile('(?i:[A-Za-z]:[\\\\/](?:Users|Documents and Settings)|/(?:home|Users))[\\\\/][^\\r\\n]*');_y=re.compile('(?:[A-Za-z]:[\\\\/]|\\\\\\\\)(?:[^\\\\/:*?"<>|\\r\\n]+[\\\\/])*|(?<![\\w.:/])/(?:[^/\\r\\n]+/)+');_v=re.compile('\\b[0-9A-Fa-f]{16,}\\b|(?<![A-Za-z0-9+/_=-])(?![A-Z][A-Z0-9_]*(?![A-Za-z0-9_]))[A-Za-z0-9+/_=-]{20,}')
def sanitize_text(text,limit=40):return re.sub('\\s+',' ',functools.reduce(lambda s,a:a[0].sub(a[1],s),((_A,'~'),(_x,'~'),(_z,'~'),(_w,'~'),(_y,''),(_v,'~')),str(text))).strip()[:limit]
RUN_LOG_MAX_BYTES=5000000;_r=re.compile('[A-Za-z0-9_=.:~-]{0,80}')
def append_run_log(root,phase,status,code=''):
 try:
  a=Path(root)/'data/v342-publication/run.log';a.parent.mkdir(parents=True,exist_ok=True);old_budget._safe_path(a);old_budget._safe_path(a.with_name('run.log.1'))
  if a.is_file()and a.stat().st_size>RUN_LOG_MAX_BYTES:os.replace(a,a.with_name('run.log.1'))
  with a.open('a',encoding='utf-8',newline='\n')as f:f.write('\t'.join([datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),*(v if _r.fullmatch(v)else 'INVALID'for v in(phase,status,code))])+'\n')
  return True
 except(OSError,ValueError):return False
def read_state(path,now):
 a=utc(now).strftime('%Y-%m-%d');old_budget._safe_path(path)
 if not path.exists():return empty(a)
 cp.req(not path.stat().st_size>2048,'CADENCE_LEDGER_INVALID',CadenceDenied)
 try:
  x=json.loads(path.read_text('utf-8'));assert isinstance(x,dict)and set(x)=={'schema','utc_day','scheduled_slots','recovery_count','reserved_tries'}and(x['schema']==SCHEMA)and isinstance(x['utc_day'],str)and(datetime.strptime(x['utc_day'],'%Y-%m-%d').strftime('%Y-%m-%d')==x['utc_day'])and(x['utc_day']<=a);assert isinstance(x['scheduled_slots'],list)and all((type(i)==int and i in UTC_SLOTS for i in x['scheduled_slots']))and(x['scheduled_slots']==sorted(set(x['scheduled_slots'])))and(type(x['recovery_count'])==int)and(0<=x['recovery_count']<=RECOVERY_MAX)and(len(x['scheduled_slots'])<=SCHEDULED_MAX)
  if x['utc_day']==a:b=len(x['scheduled_slots'])+x['recovery_count'];assert type(x['reserved_tries'])==int and x['reserved_tries']in(b*PUTS_PER_CYCLE,*(b*c for c in _j));x['reserved_tries']=b*PUTS_PER_CYCLE
 except(ValueError,TypeError,KeyError,AssertionError,OverflowError):raise CadenceDenied('CADENCE_LEDGER_INVALID')from None
 return empty(a)if x['utc_day']<a else x
def evaluate(state,now,mode,*,signed_allowance=False):
 cp.req(not state['utc_day']!=(u:=utc(now)).strftime('%Y-%m-%d'),'DAY_STATE_MISMATCH',CadenceDenied);b={**state,'scheduled_slots':list(state['scheduled_slots'])};c='ADMITTED_RESERVED'
 if mode=='scheduled':
  if(s:=slot(u))is None:
   if u.minute>=15:return('OUTSIDE_PUBLICATION_WINDOW',state)
   d=[h for h in UTC_SLOTS if h<=u.hour];c='ADMITTED_CATCHUP'
  else:
   if s in state['scheduled_slots']:return('DUPLICATE_SCHEDULED_SLOT',state)
   d=[h for h in UTC_SLOTS if h<=s]
  a=[h for h in d if h not in state['scheduled_slots']]
  if not a:return('OUTSIDE_PUBLICATION_WINDOW',state)
  if len(state['scheduled_slots'])>=SCHEDULED_MAX:return('SCHEDULED_DAILY_LIMIT',state)
  b['scheduled_slots']=sorted([*b['scheduled_slots'],*a]);b['reserved_tries']+=PUTS_PER_CYCLE*(len(a)-1)
 elif mode=='recovery':
  if not signed_allowance:return('SIGNED_RECOVERY_ALLOWANCE_REQUIRED',state)
  if state['recovery_count']>=RECOVERY_MAX:return('RECOVERY_DAILY_LIMIT',state)
  b['recovery_count']+=1
 else:raise CadenceDenied('MODE_INVALID')
 b['reserved_tries']+=PUTS_PER_CYCLE;cp.req(not b['reserved_tries']>_l,'RANKING_CADENCE_OVER_BUDGET',CadenceDenied);cp.req(not(len(b['scheduled_slots'])+b['recovery_count'])*RANKING_PUTS_PER_CYCLE+OTHER_PARTITIONS_WORST>_e-MARGIN,'ACCOUNT_CADENCE_OVER_BUDGET',CadenceDenied);return(c,b)
def _s(a,b):old_budget._safe_path(a);return atomic_write_bytes(a,json.dumps(b,sort_keys=True,separators=(',',':')).encode(),fsync_dir=False)
def admit(path,now,mode,*,signed_allowance=False,commit=False):
 now=utc(now);old_budget._safe_path(path);c=path.with_name(path.name+'.lock');old_budget._safe_path(c)
 if not commit:return evaluate(read_state(path,now),now,mode,signed_allowance=signed_allowance)
 path.parent.mkdir(parents=True,exist_ok=True)
 with old_budget._locked(c):
  a,b=evaluate(read_state(path,now),now,mode,signed_allowance=signed_allowance)
  if a in ADMITTED:_s(path,b)
  return(a,b)
proof=lambda:{'schema':'B36_DETERMINISTIC_KV_DAILY_WORST_V1','scheduled_windows_utc':list(UTC_SLOTS),'scheduled_runs_per_day':SCHEDULED_MAX,'recovery_runs_per_day':RECOVERY_MAX,'total_max_cycles':SCHEDULED_MAX+RECOVERY_MAX,'eager_objects':_m,'seal_objects':_n,'pointer_objects':_i,'objects_per_cycle':_m+_n+_i,'retry_attempts':RETRY_ATTEMPTS,'retry_inclusive_puts_per_cycle':PUTS_PER_CYCLE,'ranking_puts_per_cycle':RANKING_PUTS_PER_CYCLE,'market_option_blob_puts_per_cycle':_a,'view_model_blob_puts_per_cycle':_b,'price_blob_puts_per_cycle':PRICE_PUTS_PER_CYCLE,'market_puts_per_cycle':MARKET_PUTS_PER_CYCLE,'ranking_max_attempts_day':RANKING_WORST,'unchanged_ranking_partition_limit':400,'other_products_partition_limit':OTHER_PARTITIONS_WORST,'other_products_partition_limit_original':600,'other_products_partition_limit_owner_approval':OTHER_PARTITIONS_OWNER_APPROVAL,'named_other_partitions_daily_worst':dict(NAMED_PARTITIONS_WORST),'daily_target_ceiling':DAILY_TARGET_CEILING,'deterministic_partition_worst_case_daily':ACCOUNT_WORST,'account_target':_e,'headroom_margin':MARGIN,'put_ledger':'V342_UTC_DAY_PUT_LEDGER_V1_RESERVED_BEFORE_EVERY_PUT','signed_allowance':'NOT_USED_V342_UNSIGNED_SCHEDULED_MODE','recovery_mode':'MANUAL_DISABLED_AUTO_RETRY_ONE_PER_FAILED_SLOT_MINUTE_0_TO_14','missed_slot_catchup':'ONE_RUN_PER_UTC_DAY_START_MINUTE_0_TO_14_CONSUMES_ALL_PAST_SLOTS','put_ledger_cap':PUT_LEDGER_CAP,'cadence_state_nonrefundable':True,'real_cloudflare_kv_puts':0}
if __name__=='__main__':
 ap=argparse.ArgumentParser();ap.add_argument('--preflight-only',action='store_true');ap.add_argument('--mode',choices=['scheduled','recovery'],default='scheduled');ap.add_argument('--ledger');ap.add_argument('--approved-allowance');args=ap.parse_args()
 if not args.preflight_only:raise SystemExit('V342_EXECUTE_ONLY_THROUGH_MASTER_SIGNED_WRAPPER')
 try:decision=admit(Path(args.ledger),datetime.now(timezone.utc),args.mode,signed_allowance=bool(args.approved_allowance),commit=False)[0]if args.ledger else 'NO_LEDGER_PRECHECK'
 except(CadenceDenied,OSError,ValueError):decision='PRECHECK_REFUSED'
 print(json.dumps({'decision':decision,'proof':proof()},sort_keys=True))
