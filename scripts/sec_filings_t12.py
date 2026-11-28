#!/usr/bin/env python3
"""v3.4.9 (items 9, 10, 12): what the SEC filings of the screened cohort say, read from each company's own submissions and filing documents.

Pure functions over already-fetched SEC data (the off-slot job `sec_filings` in v345_collect.py does the fetching under the SEC lock, limiter and
deadline). Every row keeps its form, its filing date and the EDGAR document path (cik/accession/document); nothing is inferred from a form type
alone. A merger form is a filing, not a completed deal; a prospectus is not a sale; an 8-K sentence is an excerpt of the company's own announcement.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Any

import corporate_actions as ca

EDGAR = "https://www.sec.gov/Archives/edgar/data/"
MA_WINDOW_DAYS = 30        # the same window as corporate_actions.discover_filings
MA_PER_NAME = 2


def rel_path(cik: int, accession: str, document: str) -> str | None:
    """'cik/accession18/document' of one EDGAR document, or None when any part is not what EDGAR serves."""
    doc, acc = str(document).rsplit("/", 1)[-1], str(accession).replace("-", "")
    return f"{int(cik)}/{acc}/{doc}" if re.fullmatch(r"\d{18}", acc) and re.fullmatch(r"[A-Za-z0-9_.-]{1,120}", doc) else None


def _rows(recent: Any) -> list[tuple[str, ...]]:
    """(form, filed, accession, primary document, items) per filing of a submissions `recent` block; [] for any other shape."""
    names = ("form", "filingDate", "accessionNumber", "primaryDocument")
    cols = [recent.get(k) for k in names] if isinstance(recent, dict) else []
    if len(cols) != 4 or any(not isinstance(c, list) for c in cols) or len({len(c) for c in cols}) != 1:
        return []
    items = recent.get("items")
    items = items if isinstance(items, list) and len(items) == len(cols[0]) else [""] * len(cols[0])
    return [(f, d, a, p, str(i)) for f, d, a, p, i in zip(*cols, items) if all(isinstance(x, str) for x in (f, d, a, p))]


def _age(filed: str, today: date) -> int | None:
    try:
        return (today - date.fromisoformat(filed)).days
    except ValueError:
        return None


def ma_filings(recent: Any, cik: int, today: date, days: int = MA_WINDOW_DAYS) -> list[list[str]]:
    """[[form, filed, path]] of the newest merger forms (425, DEFM14A, PREM14A, S-4, SC TO-T, SC 14D9) in the window; [] when there is none."""
    rows = sorted(ca.merger_rows(recent, today, days), key=lambda r: r[1], reverse=True)
    out = [[form, filed, path] for form, filed, accession, primary in rows if (path := rel_path(cik, accession, primary))]
    return out[:MA_PER_NAME]


# ---------------------------------------------------------------------------------------------- shelf, 424B5 and ATM sales (item 10)
SHELF_FORMS = ("S-3", "S-3ASR")
SHELF_WINDOW_DAYS = 3 * 365         # a shelf registration statement is effective for at most three years
PROSPECTUS_WINDOW_DAYS = 365
QUARTERLY_WINDOW_DAYS = 135         # the current-state window of config/thesis-phase-policy-v1.json
TEXT_MAX_CHARS = 6_000_000
_COVER = re.compile(r"(?:aggregate\s+(?:initial\s+)?offering\s+price|aggregate\s+amount)\s+(?:of\s+)?(?:up\s+to\s+)?(?:approximately\s+)?\$\s?([\d,]+(?:\.\d+)?)\s*(million|billion)?", re.I)
_SOLD = re.compile(r"\b(?:sold|issued|received|raised|generated|sales\s+of)\b", re.I)
_MONEY = re.compile(r"\$\s?([\d,]+(?:\.\d+)?)\s*(million|billion)?", re.I)
_TAG = re.compile(r"AtTheMarket|AtMarket|ATMOffering|AtmOffering|ATMProgram|AtmProgram|ATM[A-Z]")


def plain(raw: bytes | str) -> str:
    """Tag-stripped, whitespace-collapsed text of one filing document (bounded)."""
    text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text[:TEXT_MAX_CHARS * 3])).strip()[:TEXT_MAX_CHARS]


def _usd(amount: str, unit: str | None) -> float:
    return float(amount.replace(",", "")) * {"million": 1e6, "billion": 1e9}.get((unit or "").lower(), 1.0)


def shelf_cap(raw: bytes | str) -> float | None:
    """The amount the cover of an S-3 states as its aggregate offering price (first match in the first 60k characters); None when the cover does not state one.
    shortcut: this is the registered ceiling, never what is still unsold (no remaining-balance math); upgrade when a reviewed source for sold amounts exists."""
    m = _COVER.search(plain(raw)[:60_000])
    return _usd(m[1], m[2]) if m else None


def _newest(recent: Any, forms: tuple[str, ...], today: date, days: int) -> tuple[str, ...] | None:
    rows = [r for r in _rows(recent) if r[0] in forms and (age := _age(r[1], today)) is not None and 0 <= age <= days]
    return max(rows, key=lambda r: r[1]) if rows else None


def shelf_and_prospectus(recent: Any, cik: int, today: date, get: Any, prev: dict[str, Any] | None = None) -> dict[str, Any]:
    """{"sh": [form, filed, path, cap|None], "p": [filed, path, atm 0/1, program size|None]} for the newest S-3 / S-3ASR (3 years) and 424B5 (1 year).
    S-3ASR states no ceiling (automatic shelf), so its cap stays None. A document already read for the same path is not read again (prev)."""
    import serenity_data_t09a as t09a
    out: dict[str, Any] = {}
    prior = (prev or {}).get("atm") or {}
    row = _newest(recent, SHELF_FORMS, today, SHELF_WINDOW_DAYS)
    if row and (path := rel_path(cik, row[2], row[3])):
        old = prior.get("sh")
        out["sh"] = old if old and old[2] == path else [row[0], row[1], path, shelf_cap(get(EDGAR + path)) if row[0] == "S-3" else None]
    row = _newest(recent, ("424B5",), today, PROSPECTUS_WINDOW_DAYS)
    if row and (path := rel_path(cik, row[2], row[3])):
        old = prior.get("p")
        if old and old[1] == path:
            out["p"] = old
        else:
            parsed = t09a.parse_offering_text(plain(get(EDGAR + path)), "424B5")
            out["p"] = [row[1], path, 1 if parsed["atm"] else 0, parsed["capacity_usd"]]
    return out


def tagged_atm_sales(facts: Any, recent: Any, cik: int, today: date) -> list[Any] | None:
    """[filed, None, amount, 'tag', path|None] from a 10-Q-reported XBRL concept whose name says at-the-market (any namespace); the newest one inside the window."""
    best: tuple[str, float, str] | None = None
    for concepts in ((facts or {}).get("facts") or {}).values():
        for name, body in (concepts or {}).items():
            if not _TAG.search(name):
                continue
            for r in ((body or {}).get("units") or {}).get("USD") or []:
                if r.get("form") == "10-Q" and isinstance(r.get("val"), (int, float)) and r["val"] > 0 and r.get("filed") and r.get("accn"):
                    age = _age(str(r["filed"]), today)
                    if age is not None and 0 <= age <= QUARTERLY_WINDOW_DAYS and (best is None or r["filed"] > best[0]):
                        best = (r["filed"], float(r["val"]), str(r["accn"]))
    if best is None:
        return None
    path = next((rel_path(cik, a, d) for _, _, a, d, _ in _rows(recent) if a == best[2]), None)
    return [best[0], None, best[1], "tag", path]


def atm_sales_sentence(raw: bytes | str) -> tuple[str, float | None] | None:
    """The first sentence of a 10-Q that names an at-the-market / sales-agreement program, says shares were sold or proceeds received and states an amount; else None."""
    import serenity_data_t09a as t09a
    for sentence in re.split(r"(?<=[.;])\s+(?=[A-Z])", plain(raw)):
        if len(sentence) <= 700 and t09a._ATM.search(sentence) and _SOLD.search(sentence) and (m := _MONEY.search(sentence)):
            return sentence[:200], _usd(m[1], m[2])
    return None


def quarterly_atm_sales(recent: Any, cik: int, today: date, facts: Any, get: Any, prev: dict[str, Any] | None = None) -> list[Any] | None:
    """The ATM sales the newest 10-Q (window 135 days) discloses: [filed, sentence|None, amount|None, 'tag'|'text', path|None]; the XBRL tag wins over the text.
    The 10-Q text is not read again for the same document (prev)."""
    row = _newest(recent, ("10-Q",), today, QUARTERLY_WINDOW_DAYS)
    if row is None:
        return None
    tagged = tagged_atm_sales(facts, recent, cik, today)
    if tagged:
        return tagged
    path = rel_path(cik, row[2], row[3])
    old = ((prev or {}).get("atm") or {}).get("q")
    if not path:
        return None
    if old and old[4] == path:
        return old
    hit = atm_sales_sentence(get(EDGAR + path))
    return [row[1], hit[0], hit[1], "text", path] if hit else None


def company_record(recent: Any, cik: int, today: date, get: Any, facts: Any = None, prev: dict[str, Any] | None = None) -> dict[str, Any]:
    """The sealed facts of one company from its submissions `recent` block (get(url) -> bytes opens a filing document under the job's limits; facts is its
    companyfacts document when cached; prev is its last record, so a document already read is not read again)."""
    rec: dict[str, Any] = {}
    ma = ma_filings(recent, cik, today)
    if ma:
        rec["ma"] = ma
    atm = shelf_and_prospectus(recent, cik, today, get, prev)
    if atm.get("p", [0, 0, 0])[2] or tagged_atm_sales(facts, recent, cik, today):   # an ATM prospectus or a tagged ATM concept: the 10-Q is worth reading
        q = quarterly_atm_sales(recent, cik, today, facts, get, prev)
        if q:
            atm["q"] = q
    if atm:
        rec["atm"] = atm
    return rec
