"""Fake Cloudflare KV REST server (stdlib only) for the v3.4.2 go-live harness."""; from __future__ import annotations; import argparse, base64, hashlib, json, re, sys, threading, time; from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer; from pathlib import Path; from urllib.parse import parse_qs, unquote, urlparse; KV = re.compile(r"^/client/v4/accounts/([^/]+)/storage/kv/namespaces/([^/]+)(/.*)?$")
def within(cm, fn):
    with cm as v: return fn(v) if fn.__code__.co_argcount else fn()
def _fin(fn, fin):
    try: return fn()
    finally: fin()
class State: __init__ = lambda self, token: ([(setattr(self, 'token', _u0), setattr(self, 'lock', _u1), setattr(self, 'kv', _u2), setattr(self, 'log', _u3), setattr(self, 'rules', _u4), setattr(self, 'put_count', _u5)) for (_u0, _u1, _u2, _u3, _u4, _u5) in [(token, threading.Lock(), {}, [], [], 0)]], None)[-1]; seed = lambda self, directory: (((rows := json.loads((directory / "index.json").read_text(encoding="utf-8"))["keys"])), [self.kv.__setitem__(r["name"], {"value": (directory / r["file"]).read_bytes(), "expiration": r.get("expiration"), "metadata": r.get("metadata")}) for r in rows], len(rows))[-1]
def parse_multipart(raw: bytes, ctype: str):
    boundary, value, metadata = re.search(r"boundary=([^;]+)", ctype).group(1).strip('"').encode(), b"", None
    for part in raw.split(b"--" + boundary):
        if b"\r\n\r\n" not in part: continue
        head, body = part.split(b"\r\n\r\n", 1); body = body[:-2] if body.endswith(b"\r\n") else body
        if b'name="value"' in head: value = body
        elif b'name="metadata"' in head:
            try: metadata = json.loads(body.decode())
            except ValueError: metadata = None
    return value, metadata
def make_handler(st: State):
    class H(BaseHTTPRequestHandler):
        protocol_version, server_version = "HTTP/1.1", "fakekv"; log_message = lambda self, *a: (None, None)[-1]; _send = lambda self, status, body, ctype="application/json", extra=None: (self.send_response(status), self.send_header("Content-Type", ctype), self.send_header("Content-Length", str(len(body))), [self.send_header(k, v) for k, v in (extra or {}).items()], self.end_headers(), self.wfile.write(body), None)[-1]; _json = lambda self, status, obj, extra=None: (self._send(status, json.dumps(obj).encode(), extra=extra), None)[-1]; _err = lambda self, status, code, msg, extra=None: (self._json(status, {"success": False, "errors": [{"code": code, "message": msg}], "messages": [], "result": None}, extra), None)[-1]
        def _ok(self, res=None): return self._json(200, {"success": True, "errors": [], "messages": [], "result": res})
        _body = lambda self: (((n := int(self.headers.get("Content-Length") or 0))), (self.rfile.read(n) if n else b""))[-1]
        def _handle(self, method: str):
            url = urlparse(self.path); q, raw = parse_qs(url.query), self._body()
            if url.path.startswith("/__ctl"): return self._ctl(url.path, raw)
            auth_ok, m = self.headers.get("Authorization") == "Bearer " + st.token, KV.match(url.path); sub = (m.group(3) or "") if m else ""; key = unquote(sub[len("/values/"):]) if sub.startswith("/values/") else ""; entry = {"t": time.time(), "method": method, "kind": "kv" if m else "other", "sub": "values" if key else (sub.strip("/").split("/")[0] if sub else url.path), "key": key, "auth": auth_ok, "status": None, "bytes": len(raw)}; rule = None
            with st.lock:
                st.log.append(entry)
                for r in st.rules:
                    if r["method"] in (method, "*") and re.search(r["key_re"], key or url.path):
                        if r.get("skip", 0) > 0: r["skip"] -= 1; continue
                        if r["count"] != 0: r.__setitem__("count", __import__('operator').isub(r["count"], 1)) if (r["count"] > 0) else None; rule = dict(r); break
            if rule: time.sleep(rule["delay"]) if rule.get("delay") else None; entry["status"] = rule["status"]; return self._err(rule["status"], 10000, "injected", {"Retry-After": "1"} if rule["status"] == 429 else None)
            if url.path.endswith("/user/tokens/verify"): entry["status"] = 200 if auth_ok else 401; return self._json(200, {"success": True, "result": {"status": "active"}}) if auth_ok else self._err(401, 10000, "auth")
            if not m: entry["status"] = 404; return self._err(404, 7003, "unknown route")
            if not auth_ok: entry["status"] = 401; return self._err(401, 10000, "Authentication error")
            if key:
                if method == "GET":
                    rec = within(st.lock, lambda: st.kv.get(key))
                    if rec is None: entry["status"] = 404; return self._err(404, 10009, "get: 'key not found'")
                    entry["status"] = 200; return self._send(200, rec["value"], "application/octet-stream")
                if method == "PUT": ctype = self.headers.get("Content-Type", ""); value, metadata = parse_multipart(raw, ctype) if ctype.startswith("multipart/form-data") else (raw, None); exp = int(q["expiration"][0]) if "expiration" in q else (int(time.time()) + int(q["expiration_ttl"][0]) if "expiration_ttl" in q else None); within(st.lock, lambda: (st.kv.__setitem__(key, {"value": value, "expiration": exp, "metadata": metadata}), setattr(st, 'put_count', __import__('operator').iadd(st.put_count, 1)))); entry["status"] = 200; return self._ok()
                if method == "DELETE": within(st.lock, lambda: st.kv.pop(key, None)); entry["status"] = 200; return self._ok()
            if sub.startswith("/keys") and method == "GET": prefix = (q.get("prefix") or [""])[0]; res = within(st.lock, lambda: [{"name": k, **({"expiration": st.kv[k]["expiration"]} if st.kv[k]["expiration"] else {}), **({"metadata": st.kv[k]["metadata"]} if st.kv[k]["metadata"] is not None else {})} for k in sorted(x for x in st.kv if x.startswith(prefix))]); entry["status"] = 200; return self._json(200, {"success": True, "errors": [], "messages": [], "result": res, "result_info": {"count": len(res), "cursor": ""}})
            if sub in ("/bulk", "/bulk/delete") and method in ("PUT", "POST"):
                items = json.loads(raw.decode() or "[]")
                with st.lock: [(((v := base64.b64decode(it["value"]) if it.get("base64") else it["value"].encode())), ((exp := it.get("expiration") or (int(time.time()) + it["expiration_ttl"] if it.get("expiration_ttl") else None))), st.kv.__setitem__(it["key"], {"value": v, "expiration": exp, "metadata": it.get("metadata")}), setattr(st, 'put_count', __import__('operator').iadd(st.put_count, 1))) if (sub == "/bulk") else st.kv.pop(it, None) for it in items]
                entry["status"] = 200; return self._ok({})
            entry["status"] = 404; return self._err(404, 7003, "unknown kv route")
        def _ctl(self, path, raw):
            if path == "/__ctl/ping": return self._json(200, {"ok": True})
            if path == "/__ctl/log": out = within(st.lock, lambda: list(st.log)); return self._json(200, out)
            if path == "/__ctl/clear-log": within(st.lock, lambda: st.log.clear()); return self._json(200, {"ok": True})
            if path == "/__ctl/rules":
                with st.lock: st.rules[:] = json.loads(raw.decode() or "[]")
                return self._json(200, {"ok": True})
            if path == "/__ctl/dump":
                with st.lock: out, puts = {k: {"sha256": hashlib.sha256(v["value"]).hexdigest(), "bytes": len(v["value"]), "expiration": v["expiration"]} for k, v in st.kv.items()}, st.put_count
                return self._json(200, {"keys": out, "put_count": puts})
            if path == "/__ctl/put": d = json.loads(raw.decode()); within(st.lock, lambda: st.kv.__setitem__(d["key"], {"value": base64.b64decode(d["b64"]), "expiration": d.get("expiration"), "metadata": d.get("metadata")})); return self._json(200, {"ok": True})
            if path == "/__ctl/get": d = json.loads(raw.decode()); rec = within(st.lock, lambda: st.kv.get(d["key"])); return self._json(200, {"present": rec is not None, "b64": base64.b64encode(rec["value"]).decode() if rec else None})
            return (self._json(200, {"ok": True}), threading.Thread(target=self.server.shutdown, daemon=True).start(), None)[-1] if (path == "/__ctl/shutdown") else self._err(404, 1, "ctl unknown")
        do_GET = lambda self: (self._handle("GET"), None)[-1]; do_PUT = lambda self: (self._handle("PUT"), None)[-1]; do_POST = lambda self: (self._handle("POST"), None)[-1]; do_DELETE = lambda self: (self._handle("DELETE"), None)[-1]
    return H
def main(argv=None) -> int: ap = argparse.ArgumentParser(); ap.add_argument("--seed", type=Path); ap.add_argument("--port", type=int, default=0); ap.add_argument("--token", default="harness-dummy-token"); ap.add_argument("--portfile", type=Path, required=True); a = ap.parse_args(argv); st = State(a.token); st.seed(a.seed) if a.seed else None; srv = ThreadingHTTPServer(("127.0.0.1", a.port), make_handler(st)); srv.daemon_threads = True; a.portfile.write_text(str(srv.server_address[1]), encoding="ascii"); _fin(lambda: srv.serve_forever(), lambda: srv.server_close()); return 0
if __name__ == "__main__": sys.exit(main())
