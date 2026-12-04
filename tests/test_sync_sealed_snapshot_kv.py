"""KV sync error handling: Cloudflare's free daily write limit is named in the log and not retried. No network."""
from __future__ import annotations
import json, shutil, subprocess, sys, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT / "scripts"))
import sync_sealed_snapshot_kv as sync  # noqa: E402
from tests.sealed_kv_fakes import NETWORK, OLD_POINTER, POINTER_KEY, RUN, WRITE_THEN_FAIL, FakeKV, Fixture, KvTestCase, run_sy

LIMIT_STDERR = ("✘ [ERROR] A request to the Cloudflare API (/accounts/0123456789abcdef0123456789abcdef/storage/kv/namespaces/x/values/k)"
                " failed.\n  your account has reached the free usage limit for this operation for today [code: 10048]\n"
                "🪵  Logs were written to \"C:\\Users\\<user>\\AppData\\Roaming\\xdg.config\\.wrangler\\logs\\wrangler.log\"\n")
UPSTREAM_STDERR = ("✘ [ERROR] A request to the Cloudflare API (/accounts/0123456789abcdef0123456789abcdef/storage/kv/namespaces/x/values/k)"
                   " failed.\n\n  Upstream service unavailable [code: 7009]\n\n")
completed = lambda code, stderr, stdout="": subprocess.CompletedProcess(["npx"], code, stdout=stdout, stderr=stderr)
get_failure = lambda status: ("✘ [ERROR] Failed to fetch https://api.cloudflare.com/client/v4/accounts/0123456789abcdef0123456789abcdef/storage/kv/"
                              f"namespaces/fedcba9876543210fedcba9876543210/values/snapshot%3Acurrent - {status}\n\n")

class DailyLimitTests(unittest.TestCase):
    def setUp(self): self.saved = (sync._run_cli, sync.RETRY_SECONDS); sync.RETRY_SECONDS = 0.0
    def tearDown(self): sync._run_cli, sync.RETRY_SECONDS = self.saved
    def test_daily_write_limit_and_other_failures(self):
        calls = []; sync._run_cli = lambda args: calls.append(args) or completed(1, LIMIT_STDERR)
        self.assertEqual((sync._run_with_retry(["kv", "key", "put"]).returncode, len(calls), sync.LAST_ERROR), (1, 1, [sync.KV_DAILY_LIMIT]))
        calls.clear(); sync._run_cli = lambda args: calls.append(args) or completed(1, "✘ [ERROR] fetch failed for 0123456789abcdef0123456789abcdef")
        sync._run_with_retry(["kv", "key", "get"]); self.assertEqual((len(calls), sync.LAST_ERROR), (sync.ATTEMPTS, ["NETWORK_FAILURE"]))

class KvRetryClassificationTests(unittest.TestCase):
    def setUp(self): self.saved = (sync._run_cli, sync.time.sleep); self.sleeps = []; sync.time.sleep = self.sleeps.append
    def tearDown(self): sync._run_cli, sync.time.sleep = self.saved
    def _run(self, cmd, *results):
        q, calls = list(results), []; sync._run_cli = lambda args: calls.append(args) or q.pop(0)
        return sync._run_with_retry(cmd), calls, q
    def test_v14_code_7009_and_precedence(self):
        self.assertEqual(sync.classify_cli_error("", UPSTREAM_STDERR), "TRANSIENT_HTTP")
        p, calls, q = self._run(["kv", "key", "put", "k", "--path", "f", "--remote"], completed(1, UPSTREAM_STDERR), completed(0, ""))
        self.assertEqual((p.returncode, len(calls), q, self.sleeps, sync.LAST_CALL), (0, 2, [], [sync.RETRY_SECONDS], dict(attempts=2, exit_code=0, error_category="NONE")))
        self.sleeps.clear()
        p, calls, q = self._run(["kv", "key", "put", "k", "--path", "f", "--remote"], *[completed(1, UPSTREAM_STDERR)] * 4)
        self.assertEqual((p.returncode, len(calls), len(q), self.sleeps, sync.LAST_ERROR), (1, sync.ATTEMPTS, 1, [sync.RETRY_SECONDS, 2 * sync.RETRY_SECONDS], ["TRANSIENT_HTTP"]))
        self.assertEqual(sync.classify_cli_error("", UPSTREAM_STDERR + "Authentication error [code: 10000]"), "AUTHENTICATION_ERROR")
        self.assertEqual(sync.classify_cli_error("", UPSTREAM_STDERR + LIMIT_STDERR), sync.KV_DAILY_LIMIT)
    def test_v13_get_401_429_5xx_and_terminal_statuses(self):
        cmd = ["kv", "key", "get", "snapshot:current", "--remote"]
        p, calls, q = self._run(cmd, completed(1, get_failure("401: Unauthorized")), completed(0, "", "{}"))
        self.assertEqual((p.returncode, len(calls), q, self.sleeps, sync.LAST_CALL), (0, 2, [], [sync.AUTH_RETRY_SECONDS], dict(attempts=2, exit_code=0, error_category="NONE")))
        self.sleeps.clear()
        p, calls, q = self._run(cmd, *[completed(1, get_failure("401: Unauthorized"))] * 4)
        self.assertEqual((p.returncode, len(calls), len(q), self.sleeps, sync.LAST_ERROR, sync.LAST_CALL),
                         (1, sync.ATTEMPTS, 1, [sync.AUTH_RETRY_SECONDS, 2 * sync.AUTH_RETRY_SECONDS], ["UNKNOWN"], dict(attempts=3, exit_code=1, error_category="UNKNOWN")))
        for status in ("429: Too Many Requests", "500: Internal Server Error", "503: Service Unavailable"):
            with self.subTest(transient=status):
                self.sleeps.clear(); self.assertEqual(sync.classify_cli_error("", get_failure(status)), "TRANSIENT_HTTP")
                p, calls, _ = self._run(cmd, *[completed(1, get_failure(status))] * 3)
                self.assertEqual((p.returncode, len(calls), self.sleeps, sync.LAST_ERROR), (1, sync.ATTEMPTS, [sync.RETRY_SECONDS, 2 * sync.RETRY_SECONDS], ["TRANSIENT_HTTP"]))
        for status in ("404: Not Found", "403: Forbidden", "400: Bad Request"):
            with self.subTest(terminal=status):
                self.sleeps.clear(); p, calls, q = self._run(cmd, completed(1, get_failure(status)), completed(0, ""))
                self.assertEqual((p.returncode, len(calls), len(q), self.sleeps, sync.LAST_CALL), (1, 1, 1, [], dict(attempts=1, exit_code=1, error_category="UNKNOWN")))
                self.assertNotIn("0123456789abcdef", repr((sync.LAST_CALL, sync.LAST_ERROR)))

class FailureDetailTests(KvTestCase):
    lenient_put_gate = True
    def setUp(self):
        super().setUp(); self.saved_g = (dict(sync.LAST_CALL_DETAIL), dict(sync.LAST_CALL), sync.TOTAL_ATTEMPTS, list(sync.LAST_ERROR))
        self.addCleanup(self.restore_globals); self.ledger = self.tmp / "ledger.json"; self._reset()
    def restore_globals(self):
        d, c, t, e = self.saved_g; sync.LAST_CALL_DETAIL.clear(); sync.LAST_CALL_DETAIL.update(d)
        sync.LAST_CALL.clear(); sync.LAST_CALL.update(c); sync.TOTAL_ATTEMPTS = t; sync.LAST_ERROR[:] = e
    def _reset(self):
        self.kv = FakeKV({POINTER_KEY: OLD_POINTER}); self.ledger.unlink(missing_ok=True); shutil.rmtree(self.tmp / "run", ignore_errors=True)
    def fixture(self): fx = Fixture(RUN, "sy"); fx.write_to(self.tmp / "run"); return fx
    def run_fixture(self, fx, failed_key=None, failure_text=None):
        def cli(args):
            res = self.kv.fake_run(["synthetic-cli", *args])
            if res.returncode != 0 and args[3] == failed_key and failure_text is not None: res.stderr = failure_text
            return res
        with mock.patch.object(sync, "_run_cli", side_effect=cli): return run_sy(sync, self.kv, self.tmp / "run", self.ledger, fx.names, seam="B")
    def assert_detail(self, rec, kind, status, code, attempts):
        self.assertEqual(rec["failed_objects"], [{"key_kind": kind, "http_status": status, "provider_code": code, "attempt_count": attempts}])
    def test_cli_failure_detail_markers_and_retry_clearing(self):
        env = json.dumps({"success": False, "status": 401, "errors": [{"code": 10000, "message": "private-body"}]})
        for (out, err), exp in (((("", "HTTP status: 504 [code: 7009]"), {"http_status": 504, "provider_code": 7009}),
                                ((env, ""), {"http_status": 401, "provider_code": 10000}),
                                (("", "Failed to fetch opaque-endpoint - 503: unavailable [code: 7009]"), {"http_status": 503, "provider_code": 7009}),
                                (("", "HTTP 504 HTTP 401 [code: 7009] [code: 10000]"), {"http_status": None, "provider_code": None}),
                                (("", "Upstream service unavailable [code: 7009]"), {"http_status": None, "provider_code": 7009}))):
            with self.subTest(out=out[:30], err=err[:30]): self.assertEqual(sync._cli_failure_detail(out, err), exp)
        for text in ("counter 504 7009", "HTTP 999 [code: 1234567]", '{"success":true,"status":504,"errors":[{"code":7009}]}', '{"success":false,"status":true,"errors":[{"code":true}]}'):
            with self.subTest(bad=text): self.assertEqual(sync._cli_failure_detail(text, ""), {"http_status": None, "provider_code": None})
        results = [completed(1, "HTTP 504 [code: 7009]"), completed(1, "HTTP 504 [code: 7009]"), completed(1, "HTTP 401 [code: 10000]")]
        with mock.patch.object(sync, "_run_cli", side_effect=results), mock.patch.object(sync.time, "sleep") as sleep: sync._run_with_retry(["kv", "key", "put"])
        self.assertEqual((sync.LAST_CALL, sync.LAST_CALL_DETAIL, [c.args[0] for c in sleep.call_args_list]),
                         ({"attempts": 3, "exit_code": 1, "error_category": "AUTHENTICATION_ERROR"}, {"http_status": 401, "provider_code": 10000}, [5.0, 10.0]))
        sync.LAST_CALL_DETAIL.update(http_status=504, provider_code=7009)
        with mock.patch.object(sync, "_run_cli", return_value=completed(0, "")): sync._run_with_retry(["kv", "key", "get"])
        self.assertEqual(sync.LAST_CALL_DETAIL, {"http_status": None, "provider_code": None})
        sync.LAST_CALL_DETAIL.update(http_status=504, provider_code=7009)
        with mock.patch.object(sync, "_run_cli", side_effect=sync.CliUnavailable): sync._run_with_retry(["kv", "key", "put"])
        self.assertEqual((sync.LAST_CALL["attempts"], sync.LAST_CALL_DETAIL), (0, {"http_status": None, "provider_code": None}))
        with mock.patch.object(sync, "_run_cli", side_effect=subprocess.TimeoutExpired(["synthetic-cli"], 300)), mock.patch.object(sync.time, "sleep"): sync._run_with_retry(["kv", "key", "put"])
        self.assertEqual((sync.LAST_CALL["attempts"], sync.LAST_CALL["error_category"], sync.LAST_CALL_DETAIL), (3, "TIMEOUT", {"http_status": None, "provider_code": None}))
    def test_failed_key_kinds_and_bounding(self):
        rec = sync._outcome("SYNC"); sync.LAST_CALL.update(attempts=3); sync.LAST_CALL_DETAIL.update(http_status=504, provider_code=7009)
        for k in ("blob:v1:private-digest", "snapshot:private-run:private-object", "private-other"): sync._record_failed_object(rec, k)
        self.assert_detail(rec, "blob:v1:", 504, 7009, 3); enc = json.dumps(rec, separators=(",", ":"))
        self.assertNotIn("private", enc); self.assertLess(len(enc.encode("utf-8")), 8192)
        cases = [("private-other", "unknown"), ("v213:prices:private-suffix:private-value", "v213:prices"), ("v213:identity:private-suffix:private-value", "v213:identity"),
                 *((f"v213:{f}:private-suffix", "v213:other") for f in ("", "Prices", "price.name", "price name", "prices/other", "prices\n", "pric\u00e9s", "x" * 33)),
                 *((f"v213:{f}{s}", f"v213:{f}") for f in ("x", "prices_2-daily", "x" * 32, "prices") for s in ("", ":private-suffix")),
                 ("blob:v1:private-suffix", "blob:v1:"), ("snapshot:private-suffix", "snapshot:"), ("unknown:private-suffix", "unknown"), ("blob:v2:private-suffix", "unknown"), ("v213", "unknown")]
        for key, kind in cases:
            with self.subTest(key=key):
                r = sync._outcome("SYNC"); sync._record_failed_object(r, key); self.assert_detail(r, kind, 504, 7009, 3)
                self.assertLessEqual(len(r["failed_objects"][0]["key_kind"]), 37); self.assertNotIn("private", json.dumps(r["failed_objects"]))
    def test_fixture_failure_and_recovery_flows(self):
        fx = self.fixture(); self.kv.fail_put(fx.key["B2"], None, NETWORK); r = self.run_fixture(fx, fx.key["B2"], "HTTP 504 [code: 7009]")
        self.assertEqual((r.exit, r.outcome, r.record["objects_uploaded"], self.kv.store[POINTER_KEY]), (1, ("FAILED", "OBJECT_PUT", "TRANSIENT_HTTP", "NOT_ATTEMPTED"), 1, OLD_POINTER))
        self.assertEqual(r.ops, (("put", "B1"), ("put", "B2"), ("get", "B2"), ("put", "B2"), ("get", "B2"), ("put", "B2"), ("get", "B2")))
        self.assert_detail(r.record, "blob:v1:", 504, 7009, 3); ser = json.dumps(r.record["failed_objects"]); self.assertNotIn(fx.key["B2"], ser); self.assertNotIn(RUN, ser)
        self._reset(); fx = self.fixture(); self.kv.missing_get(fx.key["B2"], None); r = self.run_fixture(fx, fx.key["B2"], "Failed to fetch opaque-endpoint - 503: unavailable [code: 7009]")
        self.assertEqual((r.outcome, self.kv.store[POINTER_KEY]), (("FAILED", "OBJECT_READBACK", "TRANSIENT_HTTP", "NOT_ATTEMPTED"), OLD_POINTER)); self.assertNotIn(("put", "POINTER"), r.ops); self.assert_detail(r.record, "blob:v1:", 503, 7009, 3)
        self._reset(); fx = self.fixture(); self.kv.corrupt_get(fx.key["B2"], 1, b"altered-body"); r = self.run_fixture(fx)
        self.assertEqual((r.outcome, self.kv.store[POINTER_KEY]), (("FAILED", "OBJECT_READBACK", "READBACK_MISMATCH", "NOT_ATTEMPTED"), OLD_POINTER)); self.assert_detail(r.record, "blob:v1:", None, None, 1)
        self._reset(); fx = self.fixture(); self.kv.fail_put(POINTER_KEY, None, WRITE_THEN_FAIL); r = self.run_fixture(fx, POINTER_KEY, "HTTP 504 [code: 7009]")
        self.assertEqual(r.outcome, ("FAILED", "POINTER_PUT", "TRANSIENT_HTTP", "ATTEMPTED_UNCONFIRMED")); self.assertNotEqual(self.kv.store[POINTER_KEY], OLD_POINTER)
        self.assert_detail(r.record, "snapshot:", 504, 7009, 3); self.assertNotIn(POINTER_KEY, json.dumps(r.record["failed_objects"]))
        self._reset(); fx = self.fixture(); self.kv.missing_get(POINTER_KEY, None); r = self.run_fixture(fx, POINTER_KEY, "HTTP 503 [code: 7009]")
        self.assertEqual((r.outcome, r.record["objects_verified"]), (("FAILED", "POINTER_READBACK", "TRANSIENT_HTTP", "ATTEMPTED_UNCONFIRMED"), 5)); self.assert_detail(r.record, "snapshot:", 503, 7009, 3)
        self._reset(); fx = self.fixture(); self.kv.fail_put(fx.key["B1"], 1, NETWORK); r = self.run_fixture(fx, fx.key["B1"], "HTTP 504 [code: 7009]")
        self.assertEqual((r.exit, r.record["failed_objects"], r.record["pointer_state"], r.record["objects_verified"], r.ops[-2:]), (0, [], "READBACK_CONFIRMED", 5, (("put", "POINTER"), ("get", "POINTER"))))
        reads = [i for i, (op, k) in enumerate(r.ops) if op == "get" and k != "POINTER"]; self.assertEqual(len(reads), 6); self.assertLess(max(reads), len(r.ops) - 2)
        self._reset(); fx = self.fixture()
        with mock.patch.object(sync, "_run_cli", side_effect=sync.CliUnavailable): r = run_sy(sync, self.kv, self.tmp / "run", self.ledger, fx.names, seam="B")
        self.assertEqual((r.outcome, r.ops), (("FAILED", "OBJECT_PUT", "CLI_UNAVAILABLE", "NOT_ATTEMPTED"), ())); self.assert_detail(r.record, "blob:v1:", None, None, 0)

class V28PerStreamFailureDetailTests(unittest.TestCase):
    def test_per_stream_and_conflicting_envelopes(self):
        s_out = json.dumps({"success": False, "status": 504, "errors": [{"code": 7009}]}, indent=2)
        s_err = json.dumps({"success": False, "statusCode": 401, "errors": [{"code": 10000}]}, indent=4)
        self.assertEqual(sync._cli_failure_detail(s_out, "Warning: non-JSON diagnostic text"), {"http_status": 504, "provider_code": 7009})
        self.assertEqual(sync._cli_failure_detail("other diagnostic", s_err), {"http_status": 401, "provider_code": 10000})
        self.assertIsNone(sync._cli_failure_detail(json.dumps({"success": False, "status": 504}, indent=2), json.dumps({"success": False, "status_code": 503}, indent=2))["http_status"])

if __name__ == "__main__": unittest.main()