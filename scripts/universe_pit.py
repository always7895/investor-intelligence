#!/usr/bin/env python3
"""v3.5.1-r T1 U1: point-in-time (PIT) SEC universe. Pure functions, no network.

Member at date D = a CIK with a US-listed non-derivative line, not a SPAC shell / fund / trust, and a companyfacts 10-K/10-Q/20-F/40-F whose
usable day (next business day after the filing date) is <= D. Nothing filed after D is read, so a name's membership never depends on today's
data (lookahead trap tests). Each CIK lands in exactly one bucket; the receipt counts every bucket.

Backtest-only members (`legacy`): CIKs in the companyfacts cache that filed inside the 3-year window but have no current ticker (delisted, merged, renamed). They are
flagged "bt" and are never candidates for the current Top20; they carry the last known ticker so the price step can ask the provider what it still has.

Inputs come from the local caches written by v345_collect (company_tickers_exchange.json, companyfacts, sec_universe records for SIC).
shortcut: the SEC ticker list holds only current tickers, so a name delisted before the oldest cached companyfacts file appears in neither list, upgrade with the Form 25 daily index.
shortcut: US holidays are not skipped in the +1 business day (at most one day early), upgrade with the T2 trading calendar.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Iterable

ANNUAL_QUARTERLY = frozenset(("10-K", "10-K405", "10-KT", "10-Q", "20-F", "40-F"))
FPI_FORMS = frozenset(("20-F", "40-F"))
US_EXCHANGES = frozenset(("nasdaq", "nyse", "nyse american", "nyse arca", "cboe", "bats"))
SPAC_SIC = frozenset(("6770",))
FUND_SIC = frozenset(("6722", "6726", "6221"))
TRUST_SIC = frozenset(("6792",))
SPAC_NAME = re.compile(r"\b(acquisition|merger)\s+(corp(oration)?|co|company|ltd|limited|inc|holdings|partners|[ivx]{1,4}|\d)\b|\bcapital\s+acquisition\b|\bspac\b|\bblank[ \-]check\b", re.I)
FUND_NAME = re.compile(r"\b(etf|etn|fund)\b", re.I)
TRUST_NAME = re.compile(r"\b(royalty|grantor|liquidating|bitcoin|ether(eum)?|gold|silver)\s+trust\b", re.I)
DERIVATIVE_SUFFIX = re.compile(r"[-.](P[A-Z]?|WS[A-Z]?|W[A-Z]?|U|R|RT)$")
WINDOW_DAYS = 1096                  # the 3-year price window the backtest members must have filed inside
LEGACY_BUCKETS = ("SPAC_SHELL", "FUND", "TRUST", "NO_LISTING_IN_WINDOW", "OUTSIDE_WINDOW")
_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
CIK_FILE = re.compile(r"CIK\d{10}\.json")
BUCKETS = ("NOT_US_LISTED", "OTC_EXCLUDED", "NO_COMMON_LINE", "SPAC_SHELL", "FUND", "TRUST", "NO_COMPANYFACTS", "NOT_YET_FILED_AT_ASOF")


def base_form(form: str) -> str:
    return form[:-2] if form.endswith("/A") else form


def usable_day(filed: date) -> date:
    """First day a filing may be used: the next business day (Mon-Fri)."""
    day = filed + timedelta(days=1)
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return day


def parse_exchange_lines(raw: bytes) -> list[dict[str, Any]]:
    """company_tickers_exchange.json -> one dict per ticker line {cik, ticker, name, exchange}, sorted."""
    doc = json.loads(raw.decode("utf-8"))
    fields, data = doc.get("fields"), doc.get("data")
    if not isinstance(fields, list) or not isinstance(data, list) or not {"cik", "ticker", "name", "exchange"} <= set(fields):
        raise ValueError("SEC_EXCHANGE_LIST_SCHEMA_INVALID")
    ci, ti, ni, ei = (fields.index(k) for k in ("cik", "ticker", "name", "exchange"))
    lines: dict[tuple[int, str], dict[str, Any]] = {}
    for row in data:
        try:
            cik, ticker = int(row[ci]), str(row[ti] or "").strip().upper()
        except (TypeError, ValueError, IndexError):
            continue
        if cik > 0 and ticker:
            lines[(cik, ticker)] = {"cik": cik, "ticker": ticker, "name": str(row[ni] or "").strip(), "exchange": str(row[ei] or "").strip()}
    return [lines[k] for k in sorted(lines)]


def filing_index(facts: dict[str, Any] | None) -> list[tuple[str, str]]:
    """Sorted unique (filed, base form) of the annual/quarterly filings that carry XBRL facts; [] when the document has none."""
    seen: set[tuple[str, str]] = set()
    for tags in ((facts or {}).get("facts") or {}).values():
        for tag in tags.values():
            for rows in (tag.get("units") or {}).values():
                for r in rows:
                    form, filed = base_form(str(r.get("form") or "")), r.get("filed")
                    if form in ANNUAL_QUARTERLY and isinstance(filed, str) and _DAY.fullmatch(filed):
                        seen.add((filed, form))
    return sorted(seen)


def load_filing_index(path: Path) -> list[tuple[str, str]] | None:
    """filing_index of a cached companyfacts file; None when the file is missing or unreadable (counted NO_COMPANYFACTS, never guessed)."""
    try:
        return filing_index(json.loads(path.read_bytes().decode("utf-8")))
    except (OSError, ValueError, UnicodeError, AttributeError):
        return None


def is_derivative(ticker: str, siblings: Iterable[str]) -> bool:
    """Warrant, unit, right or preferred line of the same issuer."""
    return bool(DERIVATIVE_SUFFIX.search(ticker)) or (len(ticker) == 5 and ticker[-1] in "WUR" and ticker[:-1] in set(siblings))


def structural_bucket(name: str, sic: str | None) -> str | None:
    # shortcut: `sic` is today's value from the SEC submissions, not the SIC at the as-of date (a de-SPACed name shows its new SIC), upgrade when T2 needs the SIC as filed.
    # shortcut: a SIC-less row (historical full-index CIKs) is caught by name only, so a SPAC without the wording slips through until its terminal lookup reads the SIC (universe_prices.terminal_reason), upgrade with a SIC fetch per member.
    if sic in SPAC_SIC or (not sic and SPAC_NAME.search(name)):   # the wording is the fallback for a missing SIC only: "Acquisition Holdings Inc" with a real SIC is an operating company
        return "SPAC_SHELL"
    if sic in FUND_SIC or FUND_NAME.search(name):
        return "FUND"
    if sic in TRUST_SIC or TRUST_NAME.search(name):
        return "TRUST"
    return None


def legacy_members(asof: date, legacy: Iterable[dict[str, Any]], current_tickers: set[str], filings: dict[int, list[tuple[str, str]] | None], sic: dict[int, str | None],
                   listing: dict[int, str | None] | None = None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Backtest-only members from CIKs without a current US-listed line (no ticker at all, or only OTC / blank-exchange lines: delisted but still filing): a usable
    10-K/10-Q/20-F/40-F filed inside the 3 years before `asof`, not SPAC/fund/trust. Returns (members flagged "bt", counts). A member keeps its last known ticker as its only
    line; with none known, or a ticker a current company now holds (reuse), it has no line and its price is PRICE_MISSING (counted as no_ticker / ticker_reused). A row with
    "own": True is the CIK's own current ticker (OTC): never a reuse, and a series still trading under it is its own price.
    `listing` = {cik: day of its last exchange delisting form (25, 25-NSE, 15-12B, 15F-12B) or None} from the SEC submissions (universe_prices.delisting_day), filled by the terminal
    lookup. A backtest member must have been exchange-listed inside the window: a CIK looked up with no such form, or whose last one is older than the window, is bucketed
    NO_LISTING_IN_WINDOW (an always-OTC filer, counted, never a member). A CIK not looked up yet stays a member without "xd" (pending: T2 reads only members with "xd");
    with the form the member carries "xd" and its membership ends that day."""
    out: list[dict[str, Any]] = []
    buckets: Counter[str] = Counter()
    reused = name_only = 0
    rows = sorted(legacy, key=lambda x: x["cik"])
    floor = (asof - timedelta(days=WINDOW_DAYS)).isoformat()
    listing = listing or {}
    for row in rows:
        cik, ticker = row["cik"], (row.get("ticker") or "").upper()
        bucket = structural_bucket(row.get("name") or "", sic.get(cik))
        if bucket is None and cik in listing and (listing[cik] is None or listing[cik] < floor):
            bucket = "NO_LISTING_IN_WINDOW"
        usable = [(f, form) for f, form in filings.get(cik) or [] if f >= floor and usable_day(date.fromisoformat(f)) <= asof]
        if bucket is None and not usable:
            bucket = "OUTSIDE_WINDOW"
        if bucket:
            buckets[bucket] += 1
            name_only += bucket == "SPAC_SHELL" and sic.get(cik) not in SPAC_SIC
            continue
        last_day = max(f for f, _ in usable)
        forms = {form for f, form in usable if f == last_day}
        own = bool(row.get("own"))
        reused += ticker in current_tickers and not own
        out.append({"cik": cik, "name": row.get("name") or "", "filer": "FPI" if forms <= FPI_FORMS else "DOMESTIC", "lines": [ticker] if ticker and (own or ticker not in current_tickers) else [], "bt": True,
                    **({"own": True} if own else {}), **({"xd": listing[cik]} if listing.get(cik) else {})})
    counts = {"n_total": len(rows), "n_members": len(out), "buckets": {b: buckets[b] for b in LEGACY_BUCKETS}, "no_ticker": sum(not m["lines"] for m in out), "ticker_reused": reused,
              "own_ticker_unlisted": sum(bool(m.get("own")) for m in out), "spac_name_only": name_only}
    assert counts["n_total"] == counts["n_members"] + sum(counts["buckets"].values())
    return out, counts


def build(asof: date, lines: list[dict[str, Any]], filings: dict[int, list[tuple[str, str]] | None], sic: dict[int, str | None], legacy: Iterable[dict[str, Any]] = (),
          listing: dict[int, str | None] | None = None) -> dict[str, Any]:
    """{"asof", "members": [{cik, name, filer, lines}], "receipt": {...}}; `filings[cik]` None = no readable companyfacts. Deterministic, order-independent.
    `legacy` = [{cik, ticker, name}] of CIKs without a current ticker, plus the current-list CIKs without a US-exchange line (OTC, blank): they become backtest-only members
    (flag "bt") counted under receipt["legacy"] (`listing`: see legacy_members); the exclusion buckets above still describe the current universe only."""
    by_cik: dict[int, list[dict[str, Any]]] = {}
    for line in lines:
        by_cik.setdefault(line["cik"], []).append(line)
    members: list[dict[str, Any]] = []
    buckets: Counter[str] = Counter()
    derivative_dropped = spac_name_only = 0   # spac_name_only: SPAC_SHELL hits by the name rule alone (no SIC), counted so a wrong name hit is visible
    unlisted: list[dict[str, Any]] = []   # CIKs in today's list with no US-exchange line: delisted to OTC or elsewhere, possibly still filing (backtest-only members below)
    for cik in sorted(by_cik):
        group = sorted(by_cik[cik], key=lambda x: x["ticker"])
        name = group[0]["name"]
        listed = [x for x in group if x["exchange"].lower() in US_EXCHANGES]
        if not listed:
            # shortcut: OTC lines are excluded (owner decision 2026-11-29) and counted on their own, upgrade by adding "otc" to US_EXCHANGES if OTC names are wanted.
            buckets["OTC_EXCLUDED" if any(x["exchange"].lower().startswith("otc") for x in group) else "NOT_US_LISTED"] += 1
            every = [x["ticker"] for x in group]
            unlisted.append({"cik": cik, "ticker": ([t for t in every if not is_derivative(t, every)] or every)[0], "name": name, "own": True})
            continue
        tickers = [x["ticker"] for x in listed]
        common = [t for t in tickers if not is_derivative(t, tickers)]
        derivative_dropped += len(tickers) - len(common)
        if not common:
            buckets["NO_COMMON_LINE"] += 1
            continue
        bucket = structural_bucket(name, sic.get(cik))
        if bucket:
            buckets[bucket] += 1
            spac_name_only += bucket == "SPAC_SHELL" and sic.get(cik) not in SPAC_SIC
            continue
        index = filings.get(cik)
        if index is None:
            buckets["NO_COMPANYFACTS"] += 1
            continue
        usable = [(f, form) for f, form in index if usable_day(date.fromisoformat(f)) <= asof]
        if not usable:
            buckets["NOT_YET_FILED_AT_ASOF" if index else "NO_COMPANYFACTS"] += 1
            continue
        latest_day = max(f for f, _ in usable)
        forms = {form for f, form in usable if f == latest_day}
        members.append({"cik": cik, "name": name, "filer": "FPI" if forms <= FPI_FORMS else "DOMESTIC", "lines": common})
    receipt = {"asof": asof.isoformat(), "n_total": len(by_cik), "n_eligible": len(members), "buckets": {b: buckets[b] for b in BUCKETS},
               "lines_eligible": sum(len(m["lines"]) for m in members), "multi_line_ciks": sum(len(m["lines"]) > 1 for m in members),
               "derivative_lines_dropped": derivative_dropped, "spac_name_only": spac_name_only, "survivorship": "CURRENT_LIST_PLUS_FULL_INDEX_PLUS_UNLISTED_AS_BACKTEST_ONLY", "sic_basis": "CURRENT_SUBMISSIONS"}
    assert receipt["n_total"] == receipt["n_eligible"] + sum(receipt["buckets"].values())
    current = {x["ticker"] for x in lines}
    bt, receipt["legacy"] = legacy_members(asof, [x for x in legacy if x["cik"] not in by_cik] + unlisted, current, filings, sic, listing)
    members += bt
    return {"asof": asof.isoformat(), "members": members, "receipt": receipt}
