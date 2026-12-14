"""v13.0.0 Serenity forensic accounting, archetype thesis fidelity, cross-listing dedupe & autonomous rotation."""
from __future__ import annotations
import json,sys
from datetime import date,datetime,timedelta,timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import pytest,sympy as sp

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT / "scripts"))
sys.path.insert(0,str(ROOT / "tests"))
import bottleneck_top20_v3 as bt,core_primitives as cp,dynamic_pool as dp,global_universe as gu,serenity_archetypes as sa,v342_sec_seal as seal,v345_collect as vc
from test_options_and_collectors import PQ_CFG,PQ_DAY,pq_doc,q8,r


def test_theorem46_interest_windfall_and_finance_lease_capex():
 ni,eb,liq,fcf=sp.symbols("ni eb liq fcf",real=True)
 iw=sp.Min(sp.Max(ni - sp.Max(eb,0),0),sp.Rational(6,100) * liq)
 cut=sp.Min(iw,sp.Max(fcf,0))
 assert cut.subs({ni:10,eb:12,liq:500,fcf:20})==0
 assert cut.subs({ni:30,eb:2,liq:0,fcf:20})==0
 assert (fcf - cut).subs({ni:40,eb:-5,liq:1000,fcf:25})==0
 assert (fcf - cut).subs({ni:40,eb:-5,liq:1000,fcf:-10})==-10
 vcfg={**sa.load_config()["precision_v5"]["valuation"],"enabled":True}
 cfg={**sa.load_config(),"precision_v5":{**sa.load_config()["precision_v5"],"valuation":vcfg}}
 base_m={"revenue_yoy":0.45,"revenue_yoy_prev":0.35,"gross_margin":0.62,"gross_margin_change":0.03,"revenue_ttm":140e6,"fcf_ttm":28e6,"fcf_margin":0.20,"owner_fcf_ttm":22e6,"buyback_ttm":18e6,"shares_yoy":-0.03,"ni_ttm":35e6,"ebit_ttm":2e6,"cash":830e6,"short_term_debt":0.0,"long_term_debt":0.0}
 got=sa.precision_score_v5("CRONX","2834","Pharmaceutical",base_m,cfg=cfg)
 op_got=sa.precision_score_v5("CRONX","2834","Pharmaceutical",{**base_m,"ebit_ttm":34e6},cfg=cfg)
 assert "NON_OPERATING_INTEREST_WINDFALL" in got["flags"] and got["dampers"]["fragility"]==1.0
 assert got["dampers"]["dilution"]==1.0 and op_got["dampers"]["dilution"] > 1.0
 fl=["FCF_POSITIVE_CONFIRMED"]
 dp.cyclical_peak_phase(got,base_m,fl,None)
 assert "NON_OPERATING_INTEREST_WINDFALL" in fl and "FCF_POSITIVE_CONFIRMED" not in fl
 d_fl=pq_doc({"NetCashProvidedByUsedInOperatingActivities":q8(r(0.22)),"PaymentsToAcquirePropertyPlantAndEquipment":q8(r(0.02)),"FinanceLeasePrincipalPayments":q8(r(0.25))})
 m_fl,rs_fl=gu.facts_metrics_bundle(d_fl,7,PQ_DAY)
 ex_fl=dp._v5_extra_metrics(d_fl,m_fl,PQ_DAY.isoformat(),rs_fl)
 q_fl,fl_chk=dp.check(d_fl,m_fl,None,PQ_DAY,PQ_CFG,rev_series=rs_fl)
 assert ex_fl["fcf_ttm"] < 0 and "FINANCE_LEASE_CAPEX_DEDUCTED" in fl_chk and "FCF_POSITIVE_CONFIRMED" not in fl_chk and q_fl is None


def test_theorem47_archetype_thesis_and_synthetic_100pct_gm_guard():
 m={"gross_margin":0.78,"gross_margin_change":0.04}
 fl=["OPERATING_LEVERAGE_CONFIRMED","PREPAYMENT_RPO_CONFIRMED"]
 th=lambda ar:gu.build_serenity_audit({"archetype":ar},m,fl,{})["thesis_type"]
 assert (th("HARDWARE_SUPPLY_BOTTLENECK"),th("SOFTWARE_CLOUD_NETWORK"),th("BIOTECH_PHARMA_MEDTECH"),th("CONSUMER_BRAND_PLATFORM"),th(None),th("FINANCIAL_EXCHANGE_INFRA"))==("BOTTLENECK_THESIS","PLATFORM_THESIS","COMMERCIAL_RAMP_THESIS","COMPOUNDER_THESIS","HYBRID","HYBRID")
 assert gu.archetype_of("ZZZ.T","日本市場標的",None,None) is None
 assert sa.classify_archetype("MSG",None,"enterprise message broker software")["archetype"]=="SOFTWARE_CLOUD_NETWORK"
 assert sa.classify_archetype("IBKR",None,"electronic stockbroker brokerage")["archetype"]=="FINANCIAL_EXCHANGE_INFRA"
 mk=lambda gp,cost=None:{"facts":{"us-gaap":{"Revenues":q8(r(1.0)),"GrossProfit":q8(r(gp)),**({"CostOfGoodsAndServicesSold":q8(r(cost))} if cost is not None else {})}}}
 assert bt.sec_fundamentals("CRON",1,mk(1.0))["gross_margin"] is None
 assert bt.sec_fundamentals("CORT",2,mk(0.9865,0.0135))["gross_margin"]==pytest.approx(0.9865)


def test_theorem48_xetra_non_eur_radar_dedupe_financial_sic_and_fpi_queue(tmp_path):
 cfg=dp.load_config()
 ends=("2025-03-31","2025-06-30","2025-09-30","2025-12-31","2026-03-31","2026-06-30","2026-09-30")
 mk_ser=lambda ccy:{"quarterlyTotalRevenue":[{"asOfDate":d,"currencyCode":ccy,"reportedValue":{"raw":2e8 * (1.8 if d[:4]=="2026" else 1.0)}} for d in ends]}
 inp=SimpleNamespace(cfg=cfg,fx_rates={"USD":1.0,"EUR":1.1,"CAD":0.72,"AUD":0.65},limits={"dilution_broken_pct":20.0,"atm_block_pct_of_market_cap":50.0},bars=lambda _s:[[20261101 + i,50.0,50.0,4e5] for i in range(25)],global_identity={"FNV.DE":{"name":"FRANCO-NEVADA CORP","market":"DE","currency":"EUR"},"SAP.DE":{"name":"SAP SE","market":"DE","currency":"EUR","sector":"Software"}})
 assert gu.evaluate_global_symbol("FNV.DE",mk_ser("CAD"),date(2026,12,11),inp)["exit_reason"]=="UNSPONSORED_SECONDARY_LISTING"
 assert gu.evaluate_global_symbol("SAP.DE",mk_ser("EUR"),date(2026,12,11),inp)["exit_reason"]!="UNSPONSORED_SECONDARY_LISTING"
 for sic,txt in (("6512","Real Estate Operators"),("6798","REIT"),(None,"韓國・기타 금융업"),(None,"日本・不動産業")):
  assert gu.non_operating_financial(sic,txt,cfg["quality"])
 rc_row=lambda s,mk,ccy,dv,ar="HARDWARE_SUPPLY_BOTTLENECK",ind="Semiconductors":{"symbol":s,"market":mk,"name":"Acme Semi","currency":ccy,"revenue_ttm_usd":8e7,"yoy":0.65,"gross_margin":0.58,"shares_yoy":0.01,"quarter":"2026-09-30","eligible":False,"ready":True,"exit_reason":"REVENUE_TTM_BELOW_MIN","basis":"V5_CONTINUOUS","liquidity":{"dv":dv},"score":74.0,"flags":[],"archetype":ar,"industry":ind,"equity_capture":"NONE","serenity_audit":{"thesis_type":"BOTTLENECK_THESIS"}}
 ded=dp.dedupe_listings({"ACME.TO":rc_row("ACME.TO","CA","CAD",3e6),"ACM.DE":rc_row("ACM.DE","DE","CAD",5e5),"UNK.KS":rc_row("UNK.KS","KR","KRW",2e6,ar=None,ind="韓國市場標的")})
 assert ded["ACM.DE"].get("duplicate_of")=="ACME.TO" and ded["ACM.DE"]["exit_reason"]=="REVENUE_TTM_BELOW_MIN"
 assert [x["symbol"] for x in dp.discovery_radar(ded,set(),cfg)]==["ACME.TO"]
 rt=tmp_path / "rt";(rt / "config").mkdir(parents=True);(rt / "data/cache/tw_monthly_feeds").mkdir(parents=True)
 for f in ("global-free-sources-v1.json","industry-rotation-v1.json","serenity-ticker-map-v1.json","option-adr-map-v1.json"):
  (rt / "config" / f).write_bytes((ROOT / "config" / f).read_bytes())
 tw_rows=[{"公司代號":f"{2000 + i}","營業收入-去年同月增減(%)":"80","累計營業收入-前期比較增減(%)":"60","累計營業收入-當月累計營收":"9000000"} for i in range(120)]
 (rt / "data/cache/tw_monthly_feeds/twse.json").write_text(json.dumps(tw_rows,ensure_ascii=False),encoding="utf-8")
 batch,_,_=gu.select_nonsec_batch(rt,batch_size=20,cfg=cfg,store={"symbols":{}},fpi_symbols=["ASML","TSM","ARM"],fpi_batch_size=3)
 assert all(s in batch[:45] for s in ("ASML","TSM","ARM"))
 f_eur={"facts":{"ifrs-full":{"Revenue":{"units":{"EUR":[{"start":"2024-01-01","end":"2024-12-31","val":2e10,"form":"20-F"},{"start":"2025-01-01","end":"2025-12-31","val":2.8e10,"form":"20-F"}],"USD":[{"start":"2024-01-01","end":"2024-12-31","val":2.2e10,"form":"20-F"},{"start":"2025-01-01","end":"2025-12-31","val":3.0e10,"form":"20-F"}]}}}}}
 assert vc.canonical_fpi_currency(f_eur,"ASML")[0]=="EUR" and not hasattr(vc,"FPI_CURRENCY")
 html_no_ccy=b"<table><tr><td>2026</td><td>in millions</td></tr><tr><td>Period</td><td>Q4</td><td>Q3</td><td>Q2</td><td>Q1</td></tr><tr><td>Revenues</td><td>16</td><td>14</td><td>12</td><td>10</td></tr></table>"
 assert vc.parse_sec_6k_exhibit(html_no_ccy,filed="2027-02-15",source_url="https://www.sec.gov/Archives/edgar/data/1/000000000126000001/ex.htm",default_currency=None)==[]
 assert vc.parse_sec_6k_exhibit(b"<p>in millions of EUR</p>" + html_no_ccy,filed="2027-02-15",source_url="https://www.sec.gov/Archives/edgar/data/1/000000000126000001/ex.htm",default_currency=None)[0]["unit"]=="EUR"


def test_v1300_serial_atm_pending_release_macro_newest_and_seal_wiring(tmp_path):
 cfg=dp.load_config();lim=json.loads((ROOT / "config/thesis-phase-policy-v1.json").read_text("utf-8"))["thresholds"]
 recent={"form":["424B5","424B5"],"filingDate":["2026-11-10","2026-08-05"],"accessionNumber":["0000000001-26-000002","0000000001-26-000001"],"primaryDocument":["a.htm","b.htm"]}
 atm=vc.shelf_and_prospectus(recent,1,date(2026,12,11),lambda _u:b"at-the-market offering up to $50 million")
 assert atm["b5"]==["2026-11-10","2026-08-05"]
 sev,sfl=dp.equity_capture_severity({"shares_yoy":0.03,"gross_margin_change":0.01},None,True,lim,cfg,b5_12m=2)
 assert sev=="MATERIAL_OVERHANG" and "SERIAL_ATM_OVERHANG" in sfl
 assert sa.confidence6({"cik":1,"symbol":"X","gross_margin":0.6,"flags":["SERIAL_ATM_OVERHANG"]})["company_capture_confidence"]=="MEDIUM"
 ca_rt=tmp_path / "ca";(ca_rt / "config").mkdir(parents=True);(ca_rt / "data/cache").mkdir(parents=True)
 ca_doc={"schema_version":1,"entries":[{"target_market":"US","target_symbol":"TGT","acquirer_market":"US","acquirer_symbol":"ACQ","kind":"ALL_STOCK","exchange_ratio":4.5,"cash_per_share":None,"currency":None,"announced_on":"2026-06-01","expected_close":"2026-Q4","status":"PENDING","status_on":"2026-06-01","source_url":"https://www.sec.gov/Archives/edgar/data/1/000000000126000001/d.htm","source_date":"2026-06-01","review_by":"2026-12-31"}]}
 (ca_rt / "config/corporate-actions-v1.json").write_text(json.dumps(ca_doc),encoding="utf-8")
 obj=SimpleNamespace(root=ca_rt,_pending_cache={},filings={"TGT":{"kl":[["DELISTING_OR_DEREGISTRATION","2026-11-20","25"]],"k8":[["2026-11-19","1.02"]]}})
 assert "TGT" in dp.Inputs.pending_for(obj,date(2026,12,11))
 obj._pending_cache.clear();obj.filings["TGT"]["k8"].append(["2026-11-20","2.01"])
 assert "TGT" not in dp.Inputs.pending_for(obj,date(2026,12,11))
 acts0=seal.actions(ca_rt,datetime(2026,12,11,tzinfo=timezone.utc))
 assert acts0["TGT"][5]==4.5 and len(acts0["ACQ"])==5
 (ca_rt / "data/cache/sec_filings").mkdir(parents=True)
 (ca_rt / "data/cache/sec_filings/latest.json").write_text(json.dumps({"collected_at":"2026-12-11T00:00:00Z","max_age_hours":168.0,"payload":{"records":{"TGT":{"u":"2026-12-10",**obj.filings["TGT"]}}}}),encoding="utf-8")
 assert seal.actions(ca_rt,datetime(2026,12,11,tzinfo=timezone.utc))=={}
 (ca_rt / "data/cache/macro_industry").mkdir(parents=True);(ca_rt / "data/v342-macro").mkdir(parents=True)
 (ca_rt / "data/cache/macro_industry/latest.json").write_text(json.dumps({"payload":{"as_of":"2026-12-01","company_ranking":[{"ticker":"AAA","phase":"DISCOVERY"}]}}),encoding="utf-8")
 (ca_rt / "data/v342-macro/industry_rotation_latest.json").write_text(json.dumps({"as_of":"2026-12-10","company_ranking":[{"ticker":"AAA","phase":"COMMERCIAL_VALIDATION"}]}),encoding="utf-8")
 assert dp._macro_phases(ca_rt,ref_day=date(2026,12,11))["AAA"]=="COMMERCIAL_VALIDATION"
 deny=seal._deny()
 assert seal._clean_ind("其他電腦周邊設備（SIC 3577）",deny)=="其他電腦周邊設備"
 assert seal._clean_ind("精準醫療與生物製劑（含抗體與細胞療法、臨床商化產品）",deny)=="精準醫療與生物製劑"
 (ca_rt.parent / "Cache/sec_companyfacts/ciks").mkdir(parents=True,exist_ok=True)
 (ca_rt.parent / "Cache/sec_companyfacts/ciks/CIK0000000099.json").write_text(json.dumps({"cik":99,"facts":{"us-gaap":{"RevenueRemainingPerformanceObligation":{"units":{"USD":[{"end":"2026-09-30","filed":"2026-11-01","val":2.4e9,"form":"10-Q"}]}}}}}),encoding="utf-8")
 (ca_rt / "data/cache/active_pool.json").write_text(json.dumps({"asof":"2026-12-11","members":[{"symbol":"PLTRX","cik":99,"archetype":"SOFTWARE_CLOUD_NETWORK","serenity_audit":{"thesis_type":"PLATFORM_THESIS","risk_flags":["SERIAL_ATM_OVERHANG"]}}],"global_top20":[]}),encoding="utf-8")
 (ca_rt / "data/cache/serenity_signals_latest.json").write_text(json.dumps({"generated_at":"2026-12-11T00:00:00Z","signals":[{"symbol":"PLTRX","lifecycle":"ACTIVE"}]}),encoding="utf-8")
 with patch.object(seal,"SCRATCH",ca_rt):
  sr=seal.serenity_blocks({"universe":[]})["PLTRX"]
 assert sr["ord_now"]==["RPO $2.4B","SUPPORTED"] and sr["sv"]=="ACTIVE" and "一年內多次申報增發且伴隨 ATM 稀釋" in sr["rf"]
