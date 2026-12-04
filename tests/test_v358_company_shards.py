"""v3.5.8 O3: company view model split into 3 hash-routed shards <= 60 KB, sealed together."""
from __future__ import annotations
import json, sys, tempfile, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT / "scripts"))
import sealed_product_policy as products, v342_sec_seal as seal, v345_view_models as vm  # noqa: E402

REPORT = json.loads((ROOT / "tests/golive/fixtures/kv-prior/k013.bin").read_bytes())
TICKERS = [str(r["ticker"]).upper() for r in REPORT["universe"]]
LK = {"v": 1, "rows": [{"s": s, "n": "Test", "x": "KRX", "c": "KRW", "k": "KR", "i": None, "a": [], "src": "X", "cv": 0} for s in ("000660.KS", "005930.KS", "ENR.DE", "IQE.L", "SIVE.ST", "3661.TW")]}
build = lambda pad, lookup=None: vm.build_company_view_models(REPORT, report_sha256="a" * 64, option_index={}, deep={t: {"pad": "x" * pad} for t in TICKERS}, lookup=lookup)
cards_of = lambda blobs: {t: c for body in blobs.values() for t, c in json.loads(body)["cards"].items()}

class Shards(unittest.TestCase):
    def test_the_routing_matches_the_worker_fixture(self):
        for s, two, three in (("MU", 1, 2), ("AAOI", 0, 1), ("SIVE.ST", 1, 0), ("000660.KS", 0, 2), ("2330.TW", 1, 0), ("NVDA", 0, 0)):
            self.assertEqual((vm.company_shard_of(s, 2), vm.company_shard_of(s.lower(), 3)), (two, three))
    def test_small_universe_stays_one_key(self):
        got = build(10); self.assertEqual(set(got), {vm.VM_COMPANY_KEY}); self.assertNotIn("route", json.loads(got[vm.VM_COMPANY_KEY]))
    def test_a_split_is_always_the_fixed_three_shards_each_within_60kb_and_complete(self):
        for pad in (1000, 2000):
            got = build(pad, LK); self.assertEqual((list(got), sorted(cards_of(got))), (list(vm.VM_COMPANY_SHARD_KEYS[:vm.COMPANY_SHARDS]), sorted(TICKERS)))
            self.assertTrue(all(len(b.encode()) <= vm.COMPANY_SHARD_MAX_BYTES for b in got.values()))
            for idx, body in enumerate(got.values()):
                doc = json.loads(body); self.assertEqual((doc["shard_index"], doc["shard_count"], doc["route"], doc["evicted"], doc["schema"]), (idx, 3, vm.COMPANY_ROUTE, {}, vm.VM_COMPANY_SCHEMA))
                self.assertTrue(all(vm.company_shard_of(t, 3) == idx for t in doc["cards"]))
                self.assertEqual([r["s"] for r in doc.get("lk", {}).get("rows", [])], [r["s"] for r in LK["rows"]] if idx == 0 else [r["s"] for r in LK["rows"] if vm.company_shard_of(r["s"], 3) == idx])
            self.assertEqual(({json.loads(b)["generated_at"] for b in got.values()}, {json.loads(b)["report_sha256"] for b in got.values()}), ({REPORT["generated_at"]}, {"a" * 64}))
    def test_every_shard_is_a_blob_of_the_one_sealed_run_and_the_pointer_is_last(self):
        now = datetime.now(timezone.utc).replace(microsecond=0); report = json.loads(json.dumps(REPORT))
        report["coverage"]["sec_identity_retrieved_at"] = report["coverage"]["sec_annual_retrieved_at"] = (now - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp); out = base / "data/v342-sec-core/output"
            with patch.object(seal, "SCRATCH", base), patch.object(seal, "OUT", out), patch.object(seal, "OPTIONS_FILE", base / "data/v342-options/m.json"), patch.object(seal, "OPTIONS_FILTERED", out / "filtered.json"):
                lazy = {k: json.dumps({"a": i}) for i, k in enumerate(vm.VM_COMPANY_SHARD_KEYS[:3])}
                d, _ = seal.write_run(report, b"report-bytes", now, lazy, ""); objects, pointer = json.loads((d / "objects.json").read_text(encoding="utf-8")), json.loads((d / "pointer.raw.json").read_text(encoding="utf-8"))
        parts, plan = products.parts(objects, pointer), products.write_plan(objects, pointer, {}, now, attempts=3)
        self.assertEqual((set(parts["lazy"]), parts["manifest"]["run_id"], plan["counts"]["market"]), (set(lazy), pointer["run_id"], 9))
        self.assertTrue(all(k.startswith("blob:v1:") for k in list(objects)[:3]) and list(objects)[-1].endswith(":v213:snapshot-seal:v1")); self.assertNotIn("snapshot:current", objects)
    def test_deterministic_and_too_big_for_three_is_refused(self):
        self.assertEqual(build(1000), build(1000)); self.assertEqual(vm._company_blobs(REPORT, report_sha256="a" * 64, option_index={}, deep={t: {"pad": "x" * 2800} for t in TICKERS}), {})
        self.assertEqual(set(build(2800)), {vm.VM_COMPANY_KEY}); self.assertLessEqual(vm.COMPANY_SHARDS_MAX, len(vm.VM_COMPANY_SHARD_KEYS))

if __name__ == "__main__": unittest.main()
