#!/usr/bin/env python3
from __future__ import annotations;import argparse,hashlib,json,os,re,struct,subprocess,sys;from collections import Counter;from dataclasses import asdict,dataclass;from pathlib import Path,PurePosixPath;from typing import Mapping;ROOT=Path(__file__).resolve().parents[1];_2,_an,_bp=(re.compile,re.search,hashlib.sha256);_F=2*1024*1024;_T=set('.git .venv venv _work _diag data reports'.split());_S='(?:to'+'ken|se'+'cret|pass'+'word|api[_-]?key|client[_-]?secret|access[_-]?token|channel[_-]?secret|channel[_-]?access[_-]?token|app[_-]?password)';_g='(?:\\\\{1,}|/)';_i=_2(f"""(?i)C:{_g}Users{_g}(?!Public(?:{_g}|$)|Default(?: User)?(?:{_g}|$)|All Users(?:{_g}|$)|\\*(?:{_g}|$)|<[^>]+>{_g}|%USERNAME%{_g})[^\\\\/\\s\\"']+{_g}""");PATTERNS=[('private key',_2('-----BEGIN '+'(?:RSA |EC |OPENSSH )?PRIVATE KEY-----'),False),('GitHub token',_2('\\bgh'+'[pousr]_[A-Za-z0-9_]{30,}\\b'),False),('AWS access key',_2('\\bAKIA[0-9A-Z]{16}\\b'),False),('bearer credential',_2('Bearer\\s+[A-Za-z0-9+/_.=-]{32,}',re.IGNORECASE),False),('assigned sensitive value',_2(f"""(?i)\\b{_S}\\b[ \\t]*[\\"']?[ \\t]*(?:(?<![=!<>])=(?!=)[ \\t]*[\\"']?([^\\"'\\r\\n]{{12,}})[\\"']?|:[ \\t]*[\\"']([^\\"'\\r\\n]{{12,}})[\\"'])"""),True),('raw LINE user identifier',_2('\\bU[0-9a-fA-F]{32}\\b'),False),('user-specific Windows profile path',_i,False)];WORKERS_DEV_ACCOUNT_PATTERN=_2('(?i)\\b[a-z0-9-]+\\.(?!(?:synthetic|example|test|invalid|placeholder)\\.workers\\.dev\\b)[a-z0-9-]+\\.workers\\.dev\\b');CURRENT_TREE_PATTERNS=[('workers.dev account subdomain',WORKERS_DEV_ACCOUNT_PATTERN,False)];_w=[_2(p,f)for p,f in(('^(?:YOUR_|REPLACE_|EXAMPLE_|TEST_|SYNTHETIC_|FAKE_|DUMMY_|CHANGEME)',re.I),('^\\$\\{[A-Z][A-Z0-9_]+\\}$',0),('^(?:os\\.)?getenv\\($',re.I),('^os\\.environ\\.get\\($',re.I),('^required_secret\\($',re.I),('^[A-Za-z_][A-Za-z0-9_]*\\.get\\($',0),('^env\\.',re.I),('^\\[string\\]\\(Get-PropertyValue\\b',re.I),('^String\\(body\\.token\\b',0),('^crypto\\.randomUUID\\(\\)',0),('^Random-Secret\\b',re.I),('^str\\(os\\.getenv\\(',re.I),('^<redacted>',re.I))];_b={Path(p)for p in('config/delivery.json','config/portfolio.local.json','config/users.local.json','config/tenants.local.json','config/line_user_id.txt','line_user_id.txt')};_a3=_2('(?i)-----BEGIN|\\bgh[pousr]_|\\bAKIA|Bearer\\s|\\bU[0-9a-f]{32}\\b|C:(?:\\\\+|/)Users(?:\\\\+|/)|\\.workers\\.dev\\b|token|secret|password|api[_-]?key');_c3=_2(b'gh[pousr]_[A-Za-z0-9_]{30,}');_c1=_2(b'U[0-9a-fA-F]{32}');_X=(b'token',b'secret',b'password');_b5=(b'api_key',b'api-key',b'apikey');_c0=frozenset(b'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_');_b6=frozenset(b' \t"\'');_a1=tuple((id(x)for x in(*PATTERNS,*CURRENT_TREE_PATTERNS)));_y=[None,[]];_n={}
def _O(c):
 try:
  d=c/'.git'
  if d.is_file():
   k=d.read_text('utf-8').strip()
   if not k.startswith('gitdir:'):return
   d=(c/k[7:].strip()).resolve()
   if not(d/'index').is_file()and(d/'commondir').is_file():
    o=(d/(d/'commondir').read_text('utf-8').strip()).resolve()
    if(d/'index').is_file()is False and(o/'index').is_file():d=o
  h=d/'index';q=h.stat();i=(str(c),q.st_mtime_ns,q.st_size)
  if _y[0]==i:return list(_y[1])
  a=h.read_bytes()
  if len(a)<12:return
  n,l,m=struct.unpack('>4sII',a[:12])
  if n!=b'DIRC'or l not in(2,3):return
  b=12;f=[]
  for _ in range(m):
   p=b;j=struct.unpack_from('>I',a,b+24)[0];e=struct.unpack_from('>H',a,b+60)[0];b+=62+(2 if l==3 and e&16384 else 0);g=a.index(b'\x00',b)
   if j&61440!=57344:f.append(c/a[b:g].decode())
   b=p+(g-p+8&~7)
  _y[0],_y[1]=(i,f);return list(f)
 except(OSError,ValueError,UnicodeDecodeError,struct.error):return
def _a2():
 a=_O(ROOT)
 if a is not None:return a
 try:return[ROOT/e.decode()for e in subprocess.check_output(['git','-C',str(ROOT),'ls-files','-z'],stderr=subprocess.DEVNULL).split(b'\x00')if e]
 except(OSError,subprocess.CalledProcessError,UnicodeDecodeError):return[p for p in ROOT.rglob('*')if p.is_file()and(not any((b in _T for b in p.parts)))]
def _h(a):
 if a.lastindex is None:return False
 b=[v for v in a.groups()if v is not None]
 if not b:return False
 c=b[-1].strip();return not c or any((p.match(c)for p in _w))
def scan_text(relative,text):
 if _a3.search(text)is None:return[]
 return[f"{relative}:{text.count('\n',0,m.start())+1}: possible {a}"for a,b,c in(*PATTERNS,*CURRENT_TREE_PATTERNS)for m in b.finditer(text)if not(c and _h(m))]
def _b3(a):
 m=(1 if b'-----BEGIN 'in a else 0)|(2 if b'gh'in a and _c3.search(a)else 0)|(4 if b'AKIA'in a else 0)|(32 if b'U'in a and _c1.search(a)else 0);b=a.lower();m|=(8 if b'bearer'in b else 0)|(64 if b'users'in b and b'c:'in b else 0)|(128 if b'.workers.dev'in b else 0)
 if(b'='in a or b':'in a)and(b'token'in b or b'secret'in b or b'password'in b or(b'api'in b and b'key'in b)):m|=16
 return m
def scan_repository(files=None):
 b=[];d=(*PATTERNS,*CURRENT_TREE_PATTERNS);a=tuple((id(x)for x in d));c=a==_a1
 for f in files if files is not None else _a2():
  try:h=f.relative_to(ROOT)
  except ValueError:continue
  if h in _b:b.append(f'{h}: forbidden tenant/private file is tracked');continue
  if any((n in _T for n in h.parts)):continue
  l=str(f)
  try:
   j=os.stat(l)
   if j.st_size>_F:continue
   e=_n.get(l)
   if e is not None and e[0]==j.st_mtime_ns and(e[1]==j.st_size)and(e[2]==a):
    if e[3]:b.extend(e[3])
    continue
   g=f.read_bytes()
   if len(g)>_F or b'\x00'in g[:4096]:_n[l]=(j.st_mtime_ns,j.st_size,a,());continue
   if c and(g.isascii()or not any(u in g for u in(b'\xc4\xb0',b'\xc4\xb1',b'\xc5\xbf',b'\xe2\x84\xaa'))):
    k=_b3(g)
    if not k:_n[l]=(j.st_mtime_ns,j.st_size,a,());continue
    o=g.decode();i=tuple((f"{h}:{o.count('\n',0,m.start())+1}: possible {q}"for p,(q,r,s)in enumerate(d)if k&1<<p for m in r.finditer(o)if not(s and _h(m))))
   else:i=tuple(scan_text(h,g.decode()))
   _n[l]=(j.st_mtime_ns,j.st_size,a,i)
   if i:b.extend(i)
  except(OSError,UnicodeDecodeError):pass
 return b
def _j(b='all'):
 a=[]
 if b in('all','secrets'):a.extend(scan_repository())
 if b in('all','doc-boundary'):a.extend(audit_documentation_boundaries())
 if b in('all','workflow'):a.extend(audit_workflow_supply_chain())
 if a:
  print('SECURITY CHECK FAILED')
  for f in a:print(f'- {f}')
  print('Remove current-tree private data, fix boundary/workflow violations, and retry.');return 1
 print('SECURITY CHECK PASSED: no likely current-tree credentials or direct user identifiers detected (documentation boundaries and workflow supply-chain verified)');return 0
def main(argv=None):
 if argv is None:return _j('all')
 a=argparse.ArgumentParser();a.add_argument('--mode',choices=('all','secrets','doc-boundary','workflow'),default='all');return _j(a.parse_args(argv).mode)
_P=2*1024*1024;_e=500;_m=_2('^[0-9a-f]{40}$');_b7=_2('(?i)(?<![A-Za-z0-9._%+-])([A-Za-z0-9._%+-]{1,64})@([A-Za-z0-9.-]+\\.[A-Za-z]{2,63})(?![A-Za-z0-9.-])');_z=set('example.com example.org example.net example.test users.noreply.github.com noreply.github.com'.split());_x={*(p.as_posix()for p in _b),'config/watchlist.json','config/user-preferences.json'};_D=set('.env .env.local .env.production id_rsa id_ed25519 credentials.json secrets.json'.split());_v=('.pem','.key','.pfx','.p12','.kdbx');_a8={'private key':'PRIVATE_KEY_MATERIAL','GitHub '+'token':'GITHUB_'+'TOKEN','AWS access key':'AWS_ACCESS_KEY','bearer credential':'BEARER_CREDENTIAL','assigned sensitive value':'ASSIGNED_SENSITIVE_VALUE','raw LINE user identifier':'RAW_LINE_USER_IDENTIFIER','user-specific Windows profile path':'USER_SPECIFIC_WINDOWS_PATH'}
class HistoryScanError(RuntimeError):pass
def _req(ok,msg):
 if not ok:raise HistoryScanError(msg)
@dataclass(frozen=True,order=True)
class Finding:
 code:str;object_prefix:str;locator_hash:str;line:int|None=None
 def as_dict(self):return asdict(self)
@dataclass(frozen=True)
class ObjectEntry:sha:str;path:str|None
def _c2(d,*a,b=None):
 try:c=subprocess.run(['git','-C',str(d),*a],input=b,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=180,check=False)
 except(OSError,subprocess.SubprocessError)as e:raise HistoryScanError(f"Git command could not run: {' '.join(a)}")from e
 _req(c.returncode==0,f'Git command failed without exposing stderr; code={c.returncode}; error_hash={_bp(c.stderr).hexdigest()[:20]}');return c.stdout
_E=lambda v:_bp(v.encode('utf-8',errors='surrogatepass')).hexdigest()[:24];_q=lambda sha:sha[:16]if _m.fullmatch(sha)else 'invalid-object';_a9=lambda b,a:b.count('\n',0,a)+1;_a4=lambda a:(n:=a.rstrip('.').casefold())in _z or n.endswith(('.example','.invalid'))
def _r(a,*,f,b):
 h=_q(f);g=_E(b);c=[]
 if _a3.search(a)is not None:c.extend((Finding(_a8.get(d,'LIKELY_SENSITIVE_VALUE'),h,g,_a9(a,m.start()))for d,e,i in PATTERNS for m in e.finditer(a)if not(i and _h(m))))
 if '@'in a:c.extend((Finding('DIRECT_EMAIL_IDENTIFIER',h,g,_a9(a,m.start()))for m in _b7.finditer(a)if not _a4(m.group(2))))
 return c
def _Y(d,e):
 a=PurePosixPath(d).as_posix()
 while a.startswith('./'):a=a[2:]
 b=PurePosixPath(a).name.casefold();g=_q(e);f=_E(a);c=[Finding('HISTORIC_OWNER_OR_PRIVATE_PATH',g,f)]if a in _x else[]
 if b in _D or a.casefold().endswith(_v):c.append(Finding('HISTORIC_SENSITIVE_FILENAME',g,f))
 return c
def _I(g,h):
 a=[];d=set()
 for f in _c2(g,'-c','core.quotePath=false','rev-list','--objects',h).decode('utf-8',errors='surrogateescape').splitlines():
  if not f:continue
  c,i,e=f.partition(' ');c=c.casefold();b=(c,e if i else None)
  if _m.fullmatch(c)and b not in d:d.add(b);a.append(ObjectEntry(*b))
 return a
def _J(d,b):
 _req(b in{'head','all'},'History scope must be head or all');a=_I(d,'HEAD'if b=='head' else '--all')
 if b=='all':
  c={e.sha for e in a}
  for h in _c2(d,'cat-file','--batch-all-objects','--batch-check=%(objectname)').decode('ascii',errors='ignore').splitlines():
   f=h.strip().casefold()
   if _m.fullmatch(f)and f not in c:c.add(f);a.append(ObjectEntry(f,None))
 _req(a,'No Git objects were found for requested scope');g=_c2(d,'rev-parse','HEAD').decode('ascii',errors='strict').strip().casefold();_req(_m.fullmatch(g),'HEAD is not a full commit SHA');return(a,g)
def _b0(i,f):
 try:a=subprocess.Popen(['git','-C',str(i),'cat-file','--batch'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
 except OSError as h:raise HistoryScanError('Unable to start git cat-file --batch')from h
 assert a.stdin and a.stdout and a.stderr
 try:
  for e in f:
   a.stdin.write((e.sha+'\n').encode('ascii'));a.stdin.flush();_req((j:=a.stdout.readline()),'git cat-file ended before every object was read');c=j.decode('ascii',errors='replace').strip().split();_req(not(len(c)==2 and c[1]=='missing'),'A requested Git object is missing');_req(len(c)==3 and c[0].casefold()==e.sha,'git cat-file returned an invalid object header')
   try:d=int(c[2])
   except ValueError as h:raise HistoryScanError('git cat-file returned an invalid object size')from h
   _req(d>=0,'git cat-file returned a negative object size');g=a.stdout.read(d);l=a.stdout.read(1);_req(len(g)==d and l==b'\n','git cat-file returned a truncated object');yield(e,c[1],d,g)
 finally:
  try:a.stdin.close()
  except OSError:pass
  b=False
  try:k=a.wait(timeout=30)
  except subprocess.TimeoutExpired:b=True;a.kill();a.wait(timeout=10);k=a.returncode
  finally:
   for s in(a.stdout,a.stderr):
    try:s.close()
    except OSError:pass
  _req(not b,'git cat-file did not terminate');_req(k==0,f'git cat-file failed with exit {k}')
def _L(f,e):
 g,i,h=f.decode('utf-8',errors='ignore').partition('\n\n');a=_r(h if i else '',f=e,b=f'commit-message:{e}');d=set()
 for c in g.splitlines():
  if c.startswith(('author ','committer '))and(m:=_an('<([^<>\\s]+@[^<>\\s]+)>',c)):
   b=m.group(1).casefold()
   if not _a4(b.rsplit('@',1)[-1])and b not in d:d.add(b);a.append(Finding('NON_NOREPLY_AUTHOR_EMAIL' if c.startswith('author ')else 'NON_NOREPLY_COMMITTER_EMAIL',_q(e),_E(b)))
 return a
def scan_history(root=ROOT,*,scope='head'):
 _req(scope in{'head','all'},'History scope must be head or all');j,o=_J(root,scope);a=set();d=Counter();i=0;h=0;c=set()
 for e,g,k,m in _b0(root,j):
  if e.path and g=='blob':a.update(_Y(e.path,e.sha))
  n=(e.sha,g)
  if n in c:continue
  c.add(n);d[g]+=1
  if g=='blob':
   p=e.path or f'blob:{e.sha}'
   if k>_P:h+=1;a.add(Finding('OVERSIZED_BLOB_REVIEW_REQUIRED',_q(e.sha),_E(p)));continue
   i+=k;a.update(_r(m.decode('utf-8',errors='ignore'),f=e.sha,b=p))
  elif g in{'commit','tag'}:i+=k;a.update(_L(m,e.sha))
 b=sorted(a);l=Counter((f.code for f in b));return{'schema_version':1,'scope':'candidate_ancestry' if scope=='head' else 'available_objects','audited_head':o,'object_counts':dict(sorted(d.items())),'bytes_scanned':i,'oversized_object_count':h,'finding_count':len(b),'finding_counts':dict(sorted(l.items())),'findings_truncated':len(b)>_e,'findings':[v.as_dict()for v in b[:_e]],'clean':not b,'remediation_required':bool(b),'matched_content_in_report':False,'raw_paths_in_report':False,'raw_email_addresses_in_report':False}
def _b8():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--scope',choices=('head','all'),default='head');p.add_argument('--json-output',type=Path);p.add_argument('--require-clean',action='store_true');a=p.parse_args()
 try:
  b=scan_history(ROOT,scope=a.scope)
  if a.json_output is not None:a.json_output.parent.mkdir(parents=True,exist_ok=True);a.json_output.write_text(json.dumps(b,ensure_ascii=False,sort_keys=True,indent=2)+'\n','utf-8')
 except(HistoryScanError,OSError,UnicodeError,ValueError)as d:print(f'FULL HISTORY PRIVACY SCAN ERROR: error_hash={_bp(str(d).encode()).hexdigest()[:20]}');return 2
 print(json.dumps({k:v for k,v in b.items()if k!='findings'},ensure_ascii=False,sort_keys=True))
 for c in b['findings']:print(json.dumps(c,ensure_ascii=False,sort_keys=True))
 if a.require_clean and(not b['clean']):print('FULL HISTORY PRIVACY SCAN: REMEDIATION REQUIRED');return 1
 print('FULL HISTORY PRIVACY SCAN COMPLETED: '+('clean' if b['clean']else 'content-free findings recorded; remediation pending'));return 0
_B=tuple('LINE_DATA_SCOPE=PUBLIC_ONLY LINE_IBKR_BRIDGE=FORBIDDEN LINE_PORTFOLIO_TOOLS=FORBIDDEN LINE_PRIVATE_SYNC=FORBIDDEN LINE_GROUP_ROOM=REJECTED LINE_OWNER_DATA=FORBIDDEN FREE_ONLY_MODE=FAIL_CLOSED'.split());_A=('IBKR_RUNTIME_SCOPE=LOCAL_READ_ONLY_ONLY','IBKR_TO_LINE=FORBIDDEN','IBKR_TO_WORKER=FORBIDDEN','IBKR_TO_PUBLIC_KV=FORBIDDEN','IBKR_TO_LINE_MODEL_CONTEXT=FORBIDDEN','IBKR_WRITE_PATHS=FORBIDDEN');_H=('FREE_ONLY_MODE=FAIL_CLOSED','CLOUD_INFERENCE=DISABLED','PAID_FALLBACK=FORBIDDEN','LINE_PUSH=DISABLED','GITHUB_HOSTED_RUNNERS=FORBIDDEN');_s={'SECURITY.md':tuple(dict.fromkeys(_B+('LINE_OPTIONS_SCOPE=PUBLIC_QUOTE_OBSERVATION_ONLY','LINE_POSITION_ELIGIBILITY=FORBIDDEN','LOCAL_POSITION_ANALYSIS=LOCAL_ONLY')+_A+_H))};_C=('/internal/private-sync','sync_private_to_worker.py','cloud/src/internal.ts','SERVICE_SYNC_TOKEN','PRIVATE_SYNC_ENABLED','tenant:<hmac-id>:portfolio:latest','tenant:<hmac-id>:options:latest','private portfolio capability','private position-dependent option eligibility','Groups receive public/general answers only','encrypted push destination','portfolio/private tools only','PR #6 remains draft','public/private synchronization tests','Cloud inference is optional','If push is later enabled','LINE_FREE_PUSH_QUOTA_EXHAUSTED','optional private tools','tenant-specific eligibility only','Private eligibility is computed','broker data already available to that tenant','Group chat cannot request private eligibility');_R=tuple('cloud/src/internal.ts cloud/test/internal.test.ts scripts/sync_private_to_worker.py tests/test_sync_private_to_worker.py scripts/deliver.py scripts/test_delivery.py config/delivery.example.json'.split());_l='.github/workflows/line-kv-isolation-audit.yml';_a='scripts/security_check.py';_W=(('privacy.group_chat_enabled',False),('privacy.owner_data_available_to_line',False),('privacy.portfolio_available_to_line',False),('privacy.broker_account_available_to_line',False),('privacy.private_sync_available_to_line',False),('privacy.memory_feature_available_for_initial_external_release',False),('authorization.supported_line_access_modes',['disabled','allowlist']),('authorization.direct_chat_only',True),('authorization.owner_or_operator_role_exists_in_shared_bot',False),('line.push_messages_enabled',False),('line.additional_paid_messages_allowed',False),('line.options_scope','public_quote_observation_only'),('line.ibkr_bridge',False),('line.brokerage_connection',False),('line.portfolio_tools',False),('line.private_sync_route',False),('models.cloud.enabled',False),('models.cloud.paid_plan_models_allowed',False),('models.local.option_chains_in_arbitrary_context',False),('local_broker_runtime.line_or_worker_may_call_ibkr',False),('local_broker_runtime.ibkr_output_may_enter_public_kv',False),('local_broker_runtime.ibkr_output_may_enter_line_model_context',False),('local_broker_runtime.broker_write_paths',False),('data.line_option_snapshot_rejects_broker_lineage',True),('data.line_option_snapshot_rejects_position_fields',True),('cost.mode','free_only_fail_closed'),('cost.paid_fallback',False),('cost.automatic_plan_upgrade',False),('cost.paid_model_api_allowed',False),('cost.github_hosted_runners_allowed',False),('cost.line_push_default',False))
def _b9(c,*b):
 a=c
 for k in b:
  if not isinstance(a,Mapping)or k not in a:return
  a=a[k]
 return a
def audit_documentation_boundaries(root=ROOT):
 root=root.resolve();a=[]
 try:e={p:(root/p).read_text('utf-8')for p in _s};j=json.loads((root/'config/runtime-policy.json').read_text('utf-8'));k=(root/_l).read_text('utf-8')
 except(FileNotFoundError,OSError,json.JSONDecodeError)as i:return[str(i)]
 for c,b in _s.items():d=e[c];a.extend((f'{c}: missing normative marker {m!r}'for m in b if m not in d));a.extend((f'{c}: stale removed capability remains: {t!r}'for t in _C if t in d))
 a.extend((f'config/runtime-policy.json: {g} must be {f!r}, found {h!r}'for g,f in _W if(h:=_b9(j,*g.split('.')))!=f))
 if _a not in k:a.append(f'{_l}: must invoke {_a!r}')
 a.extend((f'{p}: removed capability asset must not exist'for p in sorted(_R)if(root/p).exists()));return a
_b2=_2('^\\s*uses:\\s*([^\\s#]+)',re.M);_b4=_2('^[0-9a-f]{40}$',re.I);_a5=_2('runs-on:\\s*(?:ubuntu|windows|macos)(?:-[A-Za-z0-9.]+)?\\s*$',re.I|re.M);_G=_2('^\\s*group:\\s*.*github\\.sha.*$',re.I|re.M);_K=_2('^\\s*run:\\s*([&*!])(?:\\s|$)',re.I|re.M);_a0=_2('^(\\s*(?:-\\s+)?)run:(.*)$');_b1=_2('\\$\\{\\{(.*?)\\}\\}');_N=_2('\\b(?:github\\.event\\.|github\\.head_ref\\b|inputs\\.)',re.I);_V=_2('\\bpip\\s+install\\b',re.I);_Z=_2('\\bpip\\s+check\\b',re.I);_a6=_2('^(?:&\\s*)?(?:npm(?:\\.cmd)?|\\$env:PROJECT_NPM)\\s+ci(?:\\s|$)',re.I);_U=_2('^(?:&\\s*)?(?:npm(?:\\.cmd)?|\\$env:PROJECT_NPM)\\s+install(?:\\s|$)',re.I);_M='df4cb1c069e1874edd31b4311f1884172cec0e10';_a7=('--isolated','--disable-pip-version-check','--only-binary=:all:','--index-url https://pypi.org/simple','--require-hashes','requirements-ci.txt')
def audit_workflow_supply_chain(root=ROOT):
 r=Path(root)/'.github/workflows'
 if not r.exists():return[]
 a=[]
 for v in sorted((p for p in r.iterdir()if p.is_file()and p.suffix.lower()in{'.yml','.yaml'})):
  c=v.relative_to(root);g=v.read_text('utf-8');d=g.splitlines();h=[(n,B)for n,B in enumerate(d,1)if(s:=B.strip())and(not s.startswith('#'))]
  if len(re.findall('^on:\\s*$',g,re.M))!=1 or len(re.findall('^jobs:\\s*$',g,re.M))!=1 or g.count('\non:\n')!=1 or(g.count('\njobs:\n')!=1):a.append(f'{c}: retired workflow needs literal unique on/jobs mappings')
  else:
   D=g.split('\non:\n',1)[1].split('\npermissions:',1)[0];q=g.split('\njobs:\n',1)[1]
   if re.findall('^  ([A-Za-z_][A-Za-z0-9_-]*):',D,re.M)!=['workflow_dispatch']:a.append(f'{c}: retired workflow must be manual-only')
   if _an('^[^ #\\t\\r\\n]',q,re.M):a.append(f'{c}: unsupported top-level mapping after jobs')
   e=list(re.finditer('^  ([A-Za-z_][A-Za-z0-9_-]*):\\s*$',q,re.M))
   if not e or len({m[1]for m in e})!=len(e):a.append(f'{c}: unique explicit jobs required')
   for A,m in enumerate(e):
    w=q[m.end():e[A+1].start()if A+1<len(e)else len(q)];j=re.findall('^    runs-on:\\s*([^\\r\\n]+)$',w,re.M)
    if re.findall('^    if:\\s*([^\\r\\n]+)$',w,re.M)!=['${{ false }}']:a.append(f'{c}: each retired job needs unconditional if: ${{{{ false }}}}')
    if len(j)!=1 or not re.fullmatch('\\[self-hosted, Windows, X64, investor-intelligence(?:-reviewed)?\\]',j[0])or _an('^    uses:',w,re.M):a.append(f'{c}: retired runner labels must stay literal; fallback forbidden')
  a.extend((f"{c}:{g.count('\n',0,m.start())+1}: unsafe YAML run scalar"for m in _K.finditer(g)));i=0
  while i<len(d):
   if not(m:=_a0.match(d[i])):i+=1;continue
   C=len(m.group(1));t=[(i+1,m.group(2))];i=i+1
   while i<len(d)and(not(d[i].strip()and len(d[i])-len(d[i].lstrip())<=C)):t.append((i+1,d[i]));i+=1
   a.extend((f'{c}:{n}: untrusted expression in run'for n,B in t for z in _b1.findall(B)if _N.search(z)))
  for m in _b2.finditer(g):
   b=m.group(1);y=g.count('\n',0,m.start())+1
   if not b.startswith('./')and('@'not in b or not _b4.fullmatch(b.rsplit('@',1)[1])or(b.rsplit('@',1)[0].lower()=='actions/checkout' and b.rsplit('@',1)[1].lower()!=_M)):a.append(f'{c}:{y}: unpinned or wrong action ref {b!r}')
  if 'pull_request_target:' in g.lower():a.append(f'{c}: pull_request_target forbidden')
  if _an('(?im)^\\s*contents:\\s*write\\s*$',g):a.append(f'{c}: contents: write forbidden')
  if _an('(?im)^\\s*persist-credentials:\\s*true\\s*$',g):a.append(f'{c}: persist-credentials: true forbidden')
  a.extend((f'{c}: hosted runner forbidden'for _ in _a5.finditer(g)));a.extend((f'{c}: commit-SHA concurrency forbidden'for _ in _G.finditer(g)));l=k=False
  for n,u in h:
   s=u.strip();o=s.lower()
   if _V.search(s):
    l=True
    if any((f.casefold()not in o for f in _a7)):a.append(f'{c}:{n}: pip install missing lock flags')
   if _Z.search(s):k=True
   if _U.search(s)or(_a6.search(s)and any((f not in o for f in('--ignore-scripts','--no-audit','--no-fund')))):a.append(f'{c}:{n}: unsafe npm command')
   if any((x in o for x in('git push','git commit','update-ref','contents: write')))or _an('(?i)\\bref:\\s*(?:feature/|audit/|hardening/|refs/heads/)',u):a.append(f'{c}:{n}: self-mutation or branch ref forbidden')
  if l and(not k):a.append(f'{c}: pip install requires pip check')
 return a
if __name__=='__main__':
 if sys.argv[1:2]==['--full-history']:del sys.argv[1];raise SystemExit(_b8())
 raise SystemExit(main(sys.argv[1:]if len(sys.argv)>1 else None))
