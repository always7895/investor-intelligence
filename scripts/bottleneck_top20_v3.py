#!/usr/bin/env python3
"""Bottleneck-explosion Top20 v3 and the Leopold-led industry ranking."""
from __future__ import annotations

import argparse, hashlib, html, json, math, re, statistics, sys, time, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterable
import nasdaq_open
from serenity_signals import source_input_sha256 as serenity_source_sha256

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import core_primitives as cp  # noqa: E402
import corporate_actions  # noqa: E402
import distribution_adjusted_returns  # noqa: E402
import listing_lineage  # noqa: E402
import official_quarterly_revenue  # noqa: E402
import public_event_research  # noqa: E402
import ranking_write_policy  # noqa: E402
import revenue_trend  # noqa: E402
import validated_rule_engine  # noqa: E402

LAYERS, KOREA_ORDERS, KOREA_FUNDAMENTALS = ROOT / "config" / "bottleneck-layers-v3.json", ROOT / "config" / "korea-ir-orders-v1.json", ROOT / "config" / "korea-ir-fundamentals-v1.json"
SERENITY, LEOPOLD, TICKERS = ROOT / "data" / "cache" / "serenity_signals_latest.json", ROOT / "data" / "cache" / "leopold_positions_latest.json", ROOT / "data" / "cache" / "v21" / "company_tickers_exchange.json"
CACHE, OUTPUT, CISION_CACHE = ROOT / "data" / "cache" / "v3", ROOT / "data" / "cache" / "bottleneck_top20_v3.json", ROOT / "data" / "cache" / "cision_interim_revenue.json"
DISTRIBUTION_EVIDENCE = ROOT / "data" / "cache" / "distribution_return_evidence_latest.json"
COMPANYFACTS = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
EFTS = "https://efts.sec.gov/LATEST/search-index?q={query}&dateRange=custom&startdt={start}&enddt={end}"
REVENUE_TAGS = [("us-gaap", "Revenues"), ("us-gaap", "RevenueFromContractWithCustomerExcludingAssessedTax"),
                ("us-gaap", "RevenueFromContractWithCustomerIncludingAssessedTax"), ("us-gaap", "SalesRevenueNet"), ("ifrs-full", "Revenue")]
GROSS_TAGS, COST_TAGS, RPO_TAGS, SHARES_TAGS = [("us-gaap", "GrossProfit"), ("ifrs-full", "GrossProfit")], [("us-gaap", "CostOfRevenue"), ("us-gaap", "CostOfGoodsAndServicesSold"), ("ifrs-full", "CostOfSales")], [("us-gaap", "RevenueRemainingPerformanceObligation")], [("dei", "EntityCommonStockSharesOutstanding")]
DILUTED_SHARES_TAG = ("us-gaap", "WeightedAverageNumberOfDilutedSharesOutstanding")
DEI_COVER_MAX_LAG_DAYS, SERENITY_LEAD_LIMIT, TOP_N, MAX_PER_LAYER, EXPLOSION_CAP_USD = 105, 80, 20, 5, 10e9
NASDAQ_ANALYST = "https://api.nasdaq.com/api/analyst/{symbol}/{kind}"
TAIWAN_MONTHLY_REVENUE = {"TW": ("TWSE", "https://openapi.twse.com.tw/v1/opendata/t187ap05_L"), "TWO": ("TPEX", "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap05_O")}
CISION_ISSUERS, CISION_RSS, CISION_RSS_MIN_HOURS, CISION_PARSER_VERSION = {"SIVE.ST": "sivers-semiconductors"}, "https://news.cision.com/{slug}/rss/releases", 20, 5
_REPORT_TITLE = re.compile(r"\binterim report\b|\byear-end report\b|\breports?\s+Q[1-4]\s+20\d{2}\s+results\b", re.I)
_NET_SALES = re.compile(r"Net sales (?:amounted to|of|was|were|totalled|totaled)\s+SEK\s*(\d[\d,]*(?:\.\d+)?)\s*(?:m|million|MSEK)\b\s*\((\d[\d,]*(?:\.\d+)?)\)", re.I)
_ORDINAL = {"first": "1", "second": "2", "third": "3", "fourth": "4"}
_MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"]
_MONTH = "(" + "|".join(m.capitalize() for m in _MONTHS) + ")"
_PERIOD_LABEL = re.compile(rf"\b(first|second|third|fourth) quarter(?: of)?,?(?: (20\d\d))?\b|\bQ([1-4])(?:\s+(20\d\d))?\b|\b{_MONTH}\s*[-\u2013\u2014]\s*{_MONTH}(?:,?\s+(20\d\d))?\b|full[- ]year|twelve months|\b(?:six|nine|12|6|9)[- ]months?\b|first half|year[- ]to[- ]date|\bH1\b|\b9M\b", re.I)
_BLOCK_TAG = re.compile(r"</?(?:h[1-6]|p|li|div|br|tr|td|th|ul|ol|table|section|article|header|footer)\b[^>]*>", re.I)
DEFAULT_CHAIN_WEIGHTS, CHAIN_WEIGHT_FALLBACK = {1: 1.0, 2: 1.0, 3: 0.85, 4: 0.9, 5: 0.8, 6: 0.6, 7: 0.5}, 0.6
FUND_WEIGHT_CAP, FUND_LEAD_MAX, STALE_13F_DAYS, TRIM_FACTOR, HEDGE_FACTOR, TRIM_CUT, HEDGE_RATIO = 0.30, 0.3, 200, 0.5, 0.75, 0.5, 0.5
MIRROR_FRESH_HOURS, MIRROR_STALE_DAYS = 72, 14

def utc_now() -> datetime: return cp.utc_now(floor_sec=True)
def iso(moment: datetime) -> str: return cp.utc_iso(moment)
def load_json(path: Path) -> Any: return json.loads(path.read_bytes().decode("utf-8"))
def clip(value: float | None, low: float, high: float) -> float: return 0.0 if value is None or not math.isfinite(value) else max(0.0, min(1.0, (value - low) / (high - low)))

def sec_fetch_factory() -> Callable[[str], bytes]:
    from sec_contact_headers import sec_identity_headers
    hdrs = sec_identity_headers()
    def fetch(url: str) -> bytes:
        time.sleep(0.15)
        with urllib.request.urlopen(urllib.request.Request(url, headers=hdrs), timeout=90) as r: return r.read()
    return fetch

def cik_index(captured=None) -> dict[str, int]:
    return {sym: cik for cik, sym, _, _ in cp.iter_sec_tickers(load_json(captured.operand("tickers") if captured else TICKERS))}

def companyfacts(cik: int, fetch: Callable[[str], bytes] | None, max_age_hours: float = 20, *, captured=None) -> dict[str, Any] | None:
    if captured is not None:
        it = captured.operand(f"facts/CIK{cik:010d}")
        return load_json(it) if it.exists() else None
    path = CACHE / "companyfacts" / f"CIK{cik:010d}.json"
    if path.exists() and time.time() - path.stat().st_mtime < max_age_hours * 3600: return load_json(path)
    if fetch is None: return load_json(path) if path.exists() else None
    try: raw = fetch(COMPANYFACTS.format(cik=cik))
    except Exception: return load_json(path) if path.exists() else None
    path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(raw); return json.loads(raw.decode("utf-8"))

_fact_revision_key, _fact_operand, _valid_filed_fact, _latest_facts = cp.fact_revision_key, cp.fact_operand, cp.valid_filed_fact, cp.latest_facts
_canonical_day, _near = cp.canonical_day, cp.near_period
_iso_end = lambda row: _canonical_day(row.get("end"))

def _quarter_series(facts: dict[str, Any], tags: list[tuple[str, str]]) -> tuple[str | None, dict[str, dict[str, Any]]]:
    found, (lo, hi) = [], revenue_trend.Q4_NEIGHBOUR_BOUNDS
    for taxonomy, tag in tags:
        for unit, rows in facts.get("facts", {}).get(taxonomy, {}).get(tag, {}).get("units", {}).items():
            series, six_m, nine_m, annual, conflicted = cp.scan_unit_quarter_buckets(rows, unit)
            series.update(cp.derive_q4_candidates(series, annual, nine_m, conflicted, unit))
            for q1_end, q1_row in cp.derive_q1_candidates(series, six_m, conflicted, unit).items():
                if (val := q1_row["val"]) <= 0: continue
                prev = _near(series, q1_end, 91)
                q2 = next((r for r in series.values() if not r.get("derived") and r.get("start") == (date.fromisoformat(q1_end) + timedelta(days=1)).isoformat()), None)
                nbs = [v for v in (prev["val"] if prev else None, q2["val"] if q2 else None) if v is not None and v > 0]
                if not nbs or any(lo * nb <= val <= hi * nb for nb in nbs): series[q1_end] = q1_row
            if len(series) >= 5: found.append((f"{taxonomy}:{tag}", unit, series))
    if not found: return None, {}
    floor = (date.fromisoformat(max(max(s) for _, _, s in found)) - timedelta(days=100)).isoformat()
    pool = [(nm, u, s) for nm, u, s in found if max(s) >= floor]
    contig = lambda s, u: bool(revenue_trend.quarters_of({e: r["val"] for e, r in s.items() if r.get("unit") == u}, max(s)))
    nm, _, ser = max(pool, key=lambda it: (it[1] == "USD", contig(it[2], it[1]), cp.ttm_sum(it[2]) or 0.0, -found.index(it)))
    return nm, ser

def _instant_series(facts: dict[str, Any], tags: list[tuple[str, str]]) -> tuple[str | None, list[dict[str, Any]]]:
    for tax, tag in tags:
        for unit, rows in facts.get("facts", {}).get(tax, {}).get(tag, {}).get("units", {}).items():
            conflicted: set[str] = set()
            by_end = {r["end"]: r for r in _latest_facts(rows, duration=False, conflicted_ends=conflicted)}
            for r in rows:
                if not isinstance(r, dict) or not _iso_end(r) or r.get("filed") is not None or r["end"] in conflicted or (v := cp.finite_float(r.get("val"))) is None:
                    continue
                prev = by_end.get(r["end"])
                if prev is not None and prev["filed"] is not None: continue
                und = {**r, "filed": None}
                if prev is not None and prev["val"] != v: del by_end[r["end"]]; conflicted.add(r["end"])
                else: by_end[r["end"]] = max(prev, und, key=_fact_revision_key) if prev else und
            if by_end: return f"{tax}:{tag}", [{**by_end[e], "unit": unit} for e in sorted(by_end)]
    return None, []

def _shares_yoy(current: Any, prior: Any) -> float | None:
    y = cp.yoy_ratio(current, prior)
    return y if y is not None and -0.5 < y < 5.0 else None

def sec_fundamentals(ticker: str, cik: int, facts: dict[str, Any]) -> dict[str, Any] | None:
    tag, revenue = _quarter_series(facts, REVENUE_TAGS)
    if not revenue: return None
    latest = max(revenue); cur, yago = revenue[latest], _near(revenue, latest, 364)
    if not yago or not yago["val"]: return None
    prev = _near(revenue, latest, 91); pyago = _near(revenue, prev["end"], 364) if prev else None
    yoy, yoy_prev = cur["val"] / yago["val"] - 1, (prev["val"] / pyago["val"] - 1 if prev and pyago and pyago["val"] else None)
    _, gross = _quarter_series(facts, GROSS_TAGS); _, cost = _quarter_series(facts, COST_TAGS)
    margin = lambda end: cp.gross_margin_from(revenue[end]["val"], gross[end]["val"] if end in gross else None, cost[end]["val"] if end in cost else None) if end and end in revenue else None
    gm, gm_prior = margin(latest), margin(yago.get("end"))
    _, rpo = _instant_series(facts, RPO_TAGS); rpo_yoy = rpo_prior = None
    if len(rpo) >= 2 and (ear := [r for r in rpo if abs((date.fromisoformat(rpo[-1]["end"]) - date.fromisoformat(r["end"])).days - 365) <= 45]) and ear[-1]["val"]:
        rpo_yoy, rpo_prior = rpo[-1]["val"] / ear[-1]["val"] - 1, ear[-1]
    shares = []
    for tax, st in SHARES_TAGS:
        for unit, rows in facts.get("facts", {}).get(tax, {}).get(st, {}).get("units", {}).items():
            be: dict[str, dict[str, Any]] = {}
            for r in rows:
                try:
                    if not _canonical_day(r["end"]) or r.get("val") is None: continue
                except (KeyError, TypeError): continue
                if (ps := be.get(r["end"])) is None or str(r.get("filed", "")) >= str(ps.get("filed", "")): be[r["end"]] = {**r, "unit": unit}
            if be: shares = [be[e] for e in sorted(be)]; break
        if shares: break
    shares_yoy, shares_basis = None, None
    if cover := [r for r in shares if 0 <= (date.fromisoformat(r["end"]) - date.fromisoformat(latest)).days <= DEI_COVER_MAX_LAG_DAYS]:
        last = cover[0]
        if ear := [r for r in shares if 300 <= (date.fromisoformat(last["end"]) - date.fromisoformat(r["end"])).days <= 430]:
            prior = min(ear, key=lambda r: abs((date.fromisoformat(last["end"]) - date.fromisoformat(r["end"])).days - 365))
            if (shares_yoy := _shares_yoy(last["val"], prior["val"])) is not None: shares_basis = "OUTSTANDING"
    if shares_basis is None:
        dil: dict[str, Any] = {}
        for urows in facts.get("facts", {}).get(DILUTED_SHARES_TAG[0], {}).get(DILUTED_SHARES_TAG[1], {}).get("units", {}).values():
            for r in urows:
                try:
                    if not (_canonical_day(r["end"]) and _canonical_day(r.get("start"))) or r.get("val") is None or not 80 <= (date.fromisoformat(r["end"]) - date.fromisoformat(r["start"])).days <= 100: continue
                except (KeyError, TypeError, ValueError): continue
                if (pr := dil.get(r["end"])) is None or str(r.get("filed", "")) >= str(pr.get("filed", "")): dil[r["end"]] = r
        tgt = date.fromisoformat(latest) - timedelta(days=365)
        if latest in dil and (cands := [e for e in dil if e != latest and abs((date.fromisoformat(e) - tgt).days) <= 20]):
            if (shares_yoy := _shares_yoy(dil[latest]["val"], dil[min(cands, key=lambda e: abs((date.fromisoformat(e) - tgt).days))]["val"])) is not None:
                shares_basis = "DILUTED_WEIGHTED_AVERAGE"
    tqs = revenue_trend.quarters_of({e: r["val"] for e, r in revenue.items() if r.get("unit") == cur["unit"]}, latest)
    return {"source": "SEC EDGAR XBRL companyfacts", "source_url": COMPANYFACTS.format(cik=cik), "revenue_tag": tag,
            "quarter": cur.get("fp"), "quarter_end": cur.get("end"), "filed": cur.get("filed"), "form": cur.get("form"),
            "revenue": cur["val"], "revenue_unit": cur["unit"], "revenue_yoy": yoy, "revenue_yoy_prev": yoy_prev,
            "revenue_operands": cur.get("operands", [_fact_operand(cur, cur["unit"])]), "gross_margin": gm,
            "gross_margin_change": (gm - gm_prior) if gm is not None and gm_prior is not None else None,
            "rpo_yoy": rpo_yoy, "shares_yoy": shares_yoy, "shares_basis": shares_basis,
            "rpo": rpo[-1]["val"] if rpo else None, "rpo_unit": rpo[-1]["unit"] if rpo else None, "rpo_end": rpo[-1]["end"] if rpo else None,
            "rpo_filed": rpo[-1]["filed"] if rpo else None, "rpo_prior_filed": rpo_prior["filed"] if rpo_prior else None,
            "rpo_prior": rpo_prior["val"] if rpo_prior else None, "rpo_prior_end": rpo_prior["end"] if rpo_prior else None,
            **({"revenue_quarters": tqs} if tqs else {})}

def _finite(value: Any) -> float | None: return cp.finite_float(value, allow_str=True)
def analyst_number(value):
    try: return None if isinstance(value, bool) else _finite(value)
    except OverflowError: return None

def _analyst_outlook(symbol, price, r0, r1, rn, e0, e1, en, target, tn, asof):
    cnt = lambda v: int(n) if (n := _finite(v) if not isinstance(v, bool) else None) is not None and n > 0 and n == int(n) else None
    rn, en, tn = cnt(rn), cnt(en), cnt(tn); pos = lambda x: x is not None and math.isfinite(x) and x > 0
    rg = _finite(r1 / r0 - 1) if pos(r0) and pos(r1) else None
    if en is None: e0 = e1 = None
    eg = _finite(e1 / e0 - 1) if pos(e0) and pos(e1) else None
    if not pos(target) or tn is None: target = tn = None
    upside = _finite(target / price - 1) if target is not None and pos(price) else None
    if rg is None and e1 is None and target is None: return None
    return {"source": "Yahoo Finance analyst estimates (unofficial)", "source_url": f"https://finance.yahoo.com/quote/{symbol}/analysis", "asof": asof,
            "revenue_fy0": r0, "revenue_fy1": r1, "revenue_growth": rg, "revenue_analysts": rn, "eps_fy0": e0, "eps_fy1": e1, "eps_growth": eg, "eps_analysts": en,
            "target_mean": target, "target_analysts": tn, "price": price, "target_upside": upside}

def yahoo_consensus(ticker: Any, symbol: str, price: float | None, info: dict[str, Any] | None, *, as_of: datetime | None = None) -> dict[str, Any] | None:
    def pair(field):
        try:
            fr = getattr(ticker, field)
            row = lambda p: (None, None) if fr is None or getattr(fr, "empty", True) or p not in fr.index else (analyst_number(fr.loc[p].get("avg")), analyst_number(fr.loc[p].get("numberOfAnalysts")))
            return row("0y")[0], *row("+1y")
        except Exception: return None, None, None
    r0, r1, rn = pair("revenue_estimate"); e0, e1, en = pair("earnings_estimate"); info = info or {}
    return _analyst_outlook(symbol, price, r0, r1, rn, e0, e1, en, analyst_number(info.get("targetMeanPrice")), analyst_number(info.get("numberOfAnalystOpinions")), (as_of or utc_now()).date().isoformat())

def nasdaq_consensus(symbol: str, price: float | None, fetch_json: Callable[[str], Any] | None = None) -> dict[str, Any] | None:
    if "." in symbol: return None
    def get(kind: str) -> Any:
        url = NASDAQ_ANALYST.format(symbol=urllib.parse.quote(symbol.replace("-", ".").lower()), kind=kind)
        if fetch_json: return fetch_json(url)
        with nasdaq_open.open_nasdaq(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (InvestorIntelligence public observation)", "Accept": "application/json"}), timeout=30) as r:
            return json.loads(r.read().decode("utf-8"))
    out: dict[str, Any] = {"source": "Nasdaq.com analyst estimates", "asof": utc_now().date().isoformat(), "source_url": f"https://www.nasdaq.com/market-activity/stocks/{symbol.replace('-', '.').lower()}/analyst-research"}
    try:
        ov = ((get("targetprice").get("data") or {}).get("consensusOverview") or {}); tgt = _finite(ov.get("priceTarget"))
        if tgt and tgt > 0: out.update(target_mean=tgt, target_analysts=sum(int(ov.get(k) or 0) for k in ("buy", "hold", "sell")) or None, target_upside=tgt / price - 1 if price and price > 0 else None)
    except Exception: pass
    try:
        rows = (((get("earnings-forecast").get("data") or {}).get("yearlyForecast") or {}).get("rows") or [])[:2]
        eps = [(_finite(r.get("consensusEPSForecast")), _finite(r.get("noOfEstimates")), str(r.get("fiscalEnd") or "")) for r in rows]
        if len(eps) == 2 and eps[0][0] and eps[1][0]:
            out.update(eps_fy0=eps[0][0], eps_fy1=eps[1][0], eps_fiscal_end=eps[1][2][:20], eps_analysts=int(eps[1][1]) if eps[1][1] else None, eps_growth=eps[1][0] / eps[0][0] - 1 if eps[0][0] > 0 and eps[1][0] > 0 else None)
    except Exception: pass
    return out if ("target_mean" in out or "eps_fy1" in out) else None

def korea_orders(symbol: str, path: Path = KOREA_ORDERS) -> dict[str, Any] | None:
    try: doc = load_json(path)
    except (OSError, ValueError): return None
    if entry := doc.get("companies", {}).get(symbol):
        bl, ink, gd = entry["backlog"], entry.get("intake_quarter"), entry.get("guidance")
        return {"kind": "BACKLOG", "amount": bl["amount"], "currency": bl["currency"], "as_of": entry["period_end"], "yoy": bl.get("yoy"),
                "scope": entry.get("scope"), "source": f"{entry['document']} p.{bl['page']}", "scope_kind": "COMPANY" if entry.get("scope_kind") == "COMPANY" else "SEGMENT",
                "yoy_evidence": bl.get("evidence"), "source_url": entry["source_url"], "intake_quarter": None if not ink else {"amount": ink["amount"], "yoy": ink.get("yoy")},
                "guidance": None if not gd else {k: gd.get(k) for k in ("kind", "year", "amount", "previous")}}
    return {"kind": "NOT_DISCLOSED", "reason": r} if (r := doc.get("unavailable", {}).get(symbol)) else None

def outlook(symbol: str, fund: dict[str, Any] | None, consensus: dict[str, Any] | None, second: dict[str, Any] | None = None, *, captured=None) -> dict[str, Any]:
    orders = ({"kind": "RPO", "amount": fund["rpo"], "currency": fund.get("rpo_unit"), "as_of": fund.get("rpo_end"), "yoy": fund.get("rpo_yoy"),
               "source": fund["source"], "source_url": fund["source_url"], "scope_kind": "COMPANY", "yoy_prior_amount": fund.get("rpo_prior"), "yoy_prior_as_of": fund.get("rpo_prior_end")}
              if fund and fund.get("rpo") else korea_orders(symbol, captured.operand("korea_orders") if captured else KOREA_ORDERS) if symbol.endswith((".KS", ".KQ")) else None)
    scens = [{"kind": k, "change": consensus[f]} for k, f in (("REVENUE_CONSTANT_PS", "revenue_growth"), ("EPS_CONSTANT_PE", "eps_growth"), ("ANALYST_TARGET", "target_upside")) if consensus and consensus.get(f) is not None]
    return {"orders": orders, "consensus": consensus, "scenarios": scens, "consensus_second": second}

def _yahoo_trend_quarters(revenue: dict[str, float], latest_end: str, financial_currency: Any, quote_currency: Any) -> dict[str, Any]:
    if not isinstance(financial_currency, str) or financial_currency != quote_currency: return {}
    return {"revenue_quarters": qs} if (qs := revenue_trend.quarters_of(revenue, latest_end)) else {}

def _build_yahoo_fund(symbol: str, rev_by_d: dict[date, float], gp_by_d: dict[date, float], sh_by_d: dict[date, float],
                      latest_stmt: date, rev_eval_inp: Any, fin_ccy: Any, quote_ccy: Any, as_of: Any, off_path: Path | None) -> dict[str, Any] | None:
    if len(rev_by_d) < 5: return None
    ends = sorted(rev_by_d); end, prev = ends[-1], ends[-2]
    elig = lambda d: [x for x in ends if abs((d - x).days - 365) <= 20]
    ago, pago = elig(end), elig(prev); yr, pyr = (ago[-1] if ago else None), (pago[-1] if pago else None)
    yoy = rev_by_d[end] / rev_by_d[yr] - 1 if yr and rev_by_d[yr] else None
    pyoy = rev_by_d[prev] / rev_by_d[pyr] - 1 if pyr and rev_by_d[pyr] else None
    basis, ev, reason = "YAHOO", None, None
    if pyr is None and latest_stmt != end: basis, reason = None, "PERIOD_MISMATCH"
    elif pyr is None:
        try: cur = official_quarterly_revenue.evaluate(symbol, rev_eval_inp, fin_ccy, yoy, as_of=as_of, path=off_path)
        except Exception: cur = official_quarterly_revenue.Result("INVALID_RECORD")
        if cur.reason is None: pyoy, basis, ev = cur.revenue_yoy_prev, "OFFICIAL_CURATED", cur.source
        else: basis, reason = None, cur.reason
    gm = gp_by_d[end] / rev_by_d[end] if gp_by_d.get(end) is not None and rev_by_d[end] else None
    gmp = gp_by_d[yr] / rev_by_d[yr] if yr and gp_by_d.get(yr) is not None and rev_by_d[yr] else None
    dil = None
    if end in sh_by_d and (cands := [d for d in sorted(sh_by_d) if sh_by_d[d] is not None and d != end and abs((end - d).days - 365) <= 20]):
        dil = _shares_yoy(sh_by_d[end], sh_by_d[min(cands, key=lambda d: abs((end - d).days - 365))])
    return {"source": "Yahoo Finance quarterly income statement (unofficial)", "source_url": f"https://finance.yahoo.com/quote/{symbol}/financials",
            "quarter_end": end.isoformat(), "revenue": rev_by_d[end], "revenue_unit": quote_ccy, "revenue_yoy": yoy, "revenue_yoy_prev": pyoy,
            "revenue_yoy_prev_basis": basis, "revenue_yoy_prev_source": ev, **({"revenue_yoy_prev_reason": reason} if reason else {}),
            "gross_margin": gm, "gross_margin_change": gm - gmp if gm is not None and gmp is not None else None, "rpo_yoy": None,
            "shares_yoy": dil, "shares_basis": "DILUTED_WEIGHTED_AVERAGE" if dil is not None else None,
            **_yahoo_trend_quarters({d.isoformat(): v for d, v in rev_by_d.items()}, end.isoformat(), fin_ccy, quote_ccy)}

def yahoo_data(symbol: str, lineage: dict[str, Any] | None = None, *, config_path: Path | None = None, as_of: datetime | None = None) -> dict[str, Any]:
    import yfinance as yf
    req_from = listing_lineage.request_start(datetime.now(timezone.utc).date()); tkr = yf.Ticker(symbol); out: dict[str, Any] = {"symbol": symbol}
    hist = tkr.history(start=req_from.isoformat(), auto_adjust=True)
    if hist is None or hist.empty or "Close" not in hist.columns or (closes := hist["Close"].dropna()).empty: return out
    ret = listing_lineage.long_term_returns(((s.date(), float(c)) for s, c in closes.items()), lineage, req_from)
    if ret.get("asof") is None: return out
    out["market"] = {"source": "Yahoo Finance adjusted daily close (unofficial)", "source_url": f"https://finance.yahoo.com/quote/{symbol}", **ret}
    try: fi = tkr.fast_info; out["market"]["currency"] = fi.get("currency"); out["market"]["market_cap"] = float(fi.get("marketCap")) if fi.get("marketCap") else None
    except Exception: pass
    info = None
    try: info = tkr.info; out["name"] = info.get("shortName") or info.get("longName")
    except Exception: pass
    try: out["consensus"] = yahoo_consensus(tkr, symbol, ret["price"], info, as_of=as_of)
    except Exception: out["consensus"] = None
    try:
        st = tkr.quarterly_income_stmt
        if st is not None and not st.empty and "Total Revenue" in st.index:
            rev = st.loc["Total Revenue"].dropna().sort_index()
            gp = st.loc["Gross Profit"].dropna().sort_index() if "Gross Profit" in st.index else {}
            sh = st.loc["Diluted Average Shares"].dropna().sort_index() if "Diluted Average Shares" in st.index else {}
            dmap = lambda ser: {k.date() if hasattr(k, "date") else k: float(v) for k, v in ser.items()} if hasattr(ser, "items") else {}
            if fund := _build_yahoo_fund(symbol, dmap(rev), dmap(gp), dmap(sh), max(st.columns).date() if hasattr(max(st.columns), "date") else max(st.columns),
                                         rev, info.get("financialCurrency") if isinstance(info, dict) else None, out["market"].get("currency"), as_of or datetime.now(timezone.utc), config_path):
                out["fundamentals"] = fund
    except Exception: pass
    return out

def _chart_bars(raw):
    res = json.loads(raw.decode("utf-8"))["chart"]["result"][0]; times, closes = res["timestamp"], res["indicators"].get("adjclose", [{}])[0].get("adjclose")
    if closes is None: raise ValueError("ADJUSTED_HISTORY_UNAVAILABLE")
    if len(times) != len(closes) or len(times) > 4096: raise ValueError("MARKET_HISTORY_BOUND")
    return res.get("meta") or {}, [(datetime.fromtimestamp(t, timezone.utc).date(), float(c)) for t, c in zip(times, closes) if type(t) is int and c is not None and _finite(c) is not None and float(c) > 0]

def captured_yahoo_data(symbol, captured, lineage, as_of):
    out = {"symbol": symbol}; chart = captured.operand("yahoo/chart/" + symbol)
    if not chart.exists(): return out
    try:
        meta, bars = _chart_bars(chart.read_bytes()); ret = listing_lineage.long_term_returns(bars, lineage, listing_lineage.request_start(as_of.date()))
        if ret.get("asof") is None: return out
        mods = json.loads(s.read_text())["quoteSummary"]["result"][0] if (s := captured.operand("yahoo/summary/" + symbol)).exists() else {}
        q, fin = mods.get("price") or {}, mods.get("financialData") or {}
        num = lambda v: analyst_number(v.get("raw")) if isinstance(v, dict) else analyst_number(v)
        ccy = q.get("currency") or meta.get("currency")
        out["market"] = {"source": "Yahoo Finance adjusted daily close (unofficial)", "source_url": f"https://finance.yahoo.com/quote/{symbol}", **ret, "currency": ccy, "market_cap": num(q.get("marketCap"))}
        out["name"] = q.get("shortName") or q.get("longName") or meta.get("shortName")
        trends = (mods.get("earningsTrend") or {}).get("trend") or []
        fy0, fy1 = next((x for x in trends if x.get("period") == "0y"), {}), next((x for x in trends if x.get("period") == "+1y"), {})
        out["consensus"] = _analyst_outlook(symbol, ret["price"], num((fy0.get("revenueEstimate") or {}).get("avg")), num((fy1.get("revenueEstimate") or {}).get("avg")),
                                            num((fy1.get("revenueEstimate") or {}).get("numberOfAnalysts")), num((fy0.get("earningsEstimate") or {}).get("avg")),
                                            num((fy1.get("earningsEstimate") or {}).get("avg")), num((fy1.get("earningsEstimate") or {}).get("numberOfAnalysts")),
                                            num(fin.get("targetMeanPrice")), num(fin.get("numberOfAnalystOpinions")), iso(as_of)[:10])
        if (ser := captured.operand("yahoo/financials/" + symbol)).exists():
            rows = json.loads(ser.read_text())["timeseries"]["result"]; vals: dict[str, dict[date, float | None]] = {}
            for it in rows:
                if (kd := (it.get("meta") or {}).get("type", [None])[0]) in ("quarterlyTotalRevenue", "quarterlyGrossProfit", "quarterlyDilutedAverageShares"):
                    vals[kd] = {date.fromisoformat(v["asOfDate"]): num(v["reportedValue"]) for v in it.get(kd, [])}
            rev = {d: a for d, a in vals.get("quarterlyTotalRevenue", {}).items() if a is not None}
            st_p = {d for cols in vals.values() for d in cols} | {datetime.fromtimestamp(t, timezone.utc).date() for it in rows for t in it.get("timestamp", []) if type(t) is int}
            if rev and (fund := _build_yahoo_fund(symbol, rev, vals.get("quarterlyGrossProfit", {}), vals.get("quarterlyDilutedAverageShares", {}),
                                                  max(st_p) if st_p else max(rev), rev, fin.get("financialCurrency"), out["market"].get("currency"), as_of, captured.operand("official_quarters"))):
                out["fundamentals"] = fund
    except (KeyError, ValueError, TypeError, IndexError): pass
    return out

def captured_usd_rate(currency, captured, cache):
    if not currency or currency == "USD": return 1.0
    if currency not in cache:
        try: _, bars = _chart_bars(captured.operand("fx/" + currency).read_bytes()); cache[currency] = bars[-1][1] if bars else None
        except (OSError, ValueError, KeyError, IndexError, TypeError): cache[currency] = None
    return cache[currency]

def taiwan_monthly_revenue(symbols: Iterable[str], fetch_json: Callable[[str], Any] | None = None) -> dict[str, dict[str, Any]]:
    wanted: dict[str, dict[str, str]] = {}
    for s in symbols:
        if (p := s.partition("."))[2] in TAIWAN_MONTHLY_REVENUE: wanted.setdefault(p[2], {})[p[0]] = s
    get = fetch_json or (lambda url: json.loads(urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (InvestorIntelligence public observation)", "Accept": "application/json"}), timeout=60).read().decode("utf-8-sig")))
    chg = lambda v: round(n / 100, 6) if v not in (None, "") and (n := _finite(str(v).replace(",", "").strip())) is not None else None
    out: dict[str, dict[str, Any]] = {}
    for suf, codes in wanted.items():
        sid, url = TAIWAN_MONTHLY_REVENUE[suf]
        try: rows = get(url)
        except Exception: continue
        for r in rows if isinstance(rows, list) else []:
            sym = codes.get(str(r.get("公司代號", "")).strip()) if isinstance(r, dict) else None
            roc = str(r.get("資料年月", "")).strip() if sym else ""
            if sym and re.fullmatch(r"[0-9]{4,5}", roc) and 1 <= int(roc[-2:]) <= 12:
                yoy, cum = chg(r.get("營業收入-去年同月增減(%)")), chg(r.get("累計營業收入-前期比較增減(%)"))
                if yoy is not None or cum is not None:
                    out[sym] = {"source_id": sid, "source_url": url, "period": f"{int(roc[:-2]) + 1911}-{int(roc[-2:]):02d}", "revenue_yoy": yoy, "cumulative_yoy": cum, "currency": "TWD"}
    return out

def _report_period(title: str) -> str | None:
    y, q = re.search(r"\b(20\d{2})\b", title), re.search(r"\bQ([1-4])\b", title)
    return f"{y.group(1)}-Q{q.group(1)}" if y and q else None

def _label_quarter(m: re.Match) -> str | None:
    if m.group(1) and m.group(2): return f"{m.group(2)}-Q{_ORDINAL[m.group(1).lower()]}"
    if m.group(3) and m.group(4): return f"{m.group(4)}-Q{m.group(3)}"
    if m.group(5) and m.group(7):
        f, l = _MONTHS.index(m.group(5).lower()), _MONTHS.index(m.group(6).lower())
        return f"{m.group(7)}-Q{f // 3 + 1}" if f % 3 == 0 and l == f + 2 else None
    return None

def _report_blocks(page: str) -> list[tuple[bool, str]]:
    body = _BLOCK_TAG.sub("\n", re.sub(r"(?i)<h[1-6]\b[^>]*>", "\n\x00", re.sub(r"\s+", " ", re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", page))))
    return [(raw.lstrip().startswith("\x00") or (len(txt) <= 80 and not txt.endswith(".")), txt)
            for raw in body.split("\n") if (txt := re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", raw.replace("\x00", " ")))).strip())]

def _report_check(title: str, link: str, page: str) -> dict[str, Any] | None:
    period, blocks = _report_period(title), _report_blocks(page)
    figs = [(i, m) for i, (_, t) in enumerate(blocks) for m in _NET_SALES.finditer(t)]
    if not period or len(figs) != 1: return None
    idx, sales = figs[0]
    own = [_label_quarter(l) for l in _PERIOD_LABEL.finditer(blocks[idx][1])]
    if any(q != period for q in own): return None
    headed = [ls for h, t in blocks[:idx] if h and (ls := list(_PERIOD_LABEL.finditer(t)))]
    scoped = bool(headed) and all(_label_quarter(l) == period for l in headed[-1])
    if not (scoped or own) or (headed and not scoped): return None
    cur, prior = (float(v.replace(",", "")) for v in sales.groups())
    return {"source_id": "CISION", "source_url": link, "period": period, "revenue_yoy": round(cur / prior - 1, 6), "cumulative_yoy": None, "currency": "SEK"} if prior > 0 else None

def cision_interim_revenue(symbols: Iterable[str], now: datetime, fetch_text: Callable[[str], str] | None = None, cache_path: Path | None = CISION_CACHE, *, captured_cache=None, output_store=None) -> dict[str, dict[str, Any]]:
    get = fetch_text or (lambda url: urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (InvestorIntelligence public observation)"}), timeout=60).read().decode("utf-8-sig", "replace"))
    try: cache = json.loads(captured_cache.read_text()) if captured_cache is not None and captured_cache.exists() else json.loads(cache_path.read_text(encoding="utf-8")) if cache_path and cache_path.exists() else {}
    except (OSError, ValueError): cache = {}
    if not isinstance(cache, dict): cache = {}
    def save() -> None:
        if output_store is not None: raise ValueError("CISION_OUTPUT_OPERAND")
        if cache_path:
            try: cache_path.parent.mkdir(parents=True, exist_ok=True); cache_path.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
            except OSError: pass
    out = {}
    for sym in (s for s in symbols if s in CISION_ISSUERS):
        e = dict(cache.get(sym)) if isinstance(cache.get(sym), dict) else {}
        if e.get("parser") != CISION_PARSER_VERSION: e = {"parser": CISION_PARSER_VERSION}
        cache[sym] = e
        if isinstance(e.get("check"), dict) and not e.get("first_seen_at") and e.get("rss_read_at"):
            e["first_seen_at"] = e["rss_read_at"]
        rat = cp.parse_utc_iso(str(e.get("rss_read_at") or ""), strict_z=True)
        if rat is None or now - rat >= timedelta(hours=CISION_RSS_MIN_HOURS):
            e["rss_read_at"] = iso(now); save()
            try:
                reps = [(i.findtext("title") or "", i.findtext("link") or "") for i in ET.fromstring(get(CISION_RSS.format(slug=CISION_ISSUERS[sym]))).findall("./channel/item")
                        if _REPORT_TITLE.search(i.findtext("title") or "") and not re.search(r"\binvitation\b", i.findtext("title") or "", re.I)]
                title, link = reps[0] if reps else ("", "")
                if link.startswith("https://news.cision.com/") and link != e.get("link"):
                    if e.get("pending") != link: e["pending"], e["attempts"] = link, 0
                    if e["attempts"] < 3:
                        e["attempts"] += 1; save()
                        if ck := _report_check(title, link, get(link)): e.update(link=link, check=ck, first_seen_at=iso(now), pending=None, attempts=0)
            except Exception: pass
        if isinstance(e.get("check"), dict): out[sym] = e["check"]
    save(); return out

def korea_ir_revenue(symbol: str, quarter_end: str | None, path: Path = KOREA_FUNDAMENTALS) -> dict[str, Any] | None:
    try: e = load_json(path).get("companies", {}).get(symbol)
    except (OSError, ValueError): return None
    if not isinstance(e, dict) or not quarter_end or e.get("period_end") != quarter_end: return None
    rev = e.get("revenue") or {}; cur, prior = _finite(rev.get("amount")), _finite(rev.get("prior"))
    if not cur or not prior or prior <= 0 or not str(e.get("source_url", "")).startswith("https://"): return None
    return {"source_id": "COMPANY_IR_KR", "source_url": e["source_url"], "period": e["period"], "revenue_yoy": round(cur / prior - 1, 6), "cumulative_yoy": None, "currency": rev.get("currency", "KRW")}

def usd_rate(currency: str | None, cache: dict[str, float | None]) -> float | None:
    if not currency or currency == "USD": return 1.0
    if currency not in cache:
        try: import yfinance as yf; h = yf.Ticker(f"{currency}USD=X").history(period="5d"); cache[currency] = float(h["Close"].dropna().iloc[-1]) if not h.empty else None
        except Exception: cache[currency] = None
    return cache[currency]

def news_momentum(terms: list[str], fetch: Callable[[str], bytes] | None, today: date) -> dict[str, Any] | None:
    if fetch is None: return None
    wins, counts, urls = {"recent": (today - timedelta(days=30), today), "prior": (today - timedelta(days=90), today - timedelta(days=31))}, {"recent": 0, "prior": 0}, []
    try:
        for term in terms:
            for lbl, (s, e) in wins.items():
                u = EFTS.format(query=urllib.parse.quote(f'"{term}"'), start=s.isoformat(), end=e.isoformat())
                counts[lbl] += int(json.loads(fetch(u).decode("utf-8"))["hits"]["total"]["value"])
                if lbl == "recent": urls.append(u)
    except Exception: return None
    pr = counts["prior"] / 2
    return {"source": "SEC EDGAR full-text search", "source_url": urls[0] if urls else None, "terms": terms, "recent_30d": counts["recent"], "prior_60d": counts["prior"], "ratio": round(counts["recent"] / pr, 3) if pr > 0 else None}

def size_score(market_cap_usd: float | None) -> float:
    return 0.0 if not market_cap_usd else next((pts for lim, pts in ((2e9, 10), (10e9, 8), (50e9, 5), (200e9, 3)) if market_cap_usd < lim), 1.0)

def capture_score(fund: dict[str, Any] | None) -> tuple[float, dict[str, float]]:
    if not fund: return 0.0, {}
    yoy, pyoy = fund.get("revenue_yoy"), fund.get("revenue_yoy_prev")
    parts = {"revenue_yoy": (12, clip(yoy, 0.0, 1.0) if yoy is not None else None),
             "acceleration": (6, clip(yoy - pyoy, -0.20, 0.30) if yoy is not None and pyoy is not None else None),
             "margin_expansion": (6, clip(fund.get("gross_margin_change"), -0.05, 0.10) if fund.get("gross_margin_change") is not None else None),
             "backlog_growth": (6, clip(fund.get("rpo_yoy"), 0.0, 0.5) if fund.get("rpo_yoy") is not None else None)}
    avail, earned = sum(w for w, v in parts.values() if v is not None), sum(w * v for w, v in parts.values() if v is not None)
    return (30 * earned / avail if avail else 0.0), {k: round(w * v, 2) for k, (w, v) in parts.items() if v is not None}

def _b34_explicit_no_quote(m: dict[str, Any] | None) -> bool:
    return (isinstance(m, dict) and m.get("no_quote_branch_v1") is True and m.get("price_state") == "NO_QUOTE"
            and m.get("source_rights") == "SEC_ONLY_NO_APPROVED_PRICE" and m.get("sec_accession_bound") is True
            and all(m.get(k) is None for k in ("price", "last_price", "quote_date", "ret_6m", "ret_1y", "cagr_2y", "cagr_listed", "market_cap")))

def long_term_gate(market: dict[str, Any] | None) -> tuple[float | None, list[str]]:
    if _b34_explicit_no_quote(market): return None, []
    lt = (market or {}).get("cagr_2y")
    if (lt := lt if lt is not None else (market or {}).get("cagr_listed")) is None:
        rs = (market or {}).get("return_reasons") or {}
        if "DISTRIBUTION_IN_WINDOW" in (rs.get("cagr_2y"), rs.get("cagr_listed")): return None, ["DISTRIBUTION_IN_WINDOW"]
        return None, ["HISTORY_OR_LINEAGE_UNVERIFIED" if not market or (market.get("lineage") or {}).get("kind", "UNKNOWN") == "UNKNOWN" else "MARKET_HISTORY_UNDER_1Y"]
    return lt, (["LONG_TERM_RETURN_NOT_POSITIVE"] if lt <= 0 else [])

def chain_weights(layers_doc: Any) -> dict[int, float]:
    out = dict(DEFAULT_CHAIN_WEIGHTS)
    for k, v in (layers_doc.get("chain_weights") if isinstance(layers_doc, dict) and isinstance(layers_doc.get("chain_weights"), dict) else {}).items():
        try: rk, num = int(k), _finite(v)
        except (TypeError, ValueError): continue
        if rk in out and num is not None and 0.0 <= num <= 1.0: out[rk] = num
    return out

def _parse_day(value: Any) -> date | None:
    try: return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError): return None

def direction_factor(pos: dict[str, Any] | None) -> tuple[float, list[str]]:
    factor, reasons, p = 1.0, [], pos or {}
    prior, chg = _finite(p.get("prior_shares")), _finite(p.get("shares_change"))
    if prior is not None and chg is not None and prior > 0 and chg / prior <= -TRIM_CUT: factor *= TRIM_FACTOR; reasons.append("TRIM")
    puts, lv = _finite(p.get("put_notional_usd")), _finite(p.get("long_value_usd"))
    if puts is not None and lv is not None and lv > 0 and puts >= HEDGE_RATIO * lv: factor *= HEDGE_FACTOR; reasons.append("HEDGED")
    return factor, reasons

def effective_13f_weight(pos: dict[str, Any] | None, filing: dict[str, Any] | None, now: datetime) -> tuple[float, str | None]:
    if not pos: return 0.0, None
    w, f = _finite(pos.get("long_weight")) or 0.0, _finite(pos.get("currency_factor"))
    f = 1.0 if f is None else clip(f, 0.0, 1.0)
    per = _parse_day((filing or {}).get("period"))
    if per is not None and (now.date() - per).days > STALE_13F_DAYS: return 0.0, "STALE_13F"
    return max(0.0, w) * min(1.0, f * direction_factor(pos)[0]), None

def fund_lead_part(w_eff: float) -> float: return FUND_LEAD_MAX * math.sqrt(clip(w_eff, 0.0, FUND_WEIGHT_CAP))

def serenity_mirror_factor(source: dict[str, Any] | None, now: datetime) -> float:
    raw = (source or {}).get("latest_post_at")
    if not raw: return 0.0
    try:
        lat = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        if lat.tzinfo is None: return 0.0
    except (ValueError, TypeError): return 0.0
    age = now - lat
    if age.total_seconds() < -300: return 0.0
    return 1.0 if age <= timedelta(hours=MIRROR_FRESH_HOURS) else 0.5 if age <= timedelta(days=MIRROR_STALE_DAYS) else 0.0

def serenity_intensity_eff(sig: dict[str, Any] | None, mirror_factor: float) -> float: return (_finite((sig or {}).get("intensity")) or 0.0) * mirror_factor

def serenity_excluded(sig: dict[str, Any] | None) -> bool:
    if not sig or sig.get("stance") != "BEARISH": return False
    bull, bear = _finite(sig.get("bullish_decayed")), _finite(sig.get("bearish_decayed"))
    return (bear >= 2 * bull and (sig.get("bearish") or 0) >= 2) if bull is not None and bear is not None else ((sig.get("bearish") or 0) >= 3 and (sig.get("bullish") or 0) == 0)

def company_lead(sig: dict[str, Any] | None, pos: dict[str, Any] | None, max_intensity: float, mirror_factor: float, archetype: str, filing: dict[str, Any] | None = None, now: datetime | None = None) -> float:
    lead = 0.7 * clip(serenity_intensity_eff(sig, mirror_factor), 0.0, max_intensity * 0.5) if sig else 0.0
    if sig and sig.get("stance") == "BEARISH": lead *= 0.3
    if pos: lead += fund_lead_part(effective_13f_weight(pos, filing, now or utc_now())[0])
    return lead * (30 if archetype == "EXPLOSION" else 20)

def layer_fund_weight(rows: Iterable[dict[str, Any]], filing: dict[str, Any] | None, now: datetime) -> tuple[float, float]:
    raw = eff = 0.0
    for r in rows:
        if pos := r.get("leopold"): raw += _finite(pos.get("long_weight")) or 0.0; eff += effective_13f_weight(pos, filing, now)[0]
    return raw, eff

def market_window_summary(scored: list[dict[str, Any]]) -> dict[str, Any]:
    vals = [n for r in scored if isinstance(r.get("market"), dict) and (n := _finite(r["market"].get("ret_6m"))) is not None]
    return {"positive_share": sum(n > 0 for n in vals) / len(vals) if vals else None, "median_ret_6m": statistics.median(vals) if vals else None,
            "count_used": len(vals), "unknown_count": len(scored) - len(vals), "scored_universe_count": len(scored)}

def build(fetch: Callable[[str], bytes] | None, now: datetime, with_news: bool = True, *, captured=None, cision_outputs=None) -> dict[str, Any]:
    if captured is not None:
        from publish_sealed_snapshot import CapturedPublicationInputs
        if type(captured) is not CapturedPublicationInputs: raise ValueError("RANKING_CAPTURE_OPERAND")
    act_doc = corporate_actions.load_actions_bytes(captured.operand("corporate_actions").read_bytes(), today=now.date()) if captured is not None else corporate_actions.load_actions(today=now.date())
    pending_t, act_notes, dists = corporate_actions.pending_targets(act_doc), corporate_actions.public_notes(act_doc, asof=now.date()), corporate_actions.completed_distributions(act_doc, asof=now.date())
    ent_src = captured.operand("entitlement_evidence") if captured is not None and "entitlement_evidence" in captured.manifest() else (DISTRIBUTION_EVIDENCE if captured is None else None)
    ent_ev = distribution_adjusted_returns.load_evidence_document(ent_src)
    import active_pool
    layers_doc = load_json(captured.operand("layers") if captured else LAYERS)
    if not captured: layers_doc = active_pool.apply_pool(LAYERS.parent.parent, layers_doc)
    pool_rank = {} if captured else {m["symbol"].upper(): m["rank"] for m in (active_pool.load(LAYERS.parent.parent) or {"members": []})["members"]}
    ev_reg = load_json(captured.operand("reviewed_events") if captured is not None else ROOT / "config" / "public-reviewed-events-v1.json")
    layers, cwb = layers_doc["layers"], chain_weights(layers_doc)
    src_ser, src_leo = captured.operand("serenity") if captured else SERENITY, captured.operand("leopold") if captured else LEOPOLD
    ser = load_json(src_ser) if src_ser.exists() else {"signals": [], "source": None}
    leo = load_json(src_leo) if src_leo.exists() else {"positions": [], "filing": None}
    ser_by = {r["symbol"]: r for r in ser["signals"]}
    leo_by = {r["ticker"]: r for r in leo["positions"] if r.get("ticker")} if leo.get("refresh_status") != "PARTIAL" else {}
    ciks, members = cik_index(captured), {}
    for l in layers:
        for cap in l["capturers"]: members.setdefault(cap["symbol"], {"layer": l, "capturer": cap})
    rev_events, disc_cands = [], []
    ev_src = captured.operand("event_feed") if captured is not None and "event_feed" in captured.manifest() else ((ROOT / "data" / "cache" / "public_event_research_latest.json") if captured is None else None)
    if ev_src is not None and ev_src.exists():
        try:
            pub = load_json(ev_src)
            if pub.get("schema") != public_event_research.SCHEMA or pub.get("generated_for", "") > now.date().isoformat() or not isinstance(pub.get("events"), list):
                raise ValueError("PUBLIC_EVENT_FEED_INVALID")
            rev_events, disc_cands = pub["events"], public_event_research.open_discovery(pub.get("discovered_candidates", []), cutoff=now.date())
        except (OSError, ValueError, KeyError, AttributeError): raise ValueError("PUBLIC_EVENT_FEED_INVALID") from None
    cand_rows = load_json(captured.operand("open_candidates") if captured is not None else ROOT / "config" / "reviewed-open-candidates-v1.json")
    layer_by = {l["id"]: l for l in layers}
    for c in public_event_research.admitted_candidate_rows(cand_rows, cutoff=now.date(), layer_ids=set(layer_by)):
        if (sym := c["symbol"]) not in members and sym in ciks:
            members[sym] = {"layer": layer_by[c["layer_id"]], "capturer": {k: c[k] for k in ("symbol", "role", "role_zh", "source_url", "source_date")}}
    fx, companies = {}, {}
    official = ({**taiwan_monthly_revenue(members, lambda u: json.loads(captured.operand("http/" + u).read_bytes().decode("utf-8-sig"))),
                 **cision_interim_revenue(members, now, lambda u: fetch(u).decode("utf-8-sig", "replace"), cache_path=None, captured_cache=captured.operand("cision"), output_store=cision_outputs)}
                if captured else {**taiwan_monthly_revenue(members), **cision_interim_revenue(members, now)})
    lineages = listing_lineage.load(captured.operand("lineage") if captured else None)
    for sym, m in members.items():
        data = captured_yahoo_data(sym, captured, lineages.get(sym), now) if captured else yahoo_data(sym, lineages.get(sym), as_of=now)
        cik = ciks.get(sym) if "." not in sym else None
        fund = (sec_fundamentals(sym, cik, fdoc) if cik and (fdoc := companyfacts(cik, fetch, captured=captured)) else None) or data.get("fundamentals")
        if fund and (ck := official.get(sym) or korea_ir_revenue(sym, fund.get("quarter_end"), captured.operand("korea_fundamentals") if captured else KOREA_FUNDAMENTALS)):
            fund = {**fund, "cross_check": ck}
        mkt = data.get("market")
        if mkt is not None and sym in dists and not _b34_explicit_no_quote(mkt):
            mkt = distribution_adjusted_returns.apply_qualified_market(mkt, dists[sym], ent_ev.get(sym)); data["market"] = mkt
        cap, ccy = mkt.get("market_cap") if mkt else None, mkt.get("currency") if mkt else None
        rate = captured_usd_rate(ccy, captured, fx) if captured else usd_rate(ccy, fx)
        companies[sym] = {"symbol": sym, "name": data.get("name") or m["capturer"].get("role"), "layer": m["layer"]["id"], "role": m["capturer"]["role"],
                          "role_zh": m["capturer"].get("role_zh"), "role_source": {"url": m["capturer"]["source_url"], "date": m["capturer"]["source_date"]},
                          "outlook": outlook(sym, fund, data.get("consensus"), nasdaq_consensus(sym, (data.get("market") or {}).get("price"), (lambda u: json.loads(captured.operand("http/" + u).read_text())) if captured else None), captured=captured),
                          "fundamentals": fund, "market": mkt, "market_cap_usd": cap * rate if cap and rate else None,
                          "serenity": ser_by.get(sym), "leopold": leo_by.get(sym),
                          "latest_event": public_event_research.latest_event(rev_events, symbol=sym, cutoff=now.date(), reviewed_events=ev_reg),
                          **({"corporate_action": act_notes[sym]} if sym in act_notes else {})}
    for c in companies.values(): c["screen_conditions"] = validated_rule_engine.evaluate(c["fundamentals"], c["market"], cutoff=now.date(), symbol=c["symbol"])
    max_int, mirror, filing, industry = max((r["intensity"] for r in ser["signals"]), default=1.0) or 1.0, serenity_mirror_factor(ser.get("source"), now), leo.get("filing"), []
    for l in layers:
        rows = [c for c in companies.values() if c["layer"] == l["id"]]
        yoys = [c["fundamentals"]["revenue_yoy"] for c in rows if c["fundamentals"] and c["fundamentals"].get("revenue_yoy") is not None]
        accels = [c["fundamentals"]["revenue_yoy"] - c["fundamentals"]["revenue_yoy_prev"] for c in rows if c["fundamentals"] and c["fundamentals"].get("revenue_yoy") is not None and c["fundamentals"].get("revenue_yoy_prev") is not None]
        six = [c["market"]["ret_6m"] for c in rows if c["market"] and c["market"].get("ret_6m") is not None]
        fw_raw, fw = layer_fund_weight(rows, filing, now); sh = sum(serenity_intensity_eff(c["serenity"], mirror) for c in rows)
        news = news_momentum(l["filing_terms"], fetch, now.date()) if with_news else None
        myoy, macc, cw = statistics.median(yoys) if yoys else None, statistics.median(accels) if accels else None, cwb.get(l["chain_rank"], CHAIN_WEIGHT_FALLBACK)
        nr = (news or {}).get("ratio")
        heat = 10 * clip(myoy, 0.0, 0.8) + 5 * clip(macc, -0.15, 0.25) + 5 * clip(nr, 0.8, 1.6) + 5 * clip(fw, 0.0, 0.3)
        ls = 35 * cw + 25 * clip(fw, 0.0, 0.4) + 20 * clip(macc, -0.15, 0.25) + 10 * clip(nr, 0.8, 1.6) + 10 * clip(sh / max_int, 0.0, 2.0)
        industry.append({"id": l["id"], "name_zh": l["name_zh"], "chain": l["chain"], "chain_rank": l["chain_rank"], "leopold_constraint": l["leopold_constraint"],
                         "leopold_constraint_zh": l.get("leopold_constraint_zh"), "heat": round(heat, 2), "explosiveness": round(ls, 1), "companies": len(rows),
                         "median_revenue_yoy": myoy, "median_acceleration": macc, "median_return_6m": statistics.median(six) if six else None,
                         "fund_13f_weight": round(fw_raw, 4), "fund_13f_weight_effective": round(fw, 4), "serenity_heat": round(sh, 2), "news": news})
    heat_by = {r["id"]: r["heat"] for r in industry}; industry.sort(key=lambda r: -r["explosiveness"])
    for rk, r in enumerate(industry, 1): r["rank"] = rk
    digest = lambda v: cp.sha256_hex(json.dumps(v, sort_keys=True, ensure_ascii=True, allow_nan=False, default=str, separators=(",", ":")))
    act_src = {**act_doc, "entries": [{k: v for k, v in e.items() if k != "flags"} for e in act_doc["entries"]]}
    fps = []
    for name, val in sorted(companies.items()):
        mkt, pos, ps = val.get("market"), val.get("leopold"), pending_t.get(name)
        fps.append({"symbol": name,
                    "prices": digest({k: v for k, v in mkt.items() if k not in {"history_request_start", "history_truncated"}} if isinstance(mkt, dict) else mkt),
                    "filings": digest(val.get("fundamentals")), "serenity": serenity_source_sha256(val.get("serenity")),
                    "leopold": digest({k: v for k, v in pos.items() if k != "stale_quarter_factor"} if isinstance(pos, dict) else pos),
                    "events": digest({"reviewed": val.get("latest_event"), "corporate": val.get("corporate_action"),
                                      "pending_target": {k: v for k, v in ps.items() if k != "flags"} if ps is not None else None})})
    leo_src = {k: v for k, v in leo.items() if k not in {"generated_at", "stale_quarter", "freshness_status", "caveat", "regime_review_overdue"}}
    leo_src["positions"] = [{k: v for k, v in r.items() if k != "stale_quarter_factor"} for r in leo.get("positions", [])]
    if isinstance(leo_src.get("regime"), dict): leo_src["regime"] = {k: v for k, v in leo_src["regime"].items() if k != "review_overdue"}
    scored, excluded = [], []
    for c in companies.values():
        if (pend := pending_t.get(c["symbol"])) is not None:
            excluded.append({"symbol": c["symbol"], "reasons": ["DEAL_PENDING_TARGET"], "reason_zh": "併購待完成，暫不納入排行", "acquirer": pend["acquirer_symbol"],
                             "kind": pend["kind"], "ratio": pend["exchange_ratio"], "expected_close": pend["expected_close"], "source_url": pend["source_url"],
                             **({"corporate_action": c["corporate_action"]} if "corporate_action" in c else {})}); continue
        mkt, fund, sig, pos = c["market"], c["fundamentals"], c["serenity"], c["leopold"]
        lt, reasons = long_term_gate(mkt)
        if serenity_excluded(sig): reasons.append("SERENITY_BEARISH")
        if reasons: excluded.append({"symbol": c["symbol"], "reasons": reasons, **({"corporate_action": c["corporate_action"]} if "corporate_action" in c else {})}); continue
        cap, cdet = capture_score(fund); nq = _b34_explicit_no_quote(mkt)
        arch = "SEC_NO_QUOTE_UNKNOWN_CAP" if nq else ("EXPLOSION" if c["market_cap_usd"] and c["market_cap_usd"] < EXPLOSION_CAP_USD else "COMPOUNDER")
        w = {"capture": 15, "lead": 30, "confirm": 20} if arch == "EXPLOSION" else {"capture": 30, "lead": 20, "confirm": 15}
        cap *= w["capture"] / 30; lead = company_lead(sig, pos, max_int, mirror, arch, filing, now)
        syoy = (fund or {}).get("shares_yoy")
        pen = (0 if syoy is None else (4 if syoy > 0.15 else 2 if syoy > 0.05 else 0)) + (3 if sig and sig.get("financing_concerns", 0) >= 3 and sig["financing_concerns"] >= 0.2 * sig.get("mentions", 1) else 0)
        lh = heat_by.get(c["layer"], 0)
        if nq:
            conf, sz, denom = None, None, 100.0 - w["confirm"] - 10.0
            tot = (lh + cap + lead - pen) * 100.0 / denom
            sp = {"layer_heat": lh, "capture": round(cap, 2), "capture_detail": cdet, "lead": round(lead, 2), "confirmation": None, "size": None, "penalty": pen,
                  "no_quote_method": "B34_SEC_ONLY_EXPLICIT_NO_QUOTE_V1", "renorm_denominator": denom}
        else:
            conf = w["confirm"] * (0.55 * clip(mkt.get("ret_6m"), -0.2, 1.0) + 0.45 * clip(mkt.get("ret_1y"), 0.0, 2.0)); sz = size_score(c["market_cap_usd"])
            tot = lh + cap + lead + conf + sz - pen
            sp = {"layer_heat": lh, "capture": round(cap, 2), "capture_detail": cdet, "lead": round(lead, 2), "confirmation": round(conf, 2), "size": sz, "penalty": pen}
        c.update(long_term_return=lt, archetype=arch, direction_reason=direction_factor(pos)[1], score=round(max(0.0, tot), 1), score_parts=sp); scored.append(c)
    scored.sort(key=(lambda c: (pool_rank.get(c["symbol"].upper(), 10 ** 6), -c["score"], c["symbol"])) if pool_rank else (lambda c: (-c["score"], c["symbol"])))
    top, per_layer, overflow = [], {}, []
    for c in scored:
        if len(top) < TOP_N and (pool_rank or per_layer.get(c["layer"], 0) < MAX_PER_LAYER): top.append(c); per_layer[c["layer"]] = per_layer.get(c["layer"], 0) + 1
        else: overflow.append(c)
    for rk, c in enumerate(top, 1): c["rank"] = rk
    return {"schema": "v213-bottleneck-top20-v3", "generated_at": iso(now), "method": "bottleneck-explosion-v3",
            "leads": {"serenity": ser.get("source"), "leopold": {"filing": leo.get("filing"), "caveat": leo.get("caveat")}},
            "layers_source": "config/bottleneck-layers-v3.json", "top": top, "industries": industry, "market_window": market_window_summary(scored),
            "watch": [{"symbol": c["symbol"], "score": c["score"], "layer": c["layer"]} for c in overflow[:10]],
            "screener_shadow": [{"symbol": c["symbol"], "conditions": c["screen_conditions"]} for c in sorted(companies.values(), key=lambda x: x["symbol"])],
            "candidate_fingerprints": fps, "discovered_candidates": disc_cands,
            "input_context": {
                "prices": {r["symbol"]: r["prices"] for r in fps}, "filings": {r["symbol"]: r["filings"] for r in fps},
                "serenity": serenity_source_sha256(ser), "leopold": digest(leo_src),
                "events": digest({"actions": act_src, "events": rev_events, "reviewed_registry": ev_reg, "candidates": cand_rows}),
                "context": {"layers": digest(layers_doc), "lineages": digest(lineages), "fx": digest(fx), "news": digest({r["id"]: r["news"] for r in industry}),
                            "serenity_source_provenance": "ARCHIVE_ONLY_NOT_DIRECTLY_VERIFIED" if ser.get("schema_version") == 4 else "CAPTURED_OPERAND_UNVERIFIED"},
            },
            "all_scores": [{"symbol": c["symbol"], "score": c["score"], "layer": c["layer"], "archetype": c["archetype"], "parts": c["score_parts"]} for c in scored],
            "excluded": excluded}
