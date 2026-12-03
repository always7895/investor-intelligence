#!/usr/bin/env python3
"""v3.4.2 go-live L3 harness (Worker layer, fully offline). Run:
  python -I -B tests/golive/run_l3.py --sandbox <root>/l3-XXXXXX [--sandbox-root <root>]  (root default D:/AI/temp/iih or $L3_SANDBOX_ROOT)

Copies the cloud tree into the (new, empty) sandbox, adds the v3.3.0 source as the OLD Worker, runs the vitest
L3 cases, `wrangler deploy --dry-run` with no credentials, and the worker_config_diff.py self test.
Writes only inside the sandbox. Exit 0 only if everything passes.
"""
from __future__ import annotations
import argparse, hashlib, io, json, os, re, shutil, subprocess, sys, tarfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
WORK = REPO.parent.parent                                 # .../_workspace/work
DEFAULT_OLD_REPO = WORK / "scratch-C1-SOURCE" / "repo"
DEFAULT_PKG = WORK / "scratch-C3-HARNESS" / "pkg-c3" / "cloud" / "node_modules"
SANDBOX_ROOT = Path(os.environ.get("L3_SANDBOX_ROOT", "D:/AI/temp/iih")).resolve()   # --sandbox-root or this variable moves it
OLD_TAG = "v3.3.0"
PUBLIC_CACHE_ID = "96142af40b5d4213862d5483fe3a66da"
DEVNULL = subprocess.DEVNULL


def log(msg: str) -> None:
    print(msg, flush=True)


def run(cmd, cwd, env=None, timeout=900, out: Path | None = None):
    p = subprocess.run(cmd, cwd=str(cwd), env=env, stdin=DEVNULL, capture_output=True, timeout=timeout)
    text = (p.stdout + b"\n" + p.stderr).decode("utf-8", "replace")
    if out is not None:
        out.write_text(text, encoding="utf-8")
    return p.returncode, text


def sha_tree(root: Path) -> str:
    h = hashlib.sha256()
    for f in sorted(p for p in root.rglob("*") if p.is_file() and p.suffix == ".js"):  # README.md carries a timestamp; maps embed paths
        h.update(f.relative_to(root).as_posix().encode())
        h.update(f.read_bytes())
    return h.hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sandbox", required=True)
    ap.add_argument("--sandbox-root", default=None)
    ap.add_argument("--old-repo", default=str(DEFAULT_OLD_REPO))
    ap.add_argument("--node-modules", default=str(DEFAULT_PKG))
    args = ap.parse_args()
    global SANDBOX_ROOT
    if args.sandbox_root:
        SANDBOX_ROOT = Path(args.sandbox_root).resolve()
    sb = Path(args.sandbox).resolve()
    if SANDBOX_ROOT not in sb.parents:
        log("ERROR sandbox must be under " + str(SANDBOX_ROOT))
        return 2
    if sb.exists() and any(sb.iterdir()):
        log("ERROR sandbox must be new/empty")
        return 2
    sb.mkdir(parents=True, exist_ok=True)
    summary = {"l3_tests": 0, "l3_pass": 0, "dry_run": "FAIL", "render_dry_run": "FAIL", "diff_tool": "FAIL"}
    cloud = sb / "cloud"

    # (i) copy sources
    log("[i] copy cloud, config, fixtures, node_modules, old v3.3.0 source")
    shutil.copytree(REPO / "cloud", cloud, ignore=shutil.ignore_patterns("node_modules", ".oldsrc"))
    shutil.copytree(REPO / "config", sb / "config")
    shutil.copytree(REPO / "tests" / "golive" / "fixtures", sb / "tests" / "golive" / "fixtures")
    rc, _ = run(["robocopy", args.node_modules, str(cloud / "node_modules"), "/E", "/MT:16", "/NFL", "/NDL", "/NJH", "/NJS", "/NP"], sb)
    if rc >= 8:
        log("ERROR robocopy node_modules rc=%d" % rc)
        print(json.dumps(summary))
        return 1
    old_repo = Path(args.old_repo)
    rc, tags = run(["git", "-C", str(old_repo), "tag", "--list", OLD_TAG], sb)
    if OLD_TAG not in tags.split():
        log("ERROR tag %s missing in %s" % (OLD_TAG, old_repo))
        print(json.dumps(summary))
        return 1
    arc = subprocess.run(["git", "-C", str(old_repo), "archive", OLD_TAG, "cloud/src", "config"], stdin=DEVNULL, capture_output=True)
    if arc.returncode != 0:
        log("ERROR git archive failed")
        print(json.dumps(summary))
        return 1
    old = cloud / ".oldsrc"
    old.mkdir()
    with tarfile.open(fileobj=io.BytesIO(arc.stdout)) as tf:
        tf.extractall(old, filter="data")
    # old Worker entry = `main` of the v3.3.0 production template
    tmpl = subprocess.run(["git", "-C", str(old_repo), "show", OLD_TAG + ":cloud/wrangler.v213.production.template.toml"], stdin=DEVNULL, capture_output=True).stdout.decode()
    m = re.search(r'^main\s*=\s*"([^"]+)"', tmpl, re.M)
    log("    old Worker main: %s (exists=%s)" % (m.group(1) if m else "?", bool(m and (old / "cloud" / m.group(1)).exists())))

    # (ii) private worker config
    text = (REPO / "tests" / "golive" / "fixtures" / "worker.template.toml").read_text(encoding="utf-8")
    text = text.replace("__V342_PUBLIC_CACHE_ID__", PUBLIC_CACHE_ID)
    for name in ("TENANT_PRIVATE_CACHE", "EPHEMERAL_SECURITY_CACHE"):
        text = text.replace("__V342_%s_ID__" % name, hashlib.sha256(("l3-dummy-" + name).encode()).hexdigest()[:32])
    if "__V342_" in text:
        log("ERROR unreplaced placeholder")
        print(json.dumps(summary))
        return 1
    cfg = cloud / "wrangler.l3.private.toml"
    cfg.write_text(text, encoding="utf-8")

    # (iii) vitest
    log("[iii] vitest test/golive")
    node = shutil.which("node") or "node"
    vj = sb / "vitest-result.json"
    try:
        rc, out = run([node, "node_modules/vitest/vitest.mjs", "run", "test/golive", "--reporter=json", "--outputFile=" + str(vj)], cloud, timeout=900, out=sb / "vitest.log")
    except subprocess.TimeoutExpired:
        rc, out = 124, "timeout"
    if vj.exists():
        d = json.loads(vj.read_text(encoding="utf-8"))
        summary["l3_tests"], summary["l3_pass"] = d.get("numTotalTests", 0), d.get("numPassedTests", 0)
        for f in d.get("testResults", []):
            for t in f.get("assertionResults", []):
                log("    %s %s" % ("PASS" if t["status"] == "passed" else "FAIL", t["fullName"][:120]))
    else:
        log("    no vitest json; rc=%d\n%s" % (rc, out[-1500:]))

    # (iv) wrangler dry run, no credentials, state redirected into the sandbox
    log("[iv] wrangler deploy --dry-run (x2)")
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("CLOUDFLARE_", "CF_"))}
    home = sb / "home"
    for sub in ("", "AppData/Roaming", "AppData/Local", "xdg", "wlogs"):
        (home / sub).mkdir(parents=True, exist_ok=True)
    env.update(WRANGLER_SEND_METRICS="false", HOME=str(home), USERPROFILE=str(home), APPDATA=str(home / "AppData/Roaming"),
               LOCALAPPDATA=str(home / "AppData/Local"), XDG_CONFIG_HOME=str(home / "xdg"), WRANGLER_LOG_PATH=str(home / "wlogs"),
               WRANGLER_LOG="log", CI="true", NO_COLOR="1")
    hashes, dry_ok, outs = [], True, []
    for i in (1, 2):
        od = sb / ("wrangler-out-%d" % i)
        od.mkdir()
        try:
            rc, o = run([node, "node_modules/wrangler/bin/wrangler.js", "deploy", "--dry-run", "--outdir", str(od), "-c", str(cfg)], cloud, env=env, timeout=600, out=sb / ("wrangler-%d.log" % i))
        except subprocess.TimeoutExpired:
            rc, o = 124, "timeout"
        outs.append(o)
        files = [p for p in od.rglob("*") if p.is_file()]
        hashes.append(sha_tree(od) if files else None)
        log("    run %d rc=%d files=%d" % (i, rc, len(files)))
        if rc != 0:
            dry_ok = False
            log("    " + o[-800:].replace("\n", "\n    "))
    need = ["PUBLIC_CACHE", "TENANT_PRIVATE_CACHE", "EPHEMERAL_SECURITY_CACHE", "V213_BROADCAST_DEDUPE", "V213_FRIEND_QA_GATE", "V342_SEC_ONLY_MODE"]
    missing = [n for n in need if n not in outs[0]]
    if missing:
        dry_ok = False
        log("    bindings missing from dry-run output: " + ",".join(missing))
    if hashes[0] is None or hashes[0] != hashes[1]:
        dry_ok = False
        log("    bundle hash not stable or no bundle emitted: %s %s" % (hashes[0], hashes[1]))
    else:
        log("    bundle hash stable: " + hashes[0][:16])
    summary["dry_run"] = "PASS" if dry_ok else "FAIL"

    # (iv-b) the RENDERED config (dummy live + package template), installed copy inside cloud/: same bundle as the template dry run;
    # the same file outside cloud/ must NOT work (wrangler resolves `main` next to the config file)
    log("[iv-b] render_worker_config + dry-run from the installed-copy path")
    render = REPO / "tools" / "golive" / "render_worker_config.py"
    rdir = sb / "rendered"
    rdir.mkdir()
    rc_r, o_r = run([sys.executable, "-I", "-B", str(render), "--template", str(cloud / "wrangler.v342.production.template.toml"),
                     "--live", str(REPO / "tests/golive/fixtures/live-dummy.toml"), "--out", str(rdir / "rendered.toml")], sb)
    summary["render_dry_run"] = "FAIL"
    if rc_r == 0:
        installed = cloud / "wrangler.v342.production.toml"
        shutil.copyfile(rdir / "rendered.toml", installed)
        od = sb / "wrangler-out-r"
        od.mkdir()
        rc1_, o1_ = run([node, "node_modules/wrangler/bin/wrangler.js", "deploy", "--dry-run", "--outdir", str(od), "-c", "wrangler.v342.production.toml"], cloud, env=env, timeout=600, out=sb / "wrangler-r.log")
        js = lambda d: sorted(hashlib.sha256(p.read_bytes()).hexdigest() for p in d.rglob("*.js"))
        same_js = bool(js(od)) and js(od) == js(sb / "wrangler-out-1")
        od2 = sb / "wrangler-out-outside"
        od2.mkdir()
        rc2_, o2_ = run([node, "node_modules/wrangler/bin/wrangler.js", "deploy", "--dry-run", "--outdir", str(od2), "-c", str(rdir / "rendered.toml")], cloud, env=env, timeout=600, out=sb / "wrangler-outside.log")
        log("    installed-copy rc=%d same_js_bundle=%s; outside-cloud rc=%d" % (rc1_, same_js, rc2_))
        if rc1_ == 0 and same_js and rc2_ != 0:
            summary["render_dry_run"] = "PASS"
    else:
        log("    render failed: " + o_r[-300:])

    # (v) worker_config_diff self test
    log("[v] worker_config_diff self test")
    tool = REPO / "tools" / "golive" / "worker_config_diff.py"
    mut = sb / "mutated.toml"
    mutated = text.replace('crons = ["0 2 * * *", "0 10 * * *", "0 18 * * *", "40 * * * *"]', 'crons = ["0 2 * * *", "0 10 * * *"]')
    mutated = mutated.replace('V342_SEC_ONLY_MODE = "true"', 'V342_SEC_ONLY_MODE = "false"')
    mutated = mutated.replace(PUBLIC_CACHE_ID, "f" * 32)
    mut.write_text(mutated, encoding="utf-8")
    py = sys.executable
    rc0, o0 = run([py, "-I", "-B", str(tool), "--a", str(cfg), "--b", str(cfg)], sb)
    rc1, o1 = run([py, "-I", "-B", str(tool), "--a", str(cfg), "--b", str(mut)], sb)
    leak = bool(re.search(r"[0-9a-f]{32}", o1))
    ok = (rc0 == 0 and o0.strip() == "" and rc1 == 1 and "triggers.crons" in o1 and "0 18" not in o1 and "'true'" not in o1 and "'false'" not in o1
          and "V342_SEC_ONLY_MODE" in o1 and "kv_namespaces[PUBLIC_CACHE].id" in o1 and not leak)
    log("    same-vs-same rc=%d; mutated rc=%d; no-id-leak=%s\n    %s" % (rc0, rc1, not leak, o1.strip().replace("\n", "\n    ")))
    summary["diff_tool"] = "PASS" if ok else "FAIL"

    print(json.dumps(summary), flush=True)
    good = summary["l3_tests"] > 0 and summary["l3_tests"] == summary["l3_pass"] and summary["dry_run"] == "PASS" and summary["render_dry_run"] == "PASS" and summary["diff_tool"] == "PASS"
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
