"""R30 F2: the split stays on; the rollback advice is the RUNBOOK 7.1 -> 7.2 -> 7.3 -> 7.4 order, and no text still promises a flag switch before a Worker rollback."""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNBOOK = (ROOT / "RUNBOOK-V342.md").read_text(encoding="utf-8")
WORDS = re.compile(r"V351_SPLIT_COMPANY=0[^\n]{0,160}(?:before (?:a|any) Worker rollback|set it before)|(?:before (?:a|any) Worker rollback)[^\n]{0,60}V351_SPLIT_COMPANY", re.I)


class RollbackRule(unittest.TestCase):
    def test_the_runbook_has_the_v351_rule_with_the_whole_order_and_the_reason(self):
        rule = RUNBOOK[RUNBOOK.index("**v3.5.1 rule (M2"):RUNBOOK.index("**v3.5.0 rule (T16)")]
        for needle in ("company-deep", "7.1", "7.1b", "7.2", "7.3", "7.4", "never the Worker alone", "Never run 7.3 before 7.2", "rejects the whole seal", "no production switch"):
            self.assertIn(needle, rule)

    def test_the_per_cycle_budget_sentence_matches_the_cadence_constants(self):
        # R31 G4
        import sys
        sys.path.insert(0, str(ROOT / "scripts"))
        import v342_cadence as cadence
        line = next(l for l in RUNBOOK.splitlines() if "Per-cycle PUT budget is" in l)
        sentence = line[line.index("Per-cycle PUT budget is"):][:200]
        self.assertIn(f"budget is {cadence.PUTS_PER_CYCLE} retry-inclusive", sentence)
        self.assertIn(f"{cadence.VIEW_MODEL_BLOBS} view models", sentence)
        self.assertEqual(cadence.PUTS_PER_CYCLE, 96)

    def test_no_file_still_claims_a_flag_switch_before_a_worker_rollback(self):
        stale = []
        for rel in ("CHANGELOG.md", "scripts/v342_cadence.py", "scripts/v342_sec_seal.py", "scripts/v345_view_models.py", "cloud/test/v351-payload-contract.test.ts",
                    "cloud/test/v347-payload-contract.test.ts", "RUNBOOK-V342.md"):
            if WORDS.search((ROOT / rel).read_text(encoding="utf-8")):
                stale.append(rel)
        self.assertEqual(stale, [])


if __name__ == "__main__":
    unittest.main()
