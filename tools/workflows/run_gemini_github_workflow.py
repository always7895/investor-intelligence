#!/usr/bin/env python3
"""Sync branch to GitHub (privacy check + --force-with-lease) and run multi-model Gemini Web workflow via ego-browser."""
from __future__ import annotations
import argparse, json, os, re, shutil, subprocess, sys
from pathlib import Path
ROOT, SYNC_MJS = Path(__file__).resolve().parents[2], (Path(__file__).resolve().parent / "gemini_web_github_sync.mjs").resolve()
DEFAULT_REMOTE, DEFAULT_BASE, DEFAULT_HIGHEST_THINKING = "https://github.com/always7895/investor-intelligence.git", "548532560a7b18d3b28822b7ce8435af5f76fe2d", r"高(?:\s|[（(])*詳盡|最高|Max|Deep\s*Think|High\s*\(?detailed\)?|\bHigh\b|^高$"
PRIVACY_RULES = (("workers_dev", re.compile(r"https?://(?!synthetic\.workers\.dev)[A-Za-z0-9.-]+\.workers\.dev", re.I)), ("github_token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9_]{30,}|github_pat_[A-Za-z0-9_]{22,})\b")), ("private_key", re.compile("-----BEGIN " + r"(?:RSA |EC |OPENSSH |ENCRYPTED )?PRIVATE KEY-----")), ("workspace_path", re.compile(r"_workspace[\\/]work[\\/]scratch", re.I)), ("personal_user_path", re.compile(r"(?i)(?:[A-Za-z]:[\\/]{1,2}Us" + r"ers[\\/]{1,2}(?!Public\b|<[^>]+>|%USERNAME%|\*[\\/])[^\\/\s\"'|)]+[\\/]{1,2}|(?<![A-Za-z0-9_:])(?:/Us" + r"ers/|/ho" + r"me/)(?!shared/|public/|Public\b|<[^>]+>|%USERNAME%|\*/)[^/\s\"'`|)]+/)")))
def scan_lines(lines: list[str], extra_forbidden: list[str] | None = None, *, label: str = "diff") -> dict[str, int]:
    hits = {name: sum(bool(rx.search(ln)) for ln in lines) for name, rx in PRIVACY_RULES}
    if extra_forbidden and (fl := sum(bool(lit and lit in ln) for ln in lines for lit in extra_forbidden)): hits["forbidden_literal"] = fl
    if bad := {k: v for k, v in hits.items() if v > 0}: raise RuntimeError(f"PRIVACY_SCAN_BLOCKED:{label}:{json.dumps(bad)}")
    return {"scanned_lines": len(lines), **hits}
scan_diff = lambda base_sha, branch, extra_forbidden=None: scan_lines([ln[1:] for ln in subprocess.check_output(["git", "-C", str(ROOT), "diff", "-U0", f"{base_sha}..{branch}"], text=True, encoding="utf-8", errors="replace").splitlines() if ln.startswith("+") and not ln.startswith("+++")], extra_forbidden, label=f"git_diff:{branch}")
scan_workflow_payload = lambda cfg, extra_forbidden=None: {**{f"file:{Path(p).name}": scan_lines(Path(p).read_text(encoding="utf-8", errors="replace").splitlines(), extra_forbidden, label=f"attachment:{Path(p).name}") for p in [*cfg.get("fallbackFiles", []), *cfg.get("extraFiles", [])]}, "prompts": scan_lines([ln for lane in cfg.get("lanes", []) for ln in str(lane.get("prompt") or "").splitlines()], extra_forbidden, label="prompts")}
def push_with_lease(remote_url: str, local_branch: str, remote_branch: str, expected_remote_sha: str | None = None) -> str:
    if (oid := expected_remote_sha) is None:
        trk = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--verify", f"refs/remotes/origin/{remote_branch}"], capture_output=True, text=True, encoding="utf-8")
        if trk.returncode != 0 or not (oid := trk.stdout.strip()): raise RuntimeError(f"MISSING_EXPECTED_REMOTE_SHA:pass --expected-remote-sha for refs/heads/{remote_branch}")
    subprocess.run(["git", "-C", str(ROOT), "push", f"--force-with-lease=refs/heads/{remote_branch}:{oid}", remote_url, f"{local_branch}:refs/heads/{remote_branch}"], check=True); return subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", local_branch], text=True).strip()
def normalize_workflow_config(cfg: dict) -> dict:
    """Default every chat & task lane to the highest Gemini reasoning level unless opted out."""
    default_thinking = cfg.get("defaultThinkingMatch") or DEFAULT_HIGHEST_THINKING
    return {**cfg, "defaultThinkingMatch": default_thinking, "lanes": [{**lane, **({"thinkingMatch": default_thinking} if lane.get("thinkingMatch") in (None, "") else {})} for lane in cfg.get("lanes", [])]}
def run_ego(cfg: dict, out_dir: Path) -> dict:
    cfg = normalize_workflow_config(cfg); out_dir.mkdir(parents=True, exist_ok=True); tag = cfg.get("roundTag", "run"); cfg_path, entry_path = (out_dir / f"_wf_{tag}_cfg.json").resolve(), (out_dir / f"_wf_{tag}_entry.mjs").resolve()
    cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8"); entry_path.write_text(f'globalThis.__GEMINI_WF_CONFIG_PATH = {json.dumps(cfg_path.as_posix())};\nawait import({json.dumps(SYNC_MJS.as_uri())});\n', encoding="utf-8")
    proc = subprocess.run([shutil.which("ego-browser") or shutil.which("ego-browser.cmd") or "ego-browser", "nodejs", "-e", f"await import({json.dumps(entry_path.as_uri())})"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=int(cfg.get("timeoutMs", 360000)) // 1000 + 90); print(proc.stdout)
    if proc.stderr.strip(): print(proc.stderr, file=sys.stderr)
    summary = next((json.loads(ln.strip().split("=", 1)[1]) for ln in (proc.stdout + "\n" + proc.stderr).splitlines() if ln.strip().startswith("WORKFLOW_SUMMARY=")), None)
    if proc.returncode != 0: raise RuntimeError(f"EGO_WORKFLOW_FAILED:{proc.returncode}")
    if not cfg.get("listModelsOnly") and (not summary or not all(lane.get("done") for lane in summary.get("lanes", []))): raise RuntimeError(f"GEMINI_WORKFLOW_INCOMPLETE:{json.dumps(summary)}")
    return summary or {"raw_stdout_lines": len(proc.stdout.splitlines())}
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="GitHub-synced multi-model Gemini Web workflow"); ap.add_argument("--config", type=Path, required=True); ap.add_argument("--push-branch", default=""); ap.add_argument("--remote-branch", default="review/v4.0-ultra"); ap.add_argument("--expected-remote-sha", default=None); ap.add_argument("--remote-url", default=DEFAULT_REMOTE); ap.add_argument("--base-sha", default=DEFAULT_BASE); a = ap.parse_args(argv); cfg = json.loads(a.config.read_text(encoding="utf-8")); extra = [os.environ[k] for k in ("CLOUDFLARE_ACCOUNT_ID",) if os.environ.get(k)]; res: dict = {"scan_payload": scan_workflow_payload(cfg, extra), "scan": scan_diff(a.base_sha, a.push_branch or "HEAD", extra)}
    if a.push_branch: res["pushed_sha"] = push_with_lease(a.remote_url, a.push_branch, a.remote_branch, a.expected_remote_sha)
    res["workflow"] = run_ego(cfg, Path(cfg["outDir"])); print(json.dumps(res, ensure_ascii=False, indent=2)); return 0
if __name__ == "__main__": raise SystemExit(main())
