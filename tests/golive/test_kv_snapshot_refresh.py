"""kv_snapshot token refresh (stub wrangler, no network). Run: python -I -B tests/golive/test_kv_snapshot_refresh.py"""
import importlib.util, os, sys, tempfile, unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("kv_snapshot", REPO / "tools/golive/kv_snapshot.py")
kv = importlib.util.module_from_spec(spec)
spec.loader.exec_module(kv)


class T(unittest.TestCase):
    def stub(self, body):
        d = Path(tempfile.mkdtemp(prefix="kvr-"))
        cli = d / "node_modules" / "wrangler" / "bin"
        cli.mkdir(parents=True)
        (cli / "wrangler.js").write_text(body, encoding="utf-8")
        return d

    def test_production_base_runs_whoami_with_output_discarded(self):
        marker = Path(tempfile.mkdtemp(prefix="kvm-")) / "argv.txt"
        d = self.stub("require('fs').writeFileSync(%r, process.argv.slice(2).join(' ')); console.log('SECRET-OUTPUT'); console.error('SECRET-ERR');" % str(marker).replace("\\", "/"))
        os.environ.pop("CLOUDFLARE_API_TOKEN", None)
        state = kv.refresh_token(d, kv.DEFAULT_BASE)
        self.assertEqual(state, "REFRESH_RAN")
        self.assertEqual(marker.read_text(), "whoami")

    def test_non_production_base_never_runs_wrangler(self):
        marker = Path(tempfile.mkdtemp(prefix="kvm-")) / "argv.txt"
        d = self.stub("require('fs').writeFileSync(%r, 'ran');" % str(marker).replace("\\", "/"))
        self.assertEqual(kv.refresh_token(d, "http://127.0.0.1:1/client/v4"), "SKIPPED")
        self.assertFalse(marker.exists())

    def test_explicit_token_env_skips(self):
        d = self.stub("process.exit(0)")
        os.environ["CLOUDFLARE_API_TOKEN"] = "dummy"
        try:
            self.assertEqual(kv.refresh_token(d, kv.DEFAULT_BASE), "SKIPPED")
        finally:
            os.environ.pop("CLOUDFLARE_API_TOKEN", None)

    def test_failure_is_reported_not_raised_and_output_never_printed(self):
        d = self.stub("console.error('SECRET-ERR'); process.exit(3)")
        os.environ.pop("CLOUDFLARE_API_TOKEN", None)
        self.assertEqual(kv.refresh_token(d, kv.DEFAULT_BASE), "REFRESH_FAILED")
        self.assertEqual(kv.refresh_token(None, kv.DEFAULT_BASE), "SKIPPED")
        self.assertEqual(kv.refresh_token(Path(tempfile.mkdtemp()) / "nope", kv.DEFAULT_BASE), "REFRESH_FAILED")


if __name__ == "__main__":
    unittest.main()
