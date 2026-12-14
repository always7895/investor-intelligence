"""v11 T4: Theorem 40, buyback credit, SLOAN_ROA_SPARED."""
import serenity_archetypes as sa
import sympy as sp

ON = sa.load_config()
V = ON["precision_v5"]["valuation"]
OFF = {**ON, "precision_v5": {**ON["precision_v5"], "valuation": {**V, "enabled": False}}}
ps = lambda c=ON, **o: sa.precision_score_v5("X", "3674", "", {"revenue_yoy": 0.5, "revenue_yoy_prev": 0.5, **o}, cfg=c)
pv = lambda m, g, **o: sa.valuation_payback_multiplier({"ev_usd": m, "gp_run_usd": 1, **o}, g, V)


def test_theorem40():
    m, g, z = sp.symbols("m g z", positive=True)
    n, h = sp.log(1 + g * m) / sp.log(1 + g), (1 + z) * sp.log(1 + z) / z
    assert sp.limit(n, g, 0) == m and sp.diff(n, m).is_positive and sp.simplify(sp.diff(h, z) - (z - sp.log(1 + z)) / z**2) == 0
    assert sp.simplify(sp.diff(n, g) * sp.log(1 + g) ** 2 * (1 + g) * (1 + g * m) / m - g * (h.subs(z, g) - h.subs(z, g * m))) == 0  # h' > 0, g < gm: dN/dg < 0
    dm, dg = (sp.lambdify((m, g), sp.diff(n, x)) for x in (m, g))
    ms, gs = [1.01 + 5 * i for i in range(40)], [0.01 + 0.05 * j for j in range(30)]
    assert all(dm(a, b) > 0 > dg(a, b) and pv(a + 5, b)[0] <= pv(a, b)[0] <= pv(a, b + 0.05)[0] for a in ms for b in gs)


def test_p_val_neutral_shadow_dead_cat():
    base, lo, hi, sh = ps(), ps(ev_usd=7, gp_run_usd=1), ps(ev_usd=70, gp_run_usd=1), ps(OFF, ev_usd=70, gp_run_usd=1)
    assert pv(None, 0.5) == (1.0, None) and base == ps(ev_usd=70) == ps(OFF)
    assert sh["score"] == lo["score"] == base["score"] > hi["score"] and sh["valuation_asymmetry"]["p_val_raw"] == hi["valuation_asymmetry"]["p_val"] == 0.7529
    p, meta = pv(70, 0.8, revenue_yoy_prev=-0.45)
    assert meta["g_anchored"] == 0.01 and meta["payback_years"] > 50 and p == 0.6


def test_buyback_credit_and_sloan_roa_spared():
    d = lambda c=ON, **o: ps(c, shares_yoy=-0.04, **o)["dampers"]["dilution"]
    assert d(owner_fcf_ttm=5, buyback_ttm=3) == d(fcf_ttm=6, sbc_ttm=1, buyback_ttm=3) == 1.02
    assert {d(owner_fcf_ttm=-1, buyback_ttm=3), d(owner_fcf_ttm=5, buyback_ttm=8), d(buyback_ttm=3), d(OFF, owner_fcf_ttm=5, buyback_ttm=3), d(owner_fcf_ttm=5, buyback_ttm=3, has_atm=True)} == {1.0}
    import v342_sec_seal as seal
    assert {"INFLECTION_BRIDGE_CONFIRMED", "TW_MONTHLY_3M_BRIDGE"} <= set(seal._SR_SIG_ZH)
    nv, hi = {"revenue_yoy": 1.03, "net_income": 226.3, "cfo": 203.7, "total_assets": 150}, "SLOAN_ACCRUAL_HIGH"
    r, bl = ps(**nv), ps(**{**nv, "revenue_yoy": 0.1})
    assert hi in r["forensic"]["flags"] and hi in bl["flags"] and hi not in r["flags"]
    assert r["dampers"]["sloan"] == 1.0 > bl["dampers"]["sloan"] and "SLOAN_ROA_SPARED" in r["flags"]
