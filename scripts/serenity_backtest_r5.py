#!/usr/bin/env python3
"""v3.5.1-r T2 B3/B4/B5: walk-forward validation of the r5 rules on the PIT rows (scripts/serenity_rows_r5.py) and the KEPT / DROPPED / UNVALIDATED receipt.

Per rule and outcome (REV4Q, EXC6M, EXC12M) and treatment (PRIMARY: failure = -100 %, merger excluded; SENSITIVITY: every terminal name excluded): the quarterly PASS-minus-FAIL
spread of the mean winsorised outcome (r4 used the median, which ignores a -100 % tail unless it is over half of a group), its fit and test period means, a overlap-corrected error (max of Newey-West and iid) and a one-sided Student-t p-value; Benjamini-Hochberg q-values across all rules x outcomes
(test period, PRIMARY). Equal weights, nothing fitted. KEPT / DROPPED / UNVALIDATED rules are in config/serenity-rules-r5-v1.json `protocol.keep_rule`.
The receipt is deterministic: same rows + config + run_on give the same bytes.

shortcut: with a few quarters the p-value stays rough (Student t, df = quarters - 1, standard error = max(Newey-West, iid)); the verdict therefore also needs `min_test_quarters` test quarters
(8 on the primary price outcome) and the sign under both treatments; upgrade with a block bootstrap when the price history is longer than 3 years.

Real run (the master, after the compact store and the prices are complete; reads local files only):
  python scripts/serenity_backtest_r5.py --root <runtime root> --pit-dir <sec_pit dir> --run-on YYYY-MM-DD [--sic-json F] [--events-json F] [--rows-out rows.json.gz] [--receipt PATH]
"""
from __future__ import annotations

import argparse
import bisect
import gzip
import json
import math
import statistics
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))
import serenity_rows_r5 as rows5  # noqa: E402
from serenity_rules_r4 import OPS  # noqa: E402

ROOT = SCRIPT_DIR.parent
RECEIPT = ROOT / "config" / "serenity-r5-receipt-v1.json"
TREATMENTS = ("PRIMARY", "SENSITIVITY")
OUTCOMES = {"REV4Q": ("rev", 365), "EXC6M": ("r6", 182), "EXC12M": ("r12", 365)}
SCORED = ("COMPUTABLE_SEC", "COMPUTABLE_PRICE", "COMPUTABLE_PRICE_SEMI")
CAPTURE, H6 = "CAPTURE_SCORE_TOP_QUINTILE", "H6_NO_THESIS_KILLER"
PIT_COVERAGE_FLOOR = 0.99   # members with a PIT record / members: below it the sample is survivor-biased (UNVALIDATED)


# ---------------------------------------------------------------------------------------------------------------- rule states
def rule_state(rule: dict[str, Any], f: dict[str, Any], semi: bool) -> str | None:
    """PASS / FAIL / UNKNOWN (a missing input is never zero) / NEUTRAL (R08 on a non-semiconductor name); None for a rule that is not computable."""
    if rule["status"] not in SCORED:
        return None
    if rule["status"] == "COMPUTABLE_PRICE_SEMI" and not semi:
        return "NEUTRAL"
    value = f.get(rule["input"])
    return "UNKNOWN" if value is None else ("PASS" if OPS[rule["op"]](value, rule["threshold"]) else "FAIL")


MIN_CUT_NAMES = 10


def capture_cuts(rows: list[dict[str, Any]], cfg: dict[str, Any]) -> dict[str, float]:
    """Per quarter bucket: the capture score at the 80th percentile of ALL the rows of the bucket (>= 10 names), as in r4 but without a sample. For the receipt and for a single as-of day
    (the score); the walk-forward itself uses `row_cuts`, which sees only what was filed by each row's as-of day."""
    by_q: dict[str, list[float]] = defaultdict(list)
    for row in rows:
        if row["f"].get("capture_score") is not None:
            by_q[row["q"]].append(row["f"]["capture_score"])
    quantile = cfg["extra_lines"][CAPTURE]["quantile"]
    return {q: sorted(v)[int(len(v) * quantile)] for q, v in sorted(by_q.items()) if len(v) >= MIN_CUT_NAMES}


def row_cuts(rows: list[dict[str, Any]], cfg: dict[str, Any]) -> list[float | None]:
    """The capture cut of each row from the capture scores of the rows of its bucket filed on or before the row's as-of day only (no later filing of the quarter is seen, R25 P3-06);
    None until MIN_CUT_NAMES scores exist."""
    quantile, out, by_q = cfg["extra_lines"][CAPTURE]["quantile"], [None] * len(rows), defaultdict(list)
    for i, row in enumerate(rows):
        by_q[row["q"]].append(i)
    for idx in by_q.values():
        idx.sort(key=lambda i: rows[i]["asof"])
        seen: list[float] = []
        j = 0
        while j < len(idx):
            k = j
            while k < len(idx) and rows[idx[k]]["asof"] == rows[idx[j]]["asof"]:   # one as-of day sees all of its own day
                if rows[idx[k]]["f"].get("capture_score") is not None:
                    bisect.insort(seen, rows[idx[k]]["f"]["capture_score"])
                k += 1
            cut = seen[int(len(seen) * quantile)] if len(seen) >= MIN_CUT_NAMES else None
            for m in range(j, k):
                out[idx[m]] = cut
            j = k
    return out


def row_states(row: dict[str, Any], cfg: dict[str, Any], cut: float | None) -> dict[str, str]:
    states = {r["id"]: s for r in cfg["rules"] if (s := rule_state(r, row["f"], row.get("semi", False))) is not None}
    score = row["f"].get("capture_score")
    states[CAPTURE] = "UNKNOWN" if score is None or cut is None else ("PASS" if score >= cut and score > 0 else "FAIL")
    late = row["f"].get("late_notices_12m")
    states[H6] = "UNKNOWN" if late is None else ("FAIL" if late > 0 else "PASS")
    return states


# ---------------------------------------------------------------------------------------------------------------- outcomes
rev_due = rows5.rev_due   # the filing-calendar due day of the report four quarters on (defined beside the rows)


def outcome_values(rows: list[dict[str, Any]], outcome: str, treatment: str, cfg: dict[str, Any], last_price: str, run_on: str | None = None) -> dict[int, float]:
    """{row index: y}. A row is in the sample only when its whole horizon has elapsed for everyone (as-of + horizon <= `last_price`, the last price date of the run): a failure inside a
    horizon that is still open must not enter early while its survivors cannot (R25 P2-01). The revenue outcome is read from a filing, not a price: a row is in the sample once its forward report is on file
    AND the report is due (`rev_due`: fiscal slot + 365 days + the form's filing deadline, against `run_on`, default `last_price`): every filer of a bucket enters on the same rule, fast or slow; a due and unfiled
    report has no value and is counted as missing; nothing waits for a price date. Terminal inside the horizon: FAIL = -1.0 on the PRICE outcomes in PRIMARY only (a failed company has no revenue growth to score: REV4Q
    leaves it out and the receipt counts it), every other terminal class (and every terminal in SENSITIVITY) = no value. Price outcomes are the
    winsorised total return minus the equal-weight mean of the eligible rows of the same quarter bucket (that mean includes the -100 % names in PRIMARY)."""
    field, days = OUTCOMES[outcome]
    lo, hi = cfg["protocol"]["winsor"]
    raw: dict[int, float] = {}
    for i, row in enumerate(rows):
        if outcome != "REV4Q" and not row["elig"]:
            continue
        if outcome == "REV4Q":
            if row.get(field) is None or rev_due(row, cfg) > (run_on or last_price):
                continue   # no forward report on file (terminal_coverage counts the due ones), or not yet DUE: a report filed ahead of its deadline waits, so the newest bucket is not selected on filing speed (R28 P3-F)
        elif (date.fromisoformat(row["asof"]) + timedelta(days=days)).isoformat() > last_price:
            continue
        td = row.get("td")
        if row.get("tc") and td and row["asof"] < td <= (date.fromisoformat(row["asof"]) + timedelta(days=days)).isoformat():
            if row["tc"] == "FAIL" and treatment == "PRIMARY" and outcome != "REV4Q":
                raw[i] = -1.0
        elif row.get(field) is not None:
            raw[i] = max(lo, min(hi, row[field]))
    if outcome == "REV4Q":
        return raw
    by_q: dict[str, list[float]] = defaultdict(list)
    for i, y in raw.items():
        by_q[rows[i]["q"]].append(y)
    bench = {q: statistics.fmean(v) for q, v in by_q.items()}
    return {i: y - bench[rows[i]["q"]] for i, y in raw.items()}


# ---------------------------------------------------------------------------------------------------------------- statistics
def newey_west(values: list[float], lag: int) -> tuple[float, float]:
    """(mean, Newey-West standard error of the mean) with the Bartlett kernel; (mean, 0.0) when the series has no variation."""
    n = len(values)
    mean = statistics.fmean(values)
    d = [v - mean for v in values]
    var = sum(x * x for x in d) / n
    for k in range(1, min(lag, n - 1) + 1):
        var += 2 * (1 - k / (lag + 1)) * sum(d[i] * d[i - k] for i in range(k, n)) / n
    return mean, math.sqrt(var / n) if var > 0 else 0.0


def inference_se(values: list[float], lag: int) -> tuple[float, float]:
    """(mean, standard error): the larger of the Newey-West error and the iid error, because a Bartlett error on a handful of quarters can fall below the iid one (R25 P2-02)."""
    mean, nw = newey_west(values, lag)
    iid = statistics.stdev(values) / math.sqrt(len(values)) if len(values) > 1 else 0.0
    return mean, max(nw, iid)


def _betacf(a: float, b: float, x: float) -> float:
    """Continued fraction of the incomplete beta function (modified Lentz)."""
    tiny, qab, qap, qam = 1e-30, a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    d = 1.0 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, 300):
        m2 = 2 * m
        for num in (m * (b - m) * x / ((qam + m2) * (a + m2)), -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))):
            d = 1.0 + num * d
            d = 1.0 / (d if abs(d) > tiny else tiny)
            c = 1.0 + num / c
            c = c if abs(c) > tiny else tiny
            h *= d * c
        if abs(d * c - 1.0) < 1e-12:
            break
    return h


def t_sf(t: float, df: int) -> float:
    """P(T > t) of Student's t with `df` degrees of freedom (regularised incomplete beta, no scipy)."""
    x = df / (df + t * t)
    lbeta = math.lgamma(df / 2) + math.lgamma(0.5) - math.lgamma(df / 2 + 0.5)
    front = math.exp(df / 2 * math.log(x) + 0.5 * math.log(1 - x) - lbeta) if 0 < x < 1 else 0.0
    tail = front * _betacf(df / 2, 0.5, x) / (df / 2) if x < (df / 2 + 1) / (df / 2 + 1.5 + 1) else 1.0 - front * _betacf(0.5, df / 2, 1 - x) / 0.5
    return 0.5 * tail if t > 0 else 1.0 - 0.5 * tail


def one_sided_p(mean: float, se: float, sign: int, df: int) -> float | None:
    """One-sided Student-t p-value that the mean has the expected sign; None when the series has no variation (not testable, never p = 0)."""
    return None if se == 0.0 else t_sf(sign * mean / se, df)


def benjamini_hochberg(pvalues: dict[Any, float]) -> dict[Any, float]:
    """BH step-up adjusted p-values (q-values) over the whole family."""
    order = sorted(pvalues, key=lambda k: (pvalues[k], str(k)))
    m, out, running = len(order), {}, 1.0
    for rank in range(m, 0, -1):
        k = order[rank - 1]
        running = min(running, pvalues[k] * m / rank)
        out[k] = running
    return out


def quarterly_spreads(rows: list[dict[str, Any]], ys: dict[int, float], groups: list[str | None], min_group: int) -> dict[str, dict[str, Any]]:
    by_q: dict[str, dict[str, list[float]]] = defaultdict(lambda: {"PASS": [], "FAIL": []})
    for i, y in ys.items():
        if groups[i] in ("PASS", "FAIL"):
            by_q[rows[i]["q"]][groups[i]].append(y)
    out = {}
    for q, g in sorted(by_q.items()):
        ok = min(len(g["PASS"]), len(g["FAIL"])) >= min_group
        out[q] = {"n_pass": len(g["PASS"]), "n_fail": len(g["FAIL"]), "spread": round(statistics.fmean(g["PASS"]) - statistics.fmean(g["FAIL"]), 6) if ok else None}
    return out


def period_stats(spreads: dict[str, dict[str, Any]], lo: str, hi: str, expect: str, lag: int, min_pass: int, min_quarters: int) -> dict[str, Any]:
    chosen = {q: v for q, v in spreads.items() if lo <= q <= hi}
    vals = [v["spread"] for v in chosen.values() if v["spread"] is not None]
    sign = 1 if expect == "higher" else -1
    out: dict[str, Any] = {"quarters": len(chosen), "quarters_with_spread": len(vals), "n_pass": sum(v["n_pass"] for v in chosen.values()), "mean_spread": None,
                           "share_expected_sign": None, "se": None, "p_one_sided": None, "zero_variance": False}
    if len(vals) > 1:
        mean, se = inference_se(vals, lag)
        p = one_sided_p(mean, se, sign, len(vals) - 1)
        out.update(mean_spread=round(mean, 6), share_expected_sign=round(sum(1 for v in vals if v * sign > 0) / len(vals), 4), se=round(se, 6), p_one_sided=None if p is None else round(p, 6), zero_variance=p is None)
    elif vals:
        out.update(mean_spread=round(vals[0], 6), share_expected_sign=1.0 if vals[0] * sign > 0 else 0.0)
    out["enough"] = out["n_pass"] >= min_pass and len(vals) >= min_quarters and not out["zero_variance"]
    return out


# ---------------------------------------------------------------------------------------------------------------- the walk-forward
def _signed(period: dict[str, Any], expect: str) -> bool:
    return period["mean_spread"] is not None and period["mean_spread"] * (1 if expect == "higher" else -1) > 0


def _walk(rows: list[dict[str, Any]], cfg: dict[str, Any], last_price: str, run_on: str | None) -> dict[str, dict[str, Any]]:
    """The walk-forward of one sample: per tested rule and outcome the fit / test statistics under both treatments and the Benjamini-Hochberg q of the PRIMARY test p-values (the family is this
    sample's own). No verdict yet."""
    proto = cfg["protocol"]
    states = [row_states(r, cfg, cut) for r, cut in zip(rows, row_cuts(rows, cfg))]
    tested = [(r["id"], r["expect"], r["status"]) for r in cfg["rules"] if r["status"] in SCORED] + [(i, cfg["extra_lines"][i]["expect"], "LINE") for i in (CAPTURE, H6)]
    ys = {(o, t): outcome_values(rows, o, t, cfg, last_price, run_on) for o in OUTCOMES for t in TREATMENTS}
    results: dict[str, dict[str, Any]] = {}
    for rid, expect, _ in tested:
        groups = [s.get(rid) for s in states]
        res: dict[str, Any] = {"expect": expect, "rows_pass": groups.count("PASS"), "rows_fail": groups.count("FAIL"), "outcomes": {}}
        for outcome in OUTCOMES:
            w, lag = proto["windows"][outcome], proto["overlap_lags"][outcome]
            res["outcomes"][outcome] = {t: {phase: period_stats(quarterly_spreads(rows, ys[(outcome, t)], groups, proto["min_pass_names_per_group"]), w[phase][0], w[phase][1], expect, lag,
                                                                 proto["min_pass_names_per_period"], proto["min_test_quarters"][outcome] if phase == "test" else 2)
                                            for phase in ("fit", "test")} for t in TREATMENTS}
        results[rid] = res
    family = {(rid, o): res["outcomes"][o]["PRIMARY"]["test"]["p_one_sided"] for rid, res in results.items() for o in OUTCOMES if res["outcomes"][o]["PRIMARY"]["test"]["enough"]}
    qvalues = benjamini_hochberg(family)
    for rid, res in results.items():
        for o in OUTCOMES:
            res["outcomes"][o]["q"] = None if (rid, o) not in qvalues else round(qvalues[(rid, o)], 6)
    results["__family__"] = {"size": len(family)}
    return results


def _without_proxy(full: dict[str, Any], alone: dict[str, Any], prim: str, removed: int, expect: str) -> dict[str, Any]:
    """The robustness block of one rule: the primary price outcome on the sample WITHOUT the proxy-admitted rows (their number, enough data, the expected sign of the fit and test spread under
    both treatments, the q): a KEPT must hold here too (R28 P2-F). With no proxy-admitted row the sample is the same and the block repeats the full figures."""
    parts = [alone["outcomes"][prim][t][p] for t in TREATMENTS for p in ("fit", "test")]
    return {"rows_removed": removed, "enough": all(p["enough"] for p in parts), "signs_ok": all(_signed(p, expect) for p in parts), "q": alone["outcomes"][prim]["q"], "q_with_proxy": full["outcomes"][prim]["q"],
            "mean_spread": {f"{t}_{p}": alone["outcomes"][prim][t][p]["mean_spread"] for t in TREATMENTS for p in ("fit", "test")}}


def run_backtest(rows: list[dict[str, Any]], cfg: dict[str, Any], last_price: str, *, settle_complete: bool = True, unplaced_endings: int = 0, run_on: str | None = None,
                 survivor_floor: str | None = None, research_complete: bool = True, pit_coverage: float = 1.0) -> dict[str, Any]:
    """{"rules": {id: verdict block}, "extra_lines": {...}, "counts", "capture", "rows"}. Deterministic. The walk-forward runs on the full sample and, when proxy-admitted rows exist, again without them."""
    proto = cfg["protocol"]
    cuts = capture_cuts(rows, cfg)
    results = _walk(rows, cfg, last_price, run_on)
    family_size = results.pop("__family__")["size"]
    plain = [r for r in rows if not r.get("pe")]
    alone = _walk(plain, cfg, last_price, run_on) if len(plain) < len(rows) else None
    if alone is not None:
        alone.pop("__family__")
    for rid, res in results.items():
        res["without_proxy"] = _without_proxy(res, alone[rid] if alone is not None else res, proto["primary_price_outcome"], len(rows) - len(plain), res["expect"])
    coverage = terminal_coverage(rows, cfg, last_price, settle_complete=settle_complete, unplaced_endings=unplaced_endings, research_complete=research_complete, run_on=run_on, pit_coverage=pit_coverage)
    for rid, res in results.items():
        res["verdict"], res["reasons"] = decide(res, proto, coverage, survivor_floor)
    blocks = {}
    for r in cfg["rules"]:
        if r["id"] in results:
            blocks[r["id"]] = results[r["id"]]
        else:
            blocks[r["id"]] = {"verdict": "UNDEFINED" if r["status"] == "UNDEFINED" else "UNVALIDATED", "reasons": [r["status"]], "note": r["note"]}
    extra = {i: results[i] for i in (CAPTURE, H6)}
    counts: dict[str, int] = defaultdict(int)
    for b in {**blocks, **extra}.values():
        counts[b["verdict"]] += 1
    return {"rules": blocks, "extra_lines": extra, "counts": dict(sorted(counts.items())), "family_size": family_size, "terminal_coverage": coverage, "rows": len(rows),
            "capture": {"quantile": cfg["extra_lines"][CAPTURE]["quantile"], "names_per_quarter_basis": "every PIT row of the quarter bucket (the end-of-bucket cut, for the receipt; each row is judged by the cut of the rows filed on or before its as-of day)", "cut_by_quarter": {q: round(v, 4) for q, v in cuts.items()}}}


def _gate_block(rows: list[dict[str, Any]], days: int, last_price: str, cfg: dict[str, Any], unplaced_endings: int, require: bool) -> dict[str, Any]:
    """The survivor arithmetic of one set of rows (a whole sample or one window) for one price horizon: failure rows with -100 % applied, dropped, unclassified endings, the coverage share and the
    verdict of the gate (ok, reason). `require` = the set holds enough names that failures must be in it."""
    floor, gate = cfg["protocol"]["failure_coverage_floor"], cfg["protocol"]["failure_gate"]
    done = [r for r in rows if r.get("tc") and r.get("td") and (date.fromisoformat(r["asof"]) + timedelta(days=days)).isoformat() <= last_price
            and r["asof"] < r["td"] <= (date.fromisoformat(r["asof"]) + timedelta(days=days)).isoformat()]
    fail = [r for r in done if r["tc"] == "FAIL"]
    unknown = [r for r in done if r["tc"] == "UNK"]
    applied = sum(bool(r["elig"]) for r in fail)
    candidates = len(fail) + len(unknown) + unplaced_endings
    share = applied / candidates if candidates else None
    reason = None if not require or len(fail) >= gate["min_failure_rows"] else "NO_FAILURE_ROWS"
    reason = reason or (None if share is None or share >= floor else "COVERAGE")
    return {"PRIMARY": {"failure_rows": len(fail), "minus_100_applied": applied, "dropped_no_price_or_liquidity": len(fail) - applied, "applied_from_last_known_eligibility": sum(bool(r["elig"] and r.get("lk")) for r in fail),
                        "applied_from_eligibility_proxy": sum(bool(r["elig"] and r.get("pe")) for r in fail), "merger_class_excluded": len(done) - len(fail) - len(unknown)},
            "SENSITIVITY": {"terminal_rows_excluded": len(done)}, "unclassified_endings": len(unknown), "unplaced_endings": unplaced_endings,
            "failure_coverage": None if share is None else round(share, 4), "floor": floor, "gate_required": require, "min_failure_rows": gate["min_failure_rows"], "ok": reason is None, "reason": reason}


def terminal_coverage(rows: list[dict[str, Any]], cfg: dict[str, Any], last_price: str, *, settle_complete: bool = True, unplaced_endings: int = 0, research_complete: bool = True,
                      run_on: str | None = None, pit_coverage: float = 1.0) -> dict[str, Any]:
    """Per price outcome: the survivor arithmetic of the whole sample (information) and, decisive, of each walk-forward window separately (`windows.fit`, `windows.test`): failure rows with -100 %
    applied (a price at the as-of day, the last liquid bar of an ended series, or the PIT eligibility proxy), dropped ones, unclassified endings, `unplaced_endings`, merger-class rows excluded.
    A window with more than failure_gate.universe_names names must hold >= failure_gate.min_failure_rows failure rows and a coverage >= failure_coverage_floor, else the outcome is not ok
    (R27 P2-C: a collector-era failure must not pay for a survivor-only fit window). SENSITIVITY applies nothing by design. `settle_complete` / `research_complete`: the SEC lookups of the
    universe job / of the research stage are finished (a verdict needs both)."""
    gate, out = cfg["protocol"]["failure_gate"], {}
    for outcome in ("EXC6M", "EXC12M"):
        days = OUTCOMES[outcome][1]
        whole = _gate_block(rows, days, last_price, cfg, unplaced_endings, False)
        windows = {}
        for phase in ("fit", "test"):
            lo, hi = cfg["protocol"]["windows"][outcome][phase]
            part = [r for r in rows if lo <= r["q"] <= hi]
            windows[phase] = {"window": [lo, hi], **_gate_block(part, days, last_price, cfg, unplaced_endings, len({r["cik"] for r in part}) > gate["universe_names"])}
        bad = [(p, w) for p, w in windows.items() if not w["ok"]]
        out[outcome] = {**whole, "windows": windows, "settle_complete": settle_complete, "research_complete": research_complete, "pit_coverage": pit_coverage, "ok": not bad, "reason": bad[0][1]["reason"] if bad else None}
    out["REV4Q"] = {"due_without_forward_report": sum(r.get("tc") is None and r.get("rev") is None and rev_due(r, cfg) <= (run_on or last_price) for r in rows),
                    "failure_rows_left_out": sum(r.get("tc") == "FAIL" and bool(r.get("td")) and r["asof"] < r["td"] <= (date.fromisoformat(r["asof"]) + timedelta(days=365)).isoformat() for r in rows),
                    "note": "a failed company has no four-quarter revenue growth to score: left out of REV4Q (the price outcomes carry the -100 %)"}
    return out


def decide(res: dict[str, Any], proto: dict[str, Any], coverage: dict[str, Any], survivor_floor: str | None = None) -> tuple[str, list[str]]:
    """UNVALIDATED (data, survivor list, survivor coverage) -> DROPPED (sign, FDR, confirmation) -> KEPT, with every reason named. `survivor_floor` = the first quarter bucket whose failed names
    the full-index covers (None = not checked): a window the verdict reads (the price outcome's fit, the revenue outcome's test) that starts before it is UNVALIDATED."""
    expect, prim, conf = res["expect"], proto["primary_price_outcome"], proto["confirm_price_outcome"]
    if res["rows_pass"] == 0 or res["rows_fail"] == 0:
        return "UNVALIDATED", ["NO_INPUT" if res["rows_pass"] + res["rows_fail"] == 0 else "ONE_SIDED_GROUPS"]
    if survivor_floor is not None:
        early = [f"WINDOW_BEFORE_SURVIVOR_COVERAGE:{o}:{start}<{survivor_floor}" for o, start in ((prim, proto["windows"][prim]["fit"][0]), ("REV4Q", proto["windows"]["REV4Q"]["test"][0])) if start < survivor_floor]
        if early:
            return "UNVALIDATED", early
    if not coverage[prim]["settle_complete"]:   # terminal lookups of the universe job still pending: failures may sit unclassified
        return "UNVALIDATED", ["TERMINAL_LOOKUPS_INCOMPLETE"]
    if not coverage[prim]["research_complete"]:   # the research stage 1 (SEC lookups of the research-only members) is unfinished or some lookup keeps failing: those members are silently absent (checked before the PIT floor: an unfinished lookup is the named cause of the coverage hole)
        return "UNVALIDATED", ["RESEARCH_LOOKUPS_INCOMPLETE"]
    if coverage[prim]["pit_coverage"] < PIT_COVERAGE_FLOOR:   # a half-filled PIT store is a survivor-biased sample
        return "UNVALIDATED", [f"PIT_COVERAGE:{coverage[prim]['pit_coverage']}<{PIT_COVERAGE_FLOOR}"]
    if not coverage[prim]["ok"]:   # PRIMARY would silently equal SENSITIVITY in some window: the survivorship guard is not measured there, so no price verdict stands
        out = []
        for phase, w in coverage[prim]["windows"].items():
            if w["reason"] == "NO_FAILURE_ROWS":
                out.append(f"NO_FAILURE_ROWS:{prim}:{phase}:{w['PRIMARY']['failure_rows']}<{w['min_failure_rows']}")
            elif w["reason"]:
                out.append(f"TERMINAL_PRICE_COVERAGE:{prim}:{phase}:{w['failure_coverage']}<{w['floor']}")
        return "UNVALIDATED", out
    # the revenue outcome only confirms the sign in the test period (a price rule's inputs may not exist in the longer revenue fit window); the price outcome needs fit and test under both treatments
    short = [f"{'ZERO_VARIANCE' if res['outcomes'][o][t][phase]['zero_variance'] else 'N_TOO_SMALL'}:{o}:{t}:{phase}" for o, ts, phases in (("REV4Q", ("PRIMARY",), ("test",)), (prim, TREATMENTS, ("fit", "test"))) for t in ts for phase in phases if not res["outcomes"][o][t][phase]["enough"]]
    if short:
        return "UNVALIDATED", short
    reasons = [f"{phase.upper()}_SIGN:{prim}:{t}" for t in TREATMENTS for phase in ("fit", "test") if not _signed(res["outcomes"][prim][t][phase], expect)]
    q = res["outcomes"][prim]["q"]
    if q is None or q > proto["fdr"]["q"]:
        reasons.append(f"FDR_Q:{prim}")
    if not _signed(res["outcomes"]["REV4Q"]["PRIMARY"]["test"], expect):
        reasons.append("REV4Q_SIGN")
    c = res["outcomes"][conf]["PRIMARY"]["test"]
    if c["enough"] and not _signed(c, expect):
        reasons.append(f"CONFIRM_SIGN:{conf}")
    wp = res.get("without_proxy")
    if not reasons and wp and wp["rows_removed"]:   # the verdict must not rest on proxy-admitted rows: same signs and q on the sample without them
        if not wp["enough"]:
            return "UNVALIDATED", [f"WITHOUT_PROXY_N_TOO_SMALL:{prim}"]
        if not wp["signs_ok"]:
            reasons.append(f"WITHOUT_PROXY_SIGN:{prim}")
        if wp["q"] is None or wp["q"] > proto["fdr"]["q"]:
            reasons.append(f"WITHOUT_PROXY_FDR_Q:{prim}:{wp['q']}")
    return ("DROPPED", reasons) if reasons else ("KEPT", [])


# ---------------------------------------------------------------------------------------------------------------- receipt
def eligibility_admission(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """How many rows each eligibility path admitted, survivors and failures counted apart (survivor = no terminal class; failure = FAIL; other = merger class / unclassified ending): price (price >= 1 and
    60-day median dollar volume >= 0.5M), last_bar (the series ended before the as-of day: its last liquid state), proxy (no price: listing evidence + public float), and the rows not admitted."""
    out: dict[str, dict[str, int]] = {g: {"price": 0, "last_bar": 0, "proxy": 0, "not_eligible": 0} for g in ("survivors", "failures", "other_terminal")}
    for r in rows:
        group = "survivors" if not r.get("tc") else ("failures" if r["tc"] == "FAIL" else "other_terminal")
        out[group][r.get("ep") or "not_eligible"] += 1
    return out


def risk_flags(back: dict[str, Any], cfg: dict[str, Any]) -> dict[str, str]:
    """DROPPED rules are shown as risk flags, never scored: the state that raises the flag (FAIL for an expect-higher rule, PASS for an expect-lower one)."""
    return {rid: ("FAIL" if b["expect"] == "higher" else "PASS") for rid, b in back["rules"].items() if b["verdict"] == "DROPPED"}


def build_receipt(rows: list[dict[str, Any]], cfg: dict[str, Any], meta: dict[str, Any], run_on: str, config_sha: str, last_price: str, survivor_floor: str | None = None) -> dict[str, Any]:
    back = run_backtest(rows, cfg, last_price, settle_complete=bool(meta.get("settle", {}).get("complete", False)),
                        unplaced_endings=int(meta.get("build_counts", {}).get("terminal_candidates_unplaced", 0)), run_on=run_on, survivor_floor=survivor_floor,
                        research_complete=(not meta["research_universe"] or bool(meta["research_universe"].get("complete"))) if "research_universe" in meta else False,   # key absent = unknown = incomplete; None = no research stage (collector run)
                        pit_coverage=float(meta.get("pit_coverage") or 0.0))
    every = {**back["rules"], **back["extra_lines"]}
    ids = lambda name: sorted(rid for rid, v in every.items() if v["verdict"] == name)  # noqa: E731
    return {
        "schema": "serenity-r5-receipt-v1", "ruleset_version": cfg["ruleset_version"], "config_sha256": config_sha, "run_on": run_on, "last_price_date": last_price, "survivor_floor_bucket": survivor_floor, "rows": len(rows), "rows_sha256": rows5.rows_sha256(rows),
        "builder": "scripts/serenity_rows_r5.py + scripts/serenity_backtest_r5.py (offline; reads the compact PIT store, the universe_prices state and the cached bars)",
        "inputs": meta,
        "survivorship": {"rows_backtest_only": sum(r["bt"] for r in rows), "rows_terminal_fail": sum(r.get("tc") == "FAIL" for r in rows), "rows_terminal_excluded_class": sum(r.get("tc") == "EXCL" for r in rows),
                         "rows_eligible": sum(r["elig"] for r in rows),
                         "statement": "membership is point in time (filing date + 1 business day, exchange-listed backtest members end at their delisting day); failure/delisting = -100 % in PRIMARY, merger excluded; SENSITIVITY excludes every terminal name"},
        "protocol": {k: cfg["protocol"][k] for k in ("windows", "treatments", "inference", "fdr", "keep_rule", "weights", "min_pass_names_per_period", "min_test_quarters", "failure_coverage_floor")},
        "counts": back["counts"], "family_size": back["family_size"], "terminal_coverage": back["terminal_coverage"], "eligibility_admission": eligibility_admission(rows), "verdicts": {rid: v["verdict"] for rid, v in every.items()},
        "kept": ids("KEPT"), "dropped": ids("DROPPED"), "unvalidated": ids("UNVALIDATED"), "undefined": ids("UNDEFINED"), "risk_flags": risk_flags(back, cfg),
        "capture_h6_recalibration": {**back["capture"], "h6_definition": cfg["extra_lines"][H6]["note"], "vs_r4": cfg["changes_vs_r4"][6]},
        "backtest": {"rules": back["rules"], "extra_lines": back["extra_lines"]},
        "changes_vs_r4": cfg["changes_vs_r4"],
        "limits": ["The price history is 3 years of daily bars: the 6M outcome has about 10 as-of quarters, the 12M outcome about 9, and a rule that needs 2 years of prices (R07) has too few; those are UNVALIDATED with the reason named, never kept by default.",
                   "The quarter bucket mixes the as-of days of one quarter; the equal-weight benchmark is the mean of the eligible rows of the bucket, not a per-day index.",
                   "The p-value is a Student-t tail over quarterly spreads with the error = max(Newey-West, iid): the verdict also needs 8 test quarters (6 for the revenue and 12M outcomes), the expected sign in the fit and test periods under both treatments and on the revenue outcome; a series with no variation is not testable.",
                   "SIC 3674 defines a semiconductor name for R08; R10 and H6 need the filing-events file (424B5 / S-3 / NT dates) and are UNVALIDATED without it.",
                   "A take-private without a proxy form reads as a delisting (-100 %) in PRIMARY (universe_prices.terminal_reason shortcut).",
                   "Eligibility without a price (the proxy: listing evidence + public float, stopped by an 8-K 3.01 / 1.03, float at most 15 months old) is a stand-in: its evidence differs in kind between failures (a Form 25 / 3.01 that appeared later) and survivors (today's ticker file), a going-concern warning is not seen, and the share it admits is unmeasured offline; a KEPT must hold without the proxy-admitted rows (without_proxy), and eligibility_admission / terminal_coverage must be read first."],
    }


def write_json(path: Path, doc: Any) -> None:
    path.write_text(json.dumps(doc, indent=1, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8", newline="\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, required=True, help="runtime root (the universe_prices cache is read from it)")
    parser.add_argument("--pit-dir", type=Path, required=True, help="the compact PIT store (sec_pit)")
    parser.add_argument("--run-on", required=True, help="YYYY-MM-DD, written into the receipt (and the as-of limit of the rows)")
    parser.add_argument("--sic-json", type=Path, default=None, help="{cik: sic} (default: the sec_universe cache records)")
    parser.add_argument("--events-json", type=Path, default=None, help="{cik: {offerings: [iso], late: [iso]}}: without it R10 and H6 are UNVALIDATED")
    parser.add_argument("--rows-out", type=Path, default=None, help="write the rows here (gzip JSON)")
    parser.add_argument("--receipt", type=Path, default=RECEIPT)
    args = parser.parse_args(argv)
    import pit_store
    import sec_full_index
    import universe_prices as up
    import v345_collect as offslot
    run_on = date.fromisoformat(args.run_on)
    now = datetime.now(timezone.utc)   # only for the cache envelope check (ignore_age): the rows and the receipt depend on --run-on, never on the clock
    cfg = rows5.load_config()
    doc = offslot.load_fresh_cache(args.root, "universe_prices", now, ignore_age=True)
    if not doc or not isinstance(doc.get("payload"), dict) or not doc["payload"].get("universe"):
        print(json.dumps({"status": "NO_UNIVERSE_STATE"}))
        return 1
    payload = doc["payload"]
    bars_dir = offslot.cache_path(args.root, "universe_prices").parent / "bars"
    if args.sic_json:
        sic = {int(k): v for k, v in json.loads(args.sic_json.read_text(encoding="utf-8")).items()}
    else:
        sec = offslot.load_fresh_cache(args.root, "sec_universe", now, ignore_age=True)
        sic = {int(k): r.get("s") for k, r in (((sec or {}).get("payload") or {}).get("records") or {}).items()}
    events = json.loads(args.events_json.read_text(encoding="utf-8")) if args.events_json else None
    research_dir = up.research_bars_dir(args.root)   # the long history of `universe_prices.py --research-years N`, when it was run: it replaces the 3-year collector bars line by line
    use_research = research_dir.is_dir()
    cache: dict[str, rows5.Series | None] = {}
    source: dict[str, str] = {}

    def get_series(ticker: str) -> rows5.Series | None:
        if ticker not in cache:
            bars = []
            for label, d in (("research", research_dir if use_research else None), ("collector", bars_dir)):
                if d is None:
                    continue
                try:
                    bars = up.load_bars(d, ticker)
                except ValueError:
                    bars = []
                if bars:
                    source[ticker] = label
                    break
            cache[ticker] = rows5.Series(bars) if bars else None
        return cache[ticker]

    members, names, terms = list(payload["universe"]["members"]), dict(payload.get("names", {})), dict(payload.get("terms", {}))
    rdir = up.research_dir(args.root)
    research_universe = None
    if use_research:   # the research survivor list (full-index of --research-years x 4 quarters): more backtest members with their lookups, PIT records and price lines
        try:
            research_universe = json.loads((rdir / "universe.json").read_text(encoding="utf-8"))
            members += research_universe["members"]
            terms.update({k: {"term": e["term"], "xd": e.get("xd"), "x301d": e.get("x301d"), "x103d": e.get("x103d"), "tu": e.get("tu")} for k, e in research_universe["look"].items() if e.get("term")})
        except (OSError, ValueError, KeyError):
            research_universe = None
        try:   # the research price state: last bar of the research-only lines (an ended series without a reason is a terminal candidate)
            names.update({t: s for t, s in json.loads((rdir / "state.json").read_text(encoding="utf-8")).get("names", {}).items() if t not in names and s.get("last")})
        except (OSError, ValueError):
            pass
    # the failed names of a window are only all in the sample from the first bucket the full-index covers (a periodic filer is in it from its oldest quarter on, one filing cadence later = survivor_lag_days)
    covered = date.fromisoformat(research_universe["coverage_start"]) if research_universe else sec_full_index.coverage_start(offslot.cache_path(args.root, "universe_prices").parent / "fullindex", run_on)
    survivor_floor = rows5.quarter_end(covered + timedelta(days=cfg["protocol"]["survivor_lag_days"])).isoformat() if covered else "9999-12-31"
    member_floor = None
    if research_universe and research_universe.get("floor_filed"):   # the research members were only taken from this filing day on (R27 P3-C): a failure that last filed earlier is absent from the buckets before it
        member_floor = rows5.quarter_end(date.fromisoformat(research_universe["floor_filed"]) + timedelta(days=cfg["protocol"]["survivor_lag_days"])).isoformat()
        survivor_floor = max(survivor_floor, member_floor)
    if research_universe:   # research bars + research survivors: the longer fit windows are allowed (they start at the first bucket the compact facts give features for)
        cfg["protocol"]["windows"] = cfg["protocol"]["windows_research"]

    def read_record(cik: int) -> dict[str, Any] | None:
        return pit_store.read(args.pit_dir, cik) or (pit_store.read(rdir / "sec_pit", cik) if research_universe else None)

    rows, counts = rows5.build_rows(members, read_record, {"cfg": cfg, "today": run_on, "get_series": get_series, "names": names, "terms": terms, "sic": sic, "events": events})
    if args.rows_out:
        with args.rows_out.open("wb") as out, gzip.GzipFile(fileobj=out, mode="wb", mtime=0) as gz:
            gz.write(json.dumps(rows, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    meta = {"members": len(members), "universe_asof": payload["universe"]["asof"], "universe_receipt": payload["universe"]["receipt"], "build_counts": counts, "events_file": bool(events), "pit_coverage": round(1 - counts.get("no_record", 0) / counts["members"], 6) if counts.get("members") else 0.0,
            "benchmarks_present": {t: get_series(t) is not None for t in ("QQQ", "SOXX")}, "bars_source": {"research_dir_present": use_research, **{k: sum(v == k for v in source.values()) for k in ("research", "collector")}},
            "survivor_coverage": {"source": "research" if research_universe else "collector", "index_coverage_start": covered.isoformat() if covered else None, "lag_days": cfg["protocol"]["survivor_lag_days"], "floor_bucket": survivor_floor,
                                  "member_filter_floor_filed": research_universe.get("floor_filed") if research_universe else None, "member_filter_floor_bucket": member_floor,
                                  "windows_used": "research" if research_universe else "collector", "research_members_added": len(research_universe["members"]) if research_universe else 0},
            "research_universe": None if not research_universe else {**research_universe.get("progress", {"complete": False}), "members_with_listing_evidence": sum(bool(m.get("xd")) for m in research_universe["members"])},
            "settle": {**{k: payload.get("settle", {}).get(k) for k in ("members", "buckets", "with_2y_or_reason_pct")}, "complete": bool(payload.get("settle", {}).get("complete"))}}   # a missing flag = incomplete
    research_ends = [s.days[-1] for t, s in cache.items() if s is not None and source.get(t) == "research"]
    last_price = max(research_ends or [s.days[-1] for s in cache.values() if s is not None], default=0)   # with research bars: their snapshot date, not a later collector bar   # the last price date of the run: no horizon beyond it is read
    if not last_price:
        print(json.dumps({"status": "NO_PRICES"}))
        return 1
    receipt = build_receipt(rows, cfg, meta, args.run_on, rows5.config_sha256(), rows5.up.int_day(last_price).isoformat(), survivor_floor)
    write_json(args.receipt, receipt)
    print(json.dumps({"status": "OK", "rows": len(rows), "counts": receipt["counts"], "kept": receipt["kept"], "dropped": receipt["dropped"], "unvalidated": receipt["unvalidated"]}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
