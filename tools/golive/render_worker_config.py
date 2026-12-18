#!/usr/bin/env python3
from __future__ import annotations;import argparse,hashlib,json,os,re,sys,tempfile,tomllib;from pathlib import Path;BINDINGS,CRONS,LIVE_WINS=("PUBLIC_CACHE","TENANT_PRIVATE_CACHE","EPHEMERAL_SECURITY_CACHE"),["0 2 * * *","0 10 * * *","0 18 * * *","40 * * * *"],("V213_LINE_ACCESS_MODE","V21_SCHEDULED_PUSH_ENABLED");CARRY=("V21_OWNER_PAIRING_ENABLED","MAX_WEBHOOK_AGE_SECONDS","MAX_REQUESTS_PER_MINUTE","V213_FRIEND_QA_GLOBAL_INFLIGHT","V213_FRIEND_QA_QUEUE_MAX","V213_FRIEND_QA_ACQUIRE_WAIT_MS","V213_FRIEND_JOB_WRITES_PER_DAY","PUBLIC_DATA_MAX_AGE_SECONDS","OPTION_DATA_MAX_AGE_SECONDS","V352_UX","V342_GLOBAL_LIVE_ENABLED","LINE_FREE_PUSH_POLICY")
def within(cm,fn):
 with cm as v:return fn(v)if fn.__code__.co_argcount else fn()
def _try(fn,*hs):
 try:return fn()
 except tuple(y for x,_ in hs for y in(x if isinstance(x,tuple)else(x,)))as e:h=next(h for x,h in hs if isinstance(e,x));return h(e)if h.__code__.co_argcount else h()
def _raise(e,*c):raise(setattr(e,'__cause__',c[0]),e)[1]if c else e
class Refuse(Exception):pass
load=lambda path:_try(lambda:within(open(path,"rb"),lambda f:tomllib.load(f)),((OSError,tomllib.TOMLDecodeError),lambda:(_raise(Refuse("RENDER_INPUT_UNREADABLE"),None),None)[-1]));toml_value=lambda v:("true"if v else "false")if isinstance(v,bool)else repr(v)if isinstance(v,(int,float))else json.dumps(v,ensure_ascii=False)if isinstance(v,str)else(_ for _ in()).throw(Refuse("RENDER_VAR_TYPE_UNSUPPORTED"))
def exported_classes(entry:Path)->set:
 try:a=entry.read_text(encoding="utf-8")
 except OSError:raise Refuse("RENDER_ENTRY_UNREADABLE")from None
 return{p.strip().split(" as ")[-1].strip()for m in re.finditer(r"(?:^|;\s*)export\s*\{([^}]*)\}",a,re.M)for p in m.group(1).split(",")if p.strip()}|set(re.findall(r"(?:^|;\s*)export\s+(?:abstract\s+)?class\s+([A-Za-z0-9_]+)",a,re.M))
inside_install_root,var_lines=(lambda out:any(p.name in("V213Runtime","V342State")or(p/"V213Runtime").exists()or(p/"V342State").exists()for p in(out.parent,*out.parent.parents))),(lambda final:[f"{k} = {toml_value(v)}" for k,v in final.items()]+[""])
def render(template:Path,live:Path,entry:Path)->tuple[str,list,list]:
 t,lv,w=load(template),load(live),{};_raise(Refuse("RENDER_TEMPLATE_CRONS_NOT_THE_FOUR"))if(t.get("triggers",{}).get("crons")!=CRONS)else None;_raise(Refuse("RENDER_LIVE_NAME_MISSING"))if(not isinstance(f:=lv.get("name"),str)or not f)else None;[(((n:=[x for x in lv.get("kv_namespaces",[])if isinstance(x,dict)and x.get("binding")==b])),(_raise(Refuse("RENDER_LIVE_KV_BINDING_NOT_EXACTLY_ONCE:"+b))if(len(n)!=1 or not isinstance(n[0].get("id"),str)or not n[0]["id"])else None),w.__setitem__(b,n[0]["id"]))for b in BINDINGS];q,i,o,g=dict(t.get("vars",{})),dict(lv.get("vars",{})),[m.get("tag")for m in t.get("migrations",[])],[m.get("tag")for m in lv.get("migrations",[])];_raise(Refuse("RENDER_LIVE_LAST_MIGRATION_NOT_IN_TEMPLATE"))if(g and g[-1]not in o)else None;p=exported_classes(entry);[_raise(Refuse("RENDER_LIVE_DO_CLASS_NOT_EXPORTED:"+str(d.get("name"))))if(d.get("class_name")not in p)else None for d in lv.get("durable_objects",{}).get("bindings",[])];_raise(Refuse("RENDER_ALL_FRIENDS_WITHOUT_FRIEND_GATE"))if(i.get("V213_LINE_ACCESS_MODE")=="all_friends"and "V213_FRIEND_QA_GATE"not in[d.get("name")for d in t.get("durable_objects",{}).get("bindings",[])])else None;j,r={**{k:v for k,v in q.items()if k not in LIVE_WINS},**{k:i[k]for k in(*LIVE_WINS,*CARRY)if k in i}},sorted(k for k in i if k not in q and k not in CARRY and k not in LIVE_WINS);l,c,a,e=[],"",None,False
 for y in template.read_text(encoding="utf-8").splitlines(keepends=True):
  h=y.rstrip("\r\n")
  if m:=re.match(r"^\s*\[(\[?)([^\]]+)\]\]?\s*(#.*)?$",h):(l.extend(var_lines(j)),((e:=True)))if(c=="vars"and not e)else None;c,a=m.group(2).strip(),None;l.append(h);continue
  if c==""and re.match(r"^name\s*=",h):l.append("name = "+toml_value(f));continue
  if c=="kv_namespaces":
   ((a:=mb.group(1)))if(mb:=re.match(r'^binding\s*=\s*"([^"]+)"',h))else None
   if re.match(r"^id\s*=",h):l.append("id = "+toml_value(w[a]if a in w else(_ for _ in()).throw(Refuse("RENDER_TEMPLATE_UNKNOWN_BINDING"))));continue
  elif c=="vars":continue
  l.append(h)
 l.extend(var_lines(j))if(c=="vars"and not e)else None;u="\n".join(l).rstrip("\n")+"\n";s=tomllib.loads(u);_raise(Refuse("RENDER_SELF_CHECK_FAILED"))if(s.get("name")!=f or s.get("vars")!=j)else None;return u,r,sorted(j)
def write_atomic(out:Path,data:bytes)->None:
 out.parent.mkdir(parents=True,exist_ok=True);fd,a=tempfile.mkstemp(dir=str(out.parent),prefix=out.name+".",suffix=".tmp")
 try:within(os.fdopen(fd,"wb"),lambda f:(f.write(data),f.flush(),os.fsync(f.fileno())));os.replace(a,out)
 except BaseException:_try(lambda:os.unlink(a),(OSError,lambda:None));raise
def main(argv=None)->int:ap=argparse.ArgumentParser();ap.add_argument("--template",type=Path,required=True);ap.add_argument("--live",type=Path,required=True);ap.add_argument("--out",type=Path,required=True);ap.add_argument("--entry",type=Path);a=ap.parse_args(argv);return _try(lambda:((_raise(Refuse("RENDER_OUT_INSIDE_INSTALL_ROOT"))if inside_install_root(d:=a.out.resolve())else None),[((e:=i),(b:=h),(f:=g))for(i,h,g)in[render(a.template,a.live,a.entry or(a.template.resolve().parent/"src/v213/v342-production-worker.ts"))]],((c:=e.encode("utf-8"))),(_raise(Refuse("RENDER_OUT_EXISTS_DIFFERENT"))if(d.exists()and d.read_bytes()!=c)else None),(write_atomic(d,c)if(not d.exists())else None),print("RENDER_OK sha256="+hashlib.sha256(c).hexdigest()+"\nRENDER_VARS_KEPT "+",".join(f)+"\nRENDER_VARS_DROPPED "+(",".join(b)if b else "-")+"\nRENDER_BINDINGS "+",".join(BINDINGS)),0)[-1],(Refuse,lambda e:(print("RENDER_REFUSED "+str(e),file=sys.stderr),1)[-1]))
if __name__=="__main__":sys.exit(main())
