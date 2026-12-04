"""Sourced Chinese company names: zh-tw display titles, Wikidata labels fallback, official overrides (no network)."""
from __future__ import annotations
import json, sys, tempfile, unittest, urllib.parse
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT / "scripts"))
import build_zh_names as zh  # noqa: E402
EX = "http://www.wikidata.org/entity/"
BINDINGS = [{"ex": EX + "Q82059", "ticker": "NVDA", "title": "英伟达", "tw": "輝達"}, {"ex": EX + "Q82059", "ticker": "MU", "title": "美光科技", "tw": "美光記憶台"},
            {"ex": EX + "Q13677", "ticker": "AMD", "title": "AMD", "tw": "超微半導體"}, {"ex": EX + "Q13677", "ticker": "COHR", "title": "Coherent, Inc."},
            {"ex": EX + "Q495372", "ticker": "005930", "title": "三星電子", "pub": "1"}, {"ex": EX + "Q495372", "ticker": "005930", "title": "三星集团"},
            {"ex": EX + "Q495372", "ticker": "000001", "title": "甲公司"}, {"ex": EX + "Q495372", "ticker": "000001", "title": "乙公司"},
            {"ex": EX + "Q217475", "ticker": "8035", "title": "東京威力科創股份有限公司"}] + [{"ex": EX + "Q82059", "ticker": f"X{i}"} for i in range(1000)]
DISPLAY = {"英伟达": "<span>輝達</span>", "美光科技": "美光科技", "AMD": "AMD", "Coherent, Inc.": "Coherent, Inc.", "甲公司": "甲公司", "乙公司": "乙公司", "三星電子": "三星電子", "三星集团": "三星集團", "東京威力科創股份有限公司": "東京威力科創股份有限公司"}

def fetch(url: str) -> bytes:
    if url.startswith(zh.SPARQL): return json.dumps({"results": {"bindings": [{k: {"value": v} for k, v in r.items()} for r in BINDINGS]}}).encode("utf-8")
    return json.dumps({"parse": {"displaytitle": DISPLAY[urllib.parse.unquote(url.split("&page=", 1)[1])]}}, ensure_ascii=False).encode("utf-8")

class ZhNameTests(unittest.TestCase):
    def test_sources_order_cleaning_and_title_cache(self):
        doc, cache = zh.build(fetch, datetime(2026, 9, 26, tzinfo=timezone.utc), cache={}, official={"US:AMD": ["超微半導體", "OFFICIAL"]})
        names = doc["names"]
        for k, v in (("US:NVDA", ["輝達", "ZHWIKI"]), ("US:MU", ["美光科技", "ZHWIKI"]), ("US:AMD", ["超微半導體", "OFFICIAL"]), ("KOREA:005930", ["三星電子", "ZHWIKI"]), ("JAPAN:8035", ["東京威力科創", "ZHWIKI"])):
            self.assertEqual(names[k], v)
        self.assertNotIn("US:COHR", names); self.assertNotIn("KOREA:000001", names); self.assertEqual(doc["stats"]["ambiguous_dropped"], 1); self.assertIn("英伟达", cache)
        c2: dict = {}
        self.assertEqual(zh.build(fetch, datetime(2026, 9, 26, tzinfo=timezone.utc), cache=c2, max_parse=2, official={})[0]["stats"]["rendered_this_run"], 2)
        self.assertEqual(zh.build(fetch, datetime(2026, 9, 26, tzinfo=timezone.utc), cache=c2, max_parse=100, official={})[0]["stats"]["rendered_this_run"], len(DISPLAY) - 2)

    def test_listing_keys_symbol_lookup_and_contested_keys(self):
        self.assertEqual([zh.listing_key(s) for s in ("SIVE.ST", "VOLV-B.ST", "BRK-B", "5351.TWO", "000660.KS", "0700.HK")], ["SWEDEN:SIVE", "SWEDEN:VOLV B", "US:BRK.B", "TAIWAN:5351", "KOREA:000660", "HK:0700"])
        row = lambda sym, v, m, n, cl, zp: [sym, v, m, "Country", n, None, cl, "USD", 0, zp]
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp); id1, nm1 = t / "i1.json", t / "n1.json"
            id1.write_text(json.dumps({"symbol_shards": {"5": {"rows": [["5351", "TPEX", "TAIWAN", "Taiwan", "鈺創科技股份有限公司", "鈺創", "COMMON_STOCK", "TWD", 3, ["鈺創", "TPEX"]]]}}}, ensure_ascii=False), encoding="utf-8")
            nm1.write_text(json.dumps({"names": {"US:NVDA": ["輝達", "ZHWIKI"]}}, ensure_ascii=False), encoding="utf-8")
            self.assertEqual(zh.names_for(["5351.TWO", "NVDA", "SIVE.ST"], id1, nm1), {"5351.TWO": ["鈺創", "TPEX"], "NVDA": ["輝達", "ZHWIKI"]})
            id2, nm2 = t / "i2.json", t / "n2.json"
            id2.write_text(json.dumps({"symbol_shards": {"A": {"rows": [
                row("ACME", "NASDAQ", "US", "Acme Orbit", "COMMON_STOCK", ["頂點", "ZHWIKI"]), row("ACME", "NASDAQ", "US", "Acme Orbit ETF", "ETF", ["頂點基金", "ZHWIKI"]),
                row("CLEAN", "NASDAQ", "US", "Clean Corp", "COMMON_STOCK", ["乾淨", "ZHWIKI"]), row("NONAME", "NASDAQ", "US", "No Name", "COMMON_STOCK", None),
                row("MU", "NASDAQ", "US", "Micron", "COMMON_STOCK", ["假美光", "ZHWIKI"]), row("MU", "NASDAQ", "US", "Micron Alt", "ETF", ["別名美光", "ZHWIKI"]),
                row("ONLYSECOND", "NASDAQ", "US", "Only Second", "COMMON_STOCK", None), row("ONLYSECOND", "NASDAQ", "US", "Only Second B", "ETF", ["第二", "ZHWIKI"]),
                row("TWOVENUE", "NASDAQ", "US", "Two Venue", "COMMON_STOCK", ["雙場一", "ZHWIKI"]), row("TWOVENUE", "NYSE", "US", "Two Venue B", "COMMON_STOCK", ["雙場二", "ZHWIKI"])]}}}, ensure_ascii=False), encoding="utf-8")
            nm2.write_text(json.dumps({"names": {"US:ACME": ["快取頂點", "ZHWIKI"], "US:CLEAN": ["快取乾淨", "ZHWIKI"], "US:NONAME": ["快取無名", "ZHWIKI"], "US:ONLYSECOND": ["快取第二", "ZHWIKI"]}}, ensure_ascii=False), encoding="utf-8")
            found = zh.names_for(["ACME", "CLEAN", "NONAME", "MU", "ONLYSECOND", "TWOVENUE"], id2, nm2)
            self.assertNotIn("ACME", found); self.assertNotIn("ONLYSECOND", found)
            for k, v in (("CLEAN", ["乾淨", "ZHWIKI"]), ("NONAME", ["快取無名", "ZHWIKI"]), ("MU", ["美光科技", "ZHWIKI"]), ("TWOVENUE", ["雙場一", "ZHWIKI"])): self.assertEqual(found[k], v)

    def test_official_entries_and_wiki_source_validation(self):
        entries = json.loads(zh.OFFICIAL.read_text(encoding="utf-8"))["names"]; self.assertTrue(entries)
        for e in entries: self.assertTrue(e["source_url"].startswith("https://"), e); self.assertIsNotNone(zh.clean_name(e["name_zh"]), e)
        official = zh.load_official()
        self.assertEqual((len(official), official["US:SNDK"], official["US:MU"], official["US:LITE"][1]), (len(entries), ["晟碟", "ZHWIKI"], ["美光科技", "ZHWIKI"], "OFFICIAL"))
        with tempfile.TemporaryDirectory() as tmp:
            nm = Path(tmp) / "names.json"; nm.write_text(json.dumps({"names": {"US:MU": ["美光記憶台", "WIKIDATA_LABEL"], "US:NVDA": ["輝達", "ZHWIKI"]}}, ensure_ascii=False), encoding="utf-8")
            self.assertEqual(zh.names_for(["MU", "NVDA", "SNDK", "4062.T"], Path(tmp) / "absent.json", nm), {"MU": ["美光科技", "ZHWIKI"], "NVDA": ["輝達", "ZHWIKI"], "SNDK": ["晟碟", "ZHWIKI"], "4062.T": ["揖斐電", "OFFICIAL"]})
            bad = Path(tmp) / "bad.json"; bad.write_text(json.dumps({"names": [{"market": "US", "symbol": "X", "name_zh": "某公司", "source": "ZHWIKI", "source_url": "https://example.com/x"}]}, ensure_ascii=False), encoding="utf-8")
            with self.assertRaises(ValueError): zh.load_official(bad)

if __name__ == "__main__": unittest.main()
