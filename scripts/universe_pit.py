#!/usr/bin/env python3
"""v3.5.1-r T1 U1: point-in-time (PIT) SEC universe. Pure functions, no network."""
from __future__ import annotations
import json, re
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Iterable

ANNUAL_QUARTERLY = frozenset(("10-K", "10-K405", "10-KT", "10-Q", "20-F", "40-F"))
FPI_FORMS = frozenset(("20-F", "40-F"))
US_EXCHANGES = frozenset(("nasdaq", "nyse", "nyse american", "nyse arca", "cboe", "bats"))
SPAC_SIC, FUND_SIC, TRUST_SIC = frozenset(("6770",)), frozenset(("6722", "6726", "6221")), frozenset(("6792",))
SPAC_NAME = re.compile(r"\b(acquisition|merger)\s+(corp(oration)?|co|company|ltd|limited|inc|holdings|partners|[ivx]{1,4}|\d)\b|\bcapital\s+acquisition\b|\bspac\b|\bblank[ \-]check\b", re.I)
FUND_NAME = re.compile(r"\b(etf|etn|fund)\b", re.I)
TRUST_NAME = re.compile(r"\b(royalty|grantor|liquidating|bitcoin|ether(eum)?|gold|silver)\s+trust\b", re.I)
DERIVATIVE_SUFFIX = re.compile(r"[-.](P[A-Z]?|WS[A-Z]?|W[A-Z]?|U|R|RT)$")
WINDOW_DAYS, _DAY, CIK_FILE = 1096, re.compile(r"\d{4}-\d{2}-\d{2}"), re.compile(r"CIK\d{10}\.json")
LEGACY_BUCKETS = ("SPAC_SHELL", "FUND", "TRUST", "NO_LISTING_IN_WINDOW", "OUTSIDE_WINDOW")
BUCKETS = ("NOT_US_LISTED", "OTC_EXCLUDED", "NO_COMMON_LINE", "SPAC_SHELL", "FUND", "TRUST", "NO_COMPANYFACTS", "NOT_YET_FILED_AT_ASOF")
base_form = lambda form: form[:-2] if form.endswith("/A") else form

def usable_day(filed: date) -> date:
    day = filed + timedelta(days=1)
    while day.weekday() >= 5: day += timedelta(days=1)
    return day

def parse_exchange_lines(raw: bytes) -> list[dict[str, Any]]:
    doc = json.loads(raw.decode("utf-8")); fields, data = doc.get("fields"), doc.get("data")
    if not isinstance(fields, list) or not isinstance(data, list) or not {"cik", "ticker", "name", "exchange"} <= set(fields):
        raise ValueError("SEC_EXCHANGE_LIST_SCHEMA_INVALID")
    ci, ti, ni, ei = (fields.index(k) for k in ("cik", "ticker", "name", "exchange"))
    lines: dict[tuple[int, str], dict[str, Any]] = {}
    for row in data:
        try: cik, ticker = int(row[ci]), str(row[ti] or "").strip().upper()
        except (TypeError, ValueError, IndexError): continue
        if cik > 0 and ticker: lines[(cik, ticker)] = {"cik": cik, "ticker": ticker, "name": str(row[ni] or "").strip(), "exchange": str(row[ei] or "").strip()}
    return [lines[k] for k in sorted(lines)]

def filing_index(facts: dict[str, Any] | None) -> list[tuple[str, str]]:
    seen = {(filed, form) for tags in ((facts or {}).get("facts") or {}).values() for tag in tags.values() for rows in (tag.get("units") or {}).values()
            for r in rows if (form := base_form(str(r.get("form") or ""))) in ANNUAL_QUARTERLY and isinstance(filed := r.get("filed"), str) and _DAY.fullmatch(filed)}
    return sorted(seen)

def load_filing_index(path: Path) -> list[tuple[str, str]] | None:
    try: return filing_index(json.loads(path.read_bytes().decode("utf-8")))
    except (OSError, ValueError, UnicodeError, AttributeError): return None

def is_derivative(ticker: str, siblings: Iterable[str]) -> bool:
    return bool(DERIVATIVE_SUFFIX.search(ticker)) or (len(ticker) == 5 and ticker[-1] in "WUR" and ticker[:-1] in set(siblings))

def structural_bucket(name: str, sic: str | None) -> str | None:
    if sic in SPAC_SIC or (not sic and SPAC_NAME.search(name)): return "SPAC_SHELL"
    if sic in FUND_SIC or FUND_NAME.search(name): return "FUND"
    if sic in TRUST_SIC or TRUST_NAME.search(name): return "TRUST"
    return None

def _filer(usable: list[tuple[str, str]]) -> str:
    last = max(f for f, _ in usable)
    return "FPI" if {form for f, form in usable if f == last} <= FPI_FORMS else "DOMESTIC"

def legacy_members(asof: date, legacy: Iterable[dict[str, Any]], current_tickers: set[str], filings: dict[int, list[tuple[str, str]] | None],
                   sic: dict[int, str | None], listing: dict[int, str | None] | None = None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    out, buckets, reused, name_only = [], Counter(), 0, 0
    rows, floor, listing = sorted(legacy, key=lambda x: x["cik"]), (asof - timedelta(days=WINDOW_DAYS)).isoformat(), listing or {}
    for row in rows:
        cik, ticker = row["cik"], (row.get("ticker") or "").upper()
        b = structural_bucket(row.get("name") or "", sic.get(cik))
        if b is None and cik in listing and (listing[cik] is None or listing[cik] < floor): b = "NO_LISTING_IN_WINDOW"
        usable = [(f, form) for f, form in filings.get(cik) or [] if f >= floor and usable_day(date.fromisoformat(f)) <= asof]
        if b is None and not usable: b = "OUTSIDE_WINDOW"
        if b: buckets[b] += 1; name_only += b == "SPAC_SHELL" and sic.get(cik) not in SPAC_SIC; continue
        own = bool(row.get("own")); reused += ticker in current_tickers and not own
        out.append({"cik": cik, "name": row.get("name") or "", "filer": _filer(usable), "lines": [ticker] if ticker and (own or ticker not in current_tickers) else [],
                    "bt": True, **({"own": True} if own else {}), **({"xd": listing[cik]} if listing.get(cik) else {})})
    counts = {"n_total": len(rows), "n_members": len(out), "buckets": {b: buckets[b] for b in LEGACY_BUCKETS}, "no_ticker": sum(not m["lines"] for m in out),
              "ticker_reused": reused, "own_ticker_unlisted": sum(bool(m.get("own")) for m in out), "spac_name_only": name_only}
    assert counts["n_total"] == counts["n_members"] + sum(counts["buckets"].values())
    return out, counts

def build(asof: date, lines: list[dict[str, Any]], filings: dict[int, list[tuple[str, str]] | None], sic: dict[int, str | None],
          legacy: Iterable[dict[str, Any]] = (), listing: dict[int, str | None] | None = None) -> dict[str, Any]:
    by_cik: dict[int, list[dict[str, Any]]] = {}
    for line in lines: by_cik.setdefault(line["cik"], []).append(line)
    members, buckets, deriv_drop, spac_name_only, unlisted = [], Counter(), 0, 0, []
    for cik in sorted(by_cik):
        group = sorted(by_cik[cik], key=lambda x: x["ticker"]); name = group[0]["name"]
        if not (listed := [x for x in group if x["exchange"].lower() in US_EXCHANGES]):
            buckets["OTC_EXCLUDED" if any(x["exchange"].lower().startswith("otc") for x in group) else "NOT_US_LISTED"] += 1
            every = [x["ticker"] for x in group]
            unlisted.append({"cik": cik, "ticker": ([t for t in every if not is_derivative(t, every)] or every)[0], "name": name, "own": True}); continue
        tickers = [x["ticker"] for x in listed]; common = [t for t in tickers if not is_derivative(t, tickers)]
        deriv_drop += len(tickers) - len(common)
        if not common: buckets["NO_COMMON_LINE"] += 1; continue
        if b := structural_bucket(name, sic.get(cik)): buckets[b] += 1; spac_name_only += b == "SPAC_SHELL" and sic.get(cik) not in SPAC_SIC; continue
        if (idx := filings.get(cik)) is None: buckets["NO_COMPANYFACTS"] += 1; continue
        if not (usable := [(f, form) for f, form in idx if usable_day(date.fromisoformat(f)) <= asof]): buckets["NOT_YET_FILED_AT_ASOF" if idx else "NO_COMPANYFACTS"] += 1; continue
        members.append({"cik": cik, "name": name, "filer": _filer(usable), "lines": common})
    receipt = {"asof": asof.isoformat(), "n_total": len(by_cik), "n_eligible": len(members), "buckets": {b: buckets[b] for b in BUCKETS},
               "lines_eligible": sum(len(m["lines"]) for m in members), "multi_line_ciks": sum(len(m["lines"]) > 1 for m in members),
               "derivative_lines_dropped": deriv_drop, "spac_name_only": spac_name_only,
               "survivorship": "CURRENT_LIST_PLUS_FULL_INDEX_PLUS_UNLISTED_AS_BACKTEST_ONLY", "sic_basis": "CURRENT_SUBMISSIONS"}
    assert receipt["n_total"] == receipt["n_eligible"] + sum(receipt["buckets"].values())
    bt, receipt["legacy"] = legacy_members(asof, [x for x in legacy if x["cik"] not in by_cik] + unlisted, {x["ticker"] for x in lines}, filings, sic, listing)
    return {"asof": asof.isoformat(), "members": members + bt, "receipt": receipt}
