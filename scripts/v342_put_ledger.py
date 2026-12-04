#!/usr/bin/env python3
"""v3.4.2 unsigned-publication safety: UTC-day PUT ledger and the enable file."""
from __future__ import annotations

import argparse, hashlib, json, os, sys
from datetime import datetime
from pathlib import Path
from typing import Callable
import ranking_write_policy as policy, v342_cadence as cadence, v342_clock as clock
from core_primitives import atomic_write_bytes

LEDGER_SCHEMA, ENABLE_SCHEMA = "V342_UTC_DAY_PUT_LEDGER_V1", "V342_PUBLICATION_ENABLE_V1"
DAY_CAP, DAY_LIMIT, LEGACY_CAPS = cadence.PUT_LEDGER_CAP, cadence.PUT_DAILY_LIMIT, frozenset({240})
STATE_DIRNAME, LEDGER_NAME, ENABLE_NAME, MAX_BYTES = "V342State", "put-ledger.json", "publication-enabled.json", 1024

class LedgerDenied(ValueError): pass

def state_dir(root: Path) -> Path: return Path(root).resolve().parent / STATE_DIRNAME
def ledger_path(root: Path) -> Path: return state_dir(root) / LEDGER_NAME
def enable_path(root: Path) -> Path: return state_dir(root) / ENABLE_NAME
def _day(now: datetime) -> str: return cadence.utc(now).strftime("%Y-%m-%d")
def _lock(path: Path): return policy._locked(path.with_name(path.name + ".lock"))
def _root_digest(root: Path) -> str: return hashlib.sha256(os.path.normcase(str(Path(root).resolve())).encode("utf-8")).hexdigest()

def _pairs(items):
    out = {}
    for k, v in items:
        if k in out: raise LedgerDenied("PUT_LEDGER_INVALID")
        out[k] = v
    return out

def _write_raw_atomic(path: Path, raw: bytes) -> None:
    policy._safe_path(path); atomic_write_bytes(path, raw, fsync_dir=False)

def _write(path: Path, doc: dict) -> None:
    _write_raw_atomic(path, json.dumps(doc, sort_keys=True, separators=(",", ":")).encode("ascii"))

def _parse_ledger_raw(raw: bytes) -> dict:
    if len(raw) > MAX_BYTES: raise LedgerDenied("PUT_LEDGER_INVALID")
    try:
        doc = json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs)
        if not isinstance(doc, dict) or set(doc) != {"schema", "utc_day", "used", "cap"} or doc["schema"] != LEDGER_SCHEMA or not isinstance(doc["utc_day"], str) or type(doc["used"]) is not int or type(doc["cap"]) is not int:
            raise ValueError()
        cap = doc["cap"]
        if not (cap == DAY_CAP or (cap in LEGACY_CAPS and cap < DAY_CAP)) or not 0 <= doc["used"] <= cap or datetime.strptime(doc["utc_day"], "%Y-%m-%d").strftime("%Y-%m-%d") != doc["utc_day"]:
            raise ValueError()
        return doc
    except (ValueError, TypeError, UnicodeError): raise LedgerDenied("PUT_LEDGER_INVALID") from None

def _read_checked(path: Path) -> tuple[bytes, dict]:
    policy._safe_path(path)
    try:
        with path.open("rb") as s: raw = s.read(MAX_BYTES + 1)
    except FileNotFoundError: raise LedgerDenied("PUT_LEDGER_MISSING") from None
    return raw, _parse_ledger_raw(raw)

def _migrate_cap_once(path: Path, raw: bytes, doc: dict) -> dict:
    backup = path.with_name(f"{path.name}.cap-{doc['cap']}.{doc['utc_day']}.bak")
    policy._safe_path(backup); _write_raw_atomic(backup, raw)
    migrated = {"schema": LEDGER_SCHEMA, "utc_day": doc["utc_day"], "used": doc["used"], "cap": DAY_CAP}
    _write(path, migrated); return migrated

def _load(path: Path, now: datetime, *, locked: bool = False) -> dict:
    raw, doc = _read_checked(path); today = _day(now)
    if doc["utc_day"] > today: raise LedgerDenied("PUT_LEDGER_CLOCK_REGRESSION")
    if doc["cap"] != DAY_CAP:
        if locked: doc = _migrate_cap_once(path, raw, doc)
        else:
            with _lock(path):
                raw2, doc = _read_checked(path)
                if doc["utc_day"] > today: raise LedgerDenied("PUT_LEDGER_CLOCK_REGRESSION")
                if doc["cap"] != DAY_CAP: doc = _migrate_cap_once(path, raw2, doc)
    return {"schema": LEDGER_SCHEMA, "utc_day": today, "used": 0, "cap": DAY_CAP} if doc["utc_day"] < today else doc

def peek(path: Path, now: datetime) -> dict:
    _, doc = _read_checked(Path(path)); today = _day(now)
    if doc["utc_day"] > today: raise LedgerDenied("PUT_LEDGER_CLOCK_REGRESSION")
    return {"schema": LEDGER_SCHEMA, "utc_day": today, "used": 0, "cap": doc["cap"]} if doc["utc_day"] < today else doc

def read(path: Path, now: datetime) -> dict: return _load(Path(path), now)

def reserve(path: Path, now: datetime) -> bool:
    path = Path(path)
    try:
        with _lock(path):
            doc = _load(path, now, locked=True)
            if doc["used"] + 1 > DAY_LIMIT: return False
            doc["used"] += 1; _write(path, doc); return True
    except (OSError, ValueError, UnicodeError): return False

def init(path: Path, now: datetime, seed_used: int = 0) -> str:
    path = Path(path)
    if type(seed_used) is not int or not 0 <= seed_used <= DAY_CAP: raise LedgerDenied("PUT_LEDGER_INVALID")
    policy._safe_path(path); path.parent.mkdir(parents=True, exist_ok=True)
    with _lock(path):
        if path.exists(): _load(path, now, locked=True); return "EXISTS"
        _write(path, {"schema": LEDGER_SCHEMA, "utc_day": _day(now), "used": seed_used, "cap": DAY_CAP}); return "CREATED"

def cadence_seed(root: Path, now: datetime) -> int:
    return min(int(cadence.read_state(Path(root) / "data/v342-publication/cadence-state.json", now)["reserved_tries"]), DAY_CAP)

def enabled(root: Path) -> bool:
    path = enable_path(root)
    try:
        policy._safe_path(path)
        with path.open("rb") as s: raw = s.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES: return False
        doc = json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs)
        return isinstance(doc, dict) and set(doc) == {"schema", "runtime_root_sha256"} and doc["schema"] == ENABLE_SCHEMA and doc["runtime_root_sha256"] == _root_digest(root)
    except (OSError, ValueError, UnicodeError): return False

def enable(root: Path, now: datetime) -> None:
    _load(ledger_path(root), now); _write(enable_path(root), {"schema": ENABLE_SCHEMA, "runtime_root_sha256": _root_digest(root)})

def disable(root: Path) -> None: enable_path(root).unlink(missing_ok=True)

class PutGate:
    def __init__(self, root: Path, now_fn: Callable[[], datetime] = clock.now): self.root, self.now = Path(root), now_fn
    def permit(self) -> bool: return enabled(self.root) and reserve(ledger_path(self.root), self.now())

def main(argv=None) -> int:
    p = argparse.ArgumentParser(); p.add_argument("command", choices=["init", "enable", "disable", "status"]); p.add_argument("--runtime-root", type=Path, required=True)
    args = p.parse_args(argv); root = args.runtime_root.resolve()
    try:
        if not (root / "scripts/v342_put_ledger.py").is_file(): raise LedgerDenied("V342_ROOT_INVALID")
        now = clock.now()
        if args.command == "init": print("V342_PUT_LEDGER " + init(ledger_path(root), now, cadence_seed(root, now)))
        elif args.command == "enable": enable(root, now); print("V342_PUBLICATION_ENABLED")
        elif args.command == "disable": disable(root); print("V342_PUBLICATION_DISABLED")
        else:
            doc = peek(ledger_path(root), now)
            print(json.dumps({"enabled": enabled(root), "utc_day": doc["utc_day"], "used": doc["used"], "cap": doc["cap"], "limit": DAY_LIMIT,
                              "cap_state": "CURRENT" if doc["cap"] == DAY_CAP else "LEGACY_CAP"}, sort_keys=True))
        return 0
    except (LedgerDenied, cadence.CadenceDenied, OSError, ValueError) as err:
        print(str(err) if isinstance(err, LedgerDenied) else "V342_PUT_LEDGER_FAILED", file=sys.stderr); return 1

if __name__ == "__main__": sys.exit(main())
