import sys as _sys_p,pathlib as _pl_p;_sd_p=str(_pl_p.Path(__file__).resolve().parent);_sd_p in _sys_p.path or _sys_p.path.insert(0,_sd_p);import json,os,random,re,subprocess,time;from contextlib import contextmanager;from dataclasses import dataclass;from datetime import datetime,timedelta,timezone;from pathlib import Path;import core_primitives as cp;_ac,_as,_bf,_bx=(cp.sha256_hex,timezone.utc,re.compile,cp.canon_bytes);_n=21600;_F=_bf('[A-Z0-9][A-Z0-9.^=-]{0,15}\\Z');_G=_bf('[0-9a-f]{64}');_req=cp.req
def _C(a):_req(isinstance(a,datetime)and a.tzinfo is not None and(a.utcoffset()is not None),'RANKING_CLOCK_INVALID');return a.astimezone(_as)
def _x(a):_req(isinstance((b:=a.get('generated_at',a.get('asof_utc'))),str),'RANKING_CLOCK_INVALID');return cp.try_do(lambda:_C(datetime.fromisoformat(b.replace('Z','+00:00'))),lambda:(cp.throw(ValueError('RANKING_CLOCK_INVALID'),None),None)[-1],ValueError)
def _g(c):b=c.get('top',c.get('records',c.get('ranked')))if isinstance(c,dict)else None;_req(isinstance(b,list)and 10<=len(b)<=20,'RANKING_TOP_INVALID');a=[r.get('symbol',r.get('ticker'))if isinstance(r,dict)else r for r in b];_req(all((isinstance(s,str)and _F.fullmatch(s)for s in a))and len(set(a))==len(a),'RANKING_TOP_INVALID');return _ac(json.dumps(a,separators=(',',':')).encode('ascii'))
def publication_due(previous,candidate,now):
 now=_C(now);d=_g(candidate);b=_x(candidate);_req(b<=now,'RANKING_CLOCK_FUTURE')
 if previous is None:return 'INITIAL'
 c=_g(previous);a=_x(previous);_req(a<=now and b>=a,'RANKING_CLOCK_FUTURE');return 'CHANGED'if d!=c or(previous.get('aux_digest',0)!=candidate.get('aux_digest',0)and 'aux_digest'in previous and('aux_digest'in candidate))else 'HEARTBEAT'if(now-a).total_seconds()>=_n else 'NO_CHANGE'
_safe_path=lambda path:cp.assert_no_reparse(path,check_file=True,err='RANKING_BUDGET_UNSAFE_PATH');_q=6;_j=0.075
def _z(e,d,c):
 if os.name=='nt':a=__import__('msvcrt');os.lseek(e,0,os.SEEK_SET);a.locking(e,(a.LK_LOCK if c else a.LK_NBLCK)if d else a.LK_UNLCK,1)
 else:b=__import__('fcntl');b.flock(e,(b.LOCK_EX if c else b.LOCK_EX|b.LOCK_NB)if d else b.LOCK_UN)
 return
@contextmanager
def _locked(path,*,create=True):
 _safe_path(path);c=os.open(str(path),(os.O_CREAT if create else 0)|os.O_RDWR|getattr(os,'O_BINARY',0),384);a=False
 try:
  if os.name=='nt'and create and(os.fstat(c).st_size==0):os.write(c,b'0')
  for b in range(_q+1):
   try:_z(c,True,False);break
   except OSError:
    if b==_q:raise
    time.sleep(random.uniform(0.25,1.0)*_j)
  a=True;yield
 finally:
  if a:_z(c,False,False)
  os.close(c)
def _b(d,a,*,b=None,c=None):
 _safe_path(d)
 try:e=cp.read_bounded_bytes(d,4096,err=a)
 except FileNotFoundError:_req(b is None,b or '');return
 try:return(e,json.loads(e,object_pairs_hook=cp._no_dup_pairs))
 except ValueError as f:raise ValueError(c if c and str(f).startswith('DUPLICATE_KEY:')else a)from None
class DailyWriteBudget:
 def __init__(self,path,*,daily_limit=1000,reserve=600):_req(type(daily_limit)is int and type(reserve)is int and(0<=reserve<=daily_limit),'RANKING_BUDGET_LIMIT_INVALID');self.path,self.daily_limit,self.other_products_reserve,self.allowance,self._stopped_day=(Path(path),daily_limit,reserve,daily_limit-reserve,None);return
 def _load(self,day):
  if(a:=_b(self.path,'RANKING_BUDGET_INVALID'))is None:return{'schema':'ranking-kv-budget-v1','day':day,'reserved':0,'stopped':False}
  _,v=a;_req(isinstance(v,dict)and set(v)=={'schema','day','reserved','stopped'}and(v['schema']=='ranking-kv-budget-v1')and cp.canonical_day(v['day'])and(type(v['reserved'])is int)and(v['reserved']>=0)and(type(v['stopped'])is bool)and(v['day']<=day),'RANKING_BUDGET_INVALID');return{'schema':'ranking-kv-budget-v1','day':day,'reserved':0,'stopped':False}if v['day']<day else v
 _save=lambda self,value:cp.atomic_write_json(self.path,value,ensure_ascii=True,fsync_dir=True)
 def _with_state(self,day,fn,*,create=True,make_parent=False):
  _safe_path(self.path)
  if make_parent:self.path.parent.mkdir(parents=True,exist_ok=True)
  a=self.path.with_name(self.path.name+'.lock');_safe_path(a)
  if not create and(not a.exists()):return fn(None)
  with _locked(a,create=create):return fn(self._load(day))
 _try_state=lambda self,day,fn,*,create=True,make_parent=False:cp.try_do(lambda:self._with_state(day,fn,create=create,make_parent=make_parent),False,(OSError,ValueError,UnicodeError))
 def can_reserve(self,count,now):_req(type(count)is int and count>0,'RANKING_BUDGET_COUNT_INVALID');return False if self._stopped_day==(a:=_C(now).date().isoformat())else self._try_state(a,lambda v:not self.path.exists()and count<=self.allowance if v is None else not v['stopped']and v['reserved']+count<=self.allowance,create=False)
 def reserve(self,count,now):_req(type(count)is int and count>0,'RANKING_BUDGET_COUNT_INVALID');a=_C(now).date().isoformat();return False if self._stopped_day==a else self._try_state(a,lambda v:False if v['stopped']or v['reserved']+count>self.allowance else(v.__setitem__('reserved',v['reserved']+count),self._save(v),True)[-1],make_parent=True)
 def stop_until_reset(self,now):return((a:=_C(now).date().isoformat()),setattr(self,'_stopped_day',a),self._try_state(a,lambda v:(v.__setitem__('stopped',True),self._save(v)),make_parent=True))and None
class DailyWriteReservation:
 def __init__(self,budget,count):_req(type(count)is int and count>0,'RANKING_BUDGET_COUNT_INVALID');self.budget,self.remaining,self.reserved,self.day=(budget,count,0,None);return
 def authorize(self,now):
  if(a:=_C(now).date().isoformat())and self.remaining<=0 or(self.day is not None and a<self.day):return False
  if a==self.day:return True
  if not self.budget.reserve(self.remaining,now):return False
  self.day=a;self.reserved+=self.remaining;return True
 def launch(self,now):
  if not self.authorize(now):return False
  self.remaining=self.remaining-1;return True
 retire=lambda self,count:(_req(type(count)is int and 0<=count<=self.remaining,'RANKING_BUDGET_COUNT_INVALID'),setattr(self,'remaining',self.remaining-count))and None
class AccountPutCap:
 HARD_LIMIT=950;FRIEND_RESERVE_PUTS=110;SCHEMA='g2-kv-put-cap-v1';WITNESS_SCHEMA='g2-kv-put-cap-witness-v1'
 def __init__(self,path,reserve=0):_req(type(reserve)is int and 0<=reserve<=self.HARD_LIMIT,'ACCOUNT_PUT_RESERVE_INVALID');self.path,self.reserve=(Path(path),reserve);return
 limit=property(lambda self:self.HARD_LIMIT-self.reserve);witness_path=property(lambda self:self.path.with_name(self.path.name+'.witness'))
 def _read(self,day,*,virgin_lock):
  _safe_path(self.witness_path);b=_b(self.path,'ACCOUNT_PUT_COUNTER_INVALID',c='ACCOUNT_PUT_COUNTER_DUPLICATE')
  if b is None:_req(virgin_lock and(not self.witness_path.exists()),'ACCOUNT_PUT_LEDGER_LOSS_REFUSED');return{'schema':self.SCHEMA,'day':day,'baseline_u':0,'puts':0,'stopped':False}
  c,a=b;_req(isinstance(a,dict)and set(a)=={'schema','day','baseline_u','puts','stopped'}and(a['schema']==self.SCHEMA)and cp.canonical_day(a['day'])and(type(a['baseline_u'])is int)and(a['baseline_u']>=0)and(type(a['puts'])is int)and(a['puts']>=0)and(type(a['stopped'])is bool)and(a['day']<=day),'ACCOUNT_PUT_COUNTER_INVALID');_,w=_b(self.witness_path,'ACCOUNT_PUT_WITNESS_INVALID',b='ACCOUNT_PUT_WITNESS_LOSS_REFUSED',c='ACCOUNT_PUT_COUNTER_DUPLICATE');_req(isinstance(w,dict)and set(w)==set('schema day baseline_u puts stopped counter_sha256'.split())and(w['schema']==self.WITNESS_SCHEMA)and(type(w['counter_sha256'])is str)and _G.fullmatch(w['counter_sha256'])and all((w[k]==a[k]for k in('day','baseline_u','puts','stopped')))and(w['counter_sha256']==_ac(c)),'ACCOUNT_PUT_WITNESS_ROLLBACK_REFUSED');return{'schema':self.SCHEMA,'day':day,'baseline_u':0,'puts':0,'stopped':False}if a['day']<day else a
 _durable_replace=staticmethod(lambda path,raw:(_safe_path(path),cp.atomic_write_bytes(path,raw,fsync_dir=True)))
 def _save(self,doc):return((a:=_bx(doc,ensure_ascii=True)),self._durable_replace(self.witness_path,_bx({'schema':self.WITNESS_SCHEMA,**{k:doc[k]for k in('day','baseline_u','puts','stopped')},'counter_sha256':_ac(a)},ensure_ascii=True)),self._durable_replace(self.path,a))
 def claim(self,baseline_u,now):
  if type(baseline_u)is not int or not 0<=baseline_u<=self.limit:return False
  d=_C(now).date().isoformat()
  try:
   _safe_path(self.path);_safe_path(self.witness_path);self.path.parent.mkdir(parents=True,exist_ok=True);b=self.path.with_name(self.path.name+'.lock');_safe_path(b);a=not b.exists()
   with _locked(b):
    c=self._read(d,virgin_lock=a);c['baseline_u']=max(c['baseline_u'],baseline_u)
    if c['stopped']or c['baseline_u']+c['puts']+1>self.limit:c['stopped']=True;self._save(c);return False
    c['puts']=c['puts']+1;self._save(c);return True
  except(OSError,ValueError,TypeError,UnicodeError):return False
def _e(a):_req(isinstance(a,dict)and set(a)<={'ranking','market'}and all((type(c)is int and c>=0 for c in a.values())),'PUBLICATION_BUDGET_COUNT_INVALID');return{k:a.get(k,0)for k in('ranking','market')}
class PublicationWriteBudget:
 def __init__(self,ranking_path):self.parts={'ranking':DailyWriteBudget(ranking_path),'market':DailyWriteBudget(Path(ranking_path).with_name('market-kv-write-budget.json'),reserve=400)};return
 can_reserve=lambda self,counts,now:all((c==0 or self.parts[n].can_reserve(c,now)for n,c in _e(counts).items()));stop_until_reset=lambda self,now:[b.stop_until_reset(now)for b in self.parts.values()]and None
class PublicationWriteReservation:
 def __init__(self,budget,counts):_req(any((c:=_e(counts)).values()),'PUBLICATION_BUDGET_COUNT_INVALID');self.parts={n:DailyWriteReservation(budget.parts[n],v)for n,v in c.items()if v};self.attempted,self.selected=({'ranking':0,'market':0},'ranking'if 'ranking'in self.parts else 'market');return
 remaining=property(lambda self:sum((p.remaining for p in self.parts.values())));reserved=property(lambda self:sum((p.reserved for p in self.parts.values())));reserved_by_product=property(lambda self:{n:self.parts[n].reserved if n in self.parts else 0 for n in('ranking','market')})
 def select(self,product):_req(product in self.parts,'PUBLICATION_BUDGET_PRODUCT_INVALID');return setattr(self,'selected',product)
 authorize=lambda self,now:all((p.remaining==0 or p.authorize(now)for p in self.parts.values()));retire=lambda self,count:self.parts[self.selected].retire(count)
 def launch(self,now):
  if not self.authorize(now)or not self.parts[self.selected].launch(now):return False
  self.attempted[self.selected]=self.attempted[self.selected]+1;return True
_y='data/v342-publication/sec-fair-access.lock';_i=120.0;_B=0.05;SecLockBusy=type('SecLockBusy',(ValueError,),{});_D=lambda a:Path(a)/_y
@contextmanager
def sec_fair_access(root,*,wait_seconds=None,clock_fn=time.monotonic,sleep_fn=time.sleep):
 c=_D(root);_safe_path(c);c.parent.mkdir(parents=True,exist_ok=True);b=clock_fn()+max(0.0,float(_i if wait_seconds is None else wait_seconds))
 while True:
  a=_locked(c)
  try:a.__enter__();break
  except OSError:
   if clock_fn()>=b:cp.throw(SecLockBusy('V345_SEC_LOCK_BUSY'),None)
   sleep_fn(_B)
 try:yield
 finally:a.__exit__(None,None,None)
digest=lambda raw:_ac(raw.encode()if isinstance(raw,str)else raw);SEAL_KEY='v213:snapshot-seal:v1';PIPELINE_KEY='last_successful_pipeline_timestamp';RANKING_KEYS=frozenset({'v213:bottleneck-top20:v3','v213:revenue-guidance-binding:v1'});_w={'market':2*3600,'prices':3*3600,'identity':7*86400};encoded=cp.compact_json;stamp=lambda now:now.astimezone(_as).strftime('%Y-%m-%dT%H:%M:%SZ')
def instant(raw):_req(isinstance(raw,str)and(a:=cp.parse_utc_iso(raw)).tzinfo is not None and(a.utcoffset().total_seconds()==0),'PRODUCT_CLOCK_INVALID');return a.astimezone(_as)
product=lambda logical:'identity'if logical.startswith('v213:identity:v2:')else 'prices'if logical.startswith('v213:prices:v1:')else 'market'if logical in set('v213:quotes:v1 v213:options:v1 v213:options:v2 v213:options:v2:s1 v213:options:v2:s2 v213:options:v2:s3 v213:options:v2:s4 v213:options-coverage:v1 v213:taifex-eod:v1'.split())else None;_h=lambda a:product(a)is not None or a.startswith(('v213:vm:','v213:13f:','v213:scorecard:','v213:estimates:'))
def _A():from publish_sealed_snapshot import MACRO_KEY,OBJECT_KEYS;return(*OBJECT_KEYS,MACRO_KEY)
def parts(objects,pointer):
 _req(isinstance((h:=pointer.get('run_id')),str)and _m.fullmatch(h),'PRODUCT_RUN_INVALID');n=objects[f'snapshot:{h}:{SEAL_KEY}'];_req(digest(n)==pointer.get('seal_sha256'),'PRODUCT_SEAL_DIGEST');_req((d:=json.loads(n)).get('run_id')==h and isinstance(d.get('objects'),dict),'PRODUCT_SEAL_INVALID');_req((b:=('core_run_id'in d))==('ranking_persisted_at'in d)and isinstance((c:=d.get('core_run_id',h)),str)and _m.fullmatch(c),'PRODUCT_CORE_METADATA');l=instant(d['generated_at']);o=_A();e=d.get('product_persisted_at',{});_req(instant(d.get('ranking_persisted_at',d['generated_at']))<=l and isinstance(e,dict)and(set(e)<=set(_w))and(not any((instant(v)>l for v in e.values()))),'PRODUCT_CLOCK_INVALID');f={};k={};j={}
 for a,g in d['objects'].items():_req(isinstance(g,dict),'PRODUCT_OBJECT_INVALID');m=f'snapshot:{(h if b and a==PIPELINE_KEY else c)}:{a}'if a in o else 'blob:v1:'+g['sha256'];i=objects[m];_req(digest(i)==g.get('sha256')and len(i.encode())==g.get('utf8_bytes'),'PRODUCT_OBJECT_DIGEST');(f if a in o else k)[a]=i;j[m]=a
 if b:_req(set(objects)==set(j)|{f'snapshot:{h}:{SEAL_KEY}'}and set(f)==set(o),'PRODUCT_OBJECT_NAMESPACE');_req(instant(f[PIPELINE_KEY])==l,'PRODUCT_PIPELINE_CLOCK')
 return{'core':f,'lazy':k,'manifest':d,'pointer':pointer,'core_run_id':c,'physical':j}
_r=lambda a:any((str(k).startswith('v213:options')for k in a or()))
def options_restored(candidate,previous):return False if not isinstance(candidate,dict)or not _r(candidate.get('lazy'))or(not isinstance(previous,dict))else cp.try_call(lambda:not _r(parts(previous['objects'],previous['pointer']).get('lazy')),False,(KeyError,TypeError,ValueError))
ps_env=lambda:{k:v for k,v in os.environ.items()if k.upper()!='PSMODULEPATH'}
def write_plan(objects,pointer,ledger,now,attempts=3,reuse_seconds=20*86400):
 j=_A();i=pointer['run_id'];f=f'snapshot:{i}:{SEAL_KEY}';a=parts(objects,pointer)if f in objects else None;h='ranking'if not a or instant(a['manifest'].get('ranking_persisted_at',a['manifest']['generated_at']))==instant(a['manifest']['generated_at'])else 'market';e=set();d={}
 for k in objects:
  c=a['physical'].get(k)if a else None;d[k]=h if k==f or c==PIPELINE_KEY else 'market'if c and _h(c)else 'ranking'
  if c in j and c!=PIPELINE_KEY and a and(a['core_run_id']!=i):e.add(k)
  elif k.startswith('blob:v1:')and 0<=now.timestamp()-ledger.get(k[8:],0.0)<reuse_seconds:e.add(k)
 d['snapshot:current']=h;g={'ranking':0,'market':0}
 for k,b in d.items():
  if k not in e:g[b]=g[b]+attempts
 return{'counts':g,'reused':e,'assignment':d}
from core_primitives import req as CF_req;from core_primitives import assert_no_reparse;from core_primitives import atomic_write_bytes;from core_primitives import parse_utc_iso;from core_primitives import sha256_hex;ROOT=Path(__file__).resolve().parents[1];CONFIRMED_NAME='.ranking-last-good.json';AMBIGUOUS_NAME='.ranking-pointer-pending.json';_a='v213:bottleneck-top20:v3';SEALED_MANIFEST_KEY='v213:snapshot-seal:v1';_E=ROOT/'data'/'cache'/'top20-lkg';_m=_bf('^\\d{8}T\\d{6}Z-[0-9a-f]{12}$')
def plain_path(path):assert_no_reparse((p:=Path(os.path.abspath(path))),check_file=False,err='UNSAFE_RANKING_PATH');return p
def ranking_from_objects(objects,pointer):
 CF_req(isinstance((h:=pointer.get('run_id')),str)and _m.fullmatch(h),'SEALED_RANKING_RUN')
 if(b:=objects.get(f'snapshot:{h}:{SEALED_MANIFEST_KEY}'))is None:return
 CF_req(sha256_hex(b)==pointer.get('seal_sha256'),'SEALED_RANKING_DIGEST');a=json.loads(b);CF_req(a.get('run_id')==h and isinstance(a.get('objects'),dict)and(('core_run_id'in a)==('ranking_persisted_at'in a)),'SEALED_RANKING_MANIFEST')
 if 'core_run_id'in a:CF_req(isinstance(a['core_run_id'],str)and _m.fullmatch(a['core_run_id']),'SEALED_RANKING_MANIFEST');j=parse_utc_iso(a['ranking_persisted_at']);i=parse_utc_iso(a['generated_at']);CF_req(j.tzinfo is not None and i.tzinfo is not None and(j<=i),'SEALED_RANKING_MANIFEST')
 f=_a if _a in a['objects']else 'v213:top20-report:latest'
 if not isinstance((c:=a['objects'].get(f)),dict):return
 d=objects.get('blob:v1:'+str(c.get('sha256'))if f==_a else f"snapshot:{a.get('core_run_id',h)}:{f}");CF_req(isinstance(d,str)and sha256_hex(d)==c.get('sha256')and(len(d.encode())==c.get('utf8_bytes')),'SEALED_RANKING_BODY');CF_req(isinstance((e:=json.loads(d)),dict),'SEALED_RANKING_DOCUMENT');k=e.get('top',e.get('records'))
 if e.get('schema')!='v213-bottleneck-top20-v3-sealed'and(not isinstance(k,list)or not 10<=len(k)<=20):return
 g=a.get('ranking_persisted_at',a['generated_at']);publication_due(None,e,parse_utc_iso(g));return{**e,'generated_at':g,**_aux_digest(a,objects)}
_s=lambda a:plain_path(plain_path(a)/AMBIGUOUS_NAME).exists()
def mark_pointer_pending(run_dir):return((run_dir:=plain_path(run_dir)),(b:=plain_path(run_dir/'pointer.raw.json').read_bytes()),(a:=json.loads(b)),CF_req(isinstance(a,dict)and _m.fullmatch(str(a.get('run_id',''))),'LAST_GOOD_POINTER'),_l(run_dir.parent/AMBIGUOUS_NAME,json.dumps({'schema_version':1,'run_id':a['run_id'],'pointer_sha256':sha256_hex(b)},separators=(',',':')).encode()))and None
def confirmed_snapshot(snapshot_root):
 e=plain_path(snapshot_root)
 if _s(e)or not(j:=plain_path(e/CONFIRMED_NAME)).exists():return
 d=json.loads(j.read_text('utf-8'));f=d.get('run_id');CF_req(d.get('schema_version')==1 and isinstance(f,str)and _m.fullmatch(f),'LAST_GOOD_RECEIPT');a=plain_path(e/f);b=plain_path(a/'objects.json').read_bytes();c=plain_path(a/'pointer.raw.json').read_bytes();CF_req(sha256_hex(b)==d.get('objects_sha256')and sha256_hex(c)==d.get('pointer_sha256'),'LAST_GOOD_IMMUTABLE_BYTES');CF_req((i:=json.loads(c)).get('run_id')==f,'LAST_GOOD_POINTER');g=json.loads(b);h=ranking_from_objects(g,i);return{'run_id':f,'ranking':h,'pointer':i,'objects':g,'run_dir':a}if h is not None else None
def confirm_snapshot(run_dir):
 run_dir=plain_path(run_dir);c=plain_path(run_dir/'objects.json').read_bytes();d=plain_path(run_dir/'pointer.raw.json').read_bytes();a=json.loads(d)
 if ranking_from_objects(json.loads(c),a)is None:return
 _l(plain_path(run_dir.parent/CONFIRMED_NAME),json.dumps({'schema_version':1,'run_id':a['run_id'],'objects_sha256':sha256_hex(c),'pointer_sha256':sha256_hex(d)},separators=(',',':')).encode())
 if(b:=plain_path(run_dir.parent/AMBIGUOUS_NAME)).exists():b.unlink();_v(run_dir.parent)
 return
def newest_lkg(lkg_dir=_E):return a[-1]if(a:=sorted((plain_path(p)for p in plain_path(lkg_dir).glob('*.json')if _m.fullmatch(p.stem))))else None
def _aux_digest(seal,objects):
 try:h=seal['objects']['v213:vm:top20:v1']['sha256'];b=objects['blob:v1:'+h];CF_req(sha256_hex(b)==h,'AUX');a=json.loads(b);return{'aux_digest':{k:[r[1]for r in a[k]['rows']]for k in('gt20','rdr')if isinstance(a.get(k),dict)}}
 except Exception:return{}
def _v(a):
 if os.name!='nt':
  b=os.open(str(a),os.O_RDONLY|getattr(os,'O_DIRECTORY',0))
  try:os.fsync(b)
  finally:os.close(b)
_l=lambda a,b:((a:=plain_path(a)),plain_path(a.with_name(a.name+'.tmp')),atomic_write_bytes(a,b,fsync_dir=True))and None
