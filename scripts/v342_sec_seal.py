import sys as _sys_p,pathlib as _pl_p;_sd_p=str(_pl_p.Path(__file__).resolve().parent);_sd_p in _sys_p.path or _sys_p.path.insert(0,_sd_p);import functools,json,math,re,sys;from datetime import date,datetime,timedelta,timezone;from pathlib import Path;from core_primitives import finite_float,markets_registry,parse_utc_iso,pos_float,sha256_hex as sha
import build_price_shards as yts,core_primitives as cp,publish_sealed_snapshot as pub,v342_cadence as cadence,v345_collect as offslot;vm_builder,_req=(pub,cp.req);_REPO=Path(__file__).resolve().parents[1];SCRATCH=_REPO;OUT=SCRATCH/'data/v342-sec-core/output'
OPTIONS_FILE,OPTIONS_FILTERED=(SCRATCH/'data/v342-options/market_quotes_options.json',OUT/'v342-options-filtered.json');PRICE_CACHE_FILE,PRICE_SHARDS_FILE,PRICE_BLOB_MAX_BYTES,MACRO_BODY_MAX_BYTES=(SCRATCH/'data/cache/prices/latest.json',SCRATCH/'data/cache/price_shards_latest.json',250000,100000)
OPTION_BLOB_MAX_BYTES,OPTION_COVERAGE_MAX_BYTES,OPTION_SHARD_KEYS=(300000,100000,('v213:options:v2','v213:options:v2:s1'));TAIFEX_KEY,TAIFEX_MAX_AGE_DAYS,TAIFEX_BLOB_MAX_BYTES,TAIFEX_EXPIRIES,TAIFEX_STRIKES=('v213:taifex-eod:v1',7,60000,2,3);jd,_rj,_try=(cp.compact_json,cp.rjson,cp.try_do)
_CAT=_rj(_REPO/'config/bottleneck-search-catalog-v1.json');_SU=_CAT['seal_ui'];_safe=lambda default=None:lambda fn:functools.wraps(fn)(lambda*a,**kw:_try(lambda:fn(*a,**kw),default));_ev_day=lambda report:date.fromisoformat(str(report['generated_at'])[:10])if report.get('generated_at')else date.today()
def _interleave_by_suffix(symbols):
 e,d=({},_SU['suf_map'])
 for raw in symbols:
  s=str(raw or '').strip().upper()
  if '.'in s:
   f='.'+s.rsplit('.',1)[1];e.setdefault(d.get(f,f),[]).append(s)
 return[b[i]for i in range(max((len(v)for v in e.values()),default=0))for b in e.values()if i<len(b)]
radar_symbols=lambda:_try(lambda:[str(r['symbol']).upper()for r in(cp.load(SCRATCH)or{}).get('discovery_radar')or()if isinstance(r,dict)and r.get('symbol')],list,(OSError,ValueError,KeyError,TypeError,AttributeError))
global_top20_symbols=lambda:_try(lambda:[str(r['symbol']).upper()for r in(cp.load(SCRATCH)or{}).get('global_top20')or()if isinstance(r,dict)and r.get('symbol')],list,(OSError,ValueError,KeyError,TypeError,AttributeError))
def option_priority(report,keys):
 f={r['ticker'].upper():i for i,r in enumerate(report['ranks'])};d={r['ticker'].upper()for r in report['universe']}|_try(lambda:{str(c['symbol']).upper()for l in _rj(SCRATCH/'config/bottleneck-layers-v3.json').get('layers')or()for c in l.get('capturers')or()if isinstance(c,dict)and c.get('symbol')},set,(OSError,ValueError,KeyError,TypeError,AttributeError));b=_try(lambda:{str(k).upper():str(v['adr']).upper()for k,v in _rj(SCRATCH/'config/option-adr-map-v1.json')['listings'].items()},dict,(OSError,ValueError,KeyError,TypeError,AttributeError));gt={}
 for i,sym in enumerate(global_top20_symbols()):
  for s in(sym,b.get(sym)):
   if s:
    gt.setdefault(s,len(f)+i)
 e=set(b.values())|_try(lambda:{str((it or{}).get('symbol')or '').upper()for sec in('cashtags','names')for it in(_rj(SCRATCH/'config/serenity-ticker-map-v1.json').get(sec)or{}).values()},set,(OSError,ValueError,TypeError,AttributeError))|set(radar_symbols());g=lambda u:(0,f[u])if u in f else(0,gt[u])if u in gt else(1,0)if u in e else(2,0)if u.endswith('.ST')else(3,0)if u in d else(4,0);return sorted(keys,key=lambda k:(g(str(k).upper()),str(k)))
@_safe(dict)
def option_lazy(report,now):
 doc=_rj(OPTIONS_FILE);d=dict(doc['options']);g,f,lazy=(option_priority(report,d),{},{});OUT.mkdir(parents=True,exist_ok=True)
 def body_for(ks):
  doc['options']={x:d[x]for x in ks};OPTIONS_FILTERED.write_text(jd(doc),encoding='utf-8');return pub.lazy_market_bodies(OPTIONS_FILTERED,now).get('v213:options:v2')
 for i in range(0,len(g),100):
  n=body_for(g[i:i+100])
  if not n:
   return{}
  f.update({k:jd({k:v})[1:-1]for k,v in json.loads(n)['options'].items()})
 if not f:
  return{}
 o,q,h=body_for([]).partition('"options":{}');_req(q and '"options":{}'not in h,'OPTIONS_ENVELOPE_CHANGED',RuntimeError);u=[k for k in g if k in f]
 for sk in OPTION_SHARD_KEYS:
  j,e=(0,len((o+q+h).encode('utf-8'))-1)
  while j<len(u)and e+len(f[u[j]].encode('utf-8'))+1<=OPTION_BLOB_MAX_BYTES:
   e+=len(f[u[j]].encode('utf-8'))+1;j+=1
  if not j:
   break
  lazy[sk],u=(o+'"options":{'+','.join((f[k]for k in u[:j]))+'}'+h,u[j:])
 if 'v213:options:v2'not in lazy:
  return{}
 lazy.update(pub.lazy_options_coverage_body(lazy['v213:options:v2'],now,tuple((lazy[k]for k in OPTION_SHARD_KEYS[1:]if k in lazy))));w=lazy.get('v213:options-coverage:v1');return{}if w is None or len(w.encode('utf-8'))>OPTION_COVERAGE_MAX_BYTES or any((len(b.encode('utf-8'))>OPTION_BLOB_MAX_BYTES for b in lazy.values()))else lazy
@_safe(dict)
def hv_blocks(report,prices,bars_cache=None,tickers=None):
 return pub.hv_blocks(SCRATCH,prices,list(dict.fromkeys([*(str(r['ticker'])for r in report['universe']),*(str(t).upper()for t in tickers or())])),bars_cache=bars_cache)
@_safe()
def price_doc(now,path=None):
 import public_options_provider_gate as pgate;b=Path(path)if path is not None else PRICE_CACHE_FILE;return _rj(b)if pgate.price_provider_admitted(yts.PROVIDER_ID,SCRATCH,today=now.astimezone(timezone.utc).date())and b.is_file()else None
without_options=lambda lazy:{k:v for k,v in lazy.items()if not k.startswith('v213:options')}
@_safe(dict)
def global_price_lazy(now,path=None):
 doc=_rj(path or PRICE_SHARDS_FILE);d=parse_utc_iso(str(doc.get('generated_at')or ''))
 if doc.get('schema')!=yts.SHARD_SCHEMA or d is None or(not timedelta(minutes=-5)<=now-d<=pub.PRICE_SHARD_MAX_AGE):
  return{}
 return{f'v213:prices:v1:{m}':b for m,s in sorted((doc.get('shards')or{}).items())if m in yts.COMPATIBLE_PRICE_MARKETS and isinstance(s,dict)and(s.get('schema')==yts.SHARD_SCHEMA)and(s.get('market')==m)and isinstance(s.get('rows'),dict)and((sg:=parse_utc_iso(str(s.get('generated_at')or doc['generated_at'])))is not None)and(timedelta(minutes=-5)<=now-sg<=pub.PRICE_SHARD_MAX_AGE)and(len((b:=jd(s)).encode('utf-8'))<=PRICE_BLOB_MAX_BYTES)}
@_safe(dict)
def price_lazy(now,path=None,doc=None,shards_path=None):
 d=global_price_lazy(now,shards_path);doc=doc if doc is not None else price_doc(now,path)
 if doc is not None:
  e,_=yts.build_sealed_price_shards(doc,now,max_bytes=PRICE_BLOB_MAX_BYTES)
  for k,v in e.items():
   d.setdefault(k,v)
 return{}if any((len(b.encode('utf-8'))>PRICE_BLOB_MAX_BYTES for b in d.values()))else d
def worker_lazy_key_ok(key,root=SCRATCH):
 m=_try(lambda:re.search('SNAPSHOT_LAZY_KEY_RE = /(.+?)/;',(Path(root)/'cloud/src/v213/snapshot-seal.ts').read_text(encoding='utf-8')),None,(OSError,UnicodeError));return bool(m and _try(lambda:re.fullmatch(m.group(1),key),None,re.error))
def _month_week(mw):
 s=str(mw);m=re.fullmatch('(\\d{6})([WF])(\\d)',s);return(m[1],int(m[3]),m[2]=='F')if m else(s[:6],3,False)
@_safe(dict)
def taifex_eod_lazy(root,now):
 if not cadence.v346_flag('V600_SEAL_TAIFEX_EOD'):
  return{}
 root=Path(root);g=next((p for p in(root.parent/'local-observations/taifex/taifex-options-eod-latest.json',root/'data/cache/taifex-options-eod-latest.json')if p.is_file()),None)
 if g is None or not worker_lazy_key_ok(TAIFEX_KEY,root):
  return{}
 d=[r for r in _rj(g).get('items')or()if isinstance(r,dict)and r.get('trading_session')=='REGULAR'and(r.get('option_type')in('call','put'))and(finite_float(r.get('strike'))is not None)];i=max((str(r.get('trade_date')or '')for r in d),default='')
 if not i or not 0<=(now.date()-date.fromisoformat(i)).days<=TAIFEX_MAX_AGE_DAYS:
  return{}
 b={'TXO':'TAIEX',**{str(c):k if str(k).upper().endswith(('.TW','.TWO'))else f'{k}.TW' for k,c in(_rj(root/'config/taifex-stock-option-underlyings-v1.json').get('single_stock_options')or{}).items()}};by={}
 for r in d:
  sym=b.get(r.get('contract_code'))
  if r.get('trade_date')==i and sym:
   by.setdefault(sym,{}).setdefault(str(r.get('contract_month_week')),[]).append(r)
 f=lambda r:[r['strike'],r.get('settlement_price'),int(r.get('open_interest_contracts')or 0),int(r.get('volume_contracts')or 0)];j=lambda rows,side:[f(r)for r in sorted((r for r in rows if r['option_type']==side),key=lambda r:(-(r.get('open_interest_contracts')or 0),-(r.get('volume_contracts')or 0),r['strike']))[:TAIFEX_STRIKES]];h=next((r['attribution']for r in d if isinstance(r.get('attribution'),dict)),{});e=jd({'schema':'v213-taifex-eod-v1','trade_date':i,'generated_at':now.strftime('%Y-%m-%dT%H:%M:%SZ'),'feed_type':'END_OF_DAY','session':'REGULAR','executable_quote':False,'attribution':{k:h.get(k)for k in('provider','dataset','dataset_url','license','license_url','notice')},'symbols':{sym:{'contract':next((c for c,s in b.items()if s==sym)),'expiries':[{'e':mw,'c':j(exp[mw],'call'),'p':j(exp[mw],'put')}for mw in sorted(exp,key=_month_week)[:TAIFEX_EXPIRIES]]}for sym,exp in sorted(by.items())}});return{TAIFEX_KEY:e}if by and len(e.encode('utf-8'))<=TAIFEX_BLOB_MAX_BYTES else{}
macro_file=lambda:SCRATCH/'data/v342-macro/industry_rotation_latest.json';_MACRO_ARCH_ZH=_CAT['macro_arch_zh'];_CAPEX_UNMEASURED=_SU['capex_unmeasured'];_CAPEX_SIGN_ZH={1:'擴張',-1:'收縮',0:'持平'}
def macro_serenity(industries,deep):
 if not(i:=cp.load(SCRATCH)):
  return(None,deep)
 A=[r for r in i.get('global_top20')or()if isinstance(r,dict)and r.get('symbol')];z=i.get('lead_telemetry')if isinstance(i.get('lead_telemetry'),dict)else{};o={str(k).upper():v for k,v in(z.get('capex')or{}).items()if v in(-1,0,1)};lc=[finite_float(r.get('lead_confidence'))for r in A];g=sorted(((sum((1 for r in A if r.get('archetype')==a)),_MACRO_ARCH_ZH[a])for a in _MACRO_ARCH_ZH),key=lambda t:-t[0]);b=lambda r,*codes:any((c in(r.get('reasons')or())for c in codes));bb=lambda rs:sum((1 for r in rs if(finite_float(r.get('buyback_ttm'))or 0.0)>0));e=['Serenity 100x 檢核摘要（本輪 Top20，時點資料）',*([f"供應鏈領先圖：已驗證邊 {int(z['edges'])} 條｜資本支出需求節點 {len(o)} 個（擴張 {sum((v>0 for v in o.values()))}／收縮 {sum((v<0 for v in o.values()))}）"]if z.get('edges')else[]),f'Top20 供應鏈領先：正向 {sum((1 for x in lc if x is not None and x>0))} 檔｜轉弱 {sum((1 for x in lc if x is not None and x<0))} 檔｜無訊號 {sum((1 for x in lc if not x))} 檔','Top20 財務形態：'+'｜'.join((f'{zh} {n}' for n,zh in g[:3]if n)),f"資本紀律：回購 {bb(A)} 檔｜股數淨減 {sum((1 for r in A if (finite_float(r.get('shares_yoy')) or 0.0)<0))} 檔｜ATM／稀釋觀察 {sum((1 for r in A if str(r.get('equity_capture') or 'NONE')!='NONE' or b(r,'ATM_SALES_OVERHANG','ATM_CAPACITY_UNKNOWN','EQUITY_CAPTURE_OVERHANG')))} 檔"];d={int(c):r for r in A if isinstance((c:=r.get('cik')),int)or str(c or '').isdigit()};f=[ln for ln in _try(lambda:_rj(SCRATCH/'config/supply-chain-lead-graph-v1.json').get('links'),None,Exception)or()if isinstance(ln,dict)and ln.get('metric_driver')=='capex'and(str(ln.get('verified_asof')or '9')<=str(z.get('asof')or ''))];h=_try(lambda:cp.safe_read_json(SCRATCH/'data/cache/sec_universe/latest.json')['payload']['records'],{},Exception)or{}if f and o else{};B,deep=({},dict(deep or{}))
 for D in industries or():
  y=str(D.get('industry_id')or '');j=[int(x['cik'])for x in D.get('leaders')or()if isinstance(x,dict)and str(x.get('cik')or '').isdigit()];q=[d[c]for c in j if c in d]
  if q:
   B[y]=f"Serenity Top20 成分：{'、'.join((str(r['symbol']) for r in q[:4]))}｜回購 {bb(q)} 檔｜領先正向 {sum((1 for r in q if (finite_float(r.get('lead_confidence')) or 0.0)>0))} 檔"[:90]
  w={str((h.get(f'{c:010d}')or{}).get('t')or(d.get(c)or{}).get('symbol')or '').upper()for c in j}-{''};E=sorted({str(ln.get('upstream')or '').upper()for ln in f if str(ln.get('downstream')or '').upper()in w}&set(o));da=deep.get(y)
  if E and isinstance(da,dict)and(da.get('capex')==_CAPEX_UNMEASURED):
   deep[y]={**da,'capex':f"下游需求節點資本支出（時點申報）：{'、'.join((u+' '+_CAPEX_SIGN_ZH[o[u]] for u in E[:4]))}；其餘買方資本支出本資料集未量測"}
 return({'v':1,'lines':[x[:90]for x in e if x],**({'ind':B}if B else{})},deep)
@_safe()
def macro_body(now_stamp):
 import industry_rotation as ir;d,i=(pub.macro_builder,parse_utc_iso(now_stamp));f=offslot.load_fresh_cache(SCRATCH,'macro_industry',i);b=f is not None and isinstance(f.get('payload'),dict)
 if b and macro_file().is_file()and(n:=(SCRATCH/'config/industry-rotation-v1.json')).is_file():
  e=ir.config_sha256(ir.load_config(n));h=cp.safe_read_json(macro_file())
  if f['payload'].get('config_sha256')!=e and isinstance(h,dict)and(h.get('config_sha256')==e):
   b=False
 if b:
  tp=OUT/'v345-macro-cached-rotation.json';tp.parent.mkdir(parents=True,exist_ok=True);tp.write_text(jd(f['payload']),encoding='utf-8');j,u,A=d.load_rotation_candidates(tp)
 else:
  j,u,A=d.load_rotation_candidates(macro_file())
 if A is None:
  return None
 g,(x,y)=({k:v for k,v in A.items()if k!='company_ranking'},d.evaluate_candidates(j));o,u=_try(lambda:macro_serenity(g.get('industries')or[],u),(None,u));z=update(SCRATCH/'data/v342-macro/top5_history.json',[{'id':c['industry_id'],'name':c['industry_name']}for c in x[:5]],g.get('industries')or[],(i+timedelta(hours=8)).strftime('%Y-%m-%d'),{c['industry_id']for c in x});ty=g.get('treasury_yields');ty={'ty':{'d':str(ty.get('date')or '')[:10],**dict(zip(('y2','y10','y30','sp'),q))}}if isinstance(ty,dict)and None not in(q:=[finite_float(ty.get(k))for k in('y2','y10','y30','spread_10y_2y_bps')])else{};return next((w for rows,analyses in((x,u),(x,{c['industry_id']:u[c['industry_id']]for c in x[:5]if c['industry_id']in u}),(x,{}),(x[:5],{}))if len((w:=jd({**d.build_macro_overview_output(rows,y,deep_analyses=analyses,rotation=g,generated_at=now_stamp,rotation_history=z),**({'serenity_context':o}if o else{}),**ty})).encode('utf-8'))<=MACRO_BODY_MAX_BYTES),None)
@_safe(lambda:(None,{}))
def _nonsec_payload(now):
 doc=offslot.load_fresh_cache(SCRATCH,'nonsec_fundamentals',now,max_age_hours=96.0);p=doc['payload']if doc else{};return({str(s).upper():v for s,v in(p.get('symbols')or{}).items()}if doc else None,{str(s).upper():v for s,v in(p.get('tw')or{}).items()})
fundamentals_cache=lambda now:_nonsec_payload(now)[0]
@_safe(dict)
def ladder_blocks(report,now,prices=None,fund=None,index=None,tw=None,load=None,bars_cache=None):
 if not cadence.v346_flag('V346_SEAL_LADDERS'):
  return{}
 import revenue_consensus_quarterly as ladders;return ladders.attach(ladders.build_all(ladders.build_inputs(report,SCRATCH,now,prices,fund if fund is not None else fundamentals_cache(now),index=index,tw=tw,load=load,bars_cache=bars_cache),now.date())['blocks'],SCRATCH,now)
@_safe()
def u4_blocks(report,now,metrics,prices=None,index=None,fund=None,tw=None,load=None):
 import revenue_consensus_quarterly as li
 if fund is None and tw is None:
  fund,tw=_nonsec_payload(now)
 return pub.build(report['universe'],index if index is not None else li.facts_index(SCRATCH,now),metrics,fund or{},tw or{},now.date(),load,pub.adr_parents(SCRATCH),((prices or{}).get('fx')or{}).get('rates'))or None
@_safe()
def metric_blocks(report,now,prices,index=None,fund=None,load=None):
 if not cadence.v346_flag('V351_SEAL_METRICS'):
  return None
 import revenue_consensus_quarterly as mx;return mx.build([str(r['ticker'])for r in report['universe']],index if index is not None else mx.facts_index(SCRATCH,now),prices if vm_builder.quote_map(prices,[],now)is not None else None,now.date(),load=load,fund=fund if fund is not None else fundamentals_cache(now))or None
@_safe()
def nonus_lookup(report):
 f=_try(lambda:_rj(SCRATCH/'data/cache/identity_shards_latest.json'),exc=(OSError,ValueError))
 def _ap():
  g=cp.load(SCRATCH);e=[*(s for r in(g or{}).get('global_top20')or()if isinstance(r,dict)and '.'in(s:=str(r.get('symbol')or '').upper())),*(s for s in radar_symbols()if '.'in s),*_try(lambda:[str(k).upper()for k in _rj(SCRATCH/'config/option-adr-map-v1.json')['listings']],list,(OSError,ValueError,KeyError,TypeError,AttributeError))]
  if g is None:
   return(e,False)
  i=[str(m['symbol']).upper()for m in g.get('members')or()if isinstance(m,dict)and '.'in str(m.get('symbol')or '')];h=[s for s in sorted(cp.evicted(SCRATCH,_ev_day(report)))if '.'in s];sn=set(e)|set(i)|set(h);return([*e,*i,*h,*_interleave_by_suffix((s for s in cp.global_symbols(SCRATCH)if s not in sn))],True)
 d,b=_try(_ap,([],False));return build([str(r['ticker'])for r in report['universe']],f,_rj(SCRATCH/'config/serenity-ticker-map-v1.json'),extra_symbols=d or None,numeric_aliases=b)
@_safe(dict)
def evicted_rows(report):
 b={str(x['ticker']).upper()for x in report['universe']};d={}
 for s,r in cp.evicted(SCRATCH,date.fromisoformat(str(report['generated_at'])[:10])).items():
  if s in b:
   continue
  gr=r.get('gate_reason')or r.get('reason');d[s]={'ev':r['evicted_on'],'rk':r.get('last_rank'),'v':r.get('last_score'),'n':str(r.get('name')or '')[:40],**({'rsn':('PHASE_GATE_EXITED'if gr=='PHASE_BROKEN'else str(gr))[:40]}if gr else{}),**{dk:str(v)[:lim]for dk,sk,lim in(('ec','equity_capture',32),('ar','archetype',40),('fl','falsifier',80))if(v:=r.get(sk))},**{dk:round(fv,4)for dk,sk in(('yoy','yoy'),('sy','shares_yoy'),('gm','gross_margin'))if(fv:=cp.finite_float(r.get(sk)))is not None and-100<fv<10000}}
 return d
_SR_SIG_ZH,_SR_FQ_ZH=(_CAT['sr_sig_zh'],_CAT['sr_fq_zh']);_SR_DENY_PAT='成長分|機會分|評分|分數|爆發力|(?<!非)目標價|EPS\\s*情境|[Mm]onopoly|2Y CAGR|(?<![A-Za-z_])[Ss]core(?![A-Za-z_])|target price|price target'
_SR_TIER3_RE=re.compile('tier[-\\s_]?3|public_social_web|reddit|substack|hn_algolia|hacker\\s*news|google_news|serenity_archive',re.I);_SR_T3_TAGS=frozenset(('3','tier3','tier_3','public_social_web'))
_sr_is_t3=lambda obj,txt='':isinstance(obj,dict)and(str(obj.get('tier')or '').lower()in _SR_T3_TAGS or str(obj.get('source_tier')or '').lower()in _SR_T3_TAGS)or bool(txt and _SR_TIER3_RE.search(txt))
_sr_usd=lambda v:f'${v/1000000000.0:.1f}B'if v>=999500000.0 else f'${v/1000000.0:.0f}M'if v>=999500.0 else f'${v/1000.0:.0f}K'if v>=999.5 else f'${v:.0f}'
_sr_cr=lambda m:'｜'.join([*(f'{lbl} {_sr_usd(v)}' for lbl,k in(('回購','buyback_ttm'),('股利','dividends_ttm'),('SBC','sbc_ttm'))if(v:=finite_float(m.get(k)))is not None and v>=0),*((f'股數 {round(sy*100,1)+0.0:+.1f}%',)if(sy:=finite_float(m.get('shares_yoy')))is not None else())])or None
@_safe()
def serenity_blocks(report):
 if not(ad:=cp.load(SCRATCH)):
  return None
 j,q,an=(re.compile('\\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\\b'),re.compile(_SR_DENY_PAT),{})
 def clean(raw):
  if not isinstance(raw,str):
   return None
  s=re.sub('\\s{2,}',' ',j.sub('',re.sub('[\\r\\n\\t]+',' ',raw))).strip(' 、；;｜|：:,');return None if not s or j.search(s)or q.search(s)else s[:64].rstrip(' 、；;｜|：:,')or None
 aa=lambda rw:('現金流為正｜歷史實績'if rw>=90 else f'現金跑道 {rw:.1f}季｜歷史實績')if rw is not None and rw>=0 else None;R=list((ad.get('members')or())[:30]);ag={str(m.get('symbol')or '').upper()for m in R if isinstance(m,dict)}
 for m in[*R,*(r for r in ad.get('global_top20')or()if isinstance(r,dict)and str(r.get('symbol')or '').upper()not in ag)]:
  if not isinstance(m,dict)or not m.get('symbol'):
   continue
  sym,au,ar=(str(m['symbol']).upper(),m.get('serenity_audit')or{},str(m.get('archetype')or '')[:40]);th,ec=(str(au.get('thesis_type')or '')[:24],str(m.get('equity_capture')or au.get('equity_capture')or 'NONE')[:32])
  if not(ar and th):
   continue
  op=[_SR_SIG_ZH.get(x,str(x))[:40]for x in(au.get('operating_signals')or())[:4]if x];rf=[_SR_SIG_ZH.get(x,str(x))[:40]for x in(au.get('risk_flags')or())[:4]if x];fl=[(f"{x.get('date','')} {x.get('test','')}".strip()if isinstance(x,dict)else str(x))[:80]for x in(au.get('falsifiers')or())[:2]if x];A=au.get('ue')or m.get('ue')
  if not A and(ud:=(au.get('unit_econ')or m.get('unit_econ'))):
   A=ud if isinstance(ud,str)else ud.get('summary_zh')or '、'.join((f'{lbl} {v:.1f}%' for k,lbl in(('gross_margin_pct','毛利率'),('operating_margin_pct','營益率'),('incremental_margin_pct','增量率'))if(v:=finite_float(ud.get(k)))is not None))if isinstance(ud,dict)else None
  A=A or('、'.join(op[:3])if op else None);M=au.get('fq')or m.get('fq')
  if not M and(fd:=(au.get('forensic')or m.get('forensic'))):
   if isinstance(fd,str):
    M=fd
   elif isinstance(fd,dict):
    ff=[str(x)for x in fd.get('flags')or()if x];ai,at=([x for x in ff if x!='INCREMENTAL_MARGIN_INFLECTION'],'INCREMENTAL_MARGIN_INFLECTION'in ff);M='毛利與應收須檢視'if 'MARGIN_ANOMALY'in ai or('AR_DIVERGENCE'in ai and 'GROSS_MARGIN_CONTRACTING'in(au.get('risk_flags')or()))else '、'.join((_SR_FQ_ZH.get(x,_SR_SIG_ZH.get(x,x))for x in ai[:2]))if ai else('應計品質穩健、增量利益率改善'if at else '應計品質穩健')if fd.get('sloan_accrual')is not None else '增量利益率改善'if at else None
  if not M and(al:=[str(x)for x in au.get('risk_flags')or()if str(x)in _SR_FQ_ZH]):
   M='毛利與應收須檢視'if{'GROSS_MARGIN_CONTRACTING','RECEIVABLES_OUTPACING_REVENUE'}<=set(al)else '、'.join((_SR_FQ_ZH[x]for x in al[:2]))
  P=None
  if isinstance((ak:=(au.get('lc')or m.get('lc'))),str)and(not(_sr_is_t3(au,ak)or _sr_is_t3(m))):
   P=ak
  elif isinstance((ld:=(au.get('lead')or m.get('lead')or au.get('supply_lead')or m.get('supply_lead')or au.get('lead_graph'))),str)and(not(_sr_is_t3(au,ld)or _sr_is_t3(m))):
   P=ld
  elif isinstance(ld,dict)and(not _sr_is_t3(ld)):
   h=[s for s in ld.get('sources')or()if isinstance(s,str)and s.strip()];af=[s.split('@',1)[0].strip()for s in h if not _SR_TIER3_RE.search(s)]
   if not(h and(not af)):
    cf=finite_float(ld.get('lead_confidence'));P='下游庫存增速偏高，領先訊號阻斷'if ld.get('bullwhip_blocked')or 'LEAD_BULLWHIP_BLOCKED'in(ld.get('flags')or())else ld['summary_zh']if isinstance(ld.get('summary_zh'),str)and(not _SR_TIER3_RE.search(ld['summary_zh']))else((f"供應鏈領先正向（{'、'.join(af[:2])}）"if af else '供應鏈領先訊號正向')if cf>0 else f"供應鏈上游轉弱（{'、'.join(af[:2])}）"if af else '供應鏈上游轉弱須留意')if cf is not None and(not isinstance(ld.get('lead_confidence'),bool))and(cf!=0)else None
  elif(cf:=finite_float(au.get('lead_confidence')if au.get('lead_confidence')is not None else m.get('lead_confidence')))is not None and(not(_sr_is_t3(au)or _sr_is_t3(m)))and(cf!=0):
   P='供應鏈領先訊號正向'if cf>0 else '供應鏈上游轉弱須留意'
  E,B=(au.get('vg')or m.get('vg'),au.get('runway_quarters')if au.get('runway_quarters')is not None else m.get('runway_quarters'))
  if not E and isinstance((vd:=(au.get('valuation')or m.get('valuation')or au.get('multiples')or m.get('multiples'))),dict):
   aC,X,F=(str(vd.get('valuation_regime')or vd.get('mode')or ''),pos_float(vd.get('ev_ttm_gross_profit')or vd.get('ev_gp')),pos_float(vd.get('ev_ttm_revenue')or vd.get('ev_rev')));rw=finite_float(vd.get('runway_quarters')if vd.get('runway_quarters')is not None else B);E=f'EV/毛利 {X:.1f}倍｜歷史實績'if X else(f'EV/營收 {F:.1f}倍｜無內在錨點（歷史實績）'if aC=='PRE_COMMERCIAL_NO_FUNDAMENTAL_ANCHOR'else f'EV/營收 {F:.1f}倍｜歷史實績')if F else 'EV/營收｜無內在錨點（歷史實績）'if aC=='PRE_COMMERCIAL_NO_FUNDAMENTAL_ANCHOR'else '僅隱含預期反推｜歷史實績'if aC=='IMPLIED_EXPECTATION_ONLY'else aa(rw)
  elif not E:
   E=aa(finite_float(B))
  L=au.get('rt')or m.get('rt')or au.get('next_check')or m.get('next_check')or(fl[0]if fl else None);an[sym]={'ar':ar,'th':th,'ec':ec,**({'op':op}if op else{}),**({'rf':rf}if rf else{}),**({'fl':fl}if fl else{}),**{k:cv for k,raw in(('ue',A),('fq',M),('cr',_sr_cr(m)),('lc',P),('vg',E),('rt',L))if(cv:=clean(raw))}}
 import bottleneck_top20_v3 as bt,global_universe as gu,serenity_archetypes as sa;z={}
 for m in[*R,*(ad.get('global_top20')or())]:
  if isinstance(m,dict)and m.get('symbol'):
   z.setdefault(str(m['symbol']).upper(),m)
 rd=lambda rel:(d['payload']if isinstance(d.get('payload'),dict)else d)if isinstance((d:=cp.safe_read_json(SCRATCH/'data/cache'/rel)),dict)else{};b=cp.deep_reports(rd('company_deep_reports_latest.json'));H=(p['notices']if isinstance(p.get('notices'),dict)else p)if isinstance((I:=offslot.load_fresh_cache(SCRATCH,'tw_regulatory',datetime.now(timezone.utc))),dict)and isinstance((p:=I.get('payload')),dict)else{};f=str(ad.get('asof')or report.get('generated_at')or '')[:10];G=cp.parse_iso_day(f);y=rd('serenity_signals_latest.json');g={str(s['symbol']).upper():s for s in y.get('signals')or()if isinstance(s,dict)and s.get('symbol')};o,N=(parse_utc_iso(str(y.get('generated_at')or ''))or datetime.now(timezone.utc),str((y.get('source')or{}).get('mirror_status')or 'FRESH'));J=gu.cache_doc(SCRATCH,'cache/nonsec_fundamentals/latest.json')if any(('.'in s for s in an))else{};u={str(k).upper():v for k,v in((J.get('symbols')or{}).items()if isinstance(J.get('symbols'),dict)else())if isinstance(v,dict)};e={str(k).upper():str(v)[:10]for k,v in((J.get('fetched_at')or{}).items()if isinstance(J.get('fetched_at'),dict)else())};i=gu.open_runtime_store(SCRATCH)if any(('.'in s for s in an))else None
 try:
  for sym,blk in an.items():
   K=dict(z.get(sym,{}))
   if f:
    K.setdefault('as_of',f)
   if not(K.get('source_view')or K.get('lifecycle'))and isinstance((ab:=g.get(sym)),dict):
    sv=str(ab.get('lifecycle')or '').upper()or _try(lambda s=ab:bt.source_view_lifecycle(s,o,N),'')
    if sv in sa.SOURCE_VIEW_STATES:
     K['source_view']=sv
   if isinstance((ax:=b.get(sym)),dict):
    K.setdefault('deep_report',ax);K.setdefault('as_of',ax.get('as_of'))
    if 'orders'not in K and isinstance((co:=ax.get('orders')),dict):
     st,aq=(str(co.get('status')or '').upper(),str(co.get('currency')or 'USD'))
     if st=='NOT_DISCLOSED':
      K['orders']={'kind':'NOT_DISCLOSED'}
     elif st=='DISCLOSED':
      if(av:=pos_float(co.get('rpo'))):
       K['orders']={'kind':'RPO','amount':av,'currency':aq,**({'yoy':co['rpo_yoy']}if co.get('rpo_yoy')is not None else{})}
      elif(bk:=pos_float(co.get('backlog'))):
       K['orders']={'kind':'BACKLOG','amount':bk,'currency':aq}
      elif(cl:=pos_float(co.get('contract_liability'))):
       K['contract_liability']={'amount':cl,'currency':aq}
   if G is not None and 'orders'not in K and('contract_liability'not in K):
    if '.'not in sym and isinstance((aw:=K.get('cik')),int)and(not isinstance(aw,bool))and(aw>0):
     U=SCRATCH.parent/'Cache';ac=({'cik':aw,'facts':aB['facts']}if(U/'sec_pit').is_dir()and(aB:=gu.read(U/'sec_pit',aw))and isinstance(aB.get('facts'),dict)else None)or cp.safe_read_json(U/'sec_companyfacts/ciks'/f'CIK{aw:010d}.json')
     if isinstance(ac,dict)and ac.get('facts'):
      ao=gu.pit_facts_for(ac,f,(*cp.RPO_TAGS,*cp.DR_TAGS,*sum(cp.DR_SPLIT,[])));w=bt._instant_series(ao,cp.RPO_TAGS)[1];av=[r for r in w if(ed:=cp.parse_iso_day(r.get('end')))is not None and 0<=(G-ed).days<=180 and pos_float(r.get('val'))]
      if av:
       az=av[-1];ap=[r for r in w if(ed:=cp.parse_iso_day(r.get('end')))is not None and abs((date.fromisoformat(az['end'])-ed).days-365)<=45 and pos_float(r.get('val'))];K['orders']={'kind':'RPO','amount':float(az['val']),'currency':str(az.get('unit')or 'USD'),**({'yoy':float(az['val'])/float(ap[-1]['val'])-1.0}if ap else{})}
      else:
       n=None
       for Z in(*([[t]]for t in cp.DR_TAGS),cp.DR_SPLIT):
        ay,Y,ah=(0.0,None,None)
        for am in Z:
         O=[r for r in bt._instant_series(ao,am)[1]if(ed:=cp.parse_iso_day(r.get('end')))is not None and 0<=(G-ed).days<=180 and pos_float(r.get('val'))and(ah is None or r.get('end')==ah)]
         if O and(Y is None or str(O[-1].get('unit')or 'USD')==Y):
          ah=ah or str(O[-1].get('end')or '');Y=str(O[-1].get('unit')or 'USD');ay+=float(O[-1]['val'])
        if ay>=1000000.0 and(n is None or(str(ah or ''),ay)>(n[0],n[1])):
         n=(str(ah or ''),ay,Y or 'USD')
       if n:
        K['contract_liability']={'amount':n[1],'currency':n[2]}
    elif '.'in sym:
     if sym.endswith(('.KS','.KQ'))and isinstance((ko:=_try(lambda s=sym:bt.korea_orders(s,as_of=G))),dict):
      if ko.get('kind')=='BACKLOG'and pos_float(ko.get('amount')):
       K['orders']=ko
      elif ko.get('kind')=='NOT_DISCLOSED':
       K['orders']={'kind':'NOT_DISCLOSED'}
     if 'orders'not in K and 'contract_liability'not in K and(aA:=gu._pit_merge(gu.pit_series(i,f,[sym]).get(sym)if i is not None else None,u.get(sym),f,e.get(sym))):
      Q,V,_=gu._ccy_guard(aA,f);D=dict(gu._pit_rows(Q,'quarterlyCurrentDeferredRevenue',f)or gu._pit_rows(Q,'quarterlyDeferredRevenue',f)or gu._pit_rows(Q,'annualCurrentDeferredRevenue',f)or gu._pit_rows(Q,'annualDeferredRevenue',f))
      if D and(ed:=cp.parse_iso_day((ek:=max(D))))is not None and(0<=(G-ed).days<=220):
       W=dict(gu._pit_rows(Q,'quarterlyNonCurrentDeferredRevenue',f)or gu._pit_rows(Q,'annualNonCurrentDeferredRevenue',f))
       if(aj:=(D[ek]+max(0.0,W.get(ek,0.0))))>=1000000.0:
        K['contract_liability']={'amount':float(aj),'currency':str(V or K.get('currency')or 'USD')}
   blk.update(sa.serenity_evidence(K))
   if isinstance((ae:=H.get(sym)),dict)and(T:=[zh for k,zh in(('disposition','處置股分盤交易'),('attention','證交所注意股'))if ae.get(k)is True]):
    blk['rf']=list(dict.fromkeys([*T,*(blk.get('rf')or())]))[:4]
 finally:
  if i is not None:
   i.close()
 return an or None
@_safe(dict)
def view_model_lazy(report,option_bodies,ladders=None,extras=None,quotes=None,lookup=None,deep=None,badges=None,metrics=None,split=False,u4=None,serenity=None,deep_extra=None):
 def _zh():
  b=[str(r['ticker']).upper()for r in report.get('universe',[])];d=pub.build_zh_names.names_for(b,identity_path=SCRATCH/'data/cache/identity_shards_latest.json',names_path=SCRATCH/'data/cache/zh_names_latest.json',official_path=SCRATCH/'config/company-zh-names-v1.json');zh=_try(lambda:vm_builder.english_name_fallback(d,b,_rj(SCRATCH/'data/cache/identity_shards_latest.json'),pub.build_zh_names.listing_key,lookup),d,(OSError,ValueError));return _try(lambda:vm_builder.english_name_fallback(zh,b,None,pub.build_zh_names.listing_key,None,{str(v['ticker']).upper():str(v['title'])for v in _rj(offslot.companyfacts_cache_dir(SCRATCH)/'company_tickers.json').values()}),zh,(OSError,ValueError,KeyError,TypeError,AttributeError))
 return vm_builder.build_view_model_lazy(report,report_body=jd(report),option_lazy=option_bodies,zh_names=_try(_zh,dict),ladders=ladders,extras=extras,quotes=quotes,lookup=lookup,deep=deep,badges=badges,metrics=metrics,split=split,u4=u4,evicted=evicted_rows(report),serenity=serenity,deep_extra=deep_extra)
def write_run(report,source_bytes,now_dt,lazy,salt=''):
 now=now_dt.strftime('%Y-%m-%dT%H:%M:%SZ');pub.GENERATED_AT=pub.PUBLISHED_DATA_AS_OF=pub.PROMOTED_AT=pub.CLAIMED_AT=now;y=sha(source_bytes+salt.encode());j,tx,u,q=(f'{now_dt:%Y%m%dT%H%M%SZ}-{y[:12]}',y[:32],_SU['hold_doc'],macro_body(now));o={**{k:'[]' for k in _SU['eager_empty']},'scores:latest':'{}',**{k:jd(u)for k in _SU['eager_hold']},'last_successful_pipeline_timestamp':now,'v212:top20-report:latest':jd({**u,'records':[]}),'v213:top20-report:latest':jd(report),pub.MACRO_KEY:q if q is not None else jd(u)};assert all((k in o for k in pub.OBJECT_KEYS if k!='v213:activation-claim'));o['v213:activation-claim']=jd({'schema_version':1,'transaction_id':tx,'run_id':j,'payload_digests':{n:pub._sha(o[pub.PAYLOAD_OBJECT[n]])for n in pub.PAYLOAD_NAMES},'claimed_at':now});x={'run_id':j,'transaction_id':tx};w,d=pub.build_seal(o,x,lazy or None);g=pub.pointer_text(x,d);i=f'snapshot:{j}:';f={'blob:v1:'+pub._sha(b):b for b in(lazy or{}).values()};f.update({i+k:o[k]for k in[*pub.OBJECT_KEYS,pub.MACRO_KEY]});f[i+pub.SEAL_KEY]=w;e=SCRATCH/'data/v342-snapshots'/j;_req(not e.exists(),'RUN_DIRECTORY_COLLISION',RuntimeError);e.mkdir(parents=True);(e/'objects.json').write_text(jd(f),encoding='utf-8');(e/'pointer.raw.json').write_text(g,encoding='utf-8');h={'schema':'V342_SEC_INSTALLED_SEAL_V1','run_id':j,'object_count':len(f),'eager_object_count':len(pub.OBJECT_KEYS)+1,'option_blob_count':sum((1 for k in lazy or{}if k.startswith('v213:options'))),'view_model_blob_count':sum((1 for k in lazy or{}if k.startswith('v213:vm:'))),'seal_sha256':d,'macro_body_sealed':q is not None,'macro_body_bytes':len(q.encode('utf-8'))if q is not None else 0,'report_sha256':sha(source_bytes),'real_kv_puts':0,'real_cloudflare_calls':0,'publish_authorized':False,'required_runtime_checks':'CADENCE_AND_ORIGINAL_SIGNED_ALLOWANCE_ACCOUNT_PUT_CAP'};(e/'summary.json').write_text(jd(h)+'\n',encoding='utf-8');return(e,len(f))
def global_deep(report,deep,syms,extras,sr,bars,tickers,prices=None):
 e,f=({},dict(deep or{}));ps=prices.get('symbols')if isinstance(prices,dict)and isinstance(prices.get('symbols'),dict)else{}
 for k,y in(('rdr',4),('gt20',3)):
  b=extras.get(k)or{}
  for r in b.get('rows')or():
   e[r[1]]={'mkt':r[2],'yoy':r[y],'ind':r[7],'nm':b.get('names',{}).get(r[1]),'ind_en':b.get('ind_en',{}).get(r[1])}
 for s in syms:
  b=[r for r in bars.get(s)or()if isinstance(r,list)and len(r)>=2];d=str(b[-1][0])if b else '';qc=(ps.get(s)or{}).get('currency')if isinstance(ps.get(s),dict)else None;px=[float(f'{v*cf[1]:.6g}'),cf[0],f'{d[:4]}-{d[4:6]}-{d[6:8]}'if d.isdigit()else d[:10]]if b and(v:=pos_float(b[-1][1]))and(cf:=pub.quote_currency(s,qc))else None
  if(g:={k:v for k,v in{**e.get(s,{}),'sr':(sr or{}).get(s),'px':px}.items()if v not in(None,'')}):
   f[s]={**f.get(s,{}),**g}
 return f if pub.build_company_deep(report,f,tickers)else deep
def main():
 H=OUT/'v342-sec-growth-report.json';report=_rj(H);_req(report['schema']=='V342_SEC_GROWTH_TOP20_V2'and report.get('published')is True and(len(report['ranks'])==20)and(report.get('records')==report['ranks']),'SEC_REPORT_INVALID');W,T=(datetime.now(timezone.utc).replace(microsecond=0),H.read_bytes());opt_lazy,I=(option_lazy(report,W),price_doc(W));K,Q=(cadence.v346_flag('V347_SEAL_EXTRAS'),cadence.v346_flag('V346_SEAL_PRICES'));F,e=blocks347.l13f(SCRATCH,W)if K else(None,'FLAG_OFF');N,i=blocks347.rotation(SCRATCH,W)if K else(None,'FLAG_OFF')
 try:
  import revenue_consensus_quarterly as estimate_scorecard;sc,o=(estimate_scorecard.summary(SCRATCH,W),'OK')
 except Exception as error:
  sc,o=(None,'SC_'+type(error).__name__)
 r5=display(SCRATCH)if K else None;V,_=blocks347.global_top20(SCRATCH,W)if K else(None,'FLAG_OFF');Y=bottleneck_search_block(SCRATCH,W,report)if K else None;w={k:v for k,v in(('l13f',F),('rot',N),('sc',sc),('r5',r5),('gt20',V),('rdr',discovery_radar_block(SCRATCH,W)if K else None),('bnk',Y),('pst',cp.pool_stale(cp.safe_read_json(SCRATCH/'data/cache/active_pool.json'),W)))if v is not None};E=vm_builder.quote_map(I,[str(r['ticker'])for r in report['universe']],W)if Q else None;L,q,j=(nonus_lookup(report)if K else None,{},{});h=lambda p:q.setdefault(str(p),_rj(p));import revenue_consensus_quarterly as _li;n=_li.facts_index(SCRATCH,W);u,G=_nonsec_payload(W)
 try:
  E=pub.add_yahoo_caps(E,I,u)
 except Exception:
  pass
 U={t:v['q']['mc']for t,v in(E or{}).items()if 'mc'in v.get('q',{})};J=evicted_rows(report);y=[r for r in(L or{}).get('rows',[])if str(r.get('s','')).upper().endswith(yts.NON_SEC_SUFFIXES)];g=[str(r[1]).upper()for r in V.get('rows')or()if isinstance(r,list)and len(r)>=2 and('.'in str(r[1]))]if isinstance(V,dict)else[];f=g+[s for s in radar_symbols()if '.'in s]+[s for s in sorted(J or{})if '.'in s]+[str(r['s']).upper()for r in y if r.get('src')in('REVIEWED','REVIEWED+ID_SHARD','UNIVERSE','ID_SHARD')];x=list(dict.fromkeys([*f,*_interleave_by_suffix((str(r['s']).upper()for r in y))]))[:40];d=list(dict.fromkeys([str(r['ticker']).upper()for r in report['universe']]+x));R=blocks349.deep_cards(SCRATCH,W,d,U,opt_lazy,hv_blocks(report,I,bars_cache=j,tickers=d))if K else None;D=serenity_blocks(report)if K else None;R=_try(lambda:global_deep(report,R,x,w,D,j,d,I),R)if K else None;X={t:b for t,dc in(R or{}).items()if(b:=blocks349.badges(dc))};B,P=(metric_blocks(report,W,I,index=n,fund=u,load=h),cadence.v346_flag('V351_SPLIT_COMPANY'));A=view_model_lazy(report,opt_lazy,ladder_blocks(report,W,I,fund=u,index=n,tw=G,load=h,bars_cache=j),w,E,L,R,X,B,P,u4_blocks(report,W,B,I,index=n,fund=u,tw=G,load=h),serenity=D,deep_extra=set(d));lazy={**opt_lazy,**A,**(price_lazy(W,doc=I)if Q else{}),**taifex_eod_lazy(SCRATCH,W)};z,O=write_run(report,T,W,lazy);M={'local_seal_relative':str(z.relative_to(SCRATCH)),'local_object_count':O,'real_puts':0}
 if lazy:
  M['fallback_seal_relative']=str(write_run(report,T,W,without_options(lazy) if opt_lazy else{},salt='V343-NO-OPTIONS')[0].relative_to(SCRATCH))
 OUT.mkdir(parents=True,exist_ok=True);(OUT/'v342-seal-latest.json').write_text(jd(M)+'\n',encoding='utf-8');print(json.dumps({'status':'SEALED_OFFLINE_HOLD','eager':len(pub.OBJECT_KEYS)+1,'local_objects':O,'option_keys':len(opt_lazy),'view_model_keys':len(A),'l13f':e,'rot':i,'sc':o,'r5':r5 is not None,'metrics':0 if B is None else len(B),'split':P,'real_puts':0}))
MOVES_SHOWN,ROTATION_MAX_AGE=(8,timedelta(days=21))
def l13f(root,now,path=None):
 try:
  j=path or root/'data/cache/leopold_13f_t10_latest.json'
  if not j.is_file():
   return(None,'CACHE_MISSING')
  doc=_rj(j)
  if doc.get('refresh_status')!='COMPLETE'or 'history'not in doc:
   return(None,'CACHE_NOT_COMPLETE')
  b=doc['filing']['period']
  if offslot.stale_quarter(b,now)['status']=='STALE_QUARTER':
   return(None,'STALE_QUARTER')
  h=lambda r:abs(r.get('value_after_usd',0)+r.get('call_after_usd',0)-r.get('value_before_usd',0)-r.get('call_before_usd',0));g={r['key']:r for r in doc['exits']+[p['qoq']for p in doc['positions']if p.get('qoq')]if r['ticker']};e=sorted(g.values(),key=lambda r:-h(r))[:MOVES_SHOWN];f,d=({},doc.get('panel')or{})
  for i in doc.get('ownership_reconciliation',[]):
   f[i['status']]=f.get(i['status'],0)+1
  return({'v':1,'period':b,'filed':doc['filing']['filed'],'lag_days':doc['filing_lag']['days'],'late_days':doc['filing_lag']['late_days'],'book_usd':doc['long_book_usd'],'positions':len(doc['positions']),'qoq':doc['qoq_counts'],'periods_held':len(doc['history']['periods']),'cusip_map_complete':doc['history']['cusip_coverage']['map_complete'],'moves':[[m['ticker'],m['action'],m['shares_change_pct']]for m in e],'panel':{'ok':d.get('filers_ok'),'total':d.get('filers_total')},'recon':f,'regime_review':(doc.get('regime')or{}).get('review_overdue')},'OK')
 except Exception as err:
  return(None,f'CACHE_INVALID:{type(err).__name__}')
def rotation(root,now,path=None):
 try:
  g=path or root/'data/cache/sec_universe/latest.json'
  if not g.is_file():
   return(None,'CACHE_MISSING')
  doc=_rj(g)
  if not timedelta(minutes=-5)<=now-datetime.strptime(doc['collected_at'],'%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=timezone.utc)<=ROTATION_MAX_AGE:
   return(None,'STALE_UNIVERSE_CACHE')
  f=doc['payload'].get('rotation');b=(f or{}).get('companies')or{}
  if not b.get('rows'):
   return(None,'NO_COMPLETE_ROTATION')
  import global_universe as t11;d=t11.gate({},(doc['payload'].get('receipt')or{}).get('anchor_audit')or{})['label'];e=lambda r:[r['rank'],r['move'],r['reason_zh']];return({'v':1,'q':b['quarter'],'label':d,'co':[[str(r['label']).upper(),*e(r)]for r in b['rows'][:20]],'ind':[[r['id'],str(r['label'])[:40],*e(r)]for r in((f.get('industries')or{}).get('rows')or[])[:10]]},'OK')
 except Exception as err:
  return(None,f'CACHE_INVALID:{type(err).__name__}')
_deny=lambda:re.compile('|'.join(_rj(p if(p:=(SCRATCH/'config/denylist-v1.json')).is_file()else _REPO/'config/denylist-v1.json')['words']),re.I)
def _clean_ind(raw,deny):
 s=re.sub('\\s*[（(]SIC\\s*\\d+[）)]','',''.join((ch for ch in re.sub('[\\x00-\\x1f\\x7f\\s]+',' ',str(raw or ''))if(cp0:=ord(ch))<=65535 and not(127<=cp0<=159 or 55296<=cp0<=57343 or 8203<=cp0<=8207 or 8234<=cp0<=8238 or 8288<=cp0<=8303 or 65279==cp0 or 64976<=cp0<=65007 or cp0>=65534))))
 for b in(None,24):
  s=s.strip()[:b]
  while deny.search(s):
   s=re.sub(' {2,}',' ',deny.sub('',s))
 d,st=([],[])
 for ch in s:
  if ch in '（(':
   st.append(('）'if ch=='（'else ')',len(d)));d.append(ch)
  elif ch in '）)':
   if st:
    d.append(st.pop()[0])
  else:
   d.append(ch)
 if st:
  d=d[:st[0][1]]
 s=''.join(d).strip()
 while deny.search(s):
  s=re.sub(' {2,}',' ',deny.sub('',s)).strip()
 return s[:24].strip()
def _enrich(m,sym,deny,ex):
 zh,az=(_clean_ind(m.get('industry'),deny),_MACRO_ARCH_ZH.get((ar:=str(m.get('archetype')or '')),''))
 for k,v in(('names',_clean_ind(m.get('name'),deny)),('ind_en',az and ar.replace('_',' ').title())):
  if v:
   ex.setdefault(k,{})[sym]=v
 return az if az and(not zh or zh.endswith('市場標的'))else zh
_ymd=lambda s:bool(re.fullmatch('[0-9]{4}-[0-9]{2}-[0-9]{2}',s))
_pool_asof=lambda doc:max(x for x in(str(doc.get('asof')or ''),str(doc.get('numbers_asof')or ''))if _ymd(x))if any(_ymd(str(doc.get(k)or ''))for k in('asof','numbers_asof'))else ''
def global_top20(root,now,path=None):
 try:
  n=path or root/'data/cache/active_pool.json'
  if not n.is_file():
   return(None,'POOL_MISSING')
  doc=_rj(n);i=_pool_asof(doc)
  if not _ymd(i):
   return(None,'POOL_ASOF_INVALID')
  if not 0<=(now.date()-date.fromisoformat(i)).days<=14:
   return(None,'POOL_STALE')
  if not isinstance((b:=doc.get('global_top20')),list)or not b:
   return(None,'NO_GLOBAL_TOP20')
  q=doc.get('global_coverage')if isinstance(doc.get('global_coverage'),dict)else{};g,h,f,ex=(_deny(),{},[],{})
  for m in b[:20]:
   if not(isinstance(m,dict)and m.get('symbol')):
    continue
   sym,o=(str(m['symbol']).upper()[:15],str(m.get('market')or 'US').upper()[:8]);h[o]=h.get(o,0)+1;e=m.get('serenity_audit')if isinstance(m.get('serenity_audit'),dict)else{};d=m.get('yoy');j=round(float(d),4)if isinstance(d,(int,float))and(not isinstance(d,bool))else None;f.append([len(f)+1,sym,o,j if j is not None and abs(j)<10000 else None,str(e.get('thesis_type')or 'EXPANSION_THESIS')[:24],str(m.get('equity_capture')or e.get('equity_capture')or 'NONE')[:24],str(m['phase'])[:32]if m.get('phase')else None,_enrich(m,sym,g,ex)])
  if not f:
   return(None,'EMPTY_GLOBAL_ROWS')
  return({'v':1,'asof':i,'cov':[int(q.get(k)or 0)for k in('global_identity_total','evaluated_us','evaluated_nonus','eligible_us','eligible_nonus')],'mkts':dict(sorted(h.items())),'rows':f,**ex},'OK')
 except Exception as err:
  return(None,f'POOL_INVALID:{type(err).__name__}')
def discovery_radar_block(root,now,path=None):
 try:
  doc=_rj(path or root/'data/cache/active_pool.json');j=_pool_asof(doc)
  if not _ymd(j)or not 0<=(now.date()-date.fromisoformat(j)).days<=14 or(not isinstance((b:=doc.get('discovery_radar')),list)):
   return None
  i,n,ex=(_deny(),[],{})
  for m in b:
   m=m if isinstance(m,dict)else{};z,d,u,w=(pos_float(m.get('revenue_ttm_usd')),finite_float(m.get('score')),finite_float(m.get('adv_usd')),finite_float(m.get('yoy')));sym,y=(str(m.get('symbol')or '').strip().upper(),str(m.get('market')or '').strip().upper()or 'US')
   if len(n)==15 or z is None or d is None or(not re.fullmatch('[A-Z0-9][A-Z0-9.-]{0,14}',sym))or(not re.fullmatch('[A-Z]{2,8}',y))or(not 0.0<(g:=round(z/1000000.0,1))<=10000000.0)or(not 0.0<=(h:=round(d,1))<=100.0):
    continue
   q={x for x in(m.get('risk_tags')if isinstance(m.get('risk_tags'),list)else())if isinstance(x,str)};f={x for x in(m.get('flags')if isinstance(m.get('flags'),list)else())if isinstance(x,str)};o=('SMALL_CAP_DISCOVERY'in q or z<200000000.0,'LIQUIDITY_TIER_B'in q or(u is not None and u<5000000.0),m.get('equity_capture')not in(None,'','NONE')or 'EQUITY_CAPTURE_OVERHANG'in f,'REVENUE_STEP_CHANGE'in f,'FCF_POSITIVE_CONFIRMED'in f);w=None if w is None or abs((e:=round(w,4)))>=10000 else e;n.append([len(n)+1,sym,y,g,w,h,''.join((t for t,hit in zip('SLEJF',o)if hit)),_enrich(m,sym,i,ex)])
  sv=(root and cp.safe_read_json(Path(root)/'data/cache/serenity_signals_latest.json')or{}).get('source');sd=str((sv or{}).get('latest_post_at')or'')[:10]
  return{'v':1,'asof':j,'rows':n,**ex,**({'sd':sd}if sv is not None and __import__('bottleneck_top20_v3').source_state(sv,now)!='FRESH'and _ymd(sd)else{})}if n else None
 except Exception:
  return None
_BNK_SYMS=frozenset((str(it[0]).upper()for t in _CAT.get('topics')or()for it in t.get('leaders')or()if isinstance(it,list)and it));_TH_SHORT=_SU['th_short'];_bnk_key=lambda s:(f'{u}.AS'if'.'not in(u:=str(s or '').strip().upper())and u not in _BNK_SYMS and f'{u}.AS'in _BNK_SYMS else u)
UNSCREENED_ZH='增資狀態未篩'
def bottleneck_search_block(root,now,report=None,path=None):
 try:
  o=Path(path)if path is not None else Path(root)/'data/cache/active_pool.json';doc=_rj(o)if o.is_file()else{};h=_pool_asof(doc);e=_ymd(h)and 0<=(now.date()-date.fromisoformat(h)).days<=14
  if not e:
   h=str((report or{}).get('generated_at')or '')[:10]
   if not _ymd(h):
    return None
  US={_bnk_key(m.get('symbol'))for k in('bottleneck_watchlist','discovery_radar','global_top20','members')for m in(doc.get(k)or())if isinstance(m,dict)and(m.get('filings_unscreened')or m.get('wait_reason')=='COLD_START_FILINGS_UNSCREENED')}if e else set() # T/R/P rows alike
  b,d,dn=({},[],_deny());dok=lambda m:m.get('archetype')=='HARDWARE_SUPPLY_BOTTLENECK'and str(m.get('sic')or '').strip()!='3861'
  def put(sym,st,rk,sc,yoy,gm,th,ind='',un=False):
   u=_bnk_key(sym)
   if u in b or len(b)>=200 or not re.fullmatch('[A-Z0-9][A-Z0-9.-]{0,14}',u)or'_'in u:
    return
   ci=_clean_ind(str(ind or '').rpartition('・')[2][:16],dn);lb='C'if u in _BNK_SYMS else((ci if ci and re.search('[\u4e00-\u9fff]',ci)and not re.search('[A-Z0-9]+_[A-Z0-9]',ci)else _TH_SHORT.get(str(th or ''),'供給瓶頸'))[:16]or'供給瓶頸');lb=UNSCREENED_ZH if un or u in US else lb;rv=round(float(f),1)if(f:=finite_float(sc))is not None and 0.0<=f<=100.0 else None;yv=round(float(j),4)if(j:=finite_float(yoy))is not None and abs(j)<10000 else None;gv=round(float(n),4)if(n:=finite_float(gm))is not None and-5.0<n<5.0 else None;g=int(rk)if isinstance(rk,int)and(not isinstance(rk,bool))and(1<=rk<=500)else None;b[u]=[st,g,rv,yv,gv,lb];d.append(u)
  for cat_pass in(True,False):
   chk=lambda u,m:(lambda cu:(cu in _BNK_SYMS)if cat_pass else(cu not in _BNK_SYMS and dok(m)))(_bnk_key(u))
   if e:
    for i,m in enumerate((doc.get('global_top20')or())[:20],1):
     if isinstance(m,dict)and chk(str(m.get('symbol')or '').strip().upper(),m):
      au=m.get('serenity_audit')if isinstance(m.get('serenity_audit'),dict)else{};put(m.get('symbol'),'T',i,m.get('score'),m.get('yoy'),m.get('gross_margin'),au.get('thesis_type'),m.get('industry'))
    for i,m in enumerate((doc.get('discovery_radar')or())[:15],1):
     if isinstance(m,dict)and chk(str(m.get('symbol')or '').strip().upper(),m):
      put(m.get('symbol'),'R',i,m.get('score'),m.get('yoy'),m.get('gross_margin'),'BOTTLENECK_THESIS',m.get('industry'))
    for i,m in enumerate((doc.get('members')or())[:150],1):
     if isinstance(m,dict)and chk(str(m.get('symbol')or '').strip().upper(),m):
      au=m.get('serenity_audit')if isinstance(m.get('serenity_audit'),dict)else{};put(m.get('symbol'),'P',i,m.get('score'),m.get('yoy'),m.get('gross_margin'),au.get('thesis_type'),m.get('industry'))
   if e:
    for m in doc.get('bottleneck_watchlist')or():
     if isinstance(m,dict)and chk(str(m.get('symbol')or '').strip().upper(),m):
      put(m.get('symbol'),'P',None,m.get('score'),m.get('yoy'),m.get('gross_margin'),m.get('thesis_type'),m.get('industry'),m.get('wait_reason')=='COLD_START_FILINGS_UNSCREENED')
   if cat_pass:
    for r in((report or{}).get('ranks')or())[:20]:
     if isinstance(r,dict)and str(r.get('ticker')or '').strip().upper()in _BNK_SYMS:
      put(r.get('ticker'),'P',None,r.get('score'),r.get('revenue_yoy'),None,'BOTTLENECK_THESIS')
  while d and len(jd({'v':1,'asof':h,'items':b}).encode('utf-8'))>4400:
   b.pop(d.pop(),None)
  return{'v':1,'asof':h,'items':b}if b else None
 except Exception:
  return None
l13f_block=lambda root,now,path=None:l13f(root,now,path)[0];extras=lambda root,now:{'l13f':blk}if(blk:=l13f_block(root,now))is not None else{};EVENTS_MAX_AGE,EVENTS_PER_NAME,RECORD_MAX_AGE_DAYS,HEAT_MAX_AGE=(timedelta(days=7),2,4,timedelta(days=7))
_EDGAR,NO_ROW_REASON=(re.compile('^https://www\\.sec\\.gov/Archives/edgar/data/0*(\\d{1,10})/(\\d{18})/([A-Za-z0-9_.-]+)$'),_SU['no_row_reason']);SUFFIX_JURISDICTION={s:markets_registry()['.'+s]['code']for s in _SU['suf_jur']}
edgar_path=lambda url:f'{m[1]}/{m[2]}/{m[3]}'if isinstance(url,str)and(m:=_EDGAR.match(url))else None;_load=_rj;layers=lambda root,now=None:{str(c['symbol']).upper():[str(lay['id']),str(lay['name_zh'])[:24]]for lay in cp.layers_doc(root)['layers']for c in lay['capturers']}
def f13(root,now,path=None):
 doc,b=(_rj(path or root/'data/cache/leopold_13f_t10_latest.json'),{})
 if doc.get('refresh_status')!='COMPLETE'or offslot.stale_quarter(doc['filing']['period'],now)['status']=='STALE_QUARTER':
  return{}
 for d in[p['qoq']for p in doc['positions']if p.get('qoq')]+list(doc['exits']):
  try:
   if d.get('ticker')and d.get('action'):
    f=d.get('shares_change_pct');e=d['value_after_usd']+d.get('call_after_usd',0)if d['action']!='EXIT'else d['value_before_usd']+d.get('call_before_usd',0);b[str(d['ticker']).upper()]=[doc['filing']['period'],str(d['action']),None if f is None else round(float(f),4),round(float(e))]
  except(KeyError,TypeError,ValueError):
   pass
 return b
def events(root,now,path=None):
 doc,d=(_rj(path or root/'data/cache/public_event_research_latest.json'),{})
 if not timedelta(minutes=-5)<=now-parse_utc_iso(doc['retrieved_at'])<=EVENTS_MAX_AGE:
  return{}
 for e in sorted(doc['events'],key=lambda x:str(x['published_on']),reverse=True):
  b=d.setdefault(str(e['symbol']).upper(),[])
  if len(b)<EVENTS_PER_NAME and re.fullmatch('\\d{4}-\\d{2}-\\d{2}',str(e['published_on'])):
   b.append([e['published_on'],str(e['headline_zh'])[:40],edgar_path(e.get('source_url')),1 if e.get('status')=='PRIMARY_REVIEWED'else 0])
 return d
def actions(root,now):
 import bottleneck_top20_v3 as ca,dynamic_pool as dp,global_universe as gu;doc=ca.load_actions(root/'config/corporate-actions-v1.json',today=now.date());g,d=(gu.cache_doc(root,'cache/sec_filings/latest.json').get('records')or{},now.date().isoformat());f={str(e['target_symbol']).upper():e for e in doc['entries']if e.get('status')=='PENDING'};h={}
 for sym,n in ca.public_notes(doc,asof=now.date()).items():
  i=str(n.get('target_symbol')or '').upper()
  if n.get('status')=='PENDING'and dp.pending_released(g,i,f.get(i,n),d):
   continue
  u=sym.upper();b=str(n.get('acquirer_symbol')or n.get('related_symbol')if sym==n['target_symbol']else n['target_symbol']);r=pos_float(n.get('exchange_ratio'));h[u]=[str(n['kind']),str(n['status']),n.get('expected_close')or n.get('distribution_date'),b,edgar_path(n.get('source_url')),*([float(r)]if u==i and r else())]
 return h
def _cycle(row):
 if not isinstance(row,dict)or 'unavailable'in row:
  return['no',str((row or{}).get('unavailable')or NO_ROW_REASON)[:40]]
 b=next((x for x in row.get('suggestions')or[]if x.get('role')=='BALANCED'),None)or next(iter(row.get('suggestions')or[]),None)
 if b is None:
  return['no',_SU['no_strike_reason']]
 iv,d=(b.get('iv'),b.get('delta'));return['ok',str(row['expiry']),int(row['dte']),round(float(iv),4)if isinstance(iv,(int,float))and(not isinstance(iv,bool))else None,round(float(d),3)if isinstance(d,(int,float))and(not isinstance(d,bool))else None,b.get('delta_basis')]
def rights_reason(root,jurisdiction,sealed_reason):
 b=[p for p in _rj(root/'config/public-options-provider-candidates.json')['providers']if jurisdiction in p['jurisdictions']];d=next((p for p in b if p.get('runtime_enabled')),None)or next(iter(b),None);return[jurisdiction,d['id']if d else None,d['rights_status']if d else 'NO_PROVIDER',sealed_reason]
def _adr_cycles(root,ticker,rows):
 f=_try(lambda:str(_rj(root/'config/option-adr-map-v1.json')['listings'][ticker]['adr']).upper(),None,(OSError,ValueError,KeyError,TypeError))
 if f is None:
  return None
 b=rows.get(f)if isinstance(rows.get(f),dict)else{};g={}
 for k,d in(('w','weekly'),('m','monthly')):
  h=b.get(d);e=next((x for x in h.get('suggestions')or[]if x.get('role')=='BALANCED'),None)if isinstance(h,dict)else None
  if e and isinstance(e.get('bid'),(int,float))and(e['bid']>0)and isinstance(e.get('oi'),(int,float))and(e['oi']>=100):
   g[k]=_cycle(h)
 return{**g,'a':f}if g else None
def options(root,option_bodies,tickers,hv=None):
 g={}
 for key in OPTION_SHARD_KEYS:
  f=(option_bodies or{}).get(key)
  if isinstance(f,str)and f:
   for t,b in(json.loads(f).get('options')or{}).items():
    g.setdefault(str(t).upper(),b)
 h={}
 for raw in tickers:
  t=raw.upper();d=t.rsplit('.',1)[1]if '.'in t else '';b=g.get(t)if isinstance(g.get(t),dict)else{};blk=(hv or{}).get(t)
  if d in SUFFIX_JURISDICTION and(not(d=='ST'and any((isinstance(c,dict)and 'unavailable'not in c for c in(b.get('weekly'),b.get('monthly')))))):
   e=next((c['unavailable']for c in b.values()if isinstance(c,dict)and 'unavailable'in c),None);h[t]={'r':rights_reason(root,SUFFIX_JURISDICTION[d],str(e)[:40]if e else None)}
   if hv is not None:
    i=_adr_cycles(root,t,g)or{};h[t].update({k:v for k,v in(('w',i.get('w')or pub.hv_cycle(blk,pub.WEEKLY_HORIZON)),('m',i.get('m')or pub.hv_cycle(blk,pub.MONTHLY_HORIZON)),('a',i.get('a')))if v})
  else:
   w,m=(_cycle(b.get('weekly')),_cycle(b.get('monthly')))
   if hv is not None:
    if w[0]=='no':
     w=['nm',*m[1:]]if m[0]=='ok'else pub.hv_cycle(blk,pub.WEEKLY_HORIZON)or w
    if m[0]=='no':
     m=pub.hv_cycle(blk,pub.MONTHLY_HORIZON)or m
   h[t]={'w':w,'m':m,**({'v':hc}if hv is not None and w[0]=='nm'and(hc:=pub.hv_cycle(blk,pub.WEEKLY_HORIZON))else{}),**({'h':blk['hv']}if blk and any((c[0]in('ok','nm')and c[3]is None for c in(w,m)))else{})}
 return h
filing_records=lambda root,now:{str(sym).upper():r for sym,r in(((offslot.load_fresh_cache(root,'sec_filings',now)or{}).get('payload')or{}).get('records')or{}).items()if isinstance(r,dict)and r.get('u')and(0<=(now.date()-date.fromisoformat(r['u'])).days<=RECORD_MAX_AGE_DAYS)}
def atm_reason(atm,market_cap):
 import global_universe as t09a;p=atm.get('p')
 if not(p and p[2]or atm.get('q')):
  return None
 d=t09a.dilution_flags([{'atm':True,'capacity_usd':p[3]if p and p[2]else None}],market_cap,None);b=next((f for f in d['flags']if f.startswith('ATM')),None);return[b,d['atm_pct_of_market_cap']]if b else None
_from_records=lambda key:lambda root,now:{sym:r[key]for sym,r in filing_records(root,now).items()if r.get(key)}
def radar_heat(root,now):
 f=((offslot.load_fresh_cache(root,'news_radar',now)or{}).get('payload')or{}).get('heat')or[]
 if not f:
  return{}
 b={}
 for e in offslot.parse_sec_universe((offslot.companyfacts_cache_dir(root)/'company_tickers.json').read_bytes()):
  if e.get('tickers'):
   b.setdefault(int(e['cik']),str(e['tickers'][0]).upper())
 g={}
 for r in f:
  try:
   sym=b.get(int(r.get('cik',-1)));d=str(r.get('last_seen')or '')[:10]
   if sym and r.get('gate_ok')is True and re.fullmatch('\\d{4}-\\d{2}-\\d{2}',d)and(0<=(now.date()-date.fromisoformat(d)).days<=HEAT_MAX_AGE.days):
    g[sym]=[d,int(r['mentions']),int(r['n_sources']),1 if r.get('eight_k')else 0]
  except(AttributeError,KeyError,TypeError,ValueError):
   pass
 return g
_filing_sources=lambda:[('ma',_from_records('ma')),('atm',_from_records('atm')),('on',_from_records('on')),('k8',_from_records('k8')),('hm',radar_heat)]
def deep_cards(root,now,tickers,market_caps=None,option_bodies=None,hv=None):
 b=[('ly',layers),('f13',f13),('ev',events),('ca',actions),*_filing_sources(),('op',lambda r,n:options(r,option_bodies,tickers,hv)if option_bodies else{})];f={k:_try(lambda fn=fn:fn(root,now),dict)for k,fn in b};g={}
 for raw in tickers:
  t=raw.upper();dc={k:f[k][t]for k,_ in b if f.get(k,{}).get(t)}
  if not dc:
   continue
  if dc.get('atm')and(e:=_try(lambda d=dc['atm']:atm_reason(d,(market_caps or{}).get(t)))):
   dc={**dc,'atm':{**dc['atm'],'ab':e}}
  g[t]=dc
 return g
def badges(dc):
 d=dc or{};b=d.get('atm')or{};return[c for c,on in(('13F',bool(d.get('f13'))),('ATM',bool((b.get('p')or[0,0,0])[2]or b.get('q'))),('MA',bool(d.get('ma')or d.get('ca'))),('ORD',bool(d.get('on'))))if on]
KEEP,CONFIG=(5,SCRATCH/'config/industry-rotation-v1.json');COMPONENTS=tuple(((k,l,tuple(p),ck,pk)for k,l,p,ck,pk in _CAT['rot_components']));_short=lambda name:str(name).split(' (')[0][:40];_hist_num=lambda v:float(v)if isinstance(v,(int,float))and(not isinstance(v,bool))else None
_fmt=lambda key,raw:'無資料'if raw is None else f'{raw:+.1f}pp'if key=='inv'else f'{raw:+.1f}%';_formula=lambda:_try(lambda:_rj(CONFIG).get('strength_formula')or{})
def _entry(row,formula):
 e={}
 for key,_,path,d,b in COMPONENTS:
  f=_hist_num(functools.reduce(lambda cur,step:cur.get(step)if isinstance(cur,dict)else None,path,row));g=formula.get(d);e[key]=[f,None if g is None else min(max(f or 0.0,0.0),g)*(formula.get(b,1.0)if b else-1.0)]
 return{'s':_hist_num(row.get('strength')),'c':e}
def _why(before,after,qualified=True,unpriced=None):
 if not qualified:
  return _SU['why_unqual']
 if not isinstance(after,dict)or not isinstance(before,dict):
  return _SU['why_first']if isinstance(after,dict)else _SU['why_nodata']
 d=[(abs(a[1]-b[1]),key,label,b[0],a[0])for key,label,*_ in COMPONENTS if isinstance((b:=(before.get('c')or{}).get(key)),list)and isinstance((a:=(after.get('c')or{}).get(key)),list)and(len(b)==len(a)==2)and(b[1]is not None)and(a[1]is not None)and(abs(a[1]-b[1])>1e-09)]
 if not d:
  return unpriced or _SU['why_same']
 _,key,label,rb,ra=max(d,key=lambda m:m[0]);return f'最大變動：{label} {_fmt(key,rb)}→{_fmt(key,ra)}'
def advance(prev,top5,industries,day,qualified=None):
 u,n,g=([t['id']for t in top5],{t['id']:_short(t['name'])for t in top5},_formula());e=None if g else _SU['unpriced_err']if g is None else _SU['unpriced_nof'];q={str(r.get('industry_id')):_entry(r,g or{})for r in industries if isinstance(r,dict)}
 if not(isinstance(prev,dict)and prev.get('v')==1 and isinstance(prev.get('ids'),list)and isinstance(prev.get('events'),list)):
  return{'v':1,'since':day,'ids':u,'names':n,'figs':q,'events':[]}
 b=list(prev['events'])
 if u!=prev['ids']:
  j,d,f=(prev['ids'],prev.get('names')or{},prev.get('figs')or{});h,o=([i for i in u if i not in j],[i for i in j if i not in u]);ev={'d':day,'in':[[i,n[i],_why(f.get(i),q.get(i),unpriced=e)]for i in h],'out':[[i,str(d.get(i,i)),_why(f.get(i),q.get(i),qualified is None or i in qualified,e)]for i in o]}
  if not h and(not o):
   ev['mv']=[[i,n[i],j.index(i)+1,u.index(i)+1]for i in u if j.index(i)!=u.index(i)]
  b.insert(0,ev)
 return{'v':1,'since':prev.get('since')or day,'ids':u,'names':{**(prev.get('names')or{}),**n},'figs':q,'events':b[:KEEP]}
block=lambda state:None if not state else{'v':1,'since':state['since'],'events':state['events']}
def update(path,top5,industries,day,qualified=None):
 def _do():
  b=cp.safe_read_json(path)
  if not top5:
   return block(b)if isinstance(b,dict)and b.get('v')==1 else None
  state=advance(b,top5,industries,day,qualified);cp.atomic_write_bytes(path,json.dumps(state,ensure_ascii=False).encode('utf-8'),fsync_dir=False);return block(state)
 return _try(_do)
TICKER_MAP=SCRATCH/'config/serenity-ticker-map-v1.json';SUFFIX_MARKET={s[1:]:m['market']for s,m in markets_registry().items()if s};ALIAS,NUM_ALIAS=(re.compile('^[A-Z][A-Z0-9.-]{0,14}$'),re.compile('^(?:\\d{4}|\\d{6})$'));_market=lambda symbol:SUFFIX_MARKET.get(symbol.rsplit('.',1)[1])if '.'in symbol else None
def _identity_rows(identity):
 e={}
 for b in((identity or{}).get('symbol_shards')or{}).values():
  for d in b.get('rows',[]):
   e.setdefault((str(d[0]).upper(),str(d[2])),d)
 return e
def build(universe,identity=None,ticker_map=None,*,extra_symbols=None,numeric_aliases=False):
 d=ticker_map if ticker_map is not None else _try(lambda:_rj(TICKER_MAP),dict,(OSError,ValueError));b,n,e,h=(_identity_rows(identity),{str(t).upper()for t in universe},{},{})
 for g in('cashtags','names'):
  for key,w in(d.get(g)or{}).items():
   symbol=str(w['symbol']).upper();e.setdefault(symbol,{'n':w.get('name'),'x':w.get('exchange'),'c':w.get('currency'),'src':'REVIEWED'});x=str(key).upper().replace(' ','')
   if ALIAS.match(x)and x not in n:
    h.setdefault(symbol,set()).add(x)
 for symbol in n:
  if _market(symbol)is not None:
   e.setdefault(symbol,{'n':None,'x':None,'c':None,'src':'UNIVERSE'})
 for f in extra_symbols or():
  symbol=str(f or '').strip().upper()
  if symbol and _market(symbol)is not None and(symbol not in e)and(len(e)<195):
   e[symbol]={'n':None,'x':None,'c':None,'src':'POOL'}
 y=[]
 for symbol,w in sorted(e.items()):
  i=_market(symbol)
  if i is None:
   continue
  j=symbol.rsplit('.',1)[0]
  if(q:=b.get((j,i))):
   w={'n':q[4],'x':q[1],'c':q[7],'src':'ID_SHARD'if w['src']=='UNIVERSE'else 'POOL+ID_SHARD'if w['src']=='POOL'else 'REVIEWED+ID_SHARD'}
  u=j.upper();o=h.get(symbol,set())|({u}if ALIAS.match(u)and u not in n else set())|({u}if numeric_aliases and NUM_ALIAS.match(u)and(not(len(u)==4 and 1900<=int(u)<=2100))and(u not in n)else set());y.append({'s':symbol,'a':sorted(o-{symbol}),'n':str(w['n']or symbol)[:40],'x':str(w['x']or '?')[:24],'c':str(w['c']or '?')[:4],'k':i,'i':None,'cv':int(symbol in n),'src':w['src']})
 return{'v':1,'rows':y[:195]}
RECEIPT,SCHEMA,OUTCOME,_R4=(Path('config/serenity-r5-receipt-v1.json'),'serenity-r5-receipt-v1','EXC12M','serenity-r4-receipt-v1');_r5_num=lambda v:isinstance(v,(int,float))and(not isinstance(v,bool))and math.isfinite(v)
def oos_from_receipt(receipt):
 if receipt.get('schema')not in(SCHEMA,_R4)or not isinstance(receipt.get('kept'),list)or(not receipt['kept']):
  return None
 d=(receipt.get('backtest')or{}).get('rules')or{};e=[]
 for g in receipt['kept']:
  b=d.get(g)
  if not isinstance(b,dict)or not(receipt['schema']==_R4 or(b.get('verdict')=='KEPT'and b.get('expect')=='higher')):
   continue
  f=(((b.get('outcomes')or{}).get(OUTCOME)or{}).get('PRIMARY')or{}).get('test')or((b.get('treatments')or{}).get('EXCLUDE_TERMINAL')or{}).get('test')or{};q=f.get('quarters_with_spread')
  if f.get('enough')is True and _r5_num(f.get('mean_spread'))and isinstance(q,int)and(not isinstance(q,bool))and(q>=1):
   e.append((float(f['mean_spread']),q))
 if not e:
  return None
 h=sum((s for s,_ in e))/len(e)*100;return[round(h,1),min((q for _,q in e))]if abs(h)<10000 else None
display=lambda root,receipt=None:_try(lambda:{'oos':oos}if isinstance((doc:=(receipt if receipt is not None else _rj(p if(p:=(Path(root)/RECEIPT)).is_file()else Path(root)/'config'/f'{_R4}.json'))),dict)and(oos:=oos_from_receipt(doc))else None);blocks347=blocks349=sys.modules[__name__];S=_REPO
C,RUN,U_OUT=(S,S/'data/v342-sec-core/run-data',S/'data/v342-sec-core/output')
def read(path):
 p=path.resolve();cp.req(p==S or S in p.parents,'INPUT_OUTSIDE_INSTALLED_RUNTIME',RuntimeError);return json.loads(p.read_text(encoding='utf-8'))
U_sha,canon=(lambda p:cp.sha256_hex(p.read_bytes()),lambda v:cp.canon_bytes(v,ensure_ascii=False,allow_nan=False).decode('utf-8'))
def U_main():
 sys.path.insert(0,str(S/'scripts'));H=cp.layers_doc(S)['layers'];w,u,y=(read(RUN/'identity.json'),read(RUN/'eligible.json'),read(RUN/'top20-sec-core.json'));E=w.get('originals_snapshot');o=sorted(set(E))if isinstance(E,list)and E and all((isinstance(x,str)for x in E))else sorted({x['symbol']for l in H for x in l['capturers']});N,q,A=(len(o),{x['ticker']:x for x in w['selected']},{x['ticker']:x for x in u['items']});assert 20<=N<=80 and 20<=len(q)<=N and(20<=len(A)<=len(q))and(set(A)<=set(q)<=set(o))and(len(y['ranks'])==20);z=[]
 for t in o:
  st='SEC_10K_TWO_YEAR_BOUND'if t in A else 'SEC_IDENTITY_NO_BOUND_ANNUAL_FACTS'if t in q else 'SEC_US_LISTING_IDENTITY_UNVERIFIED';row={'ticker':t,'state':st,'research_layer_only':True,'quote_state':'NO_QUOTE','price':None,'sec_us_listing_identity_established':t in q}
  if t in q:
   row['exchange']=q[t]['exchange']
  if t in A:
   a=A[t];assert a['both_revenue_operands_sec_bound']is True and a['accession_crosschecked']is True;row.update({k:a[k]for k in('revenue_yoy','net_income_margin','source_sha256','source_acquired_at','filed','period_end')},accession_crosschecked=True,both_revenue_operands_sec_bound=True)
  z.append(row)
 j=[]
 for i,r in enumerate(y['ranks'],1):
  assert r['rank']==i and r['ticker']in A and(r['price_state']=='NO_QUOTE')and(r['last_price']is None)and(r['quote_date']is None);assert r['no_quote_branch_v1']is True and r['original_score_parts']['renorm_denominator']==75 and(r['both_revenue_operands_sec_bound']is True)and(r['accession_crosschecked']is True);j.append({'rank':i,'ticker':r['ticker'],'score':r['score'],'original_layer':r['original_layer'],'revenue_yoy':r['revenue_yoy'],'net_income_margin':r['net_income_margin'],'annual_revenue_usd':r['revenue_usd'],'prior_annual_revenue_usd':r['prior_revenue_usd'],'filed':r['filed'],'period_end':r['period_end'],'source_sha256':r['source_sha256'],'source_acquired_at':r['source_acquired_at'],'both_revenue_operands_sec_bound':True,'no_quote_branch_v1':True,'no_quote_method':'B34_SEC_ONLY_EXPLICIT_NO_QUOTE_V1','price_state':'NO_QUOTE','last_price':None,'quote_date':None,'market_cap':None,'long_term_return':None})
 B={st:sum((x['state']==st for x in z))for st in _SU['u_states']};assert sum(B.values())==N and B['SEC_10K_TWO_YEAR_BOUND']==len(A)and(len({x['ticker']for x in j})==20);e,g=(max((x['filed']for x in A.values())),max((x['period_end']for x in A.values())));n,b,d=(w['retrieved_at'],u['retrieved_at'],100000);f={t:row['revenue_trend_basis']for t,row in sorted(A.items())if isinstance(row.get('revenue_trend_basis'),dict)};D=u.get('quarterly_coverage')
 if(RUN/'fundamentals.json').is_file():
  try:
   F=read(RUN/'fundamentals.json')
   if D is None and isinstance(F.get('quarterly_coverage'),dict):
    D=F['quarterly_coverage']
   for t,qb in sorted((F.get('sec_only_quarterly')or{}).items()):
    if t not in f and isinstance(qb,dict)and(qb.get('status')=='OK')and isinstance(qb.get('revenue_trend_basis'),dict):
     f[t]=qb['revenue_trend_basis']
  except(OSError,ValueError,KeyError,TypeError):
   pass
 report={**_SU['u_rep'],'generated_at':y['computed_at'],'source_report_sha256':U_sha(RUN/'top20-sec-core.json'),'coverage':{**_SU['u_cov'],'frozen_industry_layer_count':len(H),'screened_symbol_count':N,'sec_listing_identity_count':len(q),'annual_two_period_sec_bound_count':len(A),'sec_identity_without_bound_annual_count':len(q)-len(A),'unverified_sec_listing_identity_count':N-len(q),'typed_status_count':N,'sec_identity_retrieved_at':n,'sec_annual_retrieved_at':b,'latest_annual_filed_at':e,'latest_annual_period_end':g},'universe':z,'ranks':j,'records':j}
 if isinstance(D,dict):
  report['quarterly_coverage']=D
 for h in[f,{r['ticker']:f[r['ticker']]for r in j if r['ticker']in f}]if f else():
  G={**report,'revenue_trend_basis':h}
  if len(canon(G).encode('utf-8'))<=d:
   report=G;break
 U_OUT.mkdir(parents=True,exist_ok=True);path=U_OUT/'v342-sec-growth-report.json';path.write_text(canon(report)+'\n',encoding='utf-8');(U_OUT/'b36-sec-universe.json').write_text(canon({**_SU['b36_head'],'original_layers':len(H),'screened_total':N,'sec_matched':len(q),'sec_annual_bound':len(A),'not_annual_bound':len(q)-len(A),'not_verified_sec_identity':N-len(q),'ranked':20,'SEC_identity_retrieved_at':n,'SEC_annual_retrieved_at':b,'latest_filed':e,'latest_period_end':g,'source_input_digest':U_sha(RUN/'top20-sec-core.json'),'output_sha256':U_sha(path)})+'\n',encoding='utf-8');print(json.dumps({'schema':'R1_SEC_COHORT','screened':N,'sec_listing':len(q),'annual_bound':len(A),'ranked':len(j),'options':'UNCHANGED_OUT_OF_SCOPE'}))
if __name__=='__main__':
 U_main();main()
