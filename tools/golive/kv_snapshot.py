#!/usr/bin/env python3
"""Read-only snapshot and restore of the v3.4.2 publisher KV keys (go-live rollback tool).

The publisher writes `snapshot:current` (overwritten pointer) plus 15 versioned
`snapshot:<run_id>:<logical>` objects per run (scripts/sync_sealed_snapshot_kv.py).
capture  : GET-only. Reads the pointer, lists the keys of the run it names, GETs every value,
           stores bytes + expiration + metadata + sha256 in a NEW directory.
restore  : PUTs the captured keys back (objects first, pointer last, at most one PUT per key,
           never more than 16) and byte-compares every key by GET afterwards.
verify   : GET-only comparison of the live keys against a snapshot directory.
pointer  : GET-only readback of the pointer (run_id and sha256 only).
Base URL defaults to the Cloudflare API; any https URL or http loopback URL is accepted
(the harness uses a fake). Credentials: CLOUDFLARE_API_TOKEN, else the wrangler OAuth token file;
account id: CLOUDFLARE_ACCOUNT_ID or --account-id. Credentials and ids are never printed.
"""
from __future__ import annotations
import argparse, hashlib, json, os, re, shutil, subprocess, sys, time, urllib.error, urllib.parse, urllib.request, uuid
from pathlib import Path

DEFAULT_BASE = "https://api.cloudflare.com/client/v4"
DEFAULT_NS = "96142af40b5d4213862d5483fe3a66da"      # same public constant as sync_sealed_snapshot_kv.NS
POINTER = "snapshot:current"
RUN_ID = re.compile(r"^\d{8}T\d{6}Z-[0-9a-f]{12}$")
MAX_PUTS = 16
SCHEMA = "V342_KV_SNAPSHOT_V1"


class SnapshotError(RuntimeError):
    pass


def fail(code: str) -> "SnapshotError":
    return SnapshotError(code)


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def check_base(base: str) -> str:
    u = urllib.parse.urlparse(base)
    if u.scheme == "https" and u.hostname:
        return base.rstrip("/")
    if u.scheme == "http" and u.hostname in ("127.0.0.1", "localhost", "::1"):
        return base.rstrip("/")
    raise fail("KV_SNAPSHOT_BASE_URL_REFUSED")


def refresh_token(cloud_dir: Path | None, base: str) -> str:
    """Production base only: let the PACKAGED wrangler refresh an expired OAuth token (a stored token expires within hours and this
    tool reads the token file directly). wrangler 4.123.0 `whoami` (wrangler-dist/cli.js:421807) calls the API through fetchInternal (cli.js:131804); fetchAccountsPaged runs
    loginOrRefreshIfRequired (cli.js:125383 -> 122292-122330), which refreshes an expired access token and rewrites the stored state
    (non-interactive with stdin closed: no browser login). stdout/stderr are discarded: no token,
    account id or e-mail can reach this tool's output. Returns SKIPPED / REFRESH_RAN / REFRESH_FAILED."""
    if base.rstrip("/") != DEFAULT_BASE or cloud_dir is None or os.environ.get("CLOUDFLARE_API_TOKEN", "").strip():
        return "SKIPPED"
    node = shutil.which("node")
    cli = Path(cloud_dir) / "node_modules" / "wrangler" / "bin" / "wrangler.js"
    if not node or not cli.is_file():
        return "REFRESH_FAILED"
    try:
        r = subprocess.run([node, str(cli), "whoami"], cwd=str(cloud_dir), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return "REFRESH_FAILED"
    return "REFRESH_RAN" if r.returncode == 0 else "REFRESH_FAILED"


def token() -> str:
    t = os.environ.get("CLOUDFLARE_API_TOKEN", "").strip()
    if t:
        return t
    homes = []
    for env, sub in (("XDG_CONFIG_HOME", ".wrangler/config/default.toml"),
                     ("USERPROFILE", ".wrangler/config/default.toml"),
                     ("APPDATA", "xdg.config/.wrangler/config/default.toml"),
                     ("HOME", ".wrangler/config/default.toml")):
        if os.environ.get(env):
            homes.append(Path(os.environ[env]) / sub)
    for p in homes:
        try:
            m = re.search(r'^\s*(?:oauth_token|api_token)\s*=\s*"([^"]+)"', p.read_text(encoding="utf-8"), re.M)
        except OSError:
            continue
        if m:
            return m.group(1)
    raise fail("KV_SNAPSHOT_CREDENTIAL_MISSING")


class Client:
    def __init__(self, base: str, account: str, ns: str):
        self.base = check_base(base)
        if not account:
            raise fail("KV_SNAPSHOT_ACCOUNT_MISSING")
        self.token = token()
        self.root = "%s/accounts/%s/storage/kv/namespaces/%s" % (self.base, urllib.parse.quote(account, safe=""),
                                                                   urllib.parse.quote(ns, safe=""))
        self.puts = 0
        self.non_get = 0     # every request this client sent whose method is not GET (livecheck must end with 0)

    def _req(self, method: str, url: str, body: bytes | None = None, ctype: str | None = None):
        if method != "GET":
            self.non_get += 1
        req = urllib.request.Request(url, data=body, method=method)
        req.add_header("Authorization", "Bearer " + self.token)
        if ctype:
            req.add_header("Content-Type", ctype)
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()
        except (urllib.error.URLError, OSError, TimeoutError):
            raise fail("KV_SNAPSHOT_NETWORK_FAILURE") from None

    def get(self, key: str) -> bytes | None:
        s, b = self._req("GET", self.root + "/values/" + urllib.parse.quote(key, safe=""))
        if s == 200:
            return b
        if s == 404:
            return None
        raise fail("KV_SNAPSHOT_GET_HTTP_%d" % s)

    def list(self, prefix: str) -> list[dict]:
        out, cursor = [], ""
        while True:
            q = {"prefix": prefix, "limit": "1000"}
            if cursor:
                q["cursor"] = cursor
            s, b = self._req("GET", self.root + "/keys?" + urllib.parse.urlencode(q))
            if s != 200:
                raise fail("KV_SNAPSHOT_LIST_HTTP_%d" % s)
            doc = json.loads(b.decode("utf-8"))
            out += doc.get("result") or []
            cursor = (doc.get("result_info") or {}).get("cursor") or ""
            if not cursor:
                return out

    def put(self, key: str, value: bytes, expiration, metadata) -> None:
        if self.puts >= MAX_PUTS:
            raise fail("KV_SNAPSHOT_PUT_BUDGET")
        self.puts += 1
        url = self.root + "/values/" + urllib.parse.quote(key, safe="")
        if expiration:
            url += "?expiration=%d" % int(expiration)
        if metadata is None:
            s, _ = self._req("PUT", url, value, "application/octet-stream")
        else:
            bd = "----kvsnap" + uuid.uuid4().hex
            body = (("--%s\r\nContent-Disposition: form-data; name=\"value\"\r\n\r\n" % bd).encode() + value +
                    ("\r\n--%s\r\nContent-Disposition: form-data; name=\"metadata\"\r\n\r\n" % bd).encode() +
                    json.dumps(metadata).encode() + ("\r\n--%s--\r\n" % bd).encode())
            s, _ = self._req("PUT", url, body, "multipart/form-data; boundary=" + bd)
        if s != 200:
            raise fail("KV_SNAPSHOT_PUT_HTTP_%d" % s)


def pointer_run(raw: bytes) -> str:
    try:
        run = json.loads(raw.decode("utf-8")).get("run_id")
    except (ValueError, UnicodeError, AttributeError):
        raise fail("KV_SNAPSHOT_POINTER_INVALID") from None
    if not isinstance(run, str) or not RUN_ID.match(run):
        raise fail("KV_SNAPSHOT_POINTER_INVALID")
    return run


def capture(c: Client, out: Path) -> dict:
    if out.exists():
        raise fail("KV_SNAPSHOT_DIR_EXISTS")
    ptr = c.get(POINTER)
    if ptr is None:
        raise fail("KV_SNAPSHOT_POINTER_ABSENT")
    run = pointer_run(ptr)
    rows = [r for r in c.list("snapshot:%s:" % run)]
    names = {r["name"]: r for r in rows}
    out.mkdir(parents=True)
    keys = []
    for i, name in enumerate(sorted(names) + [POINTER]):
        value = ptr if name == POINTER else c.get(name)
        if value is None:
            raise fail("KV_SNAPSHOT_KEY_VANISHED")
        fn = "k%03d.bin" % i
        (out / fn).write_bytes(value)
        r = names.get(name, {})
        keys.append({"name": name, "file": fn, "bytes": len(value), "sha256": sha(value),
                     "expiration": r.get("expiration"), "metadata": r.get("metadata")})
    doc = {"schema": SCHEMA, "run_id": run, "captured_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "keys": keys}
    (out / "index.json").write_text(json.dumps(doc, indent=1, sort_keys=True), encoding="utf-8")
    return {"keys": len(keys), "run_id": run}


def livecheck(c: Client) -> dict:
    """READ-ONLY preflight of the live pointer: GET the pointer, list the keys of the run it names, GET every one of them. No PUT, no
    DELETE; prints counts only (never a key name or a value). Raises when the pointer is absent or invalid, no run key is listed or any
    listed key cannot be read."""
    ptr = c.get(POINTER)
    if ptr is None:
        raise fail("KV_SNAPSHOT_POINTER_ABSENT")
    run = pointer_run(ptr)
    names = [r["name"] for r in c.list("snapshot:%s:" % run)]
    if not names:
        raise fail("KV_SNAPSHOT_NO_RUN_KEYS")
    unreadable = sum(1 for n in names if c.get(n) is None)
    if unreadable:
        raise fail("KV_SNAPSHOT_RUN_KEY_UNREADABLE")
    if c.non_get:
        raise fail("KV_SNAPSHOT_LIVECHECK_SENT_NON_GET")
    return {"pointer": "present", "run_id": run, "run_keys": len(names), "all_readable": True, "writes": c.non_get}


def load(src: Path) -> dict:
    try:
        doc = json.loads((src / "index.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise fail("KV_SNAPSHOT_INDEX_INVALID") from None
    if doc.get("schema") != SCHEMA or not doc.get("keys"):
        raise fail("KV_SNAPSHOT_INDEX_INVALID")
    for row in doc["keys"]:
        if sha((src / row["file"]).read_bytes()) != row["sha256"]:
            raise fail("KV_SNAPSHOT_FILE_CORRUPT")
    if len(doc["keys"]) > MAX_PUTS or doc["keys"][-1]["name"] != POINTER:
        raise fail("KV_SNAPSHOT_INDEX_INVALID")
    return doc


def compare(c: Client, doc: dict, src: Path) -> list[str]:
    bad = []
    for row in doc["keys"]:
        want = (src / row["file"]).read_bytes()
        got = c.get(row["name"])
        if got != want:
            bad.append(row["name"])
    return bad


def restore(c: Client, src: Path, dry: bool) -> dict:
    doc = load(src)
    now = time.time()
    put, skipped = 0, 0
    for row in doc["keys"]:                       # pointer is last in the index
        exp = row.get("expiration")
        if exp and exp <= now + 60:
            if row["name"] == POINTER:
                raise fail("KV_SNAPSHOT_POINTER_EXPIRED")
            skipped += 1
            continue
        if not dry:
            c.put(row["name"], (src / row["file"]).read_bytes(), exp, row.get("metadata"))
        put += 1
    if dry:
        return {"would_put": put, "skipped_expired": skipped}
    live = [r for r in doc["keys"] if not (r.get("expiration") and r["expiration"] <= now + 60)]
    bad = compare(c, {"keys": live}, src)
    if bad:
        raise fail("KV_SNAPSHOT_READBACK_MISMATCH")
    return {"put": put, "skipped_expired": skipped, "readback": "BYTE_EQUAL"}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=["capture", "restore", "verify", "pointer", "livecheck"])
    ap.add_argument("--dir", type=Path, help="snapshot directory (capture: must not exist)")
    ap.add_argument("--base-url", default=os.environ.get("CLOUDFLARE_API_BASE_URL", DEFAULT_BASE))
    ap.add_argument("--account-id", default=os.environ.get("CLOUDFLARE_ACCOUNT_ID", ""))
    ap.add_argument("--namespace-id", default=DEFAULT_NS)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--wrangler-cloud", type=Path, help="<runtime>/cloud: refresh the wrangler OAuth token first (production base only)")
    a = ap.parse_args(argv)
    try:
        state = refresh_token(a.wrangler_cloud, a.base_url)
        if state == "REFRESH_FAILED":
            print("KV_SNAPSHOT_NOTE token refresh did not run cleanly; continuing with the stored token", file=sys.stderr)
        c = Client(a.base_url, a.account_id, a.namespace_id)
        if a.command == "pointer":
            raw = c.get(POINTER)
            res = {"present": raw is not None}
            if raw is not None:
                res.update(run_id=pointer_run(raw), sha256=sha(raw))
        elif a.command == "livecheck":
            res = livecheck(c)
        else:
            if a.dir is None:
                raise fail("KV_SNAPSHOT_DIR_REQUIRED")
            if a.command == "capture":
                res = capture(c, a.dir)
            elif a.command == "restore":
                res = restore(c, a.dir, a.dry_run)
            else:
                doc = load(a.dir)
                bad = compare(c, doc, a.dir)
                res = {"keys": len(doc["keys"]), "mismatched": len(bad)}
                if bad:
                    print(json.dumps(res, sort_keys=True))
                    return 1
        print(json.dumps(res, sort_keys=True))
        return 0
    except SnapshotError as e:
        print("KV_SNAPSHOT_FAILED " + str(e), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
