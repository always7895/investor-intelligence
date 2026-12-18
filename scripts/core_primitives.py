from __future__ import annotations
import calendar,email.utils,functools,gc,gzip,hashlib,ipaddress,json,math,os,re,ssl,stat,tempfile,threading,time,urllib.error,urllib.parse,urllib.request,xml.etree.ElementTree as ET,zlib
from contextlib import suppress
from datetime import date,datetime,timedelta,timezone
from pathlib import Path
from typing import Any,Callable,Iterable,Mapping
from urllib.parse import urlsplit
_UTC_Z_RE,_DAY_RE,_DTD_RE=re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$"),re.compile(r"^\d{4}-\d{2}-\d{2}$"),re.compile(r"<!\s*(?:DOCTYPE|ENTITY)",re.I)
_MISSING,_DAY_CACHE,_ORD_CACHE,_MAX_DAY_CACHE,NASDAQ_MAX_BYTES=object(),{},{},65536,16*1024*1024
CONTACT_RE,CONTROL_CHARS_RE,_PRINTABLE_ASCII_RE=re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$"),re.compile(r"[\x00-\x1f\x7f-\x9f]"),re.compile(r"^[\x20-\x7e]+$")
DEFAULT_PRODUCT="Investor Intelligence/2.1"
_MISSING_CONTACT_MESSAGE,_OVERRIDE_MESSAGE="SEC_CONTACT_EMAIL must be configured locally as a valid contact address","SEC_USER_AGENT must include SEC_CONTACT_EMAIL"
_CONTROL_MESSAGE,_PRODUCT_MESSAGE,_UNADMITTED_MESSAGE="SEC contact or User-Agent must not contain control characters","product label must be a non-empty visible label","SEC_IDENTITY_HEADERS_UNADMITTED"
class SecContactError(RuntimeError):pass
def req(cond,msg="INVALID",exc_cls=ValueError):
 if not cond:raise exc_cls(msg)
_req=req
_a=lambda value:CONTROL_CHARS_RE.search(value)is not None
_c=lambda value:1<=len(value)<=512 and _PRINTABLE_ASCII_RE.fullmatch(value)is not None
def sec_identity_headers(product=DEFAULT_PRODUCT):
 c=os.getenv("SEC_CONTACT_EMAIL","")
 if _a(c):raise SecContactError(_CONTROL_MESSAGE)
 b=c.strip()
 if not CONTACT_RE.fullmatch(b):raise SecContactError(_MISSING_CONTACT_MESSAGE)
 if _a(product)or not(e:=product.strip()):raise SecContactError(_PRODUCT_MESSAGE)
 a=os.getenv("SEC_USER_AGENT",None)
 if a is not None and _a(a):raise SecContactError(_CONTROL_MESSAGE)
 d=f"{e} {b}"if a is None else a.strip()
 if _a(d):raise SecContactError(_CONTROL_MESSAGE)
 if b not in d:raise SecContactError(_OVERRIDE_MESSAGE)
 if not _c(b)or not _c(d):raise SecContactError(_UNADMITTED_MESSAGE)
 return{"User-Agent":d,"From":b}
def try_call(fn,default=None,exc=Exception):
 try:return fn()
 except exc:return default
def try_do(fn,default=None,exc=Exception):
 try:return fn()
 except exc:return default()if callable(default)else default
def throw(exc,*cause):
 if cause:raise exc from cause[0]
 raise exc
def within(cm,fn):
 with cm as v:return fn(v)
_try=try_call
rjson=lambda path,enc="utf-8":json.loads(Path(path).read_text(encoding=enc))
compact_json=lambda val,*,allow_nan=False,ensure_ascii=False:json.dumps(val,ensure_ascii=ensure_ascii,separators=(",",":"),allow_nan=allow_nan)
utc_now=lambda*,floor_sec=False:datetime.now(timezone.utc).replace(microsecond=0)if floor_sec else datetime.now(timezone.utc)
utc_iso=lambda dt=None:(dt or utc_now()).astimezone(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")
def parse_utc_iso(raw,*,strict_z=False):
 if not isinstance(raw,str)or not(s:=raw if strict_z else raw.strip())or(strict_z and not _UTC_Z_RE.fullmatch(s)):return None
 try:dt=datetime.strptime(s,"%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)if strict_z else datetime.fromisoformat(s.replace("Z","+00:00").replace("z","+00:00"))
 except ValueError:return None
 dt=dt.replace(tzinfo=timezone.utc)if dt.tzinfo is None else dt.astimezone(timezone.utc);return dt if(not strict_z or utc_iso(dt)==s)else None
def parse_utc_flex(raw):
 if(dt:=parse_utc_iso(raw))is not None or not isinstance(raw,str)or not raw.strip():return dt
 with suppress(TypeError,ValueError,IndexError):
  dt=email.utils.parsedate_to_datetime(raw.strip());return(dt.replace(tzinfo=timezone.utc)if dt.tzinfo is None else dt.astimezone(timezone.utc))if dt else None
 return None
def _cache_day(val):
 if len(val)==10 and val[4]=="-"and val[7]=="-"and val.isascii()and val[:4].isdigit()and val[5:7].isdigit()and val[8:10].isdigit():
  with suppress(ValueError):
   dt=date(int(val[:4]),int(val[5:7]),int(val[8:10]))
   if len(_DAY_CACHE)>=_MAX_DAY_CACHE:_DAY_CACHE.clear();_ORD_CACHE.clear()
   _DAY_CACHE[val]=dt;_ORD_CACHE[val]=dt.toordinal();return dt
 if len(_DAY_CACHE)>=_MAX_DAY_CACHE:_DAY_CACHE.clear();_ORD_CACHE.clear()
 _DAY_CACHE[val]=None;return None
def _k(val):
 o=(date(int(val[:4]),int(val[5:7]),int(val[8:10]))if isinstance(val,str)and len(val)==10 and val[4]=="-"and val[7]=="-"else date.fromisoformat(val)).toordinal()
 if len(_ORD_CACHE)>=_MAX_DAY_CACHE:_ORD_CACHE.clear()
 _ORD_CACHE[val]=o;return o
parse_iso_day=lambda val,_get=_DAY_CACHE.get:None if not isinstance(val,str)else(_cache_day(val)if(dt:=_get(val,_MISSING))is _MISSING else dt)
_day_ord=lambda val,_get=_ORD_CACHE.get:o if(o:=_get(val))is not None else _k(val)
canonical_day=lambda val:parse_iso_day(val)is not None
def finite_float(val,*,allow_str=False):
 tv=type(val)
 if tv is float:return val if math.isfinite(val)else None
 if tv is int:return float(val)
 if val is None or isinstance(val,bool)or(not allow_str and not isinstance(val,(int,float))):return None
 try:return x if math.isfinite(x:=float(val))else None
 except(TypeError,ValueError,OverflowError):return None
def pos_float(val,*,allow_str=False):
 tv=type(val)
 if tv is float:return val if val>0.0 and math.isfinite(val)else None
 if tv is int:return float(val)if val>0 else None
 return x if(x:=finite_float(val,allow_str=allow_str))is not None and x>0.0 else None
def is_synthetic_full_gm(gp_val,rev_val,has_cost):
 if has_cost:return False
 r,g=finite_float(rev_val),finite_float(gp_val);return r is not None and r>0.0 and g is not None and(g/r)>=0.985
canon_bytes=lambda val,*,ensure_ascii=False,indent=None,newline=False,allow_nan=False:(json.dumps(val,ensure_ascii=ensure_ascii,sort_keys=True,separators=None if indent is not None else(",",":"),indent=indent,allow_nan=allow_nan)+("\n"if newline else "")).encode("utf-8")
sha256_hex=lambda raw:hashlib.sha256(raw if isinstance(raw,(bytes,bytearray))else str(raw).encode("utf-8")).hexdigest()
_d=frozenset(("CON","PRN","AUX","NUL",*(f"COM{i}" for i in range(1,10)),*(f"LPT{i}" for i in range(1,10))))
bar_cache_name=lambda sym:f"_{sym}.json"if str(sym).upper().split(".",1)[0]in _d else f"{sym}.json"
bar_cache_sym=lambda name:(a[1:]if a.startswith("_")and a[1:].upper().split(".",1)[0]in _d else a)if(a:=name[:-5]if name.endswith(".json")else "")else ""
def assert_no_reparse(path,*,check_file=True,err="UNSAFE_PATH"):
 a=getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0)
 for c in reversed((path.absolute(),*path.absolute().parents)):
  with suppress(FileNotFoundError):
   b=c.lstat();req(not(stat.S_ISLNK(b.st_mode)or(getattr(b,"st_file_attributes",0)&a)),err)
 req(not(check_file and path.exists()and not path.is_file()),err)
def assert_inside(root,target,*,err="OFFSLOT_PATH_OUTSIDE_ROOT"):
 r,t=Path(root).resolve(),Path(target).resolve();req(t==r or r in t.parents,err);return t
def _no_dup_pairs(pairs):
 a={}
 for k,v in pairs:
  req(k not in a,f"DUPLICATE_KEY:{k}");a[k]=v
 return a
def read_bounded_bytes(path,max_bytes,*,check_reparse=False,err="FILE_TOO_LARGE"):
 if check_reparse:assert_no_reparse(path,err=err)
 req(path.stat().st_size<=max_bytes and len(a:=path.read_bytes())<=max_bytes,err);return a
read_json=lambda path,*,max_bytes=None,strict_dup=False,check_reparse=False,err="FILE_TOO_LARGE":json.loads((read_bounded_bytes(path,max_bytes,check_reparse=check_reparse,err=err)if max_bytes is not None else path.read_bytes()).decode("utf-8"),object_pairs_hook=_no_dup_pairs if strict_dup else None)
safe_read_json=lambda path,default=None,*,encoding="utf-8":try_call(lambda:loads_quiet(Path(path).read_text(encoding=encoding)),default,(OSError,ValueError,UnicodeError))
def stat_memo(path,cache,cap,load,default=None):
 try:
  st=path.stat();b=(str(path),st.st_mtime_ns,st.st_size)
 except OSError:
  return default
 if(c:=cache.get(b))is not None:return c
 a=load(path)
 if len(cache)>=cap:cache.clear()
 cache[b]=a;return a
def atomic_write_bytes(path,raw,*,fsync_dir=True):
 path.parent.mkdir(parents=True,exist_ok=True);a:str|None=None
 try:
  with tempfile.NamedTemporaryFile(mode="wb",dir=str(path.parent),prefix=f".{path.name}.{os.getpid()}.{threading.get_ident()}.",suffix=".tmp",delete=False)as fh:
   a=fh.name;fh.write(raw);fh.flush();os.fsync(fh.fileno())
  os.replace(a,path);a=None
  if fsync_dir and hasattr(os,"O_RDONLY"):
   with suppress(OSError):
    b=os.open(str(path.parent),os.O_RDONLY)
    try:os.fsync(b)
    finally:os.close(b)
 finally:
  if a is not None:
   with suppress(OSError):Path(a).unlink()
atomic_write_json=lambda path,val,*,ensure_ascii=False,indent=None,newline=False,allow_nan=False,fsync_dir=True:atomic_write_bytes(path,canon_bytes(val,ensure_ascii=ensure_ascii,indent=indent,newline=newline,allow_nan=allow_nan),fsync_dir=fsync_dir)
atomic_write_gzip_json=lambda path,val,*,compresslevel=6,mtime=0,ensure_ascii=False,allow_nan=False,fsync_dir=False:atomic_write_bytes(path,gzip.compress(json.dumps(val,separators=(",",":"),ensure_ascii=ensure_ascii,allow_nan=allow_nan).encode("utf-8"),compresslevel,mtime=mtime),fsync_dir=fsync_dir)
safe_read_gzip_json=lambda path,default=None:try_call(lambda:loads_quiet(gzip.decompress(Path(path).read_bytes()).decode("utf-8")),default,(OSError,ValueError,EOFError,UnicodeError,zlib.error))
class gc_paused:
 def __enter__(self):self.on=gc.isenabled();gc.disable();return self
 def __exit__(self,*_):
  if self.on:gc.enable()
  return False
loads_quiet=lambda raw:within(gc_paused(),lambda _:json.loads(raw))
def safe_parse_xml(raw,*,err="XML_DTD_REFUSED",exc_cls=ValueError):
 a=raw.decode("utf-8","replace")if isinstance(raw,(bytes,bytearray))else str(raw);req(not _DTD_RE.search(re.sub(r"<!--.*?-->|<\?.*?\?>|<!\[CDATA\[.*?\]\]>","",a,flags=re.S)),err,exc_cls);return ET.fromstring(a)
def check_https_url(url,*,allowed_hosts=None,allow_query=True,err="URL_REFUSED",exc_cls=ValueError):
 a=urlsplit(str(url or "").strip());c=(a.hostname or "").lower();b={h.lower()for h in allowed_hosts}if allowed_hosts is not None else None;req(not(a.scheme!="https"or not c or a.username is not None or a.password is not None or a.port is not None or(b is not None and c not in b)or(not allow_query and a.query)),err,exc_cls);return a
class NoRedirectHandler(urllib.request.HTTPRedirectHandler):
 def redirect_request(self,*a,**k):return None
def read_bounded_stream(resp,max_bytes,*,err="PAYLOAD_TOO_LARGE",exc_cls=ValueError):
 a=try_do(lambda:resp.read(max_bytes+1),lambda:resp.read(),TypeError);req(len(a)<=max_bytes,err,exc_cls);return a
def make_https_getter(*,allowed_hosts=None,headers=None,timeout=30.0,max_bytes=12_000_000,allow_redirects=False,allow_query=True,no_proxy=True,use_certifi=False,err="URL_REFUSED",exc_cls=RuntimeError):
 hosts,b=({h.lower()for h in allowed_hosts}if allowed_hosts is not None else None),None
 class _Guard(urllib.request.HTTPRedirectHandler):
  def redirect_request(self,r,fp,code,msg,hdrs,newurl):
   req(allow_redirects,f"{err}:REDIRECT_{code}",exc_cls);check_https_url(newurl,allowed_hosts=hosts,allow_query=allow_query,err=err,exc_cls=exc_cls);return super().redirect_request(r,fp,code,msg,hdrs,newurl)
 if use_certifi:
  with suppress(ImportError):
   import certifi;b=certifi.where()
 c=urllib.request.build_opener(urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=b)),_Guard(),*([urllib.request.ProxyHandler({})]if no_proxy else[]));a=dict(headers or{})
 def _fetch(url,*,extra_headers=None,data=None):
  check_https_url(url,allowed_hosts=hosts,allow_query=allow_query,err=err,exc_cls=exc_cls)
  with c.open(urllib.request.Request(url,data=data,headers={**a,**(extra_headers or{})}),timeout=timeout)as d:
   return read_bounded_stream(d,max_bytes,err="PAYLOAD_TOO_LARGE",exc_cls=exc_cls)
 return _fetch
def https_fetch_retry(fetcher,url,*,pauses=(1.0,2.0,4.0),retry_codes=(429,500,502,503,504),retry_exc=(OSError,TimeoutError,urllib.error.URLError),sleep_fn=time.sleep):
 for a in range(len(pauses)+1):
  try:return fetcher(url)
  except urllib.error.HTTPError as err:
   if err.code not in retry_codes or a>=len(pauses):raise
  except retry_exc:
   if a>=len(pauses):raise
  sleep_fn(pauses[a])
class _i:
 def __init__(self,data):self._data=data
 def __enter__(self):return self
 def __exit__(self,*exc):return False
 def read(self,size=-1):
  a,self._data=self._data,b"";return a
def open_nasdaq(request,timeout=None,max_bytes=NASDAQ_MAX_BYTES):
 from curl_cffi import requests as curl_requests;a=curl_requests.get(request.full_url,impersonate="chrome",timeout=timeout,allow_redirects=False,stream=True,headers=dict(request.header_items()))
 try:
  if a.status_code>=300:raise urllib.error.HTTPError(request.full_url,a.status_code,"HTTP error",None,None)
  b=bytearray()
  for c in a.iter_content(chunk_size=65536):
   b+=c;req(len(b)<=max_bytes,"PUBLIC_RESPONSE_SIZE_LIMIT")
  return _i(bytes(b))
 finally:
  a.close()
_h=lambda h:bool(h)and h!="localhost"and not h.endswith(".localhost")and(ip.is_global if(ip:=try_call(lambda:ipaddress.ip_address(h),None,ValueError))is not None else ":"not in h and not re.fullmatch(r"(?:0x[0-9a-f]*|\d+)(?:\.(?:0x[0-9a-f]*|\d+)){0,3}",h))
class SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
 def redirect_request(self,r,fp,code,msg,hdrs,newurl):
  p=urlsplit(newurl);a=(p.hostname or "").lower().rstrip(".");req(p.scheme=="https"and _h(a),f"REDIRECT_REFUSED_{code}");b=urllib.request.HTTPRedirectHandler.redirect_request(self,r,fp,code,msg,hdrs,newurl)
  if b is not None and a!=(urlsplit(r.full_url).hostname or "").lower().rstrip("."):
   for h in("Origin","Referer","Authorization","Cookie"):b.remove_header(h)
  return b
_SAFE_OPENER=urllib.request.build_opener(SafeRedirectHandler)
opener_for=lambda url:open_nasdaq if urllib.parse.urlsplit(url).hostname=="api.nasdaq.com"else _SAFE_OPENER.open
LSE_API,LSE_COMPONENT="https://api.londonstockexchange.com/api/v1/components/refresh","block_content:9524a5dd-7053-4f7a-ac75-71d12db796b4"
lse_post=lambda url,user_agent,*,timeout=120.0:within(_SAFE_OPENER.open(urllib.request.Request(LSE_API,data=json.dumps({"path":"live-markets/market-data-dashboard/price-explorer","parameters":"","components":[{"componentId":LSE_COMPONENT,"parameters":f"markets={url.split('#markets=', 1)[1]}&categories=EQUITY&page=0&size=3000"}]}).encode("utf-8"),method="POST",headers={"User-Agent":user_agent,"Content-Type":"application/json","Accept":"application/json"}),timeout=timeout),lambda r:r.read())
def lse_rows(raw):
 a=next((list(it["value"]["content"])for b in json.loads(raw.decode("utf-8"))for it in b.get("content")or[]if it.get("name")=="priceexplorersearch"),None);req(a is not None,"LSE_PRICE_EXPLORER_MISSING");return a
class PaceLimiter:
 def __init__(self,*,max_rps=None,min_interval=None,clock_fn=time.monotonic,sleep_fn=time.sleep):
  self.min_interval=float(min_interval if min_interval is not None else 1.0/max(0.1,4.0 if max_rps is None else float(max_rps)));self._clock,self._sleep,self._lock,self._next=clock_fn,sleep_fn,threading.Lock(),0.0
 def wait(self):
  with self._lock:
   b=self._clock();a=max(0.0,self._next-b)
   if a>0:self._sleep(a);b=self._clock()
   self._next=max(self._next,b)+self.min_interval;return a
 acquire=wait
def iter_sec_tickers(doc):
 if isinstance(doc,dict)and isinstance(doc.get("fields"),list)and isinstance(doc.get("data"),list):
  e={d:i for i,d in enumerate(doc["fields"])if isinstance(d,str)};b=lambda row,k:row[e[k]]if k in e and e[k]<len(row)else "";return[(int(c),s,str(b(a,"name")or b(a,"title")or "").strip(),str(b(a,"exchange")or "").strip())for a in doc["data"]if isinstance(a,(list,tuple))and(s:=str(b(a,"ticker")or "").strip().upper())and str((c:=b(a,"cik"))or "").isdigit()]
 if isinstance(doc,dict):
  return[(int(c),s,str(a.get("title")or a.get("name")or "").strip(),str(a.get("exchange")or "").strip())for a in doc.values()if isinstance(a,dict)and(s:=str(a.get("ticker")or "").strip().upper())and str((c:=a.get("cik_str",a.get("cik")))or "").isdigit()]
 return[]
fact_revision_key=lambda row:(str(row.get("filed")or ""),json.dumps(row,sort_keys=True,separators=(",",":"),ensure_ascii=True))
fact_operand=lambda row,unit:{k:row[k]for k in("start","end","filed","val")}|{"unit":unit}
valid_filed_fact=lambda row:isinstance(row,dict)and isinstance(b:=row.get("end"),str)and isinstance(a:=row.get("filed"),str)and a>=b and parse_iso_day(b)is not None and parse_iso_day(a)is not None and finite_float(row.get("val"))is not None
def _b(rows):
 n=len(rows)
 if n<=1:return rows
 rows.sort(key=lambda r:str(r.get("filed")or ""));i=0
 while i<n-1:
  if(rows[i+1].get("filed")or "")==(a:=rows[i].get("filed")or ""):
   j=i+2
   while j<n and(rows[j].get("filed")or "")==a:j+=1
   rows[i:j],i=sorted(rows[i:j],key=fact_revision_key),j
  else:
   i+=1
 return rows
def latest_facts(rows,*,duration,conflicted_ends=None,sort_output=True):
 i,h,k,ff,f={},_DAY_CACHE,_cache_day,finite_float,_MISSING
 for j in rows:
  if not isinstance(j,dict)or not(isinstance(e:=j.get("end"),str)and isinstance(d:=j.get("filed"),str)and d>=e):
   continue
  if(k(e)if(de:=h.get(e,f))is f else de)is None or(k(d)if(df:=h.get(d,f))is f else df)is None or ff(j.get("val"))is None:
   continue
  if duration:
   if not isinstance(c:=j.get("start"),str)or(k(c)if(ds:=h.get(c,f))is f else ds)is None:
    continue
   m=(c,e)
  else:
   m=(e,)
  i.setdefault(m,[]).append(j)
 b=[]
 for g in i.values():
  if len(g)==1:
   b.append(g[0])
  else:
   l=max(r["filed"]for r in g);a=[r for r in g if r["filed"]==l];v0=a[0]["val"]
   if any(r["val"]!=v0 for r in a[1:]):
    if conflicted_ends is not None:conflicted_ends.add(a[0]["end"])
   else:
    b.append(a[0]if len(a)==1 else max(a,key=fact_revision_key))
 return _b(b)if sort_output else b
def near_period(series,end,days,tol=20):
 if not series:return None
 a=_day_ord(end)-days;b=min(((c,k)for k in series if(c:=abs(_day_ord(k)-a))<=tol),default=None,key=lambda x:x[0]);return series[b[1]]if b else None
def scan_unit_quarter_buckets(rows,unit):
 d,j,g,i,a,f={},{},{},[],set(),_day_ord
 for e in latest_facts(rows,duration=True,conflicted_ends=a,sort_output=False):
  c,b=e["end"],e["start"];h=f(c)-f(b)
  if 80<=h<=105:
   k=d.get(c)
   if k is None or(e["filed"],fact_revision_key(e))>(k["filed"],fact_revision_key(k)):
    d[c]={**e,"unit":unit}
  elif 170<=h<=195:
   j[(b,c)]=e
  elif 260<=h<=285:
   g[(b,c)]=e
  elif 350<=h<=385:
   i.append(e)
 return d,j,g,i,a
derive_q4_candidates=lambda series,annual,nine_month,conflicted_ends,unit:{a["end"]:d for o in(_day_ord,)for a in _b(list(annual))if(b:=[r for r in nine_month.values()if r["end"]not in conflicted_ends and abs(o(r["start"])-o(a["start"]))<=5 and 81<=o(a["end"])-o(r["end"])<=105])and a["end"]not in conflicted_ends and(a["end"]not in series or series[a["end"]].get("derived")=="annual_minus_9m")and valid_filed_fact(d:={**a,"val":a["val"]-(c:=b[0]if len(b)==1 else max(b,key=lambda r:(r["start"]==a["start"],fact_revision_key(r))))["val"],"unit":unit,"derived":"annual_minus_9m","start":date.fromordinal(o(c["end"])+1).isoformat(),"filed":max(a["filed"],c["filed"]),"operands":[fact_operand(a,unit),fact_operand(c,unit)]})}
derive_q1_candidates=lambda series,six_month,conflicted_ends,unit:{b:d for o in(_day_ord,)for a in _b(list(six_month.values()))if a["end"]not in conflicted_ends and(q2:=series.get(a["end"]))and not q2.get("derived")and 80<=o(q2["end"])-o(q2["start"])<=105 and 80<=(c:=o(q2["start"])-1)-o(a["start"])<=105 and(b:=date.fromordinal(c).isoformat())not in conflicted_ends and(b not in series or series[b].get("derived")=="6m_minus_q2")and valid_filed_fact(d:={**a,"start":a["start"],"end":b,"filed":max(a["filed"],q2["filed"]),"val":a["val"]-q2["val"],"unit":unit,"derived":"6m_minus_q2","operands":[fact_operand(a,unit),fact_operand(q2,unit)]})}
derive_q2_q3_candidates=lambda series,six_month,nine_month,conflicted_ends,unit:{a["end"]:g for o in(_day_ord,)for f,a,c in((k,y,sh)for k,h,sh in(("6m_minus_q1",six_month,list(series.values())),("9m_minus_6m",nine_month,list(six_month.values())))for y in _b(list(h.values())))if(e:=a["end"])not in conflicted_ends and(e not in series or series[e].get("derived"))and(d:=[r for r in c if not r.get("derived")and r["end"]not in conflicted_ends and abs(o(r["start"])-o(a["start"]))<=5 and 81<=o(e)-o(r["end"])<=105])and valid_filed_fact(g:={**a,"start":date.fromordinal(o((b:=max(d,key=lambda r:(r["start"]==a["start"],fact_revision_key(r))))["end"])+1).isoformat(),"val":a["val"]-b["val"],"unit":unit,"derived":f,"filed":max(a["filed"],b["filed"]),"operands":[fact_operand(a,unit),fact_operand(b,unit)]})}
ttm_sum=lambda series,upto=None,max_lag_days=None:sum(float(series[k]["val"])for k in c)if len(c:=sorted(e for e in series if upto is None or e<=upto)[-4:])==4 and(max_lag_days is None or upto is None or _day_ord(upto)-_day_ord(c[-1])<=max_lag_days)and all(65<=_day_ord(b)-_day_ord(a)<=125 for a,b in zip(c,c[1:]))else None
yoy_ratio=lambda cur,prior:(c/p-1.0)if(c:=finite_float(cur))is not None and(p:=finite_float(prior))is not None and p>0 else None
gross_margin_from=lambda rev,gross,cost=None:(gp/r)if(r:=finite_float(rev))is not None and r>0 and(gp:=g if(g:=finite_float(gross))is not None else((r-c)if(c:=finite_float(cost))is not None else None))is not None else None
REVENUE_TAGS=[("us-gaap","Revenues"),("us-gaap","RevenueFromContractWithCustomerExcludingAssessedTax"),("us-gaap","RevenueFromContractWithCustomerIncludingAssessedTax"),("us-gaap","SalesRevenueNet"),("ifrs-full","Revenue"),("ifrs-full","RevenueFromContractsWithCustomers"),*(("us-gaap",t)for t in("SalesRevenueGoodsNet","ElectricUtilityRevenue","RegulatedAndUnregulatedOperatingRevenue","RealEstateRevenueNet","OperatingLeaseLeaseIncome","RevenuesNetOfInterestExpense")),("ifrs-full","RevenueFromSaleOfGoods")]
GROSS_TAGS,COST_TAGS,RPO_TAGS,SHARES_TAGS,DILUTED_SHARES_TAG=[("us-gaap","GrossProfit"),("ifrs-full","GrossProfit")],[("us-gaap","CostOfRevenue"),("us-gaap","CostOfGoodsAndServicesSold"),("ifrs-full","CostOfSales")],[("us-gaap","RevenueRemainingPerformanceObligation")],[("dei","EntityCommonStockSharesOutstanding")],("us-gaap","WeightedAverageNumberOfDilutedSharesOutstanding")
ACQUIREE_TAG,ACQ_SPEND_TAGS=("us-gaap","BusinessCombinationRevenueOfAcquireeSinceAcquisitionDateActual"),(("us-gaap","PaymentsToAcquireBusinessesNetOfCashAcquired"),("us-gaap","BusinessCombinationConsiderationTransferred1"))
NI_TAGS,OI_TAGS,CFO_TAGS,CAPEX_TAGS=[("us-gaap","NetIncomeLoss"),("ifrs-full","ProfitLoss")],[("us-gaap","OperatingIncomeLoss"),("ifrs-full","ProfitLossFromOperatingActivities")],[("us-gaap","NetCashProvidedByUsedInOperatingActivities"),("ifrs-full","CashFlowsFromUsedInOperatingActivities")],[("us-gaap","PaymentsToAcquirePropertyPlantAndEquipment"),("ifrs-full","PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities")]
CASH_TAGS,AR_TAGS,INV_TAGS=[("us-gaap","CashAndCashEquivalentsAtCarryingValue"),("us-gaap","CashCashEquivalentsAndShortTermInvestments"),("ifrs-full","CashAndCashEquivalents")],[("us-gaap","AccountsReceivableNetCurrent"),("ifrs-full","TradeAndOtherCurrentReceivables")],[("us-gaap","InventoryNet"),("ifrs-full","Inventories")]
IE_TAGS,STD_TAGS,LTD_TAGS,LTD_TOTAL_TAGS=[("us-gaap","InterestExpense"),("us-gaap","InterestExpenseNonoperating"),("us-gaap","InterestExpenseDebt"),("ifrs-full","InterestExpense"),("ifrs-full","FinanceCosts")],[("us-gaap","DebtCurrent"),("us-gaap","LongTermDebtCurrent"),("us-gaap","ShortTermBorrowings"),("ifrs-full","CurrentBorrowingsAndCurrentPortionOfNoncurrentBorrowings"),("ifrs-full","ShorttermBorrowings")],[("us-gaap","LongTermDebtNoncurrent"),("ifrs-full","LongtermBorrowings"),*(("us-gaap",t)for t in("ConvertibleDebtNoncurrent","ConvertibleNotesPayable","ConvertibleDebt","SeniorNotes","NotesPayable"))],[("us-gaap","LongTermDebt")]
ltd_resolve=lambda noncurrent,total,std:noncurrent if noncurrent is not None else None if total is None else max(0.0,total-(std or 0.0))
STI_TAGS,RCF_TAGS,GW_TAGS,TA_TAGS=[("us-gaap","ShortTermInvestments"),("us-gaap","MarketableSecuritiesCurrent"),("us-gaap","AvailableForSaleSecuritiesDebtSecuritiesCurrent")],[("us-gaap","LineOfCreditFacilityRemainingBorrowingCapacity")],[("us-gaap","Goodwill"),("ifrs-full","Goodwill")],[("us-gaap","Assets"),("ifrs-full","Assets")]
SBC_TAGS,AMORT_TAGS=[("us-gaap","ShareBasedCompensation"),("us-gaap","AllocatedShareBasedCompensationExpense"),("ifrs-full","AdjustmentsForSharebasedPayments")],[("us-gaap","AmortizationOfIntangibleAssets"),("us-gaap","AdjustmentForAmortization"),("us-gaap","AmortizationOfAcquiredIntangibleAssets"),("ifrs-full","AmortisationIntangibleAssets")]
DA_TAGS=[("us-gaap","DepreciationDepletionAndAmortization"),("us-gaap","DepreciationAndAmortization"),("us-gaap","DepreciationAmortizationAndAccretionNet"),("ifrs-full","DepreciationAndAmortisationExpense"),*AMORT_TAGS]
DR_TAGS,EQ_TAGS,INTANG_TAGS=[("us-gaap","ContractWithCustomerLiability"),("us-gaap","ContractWithCustomerLiabilityCurrent"),("us-gaap","DeferredRevenue"),("us-gaap","DeferredRevenueCurrent"),("ifrs-full","ContractLiabilities")],[("us-gaap","StockholdersEquity"),("ifrs-full","EquityAttributableToOwnersOfParent"),("ifrs-full","Equity")],[("us-gaap","IntangibleAssetsNetExcludingGoodwill"),("us-gaap","FiniteLivedIntangibleAssetsNet"),("ifrs-full","IntangibleAssetsOtherThanGoodwill")]
_ug=lambda*ts:[("us-gaap",t)for t in ts]
DR_SPLIT=[_ug("ContractWithCustomerLiability"+s,"DeferredRevenue"+s)for s in("Current","Noncurrent")]+[_ug(t)for t in("CustomerDepositsCurrent","CustomerAdvancesCurrent","CustomerDepositsNoncurrent")]
NI_DISC_TAGS,NI_CONT_TAGS,CFO_DISC_TAGS,FV_GAIN_TAGS,SPLIT_TAGS=_ug("IncomeLossFromDiscontinuedOperationsNetOfTaxAttributableToReportingEntity","IncomeLossFromDiscontinuedOperationsNetOfTax"),_ug("IncomeLossFromContinuingOperations"),_ug("CashProvidedByUsedInOperatingActivitiesDiscontinuedOperations"),_ug("EquitySecuritiesFvNiUnrealizedGainLoss"),_ug("WeightedAverageNumberOfSharesOutstandingBasic","CommonStockSharesOutstanding","StockholdersEquityNoteStockSplitConversionRatio1")
FL_TAGS=[("us-gaap","FinanceLeasePrincipalPayments"),("ifrs-full","PaymentsOfLeaseLiabilitiesClassifiedAsFinancingActivities")]
QUALITY_TAGS=tuple(REVENUE_TAGS+GROSS_TAGS+NI_TAGS+[ACQUIREE_TAG,*ACQ_SPEND_TAGS]+OI_TAGS+CFO_TAGS+CAPEX_TAGS+CASH_TAGS+AR_TAGS+INV_TAGS+IE_TAGS+STD_TAGS+LTD_TAGS+LTD_TOTAL_TAGS+STI_TAGS+RCF_TAGS+GW_TAGS+TA_TAGS+SBC_TAGS+DA_TAGS+DR_TAGS+EQ_TAGS+INTANG_TAGS+sum(DR_SPLIT,[])+NI_DISC_TAGS+NI_CONT_TAGS+CFO_DISC_TAGS+FV_GAIN_TAGS+RPO_TAGS+FL_TAGS)
PIT_CONCEPTS=frozenset([("us-gaap",t)for t in "Revenues RevenueFromContractWithCustomerExcludingAssessedTax RevenueFromContractWithCustomerIncludingAssessedTax SalesRevenueNet SalesRevenueGoodsNet GrossProfit CostOfRevenue CostOfGoodsAndServicesSold ResearchAndDevelopmentExpense ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost RevenueRemainingPerformanceObligation WeightedAverageNumberOfDilutedSharesOutstanding BusinessCombinationRevenueOfAcquireeSinceAcquisitionDateActual PaymentsToAcquireBusinessesNetOfCashAcquired BusinessCombinationConsiderationTransferred1 ContractWithCustomerLiability ContractWithCustomerLiabilityCurrent ContractWithCustomerLiabilityNoncurrent DeferredRevenue DeferredRevenueCurrent DeferredRevenueNoncurrent CustomerDepositsCurrent CustomerDepositsNoncurrent InventoryNet AccountsReceivableNetCurrent Liabilities Assets StockholdersEquity StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest NetIncomeLoss ProfitLoss NetCashProvidedByUsedInOperatingActivities PaymentsToAcquirePropertyPlantAndEquipment PaymentsToAcquireProductiveAssets PaymentsForCapitalImprovements PaymentsToAcquireOtherPropertyPlantAndEquipment OperatingIncomeLoss DepreciationDepletionAndAmortization DepreciationAndAmortization DepreciationAmortizationAndAccretionNet IncomeTaxExpenseBenefit IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest CashAndCashEquivalentsAtCarryingValue CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents ShortTermInvestments MarketableSecuritiesCurrent CashCashEquivalentsAndShortTermInvestments Goodwill ShareBasedCompensation AllocatedShareBasedCompensationExpense InterestExpense InterestExpenseNonoperating InterestExpenseDebt LineOfCreditFacilityRemainingBorrowingCapacity LongTermDebt LongTermDebtNoncurrent LongTermDebtCurrent DebtCurrent ShortTermBorrowings ConvertibleNotesPayable ConvertibleDebt ConvertibleDebtNoncurrent SeniorNotes NotesPayable AvailableForSaleSecuritiesDebtSecuritiesCurrent AmortizationOfIntangibleAssets AdjustmentForAmortization AmortizationOfAcquiredIntangibleAssets IntangibleAssetsNetExcludingGoodwill FiniteLivedIntangibleAssetsNet ElectricUtilityRevenue RegulatedAndUnregulatedOperatingRevenue RealEstateRevenueNet OperatingLeaseLeaseIncome RevenuesNetOfInterestExpense PaymentsForRepurchaseOfCommonStock PaymentsOfDividends PaymentsOfDividendsCommonStock".split()]+[("dei","EntityCommonStockSharesOutstanding"),("dei","EntityPublicFloat")]+[("ifrs-full",t)for t in "Revenue RevenueFromContractsWithCustomers GrossProfit CostOfSales Assets Liabilities Equity EquityAttributableToOwnersOfParent ProfitLoss ProfitLossBeforeTax ProfitLossAttributableToOwnersOfParent ProfitLossFromOperatingActivities CashFlowsFromUsedInOperatingActivities CashFlowsFromUsedInOperatingActivitiesContinuingOperations PurchaseOfPropertyPlantAndEquipment PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities IssuedCapital WeightedAverageShares DepreciationAndAmortisationExpense CashAndCashEquivalents Borrowings NoncurrentPortionOfNoncurrentBondsIssued NoncurrentPortionOfNoncurrentLoansReceived NoncurrentPortionOfNoncurrentNotesAndDebenturesIssued IncomeTaxExpenseContinuingOperations ContractLiabilities CurrentTradeReceivables TradeAndOtherCurrentReceivables Inventories CurrentBorrowingsAndCurrentPortionOfNoncurrentBorrowings ShorttermBorrowings LongtermBorrowings FinanceCosts InterestExpense Goodwill ExpenseFromSharebasedPaymentTransactionsWithEmployees AdjustmentsForSharebasedPayments AmortisationIntangibleAssets IntangibleAssetsOtherThanGoodwill RevenueFromSaleOfGoods PaymentsToAcquireOrRedeemEntitysShares DividendsPaidClassifiedAsFinancingActivities".split()]+list(QUALITY_TAGS)+SPLIT_TAGS)
SCHEMA,METHOD,GROWTH_FLOOR,GROWTH_CAP,YOY_FAULT,MAX_ANCHOR_DAYS,QUARTERS,QUARTER_GAP_DAYS,Q4_NEIGHBOUR_BOUNDS="revenue-trend-v1","TREND_YOY_V1",-0.5,1.0,3.0,200,4,(76,106),(0.5,2.0)
CURRENCY,SHA256_RE,BASIS_KEYS,FACT_KEYS,_num=re.compile(r"^[A-Z]{3}$"),re.compile(r"^[0-9a-f]{64}$"),frozenset(("quarter_end","yoy","yoy_prev","revenue_quarters","operands","source_sha256")),frozenset(("start","end","filed","val","unit")),finite_float
_day=lambda value:d if(d:=parse_iso_day(value))is not None and 1990<=d.year<=2100 else None
def window_end(anchor,months):
 s=anchor+timedelta(days=1);a=s.month-1+months;y,m=s.year+a//12,a%12+1;return date(y,m,min(s.day,calendar.monthrange(y,m)[1]))-timedelta(days=1)
def quarters_of(series,latest_end):
 g=lambda v:v if isinstance(v,str)else getattr(v,"isoformat",lambda:None)();d={t[:10]:h for k,v in series.items()if isinstance(t:=g(k),str)and _day(t[:10])is not None and(h:=_num(v))is not None};c=t[:10]if isinstance(t:=g(latest_end),str)else None
 if _day(c)is None or c not in d:return None
 f=sorted(e for e in d if e<=c)[-QUARTERS:]
 if len(f)!=QUARTERS or f[-1]!=c or any(not QUARTER_GAP_DAYS[0]<=(_day(b)-_day(a)).days<=QUARTER_GAP_DAYS[1]for a,b in zip(f,f[1:])):
  return None
 return[{"end":e,"revenue":d[e]}for e in f]
_middle=lambda values:(lambda s,n:s[(n-1)//2]if n%2 else(s[n//2-1]+s[n//2])/2)(sorted(values),len(values))
def _e(raw,anchor,*,exact_keys):
 if not isinstance(raw,list)or len(raw)!=QUARTERS or any(not isinstance(a,Mapping)or(exact_keys and set(a.keys())!={"end","revenue"})or _day(a.get("end"))is None or(f:=_num(a.get("revenue")))is None or f<=0 for a in raw):
  return None
 c=[{"end":e["end"],"revenue":_num(e["revenue"])}for e in raw];d=[_day(q["end"])for q in c];return c if d[-1]==anchor and all(QUARTER_GAP_DAYS[0]<=(b-a).days<=QUARTER_GAP_DAYS[1]for a,b in zip(d,d[1:]))else None
def validate_basis(basis,report_day=None):
 if not isinstance(basis,Mapping)or set(basis.keys())!=BASIS_KEYS or(w:=_day(l:=basis.get("quarter_end")))is None or not isinstance(o:=basis.get("source_sha256"),str)or not SHA256_RE.fullmatch(o):
  return None
 g,e=basis.get("yoy"),basis.get("yoy_prev");z,i=(None if g is None else _num(g)),(None if e is None else _num(e))
 if(g is not None and z is None)or(e is not None and i is None)or(c:=_e(basis.get("revenue_quarters"),w,exact_keys=True))is None or not isinstance(m:=basis.get("operands"),list)or len(m)!=QUARTERS:
  return None
 b,j=None,[]
 for v,(q,h)in enumerate(zip(c,m)):
  if not isinstance(h,list)or not 1<=len(h)<=4:return None
  a=[]
  for f in h:
   if not isinstance(f,Mapping)or set(f.keys())!=FACT_KEYS:return None
   fs,fe,ff,fv,fu=_day(f.get("start")),_day(f.get("end")),_day(f.get("filed")),_num(f.get("val")),f.get("unit")
   if None in(fs,fe,ff,fv)or fs>fe or ff<fe or(report_day is not None and ff>report_day)or not isinstance(fu,str)or not CURRENCY.fullmatch(fu)or(b is not None and fu!=b):
    return None
   b=fu;a.append({"start":f["start"],"end":f["end"],"filed":f["filed"],"val":fv,"unit":fu})
  if len(a)==1:
   if a[0]["end"]!=q["end"]or not 80<=(_day(a[0]["end"])-_day(a[0]["start"])).days<=105 or not math.isclose(a[0]["val"],q["revenue"],rel_tol=1e-9,abs_tol=1e-6):
    return None
  elif len(a)>2:
   if(ab:=derive_ytd_gap_candidates({op["end"]:op for op in a[1:]},{},{},[a[0]],(),b).get(q["end"]))is None or not math.isclose(ab["val"],q["revenue"],rel_tol=1e-9,abs_tol=1e-6):
    return None
  else:
   k,n=a;s0,s1=(_day(k["end"])-_day(k["start"])).days,(_day(n["end"])-_day(n["start"])).days;y=k["start"]==n["start"]and k["end"]==q["end"]and 81<=(_day(k["end"])-_day(n["end"])).days<=105;x=y and 350<=s0<=385 and 260<=s1<=285;r=y and((170<=s0<=195 and 80<=s1<=105)or(260<=s0<=285 and 170<=s1<=195));p=(_day(n["start"])-timedelta(days=1)).isoformat()if n["start"]>k["start"]else None;u=p==q["end"]and k["end"]==n["end"]and 170<=s0<=195 and 80<=s1<=105 and 80<=(_day(p)-_day(k["start"])).days<=105;d=k["val"]-n["val"]
   if not(x or u or r)or not math.isfinite(d)or d<=0 or not math.isclose(d,q["revenue"],rel_tol=1e-9,abs_tol=1e-6):
    return None
   if(v>0 or u or r)and(aa:=([c[v-1]["revenue"]]if v>0 else[])+([c[v+1]["revenue"]]if v+1<QUARTERS else[]))and all(not Q4_NEIGHBOUR_BOUNDS[0]*nb<=d<=Q4_NEIGHBOUR_BOUNDS[1]*nb for nb in aa):
    return None
  j.append(a)
 return{"quarter_end":l,"yoy":z,"yoy_prev":i,"revenue_quarters":c,"operands":j,"source_sha256":o}if b else None
basis_currency=lambda basis:u if isinstance(a:=(basis.get("operands")if isinstance(basis,Mapping)else None),list)and a and isinstance(a[0],list)and a[0]and isinstance(a[0][0],Mapping)and isinstance((u:=a[0][0].get("unit")),str)and CURRENCY.fullmatch(u)else None
def build(fund,report_day,basis=None):
 if not isinstance(fund,Mapping):return None
 i=basis if basis is not None else fund.get("revenue_trend_basis")
 if i is not None:
  if(j:=validate_basis(i,report_day))is None:return None
  ab,e,d,f=j["revenue_quarters"],basis_currency(j),j["quarter_end"],(("latest",j["yoy"]),("previous",j["yoy_prev"]))
 else:
  ab,e,d,f=fund.get("revenue_quarters"),fund.get("revenue_unit"),fund.get("quarter_end"),(("latest",fund.get("revenue_yoy")),("previous",fund.get("revenue_yoy_prev")))
 if(g:=_day(d))is None or not isinstance(e,str)or not CURRENCY.fullmatch(e)or(k:=_e(ab,g,exact_keys=False))is None or not 0<=(report_day-g).days<=MAX_ANCHOR_DAYS:
  return None
 h,c=fund.get("source"),fund.get("source_url")
 if not isinstance(h,str)or not h or len(h)>80 or not isinstance(c,str)or not c.startswith("https://")or len(c)>400:
  return None
 n=[{"label":ac,"value":r}for ac,z in f if(r:=_num(z))is not None]
 a=l=o=b=None
 u="B"
 if not n:
  b="NO_ALIGNED_YOY"
 elif abs(a:=_middle([r["value"]for r in n]))>YOY_FAULT:
  b="YOY_OUT_OF_RANGE"
 else:
  u,l="A",min(GROWTH_CAP,max(GROWTH_FLOOR,a));o="UPPER"if a>GROWTH_CAP else "LOWER"if a<GROWTH_FLOOR else None
 m=[q["revenue"]for q in k];x=[r*(1+l)if u=="A"else m[3]for r in m];p,a6,aa=sum(m),x[0]+x[1],sum(x);y=m[2]+m[3]+a6
 if not all(math.isfinite(v)and v>0 for v in(*x,p,a6,aa,y)):return None
 w=g+timedelta(days=1);return{"schema":SCHEMA,"method":METHOD,"currency":e,"anchor":d,"tier":u,"quarters":k,"rates":n,"growth_raw":a,"growth":l,"capped":o,"tier_b_reason":b,"baseline":p,"m6":{"start":w.isoformat(),"end":window_end(g,6).isoformat(),"amount":a6,"change":y/p-1},"m12":{"start":w.isoformat(),"end":window_end(g,12).isoformat(),"amount":aa,"change":aa/p-1},"source":h,"source_url":c}
POOL_REL,LAYERS_REL=Path("data")/"cache"/"active_pool.json",Path("config")/"bottleneck-layers-v3.json"
_rj=lambda path,default=None:try_do(lambda:json.loads(Path(path).read_text(encoding="utf-8")),lambda:default,(OSError,ValueError))
load=lambda root:a if isinstance(a:=_rj(Path(root)/POOL_REL),dict)and isinstance(a.get("members"),list)and a["members"]else None
_j=lambda root,layers_path=None:_rj(layers_path or Path(root)/LAYERS_REL,{"layers":[]})
symbols=lambda root,layers_path=None:list(dict.fromkeys(str(c["symbol"]).strip().upper()for b in _j(root,layers_path).get("layers",[])for c in b.get("capturers",[])))if(a:=load(root))is None else[str(m["symbol"]).upper()for m in sorted(a["members"],key=lambda m:m["rank"])]
layers_doc=lambda root,layers_path=None:apply_pool(root,_j(root,layers_path))
def apply_pool(root,static):
 if(j:=load(root))is None:return static
 h={str(c["symbol"]).upper():(g,c)for g in static.get("layers",[])for c in g.get("capturers",[])};e,a={},sorted(j["members"],key=lambda m:m["rank"]);d={str(m["symbol"]).upper()for m in a}
 for n in j.get("sec_core_reserve")or():
  f=str(n.get("symbol")or "").upper()
  if f and f not in d and len(a)<60:
   a.append(n);d.add(f)
 for b in a:
  l=str(b["symbol"]).upper()
  if l in h:
   g,o=h[l];i=g["id"];e.setdefault(i,{**{k:v for k,v in g.items()if k!="capturers"},"name_zh":b.get("industry")or g.get("name_zh")or "其他細分產業","chain_rank":1,"capturers":[]})["capturers"].append(o)
  else:
   i=f"sic-{b.get('sic') or 'other'}";e.setdefault(i,{"id":i,"name_zh":b.get("industry")or "其他細分產業","chain":"pool","chain_rank":1,"leopold_constraint":"","leopold_constraint_zh":"","filing_terms":[],"capturers":[]})["capturers"].append({"symbol":l,"role":"dynamic pool member","role_zh":"動態觀察池成員","source_url":None,"source_date":None})
 return{**{k:v for k,v in static.items()if k!="layers"},"layers":list(e.values())}
def evicted(root,today):
 a=load(root);d,c=int((a or{}).get("evicted_keep_days")or 14),{}
 for b in(a or{}).get("evicted",[]):
  with suppress(KeyError,ValueError,TypeError):
   if today-date.fromisoformat(b["evicted_on"])<=timedelta(days=d):
    c[str(b["symbol"]).upper()]=b
 return c
tw_symbols=lambda root:[]if(a:=load(root))is None else list(dict.fromkeys(s for s in[str(m["symbol"]).upper()for m in a["members"]]+[str(s).upper()for s in a.get("waiting_tw",[])]if s.endswith((".TW",".TWO"))))
global_symbols=lambda root:[s for s in symbols(root)if "."in s]if(pool:=load(root))is None else list(dict.fromkeys(s for s in[str(m["symbol"]).upper()for m in sorted(pool["members"],key=lambda m:m["rank"])]+[str(r.get("symbol")).upper()for r in pool.get("discovery_radar")or()if isinstance(r,dict)]+[str(s).upper()for s in pool.get("waiting_global",[])]+[str(s).upper()for s in pool.get("waiting_tw",[])]if "."in s))
@functools.cache
def _markets():
 b,a={m["suffix"]:m for m in read_json(Path(__file__).resolve().parents[1]/"config"/"markets-v1.json")["markets"]},{}
 for m in b.values():
  for v in m["venues"]:
   if a.setdefault(v,m["canonical_suffix"])!=m["canonical_suffix"]:raise ValueError(f"MARKETS_DUPLICATE_VENUE:{v}")
 return b
_f=lambda m:{**m,"venues":list(m["venues"])}
def markets_registry():return{k:_f(m)for k,m in _markets().items()}
_g=frozenset("ABCUWRK")
def market_record(symbol):
 b,up=_markets(),str(symbol).strip().upper();a=""if "."not in up else ".SS"if(s:="."+up.rsplit(".",1)[1])==".SH"else s;m=b.get(a)or(b[""]if len(a)==2 and a[1]in _g else None);return None if m is None else _f(m)
def derive_ytd_gap_candidates(series,six_m,nine_m,annual,conflicted,unit):
 m,o={},_day_ord
 for g in sorted([*six_m.values(),*nine_m.values(),*annual],key=lambda r:(r["filed"],r["end"])):
  lo,hi=o(g["start"]),o(g["end"]);c=sorted((q for q in series.values()if not q.get("derived")and o(q["start"])>=lo-5 and o(q["end"])<=hi+5),key=lambda q:q["start"]);h=list(zip([lo]+[o(q["end"])+1 for q in c],[o(q["start"])for q in c]+[hi+1]));f=[(a,b-1)for a,b in h if b-a>5]
  if g["end"]in conflicted or any(q["end"]in conflicted for q in c)or any(b-a<-5 for a,b in h)or len(c)!=round((hi-lo)/91.3)-1 or len(f)!=1 or not 80<=f[0][1]-f[0][0]<=119:
   continue
  i,e=(date.fromordinal(d).isoformat()for d in f[0]);j=g["val"]-sum(q["val"]for q in c);p=[r["val"]for k,r in series.items()if 65<=abs(o(k)-f[0][1])<=125 and r["val"]>0]
  if j<=0 or e in conflicted or e in series or any(not 0.5*nb<=j<=2*nb for nb in p):
   continue
  n=[g,*c];l={**g,"start":i,"end":e,"val":j,"unit":unit,"derived":"ytd_minus_quarters","filed":max(op["filed"]for op in n),"operands":[fact_operand(op,unit)for op in n]}
  if valid_filed_fact(l):
   m[e]=l
 return m
def ltm_from_ytd(pit,tag_name,series,*,signed=False):
 if not series or not tag_name or ":"not in tag_name:return None
 c,o=max(series),_day_ord;n,p=tag_name.split(":",1);j=series[c].get("unit");l=pit.get("facts",{}).get(n,{}).get(p,{}).get("units",{}).get(j)
 if not l:return None
 _,m,f,h,b=scan_unit_quarter_buckets(l,j);i=sorted((r for r in[*m.values(),*f.values()]if r["end"]not in b),key=lambda r:(r["filed"],r["end"]),reverse=True);g=series[c].get("val")or 0
 for fy in reversed(_b(h)):
  if not valid_filed_fact(fy)or fy["end"]in b:continue
  if fy["end"]==c:return fy["val"]if signed or fy["val"]>0 else None
  for d in i:
   for a in i:
    if d["end"]==c and valid_filed_fact(d)and valid_filed_fact(a)and abs(o(d["start"])-o(fy["end"])-1)<=5 and abs(o(a["start"])-o(fy["start"]))<=5 and abs(o(a["end"])-o(a["start"])-o(d["end"])+o(d["start"]))<=10:
     v=fy["val"]+d["val"]-a["val"]
     if signed:return v
     k,e=fy["val"]-a["val"],round((o(d["end"])-o(d["start"]))/91.3);ok=d["val"]>0 and a["val"]>0 and d["val"]>=max(g,0)and k>0 and 1<=e<=3 and 0.25<=(k/(4-e))/(d["val"]/e)<=4.0;return v if ok and v>0 else None
 return None

# A15-13: deep reports older than 7 d are not shown
deep_reports=lambda d,days=7:r if isinstance(d,dict)and isinstance(r:=d.get('reports'),dict)and(p:=parse_utc_iso(str(d.get('generated_at')or'')))is not None and timedelta(0)<=datetime.now(timezone.utc)-p<=timedelta(days=days)else{}
utc_stamp=lambda:datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
# A15: pool older than 8 h is flagged stale
pool_stale=lambda doc,now,h=8:None if isinstance(doc,dict)and(p:=parse_utc_iso(str(doc.get('generated_at')or'')))is not None and timedelta(0)<=now-p<=timedelta(hours=h)else str((d:=doc if isinstance(doc,dict)else{}).get('generated_at')or d.get('asof')or f'{now:%Y-%m-%d}')[:16] # stamp keys the owner alert
