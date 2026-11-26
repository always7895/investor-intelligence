"""Guard sweep: window_unsafe_reason over all 1440 minutes, both production modes, injected clock and task facts (no task is read)."""
import os, sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import h_common as h


def hourly(minute_in_hour):
    return minute_in_hour >= 50 or minute_in_hour <= 5


def oracle_old(minute_in_hour, hold_s):
    return hourly(minute_in_hour) or (12 - (hold_s / 60 + 3)) <= minute_in_hour <= 27


def oracle_v342(minute_of_day, hold_s):
    if hourly(minute_of_day % 60):
        return True
    for slot in (60, 540, 1020):
        if slot - 30 - hold_s / 60 <= minute_of_day <= slot + 30:
            return True
    return False


class T(unittest.TestCase):
    def sweep(self, old, v342, oracle, hold):
        unsafe = []
        for m in range(1440):
            why = h.window_unsafe_reason(m, old, v342, "free", False, hold)
            want = oracle(m)
            self.assertEqual(why is not None, want, (m, why, old, v342, hold))
            if why:
                unsafe.append(m)
        return unsafe

    def test_old_writer_mode_all_1440_minutes(self):
        for hold in (0, 150, 330):
            u = self.sweep(True, False, lambda m: oracle_old(m % 60, hold), hold)
            self.assertEqual(len(u), 24 * len([k for k in range(60) if oracle_old(k, hold)]))
        self.assertIsNotNone(h.window_unsafe_reason(12, True, False, "free", False, 150))
        self.assertIsNone(h.window_unsafe_reason(28, True, False, "free", False, 150))
        self.assertIsNone(h.window_unsafe_reason(6, True, False, "free", False, 150))     # 6 + 2.5 min hold + 3 min margin < 12
        self.assertIsNotNone(h.window_unsafe_reason(7, True, False, "free", False, 150))

    def test_v342_registered_mode_all_1440_minutes(self):
        for hold in (0, 150, 330):
            u = self.sweep(False, True, lambda m: oracle_v342(m, hold), hold)
            self.assertGreater(len(u), 0)
        self.assertIsNotNone(h.window_unsafe_reason(60, False, True, "free", False, 150))
        self.assertIsNone(h.window_unsafe_reason(130, False, True, "free", False, 150))
        self.assertIsNotNone(h.window_unsafe_reason(1020 - 33, False, True, "free", False, 330))   # 16:27 with a 5.5 min hold

    def test_neither_mode_is_always_safe_except_mutex_and_clock(self):
        for m in range(1440):
            why = h.window_unsafe_reason(m, False, False, "free", False, 330)
            self.assertEqual(why, "hourly_task_start_window" if hourly(m % 60) else None, m)
        self.assertEqual(h.window_unsafe_reason(300, False, False, "held", False, 0), "production_operation_mutex_held")
        self.assertEqual(h.window_unsafe_reason(310, False, False, "free", True, 0), "user_V342_CLOCK_UTC_set")
        self.assertIsNone(h.window_unsafe_reason(310, False, False, "absent", False, 0))
        for m in (50, 55, 59, 0, 3, 5):
            self.assertEqual(h.window_unsafe_reason(600 + m, False, False, "free", False, 0), "hourly_task_start_window")
        for m in (6, 30, 49):
            self.assertIsNone(h.window_unsafe_reason(600 + m, False, False, "free", False, 0))

    def test_both_modes_union(self):
        for m in range(1440):
            a = h.window_unsafe_reason(m, True, True, "free", False, 150) is not None
            self.assertEqual(a, oracle_old(m % 60, 150) or oracle_v342(m, 150))

    def test_mutex_state_reads_without_acquiring_across_processes(self):
        # R08-P2-3: a TEST-ONLY mutex name; the production-named mutex is never held by a unit test.
        import subprocess
        name = r"Local\IIHarness_test_window_guard_%d" % os.getpid()
        self.assertEqual(h.production_mutex_state(name), "absent")
        with h.HoldMutex(name) as m:
            self.assertTrue(m.owned)
            r = subprocess.run([sys.executable, "-I", "-B", "-c", "import sys;sys.path.insert(0,%r);import h_common as h;print(h.production_mutex_state(%r))" % (str(Path(__file__).resolve().parent), name)],
                               capture_output=True, text=True)
            self.assertEqual(r.stdout.strip(), "held")
        self.assertIn(h.production_mutex_state(name), ("absent", "free"))


if __name__ == "__main__":
    unittest.main()
