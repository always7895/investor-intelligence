#!/usr/bin/env python3
"""v3.5.2 (T3 M1): when the macro TOP5 last changed, who entered or left, and which figure moved."""
from __future__ import annotations
import json
from pathlib import Path
from typing import Any
import core_primitives as cp

KEEP, CONFIG = 5, Path(__file__).resolve().parents[1] / "config" / "industry-rotation-v1.json"
COMPONENTS = (("ppi", "BLS PPI 年增", ("price", "yoy_pct"), "price_yoy_cap_pct", "price_points_per_pct"),
              ("rpo", "SEC 剩餘履約義務年增", ("backlog", "yoy_pct"), "backlog_yoy_cap_pct", "backlog_points_per_pct"),
              ("rev", "SEC 營收年增", ("revenue", "yoy_pct"), "revenue_yoy_cap_pct", "revenue_points_per_pct"),
              ("tw", "臺灣同業月營收年增", ("taiwan", "yoy_pct"), "tw_revenue_yoy_cap_pct", "tw_revenue_points_per_pct"),
              ("inv", "存貨成長高於營收（百分點）", ("inventory_minus_revenue_pp",), "inventory_gap_penalty_cap", None))
_short = lambda name: str(name).split(" (")[0][:40]
_num = lambda v: float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None
_fmt = lambda key, raw: "無資料" if raw is None else (f"{raw:+.1f}pp" if key == "inv" else f"{raw:+.1f}%")

def _formula() -> dict[str, float] | None:
    try: return json.loads(CONFIG.read_text(encoding="utf-8")).get("strength_formula") or {}
    except Exception: return None
def _entry(row: dict[str, Any], formula: dict[str, float]) -> dict[str, Any]:
    comps: dict[str, list[float | None]] = {}
    for key, _, path, cap_key, per_key in COMPONENTS:
        raw: Any = row
        for step in path: raw = raw.get(step) if isinstance(raw, dict) else None
        raw = _num(raw); cap, per = formula.get(cap_key), formula.get(per_key, 1.0) if per_key else -1.0
        comps[key] = [raw, None if cap is None else (min(max(raw or 0.0, 0.0), cap) * per)]
    return {"s": _num(row.get("strength")), "c": comps}
def _why(before: dict[str, Any] | None, after: dict[str, Any] | None, qualified: bool = True, unpriced: str | None = None) -> str:
    if not qualified: return "未通過發布門檻（本輪不在合格名單）"
    if not isinstance(after, dict) or not isinstance(before, dict): return "首次記錄，無前次數字可比" if isinstance(after, dict) else "本輪無此產業資料"
    moved = [(abs(a[1] - b[1]), key, label, b[0], a[0]) for key, label, *_ in COMPONENTS
             if isinstance(b := (before.get("c") or {}).get(key), list) and isinstance(a := (after.get("c") or {}).get(key), list)
             and len(b) == len(a) == 2 and b[1] is not None and a[1] is not None and abs(a[1] - b[1]) > 1e-9]
    if not moved: return unpriced or "本身各項數字與上次相同，名次來自其他產業的變動"
    _, key, label, rb, ra = max(moved, key=lambda m: m[0])
    return f"最大變動：{label} {_fmt(key, rb)}→{_fmt(key, ra)}"
def advance(prev: dict[str, Any] | None, top5: list[dict[str, str]], industries: list[dict[str, Any]], day: str, qualified: set[str] | None = None) -> dict[str, Any]:
    ids, names, formula = [t["id"] for t in top5], {t["id"]: _short(t["name"]) for t in top5}, _formula()
    unpriced = None if formula else "無法計算變動（設定檔不可讀）" if formula is None else "無法計算變動（設定檔沒有計算公式）"
    figs = {str(r.get("industry_id")): _entry(r, formula or {}) for r in industries if isinstance(r, dict)}
    if not (isinstance(prev, dict) and prev.get("v") == 1 and isinstance(prev.get("ids"), list) and isinstance(prev.get("events"), list)):
        return {"v": 1, "since": day, "ids": ids, "names": names, "figs": figs, "events": []}
    events = list(prev["events"])
    if ids != prev["ids"]:
        old_ids, old_names, old_figs = prev["ids"], prev.get("names") or {}, prev.get("figs") or {}
        entered, left = [i for i in ids if i not in old_ids], [i for i in old_ids if i not in ids]
        ev: dict[str, Any] = {"d": day, "in": [[i, names[i], _why(old_figs.get(i), figs.get(i), unpriced=unpriced)] for i in entered],
                              "out": [[i, str(old_names.get(i, i)), _why(old_figs.get(i), figs.get(i), qualified is None or i in qualified, unpriced)] for i in left]}
        if not entered and not left: ev["mv"] = [[i, names[i], old_ids.index(i) + 1, ids.index(i) + 1] for i in ids if old_ids.index(i) != ids.index(i)]
        events.insert(0, ev)
    return {"v": 1, "since": prev.get("since") or day, "ids": ids, "names": {**(prev.get("names") or {}), **names}, "figs": figs, "events": events[:KEEP]}

block = lambda state: None if not state else {"v": 1, "since": state["since"], "events": state["events"]}

def update(path: Path, top5: list[dict[str, str]], industries: list[dict[str, Any]], day: str, qualified: set[str] | None = None) -> dict[str, Any] | None:
    try:
        prev = cp.safe_read_json(path)
        if not top5: return block(prev) if isinstance(prev, dict) and prev.get("v") == 1 else None
        state = advance(prev, top5, industries, day, qualified)
        cp.atomic_write_bytes(path, json.dumps(state, ensure_ascii=False).encode("utf-8"), fsync_dir=False); return block(state)
    except Exception: return None
