"""v3.5.8 O2: one-time sweep deletes only leaked patterns > 24h inside <root>/data/cache."""
import json, os, shutil, subprocess, sys, tempfile, time, unittest
from pathlib import Path

REPO, H = Path(__file__).resolve().parents[1], "a" * 32
sys.path[:0] = [str(REPO / "scripts"), str(REPO / "tests")]
import sweep_cache_tmp as sw, test_run_production_sealed_refresh as T  # noqa: E402
LEAK = ("freshness-read-*.json", "sealed-sync-*.json")
leftovers = lambda root: sorted(p.name for pat in LEAK for p in (root / "data" / "cache").glob(pat))

class Sweep(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "V213Runtime"; self.cache = self.root / "data" / "cache"; self.cache.mkdir(parents=True)
    def make(self, name, age):
        p = self.cache / name; p.write_text("{}", encoding="utf-8"); t = time.time() - age; os.utime(p, (t, t)); return p

    def test_patterns_missing_foreign_and_symlink_and_relative(self):
        old = [self.make(f"freshness-read-{H}.json", 90000), self.make(f"sealed-sync-{H}.json", 90000), self.make(f"sealed-sync-retry-20261201T010000Z-{'c' * 12}.json", 90000)]
        keep = [self.make(f"freshness-read-{'b' * 32}.json", 60), self.make(f"sealed-sync-{'b' * 32}.json", 80000), self.make(f"sealed-sync-retry-20261201T010000Z-{'d' * 12}.json", 60),
                self.make(f"sealed-sync-{H}.json.bak", 90000), self.make(f"sealed-sync-retry-{'c' * 12}.json", 90000), self.make("sealed-sync-XYZ.json", 90000), self.make("freshness-watch.jsonl", 90000), self.make("sealed-refresh.log", 90000)]
        (self.cache / "sealed-sync-retry-markers").mkdir(); self.assertEqual(sw.sweep(self.root), (3, 3))
        self.assertFalse(any(p.exists() for p in old)); self.assertTrue(all(p.exists() for p in keep)); self.assertTrue((self.cache / "sealed-sync-retry-markers").is_dir())
        self.assertEqual(sw.sweep(Path(self.tmp.name) / "nowhere"), (0, 0))
        victim = Path(self.tmp.name) / "other" / "data" / "cache" / f"sealed-sync-{H}.json"; victim.parent.mkdir(parents=True); victim.write_text("{}"); os.utime(victim, (1, 1))
        sw.sweep(self.root); self.assertTrue(victim.exists())
        outside = Path(self.tmp.name) / "outside"; outside.mkdir(); ov = outside / f"sealed-sync-{H}.json"; ov.write_text("{}"); os.utime(ov, (1, 1))
        for lp in ("cache", "data"):
            root = Path(self.tmp.name) / f"R_{lp}"; (root / "data").mkdir(parents=True); link = root / "data" / "cache" if lp == "cache" else root / "data"
            if lp == "data": link.rmdir()
            target = outside if lp == "cache" else Path(self.tmp.name) / "outside_data"; victim2 = ov if lp == "cache" else target / "cache" / ov.name
            if lp == "data": (target / "cache").mkdir(parents=True); victim2.write_text("{}"); os.utime(victim2, (1, 1))
            if not (os.name == "nt" and subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True).returncode == 0):
                try: os.symlink(target, link, target_is_directory=True)
                except (OSError, NotImplementedError): self.skipTest("no junction or symlink right on this host")
            with self.assertRaises(ValueError): sw.sweep(root)
            self.assertTrue(victim2.exists())
        for p in keep: p.unlink()
        real = Path(self.tmp.name) / "V213Runtime"; mine = self.make(f"sealed-sync-{H}.json", 90000); cwd = os.getcwd()
        try: os.chdir(self.tmp.name); self.assertEqual(sw.sweep(Path("V213Runtime/data/../../V213Runtime")), (1, 0))
        finally: os.chdir(cwd)
        self.assertFalse(mine.exists()); self.assertTrue(real.exists())

class SealedRefreshLeaves(unittest.TestCase):
    def run_copy(self, shell, sync):
        with tempfile.TemporaryDirectory() as tmp:
            scripts = Path(tmp) / "scripts"; scripts.mkdir(); shutil.copy(T.SCRIPT, scripts / T.SCRIPT.name)
            for name, text in (("v213_operation_lock.ps1", T.LOCK_STUB), ("run_daily_data_refresh.ps1", "exit 0\n"), ("publish_sealed_snapshot.py", T.PUBLISH_OK), ("sync_sealed_snapshot_kv.py", sync)):
                (scripts / name).write_text(text, encoding="utf-8")
            done = subprocess.run([shell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(scripts / T.SCRIPT.name)], capture_output=True, timeout=180, env=T.run_env())
            return done.returncode, leftovers(Path(tmp))

    def test_zero_files_after_success_and_failures(self):
        if not (shells := T.shells()): self.skipTest("PowerShell not available")
        cases = {"success": (T.SYNC_OK, 0), "failed_not_retryable": (T.SYNC_FAIL, 3), "no_outcome_written": (T.sync_stub(5, write=False), 5), "garbage_outcome": (T.sync_stub(0, raw="{not json"), 1)}
        for sh in shells:
            for name, (sync, code) in cases.items(): self.assertEqual(self.run_copy(sh, sync), (code, []), (sh, name))

    def test_retryable_failure_keeps_exactly_its_outcome_for_the_retry_window(self):
        if not (shells := T.shells()): self.skipTest("PowerShell not available")
        sync = T.sync_stub(3, dict(T.FAILED_PUT, error_category="TRANSIENT_HTTP"))
        for sh in shells:
            rc, left = self.run_copy(sh, sync); self.assertEqual((rc, len(left)), (3, 1), sh)

class RefreshRunSweeps(unittest.TestCase):
    def test_every_production_refresh_run_sweeps_before_any_branch(self):
        text = (REPO / "scripts/run_production_sealed_refresh.ps1").read_text(encoding="utf-8"); i = text.index("sweep_cache_tmp.py")
        self.assertLess(text.index("$py = if ($env:PROJECT_PYTHON)"), i); self.assertLess(i, text.index("if ($V342SecOnly) {"))
        self.assertIn("--runtime-root $repo", text[i:i + 200])

if __name__ == "__main__": unittest.main()
