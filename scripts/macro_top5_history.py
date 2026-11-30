#!/usr/bin/env python3
"""v3.5.2 (T3 M1): when the macro TOP5 last changed, who entered or left, and which BLS PPI / SEC XBRL figure moved.

The rotation file recomputes on every cycle but keeps no memory of the previous TOP5, so the owner could not see a rotation. This keeps a small
local state between seals (data/v342-macro/top5_history.json); the block it returns rides inside the existing macro blob (`rotation_history`),
so no new KV key. A reason is the strength input (PPI, RPO, revenue, Taiwan monthly revenue, inventory gap, priced with the producer's own caps) whose points changed most between the two seals: nothing is guessed. Never raises into the seal.
"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

KEEP = 5   # events kept in the blob; the Worker shows the latest one
CONFIG = Path(__file__).resolve().parents[1] / "config" / "industry-rotation-v1.json"
# (key, label, row path, formula cap key, formula points key): the strength inputs of scripts/industry_rotation.py assess_industry, same order and caps
COMPONENTS = (("ppi", "BLS PPI 年增", ("price", "yoy_pct"), "price_yoy_cap_pct", "price_points_per_pct"),
              ("rpo", "SEC 剩餘履約義務年增", ("backlog", "yoy_pct"), "backlog_yoy_cap_pct", "backlog_points_per_pct"),
              ("rev", "SEC 營收年增", ("revenue", "yoy_pct"), "revenue_yoy_cap_pct", "revenue_points_per_pct"),
              ("tw", "臺灣同業月營收年增", ("taiwan", "yoy_pct"), "tw_revenue_yoy_cap_pct", "tw_revenue_points_per_pct"),
              ("inv", "存貨成長高於營收（百分點）", ("inventory_minus_revenue_pp",), "inventory_gap_penalty_cap", None))


def _formula() -> dict[str, float] | None:
    """The producer's strength formula; None = the config could not be read or parsed, {} = it was read but holds no formula."""
    try:
        return json.loads(CONFIG.read_text(encoding="utf-8")).get("strength_formula") or {}
    except Exception:   # without the formula no component can be priced: reasons then say so instead of guessing
        return None


def _short(name: str) -> str:
    return str(name).split(" (")[0][:40]


def _num(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _entry(row: dict[str, Any], formula: dict[str, float]) -> dict[str, Any]:
    """{"s": strength, "c": {key: [raw figure, strength points it contributes]}} from one rotation row, with the producer's own caps."""
    comps: dict[str, list[float | None]] = {}
    for key, _, path, cap_key, per_key in COMPONENTS:
        raw: Any = row
        for step in path:
            raw = raw.get(step) if isinstance(raw, dict) else None
        raw = _num(raw)
        cap, per = formula.get(cap_key), formula.get(per_key, 1.0) if per_key else -1.0
        points = None if cap is None else (min(max(raw or 0.0, 0.0), cap) * per)
        comps[key] = [raw, points]
    return {"s": _num(row.get("strength")), "c": comps}


def _fmt(key: str, raw: float | None) -> str:
    return "無資料" if raw is None else (f"{raw:+.1f}pp" if key == "inv" else f"{raw:+.1f}%")


def _why(before: dict[str, Any] | None, after: dict[str, Any] | None, qualified: bool = True, unpriced: str | None = None) -> str:
    """The strength input whose points changed most between the two seals (zero changes are not a reason); only what the data say."""
    if not qualified:
        return "未通過發布門檻（本輪不在合格名單）"
    if not isinstance(after, dict) or not isinstance(before, dict):
        return "首次記錄，無前次數字可比" if isinstance(after, dict) else "本輪無此產業資料"
    moved = []
    for key, label, *_ in COMPONENTS:
        b, a = (before.get("c") or {}).get(key), (after.get("c") or {}).get(key)
        if isinstance(b, list) and isinstance(a, list) and len(b) == len(a) == 2 and b[1] is not None and a[1] is not None and abs(a[1] - b[1]) > 1e-9:
            moved.append((abs(a[1] - b[1]), key, label, b[0], a[0], a[1] - b[1]))
    if not moved:
        if unpriced:   # no component was priced, so "nothing moved" would be a claim the data do not support
            return unpriced
        return "本身各項分數與上次相同，名次來自其他產業的變動"
    _, key, label, rb, ra, delta = max(moved, key=lambda m: m[0])
    return f"最大變動：{label} {_fmt(key, rb)}→{_fmt(key, ra)}"   # v3.5.4: no points delta (a score); the figure move stays. Older stored events keep theirs and the Worker strips it


def advance(prev: dict[str, Any] | None, top5: list[dict[str, str]], industries: list[dict[str, Any]], day: str,
            qualified: set[str] | None = None) -> dict[str, Any]:
    """New state from the previous one, the current TOP5 [{id, name}] in rank order and the rotation rows; an event only when the TOP5 order changed.
    `qualified` = every admitted industry id (a leaver outside it failed the publication gate, not a rank race)."""
    ids = [t["id"] for t in top5]
    names = {t["id"]: _short(t["name"]) for t in top5}
    formula = _formula()
    unpriced = None if formula else "無法計算分數變動（設定檔不可讀）" if formula is None else "無法計算分數變動（設定檔沒有分數公式）"
    formula = formula or {}
    figs = {str(r.get("industry_id")): _entry(r, formula) for r in industries if isinstance(r, dict)}
    valid = isinstance(prev, dict) and prev.get("v") == 1 and isinstance(prev.get("ids"), list) and isinstance(prev.get("events"), list)
    if not valid:
        return {"v": 1, "since": day, "ids": ids, "names": names, "figs": figs, "events": []}
    events = list(prev["events"])
    if ids != prev["ids"]:
        old_ids, old_names, old_figs = prev["ids"], prev.get("names") or {}, prev.get("figs") or {}
        entered, left = [i for i in ids if i not in old_ids], [i for i in old_ids if i not in ids]
        event: dict[str, Any] = {"d": day,
                                 "in": [[i, names[i], _why(old_figs.get(i), figs.get(i), unpriced=unpriced)] for i in entered],
                                 "out": [[i, str(old_names.get(i, i)), _why(old_figs.get(i), figs.get(i), qualified is None or i in qualified, unpriced)] for i in left]}
        if not entered and not left:
            event["mv"] = [[i, names[i], old_ids.index(i) + 1, ids.index(i) + 1] for i in ids if old_ids.index(i) != ids.index(i)]
        events.insert(0, event)
    return {"v": 1, "since": prev.get("since") or day, "ids": ids, "names": {**(prev.get("names") or {}), **names}, "figs": figs, "events": events[:KEEP]}


def block(state: dict[str, Any] | None) -> dict[str, Any] | None:
    """The part that is sealed into the macro blob (no figures: they stay local)."""
    return None if not state else {"v": 1, "since": state["since"], "events": state["events"]}


def update(path: Path, top5: list[dict[str, str]], industries: list[dict[str, Any]], day: str, qualified: set[str] | None = None) -> dict[str, Any] | None:
    """Load, advance, save atomically; the sealed block or None. An empty TOP5 (a data hole, not a rotation) leaves the stored state untouched."""
    try:
        try:
            prev = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            prev = None
        if not top5:
            return block(prev) if isinstance(prev, dict) and prev.get("v") == 1 else None
        state = advance(prev, top5, industries, day, qualified)
        path.parent.mkdir(parents=True, exist_ok=True)
        handle, temporary = tempfile.mkstemp(prefix=path.name, suffix=".tmp", dir=path.parent)
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(state, stream, ensure_ascii=False)
        os.replace(temporary, path)
        return block(state)
    except Exception:
        return None
