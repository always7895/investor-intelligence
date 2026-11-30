"""A guard-induced SkipCase is recorded as a named SKIP (never PASS, never a crash). Run: python -I -B tests/golive/test_skipcase.py"""
import json, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_l1 as m


class T(unittest.TestCase):
    def test_guard_skip_is_recorded_and_main_survives(self):
        d = Path(tempfile.mkdtemp(prefix="sk-"))
        sb = d / "run-sk"

        def fake_case():
            m.guard_or_skip("unit", 150, 0)

        fake_case.__name__ = "c99_fake_guarded"
        m.CASES[:] = [fake_case]
        m.wait_window_safe = lambda *a, **k: (False, "old_writer_hourly_window")
        sys.argv = ["run_l1", "--package-zip", str(d / "x.zip"), "--sha", "0" * 64, "--sandbox", str(sb), "--force-time"]
        rc = m.main()
        res = json.loads((sb / "l1-results.json").read_text(encoding="utf-8"))
        self.assertEqual(rc, 0)
        self.assertEqual(res["summary"]["cases"], 1)
        self.assertTrue(any("c99_fake_guarded" in x and "old_writer_hourly_window" in x for x in res["summary"]["skipped"]), res["summary"]["skipped"])
        self.assertTrue(any(c["label"].startswith("SKIPPED:") for c in res["results"][0]["checks"]))


if __name__ == "__main__":
    unittest.main()
