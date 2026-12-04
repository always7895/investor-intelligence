#!/usr/bin/env python3
"""Content-free privacy and credential inventory for candidate Git history."""
from __future__ import annotations

import argparse, hashlib, json, re, subprocess, sys
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Iterator, Sequence

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path: sys.path.insert(0, str(SCRIPTS_DIR))
from security_check import FORBIDDEN_TRACKED_PATHS, PATTERNS, value_is_allowed  # noqa: E402

MAX_BLOB_BYTES, MAX_FINDINGS_IN_REPORT = 2 * 1024 * 1024, 500
FULL_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
EMAIL_RE = re.compile(r"(?i)(?<![A-Za-z0-9._%+-])([A-Za-z0-9._%+-]{1,64})@([A-Za-z0-9.-]+\.[A-Za-z]{2,63})(?![A-Za-z0-9.-])")
ALLOWED_EMAIL_DOMAINS = {"example.com", "example.org", "example.net", "example.test", "users.noreply.github.com", "noreply.github.com"}
HISTORIC_PRIVATE_PATHS = {*(p.as_posix() for p in FORBIDDEN_TRACKED_PATHS), "config/watchlist.json", "config/user-preferences.json"}
SENSITIVE_PATH_NAMES = {".env", ".env.local", ".env.production", "id_rsa", "id_ed25519", "credentials.json", "secrets.json"}
SENSITIVE_PATH_SUFFIXES = (".pem", ".key", ".pfx", ".p12", ".kdbx")
LABEL_CODES = {
    "private key": "PRIVATE_KEY_MATERIAL", "GitHub " + "token": "GITHUB_" + "TOKEN",
    "AWS access key": "AWS_ACCESS_KEY", "bearer credential": "BEARER_CREDENTIAL",
    "assigned sensitive value": "ASSIGNED_SENSITIVE_VALUE", "raw LINE user identifier": "RAW_LINE_USER_IDENTIFIER",
    "user-specific Windows profile path": "USER_SPECIFIC_WINDOWS_PATH",
}

class HistoryScanError(RuntimeError): pass

@dataclass(frozen=True, order=True)
class Finding:
    code: str; object_prefix: str; locator_hash: str; line: int | None = None
    def as_dict(self) -> dict[str, Any]: return asdict(self)

@dataclass(frozen=True)
class ObjectEntry:
    sha: str; path: str | None

def _git(root: Path, *arguments: str, input_bytes: bytes | None = None) -> bytes:
    try: comp = subprocess.run(["git", "-C", str(root), *arguments], input=input_bytes, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=180, check=False)
    except (OSError, subprocess.SubprocessError) as exc: raise HistoryScanError(f"Git command could not run: {' '.join(arguments)}") from exc
    if comp.returncode != 0:
        raise HistoryScanError(f"Git command failed without exposing stderr; code={comp.returncode}; error_hash={hashlib.sha256(comp.stderr).hexdigest()[:20]}")
    return comp.stdout

def _loc_hash(value: str) -> str: return hashlib.sha256(value.encode("utf-8", errors="surrogatepass")).hexdigest()[:24]
def _obj_prefix(sha: str) -> str: return sha[:16] if FULL_SHA_RE.fullmatch(sha) else "invalid-object"
def _line_no(text: str, start: int) -> int: return text.count("\n", 0, start) + 1
def _email_ok(domain: str) -> bool:
    n = domain.rstrip(".").casefold()
    return n in ALLOWED_EMAIL_DOMAINS or n.endswith((".example", ".invalid"))

def _pattern_findings(text: str, *, sha: str, locator: str) -> list[Finding]:
    px, lh = _obj_prefix(sha), _loc_hash(locator); out: list[Finding] = []
    for lbl, pat, has_v in PATTERNS:
        code = LABEL_CODES.get(lbl, "LIKELY_SENSITIVE_VALUE")
        for m in pat.finditer(text):
            if not (has_v and value_is_allowed(m)): out.append(Finding(code, px, lh, _line_no(text, m.start())))
    for m in EMAIL_RE.finditer(text):
        if not _email_ok(m.group(2)): out.append(Finding("DIRECT_EMAIL_IDENTIFIER", px, lh, _line_no(text, m.start())))
    return out

def _path_findings(path: str, sha: str) -> list[Finding]:
    norm = PurePosixPath(path).as_posix()
    while norm.startswith("./"): norm = norm[2:]
    name, px, lh, out = PurePosixPath(norm).name.casefold(), _obj_prefix(sha), _loc_hash(norm), []
    if norm in HISTORIC_PRIVATE_PATHS: out.append(Finding("HISTORIC_OWNER_OR_PRIVATE_PATH", px, lh))
    if name in SENSITIVE_PATH_NAMES or norm.casefold().endswith(SENSITIVE_PATH_SUFFIXES): out.append(Finding("HISTORIC_SENSITIVE_FILENAME", px, lh))
    return out

def _revision_entries(root: Path, rev: str) -> list[ObjectEntry]:
    entries: list[ObjectEntry] = []; seen: set[tuple[str, str | None]] = set()
    for raw in _git(root, "-c", "core.quotePath=false", "rev-list", "--objects", rev).decode("utf-8", errors="surrogateescape").splitlines():
        if not raw: continue
        sha, sep, path = raw.partition(" "); sha = sha.casefold(); ident = (sha, path if sep else None)
        if FULL_SHA_RE.fullmatch(sha) and ident not in seen: seen.add(ident); entries.append(ObjectEntry(*ident))
    return entries

def reachable_objects(root: Path, scope: str) -> tuple[list[ObjectEntry], str]:
    if scope == "head": entries = _revision_entries(root, "HEAD")
    elif scope == "all":
        entries = _revision_entries(root, "--all"); known = {e.sha for e in entries}
        for line in _git(root, "cat-file", "--batch-all-objects", "--batch-check=%(objectname)").decode("ascii", errors="ignore").splitlines():
            sha = line.strip().casefold()
            if FULL_SHA_RE.fullmatch(sha) and sha not in known: known.add(sha); entries.append(ObjectEntry(sha, None))
    else: raise HistoryScanError("History scope must be head or all")
    if not entries: raise HistoryScanError("No Git objects were found for requested scope")
    head = _git(root, "rev-parse", "HEAD").decode("ascii", errors="strict").strip().casefold()
    if not FULL_SHA_RE.fullmatch(head): raise HistoryScanError("HEAD is not a full commit SHA")
    return entries, head

def cat_objects(root: Path, entries: Sequence[ObjectEntry]) -> Iterator[tuple[ObjectEntry, str, int, bytes]]:
    try: proc = subprocess.Popen(["git", "-C", str(root), "cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except OSError as exc: raise HistoryScanError("Unable to start git cat-file --batch") from exc
    assert proc.stdin and proc.stdout and proc.stderr
    try:
        for e in entries:
            proc.stdin.write((e.sha + "\n").encode("ascii")); proc.stdin.flush(); hdr = proc.stdout.readline()
            if not hdr: raise HistoryScanError("git cat-file ended before every object was read")
            flds = hdr.decode("ascii", errors="replace").strip().split()
            if len(flds) == 2 and flds[1] == "missing": raise HistoryScanError("A requested Git object is missing")
            if len(flds) != 3 or flds[0].casefold() != e.sha: raise HistoryScanError("git cat-file returned an invalid object header")
            try: size = int(flds[2])
            except ValueError as exc: raise HistoryScanError("git cat-file returned an invalid object size") from exc
            if size < 0: raise HistoryScanError("git cat-file returned a negative object size")
            data, sep = proc.stdout.read(size), proc.stdout.read(1)
            if len(data) != size or sep != b"\n": raise HistoryScanError("git cat-file returned a truncated object")
            yield e, flds[1], size, data
    finally:
        for s in (proc.stdin,):
            try: s.close()
            except OSError: pass
        timed_out = False
        try: rc = proc.wait(timeout=30)
        except subprocess.TimeoutExpired: timed_out = True; proc.kill(); proc.wait(timeout=10); rc = proc.returncode
        finally:
            for s in (proc.stdout, proc.stderr):
                try: s.close()
                except OSError: pass
        if timed_out: raise HistoryScanError("git cat-file did not terminate")
        if rc != 0: raise HistoryScanError(f"git cat-file failed with exit {rc}")

def _commit_findings(data: bytes, sha: str) -> list[Finding]:
    hdrs, sep, msg = data.decode("utf-8", errors="ignore").partition("\n\n")
    findings = _pattern_findings(msg if sep else "", sha=sha, locator=f"commit-message:{sha}")
    seen: set[str] = set()
    for line in hdrs.splitlines():
        if not line.startswith(("author ", "committer ")): continue
        m = re.search(r"<([^<>\s]+@[^<>\s]+)>", line)
        if not m: continue
        ident = m.group(1).casefold()
        if _email_ok(ident.rsplit("@", 1)[-1]) or ident in seen: continue
        seen.add(ident)
        findings.append(Finding("NON_NOREPLY_AUTHOR_EMAIL" if line.startswith("author ") else "NON_NOREPLY_COMMITTER_EMAIL", _obj_prefix(sha), _loc_hash(ident)))
    return findings

def scan_history(root: Path = ROOT, *, scope: str = "head") -> dict[str, Any]:
    if scope not in {"head", "all"}: raise HistoryScanError("History scope must be head or all")
    entries, head = reachable_objects(root, scope)
    findings: set[Finding] = set(); obj_counts: Counter[str] = Counter(); scanned = oversized = 0; content_seen: set[tuple[str, str]] = set()
    for e, otype, size, data in cat_objects(root, entries):
        if e.path and otype == "blob": findings.update(_path_findings(e.path, e.sha))
        cid = (e.sha, otype)
        if cid in content_seen: continue
        content_seen.add(cid); obj_counts[otype] += 1
        if otype == "blob":
            loc = e.path or f"blob:{e.sha}"
            if size > MAX_BLOB_BYTES:
                oversized += 1; findings.add(Finding("OVERSIZED_BLOB_REVIEW_REQUIRED", _obj_prefix(e.sha), _loc_hash(loc))); continue
            scanned += size; findings.update(_pattern_findings(data.decode("utf-8", errors="ignore"), sha=e.sha, locator=loc))
        elif otype in {"commit", "tag"}:
            scanned += size; findings.update(_commit_findings(data, e.sha))
    ordered = sorted(findings); counts = Counter(f.code for f in ordered)
    return {
        "schema_version": 1, "scope": "candidate_ancestry" if scope == "head" else "available_objects", "audited_head": head,
        "object_counts": dict(sorted(obj_counts.items())), "bytes_scanned": scanned, "oversized_object_count": oversized,
        "finding_count": len(ordered), "finding_counts": dict(sorted(counts.items())), "findings_truncated": len(ordered) > MAX_FINDINGS_IN_REPORT,
        "findings": [v.as_dict() for v in ordered[:MAX_FINDINGS_IN_REPORT]], "clean": not ordered, "remediation_required": bool(ordered),
        "matched_content_in_report": False, "raw_paths_in_report": False, "raw_email_addresses_in_report": False,
    }

def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--scope", choices=("head", "all"), default="head"); p.add_argument("--json-output", type=Path); p.add_argument("--require-clean", action="store_true")
    args = p.parse_args()
    try:
        rep = scan_history(ROOT, scope=args.scope); enc = json.dumps(rep, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
        if args.json_output is not None: args.json_output.parent.mkdir(parents=True, exist_ok=True); args.json_output.write_text(enc, encoding="utf-8")
    except (HistoryScanError, OSError, UnicodeError, ValueError) as exc:
        print(f"FULL HISTORY PRIVACY SCAN ERROR: error_hash={hashlib.sha256(str(exc).encode('utf-8')).hexdigest()[:20]}"); return 2
    print(json.dumps({k: v for k, v in rep.items() if k != "findings"}, ensure_ascii=False, sort_keys=True))
    for item in rep["findings"]: print(json.dumps(item, ensure_ascii=False, sort_keys=True))
    if args.require_clean and not rep["clean"]: print("FULL HISTORY PRIVACY SCAN: REMEDIATION REQUIRED"); return 1
    print("FULL HISTORY PRIVACY SCAN COMPLETED: " + ("clean" if rep["clean"] else "content-free findings recorded; remediation pending")); return 0

if __name__ == "__main__": raise SystemExit(main())
