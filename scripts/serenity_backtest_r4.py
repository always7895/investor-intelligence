#!/usr/bin/env python3
"""v3.4.7 T09b: walk-forward point-in-time backtest of the frozen r4 rules and the KEPT / DROPPED receipt.

Input rows are built elsewhere from SEC filings only: {cik, asof, features, outcome, terminal}. `features` come from
serenity_rules_r4.features (rows filed up to `asof`), `outcome` is the forward four-quarter revenue growth (None when unknown) and
`terminal` marks a Form 25 / 15-12 inside the window (outcome then -1.0 in the pessimistic treatment); `silent` marks a member with no outcome,
no terminal form and no periodic filing for a year (-1.0 only in the third treatment; a row without the key is not silent). Prices are not part of this
release's data (public SEC/BLS only), so price rules are reported UNVALIDATED, never silently kept.
"""
from __future__ import annotations

import hashlib
import json
import random
import statistics
from collections import defaultdict
from typing import Any

import serenity_rules_r4 as r4

MIN_GROUP_PER_QUARTER = 5
TREATMENTS = ("PESSIMISTIC_TERMINAL_MINUS_100", "EXCLUDE_TERMINAL", "PESSIMISTIC_TERMINAL_AND_SILENT_MINUS_100")


def _clip(value: float, bounds: list[float]) -> float:
    return max(bounds[0], min(bounds[1], value))


def _usable(rows: list[dict[str, Any]], treatment: str, bounds: list[float]) -> list[dict[str, Any]]:
    out = []
    for row in rows:
        if row.get("terminal") or (row.get("silent") and treatment == TREATMENTS[2]):  # silent = no filing, no terminal form: counted as gone only in the third treatment
            if treatment == "EXCLUDE_TERMINAL":
                continue
            out.append({**row, "y": -1.0})
        elif row.get("outcome") is not None:
            out.append({**row, "y": _clip(row["outcome"], bounds)})
    return out


def quarterly_spreads(rows: list[dict[str, Any]], group_of) -> dict[str, dict[str, Any]]:
    """Per as-of quarter: median outcome of the PASS group minus the FAIL group (None when a group has < 5 names)."""
    by_quarter: dict[str, dict[str, list[float]]] = defaultdict(lambda: {"PASS": [], "FAIL": []})
    for row in rows:
        group = group_of(row)
        if group in ("PASS", "FAIL"):
            by_quarter[row["asof"]][group].append(row["y"])
    result = {}
    for quarter, groups in sorted(by_quarter.items()):
        ok = min(len(groups["PASS"]), len(groups["FAIL"])) >= MIN_GROUP_PER_QUARTER
        result[quarter] = {"n_pass": len(groups["PASS"]), "n_fail": len(groups["FAIL"]),
                           "spread": round(statistics.median(groups["PASS"]) - statistics.median(groups["FAIL"]), 6) if ok else None}
    return result


def _period(spreads: dict[str, dict[str, Any]], lo: str, hi: str, expect: str, min_n: int) -> dict[str, Any]:
    chosen = {q: v for q, v in spreads.items() if lo <= q <= hi}
    values = [v["spread"] for v in chosen.values() if v["spread"] is not None]
    sign = 1 if expect == "higher" else -1
    return {"quarters": len(chosen), "quarters_with_spread": len(values), "n_pass": sum(v["n_pass"] for v in chosen.values()),
            "mean_spread": round(statistics.fmean(values), 6) if values else None,
            "share_expected_sign": round(sum(1 for v in values if v * sign > 0) / len(values), 4) if values else None,
            "enough": sum(v["n_pass"] for v in chosen.values()) >= min_n and len(values) >= 2}


def _bootstrap_ci(values: list[float], resamples: int, seed: int) -> list[float] | None:
    if len(values) < 3:
        return None
    rng = random.Random(seed)
    means = sorted(statistics.fmean(rng.choices(values, k=len(values))) for _ in range(resamples))
    return [round(means[int(0.025 * resamples)], 6), round(means[int(0.975 * resamples) - 1], 6)]


def _decide(per_treatment: dict[str, dict[str, Any]], expect: str) -> tuple[str, list[str]]:
    reasons = []
    for name, res in per_treatment.items():
        fit, test = res["fit"], res["test"]
        if not (fit["enough"] and test["enough"]):
            reasons.append(f"N_TOO_SMALL:{name}")
            continue
        sign = 1 if expect == "higher" else -1
        if not fit["mean_spread"] * sign > 0:
            reasons.append(f"FIT_SIGN:{name}")
        if not test["mean_spread"] * sign > 0:
            reasons.append(f"TEST_SIGN:{name}")
        if test["share_expected_sign"] < 2 / 3:
            reasons.append(f"TEST_QUARTERS_BELOW_2_3:{name}")
    if reasons:
        return "DROPPED", reasons
    marginal = any(ci is None or ci[0] <= 0 <= ci[1] for ci in (per_treatment[name]["test_mean_ci95"] for name in TREATMENTS))
    return ("KEPT_MARGINAL" if marginal else "KEPT"), reasons  # F09/N05: a CI95 spanning 0 under any treatment is kept only as marginal


def evaluate_rule(rows: list[dict[str, Any]], group_of, expect: str, protocol: dict[str, Any]) -> dict[str, Any]:
    per: dict[str, dict[str, Any]] = {}
    for treatment in TREATMENTS:
        spreads = quarterly_spreads(_usable(rows, treatment, protocol["winsor"]), group_of)
        fit = _period(spreads, protocol["fit"][0], protocol["fit"][1], expect, protocol["min_pass_names_per_period"])
        test = _period(spreads, protocol["test"][0], protocol["test"][1], expect, protocol["min_pass_names_per_period"])
        values = [v["spread"] for q, v in spreads.items() if protocol["test"][0] <= q <= protocol["test"][1] and v["spread"] is not None]
        per[treatment] = {"fit": fit, "test": test, "test_mean_ci95": _bootstrap_ci(values, protocol["bootstrap"]["resamples"], protocol["bootstrap"]["seed"])}
    verdict, reasons = _decide(per, expect)
    return {"verdict": verdict, "reasons": reasons, "treatments": per}


def run_backtest(rows: list[dict[str, Any]], cfg: dict[str, Any]) -> dict[str, Any]:
    """KEPT / DROPPED / UNVALIDATED per rule plus the capture-score and killer-gate lines. Deterministic: same rows + config give the same receipt."""
    protocol = cfg["protocol"]
    evaluated = []
    for row in rows:
        e = r4.evaluate(row["features"], cfg)
        evaluated.append({**row, "rules": e["rules"], "killers": e["killers"], "capture_score": e["capture_score"]})
    by_asof: dict[str, list[float]] = defaultdict(list)
    for row in evaluated:
        if row["capture_score"] is not None:
            by_asof[row["asof"]].append(row["capture_score"])
    cut = {q: sorted(v)[int(len(v) * 0.8)] for q, v in by_asof.items() if len(v) >= 10}
    rules = {}
    for rule in cfg["rules"]:
        if rule["status"] != "COMPUTABLE_SEC":
            verdict = "UNDEFINED" if rule["status"] == "UNDEFINED" else "UNVALIDATED"
            rules[rule["id"]] = {"verdict": verdict, "reasons": [rule["status"]], "note": rule["note"]}
            continue
        rules[rule["id"]] = evaluate_rule(evaluated, lambda row, rid=rule["id"]: row["rules"].get(rid), rule["expect"], protocol)
    extra = {
        "CAPTURE_SCORE_TOP_QUINTILE": evaluate_rule(evaluated, lambda row: None if row["asof"] not in cut or row["capture_score"] is None else ("PASS" if row["capture_score"] >= cut[row["asof"]] and row["capture_score"] > 0 else "FAIL"), "higher", protocol),
        "H6_NO_THESIS_KILLER": evaluate_rule(evaluated, lambda row: None if row["features"] is None else ("FAIL" if row["killers"] else "PASS"), "higher", protocol),
    }
    counts = defaultdict(int)
    for item in {**rules, **extra}.values():
        counts[item["verdict"]] += 1
    return {"rules": rules, "extra_lines": extra, "counts": dict(sorted(counts.items())), "rows": len(rows), "quarters": sorted({r["asof"] for r in rows})[:1] + sorted({r["asof"] for r in rows})[-1:]}


def rows_sha256(rows: list[dict[str, Any]]) -> str:
    return hashlib.sha256(json.dumps(rows, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
