#!/usr/bin/env python3
import sys as _sys_p,pathlib as _pl_p;_sd_p=str(_pl_p.Path(__file__).resolve().parent);_sd_p in _sys_p.path or _sys_p.path.insert(0,_sd_p);import argparse,csv,http.client,io,json,math,os,re,ssl,statistics,sys,time,urllib.error,urllib.parse,urllib.request,xml.etree.ElementTree as ET;from collections import Counter;from datetime import date,datetime,timedelta,timezone;from pathlib import Path;from typing import Mapping;import core_primitives as cp,public_options_provider_gate as price_gate;from core_primitives import LSE_API,LSE_COMPONENT,atomic_write_bytes,finite_float,lse_rows,opener_for,parse_utc_iso,sha256_hex;ROOT=Path(__file__).resolve().parents[1];_5,_ac,_fc,_fl,_hm,_hn,_ho,_jo=(cp.pos_float,timezone.utc,math.isfinite,re.fullmatch,cp.parse_iso_day,cp.try_do,cp.parse_utc_iso,cp.sha256_hex);OUTPUT=Path(__file__).resolve().parents[1]/'data/cache/price_shards_latest.json';_d5=Path(__file__).resolve().parents[1]/'data/cache/identity_shards_latest.json';_d0='https://finance.yahoo.com/';_J={'JAPAN':{'TSE':'T'},'KOREA':{'KRX':'KS','KOSDAQ':'KQ'},'UK':{'LSE':'L'}};_a5={'JAPAN':2000,'KOREA':1200,'UK':300};_R=400;_c9={'JAPAN':'JPY','KOREA':'KRW','UK':'GBX'};_M=timedelta(days=5);SCHEMA='v213-price-shard-v1';_a0='Mozilla/5.0 (Windows NT 10.0; Win64; x64) InvestorIntelligence public price directory';FEEDS={'nasdaq-us-screener':('US','https://api.nasdaq.com/api/screener/stocks?tableonly=true&download=true'),'twse-day-all':('TAIWAN','https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL'),'tpex-daily-close':('TAIWAN','https://www.tpex.org.tw/openapi/v1/tpex_mainboard_daily_close_quotes'),'nasdaq-stockholm-main':('SWEDEN','https://api.nasdaq.com/api/nordic/screener/shares?category=MAIN_MARKET&tableonly=false&market=STO'),'nasdaq-stockholm-first-north':('SWEDEN','https://api.nasdaq.com/api/nordic/screener/shares?category=FIRST_NORTH&tableonly=false&market=STO'),'euronext-equities':('EUROPE','https://live.euronext.com/en/pd_es/data/stocks/download?mics=dm_all_stock&initialLetter=&fe_type=csv&fe_decimal_separator=.&fe_date_format=d%2Fm%2FY'),'lse-main-market':('UK','https://api.londonstockexchange.com/api/v1/components/refresh#markets=MAINMARKET'),'lse-aim':('UK','https://api.londonstockexchange.com/api/v1/components/refresh#markets=AIM')};_c0='https://api.nasdaq.com/api/screener/stocks?tableonly=true&limit=1';OPTIONAL_FEEDS={'lse-main-market','lse-aim'};MINIMUM_ROWS={'nasdaq-us-screener':3000,'twse-day-all':800,'tpex-daily-close':600,'nasdaq-stockholm-main':250,'nasdaq-stockholm-first-north':150,'euronext-equities':800,'lse-main-market':800,'lse-aim':400};_y={'Euronext Paris':'EURONEXT PARIS','Euronext Growth Paris':'EURONEXT PARIS','Euronext Amsterdam':'EURONEXT AMSTERDAM','Euronext Brussels':'EURONEXT BRUSSELS','Euronext Growth Brussels':'EURONEXT BRUSSELS','Euronext Milan':'BORSA ITALIANA','Euronext Growth Milan':'BORSA ITALIANA'};_d6={m:i for i,m in enumerate(tuple('Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split()),1)};PriceShardError=type('PriceShardError',(RuntimeError,),{});_try=cp.try_call;_req=cp.req;_rj=cp.rjson;_jd=cp.compact_json;write_cache_atomic=lambda path,doc:cp.atomic_write_bytes(path,_jd(doc).encode(),fsync_dir=False);lse_post=lambda url:cp.lse_post(url,_a0)
def http_get(url):
 if url.startswith(LSE_API):return lse_post(url)
 for a in range(3):
  try:
   with opener_for(url)(urllib.request.Request(url,headers={'User-Agent':_a0,'Accept':'application/json, text/csv, */*'}),timeout=120)as r:return r.read()
  except http.client.IncompleteRead as b:
   if a!=2:time.sleep(3)
   else:raise b
number=lambda value:finite_float(str(value if value is not None else '').replace('$','').replace(',','').replace('%','').strip(),allow_str=True);_e1=lambda v:f'{int(m.group(1))+1911:04d}-{m.group(2)}-{m.group(3)}'if(m:=_fl('(\\d{2,3})(\\d{2})(\\d{2})',str(v or '').strip()))else None;_X=lambda b,a:None if b is None or a is None or b-a<=0 else round(a/(b-a)*100,3);_T=lambda a:f'{m.group(3)}-{_d6[m.group(1)]:02d}-{int(m.group(2)):02d}'if(m:=re.search('([A-Z][a-z]{2})\\s+(\\d{1,2}),\\s+(\\d{4})',str(a or '')))and m.group(1)in _d6 else None
def parse_feed(feed,raw,retrieved,asof_hint=None):
 if feed=='nasdaq-us-screener':b=json.loads(raw.decode())['data'];g=_T(b.get('asOf')or b.get('asof')or '')or asof_hint;return{f:[d,number(r.get('pctchange')),g,'USD']for r in b['rows']if(f:=str(r.get('symbol')or '').strip().upper().replace('/','.').replace('^','-'))and(d:=number(r.get('lastsale')))and(d>0)}
 if feed in('twse-day-all','tpex-daily-close'):l,j=('Code','ClosingPrice')if feed=='twse-day-all'else('SecuritiesCompanyCode','Close');return{str(r[l]).strip():[a,_X(a,number(r.get('Change'))),_e1(r.get('Date')),'TWD']for r in json.loads(raw.decode())if r.get(l)and(a:=number(r.get(j)))and(a>0)}
 if feed.startswith(('nasdaq-stockholm','lse-')):k,n,j,h,m,c,i=(json.loads(raw.decode())['data']['instrumentListing']['rows'],'symbol','lastSalePrice','percentageChange','assetClass','SHARES','SEK')if feed.startswith('nasdaq-stockholm')else(lse_rows(raw),'tidm','lastprice','percentualchange','category','EQUITY','GBX');return{f:[d,number(r.get(h)),None,str(r.get('currency')or i)]for r in k if(f:=str(r.get(n)or '').strip().upper())and(d:=number(r.get(j)))and(d>0)and(str(r.get(m)or c).upper()==c)}
 return{f'{_y[r[3]]}|{r[2].strip().upper()}':[d,None,f'{e.group(3)}-{e.group(2)}-{e.group(1)}'if(e:=_fl('(\\d{2})/(\\d{2})/(\\d{4})',r[14].strip()[:10]))else None,r[4].strip()or 'EUR']for r in csv.reader(io.StringIO(raw.decode('utf-8-sig','replace')),delimiter=';')if len(r)>=15 and r[3]in _y and r[2].strip()and(d:=(number(r[13])or number(r[8])))and(d>0)}if feed=='euronext-equities'else{}
def build(fetch=http_get,now=None):
 now=now or datetime.now(_ac);f=now.strftime('%Y-%m-%dT%H:%M:%SZ');e={};c=[];b=[]
 for a,(i,m)in FEEDS.items():
  h=b if a in OPTIONAL_FEEDS else c
  try:l=fetch(m);j=_try(lambda:_T(json.loads(fetch(_c0).decode())['data'].get('asof')or ''))if a=='nasdaq-us-screener'else None;d=parse_feed(a,l,f,j)
  except Exception as n:h.append(f'{a}:{type(n).__name__}');continue
  if len(d)<MINIMUM_ROWS[a]:h.append(f'{a}:TOO_SMALL:{len(d)}')
  else:
   g=e.setdefault(i,{'schema':SCHEMA,'market':i,'generated_at':f,'sources':[],'rows':{}});o=len(g['sources']);g['sources'].append({'id':a,'url':m,'retrieved_at':f,'sha256':sha256_hex(l),'rows':len(d)})
   for k,r in d.items():g['rows'].setdefault(k,[*r,o])
 for a in[*c,*b]:e.pop(FEEDS[a.split(':',1)[0]][0],None)
 _req(e,'PRICE_FEEDS_ALL_FAILED '+','.join([*c,*b]),PriceShardError);return{'schema':SCHEMA,'generated_at':f,'failed':c,'skipped_optional_feeds':b,'shards':e}
def yahoo_symbols(identity=_d5):
 d={m:{}for m in _J};a={}
 for g in _rj(identity)['symbol_shards'].values():
  for r in g['rows']:a.setdefault((r[1],r[0]),[]).append(r)
 for(c,e),f in a.items():
  if(b:=_J.get(f[0][2],{}).get(c))and len({r[2]for r in f})==1 and all((r[6]=='COMMON_STOCK' for r in f)):d[f[0][2]][f'{e}.{b}']=e
 return d
def yahoo_shard(market,symbols,now,download=None):
 if download is None:k=__import__('yfinance');download=k.download
 g=now.strftime('%Y-%m-%dT%H:%M:%SZ');j=_c9[market];a={};e=sorted(symbols)
 for c in(e[i:i+_R]for i in range(0,len(e),_R)):(d:=_try(lambda b=c:download(b,period='7d',interval='1d',group_by='column',threads=True,progress=False,auto_adjust=False)['Close']))is None or[((f:=(float(s.iloc[-2])if len(s)>1 else None)),a.__setitem__(symbols[y],[round(h,4),round((h/f-1)*100,3)if f else None,str(s.index[-1].date()),j,0]))for y in c if y in getattr(d,'columns',[])and(not(s:=d[y].dropna()).empty)and((h:=float(s.iloc[-1]))>0)]
 return{'schema':SCHEMA,'market':market,'generated_at':g,'sources':[{'id':'yahoo-daily-close','url':_d0,'retrieved_at':g,'sha256':sha256_hex(json.dumps(a,sort_keys=True)),'rows':len(a)}],'rows':a}if len(a)>=_a5[market]else None
def main(argv=None):
 p=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
 for k,t,d in(('--output',Path,OUTPUT),('--if-older-than-hours',float,0.0),('--yahoo-every-hours',float,20.0)):p.add_argument(k,type=t,default=d)
 c=p.parse_args(argv);g=datetime.now(_ac);h=lambda d:(g-parse_utc_iso(d['generated_at'])).total_seconds()/3600;e=_try(lambda:_rj(c.output));i=_try(lambda:h(e))if e is not None else None
 if i is not None and i<c.if_older_than_hours:print(json.dumps({'status':'SKIPPED_FRESH','age_hours':round(i,1)}));return 0
 try:a=build(now=g)
 except PriceShardError as n:print(json.dumps({'status':'FAILED','error':str(n)}));return 1
 for f,l in(_try(yahoo_symbols)or{}).items():
  if not f in a['shards']and(not((j:=_try(lambda m=f:h(((e or{}).get('shards')or{}).get(m))))is not None and j<c.yahoo_every_hours)):
   if(o:=yahoo_shard(f,l,g)):a['shards'][f]=o
   else:a['failed'].append(f'yahoo-{f.lower()}:TOO_SMALL')
 for m,s in((e or{}).get('shards')or{}).items():
  if _try(lambda s=s:g-parse_utc_iso(s['generated_at'])<=_M,False):a['shards'].setdefault(m,s)
 if(b:=max((len(_jd(o).encode())for o in a['shards'].values())))>1900000:print(json.dumps({'status':'FAILED','error':f'PRICE_SHARD_TOO_LARGE {b}'}));return 1
 write_cache_atomic(c.output,a);print(json.dumps({'status':'OK','markets':{m:len(s['rows'])for m,s in a['shards'].items()},'failed':a['failed'],'skipped_optional_feeds':a['skipped_optional_feeds'],'largest_shard_bytes':b}));return 0 if not a['failed']else 2
_e5=ROOT/'config'/'listing-lineage-v1.json';KINDS=('SPINOFF','RESUMPTION','IPO','NEW_EQUITY');_d4=('kind','event_date','regular_way_start','related_entity');_U=('kind','event_date','regular_way_start');_r=60;_x=7;_L=365;_D=730;_b9=4;_e2=re.compile('^[A-Z0-9][A-Z0-9.\\-]{0,11}$');_g=_hm;_l=cp.finite_float;_e4=lambda v,b,a:v if isinstance(v,str)and b<=len(v.strip())<=a else None
def _b4(d):
 if not isinstance(d,dict)or d.get('kind')not in KINDS or(l:=_g(d.get('event_date')))is None or((h:=_g(d.get('regular_way_start')))is None)or(not timedelta(0)<=h-l<=timedelta(days=_r))or((g:=d.get('related_entity')),g is not None if d['kind']=='IPO'else not isinstance(g,dict)or not _e4(g.get('name'),1,80)or((i:=g.get('symbol'))is not None and(not(isinstance(i,str)and _e2.match(i)))))[-1]:return
 f=None if d['kind']=='IPO'else{'name':g['name'].strip(),'symbol':i}
 if not isinstance((a:=d.get('sources')),list)or not 1<=len(a)<=_b9 or any((not isinstance(s,dict)or not(isinstance((j:=s.get('url')),str)and j.startswith('https://')and(len(j)<=400))or _g(s.get('published_at'))is None or(not _e4(s.get('evidence'),10,400))or(not isinstance((k:=s.get('claims')),list))or(not k)or any((c not in _d4 for c in k))for s in a)):return
 b=[{'url':s['url'],'published_at':s['published_at'],'claims':sorted(set(s['claims']),key=_d4.index),'evidence':s['evidence'].strip()}for s in a];e={c for s in a for c in s['claims']};return None if not set(_U)<=e or(f is not None and 'related_entity'not in e)else{'kind':d['kind'],'event_date':d['event_date'],'regular_way_start':d['regular_way_start'],'related_entity':f,'sources':b}
def load(path=None):return(lambda a:(_req(a.get('schema_version')==1 and isinstance(a.get('listings'),dict),'LISTING_LINEAGE_SCHEMA'),{b:d if(d:=_b4(c))is not None else(_ for _ in()).throw(ValueError(f'LISTING_LINEAGE_RECORD {b}'))for b,c in a['listings'].items()})[1])(_rj(path or _e5))
request_start=lambda asof,years=3:_hn(lambda:asof.replace(year=asof.year-years),lambda:asof.replace(year=asof.year-years,day=28),ValueError);_d1=lambda a,b,days:_try(lambda:_l((b/a)**(365.25/days)-1),exc=(OverflowError,ZeroDivisionError))if _fc(a)and _fc(b)and(a>0)and(b>0)and(days>=_L)else None;_d2=lambda a,requested_from:(lambda f,w:f is not None and w is not None and((f-w).days>_x))(_g(a),_g(requested_from))
def long_term_returns(bars,lineage,requested_from):
 f=sorted(((d,float(c))for d,c in bars if isinstance(c,(int,float))and _fc(float(c))and(float(c)>0)));h=_g(lineage['regular_way_start'])if lineage else None;a=[(d,c)for d,c in f if h is None or d>=h];g={'history_start':str(f[0][0])if f else None,'history_request_start':str(requested_from),'lineage':lineage or{'kind':'UNKNOWN'},'ret_6m':None,'ret_1y':None,'cagr_2y':None,'cagr_listed':None,'cagr_listed_start':None,'cagr_listed_span_days':None,'long_term_basis':'UNAVAILABLE','history_truncated':_d2(str(f[0][0])if f else None,str(requested_from))}
 if not a:return g
 b=a[0][0];e=a[-1][0];i=a[-1][1];g.update(asof=str(e),price=i)
 for n,j in(('ret_6m',182),('ret_1y',365),('ret_2y',_D)):g[n]=_try(lambda:_l(i/l-1),exc=(OverflowError,ZeroDivisionError))if(l:=next((c for d,c in reversed(a)if d<=e-timedelta(days=j)),None))and(e-b).days>=j-5 else None
 k=g.pop('ret_2y');g['cagr_2y']=_try(lambda:_l((1+k)**0.5-1),exc=(OverflowError,ZeroDivisionError))if k is not None and k>-1 else None
 if g['cagr_2y']is not None:g['long_term_basis']='TWO_YEAR'
 else:h is not None and b==h and((o:=_d1(a[0][1],i,(m:=(e-b).days)))is not None)and g.update(cagr_listed=o,cagr_listed_start=str(b),cagr_listed_span_days=m,long_term_basis='SINCE_REGULAR_WAY')
 return g
BASES_Q=tuple('TotalRevenue OperatingRevenue GrossProfit NetIncome OperatingIncome PretaxIncome FreeCashFlow OperatingCashFlow CapitalExpenditure EBITDA TotalDebt CashAndCashEquivalents StockholdersEquity AccountsReceivable OrdinarySharesNumber Inventory CurrentDeferredRevenue TotalAssets CurrentDebt LongTermDebt InterestExpense StockBasedCompensation RepurchaseOfCapitalStock CashDividendsPaid Goodwill OtherIntangibleAssets'.split());BASES_A=tuple('TotalRevenue OperatingRevenue GrossProfit NetIncome OperatingIncome PretaxIncome FreeCashFlow EBITDA TotalDebt CashAndCashEquivalents StockholdersEquity AccountsReceivable OrdinarySharesNumber Inventory CurrentDeferredRevenue TotalAssets OperatingCashFlow CapitalExpenditure CurrentDebt LongTermDebt InterestExpense StockBasedCompensation RepurchaseOfCapitalStock CashDividendsPaid Goodwill OtherIntangibleAssets'.split());TYPES=tuple(('quarterly'+b for b in BASES_Q))+tuple(('annual'+b for b in BASES_A))+tuple((p+b for b in('NonCurrentDeferredRevenue','NetIncomeContinuousOperations','NetIncomeDiscontinuousOperations','CashFlowFromContinuingOperatingActivities','IssuanceOfCapitalStock')for p in('quarterly','annual')))+tuple(('trailing'+b for b in('OperatingRevenue','GrossProfit','OperatingIncome','NetIncome','OperatingCashFlow','FreeCashFlow')));URL='https://query1.finance.yahoo.com/ws/fundamentals-timeseries/v1/finance/timeseries/{symbol}?symbol={symbol}&type={types}&period1={p1}&period2={p2}&merge=false';NON_SEC_SUFFIXES=tuple((s for s,m in cp.markets_registry().items()if m['non_sec']));url_for,url_windows_for=(lambda symbol,p1,p2:URL.format(symbol=urllib.parse.quote(symbol,safe=''),types=','.join(TYPES),p1=p1,p2=p2),lambda symbol,now_ts:(url_for(symbol,now_ts-8*365*86400,now_ts-487*86400),url_for(symbol,now_ts-4*365*86400,now_ts)))
def fetch_multi_window(symbol,now_ts,fetch_fn,limiter=None):
 b={};a=None
 for d in(u for u in url_windows_for(symbol,now_ts)if(limiter.acquire()if limiter is not None else None,True)):
  try:b=merge_series(b,parse(fetch_fn(d)))
  except Exception as c:a=c
 if b:return b
 raise a if a is not None else ValueError('NO_REVENUE_ROWS')
def parse(raw):
 a={}
 for e in json.loads(raw.decode())['timeseries']['result']or[]:
  for b in TYPES:
   if(c:=[{'asOfDate':i['asOfDate'],'currencyCode':i.get('currencyCode'),'reportedValue':{'raw':float(i['reportedValue']['raw'])}}for i in e.get(b)or[]if i and isinstance((i.get('reportedValue')or{}).get('raw'),(int,float))and(not isinstance(i['reportedValue']['raw'],bool))]):a[b]=sorted(c,key=lambda r:r['asOfDate'])
 for d,s in(('quarterlyTotalRevenue','quarterlyOperatingRevenue'),('annualTotalRevenue','annualOperatingRevenue')):
  if not a.get(d)and a.get(s):a[d]=a[s]
 _req(any((r['reportedValue']['raw']>0 for k in('quarterlyTotalRevenue','annualTotalRevenue','trailingOperatingRevenue')for r in a.get(k,[]))),'NO_REVENUE_ROWS');return a
def merge_series(old,new,max_quarters=20,max_annuals=8):return{b:[a[d]for d in sorted(a)[-(max_quarters if b.startswith('quarterly')else max_annuals):]]for b in sorted(set((old or{}).keys())|set(new.keys()))if(a:={str(r['asOfDate']):r for g in((old or{}).get(b)or(),new.get(b)or())for r in g if isinstance(r,dict)and r.get('asOfDate')})}
_a8=ROOT/'config'/'option-adr-map-v1.json';_O=ROOT/'data'/'cache'/'v21'/'company_tickers_exchange.json';_a3=ROOT/'data'/'cache'/'v3'/'companyfacts';_w='v346-prices-fx-v1';SHARD_SCHEMA='v213-price-shard-v1';PROVIDER_ID='yahoo_finance_daily_prices';_q='Yahoo Finance adjusted daily close (unofficial)';T05_USER_AGENT='InvestorIntelligence/12.0.0 (+public-research)';YAHOO_USER_AGENT='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36';_ua_for_url=lambda url:YAHOO_USER_AGENT if(urllib.parse.urlsplit(str(url)).hostname or '').lower().endswith('.yahoo.com')else T05_USER_AGENT;BENCHMARKS=('QQQ','SOXX');TARGET_CURRENCIES=tuple('TWD KRW JPY EUR SEK CAD GBP HKD AUD CHF INR SGD DKK NOK ISK CNY BRL NZD MXN ZAR ILS MYR IDR THB PLN SAR'.split());_h='https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml';_b0='http://www.ecb.int/vocabulary/2002-08-01/eurofxref';_z='https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?period1={period1}&period2={period2}&interval=1d&events=div%2Csplits';_b1='https://query1.finance.yahoo.com/v8/finance/chart/{pair}?range=5d&interval=1d';_n=0.55;_b8=3;_j=(1.0,2.0);_i=0.6;_B=100000;MAX_CACHE_AGE=timedelta(days=4);COMPATIBLE_PRICE_MARKETS=tuple('US TAIWAN SWEDEN EUROPE JAPAN KOREA UK HK CANADA'.split());SUFFIX_MARKET_CURRENCY={s:(m.get('price_market',m['market']),m.get('quote_ccy')or m['ccy'])for s,m in cp.markets_registry().items()};SHARES_TAGS=(('dei','EntityCommonStockSharesOutstanding','common_shares'),('us-gaap','CommonStockSharesOutstanding','common_shares'),('ifrs-full','NumberOfSharesIssued','common_shares'),('us-gaap','WeightedAverageNumberOfDilutedSharesOutstanding','diluted_weighted_average'));_a4=(2,3,4,5,10);_e0=lambda:cp.utc_now(floor_sec=True);_iso=cp.utc_iso;_K=_jo;_a1=lambda e,d,n:None if len((f:=[c for c in e[-(n+1):]]))<n+1 or any((not(isinstance(c,(int,float))and(not isinstance(c,bool))and(c>0))for c in f))else round(statistics.stdev([math.log(b/a)for a,b in zip(f,f[1:])])*math.sqrt(d)*100.0,1);SUBUNIT_CCY={'GBX':'GBP','ZAC':'ZAR','ILA':'ILS'}
def normalize_quote_currency(raw,fallback='USD'):return 'GBX'if(s:=str(raw if raw is not None and str(raw).strip()else fallback).strip())in('GBp','GBx','GBX')else s.upper()
def symbol_market_currency(symbol):return SUFFIX_MARKET_CURRENCY.get('.'+a.rsplit('.',1)[1],('US','USD'))if '.'in(a:=symbol.strip().upper())else('US','USD')
def _a7(b):a=__import__('core_primitives');return a.symbols(b)
def load_adr_map(path=_a8):
 c={}
 for a,b in sorted((_rj(path).get('listings')or{}).items()):
  if(e:=str(b['adr']).strip().upper())and(d:=_5(b['ratio']))is not None:c[e]={'listing':a,'ratio':d,'name_zh':b.get('name_zh'),'all_listings':[*c.get(e,{}).get('all_listings',[]),a]}
 return c
class RateLimiter:
 def __init__(self,min_interval=_n,*,monotonic_fn=time.monotonic,sleep_fn=time.sleep):self.min_interval,self._monotonic,self._sleep,self._last=(max(0.0,float(min_interval)),monotonic_fn,sleep_fn,None)
 def wait(self):a=self._monotonic();self._last=(self._sleep(b),self._monotonic())[1]if self._last is not None and(b:=(self.min_interval-(a-self._last)))>0 else a;return
def default_http_fetch(url,*,timeout=30.0):
 with urllib.request.urlopen(((b:=ssl.create_default_context()),_try(lambda:b.load_verify_locations(cafile=__import__('certifi').where()),None,ImportError),urllib.request.Request(url,headers={'User-Agent':_ua_for_url(url),'Accept':'application/json, application/xml, text/xml, */*'}))[-1],timeout=timeout,context=b)as a:return(a.read(),a.headers.get('Content-Type','application/octet-stream'))
_yahoo_failover_url=lambda url,attempt:url if attempt<=0 or attempt%2==0 else url.replace('https://query1.finance.yahoo.com/','https://query2.finance.yahoo.com/',1)if url.startswith('https://query1.finance.yahoo.com/')else url.replace('https://query2.finance.yahoo.com/','https://query1.finance.yahoo.com/',1)if url.startswith('https://query2.finance.yahoo.com/')else url
def _m(i,d,h,*,c=_b8,e=time.sleep):
 b=None
 for f in(a for a in range(max(1,c))if(a and e(_j[min(a-1,len(_j)-1)]),h.wait())):
  try:return d(_yahoo_failover_url(i,f))
  except urllib.error.HTTPError as g:b=g;g.code in(400,401,403,404,410)and(_ for _ in()).throw(g)
  except(urllib.error.URLError,TimeoutError,http.client.HTTPException,OSError)as g:b=g
 assert b is not None;raise b
def _I(f):_req('<!DOCTYPE'not in(d:=f.decode()).upper()and '<!ENTITY'not in d.upper(),'ECB_XML_DTD_FORBIDDEN');_req((a:=next((i for i in ET.fromstring(d).iter(f'{{{_b0}}}Cube')if i.attrib.get('time')),None))is not None,'ECB_XML_DATE_MISSING');b=str(a.attrib['time']).strip();date.fromisoformat(b);c={'EUR':1.0,**{e:g for h in a if _fl('[A-Z]{3}',(e:=h.attrib.get('currency','').strip().upper()))and(g:=_5(h.attrib.get('rate','').strip(),allow_str=True))}};_req('USD'in c,'ECB_XML_USD_MISSING');return(b,c)
def sync_fx_to_pit_store(fx_doc,*,pit_conn=None,db_path=None):
 if not isinstance((d:=(((fx_doc.get('fx')if isinstance(fx_doc.get('fx'),Mapping)else fx_doc)or{}).get('rates')if isinstance(fx_doc,Mapping)else None)),Mapping)or(pit_conn is None and db_path is None)or(not(e:=[{'ccy':str(c).upper(),'rate_date':a['as_of'],'usd_per_unit':a['usd_per_unit'],'source_id':str(a.get('source')or 't05_fx')}for c,a in d.items()if isinstance(a,Mapping)and cp.canonical_day(a.get('as_of'))and(_5(a.get('usd_per_unit'))is not None)])):return 0
 import global_universe as gps;b=pit_conn if pit_conn is not None else gps.connect(db_path)
 try:return gps.upsert_fx_daily(b,e)
 finally:pit_conn is None and gps.close_safely(b)
def _W(*,t,j,n,g=TARGET_CURRENCIES,l=time.sleep,k=None):
 i=_iso(t);d={'USD':{'usd_per_unit':1.0,'as_of':t.date().isoformat(),'source':'identity','source_url':None}};h={};e=None;f=None;b={};a=None
 try:
  a,b=_I(_m(_h,j,n,e=l)[0])
  if e is None and 'USD'in b:e=b['USD'];f=a;d['EUR']={'usd_per_unit':round(e,8),'as_of':a,'source':'eu_ecb_eurofxref_daily','source_url':_h}
 except Exception as r:h['ecb_daily_xml']=type(r).__name__
 _5(e)and b and(o:=_5(b.get('USD',e)))and[d.__setitem__(m,{'usd_per_unit':o/u,'as_of':a or f,'source':'eu_ecb_fx_reference_cross','source_url':_h})for m in sorted(set(g)|set(b))if m not in d and(u:=_5(b.get(m)))]
 for m in(c for c in g if c not in d):
  try:
   q=f'{m}USD=X'
   if(p:=_s(_m(_b1.format(pair=urllib.parse.quote(q,safe='')),j,n,e=l)[0])['bars']):d[m]={'usd_per_unit':round(p[-1][1],10),'as_of':p[-1][0].isoformat(),'source':'yahoo_fx_fallback_unofficial','source_url':f'https://finance.yahoo.com/quote/{q}'}
   else:h[m]='YAHOO_FX_EMPTY'
  except Exception as r:h[m]=type(r).__name__
 s={'base':'USD','generated_at':i,'ecb_as_of':f or a,'rates':d,'errors':h}
 if k is not None:sync_fx_to_pit_store(s,pit_conn=k)
 return s
def _s(m):
 e=(json.loads(m.decode()).get('chart')or{}).get('result')or[];_req(e and isinstance(e[0],dict),'YAHOO_CHART_EMPTY');h=e[0];f=h.get('timestamp')or[];l=h.get('indicators')or{};b=(l.get('adjclose')or[{}])[0].get('adjclose');a=(l.get('quote')or[{}])[0].get('close');_req(b is not None,'ADJUSTED_HISTORY_UNAVAILABLE');_req(len(f)==len(b)and len(f)<=4096,'MARKET_HISTORY_BOUND');g={};c=0
 for i,n in enumerate(f):
  if(j:=(_5(b[i])if type(n)is int else None))is None:c=c+1
  else:g.__setitem__(datetime.fromtimestamp(n,_ac).date(),(j,_5(a[i])if isinstance(a,list)and i<len(a)else None))
 return{'meta':h.get('meta')or{},'bars':[(d,v[0],v[1])for d,v in sorted(g.items())],'splits':{datetime.fromtimestamp(k['date'],_ac).date():{'date':datetime.fromtimestamp(k['date'],_ac).date().isoformat(),'numerator':k.get('numerator'),'denominator':k.get('denominator'),'splitRatio':k.get('splitRatio')}for k in(((h.get('events')or{}).get('splits')or{}).values()if isinstance((h.get('events')or{}).get('splits'),dict)else[])if isinstance(k,dict)and type(k.get('date'))is int},'missing_bars':c}
_td=lambda a,b:sum((1 for i in range(1,abs((b-a).days)+1)if(min(a,b)+timedelta(days=i)).weekday()<5));_d9=lambda r,a:(lambda n,d:bool(n and d)and any((abs(r/x-1.0)<=0.05 for x in(n/d,d/n))))(_5(a.get('numerator')),_5(a.get('denominator')));_S=lambda r:any((abs(r/k-1.0)<=0.03 or abs(r*k-1.0)<=0.03 for k in _a4))
def _E(g,j,b,d=False):
 f=[];a=[];m=lambda l,h,v,w,k:{'reason':l,'date':h.isoformat(),'adj_move_pct':round(v*100.0,2),'raw_move_pct':round(w*100.0,2),'split_event':k}
 for i in range(1,len(g)):
  (_,o,q),(h,n,p)=(g[i-1],g[i]);c=abs(n/o-1.0);e=abs(p/q-1.0)if q and p else abs(n/o-1.0);k=next((s for u,s in j.items()if _td(h,u)<=2),None);r=_S(n/o)
  if(c>b or(k and(_S(n/o)or _d9(n/o,k))))and(k or not d):return(m('SPLIT_UNADJUSTED_OUTLIER'if k else 'OUTLIER_MOVE_GT_60PCT_NO_SPLIT',h,c,e,k),f,a)
  if d and r and(not k):f.append({'date':h.isoformat(),'move_pct':round((p/q-1.0 if e>=c and q and p else n/o-1.0)*100.0,2),'suspect_split':True});continue
  if max(c,e)<=b:continue
  if e>b and c<=b and k:a.append(k);continue
  if not d:return(m('OUTLIER_MOVE_GT_60PCT_NO_SPLIT',h,c,e,None),f,a)
  f.append({'date':h.isoformat(),'move_pct':round((p/q-1.0 if e>=c and q and p else n/o-1.0)*100.0,2)})
 if g:t={s['date']for s in a};a+=[k for u,k in sorted(j.items())if g[0][0]<=u<=g[-1][0]and k['date']not in t]
 return(None,f,a)
_P=lambda c,b,a=_i:(lambda q,_,v:(q,v))(*_E(c,b,a));assess_outliers=lambda bars,splits,threshold=_i:_E(bars,splits,threshold,True)
def mask_jump_windows(metrics,jumps):
 a=dict(metrics);b=[str(j['date'])for j in jumps]
 for k in('ret_6m','ret_1y','ret_2y'):
  if(e:=a.get(k+'_start'))is not None and any((e<=d for d in b)):a.update({k:None})
 a['cagr_2y']=None if a.get('ret_2y')is None else a.get('cagr_2y');a['max_drawdown_12m']=None if a.get('drawdown_start')is not None and any((a['drawdown_start']<=d for d in b))else a.get('max_drawdown_12m');c=max(jumps,key=lambda j:str(j['date']));a['outlier_note']=f"含 {c['date']} 單日 {c['move_pct']:+.0f}%{(f' 等 {len(jumps)} 次跳動'if len(jumps)>1 else '')}，已查核"+('（疑似未還原分割，無分割事件佐證）'if c.get('suspect_split')else '');return a
def _a(n,*,h=None,g=None):
 b=[(d,a)for d,a,_ in n];r={'asof':None,'price':None,'previous_close':None,'change_pct':None,'ret_6m':None,'ret_6m_start':None,'ret_1y':None,'ret_1y_start':None,'ret_2y':None,'ret_2y_start':None,'cagr_2y':None,'max_drawdown_12m':None,'drawdown_start':None,'long_term_basis':'UNAVAILABLE'}
 if not b:return r
 e,f=b[-1];u=long_term_returns(b,h,g or request_start(e,years=3));E=_g(h['regular_way_start'])if h else None
 if not(q:=[(d,c)for d,c in b if E is None or d>=E]):return r
 def j(days):return w[-1]if(w:=[(d,c)for d,c in q if d<=e-timedelta(days=days)])and(e-q[0][0]).days>=days-5 else None
 z=j(182);m=j(365);t=j(730);D,y,s=(_l(f/a[1]-1.0)if a else None for a in(z,m,t));p=_l((1.0+s)**0.5-1.0)if s is not None and s>-1.0 else None;o=None;i=None
 if m and 360<=(e-m[0]).days<=370:
  i=m[0].isoformat();l=0.0;k=0.0
  for d,c in(x for x in q if x[0]>=m[0]):l=max(l,c);k=min(k,(c-l)/l)if l>0 else k
  o=round(k,6)
 A=n[-1][2];C=n[-2][2]if len(n)>=2 else None;B=A if A is not None else f;v=C if A is not None and C is not None else b[-2][1]if len(b)>=2 else None;return{'asof':e.isoformat(),'price':round(B,6),'adjusted_close':round(f,6),'previous_close':round(v,6)if v is not None else None,'change_pct':round((B/v-1.0)*100.0,3)if v and v>0 else None,'ret_6m':round(D,6)if D is not None else None,'ret_6m_start':z[0].isoformat()if z else None,'ret_1y':round(y,6)if y is not None else None,'ret_1y_start':m[0].isoformat()if m else None,'ret_2y':round(s,6)if s is not None else None,'ret_2y_start':t[0].isoformat()if t else None,'cagr_2y':round(p,6)if p is not None else None,'max_drawdown_12m':o,'drawdown_start':i,'long_term_basis':u['long_term_basis'],'history_start':u['history_start'],'history_request_start':u['history_request_start']}
def extract_sec_dei_shares(facts):return next(({'shares':a[2],'asof':a[0],'filed':a[1],'tag':f'{f}:{e}','basis':c,'source':'SEC_EDGAR_DEI'}for f,e,c in SHARES_TAGS if(a:=max(((g,d,h)for r in((b.get(f)or{}).get(e)or{}).get('units',{}).get('shares')or[]if isinstance(r,Mapping)and(h:=_5(r.get('val')))and cp.canonical_day((g:=str(r.get('end')or '')))and cp.canonical_day((d:=str(r.get('filed')or '')))),default=None))),None)if isinstance((b:=facts.get('facts')),Mapping)else None
_C=lambda e,*,a=_O,b=_a3:{}if not a.is_file()or not b.is_dir()or(d:=_try(lambda:{f:h for h,f,_,_ in cp.iter_sec_tickers(_rj(a))},exc=(OSError,ValueError,KeyError,TypeError)))is None else{f.upper():g for f in e if(c:=d.get(f.upper()))is not None and(i:=(b/f'CIK{c:010d}.json')).is_file()and(g:=_try(lambda i=i:extract_sec_dei_shares(_rj(i)),exc=(OSError,ValueError)))}
def compute_market_cap(price_local,fx_usd_per_unit,shares_info,*,adr_ratio=None):
 if price_local is None or(a:=(_5(shares_info.get('shares'))if shares_info else None))is None:return{'market_cap_local':None,'market_cap_usd':None,'shares':None,'effective_shares':None,'shares_source':None,'adr_ratio':adr_ratio}
 c=str(shares_info.get('basis')or 'common_shares');d=a/adr_ratio if adr_ratio is not None and adr_ratio>0 and(adr_ratio!=1.0)and(c!='ads')else a;b=round(price_local*d,2);return{'market_cap_local':b,'market_cap_usd':round(b*fx_usd_per_unit,2)if _5(fx_usd_per_unit)else None,'shares':a,'effective_shares':d,'shares_asof':shares_info.get('asof'),'shares_basis':c,'shares_source':shares_info.get('source')or shares_info.get('tag'),'adr_ratio':adr_ratio}
def collect_prices_fx(*,now=None,symbols=None,fetch_fn=default_http_fetch,shares_map=None,lineage_map=None,adr_map=None,min_interval=_n,monotonic_fn=time.monotonic,sleep_fn=time.sleep,root=ROOT,pit_conn=None,deadline=None):
 i=(now or _e0()).astimezone(_ac).replace(microsecond=0);_req(price_gate.price_provider_admitted(PROVIDER_ID,root,today=i.date()),'YAHOO_PRICES_PROVIDER_NOT_ADMITTED',price_gate.PublicPricesProviderError);G=RateLimiter(min_interval,monotonic_fn=monotonic_fn,sleep_fn=sleep_fn);y=list(symbols)if symbols is not None else _a7(root);T=dict(adr_map)if adr_map is not None else load_adr_map(root/'config'/'option-adr-map-v1.json');lineage_map=_try(lambda:load(root/'config'/'listing-lineage-v1.json'),{})if lineage_map is None else lineage_map;u=_C(y,a=root/'data'/'cache'/'v21'/'company_tickers_exchange.json',b=root/'data'/'cache'/'v3'/'companyfacts')
 if shares_map:u.update({k.upper():dict(v)for k,v in shares_map.items()})
 C=_W(t=i,j=fetch_fn,n=G,l=sleep_fn,k=pit_conn)
 if pit_conn is None and Path(root).resolve()!=ROOT.resolve()and(O:=(Path(root)/'data'/'cache'/'global_pit.sqlite')).is_file():sync_fx_to_pit_store(C,db_path=O)
 z=C['rates'];h=request_start(i.date(),years=3);p2=int(i.timestamp());p1=int(datetime(h.year,h.month,h.day,tzinfo=_ac).timestamp());q=lambda l,K,B,st,Z,**Q:{'symbol':l,'market':K,'currency':B,'price_state':'NO_QUOTE','status':st,'reason':Z,'source':_q,'source_url':f'https://finance.yahoo.com/quote/{l}',**Q}
 def x(l):
  K,F=symbol_market_currency(l);Y=_z.format(symbol=urllib.parse.quote(l,safe=''),period1=p1,period2=p2)
  try:W,_=_m(Y,fetch_fn,G,e=sleep_fn);w=_s(W)
  except Exception as X:return q(l,K,F,'FETCH_FAILED',type(X).__name__)
  p=w['bars'];B=normalize_quote_currency(w['meta'].get('currency'),F)
  if not p:return q(l,K,B,'EMPTY_HISTORY','NO_BARS')
  g,A=_P(p,w['splits']);m=[];e=None
  if g is None or g['reason']=='OUTLIER_MOVE_GT_60PCT_NO_SPLIT':
   g,m,A=assess_outliers(p,w['splits'])
   if g is None and m and(m[-1]['date']==p[-1][0].isoformat()):e=m.pop();p=p[:-1]
  if g is not None:return q(l,K,B,'QUARANTINED',g['reason'],quarantine=g)
  f=mask_jump_windows(_a(p,h=lineage_map.get(l),g=h),m)if m else _a(p,h=lineage_map.get(l),g=h);f['outlier_note']=(f.get('outlier_note','')+'；'if m else '')+f"最新報價跳動未確認（{e['date']} 單日 {e['move_pct']:+.0f}%，沿用前一日收盤）"if e else f.get('outlier_note');not e and 'outlier_note'in f and(f['outlier_note']is None)and f.pop('outlier_note',None)
  if f['asof']is None or f['price']is None:return q(l,K,B,'NO_ELIGIBLE_BARS','NO_ELIGIBLE_BARS')
  L=z.get(SUBUNIT_CCY.get(B,B));D=L['usd_per_unit']if L else None;M=(round(D*0.01,10)if B in SUBUNIT_CCY else D)if D is not None else None;o=T.get(l);V=compute_market_cap(f['price'],M,u.get(l),adr_ratio=o['ratio']if o else None);return{'symbol':l,'market':K,'currency':B,'price_state':'QUOTED','status':'OK','source':_q,'source_url':f'https://finance.yahoo.com/quote/{l}','source_sha256':_K(W),'retrieved_at':_iso(i),'bar_count':len(p),'missing_bars':w['missing_bars'],'splits':A,**({'outlier_jumps':m+([e]if e else[])}if m or e else{}),**({'hv30':hv}if not any((j['date']>=p[max(0,len(p)-22)][0].isoformat()for j in m))and(hv:=_a1([a for _,a,_ in p],252,21))is not None else{}),**f,'fx_usd_per_unit':M,'closes_w':[[d.isoformat(),round(a,4)]for d,a,_ in p[::-1][:5*156:5][::-1]],'fx_source':L['source']if L else None,'price_usd':round(f['price']*M,6)if M is not None else None,**V,**({'adr_underlying':o['listing'],'adr_name_zh':o.get('name_zh')}if o else{})}
 t={P:x(P)for P in BENCHMARKS if deadline is None or monotonic_fn()<deadline};I=tuple('source source_url asof ret_6m ret_6m_start ret_1y ret_2y cagr_2y max_drawdown_12m drawdown_start'.split());c={};s=[]
 for l in y:
  if deadline is not None and monotonic_fn()>=deadline:R,J=symbol_market_currency(l);c[l]=q(l,R,J,'SKIPPED_DEADLINE','DEADLINE_EXCEEDED')
  else:
   E=x(l)
   if E['price_state']=='QUOTED':
    E['benchmarks']={n:{k:P[k]for k in I}for n in BENCHMARKS if(P:=(t.get(n)or{})).get('price_state')=='QUOTED'}
    for S,U in(('relative_qqq_6m','QQQ'),('relative_soxx_6m','SOXX')):P=E['benchmarks'].get(U);E[S]=round(E['ret_6m']-P['ret_6m'],6)if E.get('ret_6m')is not None and P and(P.get('ret_6m')is not None)else None
   else:E.get('status')=='QUARANTINED'and s.append({'symbol':l,**E['quarantine']})
   c[l]=E
 N=sum((1 for r in c.values()if r['price_state']=='QUOTED'));H=sum((1 for r in c.values()if r.get('status')=='SKIPPED_DEADLINE'));return{'schema':_w,'generated_at':_iso(i),'age_stamp_epoch':int(i.timestamp()),'provider_id':PROVIDER_ID,'rights_status':price_gate.OPERATOR_ACCEPTED_STATUS,'audience':'all_friends','fx':C,'benchmarks':t,'symbols':c,'quarantined':s,'summary':{'total_symbols':len(c),'quoted':N,'no_quote':len(c)-N,'quarantined':len(s),'skipped_deadline':H,'benchmarks_quoted':sum((1 for b in t.values()if b['price_state']=='QUOTED')),'fx_currencies':sorted(z),'market_cap_populated':sum((1 for r in c.values()if r.get('market_cap_usd')is not None))}}
_a6=tuple('price_usd market_cap_usd ret_6m ret_6m_start ret_1y ret_2y cagr_2y max_drawdown_12m drawdown_start relative_qqq_6m relative_soxx_6m adr_ratio'.split());_b2=('price_usd','market_cap_usd','ret_6m','ret_1y','cagr_2y','max_drawdown_12m');_V=lambda a,minimal=False:{'price_state':'NO_QUOTE','reason':a.get('reason')or a.get('status')or 'NO_QUOTE'}if a.get('price_state')!='QUOTED'else{'price_state':'QUOTED',**{k:a.get(k)for k in(_b2 if minimal else _a6)},**({'outlier_note':a['outlier_note']}if a.get('outlier_note')else{})}
def build_sealed_price_shards(cache_doc,now,*,max_bytes=_B,include_extended_markets=False):
 if cache_doc.get('schema')!=_w or(s:=_ho(str(cache_doc.get('generated_at')or ''),strict_z=True))is None or(not timedelta(minutes=-5)<=now.astimezone(_ac)-s<=MAX_CACHE_AGE):return({},{'reason':'SCHEMA_INVALID'if cache_doc.get('schema')!=_w else 'TIMESTAMP_INVALID'if _ho(str(cache_doc.get('generated_at')or ''),strict_z=True)is None else 'CACHE_STALE'})
 a={}
 for t,j in sorted((cache_doc.get('symbols')or{}).items()):a.setdefault(str(j.get('market')or symbol_market_currency(t)[0]).upper(),[]).append(j)
 for _,j in sorted((cache_doc.get('benchmarks')or{}).items()):a.setdefault('US',[]).append(j)
 e=set(COMPATIBLE_PRICE_MARKETS);b={};d=[];n=[];p={c:f.get('usd_per_unit')for c,f in sorted(((cache_doc.get('fx')or{}).get('rates')or{}).items())if isinstance(f,Mapping)and f.get('usd_per_unit')is not None}
 for g,o in sorted(a.items()):
  if not include_extended_markets and g not in e:d.append(g);continue
  h={str(r['symbol']).upper():[r['price'],r.get('change_pct'),r.get('asof'),r.get('currency'),0]for r in o if r.get('price_state')=='QUOTED'and r.get('price')is not None};l={'schema':SHARD_SCHEMA,'market':g,'generated_at':str(cache_doc['generated_at']),'rights_status':price_gate.OPERATOR_ACCEPTED_STATUS,'audience':'all_friends','sources':[{'id':'yahoo-daily-close','url':'https://query1.finance.yahoo.com/v8/finance/chart/','retrieved_at':str(cache_doc['generated_at']),'sha256':_K(_jd(h).encode()),'rows':len(h)}],'rows':h}
  if(i:=next((q for m in('full','minimal','rows_only')if len((q:=_jd(dict(l)if m=='rows_only'else{**l,'fx_usd_per_unit':p,'metrics':{str(r['symbol']).upper():_V(r,minimal=m=='minimal')for r in o}})).encode())<=max_bytes),None))is None:n.append(g)
  else:b[f'v213:prices:v1:{g}']=i
 return(b,{'shard_count':len(b),'shard_bytes':{k:len(v.encode())for k,v in b.items()},'incompatible_markets':d,'oversized_markets':n})
_G=1.0;_b=500000.0;_d8=60;_e=20;_c4=10;HISTORY_YEARS=3;REBUILD_MAX_SECONDS=900.0;TOP_N=200;_d7={'0.3M':300000.0,'0.5M':_b,'1M':1000000.0};_c3=frozenset(('DEFM14A','PREM14A','DEFM14C','SC TO-T','SC 14D9'));_a9=frozenset('25 25-NSE 15-12B 15F-12B 15F-12G 15F-15D'.split());_b7=re.compile('merger agreement|agreement and plan of merger|(?:scheme|plan) of arrangement|recommended (?:cash )?(?:offer|acquisition)|tender offer|to be acquired|business combination agreement',re.I);_b6=frozenset(('15-12G','15-15D'));_A=frozenset(('25','25-NSE','15-12B','15F-12B'));LIVE_OTC='LIVE_OTC';_N=3;_v=7200;_TICKER_OK=frozenset('ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-');_Z=lambda d:d.year*10000+d.month*100+d.day;_b5=lambda n:date(n//10000,n//100%100,n%100);_c6=lambda a,today:{'v':pit_store.VERSION,'cik':a,'at':today.isoformat(),'m':None,'i':[],'r':{},'c':None,'facts':{}}
def _e3(c):
 f={}
 for e in((c.get('events')or{}).get('splits')or{}).values():
  b,a=(_l(e.get(k))if isinstance(e,dict)else None for k in('numerator','denominator'))
  if b and a and(b>0)and(a>0)and(b!=a)and(type(e.get('date'))is int):f[_Z(datetime.fromtimestamp(e['date'],_ac).date())]=[b,a]
 return[[d,*f[d]]for d in sorted(f)]
def _b3(a):b=(((a.get('meta')or{}).get('currentTradingPeriod')or{}).get('regular')or{}).get('end');return b if type(b)is int and b>0 else None
def _c1(c,a):k=c.get('k');b=c.get('re');return a is not None and type(k)is int and(type(b)is int)and(k<b<=a)and(a-k>=_v)
def parse_bars_with_meta(raw):
 b=((json.loads(raw.decode()).get('chart')or{}).get('result')or[None])[0];_req(isinstance(b,dict),'YAHOO_CHART_EMPTY');f=b.get('timestamp')or[];n=b.get('indicators')or{};q=(n.get('quote')or[{}])[0];g=q.get('close')or[];p=q.get('volume')or[];j=(n.get('adjclose')or[{}])[0].get('adjclose')or[];t=q.get('open')or[];m=q.get('high')or[];s=q.get('low')or[];_req(len(f)<=4096 and len(g)==len(f),'MARKET_HISTORY_BOUND');e={}
 for i,u in enumerate(f):
  if not(type(u)is not int or(c:=_l(g[i]))is None or c<=0):d=_Z(datetime.fromtimestamp(u,_ac).date());a=_l(j[i])if i<len(j)else None;v=_l(p[i])if i<len(p)else None;o,h,r=(_l(l[i])if i<len(l)else None for l in(t,m,s));e[d]=[d,c,a if a and a>0 else c,int(v)if v and v>0 else 0,*([o,h,r]if o is not None and h is not None and(r is not None)and(0<r<=min(o,c))and(max(o,c)<=h)else())]
 return([e[k]for k in sorted(e)],normalize_quote_currency((b.get('meta')or{}).get('currency'),'')or None,_e3(b),_b3(b))
_c7=lambda e,d,today:(lambda c,a:[a[k]for k in sorted(a)if k>=c])(_Z(request_start(today,HISTORY_YEARS)-timedelta(days=10)),{b[0]:b for b in e}|{b[0]:b for b in d})
def bars_file(bars_dir,ticker):_req(ticker and len(ticker)<=15 and(set(ticker)<=_TICKER_OK)and(not ticker.startswith('.')),'UNIVERSE_TICKER_INVALID');return bars_dir/cp.bar_cache_name(ticker)
def prune_bars(bars_dir,live,now_ts,days=30.0):return[]if(a:=_try(lambda:list(os.scandir(bars_dir)),exc=OSError))is None else sorted([cp.bar_cache_sym(e.name)for e in a if e.is_file()and e.name.endswith('.json')and(cp.bar_cache_sym(e.name)not in live)and(now_ts-e.stat().st_mtime>days*86400.0)and(not Path(e.path).unlink(missing_ok=True))])
class SortedBars(list):
 __slots__=('_sorted_ok',)
 def __init__(self,it=(),*,sorted_ok=True):super().__init__(it);self._sorted_ok=sorted_ok
 def __setitem__(self,k,v):self._sorted_ok=False;return super().__setitem__(k,v)
 def append(self,v):self._sorted_ok=False;return super().append(v)
 def extend(self,it):self._sorted_ok=False;return super().extend(it)
 def insert(self,i,v):self._sorted_ok=False;return super().insert(i,v)
 sort=list.sort
def load_bars(bars_dir,ticker):return _hn(lambda:[]if not isinstance((a:=json.loads(bars_file(bars_dir,ticker).read_text('utf-8'))),list)else SortedBars(a,sorted_ok=True)if((c:=0),bool(a)and all((type(b)is list and len(b)>=2 and(type(b[0])is int)and(19000101<=b[0]<=99991231)and(b[0]>=c)and[(c:=b[0])]for b in a)))[-1]else a,list,(OSError,ValueError))
_fetch_bars_with_meta=lambda ticker,fetch_fn,limiter,start,end,sleep_fn:(lambda a:parse_bars_with_meta(_m(_z.format(symbol=urllib.parse.quote(ticker,safe=''),period1=a(start),period2=a(end)+86400),fetch_fn,limiter,e=sleep_fn)[0]))(lambda d:int(datetime(d.year,d.month,d.day,tzinfo=_ac).timestamp()));fetch_bars=lambda ticker,fetch_fn,limiter,start,end,sleep_fn:_fetch_bars_with_meta(ticker,fetch_fn,limiter,start,end,sleep_fn)[0];_H=fetch_bars
def liquidity(bars,asof):return None if not(a:=[b for b in bars if b[0]<=_Z(asof)])else(lambda c,d:{'last':_b5(a[-1][0]).isoformat(),'px':a[-1][1],'dv60':round(d,2),'n60':len(c),'price_ok':a[-1][1]>=_G,'dv_ok':len(c)>=_e and d>=_b,'tiers':{k:len(c)>=_e and d>=v for k,v in _d7.items()}})(a[-_d8:],statistics.median((b[1]*b[3]for b in a[-_d8:])))
def terminal_reason(recent,last_bar,today,sic=None):
 m=pit_store;p=(last_bar or request_start(today,HISTORY_YEARS))-timedelta(days=365);o=(last_bar or today)+timedelta(days=120);c=[];h=set();a=set();n=len(recent.get('form',[]))
 for b,j,i,l in zip(recent.get('form',[]),recent.get('filingDate',[]),recent.get('items',[])or['']*n,recent.get('primaryDocDescription',[])or['']*n):
  b=='8-K'and a.update(str(i).split(','))
  if(k:=_hm(j))and p<=k<=o:c.append(('6-K DEAL'if b=='6-K'and _b7.search(str(l or ''))else b,k));b=='8-K'and h.update(str(i).split(','))
 return 'BANKRUPTCY'if '1.03'in h else 'SPAC_SHELL'if sic in m.SPAC_SIC and '2.01'not in a else('MERGER'if any((f in _c3|{'6-K DEAL'}and g-timedelta(days=365)<=d<=g for f,d in c))else 'DELISTED')if(e:=[d for f,d in c if f in _a9])and(g:=min(e))else 'DEREGISTERED'if any((f in _b6 for f,_ in c))else 'NO_TERMINAL_FORM'
def item_day(recent,item):return min(a)if(a:=[d for f,d,i in zip(recent.get('form',[]),recent.get('filingDate',[]),recent.get('items',[])or['']*len(recent.get('form',[])))if f=='8-K'and item in str(i).split(',')and isinstance(d,str)and pit_store._DAY.fullmatch(d)])else None
def delisting_day(recent):return max(a)if(a:=[d for f,d in zip(recent.get('form',[]),recent.get('filingDate',[]))if f in _A and isinstance(d,str)and pit_store._DAY.fullmatch(d)])else None
_c5=lambda b,c,a:b.__setitem__('f',_N if isinstance(c,urllib.error.HTTPError)and c.code in(400,404,410)or(isinstance(c,ValueError)and str(c)in a)else b.get('f',0)+1)
def _c2(a):c=[b[1]for b in a if len(b)>=4 and b[1]>0];return any((min(r)>=1.85 or max(r)<=0.55 for t in range(1,len(c)-4)for r in[(c[t]/c[t-1],sum(c[t:t+5])/5/c[t-1])]))
def _rebase(old,new,splits,prev):
 if not new or any((len(b)<4 for b in(*old,*new))):return False
 e={b[0]:b for b in new}
 for s,c,a in splits:
  if not(_5(c)and _5(a)):continue
  d=[b for b in old if b[0]<s];f=[b[1]/e[b[0]][1]for b in d if b[0]in e and e[b[0]][1]>0]
  if[s,c,a]not in prev and d and(f and abs(statistics.median(f)*a/c-1)<=0.2 or(new[0][0]>=s and new[0][1]>0 and(abs(d[-1][1]/new[0][1]*a/c-1)<=0.35))):
   for b in d:b[1:3],b[3],b[4:]=([x*a/c for x in b[1:3]],int(round(b[3]*c/a)),[x*a/c for x in b[4:]])
 f=[(b,e[b[0]])for b in old if b[0]in e and min(b[1],b[2],e[b[0]][1],e[b[0]][2])>0]
 if not f:return bool(old)and old[-1][1]>0 and(abs(new[0][1]/old[-1][1]-1)>0.25)
 k=statistics.median((n[2]/b[2]for b,n in f))
 for b in old:
  if b[0]<new[0][0]and abs(k-1)>0.02:b[2]*=k
 return abs(statistics.median((b[1]/n[1]for b,n in f))-1)>0.05
def refresh(ticker,state,bars_dir,fetch_fn,limiter,today,sleep_fn,repair=None,now_ts=None):
 f=dict(state or{});i=load_bars(bars_dir,ticker);h=None;j=request_start(today,HISTORY_YEARS);l=bool(i)and(not f.get('sp_ok'))and _c2(i)
 if(m:=(l and bool(repair)and(repair[0]>0))):repair[0]-=1
 d=[]if m else[list(b)for b in i];n=lambda s:_fetch_bars_with_meta(ticker,fetch_fn,limiter,s,today,sleep_fn)if fetch_bars is _H else(fetch_bars(ticker,fetch_fn,limiter,s,today,sleep_fn),None,[]);e=None
 try:
  a,h,o,*g=n(_b5(d[-1][0])-timedelta(days=7)if d else j)
  if d and _rebase(d,a,o,f.get('sp')or[]):a,h,o,*g=n(j);d=[]
  e=g[0]if g else None;c=_c7(d,a,today);f['f']=0
  if(o:={s[0]:s for s in[*(f.get('sp')or[]),*o]}):f['sp']=sorted(o.values())[-8:]
  if a and(m or not l):f['sp_ok']=1
 except(urllib.error.HTTPError,ValueError,OSError,urllib.error.URLError,TimeoutError)as p:c=i;_c5(f,p,('YAHOO_CHART_EMPTY',))
 if c:write_cache_atomic(bars_file(bars_dir,ticker),c);f.update(s='OK',first=_b5(c[0][0]).isoformat(),n=len(c),**{k:v for k,v in(liquidity(c,today)or{}).items()if k in('last','px','dv60','n60')},**{'c':h}if h else{})
 else:f['s']='NO_YAHOO_DATA'if f.get('f',0)>=_N else 'FETCH_FAILED'
 f['u'if f['s']!='FETCH_FAILED'else 'a']=today.isoformat()
 if now_ts is not None:f.update(k=int(now_ts),**{'re':int(e)}if e else{})
 return f
def _c8(f,a,h,*,b,d=time.monotonic):
 j=pit_store;g=d();k=pit_store.listing(a);c=0;i=[(int(e.name[3:13]),e)for e in sorted((e for e in os.scandir(f)if e.is_file()and j.CIK_FILE.fullmatch(e.name)),key=lambda e:e.name)if int(e.name[3:13])not in k or k[int(e.name[3:13])]<e.stat().st_mtime]
 for l,e in i:
  if b is not None and d()-g>=b:break
  j.write(a,_hn(lambda:j.record(_rj(e.path),l,h,e.stat().st_mtime_ns),lambda:_c6(l,h),(OSError,ValueError,UnicodeError,AttributeError)));c+=1
 return{'scan':j.scan_all(a),'scanned':c,'remaining':len(i)-c,'complete':c==len(i)}
_Y=lambda h,n,d,g,i:(lambda e,a:([a.setdefault(c,o)for o,j in(('cohort',sorted(set(d))),('top200',list(g)))for c in j if c in e],[a.__setitem__(c,'kept_rules')for _,_,c in sorted(((-f.count('PASS'),-(l.get('c')or 0.0),c)for c in sorted(e-set(a))for l in(n.get(f'{c:010d}')or{},)for f in([(l.get('r')or{}).get(r)for r in pit_store.SCAN_RULES],)if 'FAIL'not in f and 'PASS'in f))],(lambda b:(b,{**{k:sum((1 for c in b if a[c]==k))for k in('cohort','top200','kept_rules')},'cap':i,'dropped_by_cap':len(a)-len(b)}))(list(a)[:i]))[-1])({m['cik']for m in h if not m.get('bt')},{})
def rebuild(lines_raw,ciks_dir,store_dir,today,*,historical,sic,last_tickers,names,cohort_tickers,top_ciks,cap,max_seconds,clock_fn=time.monotonic,listing=None):
 q=pit_store;f=clock_fn();j=_c8(ciks_dir,store_dir,today,b=max_seconds,d=clock_fn)
 if not j['complete']:return{'complete':False,'scanned':j['scanned'],'remaining':j['remaining'],'seconds':round(clock_fn()-f,1)}
 a=j['scan'];g=q.parse_exchange_lines(lines_raw);d={x['cik']for x in g};h=sorted(({int(k)for k in a}|set(historical))-d);e={c:[tuple(x)for x in a[f'{c:010d}']['i']]if f'{c:010d}'in a else None for c in d};e.update({c:[tuple(x)for x in a[f'{c:010d}']['i']]if f'{c:010d}'in a else[(historical[c]['lf'],historical[c]['form'])]for c in h});b=q.build(today,g,e,sic,[{'cik':c,'ticker':last_tickers.get(c),'name':names.get(c)or(historical.get(c)or{}).get('name','')}for c in h],listing);o={x['ticker']:x['cik']for x in g};l,n=_Y(b['members'],a,[o[t]for t in cohort_tickers if t in o],top_ciks,cap);p=set(l);i=[{**{k:m[k]for k in('cik','filer','lines')},**({'bt':True,'lf':(historical.get(m['cik'])or{}).get('lf'),**({'own':True}if m.get('own')else{}),**({'xd':m['xd']}if m.get('xd')else{})}if m.get('bt')else{}),**({'cand':True}if m['cik']in p else{})}for m in b['members']];return{'complete':True,'asof':b['asof'],'receipt':{**b['receipt'],'candidates':n},'members':i,'scanned':j['scanned'],'seconds':round(clock_fn()-f,1)}
_d3,plan,is_live,_a2=(lambda ticker:int(_jo(ticker),16)%7,lambda members,names,today,now_ts=None:[t for _,_,t in sorted({(u,not m.get('cand'),t)for m in members for t in m['lines']for u in((names.get(t)or{}).get('u')or '',)if not u or(u<today.isoformat()and(m.get('cand')or _d3(t)==today.weekday()or u<=(today-timedelta(days=8)).isoformat()))or(u==today.isoformat()and _c1(names[t],now_ts))})],lambda s:s.get('s')=='OK'and(date.fromisoformat(s['u'])-date.fromisoformat(s['last'])).days<=_c4,lambda entry,today:bool(entry and entry.get('term')and(entry['term']!='NO_TERMINAL_FORM'or entry.get('tu','')>=(today-timedelta(days=30)).isoformat())))
def needs_terminal(m,names,today,terms=None):
 b=[names[t]for t in m['lines']if t in names]
 if m.get('bt'):a=(terms or{}).get(f"{m['cik']:010d}");return False if m.get('own')and(m['lines']and(not b)or any((s.get('s')=='FETCH_FAILED' for s in b)))else True if a and 'x301d'not in a else not any((is_live(s)for s in b))if a and a.get('term')==LIVE_OTC else not _a2(a,today)
 return bool(b)and(not any((_a2(s,today)for s in b)))and all((s.get('s')in('OK','NO_YAHOO_DATA')for s in b))and(not any((is_live(s)for s in b)))
def _F(b,d,g=None):
 f=Counter();a=Counter()
 for m in b:
  for c in([d[t]for t in m['lines']if t in d],):f[(k:=('PENDING'if m['lines']and(not c)or any((s.get('s')=='FETCH_FAILED' for s in c))else 'REUSED_TICKER_REJECTED'if any((is_live(s)for s in c))and(not m.get('own'))else 'PRICED'if any((s.get('s')=='OK' for s in c))else 'PRICE_MISSING'))]=f[k]+1;a[(h:=next((e['term']for e in[(g or{}).get(f"{m['cik']:010d}"),*c]if e and e.get('term')),'PENDING'))]=a[h]+1
 return{'members':len(b),'outcome':dict(sorted(f.items())),'terminal':dict(sorted(a.items()))}
def settle(members,names,asof,terms=None):
 b=list(members);c=_F([m for m in b if m.get('bt')],names,terms);b=[m for m in b if not m.get('bt')];i=Counter();j=Counter();d=[];a=Counter();g=0;o=(asof-timedelta(days=_D)).isoformat()
 for m in b:
  n=[(t,names[t])for t in sorted(m['lines'])if t in names]
  if(l:=[(t,s)for t,s in n if is_live(s)]):
   t,s=min(l,key=lambda x:(-x[1]['dv60'],x[0]));g+=len(l)-1
   if s['px']>=_G:j.update((k for k,v in _d7.items()if s['n60']>=_e and s['dv60']>=v))
   f='FLOOR_PRICE'if s['px']<_G else 'FLOOR_LIQUIDITY'if s['n60']<_e or s['dv60']<_b else 'ELIGIBLE'
   if f=='ELIGIBLE':d.append({'cik':m['cik'],'ticker':t,'px':s['px'],'dv60':s['dv60'],'first':s['first']})
   i[f]+=1;a['HISTORY_2Y'if s['first']<=o else 'RECENT_LISTING']+=1
  else:
   e=next((s['term']for _,s in n if s.get('term')and s['term']!='NO_TERMINAL_FORM'),None);h=[s for _,s in n if s.get('s')in('OK','NO_YAHOO_DATA')];i[f'TERMINAL_{e}'if e else('NO_TERMINAL_FORM'if all((s.get('term')for s in h))else 'TERMINAL_PENDING')if h else 'PENDING']+=1
   if e:a[f'TERMINAL_{e}']=a[f'TERMINAL_{e}']+1
 return{'asof':asof.isoformat(),'members':len(b),'buckets':dict(sorted(i.items())),'duplicate_lines_dropped':g,'eligible':len(d),'tier_counts_price_ok':{k:j[k]for k in _d7},'history':dict(sorted(a.items())),'with_2y_or_reason_pct':round(100*sum(a.values())/len(b),2)if b else 0.0,'complete':not(i['PENDING']or i['TERMINAL_PENDING']or c['outcome'].get('PENDING')or c['terminal'].get('PENDING')),'floors':{'min_price':_G,'min_dollar_volume_60d':_b},'backtest_only':c,'eligible_rows':d}
import global_universe as pit_store
if __name__=="__main__":raise SystemExit(main())
