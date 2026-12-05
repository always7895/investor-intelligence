#!/usr/bin/env python3
from __future__ import annotations; import json; from datetime import date, timedelta; from pathlib import Path; from typing import Any; POOL_REL, LAYERS_REL = Path("data") / "cache" / "active_pool.json", Path("config") / "bottleneck-layers-v3.json"
def _rj(path: Path, default: Any = None) -> Any:
    try: return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError): return default
load = lambda root: doc if isinstance(doc := _rj(Path(root) / POOL_REL), dict) and isinstance(doc.get("members"), list) and doc["members"] else None; _static = lambda root, layers_path=None: _rj(layers_path or Path(root) / LAYERS_REL, {"layers": []}); symbols = lambda root, layers_path=None: list(dict.fromkeys(str(c["symbol"]).strip().upper() for lay in _static(root, layers_path).get("layers", []) for c in lay.get("capturers", []))) if (pool := load(root)) is None else [str(m["symbol"]).upper() for m in sorted(pool["members"], key=lambda m: m["rank"])]; layers_doc = lambda root, layers_path=None: apply_pool(root, _static(root, layers_path))
def apply_pool(root: Path, static: dict[str, Any]) -> dict[str, Any]:
    if (pool := load(root)) is None: return static
    where, layers, ordered_rows = {str(c["symbol"]).upper(): (lay, c) for lay in static.get("layers", []) for c in lay.get("capturers", [])}, {}, sorted(pool["members"], key=lambda m: m["rank"]); seen_syms = {str(m["symbol"]).upper() for m in ordered_rows}
    for res in pool.get("sec_core_reserve") or ():
        if (sym_r := str(res.get("symbol") or "").upper()) and sym_r not in seen_syms and len(ordered_rows) < 60: ordered_rows.append(res); seen_syms.add(sym_r)
    for member in ordered_rows:
        sym = str(member["symbol"]).upper()
        if sym in where: lay, cap = where[sym]; layers.setdefault(lay["id"], {**{k: v for k, v in lay.items() if k != "capturers"}, "capturers": []})["capturers"].append(cap)
        else: lid = f"sic-{member.get('sic') or 'other'}"; layers.setdefault(lid, {"id": lid, "name_zh": member.get("industry") or "其他產業", "chain": "pool", "chain_rank": 7, "leopold_constraint": "", "leopold_constraint_zh": "", "filing_terms": [], "capturers": []})["capturers"].append({"symbol": sym, "role": "dynamic pool member", "role_zh": "動態觀察池成員", "source_url": None, "source_date": None})
    return {**{k: v for k, v in static.items() if k != "layers"}, "layers": list(layers.values())}
def evicted(root: Path, today: date) -> dict[str, dict[str, Any]]:
    pool = load(root); keep, out = int((pool or {}).get("evicted_keep_days") or 14), {}
    for row in (pool or {}).get("evicted", []):
        try:
            if today - date.fromisoformat(row["evicted_on"]) <= timedelta(days=keep): out[str(row["symbol"]).upper()] = row
        except (KeyError, ValueError, TypeError): continue
    return out
tw_symbols = lambda root: [] if (pool := load(root)) is None else list(dict.fromkeys(s for s in [str(m["symbol"]).upper() for m in pool["members"]] + [str(s).upper() for s in pool.get("waiting_tw", [])] if s.endswith((".TW", ".TWO")))); global_symbols = lambda root: [s for s in symbols(root) if "." in s] if (pool := load(root)) is None else list(dict.fromkeys(s for s in [str(m["symbol"]).upper() for m in sorted(pool["members"], key=lambda m: m["rank"])] + [str(s).upper() for s in pool.get("waiting_global", [])] + [str(s).upper() for s in pool.get("waiting_tw", [])] if "." in s))
