"""v3.4.6 (2b) card embedding: the estimate_ladders block rides in the existing company view-model blobs (no extra PUT)."""
from __future__ import annotations

import copy
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import estimate_ladders as el  # noqa: E402
import v342_cadence as cadence  # noqa: E402
import v345_collect as offslot  # noqa: E402
import v345_view_models as vm  # noqa: E402
from test_v35_kv_budget import PLAN_CAP, project_day  # noqa: E402
from test_v346_estimate_ladders import AS_OF, FIXTURE  # noqa: E402


class CardEmbedding(unittest.TestCase):
    REPORT = json.loads((ROOT / "tests/golive/fixtures/kv-prior/k013.bin").read_bytes())

    def blobs(self, ladders):
        return vm.build_company_view_models(self.REPORT, report_sha256="a" * 64, option_index={}, ladders=ladders)

    def tickers(self):
        return [str(r["ticker"]).upper() for r in self.REPORT["universe"]]

    def test_block_rides_in_existing_blobs_and_keeps_the_put_budget(self):
        block = el.build_all(FIXTURE, AS_OF)["blocks"]["MU"]
        plain, rich = self.blobs(None), self.blobs({t: block for t in self.tickers()})
        self.assertEqual(set(plain), set(rich))  # same keys: no extra PUT
        self.assertNotEqual(plain, rich)
        self.assertTrue(all(len(b.encode()) <= vm.VM_BLOB_MAX_BYTES for b in rich.values()))
        self.assertIn("estimate_ladders", json.loads(rich[vm.VM_COMPANY_KEY])["cards"][self.tickers()[0]])
        self.assertLessEqual(project_day(prices=True, weekly_identity=True), PLAN_CAP)
        self.assertEqual(cadence.VIEW_MODEL_BLOBS, 2)

    def test_oversized_block_is_dropped_not_sealed(self):
        self.assertEqual(self.blobs({t: {"pad": "x" * 60_000} for t in self.tickers()}), self.blobs(None))

    def test_idempotent_seal(self):
        block = el.build_all(FIXTURE, AS_OF)["blocks"]["MU"]
        self.assertEqual(self.blobs({t: block for t in self.tickers()}), self.blobs({t: copy.deepcopy(block) for t in self.tickers()}))

    def test_offslot_cache_roundtrip(self):
        now = datetime(2026, 11, 28, 6, 0, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as d:
            offslot.write_stamped_cache(Path(d), "estimate_ladders", el.build_all(FIXTURE, AS_OF), now=now, max_age_hours=24.0)
            self.assertEqual(len(offslot.load_fresh_cache(Path(d), "estimate_ladders", now + timedelta(hours=1))["payload"]["blocks"]), 61)
            self.assertIsNone(offslot.load_fresh_cache(Path(d), "estimate_ladders", now + timedelta(hours=30)))


if __name__ == "__main__":
    unittest.main()
