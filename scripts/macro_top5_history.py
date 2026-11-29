#!/usr/bin/env python3
"""v3.5.2 (T3 M1): when the macro TOP5 last changed, who entered or left, and which BLS PPI / SEC XBRL figure moved.

The rotation file recomputes on every cycle but keeps no memory of the previous TOP5, so the owner could not see a rotation. This keeps a small
local state between seals (data/v342-macro/top5_history.json); the block it returns rides inside the existing macro blob (`rotation_history`),
so no new KV key. Reasons are the figures of the same rotation rows the cards are built from: nothing is guessed. Never raises into the seal.
"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

KEEP = 5   # events kept in the blob; the Worker shows the latest one
FIGURES = (("ppi", "BLS PPI 年增", "price"), ("rpo", "SEC 剩餘履約義務年增", "backlog"), ("rev", "SEC 營收年增", "revenue"))


def _short(name: str) -> str:
    return str(name).split(" (")[0][:40]


def _figures(row: dict[str, Any]) -> dict[str, float | None]:
    out: dict[str, float | None] = {}
    for key, _, field in FIGURES:
        value = (row.get(field) or {}).get("yoy_pct")
        out[key] = float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None
    return out


def _why(before: dict[str, float | None] | None, after: dict[str, float | None] | None) -> str:
    """The driving figure: the metric that moved most since the last run, else the strongest current one; the move is shown before -> after."""
    before, after = before or {}, after or {}
    moved = [(abs(after[k] - before[k]), label, before[k], after[k]) for k, label, _ in FIGURES if after.get(k) is not None and before.get(k) is not None]
    if moved:
        _, label, b, a = max(moved, key=lambda m: m[0])
        return f"{label} {b:+.1f}%→{a:+.1f}%"
    now = [(abs(after[k]), label, after[k]) for k, label, _ in FIGURES if after.get(k) is not None]
    if now:
        _, label, a = max(now, key=lambda m: m[0])
        return f"{label} {a:+.1f}%"
    return "本輪無可比數據"


def advance(prev: dict[str, Any] | None, top5: list[dict[str, str]], industries: list[dict[str, Any]], day: str) -> dict[str, Any]:
    """New state from the previous one, the current TOP5 [{id, name}] in rank order and the rotation rows; an event only when the TOP5 order changed."""
    ids = [t["id"] for t in top5]
    names = {t["id"]: _short(t["name"]) for t in top5}
    figs = {str(r.get("industry_id")): _figures(r) for r in industries if isinstance(r, dict)}
    valid = isinstance(prev, dict) and prev.get("v") == 1 and isinstance(prev.get("ids"), list) and isinstance(prev.get("events"), list)
    if not valid:
        return {"v": 1, "since": day, "ids": ids, "names": names, "figs": figs, "events": []}
    events = list(prev["events"])
    if ids != prev["ids"]:
        old_ids, old_names, old_figs = prev["ids"], prev.get("names") or {}, prev.get("figs") or {}
        entered, left = [i for i in ids if i not in old_ids], [i for i in old_ids if i not in ids]
        event: dict[str, Any] = {"d": day,
                                 "in": [[i, names[i], _why(old_figs.get(i), figs.get(i))] for i in entered],
                                 "out": [[i, str(old_names.get(i, i)), _why(old_figs.get(i), figs.get(i))] for i in left]}
        if not entered and not left:
            event["mv"] = [[i, names[i], old_ids.index(i) + 1, ids.index(i) + 1] for i in ids if old_ids.index(i) != ids.index(i)]
        events.insert(0, event)
    return {"v": 1, "since": prev.get("since") or day, "ids": ids, "names": {**(prev.get("names") or {}), **names}, "figs": figs, "events": events[:KEEP]}


def block(state: dict[str, Any] | None) -> dict[str, Any] | None:
    """The part that is sealed into the macro blob (no figures: they stay local)."""
    return None if not state else {"v": 1, "since": state["since"], "events": state["events"]}


def update(path: Path, top5: list[dict[str, str]], industries: list[dict[str, Any]], day: str) -> dict[str, Any] | None:
    """Load, advance, save atomically; the sealed block or None. An empty TOP5 (a data hole, not a rotation) leaves the stored state untouched."""
    try:
        try:
            prev = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            prev = None
        if not top5:
            return block(prev) if isinstance(prev, dict) and prev.get("v") == 1 else None
        state = advance(prev, top5, industries, day)
        path.parent.mkdir(parents=True, exist_ok=True)
        handle, temporary = tempfile.mkstemp(prefix=path.name, suffix=".tmp", dir=path.parent)
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(state, stream, ensure_ascii=False)
        os.replace(temporary, path)
        return block(state)
    except Exception:
        return None
