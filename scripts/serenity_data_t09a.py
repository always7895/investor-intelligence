#!/usr/bin/env python3
"""v3.4.7 T09a: Serenity data layer that needs no person's pick (SEC filings only).

1. Survivorship-safe universe: built from the archived EDGAR quarterly form index (every filer of a quarter, including companies that
   no longer exist), never from today's ticker file. A company leaves the as-of universe on its Form 25 / 15-12B / 15-12G / 15-15D date
   or when it stops filing periodic reports; before that date it is a member, so delisted names are counted.
2. Dilution parser for 424B5 / S-3 text: at-the-market programs, their stated capacity and toxic financing terms.
3. Thesis-killer flags from filing metadata alone (8-K item codes, late-filing notices, delisting forms) as of a date.

Thresholds are the project's own (config/thesis-phase-policy-v1.json: dilution_broken_pct, atm_block_pct_of_market_cap, ...); nothing
here is a Serenity formula. Every function is pure: the caller fetches, so tests and the real run share the same code.
"""
from __future__ import annotations

import gzip
import json
import re
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[1]
POLICY = ROOT / "config" / "thesis-phase-policy-v1.json"
PERIODIC_FORMS = frozenset(("10-K", "10-K405", "10-KT", "10-Q", "10-QT", "20-F", "40-F", "10-K/A", "10-Q/A"))
TERMINAL_FORMS = {"25": "FORM_25", "25-NSE": "FORM_25", "15-12B": "FORM_15_12", "15-12G": "FORM_15_12", "15-15D": "FORM_15_12"}
INDEX_FORMS = PERIODIC_FORMS | frozenset(TERMINAL_FORMS) | {"424B5", "S-3", "S-3ASR", "S-3/A", "NT 10-K", "NT 10-Q", "8-K"}
MAX_SILENCE_DAYS = 550   # a filer with no periodic report for 18 months and no terminal form is treated as gone (shortcut: the real delisting form may be missing from the index)
OFFERING_FORMS = ("424B5", "S-3", "S-3ASR", "S-3/A")
# 8-K item codes that break a thesis by themselves (SEC Form 8-K instructions): the item number is the primary-source citation.
KILLER_ITEMS = {"3.01": "LISTING_DEFICIENCY", "4.02": "NON_RELIANCE_ON_FINANCIALS", "1.03": "BANKRUPTCY", "2.04": "DEBT_ACCELERATION"}
KILLER_WINDOW_DAYS = 365
_MASTER = re.compile(r"^(\d+)\|(.+)\|([^|]+)\|(\d{4}-\d{2}-\d{2})\|")


def _day(value: str) -> date:
    return date.fromisoformat(value)


def parse_master_index(raw: bytes, forms: Iterable[str] = INDEX_FORMS) -> list[tuple[int, str, str, str]]:
    """EDGAR full-index master.idx (or master.gz): (cik, form, filed, company) rows for the forms of interest."""
    text = (gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw).decode("latin-1")
    wanted = set(forms)
    rows = []
    for line in text.splitlines():
        match = _MASTER.match(line)
        if match and match.group(3) in wanted:
            rows.append((int(match.group(1)), match.group(3), match.group(4), match.group(2).strip()))
    return rows


def build_archive(rows: Iterable[tuple[int, str, str, str]]) -> dict[str, dict[str, Any]]:
    """Per CIK: sorted periodic filing days, terminal events, offering filing days and the latest name. Pure; feed it every quarter you have."""
    archive: dict[str, dict[str, Any]] = {}
    for cik, form, filed, company in rows:
        entry = archive.setdefault(str(cik), {"name": company, "periodic": [], "terminal": [], "offerings": [], "late": []})
        entry["name"] = company
        if form in PERIODIC_FORMS:
            entry["periodic"].append(filed)
        elif form in TERMINAL_FORMS:
            entry["terminal"].append({"form": form, "filed": filed, "kind": TERMINAL_FORMS[form]})
        elif form in OFFERING_FORMS:
            entry["offerings"].append(filed)
        elif form.startswith("NT "):
            entry["late"].append(filed)
    for entry in archive.values():
        for key in ("periodic", "offerings", "late"):
            entry[key] = sorted(set(entry[key]))
        entry["terminal"] = sorted(entry["terminal"], key=lambda event: event["filed"])
    return archive


def member_as_of(entry: dict[str, Any], asof: str) -> bool:
    """True when the company filed a periodic report in the 550 days up to `asof`, had one on file by then, and no terminal form dated up to `asof`."""
    if any(event["filed"] <= asof for event in entry["terminal"]):
        return False
    floor = (_day(asof) - timedelta(days=MAX_SILENCE_DAYS)).isoformat()
    return any(floor <= filed <= asof for filed in entry["periodic"])


def universe_as_of(archive: dict[str, dict[str, Any]], asof: str) -> list[str]:
    return sorted((cik for cik, entry in archive.items() if member_as_of(entry, asof)), key=int)


def terminal_within(entry: dict[str, Any], asof: str, days: int) -> dict[str, Any] | None:
    """The first terminal event after `asof` and within `days` (the outcome of a name that was a member at `asof`)."""
    end = (_day(asof) + timedelta(days=days)).isoformat()
    return next((event for event in entry["terminal"] if asof < event["filed"] <= end), None)


def survivorship_report(archive: dict[str, dict[str, Any]], asof: str, listed_today: set[str]) -> dict[str, Any]:
    """How much of the as-of universe a today's-ticker-file universe would have lost (the survivors only)."""
    members = set(universe_as_of(archive, asof))
    return {"asof": asof, "members": len(members), "still_listed_today": len(members & listed_today),
            "gone_since": len(members - listed_today), "survivor_share": round(len(members & listed_today) / len(members), 4) if members else None}


# ---------------------------------------------------------------------------- dilution parser (424B5 / S-3 text)
_AMOUNT = re.compile(r"(?:aggregate\s+offering\s+price|gross\s+proceeds|offering\s+price)\s+(?:of\s+)?(?:up\s+to\s+)?(?:approximately\s+)?\$\s?([\d,]+(?:\.\d+)?)\s*(million|billion)?", re.I)
_ATM = re.compile(r"at[\s-]the[\s-]market|equity\s+distribution\s+agreement|(?:controlled\s+equity\s+offering|sales\s+agreement)\s+(?:with|sm)|\"?atm\"?\s+(?:offering|program)", re.I)
TOXIC_TERMS = {
    "VARIABLE_CONVERSION": re.compile(r"(?:conversion|exercise)\s+price\s+(?:that\s+)?(?:will\s+)?(?:float|vary|reset|be\s+adjusted\s+based)|variable\s+(?:conversion|exercise)\s+price|floating\s+conversion", re.I),
    "DISCOUNT_TO_MARKET": re.compile(r"\d{2}(?:\.\d+)?\s?%\s+of\s+the\s+(?:lowest|average)\s+(?:daily\s+)?(?:vwap|volume[\s-]weighted|closing)", re.I),
    "PREFUNDED_OR_PENNY_WARRANTS": re.compile(r"pre[\s-]funded\s+warrants?", re.I),
    "RESET_PROVISION": re.compile(r"(?:full[\s-]ratchet|anti[\s-]dilution\s+(?:price\s+)?reset|ratchet\s+provision)", re.I),
}


def load_thresholds(path: Path = POLICY) -> dict[str, float]:
    return json.loads(path.read_text(encoding="utf-8"))["thresholds"]


def parse_offering_text(text: str, form: str) -> dict[str, Any]:
    """{atm, capacity_usd, toxic_terms, form} of one prospectus text. capacity_usd is the largest 'up to $X' amount near an ATM phrase, else None."""
    plain = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text))
    atm = _ATM.search(plain)
    capacity = None
    if atm:
        window = plain[max(0, atm.start() - 600): atm.end() + 1200]
        amounts = []
        for amount in _AMOUNT.finditer(window):
            value = float(amount.group(1).replace(",", ""))
            value *= {"million": 1e6, "billion": 1e9}.get((amount.group(2) or "").lower(), 1.0)
            amounts.append(value)
        capacity = max(amounts) if amounts else None
    return {"form": form, "atm": bool(atm), "capacity_usd": capacity,
            "toxic_terms": sorted(name for name, pattern in TOXIC_TERMS.items() if pattern.search(plain))}


def dilution_flags(offerings: list[dict[str, Any]], market_cap_usd: float | None, shares_yoy: float | None,
                   thresholds: dict[str, float] | None = None) -> dict[str, Any]:
    """Project thresholds applied to parsed offerings: ATM_BLOCK (capacity >= 50 % of market cap), ATM_OVERHANG (>= 5 %), SHARES_BROKEN (>= 20 % yoy), TOXIC_FINANCING."""
    limits = thresholds or load_thresholds()
    capacity = max((item["capacity_usd"] for item in offerings if item.get("atm") and item.get("capacity_usd")), default=None)
    ratio = capacity / market_cap_usd * 100 if capacity and market_cap_usd else None
    flags = []
    if ratio is not None and ratio >= limits["atm_block_pct_of_market_cap"]:
        flags.append("ATM_BLOCK")
    elif ratio is not None and ratio >= limits["atm_overhang_pct_of_market_cap"]:
        flags.append("ATM_OVERHANG")
    elif any(item.get("atm") for item in offerings) and ratio is None:
        flags.append("ATM_CAPACITY_UNKNOWN")   # an ATM exists but capacity or market cap is missing: shown, never scored as safe
    if shares_yoy is not None and shares_yoy * 100 >= limits["dilution_broken_pct"]:
        flags.append("SHARES_BROKEN")
    if any(item.get("toxic_terms") for item in offerings):
        flags.append("TOXIC_FINANCING")
    return {"flags": flags, "atm_capacity_usd": capacity, "atm_pct_of_market_cap": None if ratio is None else round(ratio, 2)}


# ---------------------------------------------------------------------------- thesis killers from filing metadata
def killer_flags(submission_rows: list[dict[str, str]], asof: str, window_days: int = KILLER_WINDOW_DAYS) -> list[str]:
    """submission_rows: [{form, filed, items}] of one company (the submissions `recent` block). Flags dated in the window up to `asof` only."""
    floor = (_day(asof) - timedelta(days=window_days)).isoformat()
    flags: set[str] = set()
    for row in submission_rows:
        if not floor <= row["filed"] <= asof:
            continue
        if row["form"] in TERMINAL_FORMS:
            flags.add("DELISTING_OR_DEREGISTRATION")
        elif row["form"].startswith("NT "):
            flags.add("LATE_FILING_NOTICE")
        elif row["form"] in ("8-K", "8-K/A"):
            for item in str(row.get("items", "")).split(","):
                if item.strip() in KILLER_ITEMS:
                    flags.add(KILLER_ITEMS[item.strip()])
    return sorted(flags)


def submission_rows(recent: dict[str, list[Any]]) -> list[dict[str, str]]:
    return [{"form": form, "filed": filed, "items": items} for form, filed, items in
            zip(recent["form"], recent["filingDate"], recent.get("items") or [""] * len(recent["form"]))]


def offering_count(entry_or_rows: Any, asof: str, days: int = 365) -> int:
    """Offering filings (424B5 / S-3) in the `days` before `asof`: the document-free proxy for R10 when the text was not fetched."""
    floor = (_day(asof) - timedelta(days=days)).isoformat()
    filed = entry_or_rows["offerings"] if isinstance(entry_or_rows, dict) else [r["filed"] for r in entry_or_rows if r["form"] in OFFERING_FORMS]
    return sum(1 for day in filed if floor <= day <= asof)
