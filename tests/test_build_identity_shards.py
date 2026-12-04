"""Identity shards for LINE stock lookup (synthetic feeds only; no network)."""
from __future__ import annotations
import io, json, sys, tempfile, unittest, zipfile
from datetime import datetime, timezone
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT / "scripts"))
import build_identity_shards as shards, publish_sealed_snapshot as publisher  # noqa: E402

NASDAQ = ("Symbol|Security Name|Market Category|Test Issue|Financial Status|Round Lot Size|ETF|NextShares\n" + "".join(f"N{i:03d}|Synthetic {i} Inc. - Common Stock|Q|N|N|100|N|N\n" for i in range(3000))
          + "AAPL|Apple Inc. - Common Stock|Q|N|N|100|N|N\nNVDA|NVIDIA Corporation - Common Stock|Q|N|N|100|N|N\nZTST|Test issue|Q|Y|N|100|N|N\nFile Creation Time: 0926202601:00|||||||\n").encode()
OTHER = ("ACT Symbol|Security Name|Exchange|CQS Symbol|ETF|Round Lot Size|Test Issue|NASDAQ Symbol\n" + "".join(f"O{i:03d}|Other {i} Corp|N|O{i:03d}|N|100|N|O{i:03d}\n" for i in range(3000))).encode()
TWSE = json.dumps([{"公司代號": f"{1000 + i}", "公司名稱": f"合成公司{i}股份有限公司", "公司簡稱": f"合成{i}"} for i in range(800)] + [{"公司代號": "2330", "公司名稱": "台灣積體電路製造股份有限公司", "公司簡稱": "台積電"}], ensure_ascii=False).encode()
TPEX = json.dumps([{"SecuritiesCompanyCode": f"{6000 + i}", "CompanyName": f"櫃買合成{i}", "CompanyAbbreviation": f"櫃{i}"} for i in range(600)], ensure_ascii=False).encode()
nordic = lambda count, extra=None: json.dumps({"data": {"instrumentListing": {"rows": [{"symbol": f"S{i:03d}", "fullName": f"Svensk {i}", "currency": "SEK", "assetClass": "SHARES"} for i in range(count)] + (extra or [])}}}).encode()

def xlsx(rows: list[list[str]]) -> bytes:
    cells, buf = "".join("<row>" + "".join(f'<c t="inlineStr"><is><t>{escape(v)}</t></is></c>' for v in row) + "</row>" for row in rows), io.BytesIO()
    with zipfile.ZipFile(buf, "w") as book: book.writestr("xl/worksheets/sheet1.xml", f'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>{cells}</sheetData></worksheet>')
    return buf.getvalue()

JPX = xlsx([["Effective Date", "Local Code", "Name (English)", "Section/Products"]] + [["20260831", f"J{i:03d}", f"JAPAN SYNTH {i}", "Prime Market (Domestic)"] for i in range(3000)] + [["20260831", "4062", "IBIDEN CO.,LTD.", "Prime Market (Domestic)"], ["20260831", "2330", "Forside Co.,Ltd.", "Growth Market"]])
KRX = ("<table><tr><th>회사명</th><th>시장구분</th><th>종목코드</th></tr>" + "".join(f"<tr><td>합성{i}</td><td>유가</td><td>{100000 + i:06d}</td></tr>" for i in range(1500)) + "<tr><td>삼성전자</td><td>유가</td><td>005930</td></tr><tr><td>코넥스사</td><td>코넥스</td><td>999999</td></tr></table>").encode("euc-kr")
EURONEXT = ("\ufeffName;ISIN;Symbol;Market;Currency\n" + "".join(f"SYN{i};FR{i:010d};SY{i};Euronext Paris;EUR\n" for i in range(800)) + "SOITEC;FR0013227113;SOI;Euronext Paris;EUR\nSOITEC;FR0013227113;2SOI;Trading After Hours;EUR\n").encode("utf-8")
lse = lambda n, extra=None: json.dumps([{"content": [{"name": "priceexplorersearch", "value": {"content": (extra or []) + [{"tidm": f"L{i}", "issuername": f"LONDON {i} PLC", "description": f"LONDON {i} PLC ORD 1P", "category": "EQUITY", "currency": "GBX", "lastprice": 100 + i, "percentualchange": 0.5} for i in range(n)]}}]}]).encode()
IQE = {"tidm": "IQE", "issuername": "IQE PLC", "description": "IQE PLC ORD 1P", "category": "EQUITY", "currency": "GBX", "lastprice": 46.4, "percentualchange": 5.3348}
FEEDS = {"lse-main-market": lse(800), "lse-aim": lse(400, [IQE, {**IQE, "tidm": "SMSN", "issuername": "SAMSUNG ELECTRONICS CO LTD", "description": "SAMSUNG ELECTRONICS CO LD GDR (EACH REP 25 COM STK)"}]),
         "jpx-listed": JPX, "krx-listed": KRX, "euronext-equities": EURONEXT, "nasdaq-listed": NASDAQ, "other-us-listed": OTHER, "twse-listed": TWSE, "tpex-listed": TPEX,
         "nasdaq-stockholm-main": nordic(250, [{"symbol": "SIVE", "fullName": "Sivers Semiconductors", "currency": "SEK", "assetClass": "SHARES"}]), "nasdaq-stockholm-first-north": nordic(150)}
fetch = lambda url: next(body for feed, body in FEEDS.items() if shards.FEEDS[feed] == url)
def fetch_or_fail(url: str) -> bytes:
    if (body := next((b for f, b in FEEDS.items() if shards.FEEDS[f] == url), None)) is None: raise OSError("synthetic outage")
    return body

class IdentityShardTests(unittest.TestCase):
    def test_layout_parsing_and_exclusions(self):
        doc = shards.build(fetch, datetime(2026, 9, 26, 1, tzinfo=timezone.utc), zh=({}, None)); sym = doc["symbol_shards"]
        for b, row in (("S", ["SIVE", "NASDAQ STOCKHOLM", "SWEDEN", "Sweden", "Sivers Semiconductors", None, "COMMON_STOCK", "SEK", 4, None]),
                       ("2", ["2330", "TWSE", "TAIWAN", "Taiwan", "台灣積體電路製造股份有限公司", "台積電", "COMMON_STOCK", "TWD", 2, ["台積電", "TWSE"]]),
                       ("4", ["4062", "TSE", "JAPAN", "Japan", "IBIDEN CO.,LTD.", None, "COMMON_STOCK", "JPY", 6, None]), ("0", ["005930", "KRX", "KOREA", "Korea", "삼성전자", "삼성전자", "COMMON_STOCK", "KRW", 7, None]),
                       ("S", ["SOI", "EURONEXT PARIS", "EUROPE", "France", "SOITEC", None, "COMMON_STOCK", "EUR", 8, None]), ("I", ["IQE", "LSE", "UK", "United Kingdom", "IQE PLC", None, "COMMON_STOCK", "GBX", 10, None])):
            self.assertIn(row, sym[b]["rows"])
        self.assertFalse(any(row[0] == "ZTST" for row in sym["Z"]["rows"]) if "Z" in sym else False)
        self.assertTrue(all(row[0][0] == b or b == "_" for b, sh in sym.items() for row in sh["rows"]))
        self.assertFalse(any(row[0] in ("999999", "2SOI") for sh in sym.values() for row in sh["rows"]))
        self.assertEqual((next(r for r in sym["S"]["rows"] if r[0] == "SMSN")[6], doc["skipped_optional_feeds"]), ("ADR", []))
        self.assertIn(["台積電", "2", "2330", "TWSE"], doc["name_shards"][str(shards.fnv1a_utf16("台積電") % 16)]["rows"])

    def test_sourced_zh_names_optional_hash_fail_and_lazy(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "zh.json"
            p.write_text(json.dumps({"schema": "v213-zh-names-v1", "generated_at": "2026-09-26T00:00:00Z", "names": {"KOREA:005930": ["三星電子", "ZHWIKI"], "SWEDEN:SIVE": ["不可信", "MACHINE"], "JAPAN:4062": ["x" * 41, "ZHWIKI"]}}, ensure_ascii=False), encoding="utf-8")
            zh = shards.load_zh_names(p)
        self.assertEqual(zh[0], {"KOREA:005930": ["三星電子", "ZHWIKI"]})
        doc = shards.build(fetch, datetime(2026, 9, 26, 1, tzinfo=timezone.utc), zh=zh); rows = {r[0]: r for sh in doc["symbol_shards"].values() for r in sh["rows"]}
        self.assertEqual((rows["005930"][9], rows["SIVE"][9], doc["zh_names"]["rows"]), (["三星電子", "ZHWIKI"], None, 1))
        self.assertIn(["三星電子", "0", "005930", "KRX"], doc["name_shards"][str(shards.fnv1a_utf16("三星電子") % 16)]["rows"])
        saved = FEEDS.pop("lse-aim")
        try: opt = shards.build(fetch_or_fail, zh=({}, None))
        finally: FEEDS["lse-aim"] = saved
        self.assertEqual((opt["skipped_optional_feeds"], len(opt["feeds"]), shards.fnv1a_utf16("台積電"), shards.fnv1a_utf16("abc")), (["lse-aim"], len(shards.FEEDS) - 1, 1342269639, 440920331))
        saved2 = FEEDS["twse-listed"]; FEEDS["twse-listed"] = b"[]"
        try:
            with self.assertRaisesRegex(shards.IdentityShardError, "IDENTITY_FEED_TOO_SMALL twse-listed"): shards.build(fetch, zh=({}, None))
        finally: FEEDS["twse-listed"] = saved2
        doc2 = shards.build(fetch, datetime.now(timezone.utc), zh=({}, None))
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "identity.json"; p.write_bytes(shards.dumps(doc2).encode("utf-8")); lazy = publisher.lazy_identity_bodies(p, datetime.now(timezone.utc))
            self.assertIn("v213:identity:v2:sym:S", lazy)
            self.assertEqual((len(lazy), publisher.lazy_identity_bodies(p, datetime(2027, 1, 1, tzinfo=timezone.utc))), (len(doc2["symbol_shards"]) + len(doc2["name_shards"]) + len(doc2["token_shards"]), {}))

if __name__ == "__main__": unittest.main()
