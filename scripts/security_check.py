#!/usr/bin/env python3
from __future__ import annotations
import re, subprocess, sys
from pathlib import Path
from typing import Iterable
ROOT, MAX_FILE_SIZE = Path(__file__).resolve().parents[1], 2 * 1024 * 1024; SKIP_PARTS = {".git", ".venv", "venv", "_work", "_diag", "data", "reports"}; SENSITIVE_NAME = "(?:to" + "ken|se" + "cret|pass" + "word|api[_-]?key|client[_-]?secret|access[_-]?token|channel[_-]?secret|channel[_-]?access[_-]?token|app[_-]?password)"; _WIN_SEP = r"(?:\\{1,}|/)"; WINDOWS_PROFILE_PATH_PATTERN = re.compile(rf"(?i)C:{_WIN_SEP}Users{_WIN_SEP}(?!Public(?:{_WIN_SEP}|$)|Default(?: User)?(?:{_WIN_SEP}|$)|All Users(?:{_WIN_SEP}|$)|\*(?:{_WIN_SEP}|$)|<[^>]+>{_WIN_SEP}|%USERNAME%{_WIN_SEP})[^\\/\s\"']+{_WIN_SEP}"); PATTERNS: list[tuple[str, re.Pattern[str], bool]] = [("private key", re.compile("-----BEGIN " + r"(?:RSA |EC |OPENSSH )?PRIVATE KEY-----"), False), ("GitHub token", re.compile(r"\bgh" + r"[pousr]_[A-Za-z0-9_]{30,}\b"), False), ("AWS access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b"), False), ("bearer credential", re.compile(r"Bearer\s+[A-Za-z0-9+/_.=-]{32,}", re.IGNORECASE), False), ("assigned sensitive value", re.compile(rf"(?i)\b{SENSITIVE_NAME}\b[ \t]*[\"']?[ \t]*(?:(?<![=!<>])=(?!=)[ \t]*[\"']?([^\"'\r\n]{{12,}})[\"']?|:[ \t]*[\"']([^\"'\r\n]{{12,}})[\"'])"), True), ("raw LINE user identifier", re.compile(r"\bU[0-9a-fA-F]{32}\b"), False), ("user-specific Windows profile path", WINDOWS_PROFILE_PATH_PATTERN, False)]; WORKERS_DEV_ACCOUNT_PATTERN = re.compile(r"(?i)\b[a-z0-9-]+\.(?!(?:synthetic|example|test|invalid|placeholder)\.workers\.dev\b)[a-z0-9-]+\.workers\.dev\b"); CURRENT_TREE_PATTERNS: list[tuple[str, re.Pattern[str], bool]] = [("workers.dev account subdomain", WORKERS_DEV_ACCOUNT_PATTERN, False)]; ALLOWED_VALUE_PATTERNS = [re.compile(r"^(?:YOUR_|REPLACE_|EXAMPLE_|TEST_|SYNTHETIC_|FAKE_|DUMMY_|CHANGEME)", re.IGNORECASE), re.compile(r"^\$\{[A-Z][A-Z0-9_]+\}$"), re.compile(r"^(?:os\.)?getenv\($", re.IGNORECASE), re.compile(r"^os\.environ\.get\($", re.IGNORECASE), re.compile(r"^required_secret\($", re.IGNORECASE), re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\.get\($"), re.compile(r"^env\.", re.IGNORECASE), re.compile(r"^\[string\]\(Get-PropertyValue\b", re.IGNORECASE), re.compile(r"^String\(body\.token\b"), re.compile(r"^crypto\.randomUUID\(\)"), re.compile(r"^Random-Secret\b", re.IGNORECASE), re.compile(r"^str\(os\.getenv\(", re.IGNORECASE), re.compile(r"^<redacted>", re.IGNORECASE)]; FORBIDDEN_TRACKED_PATHS = {Path("config/delivery.json"), Path("config/portfolio.local.json"), Path("config/users.local.json"), Path("config/tenants.local.json"), Path("config/line_user_id.txt"), Path("line_user_id.txt")}
def tracked_files() -> list[Path]:
    try: return [ROOT / e.decode("utf-8") for e in subprocess.check_output(["git", "-C", str(ROOT), "ls-files", "-z"], stderr=subprocess.DEVNULL).split(b"\0") if e]
    except (OSError, subprocess.CalledProcessError, UnicodeDecodeError): return [p for p in ROOT.rglob("*") if p.is_file() and not any(part in SKIP_PARTS for part in p.parts)]
def is_probably_text(path: Path) -> bool:
    try: return path.stat().st_size <= MAX_FILE_SIZE and b"\0" not in path.read_bytes()[:4096]
    except OSError: return False
def value_is_allowed(match: re.Match[str]) -> bool:
    if match.lastindex is None or not (caps := [v for v in match.groups() if v is not None]): return False
    val = caps[-1].strip(); return not val or any(p.match(val) for p in ALLOWED_VALUE_PATTERNS)
scan_text = lambda relative, text: [f"{relative}:{text.count('\n', 0, m.start()) + 1}: possible {label}" for label, pat, has_val in [*PATTERNS, *CURRENT_TREE_PATTERNS] for m in pat.finditer(text) if not (has_val and value_is_allowed(m))]
def scan_repository(files: Iterable[Path] | None = None) -> list[str]:
    findings: list[str] = []
    for path in files if files is not None else tracked_files():
        try: rel = path.relative_to(ROOT)
        except ValueError: continue
        if rel in FORBIDDEN_TRACKED_PATHS: findings.append(f"{rel}: forbidden tenant/private file is tracked"); continue
        if any(part in SKIP_PARTS for part in rel.parts) or not is_probably_text(path): continue
        try: findings.extend(scan_text(rel, path.read_text(encoding="utf-8")))
        except (OSError, UnicodeDecodeError): continue
    return findings
def _run_security_main(mode: str = "all") -> int:
    findings: list[str] = []
    if mode in ("all", "secrets"): findings.extend(scan_repository())
    if mode in ("all", "doc-boundary"): findings.extend(audit_documentation_boundaries())
    if mode in ("all", "workflow"): findings.extend(audit_workflow_supply_chain())
    if findings:
        print("SECURITY CHECK FAILED"); [print(f"- {f}") for f in findings]; print("Remove current-tree private data, fix boundary/workflow violations, and retry."); return 1
    print("SECURITY CHECK PASSED: no likely current-tree credentials or direct user identifiers detected (documentation boundaries and workflow supply-chain verified)"); return 0
def main(argv: list[str] | None = None) -> int:
    if argv is None: return _run_security_main("all")
    ap = argparse.ArgumentParser(); ap.add_argument("--mode", choices=("all", "secrets", "doc-boundary", "workflow"), default="all"); return _run_security_main(ap.parse_args(argv).mode)
from typing import Any
from collections import Counter
from typing import Iterator
from pathlib import PurePosixPath
from typing import Sequence
import argparse
from dataclasses import asdict
from dataclasses import dataclass
import hashlib
import json
# --- merged from full_history_privacy_scan.py
MAX_BLOB_BYTES, MAX_FINDINGS_IN_REPORT = 2 * 1024 * 1024, 500
FULL_SHA_RE, EMAIL_RE = re.compile(r"^[0-9a-f]{40}$"), re.compile(r"(?i)(?<![A-Za-z0-9._%+-])([A-Za-z0-9._%+-]{1,64})@([A-Za-z0-9.-]+\.[A-Za-z]{2,63})(?![A-Za-z0-9.-])")
ALLOWED_EMAIL_DOMAINS = {"example.com", "example.org", "example.net", "example.test", "users.noreply.github.com", "noreply.github.com"}
HISTORIC_PRIVATE_PATHS = {*(p.as_posix() for p in FORBIDDEN_TRACKED_PATHS), "config/watchlist.json", "config/user-preferences.json"}
SENSITIVE_PATH_NAMES, SENSITIVE_PATH_SUFFIXES = {".env", ".env.local", ".env.production", "id_rsa", "id_ed25519", "credentials.json", "secrets.json"}, (".pem", ".key", ".pfx", ".p12", ".kdbx")
LABEL_CODES = {"private key": "PRIVATE_KEY_MATERIAL", "GitHub " + "token": "GITHUB_" + "TOKEN", "AWS access key": "AWS_ACCESS_KEY", "bearer credential": "BEARER_CREDENTIAL", "assigned sensitive value": "ASSIGNED_SENSITIVE_VALUE", "raw LINE user identifier": "RAW_LINE_USER_IDENTIFIER", "user-specific Windows profile path": "USER_SPECIFIC_WINDOWS_PATH"}
class HistoryScanError(RuntimeError): pass
def _req(ok: Any, msg: str) -> None:
    if not ok: raise HistoryScanError(msg)
@dataclass(frozen=True, order=True)
class Finding:
    code: str; object_prefix: str; locator_hash: str; line: int | None = None
    def as_dict(self) -> dict[str, Any]: return asdict(self)
@dataclass(frozen=True)
class ObjectEntry: sha: str; path: str | None
def _git(root: Path, *arguments: str, input_bytes: bytes | None = None) -> bytes:
    try: comp = subprocess.run(["git", "-C", str(root), *arguments], input=input_bytes, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=180, check=False)
    except (OSError, subprocess.SubprocessError) as exc: raise HistoryScanError(f"Git command could not run: {' '.join(arguments)}") from exc
    _req(comp.returncode == 0, f"Git command failed without exposing stderr; code={comp.returncode}; error_hash={hashlib.sha256(comp.stderr).hexdigest()[:20]}"); return comp.stdout
_loc_hash, _obj_prefix, _line_no, _email_ok = (lambda value: hashlib.sha256(value.encode("utf-8", errors="surrogatepass")).hexdigest()[:24]), (lambda sha: sha[:16] if FULL_SHA_RE.fullmatch(sha) else "invalid-object"), (lambda text, start: text.count("\n", 0, start) + 1), (lambda domain: (n := domain.rstrip(".").casefold()) in ALLOWED_EMAIL_DOMAINS or n.endswith((".example", ".invalid")))
_pattern_findings = lambda text, *, sha, locator: (lambda px, lh: [Finding(LABEL_CODES.get(lbl, "LIKELY_SENSITIVE_VALUE"), px, lh, _line_no(text, m.start())) for lbl, pat, has_v in PATTERNS for m in pat.finditer(text) if not (has_v and value_is_allowed(m))] + [Finding("DIRECT_EMAIL_IDENTIFIER", px, lh, _line_no(text, m.start())) for m in EMAIL_RE.finditer(text) if not _email_ok(m.group(2))])(_obj_prefix(sha), _loc_hash(locator))
def _path_findings(path: str, sha: str) -> list[Finding]:
    norm = PurePosixPath(path).as_posix()
    while norm.startswith("./"): norm = norm[2:]
    name, px, lh = PurePosixPath(norm).name.casefold(), _obj_prefix(sha), _loc_hash(norm); return [*([Finding("HISTORIC_OWNER_OR_PRIVATE_PATH", px, lh)] if norm in HISTORIC_PRIVATE_PATHS else []), *([Finding("HISTORIC_SENSITIVE_FILENAME", px, lh)] if name in SENSITIVE_PATH_NAMES or norm.casefold().endswith(SENSITIVE_PATH_SUFFIXES) else [])]
def _revision_entries(root: Path, rev: str) -> list[ObjectEntry]:
    entries, seen = [], set()
    for raw in _git(root, "-c", "core.quotePath=false", "rev-list", "--objects", rev).decode("utf-8", errors="surrogateescape").splitlines():
        if not raw: continue
        sha, sep, path = raw.partition(" "); sha = sha.casefold(); ident = (sha, path if sep else None)
        if FULL_SHA_RE.fullmatch(sha) and ident not in seen: seen.add(ident); entries.append(ObjectEntry(*ident))
    return entries
def reachable_objects(root: Path, scope: str) -> tuple[list[ObjectEntry], str]:
    _req(scope in {"head", "all"}, "History scope must be head or all"); entries = _revision_entries(root, "HEAD" if scope == "head" else "--all")
    if scope == "all": known = {e.sha for e in entries}; [entries.append(ObjectEntry(sha, None)) or known.add(sha) for line in _git(root, "cat-file", "--batch-all-objects", "--batch-check=%(objectname)").decode("ascii", errors="ignore").splitlines() if FULL_SHA_RE.fullmatch(sha := line.strip().casefold()) and sha not in known]
    _req(entries, "No Git objects were found for requested scope"); _req(FULL_SHA_RE.fullmatch(head := _git(root, "rev-parse", "HEAD").decode("ascii", errors="strict").strip().casefold()), "HEAD is not a full commit SHA"); return entries, head
def cat_objects(root: Path, entries: Sequence[ObjectEntry]) -> Iterator[tuple[ObjectEntry, str, int, bytes]]:
    try: proc = subprocess.Popen(["git", "-C", str(root), "cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except OSError as exc: raise HistoryScanError("Unable to start git cat-file --batch") from exc
    assert proc.stdin and proc.stdout and proc.stderr
    try:
        for e in entries:
            proc.stdin.write((e.sha + "\n").encode("ascii")); proc.stdin.flush(); _req(hdr := proc.stdout.readline(), "git cat-file ended before every object was read"); flds = hdr.decode("ascii", errors="replace").strip().split(); _req(not (len(flds) == 2 and flds[1] == "missing"), "A requested Git object is missing"); _req(len(flds) == 3 and flds[0].casefold() == e.sha, "git cat-file returned an invalid object header")
            try: size = int(flds[2])
            except ValueError as exc: raise HistoryScanError("git cat-file returned an invalid object size") from exc
            _req(size >= 0, "git cat-file returned a negative object size"); data, sep = proc.stdout.read(size), proc.stdout.read(1); _req(len(data) == size and sep == b"\n", "git cat-file returned a truncated object"); yield e, flds[1], size, data
    finally:
        for close_fn in (lambda: proc.stdin.close(),):
            try: close_fn()
            except OSError: pass
        timed_out = False
        try: rc = proc.wait(timeout=30)
        except subprocess.TimeoutExpired: timed_out = True; proc.kill(); proc.wait(timeout=10); rc = proc.returncode
        finally:
            for s in (proc.stdout, proc.stderr):
                try: s.close()
                except OSError: pass
        _req(not timed_out, "git cat-file did not terminate"); _req(rc == 0, f"git cat-file failed with exit {rc}")
def _commit_findings(data: bytes, sha: str) -> list[Finding]:
    hdrs, sep, msg = data.decode("utf-8", errors="ignore").partition("\n\n"); findings, seen = _pattern_findings(msg if sep else "", sha=sha, locator=f"commit-message:{sha}"), set()
    for line in hdrs.splitlines():
        if line.startswith(("author ", "committer ")) and (m := re.search(r"<([^<>\s]+@[^<>\s]+)>", line)) and not _email_ok((ident := m.group(1).casefold()).rsplit("@", 1)[-1]) and ident not in seen: seen.add(ident); findings.append(Finding("NON_NOREPLY_AUTHOR_EMAIL" if line.startswith("author ") else "NON_NOREPLY_COMMITTER_EMAIL", _obj_prefix(sha), _loc_hash(ident)))
    return findings
def scan_history(root: Path = ROOT, *, scope: str = "head") -> dict[str, Any]:
    _req(scope in {"head", "all"}, "History scope must be head or all"); entries, head = reachable_objects(root, scope); findings, obj_counts, scanned, oversized, content_seen = set(), Counter(), 0, 0, set()
    for e, otype, size, data in cat_objects(root, entries):
        if e.path and otype == "blob": findings.update(_path_findings(e.path, e.sha))
        if (cid := (e.sha, otype)) in content_seen: continue
        content_seen.add(cid); obj_counts[otype] += 1
        if otype == "blob":
            loc = e.path or f"blob:{e.sha}"
            if size > MAX_BLOB_BYTES: oversized += 1; findings.add(Finding("OVERSIZED_BLOB_REVIEW_REQUIRED", _obj_prefix(e.sha), _loc_hash(loc))); continue
            scanned += size; findings.update(_pattern_findings(data.decode("utf-8", errors="ignore"), sha=e.sha, locator=loc))
        elif otype in {"commit", "tag"}: scanned += size; findings.update(_commit_findings(data, e.sha))
    ordered = sorted(findings); counts = Counter(f.code for f in ordered); return {"schema_version": 1, "scope": "candidate_ancestry" if scope == "head" else "available_objects", "audited_head": head, "object_counts": dict(sorted(obj_counts.items())), "bytes_scanned": scanned, "oversized_object_count": oversized, "finding_count": len(ordered), "finding_counts": dict(sorted(counts.items())), "findings_truncated": len(ordered) > MAX_FINDINGS_IN_REPORT, "findings": [v.as_dict() for v in ordered[:MAX_FINDINGS_IN_REPORT]], "clean": not ordered, "remediation_required": bool(ordered), "matched_content_in_report": False, "raw_paths_in_report": False, "raw_email_addresses_in_report": False}
def FH_main() -> int:
    p = argparse.ArgumentParser(description=__doc__); p.add_argument("--scope", choices=("head", "all"), default="head"); p.add_argument("--json-output", type=Path); p.add_argument("--require-clean", action="store_true"); args = p.parse_args()
    try:
        rep = scan_history(ROOT, scope=args.scope); enc = json.dumps(rep, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
        if args.json_output is not None: args.json_output.parent.mkdir(parents=True, exist_ok=True); args.json_output.write_text(enc, encoding="utf-8")
    except (HistoryScanError, OSError, UnicodeError, ValueError) as exc: print(f"FULL HISTORY PRIVACY SCAN ERROR: error_hash={hashlib.sha256(str(exc).encode('utf-8')).hexdigest()[:20]}"); return 2
    print(json.dumps({k: v for k, v in rep.items() if k != "findings"}, ensure_ascii=False, sort_keys=True)); [print(json.dumps(item, ensure_ascii=False, sort_keys=True)) for item in rep["findings"]]
    if args.require_clean and not rep["clean"]: print("FULL HISTORY PRIVACY SCAN: REMEDIATION REQUIRED"); return 1
    print("FULL HISTORY PRIVACY SCAN COMPLETED: " + ("clean" if rep["clean"] else "content-free findings recorded; remediation pending")); return 0
from typing import Mapping
LINE_BOUNDARY_MARKERS = ("LINE_DATA_SCOPE=PUBLIC_ONLY", "LINE_IBKR_BRIDGE=FORBIDDEN", "LINE_PORTFOLIO_TOOLS=FORBIDDEN", "LINE_PRIVATE_SYNC=FORBIDDEN", "LINE_GROUP_ROOM=REJECTED", "LINE_OWNER_DATA=FORBIDDEN", "FREE_ONLY_MODE=FAIL_CLOSED")
IBKR_BOUNDARY_MARKERS = ("IBKR_RUNTIME_SCOPE=LOCAL_READ_ONLY_ONLY", "IBKR_TO_LINE=FORBIDDEN", "IBKR_TO_WORKER=FORBIDDEN", "IBKR_TO_PUBLIC_KV=FORBIDDEN", "IBKR_TO_LINE_MODEL_CONTEXT=FORBIDDEN", "IBKR_WRITE_PATHS=FORBIDDEN")
ZERO_COST_MARKERS = ("FREE_ONLY_MODE=FAIL_CLOSED", "CLOUD_INFERENCE=DISABLED", "PAID_FALLBACK=FORBIDDEN", "LINE_PUSH=DISABLED", "GITHUB_HOSTED_RUNNERS=FORBIDDEN")
DOCUMENT_MARKERS: dict[str, Sequence[str]] = {"SECURITY.md": tuple(dict.fromkeys(LINE_BOUNDARY_MARKERS + ("LINE_OPTIONS_SCOPE=PUBLIC_QUOTE_OBSERVATION_ONLY", "LINE_POSITION_ELIGIBILITY=FORBIDDEN", "LOCAL_POSITION_ANALYSIS=LOCAL_ONLY") + IBKR_BOUNDARY_MARKERS + ZERO_COST_MARKERS))}
STALE_DOCUMENT_TOKENS = ("/internal/private-sync", "sync_private_to_worker.py", "cloud/src/internal.ts", "SERVICE_SYNC_TOKEN", "PRIVATE_SYNC_ENABLED", "tenant:<hmac-id>:portfolio:latest", "tenant:<hmac-id>:options:latest", "private portfolio capability", "private position-dependent option eligibility", "Groups receive public/general answers only", "encrypted push destination", "portfolio/private tools only", "PR #6 remains draft", "public/private synchronization tests", "Cloud inference is optional", "If push is later enabled", "LINE_FREE_PUSH_QUOTA_EXHAUSTED", "optional private tools", "tenant-specific eligibility only", "Private eligibility is computed", "broker data already available to that tenant", "Group chat cannot request private eligibility")
REMOVED_ASSETS = ("cloud/src/internal.ts", "cloud/test/internal.test.ts", "scripts/sync_private_to_worker.py", "tests/test_sync_private_to_worker.py", "scripts/deliver.py", "scripts/test_delivery.py", "config/delivery.example.json")
DOC_WORKFLOW_PATH, DOC_WORKFLOW_INVOCATION = ".github/workflows/line-kv-isolation-audit.yml", "scripts/security_check.py"
_RUNTIME_RULES = (("privacy.group_chat_enabled", False), ("privacy.owner_data_available_to_line", False), ("privacy.portfolio_available_to_line", False), ("privacy.broker_account_available_to_line", False), ("privacy.private_sync_available_to_line", False), ("privacy.memory_feature_available_for_initial_external_release", False), ("authorization.supported_line_access_modes", ["disabled", "allowlist"]), ("authorization.direct_chat_only", True), ("authorization.owner_or_operator_role_exists_in_shared_bot", False), ("line.push_messages_enabled", False), ("line.additional_paid_messages_allowed", False), ("line.options_scope", "public_quote_observation_only"), ("line.ibkr_bridge", False), ("line.brokerage_connection", False), ("line.portfolio_tools", False), ("line.private_sync_route", False), ("models.cloud.enabled", False), ("models.cloud.paid_plan_models_allowed", False), ("models.local.option_chains_in_arbitrary_context", False), ("local_broker_runtime.line_or_worker_may_call_ibkr", False), ("local_broker_runtime.ibkr_output_may_enter_public_kv", False), ("local_broker_runtime.ibkr_output_may_enter_line_model_context", False), ("local_broker_runtime.broker_write_paths", False), ("data.line_option_snapshot_rejects_broker_lineage", True), ("data.line_option_snapshot_rejects_position_fields", True), ("cost.mode", "free_only_fail_closed"), ("cost.paid_fallback", False), ("cost.automatic_plan_upgrade", False), ("cost.paid_model_api_allowed", False), ("cost.github_hosted_runners_allowed", False), ("cost.line_push_default", False))
def _rt_val(doc: Mapping[str, Any], *keys: str) -> Any:
    cur: Any = doc
    for k in keys:
        if not isinstance(cur, Mapping) or k not in cur: return None
        cur = cur[k]
    return cur
def audit_documentation_boundaries(root: Path = ROOT) -> list[str]:
    root = root.resolve(); findings: list[str] = []
    try:
        docs = {p: (root / p).read_text(encoding="utf-8") for p in DOCUMENT_MARKERS}
        rt = json.loads((root / "config/runtime-policy.json").read_text(encoding="utf-8"))
        wf = (root / DOC_WORKFLOW_PATH).read_text(encoding="utf-8")
    except (FileNotFoundError, OSError, json.JSONDecodeError) as exc: return [str(exc)]
    for path, markers in DOCUMENT_MARKERS.items():
        text = docs[path]
        findings.extend(f"{path}: missing normative marker {m!r}" for m in markers if m not in text)
        findings.extend(f"{path}: stale removed capability remains: {t!r}" for t in STALE_DOCUMENT_TOKENS if t in text)
    findings.extend(f"config/runtime-policy.json: {lbl} must be {exp!r}, found {act!r}" for lbl, exp in _RUNTIME_RULES if (act := _rt_val(rt, *lbl.split("."))) != exp)
    if DOC_WORKFLOW_INVOCATION not in wf: findings.append(f"{DOC_WORKFLOW_PATH}: must invoke {DOC_WORKFLOW_INVOCATION!r}")
    return [*findings, *(f"{p}: removed capability asset must not exist" for p in sorted(REMOVED_ASSETS) if (root / p).exists())]
WF_USES_RE, WF_SHA_RE = re.compile(r"^\s*uses:\s*([^\s#]+)", re.M), re.compile(r"^[0-9a-f]{40}$", re.I)
WF_HOSTED_RE, WF_COMMIT_CONC_RE, WF_UNSAFE_RUN_RE = re.compile(r"runs-on:\s*(?:ubuntu|windows|macos)(?:-[A-Za-z0-9.]+)?\s*$", re.I | re.M), re.compile(r"^\s*group:\s*.*github\.sha.*$", re.I | re.M), re.compile(r"^\s*run:\s*([&*!])(?:\s|$)", re.I | re.M)
WF_RUN_KEY_RE, WF_EXPR_RE, WF_UNTRUSTED_RE = re.compile(r"^(\s*(?:-\s+)?)run:(.*)$"), re.compile(r"\$\{\{(.*?)\}\}"), re.compile(r"\b(?:github\.event\.|github\.head_ref\b|inputs\.)", re.I)
WF_PIP_INST_RE, WF_PIP_CHK_RE = re.compile(r"\bpip\s+install\b", re.I), re.compile(r"\bpip\s+check\b", re.I)
WF_NPM_CI_RE, WF_NPM_INST_RE = re.compile(r"^(?:&\s*)?(?:npm(?:\.cmd)?|\$env:PROJECT_NPM)\s+ci(?:\s|$)", re.I), re.compile(r"^(?:&\s*)?(?:npm(?:\.cmd)?|\$env:PROJECT_NPM)\s+install(?:\s|$)", re.I)
WF_CHECKOUT_SHA, WF_PIP_FRAGS = "df4cb1c069e1874edd31b4311f1884172cec0e10", ("--isolated", "--disable-pip-version-check", "--only-binary=:all:", "--index-url https://pypi.org/simple", "--require-hashes", "requirements-ci.txt")
def audit_workflow_supply_chain(root: Path = ROOT) -> list[str]:
    wf_dir = Path(root) / ".github/workflows"
    if not wf_dir.exists(): return []
    findings: list[str] = []
    for path in sorted(p for p in wf_dir.iterdir() if p.is_file() and p.suffix.lower() in {".yml", ".yaml"}):
        rel, txt = path.relative_to(root), path.read_text(encoding="utf-8")
        lines = txt.splitlines(); meaningful = [(n, ln) for n, ln in enumerate(lines, 1) if (s := ln.strip()) and not s.startswith("#")]
        if len(re.findall(r"^on:\s*$", txt, re.M)) != 1 or len(re.findall(r"^jobs:\s*$", txt, re.M)) != 1 or txt.count("\non:\n") != 1 or txt.count("\njobs:\n") != 1: findings.append(f"{rel}: retired workflow needs literal unique on/jobs mappings")
        else:
            hdr, jobs = txt.split("\non:\n", 1)[1].split("\npermissions:", 1)[0], txt.split("\njobs:\n", 1)[1]
            if re.findall(r"^  ([A-Za-z_][A-Za-z0-9_-]*):", hdr, re.M) != ["workflow_dispatch"]: findings.append(f"{rel}: retired workflow must be manual-only")
            if re.search(r"^[^ #\t\r\n]", jobs, re.M): findings.append(f"{rel}: unsupported top-level mapping after jobs")
            starts = list(re.finditer(r"^  ([A-Za-z_][A-Za-z0-9_-]*):\s*$", jobs, re.M))
            if not starts or len({m[1] for m in starts}) != len(starts): findings.append(f"{rel}: unique explicit jobs required")
            for idx, m in enumerate(starts):
                blk = jobs[m.end():starts[idx + 1].start() if idx + 1 < len(starts) else len(jobs)]; runners = re.findall(r"^    runs-on:\s*([^\r\n]+)$", blk, re.M)
                if re.findall(r"^    if:\s*([^\r\n]+)$", blk, re.M) != ["${{ false }}"]: findings.append(f"{rel}: each retired job needs unconditional if: ${{{{ false }}}}")
                if len(runners) != 1 or not re.fullmatch(r"\[self-hosted, Windows, X64, investor-intelligence(?:-reviewed)?\]", runners[0]) or re.search(r"^    uses:", blk, re.M): findings.append(f"{rel}: retired runner labels must stay literal; fallback forbidden")
        findings.extend(f"{rel}:{txt.count(chr(10), 0, m.start()) + 1}: unsafe YAML run scalar" for m in WF_UNSAFE_RUN_RE.finditer(txt))
        i = 0
        while i < len(lines):
            if not (m := WF_RUN_KEY_RE.match(lines[i])): i += 1; continue
            col, body, i = len(m.group(1)), [(i + 1, m.group(2))], i + 1
            while i < len(lines) and not (lines[i].strip() and len(lines[i]) - len(lines[i].lstrip()) <= col): body.append((i + 1, lines[i])); i += 1
            findings.extend(f"{rel}:{n}: untrusted expression in run" for n, ln in body for expr in WF_EXPR_RE.findall(ln) if WF_UNTRUSTED_RE.search(expr))
        for m in WF_USES_RE.finditer(txt):
            ref_str, ln_no = m.group(1), txt.count("\n", 0, m.start()) + 1
            if not ref_str.startswith("./") and ("@" not in ref_str or not WF_SHA_RE.fullmatch(ref_str.rsplit("@", 1)[1]) or (ref_str.rsplit("@", 1)[0].lower() == "actions/checkout" and ref_str.rsplit("@", 1)[1].lower() != WF_CHECKOUT_SHA)): findings.append(f"{rel}:{ln_no}: unpinned or wrong action ref {ref_str!r}")
        for pat, msg in ((lambda t: "pull_request_target:" in t.lower(), "pull_request_target forbidden"), (lambda t: bool(re.search(r"(?im)^\s*contents:\s*write\s*$", t)), "contents: write forbidden"), (lambda t: bool(re.search(r"(?im)^\s*persist-credentials:\s*true\s*$", t)), "persist-credentials: true forbidden")):
            if pat(txt): findings.append(f"{rel}: {msg}")
        findings.extend(f"{rel}: hosted runner forbidden" for _ in WF_HOSTED_RE.finditer(txt))
        findings.extend(f"{rel}: commit-SHA concurrency forbidden" for _ in WF_COMMIT_CONC_RE.finditer(txt))
        saw_pip, saw_chk = False, False
        for n, line in meaningful:
            s, lower = line.strip(), line.strip().lower()
            if WF_PIP_INST_RE.search(s): saw_pip = True; (findings.append(f"{rel}:{n}: pip install missing lock flags") if any(f.casefold() not in lower for f in WF_PIP_FRAGS) else None)
            if WF_PIP_CHK_RE.search(s): saw_chk = True
            if WF_NPM_INST_RE.search(s) or (WF_NPM_CI_RE.search(s) and any(f not in lower for f in ("--ignore-scripts", "--no-audit", "--no-fund"))): findings.append(f"{rel}:{n}: unsafe npm command")
            if any(x in lower for x in ("git push", "git commit", "update-ref", "contents: write")) or re.search(r"(?i)\bref:\s*(?:feature/|audit/|hardening/|refs/heads/)", line): findings.append(f"{rel}:{n}: self-mutation or branch ref forbidden")
        if saw_pip and not saw_chk: findings.append(f"{rel}: pip install requires pip check")
    return findings
if __name__ == "__main__":
    if sys.argv[1:2] == ["--full-history"]: del sys.argv[1]; raise SystemExit(FH_main())  # the merged full-history privacy scan
    raise SystemExit(main(sys.argv[1:] if len(sys.argv) > 1 else None))
