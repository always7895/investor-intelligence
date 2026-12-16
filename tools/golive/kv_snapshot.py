#!/usr/bin/env python3
from __future__ import annotations;import argparse,hashlib,json,os,re,shutil,subprocess,sys,time,urllib.error,urllib.parse,urllib.request,uuid;from pathlib import Path;DEFAULT_BASE,DEFAULT_NS,POINTER,RUN_ID,MAX_PUTS,SCHEMA="https://api.cloudflare.com/client/v4","96142af40b5d4213862d5483fe3a66da","snapshot:current",re.compile(r"^\d{8}T\d{6}Z-[0-9a-f]{12}$"),16,"V342_KV_SNAPSHOT_V1"
def within(cm,fn):
 with cm as v:return fn(v)if fn.__code__.co_argcount else fn()
def _try(fn,*hs):
 try:return fn()
 except tuple(y for x,_ in hs for y in(x if isinstance(x,tuple)else(x,)))as e:h=next(h for x,h in hs if isinstance(e,x));return h(e)if h.__code__.co_argcount else h()
def _raise(e,*c):raise(setattr(e,'__cause__',c[0]),e)[1]if c else e
class SnapshotError(RuntimeError):pass
fail,sha=(lambda code:SnapshotError(code)),(lambda b:hashlib.sha256(b).hexdigest());check_base=lambda base:base.rstrip("/")if((u:=urllib.parse.urlparse(base)).scheme=="https"and u.hostname)or(u.scheme=="http"and u.hostname in("127.0.0.1","localhost","::1"))else(_ for _ in()).throw(fail("KV_SNAPSHOT_BASE_URL_REFUSED"));refresh_token=lambda cloud_dir,base:"SKIPPED"if(base.rstrip("/")!=DEFAULT_BASE or cloud_dir is None or os.environ.get("CLOUDFLARE_API_TOKEN","").strip())else("REFRESH_FAILED"if(not(a:=shutil.which("node"))or not(b:=Path(cloud_dir)/"node_modules/wrangler/bin/wrangler.js").is_file())else _try(lambda:("REFRESH_RAN"if subprocess.run([a,str(b),"whoami"],cwd=str(cloud_dir),stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=120).returncode==0 else "REFRESH_FAILED"),((OSError,subprocess.TimeoutExpired),lambda:"REFRESH_FAILED")))
def token()->str:
 if t:=os.environ.get("CLOUDFLARE_API_TOKEN","").strip():return t
 for p in[Path(os.environ[a])/b for a,b in(("XDG_CONFIG_HOME",".wrangler/config/default.toml"),("USERPROFILE",".wrangler/config/default.toml"),("APPDATA","xdg.config/.wrangler/config/default.toml"),("HOME",".wrangler/config/default.toml"))if os.environ.get(a)]:
  try:
   if m:=re.search(r'^\s*(?:oauth_token|api_token)\s*=\s*"([^"]+)"',p.read_text(encoding="utf-8"),re.M):return m.group(1)
  except OSError:pass
 raise fail("KV_SNAPSHOT_CREDENTIAL_MISSING")
class Client:
 __init__=lambda self,base,account,ns:(setattr(self,'base',check_base(base)),(_raise(fail("KV_SNAPSHOT_ACCOUNT_MISSING"))if(not account)else None),[(setattr(self,'token',d),setattr(self,'puts',c),setattr(self,'non_get',b),setattr(self,'root',a))for(d,c,b,a)in[(token(),0,0,"%s/accounts/%s/storage/kv/namespaces/%s"%(self.base,urllib.parse.quote(account,safe=""),urllib.parse.quote(ns,safe="")))]],None)[-1];_req=lambda self,method,url,body=None,ctype=None:((setattr(self,'non_get',__import__('operator').iadd(self.non_get,1))if(method!="GET")else None),_try(lambda:within(urllib.request.urlopen(urllib.request.Request(url,data=body,method=method,headers={"Authorization":"Bearer "+self.token,**({"Content-Type":ctype}if ctype else{})}),timeout=30),lambda r:(r.status,r.read())),(urllib.error.HTTPError,lambda e:(e.code,e.read())),((urllib.error.URLError,OSError,TimeoutError),lambda:(_raise(fail("KV_SNAPSHOT_NETWORK_FAILURE"),None),None)[-1])))[-1];get=lambda self,key:([((s:=c),(b:=a))for(c,a)in[self._req("GET",self.root+"/values/"+urllib.parse.quote(key,safe=""))]],(b if s==200 else None if s==404 else(_ for _ in()).throw(fail("KV_SNAPSHOT_GET_HTTP_%d"%s))))[-1]
 def list(self,prefix:str)->list[dict]:
  c,a=[],""
  while True:
   s,b=self._req("GET",self.root+"/keys?"+urllib.parse.urlencode({"prefix":prefix,"limit":"1000",**({"cursor":a}if a else{})}));d=json.loads(b.decode("utf-8"))if s==200 else(_ for _ in()).throw(fail("KV_SNAPSHOT_LIST_HTTP_%d"%s));c+=d.get("result")or[]
   if not(a:=(d.get("result_info")or{}).get("cursor")or ""):return c
 put=lambda self,key,value,expiration,metadata:((_raise(fail("KV_SNAPSHOT_PUT_BUDGET"))if(self.puts>=MAX_PUTS)else None),setattr(self,'puts',__import__('operator').iadd(self.puts,1)),((c:=self.root+"/values/"+urllib.parse.quote(key,safe="")+("?expiration=%d"%int(expiration)if expiration else ""))),([((s:=b),(_:=a))for(b,a)in[self._req("PUT",c,value,"application/octet-stream")]]if(metadata is None)else(((bd:="----kvsnap"+uuid.uuid4().hex)),[((s:=b),(_:=a))for(b,a)in[self._req("PUT",c,(("--%s\r\nContent-Disposition: form-data; name=\"value\"\r\n\r\n"%bd).encode()+value+("\r\n--%s\r\nContent-Disposition: form-data; name=\"metadata\"\r\n\r\n"%bd).encode()+json.dumps(metadata).encode()+("\r\n--%s--\r\n"%bd).encode()),"multipart/form-data; boundary="+bd)]])),(_raise(fail("KV_SNAPSHOT_PUT_HTTP_%d"%s))if(s!=200)else None),None)[-1]
def pointer_run(raw:bytes)->str:
 try:a=json.loads(raw.decode("utf-8")).get("run_id")
 except(ValueError,UnicodeError,AttributeError):raise fail("KV_SNAPSHOT_POINTER_INVALID")from None
 _raise(fail("KV_SNAPSHOT_POINTER_INVALID"))if(not isinstance(a,str)or not RUN_ID.match(a))else None;return a
capture=lambda c,out:((_raise(fail("KV_SNAPSHOT_DIR_EXISTS"))if out.exists()else None),(_raise(fail("KV_SNAPSHOT_POINTER_ABSENT"))if((g:=c.get(POINTER))is None)else None),((f:=pointer_run(g))),((d:={r["name"]:r for r in c.list("snapshot:%s:"%f)})),out.mkdir(parents=True),((e:=[])),[((_raise(fail("KV_SNAPSHOT_KEY_VANISHED"))if((a:=g if b==POINTER else c.get(b))is None)else None),((fn:="k%03d.bin"%i)),(out/fn).write_bytes(a),((r:=d.get(b,{}))),e.append({"name":b,"file":fn,"bytes":len(a),"sha256":sha(a),"expiration":r.get("expiration"),"metadata":r.get("metadata")}))for i,b in enumerate(sorted(d)+[POINTER])],(out/"index.json").write_text(json.dumps({"schema":SCHEMA,"run_id":f,"captured_utc":time.strftime("%Y-%m-%dT%H:%M:%SZ",time.gmtime()),"keys":e},indent=1,sort_keys=True),encoding="utf-8"),{"keys":len(e),"run_id":f})[-1];livecheck=lambda c:((_raise(fail("KV_SNAPSHOT_POINTER_ABSENT"))if((d:=c.get(POINTER))is None)else None),((b:=pointer_run(d))),((a:=[r["name"]for r in c.list("snapshot:%s:"%b)])),(_raise(fail("KV_SNAPSHOT_NO_RUN_KEYS"))if(not a)else None),(_raise(fail("KV_SNAPSHOT_RUN_KEY_UNREADABLE"))if sum(1 for n in a if c.get(n)is None)else None),(_raise(fail("KV_SNAPSHOT_LIVECHECK_SENT_NON_GET"))if c.non_get else None),{"pointer":"present","run_id":b,"run_keys":len(a),"all_readable":True,"writes":c.non_get})[-1];compare=lambda c,doc,src:[a["name"]for a in doc["keys"]if c.get(a["name"])!=(src/a["file"]).read_bytes()]
def load(src:Path)->dict:
 try:a=json.loads((src/"index.json").read_text(encoding="utf-8"))
 except(OSError,ValueError):raise fail("KV_SNAPSHOT_INDEX_INVALID")from None
 _raise(fail("KV_SNAPSHOT_INDEX_INVALID"))if(a.get("schema")!=SCHEMA or not a.get("keys"))else None;_raise(fail("KV_SNAPSHOT_FILE_CORRUPT"))if any(sha((src/b["file"]).read_bytes())!=b["sha256"]for b in a["keys"])else None;_raise(fail("KV_SNAPSHOT_INDEX_INVALID"))if(len(a["keys"])>MAX_PUTS or a["keys"][-1]["name"]!=POINTER)else None;return a
def restore(c:Client,src:Path,dry:bool)->dict:g,e,d,a=load(src),time.time(),0,0;[((_raise(fail("KV_SNAPSHOT_POINTER_EXPIRED"))if(b["name"]==POINTER)else None),((a:=__import__('operator').iadd(a,1))))if((f:=b.get("expiration"))and f<=e+60)else((c.put(b["name"],(src/b["file"]).read_bytes(),f,b.get("metadata"))if(not dry)else None),((d:=__import__('operator').iadd(d,1))))for b in g["keys"]];return{"would_put":d,"skipped_expired":a}if dry else((_raise(fail("KV_SNAPSHOT_READBACK_MISMATCH"))if compare(c,{"keys":[r for r in g["keys"]if not(r.get("expiration")and r["expiration"]<=e+60)]},src)else None),{"put":d,"skipped_expired":a,"readback":"BYTE_EQUAL"})[-1]
def main(argv=None)->int:
 ap=argparse.ArgumentParser();ap.add_argument("command",choices=["capture","restore","verify","pointer","livecheck"]);ap.add_argument("--dir",type=Path);ap.add_argument("--base-url",default=os.environ.get("CLOUDFLARE_API_BASE_URL",DEFAULT_BASE));ap.add_argument("--account-id",default=os.environ.get("CLOUDFLARE_ACCOUNT_ID",""));ap.add_argument("--namespace-id",default=DEFAULT_NS);ap.add_argument("--dry-run",action="store_true");ap.add_argument("--wrangler-cloud",type=Path);a=ap.parse_args(argv)
 try:
  print("KV_SNAPSHOT_NOTE token refresh did not run cleanly; continuing with the stored token",file=sys.stderr)if(refresh_token(a.wrangler_cloud,a.base_url)=="REFRESH_FAILED")else None;c=Client(a.base_url,a.account_id,a.namespace_id)
  if a.command=="pointer":d=c.get(POINTER);b={"present":d is not None,**({"run_id":pointer_run(d),"sha256":sha(d)}if d is not None else{})}
  elif a.command=="livecheck":b=livecheck(c)
  elif a.dir is None:raise fail("KV_SNAPSHOT_DIR_REQUIRED")
  elif a.command in("capture","restore"):b=capture(c,a.dir)if a.command=="capture"else restore(c,a.dir,a.dry_run)
  else:
   f=load(a.dir);g=compare(c,f,a.dir);b={"keys":len(f["keys"]),"mismatched":len(g)}
   if g:print(json.dumps(b,sort_keys=True));return 1
  print(json.dumps(b,sort_keys=True));return 0
 except SnapshotError as e:print("KV_SNAPSHOT_FAILED "+str(e),file=sys.stderr);return 1
if __name__=="__main__":sys.exit(main())
