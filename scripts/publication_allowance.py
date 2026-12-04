"""Explicit, single-use admission for a retry-inclusive publication plan."""
from __future__ import annotations
import hashlib, json, os, re
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
import ranking_write_policy as policy
from rollout_schedule_evidence import SCHEDULE_NAME, VerifiedLaunch

MAX_DOCUMENT_BYTES, MAX_VALIDITY_SECONDS, MAX_ROLLOUT_WINDOW_SECONDS = 16384, 1800, 7200
BUDGET_EVIDENCE_MAX_AGE_SECONDS, ROLLOUT_BLACKOUT_START_SECONDS, ROLLOUT_BLACKOUT_END_SECONDS = 1800, 23 * 3600 + 45 * 60, 30 * 60
_DIGEST = re.compile(r"[0-9a-f]{64}\Z")
REASONS = frozenset({
    "ALLOWANCE_PATH_REQUIRED", "ALLOWANCE_MODE_REQUIRED", "ALLOWANCE_MISSING", "ALLOWANCE_UNREADABLE", "ALLOWANCE_UNSAFE_PATH", "ALLOWANCE_INVALID",
    "ALLOWANCE_PURPOSE_MISMATCH", "ALLOWANCE_WRONG_UTC_DAY", "ALLOWANCE_NOT_YET_VALID", "ALLOWANCE_EXPIRED", "ALLOWANCE_CHANGED", "ALLOWANCE_TARGET_MISMATCH",
    "ALLOWANCE_TARGET_NONCANONICAL", "ALLOWANCE_PLAN_INVALID", "ALLOWANCE_R_EXCEEDED", "ALLOWANCE_B_EXCEEDED", "ALLOWANCE_ACCOUNT_EXCEEDED", "ALLOWANCE_RANKING_EXCEEDED",
    "ALLOWANCE_MARKET_EXCEEDED", "ALLOWANCE_RANKING_LEDGER_REFUSED", "ALLOWANCE_MARKET_LEDGER_REFUSED", "ALLOWANCE_ALREADY_CONSUMED", "ALLOWANCE_CONSUMPTION_UNAVAILABLE",
    "ALLOWANCE_CONSUMPTION_CHANGED", "ALLOWANCE_DURABLE_RESERVATION_REFUSED", "ALLOWANCE_RESERVATION_REQUIRED", "ALLOWANCE_LAUNCH_PLAN_EXHAUSTED",
    "ALLOWANCE_LAUNCH_UNVERIFIED", "ALLOWANCE_LAUNCH_WINDOW", "ALLOWANCE_SLOT_INVALID", "ALLOWANCE_SLOT_MISMATCH", "ALLOWANCE_SLOT_ALREADY_CONSUMED",
    "ALLOWANCE_SLOT_CONSUMPTION_CHANGED"})

class AllowanceRejected(ValueError):
    def __init__(self, reason: str):
        if reason not in REASONS: raise ValueError("UNRECOGNIZED_ALLOWANCE_REASON")
        self.reason = reason; super().__init__(reason)

digest = lambda raw: hashlib.sha256(raw).hexdigest()
def _pairs(pairs: list[tuple[str, Any]]) -> dict:
    out = {}
    for k, v in pairs:
        if k in out: raise ValueError("DUPLICATE_KEY")
        out[k] = v
    return out
def _instant(value: Any) -> datetime:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|\+00:00)", value): raise ValueError("UTC_INSTANT_REQUIRED")
    return datetime.fromisoformat(value.replace("Z", "+00:00"))
def _now(value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None: raise AllowanceRejected("ALLOWANCE_INVALID")
    return value.astimezone(timezone.utc)
def _read(path: Path) -> bytes:
    try: policy._safe_path(path)
    except (OSError, ValueError): raise AllowanceRejected("ALLOWANCE_UNSAFE_PATH") from None
    try:
        with path.open("rb") as s: raw = s.read(MAX_DOCUMENT_BYTES + 1)
    except FileNotFoundError: raise AllowanceRejected("ALLOWANCE_MISSING") from None
    except OSError: raise AllowanceRejected("ALLOWANCE_UNREADABLE") from None
    if len(raw) > MAX_DOCUMENT_BYTES: raise AllowanceRejected("ALLOWANCE_INVALID")
    return raw
def _checked_digest(path: Path, expected: str, err: str) -> None:
    try:
        policy._safe_path(path)
        if digest(path.read_bytes()) != expected: raise AllowanceRejected(err)
    except AllowanceRejected: raise
    except (OSError, ValueError): raise AllowanceRejected(err) from None

def canonical_schedule_slot(value: Any, start: datetime) -> tuple[str, str]:
    if not isinstance(value, dict) or set(value) != {"task_name", "trigger_utc"} or value["task_name"] != SCHEDULE_NAME: raise AllowanceRejected("ALLOWANCE_SLOT_INVALID")
    try: trigger = _instant(value["trigger_utc"])
    except (ValueError, TypeError, OverflowError): raise AllowanceRejected("ALLOWANCE_SLOT_INVALID") from None
    if trigger != start or trigger.microsecond: raise AllowanceRejected("ALLOWANCE_SLOT_MISMATCH")
    canon = SCHEDULE_NAME + "|" + trigger.isoformat(timespec="seconds").replace("+00:00", "Z")
    return canon, digest(canon.encode("ascii"))

@contextmanager
def _exclusive_slot_lock(slot_sha256: str | None, ledger_root: Path):
    if slot_sha256 is None: yield; return
    if not isinstance(slot_sha256, str) or not _DIGEST.fullmatch(slot_sha256): raise AllowanceRejected("ALLOWANCE_SLOT_INVALID")
    lp = ledger_root / f"slot-{slot_sha256}.lock"
    try: policy._safe_path(lp); ledger_root.mkdir(parents=True, exist_ok=True); policy._safe_path(lp); fd = os.open(lp, os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o600)
    except (OSError, ValueError): raise AllowanceRejected("ALLOWANCE_CONSUMPTION_UNAVAILABLE") from None
    locked = False
    try:
        if os.name == "nt": import msvcrt; os.lseek(fd, 0, os.SEEK_SET); msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
        else: import fcntl; fcntl.flock(fd, fcntl.LOCK_EX)
        locked = True; yield
    except OSError: raise AllowanceRejected("ALLOWANCE_CONSUMPTION_UNAVAILABLE") from None
    finally:
        try:
            if locked:
                if os.name == "nt": os.lseek(fd, 0, os.SEEK_SET); msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                else: fcntl.flock(fd, fcntl.LOCK_UN)
        finally: os.close(fd)

class ApprovedAllowance:
    """Immutable approval plus a durable, never-refunded one-use reservation."""
    def __init__(self, path: Path, raw: bytes, document: dict, purpose: str):
        self.path, self.document, self.document_sha256, self.purpose = path, document, digest(raw), purpose
        self.cap_field, self.start, self.end = ("approved_r" if purpose == "ROLLOUT" else "approved_b"), _instant(document["valid_from"]), _instant(document["valid_until"])
        self.targets, self.counts, self.launched = {}, None, {"ranking": 0, "market": 0}
        self.receipt_path = self.receipt_sha256 = self.launch = self.slot_canonical = self.slot_sha256 = self.slot_receipt_path = self.slot_receipt_sha256 = None
        self.slot_original = document.get("schedule_slot")
        if purpose == "ROLLOUT": self.slot_canonical, self.slot_sha256 = canonical_schedule_slot(self.slot_original, self.start)

    def bind_verified_launch(self, launch: VerifiedLaunch) -> None:
        if self.purpose != "ROLLOUT" or not isinstance(launch, VerifiedLaunch) or launch.task_name != SCHEDULE_NAME: raise AllowanceRejected("ALLOWANCE_LAUNCH_UNVERIFIED")
        if launch.trigger_utc != self.start: raise AllowanceRejected("ALLOWANCE_SLOT_MISMATCH")
        if not timedelta(0) <= launch.launch_utc - self.start <= timedelta(seconds=300): raise AllowanceRejected("ALLOWANCE_LAUNCH_WINDOW")
        self.launch = launch

    @classmethod
    def load(cls, path: Path | None, now: datetime, *, purpose: str = "ROLLOUT") -> "ApprovedAllowance":
        if path is None or not str(path).strip(): raise AllowanceRejected("ALLOWANCE_PATH_REQUIRED")
        path = Path(os.path.abspath(path)); raw = _read(path)
        try:
            doc, cap = json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs), ("approved_r" if purpose == "ROLLOUT" else "approved_b")
            req = {"schema", "purpose", "utc_day", "valid_from", "valid_until", cap, "account_allowance", "partition_allowance"}
            if purpose == "ROLLOUT": req |= {"schedule_slot", "signed_at", "evidence_observed_at", "refresh_timeout_seconds", "post_seal_budget_seconds", "margin_seconds"}
            tf, pf = {"objects_sha256", "pointer_sha256"}, {"put_cap"}
            acc = (req | tf, req | tf | pf) if purpose == "RECOVERY" else (req, req | tf, req | pf, req | tf | pf)
            if purpose not in {"ROLLOUT", "RECOVERY"} or not isinstance(doc, dict) or set(doc) not in acc or doc["schema"] != "publication-allowance-v1": raise ValueError("SCHEMA")
            if doc["purpose"] != purpose: raise AllowanceRejected("ALLOWANCE_PURPOSE_MISMATCH")
            if "put_cap" in doc:
                c = doc["put_cap"]
                if not isinstance(c, dict) or set(c) != {"schema", "utc_day", "baseline_u", "ceiling"} or c["schema"] != "G2_DAILY_PUT_CAP_V1" or c["utc_day"] != doc.get("utc_day") or type(c["baseline_u"]) is not int or not 0 <= c["baseline_u"] <= 950 or type(c["ceiling"]) is not int or c["ceiling"] != 950:
                    raise ValueError("G2_PUT_CAP_INVALID")
            for n in tf & set(doc):
                if not isinstance(doc[n], str) or not _DIGEST.fullmatch(doc[n]): raise ValueError("DIGEST")
            if not isinstance(doc["utc_day"], str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", doc["utc_day"]) or datetime.fromisoformat(doc["utc_day"]).date().isoformat() != doc["utc_day"]: raise ValueError("DAY")
            if type(doc[cap]) is not int or not 1 <= doc[cap] <= 1000 or type(doc["account_allowance"]) is not int or not 0 <= doc["account_allowance"] <= 1000: raise ValueError("CAP")
            parts = doc["partition_allowance"]
            if not isinstance(parts, dict) or set(parts) != {"ranking", "market"} or any(type(parts[n]) is not int or not 0 <= parts[n] <= mx for n, mx in (("ranking", 400), ("market", 600))): raise ValueError("PARTITIONS")
            res = cls(path, raw, doc, purpose); secs = (res.end - res.start).total_seconds()
            if purpose == "ROLLOUT":
                durs = ("refresh_timeout_seconds", "post_seal_budget_seconds", "margin_seconds")
                if any(type(doc[n]) is not int for n in durs) or not 1 <= doc["refresh_timeout_seconds"] <= 3600 or not 1 <= doc["post_seal_budget_seconds"] <= 3600 or not 0 <= doc["margin_seconds"] <= 1800 or not 0 < secs <= MAX_ROLLOUT_WINDOW_SECONDS or secs != sum(doc[n] for n in durs): raise ValueError("ROLLOUT_WINDOW")
                s, obs = _instant(doc["signed_at"]), _instant(doc["evidence_observed_at"])
                if s < res.start - timedelta(seconds=600) or s > res.start or obs < s - timedelta(seconds=BUDGET_EVIDENCE_MAX_AGE_SECONDS) or obs > s or s > _now(now) or s.date().isoformat() != doc["utc_day"] or obs.date().isoformat() != doc["utc_day"]: raise ValueError("EVIDENCE_SIGNING_AGE")
                fs, us = res.start.hour * 3600 + res.start.minute * 60 + res.start.second, res.end.hour * 3600 + res.end.minute * 60 + res.end.second + res.end.microsecond / 1e6
                if fs < ROLLOUT_BLACKOUT_END_SECONDS or us > ROLLOUT_BLACKOUT_START_SECONDS: raise ValueError("BLACKOUT_OVERLAP")
            elif not 0 < secs <= MAX_VALIDITY_SECONDS: raise ValueError("RECOVERY_WINDOW")
            if res.start.date().isoformat() != doc["utc_day"] or res.end.date().isoformat() != doc["utc_day"]: raise ValueError("WINDOW_DAY")
            res.check_clock(now); return res
        except AllowanceRejected: raise
        except (ValueError, KeyError, TypeError, UnicodeError, OverflowError): raise AllowanceRejected("ALLOWANCE_INVALID") from None

    def check_day(self, now: datetime) -> datetime:
        if (checked := _now(now)).date().isoformat() != self.document["utc_day"]: raise AllowanceRejected("ALLOWANCE_WRONG_UTC_DAY")
        return checked
    def check_clock(self, now: datetime) -> None:
        if (n := self.check_day(now)) < self.start: raise AllowanceRejected("ALLOWANCE_NOT_YET_VALID")
        if n >= self.end: raise AllowanceRejected("ALLOWANCE_EXPIRED")
    def _check_immutable_inputs(self) -> None:
        if digest(_read(self.path)) != self.document_sha256: raise AllowanceRejected("ALLOWANCE_CHANGED")
        if self.purpose == "ROLLOUT":
            if self.launch is None: raise AllowanceRejected("ALLOWANCE_LAUNCH_UNVERIFIED")
            _checked_digest(self.launch.proof_path, self.launch.proof_sha256, "ALLOWANCE_LAUNCH_UNVERIFIED")
        for path, expected in self.targets.items(): _checked_digest(path, expected, "ALLOWANCE_TARGET_MISMATCH")

    def reserve_plan(self, run_dir: Path, objects: dict, pointer_text: str, counts: dict[str, int], budget: policy.PublicationWriteBudget, ledger_dir: Path, now: datetime) -> None:
        self.check_clock(now)
        if self.purpose == "ROLLOUT":
            if self.launch is None: raise AllowanceRejected("ALLOWANCE_LAUNCH_UNVERIFIED")
            if not timedelta(0) <= self.launch.launch_utc - self.start <= timedelta(seconds=300): raise AllowanceRejected("ALLOWANCE_LAUNCH_WINDOW")
            if self.launch.trigger_utc != self.start: raise AllowanceRejected("ALLOWANCE_SLOT_MISMATCH")
        try: counts = policy._publication_counts(counts)
        except ValueError: raise AllowanceRejected("ALLOWANCE_PLAN_INVALID") from None
        if (total := sum(counts.values())) <= 0: raise AllowanceRejected("ALLOWANCE_PLAN_INVALID")
        if total > self.document[self.cap_field]: raise AllowanceRejected("ALLOWANCE_R_EXCEEDED" if self.purpose == "ROLLOUT" else "ALLOWANCE_B_EXCEEDED")
        if total > self.document["account_allowance"]: raise AllowanceRejected("ALLOWANCE_ACCOUNT_EXCEEDED")
        for name in ("ranking", "market"):
            if counts[name] > self.document["partition_allowance"][name]: raise AllowanceRejected(f"ALLOWANCE_{name.upper()}_EXCEEDED")
            if counts[name] and not budget.parts[name].can_reserve(counts[name], now): raise AllowanceRejected(f"ALLOWANCE_{name.upper()}_LEDGER_REFUSED")
        run_dir = Path(os.path.abspath(run_dir))
        try:
            for p in (run_dir / "objects.json", run_dir / "pointer.raw.json"): policy._safe_path(p)
            obj_raw, ptr_raw = (run_dir / "objects.json").read_bytes(), (run_dir / "pointer.raw.json").read_bytes()
            obj_h, ptr_h = digest(obj_raw), digest(ptr_raw)
            self.targets = {run_dir / "objects.json": self.document.get("objects_sha256", obj_h), run_dir / "pointer.raw.json": self.document.get("pointer_sha256", ptr_h)}
            self._check_immutable_inputs()
            if json.loads(obj_raw) != objects or ptr_raw.decode("utf-8").strip() != pointer_text: raise AllowanceRejected("ALLOWANCE_TARGET_MISMATCH")
            if ptr_raw != pointer_text.encode("utf-8"): raise AllowanceRejected("ALLOWANCE_TARGET_NONCANONICAL")
        except AllowanceRejected: raise
        except (OSError, ValueError, UnicodeError): raise AllowanceRejected("ALLOWANCE_TARGET_MISMATCH") from None
        ledger_root = Path(os.path.abspath(ledger_dir)); receipt_path = ledger_root / f"{self.document_sha256}.consumed.json"
        rf = {"schema": "consumed-publication-allowance-v1", "purpose": self.purpose, "allowance_sha256": self.document_sha256, "utc_day": self.document["utc_day"], "objects_sha256": obj_h, "pointer_sha256": ptr_h, "reserved": counts}
        if self.purpose == "ROLLOUT": rf.update(schedule_slot=self.slot_original, slot_sha256=self.slot_sha256, launch_utc=self.launch.launch_utc.isoformat().replace("+00:00", "Z"))
        receipt = json.dumps(rf, sort_keys=True, separators=(",", ":")).encode("ascii")
        def _claim(p: Path, body: bytes, col: str) -> None:
            try:
                policy._safe_path(p); p.parent.mkdir(parents=True, exist_ok=True); policy._safe_path(p)
                with p.open("xb") as s: s.write(body); s.flush(); os.fsync(s.fileno())
            except FileExistsError: raise AllowanceRejected(col) from None
            except (OSError, ValueError): raise AllowanceRejected("ALLOWANCE_CONSUMPTION_UNAVAILABLE") from None
        with _exclusive_slot_lock(self.slot_sha256 if self.purpose == "ROLLOUT" else None, ledger_root):
            _claim(receipt_path, receipt, "ALLOWANCE_ALREADY_CONSUMED")
            if self.purpose == "ROLLOUT":
                try:
                    for claim in (c for c in ledger_root.glob("*.consumed.json") if c != receipt_path and not c.name.startswith("slot-")):
                        policy._safe_path(claim)
                        if not re.fullmatch(r"[0-9a-f]{64}\.consumed\.json", claim.name): raise ValueError("BAD_CLAIM_NAME")
                        with claim.open("rb") as s: blob = s.read(MAX_DOCUMENT_BYTES + 1)
                        if len(blob) > MAX_DOCUMENT_BYTES or not isinstance(old := json.loads(blob.decode("ascii"), object_pairs_hook=_pairs), dict): raise ValueError("BAD_CLAIM")
                        if old.get("utc_day") == self.document["utc_day"] and old.get("purpose") == "ROLLOUT":
                            if not isinstance(old.get("slot_sha256"), str): raise ValueError("UNKNOWN_ROLLOUT_SLOT")
                            if old["slot_sha256"] == self.slot_sha256: raise AllowanceRejected("ALLOWANCE_SLOT_ALREADY_CONSUMED")
                except AllowanceRejected: raise
                except (OSError, ValueError, TypeError, UnicodeError): raise AllowanceRejected("ALLOWANCE_CONSUMPTION_UNAVAILABLE") from None
                sp = ledger_root / f"slot-{self.slot_sha256}.consumed.json"
                sc = json.dumps({"schema": "consumed-publication-slot-v1", "schedule_slot": self.slot_original, "slot_sha256": self.slot_sha256, "allowance_sha256": self.document_sha256, "launch_utc": self.launch.launch_utc.isoformat().replace("+00:00", "Z")}, sort_keys=True, separators=(",", ":")).encode("ascii")
                _claim(sp, sc, "ALLOWANCE_SLOT_ALREADY_CONSUMED"); self.slot_receipt_path, self.slot_receipt_sha256 = sp, digest(sc)
        self.counts, self.receipt_path, self.receipt_sha256 = counts, receipt_path, digest(receipt); self.check_launch(now, next(n for n, c in counts.items() if c))

    def check_launch(self, now: datetime, product: str) -> None:
        self.check_day(now); self._check_immutable_inputs()
        if self.counts is None or self.receipt_path is None or self.receipt_sha256 is None: raise AllowanceRejected("ALLOWANCE_RESERVATION_REQUIRED")
        _checked_digest(self.receipt_path, self.receipt_sha256, "ALLOWANCE_CONSUMPTION_CHANGED")
        if self.purpose == "ROLLOUT":
            if self.slot_receipt_path is None or self.slot_receipt_sha256 is None: raise AllowanceRejected("ALLOWANCE_RESERVATION_REQUIRED")
            _checked_digest(self.slot_receipt_path, self.slot_receipt_sha256, "ALLOWANCE_SLOT_CONSUMPTION_CHANGED")
        if product not in self.counts or self.launched[product] >= self.counts[product]: raise AllowanceRejected("ALLOWANCE_LAUNCH_PLAN_EXHAUSTED")

    record_launch = lambda self, product: self.launched.__setitem__(product, self.launched[product] + 1)
