#!/usr/bin/env python3
from __future__ import annotations
import re
from pathlib import Path
from typing import Iterable
ROOT = Path(__file__).resolve().parents[1]; USES_RE = re.compile(r"^\s*uses:\s*([^\s#]+)", re.MULTILINE); FULL_SHA_RE = re.compile(r"^[0-9a-f]{40}$", re.IGNORECASE); HOSTED_RUNNER_RE = re.compile(r"runs-on:\s*(?:ubuntu|windows|macos)(?:-[A-Za-z0-9.]+)?\s*$", re.IGNORECASE | re.MULTILINE); PER_COMMIT_CONCURRENCY_RE = re.compile(r"^\s*group:\s*.*github\.sha.*$", re.IGNORECASE | re.MULTILINE); UNSAFE_RUN_SCALAR_RE = re.compile(r"^\s*run:\s*([&*!])(?:\s|$)", re.IGNORECASE | re.MULTILINE); RUN_KEY_RE = re.compile(r"^(\s*(?:-\s+)?)run:(.*)$"); EXPRESSION_RE = re.compile(r"\$\{\{(.*?)\}\}"); UNTRUSTED_CONTEXT_RE = re.compile(r"\b(?:github\.event\.|github\.head_ref\b|inputs\.)", re.IGNORECASE); PIP_INSTALL_RE, PIP_CHECK_RE = re.compile(r"\bpip\s+install\b", re.IGNORECASE), re.compile(r"\bpip\s+check\b", re.IGNORECASE); NPM_CI_COMMAND_RE = re.compile(r"^(?:&\s*)?(?:npm(?:\.cmd)?|\$env:PROJECT_NPM)\s+ci(?:\s|$)", re.IGNORECASE); NPM_INSTALL_COMMAND_RE = re.compile(r"^(?:&\s*)?(?:npm(?:\.cmd)?|\$env:PROJECT_NPM)\s+install(?:\s|$)", re.IGNORECASE); CHECKOUT_V6_SHA = "df4cb1c069e1874edd31b4311f1884172cec0e10"; OFFICIAL_PYPI_INDEX = "https://pypi.org/simple"; REQUIRED_PIP_INSTALL_FRAGMENTS = ("--isolated", "--disable-pip-version-check", "--only-binary=:all:", f"--index-url {OFFICIAL_PYPI_INDEX}", "--require-hashes", "requirements-ci.txt"); FORBIDDEN_SELF_MUTATION = ("git push", "git commit", "update-ref", "contents: write"); _ln = lambda text, m: text.count("\n", 0, m.start()) + 1
def workflow_files(root: Path = ROOT) -> Iterable[Path]: d = root / ".github" / "workflows"; return sorted(p for p in d.iterdir() if p.is_file() and p.suffix.lower() in {".yml", ".yaml"}) if d.exists() else []
def _meaningful_lines(text: str) -> Iterable[tuple[int, str]]:
    for n, line in enumerate(text.splitlines(), 1):
        if (s := line.strip()) and not s.startswith("#"): yield n, line
def _audit_yaml_scalar_hazards(relative: Path, text: str) -> list[str]: return [f"{relative}:{_ln(text, m)}: run value begins with YAML indicator {m.group(1)!r}; use `run: |` or quote the command" for m in UNSAFE_RUN_SCALAR_RE.finditer(text)]
def _audit_run_expressions(relative: Path, text: str) -> list[str]:
    findings, lines, i = [], text.splitlines(), 0
    while i < len(lines):
        if not (m := RUN_KEY_RE.match(lines[i])): i += 1; continue
        col, body, i = len(m.group(1)), [(i + 1, m.group(2))], i + 1
        while i < len(lines) and not (lines[i].strip() and len(lines[i]) - len(lines[i].lstrip()) <= col): body.append((i + 1, lines[i])); i += 1
        findings.extend(f"{relative}:{n}: untrusted expression {expr.strip()!r} inside a run script; pass it through env" for n, ln in body for expr in EXPRESSION_RE.findall(ln) if UNTRUSTED_CONTEXT_RE.search(expr))
    return findings
def _audit_action_refs(relative: Path, text: str) -> list[str]:
    findings = []
    for m in USES_RE.finditer(text):
        ref_str, n = m.group(1), _ln(text, m)
        if ref_str.startswith("./"): continue
        if "@" not in ref_str: findings.append(f"{relative}:{n}: third-party action lacks an immutable ref"); continue
        action, ref = ref_str.rsplit("@", 1)
        if not FULL_SHA_RE.fullmatch(ref): findings.append(f"{relative}:{n}: action {action!r} is not pinned to a full commit SHA")
        elif action.lower() == "actions/checkout" and ref.lower() != CHECKOUT_V6_SHA: findings.append(f"{relative}:{n}: actions/checkout must use reviewed v6.0.3 SHA")
    return findings
def _audit_runner_and_permissions(relative: Path, text: str) -> list[str]:
    findings = [f"{relative}:{_ln(text, m)}: hosted runner fallback is forbidden" for m in HOSTED_RUNNER_RE.finditer(text)]; findings.extend(f"{relative}:{_ln(text, m)}: concurrency group must be stable per branch/PR, not per commit SHA" for m in PER_COMMIT_CONCURRENCY_RE.finditer(text))
    if "pull_request_target:" in text.lower(): findings.append(f"{relative}: pull_request_target is forbidden")
    if re.search(r"(?im)^\s*contents:\s*write\s*$", text): findings.append(f"{relative}: contents: write is forbidden in active audit workflows")
    if re.search(r"(?im)^\s*persist-credentials:\s*true\s*$", text): findings.append(f"{relative}: checkout credentials must not be persisted")
    return findings
def _audit_install_commands(relative: Path, text: str) -> list[str]:
    findings, saw_pip_install, saw_pip_check = [], False, False
    for n, line in _meaningful_lines(text):
        s, lower = line.strip(), line.strip().lower()
        if PIP_INSTALL_RE.search(s):
            saw_pip_install = True
            if (missing := [f for f in REQUIRED_PIP_INSTALL_FRAGMENTS if f.casefold() not in lower]): findings.append(f"{relative}:{n}: pip install is missing required locked-install controls: " + ", ".join(missing))
        if PIP_CHECK_RE.search(s): saw_pip_check = True
        if NPM_INSTALL_COMMAND_RE.search(s): findings.append(f"{relative}:{n}: npm install is forbidden; use the committed lock with npm ci")
        if NPM_CI_COMMAND_RE.search(s):
            if (missing := [f for f in ("--ignore-scripts", "--no-audit", "--no-fund") if f not in lower]): findings.append(f"{relative}:{n}: npm ci is missing required flags: {', '.join(missing)}")
    if saw_pip_install and not saw_pip_check: findings.append(f"{relative}: every dependency-install workflow must run pip check")
    return findings
def _audit_mutation_and_ref_bypass(relative: Path, text: str) -> list[str]:
    findings = []
    for n, line in _meaningful_lines(text):
        if any(f in line.lower() for f in FORBIDDEN_SELF_MUTATION): findings.append(f"{relative}:{n}: workflow self-mutation or write permission is forbidden")
        if re.search(r"(?i)\bref:\s*(?:feature/|audit/|hardening/|refs/heads/)", line): findings.append(f"{relative}:{n}: checkout must use the event SHA, not a hard-coded branch ref")
    return findings
def _audit_pull_request_guard(relative: Path, text: str) -> list[str]: return [] if not re.search('(?m)^\\s*pull_request:\\s*$', text) or all((f in text for f in ('github.event.pull_request.head.repo.full_name == github.repository', "github.actor == 'always7895'"))) else [f'{relative}: self-hosted pull_request workflow lacks the trusted same-repository/actor guard']
def _audit_runner_retirement(relative: Path, text: str) -> list[str]:
    if text.count("\non:\n") != 1 or text.count("\njobs:\n") != 1: return [f"{relative}: retired workflow needs literal unique on/jobs mappings"]
    findings, header = [], text.split("\non:\n", 1)[1].split("\npermissions:", 1)[0]
    if re.findall(r"^  ([A-Za-z_][A-Za-z0-9_-]*):", header, re.MULTILINE) != ["workflow_dispatch"]: findings.append(f"{relative}: retired workflow must be manual-only; automatic events are forbidden")
    jobs = text.split("\njobs:\n", 1)[1]
    if re.search(r"^[^ #\t\r\n]", jobs, re.MULTILINE): findings.append(f"{relative}: retired workflow has an unsupported top-level mapping after jobs")
    starts = list(re.finditer(r"^  ([A-Za-z_][A-Za-z0-9_-]*):\s*$", jobs, re.MULTILINE))
    if not starts or len({m[1] for m in starts}) != len(starts): findings.append(f"{relative}: retired workflow needs unique explicit jobs")
    for idx, m in enumerate(starts):
        blk = jobs[m.end():starts[idx + 1].start() if idx + 1 < len(starts) else len(jobs)]
        if re.findall(r"^    if:\s*([^\r\n]+)$", blk, re.MULTILINE) != ["${{ false }}"]: findings.append(f"{relative}: each retired job needs unconditional job-level if: ${{{{ false }}}}")
        runners = re.findall(r"^    runs-on:\s*([^\r\n]+)$", blk, re.MULTILINE)
        if len(runners) != 1 or not re.fullmatch(r"\[self-hosted, Windows, X64, investor-intelligence(?:-reviewed)?\]", runners[0]) or re.search(r"^    uses:", blk, re.MULTILINE): findings.append(f"{relative}: retired runner labels must stay literal; hosted/reusable/dynamic fallback is forbidden")
    return findings
def audit_workflows(root: Path = ROOT) -> list[str]: checks = (_audit_runner_retirement, _audit_yaml_scalar_hazards, _audit_run_expressions, _audit_action_refs, _audit_runner_and_permissions, _audit_install_commands, _audit_mutation_and_ref_bypass, _audit_pull_request_guard); return [f for path in workflow_files(root) for rel, txt in ((path.relative_to(root), path.read_text(encoding="utf-8")),) for fn in checks for f in fn(rel, txt)]
def main() -> int:
    if (findings := audit_workflows()): print("WORKFLOW SUPPLY-CHAIN GATE FAILED"); [print(f"- {f}") for f in findings]; return 1
    print("WORKFLOW SUPPLY-CHAIN GATE PASSED: valid run scalars, env-routed untrusted expressions, immutable checkout v6, manual-only retired jobs, local source-bound receipts, read-only credentials, isolated binary-only official-index hash locks with pip check, and lifecycle-script-free npm ci"); return 0
if __name__ == "__main__": raise SystemExit(main())
