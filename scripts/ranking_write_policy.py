"""Independent ranking cadence and conservative UTC-day KV reservations."""
from __future__ import annotations

import json, os, re
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import core_primitives as cp

HEARTBEAT_SECONDS, _SYMBOL, _HEX64 = 21600, re.compile(r"[A-Z0-9][A-Z0-9.^=-]{0,15}\Z"), re.compile(r"[0-9a-f]{64}")

def _utc(now: datetime) -> datetime:
    if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None: raise ValueError("RANKING_CLOCK_INVALID")
    return now.astimezone(timezone.utc)

def _generated(doc: dict) -> datetime:
    val = doc.get("generated_at", doc.get("asof_utc"))
    if not isinstance(val, str): raise ValueError("RANKING_CLOCK_INVALID")
    try: return _utc(datetime.fromisoformat(val.replace("Z", "+00:00")))
    except ValueError: raise ValueError("RANKING_CLOCK_INVALID") from None

def ordered_rank_digest(doc: dict) -> str:
    """Commit only the 10-20 distinct ordered symbols, never scores or inputs."""
    rows = doc.get("top", doc.get("records", doc.get("ranked"))) if isinstance(doc, dict) else None
    if not isinstance(rows, list) or not 10 <= len(rows) <= 20: raise ValueError("RANKING_TOP_INVALID")
    syms = [r.get("symbol", r.get("ticker")) if isinstance(r, dict) else r for r in rows]
    if any(not isinstance(s, str) or not _SYMBOL.fullmatch(s) for s in syms) or len(set(syms)) != len(syms): raise ValueError("RANKING_TOP_INVALID")
    return cp.sha256_hex(json.dumps(syms, separators=(",", ":")).encode("ascii"))

def publication_due(previous: dict | None, candidate: dict, now: datetime) -> str:
    now, cur_d, cur_t = _utc(now), ordered_rank_digest(candidate), _generated(candidate)
    if cur_t > now: raise ValueError("RANKING_CLOCK_FUTURE")
    if previous is None: return "INITIAL"
    prev_d, prev_t = ordered_rank_digest(previous), _generated(previous)
    if prev_t > now or cur_t < prev_t: raise ValueError("RANKING_CLOCK_FUTURE")
    return "CHANGED" if cur_d != prev_d else ("HEARTBEAT" if (now - prev_t).total_seconds() >= HEARTBEAT_SECONDS else "NO_CHANGE")

def _safe_path(path: Path) -> None: cp.assert_no_reparse(path, check_file=True, err="RANKING_BUDGET_UNSAFE_PATH")

@contextmanager
def _locked(path: Path, *, create: bool = True):
    _safe_path(path)
    fd = os.open(str(path), (os.O_CREAT if create else 0) | os.O_RDWR | getattr(os, "O_BINARY", 0), 0o600); acquired = False
    try:
        if os.name == "nt":
            import msvcrt
            if create and os.fstat(fd).st_size == 0: os.write(fd, b"0")
            os.lseek(fd, 0, os.SEEK_SET); msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl; fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        acquired = True; yield
    finally:
        if acquired:
            if os.name == "nt": os.lseek(fd, 0, os.SEEK_SET); msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            else: fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)

def _read_bounded_json(path: Path, err_invalid: str, *, err_missing: str | None = None, err_dup: str | None = None) -> tuple[bytes, dict] | None:
    _safe_path(path)
    try: raw = cp.read_bounded_bytes(path, 4096, err=err_invalid)
    except FileNotFoundError:
        if err_missing is not None: raise ValueError(err_missing) from None
        return None
    try: return raw, json.loads(raw, object_pairs_hook=cp._no_dup_pairs)
    except ValueError as exc:
        if err_dup and str(exc).startswith("DUPLICATE_KEY:"): raise ValueError(err_dup) from None
        raise ValueError(err_invalid) from None

class DailyWriteBudget:
    """Durable reservation ledger. Construction and cadence reads never initialize it."""
    def __init__(self, path: Path, *, daily_limit: int = 1000, reserve: int = 600):
        if type(daily_limit) is not int or type(reserve) is not int or not 0 <= reserve <= daily_limit: raise ValueError("RANKING_BUDGET_LIMIT_INVALID")
        self.path, self.daily_limit, self.other_products_reserve, self.allowance, self._stopped_day = Path(path), daily_limit, reserve, daily_limit - reserve, None

    def _load(self, day: str) -> dict:
        got = _read_bounded_json(self.path, "RANKING_BUDGET_INVALID")
        if got is None: return {"schema": "ranking-kv-budget-v1", "day": day, "reserved": 0, "stopped": False}
        _, v = got
        if not isinstance(v, dict) or set(v) != {"schema", "day", "reserved", "stopped"} or v["schema"] != "ranking-kv-budget-v1" or not cp.canonical_day(v["day"]) or type(v["reserved"]) is not int or v["reserved"] < 0 or type(v["stopped"]) is not bool or v["day"] > day:
            raise ValueError("RANKING_BUDGET_INVALID")
        return {"schema": "ranking-kv-budget-v1", "day": day, "reserved": 0, "stopped": False} if v["day"] < day else v

    def _save(self, value: dict) -> None: cp.atomic_write_json(self.path, value, ensure_ascii=True, fsync_dir=True)

    def _with_state(self, day: str, fn, *, create: bool = True, make_parent: bool = False):
        _safe_path(self.path)
        if make_parent: self.path.parent.mkdir(parents=True, exist_ok=True)
        lock = self.path.with_name(self.path.name + ".lock"); _safe_path(lock)
        if not create and not lock.exists(): return fn(None)
        with _locked(lock, create=create): return fn(self._load(day))

    def can_reserve(self, count: int, now: datetime) -> bool:
        if type(count) is not int or count <= 0: raise ValueError("RANKING_BUDGET_COUNT_INVALID")
        day = _utc(now).date().isoformat()
        if self._stopped_day == day: return False
        try:
            return self._with_state(day, lambda v: (not self.path.exists() and count <= self.allowance) if v is None else (not v["stopped"] and v["reserved"] + count <= self.allowance), create=False)
        except (OSError, ValueError, UnicodeError): return False

    def reserve(self, count: int, now: datetime) -> bool:
        if type(count) is not int or count <= 0: raise ValueError("RANKING_BUDGET_COUNT_INVALID")
        day = _utc(now).date().isoformat()
        if self._stopped_day == day: return False
        def _apply(v):
            if v["stopped"] or v["reserved"] + count > self.allowance: return False
            v["reserved"] += count; self._save(v); return True
        try: return self._with_state(day, _apply, make_parent=True)
        except (OSError, ValueError, UnicodeError): return False

    def stop_until_reset(self, now: datetime) -> None:
        day = _utc(now).date().isoformat(); self._stopped_day = day
        def _stop(v): v["stopped"] = True; self._save(v)
        try: self._with_state(day, _stop, make_parent=True)
        except (OSError, ValueError, UnicodeError): pass

class DailyWriteReservation:
    def __init__(self, budget: DailyWriteBudget, count: int):
        if type(count) is not int or count <= 0: raise ValueError("RANKING_BUDGET_COUNT_INVALID")
        self.budget, self.remaining, self.reserved, self.day = budget, count, 0, None

    def authorize(self, now: datetime) -> bool:
        day = _utc(now).date().isoformat()
        if self.remaining <= 0 or (self.day is not None and day < self.day): return False
        if day == self.day: return True
        if not self.budget.reserve(self.remaining, now): return False
        self.day = day; self.reserved += self.remaining; return True

    def launch(self, now: datetime) -> bool:
        if not self.authorize(now): return False
        self.remaining -= 1; return True

    def retire(self, count: int) -> None:
        if type(count) is not int or not 0 <= count <= self.remaining: raise ValueError("RANKING_BUDGET_COUNT_INVALID")
        self.remaining -= count

class AccountPutCap:
    """Durable account-wide UTC PUT claims with independent anti-rollback witness."""
    HARD_LIMIT, FRIEND_RESERVE_PUTS, SCHEMA, WITNESS_SCHEMA = 950, 110, "g2-kv-put-cap-v1", "g2-kv-put-cap-witness-v1"

    def __init__(self, path: Path, reserve: int = 0):
        if type(reserve) is not int or not 0 <= reserve <= self.HARD_LIMIT: raise ValueError("ACCOUNT_PUT_RESERVE_INVALID")
        self.path, self.reserve = Path(path), reserve

    @property
    def limit(self) -> int: return self.HARD_LIMIT - self.reserve
    @property
    def witness_path(self) -> Path: return self.path.with_name(self.path.name + ".witness")

    def _read(self, day: str, *, virgin_lock: bool) -> dict:
        _safe_path(self.witness_path)
        got = _read_bounded_json(self.path, "ACCOUNT_PUT_COUNTER_INVALID", err_dup="ACCOUNT_PUT_COUNTER_DUPLICATE")
        if got is None:
            if virgin_lock and not self.witness_path.exists(): return {"schema": self.SCHEMA, "day": day, "baseline_u": 0, "puts": 0, "stopped": False}
            raise ValueError("ACCOUNT_PUT_LEDGER_LOSS_REFUSED")
        raw, doc = got
        if not isinstance(doc, dict) or set(doc) != {"schema", "day", "baseline_u", "puts", "stopped"} or doc["schema"] != self.SCHEMA or not cp.canonical_day(doc["day"]) or type(doc["baseline_u"]) is not int or doc["baseline_u"] < 0 or type(doc["puts"]) is not int or doc["puts"] < 0 or type(doc["stopped"]) is not bool or doc["day"] > day:
            raise ValueError("ACCOUNT_PUT_COUNTER_INVALID")
        _, w = _read_bounded_json(self.witness_path, "ACCOUNT_PUT_WITNESS_INVALID", err_missing="ACCOUNT_PUT_WITNESS_LOSS_REFUSED", err_dup="ACCOUNT_PUT_COUNTER_DUPLICATE")
        if not isinstance(w, dict) or set(w) != {"schema", "day", "baseline_u", "puts", "stopped", "counter_sha256"} or w["schema"] != self.WITNESS_SCHEMA or type(w["counter_sha256"]) is not str or not _HEX64.fullmatch(w["counter_sha256"]) or any(w[k] != doc[k] for k in ("day", "baseline_u", "puts", "stopped")) or w["counter_sha256"] != cp.sha256_hex(raw):
            raise ValueError("ACCOUNT_PUT_WITNESS_ROLLBACK_REFUSED")
        return {"schema": self.SCHEMA, "day": day, "baseline_u": 0, "puts": 0, "stopped": False} if doc["day"] < day else doc

    @staticmethod
    def _durable_replace(path: Path, raw: bytes) -> None: _safe_path(path); cp.atomic_write_bytes(path, raw, fsync_dir=True)

    def _save(self, doc: dict) -> None:
        raw = cp.canon_bytes(doc, ensure_ascii=True)
        self._durable_replace(self.witness_path, cp.canon_bytes({"schema": self.WITNESS_SCHEMA, **{k: doc[k] for k in ("day", "baseline_u", "puts", "stopped")}, "counter_sha256": cp.sha256_hex(raw)}, ensure_ascii=True))
        self._durable_replace(self.path, raw)

    def claim(self, baseline_u: int, now: datetime) -> bool:
        if type(baseline_u) is not int or not 0 <= baseline_u <= self.limit: return False
        day = _utc(now).date().isoformat()
        try:
            _safe_path(self.path); _safe_path(self.witness_path); self.path.parent.mkdir(parents=True, exist_ok=True)
            lock = self.path.with_name(self.path.name + ".lock"); _safe_path(lock); virgin_lock = not lock.exists()
            with _locked(lock):
                st = self._read(day, virgin_lock=virgin_lock); st["baseline_u"] = max(st["baseline_u"], baseline_u)
                if st["stopped"] or st["baseline_u"] + st["puts"] + 1 > self.limit: st["stopped"] = True; self._save(st); return False
                st["puts"] += 1; self._save(st); return True
        except (OSError, ValueError, TypeError, UnicodeError): return False

def _publication_counts(counts: dict[str, int]) -> dict[str, int]:
    if not isinstance(counts, dict) or not set(counts) <= {"ranking", "market"} or any(type(c) is not int or c < 0 for c in counts.values()): raise ValueError("PUBLICATION_BUDGET_COUNT_INVALID")
    return {k: counts.get(k, 0) for k in ("ranking", "market")}

class PublicationWriteBudget:
    def __init__(self, ranking_path: Path):
        self.parts = {"ranking": DailyWriteBudget(ranking_path), "market": DailyWriteBudget(Path(ranking_path).with_name("market-kv-write-budget.json"), reserve=400)}
    def can_reserve(self, counts: dict[str, int], now: datetime) -> bool: return all(c == 0 or self.parts[n].can_reserve(c, now) for n, c in _publication_counts(counts).items())
    def stop_until_reset(self, now: datetime) -> None:
        for b in self.parts.values(): b.stop_until_reset(now)

class PublicationWriteReservation:
    def __init__(self, budget: PublicationWriteBudget, counts: dict[str, int]):
        c = _publication_counts(counts)
        if not any(c.values()): raise ValueError("PUBLICATION_BUDGET_COUNT_INVALID")
        self.parts = {n: DailyWriteReservation(budget.parts[n], v) for n, v in c.items() if v}
        self.attempted, self.selected = {"ranking": 0, "market": 0}, ("ranking" if "ranking" in self.parts else "market")
    @property
    def remaining(self) -> int: return sum(p.remaining for p in self.parts.values())
    @property
    def reserved(self) -> int: return sum(p.reserved for p in self.parts.values())
    @property
    def reserved_by_product(self) -> dict[str, int]: return {n: self.parts[n].reserved if n in self.parts else 0 for n in ("ranking", "market")}
    def select(self, product: str) -> None:
        if product not in self.parts: raise ValueError("PUBLICATION_BUDGET_PRODUCT_INVALID")
        self.selected = product
    def authorize(self, now: datetime) -> bool: return all(p.remaining == 0 or p.authorize(now) for p in self.parts.values())
    def launch(self, now: datetime) -> bool:
        if not self.authorize(now) or not self.parts[self.selected].launch(now): return False
        self.attempted[self.selected] += 1; return True
    def retire(self, count: int) -> None: self.parts[self.selected].retire(count)
