"""B37 SEC installed cycle runtime gates: synthetic offline only, no remote APIs."""
from __future__ import annotations
import sys,unittest
from datetime import datetime,timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import v342_cycle as cycle
import v342_cadence as cadence
ROOT=Path(__file__).resolve().parents[1]
class B37CycleRunnerTests(unittest.TestCase):
 def setUp(self):
  root=ROOT/"data/v342-offline-tests"
  root.mkdir(parents=True,exist_ok=True)
  self.sandbox=TemporaryDirectory(dir=root)
  self.addCleanup(self.sandbox.cleanup)
  self.root=Path(self.sandbox.name)
  self.stage=self.root/"stage"
  self.stage.mkdir()
  self.now=datetime(2026,11,23,1,1,tzinfo=timezone.utc)
  self.test_approval=self.root/"synthetic-not-signed.json"
 def patches(self,valid_allowance=True,valid_plan=True):
  stack=[]
  for target,value in [
   ("runtime_root",self.root),
   ("config",{}),
  ]:stack.append(patch.object(cycle,target,return_value=value))
  if valid_allowance:stack.append(patch.object(cycle,"verified_allowance",return_value=object()))
  if valid_plan:stack.append(patch.object(cycle,"valid_plan",return_value=({}, "synthetic",48)))
  return stack
 def run_with(self,patches,**kwargs):
  active=[]
  try:
   for p in patches:active.append(p.__enter__())
   return cycle.cycle(root=self.root,mode="scheduled",now=self.now,
      allowance=self.test_approval,**kwargs)
  finally:
   for p in reversed(patches):p.__exit__(None,None,None)
 def test_missing_signed_allowance_rejected_before_refresh_or_slot_write(self):
  def forbidden(_):raise AssertionError("SOURCE_STARTED_WITHOUT_ALLOWANCE")
  with self.assertRaises(cycle.CycleDenied):
   self.run_with(self.patches(valid_allowance=False),
                 refresh=forbidden,assemble=forbidden,syncer=lambda *_:None)
  self.assertFalse((self.root/"data/v342-publication/cadence-state.json").exists())
 def test_source_crash_spends_slot_irrevocably(self):
  def crash(_):raise RuntimeError("TEST_SYNTHETIC_SOURCE_CRASH")
  with self.assertRaisesRegex(RuntimeError,"TEST_SYNTHETIC_SOURCE_CRASH"):
   self.run_with(self.patches(),refresh=crash,
                 assemble=lambda _:self.stage,syncer=lambda *_:None)
  ledger=cadence.read_state(self.root/"data/v342-publication/cadence-state.json",self.now)
  self.assertEqual(ledger["reserved_tries"],48)
  response=self.run_with(self.patches(),
   refresh=lambda _:(_ for _ in ()).throw(AssertionError("DUPLICATE_REFRESH")),
   assemble=lambda _:self.stage,syncer=lambda *_:None)
  self.assertEqual(response["status"],"DUPLICATE_SCHEDULED_SLOT")
 def test_unconfirmed_pointer_consumes_slot_and_refuses_success(self):
  with self.assertRaises(cycle.CycleDenied):
   self.run_with(self.patches(),
    refresh=lambda _:None,assemble=lambda _:self.stage,
    syncer=lambda *_:{"status":"PUBLISHED_READBACK_CONFIRMED","pointer_state":"UNCONFIRMED"})
  ledger=cadence.read_state(self.root/"data/v342-publication/cadence-state.json",self.now)
  self.assertEqual(ledger["reserved_tries"],48)
 def test_retry_inclusive_plan_over_48_fail_closed(self):
  with patch.object(cycle,"valid_plan",return_value=({},"synthetic",49)):
   with self.assertRaises(cycle.CycleDenied):
    self.run_with(self.patches(valid_plan=False),
     refresh=lambda _:None,assemble=lambda _:self.stage,
     syncer=lambda *_:(_ for _ in ()).throw(AssertionError("OVER_CAP_REMOTE")))
  ledger=cadence.read_state(self.root/"data/v342-publication/cadence-state.json",self.now)
  self.assertEqual(ledger["reserved_tries"],48)
 def test_runtime_root_must_be_exact_installed_location(self):
  with self.assertRaises(cycle.CycleDenied):
   cycle.runtime_root(self.root)
class B51WorkerBindingTests(unittest.TestCase):
 """R01C-01: preserved live access mode and push flag are accepted; any other drift is denied."""
 def cfg(self,access="absent",push="absent",gate=True,**over):
  v={"V342_SEC_ONLY_MODE":"true","GENERAL_QA_ENABLED":"false","FREE_RELAY_ENABLED":"false"}
  if access!="absent":v["V213_LINE_ACCESS_MODE"]=access
  if push!="absent":v["V21_SCHEDULED_PUSH_ENABLED"]=push
  v.update(over)
  lines=['main = "src/v213/v342-production-worker.ts"','[vars]']+[k+" = "+repr(val).replace("'",'"') for k,val in v.items()]
  lines+=["","[[kv_namespaces]]","binding = \"PUBLIC_CACHE\"","id = \""+cycle.sync.NS+"\""]
  if gate:lines+=["","[[durable_objects.bindings]]","name = \"V213_FRIEND_QA_GATE\"","class_name = \"V213FriendQaGate\""]
  lines+=["","[triggers]","crons = [\"0 2 * * *\", \"0 10 * * *\", \"0 18 * * *\"]",""]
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
 def test_real_mismatches_still_denied(self):
  for text in (self.cfg("ALL_FRIENDS","false"),self.cfg("owner_only","yes"),
               self.cfg("owner_only","false",V342_SEC_ONLY_MODE="false"),
               self.cfg("all_friends","false",GENERAL_QA_ENABLED="true"),
               self.cfg("all_friends","false",FREE_RELAY_ENABLED="true")):
   with self.assertRaises(cycle.CycleDenied):self.check(text)
class B51FriendReserveTests(unittest.TestCase):
 """R01C-05: the publisher account cap leaves room for the Worker friend writes."""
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
 def test_friend_reserve_follows_deployed_worker_config(self):
  for mode,expected in (("all_friends",110),("owner_only",0),("absent",0)):
   with TemporaryDirectory() as d:
    root=Path(d);(root/"cloud").mkdir()
    text="[vars]"+chr(10)+("" if mode=="absent" else 'V213_LINE_ACCESS_MODE = "'+mode+'"'+chr(10))
    (root/"cloud/wrangler.v342.production.toml").write_text(text,encoding="utf-8")
    self.assertEqual(cycle.friend_reserve(root),expected)
  with TemporaryDirectory() as d:
   with self.assertRaises(cycle.CycleDenied):cycle.friend_reserve(Path(d))
 def test_actual_signed_sync_sets_reserve_before_original_sync(self):
  with TemporaryDirectory() as d:
   root=Path(d);(root/"cloud").mkdir()
   (root/"cloud/wrangler.v342.production.toml").write_text('[vars]'+chr(10)+'V213_LINE_ACCESS_MODE = "all_friends"'+chr(10),encoding="utf-8")
   seen={}
   def fake_main():
    seen["reserve"]=cycle.sync.ACTIVE_FRIEND_RESERVE
    out=Path(cycle.sys.argv[cycle.sys.argv.index("--outcome-path")+1])
    out.write_text('{"status":"SUCCEEDED","phase":"COMPLETE","pointer_state":"READBACK_CONFIRMED"}',encoding="utf-8")
    return 0
   old=cycle.sync.ACTIVE_FRIEND_RESERVE
   try:
    with patch.object(cycle.sync,"main",fake_main):
     cycle.actual_signed_sync(root,root,root/"a.json")
   finally:cycle.sync.ACTIVE_FRIEND_RESERVE=old
   self.assertEqual(seen["reserve"],110)
if __name__=="__main__":unittest.main()
