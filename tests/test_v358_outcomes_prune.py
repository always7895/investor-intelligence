"""v3.5.8 R2 m1: the v3.4.2 cycle wrote data/v342-publication/outcomes/<hex>.json on every publication and nothing deleted it."""
from __future__ import annotations
import os, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import v342_cycle as cycle


class PruneOutcomes(unittest.TestCase):
    def test_keeps_only_the_newest_and_never_touches_other_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            made = []
            for i in range(14):
                p = folder / ("%032x.json" % (i + 1))
                p.write_text("{}", encoding="utf-8")
                os.utime(p, (1000 + i, 1000 + i))
                made.append(p)
            others = [folder / "notes.json", folder / ("%032x.json.bak" % 1), folder / "sub"]
            others[0].write_text("{}"); others[1].write_text("{}"); others[2].mkdir()
            self.assertEqual(cycle.prune_outcomes(folder, 9), 5)
            self.assertEqual([p.exists() for p in made], [False] * 5 + [True] * 9)   # the 9 newest stay
            self.assertTrue(all(p.exists() for p in others))
            self.assertEqual(cycle.prune_outcomes(folder, 9), 0)                      # idempotent
            self.assertEqual(cycle.OUTCOMES_KEPT, 10)

    def test_the_cycle_prunes_before_it_writes_its_own_receipt(self):
        text = (Path(cycle.__file__)).read_text(encoding="utf-8")
        body = text[text.index("def actual_sync"):]
        self.assertLess(body.index("prune_outcomes(outcome.parent,OUTCOMES_KEPT-1)"), body.index('args=["sync_sealed_snapshot_kv.py"'))


if __name__ == "__main__":
    unittest.main()
