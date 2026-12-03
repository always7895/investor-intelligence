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


class Badges(unittest.TestCase):
    def test_a_marker_exists_only_for_a_sourced_line_and_a_shelf_alone_is_no_atm(self):
        self.assertEqual(blocks.badges(None), [])
        self.assertEqual(blocks.badges({"ly": ["memory", "x"]}), [])
        self.assertEqual(blocks.badges({"f13": ["2026-09-30", "ADD", 0.1, 1]}), ["13F"])
        self.assertEqual(blocks.badges({"atm": {"sh": ["S-3", "2026-06-01", "5/1/a.htm", 5e8]}}), [])
        self.assertEqual(blocks.badges({"atm": {"p": ["2026-10-01", "5/1/a.htm", 0, None]}}), [])
        self.assertEqual(blocks.badges({"atm": {"p": ["2026-10-01", "5/1/a.htm", 1, None]}}), ["ATM"])
        self.assertEqual(blocks.badges({"atm": {"q": ["2026-11-05", None, 1.0, "tag", None]}}), ["ATM"])
        self.assertEqual(blocks.badges({"ca": ["ALL_STOCK", "PENDING", None, "MRVL", None]}), ["MA"])
        self.assertEqual(blocks.badges({"on": [["2026-11-20", "s", 1.0, None, "5/1/a.htm"]], "ma": [["425", "2026-11-02", "5/1/a.htm"]], "f13": ["2026-09-30", "ADD", 0.1, 1]}), ["13F", "MA", "ORD"])

    def test_bd_rides_on_the_top20_rows_in_the_same_blob_and_leaves_every_other_field_alone(self):
        top = [r["ticker"] for r in REPORT["ranks"]]
        plain = vm.build_view_model_lazy(REPORT, report_body=json.dumps(REPORT), option_lazy={})
        rich = vm.build_view_model_lazy(REPORT, report_body=json.dumps(REPORT), option_lazy={}, badges={top[0]: ["13F", "ORD"], "NOT_A_ROW": ["ATM"]})
        self.assertEqual(set(plain), set(rich))
        before, after = json.loads(plain[vm.VM_TOP20_KEY]), json.loads(rich[vm.VM_TOP20_KEY])
        self.assertEqual(after["rows"][0]["bd"], ["13F", "ORD"])
        self.assertTrue(all("bd" not in r for r in after["rows"][1:]))
        self.assertEqual([{k: v for k, v in r.items() if k != "bd"} for r in after["rows"]], before["rows"])

    def test_a_row_marker_is_dropped_when_the_company_cards_were_sealed_without_dc(self):
        top = [r["ticker"] for r in REPORT["ranks"]]
        kw = dict(report_body=json.dumps(REPORT), option_lazy={}, badges={top[0]: ["13F"]})
        kept = vm.build_view_model_lazy(REPORT, deep={top[0]: {"f13": ["2026-09-30", "ADD", 0.1, 1]}}, **kw)
        self.assertIn('"dc":', kept[vm.VM_COMPANY_KEY])
        self.assertEqual(json.loads(kept[vm.VM_TOP20_KEY])["rows"][0]["bd"], ["13F"])
        dropped = vm.build_view_model_lazy(REPORT, deep={top[0]: {"pad": "x" * 120_000}}, **kw)   # the card cannot take dc inside the limits: sealed without it
        self.assertNotIn('"dc":', "".join(dropped.values()))
        self.assertTrue(all("bd" not in r for r in json.loads(dropped[vm.VM_TOP20_KEY])["rows"]))


def cycle(expiry="2026-12-18", dte=20, iv=0.5, delta=0.3, basis="QUOTED_IV", roles=("CONSERVATIVE", "BALANCED")):
    return {"expiry": expiry, "dte": dte, "suggestions": [{"role": r, "iv": None if iv is None else iv + i / 100, "delta": delta + i / 100, "delta_basis": basis} for i, r in enumerate(roles)]}


OPTION_DOC = {"options": {
    "AAA": {"weekly": cycle("2026-11-30", 2), "monthly": cycle()},
    "BBB": {"weekly": {"unavailable": "Nasdaq 期權鏈讀取失敗"}, "monthly": cycle(iv=None, basis="HISTORICAL_VOL")},
    "CCC": {"weekly": {"expiry": "2026-11-30", "dte": 2, "suggestions": []}, "monthly": {"unavailable": "期權鏈讀取失敗"}},
    "SIVE.ST": {"weekly": {"unavailable": "Nasdaq Nordic 期權鏈讀取或解析失敗"}, "monthly": {"unavailable": "Nasdaq Nordic 期權鏈讀取或解析失敗"}},
}}


class Options(unittest.TestCase):
    def setUp(self):
        self.r = Root()
        self.addCleanup(self.r.tmp.cleanup)
        shutil.copy(ROOT / "config" / "public-options-provider-candidates.json", self.r.root / "config")
        self.bodies = {"v213:options:v2": json.dumps(OPTION_DOC)}

    def test_a_us_name_has_weekly_and_monthly_with_iv_delta_and_the_existing_model_label_or_a_named_reason(self):
        got = blocks.options(self.r.root, self.bodies, ["AAA", "BBB", "CCC", "DDD"])
        self.assertEqual(got["AAA"]["w"], ["ok", "2026-11-30", 2, 0.51, 0.31, "QUOTED_IV"])        # the BALANCED suggestion, not the first
        self.assertEqual(got["AAA"]["m"][:3], ["ok", "2026-12-18", 20])
        self.assertEqual(got["BBB"]["w"], ["no", "Nasdaq 期權鏈讀取失敗"])                           # the sealed reason, verbatim
        self.assertEqual(got["BBB"]["m"], ["ok", "2026-12-18", 20, None, 0.31, "HISTORICAL_VOL"])    # no IV was observed: None, not a guess
        self.assertEqual(got["CCC"], {"w": ["no", "本輪沒有符合條件的履約價"], "m": ["no", "期權鏈讀取失敗"]})
        self.assertEqual(got["DDD"], {"w": ["no", blocks.NO_ROW_REASON], "m": ["no", blocks.NO_ROW_REASON]})   # every US name answers: a block or a reason

    def test_a_non_us_name_gets_the_rights_matrix_reason_and_no_crawler(self):
        got = blocks.options(self.r.root, self.bodies, ["SIVE.ST", "2330.TW", "4062.T", "XFAB.PA", "ZZZ.XX"])
        self.assertEqual(got["SIVE.ST"], {"r": ["SE", "nasdaq_nordic_option_chain", "operator_accepted_unlicensed", "Nasdaq Nordic 期權鏈讀取或解析失敗"]})
        self.assertEqual(got["2330.TW"]["r"][:3], ["TW", "taifex_public_options", "reviewed_public_access"])
        self.assertEqual(got["4062.T"]["r"][:3], ["JP", "jpx_ose_public_derivatives", "licence_required"])
        self.assertEqual(got["XFAB.PA"]["r"][0], "EU")
        self.assertEqual(got["ZZZ.XX"], {"w": ["no", blocks.NO_ROW_REASON], "m": ["no", blocks.NO_ROW_REASON]})   # an unknown suffix is not guessed to be a market

    def test_deep_cards_carry_op_only_with_option_bodies_and_never_raise_on_a_broken_body(self):
        self.assertNotIn("op", blocks.deep_cards(self.r.root, NOW, ["MU"]).get("MU", {}))
        self.assertEqual(blocks.deep_cards(self.r.root, NOW, ["MU"], None, self.bodies)["MU"]["op"]["w"], ["no", blocks.NO_ROW_REASON])
        self.assertNotIn("op", blocks.deep_cards(self.r.root, NOW, ["MU"], None, {"v213:options:v2": "{broken"}).get("MU", {}))

    def test_every_us_name_of_the_report_universe_answers(self):
        tickers = [str(r["ticker"]) for r in REPORT["universe"]]
        got = blocks.options(self.r.root, self.bodies, tickers)
        us = [t for t in tickers if "." not in t]
        self.assertTrue(us and all(set(got[t]) == {"w", "m"} and all(c[0] in ("ok", "no") for c in got[t].values()) for t in us))
        self.assertTrue(all("r" in got[t] for t in tickers if t.rsplit(".", 1)[-1] in blocks.SUFFIX_JURISDICTION))


if __name__ == "__main__":
    unittest.main()
