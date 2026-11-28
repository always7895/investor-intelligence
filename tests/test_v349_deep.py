"""v3.4.9 (8): the per-company deep block `dc` is built from sourced caches only, rides inside the existing company blob (no new blob), is dropped first when
the blob would grow, and a missing or broken source leaves its key out instead of raising."""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import v345_view_models as vm  # noqa: E402
import v349_seal_blocks as blocks  # noqa: E402
from test_v347_seal_blocks import LEOPOLD  # noqa: E402

NOW = datetime(2026, 11, 28, 4, 0, tzinfo=timezone.utc)
REPORT = json.loads((ROOT / "tests/golive/fixtures/kv-prior/k013.bin").read_bytes())
EVENTS = {"retrieved_at": "2026-11-28T01:00:00Z", "events": [
    {"symbol": "LITE", "market": "US", "published_on": "2026-11-02", "source_url": "https://www.sec.gov/Archives/edgar/data/0001633978/000119312526442758/d163169dex991.htm",
     "headline_zh": "LITE 與 MRVL 公布全股票合併計畫（待核准）", "status": "PRIMARY_REVIEWED"},
    {"symbol": "LITE", "market": "US", "published_on": "2026-11-20", "source_url": "https://www.sec.gov/Archives/edgar/data/1633978/000119312526000001/x8k.htm", "headline_zh": "SEC 公告（內容待查）", "status": "PRIMARY_METADATA_ONLY"},
    {"symbol": "LITE", "market": "US", "published_on": "2026-11-10", "source_url": "https://example.com/x", "headline_zh": "第三則", "status": "PRIMARY_METADATA_ONLY"},
    {"symbol": "2330.TW", "market": "TW", "published_on": "2026-11-27", "source_url": "https://openapi.twse.com.tw/v1/x", "headline_zh": "交易所公告（內容待查）", "status": "PRIMARY_METADATA_ONLY"}]}


class Root:
    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "config").mkdir()
        (self.root / "data/cache").mkdir(parents=True)
        for name in ("bottleneck-layers-v3.json", "corporate-actions-v1.json"):
            shutil.copy(ROOT / "config" / name, self.root / "config" / name)

    def put(self, name, doc):
        (self.root / "data/cache" / name).write_text(json.dumps(doc), encoding="utf-8")


class Sources(unittest.TestCase):
    def setUp(self):
        self.r = Root()
        self.addCleanup(self.r.tmp.cleanup)

    def test_each_source_gives_only_what_it_states(self):
        self.r.put("leopold_13f_t10_latest.json", LEOPOLD)
        self.r.put("public_event_research_latest.json", EVENTS)
        self.assertEqual(blocks.f13(self.r.root, NOW)["SHAZ"], ["2026-09-30", "ADD", 0.4957, 440000000])
        self.assertEqual(blocks.f13(self.r.root, NOW)["MU"], ["2026-09-30", "EXIT", -1.0, 5570000000])   # an exit shows the value it had before
        new = {"ticker": "FRMI", "qoq": {"key": "FRMI", "ticker": "FRMI", "action": "NEW", "shares_change_pct": None, "value_after_usd": 3e7, "value_before_usd": 0.0}}
        bad = {"ticker": "BAD", "qoq": {"key": "BAD", "ticker": "BAD", "action": "ADD", "shares_change_pct": 0.1}}
        self.r.put("leopold_13f_t10_latest.json", {**LEOPOLD, "positions": LEOPOLD["positions"] + [new, bad]})
        got = blocks.f13(self.r.root, NOW)
        self.assertEqual(got["FRMI"], ["2026-09-30", "NEW", None, 30000000])                           # a NEW position has no prior shares: no percentage is invented
        self.assertNotIn("BAD", got)                                                                    # a malformed row loses only itself
        self.assertIn("SHAZ", got)
        ev = blocks.events(self.r.root, NOW)["LITE"]
        self.assertEqual([e[0] for e in ev], ["2026-11-20", "2026-11-10"])                              # newest first, at most two
        self.assertEqual((ev[0][2], ev[0][3], ev[1][2]), ("1633978/000119312526000001/x8k.htm", 0, None))   # a non-EDGAR source carries no link
        self.assertIsNone(blocks.events(self.r.root, NOW)["2330.TW"][0][2])
        act = blocks.actions(self.r.root, NOW)
        self.assertEqual((act["LITE"][0], act["LITE"][1], act["LITE"][3]), ("ALL_STOCK", "PENDING", "MRVL"))
        self.assertEqual(act["MOD"][:4], ["DISTRIBUTION", "CLOSED", "2026-10-01", "THRM"])
        self.assertEqual(blocks.layers(self.r.root)["MU"][0], "memory")

    def test_deep_cards_keep_only_names_with_a_sourced_key_and_never_raise(self):
        self.r.put("leopold_13f_t10_latest.json", {**LEOPOLD, "refresh_status": "PARTIAL"})     # withheld
        (self.r.root / "data/cache/public_event_research_latest.json").write_text("{broken", encoding="utf-8")
        got = blocks.deep_cards(self.r.root, NOW, ["MU", "LITE", "NOPE"])
        self.assertEqual(sorted(got), ["LITE", "MU"])                                            # layer + registry only
        self.assertEqual(set(got["MU"]), {"ly"})
        self.assertEqual(set(got["LITE"]), {"ly", "ca"})
        self.assertEqual(blocks.deep_cards(Path(self.r.tmp.name) / "absent", NOW, ["MU"]), {})
        old = {**EVENTS, "retrieved_at": "2026-11-01T00:00:00Z"}
        self.r.put("public_event_research_latest.json", old)
        self.assertEqual(blocks.events(self.r.root, NOW), {})                                    # older than 7 days: no event is claimed


class Blob(unittest.TestCase):
    def build(self, deep):
        return vm.build_view_model_lazy(REPORT, report_body=json.dumps(REPORT), option_lazy={}, deep=deep)

    def test_dc_rides_inside_the_company_blob_and_adds_no_blob(self):
        tickers = [r["ticker"] for r in REPORT["universe"]]
        plain, rich = self.build(None), self.build({tickers[0]: {"ly": ["memory", "記憶體"]}})
        self.assertEqual(set(plain), set(rich))
        cards = json.loads(rich[vm.VM_COMPANY_KEY])["cards"]
        self.assertEqual(cards[tickers[0]]["dc"], {"ly": ["memory", "記憶體"]})
        self.assertTrue(all("dc" not in c for k, c in cards.items() if k != tickers[0]))
        base = json.loads(plain[vm.VM_COMPANY_KEY])["cards"]
        self.assertEqual({k: {a: b for a, b in c.items() if a != "dc"} for k, c in cards.items()}, base)   # every existing card field is unchanged

    def test_an_oversize_dc_is_dropped_first_and_the_blob_stays_within_the_limit(self):
        tickers = [r["ticker"] for r in REPORT["universe"]]
        got = self.build({t: {"ev": [["2026-11-01", "x" * 40, None, 0]], "pad": "x" * 3000} for t in tickers})
        self.assertEqual(set(got), set(self.build(None)))
        self.assertTrue(all("dc" not in c for c in json.loads(got[vm.VM_COMPANY_KEY])["cards"].values()))
        self.assertTrue(all(len(b.encode()) <= vm.VM_BLOB_MAX_BYTES for b in got.values()))


if __name__ == "__main__":
    unittest.main()
