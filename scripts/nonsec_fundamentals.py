from __future__ import annotations
import math
from datetime import date
from typing import Any
NAME, TAX = "nonsec_fundamentals", 0.21
def _rows(series: Any, key: str) -> list[tuple[str, float]]:
    out = {}
    for r in (series or {}).get(key) or []:
        try:
            v = r["reportedValue"]["raw"]
            if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v): out[date.fromisoformat(str(r["asOfDate"])).isoformat()] = float(v)
        except (KeyError, TypeError, ValueError): continue
    return sorted(out.items())
def currency(series: Any) -> str | None:
    for rows in (series or {}).values():
        for r in rows or []:
            if isinstance(r, dict) and isinstance(r.get("currencyCode"), str) and len(r["currencyCode"]) == 3: return r["currencyCode"].upper()
    return None
quarters = lambda series: [{"end": e, "revenue": v} for e, v in _rows(series, "quarterlyTotalRevenue") if v > 0]
def _ttm(series: Any, key: str) -> tuple[float, str] | None: rev, rows = _rows(series, "quarterlyTotalRevenue"), dict(_rows(series, key)); ends = [e for e, _ in rev][-4:]; gaps = [(date.fromisoformat(y) - date.fromisoformat(x)).days for x, y in zip(ends, ends[1:])]; return (sum(rows[e] for e in ends), ends[-1]) if len(ends) == 4 and all(e in rows for e in ends) and all(75 <= g <= 110 for g in gaps) else None
def annual(series: Any, need_prior: bool = True) -> dict[str, Any] | None: rows = [(e, v) for e, v in _rows(series, "annualTotalRevenue") if v > 0]; return {'end': rows[0][0], 'revenue': rows[0][1]} if len(rows) == 1 and (not need_prior) else {'end': rows[-1][0], 'revenue': rows[-1][1], 'prior': rows[-2][1]} if len(rows) >= 2 and 330 <= (date.fromisoformat(rows[-1][0]) - date.fromisoformat(rows[-2][0])).days <= 400 else None
_annual = lambda series, key: (rows[-1][1], rows[-1][0]) if (rows := _rows(series, key)) else None
def metrics(series: Any, today: date) -> dict[str, Any]:
    if not series: return {k: "NONSEC_CACHE_MISSING" for k in ("yoy", "nim", "gm", "roic", "fcf", "fm", "nde")} | {"pc": "NON_SEC"}
    no, ref, rev, out, q = "YAHOO_NO_ITEM", (lambda v, end: [v, end, end]), _ttm(series, "quarterlyTotalRevenue"), {"pc": "NON_SEC"}, _rows(series, "quarterlyTotalRevenue"); out["yoy"] = ref(round((q[-1][1] / q[-5][1] - 1) * 100, 1), q[-1][0]) if len(q) >= 5 and q[-5][1] > 0 and 330 <= (date.fromisoformat(q[-1][0]) - date.fromisoformat(q[-5][0])).days <= 400 else no
    if out["yoy"] == no and (ann := annual(series)): out["yoy"], out["yb"] = ref(round((ann["revenue"] / ann["prior"] - 1) * 100, 1), ann["end"]), ref(1, ann["end"])
    if out["yoy"] == no and _rows(series, "annualTotalRevenue"): out["yoy"] = "YAHOO_ONE_YEAR_ONLY"
    quarters_ok = rev is not None; ttm = lambda key: _ttm(series, "quarterly" + key) if quarters_ok else _annual(series, "annual" + key)
    if not quarters_ok:
        rev = _annual(series, "annualTotalRevenue")
        if rev: out["tb"] = ref(1, rev[1])
    ni, gp, fcf, oi = ttm("NetIncome"), ttm("GrossProfit"), ttm("FreeCashFlow"), ttm("OperatingIncome"); out["nim"] = ref(round(ni[0] / rev[0] * 100, 1), ni[1]) if rev and ni and rev[0] > 0 else no; out["gm"] = ref(round(gp[0] / rev[0] * 100, 1), gp[1]) if rev and gp and rev[0] > 0 else no; out["fcf"], out["fm"] = (ref(round(fcf[0]), fcf[1]) if fcf else no), (ref(round(fcf[0] / rev[0] * 100, 1), fcf[1]) if rev and fcf and rev[0] > 0 else no); debt, cash, eq, ebitda = _annual(series, "annualTotalDebt"), _annual(series, "annualCashAndCashEquivalents"), _annual(series, "annualStockholdersEquity"), _annual(series, "annualEBITDA"); out["nde"] = ref(round((debt[0] - cash[0]) / ebitda[0], 2), debt[1]) if debt and cash and ebitda and ebitda[0] > 0 else no; at = oi[1] if oi else None
    def bal(qk: str, ak: str) -> float | None:
        if (got := dict(_rows(series, qk)).get(at)) is not None: return got
        return a[0] if (a := _annual(series, ak)) and a[1] == at else None
    d_, c_, e_ = bal("quarterlyTotalDebt", "annualTotalDebt"), bal("quarterlyCashAndCashEquivalents", "annualCashAndCashEquivalents"), bal("quarterlyStockholdersEquity", "annualStockholdersEquity"); ic = None if None in (d_, c_, e_) else d_ + e_ - c_; out["roic"] = ref(round(oi[0] * (1 - TAX) / ic * 100, 1), oi[1]) if oi and ic is not None and ic > 0 else no; return out
