#!/usr/bin/env python3
"""v3.4.7 T11b: quarterly re-rank with hysteresis and a stated reason per rank move.

One sticky ranker (`sticky_rank`) serves both lists: the Top20 of the all-SEC universe (score = r4 SEC score + industry adjustment) and the
BLS industry rotation list (strength from scripts/industry_rotation.py: BLS PPI + SEC XBRL frames). The official list only changes when a new
calendar quarter of filings has landed; inside a quarter the stored list is returned untouched. A challenger takes a seat only when it beats the
weakest incumbent by at least MIN_DELTA points, and two neighbours swap only when the lower one leads by MIN_DELTA, so noise below the
delta never moves a rank (flip-flop tests in tests/test_v347_rotation.py).
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

TOP_N = 20
BUFFER = 10             # an incumbent keeps its seat while it stays inside TOP_N + BUFFER
MIN_DELTA = 3.0         # points on the 0-100 score; shortcut: not backtested, a judgment node (the receipt lists it as UNVALIDATED), tune after two quarters of live ranks
INDUSTRY_POINTS = 3.0   # an industry at strength 100 adds +3, at 0 subtracts 3 (strength 50 is neutral)
REASONS = {
    "INITIAL": ("首次排名", "initial ranking"),
    "ENTER_OUTSCORED": ("評分超越現有最低名次達門檻", "outscored the weakest incumbent by the minimum delta"),
    "ENTER_VACANT": ("遞補空缺名次", "filled a vacant seat"),
    "UP_LEADS_ABOVE": ("評分領先上一名次達門檻", "now leads the name above by the minimum delta"),
    "DOWN_OVERTAKEN": ("被下一名次超越達門檻", "overtaken by the name below by the minimum delta"),
    "UP_SEAT_FREED": ("上方名次離開而上移", "moved up because a seat above was vacated"),
    "HELD_WITHIN_DELTA": ("評分變動未達門檻，名次維持", "score moved less than the minimum delta, rank kept"),
}


def quarter_label(day: str) -> str:
    d = date.fromisoformat(day)
    return f"{d.year}Q{(d.month - 1) // 3 + 1}"


def sticky_rank(prev_order: list[str], scores: dict[str, float], *, top_n: int = TOP_N, buffer: int = BUFFER, min_delta: float = MIN_DELTA) -> dict[str, Any]:
    """New order of at most top_n ids from the previous order and the current scores; also the entries, exits and the reason code of every id."""
    ordered = sorted(scores, key=lambda i: (-scores[i], i))
    position = {i: n for n, i in enumerate(ordered, 1)}
    reasons: dict[str, str] = {}
    exits: dict[str, str] = {}
    seats = [i for i in prev_order if i in position and position[i] <= top_n + buffer]
    for i in prev_order:
        if i not in seats:
            exits[i] = "UNAVAILABLE" if i not in position else "FELL_OUT_OF_BUFFER"
    seats = seats[:top_n]
    challengers = [i for i in ordered if i not in seats]
    for challenger in challengers:
        if len(seats) < top_n:
            seats.append(challenger)
            reasons[challenger] = "ENTER_VACANT" if prev_order else "INITIAL"
            continue
        weakest = min(seats, key=lambda i: (scores[i], i))
        if scores[challenger] - scores[weakest] < min_delta:
            break
        seats[seats.index(weakest)] = challenger
        reasons[challenger] = "ENTER_OUTSCORED"
        exits[weakest] = "OUTSCORED"
    order = sorted(seats, key=lambda i: (prev_order.index(i) if i in prev_order else len(prev_order) + position[i]))
    changed = True
    while changed:                                  # bubble: a lower name passes its upper neighbour only by min_delta
        changed = False
        for n in range(len(order) - 1):
            a, b = order[n], order[n + 1]
            if scores[b] - scores[a] >= min_delta:
                order[n], order[n + 1] = b, a
                changed = True
    for n, i in enumerate(order, 1):
        if i in reasons:
            continue
        before = prev_order.index(i) + 1 if i in prev_order else None
        if before is None:
            reasons[i] = "INITIAL"
        elif n < before:
            passed = [j for j in order[n:] if j in prev_order and prev_order.index(j) + 1 < before]   # names that were above it and are now below it
            reasons[i] = "UP_LEADS_ABOVE" if passed else "UP_SEAT_FREED"
        elif n > before:
            reasons[i] = "DOWN_OVERTAKEN"
        else:
            reasons[i] = "HELD_WITHIN_DELTA"
    return {"order": order, "reasons": reasons, "exits": exits}


def industry_adjustment(sic: str | None, macro: dict[str, Any] | None) -> float | None:
    """+/- INDUSTRY_POINTS from the BLS industry rotation strength of the industry whose SIC list holds this filer's SIC (None without a macro document or a match)."""
    if not macro or not sic:
        return None
    strengths = [row["strength"] for row in macro.get("industries", []) if sic in [str(s) for s in row.get("sic", [])] and isinstance(row.get("strength"), (int, float))]
    return None if not strengths else round((max(strengths) - 50) / 50 * INDUSTRY_POINTS, 3)


def advance(prev: dict[str, Any] | None, candidates: list[dict[str, Any]], quarter: str, *, top_n: int = TOP_N, min_delta: float = MIN_DELTA, force: bool = False) -> dict[str, Any]:
    """Quarterly re-rank. candidates: [{id, label, score, base, adj, layer, y}]. Returns the new state; the stored one when the quarter is unchanged."""
    if prev and prev.get("quarter") == quarter and not force:
        return {**prev, "reranked": False}
    by_id = {c["id"]: c for c in candidates}
    prev_rows = {row["id"]: row for row in (prev or {}).get("rows", [])}
    result = sticky_rank([row["id"] for row in (prev or {}).get("rows", [])], {i: c["score"] for i, c in by_id.items()}, top_n=top_n, min_delta=min_delta)
    rows = []
    for rank, i in enumerate(result["order"], 1):
        c, before = by_id[i], prev_rows.get(i)
        code = result["reasons"][i]
        prev_rank = before["rank"] if before else None
        rows.append({"id": i, "label": c["label"], "rank": rank, "prev_rank": prev_rank, "move": "NEW" if prev_rank is None else (f"+{prev_rank - rank}" if rank < prev_rank else f"-{rank - prev_rank}" if rank > prev_rank else "="),
                     "score": c["score"], "base": c.get("base"), "adj": c.get("adj"), "layer": c.get("layer"), "y": c.get("y"),
                     "score_change": None if not before else round(c["score"] - before["score"], 2), "reason": code, "reason_zh": REASONS[code][0], "reason_en": REASONS[code][1]})
    exits = [{"id": i, "label": (prev_rows.get(i) or {}).get("label"), "why": why, "prev_rank": (prev_rows.get(i) or {}).get("rank")} for i, why in sorted(result["exits"].items())]
    return {"version": 1, "quarter": quarter, "reranked": True, "top_n": top_n, "min_delta": min_delta, "rows": rows, "exits": exits}


def advance_from_records(records: dict[str, dict[str, Any]], prev: dict[str, Any] | None, macro: dict[str, Any] | None, now: datetime) -> dict[str, Any]:
    """Top20 of the layered all-SEC universe plus the BLS industry rotation list, both advanced by the quarter of the filings in hand."""
    import sec_universe_t11a as t11
    layered = t11.ranked(records, layered_only=True)
    quarters = sorted(r["q"] for r in layered if r["q"])
    quarter = quarter_label(quarters[len(quarters) // 2]) if quarters else quarter_label(now.date().isoformat())
    candidates = []
    for r in layered:
        adj = industry_adjustment(r["s"], macro)
        candidates.append({"id": f"{r['c']:010d}", "label": r["t"] or r["n"], "score": round(r["sc"] + (adj or 0.0), 2), "base": r["sc"], "adj": adj, "layer": r["l"], "y": r["y"]})
    industries = []
    for row in (macro or {}).get("industries", []):
        if isinstance(row.get("strength"), (int, float)):
            industries.append({"id": str(row["industry_id"]), "label": row.get("name_en") or str(row["industry_id"]), "score": float(row["strength"]), "layer": None, "y": None})
    prev_state = prev or {}
    return {"companies": advance(prev_state.get("companies"), candidates, quarter),
            "industries": advance(prev_state.get("industries"), industries, quarter, top_n=10) if industries else prev_state.get("industries")}
