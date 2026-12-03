#!/usr/bin/env python3
"""Rollback of the v3.4.5 durable state to what v3.4.4 (f6463c5) can read. Run by tools/golive/v342.ps1 Do-Rollback.

Self-contained on purpose: the restored runtime is the OLD one and does not know these commands. It only needs the stable
ranking_write_policy module (lock + safe path) from a scripts directory (the restored runtime, or the set-aside v3.4.5 copy).

  put-ledger.json  v3.4.5 may have migrated cap 240 -> 600 (v342_put_ledger._migrate_cap_once). v3.4.4 _load requires
                   cap == 240 and used <= 240, so the ledger is rewritten under ITS lock: cap 240, used = min(used, 240), same
                   utc_day, atomic write; the 600 file is kept as put-ledger.json.cap-600.<utc_day>.bak.
  cadence-state    v3.4.5 reserves 66 tries per slot (v3.4.6: 93, v3.5.1: 96, v3.5.8: 102); a runtime accepts only its own per-slot figure and the older ones
                   on the same UTC day. A same-day state reserved at a HIGHER figure than the restored runtime's own PUTS_PER_CYCLE is rewritten to
                   spent*<that figure> under the cadence lock (default 60 = v3.4.4); with --target-scripts-dir the figure is read from the restored
                   runtime's own v342_cadence.py, so a same-day v3.5.8 -> v3.5.7 rollback gets 96 instead of an unreadable 102.
                   Normally the file comes back byte-exact from the pre-install runtime backup and this finds nothing to do.
  --target-scripts-dir (optional) = the restored runtime's scripts: a target whose v342_put_ledger.py knows LEGACY_CAPS (v3.4.5+) reads cap 600, so the
                   ledger is kept (KEPT_CAP600); the cadence figure comes from its v342_cadence.py (missing file = 60).
Output: one JSON line {"ledger": ..., "cadence": ...}. Exit 0 ok, 1 could not write (rerun), never prints paths.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

LEDGER_SCHEMA = "V342_UTC_DAY_PUT_LEDGER_V1"
CADENCE_SCHEMA = "V342_SEC_CADENCE_V1"
V344_CAP = 240
V345_CAP = 600
MAX_BYTES = 1024
V344_TRIES_PER_SLOT = 60
V345_TRIES_PER_SLOT = 66
V346_TRIES_PER_SLOT = 93      # v3.4.6 adds the price shards
V351_TRIES_PER_SLOT = 96      # v3.5.1 adds the company-deep blob
V342_TRIES_PER_SLOT = 48
V358_TRIES_PER_SLOT = 102     # v3.5.8 reserves up to 3 company shards (cadence.PUTS_PER_CYCLE)
KNOWN_TRIES_PER_SLOT = (V344_TRIES_PER_SLOT, V345_TRIES_PER_SLOT, V346_TRIES_PER_SLOT, V351_TRIES_PER_SLOT, V358_TRIES_PER_SLOT)
UTC_SLOTS = (1, 9, 17)


def _load_policy(scripts_dir: Path):
    sys.path.insert(0, str(Path(scripts_dir).resolve()))
    import ranking_write_policy as policy  # noqa: PLC0415

    return policy


def _write_atomic(policy, path: Path, raw: bytes) -> None:
    policy._safe_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(mode="wb", dir=str(path.parent), prefix=path.name + ".",
                                         suffix=".tmp", delete=False) as stream:
            temp = stream.name
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, str(path))
        temp = None
    finally:
        if temp is not None:
            try:
                os.unlink(temp)
            except FileNotFoundError:
                pass


def _pairs(items):
    out = {}
    for key, value in items:
        if key in out:
            raise ValueError("DUPLICATE_KEY")
        out[key] = value
    return out


def downgrade_ledger(policy, path: Path) -> str:
    """ABSENT | INVALID (left untouched, v3.4.4 stays fail-closed) | ALREADY_LEGACY | DOWNGRADED."""
    path = Path(path)
    policy._safe_path(path)
    if not path.exists():
        return "ABSENT"
    with policy._locked(path.with_name(path.name + ".lock")):
        with path.open("rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
        try:
            if len(raw) > MAX_BYTES:
                raise ValueError()
            doc = json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs)
            if (not isinstance(doc, dict) or set(doc) != {"schema", "utc_day", "used", "cap"}
                    or doc["schema"] != LEDGER_SCHEMA or not isinstance(doc["utc_day"], str)
                    or type(doc["used"]) is not int or type(doc["cap"]) is not int
                    or doc["cap"] not in (V344_CAP, V345_CAP) or not 0 <= doc["used"] <= doc["cap"]):
                raise ValueError()
            if datetime.strptime(doc["utc_day"], "%Y-%m-%d").strftime("%Y-%m-%d") != doc["utc_day"]:
                raise ValueError()
        except (ValueError, TypeError, UnicodeError):
            return "INVALID"
        if doc["cap"] == V344_CAP:
            return "ALREADY_LEGACY"
        backup = path.with_name(f"{path.name}.cap-{doc['cap']}.{doc['utc_day']}.bak")
        _write_atomic(policy, backup, raw)
        legacy = {"schema": LEDGER_SCHEMA, "utc_day": doc["utc_day"], "used": min(doc["used"], V344_CAP), "cap": V344_CAP}
        _write_atomic(policy, path, json.dumps(legacy, sort_keys=True, separators=(",", ":")).encode("ascii"))
        return "DOWNGRADED"


def normalize_cadence(policy, path: Path, now: datetime, per_slot: int = V344_TRIES_PER_SLOT) -> str:
    """ABSENT | INVALID | UNCHANGED | REWRITTEN."""
    path = Path(path)
    policy._safe_path(path)
    if not path.exists():
        return "ABSENT"
    today = now.astimezone(timezone.utc).strftime("%Y-%m-%d")
    with policy._locked(path.with_name(path.name + ".lock")):
        try:
            if path.stat().st_size > 2048:
                raise ValueError()
            state = json.loads(path.read_text(encoding="utf-8"))
            if (not isinstance(state, dict)
                    or set(state) != {"schema", "utc_day", "scheduled_slots", "recovery_count", "reserved_tries"}
                    or state["schema"] != CADENCE_SCHEMA or not isinstance(state["utc_day"], str)
                    or not isinstance(state["scheduled_slots"], list)
                    or not all(type(i) is int and i in UTC_SLOTS for i in state["scheduled_slots"])
                    or type(state["recovery_count"]) is not int or type(state["reserved_tries"]) is not int):
                raise ValueError()
        except (OSError, ValueError, TypeError, KeyError, UnicodeError):
            return "INVALID"
        if state["utc_day"] != today:
            return "UNCHANGED"        # v3.4.4 only checks reserved_tries for the current UTC day
        spent = len(state["scheduled_slots"]) + state["recovery_count"]
        if spent == 0 or state["reserved_tries"] not in tuple(spent * n for n in KNOWN_TRIES_PER_SLOT if n > per_slot):
            return "UNCHANGED"        # already at or below what the restored runtime reads
        state["reserved_tries"] = spent * per_slot
        _write_atomic(policy, path, json.dumps(state, sort_keys=True, separators=(",", ":")).encode("utf-8"))
        return "REWRITTEN"


def target_runtime(scripts: Path):
    """(keeps_cap600, per_slot) of the restored runtime read from its own files; no file = the v3.4.4 shape (ledger 240, 60 per slot)."""
    ledger_py, cadence_py = Path(scripts) / "v342_put_ledger.py", Path(scripts) / "v342_cadence.py"
    keeps = ledger_py.is_file() and "LEGACY_CAPS" in ledger_py.read_text(encoding="utf-8")
    if not cadence_py.is_file():
        return keeps, V344_TRIES_PER_SLOT
    sys.path.insert(0, str(Path(scripts).resolve()))
    import importlib.util  # noqa: PLC0415

    spec = importlib.util.spec_from_file_location("restored_v342_cadence", cadence_py)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    per_slot = module.PUTS_PER_CYCLE
    if type(per_slot) is not int or not V342_TRIES_PER_SLOT <= per_slot <= V358_TRIES_PER_SLOT:
        raise ValueError("TARGET_CYCLE_UNKNOWN")
    return keeps, per_slot


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["rollback-state"])
    parser.add_argument("--runtime-root", type=Path, required=True)
    parser.add_argument("--scripts-dir", type=Path, default=None)
    parser.add_argument("--target-scripts-dir", type=Path, default=None)
    args = parser.parse_args(argv)
    root = args.runtime_root.resolve()
    scripts = args.scripts_dir if args.scripts_dir is not None else root / "scripts"
    try:
        policy = _load_policy(scripts)
        keeps, per_slot = target_runtime(args.target_scripts_dir) if args.target_scripts_dir else (False, V344_TRIES_PER_SLOT)
        ledger = "KEPT_CAP600" if keeps else downgrade_ledger(policy, root.parent / "V342State" / "put-ledger.json")
        cadence = normalize_cadence(policy, root / "data" / "v342-publication" / "cadence-state.json",
                                    datetime.now(timezone.utc), per_slot)
    except (OSError, ValueError, ImportError, AttributeError, AssertionError):
        print("V342_ROLLBACK_STATE_FAILED", file=sys.stderr)
        return 1
    print(json.dumps({"ledger": ledger, "cadence": cadence}, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
