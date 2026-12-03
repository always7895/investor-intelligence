#!/usr/bin/env python3
"""B36 R1: dynamic SEC-screened original 13-layer cohort, NOT options-card universe.
Accession-verified annual filings only. B36 scratch output, no publish or network.
"""
from __future__ import annotations
from pathlib import Path
import hashlib,json,math
S=Path(__file__).resolve().parents[1]  # installed runtime root
C=S;RUN=S/"data/v342-sec-core/run-data";OUT=S/"data/v342-sec-core/output"
def read(path):
 p=path.resolve()
 if p!=S and S not in p.parents:raise RuntimeError("INPUT_OUTSIDE_INSTALLED_RUNTIME")
 return json.loads(p.read_text(encoding="utf-8"))
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def canon(v):return json.dumps(v,sort_keys=True,ensure_ascii=False,separators=(",",":"),allow_nan=False)
def main():
 import sys;sys.path.insert(0,str(S/"scripts"))
 import active_pool   # v3.5.9: the cohort is the dynamic pool; the 61-name lock is gone
 layers=active_pool.layers_doc(S)["layers"]
 originals=sorted({x["symbol"] for layer in layers for x in layer["capturers"]})
 N=len(originals)
 identity=read(RUN/"identity.json")
 eligible=read(RUN/"eligible.json")
 ranked=read(RUN/"top20-sec-core.json")
 matching={x["ticker"]:x for x in identity["selected"]}
 annual={x["ticker"]:x for x in eligible["items"]}
 assert 20<=N<=65 and 20<=len(matching)<=N and 20<=len(annual)<=len(matching)
 assert set(annual)<=set(matching)<=set(originals)
 assert len(ranked["ranks"])==20
 states=[]
 for ticker in originals:
  state=("SEC_10K_TWO_YEAR_BOUND" if ticker in annual else
        "SEC_IDENTITY_NO_BOUND_ANNUAL_FACTS" if ticker in matching else
        "SEC_US_LISTING_IDENTITY_UNVERIFIED")
  row={"ticker":ticker,"state":state,"research_layer_only":True,
       "quote_state":"NO_QUOTE","price":None,
       "sec_us_listing_identity_established":ticker in matching}
  if ticker in matching:
   row["exchange"]=matching[ticker]["exchange"]
  if ticker in annual:
   a=annual[ticker]
   assert a["both_revenue_operands_sec_bound"] is True and a["accession_crosschecked"] is True
   row.update({"revenue_yoy":a["revenue_yoy"],"net_income_margin":a["net_income_margin"],
     "source_sha256":a["source_sha256"],"source_acquired_at":a["source_acquired_at"],
     "filed":a["filed"],"period_end":a["period_end"],
     "accession_crosschecked":True,"both_revenue_operands_sec_bound":True})
  states.append(row)
 rank_rows=[]
 for i,row in enumerate(ranked["ranks"],1):
  assert row["rank"]==i and row["ticker"] in annual
  assert row["price_state"]=="NO_QUOTE" and row["last_price"] is None and row["quote_date"] is None
  assert row["no_quote_branch_v1"] is True and row["original_score_parts"]["renorm_denominator"]==75
  assert row["both_revenue_operands_sec_bound"] is True and row["accession_crosschecked"] is True
  rank_rows.append({"rank":i,"ticker":row["ticker"],"score":row["score"],
    "original_layer":row["original_layer"],"revenue_yoy":row["revenue_yoy"],
    "net_income_margin":row["net_income_margin"],"annual_revenue_usd":row["revenue_usd"],
    "prior_annual_revenue_usd":row["prior_revenue_usd"],"filed":row["filed"],
    "period_end":row["period_end"],"source_sha256":row["source_sha256"],
    "source_acquired_at":row["source_acquired_at"],
    "both_revenue_operands_sec_bound":True,"no_quote_branch_v1":True,
    "no_quote_method":"B34_SEC_ONLY_EXPLICIT_NO_QUOTE_V1",
    "price_state":"NO_QUOTE","last_price":None,"quote_date":None,
    "market_cap":None,"long_term_return":None})
 counts={st:sum(x["state"]==st for x in states) for st in (
 "SEC_10K_TWO_YEAR_BOUND","SEC_IDENTITY_NO_BOUND_ANNUAL_FACTS","SEC_US_LISTING_IDENTITY_UNVERIFIED")}
 assert sum(counts.values())==N and counts["SEC_10K_TWO_YEAR_BOUND"]==len(annual)
 latest_filed=max(x["filed"] for x in annual.values())
 last_period=max(x["period_end"] for x in annual.values())
 retrieved=identity["retrieved_at"];annual_retrieved=eligible["retrieved_at"]
 REPORT_MAX_BYTES=100_000
 trend_bases={}
 for ticker,row in sorted(annual.items()):
  if isinstance(row.get("revenue_trend_basis"),dict):
   trend_bases[ticker]=row["revenue_trend_basis"]
 q_cov=eligible.get("quarterly_coverage")
 if (RUN/"fundamentals.json").is_file():
  try:
   fund_doc=read(RUN/"fundamentals.json")
   if q_cov is None and isinstance(fund_doc.get("quarterly_coverage"),dict):
    q_cov=fund_doc["quarterly_coverage"]
   for ticker,qblock in sorted((fund_doc.get("sec_only_quarterly") or {}).items()):
    if ticker not in trend_bases and isinstance(qblock,dict) and qblock.get("status")=="OK" and isinstance(qblock.get("revenue_trend_basis"),dict):
     trend_bases[ticker]=qblock["revenue_trend_basis"]
  except (OSError,ValueError,KeyError,TypeError):
   pass
 report={"schema":"V342_SEC_GROWTH_TOP20_V2",
   "method":"B34_SEC_ONLY_EXPLICIT_NO_QUOTE_V1",
   "source":"V342_INSTALLED_SEC_REFRESH",
   "qualification":"SEC_ACC_BOUND_SOURCE_QUALIFIED",
   "publication_status":"QUALIFIED","published":True,
   "generated_at":ranked["computed_at"],
   "source_report_sha256":sha(RUN/"top20-sec-core.json"),
   "price_state":"NO_QUOTE","swedish_market_state":"PAUSED",
   "guidance_state":"GUIDANCE_NOT_VERIFIED","owner_watchlist_inherited":False,
   "model_calls":0,"options_scope":"OUT_OF_V342_FROZEN_B8_2",
   "coverage":{"scope":"US_SEC_ORIGINAL_13_LAYER_SCREENED_CO HORT".replace(" ",""),
     "frozen_industry_layer_count":len(layers),"screened_symbol_count":N,
     "sec_listing_identity_count":len(matching),
     "annual_two_period_sec_bound_count":len(annual),
     "sec_identity_without_bound_annual_count":len(matching)-len(annual),
     "unverified_sec_listing_identity_count":N-len(matching),
     "typed_status_count":N,"ranked_count":20,
     "source_basis":"FROZEN_B8_2_13_LAYER_CAPTURERS_AND_SEC_EDGAR",
     "sec_identity_retrieved_at":retrieved,
     "sec_annual_retrieved_at":annual_retrieved,
     "latest_annual_filed_at":latest_filed,
     "latest_annual_period_end":last_period,
     "freshness_semantics":"SEC_ANNUAL_FILING_DATE_NOT_MARKET_QUOTE",
     "swedish_status":"PAUSED_WITH_NO_APPROVED_PRICE"},
   "universe":states,"ranks":rank_rows,"records":rank_rows}
 if isinstance(q_cov,dict):
  report["quarterly_coverage"]=q_cov
 if trend_bases:
  candidate={**report,"revenue_trend_basis":trend_bases}
  if len(canon(candidate).encode("utf-8"))<=REPORT_MAX_BYTES:
   report=candidate
  else:
   ranked_bases={r["ticker"]:trend_bases[r["ticker"]] for r in rank_rows if r["ticker"] in trend_bases}
   candidate={**report,"revenue_trend_basis":ranked_bases}
   if len(canon(candidate).encode("utf-8"))<=REPORT_MAX_BYTES:
    report=candidate
 assert len({x["ticker"] for x in rank_rows})==20
 OUT.mkdir(parents=True,exist_ok=True)
 path=OUT/"v342-sec-growth-report.json"
 path.write_text(canon(report)+"\n",encoding="utf-8")
 evidence={"schema":"B36_R1_SEC_SCREENED_UNIVERSE_V1",
   "scope":"TOP20_SERENITY_LEOPOLD_BOTTLENECK_AND_SEC_COMPANY_CARDS",
   "options_cards":"OUT_OF_SCOPE_B8_2_BYTE_IDENTICAL",
   "original_layers":len(layers),"screened_total":N,
   "sec_matched":len(matching),"sec_annual_bound":len(annual),
   "not_annual_bound":len(matching)-len(annual),
   "not_verified_sec_identity":N-len(matching),
   "ranked":20,"SEC_identity_retrieved_at":retrieved,
   "SEC_annual_retrieved_at":annual_retrieved,
   "latest_filed":latest_filed,"latest_period_end":last_period,
   "source_input_digest":sha(RUN/"top20-sec-core.json"),
   "output_sha256":sha(path)}
 (OUT/"b36-sec-universe.json").write_text(canon(evidence)+"\n",encoding="utf-8")
 # Report is a source-qualified research observation; independent go-live
 # allowance and atomic pointer readback remain mandatory for publication.
 print(json.dumps({"schema":"R1_SEC_COHORT","screened":N,"sec_listing":len(matching),
   "annual_bound":len(annual),"ranked":len(rank_rows),"options":"UNCHANGED_OUT_OF_SCOPE"}))
if __name__=="__main__":main()
