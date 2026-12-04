"""v4.0 cross-industry Serenity archetypes: classifier, archetype rules, forensic engine, supply-chain lead graph, evidence scorecard and phase."""
from __future__ import annotations

import json, sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import dynamic_pool as dp, serenity_archetypes as sa  # noqa: E402

HW, SW, BIO, EN, FIN, CON = sa.ARCHETYPES
STRONG_HW = {"revenue_yoy": 0.6, "revenue_yoy_prev": 0.4, "gross_margin_change": 0.04, "rpo_yoy": 0.5, "inventory_yoy": 0.5, "ar_yoy": 0.55, "capex_to_revenue": 0.08,
             "shares_yoy": 0.01, "net_income": 100.0, "cfo": 120.0, "total_assets": 1000.0, "ebit": 300.0, "ebit_prior": 150.0, "revenue": 1000.0, "revenue_prior": 700.0}


@pytest.mark.parametrize("sym,sic,text,metrics,arch,basis", [
    ("NVDA", "3674", "", None, HW, "SIC"), ("CRWD", "7372", "", None, SW, "SIC"), ("VRTX", "2834", "", None, BIO, "SIC"), ("ISRG", "3841", "", None, BIO, "SIC"),
    ("XOM", "1311", "", None, EN, "SIC"), ("CME", "6200", "", None, FIN, "SIC"), ("NKE", "3021", "", None, CON, "SIC"), ("COST", "5399", "", None, CON, "SIC"),
    ("TSLA", "3711", "", None, HW, "SIC"), ("EL", "2844", "", None, CON, "SIC"), ("DOW", "2821", "", None, EN, "SIC"),
    ("2330.TW", None, "半導體業", None, HW, "KEYWORD"), ("8035.T", None, "Semiconductor equipment", None, HW, "KEYWORD"), ("D05.SI", None, "Retail bank", None, FIN, "KEYWORD"),
    ("CCJ.TO", None, "Uranium mining", None, EN, "KEYWORD"), ("ADYEN.AS", None, "Payments software platform", None, SW, "KEYWORD"),
    ("X.SW", None, "", {"gross_margin": 0.8}, SW, "METRIC_SHAPE"), ("ZZZ", None, "", None, HW, "DEFAULT"), ("TOTO", None, "toilet maker", {"gross_margin": 0.3}, HW, "DEFAULT"),
    ("INT", 7372, "", None, SW, "SIC"), ("PAD", 283, "", None, EN, "SIC"), ("BOOL", True, "", None, HW, "DEFAULT"), ("FLT", 3674.0, "", None, HW, "DEFAULT"),
    ("DIRTY", "SIC 2834", "", None, HW, "DEFAULT"), ("NEG", -2834, "", None, HW, "DEFAULT")])
def test_classifier_routes_every_stock(sym, sic, text, metrics, arch, basis):
    got = sa.classify_archetype(sym, sic, text, metrics)
    assert (got["archetype"], got["basis"]) == (arch, basis) and got["evidence"]
    assert sa.classify_archetype(sym, sic, text, metrics) == got
    if sym == "PAD": assert got["evidence"] == ["SIC_02"]   # int 283 -> '0283', never '283' (pharma)


def test_every_sic_maps_to_one_of_six_and_all_six_are_reachable():
    seen = {sa.classify_archetype("S", f"{n:04d}")["archetype"] for n in range(0, 10000, 7)}
    assert seen == set(sa.ARCHETYPES)
    cfg = sa.load_config()
    assert set(cfg["sic_prefix"].values()) <= set(sa.ARCHETYPES) and all(set(r) == {"zh", "keywords", "thresholds"} for r in cfg["archetypes"].values())


@pytest.mark.parametrize("arch,metrics,passed,failed,missing,blocks", [
    (HW, STRONG_HW, {"GM_EXPANDING", "RPO_PREPAYMENT_RISING", "INVENTORY_ALIGNED", "RECEIVABLES_ALIGNED", "CAPEX_EXPANSION"}, set(), set(), set()),
    (HW, {"revenue_yoy": 0.2, "inventory_yoy": 0.9, "gross_margin_change": -0.01}, set(), {"NOT_INVENTORY_ALIGNED", "NOT_GM_EXPANDING"}, {"MISSING_RPO_YOY", "MISSING_AR_GAP", "MISSING_CAPEX_TO_REVENUE"}, set()),
    (SW, {"revenue_yoy": 0.3, "fcf_margin": 0.15, "gross_margin": 0.78, "crpo_yoy": 0.25, "sbc_to_revenue": 0.3}, {"RULE_OF_40", "GM_SOFTWARE_GRADE", "RPO_GROWTH"}, {"NOT_SBC_CONTROLLED"}, set(), set()),
    (SW, {"revenue_yoy": 0.2, "fcf_margin": 0.1, "gross_margin": 0.6}, set(), {"NOT_RULE_OF_40", "NOT_GM_SOFTWARE_GRADE"}, {"MISSING_RPO_YOY", "MISSING_SBC_TO_REVENUE"}, set()),
    (BIO, {"cfo_ttm": -400.0, "cash": 500.0, "revenue_yoy": 0.9, "shares_yoy": 0.25}, {"COMMERCIAL_RAMP"}, {"NOT_CASH_RUNWAY_OK", "NOT_DILUTION_CONTROLLED"}, {"MISSING_CATALYST"}, {"RUNWAY_BELOW_MIN", "TOXIC_DILUTION_BLOCK"}),
    (BIO, {"cfo_ttm": 50.0, "catalyst": True, "shares_yoy": 0.02, "toxic_financing": True}, {"CASH_RUNWAY_OK", "REGULATORY_CATALYST", "DILUTION_CONTROLLED"}, set(), {"MISSING_REVENUE_QOQ_STEP"}, {"TOXIC_DILUTION_BLOCK"}),
    (EN, {"gross_margin": 0.45, "gm_history": [0.20, 0.25, 0.30, 0.35], "capex_yoy": 0.40}, set(), {"NOT_SUPPLY_CAPEX_DISCIPLINE", "NOT_GM_BELOW_PEAK_PERCENTILE"}, set(), {"CYCLICAL_PEAK_TRAP"}),
    (EN, {"gross_margin": 0.18, "gross_margin_change": 0.03, "gm_history": [0.20, 0.30, 0.40, 0.35, 0.25], "capex_yoy": -0.1}, {"SUPPLY_CAPEX_DISCIPLINE", "GM_BELOW_PEAK_PERCENTILE", "CYCLICAL_INFLECTION_BOTTOM"}, set(), set(), set()),
    (EN, {"gross_margin": 0.3, "gm_history": [0.2]}, set(), set(), {"MISSING_CAPEX_YOY", "MISSING_GM_PCT"}, set()),
    (FIN, {"rotce": 0.22, "net_revenue_yoy": 0.12, "operating_leverage": 0.03, "capital_ratio": 0.13, "gross_margin": -5.0}, {"ROE_ROTCE_STRONG", "NET_REVENUE_GROWTH", "OPERATING_LEVERAGE", "CAPITAL_RATIO_OK"}, set(), set(), set()),
    (CON, {"gross_margin": 0.55, "inventory_turns": 6.0, "cfo": 80.0, "net_income": 100.0, "roic": 0.2, "net_buyback_yield": 0.02}, {"GM_PRICING_POWER", "INVENTORY_TURNS_OK", "ROIC_STRONG", "NET_BUYBACK"}, {"NOT_CASH_CONVERSION"}, set(), set())])
def test_archetype_rules(arch, metrics, passed, failed, missing, blocks):
    got = sa.archetype_checks(arch, metrics)
    assert (set(got["passed"]), set(got["failed"]), set(got["missing"]), set(got["blocks"])) == (passed, failed, missing, blocks)
    assert got["bypassed"] == (["GROSS_MARGIN_NOT_APPLICABLE"] if arch == FIN else [])


@pytest.mark.parametrize("metrics,flags,sloan,iom", [
    (STRONG_HW, ["INCREMENTAL_MARGIN_INFLECTION"], -0.02, 0.5),
    ({"net_income": 200.0, "cfo": 50.0, "total_assets": 1000.0, "revenue_yoy": 0.2, "ar_yoy": 0.6, "inventory_yoy": 0.3, "gross_margin_change": 0.12}, ["SLOAN_ACCRUAL_HIGH", "AR_DIVERGENCE", "MARGIN_ANOMALY"], 0.15, None),
    ({"revenue_yoy": 0.1, "inventory_yoy": 0.5, "ebit": 100.0, "ebit_prior": 90.0, "revenue": 1000.0, "revenue_prior": 900.0}, ["INVENTORY_DIVERGENCE"], None, 0.1)])
def test_forensic_engine(metrics, flags, sloan, iom):
    got = sa.ForensicQualityEngine().evaluate(metrics)
    assert got["flags"] == flags and got["sloan_accrual"] == (None if sloan is None else pytest.approx(sloan)) and got["incremental_operating_margin"] == (None if iom is None else pytest.approx(iom))
    assert ("MISSING_SLOAN_INPUTS" in got["missing"]) == (sloan is None)


def test_forensic_missing_inputs_are_named():
    assert sa.ForensicQualityEngine().evaluate({}) == {"sloan_accrual": None, "incremental_operating_margin": None, "flags": [],
                                                       "missing": ["MISSING_SLOAN_INPUTS", "MISSING_AR_YOY", "MISSING_INVENTORY_YOY", "MISSING_INCREMENTAL_MARGIN_INPUTS"]}


def test_supply_chain_lead_graph_is_point_in_time_and_bounded():
    g = sa.SupplyChainLeadGraph([{"upstream": "2330.TW", "downstream": "nvda", "lead_days": 30, "weight": 0.8}, {"upstream": "MU", "downstream": "NVDA", "lead_days": 60},
                                 {"upstream": "X", "downstream": "NVDA", "lead_days": 5}, {"upstream": "Y", "downstream": "NVDA", "lead_days": 120}, {"upstream": "Z", "downstream": "NVDA", "lead_days": 30, "weight": 2}])
    assert (len(g.links), [r["upstream"] for r in g.rejected]) == (2, ["X", "Y", "Z"])
    sig = {"2330.TW": [("2026-11-01", 1.0), ("2026-12-05", 1.0)], "MU": [("2026-10-02", 0.5), ("2025-01-01", 1.0), ("bad", 1.0)]}
    got = g.propagate(sig, "2026-12-01")["NVDA"]
    assert got["lead_confidence"] == 1.0   # 0.8 + 0.5, clamped to 1
    assert got["sources"] == ["2330.TW@2026-11-01", "MU@2026-10-02"]   # the 2026-12-05 signal is after asof
    assert g.propagate({"2330.TW": [("2026-11-16", 1.0)]}, "2026-12-01")["NVDA"]["lead_confidence"] == pytest.approx(0.4)
    assert g.propagate(sig, "2025-01-01") == {}
    assert (g.adjust_confidence(0.5, 1.0, False), g.adjust_confidence(0.5, None, True), g.adjust_confidence(0.5, 1.0, True), g.adjust_confidence(0.95, 1.0, True)) == \
           ((0.5, "TIER1_GATE_FAILED_LEAD_IGNORED"), (0.5, "NO_LEAD_SIGNAL"), (0.65, "LEAD_ADJUSTED"), (1.0, "LEAD_ADJUSTED"))


def test_scorecard_never_invents_evidence():
    got = sa.assess("ZZZ")
    card = got["scorecard"]
    assert (card["dimensions"], card["points"], card["pct"], card["coverage"], got["phase"], got["phase_reason"]) == \
           ({"GROWTH": None, "ARCHETYPE_ECONOMICS": None, "CASH_QUALITY": None, "CAPITAL_DISCIPLINE": None, "LEAD_EVIDENCE": None}, 0, None, 0.0, None, "PHASE_INSUFFICIENT_EVIDENCE")
    assert card["reasons"] == ["DIM_GROWTH_MISSING_REVENUE_YOY", "DIM_ECONOMICS_NO_INPUTS", "DIM_CASH_QUALITY_MISSING_SLOAN", "DIM_CAPITAL_MISSING_SHARES_YOY", "DIM_LEAD_NO_SIGNAL"]
    wc = sa.evidence_scorecard({"revenue_yoy": 0.3}, {"passed": [], "failed": []}, sa.ForensicQualityEngine().evaluate({"revenue_yoy": 0.3, "ar_yoy": 0.2, "inventory_yoy": 0.1}))
    assert wc["dimensions"]["CASH_QUALITY"] is None and "DIM_CASH_QUALITY_MISSING_SLOAN" in wc["reasons"]   # AR/inventory alone never earn 20 points


@pytest.mark.parametrize("sym,sic,metrics,lead,phase,reason,dims", [
    ("NVDA", "3674", STRONG_HW, 0.5, "COMMERCIAL_VALIDATION", "PHASE_EVIDENCE", {"GROWTH": 20.0, "ARCHETYPE_ECONOMICS": 20.0, "CASH_QUALITY": 20.0, "CAPITAL_DISCIPLINE": 20.0, "LEAD_EVIDENCE": 10.0}),
    ("BURN", "2834", {"revenue_yoy": 0.1, "cfo_ttm": -400.0, "cash": 300.0, "shares_yoy": 0.3}, None, "BROKEN", "PHASE_HARD_BLOCK", None),
    ("PEAK", "1311", {"revenue_yoy": 0.5, "gross_margin": 0.5, "gm_history": [0.2, 0.3, 0.4], "capex_yoy": 0.5, "shares_yoy": 0.0}, None, "CONSENSUS", "PHASE_CYCLICAL_PEAK", None),
    ("MID", "7372", {"revenue_yoy": 0.25, "revenue_yoy_prev": 0.3, "fcf_margin": 0.05, "gross_margin": 0.7, "shares_yoy": 0.1, "net_income": 10.0, "cfo": 12.0, "total_assets": 100.0}, None, "DISCOVERY", "PHASE_EVIDENCE", None)])
def test_assess_phase_mapping(sym, sic, metrics, lead, phase, reason, dims):
    got = sa.assess(sym, sic, metrics=metrics, lead_confidence=lead)
    assert (got["phase"], got["phase_reason"]) == (phase, reason)
    if dims: assert got["scorecard"]["dimensions"] == dims and got["scorecard"]["pct"] == pytest.approx(0.9)
    assert json.loads(json.dumps(got)) == got and sa.assess(sym, sic, metrics=metrics, lead_confidence=lead) == got


def test_member_rows_and_snapshot_carry_the_archetype_without_changing_rank():
    cfg = dp.load_config()
    base = {"cik": 1, "name": "n", "market": "US", "sic": "3674", "sic_group": "36", "layer": None, "industry": "x", "basis": "FULL", "eligible": True, "exit_reason": None, "flags": [], "phase": None,
            "yoy": 0.5, "quarter": "2026-09-30", "ready": True, "wait_reason": None, "why_zh": "x"}
    cand = {"A": {**base, "symbol": "A", "score": 80.0, "archetype": HW}, "B": {**base, "symbol": "B", "score": 80.0, "archetype": SW}}
    plain = {s: {k: v for k, v in c.items() if k != "archetype"} for s, c in cand.items()}
    assert [c["symbol"] for c in sorted(cand.values(), key=lambda c: dp.rank_key(c, cfg))] == [c["symbol"] for c in sorted(plain.values(), key=lambda c: dp.rank_key(c, cfg))]
    entry = dp.advance(None, "2026-12-01", cand, 0, cfg)
    assert [r["archetype"] for r in dp.member_rows(entry, cand)] == [HW, SW]
    with pytest.raises(ValueError): sa.load_config.__wrapped__(ROOT / "config/dynamic-pool-v1.json")
