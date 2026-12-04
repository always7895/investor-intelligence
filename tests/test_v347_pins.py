"""v3.4.7 N01: every file the v3.4.2 SEC core pins byte for byte still has the pinned hash."""
from __future__ import annotations
import hashlib, json, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]

class PinTests(unittest.TestCase):
    def test_every_pinned_file_matches_its_pin(self):
        pins = json.loads((ROOT / "config" / "v342-original-dependency-pins.json").read_text(encoding="utf-8"))["pinned_hashes"]; self.assertTrue(pins)
        for name, pinned in pins.items(): self.assertEqual(hashlib.sha256((ROOT / name).read_bytes()).hexdigest(), pinned, f"{name} drifted from its pin; move the change to a new module")
if __name__ == "__main__": unittest.main()