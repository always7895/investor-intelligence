"""v3.5.1: the seal script feeds the metrics (V351_SEAL_METRICS) and the company split (V351_SPLIT_COMPANY) into the view models and honours the env off switches."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import ladder_inputs  # noqa: E402
import v342_sec_seal as seal  # noqa: E402
import v345_view_models as vm  # noqa: E402
from test_v351_metrics import STOCKS, facts, flows  # noqa: E402

REPORT = json.loads((ROOT / "tests/golive/fixtures/kv-prior/k013.bin").read_bytes())
TOP = [str(r["ticker"]).upper() for r in REPORT["ranks"]]
NOW = datetime(2026, 11, 29, 9, 5, tzinfo=timezone.utc)
STAMP = NOW.strftime("%Y-%m-%dT%H:%M:%SZ")
PRICES = {"generated_at": STAMP, "symbols": {TOP[0]: {"price_state": "QUOTED", "cagr_2y": 0.25, "asof": "2026-11-27", "price": 10.0, "currency": "USD"}}}


class SealWiring(unittest.TestCase):
    def blocks(self, prices=PRICES):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "CIK1.json"
            path.write_text(json.dumps(facts(flows(), STOCKS)), encoding="utf-8")
            with mock.patch.object(ladder_inputs, "facts_index", return_value={TOP[0]: ("1", path)}):
                return seal.metric_blocks(REPORT, NOW, prices)

    def test_metrics_cover_every_name_of_the_universe_with_a_value_or_a_named_reason(self):
        got = self.blocks()
        self.assertEqual(set(got), {str(r["ticker"]).upper() for r in REPORT["universe"]})
        self.assertIsInstance(got[TOP[0]]["roic"], list)
        self.assertEqual(got[TOP[0]]["r2"][0], 25.0)
        other = got[TOP[1]]
        self.assertEqual({v for k, v in other.items() if k != "r2"}, {"NO_FACTS_FILE"})   # no companyfacts file: named, never blank
        self.assertTrue(all(isinstance(v, (list, str)) for r in got.values() for v in r.values()))

    def test_a_stale_price_document_gives_a_reason_not_a_stale_return(self):
        stale = {**PRICES, "generated_at": "2026-11-20T09:05:00Z"}
        self.assertEqual(self.blocks(stale)[TOP[0]]["r2"], "NO_PRICE_ROW")

    def test_env_off_switch_and_failures_return_none(self):
        with mock.patch.dict(os.environ, {"V351_SEAL_METRICS": "0"}):
            self.assertIsNone(self.blocks())
        with mock.patch.object(ladder_inputs, "facts_index", side_effect=RuntimeError("cache unreadable")):
            self.assertIsNone(seal.metric_blocks(REPORT, NOW, PRICES))

    def test_view_models_carry_the_metrics_and_the_split_follows_the_flag(self):
        mx = self.blocks()
        deep = {TOP[0]: {"ly": ["memory", "記憶體"]}}
        on = seal.view_model_lazy(REPORT, {}, deep=deep, metrics=mx, split=True)
        off = seal.view_model_lazy(REPORT, {}, deep=deep, metrics=mx, split=False)
        self.assertIn(vm.VM_COMPANY_DEEP_KEY, on)
        self.assertNotIn(vm.VM_COMPANY_DEEP_KEY, off)
        self.assertIn('"dc":', off[vm.VM_COMPANY_KEY])
        for body in (on, off):
            self.assertEqual(json.loads(body[vm.VM_COMPANY_KEY])["cards"][TOP[0]]["mx"]["roic"], mx[TOP[0]]["roic"])
            self.assertIn("roic", json.loads(body[vm.VM_TOP20_KEY])["rows"][0]["mx"])


if __name__ == "__main__":
    unittest.main()
