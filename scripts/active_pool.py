#!/usr/bin/env python3
"""v3.5.9: reader of the dynamic pool (data/cache/active_pool.json, written by scripts/dynamic_pool.py).

Every collector and builder that used to read the 61 hand-listed capturers of config/bottleneck-layers-v3.json asks this module instead.
The layers file stays only as optional layer labels: a pool name without a layer gets a synthetic layer named after its SIC industry.
With no pool file yet (before the first seal) the static layers file is returned unchanged, so an old runtime keeps working.
Standard library only: it is imported by hot collectors.
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

POOL_REL = Path("data") / "cache" / "active_pool.json"
LAYERS_REL = Path("config") / "bottleneck-layers-v3.json"


def load(root: Path) -> dict[str, Any] | None:
    """The pool document, or None when it is absent or unreadable (callers then fall back to the static layers)."""
    try:
        doc = json.loads((Path(root) / POOL_REL).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return doc if isinstance(doc, dict) and isinstance(doc.get("members"), list) and doc["members"] else None


def _static(root: Path, layers_path: Path | None = None) -> dict[str, Any]:
    try:
        return json.loads((layers_path or Path(root) / LAYERS_REL).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"layers": []}


def symbols(root: Path, layers_path: Path | None = None) -> list[str]:
    """Pool members best rank first (upper case); the static capturers when there is no pool yet."""
    pool = load(root)
    if pool is None:
        return list(dict.fromkeys(str(c["symbol"]).strip().upper() for lay in _static(root, layers_path).get("layers", []) for c in lay.get("capturers", [])))
    return [str(m["symbol"]).upper() for m in sorted(pool["members"], key=lambda m: m["rank"])]


def layers_doc(root: Path, layers_path: Path | None = None) -> dict[str, Any]:
    """Layers-file shaped document ({"layers": [{id, name_zh, capturers: [{symbol, ...}]}]}) of the pool members; the static document without a pool."""
    return apply_pool(root, _static(root, layers_path))


def apply_pool(root: Path, static: dict[str, Any]) -> dict[str, Any]:
    """`static` (an already loaded layers document) narrowed to the pool members (plus sec_core_reserve when non-US global seats leave fewer US SEC names), or `static` itself without a pool."""
    pool = load(root)
    if pool is None:
        return static
    where = {str(c["symbol"]).upper(): (lay, c) for lay in static.get("layers", []) for c in lay.get("capturers", [])}
    layers: dict[str, dict[str, Any]] = {}
    ordered_rows: list[dict[str, Any]] = list(sorted(pool["members"], key=lambda m: m["rank"]))
    seen_syms = {str(m["symbol"]).upper() for m in ordered_rows}
    for res in pool.get("sec_core_reserve") or ():
        sym_r = str(res.get("symbol") or "").upper()
        if sym_r and sym_r not in seen_syms and len(ordered_rows) < 60:
            ordered_rows.append(res)
            seen_syms.add(sym_r)
    for member in ordered_rows:
        sym = str(member["symbol"]).upper()
        if sym in where:
            lay, cap = where[sym]
            row = layers.setdefault(lay["id"], {**{k: v for k, v in lay.items() if k != "capturers"}, "capturers": []})
            row["capturers"].append(cap)
        else:
            lid = f"sic-{member.get('sic') or 'other'}"
            row = layers.setdefault(lid, {"id": lid, "name_zh": member.get("industry") or "其他產業", "chain": "pool", "chain_rank": 7, "leopold_constraint": "", "leopold_constraint_zh": "", "filing_terms": [], "capturers": []})
            row["capturers"].append({"symbol": sym, "role": "dynamic pool member", "role_zh": "動態觀察池成員", "source_url": None, "source_date": None})
    return {**{k: v for k, v in static.items() if k != "layers"}, "layers": list(layers.values())}


def evicted(root: Path, today: date) -> dict[str, dict[str, Any]]:
    """{SYMBOL: row} of the names evicted within the last evicted_keep_days (rows carry evicted_on and the last sealed score and rank)."""
    pool = load(root)
    keep = int((pool or {}).get("evicted_keep_days") or 14)
    out: dict[str, dict[str, Any]] = {}
    for row in (pool or {}).get("evicted", []):
        try:
            if today - date.fromisoformat(row["evicted_on"]) <= timedelta(days=keep):
                out[str(row["symbol"]).upper()] = row
        except (KeyError, ValueError, TypeError):
            continue
    return out


def tw_symbols(root: Path) -> list[str]:
    """Taiwan listings the monthly-revenue collector must follow: pool members plus the Taiwan names waiting for a complete U4 basis (their history only grows if they are collected)."""
    pool = load(root)
    if pool is None:
        return []
    names = [str(m["symbol"]).upper() for m in pool["members"]] + [str(s).upper() for s in pool.get("waiting_tw", [])]
    return list(dict.fromkeys(s for s in names if s.endswith((".TW", ".TWO"))))


def global_symbols(root: Path) -> list[str]:
    """All non-US global symbols in the active pool plus waiting global/TW queues (for fundamentals and price bar collection)."""
    pool = load(root)
    if pool is None:
        return [s for s in symbols(root) if "." in s]
    names = (
        [str(m["symbol"]).upper() for m in sorted(pool["members"], key=lambda m: m["rank"])]
        + [str(s).upper() for s in pool.get("waiting_global", [])]
        + [str(s).upper() for s in pool.get("waiting_tw", [])]
    )
    return list(dict.fromkeys(s for s in names if "." in s))
