#!/usr/bin/env python3
from __future__ import annotations;import argparse,importlib.util,json,os,sys,tempfile;from datetime import datetime,timezone;from pathlib import Path;LEDGER_SCHEMA,CADENCE_SCHEMA,V344_CAP,V345_CAP,MAX_BYTES,UTC_SLOTS="V342_UTC_DAY_PUT_LEDGER_V1","V342_SEC_CADENCE_V1",240,600,1024,(1,9,17);V344_TRIES_PER_SLOT,V345_TRIES_PER_SLOT,V346_TRIES_PER_SLOT,V351_TRIES_PER_SLOT,V342_TRIES_PER_SLOT,V358_TRIES_PER_SLOT=60,66,93,96,48,102;KNOWN_TRIES_PER_SLOT=(V344_TRIES_PER_SLOT,V345_TRIES_PER_SLOT,V346_TRIES_PER_SLOT,V351_TRIES_PER_SLOT,V358_TRIES_PER_SLOT);_b=lambda scripts_dir:(sys.path.insert(0,str(Path(scripts_dir).resolve())),((a:=__import__('ranking_write_policy'))),a)[-1]
def _try(fn,*hs):
 try:return fn()
 except tuple(y for x,_ in hs for y in(x if isinstance(x,tuple)else(x,)))as e:h=next(h for x,h in hs if isinstance(e,x));return h(e)if h.__code__.co_argcount else h()
def _raise(e,*c):raise(setattr(e,'__cause__',c[0]),e)[1]if c else e
def _a(policy,path:Path,raw:bytes)->None:
 policy._safe_path(path);path.parent.mkdir(parents=True,exist_ok=True);a=None
 try:
  with tempfile.NamedTemporaryFile(mode="wb",dir=str(path.parent),prefix=path.name+".",suffix=".tmp",delete=False)as s:a=s.name;s.write(raw);s.flush();os.fsync(s.fileno())
  os.replace(a,str(path));a=None
 finally:_try(lambda:os.unlink(a),(FileNotFoundError,lambda:None))if(a is not None)else None
_pairs=lambda items:(((a:={})),[(a.__setitem__(k,v)if k not in a else(_ for _ in()).throw(ValueError("DUPLICATE_KEY")))for k,v in items],a)[-1]
def downgrade_ledger(policy,path:Path)->str:
 path=Path(path);policy._safe_path(path)
 if not path.exists():return "ABSENT"
 with policy._locked(path.with_name(path.name+".lock")):
  with path.open("rb")as s:b=s.read(MAX_BYTES+1)
  try:_raise(ValueError())if(len(b)>MAX_BYTES)else None;a=json.loads(b.decode("utf-8"),object_pairs_hook=_pairs);_raise(ValueError())if(not isinstance(a,dict)or set(a)!={"schema","utc_day","used","cap"}or a["schema"]!=LEDGER_SCHEMA or not isinstance(a["utc_day"],str)or type(a["used"])is not int or type(a["cap"])is not int or a["cap"]not in(V344_CAP,V345_CAP)or not 0<=a["used"]<=a["cap"]or datetime.strptime(a["utc_day"],"%Y-%m-%d").strftime("%Y-%m-%d")!=a["utc_day"])else None
  except(ValueError,TypeError,UnicodeError):return "INVALID"
  if a["cap"]==V344_CAP:return "ALREADY_LEGACY"
  _a(policy,path.with_name(f"{path.name}.cap-{a['cap']}.{a['utc_day']}.bak"),b);_a(policy,path,json.dumps({"schema":LEDGER_SCHEMA,"utc_day":a["utc_day"],"used":min(a["used"],V344_CAP),"cap":V344_CAP},sort_keys=True,separators=(",",":")).encode("ascii"));return "DOWNGRADED"
def normalize_cadence(policy,path:Path,now:datetime,per_slot:int=V344_TRIES_PER_SLOT)->str:
 path=Path(path);policy._safe_path(path);c=now.astimezone(timezone.utc).strftime("%Y-%m-%d")
 if not path.exists():return "ABSENT"
 with policy._locked(path.with_name(path.name+".lock")):
  try:_raise(ValueError())if(path.stat().st_size>2048)else None;a=json.loads(path.read_text(encoding="utf-8"));_raise(ValueError())if(not isinstance(a,dict)or set(a)!={"schema","utc_day","scheduled_slots","recovery_count","reserved_tries"}or a["schema"]!=CADENCE_SCHEMA or not isinstance(a["utc_day"],str)or not isinstance(a["scheduled_slots"],list)or not all(type(i)is int and i in UTC_SLOTS for i in a["scheduled_slots"])or type(a["recovery_count"])is not int or type(a["reserved_tries"])is not int)else None
  except(OSError,ValueError,TypeError,KeyError,UnicodeError):return "INVALID"
  if a["utc_day"]!=c or not(b:=len(a["scheduled_slots"])+a["recovery_count"])or a["reserved_tries"]not in tuple(b*n for n in KNOWN_TRIES_PER_SLOT if n>per_slot):return "UNCHANGED"
  a["reserved_tries"]=b*per_slot;_a(policy,path,json.dumps(a,sort_keys=True,separators=(",",":")).encode("utf-8"));return "REWRITTEN"
target_runtime=lambda scripts:([((c:=h),(b:=g))for(h,g)in[(Path(scripts)/"v342_put_ledger.py",Path(scripts)/"v342_cadence.py")]],((e:=c.is_file()and "LEGACY_CAPS"in c.read_text(encoding="utf-8"))),((e,V344_TRIES_PER_SLOT)if(not b.is_file())else(sys.path.insert(0,str(Path(scripts).resolve())),((f:=importlib.util.spec_from_file_location("restored_v342_cadence",b))),((d:=importlib.util.module_from_spec(f))),f.loader.exec_module(d),((a:=d.PUTS_PER_CYCLE)),(_raise(ValueError("TARGET_CYCLE_UNKNOWN"))if(type(a)is not int or not V342_TRIES_PER_SLOT<=a<=V358_TRIES_PER_SLOT)else None),(e,a))[-1]))[-1]
def main(argv=None)->int:ap=argparse.ArgumentParser();ap.add_argument("command",choices=["rollback-state"]);ap.add_argument("--runtime-root",type=Path,required=True);ap.add_argument("--scripts-dir",type=Path,default=None);ap.add_argument("--target-scripts-dir",type=Path,default=None);a=ap.parse_args(argv);c=a.runtime_root.resolve();b=a.scripts_dir if a.scripts_dir is not None else c/"scripts";return _try(lambda:(((d:=_b(b))),[((f:=h),(e:=g))for(h,g)in[target_runtime(a.target_scripts_dir)if a.target_scripts_dir else(False,V344_TRIES_PER_SLOT)]],print(json.dumps({"ledger":"KEPT_CAP600"if f else downgrade_ledger(d,c.parent/"V342State/put-ledger.json"),"cadence":normalize_cadence(d,c/"data/v342-publication/cadence-state.json",datetime.now(timezone.utc),e)},sort_keys=True)),0)[-1],((OSError,ValueError,ImportError,AttributeError,AssertionError),lambda:(print("V342_ROLLBACK_STATE_FAILED",file=sys.stderr),1)[-1]))
if __name__=="__main__":sys.exit(main())
