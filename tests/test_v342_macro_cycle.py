"""V344: macro industry product in the v3.4.2 seal and cycle. Offline only."""
from __future__ import annotations
import json, os, subprocess, sys, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT / "scripts")); sys.path.insert(0, str(ROOT / "tests"))
import macro_rotation_fixture as macro_fix, sealed_product_policy as products, v342_cadence as cadence, v342_cycle as cycle, v342_put_ledger as pl, v342_sec_seal as seal

FIXTURE = ROOT / "tests/golive/fixtures/kv-prior/k013.bin"
OPT = json.dumps({"schema": "v213-options-v2", "generated_at": "2026-11-26T09:00:00Z", "options": {"AAOI": {}, "SIVE.ST": {}}}, separators=(",", ":"))
COV = json.dumps({"schema": "v213-options-coverage-v2", "generated_at": "2026-11-26T09:00:00Z"}, separators=(",", ":"))

def fresh_report(now: datetime) -> dict:
    rep = json.loads(FIXTURE.read_bytes()); stamp = (now - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    rep["coverage"]["sec_identity_retrieved_at"] = rep["coverage"]["sec_annual_retrieved_at"] = stamp; return rep

class MacroSealTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); self.base = Path(self.tmp.name)
        self.now = datetime.now(timezone.utc).replace(microsecond=0); self.stamp, self.today = self.now.strftime("%Y-%m-%dT%H:%M:%SZ"), self.now.strftime("%Y-%m-%d"); self.report = fresh_report(self.now)
        for p in (patch.object(seal, "SCRATCH", self.base), patch.object(seal, "OUT", self.base / "data/v342-sec-core/output")): p.start(); self.addCleanup(p.stop)
    def write_rotation(self, doc: dict):
        path = seal.macro_file(); path.parent.mkdir(parents=True, exist_ok=True); path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    def test_macro_body_sealing_and_drop_and_missing(self):
        self.assertIsNone(seal.macro_body(self.stamp))
        self.write_rotation(macro_fix.rotation(count=5, as_of=self.today)); body = seal.macro_body(self.stamp); assert body is not None
        parsed = json.loads(body)
        self.assertLessEqual(len(body.encode("utf-8")), seal.MACRO_BODY_MAX_BYTES)
        self.assertEqual((parsed["title"], parsed["status"], len(parsed["industries"]), len(parsed["deep_analyses"]), parsed["data_basis"]["as_of"], parsed["potential_ranking"]), ("TOP5產業總覽", "ADMITTED_TOP5", 5, 5, self.today, None))
        self.write_rotation(macro_fix.rotation(count=5, as_of=self.today, pad=110_000)); trimmed = seal.macro_body(self.stamp); assert trimmed is not None
        tp = json.loads(trimmed); self.assertLessEqual(len(trimmed.encode("utf-8")), seal.MACRO_BODY_MAX_BYTES)
        self.assertEqual((tp["deep_analyses"], len(tp["industries"])), ({}, 5))
        seal.macro_file().write_text("{not-json", encoding="utf-8"); self.assertIsNone(seal.macro_body(self.stamp))
    def test_write_run_keeps_15_and_17_object_counts(self):
        self.write_rotation(macro_fix.rotation(count=5, as_of=self.today))
        for lazy, exp_cnt, exp_mkt in (({}, 15, 0), ({"v213:options:v2": OPT, "v213:options-coverage:v1": COV}, 17, 6)):
            directory, cnt = seal.write_run(self.report, b"report", self.now, lazy, salt=f"m{exp_cnt}")
            objs, ptr, sm = (json.loads((directory / f).read_text(encoding="utf-8")) for f in ("objects.json", "pointer.raw.json", "summary.json"))
            self.assertEqual((cnt, sm["macro_body_sealed"], 0 < sm["macro_body_bytes"] <= seal.MACRO_BODY_MAX_BYTES, json.loads(objs[f"snapshot:{ptr['run_id']}:v213:macro-industry:latest"])["title"], products.write_plan(objs, ptr, {}, self.now, attempts=3)["counts"], cycle.valid_plan(directory)[2]),
                             (exp_cnt, True, True, "TOP5產業總覽", {"ranking": cadence.RANKING_PUTS_PER_CYCLE, "market": exp_mkt}, 48))

class MacroCycleFallbackTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); self.root = Path(self.tmp.name) / "V213Runtime"; self.root.mkdir()
        self.now = datetime(2026, 11, 26, 9, 2, tzinfo=timezone.utc); pl.init(pl.ledger_path(self.root), self.now); pl.enable(self.root, self.now)
        now_u = datetime.now(timezone.utc).replace(microsecond=0); self.report = fresh_report(now_u)
        with patch.object(seal, "SCRATCH", self.root), patch.object(seal, "OUT", self.root / "data/v342-sec-core/output"):
            self.sec_run, _ = seal.write_run(self.report, b"sec", now_u, {})
            self.opt_run, _ = seal.write_run(self.report, b"opt", now_u, {"v213:options:v2": OPT, "v213:options-coverage:v1": COV}, salt="opt")
    def _run_cycle(self, macro_fn, assembled_run: Path):
        calls = []
        ps = [patch.object(cycle, "runtime_root", return_value=self.root), patch.object(cycle, "config", return_value={}), patch.object(cycle, "real_refresh", lambda _: calls.append("refresh")),
              patch.object(cycle, "real_macro", macro_fn), patch.object(cycle, "real_options", lambda _, **kw: calls.append("options") or False), patch.object(cycle, "real_assemble", lambda _: calls.append("assemble") or assembled_run),
              patch.object(cycle, "upload_option_blobs", lambda r, run: calls.append("blobs") or True), patch.object(cycle, "actual_sync", lambda r, run: calls.append("sync:" + run.name) or {"status": "PUBLISHED_READBACK_CONFIRMED", "pointer_state": "READBACK_CONFIRMED", "real_sync": True}), patch.object(cycle.clock, "now", return_value=self.now)]
        with patch.dict(os.environ, {}, clear=False):
            for p in ps: p.start()
            try: return cycle.cycle(self.root, now=self.now), calls
            finally: [p.stop() for p in reversed(ps)]
    def test_macro_failure_and_disable_switches(self):
        boom = lambda _, **kw: (_ for _ in ()).throw(RuntimeError("BLS_UNAVAILABLE"))
        res15, c15 = self._run_cycle(boom, self.sec_run)
        self.assertEqual((res15["status"], c15[-1]), ("PUBLISHED_READBACK_CONFIRMED", "sync:" + self.sec_run.name))
        self.now = datetime(2026, 11, 26, 17, 2, tzinfo=timezone.utc); res17, c17 = self._run_cycle(boom, self.opt_run)
        self.assertEqual((res17["status"], res17["options_published"], c17[-1]), ("PUBLISHED_READBACK_CONFIRMED", True, "sync:" + self.opt_run.name))
        for k in ("V343_OPTIONS_DISABLED", "V344_MACRO_DISABLED"):
            with patch.dict(os.environ, {k: "1"}, clear=False): self.assertFalse(cycle.real_macro(self.root))
        with patch.dict(os.environ, {"V343_OPTIONS_DISABLED": "0", "V344_MACRO_DISABLED": "0"}, clear=False), patch.object(cycle, "invoke_step", side_effect=subprocess.TimeoutExpired(["py"], 10)):
            self.assertFalse(cycle.real_macro(self.root, seconds=10))

if __name__ == "__main__": unittest.main()
