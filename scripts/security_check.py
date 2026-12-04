#!/usr/bin/env python3
from __future__ import annotations
import re, subprocess
from pathlib import Path
from typing import Iterable
ROOT, MAX_FILE_SIZE = Path(__file__).resolve().parents[1], 2 * 1024 * 1024; SKIP_PARTS = {".git", ".venv", "venv", "_work", "_diag", "data", "reports"}; SENSITIVE_NAME = "(?:to" + "ken|se" + "cret|pass" + "word|api[_-]?key|client[_-]?secret|access[_-]?token|channel[_-]?secret|channel[_-]?access[_-]?token|app[_-]?password)"; _WIN_SEP = r"(?:\\{1,}|/)"; WINDOWS_PROFILE_PATH_PATTERN = re.compile(rf"(?i)C:{_WIN_SEP}Users{_WIN_SEP}(?!Public(?:{_WIN_SEP}|$)|Default(?: User)?(?:{_WIN_SEP}|$)|All Users(?:{_WIN_SEP}|$)|\*(?:{_WIN_SEP}|$)|<[^>]+>{_WIN_SEP}|%USERNAME%{_WIN_SEP})[^\\/\s\"']+{_WIN_SEP}"); PATTERNS: list[tuple[str, re.Pattern[str], bool]] = [    ("private key", re.compile("-----BEGIN " + r"(?:RSA |EC |OPENSSH )?PRIVATE KEY-----"), False),    ("GitHub token", re.compile(r"\bgh" + r"[pousr]_[A-Za-z0-9_]{30,}\b"), False),    ("AWS access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b"), False),    ("bearer credential", re.compile(r"Bearer\s+[A-Za-z0-9+/_.=-]{32,}", re.IGNORECASE), False),    ("assigned sensitive value", re.compile(rf"(?i)\b{SENSITIVE_NAME}\b[ \t]*[\"']?[ \t]*(?:(?<![=!<>])=(?!=)[ \t]*[\"']?([^\"'\r\n]{{12,}})[\"']?|:[ \t]*[\"']([^\"'\r\n]{{12,}})[\"'])"), True),    ("raw LINE user identifier", re.compile(r"\bU[0-9a-fA-F]{32}\b"), False),    ("user-specific Windows profile path", WINDOWS_PROFILE_PATH_PATTERN, False),]; WORKERS_DEV_ACCOUNT_PATTERN = re.compile(r"(?i)\b[a-z0-9-]+\.(?!(?:synthetic|example|test|invalid|placeholder)\.workers\.dev\b)[a-z0-9-]+\.workers\.dev\b")
CURRENT_TREE_PATTERNS: list[tuple[str, re.Pattern[str], bool]] = [("workers.dev account subdomain", WORKERS_DEV_ACCOUNT_PATTERN, False)]; ALLOWED_VALUE_PATTERNS = [    re.compile(r"^(?:YOUR_|REPLACE_|EXAMPLE_|TEST_|SYNTHETIC_|FAKE_|DUMMY_|CHANGEME)", re.IGNORECASE),    re.compile(r"^\$\{[A-Z][A-Z0-9_]+\}$"), re.compile(r"^(?:os\.)?getenv\($", re.IGNORECASE), re.compile(r"^os\.environ\.get\($", re.IGNORECASE),    re.compile(r"^required_secret\($", re.IGNORECASE), re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\.get\($"), re.compile(r"^env\.", re.IGNORECASE),    re.compile(r"^\[string\]\(Get-PropertyValue\b", re.IGNORECASE), re.compile(r"^String\(body\.token\b"), re.compile(r"^crypto\.randomUUID\(\)"),    re.compile(r"^Random-Secret\b", re.IGNORECASE), re.compile(r"^str\(os\.getenv\(", re.IGNORECASE), re.compile(r"^<redacted>", re.IGNORECASE),]; FORBIDDEN_TRACKED_PATHS = {Path("config/delivery.json"), Path("config/portfolio.local.json"), Path("config/users.local.json"), Path("config/tenants.local.json"), Path("config/line_user_id.txt"), Path("line_user_id.txt")}
def tracked_files() -> list[Path]:
    try:
        out = subprocess.check_output(["git", "-C", str(ROOT), "ls-files", "-z"], stderr=subprocess.DEVNULL); return [ROOT / e.decode("utf-8") for e in out.split(b"\0") if e]
    except (OSError, subprocess.CalledProcessError, UnicodeDecodeError):
        return [p for p in ROOT.rglob("*") if p.is_file() and not any(part in SKIP_PARTS for part in p.parts)]
def is_probably_text(path: Path) -> bool:
    try: return path.stat().st_size <= MAX_FILE_SIZE and b"\0" not in path.read_bytes()[:4096]
    except OSError: return False
def value_is_allowed(match: re.Match[str]) -> bool:
    if match.lastindex is None: return False
    caps = [v for v in match.groups() if v is not None]
    if not caps: return False
    val = caps[-1].strip(); return not val or any(p.match(val) for p in ALLOWED_VALUE_PATTERNS)
def scan_text(relative: Path, text: str) -> list[str]:
    findings: list[str] = []
    for label, pat, has_val in [*PATTERNS, *CURRENT_TREE_PATTERNS]:
        for m in pat.finditer(text):
            if has_val and value_is_allowed(m): continue
            findings.append(f"{relative}:{text.count('\n', 0, m.start()) + 1}: possible {label}")
    return findings
def scan_repository(files: Iterable[Path] | None = None) -> list[str]:
    findings: list[str] = []
    for path in files if files is not None else tracked_files():
        try: rel = path.relative_to(ROOT)
        except ValueError: continue
        if rel in FORBIDDEN_TRACKED_PATHS: findings.append(f"{rel}: forbidden tenant/private file is tracked"); continue
        if any(part in SKIP_PARTS for part in rel.parts) or not is_probably_text(path): continue
        try: text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError): continue
        findings.extend(scan_text(rel, text))
    return findings
def main() -> int:
    if (findings := scan_repository()): print("SECURITY CHECK FAILED"); [print(f"- {f}") for f in findings]; print("Remove current-tree private data and rotate any exposed credential."); return 1
    print("SECURITY CHECK PASSED: no likely current-tree credentials or direct user identifiers detected"); return 0
if __name__ == "__main__": raise SystemExit(main())
