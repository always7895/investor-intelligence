"""kv_snapshot livecheck: read-only preflight of the live pointer (fake KV, no network)."""
import json, os, subprocess, sys, tempfile, time, unittest, urllib.request
from pathlib import Path
HERE = Path(__file__).resolve().parent; sys.path.insert(0, str(HERE)); from h_common import free_port  # noqa
TOOL = HERE.parent.parent / "tools/golive/kv_snapshot.py"

class T(unittest.TestCase):
    def setUp(self):
        self.d, self.port = Path(tempfile.mkdtemp(prefix="klc-")), free_port()
        self.srv = subprocess.Popen([sys.executable, "-I", "-B", str(HERE / "fake_kv.py"), "--seed", str(HERE / "fixtures/kv-prior"), "--port", str(self.port), "--token", "dummy", "--portfile", str(self.d / "p")], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            if (self.d / "p").exists(): break
            time.sleep(0.1)
        self.base = "http://127.0.0.1:%d/client/v4" % self.port
    def tearDown(self): self.srv.kill()
    def run_tool(self, *extra):
        return subprocess.run([sys.executable, "-I", "-B", str(TOOL), "livecheck", "--base-url", self.base, "--account-id", "acct", *extra], capture_output=True, text=True, env={**os.environ, "CLOUDFLARE_API_TOKEN": "dummy"}, stdin=subprocess.DEVNULL)
    def ctl(self, name, body=None):
        return json.loads(urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:%d/__ctl/%s" % (self.port, name), data=json.dumps(body or {}).encode(), method="POST"), timeout=10).read().decode())
    def test_livecheck_reads_only_and_prints_counts(self):
        r = self.run_tool(); self.assertEqual(r.returncode, 0, r.stderr); out = json.loads(r.stdout)
        self.assertEqual((out["pointer"], out["all_readable"], out["writes"]), ("present", True, 0)); self.assertEqual(out["run_keys"], 15)
        self.assertFalse([e for e in self.ctl("log") if e["method"] != "GET"]); self.assertNotIn("snapshot:", r.stdout.replace("snapshot:current", ""))
    def test_livecheck_fails_when_pointer_absent_or_no_run_keys(self):
        self.ctl("put", {"key": "snapshot:current", "b64": "e30="}); r = self.run_tool(); self.assertEqual(r.returncode, 1); self.assertIn("KV_SNAPSHOT_POINTER_INVALID", r.stderr)
    def test_livecheck_counts_actual_non_get_requests(self):
        sys.path.insert(0, str(TOOL.parent)); import kv_snapshot as k
        class Sneaky(k.Client):
            def get(self, key): self._req("PUT", self.root + "/values/zz", b"x"); return super().get(key)
        os.environ["CLOUDFLARE_API_TOKEN"] = "dummy"
        with self.assertRaises(k.SnapshotError) as cm: k.livecheck(Sneaky(self.base, "acct", k.DEFAULT_NS))
        self.assertIn("KV_SNAPSHOT_LIVECHECK_SENT_NON_GET", str(cm.exception)); self.assertEqual(k.livecheck(k.Client(self.base, "acct", k.DEFAULT_NS))["writes"], 0)

if __name__ == "__main__": unittest.main()
