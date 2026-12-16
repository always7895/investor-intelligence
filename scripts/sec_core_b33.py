#!/usr/bin/env python3
import sys as _sys_p,pathlib as _pl_p;_sd_p=str(_pl_p.Path(__file__).resolve().parent);_sd_p in _sys_p.path or _sys_p.path.insert(0,_sd_p);import contextlib,json,os,re,sys;from datetime import date,timedelta;from pathlib import Path;from unittest.mock import patch;from urllib.parse import urlsplit;import core_primitives as active_pool,bottleneck_top20_v3 as rank,core_primitives as cp,v345_collect as leopold,bottleneck_top20_v3 as serenity;_af,_bp,_cu,_eo,_iu,_lw=(cp.finite_float,re.fullmatch,cp.utc_now,cp.pos_float,cp.try_do,cp.sha256_hex);CANDIDATE=Path(__file__).resolve().parents[1];CACHE_NAMESPACE=os.environ.get('B33_CACHE_NAMESPACE','');import argparse;import math;import socket;import time;import urllib.error,urllib.parse,urllib.request;SCRATCH=Path(__file__).resolve().parents[1];RUN=SCRATCH/'data'/'v342-sec-core'/'run-data';CACHE=RUN/'source-cache';STEPS=RUN/'steps';ALLOWED_HOSTS=frozenset(('data.sec.gov','www.sec.gov','www.nasdaqtrader.com'));SEC_MAPPING='https://www.sec.gov/files/company_tickers_exchange.json';NASDAQ_DIRECTORY='https://www.nasdaqtrader.com/dynamic/symdir/nasdaqlisted.txt';STEPS_IN_ORDER=tuple('zh_names identity_shards serenity_signals revenue_consensus industry_rotation company_reports leopold_13f public_events guidance_release_check bottleneck_v3 price_shards market_observations'.split());OPTIONAL=frozenset('zh_names revenue_consensus guidance_release_check price_shards market_observations'.split());MIN_SOURCE_LISTINGS=3000;FAIR_ACCESS_INTERVAL_S=0.35;MAX_SOURCE_BYTES=12000000;FETCH_DELAY_LAST=0.0;SCORE_WEIGHTS={'revenue_yoy':0.6,'profit_margin':0.25,'revenue_scale':0.15,'price_momentum':0.2,'price_valuation':0.15,'price_liquidity':0.1};PRICE_FACTORS=frozenset(('price_momentum','price_valuation','price_liquidity'));REVENUE_CONCEPTS=('RevenueFromContractWithCustomerExcludingAssessedTax','Revenues','SalesRevenueNet','RevenueFromContractWithCustomerIncludingAssessedTax','RevenueFromContractWithCustomerExcludingAssessedTaxNetOfTaxes','RevenuesNetOfInterestExpense');_NO_WARRANT=('warrant','wts','unit','rights','etf','trust units','acquisition corp')
class SourceFailure(Exception):
 def __init__(self,reason):self.reason = reason;super().__init__(reason)
utcnow,iso,parse_date,B32_sha,canon=(_cu,lambda:cp.utc_iso(utcnow()),cp.parse_iso_day,_lw,lambda x:cp.canon_bytes(x,allow_nan=True))
def B32_req(a,b):
 if a:return
 raise SourceFailure(b)
_try=lambda fn,default=None,exc=Exception:_iu(lambda:fn(),lambda:default,exc);_fail=lambda c,a,b:_iu(lambda:c(),lambda:(cp.throw(SourceFailure(b),None),None)[-1],a)
def assert_scratch(a):
 try:return cp.assert_inside(SCRATCH,a,err='OUT_OF_SCRATCH_WRITE_REFUSED')
 except ValueError as e:raise SourceFailure(str(e))from None
store_json=lambda a,b:(p:=assert_scratch(a)).parent.mkdir(parents=True,exist_ok=True)or((c:=p.with_name(p.name+'.partial')).write_bytes(canon(b)+b'\n'),os.replace(c,p))[1];load_json=lambda a:_fail(lambda:json.loads(Path(a).read_text('utf-8')),(ValueError,FileNotFoundError,UnicodeError),'REQUIRED_SCRATCH_INPUT_MISSING_OR_INVALID');log=lambda message:assert_scratch(SCRATCH/'PROGRESS.log').open('a',encoding='utf-8').write(f'{iso()} B32 {message}\n')
def env_int(b,a,d,c):n=_fail(lambda:int(os.getenv(b,str(a))),ValueError,'INVALID_SAMPLE_CONFIG');B32_req(d<=n<=c,'INVALID_SAMPLE_CONFIG');return n
def declared_agent():b=os.environ.get('SEC_CORE_USER_AGENT','').strip();b='InvestorIntelligence-SEC-CORE/1.0 contact='+a if not b and(a:=os.environ.get('SEC_CONTACT_EMAIL','').strip())and _bp('[^@\\s\\x00-\\x1f]+@[^@\\s\\x00-\\x1f]+\\.[^@\\s\\x00-\\x1f]+',a)else b;B32_req(b and len(b)<=260 and('\r'not in b)and('\n'not in b)and('@'in b),'SEC_DECLARED_CONTACT_NOT_CONFIGURED');return b
assert_allowed_url=lambda a:(lambda u:B32_req(u.scheme=='https'and u.hostname in ALLOWED_HOSTS and(not u.username)and(not u.password)and(u.port in(None,443))and(not u.fragment),'SOURCE_RIGHTS_REFUSED'))(urllib.parse.urlsplit(a))
class SameAllowedRedirect(urllib.request.HTTPRedirectHandler):
 def redirect_request(self,request,fp,code,msg,headers,newurl):assert_allowed_url(newurl);return super().redirect_request(request,fp,code,msg,headers,newurl)
def fair_wait():
 global FETCH_DELAY_LAST
 if(a:=(FETCH_DELAY_LAST+FAIR_ACCESS_INTERVAL_S-time.monotonic()))>0:time.sleep(a)
 FETCH_DELAY_LAST=time.monotonic()
SOURCE_ATTEMPTS=3;SOURCE_BACKOFF_SECONDS=2.0
def source_get(d,*,a=6,i=False):
 assert_allowed_url(d);B32_req(isinstance(a,(int,float))and 0<=a<=24,'INVALID_CACHE_TTL');a=min(a,0.75);n=B32_sha(d.encode());CACHE.mkdir(parents=True,exist_ok=True);b=CACHE/f'{n}.body';c=CACHE/f'{n}.meta.json'
 if(b.exists()and c.exists())and(k:=_try(lambda:(h,{**f,'fetch_mode':'VERIFIED_CACHE'})if(f:=load_json(c))['source_url']==d and f['sha256']==B32_sha((h:=b.read_bytes()))and(f['status_code']==200)and(p:=cp.parse_utc_iso(f['retrieved_at']))and(0<=(utcnow()-p).total_seconds()<=a*3600)else None,None,(KeyError,ValueError,TypeError,OSError,SourceFailure)))is not None:return k
 q=declared_agent()if urllib.parse.urlsplit(d).hostname.endswith('sec.gov')else 'InvestorIntelligence-B32/1.0 (public symbol directory)';o=urllib.request.Request(d,headers={'User-Agent':q,'Accept':'application/json'if d.endswith('.json')else 'text/plain','Accept-Encoding':'identity'},method='GET');l=urllib.request.build_opener(urllib.request.ProxyHandler({}),SameAllowedRedirect)
 for g in range(SOURCE_ATTEMPTS):
  fair_wait()
  try:
   with l.open(o,timeout=17)as j:B32_req(j.getcode()==200,'PUBLIC_HTTP_UNEXPECTED_STATUS');h=cp.read_bounded_stream(j,MAX_SOURCE_BYTES,err='PUBLIC_RESPONSE_TOO_LARGE',exc_cls=SourceFailure);m=str(j.headers.get('Content-Type',''))[:128]
   break
  except urllib.error.HTTPError as e:
   if(e.code==429 or 500<=e.code<=599)and g+1<SOURCE_ATTEMPTS:time.sleep(SOURCE_BACKOFF_SECONDS*2**g);continue
   if e.code==404 and i:return(None,{'status_code':404,'reason':'ISSUER_NO_SEC_XBRL','source_url':d})
   raise SourceFailure(('SEC_HTTP'if 'sec.gov'in d else 'PUBLIC_SOURCE_')+('403_ACCESS_DENIED'if e.code==403 and 'sec.gov'in d else '429_RATE_LIMITED'if 'sec.gov'in d else 'ACCESS_DENIED'if e.code==403 else 'RATE_LIMITED'))if e.code in(403,429)else SourceFailure('PUBLIC_HTTP_ERROR')
  except(urllib.error.URLError,TimeoutError,socket.timeout,OSError):raise SourceFailure('PUBLIC_NETWORK_UNAVAILABLE')
 f={'source_url':d,'retrieved_at':iso(),'status_code':200,'sha256':B32_sha(h),'content_type':m,'rights_class':'ALLOWED_NASDAQTRADER_NASDAQ_LISTED_ONLY'if 'nasdaqtrader.com'in d else 'ALLOWED_SEC_EDGAR'};assert_scratch(b).write_bytes(h);store_json(c,f);return(h,{**f,'fetch_mode':'PUBLIC_GET'})
def from_sec_json(e,*,c=6,a=False):b,d=source_get(e,a=c,i=a);return(None,d)if b is None else(_fail(lambda:json.loads(b),(UnicodeError,ValueError),'SEC_RESPONSE_MALFORMED'),d)
def parse_nasdaq_directory(g):s=_fail(lambda:g.decode('utf-8-sig',errors='strict').replace('\r\n','\n'),UnicodeError,'NASDAQTRADER_DIRECTORY_INVALID');a=[x for x in s.splitlines()if x and(not x.startswith('File Creation Time'))];b=('Symbol','Security Name','Market Category','Test Issue','ETF');d=a[0].split('|')if a else[];B32_req(a and all((c in d for c in b)),'NASDAQTRADER_DIRECTORY_INVALID');f={k:d.index(k)for k in b};h={t:{'ticker':t,'market_category':e[f['Market Category']]}for i in a[1:]if len((e:=i.split('|')))>=len(d)and e[f['Test Issue']]=='N'and(e[f['ETF']]=='N')and(e[f['Market Category']]in('Q','G'))and _bp('[A-Z]{2,5}',(t:=e[f['Symbol']].upper().strip()))and(not any((w in e[f['Security Name']].lower()for w in _NO_WARRANT)))};B32_req(len(a)>=MIN_SOURCE_LISTINGS,'NASDAQTRADER_DIRECTORY_COVERAGE_INSUFFICIENT');return(h,len(a)-1)
step_zh_names=lambda:{'reason':'PAUSED_NON_SEC_REGION','rights':'ALLOWED_ONLY_SCOPE_US_SEC','status':'DEGRADED_OPTIONAL'};clip=lambda x,a,b:max(a,min(b,x))
def financial_factors(a,d,c,shares_yoy=None):f=a/d-1;e={'revenue_yoy':round(clip((f+0.4)/1.1,0,1)*100,6),'revenue_scale':round(clip((math.log10(a)-7)/5,0,1)*100,6),**({'profit_margin':round(clip((c+0.2)/0.6,0,1)*100,6)}if c is not None and math.isfinite(c)else{})};b={k:v for k,v in e.items()if k not in PRICE_FACTORS};g=sum((SCORE_WEIGHTS[k]for k in b));B32_req(g>0,'NO_ELIGIBLE_FUNDAMENTAL_FACTORS');h=0.2 if shares_yoy is not None and(not isinstance(shares_yoy,bool))and math.isfinite(shares_yoy)and(shares_yoy>=0.2)else 1.0;return(round(sum((SCORE_WEIGHTS[k]*v for k,v in b.items()))/g*h,6),e,sorted(set(SCORE_WEIGHTS)-set(b)),f)
step_revenue_consensus=lambda:{'status':'DEGRADED_OPTIONAL','reason':'PAUSED_UNLICENSED_CONSENSUS','rights':'NO_UNLICENSED_YAHOO_OR_ANALYST_SOURCE'}
def step_guidance_release_check():store_json(RUN/'guidance-status.json',{'schema':'B32_GUIDANCE_DISCLOSURE_V1','status':'GUIDANCE_NOT_VERIFIED','wire_channel':'NOT_USED_PROHIBITED','issuer_ir':'RIGHTS_UNCLEAR','SEC_submissions':'USED_FOR_DATED_FILINGS_ONLY','B30_sec_ir_contract_retained':True,'guidance_factor_in_score':False,'disclosure':'SEC filing metadata does not prove complete issuer press history.'});return{'status':'DEGRADED_OPTIONAL','reason':'GUIDANCE_NOT_VERIFIED','rights':'SEC_ONLY_NO_IR_REPUBLICATION'}
def step_price_shards():b=load_json(RUN/'top20-sec-core.json');a={'schema':'B32_NO_QUOTE_V1','generated_at':iso(),'source_rights':'NO_APPROVED_DAILY_QUOTES','records':[{'ticker':r['ticker'],'last_price':None,'price_date':None,'status':'NO_QUOTE'}for r in b['ranks']]};store_json(RUN/'prices-no-quote.json',a);return{'status':'DEGRADED_OPTIONAL','reason':'NO_QUOTE','count':len(a['records']),'rights':'NO_APPROVED_MARKET_FEED'}
def step_market_observations():B32_req(len(load_json(RUN/'top20-sec-core.json')['ranks'])==20,'TOP20_PRESENTATION_MISSING');store_json(RUN/'market-disclosures.json',{'schema':'B32_MARKET_DISCLOSURE_V1','generated_at':iso(),'price':'NO_QUOTE','options':'PAUSED_NO_ALLOWED_DERIVATIVES_QUOTE','swedish':'PAUSED','guidance':'GUIDANCE_NOT_VERIFIED','price_features_in_rank':False,'model_used':False});return{'status':'DEGRADED_OPTIONAL','reason':'NO_QUOTE_SWEDISH_PAUSED','count':20,'rights':'ALLOWED_ONLY'}
def run_step(a):
 if a not in HANDLERS:print('B32_STEP UNKNOWN FAILED_REQUIRED');return 2
 try:c=HANDLERS[a]();d=c.get('status');B32_req(d in('OK','DEGRADED_OPTIONAL'),'INVALID_STEP_RESULT');B32_req(not(d=='DEGRADED_OPTIONAL'and a not in OPTIONAL),'REQUIRED_STEP_WOULD_DEGRADE');c.update({'step':a,'checked_at':iso(),'exit_code':0});store_json(STEPS/f'{a}.json',c);log(f"step={a} status={d} reason={c['reason']}");print(f"B32_STEP {a} {d} {c['reason']}");return 0
 except SourceFailure as e:b=e.reason
 except Exception:b='UNEXPECTED_EXCEPTION'
 store_json(STEPS/f'{a}.json',{'step':a,'checked_at':iso(),'status':'FAILED_REQUIRED','reason':b,'exit_code':1});log(f'step={a} status=FAILED_REQUIRED reason={b}');print(f'B32_STEP {a} FAILED_REQUIRED {b}');return 1
def verify_run():
 a=[((d:=load_json(STEPS/f'{c}.json')),B32_req(d['step']==c and d['exit_code']==0,'STEP_FAILURE_OR_MISSING'),B32_req(not(d['status']=='DEGRADED_OPTIONAL'and c not in OPTIONAL),'REQUIRED_STEP_DEGRADED'))[0]for c in STEPS_IN_ORDER];b=load_json(RUN/'top20-sec-core.json');B32_req(len(b['ranks'])==20,'TOP20_ROW_COUNT_MISMATCH');B32_req(sorted((r['rank']for r in b['ranks']))==list(range(1,21)),'TOP20_RANK_INTEGRITY_MISMATCH')
 for r in b['ranks']:B32_req(r['last_price']is None and r['quote_date']is None and(r['price_state']=='NO_QUOTE'),'STALE_QUOTE_PRESENT');B32_req(r['source_sha256']and parse_date(r['filed']),'SOURCE_PROVENANCE_UNQUALIFIED');B32_req(not any((k in r['factor_scores']for k in PRICE_FACTORS)),'PRICE_FACTOR_NOT_OMITTED')
 store_json(RUN/'verification.json',{'schema':'B32_LOCAL_OFFLINE_12STEP_RECEIPT_V1','generated_at':iso(),'exit_code':0,'step_count':len(a),'step_statuses':[{'step':x['step'],'status':x['status'],'reason':x['reason']}for x in a],'top20_rows':len(b['ranks']),'ranking_digest':b['ranking_order_sha256'],'top20_body_sha256':B32_sha(canon(b)),'mode':'REAL_SEC_READ_OFFLINE_NO_MODEL','production_write_count':0,'not_publication_qualified':True});log('verification=OK steps=12 top20=20 remote_mutation=0');print('B32_VERIFY OK steps=12 top20=20 optional_disclosed=yes');return 0
def B32_main(b=None):
 c=argparse.ArgumentParser();c.add_argument('command',choices=('step','verify'));c.add_argument('name',nargs='?');a=c.parse_args(b)
 if a.command=='step':return 2 if a.name is None else run_step(a.name)
 try:return verify_run()
 except SourceFailure as e:log('verification=FAILED reason='+e.reason);print('B32_VERIFY FAILED '+e.reason);return 1
if CACHE_NAMESPACE:
 if not _bp('[A-Za-z0-9._-]{1,32}',CACHE_NAMESPACE):raise RuntimeError('INVALID_OWN_SCRATCH_CACHE_NAMESPACE')
 CACHE=RUN/('source-cache-'+CACHE_NAMESPACE)
LAYERS=CANDIDATE/'config/bottleneck-layers-v3.json';SERENITY_OUT=RUN/'serenity_signals_latest.json';LEOPOLD_OUT=RUN/'leopold_positions_latest.json';ANNUAL_FORMS=frozenset('10-K 10-K/A 20-F 20-F/A 40-F 40-F/A'.split());FPI_FORMS=frozenset('20-F 20-F/A 40-F 40-F/A 6-K 6-K/A'.split());Q4_GUARD_BOUNDS=(0.5,2.0);ACCESSION=re.compile('^\\d{10}-\\d{2}-\\d{6}$');HISTORY_NAME=re.compile('^CIK\\d{10}-submissions-\\d+\\.json$');REVENUE=tuple(REVENUE_CONCEPTS);IFRS_REVENUE=('Revenue','RevenueFromContractsWithCustomers');sha=_lw
def _req(cond,msg):
 if cond:return
 raise SourceFailure(msg)
original_layers=lambda:active_pool.layers_doc(CANDIDATE,LAYERS)['layers']
def raw_sec_mapping():
 b,e=from_sec_json(SEC_MAPPING,c=0.75);_req(isinstance(b,dict)and isinstance(b.get('fields'),list)and isinstance(b.get('data'),list)and{'cik','ticker','exchange','name'}.issubset(b['fields']),'SEC_IDENTITY_SCHEMA_INVALID');d=b['fields'];a={}
 for f in b['data']:
  if(c:=_iu(lambda v=f:(lambda r:(str(r['ticker']).strip().upper(),int(r['cik']),str(r['exchange']).strip(),str(r['name']).strip()))(dict(zip(d,v))),None,(KeyError,ValueError,TypeError)))and all(c[:3])and c[3]and(0<c[1]<10**10):_req(c[0]not in a or a[c[0]]['cik']==c[1],'SEC_TICKER_CONFLICT');a[c[0]]={'ticker':c[0],'cik':c[1],'exchange':c[2],'name':c[3]}
 _req(len(a)>=5000,'SEC_IDENTITY_COVERAGE_INSUFFICIENT');return(a,e)
def step_identity_shards():
 d,m=raw_sec_mapping();i,f=source_get(NASDAQ_DIRECTORY,a=0.75);e,h=parse_nasdaq_directory(i);a={c['symbol']for l in original_layers()for c in l['capturers']};b=[d[t]for t in a if t in d];_req(len(b)>=20,'B33_ORIGINAL_LAYERS_SEC_COVERAGE_LOW')
 for n in b:n['nasdaqtrader_identity_corroborated']=n['exchange'].lower().startswith('nasdaq')and n['ticker']in e
 _req(_bp('[A-Za-z0-9._-]{1,32}',(j:=os.environ.get('B33_COHORT_SEED','B33-A'))),'INVALID_SAMPLE_CONFIG');g=env_int('B33_COHORT_LIMIT',len(b),20,120);b=sorted(b,key=lambda r:sha((j+':'+r['ticker']).encode('ascii')))[:min(g,len(b))];k={'schema':'B33_SEC_ORIGINAL_LAYER_IDENTITY_V1','retrieved_at':iso(),'matched_original_layers':len(a&set(d)),'original_layer_candidates':len(a),'sec_source_sha256':m['sha256'],'nasdaqtrader_source_sha256':f['sha256'],'nasdaq_directory_record_count':h,'limited_sample':len(b)<len(a&set(d)),'cohort_seed':j,'cohort_limit':g,'selected':b,'originals_snapshot':sorted(a)};store_json(RUN/'identity.json',k);return{'status':'OK','reason':'SEC_IDENTITIES_JOINED_TO_ORIGINAL_LAYERS','count':len(b),'rights':'ALLOWED_SEC_AND_NASDAQ_LISTED_IDENTITY','source_digest':sha(canon(k))}
def annual_variants(j):
 b={};d=utcnow().date();r=j.get('facts',{})
 for q,a in(*(('us-gaap',c)for c in REVENUE),*(('ifrs-full',c)for c in IFRS_REVENUE)):
  if isinstance((m:=r.get(q,{})),dict):
   i=((m.get(a)or{}).get('units')or{}).get('USD',[]);e={}
   for f in i if isinstance(i,list)else[]:
    if not(not isinstance(f,dict)or f.get('form')not in ANNUAL_FORMS):
     p=parse_date(f.get('start'));l=parse_date(f.get('end'));o=parse_date(f.get('filed'));h=f.get('accn');n=f.get('val')
     if not(not p or not l or(not o)or(l>d)or(o>d)or(not 330<=(l-p).days<=385)or((d-l).days>1750)or(not isinstance(h,str))or(not ACCESSION.fullmatch(h))or(_eo(n)is None)):g={'accession':h,'form':f['form'],'period_start':p.isoformat(),'period_end':l.isoformat(),'filed':o.isoformat(),'revenue':float(n),'concept':a};k=(h,g['period_end'],g['period_start'],g['filed']);_req(k not in e or e[k]==g,'SEC_REVENUE_FACT_CONFLICT');e[k]=g
   if e:b[a]=sorted(e.values(),key=lambda v:(v['period_end'],v['filed'],v['accession']),reverse=True)
 return b
def _is_ifrs_or_fpi(facts):c=facts.get('facts',{})if isinstance(facts,dict)else{};a=set()if isinstance(c.get('ifrs-full'),dict)and c['ifrs-full']else{r['form']for e,d in rank.REVENUE_TAGS if isinstance((f:=(c.get(e)or{}).get(d,{}).get('units',{})),dict)for b in f.values()for r in(b if isinstance(b,list)else[])if isinstance(r,dict)and isinstance(r.get('form'),str)};return bool(c.get('ifrs-full'))or(bool(a)and a.issubset(FPI_FORMS))
def _neighbour_row(c,a,b):h=date.fromisoformat(a);d=[(abs(e-91),f)for g,f in c.items()if f.get('derived')!='annual_minus_9m'and cp.QUARTER_GAP_DAYS[0]<=(e:=((date.fromisoformat(g)-h).days*b))<=cp.QUARTER_GAP_DAYS[1]];return min(d,key=lambda x:x[0])[1]if d else None
def _guard_derived(g,a,i,b):
 p,o=Q4_GUARD_BOUNDS
 for e,c in sorted(g.items()):
  f=c['val'];n=_neighbour_row(a,e,-1);m=_neighbour_row(a,e,1);k=n['val']if n is not None else None;j=m['val']if m is not None else None;h=[v for v in(k,j)if v is not None and v>0];d='Q4_GUARD_NEGATIVE'if f<0 else 'Q4_GUARD_NONPOSITIVE'if f==0 else 'Q4_GUARD_OUTLIER'if h and all((not p*l<=f<=o*l for l in h))else None
  if d is not None:b.append({'end':e,'val':float(f),'unit':i,'reason':d,'operands':c['operands'],'prev_val':float(k)if k is not None else None,'next_val':float(j)if j is not None else None})
  else:a[e]=c
 return
def _extract_quarter_series_guarded(facts):
 d=[];q=facts.get('facts',{})if isinstance(facts,dict)else{}
 for v,(t,s)in enumerate(rank.REVENUE_TAGS):
  for g,p in(u if isinstance((u:=(q.get(t)or{}).get(s,{}).get('units',{})),dict)else{}).items():
   if not isinstance(p,list)or not isinstance(g,str)or(not cp.CURRENCY.fullmatch(g)):continue
   a,n,l,j,f=cp.scan_unit_quarter_buckets(p,g);b=[];_guard_derived(cp.derive_q4_candidates(a,j,l,f,g),a,g,b);_guard_derived(cp.derive_q1_candidates(a,n,f,g),a,g,b);_guard_derived(cp.derive_ytd_gap_candidates(a,n,l,j,f,g),a,g,b)
   if not(not a and(not b)):h=max(a)if a else '';o=max([*a.keys(),*(r['end']for r in b)]);m=bool(a)and(not any((r['end']>h for r in b)))and bool(cp.quarters_of({e:r['val']for e,r in a.items()if r.get('unit')==g},h));d.append((f'{t}:{s}',g,a,b,m,h,o,cp.ttm_sum(a)or 0.0,v))
 if not d:return(None,None,{},[])
 i=(date.fromisoformat(max((c[6]for c in d)))-timedelta(days=100)).isoformat();k=max(d,key=lambda c:(c[6]>=i,len(c[2])>=5,len(c[2])>=4,c[4],c[1]=='USD',c[5],c[7],len(c[2])+len(c[3]),-c[8]));return(k[0],k[1],k[2],k[3])
def derive_quarterly_revenue(facts,source_sha256,*,report_day=None):
 m=report_day or utcnow().date();x,g,b,c=_extract_quarter_series_guarded(facts);d=lambda B,t=None,u=g,z=len(b),v=c,w=x:{'status':'UNAVAILABLE','reason':B,'revenue_tag':w,'quarter_end':t,'revenue_unit':u,'quarter_count':z,'q4_rejections':v,'revenue_trend_basis':None}
 if not b:return d(max(c,key=lambda r:r['end'])['reason'],None)if c else d('NO_SERIES_IFRS'if _is_ifrs_or_fpi(facts)else 'NO_SERIES_GAAP',None,None,0,[],None)
 a=max(b);l=date.fromisoformat(a)
 if(s:=[r for r in c if r['end']>a]):return d(max(s,key=lambda r:r['end'])['reason'],a)
 if not(f:=cp.quarters_of({e:r['val']for e,r in b.items()if r.get('unit')==g},a)):n=[r for r in c if 0<=(l-date.fromisoformat(r['end'])).days<=310];return d(max(n,key=lambda r:r['end'])['reason']if n else('NO_SERIES_IFRS'if _is_ifrs_or_fpi(facts)else 'TOO_FEW_QUARTERS')if len(b)<cp.QUARTERS else 'GAP',a)
 if any((not _eo(q['revenue'])for q in f)):return d('NON_POSITIVE_QUARTER',a)
 A=b[a];k=rank._near(b,a,364);j=rank._near(b,a,91);i=rank._near(b,j['end'],364)if j else None;y=A['val']/k['val']-1 if k and k.get('unit')==g and k['val']else None;h=j['val']/i['val']-1 if j and i and(j.get('unit')==g)and(i.get('unit')==g)and i['val']else None;o={'quarter_end':a,'yoy':float(y)if _af(y)is not None else None,'yoy_prev':float(h)if _af(h)is not None else None,'revenue_quarters':f,'operands':[b[q['end']].get('operands')or[rank._fact_operand(b[q['end']],g)]for q in f],'source_sha256':source_sha256};return d('BASIS_VALIDATION_FAILED',a)if(p:=cp.validate_basis(o,m))is None else d('STALE_ANCHOR',a)if not 0<=(m-l).days<=cp.MAX_ANCHOR_DAYS else{'status':'OK','reason':None,'revenue_tag':x,'quarter_end':a,'revenue_unit':g,'quarter_count':len(b),'q4_rejections':c,'revenue_trend_basis':p}
def summarize_quarterly_coverage(e,a,c):
 f=sorted(set(e));d=set(a);i=[];h={};g={}
 for t in f:
  if t in d and isinstance((b:=c.get(t)),dict)and(b.get('status')=='OK')and(b.get('revenue_trend_basis')is not None):i.append(t)
  else:h[t]='NO_SEC_IDENTITY'if t not in d else b.get('reason')if isinstance(b,dict)and b.get('reason')else 'NO_COMPANYFACTS'
 for r in h.values():g[r]=g.get(r,0)+1
 j=len(i);k=len(d);l=len(f);return{'covered':j,'sec_identified':k,'total':l,'ratio':f'{j}/{k}','total_ratio':f'{j}/{l}','missing_reasons':h,'sec_missing_reasons':{t:r for t,r in h.items()if t in d},'reason_counts':dict(sorted(g.items()))}
def no_approved_serenity():a=serenity.build_signals({'posts':[],'source_url':'NO_ALLOWED_SERENITY_SOURCE','repository':'UNAVAILABLE_NOT_FETCHED','retrieved_at':None,'sha256':None},load_json(CANDIDATE/'config/serenity-ticker-map-v1.json'),{r['ticker']for r in load_json(RUN/'identity.json')['selected']},_cu(floor_sec=True));_req(not a.get('signals')and a['source']['mirror_status']=='UNKNOWN','SERENITY_ABSENCE_MISREPRESENTED');a['B33_source_disposition']='NO_APPROVED_SOCIAL_SOURCE_ZERO_LEAD';store_json(SERENITY_OUT,a);store_json(RUN/'serenity_original.json',a);return{'source_status':'NO_APPROVED_SOCIAL_SOURCE','original_serenity_build_signals_executed':True,'signal_count':0,'mirror_status':a['source']['mirror_status']}
def step_serenity_signals():
 i=load_json(RUN/'identity.json');h={c['symbol']for l in original_layers()for c in l['capturers']};a=[];k={};e={};d={'PUBLIC_GET':0,'VERIFIED_CACHE':0}
 for m in i['selected']:
  j=m['cik'];t=m['ticker'];b,f=from_sec_json(f'https://data.sec.gov/api/xbrl/companyfacts/CIK{j:010d}.json',c=0.75,a=True)
  if b is None:k[t]={'status':'UNAVAILABLE','reason':'NO_COMPANYFACTS','revenue_tag':None,'quarter_end':None,'revenue_unit':None,'quarter_count':0,'q4_rejections':[],'revenue_trend_basis':None};continue
  _req(isinstance(b,dict)and int(b.get('cik',-1))==j,'SEC_FACTS_CIK_MISMATCH');k[t]=q=derive_quarterly_revenue(b,f['sha256'])
  if not(g:=annual_variants(b)):e[t]=q
  else:a.append({'cik':j,'ticker':t,'exchange':m['exchange'],'source_sha256':f['sha256'],'source_acquired_at':f['retrieved_at'],'revenue_variants':g,'quarterly':q});d[f['fetch_mode']]=d.get(f['fetch_mode'],0)+1
 _req(len(a)>=20,'SEC_ANNUAL_CANDIDATES_BELOW_20');n=summarize_quarterly_coverage(h,[m['ticker']for m in i['selected']],k);store_json(RUN/'fundamentals.json',{'schema':'B33_SEC_ANNUAL_UNBOUND_V1','generated_at':iso(),'real_SEC_candidates':len(a),'fetch_modes':d,'quarterly_coverage':n,'sec_only_quarterly':e,'items':a});o=no_approved_serenity();return{'status':'OK','reason':'ORIGINAL_SERENITY_EXECUTED_ABSENT_POST_SOURCE','count':len(a),'quarterly_coverage':n['ratio'],'source_status':o['source_status'],'original_serenity_build_executed':True,'rights':'SEC_FACTS_ONLY_NO_SOCIAL_LEADS'}
def submissions_rows(a):c=('accessionNumber','form','filingDate','reportDate');_req(isinstance(a,dict)and all((isinstance(a.get(k),list)for k in c)),'SEC_SUBMISSIONS_SHAPE_INVALID'if not isinstance(a,dict)else 'SEC_SUBMISSIONS_COLUMNS_INVALID');_req(len({len(a[k])for k in c})==1,'SEC_SUBMISSIONS_COLUMN_LENGTH_MISMATCH');return[(_req(all((isinstance(v,str)for v in b)),'SEC_SUBMISSIONS_VALUE_INVALID'),{'accession':b[0],'form':b[1],'filed':b[2],'reportDate':b[3]})[1]for b in zip(*(a[k]for k in c))if _req(all((isinstance(v,str)for v in b)),'SEC_SUBMISSIONS_VALUE_INVALID')or b[1]in ANNUAL_FORMS]
def history_descriptors(d,c):
 b=[]
 for a in d.get('filings',{}).get('files',[]):_req(isinstance(a,dict),'SEC_HISTORY_DESCRIPTOR_INVALID');_req(isinstance((e:=a.get('name')),str)and HISTORY_NAME.fullmatch(e)and e.startswith(f'CIK{c:010d}-'),'SEC_HISTORY_CIK_INVALID');_req((g:=parse_date(a.get('filingFrom')))is not None and(f:=parse_date(a.get('filingTo')))is not None and(g<=f),'SEC_HISTORY_DATE_INVALID');b.append({'name':e,'filingFrom':g.isoformat(),'filingTo':f.isoformat()})
 return b
def step_industry_rotation():
 a=[]
 for d in load_json(RUN/'fundamentals.json')['items']:
  for b,c in(from_sec_json(f"https://data.sec.gov/submissions/CIK{d['cik']:010d}.json",c=0.75),):_req(isinstance(b,dict)and int(b.get('cik',-1))==d['cik'],'SEC_SUBMISSIONS_CIK_MISMATCH');a.append({'cik':d['cik'],'ticker':d['ticker'],'source_sha256':c['sha256'],'retrieved_at':c['retrieved_at'],'sic_description':str(b.get('sicDescription')or 'UNKNOWN')[:120],'recent':submissions_rows(b.get('filings',{}).get('recent')),'history':history_descriptors(b,d['cik'])})
 _req(len(a)>=20,'SEC_SUBMISSIONS_REQUIRED_COVERAGE_LOW');store_json(RUN/'filings.json',{'schema':'B33_SEC_SUBMISSIONS_FULL_RECENT_V1','retrieved_at':iso(),'items':a});return{'status':'OK','reason':'SEC_FULL_SUBMISSIONS_FOR_ANNUAL_CANDIDATES','count':len(a),'rights':'ALLOWED_SEC_EDGAR'}
exact_accession_match=lambda b,a:(d:=parse_date(b.get('period_start')))is not None and(c:=parse_date(b.get('period_end')))is not None and(a.get('accession')==b.get('accession'))and(a.get('form')==b.get('form'))and(a.get('form')in ANNUAL_FORMS)and(a.get('filed')==b.get('filed'))and(a.get('reportDate')==b.get('period_end'))and(ACCESSION.fullmatch(str(b.get('accession','')))is not None)and(330<=(c-d).days<=385)
def load_historical(f,b,a):
 if(d:=(f,b['name']))not in a:c,e=from_sec_json(f"https://data.sec.gov/submissions/{b['name']}",c=0.75);_req(isinstance(c,dict),'SEC_HISTORY_PAGE_INVALID');a[d]=(submissions_rows(c),e)
 return a[d]
def bind_fact_to_submissions(d,b,c):
 if b.get('cik')!=d.get('cik'):return(False,'CROSS_CIK_REFUSED')
 if(a:=[r for r in b.get('recent',[])if r.get('accession')==d.get('accession')]):return(len(a)==1 and exact_accession_match(d,a[0]),'FULL_RECENT')
 if(e:=parse_date(d.get('filed')))is None:return(False,'INVALID_FACT_FILED')
 for f in(h for h in b.get('history',[])if h['filingFrom']<=e.isoformat()<=h['filingTo']):
  if(a:=[r for r in load_historical(b['cik'],f,c)[0]if r.get('accession')==d.get('accession')]):return(len(a)==1 and exact_accession_match(d,a[0]),'SEC_HISTORY_PAGE')
 return(False,'NO_MATCHING_10K_ACCESSION')
def strict_net_margin(b,a):
 f,e=('ifrs-full','ProfitLossAttributableToOwnersOfParent')if a['concept']in IFRS_REVENUE else('us-gaap','NetIncomeLoss')
 if not isinstance((d:=b.get('facts',{}).get(f,{}).get(e,{}).get('units',{}).get('USD',[])),list):return
 c=[float(i['val'])for i in d if isinstance(i,dict)and i.get('accn')==a['accession']and(i.get('form')==a['form'])and(i.get('filed')==a['filed'])and(i.get('start')==a['period_start'])and(i.get('end')==a['period_end'])and(_af(i.get('val'))is not None)];return c[0]/a['revenue']if len(c)==1 and a['revenue']>0 else None
def choose_bound_pair(d,h,g):
 a=[];c={'FULL_RECENT':0,'SEC_HISTORY_PAGE':0};l=utcnow().date()
 for j in d.values():
  for r in j:
   for f in({**r,'cik':h['cik']},):
    for s,o in(bind_fact_to_submissions(f,h,g),):
     if s:a.append(f);c[o]=c[o]+1
 if not a:return(None,c)
 e=None;n=lambda x:(x['period_end'],x['filed'],x['form']=='10-K/A')
 for k in(*REVENUE,*IFRS_REVENUE):
  i=sorted([x for x in a if x['concept']==k],key=n,reverse=True)
  for b in i:
   if(l-parse_date(b['filed'])).days<=540 and(t:=next((p for p in i if 340<=(parse_date(b['period_end'])-parse_date(p['period_end'])).days<=390 and p['filed']<=b['filed']),None)):
    if e is None or b['period_end']>e[0]['period_end']:e=(b,t)
    break
 for b in(q:=sorted(a,key=n,reverse=True)):
  if e is not None and b['period_end']<=e[0]['period_end']:break
  if(l-parse_date(b['filed'])).days<=540 and(m:=[p for p in q if 340<=(parse_date(b['period_end'])-parse_date(p['period_end'])).days<=390 and p['filed']<=b['filed']]):e=(b,sorted(m,key=lambda p:p['concept']!=b['concept'])[0]);break
 return(e,c)
def _cf_shares_yoy(g,b,m):
 if(c:=_try(lambda:rank.split_adjusted_shares(g,b['period_end'])))and isinstance(c,(tuple,list))and(_af(c[0])is not None):return float(c[0])
 n=g.get('facts')or{}if isinstance(g,dict)else{};j=parse_date(b['period_end']);l=parse_date(m['period_end'])
 if not(j and l):return
 for i,h,d in(('dei','EntityCommonStockSharesOutstanding',False),('us-gaap','CommonStockSharesOutstanding',False),('ifrs-full','NumberOfSharesIssued',False),('us-gaap','WeightedAverageNumberOfDilutedSharesOutstanding',True),('us-gaap','WeightedAverageNumberOfSharesOutstandingBasic',True),('ifrs-full','WeightedAverageShares',True)):
  e=[r for r in(((n.get(i)or{}).get(h)or{}).get('units')or{}).get('shares')or()if isinstance(r,dict)and _eo(r.get('val'))and parse_date(r.get('end'))and(not d and 'start'not in r or(d and(q:=parse_date(r.get('start')))and(330<=(parse_date(r['end'])-q).days<=385)))];a=lambda k,f:next((float(r['val'])for r in sorted(e,key=lambda r:(r.get('accn')!=f,abs((parse_date(r['end'])-k).days),str(r.get('filed')or '')))if abs((parse_date(r['end'])-k).days)<=45),None)
  if(o:=a(j,b.get('accession')))and(p:=a(l,m.get('accession'))):return o/p-1.0
 return
def step_company_reports():
 k=load_json(RUN/'fundamentals.json');j=load_json(RUN/'filings.json');l=active_pool.load(CANDIDATE)is None;w={x['ticker']:x for x in j['items']};a=[];e={};b=0;g=0
 for c in k['items']:
  n=w.get(c['ticker'])
  if n is None or n['cik']!=c['cik']:b+=1
  else:
   o,q=choose_bound_pair(c['revenue_variants'],n,e);g+=q['SEC_HISTORY_PAGE']
   if o is None:b+=1
   else:d,p=o;v,u=from_sec_json(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{c['cik']:010d}.json",c=0.75);_req(int(v.get('cik',-1))==c['cik']and u['sha256']==c['source_sha256'],'SEC_COMPANYFACTS_CHANGED_MID_RUN');f=strict_net_margin(v,d);r,i,t,m=financial_factors(d['revenue'],p['revenue'],f,_cf_shares_yoy(v,d,p)if l else None);s=c.get('quarterly')if isinstance(c.get('quarterly'),dict)else None;h=s.get('revenue_trend_basis')if s and s.get('status')=='OK'else None;a.append({'ticker':c['ticker'],'cik':c['cik'],'exchange':c['exchange'],'revenue_concept':d['concept'],'revenue_usd':d['revenue'],'prior_revenue_usd':p['revenue'],'revenue_yoy':round(m,8),'revenue_yoy_prev':None,'net_income_margin':round(f,8)if f is not None else None,'period_start':d['period_start'],'period_end':d['period_end'],'prior_period_start':p['period_start'],'prior_period_end':p['period_end'],'filed':d['filed'],'prior_filed':p['filed'],'accession':d['accession'],'prior_accession':p['accession'],'form':d['form'],'prior_form':p['form'],'submissions_sha256':n['source_sha256'],'source_sha256':c['source_sha256'],'source_acquired_at':c['source_acquired_at'],'accession_crosschecked':True,'both_revenue_operands_sec_bound':True,'score':r,'factor_scores':i,'excluded_factors':t,'scoring_version':'B33_ANNUAL_ACC_BOUND_ORIGINAL_LAYER_SCORE_NEXT',**({'revenue_trend_basis':h}if h is not None else{}),**({'quarterly_reason':s.get('reason')}if s and s.get('reason')else{})})
 _req(len(a)>=20,'B33_STRICT_ANNUAL_ACC_QUALIFIED_BELOW_20');store_json(RUN/'eligible.json',{'schema':'B33_EXACT_2YEAR_SUBMISSIONS_BIND_V1','retrieved_at':iso(),'verified_count':len(a),'rejected_unbound_count':b,'verified_history_page_facts':g,'SEC_submissions_history_pages_checked':len(e),**({'quarterly_coverage':k['quarterly_coverage']}if 'quarterly_coverage'in k else{}),'items':a});return{'status':'OK','reason':'TWO_ANNUAL_FACTS_EXACT_SEC_ACCESSION_BOUND','count':len(a),'history_hits':g,'history_pages':len(e),'rights':'SEC_XBRL_AND_SUBMISSIONS_VERIFIED'}
def safe_13f_source_fetch(e,b):u=urlsplit(e);_req(u.scheme=='https'and(not u.username)and(not u.password)and(u.port in(None,443))and(not u.query)and(not u.fragment),'SEC_13F_SOURCE_PATH_REFUSED');a=u.hostname=='www.sec.gov'and u.path.startswith(f'/Archives/edgar/data/{int(leopold.CIK)}/');d=u.hostname=='data.sec.gov'and(u.path==f'/submissions/CIK{leopold.CIK}.json'or(u.path.startswith(f'/submissions/CIK{leopold.CIK}-submissions-')and u.path.endswith('.json')));_req(a or d,'SEC_13F_SOURCE_PATH_REFUSED');f,c=source_get(e,a=0.75);b.append({'sha256':c['sha256'],'kind':'SEC_13F_ARCHIVE'if a else 'SEC_13F_SUBMISSIONS','acquired_at':c['retrieved_at']});return f
def step_leopold_13f():
 d,_=raw_sec_mapping();e={};b=[];f=_cu(floor_sec=True)
 for r in d.values():
  if(g:=leopold.normalize(r['name'])):e.setdefault(g,r['ticker'])
 c=leopold.LP_build(lambda h:safe_13f_source_fetch(h,b),e,f);a=c.get('filing')or{};_req(c.get('schema_version')==2 and isinstance(c.get('positions'),list)and c['positions']and isinstance(c.get('long_book_usd'),(int,float))and(c['long_book_usd']>0)and a.get('accession')and a.get('period')and a.get('filed')and((a.get('reconciliation')or{}).get('status')=='RECON_OK')and c.get('prior_filing')and any((x.get('kind')=='SEC_13F_ARCHIVE' for x in b)),'ORIGINAL_13F_REQUIRED_HOLDINGS_UNVERIFIED');_req((f.date()-parse_date(a['period'])).days<=leopold.STALE_13F_DAYS,'ORIGINAL_13F_LATEST_QUARTER_STALE');store_json(LEOPOLD_OUT,c);store_json(RUN/'leopold_original.json',c);i={'schema':'B33_ORIGINAL_13F_PROOF_V1','original_build_called':True,'positions_verified':len(c['positions']),'mapped_issuer_count':sum((bool(x.get('ticker'))for x in c['positions'])),'raw_sec_source_count':len(b),'source_evidence':b,'original_refresh_status':c.get('refresh_status'),'original_source_issue_types':sorted({str(x.get('status'))for x in c.get('source_issues',[])}),'original_reconciliation':a['reconciliation']['status'],'original_ranker_uses_leads':c.get('refresh_status')!='PARTIAL','prior_13f_evidence':True,'latest_period_days_old':(f.date()-parse_date(a['period'])).days};store_json(RUN/'leopold-original-proof.json',i);return{'status':'OK','reason':'REAL_ORIGINAL_SEC_13F_TABLES_VERIFIED','count':len(c['positions']),'source_status':c.get('refresh_status'),'source_issue_count':len(c.get('source_issues',[])),'ranker_uses_13f_leads':i['original_ranker_uses_leads'],'original_module':True,'rights':'SEC_13F_HR_PUBLIC_FILINGS'}
def step_public_events():c=load_json(RUN/'eligible.json');b={x['ticker']:x for x in load_json(RUN/'filings.json')['items']};_req((a:=sum((bool((p:=b.get(r['ticker']))and p['cik']==r['cik']and r.get('accession_crosschecked')and r.get('both_revenue_operands_sec_bound'))for r in c['items'])))>=20,'SEC_DATED_FILINGS_BELOW_20');return{'status':'OK','reason':'SEC_PUBLIC_FILING_METADATA_NO_WIRE','count':a,'rights':'ALLOWED_SEC_SUBMISSIONS_ONLY'}
strict_ranked_fund=lambda c,d,b:None if(a:=b.get(c))is None or a['cik']!=d or(not a['both_revenue_operands_sec_bound'])else{'source':'SEC_EDGAR_ACC_BOUND_10K','source_url':f'https://data.sec.gov/api/xbrl/companyfacts/CIK{d:010d}.json','form':a['form'],'filed':a['filed'],'accession':a['accession'],'revenue':a['revenue_usd'],'revenue_unit':'USD','quarter_end':a['period_end'],'revenue_yoy':a['revenue_yoy'],'revenue_yoy_prev':a.get('revenue_yoy_prev'),'gross_margin_change':None,'rpo_yoy':None,'shares_yoy':None,'rpo':None,'evidence_sha256':a['source_sha256'],'both_annual_acc_bound':True,**({'revenue_trend_basis':a['revenue_trend_basis']}if a.get('revenue_trend_basis')is not None else{})};allowed_market_stub=lambda b,a:{'name':None,'market':None,'fundamentals':None,'consensus':None}if b not in a else{'name':None,'fundamentals':None,'consensus':None,'market':{'currency':'USD','price_state':'NO_QUOTE','no_quote_branch_v1':True,'source_rights':'SEC_ONLY_NO_APPROVED_PRICE','sec_accession_bound':True,'price':None,'ret_6m':None,'ret_1y':None,'cagr_2y':None,'cagr_listed':None,'market_cap':None,'quote_date':None,'return_reasons':{'cagr_2y':'NO_APPROVED_PRICE','cagr_listed':'NO_APPROVED_PRICE'}}}
def rank_with_original_build(i):
 B=_cu(floor_sec=True);v={r['ticker']:r for r in i};e={t:r['cik']for t,r in v.items()};b={};m=lambda p,z:lambda*a,**q:(b.__setitem__(p,b.get(p,0)+1),z(*a,**q))[1]
 def d(j,y=None,l=0,captured=None,*a,**q):_req((C:=next((r for r in v.values()if r['cik']==j),None))is not None,'RANKER_UNBOUND_CIK_REFUSED');f,u=from_sec_json(f'https://data.sec.gov/api/xbrl/companyfacts/CIK{j:010d}.json',c=0.75);_req(isinstance(f,dict)and int(f.get('cik',-1))==j and(u['sha256']==C['source_sha256']),'RANKER_FACT_INPUT_NOT_EXACT');return f
 with contextlib.ExitStack()as n:
  n.enter_context(patch.multiple(rank,SERENITY=SERENITY_OUT,LEOPOLD=LEOPOLD_OUT,OUTPUT=RUN/'original_bottleneck.json'))
  for A in('serenity_excluded','company_lead','capture_score','layer_fund_weight','direction_factor','long_term_gate'):n.enter_context(patch.object(rank,A,m(A,getattr(rank,A))))
  g={'cik_index':lambda captured=None,*a,**q:e,'companyfacts':d,'sec_fundamentals':lambda t,j,f,*a,**q:strict_ranked_fund(t,j,v),'yahoo_data':lambda D,s=None,config_path=None,as_of=None,*a,**q:allowed_market_stub(D,v),'taiwan_monthly_revenue':lambda*a,**q:{},'cision_interim_revenue':lambda*a,**q:{},'nasdaq_consensus':lambda*a,**q:None,'usd_rate':lambda x,c=None,*a,**q:1.0 if x=='USD'else None,'news_momentum':lambda*a,**q:None}
  for k,z in g.items():n.enter_context(patch.object(rank,k,z))
  o=rank.build(None,B,with_news=False)
 return(o,b)
def step_bottleneck_v3():
 h=load_json(RUN/'eligible.json');e=load_json(RUN/'leopold_original.json');j=load_json(RUN/'serenity_original.json');n={x['ticker']:x for x in h['items']};a,g=rank_with_original_build(h['items']);k=a['top'];_req(len(k)>=20,'ORIGINAL_LAYER_SCREEN_QUALIFIED_BELOW_20');_req(not any((g.get(m,0)<=0 for m in('serenity_excluded','company_lead','capture_score','layer_fund_weight','long_term_gate'))),'ORIGINAL_SCREEN_METHOD_NOT_CALLED');c={};d=[]
 for i,b in enumerate(k[:20],1):_req((t:=b['symbol'])in n,'UNBOUND_ORIGINAL_RANKER_TOP_ISSUER');c[b['layer']]=c.get(b['layer'],0)+1;_req(c[b['layer']]<=rank.MAX_PER_LAYER or active_pool.load(CANDIDATE),'ORIGINAL_PER_LAYER_CAP_VIOLATED');l=b['score_parts'];_req(l.get('no_quote_method')=='B34_SEC_ONLY_EXPLICIT_NO_QUOTE_V1'and l.get('confirmation')is None and(l.get('size')is None)and(b.get('long_term_return')is None),'ORIGINAL_NO_QUOTE_BRANCH_NOT_APPLIED');d.append({**n[t],'rank':i,'score':b['score'],'scoring_version':'B33_ORIGINAL_BOTTLENECK_NO_QUOTE_NARROW_METHOD','original_layer':b['layer'],'original_archetype':b['archetype'],'original_score_parts':l,'original_lead_direction':b.get('direction_reason'),'last_price':None,'quote_date':None,'price_state':'NO_QUOTE','no_quote_branch_v1':True,'no_quote_method_disclosure':'B34 SEC-only NO_QUOTE: missing price gate explicitly replaced; price confirmation and market-cap size omitted; NOT original price-present strategy.','current_fact_is_market_quote':False,'price_disclosure':'No permitted quotes; price hard gate has a B33 explicit SEC-only exception; confirmation/size excluded.','market_scope':'SEC_ORIGINAL_LAYER_LISTED_US_ONLY','swedish_market_state':'PAUSED','swedish_disclosure':'No approved full Swedish venue prices or listings.','serenity_source_state':'NO_ALLOWED_SOURCE','leopold_source_state':e.get('refresh_status'),'original_layer_screen_passed':True})
 _req(len({r['ticker']for r in d})==20,'B33_RANKING_DUPLICATE');f={'schema':'B33_ORIGINAL_LAYER_SEC_CORE_TOP20_V1','computed_at':iso(),'qualification':'LOCAL_SEC_SECURED_CANDIDATE_NOT_PRODUCTION_QUALIFIED','published':False,'is_full_407_card_universe':False,'cohort_only':True,'price_status':'NO_QUOTE','swedish_status':'PAUSED','guidance_status':'GUIDANCE_NOT_VERIFIED','original_ranker_executed':True,'original_serenity_parser_executed':j['B33_source_disposition']=='NO_APPROVED_SOCIAL_SOURCE_ZERO_LEAD','original_leopold_build_executed':len(e.get('positions',[]))>0,'original_leopold_partial_disposition_preserved':e.get('refresh_status')=='PARTIAL','original_layer_count':len(a['industries']),'original_screen_method_calls':g,'original_pre_rank_scored_count':len(a['all_scores']),'original_excluded_count':len(a['excluded']),'original_layer_max_per_layer':rank.MAX_PER_LAYER,'ranking_order_sha256':sha(canon([r['ticker']for r in d])),**({'quarterly_coverage':h['quarterly_coverage']}if 'quarterly_coverage'in h else{}),'ranks':d};store_json(RUN/'original_bottleneck.json',a);store_json(RUN/'original_method-calls.json',{'schema':'B33_ORIGINAL_LAYER_METHOD_CALLS_V1','counts':g,'actual_leopold_positions':len(e['positions']),'leopold_refresh_status':e['refresh_status'],'serenity_source_status':'NO_ALLOWED_SOURCE','industry_layers':len(a['industries']),'original_scored':len(a['all_scores']),'original_excluded':len(a['excluded']),'original_top20':len(d),'max_per_layer_actual':max(c.values())if c else None});store_json(RUN/'top20-sec-core.json',f);return{'status':'OK','reason':'ORIGINAL_SERENITY_LEOPOLD_LAYER_SCREEN_NO_QUOTE','count':20,'original_screen_methods':sum(g.values()),'original_leopold_positions':len(e['positions']),'original_layer_count':len(a['industries']),'rights':'SEC_EDGAR_ORIGINAL_LAYER_ONLY','ranking_digest':f['ranking_order_sha256']}
def verify_b33():
 if verify_run()!=0:return 1
 c=load_json(RUN/'top20-sec-core.json');a=load_json(RUN/'original_method-calls.json');d=load_json(RUN/'leopold-original-proof.json');_req(len(c.get('ranks',[]))==20 and d['original_build_called']and(d['positions_verified']>=1)and(d['original_reconciliation']=='RECON_OK')and(a['original_top20']==20)and(a['industry_layers']>=1)and c['original_serenity_parser_executed']and c['original_ranker_executed'],'B33_ORIGINAL_METHODS_NOT_PROVED')
 for b in c['ranks']:_req(b.get('both_revenue_operands_sec_bound')and b.get('accession_crosschecked'),'B33_UNBOUND_RANKED_FACT');_req(b['last_price']is None and b['quote_date']is None,'B33_PRICE_WAS_FABRICATED');_req(b.get('original_score_parts',{}).get('no_quote_method')=='B34_SEC_ONLY_EXPLICIT_NO_QUOTE_V1','B33_NON_ORIGINAL_SCORE')
 print('B33_VERIFY OK original_serenity=1 original_leopold=1 original_ranker=1 accession_bound=20');return 0
HANDLERS={n:globals()[f'step_{n}']for n in STEPS_IN_ORDER}
def main(argv=None):
 if os.environ.get('B33_NETWORK_GUARD_ACTIVE')!='1':print('B33_MODEL_NETWORK_GUARD_REQUIRED');return 1
 if argv==['verify']or sys.argv[1:]==['verify']:
  try:return verify_b33()
  except SourceFailure as a:print('B33_VERIFY FAILED '+a.reason);return 1
 return B32_main(argv)
if __name__=='__main__':sys.exit(main())
