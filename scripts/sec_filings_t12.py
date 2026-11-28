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

MA_WINDOW_DAYS = 30        # the same window as corporate_actions.discover_filings
MA_PER_NAME = 2


def rel_path(cik: int, accession: str, document: str) -> str | None:
    """'cik/accession18/document' of one EDGAR document, or None when any part is not what EDGAR serves."""
    doc, acc = str(document).rsplit("/", 1)[-1], str(accession).replace("-", "")
    return f"{int(cik)}/{acc}/{doc}" if re.fullmatch(r"\d{18}", acc) and re.fullmatch(r"[A-Za-z0-9_.-]{1,120}", doc) else None


def ma_filings(recent: Any, cik: int, today: date, days: int = MA_WINDOW_DAYS) -> list[list[str]]:
    """[[form, filed, path]] of the newest merger forms (425, DEFM14A, PREM14A, S-4, SC TO-T, SC 14D9) in the window; [] when there is none."""
    rows = sorted(ca.merger_rows(recent, today, days), key=lambda r: r[1], reverse=True)
    out = [[form, filed, path] for form, filed, accession, primary in rows if (path := rel_path(cik, accession, primary))]
    return out[:MA_PER_NAME]


def company_record(recent: Any, cik: int, today: date, get: Any) -> dict[str, Any]:
    """The sealed facts of one company from its submissions `recent` block (get(url) -> bytes opens a filing document under the job's limits)."""
    rec: dict[str, Any] = {}
    ma = ma_filings(recent, cik, today)
    if ma:
        rec["ma"] = ma
    return rec
