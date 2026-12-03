#!/usr/bin/env python3
"""B33 SEC-core accession-bound repair.

B8.2 original Serenity and Leopold are imported and ACTUALLY EXECUTED;
B8.2 original bottleneck.build runs with strictly allowed SEC data adapters.
Installed-runtime SEC-only producer. No model, public SEC/NasdaqTrader allowlisted GET.
"""
from __future__ import annotations
import contextlib
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sys
from unittest.mock import patch

import active_pool
import sec_core_b32 as s
import serenity_signals as serenity
import leopold_positions as leopold
import bottleneck_top20_v3 as rank
import revenue_trend

CANDIDATE = Path(__file__).resolve().parents[1]
HERE = CANDIDATE
ORIGINAL_STAGE = CANDIDATE / "config" / "v342-original-dependency-pins.json"
CACHE_NAMESPACE=os.environ.get("B33_CACHE_NAMESPACE","")
if CACHE_NAMESPACE:
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,32}",CACHE_NAMESPACE):
        raise RuntimeError("INVALID_OWN_SCRATCH_CACHE_NAMESPACE")
    s.CACHE=s.RUN/("source-cache-"+CACHE_NAMESPACE)
LAYERS = CANDIDATE / "config/bottleneck-layers-v3.json"
SERENITY_OUT = s.RUN / "serenity_signals_latest.json"
LEOPOLD_OUT = s.RUN / "leopold_positions_latest.json"

ANNUAL_FORMS = frozenset(("10-K", "10-K/A"))
FPI_FORMS = frozenset(("20-F", "20-F/A", "40-F", "40-F/A", "6-K", "6-K/A"))
Q4_GUARD_BOUNDS = (0.5, 2.0)
ACCESSION = re.compile(r"^\d{10}-\d{2}-\d{6}$")
HISTORY_NAME = re.compile(r"^CIK\d{10}-submissions-\d+\.json$")
REVENUE = tuple(s.REVENUE_CONCEPTS)

def sha(data):
    return hashlib.sha256(data).hexdigest()

def ensure_original_modules():
    stage = s.load_json(ORIGINAL_STAGE)
    for name in ("serenity_signals.py", "leopold_positions.py"):
        actual = sha((CANDIDATE/"scripts"/name).read_bytes())
        if actual != stage["pinned_hashes"][f"scripts/{name}"]:
            raise s.SourceFailure("ORIGINAL_SCREENING_SOURCE_MODIFIED")
    return True

def original_layers():
    # v3.5.9: the cohort is the dynamic pool (data/cache/active_pool.json), the static 13 layers only before the first pool
    import active_pool
    return active_pool.layers_doc(CANDIDATE, LAYERS)["layers"]

def raw_sec_mapping():
    data,meta = s.from_sec_json(s.SEC_MAPPING,ttl_hours=.75)
    if not isinstance(data,dict) or not isinstance(data.get("fields"),list) or not isinstance(data.get("data"),list):
        raise s.SourceFailure("SEC_IDENTITY_SCHEMA_INVALID")
    fields=data["fields"]
    if not {"cik","ticker","exchange","name"}.issubset(fields):
        raise s.SourceFailure("SEC_IDENTITY_SCHEMA_INVALID")
    result={}
    for vals in data["data"]:
        try:
            row=dict(zip(fields,vals))
            ticker=str(row["ticker"]).strip().upper()
            cik=int(row["cik"])
            exchange=str(row["exchange"]).strip()
            name=str(row["name"]).strip()
            if ticker and name and exchange and 0<cik<10**10:
                if ticker in result and result[ticker]["cik"]!=cik:
                    raise s.SourceFailure("SEC_TICKER_CONFLICT")
                result[ticker]={"ticker":ticker,"cik":cik,"exchange":exchange,"name":name}
        except (KeyError,ValueError,TypeError):
            continue
    if len(result)<5000:
        raise s.SourceFailure("SEC_IDENTITY_COVERAGE_INSUFFICIENT")
    return result,meta

def step_identity_shards():
    all_sec,meta=raw_sec_mapping()
    symdir,dir_meta=s.source_get(s.NASDAQ_DIRECTORY,ttl_hours=.75)
    nasdaq_rows,raw_dir_count=s.parse_nasdaq_directory(symdir)
    layer_members={c["symbol"] for layer in original_layers() for c in layer["capturers"]}
    selected=[all_sec[t] for t in layer_members if t in all_sec]
    if len(selected)<20:
        raise s.SourceFailure("B33_ORIGINAL_LAYERS_SEC_COVERAGE_LOW")
    # When NasdaqTrader has a verified record, its sole use is identity confirmation.
    # NYSE-listed issuers derive identity from SEC mapping; never fetch otherlisted.txt.
    for item in selected:
        if item["exchange"].lower().startswith("nasdaq") and item["ticker"] in nasdaq_rows:
            item["nasdaqtrader_identity_corroborated"]=True
        else:item["nasdaqtrader_identity_corroborated"]=False
    seed=os.environ.get("B33_COHORT_SEED","B33-A")
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,32}",seed):
        raise s.SourceFailure("INVALID_SAMPLE_CONFIG")
    limit=s.env_int("B33_COHORT_LIMIT",len(selected),20,120)
    selected.sort(key=lambda r:sha((seed+":"+r["ticker"]).encode("ascii")))
    selected=selected[:min(limit,len(selected))]
    document={"schema":"B33_SEC_ORIGINAL_LAYER_IDENTITY_V1",
              "retrieved_at":s.iso(),"matched_original_layers":len(layer_members & set(all_sec)),
              "original_layer_candidates":len(layer_members),
              "sec_source_sha256":meta["sha256"],"nasdaqtrader_source_sha256":dir_meta["sha256"],
              "nasdaq_directory_record_count":raw_dir_count,
              "limited_sample":len(selected)<len(layer_members & set(all_sec)),
              "cohort_seed":seed,"cohort_limit":limit,"selected":selected}
    s.store_json(s.RUN/"identity.json",document)
    return {"status":"OK","reason":"SEC_IDENTITIES_JOINED_TO_ORIGINAL_LAYERS",
            "count":len(selected),"rights":"ALLOWED_SEC_AND_NASDAQ_LISTED_IDENTITY",
            "source_digest":sha(s.canon(document))}

def annual_variants(facts):
    gaap=facts.get("facts",{}).get("us-gaap",{})
    if not isinstance(gaap,dict):return {}
    grouped={}
    for concept in REVENUE:
        entry=gaap.get(concept,{})
        if not isinstance(entry,dict):continue
        rows=(entry.get("units") or {}).get("USD",[])
        output={}
        for f in rows if isinstance(rows,list) else []:
            if not isinstance(f,dict) or f.get("form") not in ANNUAL_FORMS:continue
            start=s.parse_date(f.get("start"))
            end=s.parse_date(f.get("end"))
            filed=s.parse_date(f.get("filed"))
            accession=f.get("accn")
            val=f.get("val")
            if (not start or not end or not filed or end>s.utcnow().date() or filed>s.utcnow().date()
                or not 330<=(end-start).days<=385 or not isinstance(accession,str)
                or not ACCESSION.fullmatch(accession)
                or not isinstance(val,(int,float)) or not math.isfinite(val) or val<=0):continue
            if (s.utcnow().date()-end).days>1750:continue
            row={"accession":accession,"form":f["form"],
                 "period_start":start.isoformat(),"period_end":end.isoformat(),
                 "filed":filed.isoformat(),"revenue":float(val),"concept":concept}
            k=(accession,row["period_end"],row["period_start"],row["filed"])
            if k in output and output[k]!=row:raise s.SourceFailure("SEC_REVENUE_FACT_CONFLICT")
            output[k]=row
        if output:
            grouped[concept]=sorted(output.values(),key=lambda v:(v["period_end"],v["filed"],v["accession"]),reverse=True)
    return grouped


def _is_ifrs_or_fpi(facts):
    """True when companyfacts uses ifrs-full or files revenue solely via foreign-private-issuer forms."""
    fact_root = facts.get("facts", {}) if isinstance(facts, dict) else {}
    if isinstance(fact_root.get("ifrs-full"), dict) and fact_root["ifrs-full"]:
        return True
    forms = set()
    for taxonomy, tag in rank.REVENUE_TAGS:
        units = (fact_root.get(taxonomy) or {}).get(tag, {}).get("units", {})
        if not isinstance(units, dict):
            continue
        for rows in units.values():
            for row in rows if isinstance(rows, list) else []:
                if isinstance(row, dict) and isinstance(row.get("form"), str):
                    forms.add(row["form"])
    return bool(forms) and forms.issubset(FPI_FORMS)


def _neighbour_row(series, target_end, direction):
    """Nearest direct quarter in `series` lying 76-106 days before (`-1`) or after (`+1`) `target_end`."""
    t_date = date.fromisoformat(target_end)
    best = None
    best_dist = None
    for end, row in series.items():
        if row.get("derived") == "annual_minus_9m":
            continue
        delta = (date.fromisoformat(end) - t_date).days * direction
        if revenue_trend.QUARTER_GAP_DAYS[0] <= delta <= revenue_trend.QUARTER_GAP_DAYS[1]:
            dist = abs(delta - 91)
            if best is None or dist < best_dist:
                best, best_dist = row, dist
    return best


def _guard_derived(derived_candidates, series, unit, rejections):
    """Apply positive + [0.5x, 2.0x] neighbour bounds to derived Q4/Q1 candidates before mutating `series`."""
    lo, hi = Q4_GUARD_BOUNDS
    for end, q_row in sorted(derived_candidates.items()):
        val = q_row["val"]
        prev_row = _neighbour_row(series, end, -1)
        next_row = _neighbour_row(series, end, 1)
        prev_val = prev_row["val"] if prev_row is not None else None
        next_val = next_row["val"] if next_row is not None else None
        reason = None
        if val < 0:
            reason = "Q4_GUARD_NEGATIVE"
        elif val == 0:
            reason = "Q4_GUARD_NONPOSITIVE"
        else:
            neighbours = [v for v in (prev_val, next_val) if v is not None and v > 0]
            if neighbours and all(not (lo * nb <= val <= hi * nb) for nb in neighbours):
                reason = "Q4_GUARD_OUTLIER"
        if reason is not None:
            rejections.append({
                "end": end, "val": float(val), "unit": unit, "reason": reason,
                "operands": q_row["operands"],
                "prev_val": float(prev_val) if prev_val is not None else None,
                "next_val": float(next_val) if next_val is not None else None,
            })
        else:
            series[end] = q_row


def _extract_quarter_series_guarded(facts):
    """Build quarterly revenue series using bottleneck_top20_v3 `_quarter_series` rules plus Q4/Q1 guard.

    80-100 d direct rows; Q4 = FY (350-380 d) - 9M (260-285 d); Q1 = 6M (170-195 d) - Q2 (80-100 d).
    Guard rejects derived quarters <= 0 or outside [0.5x, 2x] of all available neighbours, preserving both `filed` dates.
    When multiple revenue tags cover the newest window, a contiguous 4-quarter gap-free series beats a gapped series.
    """
    candidates_list = []
    fact_root = facts.get("facts", {}) if isinstance(facts, dict) else {}
    for idx, (taxonomy, tag) in enumerate(rank.REVENUE_TAGS):
        units = (fact_root.get(taxonomy) or {}).get(tag, {}).get("units", {})
        if not isinstance(units, dict):
            continue
        for unit, rows in units.items():
            if not isinstance(rows, list) or not isinstance(unit, str) or not revenue_trend.CURRENCY.fullmatch(unit):
                continue
            series = {}
            six_month = {}
            nine_month = {}
            annual = []
            conflicted_ends = set()
            for row in rank._latest_facts(rows, duration=True, conflicted_ends=conflicted_ends):
                try:
                    end, start = row["end"], row["start"]
                    if not (rank._canonical_day(end) and rank._canonical_day(start)):
                        continue
                    days = (date.fromisoformat(end) - date.fromisoformat(start)).days
                except (KeyError, TypeError, ValueError):
                    continue
                if row.get("val") is None:
                    continue
                if 80 <= days <= 100:
                    previous = series.get(end)
                    if previous is None or rank._fact_revision_key(row) > rank._fact_revision_key(previous):
                        series[end] = {**row, "unit": unit}
                elif 170 <= days <= 195:
                    six_month[(start, end)] = row
                elif 260 <= days <= 285:
                    nine_month[(start, end)] = row
                elif 350 <= days <= 380:
                    annual.append(row)
            q4_candidates = {}
            for year in sorted(annual, key=rank._fact_revision_key):
                cands = [
                    row for row in nine_month.values()
                    if row["start"] == year["start"]
                    and 80 <= (date.fromisoformat(year["end"]) - date.fromisoformat(row["end"])).days <= 100
                ]
                ytd = max(cands, key=rank._fact_revision_key) if cands else None
                if (ytd and year["end"] not in conflicted_ends
                        and (year["end"] not in series or series[year["end"]].get("derived") == "annual_minus_9m")):
                    derived_val = year["val"] - ytd["val"]
                    if not rank._valid_filed_fact({**year, "val": derived_val}):
                        continue
                    q4_candidates[year["end"]] = {
                        **year,
                        "val": derived_val,
                        "unit": unit,
                        "derived": "annual_minus_9m",
                        "start": (date.fromisoformat(ytd["end"]) + timedelta(days=1)).isoformat(),
                        "filed": max(year["filed"], ytd["filed"]),
                        "operands": [rank._fact_operand(year, unit), rank._fact_operand(ytd, unit)],
                    }
            rejections = []
            _guard_derived(q4_candidates, series, unit, rejections)
            q1_candidates = {}
            for ytd6 in sorted(six_month.values(), key=rank._fact_revision_key):
                q2 = series.get(ytd6["end"])
                if not q2 or q2.get("derived"):
                    continue
                if not (80 <= (date.fromisoformat(q2["end"]) - date.fromisoformat(q2["start"])).days <= 100):
                    continue
                q1_end_dt = date.fromisoformat(q2["start"]) - timedelta(days=1)
                q1_start_dt = date.fromisoformat(ytd6["start"])
                if not (80 <= (q1_end_dt - q1_start_dt).days <= 100):
                    continue
                q1_end = q1_end_dt.isoformat()
                if q1_end not in conflicted_ends and (q1_end not in series or series[q1_end].get("derived") == "6m_minus_q2"):
                    derived_val = ytd6["val"] - q2["val"]
                    q1_filed = max(ytd6["filed"], q2["filed"])
                    q1_row = {**ytd6, "start": ytd6["start"], "end": q1_end, "filed": q1_filed, "val": derived_val}
                    if not rank._valid_filed_fact(q1_row):
                        continue
                    q1_candidates[q1_end] = {
                        **q1_row,
                        "unit": unit,
                        "derived": "6m_minus_q2",
                        "operands": [rank._fact_operand(ytd6, unit), rank._fact_operand(q2, unit)],
                    }
            _guard_derived(q1_candidates, series, unit, rejections)
            if not series and not rejections:
                continue
            label = f"{taxonomy}:{tag}"
            latest = max(series) if series else ""
            top_end = max([*series.keys(), *(r["end"] for r in rejections)])
            has_newer_rej = any(r["end"] > latest for r in rejections) if series else True
            contig4 = bool(series) and not has_newer_rej and bool(
                revenue_trend.quarters_of({e: r["val"] for e, r in series.items() if r.get("unit") == unit}, latest)
            )
            ttm_val = sum(series[e]["val"] for e in sorted(series)[-4:]) if series else 0.0
            candidates_list.append((label, unit, series, rejections, contig4, latest, top_end, ttm_val, idx))
    if not candidates_list:
        return None, None, {}, []
    newest_top = max(c[6] for c in candidates_list)
    floor_top = (date.fromisoformat(newest_top) - timedelta(days=100)).isoformat()
    def _pick_key(c):
        _label, unit, series, rejections, contig4, latest, top_end, ttm_val, idx = c
        return (
            top_end >= floor_top,
            len(series) >= 5,
            len(series) >= 4,
            contig4,
            unit == "USD",
            latest,
            ttm_val,
            len(series) + len(rejections),
            -idx,
        )
    best = max(candidates_list, key=_pick_key)
    return best[0], best[1], best[2], best[3]


def derive_quarterly_revenue(facts, source_sha256, *, report_day=None):
    """Derive quarterly revenue block + sealed `revenue_trend_basis` from pinned companyfacts (no new request)."""
    today = report_day or s.utcnow().date()
    tag, unit, series, rejections = _extract_quarter_series_guarded(facts)
    if not series:
        if rejections:
            latest_rej = max(rejections, key=lambda r: r["end"])
            return {"status": "UNAVAILABLE", "reason": latest_rej["reason"], "revenue_tag": tag,
                    "quarter_end": None, "revenue_unit": unit, "quarter_count": 0,
                    "q4_rejections": rejections, "revenue_trend_basis": None}
        reason = "NO_SERIES_IFRS" if _is_ifrs_or_fpi(facts) else "NO_SERIES_GAAP"
        return {"status": "UNAVAILABLE", "reason": reason, "revenue_tag": None,
                "quarter_end": None, "revenue_unit": None, "quarter_count": 0,
                "q4_rejections": [], "revenue_trend_basis": None}
    latest = max(series)
    latest_date = date.fromisoformat(latest)
    # Fail closed if the most recent period itself was a derived Q4 rejected by the Q4 guard.
    newer_rejections = [r for r in rejections if r["end"] > latest]
    if newer_rejections:
        rej = max(newer_rejections, key=lambda r: r["end"])
        return {"status": "UNAVAILABLE", "reason": rej["reason"], "revenue_tag": tag,
                "quarter_end": latest, "revenue_unit": unit, "quarter_count": len(series),
                "q4_rejections": rejections, "revenue_trend_basis": None}
    quarters = revenue_trend.quarters_of({end: row["val"] for end, row in series.items() if row.get("unit") == unit}, latest)
    if not quarters:
        window_rejections = [
            r for r in rejections
            if 0 <= (latest_date - date.fromisoformat(r["end"])).days <= 310
        ]
        if window_rejections:
            reason = max(window_rejections, key=lambda r: r["end"])["reason"]
        elif len(series) < revenue_trend.QUARTERS:
            reason = "NO_SERIES_IFRS" if _is_ifrs_or_fpi(facts) else "TOO_FEW_QUARTERS"
        else:
            reason = "GAP"
        return {"status": "UNAVAILABLE", "reason": reason, "revenue_tag": tag,
                "quarter_end": latest, "revenue_unit": unit, "quarter_count": len(series),
                "q4_rejections": rejections, "revenue_trend_basis": None}
    if any(not isinstance(q["revenue"], (int, float)) or not math.isfinite(q["revenue"]) or q["revenue"] <= 0 for q in quarters):
        return {"status": "UNAVAILABLE", "reason": "NON_POSITIVE_QUARTER", "revenue_tag": tag,
                "quarter_end": latest, "revenue_unit": unit, "quarter_count": len(series),
                "q4_rejections": rejections, "revenue_trend_basis": None}
    current = series[latest]
    year_ago = rank._near(series, latest, 364)
    yoy = (current["val"] / year_ago["val"] - 1) if (
        year_ago and year_ago.get("unit") == unit and year_ago["val"] and year_ago["val"] > 0
    ) else None
    previous = rank._near(series, latest, 91)
    previous_year_ago = rank._near(series, previous["end"], 364) if previous else None
    yoy_prev = (previous["val"] / previous_year_ago["val"] - 1) if (
        previous and previous_year_ago and previous.get("unit") == unit
        and previous_year_ago.get("unit") == unit
        and previous_year_ago["val"] and previous_year_ago["val"] > 0
    ) else None
    operands = [
        series[q["end"]].get("operands") or [rank._fact_operand(series[q["end"]], unit)]
        for q in quarters
    ]
    basis = {
        "quarter_end": latest,
        "yoy": float(yoy) if yoy is not None and math.isfinite(yoy) else None,
        "yoy_prev": float(yoy_prev) if yoy_prev is not None and math.isfinite(yoy_prev) else None,
        "revenue_quarters": quarters,
        "operands": operands,
        "source_sha256": source_sha256,
    }
    clean_basis = revenue_trend.validate_basis(basis, today)
    if clean_basis is None:
        return {"status": "UNAVAILABLE", "reason": "BASIS_VALIDATION_FAILED", "revenue_tag": tag,
                "quarter_end": latest, "revenue_unit": unit, "quarter_count": len(series),
                "q4_rejections": rejections, "revenue_trend_basis": None}
    age = (today - latest_date).days
    if age < 0 or age > revenue_trend.MAX_ANCHOR_DAYS:
        return {"status": "UNAVAILABLE", "reason": "STALE_ANCHOR", "revenue_tag": tag,
                "quarter_end": latest, "revenue_unit": unit, "quarter_count": len(series),
                "q4_rejections": rejections, "revenue_trend_basis": None}
    return {
        "status": "OK",
        "reason": None,
        "revenue_tag": tag,
        "quarter_end": latest,
        "revenue_unit": unit,
        "quarter_count": len(series),
        "q4_rejections": rejections,
        "revenue_trend_basis": clean_basis,
    }


def summarize_quarterly_coverage(layer_symbols, sec_selected_tickers, quarterly_by_ticker):
    """Coverage n/N across SEC-identified and full layer capturers, with a named reason per missing issuer."""
    all_symbols = sorted(set(layer_symbols))
    sec_set = set(sec_selected_tickers)
    covered = []
    missing_reasons = {}
    for ticker in all_symbols:
        if ticker not in sec_set:
            missing_reasons[ticker] = "NO_SEC_IDENTITY"
            continue
        block = quarterly_by_ticker.get(ticker)
        if isinstance(block, dict) and block.get("status") == "OK" and block.get("revenue_trend_basis") is not None:
            covered.append(ticker)
        else:
            missing_reasons[ticker] = (block.get("reason") if isinstance(block, dict) and block.get("reason") else "NO_COMPANYFACTS")
    sec_missing = {t: r for t, r in missing_reasons.items() if t in sec_set}
    reason_counts = {}
    for reason in missing_reasons.values():
        reason_counts[reason] = reason_counts.get(reason, 0) + 1
    sec_n = len(sec_set)
    tot_n = len(all_symbols)
    cov_n = len(covered)
    return {
        "covered": cov_n,
        "sec_identified": sec_n,
        "total": tot_n,
        "ratio": f"{cov_n}/{sec_n}",
        "total_ratio": f"{cov_n}/{tot_n}",
        "missing_reasons": missing_reasons,
        "sec_missing_reasons": sec_missing,
        "reason_counts": dict(sorted(reason_counts.items())),
    }

def no_approved_serenity():
    # An empty explicit archive is NOT an X mirror and is never presented as
    # a fresh author post. It allows the unmodified original parser to run its
    # original absence/mirror gate without inventing a stance.
    now=datetime.now(timezone.utc).replace(microsecond=0)
    empty={"posts":[],"source_url":"NO_ALLOWED_SERENITY_SOURCE",
           "repository":"UNAVAILABLE_NOT_FETCHED",
           "retrieved_at":None,"sha256":None}
    mapping=s.load_json(CANDIDATE/"config/serenity-ticker-map-v1.json")
    sec_set=set(s.load_json(s.RUN/"identity.json")["selected"][i]["ticker"]
                for i in range(len(s.load_json(s.RUN/"identity.json")["selected"])))
    document=serenity.build_signals(empty,mapping,sec_set,now)
    if document.get("signals") or document["source"]["mirror_status"]!="UNKNOWN":
        raise s.SourceFailure("SERENITY_ABSENCE_MISREPRESENTED")
    document["B33_source_disposition"]="NO_APPROVED_SOCIAL_SOURCE_ZERO_LEAD"
    s.store_json(SERENITY_OUT,document)
    s.store_json(s.RUN/"serenity_original.json",document)
    return {"source_status":"NO_APPROVED_SOCIAL_SOURCE",
            "original_serenity_build_signals_executed":True,
            "signal_count":0,"mirror_status":document["source"]["mirror_status"]}

def step_serenity_signals():
    ensure_original_modules()
    identity=s.load_json(s.RUN/"identity.json")
    layer_members={c["symbol"] for layer in original_layers() for c in layer["capturers"]}
    qualified=[]
    quarterly_by_ticker={}
    sec_only_quarterly={}
    fetched={"PUBLIC_GET":0,"VERIFIED_CACHE":0}
    for member in identity["selected"]:
        cik,ticker=member["cik"],member["ticker"]
        url=f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
        facts,meta=s.from_sec_json(url,ttl_hours=.75,allow_404=True)
        if facts is None:
            quarterly_by_ticker[ticker]={"status":"UNAVAILABLE","reason":"NO_COMPANYFACTS","revenue_tag":None,
                "quarter_end":None,"revenue_unit":None,"quarter_count":0,"q4_rejections":[],"revenue_trend_basis":None}
            continue
        if not isinstance(facts,dict) or int(facts.get("cik",-1))!=cik:
            raise s.SourceFailure("SEC_FACTS_CIK_MISMATCH")
        quarterly=derive_quarterly_revenue(facts,meta["sha256"])
        quarterly_by_ticker[ticker]=quarterly
        gathered=annual_variants(facts)
        if not gathered:
            sec_only_quarterly[ticker]=quarterly
            continue
        qualified.append({"cik":cik,"ticker":ticker,"exchange":member["exchange"],
           "source_sha256":meta["sha256"],"source_acquired_at":meta["retrieved_at"],
           "revenue_variants":gathered,"quarterly":quarterly})
        fetched[meta["fetch_mode"]]=fetched.get(meta["fetch_mode"],0)+1
    if len(qualified)<20:raise s.SourceFailure("SEC_ANNUAL_CANDIDATES_BELOW_20")
    coverage=summarize_quarterly_coverage(layer_members,[m["ticker"] for m in identity["selected"]],quarterly_by_ticker)
    s.store_json(s.RUN/"fundamentals.json",{"schema":"B33_SEC_ANNUAL_UNBOUND_V1",
       "generated_at":s.iso(),"real_SEC_candidates":len(qualified),
       "fetch_modes":fetched,"quarterly_coverage":coverage,
       "sec_only_quarterly":sec_only_quarterly,"items":qualified})
    state=no_approved_serenity()
    return {"status":"OK","reason":"ORIGINAL_SERENITY_EXECUTED_ABSENT_POST_SOURCE",
            "count":len(qualified),"quarterly_coverage":coverage["ratio"],
            "source_status":state["source_status"],
            "original_serenity_build_executed":True,"rights":"SEC_FACTS_ONLY_NO_SOCIAL_LEADS"}

def submissions_rows(part):
    if not isinstance(part,dict):
        raise s.SourceFailure("SEC_SUBMISSIONS_SHAPE_INVALID")
    keys=("accessionNumber","form","filingDate","reportDate")
    if not all(isinstance(part.get(k),list) for k in keys):
        raise s.SourceFailure("SEC_SUBMISSIONS_COLUMNS_INVALID")
    if len({len(part[k]) for k in keys})!=1:
        raise s.SourceFailure("SEC_SUBMISSIONS_COLUMN_LENGTH_MISMATCH")
    output=[]
    for acc,form,filed,period in zip(*(part[k] for k in keys)):
        if not isinstance(acc,str) or not isinstance(form,str) or not isinstance(filed,str) or not isinstance(period,str):
            raise s.SourceFailure("SEC_SUBMISSIONS_VALUE_INVALID")
        if form in ANNUAL_FORMS:
            output.append({"accession":acc,"form":form,"filed":filed,"reportDate":period})
    return output

def history_descriptors(doc,cik):
    out=[]
    for desc in doc.get("filings",{}).get("files",[]):
        if not isinstance(desc,dict):raise s.SourceFailure("SEC_HISTORY_DESCRIPTOR_INVALID")
        name=desc.get("name")
        start=s.parse_date(desc.get("filingFrom"))
        end=s.parse_date(desc.get("filingTo"))
        if not isinstance(name,str) or not HISTORY_NAME.fullmatch(name) or not name.startswith(f"CIK{cik:010d}-"):
            raise s.SourceFailure("SEC_HISTORY_CIK_INVALID")
        if start is None or end is None or start>end:
            raise s.SourceFailure("SEC_HISTORY_DATE_INVALID")
        out.append({"name":name,"filingFrom":start.isoformat(),"filingTo":end.isoformat()})
    return out

def step_industry_rotation():
    fundamental=s.load_json(s.RUN/"fundamentals.json")
    items=[]
    for item in fundamental["items"]:
        cik=item["cik"]
        url=f"https://data.sec.gov/submissions/CIK{cik:010d}.json"
        doc,meta=s.from_sec_json(url,ttl_hours=.75)
        if not isinstance(doc,dict) or int(doc.get("cik",-1))!=cik:
            raise s.SourceFailure("SEC_SUBMISSIONS_CIK_MISMATCH")
        forms=submissions_rows(doc.get("filings",{}).get("recent"))
        history=history_descriptors(doc,cik)
        items.append({"cik":cik,"ticker":item["ticker"],
          "source_sha256":meta["sha256"],"retrieved_at":meta["retrieved_at"],
          "sic_description":str(doc.get("sicDescription") or "UNKNOWN")[:120],
          "recent":forms,"history":history})
    if len(items)<20:raise s.SourceFailure("SEC_SUBMISSIONS_REQUIRED_COVERAGE_LOW")
    s.store_json(s.RUN/"filings.json",{"schema":"B33_SEC_SUBMISSIONS_FULL_RECENT_V1",
         "retrieved_at":s.iso(),"items":items})
    return {"status":"OK","reason":"SEC_FULL_SUBMISSIONS_FOR_ANNUAL_CANDIDATES",
            "count":len(items),"rights":"ALLOWED_SEC_EDGAR"}

def exact_accession_match(fact,record):
    """No latest-8K substitution, CIK binding occurs at parent response URL+identity."""
    start=s.parse_date(fact.get("period_start"))
    end=s.parse_date(fact.get("period_end"))
    if start is None or end is None:
        return False
    return (
      record.get("accession")==fact.get("accession")
      and record.get("form")==fact.get("form")
      and record.get("form") in ANNUAL_FORMS
      and record.get("filed")==fact.get("filed")
      and record.get("reportDate")==fact.get("period_end")
      and ACCESSION.fullmatch(str(fact.get("accession",""))) is not None
      and 330<=(end-start).days<=385
    )

def load_historical(cik,descriptor,checked_cache):
    name=descriptor["name"]
    key=(cik,name)
    if key in checked_cache:return checked_cache[key]
    url=f"https://data.sec.gov/submissions/{name}"
    page,meta=s.from_sec_json(url,ttl_hours=.75)
    if not isinstance(page,dict):
        raise s.SourceFailure("SEC_HISTORY_PAGE_INVALID")
    rows=submissions_rows(page)
    checked_cache[key]=(rows,meta)
    return checked_cache[key]

def bind_fact_to_submissions(fact,issuer,history_cache):
    """One fact accession/10-K form/filing date/period must match same-CIK SEC history."""
    if issuer.get("cik")!=fact.get("cik"):
        return False,"CROSS_CIK_REFUSED"
    all_recent=issuer.get("recent",[])
    matches=[r for r in all_recent if r.get("accession")==fact.get("accession")]
    if matches:
        return (len(matches)==1 and exact_accession_match(fact,matches[0])),"FULL_RECENT"
    filed=s.parse_date(fact.get("filed"))
    if filed is None:return False,"INVALID_FACT_FILED"
    relevant=[h for h in issuer.get("history",[]) if h["filingFrom"]<=filed.isoformat()<=h["filingTo"]]
    for descriptor in relevant:
        rows,meta=load_historical(issuer["cik"],descriptor,history_cache)
        matches=[row for row in rows if row.get("accession")==fact.get("accession")]
        if matches:
            return (len(matches)==1 and exact_accession_match(fact,matches[0])),"SEC_HISTORY_PAGE"
    return False,"NO_MATCHING_10K_ACCESSION"

def strict_net_margin(companyfacts,latest):
    gaap=companyfacts.get("facts",{}).get("us-gaap",{})
    net=gaap.get("NetIncomeLoss",{}).get("units",{}).get("USD",[])
    if not isinstance(net,list):return None
    found=[]
    for item in net:
        if not isinstance(item,dict):continue
        if (item.get("accn")==latest["accession"] and item.get("form")==latest["form"]
            and item.get("filed")==latest["filed"] and item.get("start")==latest["period_start"]
            and item.get("end")==latest["period_end"] and isinstance(item.get("val"),(int,float))
            and math.isfinite(item["val"])):
            found.append(float(item["val"]))
    if len(found)!=1 or latest["revenue"]<=0:
        return None
    return found[0]/latest["revenue"]

def choose_bound_pair(annual_groups,issuer,history_cache):
    verified=[]
    matched_by_source={"FULL_RECENT":0,"SEC_HISTORY_PAGE":0}
    for concept,variants in annual_groups.items():
        for row in variants:
            f={**row,"cik":issuer["cik"]}
            valid,how=bind_fact_to_submissions(f,issuer,history_cache)
            if valid:
                verified.append(f)
                matched_by_source[how]+=1
    if not verified:return None,matched_by_source
    best=None
    for concept in REVENUE:
        scoped=[x for x in verified if x["concept"]==concept]
        scoped.sort(key=lambda x:(x["period_end"],x["filed"],x["form"]=="10-K/A"),reverse=True)
        found=None
        for latest in scoped:
            if found is not None:break
            if (s.utcnow().date()-s.parse_date(latest["filed"])).days>540:continue
            # A restated financial period from 10-K/A may replace the earlier filed
            # version only when its OWN accession is proved to represent that exact period.
            for prior in scoped:
                delta=(s.parse_date(latest["period_end"])-s.parse_date(prior["period_end"])).days
                if 340<=delta<=390 and prior["filed"]<=latest["filed"]:
                    found=(latest,prior)
                    break
        # v3.5.8 U12: the first revenue concept with a pair no longer wins by list order alone: the pair whose current period ends LAST wins (APLD: the FY2026 annual sits under
        # Revenues, the older FY2025 pair under RevenueFromContractWithCustomerExcludingAssessedTax); a tie keeps the earlier concept, so every other name is unchanged
        if found is not None and (best is None or found[0]["period_end"]>best[0]["period_end"]):
            best=found
    # v3.5.8 U12 (Neon R1 F6): a 10-K binds only its own current-year row (the comparative year of a filing fails exact_accession_match: its period end is not the report date), so a concept
    # whose newest annual lives in ONE filing never has two bound periods. Then the newest bound 10-K is paired with the bound 10-K of the previous year, across the revenue concepts
    # (same concept first). The two revenues come from two filings, as every pair of a name with a single concept does.
    pool=sorted(verified,key=lambda x:(x["period_end"],x["filed"],x["form"]=="10-K/A"),reverse=True)
    for latest in pool:
        if best is not None and latest["period_end"]<=best[0]["period_end"]:break
        if (s.utcnow().date()-s.parse_date(latest["filed"])).days>540:continue
        priors=[p for p in pool if 340<=(s.parse_date(latest["period_end"])-s.parse_date(p["period_end"])).days<=390 and p["filed"]<=latest["filed"]]
        if priors:
            best=(latest,sorted(priors,key=lambda p:p["concept"]!=latest["concept"])[0])
            break
    return best,matched_by_source

def step_company_reports():
    fundamentals=s.load_json(s.RUN/"fundamentals.json")
    filings=s.load_json(s.RUN/"filings.json")
    fby={x["ticker"]:x for x in filings["items"]}
    chosen=[]
    history_cache={}
    rejected=0
    history_hits=0
    for source in fundamentals["items"]:
        issuer=fby.get(source["ticker"])
        if issuer is None or issuer["cik"]!=source["cik"]:
            rejected+=1
            continue
        pair,methods=choose_bound_pair(source["revenue_variants"],issuer,history_cache)
        history_hits+=methods["SEC_HISTORY_PAGE"]
        if pair is None:
            rejected+=1
            continue
        current,prior=pair
        url=f"https://data.sec.gov/api/xbrl/companyfacts/CIK{source['cik']:010d}.json"
        companyfacts,meta=s.from_sec_json(url,ttl_hours=.75)
        if (int(companyfacts.get("cik",-1))!=source["cik"] or meta["sha256"]!=source["source_sha256"]):
            raise s.SourceFailure("SEC_COMPANYFACTS_CHANGED_MID_RUN")
        margin=strict_net_margin(companyfacts,current)
        score,factors,excluded,growth=s.financial_factors(current["revenue"],prior["revenue"],margin)
        qblock=source.get("quarterly") if isinstance(source.get("quarterly"),dict) else None
        qbasis=qblock.get("revenue_trend_basis") if qblock and qblock.get("status")=="OK" else None
        eligible={"ticker":source["ticker"],"cik":source["cik"],
          "exchange":source["exchange"],"revenue_concept":current["concept"],
          "revenue_usd":current["revenue"],"prior_revenue_usd":prior["revenue"],
          "revenue_yoy":round(growth,8),"revenue_yoy_prev":None,
          "net_income_margin":round(margin,8) if margin is not None else None,
          "period_start":current["period_start"],"period_end":current["period_end"],
          "prior_period_start":prior["period_start"],"prior_period_end":prior["period_end"],
          "filed":current["filed"],"prior_filed":prior["filed"],
          "accession":current["accession"],"prior_accession":prior["accession"],
          "form":current["form"],"prior_form":prior["form"],
          "submissions_sha256":issuer["source_sha256"],
          "source_sha256":source["source_sha256"],
          "source_acquired_at":source["source_acquired_at"],
          "accession_crosschecked":True,"both_revenue_operands_sec_bound":True,
          "score":score,"factor_scores":factors,"excluded_factors":excluded,
          "scoring_version":"B33_ANNUAL_ACC_BOUND_ORIGINAL_LAYER_SCORE_NEXT",
          **({"revenue_trend_basis":qbasis} if qbasis is not None else {}),
          **({"quarterly_reason":qblock.get("reason")} if qblock and qblock.get("reason") else {})}
        chosen.append(eligible)
    if len(chosen)<20:
        raise s.SourceFailure("B33_STRICT_ANNUAL_ACC_QUALIFIED_BELOW_20")
    s.store_json(s.RUN/"eligible.json",{"schema":"B33_EXACT_2YEAR_SUBMISSIONS_BIND_V1",
      "retrieved_at":s.iso(),"verified_count":len(chosen),
      "rejected_unbound_count":rejected,
      "verified_history_page_facts":history_hits,
      "SEC_submissions_history_pages_checked":len(history_cache),
      **({"quarterly_coverage":fundamentals["quarterly_coverage"]} if "quarterly_coverage" in fundamentals else {}),
      "items":chosen})
    return {"status":"OK","reason":"TWO_ANNUAL_FACTS_EXACT_SEC_ACCESSION_BOUND",
       "count":len(chosen),"history_hits":history_hits,"history_pages":len(history_cache),
       "rights":"SEC_XBRL_AND_SUBMISSIONS_VERIFIED"}


def safe_13f_source_fetch(url,requested):
    """Only the original fund's SEC submissions and archive sources; no redirects/bypass."""
    from urllib.parse import urlsplit
    u=urlsplit(url)
    if u.scheme!="https" or u.username or u.password or u.port not in (None,443) or u.query or u.fragment:
        raise s.SourceFailure("SEC_13F_SOURCE_PATH_REFUSED")
    archives = u.hostname=="www.sec.gov" and u.path.startswith(
      f"/Archives/edgar/data/{int(leopold.CIK)}/")
    submissions = u.hostname=="data.sec.gov" and (
      u.path==f"/submissions/CIK{leopold.CIK}.json" or
      (u.path.startswith(f"/submissions/CIK{leopold.CIK}-submissions-")
       and u.path.endswith(".json")))
    if not archives and not submissions:
        raise s.SourceFailure("SEC_13F_SOURCE_PATH_REFUSED")
    raw,meta=s.source_get(url,ttl_hours=.75)
    requested.append({"sha256":meta["sha256"],"kind":"SEC_13F_ARCHIVE" if archives else "SEC_13F_SUBMISSIONS",
                      "acquired_at":meta["retrieved_at"]})
    return raw

def step_leopold_13f():
    ensure_original_modules()
    all_sec,_=raw_sec_mapping()
    index={}
    for row in all_sec.values():
        norm=leopold.normalize(row["name"])
        if norm and norm not in index:index[norm]=row["ticker"]
    requested=[]
    now=datetime.now(timezone.utc).replace(microsecond=0)
    doc=leopold.build(lambda url:safe_13f_source_fetch(url,requested),index,now)
    latest=doc.get("filing") or {}
    if (doc.get("schema_version")!=2 or not isinstance(doc.get("positions"),list) or
        not doc["positions"] or not isinstance(doc.get("long_book_usd"),(int,float)) or doc["long_book_usd"]<=0 or
        not latest.get("accession") or not latest.get("period") or not latest.get("filed") or
        (latest.get("reconciliation") or {}).get("status")!="RECON_OK" or
        not doc.get("prior_filing") or
        not any(x.get("kind")=="SEC_13F_ARCHIVE" for x in requested)):
        raise s.SourceFailure("ORIGINAL_13F_REQUIRED_HOLDINGS_UNVERIFIED")
    if (now.date()-s.parse_date(latest["period"])).days>leopold.STALE_13F_DAYS:
        raise s.SourceFailure("ORIGINAL_13F_LATEST_QUARTER_STALE")
    # Preserve the original PARTIAL flags; original ranker refuses to score
    # any 13F lead if refresh_status=PARTIAL (including ancillary owner issues).
    s.store_json(LEOPOLD_OUT,doc)
    s.store_json(s.RUN/"leopold_original.json",doc)
    evidence={"schema":"B33_ORIGINAL_13F_PROOF_V1",
       "original_build_called":True,"positions_verified":len(doc["positions"]),
       "mapped_issuer_count":sum(bool(x.get("ticker")) for x in doc["positions"]),
       "raw_sec_source_count":len(requested),"source_evidence":requested,
       "original_refresh_status":doc.get("refresh_status"),
       "original_source_issue_types":sorted(set(str(x.get("status")) for x in doc.get("source_issues",[]))),
       "original_reconciliation":latest["reconciliation"]["status"],
       "original_ranker_uses_leads":doc.get("refresh_status")!="PARTIAL",
       "prior_13f_evidence":True,
       "latest_period_days_old":(now.date()-s.parse_date(latest["period"])).days}
    s.store_json(s.RUN/"leopold-original-proof.json",evidence)
    return {"status":"OK","reason":"REAL_ORIGINAL_SEC_13F_TABLES_VERIFIED",
        "count":len(doc["positions"]),"source_status":doc.get("refresh_status"),
        "source_issue_count":len(doc.get("source_issues",[])),
        "ranker_uses_13f_leads":evidence["original_ranker_uses_leads"],
        "original_module":True,"rights":"SEC_13F_HR_PUBLIC_FILINGS"}

def step_public_events():
    eligible=s.load_json(s.RUN/"eligible.json")
    filings=s.load_json(s.RUN/"filings.json")
    by={x["ticker"]:x for x in filings["items"]}
    valid=0
    for row in eligible["items"]:
        parent=by.get(row["ticker"])
        if parent is None or parent["cik"]!=row["cik"]:
            continue
        if not row.get("accession_crosschecked") or not row.get("both_revenue_operands_sec_bound"):
            continue
        valid+=1
    if valid<20:raise s.SourceFailure("SEC_DATED_FILINGS_BELOW_20")
    return {"status":"OK","reason":"SEC_PUBLIC_FILING_METADATA_NO_WIRE",
      "count":valid,"rights":"ALLOWED_SEC_SUBMISSIONS_ONLY"}

def strict_ranked_fund(ticker,cik,eligible):
    row=eligible.get(ticker)
    if row is None or row["cik"]!=cik or not row["both_revenue_operands_sec_bound"]:
        return None
    # Acquisition adapter emits annual-only, accession-bound original input keys.
    # The original original capture_score and layer/currency/lead math remain unmodified.
    # Separate `revenue_trend_basis` (SPIKE-F13 option B) rides beside score fields without touching them.
    return {"source":"SEC_EDGAR_ACC_BOUND_10K","source_url":f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json",
       "form":row["form"],"filed":row["filed"],"accession":row["accession"],
       "revenue":row["revenue_usd"],"revenue_unit":"USD",
       "quarter_end":row["period_end"],"revenue_yoy":row["revenue_yoy"],
       "revenue_yoy_prev":row.get("revenue_yoy_prev"),
       "gross_margin_change":None,"rpo_yoy":None,"shares_yoy":None,
       "rpo":None,"evidence_sha256":row["source_sha256"],
       "both_annual_acc_bound":True,
       **({"revenue_trend_basis":row["revenue_trend_basis"]} if row.get("revenue_trend_basis") is not None else {})}

def allowed_market_stub(symbol,eligible):
    # No price, fake zero price, guessed market cap, temporal price return or
    # beta: a truthfully typed no-quote input for narrow original method branch.
    if symbol not in eligible:
        return {"name":None,"market":None,"fundamentals":None,"consensus":None}
    return {"name":None,"fundamentals":None,"consensus":None,
      "market":{"currency":"USD","price_state":"NO_QUOTE","no_quote_branch_v1":True,
         "source_rights":"SEC_ONLY_NO_APPROVED_PRICE","sec_accession_bound":True,
         "price":None,"ret_6m":None,"ret_1y":None,
         "cagr_2y":None,"cagr_listed":None,"market_cap":None,
         "quote_date":None,"return_reasons":{"cagr_2y":"NO_APPROVED_PRICE",
           "cagr_listed":"NO_APPROVED_PRICE"}}}

def rank_with_original_build(eligible):
    now=datetime.now(timezone.utc).replace(microsecond=0)
    by={r["ticker"]:r for r in eligible}
    # Keep original ranking inputs in the V342 own data namespace, not shared R75 cache.
    rank.SERENITY = SERENITY_OUT
    rank.LEOPOLD = LEOPOLD_OUT
    rank.OUTPUT = s.RUN / "original_bottleneck.json"
    # Only *exactly bound* real SEC issuers have allowed facts and NO_QUOTE
    # admission; ineligible layer members retain original unverified-missing branch.
    allowed_ciks={t:r["cik"] for t,r in by.items()}
    original_calls={}
    source_funcs={}
    original_names=("serenity_excluded","company_lead","capture_score",
                    "layer_fund_weight","direction_factor","long_term_gate")
    for name in original_names:source_funcs[name]=getattr(rank,name)
    def observe(name,fn):
        def instrument(*args,**kwargs):
            original_calls[name]=original_calls.get(name,0)+1
            return fn(*args,**kwargs)
        return instrument
    def fetch_real_facts(cik,fetch=None,max_age_hours=0,captured=None):
        row=next((r for r in by.values() if r["cik"]==cik),None)
        if row is None:raise s.SourceFailure("RANKER_UNBOUND_CIK_REFUSED")
        url=f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
        facts,meta=s.from_sec_json(url,ttl_hours=.75)
        if (not isinstance(facts,dict) or int(facts.get("cik",-1))!=cik
            or meta["sha256"]!=row["source_sha256"]):
            raise s.SourceFailure("RANKER_FACT_INPUT_NOT_EXACT")
        return facts
    # No event-feed document is minted or backdated: with no ALLOWED news
    # source, the frozen ranker uses its existing absent-optional-feed branch.
    with contextlib.ExitStack() as stack:
        for name,fn in source_funcs.items():
            stack.enter_context(patch.object(rank,name,observe(name,fn)))
        adapters={
          "cik_index":lambda captured=None:allowed_ciks,
          "companyfacts":fetch_real_facts,
          "sec_fundamentals":lambda ticker,cik,facts:strict_ranked_fund(ticker,cik,by),
          "yahoo_data":lambda symbol,lineage=None,as_of=None:allowed_market_stub(symbol,by),
          "taiwan_monthly_revenue":lambda *args,**kwargs:{},
          "cision_interim_revenue":lambda *args,**kwargs:{},
          "nasdaq_consensus":lambda *args,**kwargs:None,
          "usd_rate":lambda currency,cache:1.0 if currency=="USD" else None,
          "news_momentum":lambda *args,**kwargs:None,
        }
        for name,fn in adapters.items():stack.enter_context(patch.object(rank,name,fn))
        ranked=rank.build(None,now,with_news=False)
    return ranked,original_calls

def step_bottleneck_v3():
    ensure_original_modules()
    expected=s.load_json(s.RUN/"eligible.json")
    leopold_doc=s.load_json(s.RUN/"leopold_original.json")
    serenity_doc=s.load_json(s.RUN/"serenity_original.json")
    by={x["ticker"]:x for x in expected["items"]}
    ranked,calls=rank_with_original_build(expected["items"])
    top=ranked["top"]
    if len(top)<20:
        raise s.SourceFailure("ORIGINAL_LAYER_SCREEN_QUALIFIED_BELOW_20")
    for method in ("serenity_excluded","company_lead","capture_score",
                   "layer_fund_weight","long_term_gate"):
        if calls.get(method,0)<=0:
            raise s.SourceFailure("ORIGINAL_SCREEN_METHOD_NOT_CALLED")
    cap_by={}
    result=[]
    for i,original_row in enumerate(top[:20],1):
        ticker=original_row["symbol"]
        if ticker not in by:raise s.SourceFailure("UNBOUND_ORIGINAL_RANKER_TOP_ISSUER")
        cap_by[original_row["layer"]]=cap_by.get(original_row["layer"],0)+1
        if cap_by[original_row["layer"]]>rank.MAX_PER_LAYER and not active_pool.load(CANDIDATE):
            raise s.SourceFailure("ORIGINAL_PER_LAYER_CAP_VIOLATED")
        original_parts=original_row["score_parts"]
        if (original_parts.get("no_quote_method")!="B34_SEC_ONLY_EXPLICIT_NO_QUOTE_V1"
            or original_parts.get("confirmation") is not None or original_parts.get("size") is not None
            or original_row.get("long_term_return") is not None):
            raise s.SourceFailure("ORIGINAL_NO_QUOTE_BRANCH_NOT_APPLIED")
        row=dict(by[ticker])
        row.update({"rank":i,"score":original_row["score"],
          "scoring_version":"B33_ORIGINAL_BOTTLENECK_NO_QUOTE_NARROW_METHOD",
          "original_layer":original_row["layer"],
          "original_archetype":original_row["archetype"],
          "original_score_parts":original_parts,
          "original_lead_direction":original_row.get("direction_reason"),
          "last_price":None,"quote_date":None,"price_state":"NO_QUOTE",
          "no_quote_branch_v1":True,
          "no_quote_method_disclosure":"B34 SEC-only NO_QUOTE: missing price gate explicitly replaced; price confirmation and market-cap size omitted; NOT original price-present strategy.",
          "current_fact_is_market_quote":False,
          "price_disclosure":"No permitted quotes; price hard gate has a B33 explicit SEC-only exception; confirmation/size excluded.",
          "market_scope":"SEC_ORIGINAL_LAYER_LISTED_US_ONLY","swedish_market_state":"PAUSED",
          "swedish_disclosure":"No approved full Swedish venue prices or listings.",
          "serenity_source_state":"NO_ALLOWED_SOURCE",
          "leopold_source_state":leopold_doc.get("refresh_status"),
          "original_layer_screen_passed":True})
        result.append(row)
    if len({r["ticker"] for r in result})!=20:
        raise s.SourceFailure("B33_RANKING_DUPLICATE")
    source_doc={"schema":"B33_ORIGINAL_LAYER_SEC_CORE_TOP20_V1",
      "computed_at":s.iso(),"qualification":"LOCAL_SEC_SECURED_CANDIDATE_NOT_PRODUCTION_QUALIFIED",
      "published":False,"is_full_407_card_universe":False,
      "cohort_only":True,"price_status":"NO_QUOTE","swedish_status":"PAUSED",
      "guidance_status":"GUIDANCE_NOT_VERIFIED",
      "original_ranker_executed":True,
      "original_serenity_parser_executed":serenity_doc["B33_source_disposition"]=="NO_APPROVED_SOCIAL_SOURCE_ZERO_LEAD",
      "original_leopold_build_executed":len(leopold_doc.get("positions",[]))>0,
      "original_leopold_partial_disposition_preserved":leopold_doc.get("refresh_status")=="PARTIAL",
      "original_layer_count":len(ranked["industries"]),
      "original_screen_method_calls":calls,
      "original_pre_rank_scored_count":len(ranked["all_scores"]),
      "original_excluded_count":len(ranked["excluded"]),
      "original_layer_max_per_layer":rank.MAX_PER_LAYER,
      "ranking_order_sha256":sha(s.canon([r["ticker"] for r in result])),
      **({"quarterly_coverage":expected["quarterly_coverage"]} if "quarterly_coverage" in expected else {}),
      "ranks":result}
    s.store_json(s.RUN/"original_bottleneck.json",ranked)
    s.store_json(s.RUN/"original_method-calls.json",{
      "schema":"B33_ORIGINAL_LAYER_METHOD_CALLS_V1",
      "counts":calls,"actual_leopold_positions":len(leopold_doc["positions"]),
      "leopold_refresh_status":leopold_doc["refresh_status"],
      "serenity_source_status":"NO_ALLOWED_SOURCE",
      "industry_layers":len(ranked["industries"]),
      "original_scored":len(ranked["all_scores"]),
      "original_excluded":len(ranked["excluded"]),
      "original_top20":len(result),
      "max_per_layer_actual":max(cap_by.values()) if cap_by else None})
    s.store_json(s.RUN/"top20-sec-core.json",source_doc)
    return {"status":"OK","reason":"ORIGINAL_SERENITY_LEOPOLD_LAYER_SCREEN_NO_QUOTE",
      "count":20,"original_screen_methods":sum(calls.values()),
      "original_leopold_positions":len(leopold_doc["positions"]),
      "original_layer_count":len(ranked["industries"]),
      "rights":"SEC_EDGAR_ORIGINAL_LAYER_ONLY",
      "ranking_digest":source_doc["ranking_order_sha256"]}

def verify_b33():
    if s.verify_run()!=0:return 1
    top=s.load_json(s.RUN/"top20-sec-core.json")
    method=s.load_json(s.RUN/"original_method-calls.json")
    pos=s.load_json(s.RUN/"leopold-original-proof.json")
    if (len(top.get("ranks",[]))!=20 or not pos["original_build_called"]
        or pos["positions_verified"]<1 or pos["original_reconciliation"]!="RECON_OK"
        or method["original_top20"]!=20 or method["industry_layers"]<1
        or not top["original_serenity_parser_executed"] or not top["original_ranker_executed"]):
        raise s.SourceFailure("B33_ORIGINAL_METHODS_NOT_PROVED")
    for row in top["ranks"]:
        if not row.get("both_revenue_operands_sec_bound") or not row.get("accession_crosschecked"):
            raise s.SourceFailure("B33_UNBOUND_RANKED_FACT")
        if row["last_price"] is not None or row["quote_date"] is not None:
            raise s.SourceFailure("B33_PRICE_WAS_FABRICATED")
        if row.get("original_score_parts",{}).get("no_quote_method")!="B34_SEC_ONLY_EXPLICIT_NO_QUOTE_V1":
            raise s.SourceFailure("B33_NON_ORIGINAL_SCORE")
    print("B33_VERIFY OK original_serenity=1 original_leopold=1 original_ranker=1 accession_bound=20")
    return 0

s.HANDLERS.update({
  "identity_shards":step_identity_shards,
  "serenity_signals":step_serenity_signals,
  "industry_rotation":step_industry_rotation,
  "company_reports":step_company_reports,
  "leopold_13f":step_leopold_13f,
  "public_events":step_public_events,
  "bottleneck_v3":step_bottleneck_v3,
})
def main(argv=None):
    if os.environ.get("B33_NETWORK_GUARD_ACTIVE")!="1":
        print("B33_MODEL_NETWORK_GUARD_REQUIRED")
        return 1
    if argv==["verify"] or sys.argv[1:]==["verify"]:
        try:return verify_b33()
        except s.SourceFailure as error:
            print("B33_VERIFY FAILED "+error.reason)
            return 1
    return s.main(argv)

if __name__=="__main__":
    sys.exit(main())
