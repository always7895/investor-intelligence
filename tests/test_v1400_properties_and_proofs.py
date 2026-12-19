"""v14.5.3 SymPy formal proofs (Theorems 49..60), counterexample regressions (CE-V14-01..33), and universal property families (PF-1..PF-12)."""
from __future__ import annotations;_W0,_W1,_W2,_W3,_W4,_W5,_W6,_W7,_W8,_W9,_W10,_W11,_W12,_W13,_W14,_W15,_W16,_W17,_W18,_W19,_W20,_W21,_W22,_W23,_W24,_W25,_W26,_W27,_W28,_W29,_W30,_W31,_W32,_W33,_W34,_W35,_W36="cik","v14","val","yoy","USD","basis","3674","AXTI","PLTR","10-Q","READ","ASML.AS","CANADA","status","bottleneck_watchlist","ASME.DE","utc_day","INITIAL","NT 10-Q","FCF_POSITIVE_CONFIRMED","macro_industry","sec_universe","usd_per_unit","2026-12-10","assets_yoy","entered_on","data/cache","2026-12-16","2026-11-01","BIOTECH_PHARMA_MEDTECH","revenue_ttm_2y_ago","nasdaq_us_options","MATERIAL_OVERHANG","revenue_ttm_prior","strategy_reasons","test_ce_v14_09_7","EARLY_VALIDATION";_Y0,_Y1,_Y2,_Y3,_Y4,_Y5,_Y6,_Y7='items','order','name','filed','tickers','BRK.B','NVDA','fcf_ttm';_Z0,_Z1,_Z2,_Z3,_Z4,_Z5,_Z6,_Z7,_Z8,_Z9,_Z10,_Z11,_Z12,_Z13,_Z14,_Z15,_Z16,_Z17,_Z18,_Z19,_Z20,_Z21,_Z22,_Z23,_Z24,_Z25,_Z26,_Z27,_Z28,_Z29,_Z30,_Z31,_Z32,_Z33,_Z34,_Z35,_Z36,_Z37,_Z38,_Z39,_Z40,_Z41,_Z42,_Z43,_Z44,_Z45,_Z46,_Z47,_Z48,_Z49,_Z50,_Z51,_Z52,_Z53,_Z54,_Z55,_Z56,_Z57,_Z58,_Z59='utf-8','symbol','score','2026-12-11','flags','gross_margin','eligible','2026-09-30','facts','revenue_yoy','weekly','market','monthly','4979.TWO','us-gaap','LATE_FILING_NOTICE','exit_reason','currency','industry','V5_CONTINUOUS','archetype','revenue_ttm_usd','liquidity','ticker','Revenues','shares_yoy','2025-09-30','serenity_audit','thesis_type','unavailable','2026-12-18','319660.KQ','test_ce_v14_08_11','sic_group','BOTTLENECK_THESIS','2027-01-15','suggestions','2026-12-04','2026-12-09','HARDWARE_SUPPLY_BOTTLENECK','COMMON_STOCK','test_ce_v14_16_23_14','test_ce_v14_24_27_15','revenue_ttm','revenue_yoy_prev','equity_capture','Semiconductors','0001067983','v213:options:v2','OPERATING_LEVERAGE_CONFIRMED','2026-10-26','test_ce_v14_11_13','ACQUISITION_UNQUANTIFIED','COMMERCIAL_VALIDATION','ASML Holding N.V.','半導體製造業（晶圓代工(先進封裝)與測試服務）','discovery_radar','data/cache/sec_pit','WeightedAverageNumberOfDilutedSharesOutstanding','REVENUE_TTM_BELOW_MIN'
_Q0,_Q1,_Q2,_Q3,_Q4,_Q5,_Q6,_Q7,_Q8,_Q9,_Q10,_Q11,_Q12,_Q13,_Q14,_Q15,_Q16,_Q17,_Q18,_Q19,_Q20,_Q21,_Q22,_Q23='data/cache/active_pool.json','advanced_packaging_hbm','ready','layer','data/cache/serenity_signals_latest.json','why_zh','config/thesis-phase-policy-v1.json','NON_OPERATING_INTEREST_WINDFALL','PER_SHARE_COMPOUNDING_RELIEF','NON_OPERATING_FINANCIAL_SIC','INFLECTION_BRIDGE_CONFIRMED','nasdaq_public_option_chain','strike','schema','generated_at','expiry','createdAtISO','entry_codes','NEWSM.TW','GrossProfit','2026-12-16T09:05:00Z','2026-12-16T01:09:25Z','2026-12-11T09:00:00Z','2026-12-10T10:00:00Z'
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
ENDS8=["2024-12-31","2025-03-31","2025-06-30",_Z26,"2025-12-31","2026-03-31","2026-06-30",_Z7]
AS_OF=date(2026,12,11)
NOW=datetime(2026,12,11,9,5,tzinfo=timezone.utc)
PROPERTY_FAMILIES={"PF-1":((_W1,"test_t57_8"),("si","test_ce1_2"),("si","test_ce133_83"),("si","test_ce136_87"),("si","test_ce142_93"),("si","test_ce144_94")),"PF-2":((_W1,"test_ce_v14_07_6"),(_W1,_W35),("si","test_p_1"),("si","test_ce18_9"),("si","test_ce116_74"),("ts","PF-2")),"PF-3":((_W1,"test_ce_v14_06_0"),(_W1,"test_ce_v14_01_1"),(_W1,"test_ce_v14_02_2"),(_W1,"test_ce_v14_03_3"),("si","test_t29_69"),("si","test_t30_70"),("si","test_t35_85"),("si","test_ce128_78"),("si","test_ce129_79"),("si","test_ce140_91"),("ts","PF-3")),"PF-4":((_W1,"test_ce_v14_05_5"),("si","test_p_0"),("si","test_ce132_82"),("si","test_ce138_89")),"PF-5":((_W1,"test_ce_v14_04_4"),("si","test_ce121_75"),("si","test_ce126_77")),"PF-6":((_W1,_Z32),("si","test_ce12_5"),("si","test_ce125_76"),("si","test_ce126_77")),"PF-7":((_W1,_Z32),(_W1,_Z41),("si","test_t5_7"),("si","test_t15_23"),("si","test_ce135_86"),("si","test_ce148_97"),("ts","PF-7")),"PF-8":((_W1,_Z32),(_W1,_Z51),(_W1,_Z41),("si","test_ce26_14"),("si","test_t32_72"),("si","test_t1_60"),("si","test_t22_64"),("ts","PF-8")),"PF-9":((_W1,"test_ce_v14_08_10"),(_W1,_Z32),(_W1,_Z51),(_W1,_Z42),("si","test_ce58_22"),("si","test_ce115_73"),("si","test_ce139_90"),("ts","PF-9")),"PF-10":((_W1,"test_t58_9"),(_W1,"test_p_12"),(_W1,_Z42),("si","test_ce134_84"),("si","test_ce141_92"),("si","test_p_98")),"PF-11":((_W1,_W35),(_W1,_Z32),(_W1,_Z51),(_W1,_Z41),(_W1,_Z42),("si","test_ce39_16"),("si","test_ce45_17"),("si","test_ce146_96"),("ts","PF-11")),"PF-12":((_W1,"test_p_12"),(_W1,_Z41),(_W1,_Z42),("si","test_ce15_8"),("si","test_ce24_13"),("si","test_ce32_15"),("ts","PF-12"))}
def _q8(vals,unit=_W4,lag=30):
 a=[]
 for e,v in zip(ENDS8,vals):
  d=date.fromisoformat(e);a.append({"start":(d-timedelta(days=90)).isoformat(),"end":e,_W2:v,_Y3:(d+timedelta(days=lag)).isoformat(),"form":_W9})
 return{"units":{unit:a}}
def test_ce_v14_06_0():
 O,C,L,R,k,q=sp.symbols("O C L R k q",positive=True);c=O-(C+sp.Piecewise((0,q<=sp.Rational(1,20)),((q-sp.Rational(1,20))*R,True)));assert sp.simplify(sp.limit(c,q,sp.Rational(1,20),"-")-sp.limit(c,q,sp.Rational(1,20),"+"))==0;assert sp.simplify(sp.diff(O-C,L))==0 and sp.simplify(sp.diff(O-(C+L-sp.Rational(1,20)*R),L))==-1;assert sp.simplify(sp.diff(O-(C+L-sp.Rational(1,20)*R),R))==sp.Rational(1,20);e=c.subs({O:k*O,C:k*C,R:k*R});assert sp.simplify(e-k*c)==0
 for _ in range(80):
  a=RNG.uniform(20e6,500e6);f=RNG.uniform(-0.1,0.35)*a;g=RNG.uniform(0.01,0.15)*a;b=0.05*a;mk=lambda fl_q,scale=1.0:dp._v5_extra_metrics({_W0:1,_Z8:{_Z14:{_Z24:_q8([scale*a]*8),"NetCashProvidedByUsedInOperatingActivities":_q8([scale*f]*8),"PaymentsToAcquirePropertyPlantAndEquipment":_q8([scale*g]*8),"FinanceLeasePrincipalPayments":_q8([scale*fl_q]*8),}}},{"quarter_end":_Z7,_Z43:4.0*scale*a},_Z3,{_Z7:{"unit":_W4,_W2:scale*a}},);lo,hi=mk(b*0.9999),mk(b*1.0001);assert abs(lo[_Y7]-hi[_Y7])<=4.0*b*0.0003+1.0;d=RNG.uniform(0.0,0.25)*a;sc=RNG.uniform(0.5,5.0);assert mk(d,sc)[_Y7]==pytest.approx(sc*mk(d,1.0)[_Y7],rel=1e-9)
def test_ce_v14_01_1():
 cr,er,iw=sp.symbols("cr er iw",real=True);e=sp.Piecewise((0,cr<=sp.Rational(1,2)),((cr-sp.Rational(1,2))*2,cr<1),(1,True));f=sp.Piecewise((1,er<=sp.Rational(6,100)),(1-(er-sp.Rational(6,100))/sp.Rational(6,100),er<sp.Rational(12,100)),(0,True))
 for g,j,d in((cr,(sp.Rational(1,2),sp.Integer(1)),e),(er,(sp.Rational(6,100),sp.Rational(12,100)),f)):
  for pt in j:
   assert sp.simplify(sp.limit(d,g,pt,"-")-sp.limit(d,g,pt,"+"))==0
 assert sp.simplify(sp.diff(1-(er-sp.Rational(6,100))/sp.Rational(6,100),er))<0;a={_Z9:0.45,_Z44:0.35,_Z43:100.0,"ebit_ttm":5.0,"ni_ttm":35.0,"net_income":35.0,"cfo":30.0,"cfo_ttm":30.0,"total_assets":200.0,_Y7:28.0,"fcf_margin":0.28,"sbc_to_revenue":0.08};h=sa.precision_score_v5("T",_W6,"",{**a,"cash":99.99})[_Z2];i=sa.precision_score_v5("T",_W6,"",{**a,"cash":100.01})[_Z2];assert abs(h-i)<0.05;b=sa.precision_score_v5("T",_W6,"",{**a,"cash":400.0});assert _Q7 in b[_Z4]and "SBC_MASKED_FCF"in b[_Z4];c=sa.precision_score_v5("T",_W6,"",{**a,"cash":400.0,_Y7:-1.0,"fcf_margin":-0.01});assert _Q7 in c[_Z4]
 for _ in range(60):
  eb=RNG.uniform(-10.0,20.0);s1=sa.precision_score_v5("T",_W6,"",{**a,"cash":300.0,"ebit_ttm":eb})[_Z2];s2=sa.precision_score_v5("T",_W6,"",{**a,"cash":300.0,"ebit_ttm":eb+1.5})[_Z2];assert s2+1e-9>=s1
def test_ce_v14_02_2():
 u,g,w,fl=sp.symbols("u g w fl",positive=True);d=sp.Piecewise((1,u<=sp.Rational(5,4)),((sp.Rational(8,5)-u)/sp.Rational(7,20),u<sp.Rational(8,5)),(0,True));gt=d*(sp.sqrt(u)-1)+(1-d)*g
 for pt in(sp.Rational(5,4),sp.Rational(8,5)):
  assert sp.simplify(sp.limit(gt,u,pt,"-")-sp.limit(gt,u,pt,"+"))==0
 b=1-(1-fl)*sp.Piecewise((0,w<=0),(w,w<1),(1,True));assert sp.simplify(sp.limit(b,w,1,"-")-sp.limit(b,w,1,"+"))==0
 for e in(125.0,160.0):
  k,_,_=sa.organic_growth_haircut({_Z9:e/60.0-1.0,_Z43:e-1e-3,_W33:60.0,_W30:100.0});j,_,_=sa.organic_growth_haircut({_Z9:e/60.0-1.0,_Z43:e+1e-3,_W33:60.0,_W30:100.0});assert abs(k-j)<2e-3
 _,h,_=sa.organic_growth_haircut({_Z9:0.40,_W24:0.5399,"ma_flag":_Z52});_,f,_=sa.organic_growth_haircut({_Z9:0.40,_W24:0.5401,"ma_flag":_Z52});assert abs(h-f)<2e-3;a=1.0
 for ay in[0.45+0.01*i for i in range(25)]:
  _,c,_=sa.organic_growth_haircut({_Z9:0.40,_W24:ay,"ma_flag":_Z52});assert c<=a+1e-12;a=c
def test_ce_v14_03_3():
 for o in(_W6,"7372","2836","1311","6211","5961"):
  a=[100e6*(1.0+0.12*i)for i in range(8)];k={_W0:9,_Z8:{_Z14:{_Z24:_q8(a),_Q19:_q8(a)}}};g={_W0:9,_Z8:{_Z14:{_Z24:_q8(a)}}};f={_W0:9,_Z8:{_Z14:{_Z24:_q8(a),_Q19:_q8([0.99*v for v in a]),"CostOfRevenue":_q8([0.01*v for v in a])}}};c,n=gu.facts_metrics_bundle(k,9,AS_OF);e,j=gu.facts_metrics_bundle(g,9,AS_OF);d,h=gu.facts_metrics_bundle(f,9,AS_OF);b=dp._v5_extra_metrics(k,c,AS_OF.isoformat(),n);m=dp._v5_extra_metrics(g,e,AS_OF.isoformat(),j);l=dp._v5_extra_metrics(f,d,AS_OF.isoformat(),h);assert c[_Z5]is None and b["gross_profit"]is None and b["gm_history"]==[];assert sa.precision_score_v5("T",o,"",{**c,**b})[_Z2]==sa.precision_score_v5("T",o,"",{**e,**m})[_Z2];assert d[_Z5]==pytest.approx(0.99,abs=1e-4)and l["gross_profit"]is not None
def test_ce_v14_04_4():
 f=gu.sticky_rank(["A","B","C"],{"A":77.5,"B":80.0,"C":80.5},top_n=3,buffer=0,min_delta=3.0);assert f[_Y1].index("B")<f[_Y1].index("C");d=gu.sticky_rank(["A","B"],{"A":80.0,"B":float("nan"),"C":90.0},top_n=2,buffer=0,min_delta=3.0);assert d[_Y1]==["C","A"]and d["exits"]["B"]=="UNAVAILABLE";l=[f"S{i:02d}" for i in range(18)]
 for _ in range(150):
  e=RNG.sample(l,RNG.randint(0,14));a={s:round(RNG.uniform(30.0,96.0),2)for s in RNG.sample(l,RNG.randint(8,18))};r1=gu.sticky_rank(e,a,top_n=10,buffer=5,min_delta=3.0);r2=gu.sticky_rank(r1[_Y1],a,top_n=10,buffer=5,min_delta=3.0);assert r1[_Y1]==r2[_Y1];b=r1[_Y1];n=[s for s in e if s in b]
  for i,y in enumerate(n):
   for x in n[i+1:]:
    if round(a[x]-a[y],6)<3.0:
     assert b.index(y)<b.index(x),(e,a,b,y,x)
  g=[s for s in b if s not in e]
  if g:
   c=min(a,key=lambda s:(-a[s],s))
   if c in g:
    assert b[0]==c
 o=dp.load_config();m=lambda s,sc,idx:{_Z1:s,_W0:idx,_Y2:f"Co{idx}",_Z11:"US","sic":f"{3500 + idx % 40}",_Z33:f"{35 + idx % 9}",_Q3:None,_Z18:"Semi",_Z2:sc,_W5:_Z19,_Z6:True,_Z16:None,_Z4:[],_Z45:"NONE","phase":_Z53,_W3:0.5,"quarter":_Z7,_Q2:True,"wait_reason":None,_Q5:"",_Z20:sa.ARCHETYPES[idx%5]};j={f"P{i:02d}":m(f"P{i:02d}",82.0-i*0.4,i)for i in range(1,31)};h=dp.advance(None,_W23,j,0,o);k={**j,"SUPER":m("SUPER",95.0,99)}
 for _ in range(o["rotation"]["confirm_days"]):
  h=dp.advance(h,_Z3,k,0,o)
 assert h[_Y1][0]=="SUPER"
def test_ce_v14_05_5():
 mk=lambda sym,mkt,cik,name,dv,rev=2.8e10,yoy=0.35,gm=0.52,ccy=_W4:{_Z1:sym,_Z11:mkt,_W0:cik,_Y2:name,_Z17:ccy,_Z6:True,_Q2:True,_Z16:None,"quarter":_Z7,_Z21:rev,_W3:yoy,_Z5:gm,_Z22:{"dv":dv},_Z2:80.0,};c={"AMAT":mk("AMAT","US",6951,"Applied Materials Inc",9e8,2.7e10,0.25,0.48),"AAOI":mk("AAOI","US",1158114,"Applied Optoelectronics Inc",8e7,2.7e10,0.25,0.48)};b=dp.dedupe_listings(dict(c));assert b["AMAT"][_Z6]and b["AAOI"][_Z6];d={"ASML":mk("ASML","US",937966,_Z54,1.5e9),_W11:mk(_W11,"NL",None,_Z54,5e8,ccy="EUR"),_W15:mk(_W15,"DE",None,_Z54,2e7,ccy="EUR"),};h=dp.dedupe_listings({_W11:dict(d[_W11]),_W15:dict(d[_W15])});assert sum(1 for r in h.values()if r[_Z6])==1;f=list(d);a=set()
 for _ in range(30):
  RNG.shuffle(f);g=dp.dedupe_listings({k:dict(d[k])for k in f});e=[k for k,r in g.items()if r[_Z6]];assert len(e)==1;a.add(e[0])
 assert len(a)==1
def test_ce_v14_07_6():
 L=sp.Symbol("L",positive=True);c=(L-sp.Rational(1,5))/sp.Rational(1,5);w=sp.Piecewise((0,L<=sp.Rational(1,5)),(c,L<sp.Rational(2,5)),(1,True));b=lambda wb:(1+(sp.exp(L)-1))*sp.exp(-L*wb)-1;assert sp.simplify(b(w).subs(L,sp.Rational(1,2)))==0;assert(w.subs(L,sp.Rational(1,10)),w.subs(L,sp.Rational(3,10)),w.subs(L,sp.Rational(1,2)))==(0,sp.Rational(1,2),1);assert sp.simplify(sp.limit(b(0),L,sp.Rational(1,5),"-")-sp.limit(b(c),L,sp.Rational(1,5),"+"))==0;assert sp.simplify(sp.limit(b(c),L,sp.Rational(2,5),"-")-sp.limit(b(1),L,sp.Rational(2,5),"+"))==0;f=gu.connect(":memory:")
 try:
  d0=date(2023,1,1);a=[]
  for i in range(1500):
   k=d0+timedelta(days=i);m=0.01*math.exp(-0.60*max(0,(k-date(2024,1,1)).days)/365.0)if k<=date(2025,9,30)else 0.01*math.exp(-0.60*(date(2025,9,30)-date(2024,1,1)).days/365.0);a.append({"ccy":"TRY","rate_date":k.isoformat(),_W22:m,"source_id":"test"})
  gu.upsert_fx_daily(f,a);l=[100e6*(1.0/(0.01*math.exp(-0.60*max(0,(date.fromisoformat(e)-date(2024,1,1)).days)/365.0)))for e in ENDS8];h={_W0:88,_Z8:{"ifrs-full":{"Revenue":_q8(l,unit="TRY")}}};n,g=gu.facts_metrics_bundle(h,88,AS_OF);j,d=dp._deflate_sec_fx(n,g,"TRY",AS_OF,f,{_W4:1.0,"TRY":a[-1][_W22]});assert d is True and j[_Z44]<n[_Z44]
 finally:
  f.close()
def test_ce_v14_09_7():
 assert gu.identity_to_yahoo_symbol("RR.","LSE","UK")=="RR.L";assert gu.identity_to_yahoo_symbol("BA.","LSE","UK")=="BA.L";assert gu.identity_to_yahoo_symbol("BBD.B","TSX",_W12)=="BBD-B.TO";assert gu.identity_to_yahoo_symbol("XYZ.","TSX",_W12)=="XYZ.TO";assert gu.identity_to_yahoo_symbol("A  B","TSX",_W12)=="A-B.TO";assert gu.identity_to_yahoo_symbol("ABC/D","TSX",_W12)=="ABC-D.TO";assert gu.identity_to_yahoo_symbol("700","HKEX","HK")=="0700.HK";assert gu.identity_to_yahoo_symbol("NOVO B","NASDAQ COPENHAGEN","DENMARK")=="NOVO-B.CO";import build_identity_shards as bis;assert bis.canonical_yahoo_ticker("TSX","XYZ.")=="XYZ.TO";assert bis.canonical_yahoo_ticker("TSX","A  B")=="A-B.TO";assert bis.canonical_yahoo_ticker("TSX","ABC/D")=="ABC-D.TO";assert bis.canonical_yahoo_ticker("HKEX","700")=="0700.HK";assert bis.canonical_yahoo_ticker("LSE","RR.")=="RR.L"
 for a,b in cp.markets_registry().items():
  if a and a==b["canonical_suffix"]:
   for c in b["venues"]:
    assert gu.identity_to_yahoo_symbol("ACME.",c,b[_Z11])==f"ACME{a}";assert gu.identity_to_yahoo_symbol("ACME.B",c,b[_Z11])==f"ACME-B{a}"
 for e,d in(("GBp","GBP"),("GBX","GBP"),("GBx","GBP"),("ZAc","ZAR"),("ZAC","ZAR"),("ILA","ILS")):
  assert gu.fx_usd(e,{d:2.0})==pytest.approx(0.02,rel=1e-12)
def test_t57_8():
 for _ in range(30):
  b=[]
  for e in ENDS8:
   ed=date.fromisoformat(e);v0=round(RNG.uniform(50e6,400e6),2);f1=(ed+timedelta(days=RNG.randint(25,40))).isoformat();b.append({"start":(ed-timedelta(days=90)).isoformat(),"end":e,_W2:v0,_Y3:f1,"form":_W9})
   if RNG.random()<0.45:
    f2=(ed+timedelta(days=RNG.randint(60,120))).isoformat();b.append({"start":(ed-timedelta(days=90)).isoformat(),"end":e,_W2:round(v0*RNG.uniform(0.9,1.15),2),_Y3:f2,"form":"10-Q/A"})
   if RNG.random()<0.25:
    b.append({"start":(ed-timedelta(days=90)).isoformat(),"end":e,_W2:999e9,_Y3:(ed-timedelta(days=5)).isoformat(),"form":_W9})
  f={_W0:77,_Z8:{_Z14:{_Z24:{"units":{_W4:b}}}}};c1=gu.compact_facts(f,AS_OF);c2=gu.compact_facts(c1,AS_OF);assert c1==c2
  for a in(date(2025,11,20),date(2026,6,1),AS_OF):
   c=gu.facts_metrics_bundle(f,77,a)[0];d=gu.facts_metrics_bundle(c1,77,a)[0];assert c==d;g={_W0:77,_Z8:{_Z14:{_Z24:{"units":{_W4:[*b,{"start":"2026-10-01","end":"2026-12-31",_W2:9e11,_Y3:(a+timedelta(days=5)).isoformat(),"form":_W9}]}}}}};assert gu.facts_metrics_bundle(g,77,a)[0]==c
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
  e=RNG.choice((240,600));d=RNG.randint(0,e);d0=date(2026,12,RNG.randint(1,10));lp.write_text(json.dumps({_Q13:ledger.LEDGER_SCHEMA,_W16:d0.isoformat(),"used":d,"cap":e}),encoding="ascii");b=datetime(d0.year,d0.month,d0.day,12,0,tzinfo=timezone.utc);a=d0+timedelta(days=RNG.randint(1,5));c=datetime(a.year,a.month,a.day,1,5,tzinfo=timezone.utc);assert ledger.peek(lp,b)=={_Q13:ledger.LEDGER_SCHEMA,_W16:d0.isoformat(),"used":d,"cap":e};assert ledger.read(lp,b)=={_Q13:ledger.LEDGER_SCHEMA,_W16:d0.isoformat(),"used":d,"cap":600};h=ledger.peek(lp,c);f=ledger.read(lp,c);assert h==f=={_Q13:ledger.LEDGER_SCHEMA,_W16:a.isoformat(),"used":0,"cap":600};g=datetime(2026,11,20,1,0,tzinfo=timezone.utc)
  with pytest.raises(ledger.LedgerDenied):
   ledger.peek(lp,g)
  assert ledger.reserve(lp,c)is True
  with pytest.raises(ledger.LedgerDenied):
   ledger.read(lp,b)
def test_ce_v14_08_11(tmp_path):
 f=seal._deny();assert "("not in seal._clean_ind(_Z55,f)or seal._clean_ind(_Z55,f).count("(")==seal._clean_ind(_Z55,f).count(")")
 for z in("x\ud83d","\ud800半導體\udfff","AI\u202e晶片\u2066\u200b\ufeff","光通訊\x85模組"):
  cu=seal._clean_ind(z,f);assert cu.encode(_Z0)and not any(0xD800<=ord(c)<=0xDFFF or ord(c)in(0x202E,0x2066,0x200B,0xFEFF,0x85)for c in cu)
 y=json.loads((ROOT/"config/denylist-v1.json").read_text(encoding=_Z0))["words"];aa=["半導體","先進封裝","光通訊","（晶圓(CoWoS",")測試）","(EUV（微影","）設備)","\x07\n","🚀","\ud83d","\udc00","\u202e","\u2066","\u200b",*y[:8]]
 for _ in range(250):
  ae="".join(RNG.choice(aa)for _ in range(RNG.randint(2,10)));b=seal._clean_ind(ae,f);assert isinstance(b.encode(_Z0),bytes);assert len(b)<=24 and not f.search(b);h=[]
  for ch in b:
   assert ord(ch)>=32 and not(0xD800<=ord(ch)<=0xDFFF)and not(0x7F<=ord(ch)<=0x9F);assert ord(ch)not in(0x200B,0x200E,0x200F,0x202A,0x202E,0x2066,0x2069,0xFEFF)
   if ch in "（(":
    h.append("）"if ch=="（"else ")")
   elif ch in "）)":
    assert h and h.pop()==ch
  assert not h
 l=tmp_path/"active_pool.json";l.write_text(json.dumps({"asof":_Z3,"global_top20":[{_Z1:"MU",_Z2:91.2,_W3:3.79,_Z5:0.48,_Z27:{_Z28:_Z34}},{_Z1:"6857.T",_Z2:84.5,_W3:0.817,_Z5:0.56,_Z27:{_Z28:_Z34}}],_Z56:[{_Z1:"3363.TWO",_Z2:78.4,_W3:0.66,_Z5:0.42}],"members":[{_Z1:"SNDK",_Z2:86.0,_W3:1.12,_Z5:0.846,_Z27:{_Z28:_Z34}}],}),encoding=_Z0);i=seal.bottleneck_search_block(ROOT,NOW,report={_Q14:_Q22,"ranks":[{_Z23:_Y6,"rank":1,_Z2:88.0,_Z9:1.22}]},path=l);assert i and i["v"]==1 and len(json.dumps(i,ensure_ascii=False).encode(_Z0))<=4400;assert i[_Y0]["MU"][0]=="T"and i[_Y0]["3363.TWO"][0]=="R"and i[_Y0]["SNDK"][0]=="P";assert not f.search(json.dumps(i,ensure_ascii=False));assert abs(ir._split_adj_ratio(10e8,1e8,14e8,10e8,split_factor=10.0))<1e-9;assert ir._split_adj_ratio(2e8,1e8,10e8,10e8,2e10,1e10)==pytest.approx(1.0,abs=1e-6);assert ir._split_adj_ratio(2e8,1e8,10e8,10e8,1e10,1e10)==pytest.approx(1.0,abs=1e-6);assert ir._split_adj_ratio(2e8,1e8,10e8,10e8)==pytest.approx(1.0,abs=1e-6);assert ir._split_adj_ratio(1.30e8,1e8,14e8,10e8,1.3e10,1.0e10)==pytest.approx(0.30,abs=1e-6);a=tmp_path/"split_rt";(a/"config").mkdir(parents=True,exist_ok=True);(a/_Z57).mkdir(parents=True,exist_ok=True);(a/"config/corporate-actions-v1.json").write_text('{"schema_version":1,"entries":[]}',encoding=_Z0);gu.write(a/_Z57,{"v":2,_W0:701,_Z8:{_Z14:{_Z58:{"units":{"shares":[{"end":_Z26,_W2:1e8,_Y3:"2025-11-01"},{"end":_Z26,_W2:10e8,_Y3:_W28},{"end":_Z7,_W2:10e8,_Y3:_W28}]}}}}});gu.write(a/_Z57,{"v":2,_W0:702,_Z8:{_Z14:{_Z58:{"units":{"shares":[{"end":_Z26,_W2:1e8,_Y3:"2025-11-01"},{"end":_Z7,_W2:2e8,_Y3:_W28}]}}}}});x={701:{_W2:10e8,"end":_Z7},702:{_W2:2e8,"end":_Z7}};w={701:{_W2:1e8,"end":_Z26},702:{_W2:1e8,"end":_Z26}};ab=ir.load_split_factors(a,date(2026,12,1),x,w,{701:"SPLT",702:"DILU"});assert ab=={701:10.0};u=ir.load_config();s=[{"industry_id":"semis","name_zh":"半導體","phase":{"phase":_W36},"strength":80,"quarter":"2026 Q3","signals":[{"signal_id":"P","kind":"PRICE","as_of":_Z7,"direction":"UP","value":12.0,"evidence_family":"bls_ppi","source_url":"https://example.gov/p"}],"member_ciks":[701,702]}];k={"revenue_now":{701:{_W2:14e8,_Y2:"SplitCo"},702:{_W2:10e8,_Y2:"DiluteCo"}},"revenue_prior":{701:{_W2:10e8},702:{_W2:8e8}},"gross_profit_now":{701:{_W2:8e8},702:{_W2:5e8}},"gross_profit_prior":{701:{_W2:5e8},702:{_W2:3e8}},"cost_of_revenue_now":{701:{_W2:6e8},702:{_W2:5e8}},"cost_of_revenue_prior":{701:{_W2:5e8},702:{_W2:5e8}},"backlog_now":{701:{_W2:9e8},702:{_W2:7e8}},"backlog_prior":{701:{_W2:6e8},702:{_W2:5e8}},"diluted_shares_now":x,"diluted_shares_prior":w,"split_factors":ab};t={};e=ir.rank_companies(s,k,u,date(2026,11,10),{701:"SPLT",702:"DILU"},_Z7,t);assert[r[_Z23]for r in e]==["SPLT"]and e[0]["dilution_yoy_pct"]==0.0 and t.get("DILU")=="BROKEN";import publish_sealed_snapshot as pss;j=json.loads((ROOT/"tests/golive/fixtures/kv-prior/k013.bin").read_bytes());p=json.dumps(j,ensure_ascii=False);g=pss.build_view_model_lazy(j,report_body=p,extras={"gt20":{"v":1,"bad":"x\ud83d"},"bnk":i});assert pss.VM_TOP20_KEY in g and pss.VM_COMPANY_KEY in g;d=json.loads(g[pss.VM_TOP20_KEY]);assert "gt20"not in d and d.get("bnk")==i;ad=dp.load_config();n=json.loads((ROOT/_Q6).read_text(encoding=_Z0))["thresholds"];m={"price_ok":True,"dv_ok":True};v={"stale":False,_Z9:0.5,_Z25:0.01};assert dp.gate_reason(v,False,_Z53,m,1.0,n,ad,None)is None
 for o in("THESIS_KILLER_8K_4_02",_Z15,"TOXIC_FINANCING",_Q9):
  assert dp.gate_reason(v,False,_Z53,m,1.0,n,ad,o)==o
 q=gu.load_cfg();ch={"spot":100.0,"rows":[{"type":"C",_Q12:105.0,_Q15:"2026-12-26","bid":1.0,"ask":1.2,"delta":0.25,"iv":0.4,"oi":500,"volume":50},{"type":"P",_Q12:95.0,_Q15:"2026-12-26","bid":1.0,"ask":1.2,"delta":-0.25,"iv":0.4,"oi":500,"volume":50},]};af=gu.recommend_4way_options(ch,{"phase":_W36,"iv_rank":30,"hv30":0.38,"catalyst_days":30,"bear_floor":95.0},as_of=date(2026,12,1),source={"route":"TAIFEX_EOD_LOCAL",_W13:"EOD_NON_EXECUTABLE","executable":False,_Z4:["NEVER_PUBLIC_KV"]},cfg=q)
 for ac in(af.get("cycles")or{}).values():
  assert ac["BUY_CALL"][_W13]!="CANDIDATE"and ac["BUY_PUT"][_W13]!="CANDIDATE"
def test_p_12(tmp_path):
 import ast,builtins,re,symtable,urllib.error;import security_check as sc;builtin_names=set(dir(builtins))|{"__annotations__","__file__","__name__","__package__","__spec__","__doc__","__loader__"};ap=[*(ROOT/"scripts").rglob("*.py"),*(ROOT/"tools").rglob("*.py"),*(ROOT/"tests").rglob("*.py")]
 for p in ap:
  src=p.read_text(encoding=_Z0);a4=ast.parse(src,str(p));ai=any(isinstance(n,ast.ImportFrom)and any(a.name=="*" for a in n.names)for n in ast.walk(a4))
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
 assert set(PROPERTY_FAMILIES)=={f"PF-{k}"for k in range(1,13)};a1={_W1:{n.name for n in ast.parse(Path(__file__).read_text(_Z0)).body if isinstance(n,ast.FunctionDef)},"si":{n.name for n in ast.parse((ROOT/"tests/test_security_and_invariants.py").read_text(_Z0)).body if isinstance(n,ast.FunctionDef)}};a6=(ROOT/"cloud/test/v1400-properties-and-bottleneck.test.ts").read_text(_Z0)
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
 assert cp.https_fetch_retry(a7,"https://example.org/x",pauses=(0.0,),sleep_fn=lambda _:None)==b"ok";assert len(calls)==2;assert ledger.main([_W13,"--runtime-root",str(tmp_path)])==1;av=re.compile(r"[a-zA-Z]",re.I);a8=[cp0 for cp0 in range(0x80,0x110000)if av.fullmatch(chr(cp0))];assert a8==[0x0130,0x0131,0x017F,0x212A];ak=['to\u212aen = "abcdefghijklmnopqrst"','\u017fecret = "abcdefghijklmnopqrst"','pa\u017f\u017fword: "abcdefghijklmnopqrst"','ap\u0131_key = "abcdefghijklmnopqrst"','path = "'+"C:\\\\U\u017fers\\\\alice\\\\secret"+'"','url = "https://my-app.realacct99.'+'wor\u212aers.dev/x"',];from unittest.mock import patch as _mp;ah=tmp_path/"_sc_unicode_probe";ah.mkdir(parents=True,exist_ok=True);ak=[*ak,"pass"+"word =      hunter2pw","tok"+"en=\t\t\t\t\t\tabcdef012345","api_"+"key =   0123456789ab",'"sec'+'ret" = "0123456789abcdef"']
 with _mp.object(sc,"ROOT",tmp_path):
  for idx,s in enumerate(ak):
   fp=ah/f"u{idx}.txt";fp.write_text(s+"\n",encoding=_Z0);rel=fp.relative_to(tmp_path);ao=sc.scan_text(rel,s+"\n");aw=sc.scan_repository([fp]);assert len(ao)>=1 and aw==ao,(idx,s,ao,aw)
  kws=("to"+"ken","sec"+"ret","pass"+"word","api_"+"key","api-"+"key","api"+"key","client_"+"secret","access_"+"token","Bea"+"rer","AK"+"IA","gh"+"p_","C:\\"+"Users\\alice\\x","a.b.work"+"ers.dev");seps=("="," = "," =      ",": '",': "',"=\t\t\t\t\t","' = '",'" : "');vals=("hunter2pw012","0123456789ab","abcdef012345","ABCDEFGHIJKLMNOPQRSTUVWX1234567890");an="\n".join(f"{RNG.choice(kws)}{RNG.choice(seps)}{RNG.choice(vals)}" for _ in range(400))+"\n";fpz=ah/"fuzz.ini";fpz.write_text(an,encoding=_Z0);assert list(sc.scan_repository([fpz]))==sc.scan_text(fpz.relative_to(tmp_path),an)
 import subprocess as _sp;ax=tmp_path/"wb_demo";a9=_sp.run([sys.executable,"-B",str(ROOT/"scripts/workbench_cli.py"),"--offline-demo","--out-dir",str(ax)],capture_output=True,text=True);assert a9.returncode==0 and len(list(ax.rglob("*")))>=13
 class _MemoInp:
  def __init__(self,root_p):
   self.root=root_p;self.global_identity={_Y5:{"sector":"Insurance"},"2330.TW":{"sector":_Z46}};self.price_currencies={_Y5:_W4};self._bst_d={"BRK.B.JSON":(100,500),"2330.TW.JSON":(200,600)};self.tw_rows=[{_Z1:"2330.TW",_W3:40.0,"ytd_yoy":35.0,"ytd_twd":1e12,"ym":"2026-10"}];self.fx_rates={_W4:1.0,"TWD":0.031};self.nonsec_symbols,self.nonsec_fetched={},{};self.nonus_bases_full,self.phases,self.rotation_subindustries,self.static_layers,self.limits,self.fallback_names={},{},{},{},{},{};self.global_pit=None
  def bar_stats(self):return dict(self._bst_d)
 mi=_MemoInp(tmp_path);pcx={"e":"eng1","st":{},"cf":{}};ag=[(1067983,{"t":_Y5,"s":"6331","n":"Berkshire"})];s0=dp._us_day_base_sig(mi,pcx,[_Z47],ag,set(),{},mi.fx_rates,{},None);mi._bst_d["BRK.B.JSON"]=(101,510);s1=dp._us_day_base_sig(mi,pcx,[_Z47],ag,set(),{},mi.fx_rates,{},None);mi.global_identity[_Y5]={"sector":"Conglomerate"};s2=dp._us_day_base_sig(mi,pcx,[_Z47],ag,set(),{},mi.fx_rates,{},None);mi.price_currencies[_Y5]="CAD";s3=dp._us_day_base_sig(mi,pcx,[_Z47],ag,set(),{},mi.fx_rates,{},None);assert len({s0,s1,s2,s3})==4;tw0=dp._tw_sig(mi,{"e":"eng1"},AS_OF);mi.global_identity["2330.TW"]={"sector":"Insurance"};tw1=dp._tw_sig(mi,{"e":"eng1"},AS_OF);db_p=tmp_path/"pit.sqlite";az=gu.connect(db_p);gu.upsert_fx_daily(az,[{"ccy":"TWD","rate_date":_W23,_W22:0.032,"source_id":"test"}]);mi.global_pit=az;tw2=dp._tw_sig(mi,{"e":"eng1"},AS_OF);az.close();assert len({tw0,tw1,tw2})==3
def test_ce_v14_11_13(tmp_path):
 from unittest.mock import patch as _mp;import build_market_quotes_options as bmq,publish_sealed_snapshot as pss,sec_core_b33 as b33;sh="a"*64;it=[{_Z23:_Y6,_W0:1045810,"both_revenue_operands_sec_bound":True,"form":"10-K",_Y3:"2026-02-26","accession":"0001045810-26-000001","revenue_usd":1.3e11,"period_end":"2026-01-25",_Z9:1.14,_Z44:0.94,"source_sha256":sh}];s0=(top20.SERENITY,top20.LEOPOLD,top20.OUTPUT)
 with _mp.multiple(b33,SERENITY_OUT=tmp_path/"s.json",LEOPOLD_OUT=tmp_path/"l.json",RUN=tmp_path),_mp.object(b33,"from_sec_json",lambda u,**kw:({_W0:1045810,_Z8:{}},{"sha256":sh})):
  o,cnt=b33.rank_with_original_build(it)
 assert(top20.SERENITY,top20.LEOPOLD,top20.OUTPUT)==s0 and[r[_Z1]for r in o["top"]]==[_Y6]and o["top"][0]["score_parts"]["no_quote_method"]=="B34_SEC_ONLY_EXPLICIT_NO_QUOTE_V1"and cnt.get("capture_score",0)==1 and cnt.get("layer_fund_weight",0)==13 and cnt.get("long_term_gate",0)>=72
 aj={_Z29:"本到期日三種期權策略均未符合條件；各策略拒絕原因分別列示",_W34:{"cc":"2026-12-18：所選到期價外買權缺少有效賣出 Bid（須為有限正數）；無有效雙邊報價","csp":"缺少有效賣出 Bid","collar":"缺少有效買入 Ask"}}
 assert bmq._i3(aj)and not bmq._i3({_Z29:"本到期日三種期權策略均未符合條件",_W34:{"cc":"沒有 Delta 不超過 0.20 的履約價"}})
 yh_res=bmq.CyclesResult({_Z10:dict(aj),_Z12:dict(aj)},health=[bmq._4("US",_W8,_Z10,_W10,expiry=_Z30,read=True,two_sided=False),bmq._4("US",_W8,_Z12,_W10,expiry=_Z35,read=True,two_sided=False)])
 nq_ok=bmq.CyclesResult({_Z10:{_Z23:_W8,_Q15:_Z30,_Z36:[{_Q12:190.0}]},_Z12:{_Z29:"Nasdaq 期權鏈讀取失敗"}},health=[bmq._4("US",_W8,_Z10,_W10,expiry=_Z30,read=True,two_sided=True),bmq._4("US",_W8,_Z12,"READ_ERROR")])
 with _mp.object(bmq,"_j4",lambda *a,**k:bmq.CyclesResult({c:dict(v)for c,v in yh_res.items()},health=list(yh_res.health))),_mp.object(bmq,_W31,lambda *a,**k:nq_ok):
  al=bmq._j8(_W8,178.0,date(2026,12,16),_Q20)
 assert al[_Z10].get(_Z23)==_W8 and al[_Z12]==aj and any(h["cycle"]==_Z10 and h["two_sided"]is True for h in al.health)and any(h["cycle"]==_Z12 and h[_W13]==_W10 and h["read"]is True for h in al.health)
 assert pss._h==timedelta(hours=8,minutes=30);import public_options_provider_gate as popg;iv0=round(popg.implied_vol(1.25,178.0,190.0,2/365),4);dl0=popg.bs_call_delta(178.0,190.0,2/365,popg.implied_vol(1.25,178.0,190.0,2/365));a0=tmp_path/"opt.json";t0=datetime(2026,12,16,1,9,25,tzinfo=timezone.utc);a0.write_text(json.dumps({_Q13:"v213-market-observations-v2",_Q14:_Q21,"quotes":{},"options":{_W8:{_Z10:{_Z23:_W8,"strategy":"COVERED_CALL",_Q15:_Z30,"dte":2,"spot":178.0,_Z17:_W4,"multiplier":100,"quote_basis":"delayed","timestamp":_Q21,"source":"Nasdaq US option chain (public quote page API, delayed; Yahoo fallback)","provenance":"https://www.nasdaq.com/market-activity/stocks/pltr/option-chain","rights_status":"operator_accepted_unlicensed","provider_id":_Q11,"jurisdiction":"US","venue":"US_LISTED_OPTIONS","instrument_kind":"equity_option","publication_scope":"public_line_quote","delta_model":"E1|Q,0,-|Q,0,-",_Z36:[{"role":"HIGH_STRIKE",_Q12:190.0,"bid":1.2,"ask":1.3,"mid":1.25,"limit_price":1.25,"premium_per_contract":125.0,"period_yield":round(1.25/178.0,6),"annualized_yield":round(1.25/178.0*365/2,6),"upside_to_strike":round(190.0/178.0-1,6),"iv":iv0,"delta":dl0,"delta_basis":"QUOTE_IMPLIED"}],"strategies":{"csp":{_Z29:"無"},"collar":{_Z29:"無"}}}}}}),encoding=_Z0)
 lz7=pss.lazy_market_bodies(a0,t0+timedelta(hours=7));ba=pss.lazy_options_coverage_body(lz7.get(_Z48),t0+timedelta(hours=7));assert _Z48 in lz7 and pss.COVERAGE_KEY in ba and json.loads(ba[pss.COVERAGE_KEY])["observed"][0]["provider_id"]==_Q11
 assert _Z48 not in pss.lazy_market_bodies(a0,t0+timedelta(hours=8,minutes=35))and json.loads(pss.lazy_options_coverage_body(lz7[_Z48],t0+timedelta(hours=8,minutes=35))[pss.COVERAGE_KEY])["observed"]==[]
def test_ce_v14_16_23_14(tmp_path):
 from collections import Counter;from unittest.mock import patch as _mp;import build_market_quotes_options as bmq,build_price_shards as bps,v345_collect as vc
 gr,gs=sp.symbols("gr gs",positive=True);gps=(1+gr)/(1+gs)-1;assert sp.simplify(sp.diff(gps,gr))>0 and sp.simplify(sp.diff(gps,gs))<0 and gps.subs({gr:sp.Rational(8,5),gs:sp.Rational(3,10)})>=sp.Rational(7,20)>gps.subs({gr:sp.Rational(2,5),gs:sp.Rational(1,4)})
 with _mp.object(bmq,"universe",lambda:[]),_mp.object(bmq,"_h9",lambda _q:{"us":["MU"],"sweden":{}}),_mp.object(bmq,"_g9",lambda *a:({"price_state":"QUOTED"},"MU",{_Z10:{_Z29:"x"}},[bmq._4("US","MU",_Z10,_W10,expiry=_Z30,read=True,two_sided=False),bmq._4("US","MU",_Z10,_W10,expiry=_Z30,read=True,two_sided=True)])):
  ch_us=bmq.build(NOW,10.0)["collection"]["chain_health"]["US"];assert ch_us["read"]==1 and ch_us["healthy"]==1
 assert bps._F([{_W0:1,"lines":["A"],"bt":True,"own":True}],{"A":{"s":"OK","u":_Z3,"last":_Z3,"term":"LIVE"}})["outcome"]=={"PRICED":1}
 l_cfg=vc.load_config(ROOT);mt=vc.Matcher([{_W0:1,_Y4:[_W7],_Y2:"AXT Inc"},{_W0:9,_Y4:[_Y6],_Y2:"NVIDIA Corp"},{_W0:2,_Y4:["DUP"],_Y2:"Dup A"},{_W0:3,_Y4:["DUP"],_Y2:"Dup B"}],l_cfg);assert mt._tag(_W7)==1 and mt._tag("DUP")is None and mt._tag("ZZZZ")is None and mt.drops["AMBIGUOUS"]==1 and mt.drops["UNMAPPED"]==1
 cnt=Counter();vc._o9("<rss><channel><item><title>$AXTI</title></item><item><title>$AXTI</title><pubDate>Wed, 01 Jan 2020 00:00:00 GMT</pubDate></item></channel></rss>","g",mt,NOW,7,cnt,False);assert cnt["NO_TIME"]==1 and cnt["OLD_ITEM"]==1
 m_no2={_Z23:"MU",_Q15:_Z35,_Z36:[],"quote_observation":{"kind":"NO_TWO_SIDED"}};assert bmq._i3(m_no2)
 with _mp.object(bmq,"_j4",lambda *a,**k:bmq.CyclesResult({_Z10:dict(m_no2),_Z12:dict(m_no2)},health=[bmq._4("US","MU",_Z12,_W10,expiry=_Z35,read=True,two_sided=False)])),_mp.object(bmq,_W31,lambda *a,**k:bmq.CyclesResult({_Z10:dict(m_no2),_Z12:{_Z23:"MU",_Q15:_Z35,_Z36:[{_Q12:130.0}]}},health=[bmq._4("US","MU",_Z12,_W10,expiry=_Z35,read=True,two_sided=True)])):
  assert bmq._j8("MU",110.0,date(2026,12,16),_Q20)[_Z12][_Z36]==[{_Q12:130.0}]
 (tmp_path/_W26).mkdir(parents=True,exist_ok=True)
 cfg,lim=dp.load_config(),json.loads((ROOT/_Q6).read_text(_Z0))["thresholds"];lq={"price_ok":True,"dv_ok":True}
 m_ok={"stale":False,"quarter_end":_Z7,_Z25:0.31,_Z9:1.62,_Z4:[_Z49]};sev,ef=dp.equity_capture_severity(m_ok,None,False,lim,cfg);assert sev==_W32 and _Q8 in ef and dp.gate_reason(m_ok,False,None,lq,None,lim,cfg,None,eq_severity=sev)is None
 mk_df=lambda r:({_W0:7,_Z8:{_Z14:{_Z58:_q8([1e7 if i<4 else 1e7*(1+r)for i in range(8)],unit="shares")}}})
 assert dp._dil_psc_ok(mk_df(0.31),_Z3,m_ok,SimpleNamespace(), _W7)is True and dp._dil_psc_ok(mk_df(0.50),_Z3,m_ok,SimpleNamespace(),_W7)is False
 for m_bad in({"stale":False,_Z25:0.46,_Z9:3.0,_Z4:[_Z49]},{"stale":False,_Z25:0.25,_Z9:0.40,_Z4:[_Z49]}):
  assert dp.equity_capture_severity(m_bad,None,False,lim,cfg)[0]=="DESTROYED"and dp.gate_reason(m_bad,False,None,lq,None,lim,cfg,None)=="DILUTION_BLOCK"
 assert dp.check_filing_killers(None,{"kl":[[_Z15,_Z37,_W18]]},AS_OF,cfg,periodic_filed=_Z38,quarter_end=_Z50,periodic_form=_W9)[0]is None
 assert dp.check_filing_killers(None,{"kl":[[_Z15,_Z37,"NT 10-K"]]},AS_OF,cfg,periodic_filed=_Z38,quarter_end=_Z50,periodic_form=_W9)[0]==_Z15
 assert dp.check_filing_killers(None,{"kl":[[_Z15,_Z37,"NT 10-K"]]},AS_OF,cfg,periodic_filed=_Z38,quarter_end=_Z50,periodic_form="10-K")[0]is None
 assert dp.check_filing_killers(None,{"kl":[[_Z15,_Z37,_W18]]},AS_OF,cfg,periodic_filed=_Z38,quarter_end=None,periodic_form=_W9)[0]==_Z15
 assert dp.check_filing_killers(None,{"kl":[[_Z15,"2026-06-04",_W18],[_Z15,_Z37,_W18]]},AS_OF,cfg,periodic_filed=_Z38,quarter_end=_Z50,periodic_form=_W9)[0]==_Z15
 qv=[100e6,105e6,110e6,115e6,102e6,108e6,118e6,156e6];inf_f={_W0:5,_Z8:{_Z14:{_Z24:_q8(qv),_Q19:_q8([0.30*v if i<4 else 0.36*v for i,v in enumerate(qv)]),"OperatingIncomeLoss":_q8([0.12*v for v in qv])}}};im,irs=gu.facts_metrics_bundle(inf_f,5,AS_OF)
 assert dp.check(inf_f,im,None,AS_OF,cfg,rev_series=irs,sic="6199",has_verified_layer=False)[0]==_Q9
 q_res,q_fl=dp.check(inf_f,im,None,AS_OF,cfg,rev_series=irs,sic="6199",has_verified_layer=True,text="power data center");assert q_res is None and _Q10 in q_fl
 rd_c={_W7:{_Z1:_W7,_Z11:"US",_Y2:"AXT",_Z17:_W4,_Z2:12.65,_W3:1.626,_Z5:0.32,_Z25:0.31,_Z20:_Z39,_Z18:"矽光子",_Z45:_W32,_Z21:1.71e8,_Z22:{"dv":1e7},"lead":True,_Q3:"silicon_photonics_compound_semi",_Z4:[_Z49,_Q8],_Z16:_Z59,_W5:_Z19,_Q2:True,_Z6:False},"SOFT":{_Z1:"SOFT",_W0:2,_Q5:"","sic":"7372",_Z33:"73",_Z11:"US",_Y2:"SoftCo",_Z17:_W4,_Z2:55.0,_W3:0.55,_Z5:0.78,_Z25:0.02,_Z20:"ENTERPRISE_RECURRING_MOAT",_Z18:"企業軟體",_Z45:"NONE",_Z21:1.8e8,_Z22:{"dv":2e7},"lead":False,_Q3:None,_Z4:[_W19],_Z16:_Z59,_W5:_Z19,_Q2:True,_Z6:False},"POWL":{_Z1:"POWL",_W0:1,_Q5:"","sic":"3612",_Z33:"36",_Z11:"US",_Y2:"Powell",_Z17:_W4,_Z2:56.5,_W3:0.331,_Z5:0.35,_Z25:0.01,_Z20:_Z39,_Z18:"電網",_Z45:"NONE",_Z21:1.25e9,_Z22:{"dv":3e7},"lead":False,_Q3:"grid_transformers_switchgear",_Z4:[_Q10,"ORDER_PREPAY_LEADING",_W19],_Z16:None,_W5:_Z19,_Q2:True,_Z6:True}};rdr=dp.discovery_radar(rd_c,set(),cfg);assert{r[_Z1]for r in rdr}=={_W7,"POWL","SOFT"}and{r[_Z1]:r[_Z2]for r in rdr}[_W7]==12.65
 pdoc=dp.pool_doc({_Y1:["POWL","SOFT"],"moves":{},_Q17:{"POWL":_W17,"SOFT":_W17},_W25:{"POWL":_Z3,"SOFT":_Z3}},rd_c,{"days":{}},cfg,_Z3);assert{r[_Z1]for r in pdoc[_Z56]}=={_W7};p_f=tmp_path/"ap.json";p_f.write_text(json.dumps(pdoc),encoding=_Z0);bnk=seal.bottleneck_search_block(ROOT,NOW,path=p_f);assert bnk and _W7 in bnk[_Y0]and "POWL"in bnk[_Y0]
def test_ce_v14_24_27_15(tmp_path):
 from unittest.mock import patch as _mp;import v342_cycle as cyc,v345_collect as vc
 assert cyc._r==600
 assert vc.refresh_dynamic_pool(tmp_path,datetime(2026,12,17,0,52,tzinfo=timezone.utc))=="SKIPPED_SLOT_NEAR"
 ran=[]
 assert vc.refresh_dynamic_pool(tmp_path,datetime(2026,12,17,2,30,tzinfo=timezone.utc),runner=lambda cmd,*a:(ran.append(cmd),0)[1])=="OK"and len(ran)==1
 cfg=dp.load_config();(tmp_path/_W26).mkdir(parents=True,exist_ok=True);(tmp_path/_W26/dp.LEDGER_FILE).write_text(json.dumps({_Q13:"x","days":{_Z3:{"model_version":cfg["rotation"]["model_version"],_Y1:[]}}}),encoding=_Z0);steps=[]
 class _FakeInp:
  def __init__(self,*a,**k):self.cfg=cfg
  def __enter__(self):return self
  def __exit__(self,*a):return None
  def trading_days(self):return[_Z3,"2026-12-15",_W27]
 with _mp.object(dp,"Inputs",_FakeInp),_mp.object(dp,"run_days",lambda inp,ds,out:(steps.append(list(ds)),[{"asof":ds[0]}])[1]):
  res=dp.seal_job(tmp_path,datetime(2026,12,17,2,0,tzinfo=timezone.utc))
 assert steps==[["2026-12-15"],[_W27]]and res=={"asof":_W27}
 dc={_Z13:{_Z1:_Z13,_W0:None,_Q5:"",_Q3:None,"sic":None,_Z33:None,_Z11:"TW",_Y2:"華星光",_Z17:"TWD",_Z2:83.4,_W3:0.74,_Z5:0.31,_Z20:_Z39,_Z18:"台灣・光通訊模組",_Z27:{_Z28:_Z34},_Z21:1.4e8,_Z22:{"dv":1.5e7},_Z4:[],_Z16:None,_W5:_Z19,_Q2:True,_Z6:True},"FORM":{_Z1:"FORM",_W0:1039399,_Q5:"","sic":_W6,_Z33:"36",_Z11:"US",_Y2:"FormFactor",_Z17:_W4,_Z2:79.1,_W3:0.42,_Z5:0.44,_Z20:_Z39,_Z18:"高速測試探針卡",_Q3:None,_Z27:{_Z28:_Z34},_Z21:8.1e8,_Z22:{"dv":4e7},_Z4:[],_Z16:None,_W5:_Z19,_Q2:True,_Z6:True},_Z31:{_Z1:_Z31,"sic":"3559",_Q3:_Q1,_Z11:"KR",_Y2:"PSK Holdings",_Z17:"KRW",_Z2:77.0,_W3:0.68,_Z5:0.49,_Z20:_Z39,_Z18:"韓國・先進封裝設備",_Z21:1.1e8,_Z22:{"dv":9e6},_Z4:[],_Z16:_Z59,_W5:_Z19,_Q2:True,_Z6:False},"CRON":{_Z1:"CRON","sic":"2834",_Q3:None,_Z11:"US",_Y2:"Cronos",_Z17:_W4,_Z2:74.0,_W3:0.52,_Z5:0.41,_Z20:_W29,_Z18:"精準醫療",_Z21:1.1e8,_Z22:{"dv":9e6},_Z4:[],_Z16:_Z59,_W5:_Z19,_Q2:True,_Z6:False},"IMAX":{_Z1:"IMAX",_W0:921582,_Q5:"","sic":"3861",_Z33:"38",_Z11:"US",_Y2:"IMAX",_Z17:_W4,_Z2:76.0,_W3:0.35,_Z5:0.55,_Z20:_Z39,_Z18:"影院設備",_Q3:None,_Z21:4e8,_Z22:{"dv":2e7},_Z4:[],_Z16:None,_W5:_Z19,_Q2:True,_Z6:True},"CORT":{_Z1:"CORT",_W0:1088856,_Q5:"","sic":"2834",_Z33:"28",_Z11:"US",_Y2:"Corcept",_Z17:_W4,_Z2:82.0,_W3:0.64,_Z5:0.98,_Z20:_W29,_Z18:"精準醫療",_Q3:None,_Z27:{_Z28:"EXPANSION_THESIS"},_Z21:7e8,_Z22:{"dv":5e7},_Z4:[],_Z16:None,_W5:_Z19,_Q2:True,_Z6:True}}
 pd2=dp.pool_doc({_Y1:[_Z13,"CORT"],"moves":{},_Q17:{_Z13:_W17,"CORT":_W17},_W25:{_Z13:_Z3,"CORT":_Z3}},dc,{"days":{}},cfg,_Z3)
 bw_syms={r[_Z1]for r in pd2[_W14]};assert{_Z13,"FORM",_Z31}<=bw_syms and{"CORT","CRON","IMAX"}.isdisjoint(bw_syms)
 r31=next(r for r in pd2[_Z56]if r[_Z1]==_Z31);assert r31["sic"]=="3559"and r31[_Q3]==_Q1
 pf2=tmp_path/_Q0;pf2.write_text(json.dumps(pd2,ensure_ascii=False),encoding=_Z0);assert[p[_Z1]for p in ir._d(tmp_path,AS_OF).get("3559",[])]==[_Z31]
 rpt={_Q14:_Q22,"ranks":[{_Z23:"ELF","rank":13,_Z2:80.0,_Z9:0.7},{_Z23:_W8,"rank":3,_Z2:90.0,_Z9:0.95},{_Z23:_Y6,"rank":1,_Z2:88.0,_Z9:1.22}]}
 b2=seal.bottleneck_search_block(ROOT,NOW,report=rpt,path=pf2)
 assert b2 and{_Z13,_Z31,"FORM",_Y6}<=set(b2[_Y0])and{"CORT","CRON","IMAX","ELF",_W8}.isdisjoint(b2[_Y0])and b2[_Y0][_Z13][0]=="T"and b2[_Y0][_Z13][4]==0.31 and b2[_Y0][_Z31][0]=="R"and b2[_Y0]["FORM"][0]=="P"and b2[_Y0][_Y6][:2]==["P",None]and b2[_Y0][_Z13][5]=="光通訊模組"
 full_c={**{s:{_Z1:s,_W0:None,_Q5:"",_Q3:_Q1,"sic":_W6,_Z33:"36",_Z11:"US",_Y2:s,_Z17:_W4,_Z2:75.0,_W3:0.45,_Z5:0.50,_Z20:_Z39,_Z18:"先進封裝",_Z21:5e8,_Z22:{"dv":3e7},_Z4:[],_Z16:None,_W5:_Z19,_Q2:True,_Z6:True}for s in seal._BNK_SYMS},**{f"DYN{i:02d}":{_Z1:f"DYN{i:02d}",_W0:None,_Q5:"",_Q3:None,"sic":_W6,_Z33:"36",_Z11:"US",_Y2:f"Dyn{i}",_Z17:_W4,_Z2:95.0-i*0.2,_W3:0.80,_Z5:0.45,_Z20:_Z39,_Z18:"高速測試探針",_Z21:3e8,_Z22:{"dv":2e7},_Z4:[],_Z16:None,_W5:_Z19,_Q2:True,_Z6:True}for i in range(35)}}
 pff=tmp_path/"apf.json";pff.write_text(json.dumps(dp.pool_doc({_Y1:[],"moves":{},_Q17:{},_W25:{}},full_c,{"days":{}},cfg,_Z3),ensure_ascii=False),encoding=_Z0);bf=seal.bottleneck_search_block(ROOT,NOW,report=rpt,path=pff)
 assert bf and seal._BNK_SYMS<=set(bf[_Y0])and len(json.dumps(bf,ensure_ascii=False,separators=(",",":")).encode(_Z0))<=4400
 id_doc={"symbol_shards":{"0":{"rows":[["4979","TPEX","TW","Taiwan","LuxNet","通信網路業",_Z40,"TWD"],["319660","KOSDAQ","KR","Korea","PSK Holdings",_Z46,_Z40,"KRW"],["285A","TSE","JP","Japan","Kioxia",_Z46,_Z40,"JPY"],["BESI","EURONEXT AMSTERDAM","NL","Netherlands","BE Semiconductor",_Z46,_Z40,"EUR"],["HPS.A","TSX",_W12,"Canada","Hammond Power","Electrical",_Z40,"CAD"]]}}}
 (tmp_path/"data/cache/identity_shards_latest.json").write_text(json.dumps(id_doc),encoding=_Z0)
 l_cfg=vc.load_config(ROOT);mt=vc.Matcher([{_W0:1067983,_Y4:[_Y5],_Y2:"Berkshire"},{_W0:77,_Y4:["NEWO"],_Y2:"NewOptic"},{_W0:1045810,_Y4:[_Y6],_Y2:"NVIDIA"},{_W0:99,_Y4:["AAAA"],_Y2:"AlphaReserve"}],l_cfg)
 (tmp_path/_Q0).write_text(json.dumps({"global_top20":[{_Z1:"NEWO"}],"members":[{_Z1:_Y5,"rank":1}],"sec_core_reserve":[{_Z1:"AAAA"}]}),encoding=_Z0)
 (tmp_path/_Q4).write_text(json.dumps({"signals":[{_Z1:_Z13}]}),encoding=_Z0);j8=vc._j8(tmp_path);assert{_Y5,"NEWO","AAAA"}<=set(j8)and _Z13 not in j8 and[s for s in j8 if mt.cik_of(s)is not None]==["NEWO",_Y5,"AAAA"]
 assert vc.COLLECTOR_ORDER.index("news_radar")<vc.COLLECTOR_ORDER.index("sec_companyfacts")and vc._Z==600
 pf3=tmp_path/_Q0;pf3.write_text(json.dumps({**pd2,"asof":_W23,"numbers_asof":_Z3,_W14:[*pd2[_W14],{_Z1:"ASML",_Z2:80.0,_W3:0.5,_Z5:0.5,_Z20:_Z39,"sic":"3559",_Z18:"微影設備"}]},ensure_ascii=False),encoding=_Z0)
 b3=seal.bottleneck_search_block(ROOT,NOW,path=pf3);r3=seal.discovery_radar_block(ROOT,NOW,path=pf3);g3=seal.global_top20(ROOT,NOW,path=pf3)[0];assert b3["asof"]==_Z3 and r3["asof"]==_Z3 and g3["asof"]==_Z3 and "ASML"not in b3[_Y0]and b3[_Y0][_W11][2]==80.0
 with _mp.object(dp,"_eval_1d",lambda gu,inp,ids,dt,ps:{**dc,_Q18:{_Z1:_Q18,_W0:None,_Q5:"",_Q3:None,"sic":_W6,_Z33:"36",_Z11:"TW",_Y2:"新小型",_Z17:"TWD",_Z2:88.0,_W3:0.95,_Z5:0.42,_Z20:_Z39,_Z18:"台灣・矽光子",_Z21:9e7,_Z22:{"dv":8e6},_Z4:[_W19],_Z16:_Z59,_W5:_Z19,_Q2:True,_Z6:False}}):
  rn=dp.refresh_numbers(SimpleNamespace(cfg=cfg,records={}),_Z3,tmp_path)
 assert _Q18 in{r[_Z1]for r in rn[_Z56]}and _Q18 in{r[_Z1]for r in rn[_W14]}
def test_ce_v14_29_33_16(tmp_path,monkeypatch):
 import os,build_market_quotes_options as bmq,v345_collect as vc;sk,cm=[],[];t=datetime(2026,12,11,4,20,tzinfo=timezone.utc);iso=lambda h:(NOW-timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M:%SZ")
 assert gu._ck_eval(range(2500),lambda s:-s,sk.append)=={s:-s for s in range(2500)}and[len(p)for p in sk]==[1000,1000,500]
 [monkeypatch.setattr(vc,k,v)for k,v in(("run_all",lambda*a,**k:{"results":[],"failed":0}),("refresh_dynamic_pool",lambda*a,**k:"OK"),("heal_stale_caches",lambda*a,**k:{}),("refresh_revenue_consensus",lambda*a,**k:"OK"),("stale_lines",lambda*a:[]))];monkeypatch.setattr(vc.cadence,"append_run_log",lambda*a:None);monkeypatch.setattr(rcq,"run",lambda*a:"OK")
 with __import__("contextlib").redirect_stdout(so:=__import__("io").StringIO()):rc=vc.main(["--runtime-root",str(ROOT)])
 assert rc==0 and{"pool","failed"}<=set(oj:=json.loads(so.getvalue().splitlines()[-1]))and "serenity"not in oj;monkeypatch.undo()
 assert[vc._a[k]["refresh_hours"]for k in("sec_filings","prices_fx","nonus_revenue",_W20,"identity_shards","zh_names")]==[4.0,6.0,8.0,8.0,24.0,48.0]and(vc._a["sec_filings"]["max_age_hours"],vc._a[_W21]["max_age_hours"],vc._D,vc._H,bmq._e1)==(72.0,72.0,8.0,12.0,12)
 [vc.write_stamped_cache(tmp_path,k,{},now=t-timedelta(hours=17 if k==_W20 else vc._a[k]["refresh_hours"]),max_age_hours=99.0)for k in vc.COLLECTOR_ORDER if k!=_W21];monkeypatch.setattr(vc,"rights_gate",lambda*a:["x"]);od=lambda**k:[x["collector"]for x in vc.run_all(tmp_path,now=t,**k)["results"]];pr=(_W20,"prices_fx","leopold_13f",_W21)
 assert od()==[*pr,*(k for k in vc.COLLECTOR_ORDER if k not in pr)]and od(collectors=vc.COLLECTOR_ORDER[::-1])==list(vc.COLLECTOR_ORDER[::-1])
 vc.write_stamped_cache(tmp_path,_W21,{},now=t-timedelta(hours=5),max_age_hours=72.0);assert not vc.overdue(tmp_path,_W21,t)and od()[0]==_W20
 ps,rc=tmp_path/"data/cache/price_shards_latest.json",tmp_path/"data/cache/revenue_consensus_quarterly.json";monkeypatch.setattr(vc,"rights_gate",lambda*a:[]);run=lambda cmd,*a:cm.append(cmd)or 0
 for h,n in((7,0),(9,1)):ps.write_text(json.dumps({_Q14:iso(h)}));vc.heal_stale_caches(tmp_path,NOW,runner=run,tw_bulk=lambda d:{});assert len(cm)==n
 for h,n in((11,"SKIPPED_FRESH"),(13,"OK")):rc.write_text("{}");os.utime(rc,(NOW.timestamp()-h*3600,)*2);assert vc.refresh_revenue_consensus(tmp_path,NOW,runner=run)==n
 ub=tmp_path/"u.json";monkeypatch.setattr(bmq,"_j0",lambda e:{"us":["NEW"],"sweden":{}})
 for h,n in((11,"A"),(13,"NEW")):ub.write_text(json.dumps({_Q13:"v213-options-universe-v1",_Q14:iso(h),"us":["A"],"sweden":{"B.ST":1}}));assert bmq._h9(NOW,ub)["us"]==[n]
def test_a15_v1450(tmp_path,monkeypatch):
 import subprocess as sb,tomllib,build_market_quotes_options as mq,v342_cycle as cy,v345_collect as vc;M=monkeypatch.setattr;rt=tmp_path/"V213Runtime";pb=rt/"data/v342-publication";pb.mkdir(parents=True);t=datetime(2026,12,17,1,1,tzinfo=timezone.utc);ledger.init(ledger.ledger_path(rt),t);ledger.enable(rt,t);k=[];cs=pb/"cadence-state.json";mk=pb/"slot-retry.json";lg=lambda:(pb/"run.log").read_text()
 for a,b in dict(runtime_root=lambda*_:rt,config=lambda*_:{},real_options=lambda _,**w:0,real_macro=lambda _,**w:0,real_assemble=lambda _:pb,valid_plan=lambda*_:({},"x",48),actual_sync=lambda r,u:k.append("sync")or{"status":"PUBLISHED_READBACK_CONFIRMED","pointer_state":"READBACK_CONFIRMED"}).items():M(cy,a,b)
 def bm(_):raise sb.TimeoutExpired("x",600)
 run=lambda h,f:(M(cy,"real_refresh",f),M(cy.clock,"now",lambda:t.replace(hour=h)),cy.cycle(root=rt,now=t.replace(hour=h,minute=h%8)))[-1]
 with pytest.raises(sb.TimeoutExpired):run(1,bm)
 assert json.loads(mk.read_text())=={"utc_day":"2026-12-17","hour":1}and run(1,bm)["status"]=="DUPLICATE_SCHEDULED_SLOT"and "\tstep\trefresh\tFAILED:s=0"in lg()and run(2,lambda _:k.append("r"))["status"]=="PUBLISHED_READBACK_CONFIRMED"and k==["r","sync"]and not mk.exists()
 st=cadence.read_state(cs,t);assert(st["scheduled_slots"],st["recovery_count"],run(3,bm)["status"])==([1],1,"OUTSIDE_PUBLICATION_WINDOW")
 for h in(9,10):
  with pytest.raises(sb.TimeoutExpired):run(h,bm)
 assert not mk.exists()and run(11,bm)["status"]=="OUTSIDE_PUBLICATION_WINDOW"and cadence.read_state(cs,t)["recovery_count"]==2
 with pytest.raises(sb.TimeoutExpired):run(17,bm)
 assert mk.exists()and run(18,bm)["status"]=="OUTSIDE_PUBLICATION_WINDOW"
 cy.refresh_step_log(rt,"STEP zh_names exit=0 seconds=3\r\nSTEP bottleneck_v3 exit=1 seconds=601\n");assert "\trefresh\tbottleneck_v3\texit=1:s=601"in lg()
 sys.path.insert(0,str(ROOT/"tools/golive"));import render_worker_config as rw;assert tomllib.loads((ROOT/"cloud/wrangler.v342.production.template.toml").read_text("utf-8"))["vars"]["V21_HEARTBEAT_ALERT_ENABLED"]=="true"and "V21_HEARTBEAT_ALERT_ENABLED"not in(*rw.LIVE_WINS,*rw.CARRY)and "LINE_FREE_PUSH_POLICY"in rw.CARRY
 c=lambda s,ld,ly:{"score":70.0-10*ld,"basis":"V5_CONTINUOUS","revenue_ttm_usd":1e8,"liquidity":{"dv":1e7},"lead":ld,"layer":ly,"flags":["FCF_POSITIVE_CONFIRMED"]};assert[r["symbol"]for r in dp.discovery_radar({"A":c("A",1,"L"),"B":c("B",0,None),"D":{**c("D",1,None),"score":40.0}},set(),dp.load_config())]==["B","A"]
 p={"id":"1","text":"$MU","createdAtISO":"2026-11-30T23:17:42Z"};ar={"source_url":"u","repository":"r","retrieved_at":"2026-12-18T02:00:00Z","sha256":"0"*64,"posts":[p]};mp=json.loads((ROOT/"config/serenity-ticker-map-v1.json").read_text("utf-8"));n=datetime(2026,12,18,3,tzinfo=timezone.utc);bs=lambda a:top20.build_signals(a,mp,{"MU"},n)
 assert bs(ar)["source"]["retrieval_status"]=="DEAD"and bs({**ar,"posts":[{**p,"createdAtISO":"2026-12-17T23:00:00Z"}]})["source"]["retrieval_status"]=="FRESH"
 w=lambda f,d:cp.atomic_write_json(rt/"data/cache"/f,d,fsync_dir=False);(rt/"data/cache").mkdir();w("serenity_signals_latest.json",{"source":{"retrieval_status":"FRESH"}});assert vc.stale_lines(rt,n)==[]
 w("serenity_signals_latest.json",bs(ar));w("active_pool.json",{"generated_at":"2026-12-17T18:00:00Z"});assert vc.stale_lines(rt,n)==["STALE active_pool: generated 2026-12-17T18:00"]and cp.pool_stale({"generated_at":"2026-12-17T20:00:00Z"},n)is None and(cp.pool_stale({"asof":"2026-12-16"},n),cp.pool_stale({},n))==("2026-12-16","2026-12-18")
 import publish_sealed_snapshot as pv;R=json.loads((ROOT/"tests/golive/fixtures/kv-prior/k013.bin").read_bytes());vb=lambda **k:json.loads(pv.build_view_model_lazy(R,report_body="x",**k)[pv.VM_TOP20_KEY]);M(pv,"VM_BLOB_MAX_BYTES",len(json.dumps(vb(),separators=(",",":")).encode())+80);q=vb(extras={"pst":"2026-12-17T18:00","gt20":{"x":"y"*99999}});assert q["pst"]=="2026-12-17T18:00"and "gt20"not in q;monkeypatch.undo()
 z={"score":50.0,"yoy":0.6,"archetype":"HARDWARE_SUPPLY_BOTTLENECK"};w("active_pool.json",{"asof":"2026-12-17","discovery_radar":[{"symbol":"MU","revenue_ttm_usd":9e8,"score":60.0},{**z,"symbol":"RR","filings_unscreened":True}],"bottleneck_watchlist":[{**z,"symbol":"ZZ","wait_reason":"COLD_START_FILINGS_UNSCREENED"}]})
 assert "sd"not in seal.discovery_radar_block(rt,n)and[seal.bottleneck_search_block(rt,n)["items"][x][j]for x,j in(("ZZ",5),("RR",0),("RR",5))]==[seal.UNSCREENED_ZH,"R",seal.UNSCREENED_ZH]and dp._bw_rows({"ZZ":{**z,"eligible":True,"filings_unscreened":True}})[0]["wait_reason"]=="COLD_START_FILINGS_UNSCREENED"
 v=lambda a,b,c=1e8:{1:{_W2:a},2:{_W2:b},3:{_W2:c}};fr={"revenue_now":{i:{_W2:2e8,_Y2:"N"}for i in(1,2,3)},"revenue_prior":v(1e8,1e8),"gross_profit_now":v(1.2e8,1.2e8,1.2e8),"gross_profit_prior":v(5e7,5e7,5e7),"operating_income_now":v(2e7,2e7,2e7),"operating_income_prior":v(1e7,1e7,1e7),"diluted_shares_now":v(1.3611e8,1.2337e8,1.01e8),"diluted_shares_prior":v(1e8,1e8),"split_factors":{}}
 sg=lambda i,kd,x:{"signal_id":i,"kind":kd,"as_of":"2026-09-30","value":x,"evidence_family":"sec_issuer","source_url":"https://www.sec.gov/x"};rows=[{"industry_id":"q","name_zh":"Q","phase":{"phase":_W36},"strength":80,"quarter":"2026 Q3","signals":[{**sg("P","PRICE",12.0),"direction":"UP","evidence_family":"bls_ppi"}],"member_ciks":[1,2,3]}]
 rk=lambda f:[r["ticker"]for r in ir.rank_companies(rows,f,ir.load_config(),date(2026,11,10),{1:"IONQ",2:"RKLB",3:"OK"},"2026-09-30",{})];assert rk(fr)==["OK"]and rk({**fr,"atm_caps":{"OK":55.0}})==[]and rk({**fr,"atm_caps":{"OK":10.0}})==["OK"]
 assert vc._a["tw_regulatory"]["max_age_hours"]>=8 and vc.overdue(tmp_path,"tw_regulatory",n)and vc.us_close_boundary(n.replace(hour=22))==n.replace(hour=21)
 def bm(**_):raise RuntimeError
 for h,ok in((20,0),(21,1)):
  w("prices/latest.json",{"generated_at":f"2026-12-17T{h}:30:00Z","symbols":{}})
  with(pytest.raises(RuntimeError)if not ok else __import__("contextlib").nullcontext()):assert vc.collect_prices_fx_job(rt,n.replace(hour=0),collect=bm)["status"]=="SKIPPED_FRESH"
 g=[];vc.collect_macro_industry(rt,n,runner=lambda m,*a:g.append(m)or 1);assert g[0][g[0].index("--if-older-than-hours")+1]=="0"
 assert cp.deep_reports({"generated_at":"2026-11-26T02:32:29Z","reports":{"A":1}})=={}
 M(mq,"ROOT",tmp_path);pytest.raises(OSError,mq.pending_deals);monkeypatch.undo();M(top20,"pending_targets",lambda d:{});u=mq.universe();M(top20,"pending_targets",lambda d:{u[0]:1});assert mq.universe()==u[1:]
 (tmp_path/"lc/data/cache").mkdir(parents=True);(tmp_path/"lc/data/cache"/dp.POOL_FILE).write_text(json.dumps({"members":[{"symbol":"X","lifecycle":"ACTIVE"}]}),encoding="utf-8");M(dp,"_eval_1d",lambda*a:{});assert "lifecycle"not in dp.refresh_numbers(SimpleNamespace(cfg=dp.load_config(),records={}),"2026-12-17",tmp_path/"lc")["members"][0];monkeypatch.undo()
 nr=tmp_path/"nr";nc=vc.load_config(ROOT);nc={**nc,**{k:{**nc[k],"feeds":{f:{**v,"enabled":False}for f,v in nc[k]["feeds"].items()}}for k in("rss","sec")}};vc.write_stamped_cache(nr,"news_radar",{"heat":[{"cik":c,"gate_ok":True,"first_seen":"2026-12-17","sources":s}for c,s in((1,["google_news","serenity"]),(2,["sec_8k","serenity"]),(3,["a","b"]))],"sources":{"serenity":{}}},now=n,max_age_hours=12.0);(nr/"data/cache/active_pool.json").write_text(json.dumps({"members":[{"cik":1,"symbol":"A","rank":1},{"cik":2,"symbol":"B","rank":2}]}),encoding="utf-8")
 import workbench_cli as wbc;wr=wbc._R(nr,"2026-12-18")["by_symbol"];assert dp.Inputs(nr).news_radar_ciks=={2,3}and(wr["A"]["news_radar"]["sources"],wr["A"]["news_radar"]["gate_ok"],wr["B"]["news_radar"]["gate_ok"])==(["google_news"],False,True)
 assert vc.collect(nr,n,config=nc)["status"]!="SKIPPED_FRESH"and vc.collect(nr,n,config=nc)["status"]=="SKIPPED_FRESH"
 assert not hasattr(vc,"_serenity_post")and not hasattr(vc,"_refresh_serenity_signals")and "serenity"not in vc.load_config(ROOT)and[r["cik"]for r in vc.heat_rows({"serenity|a|1":"2026-12-17","sec_8k|b|2":"2026-12-17"},9)[0]]==[2]
def test_v1452_stale_pool_runs_before_collectors(tmp_path):
 from unittest.mock import patch as _mp;import v345_collect as vc;calls=[]
 (tmp_path/'scripts').mkdir();(tmp_path/'scripts/v345_collect.py').write_text('#')
 with _mp.object(vc.cp,'pool_stale',lambda doc,now:'2026-12-18T10:40'),_mp.object(vc,'refresh_dynamic_pool',lambda *a,**k:(calls.append('pool'),'OK')[1]),_mp.object(vc,'run_all',lambda *a,**k:(calls.append('collect'),{'results':[],'failed':0})[1]),_mp.object(vc,'heal_stale_caches',lambda *a,**k:'OK'),_mp.object(vc,'refresh_revenue_consensus',lambda *a,**k:'OK'),_mp.object(vc,'stale_lines',lambda *a:[]),_mp.dict(sys.modules,{'revenue_consensus_quarterly':type('M',(),{'run':staticmethod(lambda *a:'OK')})}):
  assert vc.main(['--runtime-root',str(tmp_path),'--collectors','prices_fx'])==0
 assert calls==['pool','collect']
