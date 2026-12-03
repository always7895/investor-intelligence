"""Locked-CLI sealed sync and read-only freshness observations.

Objects -> all-object readback -> pointer LAST -> pointer readback. Failures
never manufacture success; a failed pointer call/readback leaves its state
unconfirmed, not "untouched". CLI streams stay in memory and only fixed safe
categories/counters are emitted. No login, credential inspection or install.
The complete non-reused-object + pointer plan reserves every bounded PUT attempt
before any upload against 400/day (1000 free minus 600 for other products). A quota
stop retains a confirmed historical ranking; UTC midnight admits the next due plan.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLOUD_DIR = ROOT / "cloud"
NS = "96142af40b5d4213862d5483fe3a66da"
REMOTE = "--remote"
ATTEMPTS = 3
RETRY_SECONDS = 5.0
LAST_ERROR: list[str] = []
LAST_CALL: dict = {"attempts": 0, "exit_code": None, "error_category": "NONE"}
LAST_CALL_DETAIL: dict = {"http_status": None, "provider_code": None}
TOTAL_ATTEMPTS = 0
PUT_ATTEMPTS = 0
ACTIVE_WRITE_BUDGET = None
ACTIVE_WRITE_RESERVATION = None
ACTIVE_APPROVED_ALLOWANCE = None
ACTIVE_ACCOUNT_PUT_CAP = None
# Friend-write reserve: 0, or AccountPutCap.FRIEND_RESERVE_PUTS in all_friends
# Worker mode. Set by the V342 cycle from the deployed Worker config; never
# reset by main() so the reserve survives the per-run state reset.
ACTIVE_FRIEND_RESERVE = 0
# v3.4.2 unsigned scheduled publication: an in-process PutGate (enable file +
# UTC-day PUT ledger, scripts/v342_put_ledger.py) set only by v342_cycle. It is
# never reachable from the CLI and is reset by the caller, not by main().
ACTIVE_PUT_GATE = None
LAST_ADMISSION_REASON = None
BLOB_PREFIX = "blob:v1:"
RUN_KEY_TTL_SECONDS = 14 * 86400
BLOB_TTL_SECONDS = 30 * 86400
BLOB_REUSE_SECONDS = 20 * 86400
LEDGER = ROOT / "data" / "cache" / "kv-blob-ledger.json"
RUN_ID = re.compile(r"\d{8}T\d{6}Z-[0-9a-f]{12}")
KV_DAILY_LIMIT = "DAILY_KV_LIMIT"
TRANSIENT_CATEGORIES = {"NETWORK_FAILURE", "TRANSIENT_HTTP", "TIMEOUT"}
# Wrangler's KV value GET reports any non-OK HTTP answer as "Failed to fetch <url> - <status>: <text>"
# (wrangler-dist fetchKVGetValueBase); only the three-digit status is ever read from that line.
KV_GET_HTTP_STATUS = re.compile(r"Failed to fetch \S+ - (\d{3}):")
# A rejected credential gets the same bounded attempts with a longer wait: every rejection in the Wrangler logs of
# 2026-10-16/17 (KV GETs answered 401, count not kept in the evidence; 5 KV PUTs answered code 10000) came from the invocation that had just
# refreshed the expired OAuth token, and the next invocation succeeded with the stored token. Same credential, no fallback.
AUTH_RETRY_SECONDS = 15.0

import ranking_write_policy as write_policy
import top20_carry_forward as carry
from publication_allowance import ApprovedAllowance, AllowanceRejected
import rollout_schedule_evidence as rollout_evidence


class CliUnavailable(RuntimeError):
    """A local locked CLI could not be selected; no CLI launch occurred."""


class WriteBudgetUnavailable(RuntimeError):
    """The next controlled PUT launch has no full remaining-plan authorization."""


def _cli_command() -> list[str]:
    """Use the already-installed Wrangler matching BOTH manifest and lock.

    Reuse managed Node selection; never use npx --yes or install a dependency.
    Missing or mismatched components are an explicit unavailable outcome.
    """
    try:
        declared = json.loads((CLOUD_DIR / "package.json").read_text(encoding="utf-8"))["devDependencies"]["wrangler"]
        locked = json.loads((CLOUD_DIR / "package-lock.json").read_text(encoding="utf-8"))["packages"]["node_modules/wrangler"]["version"]
        package = CLOUD_DIR / "node_modules" / "wrangler"
        installed = json.loads((package / "package.json").read_text(encoding="utf-8"))["version"]
        cli = package / "bin" / "wrangler.js"
        node = os.getenv("PROJECT_NODE") or os.getenv("NODE_FOR_RUNNER") or shutil.which("node")
        if not node or not Path(node).is_file() or not cli.is_file() or declared != locked or installed != locked:
            raise CliUnavailable()
        return [str(Path(node).resolve()), str(cli)]
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise CliUnavailable() from error


def _run_cli(args: list[str]) -> subprocess.CompletedProcess:
    command = _cli_command()
    # Resolve local prerequisites FIRST, then check the day immediately before
    # launching each PUT/retry. No additional Python/CLI retry wrapper is used.
    if args[:3] == ["kv", "key", "put"]:
        # Covers forward objects, retries, and the recovery ONE-SHOT pointer,
        # which calls _run_cli directly. An unsigned/normal path cannot PUT.
        if ACTIVE_PUT_GATE is not None and ACTIVE_APPROVED_ALLOWANCE is None:
            # v3.4.2 unsigned mode: enable file + durable UTC-day PUT reservation
            # BEFORE this launch, then the unchanged partition reservation.
            if ACTIVE_WRITE_RESERVATION is None:
                raise WriteBudgetUnavailable("V342_PARTITION_RESERVATION_REQUIRED")
            if not ACTIVE_PUT_GATE.permit():
                raise WriteBudgetUnavailable("V342_PUT_GATE_STOP")
            if not ACTIVE_WRITE_RESERVATION.launch(ACTIVE_PUT_GATE.now()):
                raise WriteBudgetUnavailable("V342_PARTITION_RESERVATION_EXHAUSTED")
        else:
            if ACTIVE_APPROVED_ALLOWANCE is None or ACTIVE_WRITE_RESERVATION is None:
                raise WriteBudgetUnavailable("G2_950_SIGNED_COUNTER_REQUIRED")
            now = datetime.now(timezone.utc)
            ACTIVE_APPROVED_ALLOWANCE.check_launch(now, ACTIVE_WRITE_RESERVATION.selected)
            # A RecoveryFence keeps its own approval in .document; the signed cap lives on the allowance it wraps.
            cap = getattr(ACTIVE_APPROVED_ALLOWANCE, "allowance", ACTIVE_APPROVED_ALLOWANCE).document.get("put_cap")
            if (not isinstance(cap, dict) or cap.get("schema") != "G2_DAILY_PUT_CAP_V1"
                    or cap.get("utc_day") != now.date().isoformat() or cap.get("ceiling") != 950):
                raise WriteBudgetUnavailable("G2_950_SIGNED_COUNTER_REQUIRED")
            if not ACTIVE_WRITE_RESERVATION.launch(now):
                raise WriteBudgetUnavailable("G2_950_PARTITION_RESERVATION_EXHAUSTED")
            global ACTIVE_ACCOUNT_PUT_CAP
            if ACTIVE_ACCOUNT_PUT_CAP is None:
                ACTIVE_ACCOUNT_PUT_CAP = write_policy.AccountPutCap(
                    LEDGER.with_name("account-kv-put-cap.json"), reserve=ACTIVE_FRIEND_RESERVE)
            if not ACTIVE_ACCOUNT_PUT_CAP.claim(cap.get("baseline_u"), now):
                if ACTIVE_WRITE_BUDGET is not None:
                    ACTIVE_WRITE_BUDGET.stop_until_reset(now)
                raise WriteBudgetUnavailable("G2_950_DAILY_PUT_STOP_CONTAIN")
            ACTIVE_APPROVED_ALLOWANCE.record_launch(ACTIVE_WRITE_RESERVATION.selected)
    return subprocess.run(
        [*command, *args], cwd=str(CLOUD_DIR), capture_output=True,
        text=True, encoding="utf-8", errors="replace", timeout=300,
    )


def _known_error_markers(stdout: str, stderr: str) -> tuple[set[int], bool]:
    """Cloudflare failure envelopes / Wrangler markers, NOT bare numbers.

    Full JSON or a JSON log line must be a success:false/errors envelope to
    contribute numeric codes. A named exception envelope/class marker is also
    recognized. Bare counters and unstructured numeric fragments prove nothing.
    """
    codes: set[int] = set()
    auth_class = False
    for stream in (stdout or "", stderr or ""):
        text = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", stream)
        codes.update(int(code) for code in re.findall(r"\[\s*code\s*:\s*(10000|10048)\s*\]", text, re.IGNORECASE))
        if re.search(r"(?m)^\s*AuthenticationError(?:\s*:|\s*$)|\[ERROR\][^\r\n]*\bAuthenticationError\b", text, re.IGNORECASE):
            auth_class = True
        for candidate in [text, *text.splitlines()]:
            try:
                envelope = json.loads(candidate)
            except (ValueError, TypeError):
                continue
            if not isinstance(envelope, dict):
                continue
            if envelope.get("success") is False and isinstance(envelope.get("errors"), list):
                for error in envelope["errors"]:
                    if isinstance(error, dict) and type(error.get("code")) is int:
                        codes.add(error["code"])
            if envelope.get("name") == "AuthenticationError" and (
                    isinstance(envelope.get("message"), str) or isinstance(envelope.get("stack"), str)):
                auth_class = True
    return codes, auth_class


def classify_cli_error(stdout: str, stderr: str) -> str:
    """Classification only: never return any fragment of either CLI stream."""
    text = f"{stdout or ''}\n{stderr or ''}"
    codes, auth_class = _known_error_markers(stdout, stderr)
    if 10000 in codes or auth_class:
        return "AUTHENTICATION_ERROR"
    if 10048 in codes or re.search(r"\[ERROR\][^\r\n]*\bfree usage limit\b", text, re.IGNORECASE):
        return KV_DAILY_LIMIT
    # Cloudflare's own transient answer on a KV call, "Upstream service unavailable [code: 7009]" (V14: the 2026-10-17
    # 13:12Z and 14:12Z object PUTs, each the only failed call of its cycle): the named transient retries apply.
    if re.search(r"\[\s*code\s*:\s*7009\s*\]", text):
        return "TRANSIENT_HTTP"
    if re.search(r"\b(?:ETIMEDOUT|ECONNRESET|ECONNREFUSED|EAI_AGAIN|ENETUNREACH|FetchError)\b|fetch failed|network error", text, re.IGNORECASE):
        return "NETWORK_FAILURE"
    if re.search(r"(?:HTTP(?:\s+status)?|status(?:\s+code)?)[\s:=]+(?:429|5\d\d)\b", text, re.IGNORECASE):
        return "TRANSIENT_HTTP"
    status = _kv_get_http_status(stdout, stderr)
    if status is not None and (status == 429 or 500 <= status <= 599):
        return "TRANSIENT_HTTP"
    return "UNKNOWN"


def _kv_get_http_status(stdout: str, stderr: str) -> int | None:
    match = KV_GET_HTTP_STATUS.search(f"{stdout or ''}\n{stderr or ''}")
    return int(match.group(1)) if match else None



def _cli_failure_detail(stdout: str, stderr: str) -> dict:
    """Only explicit, bounded numeric markers from the final CLI attempt.

    A provider code is never translated into an inferred HTTP status. Missing
    or conflicting markers remain null; no stream fragment is retained.
    """
    text = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", f"{stdout or ''}\n{stderr or ''}")
    codes, _ = _known_error_markers(stdout, stderr)
    codes.update(int(value) for value in re.findall(r"\[\s*code\s*:\s*(\d{1,6})\s*\]", text, re.IGNORECASE))
    codes = {value for value in codes if type(value) is int and 1 <= value <= 999999}
    statuses = {int(value) for value in re.findall(
        r"\b(?:HTTP(?:\s+status)?|status(?:\s+code)?)[\s:=]+([1-5]\d\d)\b", text, re.IGNORECASE)}
    statuses.update(int(value) for value in KV_GET_HTTP_STATUS.findall(text) if 100 <= int(value) <= 599)
    # Each stream can contain its own full pretty-printed JSON envelope.
    # Concatenating stdout with unrelated stderr breaks json.loads on stdout.
    for stream in (stdout or "", stderr or ""):
        clean = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", stream)
        for candidate in [clean, *clean.splitlines()]:
            try:
                envelope = json.loads(candidate)
            except (ValueError, TypeError):
                continue
            if isinstance(envelope, dict) and envelope.get("success") is False:
                for field in ("status", "status_code", "statusCode"):
                    value = envelope.get(field)
                    if type(value) is int and 100 <= value <= 599:
                        statuses.add(value)
    return {"http_status": next(iter(statuses)) if len(statuses) == 1 else None,
            "provider_code": next(iter(codes)) if len(codes) == 1 else None}


def _credential_rejected(category: str, p: subprocess.CompletedProcess) -> bool:
    """An authentication rejection: code 10000/AuthenticationError, or a KV GET answered 401 (still reported UNKNOWN)."""
    return category == "AUTHENTICATION_ERROR" or (
        category == "UNKNOWN" and p.returncode is not None and _kv_get_http_status(p.stdout, p.stderr) == 401)


def _daily_limit(p: subprocess.CompletedProcess) -> bool:
    return classify_cli_error(p.stdout, p.stderr) == KV_DAILY_LIMIT


def _error_summary(p: subprocess.CompletedProcess) -> str:
    return classify_cli_error(p.stdout, p.stderr)


CRLF = chr(13) + chr(10)


def _blob_already_present(args: list[str]) -> bool:
    """True only for a blob:v1: key whose live value equals the staged file (a GET, never a PUT; any doubt = False)."""
    try:
        key = args[3]
        if not key.startswith(BLOB_PREFIX) or "--path" not in args:
            return False
        want = Path(args[args.index("--path") + 1]).read_bytes().decode("utf-8")
        got = _run_cli(["kv", "key", "get", key, "--namespace-id", NS, REMOTE])
        return got.returncode == 0 and got.stdout.rstrip(CRLF) == want.rstrip(CRLF)
    except (OSError, ValueError, IndexError, UnicodeError, CliUnavailable, WriteBudgetUnavailable, AllowanceRejected, subprocess.SubprocessError):
        return False


def _run_with_retry(args: list[str]) -> subprocess.CompletedProcess:
    global TOTAL_ATTEMPTS, PUT_ATTEMPTS, LAST_ADMISSION_REASON
    launched = 0
    is_put = args[:3] == ["kv", "key", "put"]
    authorized = 0
    LAST_ERROR.clear()
    for attempt in range(1, ATTEMPTS + 1):
        remaining_before = ACTIVE_WRITE_RESERVATION.remaining if is_put and ACTIVE_WRITE_RESERVATION is not None else None
        try:
            p = _run_cli(args)
            launched += 1
            category = "NONE" if p.returncode == 0 else _error_summary(p)
        except CliUnavailable:
            p = subprocess.CompletedProcess(args, None, "", "")
            category = "CLI_UNAVAILABLE"
        except AllowanceRejected as error:
            LAST_ADMISSION_REASON = error.reason
            p = subprocess.CompletedProcess(args, None, "", "")
            category = "WRITE_BUDGET_UNAVAILABLE"
        except WriteBudgetUnavailable:
            p = subprocess.CompletedProcess(args, None, "", "")
            category = "WRITE_BUDGET_UNAVAILABLE"
        except subprocess.TimeoutExpired as error:
            launched += 1
            out = error.stdout.decode("utf-8", "replace") if isinstance(error.stdout, bytes) else (error.stdout or "")
            err = error.stderr.decode("utf-8", "replace") if isinstance(error.stderr, bytes) else (error.stderr or "")
            p = subprocess.CompletedProcess(args, None, out, err)
            category = classify_cli_error(out, err)
            if category == "UNKNOWN":
                category = "TIMEOUT"
        except OSError:
            launched += 1  # an attempted launch, not a fabricated native exit
            p = subprocess.CompletedProcess(args, None, "", "")
            category = "CLI_LAUNCH_FAILED"
        if remaining_before is not None:
            authorized += remaining_before - ACTIVE_WRITE_RESERVATION.remaining
        LAST_CALL.update(attempts=launched, exit_code=p.returncode, error_category=category)
        LAST_CALL_DETAIL.update(_cli_failure_detail(p.stdout, p.stderr) if p.returncode != 0 else
                                {"http_status": None, "provider_code": None})
        if p.returncode == 0:
            break
        LAST_ERROR[:] = [category]
        # V343: a blob PUT that ended in a transient answer (504, code 7009, timeout, network) may still have landed.
        # Read the key back BEFORE any retry: identical bytes there mean done, and no second PUT is launched.
        if is_put and category in TRANSIENT_CATEGORIES and _blob_already_present(args):
            p = subprocess.CompletedProcess(args, 0, "", "")
            LAST_CALL.update(attempts=launched, exit_code=0, error_category="NONE")
            LAST_ERROR.clear()
            break
        # Quota/UNKNOWN/local launch failures are terminal. A named transient and a
        # rejected credential (AUTH_RETRY_SECONDS) get bounded retries; there is no credential/account fallback.
        rejected = _credential_rejected(category, p)
        if (category not in TRANSIENT_CATEGORIES and not rejected) or attempt == ATTEMPTS:
            break
        time.sleep((AUTH_RETRY_SECONDS if rejected else RETRY_SECONDS) * attempt)
    TOTAL_ATTEMPTS += launched
    if is_put and ACTIVE_WRITE_RESERVATION is not None and ACTIVE_APPROVED_ALLOWANCE is None:
        # Legacy mode had per-object retry reservations. Signed G2 uses ONE
        # bounded run-level retry pool and must never retire unused capacity here.
        ACTIVE_WRITE_RESERVATION.retire(ATTEMPTS - authorized)
    if is_put:
        PUT_ATTEMPTS += launched
    if LAST_CALL["error_category"] == KV_DAILY_LIMIT and ACTIVE_WRITE_BUDGET is not None:
        ACTIVE_WRITE_BUDGET.stop_until_reset(datetime.now(timezone.utc))
    return p


def client_put(key: str, local_path: Path, ttl: int | None = None) -> bool:
    # Absolute staged paths also work for an explicit SnapshotRoot outside ROOT.
    extra = ["--ttl", str(ttl)] if ttl else []
    p = _run_with_retry(["kv", "key", "put", key, "--path", str(local_path), "--namespace-id", NS, REMOTE, *extra])
    return p.returncode == 0


def client_get(key: str) -> str | None:
    p = _run_with_retry(["kv", "key", "get", key, "--namespace-id", NS, REMOTE])
    return p.stdout.rstrip("\r\n") if p.returncode == 0 else None


def load_ledger(path: Path | None = None) -> dict[str, float]:
    try:
        value = json.loads(carry.plain_path(path or LEDGER).read_text(encoding="utf-8"))
        return {str(k): float(v) for k, v in value.items()} if isinstance(value, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def save_ledger(ledger: dict[str, float], path: Path | None = None) -> None:
    path = carry.plain_path(path or LEDGER)
    horizon = time.time() - BLOB_TTL_SECONDS
    kept = {k: v for k, v in ledger.items() if v >= horizon}
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(kept), encoding="utf-8")
    temp.replace(path)


def sha(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


_COMMON_ERRORS = frozenset({
    "NONE", "AUTHENTICATION_ERROR", "DAILY_KV_LIMIT", "NETWORK_FAILURE", "TRANSIENT_HTTP",
    "TIMEOUT", "UNKNOWN", "CLI_UNAVAILABLE", "CLI_LAUNCH_FAILED", "LOCAL_IO_FAILURE", "OUTCOME_WRITE_FAILED",
})
OUTCOME_WIRE_VALUES = {
    "SYNC": {
        "status": frozenset({"FAILED", "SUCCEEDED", "RETAINED_LAST_GOOD"}),
        "phase": frozenset({"INPUT", "PREFLIGHT", "OBJECT_PUT", "OBJECT_READBACK", "POINTER_PUT",
                            "POINTER_READBACK", "LOCAL_LEDGER", "COMPLETE"}),
        "pointer_state": frozenset({"NOT_ATTEMPTED", "ATTEMPTED_UNCONFIRMED", "READBACK_CONFIRMED"}),
        "error_category": _COMMON_ERRORS | {"READBACK_MISMATCH", "INPUT_INVALID", "BOOTSTRAP_REQUIRED", "WRITE_BUDGET_UNAVAILABLE"},
        "retention_reason": frozenset({None, "NO_CHANGE", "WRITE_BUDGET", "DAILY_KV_LIMIT", "CANDIDATE_UNAVAILABLE"}),
    },
    "WATCHDOG": {
        "status": frozenset({"FAILED", "SUCCEEDED"}),
        "phase": frozenset({"INPUT", "POINTER_READ", "POINTER_PARSE", "REPORT_READ", "REPORT_PARSE", "COMPLETE"}),
        "pointer_state": frozenset({"NOT_ATTEMPTED"}),
        "error_category": _COMMON_ERRORS | {"PARSE_FAILED"},
        "retention_reason": frozenset({None}),
    },
}


def validate_outcome_wire(record: dict) -> None:
    fields = OUTCOME_WIRE_VALUES.get(record.get("operation"))
    if fields is None or any(record.get(field) not in values for field, values in fields.items()):
        raise ValueError("OUTCOME_WIRE_INVALID")


def _outcome(operation: str) -> dict:
    return {"schema_version": 1, "operation": operation, "status": "FAILED",
            "phase": "INPUT", "error_category": "UNKNOWN", "pointer_state": "NOT_ATTEMPTED",
            "run_id": "", "cli_attempts_total": 0, "last_cli_attempts": 0,
            "last_cli_exit_code": None, "objects_uploaded": 0, "objects_reused": 0,
            "objects_verified": 0, "failed_objects": [], "writes_reserved": 0,
            "writes_attempted": 0, "ranking_allowance": 400, "market_allowance": 600, "daily_limit": 1000,
            "ranking_writes_reserved": 0, "market_writes_reserved": 0,
            "ranking_writes_attempted": 0, "market_writes_attempted": 0,
            "retention_reason": None, "retained_run_id": None}


def _finish_call(record: dict, category: str | None = None) -> None:
    record.update(cli_attempts_total=TOTAL_ATTEMPTS, last_cli_attempts=LAST_CALL["attempts"],
                  last_cli_exit_code=LAST_CALL["exit_code"],
                  error_category=category or LAST_CALL["error_category"])
    record["writes_attempted"] = PUT_ATTEMPTS
    if ACTIVE_WRITE_RESERVATION is not None:
        record["writes_reserved"] = ACTIVE_WRITE_RESERVATION.reserved
        for product, count in ACTIVE_WRITE_RESERVATION.reserved_by_product.items():
            record[product + "_writes_reserved"] = count
        for product, count in ACTIVE_WRITE_RESERVATION.attempted.items():
            record[product + "_writes_attempted"] = count
    if LAST_ADMISSION_REASON is not None:
        record["admission_reason"] = LAST_ADMISSION_REASON



def _record_failed_object(record: dict, key: str) -> None:
    """Sync stops at its first failed object: at most one fixed-shape detail.

    Prefixes omit key suffixes; v213 families are validated and bounded.
    A readback mismatch after a successful CLI has null numeric error fields.
    """
    if record["failed_objects"]:
        return
    if key.startswith(BLOB_PREFIX):
        kind = BLOB_PREFIX
    elif key.startswith("snapshot:"):
        kind = "snapshot:"
    elif key.startswith("v213:"):
        family = key.split(":", 2)[1]
        kind = "v213:" + family if re.fullmatch(r"[a-z0-9_-]{1,32}", family) else "v213:other"
    else:
        kind = "unknown"
    record["failed_objects"].append({
        "key_kind": kind, "http_status": LAST_CALL_DETAIL["http_status"],
        "provider_code": LAST_CALL_DETAIL["provider_code"], "attempt_count": LAST_CALL["attempts"],
    })


def _retain(record: dict, previous: dict | None, reason: str) -> int:
    if previous is None:
        _finish_call(record, "BOOTSTRAP_REQUIRED")
        record["retention_reason"] = reason
        return 1
    _finish_call(record, "NONE")
    record.update(status="RETAINED_LAST_GOOD", phase="COMPLETE", retention_reason=reason,
                  retained_run_id=previous["run_id"])
    return 0


def _discover_last_good(snapshot_root: Path) -> tuple[dict | None, bool]:
    """Return (confirmed ranking, proved bootstrap-safe), never infer absence.

    Bootstrap is safe only after an explicit pointer 404 or a stable pointer
    whose complete sealed object set was read back and is genuinely insufficient.
    """
    from publish_sealed_snapshot import OBJECT_KEYS, MACRO_KEY
    raw = client_get("snapshot:current")
    if raw is None:
        return None, LAST_CALL_DETAIL["http_status"] == 404
    try:
        pointer = json.loads(raw)
        run = pointer["run_id"]
        if not isinstance(run, str) or not RUN_ID.fullmatch(run):
            return None, False
        prefix = f"snapshot:{run}:"
        seal_key = prefix + carry.SEALED_MANIFEST_KEY
        seal_text = client_get(seal_key)
        if seal_text is None or sha(seal_text) != pointer.get("seal_sha256"):
            return None, False
        manifest = json.loads(seal_text)
        rows = manifest["objects"]
        if manifest.get("run_id") != run or not isinstance(rows, dict) or not 1 <= len(rows) <= 4096:
            return None, False
        core_run = manifest.get("core_run_id", run)
        if not isinstance(core_run, str) or not RUN_ID.fullmatch(core_run):
            return None, False
        core_prefix = f"snapshot:{core_run}:"
        objects = {seal_key: seal_text}
        for name, entry in rows.items():
            if not isinstance(name, str) or not isinstance(entry, dict):
                return None, False
            digest = entry.get("sha256")
            if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
                return None, False
            storage_prefix = (prefix if "core_run_id" in manifest and name == "last_successful_pipeline_timestamp"
                              else core_prefix)
            key = storage_prefix + name if name in (*OBJECT_KEYS, MACRO_KEY) else "blob:v1:" + digest
            body = objects.get(key)
            if body is None:
                body = client_get(key)
            if body is None or sha(body) != digest or len(body.encode("utf-8")) != entry.get("utf8_bytes"):
                return None, False
            objects[key] = body
        ranking = carry.ranking_from_objects(objects, pointer)
        # Re-read the pointer after the entire object set: a concurrent promotion
        # cannot be mistaken for the captured serving set.
        if client_get("snapshot:current") != raw:
            return None, False
        if ranking is None:
            return None, True
        target = carry.plain_path(snapshot_root / run)
        object_raw = json.dumps(objects, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        pointer_raw = raw.encode("utf-8")
        for name, data in (("objects.json", object_raw), ("pointer.raw.json", pointer_raw)):
            path = carry.plain_path(target / name)
            if path.exists():
                existing = path.read_bytes()
                # Objects' mapping order/spacing may differ; immutable local bytes
                # must agree semantically and are never overwritten.
                if (json.loads(existing) != objects if name == "objects.json" else existing != data):
                    return None, False
            else:
                target.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
        carry.confirm_snapshot(target)
        return carry.confirmed_snapshot(snapshot_root), False
    except (ValueError, KeyError, TypeError):
        return None, False


def reconcile_confirmed_snapshot(snapshot_root: Path) -> dict | None:
    """Repair local custody proof using actual readbacks; never issue a remote PUT.

    None is not an absence claim. A genuine ranking requires every seal member
    and a repeat identical serving pointer; only that proof clears ambiguity.
    """
    previous, _ = _discover_last_good(carry.plain_path(snapshot_root))
    return previous


def _admission_refused(record: dict, reason: str) -> int:
    _finish_call(record, "WRITE_BUDGET_UNAVAILABLE")
    record.update(status="FAILED", admission_reason=reason)
    return 1


def sync_run(run_dir: Path, record: dict, *, require_approved_allowance: bool = False,
             approved_allowance: Path | None = None) -> int:
    global ACTIVE_WRITE_BUDGET, ACTIVE_WRITE_RESERVATION, ACTIVE_APPROVED_ALLOWANCE, LAST_ADMISSION_REASON
    import sealed_product_policy as products
    ACTIVE_APPROVED_ALLOWANCE = None
    LAST_ADMISSION_REASON = None
    if require_approved_allowance:
        # A failed rollout may not be restarted by the legacy normal-mode watchdog.
        record["publication_mode"] = "ROLLOUT"
    run_dir = carry.plain_path(run_dir)
    objects = json.loads(carry.plain_path(run_dir / "objects.json").read_text(encoding="utf-8"))
    ptr_raw = carry.plain_path(run_dir / "pointer.raw.json").read_text(encoding="utf-8").strip()
    pointer = json.loads(ptr_raw)
    if not isinstance(objects, dict) or not objects or not all(isinstance(k, str) and isinstance(v, str) for k, v in objects.items()):
        raise ValueError()
    if not isinstance(pointer, dict) or not RUN_ID.fullmatch(str(pointer.get("run_id", ""))):
        raise ValueError()
    record["run_id"] = pointer["run_id"]
    # Explicit mode never falls back when its path/evidence is missing or invalid.
    # This check precedes even remote discovery; the actual full-plan check is below.
    allowance = None
    try:
        if approved_allowance is not None and not require_approved_allowance:
            raise AllowanceRejected("ALLOWANCE_MODE_REQUIRED")
        if require_approved_allowance:
            allowance = ApprovedAllowance.load(approved_allowance, datetime.now(timezone.utc))
            # No CLI launch-time or slot operand exists. OS-bound wrapper evidence
            # is independently verified before claiming a budget or any remote call.
            try:
                launch = rollout_evidence.load_verified_launch(LEDGER.parent)
            except (OSError, ValueError, TypeError, UnicodeError, OverflowError, subprocess.SubprocessError):
                raise AllowanceRejected("ALLOWANCE_LAUNCH_UNVERIFIED") from None
            allowance.bind_verified_launch(launch)
    except AllowanceRejected as error:
        record["phase"] = "PREFLIGHT"
        return _admission_refused(record, error.reason)
    prefix = f"snapshot:{record['run_id']}:"
    detail = products.parts(objects, pointer) if prefix + carry.SEALED_MANIFEST_KEY in objects else None
    allowed = (set(detail["physical"]) | {prefix + carry.SEALED_MANIFEST_KEY}) if detail else None
    # Even malformed input must never smuggle the serving pointer into the
    # object-upload phase or cross a run boundary. Lazy blob bytes bind to key.
    for key, body in objects.items():
        if body.endswith(("\r", "\n")):
            raise ValueError()  # client_get strips trailing CR/LF from every readback: such a body could never verify
        if key.startswith(BLOB_PREFIX):
            digest = key[len(BLOB_PREFIX):]
            if not re.fullmatch(r"[0-9a-f]{64}", digest) or sha(body) != digest:
                raise ValueError()
        elif (allowed is not None and "core_run_id" in detail["manifest"] and key not in allowed) or (
                (allowed is None or "core_run_id" not in detail["manifest"]) and (not key.startswith(prefix) or key == prefix)):
            raise ValueError()
    entries = sorted(objects.items())
    record["phase"] = "PREFLIGHT"
    candidate = carry.ranking_from_objects(objects, pointer)
    previous = carry.confirmed_snapshot(run_dir.parent)
    budget = write_policy.PublicationWriteBudget(LEDGER.with_name("ranking-kv-write-budget.json"))
    ACTIVE_WRITE_BUDGET = budget
    bootstrap_safe = False
    # Discover before deciding whether ANY insufficient candidate can replace
    # remote custody, regardless of whether a local receipt exists yet.
    if previous is None and detail is not None:
        previous, bootstrap_safe = _discover_last_good(run_dir.parent)
    instant = datetime.now(timezone.utc)  # Discovery may have crossed 00:00 UTC.
    if detail is not None and candidate is None and previous is not None:
        return _retain(record, previous, "CANDIDATE_UNAVAILABLE")
    if detail is not None and candidate is None and not bootstrap_safe:
        return _retain(record, None, "CANDIDATE_UNAVAILABLE")
    reused_core = detail is not None and detail["core_run_id"] != pointer["run_id"]
    if reused_core:
        if previous is None:
            return _retain(record, None, "CANDIDATE_UNAVAILABLE")
        prior = products.parts(previous["objects"], previous["pointer"])
        if (detail["core_run_id"] != prior["core_run_id"]
                or {key: body for key, body in detail["core"].items() if key != products.PIPELINE_KEY}
                != {key: body for key, body in prior["core"].items() if key != products.PIPELINE_KEY}):
            raise ValueError("UNCONFIRMED_CORE_REUSE")
        rank_clock = detail["manifest"]["ranking_persisted_at"]
        prior_clock = prior["manifest"].get("ranking_persisted_at", prior["manifest"]["generated_at"])
        if products.instant(rank_clock) == products.instant(prior_clock):
            if ({key: body for key, body in detail["lazy"].items() if key in products.RANKING_KEYS}
                    != {key: body for key, body in prior["lazy"].items() if key in products.RANKING_KEYS}):
                raise ValueError("UNCONFIRMED_RANKING_REUSE")
        elif (products.instant(rank_clock) != products.instant(detail["manifest"]["generated_at"])
              or candidate is None or write_policy.publication_due(previous["ranking"], candidate, instant) == "NO_CHANGE"):
            raise ValueError("UNCONFIRMED_RANKING_CLOCK")
    elif candidate is not None and write_policy.publication_due(
            previous["ranking"] if previous else None, candidate, instant) == "NO_CHANGE":
        return _retain(record, previous, "NO_CHANGE")
    ledger = load_ledger()
    now = time.time()
    plan = products.write_plan(objects, pointer, ledger, instant, ATTEMPTS, BLOB_REUSE_SECONDS)
    reused = plan["reused"]
    counts = plan["counts"]
    if allowance is not None:
        # Exactly one physical PUT for each non-reused object + pointer,
        # with TWO total retries per active partition for the whole run.
        # Exhaustion stops rather than falling back to 3x per object.
        counts = {"ranking": 0, "market": 0}
        for key in objects:
            if key not in reused:
                counts[plan["assignment"][key]] += 1
        counts[plan["assignment"]["snapshot:current"]] += 1
        counts = {part: total + (2 if total else 0) for part, total in counts.items()}
        try:
            allowance.reserve_plan(run_dir, objects, ptr_raw, counts, budget,
                                   LEDGER.parent / "approved-allowances", datetime.now(timezone.utc))
        except AllowanceRejected as error:
            return _admission_refused(record, error.reason)
        ACTIVE_APPROVED_ALLOWANCE = allowance
    reservation = write_policy.PublicationWriteReservation(budget, counts)
    ACTIVE_WRITE_RESERVATION = reservation  # partial authorization still consumes and must report its partition
    if not reservation.authorize(datetime.now(timezone.utc)):
        if allowance is not None:
            return _admission_refused(record, "ALLOWANCE_DURABLE_RESERVATION_REFUSED")
        return _retain(record, previous, "WRITE_BUDGET")
    record["writes_reserved"] = reservation.reserved
    record["objects_reused"] = len(reused)
    staged = carry.plain_path(run_dir / ".kv-stage")
    staged.mkdir(exist_ok=True)
    staged_files = {}
    for index, (key, body) in enumerate(entries):
        if key in reused:
            continue
        fp = staged / f"object-{index}.bin"
        fp.write_bytes(body.encode("utf-8"))
        staged_files[key] = fp
    ptr_fp = staged / "__pointer.bin"
    ptr_fp.write_bytes(ptr_raw.encode("utf-8"))
    # ``reused`` is fixed by the preflight plan and still requires live readback.
    record["phase"] = "OBJECT_PUT"
    for key, fp in staged_files.items():
        blob = key.startswith(BLOB_PREFIX)
        if key in reused:
            continue
        reservation.select(plan["assignment"][key])
        if not client_put(key, fp, BLOB_TTL_SECONDS if blob else RUN_KEY_TTL_SECONDS):
            _finish_call(record)
            if record.get("admission_reason") is not None:
                return 1
            if record["error_category"] in {KV_DAILY_LIMIT, "WRITE_BUDGET_UNAVAILABLE"}:
                reason = KV_DAILY_LIMIT if record["error_category"] == KV_DAILY_LIMIT else "WRITE_BUDGET"
                return _retain(record, previous, reason)
            _record_failed_object(record, key)
            return 1
        record["objects_uploaded"] += 1
    print(f"OBJECTS_UPLOADED {record['objects_uploaded']} BLOBS_REUSED {len(reused)}")
    record["phase"] = "OBJECT_READBACK"
    # A ledger is not live custody proof. Reused blobs MUST also pass readback.
    for key, body in entries:
        live = client_get(key)
        if live is None or sha(live) != sha(body):
            _finish_call(record, "READBACK_MISMATCH" if live is not None else None)
            _record_failed_object(record, key)
            if record["error_category"] == KV_DAILY_LIMIT:
                return _retain(record, previous, KV_DAILY_LIMIT)
            return 1
        record["objects_verified"] += 1
    print(f"READBACK_VERIFIED {record['objects_verified']}")
    record["phase"] = "POINTER_PUT"
    # A durable marker invalidates old serving proof before even an uncertain
    # pointer write. The old receipt/run bytes remain intact for history.
    try:
        carry.mark_pointer_pending(run_dir)
    except (OSError, ValueError):
        _finish_call(record, "LOCAL_IO_FAILURE")
        return 1
    put_before = PUT_ATTEMPTS
    reservation.select(plan["assignment"]["snapshot:current"])
    pointer_written = client_put("snapshot:current", ptr_fp)
    if pointer_written or PUT_ATTEMPTS > put_before or LAST_CALL["error_category"] != "WRITE_BUDGET_UNAVAILABLE":
        record["pointer_state"] = "ATTEMPTED_UNCONFIRMED"
    if not pointer_written:
        _finish_call(record)
        _record_failed_object(record, "snapshot:current")
        return 1
    record["phase"] = "POINTER_READBACK"
    live_ptr = client_get("snapshot:current")
    if live_ptr is None or sha(live_ptr) != sha(ptr_raw):
        _finish_call(record, "READBACK_MISMATCH" if live_ptr is not None else None)
        _record_failed_object(record, "snapshot:current")
        return 1
    record["pointer_state"] = "READBACK_CONFIRMED"
    print(f"POINTER_LAST {record['run_id']}")
    record["phase"] = "LOCAL_LEDGER"
    for key in staged_files:
        if key.startswith(BLOB_PREFIX) and key not in reused:
            ledger[key[len(BLOB_PREFIX):]] = now
    save_ledger(ledger)
    carry.confirm_snapshot(run_dir)
    shutil.rmtree(staged, ignore_errors=True)
    _finish_call(record, "NONE")
    record.update(status="SUCCEEDED", phase="COMPLETE")
    return 0


def _safe_instant(value) -> str | None:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|\+00:00)", value):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc).isoformat()
    except ValueError:
        return None


def read_freshness(record: dict) -> int:
    """Read-only pointer-bound liveness and original report age; never raw bodies."""
    record["phase"] = "POINTER_READ"
    pointer_raw = client_get("snapshot:current")
    if pointer_raw is None:
        _finish_call(record)
        return 1
    record["phase"] = "POINTER_PARSE"
    pointer = json.loads(pointer_raw)
    if (not isinstance(pointer, dict) or not isinstance(pointer.get("run_id"), str)
            or not RUN_ID.fullmatch(pointer["run_id"])
            or not isinstance(pointer.get("seal_sha256"), str)
            or not re.fullmatch(r"[0-9a-f]{64}", pointer["seal_sha256"])):
        raise ValueError()
    record["phase"] = "POINTER_READ"
    seal_raw = client_get(f"snapshot:{pointer['run_id']}:v213:snapshot-seal:v1")
    if seal_raw is None:
        _finish_call(record)
        return 1
    record["phase"] = "POINTER_PARSE"
    if len(seal_raw.encode("utf-8")) > 32768 or sha(seal_raw) != pointer["seal_sha256"]:
        raise ValueError()
    seal = json.loads(seal_raw)
    if (not isinstance(seal, dict) or type(seal.get("schema_version")) is not int
            or seal["schema_version"] != 1 or seal.get("run_id") != pointer["run_id"]
            or seal.get("transaction_id") != pointer.get("transaction_id")
            or not isinstance(seal.get("objects"), dict)):
        raise ValueError()
    generated = _safe_instant(seal.get("generated_at"))
    data_as_of = _safe_instant(seal.get("public_data_as_of"))
    paired = "core_run_id" in seal
    core_run = seal.get("core_run_id", pointer["run_id"])
    if (paired != ("ranking_persisted_at" in seal)
            or not isinstance(core_run, str) or not RUN_ID.fullmatch(core_run)
            or generated is None or generated != _safe_instant(pointer.get("promoted_at"))
            or data_as_of is None or data_as_of != _safe_instant(pointer.get("public_data_as_of"))):
        raise ValueError()
    if paired:
        rank_at = _safe_instant(seal["ranking_persisted_at"])
        if rank_at is None or datetime.fromisoformat(rank_at) > datetime.fromisoformat(generated):
            raise ValueError()

    def member(logical: str, run: str) -> str | None:
        entry = seal["objects"].get(logical)
        if (not isinstance(entry, dict) or type(entry.get("utf8_bytes")) is not int
                or not 0 <= entry["utf8_bytes"] <= 2 * 1024 * 1024
                or not isinstance(entry.get("sha256"), str)
                or not re.fullmatch(r"[0-9a-f]{64}", entry["sha256"])):
            raise ValueError()
        body = client_get(f"snapshot:{run}:{logical}")
        if body is not None and (len(body.encode("utf-8")) != entry["utf8_bytes"] or sha(body) != entry["sha256"]):
            raise ValueError()
        return body

    record["phase"] = "POINTER_READ"
    marker = member("last_successful_pipeline_timestamp", pointer["run_id"] if paired else core_run)
    if marker is None:
        _finish_call(record)
        return 1
    if marker != seal["generated_at" if paired else "public_data_as_of"]:
        raise ValueError()
    record.update(run_id=pointer["run_id"], core_run_id=core_run, anchor=_safe_instant(marker),
                  public_data_as_of=data_as_of, top20_state="UNKNOWN", report_generated_at=None)
    record["phase"] = "REPORT_READ"
    raw = member("v213:top20-report:latest", core_run)
    if raw is None:
        _finish_call(record)
        record["top20_state"] = "REPORT_READ_FAILED"
        return 1
    record["phase"] = "REPORT_PARSE"
    report = json.loads(raw)
    if not isinstance(report, dict):
        raise ValueError()
    if report.get("status") == "INSUFFICIENT_EVIDENCE":
        record["top20_state"] = "INSUFFICIENT"
    else:
        rows = report.get("records")
        report_time = _safe_instant(report.get("generated_at"))
        if not isinstance(rows, list) or report_time is None:
            raise ValueError()
        record.update(top20_state=f"RECORDS_{len(rows)}", report_generated_at=report_time)
    record["phase"] = "POINTER_READ"
    final_pointer = client_get("snapshot:current")
    if final_pointer is None:
        _finish_call(record)
        return 1
    if final_pointer != pointer_raw:
        raise ValueError()
    _finish_call(record, "NONE")
    record.update(status="SUCCEEDED", phase="COMPLETE")
    return 0


def main() -> int:
    global TOTAL_ATTEMPTS, PUT_ATTEMPTS, ACTIVE_WRITE_BUDGET, ACTIVE_WRITE_RESERVATION
    global ACTIVE_APPROVED_ALLOWANCE, LAST_ADMISSION_REASON, ACTIVE_ACCOUNT_PUT_CAP
    TOTAL_ATTEMPTS = PUT_ATTEMPTS = 0
    ACTIVE_WRITE_BUDGET = None
    ACTIVE_WRITE_RESERVATION = None
    LAST_CALL.update(attempts=0, exit_code=None, error_category="NONE")
    LAST_CALL_DETAIL.update(http_status=None, provider_code=None)
    ap = argparse.ArgumentParser()
    modes = ap.add_mutually_exclusive_group(required=True)
    modes.add_argument("--run-dir")
    modes.add_argument("--read-freshness", action="store_true")
    ap.add_argument("--outcome-path", type=Path, help="New safe outcome file; never overwrite an older result")
    ap.add_argument("--require-approved-allowance", action="store_true", help="Explicit rollout admission; never fall back to normal mode")
    ap.add_argument("--approved-allowance", type=Path, help="Controller-approved, day/window/R-bound one-use allowance")
    args = ap.parse_args()
    if args.read_freshness and (args.require_approved_allowance or args.approved_allowance is not None):
        ap.error("Allowance mode is valid only with --run-dir")
    ACTIVE_APPROVED_ALLOWANCE = None
    ACTIVE_ACCOUNT_PUT_CAP = None
    LAST_ADMISSION_REASON = None
    record = _outcome("WATCHDOG" if args.read_freshness else "SYNC")
    stream = None
    if args.outcome_path is not None:
        try:
            # Caller owns a unique path. CreateNew BEFORE any KV call prevents stale-result replacement and stops an
            # existing or unwritable path while the pointer is still NOT_ATTEMPTED, never after a publish.
            stream = args.outcome_path.open("x", encoding="utf-8")
        except (OSError, ValueError):
            _finish_call(record, "OUTCOME_WRITE_FAILED")
    code = 1  # an outcome path that could not be reserved runs nothing
    try:
        if args.outcome_path is None or stream is not None:
            if args.read_freshness:
                code = read_freshness(record)
            elif args.require_approved_allowance or args.approved_allowance is not None:
                code = sync_run(Path(args.run_dir), record, require_approved_allowance=args.require_approved_allowance,
                                approved_allowance=args.approved_allowance)
            else:
                code = sync_run(Path(args.run_dir), record)
    except (ValueError, KeyError, TypeError):
        _finish_call(record, "PARSE_FAILED" if args.read_freshness else "INPUT_INVALID")
        code = 1
    except OSError:
        _finish_call(record, "LOCAL_IO_FAILURE")
        code = 1
    except Exception:
        # Fail closed without serializing exception messages, CLI arguments or streams.
        _finish_call(record, "UNKNOWN")
        code = 1
    ACTIVE_WRITE_BUDGET = None
    ACTIVE_WRITE_RESERVATION = None
    ACTIVE_APPROVED_ALLOWANCE = None
    ACTIVE_ACCOUNT_PUT_CAP = None
    validate_outcome_wire(record)  # actual emitter enforces the domains consumed by both callers
    if stream is not None:
        try:
            with stream:
                json.dump(record, stream, separators=(",", ":"), allow_nan=False)
        except (OSError, ValueError):
            # A late write failure fails the run; phase and pointer_state keep what was observed.
            record.update(status="FAILED", error_category="OUTCOME_WRITE_FAILED")
            code = 1
    marker = "WATCHDOG_OUTCOME" if args.read_freshness else "SYNC_OUTCOME"
    print(marker + " " + json.dumps(record, separators=(",", ":"), allow_nan=False))
    if code:
        print(f"{marker}_FAILED phase={record['phase']} category={record['error_category']} "
              f"attempts={record['last_cli_attempts']} pointer_state={record['pointer_state']}", file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
