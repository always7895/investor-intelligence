from __future__ import annotations
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
for _p in(ROOT/"scripts",ROOT/"tests"):
 if str(_p)not in sys.path:sys.path.insert(0,str(_p))
import contextlib,html,io,json,os,time;from unittest import mock;from datetime import date;from urllib.error import HTTPError;from urllib.parse import urlsplit;import pytest;import global_free_sources as g
def fake(routes,calls):
 def fetch(url):
  calls.append(url);a=next((v for k,v in routes.items()if k in url),HTTPError(url,404,"nf",None,None));a=next(a)if hasattr(a,"__next__")else a
  if isinstance(a,Exception):raise a
  return a if isinstance(a,bytes)else json.dumps(a).encode()
 return fetch
def chain(symbol,routes,calls=None,**kw):return g.fetch_global_options_chain(symbol,fetch_fn=fake(routes,[]if calls is None else calls),**kw)
def test_p_0():
 for b in g.SRC.values():assert{"ttl_seconds","license","delay_label","authority_rank","urls"}<=set(b);assert all(urlsplit(u).scheme=="https"and urlsplit(u).hostname in g.ALLOWED for u in b["urls"].values())
 a=json.dumps(g.CFG).lower();assert "cboe"not in a and "stooq"not in a;assert g._assert_allowed_host("https://api.gleif.org/api/v1/lei-records")=="api.gleif.org"
 for c in("http://api.gleif.org/","https://127.0.0.1/","https://localhost/","https://[::1]/","https://evil.example.com/","https://api.gleif.org:8443/","https://u@api.gleif.org/"):
  with pytest.raises(ValueError):g._assert_allowed_host(c)
def test_p_1(tmp_path):b,tw,d=[],lambda**kv:[{"Code":"2330",**kv}],lambda**kv:[{"SecuritiesCompanyCode":"5274",**kv}];c={"t187ap03_L":tw(**{"公司簡稱":"台積電"}),"BWIBBU_ALL":tw(PEratio="23.00"),"t187ap17_L":tw(**{"毛利率(%)":"66.79"}),"STOCK_DAY_ALL":tw(ClosingPrice="2,260.00")+[{"Code":"2059","Name":"川湖","ClosingPrice":"--"}],"t187ap05_L":tw(**{"營業收入-去年同月增減(%)":"59.7"}),"MI_MARGN":tw(**{"融資今日餘額":"26601"}),"T86":{"fields":["證券代號","三大法人買賣超股數"],"data":[["2330","1,234,567"]]},"mopsfin_t187ap03_O":d(CompanyAbbreviation="信驊"),"peratio_analysis":d(PriceEarningRatio="78.18"),"mopsfin_t187ap06_O_ci":d(**{"營業收入":"1000","營業毛利（毛損）":"702.3","本期淨利（淨損）":"445.7"})};e=g.fetch_taiwan_full_market(cache_dir=tmp_path,fetch_fn=fake(c,b));t,a,r=e["2330.TW"],e["5274.TWO"],e["2059.TW"];assert[t[k]for k in("name_zh","close","pe","rev_yoy_pct","gm_pct","margin_bal","inst_net_shares","cash")]==["台積電",2260.0,23.0,59.7,66.79,26601.0,1234567.0,None];assert[a[k]for k in("name_zh","pe","gm_pct","om_pct","nm_pct","inst_net_shares")]==["信驊",78.18,70.23,None,44.57,None];assert "institutional"in a["source_meta"]["failed_roles"]and(r["name_zh"],r["close"])==("川湖",None)and len(b)==16
def test_p_2():b=lambda cp,sess="一般",c="TXO":{"Contract":c,"ContractMonth(Week)":"202612","StrikePrice":"23000","CallPut":cp,"Close":"-","Volume":"10","OpenInterest":"300","TradingSession":sess};tw=chain("^TWII",{"MarketReportOpt":[b("買權"),b("賣權"),b("買權","盤後"),b("買權",c="CDO")]});assert tw["ok"]and len(tw["contracts"])==2 and tw["call_put_oi_ratio"]==1.0 and tw["contracts"][0]["price"]is None;e=lambda t,px,oi:{"chainType":t,"dateExpiry":"2026-12-17","priceExercise":23,"priceLast":px,"volume":8,"openInterest":oi};f=[{"exerciseGroups":[{"call":e("Call",33.6,200),"put":e("Put",0,100)}]}];au=chain("BHP.AX",{"/BHP/options":{"data":{"expiryGroups":{"items":f}}}});assert(au["ok"],au["currency"],au["call_put_oi_ratio"],au["contracts"][1]["price"])==(True,"AUD",2.0,None);h="30DEC26   335.00 C   10.00 11.00 9.00 10.50 -1.00 35 512 287 -39\r\n30DEC26   335.00 P   1 1 1 11.00 N/A 30 40 100 2";d=f"CLASS TCH - TENCENT HOLDINGS LTD   CLOSING PRICE HK$ 334.400\r\n\r\n{h}\r\n\r\nCLASS XYZ - OTHER\r\n".encode();a=[];hk=chain("0700.HK",{"dqe261204":d},a,asof_date=date(2026,12,6));assert[u[-10:-4]for u in a]==["261204"]and(hk["spot"],hk["atm_iv"],hk["implied_move_pct"])==(334.4,0.325,6.43);i={"call":{"expiry_date":"2026-12-11","strike_price":248,"last_price":21.8,"volume":75,"open_interest":10,"volatility":32.0}};ca=chain("RY.TO",{"m-x.ca":f"<tr data-row='{html.escape(json.dumps(i))}'>".encode()});assert ca["ok"]and ca["contracts"][0]["iv"]==0.32 and ca["exchange"]=="MX"
def test_p_3():d=lambda p:{"strike":360.0,"lastPrice":p,"volume":5,"openInterest":9,"impliedVolatility":0.4,"expiration":1796947200};e={"optionChain":{"result":[{"quote":{"regularMarketPrice":358.4},"options":[{"calls":[d(7.0)],"puts":[d(9.0)]}]}]}};a=[];b=chain("TSM",{"getcrumb":b"abc","/options/TSM":iter([HTTPError("u",401,"x",None,None),e])},a);assert b["ok"]and b["source_id"]=="yahoo_options"and(b["atm_iv"],b["implied_move_pct"])==(0.4,4.46);assert sum("getcrumb"in u for u in a)==2 and a[-1].endswith("crumb=abc")and b["expirations"]==["2026-12-11"];c=chain("TSM",{"getcrumb":b"abc","/options/TSM":HTTPError("u",500,"x",None,None),"api.nasdaq.com":b"not json"});assert not c["ok"]and "yahoo_options:"in c["reason"]and "nasdaq_us_options:"in c["reason"]and c["contracts"]==[];assert "INSTRUMENT_ID_REQUIRED"in chain("ERIC-B.ST",{})["reason"]and not chain("BHP.AX",{"/BHP/":{"data":{}}})["ok"]
def test_p_4(tmp_path):a=lambda px:{"chart":{"result":[{"meta":{"regularMarketPrice":px,"regularMarketTime":1796418901}}]}};b={"frankfurter":{"date":"2026-12-04","rates":{"EUR":0.92584}},"id=DGS10":b"date,DGS10\n2026-12-03,4.10\n2026-12-04,.\n","id=T10Y2Y":b"d,v\n2026-12-04,0.55\n","id=BAML":b"d,v\n2026-12-04,2.95\n","%5EIRX":a(4.25),"%5EVIX":a(21.67),"%5ETNX":a(4.2),"TWD%3DX":a(31.5)};m=g.fetch_fx_and_macro(cache_dir=tmp_path,fetch_fn=fake(b,[]));assert(m["risk_free_rate"],m["vix"],m["tnx_10y"],m["hy_spread"],m["yield_curve_2s10s"])==(0.0425,21.67,4.2,2.95,0.55);assert m["fx_usd_rates"]=={"USD":1.0,"EUR":0.92584,"TWD":31.5}and m["asof"]=="2026-12-04";assert list(m["source_meta"]["errors"])==["DTB3"]and m["source_meta"]["dates"]["DGS10"]=="2026-12-03";c=g.compute_adr_parity(2260,"TWD",358.41,5,m["fx_usd_rates"]);assert(c["valid"],c["implied_adr_usd"],c["spread_pct"])==(True,358.7302,-0.0892);assert not g.compute_adr_parity(2260,"TWD",358.41,0,{})["valid"]and not g.compute_adr_parity(None,"JPY",1,1,{"JPY":150})["valid"]
def test_p_5(tmp_path):
 a,b=[],{"/BHP/":{"data":{"expiryGroups":{"items":[]}}}}
 for _ in range(2):chain("BHP.AX",b,a,cache_dir=tmp_path)
 assert len(a)==1;[os.utime(p,(time.time()-10_000,)*2)for p in tmp_path.iterdir()];chain("BHP.AX",b,a,cache_dir=tmp_path);assert len(a)==2
def test_p_6(monkeypatch):
 assert g.SRC["taifex_options"]["ids"]["2330.TW"]=="CDO"and g.ROUTES[".TW"]=="taifex_options";f=lambda c:{"Contract":c,"ContractMonth(Week)":"202612","StrikePrice":"1000","CallPut":"買權","Close":"12","Volume":"1","OpenInterest":"5","TradingSession":"一般"};b=chain("2330.TW",{"MarketReportOpt":[f("CDO"),f("TXO")]});assert b["ok"]and b["currency"]=="TWD"and[c["strike"]for c in b["contracts"]]==[1000.0];a=[];monkeypatch.setattr(g._OPENER,"open",lambda req,timeout:a.append(req)or io.BytesIO(b"{}"));monkeypatch.setenv("SEC_CONTACT_EMAIL","research@example.com");monkeypatch.delenv("SEC_USER_AGENT",raising=False)
 for h in("https://zh.wikipedia.org/w/api.php","https://www.sec.gov/files/company_tickers_exchange.json","https://api.gleif.org/api/v1/x"):assert g._http_get(h)==b"{}"
 e,i,d=(r.get_header("User-agent")for r in a);assert e==g.CFG["user_agents"]["zh.wikipedia.org"]and "research@example.com"in i and d==g._HEADERS["User-Agent"]
def test_ce149_7():
 import inspect;import build_identity_shards as shards;import industry_rotation as ir
 def binding(qid,ticker,en,tw=None):
  t={"ex":{"value":f"http://www.wikidata.org/entity/{qid}"},"ticker":{"value":ticker},"en":{"value":en}};return{**t,"tw":{"value":tw}}if tw else t
 p=[binding(o,f"W{i}",f"Co {o} {i}")for o in shards.WIKIDATA_VENUES for i in range(60)];s=[binding("Q171240","bad ticker!","Bad"),binding("Q171240","NONAME",""),binding("Q999","OTHER","Unknown exchange"),"junk",{"ex":1}];l=[binding("Q171240","vod","Vodafone Group","沃達豐"),binding("Q171240","VOD","Vodafone Group plc")];c=shards.parse_feed(shards.WIKIDATA_FEED,json.dumps({"results":{"bindings":p+s+l}}).encode());assert len(c)==9*60+1>=shards.MINIMUM_ROWS[shards.WIKIDATA_FEED]and shards.WIKIDATA_FEED in shards.OPTIONAL_FEEDS;assert{r[1]for r in c}=={"LSE","IDX","SET","BURSA","TASE","TADAWUL","GPW","BME","JSE"};assert next(r for r in c if r[0]=="VOD")==["VOD","LSE","UK","United Kingdom","Vodafone Group","沃達豐","COMMON_STOCK","GBX"]
 with pytest.raises(Exception):
  shards.parse_feed(shards.WIKIDATA_FEED,b"<html>rate limited</html>")
 with pytest.raises(shards.IdentityShardError,match="IDENTITY_WIKIDATA_SCHEMA"):
  shards.parse_feed(shards.WIKIDATA_FEED,json.dumps({"results":{}}).encode())
 f=({"id":"lse-main-market","rows":1},[["VOD","LSE","UK","United Kingdom","VODAFONE GROUP PLC",None,"COMMON_STOCK","GBX"]]);d=shards.wikidata_fill_only([({"id":shards.WIKIDATA_FEED,"rows":len(c)},c),f]);assert d[0]==f and d[1][0]["rows"]==len(c)-1 and all(r[0]!="VOD" for r in d[1][1]);a=b'Date,"1 Mo","2 Yr","10 Yr","30 Yr"\n12/11/2026,4.29,4.74,4.88,5.26\n12/10/2026,4.29,4.78,4.93,5.30\n';assert ir.parse_treasury_yield_curve_csv(a)=={"date":"2026-12-11","y2":4.74,"y10":4.88,"y30":5.26,"spread_10y_2y_bps":14.0,"source":"home.treasury.gov daily par yield curve"};assert ir.parse_treasury_yield_curve_csv(a,date(2026,12,10))["spread_10y_2y_bps"]==15.0
 for q,m in((b"<html>maintenance</html>",None),(b"Date,2 Yr\n12/11/2026,4.7\n",None),(b'Date,"2 Yr","10 Yr","30 Yr"\n12/11/2026,x,4.8,5\n',None),(a,date(2026,12,9))):
  with pytest.raises(ValueError):
   ir.parse_treasury_yield_curve_csv(q,m)
 k,h=[],{"2025":a.replace(b"2026",b"2025").replace(b"12/11",b"12/31"),"2026":b'Date,"2 Yr","10 Yr","30 Yr"\n'}
 def opener(url):
  k.append(url);t=h[url.split("/all?")[0][-4:]];return lambda*_a,**_k:contextlib.nullcontext(io.BytesIO(t))
 with mock.patch.object(ir.cp,"opener_for",opener),mock.patch.object(ir.cp,"read_bounded_stream",lambda r,_n:r.read()):
  assert ir.fetch_treasury_yields(date(2026,1,1))["date"]=="2025-12-31"and len(k)==2;h["2025"]=b"<html>down</html>";assert ir.fetch_treasury_yields(date(2026,1,1))is None
 assert "treasury"not in inspect.getsource(ir.rank_companies)and "treasury"not in str(inspect.signature(ir.build_rotation));b={"twse_attention":json.dumps([{"Code":"2330","Name":"TSMC"},{"Code":"","Name":""}]).encode(),"twse_disposition":json.dumps([{"Code":"2330"}]).encode(),"tpex_attention":json.dumps([{"SecuritiesCompanyCode":"1591"}]).encode(),"tpex_disposition":json.dumps([{"SecuritiesCompanyCode":"8155"}]).encode(),};assert g.parse_tw_regulatory_notices(b)=={"2330.TW":{"attention":True,"disposition":True},"1591.TWO":{"attention":True,"disposition":False},"8155.TWO":{"attention":False,"disposition":True}}
 for j in(b"",b"<html>busy</html>",b'{"error": 1}',b'["x"]'):
  with pytest.raises(Exception):
   g.parse_tw_regulatory_notices({**b,"tpex_disposition":j})
 e={urlsplit(u).path:b[n]for n,u in g.SRC["tw_regulatory"]["urls"].items()};assert g.fetch_tw_regulatory_notices(cache_dir=None,fetch_fn=fake(e,[]))["8155.TWO"]["disposition"]is True;assert g.fetch_tw_regulatory_notices(cache_dir=None,fetch_fn=fake({"tpex_disposal":b"<html/>",**e},[]))is None
def test_p_8():
 import build_identity_shards as shards;import core_primitives as cp;import industry_rotation as ir;b=lambda qid,t,en:{"ex":{"value":f"http://www.wikidata.org/entity/{qid}"},"ticker":{"value":t},"en":{"value":en}}
 with pytest.raises(shards.IdentityShardError,match="IDENTITY_WIKIDATA_SCHEMA"):
  shards.parse_wikidata_listings(json.dumps({"results":{"bindings":[]}}).encode())
 l=shards.parse_wikidata_listings(json.dumps({"results":{"bindings":[b("Q171240","VOD.L","Vodafone"),b("Q171240","BT.A","BT Group"),b("Q59551","PKO.WA","PKO BP"),b("Q171240","SMT","Scottish Mortgage Investment Trust"),b("Q171240","ISF","iShares Core FTSE 100 UCITS ETF"),b("Q2006583","9999","Saudi REIT Fund")]}}).encode());assert[r[:2]for r in l]==[["PKO","GPW"],["BT.A","LSE"],["VOD","LSE"]]and "P582"in shards.WIKIDATA_QUERY and "P576"in shards.WIKIDATA_QUERY;assert shards._wd_ticker("700.HK",("HKEX","HK","Hong Kong","HKD"))=="0700"and shards._wd_ticker("SAP.DE",None)=="SAP";k=shards.wikidata_fill_only([({"id":shards.WIKIDATA_FEED},l),({"id":"lse"},[["VOD","LONDON STOCK EXCHANGE","UK"]])]);assert[r[0]for r in k[1][1]]==["PKO","BT.A"];assert shards._xl_col("XFD1",0)==16383 and shards._xl_col("C1",2)==2
 for o,q in(("XFE1",0),(None,16384),("A1",3)):
  with pytest.raises(ValueError,match="XLSX_COLUMN_RANGE"):
   shards._xl_col(o,q)
 f=b'Date,"2 Yr","10 Yr","30 Yr"\n';assert ir.parse_treasury_yield_curve_csv(f+b"12/11/2026,,,\n12/10/2026,4.78,4.93,5.30\n",date(2026,12,11))["date"]=="2026-12-10"
 with pytest.raises(ValueError):
  ir.parse_treasury_yield_curve_csv(f+b"12/31/2099,4,4,4\n")
 e,j=[],{"2026":f+b"01/02/2026,4.7,4.8,5.2\n","2025":f+b"12/31/2025,4.7,4.8,5.2\n"}
 def opener(url):
  e.append(url.split("/all?")[0][-4:]);return lambda*_a,**_k:contextlib.nullcontext(io.BytesIO(j[e[-1]]))
 with mock.patch.object(ir.cp,"opener_for",opener),mock.patch.object(ir.cp,"read_bounded_stream",lambda r,_n:r.read()):
  assert ir.fetch_treasury_yields(date(2026,1,12))is not None and ir.fetch_treasury_yields(date(2026,1,13))is None;j["2026"]=b"<html/>";e.clear();assert ir.fetch_treasury_yields(date(2026,3,2))is None and e==["2026"]
 p=lambda role,rows:{role:json.dumps(rows).encode()};i=date(2026,7,15);n=[{"Code":"2330","DispositionPeriod":"1150710~1150723"},{"Code":"2317","DispositionPeriod":"115/06/24～115/07/09"},{"Code":"2454","DispositionPeriod":"1150720~1150801"},{"Code":"1234","Date":"1150716"},{"Code":"123456","DispositionPeriod":""},{"Code":"12345"}];assert g.parse_tw_regulatory_notices(p("twse_disposition",n),i)=={"2330.TW":{"attention":False,"disposition":True}}
 for m in({},p("tpex_attention",[{"Symbol":"1591"}])):
  with pytest.raises(ValueError,match="TW_REGULATORY_SCHEMA"):
   g.parse_tw_regulatory_notices(m,i)
 assert g.fetch_tw_regulatory_notices(cache_dir=None,fetch_fn=fake({},[]),as_of=date(2020,1,2))is None;a=[];d={urlsplit(u).path:[{"Code":"2330"}]for u in g.SRC["tw_regulatory"]["urls"].values()};assert g.fetch_tw_regulatory_notices(cache_dir=None,fetch_fn=fake(d,a))is not None and len(a)==4
 with mock.patch.dict(g.SRC["tw_regulatory"]["urls"],{"twse_attention":"https://openapi.twse.com.tw/v1/exchangeReport/X"}):
  a.clear();assert g.fetch_tw_regulatory_notices(cache_dir=None,fetch_fn=fake(d,a))is None and not any("exchangeReport"in c for c in a)
 for m in("https://openapi.twse.com.tw/v1/announcement/../exchangeReport/X","https://openapi.twse.com.tw/v1/announcement/%2e%2e/exchangeReport/X"):
  with mock.patch.dict(g.SRC["tw_regulatory"]["urls"],{"twse_attention":m}):
   a.clear();assert g.fetch_tw_regulatory_notices(cache_dir=None,fetch_fn=fake(d,a))is None and not any("exchangeReport"in c for c in a)
 assert g.fetch_tw_regulatory_notices(cache_dir=None,fetch_fn=fake(d,[]),as_of=date(2020,1,1))is None;assert g.fetch_tw_regulatory_notices(cache_dir=None,fetch_fn=fake(d,[]),as_of=g.datetime.now(g.timezone.utc).date())is not None;assert g._OPENER and any(isinstance(h,cp.NoRedirectHandler)for h in g._OPENER.handlers)and cp.NoRedirectHandler().redirect_request(None,None,302,"",{},"https://evil.example.com/")is None
from unittest.mock import patch
import bottleneck_top20_v3 as top20
import core_primitives as cp
import global_universe as gu
import serenity_archetypes as sa
import v345_collect as vc
from test_security_and_invariants import AS_OF,_v51_min_rt,date,dp,timedelta
def _recent(rows):
 a,b=zip(*rows);return{"form":list(a),"filingDate":list(b),"accessionNumber":["0000000001-26-000001"]*len(rows),"primaryDocument":["d.htm"]*len(rows),"items":[""]*len(rows)}
def _inp(tmp_path,**ident):
 a=dp.Inputs(_v51_min_rt(tmp_path/"rt"));a.fx_rates,a.global_identity={"TWD":0.03},{"9905.TW":{"currency":"TWD",**ident}};a.bars=lambda _s:[[int(f"{AS_OF:%Y%m%d}"),100.0,100.0,2e6]]*100;return a
def _i(n=7,**vals):
 a="2025-03-31 2025-06-30 2025-09-30 2025-12-31 2026-03-31 2026-06-30 2026-09-30".split()[7-n:];return{k:[{"asOfDate":e,"reportedValue":{"raw":v*(1.5 if e>"2026"else 1)}}for e in a]for k,v in vals.items()}
def test_p_9():
 c=[("NT 10-Q","2026-12-04"),("10-Q","2026-12-09"),("10-Q","2026-12-20")];kl=vc.killers_meta(_recent(c),1,date(2026,12,11));assert kl==[["LATE_FILING_NOTICE","2026-12-04","NT 10-Q","2026-12-09"]];assert vc.killers_meta(_recent([("NT 10-K","2026-12-04")]),1,date(2026,12,11))==[["LATE_FILING_NOTICE","2026-12-04","NT 10-K",None]];a=[{"form":f,"filed":d,"items":""}for f,d in c];assert "LATE_FILING_NOTICE"in gu.killer_flags(a,"2026-12-06");assert "LATE_FILING_NOTICE"not in gu.killer_flags(a,"2026-12-11");b=a+[{"form":"NT 10-K","filed":"2026-03-02","items":""},{"form":"10-K","filed":"2026-03-10","items":""}];assert "LATE_FILING_NOTICE"in gu.killer_flags(b,"2026-12-11");assert gu.nt_cured_on([("20-F/A","2026-05-02"),("20-F","2026-04-30")],"NT 20-F","2026-04-28")=="2026-04-30"
def test_p_10():
 r=lambda f,d,p="2026-09-30":{"form":f,"filed":d,"items":"","period":p};a=[r("NT 10-Q","2026-11-16"),r("10-Q/A","2026-11-16","2026-06-30")];assert gu.nt_cured_on([(x["form"],x["filed"],x["period"])for x in a],"NT 10-Q","2026-11-16","2026-09-30")is None;assert "LATE_FILING_NOTICE"in gu.killer_flags(a,"2026-12-11");assert gu.nt_cured_on([("10-Q","2026-11-20","2026-06-30")],"NT 10-Q","2026-11-16","2026-09-30")is None;b=[r("NT 10-Q","2026-11-16"),r("NT 10-Q/A","2026-11-18"),r("10-Q","2026-11-20")];assert gu.nt_cured_on([("10-Q","2026-11-20")],"NT 10-Q/A","2026-11-18")=="2026-11-20";assert "LATE_FILING_NOTICE"not in gu.killer_flags(b,"2026-12-11");e={**_recent([(x["form"],x["filed"])for x in b]),"reportDate":["2026-09-30"]*3};kl=vc.killers_meta(e,1,date(2026,12,11));assert sorted(k[2]for k in kl)==["NT 10-Q","NT 10-Q/A"]and all(k[3]=="2026-11-20"and k[4]=="2026-09-30" for k in kl);assert dp.check_filing_killers(None,{"kl":kl},date(2026,12,11),dp.load_config())[0]is None;c=vc.killers_meta(_recent([("NT 10-K","2025-12-20")]),1,date(2026,12,11));assert c and dp.check_filing_killers(None,{"kl":c},date(2025,12,30),dp.load_config())[0]=="LATE_FILING_NOTICE"
def test_p_11(tmp_path):
 b,c,e="9905.TW",_inp(tmp_path,name="Layered",sector="Semiconductors"),_i(quarterlyTotalRevenue=1e10);c.static_layers={b:("L9","某層")};a,d=[],gu.score_v5
 def spy(metrics,**kw):
  a.append(kw["text"]);return d(metrics,**kw)
 with patch.object(gu,"score_v5",spy):
  f=gu.evaluate_global_symbol(b,e,AS_OF,c)
 assert a and "Semiconductors"in a[0]and "某層"in a[0];assert sa.classify_archetype(b,None,a[0])["basis"]=="KEYWORD";assert f["archetype"]=="HARDWARE_SUPPLY_BOTTLENECK"
 def default_basis(metrics,**kw):
  h,i,j=d(metrics,**kw);return h,i,{**j,"archetype_basis":"DEFAULT"}
 with patch.object(gu,"score_v5",default_basis):
  assert gu.evaluate_global_symbol(b,e,AS_OF,c)["archetype"]is None
 c.global_identity[b]["sic"]="1311";assert gu.evaluate_global_symbol(b,e,AS_OF,c)["archetype"]=="ENERGY_COMMODITY_CYCLICAL"
def test_p_12():
 b={"gross_margin":0.55,"gross_margin_change":0.05};c=["OPERATING_LEVERAGE_CONFIRMED","PREPAYMENT_RPO_CONFIRMED"];a=lambda cand:gu.build_serenity_audit(cand,b,list(c),{})["thesis_type"];assert a({"archetype":"HARDWARE_SUPPLY_BOTTLENECK"})=="BOTTLENECK_THESIS";assert a({})=="HYBRID"
 for d in(None,"","ENERGY_COMMODITY_CYCLICAL","FINANCIAL_EXCHANGE_INFRA"):
  assert a({"archetype":d})=="HYBRID"
_f=lambda s,e,v,filed="2026-11-20":{"start":s,"end":e,"val":v,"filed":filed}
def test_p_13(tmp_path):
 q1,q3,y=_f("2026-01-26","2026-04-26",291018),_f("2026-07-27","2026-10-26",422965),_f("2026-01-26","2026-10-26",1055854,"2026-12-01");m=[_f("2025-07-28","2025-10-26",260e3),_f("2025-10-27","2026-01-25",274355),q1,q3,y]
 for b in("2026-11-30","2026-12-11"):
  f=top20._quarter_series(gu.pit_facts_for({"facts":{"us-gaap":{"Revenues":{"units":{"USD":m}}}}},b,cp.REVENUE_TAGS),cp.REVENUE_TAGS)[1];assert("2026-07-26"in f)==(b>"2026-12")
 assert f["2026-07-26"]["val"]==341871 and cp.ttm_sum(f)==1330209;d=lambda qs,y=y,c=():cp.derive_ytd_gap_candidates({q["end"]:q for q in qs},{},{},[y],c,"USD")
 for qs,yy in(([q3],y),([q1,{**q3,"start":"2026-09-04"}],y),([q1,q3],{**y,"val":7e5}),([q1,q3],{**y,"val":16e5}),([q1,{**q3,"derived":1}],y)):
  assert d(qs,yy)=={}==d([q1,q3],c=["2026-07-26"])
 qs=[_f("2025-04-23","2025-07-15",100),_f("2025-07-16","2025-10-07",100),_f("2025-10-08","2025-12-30",100)];assert d(qs,_f("2025-01-01","2025-12-30",433))["2025-04-22"]["val"]==133;k=[_f("2025-01-01","2025-12-30",440,"2026-03-01"),_f("2025-01-01","2025-12-30",433,"2026-02-01")];assert cp.derive_ytd_gap_candidates({q["end"]:q for q in qs},{},{},k,(),"USD")["2025-04-22"]["val"]==140;assert cp.ltm_from_ytd({},"us-gaap:Revenues",{})is None;zq={"facts":{"us-gaap":{"Revenues":{"units":{"USD":[{**_f(s,e,5),"form":"10-Q"}for s,e in(("2025-07-01","2025-09-30"),("2025-10-01","2025-12-31"),("2026-01-01","2026-03-31"),("2026-04-01","2026-06-30"),("2026-07-01","2026-09-30"))]}}}}}
 with patch.object(cp,"ltm_from_ytd",lambda*a:9.0),patch.object(gu,"T11_ttm",lambda s:0.0):
  assert gu.facts_metrics_bundle(zq,1,date(2026,12,11))[0]["revenue_ttm"]==0.0
 j=lambda rs,end="2026-06-30":cp.ltm_from_ytd({"facts":{"x":{"R":{"units":{"EUR":rs}}}}},"x:R",{end:{"unit":"EUR"}});fy,h1=_f("2025-01-01","2025-12-31",1000),_f("2025-01-01","2025-06-30",500);assert j([fy,h1,_f("2026-01-01","2026-06-30",600)])==1100 and j([fy],"2025-12-31")==1000;assert j([fy,h1,_f("2026-02-01","2026-07-31",600)],"2026-07-31")is None;o,bp=_inp(tmp_path,name="S"),tmp_path/"rt/data/cache/universe_prices/bars"/cp.bar_cache_name("A.KS")
 for dv,l in((4e5,(1,"A.KS")),(2.5e5,None)):
  bp.write_text(str([[20261101+i,1,1,dv]for i in range(20)]));assert gu._stage0_tier(tmp_path/"rt","A.KS",{"market":"US"},{},5e6,2,3e5)==l
 h=lambda n=7,**kw:gu.evaluate_global_symbol("9905.TW",_i(n,quarterlyTotalRevenue=1e9,**kw),AS_OF,o);assert h(quarterlyOperatingIncome=-2e8,quarterlyOperatingCashFlow=-2e8,quarterlyCashAndCashEquivalents=1e8)["exit_reason"]=="FUNDING_RUNWAY_CRITICAL"and h()["exit_reason"]=="REVENUE_TTM_BELOW_MIN";assert h(5)["ready"]is True
def test_p_14():
 q1,q3,y9=_f("2026-01-01","2026-03-31",100),_f("2026-07-01","2026-09-30",120),_f("2026-01-01","2026-09-30",330,"2026-11-01");b=lambda qs,ytds,c=():cp.derive_ytd_gap_candidates({q["end"]:q for q in qs},{},{},ytds,c,"USD");assert b([q1,q3],[y9])["2026-06-30"]["val"]==110;fq=[_f("2025-01-01","2025-03-31",100),_f("2025-07-01","2025-09-30",100),_f("2025-10-01","2025-12-31",100)];fy,d=_f("2025-01-01","2025-12-31",410,"2027-03-01"),_f("2025-01-01","2025-09-30",320,"2027-04-01");assert b(fq,[fy,d])["2025-06-30"]["val"]==120 and b(fq,[fy])["2025-06-30"]["val"]==110;assert b([q1,_f("2026-03-15","2026-06-14",100)],[y9])=={};assert b([q1,q3],[y9],["2026-03-31"])=={}==b([q1,q3],[y9],["2026-09-30"]);a=lambda rs,end="2026-06-30",**kw:cp.ltm_from_ytd({"facts":{"x":{"R":{"units":{"EUR":rs}}}}},"x:R",{end:{"unit":"EUR"}},**kw);fy,h1=_f("2025-01-01","2025-12-31",1000),_f("2025-01-01","2025-06-30",500);assert a([fy,h1,_f("2026-01-01","2026-06-30",600)])==1100;assert a([fy,_f("2025-01-01","2025-06-30",1000),_f("2026-01-01","2026-06-30",600)])is None;assert a([fy,_f("2025-01-01","2025-06-30",100),_f("2026-01-01","2026-06-30",100)])is None;assert a([fy,h1,_f("2026-01-01","2026-06-30",600),_f("2026-04-01","2026-06-30",300),_f("2026-04-01","2026-06-30",310)])is None;assert a([_f("2025-01-01","2025-12-31",-100),_f("2025-01-01","2025-06-30",-40),_f("2026-01-01","2026-06-30",-90)],signed=True)==-150;assert a([fy,h1,_f("2026-01-01","2026-06-30",600)],signed=True)==1100
def test_p_15():
 import sec_core_b33 as b33;q=lambda s,e,v,filed:{"start":s,"end":e,"val":v,"filed":filed,"form":"10-Q","accn":"0000000001-26-000001","fy":int(e[:4]),"fp":"Q","frame":None};d=[q("2025-01-01","2025-03-31",100e6,"2025-05-01"),q("2025-04-01","2025-06-30",110e6,"2025-08-01"),q("2025-07-01","2025-09-30",120e6,"2025-11-01"),q("2025-10-01","2025-12-31",130e6,"2026-02-15"),q("2026-01-01","2026-03-31",150e6,"2026-05-01"),q("2026-07-01","2026-09-30",190e6,"2026-11-01"),q("2026-01-01","2026-09-30",510e6,"2026-11-01")];c={"facts":{"us-gaap":{"Revenues":{"units":{"USD":d}}}}};_,_,a,_=b33._extract_quarter_series_guarded(c);assert a["2026-06-30"]["derived"]=="ytd_minus_quarters"and a["2026-06-30"]["val"]==170e6 and len(a["2026-06-30"]["operands"])==3;b=b33.derive_quarterly_revenue(c,"a"*64,report_day=date(2026,12,11));assert b["status"]=="OK"and len(b["revenue_trend_basis"]["operands"][2])==3;assert cp.validate_basis(b["revenue_trend_basis"],date(2026,12,11))==b["revenue_trend_basis"];f={**b["revenue_trend_basis"],"operands":[*b["revenue_trend_basis"]["operands"][:2],[{**op,"val":op["val"]+(5e6 if i==0 else 0)}for i,op in enumerate(b["revenue_trend_basis"]["operands"][2])],b["revenue_trend_basis"]["operands"][3]]};assert cp.validate_basis(f,date(2026,12,11))is None
def test_p_16(tmp_path):
 b,d,h=_inp(tmp_path,name="S"),[],gu.score_v5;b.bars=lambda _s:[[int(f"{AS_OF - timedelta(days=99 - i):%Y%m%d}"),100.0,100.0,1e6]for i in range(100)]
 def spy(metrics,**kw):
  d.append(kw["tier1_eligible"]);return h(metrics,**kw)
 with patch.object(gu,"score_v5",spy):
  e,l=(gu.evaluate_global_symbol("9905.TW",_i(quarterlyTotalRevenue=r),AS_OF,b)for r in(1e9,1.5e9))
 assert(e["exit_reason"],l["exit_reason"])==("REVENUE_TTM_BELOW_MIN","ILLIQUID")and d==[True,True];k=[[int(f"{AS_OF - timedelta(days=99 - i):%Y%m%d}"),p,p,1e6]for i,p in enumerate([100.0]*50+[40.0]*50)];b.bars=lambda _s:k;j=gu.evaluate_global_symbol("9905.TW",_i(quarterlyTotalRevenue=1e9),AS_OF,b);assert "ACUTE_DRAWDOWN_THESIS_BREAK"in j["flags"]and j["exit_reason"]=="REVENUE_TTM_BELOW_MIN"
 for ex,f in(("REVENUE_TTM_BELOW_MIN",30.0),("ILLIQUID",30.0),(None,30.0),("DILUTION_BLOCK",50.0)):
  assert gu.finish_row({"exit_reason":ex,"score":50.0},None,[],dp.load_config(),lambda:True,None)["score"]==f
 db=gu.sqlite3.connect(":memory:");db.execute("CREATE TABLE prices_daily (symbol, trade_date, close, adj_close, volume, ccy)");db.executemany("INSERT INTO prices_daily VALUES (?,?,?,?,?,?)",[("B.KS",f"{AS_OF - timedelta(days=i):%Y-%m-%d}",10.0,10.0,1e5,"USD")for i in range(25)]);c=dp.load_config()
 with patch.object(gu,"terminals_asof",lambda*a:[]):
  for on in(True,False):
   c["discovery_radar"]["enabled"]=on;assert("B.KS"in gu.liquidity_screen(db,AS_OF.isoformat(),c,{"USD":1.0})[0])is on
 assert gu.radar_dv_floor(c)==c["gates"]["min_median_dollar_volume_usd"]
_j=_i
import math
import random
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import serenity_archetypes as sa
PV5=sa.load_config()["precision_v5"]
PRIOR,TAU,SLOPE,SLOAN_TAU=PV5["missing_prior"],PV5["dampers"]["wc_tau"],PV5["dampers"]["wc_slope"],PV5["dampers"]["sloan_tau"]
HW="HARDWARE_SUPPLY_BOTTLENECK"
def _m(**o):
 return{"revenue_yoy":0.45,"revenue_yoy_prev":0.30,"gross_margin_change":0.0,"shares_yoy":0.01,"net_income":2.5e7,"cfo":3.0e7,"total_assets":2.0e8,"inventory_yoy":0.35,"capex_to_revenue":0.08,**o}
def test_p_17():
 a=random.Random(800)
 for _ in range(240):
  m={"revenue_yoy":a.uniform(-0.5,4.0),"assets_yoy":a.uniform(-0.3,5.0),"shares_yoy":a.uniform(-0.1,0.5),"cfo":a.uniform(-1e8,1e8),"revenue_ttm":1e9,"total_assets":2e9,"goodwill_delta":a.choice((None,0.0,-1e7))};g,_,b=sa.organic_growth_haircut(m);assert g==m["revenue_yoy"],(m,b)
def test_p_18():
 e=random.Random(801)
 for _ in range(60):
  c={"revenue_yoy":e.uniform(0.3,3.0),"assets_yoy":e.uniform(0.4,4.0),"shares_yoy":e.uniform(0.0,0.3),"revenue_ttm":1e9,"total_assets":3e9,"cfo":-1e7};gs=[sa.organic_growth_haircut({**c,"goodwill_delta":d})[0]for d in(1e6,1e7,1e8,5e8,2e9)];assert all(g<=c["revenue_yoy"]for g in gs);assert all(a>=b-1e-12 for a,b in zip(gs,gs[1:])),gs;assert gs[-1]<c["revenue_yoy"],gs;g,_,f=sa.organic_growth_haircut({**c,"ma_flag":True});assert g<=c["revenue_yoy"]and "MA_INORGANIC_DISCOUNT"in f
def test_p_19():
 a={"revenue_yoy":0.5,"assets_yoy":1.5,"shares_yoy":0.0,"revenue_ttm":1e9,"total_assets":3e9,"cfo":-1e7,"ma_flag":True};g0,g1,g2=(sa.organic_growth_haircut({**a,"goodwill_delta":d})[0]for d in(0.0,1.0,1e8));assert g0<a["revenue_yoy"]and abs(g1-g0)<1e-12 and g2<=g1+1e-12,(g0,g1,g2)
def _e(rev,prev,sloan,gap=1.5,sic="3674"):
 m=_m(revenue_yoy=rev,revenue_yoy_prev=prev,inventory_yoy=(1.0+gap)*(1.0+rev)-1.0,net_income=3.0e7+sloan*2.0e8);p=sa.precision_score_v5("T",sic,"",m)["dampers"]["wc"];return 1.0-(TAU-math.log(p)/SLOPE)/gap
def test_p_20():
 e=lambda x:0.5*(1.0+math.tanh(0.5*x))
 for c in(0.1,0.2,0.32,0.36,0.5,2.0):
  for d in(0.0,0.3,3.0):
   for a in(-0.06,0.0,0.03,0.04,0.05,0.06,0.08):
    j=c-max(d,0.0);f,i=min(1.0,max(0.0,j)/0.05),min(0.65,4.0*max(0.0,-0.02-a));r=_e(c,d,a);assert-1e-3<=r<=0.65+1e-3;assert abs(r-f*max(i,0.65*e((c-0.35)/0.05)*e((0.03-a)/0.015)))<1e-3,(c,d,a,r)
    if j<=0:
     assert abs(r)<1e-3
    if a>SLOAN_TAU:
     assert r<=0.65*e(-4.0/3.0)+1e-3
    if c<=0.20:
     assert r-f*i<=0.65*e(-3.0)+1e-3
 assert 0.0<0.32-0.3<0.05 and 0.0<_e(0.32,0.3,-0.06)<_e(0.36,0.3,-0.06);h,b=_e(2.0,0.3,SLOAN_TAU-1e-4),_e(2.0,0.3,SLOAN_TAU+1e-4);assert abs(h-b)<2e-3,(h,b)
def test_p_21():
 assert abs(_e(2.0,0.3,-0.06,sic=None))<1e-3 and _e(2.0,0.3,-0.06)>0.6
def test_p_22():
 for d,c in((0.5,-0.06),(2.0,0.0),(0.1,0.04)):
  ws=[sa.precision_score_v5("T","3674","",_m(revenue_yoy=d,revenue_yoy_prev=0.1,inventory_yoy=e,net_income=3.0e7+c*2.0e8))["dampers"]["wc"]for e in(0.0,0.5,1.0,2.0,4.0,8.0)];assert all(a>=b for a,b in zip(ws,ws[1:])),ws
 assert sa.precision_score_v5("T","3674","",_m(revenue_yoy=0.05,inventory_yoy=0.65))["dampers"]["wc"]<0.40
def test_p_23():
 r=sa.precision_score_v5("T",None,"",_m());assert(r["archetype_basis"],r["kernels"]["unit_econ"],r["coverage"])==("DEFAULT",PRIOR,0.0)
 for _ in range(2):
  assert sa.precision_score_v5("T","3674","",_m())["archetype_basis"]=="SIC";assert sa.precision_score_v5("T",None,"semiconductor",_m())["archetype_basis"]=="KEYWORD"
 assert sa.classify_archetype("T",None,"특수 목적용 기계 제조업")["archetype"]==HW
LIVE=(("3672","x",0.509,{"revenue_yoy":0.825,"revenue_yoy_prev":0.624,"gross_margin_change":-0.0204,"shares_yoy":0.0963,"gross_margin":0.11,"revenue":5.8297e9,"revenue_prior":3.194e9,"ebit":4.6e8,"ebit_prior":3.25e8,"net_income":1.25e9,"cfo":1.41e9,"total_assets_avg":1.09e10,"assets_yoy":1.29,"inventory_yoy":1.2,"capex_to_revenue":0.0473},21.98),("3679","x",0.804,{"revenue_yoy":0.612,"revenue_yoy_prev":0.241,"gross_margin_change":0.00333,"shares_yoy":0.00712,"revenue":4.3128e9,"revenue_prior":2.6758e9,"ebit":9.838e8,"ebit_prior":5.167e8,"net_income":2.1e9,"cfo":3.64e9,"total_assets_avg":1.45e10,"inventory_yoy":1.29,"capex_to_revenue":0.0395},56.26),("3674","x",0.0831,{"revenue_yoy":1.54,"revenue_yoy_prev":1.04,"gross_margin_change":-0.0397,"shares_yoy":0.0348,"revenue":5.849e8,"revenue_prior":2.30575e8,"ebit":1.79056e8,"ebit_prior":5.5406e7,"net_income":4.61e8,"cfo":4.37e8,"dso_days":44.3,"total_assets_avg":1.85e9,"inventory_yoy":2.89,"capex_to_revenue":0.0592},35.99),(None,"anon",None,{"revenue_yoy":0.413,"revenue_yoy_prev":0.323,"gross_margin_change":0.187,"shares_yoy":-0.019,"net_income":1.42e10,"cfo":2.09e10,"inventory_yoy":0.0776,"total_assets_avg":9.22e10,"capex_to_revenue":0.14},56.06),)
def test_p_24():
 for c,b,d,m,a in LIVE:
  r=sa.precision_score_v5("T",c,b,m,lead_confidence=d);assert abs(r["score"]-a)<=0.5,(c,r["score"],a);assert sa.organic_growth_haircut(m)[0]==m["revenue_yoy"]
 assert r["archetype_basis"]=="DEFAULT"and r["coverage"]==0.0
import copy
import importlib
import json
from datetime import date,timedelta
from types import SimpleNamespace
dp=importlib.import_module("dynamic_pool")
def _cfg(top_n=3,buffer=1):
 a=copy.deepcopy(dp.load_config());a["size"].update(top_n=top_n,buffer=buffer);return a
def _c(sym,score,**kw):
 a={"symbol":sym,"cik":None,"name":sym,"market":"TW","currency":"TWD","sic":None,"sic_group":None,"layer":None,"industry":"x","score":score,"basis":"V5_CONTINUOUS","eligible":True,"exit_reason":None,"flags":[],"phase":None,"yoy":0.5,"ready":True,"wait_reason":None,"why_zh":"","archetype":None};a.update(kw);return a
def _d(**scores):
 return{s:_c(s,v)for s,v in scores.items()}
def _g(monkeypatch,by_day):
 monkeypatch.setattr(dp,"evaluate_us",lambda inp,ids,days,pinned=():{d:{}for d in days});monkeypatch.setattr(dp,"_eval_global",lambda gu,inp,dates,pinned:{d:{}for d in dates});monkeypatch.setattr(dp,"_eval_tw",lambda inp,dt:copy.deepcopy(by_day[dt.isoformat()]));monkeypatch.setattr(dp,"_cand_ids",lambda inp,members,dt:[]);monkeypatch.setattr(dp,"dedupe_listings",lambda cand:cand)
def _ledger(out):
 return json.loads((out/"data"/"cache"/dp.LEDGER_FILE).read_text(encoding="utf-8"))
def _q(out,day,cand,cfg,mv=None):
 a=dp.advance(None,day,cand,0,cfg);a.update(entered_on={s:"2026-11-01" for s in a["order"]},names={},last_scores={},last_ranks={})
 if mv:
  a["model_version"]=mv
 (out/"data"/"cache").mkdir(parents=True,exist_ok=True);(out/"data"/"cache"/dp.LEDGER_FILE).write_text(json.dumps({"schema":"x","days":{day:a}}),encoding="utf-8");return a
def test_p_25(tmp_path,monkeypatch):
 a=_cfg();b=SimpleNamespace(cfg=a);mv=a["rotation"]["model_version"];assert mv=="14.0.0";d1,d2="2026-12-01","2026-12-02";f=_d(A=90,B=80,N=85,C=70,D=40);_g(monkeypatch,{d1:_d(A=90,B=80,C=70,D=60),d2:f});d=_q(tmp_path,d1,_d(A=90,B=80,C=70,D=60),a);assert "model_version"not in d;h=dp.run_days(b,[d2],tmp_path)[0];e=_ledger(tmp_path)["days"][d2];assert e["model_version"]==mv and e["rebaseline"]=={"from":"<8.0.0","to":mv};assert e["changes"]==0 and e["superseded_order"]==d["order"];assert e["order"]==["A","N","B","C"]and e["exited"]=={"D":"POOL_CUTOVER"};assert e["entry_codes"]["N"]=="INITIAL"and e["entered_on"]["N"]==d2 and e["entered_on"]["A"]=="2026-11-01";assert[r["reason"]for r in h["evicted"]if r["symbol"]=="D"]==["POOL_CUTOVER"];c=_ledger(tmp_path);dp.run_days(b,[d2],tmp_path);assert _ledger(tmp_path)==c;_q(tmp_path,d2,_d(A=90,B=80,C=70,D=60),a);dp.run_days(b,[d2],tmp_path);e=_ledger(tmp_path)["days"][d2];assert list(_ledger(tmp_path)["days"])==[d2]and e["exited"]=={"D":"POOL_CUTOVER"}and e["model_version"]==mv and e["changes"]==0
def test_p_26(tmp_path,monkeypatch):
 b=_cfg();d,mv=SimpleNamespace(cfg=b),b["rotation"]["model_version"];d0,d1="2026-12-01","2026-12-02";_g(monkeypatch,{d1:_d(A=90,N=85,B=80,C=70)});e0=_q(tmp_path,d0,_d(A=90,B=80,C=70,D=60),b);a=dp.advance(None,d1,_d(A=90,B=80,X=75,C=70),0,b);a.update(entered_on={s:"2026-11-15" for s in a["order"]},names={},last_scores={},last_ranks={});c=_ledger(tmp_path);c["days"][d1]=a;(tmp_path/"data"/"cache"/dp.LEDGER_FILE).write_text(json.dumps(c),encoding="utf-8");dp.run_days(d,[d1],tmp_path);e=_ledger(tmp_path)["days"][d1];assert e["model_version"]==mv and e["superseded_order"]==e0["order"];assert set(e0["order"])-set(e["order"])==set(e["exited"])=={"D"};assert e["entered_on"]["A"]=="2026-11-01"and e["last_scores"]["D"]is not None and e["last_ranks"]["D"]==e0["order"].index("D")+1;_q(tmp_path,d1,_d(A=90,B=80,C=70,D=60),b);dp.run_days(d,[d1],tmp_path);e=_ledger(tmp_path)["days"][d1];assert e["exited"]=={"D":"POOL_CUTOVER"}and e["last_scores"]["D"]is not None and e["last_ranks"]["D"]is not None
def test_p_27(tmp_path,monkeypatch):
 b=_cfg();assert(b["rotation"]["min_delta"],b["rotation"]["confirm_days"],b["rotation"]["max_changes_per_day"],b["rotation"]["max_changes_per_week"])==(3.0,2,2,6);a=["2026-12-01","2026-12-02","2026-12-03"];c=_d(A=90,B=80,C=70,D=60,N=85);_g(monkeypatch,{a[0]:_d(A=90,B=80,C=70,D=60),a[1]:c,a[2]:c});_q(tmp_path,"2026-11-30",_d(A=90,B=80,C=70,D=60),b,b["rotation"]["model_version"]);dp.run_days(SimpleNamespace(cfg=b),a,tmp_path);e=_ledger(tmp_path);assert not any("rebaseline"in e["days"][d]for d in a);assert "N"not in e["days"][a[1]]["order"]and "N"in e["days"][a[2]]["order"];f=dp.analyze(e,a);assert f["max_day"]<=2 and f["total"]==1 and f["aba_flips"]==[]
def test_p_28():
 b=dp.load_config();c={"kl":[["LATE_FILING_NOTICE","2026-11-10","NT 10-Q","2026-11-20"]]};assert dp.check_filing_killers(None,c,date(2026,11,15),b)[0]=="LATE_FILING_NOTICE";assert dp.check_filing_killers(None,c,date(2026,11,20),b)[0]is None;assert dp.check_filing_killers(None,c,date(2026,11,25),b)[0]is None;d={"kl":[["LATE_FILING_NOTICE","2026-11-10","NT 10-Q"]]};assert dp.check_filing_killers(None,d,date(2026,11,25),b)[0]=="LATE_FILING_NOTICE";a={"kl":[["LATE_FILING_NOTICE","2026-06-01","NT 10-K","2026-06-10"],*c["kl"]]};assert dp.check_filing_killers(None,a,date(2026,11,25),b)[0]=="LATE_FILING_NOTICE"
def test_p_29():
 def pit(rows):
  return{"facts":{"us-gaap":{"ContractWithCustomerLiability":{"units":{"USD":rows}}}}}
 a=[{"end":"2025-09-30","val":100e6,"filed":"2025-10-30"},{"end":"2026-09-30","val":250e6,"filed":"2026-10-30"}];assert dp._prepay(pit(a),"2026-09-30","2026-11-01",1e9,{})=={"prepayment_yoy":1.5};assert dp._prepay(pit(a),"2026-09-30","2026-10-15",1e9,{})=={};assert dp._prepay(pit(a),"2026-09-30","2026-11-01",1e9,{"rpo_yoy":0.3})=={};b=[{"end":"2025-09-30","val":76e3,"filed":"2025-10-30"},{"end":"2026-09-30","val":284e3,"filed":"2026-10-30"}];assert dp._prepay(pit(b),"2026-09-30","2026-11-01",1e8,{})=={}and dp._prepay(pit(b),"2026-09-30","2026-11-01",2e7,{})=={};c=[{"end":"2025-09-30","val":1e3,"filed":"2025-10-30"},{"end":"2026-09-30","val":10.5e6,"filed":"2026-10-30"}];assert dp._prepay(pit(c),"2026-09-30","2026-11-01",5e8,{})=={};mu=[{"end":"2025-08-28","val":169e6,"filed":"2025-10-03"},{"end":"2026-08-27","val":13.0e9,"filed":"2026-10-02"}];assert dp._prepay(pit(mu),"2026-08-27","2026-11-01",133e9,{})["prepayment_yoy"]>75.0;d={"facts":{"us-gaap":{"ContractWithCustomerLiability":{"units":{"USD":[{"end":"2025-09-30","val":0.0,"filed":"2025-10-30"},{"end":"2026-09-30","val":0.0,"filed":"2026-10-30"}]}},"ContractWithCustomerLiabilityCurrent":{"units":{"USD":a}}}}};assert dp._prepay(d,"2026-09-30","2026-11-01",1e9,{})=={"prepayment_yoy":1.5}
def test_p_30(tmp_path,monkeypatch):
 e=_cfg(top_n=2,buffer=1);d="2026-12-01";c=_d(A=90,B=80,C=70);b=dp.advance(None,d,c,0,e);b.update(names={},last_scores={},last_ranks={});i={"days":{d:b}};assert[r["symbol"]for r in dp.pool_doc(b,c,i,e,d)["global_top20"]]==["A","B"];c["A"].update(eligible=False,exit_reason="LATE_FILING_NOTICE");f=dp.pool_doc(b,c,i,e,d);assert[r["symbol"]for r in f["global_top20"]]==["B","C"]and len(f["members"])==3;f=dp.pool_doc(b,_d(A=90,B=80,C=70),i,e,d);(tmp_path/"data"/"cache").mkdir(parents=True);(tmp_path/"data"/"cache"/dp.POOL_FILE).write_text(json.dumps(f),encoding="utf-8");j={"A":_c("A",91,archetype="HARDWARE_SUPPLY_BOTTLENECK",industry="半導體業",yoy=1.23456),"B":_c("B",10,eligible=False,exit_reason="LATE_FILING_NOTICE"),"C":_c("C",70)};monkeypatch.setattr(dp,"_eval_1d",lambda gu,inp,ids,dt,pinned:j);h=dp.refresh_numbers(SimpleNamespace(cfg=e),"2026-12-02",tmp_path);a={r["symbol"]:r for r in h["members"]};assert a["A"]["archetype"]=="HARDWARE_SUPPLY_BOTTLENECK"and a["A"]["industry"]=="半導體業"and a["A"]["yoy"]==1.2346 and a["A"]["score"]==91;assert a["B"]["gate_reason"]=="LATE_FILING_NOTICE"and[r["symbol"]for r in h["global_top20"]]==["A","C"];assert a["B"]["eligible"]is False and a["A"]["eligible"]is True and[r["rank"]for r in h["global_top20"]]==[1,2]and a["C"]["rank"]==3;assert json.loads((tmp_path/"data"/"cache"/dp.POOL_FILE).read_text(encoding="utf-8"))["numbers_asof"]=="2026-12-02"
RTBM="REVENUE_TTM_BELOW_MIN"
DAY=date(2026,12,1)
ENDS=["2024-12-31","2025-03-31","2025-06-30","2025-09-30","2025-12-31","2026-03-31","2026-06-30","2026-09-30"]
REV=[100e6,110e6,120e6,130e6,150e6,175e6,210e6,260e6]
def _q8(vals):
 a=[]
 for b,c in zip(ENDS,vals):
  e=date.fromisoformat(b);a.append({"start":(e-timedelta(days=90)).isoformat(),"end":b,"val":c,"filed":(e+timedelta(days=30)).isoformat(),"form":"10-Q"})
 return{"units":{"USD":a}}
def _check(scale,ttm_none=False,**tags):
 b=[v*scale for v in REV];c={"cik":7,"facts":{"us-gaap":{"Revenues":_q8(b),"GrossProfit":_q8([v*0.5 for v in b]),**tags}}};a=importlib.import_module("global_universe").facts_metrics(c,7,DAY)
 if ttm_none:
  a["revenue_ttm"]=None
 return dp.check(c,a,None,DAY,dp.load_config())[0]
def test_p_31():
 a={"OperatingIncomeLoss":_q8([-5e6]*8),"NetCashProvidedByUsedInOperatingActivities":_q8([-5e6]*8),"CashAndCashEquivalentsAtCarryingValue":{"units":{"USD":[{"end":"2026-09-30","val":1e6,"filed":"2026-10-30","form":"10-Q"}]}},};assert _check(0.1,**a)=="FUNDING_RUNWAY_CRITICAL";assert _check(0.1)==RTBM;assert _check(1.0,ttm_none=True)==RTBM;assert _check(1.0)is None;assert _check(1.0,**a)=="FUNDING_RUNWAY_CRITICAL"
def test_p_32():
 c=dp.load_config();b=c["gates"];a={b["dilution_pct_policy_key"]:20.0,b["atm_pct_policy_key"]:50.0}
 def reason(shares_yoy=0.0,price_ok=True,dv_ok=True):
  d={"stale":False,"shares_yoy":shares_yoy};e={"price_ok":price_ok,"dv_ok":dv_ok};return dp.gate_reason(d,False,None,e,None,a,c,RTBM)
 assert reason(shares_yoy=0.30)=="DILUTION_BLOCK";assert reason(dv_ok=False)==RTBM;assert reason(price_ok=False,dv_ok=False)=="PRICE_BELOW_MIN";assert reason()==RTBM;assert dp.gate_reason({"stale":False,"shares_yoy":0.0},False,None,{"price_ok":True,"dv_ok":False},None,a,c,None)=="ILLIQUID"
def test_p_33():
 f=_cfg(top_n=2,buffer=1);c="2026-12-01";b=_d(A=90,B=80,C=70)
 for d,h in(("SMALL.T",5e7),("BIG.T",3e8),("NOREV.T",None)):
  b[d]=_c(d,40,market="JP",eligible=False,exit_reason="YOY_NOT_CONFIRMED_2Q",revenue_ttm_usd=h)
 a=dp.advance(None,c,b,0,f);a.update(names={},last_scores={},last_ranks={});e=dp.pool_doc(a,b,{"days":{c:a}},f,c);assert{"BIG.T","NOREV.T"}<=set(e["waiting_global"]);assert "SMALL.T"not in e["waiting_global"]
def _h():
 c={"market":"KR","currency":"KRW","exit_reason":RTBM,"revenue_ttm_usd":5e7,"liquidity":{"dv":1e6},"eligible":False};b={"A":dict(score=80,industry="Biotechnology",equity_capture="NONE",gross_margin=0.6,shares_yoy=0.05,flags=["Z_FLAG","A_FLAG"]),"B":dict(score=80,exit_reason="ILLIQUID",revenue_ttm_usd=3e8,industry="Banks"),"C":dict(score=70,liquidity={"dv":6e6},industry="Semiconductors"),"D":dict(score=50,ready=None,exit_reason=None,revenue_ttm_usd=3e8,liquidity={"dv":4e6}),"LIVE":dict(score=99),"DILU":dict(score=99,exit_reason="DILUTION_BLOCK"),"BASIS":dict(score=99,basis="NO_REVENUE_BASIS"),"NOTREADY":dict(score=99,ready=False),"TINY":dict(score=99,revenue_ttm_usd=1e7),"NOREV":dict(score=99,revenue_ttm_usd=None),"THIN":dict(score=99,liquidity={"dv":1e5}),"MAIN":dict(score=99,exit_reason=None,revenue_ttm_usd=3e8,liquidity={"dv":6e6}),"LOW":dict(score=49.9),};return{a:_c(a,kw.pop("score"),**{**c,**kw})for a,kw in b.items()}
def test_p_34():
 b=_cfg();b["discovery_radar"].update(enabled=True,top_n=20,min_score=50.0);c=dp.discovery_radar(_h(),{"LIVE"},b);assert[(r["rank"],r["symbol"])for r in c]==[(1,"A"),(2,"B"),(3,"C"),(4,"D")];d={r["symbol"]:r["risk_tags"]for r in c};assert d=={"A":["SMALL_CAP_DISCOVERY","LIQUIDITY_TIER_B"],"B":["LIQUIDITY_TIER_B"],"C":["SMALL_CAP_DISCOVERY"],"D":["LIQUIDITY_TIER_B"]};a=c[0];assert a["industry"]=="Biotechnology"and a["flags"]==["A_FLAG","Z_FLAG"]and a["pool_exit_reason"]==RTBM;assert(a["yoy"],a["gross_margin"],a["shares_yoy"],a["equity_capture"],a["currency"])==(0.5,0.6,0.05,"NONE","KRW");assert(a["revenue_ttm_usd"],a["adv_usd"],a["score"])==(5e7,1e6,80.0);assert set(dp.RADAR_KEYS)|{"rank","revenue_ttm_usd","adv_usd","flags","pool_exit_reason","risk_tags"}==set(a);b["discovery_radar"]["top_n"]=2;assert[r["symbol"]for r in dp.discovery_radar(_h(),{"LIVE"},b)]==["A","B"];b["discovery_radar"]["enabled"]=False;assert dp.discovery_radar(_h(),set(),b)==[];assert dp.RADAR_EXITS==(None,RTBM,"ILLIQUID")and dp.load_config()["rotation"]["model_version"]=="14.0.0"
def _t(quarters,fy,y25,y26,filed="2026-10-30"):
 a=[r for r in _q8(quarters)["units"]["USD"]if r["end"]not in("2026-03-31","2026-06-30")]
 for s,e,v in(("2025-01-01","2025-12-31",fy),("2025-01-01","2025-09-30",y25),("2026-01-01","2026-09-30",y26)):
  a.append({"start":s,"end":e,"val":v,"filed":filed,"form":"10-Q"})
 return{"units":{"USD":a}}
def _r(gm=None,**tags):
 b={"units":{"USD":[r for r in _q8(REV)["units"]["USD"]if r["end"]!="2026-03-31"]}};a={"cik":7,"facts":{"us-gaap":{"Revenues":b,**tags}}};m=importlib.import_module("global_universe").facts_metrics(a,7,DAY);m.update(revenue_ttm=sum(REV[-4:]),revenue_yoy=0.5,revenue_yoy_prev=0.5,quarter_end="2026-09-30",gross_margin=gm);return dp.check(a,m,None,DAY,dp.load_config())[0]
def test_p_35():
 gp=lambda k:_t([v*k for v in REV],520e6*k,360e6*k,645e6*k);assert _r()=="REVENUE_CONCEPT_PARTIAL";assert _r(gm=-0.05)=="GROSS_PROFIT_NONPOSITIVE";assert _r(GrossProfit=gp(-0.2))=="GROSS_PROFIT_NONPOSITIVE";assert _r(GrossProfit=gp(0.5))is None;c={"GrossProfit":gp(0.5),"OperatingIncomeLoss":gp(-0.1),"NetCashProvidedByUsedInOperatingActivities":gp(-0.1),"CashAndCashEquivalentsAtCarryingValue":{"units":{"USD":[{"end":"2026-09-30","val":1e6,"filed":"2026-10-30","form":"10-Q"}]}}};assert _r(**c)=="FUNDING_RUNWAY_CRITICAL";d=lambda v:{"BusinessCombinationRevenueOfAcquireeSinceAcquisitionDateActual":{"units":{"USD":[{"start":"2026-01-01","end":"2026-09-30","val":v,"filed":"2026-10-30","form":"10-Q"}]}}};assert _r(GrossProfit=gp(0.5),**d(1e8))=="ACQUISITION_DRIVEN";b={"start":"2025-01-01","end":"2025-12-31","val":500e6,"filed":"2026-02-15","form":"10-K"};a=lambda v:_r(GrossProfit=gp(0.5),**d(v),Revenues={"units":{"USD":[r for r in _q8(REV)["units"]["USD"]if r["end"]!="2026-03-31"]+[b]}});assert a(2e8)=="ACQUISITION_DRIVEN"and a(1e7)is None
def test_p_36():
 d=_cfg(top_n=2,buffer=1);c="2026-12-01";b=_d(A=90,B=80,C=70);b["IPO.T"]=_c("IPO.T",60,market="JP",eligible=False,exit_reason=RTBM,ready=False,wait_reason="COLD_START_NO_BARS",revenue_ttm_usd=5e7);b["BIGIPO.T"]=_c("BIGIPO.T",60,market="JP",eligible=False,ready=False,wait_reason="COLD_START_NO_BARS",revenue_ttm_usd=3e8);a=dp.advance(None,c,b,0,d);a.update(names={},last_scores={},last_ranks={});wg=dp.pool_doc(a,b,{"days":{c:a}},d,c)["waiting_global"];assert "BIGIPO.T"in wg and "IPO.T"not in wg
def test_p_37(tmp_path):
 import os;from unittest.mock import patch;import global_universe as gu;from test_security_and_invariants import AS_OF,_v51_min_rt;rt,d=_v51_min_rt(tmp_path/"V213Runtime"),tmp_path/"Cache"/"sec_pit";d.mkdir(parents=True);c=[{"start":f"{y}-{m:02d}-01","end":f"{y}-{m + 2:02d}-{30 if m + 2 in (6,9) else 31}","val":0.2*1.3**(y-2024)*1e8,"filed":(date(y,m+2,28)+timedelta(days=20)).isoformat(),"form":"10-Q"}for y in(2024,2025,2026)for m in(1,4,7,10)];gu.write(d,{"v":2,"cik":1,"facts":{"us-gaap":{"Revenues":{"units":{"USD":c}}}}});(rt/"data/cache/sec_universe/latest.json").write_text(json.dumps({"records":{"0000000001":{"t":"T1","n":"Name 1","s":"3674","c":1}}}),encoding="utf-8");e=rt/"data/cache/universe_prices/bars"/"T1.json"
 for n,a in((35,False),(300,True)):
  e.write_text(json.dumps([[int((AS_OF-timedelta(days=n-j)).strftime("%Y%m%d")),20.0,20.0,1e6]for j in range(n)]),encoding="utf-8")
  with patch.dict(os.environ,{"II_FAST_CACHE_DISABLE":"1"}):
   b=dp.evaluate_us(dp.Inputs(rt),["0000000001"],[AS_OF])[AS_OF]["T1"]
  assert b["exit_reason"]==RTBM and b["ready"]is a and b["wait_reason"]==(None if a else "COLD_START_NO_BARS")
import json
import sys
from datetime import date,datetime,timedelta,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import build_identity_shards as bis
import build_price_shards as yts
import v345_collect as vc
NOW=datetime(2026,12,14,9,0,tzinfo=timezone.utc)
def test_p_38(tmp_path):
 vc.write_stamped_cache(tmp_path,"nonus_revenue",{"x":1},now=NOW,max_age_hours=1.0);assert vc.load_fresh_cache(tmp_path,"nonus_revenue",NOW+timedelta(seconds=3000))is not None;assert vc.load_fresh_cache(tmp_path,"nonus_revenue",NOW+timedelta(seconds=3599.5))is None
def test_p_39(tmp_path,monkeypatch):
 import global_universe as gu;b=[f"{i:06d}.SZ" for i in range(300)]+[f"{600000 + i}.SS" for i in range(50)]+["DEAD.L","OLD.L"];monkeypatch.setattr(gu,"nonsec_priority_anchors",lambda root:[]);monkeypatch.setattr(gu,"load_global_identity_roster_file",lambda path:(b,{}));c={"DEAD.L":{"s":"FETCH_FAILED","f":1,"a":"2026-12-12"},"OLD.L":{"s":"NO_YAHOO_DATA","f":5,"u":"2026-11-01"}};a=vc._global_price_targets(tmp_path,NOW,c);assert len(a)==vc.GLOBAL_PRICES_ROSTER_SEED==200 and "DEAD.L"not in a and "OLD.L"in a;assert sum(s.endswith(".SS")for s in a[:20])>=5;assert vc._global_price_targets(tmp_path,NOW)==vc._global_price_targets(tmp_path,NOW,{})
def test_p_40(tmp_path,monkeypatch):
 b=NOW.date();ff=lambda f,days:{"s":"FETCH_FAILED","f":f,"a":(b-timedelta(days=days)).isoformat()};assert vc._price_backoff(ff(1,0),b)and not vc._price_backoff(ff(1,1),b);assert vc._price_backoff(ff(2,2),b)and not vc._price_backoff(ff(2,3),b);assert vc._price_backoff(ff(9,13),b)and not vc._price_backoff(ff(9,14),b);assert not vc._price_backoff(None,b)and not vc._price_backoff({"s":"OK","u":b.isoformat()},b);assert not vc._price_backoff({"s":"FETCH_FAILED","f":1},b);monkeypatch.setattr(yts,"fetch_bars",lambda*a:(_ for _ in()).throw(OSError("down")));st=yts.refresh("ZZZZ.L",None,tmp_path,None,None,b,lambda s:None);assert st["s"]=="FETCH_FAILED"and st["a"]==b.isoformat()and "u"not in st
def test_p_41():
 for a in("Goodwill","OtherIntangibleAssets"):
  assert a in yts.BASES_Q and a in yts.BASES_A;assert f"quarterly{a}"in yts.TYPES and f"annual{a}"in yts.TYPES
def test_p_42():
 assert{yts.normalize_quote_currency(c)for c in("GBp","GBx","GBX")}=={"GBX"};assert{c:yts.SUBUNIT_CCY.get(yts.normalize_quote_currency(c))for c in("ZAc","ZAC","ILA","EUR")}=={"ZAc":"ZAR","ZAC":"ZAR","ILA":"ILS","EUR":None};assert set(yts.SUBUNIT_CCY.values())<=set(yts.TARGET_CURRENCIES)
def test_p_43():
 import test_options_and_collectors as toc;b=["Stock Code","Name of Securities","Category","Sub-Category","Board Lot","Trading Currency","RMB Counter"];a=[["List of Securities"],b,["00700","TENCENT","Equity","Equity Securities (Main Board)","100","HKD","80700"],["80700","TENCENT-R","Equity","Equity Securities (Main Board)","100","RMB",""],["00005","HSBC HOLDINGS","Equity","Equity Securities (Main Board)","400","HKD",""]];assert sorted(r[0]for r in bis.parse_feed("hkex-listed",toc.xlsx(a)))==["0005","0700"]
def test_p_44():
 import test_options_and_collectors as toc;f={bis.FEEDS["lse-main-market"],bis.FEEDS["lse-aim"]};c=lambda url:(_ for _ in()).throw(ConnectionResetError("x"))if url in f else toc.fetch(url);d=bis.build(c,datetime(2026,12,1,tzinfo=timezone.utc),({},None),sec_cache=None);a,b=d["skipped_optional_feeds"],d["skipped_optional_feed_errors"];assert a[:2]==["lse-main-market","lse-aim"]and[e.split(":")[0]for e in b]==a;assert b[:2]==["lse-main-market:ConnectionResetError","lse-aim:ConnectionResetError"]
def test_p_45():
 e={"公司代號":"2330","年度":"115","季別":"3","出表日期":"1151110","營業收入":"3000","營業毛利（毛損）淨額":"1800","營業利益（損失）":"1400","本期淨利（淨損）":"1200"};b=lambda url:json.dumps([e]).encode("utf-8")if url==vc.TWSE_IS else b"[]";a,_,f,d=vc.collect_tw_quarterly(b,today=date(2026,12,1));c=a["2330.TW"];assert d["missing_prior_ytd"]==1 and "quarterlyTotalRevenue"not in c;assert{k:c[k][0]["reportedValue"]["raw"]for k in("ytdTotalRevenue_Q3","ytdGrossProfit_Q3","ytdOperatingIncome_Q3","ytdNetIncome_Q3")}=={"ytdTotalRevenue_Q3":3e6,"ytdGrossProfit_Q3":1.8e6,"ytdOperatingIncome_Q3":1.4e6,"ytdNetIncome_Q3":1.2e6};assert{r["metric"]for r in f}>={"ytdGrossProfit_Q3","ytdOperatingIncome_Q3","ytdNetIncome_Q3"}
def test_p_46(tmp_path,monkeypatch):
 assert vc.COLLECTOR_SAFE_STOP_SECONDS<vc.TASK_STOP_SECONDS<=38*60<45*60;(tmp_path/"scripts").mkdir();(tmp_path/"scripts/v345_collect.py").write_text("",encoding="utf-8");b=[];monkeypatch.setattr(vc,"run_all",lambda root,**kw:{"results":[],"failed":0});monkeypatch.setattr(vc,"heal_stale_caches",lambda*a,**k:b.append("heal"));monkeypatch.setattr(vc,"refresh_revenue_consensus",lambda*a,**k:b.append("consensus"));monkeypatch.setattr(vc,"stale_lines",lambda root,now:[]);monkeypatch.setattr(vc.cadence,"append_run_log",lambda*a:None);monkeypatch.setattr(vc,"TASK_STOP_SECONDS",vc.POST_STEP_MIN_SECONDS);assert vc.main(["--runtime-root",str(tmp_path)])==0 and b==[]
from datetime import date
from types import SimpleNamespace
import pytest
import global_universe as gu
def _b(**keys):
 return{k:[{"asOfDate":d,"reportedValue":{"raw":v}}for d,v in a]for k,a in keys.items()}
def test_p_47():
 a=[("10-Q","2026-12-09","2026-10-26")];assert gu.nt_cured_on(a,"NT 10-Q","2026-12-04","2026-12-04")=="2026-12-09";assert gu.nt_cured_on([("10-Q","2026-12-09","2026-07-26")],"NT 10-Q","2026-12-04","2026-10-26")is None
def test_p_48():
 assert[gu._norm_ccy(c)for c in("ILA","ZAC","ZAc","GBX","usd")]==[("ILS",0.01),("ZAR",0.01),("ZAR",0.01),("GBP",0.01),("USD",1.0)];assert gu.fx_usd("ILA",{"ILS":0.3})==pytest.approx(0.003)and gu.fx_usd("ZAC",{})is None and gu.fx_usd("USD",None)==1.0;assert[gu.MARKET_QUOTE_CCY[m]for m in("IL","ZA","UK","JP")]==["ILA","ZAC","GBX","JPY"]
FY_Q=[("2025-03-31",100.0),("2025-06-30",110.0),("2025-12-31",130.0),("2026-03-31",150.0)]
def test_p_49():
 c=[("2025-12-31",460.0)];rm=gu._rows_view(_b(quarterlyTotalRevenue=FY_Q,annualTotalRevenue=c,quarterlyNetIncome=[(d,v/10)for d,v in FY_Q],annualNetIncome=[("2025-12-31",50.0)]),"2026-06-30");assert dict(gu._pit_rows(rm,"quarterlyTotalRevenue","2026-06-30"))["2025-09-30"]==120.0;assert dict(gu._pit_rows(rm,"quarterlyNetIncome","2026-06-30"))["2025-09-30"]==pytest.approx(16.0);rm=gu._rows_view(_b(quarterlyTotalRevenue=FY_Q,annualTotalRevenue=c,quarterlyNetIncome=[(d,v/10)for d,v in FY_Q]),"2026-06-30");assert "2025-09-30"not in dict(gu._pit_rows(rm,"quarterlyTotalRevenue","2026-06-30"))
 for a,b in((345.0,"2026-06-30"),(460.0,"2025-12-30")):
  rm=gu._rows_view(_b(quarterlyTotalRevenue=FY_Q,annualTotalRevenue=[("2025-12-31",a)]),b);assert "2025-09-30"not in dict(gu._pit_rows(rm,"quarterlyTotalRevenue","2026-06-30"))
def test_p_50():
 c=_b(quarterlyTotalRevenue=[("2024-06-30",40.0),("2024-12-31",60.0),("2025-06-30",50.0)],annualTotalRevenue=[("2025-12-31",130.0)]);rm=gu._rows_view(c,"2026-03-31","HK");assert dict(gu._pit_rows(rm,"quarterlyTotalRevenue","2026-03-31"))["2025-12-31"]==80.0;a={f"ytd{b}_Q3":[("2025-09-30",y)]for b,y in(("TotalRevenue",360.0),("GrossProfit",36.0),("OperatingIncome",18.0),("NetIncome",9.0))};q=[("2025-03-31",100.0),("2025-06-30",110.0)];rm=gu._rows_view(_b(quarterlyTotalRevenue=q,quarterlyGrossProfit=[(d,v/10)for d,v in q],**a),"2025-12-31");assert dict(gu._pit_rows(rm,"quarterlyTotalRevenue","2025-12-31"))["2025-09-30"]==150.0;assert dict(gu._pit_rows(rm,"quarterlyGrossProfit","2025-12-31"))["2025-09-30"]==pytest.approx(15.0);del a["ytdNetIncome_Q3"];rm=gu._rows_view(_b(quarterlyTotalRevenue=q,**a),"2025-12-31");assert "2025-09-30"not in dict(gu._pit_rows(rm,"quarterlyTotalRevenue","2025-12-31"))
PAIR_Q=[("2025-06-30",100.0),("2025-12-31",120.0),("2026-03-31",150.0),("2026-06-30",200.0),("2026-09-30",260.0)]
def test_p_51():
 s=_b(quarterlyTotalRevenue=PAIR_Q,quarterlyAccountsReceivable=[("2025-06-30",50.0),("2026-06-30",150.0),("2026-09-30",170.0)],quarterlyOperatingIncome=[("2025-06-30",5.0),("2026-06-30",30.0)],quarterlyGrossProfit=[("2025-06-30",40.0),("2026-06-30",90.0)],quarterlyOrdinarySharesNumber=[("2025-06-30",100.0),("2026-09-30",110.0)]);b=[d for d,_ in PAIR_Q[-4:]];a=gu._parity_pack(s,"2026-10-31",b,[],PAIR_Q,0.5);assert(1+a[10])/1.5==pytest.approx((150.0/50.0)/(200.0/100.0));assert a[9]==pytest.approx(0.10);assert gu._op_pair(s,"2026-10-31",70.0,None,730.0,None)==(30.0,5.0,200.0,100.0);assert gu._paired_gm_chg(s,"2026-10-31")==pytest.approx(0.45-0.40)
def test_p_52():
 s=_b(quarterlyGoodwill=[("2025-06-30",100.0),("2026-06-30",600.0)]);c,b,a=gu._gw_pack(s,"2026-10-31","2026-06-30",1000.0,-0.01,(1.0,1.0,10.0,10.0),800.0,0.45);assert(c,b,a)==(500.0,None,True);assert gu._gw_pack(s,"2026-10-31","2026-06-30",1000.0,0.01,(1.0,1.0,10.0,10.0),800.0,0.45)[2]is False;assert gu._gw_pack({},"2026-10-31","2026-06-30",1000.0,-0.01,(None,None,1.0,None),None,0.45)==(None,None,False)
def test_p_53():
 a=[("2024-12-31",300.0),("2025-12-31",400.0)];assert gu._audited_residual_bridge([("2025-06-30",90.0),("2025-12-31",110.0),("2026-03-31",120.0)],a,0.2)==(None,None,"QUARTER_FEED_GAP");assert gu._audited_residual_bridge(PAIR_Q[:4],a,0.2)==(None,None,"QUARTER_FEED_GAP")
def test_p_54():
 assert not gu._tw_ym_pit_ok("2026-11",date(2026,12,5))and gu._tw_ym_pit_ok("2026-11",date(2026,12,11))
def test_p_55():
 assert[gu.identity_to_yahoo_symbol(s,v,m)for s,v,m in(("BBD.B","TSX","CA"),("BA.","LSE","UK"),("7203","TSE","JP"),("BRK.B","NYSE","US"))]==["BBD-B.TO","BA.L","7203.T",None];a=_b(quarterlyTotalRevenue=[("2025-06-30",1.0),("2025-12-31",1.0),("2026-06-30",1.0)]);assert not gu.nonsec_needs_repair(a,market="HK")and gu.nonsec_needs_repair(_b(quarterlyTotalRevenue=[("2026-03-31",1.0),("2026-06-30",1.0)]));b=SimpleNamespace(records={"1":{"t":"TSM","s":"3674"}},root=gu.ROOT);assert gu._adr_sic(b,"2330.tw")=="3674"and gu._adr_sic(b,"0000.TW")is None
def test_p_56(tmp_path):
 import json,sqlite3;from unittest.mock import patch;import core_primitives as cp;import publish_sealed_snapshot as pub;from test_security_and_invariants import AS_OF,_v51_min_rt,dp;j=_j;b=dp.Inputs(_v51_min_rt(tmp_path/"rt"));b.fx_rates,b.global_identity={"USD":1.0,"GBP":1.27},{"USDQ.L":{"currency":"USD"}};b.bars=lambda _s:[[int(f"{AS_OF:%Y%m%d}"),0.90,0.90,2e6]]*100;l=gu.evaluate_global_symbol("USDQ.L",j(quarterlyTotalRevenue=1e10),AS_OF,b);assert(l["quote_currency"],l["exit_reason"])==("USD","PRICE_BELOW_MIN");h,f=sqlite3.connect(":memory:"),{};h.executescript(gu.SCHEMA);e={"series":{},"ranked":[],"features":{},"slices":{"1234.TA":[["2026-12-10",1.0,1.0,1.0,1.0,"ILS"]]}};k=SimpleNamespace(cfg={"candidates":{"borderless_global_mode":True}},global_pit=h)
 with patch.object(gu,"run_global_funnel",lambda*a:e),patch.object(gu,"evaluate_global_symbol",lambda s,ser,d,v,**kw:f.setdefault(s,v.price_currencies.get(s))):
  gu._evaluate_global(k,[AS_OF],only={"1234.TA"})
 assert f=={"1234.TA":"ILS"};n=tmp_path/"rt/data/cache/universe_prices/bars"
 for p,o in(("JOX.JO",1e5),("TAX.TA",5e3)):
  (n/cp.bar_cache_name(p)).write_text(json.dumps([[20261101+i,1000.0+i%3,1000.0+i%3,o]for i in range(25)]))
 fx={"USD":1.0,"ZAR":0.055,"ILS":0.28};assert[gu._stage0_tier(tmp_path/"rt",s,{"market":m,"currency":c},fx,5e6,2)for s,m,c in(("JOX.JO","ZA","ZAR"),("TAX.TA","IL","ILS"))]==[None,None];assert[pub.quote_currency(s)for s in("X.TA","X.JO","X.L")]==[("ILS",0.01),("ZAR",0.01),("GBP",0.01)]and pub.quote_currency("X.TA","USD")==("USD",1.0)
def test_p_57():
 a={"quarterlyTotalRevenue":[("2024-06-30",100.0),("2024-12-31",110.0),("2025-06-30",105.0)],"annualTotalRevenue":[("2024-12-31",400.0),("2025-12-31",444.4)]}
 for e in("JP","TW","HK"):
  rm=gu._rows_view(_b(**a),"2026-06-30",e);assert "2025-12-31"not in dict(gu._pit_rows(rm,"quarterlyTotalRevenue","2026-06-30"));assert not gu._semi_cadence(dict(a["quarterlyTotalRevenue"]),e,dict(a["annualTotalRevenue"]))
 b={"2024-06-30":190.0,"2024-12-31":210.0,"2025-06-30":200.0};assert gu._semi_cadence(b,"HK",{"2024-12-31":400.0})and not gu._semi_cadence({**b,"2025-03-31":90.0},"DE");d,c=_b(quarterlyTotalRevenue=[("2026-06-30",1.0)]),_b(quarterlyTotalRevenue=[("2025-12-31",1.0),("2026-06-30",1.0)]);assert gu.nonsec_needs_repair(d,market="DE")and gu.nonsec_needs_repair(d,market="UK")and gu.nonsec_needs_repair(c,market="JP");assert not gu.nonsec_needs_repair(c,market="HK")
def test_p_58():
 s=_b(quarterlyGoodwill=[("2021-06-30",100.0),("2022-06-30",600.0)]);assert gu._gw_pack(s,"2026-10-31","2026-09-30",1000.0,-0.01,(1.0,1.0,10.0,10.0),800.0,0.45)==(None,None,False)
import sys
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_options_and_collectors import PQ_CFG,PQ_DAY,pq_doc,q8,r,t11
def _o(cfo):
 d=pq_doc({"NetCashProvidedByUsedInOperatingActivities":q8(r(cfo)),"PaymentsToAcquirePropertyPlantAndEquipment":q8(r(0.05))});return dp.check(d,t11.facts_metrics(d,7,PQ_DAY),None,PQ_DAY,PQ_CFG)[1]
def test_p_59():
 assert "FCF_POSITIVE_CONFIRMED"in _o(0.3);assert "FCF_POSITIVE_CONFIRMED"not in _o(1.5);fl=[];assert dp.cyclical_peak_phase({"flags":["CASHFLOW_FLOAT_ANOMALY","X"]},{},fl,None)is None and fl==["CASHFLOW_FLOAT_ANOMALY"]
def test_p_60():
 e,c,b=_cfg(top_n=2,buffer=1),"2026-12-01",_d(A=90,B=80,C=70);assert "QUARTER_FEED_GAP"in dp._WG_EXITS
 for d,f in(("BIG.T",3e8),("SMALL.T",5e7)):
  b[d]=_c(d,40,market="JP",eligible=False,exit_reason="QUARTER_FEED_GAP",revenue_ttm_usd=f)
 a=dp.advance(None,c,b,0,e);a.update(names={},last_scores={},last_ranks={});wg=dp.pool_doc(a,b,{"days":{c:a}},e,c)["waiting_global"];assert "BIG.T"in wg and "SMALL.T"not in wg
def test_p_61(tmp_path,monkeypatch):
 assert dp.load_config()["rotation"]["model_version"]=="14.0.0";assert dp.RADAR_EXITS==(None,"REVENUE_TTM_BELOW_MIN","ILLIQUID");a,d1,d2=_cfg(),"2026-12-10","2026-12-11";_g(monkeypatch,{d2:_d(A=90,N=85,B=80,C=70)});_q(tmp_path,d1,_d(A=90,B=80,C=70,D=60),a,mv="10.0.0");dp.run_days(SimpleNamespace(cfg=a),[d2],tmp_path);e=_ledger(tmp_path)["days"][d2];assert e["rebaseline"]=={"from":"10.0.0","to":"14.0.0"}and e["changes"]==0 and e["exited"]=={"D":"POOL_CUTOVER"}
def test_p_62():
 from datetime import date;import global_universe as gu,v342_sec_seal as seal;a=gu.connect();b=[("2025-06-30",105e6),("2025-09-30",146e6),("2025-12-31",210e6),("2026-03-31",350e6),("2026-06-30",620e6),("2026-09-30",980e6)];a.executemany("INSERT INTO fundamentals_pit VALUES ('NBISX', 'quarterlyTotalRevenue', ?, ?, '', ?, 'USD', 2, 'yh')",[(e,e,v)for e,v in b]);a.executemany("INSERT INTO fundamentals_pit VALUES ('NBISX', 'quarterlyGrossProfit', ?, ?, '', ?, 'USD', 2, 'yh')",[(e,e,v*0.58)for e,v in b]);a.execute("INSERT INTO fundamentals_pit VALUES ('NBISX', 'annualTotalRevenue', '2025-12-31', '2026-03-15', '', 530e6, 'USD', 2, 'yh')");d=SimpleNamespace(cfg=dp.load_config(),limits={"dilution_broken_pct":20.0,"atm_block_pct_of_market_cap":50.0},fx_rates={"USD":1.0},global_pit=a,bars=lambda s:[[20261201+i,40.0,40.0,5e5]for i in range(10)]);c={"basis_period":"FPI_ANNUAL","fresh_days":550,"quarter_end":"2025-12-31","revenue_ttm":529.8e6,"revenue_yoy":3.5,"revenue_yoy_prev":None,"stale":False};m,q,fl=dp._fpi_fuse(d,"NBISX",c,date(2026,12,11),"YOY_NOT_CONFIRMED_2Q",[],None,{},d.cfg,is_fpi=True,u_fx=1.0);assert m["quarter_end"]=="2026-09-30"and q is None and "FPI_QUARTERLY_OVERLAY"in fl and m["revenue_yoy"]>5.0
 for k in("STOCK_SPLIT_ADJUSTED","REVERSE_SPLIT_ADJUSTED","SHARE_COUNT_PRO_RATA_SUSPECT","SHARE_COUNT_DISCONTINUITY","FPI_QUARTERLY_OVERLAY","FPI_CROSS_SOURCE_MISMATCH","CURRENCY_MIXED_SERIES","SLOAN_CONTINUING_OPS_BASIS","SLOAN_ROA_SPARED","SEMI_TTM_BRIDGE","TW_MONTHLY_QTD_BRIDGE","ORDER_PREPAY_LEADING","ADR_RATIO_UNVERIFIED"):
  zh=seal._SR_SIG_ZH[k];assert 2<=len(zh)<=40 and all(ord(ch)<=0xFFFF for ch in zh)
import sys
from pathlib import Path
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import serenity_archetypes as sa
CFG_s7=sa.load_config()
BLOAT,FLOAT="CAPEX_BLOAT_LOW_IROIC","CASHFLOW_FLOAT_ANOMALY"
def _l(**o):
 return{"revenue_yoy":0.30,"revenue":4.0e8,"revenue_prior":3.0e8,"ebit":-70.5e6,"ebit_prior":-177.2e6,"ebit_ttm":-783e6,"capex_to_revenue":0.40,"invested_capital":5.0e9,**o}
@pytest.mark.parametrize("sic,text",[(None,"生技醫療業"),("7370",""),("2836",""),("4581","")])
def test_ttm_loss_with_narrowing_quarter_cannot_bypass_capex_bloat(sic,text):
 r=sa.precision_score_v5("X",sic,text,_l());assert r["archetype"]!="FINANCIAL_EXCHANGE_INFRA"and BLOAT in r["flags"]and r["dampers"]["fragility"]<=0.6066
def test_p_63():
 assert BLOAT not in sa.precision_score_v5("X","7370","",_l(ebit_ttm=9e8))["flags"];assert BLOAT in sa.precision_score_v5("X","7370","",_l(ebit=None,ebit_prior=None))["flags"]
def test_p_64():
 m={"revenue_yoy":0.25,"revenue_ttm":25.74e8,"fcf_ttm":84.84e8,"fcf_margin":2.52,"net_income":1e8,"cfo":9e9,"total_assets":3e10};r=sa.precision_score_v5("X",None,"日本・Information & Communication",m);a=sa.precision_score_v5("X",None,"日本・Information & Communication",{**m,"fcf_margin":None,"fcf_ttm":None});assert FLOAT in r["flags"]and FLOAT not in a["flags"]and r["score"]==a["score"]and m["fcf_margin"]==2.52;assert FLOAT in sa.precision_score_v5("X",None,"",{"revenue_ttm":1.0,"fcf_ttm":1.18})["flags"]
def test_p_65():
 r=sa.precision_score_v5("X","7370","",{"revenue_yoy":0.3,"fcf_margin":-1.5,"fcf_ttm":-3e8,"revenue_ttm":2e8});assert FLOAT not in r["flags"]and "FCF_BURN_DAMPER"in r["flags"]
@pytest.mark.parametrize("text,arch",[("韓國・신탁업 및 집합투자업","FINANCIAL_EXCHANGE_INFRA"),("韓國・전동기, 발전기 및 전기 변환 · 공급 · 제어 장치 제조업","HARDWARE_SUPPLY_BOTTLENECK"),("韓國・건물 건설업","HARDWARE_SUPPLY_BOTTLENECK"),("日本・Construction","HARDWARE_SUPPLY_BOTTLENECK"),("日本・Wholesale Trade","CONSUMER_BRAND_PLATFORM"),("日本・Other Products","CONSUMER_BRAND_PLATFORM"),("日本・Real Estate","FINANCIAL_EXCHANGE_INFRA"),("綠能環保","ENERGY_COMMODITY_CYCLICAL"),("交通运输、仓储和邮政业","ENERGY_COMMODITY_CYCLICAL"),("先進封裝與載板（CoWoS／ABF／玻璃） packaging Glass and Ceramics Products","HARDWARE_SUPPLY_BOTTLENECK"),("電氣化關鍵戰略金屬（銅／稀土／工業氣體） strategic_metals_copper_rare_earth 電器電纜","ENERGY_COMMODITY_CYCLICAL"),("香港市場標的 中國農業銀行","FINANCIAL_EXCHANGE_INFRA"),])
def test_multilingual_sector_keywords(text,arch):
 r=sa.classify_archetype("X",None,text,{},CFG_s7);assert(r["basis"],r["archetype"])==("KEYWORD",arch)
def test_p_66():
 b=[k for a in CFG_s7["archetypes"].values()for k in a["keywords"]];assert len(b)==len(set(b))and all(k==k.lower()for k in b);assert sa.classify_archetype("X",None,"香港市場標的 汽車之家",{},CFG_s7)["basis"]!="KEYWORD"
@pytest.mark.parametrize("ic",[5.0e9,0.0,-1.0e8,None])
def test_ttm_loss_capex_bloat_regardless_of_invested_capital(ic):
 r,a=sa.precision_score_v5("X","7370","",_l(invested_capital=ic)),sa.precision_score_v5("X","7370","",_l());assert BLOAT in r["flags"]and r["dampers"]["fragility"]==a["dampers"]["fragility"]
def test_p_67():
 a,b=(sa.precision_score_v5("X","7370","",_l(ebit_ttm=9e8,invested_capital=ic))for ic in(5.0e9,-1.0e8));assert BLOAT not in b["flags"]and a["flags"]==b["flags"]and a["score"]==b["score"]
import io
import json
import shutil
import sqlite3
import sys
import zipfile
from datetime import date,datetime,timezone
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import build_identity_shards as bis
import build_price_shards as bps
import global_universe as gu
import v345_collect as vc
def test_p_68(monkeypatch):
 d=[["x"],["TIDM","Issuer Name","Instrument Name","MiFIR Identifier Code","ICB Super-Sector Name","Trading Currency","LSE Market"]];d+=[r.split("|")for r in("RPI|RPI PLC|ORD|SHRS|Tech|GBX|MAIN MARKET","RR.|RR PLC|ORD|SHRS|Ind||MAIN MARKET","SMSN|SAMSUNG|GDR|DPRS|Tel|USD|MAIN MARKET","PFX|P|8% PREF|SHRS|Bank|GBP|MAIN MARKET","ISF|I|ETF|ETFS|F|GBX|MAIN MARKET","IQE|IQE PLC|ORD|SHRS|Tech|GBX|AIM")];h=io.BytesIO()
 with zipfile.ZipFile(h,"w")as z:
  z.writestr("xl/worksheets/sheet1.xml",'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'+"".join("<row>"+"".join(f'<c t="inlineStr"><is><t>{v}</t></is></c>' for v in r)+"</row>" for r in d)+"</sheetData></worksheet>")
 b=h.getvalue();assert[(r[0],r[6],r[7])for r in bis.parse_feed("lse-main-market",b)]==[("RPI","COMMON_STOCK","GBX"),("RR.","COMMON_STOCK","GBX"),("SMSN","ADR","USD"),("PFX","PREFERRED_STOCK","GBP")];assert bis.parse_feed("lse-aim",b)==[["IQE","LSE","UK","United Kingdom","IQE PLC",None,"COMMON_STOCK","GBX"]];assert bis.feed_sectors("lse-main-market",b)=={"RPI.L":"Tech","RR.L":"Ind","SMSN.L":"Tel","PFX.L":"Bank"};assert bis.feed_sectors("lse-aim",b"[]")=={};c=json.dumps({"data":{"instrumentListing":{"rows":[{"symbol":"VOLV B","sector":"Industrials"}]}}}).encode();assert[bis.feed_sectors(f,c)for f in("nasdaq-stockholm-first-north","nasdaq-hel","nasdaq-cph","nasdaq-ice")]==[{f"VOLV-B.{s}":"Industrials"}for s in("ST","HE","CO","IC")];a,e=[],bis.FEEDS["lse-aim"].split("#")[0];monkeypatch.setattr(bis,"_LSE_BOOK",{});monkeypatch.setattr(bis,"_fetch",lambda u:a.append(u)or(json.dumps({"Data":[{"downloadLink":e}]}).encode()if u.endswith(".json")else b));assert bis.http_get(bis.FEEDS["lse-main-market"])==bis.http_get(bis.FEEDS["lse-aim"])==b and a[1:]==[e];a.clear();monkeypatch.setattr(bis,"_fetch",lambda u:b"ok"if a else a.append(u)or(_ for _ in()).throw(TimeoutError()))
 with patch.object(bis.time,"sleep"):
  assert bis.http_get("https://x.cn/")==b"ok"and a==["https://x.cn/"]
def bars(d0,d1,px,adj=None):
 return[[d,px,adj or px,900]for d in range(d0,d1)]
def refresh(tmp,mp,old,chunks,repair=None):
 a=[];bps.write_cache_atomic(bps.bars_file(tmp,"ZZ"),old);mp.setattr(bps,"_fetch_bars_with_meta",lambda t,f,lim,s,e,sl:(a.append(s),chunks[len(a)-1])[1]);st=bps.refresh("ZZ",None,tmp,None,None,date(2026,12,11),None,repair);return st,bps.load_bars(tmp,"ZZ"),a
def test_p_69(tmp_path,monkeypatch):
 ts=int(datetime(2026,12,9,tzinfo=timezone.utc).timestamp());ev={"a":{"date":ts,"numerator":3.0,"denominator":1.0},"b":{"date":ts,"numerator":2,"denominator":2},"c":1};assert bps.parse_bars_with_meta(json.dumps({"chart":{"result":[{"timestamp":[ts],"indicators":{"quote":[{"close":[1.0]}]},"events":{"splits":ev}}]}}).encode())[2]==[[20261209,3.0,1.0]];st,c,a=refresh(tmp_path,monkeypatch,bars(20261123,20261131,300.0)+bars(20261201,20261205,300.0),[(bars(20261201,20261212,100.0),"USD",[[20261209,3.0,1.0]])]);assert{b[1]for b in c}=={100.0}and c[0][3]==2700 and st["sp"]==[[20261209,3.0,1.0]]and st["sp_ok"]==1 and a==[date(2026,11,27)];_,c,_=refresh(tmp_path,monkeypatch,bars(20261123,20261131,1.0),[(bars(20261201,20261212,10.0),None,[[20261201,1.0,10.0]])]);assert{b[1]for b in c}=={10.0}and c[0][3]==90;_,c,a=refresh(tmp_path,monkeypatch,bars(20261120,20261131,50.0,40.0),[(bars(20261127,20261205,50.0,38.0),None,[])]);assert abs(c[0][2]-38.0)<1e-9 and len(a)==1;e=bps.request_start(date(2026,12,11),bps.HISTORY_YEARS);_,c,a=refresh(tmp_path,monkeypatch,bars(20261120,20261125,100.0),[(bars(20261201,20261205,140.0),None,[]),(bars(20261201,20261205,70.0),None,[])]);assert a[1]==e and{b[1]for b in c}=={70.0};d,f=bars(20261101,20261111,80.0)+bars(20261111,20261121,40.0),[1];st,_,a=refresh(tmp_path,monkeypatch,d,[(bars(20261118,20261121,40.0),None,[])],[0]);assert "sp_ok"not in st and a==[date(2026,11,13)];st,c,a=refresh(tmp_path,monkeypatch,d,[(bars(20261101,20261121,40.0),None,[])],f);assert a==[e]and f==[0]and st["sp_ok"]==1 and{b[1]for b in c}=={40.0};assert bps._rebase([[20261120,0.0,0.0,0]],[[20261120,0.0,0.0,0]],[[20261125,0,1]],[])is False
def test_p_70(tmp_path):
 shutil.copytree(ROOT/"config",tmp_path/"config");h=datetime(2026,12,14,9,tzinfo=timezone.utc);f=lambda e,v=1e9:{"asOfDate":e,"currencyCode":"TWD","reportedValue":{"raw":v}};q=[f(f"{e}-30")for e in("2025-09","2025-12","2026-03","2026-06","2026-09")];c={"quarterlyTotalRevenue":q,"annualTotalRevenue":[f(f"{y}-12-31")for y in range(2022,2026)],"trailingOperatingRevenue":[f("2026-06-30")],"quarterlyNonCurrentDeferredRevenue":q,"quarterlyIssuanceOfCapitalStock":q};assert set(c)<=set(bps.TYPES)and "F-3ASR"in vc.SHELF_FORMS and vc._observed_ccy(c)=="TWD"and vc._observed_ccy({})is None;d=[]
 with patch.object(gu,"select_nonsec_batch",lambda*a,**k:(["TSM","SAP.DE"],1,2)):
  vc.collect_nonsec_fundamentals(tmp_path,h,fetch=lambda u:d.append(u)or(json.dumps({"timeseries":{"result":[c]}}).encode()if "yahoo"in u else b"[]"),force=True,sleep_fn=lambda s:None)
 assert sum(f"period1={int(h.timestamp()) - 8 * 365 * 86400}&"in u for u in d)==2;db=sqlite3.connect(tmp_path/gu.DEFAULT_REL);assert dict(db.execute("SELECT symbol, source_id FROM filings_cursor"))=={"TSM":"nonsec-timeseries-fpi","SAP.DE":"issuer-quarterly"};assert db.execute("SELECT filed_date FROM fundamentals_pit WHERE metric='trailingOperatingRevenue' AND symbol='TSM'").fetchall()==[("2026-09-28",)];b,r=gu.connect(tmp_path/"p.sqlite"),{"symbol":"2330.TW","metric":"m","period_end":"2026-09-30","filed_date":"2026-11-10","observed_at_utc":"2026-12-01T00:00:00Z","value":5.0,"tier":1,"source_id":"tw-mops-openapi"};assert vc._new_pit_rows(b,[r,r])==[r]and gu.upsert_fundamentals(b,[r])==1;assert vc._new_pit_rows(b,[{**r,"observed_at_utc":"2026-12-02T00:00:00Z"}])==[]and len(vc._new_pit_rows(b,[{**r,"value":6.0}]))==1;i={"資料年月":"11511","出表日期":"1151210","公司代號":"3450","營業收入-當月營收":"1200","營業收入-去年當月營收":"600","累計營業收入-當月累計營收":"9000","累計營業收入-去年累計營收":"5000"};m=vc.parse_tw_monthly_feed(json.dumps([i]).encode(),source_id="TWSE",source_url=vc.TWSE_MONTHLY_URL,symbols=["3450.TW"])["3450.TW"]["months"]["2026-11"];assert[m[k]for k in("revenue_twd","revenue_ly_twd","cum_revenue_twd","cum_revenue_ly_twd")]==[1.2e6,6e5,9e6,5e6];assert vc.merge_monthly_history({"2026-11":m},{"2026-11":{"revenue_twd":1.0,"filed":"2027-01-10"}})["2026-11"]["cum_revenue_ly_twd"]==5e6
from datetime import date
from types import SimpleNamespace as NS
import pytest,sympy as sp
import dynamic_pool as dp,global_universe as gu
D,A=date(2026,12,14),pytest.approx
S=lambda c="TWD",**k:{m:[{"asOfDate":d,"currencyCode":c,"reportedValue":{"raw":v}}for d,v in r]for m,r in k.items()}
Q_s9=lambda*v:[(f"202{5 + (i > 2)}-{('06-30', '09-30', '12-31', '03-31')[i % 4]}",x)for i,x in enumerate(v)if x]
I=lambda**k:NS(cfg=dp.load_config(),limits={},fx_rates={"USD":1.0,"TWD":0.03,"GBP":1.3},bars=lambda s:[[20261201+i,50.0,50.0,1e6]for i in range(10)],**k)
def ev(sym,ser,**k):
 m={};return gu.evaluate_global_symbol(sym,ser,D,I(**k),m_out=m)["flags"],m
def test_p_71():
 f,m=ev("2344.TW",S(quarterlyTotalRevenue=Q_s9(21018,0,26625,38253,59843,82331),annualTotalRevenue=[("2024-12-31",81610),("2025-12-31",89406)]));assert(m["revenue_yoy"],m["revenue_yoy_prev"])==A((180427/62781-1,59843/21018-1))and "NONUS_AUDITED_RESIDUAL_BRIDGE"in f;tw={"2026-10":{"revenue_twd":1.2e6,"revenue_ly_twd":65e4},"2026-11":{"revenue_twd":1237863,"revenue_ly_twd":679975}};f,m=ev("3450.TW",S(quarterlyTotalRevenue=Q_s9(0,1855743,2121948,2e6,2.5e6,3755855)),tw_months={"3450.TW":tw});assert(m["revenue_yoy"],m["revenue_yoy_prev"])==A((0.9348,1.0239),abs=1e-4)and "TW_MONTHLY_QTD_BRIDGE"in f;assert not any(gu._tw_ym_pit_ok(y,D)for y in("bad","1800-01",None));h1,h2,h3=sp.symbols("h1:4",positive=True);assert sp.simplify(h3/h1-1-((h2+h3)/(h1+h2)-1)*(h1+h2)/h1)==0;f,m=ev("RPI.L",S("GBP",annualTotalRevenue=[("2024-12-31",280.0),("2025-12-31",323.2)],trailingOperatingRevenue=[("2026-06-30",444.6)]));assert "SEMI_TTM_BRIDGE"in f and(m["revenue_yoy"],m["revenue_yoy_prev"])==A((444.6/323.2-1,323.2/280-1))
def test_p_72():
 mx={"quarterlyTotalRevenue":S("USD",q=Q_s9(1,2))["q"]+S("CLP",q=[("2026-09-30",9.0)])["q"]};g,c,b=gu._ccy_guard(mx);assert(c,b,len(g["quarterlyTotalRevenue"]))==("CLP",True,1)and gu._ccy_guard(mx,"2025-12-31")[1:]==("USD",False);r=lambda inp,ser,sh,sy:gu._split_relief("Y",D,inp,ser,"2026-12-14",[],sh,sy);assert r(NS(split_events=lambda s:[[20260401,2,1]]),{},Q_s9(0,100.0,0,0,0,204.0),1.04)==(A(0.02),"STOCK_SPLIT_ADJUSTED");assert r(NS(split_events=lambda s,a:[[20260401,1,10]]),{},Q_s9(0,100.0,0,0,0,15.0),-0.85)==(A(0.50),"REVERSE_SPLIT_ADJUSTED");assert r(NS(split_events=lambda s,a:[[20260401,1,10]]),{},Q_s9(0,10.0,0,0,0,10.1),0.01)==(0.01,None);eq=lambda x:r(NS(),S(annualIssuanceOfCapitalStock=Q_s9(0,0,x),annualStockholdersEquity=Q_s9(0,1e3,0,0,0,1050)),Q_s9(0,100,0,0,0,120),0.2);assert(eq(1e-9),eq(50))==((None,"SHARE_COUNT_PRO_RATA_SUSPECT"),(0.2,None));assert gu._prepay(S(quarterlyCurrentDeferredRevenue=Q_s9(10,10,9,9,9,20),quarterlyNonCurrentDeferredRevenue=Q_s9(5,5,5,5,5,10)),"2026-12-14")==(A(1.0),30);w="WeightedAverageNumberOfDilutedSharesOutstanding";d=[{"end":"2025-09-30","val":v,"filed":f}for v,f in((10,"2025-11-01"),(30,"2026-11-01"))];assert[x["val"]for x in gu.compact_facts({"facts":{"us-gaap":{w:{"units":{"u":d}}}}},D)["facts"]["us-gaap"][w]["units"]["u"]]==[10,30];assert gu._ACCT["계약부채"]=="CurrentDeferredRevenue"and "ORDER_PREPAY_LEADING"in gu.POSITIVE_SIGNAL_FLAGS
def test_p_73():
 c=gu.connect();a=[("quarterlyTotalRevenue",*x)for x in Q_s9(100,110,120,130,150,180)]+[("annualTotalRevenue","2025-12-31",450)];c.executemany("INSERT INTO fundamentals_pit VALUES ('TSMX', ?, ?, ?, '', ?, 'TWD', 2, 'y')",[(m,e,e,v)for m,e,v in a]);o=lambda rev:gu.fpi_overlay("TSMX",{"quarter_end":"2025-12-31","basis_period":"FPI_ANNUAL","revenue_ttm":rev},D,I(global_pit=c));g=o(13.5);assert(g["quarter_end"],g["flags"][0],g["metrics"]["revenue_yoy"])==("2026-09-30","FPI_QUARTERLY_OVERLAY",A(180/110-1));assert o(67.5)=={"mismatch":True,"flags":["FPI_CROSS_SOURCE_MISMATCH"]}
import serenity_archetypes as sa
import sympy as sp
ON=sa.load_config()
V=ON["precision_v5"]["valuation"]
OFF={**ON,"precision_v5":{**ON["precision_v5"],"valuation":{**V,"enabled":False}}}
ps=lambda c=ON,**o:sa.precision_score_v5("X","3674","",{"revenue_yoy":0.5,"revenue_yoy_prev":0.5,**o},cfg=c)
pv=lambda m,g,**o:sa.valuation_payback_multiplier({"ev_usd":m,"gp_run_usd":1,**o},g,V)
def test_t40_74():
 m,g,z=sp.symbols("m g z",positive=True);n,h=sp.log(1+g*m)/sp.log(1+g),(1+z)*sp.log(1+z)/z;assert sp.limit(n,g,0)==m and sp.diff(n,m).is_positive and sp.simplify(sp.diff(h,z)-(z-sp.log(1+z))/z**2)==0;assert sp.simplify(sp.diff(n,g)*sp.log(1+g)**2*(1+g)*(1+g*m)/m-g*(h.subs(z,g)-h.subs(z,g*m)))==0;dm,dg=(sp.lambdify((m,g),sp.diff(n,x))for x in(m,g));ms,gs=[1.01+5*i for i in range(40)],[0.01+0.05*j for j in range(30)];assert all(dm(a,b)>0>dg(a,b)and pv(a+5,b)[0]<=pv(a,b)[0]<=pv(a,b+0.05)[0]for a in ms for b in gs)
def test_p_75():
 b,lo,hi,sh=ps(),ps(ev_usd=7,gp_run_usd=1),ps(ev_usd=70,gp_run_usd=1),ps(OFF,ev_usd=70,gp_run_usd=1);assert pv(None,0.5)==(1.0,None)and b==ps(ev_usd=70)==ps(OFF);assert sh["score"]==lo["score"]==b["score"]>hi["score"]and sh["valuation_asymmetry"]["p_val_raw"]==hi["valuation_asymmetry"]["p_val"]==0.7529;p,a=pv(70,0.8,revenue_yoy_prev=-0.45);assert a["g_anchored"]==0.01 and a["payback_years"]>50 and p==0.6
def test_p_76():
 d=lambda c=ON,**o:ps(c,shares_yoy=-0.04,**o)["dampers"]["dilution"];assert d(owner_fcf_ttm=5,buyback_ttm=3)==d(fcf_ttm=6,sbc_ttm=1,buyback_ttm=3)==1.02;assert{d(owner_fcf_ttm=-1,buyback_ttm=3),d(owner_fcf_ttm=5,buyback_ttm=8),d(buyback_ttm=3),d(OFF,owner_fcf_ttm=5,buyback_ttm=3),d(owner_fcf_ttm=5,buyback_ttm=3,has_atm=True)}=={1.0};import v342_sec_seal as seal;assert{"INFLECTION_BRIDGE_CONFIRMED","TW_MONTHLY_3M_BRIDGE"}<=set(seal._SR_SIG_ZH);nv,hi={"revenue_yoy":1.03,"net_income":226.3,"cfo":203.7,"total_assets":150},"SLOAN_ACCRUAL_HIGH";r,bl=ps(**nv),ps(**{**nv,"revenue_yoy":0.1});assert hi in r["forensic"]["flags"]and hi in bl["flags"]and hi not in r["flags"];assert r["dampers"]["sloan"]==1.0>bl["dampers"]["sloan"]and "SLOAN_ROA_SPARED"in r["flags"]
from datetime import date
from types import SimpleNamespace
import bottleneck_top20_v3 as top,dynamic_pool as dp
CFG_s11,Q_s11=dp.load_config(),"2026-09-30"
U=lambda xs,k:{"units":{"shares":[dict(zip(k,x))for x in xs]}}
sy=lambda a,b,w=(),ev=():top.split_adjusted_shares({"facts":{"dei":{"EntityCommonStockSharesOutstanding":U([("2025-11-17",a,"2025-11-19"),("2026-11-16",b,"2026-11-17")],("end","val","filed"))},"us-gaap":{"WeightedAverageNumberOfDilutedSharesOutstanding":U(w,("start","end","val","filed"))}}},Q_s11,ev)
blocked=lambda y:dp.gate_reason({"stale":False,"shares_yoy":y},False,None,{"price_ok":True,"dv_ok":True},None,{CFG_s11["gates"]["dilution_pct_policy_key"]:25},CFG_s11)=="DILUTION_BLOCK"
def test_t36_77():
 ev=dp.Inputs.split_events(SimpleNamespace(_sp={"POWL":{"sp":[[20260402,3,1],[20270101,2,1],["x"]]}}),"POWL",date(2026,12,11));w0,w1=("2025-07-01","2025-09-30",12.167,"2025-11-19"),("2026-07-01",Q_s11,36.68,"2026-11-17");assert ev==[[20260402,3.0,1.0]]
 for y,_,f in(sy(12.092,36.458,[w0,(*w0[:2],36.502,"2026-11-17"),w1]),sy(12.092,36.458,[w0,w1],ev)):
  assert abs(y-0.005)<0.001 and f==["STOCK_SPLIT_ADJUSTED"]and not blocked(y)
 eq={"facts":{"dei":{"EntityCommonStockSharesOutstanding":U([("2025-11-19",10,"2025-11-19"),("2026-11-16",102,"2026-11-17")],("end","val","filed"))},"us-gaap":{"WeightedAverageNumberOfDilutedSharesOutstanding":U([(*w0[:2],10,"2025-11-19"),(*w0[:2],100,"2026-11-17"),(*w1[:2],102,"2026-11-17")],("start","end","val","filed"))}}};assert abs(top.split_adjusted_shares(eq,Q_s11)[0]-0.02)<1e-6;assert blocked(sy(12.092,36.458)[0])and blocked(sy(10,13.29)[0])and blocked(sy(10,60)[0])and top._shares_yoy(60,10)==5.0;y,_,f=sy(10,3,ev=[[20260402,1.0,10.0]]);assert blocked(y)and f==["REVERSE_SPLIT_ADJUSTED"]and sy(10,4)==(None,None,["SHARE_COUNT_DISCONTINUITY"])
def test_t37_78():
 q=lambda v:{e:{"val":v/4}for e in("2025-12-31","2026-03-31","2026-06-30",Q_s11)};sb=lambda**s:dp._sloan_basis(lambda pk,t:s.get(pk,{}),Q_s11,9424.0,3929.0,True);assert sb(pq_fvg=q(6498),pq_nid=q(2000),pq_cfd=q(100))=={"net_income":926.0,"cfo":3829.0,"sloan_cont_ops":True};assert sb(pq_nic=q(7424))["net_income"]==7424.0 and sb(pq_nic={Q_s11:{"val":1800.0}})==sb(pq_fvg=q(-2e3),pq_nid=q(-500))==sb()=={"net_income":9424.0,"cfo":3929.0}
def test_p_79():
 i=lambda a,b:{"units":{"USD":[{"end":"2025-09-30","val":a,"filed":"2025-10-30"},{"end":Q_s11,"val":b,"filed":"2026-10-30"}]}};c={"facts":{"us-gaap":{"ContractWithCustomerLiabilityCurrent":i(100e6,150e6),"DeferredRevenueNoncurrent":i(50e6,120e6)}}};of=lambda ry:dp._order_flags(None,c,Q_s11,"2026-11-01",1e9,ry,None);assert dp._prepay(c,Q_s11,"2026-11-01",1e9,{})=={"prepayment_yoy":0.8}and of(0.75)==["PREPAYMENT_RPO_CONFIRMED"]and of(0.3)[1]=="ORDER_PREPAY_LEADING"
def test_p_80(tmp_path,monkeypatch):
 import global_universe as gu;m={"basis_period":"FPI_ANNUAL","fresh_days":550,"quarter_end":"2025-12-31","revenue_yoy_prev":None};ov={"metrics":{"quarter_end":Q_s11,"revenue_yoy_prev":0.55,"revenue_ttm":5.0},"quality":None};monkeypatch.setattr(dp.t11,"fpi_overlay",lambda*a:ov,raising=False);b=lambda q,kl=(),mm=m:dp._fpi_fuse(None,"NBIS",mm,date(2026,12,11),q,[],None,{"kl":kl},CFG_s11);assert b("YOY_NOT_CONFIRMED_2Q")==({"quarter_end":Q_s11,"revenue_yoy_prev":0.55},None,["FPI_QUARTERLY_OVERLAY"]);dm={**m,"shares_yoy":0.4,"rpo_yoy":0.35};ov["metrics"].update(shares_yoy=None,rpo_yoy=None,offerings_12m=None);fm=b("YOY_NOT_CONFIRMED_2Q",mm=dm)[0];assert(fm["shares_yoy"],fm["rpo_yoy"],b("DILUTION_BLOCK",mm=dm)[1])==(0.4,0.35,"DILUTION_BLOCK")and blocked(fm["shares_yoy"]);assert b("LATE_FILING_NOTICE",[["LATE_FILING_NOTICE","2026-12-01","NT 20-F"]])[1]=="LATE_FILING_NOTICE";ov["mismatch"]=True;assert b(None)==(m,None,["FPI_CROSS_SOURCE_MISMATCH"]);rt,f,fc,d,e=tmp_path/"rt",tmp_path/"Cache/sec_pit",tmp_path/"fc",date(2026,12,11),"0000999999";wt=lambda rel,s:((p:=rt/"data/cache"/rel).parent.mkdir(parents=True,exist_ok=True),p.write_text(s));wt("sec_universe/latest.json",'{"records":{"0000999999":{"c":999999,"t":"FXF","n":"FX FPI","s":"3674"}}}');wt("prices/latest.json",'{"fx":{"rates":{"TWD":{"usd_per_unit":0.03}}}}');wt("universe_prices/bars/FXF.json",str([[20261001+i,50.0,50.0,5e5]for i in range(28)]+[[20261201+i,50.0,50.0,5e5]for i in range(11)]));f.mkdir(parents=True);fc.mkdir();gu.write(f,{"v":2,"cik":999999,"facts":{"ifrs-full":{"Revenue":{"units":{"TWD":[{"start":f"{y}-01-01","end":f"{y}-12-31","val":v,"filed":f"{y + 1}-04-15","form":"20-F"}for y,v in((2024,1e10),(2025,1.6e10))]}}}}});monkeypatch.setattr(dp.t11,"fpi_overlay",lambda*a:None)
 with dp.Inputs(rt,cfg=CFG_s11,fast_cache_dir=fc)as i1:
  assert dp.evaluate_us(i1,[e],[d])[d]["FXF"]["exit_reason"]=="YOY_NOT_CONFIRMED_2Q"
 monkeypatch.setattr(dp.t11,"fpi_overlay",lambda*a:{"quarter_end":Q_s11,"metrics":{"quarter_end":Q_s11,"revenue_yoy":0.6,"revenue_yoy_prev":0.5,"revenue_acceleration":0.1,"gross_margin":0.55,"gross_margin_change":0.03,"revenue_ttm_usd":6e8,"fcf_ttm":3e7,"sbc_ttm":1e7,"owner_fcf_ttm":2e7,"buyback_ttm":3e8,"shares_yoy":-0.04},"quality":None,"flags":["FPI_QUARTERLY_OVERLAY"]})
 with dp.Inputs(rt,cfg=CFG_s11,fast_cache_dir=fc)as w,dp.Inputs(rt,cfg=CFG_s11)as c:
  rw,rc=dp.evaluate_us(w,[e],[d])[d]["FXF"],dp.evaluate_us(c,[e],[d])[d]["FXF"]
 assert rw["eligible"]and rw["score"]==rc["score"]and "CASHFLOW_FLOAT_ANOMALY"not in rw["flags"]
import sys
from datetime import date
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import build_price_shards as bps,public_options_provider_gate as pg,revenue_consensus_quarterly as rq
def test_p_81():
 m,b=[{"cik":1,"lines":["AA"]}],date(2026,12,14);a={"AA":{"u":"2026-12-14","k":1000,"re":5000}};assert bps.plan(m,a,b)==[]and bps.plan(m,a,b,now_ts=8000)==[];assert bps.plan(m,a,b,now_ts=9200)==["AA"];assert bps.bars_file(Path("."),"ADANIGREEN.NS").name=="ADANIGREEN.NS.json"
def test_p_82():
 a=lambda y,e="12-31":{"form":"20-F","start":f"{y}-01-01","end":f"{y}-{e}"};f={"facts":{"ifrs-full":{"Revenue":{"units":{"TWD":[a(y)for y in range(2018,2026)],"USD":[a(2026,"03-31")]}}}}};assert rq.unit_of(f)=="TWD"and{"CAD","INR","CHF"}<=set(rq.CURRENCIES);assert pg._hard(["a: "+pg._EXPIRED,"b: bad"])==["b: bad"]
def test_p_83(tmp_path,monkeypatch):
 import core_primitives as cp,global_universe as gu,v345_collect as vc;(b:=tmp_path/"data/cache/universe_prices/bars").mkdir(parents=True)
 for s in("A.L","B.L","APOLLOHOSP.NS"):
  (b/f"{s}.json").write_text("[]")
 monkeypatch.setattr(gu,"nonsec_priority_anchors",lambda r:["A.L","B.L"]);monkeypatch.setattr(gu,"load_global_identity_roster_file",lambda p:([],{}));monkeypatch.setattr(cp,"global_symbols",lambda r:["APOLLOHOSP.NS"]);a={"A.L":{"u":"2026-12-13"},"B.L":{"u":"2026-12-01"}};assert vc._global_price_targets(tmp_path,vc.datetime(2026,12,14),a)==["APOLLOHOSP.NS","B.L","A.L"]
def test_p_84(tmp_path,monkeypatch):
 import json,time,v342_cadence as cad,v342_cycle as cyc,sync_sealed_snapshot_kv as sync;j,h=[],[];monkeypatch.setattr(cyc,"invoke_step",lambda cmd,cwd,seconds,env=None:h.append(cmd)or(_ for _ in()).throw(cyc.CycleDenied("boom")));monkeypatch.setattr(cad,"append_run_log",lambda r,a,b,c:j.append((a,b,c)));cyc.real_pool(tmp_path,cyc.datetime(2026,12,14,17,tzinfo=cyc.timezone.utc));assert len(h)==1 and j==[("pool","FAILED","CycleDenied")];(l:=tmp_path/"20261214T170000Z-abcdef012345").mkdir();i='{"ok":1}';e=sync.sha(i);(l/"objects.json").write_text(json.dumps({f"blob:v1:{e}":i}));f=[];monkeypatch.setattr(sync,"LEDGER",tmp_path/"ledger.json");monkeypatch.setattr(cyc.put_ledger,"PutGate",lambda r:object());monkeypatch.setattr(sync,"load_ledger",lambda:{e:time.time()});monkeypatch.setattr(sync,"save_ledger",lambda d:None);monkeypatch.setattr(sync,"client_put",lambda*a:f.append(a)or True);assert cyc.upload_option_blobs(tmp_path,l)is True and f==[];monkeypatch.setattr(sync,"load_ledger",lambda:{e:time.time()+9999});monkeypatch.setattr(sync,"client_get",lambda k:i);monkeypatch.setattr(cyc.write_policy.PublicationWriteReservation,"authorize",lambda self,now:True);assert cyc.upload_option_blobs(tmp_path,l)is True and len(f)==1
from datetime import date,datetime,timezone
import pytest
import global_universe as gu
def test_p_85():
 assert gu.sticky_rank(["a","b","c"],{"a":10,"b":12,"c":14},top_n=3)["order"]==["a","b","c"];r=lambda v,f:{"end":"2026-06-30","val":v,"filed":f};b=[r(850,"2026-08-01"),r(102,"2026-08-01"),r(870,"2026-09-01"),r(870,"2026-10-01")];e=gu.compact_facts({"facts":{"us-gaap":{"Revenues":{"units":{"USD":b}}}}},date(2026,12,14));assert[x["val"]for x in e["facts"]["us-gaap"]["Revenues"]["units"]["USD"]]==[102,850,870];a=lambda*d:[{"asOfDate":x,"reportedValue":{"raw":1.0}}for x in d];s={"annualTotalRevenue":a("2024-12-31","2025-12-31"),"quarterlyTotalRevenue":a("2026-06-30")};c=datetime(2026,12,14,tzinfo=timezone.utc);assert not gu.nonsec_needs_repair(s,"2026-11-20T00:00:00Z",c)and gu.nonsec_needs_repair(s,"2026-10-01T00:00:00Z",c)
def test_p_86():
 assert gu._norm_ccy("CNH")==("CNY",1.0)and gu._localize_sector("JP","Machinery")=="日本・精密機械設備";assert gu._wk_norm(0.1,[0,91,182,273,364,455,553],6)==pytest.approx(1.1*91/98-1);assert gu._wk_norm(0.1,[0,91,182,273,364,455,546],6)==0.1;a=[[20261201+i,1500.0]for i in range(5)];assert gu._lse_scale_check("IL","ILS",0.27,a,20261231,"2026-09-30",1e8,5e7,None,[],None,{})==(pytest.approx(0.0027),"ILA",False);s={"quarterlyCurrentDeferredRevenue":[{"asOfDate":"2025-06-30","reportedValue":{"raw":5.0}},{"asOfDate":"2026-06-30","reportedValue":{"raw":10.0}}]};assert gu._prepay(s,"2026-12-14")[0]==pytest.approx(1.0)and gu._prepay(s,"2026-12-14","2026-06-30",1e4)==(None,None)
def test_p_87(tmp_path):
 from types import SimpleNamespace;c=gu.connect(":memory:")
 for y,fx in((2025,0.10),(2026,0.05)):
  gu.upsert_fx_daily(c,[{"ccy":"TRY","rate_date":f"{y}-06-30","usd_per_unit":fx,"source_id":"t"}])
 qs=[("2025-03-31",100.0),("2025-06-30",100.0),("2025-09-30",100.0),("2025-12-31",100.0),("2026-03-31",180.0),("2026-06-30",180.0),("2026-09-30",180.0),("2026-12-31",180.0)];f={"quarterlyTotalRevenue":[{"asOfDate":d,"currencyCode":"TRY","reportedValue":{"raw":v}}for d,v in qs],"quarterlyGrossProfit":[{"asOfDate":d,"currencyCode":"TRY","reportedValue":{"raw":v}}for d,v in qs],"quarterlyOrdinarySharesNumber":[{"asOfDate":"2025-12-31","reportedValue":{"raw":1e7}},{"asOfDate":"2026-12-31","reportedValue":{"raw":1e7}}]};j=gu._read_json(gu.ROOT/"config/dynamic-pool-v1.json");h=SimpleNamespace(cfg=j,global_identity={"AAA.TO":{"name":"Tech Software","market":"CA","currency":"TRY"}},fx_rates={"USD":1.0,"TRY":0.05,"CAD":0.72},global_pit=c,limits={"dilution_broken_pct":20.0,"atm_block_pct_of_market_cap":50.0},bars=lambda _s:[[20261201+i,200.0,200.0,1e6]for i in range(25)]);b={};a=gu.evaluate_global_symbol("AAA.TO",f,date(2026,12,31),h,m_out=b);assert "FX_DEVALUATION_DEFLATED"in a["flags"]and a["yoy"]<0.80;assert a["gross_margin"]is None and "GROSS_MARGIN_COGS_MISSING"in a["flags"]and "VALUATION_GP_PROXY_UPPER"in a["flags"]and b["gp_run_usd"]>0;assert a["industry"]=="加拿大・企業軟體與雲端";e,_,_=gu.select_nonsec_batch(tmp_path,batch_size=5,store={"symbols":{}},fpi_symbols=["ZZZZF","TSM","YYYYY","ASML"],fpi_batch_size=2);assert e[:2]==["ASML","TSM"];c.close()
def test_p_88(monkeypatch):
 import bottleneck_top20_v3 as top,dynamic_pool as dp;d=dp.load_config();monkeypatch.setattr(dp.t11,"fpi_overlay",lambda*a:{"quarter_end":"2026-09-30","metrics":{"quarter_end":"2026-09-30","revenue_yoy_prev":0.4},"quality":None});fm=dp._fpi_fuse(None,"TSM",{"basis_period":"FPI_ANNUAL","quarter_end":"2025-12-31","offerings_12m":2,"late_notices_12m":1,"gross_margin":0.59},date(2026,12,14),None,[],None,{},d)[0];assert(fm["offerings_12m"],fm["late_notices_12m"],"gross_margin"in fm)==(2,1,False);r=lambda v,f:{"start":"2025-01-01","end":"2025-12-31","val":v,"filed":f};c=gu.compact_facts({"facts":{"us-gaap":{"GrossProfit":{"units":{"USD":[r(1200000000,"2026-03-01"),r(90000000,"2026-03-01")]}}}}},date(2026,12,14));assert[x["val"]for x in c["facts"]["us-gaap"]["GrossProfit"]["units"]["USD"]]==[90000000,1200000000];b={"facts":{"us-gaap":{"GrossProfit":{"units":{"USD":[r(9e7,"2026-03-01"),r(1.2e9,"2026-03-01")]}},"Revenues":{"units":{"USD":[r(2e9,"2026-03-01")]}},"CostOfRevenue":{"units":{"USD":[r(8e8,"2026-03-01")]}}}}};assert dp._annual_gp(b,"2026-03-31")==pytest.approx(1.2e9);assert gu._wk_norm(0.1,[0,91,200,350,500,650,748],6)==0.1;assert top._wk_yoy({"start":"2026-01-01","end":"2026-04-08","val":110.0},{"start":"2025-01-01","end":"2025-04-01","val":100.0})==pytest.approx(1.1*91/98-1);assert top.korea_orders("298040.KS",as_of=date(2026,7,15))is None and top.korea_orders("298040.KS",as_of=date(2026,8,1))is not None and top.korea_orders("298040.KS",as_of=date(2027,2,1))is None
import json,sys
from datetime import date,datetime,timedelta,timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import pytest,sympy as sp
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
sys.path.insert(0,str(ROOT/"tests"))
import bottleneck_top20_v3 as bt,core_primitives as cp,dynamic_pool as dp,global_universe as gu,serenity_archetypes as sa,v342_sec_seal as seal,v345_collect as vc
from test_options_and_collectors import PQ_CFG,PQ_DAY,pq_doc,q8,r
def test_t46_89():
 ni,eb,e,b=sp.symbols("ni eb liq fcf",real=True);iw=sp.Min(sp.Max(ni-sp.Max(eb,0),0),sp.Rational(6,100)*e);j=sp.Min(iw,sp.Max(b,0));assert j.subs({ni:10,eb:12,e:500,b:20})==0;assert j.subs({ni:30,eb:2,e:0,b:20})==0;assert(b-j).subs({ni:40,eb:-5,e:1000,b:25})==0;assert(b-j).subs({ni:40,eb:-5,e:1000,b:-10})==-10;m={**sa.load_config()["precision_v5"]["valuation"],"enabled":True};o={**sa.load_config(),"precision_v5":{**sa.load_config()["precision_v5"],"valuation":m}};a={"revenue_yoy":0.45,"revenue_yoy_prev":0.35,"gross_margin":0.62,"gross_margin_change":0.03,"revenue_ttm":140e6,"fcf_ttm":28e6,"fcf_margin":0.20,"owner_fcf_ttm":22e6,"buyback_ttm":18e6,"shares_yoy":-0.03,"ni_ttm":35e6,"ebit_ttm":2e6,"cash":830e6,"short_term_debt":0.0,"long_term_debt":0.0};i=sa.precision_score_v5("CRONX","2834","Pharmaceutical",a,cfg=o);h=sa.precision_score_v5("CRONX","2834","Pharmaceutical",{**a,"ebit_ttm":34e6},cfg=o);assert "NON_OPERATING_INTEREST_WINDFALL"in i["flags"]and i["dampers"]["fragility"]==1.0;assert i["dampers"]["dilution"]==1.0 and h["dampers"]["dilution"]>1.0;fl=["FCF_POSITIVE_CONFIRMED"];dp.cyclical_peak_phase(i,a,fl,None);assert "NON_OPERATING_INTEREST_WINDFALL"in fl and "FCF_POSITIVE_CONFIRMED"not in fl;f=pq_doc({"NetCashProvidedByUsedInOperatingActivities":q8(r(0.22)),"PaymentsToAcquirePropertyPlantAndEquipment":q8(r(0.02)),"FinanceLeasePrincipalPayments":q8(r(0.25))});k,d=gu.facts_metrics_bundle(f,7,PQ_DAY);l=dp._v5_extra_metrics(f,k,PQ_DAY.isoformat(),d);n,c=dp.check(f,k,None,PQ_DAY,PQ_CFG,rev_series=d);assert l["fcf_ttm"]<=0 and "FINANCE_LEASE_CAPEX_DEDUCTED"in c and "FCF_POSITIVE_CONFIRMED"not in c and n is None
def test_t47_90():
 m={"gross_margin":0.78,"gross_margin_change":0.04};fl=["OPERATING_LEVERAGE_CONFIRMED","PREPAYMENT_RPO_CONFIRMED"];th=lambda ar:gu.build_serenity_audit({"archetype":ar},m,fl,{})["thesis_type"];assert(th("HARDWARE_SUPPLY_BOTTLENECK"),th("SOFTWARE_CLOUD_NETWORK"),th("BIOTECH_PHARMA_MEDTECH"),th("CONSUMER_BRAND_PLATFORM"),th(None),th("FINANCIAL_EXCHANGE_INFRA"))==("BOTTLENECK_THESIS","PLATFORM_THESIS","COMMERCIAL_RAMP_THESIS","COMPOUNDER_THESIS","HYBRID","HYBRID");assert gu.archetype_of("ZZZ.T","日本市場標的",None,None)is None;assert sa.classify_archetype("MSG",None,"enterprise message broker software")["archetype"]=="SOFTWARE_CLOUD_NETWORK";assert sa.classify_archetype("IBKR",None,"electronic stockbroker brokerage")["archetype"]=="FINANCIAL_EXCHANGE_INFRA";mk=lambda gp,cost=None:{"facts":{"us-gaap":{"Revenues":q8(r(1.0)),"GrossProfit":q8(r(gp)),**({"CostOfGoodsAndServicesSold":q8(r(cost))}if cost is not None else{})}}};assert bt.sec_fundamentals("CRON",1,mk(1.0))["gross_margin"]is None;assert bt.sec_fundamentals("CORT",2,mk(0.9865,0.0135))["gross_margin"]==pytest.approx(0.9865)
def test_t48_91(tmp_path):
 h=dp.load_config();n=("2025-03-31","2025-06-30","2025-09-30","2025-12-31","2026-03-31","2026-06-30","2026-09-30");c=lambda ccy:{"quarterlyTotalRevenue":[{"asOfDate":d,"currencyCode":ccy,"reportedValue":{"raw":2e8*(1.8 if d[:4]=="2026"else 1.0)}}for d in n]};m=SimpleNamespace(cfg=h,fx_rates={"USD":1.0,"EUR":1.1,"CAD":0.72,"AUD":0.65},limits={"dilution_broken_pct":20.0,"atm_block_pct_of_market_cap":50.0},bars=lambda _s:[[20261101+i,50.0,50.0,4e5]for i in range(25)],global_identity={"FNV.DE":{"name":"FRANCO-NEVADA CORP","market":"DE","currency":"EUR"},"SAP.DE":{"name":"SAP SE","market":"DE","currency":"EUR","sector":"Software"}});assert gu.evaluate_global_symbol("FNV.DE",c("CAD"),date(2026,12,11),m)["exit_reason"]=="UNSPONSORED_SECONDARY_LISTING";assert gu.evaluate_global_symbol("SAP.DE",c("EUR"),date(2026,12,11),m)["exit_reason"]!="UNSPONSORED_SECONDARY_LISTING"
 for p,o in(("6512","Real Estate Operators"),("6798","REIT"),(None,"韓國・기타 금융업"),(None,"日本・不動産業")):
  assert gu.non_operating_financial(p,o,h["quality"])
 b=lambda s,mk,ccy,dv,ar="HARDWARE_SUPPLY_BOTTLENECK",ind="Semiconductors":{"symbol":s,"market":mk,"name":"Acme Semi","currency":ccy,"revenue_ttm_usd":8e7,"yoy":0.65,"gross_margin":0.58,"shares_yoy":0.01,"quarter":"2026-09-30","eligible":False,"ready":True,"exit_reason":"REVENUE_TTM_BELOW_MIN","basis":"V5_CONTINUOUS","liquidity":{"dv":dv},"score":74.0,"flags":[],"archetype":ar,"industry":ind,"equity_capture":"NONE","serenity_audit":{"thesis_type":"BOTTLENECK_THESIS"}};k=dp.dedupe_listings({"ACME.TO":b("ACME.TO","CA","CAD",3e6),"ACM.DE":b("ACM.DE","DE","CAD",5e5),"UNK.KS":b("UNK.KS","KR","KRW",2e6,ar=None,ind="韓國市場標的")});assert k["ACM.DE"].get("duplicate_of")=="ACME.TO"and k["ACM.DE"]["exit_reason"]=="REVENUE_TTM_BELOW_MIN";assert[x["symbol"]for x in dp.discovery_radar(k,set(),h)]==["ACME.TO"];rt=tmp_path/"rt";(rt/"config").mkdir(parents=True);(rt/"data/cache/tw_monthly_feeds").mkdir(parents=True)
 for f in("global-free-sources-v1.json","industry-rotation-v1.json","serenity-ticker-map-v1.json","option-adr-map-v1.json"):
  (rt/"config"/f).write_bytes((ROOT/"config"/f).read_bytes())
 e=[{"公司代號":f"{2000 + i}","營業收入-去年同月增減(%)":"80","累計營業收入-前期比較增減(%)":"60","累計營業收入-當月累計營收":"9000000"}for i in range(120)];(rt/"data/cache/tw_monthly_feeds/twse.json").write_text(json.dumps(e,ensure_ascii=False),encoding="utf-8");l,_,_=gu.select_nonsec_batch(rt,batch_size=20,cfg=h,store={"symbols":{}},fpi_symbols=["ASML","TSM","ARM"],fpi_batch_size=3);assert all(s in l[:45]for s in("ASML","TSM","ARM"));j={"facts":{"ifrs-full":{"Revenue":{"units":{"EUR":[{"start":"2024-01-01","end":"2024-12-31","val":2e10,"form":"20-F"},{"start":"2025-01-01","end":"2025-12-31","val":2.8e10,"form":"20-F"}],"USD":[{"start":"2024-01-01","end":"2024-12-31","val":2.2e10,"form":"20-F"},{"start":"2025-01-01","end":"2025-12-31","val":3.0e10,"form":"20-F"}]}}}}};assert vc.canonical_fpi_currency(j,"ASML")[0]=="EUR"and not hasattr(vc,"FPI_CURRENCY");a=b"<table><tr><td>2026</td><td>in millions</td></tr><tr><td>Period</td><td>Q4</td><td>Q3</td><td>Q2</td><td>Q1</td></tr><tr><td>Revenues</td><td>16</td><td>14</td><td>12</td><td>10</td></tr></table>";assert vc.parse_sec_6k_exhibit(a,filed="2027-02-15",source_url="https://www.sec.gov/Archives/edgar/data/1/000000000126000001/ex.htm",default_currency=None)==[];assert vc.parse_sec_6k_exhibit(b"<p>in millions of EUR</p>"+a,filed="2027-02-15",source_url="https://www.sec.gov/Archives/edgar/data/1/000000000126000001/ex.htm",default_currency=None)[0]["unit"]=="EUR"
def test_p_92(tmp_path):
 k=dp.load_config();j=json.loads((ROOT/"config/thesis-phase-policy-v1.json").read_text("utf-8"))["thresholds"];d={"form":["424B5","424B5"],"filingDate":["2026-11-10","2026-08-05"],"accessionNumber":["0000000001-26-000002","0000000001-26-000001"],"primaryDocument":["a.htm","b.htm"]};l=vc.shelf_and_prospectus(d,1,date(2026,12,11),lambda _u:b"at-the-market offering up to $50 million");assert l["b5"]==["2026-11-10","2026-08-05"];i,h=dp.equity_capture_severity({"shares_yoy":0.03,"gross_margin_change":0.01},None,True,j,k,b5_12m=2);assert i=="MATERIAL_OVERHANG"and "SERIAL_ATM_OVERHANG"in h;assert sa.confidence6({"cik":1,"symbol":"X","gross_margin":0.6,"flags":["SERIAL_ATM_OVERHANG"]})["company_capture_confidence"]=="MEDIUM";a=tmp_path/"ca";(a/"config").mkdir(parents=True);(a/"data/cache").mkdir(parents=True);e={"schema_version":1,"entries":[{"target_market":"US","target_symbol":"TGT","acquirer_market":"US","acquirer_symbol":"ACQ","kind":"ALL_STOCK","exchange_ratio":4.5,"cash_per_share":None,"currency":None,"announced_on":"2026-06-01","expected_close":"2026-Q4","status":"PENDING","status_on":"2026-06-01","source_url":"https://www.sec.gov/Archives/edgar/data/1/000000000126000001/d.htm","source_date":"2026-06-01","review_by":"2026-12-31"}]};(a/"config/corporate-actions-v1.json").write_text(json.dumps(e),encoding="utf-8");b=SimpleNamespace(root=a,_pending_cache={},filings={"TGT":{"kl":[["DELISTING_OR_DEREGISTRATION","2026-11-20","25"]],"k8":[["2026-11-19","1.02"]]}});assert "TGT"in dp.Inputs.pending_for(b,date(2026,12,11));b._pending_cache.clear();b.filings["TGT"]["k8"].append(["2026-11-20","2.01"]);assert "TGT"not in dp.Inputs.pending_for(b,date(2026,12,11));c=seal.actions(a,datetime(2026,12,11,tzinfo=timezone.utc));assert c["TGT"][5]==4.5 and len(c["ACQ"])==5;(a/"data/cache/sec_filings").mkdir(parents=True);(a/"data/cache/sec_filings/latest.json").write_text(json.dumps({"collected_at":"2026-12-11T00:00:00Z","max_age_hours":168.0,"payload":{"records":{"TGT":{"u":"2026-12-10",**b.filings["TGT"]}}}}),encoding="utf-8");assert seal.actions(a,datetime(2026,12,11,tzinfo=timezone.utc))=={};(a/"data/cache/macro_industry").mkdir(parents=True);(a/"data/v342-macro").mkdir(parents=True);(a/"data/cache/macro_industry/latest.json").write_text(json.dumps({"payload":{"as_of":"2026-12-01","company_ranking":[{"ticker":"AAA","phase":"DISCOVERY"}]}}),encoding="utf-8");(a/"data/v342-macro/industry_rotation_latest.json").write_text(json.dumps({"as_of":"2026-12-10","company_ranking":[{"ticker":"AAA","phase":"COMMERCIAL_VALIDATION"}]}),encoding="utf-8");assert dp._macro_phases(a,ref_day=date(2026,12,11))["AAA"]=="COMMERCIAL_VALIDATION";f=seal._deny();assert seal._clean_ind("其他電腦周邊設備（SIC 3577）",f)=="其他電腦周邊設備";assert seal._clean_ind("精準醫療與生物製劑（含抗體與細胞療法、臨床商化產品）",f)=="精準醫療與生物製劑";(a.parent/"Cache/sec_companyfacts/ciks").mkdir(parents=True,exist_ok=True);(a.parent/"Cache/sec_companyfacts/ciks/CIK0000000099.json").write_text(json.dumps({"cik":99,"facts":{"us-gaap":{"RevenueRemainingPerformanceObligation":{"units":{"USD":[{"end":"2026-09-30","filed":"2026-11-01","val":2.4e9,"form":"10-Q"}]}}}}}),encoding="utf-8");(a/"data/cache/active_pool.json").write_text(json.dumps({"asof":"2026-12-11","members":[{"symbol":"PLTRX","cik":99,"archetype":"SOFTWARE_CLOUD_NETWORK","serenity_audit":{"thesis_type":"PLATFORM_THESIS","risk_flags":["SERIAL_ATM_OVERHANG"]}}],"global_top20":[]}),encoding="utf-8");(a/"data/cache/serenity_signals_latest.json").write_text(json.dumps({"generated_at":"2026-12-11T00:00:00Z","signals":[{"symbol":"PLTRX","lifecycle":"ACTIVE"}]}),encoding="utf-8")
 with patch.object(seal,"SCRATCH",a):
  sr=seal.serenity_blocks({"universe":[]})["PLTRX"]
 assert sr["ord_now"]==["RPO $2.4B","SUPPORTED"]and sr["sv"]=="ACTIVE"and "一年內多次申報增發且伴隨 ATM 稀釋"in sr["rf"]
