#!/usr/bin/env python3
from __future__ import annotations; import argparse, hashlib, json, os, re, sys; from datetime import datetime, timezone; from pathlib import Path; from typing import Callable
import core_primitives as cp, ranking_write_policy as policy, v342_cadence as cadence; ENV, _FORMAT = "V342_CLOCK_UTC", re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z\Z")
def _clock_now() -> datetime:
    if (raw := os.environ.get(ENV)) is None: return datetime.now(timezone.utc)
    if not _FORMAT.match(raw): raise ValueError("V342_CLOCK_OVERRIDE_INVALID")
    return datetime.fromisoformat(raw[:-1] + "+00:00")
class _Clock: ENV = ENV; now = staticmethod(_clock_now)
clock = _Clock; now = _clock_now; LEDGER_SCHEMA, ENABLE_SCHEMA = "V342_UTC_DAY_PUT_LEDGER_V1", "V342_PUBLICATION_ENABLE_V1"; DAY_CAP, DAY_LIMIT, LEGACY_CAPS = cadence.PUT_LEDGER_CAP, cadence.PUT_DAILY_LIMIT, frozenset({240}); STATE_DIRNAME, LEDGER_NAME, ENABLE_NAME, MAX_BYTES = "V342State", "put-ledger.json", "publication-enabled.json", 1024
class LedgerDenied(ValueError): pass
_req = lambda ok, msg, cls=LedgerDenied: cp.req(ok, msg, cls); state_dir, ledger_path, enable_path, _day, _lock, _root_digest = (lambda root: Path(root).resolve().parent / STATE_DIRNAME), (lambda root: state_dir(root) / LEDGER_NAME), (lambda root: state_dir(root) / ENABLE_NAME), (lambda now: cadence.utc(now).strftime("%Y-%m-%d")), (lambda path: policy._locked(path.with_name(path.name + ".lock"))), (lambda root: hashlib.sha256(os.path.normcase(str(Path(root).resolve())).encode("utf-8")).hexdigest())
def _pairs(items):
    out = {}
    for k, v in items: _req(k not in out, "PUT_LEDGER_INVALID"); out[k] = v
    return out
_write_raw_atomic = lambda path, raw: (policy._safe_path(path), cp.atomic_write_bytes(path, raw, fsync_dir=False))[1]; _write = lambda path, doc: _write_raw_atomic(path, json.dumps(doc, sort_keys=True, separators=(",", ":")).encode("ascii"))
def _parse_ledger_raw(raw: bytes) -> dict:
    _req(len(raw) <= MAX_BYTES, "PUT_LEDGER_INVALID")
    try: doc = json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs); _req(isinstance(doc, dict) and set(doc) == {"schema", "utc_day", "used", "cap"} and doc["schema"] == LEDGER_SCHEMA and isinstance(doc["utc_day"], str) and type(doc["used"]) is int and type(doc["cap"]) is int, "", ValueError); cap = doc["cap"]; _req((cap == DAY_CAP or (cap in LEGACY_CAPS and cap < DAY_CAP)) and 0 <= doc["used"] <= cap and datetime.strptime(doc["utc_day"], "%Y-%m-%d").strftime("%Y-%m-%d") == doc["utc_day"], "", ValueError); return doc
    except (ValueError, TypeError, UnicodeError): raise LedgerDenied("PUT_LEDGER_INVALID") from None
def _read_checked(path: Path) -> tuple[bytes, dict]:
    policy._safe_path(path)
    try:
        with path.open("rb") as s: raw = s.read(MAX_BYTES + 1)
    except FileNotFoundError: raise LedgerDenied("PUT_LEDGER_MISSING") from None
    return raw, _parse_ledger_raw(raw)
def _migrate_cap_once(path: Path, raw: bytes, doc: dict) -> dict: backup = path.with_name(f"{path.name}.cap-{doc['cap']}.{doc['utc_day']}.bak"); policy._safe_path(backup); _write_raw_atomic(backup, raw); migrated = {"schema": LEDGER_SCHEMA, "utc_day": doc["utc_day"], "used": doc["used"], "cap": DAY_CAP}; _write(path, migrated); return migrated
def _load(path: Path, now: datetime, *, locked: bool = False) -> dict:
    raw, doc = _read_checked(path); today = _day(now); _req(doc["utc_day"] <= today, "PUT_LEDGER_CLOCK_REGRESSION")
    if doc["cap"] != DAY_CAP:
        if locked: doc = _migrate_cap_once(path, raw, doc)
        else:
            with _lock(path):
                raw2, doc = _read_checked(path); _req(doc["utc_day"] <= today, "PUT_LEDGER_CLOCK_REGRESSION")
                if doc["cap"] != DAY_CAP: doc = _migrate_cap_once(path, raw2, doc)
    return {"schema": LEDGER_SCHEMA, "utc_day": today, "used": 0, "cap": DAY_CAP} if doc["utc_day"] < today else doc
def peek(path: Path, now: datetime) -> dict: _, doc = _read_checked(Path(path)); today = _day(now); _req(doc["utc_day"] <= today, "PUT_LEDGER_CLOCK_REGRESSION"); return {"schema": LEDGER_SCHEMA, "utc_day": today, "used": 0, "cap": doc["cap"]} if doc["utc_day"] < today else doc
read = lambda path, now: _load(Path(path), now)
def reserve(path: Path, now: datetime) -> bool:
    path = Path(path)
    try:
        with _lock(path):
            doc = _load(path, now, locked=True)
            if doc["used"] + 1 > DAY_LIMIT: return False
            doc["used"] += 1; _write(path, doc); return True
    except (OSError, ValueError, UnicodeError): return False
def init(path: Path, now: datetime, seed_used: int = 0) -> str:
    path = Path(path); _req(type(seed_used) is int and 0 <= seed_used <= DAY_CAP, "PUT_LEDGER_INVALID"); policy._safe_path(path); path.parent.mkdir(parents=True, exist_ok=True)
    with _lock(path):
        if path.exists(): _load(path, now, locked=True); return "EXISTS"
        _write(path, {"schema": LEDGER_SCHEMA, "utc_day": _day(now), "used": seed_used, "cap": DAY_CAP}); return "CREATED"
cadence_seed = lambda root, now: min(int(cadence.read_state(Path(root) / "data/v342-publication/cadence-state.json", now)["reserved_tries"]), DAY_CAP)
def enabled(root: Path) -> bool:
    path = enable_path(root)
    try:
        policy._safe_path(path)
        with path.open("rb") as s: raw = s.read(MAX_BYTES + 1)
        return len(raw) <= MAX_BYTES and isinstance(doc := json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs), dict) and set(doc) == {"schema", "runtime_root_sha256"} and doc["schema"] == ENABLE_SCHEMA and doc["runtime_root_sha256"] == _root_digest(root)
    except (OSError, ValueError, UnicodeError): return False
enable, disable = (lambda root, now: (_load(ledger_path(root), now), _write(enable_path(root), {"schema": ENABLE_SCHEMA, "runtime_root_sha256": _root_digest(root)}))[1]), (lambda root: enable_path(root).unlink(missing_ok=True))
class PutGate:
    def __init__(self, root: Path, now_fn: Callable[[], datetime] = _clock_now): self.root, self.now = Path(root), now_fn
    def permit(self) -> bool: return enabled(self.root) and reserve(ledger_path(self.root), self.now())
def main(argv=None) -> int:
    p = argparse.ArgumentParser(); p.add_argument("command", choices=["init", "enable", "disable", "status"]); p.add_argument("--runtime-root", type=Path, required=True); args = p.parse_args(argv); root = args.runtime_root.resolve()
    try:
        _req((root / "scripts/v342_put_ledger.py").is_file(), "V342_ROOT_INVALID"); now = clock.now()
        if args.command == "init": print("V342_PUT_LEDGER " + init(ledger_path(root), now, cadence_seed(root, now)))
        elif args.command == "enable": enable(root, now); print("V342_PUBLICATION_ENABLED")
        elif args.command == "disable": disable(root); print("V342_PUBLICATION_DISABLED")
        else: doc = peek(ledger_path(root), now); print(json.dumps({"enabled": enabled(root), "utc_day": doc["utc_day"], "used": doc["used"], "cap": doc["cap"], "limit": DAY_LIMIT, "cap_state": "CURRENT" if doc["cap"] == DAY_CAP else "LEGACY_CAP"}, sort_keys=True))
        return 0
    except (LedgerDenied, cadence.CadenceDenied, OSError, ValueError) as err: print(str(err) if isinstance(err, LedgerDenied) else "V342_PUT_LEDGER_FAILED", file=sys.stderr); return 1
if __name__ == "__main__": sys.exit(main())
