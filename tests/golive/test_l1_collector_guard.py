"""v3.5.4 O5: L1 start-minute guard and the sandbox-collector fetch detector. Run: python -I -B tests/golive/test_l1_collector_guard.py"""
import datetime as dt, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_l1 as m


class T(unittest.TestCase):
    def test_start_minute_guard(self):
        at = lambda minute: dt.datetime(2026, 11, 30, 5, minute, tzinfo=dt.timezone.utc)
        self.assertEqual([k for k in range(60) if m.start_time_refusal(at(k), False) is None], [20, 21, 22, 23, 24, 25])
        self.assertIsNone(m.start_time_refusal(at(40), True))

    def test_fetch_detector(self):
        with tempfile.TemporaryDirectory() as d:
            r = Path(d)
            (r / "data/cache/prices").mkdir(parents=True)
            (r / "data/cache/prices/latest.json").write_text("{}")
            self.assertEqual(m.collector_fetch_files(r), [])                      # seeded package data is not a fetch
            (r / "data/cache/sec_companyfacts/ciks").mkdir(parents=True)
            (r / "data/cache/sec_companyfacts/ciks/0000000001.json").write_text("{}")
            (r / "Cache/sec_pit").mkdir(parents=True)
            (r / "Cache/sec_pit/1.json").write_text("{}")
            self.assertEqual(m.collector_fetch_files(r), ["Cache/sec_pit/1.json", "data/cache/sec_companyfacts/ciks/0000000001.json"])


if __name__ == "__main__":
    unittest.main()
