#!/usr/bin/env python3
"""Rollback of durable state to what an older runtime can read. Run by tools/golive/v342.ps1 Do-Rollback."""
from __future__ import annotations
import argparse, importlib.util, json, os, sys, tempfile
from datetime import datetime, timezone
from pathlib import Path
LEDGER_SCHEMA, CADENCE_SCHEMA, V344_CAP, V345_CAP, MAX_BYTES, UTC_SLOTS = "V342_UTC_DAY_PUT_LEDGER_V1", "V342_SEC_CADENCE_V1", 240, 600, 1024, (1, 9, 17)
V344_TRIES_PER_SLOT, V345_TRIES_PER_SLOT, V346_TRIES_PER_SLOT, V351_TRIES_PER_SLOT, V342_TRIES_PER_SLOT, V358_TRIES_PER_SLOT = 60, 66, 93, 96, 48, 102
KNOWN_TRIES_PER_SLOT = (V344_TRIES_PER_SLOT, V345_TRIES_PER_SLOT, V346_TRIES_PER_SLOT, V351_TRIES_PER_SLOT, V358_TRIES_PER_SLOT)
def _load_policy(scripts_dir: Path): sys.path.insert(0, str(Path(scripts_dir).resolve())); import ranking_write_policy as policy; return policy
def _write_atomic(policy, path: Path, raw: bytes) -> None:
    policy._safe_path(path); path.parent.mkdir(parents=True, exist_ok=True); temp = None
    try:
        with tempfile.NamedTemporaryFile(mode="wb", dir=str(path.parent), prefix=path.name + ".", suffix=".tmp", delete=False) as s: temp = s.name; s.write(raw); s.flush(); os.fsync(s.fileno())
        os.replace(temp, str(path)); temp = None
    finally:
        if temp is not None:
            try: os.unlink(temp)
            except FileNotFoundError: pass
def _pairs(items):
    out = {}
    for k, v in items:
        if k in out: raise ValueError("DUPLICATE_KEY")
        out[k] = v
    return out
def downgrade_ledger(policy, path: Path) -> str:
    path = Path(path); policy._safe_path(path)
    if not path.exists(): return "ABSENT"
    with policy._locked(path.with_name(path.name + ".lock")):
        with path.open("rb") as s: raw = s.read(MAX_BYTES + 1)
        try:
            if len(raw) > MAX_BYTES: raise ValueError()
            doc = json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs)
            if (not isinstance(doc, dict) or set(doc) != {"schema", "utc_day", "used", "cap"} or doc["schema"] != LEDGER_SCHEMA or not isinstance(doc["utc_day"], str) or type(doc["used"]) is not int or type(doc["cap"]) is not int or doc["cap"] not in (V344_CAP, V345_CAP) or not 0 <= doc["used"] <= doc["cap"] or datetime.strptime(doc["utc_day"], "%Y-%m-%d").strftime("%Y-%m-%d") != doc["utc_day"]): raise ValueError()
        except (ValueError, TypeError, UnicodeError): return "INVALID"
        if doc["cap"] == V344_CAP: return "ALREADY_LEGACY"
        _write_atomic(policy, path.with_name(f"{path.name}.cap-{doc['cap']}.{doc['utc_day']}.bak"), raw)
        _write_atomic(policy, path, json.dumps({"schema": LEDGER_SCHEMA, "utc_day": doc["utc_day"], "used": min(doc["used"], V344_CAP), "cap": V344_CAP}, sort_keys=True, separators=(",", ":")).encode("ascii")); return "DOWNGRADED"
def normalize_cadence(policy, path: Path, now: datetime, per_slot: int = V344_TRIES_PER_SLOT) -> str:
    path = Path(path); policy._safe_path(path)
    if not path.exists(): return "ABSENT"
    today = now.astimezone(timezone.utc).strftime("%Y-%m-%d")
    with policy._locked(path.with_name(path.name + ".lock")):
        try:
            if path.stat().st_size > 2048: raise ValueError()
            state = json.loads(path.read_text(encoding="utf-8"))
            if (not isinstance(state, dict) or set(state) != {"schema", "utc_day", "scheduled_slots", "recovery_count", "reserved_tries"} or state["schema"] != CADENCE_SCHEMA or not isinstance(state["utc_day"], str) or not isinstance(state["scheduled_slots"], list) or not all(type(i) is int and i in UTC_SLOTS for i in state["scheduled_slots"]) or type(state["recovery_count"]) is not int or type(state["reserved_tries"]) is not int): raise ValueError()
        except (OSError, ValueError, TypeError, KeyError, UnicodeError): return "INVALID"
        if state["utc_day"] != today: return "UNCHANGED"
        spent = len(state["scheduled_slots"]) + state["recovery_count"]
        if spent == 0 or state["reserved_tries"] not in tuple(spent * n for n in KNOWN_TRIES_PER_SLOT if n > per_slot): return "UNCHANGED"
        state["reserved_tries"] = spent * per_slot; _write_atomic(policy, path, json.dumps(state, sort_keys=True, separators=(",", ":")).encode("utf-8")); return "REWRITTEN"
def target_runtime(scripts: Path):
    ledger_py, cadence_py = Path(scripts) / "v342_put_ledger.py", Path(scripts) / "v342_cadence.py"; keeps = ledger_py.is_file() and "LEGACY_CAPS" in ledger_py.read_text(encoding="utf-8")
    if not cadence_py.is_file(): return keeps, V344_TRIES_PER_SLOT
    sys.path.insert(0, str(Path(scripts).resolve())); spec = importlib.util.spec_from_file_location("restored_v342_cadence", cadence_py); module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module); per_slot = module.PUTS_PER_CYCLE
    if type(per_slot) is not int or not V342_TRIES_PER_SLOT <= per_slot <= V358_TRIES_PER_SLOT: raise ValueError("TARGET_CYCLE_UNKNOWN")
    return keeps, per_slot
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(); ap.add_argument("command", choices=["rollback-state"]); ap.add_argument("--runtime-root", type=Path, required=True); ap.add_argument("--scripts-dir", type=Path, default=None); ap.add_argument("--target-scripts-dir", type=Path, default=None)
    args = ap.parse_args(argv); root = args.runtime_root.resolve(); scripts = args.scripts_dir if args.scripts_dir is not None else root / "scripts"
    try:
        policy = _load_policy(scripts); keeps, per_slot = target_runtime(args.target_scripts_dir) if args.target_scripts_dir else (False, V344_TRIES_PER_SLOT)
        ledger = "KEPT_CAP600" if keeps else downgrade_ledger(policy, root.parent / "V342State/put-ledger.json"); cadence = normalize_cadence(policy, root / "data/v342-publication/cadence-state.json", datetime.now(timezone.utc), per_slot)
    except (OSError, ValueError, ImportError, AttributeError, AssertionError): print("V342_ROLLBACK_STATE_FAILED", file=sys.stderr); return 1
    print(json.dumps({"ledger": ledger, "cadence": cadence}, sort_keys=True)); return 0
if __name__ == "__main__": sys.exit(main())
