#!/usr/bin/env python3
"""V342 packaged SEC-core source adapter, installed-runtime local state and public GET only."""
from __future__ import annotations

import argparse, json, math, os, re, socket, sys, time, urllib.error, urllib.parse, urllib.request
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import core_primitives as cp  # noqa: E402

SCRATCH = Path(__file__).resolve().parents[1]
RUN = SCRATCH / "data" / "v342-sec-core" / "run-data"
CACHE, STEPS = RUN / "source-cache", RUN / "steps"
ALLOWED_HOSTS = frozenset(("data.sec.gov", "www.sec.gov", "www.nasdaqtrader.com"))
SEC_MAPPING, NASDAQ_DIRECTORY = "https://www.sec.gov/files/company_tickers_exchange.json", "https://www.nasdaqtrader.com/dynamic/symdir/nasdaqlisted.txt"
STEPS_IN_ORDER = ("zh_names", "identity_shards", "serenity_signals", "revenue_consensus", "industry_rotation", "company_reports", "leopold_13f", "public_events", "guidance_release_check", "bottleneck_v3", "price_shards", "market_observations")
OPTIONAL = frozenset(("zh_names", "revenue_consensus", "guidance_release_check", "price_shards", "market_observations"))
MIN_SOURCE_LISTINGS, FAIR_ACCESS_INTERVAL_S, MAX_SOURCE_BYTES, FETCH_DELAY_LAST, NOW_OVERRIDE = 3000, 0.35, 12_000_000, 0.0, None
SCORE_WEIGHTS = {"revenue_yoy": 0.60, "profit_margin": 0.25, "revenue_scale": 0.15, "price_momentum": 0.20, "price_valuation": 0.15, "price_liquidity": 0.10}
PRICE_FACTORS = frozenset(("price_momentum", "price_valuation", "price_liquidity"))
REVENUE_CONCEPTS = ("RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "SalesRevenueNet", "RevenueFromContractWithCustomerIncludingAssessedTax", "RevenueFromContractWithCustomerExcludingAssessedTaxNetOfTaxes", "RevenuesNetOfInterestExpense")
_NO_WARRANT = ("warrant", "wts", "unit", "rights", "etf", "trust units", "acquisition corp")

class SourceFailure(Exception):
    def __init__(self, reason): self.reason = reason; super().__init__(reason)

utcnow = cp.utc_now
iso = lambda: cp.utc_iso(utcnow())
parse_date, sha = cp.parse_iso_day, cp.sha256_hex
canon = lambda x: cp.canon_bytes(x, allow_nan=True)

def assert_scratch(path):
    try: return cp.assert_inside(SCRATCH, path, err="OUT_OF_SCRATCH_WRITE_REFUSED")
    except ValueError as e: raise SourceFailure(str(e)) from None

def store_json(path, obj):
    p = assert_scratch(path); p.parent.mkdir(parents=True, exist_ok=True); tmp = p.with_name(p.name + ".partial")
    tmp.write_bytes(canon(obj) + b"\n"); os.replace(tmp, p)

def load_json(path):
    try: return json.loads(Path(path).read_text(encoding="utf-8"))
    except (ValueError, FileNotFoundError, UnicodeError): raise SourceFailure("REQUIRED_SCRATCH_INPUT_MISSING_OR_INVALID")

def log(message):
    with assert_scratch(SCRATCH / "PROGRESS.log").open("a", encoding="utf-8") as f: f.write(f"{iso()} B32 {message}\n")

def env_int(name, default, lo, hi):
    try: n = int(os.getenv(name, str(default)))
    except ValueError: raise SourceFailure("INVALID_SAMPLE_CONFIG")
    if not lo <= n <= hi: raise SourceFailure("INVALID_SAMPLE_CONFIG")
    return n

def declared_agent():
    ua = os.environ.get("SEC_CORE_USER_AGENT", "").strip()
    if not ua and (contact := os.environ.get("SEC_CONTACT_EMAIL", "").strip()) and re.fullmatch(r"[^@\s\x00-\x1f]+@[^@\s\x00-\x1f]+\.[^@\s\x00-\x1f]+", contact):
        ua = "InvestorIntelligence-SEC-CORE/1.0 contact=" + contact
    if not ua or len(ua) > 260 or "\r" in ua or "\n" in ua or "@" not in ua: raise SourceFailure("SEC_DECLARED_CONTACT_NOT_CONFIGURED")
    return ua

def assert_allowed_url(url):
    u = urllib.parse.urlsplit(url)
    if u.scheme != "https" or u.hostname not in ALLOWED_HOSTS or u.username or u.password or u.port not in (None, 443) or u.fragment: raise SourceFailure("SOURCE_RIGHTS_REFUSED")

class SameAllowedRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        assert_allowed_url(newurl); return super().redirect_request(request, fp, code, msg, headers, newurl)

def fair_wait():
    global FETCH_DELAY_LAST
    if (delay := FETCH_DELAY_LAST + FAIR_ACCESS_INTERVAL_S - time.monotonic()) > 0: time.sleep(delay)
    FETCH_DELAY_LAST = time.monotonic()

def source_get(url, *, ttl_hours=6, allow_404=False):
    assert_allowed_url(url)
    if not isinstance(ttl_hours, (int, float)) or not 0 <= ttl_hours <= 24: raise SourceFailure("INVALID_CACHE_TTL")
    ttl_hours, key = min(ttl_hours, 0.75), sha(url.encode("utf-8")); CACHE.mkdir(parents=True, exist_ok=True)
    body_path, meta_path = CACHE / f"{key}.body", CACHE / f"{key}.meta.json"
    if body_path.exists() and meta_path.exists():
        try:
            meta, body = load_json(meta_path), body_path.read_bytes(); ts = cp.parse_utc_iso(meta["retrieved_at"])
            if meta["source_url"] == url and meta["sha256"] == sha(body) and meta["status_code"] == 200 and ts and 0 <= (utcnow() - ts).total_seconds() <= ttl_hours * 3600:
                return body, {**meta, "fetch_mode": "VERIFIED_CACHE"}
        except (KeyError, ValueError, TypeError, OSError, SourceFailure): pass
    ua = declared_agent() if urllib.parse.urlsplit(url).hostname.endswith("sec.gov") else "InvestorIntelligence-B32/1.0 (public symbol directory)"
    req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept": "application/json" if url.endswith(".json") else "text/plain", "Accept-Encoding": "identity"}, method="GET")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), SameAllowedRedirect); fair_wait()
    try:
        with opener.open(req, timeout=17) as resp:
            if resp.getcode() != 200: raise SourceFailure("PUBLIC_HTTP_UNEXPECTED_STATUS")
            body, ctype = cp.read_bounded_stream(resp, MAX_SOURCE_BYTES, err="PUBLIC_RESPONSE_TOO_LARGE", exc_cls=SourceFailure), str(resp.headers.get("Content-Type", ""))[:128]
    except urllib.error.HTTPError as e:
        if e.code == 404 and allow_404: return None, {"status_code": 404, "reason": "ISSUER_NO_SEC_XBRL", "source_url": url}
        if e.code in (403, 429): raise SourceFailure(("SEC_HTTP" if "sec.gov" in url else "PUBLIC_SOURCE_") + ("403_ACCESS_DENIED" if (e.code == 403 and "sec.gov" in url) else "429_RATE_LIMITED" if "sec.gov" in url else "ACCESS_DENIED" if e.code == 403 else "RATE_LIMITED"))
        raise SourceFailure("PUBLIC_HTTP_ERROR")
    except (urllib.error.URLError, TimeoutError, socket.timeout, OSError): raise SourceFailure("PUBLIC_NETWORK_UNAVAILABLE")
    meta = {"source_url": url, "retrieved_at": iso(), "status_code": 200, "sha256": sha(body), "content_type": ctype, "rights_class": "ALLOWED_NASDAQTRADER_NASDAQ_LISTED_ONLY" if "nasdaqtrader.com" in url else "ALLOWED_SEC_EDGAR"}
    assert_scratch(body_path).write_bytes(body); store_json(meta_path, meta)
    return body, {**meta, "fetch_mode": "PUBLIC_GET"}

def from_sec_json(url, *, ttl_hours=6, allow_404=False):
    b, meta = source_get(url, ttl_hours=ttl_hours, allow_404=allow_404)
    if b is None: return None, meta
    try: return json.loads(b), meta
    except (UnicodeError, ValueError): raise SourceFailure("SEC_RESPONSE_MALFORMED")

def parse_sec_mapping(doc):
    try:
        fields, rows = doc["fields"], doc["data"]
        if not {"cik", "ticker", "exchange"}.issubset(set(fields)): raise SourceFailure("SEC_TICKER_SCHEMA_MISMATCH")
        col, out = {f: fields.index(f) for f in ("cik", "ticker", "exchange", "name")}, {}
        for r in rows:
            t, c, v = str(r[col["ticker"]]).upper().strip(), int(r[col["cik"]]), str(r[col["exchange"]]).strip()
            if 0 < c < 10**10 and t and v.lower() in ("nasdaq", "nasdaq global select", "nasdaq global market", "nasdaq capital market"): out[t] = {"ticker": t, "cik": c, "exchange": v}
        if len(rows) < 5000 or len(out) < 1500: raise SourceFailure("SEC_TICKER_COVERAGE_INSUFFICIENT")
        return out
    except (KeyError, TypeError, ValueError, IndexError) as e: raise SourceFailure("SEC_TICKER_SCHEMA_MISMATCH") from e

def parse_nasdaq_directory(body):
    try: s = body.decode("utf-8-sig", errors="strict").replace("\r\n", "\n")
    except UnicodeError: raise SourceFailure("NASDAQTRADER_DIRECTORY_INVALID")
    lines, needed = [x for x in s.splitlines() if x and not x.startswith("File Creation Time")], ("Symbol", "Security Name", "Market Category", "Test Issue", "ETF")
    hdr = lines[0].split("|") if lines else []
    if not lines or not all(c in hdr for c in needed): raise SourceFailure("NASDAQTRADER_DIRECTORY_INVALID")
    ix, out = {k: hdr.index(k) for k in needed}, {}
    for ln in lines[1:]:
        cs = ln.split("|")
        if len(cs) < len(hdr): continue
        t, nm = cs[ix["Symbol"]].upper().strip(), cs[ix["Security Name"]].lower()
        if cs[ix["Test Issue"]] == "N" and cs[ix["ETF"]] == "N" and cs[ix["Market Category"]] in ("Q", "G") and re.fullmatch(r"[A-Z]{2,5}", t) and not any(w in nm for w in _NO_WARRANT):
            out[t] = {"ticker": t, "market_category": cs[ix["Market Category"]]}
    if len(lines) < MIN_SOURCE_LISTINGS: raise SourceFailure("NASDAQTRADER_DIRECTORY_COVERAGE_INSUFFICIENT")
    return out, len(lines) - 1

step_zh_names = lambda: {"reason": "PAUSED_NON_SEC_REGION", "rights": "ALLOWED_ONLY_SCOPE_US_SEC", "status": "DEGRADED_OPTIONAL"}

def step_identity_shards():
    s, sm = from_sec_json(SEC_MAPPING); lbytes, lm = source_get(NASDAQ_DIRECTORY); mapping, (listed, lcount) = parse_sec_mapping(s), parse_nasdaq_directory(lbytes)
    matches = [dict(v, **listed[t]) for t, v in mapping.items() if t in listed]
    if len(matches) < 1000: raise SourceFailure("ALLOWED_UNIVERSE_TOO_SMALL")
    seed = os.getenv("B32_COHORT_SEED", "B32-v1")
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,32}", seed): raise SourceFailure("INVALID_SAMPLE_CONFIG")
    limit = env_int("B32_COHORT_LIMIT", 72, 20, 240)
    matches.sort(key=lambda x: (sha((seed + ":" + x["ticker"]).encode("ascii")), x["ticker"])); selected = matches[:limit]
    if len(selected) < 20: raise SourceFailure("ALLOWED_UNIVERSE_TOO_SMALL")
    doc = {"schema": "B32_SEC_IDENTITY_V1", "retrieved": iso(), "sec_mapping_sha256": sm["sha256"], "nasdaq_directory_sha256": lm["sha256"], "sec_mapping_observed_at": sm["retrieved_at"], "directory_observed_at": lm["retrieved_at"], "original_nasdaq_directory_count": lcount, "joined_count": len(matches), "cohort_limit": limit, "cohort_seed": seed, "sampled_not_full_universe": True, "selected": selected}
    store_json(RUN / "identity.json", doc)
    return {"status": "OK", "reason": "SEC_AND_NASDAQTRADER_VERIFIED", "count": len(selected), "rights": "SEC_EDGAR_AND_NASDAQTRADER_LISTED_ONLY", "source_digest": sha(canon(doc))}

def annual_observations(concept):
    try: units = concept.get("units", {}).get("USD", [])
    except AttributeError: return []
    out, today = {}, utcnow().date()
    for f in units:
        if not isinstance(f, dict) or f.get("form") not in ("10-K", "10-K/A"): continue
        st, en, fl, val = parse_date(f.get("start")), parse_date(f.get("end")), parse_date(f.get("filed")), f.get("val")
        if not st or not en or not fl or cp.finite_float(val) is None or not 330 <= (en - st).days <= 385 or en > today or fl > today or not re.fullmatch(r"[\d-]{12,24}", str(f.get("accn", ""))): continue
        k, item = (st.isoformat(), en.isoformat()), {"start": st.isoformat(), "period_end": en.isoformat(), "filed": fl.isoformat(), "revenue": float(val), "accession": f["accn"], "form": f["form"]}
        if k not in out or item["filed"] > out[k]["filed"]: out[k] = item
    return sorted(out.values(), key=lambda x: (x["period_end"], x["filed"]), reverse=True)

def growth_pair(facts):
    gaap = facts.get("facts", {}).get("us-gaap", {})
    if not isinstance(gaap, dict): return None
    today = utcnow().date()
    for concept in REVENUE_CONCEPTS:
        if not isinstance(data := gaap.get(concept), dict): continue
        years = annual_observations(data)
        for lat in years:
            if lat["revenue"] <= 0 or (today - parse_date(lat["filed"])).days > 540: continue
            for old in years:
                if old["revenue"] > 0 and 340 <= (parse_date(lat["period_end"]) - parse_date(old["period_end"])).days <= 390 and old["filed"] <= lat["filed"]: return concept, lat, old
    return None

def net_margin(gaap, latest):
    if not isinstance(inc := gaap.get("NetIncomeLoss", {}), dict): return None
    lp = parse_date(latest["period_end"])
    return next((r["revenue"] / latest["revenue"] for r in annual_observations(inc) if abs((parse_date(r["period_end"]) - lp).days) <= 7), None)

clip = lambda x, a, b: max(a, min(b, x))

def financial_factors(revenue_new, revenue_old, margin):
    growth = (revenue_new / revenue_old) - 1
    factor = {"revenue_yoy": round(clip((growth + .40) / 1.10, 0, 1) * 100, 6), "revenue_scale": round(clip((math.log10(revenue_new) - 7) / 5, 0, 1) * 100, 6), **({"profit_margin": round(clip((margin + .20) / .60, 0, 1) * 100, 6)} if margin is not None and math.isfinite(margin) else {})}
    active = {k: v for k, v in factor.items() if k not in PRICE_FACTORS}; denom = sum(SCORE_WEIGHTS[k] for k in active)
    if denom <= 0: raise SourceFailure("NO_ELIGIBLE_FUNDAMENTAL_FACTORS")
    return round(sum(SCORE_WEIGHTS[k] * v for k, v in active.items()) / denom, 6), factor, sorted(set(SCORE_WEIGHTS) - set(active)), growth

def qualified_facts(doc, source_meta, ticker, cik):
    if not isinstance(doc, dict) or int(doc.get("cik", 0)) != int(cik): raise SourceFailure("SEC_CIK_MISMATCH")
    if (pair := growth_pair(doc)) is None: return None
    concept, lat, prior = pair; margin = net_margin(doc["facts"].get("us-gaap", {}), lat); score, factors, excluded, growth = financial_factors(lat["revenue"], prior["revenue"], margin)
    return {"ticker": ticker, "cik": cik, "revenue_concept": concept, "revenue_usd": lat["revenue"], "prior_revenue_usd": prior["revenue"], "revenue_yoy": round(growth, 8), "net_income_margin": round(margin, 8) if margin is not None else None, "period_end": lat["period_end"], "prior_period_end": prior["period_end"], "filed": lat["filed"], "accession": lat["accession"], "source_sha256": source_meta["sha256"], "source_acquired_at": source_meta["retrieved_at"], "score": score, "factor_scores": factors, "excluded_factors": excluded, "scoring_version": "SEC_CORE_V1_PRICE_EXCLUDED", "proxy_disclosure": "SEC_FUNDAMENTALS_PROXY_NOT_13F_OR_SERENITY_MODEL"}

def step_serenity_signals():
    ids = load_json(RUN / "identity.json"); qualified, unqual, modes = [], 0, {"PUBLIC_GET": 0, "VERIFIED_CACHE": 0}
    for obj in ids["selected"]:
        doc, meta = from_sec_json(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{obj['cik']:010d}.json", ttl_hours=12, allow_404=True)
        if doc is None: unqual += 1; continue
        modes[meta["fetch_mode"]] = modes.get(meta["fetch_mode"], 0) + 1
        if (fin := qualified_facts(doc, meta, obj["ticker"], obj["cik"])) is None: unqual += 1
        else: qualified.append(fin)
    if len(qualified) < 20: raise SourceFailure("SEC_QUALIFIED_FACTS_BELOW_TOP20")
    qualified.sort(key=lambda x: (-x["score"], x["ticker"]))
    obj = {"schema": "B32_SEC_FACTORS_V1", "generated": iso(), "source_count": len(ids["selected"]), "qualified_count": len(qualified), "unqualified_count": unqual, "fetch_modes": modes, "items": qualified}
    store_json(RUN / "fundamentals.json", obj)
    return {"status": "OK", "reason": "REAL_SEC_COMPANYFACTS", "count": len(qualified), "source_digest": sha(canon(obj)), "rights": "SEC_EDGAR_ALLOWED", "fetch_modes": modes}

step_revenue_consensus = lambda: {"status": "DEGRADED_OPTIONAL", "reason": "PAUSED_UNLICENSED_CONSENSUS", "rights": "NO_UNLICENSED_YAHOO_OR_ANALYST_SOURCE"}

def step_industry_rotation():
    facts, evidence = load_json(RUN / "fundamentals.json"), []
    for item in facts["items"][:min(26, len(facts["items"]))]:
        doc, meta = from_sec_json(f"https://data.sec.gov/submissions/CIK{item['cik']:010d}.json", ttl_hours=12)
        if int(doc.get("cik", 0)) != item["cik"]: raise SourceFailure("SEC_SUBMISSIONS_IDENTITY_MISMATCH")
        rec = doc.get("filings", {}).get("recent", {}); forms, filed, acc = rec.get("form", []), rec.get("filingDate", []), rec.get("accessionNumber", [])
        if not all(isinstance(x, list) for x in (forms, filed, acc)): raise SourceFailure("SEC_SUBMISSIONS_SCHEMA_INVALID")
        rows = [{"form": str(forms[i]), "filed": str(filed[i]), "accession": str(acc[i])} for i in range(min(len(forms), len(filed), len(acc), 80)) if str(forms[i]) in ("10-K", "10-Q", "8-K")]
        evidence.append({"ticker": item["ticker"], "cik": item["cik"], "sic_description": str(doc.get("sicDescription") or "UNKNOWN")[:120], "source_sha256": meta["sha256"], "source_acquired_at": meta["retrieved_at"], "recent_filings": rows})
    if len(evidence) < 20: raise SourceFailure("SEC_SUBMISSIONS_COVERAGE_INSUFFICIENT")
    obj = {"schema": "B32_SEC_INDUSTRY_FILINGS_V1", "retrieved_at": iso(), "items": evidence}; store_json(RUN / "filings.json", obj)
    return {"status": "OK", "reason": "SEC_SUBMISSIONS_INDUSTRY_ONLY", "count": len(evidence), "rights": "SEC_EDGAR_ALLOWED", "source_digest": sha(canon(obj))}

def step_company_reports():
    facts, fl, today = load_json(RUN / "fundamentals.json"), load_json(RUN / "filings.json"), utcnow().date()
    joined, eligible = {r["ticker"]: r for r in fl["items"]}, []
    for f in facts["items"]:
        it = joined.get(f["ticker"])
        if it is None or (today - parse_date(f["filed"])).days > 540: continue
        if not it["source_sha256"] or not f["source_sha256"]: raise SourceFailure("SEC_PROVENANCE_MISSING")
        if any(parse_date(x["filed"]) and (today - parse_date(x["filed"])).days <= 540 for x in it["recent_filings"]):
            eligible.append(dict(f, sic_description=it["sic_description"], submissions_sha256=it["source_sha256"]))
    if len(eligible) < 20: raise SourceFailure("SEC_REPORT_ELIGIBILITY_BELOW_20")
    store_json(RUN / "eligible.json", {"schema": "B32_ELIGIBLE_SEC_FILINGS_V1", "qualified_at": iso(), "items": eligible})
    return {"status": "OK", "reason": "SEC_FILED_REVENUE_WITH_SUBMISSIONS", "count": len(eligible), "rights": "SEC_EDGAR_ALLOWED"}

def step_leopold_13f():
    el = load_json(RUN / "eligible.json")
    if len(el["items"]) < 20: raise SourceFailure("SEC_PROXY_INSUFFICIENT")
    store_json(RUN / "leopold_proxy.json", {"schema": "B32_SEC_FUNDAMENTALS_PROXY_V1", "not_13f_holdings": True, "no_model_or_market_prices": True, "factor_semantics": "SEC filed revenue growth and optional margin"})
    return {"status": "OK", "reason": "SEC_FUNDAMENTALS_PROXY_NOT_13F", "count": len(el["items"]), "rights": "SEC_EDGAR_ALLOWED"}

def step_public_events():
    el, mapped = load_json(RUN / "eligible.json"), {r["ticker"]: r for r in load_json(RUN / "filings.json")["items"]}
    vetted = sum(any(f["form"] in ("10-K", "10-Q", "8-K") and parse_date(f["filed"]) for f in mapped[r["ticker"]]["recent_filings"]) for r in el["items"])
    if vetted < 20: raise SourceFailure("SEC_PUBLIC_EVENT_METADATA_INSUFFICIENT")
    return {"status": "OK", "reason": "SEC_FILING_METADATA_NO_PRESS_WIRE", "count": vetted, "rights": "SEC_EDGAR_ALLOWED"}

def step_guidance_release_check():
    store_json(RUN / "guidance-status.json", {"schema": "B32_GUIDANCE_DISCLOSURE_V1", "status": "GUIDANCE_NOT_VERIFIED", "wire_channel": "NOT_USED_PROHIBITED", "issuer_ir": "RIGHTS_UNCLEAR", "SEC_submissions": "USED_FOR_DATED_FILINGS_ONLY", "B30_sec_ir_contract_retained": True, "guidance_factor_in_score": False, "disclosure": "SEC filing metadata does not prove complete issuer press history."})
    return {"status": "DEGRADED_OPTIONAL", "reason": "GUIDANCE_NOT_VERIFIED", "rights": "SEC_ONLY_NO_IR_REPUBLICATION"}

def step_bottleneck_v3():
    rank = sorted(load_json(RUN / "eligible.json")["items"], key=lambda x: (-x["score"], -x["revenue_usd"], x["ticker"]))
    if len(rank) < 20: raise SourceFailure("SEC_ELIGIBLE_TOP20_BELOW_20")
    selected = [dict(it, rank=i, last_price=None, quote_date=None, price_state="NO_QUOTE", price_disclosure="No approved daily market price. Price terms excluded from scoring.", market_scope="US_NASDAQ_SUBSET_ONLY", swedish_market_state="PAUSED", swedish_disclosure="Stockholm identity and licensed quotes are not available.", current_fact_is_market_quote=False) for i, it in enumerate(rank[:20], 1)]
    order = [x["ticker"] for x in selected]
    manifest = {"schema": "B32_SEC_CORE_TOP20_V1", "computed_at": iso(), "qualification": "SEC_FACTS_ONLY_LOCAL_CANDIDATE_NOT_PUBLICATION_QUALIFIED", "published": False, "public_live_readback": False, "is_full_407_card_universe": False, "cohort_only": True, "price_status": "NO_QUOTE", "swedish_status": "PAUSED", "guidance_status": "GUIDANCE_NOT_VERIFIED", "price_factor_excluded": sorted(PRICE_FACTORS), "ranking_order_sha256": sha(canon(order)), "ranks": selected, "source_basis": "REAL_SEC_EDGAR_XBRL_AND_SUBMISSIONS", "rights": "ALLOWED_ONLY"}
    if len(set(order)) != 20: raise SourceFailure("NON_UNIQUE_TOP20")
    store_json(RUN / "top20-sec-core.json", manifest)
    return {"status": "OK", "reason": "FRESHLY_CALCULATED_REAL_SEC_20_ROWS", "count": 20, "source_digest": sha(canon(manifest)), "ranking_digest": manifest["ranking_order_sha256"], "rights": "ALLOWED_SEC_EDGAR_NOT_LIVE_PUBLISHED"}

def step_price_shards():
    top = load_json(RUN / "top20-sec-core.json")
    disc = {"schema": "B32_NO_QUOTE_V1", "generated_at": iso(), "source_rights": "NO_APPROVED_DAILY_QUOTES", "records": [{"ticker": r["ticker"], "last_price": None, "price_date": None, "status": "NO_QUOTE"} for r in top["ranks"]]}
    store_json(RUN / "prices-no-quote.json", disc)
    return {"status": "DEGRADED_OPTIONAL", "reason": "NO_QUOTE", "count": len(disc["records"]), "rights": "NO_APPROVED_MARKET_FEED"}

def step_market_observations():
    if len(load_json(RUN / "top20-sec-core.json")["ranks"]) != 20: raise SourceFailure("TOP20_PRESENTATION_MISSING")
    store_json(RUN / "market-disclosures.json", {"schema": "B32_MARKET_DISCLOSURE_V1", "generated_at": iso(), "price": "NO_QUOTE", "options": "PAUSED_NO_ALLOWED_DERIVATIVES_QUOTE", "swedish": "PAUSED", "guidance": "GUIDANCE_NOT_VERIFIED", "price_features_in_rank": False, "model_used": False})
    return {"status": "DEGRADED_OPTIONAL", "reason": "NO_QUOTE_SWEDISH_PAUSED", "count": 20, "rights": "ALLOWED_ONLY"}

HANDLERS = {n: globals()[f"step_{n}"] for n in STEPS_IN_ORDER}

def run_step(name):
    if name not in HANDLERS: print("B32_STEP UNKNOWN FAILED_REQUIRED"); return 2
    try:
        res = HANDLERS[name](); st = res.get("status")
        if st not in ("OK", "DEGRADED_OPTIONAL"): raise SourceFailure("INVALID_STEP_RESULT")
        if st == "DEGRADED_OPTIONAL" and name not in OPTIONAL: raise SourceFailure("REQUIRED_STEP_WOULD_DEGRADE")
        res.update({"step": name, "checked_at": iso(), "exit_code": 0}); store_json(STEPS / f"{name}.json", res)
        log(f"step={name} status={st} reason={res['reason']}"); print(f"B32_STEP {name} {st} {res['reason']}"); return 0
    except SourceFailure as e: reason = e.reason
    except Exception: reason = "UNEXPECTED_EXCEPTION"
    store_json(STEPS / f"{name}.json", {"step": name, "checked_at": iso(), "status": "FAILED_REQUIRED", "reason": reason, "exit_code": 1})
    log(f"step={name} status=FAILED_REQUIRED reason={reason}"); print(f"B32_STEP {name} FAILED_REQUIRED {reason}"); return 1

def verify_run():
    statuses = []
    for name in STEPS_IN_ORDER:
        st = load_json(STEPS / f"{name}.json")
        if st["step"] != name or st["exit_code"] != 0: raise SourceFailure("STEP_FAILURE_OR_MISSING")
        if st["status"] == "DEGRADED_OPTIONAL" and name not in OPTIONAL: raise SourceFailure("REQUIRED_STEP_DEGRADED")
        statuses.append(st)
    top = load_json(RUN / "top20-sec-core.json")
    if len(top["ranks"]) != 20: raise SourceFailure("TOP20_ROW_COUNT_MISMATCH")
    if sorted(r["rank"] for r in top["ranks"]) != list(range(1, 21)): raise SourceFailure("TOP20_RANK_INTEGRITY_MISMATCH")
    for r in top["ranks"]:
        if r["last_price"] is not None or r["quote_date"] is not None or r["price_state"] != "NO_QUOTE": raise SourceFailure("STALE_QUOTE_PRESENT")
        if not r["source_sha256"] or not parse_date(r["filed"]): raise SourceFailure("SOURCE_PROVENANCE_UNQUALIFIED")
        if any(k in r["factor_scores"] for k in PRICE_FACTORS): raise SourceFailure("PRICE_FACTOR_NOT_OMITTED")
    store_json(RUN / "verification.json", {"schema": "B32_LOCAL_OFFLINE_12STEP_RECEIPT_V1", "generated_at": iso(), "exit_code": 0, "step_count": len(statuses), "step_statuses": [{"step": x["step"], "status": x["status"], "reason": x["reason"]} for x in statuses], "top20_rows": len(top["ranks"]), "ranking_digest": top["ranking_order_sha256"], "top20_body_sha256": sha(canon(top)), "mode": "REAL_SEC_READ_OFFLINE_NO_MODEL", "production_write_count": 0, "not_publication_qualified": True})
    log("verification=OK steps=12 top20=20 remote_mutation=0"); print("B32_VERIFY OK steps=12 top20=20 optional_disclosed=yes"); return 0

def main(argv=None):
    ap = argparse.ArgumentParser(); ap.add_argument("command", choices=("step", "verify")); ap.add_argument("name", nargs="?")
    args = ap.parse_args(argv)
    if args.command == "step": return 2 if args.name is None else run_step(args.name)
    try: return verify_run()
    except SourceFailure as e: log("verification=FAILED reason=" + e.reason); print("B32_VERIFY FAILED " + e.reason); return 1

if __name__ == "__main__": sys.exit(main())
