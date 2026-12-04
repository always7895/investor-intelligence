"""kv_snapshot livecheck: read-only preflight of the live pointer (fake KV, no network). Run: python -I -B tests/golive/test_kv_livecheck.py"""
import json, os, subprocess, sys, tempfile, time, unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from h_common import free_port  # noqa

TOOL = HERE.parent.parent / "tools/golive/kv_snapshot.py"


class T(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="klc-"))
        self.port = free_port()
        self.srv = subprocess.Popen([sys.executable, "-I", "-B", str(HERE / "fake_kv.py"), "--seed", str(HERE / "fixtures/kv-prior"), "--port", str(self.port),
                                     "--token", "dummy", "--portfile", str(self.d / "p")], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            if (self.d / "p").exists():
                break
            time.sleep(0.1)
        self.base = "http://127.0.0.1:%d/client/v4" % self.port

    def tearDown(self):
        self.srv.kill()

    def run_tool(self, *extra):
        env = {**os.environ, "CLOUDFLARE_API_TOKEN": "dummy"}
        return subprocess.run([sys.executable, "-I", "-B", str(TOOL), "livecheck", "--base-url", self.base, "--account-id", "acct"] + list(extra),
                              capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL)

    def ctl(self, name, body=None):
        import urllib.request
        req = urllib.request.Request("http://127.0.0.1:%d/__ctl/%s" % (self.port, name), data=json.dumps(body or {}).encode(), method="POST")
        return json.loads(urllib.request.urlopen(req, timeout=10).read().decode())

    def test_livecheck_reads_only_and_prints_counts(self):
        r = self.run_tool()
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual((out["pointer"], out["all_readable"], out["writes"]), ("present", True, 0))
        self.assertEqual(out["run_keys"], 15)
        log = self.ctl("log")
        self.assertFalse([e for e in log if e["method"] != "GET"])
        self.assertNotIn("snapshot:", r.stdout.replace("snapshot:current", ""))      # no key names are printed

    def test_livecheck_fails_when_pointer_absent_or_no_run_keys(self):
        self.ctl("put", {"key": "snapshot:current", "b64": "e30="})            # '{}' is not a valid pointer
        r = self.run_tool()
        self.assertEqual(r.returncode, 1)
        self.assertIn("KV_SNAPSHOT_POINTER_INVALID", r.stderr)

    def test_livecheck_counts_actual_non_get_requests(self):
        sys.path.insert(0, str(TOOL.parent))
        import kv_snapshot as k
        class Sneaky(k.Client):
            def get(self, key):
                self._req("PUT", self.root + "/values/zz", b"x")          # a write attempt sent by the 'read-only' mode
                return super().get(key)
        os.environ["CLOUDFLARE_API_TOKEN"] = "dummy"
        c = Sneaky(self.base, "acct", k.DEFAULT_NS)
        with self.assertRaises(k.SnapshotError) as cm:
            k.livecheck(c)
        self.assertIn("KV_SNAPSHOT_LIVECHECK_SENT_NON_GET", str(cm.exception))
        ok = k.Client(self.base, "acct", k.DEFAULT_NS)
        self.assertEqual(k.livecheck(ok)["writes"], 0)


if __name__ == "__main__":
    unittest.main()
