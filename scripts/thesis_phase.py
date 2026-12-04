#!/usr/bin/env python3
"""Time-aware thesis phase from dated, sourced signals."""
from __future__ import annotations

import json, re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence
import core_primitives as cp

ROOT = Path(__file__).resolve().parents[1]
POLICY_PATH = ROOT / "config" / "thesis-phase-policy-v1.json"
PHASES = ("INSUFFICIENT_EVIDENCE", "DISCOVERY", "EARLY_VALIDATION", "COMMERCIAL_VALIDATION",
          "INSTITUTIONAL_VALIDATION", "CONSENSUS", "RELIEVING", "BROKEN")
ENGINE_LIFECYCLE, DIRECTIONS = {"RELIEVING": "CONSENSUS"}, ("UP", "DOWN", "FLAT")

class ThesisPhaseError(ValueError):
    pass

def load_policy(path: Path = POLICY_PATH) -> dict[str, Any]:
    policy = json.loads(path.read_text(encoding="utf-8"))
    if policy.get("schema_version") != 1 or set(policy.get("phase_preference", [])) != set(PHASES):
        raise ThesisPhaseError("THESIS_PHASE_POLICY_INVALID")
    return policy

def _day(value: Any) -> date:
    if isinstance(value, datetime): return value.date()
    if isinstance(value, date): return value
    if isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}(?:T.*)?", value): return date.fromisoformat(value[:10])
    raise ThesisPhaseError("THESIS_SIGNAL_DATE_INVALID")

def validate_signal(signal: Mapping[str, Any], policy: Mapping[str, Any]) -> dict[str, Any]:
    """Closed schema: kind, dated as_of, https source, independence family, optional value/direction/lens."""
    kinds, kind = policy["signal_kinds"], signal.get("kind")
    if kind not in kinds: raise ThesisPhaseError("THESIS_SIGNAL_KIND_INVALID")
    url, family, direction, value, lens = signal.get("source_url"), signal.get("evidence_family"), signal.get("direction"), signal.get("value"), signal.get("lens", "SERENITY")
    if not isinstance(url, str) or not url.startswith("https://") or any(c.isspace() for c in url): raise ThesisPhaseError("THESIS_SIGNAL_SOURCE_INVALID")
    if not isinstance(family, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,63}", family): raise ThesisPhaseError("THESIS_SIGNAL_FAMILY_INVALID")
    if direction is not None and direction not in DIRECTIONS: raise ThesisPhaseError("THESIS_SIGNAL_DIRECTION_INVALID")
    if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float))): raise ThesisPhaseError("THESIS_SIGNAL_VALUE_INVALID")
    if not isinstance(lens, str): raise ThesisPhaseError("THESIS_SIGNAL_LENS_INVALID")
    as_of = _day(signal.get("as_of"))
    announced = _day(signal["announced_at"]) if signal.get("announced_at") is not None else as_of
    return {"signal_id": str(signal.get("signal_id") or f"{kind}:{family}:{signal.get('as_of')}"),
            "kind": kind, "as_of": as_of, "announced_at": announced, "source_url": url, "evidence_family": family,
            "direction": direction, "value": value, "lens": lens, "claim_class": kinds[kind]["class"], "group": kinds[kind]["group"]}

def _expires(sig: Mapping[str, Any], policy: Mapping[str, Any]) -> date:
    return sig["as_of"] + timedelta(days=int(policy["signal_windows_days"][sig["claim_class"]]))

class _ThresholdUnavailable(Exception):
    pass

def _display_threshold(limits: Mapping[str, Any], name: str) -> int | float:
    if name not in limits or cp.finite_float(v := limits[name]) is None: raise _ThresholdUnavailable(name)
    return v

def _financing_summary(counted: list[dict[str, Any]], limits: Mapping[str, Any], scope: str) -> tuple[str, list[str], set[str], bool | None]:
    if scope == "industry": return "NA", ["FINANCING_NOT_APPLICABLE"], set(), None
    codes, support, levels = [], set(), {}
    for kind, bkey, okey in (("DILUTION", "dilution_broken_pct", "dilution_overhang_pct"), ("ATM_CAPACITY", "atm_block_pct_of_market_cap", "atm_overhang_pct_of_market_cap")):
        if not (rows := [s for s in counted if s["kind"] == kind]): codes.append(f"{kind}_NO_APPLICABLE_OBSERVATION"); continue
        newest = max(s["as_of"] for s in rows)
        group = [s for s in rows if s["as_of"] == newest]
        vals = [s["value"] for s in group]
        if any(cp.finite_float(v) is None or (kind == "ATM_CAPACITY" and v < 0) for v in vals): codes.append(f"{kind}_LATEST_VALUE_INVALID"); continue
        if len(set(vals)) != 1: codes.append(f"{kind}_LATEST_VALUE_CONFLICT"); continue
        try:
            lvl = "ENTRY_BLOCK_OBSERVED" if vals[0] >= _display_threshold(limits, bkey) else "OVERHANG_OBSERVED" if vals[0] >= _display_threshold(limits, okey) else "BELOW_OVERHANG_OBSERVED"
        except _ThresholdUnavailable: codes.append(f"{kind}_POLICY_THRESHOLD_UNAVAILABLE"); continue
        levels[kind] = lvl; codes.append(f"{kind}_{lvl}"); support.update(s["signal_id"] for s in group)
    if "ENTRY_BLOCK_OBSERVED" in levels.values(): return "ENTRY_BLOCK_OBSERVED", codes, support, True
    if "OVERHANG_OBSERVED" in levels.values(): return "OVERHANG_OBSERVED", codes, support, (False if len(levels) == 2 else None)
    return ("BELOW_OVERHANG_OBSERVED", codes, support, False) if len(levels) == 2 else ("UNKNOWN", codes, support, None)

def assess_phase(signals: Iterable[Mapping[str, Any]], as_of: Any, *, policy: Mapping[str, Any] | None = None, scope: str = "company") -> dict[str, Any]:
    """Phase at ``as_of`` from the signals dated on or before it and still inside their window."""
    policy = policy or load_policy()
    if scope not in ("company", "industry"): raise ThesisPhaseError("THESIS_SCOPE_INVALID")
    today, limits, ctx_lenses = _day(as_of), policy["thresholds"], set(policy.get("context_only_lenses", []))
    parsed = [validate_signal(s, policy) for s in signals]
    future, known = [s for s in parsed if s["as_of"] > today], [s for s in parsed if s["as_of"] <= today]
    active, expired = [s for s in known if _expires(s, policy) >= today], [s for s in known if _expires(s, policy) < today]
    context = [s for s in active if s["lens"] in ctx_lenses]
    counted = [s for s in active if s["lens"] not in ctx_lenses and (scope != "industry" or s["group"] not in ("capture", "consensus", "falsifier"))]
    families = lambda rows: sorted({r["evidence_family"] for r in rows})
    tightening = [s for s in counted if s["group"] == "constraint" or (s["group"] == "constraint_or_relief" and s["direction"] == "UP")]
    relief = [s for s in counted if s["group"] == "relief" or (s["group"] == "constraint_or_relief" and s["direction"] == "DOWN")]
    capture = [s for s in counted if s["group"] == "capture" and (s["direction"] == "UP" or (s["kind"] == "RAMP_EVIDENCE" and s["direction"] != "DOWN"))]
    latest = {k: max((s for s in counted if s["kind"] == k), key=lambda s: s["as_of"], default=None)
              for k in ("VALUATION_PERCENTILE", "COVERAGE_INITIATIONS", "HOLDER_CROWDING", "DILUTION", "ATM_CAPACITY")}
    dilution, atm, killers = latest["DILUTION"], latest["ATM_CAPACITY"], [s for s in counted if s["kind"] in ("THESIS_KILLER", "CUSTOMER_LOSS")]
    diluted = bool(dilution and (dilution["value"] or 0) >= limits["dilution_broken_pct"])
    atm_blocked = bool(atm and (atm["value"] or 0) >= limits["atm_block_pct_of_market_cap"])

    def classify_core(thr: Callable[[str], Any]) -> tuple[str, list[str], list[Mapping[str, Any]]]:
        if killers: return "BROKEN", ["falsifier active: " + ", ".join(sorted({s["kind"] for s in killers}))], killers
        if len(families(relief)) >= thr("relief_families") and relief and (not tightening or max(s["as_of"] for s in relief) >= max(s["as_of"] for s in tightening)):
            return "RELIEVING", [f"relief confirmed by {len(families(relief))} families and newer than the latest tightening signal"], relief
        if not tightening: return "INSUFFICIENT_EVIDENCE", ["no active constraint signal"], []
        if len(families(tightening)) < thr("confirmed_constraint_families"): return "DISCOVERY", ["constraint seen by one independent family only"], tightening
        if scope == "industry": return "EARLY_VALIDATION", [f"constraint confirmed by {len(families(tightening))} independent families"], tightening
        if not capture: return "EARLY_VALIDATION", ["constraint confirmed; no company-level capture (pricing or margin) yet"], tightening
        val, cov, hld = (latest[k]["value"] if latest[k] else None for k in ("VALUATION_PERCENTILE", "COVERAGE_INITIATIONS", "HOLDER_CROWDING"))
        crowded = (val is not None and val >= thr("valuation_crowded_percentile")) or (cov is not None and cov >= thr("coverage_initiations_institutional") and hld is not None and hld >= thr("holder_crowding_pct"))
        inst = (val is not None and val >= thr("valuation_institutional_percentile")) or (cov is not None and cov >= thr("coverage_initiations_institutional"))
        if crowded: return "CONSENSUS", ["capture visible and consensus crowded (valuation percentile or coverage plus holder crowding)"], tightening + capture
        if inst: return "INSTITUTIONAL_VALIDATION", ["capture visible; institutions arriving"], tightening + capture
        return "COMMERCIAL_VALIDATION", ["constraint confirmed and company capture visible before consensus"], tightening + capture

    if diluted or atm_blocked:
        try: op_phase, op_reasons, op_supp = classify_core(lambda n: _display_threshold(limits, n))
        except _ThresholdUnavailable: op_phase, op_reasons, op_supp = None, ["OPERATING_POLICY_THRESHOLD_UNAVAILABLE"], []
        phase = "BROKEN"
        causes = sorted({s["kind"] for s in killers} | ({"DILUTION"} if diluted else set()) | ({"ATM_CAPACITY"} if atm_blocked else set()))
        reasons, supporting = ["falsifier active: " + ", ".join(causes)], killers + ([dilution] if diluted else []) + ([atm] if atm_blocked else [])
    else:
        op_phase, op_reasons, op_supp = classify_core(lambda n: limits[n])
        phase, reasons, supporting = op_phase, list(op_reasons), op_supp
    overhang = bool((dilution and limits["dilution_overhang_pct"] <= (dilution["value"] or 0) < limits["dilution_broken_pct"])
                    or (atm and limits["atm_overhang_pct_of_market_cap"] <= (atm["value"] or 0) < limits["atm_block_pct_of_market_cap"]))
    if overhang: reasons.append("dilution overhang: equity capture at risk")
    f_status, f_codes, f_supp, f_blocked = _financing_summary(counted, limits, scope)
    catalysts = sorted(s["as_of"] for s in future if s["kind"] == "CATALYST" and s["announced_at"] <= today)
    next_rev = min([*sorted(_expires(s, policy) for s in supporting)[:1], *catalysts[:1]], default=None)
    return {"as_of": today.isoformat(), "scope": scope, "phase": phase, "engine_lifecycle": ENGINE_LIFECYCLE.get(phase, phase),
            "shortage_relieved": phase == "RELIEVING", "extreme_valuation_crowding": phase == "CONSENSUS", "dilution_overhang": overhang,
            "preference_rank": list(policy["phase_preference"]).index(phase) + 1, "constraint_families": families(tightening),
            "relief_families": families(relief), "capture_families": families(capture), "reasons": reasons,
            "supporting_signal_ids": sorted({s["signal_id"] for s in supporting}), "context_only_signal_ids": sorted(s["signal_id"] for s in context),
            "expired_signal_ids": sorted(s["signal_id"] for s in expired), "next_review_at": next_rev.isoformat() if next_rev else None,
            "authorship": policy["authorship"], "operating_phase": op_phase, "operating_reasons": op_reasons,
            "operating_supporting_signal_ids": sorted({s["signal_id"] for s in op_supp}), "financing_status": f_status,
            "financing_reason_codes": f_codes, "financing_supporting_signal_ids": sorted(f_supp), "known_financing_entry_blocked": f_blocked}

def phase_timeline(signals: Sequence[Mapping[str, Any]], dates: Iterable[Any], *, policy: Mapping[str, Any] | None = None, scope: str = "company") -> list[dict[str, Any]]:
    """Phase at each date plus transitions."""
    policy, rows, prev = policy or load_policy(), [], None
    for when in sorted(_day(v) for v in dates):
        r = assess_phase(signals, when, policy=policy, scope=scope)
        rows.append({"as_of": r["as_of"], "phase": r["phase"], "changed": r["phase"] != prev, "reasons": r["reasons"]})
        prev = r["phase"]
    return rows

def screen(candidates: Mapping[str, Sequence[Mapping[str, Any]]], as_of: Any, *, policy: Mapping[str, Any] | None = None, scope: str = "company") -> list[dict[str, Any]]:
    """Order candidates by phase preference, then by independent constraint families; BROKEN last."""
    policy = policy or load_policy()
    rows = [{"subject": s, **assess_phase(sigs, as_of, policy=policy, scope=scope)} for s, sigs in candidates.items()]
    return sorted(rows, key=lambda r: (r["preference_rank"], -len(r["constraint_families"]), -len(r["capture_families"]), r["subject"]))

if __name__ == "__main__":
    import argparse, sys
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--signals", type=Path, required=True, help="JSON object: subject -> list of signals")
    ap.add_argument("--as-of", required=True); ap.add_argument("--scope", choices=("company", "industry"), default="company")
    args = ap.parse_args()
    try: print(json.dumps(screen(json.loads(args.signals.read_text(encoding="utf-8")), args.as_of, scope=args.scope), ensure_ascii=False, indent=2))
    except (OSError, ValueError) as err: print(json.dumps({"error": str(err)})); sys.exit(1)
