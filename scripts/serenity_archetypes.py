#!/usr/bin/env python3
"""v4.0 cross-industry Serenity archetypes, forensic quality, supply-chain lead graph, and precision_score_v5."""
from __future__ import annotations
import json, math, re
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, Mapping
import core_primitives as cp

CONFIG = Path(__file__).resolve().parent.parent / "config" / "serenity-industry-archetypes-v1.json"
ARCHETYPES = ("HARDWARE_SUPPLY_BOTTLENECK", "SOFTWARE_CLOUD_NETWORK", "BIOTECH_PHARMA_MEDTECH", "ENERGY_COMMODITY_CYCLICAL", "FINANCIAL_EXCHANGE_INFRA", "CONSUMER_BRAND_PLATFORM")
RULES: dict[str, tuple[tuple[str, Any, str, str | None], ...]] = {
    "HARDWARE_SUPPLY_BOTTLENECK": (("GM_EXPANDING", "gross_margin_change", ">=", "gm_expand_min"), ("RPO_PREPAYMENT_RISING", ("rpo_yoy", "prepayment_yoy"), ">=", "rpo_yoy_min"), ("INVENTORY_ALIGNED", "_inv_gap", "<=", "working_capital_gap_max"), ("RECEIVABLES_ALIGNED", "_ar_gap", "<=", "working_capital_gap_max"), ("CAPEX_EXPANSION", "capex_to_revenue", ">=", "capex_to_revenue_min")),
    "SOFTWARE_CLOUD_NETWORK": (("RULE_OF_40", "_rule40", ">=", "rule_of_40_min"), ("GM_SOFTWARE_GRADE", "gross_margin", ">=", "gross_margin_min"), ("RPO_GROWTH", ("rpo_yoy", "crpo_yoy"), ">=", "rpo_yoy_min"), ("SBC_CONTROLLED", "sbc_to_revenue", "<=", "sbc_to_revenue_max")),
    "BIOTECH_PHARMA_MEDTECH": (("CASH_RUNWAY_OK", "_runway", ">=", "min_runway_quarters"), ("COMMERCIAL_RAMP", ("revenue_qoq_step", "revenue_yoy"), ">=", "commercial_step_change_min"), ("REGULATORY_CATALYST", "catalyst", "true", None), ("DILUTION_CONTROLLED", "shares_yoy", "<", "toxic_dilution_yoy_max")),
    "ENERGY_COMMODITY_CYCLICAL": (("SUPPLY_CAPEX_DISCIPLINE", "capex_yoy", "<=", "capex_growth_max"), ("GM_BELOW_PEAK_PERCENTILE", "_gm_pct", "<", "peak_gm_percentile")),
    "FINANCIAL_EXCHANGE_INFRA": (("ROE_ROTCE_STRONG", "_roe", ">=", "roe_min"), ("NET_REVENUE_GROWTH", ("net_revenue_yoy", "revenue_yoy"), ">=", "net_revenue_yoy_min"), ("OPERATING_LEVERAGE", "operating_leverage", ">=", "operating_leverage_min"), ("CAPITAL_RATIO_OK", "capital_ratio", ">=", "capital_ratio_min")),
    "CONSUMER_BRAND_PLATFORM": (("GM_PRICING_POWER", "gross_margin", ">=", "gm_pricing_min"), ("INVENTORY_TURNS_OK", "inventory_turns", ">=", "inventory_turns_min"), ("CASH_CONVERSION", "_cfo_ni", ">=", "cfo_to_ni_min"), ("ROIC_STRONG", "roic", ">=", "roic_min"), ("NET_BUYBACK", "net_buyback_yield", ">=", "net_buyback_yield_min")),
}
_OPS, _RISK_RELS, _PV5_CACHE, _MA_TOKENS, _FQ_KEYS = {">=": lambda v, t: v >= t, "<=": lambda v, t: v <= t, "<": lambda v, t: v < t}, ("depend on", "reliance on", "sole source"), {}, frozenset({"ACQUISITION_UNQUANTIFIED", "S4", "S-4", "8K_201", "2.01"}), ("net_income", "cfo", "total_assets", "revenue_yoy", "ar_yoy", "inventory_yoy", "gross_margin_change", "ebit", "ebit_prior", "revenue", "revenue_prior")

@lru_cache(maxsize=4)
def load_config(path: Path = CONFIG) -> dict[str, Any]:
    doc = cp.read_json(Path(path), max_bytes=1_000_000, strict_dup=True)
    if set(doc.get("archetypes") or {}) != set(ARCHETYPES) or doc.get("default_archetype") not in ARCHETYPES: raise ValueError("ARCHETYPE_CONFIG_INVALID")
    return doc

def _f(m: Mapping[str, Any], key: str) -> float | None:
    v = m.get(key); tv = type(v)
    return (v if math.isfinite(v) else None) if tv is float else float(v) if tv is int else None if v is None else cp.finite_float(v)

@lru_cache(maxsize=64)
def _compiled_kw_pairs(keywords: tuple[str, ...]) -> tuple[tuple[str, Any], ...]:
    return tuple((k, re.compile(rf"(?<![a-z]){re.escape(k)}(?![a-z])") if k.isascii() else None) for k in keywords)

def _kw_hits(text: str, keywords: Iterable[str]) -> list[str]:
    t = text.lower(); return [k for k, pat in _compiled_kw_pairs(tuple(keywords)) if (pat.search(t) is not None if pat is not None else k in t)]

def _sic_digits(sic: Any) -> str:
    if isinstance(sic, bool) or not isinstance(sic, (int, str)): return ""
    if isinstance(sic, int): return f"{sic:04d}" if sic > 0 else ""
    return s if (s := sic.strip()).isascii() and s.isdigit() else ""

def classify_archetype(symbol: str, sic: Any = None, industry_text: str = "", metrics: Mapping[str, Any] | None = None, cfg: Mapping[str, Any] | None = None) -> dict[str, Any]:
    cfg, sym, digits = cfg or load_config(), str(symbol or "").upper(), _sic_digits(sic)
    for n in (4, 3, 2):
        if len(digits) >= n and (hit := cfg["sic_prefix"].get(digits[:n])): return {"symbol": sym, "archetype": hit, "basis": "SIC", "evidence": [f"SIC_{digits[:n]}"]}
    if str(industry_text or "").strip():
        hits = {a: _kw_hits(str(industry_text), cfg["archetypes"][a]["keywords"]) for a in ARCHETYPES}
        if hits[best := max(ARCHETYPES, key=lambda a: (len(hits[a]), -ARCHETYPES.index(a)))]: return {"symbol": sym, "archetype": best, "basis": "KEYWORD", "evidence": hits[best][:3]}
    if (gm := _f(metrics or {}, "gross_margin")) is not None and gm >= cfg["archetypes"]["SOFTWARE_CLOUD_NETWORK"]["thresholds"]["gross_margin_min"]:
        return {"symbol": sym, "archetype": "SOFTWARE_CLOUD_NETWORK", "basis": "METRIC_SHAPE", "evidence": ["GROSS_MARGIN_SOFTWARE_GRADE"]}
    return {"symbol": sym, "archetype": cfg["default_archetype"], "basis": "DEFAULT", "evidence": ["ARCHETYPE_DEFAULT_NO_EVIDENCE"]}

_first = lambda m, a, b: v if (v := _f(m, a)) is not None else _f(m, b)  # noqa: E731
_lin = lambda m, a, b, sg: None if (x := _f(m, a)) is None or (y := _f(m, b)) is None else x + sg * y  # noqa: E731
_sbc = lambda m, th=None: v if (v := _f(m, "sbc_to_revenue")) is not None else next((s / r for a, b in (("sbc_ttm", "revenue_ttm"), ("sbc", "revenue")) if (s := _f(m, a)) is not None and (r := _f(m, b)) and r > 0), None)  # noqa: E731
_DERIVED: dict[str, Any] = {"_inv_gap": lambda m, th: _lin(m, "inventory_yoy", "revenue_yoy", -1.0), "_ar_gap": lambda m, th: _lin(m, "ar_yoy", "revenue_yoy", -1.0), "_rule40": lambda m, th: _lin(m, "revenue_yoy", "fcf_margin", 1.0),
    "_runway": lambda m, th: r if (r := _f(m, "runway_quarters")) is not None or (cfo := _f(m, "cfo_ttm")) is None else 99.0 if cfo >= 0 else (c / (abs(cfo) / 4.0) if (c := _f(m, "cash")) is not None and c >= 0 else None),
    "_gm_pct": lambda m, th: sum(h <= gm for h in hist) / len(hist) if (gm := _f(m, "gross_margin")) is not None and len(hist := [x for x in (cp.finite_float(v) for v in (m.get("gm_history") if isinstance(m.get("gm_history"), (list, tuple)) else ())) if x is not None]) >= int(th.get("min_gm_history", 3)) else None,
    "_roe": lambda m, th: _first(m, "roe", "rotce"), "_cfo_ni": lambda m, th: c / n if (c := _f(m, "cfo")) is not None and (n := _f(m, "net_income")) is not None and n > 0 else None}
_V5_GET: dict[str, Any] = {**_DERIVED, "rpo_or_prepayment_yoy": lambda m, th: _first(m, "rpo_yoy", "prepayment_yoy"), "rpo_or_crpo_yoy": lambda m, th: _first(m, "rpo_yoy", "crpo_yoy"), "ramp_growth": lambda m, th: _first(m, "revenue_qoq_step", "revenue_yoy"), "shares_yoy": lambda m, th: _shares_yoy(m), "sbc_to_revenue": _sbc,
    "_net_buyback_spread": lambda m, th: (lambda by, sy: None if by is None and sy is None else (by or 0.0) - (sy or 0.0))(_f(m, "net_buyback_yield"), _shares_yoy(m)),
    "_rule40_sbc": lambda m, th: None if (r40 := _lin(m, "revenue_yoy", "fcf_margin", 1.0)) is None else r40 - (s if (s := _sbc(m)) is not None else float(th.get("sbc_prior", 0.15)))}  # missing SBC -> archetype median prior, so omission never beats disclosure

def _derived(m: Mapping[str, Any], th: Mapping[str, Any]) -> dict[str, float | None]: return {k: g(m, th) for k, g in _DERIVED.items()}

def archetype_checks(archetype: str, metrics: Mapping[str, Any] | None, cfg: Mapping[str, Any] | None = None) -> dict[str, Any]:
    cfg, m = cfg or load_config(), dict(metrics or {}); th, d = cfg["archetypes"][archetype]["thresholds"], _derived(m, cfg["archetypes"][archetype]["thresholds"])
    out: dict[str, list[str]] = {"passed": [], "failed": [], "missing": [], "blocks": [], "bypassed": []}
    for code, key, op, tkey in RULES[archetype]:
        keys = key if isinstance(key, tuple) else (key,)
        if op == "true":
            if m.get(keys[0]) is None: out["missing"].append(f"MISSING_{keys[0].upper()}")
            else: ok = m.get(keys[0]) is True; out["passed" if ok else "failed"].append(code if ok else f"NOT_{code}")
        elif (val := next((v for k in keys if (v := d[k] if k.startswith("_") else _f(m, k)) is not None), None)) is None: out["missing"].append(f"MISSING_{keys[0].strip('_').upper()}")
        else: ok = _OPS[op](val, float(th[tkey])); out["passed" if ok else "failed"].append(code if ok else f"NOT_{code}")
    if archetype == "BIOTECH_PHARMA_MEDTECH":
        if d["_runway"] is not None and d["_runway"] < float(th["min_runway_quarters"]): out["blocks"].append("RUNWAY_BELOW_MIN")
        if m.get("toxic_financing") is True or ((sy := _f(m, "shares_yoy")) is not None and sy >= float(th["toxic_dilution_yoy_max"])): out["blocks"].append("TOXIC_DILUTION_BLOCK")
    elif archetype == "ENERGY_COMMODITY_CYCLICAL" and d["_gm_pct"] is not None:
        if d["_gm_pct"] >= float(th["peak_gm_percentile"]): out["blocks"].append("CYCLICAL_PEAK_TRAP")
        elif d["_gm_pct"] <= float(th["trough_gm_percentile"]) and (_f(m, "gross_margin_change") or 0.0) > 0: out["passed"].append("CYCLICAL_INFLECTION_BOTTOM")
    elif archetype == "FINANCIAL_EXCHANGE_INFRA": out["bypassed"].append("GROSS_MARGIN_NOT_APPLICABLE")
    return out

class ForensicQualityEngine:
    def __init__(self, cfg: Mapping[str, Any] | None = None): self.th = (cfg or load_config())["forensic"]; self._t = tuple(float(self.th[k]) for k in ("sloan_accrual_max", "divergence_gap", "margin_anomaly_gm_jump", "incremental_margin_lift"))
    def evaluate(self, m: Mapping[str, Any], fv: tuple[float | None, ...] | None = None) -> dict[str, Any]:  # fv: values of _FQ_KEYS already parsed by precision_score_v5
        (s_max, gap, jump, lift), flags, missing, (ni, cfo, assets, rev, ar, inv, gmc, ebit, ebit0, r1, r0) = self._t, [], [], fv or [_f(m, k) for k in _FQ_KEYS]
        sloan = (ni - cfo) / assets if ni is not None and cfo is not None and assets and assets > 0 else None
        if sloan is None: missing.append("MISSING_SLOAN_INPUTS")
        elif sloan > s_max: flags.append("SLOAN_ACCRUAL_HIGH")
        for v, flag, miss in ((ar, "AR_DIVERGENCE", "MISSING_AR_YOY"), (inv, "INVENTORY_DIVERGENCE", "MISSING_INVENTORY_YOY")):
            if v is None or rev is None: missing.append(miss)
            elif v - rev > gap: flags.append(flag)
        if ("AR_DIVERGENCE" in flags or "INVENTORY_DIVERGENCE" in flags) and (gmc or 0.0) >= jump: flags.append("MARGIN_ANOMALY")
        iom = (ebit - ebit0) / (r1 - r0) if None not in (ebit, ebit0, r1, r0) and r1 - r0 > 0 else None
        if iom is None: missing.append("MISSING_INCREMENTAL_MARGIN_INPUTS")
        elif r1 > 0 and iom > 0 and iom >= ebit / r1 + lift: flags.append("INCREMENTAL_MARGIN_INFLECTION")
        return {"sloan_accrual": None if sloan is None else round(sloan, 6), "incremental_operating_margin": None if iom is None else round(iom, 6), "flags": flags, "missing": missing}

class SupplyChainLeadGraph:
    def __init__(self, links: Iterable[Mapping[str, Any]], cfg: Mapping[str, Any] | None = None):
        g = (cfg or load_config())["lead_graph"]; self.max_boost, self.knee, self.links, self.rejected, out_deg, by_up, two = float(g["max_confidence_boost"]), float(g["saturation_knee"]), [], [], {}, {}, {}
        for ln in links:
            lead, w = cp.finite_float(ln.get("lead_days")), cp.finite_float(ln.get("weight", 1.0))
            bad_src = str(ln.get("source_section") or "").upper() in {"ITEM_1A", "RISK_FACTORS"} or any(tok in " ".join(str(ln.get(k) or "") for k in ("relation", "text", "evidence", "notes", "reason")).lower() for tok in _RISK_RELS)
            ok = not bad_src and lead is not None and g["lead_days_min"] <= lead <= g["lead_days_max"] and w is not None and 0 < w <= 1 and ln.get("upstream") and ln.get("downstream") and str(ln["upstream"]).upper() != str(ln["downstream"]).upper()
            (self.links if ok else self.rejected).append({"upstream": str(ln.get("upstream")).upper(), "downstream": str(ln.get("downstream")).upper(), "lead_days": lead, "weight": w})
        for ln in self.links: out_deg[ln["upstream"]] = out_deg.get(ln["upstream"], 0) + 1; by_up.setdefault(ln["upstream"], []).append(ln)
        for ln in self.links: ln["weight"] /= max(1.0, out_deg[ln["upstream"]] / 3.0)
        self.links.sort(key=(key := lambda x: (x["downstream"], x["upstream"], x["lead_days"]))); direct = {(x["upstream"], x["downstream"]) for x in self.links}
        for a in self.links:  # 2-hop a->b->c: strongest cycle-free path only, never alongside a direct a->c link (no double count), hop-attenuated
            for b in by_up.get(a["downstream"], ()):
                if (k := (a["upstream"], b["downstream"])) not in direct and k[0] != k[1] and (w := float(g["hop_attenuation"]) * a["weight"] * b["weight"]) > two.get(k, {"weight": 0.0})["weight"]: two[k] = {"upstream": k[0], "downstream": k[1], "lead_days": a["lead_days"] + b["lead_days"], "weight": w, "via": a["downstream"]}
        self.links = sorted(self.links + list(two.values()), key=key)
    def propagate(self, signals: Mapping[str, Iterable[tuple[str, float]]], asof: str, downstream_metrics: Mapping[str, Mapping[str, Any]] | None = None) -> dict[str, dict[str, Any]]:
        day, out = date.fromisoformat(asof), {}
        for ln in self.links:
            for d_iso, strength in signals.get(ln["upstream"], ()):
                s, d = cp.finite_float(strength), cp.parse_iso_day(d_iso)
                if s is None or d is None or d > day or (closeness := 1.0 - abs((day - d).days - ln["lead_days"]) / ln["lead_days"]) <= 0: continue
                row = out.setdefault(ln["downstream"], {"lead_confidence": 0.0, "sources": []}); row["lead_confidence"] += ln["weight"] * max(-1.0, min(1.0, s)) * closeness; row["sources"].append(f"{ln['upstream']}{'>' + ln['via'] if 'via' in ln else ''}@{d_iso}")
        dm_map, kn = ({str(k).upper(): v for k, v in downstream_metrics.items() if isinstance(v, Mapping)} if isinstance(downstream_metrics, Mapping) else {}), self.knee
        for ds, row in out.items():
            lc = x if abs(x := row["lead_confidence"]) <= kn else math.copysign(kn + (1.0 - kn) * math.tanh((abs(x) - kn) / (1.0 - kn)), x)  # C1 soft-clip: identity to the knee, strictly monotone, |lc| < 1
            if (dm := dm_map.get(ds)) is not None and (inv_y := _f(dm, "inventory_yoy")) is not None and (rev_y := _f(dm, "revenue_yoy")) is not None and inv_y - rev_y > 0.15:
                if lc > 0: lc = 0.0
                row["bullwhip_blocked"] = True; row.setdefault("flags", []).append("LEAD_BULLWHIP_BLOCKED")
            row["lead_confidence"] = round(lc, 6)
        return out
    def adjust_confidence(self, base: float, lead_confidence: float | None, tier1_passed: bool) -> tuple[float, str]:
        if not tier1_passed: return base, "TIER1_GATE_FAILED_LEAD_IGNORED"
        return (base, "NO_LEAD_SIGNAL") if lead_confidence is None else (round(max(0.0, min(1.0, base + self.max_boost * lead_confidence)), 6), "LEAD_ADJUSTED")

def evidence_scorecard(metrics: Mapping[str, Any] | None, checks: Mapping[str, list[str]], forensic: Mapping[str, Any], lead_confidence: float | None = None) -> dict[str, Any]:
    m, dims, reasons = dict(metrics or {}), {}, []; yoy, prev = _f(m, "revenue_yoy"), _f(m, "revenue_yoy_prev")
    if yoy is None: dims["GROWTH"] = None; reasons.append("DIM_GROWTH_MISSING_REVENUE_YOY")
    else:
        dims["GROWTH"] = round(max(0.0, min(1.0, yoy / 0.5)) * 14 + (6 if prev is not None and yoy > prev else 0), 3)
        if prev is None: reasons.append("DIM_GROWTH_PARTIAL_NO_PRIOR_YOY")
    n_eval = len(checks.get("passed", ())) + len(checks.get("failed", ()))
    if checks.get("blocks"): dims["ARCHETYPE_ECONOMICS"] = 0.0; reasons.extend(f"DIM_ECONOMICS_BLOCK_{b}" for b in checks["blocks"])
    elif n_eval == 0: dims["ARCHETYPE_ECONOMICS"] = None; reasons.append("DIM_ECONOMICS_NO_INPUTS")
    else: dims["ARCHETYPE_ECONOMICS"] = round(20.0 * len(checks["passed"]) / n_eval, 3)
    neg = [f for f in forensic.get("flags", ()) if f != "INCREMENTAL_MARGIN_INFLECTION"]
    if forensic.get("sloan_accrual") is None: dims["CASH_QUALITY"] = None; reasons.append("DIM_CASH_QUALITY_MISSING_SLOAN")
    else: dims["CASH_QUALITY"] = float(max(0, 20 - 6 * len(neg) - (2 if "SLOAN_ACCRUAL_HIGH" in neg else 0)))
    if (sy := _f(m, "shares_yoy")) is None: dims["CAPITAL_DISCIPLINE"] = None; reasons.append("DIM_CAPITAL_MISSING_SHARES_YOY")
    else: dims["CAPITAL_DISCIPLINE"] = 20.0 if sy <= 0.02 else 12.0 if sy <= 0.05 else 4.0 if sy < 0.20 else 0.0
    if (lc := cp.finite_float(lead_confidence)) is None: dims["LEAD_EVIDENCE"] = None; reasons.append("DIM_LEAD_NO_SIGNAL")
    else:
        dims["LEAD_EVIDENCE"] = round(max(0.0, min(1.0, lc)) * 20, 3)
        if lc < 0: reasons.append("DIM_LEAD_NEGATIVE_WARNING")
    avail = [v for v in dims.values() if v is not None]
    return {"dimensions": dims, "points": round(sum(avail), 3), "max_available": 20 * len(avail), "pct": round(sum(avail) / (20 * len(avail)), 6) if avail else None, "coverage": len(avail) / 5, "reasons": reasons}

def map_phase(card: Mapping[str, Any], checks: Mapping[str, list[str]], cfg: Mapping[str, Any] | None = None) -> tuple[str | None, str]:
    p, blocks = (cfg or load_config())["phase"], set(checks.get("blocks", ()))
    if blocks & {"RUNWAY_BELOW_MIN", "TOXIC_DILUTION_BLOCK"}: return "BROKEN", "PHASE_HARD_BLOCK"
    if "CYCLICAL_PEAK_TRAP" in blocks: return "CONSENSUS", "PHASE_CYCLICAL_PEAK"
    if card["coverage"] < float(p["min_coverage"]) or card["pct"] is None: return None, "PHASE_INSUFFICIENT_EVIDENCE"
    if card["pct"] >= float(p["commercial_pct"]) and (card["dimensions"].get("GROWTH") or 0) >= float(p["growth_dim_commercial_min"]): return "COMMERCIAL_VALIDATION", "PHASE_EVIDENCE"
    return ("EARLY_VALIDATION" if card["pct"] >= float(p["early_pct"]) else "DISCOVERY"), "PHASE_EVIDENCE"

def assess(symbol: str, sic: Any = None, industry_text: str = "", metrics: Mapping[str, Any] | None = None, *, lead_confidence: float | None = None, cfg: Mapping[str, Any] | None = None) -> dict[str, Any]:
    cfg = cfg or load_config(); cls = classify_archetype(symbol, sic, industry_text, metrics, cfg)
    checks, forensic = archetype_checks(cls["archetype"], metrics, cfg), ForensicQualityEngine(cfg).evaluate(metrics or {})
    card = evidence_scorecard(metrics, checks, forensic, lead_confidence); phase, why = map_phase(card, checks, cfg)
    return {**cls, "checks": checks, "forensic": forensic, "scorecard": card, "phase": phase, "phase_reason": why}

def log_asinh_sigmoid(x: float, mu: float, tau: float) -> float:
    if not (isinstance(tau, (int, float)) and not isinstance(tau, bool) and math.isfinite(tau) and tau > 0): raise ValueError("TAU_MUST_BE_POSITIVE")
    w = math.asinh((float(x) - float(mu)) / float(tau)); return 0.5 * (1.0 + w / math.sqrt(1.0 + w * w))

_shares_yoy = lambda m: sy if (sy := _f(m, "shares_yoy")) is not None else (None if (nsc := _f(m, "net_share_change_yoy_pct")) is None else nsc / 100.0)  # noqa: E731
_mflags = lambda m: {str(x).upper() for x in fl} if (fl := m.get("flags")) and isinstance(fl, (list, tuple, set, frozenset)) else set()  # noqa: E731

def organic_growth_haircut(metrics: Mapping[str, Any], pre: tuple[float | None, ...] | None = None) -> tuple[float | None, float, list[str]]:  # pre: parsed (revenue_yoy, revenue_yoy_prev, revenue_prior, shares_yoy)
    m = metrics or {}; rev_yoy, rev_prev, prior_rev, shares_yoy = pre or (_f(m, "revenue_yoy"), _f(m, "revenue_yoy_prev"), _f(m, "revenue_prior"), _shares_yoy(m))
    if rev_yoy is None: return None, 1.0, []
    assets_yoy, gw_delta, rev_ttm = _f(m, "assets_yoy"), _f(m, "goodwill_delta"), _f(m, "revenue_ttm")
    if gw_delta is None and (gw := _f(m, "goodwill")) is not None and (gw0 := _f(m, "goodwill_prior")) is not None: gw_delta = gw - gw0
    rev_base = _f(m, "revenue_ttm_prior") or (rev_ttm / (1.0 + rev_yoy) if rev_ttm is not None and rev_yoy > -0.9 else prior_rev); gw_delta = gw_delta if (ia := _f(m, "intangibles_ex_gw_delta")) is None else max(0.0, gw_delta or 0.0) + max(0.0, ia)  # acquired intangibles count with goodwill; 12-month goodwill delta needs annual revenue: US revenue_prior is one quarter (4x scale trap)
    ma_trigger = ((assets_yoy is not None and rev_yoy > 0 and assets_yoy >= max(0.35, 1.35 * rev_yoy)) or (gw_delta is not None and rev_base is not None and rev_base > 0 and gw_delta / rev_base >= 0.15)
                  or (rev_yoy > 1.50 and gw_delta is not None and (rd := rev_base * rev_yoy if rev_base is not None else v if (v := _first(m, "rev_delta", "revenue_delta")) is not None else _lin(m, "revenue", "revenue_prior", -1.0)) is not None and rd > 0 and gw_delta / rd > 1.5)
                  or (rev_yoy > 2.0 and (ocf := v if (v := _f(m, "ocf")) is not None else _first(m, "cfo", "cfo_ttm")) is not None and ocf < 0)
                  or (rev_yoy > 0.50 and (shares_yoy or 0.0) >= 0.08 and bool((_mflags(m) | ({mf.upper() if isinstance(mf, str) else "ACQUISITION_UNQUANTIFIED"} if (mf := m.get("ma_flag")) is True or (isinstance(mf, str) and mf.strip()) else set())) & _MA_TOKENS)))
    g_org, m_org, flags = rev_yoy, 1.0, []
    if ma_trigger and not (m.get("verified_organic_split") or m.get("organic_split_verified")):
        g_org, m_org = min(rev_yoy, (1.0 + rev_yoy) / (1.0 + 0.75 * max(0.0, (assets_yoy or 0.0) - 0.20, max(0.0, shares_yoy or 0.0))) - 1.0), 0.65; flags.append("MA_INORGANIC_DISCOUNT")
    if rev_prev is not None and rev_prev < 0.0 and g_org > rev_prev:  # base effect: geometric blend toward the 2Y stacked CAGR sqrt((1+g)(1+g_prev))-1, weight = prior drawdown depth (full at -20%)
        b = min(1.0, -rev_prev / 0.20) / 2.0; g_org = min(g_org, (1.0 + max(-0.9, g_org)) ** (1.0 - b) * (1.0 + max(-0.9, rev_prev)) ** b - 1.0); flags.append("BASE_EFFECT_2Y_STACK")
    if rev_yoy > 3.0 and rev_prev is not None and rev_prev <= 0.0:
        g_org = min(g_org, math.sqrt((1.0 + max(-0.9, rev_yoy)) * (1.0 + max(-0.9, rev_prev))) - 1.0); flags.append("MILESTONE_MIRAGE_CLAMP")
    return g_org, m_org, flags

def _pv5_compiled(cfg: Mapping[str, Any]) -> tuple[Any, ...]:
    if (hit := _PV5_CACHE.get(id(cfg))) is not None and hit[0] is cfg: return hit  # hit[0] pins cfg alive, so a recycled id() can never alias
    pv5 = cfg.get("precision_v5") or load_config()["precision_v5"]; cw, gk, damp, eb, ue, cy = pv5["core_weights"], pv5["growth_kernel"], pv5["dampers"], pv5["evidence_eb"], pv5["unit_econ"], pv5["cyclical_guard"]
    gks, fl = tuple((float(gk[k]["w"]), float(gk[k]["mu"]), float(gk[k]["tau"])) for k in ("rev_yoy", "rev_accel", "margin_lift")), lambda d, ks: tuple(float(d[k]) for k in ks.split())  # noqa: E731
    kernels = {arch: (tuple((key, _V5_GET.get(key), float(mu), float(tau), float(w), float(sgn)) for key, mu, tau, w, sgn in rows), sum(float(r[3]) for r in rows), cfg["archetypes"][arch]["thresholds"]) for arch, rows in pv5["kernels"].items()}
    res = (cfg, float(pv5["missing_prior"]), fl(cw, "growth unit_econ lead"), gks, sum(g[0] for g in gks) or 1.0, (float(damp.get("organic_haircut_mult", 0.65)), *fl(damp, "dil_missing atm_slope dil_slope dil_tau sloan_missing sloan_slope sloan_tau wc_slope wc_tau margin_anomaly_mult")), (float(eb["prior_strength"]), float(eb.get("full_tag_cap", pv5["missing_prior"])), float(eb["structural_cap"]), frozenset(str(x).upper() for x in eb["full_tag_regimes"])),
           fl(ue, "passthrough_gm_max passthrough_tol passthrough_igm_ratio passthrough_slope coverage_min coverage_slope coverage_floor capex_heavy iroic_hurdle bloat_slope"), fl(cy, "peak_pct trough_pct inv_ref slope inv_gap_min"), kernels, ForensicQualityEngine(cfg), {})
    if len(_PV5_CACHE) < 16: _PV5_CACHE[id(cfg)] = res
    return res

def precision_score_v5(symbol: str, sic: Any = None, industry_text: str = "", metrics: Mapping[str, Any] | None = None, *, lead_confidence: float | None = None, freshness: float = 1.0, tier1_eligible: bool = True, cfg: Mapping[str, Any] | None = None) -> dict[str, Any]:
    cfg = cfg or load_config()
    _, prior, (cw_g, cw_u, cw_l), ((w1, mu1, t1), (w2, mu2, t2), (w3, mu3, t3)), gk_wsum, (org_mult, dil_missing, atm_slope, dil_slope, dil_tau, sloan_missing, sloan_slope, sloan_tau, wc_slope, wc_tau, ma_mult), (kappa, rho_f, rho_s, full_regimes), ue, (cy_peak, cy_trough, cy_inv, cy_slope, cy_gap), kernels, fq_engine, acache = _pv5_compiled(cfg)
    m: Mapping[str, Any] = metrics if type(metrics) is dict or isinstance(metrics, Mapping) else {}
    try: hit = acache.get(ck := (sic, industry_text))  # SIC/keyword routes ignore metrics, so they are memoised per cfg
    except TypeError: hit = ck = None
    if not hit:
        cls = classify_archetype(symbol, sic, industry_text, m, cfg); hit = cls["archetype"]
        if ck is not None and len(acache) < 65536: acache[ck] = hit if cls["basis"] in ("SIC", "KEYWORD") else False
    fv = (_, _, _, rev_y, ar_y, inv_y, gmc, ebit, e0, r1, r0) = (_f(m, "net_income"), _f(m, "cfo"), _f(m, "total_assets"), _f(m, "revenue_yoy"), _f(m, "ar_yoy"), _f(m, "inventory_yoy"), _f(m, "gross_margin_change"), _f(m, "ebit"), _f(m, "ebit_prior"), _f(m, "revenue"), _f(m, "revenue_prior"))  # == _FQ_KEYS order
    rev_prev, sy, gm, gp1, gp0, arch = _f(m, "revenue_yoy_prev"), _shares_yoy(m), _f(m, "gross_margin"), _f(m, "gross_profit"), _f(m, "gross_profit_prior"), hit
    forensic, (g_org, m_org, org_flags) = fq_engine.evaluate(m, fv), organic_growth_haircut(m, (rev_y, rev_prev, r0, sy)); m_org = org_mult if "MA_INORGANIC_DISCOUNT" in org_flags else m_org
    if gp1 is not None and gp0 is not None and r1 is not None and r0 is not None and r1 > 0 and r0 > 0: gm_c, gm_b, igm = gp1 / r1, gp0 / r0, ((gp1 - gp0) / (r1 - r0) if r1 > r0 else None)
    else: gm_c, gm_b, igm = gm, (None if gm is None or gmc is None else gm - gmc), None
    iom, acc = forensic["incremental_operating_margin"], (None if g_org is None or rev_prev is None else g_org - max(rev_prev, 0.0))  # recovering lost revenue is not acceleration
    lift, asinh, sqrt, exp = (iom - ebit / r1) if iom is not None and ebit is not None and r1 is not None and r1 > 0 else (igm - gm_c) if igm is not None else gmc, math.asinh, math.sqrt, math.exp
    g_kernel = (w1 * (prior if g_org is None else 0.5 * (1.0 + (z := asinh((g_org - mu1) / t1)) / sqrt(1.0 + z * z))) + w2 * (prior if acc is None else 0.5 * (1.0 + (z := asinh((acc - mu2) / t2)) / sqrt(1.0 + z * z))) + w3 * (prior if lift is None else 0.5 * (1.0 + (z := asinh((lift - mu3) / t3)) / sqrt(1.0 + z * z)))) / gk_wsum
    (rows, wsum, th), num, wp = kernels[arch], 0.0, 0.0
    for key, get, mu, tau, w, sgn in rows:
        if (v := _f(m, key) if get is None else get(m, th)) is not None: z = asinh((sgn * v - sgn * mu) / tau); num += w * (0.5 * (1.0 + z / sqrt(1.0 + z * z))); wp += w
    if wp < wsum: u_a = (num + (wsum - wp) * min((num + kappa * prior) / (wp + kappa) if wp + kappa > 0.0 else prior, rho_f if str(m.get("disclosure_regime") or "").upper() in full_regimes else rho_s)) / wsum  # EB: missing -> min(posterior, regime cap < 0.5)
    else: u_a = num / wp if wp > 0.0 else prior
    flags, lc = forensic["flags"] + org_flags, None if lead_confidence is None else cp.finite_float(lead_confidence)
    if inv_y is not None and rev_y is not None and (inv_y - rev_y) > 0.15 and lc is not None and lc > 0: l_tilde = 0.0; flags.append("LEAD_BULLWHIP_BLOCKED")
    elif not tier1_eligible: l_tilde = 0.0
    elif lc is None: l_tilde = prior
    else: w0 = asinh(lc / 0.35); l_tilde = 0.5 * (1.0 + w0 / sqrt(1.0 + w0 * w0))
    b, p_pt, p_fr, p_cy = cw_g * g_kernel + cw_u * u_a + cw_l * l_tilde, 1.0, 1.0, 1.0
    d_dil = dil_missing if sy is None else 1.0 if sy <= dil_tau else exp(-(atm_slope if (m.get("atm_overhang") or m.get("atm_sales_overhang") or ("ATM_SALES_OVERHANG" in _mflags(m)) or (m.get("has_atm") and m.get("equity_capture") == "MATERIAL_OVERHANG")) else dil_slope) * (sy - dil_tau))
    p_sloan = sloan_missing if (sloan := forensic["sloan_accrual"]) is None else 1.0 if sloan <= sloan_tau else exp(-sloan_slope * (sloan - sloan_tau))
    g_wc = max(0.0, (ar_y - rev_y) if ar_y is not None and rev_y is not None else 0.0, (inv_y - rev_y) if inv_y is not None and rev_y is not None else 0.0)
    p_wc = (1.0 if g_wc <= wc_tau else exp(-wc_slope * (g_wc - wc_tau))) * (ma_mult if "MARGIN_ANOMALY" in forensic["flags"] else 1.0)
    f_fresh = 1.0 if freshness == 1.0 else max(0.0, min(1.0, 1.0 if (f_raw := cp.finite_float(freshness)) is None else f_raw))
    pt_gm_max, pt_tol, pt_ratio, pt_slope, cov_min, cov_slope, cov_floor, capex_heavy, hurdle, bloat_slope = ue
    if gm_b is not None and gm_c is not None and (pt := gm_b - gm_c - pt_tol) > 0.0 and (gm_c < pt_gm_max or (igm is not None and igm < pt_ratio * gm_b)): p_pt = exp(-pt_slope * pt); flags.append("LOW_MARGIN_PASSTHROUGH_DRAG")
    if (fcf := _f(m, "fcf_margin")) is not None and fcf > 0.0 and (sbc := _sbc(m)) is not None and fcf <= sbc: flags.append("SBC_MASKED_FCF")
    td_opt, st_opt, lt_opt = _f(m, "total_debt"), _f(m, "short_term_debt"), _f(m, "long_term_debt")
    td = td_opt if td_opt is not None else (st_opt or 0.0) + (lt_opt or 0.0)
    ie, cov_v, cfo_t, ebitda_t, liq = abs(_f(m, "interest_expense") or 0.0), _f(m, "interest_coverage"), _f(m, "cfo_ttm"), _f(m, "ebitda_ttm"), (None if (c := _f(m, "cash")) is None else c + (_f(m, "short_term_investments") or 0.0))
    if ebit is not None and arch != "FINANCIAL_EXCHANGE_INFRA" and (ie > 0.0 or td > 0.0 or cov_v is not None):  # coverage distress (cash-flow aware, net-cash guarded at any EBIT sign) + capex bloat
        net_cash_ok, lev_ok = liq is not None and liq >= td, (liq is None or td - liq > 1.5 * max(ebitda_t or 0.0, cfo_t or 0.0, 0.0)) and (cfo_t is None or ie <= 0.0 or cfo_t < 2.0 * ie)  # drag only when net debt > 1.5x cash earnings and CFO < 2x interest
        cov = max((x for x in (cov_v if cov_v is not None else ebit / ie if ie > 0.0 else None, *(v / ie for v in (ebitda_t, cfo_t) if v is not None and ie > 0.0)) if x is not None), default=None)  # reported (else EBIT) coverage, lifted only by period-aligned TTM EBITDA / CFO
        cg = 1.0 if net_cash_ok or not lev_ok else max(cov_floor, exp(-cov_slope * max(0.0, cov_min - max(0.0, cov)))) if cov is not None else max(cov_floor, exp(-cov_slope * cov_min)) if (ebit <= 0.0 and (cfo_t or 0.0) <= 0.0 and (ebitda_t or 0.0) <= 0.0 and not (liq is not None and liq > (st_opt or 0.0) and liq >= -2.0 * (cfo_t or 0.0))) else 1.0  # no IE data: a GAAP loss fires only without CFO > 0, EBITDA > 0, liquidity above ST-debt wall or 8Q runway
        roc = (((ebit - e0) / (cx * r1)) if e0 is not None and r1 is not None and r1 > 0 else (ebit / ic if (ic := _f(m, "invested_capital")) is not None and ic > 0 else None)) if (cx := _f(m, "capex_to_revenue")) is not None and cx >= capex_heavy > 0 else None
        xg = 0.0 if roc is None else min(1.0, max(0.0, 1.0 - roc / hurdle)); p_fr = cg * exp(-bloat_slope * xg); flags.extend(f for f, on in (("INTEREST_COVERAGE_DISTRESS", cg < 1.0), ("CAPEX_BLOAT_LOW_IROIC", xg > 0.0)) if on)
    if m.get("gm_history") and (pct := _V5_GET["_gm_pct"](m, th)) is not None:  # HW/energy peak margin + inventory excess above inv_gap_min = trap (ramps from 0, no cliff); trough + turning margin keeps full upside
        if arch in ("HARDWARE_SUPPLY_BOTTLENECK", "ENERGY_COMMODITY_CYCLICAL") and pct > cy_peak and inv_y is not None and rev_y is not None and inv_y - rev_y > cy_gap: p_cy = exp(-cy_slope * (pct - cy_peak) / (1.0 - cy_peak) * min(1.0, (inv_y - rev_y - cy_gap) / (cy_inv - cy_gap))); flags.append("CYCLICAL_PEAK_INVENTORY_TRAP")
        elif pct <= cy_trough and (gmc or 0.0) > 0.0: flags.append("CYCLICAL_INFLECTION_BOTTOM")
    sc = min(99.999999, round(100.0 * b * f_fresh * d_dil * p_sloan * p_wc * m_org * p_pt * p_fr * p_cy, 6))
    return {"symbol": str(symbol or "").upper(), "archetype": arch, "score": sc, "base": round(b, 6), "coverage": round(wp / wsum, 6) if wp < wsum else float(wsum > 0.0), "kernels": {"growth": round(g_kernel, 6), "unit_econ": round(u_a, 6), "lead": round(l_tilde, 6)},  # dampers skip round(): exact 1.0 is the common case
            "dampers": {"dilution": d_dil if d_dil == 1.0 else round(d_dil, 6), "sloan": p_sloan if p_sloan == 1.0 else round(p_sloan, 6), "wc": p_wc if p_wc == 1.0 else round(p_wc, 6), "organic": m_org, "freshness": f_fresh if f_fresh == 1.0 else round(f_fresh, 6), "passthrough": p_pt if p_pt == 1.0 else round(p_pt, 6), "fragility": p_fr if p_fr == 1.0 else round(p_fr, 6), "cycle": p_cy if p_cy == 1.0 else round(p_cy, 6)}, "forensic": forensic, "flags": flags}

def workbench_payload(root: Path, as_of: date, out_dir: Path | None = None) -> dict[str, Any]:
    pool = cp.safe_read_json(Path(root) / "data/cache/active_pool.json", {}) or {}
    rows = [assess(str(m.get("symbol") or ""), m.get("sic"), str(m.get("industry") or m.get("layer") or ""), m.get("metrics") or m) for m in (pool.get("members") or ()) if isinstance(m, Mapping) and m.get("symbol")]
    return {"available": bool(rows), "archetypes": list(ARCHETYPES), "assessed": rows[:30], "as_of": as_of.isoformat()}

if __name__ == "__main__":
    import sys; print(json.dumps(assess(*(sys.argv[1:3] or ["NVDA", "3674"])), ensure_ascii=False, indent=2))
