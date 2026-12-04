"""Locked-CLI sealed sync and read-only freshness observations (objects -> readbacks -> pointer LAST -> readback)."""
from __future__ import annotations
import argparse, hashlib, json, os, re, shutil, subprocess, sys, time
from datetime import datetime, timezone
from pathlib import Path
import options_core as core, ranking_write_policy as write_policy, rollout_schedule_evidence as rollout_evidence, top20_carry_forward as carry
from publication_allowance import AllowanceRejected, ApprovedAllowance

ROOT = Path(__file__).resolve().parents[1]
CLOUD_DIR, NS, REMOTE = ROOT / "cloud", "96142af40b5d4213862d5483fe3a66da", "--remote"
ATTEMPTS, RETRY_SECONDS, AUTH_RETRY_SECONDS, ACTIVE_FRIEND_RESERVE = 3, 5.0, 15.0, 0
LAST_ERROR: list[str] = []
LAST_CALL: dict = {"attempts": 0, "exit_code": None, "error_category": "NONE"}
LAST_CALL_DETAIL: dict = {"http_status": None, "provider_code": None}
TOTAL_ATTEMPTS = PUT_ATTEMPTS = 0
ACTIVE_WRITE_BUDGET = ACTIVE_WRITE_RESERVATION = ACTIVE_APPROVED_ALLOWANCE = ACTIVE_ACCOUNT_PUT_CAP = ACTIVE_PUT_GATE = LAST_ADMISSION_REASON = None
BLOB_PREFIX, RUN_KEY_TTL_SECONDS, BLOB_TTL_SECONDS, BLOB_REUSE_SECONDS = "blob:v1:", 14 * 86400, 30 * 86400, 20 * 86400
LEDGER = ROOT / "data" / "cache" / "kv-blob-ledger.json"
RUN_ID, _HEX64 = re.compile(r"\d{8}T\d{6}Z-[0-9a-f]{12}"), re.compile(r"[0-9a-f]{64}")
KV_DAILY_LIMIT, TRANSIENT_CATEGORIES = "DAILY_KV_LIMIT", {"NETWORK_FAILURE", "TRANSIENT_HTTP", "TIMEOUT"}
KV_GET_HTTP_STATUS, _ANSI_RE, CRLF = re.compile(r"Failed to fetch \S+ - (\d{3}):"), re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]"), "\r\n"
_COMMON = frozenset({"NONE", "AUTHENTICATION_ERROR", "DAILY_KV_LIMIT", "NETWORK_FAILURE", "TRANSIENT_HTTP", "TIMEOUT",
                     "UNKNOWN", "CLI_UNAVAILABLE", "CLI_LAUNCH_FAILED", "LOCAL_IO_FAILURE", "OUTCOME_WRITE_FAILED"})
OUTCOME_WIRE_VALUES = {
    "SYNC": {"status": frozenset({"FAILED", "SUCCEEDED", "RETAINED_LAST_GOOD"}),
             "phase": frozenset({"INPUT", "PREFLIGHT", "OBJECT_PUT", "OBJECT_READBACK", "POINTER_PUT", "POINTER_READBACK", "LOCAL_LEDGER", "COMPLETE"}),
             "pointer_state": frozenset({"NOT_ATTEMPTED", "ATTEMPTED_UNCONFIRMED", "READBACK_CONFIRMED"}),
             "error_category": _COMMON | {"READBACK_MISMATCH", "INPUT_INVALID", "BOOTSTRAP_REQUIRED", "WRITE_BUDGET_UNAVAILABLE"},
             "retention_reason": frozenset({None, "NO_CHANGE", "WRITE_BUDGET", "DAILY_KV_LIMIT", "CANDIDATE_UNAVAILABLE"})},
    "WATCHDOG": {"status": frozenset({"FAILED", "SUCCEEDED"}),
                 "phase": frozenset({"INPUT", "POINTER_READ", "POINTER_PARSE", "REPORT_READ", "REPORT_PARSE", "COMPLETE"}),
                 "pointer_state": frozenset({"NOT_ATTEMPTED"}), "error_category": _COMMON | {"PARSE_FAILED"}, "retention_reason": frozenset({None})},
}
sha = core.sha256_text

class CliUnavailable(RuntimeError): pass
class WriteBudgetUnavailable(RuntimeError): pass

def _cli_command() -> list[str]:
    try:
        j = lambda p: json.loads(p.read_text("utf-8"))
        pkg = CLOUD_DIR / "node_modules" / "wrangler"
        cli, node = pkg / "bin" / "wrangler.js", os.getenv("PROJECT_NODE") or os.getenv("NODE_FOR_RUNNER") or shutil.which("node")
        v = j(CLOUD_DIR / "package-lock.json")["packages"]["node_modules/wrangler"]["version"]
        core.req(node and Path(node).is_file() and cli.is_file() and j(CLOUD_DIR / "package.json")["devDependencies"]["wrangler"] == v == j(pkg / "package.json")["version"], "", CliUnavailable)
        return [str(Path(node).resolve()), str(cli)]  # type: ignore[arg-type]
    except (OSError, ValueError, KeyError, TypeError) as err:
        raise CliUnavailable() from err

def _run_cli(args: list[str]) -> subprocess.CompletedProcess:
    global ACTIVE_ACCOUNT_PUT_CAP
    cmd = _cli_command()
    if args[:3] == ["kv", "key", "put"]:
        if ACTIVE_PUT_GATE is not None and ACTIVE_APPROVED_ALLOWANCE is None:
            core.req(ACTIVE_WRITE_RESERVATION is not None, "V342_PARTITION_RESERVATION_REQUIRED", WriteBudgetUnavailable)
            core.req(ACTIVE_PUT_GATE.permit(), "V342_PUT_GATE_STOP", WriteBudgetUnavailable)
            core.req(ACTIVE_WRITE_RESERVATION.launch(ACTIVE_PUT_GATE.now()), "V342_PARTITION_RESERVATION_EXHAUSTED", WriteBudgetUnavailable)
        else:
            core.req(ACTIVE_APPROVED_ALLOWANCE is not None and ACTIVE_WRITE_RESERVATION is not None, "G2_950_SIGNED_COUNTER_REQUIRED", WriteBudgetUnavailable)
            now = datetime.now(timezone.utc); ACTIVE_APPROVED_ALLOWANCE.check_launch(now, ACTIVE_WRITE_RESERVATION.selected)
            cap = getattr(ACTIVE_APPROVED_ALLOWANCE, "allowance", ACTIVE_APPROVED_ALLOWANCE).document.get("put_cap")
            core.req(isinstance(cap, dict) and cap.get("schema") == "G2_DAILY_PUT_CAP_V1" and cap.get("utc_day") == now.date().isoformat() and cap.get("ceiling") == 950, "G2_950_SIGNED_COUNTER_REQUIRED", WriteBudgetUnavailable)
            core.req(ACTIVE_WRITE_RESERVATION.launch(now), "G2_950_PARTITION_RESERVATION_EXHAUSTED", WriteBudgetUnavailable)
            if ACTIVE_ACCOUNT_PUT_CAP is None:
                ACTIVE_ACCOUNT_PUT_CAP = write_policy.AccountPutCap(LEDGER.with_name("account-kv-put-cap.json"), reserve=ACTIVE_FRIEND_RESERVE)
            if not ACTIVE_ACCOUNT_PUT_CAP.claim(cap.get("baseline_u"), now):
                if ACTIVE_WRITE_BUDGET is not None: ACTIVE_WRITE_BUDGET.stop_until_reset(now)
                raise WriteBudgetUnavailable("G2_950_DAILY_PUT_STOP_CONTAIN")
            ACTIVE_APPROVED_ALLOWANCE.record_launch(ACTIVE_WRITE_RESERVATION.selected)
    return subprocess.run([*cmd, *args], cwd=str(CLOUD_DIR), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)

def _parse_cli_output(stdout: str, stderr: str) -> tuple[str, set[int], set[int], bool]:
    streams = [_ANSI_RE.sub("", s or "") for s in (stdout, stderr)]
    clean = "\n".join(streams)
    codes = {int(c) for c in re.findall(r"\[\s*code\s*:\s*(\d{1,6})\s*\]", clean, re.I) if 1 <= int(c) <= 999999}
    statuses = {int(v) for v in re.findall(r"\b(?:HTTP(?:\s+status)?|status(?:\s+code)?)[\s:=]+([1-5]\d\d)\b", clean, re.I)} | {int(v) for v in KV_GET_HTTP_STATUS.findall(clean) if 100 <= int(v) <= 599}
    auth = bool(re.search(r"(?m)^\s*AuthenticationError(?:\s*:|\s*$)|\[ERROR\][^\r\n]*\bAuthenticationError\b", clean, re.I))
    for text in streams:
        for cand in (text, *text.splitlines()):
            try:
                if not isinstance(env := json.loads(cand), dict): continue
                if env.get("success") is False:
                    codes.update(e["code"] for e in (env.get("errors") or []) if isinstance(e, dict) and type(e.get("code")) is int and 1 <= e["code"] <= 999999)
                    statuses.update(v for f in ("status", "status_code", "statusCode") if type(v := env.get(f)) is int and 100 <= v <= 599)
                auth = auth or (env.get("name") == "AuthenticationError" and any(isinstance(env.get(k), str) for k in ("message", "stack")))
            except (ValueError, TypeError): continue
    return clean, codes, statuses, auth

def classify_cli_error(stdout: str, stderr: str) -> str:
    clean, codes, _, auth = _parse_cli_output(stdout, stderr)
    if 10000 in codes or auth: return "AUTHENTICATION_ERROR"
    if 10048 in codes or re.search(r"\[ERROR\][^\r\n]*\bfree usage limit\b", clean, re.I): return KV_DAILY_LIMIT
    if 7009 in codes or re.search(r"(?:HTTP(?:\s+status)?|status(?:\s+code)?)[\s:=]+(?:429|5\d\d)\b", clean, re.I): return "TRANSIENT_HTTP"
    if re.search(r"\b(?:ETIMEDOUT|ECONNRESET|ECONNREFUSED|EAI_AGAIN|ENETUNREACH|FetchError)\b|fetch failed|network error", clean, re.I): return "NETWORK_FAILURE"
    st = int(m.group(1)) if (m := KV_GET_HTTP_STATUS.search(clean)) else None
    return "TRANSIENT_HTTP" if st is not None and (st == 429 or 500 <= st <= 599) else "UNKNOWN"

def _cli_failure_detail(stdout: str, stderr: str) -> dict:
    _, codes, statuses, _ = _parse_cli_output(stdout, stderr)
    return {"http_status": next(iter(statuses)) if len(statuses) == 1 else None, "provider_code": next(iter(codes)) if len(codes) == 1 else None}

def _blob_already_present(args: list[str]) -> bool:
    try:
        if not (key := args[3]).startswith(BLOB_PREFIX) or "--path" not in args: return False
        want = Path(args[args.index("--path") + 1]).read_bytes().decode("utf-8").rstrip(CRLF)
        got = _run_cli(["kv", "key", "get", key, "--namespace-id", NS, REMOTE])
        return got.returncode == 0 and got.stdout.rstrip(CRLF) == want
    except (OSError, ValueError, IndexError, UnicodeError, CliUnavailable, WriteBudgetUnavailable, AllowanceRejected, subprocess.SubprocessError):
        return False

def _run_with_retry(args: list[str]) -> subprocess.CompletedProcess:
    global TOTAL_ATTEMPTS, PUT_ATTEMPTS, LAST_ADMISSION_REASON
    launched, is_put, authorized = 0, args[:3] == ["kv", "key", "put"], 0
    LAST_ERROR.clear()
    cp = lambda rc=None, o="", e="": subprocess.CompletedProcess(args, rc, o, e)
    for attempt in range(1, ATTEMPTS + 1):
        rem_before = ACTIVE_WRITE_RESERVATION.remaining if is_put and ACTIVE_WRITE_RESERVATION is not None else None
        try:
            p = _run_cli(args); launched += 1; cat = "NONE" if p.returncode == 0 else classify_cli_error(p.stdout, p.stderr)
        except CliUnavailable: p, cat = cp(), "CLI_UNAVAILABLE"
        except AllowanceRejected as err: LAST_ADMISSION_REASON, p, cat = err.reason, cp(), "WRITE_BUDGET_UNAVAILABLE"
        except WriteBudgetUnavailable: p, cat = cp(), "WRITE_BUDGET_UNAVAILABLE"
        except subprocess.TimeoutExpired as err:
            launched += 1
            out = err.stdout.decode("utf-8", "replace") if isinstance(err.stdout, bytes) else (err.stdout or "")
            eb = err.stderr.decode("utf-8", "replace") if isinstance(err.stderr, bytes) else (err.stderr or "")
            p, cat = cp(None, out, eb), ("TIMEOUT" if (c := classify_cli_error(out, eb)) == "UNKNOWN" else c)
        except OSError: launched += 1; p, cat = cp(), "CLI_LAUNCH_FAILED"
        if rem_before is not None: authorized += rem_before - ACTIVE_WRITE_RESERVATION.remaining
        LAST_CALL.update(attempts=launched, exit_code=p.returncode, error_category=cat)
        LAST_CALL_DETAIL.update(_cli_failure_detail(p.stdout, p.stderr) if p.returncode != 0 else {"http_status": None, "provider_code": None})
        if p.returncode == 0: break
        LAST_ERROR[:] = [cat]
        if is_put and cat in TRANSIENT_CATEGORIES and _blob_already_present(args):
            p = cp(0); LAST_CALL.update(attempts=launched, exit_code=0, error_category="NONE"); LAST_ERROR.clear(); break
        m = KV_GET_HTTP_STATUS.search(f"{p.stdout or ''}\n{p.stderr or ''}")
        rejected = cat == "AUTHENTICATION_ERROR" or (cat == "UNKNOWN" and p.returncode is not None and bool(m and int(m.group(1)) == 401))
        if (cat not in TRANSIENT_CATEGORIES and not rejected) or attempt == ATTEMPTS: break
        time.sleep((AUTH_RETRY_SECONDS if rejected else RETRY_SECONDS) * attempt)
    TOTAL_ATTEMPTS += launched
    if is_put:
        if ACTIVE_WRITE_RESERVATION is not None and ACTIVE_APPROVED_ALLOWANCE is None: ACTIVE_WRITE_RESERVATION.retire(ATTEMPTS - authorized)
        PUT_ATTEMPTS += launched
    if LAST_CALL["error_category"] == KV_DAILY_LIMIT and ACTIVE_WRITE_BUDGET is not None:
        ACTIVE_WRITE_BUDGET.stop_until_reset(datetime.now(timezone.utc))
    return p

def client_put(key: str, local_path: Path, ttl: int | None = None) -> bool:
    return _run_with_retry(["kv", "key", "put", key, "--path", str(local_path), "--namespace-id", NS, REMOTE, *(["--ttl", str(ttl)] if ttl else [])]).returncode == 0

def client_get(key: str) -> str | None:
    p = _run_with_retry(["kv", "key", "get", key, "--namespace-id", NS, REMOTE])
    return p.stdout.rstrip(CRLF) if p.returncode == 0 else None

def load_ledger(path: Path | None = None) -> dict[str, float]:
    try:
        val = json.loads(carry.plain_path(path or LEDGER).read_text("utf-8"))
        return {str(k): float(v) for k, v in val.items()} if isinstance(val, dict) else {}
    except (OSError, ValueError, TypeError): return {}

def save_ledger(ledger: dict[str, float], path: Path | None = None) -> None:
    horizon = time.time() - BLOB_TTL_SECONDS
    core.atomic_write_json(carry.plain_path(path or LEDGER), {k: v for k, v in ledger.items() if v >= horizon})

def validate_outcome_wire(record: dict) -> None:
    fields = OUTCOME_WIRE_VALUES.get(record.get("operation"))
    core.req(fields is not None and not any(record.get(f) not in vals for f, vals in fields.items()), "OUTCOME_WIRE_INVALID")

def _outcome(operation: str) -> dict:
    return {"schema_version": 1, "operation": operation, "status": "FAILED", "phase": "INPUT", "error_category": "UNKNOWN",
            "pointer_state": "NOT_ATTEMPTED", "run_id": "", "cli_attempts_total": 0, "last_cli_attempts": 0, "last_cli_exit_code": None,
            "objects_uploaded": 0, "objects_reused": 0, "objects_verified": 0, "failed_objects": [], "writes_reserved": 0, "writes_attempted": 0,
            "ranking_allowance": 400, "market_allowance": 600, "daily_limit": 1000, "ranking_writes_reserved": 0,
            "market_writes_reserved": 0, "ranking_writes_attempted": 0, "market_writes_attempted": 0, "retention_reason": None, "retained_run_id": None}

def _finish_call(record: dict, category: str | None = None) -> None:
    record.update(cli_attempts_total=TOTAL_ATTEMPTS, last_cli_attempts=LAST_CALL["attempts"],
                  last_cli_exit_code=LAST_CALL["exit_code"], error_category=category or LAST_CALL["error_category"], writes_attempted=PUT_ATTEMPTS)
    if ACTIVE_WRITE_RESERVATION is not None:
        record["writes_reserved"] = ACTIVE_WRITE_RESERVATION.reserved
        for suf, mapping in (("_writes_reserved", ACTIVE_WRITE_RESERVATION.reserved_by_product), ("_writes_attempted", ACTIVE_WRITE_RESERVATION.attempted)):
            record.update({k + suf: v for k, v in mapping.items()})
    if LAST_ADMISSION_REASON is not None: record["admission_reason"] = LAST_ADMISSION_REASON

def _record_failed_object(record: dict, key: str) -> None:
    if record["failed_objects"]: return
    fam = key.split(":", 2)[1] if key.startswith("v213:") else ""
    kind = (BLOB_PREFIX if key.startswith(BLOB_PREFIX) else "snapshot:" if key.startswith("snapshot:")
            else ("v213:" + fam if re.fullmatch(r"[a-z0-9_-]{1,32}", fam) else "v213:other") if key.startswith("v213:") else "unknown")
    record["failed_objects"].append({"key_kind": kind, "http_status": LAST_CALL_DETAIL["http_status"], "provider_code": LAST_CALL_DETAIL["provider_code"], "attempt_count": LAST_CALL["attempts"]})

def _abort(record: dict, key: str | None = None, category: str | None = None) -> int:
    _finish_call(record, category)
    if key is not None: _record_failed_object(record, key)
    return 1

def _retain(record: dict, previous: dict | None, reason: str) -> int:
    _finish_call(record, "BOOTSTRAP_REQUIRED" if previous is None else "NONE"); record["retention_reason"] = reason
    if previous is None: return 1
    record.update(status="RETAINED_LAST_GOOD", phase="COMPLETE", retained_run_id=previous["run_id"]); return 0

def _admission_refused(record: dict, reason: str) -> int:
    _finish_call(record, "WRITE_BUDGET_UNAVAILABLE"); record.update(status="FAILED", admission_reason=reason); return 1

def _verify_entry_digest(entry: dict, key: str, max_bytes: int | None = None) -> str | None:
    core.req(isinstance(entry, dict) and isinstance(d := entry.get("sha256"), str) and _HEX64.fullmatch(d)
             and type(nb := entry.get("utf8_bytes")) is int and 0 <= nb and (max_bytes is None or nb <= max_bytes), "")
    body = client_get(key)
    core.req(body is None or (len(body.encode("utf-8")) == nb and sha(body) == d), ""); return body

def _fetch_remote_seal(record: dict | None = None) -> tuple[str, dict, str, dict, str, str] | None:
    if record is not None: record["phase"] = "POINTER_READ"
    if (raw := client_get("snapshot:current")) is None: return None
    if record is not None: record["phase"] = "POINTER_PARSE"
    ptr = json.loads(raw)
    core.req(isinstance(ptr, dict) and isinstance(run := ptr.get("run_id"), str) and RUN_ID.fullmatch(run), "")
    if record is not None:
        core.req(isinstance(ptr.get("seal_sha256"), str) and _HEX64.fullmatch(ptr["seal_sha256"]), ""); record["phase"] = "POINTER_READ"
    seal_key = f"snapshot:{run}:{carry.SEALED_MANIFEST_KEY}"
    if (seal_text := client_get(seal_key)) is None: return None
    if record is not None:
        record["phase"] = "POINTER_PARSE"; core.req(len(seal_text.encode("utf-8")) <= 32768, "")
    core.req(sha(seal_text) == ptr.get("seal_sha256"), ""); manifest = json.loads(seal_text); core_run = manifest.get("core_run_id", run)
    core.req(isinstance(manifest, dict) and manifest.get("run_id") == run and isinstance(manifest.get("objects"), dict) and isinstance(core_run, str) and RUN_ID.fullmatch(core_run), "")
    return raw, ptr, seal_key, seal_text, manifest, core_run

def _discover_last_good(snapshot_root: Path) -> tuple[dict | None, bool]:
    from publish_sealed_snapshot import MACRO_KEY, OBJECT_KEYS
    try:
        if (bundle := _fetch_remote_seal()) is None: return None, LAST_CALL_DETAIL["http_status"] == 404
        raw, ptr, seal_key, seal_text, manifest, core_run = bundle
        run, rows = ptr["run_id"], manifest["objects"]; core.req(1 <= len(rows) <= 4096, "")
        prefix, core_prefix, objects = f"snapshot:{run}:", f"snapshot:{core_run}:", {seal_key: seal_text}
        for name, entry in rows.items():
            key = (prefix if "core_run_id" in manifest and name == "last_successful_pipeline_timestamp" else core_prefix) + name if name in (*OBJECT_KEYS, MACRO_KEY) else f"{BLOB_PREFIX}{entry.get('sha256', '')}"
            if key not in objects:
                if (body := _verify_entry_digest(entry, key)) is None: return None, False
                objects[key] = body
        if carry.ranking_from_objects(objects, ptr) is None: return None, client_get("snapshot:current") == raw
        if client_get("snapshot:current") != raw: return None, False
        target = carry.plain_path(snapshot_root / run)
        for name, data in (("objects.json", json.dumps(objects, ensure_ascii=False, separators=(",", ":")).encode("utf-8")), ("pointer.raw.json", raw.encode("utf-8"))):
            path = carry.plain_path(target / name)
            if path.exists():
                existing = path.read_bytes()
                if (json.loads(existing) != objects if name == "objects.json" else existing != data): return None, False
            else:
                target.mkdir(parents=True, exist_ok=True); path.write_bytes(data)
        carry.confirm_snapshot(target); return carry.confirmed_snapshot(snapshot_root), False
    except (ValueError, KeyError, TypeError): return None, False

def reconcile_confirmed_snapshot(snapshot_root: Path) -> dict | None:
    return _discover_last_good(carry.plain_path(snapshot_root))[0]

def _validate_reuse(detail: dict, previous: dict, candidate: dict | None, instant: datetime, products, wp) -> None:
    prior = products.parts(previous["objects"], previous["pointer"])
    core.req(detail["core_run_id"] == prior["core_run_id"]
             and {k: v for k, v in detail["core"].items() if k != products.PIPELINE_KEY} == {k: v for k, v in prior["core"].items() if k != products.PIPELINE_KEY}, "UNCONFIRMED_CORE_REUSE")
    rc, pc = detail["manifest"]["ranking_persisted_at"], prior["manifest"].get("ranking_persisted_at", prior["manifest"]["generated_at"])
    if products.instant(rc) == products.instant(pc):
        core.req({k: v for k, v in detail["lazy"].items() if k in products.RANKING_KEYS} == {k: v for k, v in prior["lazy"].items() if k in products.RANKING_KEYS}, "UNCONFIRMED_RANKING_REUSE")
    else:
        core.req(products.instant(rc) == products.instant(detail["manifest"]["generated_at"]) and candidate is not None
                 and wp.publication_due(previous["ranking"], candidate, instant) != "NO_CHANGE", "UNCONFIRMED_RANKING_CLOCK")

def sync_run(run_dir: Path, record: dict, *, require_approved_allowance: bool = False, approved_allowance: Path | None = None) -> int:
    global ACTIVE_WRITE_BUDGET, ACTIVE_WRITE_RESERVATION, ACTIVE_APPROVED_ALLOWANCE, LAST_ADMISSION_REASON
    import sealed_product_policy as products
    ACTIVE_APPROVED_ALLOWANCE = LAST_ADMISSION_REASON = None
    if require_approved_allowance: record["publication_mode"] = "ROLLOUT"
    run_dir = carry.plain_path(run_dir)
    objects = json.loads(carry.plain_path(run_dir / "objects.json").read_text("utf-8"))
    ptr_raw = carry.plain_path(run_dir / "pointer.raw.json").read_text("utf-8").strip()
    pointer = json.loads(ptr_raw)
    core.req(isinstance(objects, dict) and objects and all(isinstance(k, str) and isinstance(v, str) for k, v in objects.items()), "")
    core.req(isinstance(pointer, dict) and RUN_ID.fullmatch(str(pointer.get("run_id", ""))), "")
    record["run_id"], allowance = pointer["run_id"], None
    try:
        core.req(not (approved_allowance is not None and not require_approved_allowance), "ALLOWANCE_MODE_REQUIRED", AllowanceRejected)
        if require_approved_allowance:
            allowance = ApprovedAllowance.load(approved_allowance, datetime.now(timezone.utc))
            try: allowance.bind_verified_launch(rollout_evidence.load_verified_launch(LEDGER.parent))
            except (OSError, ValueError, TypeError, UnicodeError, OverflowError, subprocess.SubprocessError): raise AllowanceRejected("ALLOWANCE_LAUNCH_UNVERIFIED") from None
    except AllowanceRejected as err:
        record["phase"] = "PREFLIGHT"; return _admission_refused(record, err.reason)
    prefix = f"snapshot:{record['run_id']}:"
    detail = products.parts(objects, pointer) if prefix + carry.SEALED_MANIFEST_KEY in objects else None
    allowed = (set(detail["physical"]) | {prefix + carry.SEALED_MANIFEST_KEY}) if detail else None
    for key, body in objects.items():
        core.req(not body.endswith(("\r", "\n")), "")
        if key.startswith(BLOB_PREFIX): core.req(_HEX64.fullmatch(d := key[len(BLOB_PREFIX):]) and sha(body) == d, "")
        elif (allowed is not None and "core_run_id" in detail["manifest"] and key not in allowed) or (
                (allowed is None or "core_run_id" not in detail["manifest"]) and (not key.startswith(prefix) or key == prefix)): raise ValueError()
    entries, record["phase"] = sorted(objects.items()), "PREFLIGHT"
    candidate, previous = carry.ranking_from_objects(objects, pointer), carry.confirmed_snapshot(run_dir.parent)
    budget = ACTIVE_WRITE_BUDGET = write_policy.PublicationWriteBudget(LEDGER.with_name("ranking-kv-write-budget.json"))
    previous, bootstrap_safe = _discover_last_good(run_dir.parent) if previous is None and detail is not None else (previous, False)
    instant = datetime.now(timezone.utc)
    if detail is not None and candidate is None and (previous is not None or not bootstrap_safe): return _retain(record, previous, "CANDIDATE_UNAVAILABLE")
    if detail is not None and detail["core_run_id"] != pointer["run_id"]:
        if previous is None: return _retain(record, None, "CANDIDATE_UNAVAILABLE")
        _validate_reuse(detail, previous, candidate, instant, products, write_policy)
    elif candidate is not None and write_policy.publication_due(previous["ranking"] if previous else None, candidate, instant) == "NO_CHANGE":
        return _retain(record, previous, "NO_CHANGE")
    ledger, now = load_ledger(), time.time()
    plan = products.write_plan(objects, pointer, ledger, instant, ATTEMPTS, BLOB_REUSE_SECONDS)
    reused, counts = plan["reused"], plan["counts"]
    if allowance is not None:
        counts = {"ranking": 0, "market": 0}
        for k in [*(k for k in objects if k not in reused), "snapshot:current"]: counts[plan["assignment"][k]] += 1
        counts = {part: total + (2 if total else 0) for part, total in counts.items()}
        try: allowance.reserve_plan(run_dir, objects, ptr_raw, counts, budget, LEDGER.parent / "approved-allowances", datetime.now(timezone.utc))
        except AllowanceRejected as err: return _admission_refused(record, err.reason)
        ACTIVE_APPROVED_ALLOWANCE = allowance
    reservation = ACTIVE_WRITE_RESERVATION = write_policy.PublicationWriteReservation(budget, counts)
    if not reservation.authorize(datetime.now(timezone.utc)):
        return _admission_refused(record, "ALLOWANCE_DURABLE_RESERVATION_REFUSED") if allowance is not None else _retain(record, previous, "WRITE_BUDGET")
    record["writes_reserved"], record["objects_reused"] = reservation.reserved, len(reused)
    staged = carry.plain_path(run_dir / ".kv-stage"); staged.mkdir(exist_ok=True)
    staged_files = {k: fp for idx, (k, body) in enumerate(entries) if k not in reused and ((fp := staged / f"object-{idx}.bin").write_bytes(body.encode("utf-8")) or True)}
    (ptr_fp := staged / "__pointer.bin").write_bytes(ptr_raw.encode("utf-8"))
    record["phase"] = "OBJECT_PUT"
    for k, fp in staged_files.items():
        reservation.select(plan["assignment"][k])
        if not client_put(k, fp, BLOB_TTL_SECONDS if k.startswith(BLOB_PREFIX) else RUN_KEY_TTL_SECONDS):
            _finish_call(record)
            if record.get("admission_reason") is not None: return 1
            if record["error_category"] in {KV_DAILY_LIMIT, "WRITE_BUDGET_UNAVAILABLE"}:
                return _retain(record, previous, KV_DAILY_LIMIT if record["error_category"] == KV_DAILY_LIMIT else "WRITE_BUDGET")
            _record_failed_object(record, k); return 1
        record["objects_uploaded"] += 1
    print(f"OBJECTS_UPLOADED {record['objects_uploaded']} BLOBS_REUSED {len(reused)}"); record["phase"] = "OBJECT_READBACK"
    for k, body in entries:
        if (live := client_get(k)) is None or sha(live) != sha(body):
            _abort(record, k, "READBACK_MISMATCH" if live is not None else None)
            return _retain(record, previous, KV_DAILY_LIMIT) if record["error_category"] == KV_DAILY_LIMIT else 1
        record["objects_verified"] += 1
    print(f"READBACK_VERIFIED {record['objects_verified']}"); record["phase"] = "POINTER_PUT"
    try: carry.mark_pointer_pending(run_dir)
    except (OSError, ValueError): return _abort(record, category="LOCAL_IO_FAILURE")
    put_before = PUT_ATTEMPTS; reservation.select(plan["assignment"]["snapshot:current"])
    if (pw := client_put("snapshot:current", ptr_fp)) or PUT_ATTEMPTS > put_before or LAST_CALL["error_category"] != "WRITE_BUDGET_UNAVAILABLE":
        record["pointer_state"] = "ATTEMPTED_UNCONFIRMED"
    if not pw: return _abort(record, "snapshot:current")
    record["phase"] = "POINTER_READBACK"
    if (live_ptr := client_get("snapshot:current")) is None or sha(live_ptr) != sha(ptr_raw):
        return _abort(record, "snapshot:current", "READBACK_MISMATCH" if live_ptr is not None else None)
    record["pointer_state"] = "READBACK_CONFIRMED"; print(f"POINTER_LAST {record['run_id']}"); record["phase"] = "LOCAL_LEDGER"
    ledger.update({k[len(BLOB_PREFIX):]: now for k in staged_files if k.startswith(BLOB_PREFIX) and k not in reused})
    save_ledger(ledger); carry.confirm_snapshot(run_dir); shutil.rmtree(staged, ignore_errors=True)
    _finish_call(record, "NONE"); record.update(status="SUCCEEDED", phase="COMPLETE"); return 0

def _safe_instant(value) -> str | None:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|\+00:00)", value): return None
    try: return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc).isoformat()
    except ValueError: return None

def read_freshness(record: dict) -> int:
    if (bundle := _fetch_remote_seal(record)) is None: return _abort(record)
    pointer_raw, ptr, _, _, seal, core_run = bundle
    core.req(type(seal.get("schema_version")) is int and seal["schema_version"] == 1 and seal.get("transaction_id") == ptr.get("transaction_id"), "")
    gen, data_as_of, paired = _safe_instant(seal.get("generated_at")), _safe_instant(seal.get("public_data_as_of")), "core_run_id" in seal
    core.req(paired == ("ranking_persisted_at" in seal) and gen is not None and gen == _safe_instant(ptr.get("promoted_at"))
             and data_as_of is not None and data_as_of == _safe_instant(ptr.get("public_data_as_of")), "")
    if paired: core.req((rank_at := _safe_instant(seal["ranking_persisted_at"])) is not None and datetime.fromisoformat(rank_at) <= datetime.fromisoformat(gen), "")
    member = lambda logical, run: _verify_entry_digest(seal["objects"].get(logical), f"snapshot:{run}:{logical}", 2 * 1024 * 1024)
    record["phase"] = "POINTER_READ"
    if (marker := member("last_successful_pipeline_timestamp", ptr["run_id"] if paired else core_run)) is None: return _abort(record)
    core.req(marker == seal["generated_at" if paired else "public_data_as_of"], "")
    record.update(run_id=ptr["run_id"], core_run_id=core_run, anchor=_safe_instant(marker), public_data_as_of=data_as_of, top20_state="UNKNOWN", report_generated_at=None)
    record["phase"] = "REPORT_READ"
    if (raw := member("v213:top20-report:latest", core_run)) is None: _finish_call(record); record["top20_state"] = "REPORT_READ_FAILED"; return 1
    record["phase"], report = "REPORT_PARSE", json.loads(raw); core.req(isinstance(report, dict), "")
    if report.get("status") == "INSUFFICIENT_EVIDENCE": record["top20_state"] = "INSUFFICIENT"
    else:
        rows, rtime = report.get("records"), _safe_instant(report.get("generated_at")); core.req(isinstance(rows, list) and rtime is not None, "")
        record.update(top20_state=f"RECORDS_{len(rows)}", report_generated_at=rtime)
    record["phase"] = "POINTER_READ"
    if (final_ptr := client_get("snapshot:current")) is None: return _abort(record)
    core.req(final_ptr == pointer_raw, ""); _finish_call(record, "NONE"); record.update(status="SUCCEEDED", phase="COMPLETE"); return 0

def main() -> int:
    global TOTAL_ATTEMPTS, PUT_ATTEMPTS, ACTIVE_WRITE_BUDGET, ACTIVE_WRITE_RESERVATION, ACTIVE_APPROVED_ALLOWANCE, LAST_ADMISSION_REASON, ACTIVE_ACCOUNT_PUT_CAP
    TOTAL_ATTEMPTS = PUT_ATTEMPTS = 0
    ACTIVE_WRITE_BUDGET = ACTIVE_WRITE_RESERVATION = ACTIVE_APPROVED_ALLOWANCE = ACTIVE_ACCOUNT_PUT_CAP = LAST_ADMISSION_REASON = None
    LAST_CALL.update(attempts=0, exit_code=None, error_category="NONE"); LAST_CALL_DETAIL.update(http_status=None, provider_code=None)
    ap = argparse.ArgumentParser(); modes = ap.add_mutually_exclusive_group(required=True)
    modes.add_argument("--run-dir"); modes.add_argument("--read-freshness", action="store_true")
    ap.add_argument("--outcome-path", type=Path, help="New safe outcome file; never overwrite an older result")
    ap.add_argument("--require-approved-allowance", action="store_true", help="Explicit rollout admission; never fall back to normal mode")
    ap.add_argument("--approved-allowance", type=Path, help="Controller-approved, day/window/R-bound one-use allowance")
    args = ap.parse_args()
    if args.read_freshness and (args.require_approved_allowance or args.approved_allowance is not None): ap.error("Allowance mode is valid only with --run-dir")
    record, stream, code = _outcome("WATCHDOG" if args.read_freshness else "SYNC"), None, 1
    if args.outcome_path is not None:
        try: stream = args.outcome_path.open("x", encoding="utf-8")
        except (OSError, ValueError): _finish_call(record, "OUTCOME_WRITE_FAILED")
    try:
        if args.outcome_path is None or stream is not None:
            if args.read_freshness: code = read_freshness(record)
            elif args.require_approved_allowance or args.approved_allowance is not None:
                code = sync_run(Path(args.run_dir), record, require_approved_allowance=args.require_approved_allowance, approved_allowance=args.approved_allowance)
            else: code = sync_run(Path(args.run_dir), record)
    except (ValueError, KeyError, TypeError): _finish_call(record, "PARSE_FAILED" if args.read_freshness else "INPUT_INVALID")
    except OSError: _finish_call(record, "LOCAL_IO_FAILURE")
    except Exception: _finish_call(record, "UNKNOWN")
    ACTIVE_WRITE_BUDGET = ACTIVE_WRITE_RESERVATION = ACTIVE_APPROVED_ALLOWANCE = ACTIVE_ACCOUNT_PUT_CAP = None; validate_outcome_wire(record)
    if stream is not None:
        try:
            with stream: json.dump(record, stream, separators=(",", ":"), allow_nan=False)
        except (OSError, ValueError): record.update(status="FAILED", error_category="OUTCOME_WRITE_FAILED"); code = 1
    marker = "WATCHDOG_OUTCOME" if args.read_freshness else "SYNC_OUTCOME"
    print(marker + " " + json.dumps(record, separators=(",", ":"), allow_nan=False))
    if code: print(f"{marker}_FAILED phase={record['phase']} category={record['error_category']} attempts={record['last_cli_attempts']} pointer_state={record['pointer_state']}", file=sys.stderr)
    return code

if __name__ == "__main__": sys.exit(main())
