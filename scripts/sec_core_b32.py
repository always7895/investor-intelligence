#!/usr/bin/env python3
"""V342 packaged SEC-core source adapter, installed-runtime local state and public GET only.

One step per invocation, compatible with the 12 immutable step names in
the B8.2 run_daily_data_refresh.ps1 orchestration function.
The receipt is written only inside scratch-B32-SEC/ with strict source provenance.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import math
import os
import re
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

SCRATCH = Path(__file__).resolve().parents[1]  # package/installed runtime root
RUN = SCRATCH / "data" / "v342-sec-core" / "run-data"
CACHE = RUN / "source-cache"
STEPS = RUN / "steps"
ALLOWED_HOSTS = frozenset(("data.sec.gov", "www.sec.gov", "www.nasdaqtrader.com"))
SEC_MAPPING = "https://www.sec.gov/files/company_tickers_exchange.json"
NASDAQ_DIRECTORY = "https://www.nasdaqtrader.com/dynamic/symdir/nasdaqlisted.txt"
STEPS_IN_ORDER = (
    "zh_names", "identity_shards", "serenity_signals", "revenue_consensus",
    "industry_rotation", "company_reports", "leopold_13f", "public_events",
    "guidance_release_check", "bottleneck_v3", "price_shards", "market_observations",
)
OPTIONAL = frozenset(("zh_names", "revenue_consensus", "guidance_release_check",
                      "price_shards", "market_observations"))
MIN_SOURCE_LISTINGS = 3000
FAIR_ACCESS_INTERVAL_S = 0.35  # sequential requests, <= 3/s, well below 10/s
MAX_SOURCE_BYTES = 12_000_000
FETCH_DELAY_LAST = 0.0
SCORE_WEIGHTS = {
    "revenue_yoy": 0.60,
    "profit_margin": 0.25,
    "revenue_scale": 0.15,
    "price_momentum": 0.20,
    "price_valuation": 0.15,
    "price_liquidity": 0.10,
}
PRICE_FACTORS = frozenset(("price_momentum", "price_valuation", "price_liquidity"))
REVENUE_CONCEPTS = (
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "Revenues",
    "SalesRevenueNet",
    "RevenueFromContractWithCustomerIncludingAssessedTax",
    "RevenueFromContractWithCustomerExcludingAssessedTaxNetOfTaxes",
    "RevenuesNetOfInterestExpense",
)
NOW_OVERRIDE = None

class SourceFailure(Exception):
    def __init__(self, reason):
        self.reason = reason
        super().__init__(reason)

def utcnow():
    return dt.datetime.now(dt.timezone.utc)

def iso():
    return utcnow().isoformat(timespec="seconds").replace("+00:00", "Z")

def parse_date(s):
    try:
        return dt.date.fromisoformat(s)
    except (ValueError, TypeError):
        return None

def sha(b):
    return hashlib.sha256(b).hexdigest()

def canon(x):
    return json.dumps(x, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")

def assert_scratch(path):
    resolved = Path(path).resolve()
    if resolved != SCRATCH and SCRATCH not in resolved.parents:
        raise SourceFailure("OUT_OF_SCRATCH_WRITE_REFUSED")
    return resolved

def store_json(path, obj):
    path = assert_scratch(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".partial")
    tmp.write_bytes(canon(obj) + b"\n")
    os.replace(tmp, path)

def load_json(path):
    path = Path(path)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, FileNotFoundError, UnicodeError):
        raise SourceFailure("REQUIRED_SCRATCH_INPUT_MISSING_OR_INVALID")

def log(message):
    p = assert_scratch(SCRATCH / "PROGRESS.log")
    # Callers supply fixed status codes only, not original HTTP errors or issuer names.
    with p.open("a", encoding="utf-8") as f:
        f.write(iso() + " B32 " + message + "\n")

def env_int(name, default, lo, hi):
    try:
        n = int(os.getenv(name, str(default)))
    except ValueError:
        raise SourceFailure("INVALID_SAMPLE_CONFIG")
    if not lo <= n <= hi:
        raise SourceFailure("INVALID_SAMPLE_CONFIG")
    return n

def declared_agent():
    # The operator already configured an SEC contact at the Windows user/process level.
    # We never persist, echo or include it in a failure message.
    ua = os.environ.get("SEC_CORE_USER_AGENT", "").strip()
    if not ua:
        contact = os.environ.get("SEC_CONTACT_EMAIL", "").strip()
        if contact and re.fullmatch(r"[^@\s\x00-\x1f]+@[^@\s\x00-\x1f]+\.[^@\s\x00-\x1f]+", contact):
            ua = "InvestorIntelligence-SEC-CORE/1.0 contact=" + contact
    if not ua or len(ua) > 260 or "\r" in ua or "\n" in ua or "@" not in ua:
        raise SourceFailure("SEC_DECLARED_CONTACT_NOT_CONFIGURED")
    return ua

class SameAllowedRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        assert_allowed_url(newurl)
        return super().redirect_request(request, fp, code, msg, headers, newurl)

def assert_allowed_url(url):
    u = urllib.parse.urlsplit(url)
    if u.scheme != "https" or u.hostname not in ALLOWED_HOSTS or u.username or u.password or u.port not in (None, 443):
        raise SourceFailure("SOURCE_RIGHTS_REFUSED")
    if u.fragment:
        raise SourceFailure("SOURCE_RIGHTS_REFUSED")

def fair_wait():
    global FETCH_DELAY_LAST
    interval = FAIR_ACCESS_INTERVAL_S
    delay = FETCH_DELAY_LAST + interval - time.monotonic()
    if delay > 0:
        time.sleep(delay)
    FETCH_DELAY_LAST = time.monotonic()

def source_get(url, *, ttl_hours=6, allow_404=False):
    """No POST, no model/proxy/challenge, cache integrity and acquisition UTC retained."""
    assert_allowed_url(url)
    # A scheduled hourly refresh cannot serve a 12-hour-old SEC acquisition as freshly checked.
    if not isinstance(ttl_hours, (int, float)) or not 0 <= ttl_hours <= 24:
        raise SourceFailure("INVALID_CACHE_TTL")
    ttl_hours = min(ttl_hours, 0.75)  # <=45 minutes; next hourly cycle must refetch.
    # Avoid automatic machine proxy/cookie injection when the operator has not allowed one.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), SameAllowedRedirect)
    key = sha(url.encode("utf-8"))
    CACHE.mkdir(parents=True, exist_ok=True)
    body_path = CACHE / (key + ".body")
    meta_path = CACHE / (key + ".meta.json")
    if body_path.exists() and meta_path.exists():
        try:
            meta = load_json(meta_path)
            body = body_path.read_bytes()
            cached_at = dt.datetime.fromisoformat(meta["retrieved_at"].replace("Z", "+00:00"))
            age = (utcnow() - cached_at).total_seconds()
            if (
                meta["source_url"] == url
                and meta["sha256"] == sha(body)
                and meta["status_code"] == 200
                and 0 <= age <= ttl_hours * 3600
            ):
                return body, {**meta, "fetch_mode": "VERIFIED_CACHE"}
        except (KeyError, ValueError, TypeError, OSError, SourceFailure):
            pass
    ua = declared_agent() if urllib.parse.urlsplit(url).hostname.endswith("sec.gov") else "InvestorIntelligence-B32/1.0 (public symbol directory)"
    headers = {"User-Agent": ua, "Accept": "application/json" if url.endswith(".json") else "text/plain",
               "Accept-Encoding": "identity"}
    req = urllib.request.Request(url, headers=headers, method="GET")
    fair_wait()
    try:
        with opener.open(req, timeout=17) as response:
            status = response.getcode()
            if status != 200:
                raise SourceFailure("PUBLIC_HTTP_UNEXPECTED_STATUS")
            body = response.read(MAX_SOURCE_BYTES + 1)
            if len(body) > MAX_SOURCE_BYTES:
                raise SourceFailure("PUBLIC_RESPONSE_TOO_LARGE")
            content_type = str(response.headers.get("Content-Type", ""))[:128]
    except urllib.error.HTTPError as e:
        if e.code == 404 and allow_404:
            return None, {"status_code": 404, "reason": "ISSUER_NO_SEC_XBRL", "source_url": url}
        if e.code == 403:
            raise SourceFailure("SEC_HTTP403_ACCESS_DENIED" if "sec.gov" in url else "PUBLIC_SOURCE_ACCESS_DENIED")
        if e.code == 429:
            raise SourceFailure("SEC_HTTP429_RATE_LIMITED" if "sec.gov" in url else "PUBLIC_SOURCE_RATE_LIMITED")
        raise SourceFailure("PUBLIC_HTTP_ERROR")
    except (urllib.error.URLError, TimeoutError, socket.timeout, OSError):
        raise SourceFailure("PUBLIC_NETWORK_UNAVAILABLE")
    meta = {"source_url": url, "retrieved_at": iso(), "status_code": 200, "sha256": sha(body),
            "content_type": content_type, "rights_class": "ALLOWED_NASDAQTRADER_NASDAQ_LISTED_ONLY" if "nasdaqtrader.com" in url else "ALLOWED_SEC_EDGAR"}
    assert_scratch(body_path).write_bytes(body)
    store_json(meta_path, meta)
    return body, {**meta, "fetch_mode": "PUBLIC_GET"}

def from_sec_json(url, *, ttl_hours=6, allow_404=False):
    b, meta = source_get(url, ttl_hours=ttl_hours, allow_404=allow_404)
    if b is None:
        return None, meta
    try:
        data = json.loads(b)
    except (UnicodeError, ValueError):
        raise SourceFailure("SEC_RESPONSE_MALFORMED")
    return data, meta

def parse_sec_mapping(doc):
    try:
        fields = doc["fields"]
        rows = doc["data"]
        if not {"cik", "ticker", "exchange"}.issubset(set(fields)):
            raise SourceFailure("SEC_TICKER_SCHEMA_MISMATCH")
        col = {f: fields.index(f) for f in ("cik", "ticker", "exchange", "name")}
        result = {}
        for row in rows:
            ticker = str(row[col["ticker"]]).upper().strip()
            cik = int(row[col["cik"]])
            venue = str(row[col["exchange"]]).strip()
            if 0 < cik < 10**10 and ticker and venue.lower() in ("nasdaq", "nasdaq global select", "nasdaq global market", "nasdaq capital market"):
                result[ticker] = {"ticker": ticker, "cik": cik, "exchange": venue}
        if len(rows) < 5000 or len(result) < 1500:
            raise SourceFailure("SEC_TICKER_COVERAGE_INSUFFICIENT")
        return result
    except (KeyError, TypeError, ValueError, IndexError) as e:
        raise SourceFailure("SEC_TICKER_SCHEMA_MISMATCH") from e

def parse_nasdaq_directory(body):
    try:
        s = body.decode("utf-8-sig", errors="strict").replace("\r\n", "\n")
    except UnicodeError:
        raise SourceFailure("NASDAQTRADER_DIRECTORY_INVALID")
    lines = [x for x in s.splitlines() if x and not x.startswith("File Creation Time")]
    if not lines:
        raise SourceFailure("NASDAQTRADER_DIRECTORY_INVALID")
    hdr = lines[0].split("|")
    needed = ("Symbol", "Security Name", "Market Category", "Test Issue", "ETF")
    if not all(c in hdr for c in needed):
        raise SourceFailure("NASDAQTRADER_DIRECTORY_INVALID")
    ix = {k: hdr.index(k) for k in needed}
    result = {}
    for line in lines[1:]:
        cells = line.split("|")
        if len(cells) < len(hdr):
            continue
        ticker = cells[ix["Symbol"]].upper().strip()
        name = cells[ix["Security Name"]].lower()
        if cells[ix["Test Issue"]] != "N" or cells[ix["ETF"]] != "N":
            continue
        if cells[ix["Market Category"]] not in ("Q", "G"):
            continue
        if not re.fullmatch(r"[A-Z]{2,5}", ticker):
            continue
        if any(t in name for t in ("warrant", "wts", "unit", "rights", "etf", "trust units", "acquisition corp")):
            continue
        result[ticker] = {"ticker": ticker, "market_category": cells[ix["Market Category"]]}
    if len(lines) < MIN_SOURCE_LISTINGS:
        raise SourceFailure("NASDAQTRADER_DIRECTORY_COVERAGE_INSUFFICIENT")
    return result, len(lines) - 1

def step_zh_names():
    return {"reason": "PAUSED_NON_SEC_REGION", "rights": "ALLOWED_ONLY_SCOPE_US_SEC", "status": "DEGRADED_OPTIONAL"}

def step_identity_shards():
    s, sm = from_sec_json(SEC_MAPPING)
    listing_bytes, lm = source_get(NASDAQ_DIRECTORY)
    mapping = parse_sec_mapping(s)
    listed, listing_count = parse_nasdaq_directory(listing_bytes)
    matches = [dict(v, **listed[t]) for t, v in mapping.items() if t in listed]
    if len(matches) < 1000:
        raise SourceFailure("ALLOWED_UNIVERSE_TOO_SMALL")
    # Stable unbiased bounded cohort. This is a sample, not the whole public US universe.
    seed = os.getenv("B32_COHORT_SEED", "B32-v1")
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,32}", seed):
        raise SourceFailure("INVALID_SAMPLE_CONFIG")
    limit = env_int("B32_COHORT_LIMIT", 72, 20, 240)
    matches.sort(key=lambda x: (sha((seed + ":" + x["ticker"]).encode("ascii")), x["ticker"]))
    selected = matches[:limit]
    if len(selected) < 20:
        raise SourceFailure("ALLOWED_UNIVERSE_TOO_SMALL")
    document = {"schema": "B32_SEC_IDENTITY_V1", "retrieved": iso(),
                "sec_mapping_sha256": sm["sha256"], "nasdaq_directory_sha256": lm["sha256"],
                "sec_mapping_observed_at": sm["retrieved_at"],
                "directory_observed_at": lm["retrieved_at"],
                "original_nasdaq_directory_count": listing_count, "joined_count": len(matches),
                "cohort_limit": limit, "cohort_seed": seed, "sampled_not_full_universe": True,
                "selected": selected}
    store_json(RUN / "identity.json", document)
    return {"status": "OK", "reason": "SEC_AND_NASDAQTRADER_VERIFIED", "count": len(selected),
            "rights": "SEC_EDGAR_AND_NASDAQTRADER_LISTED_ONLY", "source_digest": sha(canon(document))}

def annual_observations(concept):
    try:
        units = concept.get("units", {}).get("USD", [])
    except AttributeError:
        return []
    out = {}
    for f in units:
        if not isinstance(f, dict) or f.get("form") not in ("10-K", "10-K/A"):
            continue
        start = parse_date(f.get("start"))
        end = parse_date(f.get("end"))
        filed = parse_date(f.get("filed"))
        val = f.get("val")
        if not start or not end or not filed or not isinstance(val, (int, float)):
            continue
        if not 330 <= (end - start).days <= 385 or end > utcnow().date() or filed > utcnow().date():
            continue
        if not re.fullmatch(r"[\d-]{12,24}", str(f.get("accn", ""))):
            continue
        if not math.isfinite(val):
            continue
        k = (start.isoformat(), end.isoformat())
        item = {"start": start.isoformat(), "period_end": end.isoformat(), "filed": filed.isoformat(),
                "revenue": float(val), "accession": f["accn"], "form": f["form"]}
        if k not in out or item["filed"] > out[k]["filed"]:
            out[k] = item
    return sorted(out.values(), key=lambda f: (f["period_end"], f["filed"]), reverse=True)

def growth_pair(facts):
    gaap = facts.get("facts", {}).get("us-gaap", {})
    if not isinstance(gaap, dict):
        return None
    for concept in REVENUE_CONCEPTS:
        data = gaap.get(concept)
        if not isinstance(data, dict):
            continue
        years = annual_observations(data)
        for latest in years:
            if latest["revenue"] <= 0:
                continue
            if (utcnow().date() - parse_date(latest["filed"])).days > 540:
                continue
            for old in years:
                if old["revenue"] <= 0:
                    continue
                delta = (parse_date(latest["period_end"]) - parse_date(old["period_end"])).days
                if 340 <= delta <= 390 and old["filed"] <= latest["filed"]:
                    return concept, latest, old
    return None

def net_margin(gaap, latest):
    income = gaap.get("NetIncomeLoss", {})
    if not isinstance(income, dict):
        return None
    for inc in annual_observations(income):
        if abs((parse_date(inc["period_end"]) - parse_date(latest["period_end"])).days) <= 7:
            return inc["revenue"] / latest["revenue"]
    return None

def clip(x, a, b):
    return max(a, min(b, x))

def financial_factors(revenue_new, revenue_old, margin):
    growth = (revenue_new / revenue_old) - 1
    factor = {
        "revenue_yoy": round(clip((growth + .40) / 1.10, 0, 1) * 100, 6),
        "revenue_scale": round(clip((math.log10(revenue_new) - 7) / 5, 0, 1) * 100, 6),
    }
    if margin is not None and math.isfinite(margin):
        factor["profit_margin"] = round(clip((margin + .20) / .60, 0, 1) * 100, 6)
    # Price features never take a numeric value in the score.
    active = {k: v for k, v in factor.items() if k not in PRICE_FACTORS}
    denominator = sum(SCORE_WEIGHTS[k] for k in active)
    if denominator <= 0:
        raise SourceFailure("NO_ELIGIBLE_FUNDAMENTAL_FACTORS")
    score = sum(SCORE_WEIGHTS[k] * v for k, v in active.items()) / denominator
    excluded = sorted(set(SCORE_WEIGHTS) - set(active))
    return round(score, 6), factor, excluded, growth

def qualified_facts(doc, source_meta, ticker, cik):
    if not isinstance(doc, dict) or int(doc.get("cik", 0)) != int(cik):
        raise SourceFailure("SEC_CIK_MISMATCH")
    pair = growth_pair(doc)
    if pair is None:
        return None
    concept, latest, prior = pair
    margin = net_margin(doc["facts"].get("us-gaap", {}), latest)
    score, factors, excluded, growth = financial_factors(latest["revenue"], prior["revenue"], margin)
    return {"ticker": ticker, "cik": cik,
            "revenue_concept": concept, "revenue_usd": latest["revenue"],
            "prior_revenue_usd": prior["revenue"], "revenue_yoy": round(growth, 8),
            "net_income_margin": round(margin, 8) if margin is not None else None,
            "period_end": latest["period_end"], "prior_period_end": prior["period_end"],
            "filed": latest["filed"], "accession": latest["accession"],
            "source_sha256": source_meta["sha256"], "source_acquired_at": source_meta["retrieved_at"],
            "score": score, "factor_scores": factors, "excluded_factors": excluded,
            "scoring_version": "SEC_CORE_V1_PRICE_EXCLUDED",
            "proxy_disclosure": "SEC_FUNDAMENTALS_PROXY_NOT_13F_OR_SERENITY_MODEL"}

def step_serenity_signals():
    ids = load_json(RUN / "identity.json")
    qualified, unqualified = [], 0
    modes = {"PUBLIC_GET": 0, "VERIFIED_CACHE": 0}
    for obj in ids["selected"]:
        cik, ticker = obj["cik"], obj["ticker"]
        url = "https://data.sec.gov/api/xbrl/companyfacts/CIK%010d.json" % cik
        doc, meta = from_sec_json(url, ttl_hours=12, allow_404=True)
        if doc is None:
            unqualified += 1
            continue
        modes[meta["fetch_mode"]] = modes.get(meta["fetch_mode"], 0) + 1
        financial = qualified_facts(doc, meta, ticker, cik)
        if financial is None:
            unqualified += 1
            continue
        qualified.append(financial)
    if len(qualified) < 20:
        raise SourceFailure("SEC_QUALIFIED_FACTS_BELOW_TOP20")
    qualified.sort(key=lambda x: (-x["score"], x["ticker"]))
    obj = {"schema": "B32_SEC_FACTORS_V1", "generated": iso(),
           "source_count": len(ids["selected"]), "qualified_count": len(qualified),
           "unqualified_count": unqualified, "fetch_modes": modes, "items": qualified}
    store_json(RUN / "fundamentals.json", obj)
    return {"status": "OK", "reason": "REAL_SEC_COMPANYFACTS", "count": len(qualified),
            "source_digest": sha(canon(obj)), "rights": "SEC_EDGAR_ALLOWED", "fetch_modes": modes}

def step_revenue_consensus():
    return {"status": "DEGRADED_OPTIONAL", "reason": "PAUSED_UNLICENSED_CONSENSUS",
            "rights": "NO_UNLICENSED_YAHOO_OR_ANALYST_SOURCE"}

def step_industry_rotation():
    facts = load_json(RUN / "fundamentals.json")
    # SEC submissions supply dated filing/issuer industry. Never infer industry from ticker.
    selected = facts["items"][:min(26, len(facts["items"]))]
    evidence = []
    for item in selected:
        url = "https://data.sec.gov/submissions/CIK%010d.json" % item["cik"]
        doc, meta = from_sec_json(url, ttl_hours=12)
        if int(doc.get("cik", 0)) != item["cik"]:
            raise SourceFailure("SEC_SUBMISSIONS_IDENTITY_MISMATCH")
        recent = doc.get("filings", {}).get("recent", {})
        forms, filed, accessions = (recent.get("form", []), recent.get("filingDate", []), recent.get("accessionNumber", []))
        if not isinstance(forms, list) or not isinstance(filed, list) or not isinstance(accessions, list):
            raise SourceFailure("SEC_SUBMISSIONS_SCHEMA_INVALID")
        rows = [{"form": str(forms[i]), "filed": str(filed[i]), "accession": str(accessions[i])}
                for i in range(min(len(forms), len(filed), len(accessions), 80))
                if str(forms[i]) in ("10-K", "10-Q", "8-K")]
        evidence.append({"ticker": item["ticker"], "cik": item["cik"],
                         "sic_description": str(doc.get("sicDescription") or "UNKNOWN")[:120],
                         "source_sha256": meta["sha256"], "source_acquired_at": meta["retrieved_at"],
                         "recent_filings": rows})
    if len(evidence) < 20:
        raise SourceFailure("SEC_SUBMISSIONS_COVERAGE_INSUFFICIENT")
    obj = {"schema": "B32_SEC_INDUSTRY_FILINGS_V1", "retrieved_at": iso(), "items": evidence}
    store_json(RUN / "filings.json", obj)
    return {"status": "OK", "reason": "SEC_SUBMISSIONS_INDUSTRY_ONLY", "count": len(evidence),
            "rights": "SEC_EDGAR_ALLOWED", "source_digest": sha(canon(obj))}

def step_company_reports():
    facts = load_json(RUN / "fundamentals.json")
    fl = load_json(RUN / "filings.json")
    joined = {r["ticker"]: r for r in fl["items"]}
    eligible = []
    for f in facts["items"]:
        item = joined.get(f["ticker"])
        if item is None:
            continue
        if (utcnow().date() - parse_date(f["filed"])).days > 540:
            continue
        if not item["source_sha256"] or not f["source_sha256"]:
            raise SourceFailure("SEC_PROVENANCE_MISSING")
        if not any(parse_date(x["filed"]) and
                   (utcnow().date()-parse_date(x["filed"])).days <= 540
                   for x in item["recent_filings"]):
            continue
        eligible.append(dict(f, sic_description=item["sic_description"],
                             submissions_sha256=item["source_sha256"]))
    if len(eligible) < 20:
        raise SourceFailure("SEC_REPORT_ELIGIBILITY_BELOW_20")
    store_json(RUN / "eligible.json", {"schema": "B32_ELIGIBLE_SEC_FILINGS_V1",
                                       "qualified_at": iso(), "items": eligible})
    return {"status": "OK", "reason": "SEC_FILED_REVENUE_WITH_SUBMISSIONS",
            "count": len(eligible), "rights": "SEC_EDGAR_ALLOWED"}

def step_leopold_13f():
    eligible = load_json(RUN / "eligible.json")
    if len(eligible["items"]) < 20:
        raise SourceFailure("SEC_PROXY_INSUFFICIENT")
    # Explicitly a new SEC quality proxy; no imported 13F ownership.
    store_json(RUN / "leopold_proxy.json", {"schema": "B32_SEC_FUNDAMENTALS_PROXY_V1",
               "not_13f_holdings": True, "no_model_or_market_prices": True,
               "factor_semantics": "SEC filed revenue growth and optional margin"})
    return {"status": "OK", "reason": "SEC_FUNDAMENTALS_PROXY_NOT_13F",
            "count": len(eligible["items"]), "rights": "SEC_EDGAR_ALLOWED"}

def step_public_events():
    eligible = load_json(RUN / "eligible.json")
    fl = load_json(RUN / "filings.json")
    mapped = {r["ticker"]: r for r in fl["items"]}
    vetted = 0
    for r in eligible["items"]:
        filings = mapped[r["ticker"]]["recent_filings"]
        if any(f["form"] in ("10-K", "10-Q", "8-K") and parse_date(f["filed"])
               for f in filings):
            vetted += 1
    if vetted < 20:
        raise SourceFailure("SEC_PUBLIC_EVENT_METADATA_INSUFFICIENT")
    return {"status": "OK", "reason": "SEC_FILING_METADATA_NO_PRESS_WIRE",
            "count": vetted, "rights": "SEC_EDGAR_ALLOWED"}

def step_guidance_release_check():
    # B30 typed-403 SEC+issuer IR reconciliation is preserved in the staged source,
    # but B31 did not approve generic issuer IR. Thus guidance cannot be certified.
    # This explicitly optional guidance product channel is not a forged clearance.
    store_json(RUN / "guidance-status.json", {
        "schema": "B32_GUIDANCE_DISCLOSURE_V1", "status": "GUIDANCE_NOT_VERIFIED",
        "wire_channel": "NOT_USED_PROHIBITED", "issuer_ir": "RIGHTS_UNCLEAR",
        "SEC_submissions": "USED_FOR_DATED_FILINGS_ONLY",
        "B30_sec_ir_contract_retained": True, "guidance_factor_in_score": False,
        "disclosure": "SEC filing metadata does not prove complete issuer press history."})
    return {"status": "DEGRADED_OPTIONAL", "reason": "GUIDANCE_NOT_VERIFIED",
            "rights": "SEC_ONLY_NO_IR_REPUBLICATION"}

def step_bottleneck_v3():
    eligible = load_json(RUN / "eligible.json")
    # Price features truly absent, not zero-valued; score already renormalized.
    rank = sorted(eligible["items"], key=lambda x: (-x["score"], -x["revenue_usd"], x["ticker"]))
    if len(rank) < 20:
        raise SourceFailure("SEC_ELIGIBLE_TOP20_BELOW_20")
    selected = []
    for i, item in enumerate(rank[:20], 1):
        entry = dict(item)
        entry.update({"rank": i, "last_price": None, "quote_date": None,
                      "price_state": "NO_QUOTE",
                      "price_disclosure": "No approved daily market price. Price terms excluded from scoring.",
                      "market_scope": "US_NASDAQ_SUBSET_ONLY",
                      "swedish_market_state": "PAUSED",
                      "swedish_disclosure": "Stockholm identity and licensed quotes are not available.",
                      "current_fact_is_market_quote": False})
        selected.append(entry)
    order = [x["ticker"] for x in selected]
    manifest = {
        "schema": "B32_SEC_CORE_TOP20_V1",
        "computed_at": iso(), "qualification": "SEC_FACTS_ONLY_LOCAL_CANDIDATE_NOT_PUBLICATION_QUALIFIED",
        "published": False, "public_live_readback": False,
        "is_full_407_card_universe": False, "cohort_only": True,
        "price_status": "NO_QUOTE", "swedish_status": "PAUSED",
        "guidance_status": "GUIDANCE_NOT_VERIFIED",
        "price_factor_excluded": sorted(PRICE_FACTORS),
        "ranking_order_sha256": sha(canon(order)), "ranks": selected,
        "source_basis": "REAL_SEC_EDGAR_XBRL_AND_SUBMISSIONS",
        "rights": "ALLOWED_ONLY"
    }
    if len({x["ticker"] for x in selected}) != 20:
        raise SourceFailure("NON_UNIQUE_TOP20")
    store_json(RUN / "top20-sec-core.json", manifest)
    return {"status": "OK", "reason": "FRESHLY_CALCULATED_REAL_SEC_20_ROWS",
            "count": 20, "source_digest": sha(canon(manifest)), "ranking_digest": manifest["ranking_order_sha256"],
            "rights": "ALLOWED_SEC_EDGAR_NOT_LIVE_PUBLISHED"}

def step_price_shards():
    top = load_json(RUN / "top20-sec-core.json")
    disclosure = {"schema": "B32_NO_QUOTE_V1", "generated_at": iso(),
                  "source_rights": "NO_APPROVED_DAILY_QUOTES",
                  "records": [{"ticker": row["ticker"], "last_price": None, "price_date": None,
                               "status": "NO_QUOTE"} for row in top["ranks"]]}
    store_json(RUN / "prices-no-quote.json", disclosure)
    return {"status": "DEGRADED_OPTIONAL", "reason": "NO_QUOTE",
            "count": len(disclosure["records"]), "rights": "NO_APPROVED_MARKET_FEED"}

def step_market_observations():
    top = load_json(RUN / "top20-sec-core.json")
    if len(top["ranks"]) != 20:
        raise SourceFailure("TOP20_PRESENTATION_MISSING")
    disclosure = {"schema": "B32_MARKET_DISCLOSURE_V1", "generated_at": iso(),
                  "price": "NO_QUOTE", "options": "PAUSED_NO_ALLOWED_DERIVATIVES_QUOTE",
                  "swedish": "PAUSED", "guidance": "GUIDANCE_NOT_VERIFIED",
                  "price_features_in_rank": False, "model_used": False}
    store_json(RUN / "market-disclosures.json", disclosure)
    return {"status": "DEGRADED_OPTIONAL", "reason": "NO_QUOTE_SWEDISH_PAUSED",
            "count": 20, "rights": "ALLOWED_ONLY"}

HANDLERS = {
    "zh_names": step_zh_names,
    "identity_shards": step_identity_shards,
    "serenity_signals": step_serenity_signals,
    "revenue_consensus": step_revenue_consensus,
    "industry_rotation": step_industry_rotation,
    "company_reports": step_company_reports,
    "leopold_13f": step_leopold_13f,
    "public_events": step_public_events,
    "guidance_release_check": step_guidance_release_check,
    "bottleneck_v3": step_bottleneck_v3,
    "price_shards": step_price_shards,
    "market_observations": step_market_observations,
}

def run_step(name):
    if name not in HANDLERS:
        print("B32_STEP UNKNOWN FAILED_REQUIRED")
        return 2
    try:
        result = HANDLERS[name]()
        status = result.get("status")
        if status not in ("OK", "DEGRADED_OPTIONAL"):
            raise SourceFailure("INVALID_STEP_RESULT")
        if status == "DEGRADED_OPTIONAL" and name not in OPTIONAL:
            raise SourceFailure("REQUIRED_STEP_WOULD_DEGRADE")
        result.update({"step": name, "checked_at": iso(), "exit_code": 0})
        store_json(STEPS / (name + ".json"), result)
        log("step=" + name + " status=" + status + " reason=" + result["reason"])
        print("B32_STEP " + name + " " + status + " " + result["reason"])
        return 0
    except SourceFailure as e:
        reason = e.reason
    except Exception:
        # Never echo original HTTP / user agent / Windows path / issuer source payload.
        reason = "UNEXPECTED_EXCEPTION"
    failure = {"step": name, "checked_at": iso(), "status": "FAILED_REQUIRED",
               "reason": reason, "exit_code": 1}
    store_json(STEPS / (name + ".json"), failure)
    log("step=" + name + " status=FAILED_REQUIRED reason=" + reason)
    print("B32_STEP " + name + " FAILED_REQUIRED " + reason)
    return 1

def verify_run():
    statuses = []
    for name in STEPS_IN_ORDER:
        status = load_json(STEPS / (name + ".json"))
        if status["step"] != name or status["exit_code"] != 0:
            raise SourceFailure("STEP_FAILURE_OR_MISSING")
        if status["status"] == "DEGRADED_OPTIONAL" and name not in OPTIONAL:
            raise SourceFailure("REQUIRED_STEP_DEGRADED")
        statuses.append(status)
    top = load_json(RUN / "top20-sec-core.json")
    if len(top["ranks"]) != 20:
        raise SourceFailure("TOP20_ROW_COUNT_MISMATCH")
    if sorted(r["rank"] for r in top["ranks"]) != list(range(1, 21)):
        raise SourceFailure("TOP20_RANK_INTEGRITY_MISMATCH")
    for row in top["ranks"]:
        if row["last_price"] is not None or row["quote_date"] is not None or row["price_state"] != "NO_QUOTE":
            raise SourceFailure("STALE_QUOTE_PRESENT")
        if not row["source_sha256"] or not parse_date(row["filed"]):
            raise SourceFailure("SOURCE_PROVENANCE_UNQUALIFIED")
        if any(k in row["factor_scores"] for k in PRICE_FACTORS):
            raise SourceFailure("PRICE_FACTOR_NOT_OMITTED")
    receipt = {"schema": "B32_LOCAL_OFFLINE_12STEP_RECEIPT_V1",
               "generated_at": iso(), "exit_code": 0,
               "step_count": len(statuses), "step_statuses": [{"step": x["step"], "status": x["status"],
                            "reason": x["reason"]} for x in statuses],
               "top20_rows": len(top["ranks"]), "ranking_digest": top["ranking_order_sha256"],
               "top20_body_sha256": sha(canon(top)), "mode": "REAL_SEC_READ_OFFLINE_NO_MODEL",
               "production_write_count": 0, "not_publication_qualified": True}
    store_json(RUN / "verification.json", receipt)
    log("verification=OK steps=12 top20=20 remote_mutation=0")
    print("B32_VERIFY OK steps=12 top20=20 optional_disclosed=yes")
    return 0

def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("step", "verify"))
    parser.add_argument("name", nargs="?")
    args = parser.parse_args(argv)
    if args.command == "step":
        if args.name is None:
            return 2
        return run_step(args.name)
    try:
        return verify_run()
    except SourceFailure as e:
        log("verification=FAILED reason=" + e.reason)
        print("B32_VERIFY FAILED " + e.reason)
        return 1

if __name__ == "__main__":
    sys.exit(main())
