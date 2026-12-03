"""v3.5.8 O2: the one-time sweep deletes only the two leaked patterns older than 24 hours inside <root>/data/cache."""
import os, sys, tempfile, time, unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
import sweep_cache_tmp as sw

H = "a" * 32


class Sweep(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "V213Runtime"
        self.cache = self.root / "data" / "cache"
        self.cache.mkdir(parents=True)

    def make(self, name, age):
        p = self.cache / name
        p.write_text("{}", encoding="utf-8")
        t = time.time() - age
        os.utime(p, (t, t))
        return p

    def test_only_exact_patterns_older_than_24_hours_are_deleted(self):
        old = [self.make("freshness-read-%s.json" % H, 90000), self.make("sealed-sync-%s.json" % H, 90000),
               self.make("sealed-sync-retry-20261201T010000Z-%s.json" % ("c" * 12), 90000)]   # a timed-out retry child's leftover is swept too
        keep = [self.make("freshness-read-%s.json" % ("b" * 32), 60), self.make("sealed-sync-%s.json" % ("b" * 32), 80000),
                self.make("sealed-sync-retry-20261201T010000Z-%s.json" % ("d" * 12), 60),
                self.make("sealed-sync-%s.json.bak" % H, 90000), self.make("sealed-sync-retry-%s.json" % ("c" * 12), 90000), self.make("sealed-sync-XYZ.json", 90000),
                self.make("freshness-watch.jsonl", 90000), self.make("sealed-refresh.log", 90000)]
        (self.cache / "sealed-sync-retry-markers").mkdir()
        self.assertEqual(sw.sweep(self.root), (3, 3))
        self.assertFalse(any(p.exists() for p in old))
        self.assertTrue(all(p.exists() for p in keep))
        self.assertTrue((self.cache / "sealed-sync-retry-markers").is_dir())

    def test_missing_cache_is_a_noop_and_foreign_root_is_unaffected(self):
        self.assertEqual(sw.sweep(Path(self.tmp.name) / "nowhere"), (0, 0))
        other = Path(self.tmp.name) / "other"
        (other / "data" / "cache").mkdir(parents=True)
        victim = other / "data" / "cache" / ("sealed-sync-%s.json" % H)
        victim.write_text("{}")
        os.utime(victim, (1, 1))
        sw.sweep(self.root)
        self.assertTrue(victim.exists())

    def test_a_junction_or_symlink_cache_and_a_relative_root_never_reach_outside(self):
        import subprocess
        outside = Path(self.tmp.name) / "outside"
        outside.mkdir()
        victim = outside / ("sealed-sync-%s.json" % H)
        victim.write_text("{}")
        os.utime(victim, (1, 1))
        for link_parent in ("cache", "data"):
            root = Path(self.tmp.name) / ("R_" + link_parent)
            (root / "data").mkdir(parents=True)
            link = root / "data" / "cache" if link_parent == "cache" else root / "data"
            if link_parent == "data":
                link.rmdir()
            target = outside if link_parent == "cache" else Path(self.tmp.name) / "outside_data"
            if link_parent == "data":
                (target / "cache").mkdir(parents=True)
                shutil_copy = target / "cache" / victim.name
                shutil_copy.write_text("{}")
                os.utime(shutil_copy, (1, 1))
                victim2 = shutil_copy
            else:
                victim2 = victim
            made = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True).returncode == 0 if os.name == "nt" else False
            if not made:
                try:
                    os.symlink(target, link, target_is_directory=True)
                except (OSError, NotImplementedError):
                    self.skipTest("no junction or symlink right on this host")
            with self.assertRaises(ValueError):
                sw.sweep(root)
            self.assertTrue(victim2.exists())
        # a relative root with .. resolves to the real root: only that root's own cache is swept
        real = Path(self.tmp.name) / "V213Runtime"
        mine = self.make("sealed-sync-%s.json" % H, 90000)
        cwd = os.getcwd()
        try:
            os.chdir(self.tmp.name)
            self.assertEqual(sw.sweep(Path("V213Runtime/data/../../V213Runtime")), (1, 0))
        finally:
            os.chdir(cwd)
        self.assertFalse(mine.exists())
        self.assertTrue(real.exists())


if __name__ == "__main__":
    unittest.main()


# --- writers: each run leaves 0 freshness-read-/sealed-sync- files, success and failure ---------------------------------
import json, shutil, subprocess
sys.path.insert(0, str(REPO / "tests"))
import test_run_production_sealed_refresh as T

LEAK = ("freshness-read-*.json", "sealed-sync-*.json")


def leftovers(root: Path) -> list:
    cache = root / "data" / "cache"
    return sorted(p.name for pat in LEAK for p in cache.glob(pat))


class SealedRefreshLeaves(unittest.TestCase):
    def run_copy(self, shell, sync):
        with tempfile.TemporaryDirectory() as tmp:
            scripts = Path(tmp) / "scripts"
            scripts.mkdir()
            shutil.copy(T.SCRIPT, scripts / T.SCRIPT.name)
            (scripts / "v213_operation_lock.ps1").write_text(T.LOCK_STUB, encoding="utf-8")
            (scripts / "run_daily_data_refresh.ps1").write_text("exit 0\n", encoding="utf-8")
            (scripts / "publish_sealed_snapshot.py").write_text(T.PUBLISH_OK, encoding="utf-8")
            (scripts / "sync_sealed_snapshot_kv.py").write_text(sync, encoding="utf-8")
            done = subprocess.run([shell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
                                   str(scripts / T.SCRIPT.name)], capture_output=True, timeout=180, env=T.run_env())
            return done.returncode, leftovers(Path(tmp))

    def test_zero_files_after_success_and_failures(self):
        shells = T.shells()
        if not shells:
            self.skipTest("PowerShell not available")
        cases = {"success": (T.SYNC_OK, 0), "failed_not_retryable": (T.SYNC_FAIL, 3),
                 "no_outcome_written": (T.sync_stub(5, write=False), 5),
                 "garbage_outcome": (T.sync_stub(0, raw="{not json"), 1)}
        for shell in shells:
            for name, (sync, code) in cases.items():
                rc, left = self.run_copy(shell, sync)
                self.assertEqual((rc, left), (code, []), (shell, name))

    def test_retryable_failure_keeps_exactly_its_outcome_for_the_retry_window(self):
        shells = T.shells()
        if not shells:
            self.skipTest("PowerShell not available")
        retry = dict(T.FAILED_PUT, error_category="TRANSIENT_HTTP")
        for shell in shells:
            rc, left = self.run_copy(shell, T.sync_stub(3, retry))
            self.assertEqual(rc, 3)
            self.assertEqual(len(left), 1, shell)   # swept by sweep_cache_tmp.py after 24 h


class RefreshRunSweeps(unittest.TestCase):
    def test_every_production_refresh_run_sweeps_before_any_branch(self):
        text = (REPO / "scripts/run_production_sealed_refresh.ps1").read_text(encoding="utf-8")
        i = text.index("sweep_cache_tmp.py")
        self.assertLess(text.index("$py = if ($env:PROJECT_PYTHON)"), i)
        self.assertLess(i, text.index("if ($V342SecOnly) {"))      # also the 3.4.2 SEC-only task, the only writer left on a v3.5.8 host
        self.assertIn("--runtime-root $repo", text[i:i + 200])
