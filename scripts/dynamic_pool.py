#!/usr/bin/env python3
"""v3.5.9 dynamic pool (owner D5, 2026-12-01): Top20 + 10 buffer names under Serenity logic (Windows side only).""";from __future__ import annotations;import argparse,hashlib,itertools,json,marshal,math,os,re,sys,threading;from contextlib import nullcontext;from functools import cached_property;from datetime import date,datetime,timedelta,timezone;from pathlib import Path;from typing import Any;SCRIPT_DIR=Path(__file__).resolve().parent;sys.path.insert(0,str(SCRIPT_DIR))if(str(SCRIPT_DIR)not in sys.path)else None;import core_primitives as cp;ROOT=SCRIPT_DIR.parent;CONFIG,POLICY,ACTIONS,POOL_FILE,LEDGER_FILE,SCHEMA,ENTRY_CODES=ROOT/"config"/"dynamic-pool-v1.json",ROOT/"config"/"thesis-phase-policy-v1.json",ROOT/"config"/"corporate-actions-v1.json","active_pool.json","active_pool_ledger.json","active-pool-v1",("INITIAL","ENTER_OUTSCORED","ENTER_VACANT");_k=frozenset(("AUDITOR_CHANGE_8K_401","IMPAIRMENT_8K_206","INVENTORY_OUTPACING_REVENUE","RECEIVABLES_OUTPACING_REVENUE","CASH_CONVERSION_WEAK","ATM_CAPACITY_UNKNOWN","ATM_SALES_OVERHANG","SERIAL_ATM_OVERHANG"));_CAP_TAGS=(("buyback_ttm",(("us-gaap","PaymentsForRepurchaseOfCommonStock"),("ifrs-full","PaymentsToAcquireOrRedeemEntitysShares"))),("dividends_ttm",(("us-gaap","PaymentsOfDividends"),("us-gaap","PaymentsOfDividendsCommonStock"),("ifrs-full","DividendsPaidClassifiedAsFinancingActivities"))));_al=(("revenue_yoy","營收年增","{:+.0f}%"),("revenue_acceleration","增速較前期","{:+.0f} 個百分點"),("gross_margin_change","毛利率變動","{:+.1f} 個百分點"),("rpo_yoy","未履約訂單年增","{:+.0f}%"));_WHY_FLAGS=(({"OPERATING_LEVERAGE_CONFIRMED"},"營業槓桿擴張"),({"FCF_POSITIVE_CONFIRMED"},"自由現金流為正"),({"EQUITY_CAPTURE_OVERHANG","ATM_SALES_OVERHANG","SERIAL_ATM_OVERHANG"},"稀釋／ATM 潛在壓抑"),({"GROSS_MARGIN_CONTRACTING"},"毛利率收斂須觀察"),({"INVENTORY_OUTPACING_REVENUE"},"庫存增速高於營收須觀察"),({"RECEIVABLES_OUTPACING_REVENUE"},"應收增速高於營收須觀察"),({"CASH_CONVERSION_WEAK","WORKING_CAPITAL_STRESS"},"現金轉換與營運資金壓力待驗證"),({"AUDITOR_CHANGE_8K_401"},"近期更換簽證會計師須留意"),({"IMPAIRMENT_8K_206"},"近期揭露重大減損須留意"),({"MARGIN_ANOMALY"},"毛利率跳升伴隨營運資金背離須檢視"),({"INTEREST_COVERAGE_WEAK"},"利息保障倍數偏低須觀察"),({"GOODWILL_ROLLUP_STRESS"},"商譽占比偏高且利潤收斂須檢視"),({"LOW_MARGIN_GROWTH_DRAG","LOW_MARGIN_PASSTHROUGH_DRAG"},"低毛利轉手成長稀釋須觀察"),({"SBC_MASKED_FCF"},"扣除股權獎酬後自由現金流轉負"),({"CYCLICAL_PEAK_INVENTORY_TRAP"},"景氣高峰毛利伴隨庫存攀升警示"),({"CYCLICAL_PEAK_TRAP","CYCLICAL_PEAK_MARGIN_HIGH"},"毛利率處景氣循環高檔區須留意"));_pos_finite,load_config,canon,atomic_write,_STAT_CACHE=(lambda v:cp.pos_float(v)is not None),(lambda path=CONFIG:cp.rjson(path)),(lambda value:cp.canon_bytes(value,newline=True)),cp.atomic_write_bytes,{};_dattr=lambda o,a,d=None:v if isinstance(v:=getattr(o,a,None),dict)else({}if d is None else d);_ah=lambda blob,tags:{t:json.JSONDecoder().raw_decode(a,m.end()-1)[0]for t in tags if(m:=re.compile(rf'"{re.escape(t)}"\s*:\s*\{{').search(a,g.end()))}if(g:=re.search(r'"us-gaap"\s*:\s*\{',a:=blob.decode("utf-8")))else{}
pending_released=lambda fls,s,v,d_iso:isinstance(fr:=(fls or{}).get(str(s or "").upper()),dict)and any(isinstance(r,(list,tuple))and len(r)>=2 and str(r[0])=="DELISTING_OR_DEREGISTRATION"and str(r[1])<=d_iso for r in fr.get("kl")or())and any(isinstance(r,(list,tuple))and len(r)>=2 and str(v.get("announced_on")or "")<str(r[0])<=d_iso and({"2.01","3.01","5.01"}&{i.strip()for i in str(r[1]).split(",")})for r in fr.get("k8")or())
class Inputs:
 def __init__(self,root,tw_dir=None,cfg=None,bars_overlay=None,fast_cache_dir=None):import global_universe as gps;import global_universe as gu;self.root,self.cfg=Path(root),cfg or load_config();d=self.root/"data"/"cache";a=lambda name:gu.cache_doc(self.root,f"cache/{name}");self.records,self.filings=a("sec_universe/latest.json").get("records",{}),a("sec_filings/latest.json").get("records",{});self.bars_dir,self.facts_dir,self.pit_dir,self.bars_overlay=d/"universe_prices"/"bars",self.root.parent/"Cache"/"sec_companyfacts"/"ciks",self.root.parent/"Cache"/"sec_pit",(Path(bars_overlay)if bars_overlay else None);self.fast_dir,self._fast_explicit,self._pec,self._tails=gu.pec_dir(self.root,fast_cache_dir),bool(fast_cache_dir or os.environ.get("II_FAST_CACHE_DIR")),None,{};e=a("nonus_revenue/latest.json");self.nonus_bases_full={str(k).upper():v for k,v in(e.get("bases")or{}).items()if isinstance(v,dict)};self.tw_months={str(k).upper():v for k,v in(e.get("tw_months")or{}).items()if isinstance(v,dict)};self.nonus_bases=set(self.nonus_bases_full);g=a("prices/latest.json");self.fx_rates={"USD":1.0}|{str(c).upper():float(i["usd_per_unit"])for c,i in((g.get("fx")or{}).get("rates")or{}).items()if isinstance(i,dict)and _pos_finite(i.get("usd_per_unit"))};self.price_currencies={str(s).upper():str(i["currency"]).strip()for s,i in(g.get("symbols")or{}).items()if isinstance(i,dict)and isinstance(i.get("currency"),str)and str(i.get("currency")).strip()};self.global_identity,self.global_identity_counts=gu.load_global_identity_roster_file(d/"identity_shards_latest.json");self.news_radar_ciks={int(r["cik"])for r in(a("news_radar/latest.json").get("heat")or[])if isinstance(r,dict)and r.get("gate_ok")is True and isinstance(r.get("cik"),int)};cf=a("sec_companyfacts/latest.json").get("ciks")or{};self.companyfacts_collected={str(k):str(v.get("collected_at")or "")[:10]for k,v in(cf.items()if isinstance(cf,dict)else())if isinstance(v,dict)and v.get("collected_at")};self.phases=_macro_phases(self.root);b=a("serenity_signals_latest.json");lc=(datetime.now(timezone.utc)-timedelta(days=float(b.get("window_days")or 120))).strftime("%Y-%m-%dT%H:%M:%SZ");self.leads={str(s["symbol"]).upper()for s in b.get("signals",[])if isinstance(s,dict)and s.get("symbol")and str(s.get("latest_at")or "")>=lc};self.signal_lifecycles={str(s["symbol"]).upper():str(s["lifecycle"])for s in b.get("signals",[])if isinstance(s,dict)and s.get("symbol")and s.get("lifecycle")};self._init_lead_graph(b);self.static_layers,self.rotation_subindustries,self._pending_cache=self._static_layers(),self._rotation_subindustries(),{};self.pending,self.limits,self.tw_rows=self.pending_for(date.today()),dict(cp.stat_memo(POLICY,_STAT_CACHE,8,lambda p:cp.rjson(p)["thresholds"],None)or cp.rjson(POLICY)["thresholds"]),(self._tw_rows(tw_dir)if tw_dir else[]);f=cp.safe_read_json(d/"cision_interim_revenue.json");self.cision_revenue={str(k).upper():v for k,v in f.items()if isinstance(v,dict)}if isinstance(f,dict)else{};self.fallback_names,self._cache_lock,self._facts,self._bars,self._bulk_acq,self._filed_cache,self.global_pit=_l(self),threading.RLock(),{},{},{},{},gps.open_runtime_store(self.root)
 def close(self):
  a=getattr(self,"global_pit",None);self.global_pit=None
  if a is not None:a.close()
  if pc:=self.__dict__.get("_pec"):pc["c"].close()
  self._pec=False
 __enter__,__exit__=(lambda self:self),(lambda self,*_exc:self.close());_nonsec_doc=lambda self:__import__("global_universe").cache_doc(self.root,"cache/nonsec_fundamentals/latest.json")
 def _nonsec_meta(self):
  if "_ns_meta"not in self.__dict__:
   a=cp.safe_read_json(self.root/"data/cache/nonsec_fundamentals/latest.json",{},encoding="utf-8-sig");self.__dict__["_ns_meta"]=a["payload"]if isinstance(a,dict)and isinstance(a.get("payload"),dict)else(a if isinstance(a,dict)else{})
  return self.__dict__["_ns_meta"]
 def nonsec_for_market(self,mkt):
  if "nonsec_symbols"in self.__dict__:
   return{str(k).upper():v for k,v in(self.__dict__["nonsec_symbols"]or{}).items()if isinstance(v,dict)}
  m=str(mkt or "US").upper();a=self.__dict__.setdefault("_ns_mkt",{})
  if m not in a:
   c=self._nonsec_meta()
   if c.get("sharded")is True:
    b=cp.safe_read_json(self.root/"data/cache/nonsec_fundamentals/shards"/f"{m}.json",{});d=b.get("symbols")if isinstance(b,dict)else{}
   else:
    d=c.get("symbols")
   a[m]={str(k).upper():v for k,v in(d.items()if isinstance(d,dict)else())if isinstance(v,dict)}
  return a[m]
 us_nonsec_symbols=property(lambda self:self.nonsec_for_market("US"))
 def nonsec_fetched_at(self,sym):
  if "nonsec_fetched"in self.__dict__:
   return(self.__dict__["nonsec_fetched"]or{}).get(sym)
  if "_ns_fa"not in self.__dict__:
   fa=self._nonsec_meta().get("fetched_at");self.__dict__["_ns_fa"]={str(k).upper():str(v)[:10]for k,v in(fa.items()if isinstance(fa,dict)else())}
  return self.__dict__["_ns_fa"].get(sym)
 nonsec_symbols=cached_property(lambda self:self.__dict__.setdefault("_nsl",{}).setdefault("nonsec_symbols",(lambda ns:{str(k).upper():v for k,v in(ns.items()if isinstance(ns,dict)else())if isinstance(v,dict)})(self._nonsec_doc().get("symbols",{}))));nonsec_fetched=cached_property(lambda self:self.__dict__.setdefault("_nsl",{}).setdefault("nonsec_fetched",(lambda fa:{str(k).upper():str(v)[:10]for k,v in(fa.items()if isinstance(fa,dict)else())})(self._nonsec_doc().get("fetched_at"))));tw_u4_ready=cached_property(lambda self:(lambda pos_cnt:self.nonus_bases|{s for s,a in self.nonsec_symbols.items()if s.endswith((".TW",".TWO"))and(pos_cnt(a,"quarterlyTotalRevenue")>=4 or pos_cnt(a,"annualTotalRevenue")>=2)})(lambda s,k:sum(1 for r in s.get(k)or[]if isinstance(r,dict)and isinstance((r.get("reportedValue")or{}).get("raw"),(int,float))and r["reportedValue"]["raw"]>0)));pec=lambda self:cp.within(self._cache_lock,lambda _:self._pec if self._pec is not None else[setattr(self,"_pec",cp.try_call(lambda:((gu:=__import__("global_universe")),(gu.pec_open(self.fast_dir,self.root,gu.engine_sig(self.cfg,self.limits,self.root))if self.fast_dir is not None and not self.bars_overlay and(self._fast_explicit or(self.fast_dir/gu.PEC_DB).is_file()or len(os.listdir(self.pit_dir))>50)else None))[-1],None)or False),self._pec][-1])or None;bar_stats=lambda self:self.__dict__["_bst"]if "_bst"in self.__dict__ else self.__dict__.setdefault("_bst",cp.try_call(lambda:{e.name.upper():[(s:=e.stat()).st_mtime_ns,s.st_size,e.path]for e in os.scandir(self.bars_dir)if e.name.endswith(".json")},{},OSError));us_cache=lambda self:self.__dict__["_pcx"]if "_pcx"in self.__dict__ else self.__dict__.setdefault("_pcx",cp.try_call(self._us_cache_open)if self.pec()else None)
 def _us_cache_open(self):
  from concurrent.futures import ThreadPoolExecutor;import global_universe as gu;pc=self.pec();c=pc["c"];a=lambda:cp.try_call(lambda:{int(e.name[3:13]):((s:=e.stat()).st_mtime_ns,s.st_size)for e in os.scandir(self.pit_dir)if gu.RECORD_FILE.fullmatch(e.name)},{},OSError);d=lambda:cp.try_call(lambda:{int(e.name[3:13]):[(s:=e.stat()).st_mtime_ns,s.st_size]for e in os.scandir(self.facts_dir)if len(e.name)==18 and e.name.startswith("CIK")and e.name.endswith(".json")and e.name[3:13].isdigit()},{},OSError)
  with ThreadPoolExecutor(max_workers=3)as ex:
   fb,fp,ff=ex.submit(self.bar_stats),ex.submit(a),ex.submit(d);i,st,cf=fb.result(),fp.result(),ff.result()
  us={n[:-5]:v for n,v in i.items()if "."not in n[:-5]};f={k:(m,z)for k,m,z in c.execute("SELECT symbol, mtime_ns, fsize FROM us_bars_tail")};b,g=[k for k,v in us.items()if f.get(k)!=(v[0],v[1])],[(k,)for k in f if k not in us];h=cp.within(ThreadPoolExecutor(max_workers=8),lambda ex:list(ex.map(lambda k:(lambda rows:(k,us[k][0],us[k][1],rows[-1][0]if rows else 0,len(rows or()),gu._pz(rows)))(cp.try_call(lambda:_x(Path(us[k][2]),30),None,(OSError,ValueError))),b)))if b else[]
  if h or g:gu._pec_w(c,lambda cc:(cc.executemany("DELETE FROM us_bars_tail WHERE symbol = ?",g),cc.executemany("INSERT OR REPLACE INTO us_bars_tail VALUES (?,?,?,?,?,?)",h)))
  self._tails.update({k:t for k,m,z,t in c.execute("SELECT symbol, mtime_ns, fsize, tail_json FROM us_bars_tail")if us.get(k,(None,None))[:2]==[m,z]});self._tails.update({r[0]:r[5]for r in h});return{"st":st,"meta":{},"rows":{},"loaded":False,"new":[],"e":pc["e"],"c":c,"ub":{},"ubd":set(),"cf":cf}
 us_flush=lambda self:cp.try_call(lambda:((x:=self.__dict__.get("_pcx"))and(x["ubd"]and __import__("global_universe")._pec_w(x["c"],lambda c:(c.executemany("INSERT OR REPLACE INTO run_memo VALUES (?,?,?)",[(f"ub|{d}",x["e"],__import__("global_universe")._pz(x["ub"][d]))for d in sorted(x["ubd"])]),c.execute("DELETE FROM run_memo WHERE k LIKE 'ub|%' AND k NOT IN (SELECT k FROM run_memo WHERE k LIKE 'ub|%' ORDER BY k DESC LIMIT 3)"),x["ubd"].clear())),True)and x["new"]and((a:=x["new"]),(e:={k for k,_s,f,_w,_b in a if f is not None}),x.__setitem__("new",[]),__import__("global_universe")._pec_w(x["c"],lambda c:(c.executemany("INSERT OR REPLACE INTO us_cik_meta VALUES (?,?,?,?)",[(k,s[0],s[1],json.dumps(f))for k,s,f,_w,_b in a if f is not None]),c.executemany("DELETE FROM us_pit_eval WHERE cik = ? AND (mtime_ns != ? OR fsize != ?)",sorted({(k,s[0],s[1])for k,s,_f,_w,_b in a})),c.executemany("DELETE FROM us_pit_eval WHERE cik = ?",[(k,)for k in sorted(e)]),[x["rows"].pop(r)for r in[r for r in x["rows"]if r[0]in e]],c.executemany("INSERT OR REPLACE INTO us_pit_eval VALUES (?,?,?,?,?,?)",[(k,w,x["e"],s[0],s[1],b)for k,s,_f,w,b in a]),c.executemany("DELETE FROM us_pit_eval WHERE cik = ? AND engine_sig = ? AND filed_wm NOT IN (SELECT filed_wm FROM us_pit_eval WHERE cik = ? AND engine_sig = ? ORDER BY filed_wm DESC LIMIT 4)",[(k,x["e"],k,x["e"])for k in sorted({r[0]for r in a})]),c.execute(__import__("global_universe")._PEC_PRUNE.format("us_pit_eval")))),x["meta"].update({k:(s[0],s[1],json.dumps(f))for k,s,f,_w,_b in a if f is not None}),x["rows"].update({(k,w):b for k,s,_f,w,b in a}))),None);by_ticker=lambda self:self.__dict__.get("_by_t")or self.__dict__.setdefault("_by_t",{str(r["t"]).upper():int(k)for k,r in _dattr(self,"records").items()if isinstance(r,dict)and r.get("t")and str(k).isdigit()});_fund_signals=lambda self,day_iso:(lambda pc:self._fund_signals_raw(day_iso)if not pc or(sg:=cp.try_call(lambda:self._fs_sig(pc,day_iso)))is None else __import__("global_universe").pec_memo(pc,f"fs|{day_iso}",sg,lambda:self._fund_signals_raw(day_iso),lambda v:{k:[tuple(r)for r in a]for k,a in v.items()}))(self.pec());_fs_sig=lambda self,pc,day_iso:((gu:=__import__("global_universe")),(a:=self._graph_for(day_iso).links),(g:=sorted({ln["upstream"]for ln in a})),(j:=self.by_ticker()),(b:=getattr(self,"global_pit",None)),(f:=gu._asof_cutoffs(day_iso)),(nu:=[u for u in g if "."in u]),(ph:=",".join("?"*len(nu))),(i:={r[0]:list(r[1:])for r in b.execute(f"SELECT symbol, COUNT(*), MAX(filed_date), MAX(observed_at_utc), TOTAL(value), TOTAL(COALESCE(tier, 99)), group_concat(DISTINCT ccy) FROM fundamentals_pit WHERE symbol IN ({ph}) AND +filed_date <= ? AND period_end <= ? AND observed_at_utc <= ? GROUP BY symbol",(*nu,f[0],f[0],f[1]))}if nu and b is not None else{}),(dd:=self.__dict__),(e:=any(n in dd and dd[n]is not dd.get("_nsl",{}).get(n)for n in("nonsec_symbols","nonsec_fetched"))),(d:=(["OVR",{u:[self.nonsec_for_market(gu.market_code_of(u)).get(u),self.nonsec_fetched_at(u)]for u in nu}]if e else["ST",cp.try_call(lambda:gu.nonsec_store_stat(self.root),None,OSError)])if nu else None),(h:=(lambda x:cp.try_call(lambda:[(s:=x.stat()).st_mtime_ns,s.st_size],None,OSError))),hashlib.sha256(json.dumps([pc["e"],day_iso,a,self._lead_links,d,[[u,(c:=j.get(u)),None if c is None else h(gu.path(self.pit_dir,c)),None if c is None else h(self.facts_dir/f"CIK{c:010d}.json"),i.get(u)]for u in g]],default=str).encode()).hexdigest())[-1]
 def _init_lead_graph(self,sig_doc):
  import serenity_archetypes as sa;f=cp.safe_read_json(self.root/"config"/"supply-chain-lead-graph-v1.json")or cp.safe_read_json(ROOT/"config"/"supply-chain-lead-graph-v1.json");e=sig_doc.get("links")or sig_doc.get("lead_links")or(f.get("links")if isinstance(f,dict)else(f if isinstance(f,list)else None))or self.cfg.get("lead_graph_links")or[];self._lead_links=[ln for ln in(e if isinstance(e,list)else())if isinstance(ln,dict)];self._lead_graph,self._lead_signals,self._lead_graphs=sa.SupplyChainLeadGraph(self._lead_links),{},{};b=cp.safe_read_json(self.root/"data"/"cache"/"fundamental_lead_signals_latest.json");a=b.get("payload",b)if isinstance(b,dict)else{}
  for d in(sig_doc.get("lead_signals"),sig_doc.get("fundamental_lead_signals"),a.get("lead_signals")if isinstance(a,dict)else None,a.get("fundamental_lead_signals")if isinstance(a,dict)else None):
   for k,g in(d.items()if isinstance(d,dict)else()):
    for r in(g if isinstance(g,list)else()):
     if isinstance(r,(list,tuple))and len(r)>=2 and cp.canonical_day(i:=str(r[0])[:10])and(j:=cp.finite_float(r[1]))is not None:
      self._lead_signals.setdefault(str(k).upper(),[]).append((i,float(j)))
  c=date.today().isoformat();h=self._graph_for(c).propagate(self._lead_signals,c)if self._lead_graph.links and self._lead_signals else{};self._lead_prop_cache,self.lead_confidences={},{k:float(v["lead_confidence"])for k,v in h.items()if cp.finite_float(v.get("lead_confidence"))is not None}
 def _graph_for(self,day_iso):import serenity_archetypes as sa;return self._lead_graphs[day_iso]if day_iso in self._lead_graphs else self._lead_graphs.setdefault(day_iso,sa.SupplyChainLeadGraph([ln for ln in self._lead_links if str(ln.get("verified_asof")or "")<=day_iso]))
 def lead_confidence_for(self,sym,asof=None,downstream_metrics=None):
  s=str(sym or "").upper();a=(asof.isoformat()if isinstance(asof,date)else str(asof or date.today().isoformat()))[:10]
  if not s or not cp.canonical_day(a):return None
  if a not in self._lead_prop_cache:
   g=self._graph_for(a);b={**self._lead_signals,**({k:[*self._lead_signals.get(k,()),*v]for k,v in self._fund_signals(a).items()}if g.links else{})};self._lead_prop_cache[a]=g.propagate(b,a)if g.links and b else{}
  c=self._lead_prop_cache[a].get(s);return cp.finite_float(c.get("lead_confidence"))if c is not None else None
 def lead_telemetry(self,day_iso):a=[ln for ln in getattr(self,"_lead_links",None)or()if str(ln.get("verified_asof")or "9")<=day_iso];c=sorted({str(ln.get("upstream")or "").upper()for ln in a if ln.get("metric_driver")=="capex"});d=self._fund_signals(day_iso)if a else{};b={k:max(v)[1]for k,v in d.items()if v};return{"asof":day_iso,"edges":len(a),"capex":{k:(1 if b[k]>0 else-1 if b[k]<0 else 0)for k in c if k in b},"capex_nodes":len(c)}if a else{}
 def _fund_signals_raw(self,day_iso):
  import global_universe as gu;t,x={},self.by_ticker();o=lambda y,p,g:max(-1.0,min(1.0,0.5*math.tanh(y/0.5)+(0.0 if p is None else 0.3*math.tanh((y-p)/0.15))+(0.0 if g is None else 0.2*math.tanh(g/0.05))));b={str(ln.get("upstream")or "").upper()for ln in self._lead_links if ln.get("metric_driver")=="capex"}
  for up in sorted({ln["upstream"]for ln in self._graph_for(day_iso).links}):
   c,d,h=[],date.fromisoformat(day_iso),[]
   if "."not in up and(w:=x.get(up))is not None and(k:=self.facts(w)):
    for _ in range(3 if up in b else 2):
     m=gu.facts_metrics_bundle(k,w,d)[0]
     if not m or m.get("revenue_yoy")is None or not cp.canonical_day(f:=str(m.get("filed")or "")[:10])or f>day_iso:break
     h.append((f,m));d=date.fromisoformat(f)-timedelta(days=1)
    cy=[(f,_ai(k,f,m.get("quarter_end")))for f,m in h]if up in b else[];c=[(f,o(y,cy[i+1][1]if i+1<len(cy)else None,None))for i,(f,y)in enumerate(cy[:2])if y is not None]if up in b else[(f,o(m["revenue_yoy"],m.get("revenue_yoy_prev"),m.get("gross_margin_change")))for f,m in h]
   elif "."in up:
    n=getattr(self,"global_pit",None);u,l=self.nonsec_for_market(gu.market_code_of(up)).get(up),self.nonsec_fetched_at(up)
    if s:=gu._pit_merge(gu.pit_series(n,day_iso,[up]).get(up)if n is not None else None,u,day_iso,l):
     q=[(e,v)for e,v in gu._pit_rows(s,"quarterlyTotalRevenue",day_iso)if v>0];gp,fd=gu._pit_rows(s,"quarterlyGrossProfit",day_iso),l or "9999";yo=lambda j:(q[j][1]/a-1.0)if j>=0 and(a:=gu._year_ago_val(q,q[j][0]))else None;r=[(j,f)for j in range(len(q))if(f:=min((date.fromisoformat(q[j][0])+timedelta(days=gu.NONSEC_LAG_DAYS["quarterly"])).isoformat(),fd))<=day_iso];c=[(f,o(y,yo(j-1),None if(g1:=dict(gp).get(q[j][0]))is None or(g0:=gu._year_ago_val(gp,q[j][0]))is None else g1/q[j][1]-g0/gu._year_ago_val(q,q[j][0])))for j,f in r[-2:]if(y:=yo(j))is not None]
   if c:t[up]=c
  return t
 _static_layers=lambda self:dict(cp.stat_memo(self.root/"config"/"bottleneck-layers-v3.json",_STAT_CACHE,8,lambda p:{str(c["symbol"]).upper():(a["id"],a["name_zh"])for a in b.get("layers",[])for c in a.get("capturers",[])}if isinstance(b:=cp.safe_read_json(p),dict)else{},{}));_rotation_subindustries=lambda self:dict(cp.stat_memo(self.root/"config"/"industry-rotation-v1.json",_STAT_CACHE,8,_g,{}))
 def pending_for(self,day):
  if day not in self._pending_cache:
   import bottleneck_top20_v3 as ca;a,b,c=self.root/"config"/"corporate-actions-v1.json",day.isoformat(),_dattr(self,"filings")
   try:self._pending_cache[day]={s:v for k,v in ca.pending_targets(ca.load_actions(a if a.is_file()else ACTIONS,today=day)).items()if not pending_released(c,s:=str(k).upper(),v,b)}
   except(ValueError,OSError,KeyError,TypeError):self._pending_cache[day]={"__CORPORATE_ACTIONS_CORRUPT__":True}
  return self._pending_cache[day]
 @staticmethod
 def _tw_rows(tw_dir):
  for c,a in((b:=[]),((("twse.json",".TW"),("tpex.json",".TWO"))))[-1]:
   for r in d if isinstance(d:=cp.safe_read_json(Path(tw_dir)/c,encoding="utf-8-sig"),list)else():b.append(e)if(e:=cp.try_do(lambda r=r:(lambda v:{"symbol":str(r["公司代號"]).strip()+a,"name":str(r["公司名稱"]).strip(),"sector":str(r.get("產業別","")),"ym":str(r["資料年月"]),"yoy":v[0],"ytd_yoy":v[1],"ytd_twd":v[2]*1000.0}if all(math.isfinite(x)for x in v)else None)(tuple(float(str(r[k]).replace(",",""))for k in("營業收入-去年同月增減(%)","累計營業收入-前期比較增減(%)","累計營業收入-當月累計營收"))),None,(KeyError,ValueError,TypeError)))else None
  return b
 def _memo(self,cache,key,loader):
  with(b:=getattr(self,"_cache_lock",None)or nullcontext()):
   if key in cache:return cache[key]
  a=loader()
  with b:return cache.setdefault(key,a)
 def split_events(self,sym,asof=None):
  if "_sp"not in self.__dict__:
   a=t11.cache_doc(self.root,"cache/universe_prices/latest.json").get("names");self._sp=a if isinstance(a,dict)else{}
  st,b=self._sp.get(str(sym).upper()),int(str(asof)[:10].replace("-",""))if asof else 1e9;return[[int(e[0]),float(e[1]),float(e[2])]for e in(st.get("sp")or()if isinstance(st,dict)else())if isinstance(e,list)and len(e)==3 and all(cp.pos_float(v)for v in e)and e[0]<=b]
 facts=lambda self,cik:((b:=f"{cik:010d}"),(a:=(lambda:((c:=__import__("global_universe")),({"cik":cik,"pit_version":d.get("v"),"facts":d["facts"]}if(d:=c.read(self.pit_dir,cik))and d.get("facts")else(e if isinstance(e:=cp.safe_read_json(self.facts_dir/f"CIK{b}.json"),dict)else None)))[-1])),self._memo(self._facts,b,a))[-1]
 def bulk_acq_facts(self,cik):
  a=f"{cik:010d}"
  def _load():
   c,e=[t for _,t in(ACQUIREE_TAG,*ACQ_SPEND_TAGS)],self.facts_dir/f"CIK{a}.json"
   with(getattr(self,"_cache_lock",None)or nullcontext()):b=self._facts.get(a)
   return None if(b and((b.get("facts")or{}).get("us-gaap")or{}).get(c[0]))else((d:=cp.try_do(lambda:(lambda blob:_ah(blob,c)if any(t.encode()in blob for t in c)else{})(e.read_bytes()),None,(OSError,ValueError,UnicodeError))),({"cik":cik,"facts":{"us-gaap":d}}if d else None))[-1]
  return self._memo(self._bulk_acq,a,_load)
 def bars(self,ticker):import build_price_shards as up;return self._memo(self._bars,str(ticker).upper(),lambda:(lambda o,b:up.SortedBars(sorted(({r[0]:r for r in o}|{r[0]:r for r in b}).values()))if getattr(o,"_sorted_ok",False)and getattr(b,"_sorted_ok",False)else max(b,o,key=len))(up.load_bars(self.bars_overlay,ticker)if self.bars_overlay else[],up.load_bars(self.bars_dir,ticker)))
 def bars_tail(self,ticker,n=30):import build_price_shards as up;return None if self.bars_overlay else r[0]if(t:=self._tails.get(a:=cp.bar_cache_name(ticker)[:-5].upper()if isinstance(ticker,str)and ticker and len(ticker)<=15 and set(ticker)<=up._TICKER_OK and not ticker.startswith(".")else ""))is not None and n==30 and(r:=cp.try_call(lambda:[__import__("global_universe")._pu(t)],None,__import__("global_universe")._PEC_ERR))else None if self.__dict__.get("_pcx")and f"{a}.JSON"not in self.bar_stats()else cp.try_call(lambda:_x(up.bars_file(self.bars_dir,ticker),n),None,(OSError,ValueError))
 trading_days=lambda self:[f"{d // 10000:04d}-{d // 100 % 100:02d}-{d % 100:02d}" for d in sorted({b[0]for a in("NVDA","MSFT","AAPL","AVGO","MU","PLTR")for b in(self.bars(a)or())if isinstance(b,(list,tuple))and b and isinstance(b[0],int)})]
def _macro_phases(root,ref_day=None):
 import global_universe as gu;e,a=ref_day or datetime.now(timezone.utc).date(),None
 for d in("cache/macro_industry/latest.json","v342-macro/industry_rotation_latest.json","cache/industry_rotation_latest.json"):
  c=gu.cache_doc(root,d);b=cp.parse_iso_day(str(c.get("as_of")or c.get("generated_at")or "")[:10])
  if b and 0<=(e-b).days<=30 and(a is None or b>a[0]):a=(b,c)
 if not a:return{}
 ph={str(t).upper():str(p)for t,p in(a[1].get("non_eligible_phases")or{}).items()if p};ph.update({str(r["ticker"]).upper():str(r["phase"])for r in a[1].get("company_ranking")or()if isinstance(r,dict)and r.get("ticker")and r.get("phase")});return ph
def _x(path,n):d=cp.within(Path(path).open("rb"),lambda fh:(fh.seek(max(0,fh.seek(0,2)-120*(n+2))),fh.read())[-1]);i=len(d);e=[i:=d.rfind(b"[",0,i)for _ in range(n)]if d else[0];c=None if(e and min(e)<=0)else cp.try_do(lambda:json.loads(b"["+d[i:]),None,(ValueError,UnicodeError));return c if isinstance(c,list)and all(type(b)is list and len(b)>=4 and type(b[0])is int for b in c)and all(a[0]<b[0]for a,b in zip(c,c[1:]))else None
is_halted_5d=lambda bars,day,*,max_bad_days=2:((gu:=__import__("global_universe")),gu.is_halted_5d(bars,day,max_bad_days=max_bad_days))[-1]
def liquidity(bars,day,cfg,fx_rate=1.0):
 if not _pos_finite(fx_rate):return{"px":None,"dv":None,"last":None,"price_ok":None,"dv_ok":None}
 import global_universe as gu;h,n=cfg["gates"],day.year*10000+day.month*100+day.day;w=int(h["liquidity_window"])
 if getattr(bars,"_sorted_ok",False):
  hi=gu._fast_bisect_bars(bars,n)
  if hi<w or w<=0:return{"px":None,"dv":None,"last":None,"price_ok":None,"dv_ok":None}
  d,a,c=bars[hi-w:hi],bars[hi-1],bars
 else:
  j=[b for b in bars if b[0]<=n];d=j[-w:]
  if len(d)<w or w<=0:return{"px":None,"dv":None,"last":None,"price_ok":None,"dv_ok":None}
  a,c=j[-1],j
 f=a[0];l=date(f//10000,f//100%100,f%100);e=gu.is_halted_5d(c,day,max_bad_days=int(h.get("halt_max_days_5d",cfg.get("halt_max_days_5d",2))));fx,m=float(fx_rate),sorted(b[2]*b[3]for b in d);g,i,k=a[1]*fx,(m[w>>1]if w&1 else 0.5*(m[(w>>1)-1]+m[w>>1]))*fx,(day.toordinal()-l.toordinal())<=10;return{"px":a[1],"px_usd":round(g,4),"dv":round(i,2),"last":l.isoformat(),"halted_5d":e,"price_ok":k and not e and g>=h["min_price_usd"],"dv_ok":k and not e and i>=h["min_median_dollar_volume_usd"]}
def _ac(inp,symbol,facts,px,day):
 import build_price_shards as t05,global_universe as t11;c,g=day.isoformat(),(_dattr(inp,"filings").get(symbol)or{}).get("atm")or{};p,q=g.get("p"),g.get("q");b=isinstance(p,(list,tuple))and len(p)>=4 and p[2]==1 and str(p[0])<=c;a=isinstance(q,(list,tuple))and len(q)>=3 and str(q[0])<=c
 if not b and not a:return{"cap_pct":None,"has_atm":False,"q_sales_pct":None,"has_q_sales":False}
 e=float(px)*float(d["shares"])/(_y(symbol)or 1)if px and px>0 and facts and(d:=t05.extract_sec_dei_shares(t11.pit_facts_for(facts,c,(("dei","EntityCommonStockSharesOutstanding"),))))and d.get("shares")else None;qv=q[2]if a else None;f=qv is not None and isinstance(qv,(int,float))and not isinstance(qv,bool)and math.isfinite(qv)and qv>=0;return{"cap_pct":(float(p[3])/e*100.0)if b and _pos_finite(p[3])and _pos_finite(e)else None,"has_atm":b or a,"q_sales_pct":(float(qv)/e*100.0)if f and _pos_finite(e)else None,"has_q_sales":a}
_PSC_FL=frozenset(("OPERATING_LEVERAGE_CONFIRMED","FCF_POSITIVE_CONFIRMED","PREPAYMENT_RPO_CONFIRMED"));_psc_ok=lambda m,fl=():(sy:=cp.finite_float(m.get("shares_yoy")))is not None and sy<0.45 and(ry:=cp.finite_float(m.get("revenue_yoy")))is not None and(1.0+ry)/(1.0+max(0.0,sy))-1.0>=0.35 and(bool(_PSC_FL&set(fl or m.get("flags")or()))or((gm:=cp.finite_float(m.get("gross_margin")))is not None and gm>=0.28 and(gmc:=cp.finite_float(m.get("gross_margin_change")))is not None and gmc>=0.0))
def _dil_psc_ok(facts,d_iso,amx,inp,sym):
 if not facts or not(qe:=amx.get("quarter_end")):return False
 sp=getattr(inp,"split_events",None);dsy=top.split_adjusted_shares(t11.pit_facts_for(facts,d_iso,(top.DILUTED_SHARES_TAG,*cp.SPLIT_TAGS)),qe,sp(sym,d_iso)if callable(sp)else())[0];return dsy is not None and 0.20<=dsy<0.45 and _psc_ok({**amx,"shares_yoy":max(cp.finite_float(amx.get("shares_yoy"))or 0.0,dsy)})
def equity_capture_severity(metrics,atm_pct,has_atm,limits,cfg,*,atm_q_sales_pct=None,b5_12m=0):
 c,sy,g=cfg["gates"],metrics.get("shares_yoy"),metrics.get("gross_margin_change");b,f,psc=float(c.get("atm_quarterly_sales_block_pct",25.0)),float(c.get("atm_quarterly_sales_overhang_pct",3.0)),_psc_ok(metrics)
 if(sy is not None and sy*100>=limits[c["dilution_pct_policy_key"]]and not psc)or(atm_pct is not None and atm_pct>=limits[c["atm_pct_policy_key"]])or(atm_q_sales_pct is not None and atm_q_sales_pct>=b):
  return "DESTROYED",["ATM_SALES_BLOCK"]if atm_q_sales_pct is not None and atm_q_sales_pct>=b else[]
 if(atm_pct is not None and atm_pct>=25.0 and(g or 0.0)<0)or(sy is not None and sy*100>=15.0 and atm_pct is not None and atm_pct>=15.0):
  return "STRUCTURAL_DISQUALIFIER",[]
 d,e,a=limits.get("dilution_overhang_pct",5.0),limits.get("atm_overhang_pct_of_market_cap",5.0),[]
 if(sy is not None and d<=sy*100<limits[c["dilution_pct_policy_key"]])or(sy is not None and sy*100>=limits[c["dilution_pct_policy_key"]]and psc)or(atm_pct is not None and e<=atm_pct<limits[c["atm_pct_policy_key"]]):
  a.append("EQUITY_CAPTURE_OVERHANG")
  if sy is not None and sy*100>=limits[c["dilution_pct_policy_key"]]and psc:a.append("PER_SHARE_COMPOUNDING_RELIEF")
 if atm_q_sales_pct is not None and f<=atm_q_sales_pct<b:
  if "EQUITY_CAPTURE_OVERHANG"not in a:a.append("EQUITY_CAPTURE_OVERHANG")
  a.append("ATM_SALES_OVERHANG")
 if b5_12m>=2 and(has_atm or(sy is not None and sy>=0.02)):
  if "EQUITY_CAPTURE_OVERHANG"not in a:a.append("EQUITY_CAPTURE_OVERHANG")
  a.append("SERIAL_ATM_OVERHANG")
 return("MATERIAL_OVERHANG",a)if a else("NONE",[])
_aj=lambda m,score,flags=None:"；".join([f"{c} {d.format(m[k] * 100)}" for k,c,d in _al if m.get(k)is not None]+[b for a,b in _WHY_FLAGS if a&set(flags or())])+f"（SEC v5 指標值 {score:.2f}）"
def cyclical_peak_phase(res,m,flags,phase):
 flags.extend([f for f in res.get("flags")or()if f in("CASHFLOW_FLOAT_ANOMALY","NON_OPERATING_INTEREST_WINDFALL")and f not in flags])
 if "NON_OPERATING_INTEREST_WINDFALL"in flags and "FCF_POSITIVE_CONFIRMED"in flags:flags.remove("FCF_POSITIVE_CONFIRMED")
 import serenity_archetypes as sa
 if res.get("archetype")=="ENERGY_COMMODITY_CYCLICAL"and "CYCLICAL_PEAK_TRAP"in sa.archetype_checks("ENERGY_COMMODITY_CYCLICAL",m)["blocks"]:
  flags.append("CYCLICAL_PEAK_TRAP");return phase or "CONSENSUS"
 return phase
def _g(p):
 if not isinstance(d:=cp.safe_read_json(p),dict):return{}
 c={}
 for a in d.get("industries")or():
  if not isinstance(a,dict)or not a.get("industry_id")or not a.get("name_zh"):continue
  b=(str(a["industry_id"]),str(a["name_zh"]))
  for s in(*(a.get("tickers")or()),*(a.get("global_peers")or())):
   if u:=str(s or "").strip().upper():c.setdefault(u,b)
  for s in a.get("tw_tickers")or():
   if u:=str(s or "").strip().upper():
    if "."in u:c.setdefault(u,b)
    else:c.setdefault(f"{u}.TW",b);c.setdefault(f"{u}.TWO",b)
 return c
_r=lambda mapped:"SUBINDUSTRY_MAPPED"if mapped else "FUNDAMENTAL_SCREENED"
def _am(inp,symbol,sic):
 b,a=str(symbol or "").upper(),str(sic).strip()if sic not in(None,"")else "";g=a[:2]if a else None
 if d:=_dattr(inp,"rotation_subindustries").get(b):return d[0],d[1],g
 if a and(c:=(inp.cfg.get("sic_specific_zh")or{}).get(a)):return None,f"{c}（SIC {a}）",g
 if st:=_dattr(inp,"static_layers").get(b):return st[0],st[1],g
 zh=(inp.cfg.get("sic_major_group_zh")or{}).get(g or "","其他細分產業");return None,f"{zh}（SIC {a}）"if a else zh,g
def gate_reason(metrics,pending,phase,liq,atm_pct,limits,cfg,quality=None,*,eq_severity=None,atm_q_sales_pct=None,actions_corrupt=False):a=cfg["gates"];b=((metrics["stale"],"STALE_FACTS"),(pending,"DEAL_PENDING_TARGET"),(actions_corrupt,"CORPORATE_ACTIONS_UNVERIFIED"),(bool(quality)and quality!="REVENUE_TTM_BELOW_MIN",quality),(metrics["shares_yoy"]is not None and metrics["shares_yoy"]*100>=limits[a["dilution_pct_policy_key"]]and not _psc_ok(metrics),"DILUTION_BLOCK"),(atm_pct is not None and atm_pct>=limits[a["atm_pct_policy_key"]],"ATM_BLOCK"),(atm_q_sales_pct is not None and atm_q_sales_pct>=float(a.get("atm_quarterly_sales_block_pct",25.0)),"ATM_SALES_BLOCK"),(eq_severity=="STRUCTURAL_DISQUALIFIER","STRUCTURAL_EQUITY_DISQUALIFIER"),(phase in a["phase_excluded"],"PHASE_BROKEN"),(liq["price_ok"]is None,"NO_PRICE_DATA"),(bool(liq.get("halted_5d")),"HALTED_5D"),(not liq["price_ok"],"PRICE_BELOW_MIN"),(quality=="REVENUE_TTM_BELOW_MIN",quality),(not liq["dv_ok"],"ILLIQUID"));return next((d for c,d in b if c),None)
_e=lambda facts:sorted({r["filed"]for a in((facts or{}).get("facts")or{}).values()for c in(a or{}).values()for b in(c.get("units")or{}).values()for r in(b or())if isinstance(r.get("filed"),str)})
def _v5_pre(facts,metrics,d_iso,rev_series):
 c=(metrics or{}).get("quarter_end");a=((rev_series or{}).get(c)or{}).get("unit");b=t11.pit_facts_for(facts,d_iso,(*QUALITY_TAGS,*CAPEX_FALLBACK_TAGS,*top.COST_TAGS,*EQ_TAGS,*(t for _,d in _CAP_TAGS for t in d),*top.SHARES_TAGS,top.DILUTED_SHARES_TAG,*_ae))if facts and c else None;return{}if b is None else{"pit":b,"pit_u":_m(b,a),"unit":a}
_ae=(("ifrs-full","WeightedAverageShares"),("ifrs-full","DilutedWeightedAverageShares"),("ifrs-full","NumberOfSharesIssued"))
def _h(gross_s,rev_s,cost_s):
 a=lambda e:bool((cr:=(cost_s or{}).get(e))and cp.pos_float(cr.get("val"))is not None);gp={e:r for e,r in(gross_s or{}).items()if not cp.is_synthetic_full_gm(r.get("val"),((rev_s or{}).get(e)or{}).get("val"),a(e))};return gp or{e:{**r,"val":rev_s[e]["val"]-r["val"]}for e,r in(cost_s or{}).items()if rev_s and e in rev_s and cp.pos_float(r.get("val"))is not None}
def _annual_gp(pit_u,end):
 def fy(tags):
  for t,g in tags:
   h={}
   for r in _j(pit_u,t,g):
    if r.get("start")and 350<=_days(r)<=385 and 0<=cp._day_ord(end)-cp._day_ord(r["end"])<=120 and(v:=cp.finite_float(r.get("val")))is not None:
     h.setdefault(r["end"],[]).append((str(r.get("filed")or ""),float(v)))
   if h and(j:={e:i[0]for e,vs in h.items()if len(i:=list({v for f,v in vs if f==max(x[0]for x in vs)}))==1}):
    return j
  return{}
 c,d,a=fy(top.GROSS_TAGS),fy(top.REVENUE_TAGS),fy(top.COST_TAGS);gp={e:v for e,v in c.items()if not cp.is_synthetic_full_gm(v,d.get(e),cp.pos_float(a.get(e))is not None)}
 if gp:return gp[max(gp)]
 b=[e for e in a if e in d and cp.pos_float(a.get(e))is not None];return d[max(b)]-a[max(b)]if b else None
def _v5_extra_metrics(facts,metrics,d_iso,rev_series,_pre_out=None):
 if not facts or not(a:=metrics.get("quarter_end")):return{}
 rev_series,u=rev_series or{},{}if _pre_out is None else _pre_out;ru=(rev_series.get(a)or{}).get("unit")or u.get("unit")
 if u.get("pit_u")is None or u.get("unit")!=ru:u.clear();u.update(_v5_pre(facts,metrics,d_iso,rev_series or{a:{"unit":ru}}))
 if(q:=u.get("pit_u"))is None:return{}
 h=lambda pk,tags,inst=False,recent=True:_at(u,q,a,pk,tags,inst,recent);s=rev_series.get(a);i=top._near(rev_series,a,364);ak=h("oi_s",OI_TAGS);ab=ak.get(a);ac=top._near(ak,a,364);an=h("ni_s",NI_TAGS);am=h("cfo_s",CFO_TAGS,recent=False);aa=h("cap_s",CAPEX_TAGS,recent=False);d=_fresh_ttm(am,a);o=_fresh_ttm(aa,a);g=_fresh_ttm(ak,a);c=metrics.get("revenue_ttm");ag=_fresh_ttm(h("pq_da",DA_TAGS,recent=False),a);l=_fresh_ttm(h("pq_sbc",SBC_TAGS,recent=False),a);x=_fresh_ttm(_at(u if "pq_ie"in u else{},q,a,"pq_ie",IE_TAGS,False,True),a);ah=h("cash_i",CASH_TAGS,True);at=h("ar_i",AR_TAGS,True);au=h("inv_i",INV_TAGS,True);j=h("pq_ta",TA_TAGS,True);al=h("pq_gw",GW_TAGS,True);ad=lambda rows:(t-t/(1.0+y))if(t:=_a(rows,a))is not None and(y:=_c(rows,a))is not None and y>-1.0 else None;r=_h(h("pq_gp",top.GROSS_TAGS,recent=False),rev_series,h("pq_cost",top.COST_TAGS,recent=False));eq=_a(h("pq_eq",EQ_TAGS,True),a);m=_fresh_ttm(an,a);ap=_a(ah,a);aj=_a(h("pq_std",STD_TAGS,True),a);ao=cp.ltd_resolve(_a(h("pq_ltd",LTD_TAGS,True),a),_a(h("pq_ltdt",LTD_TOTAL_TAGS,True),a),aj);aw=(aj or 0.0)+(ao or 0.0);n=_a(j,a);ai=top._near(rev_series,i["end"],364)if i else None;w=_a(j,i["end"])if i else None;ic=None if eq is None else aw+eq-(ap or 0.0);aq=_ttm(aa,(top._near(aa,a,364)or{}).get("end")or "");z=None if g is None or ag is None else g+abs(ag);ae=_fresh_ttm(h("pq_fl",cp.FL_TAGS,recent=False),a);af=max(0.0,abs(ae)-0.05*c)if(ae is not None and c and c>0)else 0.0;f=(abs(o or 0.0)+af)if(o is not None or af>0)else None;return{"gross_profit":(r.get(a)or{}).get("val"),"gross_profit_prior":(top._near(r,a,364)or{}).get("val"),"gm_history":[r[e]["val"]/rv for e in sorted(r)if e<a and(rv:=(rev_series.get(e)or{}).get("val")or 0)>0][-20:],"sbc_ttm":l,"interest_expense":x,"interest_coverage":None if g is None or not x else max(g,g if z is None else z,g if d is None else d)/abs(x),"ebitda_ttm":z,"short_term_debt":aj,"long_term_debt":ao,"short_term_investments":_a(h("pq_sti",STI_TAGS,True),a)if _a(_j(q,*CASH_TAGS[0]),a)is not None else None,"amortization_ttm":_fresh_ttm(h("pq_am",AMORT_TAGS,recent=False),a),"capex_yoy":abs(o)/abs(aq)-1.0 if o is not None and aq else None,"disclosure_regime":"US_SEC","revenue":s["val"]if s else None,"revenue_prior":i["val"]if i else None,"revenue_ttm_prior":_ttm(rev_series,i["end"])if i else None,"revenue_ttm_2y_ago":_ttm(rev_series,ai["end"])if ai else None,"ebit":ab["val"]if ab else None,"ebit_prior":ac["val"]if ac else None,"ebit_ttm":g,**_sloan_basis(h,a,m if(p:=m is not None and d is not None)else(an.get(a)or{}).get("val"),d if p else(am.get(a)or{}).get("val"),p),"ni_basis":"TTM"if p else "1Q","dso_days":365.0*ar/(4.0*s["val"])if s and cp.pos_float(s.get("val"))and(ar:=_a(at,a))is not None and ar>=0 else None,"ni_ttm":m,"cfo_ttm":d,"cash":ap,"cash_prior":_a(ah,i["end"])if i else None,"total_assets":n,"total_assets_avg":0.5*(n+w)if n and w and n>0 and w>0 else n,"assets_yoy":_c(j,a),"goodwill_delta":ad(al),"intangibles_ex_gw_delta":ad(h("pq_ixg",INTANG_TAGS,True)),"invested_capital":ic,**{k:abs(cv)if(cv:=_fresh_ttm(h(f"pq_{k}",av,recent=False),a))is not None else None for k,av in _CAP_TAGS},"fcf_ttm":None if d is None or f is None else d-f,"owner_fcf_ttm":None if None in(d,f,l)else d-f-abs(l),"gp_run":gr if(gr:=min(4.0*gq,2.0*gt)if(gq:=(r.get(a)or{}).get("val"))is not None and(gt:=_fresh_ttm(r,a))is not None else _fresh_ttm(r,a))is not None else _annual_gp(q,a),"shares_eff":max((b[e][-1]["val"]for t in(*top.SHARES_TAGS,top.DILUTED_SHARES_TAG,*_ae)if(b:=top._by_end(u.get("pit")or{},t))and abs(cp._day_ord(e:=max(b))-cp._day_ord(a))<=400),default=None),"ar_yoy":_c(at,a),"inventory_yoy":_c(au,a),"capex_to_revenue":f/c if f is not None and c and c>0 else None,"fcf_margin":(d-f)/c if d is not None and f is not None and c and c>0 else None,"sbc_to_revenue":l/c if l is not None and c and c>0 else None,**_prepay(q,a,d_iso,c,metrics),**{k:v for k,v in(("roic",g*0.79/ic if g is not None and ic is not None and ic>0 else None),("cfo_to_ni",d/m if d is not None and m and m>0 else None))if metrics.get(k)is None}}
_DEI_TAG,_wm_of=(("dei","EntityCommonStockSharesOutstanding"),),(lambda filed,d_iso:filed[i-1]if(i:=__import__("bisect").bisect_right(filed,d_iso))else "");_aa=lambda pcx,cik:cp.try_call(lambda:(f if isinstance(f:=json.loads(mt[2]),list)else f["f"]if f["cf"]==pcx["cf"].get(cik)else None)if(st:=pcx["st"].get(cik))is not None and(mt:=pcx["meta"].get(cik))is not None and(mt[0],mt[1])==st else None,None,(ValueError,TypeError,KeyError));_an=lambda pcx,cik,d_isos:(f:=_aa(pcx,cik))is not None and all((cik,_wm_of(f,d))in pcx["rows"]for d in d_isos);_au=lambda rec,text,layer,unit,fx_rates,k8,frec,d,cfg,end,pit_conn=None,pfiled=None,pform=None:json.dumps([rec.get("s"),text,bool(layer),None if unit is None or unit=="USD"else[cp.pos_float((fx_rates or{}).get(unit)),*([__import__("global_universe").spot_fx_usd(pit_conn,unit,end,fallback=fx_rates)[0],__import__("global_universe").spot_fx_usd(pit_conn,unit,date.fromordinal(cp._day_ord(end)-365).isoformat(),fallback=fx_rates)[0]]if pit_conn is not None and end else[])],check_filing_killers(k8,frec,d,cfg,periodic_filed=pfiled,quarter_end=end,periodic_form=pform),cp.try_call(lambda:has_item_2_01(k8,end,d,cfg["quality"]),"ERR")if end else None,bool(k8)],default=str);_ap=lambda blob,d_ord,d_iso,qs_fn,need5,cf_fn:((gu:=__import__("global_universe")),(p:=gu._pu(blob)),(m:=p["m"]),((None,None,None,[],{},None)if m is None else((a:={**m,"asof":d_iso,"stale":(d_ord-cp._day_ord(m["quarter_end"]))>m.get("fresh_days",gu.FRESH_QUARTER_DAYS)}),(q:=p["q"]),(None if(q[0]!=qs_fn(p["u"],m["quarter_end"],m.get("filed"),m.get("form"))or(q[3]and(q[4]!=d_iso or q[5]!=cf_fn()))or(need5(a,q[1])and "v5"not in p))else(a,q[1],q[2],[p["v5"]]if "v5"in p else[],{"unit":p["u"],**({"fp":q[6]}if len(q)>6 else{})},{"cik":p["c"],"pit_version":p["pv"],"facts":p["dei"]})))[-1]))[-1];_ad=lambda inp,t:(inp.bar_stats().get(cp.bar_cache_name(t).upper())or[None,None])[:2];_v=lambda pcx,d_iso:pcx["ub"][d_iso]if d_iso in pcx["ub"]else pcx["ub"].setdefault(d_iso,cp.try_call(lambda:(lambda r:__import__("global_universe")._pu(r[1])if r and r[0]==pcx["e"]else{})(pcx["c"].execute("SELECT sig, payload FROM run_memo WHERE k = ?",(f"ub|{d_iso}",)).fetchone()),{}));_aq=lambda pcx,inp,t,d_iso:e if(e:=_v(pcx,d_iso).get(str(t).upper()))and e[0]==_ad(inp,t)else None;_ar=lambda pcx,inp,t,d_iso,liq,ac,nb:(_v(pcx,d_iso).__setitem__(str(t).upper(),[_ad(inp,t),liq,ac,nb]),pcx["ubd"].add(d_iso));_ak=lambda pcx,cik,pst,filed_c,d_iso,facts,metrics,unit,q,v5_box:None if not(facts is None or isinstance(facts,dict))else((gu:=__import__("global_universe")),(mv:=None if filed_c is not None else _e(facts)if facts and "pit_version"in facts else{"cf":pcx["cf"].get(cik),"f":_e(facts)if facts else[]}),(a:=filed_c if filed_c is not None else mv if isinstance(mv,list)else mv["f"]),(p:={"m":None}if metrics is None else{"m":metrics,"u":unit,"c":facts.get("cik"),"pv":facts.get("pit_version"),"dei":gu.pit_facts_for(facts,d_iso,_DEI_TAG)["facts"],"q":q,**({"v5":v5_box[0]}if v5_box else{})}),(b:=cp.try_call(lambda:gu._pz(p),None,(TypeError,ValueError)))is not None and gu._pu(b)==p and pcx["new"].append((cik,pst,mv,_wm_of(a,d_iso),b)))[-1]
def _deflate_sec_fx(metrics,rev_series,unit,day,pit_conn,fx_rates):
 if not metrics or not unit or str(unit).upper()=="USD"or pit_conn is None:
  return metrics,False
 import global_universe as gu
 if not isinstance(pit_conn,gu.sqlite3.Connection)or not(h:=metrics.get("quarter_end")):
  return metrics,False
 f=day.isoformat();fb=gu.spot_fx_usd(pit_conn,unit,f,fallback=fx_rates)[0];b=lambda e_ord:gu._flow_fx(pit_conn,unit,e_ord,day,f,fb,fx_rates)[0];c=cp._day_ord(h);a=365 if metrics.get("basis_period")=="FPI_ANNUAL"else 91;pr=_near(rev_series or{},h,a);d=cp._day_ord(pr["end"])if pr and pr.get("end")else(c-a);y0,g=metrics.get("revenue_yoy"),metrics.get("revenue_yoy_prev");y1=gu.deflate_fx_growth(y0,c,365,b);e=gu.deflate_fx_growth(g,d,365,b)
 if y1==y0 and e==g:
  return metrics,False
 cs=round(top.capture_score({"revenue_yoy":y1,"revenue_yoy_prev":e,"gross_margin_change":metrics.get("gross_margin_change"),"rpo_yoy":metrics.get("rpo_yoy")})[0],4)if y1 is not None else 0.0;return{**metrics,"revenue_yoy":y1,"revenue_yoy_prev":e,"revenue_acceleration":(None if y1 is None or e is None else y1-e),"capture_score":cs},True
def _u(pcx):
 if not pcx or pcx.get("loaded"):return
 c,st,a=pcx["c"],pcx["st"],pcx["e"];pcx["meta"]={k:(m,z,f)for k,m,z,f in c.execute("SELECT cik, mtime_ns, fsize, filed_json FROM us_cik_meta")};pcx["rows"]={(k,w):b for k,w,m,z,b in c.execute("SELECT cik, filed_wm, mtime_ns, fsize, payload FROM us_pit_eval WHERE engine_sig = ?",(a,))if st.get(k)==(m,z)};pcx["loaded"]=True
def _us_day_base_sig(inp,pcx,ids,valid,keep,filings_map,fx_rates,lead_map,pit_st):
 import global_universe as gu;a=getattr(inp,"__dict__",{});g=any(n in a and a[n]is not a.get("_nsl",{}).get(n)for n in("nonsec_symbols","nonsec_fetched"));j=["OVR",a.get("nonsec_symbols"),a.get("nonsec_fetched")]if g else[cp.try_call(lambda p=p:[(s:=p.stat()).st_mtime_ns,s.st_size],None,OSError)for p in(inp.root/"data/cache/nonsec_fundamentals/latest.json",inp.root/"data/cache/nonsec_fundamentals/shards/US.json")];t,m=_dattr(inp,"global_identity"),_dattr(inp,"price_currencies");h=next((["F",k]for k,v in gu._ROSTER_FILE_CACHE.items()if v[0]is t),None)or["D",t];f=cp.try_call(lambda:hashlib.blake2b(marshal.dumps(m,4)).hexdigest(),None,(ValueError,TypeError))or m;q=inp.bar_stats();c=a["_us_bst"]if q is a.get("_bst")and "_us_bst"in a else hashlib.blake2b(marshal.dumps(sorted((k,int(v[0]),int(v[1]))for k,v in q.items()),4)).hexdigest()
 if q is a.get("_bst"):a["_us_bst"]=c
 l,o=pcx["st"],pcx["cf"];b=cp.try_call(lambda:hashlib.blake2b(marshal.dumps([(ik:=int(k)if type(k)is int or str(k).isdigit()else str(k),l.get(ik),tuple(n)if(n:=o.get(ik))else None,r)for k,r in valid],4)).hexdigest(),None,(ValueError,TypeError));e=cp.try_call(lambda:hashlib.blake2b(marshal.dumps({s:fm for _,r in valid if(fm:=filings_map.get(s:=str(r["t"]).upper()))is not None},4)).hexdigest(),None,(ValueError,TypeError))if b is not None else None;i=[b,e]if e is not None else[(int(k)if str(k).isdigit()else k,l.get(int(k))if str(k).isdigit()else None,o.get(int(k))if str(k).isdigit()else None,r,filings_map.get(str(r["t"]).upper()))for k,r in valid];d=cp.try_call(lambda:hashlib.blake2b(marshal.dumps([fx_rates,_dattr(inp,"nonus_bases_full"),_dattr(inp,"phases"),_dattr(inp,"rotation_subindustries"),_dattr(inp,"static_layers"),lead_map],4)).hexdigest(),None,(ValueError,TypeError));return hashlib.sha256(json.dumps([pcx["e"],len(ids),hashlib.blake2b(marshal.dumps(list(ids),4)).hexdigest(),sorted(keep),bool(filings_map),i,c,pit_st,j,h,f,d if d is not None else[fx_rates,_dattr(inp,"nonus_bases_full"),_dattr(inp,"phases"),_dattr(inp,"rotation_subindustries"),_dattr(inp,"static_layers"),lead_map],sorted(getattr(inp,"leads",())or()),getattr(inp,"_lead_links",None),getattr(inp,"_lead_signals",None)],sort_keys=True,default=str).encode()).hexdigest()
def evaluate_us(inp,ids,days,pinned=()):
 from bisect import bisect_right;from concurrent.futures import ThreadPoolExecutor;import global_universe as gu,global_universe as t11;aj,bv,ak=inp.cfg,{d:{}for d in days},[(k,ag)for k in ids if isinstance(ag:=inp.records.get(k),dict)and ag.get("t")];ct=inp.pending_for if callable(getattr(inp,"pending_for",None))else(lambda _d:getattr(inp,"pending",{}));cw=timedelta(days=int(aj["gates"].get("killer_window_days",365)));bg={str(s).upper()for s in pinned};a2=[(d,d.toordinal(),d.isoformat(),int(d.strftime("%Y%m%d")),(d-cw).isoformat(),ct(d))for d in days];ad,ac,be,bp,a6=_dattr(inp,"fx_rates",None)or None,_dattr(inp,"filings"),_dattr(inp,"lead_confidences"),getattr(inp,"lead_confidence_for",None),getattr(inp,"_filed_cache",None);aa,g=(inp.us_cache()if callable(getattr(inp,"us_cache",None))else None),getattr(inp,"global_pit",None);g=g if isinstance(g,gu.sqlite3.Connection)else None;b3=None if g is None else gu._db_stat(g);bs=(check,_v5_extra_metrics,gate_reason,equity_capture_severity)==_z and(gu.score_v5,gu.build_serenity_audit,gu.facts_metrics_bundle,gu.fpi_overlay)==gu._ORIG_US_GU_HOOKS;ab,h={},[]
 if aa is not None and not getattr(inp,"bars_overlay",None)and bs and(g is None or b3 is not None):
  bh=cp.try_call(lambda:_us_day_base_sig(inp,aa,ids,ak,bg,ac,ad,be,b3))
  if bh is not None:
   bx=bool(getattr(inp,"_lead_links",None))
   for x in a2:
    fs=cp.try_call(lambda d_i=x[2]:inp._fs_sig(inp.pec(),d_i))if bx and callable(getattr(inp,"_fs_sig",None))else None;cg=hashlib.sha256(json.dumps([bh,x[2],x[5],fs],sort_keys=True,default=str).encode()).hexdigest();ab[x[0]]=cg;cm=cp.try_call(lambda d_i=x[2]:aa["c"].execute("SELECT sig, payload FROM run_memo WHERE k = ?",(f"us_day|{d_i}",)).fetchone(),None,gu.sqlite3.Error)
    if cm and cm[0]==cg and(cn:=cp.try_call(lambda:[gu._day_pu(f"us_day|{x[2]}",cg,cm[1])],None,gu._PEC_ERR)):
     bv[x[0]]=cn[0]
    else:
     h.append(x)
   if not h:
    return bv
  else:
   h=a2
 else:
  h=a2
 _u(aa);ap=[x[0]for x in h];p=len(h)>1;bm,az,bt,rc=getattr(inp,"bars_tail",None),{},{},aj.get("discovery_radar")or{};b8={str(r["t"]).upper():r["t"]for _,r in ak};au=lambda s,cut:tb if len(tb:=gu._LiteBars(b for b in((bt[s]if s in bt else bt.setdefault(s,bm(b8[s])if callable(bm)else None))or())if b[0]<=cut))>=int(aj["gates"]["liquidity_window"])and not setattr(tb,"n_total",None)else None;ca=0.5*min(float(aj["gates"]["min_median_dollar_volume_usd"]),float(rc.get("min_adv_usd",1e30))if rc.get("enabled")else 1e30);a8={};c1=lambda s,x:a8[(s,x[0])]if(s,x[0])in a8 else a8.setdefault((s,x[0]),m[1]if aa and(m:=_v(aa,x[2]).get("~"+s))and m[0]==_ad(inp,b8[s])else((lv:=(None if(tb:=au(s,x[3]))is None else liquidity(tb,x[0],aj))),aa and(_v(aa,x[2]).__setitem__("~"+s,[_ad(inp,b8[s]),lv]),aa["ubd"].add(x[2])),lv)[-1])
 def _pre(it):
  s=str(it[1]["t"]).upper()
  if s not in bg and(lq:={x[0]:lv for x in h if(lv:=c1(s,x))is not None and lv["dv"]is not None and lv["dv"]<ca}):
   az[s]=lq
 if len(ak)>20 and hasattr(inp,"facts_dir"):
  with ThreadPoolExecutor(max_workers=min(8,os.cpu_count()or 4))as ex:
   [_pre(it)for it in ak]if aa else list(ex.map(_pre,ak));cu=[it for it in ak if len(cv:=(az.get(str(it[1]["t"]).upper())or{}))<len(ap)and not(aa and _an(aa,int(it[0]),[x[2]for x in h if x[0]not in cv]))];list(ex.map(lambda it:inp.facts(int(it[0])),cu))
 else:
  [_pre(it)for it in ak]
 for nq,(ch,ag)in enumerate(ak,1):
  if aa and nq%gu._CK==0:inp.us_flush()
  e,t=int(ch),str(ag["t"]).upper();bc,an,co=_am(inp,t,ag.get("s"));s61=bool(bc and str(ag.get("s")or "").strip()=="6199");esic,atxt=(None,f"{an} data center")if s61 else(ag.get("s"),an);b1,lq=gu.archetype_of(t,atxt,None,esic),az.get(t)or{};c0={"symbol":t,"cik":e,"name":ag.get("n")or "","market":"US","sic":ag.get("s"),"sic_group":co,"layer":bc,"layer_evidence":_r(bool(bc or(ag.get("s")and str(ag.get("s")).strip()in(aj.get("sic_specific_zh")or{})))),"industry":an,"score":0.0,"basis":"NO_REVENUE_BASIS","eligible":False,"exit_reason":None,"flags":[],"equity_capture":"NONE","phase":inp.phases.get(t),"yoy":None,"quarter":None,"ready":True,"wait_reason":None,"why_zh":"","lead":t in inp.leads,"archetype":b1}
  if len(lq)==len(ap):
   for d in ap:bv[d][t]={**c0,"flags":[],"exit_reason":"ILLIQUID","liquidity":lq[d]}
   continue
  cx,b7,ay,al={},{},{},{};a0=lambda c=e,b=cx:b["f"]if "f"in b else b.setdefault("f",(lambda r:r if isinstance(r,dict)else None)(inp.facts(c)));ce=aa["st"].get(e)if aa else None;ah=_aa(aa,e)if ce is not None else None;by=lambda r=ag,bb=b7:bb["b"]if "b"in bb else bb.setdefault("b",inp.bars(r["t"]));bq=(ah if ah is not None else((a6[e]if e in a6 else a6.setdefault(e,_e(a0())))if a6 is not None else _e(a0()))if a0()else[])if p else[];ax=ac.get(t)if isinstance(ac.get(t),dict)else None;am,cf,at=(ax or{}).get("k8"),(ax or{}).get("kl"),((ax or{}).get("atm")or{}).get("tx");br=(lambda c=e:inp.bulk_acq_facts(c))if hasattr(inp,"bulk_acq_facts")else(lambda c=e:inp.bulk_facts(c));b9=f"{an} {ag.get('n') or ''} {' '.join(ag.get('fk') or ())}"
  for d,bk,i,b0,av,ba in h:
   if d in lq:bv[d][t]={**c0,"flags":[],"exit_reason":"ILLIQUID","liquidity":lq[d]};continue
   wm=bisect_right(bq,i)if p else-1;ck=_wm_of(ah,i)if ah is not None else None;bw=cp.try_call(lambda:_ap(ci,bk,i,(lambda unit,end,pf=None,fm=None:_au(ag,b9,bc,unit,ad,am,ax,d,aj,end,g,pf,fm)),(lambda m,q:t in bg or(not m["stale"]and q in RADAR_EXITS)),(lambda:aa["cf"].get(e))),None,(ValueError,TypeError,KeyError,IndexError,cp.zlib.error))if ck is not None and(ci:=aa["rows"].get((e,ck)))is not None else None;ai,j,aw=[],None,False
   if bw is not None:a,n,w,ae,o,y=bw
   elif p and wm in ay:
    y,(ao,ae,j,o,aw)=a0(),ay[wm];a={**ao,"stale":(bk-cp._day_ord(ao["quarter_end"]))>ao.get("fresh_days",t11.FRESH_QUARTER_DAYS)}if ao is not None else None
   else:
    y=a0();a,j=_as(t11.facts_metrics_bundle(y,e,d),y,i,inp,t)if y else(None,{});o,ae=_v5_pre(y,a,i,j),[];a,aw=_deflate_sec_fx(a,j,o.get("unit"),d,g,ad);ay.update({wm:(a,ae,j,o,aw)}if p else{})
   bv[d][t]=c={**c0,"flags":[]}
   if a is None:
    c["exit_reason"]="NO_REVENUE_BASIS"
    if bw is None and ce is not None:_ak(aa,e,ce,ah,i,y,None,None,None,None)
   else:
    cd=(wm,tuple((str(r[0]),str(r[1]))for r in(am or[])if av<=str(r[0])<=i),tuple((str(r[0]),str(r[1]))for r in(cf or[])if av<=str(r[1])<=i),(str(at[0]),tuple(at[2]))if isinstance(at,list)and len(at)>=3 and av<=str(at[0])<=i else())if p else()
    if bw is None and p and cd in al:n,w,ai=al[cd]
    elif bw is None:
     n,w=check(y,a,am,d,aj,(lambda:(ai.append(1),br())[-1]),rev_series=j,fx_rates=ad,filing_rec=ax,sic=ag.get("s"),has_verified_layer=bool(bc),pre=o,text=b9,pit_conn=g,_fx_deflated=True)
     if aw and "FX_DEVALUATION_DEFLATED"not in w:w=[*w,"FX_DEVALUATION_DEFLATED"]
     al.update({cd:(n,w,ai)}if p else{})
    a3=1.0 if(u:=o.get("unit"))in(None,"USD")else gu.spot_fx_usd(g,u,i,fallback=ad)[0];a4=bool(o["fp"])if "fp"in o else(a.get("basis_period")=="FPI_ANNUAL"or bool(y and(cy:=[(f,fm)for f,fm in t11.filing_index(y)if f<=i])and t11._filer(cy)=="FPI"));a9,cl=a,(n,w);a,n,w=_fpi_fuse(inp,t,a,d,n,w,am,ax,aj,is_fpi=a4,u_fx=a3,unit=u);a5="FPI_QUARTERLY_OVERLAY"in w;a={**a,"stale":(bk-cp._day_ord(a["quarter_end"]))>t11.FRESH_QUARTER_DAYS}if a5 else a;bf=(_aq(aa,inp,ag["t"],i)if aa else None)if(z:=(t in bg or(n in RADAR_EXITS and not a["stale"])or(a8[(t,d)]if(t,d)in a8 else au(t,b0))is None))else None;bi=(None if bf else by())if z else None;b5=bf[1]if bf else liquidity(bi,d,aj)if z else a8[(t,d)]if(t,d)in a8 else liquidity(au(t,b0),d,aj);b2=(bf[2],bf[3])if bf else(gu.acute_drawdown_break(bi,b0),getattr(bi,"n_total",0)is not None and(gu._fast_bisect_bars(bi,b0)if getattr(bi,"_sorted_ok",False)else sum(1 for b in bi if b[0]<=b0))<aj["cold_start"]["min_bars"])if z else None;_ar(aa,inp,ag["t"],i,b5,*b2)if(z and aa and not bf)else None;c["liquidity"]=b5;a1=_ac(inp,t,y,b5["px"],d);cr,bd,ar=a1["cap_pct"],a1["has_atm"],a1["q_sales_pct"];c["atm_cap_pct"]=cr;bn=t in bg or(not a["stale"]and n in RADAR_EXITS);(ae.append(_v5_extra_metrics(y,a9,i,j,o))if bn and not ae and bw is None else None);af=(ae[0]if ae else _v5_extra_metrics(ff:=a0(),a9,i,t11.facts_metrics_bundle(ff,e,d)[1]if ff else{},dict(o)))if bn else{};amx={**a,"flags":w};a7,b6=equity_capture_severity(amx,cr,bd,inp.limits,aj,atm_q_sales_pct=ar,b5_12m=sum(1 for fd in(((ax or{}).get("atm")or{}).get("b5")or())if isinstance(fd,str)and av<=fd<=i));c["phase"]=None if c["phase"]=="BROKEN"and a7 not in("DESTROYED","STRUCTURAL_DISQUALIFIER")and _dil_psc_ok(a0(),i,amx,inp,t)else c["phase"];c4=_c4(af,b5["px"],a3,a9 if a4 else a,t,is_fpi=a4);l=[*w,*b6,*(a.get("shares_flags")or()),*c4.pop("flags",()),*["SLOAN_CONTINUING_OPS_BASIS"]*bool(af.get("sloan_cont_ops"))]+(["ATM_CAPACITY_UNKNOWN"]if bd and cr is None and ar is None else[]);reason = gate_reason(amx,t in ba,c["phase"],b5,cr,inp.limits,aj,n,eq_severity=a7,atm_q_sales_pct=ar,actions_corrupt=bool(isinstance(ba,dict)and ba.get("__CORPORATE_ACTIONS_CORRUPT__")));bj=bk-cp._day_ord(a["quarter_end"]);bz=1.0 if bj<=180 else max(0.25,1.0-(bj-180)/365.0);b4=(not a["stale"])and(n in RADAR_EXITS)and(a7 not in("DESTROYED","STRUCTURAL_DISQUALIFIER"))and(c["phase"]not in aj["gates"]["phase_excluded"])and(not b5.get("halted_5d"));bu=cp.pos_float(a.get("revenue_ttm_usd"))or(None if(cz:=cp.finite_float(a.get("revenue_ttm")))is None or not a3 else cz*a3);cs=({k:v*a3 if type(v)in(int,float)and not re.search("yoy|margin|coverage|roic|_days|_to_|shares_",k)else v for k,v in af.items()}if a3 else{})if a5 else af;bl={**a,**cs,**c4,**({**a,**({"revenue_ttm":bu}if bu else{})}if a5 else{}),"flags":l,"has_atm":bd,"equity_capture":a7};aq=bp(t,d,bl)if callable(bp)else cp.finite_float(be.get(t));cb,cq,cc=t11.score_v5(bl,sic=esic,text=atxt,symbol=t,lead_confidence=aq,freshness=bz,tier1_eligible=b4);c["phase"]=cyclical_peak_phase(cc,bl,l,c["phase"]);c["archetype"]=None if cc.get("archetype_basis")=="DEFAULT"else(cc.get("archetype")or c.get("archetype"));l=list(dict.fromkeys([*l,*gu.erosion_flags(bl,l,aj["quality"])]));sy,gm=cp.finite_float(a.get("shares_yoy")),cp.finite_float(a.get("gross_margin"));c.update(flags=l,equity_capture=a7,score=cb,basis=cq,yoy=a["revenue_yoy"],quarter=a["quarter_end"],shares_yoy=None if sy is None else round(sy,4),lead_confidence=None if aq is None else round(aq,4),gross_margin=None if gm is None else round(gm,4),why_zh=_aj(a,cb,l),eligible=reason is None,exit_reason=reason,**({k:xv for k in _af if(xv:=bl.get(k))is not None}if a5 else{k:xv*a3 for k in _af if(xv:=af.get(k))is not None}if a3 else{}));gu.finish_row(c,a,l,aj,lambda:b2[0]if z else gu.acute_drawdown_break(au(t,b0),b0),bu,lambda sc,fl:_aj(a,sc,fl));c.update(ready=False,wait_reason="COLD_START_NO_BARS")if(b2[1]if z else False)else(c.update(ready=False,wait_reason="COLD_START_NO_FACTS")if(not y)else(c.update(ready=False,wait_reason="COLD_START_NO_NAME")if(aj["cold_start"].get("require_name")and not str(ag.get("n")or "").strip())else None));_ak(aa,e,ce,ah,i,y,a9,o.get("unit"),[_au(ag,b9,bc,o.get("unit"),ad,am,ax,d,aj,a9["quarter_end"],g,a9.get("filed"),a9.get("form")),*cl,bool(ai),i if ai else None,aa["cf"].get(e)if ai else None,a4],ae)if(bw is None and ce is not None)else None
    if ac and ax is None:c["filings_unscreened"]=True # A15-06: ATM/424B5 status unknown
    if ac and ax is None and t not in bg and c["eligible"]and c["ready"]:
     c.update(ready=False,wait_reason="COLD_START_FILINGS_UNSCREENED")
 if aa:
  inp.us_flush()
  if ab:
   bo=[(f"us_day|{x[2]}",ab[x[0]],ci)for x in h if x[0]in ab and(ci:=cp.try_call(lambda v=bv[x[0]]:gu._pz(v),None,(TypeError,ValueError)))is not None]
   if bo:
    cj=max(8,len(days));gu._pec_w(aa["c"],lambda c:(c.executemany("INSERT OR REPLACE INTO run_memo VALUES (?,?,?)",bo),c.execute(f"DELETE FROM run_memo WHERE k LIKE 'us_day|%' AND k NOT IN (SELECT k FROM run_memo WHERE k LIKE 'us_day|%' ORDER BY k DESC LIMIT {cj})")))
 return bv
def _ab(inp,r):
 import global_universe as gu;a=str(r["symbol"]).upper();f=_dattr(inp,"global_identity").get(a)or{};d,e=_dattr(inp,"rotation_subindustries").get(a),_dattr(inp,"static_layers").get(a);g,c=r.get("sic")or f.get("sic"),str(r.get("sector")or f.get("sector")or "").strip();b=str(r.get("name")or f.get("name")or _dattr(inp,"fallback_names").get(a)or "");h=d[1]if d else(c or(e[1]if e else "台灣細分產業"));return g,b,c,h,d,e,gu.non_operating_financial(g,f"{h} {c} {b}",inp.cfg.get("quality")or{})
def _o(inp,day=None):
 import bottleneck_top20_v3 as top20,global_universe as gu,global_universe as t11
 for r in((az:=inp.cfg["candidates"]),(a0:=[{**r,"yoy":al[0],"ytd_yoy":al[1],"ytd_twd":al[2]}for r in(inp.tw_rows if isinstance(getattr(inp,"tw_rows",None),list)else[])if isinstance(r,dict)and r.get("symbol")and None not in(al:=tuple(cp.finite_float(r.get(k))for k in("yoy","ytd_yoy","ytd_twd")))and al[2]>=az["tw_min_ytd_revenue_twd"]and al[0]>=az["tw_min_yoy_pct"]and al[1]>=az["tw_min_yoy_pct"]and(day is None or gu._tw_ym_pit_ok(r.get("ym"),day))]),((aq:=sorted(a0,key=lambda r:(-r["yoy"],str(r["symbol"])))),(an:={r["symbol"]for r in aq if _ab(inp,r)[6]}),(b3:=[r for r in aq if r["symbol"]not in an][:az["tw_top"]or None]+[r for r in aq[:az["tw_top"]or None]if r["symbol"]in an]),(ae:=getattr(inp,"fx_rates",None))),((bm:=(ae.get("TWD")if isinstance(ae,dict)else None)),(bb:=(callable(getattr(inp,"bars",None))and day is not None)),(am:=getattr(inp,"_conn",None)or(gc if isinstance(gc:=getattr(inp,"global_pit",None),gu.sqlite3.Connection)else None))),((bp:=_dattr(inp,"phases")),(a5:=_dattr(inp,"limits",{"dilution_broken_pct":20.0,"atm_block_pct_of_market_cap":50.0})),(bf:=_dattr(inp,"static_layers")),(ba:=_dattr(inp,"lead_confidences")),(au:=_dattr(inp,"nonsec_symbols"))),(ag:=(inp.pending_for(day)if(day is not None and callable(getattr(inp,"pending_for",None)))else _dattr(inp,"pending"))),((a2:=(getattr(inp,"leads",None)if isinstance(getattr(inp,"leads",None),(set,frozenset))else set())),(av:=getattr(inp,"lead_confidence_for",None)),(e:=(day or date.today()).isoformat()),(b5:={}),(x:=bool(isinstance(ag,dict)and ag.get("__CORPORATE_ACTIONS_CORRUPT__")))),b3)[-1]:
  if(((o:=str(r["symbol"]).upper()),(y:=(r["yoy"]/100.0)),(a4:=(None if(gu._norm_ym(r.get("ym"))or "")[5:7]=="01"else r["ytd_yoy"]/100.0)),(s:=None),(j:=False)),(m:={"capture_score":top20.capture_score({"revenue_yoy":y,"revenue_yoy_prev":a4})[0],"revenue_yoy":y,"revenue_yoy_prev":a4,"revenue_acceleration":None if a4 is None else y-a4,"gross_margin_change":None,"rpo_yoy":None,"shares_yoy":None,"offerings_12m":None,"late_notices_12m":None,"stale":False,"disclosure_regime":"TW_MONTHLY_PIT"}),(isinstance(ak:=au.get(o),dict)and ak))[-1]:a=[(bl,b2)for bl,b2 in gu._pit_rows(ak,"quarterlyTotalRevenue",e)if b2>0];ah=[bl for bl,_ in a[-4:]]if len(a)>=4 else[];by=len(a)>=4 and gu._quarter_gap_ok(ah);p=(not by)and len(a)>=4 and gu._semi_gap_ok(ah);i=ah[-2:]if p else(ah if by else[]);h=i[-1]if i else(a[-1][0]if a else None);w,a3=(a[-1][1]if a else None),(a[-3][1]if p and a[-3][1]>0 else(gu._year_ago_val(a,h)if h else None));d=((a[-1][1]+a[-2][1])if p else sum(b for _,b in a[-4:]))if i else None;bk,bt,b7,bq,br,ay,s,aj,bd,ar,bv,bj,bu=gu._nonsec_ttm_pack(ak,e,i,ah[:2]if p else(p4 if len(p4:=[bl for bl,_ in a[-8:-4]])==4 and gu._quarter_gap_ok(p4)else[]),a);ax=gu._div(bt,d)if d and d>0 else(gu._div(dict(bk).get(h),w)if h and w and w>0 else None);j=ax is not None and ax>=0.985;ax=None if j else ax;a6,a7=(dict(bk).get(h),gu._year_ago_val(bk,h))if h else(None,None);u=(a6/w-a7/a3)if a6 is not None and a7 is not None and w and w>0 and a3 and a3>0 else None;u=None if j else u;m.update({ek:ev for ek,ev in{"gross_margin":ax,"gross_margin_change":u,"shares_yoy":ar,"ebit":bq,"revenue":d,"revenue_ttm":d,"net_income":br,"cfo":ay,"cfo_ttm":ay,"total_assets":aj,"cash":bd,"ar_yoy":bv,"inventory_yoy":bj,"fcf_margin":gu._div(s,d)if d and d>0 else None,**bu}.items()if ev is not None})
  n,be,ac,q,t,aa,bn=_ab(inp,r);ap,a1=o in getattr(inp,"tw_u4_ready",getattr(inp,"nonus_bases",set())),bp.get(o);at=m.get("revenue_ttm")if m.get("revenue_ttm")is not None else(b6[-1][1]if isinstance(ak,dict)and ak and(b6:=gu._pit_rows(ak,"annualTotalRevenue",e))and(ad:=cp.parse_iso_day(b6[-1][0]))is not None and((day or date.today())-ad).days<=gu.MAX_ANNUAL_PROXY_AGE_DAYS else None);g=gu.spot_fx_usd(am,"TWD",e,fallback=ae)[0]if am is not None else gu.fx_usd("TWD",ae);m["revenue_ttm_usd"]=bg=at*g if at is not None and g else None;f,bi=(None if ap else "COLD_START_NO_U4_BASIS"),(t[0]if t else(aa[0]if aa else None));af,bc=equity_capture_severity(m,None,False,a5,inp.cfg);z="NON_OPERATING_FINANCIAL_SIC"if bn else "GROSS_PROFIT_NONPOSITIVE"if(m.get("gross_margin")is not None and m["gross_margin"]<=0.0)else "SEVERE_FCF_BURN_UNFUNDED"if gu.fcf_burn_unfunded(s,m.get("revenue_ttm"),m.get("cash"))else None;ab=inp.bars(o)if bb and day is not None else None;a8=g if cp.pos_float(g)else bm;bh=liquidity(ab,day,inp.cfg,fx_rate=a8)if ab is not None and cp.pos_float(a8)else None;bo=h if isinstance(ak,dict)and ak and h else e;sh=next((v for k in("quarterlyOrdinarySharesNumber","annualOrdinarySharesNumber")if(pr:=gu._pit_rows(ak,k,e))and abs(cp._day_ord(bo)-cp._day_ord(pr[-1][0]))<=400 and(v:=cp.pos_float(pr[-1][1]))),None)if isinstance(ak,dict)else None;m.update(_c4({**m,"shares_eff":sh,"gp_run":gm*m["revenue_ttm"]if(gm:=m.get("gross_margin"))is not None and m.get("revenue_ttm")else None},(bh or{}).get("px_usd"),g,m,o))
  bs=ab is not None and gu.is_halted_5d(ab,day,max_bad_days=int((inp.cfg.get("gates")or{}).get("halt_max_days_5d",inp.cfg.get("halt_max_days_5d",2))));c=gate_reason(m,o in ag,a1,bh if bh is not None else{"price_ok":True,"dv_ok":True},None,a5,inp.cfg,z,eq_severity=af,actions_corrupt=x);c="HALTED_OR_ILLIQUID"if bs and c in(None,"ILLIQUID","NO_PRICE_DATA","HALTED_5D")else c;ap,f=(False,"COLD_START_NO_BARS")if ab is not None and day is not None and sum(1 for b in ab if b[0]<=int(day.strftime("%Y%m%d")))<inp.cfg["cold_start"]["min_bars"]else(ap,f);ao=c is None;a9=ao and z is None and af not in("DESTROYED","STRUCTURAL_DISQUALIFIER")and a1 not in inp.cfg["gates"]["phase_excluded"];m["equity_capture"]=af;l=av(o,day,m)if callable(av)else cp.finite_float(ba.get(o));aw=f"{q} {ac}"if ac and ac not in q else q;b0,b1,bx=t11.score_v5(m,sic=n,text=aw,symbol=o,lead_confidence=l,tier1_eligible=a9);ai,bw,bz=[*bc,"TW_MONTHLY_PROXY","PARTIAL_BASIS",*(("GROSS_MARGIN_COGS_MISSING",)if j else())],cp.finite_float(m.get("shares_yoy")),cp.finite_float(m.get("gross_margin"))
  ai=list(dict.fromkeys([*ai,*gu.erosion_flags(m,ai,inp.cfg.get("quality")or{})]));b4={"symbol":o,"cik":None,"name":be or o,"market":"TW","currency":"TWD","sic":n,"sic_group":str(n)[:2]if n else None,"layer":bi,"industry":q,"score":b0,"basis":b1,"eligible":ao,"exit_reason":c,"flags":ai,"equity_capture":af,"layer_evidence":_r(bool(t or ac or bi)),"phase":a1,"yoy":y,"quarter":r.get("ym"),"ready":ap,"wait_reason":f,"lead":o in a2,"lead_confidence":None if l is None else round(l,4),"shares_yoy":None if bw is None else round(bw,4),"gross_margin":None if bz is None else round(bz,4),"why_zh":"",**({"liquidity":bh}if bh is not None else{}),**{k:v*g for k,v in(("fcf_ttm",s),*((k,m.get(k))for k in("sbc_ttm","buyback_ttm","dividends_ttm")))if g and cp.finite_float(v)is not None}};b4["archetype"]=None if bx.get("archetype_basis")=="DEFAULT"else(bx.get("archetype")or gu.archetype_of(o,aw,m,sic=n));b5[o]=gu.finish_row(b4,m,ai,inp.cfg,lambda:ab is not None and gu.acute_drawdown_break(ab,int(day.strftime("%Y%m%d"))),bg,lambda sc,_fl,r=r:f"台灣（TWD）｜月營收年增 {r['yoy']:+.0f}%，累計年增 {r['ytd_yoy']:+.0f}%（官方月營收，SEC v5 指標值 {sc:.2f}）")
 return b5
def candidate_ids(inp,prev_members,*,ref_day=None):import global_universe as t11;f=inp.cfg["candidates"];j=[f"{r['c']:010d}" for r in t11.ranked(inp.records)[:f["us_prefilter_top"]or None]];b,i=set(j),{str(r["t"]).upper():k for k,r in inp.records.items()if r.get("t")};m=set(prev_members)|(inp.leads if f.get("serenity_lead_admission",True)and isinstance(getattr(inp,"leads",None),set)else set());[b.add(k)or j.append(k)for s in sorted(m)if(k:=i.get(s))and k not in b];((h:={e.name[3:13]for d in(getattr(inp,"pit_dir",None),getattr(inp,"facts_dir",None))if isinstance(d,Path)and d.is_dir()for e in os.scandir(d)if e.name.startswith("CIK")and((e.name.endswith(".json.gz")and len(e.name)==21)or(e.name.endswith(".json")and len(e.name)==18))and e.name[3:13].isdigit()}),[b.add(k)or j.append(k)for k in sorted(h)if k in inp.records and k not in b])if(not f["us_prefilter_top"])else None;[b.add(k)or j.append(k)for o in sorted(inp.news_radar_ciks)if(k:=f"{o:010d}")in inp.records and k not in b]if(f.get("news_radar_admission",True)and isinstance(getattr(inp,"news_radar_ciks",None),set))else None;c,a=getattr(inp,"companyfacts_collected",None),int(f.get("recent_pit_days",0)or 0);((n:=(ref_day or date.today())),((g:=(n-timedelta(days=a)).isoformat()),(l:=n.isoformat())),[b.add(k)or j.append(k)for _,k in sorted(((p,k)for k,p in c.items()if k in inp.records and k not in b and g<=p<=l and p>str((inp.records[k]or{}).get("u")or "")),reverse=True)[:100]])if(a>0 and isinstance(c,dict)and c)else None;return j
evaluate_tw=lambda inp,day=None:_o(inp,day)if not(pc:=(inp.pec()if callable(getattr(inp,"pec",None))else None))or(sg:=cp.try_call(lambda:_tw_sig(inp,pc,day)))is None else __import__("global_universe").pec_memo(pc,f"tw|{day}",sg,lambda:_o(inp,day));_tw_sig=lambda inp,pc,day:((gu:=__import__("global_universe")),(g:=(inp.tw_rows if isinstance(getattr(inp,"tw_rows",None),list)else[])),(d:=(inp.pending_for(day)if(day is not None and callable(getattr(inp,"pending_for",None)))else _dattr(inp,"pending"))),(b:=getattr(inp,"lead_confidence_for",None)),(f:=(getattr(inp,"leads",None)if isinstance(getattr(inp,"leads",None),(set,frozenset))else set())),(ns:=gu._ns_meta(inp,pc)),(nb:=getattr(inp,"nonus_bases",set())),(h:=(inp.bar_stats()if callable(getattr(inp,"bar_stats",None))else{})),(c:=(getattr(inp,"_conn",None)or getattr(inp,"global_pit",None))),(e:=(gu._db_stat(c)if isinstance(c,gu.sqlite3.Connection)else None)),(at:=[_dattr(inp,k)for k in("phases","static_layers","rotation_subindustries","lead_confidences","global_identity","fallback_names")]),hashlib.sha256(json.dumps([pc["e"],(day or date.today()).isoformat(),day is None,g,e,getattr(inp,"fx_rates",None),callable(getattr(inp,"bars",None)),_dattr(inp,"limits"),bool(isinstance(d,dict)and d.get("__CORPORATE_ACTIONS_CORRUPT__")),{s:[*(a.get(s)for a in at),s in f,s in d,b(s,day,None)if callable(b)else None,ns.get(s),s in nb,h.get(cp.bar_cache_name(s).upper())]for s in sorted({str(r["symbol"]).upper()for r in g if isinstance(r,dict)and r.get("symbol")})}],default=str).encode()).hexdigest())[-1]
rank_key=lambda c,cfg:(((f:=cfg["gates"]),(b:=c.get("phase")),(d:=set(c.get("flags")or()))),(e:=(f.get("phase_priority")or("COMMERCIAL_VALIDATION","EARLY_VALIDATION","INSTITUTIONAL_VALIDATION","DISCOVERY"))),(a:=(e.index(b)if b in e else(len(e)+1 if b in f["phase_after"]else len(e)))),((-c["score"],a,int(c.get("equity_capture")=="MATERIAL_OVERHANG"),int("GROSS_MARGIN_CONTRACTING"in d),len(d&_k),int(c.get("basis")not in("FULL","V5_CONTINUOUS")),int("OPERATING_LEVERAGE_CONFIRMED"not in d),-(c.get("yoy")or 0.0),c["symbol"])))[-1]
def _diversify(order,cand,cfg):
 pf,n,c,b,a,e=cfg.get("portfolio")or{},int(cfg["size"]["top_n"]),[],[],[],{};h={f:int(pf.get(k,n))for f,k in(("archetype","max_archetype_top20"),("sic_group","max_sic2_top20"))};j,i=float(pf.get("diversify_max_score_gap",100.0)),("archetype","ENERGY_COMMODITY_CYCLICAL")
 for s in order:
  d=[(f,v)for f in h if(v:=(cand.get(s)or{}).get(f))];g=i in d and e.get(i,0)>=int(pf.get("max_cyclical_top20",3))
  if len(c)<n and not g and all(e.get(k,0)<h[k[0]]for k in d)and(not a or cand[s]["score"]>=cand[a[0]]["score"]-j):
   c.append(s);e.update((k,e.get(k,0)+1)for k in d)
  else:
   (b if g else a).append(s)
 return(c+[s for s in order if s not in set(c)])if len(c)==n else(c+a+b)
def advance(prev,day,cand,recent_changes,cfg):
 import global_universe as rot;l,q=cfg["rotation"],cfg["size"]["top_n"]+cfg["size"]["buffer"];a,exited,b,f,d=(list(prev["order"])if prev else[]),{},{},{},0;e=float(l.get("min_delta",3.0))
 for x in list(a):
  if(c:=cand.get(x))is None or not c["eligible"]:exited[x]=(c or{}).get("exit_reason")or "UNAVAILABLE";a.remove(x)
 w=sorted((c for c in cand.values()if c["eligible"]and c["symbol"]not in a),key=lambda c:rank_key(c,cfg));h,p=[c for c in w if c["ready"]],{c["symbol"]:c["wait_reason"]for c in w if not c["ready"]}
 if prev is None:
  for s in _diversify([c["symbol"]for c in h],cand,cfg)[:q]:a.append(s);b[s]="INITIAL"
 else:
  j=max(0,min(int(l.get("max_changes_per_day",3)),int(l.get("max_daily_replacements",3)),3,int(l.get("max_changes_per_week",6))-recent_changes))
  for c in h:
   if len(a)>=q or d>=j:break
   a.append(c["symbol"]);b[c["symbol"]]="ENTER_VACANT";d+=1
  pf=cfg.get("portfolio")or{};ab,ad,ac=set(pf.get("early_erosion_fast_exit_flags")or()),int(pf.get("early_erosion_min_flags",2)),float(pf.get("early_erosion_score_tolerance",5.0))
  for c in(c for c in h if ab and c["symbol"]not in b and not ab&set(c.get("flags")or())):
   z=sorted((s for s in a if len(ab&set(cand[s].get("flags")or()))>=ad),key=lambda s:(a.index(s)>=cfg["size"]["top_n"],cand[s]["score"],s));n=next((s for s in z if(c["score"]>cand[s]["score"]if ac<=0 else c["score"]>=cand[s]["score"]-ac)),None)
   if d>=j or n is None:break
   a[a.index(n)]=c["symbol"];exited[n],b[c["symbol"]]="FORENSIC_EROSION_FAST_EXIT","ENTER_OUTSCORED";d+=1
  if a:
   o=min(cand[s]["score"]for s in a)
   for c in h:
    if c["symbol"]not in b:f[c["symbol"]]=prev.get("streak",{}).get(c["symbol"],0)+1 if round(c["score"]-o,6)>=e else 0
  else:f=dict(prev.get("streak")or{})
  for c in h if len(a)>=q else():
   if d>=j:break
   if f.get(c["symbol"],0)>=l["confirm_days"]and round(c["score"]-cand[(n:=min(a,key=lambda s:(cand[s]["score"],s)))]["score"],6)>=e:a[a.index(n)]=c["symbol"];exited[n],b[c["symbol"]]="OUTSCORED","ENTER_OUTSCORED";d+=1
 m={s:cand[s]["score"]for s in a}
 if prev is None:t,r={"order":sorted(a,key=lambda s:rank_key(cand[s],cfg))},{s:"INITIAL" for s in a}
 else:
  u=[s for s in prev.get("sticky")or prev["order"]if s in a];t=rot.sticky_rank(u,m,top_n=max(len(a),1),buffer=0,min_delta=e);r=t["reasons"]
 i=_diversify(t["order"],cand,cfg);y,aa={s:day if s in b else(prev or{}).get("entered_on",{}).get(s,day)for s in i},{s:b.get(s,(prev or{}).get("entry_codes",{}).get(s,"INITIAL"))for s in i};return{"day":day,"order":i,"scores":m,"entered":b,"exited":exited,"changes":d if prev else 0,"streak":{k:v for k,v in f.items()if v>0},"moves":{s:r[s]for s in i},"entered_on":y,"waiting":dict(list(p.items())[:20]),"entry_codes":aa,"sticky":t["order"]}
member_rows=lambda entry,cand,lcs=None:[{"symbol":a,"cik":c["cik"],"name":c["name"],"market":c["market"],"rank":d,"score":round(c["score"],6),"basis":c["basis"],"reasons":[entry["entry_codes"][a]]+([b]if b not in(None,*ENTRY_CODES,"HELD_WITHIN_DELTA")else[])+c["flags"]+([f"PHASE_{c['phase']}"]if c.get("phase")else[]),"why_zh":c["why_zh"],"entered_on":entry["entered_on"][a],"layer":c["layer"],"layer_evidence":c.get("layer_evidence")or _r(bool(c.get("layer"))),"equity_capture":c.get("equity_capture","NONE"),"industry":c["industry"],"sic":c["sic"],"sic_group":c["sic_group"],"phase":c.get("phase"),**{k:c[k]for k in("currency","archetype")if c.get(k)},**({"yoy":round(float(c["yoy"]),4)}if c.get("yoy")is not None else{}),**{k:c[k]for k in("sbc_ttm","buyback_ttm","dividends_ttm","fcf_ttm","shares_yoy","gross_margin","lead_confidence")if cp.finite_float(c.get(k))is not None},**({"serenity_audit":c["serenity_audit"]}if isinstance(c.get("serenity_audit"),dict)else{}),**({"lifecycle":lcs[a]}if lcs and lcs.get(a)is not None else{})}for d,a in enumerate(entry["order"],1)for c,b in((cand[a],entry["moves"].get(a)),)];_p=lambda entry,cand,cfg:((a:=(cfg.get("gates")or{})),((b:=max(int(a.get("min_us_sec_floor",24)),int(a.get("sec_collection_reserve",0)))),(e:=set(entry["order"]))),([]if(d:=max(0,b-sum(1 for s in entry["order"]if(cand.get(s)or{}).get("market")=="US"and(cand.get(s)or{}).get("cik")is not None)))==0 else[{"symbol":c["symbol"],"cik":c["cik"],"name":c["name"],"market":"US","sic":c.get("sic"),"industry":c.get("industry"),"layer":c.get("layer")}for c in sorted((c for s,c in cand.items()if s not in e and c.get("market")=="US"and c.get("cik")is not None and c.get("eligible")and c.get("ready")),key=lambda c:rank_key(c,cfg))[:d]]))[-1];_i=lambda cand,members,inp=None:(((a:=_dattr(inp,"global_identity_counts")),(d:={}),(b:={})),[d.__setitem__(e:=str(m.get("market")or "US"),d.get(e,0)+1)or(b.__setitem__(m["archetype"],b.get(m["archetype"],0)+1)if m.get("archetype")else None)for m in members[:20]],{"standard":"serenity-100x-v1","global_identity_total":sum(a.values()),"global_identity_markets":dict(sorted(a.items())),"evaluated_us":sum(1 for c in cand.values()if c.get("market")=="US"),"evaluated_nonus":sum(1 for c in cand.values()if c.get("market")!="US"),"eligible_us":sum(1 for c in cand.values()if c.get("market")=="US"and c.get("eligible")),"eligible_nonus":sum(1 for c in cand.values()if c.get("market")!="US"and c.get("eligible")),"markets_in_top20":dict(sorted(d.items())),"archetypes_in_top20":dict(sorted(b.items())),"borderless_global_mode":bool((_dattr(inp,"cfg").get("candidates")or{}).get("borderless_global_mode"))})[-1];_af=("fcf_ttm","sbc_ttm","buyback_ttm","dividends_ttm");RADAR_EXITS=(None,"REVENUE_TTM_BELOW_MIN","ILLIQUID");RADAR_KEYS=("symbol","market","name","currency","score","yoy","gross_margin","shares_yoy","archetype","industry","equity_capture","sic","layer","filings_unscreened");_WG_EXITS=("NO_PRICE_DATA","YOY_NOT_CONFIRMED_2Q","INSUFFICIENT_QUARTER_HISTORY","QUARTER_FEED_GAP")
def discovery_radar(cand,live,cfg):
 rc=cfg.get("discovery_radar")or{}
 if not rc.get("enabled"):
  return[]
 i,b,mb,ms,e=cfg["quality"]["revenue_ttm_min_usd"],cfg["gates"]["min_median_dollar_volume_usd"],float(rc.get("max_bottleneck_rev_usd",0.0)),float(rc.get("min_bottleneck_score",rc.get("min_score",50.0))),[];bc=_bnk_cat()if mb>0 else frozenset()
 for g,c in cand.items():
  d,f,a=cp.finite_float(c.get("revenue_ttm_usd")),cp.finite_float((c.get("liquidity")or{}).get("dv")),cp.finite_float(c.get("score"));bl=bool(c.get("layer")or g in bc);fls=set(c.get("flags")or());qf=bool((_PSC_FL|{"PER_SHARE_COMPOUNDING_RELIEF","INFLECTION_BRIDGE_CONFIRMED"})&fls)
  if g in live or c.get("exit_reason")not in RADAR_EXITS or c.get("basis")!="V5_CONTINUOUS"or c.get("ready")is False or c.get("duplicate_of")or str(c.get("industry")or "").endswith("市場標的")or(isinstance(c.get("serenity_audit"),dict)and not c.get("archetype")):
   continue
  if d is None or f is None or a is None or d<rc["min_revenue_ttm_usd"]or f<rc["min_adv_usd"]:
   continue
  ub=bl and qf and mb>0 and c.get("exit_reason")is None and d<=mb and((cp.finite_float(c.get("yoy"))or 0.0)>=0.50 or bool({"INFLECTION_BRIDGE_CONFIRMED","ORDER_PREPAY_LEADING"}&fls))
  if(d>=i and f>=b and not ub)or a<(ms if bl and qf and mb>0 and c.get("exit_reason")in(None,"REVENUE_TTM_BELOW_MIN")else float(rc.get("min_score",50.0))):
   continue
  # A15-03: no lead bonus or bypass
  e.append((a,g,d,f))
 e.sort(key=lambda p:(-p[0],p[1]));j=[]
 for l,(a,g,d,f)in enumerate(e[:int(rc.get("top_n",20))],1):
  c=cand[g];h={k:c.get(k)for k in RADAR_KEYS};h.update(symbol=g,rank=l,score=a,revenue_ttm_usd=d,adv_usd=f);h["flags"]=sorted(c.get("flags")or());h["pool_exit_reason"]=c.get("exit_reason");h["risk_tags"]=["SMALL_CAP_DISCOVERY"]*(d<i)+["LIQUIDITY_TIER_B"]*(f<b);j.append(h)
 return j
_bnk_cat=lambda:frozenset(str(it[0]).upper()for t in(cp.safe_read_json(ROOT/"config"/"bottleneck-search-catalog-v1.json")or{}).get("topics")or()for it in t.get("leaders")or()if isinstance(it,list)and it)
def _bw_rows(cand):
 if not isinstance(cand,dict):return[]
 bc=_bnk_cat();r=lambda s,c:{"symbol":s,"score":round(float(c["score"]),2),"yoy":round(float(c["yoy"]),4),"gross_margin":c.get("gross_margin"),"archetype":c.get("archetype"),"sic":c.get("sic"),"industry":c.get("industry"),"thesis_type":(c.get("serenity_audit")or{}).get("thesis_type"),**({"wait_reason":"COLD_START_FILINGS_UNSCREENED"}if c.get("filings_unscreened")else{})};ok=lambda c:isinstance(c,dict)and(c.get("eligible")or c.get("exit_reason")in RADAR_EXITS)and cp.finite_float(c.get("yoy"))is not None and cp.finite_float(c.get("score"))is not None
 return[r(s,cand[s])for s in sorted(bc)if ok(cand.get(s))]+[r(s,c)for s,c in sorted(cand.items(),key=lambda kv:(-(cp.finite_float(kv[1].get("score"))or 0.0),kv[0]))if s not in bc and ok(c)and c.get("archetype")=="HARDWARE_SUPPLY_BOTTLENECK"and str(c.get("sic")or"")!="3861"][:30]
def pool_doc(entry,cand,ledger,cfg,day,*,inp=None):
 m,h,g=timedelta(days=cfg["rotation"]["evicted_keep_days"]),set(entry["order"]),{}
 for d in sorted(ledger["days"]):
  if d>day:continue
  e=ledger["days"][d]
  for i,k in e["exited"].items():
   b,a=cand.get(i)if isinstance(cand,dict)else None,{}
   if isinstance(b,dict):
    gr=b.get("exit_reason")or("OUTSCORED"if b.get("eligible")and k!="FORENSIC_EROSION_FAST_EXIT"else k)
    if gr and gr!=k:a["gate_reason"]=gr
    for ek in("equity_capture","archetype"):
     if b.get(ek):a[ek]=b[ek]
    for fk in("yoy","shares_yoy","gross_margin"):
     if(fv:=cp.finite_float(b.get(fk)))is not None:a[fk]=round(fv,4)
    if(n:=((b.get("serenity_audit")or{}).get("falsifiers")or[]))and isinstance(n[0],str):a["falsifier"]=n[0][:80]
   g[i]={"symbol":i,"name":e["names"].get(i,""),"evicted_on":d,"reason":k,"last_score":e["last_scores"].get(i),"last_rank":e["last_ranks"].get(i),**a}
 l=[r for s,r in g.items()if s not in h and date.fromisoformat(day)-date.fromisoformat(r["evicted_on"])<=m];f,j=member_rows(entry,cand,_dattr(inp,"signal_lifecycles")),int(cfg["size"]["top_n"]);gt=[r for r in f if(cand.get(r["symbol"])or{}).get("eligible")][:j];bw=_bw_rows(cand);wg=[c["symbol"]for c in sorted((c for s,c in cand.items()if c.get("market")!="US"and s not in h and(not c.get("ready")or c.get("exit_reason")in _WG_EXITS)and not(c.get("revenue_ttm_usd")is not None and c["revenue_ttm_usd"]<cfg["quality"]["revenue_ttm_min_usd"])),key=lambda c:(-c.get("score",0.0),-(c.get("yoy")or 0.0),c["symbol"]))[:40]];return{"schema":SCHEMA,"asof":day,"top_n":j,"buffer":cfg["size"]["buffer"],"evicted_keep_days":cfg["rotation"]["evicted_keep_days"],"config_sha256":hashlib.sha256(CONFIG.read_bytes()).hexdigest(),"members":f,"global_top20":gt,"global_coverage":_i(cand,f,inp),**({"lead_telemetry":o}if callable(lt:=getattr(inp,"lead_telemetry",None))and(o:=cp.try_do(lambda:lt(day),{}))else{}),**({"bottleneck_watchlist":bw}if bw else{}),"sec_core_reserve":_p(entry,cand,cfg),"waiting_tw":sorted(s for s,c in cand.items()if c["market"]=="TW"and not c["ready"]and s not in h),"waiting_global":wg,"waiting":[c["symbol"]for c in sorted((c for c in cand.values()if c.get("wait_reason")=="COLD_START_FILINGS_UNSCREENED"),key=lambda c:(-c["score"],c["symbol"]))][:40],"evicted":sorted(l,key=lambda r:(r["evicted_on"],r["symbol"])),"discovery_radar":cp.try_call(lambda:discovery_radar(cand,h,cfg),[])}
_q=lambda out:a if isinstance(a:=cp.safe_read_json(out/"data"/"cache"/LEDGER_FILE),dict)and isinstance(a.get("days"),dict)else{"schema":SCHEMA+"-ledger","days":{}}
def _l(inp):
 if not isinstance(getattr(inp,"root",None),Path):return{}
 b={str(r["t"]).upper():str(r["n"])for r in _dattr(inp,"records").values()if r.get("t")and r.get("n")}
 for d in("config/serenity-ticker-map-v1.json","config/company-zh-names-v1.json"):
  if isinstance(e:=cp.safe_read_json(inp.root/d),dict):
   for c in("cashtags","names"):
    a=e.get(c)
    if isinstance(a,dict):
     for it in a.values():
      if isinstance(it,dict)and it.get("symbol")and it.get("name"):b.setdefault(str(it["symbol"]).upper(),str(it["name"]))
    elif isinstance(a,list):
     for it in a:
      if isinstance(it,dict)and it.get("symbol")and it.get("name_zh"):b[str(it["symbol"]).upper()]=str(it["name_zh"])
 return b
def _merge_day_candidates(us_map,global_map,tw_map):
 b=dict(us_map);a=lambda g:g is None or g.get("basis")=="NO_REVENUE_BASIS"or g.get("exit_reason")=="INSUFFICIENT_QUARTER_HISTORY"
 for c,d in tw_map.items():
  if a(global_map.get(c)):b[c]=d
 for c,g in global_map.items():
  if not(c in tw_map and a(g)):b[c]=g
 return dedupe_listings(b)
_eval_global=lambda gu,inp,dates,pinned:gu.evaluate_global(inp,dates,pinned_symbols=pinned)if "pinned_symbols"in gu.evaluate_global.__code__.co_varnames else gu.evaluate_global(inp,dates);_eval_tw=lambda inp,dt:evaluate_tw(inp,dt)if "day"in evaluate_tw.__code__.co_varnames else evaluate_tw(inp);_cand_ids=lambda inp,members,dt:candidate_ids(inp,members,ref_day=dt)if "ref_day"in candidate_ids.__code__.co_varnames else candidate_ids(inp,members);_eval_1d=lambda gu,inp,ids,dt,pinned:_merge_day_candidates(evaluate_us(inp,ids,[dt],pinned)[dt],_eval_global(gu,inp,[dt],pinned)[dt],_eval_tw(inp,dt));_ADR_DESC,_NAME_STOP,_NAME_SUFFIX=re.compile(r"(?:\bDL-|\b(?:ADRS?|ADS|GDRS?)\b)"),frozenset("the first united american global national general new china taiwan japan korea pacific".split()),frozenset("inc corp corporation co ltd limited plc ag nv sa se holdings holding group".split())
def _issuer_root(name):
 a=[t for t in re.sub(r"[^\w ]+"," ",str(name or "").lower()).split()if t not in _NAME_SUFFIX]
 while a and a[0]in _NAME_STOP:a.pop(0)
 return a[0]if a and len(a[0])>=3 else ""
def _ao(c):
 k=c.get("cik")
 if not k or isinstance(k,bool):return None
 try:return v if(v:=int(k))>0 else None
 except(TypeError,ValueError):return None
def dedupe_listings(cand):
 import build_price_shards as t05;ad=dict(cp.stat_memo(ROOT/"config"/"option-adr-map-v1.json",_STAT_CACHE,8,t05.load_adr_map,{}));w={s:a for a,v in ad.items()for s in(a,*v.get("all_listings",()))};e={s:_ao(cand[s])for s in cand};d=lambda u,v:e[u]is not None and e[v]is not None and e[u]!=e[v];q=lambda u,v:e[u]is not None and e[u]==e[v];t,n,z={s:s for s in cand},{},{};h={s:_issuer_root(cand[s].get("name"))for s in cand}
 def find(s):
  while t[s]!=s:t[s]=t[t[s]];s=t[s]
  return s
 def union(a,b):
  if not d(a,b)and(ra:=find(a))!=(rb:=find(b)):t[rb]=ra
 for s in sorted(cand):
  if(a:=w.get(s))and a in cand:union(a,s)
  if e[s]is not None:union(z.setdefault(e[s],s),s)
  if h[s]:n.setdefault(h[s],[]).append(s)
 ab=lambda a,b:a.get("market")!=b.get("market")and(q1:=cp.parse_iso_day(str(a.get("quarter")or "")[:10]))is not None and(q2:=cp.parse_iso_day(str(b.get("quarter")or "")[:10]))is not None and abs((q1-q2).days)<=10 and(r1:=cp.pos_float(a.get("revenue_ttm_usd")))is not None and(r2:=cp.pos_float(b.get("revenue_ttm_usd")))is not None and abs(r1/r2-1.0)<=0.02 and None not in(a.get("yoy"),b.get("yoy"))and abs(float(a["yoy"])-float(b["yoy"]))<=0.02 and(a.get("gross_margin")is None or b.get("gross_margin")is None or abs(a["gross_margin"]-b["gross_margin"])<=0.03)
 for ss in n.values():
  for i,a in enumerate(ss)if len(ss)>1 else():
   for b in ss[i+1:]:
    if not d(a,b)and ab(cand[a],cand[b]):union(a,b)
 el=sorted((s for s in cand if(cand[s].get("eligible")or cand[s].get("exit_reason")in RADAR_EXITS)and cp.pos_float(cand[s].get("revenue_ttm_usd"))),key=lambda s:(cand[s]["revenue_ttm_usd"],s));aa=lambda a,b:a.get("market")!=b.get("market")and None not in(a.get("gross_margin"),b.get("gross_margin"),a.get("yoy"),b.get("yoy"))and abs(a["gross_margin"]-b["gross_margin"])<=0.005 and abs(float(a["yoy"])-float(b["yoy"]))<=0.005 and(q1:=cp.parse_iso_day(str(a.get("quarter")or "")[:10]))is not None and(q2:=cp.parse_iso_day(str(b.get("quarter")or "")[:10]))is not None and abs((q1-q2).days)<=10
 for i,a in enumerate(el):
  y=cand[a]["revenue_ttm_usd"]
  for b in itertools.takewhile(lambda x,r=y:cand[x]["revenue_ttm_usd"]<=1.005*r,el[i+1:]):
   if not d(a,b)and aa(cand[a],cand[b]):union(a,b)
 p={}
 for s in cand:p.setdefault(find(s),[]).append(s)
 dv=lambda s:cp.finite_float((cand[s].get("liquidity")or{}).get("dv"))or 0.0;ac=lambda s:bool(_ADR_DESC.search(str(cand[s].get("name")or "").upper()));ae=lambda s,g:e[s]is not None and(ad.get(s)or{}).get("ratio")==1 and not ac(s)and dv(s)>=2.0*max((dv(x)for x in g if x!=s),default=0.0);af=lambda s,g:(not(c:=cand[s]).get("eligible"),c.get("exit_reason")not in RADAR_EXITS,not ae(s,g),w.get(s)==s,ac(s)or(c.get("market")=="DE"and str(c.get("currency")or "").upper()!="EUR"),not c.get("ready"),-dv(s),s);m=lambda u,v:(not d(u,v))and(q(u,v)or bool(w.get(u)and w.get(u)==w.get(v))or(h[u]!=""and h[u]==h[v]and ab(cand[u],cand[v])));o=lambda u,v:(not d(u,v))and None not in(r1:=cp.pos_float(cand[u].get("revenue_ttm_usd")),r2:=cp.pos_float(cand[v].get("revenue_ttm_usd")))and abs(r1/r2-1.0)<=0.005 and aa(cand[u],cand[v])
 for g in p.values():
  if len(g)<=1:continue
  k=min(g,key=lambda s:af(s,g))
  if not(cand[k].get("eligible")or cand[k].get("exit_reason")in RADAR_EXITS):continue
  j,f={k},True
  while f:
   f=False
   for u in g:
    if u not in j and not d(u,k)and any(m(u,c)for c in j):j.add(u);f=True
  l=set(j)|{u for u in g if u not in j and not d(u,k)and any(o(u,c)for c in j)};f=True
  while f:
   f=False
   for u in g:
    if u not in l and not d(u,k)and any(m(u,c)for c in l):l.add(u);f=True
  for s in g:
   if s!=k and s in l:
    if cand[s].get("eligible"):cand[s]={**cand[s],"eligible":False,"exit_reason":"CROSS_LISTING_DUPLICATE","duplicate_of":k}
    elif cand[s].get("exit_reason")in RADAR_EXITS:cand[s]={**cand[s],"duplicate_of":k}
 return cand
def _ag(entry,old,mv):
 for s in entry["order"]:
  if s in old["order"]:
   entry["entered_on"][s]=(old.get("entered_on")or{}).get(s,entry["entered_on"][s]);entry["entry_codes"][s]=(old.get("entry_codes")or{}).get(s,"INITIAL")
 entry["exited"]={s:"POOL_CUTOVER" for s in old["order"]if s not in entry["order"]};entry.update(superseded_order=list(old["order"]),rebaseline={"from":old.get("model_version")or "<8.0.0","to":mv},changes=0)
def run_days(inp,days,out,*,write=True):
 import global_universe as gu;ag,a,j=inp.cfg,_q(out),{};mv=ag["rotation"].get("model_version")
 if af:=[d for d in days if d not in a["days"]or a["days"][d].get("model_version")!=mv]:
  b0=sorted(x for x in a["days"]if x<min(af));h,g=(a["days"][b0[-1]]["order"]if b0 else[]),[date.fromisoformat(d)for d in af];ah={dt:_cand_ids(inp,h,dt)for dt in g};ae=list(dict.fromkeys(k for x in ah.values()for k in x));aa,v,o=evaluate_us(inp,ae,g,h),_eval_global(gu,inp,g,h),_l(inp)
  for d,dt in zip(af,g):
   w=sorted(x for x in a["days"]if x<d);p=a["days"][w[-1]]if w else None;aj=p["order"]if p else[];am=set(ae).difference(_cand_ids(inp,aj,dt));j[d]=_merge_day_candidates({s:c for s,c in aa[dt].items()if s in aj or str(c.get("cik")).zfill(10)not in am},v[dt],_eval_tw(inp,dt));u=p if p is not None else a["days"].get(d);rb=u is not None and u.get("model_version")!=mv;f=advance(None if rb else p,d,j[d],sum(a["days"][x]["changes"]for x in w[-4:]),ag)
   if p is None:f["exited"]={}
   if rb:_ag(f,u,mv)
   f["model_version"]=mv;al,y=({s:i for i,s in enumerate(u["order"],1)}if u else{}),((u.get("names")or{})if u else{});f["names"]={s:(j[d][s]["name"]if s in j[d]else(y.get(s)or o.get(s,"")))for s in[*f["order"],*f["exited"]]};f["last_scores"],f["last_ranks"]={s:((u.get("scores")or{}).get(s)if u else None)for s in f["exited"]},{s:al.get(s)for s in f["exited"]};a["days"][d]=f
 z=(date.fromisoformat(max(a["days"]))-timedelta(days=ag["rotation"]["ledger_keep_days"])).isoformat()if a["days"]else "";a["days"],m={d:e for d,e in a["days"].items()if d>=z},days[-1];b,l=date.fromisoformat(m),a["days"][m]["order"]
 if m not in j:j[m]=_eval_1d(gu,inp,_cand_ids(inp,l,b),b,l)
 ad,ac=timedelta(days=ag["rotation"]["evicted_keep_days"]),set(l)
 if n:=sorted({s for dk,e in a["days"].items()if dk<=m and b-date.fromisoformat(dk)<=ad for s in(e.get("exited")or())if s not in ac and s not in j[m]}):
  ak={str(r["t"]).upper():k for k,r in _dattr(inp,"records").items()if isinstance(r,dict)and r.get("t")};ab,t=[ak[s]for s in n if "."not in s and s in ak],[s for s in n if "."in s];q=_merge_day_candidates(evaluate_us(inp,ab,[b],n)[b]if ab else{},_eval_global(gu,inp,[b],t)[b]if t else{},{})
  for s in n:
   if s in q:j[m][s]=q[s]
 ai=pool_doc(a["days"][m],j[m],a,ag,m,inp=inp);ai.update(generated_at=cp.utc_stamp(),atm_caps=_atm_caps(j[m]))
 if write:atomic_write(out/"data"/"cache"/LEDGER_FILE,canon(a));atomic_write(out/"data"/"cache"/POOL_FILE,canon(ai))
 ai["_candidates"],ai["_ledger"]=j[m],a;return[ai]
def refresh_numbers(inp,day,out):
 import global_universe as gu;e,dt=out/"data"/"cache"/POOL_FILE,date.fromisoformat(day);b=cp.rjson(e);ps=[str(r["symbol"]).upper()for r in b["members"]if r.get("symbol")];fr=isinstance(getattr(inp,"records",None),dict);ids=_cand_ids(inp,ps,dt)if fr else[f"{r['cik']:010d}"for r in b["members"]if r.get("cik")];g=_eval_1d(gu,inp,ids,dt,ps);d=[]
 for a in b["members"]:
  c=g.get(a["symbol"])
  if not(c and c["eligible"]):
   if c:a.update(gate_reason=c.get("exit_reason"),eligible=False)
   continue
  a.pop("gate_reason",None);a.update(score=round(c["score"],6),basis=c["basis"],why_zh=c["why_zh"],**{k:c[k]for k in("industry","name","currency","layer","eligible","flags","equity_capture")if k in c})
  for k,v in(("archetype",c.get("archetype")),("phase",c.get("phase")),("quarter",c.get("quarter")),*((f,None if(x:=cp.finite_float(c.get(f)))is None else round(x,4))for f in("yoy","gross_margin","shares_yoy")),("serenity_audit",c.get("serenity_audit")if isinstance(c.get("serenity_audit"),dict)else a.get("serenity_audit"))):
   if v is None:a.pop(k,None)
   else:a[k]=v
  d.append(a)
 by={r["symbol"]:r for r in d};d=[by[s]for s in _diversify(list(by),g,inp.cfg)];b["global_top20"]=[{**r,"rank":i}if "rank"in r else r for i,r in enumerate(d[:int(b.get("top_n")or inp.cfg["size"]["top_n"])],1)]
 dr,bw=cp.try_call(lambda:discovery_radar(g,set(ps),inp.cfg)),_bw_rows(g)
 if dr is not None and(fr or dr):b["discovery_radar"]=dr
 if bw:b["bottleneck_watchlist"]=bw
 if fr:b["global_coverage"]=_i(g,b["members"],inp)
 if not fr or dr is not None:b["numbers_asof"]=day
 b.update(generated_at=cp.utc_stamp(),atm_caps=_atm_caps(g));atomic_write(e,canon(b));return b
_atm_caps=lambda cand:{s:round(x,2)for s,c in cand.items()if(x:=cp.finite_float(c.get("atm_cap_pct")))is not None}
def global_top20_snapshot(inp,day):
 import global_universe as gu;dt=date.fromisoformat(day);a=_eval_1d(gu,inp,_cand_ids(inp,[],dt),dt,[]);d=[a[s]for s in _diversify([c["symbol"]for c in sorted((c for c in a.values()if c["eligible"]and c["ready"]),key=lambda c:rank_key(c,inp.cfg))],a,inp.cfg)];e=[{"rank":i,"symbol":c["symbol"],"name":c["name"],"market":c["market"],"currency":c.get("currency","USD"),"score":round(c["score"],6),"basis":c["basis"],"yoy":None if c.get("yoy")is None else round(float(c["yoy"]),4),"layer":c.get("layer"),"industry":c.get("industry"),"phase":c.get("phase"),"equity_capture":c.get("equity_capture","NONE"),"flags":c.get("flags",[]),"archetype":c.get("archetype"),"serenity_audit":c.get("serenity_audit"),"why_zh":c.get("why_zh","")}for i,c in enumerate(d[:int(inp.cfg["size"]["top_n"])],1)];f={}
 for c in a.values():
  if not c["eligible"]and(r:=c.get("exit_reason")):f[r]=f.get(r,0)+1
 b=[{"symbol":c["symbol"],"market":c["market"],"wait_reason":c.get("wait_reason")or c.get("exit_reason")}for c in sorted(a.values(),key=lambda x:(-x.get("score",0.0),x["symbol"]))if c.get("market")!="US"and(not c.get("ready")or not c.get("eligible"))][:40];return{"schema":"global-top20-serenity-v1","asof":day,"global_top20":e,"global_coverage":_i(a,e,inp),"rejected_summary":dict(sorted(f.items(),key=lambda kv:(-kv[1],kv[0]))),"waiting_global":b}
def seal_job(root,now,out=None):
 root,out=Path(root),out or Path(root);tw=root/"data"/"cache"/"tw_monthly_feeds"
 with Inputs(root,tw if tw.is_dir()else None)as c:
  if not(b:=[d for d in c.trading_days()if d<now.date().isoformat()]):return None
  (out/"data"/"cache").mkdir(parents=True,exist_ok=True)
  with __import__("ranking_write_policy")._locked(out/"data"/"cache"/"active_pool.lock"):
   lg=_q(out)["days"];a=max((x for x in lg if x<=b[-1]),default=None);e=a is not None and lg[a].get("model_version")==c.cfg["rotation"].get("model_version")
   if e and b[-1]<=a and(out/"data"/"cache"/POOL_FILE).is_file():return refresh_numbers(c,b[-1],out)
   r=None
   for d in([x for x in b[-2:]if x>a]if e and b[-1]>a else[b[-1]]):r=run_days(c,[d],out)[0]
   return r
analyze=lambda ledger,days:((a:={d:ledger["days"][d]["changes"]for d in days}),(b:=[s for s in sorted(set().union(*(set(ledger["days"][d]["order"])for d in days)))if(c:=[i for i,d in enumerate(days)if s in ledger["days"][d]["order"]])and any(s not in ledger["days"][days[i]]["order"]for i in range(c[0],c[-1]+1))]),{"changes_per_day":a,"max_day":max(a.values()),"total":sum(a.values()),"aba_flips":b})[-1]
def main(argv=None):
 if((ap:=argparse.ArgumentParser(description=__doc__.split("\n")[0])),ap.add_argument("job",choices=("seal","refresh","replay","global-top20")),ap.add_argument("--root",required=True,type=Path),[ap.add_argument(k,**kw)for k,kw in(("--out",{"type":Path}),("--day",{}),("--days",{}),("--tw-dir",{"type":Path}),("--bars-overlay",{"type":Path}))],(a:=ap.parse_args(argv)),(e:=(a.out or a.root)),(c:=(a.tw_dir or((a.root/"data"/"cache"/"tw_monthly_feeds")if(a.root/"data"/"cache"/"tw_monthly_feeds").is_dir()else None))),(a.job=="seal"))[-1]:b=seal_job(a.root,datetime.now(timezone.utc),e);print(json.dumps({"asof":(b or{}).get("asof")}));return 0
 with Inputs(a.root,c,bars_overlay=a.bars_overlay)as d:
  if((f:=(a.day or((td:=d.trading_days())and td[-1])or datetime.now(timezone.utc).date().isoformat())),(a.job!="replay"))[-1]:(print(json.dumps(global_top20_snapshot(d,f),ensure_ascii=False,indent=2))if a.job=="global-top20"else refresh_numbers(d,f,e));return 0
  if(not(a.days or a.day or td))or((b:=run_days(d,a.days.split(",")if a.days else[f],e)[0]),False)[-1]:return 1
 print(json.dumps({"asof":b["asof"],"members":len(b["members"]),"global_top20":len(b.get("global_top20",[])),"evicted":len(b["evicted"])}));return 0
import global_universe as t11;import bottleneck_top20_v3 as top;ACQUIREE_TAG,ACQ_SPEND_TAGS,NI_TAGS,OI_TAGS,CFO_TAGS,CAPEX_TAGS,CASH_TAGS,AR_TAGS,INV_TAGS,QUALITY_TAGS=cp.ACQUIREE_TAG,cp.ACQ_SPEND_TAGS,cp.NI_TAGS,cp.OI_TAGS,cp.CFO_TAGS,cp.CAPEX_TAGS,cp.CASH_TAGS,cp.AR_TAGS,cp.INV_TAGS,cp.QUALITY_TAGS;CAPEX_FALLBACK_TAGS=[("us-gaap","PaymentsToAcquireProductiveAssets")];IE_TAGS,STD_TAGS,LTD_TAGS,LTD_TOTAL_TAGS,STI_TAGS,RCF_TAGS,GW_TAGS,TA_TAGS,SBC_TAGS,DA_TAGS,AMORT_TAGS,DR_TAGS,EQ_TAGS,INTANG_TAGS=cp.IE_TAGS,cp.STD_TAGS,cp.LTD_TAGS,cp.LTD_TOTAL_TAGS,cp.STI_TAGS,cp.RCF_TAGS,cp.GW_TAGS,cp.TA_TAGS,cp.SBC_TAGS,cp.DA_TAGS,cp.AMORT_TAGS,cp.DR_TAGS,cp.EQ_TAGS,cp.INTANG_TAGS;_days,_near,_ttm,_fresh_ttm=(lambda row:(date.fromisoformat(row["end"])-date.fromisoformat(row["start"])).days),(lambda series,end,back_days:top._near(series,end,back_days)),cp.ttm_sum,(lambda series,end:cp.ttm_sum(series,end,125));period_consistent=lambda series,end,q:bool((c:=series.get(end))and(d:=_near(series,end,365))and q["period_days_min"]<=(a:=_days(c))<=q["period_days_max"]and q["period_days_min"]<=(b:=_days(d))<=q["period_days_max"]and abs(a-b)<=q["period_days_max_gap"]);revenue_increase=lambda series,end:(lambda now,ago:None if now is None or ago is None else now-ago)(_ttm(series,end),(_ttm(series,p["end"])if(p:=_near(series,end,365))else None));_n=lambda facts,tags,end,day,q,unit:(lambda floor:max(a)if(a:=[r["val"]for b,c in tags for r in((facts.get("facts")or{}).get(b,{}).get(c,{}).get("units")or{}).get(unit)or[]if isinstance(r.get("val"),(int,float))and floor<=str(r.get("end",""))<=end and str(r.get("filed","9"))<=day.isoformat()])else None)((date.fromisoformat(end)-timedelta(days=q["acquisition_window_days"])).isoformat());acquired_revenue,acquisition_spend,has_item_2_01=(lambda facts,end,day,q,unit="USD":_n(facts,(ACQUIREE_TAG,),end,day,q,unit)),(lambda facts,end,day,q,unit="USD":_n(facts,ACQ_SPEND_TAGS,end,day,q,unit)),(lambda k8,end,day,q:any("2.01"in str(a[1]).split(",")and(date.fromisoformat(end)-timedelta(days=q["acquisition_window_days"])).isoformat()<=str(a[0])<=day.isoformat()for a in(k8 or[])))
def _t(pit_u,end,d_iso,rev_ttm):
 for e in(cp.DR_SPLIT,*([[t]]for t in DR_TAGS)):
  c=a=0.0
  for h in e:
   for f,g in h:
    d={r["end"]:r for r in sorted(_j(pit_u,f,g),key=lambda r:str(r.get("filed")))if r.get("end")and not r.get("start")and str(r.get("filed")or "9999")<=d_iso and cp.finite_float(r.get("val"))is not None};b=cp.near_period(d,end,0,10)
    if i:=cp.near_period(d,b["end"],364)if b else None:
     c,a=c+float(b["val"]),a+float(i["val"]);break
  if a>=max(1_000_000.0,0.001*rev_ttm)and max(c,a)>=0.01*rev_ttm:
   return c/a-1.0,c
 return None
_prepay=lambda pit_u,end,d_iso,rev_ttm,metrics:{}if metrics.get("rpo_yoy")is not None or not cp.pos_float(rev_ttm)or not(x:=_t(pit_u,end,d_iso,float(rev_ttm)))else{"prepayment_yoy":x[0]}
def _order_flags(rpo_yoy,pit_u,end,d_iso,ttm,rev_yoy,near):
 x,a=(rpo_yoy,near("pq_rpo",cp.RPO_TAGS))if rpo_yoy is not None else(_t(pit_u,end,d_iso,ttm)if ttm>0 else None)or(None,None)
 if x is None or x<0.2:
  return[]
 return["PREPAYMENT_RPO_CONFIRMED"]+["ORDER_PREPAY_LEADING"]*(x-rev_yoy>=0.1 and(a or 0)>=0.02*ttm)
def _sloan_basis(ser,end,ni,cfo,ttm):
 def val(pk,tags):
  xs=[r["val"]for e,r in ser(pk,tags).items()if(0<=cp._day_ord(end)-cp._day_ord(e)<340 if ttm else e==end)];return sum(xs)if xs else None
 nd=val("pq_nid",cp.NI_DISC_TAGS);nc=_fresh_ttm(ser("pq_nic",cp.NI_CONT_TAGS),end)if ttm else(ser("pq_nic",cp.NI_CONT_TAGS).get(end)or{}).get("val")
 if nd is None and ni is not None and nc is not None:
  nd=ni-nc
 a=max(0,nd or 0)+max(0,val("pq_fvg",cp.FV_GAIN_TAGS)or 0)
 if ni is None or cfo is None or a<=0:
  return{"net_income":ni,"cfo":cfo}
 cd=val("pq_cfd",cp.CFO_DISC_TAGS)if(nd or 0)>0 else None;return{"net_income":ni-a,"cfo":cfo-(cd or 0),"sloan_cont_ops":True}
def _as(mb,facts,d_iso,inp,sym):
 sp=getattr(inp,"split_events",None)
 if mb[0]and(r:=top.split_adjusted_shares(t11.pit_facts_for(facts,d_iso,[*top.SHARES_TAGS,top.DILUTED_SHARES_TAG,*cp.SPLIT_TAGS]),mb[0]["quarter_end"],sp(sym,d_iso)if callable(sp)else()))[2]:
  mb[0].update(shares_yoy=r[0],shares_basis=r[1],shares_flags=r[2])
 return mb
def _y(sym):
 a=cp.stat_memo(ROOT/"config"/"option-adr-map-v1.json",_STAT_CACHE,8,__import__("build_price_shards").load_adr_map,{});return cp.pos_float((a.get(str(sym).upper())or{}).get("ratio"))
def _c4(x,px,fx,m,sym,*,is_fpi=False):
 sh,a=x.get("shares_eff"),None
 if not(px and sh and fx):
  return{}
 if is_fpi or m.get("basis_period")=="FPI_ANNUAL":
  a=_y(sym)
  if not a and not 0.02<=(m.get("revenue_ttm")or 0)*fx/(px*sh)<=25:
   return{"mcap_usd":None,"flags":["ADR_RATIO_UNVERIFIED"]}
 b=px*sh/(a or 1);nd=sum(x.get(k)or 0.0 for k in("short_term_debt","long_term_debt"))-sum(x.get(k)or 0.0 for k in("cash","short_term_investments"));return{"mcap_usd":b,"ev_usd":max(b+nd*fx,0.5*b),"gp_run_usd":None if x.get("gp_run")is None else x["gp_run"]*fx}
def _fpi_fuse(inp,sym,m,d,quality,qflags,k8,frec,cfg,*,is_fpi=False,u_fx=1.0,unit=None):
 fn=getattr(t11,"fpi_overlay",None)
 if(not is_fpi and m.get("basis_period")!="FPI_ANNUAL")or not callable(fn):
  return m,quality,qflags
 e={**m,"unit":unit,**({"revenue_ttm_usd":m["revenue_ttm"]*u_fx}if cp.pos_float(m.get("revenue_ttm"))and u_fx else{})};ov=fn(sym,e,d,inp)or{}
 if ov.get("mismatch"):
  return m,quality,[*qflags,"FPI_CROSS_SOURCE_MISMATCH"]
 om={k:v for k,v in(ov.get("metrics")or{}).items()if k not in("revenue_ttm","offerings_12m","late_notices_12m","shares_basis","shares_flags")and v is not None}
 if "shares_yoy"in m or "shares_yoy"in om:
  om["shares_yoy"]=max((float(x)for x in(m.get("shares_yoy"),om.get("shares_yoy"))if cp.finite_float(x)is not None),default=None)
 a=str(ov.get("quarter_end")or om.get("quarter_end")or "")
 if a and "quarter_end"not in om:
  om["quarter_end"]=a
 if a<=m["quarter_end"]and(m.get("revenue_yoy_prev")is not None or om.get("revenue_yoy_prev")is None):
  return m,quality,qflags
 b=check_filing_killers(k8,frec,d,cfg,periodic_filed=m.get("filed"),quarter_end=m.get("quarter_end"),periodic_form=m.get("form"))[0]or quality in("SHELL_OR_SPAC_SIC","NON_OPERATING_FINANCIAL_SIC","ACQUISITION_DRIVEN","DILUTION_BLOCK");fl=list(dict.fromkeys([*qflags,*(ov.get("flags")or()),"FPI_QUARTERLY_OVERLAY"]));c=not a or abs(cp._day_ord(a)-cp._day_ord(m["quarter_end"]))<=10;f={k:v for k,v in m.items()if k not in("basis_period","fresh_days")and(c or k in("cik","sic","shares_basis","shares_flags","rpo_yoy","offerings_12m","late_notices_12m"))};return{**f,**om},quality if b else ov.get("quality",quality),fl
def check_filing_killers(k8,filing_rec,day,cfg,*,periodic_filed=None,quarter_end=None,periodic_form=None):
 for b in((e:=(cfg.get("gates")or{})),((c:=day.isoformat()),(f:=(day-timedelta(days=int(e.get("killer_window_days",365)))).isoformat())),((h:=set(e.get("k8_killer_items")or("1.03","2.04","3.01","4.02"))),(m:=set(e.get("k8_warning_items")or("4.01","2.06"))),(a:=[])),((b for i in(k8 or())if((b:=i),(not(not isinstance(b,(list,tuple))or len(b)<2 or len(n:=str(b[0]))!=10 or not(f<=n<=c))))[-1])))[-1]:
  for g in(i.strip()for i in str(b[1]).split(",")if i.strip()):
   if(g in h)or([((d:=q),(l:=p),((a.append(l)if(g==d and g in m and l not in a)else None),None)[-1])[-1]for(q,p)in((("4.01","AUDITOR_CHANGE_8K_401"),("2.06","IMPAIRMENT_8K_206")))],False)[-1]:return f"THESIS_KILLER_8K_{g.replace('.', '_')}",a
 for b in((k:=(filing_rec if isinstance(filing_rec,dict)else{})),((b for i in(k.get("kl")or())if((b:=i),(not(not isinstance(b,(list,tuple))or len(b)<2 or not(f<=str(b[1])<=c))))[-1])))[-1]:
  if((d:=str(b[0])),(d=="DELISTING_OR_DEREGISTRATION"and e.get("block_delisting_forms",True)))[-1]:return "DELISTING_OR_DEREGISTRATION",a
  if d=="LATE_FILING_NOTICE"and e.get("block_late_filings",True):
   j=b[3]if len(b)>3 else None;o=len({__import__("global_universe").nt_key(str(r[2])if len(r)>2 else "",r[4]if len(r)>4 else None,str(r[1]))for r in k.get("kl")or()if isinstance(r,(list,tuple))and len(r)>=2 and str(r[0])==d and f<=str(r[1])<=c});nf,pf=str(b[2]if len(b)>2 else "").upper(),str(periodic_form or "").upper()
   if not j and o<2 and periodic_filed and str(b[1])<=str(periodic_filed)<=c and(nd:=cp.parse_iso_day(str(b[1])))is not None and(qd:=cp.parse_iso_day(str(quarter_end or "")))is not None and 0<=(nd-qd).days<=120 and(pf.startswith(("10-K","20-F","40-F"))if("K"in nf or "20-F"in nf or "40-F"in nf)else pf.startswith(("10-Q","10-K","20-F","40-F"))):j=str(periodic_filed)
   if o>=2 or not j or str(j)>c:return "LATE_FILING_NOTICE",a
  if d in("BANKRUPTCY","DEBT_ACCELERATION","LISTING_DEFICIENCY","NON_RELIANCE_ON_FINANCIALS"):return f"THESIS_KILLER_{d}",a
 return("TOXIC_FINANCING",a)if(e.get("block_toxic_financing",True)and isinstance(tx:=(k.get("atm")or{}).get("tx")if isinstance(k.get("atm"),dict)else None,(list,tuple))and len(tx)>=3 and f<=str(tx[0])<=c and tx[2])else(None,a)
_c=lambda rows,end:(e["val"]/c[-1]["val"]-1.0)if len(rows)>=2 and(a:=cp.parse_iso_day(end))is not None and(e:=next((r for r in reversed(rows)if(d:=cp.parse_iso_day(r.get("end")))is not None and abs((d-a).days)<=15),None))and cp.pos_float(e.get("val"))is not None and(b:=date.fromisoformat(e["end"]))and(c:=[r for r in rows if(d:=cp.parse_iso_day(r.get("end")))is not None and abs((b-d).days-365)<=20 and cp.pos_float(r.get("val"))is not None])else None;_a=lambda rows,end:float(b[-1]["val"])if rows and(a:=cp.parse_iso_day(end))is not None and(b:=[r for r in rows if(d:=cp.parse_iso_day(r.get("end")))is not None and-15<=(a-d).days<=120 and cp.finite_float(r.get("val"))is not None])else None;_m=lambda pit,target_unit:pit if not target_unit else{**pit,"facts":{c:d for c,a in(pit.get("facts")or{}).items()if(d:={n:{**b,"units":{target_unit:u[target_unit]}}for n,b in(a or{}).items()if target_unit in(u:=(b or{}).get("units")or{})})}};_j=lambda pit,tax,tag:[r for a in((((pit.get("facts")or{}).get(tax)or{}).get(tag)or{}).get("units")or{}).values()for r in a];_ai=lambda facts,filed,end:None if not end else((qs:=_at({},t11.pit_facts_for(facts,filed,(*CAPEX_TAGS,*CAPEX_FALLBACK_TAGS)),end,"cap_s",CAPEX_TAGS)),(c1:=_fresh_ttm(qs,end)),(p:=top._near(qs,end,364)),(c0:=_ttm(qs,p["end"])if p else None),(abs(c1)/abs(c0)-1.0 if c1 is not None and c0 else None))[-1];_recent=lambda pit,tags,floor:((d:={}),[(([d.setdefault(a,{}).__setitem__(b,f)for f in[{"units":{u:[r for r in c if str(r.get("end",""))>=floor]for u,c in(e.get("units")or{}).items()}}]]if(e:=((pit.get("facts")or{}).get(a)or{}).get(b))else None),None)[-1]for a,b in tags],{"facts":d})[-1]
def _at(memo,pit_u,end,pk,tags,inst=False,recent=False):
 if pk not in memo:
  for tg in((tags,CAPEX_FALLBACK_TAGS)if tags is CAPEX_TAGS else(tags,)):
   if(s:=(top._instant_series if inst else top._quarter_series)(_recent(pit_u,tg,(date.fromisoformat(end)-timedelta(days=800)).isoformat())if recent else pit_u,tg)[1]):break
  memo[pk]=s
 return memo[pk]
def check(facts,metrics,k8,day,cfg,acq_facts=None,*,rev_series=None,fx_rates=None,filing_rec=None,sic=None,has_verified_layer=False,pre=None,text="",pit_conn=None,_fx_deflated=False):
 import global_universe as gu;q,c=cfg["quality"],[]
 if sic:
  ap=str(sic).strip()
  if ap in set(q.get("excluded_shell_sics")or()):return "SHELL_OR_SPAC_SIC",c
  if gu.non_operating_financial(ap,text,q)or(ap=="6199"and not has_verified_layer):return "NON_OPERATING_FINANCIAL_SIC",c
 an,af=check_filing_killers(k8,filing_rec,day,cfg,periodic_filed=metrics.get("filed"),quarter_end=metrics.get("quarter_end"),periodic_form=metrics.get("form"))
 if an:return an,c
 bb=(pre or{}).get("pit")or t11.pit_facts_for(facts,day.isoformat(),QUALITY_TAGS);h=rev_series if rev_series is not None else top._quarter_series(bb,top.REVENUE_TAGS)[1];k=metrics["quarter_end"];p=(h.get(k)or{}).get("unit");ab=1.0
 if p is not None and p!="USD":
  ak=cp.pos_float((fx_rates or{}).get(p))
  if ak is None and pit_conn is not None:ak=gu.spot_fx_usd(pit_conn,p,day.isoformat(),fallback=fx_rates)[0]
  if ak is None:return "REVENUE_UNIT_NON_USD",c
  ab=ak
 u=metrics.get("revenue_ttm")
 if u is None:return "REVENUE_TTM_BELOW_MIN",c
 a8=u*ab<q["revenue_ttm_min_usd"]
 if not _fx_deflated and p is not None and p!="USD"and pit_conn is not None:
  bi,bo=_deflate_sec_fx(metrics,h,p,day,pit_conn,fx_rates)
  if bo:metrics=bi;c.append("FX_DEVALUATION_DEFLATED")
 m,a4=metrics.get("revenue_yoy"),metrics.get("revenue_yoy_prev");i_y,i_p,i_acc,i_gm=q.get("inflection_bridge_min")or(9.0,9.0,9.0,9.0)
 if m is None or a4 is None or m<q["yoy_confirm_min"]:return "YOY_NOT_CONFIRMED_2Q",c
 a1=isinstance(pre,dict)and pre.get("pit_u")is not None and pre.get("unit")==p;n,bh=(pre["pit_u"],pre)if a1 else(_m(bb,p),{});l=lambda pk,tags,inst=False,recent=False:_at(bh,n,k,pk,tags,inst,recent)
 if a4<q["yoy_confirm_min"]:
  g0,gc0=cp.finite_float(metrics.get("gross_margin")),cp.finite_float(metrics.get("gross_margin_change"));oi0,cf0=_fresh_ttm(l("oi_s",OI_TAGS,recent=True),k),_fresh_ttm(l("cfo_s",CFO_TAGS),k);ok_c=(oi0 or 0.0)>0 or(cf0 or 0.0)>0 or(cp.finite_float(metrics.get("rpo_yoy"))or 0.0)>=0.20;es0=None if has_verified_layer and str(sic or "").strip()=="6199"else sic
  if not(ok_c and gc0 is not None and gc0>=i_gm and((m>=i_y and a4>=i_p and m-a4>=i_acc)or(m>=0.75 and a4>=-0.35 and m-a4>=0.60 and g0 is not None and g0>=0.35))and t11.sa.classify_archetype("",es0,text,{"gross_margin":g0})["archetype"]!="ENERGY_COMMODITY_CYCLICAL"):return "YOY_NOT_CONFIRMED_2Q",c
  c.append("INFLECTION_BRIDGE_CONFIRMED")
 if not period_consistent(h,k,q):return "PERIOD_LENGTH_MISMATCH",c
 a0,o=(lambda pk,tags:_fresh_ttm(l(pk,tags,recent=True),k)),(lambda pk,tags,mk=None,recent=True:v if mk and(v:=cp.finite_float(metrics.get(mk)))is not None else _a(l(pk,tags,True,recent),k));be=_ttm(h,k)is None
 def fttm(s,tags):
  if(v:=_fresh_ttm(s,k))is not None or not be or not s or not 0<=cp._day_ord(k)-cp._day_ord(max(s))<=125:return v
  return next((x for t,g in tags if(x:=cp.ltm_from_ytd(n,f"{t}:{g}",s,signed=True))is not None),None)
 aa=l("pq_gp",top.GROSS_TAGS);z=fttm(aa,top.GROSS_TAGS);ar=_h(aa,h,l("pq_cost",top.COST_TAGS));w,al=fttm(ar,top.GROSS_TAGS),fttm(l("ni_s",NI_TAGS,recent=True),NI_TAGS)
 for bg,bc in((al,q["net_income_to_revenue_max"]),(z if z is not None else w,q["gross_profit_to_revenue_max"])):
  if bg is not None and bg>bc*u:return "REVENUE_CONCEPT_PARTIAL",c
 if w is not None and w*ab<=float(q.get("gross_profit_min_usd",0.0)):return "GROSS_PROFIT_NONPOSITIVE",c
 if w is None and(bl:=cp.finite_float(metrics.get("gross_margin")))is not None and bl<=0:return "GROSS_PROFIT_NONPOSITIVE",c
 if(ae:=metrics.get("gross_margin_change"))is not None and ae<=float(q.get("gross_margin_collapse_max",-0.10)):return "SEVERE_MARGIN_COLLAPSE",c
 ai,ad=(acq_facts()if callable(acq_facts)else acq_facts)or bb,p or "USD";j,ah=acquired_revenue(ai,k,day,q,ad),revenue_increase(h,k)
 if ah is None and be and j is not None and j>0:
  bn=max((r for t,g in top.REVENUE_TAGS for r in _j(n,t,g)if r.get("start")and 350<=_days(r)<=385 and r["end"]<k and cp.finite_float(r.get("val"))is not None),key=lambda r:(r["end"],r["filed"]),default=None)
  if bn is None or j>=0.5*u:return "ACQUISITION_DRIVEN",c
  ah=u-bn["val"]
 if j is not None and ah is not None and ah>0 and j/ah>q["acquisition_share_max"]:return "ACQUISITION_DRIVEN",c
 a6=sorted(e for e in h if e<=k)[-5:];c.append("REVENUE_STEP_CHANGE")if any(h[a]["val"]>0 and h[b]["val"]/h[a]["val"]-1>=q["step_change_qoq"]for a,b in zip(a6,a6[1:]))else None;ao=acquisition_spend(ai,k,day,q,ad)if j is None else None;c.append("ACQUISITION_UNQUANTIFIED")if(j is None and(has_item_2_01(k8,k,day,q)or(ao is not None and u>0 and ao>q.get("acquisition_spend_ttm_ratio",0.1)*u)))else(c.append("ACQUISITION_UNKNOWN")if(j is None and not k8)else None);c.append("GROSS_MARGIN_CONTRACTING")if(ae is not None and ae<=float(q.get("gross_margin_contract_flag",-0.03)))else None;aq,bf=l("oi_s",OI_TAGS,recent=True),l("cfo_s",CFO_TAGS);i,f=fttm(aq,OI_TAGS),fttm(bf,CFO_TAGS)
 if be and w is None and i is None and al is None and f is None:return "REVENUE_CONCEPT_PARTIAL",c
 if i is not None and i<0 and f is not None and f<0 and(cv:=o("cash_i",CASH_TAGS,"cash"))is not None and cv>=0 and 4.0*cv/abs(f)<float(q.get("funding_runway_min_quarters",4.0)):return "FUNDING_RUNWAY_CRITICAL",c
 a5=fttm(l("pq_fl",cp.FL_TAGS),cp.FL_TAGS);y=max(0.0,abs(a5)-0.05*u)if(a5 is not None and u and u>0)else 0.0
 if y>0:c.append("FINANCE_LEASE_CAPEX_DEDUCTED")
 if f is not None and((bq:=fttm(l("cap_s",CAPEX_TAGS),CAPEX_TAGS))is not None or y>0)and t11.fcf_burn_unfunded(f-abs(bq or 0.0)-y,u,o("cash_i",CASH_TAGS,"cash")):return "SEVERE_FCF_BURN_UNFUNDED",c
 pe=_near(h,k,365);pr=_ttm(h,pe["end"])if pe else None;mg=lambda s,at,rev:v/rev if rev and rev>0 and(v:=_fresh_ttm(s,at))is not None else None;gm,bd,om,a2=mg(ar,k,u),mg(ar,pe and pe["end"],pr),mg(aq,k,u),mg(aq,pe and pe["end"],pr)
 if i is not None:
  c.append("OPERATING_LEVERAGE_CONFIRMED")if(i>0 and m>=0.20 and a2 is not None and(a2<=0 or om-a2>=0.01))else None;c.append("CASH_CONVERSION_WEAK")if(i>0 and f is not None and f<0)else None
  if(ie:=abs(v if(v:=cp.finite_float(metrics.get("interest_expense")))is not None else a0("pq_ie",IE_TAGS)or 0.0))>0 and i<(wk:=float(q.get("interest_coverage_weak_max",2.0)))*ie and(cv:=o("cash_i",CASH_TAGS,"cash"))is not None and cv>=0:
   st=o("pq_std",STD_TAGS,"short_term_debt");lt,bj=cp.ltd_resolve(o("pq_ltd",LTD_TAGS,"long_term_debt"),o("pq_ltdt",LTD_TOTAL_TAGS),st),cv+((o("pq_sti",STI_TAGS)if _a(_j(n,*CASH_TAGS[0]),k)is not None else None)or 0.0);nd=None if st is None and lt is None else(st or 0.0)+(lt or 0.0)-bj;da,am,ay=(v-i if(v:=cp.finite_float(metrics.get("ebitda_ttm")))is not None else abs(_fresh_ttm(l("pq_da",DA_TAGS),k)or 0.0)),abs(_fresh_ttm(l("pq_am",AMORT_TAGS),k)or 0.0),_fresh_ttm(ax:=l("cap_s",CAPEX_TAGS),k);ac=da-am if da>=am else da;a7=abs(ay)if ay is not None else max(ac,0.0)if ax else 0.0;aw=max(i+am,i+da-(0.0 if ay is None and not ax else min(ac,a7)),-1e30 if f is None else f-a7);c.append("SCHEMA_V1_NO_AMORT")if(isinstance(facts,dict)and type(pv:=facts.get("pit_version"))is int and pv<2 and am==0.0)else None
   if(i<=0 and(ag:=bj+(o("pq_rcf",RCF_TAGS)or 0.0))>=-1e30 and((st is not None and st>ag+max(f or 0.0,0.0))or(aw<ie and nd is not None and nd>float(q.get("distress_net_debt_to_oi",4.0))*max(aw,0.0)and ag<2.0*ie)))or(0<i and aw<ie and nd is not None and nd>float(q.get("distress_net_debt_to_oi",4.0))*aw):return "INTEREST_COVERAGE_DISTRESSED",c
   c.append("INTEREST_COVERAGE_WEAK")if(aw<wk*ie and nd is not None and nd>0)else None
 c.append("FCF_POSITIVE_CONFIRMED")if(f is not None and f>0 and((ay:=_fresh_ttm(l("cap_s",CAPEX_TAGS),k))is not None or y>0)and((a9:=_fresh_ttm(ba:=l("pq_sbc",SBC_TAGS,recent=False),k))is not None or not ba)and(au:=f-abs(ay or 0.0)-y)-abs(a9 or 0.0)>0 and au<=u)else None;c+=_order_flags(metrics.get("rpo_yoy"),n,k,day.isoformat(),u,m,o);az,aj=(_c(l(pk,a,True,True),k)for pk,a in(("ar_i",AR_TAGS),("inv_i",INV_TAGS)));av=lambda rows:(lambda cur:float(cur["val"])-float(b[-1]["val"])if cur and(b:=[r for r in rows if(d:=cp.parse_iso_day(r.get("end")))is not None and abs((date.fromisoformat(cur["end"])-d).days-365)<=20 and cp.finite_float(r.get("val"))is not None and float(r["val"])>=0.0])else 0.0)(next((r for r in reversed(rows)if(d:=cp.parse_iso_day(r.get("end")))is not None and(a:=cp.parse_iso_day(k))is not None and abs((d-a).days)<=15 and cp.finite_float(r.get("val"))is not None),None));c+=[bp for iy,bm,bp in((az,"receivables_outpacing_gap","RECEIVABLES_OUTPACING_REVENUE"),(aj,"inventory_outpacing_gap","INVENTORY_OUTPACING_REVENUE"))if iy is not None and t11.sa._wcr(iy,m)>float(q.get(bm,0.25))];c.append("WORKING_CAPITAL_STRESS")if("CASH_CONVERSION_WEAK"in c and None not in(az,aj)and min(az,aj)>m and((a3:=max(0.0,av(l("pq_dr",DR_TAGS,True,True)))*(0.5 if((cp.finite_float(metrics.get("intangibles_ex_gw_delta"))or 0.0)>0.0 or av(l("pq_ixg",INTANG_TAGS,True,True))>0.0 or av(l("pq_gw",GW_TAGS,True,True))>0.0)else 1.0))<=0 or av(l("ar_i",AR_TAGS,True,True))+av(l("inv_i",INV_TAGS,True,True))>a3))else None;c.append("LOW_MARGIN_GROWTH_DRAG")if(gm is not None and bd is not None and gm<float(q.get("thin_gross_margin_max",0.15))and gm<bd*(1.0-float(q.get("gross_margin_shrink_rel",0.10))))else None;(((ta:=o("pq_ta",TA_TAGS)),(gy:=_c(l("pq_gw",GW_TAGS,True,True),k)),(bk:=float(q.get("goodwill_bloat_ratio",0.45)))),(c.append("GOODWILL_ROLLUP_STRESS")if((ta is not None and ta>0 and gw/ta>bk)or(gy is not None and ah is not None and ah>0 and(gw-gw/(1.0+gy))/ah>bk))else None))if(any(a is not None and b is not None and a<b for a,b in((gm,bd),(om,a2)))and(gw:=o("pq_gw",GW_TAGS))is not None and gw>0)else None;c.extend(wf for wf in af if wf not in c);return("REVENUE_TTM_BELOW_MIN"if a8 else None),c
_z=(check,_v5_extra_metrics,gate_reason,equity_capture_severity)
if __name__=="__main__":raise SystemExit(main())
