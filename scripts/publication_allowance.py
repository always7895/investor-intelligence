from __future__ import annotations
import hashlib, json, os, re
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
import ranking_write_policy as policy
from rollout_schedule_evidence import SCHEDULE_NAME, VerifiedLaunch
MAX_DOCUMENT_BYTES, MAX_VALIDITY_SECONDS, MAX_ROLLOUT_WINDOW_SECONDS = 16384, 1800, 7200; BUDGET_EVIDENCE_MAX_AGE_SECONDS, ROLLOUT_BLACKOUT_START_SECONDS, ROLLOUT_BLACKOUT_END_SECONDS, _DIGEST = 1800, 23 * 3600 + 45 * 60, 30 * 60, re.compile(r"[0-9a-f]{64}\Z"); REASONS = frozenset({"ALLOWANCE_PATH_REQUIRED", "ALLOWANCE_MODE_REQUIRED", "ALLOWANCE_MISSING", "ALLOWANCE_UNREADABLE", "ALLOWANCE_UNSAFE_PATH", "ALLOWANCE_INVALID", "ALLOWANCE_PURPOSE_MISMATCH", "ALLOWANCE_WRONG_UTC_DAY", "ALLOWANCE_NOT_YET_VALID", "ALLOWANCE_EXPIRED", "ALLOWANCE_CHANGED", "ALLOWANCE_TARGET_MISMATCH", "ALLOWANCE_TARGET_NONCANONICAL", "ALLOWANCE_PLAN_INVALID", "ALLOWANCE_R_EXCEEDED", "ALLOWANCE_B_EXCEEDED", "ALLOWANCE_ACCOUNT_EXCEEDED", "ALLOWANCE_RANKING_EXCEEDED", "ALLOWANCE_MARKET_EXCEEDED", "ALLOWANCE_RANKING_LEDGER_REFUSED", "ALLOWANCE_MARKET_LEDGER_REFUSED", "ALLOWANCE_ALREADY_CONSUMED", "ALLOWANCE_CONSUMPTION_UNAVAILABLE", "ALLOWANCE_CONSUMPTION_CHANGED", "ALLOWANCE_DURABLE_RESERVATION_REFUSED", "ALLOWANCE_RESERVATION_REQUIRED", "ALLOWANCE_LAUNCH_PLAN_EXHAUSTED", "ALLOWANCE_LAUNCH_UNVERIFIED", "ALLOWANCE_LAUNCH_WINDOW", "ALLOWANCE_SLOT_INVALID", "ALLOWANCE_SLOT_MISMATCH", "ALLOWANCE_SLOT_ALREADY_CONSUMED", "ALLOWANCE_SLOT_CONSUMPTION_CHANGED"})
def AllowanceRejected_init(self, reason: str):
    if reason not in REASONS: raise ValueError("UNRECOGNIZED_ALLOWANCE_REASON")
    self.reason = reason; ValueError.__init__(self, reason)
class AllowanceRejected(ValueError): __init__ = AllowanceRejected_init
_req = lambda ok, msg, cls=AllowanceRejected: None if ok else (_ for _ in ()).throw(cls(msg)); digest = lambda raw: hashlib.sha256(raw).hexdigest()
def _pairs(pairs: list[tuple[str, Any]]) -> dict: out = {}; [(_req(k not in out, "DUPLICATE_KEY", ValueError), out.__setitem__(k, v)) for k, v in pairs]; return out
_instant = lambda value: (_req(isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|\+00:00)", value), "UTC_INSTANT_REQUIRED", ValueError), datetime.fromisoformat(value.replace("Z", "+00:00")))[1]; _now = lambda value: (_req(isinstance(value, datetime) and value.tzinfo is not None and value.utcoffset() is not None, "ALLOWANCE_INVALID"), value.astimezone(timezone.utc))[1]
def _read(path: Path) -> bytes:
    try: policy._safe_path(path)
    except (OSError, ValueError): raise AllowanceRejected("ALLOWANCE_UNSAFE_PATH") from None
    try:
        with path.open("rb") as s: raw = s.read(MAX_DOCUMENT_BYTES + 1)
    except FileNotFoundError: raise AllowanceRejected("ALLOWANCE_MISSING") from None
    except OSError: raise AllowanceRejected("ALLOWANCE_UNREADABLE") from None
    _req(len(raw) <= MAX_DOCUMENT_BYTES, "ALLOWANCE_INVALID"); return raw
def _checked_digest(path: Path, expected: str, err: str) -> None:
    try: policy._safe_path(path); _req(digest(path.read_bytes()) == expected, err)
    except AllowanceRejected: raise
    except (OSError, ValueError): raise AllowanceRejected(err) from None
def canonical_schedule_slot(value: Any, start: datetime) -> tuple[str, str]:
    _req(isinstance(value, dict) and set(value) == {"task_name", "trigger_utc"} and value["task_name"] == SCHEDULE_NAME, "ALLOWANCE_SLOT_INVALID")
    try: trigger = _instant(value["trigger_utc"])
    except (ValueError, TypeError, OverflowError): raise AllowanceRejected("ALLOWANCE_SLOT_INVALID") from None
    _req(trigger == start and not trigger.microsecond, "ALLOWANCE_SLOT_MISMATCH"); canon = SCHEDULE_NAME + "|" + trigger.isoformat(timespec="seconds").replace("+00:00", "Z"); return canon, digest(canon.encode("ascii"))
@contextmanager
def _exclusive_slot_lock(slot_sha256: str | None, ledger_root: Path):
    if slot_sha256 is None: yield; return
    _req(isinstance(slot_sha256, str) and _DIGEST.fullmatch(slot_sha256), "ALLOWANCE_SLOT_INVALID"); lp = ledger_root / f"slot-{slot_sha256}.lock"
    try: policy._safe_path(lp); ledger_root.mkdir(parents=True, exist_ok=True); policy._safe_path(lp); fd = os.open(lp, os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o600)
    except (OSError, ValueError): raise AllowanceRejected("ALLOWANCE_CONSUMPTION_UNAVAILABLE") from None
    locked = False
    try:
        if os.name == "nt": import msvcrt; os.lseek(fd, 0, os.SEEK_SET); msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
        else: import fcntl; fcntl.flock(fd, fcntl.LOCK_EX)
        locked = True; yield
    except OSError: raise AllowanceRejected("ALLOWANCE_CONSUMPTION_UNAVAILABLE") from None
    finally:
        try: ((os.lseek(fd, 0, os.SEEK_SET), msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)) if os.name == "nt" else fcntl.flock(fd, fcntl.LOCK_UN)) if locked else None
        finally: os.close(fd)
class ApprovedAllowance:
    def __init__(self, path: Path, raw: bytes, document: dict, purpose: str): self.path, self.document, self.document_sha256, self.purpose = path, document, digest(raw), purpose; self.cap_field, self.start, self.end = ("approved_r" if purpose == "ROLLOUT" else "approved_b"), _instant(document["valid_from"]), _instant(document["valid_until"]); self.targets, self.counts, self.launched = {}, None, {"ranking": 0, "market": 0}; self.receipt_path = self.receipt_sha256 = self.launch = self.slot_canonical = self.slot_sha256 = self.slot_receipt_path = self.slot_receipt_sha256 = None; self.slot_original = document.get("schedule_slot"); self.slot_canonical, self.slot_sha256 = canonical_schedule_slot(self.slot_original, self.start) if purpose == "ROLLOUT" else (None, None)
    def bind_verified_launch(self, launch: VerifiedLaunch) -> None: _req(self.purpose == "ROLLOUT" and isinstance(launch, VerifiedLaunch) and launch.task_name == SCHEDULE_NAME, "ALLOWANCE_LAUNCH_UNVERIFIED"); _req(launch.trigger_utc == self.start, "ALLOWANCE_SLOT_MISMATCH"); _req(timedelta(0) <= launch.launch_utc - self.start <= timedelta(seconds=300), "ALLOWANCE_LAUNCH_WINDOW"); self.launch = launch
    @classmethod
    def load(cls, path: Path | None, now: datetime, *, purpose: str = "ROLLOUT") -> "ApprovedAllowance":
        _req(path is not None and bool(str(path).strip()), "ALLOWANCE_PATH_REQUIRED"); path = Path(os.path.abspath(path)); raw = _read(path)
        try:
            doc, cap = json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs), ("approved_r" if purpose == "ROLLOUT" else "approved_b"); req = {"schema", "purpose", "utc_day", "valid_from", "valid_until", cap, "account_allowance", "partition_allowance"} | ({"schedule_slot", "signed_at", "evidence_observed_at", "refresh_timeout_seconds", "post_seal_budget_seconds", "margin_seconds"} if purpose == "ROLLOUT" else set()); tf, pf = {"objects_sha256", "pointer_sha256"}, {"put_cap"}; acc = (req | tf, req | tf | pf) if purpose == "RECOVERY" else (req, req | tf, req | pf, req | tf | pf); _req(purpose in {"ROLLOUT", "RECOVERY"} and isinstance(doc, dict) and set(doc) in acc and doc["schema"] == "publication-allowance-v1", "SCHEMA", ValueError); _req(doc["purpose"] == purpose, "ALLOWANCE_PURPOSE_MISMATCH"); _req("put_cap" not in doc or (isinstance(c := doc["put_cap"], dict) and set(c) == {"schema", "utc_day", "baseline_u", "ceiling"} and c["schema"] == "G2_DAILY_PUT_CAP_V1" and c["utc_day"] == doc.get("utc_day") and type(c["baseline_u"]) is int and 0 <= c["baseline_u"] <= 950 and type(c["ceiling"]) is int and c["ceiling"] == 950), "G2_PUT_CAP_INVALID", ValueError); _req(all(isinstance(doc[n], str) and _DIGEST.fullmatch(doc[n]) for n in tf & set(doc)), "DIGEST", ValueError); _req(isinstance(doc["utc_day"], str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", doc["utc_day"]) and datetime.fromisoformat(doc["utc_day"]).date().isoformat() == doc["utc_day"], "DAY", ValueError)
            _req(type(doc[cap]) is int and 1 <= doc[cap] <= 1000 and type(doc["account_allowance"]) is int and 0 <= doc["account_allowance"] <= 1000, "CAP", ValueError); parts = doc["partition_allowance"]; _req(isinstance(parts, dict) and set(parts) == {"ranking", "market"} and all(type(parts[n]) is int and 0 <= parts[n] <= mx for n, mx in (("ranking", 400), ("market", 600))), "PARTITIONS", ValueError); res = cls(path, raw, doc, purpose); secs = (res.end - res.start).total_seconds()
            if purpose == "ROLLOUT": durs = ("refresh_timeout_seconds", "post_seal_budget_seconds", "margin_seconds"); _req(all(type(doc[n]) is int for n in durs) and 1 <= doc["refresh_timeout_seconds"] <= 3600 and 1 <= doc["post_seal_budget_seconds"] <= 3600 and 0 <= doc["margin_seconds"] <= 1800 and 0 < secs <= MAX_ROLLOUT_WINDOW_SECONDS and secs == sum(doc[n] for n in durs), "ROLLOUT_WINDOW", ValueError); s, obs = _instant(doc["signed_at"]), _instant(doc["evidence_observed_at"]); _req(res.start - timedelta(seconds=600) <= s <= res.start and s - timedelta(seconds=BUDGET_EVIDENCE_MAX_AGE_SECONDS) <= obs <= s <= _now(now) and s.date().isoformat() == doc["utc_day"] and obs.date().isoformat() == doc["utc_day"], "EVIDENCE_SIGNING_AGE", ValueError); fs, us = res.start.hour * 3600 + res.start.minute * 60 + res.start.second, res.end.hour * 3600 + res.end.minute * 60 + res.end.second + res.end.microsecond / 1e6; _req(fs >= ROLLOUT_BLACKOUT_END_SECONDS and us <= ROLLOUT_BLACKOUT_START_SECONDS, "BLACKOUT_OVERLAP", ValueError)
            else: _req(0 < secs <= MAX_VALIDITY_SECONDS, "RECOVERY_WINDOW", ValueError)
            _req(res.start.date().isoformat() == doc["utc_day"] and res.end.date().isoformat() == doc["utc_day"], "WINDOW_DAY", ValueError); res.check_clock(now); return res
        except AllowanceRejected: raise
        except (ValueError, KeyError, TypeError, UnicodeError, OverflowError): raise AllowanceRejected("ALLOWANCE_INVALID") from None
    check_day = lambda self, now: (_req((checked := _now(now)).date().isoformat() == self.document["utc_day"], "ALLOWANCE_WRONG_UTC_DAY"), checked)[1]; check_clock = lambda self, now: (_req((n := self.check_day(now)) >= self.start, "ALLOWANCE_NOT_YET_VALID"), _req(n < self.end, "ALLOWANCE_EXPIRED")) and None; _check_immutable_inputs = lambda self: (_req(digest(_read(self.path)) == self.document_sha256, "ALLOWANCE_CHANGED"), (_req(self.launch is not None, "ALLOWANCE_LAUNCH_UNVERIFIED"), _checked_digest(self.launch.proof_path, self.launch.proof_sha256, "ALLOWANCE_LAUNCH_UNVERIFIED")) if self.purpose == "ROLLOUT" else None, [_checked_digest(p, ex, "ALLOWANCE_TARGET_MISMATCH") for p, ex in self.targets.items()]) and None
    def reserve_plan(self, run_dir: Path, objects: dict, pointer_text: str, counts: dict[str, int], budget: policy.PublicationWriteBudget, ledger_dir: Path, now: datetime) -> None:
        self.check_clock(now)
        if self.purpose == "ROLLOUT": _req(self.launch is not None, "ALLOWANCE_LAUNCH_UNVERIFIED"); _req(timedelta(0) <= self.launch.launch_utc - self.start <= timedelta(seconds=300), "ALLOWANCE_LAUNCH_WINDOW"); _req(self.launch.trigger_utc == self.start, "ALLOWANCE_SLOT_MISMATCH")
        try: counts = policy._publication_counts(counts)
        except ValueError: raise AllowanceRejected("ALLOWANCE_PLAN_INVALID") from None
        _req((total := sum(counts.values())) > 0, "ALLOWANCE_PLAN_INVALID"); _req(total <= self.document[self.cap_field], "ALLOWANCE_R_EXCEEDED" if self.purpose == "ROLLOUT" else "ALLOWANCE_B_EXCEEDED"); _req(total <= self.document["account_allowance"], "ALLOWANCE_ACCOUNT_EXCEEDED"); [(_req(counts[name] <= self.document["partition_allowance"][name], f"ALLOWANCE_{name.upper()}_EXCEEDED"), _req(not counts[name] or budget.parts[name].can_reserve(counts[name], now), f"ALLOWANCE_{name.upper()}_LEDGER_REFUSED")) for name in ("ranking", "market")]; run_dir = Path(os.path.abspath(run_dir))
        try:
            for p in (run_dir / "objects.json", run_dir / "pointer.raw.json"): policy._safe_path(p)
            obj_raw, ptr_raw = (run_dir / "objects.json").read_bytes(), (run_dir / "pointer.raw.json").read_bytes(); obj_h, ptr_h = digest(obj_raw), digest(ptr_raw); self.targets = {run_dir / "objects.json": self.document.get("objects_sha256", obj_h), run_dir / "pointer.raw.json": self.document.get("pointer_sha256", ptr_h)}; self._check_immutable_inputs(); _req(json.loads(obj_raw) == objects and ptr_raw.decode("utf-8").strip() == pointer_text, "ALLOWANCE_TARGET_MISMATCH"); _req(ptr_raw == pointer_text.encode("utf-8"), "ALLOWANCE_TARGET_NONCANONICAL")
        except AllowanceRejected: raise
        except (OSError, ValueError, UnicodeError): raise AllowanceRejected("ALLOWANCE_TARGET_MISMATCH") from None
        ledger_root = Path(os.path.abspath(ledger_dir)); receipt_path = ledger_root / f"{self.document_sha256}.consumed.json"; rf = {"schema": "consumed-publication-allowance-v1", "purpose": self.purpose, "allowance_sha256": self.document_sha256, "utc_day": self.document["utc_day"], "objects_sha256": obj_h, "pointer_sha256": ptr_h, "reserved": counts, **({"schedule_slot": self.slot_original, "slot_sha256": self.slot_sha256, "launch_utc": self.launch.launch_utc.isoformat().replace("+00:00", "Z")} if self.purpose == "ROLLOUT" else {})}; receipt = json.dumps(rf, sort_keys=True, separators=(",", ":")).encode("ascii")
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
                        policy._safe_path(claim); _req(re.fullmatch(r"[0-9a-f]{64}\.consumed\.json", claim.name), "BAD_CLAIM_NAME", ValueError)
                        with claim.open("rb") as s: blob = s.read(MAX_DOCUMENT_BYTES + 1)
                        _req(len(blob) <= MAX_DOCUMENT_BYTES and isinstance(old := json.loads(blob.decode("ascii"), object_pairs_hook=_pairs), dict), "BAD_CLAIM", ValueError)
                        if old.get("utc_day") == self.document["utc_day"] and old.get("purpose") == "ROLLOUT": _req(isinstance(old.get("slot_sha256"), str), "UNKNOWN_ROLLOUT_SLOT", ValueError); _req(old["slot_sha256"] != self.slot_sha256, "ALLOWANCE_SLOT_ALREADY_CONSUMED")
                except AllowanceRejected: raise
                except (OSError, ValueError, TypeError, UnicodeError): raise AllowanceRejected("ALLOWANCE_CONSUMPTION_UNAVAILABLE") from None
                sp, sc = ledger_root / f"slot-{self.slot_sha256}.consumed.json", json.dumps({"schema": "consumed-publication-slot-v1", "schedule_slot": self.slot_original, "slot_sha256": self.slot_sha256, "allowance_sha256": self.document_sha256, "launch_utc": self.launch.launch_utc.isoformat().replace("+00:00", "Z")}, sort_keys=True, separators=(",", ":")).encode("ascii"); _claim(sp, sc, "ALLOWANCE_SLOT_ALREADY_CONSUMED"); self.slot_receipt_path, self.slot_receipt_sha256 = sp, digest(sc)
        self.counts, self.receipt_path, self.receipt_sha256 = counts, receipt_path, digest(receipt); self.check_launch(now, next(n for n, c in counts.items() if c))
    def check_launch(self, now: datetime, product: str) -> None: self.check_day(now); self._check_immutable_inputs(); _req(None not in (self.counts, self.receipt_path, self.receipt_sha256), "ALLOWANCE_RESERVATION_REQUIRED"); _checked_digest(self.receipt_path, self.receipt_sha256, "ALLOWANCE_CONSUMPTION_CHANGED"); (_req(None not in (self.slot_receipt_path, self.slot_receipt_sha256), "ALLOWANCE_RESERVATION_REQUIRED"), _checked_digest(self.slot_receipt_path, self.slot_receipt_sha256, "ALLOWANCE_SLOT_CONSUMPTION_CHANGED")) if self.purpose == "ROLLOUT" else None; _req(product in self.counts and self.launched[product] < self.counts[product], "ALLOWANCE_LAUNCH_PLAN_EXHAUSTED")
    record_launch = lambda self, product: self.launched.__setitem__(product, self.launched[product] + 1)
