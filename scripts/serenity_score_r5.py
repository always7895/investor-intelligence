#!/usr/bin/env python3
"""v3.5.1-r T2 B6: the r5 Top20 score (T3 shape, NOT wired to the Worker or any live path) and its two audits.

score = number of KEPT r5 rule hits minus the KEPT inverse rules that fire (equal weights, nothing fitted; a KEPT rule whose expected direction is 'lower', e.g. R10 dilution, is a penalty of 1, shown as R10✗ and in the reason). Gates only when the receipt KEPT them:
H6 (a thesis killer removes the name) and CAPTURE top quintile (required only where an AI value-chain layer exists: a name without one is scored on the FUNDAMENTAL (SEC) rules only, never the price rules R06-R09, and labelled
「層級未定」). 13F is a tie-break only (never a rule), then the ticker. DROPPED rules are shown as risk flags, never scored. Input order and ticker case never change the output.

Candidates are {cik, ticker, f (the feature dict of serenity_rows_r5), semi}; the caller builds them from the compact PIT store and the cached bars, exactly as the rows are built.
Audits: `recall_audit` (the current list inside the universe top N) and `winners_audit` (the best 2-year price performers that were eligible, with the rank they had point in time).

shortcut: no turnover cap per slot yet (plan T3, not in the T2 contract), upgrade when the score is wired to the shadow slot.
"""
from __future__ import annotations

import statistics
import sys
from datetime import date
from pathlib import Path
from typing import Any, Iterable

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))
import serenity_backtest_r5 as bt5  # noqa: E402

UNDECIDED = "層級未定"
NOW = "now"


def kept_rule_ids(receipt: dict[str, Any], cfg: dict[str, Any]) -> list[str]:
    """KEPT computable rules with expect 'higher' (the scored ones), in config order."""
    return [r["id"] for r in cfg["rules"] if receipt["verdicts"].get(r["id"]) == "KEPT" and r["status"] in bt5.SCORED and r["expect"] == "higher"]


def kept_penalty_ids(receipt: dict[str, Any], cfg: dict[str, Any]) -> list[str]:
    """KEPT computable rules with expect 'lower': PASS means the bad state is present, so they cost one point and are shown (R25 P3-07)."""
    return [r["id"] for r in cfg["rules"] if receipt["verdicts"].get(r["id"]) == "KEPT" and r["status"] in bt5.SCORED and r["expect"] == "lower"]


def _tag(rid: str) -> str:
    return rid.split("_")[0]


def _reason(hits: list[str], penalties: list[str], f: dict[str, Any], cfg: dict[str, Any]) -> str:
    by_id = {r["id"]: r for r in cfg["rules"]}
    text = lambda rid: f"{by_id[rid]['text_zh']}（{by_id[rid]['input']}={f[by_id[rid]['input']]:.3g}）"  # noqa: E731
    return "；".join([text(h) for h in hits] + [f"扣分：{text(p)}" for p in penalties]) or "無已驗證規則命中"


def score_universe(cands: list[dict[str, Any]], receipt: dict[str, Any], cfg: dict[str, Any], *, layers: dict[int, str | None] | None = None,
                   tiebreak: dict[int, float] | None = None, top_n: int | None = None) -> dict[str, Any]:
    """{"top": top_n rows, "ranked": every scored name in order, "excluded": {cik: gate reason}, "kept_rules", "gates"}."""
    layers, tiebreak = layers or {}, tiebreak or {}
    top_n = top_n or cfg["score"]["top_n"]
    ciks = [c["cik"] for c in cands]
    assert len(ciks) == len(set(ciks)), "SCORE_DUPLICATE_CIK"
    rows = [{"cik": c["cik"], "q": NOW, "f": c["f"], "semi": c.get("semi", False)} for c in cands]
    cuts = bt5.capture_cuts(rows, cfg)
    kept, penalty_rules = kept_rule_ids(receipt, cfg), kept_penalty_ids(receipt, cfg)
    fundamental = {r["id"] for r in cfg["rules"] if r["status"] == "COMPUTABLE_SEC"}
    gate_capture, gate_h6 = receipt["verdicts"].get(bt5.CAPTURE) == "KEPT", receipt["verdicts"].get(bt5.H6) == "KEPT"
    flags = receipt.get("risk_flags", {})
    scored, excluded = [], {}
    for c, row in zip(cands, rows):
        states = bt5.row_states(row, cfg, cuts.get(NOW))
        if gate_h6 and states[bt5.H6] == "FAIL":
            excluded[c["cik"]] = "H6_THESIS_KILLER"
            continue
        layer = layers.get(c["cik"])
        if gate_capture and layer and states[bt5.CAPTURE] != "PASS":
            excluded[c["cik"]] = "CAPTURE_NOT_TOP_QUINTILE" if states[bt5.CAPTURE] == "FAIL" else "CAPTURE_UNKNOWN"
            continue
        scope = (lambda rid: True) if layer else (lambda rid: rid in fundamental)   # no layer: SEC rules only (R26 P3-B, the contract)
        hits = [rid for rid in kept if scope(rid) and states[rid] == "PASS"]
        penalties = [rid for rid in penalty_rules if scope(rid) and states[rid] == "PASS"]
        capture = states[bt5.CAPTURE] == "PASS"
        scored.append({"cik": c["cik"], "ticker": str(c["ticker"]).upper(), "score": len(hits) - len(penalties), "hits": hits, "penalties": penalties, "layer": layer, "layer_label": layer or UNDECIDED, "scored_on": "all KEPT rules" if layer else "fundamental rules only",
                       "hits_text": " ".join([f"{_tag(h)}✓" for h in hits] + [f"{_tag(p)}✗" for p in penalties] + (["捕獲Q1"] if capture else [])), "reason": _reason(hits, penalties, c["f"], cfg),
                       "risk_flags": sorted(rid for rid, state in flags.items() if states.get(rid) == state), "_tb": tiebreak.get(c["cik"], 0.0)})
    scored.sort(key=lambda r: (-r["score"], -r["_tb"], r["ticker"], r["cik"]))
    ranked = [{"rank": i + 1, **{k: v for k, v in r.items() if k != "_tb"}} for i, r in enumerate(scored)]
    return {"top": ranked[:top_n], "ranked": ranked, "excluded": dict(sorted(excluded.items())), "kept_rules": kept, "penalty_rules": penalty_rules, "gates": {"CAPTURE": gate_capture, "H6": gate_h6}}


def recall_audit(current: Iterable[str], ranked: list[dict[str, Any]], top_n: int = 200) -> dict[str, Any]:
    """Share of the current list that sits inside the universe top `top_n` (the plan's figure: the current 61 in the top 200), with the rank of every miss."""
    rank = {r["ticker"]: r["rank"] for r in ranked}
    cur = sorted({str(t).upper() for t in current})
    inside = [t for t in cur if rank.get(t, top_n + 1) <= top_n]
    return {"n_current": len(cur), "top_n": top_n, "n_in_top": len(inside), "share": round(len(inside) / len(cur), 4) if cur else None,
            "missing": [{"ticker": t, "rank": rank.get(t)} for t in cur if t not in inside]}


def winners_audit(rows: list[dict[str, Any]], series_of, receipt: dict[str, Any], cfg: dict[str, Any], *, horizon_days: int = 730, top_n: int = 50, rank_n: int = 200,
                  layers: dict[int, str | None] | None = None) -> dict[str, Any]:
    """The `top_n` eligible rows of one quarter bucket with the best total price return over `horizon_days` after their as-of day, and the rank each had on that day
    (scoring the same bucket's rows with their own point-in-time features; None = not ranked: gated out or no row). `rows` = the PIT rows of ONE quarter bucket."""
    rows = list({r["cik"]: r for r in sorted(rows, key=lambda x: x["asof"])}.values())   # one row per CIK: the latest filing of the bucket
    cands = [{"cik": r["cik"], "ticker": r["tk"] or f"CIK{r['cik']}", "f": r["f"], "semi": r.get("semi", False)} for r in rows]
    ranked = score_universe(cands, receipt, cfg, layers=layers)["ranked"]
    rank = {r["cik"]: r["rank"] for r in ranked}
    perf = []
    for r in rows:
        s = series_of(r["tk"]) if r["tk"] else None
        ret = s.forward(date.fromisoformat(r["asof"]), horizon_days) if s is not None and r["elig"] else None
        if ret is not None:
            perf.append((-ret, r["tk"], r["cik"], ret))
    winners = [{"ticker": t, "cik": c, "return": round(ret, 4), "pit_rank": rank.get(c), "in_top": rank.get(c, rank_n + 1) <= rank_n} for _, t, c, ret in sorted(perf)[:top_n]]
    ranks = [w["pit_rank"] for w in winners if w["pit_rank"] is not None]
    return {"horizon_days": horizon_days, "n_eligible_with_return": len(perf), "top_n": len(winners), "rank_n": rank_n, "n_in_top": sum(w["in_top"] for w in winners),
            "share_in_top": round(sum(w["in_top"] for w in winners) / len(winners), 4) if winners else None, "median_pit_rank": statistics.median(ranks) if ranks else None,
            "n_unranked": len(winners) - len(ranks), "winners": winners}
