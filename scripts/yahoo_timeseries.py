"""v3.5.7 C3: fundamentals of the non-SEC pool names from Yahoo fundamentals-timeseries (no key, no crumb).

Pure parser; fetch, rate limit, cache and cadence live in v345_collect.collect_nonsec_fundamentals.
Cache shape (collector `nonsec_fundamentals`, V345_OFFSLOT_CACHE_V1): payload.symbols {SYM: {yahooKey: [{asOfDate, currencyCode, reportedValue:{raw}}]}}
with Yahoo's own keys (TYPES below), oldest first, local currency, padding rows dropped.
"""
from __future__ import annotations

import json
import urllib.parse
from datetime import date
from typing import Any

BASES_Q = ("TotalRevenue", "GrossProfit", "NetIncome", "OperatingIncome", "FreeCashFlow", "OperatingCashFlow", "CapitalExpenditure",
           "EBITDA", "TotalDebt", "CashAndCashEquivalents", "StockholdersEquity", "AccountsReceivable", "OrdinarySharesNumber",
           "Inventory", "CurrentDeferredRevenue", "TotalAssets")   # v3.5.8 U3; OrdinarySharesNumber gives the market cap of a name with no SEC share count (Neon R1 F4): AccountsReceivable gives the DSO; Inventory & CurrentDeferredRevenue feed Serenity global falsifiers
BASES_A = ("TotalRevenue", "GrossProfit", "NetIncome", "OperatingIncome", "FreeCashFlow", "EBITDA", "TotalDebt", "CashAndCashEquivalents",
           "StockholdersEquity", "AccountsReceivable", "OrdinarySharesNumber", "Inventory", "CurrentDeferredRevenue", "TotalAssets")
TYPES = tuple("quarterly" + b for b in BASES_Q) + tuple("annual" + b for b in BASES_A)
URL = ("https://query1.finance.yahoo.com/ws/fundamentals-timeseries/v1/finance/timeseries/{symbol}"
       "?symbol={symbol}&type={types}&period1={p1}&period2={p2}&merge=false&padTimeSeries=true")
NON_SEC_SUFFIXES = (".ST", ".KS", ".KQ", ".T", ".DE", ".PA", ".AS", ".BR", ".MI", ".TO", ".TW", ".TWO", ".L", ".HK", ".LS", ".IR", ".AX", ".SW", ".NS", ".SI", ".HE", ".CO", ".OL", ".IC")   # 24 non-SEC global listings matching global_universe (+ US = 25)


def url_for(symbol: str, p1: int, p2: int) -> str:
    return URL.format(symbol=urllib.parse.quote(symbol, safe=""), types=",".join(TYPES), p1=p1, p2=p2)


def parse(raw: bytes) -> dict[str, list[dict[str, Any]]]:
    """{yahooKey: [{asOfDate, currencyCode, reportedValue:{raw}}]}; raises ValueError without any positive TotalRevenue row (quarterly or annual)."""
    out: dict[str, list[dict[str, Any]]] = {}
    for res in json.loads(raw.decode("utf-8"))["timeseries"]["result"] or []:
        for key in TYPES:
            rows = [{"asOfDate": i["asOfDate"], "currencyCode": i.get("currencyCode"), "reportedValue": {"raw": float(i["reportedValue"]["raw"])}}
                    for i in res.get(key) or []
                    if i and isinstance(((i.get("reportedValue") or {}).get("raw")), (int, float)) and not isinstance(i["reportedValue"]["raw"], bool)]
            if rows:
                out[key] = sorted(rows, key=lambda r: r["asOfDate"])
    if not any(r["reportedValue"]["raw"] > 0 for k in ("quarterlyTotalRevenue", "annualTotalRevenue") for r in out.get(k, [])):
        raise ValueError("NO_REVENUE_ROWS")
    return out


def merge_series(
    old: dict[str, list[dict[str, Any]]] | None,
    new: dict[str, list[dict[str, Any]]],
    *,
    max_quarters: int = 20,
    max_annuals: int = 8,
) -> dict[str, list[dict[str, Any]]]:
    """Accumulate historical Yahoo timeseries rows by asOfDate (newest fetch wins on same date) so rolling 4-quarter windows build 8+ quarter YoY history."""
    merged: dict[str, list[dict[str, Any]]] = {}
    keys = sorted(set((old or {}).keys()) | set(new.keys()))
    for key in keys:
        by_day: dict[str, dict[str, Any]] = {}
        for group in ((old or {}).get(key) or (), new.get(key) or ()):
            for row in group:
                if not isinstance(row, dict) or not row.get("asOfDate"):
                    continue
                by_day[str(row["asOfDate"])] = row
        if not by_day:
            continue
        cap = max_quarters if key.startswith("quarterly") else max_annuals
        merged[key] = [by_day[d] for d in sorted(by_day)[-cap:]]
    return merged


def _months(a: str, b: str) -> int:
    x, y = date.fromisoformat(a), date.fromisoformat(b)
    return (y.year - x.year) * 12 + y.month - x.month


def revenue_view(series: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    """{currency, quarters, ttm, ttm_basis, annual, yoy, gross_margin} from a cached symbol row (what ladder_inputs reads).
    ttm = sum of 4 consecutive quarters (basis "QUARTERS"); when Yahoo skips a quarter it falls back to the latest annual value
    (basis "ANNUAL", ttm_end = that fiscal year end). annual = {end, revenue, prior} of the two latest fiscal years."""
    rev = [r for r in series.get("quarterlyTotalRevenue", []) if r["reportedValue"]["raw"] > 0]
    ann = [r for r in series.get("annualTotalRevenue", []) if r["reportedValue"]["raw"] > 0]
    quarters = [{"end": r["asOfDate"], "revenue": r["reportedValue"]["raw"]} for r in rev]
    last4 = quarters[-4:]
    consecutive = len(last4) == 4 and all(_months(a["end"], b["end"]) == 3 for a, b in zip(last4, last4[1:]))
    prior = next((q for q in quarters if _months(q["end"], quarters[-1]["end"]) == 12), None) if quarters else None  # Yahoo skips quarters: exact year-ago only
    gp = next((r["reportedValue"]["raw"] for r in series.get("quarterlyGrossProfit", []) if quarters and r["asOfDate"] == quarters[-1]["end"]), None)
    annual = ({"end": ann[-1]["asOfDate"], "revenue": ann[-1]["reportedValue"]["raw"],
               "prior": ann[-2]["reportedValue"]["raw"] if len(ann) > 1 and _months(ann[-2]["asOfDate"], ann[-1]["asOfDate"]) == 12 else None} if ann else None)
    ttm, basis, ttm_end = (sum(q["revenue"] for q in last4), "QUARTERS", last4[-1]["end"]) if consecutive else         ((annual["revenue"], "ANNUAL", annual["end"]) if annual else (None, None, None))
    return {"currency": (rev or ann)[-1]["currencyCode"], "quarters": quarters, "annual": annual,
            "ttm": ttm, "ttm_basis": basis, "ttm_end": ttm_end,
            "yoy": round(quarters[-1]["revenue"] / prior["revenue"] - 1.0, 6) if prior else None,
            "gross_margin": round(gp / quarters[-1]["revenue"], 6) if gp is not None else None}
