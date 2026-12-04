"""c16 runs wrapper Contain (disables T and T-collect by design); it must re-enable both before c18 Verify. Run: python -I -B tests/golive/test_contain_restores_collector.py"""
import inspect, sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_l1 as m


class T(unittest.TestCase):
    def test_contain_case_reenables_collector(self):
        src = next(inspect.getsource(f) for f in m.CASES if "Contain" in inspect.getsource(f) and "ExpectContained" in inspect.getsource(f))
        self.assertIn("-collect' -ErrorAction SilentlyContinue){ Enable-ScheduledTask", src)


if __name__ == "__main__":
    unittest.main()
