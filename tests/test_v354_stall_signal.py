"""v3.5.4 O3: the collector status output carries a STALE line when the SEC fill fails 3 runs in a row or the PIT record count stops growing for 6 h. Offline."""
from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import v345_collect as c  # noqa: E402

T0 = datetime(2026, 11, 30, 3, 20, tzinfo=timezone.utc)


class StallTests(unittest.TestCase):
    def test_counters(self):
        s = c.stall_next(None, T0, 11, 5598, False)
        self.assertEqual((s["failed_streak"], s["records"], s["records_since"]), (1, 5598, c._iso(T0)))
        s2 = c.stall_next(s, T0 + timedelta(hours=1), 0, 5598, True)    # a busy run keeps the streak and the unchanged-since time
        self.assertEqual((s2["failed_streak"], s2["records_since"]), (1, c._iso(T0)))
        s3 = c.stall_next(s2, T0 + timedelta(hours=2), 0, 5700, False)  # a clean run resets the streak, growth restarts the clock
        self.assertEqual((s3["failed_streak"], s3["records_since"]), (0, c._iso(T0 + timedelta(hours=2))))

    def write(self, root, stall, universe=11076):
        c.write_stamped_cache(root, "sec_companyfacts", {"universe_count": universe, "stall": stall}, now=T0)

    def test_stale_lines_and_offline_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(c.stale_lines(root, T0), [])                                          # no cache, no claim
            self.write(root, {"failed_streak": 2, "records": 100, "records_since": c._iso(T0 - timedelta(hours=5, minutes=59))})
            self.assertEqual(c.stale_lines(root, T0), [])
            self.write(root, {"failed_streak": 3, "records": 100, "records_since": c._iso(T0 - timedelta(hours=6))})
            lines = c.stale_lines(root, T0)
            self.assertEqual(len(lines), 2)
            self.assertTrue(all(x.startswith("STALE sec_companyfacts") for x in lines))
            self.write(root, {"failed_streak": 0, "records": 11076, "records_since": c._iso(T0 - timedelta(hours=48))})
            self.assertEqual(c.stale_lines(root, T0), [])                                          # fully covered: an unchanged count is normal
            self.write(root, {"failed_streak": 3, "records": 5, "records_since": c._iso(T0)})
            (root / "scripts").mkdir()
            (root / "scripts" / "v345_collect.py").write_text("", encoding="utf-8")
            out = io.StringIO()
            with redirect_stdout(out), mock.patch.object(c, "_utc_now", lambda: T0):   # injected clock: the 6 h line must not depend on the wall clock
                rc = c.main(["--runtime-root", str(root), "--collectors", "sec_companyfacts", "--offline-check"])
            doc = json.loads(out.getvalue())
            self.assertEqual((rc, len(doc["stale"])), (0, 1))


if __name__ == "__main__":
    unittest.main()
