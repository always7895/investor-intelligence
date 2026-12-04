"""v3.4.9 (8): per-company deep block `dc` is sourced-only, rides inside the company blob, and never raises."""
from __future__ import annotations

import json, shutil, sys, tempfile, unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT / "scripts")); sys.path.insert(0, str(ROOT / "tests"))
import v345_view_models as vm, v349_seal_blocks as blocks  # noqa: E402
from test_v347_seal_blocks import LEOPOLD  # noqa: E402

NOW, REPORT = datetime(2026, 11, 28, 4, 0, tzinfo=timezone.utc), json.loads((ROOT / "tests/golive/fixtures/kv-prior/k013.bin").read_bytes())
EVENTS = {"retrieved_at": "2026-11-28T01:00:00Z", "events": [
    {"symbol": "LITE", "market": "US", "published_on": "2026-11-02", "source_url": "https://www.sec.gov/Archives/edgar/data/0001633978/000119312526442758/d163169dex991.htm", "headline_zh": "LITE 與 MRVL 公布全股票合併計畫（待核准）", "status": "PRIMARY_REVIEWED"},
    {"symbol": "LITE", "market": "US", "published_on": "2026-11-20", "source_url": "https://www.sec.gov/Archives/edgar/data/1633978/000119312526000001/x8k.htm", "headline_zh": "SEC 公告（內容待查）", "status": "PRIMARY_METADATA_ONLY"},
    {"symbol": "LITE", "market": "US", "published_on": "2026-11-10", "source_url": "https://example.com/x", "headline_zh": "第三則", "status": "PRIMARY_METADATA_ONLY"},
    {"symbol": "2330.TW", "market": "TW", "published_on": "2026-11-27", "source_url": "https://openapi.twse.com.tw/v1/x", "headline_zh": "交易所公告（內容待查）", "status": "PRIMARY_METADATA_ONLY"}]}

class Root:
    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name); (self.root / "config").mkdir(); (self.root / "data/cache").mkdir(parents=True)
        for name in ("bottleneck-layers-v3.json", "corporate-actions-v1.json"): shutil.copy(ROOT / "config" / name, self.root / "config" / name)
    def put(self, name, doc): (self.root / "data/cache" / name).write_text(json.dumps(doc), encoding="utf-8")

class Sources(unittest.TestCase):
    def setUp(self): self.r = Root(); self.addCleanup(self.r.tmp.cleanup)
    def test_sources_and_non_raising_deep_cards(self):
        self.r.put("leopold_13f_t10_latest.json", LEOPOLD); self.r.put("public_event_research_latest.json", EVENTS)
        self.assertEqual((blocks.f13(self.r.root, NOW)["SHAZ"], blocks.f13(self.r.root, NOW)["MU"]), (["2026-09-30", "ADD", 0.4957, 440000000], ["2026-09-30", "EXIT", -1.0, 5570000000]))
        new = {"ticker": "FRMI", "qoq": {"key": "FRMI", "ticker": "FRMI", "action": "NEW", "shares_change_pct": None, "value_after_usd": 3e7, "value_before_usd": 0.0}}
        bad = {"ticker": "BAD", "qoq": {"key": "BAD", "ticker": "BAD", "action": "ADD", "shares_change_pct": 0.1}}
        self.r.put("leopold_13f_t10_latest.json", {**LEOPOLD, "positions": LEOPOLD["positions"] + [new, bad]})
        got = blocks.f13(self.r.root, NOW); ev, act = blocks.events(self.r.root, NOW)["LITE"], blocks.actions(self.r.root, NOW)
        self.assertEqual((got["FRMI"], "BAD" in got, "SHAZ" in got), (["2026-09-30", "NEW", None, 30000000], False, True))
        self.assertEqual(([e[0] for e in ev], ev[0][2], ev[0][3], ev[1][2], blocks.events(self.r.root, NOW)["2330.TW"][0][2]), (["2026-11-20", "2026-11-10"], "1633978/000119312526000001/x8k.htm", 0, None, None))
        self.assertEqual((act["LITE"][0], act["LITE"][1], act["LITE"][3], act["MOD"][:4], blocks.layers(self.r.root)["MU"][0]), ("ALL_STOCK", "PENDING", "MRVL", ["DISTRIBUTION", "CLOSED", "2026-10-01", "THRM"], "memory"))
        self.r.put("leopold_13f_t10_latest.json", {**LEOPOLD, "refresh_status": "PARTIAL"}); (self.r.root / "data/cache/public_event_research_latest.json").write_text("{broken", encoding="utf-8")
        got = blocks.deep_cards(self.r.root, NOW, ["MU", "LITE", "NOPE"])
        self.assertEqual((sorted(got), set(got["MU"]), set(got["LITE"]), blocks.deep_cards(Path(self.r.tmp.name) / "absent", NOW, ["MU"])), (["LITE", "MU"], {"ly"}, {"ly", "ca"}, {}))
        self.r.put("public_event_research_latest.json", {**EVENTS, "retrieved_at": "2026-11-01T00:00:00Z"}); self.assertEqual(blocks.events(self.r.root, NOW), {})

class BlobAndBadges(unittest.TestCase):
    build = staticmethod(lambda deep: vm.build_view_model_lazy(REPORT, report_body=json.dumps(REPORT), option_lazy={}, deep=deep))
    def test_dc_blob_and_drop_and_badges(self):
        tickers, top = [r["ticker"] for r in REPORT["universe"]], [r["ticker"] for r in REPORT["ranks"]]
        plain, rich = self.build(None), self.build({tickers[0]: {"ly": ["memory", "記憶體"]}})
        cards, base = json.loads(rich[vm.VM_COMPANY_KEY])["cards"], json.loads(plain[vm.VM_COMPANY_KEY])["cards"]
        self.assertEqual((set(plain), cards[tickers[0]]["dc"], all("dc" not in c for k, c in cards.items() if k != tickers[0])), (set(rich), {"ly": ["memory", "記憶體"]}, True))
        self.assertEqual({k: {a: b for a, b in c.items() if a != "dc"} for k, c in cards.items()}, base)
        dropped = self.build({t: {"ev": [["2026-11-01", "x" * 40, None, 0]], "pad": "x" * 3000} for t in tickers})
        self.assertTrue(set(dropped) == set(plain) and all("dc" not in c for c in json.loads(dropped[vm.VM_COMPANY_KEY])["cards"].values()) and all(len(b.encode()) <= vm.VM_BLOB_MAX_BYTES for b in dropped.values()))
        for dc, exp in ((None, []), ({"ly": ["memory", "x"]}, []), ({"f13": ["2026-09-30", "ADD", 0.1, 1]}, ["13F"]), ({"atm": {"sh": ["S-3", "2026-06-01", "5/1/a.htm", 5e8]}}, []), ({"atm": {"p": ["2026-10-01", "5/1/a.htm", 0, None]}}, []), ({"atm": {"p": ["2026-10-01", "5/1/a.htm", 1, None]}}, ["ATM"]), ({"atm": {"q": ["2026-11-05", None, 1.0, "tag", None]}}, ["ATM"]), ({"ca": ["ALL_STOCK", "PENDING", None, "MRVL", None]}, ["MA"]), ({"on": [["2026-11-20", "s", 1.0, None, "5/1/a.htm"]], "ma": [["425", "2026-11-02", "5/1/a.htm"]], "f13": ["2026-09-30", "ADD", 0.1, 1]}, ["13F", "MA", "ORD"])):
            self.assertEqual(blocks.badges(dc), exp)
        plain_vm, rich_vm = vm.build_view_model_lazy(REPORT, report_body=json.dumps(REPORT), option_lazy={}), vm.build_view_model_lazy(REPORT, report_body=json.dumps(REPORT), option_lazy={}, badges={top[0]: ["13F", "ORD"], "NOT_A_ROW": ["ATM"]})
        before, after = json.loads(plain_vm[vm.VM_TOP20_KEY]), json.loads(rich_vm[vm.VM_TOP20_KEY])
        self.assertEqual((set(plain_vm), after["rows"][0]["bd"], all("bd" not in r for r in after["rows"][1:]), [{k: v for k, v in r.items() if k != "bd"} for r in after["rows"]]), (set(rich_vm), ["13F", "ORD"], True, before["rows"]))
        kw = dict(report_body=json.dumps(REPORT), option_lazy={}, badges={top[0]: ["13F"]})
        kept = vm.build_view_model_lazy(REPORT, deep={top[0]: {"f13": ["2026-09-30", "ADD", 0.1, 1]}}, **kw)
        self.assertTrue('"dc":' in kept[vm.VM_COMPANY_KEY] and json.loads(kept[vm.VM_TOP20_KEY])["rows"][0]["bd"] == ["13F"])
        ov = vm.build_view_model_lazy(REPORT, deep={top[0]: {"pad": "x" * 120_000}}, **kw)
        self.assertTrue('"dc":' not in "".join(ov.values()) and all("bd" not in r for r in json.loads(ov[vm.VM_TOP20_KEY])["rows"]))

def cycle(expiry="2026-12-18", dte=20, iv=0.5, delta=0.3, basis="QUOTED_IV", roles=("CONSERVATIVE", "BALANCED")):
    return {"expiry": expiry, "dte": dte, "suggestions": [{"role": r, "iv": None if iv is None else iv + i / 100, "delta": delta + i / 100, "delta_basis": basis} for i, r in enumerate(roles)]}
OPTION_DOC = {"options": {"AAA": {"weekly": cycle("2026-11-30", 2), "monthly": cycle()}, "BBB": {"weekly": {"unavailable": "Nasdaq 期權鏈讀取失敗"}, "monthly": cycle(iv=None, basis="HISTORICAL_VOL")}, "CCC": {"weekly": {"expiry": "2026-11-30", "dte": 2, "suggestions": []}, "monthly": {"unavailable": "期權鏈讀取失敗"}}, "SIVE.ST": {"weekly": {"unavailable": "Nasdaq Nordic 期權鏈讀取或解析失敗"}, "monthly": {"unavailable": "Nasdaq Nordic 期權鏈讀取或解析失敗"}}}}

class Options(unittest.TestCase):
    def setUp(self): self.r = Root(); self.addCleanup(self.r.tmp.cleanup); shutil.copy(ROOT / "config/public-options-provider-candidates.json", self.r.root / "config"); self.bodies = {"v213:options:v2": json.dumps(OPTION_DOC)}
    def test_us_nonus_deep_and_universe_options(self):
        got = blocks.options(self.r.root, self.bodies, ["AAA", "BBB", "CCC", "DDD", "SIVE.ST", "2330.TW", "4062.T", "XFAB.PA", "ZZZ.XX"])
        self.assertEqual((got["AAA"]["w"], got["AAA"]["m"][:3], got["BBB"]["w"], got["BBB"]["m"], got["CCC"], got["DDD"]), (["ok", "2026-11-30", 2, 0.51, 0.31, "QUOTED_IV"], ["ok", "2026-12-18", 20], ["no", "Nasdaq 期權鏈讀取失敗"], ["ok", "2026-12-18", 20, None, 0.31, "HISTORICAL_VOL"], {"w": ["no", "本輪沒有符合條件的履約價"], "m": ["no", "期權鏈讀取失敗"]}, {"w": ["no", blocks.NO_ROW_REASON], "m": ["no", blocks.NO_ROW_REASON]}))
        self.assertEqual((got["SIVE.ST"], got["2330.TW"]["r"][:3], got["4062.T"]["r"][:3], got["XFAB.PA"]["r"][0], got["ZZZ.XX"]), ({"r": ["SE", "nasdaq_nordic_option_chain", "operator_accepted_unlicensed", "Nasdaq Nordic 期權鏈讀取或解析失敗"]}, ["TW", "taifex_public_options", "reviewed_public_access"], ["JP", "jpx_ose_public_derivatives", "licence_required"], "EU", {"w": ["no", blocks.NO_ROW_REASON], "m": ["no", blocks.NO_ROW_REASON]}))
        self.assertTrue("op" not in blocks.deep_cards(self.r.root, NOW, ["MU"]).get("MU", {}) and blocks.deep_cards(self.r.root, NOW, ["MU"], None, self.bodies)["MU"]["op"]["w"] == ["no", blocks.NO_ROW_REASON] and "op" not in blocks.deep_cards(self.r.root, NOW, ["MU"], None, {"v213:options:v2": "{broken"}).get("MU", {}))
        tickers = [str(r["ticker"]) for r in REPORT["universe"]]; ug = blocks.options(self.r.root, self.bodies, tickers); us = [t for t in tickers if "." not in t]
        self.assertTrue(us and all(set(ug[t]) == {"w", "m"} and all(c[0] in ("ok", "no") for c in ug[t].values()) for t in us) and all("r" in ug[t] for t in tickers if t.rsplit(".", 1)[-1] in blocks.SUFFIX_JURISDICTION))

if __name__ == "__main__": unittest.main()
