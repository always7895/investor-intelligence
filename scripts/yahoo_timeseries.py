from __future__ import annotations
import json, urllib.parse
from datetime import date
from typing import Any
BASES_Q = ("TotalRevenue", "GrossProfit", "NetIncome", "OperatingIncome", "FreeCashFlow", "OperatingCashFlow", "CapitalExpenditure", "EBITDA", "TotalDebt", "CashAndCashEquivalents", "StockholdersEquity", "AccountsReceivable", "OrdinarySharesNumber", "Inventory", "CurrentDeferredRevenue", "TotalAssets"); BASES_A = ("TotalRevenue", "GrossProfit", "NetIncome", "OperatingIncome", "FreeCashFlow", "EBITDA", "TotalDebt", "CashAndCashEquivalents", "StockholdersEquity", "AccountsReceivable", "OrdinarySharesNumber", "Inventory", "CurrentDeferredRevenue", "TotalAssets"); TYPES = tuple("quarterly" + b for b in BASES_Q) + tuple("annual" + b for b in BASES_A); URL = "https://query1.finance.yahoo.com/ws/fundamentals-timeseries/v1/finance/timeseries/{symbol}?symbol={symbol}&type={types}&period1={p1}&period2={p2}&merge=false&padTimeSeries=true"; NON_SEC_SUFFIXES = (".ST", ".KS", ".KQ", ".T", ".DE", ".PA", ".AS", ".BR", ".MI", ".TO", ".V", ".TW", ".TWO", ".L", ".HK", ".LS", ".IR", ".AX", ".SW", ".NS", ".SI", ".HE", ".CO", ".OL", ".IC"); url_for = lambda symbol, p1, p2: URL.format(symbol=urllib.parse.quote(symbol, safe=""), types=",".join(TYPES), p1=p1, p2=p2); url_windows_for = lambda symbol, now_ts: (url_for(symbol, now_ts - 8 * 365 * 86400, now_ts - int(3.5 * 365 * 86400)), url_for(symbol, now_ts - 4 * 365 * 86400, now_ts))
def fetch_multi_window(symbol: str, now_ts: int, fetch_fn: Any, limiter: Any = None) -> dict[str, list[dict[str, Any]]]:
    merged: dict[str, list[dict[str, Any]]] = {}; last_err: Exception | None = None
    for url in url_windows_for(symbol, now_ts):
        if limiter is not None: limiter.acquire()
        try: merged = merge_series(merged, parse(fetch_fn(url)))
        except Exception as err: last_err = err
    if merged: return merged
    raise last_err if last_err is not None else ValueError("NO_REVENUE_ROWS")
def parse(raw: bytes) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for res in json.loads(raw.decode("utf-8"))["timeseries"]["result"] or []:
        for key in TYPES:
            rows = [{"asOfDate": i["asOfDate"], "currencyCode": i.get("currencyCode"), "reportedValue": {"raw": float(i["reportedValue"]["raw"])}} for i in res.get(key) or [] if i and isinstance(((i.get("reportedValue") or {}).get("raw")), (int, float)) and not isinstance(i["reportedValue"]["raw"], bool)]
            if rows: out[key] = sorted(rows, key=lambda r: r["asOfDate"])
    if not any(r["reportedValue"]["raw"] > 0 for k in ("quarterlyTotalRevenue", "annualTotalRevenue") for r in out.get(k, [])): raise ValueError("NO_REVENUE_ROWS")
    return out
def merge_series(old: dict[str, list[dict[str, Any]]] | None, new: dict[str, list[dict[str, Any]]], *, max_quarters: int = 20, max_annuals: int = 8) -> dict[str, list[dict[str, Any]]]:
    merged: dict[str, list[dict[str, Any]]] = {}
    for key in sorted(set((old or {}).keys()) | set(new.keys())):
        by_day = {str(r["asOfDate"]): r for g in ((old or {}).get(key) or (), new.get(key) or ()) for r in g if isinstance(r, dict) and r.get("asOfDate")}
        if by_day: merged[key] = [by_day[d] for d in sorted(by_day)[-(max_quarters if key.startswith("quarterly") else max_annuals):]]
    return merged
def _months(a: str, b: str) -> int: x, y = date.fromisoformat(a), date.fromisoformat(b); return (y.year - x.year) * 12 + y.month - x.month
def revenue_view(series: dict[str, list[dict[str, Any]]]) -> dict[str, Any]: rev, ann = [r for r in series.get("quarterlyTotalRevenue", []) if r["reportedValue"]["raw"] > 0], [r for r in series.get("annualTotalRevenue", []) if r["reportedValue"]["raw"] > 0]; quarters = [{"end": r["asOfDate"], "revenue": r["reportedValue"]["raw"]} for r in rev]; last4 = quarters[-4:]; consecutive = len(last4) == 4 and all(_months(a["end"], b["end"]) == 3 for a, b in zip(last4, last4[1:])); prior = next((q for q in quarters if _months(q["end"], quarters[-1]["end"]) == 12), None) if quarters else None; gp = next((r["reportedValue"]["raw"] for r in series.get("quarterlyGrossProfit", []) if quarters and r["asOfDate"] == quarters[-1]["end"]), None); annual = {"end": ann[-1]["asOfDate"], "revenue": ann[-1]["reportedValue"]["raw"], "prior": ann[-2]["reportedValue"]["raw"] if len(ann) > 1 and _months(ann[-2]["asOfDate"], ann[-1]["asOfDate"]) == 12 else None} if ann else None; ttm, basis, ttm_end = (sum(q["revenue"] for q in last4), "QUARTERS", last4[-1]["end"]) if consecutive else ((annual["revenue"], "ANNUAL", annual["end"]) if annual else (None, None, None)); return {"currency": (rev or ann)[-1]["currencyCode"], "quarters": quarters, "annual": annual, "ttm": ttm, "ttm_basis": basis, "ttm_end": ttm_end,            "yoy": round(quarters[-1]["revenue"] / prior["revenue"] - 1.0, 6) if prior else None, "gross_margin": round(gp / quarters[-1]["revenue"], 6) if gp is not None else None}
