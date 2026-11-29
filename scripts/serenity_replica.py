#!/usr/bin/env python3
"""v3.5.2 T7 K2-K6: 「Serenity 邏輯重建（公開資料）」: a transparent model of which names she opens a thesis on, from public data only, measured out of time.

Sample = (company, day): the latest PIT row of the r5 validation (serenity_rows_r5, first-filed values, filed before the day) of every eligible company, with price momentum read from the bars
up to that day. Positives = her NEW_THESIS names (serenity_replica_labels) on the day before the post; negatives = a seeded sample of the eligible universe of the same days, minus names she had
picked by then in the TRAINING set (a future pick is never used to build the past). Model = L1 logistic regression (stdlib, standardised, winsorised, class-balanced), walk-forward by calendar month:
fold M trains on theses dated before M and is scored on M among the names she had not picked yet. Ranks are shown with tie handling (a tie spreads its probability over its slots), so a baseline that scores most names the same is not
flattered or punished by list order. Baselines (a missing input is neutral for all of them): random (all tied), 6M momentum (no bars = the day median), the r4 KEPT rule count, the r5 KEPT rule count (when a receipt is given).
Error guard: forward 6M / 12M excess return over QQQ of her past theses, the feature pattern of the losers, and the r5 validity flag (KEPT rules agree / disagree). The replica never ranks alone:
its output is advisory (tie-break and context) and carries the flag. No ticker or CIK identity enters a feature (tests: relabel invariance, lookahead and label-leak traps).

Not a Serenity score or formula: a reconstruction of public behaviour, label 「Serenity 邏輯重建（公開資料）」 (config/v213-serenity-public-logic-policy.json non-claims stand).
shortcut: features omitted for lack of cached inputs: capex and expansion XBRL tags (the PIT store keeps them, the r5 rows do not), supply-constraint wording counts in filings, 13F changes, news heat (T2);
upgrade by adding them to the rows builder. The rows builder drops the newest filings (no outcome yet), so the candidate set of her latest months is thin (coverage is reported).
Real run (master): python scripts/serenity_replica.py --events events.json --rows rows.json.gz --bars-dir <research bars> <collector bars> --sic-json sic.json --run-on YYYY-MM-DD --out receipt.json [--r5-receipt R5.json]
"""
from __future__ import annotations

import argparse
import bisect
import gzip
import hashlib
import json
import math
import statistics
import sys
from datetime import date, timedelta
from operator import mul
from pathlib import Path
from typing import Any, Callable

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))
import serenity_backtest_r5 as bt5  # noqa: E402
import serenity_rows_r5 as rows5  # noqa: E402
import serenity_rules_r4 as r4  # noqa: E402
import serenity_score_r5 as sc5  # noqa: E402

ROOT = SCRIPT_DIR.parent
R4_RECEIPT = ROOT / "config" / "serenity-r4-receipt-v1.json"
LAYER_MAP = ROOT / "config" / "universe-layer-map-v1.json"
LABEL = "Serenity 邏輯重建（公開資料）"
SCHEMA = "serenity-replica-v1"
FEATURES = ("revenue_yoy", "revenue_acceleration", "gross_margin_change", "rpo_yoy", "shares_yoy", "capture_score", "offerings_12m", "late_notices_12m",
            "log_dv60", "ai_layer_sic", "mom_6m", "mom_12m", "rel_qqq_6m")
PLAIN = {"revenue_yoy": "營收年增", "revenue_acceleration": "營收加速度", "gross_margin_change": "毛利率變化", "rpo_yoy": "未履約訂單年增", "shares_yoy": "股數稀釋",
         "capture_score": "價值鏈捕獲分數", "offerings_12m": "近12月增資申報", "late_notices_12m": "近12月遲交公告", "log_dv60": "成交額規模", "ai_layer_sic": "AI 供應鏈產業碼",
         "mom_6m": "6個月動能", "mom_12m": "12個月動能", "rel_qqq_6m": "6個月相對QQQ"}
OMITTED = {"capex_expansion_xbrl": "rows of the r5 validation do not carry the capex tags (PIT store has them)", "supply_wording_counts": "no cached 10-K / 10-Q / 8-K text",
           "13f_changes": "marker only: no PIT panel history in the rows", "news_heat": "T2 radar not built yet (optional)"}
MAX_ROW_AGE = 200      # a filing row older than this (days) no longer describes the company
NEG_PER_DATE = 25
LAMBDA = 0.02
ITERS = 250
MIN_TRAIN = 20         # covered positives (with a candidate row) needed before a monthly fold is trained
MIN_PICKS = 25         # covered test picks needed to accept (also on the subset with bars)
MARGIN_Z = 1.645       # one-sided 95 % bound: the paired recall@50 gain over r4 and momentum minus MARGIN_Z standard errors must be > 0
TOPK = (20, 50)
LAGS = (30, 90)        # lead time: the replica rank this many days before the post (and before her first watchlist map of the name)
SEED = 352
GAP_DAYS = rows5.GAP_DAYS


# ---------------------------------------------------------------------------------------------------------------- universe at a day
class Universe:
    """Eligible companies as known on `day`: per CIK the newest row with asof <= day (and at most MAX_ROW_AGE old), prices read up to `day` only."""

    def __init__(self, rows: list[dict[str, Any]], series_of: Callable[[str], Any], sic: dict[int, str | None] | None = None, layer_sic: frozenset[str] = frozenset()):
        by: dict[int, list[dict[str, Any]]] = {}
        for r in sorted(rows, key=lambda r: (r["cik"], r["asof"])):
            by.setdefault(r["cik"], []).append(r)
        self.by_cik = {c: ([date.fromisoformat(r["asof"]).toordinal() for r in rs], rs) for c, rs in by.items()}
        self.series_of, self.sic, self.layer_sic, self._cache = series_of, sic or {}, layer_sic, {}

    def terminal(self, cik: int, day: date) -> tuple[str | None, str | None]:
        """(tc, td) of the newest row of `cik` filed on or before `day`, whatever its age or eligibility (a delisted name has no fresh row at the end)."""
        ords, rs = self.by_cik.get(cik, ([], []))
        i = bisect.bisect_right(ords, day.toordinal()) - 1
        return (rs[i].get("tc"), rs[i].get("td")) if i >= 0 else (None, None)

    def candidates(self, day: date) -> list[dict[str, Any]]:
        if day not in self._cache:
            qqq, soxx = self.series_of("QQQ"), self.series_of("SOXX")
            q6 = qqq.ret(day, 182) if qqq else None
            s6 = soxx.ret(day, 182) if soxx else None
            out = []
            for cik in sorted(self.by_cik):
                ords, rs = self.by_cik[cik]
                i = bisect.bisect_right(ords, day.toordinal()) - 1
                if i < 0 or day.toordinal() - ords[i] > MAX_ROW_AGE or not rs[i]["elig"]:
                    continue
                r = rs[i]
                s = self.series_of(r["tk"]) if r.get("tk") else None
                m6, m12 = (s.ret(day, 182), s.ret(day, 365)) if s else (None, None)
                rel = None if m6 is None or q6 is None else m6 - q6
                rf = dict(r["f"])   # shortcut: max_drawdown_12m stays the value of the filing day (R09 is UNVALIDATED), the other price inputs are read at `day`
                rf.update(rel_qqq_6m=rel, cagr_2y=s.ret(day, 730) if s else None, rel_soxx_6m=None if not r.get("semi") or m6 is None or s6 is None else m6 - s6)
                dv = r.get("dv60")
                sic = self.sic.get(cik)
                x = {k: r["f"].get(k) for k in FEATURES[:8]} | {"log_dv60": math.log10(dv) if dv and dv > 0 else None,
                                                                 "ai_layer_sic": None if sic is None else float(str(sic) in self.layer_sic),
                                                                 "mom_6m": m6, "mom_12m": m12, "rel_qqq_6m": rel}
                out.append({"cik": cik, "x": x, "rf": rf, "semi": bool(r.get("semi")), "tc": r.get("tc"), "td": r.get("td")})
            self._cache[day] = out
        return self._cache[day]


# ---------------------------------------------------------------------------------------------------------------- L1 logistic regression
def _sigmoid(t: float) -> float:
    return 1 / (1 + math.exp(-t)) if t >= 0 else math.exp(t) / (1 + math.exp(t))


def _prep(xs: list[dict[str, Any]]) -> dict[str, list[float]]:
    """Winsorise at the 1st / 99th percentile of the training values, then mean and std of the clipped values (a missing value is the mean: z = 0)."""
    lo, hi, mean, std = [], [], [], []
    for k in FEATURES:
        v = sorted(x[k] for x in xs if x[k] is not None)
        if not v:
            lo.append(0.0), hi.append(0.0), mean.append(0.0), std.append(1.0)
            continue
        a, b = v[int(0.01 * (len(v) - 1))], v[int(math.ceil(0.99 * (len(v) - 1)))]
        c = [min(b, max(a, t)) for t in v]
        mu = statistics.fmean(c)
        sd = statistics.pstdev(c) or 1.0
        lo.append(a), hi.append(b), mean.append(mu), std.append(sd)
    return {"lo": lo, "hi": hi, "mean": mean, "std": std}


def zvec(model: dict[str, Any], x: dict[str, Any]) -> list[float]:
    return [0.0 if x[k] is None else (min(model["hi"][j], max(model["lo"][j], x[k])) - model["mean"][j]) / model["std"][j] for j, k in enumerate(FEATURES)]


def fit(samples: list[tuple[dict[str, Any], int]], lam: float = LAMBDA, iters: int = ITERS) -> dict[str, Any]:
    """FISTA on the class-balanced mean log-loss + lam * |coef|_1 (the intercept is not penalised). Deterministic."""
    n1 = sum(y for _, y in samples)
    n0 = len(samples) - n1
    if n1 == 0 or n0 == 0:
        raise ValueError("REPLICA_FIT_NEEDS_BOTH_CLASSES")
    model = _prep([x for x, _ in samples]) | {"features": list(FEATURES), "lambda": lam, "n_pos": n1, "n_neg": n0}
    Z = [zvec(model, x) for x, _ in samples]
    Y = [y for _, y in samples]
    W = [0.5 / n1 if y else 0.5 / n0 for y in Y]
    d = len(FEATURES)
    step = 1 / (0.25 * sum(w * (1 + sum(v * v for v in z)) for w, z in zip(W, Z)))   # trace bound of the Hessian
    beta, b = [0.0] * d, 0.0
    ybeta, yb, t = beta[:], b, 1.0
    for _ in range(iters):
        g, gb = [0.0] * d, 0.0
        for z, y, w in zip(Z, Y, W):
            r = w * (_sigmoid(yb + sum(map(mul, ybeta, z))) - y)
            gb += r
            g = [gj + r * v for gj, v in zip(g, z)]
        nb = yb - step * gb
        nbeta = []
        for bj, gj in zip(ybeta, g):
            u = bj - step * gj
            nbeta.append(math.copysign(max(0.0, abs(u) - step * lam), u))
        t2 = (1 + math.sqrt(1 + 4 * t * t)) / 2
        ybeta = [nj + (t - 1) / t2 * (nj - oj) for nj, oj in zip(nbeta, beta)]
        yb = nb + (t - 1) / t2 * (nb - b)
        beta, b, t = nbeta, nb, t2
    return model | {"coef": beta, "intercept": b}


def logit(model: dict[str, Any], x: dict[str, Any]) -> float:
    return model["intercept"] + sum(map(mul, model["coef"], zvec(model, x)))


def drivers(model: dict[str, Any], x: dict[str, Any], n: int = 3) -> list[str]:
    """The largest feature contributions to the score in plain words (feature unavailable = no contribution)."""
    z = zvec(model, x)
    parts = sorted(((c * v, k, v) for c, v, k in zip(model["coef"], z, FEATURES) if c and v), key=lambda p: (-abs(p[0]), p[1]))
    return [f"{PLAIN[k]}{'偏高' if v > 0 else '偏低'}（{c:+.2f}）" for c, k, v in parts[:n]]


# ---------------------------------------------------------------------------------------------------------------- baselines and the r5 flag
def r4_counter(r4_receipt: dict[str, Any] | None = None) -> Callable[[dict[str, Any]], float]:
    """Number of PASSing r4 KEPT fundamental rules (config/serenity-r4-receipt-v1.json x config/serenity-rules-r4-v1.json); a missing input is not a pass."""
    receipt = r4_receipt or json.loads(R4_RECEIPT.read_text(encoding="utf-8"))
    rules = [r for r in r4.load_config()["rules"] if r["status"] == "COMPUTABLE_SEC" and receipt["verdicts"].get(r["id"]) == "KEPT"]
    return lambda f: float(sum(f.get(r["input"]) is not None and r4.OPS[r["op"]](f[r["input"]], r["threshold"]) for r in rules))


def r5_scorer(receipt: dict[str, Any] | None, cfg: dict[str, Any]):
    """(count of KEPT r5 hits, validity flag) of a candidate; the capture cut comes from the candidates of the day. None without a receipt."""
    if not receipt:
        return None
    kept = sc5.kept_rule_ids(receipt, cfg)
    gate_h6 = receipt["verdicts"].get(bt5.H6) == "KEPT"

    def run(c: dict[str, Any], cut: float | None) -> tuple[int, str]:
        states = bt5.row_states({"f": c["rf"], "semi": c["semi"]}, cfg, cut)
        hits = sum(states[r] == "PASS" for r in kept)
        killed = gate_h6 and states[bt5.H6] == "FAIL"
        return hits, "DISAGREE" if killed or not kept or hits * 2 < len(kept) else "AGREE"
    return run


def _cut(cands: list[dict[str, Any]], cfg: dict[str, Any]) -> float | None:
    return bt5.capture_cuts([{"q": "now", "f": c["rf"]} for c in cands], cfg).get("now")


# ---------------------------------------------------------------------------------------------------------------- samples, folds, ranks
def _day(e: dict[str, Any]) -> date:
    return date.fromisoformat(e["date"])


def month_start(d: date) -> date:
    return d.replace(day=1)


def next_month(d: date) -> date:
    return month_start(month_start(d) + timedelta(days=32))


def fresh(cands: list[dict[str, Any]], theses: list[dict[str, Any]], day: date) -> list[dict[str, Any]]:
    """Candidates of `day` minus every name she had already opened a thesis on by then (public by that day; such a name can never be a NEW_THESIS again)."""
    gone = {e["cik"] for e in theses if _day(e) <= day}
    return [c for c in cands if c["cik"] not in gone]


def samples_from(uni: Universe, theses: list[dict[str, Any]], seed: int = SEED, neg_per_date: int = NEG_PER_DATE) -> tuple[list[tuple[dict[str, Any], int]], int]:
    """Training samples of `theses` (each thesis the day before its post) and the number of theses without a candidate row (not usable). Negatives skip every name in `theses`."""
    picked = {e["cik"] for e in theses}
    out, missing = [], 0
    for d in sorted({_day(e) for e in theses}):
        cands = uni.candidates(d - timedelta(days=1))
        today = {e["cik"] for e in theses if _day(e) == d}
        by = {c["cik"]: c for c in cands}
        pos = [by[c] for c in today if c in by]
        missing += len(today) - len(pos)
        # a seeded pseudo-random sample keyed on the feature values: no CIK or ticker decides which names are drawn or in which order (relabelling changes nothing)
        key = lambda c: hashlib.sha1(f"{seed}:{d.toordinal()}:{list(c['x'].values())}".encode()).digest()  # noqa: E731
        neg = sorted((c for c in cands if c["cik"] not in picked), key=key)[:neg_per_date]
        out += [(c["x"], 1) for c in sorted(pos, key=key)] + [(c["x"], 0) for c in neg]
    return out, missing


def rank_info(values: dict[int, float], cik: int) -> tuple[int, int, int]:
    """(names scored strictly higher, names tied with it including itself, all names)."""
    v = values[cik]
    return sum(x > v for x in values.values()), sum(x == v for x in values.values()), len(values)


def exp_hit(above: int, tied: int, k: int) -> float:
    """Probability that a name is inside the top k when ties are broken at random."""
    return min(1.0, max(0.0, (k - above) / tied))


def method_scores(cands: list[dict[str, Any]], model: dict[str, Any], r4c, r5s, cfg: dict[str, Any]) -> dict[str, dict[int, float]]:
    cut = _cut(cands, cfg) if r5s else None
    have = [c["x"]["mom_6m"] for c in cands if c["x"]["mom_6m"] is not None]
    fill = statistics.median(have) if have else 0.0   # a name without bars is neutral for momentum (as z = 0 for the replica), not last
    out = {"replica": {c["cik"]: logit(model, c["x"]) for c in cands}, "momentum": {c["cik"]: fill if c["x"]["mom_6m"] is None else c["x"]["mom_6m"] for c in cands},
           "r4": {c["cik"]: r4c(c["rf"]) for c in cands}, "random": {c["cik"]: 0.0 for c in cands}}
    if r5s:
        out["r5"] = {c["cik"]: float(r5s(c, cut)[0]) for c in cands}
    return out


def _early(uni: Universe, theses: list[dict[str, Any]], day: date, cik: int, models: list[tuple[date, dict[str, Any]]], r4c, r5s, cfg: dict[str, Any]) -> dict[str, tuple[int, int, int]] | None:
    """Ranks of `cik` on an earlier `day`, scored by the newest fold model that was trained by then (never one that saw later theses); None if there is no such model or the name was no candidate."""
    model = next((m for s0, m in reversed(models) if s0 <= day), None)
    cands = fresh(uni.candidates(day), theses, day)
    if model is None or not any(c["cik"] == cik for c in cands):
        return None
    return {m: rank_info(v, cik) for m, v in method_scores(cands, model, r4c, r5s, cfg).items()}


def walk_forward(uni: Universe, events: list[dict[str, Any]], r4c, r5s, cfg: dict[str, Any], *, lam: float = LAMBDA, iters: int = ITERS,
                 neg_per_date: int = NEG_PER_DATE, seed: int = SEED) -> dict[str, Any]:
    """Monthly expanding folds: fold M trains on theses dated before M (needs MIN_TRAIN covered positives) and is scored on the theses of M, on the day before each post, among the eligible names
    that were not already her picks. Returns {"folds", "picks" (rank records), "skipped"}."""
    theses = sorted((e for e in events if e["type"] == "NEW_THESIS" and e.get("cik") is not None), key=lambda e: (e["date"], e["cik"]))
    folds, picks, skipped, models = [], [], [], []
    for s in sorted({month_start(_day(e)) for e in theses}):
        train, test = [e for e in theses if _day(e) < s], [e for e in theses if s <= _day(e) < next_month(s)]
        samples, missing = samples_from(uni, train, seed, neg_per_date)
        n_pos = sum(y for _, y in samples)
        if n_pos < MIN_TRAIN:
            skipped.append({"fold": s.isoformat(), "reason": "TRAIN_POSITIVES_BELOW_MIN", "train_positives": n_pos, "test_theses": len(test)})
            continue
        model = fit(samples, lam, iters)
        models.append((s, model))
        fold_picks = []
        for d in sorted({_day(e) for e in test}):
            day = d - timedelta(days=1)
            cands = fresh(uni.candidates(day), theses, day)
            sc = method_scores(cands, model, r4c, r5s, cfg) if cands else None
            for e in (e for e in test if _day(e) == d):
                rec = {"fold": s.isoformat(), "cik": e["cik"], "date": e["date"], "n": len(cands), "ranks": None, "bars": False, "lead": {}, "lead_map": {}}
                if sc and e["cik"] in sc["replica"]:
                    rec["ranks"] = {m: rank_info(v, e["cik"]) for m, v in sc.items()}
                    rec["bars"] = next(c for c in cands if c["cik"] == e["cik"])["x"]["mom_6m"] is not None
                anchors = {"lead": day}
                if e.get("first_map_date") and e["first_map_date"] < e["date"]:
                    anchors["lead_map"] = date.fromisoformat(e["first_map_date"]) - timedelta(days=1)
                for key, anchor in anchors.items():
                    for lag in LAGS:
                        r = _early(uni, theses, anchor - timedelta(days=lag), e["cik"], models, r4c, r5s, cfg)
                        if r is not None:
                            rec[key][lag] = r
                fold_picks.append(rec)
        picks += fold_picks
        folds.append({"fold": s.isoformat(), "model": model, "train_samples": len(samples), "train_theses_without_row": missing, "test_theses": len(test),
                      "test_covered": sum(p["ranks"] is not None for p in fold_picks)})
    return {"folds": folds, "picks": picks, "skipped": skipped}


# ---------------------------------------------------------------------------------------------------------------- fidelity metrics
def _rd(v: float | None, n: int = 4) -> float | None:
    return None if v is None else round(v, n)


def paired_gain(diff: list[float], groups: list[str]) -> dict[str, Any]:
    """Mean of the paired per-pick differences with its cluster-robust standard error (CR1: sqrt(G / (G - 1) * sum of squared cluster residual sums) / n, one cluster per test month: the picks of a
    month share candidates, model and market, and the expanding folds share training). The iid error is shown beside it, never used for the gate. None with fewer than two clusters."""
    n, g = len(diff), sorted(set(groups))
    mu = statistics.fmean(diff)
    sums = {k: sum(d - mu for d, k2 in zip(diff, groups) if k2 == k) for k in g}
    se = math.sqrt(len(g) / (len(g) - 1) * sum(v * v for v in sums.values())) / n if len(g) > 1 else None
    iid = statistics.stdev(diff) / math.sqrt(n) if n > 1 else None
    return {"mean": _rd(mu), "se": _rd(se), "se_iid": _rd(iid), "clusters": len(g), "n": n}


def metrics(picks: list[dict[str, Any]], methods: list[str], only_bars: bool = False) -> dict[str, Any]:
    """Pooled out-of-time metrics per method over the picks that had a candidate row on their day: recall@K, precision@20 (mean over days), median mid-rank and percentile, lead-time hit
    rate (top 50 at 30 / 90 days before the post, and before her first watchlist map of the name, over picks that were candidates then), and the paired recall@50 difference of the replica to each
    other method (mean and cluster-robust CR1 standard error by test month, see paired_gain). `only_bars`: just the picks whose price series was available (the information every method had in full)."""
    picks = [p for p in picks if p["bars"] or not only_bars]
    cov = [p for p in picks if p["ranks"] is not None]
    out: dict[str, Any] = {"picks": len(picks), "covered": len(cov), "coverage": _rd(len(cov) / len(picks)) if picks else None, "mean_candidates": _rd(statistics.fmean(p["n"] for p in cov), 1) if cov else None, "methods": {}}
    for m in methods:
        row: dict[str, Any] = {}
        for k in TOPK:
            row[f"recall@{k}"] = _rd(statistics.fmean(exp_hit(*p["ranks"][m][:2], k) for p in cov)) if cov else None
        days: dict[str, float] = {}
        for p in cov:
            days[p["date"]] = days.get(p["date"], 0.0) + exp_hit(*p["ranks"][m][:2], 20) / 20
        row["precision@20"] = _rd(statistics.fmean(days.values())) if days else None
        mid = [p["ranks"][m][0] + (p["ranks"][m][1] + 1) / 2 for p in cov]
        row["median_rank"] = _rd(statistics.median(mid), 1) if mid else None
        row["median_percentile"] = _rd(statistics.median(r / p["n"] for r, p in zip(mid, cov))) if cov else None
        for lag in LAGS:
            for key, name in (("lead", "lead_top50"), ("lead_map", "lead_map_top50")):
                hits = [exp_hit(*p[key][lag][m][:2], 50) for p in picks if lag in p[key]]
                row[f"{name}_{lag}d"] = _rd(statistics.fmean(hits)) if hits else None
                row[f"{key}_n_{lag}d"] = len(hits)
        out["methods"][m] = row
    if "replica" in methods and cov:
        for m in methods:
            if m == "replica":
                continue
            diff = [exp_hit(*p["ranks"]["replica"][:2], 50) - exp_hit(*p["ranks"][m][:2], 50) for p in cov]
            out["methods"][m]["replica_minus_recall@50"] = paired_gain(diff, [p["fold"] for p in cov])
    return out


def _gate(met: dict[str, Any], tag: str) -> list[str]:
    m, reasons = met["methods"], []
    if met["covered"] < MIN_PICKS:
        reasons.append(f"{tag}covered picks {met['covered']} < {MIN_PICKS}")
    if m["replica"]["recall@50"] is None:
        return reasons + [f"{tag}no covered picks"]
    for base in ("r4", "momentum"):
        d = m[base]["replica_minus_recall@50"]
        if d["se"] is None or d["mean"] - MARGIN_Z * d["se"] <= 0:
            reasons.append(f"{tag}recall@50 gain over {base} not above 0 after {MARGIN_Z} se (mean {d['mean']}, se {d['se']})")
        if not m["replica"]["median_rank"] < m[base]["median_rank"]:
            reasons.append(f"{tag}median rank not below {base}")
    return reasons


def acceptance(met: dict[str, Any], met_bars: dict[str, Any]) -> dict[str, Any]:
    """Accepted only if, out of time, on all covered test picks AND on the subset with price bars: >= MIN_PICKS picks, the paired recall@50 gain over r4 and over momentum stays above 0 after
    MARGIN_Z standard errors, and the median rank is lower than both (random is shown, not a gate). Otherwise NOT_ACCEPTED: advisory context only."""
    reasons = _gate(met, "") + _gate(met_bars, "bars subset: ")
    return {"accepted": not reasons, "status": "ACCEPTED" if not reasons else "NOT_ACCEPTED", "reasons": reasons,
            "rule": f"covered test picks >= {MIN_PICKS}; recall@50 gain over r4 and momentum minus {MARGIN_Z} se > 0; lower median rank than both; all of it on all picks and on the picks with bars"}


# ---------------------------------------------------------------------------------------------------------------- error guard
def error_guard(uni: Universe, events: list[dict[str, Any]], series_of, r5s, cfg: dict[str, Any], min_group: int = 5) -> dict[str, Any]:
    """Her NEW_THESIS names: forward 6M / 12M excess return over QQQ from the post day (None until the horizon is covered; a failed or delisted name counts -100 %, a merger is left out), the r5 flag at the day before, and the feature pattern of the losers
    (median in standardised units of the whole thesis set; a pattern needs `min_group` losers and winners with the feature). Reads outcomes only here, never in a feature."""
    qqq = series_of("QQQ")
    rows, terminal, ended = [], {}, 0
    for e in sorted((e for e in events if e["type"] == "NEW_THESIS" and e.get("cik") is not None), key=lambda e: (e["date"], e["cik"])):
        d = _day(e)
        s = series_of(e["symbol"])
        cands = uni.candidates(d - timedelta(days=1))
        c = next((c for c in cands if c["cik"] == e["cik"]), None)
        ex = {}
        for tag, days in (("6m", 182), ("12m", 365)):
            b = qqq.forward(d, days) if qqq else None
            tc, td = uni.terminal(e["cik"], d - timedelta(days=1))
            if b is None:
                ex[tag] = None
            elif tc and td and e["date"] < td <= (d + timedelta(days=days)).isoformat():
                ex[tag] = -1.0 - b if tc == "FAIL" else None   # a failed / delisted thesis is -100 % (as in serenity_backtest_r5); a merger is left out; UNK is unscored
                terminal[tc] = terminal.get(tc, 0) + (tag == "12m")
            else:
                f = s.forward(d, days) if s else None
                ex[tag] = None if f is None else f - b
                ended += tag == "12m" and s is not None and f is None   # the price series stops before QQQ's does and no terminal class is known: unscored, not a loss
        flag = r5s(c, _cut(cands, cfg))[1] if r5s and c else ("UNKNOWN" if not r5s else "NO_ROW")
        rows.append({"cik": e["cik"], "ex6": ex["6m"], "ex12": ex["12m"], "x": c["x"] if c else None, "flag": flag})
    out: dict[str, Any] = {"theses": len(rows), "terminal_inside_12m": dict(sorted(terminal.items())), "series_ended_unscored_12m": ended}
    for tag in ("ex6", "ex12"):
        v = [r[tag] for r in rows if r[tag] is not None]
        out[tag] = {"n": len(v), "mean": _rd(statistics.fmean(v)) if v else None, "median": _rd(statistics.median(v)) if v else None, "win_rate": _rd(sum(t > 0 for t in v) / len(v)) if v else None}
    out["by_r5_flag"] = {}
    for fl in ("AGREE", "DISAGREE", "UNKNOWN", "NO_ROW"):
        v = [r["ex12"] if r["ex12"] is not None else r["ex6"] for r in rows if r["flag"] == fl and (r["ex12"] is not None or r["ex6"] is not None)]
        out["by_r5_flag"][fl] = {"theses": sum(r["flag"] == fl for r in rows), "scored": len(v), "mean_excess": _rd(statistics.fmean(v)) if v else None}
    scored = [(r, r["ex12"] if r["ex12"] is not None else r["ex6"]) for r in rows if r["x"] and (r["ex12"] is not None or r["ex6"] is not None)]
    lose, win = [r for r, e in scored if e < 0], [r for r, e in scored if e >= 0]
    out["losers"], out["winners"] = len(lose), len(win)
    pats = []
    for k in FEATURES:
        lv, wv = [r["x"][k] for r in lose if r["x"][k] is not None], [r["x"][k] for r in win if r["x"][k] is not None]
        allv = [r["x"][k] for r, _ in scored if r["x"][k] is not None]
        if len(lv) >= min_group and len(wv) >= min_group and len(allv) > 1 and statistics.pstdev(allv) > 0:
            diff = (statistics.median(lv) - statistics.median(wv)) / statistics.pstdev(allv)
            pats.append((abs(diff), k, diff, len(lv), len(wv)))
    out["loser_patterns"] = [{"feature": k, "loser_minus_winner_std": _rd(dd, 3), "n_losers": nl, "n_winners": nw,
                              "text": f"虧損論點的{PLAIN[k]}比獲利論點{'高' if dd > 0 else '低'} {abs(dd):.2f} 個標準差"} for _, k, dd, nl, nw in sorted(pats, reverse=True)[:5] if abs(dd) >= 0.3]
    return out


# ---------------------------------------------------------------------------------------------------------------- output for the live use
def score_candidates(model: dict[str, Any], cands: list[dict[str, Any]], r5s=None, cfg: dict[str, Any] | None = None, known_picks: frozenset[int] | set[int] = frozenset()) -> list[dict[str, Any]]:
    """Replica score of candidates [{cik, x, rf, semi}] with the top drivers and the r5 validity flag; names in `known_picks` (her NEW_THESIS so far) are left out, as in the evaluation.
    Advisory: the list is NOT a ranking to publish alone."""
    cands = [c for c in cands if c["cik"] not in known_picks]
    cut = _cut(cands, cfg or rows5.load_config()) if r5s else None
    out = [{"cik": c["cik"], "replica_score": round(_sigmoid(logit(model, c["x"])), 6), "drivers": drivers(model, c["x"]), "r5_flag": r5s(c, cut)[1] if r5s else "UNKNOWN",
            "label": LABEL, "use": "advisory only: tie-break and context, never the sole ranking"} for c in cands]
    return sorted(out, key=lambda r: (-r["replica_score"], r["cik"]))


def percentile(v: list[float], q: float) -> float:
    return sorted(v)[min(len(v) - 1, int(q * len(v)))]


def build_receipt(uni: Universe, events: list[dict[str, Any]], series_of, cfg: dict[str, Any], run_on: str, meta: dict[str, Any], *, r5_receipt: dict[str, Any] | None = None,
                  r4_receipt: dict[str, Any] | None = None, **fit_kw: Any) -> dict[str, Any]:
    """The replica artifact (config/serenity-replica-v1.json): protocol, final model (all theses up to run_on), cut points, metrics, acceptance, error guard. Deterministic for the same inputs."""
    r4c, r5s = r4_counter(r4_receipt), r5_scorer(r5_receipt, cfg)
    wf = walk_forward(uni, events, r4c, r5s, cfg, **fit_kw)
    methods = ["replica", "random", "momentum", "r4"] + (["r5"] if r5s else [])
    met, met_bars = metrics(wf["picks"], methods), metrics(wf["picks"], methods, only_bars=True)
    acc = acceptance(met, met_bars)
    theses = [e for e in events if e["type"] == "NEW_THESIS" and e.get("cik") is not None]
    samples, missing = samples_from(uni, theses, fit_kw.get("seed", SEED), fit_kw.get("neg_per_date", NEG_PER_DATE))
    final = fit(samples, fit_kw.get("lam", LAMBDA), fit_kw.get("iters", ITERS)) if sum(y for _, y in samples) >= 2 and any(y == 0 for _, y in samples) else None
    oot = []
    for f in wf["folds"]:
        for d in sorted({p["date"] for p in wf["picks"] if p["fold"] == f["fold"]}):
            day = date.fromisoformat(d) - timedelta(days=1)
            oot += list(method_scores(fresh(uni.candidates(day), theses, day), f["model"], r4c, r5s, cfg)["replica"].values())
    cuts = {"score_p80": _rd(percentile(oot, 0.80), 6), "score_p95": _rd(percentile(oot, 0.95), 6), "note": "logit-score percentiles of the eligible universe on her out-of-time post days: high >= p95, mid >= p80"} if oot else None
    r5_receipt_sha = hashlib.sha256(json.dumps(r5_receipt, sort_keys=True).encode()).hexdigest() if r5_receipt else None
    return {
        "schema": SCHEMA, "label": LABEL, "run_on": run_on,
        "non_claims": ["not a Serenity score or formula", "reconstructed from public posts and SEC / price data only", "advisory: never the sole ranking, always shown with the r5 validity flag",
                       "labels are derived metadata of public posts (NEW_THESIS = first bullish stance inside the archive window, not her first ever mention)"],
        "inputs": {**meta, "r5_receipt_sha256": r5_receipt_sha, "r5_receipt": bool(r5_receipt), "events": len(events), "theses_usable": len(theses)},
        "features": {"used": list(FEATURES), "plain": PLAIN, "omitted": OMITTED},
        "protocol": {"folds": "monthly expanding walk-forward, train on theses dated before the month", "min_train_positives": MIN_TRAIN, "min_covered_test_picks": MIN_PICKS, "margin_se": MARGIN_Z, "lambda": fit_kw.get("lam", LAMBDA),
                     "iterations": fit_kw.get("iters", ITERS), "negatives_per_date": fit_kw.get("neg_per_date", NEG_PER_DATE), "seed": fit_kw.get("seed", SEED), "max_row_age_days": MAX_ROW_AGE,
                     "lags_days": list(LAGS), "topk": list(TOPK), "ties": "expected hit under random tie-break", "acceptance_rule": acc["rule"], "test_candidates": "eligible names minus her earlier NEW_THESIS names", "momentum_missing": "day median"},
        "training_window": {"first_thesis": min((e["date"] for e in theses), default=None), "last_thesis": max((e["date"] for e in theses), default=None), "theses_without_row": missing,
                            "samples": len(samples)},
        "model": None if final is None else {k: ([round(v, 8) + 0.0 for v in final[k]] if isinstance(final[k], list) and k != "features" else round(final[k], 8) if isinstance(final[k], float) else final[k]) for k in sorted(final)},
        "cut_points": cuts,
        "metrics": met, "metrics_bars_subset": met_bars, "acceptance": acc,
        "folds": [{k: (v if k != "model" else {"coef": [round(c, 6) + 0.0 for c in v["coef"]], "intercept": round(v["intercept"], 6) + 0.0, "n_pos": v["n_pos"], "n_neg": v["n_neg"]}) for k, v in f.items()} for f in wf["folds"]],
        "folds_skipped": wf["skipped"],
        "error_guard": error_guard(uni, events, series_of, r5s, cfg),
        "limits": ["the archive covers about 17 months: few theses per month, wide error; the model is accepted only when it beats r4 and momentum out of time by a margin, also on the picks with bars (else advisory context only)",
                   "labels come from the pinned keyword reader of public posts and include its mistakes; after a 30-day burn-in a name she held before the archive can still appear as NEW_THESIS",
                   "the candidate set of the latest months is thin: rows of newest filings have no outcome yet and are not in the r5 rows",
                   "the AI-layer feature is the SIC candidate flag of config/universe-layer-map-v1.json, not the 10-K keyword assignment",
                   "excess return is total return over QQQ from the post day, not risk adjusted; a failed or delisted thesis is -100 %, merged ones are left out, unclassified endings are unscored"],
    }


def load_rows(path: Path) -> list[dict[str, Any]]:
    with gzip.open(path, "rb") if path.suffix == ".gz" else path.open("rb") as fh:
        return json.loads(fh.read().decode("utf-8"))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--events", type=Path, required=True, help="serenity_replica_labels.py output")
    ap.add_argument("--rows", type=Path, required=True, help="rows of serenity_backtest_r5.py --rows-out (json or json.gz)")
    ap.add_argument("--bars-dir", type=Path, nargs="+", required=True, help="daily bars dirs, one file per ticker; the first with a ticker wins (research bars, then collector bars)")
    ap.add_argument("--sic-json", type=Path, default=None)
    ap.add_argument("--r5-receipt", type=Path, default=None)
    ap.add_argument("--run-on", required=True)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)
    import universe_prices as up
    cache: dict[str, Any] = {}

    def series_of(t: str):
        if t not in cache:
            bars = []
            for d in a.bars_dir:   # first dir wins (research bars before the collector's), as in serenity_backtest_r5
                try:
                    bars = up.load_bars(d, t)
                except ValueError:   # a symbol that is not a valid bar file name has no series
                    bars = []
                if bars:
                    break
            cache[t] = rows5.Series(bars) if bars else None
        return cache[t]
    cfg = rows5.load_config()
    events_raw, rows = a.events.read_bytes(), load_rows(a.rows)
    events = json.loads(events_raw.decode("utf-8"))
    sic = {int(k): v for k, v in json.loads(a.sic_json.read_text(encoding="utf-8")).items()} if a.sic_json else {}
    layer_sic = frozenset(s for row in json.loads(LAYER_MAP.read_text(encoding="utf-8"))["layers"].values() for s in row["sic"])
    r5 = json.loads(a.r5_receipt.read_text(encoding="utf-8")) if a.r5_receipt else None
    meta = {"events_sha256": hashlib.sha256(events_raw).hexdigest(), "rows": len(rows), "rows_sha256": rows5.rows_sha256(rows), "sic_map": bool(sic), "layer_map_sha256": hashlib.sha256(LAYER_MAP.read_bytes()).hexdigest()}
    receipt = build_receipt(Universe(rows, series_of, sic, layer_sic), events, series_of, cfg, a.run_on, meta, r5_receipt=r5)
    a.out.write_text(json.dumps(receipt, indent=1, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({"status": "OK", "accepted": receipt["acceptance"]["accepted"], "reasons": receipt["acceptance"]["reasons"], "covered": receipt["metrics"]["covered"]}, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
