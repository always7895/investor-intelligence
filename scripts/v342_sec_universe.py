#!/usr/bin/env python3
"""B36 R1: dynamic SEC-screened original 13-layer cohort, NOT options-card universe."""
from __future__ import annotations
import json, sys
from pathlib import Path
import core_primitives as cp

S = Path(__file__).resolve().parents[1]; C, RUN, OUT = S, S / "data/v342-sec-core/run-data", S / "data/v342-sec-core/output"

def read(path):
    p = path.resolve()
    if p != S and S not in p.parents: raise RuntimeError("INPUT_OUTSIDE_INSTALLED_RUNTIME")
    return json.loads(p.read_text(encoding="utf-8"))
sha = lambda p: cp.sha256_hex(p.read_bytes())
canon = lambda v: cp.canon_bytes(v, ensure_ascii=False, allow_nan=False).decode("utf-8")
def main():
    sys.path.insert(0, str(S / "scripts"))
    import active_pool  # v3.5.9: the cohort is the dynamic pool; the 61-name lock is gone
    layers = active_pool.layers_doc(S)["layers"]; originals = sorted({x["symbol"] for l in layers for x in l["capturers"]}); N = len(originals)
    identity, eligible, ranked = read(RUN / "identity.json"), read(RUN / "eligible.json"), read(RUN / "top20-sec-core.json")
    matching, annual = {x["ticker"]: x for x in identity["selected"]}, {x["ticker"]: x for x in eligible["items"]}
    assert 20 <= N <= 65 and 20 <= len(matching) <= N and 20 <= len(annual) <= len(matching) and set(annual) <= set(matching) <= set(originals) and len(ranked["ranks"]) == 20
    states = []
    for t in originals:
        st = "SEC_10K_TWO_YEAR_BOUND" if t in annual else "SEC_IDENTITY_NO_BOUND_ANNUAL_FACTS" if t in matching else "SEC_US_LISTING_IDENTITY_UNVERIFIED"
        row = {"ticker": t, "state": st, "research_layer_only": True, "quote_state": "NO_QUOTE", "price": None, "sec_us_listing_identity_established": t in matching}
        if t in matching: row["exchange"] = matching[t]["exchange"]
        if t in annual:
            a = annual[t]; assert a["both_revenue_operands_sec_bound"] is True and a["accession_crosschecked"] is True
            row.update({k: a[k] for k in ("revenue_yoy", "net_income_margin", "source_sha256", "source_acquired_at", "filed", "period_end")}, accession_crosschecked=True, both_revenue_operands_sec_bound=True)
        states.append(row)
    rank_rows = []
    for i, r in enumerate(ranked["ranks"], 1):
        assert r["rank"] == i and r["ticker"] in annual and r["price_state"] == "NO_QUOTE" and r["last_price"] is None and r["quote_date"] is None
        assert r["no_quote_branch_v1"] is True and r["original_score_parts"]["renorm_denominator"] == 75 and r["both_revenue_operands_sec_bound"] is True and r["accession_crosschecked"] is True
        rank_rows.append({"rank": i, "ticker": r["ticker"], "score": r["score"], "original_layer": r["original_layer"], "revenue_yoy": r["revenue_yoy"],
                          "net_income_margin": r["net_income_margin"], "annual_revenue_usd": r["revenue_usd"], "prior_annual_revenue_usd": r["prior_revenue_usd"],
                          "filed": r["filed"], "period_end": r["period_end"], "source_sha256": r["source_sha256"], "source_acquired_at": r["source_acquired_at"],
                          "both_revenue_operands_sec_bound": True, "no_quote_branch_v1": True, "no_quote_method": "B34_SEC_ONLY_EXPLICIT_NO_QUOTE_V1",
                          "price_state": "NO_QUOTE", "last_price": None, "quote_date": None, "market_cap": None, "long_term_return": None})
    counts = {st: sum(x["state"] == st for x in states) for st in ("SEC_10K_TWO_YEAR_BOUND", "SEC_IDENTITY_NO_BOUND_ANNUAL_FACTS", "SEC_US_LISTING_IDENTITY_UNVERIFIED")}
    assert sum(counts.values()) == N and counts["SEC_10K_TWO_YEAR_BOUND"] == len(annual) and len({x["ticker"] for x in rank_rows}) == 20
    latest_filed, last_period = max(x["filed"] for x in annual.values()), max(x["period_end"] for x in annual.values())
    retrieved, annual_retrieved, REPORT_MAX_BYTES = identity["retrieved_at"], eligible["retrieved_at"], 100_000
    trend_bases = {t: row["revenue_trend_basis"] for t, row in sorted(annual.items()) if isinstance(row.get("revenue_trend_basis"), dict)}
    q_cov = eligible.get("quarterly_coverage")
    if (RUN / "fundamentals.json").is_file():
        try:
            fdoc = read(RUN / "fundamentals.json")
            if q_cov is None and isinstance(fdoc.get("quarterly_coverage"), dict): q_cov = fdoc["quarterly_coverage"]
            for t, qb in sorted((fdoc.get("sec_only_quarterly") or {}).items()):
                if t not in trend_bases and isinstance(qb, dict) and qb.get("status") == "OK" and isinstance(qb.get("revenue_trend_basis"), dict): trend_bases[t] = qb["revenue_trend_basis"]
        except (OSError, ValueError, KeyError, TypeError): pass
    report = {"schema": "V342_SEC_GROWTH_TOP20_V2", "method": "B34_SEC_ONLY_EXPLICIT_NO_QUOTE_V1", "source": "V342_INSTALLED_SEC_REFRESH",
              "qualification": "SEC_ACC_BOUND_SOURCE_QUALIFIED", "publication_status": "QUALIFIED", "published": True, "generated_at": ranked["computed_at"],
              "source_report_sha256": sha(RUN / "top20-sec-core.json"), "price_state": "NO_QUOTE", "swedish_market_state": "PAUSED",
              "guidance_state": "GUIDANCE_NOT_VERIFIED", "owner_watchlist_inherited": False, "model_calls": 0, "options_scope": "OUT_OF_V342_FROZEN_B8_2",
              "coverage": {"scope": "US_SEC_ORIGINAL_13_LAYER_SCREENED_CO HORT".replace(" ", ""), "frozen_industry_layer_count": len(layers), "screened_symbol_count": N,
                           "sec_listing_identity_count": len(matching), "annual_two_period_sec_bound_count": len(annual), "sec_identity_without_bound_annual_count": len(matching) - len(annual),
                           "unverified_sec_listing_identity_count": N - len(matching), "typed_status_count": N, "ranked_count": 20, "source_basis": "FROZEN_B8_2_13_LAYER_CAPTURERS_AND_SEC_EDGAR",
                           "sec_identity_retrieved_at": retrieved, "sec_annual_retrieved_at": annual_retrieved, "latest_annual_filed_at": latest_filed,
                           "latest_annual_period_end": last_period, "freshness_semantics": "SEC_ANNUAL_FILING_DATE_NOT_MARKET_QUOTE", "swedish_status": "PAUSED_WITH_NO_APPROVED_PRICE"},
              "universe": states, "ranks": rank_rows, "records": rank_rows}
    if isinstance(q_cov, dict): report["quarterly_coverage"] = q_cov
    for cand_bases in ([trend_bases, {r["ticker"]: trend_bases[r["ticker"]] for r in rank_rows if r["ticker"] in trend_bases}] if trend_bases else ()):
        if len((cand := {**report, "revenue_trend_basis": cand_bases}) and canon(cand).encode("utf-8")) <= REPORT_MAX_BYTES: report = cand; break
    OUT.mkdir(parents=True, exist_ok=True); path = OUT / "v342-sec-growth-report.json"; path.write_text(canon(report) + "\n", encoding="utf-8")
    (OUT / "b36-sec-universe.json").write_text(canon({"schema": "B36_R1_SEC_SCREENED_UNIVERSE_V1", "scope": "TOP20_SERENITY_LEOPOLD_BOTTLENECK_AND_SEC_COMPANY_CARDS",
          "options_cards": "OUT_OF_SCOPE_B8_2_BYTE_IDENTICAL", "original_layers": len(layers), "screened_total": N, "sec_matched": len(matching), "sec_annual_bound": len(annual),
          "not_annual_bound": len(matching) - len(annual), "not_verified_sec_identity": N - len(matching), "ranked": 20, "SEC_identity_retrieved_at": retrieved,
          "SEC_annual_retrieved_at": annual_retrieved, "latest_filed": latest_filed, "latest_period_end": last_period, "source_input_digest": sha(RUN / "top20-sec-core.json"), "output_sha256": sha(path)}) + "\n", encoding="utf-8")
    print(json.dumps({"schema": "R1_SEC_COHORT", "screened": N, "sec_listing": len(matching), "annual_bound": len(annual), "ranked": len(rank_rows), "options": "UNCHANGED_OUT_OF_SCOPE"}))
if __name__ == "__main__": main()
