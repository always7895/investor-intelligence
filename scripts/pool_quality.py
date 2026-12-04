#!/usr/bin/env python3
"""v3.5.9 quality gates of the dynamic pool (config/dynamic-pool-v1.json `quality`)."""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any
import bottleneck_top20_v3 as top, core_primitives as cp, sec_universe_t11a as t11

ACQUIREE_TAG = ("us-gaap", "BusinessCombinationRevenueOfAcquireeSinceAcquisitionDateActual")
ACQ_SPEND_TAGS = (("us-gaap", "PaymentsToAcquireBusinessesNetOfCashAcquired"), ("us-gaap", "BusinessCombinationConsiderationTransferred1"))
NI_TAGS = [("us-gaap", "NetIncomeLoss"), ("ifrs-full", "ProfitLoss")]
OI_TAGS = [("us-gaap", "OperatingIncomeLoss"), ("ifrs-full", "ProfitLossFromOperatingActivities")]
CFO_TAGS = [("us-gaap", "NetCashProvidedByUsedInOperatingActivities"), ("ifrs-full", "CashFlowsFromUsedInOperatingActivities")]
CAPEX_TAGS = [("us-gaap", "PaymentsToAcquirePropertyPlantAndEquipment"), ("ifrs-full", "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities")]
CASH_TAGS = [("us-gaap", "CashAndCashEquivalentsAtCarryingValue"), ("us-gaap", "CashCashEquivalentsAndShortTermInvestments"), ("ifrs-full", "CashAndCashEquivalents")]
AR_TAGS = [("us-gaap", "AccountsReceivableNetCurrent"), ("ifrs-full", "TradeAndOtherCurrentReceivables")]
INV_TAGS = [("us-gaap", "InventoryNet"), ("ifrs-full", "Inventories")]
QUALITY_TAGS = tuple(top.REVENUE_TAGS) + tuple(top.GROSS_TAGS) + tuple(NI_TAGS) + (ACQUIREE_TAG,) + ACQ_SPEND_TAGS + tuple(OI_TAGS) + tuple(CFO_TAGS) + tuple(CAPEX_TAGS) + tuple(CASH_TAGS) + tuple(AR_TAGS) + tuple(INV_TAGS)

def _days(row: dict[str, Any]) -> int: return (date.fromisoformat(row["end"]) - date.fromisoformat(row["start"])).days
def _near(series: dict[str, dict[str, Any]], end: str, back_days: int) -> dict[str, Any] | None: return top._near(series, end, back_days)

def period_consistent(series: dict[str, dict[str, Any]], end: str, q: dict[str, Any]) -> bool:
    """The quarter ending `end` and its year-ago comparator are both 3-month periods of about the same length."""
    now, ago = series.get(end), _near(series, end, 365)
    if not now or not ago: return False
    lo, hi, a, b = q["period_days_min"], q["period_days_max"], _days(now), _days(ago)
    return lo <= a <= hi and lo <= b <= hi and abs(a - b) <= q["period_days_max_gap"]

def _ttm(series: dict[str, dict[str, Any]], upto: str | None = None) -> float | None:
    ends = sorted(e for e in series if upto is None or e <= upto)[-4:]
    return sum(series[e]["val"] for e in ends) if len(ends) == 4 else None

def revenue_increase(series: dict[str, dict[str, Any]], end: str) -> float | None:
    """Trailing-four-quarter revenue now minus the same window a year earlier; None without eight quarters."""
    prior_end = _near(series, end, 365)
    now, ago = _ttm(series, end), _ttm(series, prior_end["end"]) if prior_end else None
    return None if now is None or ago is None else now - ago

def _max_fact_val(facts: dict[str, Any], tags: tuple[tuple[str, str], ...], end: str, day: date, q: dict[str, Any], unit: str) -> float | None:
    floor = (date.fromisoformat(end) - timedelta(days=q["acquisition_window_days"])).isoformat()
    vals = [r["val"] for tax, tag in tags for r in ((facts.get("facts") or {}).get(tax, {}).get(tag, {}).get("units") or {}).get(unit) or []
            if isinstance(r.get("val"), (int, float)) and floor <= str(r.get("end", "")) <= end and str(r.get("filed", "9")) <= day.isoformat()]
    return max(vals) if vals else None

def acquired_revenue(facts: dict[str, Any], end: str, day: date, q: dict[str, Any], unit: str = "USD") -> float | None:
    return _max_fact_val(facts, (ACQUIREE_TAG,), end, day, q, unit)

def acquisition_spend(facts: dict[str, Any], end: str, day: date, q: dict[str, Any], unit: str = "USD") -> float | None:
    return _max_fact_val(facts, ACQ_SPEND_TAGS, end, day, q, unit)

def has_item_2_01(k8: list[list[Any]] | None, end: str, day: date, q: dict[str, Any]) -> bool:
    floor = (date.fromisoformat(end) - timedelta(days=q["acquisition_window_days"])).isoformat()
    return any("2.01" in str(row[1]).split(",") and floor <= str(row[0]) <= day.isoformat() for row in (k8 or []))

def check_filing_killers(k8: list[list[Any]] | None, filing_rec: dict[str, Any] | None, day: date, cfg: dict[str, Any]) -> tuple[str | None, list[str]]:
    """Evaluate PIT SEC filing thesis killers and red-flag warnings."""
    gate = cfg.get("gates") or {}
    d_iso, floor = day.isoformat(), (day - timedelta(days=int(gate.get("killer_window_days", 365)))).isoformat()
    killers = set(gate.get("k8_killer_items") or ("1.03", "2.04", "3.01", "4.02"))
    warns = set(gate.get("k8_warning_items") or ("4.01", "2.06"))
    warnings: list[str] = []
    for row in k8 or ():
        if not isinstance(row, (list, tuple)) or len(row) < 2 or len(filed := str(row[0])) != 10 or not (floor <= filed <= d_iso): continue
        for item in (i.strip() for i in str(row[1]).split(",") if i.strip()):
            if item in killers: return f"THESIS_KILLER_8K_{item.replace('.', '_')}", warnings
            for code, flag in (("4.01", "AUDITOR_CHANGE_8K_401"), ("2.06", "IMPAIRMENT_8K_206")):
                if item == code and item in warns and flag not in warnings: warnings.append(flag)
    rec = filing_rec if isinstance(filing_rec, dict) else {}
    for row in rec.get("kl") or ():
        if not isinstance(row, (list, tuple)) or len(row) < 2 or not (floor <= str(row[1]) <= d_iso): continue
        code = str(row[0])
        if code == "DELISTING_OR_DEREGISTRATION" and gate.get("block_delisting_forms", True): return "DELISTING_OR_DEREGISTRATION", warnings
        if code == "LATE_FILING_NOTICE" and gate.get("block_late_filings", True): return "LATE_FILING_NOTICE", warnings
        if code in ("BANKRUPTCY", "DEBT_ACCELERATION", "LISTING_DEFICIENCY", "NON_RELIANCE_ON_FINANCIALS"): return f"THESIS_KILLER_{code}", warnings
    if gate.get("block_toxic_financing", True):
        tx = (rec.get("atm") or {}).get("tx") if isinstance(rec.get("atm"), dict) else None
        if isinstance(tx, (list, tuple)) and len(tx) >= 3 and floor <= str(tx[0]) <= d_iso and tx[2]: return "TOXIC_FINANCING", warnings
    return None, warnings

def _instant_yoy(rows: list[dict[str, Any]], end: str) -> float | None:
    if len(rows) < 2 or (end_dt := cp.parse_iso_day(end)) is None: return None
    cur = next((r for r in reversed(rows) if (d := cp.parse_iso_day(r.get("end"))) is not None and abs((d - end_dt).days) <= 15), None)
    if not cur or cp.pos_float(cur.get("val")) is None: return None
    cur_dt = date.fromisoformat(cur["end"])
    prior = [r for r in rows if (d := cp.parse_iso_day(r.get("end"))) is not None and abs((cur_dt - d).days - 365) <= 20 and cp.pos_float(r.get("val")) is not None]
    return (cur["val"] / prior[-1]["val"] - 1.0) if prior else None

def _latest_instant_near(rows: list[dict[str, Any]], end: str) -> float | None:
    if not rows or (end_dt := cp.parse_iso_day(end)) is None: return None
    near = [r for r in rows if (d := cp.parse_iso_day(r.get("end"))) is not None and -15 <= (end_dt - d).days <= 120 and cp.finite_float(r.get("val")) is not None]
    return float(near[-1]["val"]) if near else None

def _facts_for_unit(pit: dict[str, Any], target_unit: str | None) -> dict[str, Any]:
    if not target_unit: return pit
    out = {}
    for tax, concepts in (pit.get("facts") or {}).items():
        sub = {n: {**b, "units": {target_unit: u[target_unit]}} for n, b in (concepts or {}).items() if target_unit in (u := (b or {}).get("units") or {})}
        if sub: out[tax] = sub
    return {**pit, "facts": out}

def check(facts: dict[str, Any], metrics: dict[str, Any], k8: list[list[Any]] | None, day: date, cfg: dict[str, Any],
          acq_facts: Any = None, *, rev_series: dict[str, dict[str, Any]] | None = None, fx_rates: dict[str, float] | None = None,
          filing_rec: dict[str, Any] | None = None, sic: str | None = None, has_verified_layer: bool = False) -> tuple[str | None, list[str]]:
    """(first failed gate or None, flags). `metrics` is sec_universe_t11a.facts_metrics."""
    q, flags = cfg["quality"], []
    if sic and not has_verified_layer:
        sic_s = str(sic).strip()
        for key, code in (("excluded_shell_sics", "SHELL_OR_SPAC_SIC"), ("non_operating_financial_sics", "NON_OPERATING_FINANCIAL_SIC")):
            if sic_s in set(q.get(key) or ()): return code, flags
    killer, warn_flags = check_filing_killers(k8, filing_rec, day, cfg)
    if killer: return killer, flags
    pit = t11.pit_facts_for(facts, day.isoformat(), QUALITY_TAGS)
    series = rev_series if rev_series is not None else top._quarter_series(pit, top.REVENUE_TAGS)[1]
    end = metrics["quarter_end"]; unit = (series.get(end) or {}).get("unit"); fx_rate = 1.0
    if unit is not None and unit != "USD":
        if (rate := cp.pos_float((fx_rates or {}).get(unit))) is None: return "REVENUE_UNIT_NON_USD", flags
        fx_rate = rate
    ttm = metrics.get("revenue_ttm")
    if ttm is None or ttm * fx_rate < q["revenue_ttm_min_usd"]: return "REVENUE_TTM_BELOW_MIN", flags
    rev_yoy, prev = metrics.get("revenue_yoy"), metrics.get("revenue_yoy_prev")
    if rev_yoy is None or prev is None or rev_yoy < q["yoy_confirm_min"] or prev < q["yoy_confirm_min"]: return "YOY_NOT_CONFIRMED_2Q", flags
    if not period_consistent(series, end, q): return "PERIOD_LENGTH_MISMATCH", flags
    pit_unit, gp_ttm = _facts_for_unit(pit, unit), None
    for tags, limit, is_gp in ((NI_TAGS, q["net_income_to_revenue_max"], False), (top.GROSS_TAGS, q["gross_profit_to_revenue_max"], True)):
        val = _ttm(top._quarter_series(pit_unit, tags)[1], end)
        if is_gp: gp_ttm = val
        if val is not None and val > limit * ttm: return "REVENUE_CONCEPT_PARTIAL", flags
    if gp_ttm is not None and gp_ttm * fx_rate <= float(q.get("gross_profit_min_usd", 0.0)): return "GROSS_PROFIT_NONPOSITIVE", flags
    if (gm_chg := metrics.get("gross_margin_change")) is not None and gm_chg <= float(q.get("gross_margin_collapse_max", -0.10)): return "SEVERE_MARGIN_COLLAPSE", flags
    acq_doc, acq_unit = (acq_facts() if callable(acq_facts) else acq_facts) or pit, unit or "USD"
    acquired, inc = acquired_revenue(acq_doc, end, day, q, acq_unit), revenue_increase(series, end)
    if acquired is not None and inc is not None and inc > 0 and acquired / inc > q["acquisition_share_max"]: return "ACQUISITION_DRIVEN", flags
    ends = sorted(e for e in series if e <= end)[-5:]
    if any(series[a]["val"] > 0 and series[b]["val"] / series[a]["val"] - 1 >= q["step_change_qoq"] for a, b in zip(ends, ends[1:])): flags.append("REVENUE_STEP_CHANGE")
    spend = acquisition_spend(acq_doc, end, day, q, acq_unit) if acquired is None else None
    if acquired is None and (has_item_2_01(k8, end, day, q) or (spend is not None and ttm > 0 and spend > q.get("acquisition_spend_ttm_ratio", 0.1) * ttm)): flags.append("ACQUISITION_UNQUANTIFIED")
    elif acquired is None and not k8: flags.append("ACQUISITION_UNKNOWN")
    if gm_chg is not None and gm_chg <= float(q.get("gross_margin_contract_flag", -0.03)): flags.append("GROSS_MARGIN_CONTRACTING")
    oi_s, cfo_s = top._quarter_series(pit_unit, OI_TAGS)[1], top._quarter_series(pit_unit, CFO_TAGS)[1]
    oi_ttm, cfo_ttm = _ttm(oi_s, end) if oi_s else None, _ttm(cfo_s, end) if cfo_s else None
    if oi_ttm is not None and oi_ttm < 0 and cfo_ttm is not None and cfo_ttm < 0:
        if (cv := _latest_instant_near(top._instant_series(pit_unit, CASH_TAGS)[1], end)) is not None and cv >= 0 and 4.0 * cv / abs(cfo_ttm) < float(q.get("funding_runway_min_quarters", 4.0)):
            return "FUNDING_RUNWAY_CRITICAL", flags
    if oi_ttm is not None:
        pe = _near(series, end, 365)
        pr, po = (_ttm(series, pe["end"]), _ttm(oi_s, pe["end"])) if pe else (None, None)
        if oi_ttm > 0 and ttm > 0 and (rev_yoy or 0.0) >= 0.20 and pr and pr > 0 and po is not None and (po <= 0 or oi_ttm / ttm - po / pr >= 0.01):
            flags.append("OPERATING_LEVERAGE_CONFIRMED")
        if oi_ttm > 0 and cfo_ttm is not None and cfo_ttm < 0: flags.append("CASH_CONVERSION_WEAK")
    if cfo_ttm is not None and cfo_ttm > 0 and (cap_s := top._quarter_series(pit_unit, CAPEX_TAGS)[1]):
        if (cap := _ttm(cap_s, end)) is not None and cfo_ttm - abs(cap) > 0: flags.append("FCF_POSITIVE_CONFIRMED")
    if metrics.get("rpo_yoy") is not None and metrics["rpo_yoy"] >= 0.20: flags.append("PREPAYMENT_RPO_CONFIRMED")
    if rev_yoy is not None:
        for tags, gkey, flag in ((AR_TAGS, "receivables_outpacing_gap", "RECEIVABLES_OUTPACING_REVENUE"), (INV_TAGS, "inventory_outpacing_gap", "INVENTORY_OUTPACING_REVENUE")):
            if (iy := _instant_yoy(top._instant_series(pit_unit, tags)[1], end)) is not None and iy > rev_yoy + float(q.get(gkey, 0.25)): flags.append(flag)
    for wf in warn_flags:
        if wf not in flags: flags.append(wf)
    return None, flags
