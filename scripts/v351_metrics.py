#!/usr/bin/env python3
"""v3.5.1 (M1): the one place that turns SEC companyfacts + the T05 price row into the owner's company metrics.

Each metric is `[value, period_end, filed]` (percent with one decimal, `nde` as a ratio, `fcf` in USD) or a named reason string; nothing is ever
silently blank. Formulas (all TTM = latest fiscal year + current YTD - prior-year YTD, balance items at the newest balance date B):
  roic = NOPAT / (debt + equity - cash), NOPAT = operating income x (1 - tax rate), tax rate = tax / pretax clamped to 0..40 % (21 % when pretax <= 0)
  roe  = net income / equity            dr  = Liabilities / Assets (else Assets - equity)        nde = (debt - cash) / EBITDA, EBITDA = operating income + D&A
  fcf  = CFO - CapEx                    fm  = fcf / revenue                                      rc  = 2-year revenue CAGR (fiscal years)
  r2   = 2-year annualised price return (T05 cagr_2y)                                            pc  = prepayments (contract liability + deposits) / revenue
  gm   = gross profit / revenue (both TTM, ending on the same period within a week); v3.5.4: else (revenue - cost of revenue) / revenue for a filer without a GrossProfit tag
shortcut: a filer without any debt or cash tag is treated as debt-free / cash-free (a custom-tag debt is not seen); upgrade when a case shows up.
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

FORMS = frozenset({"10-K", "10-K/A", "10-Q", "10-Q/A", "20-F", "20-F/A", "40-F", "40-F/A"})
TAGS = {
    "rev": ("RevenueFromContractWithCustomerExcludingAssessedTax", "RevenueFromContractWithCustomerIncludingAssessedTax", "Revenues", "SalesRevenueNet", "SalesRevenueGoodsNet"),
    "oi": ("OperatingIncomeLoss",), "gp": ("GrossProfit",), "cor": ("CostOfRevenue", "CostOfGoodsAndServicesSold"),   # cor: the gross-margin fallback (revenue - cost of revenue)
    "pre": ("IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
            "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments"),
    "tax": ("IncomeTaxExpenseBenefit",), "ni": ("NetIncomeLoss", "ProfitLoss"),
    "da": ("DepreciationDepletionAndAmortization", "DepreciationAndAmortization", "DepreciationAmortizationAndAccretionNet"),
    "cfo": ("NetCashProvidedByUsedInOperatingActivities", "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"),
    "capex": ("PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets", "PaymentsForCapitalImprovements"),
    "assets": ("Assets",), "liab": ("Liabilities",),
    "eq": ("StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"),
    "eq_nci": ("StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",),
    "cash": ("CashAndCashEquivalentsAtCarryingValue", "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents"),
    "debt_cur": ("DebtCurrent", "LongTermDebtCurrent"), "debt_lt": ("LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations"), "debt_tot": ("LongTermDebt", "DebtInstrumentCarryingAmount", "DebtAndCapitalLeaseObligations"),
}
KEYS = ("roic", "roe", "dr", "nde", "fcf", "fm", "rc", "r2", "pc", "gm")   # gm (v3.5.2): gross margin, GrossProfit / Revenues TTM
TAX_CAP, TAX_DEFAULT, STALE_DAYS = 0.40, 0.21, 400
TTM_SAME_PERIOD_DAYS = 7   # ends of the TTMs combined in one metric may differ by this much (R31 G3)
TTM_ALIGN_DAYS = 100   # a TTM must end within this many days of the balance date it is divided by (R30 F4)


def _day(text: str) -> date:
    return date.fromisoformat(text)


def _cands(facts: dict[str, Any], key: str, duration: bool) -> list[list[dict[str, Any]]]:
    """Per tag of the group, its rows deduped per period on the newest filing; the tag whose newest period ends last comes first (a filer that
    switches tag keeps working), an incomplete series falls through to the next tag."""
    out = []
    for tag in TAGS[key]:
        got: dict[tuple[str, str], dict[str, Any]] = {}
        for r in ((((facts.get("facts") or {}).get("us-gaap") or {}).get(tag) or {}).get("units") or {}).get("USD") or []:
            if not (isinstance(r, dict) and r.get("form") in FORMS and r.get("end") and isinstance(r.get("val"), (int, float)) and ("start" in r) == duration):
                continue
            k = (r.get("start", ""), r["end"])
            if k not in got or str(r.get("filed")) >= str(got[k].get("filed")):
                got[k] = r
        if got:
            out.append(list(got.values()))
    return sorted(out, key=lambda rows: max(r["end"] for r in rows), reverse=True)


def _near(a: date, b: date, days: int) -> bool:
    return abs((a - b).days) <= days


def _fy(r: dict[str, Any]) -> bool:
    return 350 <= (_day(r["end"]) - _day(r["start"])).days <= 380


def _ttm(rows: list[dict[str, Any]], upto: str | None = None) -> tuple[float, str, str] | None:
    """(value, period end, filed) of the trailing twelve months (ending on or before `upto` when given), or None when the year-ago pieces are not all there."""
    rows = [r for r in rows if upto is None or r["end"] <= upto]
    if not rows:
        return None
    last = max(rows, key=lambda r: (r["end"], (_day(r["end"]) - _day(r["start"])).days))
    if _fy(last):
        return last["val"], last["end"], str(last.get("filed"))
    s, e = _day(last["start"]), _day(last["end"])
    span = (e - s).days
    fy = next((r for r in rows if _fy(r) and _near(_day(r["end"]), s - timedelta(days=1), 7)), None)
    prior = next((r for r in rows if _near(_day(r["start"]), s - timedelta(days=365), 10) and _near(_day(r["end"]), e - timedelta(days=365), 10)
                  and abs((_day(r["end"]) - _day(r["start"])).days - span) <= 12), None)
    return (fy["val"] + last["val"] - prior["val"], last["end"], str(last.get("filed"))) if fy and prior else None


def _at(facts: dict[str, Any], key: str, day: str) -> float | None:
    return next((r["val"] for rows in _cands(facts, key, False) for r in rows if r["end"] == day), None)


def _ttm_of(facts: dict[str, Any], key: str, day: str, upto: str | None = None) -> tuple[float, str, str] | None:
    """The first tag whose TTM can be built AND ends near the balance date `day`: an older tag that stopped years ago never feeds a current figure."""
    return next((t for rows in _cands(facts, key, True) if (t := _ttm(rows, upto)) is not None and abs((_day(t[1]) - _day(day)).days) <= TTM_ALIGN_DAYS), None)


def _fy_pair(rows: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, Any]] | None:
    fys = sorted((r for r in rows if _fy(r)), key=lambda r: r["end"])
    if not fys:
        return None
    new = fys[-1]
    old = next((r for r in fys if _near(_day(r["end"]), _day(new["end"]) - timedelta(days=730), 25)), None)
    return (new, old) if old else None


def _r2_reason(px: dict[str, Any]) -> str:
    """Why T05 left cagr_2y empty: its own named reason (a distribution inside the window), a two-year loss of 100 % or more, else a history under two years."""
    named = (px.get("return_reasons") or {}).get("cagr_2y")
    if isinstance(named, str) and re.fullmatch(r"[A-Z][A-Z0-9_]{2,39}", named):
        return named
    ret = px.get("ret_2y")
    return "TWO_YEAR_RETURN_BELOW_MINUS_100" if isinstance(ret, (int, float)) and ret <= -1.0 else "PRICE_HISTORY_UNDER_2Y"


def _same(*ends: str) -> bool:
    days = [_day(e) for e in ends]
    return (max(days) - min(days)).days <= TTM_SAME_PERIOD_DAYS


def _all(reason: str, r2: Any) -> dict[str, Any]:
    return {k: r2 if k == "r2" else reason for k in KEYS}


def since_first_close(px: dict[str, Any] | None) -> list[Any] | None:
    """v3.5.7 N1: the price move since the first sealed weekly close, for a quoted name whose history is under two years: [value %, last close day, first close day].
    One year or more = annualised (value = (last/first)^(1/years) - 1); under a year = the total return since then. The Worker words it from the two days. None without two usable closes."""
    try:
        (d0, c0), (d1, c1) = px["closes_w"][0], px["closes_w"][-1]
        days = (_day(d1) - _day(d0)).days
        if days < 7 or c0 <= 0 or c1 <= 0:
            return None
        return [round(((c1 / c0) ** (365.25 / days) - 1 if days >= 365 else c1 / c0 - 1) * 100, 1), d1, d0]
    except (TypeError, KeyError, ValueError, IndexError):
        return None


def compute(facts: dict[str, Any] | None, price_row: dict[str, Any] | None, today: date, prepay: dict[str, Any] | None = None) -> dict[str, Any]:
    """_compute plus v3.5.7 `r2s` (since_first_close) when the 2Y figure is empty only because the price history is under two years."""
    out = _compute(facts, price_row, today, prepay)
    since = since_first_close(price_row) if out.get("r2") == "PRICE_HISTORY_UNDER_2Y" and isinstance(price_row, dict) else None
    return {**out, **({"r2s": since} if since else {})}


def _compute(facts: dict[str, Any] | None, price_row: dict[str, Any] | None, today: date, prepay: dict[str, Any] | None = None) -> dict[str, Any]:
    """{key: [value, period_end, filed] | REASON} for every key of KEYS; `prepay` is ladder_inputs.prepayments() of the same facts."""
    out: dict[str, Any] = {}
    px = price_row if isinstance(price_row, dict) else None
    cagr = None if px is None else px.get("cagr_2y")
    out["r2"] = ("NO_PRICE_ROW" if px is None else "NO_QUOTE" if px.get("price_state") != "QUOTED" else _r2_reason(px) if not isinstance(cagr, (int, float))
                 else [round(cagr * 100, 1), str(px.get("asof")), str(px.get("asof"))])
    if not facts:
        return _all("NO_FACTS_FILE", out["r2"])   # no companyfacts file for this name in the local cache (a non-SEC listing, or the cache is absent)
    if not (facts.get("facts") or {}).get("us-gaap"):
        return _all("NO_US_GAAP_FACTS", out["r2"])   # an IFRS filer (20-F / 40-F): the metrics are US-GAAP only
    assets = next(iter(_cands(facts, "assets", False)), None)
    if not assets:
        return _all("NO_BALANCE_SHEET", out["r2"])
    top = max(assets, key=lambda r: r["end"])
    day, filed = top["end"], str(top.get("filed"))
    if (today - _day(day)).days > STALE_DAYS:
        return _all("FACTS_STALE", out["r2"])
    ttm = {k: _ttm_of(facts, k, day) for k in ("rev", "oi", "gp", "cor", "pre", "tax", "ni", "da", "cfo", "capex")}
    val = lambda k: None if ttm[k] is None else ttm[k][0]  # noqa: E731
    eq, cash = _at(facts, "eq", day), _at(facts, "cash", day) or 0.0
    lt = _at(facts, "debt_lt", day)
    debt = (_at(facts, "debt_cur", day) or 0.0) + lt if lt is not None else (_at(facts, "debt_tot", day) or 0.0)   # the total-debt tag already holds its current part
    ref = lambda v, d=day, f=filed: [v, d, f]  # noqa: E731

    oi, rev = val("oi"), val("rev")
    mismatch = "TTM_PERIOD_MISMATCH"   # R31 G3: every TTM combined in one metric ends on the same period (within a week), else a named reason
    if oi is None:
        out["roic"] = out["nde"] = "NO_OPERATING_INCOME_TTM"
    else:
        pre, tax = val("pre"), val("tax")
        rate_ok = pre and pre > 0 and tax is not None and _same(ttm["oi"][1], ttm["pre"][1], ttm["tax"][1])
        rate = min(max(tax / pre, 0.0), TAX_CAP) if rate_ok else TAX_DEFAULT
        ic = None if eq is None else debt + eq - cash
        out["roic"] = "NO_EQUITY" if ic is None else mismatch if not _same(ttm["oi"][1], day) else "INVESTED_CAPITAL_NONPOSITIVE" if ic <= 0 else ref(round(oi * (1 - rate) / ic * 100, 1))
        ebitda = None if val("da") is None else oi + val("da")
        out["nde"] = "NO_DA_TTM" if ebitda is None else mismatch if not _same(ttm["oi"][1], ttm["da"][1], day) else "EBITDA_NONPOSITIVE" if ebitda <= 0 else ref(round((debt - cash) / ebitda, 2))
    out["roe"] = ("NO_NET_INCOME_TTM" if val("ni") is None else "NO_EQUITY" if eq is None else mismatch if not _same(ttm["ni"][1], day)
                  else "EQUITY_NONPOSITIVE" if eq <= 0 else ref(round(val("ni") / eq * 100, 1)))
    liab = _at(facts, "liab", day)
    equity_all = _at(facts, "eq_nci", day)   # R30 F6: the fallback must not count the noncontrolling interest as a liability
    liab = liab if liab is not None else (None if eq is None else top["val"] - (equity_all if equity_all is not None else eq))
    out["dr"] = "NO_LIABILITIES" if liab is None else "ASSETS_NONPOSITIVE" if top["val"] <= 0 else ref(round(liab / top["val"] * 100, 1))
    if val("cfo") is None:
        out["fcf"] = out["fm"] = "NO_CFO_TTM"
    elif val("capex") is None:
        out["fcf"] = out["fm"] = "NO_CAPEX_TAG"   # missing CapEx is never read as zero: the FCF would be overstated
    elif not _same(ttm["cfo"][1], ttm["capex"][1]):
        out["fcf"] = out["fm"] = mismatch
    else:
        f = val("cfo") - val("capex")
        out["fcf"] = ref(round(f), ttm["cfo"][1], ttm["cfo"][2])
        out["fm"] = "NO_REVENUE_TTM" if not rev or rev <= 0 else mismatch if not _same(ttm["cfo"][1], ttm["rev"][1]) else ref(round(f / rev * 100, 1), ttm["cfo"][1], ttm["cfo"][2])
    pairs = [p for rows in _cands(facts, "rev", True) if (p := _fy_pair(rows)) is not None]
    pair = next((p for p in pairs if (today - _day(p[0]["end"])).days <= STALE_DAYS), None)
    out["rc"] = ("REVENUE_FY_STALE" if pairs else "REVENUE_HISTORY_UNDER_2Y") if pair is None else "REVENUE_NONPOSITIVE" if pair[0]["val"] <= 0 or pair[1]["val"] <= 0 \
        else [round(((pair[0]["val"] / pair[1]["val"]) ** 0.5 - 1) * 100, 1), pair[0]["end"], str(pair[0].get("filed"))]
    # v3.5.6 K1: the revenue TTM ending at the deposit date (a fiscal-quarter offset to the balance date). v3.5.7 N5: a deposit tag the filer stopped reporting is still divided by the TTM ending at ITS date
    # (the cell's period end is that date, the Worker adds 「截至 YYYY-MM，其後未申報」); only a deposit with no revenue TTM near its date keeps the TTM_PERIOD_MISMATCH code (the Worker words it without 「期間不同」)
    rev_pc = None if not prepay else _ttm_of(facts, "rev", prepay["as_of"], prepay["as_of"])
    out["pc"] = ("NO_PREPAYMENTS" if not prepay else "NO_REVENUE_TTM" if not rev or rev <= 0 else mismatch if rev_pc is None or not _same(prepay["as_of"], rev_pc[1])
                 else "NO_REVENUE_TTM" if rev_pc[0] <= 0 else [round(prepay["amount"] / rev_pc[0] * 100, 1), prepay["as_of"], rev_pc[2]])
    gp_k = "gp" if val("gp") is not None else "cor"   # v3.5.4: no GrossProfit tag -> revenue minus cost of revenue (same TTM and same-period rules)
    gross = val("gp") if gp_k == "gp" else None if val("cor") is None else (rev or 0) - val("cor")
    out["gm"] = ("NO_GROSS_PROFIT_TTM" if gross is None else "NO_REVENUE_TTM" if not rev or rev <= 0 else mismatch if not _same(ttm[gp_k][1], ttm["rev"][1])
                 else "GM_OUT_OF_RANGE" if abs(gross / rev * 100) > 1000 else ref(round(gross / rev * 100, 1), ttm[gp_k][1], ttm[gp_k][2]))   # a tiny-revenue filer: the Worker shows up to +-1000 %
    return {k: out[k] for k in KEYS}


def build(universe: list[str], index: dict[str, tuple[str, Any]], prices: dict[str, Any] | None, today: date, load=None, fund: dict[str, Any] | None = None) -> dict[str, dict[str, Any]]:
    """{TICKER: compute(...)} for every symbol; `index` is ladder_inputs.facts_index (ticker -> (cik, companyfacts path)). One unreadable file loses only its own row."""
    import json

    from ladder_inputs import prepayments
    out: dict[str, dict[str, Any]] = {}
    for sym in universe:
        sym = sym.upper()
        facts = None
        try:
            _cik, path = index.get(sym, (None, None))
            facts = (load or (lambda p: json.loads(p.read_text(encoding="utf-8"))))(path) if path and path.is_file() else None
        except (OSError, ValueError):
            facts = None
        try:
            out[sym] = compute(facts, ((prices or {}).get("symbols") or {}).get(sym), today, prepayments(facts, "USD") if facts else None)
        except Exception:   # a defect in one name never withholds the others
            out[sym] = {k: "METRIC_ERROR" for k in KEYS}
        if fund is not None and fund.get(sym) and out[sym].get("roic") in ("NO_FACTS_FILE", "NO_US_GAAP_FACTS"):   # v3.5.7: a non-SEC name reads the S25 Yahoo fundamentals cache (yoy and nim ride as extra keys)
            import nonsec_fundamentals as nsf
            got = nsf.metrics(fund.get(sym), today)
            # fix round 3: the Yahoo figures live under their own additive keys (x + the metric); the MX_KEYS cells keep their SEC reason codes, so the flag-OFF card and every deployed Worker are unchanged
            plain = lambda v: v[0] if isinstance(v, list) else v  # noqa: E731  size: values only (the period ends live in yb and tb)
            # xs = [roic, nde, fcf, fm, gm, yoy, nim] of a name the cache covers (its presence marks a non-SEC card; the prepayment fact is constant text in the Worker)
            out[sym] = {**out[sym], "xs": [plain(got[k]) for k in ("roic", "nde", "fcf", "fm", "gm", "yoy", "nim")], **{k: got[k] for k in ("yb", "tb") if k in got}}
    return out
