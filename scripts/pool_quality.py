#!/usr/bin/env python3
"""v3.5.9 quality gates of the dynamic pool (config/dynamic-pool-v1.json `quality`). Filters only: a name that fails is not eligible, the score is never changed.

Each check reads the same quarter series the r4 score reads (bottleneck_top20_v3._quarter_series), so the gate and the score can never disagree about a period.
"""
from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Any

import bottleneck_top20_v3 as top
import sec_universe_t11a as t11

ACQUIREE_TAG = ("us-gaap", "BusinessCombinationRevenueOfAcquireeSinceAcquisitionDateActual")
ACQ_SPEND_TAGS = (
    ("us-gaap", "PaymentsToAcquireBusinessesNetOfCashAcquired"),
    ("us-gaap", "BusinessCombinationConsiderationTransferred1"),
)
NI_TAGS = [("us-gaap", "NetIncomeLoss"), ("ifrs-full", "ProfitLoss")]
OI_TAGS = [("us-gaap", "OperatingIncomeLoss"), ("ifrs-full", "ProfitLossFromOperatingActivities")]
CFO_TAGS = [("us-gaap", "NetCashProvidedByUsedInOperatingActivities"), ("ifrs-full", "CashFlowsFromUsedInOperatingActivities")]
CAPEX_TAGS = [
    ("us-gaap", "PaymentsToAcquirePropertyPlantAndEquipment"),
    ("ifrs-full", "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities"),
]
CASH_TAGS = [
    ("us-gaap", "CashAndCashEquivalentsAtCarryingValue"),
    ("us-gaap", "CashCashEquivalentsAndShortTermInvestments"),
    ("ifrs-full", "CashAndCashEquivalents"),
]
AR_TAGS = [("us-gaap", "AccountsReceivableNetCurrent"), ("ifrs-full", "TradeAndOtherCurrentReceivables")]
INV_TAGS = [("us-gaap", "InventoryNet"), ("ifrs-full", "Inventories")]
QUALITY_TAGS = (
    tuple(top.REVENUE_TAGS)
    + tuple(top.GROSS_TAGS)
    + tuple(NI_TAGS)
    + (ACQUIREE_TAG,)
    + ACQ_SPEND_TAGS
    + tuple(OI_TAGS)
    + tuple(CFO_TAGS)
    + tuple(CAPEX_TAGS)
    + tuple(CASH_TAGS)
    + tuple(AR_TAGS)
    + tuple(INV_TAGS)
)


def _days(row: dict[str, Any]) -> int:
    return (date.fromisoformat(row["end"]) - date.fromisoformat(row["start"])).days


def _near(series: dict[str, dict[str, Any]], end: str, back_days: int) -> dict[str, Any] | None:
    return top._near(series, end, back_days)


def period_consistent(series: dict[str, dict[str, Any]], end: str, q: dict[str, Any]) -> bool:
    """The quarter ending `end` and its year-ago comparator are both 3-month periods of about the same length."""
    now, ago = series.get(end), _near(series, end, 365)
    if not now or not ago:
        return False
    lo, hi = q["period_days_min"], q["period_days_max"]
    a, b = _days(now), _days(ago)
    return lo <= a <= hi and lo <= b <= hi and abs(a - b) <= q["period_days_max_gap"]


def _ttm(series: dict[str, dict[str, Any]], upto: str | None = None) -> float | None:
    ends = sorted(e for e in series if upto is None or e <= upto)[-4:]
    return sum(series[e]["val"] for e in ends) if len(ends) == 4 else None


def revenue_increase(series: dict[str, dict[str, Any]], end: str) -> float | None:
    """Trailing-four-quarter revenue now minus the same window a year earlier; None without eight quarters."""
    prior_end = _near(series, end, 365)
    now, ago = _ttm(series, end), _ttm(series, prior_end["end"]) if prior_end else None
    return None if now is None or ago is None else now - ago


def acquired_revenue(facts: dict[str, Any], end: str, day: date, q: dict[str, Any], unit: str = "USD") -> float | None:
    """Largest revenue of an acquiree since its acquisition date reported for a period ending in the last 4 quarters (filed on or before `day`); None when never reported."""
    floor = (date.fromisoformat(end) - timedelta(days=q["acquisition_window_days"])).isoformat()
    node = (facts.get("facts") or {}).get(ACQUIREE_TAG[0], {}).get(ACQUIREE_TAG[1], {})
    rows = (node.get("units") or {}).get(unit) or []
    vals = [r["val"] for r in rows
            if isinstance(r.get("val"), (int, float)) and floor <= str(r.get("end", "")) <= end and str(r.get("filed", "9")) <= day.isoformat()]
    return max(vals) if vals else None


def acquisition_spend(facts: dict[str, Any], end: str, day: date, q: dict[str, Any], unit: str = "USD") -> float | None:
    """Largest cash/transferred M&A spend reported for a period ending in the last 4 quarters (filed on or before `day`); None when absent."""
    floor = (date.fromisoformat(end) - timedelta(days=q["acquisition_window_days"])).isoformat()
    vals = []
    for tax, tag in ACQ_SPEND_TAGS:
        node = (facts.get("facts") or {}).get(tax, {}).get(tag, {})
        for r in (node.get("units") or {}).get(unit) or []:
            if isinstance(r.get("val"), (int, float)) and floor <= str(r.get("end", "")) <= end and str(r.get("filed", "9")) <= day.isoformat():
                vals.append(r["val"])
    return max(vals) if vals else None


def has_item_2_01(k8: list[list[Any]] | None, end: str, day: date, q: dict[str, Any]) -> bool:
    floor = (date.fromisoformat(end) - timedelta(days=q["acquisition_window_days"])).isoformat()
    return any("2.01" in str(row[1]).split(",") and floor <= str(row[0]) <= day.isoformat() for row in (k8 or []))


def check_filing_killers(
    k8: list[list[Any]] | None,
    filing_rec: dict[str, Any] | None,
    day: date,
    cfg: dict[str, Any],
) -> tuple[str | None, list[str]]:
    """Evaluate PIT SEC filing thesis killers (8-K 1.03/2.04/3.01/4.02, NT late filings, delisting forms, toxic financing) and red-flag warnings (8-K 4.01 auditor change, 2.06 impairment)."""
    gate = cfg.get("gates") or {}
    window = int(gate.get("killer_window_days", 365))
    d_iso = day.isoformat()
    floor = (day - timedelta(days=window)).isoformat()
    killer_items = set(gate.get("k8_killer_items") or ("1.03", "2.04", "3.01", "4.02"))
    warn_items = set(gate.get("k8_warning_items") or ("4.01", "2.06"))
    warnings: list[str] = []

    for row in k8 or ():
        if not isinstance(row, (list, tuple)) or len(row) < 2:
            continue
        filed = str(row[0])
        if len(filed) != 10 or not (floor <= filed <= d_iso):
            continue
        items = [i.strip() for i in str(row[1]).split(",") if i.strip()]
        for item in items:
            if item in killer_items:
                return f"THESIS_KILLER_8K_{item.replace('.', '_')}", warnings
            if item == "4.01" and item in warn_items and "AUDITOR_CHANGE_8K_401" not in warnings:
                warnings.append("AUDITOR_CHANGE_8K_401")
            elif item == "2.06" and item in warn_items and "IMPAIRMENT_8K_206" not in warnings:
                warnings.append("IMPAIRMENT_8K_206")

    rec = filing_rec if isinstance(filing_rec, dict) else {}
    for row in rec.get("kl") or ():
        if not isinstance(row, (list, tuple)) or len(row) < 2:
            continue
        code, filed = str(row[0]), str(row[1])
        if not (floor <= filed <= d_iso):
            continue
        if code == "DELISTING_OR_DEREGISTRATION" and gate.get("block_delisting_forms", True):
            return "DELISTING_OR_DEREGISTRATION", warnings
        if code == "LATE_FILING_NOTICE" and gate.get("block_late_filings", True):
            return "LATE_FILING_NOTICE", warnings
        if code in ("BANKRUPTCY", "DEBT_ACCELERATION", "LISTING_DEFICIENCY", "NON_RELIANCE_ON_FINANCIALS"):
            return f"THESIS_KILLER_{code}", warnings

    if gate.get("block_toxic_financing", True):
        tx = ((rec.get("atm") or {}).get("tx")) if isinstance(rec.get("atm"), dict) else None
        if isinstance(tx, (list, tuple)) and len(tx) >= 3 and floor <= str(tx[0]) <= d_iso and tx[2]:
            return "TOXIC_FINANCING", warnings

    return None, warnings


def _pos_finite(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v > 0


def _instant_yoy(rows: list[dict[str, Any]], end: str) -> float | None:
    if len(rows) < 2:
        return None
    try:
        end_dt = date.fromisoformat(end)
    except ValueError:
        return None
    cur = None
    for r in reversed(rows):
        try:
            if abs((date.fromisoformat(str(r["end"])) - end_dt).days) <= 15:
                cur = r
                break
        except (KeyError, ValueError):
            continue
    if not cur or not _pos_finite(cur.get("val")):
        return None
    cur_dt = date.fromisoformat(str(cur["end"]))
    prior = []
    for r in rows:
        try:
            if abs((cur_dt - date.fromisoformat(str(r["end"]))).days - 365) <= 20 and _pos_finite(r.get("val")):
                prior.append(r)
        except (KeyError, ValueError):
            continue
    if not prior:
        return None
    return cur["val"] / prior[-1]["val"] - 1.0


def _latest_instant_near(rows: list[dict[str, Any]], end: str) -> float | None:
    if not rows:
        return None
    try:
        end_dt = date.fromisoformat(end)
    except ValueError:
        return None
    near = []
    for r in rows:
        try:
            v = r.get("val")
            if -15 <= (end_dt - date.fromisoformat(str(r["end"]))).days <= 120 and isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v):
                near.append(r)
        except (KeyError, ValueError):
            continue
    return float(near[-1]["val"]) if near else None


def _facts_for_unit(pit: dict[str, Any], target_unit: str | None) -> dict[str, Any]:
    """Return a unit-filtered view of `pit` when `target_unit` is specified so dual-currency 20-F XBRL tags never mix currencies."""
    if not target_unit:
        return pit
    out_facts: dict[str, Any] = {}
    for tax, concepts in ((pit.get("facts") or {}).items()):
        sub_c: dict[str, Any] = {}
        for name, body in (concepts or {}).items():
            units = (body or {}).get("units") or {}
            if target_unit in units:
                sub_c[name] = {**body, "units": {target_unit: units[target_unit]}}
        if sub_c:
            out_facts[tax] = sub_c
    return {**pit, "facts": out_facts}


def check(
    facts: dict[str, Any],
    metrics: dict[str, Any],
    k8: list[list[Any]] | None,
    day: date,
    cfg: dict[str, Any],
    acq_facts: Any = None,
    *,
    rev_series: dict[str, dict[str, Any]] | None = None,
    fx_rates: dict[str, float] | None = None,
    filing_rec: dict[str, Any] | None = None,
    sic: str | None = None,
    has_verified_layer: bool = False,
) -> tuple[str | None, list[str]]:
    """(first failed gate or None, flags). `metrics` is sec_universe_t11a.facts_metrics; `acq_facts` (a document or a loader) is the bulk companyfacts document when it is on disk."""
    q = cfg["quality"]
    flags: list[str] = []
    if sic and not has_verified_layer:
        sic_s = str(sic).strip()
        if sic_s in set(q.get("excluded_shell_sics") or ()):
            return "SHELL_OR_SPAC_SIC", flags
        if sic_s in set(q.get("non_operating_financial_sics") or ()):
            return "NON_OPERATING_FINANCIAL_SIC", flags
    killer, warn_flags = check_filing_killers(k8, filing_rec, day, cfg)
    if killer:
        return killer, flags
    pit = t11.pit_facts_for(facts, day.isoformat(), QUALITY_TAGS)
    series = rev_series if rev_series is not None else top._quarter_series(pit, top.REVENUE_TAGS)[1]
    end = metrics["quarter_end"]
    unit = (series.get(end) or {}).get("unit")
    fx_rate = 1.0
    if unit is not None and unit != "USD":
        rate = (fx_rates or {}).get(unit)
        if not (isinstance(rate, (int, float)) and not isinstance(rate, bool) and math.isfinite(rate) and rate > 0):
            return "REVENUE_UNIT_NON_USD", flags
        fx_rate = float(rate)
    ttm = metrics.get("revenue_ttm")
    ttm_usd = None if ttm is None else ttm * fx_rate
    if ttm_usd is None or ttm_usd < q["revenue_ttm_min_usd"]:
        return "REVENUE_TTM_BELOW_MIN", flags
    prev = metrics.get("revenue_yoy_prev")
    if metrics.get("revenue_yoy") is None or prev is None or metrics["revenue_yoy"] < q["yoy_confirm_min"] or prev < q["yoy_confirm_min"]:
        return "YOY_NOT_CONFIRMED_2Q", flags
    if not period_consistent(series, end, q):
        return "PERIOD_LENGTH_MISMATCH", flags
    pit_unit = _facts_for_unit(pit, unit)
    gp_ttm: float | None = None
    for tags, limit, reason, is_gp in (
        (NI_TAGS, q["net_income_to_revenue_max"], "REVENUE_CONCEPT_PARTIAL", False),
        (top.GROSS_TAGS, q["gross_profit_to_revenue_max"], "REVENUE_CONCEPT_PARTIAL", True),
    ):
        _, other = top._quarter_series(pit_unit, tags)
        value = _ttm(other, end)
        if is_gp:
            gp_ttm = value
        if value is not None and value > limit * ttm:
            return reason, flags
    if gp_ttm is not None and gp_ttm * fx_rate <= float(q.get("gross_profit_min_usd", 0.0)):
        return "GROSS_PROFIT_NONPOSITIVE", flags
    gm_chg = metrics.get("gross_margin_change")
    if gm_chg is not None and gm_chg <= float(q.get("gross_margin_collapse_max", -0.10)):
        return "SEVERE_MARGIN_COLLAPSE", flags
    acq_doc = (acq_facts() if callable(acq_facts) else acq_facts) or pit
    acq_unit = unit or "USD"
    acquired = acquired_revenue(acq_doc, end, day, q, acq_unit)
    increase = revenue_increase(series, end)
    if acquired is not None and increase is not None and increase > 0 and acquired / increase > q["acquisition_share_max"]:
        return "ACQUISITION_DRIVEN", flags
    ends = sorted(e for e in series if e <= end)[-5:]
    if any(series[a]["val"] > 0 and series[b]["val"] / series[a]["val"] - 1 >= q["step_change_qoq"] for a, b in zip(ends, ends[1:])):
        flags.append("REVENUE_STEP_CHANGE")   # a quarter-on-quarter jump of 40 % or more in the last 4 quarters: the shape of a consolidation or a one-off; shown, not a gate
    spend = acquisition_spend(acq_doc, end, day, q, acq_unit) if acquired is None else None
    spend_ratio = q.get("acquisition_spend_ttm_ratio", 0.1)
    if acquired is None and (has_item_2_01(k8, end, day, q) or (spend is not None and ttm > 0 and spend > spend_ratio * ttm)):
        flags.append("ACQUISITION_UNQUANTIFIED")
    elif acquired is None and not k8:
        flags.append("ACQUISITION_UNKNOWN")   # neither an acquiree figure nor the 8-K list is on hand: shown, never read as clean
    # Serenity 100x operating-leverage, solvency & falsifier checks (PIT SEC facts only).
    if gm_chg is not None and gm_chg <= float(q.get("gross_margin_contract_flag", -0.03)):
        flags.append("GROSS_MARGIN_CONTRACTING")
    _, oi_series = top._quarter_series(pit_unit, OI_TAGS)
    oi_ttm = _ttm(oi_series, end) if oi_series else None
    _, cfo_series = top._quarter_series(pit_unit, CFO_TAGS)
    cfo_ttm = _ttm(cfo_series, end) if cfo_series else None
    if oi_ttm is not None and oi_ttm < 0 and cfo_ttm is not None and cfo_ttm < 0:
        _, cash_rows = top._instant_series(pit_unit, CASH_TAGS)
        cash_val = _latest_instant_near(cash_rows, end)
        if cash_val is not None and cash_val >= 0:
            runway_q = 4.0 * cash_val / abs(cfo_ttm)
            if runway_q < float(q.get("funding_runway_min_quarters", 4.0)):
                return "FUNDING_RUNWAY_CRITICAL", flags
    if oi_ttm is not None:
        prior_end_row = _near(series, end, 365)
        prior_rev = _ttm(series, prior_end_row["end"]) if prior_end_row else None
        prior_oi = _ttm(oi_series, prior_end_row["end"]) if prior_end_row else None
        if oi_ttm > 0 and ttm > 0 and (metrics.get("revenue_yoy") or 0.0) >= 0.20 and prior_rev and prior_rev > 0 and prior_oi is not None:
            if prior_oi <= 0 or (oi_ttm / ttm - prior_oi / prior_rev) >= 0.01:
                flags.append("OPERATING_LEVERAGE_CONFIRMED")
        if oi_ttm > 0 and cfo_ttm is not None and cfo_ttm < 0:
            flags.append("CASH_CONVERSION_WEAK")
    if cfo_ttm is not None and cfo_ttm > 0:
        _, capex_series = top._quarter_series(pit_unit, CAPEX_TAGS)
        capex_ttm = _ttm(capex_series, end) if capex_series else None
        if capex_ttm is not None and (cfo_ttm - abs(capex_ttm)) > 0:
            flags.append("FCF_POSITIVE_CONFIRMED")
    if metrics.get("rpo_yoy") is not None and metrics["rpo_yoy"] >= 0.20:
        flags.append("PREPAYMENT_RPO_CONFIRMED")
    if metrics.get("revenue_yoy") is not None:
        _, ar_rows = top._instant_series(pit_unit, AR_TAGS)
        ar_yoy = _instant_yoy(ar_rows, end)
        if ar_yoy is not None and ar_yoy > metrics["revenue_yoy"] + float(q.get("receivables_outpacing_gap", 0.25)):
            flags.append("RECEIVABLES_OUTPACING_REVENUE")
        _, inv_rows = top._instant_series(pit_unit, INV_TAGS)
        inv_yoy = _instant_yoy(inv_rows, end)
        if inv_yoy is not None and inv_yoy > metrics["revenue_yoy"] + float(q.get("inventory_outpacing_gap", 0.25)):
            flags.append("INVENTORY_OUTPACING_REVENUE")
    for wf in warn_flags:
        if wf not in flags:
            flags.append(wf)
    return None, flags
