"""Explicit, single-use admission for a retry-inclusive publication plan.

The controller owns approval and the account-wide U/R/B/N/A calculation. This
module consumes only the resulting bounded allowance, never a credential or a
remote counter. Normal publication does not construct or consult this object.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import ranking_write_policy as policy
from rollout_schedule_evidence import SCHEDULE_NAME, VerifiedLaunch

MAX_DOCUMENT_BYTES = 16384
# Recovery approval remains at most 30 minutes. Rollout execution covers the
# entire scheduled refresh, rather than expiring while PUTs are in flight.
MAX_VALIDITY_SECONDS = 1800
MAX_ROLLOUT_WINDOW_SECONDS = 7200
BUDGET_EVIDENCE_MAX_AGE_SECONDS = 1800
ROLLOUT_BLACKOUT_START_SECONDS = 23 * 3600 + 45 * 60
ROLLOUT_BLACKOUT_END_SECONDS = 30 * 60
_DIGEST = re.compile(r"[0-9a-f]{64}\Z")
REASONS = frozenset({
    "ALLOWANCE_PATH_REQUIRED", "ALLOWANCE_MODE_REQUIRED", "ALLOWANCE_MISSING",
    "ALLOWANCE_UNREADABLE", "ALLOWANCE_UNSAFE_PATH", "ALLOWANCE_INVALID",
    "ALLOWANCE_PURPOSE_MISMATCH", "ALLOWANCE_WRONG_UTC_DAY", "ALLOWANCE_NOT_YET_VALID",
    "ALLOWANCE_EXPIRED", "ALLOWANCE_CHANGED", "ALLOWANCE_TARGET_MISMATCH",
    "ALLOWANCE_TARGET_NONCANONICAL", "ALLOWANCE_PLAN_INVALID", "ALLOWANCE_R_EXCEEDED",
    "ALLOWANCE_B_EXCEEDED", "ALLOWANCE_ACCOUNT_EXCEEDED", "ALLOWANCE_RANKING_EXCEEDED",
    "ALLOWANCE_MARKET_EXCEEDED", "ALLOWANCE_RANKING_LEDGER_REFUSED",
    "ALLOWANCE_MARKET_LEDGER_REFUSED", "ALLOWANCE_ALREADY_CONSUMED",
    "ALLOWANCE_CONSUMPTION_UNAVAILABLE", "ALLOWANCE_CONSUMPTION_CHANGED",
    "ALLOWANCE_DURABLE_RESERVATION_REFUSED", "ALLOWANCE_RESERVATION_REQUIRED",
    "ALLOWANCE_LAUNCH_PLAN_EXHAUSTED", "ALLOWANCE_LAUNCH_UNVERIFIED",
    "ALLOWANCE_LAUNCH_WINDOW", "ALLOWANCE_SLOT_INVALID", "ALLOWANCE_SLOT_MISMATCH",
    "ALLOWANCE_SLOT_ALREADY_CONSUMED", "ALLOWANCE_SLOT_CONSUMPTION_CHANGED",
})


class AllowanceRejected(ValueError):
    def __init__(self, reason: str):
        if reason not in REASONS:
            raise ValueError("UNRECOGNIZED_ALLOWANCE_REASON")
        self.reason = reason
        super().__init__(reason)


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _pairs(pairs: list[tuple[str, Any]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("DUPLICATE_KEY")
        result[key] = value
    return result


def _instant(value: Any) -> datetime:
    if not isinstance(value, str) or not re.fullmatch(
            r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|\+00:00)", value):
        raise ValueError("UTC_INSTANT_REQUIRED")
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _now(value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise AllowanceRejected("ALLOWANCE_INVALID")
    return value.astimezone(timezone.utc)


def _read(path: Path) -> bytes:
    try:
        policy._safe_path(path)
    except (OSError, ValueError):
        raise AllowanceRejected("ALLOWANCE_UNSAFE_PATH") from None
    try:
        with path.open("rb") as stream:
            raw = stream.read(MAX_DOCUMENT_BYTES + 1)
    except FileNotFoundError:
        raise AllowanceRejected("ALLOWANCE_MISSING") from None
    except OSError:
        raise AllowanceRejected("ALLOWANCE_UNREADABLE") from None
    if len(raw) > MAX_DOCUMENT_BYTES:
        raise AllowanceRejected("ALLOWANCE_INVALID")
    return raw


def canonical_schedule_slot(value: Any, start: datetime) -> tuple[str, str]:
    """One allowlisted task, one UTC instant, one digest across equivalent strings."""
    if (not isinstance(value, dict) or set(value) != {"task_name", "trigger_utc"}
            or value["task_name"] != SCHEDULE_NAME):
        raise AllowanceRejected("ALLOWANCE_SLOT_INVALID")
    try:
        trigger = _instant(value["trigger_utc"])
    except (ValueError, TypeError, OverflowError):
        raise AllowanceRejected("ALLOWANCE_SLOT_INVALID") from None
    if trigger != start or trigger.microsecond:
        raise AllowanceRejected("ALLOWANCE_SLOT_MISMATCH")
    canonical = SCHEDULE_NAME + "|" + trigger.isoformat(timespec="seconds").replace("+00:00", "Z")
    return canonical, digest(canonical.encode("ascii"))



@contextmanager
def _exclusive_slot_lock(slot_sha256: str | None, ledger_root: Path):
    """Cross-process file lock covering both fsynced claims and sticky scan.

    Uses OS-managed locking on one canonical file in the same local ledger.
    A process crash releases its lock but leaves its document claim forever;
    another allowance cannot reuse that trigger even if the slot file was
    not yet created. Lock files are coordination only and are never deleted.
    """
    if slot_sha256 is None:
        yield
        return
    if not isinstance(slot_sha256, str) or not _DIGEST.fullmatch(slot_sha256):
        raise AllowanceRejected("ALLOWANCE_SLOT_INVALID")
    lock_path = ledger_root / ("slot-" + slot_sha256 + ".lock")
    try:
        policy._safe_path(lock_path)
        ledger_root.mkdir(parents=True, exist_ok=True)
        policy._safe_path(lock_path)
        fd = os.open(lock_path, os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o600)
    except (OSError, ValueError):
        raise AllowanceRejected("ALLOWANCE_CONSUMPTION_UNAVAILABLE") from None
    locked = False
    try:
        if os.name == "nt":
            import msvcrt
            # Windows allows a byte-range lock past EOF. Keep the persistent
            # guard empty; initialization writes would themselves race the lock.
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
            locked = True
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX)
            locked = True
        yield
    except OSError:
        raise AllowanceRejected("ALLOWANCE_CONSUMPTION_UNAVAILABLE") from None
    finally:
        try:
            if locked:
                if os.name == "nt":
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)

class ApprovedAllowance:
    """Immutable approval plus a durable, never-refunded one-use reservation.

    The consume marker is keyed by document digest in the publication ledger
    directory, not next to the input file. Copying or renaming an approval cannot
    grant another run. An interrupted/failed run needs a new controller decision.
    """

    def __init__(self, path: Path, raw: bytes, document: dict, purpose: str):
        self.path = path
        self.document = document
        self.document_sha256 = digest(raw)
        self.purpose = purpose
        self.cap_field = "approved_r" if purpose == "ROLLOUT" else "approved_b"
        self.start = _instant(document["valid_from"])
        self.end = _instant(document["valid_until"])
        self.targets: dict[Path, str] = {}
        self.counts: dict[str, int] | None = None
        self.launched = {"ranking": 0, "market": 0}
        self.receipt_path: Path | None = None
        self.receipt_sha256: str | None = None
        self.launch: VerifiedLaunch | None = None
        self.slot_original = document.get("schedule_slot")
        self.slot_canonical: str | None = None
        self.slot_sha256: str | None = None
        self.slot_receipt_path: Path | None = None
        self.slot_receipt_sha256: str | None = None
        if purpose == "ROLLOUT":
            self.slot_canonical, self.slot_sha256 = canonical_schedule_slot(self.slot_original, self.start)

    def bind_verified_launch(self, launch: VerifiedLaunch) -> None:
        if self.purpose != "ROLLOUT":
            raise AllowanceRejected("ALLOWANCE_LAUNCH_UNVERIFIED")
        if not isinstance(launch, VerifiedLaunch) or launch.task_name != SCHEDULE_NAME:
            raise AllowanceRejected("ALLOWANCE_LAUNCH_UNVERIFIED")
        if launch.trigger_utc != self.start:
            raise AllowanceRejected("ALLOWANCE_SLOT_MISMATCH")
        if not timedelta(0) <= launch.launch_utc - self.start <= timedelta(seconds=300):
            raise AllowanceRejected("ALLOWANCE_LAUNCH_WINDOW")
        self.launch = launch

    @classmethod
    def load(cls, path: Path | None, now: datetime, *, purpose: str = "ROLLOUT") -> "ApprovedAllowance":
        if path is None or not str(path).strip():
            raise AllowanceRejected("ALLOWANCE_PATH_REQUIRED")
        path = Path(os.path.abspath(path))
        raw = _read(path)
        try:
            doc = json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs)
            cap = "approved_r" if purpose == "ROLLOUT" else "approved_b"
            required = {"schema", "purpose", "utc_day", "valid_from", "valid_until", cap,
                        "account_allowance", "partition_allowance"}
            # valid_from is the planned trigger, not the account evidence time.
            if purpose == "ROLLOUT":
                required |= {"schedule_slot", "signed_at", "evidence_observed_at", "refresh_timeout_seconds",
                             "post_seal_budget_seconds", "margin_seconds"}
            target_fields = {"objects_sha256", "pointer_sha256"}
            put_cap_field = {"put_cap"}
            accepted = (required, required | target_fields,
                        required | put_cap_field, required | target_fields | put_cap_field)
            if (purpose not in {"ROLLOUT", "RECOVERY"} or not isinstance(doc, dict)
                    or set(doc) not in accepted
                    or (purpose == "RECOVERY" and set(doc) not in
                        (required | target_fields, required | target_fields | put_cap_field))
                    or doc["schema"] != "publication-allowance-v1"):
                raise ValueError("SCHEMA")
            if doc["purpose"] != purpose:
                raise AllowanceRejected("ALLOWANCE_PURPOSE_MISMATCH")
            if "put_cap" in doc:
                cap_doc = doc["put_cap"]
                if (not isinstance(cap_doc, dict) or
                    set(cap_doc) != {"schema", "utc_day", "baseline_u", "ceiling"} or
                    cap_doc["schema"] != "G2_DAILY_PUT_CAP_V1" or
                    cap_doc["utc_day"] != doc.get("utc_day") or
                    type(cap_doc["baseline_u"]) is not int or
                    not 0 <= cap_doc["baseline_u"] <= 950 or
                    type(cap_doc["ceiling"]) is not int or cap_doc["ceiling"] != 950):
                    raise ValueError("G2_PUT_CAP_INVALID")
            for name in target_fields & set(doc):
                if not isinstance(doc[name], str) or not _DIGEST.fullmatch(doc[name]):
                    raise ValueError("DIGEST")
            if (not isinstance(doc["utc_day"], str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", doc["utc_day"])
                    or datetime.fromisoformat(doc["utc_day"]).date().isoformat() != doc["utc_day"]):
                raise ValueError("DAY")
            if type(doc[cap]) is not int or not 1 <= doc[cap] <= 1000:
                raise ValueError("CAP")
            if type(doc["account_allowance"]) is not int or not 0 <= doc["account_allowance"] <= 1000:
                raise ValueError("ACCOUNT")
            parts = doc["partition_allowance"]
            if (not isinstance(parts, dict) or set(parts) != {"ranking", "market"}
                    or any(type(parts[name]) is not int or not 0 <= parts[name] <= maximum
                           for name, maximum in (("ranking", 400), ("market", 600)))):
                raise ValueError("PARTITIONS")
            result = cls(path, raw, doc, purpose)
            seconds = (result.end - result.start).total_seconds()
            if purpose == "ROLLOUT":
                durations = ("refresh_timeout_seconds", "post_seal_budget_seconds", "margin_seconds")
                if (any(type(doc[name]) is not int for name in durations)
                        or not 1 <= doc["refresh_timeout_seconds"] <= 3600
                        or not 1 <= doc["post_seal_budget_seconds"] <= 3600
                        or not 0 <= doc["margin_seconds"] <= 1800
                        or not 0 < seconds <= MAX_ROLLOUT_WINDOW_SECONDS
                        or seconds != sum(doc[name] for name in durations)):
                    raise ValueError("ROLLOUT_WINDOW")
                signed = _instant(doc["signed_at"])
                observed = _instant(doc["evidence_observed_at"])
                if (signed < result.start - timedelta(seconds=600) or signed > result.start
                        or observed < signed - timedelta(seconds=BUDGET_EVIDENCE_MAX_AGE_SECONDS)
                        or observed > signed
                        or signed > _now(now) or signed.date().isoformat() != doc["utc_day"]
                        or observed.date().isoformat() != doc["utc_day"]):
                    raise ValueError("EVIDENCE_SIGNING_AGE")
                from_second = result.start.hour * 3600 + result.start.minute * 60 + result.start.second
                until_second = (result.end.hour * 3600 + result.end.minute * 60
                                + result.end.second + result.end.microsecond / 1e6)
                if (from_second < ROLLOUT_BLACKOUT_END_SECONDS
                        or until_second > ROLLOUT_BLACKOUT_START_SECONDS):
                    raise ValueError("BLACKOUT_OVERLAP")
            elif not 0 < seconds <= MAX_VALIDITY_SECONDS:
                raise ValueError("RECOVERY_WINDOW")
            if result.start.date().isoformat() != doc["utc_day"] or result.end.date().isoformat() != doc["utc_day"]:
                raise ValueError("WINDOW_DAY")
            result.check_clock(now)
            return result
        except AllowanceRejected:
            raise
        except (ValueError, KeyError, TypeError, UnicodeError, OverflowError):
            raise AllowanceRejected("ALLOWANCE_INVALID") from None

    def check_day(self, now: datetime) -> datetime:
        checked = _now(now)
        if checked.date().isoformat() != self.document["utc_day"]:
            raise AllowanceRejected("ALLOWANCE_WRONG_UTC_DAY")
        return checked

    def check_clock(self, now: datetime) -> None:
        now = self.check_day(now)
        if now < self.start:
            raise AllowanceRejected("ALLOWANCE_NOT_YET_VALID")
        if now >= self.end:
            raise AllowanceRejected("ALLOWANCE_EXPIRED")

    def _check_immutable_inputs(self) -> None:
        if digest(_read(self.path)) != self.document_sha256:
            raise AllowanceRejected("ALLOWANCE_CHANGED")
        if self.purpose == "ROLLOUT":
            if self.launch is None:
                raise AllowanceRejected("ALLOWANCE_LAUNCH_UNVERIFIED")
            try:
                policy._safe_path(self.launch.proof_path)
                if digest(self.launch.proof_path.read_bytes()) != self.launch.proof_sha256:
                    raise AllowanceRejected("ALLOWANCE_LAUNCH_UNVERIFIED")
            except (OSError, ValueError):
                raise AllowanceRejected("ALLOWANCE_LAUNCH_UNVERIFIED") from None
        for path, expected in self.targets.items():
            try:
                policy._safe_path(path)
                actual = digest(path.read_bytes())
            except (OSError, ValueError):
                raise AllowanceRejected("ALLOWANCE_TARGET_MISMATCH") from None
            if actual != expected:
                raise AllowanceRejected("ALLOWANCE_TARGET_MISMATCH")

    def reserve_plan(self, run_dir: Path, objects: dict, pointer_text: str, counts: dict[str, int],
                     budget: policy.PublicationWriteBudget, ledger_dir: Path, now: datetime) -> None:
        """Validate the ENTIRE plan, then claim its allowance before any PUT."""
        self.check_clock(now)
        if self.purpose == "ROLLOUT":
            if self.launch is None:
                raise AllowanceRejected("ALLOWANCE_LAUNCH_UNVERIFIED")
            if not timedelta(0) <= self.launch.launch_utc - self.start <= timedelta(seconds=300):
                raise AllowanceRejected("ALLOWANCE_LAUNCH_WINDOW")
            if self.launch.trigger_utc != self.start:
                raise AllowanceRejected("ALLOWANCE_SLOT_MISMATCH")
        try:
            counts = policy._publication_counts(counts)
        except ValueError:
            raise AllowanceRejected("ALLOWANCE_PLAN_INVALID") from None
        total = sum(counts.values())
        if total <= 0:
            raise AllowanceRejected("ALLOWANCE_PLAN_INVALID")
        if total > self.document[self.cap_field]:
            raise AllowanceRejected("ALLOWANCE_R_EXCEEDED" if self.purpose == "ROLLOUT" else "ALLOWANCE_B_EXCEEDED")
        if total > self.document["account_allowance"]:
            raise AllowanceRejected("ALLOWANCE_ACCOUNT_EXCEEDED")
        for name in ("ranking", "market"):
            if counts[name] > self.document["partition_allowance"][name]:
                raise AllowanceRejected("ALLOWANCE_" + name.upper() + "_EXCEEDED")
            if counts[name] and not budget.parts[name].can_reserve(counts[name], now):
                raise AllowanceRejected("ALLOWANCE_" + name.upper() + "_LEDGER_REFUSED")
        run_dir = Path(os.path.abspath(run_dir))
        try:
            for path in (run_dir / "objects.json", run_dir / "pointer.raw.json"):
                policy._safe_path(path)
            object_raw = (run_dir / "objects.json").read_bytes()
            pointer_raw = (run_dir / "pointer.raw.json").read_bytes()
            object_hash, pointer_hash = digest(object_raw), digest(pointer_raw)
            self.targets = {run_dir / "objects.json": self.document.get("objects_sha256", object_hash),
                            run_dir / "pointer.raw.json": self.document.get("pointer_sha256", pointer_hash)}
            self._check_immutable_inputs()
            if json.loads(object_raw) != objects or pointer_raw.decode("utf-8").strip() != pointer_text:
                raise AllowanceRejected("ALLOWANCE_TARGET_MISMATCH")
            if pointer_raw != pointer_text.encode("utf-8"):
                raise AllowanceRejected("ALLOWANCE_TARGET_NONCANONICAL")
        except AllowanceRejected:
            raise
        except (OSError, ValueError, UnicodeError):
            raise AllowanceRejected("ALLOWANCE_TARGET_MISMATCH") from None
        ledger_root = Path(os.path.abspath(ledger_dir))
        receipt_path = ledger_root / (self.document_sha256 + ".consumed.json")
        receipt_fields = {"schema": "consumed-publication-allowance-v1", "purpose": self.purpose,
                          "allowance_sha256": self.document_sha256, "utc_day": self.document["utc_day"],
                          "objects_sha256": object_hash, "pointer_sha256": pointer_hash, "reserved": counts}
        if self.purpose == "ROLLOUT":
            receipt_fields.update(schedule_slot=self.slot_original, slot_sha256=self.slot_sha256,
                                  launch_utc=self.launch.launch_utc.isoformat().replace("+00:00", "Z"))
        receipt = json.dumps(receipt_fields, sort_keys=True, separators=(",", ":")).encode("ascii")

        def create_durable_claim(path: Path, body: bytes, collision: str) -> None:
            try:
                policy._safe_path(path)
                path.parent.mkdir(parents=True, exist_ok=True)
                policy._safe_path(path)
                # Exclusive create first, write and fsync before any possible PUT.
                # An error never removes or refunds a partially created marker.
                with path.open("xb") as stream:
                    stream.write(body)
                    stream.flush()
                    os.fsync(stream.fileno())
            except FileExistsError:
                raise AllowanceRejected(collision) from None
            except (OSError, ValueError):
                raise AllowanceRejected("ALLOWANCE_CONSUMPTION_UNAVAILABLE") from None

        with _exclusive_slot_lock(self.slot_sha256 if self.purpose == "ROLLOUT" else None, ledger_root):
            # Transaction order is fixed. Claim 1 remains even when claim 2 fails.
            create_durable_claim(receipt_path, receipt, "ALLOWANCE_ALREADY_CONSUMED")
            if self.purpose == "ROLLOUT":
                # A crash immediately after document claim 1 leaves no slot marker.
                # Treat that still-durable intent as consuming the slot: another
                # allowance must not exploit the gap between two exclusive creates.
                # Scan catches a crashed previous owner whose document claim
                # is durable but whose slot claim was never created.
                try:
                    for claim in ledger_root.glob("*.consumed.json"):
                        if claim == receipt_path or claim.name.startswith("slot-"):
                            continue
                        policy._safe_path(claim)
                        if not re.fullmatch(r"[0-9a-f]{64}\.consumed\.json", claim.name):
                            raise ValueError("BAD_CLAIM_NAME")
                        with claim.open("rb") as stream:
                            blob = stream.read(MAX_DOCUMENT_BYTES + 1)
                        if len(blob) > MAX_DOCUMENT_BYTES:
                            raise ValueError("BAD_CLAIM_SIZE")
                        old = json.loads(blob.decode("ascii"), object_pairs_hook=_pairs)
                        if not isinstance(old, dict):
                            raise ValueError("BAD_CLAIM_SCHEMA")
                        if old.get("utc_day") != self.document["utc_day"]:
                            continue
                        if old.get("purpose") == "ROLLOUT":
                            if not isinstance(old.get("slot_sha256"), str):
                                raise ValueError("UNKNOWN_ROLLOUT_SLOT")
                            if old["slot_sha256"] == self.slot_sha256:
                                raise AllowanceRejected("ALLOWANCE_SLOT_ALREADY_CONSUMED")
                except AllowanceRejected:
                    raise
                except (OSError, ValueError, TypeError, UnicodeError):
                    raise AllowanceRejected("ALLOWANCE_CONSUMPTION_UNAVAILABLE") from None
                slot_path = ledger_root / ("slot-" + self.slot_sha256 + ".consumed.json")
                slot_claim = json.dumps({
                    "schema": "consumed-publication-slot-v1",
                    "schedule_slot": self.slot_original, "slot_sha256": self.slot_sha256,
                    "allowance_sha256": self.document_sha256,
                    "launch_utc": self.launch.launch_utc.isoformat().replace("+00:00", "Z")
                }, sort_keys=True, separators=(",", ":")).encode("ascii")
                create_durable_claim(slot_path, slot_claim, "ALLOWANCE_SLOT_ALREADY_CONSUMED")
                self.slot_receipt_path = slot_path
                self.slot_receipt_sha256 = digest(slot_claim)
        self.counts = counts
        self.receipt_path = receipt_path
        self.receipt_sha256 = digest(receipt)
        self.check_launch(now, next(name for name, count in counts.items() if count))

    def check_launch(self, now: datetime, product: str) -> None:
        """After reservation, recheck UTC day, immutability and launch counters.

        Expiry bounds LOAD and RESERVE, not a legitimately admitted serial PUT
        sequence. No midnight rollover, target mutation or over-plan launch is
        permitted, even after successful reservation.
        """
        self.check_day(now)
        self._check_immutable_inputs()
        if self.counts is None or self.receipt_path is None or self.receipt_sha256 is None:
            raise AllowanceRejected("ALLOWANCE_RESERVATION_REQUIRED")
        try:
            policy._safe_path(self.receipt_path)
            if digest(self.receipt_path.read_bytes()) != self.receipt_sha256:
                raise AllowanceRejected("ALLOWANCE_CONSUMPTION_CHANGED")
        except (OSError, ValueError) as error:
            if isinstance(error, AllowanceRejected):
                raise
            raise AllowanceRejected("ALLOWANCE_CONSUMPTION_CHANGED") from None
        if self.purpose == "ROLLOUT":
            if self.slot_receipt_path is None or self.slot_receipt_sha256 is None:
                raise AllowanceRejected("ALLOWANCE_RESERVATION_REQUIRED")
            try:
                policy._safe_path(self.slot_receipt_path)
                if digest(self.slot_receipt_path.read_bytes()) != self.slot_receipt_sha256:
                    raise AllowanceRejected("ALLOWANCE_SLOT_CONSUMPTION_CHANGED")
            except (OSError, ValueError):
                raise AllowanceRejected("ALLOWANCE_SLOT_CONSUMPTION_CHANGED") from None
        if product not in self.counts or self.launched[product] >= self.counts[product]:
            raise AllowanceRejected("ALLOWANCE_LAUNCH_PLAN_EXHAUSTED")

    def record_launch(self, product: str) -> None:
        # Called immediately after the ordinary durable partition authorization.
        self.launched[product] += 1
