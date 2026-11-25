#!/usr/bin/env python3
"""Fake Cloudflare KV REST server (stdlib only) for the v3.4.2 go-live harness.

Implements the endpoints wrangler and tools/golive/kv_snapshot.py use against
CLOUDFLARE_API_BASE_URL (value GET/PUT, key list, bulk PUT, key DELETE, token verify).
Seeded from a fixture snapshot directory (kv_snapshot.py format). Control plane under
/__ctl lets the harness inject 429/5xx/timeouts, read the request log and dump state.
Bearer token must equal --token (a dummy value); nothing here is a secret.
"""
from __future__ import annotations
import argparse, base64, hashlib, json, re, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse, parse_qs

KV = re.compile(r"^/client/v4/accounts/([^/]+)/storage/kv/namespaces/([^/]+)(/.*)?$")


class State:
    def __init__(self, token: str):
        self.token = token
        self.lock = threading.Lock()
        self.kv: dict[str, dict] = {}
        self.log: list[dict] = []
        self.rules: list[dict] = []      # {"method","key_re","status","count","skip","delay"}
        self.put_count = 0

    def seed(self, directory: Path) -> int:
        index = json.loads((directory / "index.json").read_text(encoding="utf-8"))
        for row in index["keys"]:
            body = (directory / row["file"]).read_bytes()
            self.kv[row["name"]] = {"value": body, "expiration": row.get("expiration"),
                                    "metadata": row.get("metadata")}
        return len(index["keys"])


def parse_multipart(raw: bytes, ctype: str):
    boundary = re.search(r"boundary=([^;]+)", ctype).group(1).strip('"').encode()
    value, metadata = b"", None
    for part in raw.split(b"--" + boundary):
        if b"\r\n\r\n" not in part:
            continue
        head, body = part.split(b"\r\n\r\n", 1)
        body = body[:-2] if body.endswith(b"\r\n") else body
        if b'name="value"' in head:
            value = body
        elif b'name="metadata"' in head:
            try:
                metadata = json.loads(body.decode())
            except ValueError:
                metadata = None
    return value, metadata


def make_handler(st: State):
    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "fakekv"

        def log_message(self, *a):
            pass

        def _send(self, status, body, ctype="application/json", extra=None):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status, obj, extra=None):
            self._send(status, json.dumps(obj).encode(), extra=extra)

        def _err(self, status, code, msg, extra=None):
            self._json(status, {"success": False, "errors": [{"code": code, "message": msg}],
                                "messages": [], "result": None}, extra)

        def _body(self) -> bytes:
            n = int(self.headers.get("Content-Length") or 0)
            return self.rfile.read(n) if n else b""

        def _handle(self, method: str):
            url = urlparse(self.path)
            q = parse_qs(url.query)
            raw = self._body()
            if url.path.startswith("/__ctl"):
                return self._ctl(url.path, raw)
            auth_ok = self.headers.get("Authorization") == "Bearer " + st.token
            m = KV.match(url.path)
            sub = (m.group(3) or "") if m else ""
            key = unquote(sub[len("/values/"):]) if sub.startswith("/values/") else ""
            entry = {"t": time.time(), "method": method, "kind": "kv" if m else "other",
                     "sub": "values" if key else (sub.strip("/").split("/")[0] if sub else url.path),
                     "key": key, "auth": auth_ok, "status": None, "bytes": len(raw)}
            rule = None
            with st.lock:
                st.log.append(entry)
                for r in st.rules:
                    if r["method"] in (method, "*") and re.search(r["key_re"], key or url.path):
                        if r.get("skip", 0) > 0:
                            r["skip"] -= 1
                            continue
                        if r["count"] != 0:
                            if r["count"] > 0:
                                r["count"] -= 1
                            rule = dict(r)
                            break
            if rule:
                if rule.get("delay"):
                    time.sleep(rule["delay"])
                entry["status"] = rule["status"]
                return self._err(rule["status"], 10000, "injected",
                                 {"Retry-After": "1"} if rule["status"] == 429 else None)
            if url.path.endswith("/user/tokens/verify"):
                entry["status"] = 200 if auth_ok else 401
                if auth_ok:
                    return self._json(200, {"success": True, "result": {"status": "active"}})
                return self._err(401, 10000, "auth")
            if not m:
                entry["status"] = 404
                return self._err(404, 7003, "unknown route")
            if not auth_ok:
                entry["status"] = 401
                return self._err(401, 10000, "Authentication error")
            if key:
                if method == "GET":
                    with st.lock:
                        rec = st.kv.get(key)
                    if rec is None:
                        entry["status"] = 404
                        return self._err(404, 10009, "get: 'key not found'")
                    entry["status"] = 200
                    return self._send(200, rec["value"], "application/octet-stream")
                if method == "PUT":
                    ctype = self.headers.get("Content-Type", "")
                    value, metadata = raw, None
                    if ctype.startswith("multipart/form-data"):
                        value, metadata = parse_multipart(raw, ctype)
                    exp = None
                    if "expiration" in q:
                        exp = int(q["expiration"][0])
                    elif "expiration_ttl" in q:
                        exp = int(time.time()) + int(q["expiration_ttl"][0])
                    with st.lock:
                        st.kv[key] = {"value": value, "expiration": exp, "metadata": metadata}
                        st.put_count += 1
                    entry["status"] = 200
                    return self._json(200, {"success": True, "errors": [], "messages": [], "result": None})
                if method == "DELETE":
                    with st.lock:
                        st.kv.pop(key, None)
                    entry["status"] = 200
                    return self._json(200, {"success": True, "errors": [], "messages": [], "result": None})
            if sub.startswith("/keys") and method == "GET":
                prefix = (q.get("prefix") or [""])[0]
                with st.lock:
                    res = []
                    for k in sorted(x for x in st.kv if x.startswith(prefix)):
                        row = {"name": k}
                        if st.kv[k]["expiration"]:
                            row["expiration"] = st.kv[k]["expiration"]
                        if st.kv[k]["metadata"] is not None:
                            row["metadata"] = st.kv[k]["metadata"]
                        res.append(row)
                entry["status"] = 200
                return self._json(200, {"success": True, "errors": [], "messages": [], "result": res,
                                        "result_info": {"count": len(res), "cursor": ""}})
            if sub in ("/bulk", "/bulk/delete") and method in ("PUT", "POST"):
                items = json.loads(raw.decode() or "[]")
                with st.lock:
                    for it in items:
                        if sub == "/bulk":
                            v = base64.b64decode(it["value"]) if it.get("base64") else it["value"].encode()
                            exp = it.get("expiration") or (
                                int(time.time()) + it["expiration_ttl"] if it.get("expiration_ttl") else None)
                            st.kv[it["key"]] = {"value": v, "expiration": exp, "metadata": it.get("metadata")}
                            st.put_count += 1
                        else:
                            st.kv.pop(it, None)
                entry["status"] = 200
                return self._json(200, {"success": True, "errors": [], "messages": [], "result": {}})
            entry["status"] = 404
            return self._err(404, 7003, "unknown kv route")

        def _ctl(self, path, raw):
            if path == "/__ctl/ping":
                return self._json(200, {"ok": True})
            if path == "/__ctl/log":
                with st.lock:
                    out = list(st.log)
                return self._json(200, out)
            if path == "/__ctl/clear-log":
                with st.lock:
                    st.log.clear()
                return self._json(200, {"ok": True})
            if path == "/__ctl/rules":
                with st.lock:
                    st.rules[:] = json.loads(raw.decode() or "[]")
                return self._json(200, {"ok": True})
            if path == "/__ctl/dump":
                with st.lock:
                    out = {k: {"sha256": hashlib.sha256(v["value"]).hexdigest(), "bytes": len(v["value"]),
                               "expiration": v["expiration"]} for k, v in st.kv.items()}
                    puts = st.put_count
                return self._json(200, {"keys": out, "put_count": puts})
            if path == "/__ctl/put":
                d = json.loads(raw.decode())
                with st.lock:
                    st.kv[d["key"]] = {"value": base64.b64decode(d["b64"]), "expiration": d.get("expiration"),
                                       "metadata": d.get("metadata")}
                return self._json(200, {"ok": True})
            if path == "/__ctl/get":
                d = json.loads(raw.decode())
                with st.lock:
                    rec = st.kv.get(d["key"])
                return self._json(200, {"present": rec is not None,
                                        "b64": base64.b64encode(rec["value"]).decode() if rec else None})
            if path == "/__ctl/shutdown":
                self._json(200, {"ok": True})
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return
            return self._err(404, 1, "ctl unknown")

        def do_GET(self): self._handle("GET")
        def do_PUT(self): self._handle("PUT")
        def do_POST(self): self._handle("POST")
        def do_DELETE(self): self._handle("DELETE")
    return H


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=Path)
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--token", default="harness-dummy-token")
    ap.add_argument("--portfile", type=Path, required=True)
    a = ap.parse_args(argv)
    st = State(a.token)
    if a.seed:
        st.seed(a.seed)
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), make_handler(st))
    srv.daemon_threads = True
    a.portfile.write_text(str(srv.server_address[1]), encoding="ascii")
    try:
        srv.serve_forever()
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
