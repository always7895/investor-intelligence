#!/usr/bin/env python3
"""v4.0 Owner Workbench valuation: order growth bridge, FX-adjusted multiples and a reverse DCF (market-implied CAGR, expectation gap, 12M / 36M scenarios).

Workbench-only numbers: never sealed, never published. The fractional-Kelly figure is a sizing reference capped at 0.15, not an instruction.
"""
from __future__ import annotations

import math, sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path: sys.path.insert(0, str(SCRIPT_DIR))
import core_primitives as cp  # noqa: E402
from workbench_backtest_pit import calibrate_kelly_v5  # noqa: E402

ARCHETYPE_CONFIG = SCRIPT_DIR.parent / "config" / "serenity-industry-archetypes-v1.json"
DEFAULT_STEADY_ETA = {
    "HARDWARE_SUPPLY_BOTTLENECK": 0.28,
    "SOFTWARE_CLOUD_NETWORK": 0.32,
    "BIOTECH_PHARMA_MEDTECH": 0.28,
    "ENERGY_COMMODITY_CYCLICAL": 0.24,
    "FINANCIAL_EXCHANGE_INFRA": 0.30,
    "CONSUMER_BRAND_PLATFORM": 0.26,
}

TIER_WEIGHTS = {1: 1.0, 2: 0.5, 3: 0.2}     # explicit source-tier weights of the bridge
TIER_BANDS = {1: 10.0, 2: 40.0, 3: 80.0}     # +- % confidence band each tier carries
KELLY_FRACTION, KELLY_CAP, MIN_BEAR_PCT = 0.25, 0.15, 5.0
SCENARIO_KEYS = (("bear", 0.25), ("base", 0.5), ("bull", 0.25))


def order_growth_bridge(signals: Iterable[Mapping[str, Any]], weights: Mapping[int, float] | None = None) -> dict[str, Any]:
    """Reconcile Tier-1 RPO / monthly revenue, Tier-2 customer CapEx / LTA and Tier-3 supply signals ({"tier", "growth_pct", "label", "source"}) into one
    weighted growth with per-tier contributions and a band that widens with the non-Tier-1 weight. Only an all-Tier-1 bridge is confirmed."""
    w = {**TIER_WEIGHTS, **{int(k): float(v) for k, v in (weights or {}).items()}}
    if any(not math.isfinite(v) or v <= 0 for v in w.values()): raise ValueError("BRIDGE_WEIGHTS_NONPOSITIVE")
    rows = [dict(s) for s in signals if cp.finite_float(s.get("growth_pct")) is not None and int(s.get("tier", 0)) in w]
    if not rows: return {"growth_pct": None, "band_pct": None, "low_pct": None, "high_pct": None, "tier_contribution_pct": {}, "confirmed": False, "signals": []}
    tot = sum(w[int(s["tier"])] for s in rows)
    g = sum(w[int(s["tier"])] * float(s["growth_pct"]) for s in rows) / tot
    band = sum(w[int(s["tier"])] * TIER_BANDS[int(s["tier"])] for s in rows) / tot
    contrib = {str(t): round(sum(w[t] * float(s["growth_pct"]) for s in rows if int(s["tier"]) == t) / tot, 3) for t in sorted({int(s["tier"]) for s in rows})}
    return {"growth_pct": round(g, 3), "band_pct": round(band, 1), "low_pct": round(g - abs(g) * band / 100, 3), "high_pct": round(g + abs(g) * band / 100, 3),
            "tier_contribution_pct": contrib, "tier_weights": {str(k): v for k, v in w.items()}, "tier1_anchored": any(int(s["tier"]) == 1 for s in rows),
            "confirmed": all(int(s["tier"]) == 1 for s in rows), "signals": rows}


def multiples(*, price: float, shares: float, px_fx: float = 1.0, fin_fx: float = 1.0, net_debt: float = 0.0, ntm_revenue: float | None = None,
              ntm_gross_profit: float | None = None, ntm_ebit: float | None = None, fcf_ttm: float | None = None, revenue_cagr_pct: float | None = None,
              net_share_change_yoy_pct: float | None = None) -> dict[str, Any]:
    """FX-adjusted EV / NTM revenue, gross profit and EBIT, FCF yield and the per-share compounding rate (revenue CAGR net of CapitalCaptureSummary.net_share_change_yoy_pct).
    price is in the listing currency (px_fx USD per unit); financials and net debt are in the reporting currency (fin_fx USD per unit)."""
    if not all(cp.pos_float(x) for x in (price, shares, px_fx, fin_fx)): raise ValueError("MULTIPLES_INPUTS_INVALID")
    mcap = float(price) * float(shares) * float(px_fx)
    ev = mcap + float(net_debt or 0.0) * float(fin_fx)
    usd = lambda v: float(v) * float(fin_fx) if cp.finite_float(v) is not None else None   # noqa: E731
    ratio = lambda v: round(ev / usd(v), 2) if (u := usd(v)) is not None and u > 0 else None   # noqa: E731
    cagr, nsc = cp.finite_float(revenue_cagr_pct), cp.finite_float(net_share_change_yoy_pct) or 0.0
    dil = 1 + nsc / 100
    return {"market_cap_usd": round(mcap, 2), "ev_usd": round(ev, 2), "ev_ntm_revenue": ratio(ntm_revenue), "ev_ntm_gross_profit": ratio(ntm_gross_profit),
            "ev_ntm_ebit": ratio(ntm_ebit), "fcf_yield_pct": round(usd(fcf_ttm) / mcap * 100, 2) if usd(fcf_ttm) is not None and mcap > 0 else None,
            "per_share_compounding_pct": None if cagr is None or dil <= 0.05 else round(((1 + cagr / 100) / dil - 1) * 100, 2)}


@dataclass
class ReverseDCFEngine:
    """EV(g) = PV of `years` (3-5) explicit FCFs (revenue compounding at g, FCF margin ramping from start_margin to fcf_margin) plus a Gordon terminal value."""
    ev_usd: float
    base_revenue_usd: float
    fcf_margin: float = 0.20
    start_margin: float | None = None
    discount_rate: float = 0.10
    terminal_growth: float = 0.03
    years: int = 5

    def __post_init__(self) -> None:
        fin = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)   # noqa: E731
        if not (isinstance(self.years, int) and not isinstance(self.years, bool) and 3 <= self.years <= 5): raise ValueError("REVERSE_DCF_YEARS_3_TO_5")
        if not (all(fin(v) for v in (self.ev_usd, self.base_revenue_usd, self.fcf_margin, self.discount_rate, self.terminal_growth))
                and (self.start_margin is None or fin(self.start_margin)) and self.ev_usd > 0 and self.base_revenue_usd > 0 and self.fcf_margin > 0
                and self.terminal_growth > -1.0 and self.discount_rate > max(0.0, self.terminal_growth)):
            raise ValueError("REVERSE_DCF_INPUTS_INVALID")

    def ev_at(self, cagr_pct: float, discount_rate: float | None = None) -> float:
        r, g = self.discount_rate if discount_rate is None else discount_rate, cagr_pct / 100.0
        m0, pv, rev, fcf = (self.fcf_margin if self.start_margin is None else self.start_margin), 0.0, float(self.base_revenue_usd), 0.0
        for t in range(1, self.years + 1):
            rev *= 1 + g
            fcf = rev * (m0 + (self.fcf_margin - m0) * t / self.years)
            pv += fcf / (1 + r) ** t
        return pv + fcf * (1 + self.terminal_growth) / (r - self.terminal_growth) / (1 + r) ** self.years

    def implied_cagr_pct(self, lo: float = -60.0, hi: float = 300.0) -> float:
        """The CAGR whose EV equals today's EV: the rightmost sign change of EV(g) - EV on an 80-step grid, refined by a direction-aware bisection, so a
        negative start margin (EV(g) not monotonic) cannot steer it to a wrong bracket; clamped to lo / hi when EV(g) never crosses today's EV."""
        f = lambda g: self.ev_at(g) - self.ev_usd   # noqa: E731
        grid = [lo + (hi - lo) * i / 80 for i in range(81)]
        vals = [f(g) for g in grid]
        cross = [i for i in range(80) if (vals[i] <= 0) != (vals[i + 1] <= 0)]
        if not cross: return lo if vals[0] > 0 else hi
        a, b, fa = grid[cross[-1]], grid[cross[-1] + 1], vals[cross[-1]]
        for _ in range(100):
            mid = (a + b) / 2
            if ((fm := f(mid)) <= 0) == (fa <= 0): a, fa = mid, fm
            else: b = mid
        return round((a + b) / 2, 3)

    def analyze(self, *, evidence_cagr_pct: float, price: float, shares: float, net_debt_usd: float = 0.0, scenarios: Mapping[str, float] | None = None,
                probabilities: Mapping[str, float] | None = None, net_share_change_yoy_pct: float = 0.0) -> dict[str, Any]:
        """Expectation gap (evidence CAGR - market-implied CAGR), Bear / Base / Bull fair value with 12M and 36M price-growth percentages, asymmetric payoff
        bull upside / max(bear downside, 5 %), a capped fractional-Kelly reference and a discount-rate x CAGR sensitivity matrix.
        12M = one third of the log gap closed plus one year at the discount rate; 36M = the full gap plus three years; both net of share dilution."""
        if not (cp.pos_float(price) and cp.pos_float(shares)): raise ValueError("REVERSE_DCF_ANALYZE_INPUTS_INVALID")
        nsc = cp.finite_float(net_share_change_yoy_pct)
        if nsc is None or nsc <= -95.0: raise ValueError("REVERSE_DCF_ANALYZE_INPUTS_INVALID")
        sc = dict(scenarios or {"bear": evidence_cagr_pct - 15.0, "base": evidence_cagr_pct, "bull": evidence_cagr_pct + 15.0})
        pr = dict(probabilities or dict(SCENARIO_KEYS))
        if cp.finite_float(evidence_cagr_pct) is None or any(cp.finite_float(g) is None for g in sc.values()): raise ValueError("REVERSE_DCF_SCENARIO_NOT_FINITE")
        if any((p := cp.finite_float(v)) is None or not 0.0 <= p <= 1.0 for v in pr.values()) or sum(pr.values()) > 1 + 1e-9: raise ValueError("REVERSE_DCF_PROBABILITIES_INVALID")
        r, dil = self.discount_rate, 1 + nsc / 100
        ratio = lambda g, rate=None: max((self.ev_at(g, rate) - net_debt_usd) / shares / price, 0.0)   # noqa: E731
        out_sc = {}
        for k, g in sc.items():
            vr = ratio(g)
            out_sc[k] = {"cagr_pct": round(g, 3), "fair_value_per_share": round(vr * price, 4), "m12_pct": round((vr ** (1 / 3) * (1 + r) / dil - 1) * 100, 1),
                         "m36_pct": round((vr * (1 + r) ** 3 / dil ** 3 - 1) * 100, 1)}
        implied = self.implied_cagr_pct()
        bull, bear = out_sc.get("bull", {}).get("m36_pct", 0.0), out_sc.get("bear", {}).get("m36_pct", 0.0)
        payoff = round(bull / max(-bear, MIN_BEAR_PCT), 2)
        p_up = sum(float(pr.get(k, 0.0)) for k, v in out_sc.items() if v["m36_pct"] > 0)
        kelly = (p_up - (1 - p_up) / payoff) if payoff > 0 else 0.0
        low_rate = min(r, max(round(r - 0.01, 4), round(max(0.0, self.terminal_growth) + 0.0025, 4)))   # above the terminal growth, never above r
        rates, cagrs = [low_rate, r, round(r + 0.01, 4)], [sc.get("base", evidence_cagr_pct) + d for d in (-10.0, 0.0, 10.0)]
        return {"market_implied_cagr_pct": implied, "evidence_cagr_pct": evidence_cagr_pct, "expectation_gap_pct": round(evidence_cagr_pct - implied, 3),
                "scenarios": out_sc, "probabilities": pr, "asymmetric_payoff_ratio": payoff, "raw_kelly": round(max(kelly, 0.0), 4),
                "kelly_fraction_ref": round(min(max(kelly * KELLY_FRACTION, 0.0), KELLY_CAP), 4), "kelly_cap": KELLY_CAP, "workbench_only": True,
                "sensitivity": {"discount_rates": rates, "cagr_pct": cagrs, "upside_pct": [[round((ratio(g, rt) - 1) * 100, 1) for g in cagrs] for rt in rates]},
                "assumptions": {"years": self.years, "fcf_margin": self.fcf_margin, "start_margin": self.start_margin, "discount_rate": r, "terminal_growth": self.terminal_growth}}


def steady_state_ev_ue(cagr_pct: float, gp_usd: float, eta: float, pv_burn_usd: float = 0.0, r: float = 0.10, g_t: float = 0.03) -> float:
    """Steady-state unit-economics EV(g): GP_0 * (1+g)^t * eta * (t/5) discounted over t=1..5 plus terminal value minus g-independent PV_burn."""
    if not all(cp.finite_float(v) is not None for v in (cagr_pct, gp_usd, eta, pv_burn_usd, r, g_t)):
        raise ValueError("STEADY_STATE_EV_INPUTS_INVALID")
    x = 1.0 + float(cagr_pct) / 100.0
    if gp_usd <= 0 or eta <= 0 or x <= 0 or g_t <= -1.0 or r <= max(-1.0, g_t):
        raise ValueError("STEADY_STATE_EV_INPUTS_INVALID")
    pv = sum(float(gp_usd) * (x ** t) * float(eta) * (t / 5.0) / ((1.0 + r) ** t) for t in range(1, 6))
    tv = float(gp_usd) * (x ** 5) * float(eta) * (1.0 + g_t) / ((r - g_t) * ((1.0 + r) ** 5))
    return pv + tv - float(pv_burn_usd)


def _resolve_eta(archetype: str, cfg: Mapping[str, Any] | None = None) -> float:
    doc = cfg if cfg is not None else (cp.safe_read_json(ARCHETYPE_CONFIG, {}) or {})
    se = doc.get("steady_state_eta") if isinstance(doc, Mapping) else None
    if isinstance(se, Mapping):
        if (v := cp.pos_float(se.get(archetype) or se.get("default"))) is not None: return v
    elif (v := cp.pos_float(se)) is not None:
        return v
    arch_eta = (((doc.get("archetypes") or {}).get(archetype) or {}).get("steady_state_eta")) if isinstance(doc, Mapping) else None
    return cp.pos_float(arch_eta) or DEFAULT_STEADY_ETA.get(archetype, 0.28)


def _pick_usd(c: Mapping[str, Any], key: str, fx: float, *alts: str) -> float | None:
    m = c.get("metrics") if isinstance(c.get("metrics"), Mapping) else {}
    if (u := cp.finite_float(c.get(f"{key}_usd"))) is not None: return u
    for k in (key, *alts):
        if (v := cp.finite_float(c.get(k))) is not None: return v * fx
        if (v := cp.finite_float(m.get(k))) is not None: return v * fx
    return None


def _runway_quarters(c: Mapping[str, Any], fx: float = 1.0) -> float | None:
    fcf, cfo, cash = _pick_usd(c, "fcf_ttm", fx), _pick_usd(c, "cfo_ttm", fx, "cfo"), _pick_usd(c, "cash", fx)
    if (cfo is not None and cfo >= 0) or (fcf is not None and fcf >= 0): return 99.0
    burn = fcf if (fcf is not None and fcf < 0) else (cfo if (cfo is not None and cfo < 0) else None)
    if burn is not None and burn < 0 and cash is not None and cash >= 0: return round(cash / (abs(burn) / 4.0), 2)
    rw = cp.finite_float(c.get("runway_quarters"))
    return rw if rw is not None and rw >= 0 else None


def _pv_burn(fcf_usd: float | None, r: float) -> float:
    burn = max(0.0, -(fcf_usd if fcf_usd is not None else 0.0))
    return sum(burn * (1.0 - t / 4.0) / ((1.0 + r) ** t) for t in (1, 2, 3))


def _bisect_ue(ev_usd: float, gp_usd: float, eta: float, pv_burn_usd: float, r: float, g_t: float, lo: float = -60.0, hi: float = 300.0) -> float:
    f = lambda g: steady_state_ev_ue(g, gp_usd, eta, pv_burn_usd, r, g_t) - ev_usd   # noqa: E731
    if f(lo) >= 0: return lo
    if f(hi) <= 0: return hi
    a, b = lo, hi
    for _ in range(100):
        mid = 0.5 * (a + b)
        if f(mid) <= 0: a = mid
        else: b = mid
    return round(0.5 * (a + b), 3)


def implied_expectation_only(c: Mapping[str, Any], mult: Mapping[str, Any] | None, bridge: Mapping[str, Any],
                             archetype: str = "HARDWARE_SUPPLY_BOTTLENECK", *, cfg: Mapping[str, Any] | None = None,
                             oos_stats: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Frontier D regime when GP > 0 without confirmed positive FCF/EBIT: bisects steady_state_ev_ue for market-implied CAGR, emits no target price."""
    fx, r, g_t = cp.pos_float(c.get("fin_fx")) or 1.0, 0.10, 0.03
    gp_usd = _pick_usd(c, "gross_profit_ttm", fx, "gross_profit")
    ev_usd = cp.pos_float((mult or {}).get("ev_usd")) or cp.pos_float(c.get("ev_usd"))
    if ev_usd is None and cp.pos_float(c.get("price")) and cp.pos_float(c.get("shares")):
        ev_usd = cp.pos_float(float(c["price"]) * float(c["shares"]) * (cp.pos_float(c.get("fx_rate")) or 1.0) + (cp.finite_float(c.get("net_debt")) or 0.0) * fx)
    if not (gp_usd and gp_usd > 0 and ev_usd and ev_usd > 0): raise ValueError("IMPLIED_EXPECTATION_INPUTS_INVALID")
    eta, fcf_usd = _resolve_eta(archetype, cfg), _pick_usd(c, "fcf_ttm", fx)
    pv_burn = _pv_burn(fcf_usd, r)
    rw = _runway_quarters(c, fx)
    rw_crit = rw is not None and rw < 6.0
    flags = ["RUNWAY_CRITICAL"] if rw_crit else []
    g_imp = _bisect_ue(ev_usd, gp_usd, eta, pv_burn, r, g_t)
    waccs, etas = [0.08, 0.10, 0.12], [round(eta * 0.75, 4), round(eta, 4), round(eta * 1.25, 4)]
    sens = {"discount_rates": waccs, "etas": etas, "implied_cagr_pct": [[_bisect_ue(ev_usd, gp_usd, e_i, _pv_burn(fcf_usd, w_i), w_i, g_t) for e_i in etas] for w_i in waccs]}
    g_raw = cp.finite_float((bridge or {}).get("growth_pct"))
    if g_raw is None and (ry := cp.finite_float(c.get("revenue_yoy"))) is not None: g_raw = ry * 100.0
    nsc = cp.finite_float(c.get("net_share_change_yoy_pct")) or 0.0
    dil = 1.0 + nsc / 100.0
    g_adj = ((1.0 + g_raw / 100.0) / dil - 1.0) * 100.0 if g_raw is not None and dil > 0.05 else None
    ev_gp_g = round((ev_usd / gp_usd) / g_adj, 4) if g_adj is not None and g_adj > 0 else None
    ev_cagr = round(min(max(g_raw, EVIDENCE_CAGR_BOUNDS[0]), EVIDENCE_CAGR_BOUNDS[1]), 3) if g_raw is not None else None
    gap = round(ev_cagr - g_imp, 3) if ev_cagr is not None else None
    if rw_crit or gap is None or gap <= 0 or (c.get("vetoes") or ()): raw_k, kelly_ref = 0.0, 0.0
    else:
        raw_k = round(min(1.0, gap / 100.0), 6)
        kelly_ref = min(0.05, calibrate_kelly_v5(raw_k, oos_stats, regime="IMPLIED_EXPECTATION_ONLY", vetoes=c.get("vetoes") or ()))
    return {"valuation_regime": "IMPLIED_EXPECTATION_ONLY", "mode": "IMPLIED_EXPECTATION_ONLY", "margin_basis": "ARCHETYPE_GP_CONVERSION_UNCONFIRMED",
            "target_price": None, "fair_value_per_share": None, "scenarios": None, "market_implied_cagr_pct": g_imp,
            "evidence_cagr_pct": ev_cagr, "expectation_gap_pct": gap, "steady_state_eta": round(eta, 4), "pv_burn_usd": round(pv_burn, 2),
            "ev_gp_to_growth": ev_gp_g, "runway_quarters": rw, "runway_critical": rw_crit, "flags": flags,
            "asymmetric_payoff_ratio": None, "raw_kelly": raw_k, "kelly_fraction_ref": kelly_ref, "kelly_cap": 0.0 if rw_crit else 0.05,
            "workbench_only": True, "archetype": archetype, "sensitivity": sens,
            "inputs": {"margin_basis": "ARCHETYPE_GP_CONVERSION_UNCONFIRMED", "steady_state_eta": round(eta, 4), "gp_usd": round(gp_usd, 2),
                       "pv_burn_usd": round(pv_burn, 2), "discount_rate": r, "terminal_growth": g_t}}


EVIDENCE_CAGR_BOUNDS, NOPAT_PROXY = (-20.0, 30.0), 0.79   # a trailing YoY is faded into a 5-year evidence CAGR inside these bounds; EBIT x (1 - 21 %) when FCF is unknown


def _bridge_signals(c: Mapping[str, Any], tw: Mapping[str, Any]) -> list[dict[str, Any]]:
    out = [{"tier": 1, "growth_pct": round(float(c["revenue_yoy"]) * 100, 3), "label": "revenue_yoy", "source": c.get("revenue_source")}] if cp.finite_float(c.get("revenue_yoy")) is not None else []
    if cp.finite_float(c.get("rpo_yoy")) is not None: out.append({"tier": 1, "growth_pct": round(float(c["rpo_yoy"]) * 100, 3), "label": "rpo_yoy", "source": "company_deep_reports (SEC XBRL)"})
    if isinstance(t := tw.get(c["symbol"]), Mapping) and cp.finite_float(t.get("monthly_yoy")) is not None:
        out.append({"tier": 1, "growth_pct": round(float(t["monthly_yoy"]) * 100, 3), "label": f"tw_monthly_revenue_yoy {t.get('latest_month')}", "source": t.get("source_url")})
    return out


def candidate_valuation(c: Mapping[str, Any], tw: Mapping[str, Any] | None = None, *, archetype: str = "HARDWARE_SUPPLY_BOTTLENECK",
                        cfg: Mapping[str, Any] | None = None, oos_stats: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Bridge, FX-adjusted multiples and multi-regime valuation (POSITIVE_CASHFLOW, IMPLIED_EXPECTATION_ONLY, PRE_COMMERCIAL_NO_FUNDAMENTAL_ANCHOR)."""
    bridge, skipped, mult, val = order_growth_bridge(_bridge_signals(c, tw or {})), [], None, None
    arch = str(c.get("archetype") or archetype)
    price, shares, px_fx, fin_fx = (cp.pos_float(c.get(k)) for k in ("price", "shares", "fx_rate", "fin_fx"))
    nsc, rev, gp, fcf, oi = (cp.finite_float(c.get(k)) for k in ("net_share_change_yoy_pct", "revenue_ttm", "gross_profit_ttm", "fcf_ttm", "operating_income_ttm"))
    if gp is None: gp = cp.finite_float(c.get("gross_profit"))
    if not (price and shares and px_fx): skipped.append("MULTIPLES_NO_PRICE_SHARES_FX")
    else:
        mult = multiples(price=price, shares=shares, px_fx=px_fx, fin_fx=fin_fx or 1.0, net_debt=(c.get("net_debt") or 0.0) if fin_fx else 0.0, fcf_ttm=fcf if fin_fx else None,
                         revenue_cagr_pct=bridge["growth_pct"], net_share_change_yoy_pct=nsc)
        mult.update({"net_debt_included": bool(fin_fx and c.get("net_debt") is not None), "trailing_basis": c.get("revenue_basis"),
                     **{f"ev_ttm_{k}": round(mult["ev_usd"] / (v * fin_fx), 2) if fin_fx and v and v > 0 else None
                        for k, v in (("revenue", rev), ("gross_profit", gp), ("ebit", oi))}})
    margin, basis = ((fcf / rev, "FCF_TTM_MARGIN") if fcf and rev and fcf > 0 and rev > 0 else (oi / rev * NOPAT_PROXY, "EBIT_MARGIN_X_0.79_NOPAT_PROXY") if oi and rev and oi > 0 and rev > 0 else (None, None))
    g, vetoes = bridge["growth_pct"], tuple(c.get("vetoes") or ())
    if margin is not None:
        if mult is None or not (rev and rev > 0 and fin_fx): skipped.append("REVERSE_DCF_NO_REVENUE_OR_FX")
        elif mult["ev_usd"] <= 0: skipped.append("REVERSE_DCF_EV_NONPOSITIVE")
        elif g is None: skipped.append("REVERSE_DCF_NO_GROWTH_EVIDENCE")
        else:
            ev_cagr = min(max(g, EVIDENCE_CAGR_BOUNDS[0]), EVIDENCE_CAGR_BOUNDS[1])
            try:
                val = ReverseDCFEngine(ev_usd=mult["ev_usd"], base_revenue_usd=rev * fin_fx, fcf_margin=round(min(margin, 0.6), 4)).analyze(
                    evidence_cagr_pct=round(ev_cagr, 3), price=price * px_fx, shares=shares, net_debt_usd=(c.get("net_debt") or 0.0) * fin_fx, net_share_change_yoy_pct=nsc or 0.0)
                sc = val.get("scenarios") or {}
                fvs = [cp.finite_float((sc.get(k) or {}).get("fair_value_per_share")) for k in ("bear", "base", "bull")]
                if all(v is not None for v in fvs) and 0.0 < fvs[0] < fvs[1] < fvs[2]:
                    val["target_price"], val["fair_value_per_share"] = fvs[1], fvs[1]
                else:
                    val["scenarios"], val["target_price"], val["fair_value_per_share"] = None, None, None
                    val.setdefault("flags", []).append("SCENARIOS_NON_MONOTONE_OR_NONPOSITIVE")
                rw = _runway_quarters(c, fin_fx)
                rw_crit = rw is not None and rw < 6.0
                if rw_crit: val.setdefault("flags", []).append("RUNWAY_CRITICAL")
                val.update({"valuation_regime": "POSITIVE_CASHFLOW", "mode": "POSITIVE_CASHFLOW", "archetype": arch,
                            "runway_quarters": rw, "runway_critical": rw_crit,
                            "kelly_fraction_ref": 0.0 if rw_crit else calibrate_kelly_v5(val.get("raw_kelly", 0.0), oos_stats, regime="POSITIVE_CASHFLOW", vetoes=vetoes)})
                val["inputs"] = {"margin_basis": basis, "base_revenue_basis": c.get("revenue_basis"), "evidence_growth_raw_pct": g, "evidence_cagr_capped": ev_cagr != g, "fcf_margin_cap": 0.6}
            except ValueError as err: skipped.append(f"REVERSE_DCF_{err}")
    elif gp is not None and gp > 0 and rev is not None and rev > 0:
        if mult is None or not fin_fx: skipped.append("REVERSE_DCF_NO_REVENUE_OR_FX")
        elif mult["ev_usd"] <= 0: skipped.append("REVERSE_DCF_EV_NONPOSITIVE")
        else:
            val = implied_expectation_only(c, mult, bridge, archetype=arch, cfg=cfg, oos_stats=oos_stats)
    else:
        rw = _runway_quarters(c, fin_fx or 1.0)
        rw_crit = rw is not None and rw < 6.0
        val = {"valuation_regime": "PRE_COMMERCIAL_NO_FUNDAMENTAL_ANCHOR", "mode": "PRE_COMMERCIAL_NO_FUNDAMENTAL_ANCHOR", "target_price": None,
               "fair_value_per_share": None, "scenarios": None, "market_implied_cagr_pct": None, "evidence_cagr_pct": round(g, 3) if g is not None else None,
               "expectation_gap_pct": None, "asymmetric_payoff_ratio": None, "runway_quarters": rw, "runway_critical": rw_crit,
               "flags": ["RUNWAY_CRITICAL"] if rw_crit else [], "kelly_fraction_ref": 0.0, "kelly_cap": KELLY_CAP, "workbench_only": True, "archetype": arch}
    return {"bridge": bridge, "multiples": mult, "valuation": val, "skipped": skipped}


def workbench_payload(root: Path, as_of: Any, out_dir: Path | None = None) -> dict[str, Any]:
    from datetime import date
    import global_universe as gu
    day = as_of if isinstance(as_of, date) else date.fromisoformat(str(as_of))
    facts = gu.runtime_facts(Path(root), day)
    return {"available": True, "by_symbol": {c["symbol"]: candidate_valuation(c, facts.get("tw_monthly")) for c in facts["candidates"]},
            "methods": ["order_growth_bridge", "ev_ntm_revenue", "ev_ntm_gross_profit", "ev_ntm_ebit", "ev_ttm_revenue", "fcf_yield", "reverse_dcf", "implied_expectation_only"], "as_of": str(as_of)}
