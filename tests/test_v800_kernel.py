"""v8.0.0 T1 scoring core: organic haircut needs M&A evidence, hardware WC relief, DEFAULT unit-econ, live-shape fixtures."""
import math
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import serenity_archetypes as sa

PV5 = sa.load_config()["precision_v5"]
PRIOR, TAU, SLOPE, SLOAN_TAU = PV5["missing_prior"], PV5["dampers"]["wc_tau"], PV5["dampers"]["wc_slope"], PV5["dampers"]["sloan_tau"]
HW = "HARDWARE_SUPPLY_BOTTLENECK"


def _m(**o):
    return {"revenue_yoy": 0.45, "revenue_yoy_prev": 0.30, "gross_margin_change": 0.0, "shares_yoy": 0.01, "net_income": 2.5e7, "cfo": 3.0e7, "total_assets": 2.0e8, "inventory_yoy": 0.35, "capex_to_revenue": 0.08, **o}


def test_no_ma_evidence_keeps_reported_growth():
    rng = random.Random(800)
    for _ in range(240):
        m = {"revenue_yoy": rng.uniform(-0.5, 4.0), "assets_yoy": rng.uniform(-0.3, 5.0), "shares_yoy": rng.uniform(-0.1, 0.5), "cfo": rng.uniform(-1e8, 1e8), "revenue_ttm": 1e9, "total_assets": 2e9, "goodwill_delta": rng.choice((None, 0.0, -1e7))}
        g, _, flags = sa.organic_growth_haircut(m)
        assert g == m["revenue_yoy"], (m, flags)


def test_ma_evidence_haircut_bounded_and_monotone_in_goodwill():
    rng = random.Random(801)
    for _ in range(60):
        base = {"revenue_yoy": rng.uniform(0.3, 3.0), "assets_yoy": rng.uniform(0.4, 4.0), "shares_yoy": rng.uniform(0.0, 0.3), "revenue_ttm": 1e9, "total_assets": 3e9, "cfo": -1e7}
        gs = [sa.organic_growth_haircut({**base, "goodwill_delta": d})[0] for d in (1e6, 1e7, 1e8, 5e8, 2e9)]
        assert all(g <= base["revenue_yoy"] for g in gs)
        assert all(a >= b - 1e-12 for a, b in zip(gs, gs[1:])), gs
        assert gs[-1] < base["revenue_yoy"], gs
        g, _, flags = sa.organic_growth_haircut({**base, "ma_flag": True})
        assert g <= base["revenue_yoy"] and "MA_INORGANIC_DISCOUNT" in flags


def test_explicit_ma_haircut_not_bypassed_by_token_goodwill():
    base = {"revenue_yoy": 0.5, "assets_yoy": 1.5, "shares_yoy": 0.0, "revenue_ttm": 1e9, "total_assets": 3e9, "cfo": -1e7, "ma_flag": True}
    g0, g1, g2 = (sa.organic_growth_haircut({**base, "goodwill_delta": d})[0] for d in (0.0, 1.0, 1e8))
    assert g0 < base["revenue_yoy"] and abs(g1 - g0) < 1e-12 and g2 <= g1 + 1e-12, (g0, g1, g2)


def _relief(rev, prev, sloan, gap=1.5, sic="3674"):
    m = _m(revenue_yoy=rev, revenue_yoy_prev=prev, inventory_yoy=(1.0 + gap) * (1.0 + rev) - 1.0, net_income=3.0e7 + sloan * 2.0e8)
    p = sa.precision_score_v5("T", sic, "", m)["dampers"]["wc"]
    return 1.0 - (TAU - math.log(p) / SLOPE) / gap


def test_hardware_inventory_relief_formula_and_gates():
    sig = lambda x: 0.5 * (1.0 + math.tanh(0.5 * x))
    for rev in (0.1, 0.2, 0.32, 0.36, 0.5, 2.0):
        for prev in (0.0, 0.3, 3.0):
            for sloan in (-0.06, 0.0, 0.03, 0.04, 0.05, 0.06, 0.08):
                acc = rev - max(prev, 0.0)
                ramp, old = min(1.0, max(0.0, acc) / 0.05), min(0.65, 4.0 * max(0.0, -0.02 - sloan))
                r = _relief(rev, prev, sloan)
                assert -1e-3 <= r <= 0.65 + 1e-3
                assert abs(r - ramp * max(old, 0.65 * sig((rev - 0.35) / 0.05) * sig((0.03 - sloan) / 0.015))) < 1e-3, (rev, prev, sloan, r)
                if acc <= 0:
                    assert abs(r) < 1e-3
                if sloan > SLOAN_TAU:
                    assert r <= 0.65 * sig(-4.0 / 3.0) + 1e-3  # tapers smoothly past sloan_tau, no cliff
                if rev <= 0.20:
                    assert r - ramp * old <= 0.65 * sig(-3.0) + 1e-3  # logistic tail only, ~0.03
    assert 0.0 < 0.32 - 0.3 < 0.05 and 0.0 < _relief(0.32, 0.3, -0.06) < _relief(0.36, 0.3, -0.06)  # partial acceleration ramp
    left, right = _relief(2.0, 0.3, SLOAN_TAU - 1e-4), _relief(2.0, 0.3, SLOAN_TAU + 1e-4)
    assert abs(left - right) < 2e-3, (left, right)  # continuous at sloan_tau


def test_default_basis_gets_no_hardware_inventory_relief():
    assert abs(_relief(2.0, 0.3, -0.06, sic=None)) < 1e-3 and _relief(2.0, 0.3, -0.06) > 0.6


def test_wc_monotone_in_inventory_gap_and_stagnant_stuffing_still_crushed():
    for rev, sloan in ((0.5, -0.06), (2.0, 0.0), (0.1, 0.04)):
        ws = [sa.precision_score_v5("T", "3674", "", _m(revenue_yoy=rev, revenue_yoy_prev=0.1, inventory_yoy=inv, net_income=3.0e7 + sloan * 2.0e8))["dampers"]["wc"] for inv in (0.0, 0.5, 1.0, 2.0, 4.0, 8.0)]
        assert all(a >= b for a, b in zip(ws, ws[1:])), ws
    assert sa.precision_score_v5("T", "3674", "", _m(revenue_yoy=0.05, inventory_yoy=0.65))["dampers"]["wc"] < 0.40


def test_default_archetype_uses_missing_prior_and_reports_basis():
    r = sa.precision_score_v5("T", None, "", _m())
    assert (r["archetype_basis"], r["kernels"]["unit_econ"], r["coverage"]) == ("DEFAULT", PRIOR, 0.0)
    for _ in range(2):  # second call is served from the classification cache
        assert sa.precision_score_v5("T", "3674", "", _m())["archetype_basis"] == "SIC"
        assert sa.precision_score_v5("T", None, "semiconductor", _m())["archetype_basis"] == "KEYWORD"
    assert sa.classify_archetype("T", None, "특수 목적용 기계 제조업")["archetype"] == HW


# Anonymized 2026-12-11 PIT live shapes: (sic, text, lead, metrics, expected score).
LIVE = (
    ("3672", "x", 0.509, {"revenue_yoy": 0.825, "revenue_yoy_prev": 0.624, "gross_margin_change": -0.0204, "shares_yoy": 0.0963, "gross_margin": 0.11, "revenue": 5.8297e9, "revenue_prior": 3.194e9, "ebit": 4.6e8, "ebit_prior": 3.25e8, "net_income": 1.25e9, "cfo": 1.41e9, "total_assets_avg": 1.09e10, "assets_yoy": 1.29, "inventory_yoy": 1.2, "capex_to_revenue": 0.0473}, 21.98),
    ("3679", "x", 0.804, {"revenue_yoy": 0.612, "revenue_yoy_prev": 0.241, "gross_margin_change": 0.00333, "shares_yoy": 0.00712, "revenue": 4.3128e9, "revenue_prior": 2.6758e9, "ebit": 9.838e8, "ebit_prior": 5.167e8, "net_income": 2.1e9, "cfo": 3.64e9, "total_assets_avg": 1.45e10, "inventory_yoy": 1.29, "capex_to_revenue": 0.0395}, 56.26),
    ("3674", "x", 0.0831, {"revenue_yoy": 1.54, "revenue_yoy_prev": 1.04, "gross_margin_change": -0.0397, "shares_yoy": 0.0348, "revenue": 5.849e8, "revenue_prior": 2.30575e8, "ebit": 1.79056e8, "ebit_prior": 5.5406e7, "net_income": 4.61e8, "cfo": 4.37e8, "dso_days": 44.3, "total_assets_avg": 1.85e9, "inventory_yoy": 2.89, "capex_to_revenue": 0.0592}, 35.99),  # sloan +0.013: smooth taper keeps ~76 % of the relief
    (None, "anon", None, {"revenue_yoy": 0.413, "revenue_yoy_prev": 0.323, "gross_margin_change": 0.187, "shares_yoy": -0.019, "net_income": 1.42e10, "cfo": 2.09e10, "inventory_yoy": 0.0776, "total_assets_avg": 9.22e10, "capex_to_revenue": 0.14}, 56.06),
)


def test_live_shapes_reproduce_v800_scores():
    for sic, text, lead, m, want in LIVE:
        r = sa.precision_score_v5("T", sic, text, m, lead_confidence=lead)
        assert abs(r["score"] - want) <= 0.5, (sic, r["score"], want)
        assert sa.organic_growth_haircut(m)[0] == m["revenue_yoy"]  # no M&A evidence: hyper-growth not deflated
    assert r["archetype_basis"] == "DEFAULT" and r["coverage"] == 0.0  # unclassified oil/gas shape no longer scores as hardware unit-econ
