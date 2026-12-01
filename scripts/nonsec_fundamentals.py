"""v3.5.7 (fix round 1): fundamentals of the non-SEC names from the stamped cache `nonsec_fundamentals` (S25 collector, Yahoo fundamentals-timeseries). Read only, no network.

Cache payload: {"symbols": {SYMBOL: {key: [{"asOfDate": "YYYY-MM-DD", "currencyCode": "SEK", "reportedValue": {"raw": number}}, ...]}}} with the keys Yahoo names them
(quarterlyTotalRevenue, quarterlyGrossProfit, quarterlyNetIncome, quarterlyOperatingIncome, quarterlyFreeCashFlow, annualTotalDebt, annualCashAndCashEquivalents, annualStockholdersEquity, annualEBITDA).
Output cells have the shape of v351_metrics ([value, period end, source day]); a metric without a Yahoo item is the named reason YAHOO_NO_ITEM, a name absent from the cache NONSEC_CACHE_MISSING,
a prepayment metric NON_SEC_NO_PREPAYMENT (a non-SEC filer has no such tag). ROIC is an approximation (operating income x (1 - 21 %) over debt + equity - cash).
shortcut: no tax or fiscal-calendar adjustment; upgrade when S25 carries the filer's own tax line.
"""
from __future__ import annotations

import math
from datetime import date, datetime
from typing import Any

NAME = "nonsec_fundamentals"
TAX = 0.21


def _rows(series: Any, key: str) -> list[tuple[str, float]]:
    out = {}
    for r in (series or {}).get(key) or []:
        try:
            v = r["reportedValue"]["raw"]
            if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v):
                out[date.fromisoformat(str(r["asOfDate"])).isoformat()] = float(v)
        except (KeyError, TypeError, ValueError):
            continue
    return sorted(out.items())


def currency(series: Any) -> str | None:
    for rows in (series or {}).values():
        for r in rows or []:
            if isinstance(r, dict) and isinstance(r.get("currencyCode"), str) and len(r["currencyCode"]) == 3:
                return r["currencyCode"].upper()
    return None


def quarters(series: Any) -> list[dict[str, Any]]:
    """[{end, revenue}] oldest first, positive revenue only, in the shape ladder_inputs uses."""
    return [{"end": e, "revenue": v} for e, v in _rows(series, "quarterlyTotalRevenue") if v > 0]


def _ttm(series: Any, key: str) -> tuple[float, str] | None:
    rev = _rows(series, "quarterlyTotalRevenue")
    rows = dict(_rows(series, key))
    ends = [e for e, _ in rev][-4:]
    gaps = [(date.fromisoformat(y) - date.fromisoformat(x)).days for x, y in zip(ends, ends[1:])]
    if len(ends) < 4 or any(e not in rows for e in ends) or not all(75 <= g <= 110 for g in gaps):   # four consecutive quarters, else the caller falls back to the annual value
        return None
    return sum(rows[e] for e in ends), ends[-1]


def annual(series: Any, need_prior: bool = True) -> dict[str, Any] | None:
    """{end, revenue, prior} of the latest two annual revenues about a year apart (the shape ladder_inputs uses for annual-only names), or None; without need_prior one year is enough ({end, revenue})."""
    rows = [(e, v) for e, v in _rows(series, "annualTotalRevenue") if v > 0]
    if len(rows) == 1 and not need_prior:
        return {"end": rows[0][0], "revenue": rows[0][1]}
    if len(rows) < 2 or not 330 <= (date.fromisoformat(rows[-1][0]) - date.fromisoformat(rows[-2][0])).days <= 400:
        return None
    return {"end": rows[-1][0], "revenue": rows[-1][1], "prior": rows[-2][1]}


def _annual(series: Any, key: str) -> tuple[float, str] | None:
    rows = _rows(series, key)
    return (rows[-1][1], rows[-1][0]) if rows else None


def metrics(series: Any, today: date) -> dict[str, Any]:
    """{yoy, nim, gm, roic, fcf, fm, nde, pc}: [value, period end, period end] or a reason; {} values never blank."""
    if not series:
        return {k: "NONSEC_CACHE_MISSING" for k in ("yoy", "nim", "gm", "roic", "fcf", "fm", "nde")} | {"pc": "NON_SEC_NO_PREPAYMENT"}
    no = "YAHOO_NO_ITEM"
    ref = lambda v, end: [v, end, end]  # noqa: E731
    rev = _ttm(series, "quarterlyTotalRevenue")
    out: dict[str, Any] = {"pc": "NON_SEC_NO_PREPAYMENT"}
    q = _rows(series, "quarterlyTotalRevenue")
    out["yoy"] = ref(round((q[-1][1] / q[-5][1] - 1) * 100, 1), q[-1][0]) if len(q) >= 5 and q[-5][1] > 0 and 330 <= (date.fromisoformat(q[-1][0]) - date.fromisoformat(q[-5][0])).days <= 400 else no
    ann = annual(series)
    if out["yoy"] == no and ann:   # fix round 2: only four quarters from Yahoo (no year-ago quarter): the latest annual against the prior annual, flagged yb
        out["yoy"], out["yb"] = ref(round((ann["revenue"] / ann["prior"] - 1) * 100, 1), ann["end"]), ref(1, ann["end"])
    if out["yoy"] == no and _rows(series, "annualTotalRevenue"):
        out["yoy"] = "YAHOO_ONE_YEAR_ONLY"   # Yahoo gave four quarters and a single fiscal year: no year-ago figure exists to compare
    quarters_ok = rev is not None
    def ttm(key: str) -> tuple[float, str] | None:
        return _ttm(series, "quarterly" + key) if quarters_ok else _annual(series, "annual" + key)   # ttm_basis QUARTERS, else the latest annual value (ANNUAL)
    if not quarters_ok:
        rev = _annual(series, "annualTotalRevenue")
        if rev:
            out["tb"] = ref(1, rev[1])   # the TTM figures are the annual values of that fiscal year
    ni, gp, fcf, oi = ttm("NetIncome"), ttm("GrossProfit"), ttm("FreeCashFlow"), ttm("OperatingIncome")
    out["nim"] = ref(round(ni[0] / rev[0] * 100, 1), ni[1]) if rev and ni and rev[0] > 0 else no
    out["gm"] = ref(round(gp[0] / rev[0] * 100, 1), gp[1]) if rev and gp and rev[0] > 0 else no
    out["fcf"] = ref(round(fcf[0]), fcf[1]) if fcf else no
    out["fm"] = ref(round(fcf[0] / rev[0] * 100, 1), fcf[1]) if rev and fcf and rev[0] > 0 else no
    debt, cash, eq, ebitda = _annual(series, "annualTotalDebt"), _annual(series, "annualCashAndCashEquivalents"), _annual(series, "annualStockholdersEquity"), _annual(series, "annualEBITDA")
    out["nde"] = ref(round((debt[0] - cash[0]) / ebitda[0], 2), debt[1]) if debt and cash and ebitda and ebitda[0] > 0 else no
    # fix round 3: invested capital from the balance sheet of the SAME period as the operating-income TTM (quarterly balance at that date; the annual one only when the TTM is annual too)
    def bal(qk: str, ak: str) -> float | None:
        at = oi[1] if oi else None
        got = dict(_rows(series, qk)).get(at)
        if got is not None:
            return got
        a = _annual(series, ak)
        return a[0] if a and a[1] == at else None
    d_, c_, e_ = bal("quarterlyTotalDebt", "annualTotalDebt"), bal("quarterlyCashAndCashEquivalents", "annualCashAndCashEquivalents"), bal("quarterlyStockholdersEquity", "annualStockholdersEquity")
    ic = None if None in (d_, c_, e_) else d_ + e_ - c_
    out["roic"] = ref(round(oi[0] * (1 - TAX) / ic * 100, 1), oi[1]) if oi and ic is not None and ic > 0 else no
    return out
