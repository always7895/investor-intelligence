#!/usr/bin/env python3
from __future__ import annotations
import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any
POOL_REL, LAYERS_REL = Path("data") / "cache" / "active_pool.json", Path("config") / "bottleneck-layers-v3.json"
def load(root: Path) -> dict[str, Any] | None:
    try: doc = json.loads((Path(root) / POOL_REL).read_text(encoding="utf-8"))
    except (OSError, ValueError): return None
    return doc if isinstance(doc, dict) and isinstance(doc.get("members"), list) and doc["members"] else None
def _static(root: Path, layers_path: Path | None = None) -> dict[str, Any]:
    try: return json.loads((layers_path or Path(root) / LAYERS_REL).read_text(encoding="utf-8"))
    except (OSError, ValueError): return {"layers": []}
def symbols(root: Path, layers_path: Path | None = None) -> list[str]: return list(dict.fromkeys((str(c['symbol']).strip().upper() for lay in _static(root, layers_path).get('layers', []) for c in lay.get('capturers', [])))) if (pool := load(root)) is None else [str(m['symbol']).upper() for m in sorted(pool['members'], key=lambda m: m['rank'])]
layers_doc = lambda root, layers_path=None: apply_pool(root, _static(root, layers_path))
def apply_pool(root: Path, static: dict[str, Any]) -> dict[str, Any]:
    if (pool := load(root)) is None: return static
    where = {str(c["symbol"]).upper(): (lay, c) for lay in static.get("layers", []) for c in lay.get("capturers", [])}; layers: dict[str, dict[str, Any]] = {}; ordered_rows: list[dict[str, Any]] = sorted(pool["members"], key=lambda m: m["rank"]); seen_syms = {str(m["symbol"]).upper() for m in ordered_rows}
    for res in pool.get("sec_core_reserve") or ():
        if (sym_r := str(res.get("symbol") or "").upper()) and sym_r not in seen_syms and len(ordered_rows) < 60: ordered_rows.append(res); seen_syms.add(sym_r)
    for member in ordered_rows:
        sym = str(member["symbol"]).upper()
        if sym in where: lay, cap = where[sym]; layers.setdefault(lay["id"], {**{k: v for k, v in lay.items() if k != "capturers"}, "capturers": []})["capturers"].append(cap)
        else:
            lid = f"sic-{member.get('sic') or 'other'}"; layers.setdefault(lid, {"id": lid, "name_zh": member.get("industry") or "其他產業", "chain": "pool", "chain_rank": 7, "leopold_constraint": "", "leopold_constraint_zh": "", "filing_terms": [], "capturers": []})["capturers"].append({"symbol": sym, "role": "dynamic pool member", "role_zh": "動態觀察池成員", "source_url": None, "source_date": None})
    return {**{k: v for k, v in static.items() if k != "layers"}, "layers": list(layers.values())}
def evicted(root: Path, today: date) -> dict[str, dict[str, Any]]:
    pool = load(root); keep = int((pool or {}).get("evicted_keep_days") or 14); out: dict[str, dict[str, Any]] = {}
    for row in (pool or {}).get("evicted", []):
        try:
            if today - date.fromisoformat(row["evicted_on"]) <= timedelta(days=keep): out[str(row["symbol"]).upper()] = row
        except (KeyError, ValueError, TypeError): continue
    return out
def tw_symbols(root: Path) -> list[str]: return [] if (pool := load(root)) is None else list(dict.fromkeys((s for s in [str(m['symbol']).upper() for m in pool['members']] + [str(s).upper() for s in pool.get('waiting_tw', [])] if s.endswith(('.TW', '.TWO')))))
def global_symbols(root: Path) -> list[str]:
    if (pool := load(root)) is None: return [s for s in symbols(root) if "." in s]
    names = [str(m["symbol"]).upper() for m in sorted(pool["members"], key=lambda m: m["rank"])] + [str(s).upper() for s in pool.get("waiting_global", [])] + [str(s).upper() for s in pool.get("waiting_tw", [])]; return list(dict.fromkeys(s for s in names if "." in s))
