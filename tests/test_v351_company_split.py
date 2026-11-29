"""v3.5.1 M2: the company blob is split into core and deep keys; each is SHA-deduped, judged on its own, the old single blob stays sealable (rollback flag)."""
from __future__ import annotations

import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import v342_cadence as cadence  # noqa: E402
import v345_view_models as vm  # noqa: E402
from test_v35_kv_budget import PLAN_CAP, project_day  # noqa: E402

REPORT = json.loads((ROOT / "tests/golive/fixtures/kv-prior/k013.bin").read_bytes())
TOP = [str(r["ticker"]).upper() for r in REPORT["ranks"]]
DEEP = {TOP[0]: {"f13": ["2026-09-30", "ADD", 0.1, 1000]}, TOP[1]: {"ly": ["L1", "光通訊"]}}
MX = {TOP[0]: {"roic": [22.1, "2026-09-03", "2026-10-09"], "dr": [29.4, "2026-09-03", "2026-10-09"], "fm": "NO_CAPEX_TAG", "r2": [57.4, "2026-11-27", "2026-11-27"],
               "pc": [8.1, "2026-09-03", "2026-10-09"], "roe": "EQUITY_NONPOSITIVE"}}


def build(report=REPORT, **kw):
    return vm.build_view_model_lazy(report, report_body=json.dumps(report), option_lazy={}, **kw)


class Split(unittest.TestCase):
    def test_split_adds_exactly_one_key_and_moves_dc_out_of_the_cards(self):
        old, new = build(deep=DEEP), build(deep=DEEP, split=True)
        self.assertEqual(set(new) - set(old), {vm.VM_COMPANY_DEEP_KEY})
        self.assertEqual(set(old) - set(new), set())
        self.assertIn('"dc":', old[vm.VM_COMPANY_KEY])             # rollback shape: dc inline, what a v3.5.0.x Worker reads
        self.assertNotIn('"dc":', new[vm.VM_COMPANY_KEY])
        deep = json.loads(new[vm.VM_COMPANY_DEEP_KEY])
        self.assertEqual((deep["schema"], deep["as_of"], deep["cards"]), (vm.VM_COMPANY_DEEP_SCHEMA, REPORT["generated_at"][:10], DEEP))
        self.assertNotIn("report_sha256", deep)                    # judged on its own: no digest of any other key
        self.assertEqual(len([k for k in new if k.startswith("v213:vm:")]), cadence.VIEW_MODEL_BLOBS)
        self.assertTrue(all(len(b.encode()) <= vm.VM_BLOB_MAX_BYTES for b in new.values()))

    def test_every_key_is_sha_deduped_across_slots_of_one_day(self):
        later = copy.deepcopy(REPORT)
        later["generated_at"] = REPORT["generated_at"][:10] + "T23:59:00Z"
        a, b = build(deep=DEEP, split=True), build(later, deep=DEEP, split=True)
        self.assertEqual(a[vm.VM_COMPANY_DEEP_KEY], b[vm.VM_COMPANY_DEEP_KEY])      # same content, same day: the same sha256, not PUT again
        self.assertNotEqual(a[vm.VM_COMPANY_KEY], b[vm.VM_COMPANY_KEY])             # the core carries its own generated_at
        changed = build(deep={**DEEP, TOP[2]: {"ly": ["L2", "x"]}}, split=True)
        self.assertEqual(a[vm.VM_COMPANY_KEY], changed[vm.VM_COMPANY_KEY])          # a deep change never re-PUTs the core
        self.assertNotEqual(a[vm.VM_COMPANY_DEEP_KEY], changed[vm.VM_COMPANY_DEEP_KEY])

    def test_no_deep_data_or_an_oversize_deep_seals_no_deep_key_and_the_core_is_unharmed(self):
        for deep in (None, {}, {TOP[0]: {"pad": "x" * 120_000}}):
            got = build(deep=deep, split=True)
            self.assertNotIn(vm.VM_COMPANY_DEEP_KEY, got)
            self.assertIn(vm.VM_COMPANY_KEY, got)
        self.assertNotIn('"bd":', build(deep={TOP[0]: {"pad": "x" * 120_000}}, badges={TOP[0]: ["13F"]}, split=True)[vm.VM_TOP20_KEY])   # no deep line, so no marker

    def test_a_marker_survives_when_the_deep_blob_exists(self):
        self.assertIn('"bd":', build(deep=DEEP, badges={TOP[0]: ["13F"]}, split=True)[vm.VM_TOP20_KEY])

    def test_metrics_ride_in_the_existing_blobs_without_a_new_key(self):
        plain, rich = build(split=True), build(metrics=MX, split=True)
        self.assertEqual(set(plain), set(rich))
        card = json.loads(rich[vm.VM_COMPANY_KEY])["cards"][TOP[0]]
        self.assertEqual(card["mx"], MX[TOP[0]])
        row = json.loads(rich[vm.VM_TOP20_KEY])["rows"][0]
        self.assertEqual(row["mx"], {"roic": 22.1, "dr": 29.4, "fm": "NO_CAPEX_TAG", "r2": 57.4, "pc": 8.1})    # value or reason only, ROE stays on the card
        self.assertNotIn("mx", json.loads(rich[vm.VM_TOP20_KEY])["rows"][1])
        self.assertTrue(all(len(b.encode()) <= vm.VM_BLOB_MAX_BYTES for b in rich.values()))

    def test_oversize_metrics_are_dropped_not_sealed_and_never_add_a_shard(self):
        fat = {t: {"roic": "X" * 5000} for t in TOP}
        got = build(metrics=fat, split=True)
        self.assertEqual(set(got), set(build(split=True)))

    def test_the_projected_day_with_the_third_view_model_blob_stays_below_550(self):
        worst = project_day(prices=True, weekly_identity=True)
        self.assertLess(worst, 550)
        self.assertLessEqual(worst, PLAN_CAP)
        self.assertEqual(cadence.PUTS_PER_CYCLE, cadence.RANKING_PUTS_PER_CYCLE + (cadence.OPTION_BLOBS + cadence.VIEW_MODEL_BLOBS + cadence.PRICE_BLOBS) * cadence.RETRY_ATTEMPTS)
        self.assertEqual(sum(cadence.NAMED_PARTITIONS_WORST.values()), 600)     # the named partitions still add up to the unchanged market/other budget
        self.assertGreaterEqual(cadence.NAMED_PARTITIONS_WORST["estimate_blobs"], (cadence.SCHEDULED_MAX + cadence.RECOVERY_MAX) * 11 * cadence.RETRY_ATTEMPTS)

    def test_the_deep_key_is_whitelisted_by_every_lazy_key_pattern(self):
        for rel in ("cloud/src/v213/snapshot-seal.ts", "scripts/fetch_live_public_snapshot.py", "scripts/stage_sealed_replay.py"):
            self.assertIn("company-deep:v1", (ROOT / rel).read_text(encoding="utf-8"), rel)

    def test_the_seal_defaults_split_and_metrics_on_with_an_env_off_switch(self):
        self.assertEqual(cadence.V351_SEAL_FLAGS, ("V351_SPLIT_COMPANY", "V351_SEAL_METRICS"))
        import os
        from unittest import mock
        self.assertTrue(all(cadence.v346_flag(f) for f in cadence.V351_SEAL_FLAGS))
        with mock.patch.dict(os.environ, {"V351_SPLIT_COMPANY": "0"}):
            self.assertFalse(cadence.v346_flag("V351_SPLIT_COMPANY"))


if __name__ == "__main__":
    unittest.main()
