"""B37 SEC installed cycle runtime gates: synthetic offline only, no remote APIs.

C2: scheduled publication has no signed allowance. Tests patch module functions
(real_refresh/real_assemble/valid_plan/actual_sync); production has no injection
parameters.
"""
from __future__ import annotations
import sys,unittest
from datetime import datetime,timedelta,timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import v342_cycle as cycle
import v342_cadence as cadence
import v342_put_ledger as pl
ROOT=Path(__file__).resolve().parents[1]
class C2CycleRunnerTests(unittest.TestCase):
 def setUp(self):
  self.sandbox=TemporaryDirectory()
  self.addCleanup(self.sandbox.cleanup)
  base=Path(self.sandbox.name)
  self.root=base/"V213Runtime"
  (self.root/"scripts").mkdir(parents=True)
  (self.root/"scripts/v342_put_ledger.py").write_text("#",encoding="utf-8")
  self.stage=self.root/"stage"
  self.stage.mkdir()
  self.now=datetime(2026,11,23,1,1,tzinfo=timezone.utc)
  self.cadence=self.root/"data/v342-publication/cadence-state.json"
  self.calls=[]
 def ready(self,enable=True,init=True):
  if init:pl.init(pl.ledger_path(self.root),self.now)
  if enable:pl.enable(self.root,self.now)
 def run_cycle(self,mode="scheduled",sync=None,clock_values=None,plan=48):
  def refresh(_):self.calls.append("refresh")
  def assemble(_):self.calls.append("assemble");return self.stage
  def fake_sync(root,run):
   self.calls.append("sync")
   return {"status":"PUBLISHED_READBACK_CONFIRMED","pointer_state":"READBACK_CONFIRMED","real_sync":True}
  patches=[patch.object(cycle,"runtime_root",return_value=self.root),patch.object(cycle,"config",return_value={}),
   patch.object(cycle,"real_refresh",refresh),patch.object(cycle,"real_options",lambda _,**kw:False),patch.object(cycle,"real_macro",lambda _,**kw:False),patch.object(cycle,"real_assemble",assemble),
   patch.object(cycle,"valid_plan",return_value=({},"synthetic",plan)),
   patch.object(cycle,"actual_sync",sync or fake_sync)]
  patches.append(patch.object(cycle.clock,"now",side_effect=clock_values) if clock_values is not None
                 else patch.object(cycle.clock,"now",return_value=self.now))
  for p in patches:p.start()
  self.addCleanup(lambda:[p.stop() for p in patches])
  return cycle.cycle(root=self.root,mode=mode,now=self.now)
 def reserved(self):
  return cadence.read_state(self.cadence,self.now)["reserved_tries"]
 def test_normal_scheduled_publish_without_allowance(self):
  self.ready()
  response=self.run_cycle()
  self.assertEqual(response["status"],"PUBLISHED_READBACK_CONFIRMED")
  self.assertTrue(response["publication_attempted"])
  self.assertEqual(self.calls,["refresh","assemble","sync"])
  self.assertEqual(self.reserved(),cadence.PUTS_PER_CYCLE)
 def test_missing_enable_file_means_zero_work_and_no_slot_spent(self):
  self.ready(enable=False)
  with self.assertRaisesRegex(cycle.CycleDenied,"V342_PUBLICATION_NOT_ENABLED"):self.run_cycle()
  self.assertEqual(self.calls,[]);self.assertFalse(self.cadence.exists())
 def test_enable_file_deleted_after_install_contains(self):
  self.ready();pl.disable(self.root)
  with self.assertRaisesRegex(cycle.CycleDenied,"V342_PUBLICATION_NOT_ENABLED"):self.run_cycle()
  self.assertEqual(self.calls,[])
 def test_missing_ledger_stops_before_any_work_and_is_never_created_by_a_run(self):
  self.ready(enable=False,init=False)
  pl.state_dir(self.root).mkdir(parents=True,exist_ok=True)
  pl.enable_path(self.root).write_text(
   '{"runtime_root_sha256":"'+pl._root_digest(self.root)+'","schema":"V342_PUBLICATION_ENABLE_V1"}',encoding="utf-8")
  self.assertTrue(pl.enabled(self.root))
  with self.assertRaisesRegex(cycle.CycleDenied,"V342_PUT_LEDGER_UNAVAILABLE"):self.run_cycle()
  self.assertEqual(self.calls,[]);self.assertFalse(self.cadence.exists())
  self.assertFalse(pl.ledger_path(self.root).exists())
 def test_corrupt_ledger_stops_before_any_work(self):
  self.ready();pl.ledger_path(self.root).write_text("{broken",encoding="utf-8")
  with self.assertRaisesRegex(cycle.CycleDenied,"V342_PUT_LEDGER_UNAVAILABLE"):self.run_cycle()
  self.assertEqual(self.calls,[]);self.assertFalse(self.cadence.exists())
 def test_recovery_mode_refused_with_clear_code(self):
  self.ready()
  with self.assertRaisesRegex(cycle.CycleDenied,"V342_RECOVERY_DISABLED"):self.run_cycle(mode="recovery")
  self.assertEqual(self.calls,[]);self.assertFalse(self.cadence.exists())
 def test_cli_prints_the_fixed_code_for_a_refusal(self):
  import io,contextlib
  err=io.StringIO()
  with patch.object(cycle,"runtime_root",return_value=self.root),patch.object(cycle,"verify_worker_binding"),\
       patch.object(cycle,"config",return_value={}),patch.object(cycle.clock,"now",return_value=self.now),\
       contextlib.redirect_stderr(err):
   self.assertEqual(cycle.main(["--runtime-root",str(self.root),"--mode","recovery"]),1)
  self.assertEqual(err.getvalue().strip(),"V342_SCHEDULED_CYCLE_FAILED code=V342_RECOVERY_DISABLED")
 def test_outside_slot_window_is_a_skip_even_when_not_enabled(self):
  self.now=datetime(2026,11,23,5,30,tzinfo=timezone.utc)
  response=self.run_cycle()
  self.assertEqual(response["status"],"OUTSIDE_PUBLICATION_WINDOW");self.assertEqual(response["kv_puts"],0)
 def test_source_crash_spends_slot_irrevocably(self):
  self.ready()
  with patch.object(cycle,"runtime_root",return_value=self.root),patch.object(cycle,"config",return_value={}),\
       patch.object(cycle,"real_refresh",side_effect=RuntimeError("TEST_SYNTHETIC_SOURCE_CRASH")):
   with self.assertRaisesRegex(RuntimeError,"TEST_SYNTHETIC_SOURCE_CRASH"):
    cycle.cycle(root=self.root,now=self.now)
  self.assertEqual(self.reserved(),cadence.PUTS_PER_CYCLE)
  self.assertEqual(self.run_cycle()["status"],"DUPLICATE_SCHEDULED_SLOT")
  self.assertEqual(self.calls,[])
 def test_unconfirmed_pointer_consumes_slot_and_refuses_success(self):
  self.ready()
  with self.assertRaises(cycle.CycleDenied):
   self.run_cycle(sync=lambda *_:{"status":"PUBLISHED_READBACK_CONFIRMED","pointer_state":"UNCONFIRMED"})
  self.assertEqual(self.reserved(),cadence.PUTS_PER_CYCLE)
 def test_retry_inclusive_plan_over_48_fail_closed(self):
  self.ready()
  def forbidden(*_):raise AssertionError("OVER_CAP_REMOTE")
  with self.assertRaisesRegex(cycle.CycleDenied,"V342_PLAN_OVER_CADENCE_PER_CYCLE"):
   self.run_cycle(plan=49,sync=forbidden)
  self.assertEqual(self.reserved(),cadence.PUTS_PER_CYCLE)
 def test_utc_rollover_between_slot_and_put_is_refused(self):
  self.ready()
  def forbidden(*_):raise AssertionError("PUT_AFTER_ROLLOVER")
  later=self.now+timedelta(days=1)
  with self.assertRaisesRegex(cycle.CycleDenied,"V342_SLOT_DAY_CHANGED"):
   self.run_cycle(sync=forbidden,clock_values=[later])
 def test_runtime_root_must_be_exact_installed_location(self):
  with self.assertRaises(cycle.CycleDenied):
   cycle.runtime_root(self.root)
 def test_no_production_injection_parameters_and_no_allowance_plumbing(self):
  import inspect
  self.assertEqual(list(inspect.signature(cycle.cycle).parameters),["root","mode","now"])
  for name in ("verified_allowance","allowance_file","friend_reserve","actual_signed_sync"):
   self.assertFalse(hasattr(cycle,name),name)
class B51WorkerBindingTests(unittest.TestCase):
 """R01C-01: preserved live access mode and push flag are accepted; any other drift is denied."""
 def cfg(self,access="absent",push="absent",gate=True,crons=("0 2 * * *","0 10 * * *","0 18 * * *"),**over):
  v={"V342_SEC_ONLY_MODE":"true","GENERAL_QA_ENABLED":"false","FREE_RELAY_ENABLED":"false"}
  if access!="absent":v["V213_LINE_ACCESS_MODE"]=access
  if push!="absent":v["V21_SCHEDULED_PUSH_ENABLED"]=push
  v.update(over)
  lines=['main = "src/v213/v342-production-worker.ts"','[vars]']+[k+" = "+repr(val).replace("'",'"') for k,val in v.items()]
  lines+=["","[[kv_namespaces]]","binding = \"PUBLIC_CACHE\"","id = \""+cycle.sync.NS+"\""]
  if gate:lines+=["","[[durable_objects.bindings]]","name = \"V213_FRIEND_QA_GATE\"","class_name = \"V213FriendQaGate\""]
  lines+=["","[triggers]","crons = ["+", ".join('"'+c+'"' for c in crons)+"]",""]
  return chr(10).join(lines)
 def check(self,text):
  with TemporaryDirectory() as d:
   root=Path(d);(root/"cloud").mkdir()
   (root/"cloud/wrangler.v342.production.toml").write_text(text,encoding="utf-8")
   cycle.verify_worker_binding(root)
 def test_owner_only_with_each_push_state_accepted(self):
  for push in ("absent","true","false"):self.check(self.cfg("owner_only",push))
 def test_all_friends_with_friend_gate_accepted_for_each_push_state(self):
  for push in ("absent","true","false"):self.check(self.cfg("all_friends",push))
 def test_absent_access_mode_and_absent_push_accepted(self):
  self.check(self.cfg("absent","absent",gate=False))
 def test_all_friends_without_friend_gate_denied(self):
  with self.assertRaises(cycle.CycleDenied):self.check(self.cfg("all_friends","false",gate=False))
 def test_heartbeat_cron_accepted_and_three_cron_rollback_valid(self):
  three=("0 2 * * *","0 10 * * *","0 18 * * *")
  self.check(self.cfg("owner_only","true",crons=three+("40 * * * *",)))
  self.check(self.cfg("owner_only","true",crons=three))
  for bad in (three+("41 * * * *",),three+("40 * * * *","40 * * * *"),("40 * * * *",)+three,three[:2]+("40 * * * *",)):
   with self.assertRaises(cycle.CycleDenied):self.check(self.cfg("owner_only","true",crons=bad))
 def test_real_mismatches_still_denied(self):
  for text in (self.cfg("ALL_FRIENDS","false"),self.cfg("owner_only","yes"),
               self.cfg("owner_only","false",V342_SEC_ONLY_MODE="false"),
               self.cfg("all_friends","false",GENERAL_QA_ENABLED="true"),
               self.cfg("all_friends","false",FREE_RELAY_ENABLED="true")):
   with self.assertRaises(cycle.CycleDenied):self.check(text)
class B51FriendReserveTests(unittest.TestCase):
 """R01C-05: the legacy signed AccountPutCap still honours the friend reserve (module unchanged)."""
 def test_reserve_shrinks_signed_account_cap_and_stops_closed(self):
  from ranking_write_policy import AccountPutCap
  now=datetime(2026,11,24,1,0,tzinfo=timezone.utc)
  with TemporaryDirectory() as d:
   cap=AccountPutCap(Path(d)/"cap.json",reserve=AccountPutCap.FRIEND_RESERVE_PUTS)
   self.assertEqual(cap.limit,840)
   self.assertFalse(cap.claim(841,now))
  with TemporaryDirectory() as d:
   cap=AccountPutCap(Path(d)/"cap.json",reserve=AccountPutCap.FRIEND_RESERVE_PUTS)
   self.assertTrue(cap.claim(838,now));self.assertTrue(cap.claim(838,now))
   self.assertFalse(cap.claim(838,now))
  with TemporaryDirectory() as d:
   cap=AccountPutCap(Path(d)/"cap.json")
   self.assertEqual(cap.limit,950)
   self.assertTrue(cap.claim(949,now));self.assertFalse(cap.claim(949,now))
 def test_reserve_value_must_be_valid(self):
  from ranking_write_policy import AccountPutCap
  for bad in (-1,951,True,1.5,"110"):
   with self.assertRaises(ValueError):AccountPutCap(Path("x"),reserve=bad)
if __name__=="__main__":unittest.main()
