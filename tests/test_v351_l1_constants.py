"""R30 F1: the PUT-count constants of the L1 harness equal what the seal really produces for the L1 fixture (no L1 run needed)."""
from __future__ import annotations

import json
import re
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import v342_cadence as cadence  # noqa: E402
import v345_view_models as vm  # noqa: E402
import v349_seal_blocks as blocks349  # noqa: E402

REPORT = json.loads((ROOT / "tests/golive/fixtures/kv-prior/k013.bin").read_bytes())
SRC = (ROOT / "tests/golive/run_l1.py").read_text(encoding="utf-8")


def constant(name: str) -> int:
    return int(re.search(rf"^{name} = (\d+)", SRC, re.M).group(1))


class L1Constants(unittest.TestCase):
    def test_view_model_blob_count_is_what_the_fixture_seal_produces(self):
        tickers = [str(r["ticker"]).upper() for r in REPORT["universe"]]
        deep = blocks349.deep_cards(ROOT, datetime(2026, 11, 28, 1, 0, tzinfo=timezone.utc), tickers, {}, {})
        self.assertEqual(len([t for t, dc in (deep or {}).items() if dc]), len(tickers))   # 61 / 61 names have a layer, so every card has dc
        sealed = vm.build_view_model_lazy(REPORT, report_body=json.dumps(REPORT), option_lazy={}, deep=deep, split=cadence.v346_flag("V351_SPLIT_COMPANY"))
        self.assertEqual(len([k for k in sealed if k.startswith("v213:vm:")]), constant("VIEW_MODEL_BLOBS"))

    def test_first_cycle_puts_and_reserved_tries_follow_the_cadence_constants(self):
        self.assertEqual(constant("VIEW_MODEL_BLOBS"), cadence.VIEW_MODEL_BLOBS)
        self.assertEqual(constant("RESERVED_TRIES_PER_SLOT"), cadence.PUTS_PER_CYCLE)
        self.assertIn("FIRST_CYCLE_PUTS = 16 + VIEW_MODEL_BLOBS", SRC)   # 15 objects + pointer + the view-model blobs = 19
        self.assertEqual(16 + constant("VIEW_MODEL_BLOBS"), 19)
        self.assertEqual(constant("VIEW_MODEL_BLOBS_MAX"), cadence.VIEW_MODEL_BLOBS_MAX)
        self.assertEqual(16 + constant("VIEW_MODEL_BLOBS_MAX"), 21)


class FlagPolicy(unittest.TestCase):
    def test_every_seal_flag_is_classified_for_the_l1_c19_gate(self):
        # R30 F8: the c19 gate cannot see flags read through cadence.v346_flag(name), so the policy file is checked here
        names = json.loads((ROOT / "tests/golive/flag-policy.json").read_text(encoding="utf-8"))["names"]
        for flag in (*cadence.V346_SEAL_FLAGS, *cadence.V351_SEAL_FLAGS, "V347_SEAL_EXTRAS"):
            self.assertEqual(names.get(flag, {}).get("class"), "optional_step_skip", flag)


if __name__ == "__main__":
    unittest.main()
