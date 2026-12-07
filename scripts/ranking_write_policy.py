from __future__ import annotations; import ctypes, hashlib, json, os, random, re, subprocess, time; from contextlib import contextmanager; from dataclasses import dataclass; from datetime import datetime, timedelta, timezone; from pathlib import Path; from typing import Any, Callable
import core_primitives as cp; HEARTBEAT_SECONDS, _SYMBOL, _HEX64, _req = 21600, re.compile(r"[A-Z0-9][A-Z0-9.^=-]{0,15}\Z"), re.compile(r"[0-9a-f]{64}"), cp.req; _utc = lambda now: (_req(isinstance(now, datetime) and now.tzinfo is not None and now.utcoffset() is not None, "RANKING_CLOCK_INVALID"), now.astimezone(timezone.utc))[1]
def _generated(doc: dict) -> datetime:
    _req(isinstance(val := doc.get("generated_at", doc.get("asof_utc")), str), "RANKING_CLOCK_INVALID")
    try: return _utc(datetime.fromisoformat(val.replace("Z", "+00:00")))
    except ValueError: raise ValueError("RANKING_CLOCK_INVALID") from None
ordered_rank_digest = lambda doc: (rows := doc.get("top", doc.get("records", doc.get("ranked"))) if isinstance(doc, dict) else None, _req(isinstance(rows, list) and 10 <= len(rows) <= 20, "RANKING_TOP_INVALID"), syms := [r.get("symbol", r.get("ticker")) if isinstance(r, dict) else r for r in rows], _req(all(isinstance(s, str) and _SYMBOL.fullmatch(s) for s in syms) and len(set(syms)) == len(syms), "RANKING_TOP_INVALID"), cp.sha256_hex(json.dumps(syms, separators=(",", ":")).encode("ascii")))[4]
def publication_due(previous: dict | None, candidate: dict, now: datetime) -> str:
    now, cur_d, cur_t = _utc(now), ordered_rank_digest(candidate), _generated(candidate); _req(cur_t <= now, "RANKING_CLOCK_FUTURE")
    if previous is None: return "INITIAL"
    prev_d, prev_t = ordered_rank_digest(previous), _generated(previous); _req(prev_t <= now and cur_t >= prev_t, "RANKING_CLOCK_FUTURE"); return "CHANGED" if cur_d != prev_d else ("HEARTBEAT" if (now - prev_t).total_seconds() >= HEARTBEAT_SECONDS else "NO_CHANGE")
_safe_path, LOCK_RETRIES, LOCK_RETRY_MAX_SLEEP = (lambda path: cp.assert_no_reparse(path, check_file=True, err="RANKING_BUDGET_UNSAFE_PATH")), 6, 0.075
def _flock_fd(fd: int, acquire: bool, blocking: bool) -> None:
    if os.name == "nt": import msvcrt; os.lseek(fd, 0, os.SEEK_SET); msvcrt.locking(fd, (msvcrt.LK_LOCK if blocking else msvcrt.LK_NBLCK) if acquire else msvcrt.LK_UNLCK, 1)
    else: import fcntl; fcntl.flock(fd, (fcntl.LOCK_EX if blocking else (fcntl.LOCK_EX | fcntl.LOCK_NB)) if acquire else fcntl.LOCK_UN)
@contextmanager
def _locked(path: Path, *, create: bool = True):
    _safe_path(path); fd = os.open(str(path), (os.O_CREAT if create else 0) | os.O_RDWR | getattr(os, "O_BINARY", 0), 0o600); acquired = False
    try:
        (os.write(fd, b"0") if os.name == "nt" and create and os.fstat(fd).st_size == 0 else None)
        for attempt in range(LOCK_RETRIES + 1):  # bounded jittered retry rides out a momentary holder; worst case 6 * 0.075 s = 0.45 s
            try: _flock_fd(fd, True, False); break
            except OSError:
                if attempt == LOCK_RETRIES: raise
                time.sleep(random.uniform(0.25, 1.0) * LOCK_RETRY_MAX_SLEEP)
        acquired = True; yield
    finally:
        if acquired: _flock_fd(fd, False, False)
        os.close(fd)
def _read_bounded_json(path: Path, err_invalid: str, *, err_missing: str | None = None, err_dup: str | None = None) -> tuple[bytes, dict] | None:
    _safe_path(path)
    try: raw = cp.read_bounded_bytes(path, 4096, err=err_invalid)
    except FileNotFoundError: _req(err_missing is None, err_missing or ""); return None
    try: return raw, json.loads(raw, object_pairs_hook=cp._no_dup_pairs)
    except ValueError as exc: raise ValueError(err_dup if err_dup and str(exc).startswith("DUPLICATE_KEY:") else err_invalid) from None
class DailyWriteBudget:
    def __init__(self, path: Path, *, daily_limit: int = 1000, reserve: int = 600): _req(type(daily_limit) is int and type(reserve) is int and 0 <= reserve <= daily_limit, "RANKING_BUDGET_LIMIT_INVALID"); self.path, self.daily_limit, self.other_products_reserve, self.allowance, self._stopped_day = Path(path), daily_limit, reserve, daily_limit - reserve, None
    def _load(self, day: str) -> dict:
        if (got := _read_bounded_json(self.path, "RANKING_BUDGET_INVALID")) is None: return {"schema": "ranking-kv-budget-v1", "day": day, "reserved": 0, "stopped": False}
        _, v = got; _req(isinstance(v, dict) and set(v) == {"schema", "day", "reserved", "stopped"} and v["schema"] == "ranking-kv-budget-v1" and cp.canonical_day(v["day"]) and type(v["reserved"]) is int and v["reserved"] >= 0 and type(v["stopped"]) is bool and v["day"] <= day, "RANKING_BUDGET_INVALID"); return {"schema": "ranking-kv-budget-v1", "day": day, "reserved": 0, "stopped": False} if v["day"] < day else v
    _save = lambda self, value: cp.atomic_write_json(self.path, value, ensure_ascii=True, fsync_dir=True)
    def _with_state(self, day: str, fn, *, create: bool = True, make_parent: bool = False):
        _safe_path(self.path); (self.path.parent.mkdir(parents=True, exist_ok=True) if make_parent else None); lock = self.path.with_name(self.path.name + ".lock"); _safe_path(lock)
        if not create and not lock.exists(): return fn(None)
        with _locked(lock, create=create): return fn(self._load(day))
    _try_state = lambda self, day, fn, *, create=True, make_parent=False: cp.try_do(lambda: self._with_state(day, fn, create=create, make_parent=make_parent), False, (OSError, ValueError, UnicodeError)); can_reserve = lambda self, count, now: (_req(type(count) is int and count > 0, "RANKING_BUDGET_COUNT_INVALID"), False if self._stopped_day == (day := _utc(now).date().isoformat()) else self._try_state(day, lambda v: (not self.path.exists() and count <= self.allowance) if v is None else (not v["stopped"] and v["reserved"] + count <= self.allowance), create=False))[-1]; reserve = lambda self, count, now: (_req(type(count) is int and count > 0, "RANKING_BUDGET_COUNT_INVALID"), day := _utc(now).date().isoformat(), False if self._stopped_day == day else self._try_state(day, lambda v: False if (v["stopped"] or v["reserved"] + count > self.allowance) else (v.__setitem__("reserved", v["reserved"] + count), self._save(v), True)[-1], make_parent=True))[-1]; stop_until_reset = lambda self, now: (day := _utc(now).date().isoformat(), setattr(self, "_stopped_day", day), self._try_state(day, lambda v: (v.__setitem__("stopped", True), self._save(v)), make_parent=True)) and None
class DailyWriteReservation:
    def __init__(self, budget: DailyWriteBudget, count: int): _req(type(count) is int and count > 0, "RANKING_BUDGET_COUNT_INVALID"); self.budget, self.remaining, self.reserved, self.day = budget, count, 0, None
    def authorize(self, now: datetime) -> bool:
        if (day := _utc(now).date().isoformat()) and self.remaining <= 0 or (self.day is not None and day < self.day): return False
        if day == self.day: return True
        if not self.budget.reserve(self.remaining, now): return False
        self.day = day; self.reserved += self.remaining; return True
    launch, retire = (lambda self, now: False if not self.authorize(now) else (setattr(self, "remaining", self.remaining - 1), True)[1]), (lambda self, count: (_req(type(count) is int and 0 <= count <= self.remaining, "RANKING_BUDGET_COUNT_INVALID"), setattr(self, "remaining", self.remaining - count)) and None)
class AccountPutCap:
    HARD_LIMIT, FRIEND_RESERVE_PUTS, SCHEMA, WITNESS_SCHEMA = 950, 110, "g2-kv-put-cap-v1", "g2-kv-put-cap-witness-v1"
    def __init__(self, path: Path, reserve: int = 0): _req(type(reserve) is int and 0 <= reserve <= self.HARD_LIMIT, "ACCOUNT_PUT_RESERVE_INVALID"); self.path, self.reserve = Path(path), reserve
    limit, witness_path = property(lambda self: self.HARD_LIMIT - self.reserve), property(lambda self: self.path.with_name(self.path.name + ".witness"))
    def _read(self, day: str, *, virgin_lock: bool) -> dict:
        _safe_path(self.witness_path); got = _read_bounded_json(self.path, "ACCOUNT_PUT_COUNTER_INVALID", err_dup="ACCOUNT_PUT_COUNTER_DUPLICATE")
        if got is None: _req(virgin_lock and not self.witness_path.exists(), "ACCOUNT_PUT_LEDGER_LOSS_REFUSED"); return {"schema": self.SCHEMA, "day": day, "baseline_u": 0, "puts": 0, "stopped": False}
        raw, doc = got; _req(isinstance(doc, dict) and set(doc) == {"schema", "day", "baseline_u", "puts", "stopped"} and doc["schema"] == self.SCHEMA and cp.canonical_day(doc["day"]) and type(doc["baseline_u"]) is int and doc["baseline_u"] >= 0 and type(doc["puts"]) is int and doc["puts"] >= 0 and type(doc["stopped"]) is bool and doc["day"] <= day, "ACCOUNT_PUT_COUNTER_INVALID"); _, w = _read_bounded_json(self.witness_path, "ACCOUNT_PUT_WITNESS_INVALID", err_missing="ACCOUNT_PUT_WITNESS_LOSS_REFUSED", err_dup="ACCOUNT_PUT_COUNTER_DUPLICATE"); _req(isinstance(w, dict) and set(w) == {"schema", "day", "baseline_u", "puts", "stopped", "counter_sha256"} and w["schema"] == self.WITNESS_SCHEMA and type(w["counter_sha256"]) is str and _HEX64.fullmatch(w["counter_sha256"]) and all(w[k] == doc[k] for k in ("day", "baseline_u", "puts", "stopped")) and w["counter_sha256"] == cp.sha256_hex(raw), "ACCOUNT_PUT_WITNESS_ROLLBACK_REFUSED"); return {"schema": self.SCHEMA, "day": day, "baseline_u": 0, "puts": 0, "stopped": False} if doc["day"] < day else doc
    _durable_replace, _save = staticmethod(lambda path, raw: (_safe_path(path), cp.atomic_write_bytes(path, raw, fsync_dir=True))), (lambda self, doc: (raw := cp.canon_bytes(doc, ensure_ascii=True), self._durable_replace(self.witness_path, cp.canon_bytes({"schema": self.WITNESS_SCHEMA, **{k: doc[k] for k in ("day", "baseline_u", "puts", "stopped")}, "counter_sha256": cp.sha256_hex(raw)}, ensure_ascii=True)), self._durable_replace(self.path, raw)))
    def claim(self, baseline_u: int, now: datetime) -> bool:
        if type(baseline_u) is not int or not 0 <= baseline_u <= self.limit: return False
        day = _utc(now).date().isoformat()
        try:
            _safe_path(self.path); _safe_path(self.witness_path); self.path.parent.mkdir(parents=True, exist_ok=True); lock = self.path.with_name(self.path.name + ".lock"); _safe_path(lock); virgin_lock = not lock.exists()
            with _locked(lock):
                st = self._read(day, virgin_lock=virgin_lock); st["baseline_u"] = max(st["baseline_u"], baseline_u)
                if st["stopped"] or st["baseline_u"] + st["puts"] + 1 > self.limit: st["stopped"] = True; self._save(st); return False
                st["puts"] += 1; self._save(st); return True
        except (OSError, ValueError, TypeError, UnicodeError): return False
_publication_counts = lambda counts: (_req(isinstance(counts, dict) and set(counts) <= {"ranking", "market"} and all(type(c) is int and c >= 0 for c in counts.values()), "PUBLICATION_BUDGET_COUNT_INVALID"), {k: counts.get(k, 0) for k in ("ranking", "market")})[1]
class PublicationWriteBudget:
    def __init__(self, ranking_path: Path): self.parts = {"ranking": DailyWriteBudget(ranking_path), "market": DailyWriteBudget(Path(ranking_path).with_name("market-kv-write-budget.json"), reserve=400)}
    can_reserve, stop_until_reset = (lambda self, counts, now: all(c == 0 or self.parts[n].can_reserve(c, now) for n, c in _publication_counts(counts).items())), (lambda self, now: [b.stop_until_reset(now) for b in self.parts.values()] and None)
class PublicationWriteReservation:
    def __init__(self, budget: PublicationWriteBudget, counts: dict[str, int]): _req(any((c := _publication_counts(counts)).values()), "PUBLICATION_BUDGET_COUNT_INVALID"); self.parts = {n: DailyWriteReservation(budget.parts[n], v) for n, v in c.items() if v}; self.attempted, self.selected = {"ranking": 0, "market": 0}, ("ranking" if "ranking" in self.parts else "market")
    remaining, reserved, reserved_by_product = property(lambda self: sum(p.remaining for p in self.parts.values())), property(lambda self: sum(p.reserved for p in self.parts.values())), property(lambda self: {n: self.parts[n].reserved if n in self.parts else 0 for n in ("ranking", "market")}); select, authorize, retire = (lambda self, product: (_req(product in self.parts, "PUBLICATION_BUDGET_PRODUCT_INVALID"), setattr(self, "selected", product))[-1]), (lambda self, now: all(p.remaining == 0 or p.authorize(now) for p in self.parts.values())), (lambda self, count: self.parts[self.selected].retire(count)); launch = lambda self, now: False if not self.authorize(now) or not self.parts[self.selected].launch(now) else (self.attempted.__setitem__(self.selected, self.attempted[self.selected] + 1), True)[1]
LOCK_RELATIVE, DEFAULT_WAIT_SECONDS, POLL_SECONDS = "data/v342-publication/sec-fair-access.lock", 120.0, 0.05
class SecLockBusy(ValueError): pass
lock_path = lambda root: Path(root) / LOCK_RELATIVE
@contextmanager
def sec_fair_access(root: Path, *, wait_seconds: float | None = None, clock_fn: Callable[[], float] = time.monotonic, sleep_fn: Callable[[float], None] = time.sleep):
    path = lock_path(root); _safe_path(path); path.parent.mkdir(parents=True, exist_ok=True); deadline = clock_fn() + max(0.0, float(DEFAULT_WAIT_SECONDS if wait_seconds is None else wait_seconds))
    while True:
        holder = _locked(path)
        try: holder.__enter__(); break
        except OSError:
            if clock_fn() >= deadline: raise SecLockBusy("V345_SEC_LOCK_BUSY") from None
            sleep_fn(POLL_SECONDS)
    try: yield
    finally: holder.__exit__(None, None, None)
SCHEDULE_NAME, PROOF_ENV, MAX_PROOF_BYTES = "InvestorIntelligenceSealedFreshness", "II_ROLLOUT_LAUNCH_PROOF", 4096; NAME, NOMINAL_INTERVAL, MAX_START_JITTER_SECONDS, MAX_ENTRY_SECONDS = re.compile(r"rollout-launch-[0-9a-f]{64}\.json\Z"), timedelta(hours=1), 60, 300; _START_BOUNDARY = re.compile(r"(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(Z|[+-]\d{2}:\d{2})\Z"); _dup = lambda msg: (lambda pairs: (lambda out: ([(_req(k not in out, msg, ValueError), out.__setitem__(k, v)) for k, v in pairs], out)[1])({})); _unique, _pairs = _dup("DUPLICATE_PROOF_KEY"), _dup("DUPLICATE_KEY"); _parse_utc = lambda text: datetime.fromisoformat(text.replace("Z", "+00:00")) if isinstance(text, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|\+00:00)", text) else (_ for _ in ()).throw(ValueError("UTC_REQUIRED"))
def _parent_started_utc(pid: int) -> datetime:
    if os.name != "nt": raise OSError("WINDOWS_REQUIRED")
    from ctypes import wintypes; k = ctypes.WinDLL("kernel32", use_last_error=True); k.OpenProcess.argtypes, k.OpenProcess.restype = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD], wintypes.HANDLE; k.GetProcessTimes.argtypes, k.GetProcessTimes.restype = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4, wintypes.BOOL; k.CloseHandle.argtypes = [wintypes.HANDLE]
    if not (handle := k.OpenProcess(0x1000, False, pid)): raise OSError("PARENT_UNAVAILABLE")
    try: fields = [wintypes.FILETIME() for _ in range(4)]; _req(k.GetProcessTimes(handle, *(ctypes.byref(i) for i in fields)), "PARENT_TIMES_UNAVAILABLE", OSError); return datetime.fromtimestamp((((fields[0].dwHighDateTime << 32) | fields[0].dwLowDateTime) - 116444736000000000) / 10000000, tz=timezone.utc)
    finally: k.CloseHandle(handle)
_parse_start_boundary = lambda text: datetime.fromisoformat(text[:19] + ("+00:00" if m.group(7) == "Z" else m.group(7))).astimezone(timezone.utc) if isinstance(text, str) and (m := _START_BOUNDARY.fullmatch(text)) else (_ for _ in ()).throw(ValueError("TRIGGER_BOUNDARY_INVALID"))
def derive_nominal_trigger(query: dict, last_run: datetime) -> datetime: triggers = [t] if isinstance((t := query.get("triggers") if isinstance(query, dict) else None), dict) else t; _req(isinstance(triggers, list) and len(triggers) == 1 and isinstance(t := triggers[0], dict), "TRIGGER_COUNT_INVALID"); _req(t.get("type") == "MSFT_TaskTimeTrigger" and t.get("enabled") is True, "TRIGGER_KIND_INVALID"); _req(t.get("interval") == "PT1H", "TRIGGER_INTERVAL_INVALID"); _req(t.get("random_delay") in (None, ""), "TRIGGER_RANDOM_DELAY"); _req(last_run >= (start := _parse_start_boundary(t.get("start"))), "LASTRUN_BEFORE_START"); nominal = start + ((last_run - start) // NOMINAL_INTERVAL) * NOMINAL_INTERVAL; _req(0 <= (last_run - nominal).total_seconds() <= MAX_START_JITTER_SECONDS, "LASTRUN_JITTER_EXCEEDED"); return nominal
def _task_scheduler_identity() -> tuple[datetime, datetime]:
    script = "$ErrorActionPreference='Stop';$t=Get-ScheduledTask -TaskName 'InvestorIntelligenceSealedFreshness' -ErrorAction Stop;if($t.State -ne 'Running'){exit 3};$i=Get-ScheduledTaskInfo -TaskName 'InvestorIntelligenceSealedFreshness' -ErrorAction Stop;$tr=@($t.Triggers|ForEach-Object{[ordered]@{type=$_.CimClass.CimClassName;enabled=[bool]$_.Enabled;start=[string]$_.StartBoundary;interval=[string]$_.Repetition.Interval;random_delay=[string]$_.RandomDelay}});ConvertTo-Json -Compress -Depth 4 -InputObject([ordered]@{triggers=$tr;last_run=([DateTimeOffset]$i.LastRunTime).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')})"; res = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, text=True, timeout=12, encoding="utf-8", errors="replace", env=ps_env()); _req(not res.returncode, "TASK_NOT_RUNNING")
    try: q = json.loads(res.stdout.strip())
    except ValueError as exc: raise ValueError("TASK_QUERY_INVALID") from exc
    txt = q.get("last_run") if isinstance(q, dict) else None; _req(isinstance(txt, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", txt), "TASK_QUERY_INVALID"); lr = _parse_utc(txt); return derive_nominal_trigger(q, lr), lr
@dataclass(frozen=True)
class VerifiedLaunch: task_name: str; trigger_utc: datetime; launch_utc: datetime; proof_path: Path; proof_sha256: str
def load_verified_launch(ledger_dir: Path) -> VerifiedLaunch:
    _req(raw_path := os.environ.get(PROOF_ENV, ""), "MISSING_LAUNCH_PROOF"); path = Path(os.path.abspath(raw_path)); _req(path.parent == Path(os.path.abspath(ledger_dir)) / "approved-allowances" and NAME.fullmatch(path.name), "LAUNCH_PROOF_PATH_INVALID"); _safe_path(path)
    with path.open("rb") as f: raw = f.read(MAX_PROOF_BYTES + 1)
    _req(len(raw) <= MAX_PROOF_BYTES, "LAUNCH_PROOF_TOO_LARGE"); doc = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique); keys = {"schema", "task_name", "trigger_utc", "launch_utc", "wrapper_pid", "wrapper_started_utc", "wrapper_path", "scheduler_last_run_utc"}; _req(isinstance(doc, dict) and set(doc) == keys and doc["schema"] == "rollout-wrapper-launch-v1" and doc["task_name"] == SCHEDULE_NAME, "LAUNCH_PROOF_SCHEMA_INVALID"); _req(type(pid := doc["wrapper_pid"]) is int and pid > 0 and pid == os.getppid(), "LAUNCH_PARENT_MISMATCH"); _req(isinstance(doc["wrapper_path"], str) and Path(doc["wrapper_path"]).resolve() == (Path(__file__).resolve().parent / "run_production_sealed_refresh.ps1").resolve(), "LAUNCH_WRAPPER_MISMATCH")
    launched, started, scheduler, trigger = _parse_utc(doc["launch_utc"]), _parse_utc(doc["wrapper_started_utc"]), _parse_utc(doc["scheduler_last_run_utc"]), _parse_utc(doc["trigger_utc"]); native_start, (native_nominal, native_task), now = _parent_started_utc(pid), _task_scheduler_identity(), datetime.now(timezone.utc); _req(not (abs((started - native_start).total_seconds()) > 2 or not -2 <= (launched - native_start).total_seconds() <= 15 or not launched <= now or trigger != native_nominal or trigger.microsecond or not 0 <= (scheduler - trigger).total_seconds() <= MAX_START_JITTER_SECONDS or not 0 <= (launched - trigger).total_seconds() <= MAX_ENTRY_SECONDS or not timedelta(0) <= launched - scheduler or abs((scheduler - native_task).total_seconds()) > 2), "LAUNCH_CLOCK_OR_TRIGGER_MISMATCH"); _req((digest_hex := hashlib.sha256(raw).hexdigest()) == path.stem.removeprefix("rollout-launch-"), "LAUNCH_PROOF_DIGEST_MISMATCH"); return VerifiedLaunch(SCHEDULE_NAME, trigger, launched, path, digest_hex)
MAX_DOCUMENT_BYTES, MAX_VALIDITY_SECONDS, MAX_ROLLOUT_WINDOW_SECONDS = 16384, 1800, 7200; BUDGET_EVIDENCE_MAX_AGE_SECONDS, ROLLOUT_BLACKOUT_START_SECONDS, ROLLOUT_BLACKOUT_END_SECONDS, _DIGEST = 1800, 23 * 3600 + 45 * 60, 30 * 60, re.compile(r"[0-9a-f]{64}\Z"); REASONS = frozenset({"ALLOWANCE_PATH_REQUIRED", "ALLOWANCE_MODE_REQUIRED", "ALLOWANCE_MISSING", "ALLOWANCE_UNREADABLE", "ALLOWANCE_UNSAFE_PATH", "ALLOWANCE_INVALID", "ALLOWANCE_PURPOSE_MISMATCH", "ALLOWANCE_WRONG_UTC_DAY", "ALLOWANCE_NOT_YET_VALID", "ALLOWANCE_EXPIRED", "ALLOWANCE_CHANGED", "ALLOWANCE_TARGET_MISMATCH", "ALLOWANCE_TARGET_NONCANONICAL", "ALLOWANCE_PLAN_INVALID", "ALLOWANCE_R_EXCEEDED", "ALLOWANCE_B_EXCEEDED", "ALLOWANCE_ACCOUNT_EXCEEDED", "ALLOWANCE_RANKING_EXCEEDED", "ALLOWANCE_MARKET_EXCEEDED", "ALLOWANCE_RANKING_LEDGER_REFUSED", "ALLOWANCE_MARKET_LEDGER_REFUSED", "ALLOWANCE_ALREADY_CONSUMED", "ALLOWANCE_CONSUMPTION_UNAVAILABLE", "ALLOWANCE_CONSUMPTION_CHANGED", "ALLOWANCE_DURABLE_RESERVATION_REFUSED", "ALLOWANCE_RESERVATION_REQUIRED", "ALLOWANCE_LAUNCH_PLAN_EXHAUSTED", "ALLOWANCE_LAUNCH_UNVERIFIED", "ALLOWANCE_LAUNCH_WINDOW", "ALLOWANCE_SLOT_INVALID", "ALLOWANCE_SLOT_MISMATCH", "ALLOWANCE_SLOT_ALREADY_CONSUMED", "ALLOWANCE_SLOT_CONSUMPTION_CHANGED"})
class AllowanceRejected(ValueError):
    def __init__(self, reason: str): _req(reason in REASONS, "UNRECOGNIZED_ALLOWANCE_REASON"); self.reason = reason; super().__init__(reason)
digest, _areq = (lambda raw: cp.sha256_hex(raw.encode("utf-8") if isinstance(raw, str) else raw)), (lambda ok, msg, cls=AllowanceRejected: _req(ok, msg, cls)); _instant, _now = (lambda value: (_areq(isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|\+00:00)", value), "UTC_INSTANT_REQUIRED", ValueError), datetime.fromisoformat(value.replace("Z", "+00:00")))[1]), (lambda value: (_areq(isinstance(value, datetime) and value.tzinfo is not None and value.utcoffset() is not None, "ALLOWANCE_INVALID"), value.astimezone(timezone.utc))[1])
def _read_allowance(path: Path) -> bytes:
    try: _safe_path(path)
    except (OSError, ValueError): raise AllowanceRejected("ALLOWANCE_UNSAFE_PATH") from None
    try:
        with path.open("rb") as s: raw = s.read(MAX_DOCUMENT_BYTES + 1)
    except FileNotFoundError: raise AllowanceRejected("ALLOWANCE_MISSING") from None
    except OSError: raise AllowanceRejected("ALLOWANCE_UNREADABLE") from None
    _areq(len(raw) <= MAX_DOCUMENT_BYTES, "ALLOWANCE_INVALID"); return raw
def _checked_digest(path: Path, expected: str, err: str) -> None:
    try: _safe_path(path); _areq(digest(path.read_bytes()) == expected, err)
    except AllowanceRejected: raise
    except (OSError, ValueError): raise AllowanceRejected(err) from None
def canonical_schedule_slot(value: Any, start: datetime) -> tuple[str, str]:
    _areq(isinstance(value, dict) and set(value) == {"task_name", "trigger_utc"} and value["task_name"] == SCHEDULE_NAME, "ALLOWANCE_SLOT_INVALID")
    try: trigger = _instant(value["trigger_utc"])
    except (ValueError, TypeError, OverflowError): raise AllowanceRejected("ALLOWANCE_SLOT_INVALID") from None
    _areq(trigger == start and not trigger.microsecond, "ALLOWANCE_SLOT_MISMATCH"); canon = SCHEDULE_NAME + "|" + trigger.isoformat(timespec="seconds").replace("+00:00", "Z"); return canon, digest(canon.encode("ascii"))
@contextmanager
def _exclusive_slot_lock(slot_sha256: str | None, ledger_root: Path):
    if slot_sha256 is None: yield; return
    _areq(isinstance(slot_sha256, str) and _DIGEST.fullmatch(slot_sha256), "ALLOWANCE_SLOT_INVALID"); lp = ledger_root / f"slot-{slot_sha256}.lock"
    try: _safe_path(lp); ledger_root.mkdir(parents=True, exist_ok=True); _safe_path(lp); fd = os.open(lp, os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o600)
    except (OSError, ValueError): raise AllowanceRejected("ALLOWANCE_CONSUMPTION_UNAVAILABLE") from None
    locked = False
    try: _flock_fd(fd, True, True); locked = True; yield
    except OSError: raise AllowanceRejected("ALLOWANCE_CONSUMPTION_UNAVAILABLE") from None
    finally:
        try: (_flock_fd(fd, False, True) if locked else None)
        finally: os.close(fd)
class ApprovedAllowance:
    def __init__(self, path: Path, raw: bytes, document: dict, purpose: str): self.path, self.document, self.document_sha256, self.purpose = path, document, digest(raw), purpose; self.cap_field, self.start, self.end = ("approved_r" if purpose == "ROLLOUT" else "approved_b"), _instant(document["valid_from"]), _instant(document["valid_until"]); self.targets, self.counts, self.launched = {}, None, {"ranking": 0, "market": 0}; self.receipt_path = self.receipt_sha256 = self.launch = self.slot_canonical = self.slot_sha256 = self.slot_receipt_path = self.slot_receipt_sha256 = None; self.slot_original = document.get("schedule_slot"); self.slot_canonical, self.slot_sha256 = canonical_schedule_slot(self.slot_original, self.start) if purpose == "ROLLOUT" else (None, None)
    def bind_verified_launch(self, launch: VerifiedLaunch) -> None: _areq(self.purpose == "ROLLOUT" and isinstance(launch, VerifiedLaunch) and launch.task_name == SCHEDULE_NAME, "ALLOWANCE_LAUNCH_UNVERIFIED"); _areq(launch.trigger_utc == self.start, "ALLOWANCE_SLOT_MISMATCH"); _areq(timedelta(0) <= launch.launch_utc - self.start <= timedelta(seconds=300), "ALLOWANCE_LAUNCH_WINDOW"); self.launch = launch
    @classmethod
    def load(cls, path: Path | None, now: datetime, *, purpose: str = "ROLLOUT") -> "ApprovedAllowance":
        _areq(path is not None and bool(str(path).strip()), "ALLOWANCE_PATH_REQUIRED"); path = Path(os.path.abspath(path)); raw = _read_allowance(path)
        try:
            doc, cap = json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs), ("approved_r" if purpose == "ROLLOUT" else "approved_b"); req_k = {"schema", "purpose", "utc_day", "valid_from", "valid_until", cap, "account_allowance", "partition_allowance"} | ({"schedule_slot", "signed_at", "evidence_observed_at", "refresh_timeout_seconds", "post_seal_budget_seconds", "margin_seconds"} if purpose == "ROLLOUT" else set()); tf, pf = {"objects_sha256", "pointer_sha256"}, {"put_cap"}; acc = (req_k | tf, req_k | tf | pf) if purpose == "RECOVERY" else (req_k, req_k | tf, req_k | pf, req_k | tf | pf); _areq(purpose in {"ROLLOUT", "RECOVERY"} and isinstance(doc, dict) and set(doc) in acc and doc["schema"] == "publication-allowance-v1", "SCHEMA", ValueError); _areq(doc["purpose"] == purpose, "ALLOWANCE_PURPOSE_MISMATCH"); _areq("put_cap" not in doc or (isinstance(c := doc["put_cap"], dict) and set(c) == {"schema", "utc_day", "baseline_u", "ceiling"} and c["schema"] == "G2_DAILY_PUT_CAP_V1" and c["utc_day"] == doc.get("utc_day") and type(c["baseline_u"]) is int and 0 <= c["baseline_u"] <= 950 and type(c["ceiling"]) is int and c["ceiling"] == 950), "G2_PUT_CAP_INVALID", ValueError); _areq(all(isinstance(doc[n], str) and _DIGEST.fullmatch(doc[n]) for n in tf & set(doc)), "DIGEST", ValueError); _areq(isinstance(doc["utc_day"], str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", doc["utc_day"]) and datetime.fromisoformat(doc["utc_day"]).date().isoformat() == doc["utc_day"], "DAY", ValueError)
            _areq(type(doc[cap]) is int and 1 <= doc[cap] <= 1000 and type(doc["account_allowance"]) is int and 0 <= doc["account_allowance"] <= 1000, "CAP", ValueError); parts = doc["partition_allowance"]; _areq(isinstance(parts, dict) and set(parts) == {"ranking", "market"} and all(type(parts[n]) is int and 0 <= parts[n] <= mx for n, mx in (("ranking", 400), ("market", 600))), "PARTITIONS", ValueError); res = cls(path, raw, doc, purpose); secs = (res.end - res.start).total_seconds()
            if purpose == "ROLLOUT": durs = ("refresh_timeout_seconds", "post_seal_budget_seconds", "margin_seconds"); _areq(all(type(doc[n]) is int for n in durs) and 1 <= doc["refresh_timeout_seconds"] <= 3600 and 1 <= doc["post_seal_budget_seconds"] <= 3600 and 0 <= doc["margin_seconds"] <= 1800 and 0 < secs <= MAX_ROLLOUT_WINDOW_SECONDS and secs == sum(doc[n] for n in durs), "ROLLOUT_WINDOW", ValueError); s, obs = _instant(doc["signed_at"]), _instant(doc["evidence_observed_at"]); _areq(res.start - timedelta(seconds=600) <= s <= res.start and s - timedelta(seconds=BUDGET_EVIDENCE_MAX_AGE_SECONDS) <= obs <= s <= _now(now) and s.date().isoformat() == doc["utc_day"] and obs.date().isoformat() == doc["utc_day"], "EVIDENCE_SIGNING_AGE", ValueError); fs, us = res.start.hour * 3600 + res.start.minute * 60 + res.start.second, res.end.hour * 3600 + res.end.minute * 60 + res.end.second + res.end.microsecond / 1e6; _areq(fs >= ROLLOUT_BLACKOUT_END_SECONDS and us <= ROLLOUT_BLACKOUT_START_SECONDS, "BLACKOUT_OVERLAP", ValueError)
            else: _areq(0 < secs <= MAX_VALIDITY_SECONDS, "RECOVERY_WINDOW", ValueError)
            _areq(res.start.date().isoformat() == doc["utc_day"] and res.end.date().isoformat() == doc["utc_day"], "WINDOW_DAY", ValueError); res.check_clock(now); return res
        except AllowanceRejected: raise
        except (ValueError, KeyError, TypeError, UnicodeError, OverflowError): raise AllowanceRejected("ALLOWANCE_INVALID") from None
    check_day = lambda self, now: (_areq((checked := _now(now)).date().isoformat() == self.document["utc_day"], "ALLOWANCE_WRONG_UTC_DAY"), checked)[1]; check_clock = lambda self, now: (_areq((n := self.check_day(now)) >= self.start, "ALLOWANCE_NOT_YET_VALID"), _areq(n < self.end, "ALLOWANCE_EXPIRED")) and None; _check_immutable_inputs = lambda self: (_areq(digest(_read_allowance(self.path)) == self.document_sha256, "ALLOWANCE_CHANGED"), (_areq(self.launch is not None, "ALLOWANCE_LAUNCH_UNVERIFIED"), _checked_digest(self.launch.proof_path, self.launch.proof_sha256, "ALLOWANCE_LAUNCH_UNVERIFIED")) if self.purpose == "ROLLOUT" else None, [_checked_digest(p, ex, "ALLOWANCE_TARGET_MISMATCH") for p, ex in self.targets.items()]) and None
    def reserve_plan(self, run_dir: Path, objects: dict, pointer_text: str, counts: dict[str, int], budget: PublicationWriteBudget, ledger_dir: Path, now: datetime) -> None:
        self.check_clock(now); (_areq(self.launch is not None, "ALLOWANCE_LAUNCH_UNVERIFIED"), _areq(timedelta(0) <= self.launch.launch_utc - self.start <= timedelta(seconds=300), "ALLOWANCE_LAUNCH_WINDOW"), _areq(self.launch.trigger_utc == self.start, "ALLOWANCE_SLOT_MISMATCH")) if self.purpose == "ROLLOUT" else None
        try: counts = _publication_counts(counts)
        except ValueError: raise AllowanceRejected("ALLOWANCE_PLAN_INVALID") from None
        _areq((total := sum(counts.values())) > 0, "ALLOWANCE_PLAN_INVALID"); _areq(total <= self.document[self.cap_field], "ALLOWANCE_R_EXCEEDED" if self.purpose == "ROLLOUT" else "ALLOWANCE_B_EXCEEDED"); _areq(total <= self.document["account_allowance"], "ALLOWANCE_ACCOUNT_EXCEEDED"); [(_areq(counts[name] <= self.document["partition_allowance"][name], f"ALLOWANCE_{name.upper()}_EXCEEDED"), _areq(not counts[name] or budget.parts[name].can_reserve(counts[name], now), f"ALLOWANCE_{name.upper()}_LEDGER_REFUSED")) for name in ("ranking", "market")]; run_dir = Path(os.path.abspath(run_dir))
        try: [_safe_path(run_dir / f) for f in ("objects.json", "pointer.raw.json")]; obj_raw, ptr_raw = (run_dir / "objects.json").read_bytes(), (run_dir / "pointer.raw.json").read_bytes(); obj_h, ptr_h = digest(obj_raw), digest(ptr_raw); self.targets = {run_dir / "objects.json": self.document.get("objects_sha256", obj_h), run_dir / "pointer.raw.json": self.document.get("pointer_sha256", ptr_h)}; self._check_immutable_inputs(); _areq(json.loads(obj_raw) == objects and ptr_raw.decode("utf-8").strip() == pointer_text, "ALLOWANCE_TARGET_MISMATCH"); _areq(ptr_raw == pointer_text.encode("utf-8"), "ALLOWANCE_TARGET_NONCANONICAL")
        except AllowanceRejected: raise
        except (OSError, ValueError, UnicodeError): raise AllowanceRejected("ALLOWANCE_TARGET_MISMATCH") from None
        ledger_root = Path(os.path.abspath(ledger_dir)); receipt_path = ledger_root / f"{self.document_sha256}.consumed.json"; rf = {"schema": "consumed-publication-allowance-v1", "purpose": self.purpose, "allowance_sha256": self.document_sha256, "utc_day": self.document["utc_day"], "objects_sha256": obj_h, "pointer_sha256": ptr_h, "reserved": counts, **({"schedule_slot": self.slot_original, "slot_sha256": self.slot_sha256, "launch_utc": self.launch.launch_utc.isoformat().replace("+00:00", "Z")} if self.purpose == "ROLLOUT" else {})}; receipt = json.dumps(rf, sort_keys=True, separators=(",", ":")).encode("ascii")
        def _claim(p: Path, body: bytes, col: str) -> None:
            try:
                _safe_path(p); p.parent.mkdir(parents=True, exist_ok=True); _safe_path(p)
                with p.open("xb") as s: s.write(body); s.flush(); os.fsync(s.fileno())
            except FileExistsError: raise AllowanceRejected(col) from None
            except (OSError, ValueError): raise AllowanceRejected("ALLOWANCE_CONSUMPTION_UNAVAILABLE") from None
        with _exclusive_slot_lock(self.slot_sha256 if self.purpose == "ROLLOUT" else None, ledger_root):
            _claim(receipt_path, receipt, "ALLOWANCE_ALREADY_CONSUMED")
            if self.purpose == "ROLLOUT":
                try:
                    for claim in (c for c in ledger_root.glob("*.consumed.json") if c != receipt_path and not c.name.startswith("slot-")):
                        _safe_path(claim); _areq(re.fullmatch(r"[0-9a-f]{64}\.consumed\.json", claim.name), "BAD_CLAIM_NAME", ValueError)
                        with claim.open("rb") as s: blob = s.read(MAX_DOCUMENT_BYTES + 1)
                        _areq(len(blob) <= MAX_DOCUMENT_BYTES and isinstance(old := json.loads(blob.decode("ascii"), object_pairs_hook=_pairs), dict), "BAD_CLAIM", ValueError)
                        if old.get("utc_day") == self.document["utc_day"] and old.get("purpose") == "ROLLOUT": _areq(isinstance(old.get("slot_sha256"), str), "UNKNOWN_ROLLOUT_SLOT", ValueError); _areq(old["slot_sha256"] != self.slot_sha256, "ALLOWANCE_SLOT_ALREADY_CONSUMED")
                except AllowanceRejected: raise
                except (OSError, ValueError, TypeError, UnicodeError): raise AllowanceRejected("ALLOWANCE_CONSUMPTION_UNAVAILABLE") from None
                sp, sc = ledger_root / f"slot-{self.slot_sha256}.consumed.json", json.dumps({"schema": "consumed-publication-slot-v1", "schedule_slot": self.slot_original, "slot_sha256": self.slot_sha256, "allowance_sha256": self.document_sha256, "launch_utc": self.launch.launch_utc.isoformat().replace("+00:00", "Z")}, sort_keys=True, separators=(",", ":")).encode("ascii"); _claim(sp, sc, "ALLOWANCE_SLOT_ALREADY_CONSUMED"); self.slot_receipt_path, self.slot_receipt_sha256 = sp, digest(sc)
        self.counts, self.receipt_path, self.receipt_sha256 = counts, receipt_path, digest(receipt); self.check_launch(now, next(n for n, c in counts.items() if c))
    check_launch = lambda self, now, product: (self.check_day(now), self._check_immutable_inputs(), _areq(None not in (self.counts, self.receipt_path, self.receipt_sha256), "ALLOWANCE_RESERVATION_REQUIRED"), _checked_digest(self.receipt_path, self.receipt_sha256, "ALLOWANCE_CONSUMPTION_CHANGED"), ((_areq(None not in (self.slot_receipt_path, self.slot_receipt_sha256), "ALLOWANCE_RESERVATION_REQUIRED"), _checked_digest(self.slot_receipt_path, self.slot_receipt_sha256, "ALLOWANCE_SLOT_CONSUMPTION_CHANGED")) if self.purpose == "ROLLOUT" else None), _areq(product in self.counts and self.launched[product] < self.counts[product], "ALLOWANCE_LAUNCH_PLAN_EXHAUSTED")) and None; record_launch = lambda self, product: self.launched.__setitem__(product, self.launched[product] + 1)
SEAL_KEY, PIPELINE_KEY, CORE_PERIOD_SECONDS, RANKING_KEYS = "v213:snapshot-seal:v1", "last_successful_pipeline_timestamp", 12 * 3600, frozenset({"v213:bottleneck-top20:v3", "v213:revenue-guidance-binding:v1"}); PERIOD_SECONDS, MAX_AGE_SECONDS, encoded, stamp = {"market": 2 * 3600, "prices": 3 * 3600, "identity": 7 * 86400}, {"market": 6 * 3600, "prices": 4 * 86400, "identity": 8 * 86400}, cp.compact_json, (lambda now: now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")); instant, product = (lambda raw: (_req(isinstance(raw, str) and (val := cp.parse_utc_iso(raw)).tzinfo is not None and val.utcoffset().total_seconds() == 0, "PRODUCT_CLOCK_INVALID"), val.astimezone(timezone.utc))[1]), (lambda logical: "identity" if logical.startswith("v213:identity:v2:") else "prices" if logical.startswith("v213:prices:v1:") else "market" if logical in {"v213:quotes:v1", "v213:options:v1", "v213:options:v2", "v213:options:v2:s1", "v213:options:v2:s2", "v213:options:v2:s3", "v213:options:v2:s4", "v213:options-coverage:v1", "v213:taifex-eod:v1"} else None); is_market_partition_blob = lambda logical: product(logical) is not None or logical.startswith(("v213:vm:", "v213:13f:", "v213:scorecard:", "v213:estimates:"))
def core_keys() -> tuple[str, ...]:
    from publish_sealed_snapshot import MACRO_KEY, OBJECT_KEYS; return (*OBJECT_KEYS, MACRO_KEY)
def parts(objects: dict[str, str], pointer: dict) -> dict:
    _req(isinstance(run := pointer.get("run_id"), str) and RUN_ID.fullmatch(run), "PRODUCT_RUN_INVALID"); raw = objects[f"snapshot:{run}:{SEAL_KEY}"]; _req(digest(raw) == pointer.get("seal_sha256"), "PRODUCT_SEAL_DIGEST"); _req((man := json.loads(raw)).get("run_id") == run and isinstance(man.get("objects"), dict), "PRODUCT_SEAL_INVALID"); _req((reused_core := "core_run_id" in man) == ("ranking_persisted_at" in man) and isinstance(core_run := man.get("core_run_id", run), str) and RUN_ID.fullmatch(core_run), "PRODUCT_CORE_METADATA"); gen, ek, clocks = instant(man["generated_at"]), core_keys(), man.get("product_persisted_at", {}); _req(instant(man.get("ranking_persisted_at", man["generated_at"])) <= gen and isinstance(clocks, dict) and set(clocks) <= set(PERIOD_SECONDS) and not any(instant(v) > gen for v in clocks.values()), "PRODUCT_CLOCK_INVALID"); eager, lazy, phys = {}, {}, {}
    for logical, entry in man["objects"].items(): _req(isinstance(entry, dict), "PRODUCT_OBJECT_INVALID"); key = f"snapshot:{run if reused_core and logical == PIPELINE_KEY else core_run}:{logical}" if logical in ek else "blob:v1:" + entry["sha256"]; body = objects[key]; _req(digest(body) == entry.get("sha256") and len(body.encode("utf-8")) == entry.get("utf8_bytes"), "PRODUCT_OBJECT_DIGEST"); (eager if logical in ek else lazy)[logical] = body; phys[key] = logical
    if reused_core: _req(set(objects) == set(phys) | {f"snapshot:{run}:{SEAL_KEY}"} and set(eager) == set(ek), "PRODUCT_OBJECT_NAMESPACE"); _req(instant(eager[PIPELINE_KEY]) == gen, "PRODUCT_PIPELINE_CLOCK")
    return {"core": eager, "lazy": lazy, "manifest": man, "pointer": pointer, "core_run_id": core_run, "physical": phys}
_has_options = lambda lazy: any(str(k).startswith("v213:options") for k in (lazy or ()))
def options_restored(candidate: dict, previous: dict | None) -> bool:
    """True when the candidate seals option blobs again after a confirmed snapshot that sealed none: a NO_CHANGE ranking must still publish."""
    if not isinstance(candidate, dict) or not _has_options(candidate.get("lazy")) or not isinstance(previous, dict): return False
    try: return not _has_options(parts(previous["objects"], previous["pointer"]).get("lazy"))
    except (KeyError, TypeError, ValueError): return False  # previous lazy keys not determinable: keep the NO_CHANGE skip
ps_env = lambda: {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"}  # pwsh 7 module paths break Windows PowerShell 5.1
def write_plan(objects: dict[str, str], pointer: dict, ledger: dict[str, float], now: datetime, attempts: int = 3, reuse_seconds: int = 20 * 86400) -> dict:
    ek, run = core_keys(), pointer["run_id"]; seal_key = f"snapshot:{run}:{SEAL_KEY}"; detail = parts(objects, pointer) if seal_key in objects else None; ctrl = "ranking" if not detail or instant(detail["manifest"].get("ranking_persisted_at", detail["manifest"]["generated_at"])) == instant(detail["manifest"]["generated_at"]) else "market"; reused, assign = set(), {}
    for k in objects:
        logical = detail["physical"].get(k) if detail else None; assign[k] = ctrl if (k == seal_key or logical == PIPELINE_KEY) else ("market" if logical and is_market_partition_blob(logical) else "ranking")
        if logical in ek and logical != PIPELINE_KEY and detail and detail["core_run_id"] != run: reused.add(k)
        elif k.startswith("blob:v1:") and 0 <= now.timestamp() - ledger.get(k[8:], 0.0) < reuse_seconds: reused.add(k)
    assign["snapshot:current"] = ctrl; counts = {"ranking": 0, "market": 0}; [counts.__setitem__(b, counts[b] + attempts) for k, b in assign.items() if k not in reused]; return {"counts": counts, "reused": reused, "assignment": assign}
from core_primitives import req as CF_req
from core_primitives import assert_no_reparse
from core_primitives import atomic_write_bytes
from core_primitives import parse_utc_iso
from core_primitives import sha256_hex
# --- merged from top20_carry_forward.py
ROOT = Path(__file__).resolve().parents[1]
CONFIRMED_NAME, AMBIGUOUS_NAME, SEALED_RANKING_KEY, SEALED_MANIFEST_KEY = ".ranking-last-good.json", ".ranking-pointer-pending.json", "v213:bottleneck-top20:v3", "v213:snapshot-seal:v1"
LKG_DIR, PUBLICATION_MODE_PATH, STATE_NAME = ROOT / "data" / "cache" / "top20-lkg", ROOT / "config" / "v213-r75-publication-mode-v2.json", "refresh-state.json"
RUN_ID, SHARED_FIELDS = re.compile(r"^\d{8}T\d{6}Z-[0-9a-f]{12}$"), ("long_term_return_pct", "short_term_return_pct", "industry", "profit_summary")
class BundleRejected(ValueError): pass
plain_path = lambda path: (assert_no_reparse(p := Path(os.path.abspath(path)), check_file=False, err="UNSAFE_RANKING_PATH"), p)[-1]
def ranking_from_objects(objects: dict, pointer: dict) -> dict | None:
    CF_req(isinstance(run := pointer.get("run_id"), str) and RUN_ID.fullmatch(run), "SEALED_RANKING_RUN")
    if (seal_text := objects.get(f"snapshot:{run}:{SEALED_MANIFEST_KEY}")) is None: return None
    CF_req(sha256_hex(seal_text) == pointer.get("seal_sha256"), "SEALED_RANKING_DIGEST"); seal = json.loads(seal_text); CF_req(seal.get("run_id") == run and isinstance(seal.get("objects"), dict) and ("core_run_id" in seal) == ("ranking_persisted_at" in seal), "SEALED_RANKING_MANIFEST")
    if "core_run_id" in seal: CF_req(isinstance(seal["core_run_id"], str) and RUN_ID.fullmatch(seal["core_run_id"]), "SEALED_RANKING_MANIFEST"); p_dt, a_dt = parse_utc_iso(seal["ranking_persisted_at"]), parse_utc_iso(seal["generated_at"]); CF_req(p_dt.tzinfo is not None and a_dt.tzinfo is not None and p_dt <= a_dt, "SEALED_RANKING_MANIFEST")
    name = SEALED_RANKING_KEY if SEALED_RANKING_KEY in seal["objects"] else "v213:top20-report:latest"
    if not isinstance(entry := seal["objects"].get(name), dict): return None
    body = objects.get("blob:v1:" + str(entry.get("sha256")) if name == SEALED_RANKING_KEY else f"snapshot:{seal.get('core_run_id', run)}:{name}"); CF_req(isinstance(body, str) and sha256_hex(body) == entry.get("sha256") and len(body.encode("utf-8")) == entry.get("utf8_bytes"), "SEALED_RANKING_BODY"); CF_req(isinstance(doc := json.loads(body), dict), "SEALED_RANKING_DOCUMENT"); rows = doc.get("top", doc.get("records"))
    if doc.get("schema") != "v213-bottleneck-top20-v3-sealed" and (not isinstance(rows, list) or not 10 <= len(rows) <= 20): return None
    r_clk = seal.get("ranking_persisted_at", seal["generated_at"]); publication_due(None, doc, parse_utc_iso(r_clk)); return {**doc, "generated_at": r_clk}
pointer_ambiguous = lambda snapshot_root: plain_path(plain_path(snapshot_root) / AMBIGUOUS_NAME).exists()
mark_pointer_pending = lambda run_dir: (run_dir := plain_path(run_dir), ptr := plain_path(run_dir / "pointer.raw.json").read_bytes(), parsed := json.loads(ptr), CF_req(isinstance(parsed, dict) and RUN_ID.fullmatch(str(parsed.get("run_id", ""))), "LAST_GOOD_POINTER"), _write_atomic(run_dir.parent / AMBIGUOUS_NAME, json.dumps({"schema_version": 1, "run_id": parsed["run_id"], "pointer_sha256": sha256_hex(ptr)}, separators=(",", ":")).encode("utf-8"))) and None
def confirmed_snapshot(snapshot_root: Path) -> dict | None:
    root = plain_path(snapshot_root)
    if pointer_ambiguous(root) or not (rp := plain_path(root / CONFIRMED_NAME)).exists(): return None
    rcpt = json.loads(rp.read_text(encoding="utf-8")); run = rcpt.get("run_id"); CF_req(rcpt.get("schema_version") == 1 and isinstance(run, str) and RUN_ID.fullmatch(run), "LAST_GOOD_RECEIPT"); run_dir = plain_path(root / run); obj_raw, ptr_raw = plain_path(run_dir / "objects.json").read_bytes(), plain_path(run_dir / "pointer.raw.json").read_bytes(); CF_req(sha256_hex(obj_raw) == rcpt.get("objects_sha256") and sha256_hex(ptr_raw) == rcpt.get("pointer_sha256"), "LAST_GOOD_IMMUTABLE_BYTES"); CF_req((ptr := json.loads(ptr_raw)).get("run_id") == run, "LAST_GOOD_POINTER"); objs = json.loads(obj_raw); doc = ranking_from_objects(objs, ptr); return {"run_id": run, "ranking": doc, "pointer": ptr, "objects": objs, "run_dir": run_dir} if doc is not None else None
def confirm_snapshot(run_dir: Path) -> None:
    run_dir = plain_path(run_dir); objs, ptr = plain_path(run_dir / "objects.json").read_bytes(), plain_path(run_dir / "pointer.raw.json").read_bytes(); parsed = json.loads(ptr)
    if ranking_from_objects(json.loads(objs), parsed) is None: return
    _write_atomic(plain_path(run_dir.parent / CONFIRMED_NAME), json.dumps({"schema_version": 1, "run_id": parsed["run_id"], "objects_sha256": sha256_hex(objs), "pointer_sha256": sha256_hex(ptr)}, separators=(",", ":")).encode("utf-8"))
    if (pending := plain_path(run_dir.parent / AMBIGUOUS_NAME)).exists(): pending.unlink(); _sync_directory(run_dir.parent)
retained_snapshot = lambda snapshot_root, reason="NO_CHANGE": (CF_req((prev := confirmed_snapshot(snapshot_root)) is not None, "BOOTSTRAP_REQUIRED", BundleRejected), {"status": "RETAINED_LAST_GOOD", "retention_reason": reason, "pointer_state": "NOT_ATTEMPTED", "run_id": prev["run_id"], "retained_run_id": prev["run_id"], "public_data_as_of": prev["pointer"].get("public_data_as_of"), "promoted_at": prev["pointer"].get("promoted_at")})[-1]
newest_lkg = lambda lkg_dir=LKG_DIR: files[-1] if (files := sorted(plain_path(p) for p in plain_path(lkg_dir).glob("*.json") if RUN_ID.fullmatch(p.stem))) else None
def _sync_directory(path: Path) -> None:
    if os.name != "nt":
        fd = os.open(str(path), os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try: os.fsync(fd)
        finally: os.close(fd)
_write_atomic = lambda path, data: (path := plain_path(path), plain_path(path.with_name(path.name + ".tmp")), atomic_write_bytes(path, data, fsync_dir=True)) and None
