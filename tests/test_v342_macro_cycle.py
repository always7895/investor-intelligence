"""V344: macro industry product in the v3.4.2 seal and cycle. Offline only: fixtures, patched steps, no network, no KV."""
from __future__ import annotations
import json
import os
import subprocess
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import macro_rotation_fixture as macro_fix
import sealed_product_policy as products
import v342_cadence as cadence
import v342_cycle as cycle
import v342_put_ledger as pl
import v342_sec_seal as seal

FIXTURE = ROOT / "tests/golive/fixtures/kv-prior/k013.bin"
OPT = json.dumps({"schema": "v213-options-v2", "generated_at": "2026-11-26T09:00:00Z", "options": {"AAOI": {}, "SIVE.ST": {}}}, separators=(",", ":"))
COV = json.dumps({"schema": "v213-options-coverage-v2", "generated_at": "2026-11-26T09:00:00Z"}, separators=(",", ":"))


def fresh_report(now: datetime) -> dict:
    report = json.loads(FIXTURE.read_bytes())
    stamp = (now - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    report["coverage"]["sec_identity_retrieved_at"] = stamp
    report["coverage"]["sec_annual_retrieved_at"] = stamp
    return report


class MacroSealTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.now = datetime.now(timezone.utc).replace(microsecond=0)
        self.stamp = self.now.strftime("%Y-%m-%dT%H:%M:%SZ")
        self.today = self.now.strftime("%Y-%m-%d")
        self.report = fresh_report(self.now)
        out = self.base / "data/v342-sec-core/output"
        for p in (patch.object(seal, "SCRATCH", self.base), patch.object(seal, "OUT", out)):
            p.start()
            self.addCleanup(p.stop)

    def write_rotation(self, doc: dict):
        path = seal.macro_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")

    def test_macro_body_seals_built_product_under_100kb_without_potential_ranking(self):
        self.write_rotation(macro_fix.rotation(count=5, as_of=self.today))
        body = seal.macro_body(self.stamp)
        self.assertIsNotNone(body)
        assert body is not None
        self.assertLessEqual(len(body.encode("utf-8")), seal.MACRO_BODY_MAX_BYTES)
        parsed = json.loads(body)
        self.assertEqual(parsed["title"], "TOP5產業總覽")
        self.assertEqual(parsed["status"], "ADMITTED_TOP5")
        self.assertEqual(len(parsed["industries"]), 5)
        self.assertEqual(len(parsed["deep_analyses"]), 5)
        self.assertEqual(parsed["data_basis"]["as_of"], self.today)
        self.assertIsNone(parsed["potential_ranking"])

    def test_macro_body_drops_deep_analyses_when_over_100kb_and_returns_none_if_still_over_or_missing(self):
        # Missing rotation file -> None (seals hold)
        self.assertIsNone(seal.macro_body(self.stamp))
        # Padded deep analysis > 100 KB -> drops deep_analyses and still seals overview <= 100 KB
        self.write_rotation(macro_fix.rotation(count=5, as_of=self.today, pad=110_000))
        trimmed = seal.macro_body(self.stamp)
        self.assertIsNotNone(trimmed)
        assert trimmed is not None
        self.assertLessEqual(len(trimmed.encode("utf-8")), seal.MACRO_BODY_MAX_BYTES)
        parsed = json.loads(trimmed)
        self.assertEqual(parsed["deep_analyses"], {})
        self.assertEqual(len(parsed["industries"]), 5)
        # Corrupt file -> None, never raises
        seal.macro_file().write_text("{not-json", encoding="utf-8")
        self.assertIsNone(seal.macro_body(self.stamp))

    def test_write_run_keeps_15_and_17_object_counts_and_cadence_put_bounds(self):
        self.write_rotation(macro_fix.rotation(count=5, as_of=self.today))
        for lazy, expected_count, expected_market in (
            ({}, 15, 0),
            ({"v213:options:v2": OPT, "v213:options-coverage:v1": COV}, 17, 6),
        ):
            directory, count = seal.write_run(self.report, b"report", self.now, lazy, salt=f"m{expected_count}")
            self.assertEqual(count, expected_count)
            objects = json.loads((directory / "objects.json").read_text(encoding="utf-8"))
            pointer = json.loads((directory / "pointer.raw.json").read_text(encoding="utf-8"))
            summary = json.loads((directory / "summary.json").read_text(encoding="utf-8"))
            self.assertTrue(summary["macro_body_sealed"])
            self.assertGreater(summary["macro_body_bytes"], 0)
            self.assertLessEqual(summary["macro_body_bytes"], seal.MACRO_BODY_MAX_BYTES)
            macro_key = f"snapshot:{pointer['run_id']}:v213:macro-industry:latest"
            self.assertEqual(json.loads(objects[macro_key])["title"], "TOP5產業總覽")
            plan = products.write_plan(objects, pointer, {}, self.now, attempts=3)
            self.assertEqual(plan["counts"], {"ranking": cadence.RANKING_PUTS_PER_CYCLE, "market": expected_market})
            _, _, ranking = cycle.valid_plan(directory)
            self.assertEqual(ranking, 48)


class MacroCycleFallbackTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "V213Runtime"
        self.root.mkdir(parents=True)
        self.now = datetime(2026, 11, 26, 9, 2, tzinfo=timezone.utc)
        pl.init(pl.ledger_path(self.root), self.now)
        pl.enable(self.root, self.now)
        self.report = fresh_report(datetime.now(timezone.utc).replace(microsecond=0))
        with patch.object(seal, "SCRATCH", self.root), patch.object(seal, "OUT", self.root / "data/v342-sec-core/output"):
            self.sec_run, _ = seal.write_run(self.report, b"sec", datetime.now(timezone.utc).replace(microsecond=0), {})
            self.opt_run, _ = seal.write_run(
                self.report,
                b"opt",
                datetime.now(timezone.utc).replace(microsecond=0),
                {"v213:options:v2": OPT, "v213:options-coverage:v1": COV},
                salt="opt",
            )

    def _run_cycle(self, macro_fn, assembled_run: Path):
        calls = []
        patches = [
            patch.object(cycle, "runtime_root", return_value=self.root),
            patch.object(cycle, "config", return_value={}),
            patch.object(cycle, "real_refresh", lambda _: calls.append("refresh")),
            patch.object(cycle, "real_macro", macro_fn),
            patch.object(cycle, "real_options", lambda _, **kw: calls.append("options") or False),
            patch.object(cycle, "real_assemble", lambda _: calls.append("assemble") or assembled_run),
            patch.object(cycle, "upload_option_blobs", lambda r, run: calls.append("blobs") or True),
            patch.object(cycle, "actual_sync", lambda r, run: calls.append("sync:" + run.name) or {
                "status": "PUBLISHED_READBACK_CONFIRMED", "pointer_state": "READBACK_CONFIRMED", "real_sync": True}),
            patch.object(cycle.clock, "now", return_value=self.now),
        ]
        with patch.dict(os.environ, {}, clear=False):
            for p in patches:
                p.start()
            try:
                return cycle.cycle(self.root, now=self.now), calls
            finally:
                for p in reversed(patches):
                    p.stop()

    def test_macro_builder_failure_never_blocks_15_or_17_object_seal(self):
        def boom(_, **kw):
            raise RuntimeError("BLS_UNAVAILABLE")

        res15, calls15 = self._run_cycle(boom, self.sec_run)
        self.assertEqual(res15["status"], "PUBLISHED_READBACK_CONFIRMED")
        self.assertEqual(calls15[-1], "sync:" + self.sec_run.name)

        # Fresh ledger for second slot at 17:02Z with 17-object option seal
        self.now = datetime(2026, 11, 26, 17, 2, tzinfo=timezone.utc)
        res17, calls17 = self._run_cycle(boom, self.opt_run)
        self.assertEqual(res17["status"], "PUBLISHED_READBACK_CONFIRMED")
        self.assertTrue(res17["options_published"])
        self.assertEqual(calls17[-1], "sync:" + self.opt_run.name)

    def test_real_macro_honors_disable_switches_and_swallows_subprocess_timeout(self):
        with patch.dict(os.environ, {"V343_OPTIONS_DISABLED": "1"}, clear=False):
            self.assertFalse(cycle.real_macro(self.root))
        with patch.dict(os.environ, {"V344_MACRO_DISABLED": "1"}, clear=False):
            self.assertFalse(cycle.real_macro(self.root))
        with patch.dict(os.environ, {"V343_OPTIONS_DISABLED": "0", "V344_MACRO_DISABLED": "0"}, clear=False), \
                patch.object(cycle, "invoke_step", side_effect=subprocess.TimeoutExpired(["py"], 10)):
            self.assertFalse(cycle.real_macro(self.root, seconds=10))


if __name__ == "__main__":
    unittest.main()
