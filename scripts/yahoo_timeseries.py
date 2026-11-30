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
           "EBITDA", "TotalDebt", "CashAndCashEquivalents", "StockholdersEquity")
BASES_A = ("TotalRevenue", "NetIncome", "OperatingIncome", "FreeCashFlow", "EBITDA", "TotalDebt", "CashAndCashEquivalents", "StockholdersEquity")
TYPES = tuple("quarterly" + b for b in BASES_Q) + tuple("annual" + b for b in BASES_A)
URL = ("https://query1.finance.yahoo.com/ws/fundamentals-timeseries/v1/finance/timeseries/{symbol}"
       "?symbol={symbol}&type={types}&period1={p1}&period2={p2}&merge=false&padTimeSeries=true")
NON_SEC_SUFFIXES = (".ST", ".KS", ".KQ", ".T", ".DE", ".PA", ".TO")  # shortcut: suffix rule, not the SEC facts index; upgrade when a non-SEC name has no such suffix


def url_for(symbol: str, p1: int, p2: int) -> str:
    return URL.format(symbol=urllib.parse.quote(symbol, safe=""), types=",".join(TYPES), p1=p1, p2=p2)


def parse(raw: bytes) -> dict[str, list[dict[str, Any]]]:
    """{yahooKey: [{asOfDate, currencyCode, reportedValue:{raw}}]}; raises ValueError without any quarterlyTotalRevenue row."""
    out: dict[str, list[dict[str, Any]]] = {}
    for res in json.loads(raw.decode("utf-8"))["timeseries"]["result"] or []:
        for key in TYPES:
            rows = [{"asOfDate": i["asOfDate"], "currencyCode": i.get("currencyCode"), "reportedValue": {"raw": float(i["reportedValue"]["raw"])}}
                    for i in res.get(key) or []
                    if i and isinstance(((i.get("reportedValue") or {}).get("raw")), (int, float)) and not isinstance(i["reportedValue"]["raw"], bool)]
            if rows:
                out[key] = sorted(rows, key=lambda r: r["asOfDate"])
    if not any(r["reportedValue"]["raw"] > 0 for r in out.get("quarterlyTotalRevenue", [])):
        raise ValueError("NO_REVENUE_ROWS")
    return out


def _months(a: str, b: str) -> int:
    x, y = date.fromisoformat(a), date.fromisoformat(b)
    return (y.year - x.year) * 12 + y.month - x.month


def revenue_view(series: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    """{currency, quarters:[{end,revenue}], ttm, yoy, gross_margin} from a cached symbol row (what ladder_inputs reads)."""
    rev = [r for r in series.get("quarterlyTotalRevenue", []) if r["reportedValue"]["raw"] > 0]
    quarters = [{"end": r["asOfDate"], "revenue": r["reportedValue"]["raw"]} for r in rev]
    last4 = quarters[-4:]
    consecutive = len(last4) == 4 and all(_months(a["end"], b["end"]) == 3 for a, b in zip(last4, last4[1:]))
    prior = next((q for q in quarters if _months(q["end"], quarters[-1]["end"]) == 12), None)  # Yahoo skips quarters: exact year-ago only
    gp = next((r["reportedValue"]["raw"] for r in series.get("quarterlyGrossProfit", []) if r["asOfDate"] == quarters[-1]["end"]), None)
    return {"currency": rev[-1]["currencyCode"], "quarters": quarters,
            "ttm": sum(q["revenue"] for q in last4) if consecutive else None,
            "yoy": round(quarters[-1]["revenue"] / prior["revenue"] - 1.0, 6) if prior else None,
            "gross_margin": round(gp / quarters[-1]["revenue"], 6) if gp is not None else None}
