"""v3.6.0 T05 (sealed side): every view-model blob the publisher seals is scanned for denylist (config/denylist-v1.json)."""
from __future__ import annotations
import copy, json, re, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT / "scripts")); sys.path.insert(0, str(ROOT / "tests"))
import estimate_ladders as el, v345_view_models as vm  # noqa: E402
from test_v346_estimate_ladders import AS_OF, FIXTURE  # noqa: E402

POLICY = json.loads((ROOT / "config/denylist-v1.json").read_text(encoding="utf-8")); WORDS = [re.compile(w) for w in POLICY["words"]]
REPORT = json.loads((ROOT / "tests/golive/fixtures/kv-prior/k013.bin").read_bytes()); TICKERS = [str(r["ticker"]).upper() for r in REPORT["ranks"]]
LOOKUP = json.loads((ROOT / "tests/fixtures/v348-lookup-lk.json").read_text(encoding="utf-8"))

def violations(node, path="$", parent=""):
    out = []
    if isinstance(node, dict):
        for key, value in node.items():
            here = f"{path}.{key}"
            if key in POLICY["keys"]: out.append(f"key {here}")
            elif key in POLICY["null_only_keys"] and parent != "cov" and not (value is None or (isinstance(value, dict) and value.get("v") is None)): out.append(f"figure {here}")
            out += violations(value, here, key)
    elif isinstance(node, list):
        for i, value in enumerate(node): out += violations(value, f"{path}[{i}]", parent)
    elif isinstance(node, str): out += [f"word {w.pattern} at {path}" for w in WORDS if w.search(node)]
    return out

def hostile_block():
    block = copy.deepcopy(el.build_all(FIXTURE, AS_OF)["blocks"]["MU"]); block["px"] = {"v": "QUOTED", "label": "P/S", "h12": [10, 20, 30], "h6": [8, 12, 16]}; return block

def blobs(**kw):
    return vm.build_view_model_lazy(REPORT, report_body=json.dumps(REPORT), option_lazy={}, ladders={t: hostile_block() for t in TICKERS}, lookup=LOOKUP, **kw)

class Denylist(unittest.TestCase):
    def test_every_sealed_view_is_clean(self):
        for split in (False, True):
            sealed = blobs(split=split, deep={TICKERS[0]: {"ly": ["L1", "光通訊"]}}, badges={TICKERS[0]: ["13F"]}); self.assertGreaterEqual(len(sealed), 2)
            for key, body in sealed.items():
                with self.subTest(key=key, split=split): self.assertEqual(violations(json.loads(body)), [])
    def test_every_other_sealed_blob_of_a_real_prior_seal_is_clean(self):
        scanned = 0
        for f in sorted((ROOT / "tests/golive/fixtures/kv-prior").glob("k*.bin")):
            try: doc = json.loads(f.read_bytes().decode("utf-8"))
            except ValueError: continue
            scanned += 1; self.assertEqual(violations(doc), [], f.name)
        self.assertGreaterEqual(scanned, 10)
    def test_the_fed_figure_really_was_a_model_price_return(self):
        self.assertIsNotNone(hostile_block()["px"]["v"]); sealed = json.loads(blobs()[vm.VM_COMPANY_KEY])["cards"][TICKERS[0]]["estimate_ladders"]
        self.assertEqual(sealed["px"], {"v": None, "reason": vm.PX_WITHDRAWN})
    def test_it_fails_on_an_injected_banned_key_figure_or_word(self):
        top = {k: json.loads(b) for k, b in blobs().items()}[vm.VM_TOP20_KEY]
        for mutate, needle in ((lambda d: d["rows"][0].update(target_price=123.0), "key $.rows[0].target_price"), (lambda d: d["rows"][0].update(growth_score=9.9), "key $.rows[0].growth_score"), (lambda d: d["rows"][0].setdefault("est", {}).update(px=["QUOTED", 18]), "figure $.rows[0].est.px"), (lambda d: d["rows"][0].update(note="SEC 成長分 80"), "word 成長分")):
            bad = copy.deepcopy(top); mutate(bad); self.assertTrue(any(needle in v for v in violations(bad)), needle)
        self.assertEqual(violations({"x": "非目標價"}), []); self.assertEqual(violations({"score": 61.2}), [])
    def test_the_wire_score_is_the_only_score_in_the_seal(self):
        self.assertIn("score", POLICY["wire_keys"]); self.assertIn("score", json.loads(blobs()[vm.VM_TOP20_KEY])["rows"][0])
if __name__ == "__main__": unittest.main()