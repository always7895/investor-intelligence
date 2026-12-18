#!/usr/bin/env python3
import sys as _sys_p,pathlib as _pl_p;_sd_p=str(_pl_p.Path(__file__).resolve().parent);_sd_p in _sys_p.path or _sys_p.path.insert(0,_sd_p); import argparse,contextlib,io,json,os,re,shutil,subprocess,sys,time,tomllib,uuid;from datetime import datetime,timedelta,timezone;from pathlib import Path;import core_primitives as core,ranking_write_policy as write_policy,sync_sealed_snapshot_kv as sync;import ranking_write_policy as carry,v342_cadence as cadence,v342_put_ledger as put_ledger,v345_collect as offslot;products=_v=write_policy;clock=put_ledger.clock;ROOT=Path(__file__).resolve().parents[1];_w=re.compile('^\\d{8}T\\d{6}Z-[0-9a-f]{12}$');CYCLE_BLOBS_MAX=cadence.CYCLE_BLOBS_MAX;MARKET_PUTS_MAX=cadence.MARKET_PUTS_PER_CYCLE;_r=600;_g=1320;_a=3000;_h=1000;_n=120;_e=2300;_b=600;_q=120;_m=20;OUTCOMES_KEPT=10;CycleDenied=type('CycleDenied',(RuntimeError,),{})
def _req(cond,msg='',cls=CycleDenied):
 if cond:return
 raise cls(msg)
_deny=lambda fn,exc,msg:core.try_do(lambda:fn(),lambda:(core.throw(CycleDenied(msg),None),None)[-1],exc);_x=lambda c,a=False,b=(OSError,ValueError):core.try_do(lambda:c(),lambda:a,b)
def runtime_root(root=None):root=(root or ROOT).resolve();_req(root==ROOT.resolve()and(root/'scripts/v342_cadence.py').is_file()and(root/'config/v342-publication-cadence.json').is_file(),'V342_ROOT_INVALID');_deny(lambda:core.assert_no_reparse(root,check_file=False),ValueError,'V342_ROOT_REPARSE_REFUSED');return root
def config(root):x=_deny(lambda:json.loads((root/'config/v342-publication-cadence.json').read_text(encoding='utf-8')),(OSError,ValueError),'V342_CADENCE_CONFIG_UNAVAILABLE');a={'schema':'V342_PUBLICATION_CADENCE_V1','auto_retry_failed_slot_once':True,'publication_utc_hours':list(cadence.UTC_SLOTS),'max_scheduled_publish_slots_per_utc_day':3,'max_signed_recovery_slots_per_utc_day':2,'retry_inclusive_puts_per_cycle':cadence.PUTS_PER_CYCLE,'conservative_partition_total_upper_bound':cadence.ACCOUNT_WORST,'minimum_margin':cadence.MARGIN,'utc_day_put_ledger_cap':cadence.PUT_LEDGER_CAP,'named_other_partitions_daily_worst':dict(cadence.NAMED_PARTITIONS_WORST),'other_products_partition_limit':cadence.OTHER_PARTITIONS_WORST,'other_products_partition_limit_owner_approval':cadence.OTHER_PARTITIONS_OWNER_APPROVAL};_req(not any((x.get(k)!=v for k,v in a.items()))and cadence.proof()['deterministic_partition_worst_case_daily']==cadence.ACCOUNT_WORST,'V342_CADENCE_CONFIG_DRIFT');return x
def verify_worker_binding(root):
 _req((c:=(root/'cloud/wrangler.v342.production.toml')).is_file(),'V342_DEPLOYED_WORKER_CONFIG_REQUIRED')
 try:
  with c.open('rb')as s:b=tomllib.load(s)
  v=b['vars'];a=[i for i in b['kv_namespaces']if i.get('binding')=='PUBLIC_CACHE'];_req(b.get('main')=='src/v213/v342-production-worker.ts'and len(a)==1 and(a[0].get('id')==sync.NS)and(b.get('triggers',{}).get('crons')==['0 2 * * *','0 10 * * *','0 18 * * *','40 * * * *'])and(v.get('V342_SEC_ONLY_MODE')=='true')and(v.get('GENERAL_QA_ENABLED')=='false')and(v.get('FREE_RELAY_ENABLED')=='false')and('V213_LINE_ACCESS_MODE'not in v or v['V213_LINE_ACCESS_MODE']in('owner_only','all_friends'))and('V21_SCHEDULED_PUSH_ENABLED'not in v or v['V21_SCHEDULED_PUSH_ENABLED']in('true','false')),'V342_DEPLOYED_WORKER_BINDING_MISMATCH');_req(v.get('V213_LINE_ACCESS_MODE')!='all_friends'or any((isinstance(x,dict)and x.get('name')=='V213_FRIEND_QA_GATE'and(x.get('class_name')=='V213FriendQaGate')for x in b.get('durable_objects',{}).get('bindings')or[])),'V342_DEPLOYED_WORKER_BINDING_MISMATCH')
 except(OSError,ValueError,KeyError,TypeError):raise CycleDenied('V342_DEPLOYED_WORKER_CONFIG_INVALID')from None
_run=lambda cmd,cwd,*,seconds,env=None:subprocess.run(cmd,cwd=cwd,stdout=subprocess.PIPE,stderr=subprocess.PIPE,encoding='utf-8',errors='replace',timeout=seconds,**{}if env is None else{'env':env});invoke_step=lambda cmd,cwd,*,seconds,env=None:_req(_run(cmd,cwd,seconds=seconds,env=env).returncode==0,'V342_CHILD_STEP_FAILED')
def real_refresh(root):
 o=''
 try:
  with _v.sec_fair_access(root):r=_run(['powershell.exe','-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',str(root/'scripts/run_v342_sec_refresh.ps1')],root,seconds=600,env=write_policy.ps_env());o=r.stdout;_req(r.returncode==0,'V342_CHILD_STEP_FAILED')
 except _v.SecLockBusy:raise CycleDenied('V342_SEC_LOCK_BUSY')from None
 except subprocess.TimeoutExpired as x:o=x.stdout;raise
 finally:refresh_step_log(root,o)
refresh_step_log=lambda root,o:[cadence.append_run_log(root,'refresh',m[1],f'exit={m[2]}:s={m[3]}')for m in re.finditer(r'(?m)^STEP ([a-z0-9_]{1,40}) exit=(-?\d{1,4}) seconds=(\d{1,6})',o.decode('utf-8','replace')if isinstance(o,bytes)else o or'')]
def _y():
 b={**os.environ,'PYTHONUTF8':'1'}
 for a in('SEC_CONTACT_EMAIL','SEC_CORE_USER_AGENT'):
  if not b.get(a):
   try:
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER,'Environment')as d:
     c,_=winreg.QueryValueEx(d,a)
     if isinstance(c,str)and c:b[a]=c
   except(ImportError,OSError,ValueError):pass
 return b
_j=lambda a:json.loads(a.read_text(encoding='utf-8'))
def real_macro(root,*,seconds=_b):
 if os.environ.get('V343_OPTIONS_DISABLED')=='1'or os.environ.get('V344_MACRO_DISABLED')=='1':return False
 try:
  (a:=(root/'data/v342-macro/industry_rotation_latest.json')).parent.mkdir(parents=True,exist_ok=True)
  with _v.sec_fair_access(root,wait_seconds=30):invoke_step([sys.executable,'-B',str(root/'scripts/industry_rotation.py'),'--refresh','--if-older-than-hours',str(_m),'--output',str(a)],root,seconds=max(1,min(_b,int(seconds))),env=_y())
  return a.is_file()
 except(CycleDenied,subprocess.TimeoutExpired,OSError,ValueError):return False
def real_options(root,*,seconds=_g):
 if os.environ.get('V343_OPTIONS_DISABLED')=='1':return False
 def c():
  (a:=(root/'data/v342-options/market_quotes_options.json')).parent.mkdir(parents=True,exist_ok=True);b=a.with_name(a.name+'.tmp');b.unlink(missing_ok=True)
  try:invoke_step([sys.executable,'-B',str(root/'scripts/build_market_quotes_options.py'),'--output',str(b),'--if-older-than-hours','0'],root,seconds=max(1,min(_g,int(seconds))));_req(b.is_file(),'V342_CHILD_STEP_FAILED');os.replace(b,a);return True
  finally:b.unlink(missing_ok=True)
 return _x(c,False,(CycleDenied,subprocess.TimeoutExpired,OSError,ValueError))
_i=lambda run:_x(lambda:len(_j(run/'objects.json')),0);_s=lambda root,run:_x(lambda:a if(b:=_j(root/'data/v342-sec-core/output/v342-seal-latest.json').get('fallback_seal_relative'))is not None and(a:=(root/b).resolve())and(root in a.parents)and _w.fullmatch(a.name)and(a!=run)and a.is_dir()else None,None,(OSError,ValueError,TypeError,KeyError))
def would_retain_no_change(run):return _x(lambda:(c:=products.parts((b:=_j(run/'objects.json')),(a:=_j(run/'pointer.raw.json'))))['core_run_id']==a['run_id']and(e:=carry.ranking_from_objects(b,a))is not None and((d:=carry.confirmed_snapshot(run.parent))is not None)and(write_policy.publication_due(d['ranking'],e,datetime.now(timezone.utc)+timedelta(seconds=_a))=='NO_CHANGE')and(not products.options_restored(c,d)),False,Exception)
def upload_option_blobs(root, run):
 if not(g:=[(k,v)for k,v in _j(run/'objects.json').items()if k.startswith(sync.BLOB_PREFIX)]):return True
 c=write_policy.PublicationWriteBudget(sync.LEDGER.with_name('ranking-kv-write-budget.json'));h=write_policy.PublicationWriteReservation(c,{'market':MARKET_PUTS_MAX});b=run/'.kv-stage-blobs';sync.ACTIVE_PUT_GATE,sync.ACTIVE_WRITE_BUDGET,sync.ACTIVE_WRITE_RESERVATION=(put_ledger.PutGate(root),c,h)
 try:
  if not h.authorize(datetime.now(timezone.utc)):return False
  h.select('market');b.mkdir(exist_ok=True);a=sync.load_ledger();e=time.time()
  for i,(d,f)in enumerate(g):
   if isinstance((l:=a.get(d[len(sync.BLOB_PREFIX):])),(int,float))and 0<=e-l<0.5*sync.BLOB_TTL_SECONDS:continue
   (m:=(b/f'blob-{i}.bin')).write_bytes(f.encode('utf-8'))
   if not sync.client_put(d,m,sync.BLOB_TTL_SECONDS)or(j:=sync.client_get(d))is None or sync.sha(j)!=sync.sha(f):return False
   a[d[len(sync.BLOB_PREFIX):]]=time.time()
  sync.save_ledger(a);return True
 except(OSError,ValueError,KeyError,TypeError,sync.WriteBudgetUnavailable):return False
 finally:sync.ACTIVE_PUT_GATE=sync.ACTIVE_WRITE_RESERVATION=sync.ACTIVE_WRITE_BUDGET=None;shutil.rmtree(b,ignore_errors=True)
def real_assemble(root):
 for b in('scripts/v342_sec_seal.py',):invoke_step([sys.executable,'-B',str(root/b)],root,seconds=180)
 return _deny(lambda:(_req(isinstance((a:=_j(root/'data/v342-sec-core/output/v342-seal-latest.json')['local_seal_relative']),str)and(not a.startswith(('/',chr(92))))and('..'not in Path(a).parts),'',ValueError),_req(root in(run:=(root/a).resolve()).parents and _w.fullmatch(run.name),'',ValueError),run)[2],(OSError,KeyError,ValueError,TypeError),'V342_SEAL_NOT_CREATED')
def valid_plan(run):
 def j():a=_j(run/'objects.json');m=(run/'pointer.raw.json').read_text(encoding='utf-8');b=json.loads(m);_req(_w.fullmatch(str(b.get('run_id','')))and 15<=len(a)<=15+CYCLE_BLOBS_MAX,'',ValueError);g=products.parts(a,b);i=carry.ranking_from_objects(a,b);_req(set(a)==set(g['physical'])|{f"snapshot:{b['run_id']}:{products.SEAL_KEY}"}and i is not None and(len(i.get('records',[]))==20),'',ValueError);f=json.loads(g['core']['v213:top20-report:latest']);_req(f.get('schema')=='V342_SEC_GROWTH_TOP20_V2'and f.get('published')is True and(f.get('publication_status')=='QUALIFIED')and(f.get('records')==f.get('ranks')),'',ValueError);l=f['coverage'];d=datetime.now(timezone.utc);_req(all((0<=(d-core.parse_utc_iso(l[k])).total_seconds()<=90*60 for k in('sec_identity_retrieved_at','sec_annual_retrieved_at'))),'',ValueError);h=products.write_plan(a,b,{},d,attempts=3);e=h['counts']['ranking'];c=h['counts']['market'];_req(0<e<=cadence.RANKING_PUTS_PER_CYCLE and c<=MARKET_PUTS_MAX and(c==0 if len(a)==15 else c==(len(a)-15)*cadence.RETRY_ATTEMPTS),'',ValueError);return(a,m,e)
 return _deny(j,(ValueError,KeyError,TypeError,OSError,OverflowError),'V342_SNAPSHOT_PLAN_INVALID')
def _l(run):_,_,a=valid_plan(run);_req(a<=cadence.RANKING_PUTS_PER_CYCLE,'V342_PLAN_OVER_CADENCE_PER_CYCLE');return a
prune_outcomes=lambda folder,keep=OUTCOMES_KEPT:sum((_x(lambda p=p:(p.unlink(),1)[1],0,OSError)for p in sorted([p for p in folder.glob('*.json')if re.fullmatch('[0-9a-f]{32}\\.json',p.name)and p.is_file()and(not p.is_symlink())],key=lambda x:(x.stat().st_mtime,x.name),reverse=True)[keep:]))
def actual_sync(root,run):
 outcome=root/'data/v342-publication/outcomes'/(uuid.uuid4().hex+'.json');outcome.parent.mkdir(parents=True,exist_ok=True);prune_outcomes(outcome.parent,OUTCOMES_KEPT-1);c=sys.argv;e=io.StringIO();d=io.StringIO();sync.ACTIVE_PUT_GATE=put_ledger.PutGate(root)
 try:
  args=["sync_sealed_snapshot_kv.py",'--run-dir',str(run),'--outcome-path',str(outcome)];sys.argv=args
  with contextlib.redirect_stdout(e),contextlib.redirect_stderr(d):b=sync.main()
 finally:sys.argv=c;sync.ACTIVE_PUT_GATE=None
 a=_deny(lambda:json.loads(outcome.read_text(encoding='utf-8')),(OSError,ValueError,TypeError),'V342_SYNC_OUTCOME_UNAVAILABLE')
 if b==0 and a.get('status')=='RETAINED_LAST_GOOD'and(a.get('phase')=='COMPLETE')and(a.get('retention_reason')=='NO_CHANGE'):return{'status':'RETAINED_LAST_GOOD','retention_reason':'NO_CHANGE','objects_verified':0,'pointer_state':'READBACK_CONFIRMED','real_sync':False}
 _req(b==0 and a.get('status')=='SUCCEEDED'and(a.get('phase')=='COMPLETE')and(a.get('pointer_state')=='READBACK_CONFIRMED'),'V342_SYNC_READBACK_NOT_CONFIRMED');return{'status':'PUBLISHED_READBACK_CONFIRMED','objects_verified':a.get('objects_verified',0),'pointer_state':'READBACK_CONFIRMED','real_sync':True}
def cycle(root=None,*,mode='scheduled',now=None):
 root=runtime_root(root);config(root);now=cadence.utc(now or clock.now());_req(mode!='recovery','V342_RECOVERY_DISABLED');_req(mode=='scheduled','V342_MODE_INVALID');g=root/'data/v342-publication/cadence-state.json';b,_=_deny(lambda:cadence.evaluate(cadence.read_state(g,now),now,'scheduled'),(cadence.CadenceDenied,OSError,ValueError),'V342_CADENCE_PREFLIGHT_REJECTED')
 rt=b not in cadence.ADMITTED and _retry_due(root,now,g)
 if b not in cadence.ADMITTED and not rt:return{'status':b,'publication_attempted':False,'kv_puts':0}
 if b=='ADMITTED_CATCHUP'and(not _x(lambda:(put_ledger.enabled(root),put_ledger.read(put_ledger.ledger_path(root),now))[0],False,(put_ledger.LedgerDenied,OSError,ValueError))):return{'status':'CATCHUP_SKIPPED_PUBLICATION_UNAVAILABLE','publication_attempted':False,'kv_puts':0}
 _req(put_ledger.enabled(root),'V342_PUBLICATION_NOT_ENABLED');_deny(lambda:put_ledger.read(put_ledger.ledger_path(root),now),(put_ledger.LedgerDenied,OSError,ValueError),'V342_PUT_LEDGER_UNAVAILABLE')
 if rt:_x(lambda:_rt(root).unlink(),None,OSError)
 h,_=_deny(lambda:cadence.admit(g,now,'recovery'if rt else'scheduled',signed_allowance=rt,commit=True),(cadence.CadenceDenied,OSError,ValueError),'V342_CADENCE_ADMISSION_REFUSED');_req(h in cadence.ADMITTED,'V342_CADENCE_ALREADY_SPENT')
 if rt:cadence.append_run_log(root,'retry','ADMITTED','recovery')
 try:r=_publish(root,now)
 except BaseException:
  # A15-01: unconfirmed slot -> one retry next hour
  rt or _x(lambda:core.atomic_write_bytes(_rt(root),json.dumps({'utc_day':now.strftime('%Y-%m-%d'),'hour':now.hour}).encode(),fsync_dir=False),None,(OSError,ValueError))
  raise
 _x(lambda:_rt(root).unlink(),None,OSError);return r
_rt=lambda root:root/'data/v342-publication/slot-retry.json'
# retry a later hour only while RECOVERY_MAX admits
_retry_due=lambda root,now,g:now.minute<15 and _x(lambda:(m:=_j(_rt(root)))['utc_day']==now.strftime('%Y-%m-%d')and int(m['hour'])<now.hour and cadence.evaluate(cadence.read_state(g,now),now,'recovery',signed_allowance=True)[0]in cadence.ADMITTED,False,(OSError,ValueError,AttributeError,KeyError,TypeError))
def _step(root,name,fn):
 t,ok=time.monotonic(),'FAILED'
 try:v=fn();ok='OK';return v
 finally:cadence.append_run_log(root,'step',name,f'{ok}:s={int(time.monotonic()-t)}')
def _publish(root,now):
 # A15-01: no dynamic_pool here (cold run hit 600 s); off-slot owns it
 e=time.monotonic();_step(root,'refresh',lambda:real_refresh(root))
 if offslot.load_fresh_cache(root,'macro_industry',now)is None and(i:=(_a-_h-(time.monotonic()-e)))>=_q:_step(root,'macro',lambda:_x(lambda:real_macro(root,seconds=min(_b,int(i))),False,Exception))
 if(i:=(_a-_h-(time.monotonic()-e)))>=_n:_step(root,'options',lambda:real_options(root,seconds=int(i)))
 run=_step(root,'assemble',lambda:real_assemble(root));_req(run.is_dir()and root in run.resolve().parents,'V342_STAGED_RUN_OUT_OF_ROOT');d=False
 try:c=_l(run)
 except CycleDenied:
  if(f:=(_s(root,run)if _i(run)>15 else None))is None:raise
  run=f;c=_l(run);d=True
 _req(cadence.utc(clock.now()).date()==now.date(),'V342_SLOT_DAY_CHANGED');a=False
 if _i(run)>15 and(not d):
  if would_retain_no_change(run):
   pass
  elif time.monotonic()-e<=_e and upload_option_blobs(root,run):a=True
  else:_req((f:=_s(root,run))is not None,'V342_OPTION_FALLBACK_UNAVAILABLE');run=f;c=_l(run)
 resp=_step(root,'sync',lambda:actual_sync(root,run));_req(resp.get("status") in ("PUBLISHED_READBACK_CONFIRMED", "RETAINED_LAST_GOOD")and resp.get('pointer_state')=='READBACK_CONFIRMED','V342_POINTER_UNCONFIRMED');return{'status':resp['status'],'publication_attempted':True,'kv_plan_max':c,'pointer_state':'READBACK_CONFIRMED','source':'SEC_ACC_BOUND','options_published':a,'real_sync':bool(resp.get('real_sync',False))}
def main(argv=None):
 p=argparse.ArgumentParser()
 for a,d in((('--runtime-root',),{'type':Path,'default':ROOT}),(('--mode',),{'choices':['scheduled','recovery'],'default':'scheduled'}),(('--preflight-only',),{'action':'store_true'})):p.add_argument(*a,**d)
 args=p.parse_args(argv);root=None
 try:
  root=runtime_root(args.runtime_root)
  if args.preflight_only:config(root);c={'status':'V342_INSTALLED_PREFLIGHT_OK','executed':False,'kv_puts':0}
  else:verify_worker_binding(root);c=cycle(root,mode=args.mode)
  print(json.dumps(c,sort_keys=True,separators=(',',':')))
  if not args.preflight_only:cadence.append_run_log(root,'cycle','OK',str(c.get('status','')))
  return 0
 except CycleDenied as e:
  b=str(e);print('V342_SCHEDULED_CYCLE_FAILED'+(' code='+b if re.fullmatch('V342_[A-Z0-9_]{1,60}',b)else ''),file=sys.stderr)
  if root is not None:cadence.append_run_log(root,'cycle','FAILED',b if re.fullmatch('V342_[A-Z0-9_]{1,60}',b)else '')
  return 1
 except(subprocess.TimeoutExpired,OSError,ValueError)as e:
  print('V342_SCHEDULED_CYCLE_FAILED',file=sys.stderr)
  if root is not None:cadence.append_run_log(root,'cycle','FAILED',type(e).__name__)
  return 1
 except Exception as e:
  if root is not None:cadence.append_run_log(root,'cycle','CRASHED',type(e).__name__)
  raise
if __name__=='__main__':sys.exit(main())
