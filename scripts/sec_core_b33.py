#!/usr/bin/env python3
"""B33 SEC-core accession-bound repair."""
from __future__ import annotations

import contextlib, json, math, os, re, sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import active_pool, bottleneck_top20_v3 as rank, core_primitives as cp, leopold_positions as leopold
import revenue_trend, sec_core_b32 as s, serenity_signals as serenity

CANDIDATE = Path(__file__).resolve().parents[1]
HERE, ORIGINAL_STAGE, CACHE_NAMESPACE = CANDIDATE, CANDIDATE / "config" / "v342-original-dependency-pins.json", os.environ.get("B33_CACHE_NAMESPACE", "")
if CACHE_NAMESPACE:
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,32}", CACHE_NAMESPACE): raise RuntimeError("INVALID_OWN_SCRATCH_CACHE_NAMESPACE")
    s.CACHE = s.RUN / ("source-cache-" + CACHE_NAMESPACE)
LAYERS, SERENITY_OUT, LEOPOLD_OUT = CANDIDATE / "config/bottleneck-layers-v3.json", s.RUN / "serenity_signals_latest.json", s.RUN / "leopold_positions_latest.json"
ANNUAL_FORMS, FPI_FORMS = frozenset(("10-K", "10-K/A")), frozenset(("20-F", "20-F/A", "40-F", "40-F/A", "6-K", "6-K/A"))
Q4_GUARD_BOUNDS, ACCESSION, HISTORY_NAME, REVENUE = (0.5, 2.0), re.compile(r"^\d{10}-\d{2}-\d{6}$"), re.compile(r"^CIK\d{10}-submissions-\d+\.json$"), tuple(s.REVENUE_CONCEPTS)

def sha(data): return cp.sha256_hex(data)

def ensure_original_modules():
    stage = s.load_json(ORIGINAL_STAGE)
    for name in ("serenity_signals.py", "leopold_positions.py"):
        if sha((CANDIDATE / "scripts" / name).read_bytes()) != stage["pinned_hashes"][f"scripts/{name}"]:
            raise s.SourceFailure("ORIGINAL_SCREENING_SOURCE_MODIFIED")
    return True

def original_layers():
    import active_pool
    return active_pool.layers_doc(CANDIDATE, LAYERS)["layers"]

def raw_sec_mapping():
    data, meta = s.from_sec_json(s.SEC_MAPPING, ttl_hours=.75)
    if not isinstance(data, dict) or not isinstance(data.get("fields"), list) or not isinstance(data.get("data"), list) or not {"cik", "ticker", "exchange", "name"}.issubset(data["fields"]):
        raise s.SourceFailure("SEC_IDENTITY_SCHEMA_INVALID")
    fields, result = data["fields"], {}
    for vals in data["data"]:
        try:
            row = dict(zip(fields, vals))
            t, c, ex, nm = str(row["ticker"]).strip().upper(), int(row["cik"]), str(row["exchange"]).strip(), str(row["name"]).strip()
            if t and nm and ex and 0 < c < 10**10:
                if t in result and result[t]["cik"] != c: raise s.SourceFailure("SEC_TICKER_CONFLICT")
                result[t] = {"ticker": t, "cik": c, "exchange": ex, "name": nm}
        except (KeyError, ValueError, TypeError): continue
    if len(result) < 5000: raise s.SourceFailure("SEC_IDENTITY_COVERAGE_INSUFFICIENT")
    return result, meta

def step_identity_shards():
    all_sec, meta = raw_sec_mapping(); symdir, dir_meta = s.source_get(s.NASDAQ_DIRECTORY, ttl_hours=.75)
    nasdaq_rows, raw_cnt = s.parse_nasdaq_directory(symdir)
    layer_members = {c["symbol"] for l in original_layers() for c in l["capturers"]}
    selected = [all_sec[t] for t in layer_members if t in all_sec]
    if len(selected) < 20: raise s.SourceFailure("B33_ORIGINAL_LAYERS_SEC_COVERAGE_LOW")
    for it in selected: it["nasdaqtrader_identity_corroborated"] = it["exchange"].lower().startswith("nasdaq") and it["ticker"] in nasdaq_rows
    seed = os.environ.get("B33_COHORT_SEED", "B33-A")
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,32}", seed): raise s.SourceFailure("INVALID_SAMPLE_CONFIG")
    limit = s.env_int("B33_COHORT_LIMIT", len(selected), 20, 120)
    selected = sorted(selected, key=lambda r: sha((seed + ":" + r["ticker"]).encode("ascii")))[:min(limit, len(selected))]
    doc = {"schema": "B33_SEC_ORIGINAL_LAYER_IDENTITY_V1", "retrieved_at": s.iso(), "matched_original_layers": len(layer_members & set(all_sec)),
           "original_layer_candidates": len(layer_members), "sec_source_sha256": meta["sha256"], "nasdaqtrader_source_sha256": dir_meta["sha256"],
           "nasdaq_directory_record_count": raw_cnt, "limited_sample": len(selected) < len(layer_members & set(all_sec)),
           "cohort_seed": seed, "cohort_limit": limit, "selected": selected}
    s.store_json(s.RUN / "identity.json", doc)
    return {"status": "OK", "reason": "SEC_IDENTITIES_JOINED_TO_ORIGINAL_LAYERS", "count": len(selected),
            "rights": "ALLOWED_SEC_AND_NASDAQ_LISTED_IDENTITY", "source_digest": sha(s.canon(doc))}

def annual_variants(facts):
    gaap = facts.get("facts", {}).get("us-gaap", {})
    if not isinstance(gaap, dict): return {}
    grouped, today = {}, s.utcnow().date()
    for concept in REVENUE:
        rows = ((gaap.get(concept) or {}).get("units") or {}).get("USD", [])
        out = {}
        for f in rows if isinstance(rows, list) else []:
            if not isinstance(f, dict) or f.get("form") not in ANNUAL_FORMS: continue
            st, en, fl, acc, val = s.parse_date(f.get("start")), s.parse_date(f.get("end")), s.parse_date(f.get("filed")), f.get("accn"), f.get("val")
            if (not st or not en or not fl or en > today or fl > today or not 330 <= (en - st).days <= 385 or (today - en).days > 1750
                    or not isinstance(acc, str) or not ACCESSION.fullmatch(acc) or cp.pos_float(val) is None): continue
            row = {"accession": acc, "form": f["form"], "period_start": st.isoformat(), "period_end": en.isoformat(), "filed": fl.isoformat(), "revenue": float(val), "concept": concept}
            k = (acc, row["period_end"], row["period_start"], row["filed"])
            if k in out and out[k] != row: raise s.SourceFailure("SEC_REVENUE_FACT_CONFLICT")
            out[k] = row
        if out: grouped[concept] = sorted(out.values(), key=lambda v: (v["period_end"], v["filed"], v["accession"]), reverse=True)
    return grouped

def _is_ifrs_or_fpi(facts):
    fr = facts.get("facts", {}) if isinstance(facts, dict) else {}
    if isinstance(fr.get("ifrs-full"), dict) and fr["ifrs-full"]: return True
    forms = {r["form"] for tax, tag in rank.REVENUE_TAGS if isinstance(us := (fr.get(tax) or {}).get(tag, {}).get("units", {}), dict)
             for rows in us.values() for r in (rows if isinstance(rows, list) else []) if isinstance(r, dict) and isinstance(r.get("form"), str)}
    return bool(forms) and forms.issubset(FPI_FORMS)

def _neighbour_row(series, target_end, direction):
    td, best, dist = date.fromisoformat(target_end), None, None
    for end, row in series.items():
        if row.get("derived") == "annual_minus_9m": continue
        delta = (date.fromisoformat(end) - td).days * direction
        if revenue_trend.QUARTER_GAP_DAYS[0] <= delta <= revenue_trend.QUARTER_GAP_DAYS[1]:
            d = abs(delta - 91)
            if best is None or d < dist: best, dist = row, d
    return best

def _guard_derived(cands, series, unit, rejections):
    lo, hi = Q4_GUARD_BOUNDS
    for end, q_row in sorted(cands.items()):
        val = q_row["val"]
        pr, nr = _neighbour_row(series, end, -1), _neighbour_row(series, end, 1)
        pv, nv = pr["val"] if pr is not None else None, nr["val"] if nr is not None else None
        nbs = [v for v in (pv, nv) if v is not None and v > 0]
        reason = "Q4_GUARD_NEGATIVE" if val < 0 else "Q4_GUARD_NONPOSITIVE" if val == 0 else "Q4_GUARD_OUTLIER" if (nbs and all(not (lo * nb <= val <= hi * nb) for nb in nbs)) else None
        if reason is not None: rejections.append({"end": end, "val": float(val), "unit": unit, "reason": reason, "operands": q_row["operands"],
                                                   "prev_val": float(pv) if pv is not None else None, "next_val": float(nv) if nv is not None else None})
        else: series[end] = q_row

def _extract_quarter_series_guarded(facts):
    cands_list, froot = [], facts.get("facts", {}) if isinstance(facts, dict) else {}
    for idx, (tax, tag) in enumerate(rank.REVENUE_TAGS):
        units = (froot.get(tax) or {}).get(tag, {}).get("units", {})
        if not isinstance(units, dict): continue
        for unit, rows in units.items():
            if not isinstance(rows, list) or not isinstance(unit, str) or not revenue_trend.CURRENCY.fullmatch(unit): continue
            series, six_m, nine_m, annual, conflicted = cp.scan_unit_quarter_buckets(rows, unit)
            rejections: list = []
            _guard_derived(cp.derive_q4_candidates(series, annual, nine_m, conflicted, unit), series, unit, rejections)
            _guard_derived(cp.derive_q1_candidates(series, six_m, conflicted, unit), series, unit, rejections)
            if not series and not rejections: continue
            latest = max(series) if series else ""
            top_end = max([*series.keys(), *(r["end"] for r in rejections)])
            contig4 = bool(series) and not (any(r["end"] > latest for r in rejections)) and bool(revenue_trend.quarters_of({e: r["val"] for e, r in series.items() if r.get("unit") == unit}, latest))
            cands_list.append((f"{tax}:{tag}", unit, series, rejections, contig4, latest, top_end, cp.ttm_sum(series) or 0.0, idx))
    if not cands_list: return None, None, {}, []
    floor_top = (date.fromisoformat(max(c[6] for c in cands_list)) - timedelta(days=100)).isoformat()
    best = max(cands_list, key=lambda c: (c[6] >= floor_top, len(c[2]) >= 5, len(c[2]) >= 4, c[4], c[1] == "USD", c[5], c[7], len(c[2]) + len(c[3]), -c[8]))
    return best[0], best[1], best[2], best[3]

def derive_quarterly_revenue(facts, source_sha256, *, report_day=None):
    today = report_day or s.utcnow().date()
    tag, unit, series, rejections = _extract_quarter_series_guarded(facts)
    unavail = lambda rsn, qend=None, u=unit, cnt=len(series), rejs=rejections, rtag=tag: {"status": "UNAVAILABLE", "reason": rsn, "revenue_tag": rtag, "quarter_end": qend, "revenue_unit": u, "quarter_count": cnt, "q4_rejections": rejs, "revenue_trend_basis": None}
    if not series:
        return unavail(max(rejections, key=lambda r: r["end"])["reason"], None) if rejections else unavail("NO_SERIES_IFRS" if _is_ifrs_or_fpi(facts) else "NO_SERIES_GAAP", None, None, 0, [], None)
    latest = max(series); ldate = date.fromisoformat(latest)
    if newer := [r for r in rejections if r["end"] > latest]: return unavail(max(newer, key=lambda r: r["end"])["reason"], latest)
    quarters = revenue_trend.quarters_of({e: r["val"] for e, r in series.items() if r.get("unit") == unit}, latest)
    if not quarters:
        wrej = [r for r in rejections if 0 <= (ldate - date.fromisoformat(r["end"])).days <= 310]
        return unavail(max(wrej, key=lambda r: r["end"])["reason"] if wrej else ("NO_SERIES_IFRS" if _is_ifrs_or_fpi(facts) else "TOO_FEW_QUARTERS") if len(series) < revenue_trend.QUARTERS else "GAP", latest)
    if any(not cp.pos_float(q["revenue"]) for q in quarters): return unavail("NON_POSITIVE_QUARTER", latest)
    cur, yago = series[latest], rank._near(series, latest, 364)
    yoy = cur["val"] / yago["val"] - 1 if yago and yago.get("unit") == unit and yago["val"] else None
    prev = rank._near(series, latest, 91); pyago = rank._near(series, prev["end"], 364) if prev else None
    yoy_prev = prev["val"] / pyago["val"] - 1 if prev and pyago and prev.get("unit") == unit and pyago.get("unit") == unit and pyago["val"] else None
    basis = {"quarter_end": latest, "yoy": float(yoy) if cp.finite_float(yoy) is not None else None, "yoy_prev": float(yoy_prev) if cp.finite_float(yoy_prev) is not None else None,
             "revenue_quarters": quarters, "operands": [series[q["end"]].get("operands") or [rank._fact_operand(series[q["end"]], unit)] for q in quarters], "source_sha256": source_sha256}
    if (clean := revenue_trend.validate_basis(basis, today)) is None: return unavail("BASIS_VALIDATION_FAILED", latest)
    if not 0 <= (today - ldate).days <= revenue_trend.MAX_ANCHOR_DAYS: return unavail("STALE_ANCHOR", latest)
    return {"status": "OK", "reason": None, "revenue_tag": tag, "quarter_end": latest, "revenue_unit": unit, "quarter_count": len(series), "q4_rejections": rejections, "revenue_trend_basis": clean}

def summarize_quarterly_coverage(layer_symbols, sec_selected_tickers, quarterly_by_ticker):
    all_syms, sec_set, cov, miss, counts = sorted(set(layer_symbols)), set(sec_selected_tickers), [], {}, {}
    for t in all_syms:
        if t not in sec_set: miss[t] = "NO_SEC_IDENTITY"
        elif isinstance(b := quarterly_by_ticker.get(t), dict) and b.get("status") == "OK" and b.get("revenue_trend_basis") is not None: cov.append(t)
        else: miss[t] = b.get("reason") if isinstance(b, dict) and b.get("reason") else "NO_COMPANYFACTS"
    for r in miss.values(): counts[r] = counts.get(r, 0) + 1
    cn, sn, tn = len(cov), len(sec_set), len(all_syms)
    return {"covered": cn, "sec_identified": sn, "total": tn, "ratio": f"{cn}/{sn}", "total_ratio": f"{cn}/{tn}",
            "missing_reasons": miss, "sec_missing_reasons": {t: r for t, r in miss.items() if t in sec_set}, "reason_counts": dict(sorted(counts.items()))}

def no_approved_serenity():
    now = cp.utc_now(floor_sec=True)
    doc = serenity.build_signals({"posts": [], "source_url": "NO_ALLOWED_SERENITY_SOURCE", "repository": "UNAVAILABLE_NOT_FETCHED", "retrieved_at": None, "sha256": None},
                                 s.load_json(CANDIDATE / "config/serenity-ticker-map-v1.json"), {r["ticker"] for r in s.load_json(s.RUN / "identity.json")["selected"]}, now)
    if doc.get("signals") or doc["source"]["mirror_status"] != "UNKNOWN": raise s.SourceFailure("SERENITY_ABSENCE_MISREPRESENTED")
    doc["B33_source_disposition"] = "NO_APPROVED_SOCIAL_SOURCE_ZERO_LEAD"
    s.store_json(SERENITY_OUT, doc); s.store_json(s.RUN / "serenity_original.json", doc)
    return {"source_status": "NO_APPROVED_SOCIAL_SOURCE", "original_serenity_build_signals_executed": True, "signal_count": 0, "mirror_status": doc["source"]["mirror_status"]}

def step_serenity_signals():
    ensure_original_modules(); ident = s.load_json(s.RUN / "identity.json"); lmembers = {c["symbol"] for l in original_layers() for c in l["capturers"]}
    qualified, qbt, sec_only, fetched = [], {}, {}, {"PUBLIC_GET": 0, "VERIFIED_CACHE": 0}
    for m in ident["selected"]:
        cik, t = m["cik"], m["ticker"]; facts, meta = s.from_sec_json(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json", ttl_hours=.75, allow_404=True)
        if facts is None: qbt[t] = {"status": "UNAVAILABLE", "reason": "NO_COMPANYFACTS", "revenue_tag": None, "quarter_end": None, "revenue_unit": None, "quarter_count": 0, "q4_rejections": [], "revenue_trend_basis": None}; continue
        if not isinstance(facts, dict) or int(facts.get("cik", -1)) != cik: raise s.SourceFailure("SEC_FACTS_CIK_MISMATCH")
        qbt[t] = q = derive_quarterly_revenue(facts, meta["sha256"])
        if not (gathered := annual_variants(facts)): sec_only[t] = q; continue
        qualified.append({"cik": cik, "ticker": t, "exchange": m["exchange"], "source_sha256": meta["sha256"], "source_acquired_at": meta["retrieved_at"], "revenue_variants": gathered, "quarterly": q})
        fetched[meta["fetch_mode"]] = fetched.get(meta["fetch_mode"], 0) + 1
    if len(qualified) < 20: raise s.SourceFailure("SEC_ANNUAL_CANDIDATES_BELOW_20")
    cov = summarize_quarterly_coverage(lmembers, [m["ticker"] for m in ident["selected"]], qbt)
    s.store_json(s.RUN / "fundamentals.json", {"schema": "B33_SEC_ANNUAL_UNBOUND_V1", "generated_at": s.iso(), "real_SEC_candidates": len(qualified),
                                                "fetch_modes": fetched, "quarterly_coverage": cov, "sec_only_quarterly": sec_only, "items": qualified})
    st = no_approved_serenity()
    return {"status": "OK", "reason": "ORIGINAL_SERENITY_EXECUTED_ABSENT_POST_SOURCE", "count": len(qualified), "quarterly_coverage": cov["ratio"],
            "source_status": st["source_status"], "original_serenity_build_executed": True, "rights": "SEC_FACTS_ONLY_NO_SOCIAL_LEADS"}

def submissions_rows(part):
    keys = ("accessionNumber", "form", "filingDate", "reportDate")
    if not isinstance(part, dict) or not all(isinstance(part.get(k), list) for k in keys): raise s.SourceFailure("SEC_SUBMISSIONS_SHAPE_INVALID" if not isinstance(part, dict) else "SEC_SUBMISSIONS_COLUMNS_INVALID")
    if len({len(part[k]) for k in keys}) != 1: raise s.SourceFailure("SEC_SUBMISSIONS_COLUMN_LENGTH_MISMATCH")
    out = []
    for acc, form, filed, per in zip(*(part[k] for k in keys)):
        if not all(isinstance(v, str) for v in (acc, form, filed, per)): raise s.SourceFailure("SEC_SUBMISSIONS_VALUE_INVALID")
        if form in ANNUAL_FORMS: out.append({"accession": acc, "form": form, "filed": filed, "reportDate": per})
    return out

def history_descriptors(doc, cik):
    out = []
    for desc in doc.get("filings", {}).get("files", []):
        if not isinstance(desc, dict): raise s.SourceFailure("SEC_HISTORY_DESCRIPTOR_INVALID")
        nm, st, en = desc.get("name"), s.parse_date(desc.get("filingFrom")), s.parse_date(desc.get("filingTo"))
        if not isinstance(nm, str) or not HISTORY_NAME.fullmatch(nm) or not nm.startswith(f"CIK{cik:010d}-"): raise s.SourceFailure("SEC_HISTORY_CIK_INVALID")
        if st is None or en is None or st > en: raise s.SourceFailure("SEC_HISTORY_DATE_INVALID")
        out.append({"name": nm, "filingFrom": st.isoformat(), "filingTo": en.isoformat()})
    return out

def step_industry_rotation():
    items = []
    for it in s.load_json(s.RUN / "fundamentals.json")["items"]:
        cik = it["cik"]; doc, meta = s.from_sec_json(f"https://data.sec.gov/submissions/CIK{cik:010d}.json", ttl_hours=.75)
        if not isinstance(doc, dict) or int(doc.get("cik", -1)) != cik: raise s.SourceFailure("SEC_SUBMISSIONS_CIK_MISMATCH")
        items.append({"cik": cik, "ticker": it["ticker"], "source_sha256": meta["sha256"], "retrieved_at": meta["retrieved_at"],
                      "sic_description": str(doc.get("sicDescription") or "UNKNOWN")[:120],
                      "recent": submissions_rows(doc.get("filings", {}).get("recent")), "history": history_descriptors(doc, cik)})
    if len(items) < 20: raise s.SourceFailure("SEC_SUBMISSIONS_REQUIRED_COVERAGE_LOW")
    s.store_json(s.RUN / "filings.json", {"schema": "B33_SEC_SUBMISSIONS_FULL_RECENT_V1", "retrieved_at": s.iso(), "items": items})
    return {"status": "OK", "reason": "SEC_FULL_SUBMISSIONS_FOR_ANNUAL_CANDIDATES", "count": len(items), "rights": "ALLOWED_SEC_EDGAR"}

def exact_accession_match(fact, record):
    st, en = s.parse_date(fact.get("period_start")), s.parse_date(fact.get("period_end"))
    return (st is not None and en is not None and record.get("accession") == fact.get("accession") and record.get("form") == fact.get("form")
            and record.get("form") in ANNUAL_FORMS and record.get("filed") == fact.get("filed") and record.get("reportDate") == fact.get("period_end")
            and ACCESSION.fullmatch(str(fact.get("accession", ""))) is not None and 330 <= (en - st).days <= 385)

def load_historical(cik, descriptor, checked_cache):
    if (key := (cik, descriptor["name"])) not in checked_cache:
        page, meta = s.from_sec_json(f"https://data.sec.gov/submissions/{descriptor['name']}", ttl_hours=.75)
        if not isinstance(page, dict): raise s.SourceFailure("SEC_HISTORY_PAGE_INVALID")
        checked_cache[key] = (submissions_rows(page), meta)
    return checked_cache[key]

def bind_fact_to_submissions(fact, issuer, history_cache):
    if issuer.get("cik") != fact.get("cik"): return False, "CROSS_CIK_REFUSED"
    if matches := [r for r in issuer.get("recent", []) if r.get("accession") == fact.get("accession")]:
        return (len(matches) == 1 and exact_accession_match(fact, matches[0])), "FULL_RECENT"
    if (filed := s.parse_date(fact.get("filed"))) is None: return False, "INVALID_FACT_FILED"
    for desc in (h for h in issuer.get("history", []) if h["filingFrom"] <= filed.isoformat() <= h["filingTo"]):
        rows, _ = load_historical(issuer["cik"], desc, history_cache)
        if matches := [r for r in rows if r.get("accession") == fact.get("accession")]:
            return (len(matches) == 1 and exact_accession_match(fact, matches[0])), "SEC_HISTORY_PAGE"
    return False, "NO_MATCHING_10K_ACCESSION"

def strict_net_margin(companyfacts, latest):
    net = companyfacts.get("facts", {}).get("us-gaap", {}).get("NetIncomeLoss", {}).get("units", {}).get("USD", [])
    if not isinstance(net, list): return None
    found = [float(i["val"]) for i in net if isinstance(i, dict) and i.get("accn") == latest["accession"] and i.get("form") == latest["form"]
             and i.get("filed") == latest["filed"] and i.get("start") == latest["period_start"] and i.get("end") == latest["period_end"] and cp.finite_float(i.get("val")) is not None]
    return found[0] / latest["revenue"] if len(found) == 1 and latest["revenue"] > 0 else None

def choose_bound_pair(annual_groups, issuer, history_cache):
    verified, by_src, today = [], {"FULL_RECENT": 0, "SEC_HISTORY_PAGE": 0}, s.utcnow().date()
    for variants in annual_groups.values():
        for row in variants:
            ok, how = bind_fact_to_submissions(f := {**row, "cik": issuer["cik"]}, issuer, history_cache)
            if ok: verified.append(f); by_src[how] += 1
    if not verified: return None, by_src
    best = None
    for concept in REVENUE:
        scoped = sorted([x for x in verified if x["concept"] == concept], key=lambda x: (x["period_end"], x["filed"], x["form"] == "10-K/A"), reverse=True)
        for lat in scoped:
            if (today - s.parse_date(lat["filed"])).days > 540: continue
            if pr := next((p for p in scoped if 340 <= (s.parse_date(lat["period_end"]) - s.parse_date(p["period_end"])).days <= 390 and p["filed"] <= lat["filed"]), None):
                if best is None or lat["period_end"] > best[0]["period_end"]: best = (lat, pr)
                break
    pool = sorted(verified, key=lambda x: (x["period_end"], x["filed"], x["form"] == "10-K/A"), reverse=True)
    for lat in pool:
        if best is not None and lat["period_end"] <= best[0]["period_end"]: break
        if (today - s.parse_date(lat["filed"])).days > 540: continue
        if priors := [p for p in pool if 340 <= (s.parse_date(lat["period_end"]) - s.parse_date(p["period_end"])).days <= 390 and p["filed"] <= lat["filed"]]:
            best = (lat, sorted(priors, key=lambda p: p["concept"] != lat["concept"])[0]); break
    return best, by_src

def step_company_reports():
    fund, filings = s.load_json(s.RUN / "fundamentals.json"), s.load_json(s.RUN / "filings.json")
    fby, chosen, hcache, rejected, hhits = {x["ticker"]: x for x in filings["items"]}, [], {}, 0, 0
    for src in fund["items"]:
        iss = fby.get(src["ticker"])
        if iss is None or iss["cik"] != src["cik"]: rejected += 1; continue
        pair, meths = choose_bound_pair(src["revenue_variants"], iss, hcache); hhits += meths["SEC_HISTORY_PAGE"]
        if pair is None: rejected += 1; continue
        cur, pr = pair; cf, meta = s.from_sec_json(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{src['cik']:010d}.json", ttl_hours=.75)
        if int(cf.get("cik", -1)) != src["cik"] or meta["sha256"] != src["source_sha256"]: raise s.SourceFailure("SEC_COMPANYFACTS_CHANGED_MID_RUN")
        margin = strict_net_margin(cf, cur); score, factors, excl, growth = s.financial_factors(cur["revenue"], pr["revenue"], margin)
        qb = src.get("quarterly") if isinstance(src.get("quarterly"), dict) else None
        qbasis = qb.get("revenue_trend_basis") if qb and qb.get("status") == "OK" else None
        chosen.append({"ticker": src["ticker"], "cik": src["cik"], "exchange": src["exchange"], "revenue_concept": cur["concept"],
                       "revenue_usd": cur["revenue"], "prior_revenue_usd": pr["revenue"], "revenue_yoy": round(growth, 8), "revenue_yoy_prev": None,
                       "net_income_margin": round(margin, 8) if margin is not None else None, "period_start": cur["period_start"], "period_end": cur["period_end"],
                       "prior_period_start": pr["period_start"], "prior_period_end": pr["period_end"], "filed": cur["filed"], "prior_filed": pr["filed"],
                       "accession": cur["accession"], "prior_accession": pr["accession"], "form": cur["form"], "prior_form": pr["form"],
                       "submissions_sha256": iss["source_sha256"], "source_sha256": src["source_sha256"], "source_acquired_at": src["source_acquired_at"],
                       "accession_crosschecked": True, "both_revenue_operands_sec_bound": True, "score": score, "factor_scores": factors, "excluded_factors": excl,
                       "scoring_version": "B33_ANNUAL_ACC_BOUND_ORIGINAL_LAYER_SCORE_NEXT", **({"revenue_trend_basis": qbasis} if qbasis is not None else {}),
                       **({"quarterly_reason": qb.get("reason")} if qb and qb.get("reason") else {})})
    if len(chosen) < 20: raise s.SourceFailure("B33_STRICT_ANNUAL_ACC_QUALIFIED_BELOW_20")
    s.store_json(s.RUN / "eligible.json", {"schema": "B33_EXACT_2YEAR_SUBMISSIONS_BIND_V1", "retrieved_at": s.iso(), "verified_count": len(chosen),
                                            "rejected_unbound_count": rejected, "verified_history_page_facts": hhits, "SEC_submissions_history_pages_checked": len(hcache),
                                            **({"quarterly_coverage": fund["quarterly_coverage"]} if "quarterly_coverage" in fund else {}), "items": chosen})
    return {"status": "OK", "reason": "TWO_ANNUAL_FACTS_EXACT_SEC_ACCESSION_BOUND", "count": len(chosen), "history_hits": hhits, "history_pages": len(hcache), "rights": "SEC_XBRL_AND_SUBMISSIONS_VERIFIED"}

def safe_13f_source_fetch(url, requested):
    from urllib.parse import urlsplit
    u = urlsplit(url)
    if u.scheme != "https" or u.username or u.password or u.port not in (None, 443) or u.query or u.fragment: raise s.SourceFailure("SEC_13F_SOURCE_PATH_REFUSED")
    archives = u.hostname == "www.sec.gov" and u.path.startswith(f"/Archives/edgar/data/{int(leopold.CIK)}/")
    subs = u.hostname == "data.sec.gov" and (u.path == f"/submissions/CIK{leopold.CIK}.json" or (u.path.startswith(f"/submissions/CIK{leopold.CIK}-submissions-") and u.path.endswith(".json")))
    if not archives and not subs: raise s.SourceFailure("SEC_13F_SOURCE_PATH_REFUSED")
    raw, meta = s.source_get(url, ttl_hours=.75)
    requested.append({"sha256": meta["sha256"], "kind": "SEC_13F_ARCHIVE" if archives else "SEC_13F_SUBMISSIONS", "acquired_at": meta["retrieved_at"]})
    return raw

def step_leopold_13f():
    ensure_original_modules(); all_sec, _ = raw_sec_mapping(); index, requested, now = {}, [], cp.utc_now(floor_sec=True)
    for r in all_sec.values():
        if norm := leopold.normalize(r["name"]): index.setdefault(norm, r["ticker"])
    doc = leopold.build(lambda url: safe_13f_source_fetch(url, requested), index, now); latest = doc.get("filing") or {}
    if (doc.get("schema_version") != 2 or not isinstance(doc.get("positions"), list) or not doc["positions"] or not isinstance(doc.get("long_book_usd"), (int, float))
            or doc["long_book_usd"] <= 0 or not latest.get("accession") or not latest.get("period") or not latest.get("filed")
            or (latest.get("reconciliation") or {}).get("status") != "RECON_OK" or not doc.get("prior_filing") or not any(x.get("kind") == "SEC_13F_ARCHIVE" for x in requested)):
        raise s.SourceFailure("ORIGINAL_13F_REQUIRED_HOLDINGS_UNVERIFIED")
    if (now.date() - s.parse_date(latest["period"])).days > leopold.STALE_13F_DAYS: raise s.SourceFailure("ORIGINAL_13F_LATEST_QUARTER_STALE")
    s.store_json(LEOPOLD_OUT, doc); s.store_json(s.RUN / "leopold_original.json", doc)
    ev = {"schema": "B33_ORIGINAL_13F_PROOF_V1", "original_build_called": True, "positions_verified": len(doc["positions"]),
          "mapped_issuer_count": sum(bool(x.get("ticker")) for x in doc["positions"]), "raw_sec_source_count": len(requested), "source_evidence": requested,
          "original_refresh_status": doc.get("refresh_status"), "original_source_issue_types": sorted({str(x.get("status")) for x in doc.get("source_issues", [])}),
          "original_reconciliation": latest["reconciliation"]["status"], "original_ranker_uses_leads": doc.get("refresh_status") != "PARTIAL",
          "prior_13f_evidence": True, "latest_period_days_old": (now.date() - s.parse_date(latest["period"])).days}
    s.store_json(s.RUN / "leopold-original-proof.json", ev)
    return {"status": "OK", "reason": "REAL_ORIGINAL_SEC_13F_TABLES_VERIFIED", "count": len(doc["positions"]), "source_status": doc.get("refresh_status"),
            "source_issue_count": len(doc.get("source_issues", [])), "ranker_uses_13f_leads": ev["original_ranker_uses_leads"], "original_module": True, "rights": "SEC_13F_HR_PUBLIC_FILINGS"}

def step_public_events():
    el, by = s.load_json(s.RUN / "eligible.json"), {x["ticker"]: x for x in s.load_json(s.RUN / "filings.json")["items"]}
    valid = sum(bool((p := by.get(r["ticker"])) and p["cik"] == r["cik"] and r.get("accession_crosschecked") and r.get("both_revenue_operands_sec_bound")) for r in el["items"])
    if valid < 20: raise s.SourceFailure("SEC_DATED_FILINGS_BELOW_20")
    return {"status": "OK", "reason": "SEC_PUBLIC_FILING_METADATA_NO_WIRE", "count": valid, "rights": "ALLOWED_SEC_SUBMISSIONS_ONLY"}

def strict_ranked_fund(ticker, cik, eligible):
    row = eligible.get(ticker)
    if row is None or row["cik"] != cik or not row["both_revenue_operands_sec_bound"]: return None
    return {"source": "SEC_EDGAR_ACC_BOUND_10K", "source_url": f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json", "form": row["form"],
            "filed": row["filed"], "accession": row["accession"], "revenue": row["revenue_usd"], "revenue_unit": "USD", "quarter_end": row["period_end"],
            "revenue_yoy": row["revenue_yoy"], "revenue_yoy_prev": row.get("revenue_yoy_prev"), "gross_margin_change": None, "rpo_yoy": None,
            "shares_yoy": None, "rpo": None, "evidence_sha256": row["source_sha256"], "both_annual_acc_bound": True,
            **({"revenue_trend_basis": row["revenue_trend_basis"]} if row.get("revenue_trend_basis") is not None else {})}

def allowed_market_stub(symbol, eligible):
    if symbol not in eligible: return {"name": None, "market": None, "fundamentals": None, "consensus": None}
    return {"name": None, "fundamentals": None, "consensus": None, "market": {"currency": "USD", "price_state": "NO_QUOTE", "no_quote_branch_v1": True,
            "source_rights": "SEC_ONLY_NO_APPROVED_PRICE", "sec_accession_bound": True, "price": None, "ret_6m": None, "ret_1y": None, "cagr_2y": None,
            "cagr_listed": None, "market_cap": None, "quote_date": None, "return_reasons": {"cagr_2y": "NO_APPROVED_PRICE", "cagr_listed": "NO_APPROVED_PRICE"}}}

def rank_with_original_build(eligible):
    now, by = cp.utc_now(floor_sec=True), {r["ticker"]: r for r in eligible}
    rank.SERENITY, rank.LEOPOLD, rank.OUTPUT = SERENITY_OUT, LEOPOLD_OUT, s.RUN / "original_bottleneck.json"
    allowed_ciks, original_calls = {t: r["cik"] for t, r in by.items()}, {}
    def observe(name, fn):
        return lambda *a, **kw: (original_calls.__setitem__(name, original_calls.get(name, 0) + 1), fn(*a, **kw))[1]
    def fetch_real_facts(cik, fetch=None, max_age_hours=0, captured=None):
        row = next((r for r in by.values() if r["cik"] == cik), None)
        if row is None: raise s.SourceFailure("RANKER_UNBOUND_CIK_REFUSED")
        facts, meta = s.from_sec_json(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json", ttl_hours=.75)
        if not isinstance(facts, dict) or int(facts.get("cik", -1)) != cik or meta["sha256"] != row["source_sha256"]: raise s.SourceFailure("RANKER_FACT_INPUT_NOT_EXACT")
        return facts
    with contextlib.ExitStack() as stack:
        for nm in ("serenity_excluded", "company_lead", "capture_score", "layer_fund_weight", "direction_factor", "long_term_gate"):
            stack.enter_context(patch.object(rank, nm, observe(nm, getattr(rank, nm))))
        adapters = {"cik_index": lambda captured=None: allowed_ciks, "companyfacts": fetch_real_facts, "sec_fundamentals": lambda t, cik, facts: strict_ranked_fund(t, cik, by),
                    "yahoo_data": lambda sym, lineage=None, as_of=None: allowed_market_stub(sym, by), "taiwan_monthly_revenue": lambda *a, **kw: {},
                    "cision_interim_revenue": lambda *a, **kw: {}, "nasdaq_consensus": lambda *a, **kw: None, "usd_rate": lambda ccy, c: 1.0 if ccy == "USD" else None, "news_momentum": lambda *a, **kw: None}
        for k, fn in adapters.items(): stack.enter_context(patch.object(rank, k, fn))
        ranked = rank.build(None, now, with_news=False)
    return ranked, original_calls

def step_bottleneck_v3():
    ensure_original_modules(); exp, ldoc, sdoc = s.load_json(s.RUN / "eligible.json"), s.load_json(s.RUN / "leopold_original.json"), s.load_json(s.RUN / "serenity_original.json")
    by = {x["ticker"]: x for x in exp["items"]}; ranked, calls = rank_with_original_build(exp["items"]); top = ranked["top"]
    if len(top) < 20: raise s.SourceFailure("ORIGINAL_LAYER_SCREEN_QUALIFIED_BELOW_20")
    if any(calls.get(m, 0) <= 0 for m in ("serenity_excluded", "company_lead", "capture_score", "layer_fund_weight", "long_term_gate")):
        raise s.SourceFailure("ORIGINAL_SCREEN_METHOD_NOT_CALLED")
    cap_by, result = {}, []
    for i, orow in enumerate(top[:20], 1):
        t = orow["symbol"]
        if t not in by: raise s.SourceFailure("UNBOUND_ORIGINAL_RANKER_TOP_ISSUER")
        cap_by[orow["layer"]] = cap_by.get(orow["layer"], 0) + 1
        if cap_by[orow["layer"]] > rank.MAX_PER_LAYER and not active_pool.load(CANDIDATE): raise s.SourceFailure("ORIGINAL_PER_LAYER_CAP_VIOLATED")
        op = orow["score_parts"]
        if op.get("no_quote_method") != "B34_SEC_ONLY_EXPLICIT_NO_QUOTE_V1" or op.get("confirmation") is not None or op.get("size") is not None or orow.get("long_term_return") is not None:
            raise s.SourceFailure("ORIGINAL_NO_QUOTE_BRANCH_NOT_APPLIED")
        result.append({**by[t], "rank": i, "score": orow["score"], "scoring_version": "B33_ORIGINAL_BOTTLENECK_NO_QUOTE_NARROW_METHOD",
                       "original_layer": orow["layer"], "original_archetype": orow["archetype"], "original_score_parts": op,
                       "original_lead_direction": orow.get("direction_reason"), "last_price": None, "quote_date": None, "price_state": "NO_QUOTE", "no_quote_branch_v1": True,
                       "no_quote_method_disclosure": "B34 SEC-only NO_QUOTE: missing price gate explicitly replaced; price confirmation and market-cap size omitted; NOT original price-present strategy.",
                       "current_fact_is_market_quote": False, "price_disclosure": "No permitted quotes; price hard gate has a B33 explicit SEC-only exception; confirmation/size excluded.",
                       "market_scope": "SEC_ORIGINAL_LAYER_LISTED_US_ONLY", "swedish_market_state": "PAUSED", "swedish_disclosure": "No approved full Swedish venue prices or listings.",
                       "serenity_source_state": "NO_ALLOWED_SOURCE", "leopold_source_state": ldoc.get("refresh_status"), "original_layer_screen_passed": True})
    if len({r["ticker"] for r in result}) != 20: raise s.SourceFailure("B33_RANKING_DUPLICATE")
    sdoc_out = {"schema": "B33_ORIGINAL_LAYER_SEC_CORE_TOP20_V1", "computed_at": s.iso(), "qualification": "LOCAL_SEC_SECURED_CANDIDATE_NOT_PRODUCTION_QUALIFIED",
                "published": False, "is_full_407_card_universe": False, "cohort_only": True, "price_status": "NO_QUOTE", "swedish_status": "PAUSED", "guidance_status": "GUIDANCE_NOT_VERIFIED",
                "original_ranker_executed": True, "original_serenity_parser_executed": sdoc["B33_source_disposition"] == "NO_APPROVED_SOCIAL_SOURCE_ZERO_LEAD",
                "original_leopold_build_executed": len(ldoc.get("positions", [])) > 0, "original_leopold_partial_disposition_preserved": ldoc.get("refresh_status") == "PARTIAL",
                "original_layer_count": len(ranked["industries"]), "original_screen_method_calls": calls, "original_pre_rank_scored_count": len(ranked["all_scores"]),
                "original_excluded_count": len(ranked["excluded"]), "original_layer_max_per_layer": rank.MAX_PER_LAYER, "ranking_order_sha256": sha(s.canon([r["ticker"] for r in result])),
                **({"quarterly_coverage": exp["quarterly_coverage"]} if "quarterly_coverage" in exp else {}), "ranks": result}
    s.store_json(s.RUN / "original_bottleneck.json", ranked)
    s.store_json(s.RUN / "original_method-calls.json", {"schema": "B33_ORIGINAL_LAYER_METHOD_CALLS_V1", "counts": calls, "actual_leopold_positions": len(ldoc["positions"]),
                                                         "leopold_refresh_status": ldoc["refresh_status"], "serenity_source_status": "NO_ALLOWED_SOURCE",
                                                         "industry_layers": len(ranked["industries"]), "original_scored": len(ranked["all_scores"]),
                                                         "original_excluded": len(ranked["excluded"]), "original_top20": len(result), "max_per_layer_actual": max(cap_by.values()) if cap_by else None})
    s.store_json(s.RUN / "top20-sec-core.json", sdoc_out)
    return {"status": "OK", "reason": "ORIGINAL_SERENITY_LEOPOLD_LAYER_SCREEN_NO_QUOTE", "count": 20, "original_screen_methods": sum(calls.values()),
            "original_leopold_positions": len(ldoc["positions"]), "original_layer_count": len(ranked["industries"]), "rights": "SEC_EDGAR_ORIGINAL_LAYER_ONLY", "ranking_digest": sdoc_out["ranking_order_sha256"]}

def verify_b33():
    if s.verify_run() != 0: return 1
    top, method, pos = s.load_json(s.RUN / "top20-sec-core.json"), s.load_json(s.RUN / "original_method-calls.json"), s.load_json(s.RUN / "leopold-original-proof.json")
    if (len(top.get("ranks", [])) != 20 or not pos["original_build_called"] or pos["positions_verified"] < 1 or pos["original_reconciliation"] != "RECON_OK"
            or method["original_top20"] != 20 or method["industry_layers"] < 1 or not top["original_serenity_parser_executed"] or not top["original_ranker_executed"]):
        raise s.SourceFailure("B33_ORIGINAL_METHODS_NOT_PROVED")
    for row in top["ranks"]:
        if not row.get("both_revenue_operands_sec_bound") or not row.get("accession_crosschecked"): raise s.SourceFailure("B33_UNBOUND_RANKED_FACT")
        if row["last_price"] is not None or row["quote_date"] is not None: raise s.SourceFailure("B33_PRICE_WAS_FABRICATED")
        if row.get("original_score_parts", {}).get("no_quote_method") != "B34_SEC_ONLY_EXPLICIT_NO_QUOTE_V1": raise s.SourceFailure("B33_NON_ORIGINAL_SCORE")
    print("B33_VERIFY OK original_serenity=1 original_leopold=1 original_ranker=1 accession_bound=20"); return 0

s.HANDLERS.update({n: globals()[f"step_{n}"] for n in ("identity_shards", "serenity_signals", "industry_rotation", "company_reports", "leopold_13f", "public_events", "bottleneck_v3")})

def main(argv=None):
    if os.environ.get("B33_NETWORK_GUARD_ACTIVE") != "1": print("B33_MODEL_NETWORK_GUARD_REQUIRED"); return 1
    if argv == ["verify"] or sys.argv[1:] == ["verify"]:
        try: return verify_b33()
        except s.SourceFailure as error: print("B33_VERIFY FAILED " + error.reason); return 1
    return s.main(argv)

if __name__ == "__main__":
    sys.exit(main())
