"""B36 cadence: offline fail-closed, fixed 3 normal + 2 approved recovery slots."""
from __future__ import annotations
from datetime import datetime,timedelta,timezone
from pathlib import Path
from unittest import TestCase
from tempfile import TemporaryDirectory
from concurrent.futures import ThreadPoolExecutor
import json,sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import v342_cadence as c
UTC=timezone.utc
def at(hour,minute=0,day=23):
 return datetime(2026,11,day,hour,minute,tzinfo=UTC)
class V342CadenceTests(TestCase):
 def test_math_exact(self):
  p=c.proof()
  self.assertEqual(p["objects_per_cycle"],16)
  self.assertEqual(p["retry_inclusive_puts_per_cycle"],48)
  self.assertEqual(p["ranking_max_attempts_day"],240)
  self.assertEqual(p["deterministic_partition_worst_case_daily"],840)
  self.assertEqual(p["headroom_margin"],110)
  self.assertEqual(p["unchanged_ranking_partition_limit"],400)
  self.assertEqual(p["unchanged_other_products_partition_limit"],600)
 def test_three_fixed_windows_and_duplicate(self):
  state=c.empty("2026-11-23")
  for h in c.UTC_SLOTS:
   decision,state=c.evaluate(state,at(h),"scheduled")
   self.assertEqual(decision,"ADMITTED_RESERVED")
   repeated,_=c.evaluate(state,at(h,1),"scheduled")
   self.assertEqual(repeated,"DUPLICATE_SCHEDULED_SLOT")
  self.assertEqual(state["reserved_tries"],144)
  denial,_=c.evaluate(state,at(8),"scheduled")
  self.assertEqual(denial,"OUTSIDE_PUBLICATION_WINDOW")
 def test_two_recovery_approved_only(self):
  state=c.empty("2026-11-23")
  self.assertEqual(c.evaluate(state,at(5),"recovery")[0],"SIGNED_RECOVERY_ALLOWANCE_REQUIRED")
  for _ in range(2):
   decision,state=c.evaluate(state,at(5),"recovery",signed_allowance=True)
   self.assertEqual(decision,"ADMITTED_RESERVED")
  self.assertEqual(c.evaluate(state,at(5),"recovery",signed_allowance=True)[0],"RECOVERY_DAILY_LIMIT")
  self.assertEqual(state["reserved_tries"],96)
 def test_full_five_slots_within_840_and_sixth_refused(self):
  state=c.empty("2026-11-23")
  for h in (1,9,17):
   _,state=c.evaluate(state,at(h),"scheduled")
  for _ in range(2):
   _,state=c.evaluate(state,at(11),"recovery",signed_allowance=True)
  self.assertEqual(state["reserved_tries"],240)
  self.assertEqual(state["reserved_tries"]+600,840)
  self.assertEqual(c.evaluate(state,at(11),"recovery",signed_allowance=True)[0],"RECOVERY_DAILY_LIMIT")
 def test_persistent_no_refund_and_rollover(self):
  with TemporaryDirectory() as tmp:
   ledger=Path(tmp)/"cadence.json"
   self.assertEqual(c.admit(ledger,at(1),"scheduled",commit=True)[0],"ADMITTED_RESERVED")
   self.assertEqual(c.admit(ledger,at(1),"scheduled",commit=True)[0],"DUPLICATE_SCHEDULED_SLOT")
   self.assertEqual(json.loads(ledger.read_text())["reserved_tries"],48)
   self.assertEqual(c.admit(ledger,at(1,day=24),"scheduled",commit=True)[0],"ADMITTED_RESERVED")
   self.assertEqual(json.loads(ledger.read_text())["utc_day"],"2026-11-24")
 def test_corrupt_or_future_state_fails_closed(self):
  with TemporaryDirectory() as tmp:
   ledger=Path(tmp)/"ledger.json"
   for raw in ("not-json",json.dumps({"schema":c.SCHEMA}),json.dumps({
     **c.empty("2026-11-23"),"reserved_tries":3}),json.dumps(c.empty("2026-11-24"))):
    ledger.write_text(raw)
    with self.assertRaises(c.CadenceDenied):c.admit(ledger,at(1),"scheduled",commit=True)
 def test_concurrent_admission_only_one_or_denied(self):
  with TemporaryDirectory() as tmp:
   ledger=Path(tmp)/"cadence.json"
   def claim(_):
    try:return c.admit(ledger,at(9),"scheduled",commit=True)[0]
    except OSError:return "LOCK_BUSY_FAIL_CLOSED"
   with ThreadPoolExecutor(max_workers=8) as pool:
    outcomes=list(pool.map(claim,range(12)))
   self.assertEqual(outcomes.count("ADMITTED_RESERVED"),1)
   self.assertEqual(json.loads(ledger.read_text())["reserved_tries"],48)
 def test_utc_window_and_naive_clock_reject(self):
  self.assertIsNone(c.slot(at(9,10)))
  self.assertEqual(c.slot(at(9,9)),9)
  with self.assertRaises(c.CadenceDenied):c.slot(datetime(2026,11,23,8))
