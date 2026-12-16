import sys as _sys_p,pathlib as _pl_p;_sd_p=str(_pl_p.Path(__file__).resolve().parent);_sd_p in _sys_p.path or _sys_p.path.insert(0,_sd_p);import argparse,itertools,json,os,re,shutil,subprocess,sys,time;from datetime import datetime,timezone;from pathlib import Path;import core_primitives as cp_mod,public_options_provider_gate as core,ranking_write_policy as write_policy,ranking_write_policy as carry;ROOT=Path(__file__).resolve().parents[1];_3,_4,_H,_af,_ap,_cq=(carry.plain_path,core.req,timezone.utc,re.compile,re.search,re.fullmatch);CLOUD_DIR=ROOT/'cloud';NS='96142af40b5d4213862d5483fe3a66da';REMOTE='--remote';ATTEMPTS=3;RETRY_SECONDS=5.0;AUTH_RETRY_SECONDS=15.0;LAST_ERROR=[];LAST_CALL={'attempts':0,'exit_code':None,'error_category':'NONE'};LAST_CALL_DETAIL={'http_status':None,'provider_code':None};TOTAL_ATTEMPTS=PUT_ATTEMPTS=0;ACTIVE_WRITE_BUDGET=ACTIVE_WRITE_RESERVATION=ACTIVE_PUT_GATE=None;BLOB_PREFIX='blob:v1:';RUN_KEY_TTL_SECONDS=14*86400;BLOB_TTL_SECONDS=30*86400;BLOB_REUSE_SECONDS=20*86400;LEDGER=ROOT/'data'/'cache'/'kv-blob-ledger.json';RUN_ID=_af('\\d{8}T\\d{6}Z-[0-9a-f]{12}');_l=_af('[0-9a-f]{64}');KV_DAILY_LIMIT='DAILY_KV_LIMIT';TRANSIENT_CATEGORIES={'NETWORK_FAILURE','TRANSIENT_HTTP','TIMEOUT'};KV_GET_HTTP_STATUS=_af('Failed to fetch \\S+ - (\\d{3}):');_n=_af('\\x1b\\[[0-?]*[ -/]*[@-~]');CRLF='\r\n';_m=frozenset(set('NONE AUTHENTICATION_ERROR DAILY_KV_LIMIT NETWORK_FAILURE TRANSIENT_HTTP TIMEOUT UNKNOWN CLI_UNAVAILABLE CLI_LAUNCH_FAILED LOCAL_IO_FAILURE OUTCOME_WRITE_FAILED'.split()));OUTCOME_WIRE_VALUES={'SYNC':{'status':frozenset({'FAILED','SUCCEEDED','RETAINED_LAST_GOOD'}),'phase':frozenset(set('INPUT PREFLIGHT OBJECT_PUT OBJECT_READBACK POINTER_PUT POINTER_READBACK LOCAL_LEDGER COMPLETE'.split())),'pointer_state':frozenset({'NOT_ATTEMPTED','ATTEMPTED_UNCONFIRMED','READBACK_CONFIRMED'}),'error_category':_m|{'READBACK_MISMATCH','INPUT_INVALID','BOOTSTRAP_REQUIRED','WRITE_BUDGET_UNAVAILABLE'},'retention_reason':frozenset({None,'NO_CHANGE','WRITE_BUDGET','DAILY_KV_LIMIT','CANDIDATE_UNAVAILABLE'})},'WATCHDOG':{'status':frozenset({'FAILED','SUCCEEDED'}),'phase':frozenset(set('INPUT POINTER_READ POINTER_PARSE REPORT_READ REPORT_PARSE COMPLETE'.split())),'pointer_state':frozenset({'NOT_ATTEMPTED'}),'error_category':_m|{'PARSE_FAILED'},'retention_reason':frozenset({None})}};sha=core.sha256_text;_try=cp_mod._try;CliUnavailable=type('CliUnavailable',(RuntimeError,),{});WriteBudgetUnavailable=type('WriteBudgetUnavailable',(RuntimeError,),{})
def _cli_command():
 try:j=lambda p:json.loads(p.read_text('utf-8'));d=CLOUD_DIR/'node_modules'/'wrangler';b=CLOUD_DIR/'node_modules'/'wrangler'/'bin'/'wrangler.js';a=os.getenv('PROJECT_NODE')or os.getenv('NODE_FOR_RUNNER')or shutil.which('node');v=j(CLOUD_DIR/'package-lock.json')['packages']['node_modules/wrangler']['version'];_4(a and Path(a).is_file()and b.is_file()and(j(CLOUD_DIR/'package.json')['devDependencies']['wrangler']==v==j(d/'package.json')['version']),'',CliUnavailable);return[str(Path(a).resolve()),str(b)]
 except(OSError,ValueError,KeyError,TypeError)as c:raise CliUnavailable()from c
def _run_cli(args):
 a=_cli_command()
 if args[:3]==['kv','key','put']:_4(ACTIVE_PUT_GATE is not None and ACTIVE_WRITE_RESERVATION is not None,'V342_PARTITION_RESERVATION_REQUIRED',WriteBudgetUnavailable);_4(ACTIVE_PUT_GATE.permit(),'V342_PUT_GATE_STOP',WriteBudgetUnavailable);_4(ACTIVE_WRITE_RESERVATION.launch(ACTIVE_PUT_GATE.now()),'V342_PARTITION_RESERVATION_EXHAUSTED',WriteBudgetUnavailable)
 return subprocess.run([*a,*args],cwd=str(CLOUD_DIR),capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=300)
def _f(l,j):
 d=[_n.sub('',s or '')for s in(l,j)];a='\n'.join(d);h={int(c)for c in re.findall('\\[\\s*code\\s*:\\s*(\\d{1,6})\\s*\\]',a,re.I)if 1<=int(c)<=999999};b={int(v)for v in re.findall('\\b(?:HTTP(?:\\s+status)?|status(?:\\s+code)?)[\\s:=]+([1-5]\\d\\d)\\b',a,re.I)}|{int(v)for v in KV_GET_HTTP_STATUS.findall(a)if 100<=int(v)<=599};g=bool(_ap('(?m)^\\s*AuthenticationError(?:\\s*:|\\s*$)|\\[ERROR\\][^\\r\\n]*\\bAuthenticationError\\b',a,re.I))
 for m in d:
  for n in(m,*m.splitlines()):
   if isinstance((i:=_try(lambda c=n:json.loads(c),None,(ValueError,TypeError))),dict):
    if i.get('success')is False:h.update((e['code']for e in i.get('errors')or[]if isinstance(e,dict)and type(e.get('code'))is int and(1<=e['code']<=999999)));b.update((v for f in('status','status_code','statusCode')if type((v:=i.get(f)))is int and 100<=v<=599))
    g=g or(i.get('name')=='AuthenticationError'and any((isinstance(i.get(k),str)for k in('message','stack'))))
 return(a,h,b,g)
def classify_cli_error(stdout,stderr):a,b,_,c=_f(stdout,stderr);d=int(m.group(1))if(m:=KV_GET_HTTP_STATUS.search(a))else None;return 'AUTHENTICATION_ERROR'if 10000 in b or c else KV_DAILY_LIMIT if 10048 in b or _ap('\\[ERROR\\][^\\r\\n]*\\bfree usage limit\\b',a,re.I)else 'TRANSIENT_HTTP'if 7009 in b or _ap('(?:HTTP(?:\\s+status)?|status(?:\\s+code)?)[\\s:=]+(?:429|5\\d\\d)\\b',a,re.I)else 'NETWORK_FAILURE'if _ap('\\b(?:ETIMEDOUT|ECONNRESET|ECONNREFUSED|EAI_AGAIN|ENETUNREACH|FetchError)\\b|fetch failed|network error',a,re.I)else 'TRANSIENT_HTTP'if d is not None and(d==429 or 500<=d<=599)else 'UNKNOWN'
_cli_failure_detail=lambda stdout,stderr:(lambda b,a:{'http_status':next(iter(a))if len(a)==1 else None,'provider_code':next(iter(b))if len(b)==1 else None})(*_f(stdout,stderr)[1:3]);_g=lambda a:_try(lambda:bool((c:=a[3]).startswith(BLOB_PREFIX)and '--path'in a and((b:=_run_cli(['kv','key','get',c,'--namespace-id',NS,REMOTE])).returncode==0)and(b.stdout.rstrip(CRLF)==Path(a[a.index('--path')+1]).read_bytes().decode().rstrip(CRLF))),False,(OSError,ValueError,IndexError,UnicodeError,CliUnavailable,WriteBudgetUnavailable,subprocess.SubprocessError))
def _run_with_retry(args):
 global TOTAL_ATTEMPTS,PUT_ATTEMPTS;a=0;f=args[:3]==['kv','key','put'];b=0;LAST_ERROR.clear();j=lambda q=None,o='',e='':subprocess.CompletedProcess(args,q,o,e)
 for i in range(1,ATTEMPTS+1):
  d=ACTIVE_WRITE_RESERVATION.remaining if f and ACTIVE_WRITE_RESERVATION is not None else None
  try:p=_run_cli(args);a+=1;g='NONE'if p.returncode==0 else classify_cli_error(p.stdout,p.stderr)
  except CliUnavailable:p=j();g='CLI_UNAVAILABLE'
  except WriteBudgetUnavailable:p=j();g='WRITE_BUDGET_UNAVAILABLE'
  except subprocess.TimeoutExpired as k:a+=1;l,n=(v.decode('utf-8','replace')if isinstance(v,bytes)else v or '' for v in(k.stdout,k.stderr));p=j(None,l,n);g='TIMEOUT'if(c:=classify_cli_error(l,n))=='UNKNOWN'else c
  except OSError:a+=1;p=j();g='CLI_LAUNCH_FAILED'
  if d is not None:b+=d-ACTIVE_WRITE_RESERVATION.remaining
  LAST_CALL.update(attempts=a,exit_code=p.returncode,error_category=g);LAST_CALL_DETAIL.update(_cli_failure_detail(p.stdout,p.stderr)if p.returncode!=0 else{'http_status':None,'provider_code':None})
  if p.returncode==0:break
  LAST_ERROR[:]=[g]
  if f and g in TRANSIENT_CATEGORIES and _g(args):p=j(0);LAST_CALL.update(attempts=a,exit_code=0,error_category='NONE');LAST_ERROR.clear();break
  m=KV_GET_HTTP_STATUS.search(f"{p.stdout or ''}\n{p.stderr or ''}");h=g=='AUTHENTICATION_ERROR'or(g=='UNKNOWN'and p.returncode is not None and bool(m and int(m.group(1))==401))
  if g not in TRANSIENT_CATEGORIES and(not h)or i==ATTEMPTS:break
  time.sleep((AUTH_RETRY_SECONDS if h else RETRY_SECONDS)*i)
 TOTAL_ATTEMPTS+=a
 if f and ACTIVE_WRITE_RESERVATION is not None:ACTIVE_WRITE_RESERVATION.retire(ATTEMPTS-b)
 PUT_ATTEMPTS+=int(f)*a
 if LAST_CALL['error_category']==KV_DAILY_LIMIT and ACTIVE_WRITE_BUDGET is not None:ACTIVE_WRITE_BUDGET.stop_until_reset(datetime.now(_H))
 return p
client_put=lambda key,local_path,ttl=None:_run_with_retry(['kv','key','put',key,'--path',str(local_path),'--namespace-id',NS,REMOTE,*(['--ttl',str(ttl)]if ttl else[])]).returncode==0
def client_get(key):return p.stdout.rstrip(CRLF)if(p:=_run_with_retry(['kv','key','get',key,'--namespace-id',NS,REMOTE])).returncode==0 else None
def load_ledger(path=None):return _try(lambda:{str(k):float(v)for k,v in a.items()}if isinstance((a:=json.loads(_3(path or LEDGER).read_text('utf-8'))),dict)else{},{},(OSError,ValueError,TypeError))
save_ledger=lambda ledger,path=None:core.atomic_write_json(_3(path or LEDGER),{k:v for k,v in ledger.items()if v>=time.time()-BLOB_TTL_SECONDS})
def validate_outcome_wire(b):a=OUTCOME_WIRE_VALUES.get(b.get('operation'));_4(a is not None and(not any((b.get(f)not in c for f,c in a.items()))),'OUTCOME_WIRE_INVALID');return
_o=lambda a:{'schema_version':1,'operation':a,'status':'FAILED','phase':'INPUT','error_category':'UNKNOWN','pointer_state':'NOT_ATTEMPTED','run_id':'','cli_attempts_total':0,'last_cli_attempts':0,'last_cli_exit_code':None,'objects_uploaded':0,'objects_reused':0,'objects_verified':0,'failed_objects':[],'writes_reserved':0,'writes_attempted':0,'ranking_allowance':400,'market_allowance':600,'daily_limit':1000,'ranking_writes_reserved':0,'market_writes_reserved':0,'ranking_writes_attempted':0,'market_writes_attempted':0,'retention_reason':None,'retained_run_id':None}
def _a(a,b=None):
 a.update(cli_attempts_total=TOTAL_ATTEMPTS,last_cli_attempts=LAST_CALL['attempts'],last_cli_exit_code=LAST_CALL['exit_code'],error_category=b or LAST_CALL['error_category'],writes_attempted=PUT_ATTEMPTS)
 if ACTIVE_WRITE_RESERVATION is not None:
  a['writes_reserved']=ACTIVE_WRITE_RESERVATION.reserved
  for d,c in(('_writes_reserved',ACTIVE_WRITE_RESERVATION.reserved_by_product),('_writes_attempted',ACTIVE_WRITE_RESERVATION.attempted)):a.update({k+d:v for k,v in c.items()})
 return
def _c(a,b):
 if not a['failed_objects']:c=b.split(':',2)[1]if b.startswith('v213:')else '';d=BLOB_PREFIX if b.startswith(BLOB_PREFIX)else 'snapshot:'if b.startswith('snapshot:')else('v213:'+c if _cq('[a-z0-9_-]{1,32}',c)else 'v213:other')if b.startswith('v213:')else 'unknown';a['failed_objects'].append({'key_kind':d,'http_status':LAST_CALL_DETAIL['http_status'],'provider_code':LAST_CALL_DETAIL['provider_code'],'attempt_count':LAST_CALL['attempts']})
 return
def _j(a,c=None,b=None):
 _a(a,b)
 if c is not None:_c(a,c)
 return 1
def _i(b,a,c):
 _a(b,'BOOTSTRAP_REQUIRED'if a is None else 'NONE');b['retention_reason']=c
 if a is not None:b.update(status='RETAINED_LAST_GOOD',phase='COMPLETE',retained_run_id=a['run_id'])
 return 1 if a is None else 0
def _d(b,e,a=None):_4(isinstance(b,dict)and isinstance((d:=b.get('sha256')),str)and _l.fullmatch(d)and(type((f:=b.get('utf8_bytes')))is int)and(0<=f)and(a is None or f<=a),'');c=client_get(e);_4(c is None or(len(c.encode())==f and sha(c)==d),'');return c
def _e(a=None):
 if a is not None:a['phase']='POINTER_READ'
 if(h:=client_get('snapshot:current'))is None:return
 if a is not None:a['phase']='POINTER_PARSE'
 e=json.loads(h);_4(isinstance(e,dict)and isinstance((g:=e.get('run_id')),str)and RUN_ID.fullmatch(g),'')
 if a is not None:_4(isinstance(e.get('seal_sha256'),str)and _l.fullmatch(e['seal_sha256']),'')or a.__setitem__('phase','POINTER_READ')
 if(c:=client_get((f:=f'snapshot:{g}:{carry.SEALED_MANIFEST_KEY}')))is None:return
 if a is not None:a['phase']='POINTER_PARSE';_4(len(c.encode())<=32768,'')
 _4(sha(c)==e.get('seal_sha256'),'');b=json.loads(c);d=b.get('core_run_id',g);_4(isinstance(b,dict)and b.get('run_id')==g and isinstance(b.get('objects'),dict)and isinstance(d,str)and RUN_ID.fullmatch(d),'');return(h,e,f,c,b,d)
READBACK_TRIES=12;READBACK_POLL_SECONDS=10.0;READBACK_BUDGET_SECONDS=120.0;_RB_SPENT=[0.0]
def _readback(key,want_sha):
 for a in range(READBACK_TRIES):
  c=time.monotonic();b=client_get(key);_RB_SPENT[0]+=time.monotonic()-c if a else 0.0
  if b is not None and sha(b)==want_sha:return b
  if a==READBACK_TRIES-1 or LAST_CALL['error_category']in{KV_DAILY_LIMIT,'AUTHENTICATION_ERROR'}or _RB_SPENT[0]+READBACK_POLL_SECONDS>READBACK_BUDGET_SECONDS:return b
  time.sleep(READBACK_POLL_SECONDS);_RB_SPENT[0]+=READBACK_POLL_SECONDS
SNAPSHOTS_KEPT=30;PRUNE_SECONDS=20.0;_p=lambda d:d.is_symlink()or bool(getattr(d,'is_junction',lambda:False)())
def _prune_snapshots(run_dir,keep=SNAPSHOTS_KEPT):
 b=run_dir.parent;a={run_dir.name};c=time.monotonic()
 try:
  for i in(carry.CONFIRMED_NAME,carry.AMBIGUOUS_NAME):
   if(e:=(b/i)).exists():a.add((j:=json.loads(e.read_text('utf-8'))['run_id']));g=json.loads((b/j/'objects.json').read_text('utf-8'));a.update((m[1]for k in g if(m:=re.match('snapshot:(\\d{8}T\\d{6}Z-[0-9a-f]{12}):',k))));a.add(json.loads(g.get(f'snapshot:{j}:{carry.SEALED_MANIFEST_KEY}')or '{}').get('core_run_id'))
  h=sorted((d for d in b.iterdir()if RUN_ID.fullmatch(d.name)and d.is_dir()and(not _p(d))),key=lambda d:d.name)
 except(OSError,ValueError,KeyError,TypeError):return 0
 f=list(itertools.takewhile(lambda d:time.monotonic()-c<=PRUNE_SECONDS,[d for d in h[:-keep]if d.name not in a]if keep>0 else[]))
 for d in f:shutil.rmtree(d,ignore_errors=True)
 return len(f)
def _h(a):_3(a/carry.AMBIGUOUS_NAME).unlink(missing_ok=True)
def _recover_pending(root):
 c=(dict(LAST_CALL),dict(LAST_CALL_DETAIL),TOTAL_ATTEMPTS)
 try:
  d=json.loads(_3(root/carry.AMBIGUOUS_NAME).read_text('utf-8'));g=d['run_id'];f=d['pointer_sha256']
  if not(isinstance(g,str)and RUN_ID.fullmatch(g)and isinstance(f,str)and _l.fullmatch(f)):return False
  a=_3(root/g);j=_3(a/'pointer.raw.json').read_bytes();h=client_get('snapshot:current')
  if carry.sha256_hex(j)!=f or h is None or sha(h)!=sha(j.decode().strip()):return False
  i=min(time.time(),datetime.strptime(g[:16],'%Y%m%dT%H%M%SZ').replace(tzinfo=_H).timestamp());e=json.loads(_3(a/'objects.json').read_text('utf-8'));b=load_ledger();b.update({k[len(BLOB_PREFIX):]:i for k in e if k.startswith(BLOB_PREFIX)and k[len(BLOB_PREFIX):]not in b});save_ledger(b);carry.confirm_snapshot(a);_h(root);shutil.rmtree(a/'.kv-stage',ignore_errors=True);return True
 except(OSError,ValueError,KeyError,TypeError):return False
 finally:LAST_CALL.update(c[0]);LAST_CALL_DETAIL.update(c[1]);globals().__setitem__('TOTAL_ATTEMPTS',c[2])
def _discover_last_good(snapshot_root):
 from publish_sealed_snapshot import MACRO_KEY,OBJECT_KEYS
 try:
  if(k:=_e())is None:return(None,LAST_CALL_DETAIL['http_status']==404)
  q,s,i,g,c,h=k;t=s['run_id'];o=c['objects'];_4(1<=len(o)<=4096,'');l=f'snapshot:{t}:';e=f'snapshot:{h}:';a={i:g}
  for d,j in o.items():
   p=(l if 'core_run_id'in c and d=='last_successful_pipeline_timestamp'else e)+d if d in(*OBJECT_KEYS,MACRO_KEY)else f"{BLOB_PREFIX}{j.get('sha256','')}"
   if p not in a:
    if(r:=_d(j,p))is None:return(None,False)
    a[p]=r
  if carry.ranking_from_objects(a,s)is None:return(None,client_get('snapshot:current')==q)
  if client_get('snapshot:current')!=q:return(None,False)
  f=_3(snapshot_root/t)
  for d,m in(('objects.json',json.dumps(a,ensure_ascii=False,separators=(',',':')).encode()),('pointer.raw.json',q.encode())):
   if(n:=_3(f/d)).exists():
    if(lambda b:json.loads(b)!=a if d=='objects.json'else b!=m)(n.read_bytes()):return(None,False)
   else:f.mkdir(parents=True,exist_ok=True);n.write_bytes(m)
  carry.confirm_snapshot(f);return(carry.confirmed_snapshot(snapshot_root),False)
 except(ValueError,KeyError,TypeError):return(None,False)
def _k(b,c,d,f,a,i):
 e=a.parts(c['objects'],c['pointer']);_4(b['core_run_id']==e['core_run_id']and{k:v for k,v in b['core'].items()if k!=a.PIPELINE_KEY}=={k:v for k,v in e['core'].items()if k!=a.PIPELINE_KEY},'UNCONFIRMED_CORE_REUSE');g=b['manifest']['ranking_persisted_at'];h=e['manifest'].get('ranking_persisted_at',e['manifest']['generated_at'])
 if a.instant(g)==a.instant(h):_4({k:v for k,v in b['lazy'].items()if k in a.RANKING_KEYS}=={k:v for k,v in e['lazy'].items()if k in a.RANKING_KEYS},'UNCONFIRMED_RANKING_REUSE')
 else:_4(a.instant(g)==a.instant(b['manifest']['generated_at'])and d is not None and(i.publication_due(c['ranking'],d,f)!='NO_CHANGE'),'UNCONFIRMED_RANKING_CLOCK')
 return
def sync_run(c,a):
 global ACTIVE_WRITE_BUDGET,ACTIVE_WRITE_RESERVATION;l=write_policy;c=_3(c);e=json.loads(_3(c/'objects.json').read_text('utf-8'));h=json.loads((t:=_3(c/'pointer.raw.json').read_text('utf-8').strip()));_4(isinstance(e,dict)and e and all((isinstance(k,str)and isinstance(v,str)for k,v in e.items())),'');_4(isinstance(h,dict)and RUN_ID.fullmatch(str(h.get('run_id',''))),'');a['run_id']=h['run_id'];n=f"snapshot:{a['run_id']}:";f=l.parts(e,h)if n+carry.SEALED_MANIFEST_KEY in e else None;q=set(f['physical'])|{n+carry.SEALED_MANIFEST_KEY}if f else None
 for A,r in e.items():
  _4(not r.endswith(('\r','\n')),'')
  if A.startswith(BLOB_PREFIX):_4(_l.fullmatch((d:=A[len(BLOB_PREFIX):]))and sha(r)==d,'')
  elif q is not None and 'core_run_id'in f['manifest']and(A not in q)or((q is None or 'core_run_id'not in f['manifest'])and(not A.startswith(n)or A==n)):cp_mod.throw(ValueError())
 _RB_SPENT[0]=0.0;_recover_pending(c.parent);x,a['phase']=(sorted(e.items()),'PREFLIGHT');i=carry.ranking_from_objects(e,h);b=carry.confirmed_snapshot(c.parent);B=ACTIVE_WRITE_BUDGET=write_policy.PublicationWriteBudget(LEDGER.with_name('ranking-kv-write-budget.json'));b,m=_discover_last_good(c.parent)if b is None and f is not None else(b,False);s=datetime.now(_H)
 if f is not None and i is None and(b is not None or not m):return _i(a,b,'CANDIDATE_UNAVAILABLE')
 if f is not None and f['core_run_id']!=h['run_id']:
  if b is None:return _i(a,None,'CANDIDATE_UNAVAILABLE')
  _k(f,b,i,s,l,write_policy)
 elif i is not None and write_policy.publication_due(b['ranking']if b else None,i,s)=='NO_CHANGE'and(not write_policy.options_restored(f,b)):return _i(a,b,'NO_CHANGE')
 w=load_ledger();H=time.time();z=l.write_plan(e,h,w,s,ATTEMPTS,BLOB_REUSE_SECONDS);o=z['reused'];C=z['counts'];g=ACTIVE_WRITE_RESERVATION=write_policy.PublicationWriteReservation(B,C)
 if not g.authorize(datetime.now(_H)):return _i(a,b,'WRITE_BUDGET')
 a['writes_reserved'],a['objects_reused']=(g.reserved,len(o));p=_3(c/'.kv-stage');p.mkdir(exist_ok=True);j={k:F for G,(k,r)in enumerate(x)if k not in o and((F:=(p/f'object-{G}.bin')).write_bytes(r.encode())or True)};(D:=(p/'__pointer.bin')).write_bytes(t.encode());a['phase']='OBJECT_PUT'
 for k,F in j.items():
  g.select(z['assignment'][k])
  if not client_put(k,F,BLOB_TTL_SECONDS if k.startswith(BLOB_PREFIX)else RUN_KEY_TTL_SECONDS):
   _a(a)
   if a['error_category']in{KV_DAILY_LIMIT,'WRITE_BUDGET_UNAVAILABLE'}:return _i(a,b,KV_DAILY_LIMIT if a['error_category']==KV_DAILY_LIMIT else 'WRITE_BUDGET')
   _c(a,k);return 1
  a['objects_uploaded']+=1
 print(f"OBJECTS_UPLOADED {a['objects_uploaded']} BLOBS_REUSED {len(o)}");a['phase']='OBJECT_READBACK'
 for k,r in x:
  if(E:=_readback(k,sha(r)))is None or sha(E)!=sha(r):_j(a,k,'READBACK_MISMATCH'if E is not None else None);return _i(a,b,KV_DAILY_LIMIT)if a['error_category']==KV_DAILY_LIMIT else 1
  a['objects_verified']+=1
 print(f"READBACK_VERIFIED {a['objects_verified']}");a['phase']='POINTER_PUT'
 try:carry.mark_pointer_pending(c)
 except(OSError,ValueError):return _j(a,b='LOCAL_IO_FAILURE')
 y=PUT_ATTEMPTS;g.select(z['assignment']['snapshot:current'])
 if(I:=client_put('snapshot:current',D))or PUT_ATTEMPTS>y or LAST_CALL['error_category']!='WRITE_BUDGET_UNAVAILABLE':a['pointer_state']='ATTEMPTED_UNCONFIRMED'
 if not I:return _j(a,'snapshot:current')
 a['phase']='POINTER_READBACK'
 if(u:=_readback('snapshot:current',sha(t)))is None or sha(u)!=sha(t):return _j(a,'snapshot:current','READBACK_MISMATCH'if u is not None else None)
 a['pointer_state']='READBACK_CONFIRMED';print(f"POINTER_LAST {a['run_id']}");a['phase']='LOCAL_LEDGER';w.update({k[len(BLOB_PREFIX):]:H for k in j if k.startswith(BLOB_PREFIX)and k not in o});save_ledger(w);carry.confirm_snapshot(c);_h(c.parent);shutil.rmtree(p,ignore_errors=True);_prune_snapshots(c);_a(a,'NONE');a.update(status='SUCCEEDED',phase='COMPLETE');return 0
_b=lambda a:None if not isinstance(a,str)or not _cq('\\d{4}-\\d{2}-\\d{2}T\\d{2}:\\d{2}:\\d{2}(?:\\.\\d{1,6})?(?:Z|\\+00:00)',a)else _try(lambda:datetime.fromisoformat(a.replace('Z','+00:00')).astimezone(_H).isoformat(),None,ValueError)
def read_freshness(a):
 if(o:=_e(a))is None:return _j(a)
 g,l,_,_,c,d=o;_4(type(c.get('schema_version'))is int and c['schema_version']==1 and(c.get('transaction_id')==l.get('transaction_id')),'');q=_b(c.get('generated_at'));b=_b(c.get('public_data_as_of'));e='core_run_id'in c;_4(e==('ranking_persisted_at'in c)and q is not None and(q==_b(l.get('promoted_at')))and(b is not None)and(b==_b(l.get('public_data_as_of'))),'')
 if e:_4((m:=_b(c['ranking_persisted_at']))is not None and datetime.fromisoformat(m)<=datetime.fromisoformat(q),'')
 k=lambda h,s:_d(c['objects'].get(h),f'snapshot:{s}:{h}',2*1024*1024);a['phase']='POINTER_READ'
 if(j:=k('last_successful_pipeline_timestamp',l['run_id']if e else d))is None:return _j(a)
 _4(j==c['generated_at'if e else 'public_data_as_of'],'');a.update(run_id=l['run_id'],core_run_id=d,anchor=_b(j),public_data_as_of=b,top20_state='UNKNOWN',report_generated_at=None);a['phase']='REPORT_READ'
 if(r:=k('v213:top20-report:latest',d))is None:_a(a);a['top20_state']='REPORT_READ_FAILED';return 1
 a['phase'],f=('REPORT_PARSE',json.loads(r));_4(isinstance(f,dict),'')
 if f.get('status')=='INSUFFICIENT_EVIDENCE':a['top20_state']='INSUFFICIENT'
 else:p=f.get('records');n=_b(f.get('generated_at'));_4(isinstance(p,list)and n is not None,'');a.update(top20_state=f'RECORDS_{len(p)}',report_generated_at=n)
 a['phase']='POINTER_READ'
 if(i:=client_get('snapshot:current'))is None:return _j(a)
 _4(i==g,'');_a(a,'NONE');a.update(status='SUCCEEDED',phase='COMPLETE');return 0
def main():
 global TOTAL_ATTEMPTS,PUT_ATTEMPTS,ACTIVE_WRITE_BUDGET,ACTIVE_WRITE_RESERVATION;TOTAL_ATTEMPTS=PUT_ATTEMPTS=0;ACTIVE_WRITE_BUDGET=ACTIVE_WRITE_RESERVATION=None;LAST_CALL.update(attempts=0,exit_code=None,error_category='NONE');LAST_CALL_DETAIL.update(http_status=None,provider_code=None);g=argparse.ArgumentParser();f=g.add_mutually_exclusive_group(required=True);f.add_argument('--run-dir');f.add_argument('--read-freshness',action='store_true');g.add_argument('--outcome-path',type=Path);c=g.parse_args();a=_o('WATCHDOG'if c.read_freshness else 'SYNC');b=None;d=1
 if c.outcome_path is not None:
  try:b=c.outcome_path.open('x',encoding='utf-8')
  except(OSError,ValueError):_a(a,'OUTCOME_WRITE_FAILED')
 try:
  if c.outcome_path is None or b is not None:d=read_freshness(a)if c.read_freshness else sync_run(Path(c.run_dir),a)
 except(ValueError,KeyError,TypeError):_a(a,'PARSE_FAILED'if c.read_freshness else 'INPUT_INVALID')
 except OSError:_a(a,'LOCAL_IO_FAILURE')
 except Exception:_a(a,'UNKNOWN')
 ACTIVE_WRITE_BUDGET=ACTIVE_WRITE_RESERVATION=None;validate_outcome_wire(a)
 if b is not None:
  try:
   with b:json.dump(a,b,separators=(',',':'),allow_nan=False)
  except(OSError,ValueError):a.update(status='FAILED',error_category='OUTCOME_WRITE_FAILED');d=1
 e='WATCHDOG_OUTCOME'if c.read_freshness else 'SYNC_OUTCOME';print(e+' '+json.dumps(a,separators=(',',':'),allow_nan=False))
 if d:print(f"{e}_FAILED phase={a['phase']} category={a['error_category']} attempts={a['last_cli_attempts']} pointer_state={a['pointer_state']}",file=sys.stderr)
 return d
if __name__=='__main__':sys.exit(main())
