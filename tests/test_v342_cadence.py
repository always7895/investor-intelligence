"""B36 cadence: offline fail-closed, fixed 3 normal + 2 approved recovery slots."""
from __future__ import annotations
from datetime import datetime, timezone
from pathlib import Path
from unittest import TestCase
from tempfile import TemporaryDirectory
from concurrent.futures import ThreadPoolExecutor
import json, sys
ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT / "scripts"))
import v342_cadence as c
UTC = timezone.utc; at = lambda hour, minute=0, day=23: datetime(2026, 11, day, hour, minute, tzinfo=UTC)
class V342CadenceTests(TestCase):
    def test_math_exact(self): p = c.proof(); self.assertEqual(p["objects_per_cycle"], 16); self.assertEqual(p["retry_inclusive_puts_per_cycle"], 102); self.assertEqual((p["ranking_puts_per_cycle"], p["market_option_blob_puts_per_cycle"], p["view_model_blob_puts_per_cycle"], p["market_puts_per_cycle"]), (48, 12, 15, 54)); self.assertEqual(p["put_ledger_cap"], 600); self.assertEqual(p["ranking_max_attempts_day"], 240); self.assertEqual(p["deterministic_partition_worst_case_daily"], 870); self.assertEqual(p["headroom_margin"], 80); self.assertEqual(p["unchanged_ranking_partition_limit"], 400); self.assertEqual((p["other_products_partition_limit"], p["other_products_partition_limit_original"]), (630, 600)); self.assertNotIn("unchanged_other_products_partition_limit", p); self.assertEqual(p["other_products_partition_limit_owner_approval"], "OWNER_APPROVED_D2_2026-12-01_600_TO_630"); cfg = json.loads((ROOT / "config/v342-publication-cadence.json").read_text(encoding="utf-8")); self.assertEqual((cfg["other_products_partition_limit"], cfg["original_market_identity_partition_limit"], cfg["other_products_partition_limit_owner_approval"]), (630, 600, p["other_products_partition_limit_owner_approval"])); self.assertEqual(sum(p["named_other_partitions_daily_worst"].values()), 630); self.assertEqual(set(p["named_other_partitions_daily_worst"]), {"options", "market_prices", "estimate_blobs", "identity_shards", "leopold_13f"}); self.assertLess(p["put_ledger_cap"], p["daily_target_ceiling"]); self.assertLessEqual(p["deterministic_partition_worst_case_daily"], 870)
    def test_offline_plan_states_that_the_other_partition_cap_changed(self): src = (ROOT / "scripts/v342_offline_publish_plan.py").read_text(encoding="utf-8"); self.assertIn('"original_partition_caps_unchanged":False', src); self.assertIn('"other_partition_cap":cadence.OTHER_PARTITIONS_WORST', src); self.assertIn('"other_partition_cap_owner_approval":cadence.OTHER_PARTITIONS_OWNER_APPROVAL', src); self.assertEqual((c.OTHER_PARTITIONS_WORST, c.MARGIN), (630, 80))
    def test_three_fixed_windows_and_duplicate(self):
        state = c.empty("2026-11-23")
        for h in c.UTC_SLOTS: decision, state = c.evaluate(state, at(h), "scheduled"); self.assertEqual(decision, "ADMITTED_RESERVED"); repeated, _ = c.evaluate(state, at(h, 1), "scheduled"); self.assertEqual(repeated, "DUPLICATE_SCHEDULED_SLOT")
        self.assertEqual(state["reserved_tries"], 3 * c.PUTS_PER_CYCLE); denial, _ = c.evaluate(state, at(8), "scheduled"); self.assertEqual(denial, "OUTSIDE_PUBLICATION_WINDOW")
    def test_two_recovery_approved_only(self):
        state = c.empty("2026-11-23"); self.assertEqual(c.evaluate(state, at(5), "recovery")[0], "SIGNED_RECOVERY_ALLOWANCE_REQUIRED")
        for _ in range(2): decision, state = c.evaluate(state, at(5), "recovery", signed_allowance=True); self.assertEqual(decision, "ADMITTED_RESERVED")
        self.assertEqual(c.evaluate(state, at(5), "recovery", signed_allowance=True)[0], "RECOVERY_DAILY_LIMIT"); self.assertEqual(state["reserved_tries"], 2 * c.PUTS_PER_CYCLE)
    def test_full_five_slots_within_870_and_sixth_refused(self):
        state = c.empty("2026-11-23")
        for h in (1, 9, 17): _, state = c.evaluate(state, at(h), "scheduled")
        for _ in range(2): _, state = c.evaluate(state, at(11), "recovery", signed_allowance=True)
        self.assertEqual(state["reserved_tries"], 5 * c.PUTS_PER_CYCLE); self.assertEqual(c.RANKING_WORST + c.OTHER_PARTITIONS_WORST, 870); self.assertEqual(c.evaluate(state, at(11), "recovery", signed_allowance=True)[0], "RECOVERY_DAILY_LIMIT")
    def test_persistent_no_refund_and_rollover(self):
        with TemporaryDirectory() as tmp: ledger = Path(tmp) / "cadence.json"; self.assertEqual(c.admit(ledger, at(1), "scheduled", commit=True)[0], "ADMITTED_RESERVED"); self.assertEqual(c.admit(ledger, at(1), "scheduled", commit=True)[0], "DUPLICATE_SCHEDULED_SLOT"); self.assertEqual(json.loads(ledger.read_text())["reserved_tries"], c.PUTS_PER_CYCLE); self.assertEqual(c.admit(ledger, at(1, day=24), "scheduled", commit=True)[0], "ADMITTED_RESERVED"); self.assertEqual(json.loads(ledger.read_text())["utc_day"], "2026-11-24")
    def test_single_constant_source_for_per_cycle_puts(self):
        self.assertEqual((c.RANKING_PUTS_PER_CYCLE, c.OPTION_PUTS_PER_CYCLE, c.VIEW_MODEL_PUTS_PER_CYCLE, c.PRICE_PUTS_PER_CYCLE, c.MARKET_PUTS_PER_CYCLE, c.PUTS_PER_CYCLE), (48, 12, 15, 27, 54, 102)); self.assertEqual(c.PUTS_PER_CYCLE, c.RANKING_PUTS_PER_CYCLE + c.MARKET_PUTS_PER_CYCLE); cfg = json.loads((ROOT / "config/v342-publication-cadence.json").read_text(encoding="utf-8")); self.assertEqual(cfg["retry_inclusive_puts_per_cycle"], c.PUTS_PER_CYCLE); self.assertEqual(cfg["utc_day_put_ledger_cap"], c.PUT_LEDGER_CAP); self.assertEqual(cfg["named_other_partitions_daily_worst"], c.NAMED_PARTITIONS_WORST); import v342_put_ledger as pl, v342_cycle as cy, v342_offline_publish_plan as plan_mod; self.assertEqual(pl.DAY_CAP, c.PUT_LEDGER_CAP); self.assertEqual(cy.MARKET_PUTS_MAX, c.MARKET_PUTS_PER_CYCLE); self.assertLessEqual(c.SCHEDULED_MAX * c.PUTS_PER_CYCLE, c.PUT_LEDGER_CAP)
        for source in ("scripts/v342_cycle.py", "scripts/v342_offline_publish_plan.py"): text = (ROOT / source).read_text(encoding="utf-8"); self.assertNotIn("4*cadence.RETRY_ATTEMPTS", text); self.assertNotIn("add at most 6", text)
    def test_same_day_state_from_v342_is_lifted_and_an_old_day_never_blocks(self):
        with TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "cadence.json"
            for old_per_slot in (48, 60, 66): ledger.write_text(json.dumps({**c.empty("2026-11-23"), "scheduled_slots": [1], "reserved_tries": old_per_slot}), encoding="utf-8"); self.assertEqual(c.read_state(ledger, at(9))["reserved_tries"], c.PUTS_PER_CYCLE)
            self.assertEqual(c.admit(ledger, at(9), "scheduled", commit=True)[0], "ADMITTED_RESERVED"); self.assertEqual(json.loads(ledger.read_text())["reserved_tries"], 2 * c.PUTS_PER_CYCLE); ledger.write_text(json.dumps({**c.empty("2026-11-22"), "scheduled_slots": [1, 9], "reserved_tries": 96}), encoding="utf-8"); self.assertEqual(c.read_state(ledger, at(1))["scheduled_slots"], []); ledger.write_text(json.dumps({**c.empty("2026-11-23"), "scheduled_slots": [1], "reserved_tries": 7}), encoding="utf-8")
            with self.assertRaises(c.CadenceDenied): c.read_state(ledger, at(9))
    def test_corrupt_or_future_state_fails_closed(self):
        with TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "ledger.json"
            for raw in ("not-json", json.dumps({"schema": c.SCHEMA}), json.dumps({**c.empty("2026-11-23"), "reserved_tries": 3}), json.dumps(c.empty("2026-11-24"))):
                ledger.write_text(raw)
                with self.assertRaises(c.CadenceDenied): c.admit(ledger, at(1), "scheduled", commit=True)
    def test_concurrent_admission_only_one_or_denied(self):
        with TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "cadence.json"
            def claim(_):
                try: return c.admit(ledger, at(9), "scheduled", commit=True)[0]
                except OSError: return "LOCK_BUSY_FAIL_CLOSED"
            with ThreadPoolExecutor(max_workers=8) as pool: outcomes = list(pool.map(claim, range(12)))
            self.assertEqual(outcomes.count("ADMITTED_RESERVED"), 1); self.assertEqual(json.loads(ledger.read_text())["reserved_tries"], c.PUTS_PER_CYCLE)
    def test_utc_window_and_naive_clock_reject(self):
        self.assertIsNone(c.slot(at(9, 10))); self.assertEqual(c.slot(at(9, 9)), 9)
        with self.assertRaises(c.CadenceDenied): c.slot(datetime(2026, 11, 23, 8))
if __name__ == "__main__": unittest.main()
