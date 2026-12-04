#!/usr/bin/env python3
"""Sync branch to GitHub (fail-closed privacy check + --force-with-lease) and run multi-model Gemini Web workflow via ego-browser."""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SYNC_MJS = (Path(__file__).resolve().parent / "gemini_web_github_sync.mjs").resolve()
DEFAULT_REMOTE = "https://github.com/always7895/investor-intelligence.git"
DEFAULT_BASE = "548532560a7b18d3b28822b7ce8435af5f76fe2d"
DEFAULT_HIGHEST_THINKING = r"高(?:\s|[（(])*詳盡|最高|Max|Deep\s*Think|High\s*\(?detailed\)?|\bHigh\b|^高$"

PRIVACY_RULES = (
    ("workers_dev", re.compile(r"https?://(?!synthetic\.workers\.dev)[A-Za-z0-9.-]+\.workers\.dev", re.I)),
    ("github_token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9_]{30,}|github_pat_[A-Za-z0-9_]{22,})\b")),
    ("private_key", re.compile("-----BEGIN " + r"(?:RSA |EC |OPENSSH |ENCRYPTED )?PRIVATE KEY-----")),
    ("workspace_path", re.compile(r"_workspace[\\/]work[\\/]scratch", re.I)),
    ("personal_user_path", re.compile(r"(?i)(?:[A-Za-z]:[\\/]{1,2}Us" + r"ers[\\/]{1,2}(?!Public\b|<[^>]+>|%USERNAME%|\*[\\/])[^\\/\s\"'|)]+[\\/]{1,2}|(?<![A-Za-z0-9_:])(?:/Us" + r"ers/|/ho" + r"me/)(?!shared/|public/|Public\b|<[^>]+>|%USERNAME%|\*/)[^/\s\"'`|)]+/)")),
)


def scan_lines(lines: list[str], extra_forbidden: list[str] | None = None, *, label: str = "diff") -> dict[str, int]:
    hits = {name: 0 for name, _ in PRIVACY_RULES}
    for ln in lines:
        for name, rx in PRIVACY_RULES:
            if rx.search(ln):
                hits[name] += 1
        for lit in (extra_forbidden or ()):
            if lit and lit in ln:
                hits["forbidden_literal"] = hits.get("forbidden_literal", 0) + 1
    bad = {k: v for k, v in hits.items() if v > 0}
    if bad:
        raise RuntimeError(f"PRIVACY_SCAN_BLOCKED:{label}:{json.dumps(bad)}")
    return {"scanned_lines": len(lines), **hits}


def scan_diff(base_sha: str, branch: str, extra_forbidden: list[str] | None = None) -> dict[str, int]:
    diff = subprocess.check_output(
        ["git", "-C", str(ROOT), "diff", "-U0", f"{base_sha}..{branch}"],
        text=True, encoding="utf-8", errors="replace",
    )
    added = [ln[1:] for ln in diff.splitlines() if ln.startswith("+") and not ln.startswith("+++")]
    return scan_lines(added, extra_forbidden, label=f"git_diff:{branch}")


def scan_workflow_payload(cfg: dict, extra_forbidden: list[str] | None = None) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}
    for p in [*cfg.get("fallbackFiles", []), *cfg.get("extraFiles", [])]:
        txt = Path(p).read_text(encoding="utf-8", errors="replace")
        out[f"file:{Path(p).name}"] = scan_lines(txt.splitlines(), extra_forbidden, label=f"attachment:{Path(p).name}")
    prompt_lines = [ln for lane in cfg.get("lanes", []) for ln in str(lane.get("prompt") or "").splitlines()]
    out["prompts"] = scan_lines(prompt_lines, extra_forbidden, label="prompts")
    return out


def push_with_lease(remote_url: str, local_branch: str, remote_branch: str, expected_remote_sha: str | None = None) -> str:
    oid = expected_remote_sha
    if oid is None:
        trk = subprocess.run(
            ["git", "-C", str(ROOT), "rev-parse", "--verify", f"refs/remotes/origin/{remote_branch}"],
            capture_output=True, text=True, encoding="utf-8",
        )
        if trk.returncode == 0 and trk.stdout.strip():
            oid = trk.stdout.strip()
        else:
            raise RuntimeError(f"MISSING_EXPECTED_REMOTE_SHA:pass --expected-remote-sha for refs/heads/{remote_branch}")
    lease = f"--force-with-lease=refs/heads/{remote_branch}:{oid}" if oid is not None else f"--force-with-lease=refs/heads/{remote_branch}"
    subprocess.run(
        ["git", "-C", str(ROOT), "push", lease, remote_url, f"{local_branch}:refs/heads/{remote_branch}"],
        check=True,
    )
    return subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", local_branch], text=True).strip()


def normalize_workflow_config(cfg: dict) -> dict:
    """Default every chat & task lane to the highest Gemini reasoning level unless opted out."""
    out = dict(cfg)
    default_thinking = cfg.get("defaultThinkingMatch") or DEFAULT_HIGHEST_THINKING
    out["defaultThinkingMatch"] = default_thinking
    lanes = []
    for raw_lane in cfg.get("lanes", []):
        lane = dict(raw_lane)
        tm = lane.get("thinkingMatch")
        if tm is False:
            pass
        elif tm is None or tm == "":
            lane["thinkingMatch"] = default_thinking
        lanes.append(lane)
    out["lanes"] = lanes
    return out


def run_ego(cfg: dict, out_dir: Path) -> dict:
    cfg = normalize_workflow_config(cfg)
    out_dir.mkdir(parents=True, exist_ok=True)
    cfg_path = (out_dir / f"_wf_{cfg.get('roundTag', 'run')}_cfg.json").resolve()
    entry_path = (out_dir / f"_wf_{cfg.get('roundTag', 'run')}_entry.mjs").resolve()
    cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    entry_path.write_text(
        f'globalThis.__GEMINI_WF_CONFIG_PATH = {json.dumps(cfg_path.as_posix())};\n'
        f'await import({json.dumps(SYNC_MJS.as_uri())});\n',
        encoding="utf-8",
    )
    ego_bin = shutil.which("ego-browser") or shutil.which("ego-browser.cmd") or "ego-browser"
    proc = subprocess.run(
        [ego_bin, "nodejs", "-e", f"await import({json.dumps(entry_path.as_uri())})"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=int(cfg.get("timeoutMs", 360000)) // 1000 + 90,
    )
    print(proc.stdout)
    if proc.stderr.strip():
        print(proc.stderr, file=sys.stderr)
    summary = next((json.loads(ln.strip().split("=", 1)[1]) for ln in (proc.stdout + "\n" + proc.stderr).splitlines() if ln.strip().startswith("WORKFLOW_SUMMARY=")), None)
    if proc.returncode != 0:
        raise RuntimeError(f"EGO_WORKFLOW_FAILED:{proc.returncode}")
    if not cfg.get("listModelsOnly"):
        if not summary or not all(lane.get("done") for lane in summary.get("lanes", [])):
            raise RuntimeError(f"GEMINI_WORKFLOW_INCOMPLETE:{json.dumps(summary)}")
    return summary or {"raw_stdout_lines": len(proc.stdout.splitlines())}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="GitHub-synced multi-model Gemini Web workflow")
    ap.add_argument("--config", type=Path, required=True, help="Workflow run JSON config")
    ap.add_argument("--push-branch", default="", help="Local review branch to privacy-scan and push before running Gemini Web")
    ap.add_argument("--remote-branch", default="review/v4.0-ultra")
    ap.add_argument("--expected-remote-sha", default=None, help="CAS expected remote OID for --force-with-lease (pass '' for new branch)")
    ap.add_argument("--remote-url", default=DEFAULT_REMOTE)
    ap.add_argument("--base-sha", default=DEFAULT_BASE)
    a = ap.parse_args(argv)
    cfg = json.loads(a.config.read_text(encoding="utf-8"))
    extra = [os.environ[k] for k in ("CLOUDFLARE_ACCOUNT_ID",) if os.environ.get(k)]
    res: dict = {"scan_payload": scan_workflow_payload(cfg, extra)}
    target_branch = a.push_branch or "HEAD"
    res["scan"] = scan_diff(a.base_sha, target_branch, extra)
    if a.push_branch:
        res["pushed_sha"] = push_with_lease(a.remote_url, a.push_branch, a.remote_branch, a.expected_remote_sha)
    res["workflow"] = run_ego(cfg, Path(cfg["outDir"]))
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
