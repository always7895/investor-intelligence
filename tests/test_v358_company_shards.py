"""v3.5.8 O3: the company view model is split into 2 or 3 hash-routed shards of <= 60 KB, sealed together; shard 0 keeps the old key."""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import v345_view_models as vm  # noqa: E402

REPORT = json.loads((ROOT / "tests/golive/fixtures/kv-prior/k013.bin").read_bytes())
TICKERS = [str(r["ticker"]).upper() for r in REPORT["universe"]]
LK = {"v": 1, "rows": [{"s": s, "n": "Test", "x": "KRX", "c": "KRW", "k": "KR", "i": None, "a": [], "src": "X", "cv": 0} for s in ("000660.KS", "005930.KS", "ENR.DE", "IQE.L", "SIVE.ST", "3661.TW")]}


def build(pad: int, lookup=None):
    deep = {t: {"pad": "x" * pad} for t in TICKERS}   # dc rides inline in the cards when not split: a size dial
    return vm.build_company_view_models(REPORT, report_sha256="a" * 64, option_index={}, deep=deep, lookup=lookup)


def cards_of(blobs):
    return {t: c for body in blobs.values() for t, c in json.loads(body)["cards"].items()}


class Shards(unittest.TestCase):
    def test_the_routing_matches_the_worker_fixture(self):   # cloud/test/v358-company-shards.test.ts pins the same figures
        for s, two, three in (("MU", 1, 2), ("AAOI", 0, 1), ("SIVE.ST", 1, 0), ("000660.KS", 0, 2), ("2330.TW", 1, 0), ("NVDA", 0, 0)):
            self.assertEqual((vm.company_shard_of(s, 2), vm.company_shard_of(s.lower(), 3)), (two, three))

    def test_small_universe_stays_one_key(self):
        got = build(10)
        self.assertEqual(set(got), {vm.VM_COMPANY_KEY})
        self.assertNotIn("route", json.loads(got[vm.VM_COMPANY_KEY]))

    def test_a_split_is_always_the_fixed_three_shards_each_within_60kb_and_complete(self):
        for pad in (1000, 2000):   # 2 and 3 shards were needed by size before; the count is fixed now, so a symbol never moves when the pool grows
            got = build(pad, LK)
            self.assertEqual(list(got), list(vm.VM_COMPANY_SHARD_KEYS[:vm.COMPANY_SHARDS]))   # s0 keeps the old key, contiguous
            self.assertTrue(all(len(b.encode()) <= vm.COMPANY_SHARD_MAX_BYTES for b in got.values()))
            self.assertEqual(sorted(cards_of(got)), sorted(TICKERS))                # every card exactly once
            for idx, (key, body) in enumerate(got.items()):
                doc = json.loads(body)
                self.assertEqual((doc["shard_index"], doc["shard_count"], doc["route"]), (idx, 3, vm.COMPANY_ROUTE))
                self.assertEqual(doc["evicted"], {})                                 # the container key the dynamic pool fills later
                self.assertEqual(doc["schema"], vm.VM_COMPANY_SCHEMA)                # the card schema is unchanged: only the container is new
                self.assertTrue(all(vm.company_shard_of(t, 3) == idx for t in doc["cards"]))   # deterministic by symbol
                rows = [r["s"] for r in doc.get("lk", {}).get("rows", [])]
                if idx == 0:
                    self.assertEqual(rows, [r["s"] for r in LK["rows"]])             # shard 0 keeps every row (aliases, a v3.5.7 Worker reads only it)
                else:
                    self.assertEqual(rows, [r["s"] for r in LK["rows"] if vm.company_shard_of(r["s"], 3) == idx])   # one shard answers card and lookup of its own symbols
            self.assertEqual({json.loads(b)["generated_at"] for b in got.values()}, {REPORT["generated_at"]})   # one seal run, one clock
            self.assertEqual({json.loads(b)["report_sha256"] for b in got.values()}, {"a" * 64})

    def test_every_shard_is_a_blob_of_the_one_sealed_run_and_the_pointer_is_last(self):
        import tempfile
        from datetime import datetime, timedelta, timezone
        from unittest.mock import patch
        import sealed_product_policy as products
        import v342_sec_seal as seal
        now = datetime.now(timezone.utc).replace(microsecond=0)
        report = json.loads(json.dumps(REPORT))
        stamp = (now - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
        report["coverage"]["sec_identity_retrieved_at"] = report["coverage"]["sec_annual_retrieved_at"] = stamp
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            out = base / "data/v342-sec-core/output"
            with patch.object(seal, "SCRATCH", base), patch.object(seal, "OUT", out),                     patch.object(seal, "OPTIONS_FILE", base / "data/v342-options/m.json"), patch.object(seal, "OPTIONS_FILTERED", out / "filtered.json"):
                lazy = {k: json.dumps({"a": i}) for i, k in enumerate(vm.VM_COMPANY_SHARD_KEYS[:3])}
                directory, count = seal.write_run(report, b"report-bytes", now, lazy, "")
                objects = json.loads((directory / "objects.json").read_text(encoding="utf-8"))
                pointer = json.loads((directory / "pointer.raw.json").read_text(encoding="utf-8"))
        parts = products.parts(objects, pointer)
        self.assertEqual(set(parts["lazy"]), set(lazy))                              # all three are members of the one manifest
        self.assertEqual(parts["manifest"]["run_id"], pointer["run_id"])
        plan = products.write_plan(objects, pointer, {}, now, attempts=3)
        self.assertEqual(plan["counts"]["market"], 3 * 3)
        self.assertTrue(all(k.startswith("blob:v1:") for k in list(objects)[:3]))    # the shard blobs are PUT first, then the seal ...
        self.assertTrue(list(objects)[-1].endswith(":v213:snapshot-seal:v1"))
        self.assertNotIn("snapshot:current", objects)                                # ... and the pointer (pointer.raw.json) is moved LAST by sync_sealed_snapshot_kv, after readback

    def test_deterministic_and_too_big_for_three_is_refused(self):
        self.assertEqual(build(1000), build(1000))
        deep = {t: {"pad": "x" * 2800} for t in TICKERS}
        self.assertEqual(vm._company_blobs(REPORT, report_sha256="a" * 64, option_index={}, deep=deep), {})   # > 3 x 60 KB: never a 4th key
        self.assertEqual(set(build(2800)), {vm.VM_COMPANY_KEY})                                               # the builder falls back to the plain variant
        self.assertLessEqual(vm.COMPANY_SHARDS_MAX, len(vm.VM_COMPANY_SHARD_KEYS))


if __name__ == "__main__":
    unittest.main()
