#!/usr/bin/env python3
import sys as _sys_p,pathlib as _pl_p;_sd_p=str(_pl_p.Path(__file__).resolve().parent);_sd_p in _sys_p.path or _sys_p.path.insert(0,_sd_p);import argparse,copy,json,math,os,re,sys,threading,time,urllib.parse,urllib.request;from datetime import date,datetime,timedelta,timezone;from decimal import ROUND_FLOOR,Decimal;from pathlib import Path;import core_primitives as cp;import public_options_provider_gate as core;_4,_bg,_br,_cg,_cl,_dv,_fb,_fk,_jk=(core.health_entry,re.compile,timezone.utc,core.req,core.atomic_write_json,re.fullmatch,core.iso_date,core.quote_limit_price,math.isfinite);_A=_b4=rules=_b8=core;from public_options_provider_gate import CARRIED_MAX_AGE_SECONDS,CARRIED_QUOTE_BASIS,MarketProductValidationError,has_two_sided_recommendations,validate_covered_call_cycle,validate_strategies;ROOT=Path(__file__).resolve().parents[1];OUTPUT=ROOT/'data/cache/market_quotes_options.json';BROAD=ROOT/'data/cache/options_universe.json';V3=ROOT/'data/cache/bottleneck_top20_v3.json';LAYERS=ROOT/'config/bottleneck-layers-v3.json';ADR_MAP=ROOT/'config/option-adr-map-v1.json';TOP20=ROOT/'data/cache/top20-lkg';_i0='https://api.nasdaq.com/api/nordic/search?searchText={symbol}';_a0='https://api.nasdaq.com/api/nordic/instruments/{orderbook}/option-chain';_g0='https://api.nasdaq.com/api/screener/stocks?tableonly=true&download=true';_X='https://api.nasdaq.com/api/nordic/screener/shares?category=MAIN_MARKET&tableonly=false&market=STO&segment=LARGE_CAP';_c8='https://api.nasdaq.com/api/quote/{symbol}/option-chain?assetclass=stocks&limit=5000&fromdate={start}&todate={end}&excode=oprac&callput=callput&money=all&type=all';_U='https://www.alphavantage.co/query?function=GLOBAL_QUOTE&symbol={symbol}';_v=20;_s=ROOT/'data/cache/alphavantage-budget.json';_c1='alphavantage-key.local.txt';_h3=200;_e1=24;_d4=7;_k1=8;_Y=20*60;_g4=0.25;_b9=20;_e2=0.5;_e0=[math.inf];_j1=threading.local();_CARRY=[None];_i5=threading.Lock();_w={'weekly':rules.WEEKLY_DTE_BUCKET,'monthly':rules.MONTHLY_DTE_BUCKET};_b5=0.15;_r=0.2;_h1=0.3;MIDDLE_DELTA=rules.MIDDLE_DELTA;_f7={'instrument_kind':'equity_option','publication_scope':'public_line_quote'};_F={'provider_id':'yahoo_finance_option_chain','jurisdiction':'US','venue':'US_LISTED_OPTIONS',**_f7};_c3={'provider_id':'nasdaq_nordic_option_chain','jurisdiction':'SE','venue':'NASDAQ_STOCKHOLM_OPTIONS',**_f7};_b1={'provider_id':'nasdaq_public_option_chain','jurisdiction':'US','venue':'US_LISTED_OPTIONS',**_f7};_a2=_e3=_c2='operator_accepted_unlicensed';_Z=4;_d5='Nasdaq 報價日期過舊或無法確認';_j9=_bg('\\bAS OF\\s+([A-Za-z]{3,9})\\.?\\s+(\\d{1,2}),?\\s+(\\d{4})(?=[\\s)]|$)',re.I);_i4={n:num for num,names in enumerate((('JAN','JANUARY'),('FEB','FEBRUARY'),('MAR','MARCH'),('APR','APRIL'),('MAY',),('JUN','JUNE'),('JUL','JULY'),('AUG','AUGUST'),('SEP','SEPT','SEPTEMBER'),('OCT','OCTOBER'),('NOV','NOVEMBER'),('DEC','DECEMBER')),1)for n in names};_q=1;_n=10;SEK='SEK';_h5=object();_j5=object();_i1='Nasdaq Nordic option chain (exchange public web API, delayed)';_E='BLANK_FOLLOWS_UNDERLYING';_f8=_bg('^([A-Z0-9]{1,12}) ([0-3][0-9])([A-Z]{3})([0-9]{2}) ([0-9]{1,6}(?:\\.[0-9]{1,4})?)P$');_f4=_bg('^([A-Z0-9]{1,12}) ([0-3][0-9])([A-Z]{3})([0-9]{2}) ([0-9]{1,6}(?:\\.[0-9]{1,4})?)C$');_e8={n:i for i,n in enumerate(tuple('JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC'.split()),1)};_e9=_bg('(?:0|[1-9][0-9]*)(?:\\.[0-9]+)?');_f3=32;_h4=Decimal(100);_e5='ABCDEFGHIJKL';_f1='MNOPQRSTUVWX';_G='Y';_c4='(?:0|[1-9][0-9]{0,5})(?:\\.[0-9]{1,4})?';_d6=_bg('(?:'+_c4+'|[1-9][0-9]{0,2},[0-9]{3}\\.[0-9]{1,4})');_d3=_bg('([0-9])([A-L])(?:([0-9]{2})'+_G+')?('+_c4+')');_f0=_bg('([0-9])([M-X])(?:([0-9]{2})'+_G+')?('+_c4+')');_a=core.is_positive;_l=core.is_two_sided;_g1=core.cent_exact;utc_now=core.utc_now;iso=core.iso_utc;_i6=cp.open_nasdaq;_j7=core.parse_int;_R=lambda v:core.parse_float(v,strip_commas=True)
def _sell_limit(b,a):return _fk(b,a,buy=False)if not(_l(b,a)and(d:=_rel_spread(b,a))>0.2)else b if d>0.4 else max(b,float((((c:=Decimal(str(b)))+Decimal('0.25')*(Decimal(str(a))-c))*_h4).to_integral_value(rounding=ROUND_FLOOR)/_h4))
_j2=lambda b,a:_fk(b,a,buy=True);_rel_spread=lambda b,a:(a-b)/((a+b)/2);_k0=lambda r,a:(b:=r.get('oi'))is None or(_a(b)and b>=a)
def _filter_liquid(rows,currency):b=currency==SEK;a=[r for r in rows if _rel_spread(r['bid'],r['ask'])<=(0.5 if b else 0.4)and r['bid']>=(0.1 if b else 0.05)and _k0(r,5)];return a or[r for r in rows if _rel_spread(r['bid'],r['ask'])<=0.6 and r['bid']>=0.05 and _k0(r,1)]
_diag=lambda text:text if len(text)<=180 else text[:180];_h6=lambda a,target:min(a,key=lambda r:(abs(r['delta_exact']-target),r['strike']));_i8=lambda a,band:a.get('delta_exact')is not None and band[0]-1e-12<=a['delta_exact']<=band[1]+1e-12;_f5=lambda a,b,dte,put=False,buy=False:a.get('delta_basis')!='HISTORICAL_VOL'or _A.limit_from_computed(a,b,dte,put=put,buy=buy)is not None;_k3=lambda a,b:{'strike':a['strike'],'bid':a['bid'],'ask':a['ask'],'limit_price':b,'delta':a.get('delta'),'delta_basis':a.get('delta_basis')};_L=lambda a,c,d,*,e,b:f if(f:=_A.limit_from_computed(a,c,d,put=e,buy=b))is not None else(_j2 if b else _sell_limit)(a['bid'],a['ask']);_market_cap=lambda row:_R(row.get('marketCap'))or 0.0;_c9=lambda a:_fb(a)is not None and _fb(a).isoformat()==a;_a1=lambda a:isinstance((s:=getattr(a,'contractSize',None)),str)and isinstance((c:=getattr(a,'currency',None)),str)and(s=='REGULAR')and(c=='USD');_b0=lambda r,h:r>0 and h*_n<r*_q;_M=lambda a:json.loads(_g2(a).decode());_h0=lambda b,a=None:_d7(a or BROAD,b)or{'us':[],'sweden':{}}
class CyclesResult(dict):
 def __init__(self,*args,health=None,**kwargs):super().__init__(*args,**kwargs);self.health=list(health or[])
class Observation(tuple):
 def __new__(cls,quote,symbol,cycles,health=None):return super().__new__(cls,(quote,symbol,cycles))
 def __init__(self,quote,symbol,cycles,health=None):self.quote,self.symbol,self.cycles,self.health=(quote,symbol,cycles,list(health if health is not None else getattr(cycles,'health',[])));return
_try=cp.try_do
def _h8():
 if(a:=min((b:=time.monotonic())+_b9,getattr(_j1,'deadline',_e0[0])))>b:return a
 raise TimeoutError('COLLECTION_DEADLINE')
def _g2(h,*,a=None,b=None):
 d=urllib.request.Request(h,headers={'User-Agent':'Mozilla/5.0 (InvestorIntelligence public observation)'});e=_h8();b=b or(_i6 if urllib.parse.urlsplit(h).hostname=='api.nasdaq.com'else urllib.request.urlopen);c=bytearray()
 with b(d,timeout=e-time.monotonic())as g:
  while(f:=g.read(65536)):c+=f;_cg(a is None or len(c)<=a,'PUBLIC_RESPONSE_SIZE_LIMIT');_cg(time.monotonic()<=e,'RESPONSE_BODY_DEADLINE',TimeoutError)
  return bytes(c)
class _c(urllib.request.HTTPRedirectHandler):
 def redirect_request(self,*a):raise ValueError('PRICE_HISTORY_REDIRECT_DENIED')
def _bars_history(symbol,currency,cap,src,root):
 def c():
  p=root/'universe_prices/bars'/(symbol+'.json')
  if any((x.is_symlink()or(hasattr(x,'is_junction')and x.is_junction())for x in(p,*p.parents)))or not p.is_file()or p.stat().st_size>8*1024*1024:return
  if currency!=('SEK'if symbol.endswith('.ST')else 'USD'if '.'not in symbol else None):return
  b=[r for r in json.loads(p.read_bytes())if int(r[0])<cap.year*10000+cap.month*100+cap.day][-130:];a=[int(datetime.strptime(str(r[0]),'%Y%m%d').replace(hour=12,tzinfo=_br).timestamp())for r in b];return _b4.from_yahoo_chart(json.dumps({'chart':{'result':[{'meta':{'symbol':symbol,'currency':currency,'instrumentType':'EQUITY','dataGranularity':'1d'},'timestamp':a,'indicators':{'adjclose':[{'adjclose':[r[2]for r in b]}]}}],'error':None}}).encode(),symbol,currency,cap,src)
 return _try(c,None,(OSError,ValueError,TypeError,IndexError,KeyError,OverflowError))
def load_historical_volatility(symbol,currency,stamp):return None if currency not in('USD','SEK')or not _dv('[A-Z0-9][A-Z0-9.\\-]{0,31}',symbol)or '..'in symbol else _try(lambda:((b:=rules.exchange_date(rules.parse_utc_instant(stamp),'STOCKHOLM'if currency=='SEK'else 'US')),(d:=f'https://query1.finance.yahoo.com/v8/finance/chart/{symbol}'),(c:=(ROOT/'data/cache')),h if(h:=next((v for a in(c/'yahoo/chart',c/'v3/yahoo/chart')for p in(a/symbol,a/(symbol+'.json'))if(v:=_try(lambda p=p:_b4.from_yahoo_chart(p.read_bytes(),symbol,currency,b,d)if not any((x.is_symlink()or(hasattr(x,'is_junction')and x.is_junction())for x in(p,*p.parents)))and p.is_file()and(p.stat().st_size<=8*1024*1024)else None,None,OSError))is not None),None))is not None else e if(e:=_bars_history(symbol,currency,b,d,c))is not None else((f:=int(datetime(b.year,b.month,b.day,tzinfo=_br).timestamp())),(g:=f'{d}?period1={f-120*86400}&period2={f}&interval=1d&events=div%2Csplits&includeAdjustedClose=true'),_b4.from_yahoo_chart(_g2(g,a=8*1024*1024,b=urllib.request.build_opener(urllib.request.ProxyHandler({}),_c()).open),symbol,currency,b,g))[-1])[-1],None,(OSError,ValueError,TypeError,OverflowError,TimeoutError))
_K=lambda a,b,currency,stamp:_try(lambda:None if a is None else a if _b4.valid_historical_volatility(a,b,currency,rules.exchange_date(rules.parse_utc_instant(stamp),'STOCKHOLM'if currency=='SEK'else 'US'))else None,None,(TypeError,ValueError))
def universe():
 import core_primitives as active_pool;import ranking_write_policy as top20_carry_forward;a=[];g=(OSError,ValueError,KeyError,TypeError,IndexError);e=top20_carry_forward.newest_lkg(TOP20)
 for h in(lambda:[r['symbol']for d in(json.loads(V3.read_text('utf-8')),)for r in[*d['top'],*d.get('watch',[])]],lambda:[str(c['symbol']).upper()for b in json.loads(LAYERS.read_text('utf-8')).get('layers')or()for c in b.get('capturers')or()if isinstance(c,dict)and c.get('symbol')and('.'not in str(c['symbol'])or str(c['symbol']).upper().endswith('.ST'))],lambda:[r['symbol']for b in active_pool.layers_doc(ROOT,LAYERS)['layers']for r in b['capturers']]+[s for s in active_pool.symbols(ROOT,LAYERS)if '.'not in s]+[s for s in sorted(active_pool.evicted(ROOT,date.today()))if '.'not in s][:20]+[str(r['symbol']).upper()for r in(active_pool.load(ROOT)or{}).get('discovery_radar')or()if isinstance(r,dict)and r.get('symbol')and('.'not in str(r['symbol']))]+[s for r in(active_pool.load(ROOT)or{}).get('global_top20')or()if isinstance(r,dict)for s in(str(r.get('symbol')or '').strip().upper(),)if s and('.'not in s or s.endswith('.ST'))],lambda:[r['ticker']for r in json.loads(json.loads(e.read_text('utf-8'))['payloads']['top20_json'])]if e else[],lambda:[r['adr']for r in json.loads(ADR_MAP.read_text('utf-8'))['listings'].values()]):_try(lambda f=h:a.extend(f()),None,g)
 return list(dict.fromkeys((str(s).upper()for s in a)))
_e6=lambda orderbook:_try(lambda:any((r.get('assetClass')=='OPTIONS' for r in((_M(_a0.format(orderbook=orderbook)).get('data')or{}).get('instrumentListing')or{}).get('rows')or[])))
def _j0(e):g=[str(r['symbol']).strip().upper().replace('/','-')for r in sorted((r for r in _M(_g0)['data']['rows']if _market_cap(r)>0),key=_market_cap,reverse=True)[:_h3]];a=[r for r in _M(_X)['data']['instrumentListing']['rows']if r.get('assetClass')=='SHARES'and r.get('currency')=='SEK'and r.get('orderbookId')];d=collect([r['orderbookId']for r in a],_e6,getattr(_j1,'deadline',_e0[0]));b=[d.get(r['orderbookId'])for r in a];_cg(sum((1 for f in b if f is None))*10<=len(a),'BROAD_OPTION_CHECK_FAILED');c={str(r['symbol']).strip().upper().replace(' ','-')+'.ST':r['orderbookId']for r,f in zip(a,b)if f};_cg(len(g)>=_h3//2 and c,'BROAD_UNIVERSE_TOO_SMALL');return{'schema':'v213-options-universe-v1','generated_at':iso(e),'us':g,'sweden':c,'sources':[_g0,_X,_a0]}
_d7=lambda b,e,a=None:_try(lambda:c if(c:=json.loads(b.read_text('utf-8'))).get('schema')=='v213-options-universe-v1'and isinstance(c.get('us'),list)and isinstance(c.get('sweden'),dict)and((d:=(e-datetime.strptime(c['generated_at'],'%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=_br))).days<_d4)and(a is None or(c['us']and c['sweden']and(d.total_seconds()<a*3600)))else None,None,(OSError,ValueError,KeyError,TypeError))
def _h9(e,a=None):
 if(d:=_d7((a:=(a or BROAD)),e,a=_e1)):return d
 b=c if(c:=_d7(a,e))and c.get('us')and c.get('sweden')else None
 if(f:=_try(lambda:_j0(e)))is None:return b or{'us':[],'sweden':{}}
 _try(lambda:_cl(a,f,ensure_ascii=False),None,OSError);return f
_y=lambda a,c=_R:None if a is None or(isinstance(a,str)and a.strip()in('','-','--','N/A'))else a if(b:=c(a))is None else None if b==0 else b
def _N(k,g,i,*,j=False,l=False,f=None,h=None,c=None,a=True,d=False):b,e=(c,None)if c is not None else(_cg(h is None,'STAGE1F_PRODUCER_LEGACY_COMMON_SIGMA_MODEL_REJECTED'),(m:=_A.calculate_side(k,g,i,None,put=j,cent_exact_only=a))['computed'],m['reason'])[1:];b=[r for r in b if(f is None or _i8(r,f))and _f5(r,g,i,put=j,buy=l)];return(b,e)if d else b
_d8=lambda i,a,c,h:((g:=rules.effective_days(h)),(e:=a['bid']),(d:=a['ask']),(f:=((e+d)/2 if d is not None else None)),(b:=_L(a,c,h,e=False,b=False)),(j:=(b/c)))and{'role':i,'strike':a['strike'],'bid':e,'ask':d,'mid':f,'limit_price':b,'premium_per_contract':round(b*100,2),'period_yield':round(j,6),'annualized_yield':round(j*365/g,6),'upside_to_strike':round(a['strike']/c-1,6),'delta':a.get('delta'),'delta_basis':a.get('delta_basis'),'iv':a.get('iv')or None,'oi':a.get('oi'),'volume':a.get('volume'),'spread_pct':round((d-e)/f,4)if f is not None else None}
def covered_call_tiers(rows,spot,dte,*,cent_exact_only=True,model=None,prepared=None,currency='USD'):
 if dte<0 or not(f:=_N(rows,spot,dte,j=False,h=model,c=prepared,a=cent_exact_only))or(not(i:=_filter_liquid([r for r in f if r.get('delta_exact')is not None and r['delta_exact']<=_r],currency))):return([],None)
 b=min(i,key=lambda r:(abs(r['delta_exact']-_b5),_rel_spread(r['bid'],r['ask']),-r['strike']));c=_L(b,spot,dte,e=False,b=False);a=[_d8('HIGH_STRIKE',b,spot,dte)];d=None
 if(h:=_filter_liquid([r for r in f if r['strike']<b['strike']and _L(r,spot,dte,e=False,b=False)>c],currency)):e=min(h,key=lambda r:abs(r['delta_exact']-_h1));a.append(_d8('BALANCED',e,spot,dte));d=_d8('MIDDLE',g,spot,dte)if(g:=rules.pick_middle(h,b['strike'],e['strike'],spot))is not None else None
 return(a,d)
_j=lambda e,f,*,h,g=False,a=True:(b:=('賣權'if h else '買權'))and(f'本次回應無該到期的{b}報價'if not e else f'所選到期無有效履約價的價外{b}'if not(i:=[r for r in e if _a(r.get('strike'))and(r['strike']<f if h else r['strike']>f)])else f'所選到期價外{b}履約價含超過兩位小數，顯示無法如實呈現；不提供建議'if not(d:=[r for r in i if not a or _g1(r['strike'])])else f'所選到期價外{b}僅有單邊報價，缺少買賣報價 IV 區間；不提供建議'if not any((_l(r.get('bid'),r.get('ask'))for r in d))and any((_a(r.get('bid'))and r.get('ask')in(None,0)or(_a(r.get('ask'))and r.get('bid')in(None,0))for r in d))else f"所選到期價外{b}缺少有效{('買入 Ask'if g else '賣出 Bid')}（須為有限正數）"if not(c:=[r for r in d if _a(r.get('ask'if g else 'bid'))])else f'所選到期價外{b}報價格式無效、非有限值、負值或買賣價倒掛'if not any((_l(r.get('bid'),r.get('ask'))for r in c))else None);_a3=lambda c,f,d,*,b:[('CONSERVATIVE',(a:=_h6(c,f))),*([('BALANCED',_h6(e,d))]if(e:=[r for r in c if(r['strike']>a['strike']if b else r['strike']<a['strike'])])else[])];_c6=lambda j,d,i,*,a=True,l=None,f=None:([],'所選到期已過期，不提供現金擔保賣權建議')if i<0 else([],b)if(b:=_j(j,d,h=True,a=a))else next((([],b)if not e and b else([],f'所選到期價外賣權中，沒有 delta 絕對值介於 {k:.2f}–{h:.2f} 的履約價')if not(m:=[r for r in e if _i8(r,(k,h))])else((n:=rules.effective_days(i)),([{'role':o,**_k3(g,(c:=_L(g,d,i,e=True,b=False))),'premium_per_contract':round(c*100,2),'cash_required':round(g['strike']*100,2),'annualized_yield':round(c/g['strike']*365/n,6),'breakeven':round(g['strike']-c,4),'downside_buffer':round(1-g['strike']/d,6)}for o,g in _a3(m,k,h,b=True)],None))[-1]for e,b in[_N(j,d,i,j=True,h=l,c=f,d=True)]for k,h in[rules.CONSERVATIVE_DELTA_BAND]))
def _i7(j,n,c,k,*,a=True,m=None,d=None,e=None):
 if k<0:return(None,'所選到期已過期，不提供領口策略建議')
 if(f:=_j(n,c,h=True,g=True,a=a)):return(None,f)
 g,(o,l)=(rules.PROTECTIVE_PUT_DELTA_BAND,rules.CONSERVATIVE_DELTA_BAND)
 if not(h:=_N(n,c,k,j=True,l=True,f=g,h=m,c=e)):return(None,f'所選到期價外賣權中，沒有 delta 絕對值約 {rules.PROTECTIVE_PUT_DELTA:.2f}（{g[0]:.2f}–{g[1]:.2f}）的履約價')
 if(f:=_j(j,c,h=False,a=a)):return(None,f)
 if not(q:=_N(j,c,k,j=False,f=(o,l),h=m,c=d)):return(None,f'所選到期價外買權中，沒有 delta 介於 {o:.2f}–{l:.2f} 的履約價')
 i=_h6(h,rules.PROTECTIVE_PUT_DELTA);b=_k3(i,_L(i,c,k,e=True,b=True));return({'put':b,'items':[{'role':r,'call':(t:=_k3(s,_L(s,c,k,e=False,b=False))),'net_premium_per_share':(p:=round(t['limit_price']-b['limit_price'],4)),'max_loss_per_share':round(c-b['strike']-p,4),'max_gain_per_share':round(t['strike']-c+p,4),'break_even':round(c-p,4),'worst_case_net_per_share':round(t['bid']-b['ask'],4)}for r,s in _a3(q,o,l,b=False)]},None)
_d2=lambda d,puts,c,dte,b,*,model=None,prepared_calls=None,prepared_puts=None,call_reason=None,put_reason=None:(lambda f,g,a,e:{'csp':{'suggestions':f,**b}if f else{'unavailable':_diag((put_reason if not f and put_reason else g)or '')},'collar':{**a,**b}if a else{'unavailable':_diag((put_reason if not a and put_reason else call_reason if not a and call_reason and(not prepared_calls)else e)or '')}})(*_c6(puts,c,dte,l=model,f=prepared_puts),*_i7(d,puts,c,dte,m=model,d=prepared_calls,e=prepared_puts));_b2=lambda c,f,g,a,*,e,b=None:f'{a} 到期已過期，不提供備兌買權建議'if g<0 else f'{a} 到期未取得可核驗買權報價，不提供備兌買權建議'if not c else _diag(f"{a}：{d}{(f'；{_W}'if not any((_l(r.get('bid'),r.get('ask'))for r in c))else '')}")if(d:=_j(c,f,h=False))else _diag(f"{a}：{b or '缺少可核驗的共同 Delta 模型'}；不提供備兌買權建議")if e is None else f'{a} 到期的價外買權中，沒有 Delta 不超過 {_r:.2f} 的履約價'
def _C(a,b,d,c=(),*,k=True):
 def h(i,q):f=[r for r in i['computed']if r['strike']==q['strike']and r['bid']==q['bid']and(r['ask']==q['ask'])];_cg(not k or len(f)==1,'STAGE1E_SELECTED_LEG_HAS_NO_UNIQUE_SOURCE');return f
 j=[g for e in c for g in h(b,e)];m=[*(g for e in(a or{}).get('csp',{}).get('suggestions',())for g in h(d,e)),*(g for l in((a or{}).get('collar',{}),)if 'items'in l for g in h(d,l['put']))];j.extend((g for e in(a or{}).get('collar',{}).get('items',())for g in h(b,e['call'])));return(j,m)
def _c7(t,n,u,m,s,*,h,x,p,r,q,y=None,z=None,i=None,w=None,l=None,f=None):
 j=_K(f,t,h,q);c=_A.calculate_side(s,m,u,j);g=_A.calculate_side(w or[],m,u,j,put=True);d,o=covered_call_tiers(s,m,u,prepared=c['computed'],currency=h);a=_d2(s,w,m,u,{'rights_status':r,'provider_id':i['provider_id'],'quote_basis':'delayed','timestamp':q},prepared_calls=c['computed'],prepared_puts=g['computed'],call_reason=c['reason'],put_reason=g['reason'])if w is not None and i is not None else None;e=''
 if not d and((e:=(f'{n} 到期的價外買權中，沒有 Delta 不超過 {_r:.2f} 且流動性合格的履約價'if c['computed']else _b2(s,m,u,n,e=None,b=c['reason']or '本側缺少可核驗的有效雙邊期權腿'))),a is None or all(('unavailable'in b for b in a.values())))[-1]:return{'unavailable':e}if a is None else{'unavailable':'本到期日三種期權策略均未符合條件；各策略拒絕原因分別列示','strategy_reasons':{'cc':_diag(e),'csp':_diag(a['csp']['unavailable']),'collar':_diag(a['collar']['unavailable'])}}
 A,B=_C(a,c,g,[*d,*([o]if o is not None else[])],k=True);return{'ticker':t,'strategy':'COVERED_CALL','expiry':n,'dte':u,'spot':m,'currency':h,'multiplier':100,'quote_basis':'delayed','timestamp':q,'source':x,'provenance':p,'rights_status':r,'suggestions':d,'delta_model':_A.cycle_model_wire(c,g,A,B),**({'strategies':{'cc':{'unavailable':e},**a}if not d else a}if a is not None else{}),**(i or{}),**{k:v for k,v in(('middle_suggestion',o),('asof_date',y),('weekly_week',z),('monthly_rule',l),('historical_volatility',j))if v is not None}}
_b6=lambda a,b,low,high:(lambda c:c.replace(f' {low}-{high} 天','本週或下週')if b=='weekly'else c.replace(f' {low}-{high} 天','標準月選')if b=='monthly'else c)(a.format(low=low,high=high));_d0=lambda a:{d for t in a if(d:=_try(lambda t=t:date.fromisoformat(str(t)),None,ValueError))is not None};_D=lambda a,today,stamp,venue:None if today is None else rules.select_weekly_expiry(_d0(a),today,expiry_day_open_now=rules.expiry_day_open(rules.parse_utc_instant(stamp),venue));_S=lambda a,today,stamp,venue,verified_monthly_expiries=():None if today is None else rules.select_monthly(_d0(a),today,expiry_day_open_now=rules.expiry_day_open(rules.parse_utc_instant(stamp),venue),verified_monthly_expiries=verified_monthly_expiries);_m=lambda b,e,d,f,a=():[c]if(c:=_S(b,e,d,f,a))else[];_g=lambda today,stamp,venue:next(([(b.isoformat(),c)]if c<=rules.MONTHLY_DTE_BUCKET[1]else[]for d in range(4)for e,a in(divmod(today.year*12+today.month-1+d,12),)for b in(rules.third_friday(e,a+1),)for c in((b-today).days,)if c>0 or(c==0 and rules.expiry_day_open(rules.parse_utc_instant(stamp),venue))),[]);_h=lambda a,b,c:f'最近標準月選 {t[0][0]} 未取得可核驗合約資料'if(t:=(_g(a,b,c)if a is not None else[]))else '最近標準月選未取得可核驗合約資料'
def _a5(v,g,o,x,s,D,*,m,A,p,u,h,q,z=None,b=None):
 if not _a(g)or not o:return
 k={c.expiry.isoformat():c for c in o}
 if not(e:=[r for r in x if r.get('expiry')in k and r.get('size')==100 and _g1(r.get('strike'))and(r['strike']>g)and isinstance(r.get('dte'),int)and(0<=r['dte']<=60)]):return
 w=[r for r in e if _l(r.get('bid'),r.get('ask'))];a=max(w,key=lambda r:r['bid']/g*365/rules.effective_days(r['dte']))if w else max(K,key=lambda r:r['last']/g*365/rules.effective_days(r['dte']))if(K:=[r for r in e if _a(r.get('last'))])else min(e,key=lambda r:(r['dte'],r['strike']));y=a['dte'];d=a in w;B=a.get('last')if _a(a.get('last'))else None;t=a['bid']if d else B;H={'kind':'TWO_SIDED'if d else 'NO_TWO_SIDED','strike':a['strike'],'bid':a['bid']if d else None,'ask':a['ask']if d else None,'last':B if not d else None,'annualized_yield':round(t/g*365/rules.effective_days(y),6)if t is not None else None,'oi':a.get('oi')if isinstance(a.get('oi'),int)and a['oi']>=0 else None,'volume':a.get('volume')if isinstance(a.get('volume'),int)and a['volume']>=0 else None};j={'ticker':v,'strategy':'COVERED_CALL','expiry':a['expiry'],'dte':y,'spot':g,'currency':m,'multiplier':100,'quote_basis':'delayed','timestamp':s,'source':A,'provenance':p,'rights_status':u,'suggestions':[],'quote_observation':H,'asof_date':D.isoformat(),'monthly_rule':k[a['expiry']].rule,**(h or{})};i=[r for r in x if r.get('expiry')==a['expiry']and r.get('size')==100];l=[r for r in z or[]if r.get('expiry')==a['expiry']and r.get('size')==100]
 if h is not None and z is not None:
  C={'rights_status':u,'provider_id':h['provider_id'],'quote_basis':'delayed','timestamp':s};f=_K(b,v,m,s);F=_A.calculate_side(i,g,y,f);G=_A.calculate_side(l,g,y,f,put=True);n=_d2(i,l,g,y,C,prepared_calls=F['computed'],prepared_puts=G['computed'],call_reason=F['reason'],put_reason=G['reason']);I,J=_C(n,F,G,k=False)
  if I or J:j['delta_model']=_A.cycle_model_wire(F,G,I,J)
  if f is not None:j['historical_volatility']=f
 else:n={E:{'unavailable':'本輪來源未提供可核驗的賣權資料，無法判定賣權鏈是否缺漏'if z is None else '本輪來源缺少策略報價身分標記，無法核驗賣權策略'}for E in('csp','collar')}
 j['strategies']={'cc':{'unavailable':q},**n};return j
def _B(m,p,H,n,*,l,B,k,A,G,o='US',D=None,v=None,g=None,e=None,s=None,z=None,h=(),j=None):
 w={};a=[];J=D or p;u=_K(j,p,l,n);g=date.fromisoformat(m[0]['expiry'])-timedelta(days=int(m[0]['dte']))if g is None and m else g
 for b,(O,L)in _w.items():
  if b=='weekly':t=_D(e if e is not None else[r['expiry']for r in m if r['strike']and r['size']==100],g,n,o);f=t.expiry.isoformat()if t else None;M=t.week if t else None;d=None;i=None
  else:Q=_m(e if e is not None else[r['expiry']for r in m+(z or[])],g,n,o,h);d=Q[0]if Q else None;f=d.expiry.isoformat()if d else None;M=None;i=d.rule if d else None
  q=[r for r in m if f and r['expiry']==f and r['strike']and(r['size']==100)]
  if not q and b=='monthly'and(d is not None)and(z is not None)and(y:=[r for r in z if r.get('expiry')==f and r.get('size')==100]):w[b]=_c7(p,f,(d.expiry-g).days,H,[],h=l,x=B,p=k,r=A,q=n,y=g.isoformat(),i=s,w=y,l=i,f=u);a.append(_4(o,J,b,'READ',expiry=f,read=True,two_sided=any((_l(r.get('bid'),r.get('ask'))for r in y))));continue
  if not q:C,I=v(b,O,L)if v else(_b6(G,b,O,L),'NO_EXPIRY');a.append(_4(o,J,b,I));w[b]={'unavailable':_diag(f"{(f'最近標準月選 {f} 未取得可核驗合約資料'if d else _h(g,n,o))}；{C}"if b=='monthly'else C)};continue
  F=q[0]['dte'];c=q[0]['expiry'];E=[r for r in q if r['dte']==F]
  if not(x:=[r for r in E if _a(r.get('strike'))and r.get('size')==100]):a.append(_4(o,J,b,'EMPTY',expiry=c));w[b]={'unavailable':_diag(f'{c} 到期之上市買權無有效履約價')};continue
  a.append(_4(o,J,b,'READ',expiry=c,read=True,two_sided=any((_l(r.get('bid'),r.get('ask'))for r in x)),eligible_rows=len(x)));w[b]=_c7(p,c,F,H,E,h=l,x=B,p=k,r=A,q=n,y=g.isoformat()if g else None,z=M,i=s,w=None if z is None else[r for r in z if r.get('expiry')==c and r.get('size')==100],l=i,f=u)
  if b=='monthly'and d is not None and(not w[b].get('suggestions')):
   K=w[b].get('strategies',{}).get('cc')if isinstance(w[b].get('strategies'),dict)else None;N=(K.get('unavailable')if isinstance(K,dict)else None)or w[b].get('strategy_reasons',{}).get('cc')or w[b].get('unavailable')
   if(P:=_a5(p,H,[d],m,n,g,m=l,A=B,p=k,u=A,h=s,q=N,z=z,b=u))is not None:w[b]=P;a[-1]['two_sided']=P['quote_observation']['kind']=='TWO_SIDED'
 return CyclesResult(w,health=a)
def _g8(c):
 def e(g,a):
  if not isinstance(a,str)or len(a)>180:return
  b=re.findall('\\bAS OF\\b',a,re.I);return date(int(h[0].group(3)),m,int(h[0].group(2)))if len((h:=list(_j9.finditer(a))))==1 and len(b)==1 and((m:=_i4.get(h[0].group(1).upper()))is not None)else date.fromisoformat(a)if _c9(a)else date.min if g==0 and(not b)and(not re.match('^\\d{4}-',a))else None
 return _try(lambda:next(iter(f))if len((f:={d for g,t in enumerate((c['data'].get('lastTrade'),(c['data'].get('table')or{}).get('asOf')))if t not in(None,'')and(d:=e(g,t))!=date.min}))==1 and None not in f else None,None,(KeyError,TypeError,ValueError,AttributeError))
_I=lambda a:next((d for c in('%B %d, %Y','%b %d, %Y','%Y-%m-%d')if(d:=_try(lambda f=c:datetime.strptime(b,f).date(),None,ValueError))is not None),None)if isinstance(a,str)and 8<=len((b:=a.strip()))<=40 else None;_x=lambda a:None if isinstance(a,str)and(len((t:=a.strip()))>32 or not _dv('\\$?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\\.[0-9]{1,4})?',t))else _R(t.lstrip('$').replace(',','')if isinstance(a,str)else a)
def _i(a,c,b,d):
 if 'unavailable'in a.get('monthly',{}):
  a['monthly']={'unavailable':_diag(f'{_h(c,b,d)}；補查讀取失敗；是否上市未確認')}
  for h in a.health:
   if h['cycle']=='monthly':h.update(status='READ_ERROR',read=False,two_sided=False)
 return a
def _c0(c):a=_M(c);b=[]if a['data']['table']['rows']is None else a['data']['table']['rows'];_cg(isinstance(b,list),'UNREADABLE_OPTION_ROWS');return(b,_g8(a))
def nasdaq_us_options(symbol,spot,today,stamp,*,historical_volatility=None):
 E=min((w[0]for w in _w.values()));B=max((w[1]for w in _w.values()));A=urllib.parse.quote(symbol.replace('-','.').lower())
 try:x,z=_c0(_c8.format(symbol=A,start=(today+timedelta(days=E)).isoformat(),end=(today+timedelta(days=B)).isoformat()))
 except Exception:return CyclesResult({c:{'unavailable':'Nasdaq 期權鏈讀取失敗'}for c in _w},health=[_4('US',symbol,c,'READ_ERROR')for c in _w])
 p=rules.exchange_date(rules.parse_utc_instant(stamp),'US');k=lambda d:d is not None and d<=p and(0<=(today-d).days<=_Z)
 if x and(not k(z)):return CyclesResult({c:{'unavailable':_d5}for c in _w},health=[_4('US',symbol,c,'STALE_ASOF')for c in _w])
 i=[];n=[];saw_put_side=False;a=bool(x);e={};b=False
 def h(g,q,expected_expiry=None):
  nonlocal saw_put_side;t=None
  for l in(r for r in g if isinstance(r,dict)):
   if l.get('expirygroup'):t=_I(l['expirygroup'])
   elif not((j:=(_I(l.get('expirationDate'))or t))is None or(expected_expiry is not None and j.isoformat()!=expected_expiry)or(not _a((y:=_x(l.get('strike')))))):
    v=j.isoformat();D=(j-today).days
    if q is not None:e[v]=q.isoformat()
    m=lambda s:{'expiry':v,'dte':D,'strike':y,'bid':_y(l.get(f'{s}_Bid'),_x),'ask':_y(l.get(f'{s}_Ask'),_x),'iv':None,'oi':_j7(l.get(f'{s}_Openinterest')),'volume':_j7(l.get(f'{s}_Volume')),'size':100};i.append({**m('c'),'last':_x(l.get('c_Last')),'delta':None})
    if 'p_Bid'in l or 'p_Ask'in l:saw_put_side=True;n.append(m('p'))
  return
 h(x,z)
 if not _m([r['expiry']for r in i+n],today,stamp,'US'):
  for f,_ in _g(today,stamp,'US'):
   if any((r['expiry']==f for r in i+n)):break
   try:
    g,o=_c0(_c8.format(symbol=A,start=f,end=f));a=a or bool(g)
    if k(o):h(g,o,expected_expiry=f)
   except(ValueError,TypeError,KeyError,AttributeError,OSError):b=True;continue
   if any((r['expiry']==f for r in i+n)):break
 if not i and(not n):C='Nasdaq US 已回應鏈資料，但到期日／履約價／買賣欄位無法解析為經核驗標準契約（非證明未上市）'if a else 'Nasdaq US 本次回應無期權鏈資料；是否上市未確認';u=CyclesResult({c:{'unavailable':_diag(f"{_h(today,stamp,'US')}；{C}")if c=='monthly'else C}for c in _w},health=[_4('US',symbol,c,'SOURCE_ROWS_NOT_TYPED'if a else 'EMPTY_RESPONSE')for c in _w]);return _i(u,today,stamp,'US')if b else u
 u=_B(i,symbol,spot,stamp,l='USD',B='Nasdaq US option chain (public quote page API, delayed; Yahoo fallback)',k=f"https://www.nasdaq.com/market-activity/stocks/{symbol.replace('-','.').lower()}/option-chain",A=_c2,G='Nasdaq 無 {low}-{high} 天到期的上市期權',o='US',D=symbol,g=today,s=_b1,z=n if saw_put_side else None,j=historical_volatility)
 for c in u.values():
  if 'unavailable'not in c and c.get('expiry')in e:c['source_quote_date']=e[c['expiry']]
 return _i(u,today,stamp,'US')if b else u
_i3=lambda a:isinstance(a,dict)and(('unavailable'in a and any((b in str(t)for t in(a.get('unavailable',''),*((a.get('strategy_reasons')or{}).values()if isinstance(a.get('strategy_reasons'),dict)else()))for b in('讀取失敗','Yahoo Finance 期權到期日清單','標準月選鏈無可驗證合約資料','無有效雙邊報價','缺少有效'))))or('unavailable'not in a and not a.get('suggestions')and isinstance(q:=a.get('quote_observation'),dict)and q.get('kind')=='NO_TWO_SIDED'))
def _j8(b,j,i,g,*,a=None):
 d=_try(lambda:_j4(b,j,i,g,d=a),lambda:CyclesResult({c:{'unavailable':'期權鏈讀取失敗'}for c in _w},health=[_4('US',b,c,'READ_ERROR')for c in _w]));l=list(getattr(d,'health',[])or[])
 if not(e:=[c for c in _w if _i3(d.get(c))]):return d if isinstance(d,CyclesResult)else CyclesResult(d,health=l)
 m=nasdaq_us_options(b,j,i,g,historical_volatility=a);n=list(getattr(m,'health',[])or[]);f=[h for h in l if h.get('cycle')not in e]
 for c in e:
  k=m.get(c)or{'unavailable':''};y_rd=any((h.get('cycle')==c and h.get('status')=='READ'and h.get('read')is True for h in l))
  if 'unavailable'not in k and(not _i3(k)or not y_rd):d[c]=k;f.extend((h for h in n if h.get('cycle')==c))
  elif y_rd:f.extend((h for h in l if h.get('cycle')==c))
  else:f.extend((h for h in n if h.get('cycle')==c));d[c]={'unavailable':'期權鏈讀取失敗（Yahoo 與 Nasdaq 備援）'}if any((h.get('cycle')==c and h.get('status')in('READ_ERROR','EXPIRY_LIST_ERROR')for h in l))and any((h.get('cycle')==c and h.get('status')=='READ_ERROR' for h in n))else{'unavailable':str(k['unavailable'])}
 return CyclesResult(d,health=f)
def _f9(blob):
 import ctypes;from ctypes import wintypes
 class Blob(ctypes.Structure):_fields_=[('cbData',wintypes.DWORD),('pbData',ctypes.POINTER(ctypes.c_char))]
 c=ctypes.create_string_buffer(blob,len(blob));b=Blob(len(blob),ctypes.cast(c,ctypes.POINTER(ctypes.c_char)));a=Blob();_cg(ctypes.windll.crypt32.CryptUnprotectData(ctypes.byref(b),None,None,None,None,0,ctypes.byref(a)),'DPAPI_UNPROTECT_FAILED',OSError)
 try:return ctypes.string_at(a.pbData,a.cbData).decode('utf-16-le')
 finally:ctypes.windll.kernel32.LocalFree(a.pbData)
_f6=lambda:a if(a:=os.getenv('ALPHAVANTAGE_API_KEY','').strip())else _try(lambda:_f9(bytes.fromhex((Path(json.loads(Path(os.environ['LOCALAPPDATA'],'InvestorIntelligence','install-state.json').read_text('utf-8-sig'))['user_config_root'])/_c1).read_text('utf-8-sig').strip())).strip()or None)
def _H(d,a=False):
 with _i5:
  b=_try(lambda:json.loads(_s.read_text('utf-8')),{},(OSError,ValueError));c=int(b.get('calls',0))if isinstance(b,dict)and b.get('date')==d else 0
  if not a and c>=_v:return False
  _s.parent.mkdir(parents=True,exist_ok=True);_s.write_text(json.dumps({'date':d,'calls':_v if a else c+1}),'utf-8');return True
def _e7(b,d):
 if not(h:=_f6())or not _H(d[:10])or(not isinstance((e:=_try(lambda:_M(_U.format(symbol=urllib.parse.quote(b))+'&'+urllib.parse.urlencode({'apikey':h})))),dict)):return
 if 'Information'in e or 'Note'in e:_H(d[:10],a=True);return
 return(lambda f:(lambda c,a,g:None if _fb(g)is None or not c or c<=0 else{'symbol':b,'display':b,'price':c,'previous_close':a,'change_pct':c/a-1 if a else None,'currency':'USD','asof':g,'fetched_at':iso(utc_now()),'source':'Alpha Vantage GLOBAL_QUOTE（免費金鑰，最近交易日；Yahoo 備援）','source_url':_U.format(symbol=urllib.parse.quote(b))})(_R(f.get('05. price')),_R(f.get('08. previous close')),f.get('07. latest trading day')))(e.get('Global Quote')or{})
_d9,_d1=(lambda table,*,expiry=None,dte=None,include_last=False:[{'strike':float(b),'bid':_y(getattr(a,'bid',None)),'ask':_y(getattr(a,'ask',None)),'iv':_R(getattr(a,'impliedVolatility',None)),'oi':_j7(getattr(a,'openInterest',None)),'volume':_j7(getattr(a,'volume',None)),**({'last':_R(getattr(a,'lastPrice',None))}if include_last else{}),**({'expiry':expiry,'dte':dte,'size':100}if expiry is not None else{})}for a in table.itertuples()if _a1(a)and(b:=_R(getattr(a,'strike',None)))is not None and _a(b)],lambda option_chain:_try(lambda:None if(t:=getattr(option_chain,'puts',None))is None else _d9(t)))
def _j4(e,E,j,o,*,d=None):
 import yfinance as yf;u=yf.Ticker(e);v={};a=[];I='Yahoo Finance option chain (unofficial, delayed)';D=f'https://finance.yahoo.com/quote/{e}/options'
 try:w=u.options;f=list(w)if w is not None else[];b=False
 except Exception:f=[];b=True
 for c,(G,C)in _w.items():
  if c=='weekly'and(b or not f):a.append(_4('US',e,c,'EXPIRY_LIST_ERROR'if b else 'EMPTY_RESPONSE'));v[c]={'unavailable':'Yahoo 週選到期日清單讀取失敗；是否上市尚無法驗證'if b else _b6('無 {low}-{high} 天到期的上市期權（Yahoo Finance 期權到期日清單）',c,G,C)};continue
  n=_D(f,j,o,'US')if c=='weekly'else None;L=[]if c=='weekly'else _m(f,j,o,'US');J=n.week if n else None;q=L[0].rule if L else None;g=[(n.expiry.isoformat(),(n.expiry-j).days)]if n else[]if c=='weekly'else[(s.expiry.isoformat(),(s.expiry-j).days)for s in L]or _g(j,o,'US')
  if not g:a.append(_4('US',e,c,'NO_EXPIRY'));v[c]={'unavailable':_b6('無 {low}-{high} 天到期的上市期權（Yahoo Finance 期權到期日清單）',c,G,C)};continue
  if c=='monthly':
   i=[];k=[];t=False;A=0
   for x,B in g:
    try:
     p=u.option_chain(x);i.extend(_d9(p.calls,expiry=x,dte=B,include_last=True))
     if(H:=_d1(p))is not None:t=True;k.extend(({**r,'expiry':x,'dte':B,'size':100}for r in H))
    except Exception:A+=1;continue
   if not i and(not k):F=any((_c9(r)and 0<=(date.fromisoformat(r)-j).days<=60 for r in f));N='EXPIRY_LIST_ERROR'if b else 'EMPTY_RESPONSE'if not f else 'NO_EXPIRY'if not F else 'READ_ERROR'if A>0 else 'EMPTY_RESPONSE';a.append(_4('US',e,'monthly',N,expiry=None if N in('EXPIRY_LIST_ERROR','NO_EXPIRY')or not f else g[0][0]));v['monthly']={'unavailable':f"{_h(j,o,'US')}；{('Yahoo 到期日清單讀取失敗；已獨立補查標準月到期日但未取得可核驗合約'if b else 'Yahoo 標準月選鏈無可驗證合約資料；已補查標準到期日但來源未回傳可核驗合約（不能推定未上市）')}"};continue
   M=_B(i,e,E,o,l='USD',B=I,k=D,A=_a2,G='Yahoo 交易所到期清單沒有最近標準月選',o='US',D=e,g=j,e=sorted({r['expiry']for r in i+k}),s=_F,z=k if t else None,j=d);v['monthly']=M['monthly'];a.extend((h for h in M.health if h.get('cycle')=='monthly'));continue
  l,K=g[0]
  try:m=u.option_chain(l);y=_d9(m.calls)
  except Exception:a.append(_4('US',e,c,'READ_ERROR',expiry=l));v[c]={'unavailable':'期權鏈讀取失敗'};continue
  z=_d1(m)
  if not y:a.append(_4('US',e,c,'EMPTY_RESPONSE',expiry=l));v[c]={'unavailable':'Yahoo 本次有鏈回應但買權欄位／標準100股美元合約無法解析（非證明未上市）'}
  else:a.append(_4('US',e,c,'READ',expiry=l,read=True,two_sided=any((_l(r['bid'],r['ask'])for r in y)),eligible_rows=len(y)));v[c]=_c7(e,l,K,E,y,h='USD',x=I,p=f'{D}?date={l}',r=_a2,q=o,y=j.isoformat(),z=J,i=_F,w=z,l=q,f=d)
 return CyclesResult(v,health=a)
_T=lambda v:'UNKNOWN'if not isinstance(v,str)or not v.strip()else 'OK'if v==SEK else 'CONFLICT'if _dv('[A-Z]{3}',v)else 'UNKNOWN';_b3=lambda a:_E if a is _j5 or(isinstance(a,str)and a=='')else _T(a);_P=lambda b,a,today:_J(b,a,today,c=False);_O=lambda c,b,a:d if(e:=_J(c,b,a,c=True))[0]=='OK'and(d:=e[1])is not None else e[0];_b=lambda symbol,status,a:CyclesResult({c:{'unavailable':_diag(a)}for c in _w},health=[_4('STOCKHOLM',symbol,c,status)for c in _w]);_i9=lambda a:'UNKNOWN'if a is None or isinstance(a,bool)else('OK'if a==100 else 'NONSTANDARD'if a>0 else 'UNKNOWN')if isinstance(a,int)else('UNKNOWN'if not _jk(a)or a<=0 else 'OK'if a==100.0 else 'NONSTANDARD')if isinstance(a,float)else('UNKNOWN'if(n:=Decimal(a))<=0 else 'OK'if n==_h4 else 'NONSTANDARD')if isinstance(a,str)and len(a)<=_f3 and _e9.fullmatch(a)else 'UNKNOWN'
def _c5(b,d,a,c,*,f=False):
 if not b.startswith(d)or not(m:=(_f0 if f else _d3).fullmatch(b[len(d):])):return False
 i,g,e,h=m.groups();return int(i)==a.year%10 and g==(_f1 if f else _e5)[a.month-1]and(e is None or int(e)==a.day)and(Decimal(h)==c)
_b7=lambda a:_R(a.replace(',','.')if isinstance(a,str)and ','in a and(not('.'in a or len(a)>24 or(not _dv('(?:0|[1-9][0-9]{0,6}),[0-9]{1,4}',a))))else None if isinstance(a,str)and ','in a else a);_h7=lambda a:None if isinstance(a,bool)else(Decimal(a)if 0<a<1000000 else None)if isinstance(a,int)else s if isinstance(a,str)and len(a)<=12 and _d6.fullmatch(a)and((s:=Decimal(a.replace(',','')))>0)else None
def _e(b,*,h=False):
 if not isinstance(b,dict)or not isinstance(b.get('assetClass'),str)or b['assetClass'].strip().upper()!='OPTIONS'or(not isinstance((f:=b.get('fullName')),str))or(len(f)>120)or(not(m:=(_f8 if h else _f4).fullmatch(f)))or(m.group(3)not in _e8)or((a:=_h7(b.get('strikePrice')))is None)or(a!=Decimal(m.group(5)))or(not isinstance((e:=b.get('expirationDate')),str))or(len(e)!=10):return
 if(d:=_try(lambda:(date(2000+int(m.group(4)),_e8[m.group(3)],int(m.group(2))),date.fromisoformat(e)),None,ValueError))is None:return
 g=m.group(1);c=b.get('symbol');return(g,d[1],a)if d[1]==d[0]and isinstance(c,str)and _c5(c,g,d[1],a,f=h)else None
_a6=lambda c:next(iter(b))if len((b:={a[0]for r in c if(a:=(_e(r)or _e(r,h=True)))is not None}))==1 else None
def _J(a,i,h,*,c):
 f='NONE'if c else 'IGNORE'
 if not isinstance(a,dict):return('NONE'if c else 'MALFORMED',None)
 if not isinstance(a.get('assetClass'),str)or a['assetClass'].strip().upper()!='OPTIONS':return(f,None)
 if not isinstance((e:=a.get('fullName')),str)or len(e)>120:return('MALFORMED',None)
 if not e.endswith('P'if c else 'C')or e.endswith('FUTP'if c else 'FUTC'):return(f,None)
 if(d:=_e(a,h=c))is None or d[0]!=i:return('MALFORMED',None)
 _,g,b=d;return('OK'if c else 'CALL',{'expiry':a['expirationDate'],'dte':(g-h).days,'strike':float(b),'ccy':_b3(a.get('currency',_j5)),'size':_i9(a.get('contractSize')),'bid':_y(a.get('bidPrice'),_b7),'ask':_y(a.get('askPrice'),_b7),'oi':_j7(a.get('openInterest')),'volume':_j7(a.get('volume')),**({}if c else{'last':_b7(a.get('lastPrice')or a.get('lastSalePrice'))})})
def _a7(d,k,g,h,l,o,n):
 if h is None and any((_e(r)or _e(r,h=True)for r in k)):return d
 e={f[1].isoformat()for r in k if isinstance(r,dict)and isinstance((p:=r.get('symbol')),str)and p.endswith('X')and((f:=_e({**r,'symbol':p[:-1]}))is not None)and(h is None or f[0]==h)and(float(f[2])>l)}-{c['expiry']for c in g if c['strike']>l};m=e|{c['expiry']for c in g};b='價外買權僅有原生代號帶X之系列，未核驗是否為調整後系列；不提供建議'
 for j,a in d.items():
  if not((i:=(_D if j=='weekly'else _S)(m,o,n,'STOCKHOLM'))is None or i.expiry.isoformat()not in e or a.get('suggestions')):
   if 'unavailable'in a:a['unavailable']=b
   elif isinstance(a.get('strategies'),dict):
    a['strategies']['cc']={'unavailable':b}
    if 'unavailable'in a['strategies'].get('collar',{}):a['strategies']['collar']={'unavailable':b}
 return d
def _a4(d,*,a=False):e=_M(_a0.format(orderbook=d));b=e['data']['instrumentListing']['rows'];f=e.get('messages');c=isinstance(f,dict)and f.get('code')=='NO_INST_FOUND';return(None,'NO_INST_FOUND'if not b else 'READ_ERROR','Nasdaq Nordic 回應查無此標的期權商品；是否上市未確認'if not b else 'Nasdaq Nordic 回應狀態與期權鏈內容矛盾，無法核驗')if a and c else(None,'READ_ERROR','Nasdaq Nordic 期權鏈回應格式無效（讀取或解析失敗）')if not isinstance((b:=([]if b is None and c else b)),list)else(b,None,None)
def nordic_options(symbol,base,spot,today,stamp,orderbook=None,*,spot_currency=None,historical_volatility=None):
 F=base.replace('-',' ');f=_h5
 try:
  if not orderbook:P=_M(_i0.format(symbol=urllib.parse.quote(F)))['data']or[];O=next((i for g in P for i in g['instruments']if i.get('assetClass')=='SHARES'and i.get('symbol','').upper()==F.upper()));orderbook=O['orderbookId'];f=O.get('currency')
  n,E,L=_a4(orderbook,a=True)
 except StopIteration:return _b(symbol,'UNDERLYING_NOT_FOUND','Nasdaq Nordic 回應未找到可核驗標的股票商品；是否上市未確認')
 except Exception:return _b(symbol,'READ_ERROR','Nasdaq Nordic 期權鏈讀取或解析失敗')
 if E:return _b(symbol,E,L or '')
 I=[_T(spot_currency)]+([]if f is _h5 else[_T(f)])
 if 'CONFLICT'in I:return _b(symbol,'UNDERLYING_CURRENCY_CONFLICT','標的報價或上市幣別與 SEK 不符；不推薦')
 if any((s!='OK' for s in I)):return _b(symbol,'UNDERLYING_CURRENCY_UNCONFIRMED','標的報價或上市幣別未確認為 SEK；不推薦')
 j=False;b=False
 def z():
  if(H:=_a4(orderbook))[1]is None and H[0]is not None:return H[0]
  raise ValueError('UNREADABLE_TARGETED_OPTION_ROWS')
 if not n:
  j=True
  if(a2:=_try(z,None,(TypeError,ValueError,KeyError,AttributeError,OSError)))is None:b=True
  else:n=a2
  if not n:D=_b(symbol,'EMPTY_RESPONSE','本次來源回應無可用之買權紀錄；是否上市未確認');D['monthly']['unavailable']=_diag(f"{_h(today,stamp,'STOCKHOLM')}；{D['monthly']['unavailable']}");return _i(D,today,stamp,'STOCKHOLM')if b else D
 v=_a6(n);a=[];h=[];w=False;o=0
 for Z in n:
  if(Y:=_O(Z,v,today))!='NONE':
   w=True
   if isinstance(Y,dict):h.append(Y)
  else:
   S,V=_P(Z,v,today)
   if S=='CALL':a.append(V)
   o+=int(S=='MALFORMED')
 if not a:return _a7(_b(symbol,'MALFORMED_ROWS','Nasdaq Nordic 已回應買權列，但合約名稱／原生代號／履約價與到期日未能同時核驗；未解析者不可推定未上市'),n,a,v,spot,today,stamp)if o else _b(symbol,'NO_EXPIRY','本次來源回應無可用之買權紀錄；是否上市未確認')
 l={e for e,_ in _g(today,stamp,'STOCKHOLM')}
 if not j and l and(not _m([x['expiry']for x in a],today,stamp,'STOCKHOLM')):
  if(q:=_try(z,None,(TypeError,ValueError,KeyError,AttributeError,OSError)))is None:b=True
  else:
   if _a6([*n,*q])!=v:return _b(symbol,'MALFORMED_ROWS','Nasdaq Nordic 有互相衝突之合約根代號；同一標的訂單簿的跨次鏈回應未能同時核驗')
   J={(x['expiry'],x['strike'])for x in a};K={(x['expiry'],x['strike'])for x in h}
   for sr in q:
    if isinstance((vp:=_O(sr,v,today)),dict)and vp['expiry']in l and((k:=(vp['expiry'],vp['strike']))not in K):h.append(vp)or K.add(k)or(w:=True)
    elif(vc:=_P(sr,v,today))[0]=='CALL'and vc[1]['expiry']in l and((k:=(vc[1]['expiry'],vc[1]['strike']))not in J):a.append(vc[1])or J.add(k)
   n=[*n,*q]
 y=rules.expiry_day_open(rules.parse_utc_instant(stamp),'STOCKHOLM')
 def C(u,T,M):
  A=(_D if u=='weekly'else _S)([c['expiry']for c in a],today,stamp,'STOCKHOLM');t=[c for c in a if A and c['expiry']==A.expiry.isoformat()];T,M=(0,(rules.weekly_window_end(today)-today).days)if u=='weekly'else(T,M)
  if t:U=[m for W,m in((any((c['size']=='NONSTANDARD' for c in t)),'合約單位非標準100股'),(any((c['ccy']=='CONFLICT' for c in t)),'合約幣別與 SEK 不符'),(any((c['size']=='UNKNOWN'or c['ccy']=='UNKNOWN' for c in t)),'合約單位或幣別來源未確認'))if W];return(f"本次回應有 {A.expiry.isoformat()}（{t[0]['dte']}天）{('週選'if u=='weekly'else '標準月選')}上市買權；{'、'.join(U)}，不推薦",'TERMS_REFUSED')
  if o:return(f"本次來源回應含無法解析之列；無法確認{('本週或下週'if u=='weekly'else '標準月選')}是否有買權",'MALFORMED_ROWS')
  N=sorted({c['expiry']:c['dte']for c in a if c['dte']>=(0 if y else 1)}.items(),key=lambda i:(min(abs(i[1]-T),abs(i[1]-M))if u=='weekly'else 0,i[1]))[:2];X='、'.join((f'{e}（{d}天）' for e,d in N));return(f"本次回應有上市買權；{('所列到期不在本週或下週策略範圍'if u=='weekly'else '所列到期無標準月選（第三個星期五）')}"+(f'（最近到期 {X}）'if X else ''),'NO_EXPIRY')
 R=tuple('expiry dte strike bid ask oi volume'.split());G=lambda r:r['ccy']in('OK',_E)and r['size']=='OK';Q=[{**{k:c[k]for k in R},'size':100,'last':c.get('last')}for c in a if G(c)];B=[{**{k:p[k]for k in R},'size':100}for p in h if G(p)];D=_a7(_B(Q,symbol,spot,stamp,l=SEK,B=_i1,k=_a0.format(orderbook=orderbook),A=_e3,G='',o='STOCKHOLM',D=symbol,v=C,g=today,e=[c['expiry']for c in a],s=_c3,z=B if w else None,j=historical_volatility),n,a,v,spot,today,stamp);return _i(D,today,stamp,'STOCKHOLM')if b else D
_a8=lambda a:None if isinstance(a,bool)or not isinstance(a,(int,float))or(not _jk(a))or(a<=0)else _try(lambda:iso(datetime.fromtimestamp(a,_br)),None,(ValueError,OverflowError,OSError))
def observe(symbol,today,stamp,orderbook=None):
 import yfinance as yf;price=previous=currency=asof=None
 def e():
  nonlocal price,previous,currency,asof;b=yf.Ticker(symbol);d=b.fast_info;price=_R(d.get('lastPrice'));previous=_R(d.get('previousClose'));currency=d.get('currency')
  if(j:=_R((g:=_try(b.get_history_metadata,{})).get('regularMarketPrice')))and j>0:price=j;currency=g.get('currency')or currency;asof=_a8(g.get('regularMarketTime'))
 _try(e);f=symbol.split('.')[0]if symbol.endswith('.ST')else symbol
 if not price and(not(i:=(_e7(symbol,stamp)if '.'not in symbol else None))):return
 a,price=({'symbol':symbol,'display':f,'price':price,'previous_close':previous,'change_pct':price/previous-1 if previous else None,'currency':currency,'asof':asof,'fetched_at':iso(utc_now()),'source':'Yahoo Finance (unofficial, delayed)','source_url':f'https://finance.yahoo.com/quote/{symbol}'},price)if price else(i,i['price'])
 try:h=Observation(a,symbol,_j8(symbol,price,today,stamp,a=load_historical_volatility(symbol,a.get('currency'),stamp)))if '.'not in symbol else Observation(a,symbol,nordic_options(symbol,f,price,today,stamp,orderbook,spot_currency=a.get('currency'),historical_volatility=load_historical_volatility(symbol,a.get('currency'),stamp)))if symbol.endswith('.ST')else None
 except Exception:return Observation(a,symbol,CyclesResult({c:{'unavailable':'期權鏈讀取失敗'}for c in _w},health=[_4('STOCKHOLM'if symbol.endswith('.ST')else 'US',symbol,c,'READ_ERROR')for c in _w]))
 return h if h is not None else Observation(a,symbol,{})
_g9=lambda symbol,today,stamp,orderbook,a=math.inf:None if time.monotonic()>a else _try(lambda:observe(symbol,today,stamp,orderbook))
def collect(symbols,work,deadline):
 a=list(reversed(symbols));b={};d=threading.Lock()
 def e():
  _j1.deadline=deadline
  while True:
   with d:
    if not a or time.monotonic()>deadline:return
    f=a.pop()
   g=work(f)
   with d:
    if time.monotonic()<=deadline:b[f]=g
 c=[threading.Thread(target=e,name=f'observe-{i}',daemon=True)for i in range(min(_k1,len(symbols)))]
 for t in c:t.start()
 for t in c:t.join(None if math.isinf(deadline)else max(0.0,deadline-time.monotonic()))
 with d:return dict(b)
def build(now,deadline_seconds=None):
 try:return _k2(now,_Y if deadline_seconds is None else deadline_seconds)
 finally:_e0[0]=math.inf
def _k2(q,b):
 p=_CARRY[0];l=time.monotonic();i=_e0[0]=l+b;t=iso(q);o=collect(['universe'],lambda _:_h9(q),l+b*_g4).get('universe')or _h0(q);e=dict(o.get('sweden')or{});d=list(dict.fromkeys(universe()+list(o.get('us')or[])+list(e)));j=collect(d,lambda s:_g9(s,rules.exchange_date(q,'STOCKHOLM'if s.endswith('.ST')else 'US'),t,e.get(s),i),i);n={};h={};c=[]
 for u in d:
  if(r:=j.get(u))is not None:
   n[u]=r[0]
   if r[2]:h[r[1]]=r[2]
   if(x:=(getattr(r,'health',None)or getattr(r[2],'health',None)or(r[3]if len(r)>=4 else None))):c.extend(x)
 if p is not None:_try(lambda:p.update(h,c,q))
 f={};a={v:{'read':0,'healthy':0,'expiry_list_error':0,'empty_response':0,'no_expiry':0,'read_error':0,'empty':0}for v in('US','STOCKHOLM')}
 for g in c:
  if(v:=g.get('venue'))in a:
   if(w:=g.get('status'))in('EXPIRY_LIST_ERROR','EMPTY_RESPONSE','NO_EXPIRY','READ_ERROR','EMPTY'):a[v].__setitem__(w.lower(),a[v][w.lower()]+1)
   if g.get('read')and g.get('expiry'):k=(v,g['underlying'],g['expiry']);f[k]=f.get(k,False)or bool(g.get('two_sided'))
 [a[v].__setitem__('read',a[v]['read']+1)or a[v].__setitem__('healthy',a[v]['healthy']+int(m))for(v,_,_),m in f.items()];return{'schema':'v213-market-observations-v2','generated_at':t,'quotes':n,'options':h,'note':'Delayed public observations; not an order, not a recommendation to trade.','collection':{'underlyings':len(d),'unfinished':len(d)-len(j),'deadline_seconds':b,'chain_health':a}}
_f2='v213-options-carry-v1';_g6='options_carry_forward.json';_j6='V213_OPTIONS_CARRY_STATE';_g5=8000000;PERIODS=('weekly','monthly');_W='所選到期無有效雙邊報價';_V='yahoo_finance_option_chain';_g3=_bg('^[A-Z0-9][A-Z0-9\\-]{0,15}$');_h2=frozenset(set('ticker strategy expiry dte spot currency multiplier quote_basis timestamp source provenance rights_status provider_id jurisdiction venue instrument_kind publication_scope suggestions middle_suggestion asof_date weekly_week monthly_rule strategies source_quote_date historical_volatility delta_model'.split()));_e4=_h2-set('middle_suggestion weekly_week monthly_rule strategies source_quote_date historical_volatility'.split());_g7=frozenset(set('role strike bid ask mid limit_price premium_per_contract period_yield annualized_yield upside_to_strike delta delta_basis iv oi volume spread_pct'.split()));_a9=lambda a=None:Path(b)if(b:=os.environ.get(_j6,'').strip())else(Path(a).parent if a is not None else ROOT/'data'/'cache')/_g6
def _i2(b):
 if not isinstance(b,dict)or not _e4<=set(b)<=_h2:return False
 a=b.get('suggestions');c=[*(a if isinstance(a,list)else[]),*([b['middle_suggestion']]if 'middle_suggestion'in b else[])];return(bool(c)or isinstance(b.get('strategies'),dict))and all((isinstance(i,dict)and set(i)==_g7 for i in c))
_z=lambda c,e,a,g:_try(lambda:False if e not in PERIODS or not isinstance(c,str)or(not _g3.fullmatch(c))or(not _i2(a))or(a['ticker']!=c)or(a['quote_basis']!='delayed')or(a['provider_id']!=_V)or(not isinstance(a['timestamp'],str))or(not a['timestamp'].endswith('Z'))else(((b:=core.parse_utc_instant(a['timestamp'])),(f:=rules.exchange_date(g,'US')),(d:=date.fromisoformat(a['expiry']))),False if not rules.us_regular_session_open(b)or not 0<=(g-b).total_seconds()<=CARRIED_MAX_AGE_SECONDS or d<f or(d==f and(not rules.expiry_day_open(g,'US')))else(validate_covered_call_cycle(a,evaluated_at=b,document_at=a['timestamp'],period=e),has_two_sided_recommendations(a))[-1])[-1],False,(MarketProductValidationError,KeyError,TypeError,ValueError,AttributeError,OverflowError))
def _j3(h,j,b=None):
 if(i:=_try(lambda:None if h.stat().st_size>_g5 or not isinstance((d:=json.loads(h.read_bytes().decode())),dict)or set(d)!={'schema','generated_at','cycles'}or(d['schema']!=_f2)or(not isinstance(d['cycles'],dict))else d,None,(OSError,ValueError)))is None:return{}
 if b is not None:b[0]=sum((len(k)for k in i['cycles'].values()if isinstance(k,dict)))
 g={}
 for e,a in i['cycles'].items():
  if isinstance(a,dict):
   for c,f in a.items():
    if _z(e,c,f,j):g.setdefault(e,{})[c]=f
 return g
class CarryForward:
 def __init__(self,path=None,*,policy=None):self.path,self._policy,self.cycles,self.summary=(Path(path)if path is not None else _a9(),policy,{},{'state_entries':0,'captured':0,'carried':0});self.dirty=self._loaded=False
 def _policy_for(self,now):self._policy=_b8.load_public_option_policy(today=now.astimezone(_br).date())if self._policy is None else self._policy;return self._policy
 def load(self,now):b=[0];self.cycles=_j3(self.path,now,b);self._loaded=True;self.summary['state_entries']=a=sum((len(c)for c in self.cycles.values()));self.dirty=self.dirty or b[0]>a
 def capture(self,options,now):
  not self._loaded and self.load(now);f=copy.deepcopy(self.cycles);a=0;g=self._policy_for(now)
  for t in list(self.cycles):
   for p in list(self.cycles[t]):
    if not _z(t,p,self.cycles[t][p],now):self.cycles[t].pop(p,None)
   if not self.cycles[t]:self.cycles.pop(t,None)
  if rules.us_regular_session_open(now):
   for e,d in((t,h)for t,h in options.items()if isinstance(h,dict)):
    for b in PERIODS:
     if isinstance((c:=d.get(b)),dict)and 'unavailable'not in c and(c.get('provider_id')==_V)and(_b8.public_option_cycle_admission(c,g)is None)and _z(e,b,c,now):self.cycles.setdefault(e,{})[b]=copy.deepcopy(c);a=a+1
  self.dirty=self.dirty or self.cycles!=f;self.summary['captured']=a;return a
 def _carried(self,ticker,period,expiry,now):
  if(b:=self.cycles.get(ticker,{}).get(period))is None or b.get('expiry')!=expiry or(not _z(ticker,period,b,now)):return
  a=copy.deepcopy(b);a['quote_basis']=CARRIED_QUOTE_BASIS
  for c in(a.get('strategies')or{}).values():
   if isinstance(c,dict)and 'quote_basis'in c:c['quote_basis']=CARRIED_QUOTE_BASIS
  return _try(lambda:a if _b8.public_option_cycle_admission(a,self._policy_for(now))is None and(validate_covered_call_cycle(a,evaluated_at=now,document_at=iso(now),period=period,allow_previous_session=True)or True)else None,None,(MarketProductValidationError,TypeError,ValueError,KeyError,AttributeError,OverflowError))
 def apply(self,options,health,now):
  not self._loaded and self.load(now);g=0
  for a in health:
   if not(isinstance(a,dict)and a.get('venue')=='US'and(a.get('status')=='READ')and(a.get('read')is True)and(a.get('two_sided')is False)and(a.get('cycle')in PERIODS)and isinstance(a.get('expiry'),str)and isinstance(a.get('underlying'),str))or((k:=a['underlying']),(f:=a['cycle']),(d:=options.get(k)),not isinstance((c:=(d.get(f)if isinstance(d,dict)else None)),dict))[-1]:continue
   l='unavailable'in c and set(c)<={'unavailable','strategy_reasons'}and any((_W in str(t)for t in(c['unavailable'],*((c.get('strategy_reasons')or{}).values()if isinstance(c.get('strategy_reasons'),dict)else()))));e=c.get('strategies');j=not c.get('strategies')
   if isinstance(e,dict)and e and all((isinstance(b,dict)and 'unavailable'in b for b in e.values()))and((j:=_try(lambda:(validate_strategies(c),True)[-1],None,MarketProductValidationError))is None):continue
   h=f=='monthly'and c.get('quote_basis')=='delayed'and isinstance(c.get('quote_observation'),dict)and(c['quote_observation'].get('kind')=='NO_TWO_SIDED')and(c.get('suggestions')==[])and j
   if(l or h)and(i:=self._carried(k,f,a['expiry'],now))is not None:d[f]=i;g+=1;a['two_sided']=a['carried']=True
  self.summary['carried']=g;return g
 def update(self,options,health,now):self.load(now);self.capture(options,now);self.apply(options,list(health),now);return dict(self.summary)
 def save(self,now):return False if not self.dirty else _try(lambda:(_cl(self.path,{'schema':_f2,'generated_at':iso(now),'cycles':self.cycles},ensure_ascii=False,separators=(',',':'),allow_nan=False),setattr(self,'dirty',False),True)[-1],False,(OSError,ValueError))
def main(argv=None):
 q=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
 for k,s in(('--output',{'type':Path,'default':OUTPUT}),('--if-older-than-hours',{'type':float,'default':0.0}),('--carry-state',{'type':Path,'default':None}),('--no-carry',{'action':'store_true'})):q.add_argument(k,**s)
 h=q.parse_args(list(argv)if argv is not None else None);e=Path(h.output);i=utc_now();b=None if h.no_carry else CarryForward(h.carry_state if h.carry_state is not None else _a9(e))
 if h.if_older_than_hours>0 and e.exists()and((o:=_try(lambda:(i-datetime.strptime(json.loads(e.read_text('utf-8'))['generated_at'],'%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=_br)).total_seconds()/3600,None,(OSError,ValueError,KeyError)))is not None)and(o<h.if_older_than_hours):print(json.dumps({'status':'SKIPPED_FRESH','age_hours':round(o,1)}));return 0
 try:_CARRY[0]=b;a=build(i)
 except Exception as n:
  if b is not None and b.dirty:_try(lambda:b.save(i),None,OSError)
  print(json.dumps({'status':'FAILED','error':type(n).__name__}));return 1
 finally:_CARRY[0]=None
 l=a['collection'];r=a['collection'].get('chain_health')or{};g=sum((1 for m in a['options'].values()for p in m.values()if 'unavailable'not in p));f={v:{'read':(r.get(v)or{}).get('read',0),'healthy':(r.get(v)or{}).get('healthy',0)}for v in('US','STOCKHOLM')}
 if l['underlyings']and l['unfinished']>l['underlyings']*(1-_e2):
  if b is not None and b.dirty:_try(lambda:b.save(i),None,OSError)
  print(json.dumps({'status':'FAILED','error':'DEADLINE_INCOMPLETE',**l}));return 1
 if len(a['quotes'])<10:
  if b is not None and b.dirty:_try(lambda:b.save(i),None,OSError)
  print(json.dumps({'status':'FAILED','error':'TOO_FEW_QUOTES','quotes':len(a['quotes'])}));return 1
 if(j:=[v for v,d in f.items()if _b0(d['read'],d['healthy'])]):
  if b is not None and b.dirty:_try(lambda:b.save(i),None,OSError)
  print(json.dumps({'status':'FAILED','error':'OPTION_TWO_SIDED_COVERAGE_LOW','venues':f,'affected_venues':j,'quotes':len(a['quotes']),'available_cycles':g,'previous_file_present':e.exists()},ensure_ascii=False));return 1
 _cl(e,a,ensure_ascii=False,allow_nan=False)
 if b is not None:b.save(i)
 print(json.dumps({'status':'OK',**l,'quotes':len(a['quotes']),'option_underlyings':len(a['options']),'option_observations':g,**({'carry_forward':b.summary}if b is not None else{}),'sive':{c:'AVAILABLE'if 'unavailable'not in v else str(v['unavailable'])[:160]for c,v in(a['options'].get('SIVE.ST')or{}).items()if isinstance(v,dict)}},ensure_ascii=False)[:1500]);return 0
__name__=='__main__'and sys.exit(main())
