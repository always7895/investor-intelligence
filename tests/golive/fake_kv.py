from __future__ import annotations;import argparse,base64,hashlib,json,re,sys,threading,time;from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer;from pathlib import Path;from urllib.parse import parse_qs,unquote,urlparse;KV=re.compile(r"^/client/v4/accounts/([^/]+)/storage/kv/namespaces/([^/]+)(/.*)?$")
def within(cm,fn):
 with cm as v:return fn(v)if fn.__code__.co_argcount else fn()
def _fin(fn,fin):
 try:return fn()
 finally:fin()
class State:__init__=lambda self,token:([(setattr(self,'token',f),setattr(self,'lock',e),setattr(self,'kv',d),setattr(self,'log',c),setattr(self,'rules',b),setattr(self,'put_count',a))for(f,e,d,c,b,a)in[(token,threading.Lock(),{},[],[],0)]],None)[-1];seed=lambda self,directory:(((a:=json.loads((directory/"index.json").read_text(encoding="utf-8"))["keys"])),[self.kv.__setitem__(r["name"],{"value":(directory/r["file"]).read_bytes(),"expiration":r.get("expiration"),"metadata":r.get("metadata")})for r in a],len(a))[-1]
def parse_multipart(raw:bytes,ctype:str):
 c,d,a=re.search(r"boundary=([^;]+)",ctype).group(1).strip('"').encode(),b"",None
 for e in raw.split(b"--"+c):
  if b"\r\n\r\n"not in e:continue
  f,b=e.split(b"\r\n\r\n",1);b=b[:-2]if b.endswith(b"\r\n")else b
  if b'name="value"'in f:d=b
  elif b'name="metadata"'in f:
   try:a=json.loads(b.decode())
   except ValueError:a=None
 return d,a
def make_handler(st:State):
 class H(BaseHTTPRequestHandler):
  protocol_version,server_version="HTTP/1.1","fakekv";log_message=lambda self,*a:(None,None)[-1];_send=lambda self,status,body,ctype="application/json",extra=None:(self.send_response(status),self.send_header("Content-Type",ctype),self.send_header("Content-Length",str(len(body))),[self.send_header(k,v)for k,v in(extra or{}).items()],self.end_headers(),self.wfile.write(body),None)[-1];_json=lambda self,status,obj,extra=None:(self._send(status,json.dumps(obj).encode(),extra=extra),None)[-1];_err=lambda self,status,code,msg,extra=None:(self._json(status,{"success":False,"errors":[{"code":code,"message":msg}],"messages":[],"result":None},extra),None)[-1]
  def _ok(self,res=None):return self._json(200,{"success":True,"errors":[],"messages":[],"result":res})
  _body=lambda self:(((n:=int(self.headers.get("Content-Length")or 0))),(self.rfile.read(n)if n else b""))[-1]
  def _handle(self,method:str):
   d=urlparse(self.path);q,h=parse_qs(d.query),self._body()
   if d.path.startswith("/__ctl"):return self._ctl(d.path,h)
   b,m=self.headers.get("Authorization")=="Bearer "+st.token,KV.match(d.path);e=(m.group(3)or "")if m else "";f=unquote(e[len("/values/"):])if e.startswith("/values/")else "";a={"t":time.time(),"method":method,"kind":"kv"if m else "other","sub":"values"if f else(e.strip("/").split("/")[0]if e else d.path),"key":f,"auth":b,"status":None,"bytes":len(h)};c=None
   with st.lock:
    st.log.append(a)
    for r in st.rules:
     if r["method"]in(method,"*")and re.search(r["key_re"],f or d.path):
      if r.get("skip",0)>0:r["skip"]-=1;continue
      if r["count"]!=0:r.__setitem__("count",__import__('operator').isub(r["count"],1))if(r["count"]>0)else None;c=dict(r);break
   if c:time.sleep(c["delay"])if c.get("delay")else None;a["status"]=c["status"];return self._err(c["status"],10000,"injected",{"Retry-After":"1"}if c["status"]==429 else None)
   if d.path.endswith("/user/tokens/verify"):a["status"]=200 if b else 401;return self._json(200,{"success":True,"result":{"status":"active"}})if b else self._err(401,10000,"auth")
   if not m:a["status"]=404;return self._err(404,7003,"unknown route")
   if not b:a["status"]=401;return self._err(401,10000,"Authentication error")
   if f:
    if method=="GET":
     s=within(st.lock,lambda:st.kv.get(f))
     if s is None:a["status"]=404;return self._err(404,10009,"get: 'key not found'")
     a["status"]=200;return self._send(200,s["value"],"application/octet-stream")
    if method=="PUT":i=self.headers.get("Content-Type","");l,g=parse_multipart(h,i)if i.startswith("multipart/form-data")else(h,None);o=int(q["expiration"][0])if "expiration"in q else(int(time.time())+int(q["expiration_ttl"][0])if "expiration_ttl"in q else None);within(st.lock,lambda:(st.kv.__setitem__(f,{"value":l,"expiration":o,"metadata":g}),setattr(st,'put_count',__import__('operator').iadd(st.put_count,1))));a["status"]=200;return self._ok()
    if method=="DELETE":within(st.lock,lambda:st.kv.pop(f,None));a["status"]=200;return self._ok()
   if e.startswith("/keys")and method=="GET":j=(q.get("prefix")or[""])[0];p=within(st.lock,lambda:[{"name":k,**({"expiration":st.kv[k]["expiration"]}if st.kv[k]["expiration"]else{}),**({"metadata":st.kv[k]["metadata"]}if st.kv[k]["metadata"]is not None else{})}for k in sorted(x for x in st.kv if x.startswith(j))]);a["status"]=200;return self._json(200,{"success":True,"errors":[],"messages":[],"result":p,"result_info":{"count":len(p),"cursor":""}})
   if e in("/bulk","/bulk/delete")and method in("PUT","POST"):
    n=json.loads(h.decode()or "[]")
    with st.lock:[(((v:=base64.b64decode(it["value"])if it.get("base64")else it["value"].encode())),((o:=it.get("expiration")or(int(time.time())+it["expiration_ttl"]if it.get("expiration_ttl")else None))),st.kv.__setitem__(it["key"],{"value":v,"expiration":o,"metadata":it.get("metadata")}),setattr(st,'put_count',__import__('operator').iadd(st.put_count,1)))if(e=="/bulk")else st.kv.pop(it,None)for it in n]
    a["status"]=200;return self._ok({})
   a["status"]=404;return self._err(404,7003,"unknown kv route")
  def _ctl(self,path,raw):
   if path=="/__ctl/ping":return self._json(200,{"ok":True})
   if path=="/__ctl/log":b=within(st.lock,lambda:list(st.log));return self._json(200,b)
   if path=="/__ctl/clear-log":within(st.lock,lambda:st.log.clear());return self._json(200,{"ok":True})
   if path=="/__ctl/rules":
    with st.lock:st.rules[:]=json.loads(raw.decode()or "[]")
    return self._json(200,{"ok":True})
   if path=="/__ctl/dump":
    with st.lock:b,c={k:{"sha256":hashlib.sha256(v["value"]).hexdigest(),"bytes":len(v["value"]),"expiration":v["expiration"]}for k,v in st.kv.items()},st.put_count
    return self._json(200,{"keys":b,"put_count":c})
   if path=="/__ctl/put":d=json.loads(raw.decode());within(st.lock,lambda:st.kv.__setitem__(d["key"],{"value":base64.b64decode(d["b64"]),"expiration":d.get("expiration"),"metadata":d.get("metadata")}));return self._json(200,{"ok":True})
   if path=="/__ctl/get":d=json.loads(raw.decode());a=within(st.lock,lambda:st.kv.get(d["key"]));return self._json(200,{"present":a is not None,"b64":base64.b64encode(a["value"]).decode()if a else None})
   return(self._json(200,{"ok":True}),threading.Thread(target=self.server.shutdown,daemon=True).start(),None)[-1]if(path=="/__ctl/shutdown")else self._err(404,1,"ctl unknown")
  do_GET=lambda self:(self._handle("GET"),None)[-1];do_PUT=lambda self:(self._handle("PUT"),None)[-1];do_POST=lambda self:(self._handle("POST"),None)[-1];do_DELETE=lambda self:(self._handle("DELETE"),None)[-1]
 return H
def main(argv=None)->int:ap=argparse.ArgumentParser();ap.add_argument("--seed",type=Path);ap.add_argument("--port",type=int,default=0);ap.add_argument("--token",default="harness-dummy-token");ap.add_argument("--portfile",type=Path,required=True);a=ap.parse_args(argv);st=State(a.token);st.seed(a.seed)if a.seed else None;b=ThreadingHTTPServer(("127.0.0.1",a.port),make_handler(st));b.daemon_threads=True;a.portfile.write_text(str(b.server_address[1]),encoding="ascii");_fin(lambda:b.serve_forever(),lambda:b.server_close());return 0
if __name__=="__main__":sys.exit(main())
