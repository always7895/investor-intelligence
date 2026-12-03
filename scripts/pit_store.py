#!/usr/bin/env python3
"""v3.5.1-r F5: compact point-in-time (PIT) store of SEC companyfacts, one gzip JSON per CIK, outside the runtime root next to the (evicting) companyfacts cache.

A record is written right after a companyfacts file is fetched (scripts/v345_collect.py `sec_companyfacts`) or from a resident file, so cache eviction no longer shrinks the
universe or the backtest. It keeps, for the concepts the r4 rules and the P1.1 metrics read, the FIRST-filed value of every period (never a later restatement) with its filed date,
in the same shape as a companyfacts document ({"facts": {taxonomy: {tag: {"units": {unit: [rows]}}}}}), so scripts/serenity_rules_r4.py and bottleneck_top20_v3.py read it unchanged.
Besides the facts it holds the filing index (U1) and the r4 KEPT rule verdicts (candidate set), computed once at write time.

shortcut: first-filed values only, so a later restatement is invisible here (PIT by design); a screen on today's restated numbers must read the companyfacts file itself.
"""
from __future__ import annotations

import gzip
import json
import os
import re
import tempfile
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import universe_pit as pit

VERSION = 1
WINDOW_YEARS = 6          # periods ending earlier are dropped: 3y backtest window + the quarters a ratio or a YoY needs before it
REFRESH_DAYS = 7          # a record older than this is refreshed after every missing one
SCAN_RULES = ("R01_REV_GROWTH_20", "R02_REV_ACCEL_10PP", "R04_RPO_GROWTH_20")   # the r4 KEPT fundamental rules (config/serenity-r4-receipt-v1.json)
RECORD_FILE = re.compile(r"CIK(\d{10})\.json\.gz")
CONCEPTS = frozenset(
    [("us-gaap", t) for t in (
        "Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet", "SalesRevenueGoodsNet",   # revenue family
        "GrossProfit", "CostOfRevenue", "CostOfGoodsAndServicesSold",
        "ResearchAndDevelopmentExpense", "ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost",   # R&D ratio for sec_universe
        "RevenueRemainingPerformanceObligation", "WeightedAverageNumberOfDilutedSharesOutstanding", "BusinessCombinationRevenueOfAcquireeSinceAcquisitionDateActual", "PaymentsToAcquireBusinessesNetOfCashAcquired", "BusinessCombinationConsiderationTransferred1",   # v3.5.9 pool quality gate: acquired revenue and M&A cash/consideration
        "ContractWithCustomerLiability", "ContractWithCustomerLiabilityCurrent", "ContractWithCustomerLiabilityNoncurrent",
        "DeferredRevenue", "DeferredRevenueCurrent", "DeferredRevenueNoncurrent", "CustomerDepositsCurrent", "CustomerDepositsNoncurrent",   # prepayments / customer deposits
        "InventoryNet", "AccountsReceivableNetCurrent",   # working-capital & DSO signals
        "Liabilities", "Assets", "StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest", "NetIncomeLoss", "ProfitLoss",
        "NetCashProvidedByUsedInOperatingActivities", "PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets", "PaymentsForCapitalImprovements", "PaymentsToAcquireOtherPropertyPlantAndEquipment",   # CFO and capex
        "OperatingIncomeLoss", "DepreciationDepletionAndAmortization", "DepreciationAndAmortization", "DepreciationAmortizationAndAccretionNet",   # operating income + D&A
        "IncomeTaxExpenseBenefit", "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
        "CashAndCashEquivalentsAtCarryingValue", "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
        "LongTermDebt", "LongTermDebtNoncurrent", "LongTermDebtCurrent", "DebtCurrent", "ShortTermBorrowings")]   # debt
    + [("dei", "EntityCommonStockSharesOutstanding"), ("dei", "EntityPublicFloat")]   # the public float of the annual cover: the PIT eligibility proxy of serenity_rows_r5 (companyfacts carries no string cover tags)
    + [("ifrs-full", t) for t in (
        "Revenue", "RevenueFromContractsWithCustomers", "GrossProfit", "CostOfSales", "Assets", "Liabilities", "Equity", "ProfitLoss", "ProfitLossFromOperatingActivities", "CashFlowsFromUsedInOperatingActivities",
        "PurchaseOfPropertyPlantAndEquipment", "DepreciationAndAmortisationExpense", "CashAndCashEquivalents", "Borrowings", "IncomeTaxExpenseContinuingOperations", "ContractLiabilities", "CurrentTradeReceivables")])


def compact_facts(facts: dict[str, Any], today: date) -> dict[str, Any]:
    """The CONCEPTS of a companyfacts document, periods ending inside the window, first-filed value per (unit, start, end), rows reduced to start/end/val/filed/form."""
    floor = (today - timedelta(days=int(365.25 * WINDOW_YEARS))).isoformat()
    out: dict[str, dict[str, dict[str, Any]]] = {}
    for taxonomy, tag in sorted(CONCEPTS):
        node = ((facts.get("facts") or {}).get(taxonomy) or {}).get(tag)
        if not node:
            continue
        units: dict[str, list[dict[str, Any]]] = {}
        for unit, rows in (node.get("units") or {}).items():
            first: dict[tuple[str, str], dict[str, Any]] = {}
            for r in rows:
                end, filed = r.get("end"), r.get("filed")
                if not (isinstance(end, str) and isinstance(filed, str) and end >= floor and r.get("val") is not None):
                    continue
                key = (r.get("start") or "", end)
                if key not in first or (filed, str(r.get("val"))) < (first[key]["filed"], str(first[key]["val"])):
                    first[key] = {**({"start": r["start"]} if r.get("start") else {}), "end": end, "val": r["val"], "filed": filed, "form": r.get("form") or ""}
            if first:
                units[unit] = [first[k] for k in sorted(first)]
        if units:
            out.setdefault(taxonomy, {})[tag] = {"units": units}
    return {"cik": facts.get("cik"), "facts": out}


def record(facts: dict[str, Any], cik: int, today: date, src_mtime_ns: int | None = None) -> dict[str, Any]:
    """The store record of one companyfacts document: compact facts, filing index (the first filing ever plus the window), r4 KEPT verdicts and capture score."""
    compact = compact_facts(facts, today)
    index = pit.filing_index(facts)
    floor = (today - timedelta(days=int(365.25 * WINDOW_YEARS))).isoformat()
    index = [list(x) for i, x in enumerate(index) if i == 0 or x[0] >= floor]
    rules, capture = {}, None
    if index:
        try:
            import serenity_rules_r4 as r4
            verdict = r4.evaluate(r4.features(compact, cik, today.isoformat()))
            rules, capture = {k: v for k, v in verdict["rules"].items() if k in SCAN_RULES}, verdict["capture_score"]
        except (KeyError, TypeError, ValueError, ArithmeticError):
            pass   # no revenue basis: the rules stay empty (neutral); the filing index still counts
    return {"v": VERSION, "cik": cik, "at": today.isoformat(), "m": src_mtime_ns, "i": index, "r": rules, "c": capture, "facts": compact["facts"]}


def path(store_dir: Path, cik: int) -> Path:
    return store_dir / f"CIK{cik:010d}.json.gz"


def write(store_dir: Path, rec: dict[str, Any]) -> int:
    """Atomic gzip write; returns the bytes on disk."""
    store_dir.mkdir(parents=True, exist_ok=True)
    target = path(store_dir, rec["cik"])
    fd, tmp = tempfile.mkstemp(prefix=target.name + ".", suffix=".tmp", dir=str(store_dir))
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(gzip.compress(json.dumps(rec, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8"), 6, mtime=0))
        os.replace(tmp, target)
    except Exception:
        Path(tmp).unlink(missing_ok=True)
        raise
    return target.stat().st_size


def read(store_dir: Path, cik: int) -> dict[str, Any] | None:
    try:
        rec = json.loads(gzip.decompress(path(store_dir, cik).read_bytes()).decode("utf-8"))
        return rec if isinstance(rec, dict) and rec.get("v") == VERSION else None
    except (OSError, ValueError, EOFError, UnicodeError):
        return None


def listing(store_dir: Path) -> dict[int, float]:
    """{cik: record mtime (epoch seconds)} of the records on disk."""
    try:
        return {int(m.group(1)): e.stat().st_mtime for e in os.scandir(store_dir) if e.is_file() and (m := RECORD_FILE.fullmatch(e.name))}
    except OSError:
        return {}


def scan_all(store_dir: Path) -> dict[str, dict[str, Any]]:
    """{10-digit cik: {"i", "r", "c"}} of every record: what the universe builder reads (the facts stay on disk)."""
    out = {}
    for cik in listing(store_dir):
        rec = read(store_dir, cik)
        if rec:
            out[f"{cik:010d}"] = {"i": rec["i"], "r": rec["r"], "c": rec["c"], "at": rec["at"]}
    return out
