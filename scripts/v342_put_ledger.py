#!/usr/bin/env python3
"""v3.4.2 unsigned-publication safety: UTC-day PUT ledger and the enable file.

Scheduled publication has no signed allowance. Its safety is (a) the cadence
ledger, (b) this durable UTC-day PUT ledger, reserved BEFORE every KV PUT launch
(an unknown outcome therefore stays counted; nothing is ever refunded), and
(c) an installer-written enable file checked at every run and at every PUT.

State lives in <install base>/V342State, a sibling of the runtime root, so a
runtime swap, rollback or reinstall never touches it. A missing, unreadable,
corrupt, oversized or future-dated ledger STOPS publication (zero PUTs): only
the installer's explicit `init` creates a ledger, and `init` never overwrites
an existing one. A ledger from an earlier UTC day rolls to zero at the first
reservation of the new day.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Callable

import ranking_write_policy as policy
import v342_cadence as cadence
import v342_clock as clock

LEDGER_SCHEMA = "V342_UTC_DAY_PUT_LEDGER_V1"
ENABLE_SCHEMA = "V342_PUBLICATION_ENABLE_V1"
DAY_CAP = cadence.PUT_LEDGER_CAP   # 600: single constant source from v342_cadence (recovery disabled)
DAY_LIMIT = cadence.PUT_DAILY_LIMIT   # 549: what reserve() enforces; the file keeps cap DAY_CAP (rollback compatibility)
LEGACY_CAPS = frozenset({240})     # known prior release caps migrated once to DAY_CAP on load
STATE_DIRNAME = "V342State"
LEDGER_NAME = "put-ledger.json"
ENABLE_NAME = "publication-enabled.json"
MAX_BYTES = 1024


class LedgerDenied(ValueError):
    pass


def state_dir(root: Path) -> Path:
    return Path(root).resolve().parent / STATE_DIRNAME


def ledger_path(root: Path) -> Path:
    return state_dir(root) / LEDGER_NAME


def enable_path(root: Path) -> Path:
    return state_dir(root) / ENABLE_NAME


def _day(now: datetime) -> str:
    return cadence.utc(now).strftime("%Y-%m-%d")


def _pairs(items):
    out = {}
    for key, value in items:
        if key in out:
            raise LedgerDenied("PUT_LEDGER_INVALID")
        out[key] = value
    return out


def _write_raw_atomic(path: Path, raw: bytes) -> None:
    policy._safe_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(mode="wb", dir=str(path.parent),
                                         prefix=path.name + ".", suffix=".tmp", delete=False) as stream:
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


def _parse_ledger_raw(raw: bytes) -> dict:
    if len(raw) > MAX_BYTES:
        raise LedgerDenied("PUT_LEDGER_INVALID")
    try:
        doc = json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs)
        if (not isinstance(doc, dict) or set(doc) != {"schema", "utc_day", "used", "cap"}
                or doc["schema"] != LEDGER_SCHEMA or not isinstance(doc["utc_day"], str)
                or type(doc["used"]) is not int or type(doc["cap"]) is not int):
            raise ValueError()
        cap = doc["cap"]
        cap_valid = cap == DAY_CAP or (cap in LEGACY_CAPS and cap < DAY_CAP)
        if not cap_valid or not 0 <= doc["used"] <= cap:
            raise ValueError()
        if datetime.strptime(doc["utc_day"], "%Y-%m-%d").strftime("%Y-%m-%d") != doc["utc_day"]:
            raise ValueError()
    except (ValueError, TypeError, UnicodeError):
        raise LedgerDenied("PUT_LEDGER_INVALID") from None
    return doc


def _migrate_cap_once(path: Path, raw: bytes, doc: dict) -> dict:
    """Back up the old ledger file next to `path` and atomically rewrite `cap` to DAY_CAP."""
    old_cap = doc["cap"]
    # F9 (R1): the backup name carries the ledger day and is rewritten under the ledger lock, so a second migration
    # (for example after a rollback downgrade restored cap 240) never keeps a stale first backup.
    backup = path.with_name(f"{path.name}.cap-{old_cap}.{doc['utc_day']}.bak")
    policy._safe_path(backup)
    _write_raw_atomic(backup, raw)
    migrated = {"schema": LEDGER_SCHEMA, "utc_day": doc["utc_day"], "used": doc["used"], "cap": DAY_CAP}
    _write(path, migrated)
    return migrated


def _load(path: Path, now: datetime, *, locked: bool = False) -> dict:
    """Validated ledger for today. Missing/corrupt/future = LedgerDenied.

    Accepts a known older cap (e.g. 240 from v3.4.2-v3.4.4) and migrates the file
    to DAY_CAP once via atomic rewrite, leaving a backup next to the ledger file.
    """
    policy._safe_path(path)
    try:
        with path.open("rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
    except FileNotFoundError:
        raise LedgerDenied("PUT_LEDGER_MISSING") from None
    doc = _parse_ledger_raw(raw)
    today = _day(now)
    if doc["utc_day"] > today:
        raise LedgerDenied("PUT_LEDGER_CLOCK_REGRESSION")
    if doc["cap"] != DAY_CAP:
        if locked:
            doc = _migrate_cap_once(path, raw, doc)
        else:
            with _lock(path):
                with path.open("rb") as stream:
                    raw2 = stream.read(MAX_BYTES + 1)
                doc = _parse_ledger_raw(raw2)
                if doc["utc_day"] > today:
                    raise LedgerDenied("PUT_LEDGER_CLOCK_REGRESSION")
                if doc["cap"] != DAY_CAP:
                    doc = _migrate_cap_once(path, raw2, doc)
    if doc["utc_day"] < today:
        return {"schema": LEDGER_SCHEMA, "utc_day": today, "used": 0, "cap": DAY_CAP}
    return doc


def peek(path: Path, now: datetime) -> dict:
    """READ-ONLY view for `status`/Verify (F8 R1): never migrates, never writes. A legacy cap is reported as stored."""
    path = Path(path)
    policy._safe_path(path)
    try:
        with path.open("rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
    except FileNotFoundError:
        raise LedgerDenied("PUT_LEDGER_MISSING") from None
    doc = _parse_ledger_raw(raw)
    today = _day(now)
    if doc["utc_day"] > today:
        raise LedgerDenied("PUT_LEDGER_CLOCK_REGRESSION")
    if doc["utc_day"] < today:
        doc = {"schema": LEDGER_SCHEMA, "utc_day": today, "used": 0, "cap": doc["cap"]}
    return doc


def _write(path: Path, doc: dict) -> None:
    policy._safe_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="ascii", dir=str(path.parent),
                                         prefix=path.name + ".", suffix=".tmp", delete=False) as stream:
            temp = stream.name
            stream.write(json.dumps(doc, sort_keys=True, separators=(",", ":")))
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


def _lock(path: Path):
    return policy._locked(path.with_name(path.name + ".lock"))


def read(path: Path, now: datetime) -> dict:
    return _load(Path(path), now)


def reserve(path: Path, now: datetime) -> bool:
    """Reserve ONE PUT launch durably before it happens. False = no PUT allowed."""
    path = Path(path)
    try:
        with _lock(path):
            doc = _load(path, now, locked=True)
            if doc["used"] + 1 > DAY_LIMIT:
                return False
            doc["used"] += 1
            _write(path, doc)
            return True
    except (OSError, ValueError, UnicodeError):
        return False


def init(path: Path, now: datetime, seed_used: int = 0) -> str:
    """Installer-only. Create today's ledger if absent; never touch an existing one.

    seed_used lets a re-created ledger start at the already-reserved cadence
    tries of today, so deleting the file cannot hand back unused capacity.
    """
    path = Path(path)
    if type(seed_used) is not int or not 0 <= seed_used <= DAY_CAP:
        raise LedgerDenied("PUT_LEDGER_INVALID")
    policy._safe_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with _lock(path):
        if path.exists():
            _load(path, now, locked=True)  # an existing ledger must be valid; older caps migrate once
            return "EXISTS"
        _write(path, {"schema": LEDGER_SCHEMA, "utc_day": _day(now), "used": seed_used, "cap": DAY_CAP})
        return "CREATED"


def cadence_seed(root: Path, now: datetime) -> int:
    state = cadence.read_state(Path(root) / "data/v342-publication/cadence-state.json", now)
    return min(int(state["reserved_tries"]), DAY_CAP)


def _root_digest(root: Path) -> str:
    return hashlib.sha256(os.path.normcase(str(Path(root).resolve())).encode("utf-8")).hexdigest()


def enabled(root: Path) -> bool:
    """True only for an installer-written enable file bound to this runtime root."""
    path = enable_path(root)
    try:
        policy._safe_path(path)
        with path.open("rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            return False
        doc = json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs)
        return (isinstance(doc, dict) and set(doc) == {"schema", "runtime_root_sha256"}
                and doc["schema"] == ENABLE_SCHEMA and doc["runtime_root_sha256"] == _root_digest(root))
    except (OSError, ValueError, UnicodeError):
        return False


def enable(root: Path, now: datetime) -> None:
    """Refuses unless a valid ledger already exists (the installer inits first)."""
    _load(ledger_path(root), now)
    _write(enable_path(root), {"schema": ENABLE_SCHEMA, "runtime_root_sha256": _root_digest(root)})


def disable(root: Path) -> None:
    try:
        enable_path(root).unlink()
    except FileNotFoundError:
        pass


class PutGate:
    """Checked before EVERY KV PUT launch (including retries)."""

    def __init__(self, root: Path, now_fn: Callable[[], datetime] = clock.now):
        self.root = Path(root)
        self.now = now_fn

    def permit(self) -> bool:
        return enabled(self.root) and reserve(ledger_path(self.root), self.now())


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["init", "enable", "disable", "status"])
    parser.add_argument("--runtime-root", type=Path, required=True)
    args = parser.parse_args(argv)
    root = args.runtime_root.resolve()
    try:
        if not (root / "scripts/v342_put_ledger.py").is_file():
            raise LedgerDenied("V342_ROOT_INVALID")
        now = clock.now()
        if args.command == "init":
            print("V342_PUT_LEDGER " + init(ledger_path(root), now, cadence_seed(root, now)))
        elif args.command == "enable":
            enable(root, now)
            print("V342_PUBLICATION_ENABLED")
        elif args.command == "disable":
            disable(root)
            print("V342_PUBLICATION_DISABLED")
        else:
            doc = peek(ledger_path(root), now)      # read only: a legacy cap is reported, never migrated here
            print(json.dumps({"enabled": enabled(root), "utc_day": doc["utc_day"],
                              "used": doc["used"], "cap": doc["cap"], "limit": DAY_LIMIT,
                              "cap_state": "CURRENT" if doc["cap"] == DAY_CAP else "LEGACY_CAP"}, sort_keys=True))
        return 0
    except (LedgerDenied, cadence.CadenceDenied, OSError, ValueError) as error:
        code = str(error) if isinstance(error, LedgerDenied) else "V342_PUT_LEDGER_FAILED"
        print(code, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
