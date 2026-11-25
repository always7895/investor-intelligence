"""Operator-approved recovery only; never a normal-publisher regression bypass.

An offline preview computes B = 3*object_count + 1. Execution requires an exact
approval digest, a named historical confirmation, the current remote preimage,
fresh quiescence and a purpose-specific one-use allowance. Objects get bounded
retries; the serving pointer gets ONE attempt. Any unconfirmed pointer outcome
requires containment and new classification, never an automatic retry/rollback.
"""
from __future__ import annotations

import argparse
import contextlib
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from typing import Callable

import publication_allowance as allowance_policy
from publication_allowance import ApprovedAllowance, AllowanceRejected
import ranking_write_policy as write_policy
import sealed_product_policy as products
import sync_sealed_snapshot_kv as sync
import top20_carry_forward as carry

ROOT = Path(__file__).resolve().parents[1]
OPERATION_MUTEX = r"Local\InvestorIntelligence_V213_R75_OPERATION"
MAX_OPERAND_BYTES = 32 * 1024 * 1024
SOURCE_OPERANDS = (
    "scripts/recover_confirmed_sealed_snapshot.py", "scripts/publication_allowance.py",
    "scripts/sync_sealed_snapshot_kv.py", "scripts/ranking_write_policy.py",
    "scripts/sealed_product_policy.py", "scripts/top20_carry_forward.py",
    "scripts/v213_operation_lock.ps1",
)
HEX = re.compile(r"[0-9a-f]{64}\Z")


class RecoveryRefused(ValueError):
    """Only internally chosen reason codes are emitted, never input contents."""


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _read(path: Path, limit=allowance_policy.MAX_DOCUMENT_BYTES) -> bytes:
    try:
        path = carry.plain_path(path)
        with path.open("rb") as stream:
            raw = stream.read(limit + 1)
        if len(raw) > limit:
            raise RecoveryRefused("RECOVERY_OPERAND_TOO_LARGE")
        return raw
    except RecoveryRefused:
        raise
    except (OSError, ValueError):
        raise RecoveryRefused("RECOVERY_OPERAND_UNAVAILABLE") from None


def _document(raw: bytes) -> dict:
    try:
        result = json.loads(raw.decode("utf-8"), object_pairs_hook=allowance_policy._pairs)
        if not isinstance(result, dict):
            raise ValueError()
        return result
    except (ValueError, UnicodeError):
        raise RecoveryRefused("RECOVERY_DOCUMENT_INVALID") from None


def source_fingerprint() -> str:
    content = {relative: digest(_read(ROOT / relative, MAX_OPERAND_BYTES)) for relative in SOURCE_OPERANDS}
    return digest(json.dumps(content, sort_keys=True, separators=(",", ":")).encode("ascii"))


def load_target(run_dir: Path, confirmation_path: Path) -> dict:
    """Require exact immutable bytes and a genuine previously confirmed ranking."""
    run_dir = carry.plain_path(run_dir)
    object_raw = _read(run_dir / "objects.json", MAX_OPERAND_BYTES)
    pointer_raw = _read(run_dir / "pointer.raw.json")
    confirmation_raw = _read(confirmation_path)
    objects, pointer, confirmation = map(_document, (object_raw, pointer_raw, confirmation_raw))
    run = pointer.get("run_id")
    if (not isinstance(run, str) or not carry.RUN_ID.fullmatch(run) or run_dir.name != run
            or set(confirmation) != {"schema_version", "run_id", "objects_sha256", "pointer_sha256"}
            or type(confirmation["schema_version"]) is not int or confirmation["schema_version"] != 1
            or confirmation["run_id"] != run or confirmation["objects_sha256"] != digest(object_raw)
            or confirmation["pointer_sha256"] != digest(pointer_raw)):
        raise RecoveryRefused("RECOVERY_TARGET_CONFIRMATION_MISMATCH")
    if pointer_raw != pointer_raw.strip() or not objects or not all(
            isinstance(key, str) and isinstance(body, str) and not body.endswith(("\r", "\n"))
            for key, body in objects.items()):
        raise RecoveryRefused("RECOVERY_TARGET_INVALID")
    try:
        detail = products.parts(objects, pointer)
        expected = set(detail["physical"]) | {f"snapshot:{run}:" + carry.SEALED_MANIFEST_KEY}
        if set(objects) != expected or "snapshot:current" in objects:
            raise ValueError()
        if set(detail["core"]) != set(products.core_keys()) or carry.ranking_from_objects(objects, pointer) is None:
            raise ValueError()
        if any(key.startswith(sync.BLOB_PREFIX) and digest(body.encode()) != key[len(sync.BLOB_PREFIX):]
               for key, body in objects.items()):
            raise ValueError()
        products.instant(pointer["promoted_at"])
    except (ValueError, KeyError, TypeError):
        raise RecoveryRefused("RECOVERY_TARGET_INVALID") from None
    plan = products.write_plan(objects, pointer, {}, datetime.now(timezone.utc), sync.ATTEMPTS, sync.BLOB_REUSE_SECONDS)
    # Restore all sealed objects, including inherited core and old blobs. Never
    # let a reuse ledger or assumed TTL reduce the recovery reserve.
    counts = {"ranking": 0, "market": 0}
    for key in objects:
        counts[plan["assignment"][key]] += sync.ATTEMPTS
    counts[plan["assignment"]["snapshot:current"]] += 1
    return {"run_dir": run_dir, "run": run, "objects": objects, "pointer": pointer,
            "pointer_text": pointer_raw.decode("utf-8"), "objects_sha256": digest(object_raw),
            "pointer_sha256": digest(pointer_raw), "confirmation_raw": confirmation_raw,
            "confirmation_sha256": digest(confirmation_raw), "counts": counts,
            "assignment": plan["assignment"], "worst_case_puts": sum(counts.values())}


def preview(run_dir: Path, confirmation_path: Path) -> dict:
    target = load_target(run_dir, confirmation_path)
    return {"schema": "sealed-recovery-preview-v1", "object_count": len(target["objects"]),
            "worst_case_cli_launches": 5 * len(target["objects"]) + 6,
            "object_attempt_ceiling": sync.ATTEMPTS, "pointer_attempt_ceiling": 1,
            "worst_case_puts": target["worst_case_puts"], "partition_reservations": target["counts"],
            "objects_sha256": target["objects_sha256"], "pointer_sha256": target["pointer_sha256"],
            "confirmation_sha256": target["confirmation_sha256"], "source_fingerprint_sha256": source_fingerprint()}


@contextlib.contextmanager
def operation_lock(*, mutex_name: str = OPERATION_MUTEX):
    """Acquire the same session-scoped mutex used by the existing publisher.

    A fresh controller quiescence proof must cover every session and unknown
    writer. This mutex alone is NOT a cross-session/process inventory proof.
    An abandoned lock is refused because its previous transaction is unknown.
    """
    if os.name != "nt" or (os.environ.get("V213_TEST_MUTEX_MUST_BE_ISOLATED") == "1" and mutex_name == OPERATION_MUTEX):
        raise RecoveryRefused("RECOVERY_OPERATION_LOCK_UNAVAILABLE")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = (ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p)
    kernel.CreateMutexW.restype = ctypes.c_void_p
    kernel.WaitForSingleObject.argtypes = (ctypes.c_void_p, ctypes.c_uint32)
    kernel.WaitForSingleObject.restype = ctypes.c_uint32
    kernel.ReleaseMutex.argtypes = (ctypes.c_void_p,)
    kernel.ReleaseMutex.restype = ctypes.c_bool
    kernel.CloseHandle.argtypes = (ctypes.c_void_p,)
    kernel.CloseHandle.restype = ctypes.c_bool
    handle = kernel.CreateMutexW(None, False, mutex_name)
    if not handle:
        raise RecoveryRefused("RECOVERY_OPERATION_LOCK_UNAVAILABLE")
    owned = False
    try:
        result = kernel.WaitForSingleObject(handle, 0)
        owned = result in (0, 0x80)
        if result == 0x80:
            raise RecoveryRefused("RECOVERY_ABANDONED_OPERATION_REQUIRES_CLASSIFICATION")
        if result != 0:
            raise RecoveryRefused("RECOVERY_OPERATION_LOCK_BUSY")
        yield
    finally:
        if owned:
            kernel.ReleaseMutex(handle)
        kernel.CloseHandle(handle)


class RecoveryFence:
    def __init__(self, target: dict, approval_path: Path, approval_sha256: str, quiescence_path: Path,
                 allowance_path: Path, now: datetime):
        self.target = target
        self.approval_path = Path(approval_path)
        self.quiescence_path = Path(quiescence_path)
        self.approval_sha256 = approval_sha256
        if not isinstance(approval_sha256, str) or not HEX.fullmatch(approval_sha256):
            raise RecoveryRefused("RECOVERY_APPROVAL_DIGEST_REQUIRED")
        approval_raw = _read(self.approval_path)
        if digest(approval_raw) != approval_sha256:
            raise RecoveryRefused("RECOVERY_APPROVAL_DIGEST_MISMATCH")
        self.document = _document(approval_raw)
        required = {"schema", "operator_authorized", "classification", "target_run", "forward_run",
                    "remote_preimage_sha256", "target_confirmation_sha256",
                    "allowance_sha256", "source_fingerprint_sha256", "utc_day", "valid_from", "valid_until"}
        doc = self.document
        if (set(doc) != required or doc["schema"] != "sealed-recovery-approval-v1"
                or doc["operator_authorized"] is not True or doc["classification"] != "CONFIRMED_NEW_INCORRECT"):
            raise RecoveryRefused("RECOVERY_NOT_AUTHORIZED_FOR_CLASSIFIED_STATE")
        if (doc["target_run"] != target["run"] or not isinstance(doc["forward_run"], str)
                or not carry.RUN_ID.fullmatch(doc["forward_run"]) or doc["forward_run"] == target["run"]
                or doc["target_confirmation_sha256"] != target["confirmation_sha256"]):
            raise RecoveryRefused("RECOVERY_WRONG_TARGET")
        if any(not isinstance(doc[name], str) or not HEX.fullmatch(doc[name]) for name in (
                "remote_preimage_sha256", "target_confirmation_sha256",
                "allowance_sha256", "source_fingerprint_sha256")):
            raise RecoveryRefused("RECOVERY_APPROVAL_INVALID")
        if doc["source_fingerprint_sha256"] != source_fingerprint():
            raise RecoveryRefused("RECOVERY_SOURCE_MISMATCH")
        self.allowance = ApprovedAllowance.load(allowance_path, now, purpose="RECOVERY")
        if self.allowance.document_sha256 != doc["allowance_sha256"]:
            raise RecoveryRefused("RECOVERY_ALLOWANCE_MISMATCH")
        self.check_control(now)

    def check_control(self, now: datetime) -> None:
        now = allowance_policy._now(now)
        doc = self.document
        if digest(_read(self.approval_path)) != self.approval_sha256:
            raise RecoveryRefused("RECOVERY_APPROVAL_CHANGED")
        try:
            start = allowance_policy._instant(doc["valid_from"])
            end = allowance_policy._instant(doc["valid_until"])
            if (now.date().isoformat() != doc["utc_day"] or not start <= now < end
                    or start.date().isoformat() != doc["utc_day"] or end.date().isoformat() != doc["utc_day"]
                    or not 0 < (end - start).total_seconds() <= allowance_policy.MAX_VALIDITY_SECONDS):
                raise ValueError()
        except (ValueError, TypeError):
            raise RecoveryRefused("RECOVERY_APPROVAL_EXPIRED_OR_WRONG_DAY") from None
    def check_quiescence(self, now: datetime) -> None:
        """Independently check a fresh controller receipt at two explicit gates.

        The approval pins identity, remote pre-image, code and budget, but NOT
        one short-lived quiescence digest across a long serial recovery. A new
        receipt can replace the prior receipt at the same approved path, while
        remaining schema-checked, recent and bounded by the approval window.
        """
        now = allowance_policy._now(now)
        self.check_control(now)
        proof = _document(_read(self.quiescence_path))
        if (set(proof) != {"schema", "writer_tasks_disabled", "running_writers", "unclassified_processes", "observed_at", "valid_until"}
                or proof["schema"] != "sealed-recovery-quiescence-v1" or proof["writer_tasks_disabled"] is not True
                or type(proof["running_writers"]) is not int or proof["running_writers"] != 0
                or type(proof["unclassified_processes"]) is not int or proof["unclassified_processes"] != 0):
            raise RecoveryRefused("RECOVERY_NOT_QUIESCENT")
        try:
            observed = allowance_policy._instant(proof["observed_at"])
            until = allowance_policy._instant(proof["valid_until"])
            if not observed <= now < until or not 0 < (until - observed).total_seconds() <= 300:
                raise ValueError()
        except (ValueError, TypeError):
            raise RecoveryRefused("RECOVERY_QUIESCENCE_EXPIRED") from None

    def check_launch(self, now: datetime, product: str) -> None:
        # Per-object launches remain bounded by the approved run and its budget.
        # The 300s quiescence snapshot is checked afresh at preflight/pointer,
        # not pinned or required to survive every serial object PUT/readback.
        self.check_control(now)
        self.allowance.check_launch(now, product)

    def record_launch(self, product: str) -> None:
        self.allowance.record_launch(product)

    def preimage(self) -> None:
        text = sync.client_get("snapshot:current")
        if text is None or digest(text.encode("utf-8")) != self.document["remote_preimage_sha256"]:
            raise RecoveryRefused("RECOVERY_REMOTE_PREIMAGE_MISMATCH")
        pointer = _document(text.encode("utf-8"))
        try:
            if (pointer.get("run_id") != self.document["forward_run"]
                    or not isinstance(pointer.get("seal_sha256"), str) or not HEX.fullmatch(pointer["seal_sha256"])
                    or products.instant(pointer["promoted_at"]) <= products.instant(self.target["pointer"]["promoted_at"])):
                raise ValueError()
        except (ValueError, KeyError, TypeError):
            raise RecoveryRefused("RECOVERY_REMOTE_STATE_NOT_CLASSIFIED_FORWARD") from None


def _create(path: Path, raw: bytes) -> None:
    path = carry.plain_path(path)
    with path.open("xb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())


@contextlib.contextmanager
def _sync_context(budget, reservation, fence):
    values = {"ACTIVE_WRITE_BUDGET": budget, "ACTIVE_WRITE_RESERVATION": reservation,
              "ACTIVE_APPROVED_ALLOWANCE": fence, "ACTIVE_ACCOUNT_PUT_CAP": None,
              "LAST_ADMISSION_REASON": None,
              "TOTAL_ATTEMPTS": 0, "PUT_ATTEMPTS": 0,
              "LAST_CALL": {"attempts": 0, "exit_code": None, "error_category": "NONE"},
              "LAST_CALL_DETAIL": {"http_status": None, "provider_code": None}, "LAST_ERROR": []}
    old = {name: getattr(sync, name) for name in values}
    try:
        for name, value in values.items():
            setattr(sync, name, value)
        yield
    finally:
        for name, value in old.items():
            setattr(sync, name, value)


def recover(run_dir: Path, confirmation_path: Path, approval_path: Path, approval_sha256: str,
            quiescence_path: Path, allowance_path: Path, *,
            clock: Callable[[], datetime] | None = None, lock_factory=None) -> dict:
    """No caller may interpret a non-SUCCEEDED outcome as authorization to retry."""
    started = time.monotonic()
    now = clock or (lambda: datetime.now(timezone.utc))
    lock_factory = lock_factory or operation_lock
    record = {"schema": "sealed-recovery-outcome-v1", "status": "FAILED", "phase": "INPUT",
              "reason": "RECOVERY_UNCONFIRMED", "pointer_state": "NOT_ATTEMPTED",
              "worst_case_puts": 0, "puts_attempted": 0, "objects_verified": 0}
    reservation = None
    try:
        target = load_target(run_dir, confirmation_path)
        record.update(worst_case_puts=target["worst_case_puts"], target_pointer_sha256=target["pointer_sha256"],
                      object_count=len(target["objects"]),
                      worst_case_cli_launches=5 * len(target["objects"]) + 6)
        fence = RecoveryFence(target, approval_path, approval_sha256, quiescence_path, allowance_path, now())
        with lock_factory():
            # Lock and fresh pinned control evidence precede all remote IO.
            record["phase"] = "PREFLIGHT"
            fence.check_quiescence(now())  # Fresh receipt before any remote IO/PUT.
            budget = write_policy.PublicationWriteBudget(sync.LEDGER.with_name("ranking-kv-write-budget.json"))
            reservation = write_policy.PublicationWriteReservation(budget, target["counts"])
            with _sync_context(budget, reservation, fence):
                fence.preimage()
                fence.preimage()
                fence.allowance.reserve_plan(target["run_dir"], target["objects"], target["pointer_text"],
                                              target["counts"], budget, sync.LEDGER.parent / "approved-allowances", now())
                if not reservation.authorize(now()):
                    raise AllowanceRejected("ALLOWANCE_DURABLE_RESERVATION_REFUSED")
                history = carry.plain_path(target["run_dir"].parent / ".recovery-history" / approval_sha256)
                history.mkdir(parents=True, exist_ok=False)
                _create(history / "target-confirmation.json", target["confirmation_raw"])
                # Preserve every overwritten control record byte-for-byte. No
                # historical confirmation is deleted to make an old run eligible.
                for name in (carry.CONFIRMED_NAME, carry.AMBIGUOUS_NAME):
                    original = carry.plain_path(target["run_dir"].parent / name)
                    if original.exists():
                        _create(history / ("before-" + name.lstrip(".")), _read(original))
                staged = history / "staged"
                staged.mkdir()
                entries = sorted(target["objects"].items())
                record["phase"] = "OBJECT_PUT"
                for index, (key, body) in enumerate(entries):
                    fence.check_control(now())
                    path = staged / (str(index) + ".bin")
                    _create(path, body.encode("utf-8"))
                    reservation.select(target["assignment"][key])
                    if not sync.client_put(key, path, sync.BLOB_TTL_SECONDS if key.startswith(sync.BLOB_PREFIX)
                                           else sync.RUN_KEY_TTL_SECONDS):
                        if sync.LAST_ADMISSION_REASON is not None:
                            raise AllowanceRejected(sync.LAST_ADMISSION_REASON)
                        raise RecoveryRefused("RECOVERY_OBJECT_PUT_FAILED")
                record["phase"] = "OBJECT_READBACK"
                for key, body in entries:
                    value = sync.client_get(key)
                    if value is None or digest(value.encode()) != digest(body.encode()):
                        raise RecoveryRefused("RECOVERY_OBJECT_READBACK_FAILED")
                    record["objects_verified"] += 1
                record["phase"] = "POINTER_PREFLIGHT"
                fence.check_control(now())
                fence.preimage()  # remote custody must still be the approved forward preimage
                fence.check_quiescence(now())  # Fresh/replaced proof directly before pointer.
                record["phase"] = "POINTER_PUT"
                pointer_file = staged / "pointer.bin"
                _create(pointer_file, target["pointer_text"].encode("utf-8"))
                carry.mark_pointer_pending(target["run_dir"])
                reservation.select(target["assignment"]["snapshot:current"])
                before = sum(reservation.attempted.values())
                try:
                    # Deliberately NOT client_put / _run_with_retry. A pointer
                    # launch that loses confirmation must never be repeated here.
                    result = sync._run_cli(["kv", "key", "put", "snapshot:current", "--path", str(pointer_file),
                                            "--namespace-id", sync.NS, sync.REMOTE])
                    if result.returncode != 0:
                        raise RecoveryRefused("RECOVERY_POINTER_UNCONFIRMED")
                finally:
                    if sum(reservation.attempted.values()) > before:
                        record["pointer_state"] = "ATTEMPTED_UNCONFIRMED"
                record["phase"] = "POINTER_READBACK"
                value = sync.client_get("snapshot:current")
                if value is None or digest(value.encode()) != target["pointer_sha256"]:
                    raise RecoveryRefused("RECOVERY_POINTER_UNCONFIRMED")
                for key, body in entries:
                    value = sync.client_get(key)
                    if value is None or digest(value.encode()) != digest(body.encode()):
                        raise RecoveryRefused("RECOVERY_POST_POINTER_OBJECT_UNCONFIRMED")
                value = sync.client_get("snapshot:current")
                if value is None or digest(value.encode()) != target["pointer_sha256"]:
                    raise RecoveryRefused("RECOVERY_POINTER_UNCONFIRMED")
                record["pointer_state"] = "READBACK_CONFIRMED"
                record["phase"] = "LOCAL_CONFIRMATION"
                # Last immutability check before refreshing the serving-proof
                # record; old data/report/pointer timestamps never change.
                fence.allowance._check_immutable_inputs()
                carry.confirm_snapshot(target["run_dir"])
                confirmed = _read(target["run_dir"].parent / carry.CONFIRMED_NAME)
                if digest(confirmed) != target["confirmation_sha256"]:
                    raise RecoveryRefused("RECOVERY_LOCAL_CONFIRMATION_MISMATCH")
                _create(history / "after-confirmation.json", confirmed)
                record.update(status="SUCCEEDED", phase="COMPLETE", reason="NONE")
    except AllowanceRejected as error:
        record["reason"] = error.reason
    except RecoveryRefused as error:
        record["reason"] = str(error)
        if (record["phase"] == "POINTER_PREFLIGHT"
                and record["pointer_state"] == "NOT_ATTEMPTED"):
            # Objects may already have been written; neither rollback nor
            # additional PUT is safe until the controller reclassifies state.
            record["status"] = "NEEDS_RECLASSIFY"
            record["next_action"] = "CONTAIN_AND_RECLASSIFY"
    except (sync.CliUnavailable, sync.WriteBudgetUnavailable):
        record["reason"] = "RECOVERY_LOCAL_LAUNCH_UNAVAILABLE"
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        record["reason"] = "RECOVERY_LOCAL_OR_REMOTE_UNCONFIRMED"
    except Exception:
        record["reason"] = "RECOVERY_UNKNOWN_STATE_CONTAINMENT_REQUIRED"
    finally:
        if reservation is not None:
            record["puts_attempted"] = sum(reservation.attempted.values())
            record["partition_reserved"] = reservation.reserved_by_product
        record["wall_elapsed_seconds"] = round(time.monotonic() - started, 6)
    return record


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--preview", action="store_true")
    modes.add_argument("--execute", action="store_true")
    parser.add_argument("--target-run-dir", required=True, type=Path)
    parser.add_argument("--confirmation-receipt", required=True, type=Path)
    parser.add_argument("--approval", type=Path)
    parser.add_argument("--approval-sha256")
    parser.add_argument("--quiescence-receipt", type=Path)
    parser.add_argument("--approved-allowance", type=Path)
    parser.add_argument("--outcome-path", type=Path)
    args = parser.parse_args(argv)
    if args.execute and any(value is None for value in (args.approval, args.approval_sha256,
            args.quiescence_receipt, args.approved_allowance, args.outcome_path)):
        parser.error("RECOVERY_EXECUTION_ARGUMENTS_REQUIRED")
    stream = None
    try:
        if args.outcome_path is not None:
            stream = carry.plain_path(args.outcome_path).open("x", encoding="utf-8", newline="\n")
        record = preview(args.target_run_dir, args.confirmation_receipt) if args.preview else recover(
            args.target_run_dir, args.confirmation_receipt, args.approval, args.approval_sha256,
            args.quiescence_receipt, args.approved_allowance)
        if stream is not None:
            json.dump(record, stream, sort_keys=True, separators=(",", ":"))
            stream.write("\n"); stream.flush(); os.fsync(stream.fileno())
        print(json.dumps(record, sort_keys=True, separators=(",", ":")))
        return 0 if args.preview or record["status"] == "SUCCEEDED" else 1
    except (OSError, ValueError):
        print('{"status":"FAILED","reason":"RECOVERY_OPERAND_OR_OUTCOME_UNAVAILABLE"}')
        return 1
    finally:
        if stream is not None:
            stream.close()


if __name__ == "__main__":
    raise SystemExit(main())
