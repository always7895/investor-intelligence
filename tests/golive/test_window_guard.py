"""Guard sweep: window_unsafe_reason over all 1440 minutes."""
import os, subprocess, sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent)); import h_common as h
hourly = lambda m: m >= 50 or m <= 5
oracle_old = lambda m, hold_s: hourly(m) or (12 - (hold_s / 60 + 3)) <= m <= 27
oracle_v342 = lambda m, hold_s: hourly(m % 60) or any(s - 30 - hold_s / 60 <= m <= s + 30 for s in (60, 540, 1020))

class T(unittest.TestCase):
    def sweep(self, old, v342, oracle, hold):
        unsafe = []
        for m in range(1440):
            why = h.window_unsafe_reason(m, old, v342, "free", False, hold)
            self.assertEqual(why is not None, oracle(m), (m, why, old, v342, hold))
            if why: unsafe.append(m)
        return unsafe
    def test_old_writer_mode_all_1440_minutes(self):
        for hold in (0, 150, 330): self.assertEqual(len(self.sweep(True, False, lambda m: oracle_old(m % 60, hold), hold)), 24 * len([k for k in range(60) if oracle_old(k, hold)]))
        self.assertIsNotNone(h.window_unsafe_reason(12, True, False, "free", False, 150)); self.assertIsNone(h.window_unsafe_reason(28, True, False, "free", False, 150))
        self.assertIsNone(h.window_unsafe_reason(6, True, False, "free", False, 150)); self.assertIsNotNone(h.window_unsafe_reason(7, True, False, "free", False, 150))
    def test_v342_registered_mode_all_1440_minutes(self):
        for hold in (0, 150, 330): self.assertGreater(len(self.sweep(False, True, lambda m: oracle_v342(m, hold), hold)), 0)
        self.assertIsNotNone(h.window_unsafe_reason(60, False, True, "free", False, 150)); self.assertIsNone(h.window_unsafe_reason(130, False, True, "free", False, 150))
        self.assertIsNotNone(h.window_unsafe_reason(1020 - 33, False, True, "free", False, 330))
    def test_neither_mode_is_always_safe_except_mutex_and_clock(self):
        for m in range(1440): self.assertEqual(h.window_unsafe_reason(m, False, False, "free", False, 330), "hourly_task_start_window" if hourly(m % 60) else None, m)
        self.assertEqual(h.window_unsafe_reason(300, False, False, "held", False, 0), "production_operation_mutex_held")
        self.assertEqual(h.window_unsafe_reason(310, False, False, "free", True, 0), "user_V342_CLOCK_UTC_set")
        self.assertIsNone(h.window_unsafe_reason(310, False, False, "absent", False, 0))
        for m in (50, 55, 59, 0, 3, 5): self.assertEqual(h.window_unsafe_reason(600 + m, False, False, "free", False, 0), "hourly_task_start_window")
        for m in (6, 30, 49): self.assertIsNone(h.window_unsafe_reason(600 + m, False, False, "free", False, 0))
    def test_both_modes_union(self):
        for m in range(1440): self.assertEqual(h.window_unsafe_reason(m, True, True, "free", False, 150) is not None, oracle_old(m % 60, 150) or oracle_v342(m, 150))
    def test_mutex_state_reads_without_acquiring_across_processes(self):
        name = r"Local\IIHarness_test_window_guard_%d" % os.getpid()
        self.assertEqual(h.production_mutex_state(name), "absent")
        with h.HoldMutex(name) as m:
            self.assertTrue(m.owned)
            r = subprocess.run([sys.executable, "-I", "-B", "-c", "import sys;sys.path.insert(0,%r);import h_common as h;print(h.production_mutex_state(%r))" % (str(Path(__file__).resolve().parent), name)], capture_output=True, text=True)
            self.assertEqual(r.stdout.strip(), "held")
        self.assertIn(h.production_mutex_state(name), ("absent", "free"))

if __name__ == "__main__": unittest.main()
