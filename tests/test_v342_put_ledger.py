"""C2: UTC-day PUT ledger, enable file and the sync PUT gate (offline, no remote APIs)."""
from __future__ import annotations
import json,os,subprocess,sys,unittest
from datetime import datetime,timedelta,timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import ranking_write_policy as policy
import sync_sealed_snapshot_kv as sync
import v342_clock as clock
import v342_put_ledger as pl
NOW=datetime(2026,11,24,1,2,tzinfo=timezone.utc)
class LedgerBase(unittest.TestCase):
 def setUp(self):
  self.sandbox=TemporaryDirectory();self.addCleanup(self.sandbox.cleanup)
  self.root=Path(self.sandbox.name)/"V213Runtime"
  (self.root/"scripts").mkdir(parents=True)
  (self.root/"scripts/v342_put_ledger.py").write_text("#",encoding="utf-8")
  self.path=pl.ledger_path(self.root)
 def write(self,**over):
  doc={"schema":pl.LEDGER_SCHEMA,"utc_day":"2026-11-24","used":0,"cap":pl.DAY_CAP};doc.update(over)
  self.path.parent.mkdir(parents=True,exist_ok=True)
  self.path.write_text(json.dumps(doc),encoding="utf-8")
 def used(self):
  return json.loads(self.path.read_text(encoding="utf-8"))["used"]
class PutLedgerTests(LedgerBase):
 def test_state_is_a_sibling_of_the_runtime_root(self):
  self.assertEqual(pl.state_dir(self.root),self.root.parent/"V342State")
 def test_reserve_counts_each_put_and_persists(self):
  pl.init(self.path,NOW)
  for expected in (1,2,3):
   self.assertTrue(pl.reserve(self.path,NOW));self.assertEqual(self.used(),expected)
 def test_limit_minus_one_allows_exactly_one_more(self):
  self.assertEqual((pl.DAY_LIMIT,pl.DAY_CAP),(549,600))   # v3.5.4: enforced at 549, the file still carries cap 600
  self.write(used=pl.DAY_LIMIT-1)
  self.assertTrue(pl.reserve(self.path,NOW));self.assertEqual(self.used(),pl.DAY_LIMIT)
  self.assertFalse(pl.reserve(self.path,NOW));self.assertEqual(self.used(),pl.DAY_LIMIT)
 def test_limit_reached_refuses_without_change(self):
  self.write(used=pl.DAY_LIMIT)
  self.assertFalse(pl.reserve(self.path,NOW));self.assertEqual(self.used(),pl.DAY_LIMIT)
  self.write(used=pl.DAY_CAP)                              # a ledger already above the limit (from 3.5.3) stays valid and refuses
  self.assertFalse(pl.reserve(self.path,NOW));self.assertEqual(self.used(),pl.DAY_CAP)
 def test_legacy_cap_240_migrates_once_atomically_with_backup(self):
  old_raw=json.dumps({"schema":pl.LEDGER_SCHEMA,"utc_day":"2026-11-24","used":42,"cap":240},sort_keys=True,separators=(",",":"))
  self.path.parent.mkdir(parents=True,exist_ok=True)
  self.path.write_text(old_raw,encoding="utf-8")
  doc=pl.read(self.path,NOW)
  self.assertEqual((doc["used"],doc["cap"]),(42,pl.DAY_CAP))
  backup=self.path.with_name(f"{self.path.name}.cap-240.2026-11-24.bak")
  self.assertTrue(backup.is_file())
  self.assertEqual(backup.read_text(encoding="utf-8"),old_raw)
  disk=json.loads(self.path.read_text(encoding="utf-8"))
  self.assertEqual((disk["used"],disk["cap"]),(42,pl.DAY_CAP))
  # Second read/reserve does not overwrite the backup and continues counting from 42
  self.assertTrue(pl.reserve(self.path,NOW))
  self.assertEqual(self.used(),43)
  self.assertEqual(backup.read_text(encoding="utf-8"),old_raw)
 def test_legacy_cap_240_from_prior_day_migrates_and_rolls_to_zero(self):
  old_raw=json.dumps({"schema":pl.LEDGER_SCHEMA,"utc_day":"2026-11-23","used":180,"cap":240},sort_keys=True,separators=(",",":"))
  self.path.parent.mkdir(parents=True,exist_ok=True)
  self.path.write_text(old_raw,encoding="utf-8")
  doc=pl.read(self.path,NOW)
  self.assertEqual((doc["utc_day"],doc["used"],doc["cap"]),("2026-11-24",0,pl.DAY_CAP))
  self.assertTrue(self.path.with_name(f"{self.path.name}.cap-240.2026-11-23.bak").is_file())
  self.assertTrue(pl.reserve(self.path,NOW))
  self.assertEqual(self.used(),1)
 def test_legacy_cap_240_future_dated_still_refuses_without_migrating(self):
  old_raw=json.dumps({"schema":pl.LEDGER_SCHEMA,"utc_day":"2026-11-25","used":0,"cap":240},sort_keys=True,separators=(",",":"))
  self.path.parent.mkdir(parents=True,exist_ok=True)
  self.path.write_text(old_raw,encoding="utf-8")
  with self.assertRaisesRegex(pl.LedgerDenied,"PUT_LEDGER_CLOCK_REGRESSION"):pl.read(self.path,NOW)
  self.assertEqual(self.path.read_text(encoding="utf-8"),old_raw)
  self.assertFalse(list(self.path.parent.glob(self.path.name+".cap-*.bak")))
 def test_unknown_outcome_stays_counted_no_refund_api(self):
  pl.init(self.path,NOW);self.assertTrue(pl.reserve(self.path,NOW))
  self.assertFalse(any(hasattr(pl,n) for n in ("release","refund","unreserve")))
  self.assertEqual(self.used(),1)
 def test_missing_ledger_refuses_and_is_not_created(self):
  self.assertFalse(pl.reserve(self.path,NOW));self.assertFalse(self.path.exists())
  with self.assertRaisesRegex(pl.LedgerDenied,"PUT_LEDGER_MISSING"):pl.read(self.path,NOW)
 def test_corrupt_ledgers_refuse_and_stay_untouched(self):
  cases=['{"schema":','[]','{"schema":"V342_UTC_DAY_PUT_LEDGER_V1","utc_day":"2026-11-24","used":0,"cap":240,"x":1}',
   '{"schema":"V342_UTC_DAY_PUT_LEDGER_V1","utc_day":"2026-11-24","used":0,"cap":999}',
   '{"schema":"V342_UTC_DAY_PUT_LEDGER_V1","utc_day":"2026-11-24","used":-1,"cap":240}',
   '{"schema":"V342_UTC_DAY_PUT_LEDGER_V1","utc_day":"2026-11-24","used":true,"cap":240}',
   '{"schema":"V342_UTC_DAY_PUT_LEDGER_V1","utc_day":"2026-02-30","used":0,"cap":240}',
   '{"schema":"V342_UTC_DAY_PUT_LEDGER_V1","utc_day":"2026-11-24","used":1,"used":0,"cap":240}',
   '{"schema":"V342_UTC_DAY_PUT_LEDGER_V1","utc_day":"2026-11-24","used":241,"cap":240}',
   " "*2000]
  self.path.parent.mkdir(parents=True,exist_ok=True)
  for text in cases:
   self.path.write_text(text,encoding="utf-8")
   self.assertFalse(pl.reserve(self.path,NOW),text[:60])
   self.assertEqual(self.path.read_text(encoding="utf-8"),text)
 def test_future_dated_ledger_is_clock_regression_and_refuses(self):
  self.write(utc_day="2026-11-25",used=0)
  self.assertFalse(pl.reserve(self.path,NOW))
  with self.assertRaisesRegex(pl.LedgerDenied,"PUT_LEDGER_CLOCK_REGRESSION"):pl.read(self.path,NOW)
 def test_utc_rollover_resets_only_at_the_new_day(self):
  self.write(utc_day="2026-11-24",used=pl.DAY_CAP)
  self.assertFalse(pl.reserve(self.path,NOW))
  nxt=datetime(2026,11,25,0,0,1,tzinfo=timezone.utc)
  self.assertTrue(pl.reserve(self.path,nxt))
  doc=json.loads(self.path.read_text(encoding="utf-8"))
  self.assertEqual((doc["utc_day"],doc["used"]),("2026-11-25",1))
  self.assertFalse(pl.reserve(self.path,NOW))      # a clock going back is refused, not a reset
  self.assertEqual(self.used(),1)
 def test_a_symlinked_ledger_path_is_refused(self):
  target=Path(self.sandbox.name)/"elsewhere.json";target.write_text("x",encoding="utf-8")
  self.path.parent.mkdir(parents=True,exist_ok=True)
  try:os.symlink(str(target),str(self.path))
  except (OSError,NotImplementedError):self.skipTest("symlink unavailable")
  self.assertFalse(pl.reserve(self.path,NOW))
class InstallDayInitTests(LedgerBase):
 def test_init_creates_install_day_ledger_once(self):
  self.assertEqual(pl.init(self.path,NOW),"CREATED");self.assertEqual(self.used(),0)
  self.assertTrue(pl.reserve(self.path,NOW))
  self.assertEqual(pl.init(self.path,NOW),"EXISTS");self.assertEqual(self.used(),1)
 def test_reinstall_rollback_and_uninstall_never_reset_the_current_day(self):
  pl.init(self.path,NOW)
  for _ in range(7):pl.reserve(self.path,NOW)
  # reinstall/rollback swap the runtime root; V342State is outside it.
  import shutil
  shutil.rmtree(self.root);(self.root/"scripts").mkdir(parents=True)
  (self.root/"scripts/v342_put_ledger.py").write_text("#",encoding="utf-8")
  self.assertEqual(pl.init(self.path,NOW),"EXISTS");self.assertEqual(self.used(),7)
  pl.disable(self.root)                                  # uninstall/contain only removes the enable file
  self.assertEqual(self.used(),7)
 def test_init_never_overwrites_an_invalid_or_future_ledger(self):
  self.path.parent.mkdir(parents=True,exist_ok=True);self.path.write_text("garbage",encoding="utf-8")
  with self.assertRaises(pl.LedgerDenied):pl.init(self.path,NOW)
  self.assertEqual(self.path.read_text(encoding="utf-8"),"garbage")
  self.write(utc_day="2026-11-25")
  with self.assertRaises(pl.LedgerDenied):pl.init(self.path,NOW)
 def test_recreated_ledger_is_seeded_with_todays_cadence_tries(self):
  cadence_file=self.root/"data/v342-publication/cadence-state.json"
  cadence_file.parent.mkdir(parents=True)
  cadence_file.write_text(json.dumps({"schema":"V342_SEC_CADENCE_V1","utc_day":"2026-11-24","scheduled_slots":[1],
   "recovery_count":0,"reserved_tries":93},sort_keys=True,separators=(",",":")),encoding="utf-8")   # a v3.5.0.x same-day state is lifted to the per-cycle figure (v3.5.8: 102)
  self.assertEqual(pl.cadence_seed(self.root,NOW),102)
  with patch.dict(os.environ,{clock.ENV:"2026-11-24T01:02:00Z"}):
   self.path.unlink(missing_ok=True)
   self.assertEqual(pl.main(["init","--runtime-root",str(self.root)]),0)
   self.assertEqual(self.used(),102)
 def test_cli_enable_requires_a_ledger_and_status_reports(self):
  with patch.dict(os.environ,{clock.ENV:"2026-11-24T01:02:00Z"}):
   self.assertEqual(pl.main(["enable","--runtime-root",str(self.root)]),1)
   self.assertFalse(pl.enabled(self.root))
   self.assertEqual(pl.main(["init","--runtime-root",str(self.root)]),0)
   self.assertEqual(pl.main(["enable","--runtime-root",str(self.root)]),0)
   self.assertTrue(pl.enabled(self.root))
   self.assertEqual(pl.main(["status","--runtime-root",str(self.root)]),0)
   self.assertEqual(pl.main(["disable","--runtime-root",str(self.root)]),0)
   self.assertFalse(pl.enabled(self.root))
   self.assertEqual(pl.main(["disable","--runtime-root",str(self.root)]),0)
 def test_enable_file_is_bound_to_its_runtime_root(self):
  pl.init(self.path,NOW);pl.enable(self.root,NOW)
  other=Path(self.sandbox.name)/"Other"/"V213Runtime"
  other.mkdir(parents=True)
  self.assertTrue(pl.enabled(self.root));self.assertFalse(pl.enabled(other))
  pl.enable_path(self.root).write_text('{"schema":"V342_PUBLICATION_ENABLE_V1"}',encoding="utf-8")
  self.assertFalse(pl.enabled(self.root))
class ClockSeamTests(unittest.TestCase):
 def test_override_is_exact_and_malformed_values_are_refused(self):
  with patch.dict(os.environ,{clock.ENV:"2026-11-24T01:02:03Z"}):
   self.assertEqual(clock.now(),datetime(2026,11,24,1,2,3,tzinfo=timezone.utc))
  for bad in ("2026-11-24","2026-11-24T01:02:03+00:00","","now"):
   with patch.dict(os.environ,{clock.ENV:bad}):
    with self.assertRaises(ValueError):clock.now()
  os.environ.pop(clock.ENV,None)
  self.assertLess(abs((clock.now()-datetime.now(timezone.utc)).total_seconds()),5)
class SyncPutGateTests(LedgerBase):
 """The real _run_cli PUT branch with a fake wrangler process."""
 def setUp(self):
  super().setUp()
  pl.init(self.path,NOW);pl.enable(self.root,NOW)
  self.budget=policy.PublicationWriteBudget(Path(self.sandbox.name)/"budget"/"ranking-kv-write-budget.json")
  self.launches=[]
  self.gate=pl.PutGate(self.root,lambda:NOW)
  def fake_run(cmd,**kw):
   self.launches.append(cmd);return subprocess.CompletedProcess(cmd,0,"","")
  self.patches=[patch.object(sync,"_cli_command",return_value=["node","wrangler"]),
   patch.object(sync.subprocess,"run",fake_run),
   patch.object(sync,"ACTIVE_PUT_GATE",self.gate),
   patch.object(sync,"ACTIVE_APPROVED_ALLOWANCE",None),
   patch.object(sync,"ACTIVE_WRITE_BUDGET",self.budget)]
  for p in self.patches:p.start()
  self.addCleanup(lambda:[p.stop() for p in self.patches])
 def reservation(self,count=48):
  r=policy.PublicationWriteReservation(self.budget,{"ranking":count})
  self.assertTrue(r.authorize(NOW));return r
 def put(self):
  return sync._run_cli(["kv","key","put","k","--path","p","--namespace-id","n","--remote"])
 def test_every_put_reserves_before_launch(self):
  with patch.object(sync,"ACTIVE_WRITE_RESERVATION",self.reservation()):
   self.put();self.put()
  self.assertEqual(len(self.launches),2);self.assertEqual(self.used(),2)
 def test_reads_are_not_counted(self):
  with patch.object(sync,"ACTIVE_WRITE_RESERVATION",self.reservation()):
   sync._run_cli(["kv","key","get","k","--namespace-id","n","--remote"])
  self.assertEqual(self.used(),0);self.assertEqual(len(self.launches),1)
 def test_unknown_outcome_counts_as_used(self):
  def boom(cmd,**kw):raise subprocess.TimeoutExpired(cmd,300)
  with patch.object(sync,"ACTIVE_WRITE_RESERVATION",self.reservation()),patch.object(sync.subprocess,"run",boom):
   with self.assertRaises(subprocess.TimeoutExpired):self.put()
  self.assertEqual(self.used(),1)
 def test_limit_minus_one_then_limit_stops_with_no_launch(self):
  self.write(used=pl.DAY_LIMIT-1)
  with patch.object(sync,"ACTIVE_WRITE_RESERVATION",self.reservation()):
   self.put();self.assertEqual(len(self.launches),1)
   with self.assertRaises(sync.WriteBudgetUnavailable):self.put()
  self.assertEqual(len(self.launches),1);self.assertEqual(self.used(),pl.DAY_LIMIT)
 def test_missing_enable_file_stops_with_no_launch(self):
  pl.disable(self.root)
  with patch.object(sync,"ACTIVE_WRITE_RESERVATION",self.reservation()):
   with self.assertRaises(sync.WriteBudgetUnavailable):self.put()
  self.assertEqual(self.launches,[]);self.assertEqual(self.used(),0)
 def test_corrupt_or_missing_ledger_stops_with_no_launch(self):
  self.path.write_text("{bad",encoding="utf-8")
  with patch.object(sync,"ACTIVE_WRITE_RESERVATION",self.reservation()):
   with self.assertRaises(sync.WriteBudgetUnavailable):self.put()
  self.path.unlink()
  with patch.object(sync,"ACTIVE_WRITE_RESERVATION",self.reservation()):
   with self.assertRaises(sync.WriteBudgetUnavailable):self.put()
  self.assertEqual(self.launches,[])
 def test_partition_caps_still_apply_on_top_of_the_ledger(self):
  r=policy.PublicationWriteReservation(self.budget,{"ranking":1});self.assertTrue(r.authorize(NOW))
  with patch.object(sync,"ACTIVE_WRITE_RESERVATION",r):
   self.put()
   with self.assertRaises(sync.WriteBudgetUnavailable):self.put()
  self.assertEqual(len(self.launches),1)
 def test_no_reservation_means_no_put(self):
  with patch.object(sync,"ACTIVE_WRITE_RESERVATION",None):
   with self.assertRaises(sync.WriteBudgetUnavailable):self.put()
  self.assertEqual(self.launches,[])
 def test_without_gate_or_allowance_a_put_is_still_refused(self):
  with patch.object(sync,"ACTIVE_PUT_GATE",None),patch.object(sync,"ACTIVE_WRITE_RESERVATION",self.reservation()):
   with self.assertRaisesRegex(sync.WriteBudgetUnavailable,"G2_950_SIGNED_COUNTER_REQUIRED"):self.put()
  self.assertEqual(self.launches,[])
 def test_the_gate_cannot_be_set_from_the_cli(self):
  import inspect
  self.assertNotIn("ACTIVE_PUT_GATE",inspect.getsource(sync.main))
if __name__=="__main__":unittest.main()
