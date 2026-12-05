#!/usr/bin/env python3
from __future__ import annotations
from datetime import date, timedelta
from typing import Any
import bottleneck_top20_v3 as top, core_primitives as cp, sec_universe_t11a as t11
ACQUIREE_TAG = ("us-gaap", "BusinessCombinationRevenueOfAcquireeSinceAcquisitionDateActual"); ACQ_SPEND_TAGS = (("us-gaap", "PaymentsToAcquireBusinessesNetOfCashAcquired"), ("us-gaap", "BusinessCombinationConsiderationTransferred1")); NI_TAGS, OI_TAGS = [("us-gaap", "NetIncomeLoss"), ("ifrs-full", "ProfitLoss")], [("us-gaap", "OperatingIncomeLoss"), ("ifrs-full", "ProfitLossFromOperatingActivities")]; CFO_TAGS, CAPEX_TAGS = [("us-gaap", "NetCashProvidedByUsedInOperatingActivities"), ("ifrs-full", "CashFlowsFromUsedInOperatingActivities")], [("us-gaap", "PaymentsToAcquirePropertyPlantAndEquipment"), ("ifrs-full", "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities")]; CASH_TAGS, AR_TAGS, INV_TAGS = [("us-gaap", "CashAndCashEquivalentsAtCarryingValue"), ("us-gaap", "CashCashEquivalentsAndShortTermInvestments"), ("ifrs-full", "CashAndCashEquivalents")], [("us-gaap", "AccountsReceivableNetCurrent"), ("ifrs-full", "TradeAndOtherCurrentReceivables")], [("us-gaap", "InventoryNet"), ("ifrs-full", "Inventories")]; QUALITY_TAGS = tuple(top.REVENUE_TAGS) + tuple(top.GROSS_TAGS) + tuple(NI_TAGS) + (ACQUIREE_TAG,) + ACQ_SPEND_TAGS + tuple(OI_TAGS) + tuple(CFO_TAGS) + tuple(CAPEX_TAGS) + tuple(CASH_TAGS) + tuple(AR_TAGS) + tuple(INV_TAGS); _days = lambda row: (date.fromisoformat(row["end"]) - date.fromisoformat(row["start"])).days; _near = lambda series, end, back_days: top._near(series, end, back_days)
IE_TAGS, STD_TAGS, LTD_TAGS, STI_TAGS, RCF_TAGS, GW_TAGS, TA_TAGS, SBC_TAGS, DA_TAGS = [("us-gaap", "InterestExpense"), ("us-gaap", "InterestExpenseNonoperating"), ("us-gaap", "InterestExpenseDebt"), ("ifrs-full", "InterestExpense"), ("ifrs-full", "FinanceCosts")], [("us-gaap", "DebtCurrent"), ("us-gaap", "LongTermDebtCurrent"), ("us-gaap", "ShortTermBorrowings"), ("ifrs-full", "CurrentBorrowingsAndCurrentPortionOfNoncurrentBorrowings"), ("ifrs-full", "ShorttermBorrowings")], [("us-gaap", "LongTermDebtNoncurrent"), ("us-gaap", "LongTermDebt"), ("ifrs-full", "LongtermBorrowings"), *(("us-gaap", t) for t in ("ConvertibleDebtNoncurrent", "ConvertibleNotesPayable", "ConvertibleDebt", "SeniorNotes", "NotesPayable"))], [("us-gaap", "ShortTermInvestments"), ("us-gaap", "MarketableSecuritiesCurrent"), ("us-gaap", "AvailableForSaleSecuritiesDebtSecuritiesCurrent")], [("us-gaap", "LineOfCreditFacilityRemainingBorrowingCapacity")], [("us-gaap", "Goodwill"), ("ifrs-full", "Goodwill")], [("us-gaap", "Assets"), ("ifrs-full", "Assets")], [("us-gaap", "ShareBasedCompensation"), ("us-gaap", "AllocatedShareBasedCompensationExpense"), ("ifrs-full", "AdjustmentsForSharebasedPayments")], [("us-gaap", "DepreciationDepletionAndAmortization"), ("us-gaap", "DepreciationAndAmortization"), ("us-gaap", "DepreciationAmortizationAndAccretionNet"), ("ifrs-full", "DepreciationAndAmortisationExpense")]; AMORT_TAGS, DR_TAGS, EQ_TAGS = [("us-gaap", "AmortizationOfIntangibleAssets"), ("ifrs-full", "AmortisationIntangibleAssets")], [("us-gaap", "ContractWithCustomerLiability"), ("us-gaap", "DeferredRevenue"), ("ifrs-full", "ContractLiabilities")], [("us-gaap", "StockholdersEquity"), ("ifrs-full", "EquityAttributableToOwnersOfParent"), ("ifrs-full", "Equity")]; DA_TAGS += AMORT_TAGS  # amortization-only issuers keep a D&A fallback (largest TTM tag still wins)
QUALITY_TAGS += tuple(IE_TAGS + STD_TAGS + LTD_TAGS + STI_TAGS + RCF_TAGS + GW_TAGS + TA_TAGS + SBC_TAGS + DA_TAGS + DR_TAGS)
def period_consistent(series: dict[str, dict[str, Any]], end: str, q: dict[str, Any]) -> bool:
    now, ago = series.get(end), _near(series, end, 365)
    if not now or not ago: return False
    lo, hi, a, b = q["period_days_min"], q["period_days_max"], _days(now), _days(ago); return lo <= a <= hi and lo <= b <= hi and abs(a - b) <= q["period_days_max_gap"]
def _ttm(series: dict[str, dict[str, Any]], upto: str | None = None) -> float | None: ends = sorted(e for e in series if upto is None or e <= upto)[-4:]; return sum(series[e]["val"] for e in ends) if len(ends) == 4 and all(65 <= cp._day_ord(b) - cp._day_ord(a) <= 125 for a, b in zip(ends, ends[1:])) else None  # a gap never sums quarters across two years
def revenue_increase(series: dict[str, dict[str, Any]], end: str) -> float | None: prior_end = _near(series, end, 365); now, ago = _ttm(series, end), (_ttm(series, prior_end["end"]) if prior_end else None); return None if now is None or ago is None else now - ago
def _max_fact_val(facts: dict[str, Any], tags: tuple[tuple[str, str], ...], end: str, day: date, q: dict[str, Any], unit: str) -> float | None: floor = (date.fromisoformat(end) - timedelta(days=q["acquisition_window_days"])).isoformat(); vals = [r["val"] for tax, tag in tags for r in ((facts.get("facts") or {}).get(tax, {}).get(tag, {}).get("units") or {}).get(unit) or [] if isinstance(r.get("val"), (int, float)) and floor <= str(r.get("end", "")) <= end and str(r.get("filed", "9")) <= day.isoformat()]; return max(vals) if vals else None
acquired_revenue = lambda facts, end, day, q, unit="USD": _max_fact_val(facts, (ACQUIREE_TAG,), end, day, q, unit); acquisition_spend = lambda facts, end, day, q, unit="USD": _max_fact_val(facts, ACQ_SPEND_TAGS, end, day, q, unit); has_item_2_01 = lambda k8, end, day, q: any("2.01" in str(row[1]).split(",") and (date.fromisoformat(end) - timedelta(days=q["acquisition_window_days"])).isoformat() <= str(row[0]) <= day.isoformat() for row in (k8 or []))
def check_filing_killers(k8: list[list[Any]] | None, filing_rec: dict[str, Any] | None, day: date, cfg: dict[str, Any]) -> tuple[str | None, list[str]]:
    gate = cfg.get("gates") or {}; d_iso, floor = day.isoformat(), (day - timedelta(days=int(gate.get("killer_window_days", 365)))).isoformat(); killers, warns, warnings = set(gate.get("k8_killer_items") or ("1.03", "2.04", "3.01", "4.02")), set(gate.get("k8_warning_items") or ("4.01", "2.06")), []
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
    cur_dt = date.fromisoformat(cur["end"]); prior = [r for r in rows if (d := cp.parse_iso_day(r.get("end"))) is not None and abs((cur_dt - d).days - 365) <= 20 and cp.pos_float(r.get("val")) is not None]; return (cur["val"] / prior[-1]["val"] - 1.0) if prior else None
def _latest_instant_near(rows: list[dict[str, Any]], end: str) -> float | None:
    if not rows or (end_dt := cp.parse_iso_day(end)) is None: return None
    near = [r for r in rows if (d := cp.parse_iso_day(r.get("end"))) is not None and -15 <= (end_dt - d).days <= 120 and cp.finite_float(r.get("val")) is not None]; return float(near[-1]["val"]) if near else None
def _facts_for_unit(pit: dict[str, Any], target_unit: str | None) -> dict[str, Any]:
    if not target_unit: return pit
    out = {tax: sub for tax, concepts in (pit.get("facts") or {}).items() if (sub := {n: {**b, "units": {target_unit: u[target_unit]}} for n, b in (concepts or {}).items() if target_unit in (u := (b or {}).get("units") or {})})}; return {**pit, "facts": out}
def _recent(pit: dict[str, Any], tags: list[tuple[str, str]], floor: str) -> dict[str, Any]:
    out: dict[str, dict[str, Any]] = {}  # rows ending before floor never reach a TTM or instant read at the quarter end, so skip their costly dedup
    for tax, tag in tags:
        if node := ((pit.get("facts") or {}).get(tax) or {}).get(tag): out.setdefault(tax, {})[tag] = {"units": {u: [r for r in rows if str(r.get("end", "")) >= floor] for u, rows in (node.get("units") or {}).items()}}
    return {"facts": out}
def _ser(memo: dict[str, Any], pit_u: dict[str, Any], end: str, pk: str, tags: list[tuple[str, str]], inst: bool = False, recent: bool = False) -> Any: return memo[pk] if pk in memo else memo.setdefault(pk, (top._instant_series if inst else top._quarter_series)(_recent(pit_u, tags, (date.fromisoformat(end) - timedelta(days=800)).isoformat()) if recent else pit_u, tags)[1])  # recent (~2 years) serves income-statement TTMs and balance-sheet reads; YTD-only cash-flow items (CFO, capex, D&A) keep full history, since _quarter_series derives only Q1 and Q4 for them; memo is the caller's pre, so no series is derived twice
def check(facts: dict[str, Any], metrics: dict[str, Any], k8: list[list[Any]] | None, day: date, cfg: dict[str, Any], acq_facts: Any = None, *, rev_series: dict[str, dict[str, Any]] | None = None, fx_rates: dict[str, float] | None = None, filing_rec: dict[str, Any] | None = None, sic: str | None = None, has_verified_layer: bool = False, pre: dict[str, Any] | None = None) -> tuple[str | None, list[str]]:
    q, flags = cfg["quality"], []
    if sic and not has_verified_layer:
        sic_s = str(sic).strip()
        for key, code in (("excluded_shell_sics", "SHELL_OR_SPAC_SIC"), ("non_operating_financial_sics", "NON_OPERATING_FINANCIAL_SIC")):
            if sic_s in set(q.get(key) or ()): return code, flags
    killer, warn_flags = check_filing_killers(k8, filing_rec, day, cfg)
    if killer: return killer, flags
    pit = (pre or {}).get("pit") or t11.pit_facts_for(facts, day.isoformat(), QUALITY_TAGS); series = rev_series if rev_series is not None else top._quarter_series(pit, top.REVENUE_TAGS)[1]; end = metrics["quarter_end"]; unit = (series.get(end) or {}).get("unit"); fx_rate = 1.0
    if unit is not None and unit != "USD":
        if (rate := cp.pos_float((fx_rates or {}).get(unit))) is None: return "REVENUE_UNIT_NON_USD", flags
        fx_rate = rate
    ttm = metrics.get("revenue_ttm")
    if ttm is None or ttm * fx_rate < q["revenue_ttm_min_usd"]: return "REVENUE_TTM_BELOW_MIN", flags
    rev_yoy, prev = metrics.get("revenue_yoy"), metrics.get("revenue_yoy_prev")
    if rev_yoy is None or prev is None or rev_yoy < q["yoy_confirm_min"] or prev < q["yoy_confirm_min"]: return "YOY_NOT_CONFIRMED_2Q", flags
    if not period_consistent(series, end, q): return "PERIOD_LENGTH_MISMATCH", flags
    pre_ok = isinstance(pre, dict) and pre.get("pit_u") is not None and pre.get("unit") == unit; pit_unit, memo = (pre["pit_u"], pre) if pre_ok else (_facts_for_unit(pit, unit), {})
    ser = lambda pk, tags, inst=False, recent=False: _ser(memo, pit_unit, end, pk, tags, inst, recent)
    ttm_at, near = (lambda pk, tags: _ttm(s, end) if end in (s := ser(pk, tags, recent=True)) else None), (lambda pk, tags, mk=None, recent=True: v if mk and (v := cp.finite_float(metrics.get(mk))) is not None else _latest_instant_near(ser(pk, tags, True, recent), end))
    gp_s = ser("pq_gp", top.GROSS_TAGS); gp_ttm = _ttm(gp_s, end)
    for val, limit in ((_ttm(ser("ni_s", NI_TAGS, recent=True), end), q["net_income_to_revenue_max"]), (gp_ttm, q["gross_profit_to_revenue_max"])):
        if val is not None and val > limit * ttm: return "REVENUE_CONCEPT_PARTIAL", flags
    if gp_ttm is not None and gp_ttm * fx_rate <= float(q.get("gross_profit_min_usd", 0.0)): return "GROSS_PROFIT_NONPOSITIVE", flags
    if (gm_chg := metrics.get("gross_margin_change")) is not None and gm_chg <= float(q.get("gross_margin_collapse_max", -0.10)): return "SEVERE_MARGIN_COLLAPSE", flags
    acq_doc, acq_unit = (acq_facts() if callable(acq_facts) else acq_facts) or pit, unit or "USD"; acquired, inc = acquired_revenue(acq_doc, end, day, q, acq_unit), revenue_increase(series, end)
    if acquired is not None and inc is not None and inc > 0 and acquired / inc > q["acquisition_share_max"]: return "ACQUISITION_DRIVEN", flags
    ends = sorted(e for e in series if e <= end)[-5:]
    if any(series[a]["val"] > 0 and series[b]["val"] / series[a]["val"] - 1 >= q["step_change_qoq"] for a, b in zip(ends, ends[1:])): flags.append("REVENUE_STEP_CHANGE")
    spend = acquisition_spend(acq_doc, end, day, q, acq_unit) if acquired is None else None
    if acquired is None and (has_item_2_01(k8, end, day, q) or (spend is not None and ttm > 0 and spend > q.get("acquisition_spend_ttm_ratio", 0.1) * ttm)): flags.append("ACQUISITION_UNQUANTIFIED")
    elif acquired is None and not k8: flags.append("ACQUISITION_UNKNOWN")
    if gm_chg is not None and gm_chg <= float(q.get("gross_margin_contract_flag", -0.03)): flags.append("GROSS_MARGIN_CONTRACTING")
    oi_s, cfo_s = ser("oi_s", OI_TAGS, recent=True), ser("cfo_s", CFO_TAGS); oi_ttm, cfo_ttm = _ttm(oi_s, end), _ttm(cfo_s, end)
    if oi_ttm is not None and oi_ttm < 0 and cfo_ttm is not None and cfo_ttm < 0 and (cv := near("cash_i", CASH_TAGS, "cash")) is not None and cv >= 0 and 4.0 * cv / abs(cfo_ttm) < float(q.get("funding_runway_min_quarters", 4.0)): return "FUNDING_RUNWAY_CRITICAL", flags
    pe = _near(series, end, 365); pr = _ttm(series, pe["end"]) if pe else None; mg = lambda s, at, rev: v / rev if rev and rev > 0 and (v := _ttm(s, at)) is not None else None
    gm, gm0, om, om0 = mg(gp_s, end, ttm), mg(gp_s, pe and pe["end"], pr), mg(oi_s, end, ttm), mg(oi_s, pe and pe["end"], pr)
    if oi_ttm is not None:
        if oi_ttm > 0 and rev_yoy >= 0.20 and om0 is not None and (om0 <= 0 or om - om0 >= 0.01): flags.append("OPERATING_LEVERAGE_CONFIRMED")
        if oi_ttm > 0 and cfo_ttm is not None and cfo_ttm < 0: flags.append("CASH_CONVERSION_WEAK")
        # liquidity = cash + short-term investments (+ undrawn revolver and positive CFO for the maturity wall); unknown cash or debt, or net cash, never flags; coverage = best of GAAP OI, EBITDA, CFO, so non-cash M&A amortization alone never reads as distress
        if (ie := abs(v if (v := cp.finite_float(metrics.get("interest_expense"))) is not None else ttm_at("pq_ie", IE_TAGS) or 0.0)) > 0 and oi_ttm < (wk := float(q.get("interest_coverage_weak_max", 2.0))) * ie and (cv := near("cash_i", CASH_TAGS, "cash")) is not None and cv >= 0:
            st, lt, liq = near("pq_std", STD_TAGS, "short_term_debt"), near("pq_ltd", LTD_TAGS, "long_term_debt"), cv + (near("pq_sti", STI_TAGS) or 0.0); nd = None if st is None and lt is None else (st or 0.0) + (lt or 0.0) - liq; da, am, cap = (v - oi_ttm if (v := cp.finite_float(metrics.get("ebitda_ttm"))) is not None else abs(_ttm(ser("pq_da", DA_TAGS), end) or 0.0)), abs(_ttm(ser("pq_am", AMORT_TAGS), end) or 0.0), _ttm(ser("cap_s", CAPEX_TAGS), end); cov = max(oi_ttm + am, oi_ttm + da - (0.0 if cap is None else min(max(0.0, da - am), abs(cap))), -1e30 if cfo_ttm is None else cfo_ttm - abs(cap or 0.0))  # G2: maintenance capex (PP&E depreciation capped by capex) is a real cost, intangible amortization is not; no capex tag keeps plain EBITDA
            if (oi_ttm <= 0 and st is not None and st > liq + (near("pq_rcf", RCF_TAGS) or 0.0) + max(cfo_ttm or 0.0, 0.0)) or (0 < oi_ttm and cov < ie and nd is not None and nd > float(q.get("distress_net_debt_to_oi", 4.0)) * cov): return "INTEREST_COVERAGE_DISTRESSED", flags
            if oi_ttm > 0 and cov < wk * ie and nd is not None and nd > 0: flags.append("INTEREST_COVERAGE_WEAK")
    if cfo_ttm is not None and cfo_ttm > 0 and (cap := _ttm(ser("cap_s", CAPEX_TAGS), end)) is not None and cfo_ttm - abs(cap) - abs(ttm_at("pq_sbc", SBC_TAGS) or 0.0) > 0: flags.append("FCF_POSITIVE_CONFIRMED")
    if metrics.get("rpo_yoy") is not None and metrics["rpo_yoy"] >= 0.20: flags.append("PREPAYMENT_RPO_CONFIRMED")
    ar_y, inv_y = (_instant_yoy(ser(pk, tags, True, True), end) for pk, tags in (("ar_i", AR_TAGS), ("inv_i", INV_TAGS)))
    flags += [flag for iy, gkey, flag in ((ar_y, "receivables_outpacing_gap", "RECEIVABLES_OUTPACING_REVENUE"), (inv_y, "inventory_outpacing_gap", "INVENTORY_OUTPACING_REVENUE")) if iy is not None and iy > rev_yoy + float(q.get(gkey, 0.25))]; dlt = lambda rows: (c - c / (1.0 + y)) if (c := _latest_instant_near(rows, end)) is not None and (y := _instant_yoy(rows, end)) is not None and y > -1.0 else 0.0  # noqa: E731
    if "CASH_CONVERSION_WEAK" in flags and None not in (ar_y, inv_y) and min(ar_y, inv_y) > rev_yoy and ((dr := dlt(ser("pq_dr", DR_TAGS, True, True))) <= 0 or dlt(ser("ar_i", AR_TAGS, True, True)) + dlt(ser("inv_i", INV_TAGS, True, True)) > dr): flags.append("WORKING_CAPITAL_STRESS")  # customer prepayments funding the AR + inventory build are not stress
    if gm is not None and gm0 is not None and gm < float(q.get("thin_gross_margin_max", 0.15)) and gm < gm0 * (1.0 - float(q.get("gross_margin_shrink_rel", 0.10))): flags.append("LOW_MARGIN_GROWTH_DRAG")
    if any(a is not None and b is not None and a < b for a, b in ((gm, gm0), (om, om0))) and (gw := near("pq_gw", GW_TAGS)) is not None and gw > 0:
        ta, gy, gwx = near("pq_ta", TA_TAGS), _instant_yoy(ser("pq_gw", GW_TAGS, True, True), end), float(q.get("goodwill_bloat_ratio", 0.45))
        if (ta is not None and ta > 0 and gw / ta > gwx) or (gy is not None and inc is not None and inc > 0 and (gw - gw / (1.0 + gy)) / inc > gwx): flags.append("GOODWILL_ROLLUP_STRESS")
    flags.extend(wf for wf in warn_flags if wf not in flags); return None, flags
