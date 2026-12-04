#!/usr/bin/env python3
"""v3.4.7 T11b: quarterly re-rank with hysteresis and a stated reason per rank move."""
from __future__ import annotations
from datetime import date, datetime
from typing import Any

TOP_N, BUFFER, MIN_DELTA, INDUSTRY_POINTS = 20, 10, 3.0, 3.0
REASONS = {
    "INITIAL": ("首次排名", "initial ranking"), "ENTER_OUTSCORED": ("評分超越現有最低名次達門檻", "outscored the weakest incumbent by the minimum delta"),
    "ENTER_VACANT": ("遞補空缺名次", "filled a vacant seat"), "UP_LEADS_ABOVE": ("評分領先上一名次達門檻", "now leads the name above by the minimum delta"),
    "DOWN_OVERTAKEN": ("被下一名次超越達門檻", "overtaken by the name below by the minimum delta"),
    "UP_SEAT_FREED": ("上方名次離開而上移", "moved up because a seat above was vacated"),
    "HELD_WITHIN_DELTA": ("評分變動未達門檻，名次維持", "score moved less than the minimum delta, rank kept"),
}
def quarter_label(day: str) -> str: d = date.fromisoformat(day); return f"{d.year}Q{(d.month - 1) // 3 + 1}"
def sticky_rank(prev_order: list[str], scores: dict[str, float], *, top_n: int = TOP_N, buffer: int = BUFFER, min_delta: float = MIN_DELTA) -> dict[str, Any]:
    ordered = sorted(scores, key=lambda i: (-scores[i], i)); pos, reasons, exits = {i: n for n, i in enumerate(ordered, 1)}, {}, {}
    seats = [i for i in prev_order if i in pos and pos[i] <= top_n + buffer]
    for i in prev_order:
        if i not in seats: exits[i] = "UNAVAILABLE" if i not in pos else "FELL_OUT_OF_BUFFER"
    seats = seats[:top_n]
    for ch in (i for i in ordered if i not in seats):
        if len(seats) < top_n: seats.append(ch); reasons[ch] = "ENTER_VACANT" if prev_order else "INITIAL"; continue
        weakest = min(seats, key=lambda i: (scores[i], i))
        if round(scores[ch] - scores[weakest], 6) < min_delta: break
        seats[seats.index(weakest)] = ch; reasons[ch] = "ENTER_OUTSCORED"; exits[weakest] = "OUTSCORED"
    order, changed = sorted(seats, key=lambda i: prev_order.index(i) if i in prev_order else len(prev_order) + pos[i]), True
    while changed:
        changed = False
        for n in range(len(order) - 1):
            a, b = order[n], order[n + 1]
            if round(scores[b] - scores[a], 6) >= min_delta: order[n], order[n + 1] = b, a; changed = True
    for n, i in enumerate(order, 1):
        if i in reasons: continue
        before = prev_order.index(i) + 1 if i in prev_order else None
        if before is None: reasons[i] = "INITIAL"
        elif n < before: reasons[i] = "UP_LEADS_ABOVE" if [j for j in order[n:] if j in prev_order and prev_order.index(j) + 1 < before] else "UP_SEAT_FREED"
        else: reasons[i] = "DOWN_OVERTAKEN" if n > before else "HELD_WITHIN_DELTA"
    return {"order": order, "reasons": reasons, "exits": exits}
def industry_adjustment(sic: str | None, macro: dict[str, Any] | None) -> float | None:
    if not macro or not sic: return None
    s = [r["strength"] for r in macro.get("industries", []) if sic in [str(x) for x in r.get("sic", [])] and isinstance(r.get("strength"), (int, float))]
    return None if not s else round((max(s) - 50) / 50 * INDUSTRY_POINTS, 3)
def advance(prev: dict[str, Any] | None, candidates: list[dict[str, Any]], quarter: str, *, top_n: int = TOP_N, min_delta: float = MIN_DELTA, force: bool = False) -> dict[str, Any]:
    if prev and prev.get("quarter") == quarter and not force: return {**prev, "reranked": False}
    by_id, prev_rows = {c["id"]: c for c in candidates}, {r["id"]: r for r in (prev or {}).get("rows", [])}
    res, rows = sticky_rank([r["id"] for r in (prev or {}).get("rows", [])], {i: c["score"] for i, c in by_id.items()}, top_n=top_n, min_delta=min_delta), []
    for rank, i in enumerate(res["order"], 1):
        c, before, code = by_id[i], prev_rows.get(i), res["reasons"][i]; pr = before["rank"] if before else None
        mv = "NEW" if pr is None else (f"+{pr - rank}" if rank < pr else f"-{rank - pr}" if rank > pr else "=")
        rows.append({"id": i, "label": c["label"], "rank": rank, "prev_rank": pr, "move": mv, "score": c["score"], "base": c.get("base"),
                     "adj": c.get("adj"), "layer": c.get("layer"), "y": c.get("y"), "score_change": None if not before else round(c["score"] - before["score"], 2),
                     "reason": code, "reason_zh": REASONS[code][0], "reason_en": REASONS[code][1]})
    exits = [{"id": i, "label": (prev_rows.get(i) or {}).get("label"), "why": why, "prev_rank": (prev_rows.get(i) or {}).get("rank")} for i, why in sorted(res["exits"].items())]
    return {"version": 1, "quarter": quarter, "reranked": True, "top_n": top_n, "min_delta": min_delta, "rows": rows, "exits": exits}
def advance_from_records(records: dict[str, dict[str, Any]], prev: dict[str, Any] | None, macro: dict[str, Any] | None, now: datetime) -> dict[str, Any]:
    import sec_universe_t11a as t11
    layered = t11.ranked(records, layered_only=True); quarters = sorted(r["q"] for r in layered if r["q"])
    quarter = quarter_label(quarters[len(quarters) // 2]) if quarters else quarter_label(now.date().isoformat())
    cands = [{"id": f"{r['c']:010d}", "label": r["t"] or r["n"], "score": round(r["sc"] + (adj or 0.0), 2), "base": r["sc"], "adj": adj, "layer": r["l"], "y": r["y"]}
             for r in layered for adj in [industry_adjustment(r["s"], macro)]]
    inds = [{"id": str(r["industry_id"]), "label": r.get("name_en") or str(r["industry_id"]), "score": float(r["strength"]), "layer": None, "y": None}
            for r in (macro or {}).get("industries", []) if isinstance(r.get("strength"), (int, float))]
    ps = prev or {}
    return {"companies": advance(ps.get("companies"), cands, quarter), "industries": advance(ps.get("industries"), inds, quarter, top_n=10) if inds else ps.get("industries")}
