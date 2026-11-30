"""v3.5.6: per-CIK failure record and quarantine of persistent non-retryable sec_companyfacts failures. Offline."""
from __future__ import annotations

import sys
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import v345_collect as c  # noqa: E402

T0 = datetime(2026, 11, 30, 3, 20, tzinfo=timezone.utc)


def http(code):
    return urllib.error.HTTPError("https://x", code, "m", {}, None)


class QuarantineTests(unittest.TestCase):
    def test_reason_classes(self):
        self.assertEqual(c.fail_reason(http(410)), ("HTTP_410", False))
        for code in (403, 429, 500, 503):
            self.assertTrue(c.fail_reason(http(code))[1], code)
        self.assertEqual(c.fail_reason(TimeoutError()), ("TimeoutError", True))
        self.assertEqual(c.fail_reason(ValueError("SEC_PAYLOAD_TOO_LARGE")), ("ValueError", False))

    def test_non_retryable_quarantines_on_third_run(self):
        f = {}
        self.assertEqual([c.fail_record(f, "1", "HTTP_410", False, T0 + timedelta(days=d)) for d in range(3)], [False, False, True])
        self.assertEqual((f["1"]["count"], f["1"]["first"]), (3, T0.date().isoformat()))

    def test_retryable_and_changed_reason_never_quarantine(self):
        f = {}
        self.assertFalse(any(c.fail_record(f, "1", "HTTP_503", True, T0) for _ in range(5)))
        self.assertFalse(c.fail_record(f, "2", "HTTP_410", False, T0))
        c.fail_record(f, "2", "ValueError", False, T0)
        self.assertEqual(f["2"]["count"], 1)

    def test_cap(self):
        f = {}
        for i in range(c.PIT_FAIL_CAP + 20):
            c.fail_record(f, str(i), "HTTP_410", False, T0 + timedelta(seconds=i))
        self.assertEqual(len(f), c.PIT_FAIL_CAP)

    def test_transient_failures_keep_stall_behaviour(self):
        s = c.stall_next(None, T0, 3, 10, False)
        s = c.stall_next(s, T0, 3, 10, False)
        self.assertEqual(c.stall_next(s, T0, 3, 10, False)["failed_streak"], 3)
        self.assertEqual(c.stall_next(s, T0, 0, 10, False)["failed_streak"], 0)


if __name__ == "__main__":
    unittest.main()
