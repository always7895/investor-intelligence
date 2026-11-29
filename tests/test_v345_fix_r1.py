"""T02 FIX R1 tests (Opus review OPUS-T02-V345-R1): rollback readability by v3.4.4 (f6463c5), same-day cadence, Worker rollback gate,
collector slot overlap and shared SEC lock, companyfacts cache outside the runtime root, config drift, Verify collector state.
Offline: temp dirs only, no network, no KV, no scheduled tasks."""
from __future__ import annotations

import io
import json
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tools/golive"))

import ranking_write_policy as policy  # noqa: E402
import v342_cadence as cadence  # noqa: E402
import v342_cycle as cycle  # noqa: E402
import v342_put_ledger as pl  # noqa: E402
import v342_rollback_state as rb  # noqa: E402
import v345_collect as offslot  # noqa: E402
import v345_sec_lock as sec_lock  # noqa: E402

PS1 = (ROOT / "tools/golive/v342.ps1").read_text(encoding="utf-8")
RUNBOOK = (ROOT / "RUNBOOK-V342.md").read_text(encoding="utf-8")
NOW = datetime(2026, 11, 28, 1, 2, tzinfo=timezone.utc)
DAY = "2026-11-28"


# ---- Frozen oracles: the v3.4.4 (f6463c5) readers, copied verbatim in logic, never imported from the tree under test.
class V344LedgerDenied(ValueError):
    pass


def v344_load(path: Path, now: datetime) -> dict:
    """f6463c5 scripts/v342_put_ledger.py _load (line ~70-100), DAY_CAP = 240."""
    cap_v344 = 240
    try:
        with path.open("rb") as stream:
            raw = stream.read(1024 + 1)
    except FileNotFoundError:
        raise V344LedgerDenied("PUT_LEDGER_MISSING") from None
    if len(raw) > 1024:
        raise V344LedgerDenied("PUT_LEDGER_INVALID")

    def pairs(items):
        out = {}
        for key, value in items:
            if key in out:
                raise V344LedgerDenied("PUT_LEDGER_INVALID")
            out[key] = value
        return out

    try:
        doc = json.loads(raw.decode("utf-8"), object_pairs_hook=pairs)
        if (not isinstance(doc, dict) or set(doc) != {"schema", "utc_day", "used", "cap"}
                or doc["schema"] != "V342_UTC_DAY_PUT_LEDGER_V1" or not isinstance(doc["utc_day"], str)
                or type(doc["used"]) is not int or type(doc["cap"]) is not int
                or doc["cap"] != cap_v344 or not 0 <= doc["used"] <= cap_v344):
            raise ValueError()
        if datetime.strptime(doc["utc_day"], "%Y-%m-%d").strftime("%Y-%m-%d") != doc["utc_day"]:
            raise ValueError()
    except (ValueError, TypeError, UnicodeError):
        raise V344LedgerDenied("PUT_LEDGER_INVALID") from None
    today = now.astimezone(timezone.utc).strftime("%Y-%m-%d")
    if doc["utc_day"] > today:
        raise V344LedgerDenied("PUT_LEDGER_CLOCK_REGRESSION")
    if doc["utc_day"] < today:
        return {"schema": "V342_UTC_DAY_PUT_LEDGER_V1", "utc_day": today, "used": 0, "cap": cap_v344}
    return doc


def v344_cadence_ok(path: Path, now: datetime) -> bool:
    """f6463c5 scripts/v342_cadence.py read_state: same-day reserved_tries must be spent*60 or spent*48."""
    today = now.astimezone(timezone.utc).strftime("%Y-%m-%d")
    try:
        x = json.loads(path.read_text(encoding="utf-8"))
        assert isinstance(x, dict) and set(x) == {"schema", "utc_day", "scheduled_slots", "recovery_count", "reserved_tries"}
        assert x["schema"] == "V342_SEC_CADENCE_V1" and isinstance(x["utc_day"], str)
        assert x["utc_day"] <= today
        assert all(type(i) == int and i in (1, 9, 17) for i in x["scheduled_slots"])
        assert type(x["recovery_count"]) == int and 0 <= x["recovery_count"] <= 2
        if x["utc_day"] == today:
            spent = len(x["scheduled_slots"]) + x["recovery_count"]
            assert type(x["reserved_tries"]) == int
            assert x["reserved_tries"] in (spent * 60, spent * 48)
        return True
    except (ValueError, TypeError, KeyError, AssertionError):
        return False


V344_LAZY_RE = re.compile(
    r"^v213:(?:identity:v2:(?:sym:[A-Z0-9_]|name:(?:1[0-5]|[0-9])|tok:[0-7])|quotes:v1|options:v2:s[12]|options:v[12]"
    r"|options-coverage:v1|bottleneck-top20:v3|revenue-guidance-binding:v1"
    r"|prices:v1:(?:US|TAIWAN|SWEDEN|EUROPE|JAPAN|KOREA|UK|HK))$"
)


def ledger_doc(used: int, cap: int, day: str = DAY) -> str:
    return json.dumps({"schema": pl.LEDGER_SCHEMA, "utc_day": day, "used": used, "cap": cap}, sort_keys=True, separators=(",", ":"))


class SandboxBase(unittest.TestCase):
    def setUp(self) -> None:
        self.sandbox = tempfile.TemporaryDirectory()
        self.addCleanup(self.sandbox.cleanup)
        self.base = Path(self.sandbox.name)
        self.root = self.base / "V213Runtime"
        (self.root / "scripts").mkdir(parents=True)
        (self.root / "scripts/v342_put_ledger.py").write_text("#", encoding="utf-8")
        self.ledger = pl.ledger_path(self.root)
        self.ledger.parent.mkdir(parents=True, exist_ok=True)


class F1LedgerRollbackTests(SandboxBase):
    def test_migrate_240_to_600_then_rollback_downgrade_is_readable_by_the_v344_loader(self) -> None:
        self.ledger.write_text(ledger_doc(42, 240), encoding="utf-8")
        self.assertEqual(v344_load(self.ledger, NOW)["cap"], 240)
        pl.read(self.ledger, NOW)                                   # v3.4.5 first contact migrates to 600
        self.assertEqual(json.loads(self.ledger.read_text())["cap"], 600)
        with self.assertRaisesRegex(V344LedgerDenied, "PUT_LEDGER_INVALID"):
            v344_load(self.ledger, NOW)                             # the P1: v3.4.4 is denied before the downgrade
        with self.assertRaisesRegex(V344LedgerDenied, "PUT_LEDGER_INVALID"):
            v344_load(self.ledger, NOW + timedelta(days=1))         # and on every later day
        self.assertEqual(rb.downgrade_ledger(policy, self.ledger), "DOWNGRADED")
        doc = v344_load(self.ledger, NOW)
        self.assertEqual((doc["utc_day"], doc["used"], doc["cap"]), (DAY, 42, 240))
        self.assertEqual(v344_load(self.ledger, NOW + timedelta(days=1))["used"], 0)
        backup = self.ledger.with_name(f"{self.ledger.name}.cap-600.{DAY}.bak")
        self.assertEqual(json.loads(backup.read_text())["cap"], 600)
        self.assertEqual(rb.downgrade_ledger(policy, self.ledger), "ALREADY_LEGACY")
        self.assertFalse(list(self.ledger.parent.glob("*.tmp")))

    def test_used_above_240_is_clamped_so_v344_stays_fail_closed_for_the_day(self) -> None:
        self.ledger.write_text(ledger_doc(310, 600), encoding="utf-8")
        self.assertEqual(rb.downgrade_ledger(policy, self.ledger), "DOWNGRADED")
        doc = v344_load(self.ledger, NOW)
        self.assertEqual((doc["used"], doc["cap"]), (240, 240))     # min(used, 240): no PUT left today

    def test_absent_and_invalid_ledgers_are_left_untouched(self) -> None:
        self.assertEqual(rb.downgrade_ledger(policy, self.ledger), "ABSENT")
        self.assertFalse(self.ledger.exists())
        bad = '{"schema":"V342_UTC_DAY_PUT_LEDGER_V1","utc_day":"2026-11-28","used":5,"cap":999}'
        self.ledger.write_text(bad, encoding="utf-8")
        self.assertEqual(rb.downgrade_ledger(policy, self.ledger), "INVALID")
        self.assertEqual(self.ledger.read_text(), bad)

    def test_cli_rollback_state_runs_under_the_ledger_lock_and_prints_json_only(self) -> None:
        self.ledger.write_text(ledger_doc(7, 600), encoding="utf-8")
        cmd = [sys.executable, "-B", str(ROOT / "tools/golive/v342_rollback_state.py"), "rollback-state",
               "--runtime-root", str(self.root), "--scripts-dir", str(ROOT / "scripts")]
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout), {"cadence": "ABSENT", "ledger": "DOWNGRADED"})
        self.assertNotIn(self.sandbox.name, done.stdout + done.stderr)
        # a held ledger lock makes the downgrade fail (exit 1, nothing rewritten), never skip silently
        self.ledger.write_text(ledger_doc(7, 600), encoding="utf-8")
        before = self.ledger.read_text()
        with policy._locked(self.ledger.with_name(self.ledger.name + ".lock")):
            busy = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        self.assertEqual(busy.returncode, 1)
        self.assertEqual(self.ledger.read_text(), before)

    def test_every_rollback_path_runs_the_downgrade_before_tasks_come_back(self) -> None:
        do_rollback = PS1[PS1.index("function Do-Rollback {"):PS1.index("# ---------------------------------------------------------------- Verify")]
        self.assertIn("Invoke-RollbackStateDowngrade $dgScripts", do_rollback)
        self.assertLess(do_rollback.index("Invoke-RollbackStateDowngrade $dgScripts"), do_rollback.index("Restore-Tasks $BackupDir $rows"))
        self.assertLess(do_rollback.index("Copy-Tree (Join-Path $BackupDir 'runtime') $RuntimeRoot"), do_rollback.index("Invoke-RollbackStateDowngrade $dgScripts"))
        self.assertNotIn("ledger=kept'", do_rollback.replace("ledger=kept_downgraded_to_v344", ""))
        install = PS1[PS1.index("function Do-Install {"):PS1.index("# ---------------------------------------------------------------- Uninstall")]
        catch_block = install[install.index("INSTALL FAILED"):]
        self.assertIn("Do-Rollback", catch_block)                   # the automatic rollback is the same Do-Rollback
        self.assertTrue((ROOT / "tools/golive/v342_rollback_state.py").is_file())

    def test_f8_status_is_read_only_and_reports_legacy_cap(self) -> None:
        raw = ledger_doc(9, 240)
        self.ledger.write_text(raw, encoding="utf-8")
        out = io.StringIO()
        with mock.patch.object(pl.clock, "now", return_value=NOW), redirect_stdout(out):
            code = pl.main(["status", "--runtime-root", str(self.root)])
        self.assertEqual(code, 0)
        status = json.loads(out.getvalue())
        self.assertEqual((status["cap"], status["cap_state"], status["used"]), (240, "LEGACY_CAP", 9))
        self.assertEqual(self.ledger.read_text(), raw)              # not migrated, not rewritten
        self.assertFalse(list(self.ledger.parent.glob("*.bak")))
        self.assertFalse(self.ledger.with_name(self.ledger.name + ".lock").exists())
        self.assertEqual(pl.peek(self.ledger, NOW + timedelta(days=1))["used"], 0)   # day roll shown, still not written
        self.assertEqual(self.ledger.read_text(), raw)

    def test_f9_second_migration_replaces_the_backup_and_the_name_carries_the_day(self) -> None:
        self.ledger.write_text(ledger_doc(10, 240), encoding="utf-8")
        pl.read(self.ledger, NOW)
        first = self.ledger.with_name(f"{self.ledger.name}.cap-240.{DAY}.bak")
        self.assertEqual(json.loads(first.read_text())["used"], 10)
        rb.downgrade_ledger(policy, self.ledger)                    # rollback restores cap 240 ...
        raw2 = ledger_doc(55, 240)
        self.ledger.write_text(raw2, encoding="utf-8")              # ... v3.4.4 ran and counted ...
        pl.read(self.ledger, NOW)                                   # ... and v3.4.5 migrates again
        self.assertEqual(first.read_text(), raw2)                   # backup is the LATEST 240 file, not the stale first one


class F2CadenceRollbackTests(SandboxBase):
    def test_v345_same_day_state_is_rewritten_to_a_value_v344_read_state_accepts(self) -> None:
        state = self.root / "data/v342-publication/cadence-state.json"
        now = datetime(2026, 11, 28, 1, 3, tzinfo=timezone.utc)
        decision, _ = cadence.admit(state, now, "scheduled", commit=True)
        self.assertEqual(decision, "ADMITTED_RESERVED")
        self.assertEqual(json.loads(state.read_text())["reserved_tries"], cadence.PUTS_PER_CYCLE)
        self.assertFalse(v344_cadence_ok(state, now))               # the P2: CADENCE_LEDGER_INVALID under v3.4.4
        self.assertEqual(rb.normalize_cadence(policy, state, now), "REWRITTEN")
        self.assertEqual(json.loads(state.read_text())["reserved_tries"], 60)
        self.assertTrue(v344_cadence_ok(state, now))
        self.assertEqual(rb.normalize_cadence(policy, state, now), "UNCHANGED")
        self.assertFalse(list(state.parent.glob("*.tmp")))

    def test_old_day_and_legacy_values_are_not_touched(self) -> None:
        state = self.root / "data/v342-publication/cadence-state.json"
        state.parent.mkdir(parents=True)
        old = {"schema": cadence.SCHEMA, "utc_day": "2026-11-27", "scheduled_slots": [1, 9], "recovery_count": 0, "reserved_tries": 132}
        state.write_text(json.dumps(old), encoding="utf-8")
        before = state.read_text()
        self.assertEqual(rb.normalize_cadence(policy, state, NOW), "UNCHANGED")
        self.assertEqual(state.read_text(), before)
        cur = dict(old, utc_day=DAY, reserved_tries=96)             # spent * 48 (v3.4.2 value) stays
        state.write_text(json.dumps(cur), encoding="utf-8")
        self.assertEqual(rb.normalize_cadence(policy, state, NOW), "UNCHANGED")
        state.write_text("{not json", encoding="utf-8")
        self.assertEqual(rb.normalize_cadence(policy, state, NOW), "INVALID")


class F3WorkerRollbackOrderTests(unittest.TestCase):
    def test_v344_lazy_regex_rejects_every_v345_only_seal_key(self) -> None:
        for key in ("v213:vm:top20:v1", "v213:vm:company:v1", "v213:vm:company:v1:s2", "v213:vm:macro:v1", "v213:13f:salp:v1",
                    "v213:scorecard:v1", "v213:estimates:v1", "v213:options:v2:s3", "v213:prices:v1:BENCHMARKS", "v213:prices:v1:US:s1"):
            self.assertIsNone(V344_LAZY_RE.match(key), key)
        self.assertIsNotNone(V344_LAZY_RE.match("v213:options:v2:s1"))   # the oracle itself is sane

    def test_runbook_restores_the_pointer_before_the_worker_and_states_the_gate(self) -> None:
        blocks = re.findall(r"```powershell\n(.*?)```", RUNBOOK, flags=re.S)
        rollback_blocks = [b for b in blocks if "wrangler.js rollback" in b]
        self.assertGreaterEqual(len(rollback_blocks), 2)             # section 3 and section 7
        for block in rollback_blocks:
            self.assertLess(block.index("kv_snapshot.py restore"), block.index("wrangler.js rollback"))
            self.assertLess(block.index("kv_snapshot.py verify"), block.index("wrangler.js rollback"))
            self.assertIn("v3.4.5 GATE (R1-F3)", block)
        self.assertIn("v3.4.5 seal rule (R1-F3)", RUNBOOK)

    def test_wrapper_prints_the_gate_next_to_the_worker_rollback_command(self) -> None:
        line = [row for row in PS1.splitlines() if "PRINT worker_rollback" in row][0]
        self.assertIn("ONLY AFTER kv_snapshot.py restore + verify PASS", line)
        self.assertIn("wrangler.js rollback", line)


class F4CollectorSlotOverlapAndSharedLockTests(SandboxBase):
    def at(self, hour: int, minute: int, day: int = 28) -> datetime:
        return datetime(2026, 11, day, hour, minute, tzinfo=timezone.utc)

    def test_overlap_windows_follow_the_cadence_constants(self) -> None:
        self.assertEqual((cadence.SLOT_GUARD_BEFORE_MINUTES, cadence.SLOT_TASK_LIMIT_MINUTES, cadence.COLLECTOR_TASK_LIMIT_MINUTES), (5, 55, 45))
        for hour, minute in ((0, 20), (1, 20), (1, 54), (8, 11), (8, 20), (9, 20), (16, 20), (17, 54)):
            self.assertTrue(cadence.overlaps_slot(self.at(hour, minute)), (hour, minute))
        for hour, minute in ((1, 55), (2, 20), (7, 20), (8, 10), (8, 9), (10, 20), (15, 20), (18, 20), (23, 20), (23, 59)):
            self.assertFalse(cadence.overlaps_slot(self.at(hour, minute)), (hour, minute))
        self.assertTrue(cadence.overlaps_slot(self.at(23, 59, day=28) + timedelta(minutes=0), run_minutes=60))   # reaches 00:59, past the 00:55 guard

    def test_collector_task_limit_in_the_wrapper_equals_the_cadence_constant(self) -> None:
        self.assertIn(f"-ExecutionTimeLimit (New-TimeSpan -Minutes {cadence.COLLECTOR_TASK_LIMIT_MINUTES})", PS1)

    def test_run_all_skips_without_running_any_collector_when_the_window_touches_a_slot(self) -> None:
        names = ("collect_macro_industry", "collect_public_events", "collect_zh_names", "collect_identity_shards", "collect_sec_companyfacts", "collect_nonus_revenue", "collect_prices_fx_job", "collect_leopold_13f", "collect_sec_filings", "collect_news_radar", "collect_universe_prices", "collect_sec_universe")
        with mock.patch.multiple(offslot, **{n: mock.DEFAULT for n in names}) as mocks:
            for slot_time in (self.at(1, 20), self.at(9, 20), self.at(17, 20)):
                res = offslot.run_all(self.root, now=slot_time)
                self.assertEqual((res["skipped"], res["results"], res["failed"], res["real_kv_puts"]), ("SLOT_WINDOW_OVERLAP", [], 0, 0))
            for m in mocks.values():
                m.assert_not_called()
            for m in mocks.values():
                m.return_value = {"status": "OK"}
            res = offslot.run_all(self.root, now=self.at(3, 20))
            self.assertNotIn("skipped", res)
            self.assertEqual(len(res["results"]), 12)

    def test_sec_companyfacts_returns_busy_and_fetches_nothing_while_the_shared_lock_is_held(self) -> None:
        calls: list[str] = []

        def fetch(url: str) -> bytes:
            calls.append(url)
            return b"{}"

        with sec_lock.sec_fair_access(self.root):
            res = offslot.collect_sec_companyfacts(self.root, NOW, fetch=fetch, lock_wait_seconds=0)
        self.assertEqual(res["status"], "SKIPPED_SEC_BUSY")
        self.assertEqual(calls, [])

    def test_slot_refresh_and_collector_requests_never_hold_the_lock_at_the_same_time(self) -> None:
        inside = {"refresh": False}
        seen_busy: list[bool] = []

        def fake_step(cmd, cwd, *, seconds, env=None) -> None:
            inside["refresh"] = True
            try:
                with sec_lock.sec_fair_access(self.root, wait_seconds=0):
                    seen_busy.append(False)
            except sec_lock.SecLockBusy:
                seen_busy.append(True)                              # the slot step really holds the shared lock

        with mock.patch.object(cycle, "invoke_step", fake_step):
            cycle.real_refresh(self.root)
        self.assertEqual(seen_busy, [True])
        with sec_lock.sec_fair_access(self.root, wait_seconds=0):   # released afterwards
            pass
        # collector holds it -> the slot refresh fails closed (CycleDenied) instead of running unlocked
        with mock.patch.object(sec_lock, "DEFAULT_WAIT_SECONDS", 0.2), sec_lock.sec_fair_access(self.root):
            ran: list[int] = []
            with mock.patch.object(cycle, "invoke_step", lambda *a, **k: ran.append(1)):
                with self.assertRaisesRegex(cycle.CycleDenied, "V342_SEC_LOCK_BUSY"):
                    cycle.real_refresh(self.root)
            self.assertEqual(ran, [])

    def test_combined_requests_are_serialized_and_the_collector_rate_stays_at_most_8_per_second(self) -> None:
        stamps: list[tuple[str, float, float]] = []
        guard = threading.Lock()

        def slot_like() -> None:
            with sec_lock.sec_fair_access(self.root, wait_seconds=10):
                start = time.monotonic()
                time.sleep(0.05)
                with guard:
                    stamps.append(("slot", start, time.monotonic()))

        thread = threading.Thread(target=slot_like)
        t = [0.0]
        limiter = offslot.SecRateLimiter(max_rps=8.0, clock_fn=lambda: t[0], sleep_fn=lambda s: t.__setitem__(0, t[0] + s))
        thread.start()
        for _ in range(3):
            with sec_lock.sec_fair_access(self.root, wait_seconds=10):
                start = time.monotonic()
                limiter.acquire()
                with guard:
                    stamps.append(("collector", start, time.monotonic()))
        thread.join(10)
        self.assertEqual(len(stamps), 4)
        ordered = sorted(stamps, key=lambda row: row[1])
        for prev, nxt in zip(ordered, ordered[1:]):
            self.assertLessEqual(prev[2], nxt[1] + 1e-6)            # no two holders overlap in time
        self.assertLessEqual(limiter.max_rps, 8.0)


class F5CompanyfactsCacheOutsideRuntimeTests(SandboxBase):
    def make_fetch(self):
        tickers = json.dumps({str(i): {"cik_str": 1000 + i, "ticker": f"T{i}", "title": f"N{i}"} for i in range(4)}).encode()

        def fetch(url: str) -> bytes:
            if url == offslot.SEC_TICKERS_URL:
                return tickers
            cik = int(re.search(r"CIK(\d{10})\.json$", url).group(1))
            return json.dumps({"cik": cik, "facts": {"us-gaap": {}}}).encode()

        return fetch

    def test_bulk_cache_lives_outside_the_runtime_root_and_is_invisible_to_backup_and_hashing(self) -> None:
        t = [0.0]
        lim = offslot.SecRateLimiter(max_rps=8.0, clock_fn=lambda: t[0], sleep_fn=lambda s: t.__setitem__(0, t[0] + s))
        res = offslot.collect_sec_companyfacts(self.root, NOW, fetch=self.make_fetch(), limiter=lim, batch_size=4)
        self.assertEqual((res["status"], res["fetched"]), ("OK", 4))
        cache = self.base / "Cache" / "sec_companyfacts" / "ciks"
        self.assertEqual(len(list(cache.glob("CIK*.json"))), 4)
        self.assertEqual(offslot.companyfacts_cache_dir(self.root), (self.base / "Cache" / "sec_companyfacts").resolve())
        runtime_files = [p for p in self.root.rglob("*") if p.is_file()]
        self.assertFalse([p for p in runtime_files if re.fullmatch(r"CIK\d{10}\.json", p.name) or p.name == "company_tickers.json"])
        self.assertIsNotNone(offslot.load_fresh_cache(self.root, "sec_companyfacts", NOW))   # small stamped index stays readable
        # wrapper: Cache is a sibling of the runtime, created by Install, and backup/hash only walk $RuntimeRoot and $StateDir
        self.assertIn("$CacheDir = Join-Path $InstallRoot 'Cache'", PS1)
        self.assertIn("New-Item -ItemType Directory -Force -Path $CacheDir", PS1)
        backup = PS1[PS1.index("function Do-Backup {"):PS1.index("function Do-QuiesceRollback")]
        self.assertNotIn("$CacheDir", backup)
        self.assertNotIn("$CacheDir", PS1[PS1.index("function Do-Rollback {"):PS1.index("# ---------------------------------------------------------------- Verify")])

    def test_cache_dir_inside_the_runtime_root_is_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, "SEC_CACHE_INSIDE_RUNTIME"):
            offslot.collect_sec_companyfacts(self.root, NOW, fetch=lambda u: b"{}", cache_dir=self.root / "data/cache/sec_companyfacts")

    def test_age_and_size_pruning_drop_files_and_index_entries(self) -> None:
        ciks = self.base / "Cache" / "sec_companyfacts" / "ciks"
        ciks.mkdir(parents=True)
        entries = {}
        for i, (age_days, size) in enumerate(((40, 100), (10, 400), (5, 400), (1, 400))):
            f = ciks / f"CIK{1000 + i:010d}.json"
            f.write_bytes(b"x" * size)
            stamp = (NOW - timedelta(days=age_days)).timestamp()
            import os
            os.utime(f, (stamp, stamp))
            entries[f"{1000 + i:010d}"] = {"cik": 1000 + i}
        (ciks / "keep.txt").write_text("not a cik file", encoding="utf-8")
        out = offslot.prune_companyfacts_cache(ciks, entries, NOW, max_bytes=800, max_age_days=30)
        self.assertEqual((out["removed_age"], out["removed_size"], out["bytes"]), (1, 1, 800))
        left = sorted(p.name for p in ciks.iterdir())
        self.assertEqual(left, ["CIK0000001002.json", "CIK0000001003.json", "keep.txt"])   # oldest-first: 1000 (age), 1001 (size)
        self.assertEqual(sorted(entries), ["0000001002", "0000001003"])
        self.assertEqual(offslot.SEC_CACHE_MAX_BYTES, 4 * 1024 ** 3)


class F7F13ConfigAndVerifyTests(unittest.TestCase):
    def config_root(self, mutate) -> Path:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "config").mkdir()
        doc = json.loads((ROOT / "config/v342-publication-cadence.json").read_text(encoding="utf-8"))
        mutate(doc)
        (root / "config/v342-publication-cadence.json").write_text(json.dumps(doc), encoding="utf-8")
        return root

    def test_config_checks_the_ledger_cap_and_named_partition_keys(self) -> None:
        self.assertEqual(cycle.config(self.config_root(lambda d: None))["utc_day_put_ledger_cap"], cadence.PUT_LEDGER_CAP)
        drifts = (
            lambda d: d.update(utc_day_put_ledger_cap=601),
            lambda d: d.pop("utc_day_put_ledger_cap"),
            lambda d: d["named_other_partitions_daily_worst"].update(options=91),
            lambda d: d["named_other_partitions_daily_worst"].pop("leopold_13f"),
            lambda d: d.pop("named_other_partitions_daily_worst"),
        )
        for mutate in drifts:
            with self.assertRaisesRegex(cycle.CycleDenied, "V342_CADENCE_CONFIG_DRIFT"):
                cycle.config(self.config_root(mutate))

    def test_verify_reads_the_collector_state_from_the_install_record(self) -> None:
        self.assertIn("collector_enabled = [bool]$CollectorEnabled", PS1)
        self.assertIn("$CollectorEnabled = ([bool]$EnableCollectorTask) -or (-not [bool]$KeepCollectorDisabled)", PS1)
        self.assertIn("$recRaw.collector_enabled", PS1)
        self.assertIn("(([bool]$EnableCollectorTask) -or $recordEnabled) -and (-not [bool]$ExpectContained)", PS1)

    def test_ledger_sane_still_demands_600_and_status_reports_the_legacy_cap_instead_of_migrating(self) -> None:
        self.assertIn("[int]$st.cap -eq 600", PS1)
        self.assertIn('"cap_state"', (ROOT / "scripts/v342_put_ledger.py").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
