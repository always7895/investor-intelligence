#!/usr/bin/env python3
from __future__ import annotations
import sys as _sys_p,pathlib as _pl_p;_sd_p=str(_pl_p.Path(__file__).resolve().parent);_sd_p in _sys_p.path or _sys_p.path.insert(0,_sd_p);import argparse,hashlib,json,os,re,sys
from datetime import datetime,timezone
from pathlib import Path
import core_primitives as cp,ranking_write_policy as policy,v342_cadence as cadence
ENV,_FORMAT="V342_CLOCK_UTC",re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z\Z")
def _d():
 a=os.environ.get(ENV)
 if a is None:return datetime.now(timezone.utc)
 cp.req(bool(_FORMAT.match(a)),"V342_CLOCK_OVERRIDE_INVALID");return datetime.fromisoformat(a[:-1]+"+00:00")
class _h:
 ENV=ENV;now=staticmethod(_d)
clock=_h;now=_d
LEDGER_SCHEMA,ENABLE_SCHEMA="V342_UTC_DAY_PUT_LEDGER_V1","V342_PUBLICATION_ENABLE_V1"
DAY_CAP,DAY_LIMIT,LEGACY_CAPS=cadence.PUT_LEDGER_CAP,cadence.PUT_DAILY_LIMIT,frozenset({240})
STATE_DIRNAME,LEDGER_NAME,ENABLE_NAME,MAX_BYTES="V342State","put-ledger.json","publication-enabled.json",1024
class LedgerDenied(ValueError):pass
_req=lambda ok,msg,cls=LedgerDenied:cp.req(ok,msg,cls)
state_dir=lambda root:Path(root).resolve().parent/STATE_DIRNAME
ledger_path=lambda root:state_dir(root)/LEDGER_NAME
enable_path=lambda root:state_dir(root)/ENABLE_NAME
_day=lambda t:cadence.utc(t).strftime("%Y-%m-%d")
_lock=lambda p:policy._locked(p.with_name(p.name+".lock"))
_e=lambda root:hashlib.sha256(os.path.normcase(str(Path(root).resolve())).encode("utf-8")).hexdigest()
def _pairs(items):
 a={}
 for k,v in items:
  _req(k not in a,"PUT_LEDGER_INVALID");a[k]=v
 return a
def _a(path,raw):
 policy._safe_path(path);return cp.atomic_write_bytes(path,raw,fsync_dir=False)
_g=lambda path,doc:_a(path,json.dumps(doc,sort_keys=True,separators=(",",":")).encode("ascii"))
def _f(raw):
 _req(len(raw)<=MAX_BYTES,"PUT_LEDGER_INVALID")
 try:
  a=json.loads(raw.decode("utf-8"),object_pairs_hook=_pairs);_req(isinstance(a,dict)and set(a)=={"schema","utc_day","used","cap"}and a["schema"]==LEDGER_SCHEMA and isinstance(a["utc_day"],str)and type(a["used"])is int and type(a["cap"])is int,"",ValueError);b=a["cap"];_req((b==DAY_CAP or(b in LEGACY_CAPS and b<DAY_CAP))and 0<=a["used"]<=b and datetime.strptime(a["utc_day"],"%Y-%m-%d").strftime("%Y-%m-%d")==a["utc_day"],"",ValueError);return a
 except(ValueError,TypeError,UnicodeError):
  raise LedgerDenied("PUT_LEDGER_INVALID")from None
def _c(path):
 policy._safe_path(path)
 try:
  with path.open("rb")as s:a=s.read(MAX_BYTES+1)
 except FileNotFoundError:
  raise LedgerDenied("PUT_LEDGER_MISSING")from None
 return a,_f(a)
def _b(path,raw,doc):
 b=path.with_name(f"{path.name}.cap-{doc['cap']}.{doc['utc_day']}.bak");policy._safe_path(b);_a(b,raw);a={"schema":LEDGER_SCHEMA,"utc_day":doc["utc_day"],"used":doc["used"],"cap":DAY_CAP};_g(path,a);return a
def _load(path,now,*,locked=False):
 d,a=_c(path);b=_day(now);_req(a["utc_day"]<=b,"PUT_LEDGER_CLOCK_REGRESSION")
 if a["cap"]!=DAY_CAP:
  if locked:
   a=_b(path,d,a)
  else:
   with _lock(path):
    c,a=_c(path);_req(a["utc_day"]<=b,"PUT_LEDGER_CLOCK_REGRESSION")
    if a["cap"]!=DAY_CAP:a=_b(path,c,a)
 return{"schema":LEDGER_SCHEMA,"utc_day":b,"used":0,"cap":DAY_CAP}if a["utc_day"]<b else a
def peek(path,now):
 _,b=_c(Path(path));a=_day(now);_req(b["utc_day"]<=a,"PUT_LEDGER_CLOCK_REGRESSION");return{"schema":LEDGER_SCHEMA,"utc_day":a,"used":0,"cap":DAY_CAP}if b["utc_day"]!=a else b
read=lambda path,now:_load(Path(path),now)
def reserve(path,now):
 path=Path(path)
 try:
  with _lock(path):
   a=_load(path,now,locked=True)
   if a["used"]+1>DAY_LIMIT:return False
   a["used"]+=1;_g(path,a);return True
 except(OSError,ValueError,UnicodeError):
  return False
def init(path,now,seed_used=0):
 path=Path(path);_req(type(seed_used)is int and 0<=seed_used<=DAY_CAP,"PUT_LEDGER_INVALID");policy._safe_path(path);path.parent.mkdir(parents=True,exist_ok=True)
 with _lock(path):
  if path.exists():_load(path,now,locked=True);return "EXISTS"
  _g(path,{"schema":LEDGER_SCHEMA,"utc_day":_day(now),"used":seed_used,"cap":DAY_CAP});return "CREATED"
cadence_seed=lambda root,now:min(int(cadence.read_state(Path(root)/"data/v342-publication/cadence-state.json",now)["reserved_tries"]),DAY_CAP)
def enabled(root):
 a=enable_path(root)
 try:
  policy._safe_path(a)
  with a.open("rb")as s:c=s.read(MAX_BYTES+1)
  return len(c)<=MAX_BYTES and isinstance(b:=json.loads(c.decode("utf-8"),object_pairs_hook=_pairs),dict)and set(b)=={"schema","runtime_root_sha256"}and b["schema"]==ENABLE_SCHEMA and b["runtime_root_sha256"]==_e(root)
 except(OSError,ValueError,UnicodeError):
  return False
def enable(root,now):
 _load(ledger_path(root),now);_g(enable_path(root),{"schema":ENABLE_SCHEMA,"runtime_root_sha256":_e(root)})
disable=lambda root:enable_path(root).unlink(missing_ok=True)
class PutGate:
 def __init__(self,root,now_fn=_d):
  self.root,self.now=Path(root),now_fn
 def permit(self):
  return enabled(self.root)and reserve(ledger_path(self.root),self.now())
def main(argv=None):
 p=argparse.ArgumentParser();p.add_argument("command",choices=["init","enable","disable","status"]);p.add_argument("--runtime-root",type=Path,required=True);b=p.parse_args(argv);a=b.runtime_root.resolve()
 try:
  _req((a/"scripts/v342_put_ledger.py").is_file(),"V342_ROOT_INVALID");t=clock.now()
  if b.command=="init":print("V342_PUT_LEDGER "+init(ledger_path(a),t,cadence_seed(a,t)))
  elif b.command=="enable":enable(a,t);print("V342_PUBLICATION_ENABLED")
  elif b.command=="disable":disable(a);print("V342_PUBLICATION_DISABLED")
  else:
   c=peek(ledger_path(a),t);print(json.dumps({"enabled":enabled(a),"utc_day":c["utc_day"],"used":c["used"],"cap":c["cap"],"limit":DAY_LIMIT,"cap_state":"CURRENT"if c["cap"]==DAY_CAP else "LEGACY_CAP"},sort_keys=True))
  return 0
 except(LedgerDenied,cadence.CadenceDenied,OSError,ValueError)as err:
  print(str(err)if isinstance(err,LedgerDenied)else "V342_PUT_LEDGER_FAILED",file=sys.stderr);return 1
if __name__=="__main__":sys.exit(main())
