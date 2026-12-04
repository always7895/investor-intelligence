#!/usr/bin/env python3
"""v4.0 cross-industry Serenity archetypes (config/serenity-industry-archetypes-v1.json).

classify_archetype maps any listed stock into one of six archetypes (SIC prefix, industry keywords, metric shape, default),
archetype_checks runs the archetype-specific evidence rules, ForensicQualityEngine flags accrual and working-capital anomalies,
SupplyChainLeadGraph propagates dated upstream signals into downstream confidence (never past a failed Tier-1 gate), and
evidence_scorecard / map_phase give a traceable 5-dimension view. A missing input is a named reason code, never a default pass.
"""
from __future__ import annotations

import json, math, re
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, Mapping

import core_primitives as cp

CONFIG = Path(__file__).resolve().parent.parent / "config" / "serenity-industry-archetypes-v1.json"
ARCHETYPES = ("HARDWARE_SUPPLY_BOTTLENECK", "SOFTWARE_CLOUD_NETWORK", "BIOTECH_PHARMA_MEDTECH", "ENERGY_COMMODITY_CYCLICAL", "FINANCIAL_EXCHANGE_INFRA", "CONSUMER_BRAND_PLATFORM")
# (code, metric key or tuple of fallbacks, operator, threshold key); keys starting with "_" are derived in _derived()
RULES: dict[str, tuple[tuple[str, Any, str, str | None], ...]] = {
    "HARDWARE_SUPPLY_BOTTLENECK": (("GM_EXPANDING", "gross_margin_change", ">=", "gm_expand_min"), ("RPO_PREPAYMENT_RISING", ("rpo_yoy", "prepayment_yoy"), ">=", "rpo_yoy_min"),
                                   ("INVENTORY_ALIGNED", "_inv_gap", "<=", "working_capital_gap_max"), ("RECEIVABLES_ALIGNED", "_ar_gap", "<=", "working_capital_gap_max"),
                                   ("CAPEX_EXPANSION", "capex_to_revenue", ">=", "capex_to_revenue_min")),
    "SOFTWARE_CLOUD_NETWORK": (("RULE_OF_40", "_rule40", ">=", "rule_of_40_min"), ("GM_SOFTWARE_GRADE", "gross_margin", ">=", "gross_margin_min"),
                               ("RPO_GROWTH", ("rpo_yoy", "crpo_yoy"), ">=", "rpo_yoy_min"), ("SBC_CONTROLLED", "sbc_to_revenue", "<=", "sbc_to_revenue_max")),
    "BIOTECH_PHARMA_MEDTECH": (("CASH_RUNWAY_OK", "_runway", ">=", "min_runway_quarters"), ("COMMERCIAL_RAMP", ("revenue_qoq_step", "revenue_yoy"), ">=", "commercial_step_change_min"),
                               ("REGULATORY_CATALYST", "catalyst", "true", None), ("DILUTION_CONTROLLED", "shares_yoy", "<", "toxic_dilution_yoy_max")),
    "ENERGY_COMMODITY_CYCLICAL": (("SUPPLY_CAPEX_DISCIPLINE", "capex_yoy", "<=", "capex_growth_max"), ("GM_BELOW_PEAK_PERCENTILE", "_gm_pct", "<", "peak_gm_percentile")),
    "FINANCIAL_EXCHANGE_INFRA": (("ROE_ROTCE_STRONG", "_roe", ">=", "roe_min"), ("NET_REVENUE_GROWTH", ("net_revenue_yoy", "revenue_yoy"), ">=", "net_revenue_yoy_min"),
                                 ("OPERATING_LEVERAGE", "operating_leverage", ">=", "operating_leverage_min"), ("CAPITAL_RATIO_OK", "capital_ratio", ">=", "capital_ratio_min")),
    "CONSUMER_BRAND_PLATFORM": (("GM_PRICING_POWER", "gross_margin", ">=", "gm_pricing_min"), ("INVENTORY_TURNS_OK", "inventory_turns", ">=", "inventory_turns_min"),
                                ("CASH_CONVERSION", "_cfo_ni", ">=", "cfo_to_ni_min"), ("ROIC_STRONG", "roic", ">=", "roic_min"), ("NET_BUYBACK", "net_buyback_yield", ">=", "net_buyback_yield_min")),
}
_OPS = {">=": lambda v, t: v >= t, "<=": lambda v, t: v <= t, "<": lambda v, t: v < t}


@lru_cache(maxsize=4)
def load_config(path: Path = CONFIG) -> dict[str, Any]:
    doc = cp.read_json(Path(path), max_bytes=1_000_000, strict_dup=True)
    if set(doc.get("archetypes") or {}) != set(ARCHETYPES) or doc.get("default_archetype") not in ARCHETYPES: raise ValueError("ARCHETYPE_CONFIG_INVALID")
    return doc


def _f(m: Mapping[str, Any], key: str) -> float | None:
    return cp.finite_float(m.get(key))


def _kw_hits(text: str, keywords: Iterable[str]) -> list[str]:
    t = text.lower()
    return [k for k in keywords if (re.search(rf"(?<![a-z]){re.escape(k)}(?![a-z])", t) if k.isascii() else k in t)]


def _sic_digits(sic: Any) -> str:
    """Clean SIC digits: positive int zero-padded to 4 (100 -> '0100'), ASCII digit string as is; bool, float and anything else -> ''."""
    if isinstance(sic, bool) or not isinstance(sic, (int, str)): return ""
    if isinstance(sic, int): return f"{sic:04d}" if sic > 0 else ""
    s = sic.strip()
    return s if s.isascii() and s.isdigit() else ""


def classify_archetype(symbol: str, sic: Any = None, industry_text: str = "", metrics: Mapping[str, Any] | None = None, cfg: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """{symbol, archetype, basis, evidence}; basis is SIC, KEYWORD, METRIC_SHAPE or DEFAULT (reason ARCHETYPE_DEFAULT_NO_EVIDENCE). Deterministic."""
    cfg = cfg or load_config(); sym = str(symbol or "").upper(); digits = _sic_digits(sic)
    for n in (4, 3, 2):
        if len(digits) >= n and (hit := cfg["sic_prefix"].get(digits[:n])): return {"symbol": sym, "archetype": hit, "basis": "SIC", "evidence": [f"SIC_{digits[:n]}"]}
    if str(industry_text or "").strip():
        hits = {a: _kw_hits(str(industry_text), cfg["archetypes"][a]["keywords"]) for a in ARCHETYPES}
        best = max(ARCHETYPES, key=lambda a: (len(hits[a]), -ARCHETYPES.index(a)))
        if hits[best]: return {"symbol": sym, "archetype": best, "basis": "KEYWORD", "evidence": hits[best][:3]}
    gm = _f(metrics or {}, "gross_margin")
    if gm is not None and gm >= cfg["archetypes"]["SOFTWARE_CLOUD_NETWORK"]["thresholds"]["gross_margin_min"]:
        return {"symbol": sym, "archetype": "SOFTWARE_CLOUD_NETWORK", "basis": "METRIC_SHAPE", "evidence": ["GROSS_MARGIN_SOFTWARE_GRADE"]}
    return {"symbol": sym, "archetype": cfg["default_archetype"], "basis": "DEFAULT", "evidence": ["ARCHETYPE_DEFAULT_NO_EVIDENCE"]}


def _derived(m: Mapping[str, Any], th: Mapping[str, Any]) -> dict[str, float | None]:
    rev, inv, ar, fcf_m = _f(m, "revenue_yoy"), _f(m, "inventory_yoy"), _f(m, "ar_yoy"), _f(m, "fcf_margin")
    runway, cfo, cash = _f(m, "runway_quarters"), _f(m, "cfo_ttm"), _f(m, "cash")
    if runway is None and cfo is not None: runway = 99.0 if cfo >= 0 else (cash / (abs(cfo) / 4.0) if cash is not None and cash >= 0 else None)   # 99 = self-funded
    gm, hist = _f(m, "gross_margin"), [x for x in (cp.finite_float(v) for v in (m.get("gm_history") or ())) if x is not None]
    gm_pct = sum(h <= gm for h in hist) / len(hist) if gm is not None and len(hist) >= int(th.get("min_gm_history", 3)) else None
    ni, cfo_q = _f(m, "net_income"), _f(m, "cfo")
    return {"_inv_gap": None if rev is None or inv is None else inv - rev, "_ar_gap": None if rev is None or ar is None else ar - rev,
            "_rule40": None if rev is None or fcf_m is None else rev + fcf_m, "_runway": runway, "_gm_pct": gm_pct,
            "_roe": _f(m, "roe") if _f(m, "roe") is not None else _f(m, "rotce"), "_cfo_ni": cfo_q / ni if cfo_q is not None and ni is not None and ni > 0 else None}


def archetype_checks(archetype: str, metrics: Mapping[str, Any] | None, cfg: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """{passed, failed, missing, blocks, bypassed} reason codes of the archetype rules."""
    cfg = cfg or load_config(); m = dict(metrics or {}); th = cfg["archetypes"][archetype]["thresholds"]; d = _derived(m, th)
    out: dict[str, list[str]] = {"passed": [], "failed": [], "missing": [], "blocks": [], "bypassed": []}
    for code, key, op, tkey in RULES[archetype]:
        keys = key if isinstance(key, tuple) else (key,)
        if op == "true":
            if m.get(keys[0]) is None: out["missing"].append(f"MISSING_{keys[0].upper()}")
            else: out["passed" if m.get(keys[0]) is True else "failed"].append(code if m.get(keys[0]) is True else f"NOT_{code}")
            continue
        val = next((v for k in keys if (v := d[k] if k.startswith("_") else _f(m, k)) is not None), None)
        if val is None: out["missing"].append(f"MISSING_{keys[0].strip('_').upper()}"); continue
        out["passed" if _OPS[op](val, float(th[tkey])) else "failed"].append(code if _OPS[op](val, float(th[tkey])) else f"NOT_{code}")
    if archetype == "BIOTECH_PHARMA_MEDTECH":
        if d["_runway"] is not None and d["_runway"] < float(th["min_runway_quarters"]): out["blocks"].append("RUNWAY_BELOW_MIN")
        if m.get("toxic_financing") is True or ((sy := _f(m, "shares_yoy")) is not None and sy >= float(th["toxic_dilution_yoy_max"])): out["blocks"].append("TOXIC_DILUTION_BLOCK")
    elif archetype == "ENERGY_COMMODITY_CYCLICAL" and d["_gm_pct"] is not None:
        if d["_gm_pct"] >= float(th["peak_gm_percentile"]): out["blocks"].append("CYCLICAL_PEAK_TRAP")
        elif d["_gm_pct"] <= float(th["trough_gm_percentile"]) and (_f(m, "gross_margin_change") or 0.0) > 0: out["passed"].append("CYCLICAL_INFLECTION_BOTTOM")
    elif archetype == "FINANCIAL_EXCHANGE_INFRA": out["bypassed"].append("GROSS_MARGIN_NOT_APPLICABLE")
    return out


class ForensicQualityEngine:
    """Sloan accrual ratio, Beneish-style AR/inventory divergence and margin anomaly, incremental operating margin inflection."""
    def __init__(self, cfg: Mapping[str, Any] | None = None):
        self.th = (cfg or load_config())["forensic"]

    def evaluate(self, m: Mapping[str, Any]) -> dict[str, Any]:
        flags, missing = [], []
        ni, cfo, assets = _f(m, "net_income"), _f(m, "cfo"), _f(m, "total_assets")
        sloan = (ni - cfo) / assets if ni is not None and cfo is not None and assets and assets > 0 else None
        if sloan is None: missing.append("MISSING_SLOAN_INPUTS")
        elif sloan > float(self.th["sloan_accrual_max"]): flags.append("SLOAN_ACCRUAL_HIGH")
        rev = _f(m, "revenue_yoy"); gap = float(self.th["divergence_gap"])
        for key, flag in (("ar_yoy", "AR_DIVERGENCE"), ("inventory_yoy", "INVENTORY_DIVERGENCE")):
            v = _f(m, key)
            if v is None or rev is None: missing.append(f"MISSING_{key.upper()}")
            elif v - rev > gap: flags.append(flag)
        if (_f(m, "gross_margin_change") or 0.0) >= float(self.th["margin_anomaly_gm_jump"]) and {"AR_DIVERGENCE", "INVENTORY_DIVERGENCE"} & set(flags): flags.append("MARGIN_ANOMALY")
        ebit, ebit0, r1, r0 = _f(m, "ebit"), _f(m, "ebit_prior"), _f(m, "revenue"), _f(m, "revenue_prior")
        iom = (ebit - ebit0) / (r1 - r0) if None not in (ebit, ebit0, r1, r0) and r1 - r0 > 0 else None
        if iom is None: missing.append("MISSING_INCREMENTAL_MARGIN_INPUTS")
        elif r1 > 0 and iom > 0 and iom >= ebit / r1 + float(self.th["incremental_margin_lift"]): flags.append("INCREMENTAL_MARGIN_INFLECTION")
        return {"sloan_accrual": None if sloan is None else round(sloan, 6), "incremental_operating_margin": None if iom is None else round(iom, 6), "flags": flags, "missing": missing}


_RISK_RELS = ("depend on", "reliance on", "sole source")


class SupplyChainLeadGraph:
    """links: [{upstream, downstream, lead_days 15..90, weight 0..1}]. An upstream signal dated t (strength -1..1) peaks downstream at t + lead_days;
    only signals dated <= asof count (point in time). Risk-factor / dependency links and out-of-window links are rejected; hub out-degree >= 4 is damped."""
    def __init__(self, links: Iterable[Mapping[str, Any]], cfg: Mapping[str, Any] | None = None):
        g = (cfg or load_config())["lead_graph"]; self.max_boost = float(g["max_confidence_boost"]); self.links, self.rejected = [], []
        for ln in links:
            lead, w = cp.finite_float(ln.get("lead_days")), cp.finite_float(ln.get("weight", 1.0))
            sec = str(ln.get("source_section") or "").upper()
            rel = " ".join(str(ln.get(k) or "") for k in ("relation", "text", "evidence", "notes", "reason")).lower()
            bad_src = sec in {"ITEM_1A", "RISK_FACTORS"} or any(tok in rel for tok in _RISK_RELS)
            ok = not bad_src and lead is not None and g["lead_days_min"] <= lead <= g["lead_days_max"] and w is not None and 0 < w <= 1 and ln.get("upstream") and ln.get("downstream")
            (self.links if ok else self.rejected).append({"upstream": str(ln.get("upstream")).upper(), "downstream": str(ln.get("downstream")).upper(), "lead_days": lead, "weight": w})
        out_deg: dict[str, int] = {}
        for ln in self.links: out_deg[ln["upstream"]] = out_deg.get(ln["upstream"], 0) + 1
        for ln in self.links: ln["weight"] = ln["weight"] / max(1.0, out_deg[ln["upstream"]] / 3.0)
        self.links.sort(key=lambda x: (x["downstream"], x["upstream"], x["lead_days"]))

    def propagate(self, signals: Mapping[str, Iterable[tuple[str, float]]], asof: str, downstream_metrics: Mapping[str, Mapping[str, Any]] | None = None) -> dict[str, dict[str, Any]]:
        day, out = date.fromisoformat(asof), {}
        for ln in self.links:
            for d_iso, strength in signals.get(ln["upstream"], ()):
                s, d = cp.finite_float(strength), cp.parse_iso_day(d_iso)
                if s is None or d is None or d > day: continue
                age = (day - d).days; closeness = 1.0 - abs(age - ln["lead_days"]) / ln["lead_days"]
                if closeness <= 0: continue
                row = out.setdefault(ln["downstream"], {"lead_confidence": 0.0, "sources": []})
                row["lead_confidence"] += ln["weight"] * max(-1.0, min(1.0, s)) * closeness; row["sources"].append(f"{ln['upstream']}@{d_iso}")
        dm_map = {str(k).upper(): v for k, v in downstream_metrics.items() if isinstance(v, Mapping)} if isinstance(downstream_metrics, Mapping) else {}
        for ds, row in out.items():
            lc = max(-1.0, min(1.0, row["lead_confidence"]))
            if (dm := dm_map.get(ds)) is not None:
                inv_y, rev_y = _f(dm, "inventory_yoy"), _f(dm, "revenue_yoy")
                if inv_y is not None and rev_y is not None and inv_y - rev_y > 0.15:
                    if lc > 0: lc = 0.0
                    row["bullwhip_blocked"] = True
                    row.setdefault("flags", []).append("LEAD_BULLWHIP_BLOCKED")
            row["lead_confidence"] = round(lc, 6)
        return out

    def adjust_confidence(self, base: float, lead_confidence: float | None, tier1_passed: bool) -> tuple[float, str]:
        if not tier1_passed: return base, "TIER1_GATE_FAILED_LEAD_IGNORED"
        if lead_confidence is None: return base, "NO_LEAD_SIGNAL"
        return round(max(0.0, min(1.0, base + self.max_boost * lead_confidence)), 6), "LEAD_ADJUSTED"


def evidence_scorecard(metrics: Mapping[str, Any] | None, checks: Mapping[str, list[str]], forensic: Mapping[str, Any], lead_confidence: float | None = None) -> dict[str, Any]:
    """Five dimensions of 0..20 points each: GROWTH, ARCHETYPE_ECONOMICS, CASH_QUALITY, CAPITAL_DISCIPLINE, LEAD_EVIDENCE. A dimension without inputs is None with a reason."""
    m, dims, reasons = dict(metrics or {}), {}, []
    yoy, prev = _f(m, "revenue_yoy"), _f(m, "revenue_yoy_prev")
    if yoy is None: dims["GROWTH"] = None; reasons.append("DIM_GROWTH_MISSING_REVENUE_YOY")
    else:
        dims["GROWTH"] = round(max(0.0, min(1.0, yoy / 0.5)) * 14 + (6 if prev is not None and yoy > prev else 0), 3)
        if prev is None: reasons.append("DIM_GROWTH_PARTIAL_NO_PRIOR_YOY")
    n_eval = len(checks.get("passed", ())) + len(checks.get("failed", ()))
    if checks.get("blocks"): dims["ARCHETYPE_ECONOMICS"] = 0.0; reasons.extend(f"DIM_ECONOMICS_BLOCK_{b}" for b in checks["blocks"])
    elif n_eval == 0: dims["ARCHETYPE_ECONOMICS"] = None; reasons.append("DIM_ECONOMICS_NO_INPUTS")
    else: dims["ARCHETYPE_ECONOMICS"] = round(20.0 * len(checks["passed"]) / n_eval, 3)
    neg = [f for f in forensic.get("flags", ()) if f != "INCREMENTAL_MARGIN_INFLECTION"]
    if forensic.get("sloan_accrual") is None: dims["CASH_QUALITY"] = None; reasons.append("DIM_CASH_QUALITY_MISSING_SLOAN")   # no CFO/balance-sheet basis: never 20 points
    else: dims["CASH_QUALITY"] = float(max(0, 20 - 6 * len(neg) - (2 if "SLOAN_ACCRUAL_HIGH" in neg else 0)))
    sy = _f(m, "shares_yoy")
    if sy is None: dims["CAPITAL_DISCIPLINE"] = None; reasons.append("DIM_CAPITAL_MISSING_SHARES_YOY")
    else: dims["CAPITAL_DISCIPLINE"] = 20.0 if sy <= 0.02 else 12.0 if sy <= 0.05 else 4.0 if sy < 0.20 else 0.0
    lc = cp.finite_float(lead_confidence)
    if lc is None: dims["LEAD_EVIDENCE"] = None; reasons.append("DIM_LEAD_NO_SIGNAL")
    else:
        dims["LEAD_EVIDENCE"] = round(max(0.0, min(1.0, lc)) * 20, 3)
        if lc < 0: reasons.append("DIM_LEAD_NEGATIVE_WARNING")
    avail = [v for v in dims.values() if v is not None]
    return {"dimensions": dims, "points": round(sum(avail), 3), "max_available": 20 * len(avail), "pct": round(sum(avail) / (20 * len(avail)), 6) if avail else None,
            "coverage": len(avail) / 5, "reasons": reasons}


def map_phase(card: Mapping[str, Any], checks: Mapping[str, list[str]], cfg: Mapping[str, Any] | None = None) -> tuple[str | None, str]:
    p = (cfg or load_config())["phase"]; blocks = set(checks.get("blocks", ()))
    if blocks & {"RUNWAY_BELOW_MIN", "TOXIC_DILUTION_BLOCK"}: return "BROKEN", "PHASE_HARD_BLOCK"
    if "CYCLICAL_PEAK_TRAP" in blocks: return "CONSENSUS", "PHASE_CYCLICAL_PEAK"
    if card["coverage"] < float(p["min_coverage"]) or card["pct"] is None: return None, "PHASE_INSUFFICIENT_EVIDENCE"
    if card["pct"] >= float(p["commercial_pct"]) and (card["dimensions"].get("GROWTH") or 0) >= float(p["growth_dim_commercial_min"]): return "COMMERCIAL_VALIDATION", "PHASE_EVIDENCE"
    return ("EARLY_VALIDATION" if card["pct"] >= float(p["early_pct"]) else "DISCOVERY"), "PHASE_EVIDENCE"


def assess(symbol: str, sic: Any = None, industry_text: str = "", metrics: Mapping[str, Any] | None = None, *, lead_confidence: float | None = None, cfg: Mapping[str, Any] | None = None) -> dict[str, Any]:
    cfg = cfg or load_config(); cls = classify_archetype(symbol, sic, industry_text, metrics, cfg)
    checks = archetype_checks(cls["archetype"], metrics, cfg); forensic = ForensicQualityEngine(cfg).evaluate(metrics or {})
    card = evidence_scorecard(metrics, checks, forensic, lead_confidence); phase, why = map_phase(card, checks, cfg)
    return {**cls, "checks": checks, "forensic": forensic, "scorecard": card, "phase": phase, "phase_reason": why}


def log_asinh_sigmoid(x: float, mu: float, tau: float) -> float:
    """Non-saturating log-asinh sigmoid strictly monotonic in x over (-inf, +inf) -> (0, 1)."""
    if not (isinstance(tau, (int, float)) and not isinstance(tau, bool) and math.isfinite(tau) and tau > 0):
        raise ValueError("TAU_MUST_BE_POSITIVE")
    w = math.asinh((float(x) - float(mu)) / float(tau))
    return 0.5 * (1.0 + w / math.sqrt(1.0 + w * w))


def _shares_yoy(m: Mapping[str, Any]) -> float | None:
    sy = _f(m, "shares_yoy")
    if sy is not None: return sy
    nsc = _f(m, "net_share_change_yoy_pct")
    return None if nsc is None else nsc / 100.0


def organic_growth_haircut(metrics: Mapping[str, Any]) -> tuple[float | None, float, list[str]]:
    """Discount inorganic M&A roll-up spikes and 1Q milestone mirages; preserves verified organic splits."""
    m = metrics or {}
    rev_yoy, rev_prev = _f(m, "revenue_yoy"), _f(m, "revenue_yoy_prev")
    if rev_yoy is None: return None, 1.0, []
    assets_yoy, gw_delta = _f(m, "assets_yoy"), _f(m, "goodwill_delta")
    if gw_delta is None and (gw := _f(m, "goodwill")) is not None and (gw0 := _f(m, "goodwill_prior")) is not None:
        gw_delta = gw - gw0
    prior_rev, rev_cur = _f(m, "revenue_prior"), _f(m, "revenue")
    rev_delta = _f(m, "rev_delta")
    if rev_delta is None: rev_delta = _f(m, "revenue_delta")
    if rev_delta is None and rev_cur is not None and prior_rev is not None: rev_delta = rev_cur - prior_rev
    ocf = next((v for k in ("ocf", "cfo", "cfo_ttm") if (v := _f(m, k)) is not None), None)
    shares_yoy = _shares_yoy(m)
    raw_flags = {str(x).upper() for x in (m.get("flags") or ())} if isinstance(m.get("flags"), (list, tuple, set, frozenset)) else set()
    if m.get("ma_flag") is True or (isinstance(m.get("ma_flag"), str) and m["ma_flag"].strip()):
        raw_flags.add(str(m["ma_flag"]).upper() if isinstance(m["ma_flag"], str) else "ACQUISITION_UNQUANTIFIED")
    ma_flagged = bool(raw_flags & {"ACQUISITION_UNQUANTIFIED", "S4", "S-4", "8K_201", "2.01"})
    ma_trigger = (
        (assets_yoy is not None and rev_yoy > 0 and math.isfinite(rev_yoy) and assets_yoy >= max(0.35, 1.35 * rev_yoy))
        or (gw_delta is not None and prior_rev is not None and prior_rev > 0 and gw_delta / prior_rev >= 0.15)
        or (rev_yoy > 1.50 and rev_delta is not None and rev_delta > 0 and gw_delta is not None and gw_delta / rev_delta > 1.5)
        or (ocf is not None and ocf < 0 and rev_yoy > 2.0)
        or (ma_flagged and rev_yoy > 0.50 and (shares_yoy or 0.0) >= 0.08)
    )
    g_org, m_org, flags = rev_yoy, 1.0, []
    if ma_trigger and not (m.get("verified_organic_split") or m.get("organic_split_verified")):
        denom = 1.0 + 0.75 * max(0.0, (assets_yoy or 0.0) - 0.20, max(0.0, shares_yoy or 0.0))
        g_org, m_org = min(rev_yoy, (1.0 + rev_yoy) / denom - 1.0), 0.65
        flags.append("MA_INORGANIC_DISCOUNT")
    if rev_yoy > 3.0 and rev_prev is not None and rev_prev <= 0.0:
        g_org = min(g_org, math.sqrt((1.0 + max(-0.9, rev_yoy)) * (1.0 + max(-0.9, rev_prev))) - 1.0)
        flags.append("MILESTONE_MIRAGE_CLAMP")
    return g_org, m_org, flags


def _v5_metric(key: str, m: Mapping[str, Any], der: Mapping[str, float | None]) -> float | None:
    if key in der: return der[key]
    if key == "rpo_or_prepayment_yoy": return _f(m, "rpo_yoy") if _f(m, "rpo_yoy") is not None else _f(m, "prepayment_yoy")
    if key == "rpo_or_crpo_yoy": return _f(m, "rpo_yoy") if _f(m, "rpo_yoy") is not None else _f(m, "crpo_yoy")
    if key == "ramp_growth": return _f(m, "revenue_qoq_step") if _f(m, "revenue_qoq_step") is not None else _f(m, "revenue_yoy")
    if key == "shares_yoy": return _shares_yoy(m)
    if key == "_net_buyback_spread":
        by, sy = _f(m, "net_buyback_yield"), _shares_yoy(m)
        return None if by is None and sy is None else (by or 0.0) - (sy or 0.0)
    return _f(m, key)


def precision_score_v5(symbol: str, sic: Any = None, industry_text: str = "", metrics: Mapping[str, Any] | None = None, *, lead_confidence: float | None = None, freshness: float = 1.0, tier1_eligible: bool = True, cfg: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Non-saturating continuous precision score in [0, 99.999999] with organic haircut and multiplicative forensic/dilution dampers."""
    cfg = cfg or load_config(); pv5 = cfg.get("precision_v5") or load_config()["precision_v5"]
    m = dict(metrics or {}); cls = classify_archetype(symbol, sic, industry_text, m, cfg); arch = cls["archetype"]
    forensic = ForensicQualityEngine(cfg).evaluate(m); g_org, m_org_raw, org_flags = organic_growth_haircut(m)
    prior, cw, gk, damp = float(pv5["missing_prior"]), pv5["core_weights"], pv5["growth_kernel"], pv5["dampers"]
    m_org = float(damp.get("organic_haircut_mult", 0.65)) if "MA_INORGANIC_DISCOUNT" in org_flags else m_org_raw
    rev_prev = _f(m, "revenue_yoy_prev"); rev_accel = None if g_org is None or rev_prev is None else (g_org - rev_prev)
    iom, ebit, r1 = forensic.get("incremental_operating_margin"), _f(m, "ebit"), _f(m, "revenue")
    delta_m_lift = (iom - ebit / r1) if (iom is not None and ebit is not None and r1 is not None and r1 > 0) else _f(m, "gross_margin_change")
    g_vals = {"rev_yoy": g_org, "rev_accel": rev_accel, "margin_lift": delta_m_lift}
    g_terms = [(float(sp["w"]), prior if g_vals[k] is None else log_asinh_sigmoid(g_vals[k], float(sp["mu"]), float(sp["tau"]))) for k, sp in gk.items()]
    g_kernel = sum(w * s for w, s in g_terms) / sum(w for w, _ in g_terms)
    der = _derived(m, cfg["archetypes"][arch]["thresholds"])
    u_defs = [(log_asinh_sigmoid(float(sgn) * v, float(sgn) * float(mu), float(tau)), float(w))
              for key, mu, tau, w, sgn in pv5["kernels"][arch] if (v := _v5_metric(key, m, der)) is not None]
    u_a = sum(s * w for s, w in u_defs) / sum(w for _, w in u_defs) if u_defs else prior
    flags, lc = [*forensic["flags"], *org_flags], cp.finite_float(lead_confidence)
    inv_y, rev_y = _f(m, "inventory_yoy"), _f(m, "revenue_yoy")
    if inv_y is not None and rev_y is not None and (inv_y - rev_y) > 0.15 and lc is not None and lc > 0:
        l_tilde = 0.0; flags.append("LEAD_BULLWHIP_BLOCKED")
    elif not tier1_eligible: l_tilde = 0.0
    elif lc is None: l_tilde = prior
    else: l_tilde = log_asinh_sigmoid(lc, 0.0, 0.35)
    b = float(cw["growth"]) * g_kernel + float(cw["unit_econ"]) * u_a + float(cw["lead"]) * l_tilde
    sy = _shares_yoy(m); m_flags = {str(x).upper() for x in (m.get("flags") or ())} if isinstance(m.get("flags"), (list, tuple, set, frozenset)) else set()
    atm_over = bool(m.get("atm_overhang") or m.get("atm_sales_overhang") or ("ATM_SALES_OVERHANG" in m_flags) or (m.get("has_atm") and m.get("equity_capture") == "MATERIAL_OVERHANG"))
    d_dil = float(damp["dil_missing"]) if sy is None else math.exp(-float(damp["atm_slope"] if atm_over else damp["dil_slope"]) * max(0.0, sy - float(damp["dil_tau"])))
    sloan = forensic.get("sloan_accrual")
    p_sloan = float(damp["sloan_missing"]) if sloan is None else math.exp(-float(damp["sloan_slope"]) * max(0.0, sloan - float(damp["sloan_tau"])))
    ar_y = _f(m, "ar_yoy")
    g_wc = max(0.0, (ar_y - rev_y) if ar_y is not None and rev_y is not None else 0.0, (inv_y - rev_y) if inv_y is not None and rev_y is not None else 0.0)
    p_wc = math.exp(-float(damp["wc_slope"]) * max(0.0, g_wc - float(damp["wc_tau"]))) * (float(damp["margin_anomaly_mult"]) if "MARGIN_ANOMALY" in forensic["flags"] else 1.0)
    f_raw = cp.finite_float(freshness); f_fresh = max(0.0, min(1.0, 1.0 if f_raw is None else f_raw))
    sc = min(99.999999, round(100.0 * b * f_fresh * d_dil * p_sloan * p_wc * m_org, 6))
    return {"symbol": cls["symbol"], "archetype": arch, "score": sc, "base": round(b, 6),
            "kernels": {"growth": round(g_kernel, 6), "unit_econ": round(u_a, 6), "lead": round(l_tilde, 6)},
            "dampers": {"dilution": round(d_dil, 6), "sloan": round(p_sloan, 6), "wc": round(p_wc, 6), "organic": m_org, "freshness": round(f_fresh, 6)},
            "forensic": forensic, "flags": flags}


def workbench_payload(root: Path, as_of: date, out_dir: Path | None = None) -> dict[str, Any]:
    pool = cp.safe_read_json(Path(root) / "data/cache/active_pool.json", {}) or {}
    rows = [assess(str(m.get("symbol") or ""), m.get("sic"), str(m.get("industry") or m.get("layer") or ""), m.get("metrics") or m)
            for m in (pool.get("members") or ()) if isinstance(m, Mapping) and m.get("symbol")]
    return {"available": bool(rows), "archetypes": list(ARCHETYPES), "assessed": rows[:30], "as_of": as_of.isoformat()}


if __name__ == "__main__":
    import sys
    print(json.dumps(assess(*(sys.argv[1:3] or ["NVDA", "3674"])), ensure_ascii=False, indent=2))
