"""v3.4.8 T13: reviewed non-US identity rows sealed as `lk` inside company view-model blob."""
from __future__ import annotations
import json, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT / "scripts"))
import nonus_lookup_t13 as t13, v345_view_models as vm  # noqa: E402

REPORT = json.loads((ROOT / "tests/golive/fixtures/kv-prior/k013.bin").read_bytes())
UNIVERSE = [str(r["ticker"]) for r in REPORT["universe"]]
GOLDEN = ROOT / "tests/fixtures/v348-lookup-lk.json"
HITS = [("IQE", "IQE.L", "UK"), ("IQE.L", "IQE.L", "UK"), ("SIVE", "SIVE.ST", "SWEDEN"), ("SIVE.ST", "SIVE.ST", "SWEDEN"), ("SIVERS", "SIVE.ST", "SWEDEN"),
        ("IBIDEN", "4062.T", "JAPAN"), ("TAIYOYUDEN", "6976.T", "JAPAN"), ("SKHY", "000660.KS", "KOREA"), ("SAMSUNG", "005930.KS", "KOREA"),
        ("ESMT", "3006.TW", "TAIWAN"), ("ALCHIP", "3661.TW", "TAIWAN"), ("HPS.A", "HPS-A.TO", "CANADA"), ("HPS-A", "HPS-A.TO", "CANADA")]

def resolve(rows, token):
    up = token.upper(); hits = [r for r in rows if r["s"] == up] or [r for r in rows if up in r["a"]]
    return hits[0] if len(hits) == 1 else None

class Lookup(unittest.TestCase):
    block = t13.build(UNIVERSE)

    def test_golden_file_is_the_builder_output(self):
        self.assertEqual(json.loads(GOLDEN.read_text(encoding="utf-8")), self.block)

    def test_fixed_non_us_hit_list_resolves_and_the_six_markets_are_present(self):
        rows = self.block["rows"]
        for token, symbol, market in HITS:
            row = resolve(rows, token); self.assertEqual((row["s"], row["k"]) if row else None, (symbol, market), token)
        self.assertTrue({"UK", "SWEDEN", "JAPAN", "KOREA", "TAIWAN", "CANADA"} <= {r["k"] for r in rows})
        self.assertEqual((next(r for r in rows if r["s"] == "IQE.L")["cv"], next(r for r in rows if r["s"] == "SIVE.ST")["cv"]), (0, 1))
        self.assertTrue(all(r["i"] is None for r in rows)); self.assertIsNone(resolve(rows, "ZZZZ"))

    def test_identity_shard_row_wins_over_the_reviewed_spelling_and_other_markets_do_not_mix(self):
        identity = {"symbol_shards": {"S": {"rows": [["SIVE", "NASDAQ STOCKHOLM", "SWEDEN", "Sweden", "Sivers Semiconductors AB", None, "COMMON_STOCK", "SEK", 4, None]]},
                                      "5": {"rows": [["5351", "TSE", "JAPAN", "Japan", "SHINAGAWA REFRA", None, "COMMON_STOCK", "JPY", 6, None],
                                                     ["5351", "TPEX", "TAIWAN", "Taiwan", "鈺創科技股份有限公司", None, "COMMON_STOCK", "TWD", 3, None]]}}}
        rows = {r["s"]: r for r in t13.build(UNIVERSE, identity)["rows"]}
        self.assertEqual((rows["SIVE.ST"]["n"], rows["SIVE.ST"]["src"], rows["5351.TWO"]["x"], rows["5351.TWO"]["c"], t13.build([], None, {})["rows"]),
                         ("Sivers Semiconductors AB", "REVIEWED+ID_SHARD", "TPEX", "TWD", []))

    def test_rides_in_the_company_blob_without_a_new_blob_and_is_dropped_when_it_does_not_fit(self):
        plain = vm.build_company_view_models(REPORT, report_sha256="a" * 64, option_index={})
        rich = vm.build_company_view_models(REPORT, report_sha256="a" * 64, option_index={}, lookup=self.block)
        self.assertEqual((set(plain), json.loads(rich[vm.VM_COMPANY_KEY])["lk"]), (set(rich), self.block))
        self.assertTrue(all(len(b.encode()) <= vm.VM_BLOB_MAX_BYTES for b in rich.values()))
        self.assertEqual(vm.build_company_view_models(REPORT, report_sha256="a" * 64, option_index={}, lookup={"v": 1, "pad": "x" * vm.VM_BLOB_MAX_BYTES}), plain)

if __name__ == "__main__": unittest.main()
