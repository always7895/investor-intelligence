"""v14.1.0 SymPy formal proofs (Theorems 49..60), counterexample regressions (CE-V14-01..23), and universal property families (PF-1..PF-12)."""
from __future__ import annotations
import json,math,random,sys
from datetime import date,datetime,timedelta,timezone
from pathlib import Path
from types import SimpleNamespace
import pytest,sympy as sp
ROOT=Path(__file__).resolve().parents[1]
if str(ROOT/"scripts")not in sys.path:
 sys.path.insert(0,str(ROOT/"scripts"))
import bottleneck_top20_v3 as top20,core_primitives as cp,dynamic_pool as dp,global_universe as gu
import industry_rotation as ir,revenue_consensus_quarterly as rcq,serenity_archetypes as sa
import v342_cadence as cadence,v342_put_ledger as ledger,v342_sec_seal as seal
RNG=random.Random(20261216)
ENDS8=["2024-12-31","2025-03-31","2025-06-30","2025-09-30","2025-12-31","2026-03-31","2026-06-30","2026-09-30"]
AS_OF=date(2026,12,11)
NOW=datetime(2026,12,11,9,5,tzinfo=timezone.utc)
PROPERTY_FAMILIES={"PF-1":(("v14","test_t57_8"),("si","test_ce1_2"),("si","test_ce133_83"),("si","test_ce136_87"),("si","test_ce142_93"),("si","test_ce144_94")),"PF-2":(("v14","test_ce_v14_07_6"),("v14","test_ce_v14_09_7"),("si","test_p_1"),("si","test_ce18_9"),("si","test_ce116_74"),("ts","PF-2")),"PF-3":(("v14","test_ce_v14_06_0"),("v14","test_ce_v14_01_1"),("v14","test_ce_v14_02_2"),("v14","test_ce_v14_03_3"),("si","test_t29_69"),("si","test_t30_70"),("si","test_t35_85"),("si","test_ce128_78"),("si","test_ce129_79"),("si","test_ce140_91"),("ts","PF-3")),"PF-4":(("v14","test_ce_v14_05_5"),("si","test_p_0"),("si","test_ce132_82"),("si","test_ce138_89")),"PF-5":(("v14","test_ce_v14_04_4"),("si","test_ce121_75"),("si","test_ce126_77")),"PF-6":(("v14","test_ce_v14_08_11"),("si","test_ce12_5"),("si","test_ce125_76"),("si","test_ce126_77")),"PF-7":(("v14","test_ce_v14_08_11"),("v14","test_ce_v14_16_23_14"),("si","test_t5_7"),("si","test_t15_23"),("si","test_ce135_86"),("si","test_ce148_97"),("ts","PF-7")),"PF-8":(("v14","test_ce_v14_08_11"),("v14","test_ce_v14_11_13"),("v14","test_ce_v14_16_23_14"),("si","test_ce26_14"),("si","test_t32_72"),("si","test_t1_60"),("si","test_t22_64"),("ts","PF-8")),"PF-9":(("v14","test_ce_v14_08_10"),("v14","test_ce_v14_08_11"),("v14","test_ce_v14_11_13"),("si","test_ce58_22"),("si","test_ce115_73"),("si","test_ce139_90"),("ts","PF-9")),"PF-10":(("v14","test_t58_9"),("v14","test_p_12"),("si","test_ce134_84"),("si","test_ce141_92"),("si","test_p_98")),"PF-11":(("v14","test_ce_v14_09_7"),("v14","test_ce_v14_08_11"),("v14","test_ce_v14_11_13"),("v14","test_ce_v14_16_23_14"),("si","test_ce39_16"),("si","test_ce45_17"),("si","test_ce146_96"),("ts","PF-11")),"PF-12":(("v14","test_p_12"),("v14","test_ce_v14_16_23_14"),("si","test_ce15_8"),("si","test_ce24_13"),("si","test_ce32_15"),("ts","PF-12"))}
def _q8(vals,unit="USD",lag=30):
 a=[]
 for e,v in zip(ENDS8,vals):
  d=date.fromisoformat(e);a.append({"start":(d-timedelta(days=90)).isoformat(),"end":e,"val":v,"filed":(d+timedelta(days=lag)).isoformat(),"form":"10-Q"})
 return{"units":{unit:a}}
def test_ce_v14_06_0():
 O,C,L,R,k,q=sp.symbols("O C L R k q",positive=True);c=O-(C+sp.Piecewise((0,q<=sp.Rational(1,20)),((q-sp.Rational(1,20))*R,True)));assert sp.simplify(sp.limit(c,q,sp.Rational(1,20),"-")-sp.limit(c,q,sp.Rational(1,20),"+"))==0;assert sp.simplify(sp.diff(O-C,L))==0 and sp.simplify(sp.diff(O-(C+L-sp.Rational(1,20)*R),L))==-1;assert sp.simplify(sp.diff(O-(C+L-sp.Rational(1,20)*R),R))==sp.Rational(1,20);e=c.subs({O:k*O,C:k*C,R:k*R});assert sp.simplify(e-k*c)==0
 for _ in range(80):
  a=RNG.uniform(20e6,500e6);f=RNG.uniform(-0.1,0.35)*a;g=RNG.uniform(0.01,0.15)*a;b=0.05*a;mk=lambda fl_q,scale=1.0:dp._v5_extra_metrics({"cik":1,"facts":{"us-gaap":{"Revenues":_q8([scale*a]*8),"NetCashProvidedByUsedInOperatingActivities":_q8([scale*f]*8),"PaymentsToAcquirePropertyPlantAndEquipment":_q8([scale*g]*8),"FinanceLeasePrincipalPayments":_q8([scale*fl_q]*8),}}},{"quarter_end":"2026-09-30","revenue_ttm":4.0*scale*a},"2026-12-11",{"2026-09-30":{"unit":"USD","val":scale*a}},);lo,hi=mk(b*0.9999),mk(b*1.0001);assert abs(lo["fcf_ttm"]-hi["fcf_ttm"])<=4.0*b*0.0003+1.0;d=RNG.uniform(0.0,0.25)*a;sc=RNG.uniform(0.5,5.0);assert mk(d,sc)["fcf_ttm"]==pytest.approx(sc*mk(d,1.0)["fcf_ttm"],rel=1e-9)
def test_ce_v14_01_1():
 cr,er,iw=sp.symbols("cr er iw",real=True);e=sp.Piecewise((0,cr<=sp.Rational(1,2)),((cr-sp.Rational(1,2))*2,cr<1),(1,True));f=sp.Piecewise((1,er<=sp.Rational(6,100)),(1-(er-sp.Rational(6,100))/sp.Rational(6,100),er<sp.Rational(12,100)),(0,True))
 for g,j,d in((cr,(sp.Rational(1,2),sp.Integer(1)),e),(er,(sp.Rational(6,100),sp.Rational(12,100)),f)):
  for pt in j:
   assert sp.simplify(sp.limit(d,g,pt,"-")-sp.limit(d,g,pt,"+"))==0
 assert sp.simplify(sp.diff(1-(er-sp.Rational(6,100))/sp.Rational(6,100),er))<0;a={"revenue_yoy":0.45,"revenue_yoy_prev":0.35,"revenue_ttm":100.0,"ebit_ttm":5.0,"ni_ttm":35.0,"net_income":35.0,"cfo":30.0,"cfo_ttm":30.0,"total_assets":200.0,"fcf_ttm":28.0,"fcf_margin":0.28,"sbc_to_revenue":0.08};h=sa.precision_score_v5("T","3674","",{**a,"cash":99.99})["score"];i=sa.precision_score_v5("T","3674","",{**a,"cash":100.01})["score"];assert abs(h-i)<0.05;b=sa.precision_score_v5("T","3674","",{**a,"cash":400.0});assert "NON_OPERATING_INTEREST_WINDFALL"in b["flags"]and "SBC_MASKED_FCF"in b["flags"];c=sa.precision_score_v5("T","3674","",{**a,"cash":400.0,"fcf_ttm":-1.0,"fcf_margin":-0.01});assert "NON_OPERATING_INTEREST_WINDFALL"in c["flags"]
 for _ in range(60):
  eb=RNG.uniform(-10.0,20.0);s1=sa.precision_score_v5("T","3674","",{**a,"cash":300.0,"ebit_ttm":eb})["score"];s2=sa.precision_score_v5("T","3674","",{**a,"cash":300.0,"ebit_ttm":eb+1.5})["score"];assert s2+1e-9>=s1
def test_ce_v14_02_2():
 u,g,w,fl=sp.symbols("u g w fl",positive=True);d=sp.Piecewise((1,u<=sp.Rational(5,4)),((sp.Rational(8,5)-u)/sp.Rational(7,20),u<sp.Rational(8,5)),(0,True));gt=d*(sp.sqrt(u)-1)+(1-d)*g
 for pt in(sp.Rational(5,4),sp.Rational(8,5)):
  assert sp.simplify(sp.limit(gt,u,pt,"-")-sp.limit(gt,u,pt,"+"))==0
 b=1-(1-fl)*sp.Piecewise((0,w<=0),(w,w<1),(1,True));assert sp.simplify(sp.limit(b,w,1,"-")-sp.limit(b,w,1,"+"))==0
 for e in(125.0,160.0):
  k,_,_=sa.organic_growth_haircut({"revenue_yoy":e/60.0-1.0,"revenue_ttm":e-1e-3,"revenue_ttm_prior":60.0,"revenue_ttm_2y_ago":100.0});j,_,_=sa.organic_growth_haircut({"revenue_yoy":e/60.0-1.0,"revenue_ttm":e+1e-3,"revenue_ttm_prior":60.0,"revenue_ttm_2y_ago":100.0});assert abs(k-j)<2e-3
 _,h,_=sa.organic_growth_haircut({"revenue_yoy":0.40,"assets_yoy":0.5399,"ma_flag":"ACQUISITION_UNQUANTIFIED"});_,f,_=sa.organic_growth_haircut({"revenue_yoy":0.40,"assets_yoy":0.5401,"ma_flag":"ACQUISITION_UNQUANTIFIED"});assert abs(h-f)<2e-3;a=1.0
 for ay in[0.45+0.01*i for i in range(25)]:
  _,c,_=sa.organic_growth_haircut({"revenue_yoy":0.40,"assets_yoy":ay,"ma_flag":"ACQUISITION_UNQUANTIFIED"});assert c<=a+1e-12;a=c
def test_ce_v14_03_3():
 for o in("3674","7372","2836","1311","6211","5961"):
  a=[100e6*(1.0+0.12*i)for i in range(8)];k={"cik":9,"facts":{"us-gaap":{"Revenues":_q8(a),"GrossProfit":_q8(a)}}};g={"cik":9,"facts":{"us-gaap":{"Revenues":_q8(a)}}};f={"cik":9,"facts":{"us-gaap":{"Revenues":_q8(a),"GrossProfit":_q8([0.99*v for v in a]),"CostOfRevenue":_q8([0.01*v for v in a])}}};c,n=gu.facts_metrics_bundle(k,9,AS_OF);e,j=gu.facts_metrics_bundle(g,9,AS_OF);d,h=gu.facts_metrics_bundle(f,9,AS_OF);b=dp._v5_extra_metrics(k,c,AS_OF.isoformat(),n);m=dp._v5_extra_metrics(g,e,AS_OF.isoformat(),j);l=dp._v5_extra_metrics(f,d,AS_OF.isoformat(),h);assert c["gross_margin"]is None and b["gross_profit"]is None and b["gm_history"]==[];assert sa.precision_score_v5("T",o,"",{**c,**b})["score"]==sa.precision_score_v5("T",o,"",{**e,**m})["score"];assert d["gross_margin"]==pytest.approx(0.99,abs=1e-4)and l["gross_profit"]is not None
def test_ce_v14_04_4():
 f=gu.sticky_rank(["A","B","C"],{"A":77.5,"B":80.0,"C":80.5},top_n=3,buffer=0,min_delta=3.0);assert f["order"].index("B")<f["order"].index("C");d=gu.sticky_rank(["A","B"],{"A":80.0,"B":float("nan"),"C":90.0},top_n=2,buffer=0,min_delta=3.0);assert d["order"]==["C","A"]and d["exits"]["B"]=="UNAVAILABLE";l=[f"S{i:02d}" for i in range(18)]
 for _ in range(150):
  e=RNG.sample(l,RNG.randint(0,14));a={s:round(RNG.uniform(30.0,96.0),2)for s in RNG.sample(l,RNG.randint(8,18))};r1=gu.sticky_rank(e,a,top_n=10,buffer=5,min_delta=3.0);r2=gu.sticky_rank(r1["order"],a,top_n=10,buffer=5,min_delta=3.0);assert r1["order"]==r2["order"];b=r1["order"];n=[s for s in e if s in b]
  for i,y in enumerate(n):
   for x in n[i+1:]:
    if round(a[x]-a[y],6)<3.0:
     assert b.index(y)<b.index(x),(e,a,b,y,x)
  g=[s for s in b if s not in e]
  if g:
   c=min(a,key=lambda s:(-a[s],s))
   if c in g:
    assert b[0]==c
 o=dp.load_config();m=lambda s,sc,idx:{"symbol":s,"cik":idx,"name":f"Co{idx}","market":"US","sic":f"{3500 + idx % 40}","sic_group":f"{35 + idx % 9}","layer":None,"industry":"Semi","score":sc,"basis":"V5_CONTINUOUS","eligible":True,"exit_reason":None,"flags":[],"equity_capture":"NONE","phase":"COMMERCIAL_VALIDATION","yoy":0.5,"quarter":"2026-09-30","ready":True,"wait_reason":None,"why_zh":"","archetype":sa.ARCHETYPES[idx%5]};j={f"P{i:02d}":m(f"P{i:02d}",82.0-i*0.4,i)for i in range(1,31)};h=dp.advance(None,"2026-12-10",j,0,o);k={**j,"SUPER":m("SUPER",95.0,99)}
 for _ in range(o["rotation"]["confirm_days"]):
  h=dp.advance(h,"2026-12-11",k,0,o)
 assert h["order"][0]=="SUPER"
def test_ce_v14_05_5():
 mk=lambda sym,mkt,cik,name,dv,rev=2.8e10,yoy=0.35,gm=0.52,ccy="USD":{"symbol":sym,"market":mkt,"cik":cik,"name":name,"currency":ccy,"eligible":True,"ready":True,"exit_reason":None,"quarter":"2026-09-30","revenue_ttm_usd":rev,"yoy":yoy,"gross_margin":gm,"liquidity":{"dv":dv},"score":80.0,};c={"AMAT":mk("AMAT","US",6951,"Applied Materials Inc",9e8,2.7e10,0.25,0.48),"AAOI":mk("AAOI","US",1158114,"Applied Optoelectronics Inc",8e7,2.7e10,0.25,0.48)};b=dp.dedupe_listings(dict(c));assert b["AMAT"]["eligible"]and b["AAOI"]["eligible"];d={"ASML":mk("ASML","US",937966,"ASML Holding N.V.",1.5e9),"ASML.AS":mk("ASML.AS","NL",None,"ASML Holding N.V.",5e8,ccy="EUR"),"ASME.DE":mk("ASME.DE","DE",None,"ASML Holding N.V.",2e7,ccy="EUR"),};h=dp.dedupe_listings({"ASML.AS":dict(d["ASML.AS"]),"ASME.DE":dict(d["ASME.DE"])});assert sum(1 for r in h.values()if r["eligible"])==1;f=list(d);a=set()
 for _ in range(30):
  RNG.shuffle(f);g=dp.dedupe_listings({k:dict(d[k])for k in f});e=[k for k,r in g.items()if r["eligible"]];assert len(e)==1;a.add(e[0])
 assert len(a)==1
def test_ce_v14_07_6():
 L=sp.Symbol("L",positive=True);c=(L-sp.Rational(1,5))/sp.Rational(1,5);w=sp.Piecewise((0,L<=sp.Rational(1,5)),(c,L<sp.Rational(2,5)),(1,True));b=lambda wb:(1+(sp.exp(L)-1))*sp.exp(-L*wb)-1;assert sp.simplify(b(w).subs(L,sp.Rational(1,2)))==0;assert(w.subs(L,sp.Rational(1,10)),w.subs(L,sp.Rational(3,10)),w.subs(L,sp.Rational(1,2)))==(0,sp.Rational(1,2),1);assert sp.simplify(sp.limit(b(0),L,sp.Rational(1,5),"-")-sp.limit(b(c),L,sp.Rational(1,5),"+"))==0;assert sp.simplify(sp.limit(b(c),L,sp.Rational(2,5),"-")-sp.limit(b(1),L,sp.Rational(2,5),"+"))==0;f=gu.connect(":memory:")
 try:
  d0=date(2023,1,1);a=[]
  for i in range(1500):
   k=d0+timedelta(days=i);m=0.01*math.exp(-0.60*max(0,(k-date(2024,1,1)).days)/365.0)if k<=date(2025,9,30)else 0.01*math.exp(-0.60*(date(2025,9,30)-date(2024,1,1)).days/365.0);a.append({"ccy":"TRY","rate_date":k.isoformat(),"usd_per_unit":m,"source_id":"test"})
  gu.upsert_fx_daily(f,a);l=[100e6*(1.0/(0.01*math.exp(-0.60*max(0,(date.fromisoformat(e)-date(2024,1,1)).days)/365.0)))for e in ENDS8];h={"cik":88,"facts":{"ifrs-full":{"Revenue":_q8(l,unit="TRY")}}};n,g=gu.facts_metrics_bundle(h,88,AS_OF);j,d=dp._deflate_sec_fx(n,g,"TRY",AS_OF,f,{"USD":1.0,"TRY":a[-1]["usd_per_unit"]});assert d is True and j["revenue_yoy_prev"]<n["revenue_yoy_prev"]
 finally:
  f.close()
def test_ce_v14_09_7():
 assert gu.identity_to_yahoo_symbol("RR.","LSE","UK")=="RR.L";assert gu.identity_to_yahoo_symbol("BA.","LSE","UK")=="BA.L";assert gu.identity_to_yahoo_symbol("BBD.B","TSX","CANADA")=="BBD-B.TO";assert gu.identity_to_yahoo_symbol("XYZ.","TSX","CANADA")=="XYZ.TO";assert gu.identity_to_yahoo_symbol("A  B","TSX","CANADA")=="A-B.TO";assert gu.identity_to_yahoo_symbol("ABC/D","TSX","CANADA")=="ABC-D.TO";assert gu.identity_to_yahoo_symbol("700","HKEX","HK")=="0700.HK";assert gu.identity_to_yahoo_symbol("NOVO B","NASDAQ COPENHAGEN","DENMARK")=="NOVO-B.CO";import build_identity_shards as bis;assert bis.canonical_yahoo_ticker("TSX","XYZ.")=="XYZ.TO";assert bis.canonical_yahoo_ticker("TSX","A  B")=="A-B.TO";assert bis.canonical_yahoo_ticker("TSX","ABC/D")=="ABC-D.TO";assert bis.canonical_yahoo_ticker("HKEX","700")=="0700.HK";assert bis.canonical_yahoo_ticker("LSE","RR.")=="RR.L"
 for a,b in cp.markets_registry().items():
  if a and a==b["canonical_suffix"]:
   for c in b["venues"]:
    assert gu.identity_to_yahoo_symbol("ACME.",c,b["market"])==f"ACME{a}";assert gu.identity_to_yahoo_symbol("ACME.B",c,b["market"])==f"ACME-B{a}"
 for e,d in(("GBp","GBP"),("GBX","GBP"),("GBx","GBP"),("ZAc","ZAR"),("ZAC","ZAR"),("ILA","ILS")):
  assert gu.fx_usd(e,{d:2.0})==pytest.approx(0.02,rel=1e-12)
def test_t57_8():
 for _ in range(30):
  b=[]
  for e in ENDS8:
   ed=date.fromisoformat(e);v0=round(RNG.uniform(50e6,400e6),2);f1=(ed+timedelta(days=RNG.randint(25,40))).isoformat();b.append({"start":(ed-timedelta(days=90)).isoformat(),"end":e,"val":v0,"filed":f1,"form":"10-Q"})
   if RNG.random()<0.45:
    f2=(ed+timedelta(days=RNG.randint(60,120))).isoformat();b.append({"start":(ed-timedelta(days=90)).isoformat(),"end":e,"val":round(v0*RNG.uniform(0.9,1.15),2),"filed":f2,"form":"10-Q/A"})
   if RNG.random()<0.25:
    b.append({"start":(ed-timedelta(days=90)).isoformat(),"end":e,"val":999e9,"filed":(ed-timedelta(days=5)).isoformat(),"form":"10-Q"})
  f={"cik":77,"facts":{"us-gaap":{"Revenues":{"units":{"USD":b}}}}};c1=gu.compact_facts(f,AS_OF);c2=gu.compact_facts(c1,AS_OF);assert c1==c2
  for a in(date(2025,11,20),date(2026,6,1),AS_OF):
   c=gu.facts_metrics_bundle(f,77,a)[0];d=gu.facts_metrics_bundle(c1,77,a)[0];assert c==d;g={"cik":77,"facts":{"us-gaap":{"Revenues":{"units":{"USD":[*b,{"start":"2026-10-01","end":"2026-12-31","val":9e11,"filed":(a+timedelta(days=5)).isoformat(),"form":"10-Q"}]}}}}};assert gu.facts_metrics_bundle(g,77,a)[0]==c
def test_t58_9():
 l=sp.Symbol("n_i",positive=True);assert sp.simplify((sp.sqrt(l)+2)-2)>0
 for _ in range(50):
  d=RNG.randint(4,12);b={f"M{i}":[f"S{i}_{j}.TW" for j in range(100 if i==0 else RNG.randint(1,15))]for i in range(d)};e=RNG.randint(d,d*4);k=sum(len(q)for q in b.values());g=gu.fair_nonsec_schedule(b,e);assert len(g)==min(e,k);c={s.split("_")[0][1:]for s in g};assert len(c)==d;f:set[str]=set();a=0
  while len(f)<k:
   h=gu.fair_nonsec_schedule(b,e,skip=f,start=a);assert h;f.update(h);a+=1
  assert a<=math.ceil(k/e)
def test_ce_v14_08_10(tmp_path):
 assert cadence.PUTS_PER_CYCLE==102 and cadence.PUT_LEDGER_CAP==600;lp=tmp_path/"V342State"/"put-ledger.json";lp.parent.mkdir(parents=True,exist_ok=True)
 for _ in range(40):
  e=RNG.choice((240,600));d=RNG.randint(0,e);d0=date(2026,12,RNG.randint(1,10));lp.write_text(json.dumps({"schema":ledger.LEDGER_SCHEMA,"utc_day":d0.isoformat(),"used":d,"cap":e}),encoding="ascii");b=datetime(d0.year,d0.month,d0.day,12,0,tzinfo=timezone.utc);a=d0+timedelta(days=RNG.randint(1,5));c=datetime(a.year,a.month,a.day,1,5,tzinfo=timezone.utc);assert ledger.peek(lp,b)=={"schema":ledger.LEDGER_SCHEMA,"utc_day":d0.isoformat(),"used":d,"cap":e};assert ledger.read(lp,b)=={"schema":ledger.LEDGER_SCHEMA,"utc_day":d0.isoformat(),"used":d,"cap":600};h=ledger.peek(lp,c);f=ledger.read(lp,c);assert h==f=={"schema":ledger.LEDGER_SCHEMA,"utc_day":a.isoformat(),"used":0,"cap":600};g=datetime(2026,11,20,1,0,tzinfo=timezone.utc)
  with pytest.raises(ledger.LedgerDenied):
   ledger.peek(lp,g)
  assert ledger.reserve(lp,c)is True
  with pytest.raises(ledger.LedgerDenied):
   ledger.read(lp,b)
def test_ce_v14_08_11(tmp_path):
 f=seal._deny();assert "("not in seal._clean_ind("半導體製造業（晶圓代工(先進封裝)與測試服務）",f)or seal._clean_ind("半導體製造業（晶圓代工(先進封裝)與測試服務）",f).count("(")==seal._clean_ind("半導體製造業（晶圓代工(先進封裝)與測試服務）",f).count(")")
 for z in("x\ud83d","\ud800半導體\udfff","AI\u202e晶片\u2066\u200b\ufeff","光通訊\x85模組"):
  cu=seal._clean_ind(z,f);assert cu.encode("utf-8")and not any(0xD800<=ord(c)<=0xDFFF or ord(c)in(0x202E,0x2066,0x200B,0xFEFF,0x85)for c in cu)
 y=json.loads((ROOT/"config/denylist-v1.json").read_text(encoding="utf-8"))["words"];aa=["半導體","先進封裝","光通訊","（晶圓(CoWoS",")測試）","(EUV（微影","）設備)","\x07\n","🚀","\ud83d","\udc00","\u202e","\u2066","\u200b",*y[:8]]
 for _ in range(250):
  ae="".join(RNG.choice(aa)for _ in range(RNG.randint(2,10)));b=seal._clean_ind(ae,f);assert isinstance(b.encode("utf-8"),bytes);assert len(b)<=24 and not f.search(b);h=[]
  for ch in b:
   assert ord(ch)>=32 and not(0xD800<=ord(ch)<=0xDFFF)and not(0x7F<=ord(ch)<=0x9F);assert ord(ch)not in(0x200B,0x200E,0x200F,0x202A,0x202E,0x2066,0x2069,0xFEFF)
   if ch in "（(":
    h.append("）"if ch=="（"else ")")
   elif ch in "）)":
    assert h and h.pop()==ch
  assert not h
 l=tmp_path/"active_pool.json";l.write_text(json.dumps({"asof":"2026-12-11","global_top20":[{"symbol":"MU","score":91.2,"yoy":3.79,"gross_margin":0.48,"serenity_audit":{"thesis_type":"BOTTLENECK_THESIS"}},{"symbol":"6857.T","score":84.5,"yoy":0.817,"gross_margin":0.56,"serenity_audit":{"thesis_type":"BOTTLENECK_THESIS"}}],"discovery_radar":[{"symbol":"3363.TWO","score":78.4,"yoy":0.66,"gross_margin":0.42}],"members":[{"symbol":"SNDK","score":86.0,"yoy":1.12,"gross_margin":0.846,"serenity_audit":{"thesis_type":"BOTTLENECK_THESIS"}}],}),encoding="utf-8");i=seal.bottleneck_search_block(ROOT,NOW,report={"generated_at":"2026-12-11T09:00:00Z","ranks":[{"ticker":"NVDA","rank":1,"score":88.0,"revenue_yoy":1.22}]},path=l);assert i and i["v"]==1 and len(json.dumps(i,ensure_ascii=False).encode("utf-8"))<=4400;assert i["items"]["MU"][0]=="T"and i["items"]["3363.TWO"][0]=="R"and i["items"]["SNDK"][0]=="P";assert not f.search(json.dumps(i,ensure_ascii=False));assert abs(ir._split_adj_ratio(10e8,1e8,14e8,10e8,split_factor=10.0))<1e-9;assert ir._split_adj_ratio(2e8,1e8,10e8,10e8,2e10,1e10)==pytest.approx(1.0,abs=1e-6);assert ir._split_adj_ratio(2e8,1e8,10e8,10e8,1e10,1e10)==pytest.approx(1.0,abs=1e-6);assert ir._split_adj_ratio(2e8,1e8,10e8,10e8)==pytest.approx(1.0,abs=1e-6);assert ir._split_adj_ratio(1.30e8,1e8,14e8,10e8,1.3e10,1.0e10)==pytest.approx(0.30,abs=1e-6);a=tmp_path/"split_rt";(a/"config").mkdir(parents=True,exist_ok=True);(a/"data/cache/sec_pit").mkdir(parents=True,exist_ok=True);(a/"config/corporate-actions-v1.json").write_text('{"schema_version":1,"entries":[]}',encoding="utf-8");gu.write(a/"data/cache/sec_pit",{"v":2,"cik":701,"facts":{"us-gaap":{"WeightedAverageNumberOfDilutedSharesOutstanding":{"units":{"shares":[{"end":"2025-09-30","val":1e8,"filed":"2025-11-01"},{"end":"2025-09-30","val":10e8,"filed":"2026-11-01"},{"end":"2026-09-30","val":10e8,"filed":"2026-11-01"}]}}}}});gu.write(a/"data/cache/sec_pit",{"v":2,"cik":702,"facts":{"us-gaap":{"WeightedAverageNumberOfDilutedSharesOutstanding":{"units":{"shares":[{"end":"2025-09-30","val":1e8,"filed":"2025-11-01"},{"end":"2026-09-30","val":2e8,"filed":"2026-11-01"}]}}}}});x={701:{"val":10e8,"end":"2026-09-30"},702:{"val":2e8,"end":"2026-09-30"}};w={701:{"val":1e8,"end":"2025-09-30"},702:{"val":1e8,"end":"2025-09-30"}};ab=ir.load_split_factors(a,date(2026,12,1),x,w,{701:"SPLT",702:"DILU"});assert ab=={701:10.0};u=ir.load_config();s=[{"industry_id":"semis","name_zh":"半導體","phase":{"phase":"EARLY_VALIDATION"},"strength":80,"quarter":"2026 Q3","signals":[{"signal_id":"P","kind":"PRICE","as_of":"2026-09-30","direction":"UP","value":12.0,"evidence_family":"bls_ppi","source_url":"https://example.gov/p"}],"member_ciks":[701,702]}];k={"revenue_now":{701:{"val":14e8,"name":"SplitCo"},702:{"val":10e8,"name":"DiluteCo"}},"revenue_prior":{701:{"val":10e8},702:{"val":8e8}},"gross_profit_now":{701:{"val":8e8},702:{"val":5e8}},"gross_profit_prior":{701:{"val":5e8},702:{"val":3e8}},"cost_of_revenue_now":{701:{"val":6e8},702:{"val":5e8}},"cost_of_revenue_prior":{701:{"val":5e8},702:{"val":5e8}},"backlog_now":{701:{"val":9e8},702:{"val":7e8}},"backlog_prior":{701:{"val":6e8},702:{"val":5e8}},"diluted_shares_now":x,"diluted_shares_prior":w,"split_factors":ab};t={};e=ir.rank_companies(s,k,u,date(2026,11,10),{701:"SPLT",702:"DILU"},"2026-09-30",t);assert[r["ticker"]for r in e]==["SPLT"]and e[0]["dilution_yoy_pct"]==0.0 and t.get("DILU")=="BROKEN";import publish_sealed_snapshot as pss;j=json.loads((ROOT/"tests/golive/fixtures/kv-prior/k013.bin").read_bytes());p=json.dumps(j,ensure_ascii=False);g=pss.build_view_model_lazy(j,report_body=p,extras={"gt20":{"v":1,"bad":"x\ud83d"},"bnk":i});assert pss.VM_TOP20_KEY in g and pss.VM_COMPANY_KEY in g;d=json.loads(g[pss.VM_TOP20_KEY]);assert "gt20"not in d and d.get("bnk")==i;ad=dp.load_config();n=json.loads((ROOT/"config/thesis-phase-policy-v1.json").read_text(encoding="utf-8"))["thresholds"];m={"price_ok":True,"dv_ok":True};v={"stale":False,"revenue_yoy":0.5,"shares_yoy":0.01};assert dp.gate_reason(v,False,"COMMERCIAL_VALIDATION",m,1.0,n,ad,None)is None
 for o in("THESIS_KILLER_8K_4_02","LATE_FILING_NOTICE","TOXIC_FINANCING","NON_OPERATING_FINANCIAL_SIC"):
  assert dp.gate_reason(v,False,"COMMERCIAL_VALIDATION",m,1.0,n,ad,o)==o
 q=gu.load_cfg();ch={"spot":100.0,"rows":[{"type":"C","strike":105.0,"expiry":"2026-12-26","bid":1.0,"ask":1.2,"delta":0.25,"iv":0.4,"oi":500,"volume":50},{"type":"P","strike":95.0,"expiry":"2026-12-26","bid":1.0,"ask":1.2,"delta":-0.25,"iv":0.4,"oi":500,"volume":50},]};af=gu.recommend_4way_options(ch,{"phase":"EARLY_VALIDATION","iv_rank":30,"hv30":0.38,"catalyst_days":30,"bear_floor":95.0},as_of=date(2026,12,1),source={"route":"TAIFEX_EOD_LOCAL","status":"EOD_NON_EXECUTABLE","executable":False,"flags":["NEVER_PUBLIC_KV"]},cfg=q)
 for ac in(af.get("cycles")or{}).values():
  assert ac["BUY_CALL"]["status"]!="CANDIDATE"and ac["BUY_PUT"]["status"]!="CANDIDATE"
def test_p_12(tmp_path):
 import ast,builtins,re,symtable,urllib.error;import security_check as sc;builtin_names=set(dir(builtins))|{"__annotations__","__file__","__name__","__package__","__spec__","__doc__","__loader__"};ap=[*(ROOT/"scripts").rglob("*.py"),*(ROOT/"tools").rglob("*.py"),*(ROOT/"tests").rglob("*.py")]
 for p in ap:
  src=p.read_text(encoding="utf-8");a4=ast.parse(src,str(p));ai=any(isinstance(n,ast.ImportFrom)and any(a.name=="*" for a in n.names)for n in ast.walk(a4))
  for node in ast.walk(a4):
   if isinstance(node,ast.ExceptHandler)and node.name and not node.name.startswith("_"):
    used={n.id for b in node.body for n in ast.walk(b)if isinstance(n,ast.Name)and isinstance(n.ctx,ast.Load)};assert node.name in used,f"Unused except binding {node.name!r} in {p}:{node.lineno}"
   if isinstance(node,ast.Assign):
    lw={x.target.id for t in node.targets for x in ast.walk(t)if isinstance(x,ast.NamedExpr)and isinstance(x.target,ast.Name)}
    if lw:
     rl={x.id for x in ast.walk(node.value)if isinstance(x,ast.Name)and isinstance(x.ctx,ast.Load)};rw={x.target.id for x in ast.walk(node.value)if isinstance(x,ast.NamedExpr)and isinstance(x.target,ast.Name)};assert not(lw&rl-rw),f"LHS walrus read on RHS in {p}:{node.lineno}"
  if ai:
   continue
  aq=symtable.symtable(src,str(p),"exec");top_defs={s.get_name()for s in aq.get_symbols()if s.is_assigned()or s.is_imported()or s.is_namespace()}
  def walk_st(tbl,encl):
   cur=encl|{s.get_name()for s in tbl.get_symbols()if s.is_local()or s.is_parameter()or s.is_imported()}
   if tbl.get_type()=="function":
    for s in tbl.get_symbols():
     if s.is_global()and not s.is_assigned()and not s.is_imported():
      nm=s.get_name();assert nm in top_defs or nm in cur or nm in builtin_names,f"Undefined global {nm!r} in {p}:{tbl.get_lineno()} ({tbl.get_name()})"
   for a5 in tbl.get_children():
    walk_st(a5,cur if tbl.get_type()!="class"else encl)
  walk_st(aq,top_defs)
 assert set(PROPERTY_FAMILIES)=={f"PF-{k}"for k in range(1,13)};a1={"v14":{n.name for n in ast.parse(Path(__file__).read_text("utf-8")).body if isinstance(n,ast.FunctionDef)},"si":{n.name for n in ast.parse((ROOT/"tests/test_security_and_invariants.py").read_text("utf-8")).body if isinstance(n,ast.FunctionDef)}};a6=(ROOT/"cloud/test/v1400-properties-and-bottleneck.test.ts").read_text("utf-8")
 for a2,am in PROPERTY_FAMILIES.items():
  assert am,a2
  for au,a3 in am:
   assert(a3 in a6 if au=="ts"else a3 in a1[au]),(a2,au,a3)
 calls=[]
 def a7(u):
  calls.append(u)
  if len(calls)==1:
   raise urllib.error.HTTPError(u,503,"Service Unavailable",None,None)
  return b"ok"
 assert cp.https_fetch_retry(a7,"https://example.org/x",pauses=(0.0,),sleep_fn=lambda _:None)==b"ok";assert len(calls)==2;assert ledger.main(["status","--runtime-root",str(tmp_path)])==1;av=re.compile(r"[a-zA-Z]",re.I);a8=[cp0 for cp0 in range(0x80,0x110000)if av.fullmatch(chr(cp0))];assert a8==[0x0130,0x0131,0x017F,0x212A];ak=['to\u212aen = "abcdefghijklmnopqrst"','\u017fecret = "abcdefghijklmnopqrst"','pa\u017f\u017fword: "abcdefghijklmnopqrst"','ap\u0131_key = "abcdefghijklmnopqrst"','path = "'+"C:\\\\U\u017fers\\\\alice\\\\secret"+'"','url = "https://my-app.realacct99.'+'wor\u212aers.dev/x"',];from unittest.mock import patch as _mp;ah=tmp_path/"_sc_unicode_probe";ah.mkdir(parents=True,exist_ok=True);ak=[*ak,"pass"+"word =      hunter2pw","tok"+"en=\t\t\t\t\t\tabcdef012345","api_"+"key =   0123456789ab",'"sec'+'ret" = "0123456789abcdef"']
 with _mp.object(sc,"ROOT",tmp_path):
  for idx,s in enumerate(ak):
   fp=ah/f"u{idx}.txt";fp.write_text(s+"\n",encoding="utf-8");rel=fp.relative_to(tmp_path);ao=sc.scan_text(rel,s+"\n");aw=sc.scan_repository([fp]);assert len(ao)>=1 and aw==ao,(idx,s,ao,aw)
  kws=("to"+"ken","sec"+"ret","pass"+"word","api_"+"key","api-"+"key","api"+"key","client_"+"secret","access_"+"token","Bea"+"rer","AK"+"IA","gh"+"p_","C:\\"+"Users\\alice\\x","a.b.work"+"ers.dev");seps=("="," = "," =      ",": '",': "',"=\t\t\t\t\t","' = '",'" : "');vals=("hunter2pw012","0123456789ab","abcdef012345","ABCDEFGHIJKLMNOPQRSTUVWX1234567890");an="\n".join(f"{RNG.choice(kws)}{RNG.choice(seps)}{RNG.choice(vals)}" for _ in range(400))+"\n";fpz=ah/"fuzz.ini";fpz.write_text(an,encoding="utf-8");assert list(sc.scan_repository([fpz]))==sc.scan_text(fpz.relative_to(tmp_path),an)
 import subprocess as _sp;ax=tmp_path/"wb_demo";a9=_sp.run([sys.executable,"-B",str(ROOT/"scripts/workbench_cli.py"),"--offline-demo","--out-dir",str(ax)],capture_output=True,text=True);assert a9.returncode==0 and len(list(ax.rglob("*")))>=13
 class _MemoInp:
  def __init__(self,root_p):
   self.root=root_p;self.global_identity={"BRK.B":{"sector":"Insurance"},"2330.TW":{"sector":"Semiconductors"}};self.price_currencies={"BRK.B":"USD"};self._bst_d={"BRK.B.JSON":(100,500),"2330.TW.JSON":(200,600)};self.tw_rows=[{"symbol":"2330.TW","yoy":40.0,"ytd_yoy":35.0,"ytd_twd":1e12,"ym":"2026-10"}];self.fx_rates={"USD":1.0,"TWD":0.031};self.nonsec_symbols,self.nonsec_fetched={},{};self.nonus_bases_full,self.phases,self.rotation_subindustries,self.static_layers,self.limits,self.fallback_names={},{},{},{},{},{};self.global_pit=None
  def bar_stats(self):return dict(self._bst_d)
 mi=_MemoInp(tmp_path);pcx={"e":"eng1","st":{},"cf":{}};ag=[(1067983,{"t":"BRK.B","s":"6331","n":"Berkshire"})];s0=dp._us_day_base_sig(mi,pcx,["0001067983"],ag,set(),{},mi.fx_rates,{},None);mi._bst_d["BRK.B.JSON"]=(101,510);s1=dp._us_day_base_sig(mi,pcx,["0001067983"],ag,set(),{},mi.fx_rates,{},None);mi.global_identity["BRK.B"]={"sector":"Conglomerate"};s2=dp._us_day_base_sig(mi,pcx,["0001067983"],ag,set(),{},mi.fx_rates,{},None);mi.price_currencies["BRK.B"]="CAD";s3=dp._us_day_base_sig(mi,pcx,["0001067983"],ag,set(),{},mi.fx_rates,{},None);assert len({s0,s1,s2,s3})==4;tw0=dp._tw_sig(mi,{"e":"eng1"},AS_OF);mi.global_identity["2330.TW"]={"sector":"Insurance"};tw1=dp._tw_sig(mi,{"e":"eng1"},AS_OF);db_p=tmp_path/"pit.sqlite";az=gu.connect(db_p);gu.upsert_fx_daily(az,[{"ccy":"TWD","rate_date":"2026-12-10","usd_per_unit":0.032,"source_id":"test"}]);mi.global_pit=az;tw2=dp._tw_sig(mi,{"e":"eng1"},AS_OF);az.close();assert len({tw0,tw1,tw2})==3
def test_ce_v14_11_13(tmp_path):
 from unittest.mock import patch as _mp;import build_market_quotes_options as bmq,publish_sealed_snapshot as pss,sec_core_b33 as b33;sh="a"*64;it=[{"ticker":"NVDA","cik":1045810,"both_revenue_operands_sec_bound":True,"form":"10-K","filed":"2026-02-26","accession":"0001045810-26-000001","revenue_usd":1.3e11,"period_end":"2026-01-25","revenue_yoy":1.14,"revenue_yoy_prev":0.94,"source_sha256":sh}];s0=(top20.SERENITY,top20.LEOPOLD,top20.OUTPUT)
 with _mp.multiple(b33,SERENITY_OUT=tmp_path/"s.json",LEOPOLD_OUT=tmp_path/"l.json",RUN=tmp_path),_mp.object(b33,"from_sec_json",lambda u,**kw:({"cik":1045810,"facts":{}},{"sha256":sh})):
  o,cnt=b33.rank_with_original_build(it)
 assert(top20.SERENITY,top20.LEOPOLD,top20.OUTPUT)==s0 and[r["symbol"]for r in o["top"]]==["NVDA"]and o["top"][0]["score_parts"]["no_quote_method"]=="B34_SEC_ONLY_EXPLICIT_NO_QUOTE_V1"and cnt.get("capture_score",0)==1 and cnt.get("layer_fund_weight",0)==13 and cnt.get("long_term_gate",0)>=72
 aj={"unavailable":"本到期日三種期權策略均未符合條件；各策略拒絕原因分別列示","strategy_reasons":{"cc":"2026-12-18：所選到期價外買權缺少有效賣出 Bid（須為有限正數）；無有效雙邊報價","csp":"缺少有效賣出 Bid","collar":"缺少有效買入 Ask"}}
 assert bmq._i3(aj)and not bmq._i3({"unavailable":"本到期日三種期權策略均未符合條件","strategy_reasons":{"cc":"沒有 Delta 不超過 0.20 的履約價"}})
 yh_res=bmq.CyclesResult({"weekly":dict(aj),"monthly":dict(aj)},health=[bmq._4("US","PLTR","weekly","READ",expiry="2026-12-18",read=True,two_sided=False),bmq._4("US","PLTR","monthly","READ",expiry="2027-01-15",read=True,two_sided=False)])
 nq_ok=bmq.CyclesResult({"weekly":{"ticker":"PLTR","expiry":"2026-12-18","suggestions":[{"strike":190.0}]},"monthly":{"unavailable":"Nasdaq 期權鏈讀取失敗"}},health=[bmq._4("US","PLTR","weekly","READ",expiry="2026-12-18",read=True,two_sided=True),bmq._4("US","PLTR","monthly","READ_ERROR")])
 with _mp.object(bmq,"_j4",lambda *a,**k:bmq.CyclesResult({c:dict(v)for c,v in yh_res.items()},health=list(yh_res.health))),_mp.object(bmq,"nasdaq_us_options",lambda *a,**k:nq_ok):
  al=bmq._j8("PLTR",178.0,date(2026,12,16),"2026-12-16T09:05:00Z")
 assert al["weekly"].get("ticker")=="PLTR"and al["monthly"]==aj and any(h["cycle"]=="weekly"and h["two_sided"]is True for h in al.health)and any(h["cycle"]=="monthly"and h["status"]=="READ"and h["read"]is True for h in al.health)
 assert pss._h==timedelta(hours=8,minutes=30);import public_options_provider_gate as popg;iv0=round(popg.implied_vol(1.25,178.0,190.0,2/365),4);dl0=popg.bs_call_delta(178.0,190.0,2/365,popg.implied_vol(1.25,178.0,190.0,2/365));a0=tmp_path/"opt.json";t0=datetime(2026,12,16,1,9,25,tzinfo=timezone.utc);a0.write_text(json.dumps({"schema":"v213-market-observations-v2","generated_at":"2026-12-16T01:09:25Z","quotes":{},"options":{"PLTR":{"weekly":{"ticker":"PLTR","strategy":"COVERED_CALL","expiry":"2026-12-18","dte":2,"spot":178.0,"currency":"USD","multiplier":100,"quote_basis":"delayed","timestamp":"2026-12-16T01:09:25Z","source":"Nasdaq US option chain (public quote page API, delayed; Yahoo fallback)","provenance":"https://www.nasdaq.com/market-activity/stocks/pltr/option-chain","rights_status":"operator_accepted_unlicensed","provider_id":"nasdaq_public_option_chain","jurisdiction":"US","venue":"US_LISTED_OPTIONS","instrument_kind":"equity_option","publication_scope":"public_line_quote","delta_model":"E1|Q,0,-|Q,0,-","suggestions":[{"role":"HIGH_STRIKE","strike":190.0,"bid":1.2,"ask":1.3,"mid":1.25,"limit_price":1.25,"premium_per_contract":125.0,"period_yield":round(1.25/178.0,6),"annualized_yield":round(1.25/178.0*365/2,6),"upside_to_strike":round(190.0/178.0-1,6),"iv":iv0,"delta":dl0,"delta_basis":"QUOTE_IMPLIED"}],"strategies":{"csp":{"unavailable":"無"},"collar":{"unavailable":"無"}}}}}}),encoding="utf-8")
 lz7=pss.lazy_market_bodies(a0,t0+timedelta(hours=7));ba=pss.lazy_options_coverage_body(lz7.get("v213:options:v2"),t0+timedelta(hours=7));assert "v213:options:v2"in lz7 and pss.COVERAGE_KEY in ba and json.loads(ba[pss.COVERAGE_KEY])["observed"][0]["provider_id"]=="nasdaq_public_option_chain"
 assert "v213:options:v2"not in pss.lazy_market_bodies(a0,t0+timedelta(hours=8,minutes=35))and json.loads(pss.lazy_options_coverage_body(lz7["v213:options:v2"],t0+timedelta(hours=8,minutes=35))[pss.COVERAGE_KEY])["observed"]==[]
def test_ce_v14_16_23_14(tmp_path):
 from collections import Counter;from unittest.mock import patch as _mp;import build_market_quotes_options as bmq,build_price_shards as bps,v345_collect as vc
 gr,gs=sp.symbols("gr gs",positive=True);gps=(1+gr)/(1+gs)-1;assert sp.simplify(sp.diff(gps,gr))>0 and sp.simplify(sp.diff(gps,gs))<0 and gps.subs({gr:sp.Rational(8,5),gs:sp.Rational(3,10)})>=sp.Rational(7,20)>gps.subs({gr:sp.Rational(2,5),gs:sp.Rational(1,4)})
 with _mp.object(bmq,"universe",lambda:[]),_mp.object(bmq,"_h9",lambda _q:{"us":["MU"],"sweden":{}}),_mp.object(bmq,"_g9",lambda *a:({"price_state":"QUOTED"},"MU",{"weekly":{"unavailable":"x"}},[bmq._4("US","MU","weekly","READ",expiry="2026-12-18",read=True,two_sided=False),bmq._4("US","MU","weekly","READ",expiry="2026-12-18",read=True,two_sided=True)])):
  ch_us=bmq.build(NOW,10.0)["collection"]["chain_health"]["US"];assert ch_us["read"]==1 and ch_us["healthy"]==1
 assert bps._F([{"cik":1,"lines":["A"],"bt":True,"own":True}],{"A":{"s":"OK","u":"2026-12-11","last":"2026-12-11","term":"LIVE"}})["outcome"]=={"PRICED":1}
 l_cfg=vc.load_config(ROOT);mt=vc.Matcher([{"cik":1,"tickers":["AXTI"],"name":"AXT Inc"},{"cik":9,"tickers":["NVDA"],"name":"NVIDIA Corp"},{"cik":2,"tickers":["DUP"],"name":"Dup A"},{"cik":3,"tickers":["DUP"],"name":"Dup B"}],l_cfg);assert mt._tag("AXTI")==1 and mt._tag("DUP")is None and mt._tag("ZZZZ")is None and mt.drops["AMBIGUOUS"]==1 and mt.drops["UNMAPPED"]==1
 cnt=Counter();vc._o9("<rss><channel><item><title>$AXTI</title></item><item><title>$AXTI</title><pubDate>Wed, 01 Jan 2020 00:00:00 GMT</pubDate></item></channel></rss>","g",mt,NOW,7,cnt,False);assert cnt["NO_TIME"]==1 and cnt["OLD_ITEM"]==1
 m_no2={"ticker":"MU","expiry":"2027-01-15","suggestions":[],"quote_observation":{"kind":"NO_TWO_SIDED"}};assert bmq._i3(m_no2)
 with _mp.object(bmq,"_j4",lambda *a,**k:bmq.CyclesResult({"weekly":dict(m_no2),"monthly":dict(m_no2)},health=[bmq._4("US","MU","monthly","READ",expiry="2027-01-15",read=True,two_sided=False)])),_mp.object(bmq,"nasdaq_us_options",lambda *a,**k:bmq.CyclesResult({"weekly":dict(m_no2),"monthly":{"ticker":"MU","expiry":"2027-01-15","suggestions":[{"strike":130.0}]}},health=[bmq._4("US","MU","monthly","READ",expiry="2027-01-15",read=True,two_sided=True)])):
  assert bmq._j8("MU",110.0,date(2026,12,16),"2026-12-16T09:05:00Z")["monthly"]["suggestions"]==[{"strike":130.0}]
 (tmp_path/"data/cache").mkdir(parents=True,exist_ok=True);q_post={"id":"2000","author":"stockgodserenity","createdAtISO":"2026-12-10T11:00:00Z","text":"I bought $NVDA"};tw=[{"id":"1999","createdAtISO":"2026-12-10T10:00:00Z","text":"I bought more $AXTI for InP substrate shortage","metrics":{"likes":50,"retweets":5}},q_post];ap_p=tmp_path/l_cfg["serenity"]["archive"]
 assert vc._refresh_serenity_signals(tmp_path,NOW,l_cfg,mt,getter=lambda _u:json.dumps(tw).encode())is True and len(json.loads(ap_p.read_text("utf-8"))["posts"])==1 and[s["symbol"]for s in json.loads((tmp_path/"data/cache/serenity_signals_latest.json").read_text("utf-8"))["signals"]]==["AXTI"]
 ap_p.write_text(json.dumps({"posts":tw}),encoding="utf-8");assert{r[2]for r in vc._p1(ap_p,NOW,mt,l_cfg,Counter())}=={1}
 assert vc._refresh_serenity_signals(tmp_path/"q",NOW,l_cfg,mt,getter=lambda _u:json.dumps([q_post]).encode())is False
 brk,calls={},[];[vc._refresh_serenity_signals(tmp_path/"bf",NOW,l_cfg,mt,getter=lambda _u:(calls.append(1),(_ for _ in()).throw(OSError("net")))[1],breaker=brk)for _ in range(l_cfg["breaker"]["fail_threshold"]+1)];assert len(calls)==l_cfg["breaker"]["fail_threshold"]and brk.get("open_until")
 cfg,lim=dp.load_config(),json.loads((ROOT/"config/thesis-phase-policy-v1.json").read_text("utf-8"))["thresholds"];lq={"price_ok":True,"dv_ok":True}
 m_ok={"stale":False,"quarter_end":"2026-09-30","shares_yoy":0.31,"revenue_yoy":1.62,"flags":["OPERATING_LEVERAGE_CONFIRMED"]};sev,ef=dp.equity_capture_severity(m_ok,None,False,lim,cfg);assert sev=="MATERIAL_OVERHANG"and "PER_SHARE_COMPOUNDING_RELIEF"in ef and dp.gate_reason(m_ok,False,None,lq,None,lim,cfg,None,eq_severity=sev)is None
 mk_df=lambda r:({"cik":7,"facts":{"us-gaap":{"WeightedAverageNumberOfDilutedSharesOutstanding":_q8([1e7 if i<4 else 1e7*(1+r)for i in range(8)],unit="shares")}}})
 assert dp._dil_psc_ok(mk_df(0.31),"2026-12-11",m_ok,SimpleNamespace(), "AXTI")is True and dp._dil_psc_ok(mk_df(0.50),"2026-12-11",m_ok,SimpleNamespace(),"AXTI")is False
 for m_bad in({"stale":False,"shares_yoy":0.46,"revenue_yoy":3.0,"flags":["OPERATING_LEVERAGE_CONFIRMED"]},{"stale":False,"shares_yoy":0.25,"revenue_yoy":0.40,"flags":["OPERATING_LEVERAGE_CONFIRMED"]}):
  assert dp.equity_capture_severity(m_bad,None,False,lim,cfg)[0]=="DESTROYED"and dp.gate_reason(m_bad,False,None,lq,None,lim,cfg,None)=="DILUTION_BLOCK"
 assert dp.check_filing_killers(None,{"kl":[["LATE_FILING_NOTICE","2026-12-04","NT 10-Q"]]},AS_OF,cfg,periodic_filed="2026-12-09",quarter_end="2026-10-26",periodic_form="10-Q")[0]is None
 assert dp.check_filing_killers(None,{"kl":[["LATE_FILING_NOTICE","2026-12-04","NT 10-K"]]},AS_OF,cfg,periodic_filed="2026-12-09",quarter_end="2026-10-26",periodic_form="10-Q")[0]=="LATE_FILING_NOTICE"
 assert dp.check_filing_killers(None,{"kl":[["LATE_FILING_NOTICE","2026-12-04","NT 10-K"]]},AS_OF,cfg,periodic_filed="2026-12-09",quarter_end="2026-10-26",periodic_form="10-K")[0]is None
 assert dp.check_filing_killers(None,{"kl":[["LATE_FILING_NOTICE","2026-12-04","NT 10-Q"]]},AS_OF,cfg,periodic_filed="2026-12-09",quarter_end=None,periodic_form="10-Q")[0]=="LATE_FILING_NOTICE"
 assert dp.check_filing_killers(None,{"kl":[["LATE_FILING_NOTICE","2026-06-04","NT 10-Q"],["LATE_FILING_NOTICE","2026-12-04","NT 10-Q"]]},AS_OF,cfg,periodic_filed="2026-12-09",quarter_end="2026-10-26",periodic_form="10-Q")[0]=="LATE_FILING_NOTICE"
 qv=[100e6,105e6,110e6,115e6,102e6,108e6,118e6,156e6];inf_f={"cik":5,"facts":{"us-gaap":{"Revenues":_q8(qv),"GrossProfit":_q8([0.30*v if i<4 else 0.36*v for i,v in enumerate(qv)]),"OperatingIncomeLoss":_q8([0.12*v for v in qv])}}};im,irs=gu.facts_metrics_bundle(inf_f,5,AS_OF)
 assert dp.check(inf_f,im,None,AS_OF,cfg,rev_series=irs,sic="6199",has_verified_layer=False)[0]=="NON_OPERATING_FINANCIAL_SIC"
 q_res,q_fl=dp.check(inf_f,im,None,AS_OF,cfg,rev_series=irs,sic="6199",has_verified_layer=True,text="power data center");assert q_res is None and "INFLECTION_BRIDGE_CONFIRMED"in q_fl
 rd_c={"AXTI":{"symbol":"AXTI","market":"US","name":"AXT","currency":"USD","score":12.65,"yoy":1.626,"gross_margin":0.32,"shares_yoy":0.31,"archetype":"HARDWARE_SUPPLY_BOTTLENECK","industry":"矽光子","equity_capture":"MATERIAL_OVERHANG","revenue_ttm_usd":1.71e8,"liquidity":{"dv":1e7},"lead":True,"layer":"silicon_photonics_compound_semi","flags":["OPERATING_LEVERAGE_CONFIRMED","PER_SHARE_COMPOUNDING_RELIEF"],"exit_reason":"REVENUE_TTM_BELOW_MIN","basis":"V5_CONTINUOUS","ready":True,"eligible":False},"SOFT":{"symbol":"SOFT","cik":2,"why_zh":"","sic":"7372","sic_group":"73","market":"US","name":"SoftCo","currency":"USD","score":55.0,"yoy":0.55,"gross_margin":0.78,"shares_yoy":0.02,"archetype":"ENTERPRISE_RECURRING_MOAT","industry":"企業軟體","equity_capture":"NONE","revenue_ttm_usd":1.8e8,"liquidity":{"dv":2e7},"lead":False,"layer":None,"flags":["FCF_POSITIVE_CONFIRMED"],"exit_reason":"REVENUE_TTM_BELOW_MIN","basis":"V5_CONTINUOUS","ready":True,"eligible":False},"POWL":{"symbol":"POWL","cik":1,"why_zh":"","sic":"3612","sic_group":"36","market":"US","name":"Powell","currency":"USD","score":56.5,"yoy":0.331,"gross_margin":0.35,"shares_yoy":0.01,"archetype":"HARDWARE_SUPPLY_BOTTLENECK","industry":"電網","equity_capture":"NONE","revenue_ttm_usd":1.25e9,"liquidity":{"dv":3e7},"lead":False,"layer":"grid_transformers_switchgear","flags":["INFLECTION_BRIDGE_CONFIRMED","ORDER_PREPAY_LEADING","FCF_POSITIVE_CONFIRMED"],"exit_reason":None,"basis":"V5_CONTINUOUS","ready":True,"eligible":True}};rdr=dp.discovery_radar(rd_c,set(),cfg);assert{r["symbol"]for r in rdr}=={"AXTI","POWL","SOFT"}and{r["symbol"]:r["score"]for r in rdr}["AXTI"]==12.65
 pdoc=dp.pool_doc({"order":["POWL","SOFT"],"moves":{},"entry_codes":{"POWL":"INITIAL","SOFT":"INITIAL"},"entered_on":{"POWL":"2026-12-11","SOFT":"2026-12-11"}},rd_c,{"days":{}},cfg,"2026-12-11");assert{r["symbol"]for r in pdoc["discovery_radar"]}=={"AXTI"};p_f=tmp_path/"ap.json";p_f.write_text(json.dumps(pdoc),encoding="utf-8");bnk=seal.bottleneck_search_block(ROOT,NOW,path=p_f);assert bnk and "AXTI"in bnk["items"]and "POWL"in bnk["items"]
