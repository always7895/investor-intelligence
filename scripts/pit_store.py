#!/usr/bin/env python3
from __future__ import annotations
import gzip, json, os, re
from datetime import date, timedelta
from pathlib import Path
from typing import Any
import core_primitives as cp, universe_pit as pit
VERSION, WINDOW_YEARS, REFRESH_DAYS = 2, 6, 7; SCAN_RULES, RECORD_FILE = ("R01_REV_GROWTH_20", "R02_REV_ACCEL_10PP", "R04_RPO_GROWTH_20"), re.compile(r"CIK(\d{10})\.json\.gz")
CONCEPTS = frozenset([("us-gaap", t) for t in "Revenues RevenueFromContractWithCustomerExcludingAssessedTax RevenueFromContractWithCustomerIncludingAssessedTax SalesRevenueNet SalesRevenueGoodsNet GrossProfit CostOfRevenue CostOfGoodsAndServicesSold ResearchAndDevelopmentExpense ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost RevenueRemainingPerformanceObligation WeightedAverageNumberOfDilutedSharesOutstanding BusinessCombinationRevenueOfAcquireeSinceAcquisitionDateActual PaymentsToAcquireBusinessesNetOfCashAcquired BusinessCombinationConsiderationTransferred1 ContractWithCustomerLiability ContractWithCustomerLiabilityCurrent ContractWithCustomerLiabilityNoncurrent DeferredRevenue DeferredRevenueCurrent DeferredRevenueNoncurrent CustomerDepositsCurrent CustomerDepositsNoncurrent InventoryNet AccountsReceivableNetCurrent Liabilities Assets StockholdersEquity StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest NetIncomeLoss ProfitLoss NetCashProvidedByUsedInOperatingActivities PaymentsToAcquirePropertyPlantAndEquipment PaymentsToAcquireProductiveAssets PaymentsForCapitalImprovements PaymentsToAcquireOtherPropertyPlantAndEquipment OperatingIncomeLoss DepreciationDepletionAndAmortization DepreciationAndAmortization DepreciationAmortizationAndAccretionNet IncomeTaxExpenseBenefit IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest CashAndCashEquivalentsAtCarryingValue CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents ShortTermInvestments MarketableSecuritiesCurrent CashCashEquivalentsAndShortTermInvestments Goodwill ShareBasedCompensation AllocatedShareBasedCompensationExpense InterestExpense InterestExpenseNonoperating InterestExpenseDebt LineOfCreditFacilityRemainingBorrowingCapacity LongTermDebt LongTermDebtNoncurrent LongTermDebtCurrent DebtCurrent ShortTermBorrowings ConvertibleNotesPayable ConvertibleDebt ConvertibleDebtNoncurrent SeniorNotes NotesPayable AvailableForSaleSecuritiesDebtSecuritiesCurrent AmortizationOfIntangibleAssets".split()] + [("dei", "EntityCommonStockSharesOutstanding"), ("dei", "EntityPublicFloat")] + [("ifrs-full", t) for t in "Revenue RevenueFromContractsWithCustomers GrossProfit CostOfSales Assets Liabilities Equity EquityAttributableToOwnersOfParent ProfitLoss ProfitLossBeforeTax ProfitLossAttributableToOwnersOfParent ProfitLossFromOperatingActivities CashFlowsFromUsedInOperatingActivities CashFlowsFromUsedInOperatingActivitiesContinuingOperations PurchaseOfPropertyPlantAndEquipment PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities IssuedCapital WeightedAverageShares DepreciationAndAmortisationExpense CashAndCashEquivalents Borrowings NoncurrentPortionOfNoncurrentBondsIssued NoncurrentPortionOfNoncurrentLoansReceived NoncurrentPortionOfNoncurrentNotesAndDebenturesIssued IncomeTaxExpenseContinuingOperations ContractLiabilities CurrentTradeReceivables TradeAndOtherCurrentReceivables Inventories CurrentBorrowingsAndCurrentPortionOfNoncurrentBorrowings ShorttermBorrowings LongtermBorrowings FinanceCosts InterestExpense Goodwill ExpenseFromSharebasedPaymentTransactionsWithEmployees AdjustmentsForSharebasedPayments AmortisationIntangibleAssets".split()])
def compact_facts(facts: dict[str, Any], today: date) -> dict[str, Any]:
    floor, out = (today - timedelta(days=int(365.25 * WINDOW_YEARS))).isoformat(), {}
    for tax, tag in sorted(CONCEPTS):
        if not (node := ((facts.get("facts") or {}).get(tax) or {}).get(tag)): continue
        units = {}
        for unit, rows in (node.get("units") or {}).items():
            first: dict[tuple[str, str], dict[str, Any]] = {}
            for r in rows:
                end, filed = r.get("end"), r.get("filed")
                if not (isinstance(end, str) and isinstance(filed, str) and end >= floor and r.get("val") is not None): continue
                key = (r.get("start") or "", end)
                if key not in first or (filed, str(r.get("val"))) < (first[key]["filed"], str(first[key]["val"])): first[key] = {**({"start": r["start"]} if r.get("start") else {}), "end": end, "val": r["val"], "filed": filed, "form": r.get("form") or ""}
            if first: units[unit] = [first[k] for k in sorted(first)]
        if units: out.setdefault(tax, {})[tag] = {"units": units}
    return {"cik": facts.get("cik"), "facts": out}
def record(facts: dict[str, Any], cik: int, today: date, src_mtime_ns: int | None = None) -> dict[str, Any]:
    compact, floor = compact_facts(facts, today), (today - timedelta(days=int(365.25 * WINDOW_YEARS))).isoformat(); index, rules, capture = [list(x) for i, x in enumerate(pit.filing_index(facts)) if i == 0 or x[0] >= floor], {}, None
    if index:
        try:
            import serenity_rules_r4 as r4
            verdict = r4.evaluate(r4.features(compact, cik, today.isoformat())); rules, capture = {k: v for k, v in verdict["rules"].items() if k in SCAN_RULES}, verdict["capture_score"]
        except (KeyError, TypeError, ValueError, ArithmeticError): pass
    return {"v": VERSION, "cik": cik, "at": today.isoformat(), "m": src_mtime_ns, "i": index, "r": rules, "c": capture, "facts": compact["facts"]}
path = lambda store_dir, cik: store_dir / f"CIK{cik:010d}.json.gz"
def write(store_dir: Path, rec: dict[str, Any]) -> int: target = path(store_dir, rec["cik"]); cp.atomic_write_bytes(target, gzip.compress(json.dumps(rec, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8"), 6, mtime=0), fsync_dir=False); return target.stat().st_size
def read(store_dir: Path, cik: int, *, min_version: int = 1) -> dict[str, Any] | None:
    try: rec = json.loads(gzip.decompress(path(store_dir, cik).read_bytes()).decode("utf-8")); return rec if isinstance(rec, dict) and isinstance(v := rec.get("v"), int) and not isinstance(v, bool) and min_version <= v <= VERSION else None
    except (OSError, ValueError, EOFError, UnicodeError): return None
def listing(store_dir: Path) -> dict[int, float]:
    try: return {int(m.group(1)): e.stat().st_mtime for e in os.scandir(store_dir) if e.is_file() and (m := RECORD_FILE.fullmatch(e.name))}
    except OSError: return {}
scan_all = lambda store_dir: {f"{cik:010d}": {"i": rec["i"], "r": rec["r"], "c": rec["c"], "at": rec["at"]} for cik in listing(store_dir) if (rec := read(store_dir, cik))}
