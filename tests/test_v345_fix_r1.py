"""T02 FIX R1 tests: rollback readability, cadence, Worker rollback gate, slot overlap, SEC lock, external Cache, config drift."""
from __future__ import annotations
import io, json, os, re, subprocess, sys, tempfile, threading, time, unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT / "scripts", ROOT / "tools/golive"): sys.path.insert(0, str(p))
import ranking_write_policy as policy, v342_cadence as cadence, v342_cycle as cycle, v342_put_ledger as pl, v342_rollback_state as rb, v345_collect as offslot, v345_sec_lock as sec_lock  # noqa: E402

PS1, RUNBOOK = (ROOT / "tools/golive/v342.ps1").read_text(encoding="utf-8"), (ROOT / "RUNBOOK.md").read_text(encoding="utf-8")
NOW, DAY = datetime(2026, 11, 28, 1, 2, tzinfo=timezone.utc), "2026-11-28"
V344_LAZY_RE = re.compile(r"^v213:(?:identity:v2:(?:sym:[A-Z0-9_]|name:(?:1[0-5]|[0-9])|tok:[0-7])|quotes:v1|options:v2:s[12]|options:v[12]|options-coverage:v1|bottleneck-top20:v3|revenue-guidance-binding:v1|prices:v1:(?:US|TAIWAN|SWEDEN|EUROPE|JAPAN|KOREA|UK|HK))$")
class V344LedgerDenied(ValueError): pass

def v344_load(path: Path, now: datetime) -> dict:
    try: raw = path.open("rb").read(1025)
    except FileNotFoundError: raise V344LedgerDenied("PUT_LEDGER_MISSING") from None
    if len(raw) > 1024: raise V344LedgerDenied("PUT_LEDGER_INVALID")
    def pairs(items):
        out = {}
        for k, v in items:
            if k in out: raise V344LedgerDenied("PUT_LEDGER_INVALID")
            out[k] = v
        return out
    try:
        doc = json.loads(raw.decode("utf-8"), object_pairs_hook=pairs)
        if not isinstance(doc, dict) or set(doc) != {"schema", "utc_day", "used", "cap"} or doc["schema"] != "V342_UTC_DAY_PUT_LEDGER_V1" or not isinstance(doc["utc_day"], str) or type(doc["used"]) is not int or type(doc["cap"]) is not int or doc["cap"] != 240 or not 0 <= doc["used"] <= 240: raise ValueError()
        if datetime.strptime(doc["utc_day"], "%Y-%m-%d").strftime("%Y-%m-%d") != doc["utc_day"]: raise ValueError()
    except (ValueError, TypeError, UnicodeError): raise V344LedgerDenied("PUT_LEDGER_INVALID") from None
    today = now.astimezone(timezone.utc).strftime("%Y-%m-%d")
    if doc["utc_day"] > today: raise V344LedgerDenied("PUT_LEDGER_CLOCK_REGRESSION")
    return {"schema": "V342_UTC_DAY_PUT_LEDGER_V1", "utc_day": today, "used": 0, "cap": 240} if doc["utc_day"] < today else doc

def v344_cadence_ok(path: Path, now: datetime) -> bool:
    today = now.astimezone(timezone.utc).strftime("%Y-%m-%d")
    try:
        x = json.loads(path.read_text(encoding="utf-8"))
        assert isinstance(x, dict) and set(x) == {"schema", "utc_day", "scheduled_slots", "recovery_count", "reserved_tries"} and x["schema"] == "V342_SEC_CADENCE_V1" and isinstance(x["utc_day"], str) and x["utc_day"] <= today
        assert all(type(i) == int and i in (1, 9, 17) for i in x["scheduled_slots"]) and type(x["recovery_count"]) == int and 0 <= x["recovery_count"] <= 2
        if x["utc_day"] == today:
            spent = len(x["scheduled_slots"]) + x["recovery_count"]
            assert type(x["reserved_tries"]) == int and x["reserved_tries"] in (spent * 60, spent * 48)
        return True
    except (ValueError, TypeError, KeyError, AssertionError): return False

def ledger_doc(used: int, cap: int, day: str = DAY) -> str:
    return json.dumps({"schema": pl.LEDGER_SCHEMA, "utc_day": day, "used": used, "cap": cap}, sort_keys=True, separators=(",", ":"))

class SandboxBase(unittest.TestCase):
    def setUp(self) -> None:
        self.sandbox = tempfile.TemporaryDirectory(); self.addCleanup(self.sandbox.cleanup)
        self.base = Path(self.sandbox.name); self.root = self.base / "V213Runtime"
        (self.root / "scripts").mkdir(parents=True); (self.root / "scripts/v342_put_ledger.py").write_text("#", encoding="utf-8")
        self.ledger = pl.ledger_path(self.root); self.ledger.parent.mkdir(parents=True, exist_ok=True)

class F1LedgerRollbackTests(SandboxBase):
    def test_migrate_downgrade_clamp_absent_and_backup_cycle(self) -> None:
        self.ledger.write_text(ledger_doc(42, 240), encoding="utf-8"); self.assertEqual(v344_load(self.ledger, NOW)["cap"], 240)
        pl.read(self.ledger, NOW); self.assertEqual(json.loads(self.ledger.read_text())["cap"], 600)
        for dt in (NOW, NOW + timedelta(days=1)):
            with self.assertRaisesRegex(V344LedgerDenied, "PUT_LEDGER_INVALID"): v344_load(self.ledger, dt)
        self.assertEqual(rb.downgrade_ledger(policy, self.ledger), "DOWNGRADED")
        doc = v344_load(self.ledger, NOW); self.assertEqual((doc["utc_day"], doc["used"], doc["cap"], v344_load(self.ledger, NOW + timedelta(days=1))["used"]), (DAY, 42, 240, 0))
        self.assertEqual((json.loads(self.ledger.with_name(f"{self.ledger.name}.cap-600.{DAY}.bak").read_text())["cap"], rb.downgrade_ledger(policy, self.ledger)), (600, "ALREADY_LEGACY"))
        self.assertFalse(list(self.ledger.parent.glob("*.tmp")))
        self.setUp(); self.ledger.write_text(ledger_doc(310, 600), encoding="utf-8")
        self.assertEqual((rb.downgrade_ledger(policy, self.ledger), (v344_load(self.ledger, NOW)["used"], v344_load(self.ledger, NOW)["cap"])), ("DOWNGRADED", (240, 240)))
        self.setUp(); self.assertEqual((rb.downgrade_ledger(policy, self.ledger), self.ledger.exists()), ("ABSENT", False))
        bad = '{"schema":"V342_UTC_DAY_PUT_LEDGER_V1","utc_day":"2026-11-28","used":5,"cap":999}'; self.ledger.write_text(bad, encoding="utf-8")
        self.assertEqual((rb.downgrade_ledger(policy, self.ledger), self.ledger.read_text()), ("INVALID", bad))
        self.setUp(); self.ledger.write_text(ledger_doc(10, 240), encoding="utf-8"); pl.read(self.ledger, NOW)
        first = self.ledger.with_name(f"{self.ledger.name}.cap-240.{DAY}.bak"); self.assertEqual(json.loads(first.read_text())["used"], 10)
        rb.downgrade_ledger(policy, self.ledger); raw2 = ledger_doc(55, 240); self.ledger.write_text(raw2, encoding="utf-8"); pl.read(self.ledger, NOW)
        self.assertEqual(first.read_text(), raw2)
    def test_cli_rollback_status_and_ps1_order(self) -> None:
        self.ledger.write_text(ledger_doc(7, 600), encoding="utf-8")
        cmd = [sys.executable, "-B", str(ROOT / "tools/golive/v342_rollback_state.py"), "rollback-state", "--runtime-root", str(self.root), "--scripts-dir", str(ROOT / "scripts")]
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        self.assertEqual((done.returncode, json.loads(done.stdout)), (0, {"cadence": "ABSENT", "ledger": "DOWNGRADED"})); self.assertNotIn(self.sandbox.name, done.stdout + done.stderr)
        self.ledger.write_text(ledger_doc(7, 600), encoding="utf-8"); before = self.ledger.read_text()
        with policy._locked(self.ledger.with_name(self.ledger.name + ".lock")): busy = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        self.assertEqual((busy.returncode, self.ledger.read_text()), (1, before))
        self.setUp(); raw = ledger_doc(9, 240); self.ledger.write_text(raw, encoding="utf-8"); out = io.StringIO()
        with mock.patch.object(pl.clock, "now", return_value=NOW), redirect_stdout(out): code = pl.main(["status", "--runtime-root", str(self.root)])
        st = json.loads(out.getvalue()); self.assertEqual((code, st["cap"], st["cap_state"], st["used"], self.ledger.read_text(), pl.peek(self.ledger, NOW + timedelta(days=1))["used"], self.ledger.read_text()), (0, 240, "LEGACY_CAP", 9, raw, 0, raw))
        self.assertFalse(list(self.ledger.parent.glob("*.bak")) or self.ledger.with_name(self.ledger.name + ".lock").exists())
        do_rb = PS1[PS1.index("function Do-Rollback {"):PS1.index("# ---------------------------------------------------------------- Verify")]
        self.assertIn("Invoke-RollbackStateDowngrade $dgScripts", do_rb)
        self.assertLess(do_rb.index("Invoke-RollbackStateDowngrade $dgScripts"), do_rb.index("Restore-Tasks $BackupDir $rows"))
        self.assertLess(do_rb.index("Copy-Tree (Join-Path $BackupDir 'runtime') $RuntimeRoot"), do_rb.index("Invoke-RollbackStateDowngrade $dgScripts"))
        self.assertNotIn("ledger=kept'", do_rb.replace("ledger=kept_downgraded_to_v344", ""))
        install = PS1[PS1.index("function Do-Install {"):PS1.index("# ---------------------------------------------------------------- Uninstall")]
        self.assertIn("Do-Rollback", install[install.index("INSTALL FAILED"):]); self.assertTrue((ROOT / "tools/golive/v342_rollback_state.py").is_file())

class F2F3F4F5F7Tests(SandboxBase):
    def at(self, hour: int, minute: int, day: int = 28) -> datetime: return datetime(2026, 11, day, hour, minute, tzinfo=timezone.utc)
    def test_f2_cadence_and_f3_worker_rollback(self) -> None:
        state = self.root / "data/v342-publication/cadence-state.json"; now = datetime(2026, 11, 28, 1, 3, tzinfo=timezone.utc)
        self.assertEqual((cadence.admit(state, now, "scheduled", commit=True)[0], json.loads(state.read_text())["reserved_tries"], v344_cadence_ok(state, now)), ("ADMITTED_RESERVED", cadence.PUTS_PER_CYCLE, False))
        self.assertEqual((rb.normalize_cadence(policy, state, now), json.loads(state.read_text())["reserved_tries"], v344_cadence_ok(state, now), rb.normalize_cadence(policy, state, now)), ("REWRITTEN", 60, True, "UNCHANGED"))
        self.assertFalse(list(state.parent.glob("*.tmp")))
        old = {"schema": cadence.SCHEMA, "utc_day": "2026-11-27", "scheduled_slots": [1, 9], "recovery_count": 0, "reserved_tries": 132}
        state.write_text(json.dumps(old), encoding="utf-8"); before = state.read_text()
        self.assertEqual((rb.normalize_cadence(policy, state, NOW), state.read_text()), ("UNCHANGED", before))
        state.write_text(json.dumps(dict(old, utc_day=DAY, reserved_tries=96)), encoding="utf-8"); self.assertEqual(rb.normalize_cadence(policy, state, NOW), "UNCHANGED")
        state.write_text("{not json", encoding="utf-8"); self.assertEqual(rb.normalize_cadence(policy, state, NOW), "INVALID")
        for key in ("v213:vm:top20:v1", "v213:vm:company:v1", "v213:vm:company:v1:s2", "v213:vm:macro:v1", "v213:13f:salp:v1", "v213:scorecard:v1", "v213:estimates:v1", "v213:options:v2:s3", "v213:prices:v1:BENCHMARKS", "v213:prices:v1:US:s1"):
            self.assertIsNone(V344_LAZY_RE.match(key), key)
        self.assertIsNotNone(V344_LAZY_RE.match("v213:options:v2:s1"))
        rblks = [b for b in re.findall(r"```powershell\n(.*?)```", RUNBOOK, flags=re.S) if "wrangler.js rollback" in b]
        self.assertGreaterEqual(len(rblks), 1); self.assertIn("never roll the Worker back alone", RUNBOOK)
        for b in rblks: self.assertLess(b.index("kv_snapshot.py restore"), b.index("wrangler.js rollback")); self.assertLess(b.index("kv_snapshot.py verify"), b.index("wrangler.js rollback"))
        line = [row for row in PS1.splitlines() if "PRINT worker_rollback" in row][0]
        self.assertTrue("ONLY AFTER kv_snapshot.py restore + verify PASS" in line and "wrangler.js rollback" in line)
    def test_f4_overlap_and_shared_sec_lock(self) -> None:
        self.assertEqual((cadence.SLOT_GUARD_BEFORE_MINUTES, cadence.SLOT_TASK_LIMIT_MINUTES, cadence.COLLECTOR_TASK_LIMIT_MINUTES), (5, 55, 45))
        for hm in ((0, 20), (1, 20), (1, 54), (8, 11), (8, 20), (9, 20), (16, 20), (17, 54)): self.assertTrue(cadence.overlaps_slot(self.at(*hm)), hm)
        for hm in ((1, 55), (2, 20), (7, 20), (8, 10), (8, 9), (10, 20), (15, 20), (18, 20), (23, 20), (23, 59)): self.assertFalse(cadence.overlaps_slot(self.at(*hm)), hm)
        self.assertTrue(cadence.overlaps_slot(self.at(23, 59), run_minutes=60))
        self.assertIn(f"-ExecutionTimeLimit (New-TimeSpan -Minutes {cadence.COLLECTOR_TASK_LIMIT_MINUTES})", PS1)
        names = ("collect_macro_industry", "collect_public_events", "collect_zh_names", "collect_identity_shards", "collect_sec_companyfacts", "collect_nonus_revenue", "collect_prices_fx_job", "collect_leopold_13f", "collect_sec_filings", "collect_news_radar", "collect_universe_prices", "collect_sec_universe")
        with mock.patch.multiple(offslot, **{n: mock.DEFAULT for n in names}) as mocks:
            for st in (self.at(1, 20), self.at(9, 20), self.at(17, 20)):
                res = offslot.run_all(self.root, now=st); self.assertEqual((res["skipped"], res["results"], res["failed"], res["real_kv_puts"]), ("SLOT_WINDOW_OVERLAP", [], 0, 0))
            for m in mocks.values(): m.assert_not_called(); m.return_value = {"status": "OK"}
            r_ok = offslot.run_all(self.root, now=self.at(3, 20)); self.assertNotIn("skipped", r_ok); self.assertEqual(len(r_ok["results"]), 13)
        calls = []; sec_lock_calls = []
        with sec_lock.sec_fair_access(self.root):
            res_b = offslot.collect_sec_companyfacts(self.root, NOW, fetch=lambda u: calls.append(u) or b"{}", lock_wait_seconds=0)
        self.assertEqual((res_b["status"], calls), ("SKIPPED_SEC_BUSY", []))
        def fake_step(cmd, cwd, *, seconds, env=None):
            try:
                with sec_lock.sec_fair_access(self.root, wait_seconds=0): sec_lock_calls.append(False)
            except sec_lock.SecLockBusy: sec_lock_calls.append(True)
        with mock.patch.object(cycle, "invoke_step", fake_step): cycle.real_refresh(self.root)
        self.assertEqual(sec_lock_calls, [True])
        with sec_lock.sec_fair_access(self.root, wait_seconds=0): pass
        with mock.patch.object(sec_lock, "DEFAULT_WAIT_SECONDS", 0.2), sec_lock.sec_fair_access(self.root):
            ran = []
            with mock.patch.object(cycle, "invoke_step", lambda *a, **k: ran.append(1)), self.assertRaisesRegex(cycle.CycleDenied, "V342_SEC_LOCK_BUSY"): cycle.real_refresh(self.root)
            self.assertEqual(ran, [])
        stamps, guard, t = [], threading.Lock(), [0.0]
        def slot_like():
            with sec_lock.sec_fair_access(self.root, wait_seconds=10):
                s = time.monotonic(); time.sleep(0.05)
                with guard: stamps.append(("slot", s, time.monotonic()))
        th, lim = threading.Thread(target=slot_like), offslot.SecRateLimiter(max_rps=8.0, clock_fn=lambda: t[0], sleep_fn=lambda s: t.__setitem__(0, t[0] + s))
        th.start()
        for _ in range(3):
            with sec_lock.sec_fair_access(self.root, wait_seconds=10):
                s = time.monotonic(); lim.acquire()
                with guard: stamps.append(("collector", s, time.monotonic()))
        th.join(10); ordered = sorted(stamps, key=lambda r: r[1]); self.assertEqual(len(stamps), 4); self.assertLessEqual(lim.max_rps, 8.0)
        for prev, nxt in zip(ordered, ordered[1:]): self.assertLessEqual(prev[2], nxt[1] + 1e-6)
    def test_f5_cache_outside_runtime_and_f7_f13_config_verify(self) -> None:
        tickers = json.dumps({str(i): {"cik_str": 1000 + i, "ticker": f"T{i}", "title": f"N{i}"} for i in range(4)}).encode()
        fetch = lambda u: tickers if u == offslot.SEC_TICKERS_URL else json.dumps({"cik": int(re.search(r"CIK(\d{10})\.json$", u).group(1)), "facts": {"us-gaap": {}}}).encode()
        t = [0.0]; lim = offslot.SecRateLimiter(max_rps=8.0, clock_fn=lambda: t[0], sleep_fn=lambda s: t.__setitem__(0, t[0] + s))
        res = offslot.collect_sec_companyfacts(self.root, NOW, fetch=fetch, limiter=lim, batch_size=4)
        self.assertEqual((res["status"], res["fetched"], len(list((self.base / "Cache/sec_companyfacts/ciks").glob("CIK*.json"))), offslot.companyfacts_cache_dir(self.root)), ("OK", 4, 4, (self.base / "Cache/sec_companyfacts").resolve()))
        self.assertFalse([p for p in self.root.rglob("*") if p.is_file() and (re.fullmatch(r"CIK\d{10}\.json", p.name) or p.name == "company_tickers.json")])
        self.assertIsNotNone(offslot.load_fresh_cache(self.root, "sec_companyfacts", NOW))
        self.assertIn("$CacheDir = Join-Path $InstallRoot 'Cache'", PS1); self.assertIn("New-Item -ItemType Directory -Force -Path $CacheDir", PS1)
        self.assertNotIn("$CacheDir", PS1[PS1.index("function Do-Backup {"):PS1.index("function Do-QuiesceRollback")])
        self.assertNotIn("$CacheDir", PS1[PS1.index("function Do-Rollback {"):PS1.index("# ---------------------------------------------------------------- Verify")])
        with self.assertRaisesRegex(ValueError, "SEC_CACHE_INSIDE_RUNTIME"): offslot.collect_sec_companyfacts(self.root, NOW, fetch=lambda u: b"{}", cache_dir=self.root / "data/cache/sec_companyfacts")
        ciks, entries = self.base / "Cache/sec_companyfacts/ciks", {}
        for f in ciks.glob("CIK*.json"): f.unlink()
        for i, (age_days, size) in enumerate(((40, 100), (10, 400), (5, 400), (1, 400))):
            f = ciks / f"CIK{1000 + i:010d}.json"; f.write_bytes(b"x" * size); st = (NOW - timedelta(days=age_days)).timestamp(); os.utime(f, (st, st)); entries[f"{1000 + i:010d}"] = {"cik": 1000 + i}
        (ciks / "keep.txt").write_text("not a cik file", encoding="utf-8")
        out = offslot.prune_companyfacts_cache(ciks, entries, NOW, max_bytes=800, max_age_days=30)
        self.assertEqual((out["removed_age"], out["removed_size"], out["bytes"], sorted(p.name for p in ciks.iterdir()), sorted(entries), offslot.SEC_CACHE_MAX_BYTES),
                         (1, 1, 800, ["CIK0000001002.json", "CIK0000001003.json", "keep.txt"], ["0000001002", "0000001003"], 4 * 1024 ** 3))
        def cfg_root(mut):
            r = self.base / "cfg_check"; (r / "config").mkdir(parents=True, exist_ok=True)
            doc = json.loads((ROOT / "config/v342-publication-cadence.json").read_text(encoding="utf-8")); mut(doc)
            (r / "config/v342-publication-cadence.json").write_text(json.dumps(doc), encoding="utf-8"); return r
        self.assertEqual(cycle.config(cfg_root(lambda d: None))["utc_day_put_ledger_cap"], cadence.PUT_LEDGER_CAP)
        for mut in (lambda d: d.update(utc_day_put_ledger_cap=601), lambda d: d.pop("utc_day_put_ledger_cap"), lambda d: d["named_other_partitions_daily_worst"].update(options=91), lambda d: d["named_other_partitions_daily_worst"].pop("leopold_13f"), lambda d: d.pop("named_other_partitions_daily_worst")):
            with self.assertRaisesRegex(cycle.CycleDenied, "V342_CADENCE_CONFIG_DRIFT"): cycle.config(cfg_root(mut))
        for tok in ("collector_enabled = [bool]$CollectorEnabled", "$CollectorEnabled = ([bool]$EnableCollectorTask) -or (-not [bool]$KeepCollectorDisabled)", "$recRaw.collector_enabled", "(([bool]$EnableCollectorTask) -or $recordEnabled) -and (-not [bool]$ExpectContained)", "[int]$st.cap -eq 600"):
            self.assertIn(tok, PS1)
        self.assertIn('"cap_state"', (ROOT / "scripts/v342_put_ledger.py").read_text(encoding="utf-8"))

if __name__ == "__main__": unittest.main()
