import sys as _sys_p,pathlib as _pl_p;_sd_p=str(_pl_p.Path(__file__).resolve().parent);_sd_p in _sys_p.path or _sys_p.path.insert(0,_sd_p);import csv,hashlib,html,http.cookiejar,io,ipaddress,json,posixpath,re,time,urllib.request;from concurrent.futures import ThreadPoolExecutor;from datetime import date,datetime,timedelta,timezone;from pathlib import Path;from urllib.error import HTTPError;from urllib.parse import quote,unquote,urlsplit;from core_primitives import NoRedirectHandler,atomic_write_bytes,check_https_url,finite_float,open_nasdaq,read_bounded_stream,req,sec_identity_headers,try_call;ROOT=Path(__file__).resolve().parents[1];_aq,_ar=(re.fullmatch,timezone.utc);CFG=json.loads((ROOT/'config/global-free-sources-v1.json').read_text('utf-8'));SRC=CFG['sources'];_g=CFG['taiwan_fields'];ALLOWED=frozenset(CFG['allowed_hosts']);_q=[f for role in _g.values()for f in role if f[0]!='_']
for _m in SRC.values():'ids_file'in _m and _m['ids'].update({k+_m['ids_file_suffix']:v for k,v in json.loads((ROOT/_m['ids_file']).read_text('utf-8'))['single_stock_options'].items()})
ROUTES={sfx:src for src,m in SRC.items()for sfx in m.get('suffixes',[])};_a=ROOT/CFG['default_cache_dir'];_HEADERS={'User-Agent':'InvestorIntelligence/12.0.0 (+public-research)','Accept':'application/json,*/*'};_w='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36';_OPENER=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),NoRedirectHandler())
def _assert_allowed_host(url):a=(urlsplit(str(url)).hostname or '').lower();req(not(a=='localhost'or try_call(lambda:ipaddress.ip_address(a),None,ValueError)is not None),'URL_REFUSED:'+a);return check_https_url(url,allowed_hosts=ALLOWED).hostname
def _http_get(url):
 with((c:=({'User-Agent':CFG['user_agents'][a]}if(a:=_assert_allowed_host(url))in CFG['user_agents']else sec_identity_headers()if a=='www.sec.gov'else{'User-Agent':_w}if a.endswith('.yahoo.com')else{})),open_nasdaq if a=='api.nasdaq.com'else _OPENER.open)[-1](urllib.request.Request(url,headers={**_HEADERS,**c}),timeout=90)as b:return read_bounded_stream(b,16000000)
def _i(src,fetch,cache_dir=None,key='chain',**fmt):
 b=SRC[src]['urls'][key].format(**fmt);_assert_allowed_host(b);a=cache_dir and Path(cache_dir)/(hashlib.sha256(b.encode()).hexdigest()[:32]+'.bin')
 if a and a.is_file()and(time.time()-a.stat().st_mtime<SRC[src]['ttl_seconds']):return a.read_bytes()
 c=fetch(b);a and atomic_write_bytes(a,c);return c
def _F(d,a):
 with ThreadPoolExecutor(8)as c:return[f.exception()or f.result()for f in[c.submit(d,b)for b in a]]
_b=lambda a:finite_float(a.replace(',','').strip()if isinstance(a,str)else a,allow_str=True);_day=lambda val,fmt=None:val and(datetime.strptime(val,fmt)if fmt else datetime.fromtimestamp(val,_ar)).date().isoformat()
def _rows(raw):a=json.loads(raw.decode('utf-8-sig'));return[dict(zip(a['fields'],r))for r in a.get('data')or[]]if isinstance(a,dict)else a
def fetch_taiwan_full_market(cache_dir=_a,fetch_fn=None):
 i=[(s,d)for s in('twse','tpex')for d in SRC[s]['urls']];c=list(zip(i,_F(lambda j:_rows(_i(j[0],fetch_fn or _http_get,cache_dir,j[1])),i)));e=[j for j,f in c if isinstance(f,Exception)];l={}
 for(g,d),f in c:
  for o in[]if(g,d)in e else f:(p:=next((str(o[k]).strip()for k in CFG['taiwan_code_keys']if o.get(k)),''))and((t:={'source_id':g,'roles':[],'failed_roles':[r for s,r in e if s==g]}),(b:=l.setdefault(p+SRC[g]['suffix'],{**dict.fromkeys(_q),'source_meta':t})),b['source_meta']['roles'].append(d),[((m:=next((v for x in q for k,v in o.items()if str(k).strip().startswith(x)),None)),(h:=(str(m).strip()or None if m is not None and 'name'in a else _b(m))),b.__setitem__(a,h)if h is not None else None)for a,q in _g[d].items()])
 [((n:=b.pop('_rev',None)),(u:=b.pop('_name',None)),b.__setitem__('name_zh',b['name_zh']or u),[b.__setitem__(a,round(100*h/n,2))if(h:=b.pop(w,None))is not None and b[a]is None and n and(n>0)else None for a,w in(('gm_pct','_gp'),('om_pct','_op'),('nm_pct','_ni'))])for b in l.values()];return l
def _s(d,c,f,a=None,b=1):e,k,p,v,o,i=(d.get(x)for x in c.split());k=_b(k);p=_b(p);i=_b(i);return dict(expiry=str(a or e),strike=k,type=f,price=p if p and p>0 else None,volume=_b(v),oi=_b(o),iv=i/b if i and i>0 else None)if(a or e)and k is not None and(f in('C','P'))else None
def _C(e,d):a,b=([c[d]for c in e if c['type']==t and c[d]is not None]for t in 'CP');return round(sum(a)/sum(b),4)if a and sum(b)>0 else None
def _B(g,o,b=(),a=None,e=None,d=None):
 m=SRC[o];h=[c for c in b if c];a=_b(a);i=sorted({c['expiry']for c in h});n=dict(ok=bool(h)and(not d),symbol=g,market=m['market'],exchange=m['exchange'],source_id=o,currency=e or m.get('currency'),delay_label=m['delay_label'],license=m['license'],expirations=i,atm_iv=None,call_put_oi_ratio=_C(h,'oi'),call_put_vol_ratio=_C(h,'volume'),implied_move_pct=None,spot=a,contracts=h,reason = d or(None if h else 'NO_CONTRACTS'))
 if h and a and(a>0):
  j=[c for c in h if c['expiry']==i[0]];k=min((c['strike']for c in j),key=lambda x:abs(x-a));f={c['type']:c for c in j if c['strike']==k};l=[c['iv']for c in f.values()if c['iv']];n['atm_iv']=round(sum(l)/len(l),4)if l else None
  if all((f.get(t)and f[t]['price']for t in 'CP')):n['implied_move_pct']=round(100*(f['C']['price']+f['P']['price'])/a,2)
 return n
def _l(b,a):c={'買權':'C','賣權':'P'};return([_s(r,'ContractMonth(Week) StrikePrice Close Volume OpenInterest -',c.get(r.get('CallPut')))for r in _rows(b)if r.get('Contract')==a and r.get('TradingSession')=='一般'],None)
def _y(b,_=None):a=[g for c in json.loads(b)['data']['expiryGroups']['items']for g in c.get('exerciseGroups')or[]];return([_s(s,'dateExpiry priceExercise priceLast volume openInterest -',str(s.get('chainType'))[:1])for g in a for s in(g.get('call'),g.get('put'))if s],None)
_E=re.compile('^(\\d\\d[A-Z]{3}\\d\\d) +([\\d.]+) +([CP])(?: +\\S+){3} +([\\d.]+) +\\S+ +([\\d.]+) +(\\d+) +(\\d+)',re.M)
def _v(b,cls):m=re.search(f'^CLASS {re.escape(cls)} - .*?HK\\$ *([\\d.,]+)(.*?)(?=^CLASS |\\Z)',b.decode('latin-1'),re.S|re.M);a=[dict(zip('e k cp p iv v o'.split(),t))for t in _E.findall(m[2])]if m else[];return([_s(r,'- k p v o iv',r['cp'],_day(r['e'],'%d%b%y'),100)for r in a],m and m[1])
def _z(c,_=None):a=[json.loads(html.unescape(b))for b in re.findall("data-row='([^']+)'",c.decode('utf-8','replace'))];return([_s(s,'expiry_date strike_price last_price volume open_interest volatility',d,b=100)for r in a for d,s in(('C',r.get('call')),('P',r.get('put')))if s],None)
def _k(c,_=None):
 b=[]
 for r in json.loads(c)['data']['instrumentListing']['rows']:
  m=_aq('[A-Z0-9]{1,12} \\d\\d[A-Z]{3}\\d\\d (\\d+(?:\\.\\d+)?)([CP])',str(r.get('fullName','')).strip())
  if m and str(r.get('assetClass')).upper()=='OPTIONS':a=str(r.get('lastPrice')or r.get('lastSalePrice')or '').replace(',','.');b.append(_s({**r,'_k':m[1],'_p':a},'expirationDate _k _p volume openInterest -',m[2]))
 return(b,None)
def _p(g,_=None):e=json.loads(g)['optionChain']['result'][0];a=[(f,c)for b in e.get('options')or[]for f,k in(('C','calls'),('P','puts'))for c in b.get(k)or[]];d='- strike lastPrice volume openInterest impliedVolatility';return([_s(c,d,f,_day(c.get('expiration')))for f,c in a],(e.get('quote')or{}).get('regularMarketPrice'))
def _e(e,_=None):b=json.loads(e)['data'];a=None;d=[x for r in b['table']['rows']if not(r.get('expirygroup')and[(a:=_day(r['expirygroup'],'%B %d, %Y'))])for x in[_s(r,f'- strike {p}Last {p}Volume {p}Openinterest -',p[0].upper(),a)for p in('c_','p_')]];c=re.search('\\$([\\d,.]+)',str(b.get('lastTrade')or ''));return(d,c and c[1])
_D=dict(taifex_options=_l,asx_options=_y,hkex_options=_v,tmx_options=_z,nordic_options=_k,yahoo_options=_p,nasdaq_us_options=_e)
def _j(e,a):
 for b in(0,1):
  try_call(lambda:_i('yahoo_options',a,key='cookie'));c=_i('yahoo_options',a,key='crumb').decode().strip()
  try:return _i('yahoo_options',a,SYM=quote(e),CRUMB=quote(c))
  except HTTPError as d:
   if d.code not in(401,403)or b:raise
def _x(d,b):
 a=b or datetime.now(timezone(timedelta(hours=8))).date()
 for _ in range(SRC['hkex_options']['lookback_days']):
  try:
   if a.weekday()<5:return d(YYMMDD=a.strftime('%y%m%d'))
  except HTTPError as c:
   if c.code!=404:raise
  a-=timedelta(days=1)
 raise LookupError('HKEX_REPORT_NOT_FOUND')
def fetch_global_options_chain(symbol,*,fetch_fn=None,cache_dir=None,instrument_id=None,asof_date=None):
 c=symbol.strip().upper();e=fetch_fn or _http_get;d=next((s for s in ROUTES if c.endswith(s)),None);g=quote(c[:-len(d)]if d and d[0]=='.'else c);b=[]
 for a in[ROUTES[d]]if d else['yahoo_options','nasdaq_us_options']:
  h=instrument_id or SRC[a].get('ids',{}).get(c);i=lambda**l:_i(a,e,cache_dir,BASE=g,SYM=g,ID=quote(h or ''),**l)
  try:
   if SRC[a].get('needs_id')and(not h)or((k:=(_x(i,asof_date)if a=='hkex_options'else _j(c,e)if a=='yahoo_options'else i())),(f:=_B(c,a,*_D[a](k,h),e=SRC[a].get('currency_by_suffix',{}).get(d))),False)[-1]:raise LookupError('INSTRUMENT_ID_REQUIRED')
  except Exception as j:f=_B(c,a,d=repr(j)[:200])
  if f['ok']or(b.append(f"{a}:{f['reason']}"),False)[-1]:return f
 return{**f,'reason':'; '.join(b)}
def _r(b):a=[r for r in csv.reader(io.StringIO(b.decode('utf-8-sig')))if len(r)==2 and _b(r[1])is not None];return(a[-1][0],_b(a[-1][1]))
def _n(b):a=json.loads(b)['chart']['result'][0]['meta'];req((c:=_b(a.get('regularMarketPrice')))is not None,'CHART_NO_PRICE');return(_day(a.get('regularMarketTime')),c)
def fetch_fx_and_macro(cache_dir=_a,fetch_fn=None):a=fetch_fn or _http_get;f=SRC['fred']['series'];g=['fx',*f,*SRC['yahoo_macro']['symbols']];i=lambda k:json.loads(_i('frankfurter_fx',a,cache_dir,'latest'))if k=='fx'else _r(_i('fred',a,cache_dir,'csv',ID=k))if k in f else _n(_i('yahoo_macro',a,cache_dir,'chart',SYM=quote(k)));h=dict(zip(g,_F(i,g)));b={k:repr(v)[:200]for k,v in h.items()if isinstance(v,Exception)};j={k:v for k,v in h.items()if k not in b};l=j.pop('fx',{});e=lambda*n:next((j[k][1]for k in n if k in j),None);d={'USD':1.0,**(l.get('rates')or{}),**{k[:3]:v[1]for k,v in j.items()if k.endswith('=X')}};m=e('^IRX','DTB3');c={**{k:v[0]for k,v in j.items()},'fx':l.get('date')};return dict(fx_usd_rates=d,fx_usd_per_unit={k:round(1.0/v,8)for k,v in d.items()if v and v>0},risk_free_rate=m and round(m/100,6),vix=e('^VIX'),tnx_10y=e('^TNX','DGS10'),hy_spread=e('BAMLH0A0HYM2'),yield_curve_2s10s=e('T10Y2Y'),asof=max(filter(None,c.values()),default=None),source_meta=dict(dates=c,errors=b,units=CFG['macro_units']))
_A=re.compile('(\\d{3})[/.-]?(\\d{2})[/.-]?(\\d{2})');_h=lambda a:[date(int(y)+1911,int(m),int(d))for y,m,d in _A.findall(str(a or ''))]
def parse_tw_regulatory_notices(payloads,as_of=None):
 req(bool(payloads),'TW_REGULATORY_SCHEMA');h={};as_of=as_of or datetime.now(timezone(timedelta(hours=8))).date()
 for c,i in payloads.items():
  a=json.loads(i.decode('utf-8-sig'));req(isinstance(a,list)and all((isinstance(r,dict)for r in a)),'TW_REGULATORY_SCHEMA:'+c);req(not a or any((k in r for r in a for k in('Code','SecuritiesCompanyCode'))),'TW_REGULATORY_SCHEMA:'+c);e='.TW'if c.startswith('twse')else '.TWO';g='disposition'if c.endswith('disposition')else 'attention'
  for r in a:
   f=str(r.get('Code')or r.get('SecuritiesCompanyCode')or '').strip().upper();d=_h(r.get('DispositionPeriod'))if g=='disposition'else[];b=_h(r.get('Date'))
   if not _aq('[0-9]{4}',f)or(len(d)>=2 and(not d[0]<=as_of<=d[1]))or(b and b[0]>as_of):continue
   h.setdefault(f+e,{'attention':False,'disposition':False})[g]=True
 return h
def fetch_tw_regulatory_notices(cache_dir=_a,fetch_fn=None,as_of=None):
 if as_of is not None and as_of<datetime.now(_ar).date():return
 a=SRC['tw_regulatory']['path_prefixes'];d=fetch_fn or _http_get
 def b(e):req('..'not in(f:=unquote(urlsplit(e).path)).split('/')and posixpath.normpath(f).startswith(a.get(_assert_allowed_host(e),'\x00')),'TW_REGULATORY_URL_REFUSED');return d(e)
 try:return parse_tw_regulatory_notices({c:_i('tw_regulatory',b,cache_dir,c)for c in SRC['tw_regulatory']['urls']},as_of)
 except Exception:return
def compute_adr_parity(local_px,local_ccy,adr_px,ratio,fx_rates):
 d=str(local_ccy).upper();e=_b(local_px);c=_b(adr_px);k=_b(ratio);b=1.0 if d=='USD'else _b((fx_rates or{}).get(d))
 if not all((v and v>0 for v in(e,c,k,b))):return dict(valid=False,implied_adr_usd=None,spread_pct=None,reason = 'MISSING_OR_NONPOSITIVE_INPUT')
 a=e*k/b;return dict(valid=True,implied_adr_usd=round(a,4),spread_pct=round(100*(c/a-1),4),reason = None)
