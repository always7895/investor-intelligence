#!/usr/bin/env python3
from __future__ import annotations; import argparse, html, json, math, re, statistics, sys, time, urllib.parse, urllib.request, xml.etree.ElementTree as ET; from datetime import date, datetime, timedelta, timezone; from decimal import Decimal, InvalidOperation, localcontext; from pathlib import Path; from typing import Any, Callable, Iterable; from urllib.parse import urlparse, urlsplit
ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT / "scripts"))
import build_price_shards as listing_lineage  # noqa: E402
import core_primitives as cp  # noqa: E402
import industry_rotation as public_event_research  # noqa: E402
import ranking_write_policy  # noqa: E402
import revenue_consensus_quarterly as official_quarterly_revenue  # noqa: E402
LAYERS, KOREA_ORDERS, KOREA_FUNDAMENTALS = ROOT / "config/bottleneck-layers-v3.json", ROOT / "config/korea-ir-orders-v1.json", ROOT / "config/korea-ir-fundamentals-v1.json"; SERENITY, LEOPOLD, TICKERS = ROOT / "data/cache/serenity_signals_latest.json", ROOT / "data/cache/leopold_positions_latest.json", ROOT / "data/cache/v21/company_tickers_exchange.json"; CACHE, OUTPUT, CISION_CACHE, DISTRIBUTION_EVIDENCE = ROOT / "data/cache/v3", ROOT / "data/cache/bottleneck_top20_v3.json", ROOT / "data/cache/cision_interim_revenue.json", ROOT / "data/cache/distribution_return_evidence_latest.json"; COMPANYFACTS, EFTS, NASDAQ_ANALYST = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json", "https://efts.sec.gov/LATEST/search-index?q={query}&dateRange=custom&startdt={start}&enddt={end}", "https://api.nasdaq.com/api/analyst/{symbol}/{kind}"; REVENUE_TAGS = [("us-gaap", "Revenues"), ("us-gaap", "RevenueFromContractWithCustomerExcludingAssessedTax"), ("us-gaap", "RevenueFromContractWithCustomerIncludingAssessedTax"), ("us-gaap", "SalesRevenueNet"), ("ifrs-full", "Revenue"), ("ifrs-full", "RevenueFromContractsWithCustomers")]; GROSS_TAGS, COST_TAGS, RPO_TAGS, SHARES_TAGS, DILUTED_SHARES_TAG = [("us-gaap", "GrossProfit"), ("ifrs-full", "GrossProfit")], [("us-gaap", "CostOfRevenue"), ("us-gaap", "CostOfGoodsAndServicesSold"), ("ifrs-full", "CostOfSales")], [("us-gaap", "RevenueRemainingPerformanceObligation")], [("dei", "EntityCommonStockSharesOutstanding")], ("us-gaap", "WeightedAverageNumberOfDilutedSharesOutstanding"); DEI_COVER_MAX_LAG_DAYS, TOP_N, MAX_PER_LAYER, EXPLOSION_CAP_USD = 105, 20, 5, 10e9
TAIWAN_MONTHLY_REVENUE = {"TW": ("TWSE", "https://openapi.twse.com.tw/v1/opendata/t187ap05_L"), "TWO": ("TPEX", "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap05_O")}; CISION_ISSUERS, CISION_RSS, CISION_RSS_MIN_HOURS, CISION_PARSER_VERSION = {"SIVE.ST": "sivers-semiconductors"}, "https://news.cision.com/{slug}/rss/releases", 20, 5; _REPORT_TITLE, _NET_SALES = re.compile(r"\binterim report\b|\byear-end report\b|\breports?\s+Q[1-4]\s+20\d{2}\s+results\b", re.I), re.compile(r"Net sales (?:amounted to|of|was|were|totalled|totaled)\s+SEK\s*(\d[\d,]*(?:\.\d+)?)\s*(?:m|million|MSEK)\b\s*\((\d[\d,]*(?:\.\d+)?)\)", re.I); _ORDINAL, _MONTHS = {"first": "1", "second": "2", "third": "3", "fourth": "4"}, ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"]; _MONTH = "(" + "|".join(m.capitalize() for m in _MONTHS) + ")"; _PERIOD_LABEL = re.compile(rf"\b(first|second|third|fourth) quarter(?: of)?,?(?: (20\d\d))?\b|\bQ([1-4])(?:\s+(20\d\d))?\b|\b{_MONTH}\s*[-\u2013\u2014]\s*{_MONTH}(?:,?\s+(20\d\d))?\b|full[- ]year|twelve months|\b(?:six|nine|12|6|9)[- ]months?\b|first half|year[- ]to[- ]date|\bH1\b|\b9M\b", re.I); _BLOCK_TAG = re.compile(r"</?(?:h[1-6]|p|li|div|br|tr|td|th|ul|ol|table|section|article|header|footer)\b[^>]*>", re.I)
DEFAULT_CHAIN_WEIGHTS, CHAIN_WEIGHT_FALLBACK, FUND_WEIGHT_CAP, FUND_LEAD_MAX, STALE_13F_DAYS, TRIM_FACTOR, HEDGE_FACTOR, TRIM_CUT, HEDGE_RATIO, MIRROR_FRESH_HOURS, MIRROR_STALE_DAYS = {1: 1.0, 2: 1.0, 3: 0.85, 4: 0.9, 5: 0.8, 6: 0.6, 7: 0.5}, 0.6, 0.30, 0.3, 200, 0.5, 0.75, 0.5, 0.5, 72, 14; utc_now, iso, load_json = (lambda: cp.utc_now(floor_sec=True)), cp.utc_iso, (lambda path: json.loads(path.read_bytes().decode("utf-8"))); clip = lambda value, low, high: 0.0 if value is None or not math.isfinite(value) else max(0.0, min(1.0, (value - low) / (high - low))); _fact_revision_key, _fact_operand, _latest_facts, _canonical_day, _near = cp.fact_revision_key, cp.fact_operand, cp.latest_facts, cp.canonical_day, cp.near_period; _iso_end, _finite, _req, _try = (lambda row: _canonical_day(row.get("end"))), (lambda value: cp.finite_float(value, allow_str=True)), cp.req, cp.try_do
cik_index = lambda captured=None: {sym: cik for cik, sym, _, _ in cp.iter_sec_tickers(load_json(captured.operand("tickers") if captured else TICKERS))}
def companyfacts(cik: int, fetch: Callable[[str], bytes] | None, max_age_hours: float = 20, *, captured=None) -> dict[str, Any] | None:
    if captured is not None: return load_json(it) if (it := captured.operand(f"facts/CIK{cik:010d}")).exists() else None
    if (path := CACHE / "companyfacts" / f"CIK{cik:010d}.json").exists() and time.time() - path.stat().st_mtime < max_age_hours * 3600: return load_json(path)
    if fetch is None or (raw := _try(lambda: fetch(COMPANYFACTS.format(cik=cik)))) is None: return load_json(path) if path.exists() else None
    path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(raw); return json.loads(raw.decode("utf-8"))
def _quarter_series(facts: dict[str, Any], tags: list[tuple[str, str]]) -> tuple[str | None, dict[str, dict[str, Any]]]:
    found, parsed, peer_ann, (lo, hi), ord_of, froot = [], [], {}, cp.Q4_NEIGHBOUR_BOUNDS, cp._day_ord, facts.get("facts", {}); [parsed.append((taxonomy, tag, unit, *(b := cp.scan_unit_quarter_buckets(rows, unit)))) or peer_ann.setdefault((taxonomy, unit), []).extend(b[3]) for taxonomy, tag in tags for unit, rows in froot.get(taxonomy, {}).get(tag, {}).get("units", {}).items()]
    for taxonomy, tag, unit, series, six_m, nine_m, annual, conflicted in parsed:
        series.update(cp.derive_q4_candidates(series, annual, nine_m, conflicted, unit))
        if len(peer_ann[(taxonomy, unit)]) > len(annual): [series.__setitem__(e, q4) for e, q4 in cp.derive_q4_candidates(series, peer_ann[(taxonomy, unit)], nine_m, conflicted, unit).items() if e not in series and q4["val"] > 0 and (not (nbs := [r["val"] for k, r in series.items() if 65 <= abs(ord_of(k) - ord_of(e)) <= 125 and r["val"] > 0]) or all(lo * nb <= q4["val"] <= hi * nb for nb in nbs))]
        series.update(cp.derive_q2_q3_candidates(series, six_m, nine_m, conflicted, unit))
        if six_m: start_map = {r["start"]: r for r in series.values() if not r.get("derived") and r.get("start")}; [series.__setitem__(q1_end, q1_row) for q1_end, q1_row in cp.derive_q1_candidates(series, six_m, conflicted, unit).items() if (val := q1_row["val"]) > 0 and (prev := _near(series, q1_end, 91), q2 := start_map.get(date.fromordinal(ord_of(q1_end) + 1).isoformat())) and (not (nbs := [v for v in (prev["val"] if prev else None, q2["val"] if q2 else None) if v is not None and v > 0]) or any(lo * nb <= val <= hi * nb for nb in nbs))]
        if len(series) >= 5: found.append((f"{taxonomy}:{tag}", unit, series))
    if len(found) <= 1: return (found[0][0], found[0][2]) if found else (None, {})
    floor = date.fromordinal(max(ord_of(max(s)) for _, _, s in found) - 100).isoformat(); pool = [(nm, u, s) for nm, u, s in found if max(s) >= floor]; contig = lambda s, u: bool(cp.quarters_of({e: r["val"] for e, r in s.items() if r.get("unit") == u}, max(s))); nm, _, ser = pool[0] if len(pool) == 1 else max(pool, key=lambda it: (it[1] == "USD", contig(it[2], it[1]), cp.ttm_sum(it[2]) or 0.0, -found.index(it))); return nm, ser
def _instant_series(facts: dict[str, Any], tags: list[tuple[str, str]]) -> tuple[str | None, list[dict[str, Any]]]:
    for tax, tag in tags:
        for unit, rows in facts.get("facts", {}).get(tax, {}).get(tag, {}).get("units", {}).items():
            conflicted: set[str] = set(); by_end = {r["end"]: r for r in _latest_facts(rows, duration=False, conflicted_ends=conflicted, sort_output=False)}
            for r in rows:
                if not isinstance(r, dict) or not _iso_end(r) or r.get("filed") is not None or r["end"] in conflicted or (v := cp.finite_float(r.get("val"))) is None or ((prev := by_end.get(r["end"])) is not None and prev["filed"] is not None): continue
                und = {**r, "filed": None}
                if prev is not None and prev["val"] != v: by_end.pop(r["end"]); conflicted.add(r["end"])
                else: by_end[r["end"]] = max(prev, und, key=_fact_revision_key) if prev else und
            if by_end: return f"{tax}:{tag}", [{**by_end[e], "unit": unit} for e in sorted(by_end)]
    return None, []
_shares_yoy = lambda current, prior: y if (y := cp.yoy_ratio(current, prior)) is not None and -0.5 < y < 5.0 else None
def sec_fundamentals(ticker: str, cik: int, facts: dict[str, Any], *, revenue_series: tuple[str | None, dict[str, dict[str, Any]]] | None = None) -> dict[str, Any] | None:
    tag, revenue = revenue_series if revenue_series is not None else _quarter_series(facts, REVENUE_TAGS)
    if not revenue or not (yago := _near(revenue, latest := max(revenue), 364)) or not yago["val"]: return None
    ord_of, cur = cp._day_ord, revenue[latest]; prev = _near(revenue, latest, 91); pyago = _near(revenue, prev["end"], 364) if prev else None; yoy, yoy_prev = cur["val"] / yago["val"] - 1, (prev["val"] / pyago["val"] - 1 if prev and pyago and pyago["val"] else None); _, gross = _quarter_series(facts, GROSS_TAGS); _, cost = _quarter_series(facts, COST_TAGS); margin = lambda end: cp.gross_margin_from(revenue[end]["val"], gross[end]["val"] if end in gross else None, cost[end]["val"] if end in cost else None) if end and end in revenue else None; gm, gm_prior = margin(latest), margin(yago.get("end")); _, rpo = _instant_series(facts, RPO_TAGS); rpo_yoy, rpo_prior = (rpo[-1]["val"] / ear[-1]["val"] - 1, ear[-1]) if len(rpo) >= 2 and (ear := [r for r in rpo if abs((ord_of(rpo[-1]["end"]) - ord_of(r["end"])) - 365) <= 45]) and ear[-1]["val"] else (None, None); shares: list[dict[str, Any]] = []
    for tax, st in SHARES_TAGS:
        for unit, rows in facts.get("facts", {}).get(tax, {}).get(st, {}).get("units", {}).items():
            be: dict[str, dict[str, Any]] = {}; [be.__setitem__(r["end"], {**r, "unit": unit}) for r in rows if _try(lambda r=r: _canonical_day(r["end"]) and r.get("val") is not None, False, (KeyError, TypeError)) and ((ps := be.get(r["end"])) is None or str(r.get("filed", "")) >= str(ps.get("filed", "")))]
            if be: shares = [be[e] for e in sorted(be)]; break
        if shares: break
    shares_yoy = _shares_yoy(last["val"], min(ear, key=lambda r: abs((ord_of(last["end"]) - ord_of(r["end"])) - 365))["val"]) if (cover := [r for r in shares if 0 <= (ord_of(r["end"]) - ord_of(latest)) <= DEI_COVER_MAX_LAG_DAYS]) and (last := cover[0]) and (ear := [r for r in shares if 300 <= (ord_of(last["end"]) - ord_of(r["end"])) <= 430]) else None; shares_basis = "OUTSTANDING" if shares_yoy is not None else None
    if shares_basis is None:
        dil: dict[str, Any] = {}; [[dil.__setitem__(r["end"], r) for r in urows if _try(lambda r=r: _canonical_day(r["end"]) and _canonical_day(r.get("start")) and r.get("val") is not None and 80 <= (ord_of(r["end"]) - ord_of(r["start"])) <= 100, False, (KeyError, TypeError, ValueError)) and ((pr := dil.get(r["end"])) is None or str(r.get("filed", "")) >= str(pr.get("filed", "")))] for urows in facts.get("facts", {}).get(DILUTED_SHARES_TAG[0], {}).get(DILUTED_SHARES_TAG[1], {}).get("units", {}).values()]; tgt = ord_of(latest) - 365
        if latest in dil and (cands := [e for e in dil if e != latest and abs(ord_of(e) - tgt) <= 20]) and (shares_yoy := _shares_yoy(dil[latest]["val"], dil[min(cands, key=lambda e: abs(ord_of(e) - tgt))]["val"])) is not None: shares_basis = "DILUTED_WEIGHTED_AVERAGE"
    tqs = cp.quarters_of({e: r["val"] for e, r in revenue.items() if r.get("unit") == cur["unit"]}, latest); return {"source": "SEC EDGAR XBRL companyfacts", "source_url": COMPANYFACTS.format(cik=cik), "revenue_tag": tag, "quarter": cur.get("fp"), "quarter_end": cur.get("end"), "filed": cur.get("filed"), "form": cur.get("form"), "revenue": cur["val"], "revenue_unit": cur["unit"], "revenue_yoy": yoy, "revenue_yoy_prev": yoy_prev, "revenue_operands": cur.get("operands", [_fact_operand(cur, cur["unit"])]), "gross_margin": gm, "gross_margin_change": (gm - gm_prior) if gm is not None and gm_prior is not None else None, "rpo_yoy": rpo_yoy, "shares_yoy": shares_yoy, "shares_basis": shares_basis, "rpo": rpo[-1]["val"] if rpo else None, "rpo_unit": rpo[-1]["unit"] if rpo else None, "rpo_end": rpo[-1]["end"] if rpo else None, "rpo_filed": rpo[-1]["filed"] if rpo else None, "rpo_prior_filed": rpo_prior["filed"] if rpo_prior else None, "rpo_prior": rpo_prior["val"] if rpo_prior else None, "rpo_prior_end": rpo_prior["end"] if rpo_prior else None, **({"revenue_quarters": tqs} if tqs else {})}
analyst_number = lambda value: _try(lambda: None if isinstance(value, bool) else _finite(value), None, OverflowError)
def _analyst_outlook(symbol, price, r0, r1, rn, e0, e1, en, target, tn, asof): cnt, pos = (lambda v: int(n) if (n := _finite(v) if not isinstance(v, bool) else None) is not None and n > 0 and n == int(n) else None), (lambda x: x is not None and math.isfinite(x) and x > 0); rn, en, tn = cnt(rn), cnt(en), cnt(tn); rg = _finite(r1 / r0 - 1) if pos(r0) and pos(r1) else None; e0, e1 = (None, None) if en is None else (e0, e1); eg = _finite(e1 / e0 - 1) if pos(e0) and pos(e1) else None; target, tn = (None, None) if not pos(target) or tn is None else (target, tn); upside = _finite(target / price - 1) if target is not None and pos(price) else None; return None if rg is None and e1 is None and target is None else {"source": "Yahoo Finance analyst estimates (unofficial)", "source_url": f"https://finance.yahoo.com/quote/{symbol}/analysis", "asof": asof, "revenue_fy0": r0, "revenue_fy1": r1, "revenue_growth": rg, "revenue_analysts": rn, "eps_fy0": e0, "eps_fy1": e1, "eps_growth": eg, "eps_analysts": en, "target_mean": target, "target_analysts": tn, "price": price, "target_upside": upside}
def yahoo_consensus(ticker: Any, symbol: str, price: float | None, info: dict[str, Any] | None, *, as_of: datetime | None = None) -> dict[str, Any] | None: pair = lambda f: _try(lambda: (lambda fr, row: (row(fr, "0y")[0], *row(fr, "+1y")))(getattr(ticker, f), lambda fr, p: (None, None) if fr is None or getattr(fr, "empty", True) or p not in fr.index else (analyst_number(fr.loc[p].get("avg")), analyst_number(fr.loc[p].get("numberOfAnalysts")))), (None, None, None)); r0, r1, rn = pair("revenue_estimate"); e0, e1, en = pair("earnings_estimate"); info = info or {}; return _analyst_outlook(symbol, price, r0, r1, rn, e0, e1, en, analyst_number(info.get("targetMeanPrice")), analyst_number(info.get("numberOfAnalystOpinions")), (as_of or utc_now()).date().isoformat())
def nasdaq_consensus(symbol: str, price: float | None, fetch_json: Callable[[str], Any] | None = None) -> dict[str, Any] | None:
    if "." in symbol: return None
    get = lambda k: (lambda u: fetch_json(u) if fetch_json else json.loads(cp.open_nasdaq(urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0 (InvestorIntelligence public observation)", "Accept": "application/json"}), timeout=30).__enter__().read().decode("utf-8")))(NASDAQ_ANALYST.format(symbol=urllib.parse.quote(symbol.replace("-", ".").lower()), kind=k)); out: dict[str, Any] = {"source": "Nasdaq.com analyst estimates", "asof": utc_now().date().isoformat(), "source_url": f"https://www.nasdaq.com/market-activity/stocks/{symbol.replace('-', '.').lower()}/analyst-research"}; _try(lambda: (tgt := _finite((ov := (get("targetprice").get("data") or {}).get("consensusOverview") or {}).get("priceTarget"))) and tgt > 0 and out.update(target_mean=tgt, target_analysts=sum(int(ov.get(k) or 0) for k in ("buy", "hold", "sell")) or None, target_upside=tgt / price - 1 if price and price > 0 else None)); _try(lambda: len(eps := [(_finite(r.get("consensusEPSForecast")), _finite(r.get("noOfEstimates")), str(r.get("fiscalEnd") or "")) for r in (((get("earnings-forecast").get("data") or {}).get("yearlyForecast") or {}).get("rows") or [])[:2]]) == 2 and eps[0][0] and eps[1][0] and out.update(eps_fy0=eps[0][0], eps_fy1=eps[1][0], eps_fiscal_end=eps[1][2][:20], eps_analysts=int(eps[1][1]) if eps[1][1] else None, eps_growth=eps[1][0] / eps[0][0] - 1 if eps[0][0] > 0 and eps[1][0] > 0 else None)); return out if ("target_mean" in out or "eps_fy1" in out) else None
def korea_orders(symbol: str, path: Path = KOREA_ORDERS) -> dict[str, Any] | None:
    if (doc := _try(lambda: load_json(path), None, (OSError, ValueError))) is None: return None
    return (lambda e: (lambda bl, ink, gd: {"kind": "BACKLOG", "amount": bl["amount"], "currency": bl["currency"], "as_of": e["period_end"], "yoy": bl.get("yoy"), "scope": e.get("scope"), "source": f"{e['document']} p.{bl['page']}", "scope_kind": "COMPANY" if e.get("scope_kind") == "COMPANY" else "SEGMENT", "yoy_evidence": bl.get("evidence"), "source_url": e["source_url"], "intake_quarter": None if not ink else {"amount": ink["amount"], "yoy": ink.get("yoy")}, "guidance": None if not gd else {k: gd.get(k) for k in ("kind", "year", "amount", "previous")}})(e["backlog"], e.get("intake_quarter"), e.get("guidance")))(entry) if (entry := doc.get("companies", {}).get(symbol)) else ({"kind": "NOT_DISCLOSED", "reason": r} if (r := doc.get("unavailable", {}).get(symbol)) else None)
outlook = lambda symbol, fund, consensus, second=None, *, captured=None: {"orders": {"kind": "RPO", "amount": fund["rpo"], "currency": fund.get("rpo_unit"), "as_of": fund.get("rpo_end"), "yoy": fund.get("rpo_yoy"), "source": fund["source"], "source_url": fund["source_url"], "scope_kind": "COMPANY", "yoy_prior_amount": fund.get("rpo_prior"), "yoy_prior_as_of": fund.get("rpo_prior_end")} if fund and fund.get("rpo") else (korea_orders(symbol, captured.operand("korea_orders") if captured else KOREA_ORDERS) if symbol.endswith((".KS", ".KQ")) else None), "consensus": consensus, "scenarios": [{"kind": k, "change": consensus[f]} for k, f in (("REVENUE_CONSTANT_PS", "revenue_growth"), ("EPS_CONSTANT_PE", "eps_growth"), ("ANALYST_TARGET", "target_upside")) if consensus and consensus.get(f) is not None], "consensus_second": second}; _yahoo_trend_quarters = lambda revenue, latest_end, financial_currency, quote_currency: {"revenue_quarters": qs} if isinstance(financial_currency, str) and financial_currency == quote_currency and (qs := cp.quarters_of(revenue, latest_end)) else {}
def _build_yahoo_fund(symbol: str, rev_by_d: dict[date, float], gp_by_d: dict[date, float], sh_by_d: dict[date, float], latest_stmt: date, rev_eval_inp: Any, fin_ccy: Any, quote_ccy: Any, as_of: Any, off_path: Path | None) -> dict[str, Any] | None:
    if len(rev_by_d) < 5: return None
    ends = sorted(rev_by_d); end, prev = ends[-1], ends[-2]; elig = lambda d: [x for x in ends if abs((d - x).days - 365) <= 20]; ago, pago = elig(end), elig(prev); yr, pyr = (ago[-1] if ago else None), (pago[-1] if pago else None); yoy, pyoy, basis, ev, reason = (rev_by_d[end] / rev_by_d[yr] - 1 if yr and rev_by_d[yr] else None), (rev_by_d[prev] / rev_by_d[pyr] - 1 if pyr and rev_by_d[pyr] else None), "YAHOO", None, None
    if pyr is None: cur = None if latest_stmt != end else _try(lambda: official_quarterly_revenue.evaluate(symbol, rev_eval_inp, fin_ccy, yoy, as_of=as_of, path=off_path), official_quarterly_revenue.Result("INVALID_RECORD")); basis, pyoy, ev, reason = ("OFFICIAL_CURATED", cur.revenue_yoy_prev, cur.source, None) if cur and cur.reason is None else (None, None, None, "PERIOD_MISMATCH" if cur is None else cur.reason)
    gm, gmp = (gp_by_d[end] / rev_by_d[end] if gp_by_d.get(end) is not None and rev_by_d[end] else None), (gp_by_d[yr] / rev_by_d[yr] if yr and gp_by_d.get(yr) is not None and rev_by_d[yr] else None); dil = _shares_yoy(sh_by_d[end], sh_by_d[min(cands, key=lambda d: abs((end - d).days - 365))]) if end in sh_by_d and (cands := [d for d in sorted(sh_by_d) if sh_by_d[d] is not None and d != end and abs((end - d).days - 365) <= 20]) else None; return {"source": "Yahoo Finance quarterly income statement (unofficial)", "source_url": f"https://finance.yahoo.com/quote/{symbol}/financials", "quarter_end": end.isoformat(), "revenue": rev_by_d[end], "revenue_unit": quote_ccy, "revenue_yoy": yoy, "revenue_yoy_prev": pyoy, "revenue_yoy_prev_basis": basis, "revenue_yoy_prev_source": ev, **({"revenue_yoy_prev_reason": reason} if reason else {}), "gross_margin": gm, "gross_margin_change": gm - gmp if gm is not None and gmp is not None else None, "rpo_yoy": None, "shares_yoy": dil, "shares_basis": "DILUTED_WEIGHTED_AVERAGE" if dil is not None else None, **_yahoo_trend_quarters({d.isoformat(): v for d, v in rev_by_d.items()}, end.isoformat(), fin_ccy, quote_ccy)}
def yahoo_data(symbol: str, lineage: dict[str, Any] | None = None, *, config_path: Path | None = None, as_of: datetime | None = None) -> dict[str, Any]:
    import yfinance as yf; req_from, tkr, out = listing_lineage.request_start(datetime.now(timezone.utc).date()), yf.Ticker(symbol), {"symbol": symbol}; hist = tkr.history(start=req_from.isoformat(), auto_adjust=True)
    if hist is None or hist.empty or "Close" not in hist.columns or (closes := hist["Close"].dropna()).empty or (ret := listing_lineage.long_term_returns(((s.date(), float(c)) for s, c in closes.items()), lineage, req_from)).get("asof") is None: return out
    out["market"] = {"source": "Yahoo Finance adjusted daily close (unofficial)", "source_url": f"https://finance.yahoo.com/quote/{symbol}", **ret}; _try(lambda: (fi := tkr.fast_info) and out["market"].update(currency=fi.get("currency"), market_cap=float(fi.get("marketCap")) if fi.get("marketCap") else None)); info = _try(lambda: tkr.info); (out.__setitem__("name", info.get("shortName") or info.get("longName")) if isinstance(info, dict) else None); out["consensus"] = _try(lambda: yahoo_consensus(tkr, symbol, ret["price"], info, as_of=as_of)); dmap = lambda ser: {k.date() if hasattr(k, "date") else k: float(v) for k, v in ser.items()} if hasattr(ser, "items") else {}; _try(lambda: (st := tkr.quarterly_income_stmt) is not None and not st.empty and "Total Revenue" in st.index and (fund := _build_yahoo_fund(symbol, dmap(rev := st.loc["Total Revenue"].dropna().sort_index()), dmap(st.loc["Gross Profit"].dropna().sort_index() if "Gross Profit" in st.index else {}), dmap(st.loc["Diluted Average Shares"].dropna().sort_index() if "Diluted Average Shares" in st.index else {}), max(st.columns).date() if hasattr(max(st.columns), "date") else max(st.columns), rev, info.get("financialCurrency") if isinstance(info, dict) else None, out["market"].get("currency"), as_of or datetime.now(timezone.utc), config_path)) and out.__setitem__("fundamentals", fund)); return out
def _chart_bars(raw): res = json.loads(raw.decode("utf-8"))["chart"]["result"][0]; times, closes = res["timestamp"], res["indicators"].get("adjclose", [{}])[0].get("adjclose"); _req(closes is not None, "ADJUSTED_HISTORY_UNAVAILABLE"); _req(len(times) == len(closes) and len(times) <= 4096, "MARKET_HISTORY_BOUND"); return res.get("meta") or {}, [(datetime.fromtimestamp(t, timezone.utc).date(), float(c)) for t, c in zip(times, closes) if type(t) is int and c is not None and _finite(c) is not None and float(c) > 0]
def captured_yahoo_data(symbol, captured, lineage, as_of):
    out, chart = {"symbol": symbol}, captured.operand("yahoo/chart/" + symbol)
    def _go():
        meta, bars = _chart_bars(chart.read_bytes()); ret = listing_lineage.long_term_returns(bars, lineage, listing_lineage.request_start(as_of.date()))
        if ret.get("asof") is None: return
        mods = json.loads(s.read_text())["quoteSummary"]["result"][0] if (s := captured.operand("yahoo/summary/" + symbol)).exists() else {}; q, fin, num = mods.get("price") or {}, mods.get("financialData") or {}, (lambda v: analyst_number(v.get("raw")) if isinstance(v, dict) else analyst_number(v)); out["market"], out["name"] = {"source": "Yahoo Finance adjusted daily close (unofficial)", "source_url": f"https://finance.yahoo.com/quote/{symbol}", **ret, "currency": q.get("currency") or meta.get("currency"), "market_cap": num(q.get("marketCap"))}, q.get("shortName") or q.get("longName") or meta.get("shortName"); trends = (mods.get("earningsTrend") or {}).get("trend") or []; fy0, fy1 = next((x for x in trends if x.get("period") == "0y"), {}), next((x for x in trends if x.get("period") == "+1y"), {}); out["consensus"] = _analyst_outlook(symbol, ret["price"], num((fy0.get("revenueEstimate") or {}).get("avg")), num((fy1.get("revenueEstimate") or {}).get("avg")), num((fy1.get("revenueEstimate") or {}).get("numberOfAnalysts")), num((fy0.get("earningsEstimate") or {}).get("avg")), num((fy1.get("earningsEstimate") or {}).get("avg")), num((fy1.get("earningsEstimate") or {}).get("numberOfAnalysts")), num(fin.get("targetMeanPrice")), num(fin.get("numberOfAnalystOpinions")), iso(as_of)[:10])
        if (ser := captured.operand("yahoo/financials/" + symbol)).exists():
            rows = json.loads(ser.read_text())["timeseries"]["result"]; vals = {kd: {date.fromisoformat(v["asOfDate"]): num(v["reportedValue"]) for v in it.get(kd, [])} for it in rows if (kd := (it.get("meta") or {}).get("type", [None])[0]) in ("quarterlyTotalRevenue", "quarterlyGrossProfit", "quarterlyDilutedAverageShares")}
            if (rev := {d: a for d, a in vals.get("quarterlyTotalRevenue", {}).items() if a is not None}) and (fund := _build_yahoo_fund(symbol, rev, vals.get("quarterlyGrossProfit", {}), vals.get("quarterlyDilutedAverageShares", {}), max(st_p) if (st_p := {d for cols in vals.values() for d in cols} | {datetime.fromtimestamp(t, timezone.utc).date() for it in rows for t in it.get("timestamp", []) if type(t) is int}) else max(rev), rev, fin.get("financialCurrency"), out["market"].get("currency"), as_of, captured.operand("official_quarters"))): out["fundamentals"] = fund
    if chart.exists(): _try(_go, None, (KeyError, ValueError, TypeError, IndexError))
    return out
captured_usd_rate = lambda currency, captured, cache: 1.0 if not currency or currency == "USD" else cache.setdefault(currency, _try(lambda: bars[-1][1] if (bars := _chart_bars(captured.operand("fx/" + currency).read_bytes())[1]) else None, None, (OSError, ValueError, KeyError, IndexError, TypeError))) if currency not in cache else cache[currency]
def taiwan_monthly_revenue(symbols: Iterable[str], fetch_json: Callable[[str], Any] | None = None) -> dict[str, dict[str, Any]]:
    wanted: dict[str, dict[str, str]] = {}; [wanted.setdefault(p[2], {}).__setitem__(p[0], s) for s in symbols if (p := s.partition("."))[2] in TAIWAN_MONTHLY_REVENUE]; get, chg, out = fetch_json or (lambda url: json.loads(urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (InvestorIntelligence public observation)", "Accept": "application/json"}), timeout=60).__enter__().read().decode("utf-8-sig"))), (lambda v: round(n / 100, 6) if v not in (None, "") and (n := _finite(str(v).replace(",", "").strip())) is not None else None), {}
    for sid, url, codes in ((*TAIWAN_MONTHLY_REVENUE[suf], codes) for suf, codes in wanted.items()):
        for r in (rows if isinstance(rows := _try(lambda u=url: get(u)), list) else []):
            if isinstance(r, dict) and (sym := codes.get(str(r.get("公司代號", "")).strip())) and re.fullmatch(r"[0-9]{4,5}", roc := str(r.get("資料年月", "")).strip()) and 1 <= int(roc[-2:]) <= 12 and ((yoy := chg(r.get("營業收入-去年同月增減(%)"))) is not None or chg(r.get("累計營業收入-前期比較增減(%)")) is not None): out[sym] = {"source_id": sid, "source_url": url, "period": f"{int(roc[:-2]) + 1911}-{int(roc[-2:]):02d}", "revenue_yoy": yoy, "cumulative_yoy": chg(r.get("累計營業收入-前期比較增減(%)")), "currency": "TWD"}
    return out
_report_period, _label_quarter = (lambda title: f"{y.group(1)}-Q{q.group(1)}" if (y := re.search(r"\b(20\d{2})\b", title)) and (q := re.search(r"\bQ([1-4])\b", title)) else None), (lambda m: f"{m.group(2)}-Q{_ORDINAL[m.group(1).lower()]}" if m.group(1) and m.group(2) else f"{m.group(4)}-Q{m.group(3)}" if m.group(3) and m.group(4) else (f"{m.group(7)}-Q{f // 3 + 1}" if m.group(5) and m.group(7) and (f := _MONTHS.index(m.group(5).lower())) % 3 == 0 and _MONTHS.index(m.group(6).lower()) == f + 2 else None)); _report_blocks = lambda page: [(raw.lstrip().startswith("\x00") or (len(txt) <= 80 and not txt.endswith(".")), txt) for raw in _BLOCK_TAG.sub("\n", re.sub(r"(?i)<h[1-6]\b[^>]*>", "\n\x00", re.sub(r"\s+", " ", re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", page)))).split("\n") if (txt := re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", raw.replace("\x00", " ")))).strip())]
def _report_check(title: str, link: str, page: str) -> dict[str, Any] | None:
    blocks = _report_blocks(page)
    if not (period := _report_period(title)) or len(figs := [(i, m) for i, (_, t) in enumerate(blocks) for m in _NET_SALES.finditer(t)]) != 1: return None
    idx, sales = figs[0]; own, headed = [_label_quarter(l) for l in _PERIOD_LABEL.finditer(blocks[idx][1])], [ls for h, t in blocks[:idx] if h and (ls := list(_PERIOD_LABEL.finditer(t)))]; scoped = bool(headed) and all(_label_quarter(l) == period for l in headed[-1])
    if any(q != period for q in own) or not (scoped or own) or (headed and not scoped): return None
    cur, prior = (float(v.replace(",", "")) for v in sales.groups()); return {"source_id": "CISION", "source_url": link, "period": period, "revenue_yoy": round(cur / prior - 1, 6), "cumulative_yoy": None, "currency": "SEK"} if prior > 0 else None
def cision_interim_revenue(symbols: Iterable[str], now: datetime, fetch_text: Callable[[str], str] | None = None, cache_path: Path | None = CISION_CACHE, *, captured_cache=None, output_store=None) -> dict[str, dict[str, Any]]:
    get = fetch_text or (lambda url: urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (InvestorIntelligence public observation)"}), timeout=60).__enter__().read().decode("utf-8-sig", "replace")); cache = _try(lambda: json.loads(captured_cache.read_text()) if captured_cache is not None and captured_cache.exists() else json.loads(cache_path.read_text(encoding="utf-8")) if cache_path and cache_path.exists() else {}, dict, (OSError, ValueError)); cache = cache if isinstance(cache, dict) else {}; save = lambda: (_req(output_store is None, "CISION_OUTPUT_OPERAND"), _try(lambda: (cache_path.parent.mkdir(parents=True, exist_ok=True), cache_path.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")), exc=OSError) if cache_path else None); out = {}
    for sym in (s for s in symbols if s in CISION_ISSUERS):
        e = cache[sym] = dict(cache.get(sym)) if isinstance(cache.get(sym), dict) and cache[sym].get("parser") == CISION_PARSER_VERSION else {"parser": CISION_PARSER_VERSION}
        if isinstance(e.get("check"), dict) and not e.get("first_seen_at") and e.get("rss_read_at"): e["first_seen_at"] = e["rss_read_at"]
        if (rat := cp.parse_utc_iso(str(e.get("rss_read_at") or ""), strict_z=True)) is None or now - rat >= timedelta(hours=CISION_RSS_MIN_HOURS):
            e["rss_read_at"] = iso(now); save()
            def _poll():
                title, link = reps[0] if (reps := [(i.findtext("title") or "", i.findtext("link") or "") for i in ET.fromstring(get(CISION_RSS.format(slug=CISION_ISSUERS[sym]))).findall("./channel/item") if _REPORT_TITLE.search(i.findtext("title") or "") and not re.search(r"\binvitation\b", i.findtext("title") or "", re.I)]) else ("", "")
                if link.startswith("https://news.cision.com/") and link != e.get("link"):
                    e["pending"], e["attempts"] = (link, 0) if e.get("pending") != link else (e["pending"], e["attempts"])
                    if e["attempts"] < 3:
                        e["attempts"] += 1; save()
                        if ck := _report_check(title, link, get(link)): e.update(link=link, check=ck, first_seen_at=iso(now), pending=None, attempts=0)
            _try(_poll)
        if isinstance(e.get("check"), dict): out[sym] = e["check"]
    save(); return out
def korea_ir_revenue(symbol: str, quarter_end: str | None, path: Path = KOREA_FUNDAMENTALS) -> dict[str, Any] | None:
    if not isinstance(e := _try(lambda: load_json(path).get("companies", {}).get(symbol), None, (OSError, ValueError)), dict) or not quarter_end or e.get("period_end") != quarter_end: return None
    rev = e.get("revenue") or {}; cur, prior = _finite(rev.get("amount")), _finite(rev.get("prior")); return {"source_id": "COMPANY_IR_KR", "source_url": e["source_url"], "period": e["period"], "revenue_yoy": round(cur / prior - 1, 6), "cumulative_yoy": None, "currency": rev.get("currency", "KRW")} if cur and prior and prior > 0 and str(e.get("source_url", "")).startswith("https://") else None
usd_rate = lambda currency, cache: 1.0 if not currency or currency == "USD" else cache.setdefault(currency, _try(lambda: (lambda h: float(h["Close"].dropna().iloc[-1]) if not h.empty else None)(__import__("yfinance").Ticker(f"{currency}USD=X").history(period="5d")))) if currency not in cache else cache[currency]
def news_momentum(terms: list[str], fetch: Callable[[str], bytes] | None, today: date) -> dict[str, Any] | None:
    if fetch is None: return None
    wins, counts, urls = {"recent": (today - timedelta(days=30), today), "prior": (today - timedelta(days=90), today - timedelta(days=31))}, {"recent": 0, "prior": 0}, []
    if _try(lambda: [[(counts.__setitem__(lbl, counts[lbl] + int(json.loads(fetch(u := EFTS.format(query=urllib.parse.quote(f'"{term}"'), start=s.isoformat(), end=e.isoformat())).decode("utf-8"))["hits"]["total"]["value"])), urls.append(u) if lbl == "recent" else None) for lbl, (s, e) in wins.items()] for term in terms], _try_fail := object()) is _try_fail: return None
    pr = counts["prior"] / 2; return {"source": "SEC EDGAR full-text search", "source_url": urls[0] if urls else None, "terms": terms, "recent_30d": counts["recent"], "prior_60d": counts["prior"], "ratio": round(counts["recent"] / pr, 3) if pr > 0 else None}
size_score = lambda market_cap_usd: 0.0 if not market_cap_usd else next((pts for lim, pts in ((2e9, 10), (10e9, 8), (50e9, 5), (200e9, 3)) if market_cap_usd < lim), 1.0)
def capture_score(fund: dict[str, Any] | None) -> tuple[float, dict[str, float]]:
    if not fund: return 0.0, {}
    yoy, pyoy = fund.get("revenue_yoy"), fund.get("revenue_yoy_prev"); parts = {"revenue_yoy": (12, clip(yoy, 0.0, 1.0) if yoy is not None else None), "acceleration": (6, clip(yoy - pyoy, -0.20, 0.30) if yoy is not None and pyoy is not None else None), "margin_expansion": (6, clip(fund.get("gross_margin_change"), -0.05, 0.10) if fund.get("gross_margin_change") is not None else None), "backlog_growth": (6, clip(fund.get("rpo_yoy"), 0.0, 0.5) if fund.get("rpo_yoy") is not None else None)}; avail, earned = sum(w for w, v in parts.values() if v is not None), sum(w * v for w, v in parts.values() if v is not None); return (30 * earned / avail if avail else 0.0), {k: round(w * v, 2) for k, (w, v) in parts.items() if v is not None}
_b34_explicit_no_quote = lambda m: isinstance(m, dict) and m.get("no_quote_branch_v1") is True and m.get("price_state") == "NO_QUOTE" and m.get("source_rights") == "SEC_ONLY_NO_APPROVED_PRICE" and m.get("sec_accession_bound") is True and all(m.get(k) is None for k in ("price", "last_price", "quote_date", "ret_6m", "ret_1y", "cagr_2y", "cagr_listed", "market_cap"))
def long_term_gate(market: dict[str, Any] | None) -> tuple[float | None, list[str]]:
    if _b34_explicit_no_quote(market): return None, []
    if (lt := (market or {}).get("cagr_2y") if (market or {}).get("cagr_2y") is not None else (market or {}).get("cagr_listed")) is None: rs = (market or {}).get("return_reasons") or {}; return (None, ["DISTRIBUTION_IN_WINDOW"]) if "DISTRIBUTION_IN_WINDOW" in (rs.get("cagr_2y"), rs.get("cagr_listed")) else (None, ["HISTORY_OR_LINEAGE_UNVERIFIED" if not market or (market.get("lineage") or {}).get("kind", "UNKNOWN") == "UNKNOWN" else "MARKET_HISTORY_UNDER_1Y"])
    return lt, (["LONG_TERM_RETURN_NOT_POSITIVE"] if lt <= 0 else [])
def chain_weights(layers_doc: Any) -> dict[int, float]: out = dict(DEFAULT_CHAIN_WEIGHTS); [out.__setitem__(pair[0], pair[1]) for k, v in (layers_doc.get("chain_weights") if isinstance(layers_doc, dict) and isinstance(layers_doc.get("chain_weights"), dict) else {}).items() if (pair := _try(lambda k=k, v=v: (int(k), _finite(v)), None, (TypeError, ValueError))) and pair[0] in out and pair[1] is not None and 0.0 <= pair[1] <= 1.0]; return out
_parse_day = lambda value: _try(lambda: date.fromisoformat(str(value)[:10]), None, (TypeError, ValueError))
def direction_factor(pos: dict[str, Any] | None) -> tuple[float, list[str]]: p = pos or {}; prior, chg, puts, lv = _finite(p.get("prior_shares")), _finite(p.get("shares_change")), _finite(p.get("put_notional_usd")), _finite(p.get("long_value_usd")); trim = prior is not None and chg is not None and prior > 0 and chg / prior <= -TRIM_CUT; hedged = puts is not None and lv is not None and lv > 0 and puts >= HEDGE_RATIO * lv; return (TRIM_FACTOR if trim else 1.0) * (HEDGE_FACTOR if hedged else 1.0), [*("TRIM" for _ in (1,) if trim), *("HEDGED" for _ in (1,) if hedged)]
effective_13f_weight = lambda pos, filing, now: (0.0, None) if not pos else ((0.0, "STALE_13F") if (per := _parse_day((filing or {}).get("period"))) is not None and (now.date() - per).days > STALE_13F_DAYS else (max(0.0, _finite(pos.get("long_weight")) or 0.0) * min(1.0, (1.0 if (f := _finite(pos.get("currency_factor"))) is None else clip(f, 0.0, 1.0)) * direction_factor(pos)[0]), None)); fund_lead_part = lambda w_eff: FUND_LEAD_MAX * math.sqrt(clip(w_eff, 0.0, FUND_WEIGHT_CAP))
serenity_mirror_factor = lambda source, now: 0.0 if not (raw := (source or {}).get('latest_post_at')) or (lat := _try(lambda: datetime.fromisoformat(str(raw).replace('Z', '+00:00')), None, (ValueError, TypeError))) is None or lat.tzinfo is None or ((age := (now - lat)).total_seconds() < -300) else 1.0 if age <= timedelta(hours=MIRROR_FRESH_HOURS) else 0.5 if age <= timedelta(days=MIRROR_STALE_DAYS) else 0.0
serenity_intensity_eff = lambda sig, mirror_factor: (_finite((sig or {}).get("intensity")) or 0.0) * mirror_factor
serenity_excluded = lambda sig: False if not sig or sig.get("stance") != "BEARISH" else ((bear >= 2 * bull and (sig.get("bearish") or 0) >= 2) if (bull := _finite(sig.get("bullish_decayed"))) is not None and (bear := _finite(sig.get("bearish_decayed"))) is not None else ((sig.get("bearish") or 0) >= 3 and (sig.get("bullish") or 0) == 0))
company_lead = lambda sig, pos, max_intensity, mirror_factor, archetype, filing=None, now=None: ((0.7 * clip(serenity_intensity_eff(sig, mirror_factor), 0.0, max_intensity * 0.5) * (0.3 if sig.get("stance") == "BEARISH" else 1.0) if sig else 0.0) + (fund_lead_part(effective_13f_weight(pos, filing, now or utc_now())[0]) if pos else 0.0)) * (30 if archetype == "EXPLOSION" else 20)
def layer_fund_weight(rows: Iterable[dict[str, Any]], filing: dict[str, Any] | None, now: datetime) -> tuple[float, float]: ps = [pos for r in rows if (pos := r.get("leopold"))]; return sum(_finite(p.get("long_weight")) or 0.0 for p in ps), sum(effective_13f_weight(p, filing, now)[0] for p in ps)
market_window_summary = lambda scored: {"positive_share": sum(n > 0 for n in vals) / len(vals) if (vals := [n for r in scored if isinstance(r.get("market"), dict) and (n := _finite(r["market"].get("ret_6m"))) is not None]) else None, "median_ret_6m": statistics.median(vals) if vals else None, "count_used": len(vals), "unknown_count": len(scored) - len(vals), "scored_universe_count": len(scored)}
def build(fetch: Callable[[str], bytes] | None, now: datetime, with_news: bool = True, *, captured=None, cision_outputs=None) -> dict[str, Any]:
    if captured is not None:
        from publish_sealed_snapshot import CapturedPublicationInputs; _req(type(captured) is CapturedPublicationInputs, "RANKING_CAPTURE_OPERAND")
    import core_primitives as active_pool
    act_doc = load_actions_bytes(captured.operand("corporate_actions").read_bytes(), today=now.date()) if captured is not None else load_actions(today=now.date()); pending_t, act_notes, dists = pending_targets(act_doc), public_notes(act_doc, asof=now.date()), completed_distributions(act_doc, asof=now.date()); ent_ev = load_evidence_document(captured.operand("entitlement_evidence") if captured is not None and "entitlement_evidence" in captured.manifest() else (DISTRIBUTION_EVIDENCE if captured is None else None)); layers_doc = load_json(captured.operand("layers") if captured else LAYERS); layers_doc = layers_doc if captured else active_pool.apply_pool(LAYERS.parent.parent, layers_doc); pool_rank = {} if captured else {m["symbol"].upper(): m["rank"] for m in (active_pool.load(LAYERS.parent.parent) or {"members": []})["members"]}; ev_reg = load_json(captured.operand("reviewed_events") if captured is not None else ROOT / "config/public-reviewed-events-v1.json"); layers, cwb = layers_doc["layers"], chain_weights(layers_doc); src_ser, src_leo = captured.operand("serenity") if captured else SERENITY, captured.operand("leopold") if captured else LEOPOLD; ser, leo = (load_json(src_ser) if src_ser.exists() else {"signals": [], "source": None}), (load_json(src_leo) if src_leo.exists() else {"positions": [], "filing": None}); ser_by, leo_by, ciks = {r["symbol"]: r for r in ser["signals"]}, ({r["ticker"]: r for r in leo["positions"] if r.get("ticker")} if leo.get("refresh_status") != "PARTIAL" else {}), cik_index(captured); members: dict[str, Any] = {}; [members.setdefault(cap["symbol"], {"layer": l, "capturer": cap}) for l in layers for cap in l["capturers"]]; rev_events, disc_cands = [], []; ev_src = captured.operand("event_feed") if captured is not None and "event_feed" in captured.manifest() else ((ROOT / "data/cache/public_event_research_latest.json") if captured is None else None)
    if ev_src is not None and ev_src.exists():
        try: pub = load_json(ev_src); _req(pub.get("schema") == public_event_research.SCHEMA and pub.get("generated_for", "") <= now.date().isoformat() and isinstance(pub.get("events"), list), "PUBLIC_EVENT_FEED_INVALID"); rev_events, disc_cands = pub["events"], public_event_research.open_discovery(pub.get("discovered_candidates", []), cutoff=now.date())
        except (OSError, ValueError, KeyError, AttributeError): raise ValueError("PUBLIC_EVENT_FEED_INVALID") from None
    cand_rows = load_json(captured.operand("open_candidates") if captured is not None else ROOT / "config/reviewed-open-candidates-v1.json"); layer_by = {l["id"]: l for l in layers}; [members.__setitem__(c["symbol"], {"layer": layer_by[c["layer_id"]], "capturer": {k: c[k] for k in ("symbol", "role", "role_zh", "source_url", "source_date")}}) for c in public_event_research.admitted_candidate_rows(cand_rows, cutoff=now.date(), layer_ids=set(layer_by)) if c["symbol"] not in members and c["symbol"] in ciks]; fx, companies = {}, {}; official = ({**taiwan_monthly_revenue(members, lambda u: json.loads(captured.operand("http/" + u).read_bytes().decode("utf-8-sig"))), **cision_interim_revenue(members, now, lambda u: fetch(u).decode("utf-8-sig", "replace"), cache_path=None, captured_cache=captured.operand("cision"), output_store=cision_outputs)} if captured else {**taiwan_monthly_revenue(members), **cision_interim_revenue(members, now)}); lineages = listing_lineage.load(captured.operand("lineage") if captured else None)
    for sym, m in members.items():
        data, cik = (captured_yahoo_data(sym, captured, lineages.get(sym), now) if captured else yahoo_data(sym, lineages.get(sym), as_of=now)), (ciks.get(sym) if "." not in sym else None); fund = (sec_fundamentals(sym, cik, fdoc) if cik and (fdoc := companyfacts(cik, fetch, captured=captured)) else None) or data.get("fundamentals"); fund = {**fund, "cross_check": ck} if fund and (ck := official.get(sym) or korea_ir_revenue(sym, fund.get("quarter_end"), captured.operand("korea_fundamentals") if captured else KOREA_FUNDAMENTALS)) else fund; mkt = data.get("market")
        if mkt is not None and sym in dists and not _b34_explicit_no_quote(mkt): mkt = data["market"] = apply_qualified_market(mkt, dists[sym], ent_ev.get(sym))
        cap, ccy = (mkt.get("market_cap"), mkt.get("currency")) if mkt else (None, None); rate = captured_usd_rate(ccy, captured, fx) if captured else usd_rate(ccy, fx); companies[sym] = {"symbol": sym, "name": data.get("name") or m["capturer"].get("role"), "layer": m["layer"]["id"], "role": m["capturer"]["role"], "role_zh": m["capturer"].get("role_zh"), "role_source": {"url": m["capturer"]["source_url"], "date": m["capturer"]["source_date"]}, "fundamentals": fund, "market": mkt, "market_cap_usd": cap * rate if cap and rate else None, "outlook": outlook(sym, fund, data.get("consensus"), nasdaq_consensus(sym, (data.get("market") or {}).get("price"), (lambda u: json.loads(captured.operand("http/" + u).read_text())) if captured else None), captured=captured), "serenity": ser_by.get(sym), "leopold": leo_by.get(sym), "latest_event": public_event_research.latest_event(rev_events, symbol=sym, cutoff=now.date(), reviewed_events=ev_reg), **({"corporate_action": act_notes[sym]} if sym in act_notes else {})}
    [c.__setitem__("screen_conditions", evaluate(c["fundamentals"], c["market"], cutoff=now.date(), symbol=c["symbol"])) for c in companies.values()]; max_int, mirror, filing, industry = max((r["intensity"] for r in ser["signals"]), default=1.0) or 1.0, serenity_mirror_factor(ser.get("source"), now), leo.get("filing"), []
    for l in layers: rows = [c for c in companies.values() if c["layer"] == l["id"]]; yoys, accels, six = [c["fundamentals"]["revenue_yoy"] for c in rows if c["fundamentals"] and c["fundamentals"].get("revenue_yoy") is not None], [c["fundamentals"]["revenue_yoy"] - c["fundamentals"]["revenue_yoy_prev"] for c in rows if c["fundamentals"] and c["fundamentals"].get("revenue_yoy") is not None and c["fundamentals"].get("revenue_yoy_prev") is not None], [c["market"]["ret_6m"] for c in rows if c["market"] and c["market"].get("ret_6m") is not None]; fw_raw, fw = layer_fund_weight(rows, filing, now); sh = sum(serenity_intensity_eff(c["serenity"], mirror) for c in rows); news = news_momentum(l["filing_terms"], fetch, now.date()) if with_news else None; nr, myoy, macc, cw = (news or {}).get("ratio"), (statistics.median(yoys) if yoys else None), (statistics.median(accels) if accels else None), cwb.get(l["chain_rank"], CHAIN_WEIGHT_FALLBACK); industry.append({"id": l["id"], "name_zh": l["name_zh"], "chain": l["chain"], "chain_rank": l["chain_rank"], "leopold_constraint": l["leopold_constraint"], "leopold_constraint_zh": l.get("leopold_constraint_zh"), "heat": round(10 * clip(myoy, 0.0, 0.8) + 5 * clip(macc, -0.15, 0.25) + 5 * clip(nr, 0.8, 1.6) + 5 * clip(fw, 0.0, 0.3), 2), "explosiveness": round(35 * cw + 25 * clip(fw, 0.0, 0.4) + 20 * clip(macc, -0.15, 0.25) + 10 * clip(nr, 0.8, 1.6) + 10 * clip(sh / max_int, 0.0, 2.0), 1), "companies": len(rows), "median_revenue_yoy": myoy, "median_acceleration": macc, "median_return_6m": statistics.median(six) if six else None, "fund_13f_weight": round(fw_raw, 4), "fund_13f_weight_effective": round(fw, 4), "serenity_heat": round(sh, 2), "news": news})
    heat_by = {r["id"]: r["heat"] for r in industry}; industry.sort(key=lambda r: -r["explosiveness"]); [r.__setitem__("rank", rk) for rk, r in enumerate(industry, 1)]; digest, act_src = (lambda v: cp.sha256_hex(json.dumps(v, sort_keys=True, ensure_ascii=True, allow_nan=False, default=str, separators=(",", ":")))), {**act_doc, "entries": [{k: v for k, v in e.items() if k != "flags"} for e in act_doc["entries"]]}; fps = [{"symbol": name, "prices": digest({k: v for k, v in mkt.items() if k not in {"history_request_start", "history_truncated"}} if isinstance(mkt := val.get("market"), dict) else mkt), "filings": digest(val.get("fundamentals")), "serenity": source_input_sha256(val.get("serenity")), "leopold": digest({k: v for k, v in pos.items() if k != "stale_quarter_factor"} if isinstance(pos := val.get("leopold"), dict) else pos), "events": digest({"reviewed": val.get("latest_event"), "corporate": val.get("corporate_action"), "pending_target": {k: v for k, v in ps.items() if k != "flags"} if (ps := pending_t.get(name)) is not None else None})} for name, val in sorted(companies.items())]; leo_src = {k: v for k, v in leo.items() if k not in {"generated_at", "stale_quarter", "freshness_status", "caveat", "regime_review_overdue"}}; leo_src["positions"] = [{k: v for k, v in r.items() if k != "stale_quarter_factor"} for r in leo.get("positions", [])]; (leo_src.__setitem__("regime", {k: v for k, v in leo_src["regime"].items() if k != "review_overdue"}) if isinstance(leo_src.get("regime"), dict) else None); scored, excluded = [], []
    for c in companies.values():
        if (pend := pending_t.get(c["symbol"])) is not None: excluded.append({"symbol": c["symbol"], "reasons": ["DEAL_PENDING_TARGET"], "reason_zh": "併購待完成，暫不納入排行", "acquirer": pend["acquirer_symbol"], "kind": pend["kind"], "ratio": pend["exchange_ratio"], "expected_close": pend["expected_close"], "source_url": pend["source_url"], **({"corporate_action": c["corporate_action"]} if "corporate_action" in c else {})}); continue
        mkt, fund, sig, pos = c["market"], c["fundamentals"], c["serenity"], c["leopold"]; lt, reasons = long_term_gate(mkt); (reasons.append("SERENITY_BEARISH") if serenity_excluded(sig) else None)
        if reasons: excluded.append({"symbol": c["symbol"], "reasons": reasons, **({"corporate_action": c["corporate_action"]} if "corporate_action" in c else {})}); continue
        cap, cdet = capture_score(fund); nq = _b34_explicit_no_quote(mkt); arch = "SEC_NO_QUOTE_UNKNOWN_CAP" if nq else ("EXPLOSION" if c["market_cap_usd"] and c["market_cap_usd"] < EXPLOSION_CAP_USD else "COMPOUNDER"); w = {"capture": 15, "lead": 30, "confirm": 20} if arch == "EXPLOSION" else {"capture": 30, "lead": 20, "confirm": 15}; cap *= w["capture"] / 30; lead = company_lead(sig, pos, max_int, mirror, arch, filing, now); syoy, lh = (fund or {}).get("shares_yoy"), heat_by.get(c["layer"], 0); pen = (0 if syoy is None else (4 if syoy > 0.15 else 2 if syoy > 0.05 else 0)) + (3 if sig and sig.get("financing_concerns", 0) >= 3 and sig["financing_concerns"] >= 0.2 * sig.get("mentions", 1) else 0)
        if nq: denom = 100.0 - w["confirm"] - 10.0; tot, sp = (lh + cap + lead - pen) * 100.0 / denom, {"layer_heat": lh, "capture": round(cap, 2), "capture_detail": cdet, "lead": round(lead, 2), "confirmation": None, "size": None, "penalty": pen, "no_quote_method": "B34_SEC_ONLY_EXPLICIT_NO_QUOTE_V1", "renorm_denominator": denom}
        else: conf = w["confirm"] * (0.55 * clip(mkt.get("ret_6m"), -0.2, 1.0) + 0.45 * clip(mkt.get("ret_1y"), 0.0, 2.0)); sz = size_score(c["market_cap_usd"]); tot, sp = lh + cap + lead + conf + sz - pen, {"layer_heat": lh, "capture": round(cap, 2), "capture_detail": cdet, "lead": round(lead, 2), "confirmation": round(conf, 2), "size": sz, "penalty": pen}
        c.update(long_term_return=lt, archetype=arch, direction_reason=direction_factor(pos)[1], score=round(max(0.0, tot), 1), score_parts=sp); scored.append(c)
    scored.sort(key=(lambda c: (pool_rank.get(c["symbol"].upper(), 10 ** 6), -c["score"], c["symbol"])) if pool_rank else (lambda c: (-c["score"], c["symbol"]))); top, per_layer, overflow = [], {}, []; [((top.append(c), per_layer.__setitem__(c["layer"], per_layer.get(c["layer"], 0) + 1)) if len(top) < TOP_N and (pool_rank or per_layer.get(c["layer"], 0) < MAX_PER_LAYER) else overflow.append(c)) for c in scored]; [c.__setitem__("rank", rk) for rk, c in enumerate(top, 1)]
    return {"schema": "v213-bottleneck-top20-v3", "generated_at": iso(now), "method": "bottleneck-explosion-v3", "leads": {"serenity": ser.get("source"), "leopold": {"filing": leo.get("filing"), "caveat": leo.get("caveat")}}, "layers_source": "config/bottleneck-layers-v3.json", "top": top, "industries": industry, "market_window": market_window_summary(scored), "watch": [{"symbol": c["symbol"], "score": c["score"], "layer": c["layer"]} for c in overflow[:10]], "screener_shadow": [{"symbol": c["symbol"], "conditions": c["screen_conditions"]} for c in sorted(companies.values(), key=lambda x: x["symbol"])], "candidate_fingerprints": fps, "discovered_candidates": disc_cands, "input_context": {"prices": {r["symbol"]: r["prices"] for r in fps}, "filings": {r["symbol"]: r["filings"] for r in fps}, "serenity": source_input_sha256(ser), "leopold": digest(leo_src), "events": digest({"actions": act_src, "events": rev_events, "reviewed_registry": ev_reg, "candidates": cand_rows}), "context": {"layers": digest(layers_doc), "lineages": digest(lineages), "fx": digest(fx), "news": digest({r["id"]: r["news"] for r in industry}), "serenity_source_provenance": "ARCHIVE_ONLY_NOT_DIRECTLY_VERIFIED" if ser.get("schema_version") == 4 else "CAPTURED_OPERAND_UNVERIFIED"}}, "all_scores": [{"symbol": c["symbol"], "score": c["score"], "layer": c["layer"], "archetype": c["archetype"], "parts": c["score_parts"]} for c in scored], "excluded": excluded}
MOD_THERMAL_EX_DATE = date(2026, 10, 2); MOD_SOURCE, MOD_TERMS_SOURCE, THRM_FINAL_SOURCE = "https://www.sec.gov/Archives/edgar/data/67347/000110465926112870/tm2626618d1_8k.htm", "https://www.sec.gov/Archives/edgar/data/67347/000110465926108614/tm2625565d1_ex99-1.htm", "https://www.sec.gov/Archives/edgar/data/903129/000119312526410776/d214921dex991.htm"; UNAVAILABLE_REASON_ZH = "尚缺可核對的一手歷史收盤價、完整配息與拆股紀錄及衍生報酬公開使用權；零股另須實際淨現金證明，跨配發權益日報酬暫不顯示。"
WINDOWS, SHA256, RECEIPT_FIELDS, _PRIMARY_HOSTS, _day = {"ret_6m": (182, False), "ret_1y": (365, False), "cagr_2y": (730, True)}, re.compile(r"[0-9a-f]{64}\Z"), frozenset({"evidence_sha256", "approved_on", "rights_scope", "primary_documents"}), {"www.sec.gov", "www.nyse.com", "www.nasdaq.com", "api.nasdaq.com"}, cp.parse_iso_day
_sha_hex, _ann, _excerpt_in = (lambda v: isinstance(v, str) and bool(SHA256.fullmatch(v))), (lambda num, days, ann: (1 + num) ** (365.25 / days) - 1 if ann else num), (lambda ex, body: isinstance(ex, str) and bool(ex) and ex in body)
_decimal = lambda value, *, positive=False: None if type(value) not in (int, float, str) or len(str(value)) > 64 or (n := _try(lambda: Decimal(str(value)), None, InvalidOperation)) is None else None if not n.is_finite() or n < 0 or (positive and n == 0) else n if n == 0 or -12 <= n.adjusted() <= 12 else None
_digest, _primary_url = (lambda value: _try(lambda: cp.sha256_hex(cp.canon_bytes(value, ensure_ascii=True, allow_nan=False)), None, (TypeError, ValueError, UnicodeError, RecursionError))), (lambda value: bool(isinstance(value, str) and len(value) <= 400 and not any(ord(c) < 33 for c in value) and (p := _try(lambda: urlsplit(value), None, ValueError)) and p.scheme == "https" and p.hostname in _PRIMARY_HOSTS and p.port is None and not p.username and not p.password and not p.fragment and p.path))
entitlement_ex_date = lambda action: MOD_THERMAL_EX_DATE if (action.get("kind") == "DISTRIBUTION" and action.get("status") == "CLOSED" and action.get("target_symbol") == "MOD" and action.get("related_symbol") == "THRM" and action.get("distribution_date") == "2026-10-01" and action.get("source_date") == "2026-10-01" and action.get("source_url") == MOD_SOURCE and _decimal(action.get("shares_per_share")) == Decimal("0.44619")) else None
_crosses = lambda start, end, action: (lambda ex, event: (start is None or start < ex) and ex <= end if ex is not None else event is None or (event <= end and (start is None or start <= event)))(entitlement_ex_date(action), _day(action.get("distribution_date")))
def suppress_unproven_distribution_returns(market: dict[str, Any], distributions: list[dict[str, Any]]) -> dict[str, Any]:
    if not distributions: return dict(market)
    _req((asof := _day(market.get("asof"))) is not None, "DISTRIBUTION_MARKET_ASOF"); res = {k: v for k, v in market.items() if k not in ("distribution_adjustment", "distribution_evidence", "distribution_adjusted_candidates", "distribution_unavailable_reason_zh")}; reasons = dict(res.get("return_reasons") or {})
    for act in distributions:
        for k, (days, _) in WINDOWS.items():
            if _crosses(asof - timedelta(days=days), asof, act): res[k], reasons[k] = None, "DISTRIBUTION_IN_WINDOW"; (res.__setitem__("long_term_basis", "UNAVAILABLE") if k == "cagr_2y" and res.get("long_term_basis") == "TWO_YEAR" else None)
        if (res.get("cagr_listed") is not None or "cagr_listed" in reasons) and _crosses(_day(res.get("cagr_listed_start")), asof, act): res.update({"cagr_listed": None, "cagr_listed_start": None, "cagr_listed_span_days": None, "long_term_basis": "UNAVAILABLE"}); reasons["cagr_listed"] = "DISTRIBUTION_IN_WINDOW"
    if reasons: res["return_reasons"] = reasons
    if any(v == "DISTRIBUTION_IN_WINDOW" for v in reasons.values()): res["distribution_unavailable_reason_zh"] = UNAVAILABLE_REASON_ZH
    return res
def validate_entitlement_receipts(value: Any) -> None:
    _req(type(value) is list and len(value) <= 30, "ENTITLEMENT_RECEIPTS"); seen: set[str] = set()
    for rec in value: _req(type(rec) is dict and set(rec) == RECEIPT_FIELDS and _sha_hex(rec.get("evidence_sha256")) and rec["evidence_sha256"] not in seen and _day(rec.get("approved_on")) is not None and rec.get("rights_scope") == "PUBLIC_DERIVED_RETURN", "ENTITLEMENT_RECEIPT"); seen.add(rec["evidence_sha256"]); docs = rec.get("primary_documents"); _req(type(docs) is list and 4 <= len(docs) <= 20, "ENTITLEMENT_RECEIPT_DOCUMENTS"); urls: set[str] = set(); [(_req(type(d) is dict and set(d) == {"source_url", "sha256"} and _primary_url(d.get("source_url")) and _sha_hex(d.get("sha256")) and d["source_url"] not in urls, "ENTITLEMENT_RECEIPT_DOCUMENT"), urls.add(d["source_url"])) for d in docs]
def _validated_documents(action: dict[str, Any], evidence: dict[str, Any], end: date, *, require_receipt: bool) -> dict[str, dict[str, Any]] | None:
    if _try(lambda r=(receipts := action.get("entitlement_receipts", [])): validate_entitlement_receipts(r), False, ValueError) is False or (digest := _digest(evidence)) is None: return None
    approved = next((r for r in receipts if r["evidence_sha256"] == digest and _day(r["approved_on"]) <= end), None)
    if (require_receipt and approved is None) or type(raw := evidence.get("primary_documents")) is not list or not 4 <= len(raw) <= 20 or (approved is not None and len(raw) != len(approved["primary_documents"])): return None
    pins, docs, urls = ({d["source_url"]: d["sha256"] for d in approved["primary_documents"]} if approved else None), {}, set()
    for d in raw:
        sd = _day(d.get("source_date")) if type(d) is dict else None
        if (type(d) is not dict or set(d) != {"id", "role", "source_url", "source_date", "body", "sha256"} or not isinstance(d.get("id"), str) or not 1 <= len(d["id"]) <= 40 or d["id"] in docs or not _primary_url(d.get("source_url")) or d["source_url"] in urls or not isinstance(d.get("role"), str) or d["role"] not in {"PRICE", "TERMS", "RIGHTS", "ACTION_LEDGER", "CASH_IN_LIEU"} or not isinstance(d.get("body"), str) or not 1 <= len(d["body"]) <= 256 * 1024 or sd is None or sd > end or (approved is not None and sd > _day(approved["approved_on"]))): return None
        if d.get("sha256") != (actual := cp.sha256_hex(d["body"])) or (pins is not None and pins.pop(d["source_url"], None) != actual): return None
        docs[d["id"]] = d; urls.add(d["source_url"])
    return None if pins or not {'PRICE', 'TERMS', 'RIGHTS', 'ACTION_LEDGER'} <= {d['role'] for d in docs.values()} else docs if {MOD_SOURCE, MOD_TERMS_SOURCE, THRM_FINAL_SOURCE} <= {d['source_url'] for d in docs.values() if d['role'] == 'TERMS'} else None
def _dist_observation(raw: Any, *, symbol: str, day: date, documents: dict[str, dict[str, Any]]) -> Decimal | None:
    if type(raw) is not dict or set(raw) != {"symbol", "security_id", "day", "currency", "price_basis", "split_basis", "close", "document_id", "source_excerpt"}: return None
    doc = documents.get(raw.get("document_id")) if isinstance(raw.get("document_id"), str) else None; ident, hosts = {"MOD": "CIK:0000067347", "THRM": "CIK:0000903129"}, {"MOD": {"www.nyse.com"}, "THRM": {"www.nasdaq.com", "api.nasdaq.com"}}; return None if doc is None or doc['role'] != 'PRICE' or raw.get('symbol') != symbol or (raw.get('security_id') != ident.get(symbol)) or (raw.get('day') != day.isoformat()) or (raw.get('currency') != 'USD') or (raw.get('price_basis') != 'UNADJUSTED_OFFICIAL') or (raw.get('split_basis') != 'AS_TRADED') or (urlsplit(doc['source_url']).hostname not in hosts.get(symbol, set())) or (_day(doc['source_date']) < day) or (not _excerpt_in(raw.get('source_excerpt'), doc['body'])) else _decimal(raw.get('close'), positive=True)
def calculate_entitled_return(action: dict[str, Any], evidence: dict[str, Any], *, start_day: date, end_day: date) -> dict[str, Any] | None:
    if type(action) is not dict or type(evidence) is not dict or type(start_day) is not date or type(end_day) is not date or start_day >= end_day or (ex := entitlement_ex_date(action)) is None: return None
    req = {"schema": "distribution-entitlement-input-v2", "target_symbol": "MOD", "related_symbol": "THRM", "start_day": start_day.isoformat(), "end_day": end_day.isoformat(), "currency": "USD", "method": "CASH_HELD_NO_REINVESTMENT", "ex_date": ex.isoformat(), "record_date": "2026-09-28", "due_bill_start": "2026-09-28", "due_bill_end": "2026-10-01", "ledger_start": start_day.isoformat(), "ledger_end": end_day.isoformat()}
    if not (start_day < ex <= end_day and all(evidence.get(k) == v for k, v in req.items())) or (docs := _validated_documents(action, evidence, end_day, require_receipt=False)) is None: return None
    ledger = docs.get(evidence.get("ledger_document_id")) if isinstance(evidence.get("ledger_document_id"), str) else None; prices, shares, events, cil = evidence.get("prices"), evidence.get("benchmark_target_shares"), evidence.get("cash_and_split_events"), evidence.get("cash_in_lieu")
    if ledger is None or ledger["role"] != "ACTION_LEDGER" or type(prices) is not dict or set(prices) != {"start_target", "end_target", "end_related"}: return None
    sp, et, er = _dist_observation(prices["start_target"], symbol="MOD", day=start_day, documents=docs), _dist_observation(prices["end_target"], symbol="MOD", day=end_day, documents=docs), _dist_observation(prices["end_related"], symbol="THRM", day=end_day, documents=docs)
    if any(x is None for x in (sp, et, er)) or type(shares) is not int or not 1 <= shares <= 1000000 or type(events) is not list or len(events) > 300: return None
    ordered, seen = [], set()
    for ev in events:
        if type(ev) is not dict or set(ev) != {"symbol", "kind", "ex_date", "value", "source_excerpt"}: return None
        day, kind, sym, val = _day(ev.get("ex_date")), ev.get("kind"), ev.get("symbol"), _decimal(ev.get("value"), positive=ev.get("kind") == "SPLIT")
        if (day is None or not start_day < day <= end_day or not isinstance(sym, str) or sym not in {"MOD", "THRM"} or not isinstance(kind, str) or kind not in {"SPLIT", "DIVIDEND"} or val is None or not _excerpt_in(ev.get("source_excerpt"), ledger["body"]) or (sym, kind, day) in seen or (sym == "THRM" and (day <= ex or (kind == "DIVIDEND" and day == date(2026, 10, 7)))) or (sym == "MOD" and kind == "SPLIT" and day == ex)): return None
        seen.add((sym, kind, day)); ordered.append((day, 0 if kind == "SPLIT" else 2, sym, kind, val))
    ordered.append((ex, 1, "MOD", "DISTRIBUTION", Decimal("0.44619")))
    if type(cil) is not dict or set(cil) != {"amount", "currency", "paid_on", "document_id", "source_excerpt"} or (cash_total := _decimal(cil.get("amount"))) is None or cil.get("currency") != "USD": return None
    with localcontext() as ctx:
        ctx.prec = 40; q, cash, delivered, whole = {"MOD": Decimal(shares), "THRM": Decimal(0)}, Decimal(0), Decimal(0), 0
        for _, _, sym, kind, val in sorted(ordered):
            if kind == "SPLIT":
                q[sym] *= val
                if q[sym] != q[sym].to_integral_value(): return None
            elif kind == "DIVIDEND": cash += q[sym] * val
            else: delivered = q["MOD"] * val; whole = int(delivered); q["THRM"] = Decimal(whole)
        if delivered - whole:
            paid, doc = _day(cil.get("paid_on")), docs.get(cil.get("document_id")) if isinstance(cil.get("document_id"), str) else None
            if paid is None or not ex <= paid <= end_day or doc is None or doc["role"] != "CASH_IN_LIEU" or not _excerpt_in(cil.get("source_excerpt"), doc["body"]): return None
        elif cash_total != 0 or any(cil.get(k) is not None for k in ("paid_on", "document_id", "source_excerpt")): return None
        number = float((q["MOD"] * et + q["THRM"] * er + cash + cash_total) / (Decimal(shares) * sp) - 1)
    return None if not math.isfinite(number) else {'status': 'CALCULATED_RESEARCH_ONLY', 'return': number, 'start_day': start_day.isoformat(), 'end_day': end_day.isoformat(), 'benchmark_shares': shares, 'distributed_whole_shares': whole, 'cash_in_lieu_total': float(cash_total), 'currency': 'USD', 'price_basis': 'UNADJUSTED_OFFICIAL', 'method': 'CASH_HELD_NO_REINVESTMENT', 'evidence_sha256': _digest(evidence)}
def apply_qualified_market(market: dict[str, Any], distributions: list[dict[str, Any]], reviewed: dict[str, Any] | None) -> dict[str, Any]:
    guarded, asof = suppress_unproven_distribution_returns(market, distributions), _day(market.get("asof"))
    if not asof or type(reviewed) is not dict or len(distributions) != 1: return guarded
    act, rev_at = distributions[0], _day(reviewed.get("reviewed_at"))
    if not (reviewed.get("schema") == "distribution-entitlement-reviewed-v2" and reviewed.get("target_symbol") == act.get("target_symbol") and reviewed.get("related_symbol") == act.get("related_symbol") and reviewed.get("asof") == asof.isoformat() and rev_at is not None and rev_at <= asof and type(reviewed.get("windows")) is dict): return guarded
    values: dict[str, float] = {}
    for name, (days, ann) in WINDOWS.items():
        if not _crosses(start := asof - timedelta(days=days), asof, act): continue
        if type(ev := reviewed["windows"].get(name)) is not dict or _validated_documents(act, ev, asof, require_receipt=True) is None or (calc := calculate_entitled_return(act, ev, start_day=start, end_day=asof)) is None or not math.isfinite(num := _ann(calc["return"], days, ann)): return guarded
        values[name] = round(num, 10)
    if not values: return guarded
    res, reasons = dict(guarded), dict(guarded.get("return_reasons") or {}); [res.__setitem__(name, val) or reasons.pop(name, None) for name, val in values.items()]; (res.__setitem__("return_reasons", reasons) if reasons else (res.pop("return_reasons", None), res.pop("distribution_unavailable_reason_zh", None))); (res.__setitem__("long_term_basis", "TWO_YEAR") if "cagr_2y" in values else None); rev_sha = _digest(reviewed); res["distribution_evidence"] = {"schema": "distribution-entitlement-receipt-v2", "input_sha256": rev_sha}; res["distribution_adjustment"] = {"status": "REVIEWED_PRIMARY_INPUTS", "source_url": act["source_url"], "distribution_date": act["distribution_date"], "related_symbol": act["related_symbol"], "shares_per_share": act["shares_per_share"], "evidence_sha256": rev_sha, "values": values, "method": "SHAREHOLDER_ENTITLEMENT_TOTAL_RETURN"}; return res
def load_evidence_document(source: Any) -> dict[str, dict[str, Any]]:
    if source is None or not source.exists(): return {}
    _req(type(raw := source.read_bytes()) is bytes and 1 <= len(raw) <= 2 * 1024 * 1024, "ENTITLEMENT_EVIDENCE_SIZE")
    def pairs(items): out = {}; [(_req(k not in out, "ENTITLEMENT_EVIDENCE_DUPLICATE_KEY"), out.__setitem__(k, v)) for k, v in items]; return out
    try: doc = json.loads(raw, object_pairs_hook=pairs, parse_constant=lambda _: (_ for _ in ()).throw(ValueError("NONFINITE_JSON")))
    except (ValueError, UnicodeDecodeError) as exc: raise ValueError("ENTITLEMENT_EVIDENCE_JSON") from exc
    rows = doc.get("rows") if type(doc) is dict and doc.get("schema") == "distribution-evidence-catalog-v1" else None; _req(type(rows) is list and len(rows) <= 30, "ENTITLEMENT_EVIDENCE_CATALOG"); out: dict[str, dict[str, Any]] = {}; [(_req(isinstance(sym := row.get("target_symbol") if type(row) is dict else None, str) and re.fullmatch(r"[A-Z0-9][A-Z0-9.-]{0,14}", sym) and sym not in out, "ENTITLEMENT_EVIDENCE_ROW"), out.__setitem__(sym, row)) for row in rows]; return out
DEFAULT_CONFIG, DEFAULT_LAYERS, DEFAULT_TICKERS, REGISTRY_FIELDS = ROOT / "config" / "corporate-actions-v1.json", LAYERS, TICKERS, frozenset({"schema_version", "entries"}); ENTRY_FIELDS = frozenset({"target_market", "target_symbol", "acquirer_market", "acquirer_symbol", "kind", "exchange_ratio", "cash_per_share", "currency", "announced_on", "expected_close", "status", "status_on", "source_url", "source_date", "review_by"}); DISTRIBUTION_FIELDS = frozenset({"target_market", "target_symbol", "kind", "status", "distribution_date", "related_market", "related_symbol", "shares_per_share", "source_url", "source_date", "review_by"}); FORMS, TICKERS_URL = frozenset({"425", "DEFM14A", "PREM14A", "S-4", "SC TO-T", "SC 14D9"}), "https://www.sec.gov/files/company_tickers_exchange.json"; SYMBOL, CLOSE, MAX_FILE, MAX_SUBMISSION = re.compile(r"[A-Z0-9][A-Z0-9.-]{0,14}\Z"), re.compile(r"(?:20\d{2}-(?:H[12]|Q[1-4])|(?:first|second) half of calendar year 20\d{2})\Z"), 256 * 1024, 24 * 1024 * 1024
def _pairs(items: list[tuple[str, Any]]) -> dict[str, Any]: out: dict[str, Any] = {}; [(_req(k not in out, "CORPORATE_ACTION_DUPLICATE_JSON_KEY"), out.__setitem__(k, v)) for k, v in items]; return out
_json, _ca_day, _finite_positive = (lambda raw, bound: (_req(len(raw) <= bound, "CORPORATE_ACTION_INPUT_TOO_LARGE"), json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs, parse_constant=lambda _: (_ for _ in ()).throw(ValueError("NONFINITE_JSON"))))[-1]), (lambda value: d if (d := cp.parse_iso_day(value)) is not None else (_ for _ in ()).throw(ValueError("CORPORATE_ACTION_BAD_DATE"))), (lambda v: cp.pos_float(v) is not None); _filing_url, load_actions = (lambda value: isinstance(value, str) and len(value) <= 400 and all(ord(c) >= 33 for c in value) and bool((p := _try(lambda: urlparse(value))) and p.scheme == "https" and p.hostname == "www.sec.gov" and not p.username and not p.password and p.port is None and not p.query and not p.fragment and re.fullmatch(r"/Archives/edgar/data/\d{1,10}/\d{18}/[A-Za-z0-9_.-]+\.html?", p.path))), (lambda path=None, *, today=None: load_actions_bytes(Path(DEFAULT_CONFIG if path is None else path).read_bytes(), today=today)); _check_syms = lambda raw, second, c_sym, c_mkt, c_self: [(_req(isinstance(raw[k], str) and bool(SYMBOL.fullmatch(raw[k])), c_sym)) for k in ("target_symbol", second)] and _req(raw["target_symbol"] != raw[second], c_self) or _req(raw["target_market"] == "US" and raw[second.replace("_symbol", "_market")] == "US", c_mkt)
def load_actions_bytes(raw: bytes, *, today: date | None = None) -> dict[str, Any]:
    _req(type(raw) is bytes, "CORPORATE_ACTION_BYTES_REQUIRED"); doc = _json(raw, MAX_FILE); _req(isinstance(doc, dict) and set(doc) == REGISTRY_FIELDS and type(doc["schema_version"]) is int and doc["schema_version"] == 1 and isinstance(doc["entries"], list), "CORPORATE_ACTION_SCHEMA"); _req(len(doc["entries"]) <= 200, "CORPORATE_ACTION_LIMIT"); today = date.today() if today is None else today; _req(isinstance(today, date), "CORPORATE_ACTION_CLOCK"); entries, pending, dist_keys = [], set(), set()
    for r in doc["entries"]:
        _req(isinstance(r, dict), "CORPORATE_ACTION_ENTRY_FIELDS")
        if r.get("kind") == "DISTRIBUTION":
            _req(set(r) in (DISTRIBUTION_FIELDS, DISTRIBUTION_FIELDS | {"entitlement_receipts"}), "CORPORATE_ACTION_DISTRIBUTION_FIELDS"); _req(r["status"] == "CLOSED", "CORPORATE_ACTION_DISTRIBUTION_NOT_CLOSED"); _check_syms(r, "related_symbol", "CORPORATE_ACTION_DISTRIBUTION_SYMBOL", "CORPORATE_ACTION_DISTRIBUTION_MARKET", "CORPORATE_ACTION_DISTRIBUTION_SELF"); _req(_finite_positive(r["shares_per_share"]) and r["shares_per_share"] <= 10000, "CORPORATE_ACTION_DISTRIBUTION_RATIO"); _req(_filing_url(r["source_url"]), "CORPORATE_ACTION_DISTRIBUTION_SOURCE"); dd, sd, rv = _ca_day(r["distribution_date"]), _ca_day(r["source_date"]), _ca_day(r["review_by"]) if r["review_by"] is not None else None; _req(sd >= dd and (rv is None or rv >= dd), "CORPORATE_ACTION_DISTRIBUTION_CHRONOLOGY")
            if "entitlement_receipts" in r: validate_entitlement_receipts(r["entitlement_receipts"]); _req(not any(_ca_day(x["approved_on"]) < sd for x in r["entitlement_receipts"]), "CORPORATE_ACTION_ENTITLEMENT_REVIEW_DATE")
            if sd > today or ("entitlement_receipts" in r and any(_ca_day(x["approved_on"]) > today for x in r["entitlement_receipts"])): continue
            key = (r["target_symbol"], r["distribution_date"], r["related_symbol"]); _req(key not in dist_keys, "CORPORATE_ACTION_DUPLICATE_DISTRIBUTION"); dist_keys.add(key); entries.append({**r, "flags": []}); continue
        _req(set(r) == ENTRY_FIELDS, "CORPORATE_ACTION_ENTRY_FIELDS"); _check_syms(r, "acquirer_symbol", "CORPORATE_ACTION_SYMBOL", "CORPORATE_ACTION_MARKET_UNSUPPORTED", "CORPORATE_ACTION_SELF_DEAL"); _req(r["kind"] in ("ALL_STOCK", "CASH", "MIXED"), "CORPORATE_ACTION_KIND"); _req(r["status"] in ("PENDING", "CLOSED", "TERMINATED"), "CORPORATE_ACTION_STATUS"); _req(_filing_url(r["source_url"]), "CORPORATE_ACTION_SOURCE"); ann, st_on, src_on, rev_on = _ca_day(r["announced_on"]), _ca_day(r["status_on"]), _ca_day(r["source_date"]), _ca_day(r["review_by"]) if r["review_by"] is not None else None; _req(st_on >= ann and src_on >= st_on and (rev_on is None or rev_on >= ann), "CORPORATE_ACTION_CHRONOLOGY"); close, ratio, cash = r["expected_close"], r["exchange_ratio"], r["cash_per_share"]; _req(isinstance(close, str) and (bool(CLOSE.fullmatch(close)) or cp.canonical_day(close)), "CORPORATE_ACTION_CLOSE_WINDOW"); _req(_finite_positive(ratio) if r["kind"] in ("ALL_STOCK", "MIXED") else ratio is None, "CORPORATE_ACTION_RATIO" if r["kind"] in ("ALL_STOCK", "MIXED") else "CORPORATE_ACTION_CASH_RATIO"); _req(_finite_positive(cash) and isinstance(r["currency"], str) and bool(re.fullmatch("[A-Z]{3}", r["currency"])) if r["kind"] in ("CASH", "MIXED") else cash is None and r["currency"] is None, "CORPORATE_ACTION_CASH" if r["kind"] in ("CASH", "MIXED") else "CORPORATE_ACTION_ALL_STOCK_CASH")
        if src_on > today: continue
        if r["status"] == "PENDING": _req(r["target_symbol"] not in pending, "CORPORATE_ACTION_DUPLICATE_PENDING_TARGET"); pending.add(r["target_symbol"])
        entries.append({**r, "flags": (["REVIEW_DATE_UNSET"] if rev_on is None else ["REVIEW_OVERDUE"] if rev_on < today else []) if r["status"] == "PENDING" else []})
    return {"schema_version": 1, "entries": entries}
pending_targets = lambda doc: {e["target_symbol"]: e for e in doc["entries"] if e["status"] == "PENDING"}
def _put_note(notes: dict[str, dict[str, Any]], syms: tuple[str, str], note: dict[str, Any]) -> None: [(_req(s not in notes or notes[s] == note, "CORPORATE_ACTION_NOTE_CONFLICT"), notes.__setitem__(s, note)) for s in syms]
def public_notes(doc: dict[str, Any], *, asof: date) -> dict[str, dict[str, Any]]: notes: dict[str, dict[str, Any]] = {}; [_put_note(notes, (e["target_symbol"], e["acquirer_symbol"]), {k: e[k] for k in ("target_symbol", "acquirer_symbol", "kind", "status", "exchange_ratio", "cash_per_share", "currency", "expected_close", "source_url")}) for e in doc["entries"] if e["status"] == "PENDING" and _ca_day(e["announced_on"]) <= asof]; [_put_note(notes, (e["target_symbol"], e["related_symbol"]), distribution_note(e)) for rows in completed_distributions(doc, asof=asof).values() for e in rows]; return notes
def completed_distributions(doc: dict[str, Any], *, asof: date | None = None) -> dict[str, list[dict[str, Any]]]: grouped: dict[str, list[dict[str, Any]]] = {}; [grouped.setdefault(e["target_symbol"], []).append(e) for e in doc["entries"] if e["kind"] == "DISTRIBUTION" and e["status"] == "CLOSED" and (asof is None or _ca_day(e["distribution_date"]) <= asof)]; return {k: sorted(v, key=lambda x: (x["distribution_date"], x["related_symbol"])) for k, v in grouped.items()}
distribution_note = lambda entry: {k: entry[k] for k in ("target_market", "target_symbol", "kind", "status", "distribution_date", "related_market", "related_symbol", "shares_per_share", "source_url", "source_date", "review_by")}
def _us_layer_symbols(layers_path: Path) -> list[str]:
    import core_primitives as active_pool
    if Path(layers_path) == DEFAULT_LAYERS and active_pool.load(Path(layers_path).parent.parent) is not None: return sorted(s for s in active_pool.symbols(Path(layers_path).parent.parent) if "." not in s and SYMBOL.fullmatch(s))
    doc = _json(Path(layers_path).read_bytes(), MAX_SUBMISSION); _req(isinstance(doc, dict) and isinstance(doc.get("layers"), list), "CORPORATE_ACTION_LAYERS"); syms: set[str] = set()
    for layer in doc["layers"]: _req(isinstance(layer, dict) and isinstance(layer.get("capturers"), list), "CORPORATE_ACTION_LAYERS"); [(_req(isinstance(sym := cap.get("symbol") if isinstance(cap, dict) else None, str), "CORPORATE_ACTION_LAYER_SYMBOL"), syms.add(sym) if "." not in sym and SYMBOL.fullmatch(sym) else None) for cap in layer["capturers"]]
    return sorted(syms)
def merger_rows(recent: Any, today: date, days: int = 30) -> list[tuple[str, str, str, str]]: _req(isinstance(recent, dict), "CORPORATE_ACTION_SEC_RECENT"); cols = [recent.get(k) for k in ("form", "filingDate", "accessionNumber", "primaryDocument")]; _req(not any(not isinstance(x, list) for x in cols) and len({len(x) for x in cols}) == 1, "CORPORATE_ACTION_SEC_COLUMNS"); cutoff, rows = today - timedelta(days=days), []; [(_req(all(isinstance(v, str) and len(v) <= 120 for v in (acc, pri)), "CORPORATE_ACTION_SEC_ROW"), rows.append((form, filed, acc, pri))) for form, filed, acc, pri in zip(*cols) if form in FORMS and cutoff <= _ca_day(filed) <= today]; return rows
RULESET_VERSION, RULES_KEPT, MAX_FILING_AGE_DAYS, MAX_PERIOD_AGE_DAYS, MAX_QUOTE_AGE_DAYS = "r3-research-only-v1", 0, 180, 240, 7; RULES = (("R01_REV_GROWTH_20", "營收年增至少20%", "fundamentals", "revenue_yoy", 0.20, ">="), ("R02_REV_ACCEL_10PP", "營收年增加速至少10個百分點", "fundamentals", "revenue_acceleration", 0.10, ">="), ("R03_GM_EXPAND_2PP", "毛利率年增至少2個百分點", "fundamentals", "gross_margin_change", 0.02, ">="), ("R04_RPO_GROWTH_20", "剩餘履約義務年增至少20%", "fundamentals", "rpo_yoy", 0.20, ">="), ("R05_DILUTION_BELOW_5", "同季可比股數年增不超過5%", "fundamentals", "shares_yoy", 0.05, "<="), ("R06_REL_MOMENTUM_6M", "近6個月報酬高於QQQ", "market", "relative_qqq_6m", 0.0, ">"), ("R07_PRICE_2Y_POSITIVE", "近2年調整後價格報酬為正", "market", "cagr_2y", 0.0, ">"), ("R08_REL_MOMENTUM_SOXX_6M", "近6個月報酬高於SOXX", "market", "relative_soxx_6m", 0.0, ">"), ("R09_MAX_DRAWDOWN_12M", "近1年最大回撤不超過35%", "market", "max_drawdown_12m", -0.35, ">="), ("R10_ATM_MATERIAL_DILUTION", "已查證有效ATM及重大稀釋條款", "documents", "active_atm", 0.0, ">"), ("R13_INDEPENDENT_13F_POSITION_CHANGE", "已查證獨立機構13F持股變化", "documents", "independent_13f", 0.0, ">")); _v_finite, _hash = cp.finite_float, (lambda v: cp.sha256_hex(cp.canon_bytes(v, ensure_ascii=True, allow_nan=False)))
def _source_url(value: Any, family: str) -> str | None:
    if not isinstance(value, str) or len(value) > 2048 or not (value.isascii() and value.isprintable()) or any(c in value for c in " \\") or (p := _try(lambda: urlsplit(value), None, ValueError)) is None: return None
    doms = {"www.sec.gov", "data.sec.gov"} if family == "fundamentals" else {"finance.yahoo.com", "query1.finance.yahoo.com", "query2.finance.yahoo.com"}; return value if p.scheme == "https" and p.hostname in doms and not p.username and not p.password and _try(lambda: p.port, -1, ValueError) in (None, 443) and not p.fragment and not p.query else None
_feature = lambda data, field: _v_finite(data.get(field)) if field != "revenue_acceleration" else (_v_finite(a - b) if (a := _v_finite(data.get("revenue_yoy"))) is not None and (b := _v_finite(data.get("revenue_yoy_prev"))) is not None else None)
def _observation(data: dict[str, Any], family: str, field: str, cutoff: date) -> dict[str, Any]:
    filed, period, quoted, url, reason, freshness = _day(data.get("rpo_filed" if field == "rpo_yoy" else "filed")), _day(data.get("rpo_end" if field == "rpo_yoy" else "quarter_end")), _day(data.get("asof")), _source_url(data.get("source_url"), family), None, "UNKNOWN"
    if family == "fundamentals":
        reason, freshness = ("缺少可核對的公開原始財報來源，暫不判斷", "UNKNOWN") if data.get("source") != "SEC EDGAR XBRL companyfacts" or url is None else ("財報申報日或資料期間不明，暫不判斷", "UNKNOWN") if filed is None or period is None else ("財報日期不一致或尚未公開，暫不判斷", "UNKNOWN") if period > filed or filed > cutoff else ("財報已逾研究資料時效，暫不判斷", "STALE") if (cutoff - filed).days > MAX_FILING_AGE_DAYS or (cutoff - period).days > MAX_PERIOD_AGE_DAYS else (None, "FRESH")
        if reason is None and field == "rpo_yoy" and ((prior := _day(data.get("rpo_prior_end"))) is None or (p_filed := _day(data.get("rpo_prior_filed"))) is None or not 345 <= (period - prior).days <= 385 or not prior <= p_filed <= cutoff): reason = "缺少同期間可比且已公開的前期剩餘履約義務，暫不判斷"
        if reason is None and field == "shares_yoy" and data.get("shares_basis") not in {"DILUTED_WEIGHTED_AVERAGE", "OUTSTANDING"}: reason = "股數口徑或同季可比基礎不明，暫不判斷"
    else:
        reason, freshness = ("缺少可核對的調整後價格來源，暫不判斷", "UNKNOWN") if data.get("source") not in {"Yahoo Finance adjusted daily close (unofficial)", "Yahoo Finance chart (unofficial)"} or url is None else ("價格觀測日期不明，暫不判斷", "UNKNOWN") if quoted is None else ("價格觀測日期在未來，暫不判斷", "UNKNOWN") if quoted > cutoff else ("價格已逾研究資料時效，暫不判斷", "STALE") if (cutoff - quoted).days > MAX_QUOTE_AGE_DAYS else (None, "FRESH")
        if isinstance(reasons := data.get("return_reasons"), dict) and reasons.get("ret_6m" if field.startswith("relative_") else field): reason = "價格期間跨越尚未完整調整的公司行動，暫不判斷"
    return {"filed_at": filed.isoformat() if family == "fundamentals" and filed else None, "period_end": period.isoformat() if family == "fundamentals" and period else None, "quote_asof": quoted.isoformat() if family == "market" and quoted else None, "source_url": url, "freshness": freshness, "reason": reason}
def evaluate(fund: dict[str, Any] | None, market: dict[str, Any] | None, *, cutoff: date, symbol: str = "") -> dict[str, Any]:
    _req(type(cutoff) is date, "SCREENER_CUTOFF_INVALID"); fund, market, rows = (fund if isinstance(fund, dict) else {}), (market if isinstance(market, dict) else {}), []
    for rule_id, label_zh, family, field, threshold, direction in RULES:
        data = fund if family == "fundamentals" else market
        if family == "documents": obs, value, operands = {"filed_at": None, "period_end": None, "quote_asof": None, "source_url": None, "freshness": "UNKNOWN", "reason": ("缺少已查證的ATM原始條款、有效狀態與規模，暫不判斷" if field == "active_atm" else "缺少獨立機構逐季13F明細與證券身分核對，暫不判斷")}, None, {}
        else:
            obs, value = _observation(data, family, field, cutoff), _feature(data, field); operands = {n: _v_finite(data.get(n)) for n in (("revenue_yoy", "revenue_yoy_prev") if field == "revenue_acceleration" else (field,))}
            if field == "rpo_yoy": operands.update({n: (_day(data.get(n)).isoformat() if _day(data.get(n)) else None) for n in ("rpo_prior_end", "rpo_prior_filed")})
            if field == "shares_yoy": operands["shares_basis"] = data.get("shares_basis") if data.get("shares_basis") in {"DILUTED_WEIGHTED_AVERAGE", "OUTSTANDING"} else None
            if field.startswith("relative_"): name = "QQQ" if field == "relative_qqq_6m" else "SOXX"; bm = bm if isinstance(bm := market["benchmarks"].get(name) if isinstance(market.get("benchmarks"), dict) else None, dict) else {}; chk, stk, idx = _observation(bm, "market", "ret_6m", cutoff), _v_finite(market.get("ret_6m")), _v_finite(bm.get("ret_6m")); st6, qa = _day(market.get("ret_6m_start")), _day(obs["quote_asof"]); aligned = st6 is not None and qa is not None and 175 <= (qa - st6).days <= 195 and market.get("ret_6m_start") == bm.get("ret_6m_start") and chk["quote_asof"] == obs["quote_asof"]; value = _v_finite(stk - idx) if stk is not None and idx is not None else None; operands = {"ret_6m": stk, "benchmark_ret_6m": idx, "benchmark": name, "window_start": market.get("ret_6m_start") if aligned else None, "benchmark_observation": {k: v for k, v in chk.items() if k not in {"freshness", "reason"}}}; (obs.__setitem__("reason", "缺少同日期、同期間的調整後基準報酬，暫不判斷") if chk["reason"] is not None or not aligned else None)
            if field == "max_drawdown_12m": dd_start = _day(market.get("drawdown_start")); obs["reason"] = "缺少完整近1年調整後價格回撤期間，暫不判斷" if (dd_start is None or not obs["quote_asof"]) else ("回撤價格期間不足1年，暫不判斷" if not 360 <= (_day(obs["quote_asof"]) - dd_start).days <= 370 else ("回撤數值口徑不明，暫不判斷" if value is not None and not -1.0 <= value <= 0.0 else obs["reason"])); operands["drawdown_start"] = dd_start.isoformat() if dd_start else None
        reason = obs.pop("reason") or ("缺少有限且可比的研究數值，暫不判斷" if value is None else None)
        if reason is not None: status, value = "UNKNOWN", None
        else:
            if math.isclose(value, threshold, rel_tol=0.0, abs_tol=1e-12): value = threshold
            passed = value > threshold if direction == ">" else value <= threshold if direction == "<=" else value >= threshold; status, reason = ("PASS" if passed else "FAIL"), ("研究條件暫時符合；未經前瞻驗證" if passed else "研究條件暫時不符；未經前瞻驗證")
        rows.append({"rule_id": rule_id, "label_zh": label_zh, "status": status, "value": round(value, 6) if value is not None else None, "reason_zh": reason, **obs, "complete": status != "UNKNOWN", "provenance_hash": _hash({"rule_id": rule_id, "ruleset": RULESET_VERSION, "symbol": symbol, "observation": {k: v for k, v in obs.items() if k != "freshness"}, "operands": operands})})
    return {"state": "UNVERIFIED", "ruleset": RULESET_VERSION, "rules_kept": RULES_KEPT, "asof": cutoff.isoformat(), "rules": rows, "input_sha256": _hash({"ruleset": RULESET_VERSION, "symbol": symbol, "evidence": [r["provenance_hash"] for r in rows]})}
def display_projection(screen: dict[str, Any] | None) -> dict[str, Any]: rows = screen.get("rules", []) if isinstance(screen, dict) and screen.get("state") == "UNVERIFIED" and screen.get("ruleset") == RULESET_VERSION else []; allowed = {rid: lbl for rid, lbl, *_ in RULES}; safe = [{"rule_id": r["rule_id"], "label_zh": allowed[r["rule_id"]], "status": r["status"]} for r in (rows if isinstance(rows, list) else []) if isinstance(r, dict) and r.get("rule_id") in allowed and r.get("status") in ("PASS", "FAIL", "UNKNOWN")]; return {"state": "UNVERIFIED", "rules": safe if len(safe) == len(RULES) and len({r["rule_id"] for r in safe}) == len(RULES) else [{"rule_id": k, "label_zh": l, "status": "UNKNOWN"} for k, l, *_ in RULES]}
import hashlib
# --- merged from serenity_signals.py
WINDOW_DAYS = 120
HALF_LIFE_DAYS = 30.0
SCHEMA_VERSION = 4
TRIM_WEIGHT = 0.5
BEARISH_SHARE = 0.5
SS_MIRROR_FRESH_HOURS = 72.0
MIRROR_STALE_HOURS = 14 * 24.0
CASHTAG = re.compile(r"\$([A-Za-z][A-Za-z0-9.]{0,7})\b")
FP = r"(?P<fp>\b(?:i|we)(?:'ve|'m|\s+have|\s+am)?\s+(?:(?:just|finally|also)\s+){0,2})"
NOT_OPTION = r"(?!(?:\s+[\w$.%/-]+){0,3}?\s+(?:puts?|calls?|options?|leaps)\b)"
EXIT_PHRASES = re.compile(
    r"(?:" + FP + r"(?:sold(?!\s+(?:out|covered|cash|premium)\b)" + NOT_OPTION + r"(?: off)?|dumped|closed (?:my|out)|"
    r"(?:scaled|rotated) out of)\b|\bi(?:'m| am) out of\b)"
    r"|\b(?:sold (?:my|all|the rest|out of)" + NOT_OPTION + r"|exited|exit(?:ing)? my|no longer (?:own|hold|long)|shorting|shorted|"
    r"short(?=\s+\$)|(?:i'm|i am|am|went) short|(?<!\bsold )(?<!\bselling )puts?\s+on|bearish on|avoid|not a fan|overvalued|"
    r"wouldn't touch)\b", re.I)
TRIM_PHRASES = re.compile(
    r"(?:" + FP + r"(?:scaled back|took some off)\b)"
    r"|\b(?:trimmed|trimming|(?:took|taking) profits?|(?:reduced|reducing|cut|cutting) my (?:position|stake))\b", re.I)
TOPIC_PHRASES = re.compile(r"\b(?:bottlenecks?|shortages?|sold out|allocations?|supply.constrained)\b", re.I)
BULLISH_PHRASES = re.compile(
    r"(?:" + FP + r"(?:doubled down on|loaded up on|(?:increased|raised) my (?:position|stake)|opened a position)\b)"
    r"|\b(?:own(?:ing)?|holding|added|adding|add(?:ed)? more|bought|buying|my position|top holding|largest position|"
    r"conviction|bullish on|long(?=\s+\$)|(?:i'm|i am|am|went|stay(?:ing)?|still) long\b(?!\W*(?:term|time))|"
    r"started a (?:new )?position|initiated|accumulat\w*|cost.averag\w*)\b", re.I)
NEGATION_BEFORE = re.compile(r"\b(?:not|never|no|don't|dont|didn't|didnt)\b\W+(?:\w+\W+){0,2}$", re.I)
OWN_OF_MINE = re.compile(r"\b(?:my|your|our)\s+$", re.I)
THIRD_PERSON_BEFORE = re.compile(
    r"\b(?:he|she|they|his|her|their|its|fund|funds|leopold|aschenbrenner|citadel|insiders?|management|ceo)\b(?:\W+\w+){0,3}\W*$",
    re.I)
EXCEPT_MARKER = re.compile(r"\b(?:except|other than|apart from|aside from|besides)\b", re.I)
PAST_VIEW_BEFORE = re.compile(r"\b(?:thought|used to think|used to)\b(?:\W+\w+){0,6}\W*$", re.I)
HYPOTHETICAL_BEFORE = re.compile(r"\b(?:how to|guide (?:on|to)|if you(?:'re| are)?|in case you|(?:should|could|would)(?: not)?(?: have|'ve)|"
                                 r"shoulda|coulda|woulda|wish i|if only i)\b"
                                 r"(?:(?!\W*[,;:]|\W+(?:so|but|then|because|since)\b)\W+\w+){0,4}(?:(?![,;:])\W)*$", re.I)
SATIRE = re.compile(r"\b(?:satire|satirical|parody|just kidding|(?:don't|do not) (?:actually )?take this (?:post )?seriously)\b"
                    r"|(?<![\w/])/s(?![\w/])", re.I)
THIRD_PARTY_HEADER = re.compile(
    r"^\W*(?:[\w'-]+\s+){0,2}(?:people|everyone|folks|accounts)\s+(?:on|in)\s+(?:my\s+)?(?:x|twitter|fintwit|reddit|real life|"
    r"irl|the replies|the comments|feed|timeline|tl|comments|replies|mentions|dms?)\b[^:\n$]{0,30}:", re.I)
LIST_LINE = re.compile(r"^\s*(?:$|[-*>•–—]|\d+[.)]\s)")
ANAPHORIC_OBJECT = re.compile(r"^\s*(?:(?:down|back)\s+)?(?:(?:all|both|most|some|many)\s+(?:of\s+)?)?(?:those|these|them)\b"
                              r"(?:\s+(?:positions?|names|stocks|holdings))?", re.I)
SLASH_GAP = re.compile(r"^\s*/\s*$")
SOLD_OUT_OF = re.compile(r"^sold out of$", re.I)
OBJECT_LEAD = re.compile(r"\s*(?:(?:my|the|all|any)\s+)?", re.I)
LIST_GAP = re.compile(r"^[\s,&/+]*(?:(?:and|or)[\s,&/+]+)?$", re.I)
SENTENCE_BREAK = re.compile(r"[\n;!?]+|(?:(?<=[A-Za-z]{2})|(?<=[0-9)\]]))\.\s+(?=[A-Z])")
FUND_WORDS = re.compile(r"\b(?:situational awareness|leopold|aschenbrenner|13-?f)\b", re.I)
REPORT_WORDS = re.compile(r"\b(?:holdings?|holds?|filed|filing|disclosed|bought|sold|stakes?|positions?|liquidat\w*)\b", re.I)
FIRST_PERSON_I = re.compile(r"\bI(?:'m|'ve|'ll|'d)?(?![\w'])")
FIRST_PERSON_WORDS = re.compile(r"\b(?:my|we|our|we're|we've)(?!\w)", re.I)
FINANCING = re.compile(r"\b(?:ATM|dilut\w*|share offering|convertible|stock comp\w*)\b", re.I)
IGNORED_TAGS = {"USD", "BTC", "ETH", "SPX", "SPY", "QQQ", "NDX", "VIX"}
STATUS_ID = re.compile(r"/status/(\d+)")
VICTORY_CLAIM = re.compile(
    r"\b(?:told you|called it|i called (?:that|this)|my (?:position|stake|holding) (?:is )?up\s*\+?\d+(?:\.\d+)?%"
    r"|(?:i|we) (?:made|banked|gained)\s+\+?\d+(?:\.\d+)?%?\b|up\s*\+?\d+(?:\.\d+)?%)",
    re.I)
def SS_iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")
def listing_for_tag(tag: str, mapping: dict[str, Any], us: set[str]) -> dict[str, Any] | None:
    tag = tag.upper().rstrip(".")
    if tag in IGNORED_TAGS:
        return None
    if tag in mapping["cashtags"]:
        return {"key": mapping["cashtags"][tag]["symbol"], **mapping["cashtags"][tag]}
    if tag in us:
        return {"key": tag, "symbol": tag, "exchange": "US", "currency": "USD"}
    return None
def listing_spans(text: str, mapping: dict[str, Any], us: set[str]) -> list[tuple[int, int, str, dict[str, Any]]]:
    """Every cashtag and name occurrence as (start, end, key, listing), in text order."""
    spans: list[tuple[int, int, str, dict[str, Any]]] = []
    for match in CASHTAG.finditer(text):
        listing = listing_for_tag(match.group(1), mapping, us)
        if listing:
            spans.append((match.start(), match.end(), listing["key"], listing))
    lowered = text.lower()
    for name, row in mapping["names"].items():
        for match in re.finditer(r"(?<![a-z])" + re.escape(name) + r"(?![a-z])", lowered):
            spans.append((match.start(), match.end(), row["symbol"], {"key": row["symbol"], **row}))
    return sorted(spans, key=lambda item: (item[0], item[1]))
def listings_in(text: str, mapping: dict[str, Any], us: set[str]) -> dict[str, dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}
    for tag in CASHTAG.findall(text):
        listing = listing_for_tag(tag, mapping, us)
        if listing:
            found[listing["key"]] = listing
    lowered = text.lower()
    for name, row in mapping["names"].items():
        if re.search(r"(?<![a-z])" + re.escape(name) + r"(?![a-z])", lowered):
            found.setdefault(row["symbol"], {"key": row["symbol"], **row})
    return found
def parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return moment.astimezone(timezone.utc) if moment.tzinfo is not None else None
    except (ValueError, OverflowError):
        return None
def has_stance(clause: str) -> bool:
    return bool(EXIT_PHRASES.search(clause) or TRIM_PHRASES.search(clause) or BULLISH_PHRASES.search(clause))
def split_clauses(text: str) -> list[str]:
    """Newline, ';', '!', '?' and '. ' before an uppercase letter end a clause; a comma does when both sides hold a stance phrase."""
    clauses: list[str] = []
    for sentence in SENTENCE_BREAK.split(text.replace("’", "'")):
        if not sentence or not sentence.strip():
            continue
        parts = sentence.split(",")
        current = parts[0]
        for part in parts[1:]:
            if has_stance(current) and has_stance(part):
                clauses.append(current)
                current = part
            else:
                current = current + "," + part
        clauses.append(current)
    return [clause.strip() for clause in clauses if clause.strip()]
def is_first_person(clause: str) -> bool:
    return bool(FIRST_PERSON_I.search(clause) or FIRST_PERSON_WORDS.search(clause))
def is_relay_clause(clause: str) -> bool:
    return bool(FUND_WORDS.search(clause) and REPORT_WORDS.search(clause) and not is_first_person(clause))
def phrase_matches(clause: str, spans: list[tuple[int, int, str, dict[str, Any]]] | None = None) -> list[tuple[int, int, str]]:
    """Non-overlapping stance phrases of one clause as (start, end, kind); kind in EXIT, TRIM, TOPIC, BULL."""
    taken: list[tuple[int, int]] = []
    found: list[tuple[int, int, str]] = []
    for kind, pattern in (("EXIT", EXIT_PHRASES), ("TRIM", TRIM_PHRASES), ("TOPIC", TOPIC_PHRASES), ("BULL", BULLISH_PHRASES)):
        for match in pattern.finditer(clause):
            start, end = match.span()
            if any(start < taken_end and taken_start < end for taken_start, taken_end in taken):
                continue
            before = clause[:start]
            if kind != "TOPIC" and HYPOTHETICAL_BEFORE.search(clause[:start + len(match.groupdict().get("fp") or "")]):
                continue
            if kind == "EXIT" and PAST_VIEW_BEFORE.search(before):
                continue
            if kind == "EXIT" and SOLD_OUT_OF.match(match.group(0)) and spans is not None:
                # "sold out of $X" is an exit; "sold out of capacity" is supply talk (a thesis topic, no stance).
                object_at = end + OBJECT_LEAD.match(clause[end:]).end()
                if not any(item[0] == object_at for item in spans):
                    taken.append((start, end))
                    found.append((start, end, "TOPIC"))
                    continue
            if kind == "BULL":
                if NEGATION_BEFORE.search(before):
                    continue
                if match.group(0).lower() in {"own", "owning", "holding"}:
                    if THIRD_PERSON_BEFORE.search(before) or OWN_OF_MINE.search(before):
                        continue
            taken.append((start, end))
            found.append((start, end, kind))
    return sorted(found)
def phrase_targets(start: int, end: int, clause: str, spans: list[tuple[int, int, str, dict[str, Any]]]) -> list[str]:
    """Tickers a phrase applies to: the nearest following one (plus a plain list continuing it), else the nearest preceding."""
    exception = EXCEPT_MARKER.search(clause, end)
    limit = exception.start() if exception else len(clause)
    following = [item for item in spans if item[0] >= end and item[1] <= limit]
    if following:
        chosen = [following[0]]
        for item in following[1:]:
            if LIST_GAP.match(clause[chosen[-1][1]:item[0]]):
                chosen.append(item)
            else:
                break
        return [item[2] for item in chosen]
    if exception:
        return []  # "trimmed everything except X": the excepted ticker is not the object
    preceding = [item for item in spans if item[1] <= start]
    if not preceding:
        return []
    chosen = [preceding[-1]]
    for item in reversed(preceding[:-1]):
        if LIST_GAP.match(clause[item[1]:chosen[-1][0]]):
            chosen.append(item)
        else:
            break
    return [item[2] for item in chosen]
def post_lines(text: str) -> list[tuple[str, bool]]:
    """The post's lines, each flagged True inside a third-party header block (the header line and the list under it)."""
    lines: list[tuple[str, bool]] = []
    inside = False
    for line in text.split("\n"):
        if THIRD_PARTY_HEADER.match(line):
            inside = True
        elif inside and not LIST_LINE.match(line):
            inside = False
        lines.append((line, inside))
    return lines
def anaphoric_targets(end: int, clause: str, spans: list[tuple[int, int, str, dict[str, Any]]],
                      previous: tuple[str, list[tuple[int, int, str, dict[str, Any]]]] | None) -> list[str]:
    """"I trimmed down those positions aside from X": the previous clause's listings, minus the excepted ones and listings
    joined to an excepted one by "/" ("$EWY / SK Hynix")."""
    if previous is None or not is_first_person(clause) or not ANAPHORIC_OBJECT.match(clause[end:]):
        return []
    prev_clause, prev_spans = previous
    exception = EXCEPT_MARKER.search(clause, end)
    excepted = {item[2] for item in spans if exception and item[0] >= exception.end()}
    chosen: list[str] = []
    for index, item in enumerate(prev_spans):
        if item[2] in excepted:
            continue
        neighbours = [prev_spans[j] for j in (index - 1, index + 1) if 0 <= j < len(prev_spans)]
        if any(other[2] in excepted and SLASH_GAP.match(prev_clause[min(other[1], item[1]):max(other[0], item[0])])
               for other in neighbours):
            continue
        if item[2] not in chosen:
            chosen.append(item[2])
    return chosen
def analyze_post(text: str, mapping: dict[str, Any], us: set[str]) -> dict[str, Any]:
    """Per-post reading: listings, per-ticker last stance (BULLISH, TRIM, BEARISH), thesis keys and relay classification."""
    found = listings_in(text, mapping, us)
    stance: dict[str, str] = {}
    thesis: set[str] = set()
    relay_keys: set[str] = set()
    nonrelay_keys: set[str] = set()
    any_relay = False
    any_first_person = False
    satire = bool(SATIRE.search(text))
    previous: tuple[str, list[tuple[int, int, str, dict[str, Any]]]] | None = None
    # Clauses never span a newline (SENTENCE_BREAK), so the post is read line by line.
    for line, third_party in post_lines(text):
        for clause in split_clauses(line):
            spans = listing_spans(clause, mapping, us)
            keys = {item[2] for item in spans}
            if is_first_person(clause):
                any_first_person = True
            if is_relay_clause(clause):
                any_relay = True
                relay_keys |= keys
                continue
            nonrelay_keys |= keys
            for start, end, kind in phrase_matches(clause, spans):
                if (satire or third_party) and kind != "TOPIC":
                    continue
                targets = phrase_targets(start, end, clause, spans)
                if not targets and kind in {"EXIT", "TRIM"}:
                    targets = anaphoric_targets(end, clause, spans, previous)
                for key in targets:
                    if kind == "TOPIC":
                        thesis.add(key)
                    else:
                        stance[key] = {"EXIT": "BEARISH", "TRIM": "TRIM", "BULL": "BULLISH"}[kind]
            if spans and not third_party:
                previous = (clause, spans)
    relay_post = bool(any_relay and not any_first_person)
    if relay_post:
        relay_keys = set(found)
    else:
        relay_keys -= nonrelay_keys
    return {"found": found, "stance": stance, "thesis": thesis, "relay_post": relay_post, "relay_keys": relay_keys}
def status_id(url: Any) -> str | None:
    match = STATUS_ID.search(str(url or ""))
    return match.group(1) if match else None
def post_key(post: dict[str, Any]) -> str:
    for name in ("originalSourceUrl", "originalUrl", "canonicalUrl"):
        identity = status_id(post.get(name))
        if identity:
            return identity
    for name in ("originalPostId", "originalTweetId"):
        identity = post.get(name)
        if isinstance(identity, (str, int)) and not isinstance(identity, bool) and str(identity):
            return str(identity)
    identity = status_id(post.get("sourceUrl")) or post.get("id")
    if isinstance(identity, (str, int)) and not isinstance(identity, bool) and str(identity):
        return str(identity)
    # An unidentified mirror does not acquire a fresh identity on each archive load.
    body = json.dumps([post.get("createdAtISO"), str(post.get("text") or "")],
                      ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    return "content:" + hashlib.sha256(body).hexdigest()
def source_kind(post: dict[str, Any]) -> str:
    if post.get("isRetweet") or post.get("isRepost") or post.get("retweeted_status") or post.get("retweetedStatus"):
        return "REPOST"
    if (post.get("isReply") or post.get("inReplyToStatusId") or post.get("in_reply_to_status_id")
            or str(post.get("text") or "").lstrip().startswith("@")):
        return "REPLY"
    return "QUOTE" if post.get("isQuote") or post.get("quoted_status_id") else "ORIGINAL"
def _metric(post: dict[str, Any], name: str) -> float:
    metrics = post.get("metrics")
    value = metrics.get(name) if isinstance(metrics, dict) else None
    if type(value) not in (int, float):
        return 0.0
    try:
        return max(0.0, float(value)) if math.isfinite(value) else 0.0
    except OverflowError:
        return 0.0
def source_input_sha256(document_or_signal: dict[str, Any] | None) -> str:
    """Normalize current source evidence; bind older captured operands exactly as unverified.

    Works on a full current signal document or one candidate row. Source references
    are deduplicated and sorted, so archive/mirror order does not create input churn.
    Legacy captured operands are bound in full as UNVERIFIED, not converted into source evidence.
    """
    if document_or_signal is None:
        signals = []
    elif not isinstance(document_or_signal, dict):
        raise ValueError("SERENITY_SOURCE_PROVENANCE_REQUIRED")
    else:
        is_document = "signals" in document_or_signal
        legacy = (document_or_signal.get("schema_version") != SCHEMA_VERSION if is_document else
                  "source_posts" not in document_or_signal)
        if legacy:
            # This claims only an exact captured operand, not complete original-post coverage.
            body = json.dumps({"provenance": "CAPTURED_OPERAND_UNVERIFIED", "captured_input": document_or_signal},
                              ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
            return hashlib.sha256(body).hexdigest()
        signals = document_or_signal["signals"] if is_document else [document_or_signal]
        if not isinstance(signals, list):
            raise ValueError("SERENITY_SOURCE_PROVENANCE_REQUIRED")
    canonical_rows = set()
    for signal in signals:
        if not isinstance(signal, dict) or not isinstance(signal.get("symbol"), str):
            raise ValueError("SERENITY_SOURCE_PROVENANCE_REQUIRED")
        refs = signal.get("source_posts")
        if not isinstance(refs, list) or not refs:
            raise ValueError("SERENITY_SOURCE_PROVENANCE_REQUIRED")
        sources = set()
        for ref in refs:
            if (not isinstance(ref, dict) or not isinstance(ref.get("post_id"), str)
                    or not ref["post_id"] or parse_time(ref.get("created_at")) is None
                    or ref.get("source_kind") not in {"ORIGINAL", "REPLY", "QUOTE"}
                    or not isinstance(ref.get("content_sha256"), str)
                    or re.fullmatch(r"[0-9a-f]{64}", ref["content_sha256"]) is None):
                raise ValueError("SERENITY_SOURCE_PROVENANCE_REQUIRED")
            item = {key: ref[key] for key in ("post_id", "created_at", "source_kind", "content_sha256")}
            item.update({key: _metric({"metrics": ref}, key) for key in ("likes", "retweets")})
            sources.add(json.dumps(item, ensure_ascii=True, sort_keys=True, separators=(",", ":")))
        stable = {"symbol": signal["symbol"], "source_posts": sorted(sources)}
        canonical_rows.add(json.dumps(stable, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False))
    body = json.dumps({"evidence_family": "SERENITY_AUTHOR", "source_records": sorted(canonical_rows)},
                      ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(body).hexdigest()
def _prepared_posts(archive: dict[str, Any], now: datetime, excluded: set[str]) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """One source-bound post for scoring AND chronology; conflicting copies fail closed."""
    stats = {"duplicate_posts_skipped": 0, "reposts_skipped": 0, "invalid_dates_skipped": 0,
             "future_dates_skipped": 0, "conflicting_source_posts_skipped": 0}
    grouped: dict[str, list[dict[str, Any]]] = {}
    for post in archive.get("posts", []):
        if not isinstance(post, dict):
            continue
        if source_kind(post) == "REPOST":
            stats["reposts_skipped"] += 1
            continue
        created = parse_time(post.get("createdAtISO"))
        if created is None:
            stats["invalid_dates_skipped"] += 1
            continue
        if created > now:
            stats["future_dates_skipped"] += 1
            continue
        identity = post_key(post)
        if identity in excluded:
            continue
        grouped.setdefault(identity, []).append(post)
    selected = []
    seen_content: set[str] = set()
    for identity in sorted(grouped):
        copies = grouped[identity]
        signatures = {(SS_iso(parse_time(post["createdAtISO"])), str(post.get("text") or "").strip(), source_kind(post))
                      for post in copies}
        if len(signatures) != 1:
            stats["conflicting_source_posts_skipped"] += len(copies)
            continue
        created, text, kind = next(iter(signatures))
        content_hash = hashlib.sha256(json.dumps([created, text], ensure_ascii=True,
                                                 separators=(",", ":")).encode("utf-8")).hexdigest()
        stats["duplicate_posts_skipped"] += len(copies) - 1
        if content_hash in seen_content:
            stats["duplicate_posts_skipped"] += 1
            continue
        seen_content.add(content_hash)
        post = max(copies, key=lambda row: (_metric(row, "likes"), _metric(row, "retweets")))
        selected.append({**post, "createdAtISO": created, "_source_key": identity,
                         "_source_kind": kind, "_content_sha256": content_hash})
    selected.sort(key=lambda post: (post["createdAtISO"], post["_source_key"]))
    return selected, stats
def mirror_state(now: datetime, latest_post: datetime | None) -> tuple[float | None, str]:
    if latest_post is None or latest_post.tzinfo is None or latest_post > now:
        return None, "UNKNOWN"
    hours = (now - latest_post).total_seconds() / 3600
    return round(hours, 1), ("FRESH" if hours <= SS_MIRROR_FRESH_HOURS else "STALE" if hours <= MIRROR_STALE_HOURS else "DEAD")
def build_signals(archive: dict[str, Any], mapping: dict[str, Any], us: set[str], now: datetime, *,
                  exclude_ids: Iterable[str] = ()) -> dict[str, Any]:
    start = now - timedelta(days=WINDOW_DAYS)
    excluded = {str(item) for item in exclude_ids}
    signals: dict[str, dict[str, Any]] = {}
    newest: dict[str, tuple[datetime, str]] = {}
    relay_pending: dict[str, int] = {}
    relay_posts = 0
    latest_post: datetime | None = None
    posts, provenance = _prepared_posts(archive, now, excluded)
    for post in posts:
        created = parse_time(post["createdAtISO"])
        latest_post = max(latest_post or created, created)
        if created < start:
            continue
        text = str(post.get("text") or "")
        reading = analyze_post(text, mapping, us)
        found = reading["found"]
        if not found:
            continue
        if reading["relay_post"]:
            relay_posts += 1
        for key in reading["relay_keys"]:
            relay_pending[key] = relay_pending.get(key, 0) + 1
        counted = {key: listing for key, listing in found.items() if key not in reading["relay_keys"]}
        if not counted:
            continue
        origin = post["_source_kind"]
        is_reply = origin == "REPLY"
        engagement = math.log1p(_metric(post, "likes") + 2 * _metric(post, "retweets"))
        decay = 0.5 ** ((now - created).total_seconds() / 86400 / HALF_LIFE_DAYS)
        financing = bool(FINANCING.search(text))
        url = (f"https://x.com/aleabitoreddit/status/{post['_source_key']}" if post["_source_key"].isdigit()
               else str(post.get("sourceUrl") or ""))
        for key, listing in counted.items():
            row = signals.setdefault(key, {"symbol": listing["symbol"], "name": listing.get("name"), "exchange": listing.get("exchange"),
                                           "currency": listing.get("currency"), "mentions": 0, "bullish": 0, "bearish": 0,
                                           "financing_concerns": 0, "intensity": 0.0, "latest_at": None, "latest_url": None,
                                           "top_post": None, "thesis_mentions": 0, "reply_mentions": 0, "relay_mentions": 0,
                                           "bullish_decayed": 0.0, "bearish_decayed": 0.0,
                                           "post_kinds": {"ORIGINAL": 0, "REPLY": 0, "QUOTE": 0, "REPOST": 0},
                                           "latest_source_kind": None, "source_verification": "ARCHIVE_ONLY",
                                           "evidence_family": "SERENITY_AUTHOR", "independent_source_count": 1,
                                           "mirror_status": "MIRROR_ONLY", "latest_content_sha256": None,
                                           "source_posts": []})
            row["mentions"] += 1
            row["source_posts"].append({"post_id": post["_source_key"], "created_at": SS_iso(created),
                                        "source_kind": origin, "content_sha256": post["_content_sha256"],
                                        "likes": _metric(post, "likes"), "retweets": _metric(post, "retweets")})
            row["post_kinds"][origin] += 1
            row["reply_mentions"] += int(is_reply)
            row["financing_concerns"] += int(financing)
            row["thesis_mentions"] += int(key in reading["thesis"])
            kind = reading["stance"].get(key)
            if kind == "BULLISH":
                row["bullish"] += 1
                row["bullish_decayed"] += decay
            elif kind in {"BEARISH", "TRIM"}:
                row["bearish"] += 1
                row["bearish_decayed"] += decay * (1.0 if kind == "BEARISH" else TRIM_WEIGHT)
            if kind and (key not in newest or created > newest[key][0]):
                newest[key] = (created, kind)
            row["intensity"] += decay * (1.0 + engagement / 6.0) * (0.5 if len(found) > 4 else 1.0)
            if row["latest_at"] is None or created > parse_time(row["latest_at"]):
                row["latest_at"], row["latest_url"], row["latest_source_kind"] = SS_iso(created), url, origin
                row["latest_content_sha256"] = post["_content_sha256"]
            likes = int(_metric(post, "likes"))
            if row["top_post"] is None or likes > row["top_post"]["likes"]:
                row["top_post"] = {"url": url, "created_at": SS_iso(created), "likes": likes, "excerpt": text[:160],
                                   "source_kind": origin, "content_sha256": post["_content_sha256"]}
    for key, row in signals.items():
        row["intensity"] = round(row["intensity"], 3)
        row["bullish_decayed"] = round(row["bullish_decayed"], 4)
        row["bearish_decayed"] = round(row["bearish_decayed"], 4)
        row["relay_mentions"] = relay_pending.get(key, 0)
        last = newest.get(key)
        row["last_stance"] = last[1] if last else None
        row["last_stance_at"] = SS_iso(last[0]) if last else None
        # Posts often mix names ("trimmed X, started Y"); stance is read per clause. A recent exit that is not outweighed
        # by the decayed bullish weight turns the symbol BEARISH; a lone trim never does.
        row["stance"] = ("BEARISH" if row["last_stance"] == "BEARISH" and row["bearish_decayed"] >= BEARISH_SHARE * row["bullish_decayed"]
                         else "BULLISH" if row["bullish_decayed"] > 0 else "MENTIONED")
    ranked = sorted(signals.values(), key=lambda item: (-item["intensity"], item["symbol"]))
    lag_hours, lag_status = mirror_state(now, latest_post)
    # Separate chronology pass: never change the legacy loop, row ordering, stance or weighting.
    types = post_type_timeline(archive, mapping, us, now, exclude_ids=excluded)
    first_thesis: dict[str, str] = {}
    latest_type: dict[str, str] = {}
    lap_counts: dict[str, int] = {}
    lap_cutoff = SS_iso(now - timedelta(days=60))
    for event in types:
        key = event["symbol"]
        latest_type[key] = event["post_type"]
        if event["post_type"] == "NEW_THESIS":
            first_thesis.setdefault(key, event["created_at"])
        if event["post_type"] == "VICTORY_LAP" and event["created_at"] >= lap_cutoff:
            lap_counts[key] = lap_counts.get(key, 0) + 1
    for row in ranked:
        key = row["symbol"]
        row["first_thesis_at"] = first_thesis.get(key)
        row["latest_post_type"] = latest_type.get(key)
        row["victory_laps_60d"] = lap_counts.get(key, 0)
        row["source_age_hours"], row["source_freshness"] = mirror_state(now, parse_time(row["latest_at"]))
    retrieved = parse_time(archive.get("retrieved_at"))
    retrieval_hours, retrieval_status = mirror_state(now, retrieved)
    if retrieval_status == "UNKNOWN":
        lag_status = "UNKNOWN"
    return {"schema_version": SCHEMA_VERSION, "generated_at": SS_iso(now), "window_days": WINDOW_DAYS, "half_life_days": HALF_LIFE_DAYS,
            "source": {"url": archive["source_url"], "repository": archive["repository"], "retrieved_at": archive["retrieved_at"],
                       "sha256": archive["sha256"], "latest_post_at": SS_iso(latest_post) if latest_post else None,
                       "mirror_lag_hours": lag_hours, "mirror_status": lag_status,
                       "source_freshness": mirror_state(now, latest_post)[1],
                       "retrieval_age_hours": retrieval_hours, "retrieval_status": retrieval_status,
                       "evidence_family": "SERENITY_AUTHOR", "independent_source_count": 1 if posts else 0,
                       "oembed": {"enabled": False, "checked": 0, "ok": 0, "not_found": 0, "unavailable": 0},
                       "authority": "LEAD_ONLY_NOT_COMPANY_FACT"},
            "relay": {"posts": relay_posts, "mentions": sum(relay_pending.values())},
            "provenance": {"post_types": ["ORIGINAL", "REPLY", "QUOTE", "REPOST"],
                           "unique_posts_seen": len(posts), **provenance,
                           "source_verification": "ARCHIVE_ONLY", "direct_content_verified": False},
            "signals": ranked, "post_types": types}
POST_TYPES = frozenset({"NEW_THESIS", "REAFFIRMATION", "WATCHLIST_MAP", "VICTORY_LAP", "OTHER"})
def post_type_timeline(archive: dict[str, Any], mapping: dict[str, Any], us: set[str], now: datetime, *,
                       exclude_ids: Iterable[str] = ()) -> list[dict[str, str]]:
    """Classify each counted (post, listing) chronologically, independently of the legacy scoring loop.

    A single multi-ticker original has one row per counted symbol because its thesis history may differ per symbol.
    First apply EXACTLY the existing retweet, 120-day, excluded-oEmbed, relay and stance/negation/satire/header guards.
    For each counted symbol: satire and third-party-header-only mentions -> OTHER; an impersonal >=3-listing
    supplier/watchlist map -> WATCHLIST_MAP; with a prior first bullish mention, a gain/"called it" claim on that
    held name (and no bearish/trim stance) -> VICTORY_LAP; the first remaining bullish stance in the window ->
    NEW_THESIS; any later bullish stance -> REAFFIRMATION; otherwise OTHER. A claim alone cannot start a thesis.
    The rules are derived metadata, NOT evidence, investible picks, phase signals or scoring inputs.
    """
    start = now - timedelta(days=WINDOW_DAYS)
    excluded = {str(item) for item in exclude_ids}
    candidates: list[tuple[datetime, str, str, str, dict[str, Any], set[str], bool, bool, str, str, str]] = []
    posts, _ = _prepared_posts(archive, now, excluded)
    for post in posts:
        created = parse_time(post["createdAtISO"])
        if created < start:
            continue
        body = str(post.get("text") or "")
        reading = analyze_post(body, mapping, us)
        counted = set(reading["found"]) - reading["relay_keys"]
        if not counted:
            continue
        third_party_keys = set()
        personal_keys = set()
        for line, third_party in post_lines(body):
            line_keys = set(listings_in(line, mapping, us))
            if third_party:
                third_party_keys.update(line_keys)
            else:
                personal_keys.update(line_keys)
        impersonal_map = (len(counted) >= 3 and not reading["stance"] and not third_party_keys)
        satire = bool(SATIRE.search(body))
        url = (f"https://x.com/aleabitoreddit/status/{post['_source_key']}" if post["_source_key"].isdigit()
               else str(post.get("sourceUrl") or ""))
        for key in counted:
            candidates.append((created, post["_source_key"], key, url, reading,
                               third_party_keys - personal_keys, impersonal_map, satire, body,
                               post["_source_kind"], post["_content_sha256"]))
    candidates.sort(key=lambda item: (item[0], item[1], item[2]))
    first_bullish: set[str] = set()
    result: list[dict[str, str]] = []
    for created, post_id, key, url, reading, third_party_only, map_post, satire, body, origin, content_hash in candidates:
        stance = reading["stance"].get(key)
        if satire or key in third_party_only:
            kind = "OTHER"
        elif map_post:
            kind = "WATCHLIST_MAP"
        elif (key in first_bullish and VICTORY_CLAIM.search(body) and stance not in {"BEARISH", "TRIM"}
              and not re.search(r"\b(?:didn't|didnt|never|not)\s+(?:really\s+)?(?:call|tell)\b", body, re.I)):
            kind = "VICTORY_LAP"
        elif stance == "BULLISH":
            kind = "REAFFIRMATION" if key in first_bullish else "NEW_THESIS"
            first_bullish.add(key)
        else:
            kind = "OTHER"
        assert kind in POST_TYPES
        result.append({"symbol": key, "post_id": post_id, "created_at": SS_iso(created),
                       "source_url": url, "post_type": kind, "source_kind": origin,
                       "content_sha256": content_hash, "evidence_family": "SERENITY_AUTHOR",
                       "mirror_status": "MIRROR_ONLY", "source_freshness": mirror_state(now, created)[1]})
    return result
