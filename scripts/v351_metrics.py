#!/usr/bin/env python3
"""v3.5.1 (M1): SEC companyfacts + T05 price row into owner company metrics."""
from __future__ import annotations
import functools, re
from datetime import date, timedelta
from typing import Any

FORMS = frozenset({"10-K", "10-K/A", "10-Q", "10-Q/A", "20-F", "20-F/A", "40-F", "40-F/A", "6-K", "6-K/A"})
TAGS = {"rev": ("RevenueFromContractWithCustomerExcludingAssessedTax", "RevenueFromContractWithCustomerIncludingAssessedTax", "Revenues", "SalesRevenueNet", "SalesRevenueGoodsNet"),
        "oi": ("OperatingIncomeLoss",), "gp": ("GrossProfit",), "cor": ("CostOfRevenue", "CostOfGoodsAndServicesSold"),
        "pre": ("IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest", "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments"),
        "tax": ("IncomeTaxExpenseBenefit",), "ni": ("NetIncomeLoss", "ProfitLoss"), "da": ("DepreciationDepletionAndAmortization", "DepreciationAndAmortization", "DepreciationAmortizationAndAccretionNet"),
        "cfo": ("NetCashProvidedByUsedInOperatingActivities", "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"),
        "capex": ("PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets", "PaymentsForCapitalImprovements", "PaymentsToAcquireOtherPropertyPlantAndEquipment"),
        "assets": ("Assets",), "liab": ("Liabilities",), "eq": ("StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"),
        "eq_nci": ("StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",),
        "cash": ("CashAndCashEquivalentsAtCarryingValue", "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents"),
        "debt_cur": ("DebtCurrent", "LongTermDebtCurrent"), "debt_lt": ("LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations"), "debt_tot": ("LongTermDebt", "DebtInstrumentCarryingAmount", "DebtAndCapitalLeaseObligations")}
IFRS_TAGS = {"rev": ("Revenue", "RevenueFromContractsWithCustomers"), "oi": ("ProfitLossFromOperatingActivities",), "gp": ("GrossProfit",), "cor": ("CostOfSales",), "pre": ("ProfitLossBeforeTax",), "tax": ("IncomeTaxExpenseContinuingOperations",), "ni": ("ProfitLoss", "ProfitLossAttributableToOwnersOfParent"), "da": ("DepreciationAndAmortisationExpense", "AdjustmentsForDepreciationAndAmortisationExpense"), "cfo": ("CashFlowsFromUsedInOperatingActivities", "CashFlowsFromUsedInOperatingActivitiesContinuingOperations"), "capex": ("PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities",), "assets": ("Assets",), "liab": ("Liabilities",), "eq": ("EquityAttributableToOwnersOfParent", "Equity"), "eq_nci": ("Equity",), "cash": ("CashAndCashEquivalents",), "debt_cur": (), "debt_lt": ("NoncurrentPortionOfNoncurrentBondsIssued", "NoncurrentPortionOfNoncurrentLoansReceived", "NoncurrentPortionOfNoncurrentNotesAndDebenturesIssued"), "debt_tot": ("Borrowings",)}
KEYS, MERGE_KEYS = ("roic", "roe", "dr", "nde", "fcf", "fm", "rc", "r2", "pc", "gm"), frozenset({"capex"})
TAX_CAP, TAX_DEFAULT, STALE_DAYS, PREPAY_TTL_DAYS, TTM_SAME_PERIOD_DAYS, TTM_ALIGN_DAYS = 0.40, 0.21, 800, 400, 7, 100
_day = functools.lru_cache(maxsize=4096)(date.fromisoformat)
_near = lambda a, b, days: abs((a - b).days) <= days
_fy = lambda r: 350 <= (_day(r["end"]) - _day(r["start"])).days <= 380
_same = lambda *ends: (max(ds := [_day(e) for e in ends]) - min(ds)).days <= TTM_SAME_PERIOD_DAYS
_all = lambda reason, r2: {k: r2 if k == "r2" else reason for k in KEYS}

def unit_of(facts: dict[str, Any]) -> str:
    best: dict[str, tuple[str, int]] = {}
    for tax, tags in (("us-gaap", TAGS["rev"]), ("ifrs-full", IFRS_TAGS["rev"])):
        for tag in tags:
            for unit, rows in ((((facts.get("facts") or {}).get(tax) or {}).get(tag) or {}).get("units") or {}).items():
                if ends := [r["end"] for r in rows if isinstance(r, dict) and r.get("form") in FORMS and r.get("end") and "start" in r]:
                    last, n = best.get(unit, ("", 0)); best[unit] = (max(last, max(ends)), n + len(ends))
    return max(best, key=lambda u: (best[u][0], best[u][1], u == "USD")) if best else "USD"

def _cands(facts: dict[str, Any], key: str, duration: bool, unit: str | None = None) -> list[list[dict[str, Any]]]:
    out, unit = [], (unit if unit is not None else unit_of(facts))
    for tax, tag in [("us-gaap", t) for t in TAGS[key]] + [("ifrs-full", t) for t in IFRS_TAGS.get(key, ())]:
        got: dict[tuple[str, str], dict[str, Any]] = {}
        for r in ((((facts.get("facts") or {}).get(tax) or {}).get(tag) or {}).get("units") or {}).get(unit) or []:
            if isinstance(r, dict) and r.get("form") in FORMS and r.get("end") and isinstance(r.get("val"), (int, float)) and ("start" in r) == duration:
                if (k := (r.get("start", ""), r["end"])) not in got or str(r.get("filed")) >= str(got[k].get("filed")): got[k] = r
        if got: out.append(list(got.values()))
    if key in MERGE_KEYS and len(out) > 1:
        merged: dict[tuple[str, str], dict[str, Any]] = {}
        for rs in out:
            for r in rs:
                if (k := (r.get("start", ""), r["end"])) not in merged or str(r.get("filed")) > str(merged[k].get("filed")): merged[k] = r
        out.append(list(merged.values()))
    return sorted(out, key=lambda rs: (max(r["end"] for r in rs), len(rs)), reverse=True)

def _ttm(rows: list[dict[str, Any]], upto: str | None = None) -> tuple[float, str, str] | None:
    if not (rows := [r for r in rows if upto is None or r["end"] <= upto]): return None
    last = max(rows, key=lambda r: (r["end"], (_day(r["end"]) - _day(r["start"])).days))
    if _fy(last): return last["val"], last["end"], str(last.get("filed"))
    s, e = _day(last["start"]), _day(last["end"]); span = (e - s).days
    fy = next((r for r in rows if _fy(r) and _near(_day(r["end"]), s - timedelta(days=1), 7)), None)
    prior = next((r for r in rows if _near(_day(r["start"]), s - timedelta(days=365), 10) and _near(_day(r["end"]), e - timedelta(days=365), 10) and abs((_day(r["end"]) - _day(r["start"])).days - span) <= 12), None)
    if fy and prior: return fy["val"] + last["val"] - prior["val"], last["end"], str(last.get("filed"))
    q_by_end: dict[str, dict[str, Any]] = {}
    for r in rows:
        if 80 <= (_day(r["end"]) - _day(r["start"])).days <= 100 and (r["end"] not in q_by_end or str(r.get("filed")) >= str(q_by_end[r["end"]].get("filed"))): q_by_end[r["end"]] = r
    q4 = [q_by_end[k] for k in sorted(q_by_end)[-4:]]
    return (sum(r["val"] for r in q4), q4[-1]["end"], max(str(r.get("filed")) for r in q4)) if len(q4) == 4 and all(75 <= (_day(b["end"]) - _day(a["end"])).days <= 110 and _day(a["end"]) < _day(b["start"]) for a, b in zip(q4, q4[1:])) else None
_at = lambda facts, key, day: next((r["val"] for rs in _cands(facts, key, False) for r in rs if r["end"] == day), None)
_ttm_of = lambda facts, key, day, upto=None: next((t for rs in _cands(facts, key, True) if (t := _ttm(rs, upto)) is not None and abs((_day(t[1]) - _day(day)).days) <= TTM_ALIGN_DAYS), None)
_fy_pair = lambda rows: (fys[-1], old) if (fys := sorted((r for r in rows if _fy(r)), key=lambda r: r["end"])) and (old := next((r for r in fys if _near(_day(r["end"]), _day(fys[-1]["end"]) - timedelta(days=730), 25)), None)) else None
_r2_reason = lambda px: named if isinstance((named := (px.get("return_reasons") or {}).get("cagr_2y")), str) and re.fullmatch(r"[A-Z][A-Z0-9_]{2,39}", named) else "TWO_YEAR_RETURN_BELOW_MINUS_100" if isinstance((ret := px.get("ret_2y")), (int, float)) and ret <= -1.0 else "PRICE_HISTORY_UNDER_2Y"

def since_first_close(px: dict[str, Any] | None) -> list[Any] | None:
    try:
        jumps = [str(j["date"]) for j in px.get("outlier_jumps") or []]; closes = [c for c in px["closes_w"] if not jumps or c[0] > max(jumps)]
        (d0, c0), (d1, c1) = closes[0], closes[-1]; days = (_day(d1) - _day(d0)).days
        return None if days < 7 or c0 <= 0 or c1 <= 0 else [round(((c1 / c0) ** (365.25 / days) - 1 if days >= 365 else c1 / c0 - 1) * 100, 1), d1, d0]
    except (TypeError, KeyError, ValueError, IndexError): return None

def compute(facts: dict[str, Any] | None, price_row: dict[str, Any] | None, today: date, prepay: dict[str, Any] | None = None, fx: dict[str, Any] | None = None, *, unit: str | None = None) -> dict[str, Any]:
    unit = unit if unit is not None else (unit_of(facts) if facts else "USD"); out = _compute(facts, price_row, today, prepay, unit=unit)
    if unit != "USD" and isinstance(out.get("fcf"), list):
        rate = ((fx or {}).get(unit) or {}).get("usd_per_unit")
        out["fcf"] = [round(out["fcf"][0] * rate), *out["fcf"][1:]] if isinstance(rate, (int, float)) and not isinstance(rate, bool) and rate > 0 else "NO_FX_RATE"
    since = since_first_close(price_row) if out.get("r2") == "PRICE_HISTORY_UNDER_2Y" and isinstance(price_row, dict) else None
    return {**out, **({"r2s": since} if since else {})}

def _compute(facts: dict[str, Any] | None, price_row: dict[str, Any] | None, today: date, prepay: dict[str, Any] | None = None, *, unit: str | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {}; px = price_row if isinstance(price_row, dict) else None; cagr = None if px is None else px.get("cagr_2y")
    out["r2"] = "NO_PRICE_ROW" if px is None else "NO_QUOTE" if px.get("price_state") != "QUOTED" else _r2_reason(px) if not isinstance(cagr, (int, float)) else [round(cagr * 100, 1), str(px.get("asof")), str(px.get("asof"))]
    if not facts: return _all("NO_FACTS_FILE", out["r2"])
    if not ((facts.get("facts") or {}).get("us-gaap") or (facts.get("facts") or {}).get("ifrs-full")): return _all("NO_US_GAAP_FACTS", out["r2"])
    u, cache = (unit if unit is not None else unit_of(facts)), {}; cands = lambda k, dur: cache.setdefault((k, dur), _cands(facts, k, dur, unit=u))
    at, ttm_of = (lambda k, d: next((r["val"] for rs in cands(k, False) for r in rs if r["end"] == d), None)), (lambda k, d, upto=None: next((t for rs in cands(k, True) if (t := _ttm(rs, upto)) is not None and abs((_day(t[1]) - _day(d)).days) <= TTM_ALIGN_DAYS), None))
    if not (assets := next(iter(cands("assets", False)), None)): return _all("NO_BALANCE_SHEET", out["r2"])
    top = max(assets, key=lambda r: r["end"]); day, filed = top["end"], str(top.get("filed"))
    if (today - _day(day)).days > STALE_DAYS: return _all("FACTS_STALE", out["r2"])
    ttm = {k: ttm_of(k, day) for k in ("rev", "oi", "gp", "cor", "pre", "tax", "ni", "da", "cfo", "capex")}; val = lambda k: None if ttm[k] is None else ttm[k][0]
    eq, cash, lt = at("eq", day), at("cash", day) or 0.0, at("debt_lt", day); debt = (at("debt_cur", day) or 0.0) + lt if lt is not None else (at("debt_tot", day) or 0.0)
    ref, oi, rev, mm = (lambda v, d=day, f=filed: [v, d, f]), val("oi"), val("rev"), "TTM_PERIOD_MISMATCH"
    if oi is None: out["roic"] = out["nde"] = "NO_OPERATING_INCOME_TTM"
    else:
        pre, tax = val("pre"), val("tax"); rate = min(max(tax / pre, 0.0), TAX_CAP) if (pre and pre > 0 and tax is not None and _same(ttm["oi"][1], ttm["pre"][1], ttm["tax"][1])) else TAX_DEFAULT
        ic, ebitda = (None if eq is None else debt + eq - cash), (None if val("da") is None else oi + val("da"))
        out["roic"] = "NO_EQUITY" if ic is None else mm if not _same(ttm["oi"][1], day) else "INVESTED_CAPITAL_NONPOSITIVE" if ic <= 0 else ref(round(oi * (1 - rate) / ic * 100, 1))
        out["nde"] = "NO_DA_TTM" if ebitda is None else mm if not _same(ttm["oi"][1], ttm["da"][1], day) else "EBITDA_NONPOSITIVE" if ebitda <= 0 else ref(round((debt - cash) / ebitda, 2))
    out["roe"] = "NO_NET_INCOME_TTM" if val("ni") is None else "NO_EQUITY" if eq is None else mm if not _same(ttm["ni"][1], day) else "EQUITY_NONPOSITIVE" if eq <= 0 else ref(round(val("ni") / eq * 100, 1))
    liab, eq_all = at("liab", day), at("eq_nci", day); liab = liab if liab is not None else (None if eq is None else top["val"] - (eq_all if eq_all is not None else eq))
    out["dr"] = "NO_LIABILITIES" if liab is None else "ASSETS_NONPOSITIVE" if top["val"] <= 0 else ref(round(liab / top["val"] * 100, 1))
    if val("cfo") is None or val("capex") is None or not _same(ttm["cfo"][1], ttm["capex"][1]): out["fcf"] = out["fm"] = "NO_CFO_TTM" if val("cfo") is None else "NO_CAPEX_TAG" if val("capex") is None else mm
    else:
        f = val("cfo") - val("capex"); out["fcf"] = ref(round(f), ttm["cfo"][1], ttm["cfo"][2])
        out["fm"] = "NO_REVENUE_TTM" if not rev or rev <= 0 else mm if not _same(ttm["cfo"][1], ttm["rev"][1]) else ref(round(f / rev * 100, 1), ttm["cfo"][1], ttm["cfo"][2])
    pairs = [p for rs in cands("rev", True) if (p := _fy_pair(rs)) is not None]; pair = next((p for p in pairs if (today - _day(p[0]["end"])).days <= STALE_DAYS), None)
    out["rc"] = ("REVENUE_FY_STALE" if pairs else "REVENUE_HISTORY_UNDER_2Y") if pair is None else "REVENUE_NONPOSITIVE" if pair[0]["val"] <= 0 or pair[1]["val"] <= 0 else [round(((pair[0]["val"] / pair[1]["val"]) ** 0.5 - 1) * 100, 1), pair[0]["end"], str(pair[0].get("filed"))]
    rev_pc = None if not prepay else ttm_of("rev", prepay["as_of"], prepay["as_of"])
    out["pc"] = ("NO_PREPAYMENTS" if not prepay else "PREPAY_STALE" if (today - _day(prepay["as_of"])).days > PREPAY_TTL_DAYS else "NO_REVENUE_TTM" if not rev or rev <= 0 else mm if rev_pc is None or not _same(prepay["as_of"], rev_pc[1]) else "NO_REVENUE_TTM" if rev_pc[0] <= 0 else "PREPAY_NEGLIGIBLE" if round(prepay["amount"] / rev_pc[0] * 100, 1) == 0 else [round(prepay["amount"] / rev_pc[0] * 100, 1), prepay["as_of"], rev_pc[2]])
    gp_k = "gp" if val("gp") is not None else "cor"; gross = val("gp") if gp_k == "gp" else None if val("cor") is None else (rev or 0) - val("cor")
    out["gm"] = "NO_GROSS_PROFIT_TTM" if gross is None else "NO_REVENUE_TTM" if not rev or rev <= 0 else mm if not _same(ttm[gp_k][1], ttm["rev"][1]) else "GM_OUT_OF_RANGE" if abs(gross / rev * 100) > 1000 else ref(round(gross / rev * 100, 1), ttm[gp_k][1], ttm[gp_k][2])
    return {k: out[k] for k in KEYS}

def build(universe: list[str], index: dict[str, tuple[str, Any]], prices: dict[str, Any] | None, today: date, load=None, fund: dict[str, Any] | None = None) -> dict[str, dict[str, Any]]:
    import json; from ladder_inputs import prepayments; out = {}
    for sym in (s.upper() for s in universe):
        try: _cik, p = index.get(sym, (None, None)); facts = (load or (lambda fp: json.loads(fp.read_text(encoding="utf-8"))))(p) if p and p.is_file() else None
        except (OSError, ValueError): facts = None
        try: u = unit_of(facts) if facts else "USD"; out[sym] = compute(facts, ((prices or {}).get("symbols") or {}).get(sym), today, prepayments(facts, u) if facts else None, ((prices or {}).get("fx") or {}).get("rates"), unit=u)
        except Exception: out[sym] = {k: "METRIC_ERROR" for k in KEYS}
        if fund is not None and fund.get(sym) and out[sym].get("roic") in ("NO_FACTS_FILE", "NO_US_GAAP_FACTS"):
            import nonsec_fundamentals as nsf; got = nsf.metrics(fund.get(sym), today); plain = lambda v: v[0] if isinstance(v, list) else v
            out[sym] = {**out[sym], "xs": [plain(got[k]) for k in ("roic", "nde", "fcf", "fm", "gm", "yoy", "nim")], **{k: got[k] for k in ("yb", "tb") if k in got}}
    return out
