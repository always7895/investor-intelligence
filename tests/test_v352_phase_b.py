"""v3.5.2 phase B: real data behind V352_UX. B1 g12 in the Top20 row estimate, B2 gross margin, B3 the 8-K item classifier and the radar heat in the deep block,
B4 the r5 receipt display block (both states). Everything is additive in the existing sealed blobs: no new key, no new PUT."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import sec_filings_t12 as t12  # noqa: E402
import v345_collect as oc  # noqa: E402
import v345_view_models as vm  # noqa: E402
import v349_seal_blocks as blocks  # noqa: E402
import v351_metrics as m  # noqa: E402
import v352_r5_display as r5  # noqa: E402
from test_v351_metrics import STOCKS, TODAY as M_TODAY, facts, flows  # noqa: E402

NOW = datetime(2026, 11, 28, 3, 20, tzinfo=timezone.utc)
TODAY = NOW.date()
CFG = json.loads((ROOT / "config" / "v352-8k-items-v1.json").read_text(encoding="utf-8"))


def recent(rows):
    return {"form": [r[0] for r in rows], "filingDate": [r[1] for r in rows], "accessionNumber": [r[2] for r in rows],
            "primaryDocument": [r[3] for r in rows], "items": [r[4] for r in rows]}


class RowEstimateGrowth(unittest.TestCase):
    def test_the_growth_is_its_own_key_and_every_old_shape_is_unchanged(self):
        block = {"rev": {"lv": 3, "ccy": "USD", "m12": 1.2e9, "g12": 12.345}, "ord": {"lv": 2, "ccy": "USD", "m12": 5e8}, "px": {"v": "QUOTED", "h12": [-1, 18, 30]}}
        got = vm.compact_estimate(block)
        self.assertEqual(got, {"rev": [3, "USD", 1.2e9], "ord": [2, "USD", 5e8], "px": None, "rg": 12.345})   # v3.5.4: px is always None   # rev stays a 3-tuple (the v3.5.1 validator needs exactly 3); rg as the ladder has it
        self.assertEqual(len(got["rev"]), 3)
        for g in (None, float("nan"), True, "12", 1e9):   # a ladder without a usable growth gives no rg at all
            self.assertNotIn("rg", vm.compact_estimate({**block, "rev": {**block["rev"], "g12": g}}), g)
        self.assertNotIn("rg", vm.compact_estimate({**block, "rev": {"lv": 3, "ccy": "USD", "m12": 1.0}}))
        self.assertIsNone(vm.compact_estimate({**block, "rev": {"lv": None, "g12": 5}})["rev"])
        self.assertNotIn("rg", vm.compact_estimate({**block, "rev": {"lv": None, "g12": 5}}))   # no estimate, no growth

    def test_v354_the_model_return_is_withdrawn_for_every_reader(self):
        px = {"v": "QUOTED", "h12": [-32, 18, 248.5], "band": {"pct": 60, "n": 10, "scope": "pool", "h": "12M"}}
        block = {"rev": {"lv": 3, "ccy": "USD", "m12": 1.2e9, "g12": 12.3}, "ord": {}, "px": px, "cov": {"rev": [1, 2], "ord": [0, 2], "px": [1, 2]}}
        got = vm.compact_estimate(block)
        self.assertEqual((got["px"], got["rev"]), (None, [3, "USD", 1.2e9]))
        self.assertNotIn("pb", got); self.assertNotIn("ph", got)   # the v3.5.3 band pair left with the figure
        card = vm.card_block(block)   # the company card block: a named reason (what a 3.5.1-3.5.3 Worker prints), no figure, coverage 0
        self.assertEqual(card["px"], {"v": None, "reason": vm.PX_WITHDRAWN})
        self.assertEqual((card["cov"]["px"], card["cov"]["rev"], len(vm.PX_WITHDRAWN) <= 60), ([0, 2], [1, 2], True))
        self.assertEqual(block["px"], px)   # the ladder itself is untouched (computation kept)
        self.assertEqual(vm.card_block({"pad": 1}), {"pad": 1})

    def test_v354_withheld_revenue_carries_its_fact_and_the_ps_percentile_rides_along(self):
        held = {"lv": None, "reason": "不外推：年增過高或屬週期性", "fy": [256.3, "T", "CAP"]}
        block = {"rev": held, "ord": {"lv": None, "reason": "x"}, "px": {"v": None, "reason": "y"}, "pp": [85, 104]}
        self.assertEqual(vm.compact_estimate(block), {"rev": None, "ord": None, "px": None, "fy": [256.3, "T", "CAP"], "pp": 85})
        for bad in ([256.3, "Z", "CAP"], [256.3, "T", "no"], [float("nan"), "T", "CAP"], [1e9, "T", "CAP"], [1, "T"], "256"):   # one bad fact costs only itself
            self.assertNotIn("fy", vm.compact_estimate({**block, "rev": {**held, "fy": bad}}), bad)
        for bad in ([101, 50], [-1, 50], [True, 5], "85", [85]):
            self.assertNotIn("pp", vm.compact_estimate({**block, "pp": bad}), bad)
        self.assertNotIn("fy", vm.compact_estimate({**block, "rev": {"lv": 3, "ccy": "USD", "m12": 1.0, "fy": [1.0, "T", "CAP"]}}))   # a shown estimate never carries a fact beside it


class GrossMargin(unittest.TestCase):
    GP = "GrossProfit"
    FY25, YTD26, YTD25 = ("2025-01-01", "2025-12-31"), ("2026-01-01", "2026-09-30"), ("2025-01-01", "2025-09-30")

    def test_gross_profit_over_revenue_on_the_same_ttm_rules_as_the_other_metrics(self):
        # revenue TTM 1440 + 1200 - 1000 = 1640; gross profit 600 + 520 - 400 = 720
        got = m.compute(facts(flows(**{self.GP: {self.FY25: 600.0, self.YTD26: 520.0, self.YTD25: 400.0}}), STOCKS), None, M_TODAY)
        self.assertEqual(got["gm"], [round(720 / 1640 * 100, 1), "2026-09-30", "2026-10-30"])
        self.assertEqual(list(got)[-1], "gm")

    def test_v354_a_filer_without_gross_profit_uses_revenue_minus_cost_of_revenue(self):
        # COHR-like: no GrossProfit tag, CostOfRevenue 700 + 600 - 500 = 800 against revenue 1640 -> 840 / 1640
        cohr = flows(CostOfRevenue={self.FY25: 700.0, self.YTD26: 600.0, self.YTD25: 500.0})
        self.assertEqual(m.compute(facts(cohr, STOCKS), None, M_TODAY)["gm"], [round(840 / 1640 * 100, 1), "2026-09-30", "2026-10-30"])
        alt = flows(CostOfGoodsAndServicesSold={self.FY25: 700.0, self.YTD26: 600.0, self.YTD25: 500.0})
        self.assertEqual(m.compute(facts(alt, STOCKS), None, M_TODAY)["gm"][0], round(840 / 1640 * 100, 1))
        both = flows(GrossProfit={self.FY25: 600.0, self.YTD26: 520.0, self.YTD25: 400.0}, CostOfRevenue={self.FY25: 700.0, self.YTD26: 600.0, self.YTD25: 500.0})
        self.assertEqual(m.compute(facts(both, STOCKS), None, M_TODAY)["gm"][0], round(720 / 1640 * 100, 1))   # GrossProfit wins when it is there
        mismatch = flows(CostOfRevenue={("2025-04-01", "2026-03-31"): 700.0})
        self.assertEqual(m.compute(facts(mismatch, STOCKS), None, M_TODAY)["gm"], "NO_GROSS_PROFIT_TTM")   # a stale cost tag never feeds a current figure

    def test_every_missing_input_is_a_named_reason_never_a_blank(self):
        self.assertEqual(m.compute(facts(flows(), STOCKS), None, M_TODAY)["gm"], "NO_GROSS_PROFIT_TTM")   # most filers do not tag it
        self.assertEqual(m.compute(None, None, M_TODAY)["gm"], "NO_FACTS_FILE")
        self.assertEqual(m.compute({"facts": {"ifrs-full": {}}}, None, M_TODAY)["gm"], "NO_US_GAAP_FACTS")
        gp_only = flows(**{self.GP: {self.FY25: 600.0, self.YTD26: 520.0, self.YTD25: 400.0}})
        gp_only["RevenueFromContractWithCustomerExcludingAssessedTax"] = {("2023-01-01", "2023-12-31"): 0.0, self.FY25: 0.0, self.YTD26: 0.0, self.YTD25: 0.0}
        self.assertEqual(m.compute(facts(gp_only, STOCKS), None, M_TODAY)["gm"], "NO_REVENUE_TTM")
        stale_gp = flows(**{self.GP: {("2022-01-01", "2022-12-31"): 500.0}})
        self.assertEqual(m.compute(facts(stale_gp, STOCKS), None, M_TODAY)["gm"], "NO_GROSS_PROFIT_TTM")   # an old tag never feeds a current figure
        mismatch = flows(**{self.GP: {("2025-04-01", "2026-03-31"): 700.0}})
        self.assertEqual(m.compute(facts(mismatch, STOCKS), None, M_TODAY)["gm"], "NO_GROSS_PROFIT_TTM")

    def test_an_extreme_margin_is_a_named_reason_not_a_cell_the_worker_would_drop(self):
        tiny = flows(**{self.GP: {self.FY25: -2.0e5, self.YTD26: -1.6e5, self.YTD25: -1.2e5}})   # gross loss 200000 on revenue 1640 = about -12195 %
        self.assertEqual(m.compute(facts(tiny, STOCKS), None, M_TODAY)["gm"], "GM_OUT_OF_RANGE")
        edge = flows(**{self.GP: {self.FY25: 1639.0, self.YTD26: 1640.0, self.YTD25: 1640.0}})   # gross profit about 100 % of revenue: fine
        self.assertEqual(m.compute(facts(edge, STOCKS), None, M_TODAY)["gm"][0], round((1639 + 1640 - 1640) / 1640 * 100, 1))

    def test_the_sealed_row_form_does_not_carry_it(self):
        self.assertNotIn("gm", vm.ROW_METRICS)


class EightKItems(unittest.TestCase):
    def test_the_table_is_the_plan_list_and_only_bad_news_items_are_tagged_bad(self):
        self.assertEqual(set(CFG["items"]), {"1.01", "1.02", "1.03", "2.02", "2.04", "2.05", "2.06", "3.01", "4.01", "4.02", "5.01", "5.02"})
        self.assertEqual({k: v["tag"] for k, v in CFG["items"].items()},   # master decision: the full table is pinned
                         {"1.01": "中性", "1.02": "中性", "1.03": "利空", "2.02": "中性", "2.04": "利空", "2.05": "中性", "2.06": "利空", "3.01": "利空", "4.01": "利空", "4.02": "利空", "5.01": "中性", "5.02": "中性"})
        self.assertEqual({v["tag"] for v in CFG["items"].values()} - {"利空", "中性"}, set())   # no 利多 is inferred from an item code
        self.assertTrue(all(v["zh"] for v in CFG["items"].values()))

    def test_classified_items_in_the_window_newest_first_with_the_filing_path_and_nothing_from_the_text(self):
        rows = recent([("8-K", "2026-11-20", "0000000001-26-000060", "k.htm", "2.02,9.01"), ("8-K", "2026-11-25", "0000000001-26-000061", "r.htm", "4.02"),
                       ("8-K", "2026-11-10", "0000000001-26-000062", "o.htm", "5.02,9.01"), ("8-K", "2026-11-12", "0000000001-26-000063", "x.htm", "7.01,9.01"),
                       ("10-Q", "2026-11-26", "0000000001-26-000064", "q.htm", "2.02"), ("8-K", "2026-09-01", "0000000001-26-000065", "old.htm", "2.06")])
        got = t12.k8_events(rows, 5, TODAY)
        self.assertEqual(got, [["2026-11-25", "4.02", "5/000000000126000061/r.htm"], ["2026-11-20", "2.02", "5/000000000126000060/k.htm"], ["2026-11-10", "5.02", "5/000000000126000062/o.htm"]])
        self.assertEqual(t12.k8_events(recent([("8-K", "2026-11-20", "0000000001-26-000060", "k.htm", "7.01,9.01")]), 5, TODAY), [])   # no classified item: nothing
        self.assertEqual(t12.k8_events(recent([("8-K", "2026-11-20", "123", "k.htm", "2.02")]), 5, TODAY), [])   # a bad accession is skipped
        self.assertEqual(t12.k8_events(recent([("8-K", "2026-11-20", "0000000001-26-000060", "k.htm", "")]), 5, TODAY), [])
        self.assertEqual(t12.k8_events({}, 5, TODAY), [])
        self.assertEqual(len(t12.k8_events(recent([("8-K", "2026-11-2%d" % d, "0000000001-26-00007%d" % d, "k.htm", "1.01,1.02,2.02") for d in range(1, 6)]), 5, TODAY)), 3)   # the per-name cap

    def test_the_cap_never_crowds_out_bad_news_and_an_amendment_counts(self):
        rows = recent([("8-K", "2026-11-01", "0000000001-26-000010", "r.htm", "4.02"),   # an old restatement ...
                       ("8-K", "2026-11-20", "0000000001-26-000011", "a.htm", "5.02"), ("8-K", "2026-11-21", "0000000001-26-000012", "b.htm", "5.02"),
                       ("8-K", "2026-11-22", "0000000001-26-000013", "c.htm", "2.02"), ("8-K", "2026-11-23", "0000000001-26-000014", "d.htm", "2.02"),   # ... under four newer neutral rows
                       ("8-K/A", "2026-11-24", "0000000001-26-000015", "e.htm", "3.01")])   # an amended listing notice
        got = t12.k8_events(rows, 5, TODAY)
        self.assertEqual(len(got), 3)
        self.assertEqual({r[1] for r in got}, {"4.02", "3.01", "2.02"})   # the bad-news items first, then the newest neutral one
        self.assertEqual(got[0][:2], ["2026-11-24", "3.01"])   # shown newest first
        self.assertIn(["2026-11-01", "4.02", "5/000000000126000010/r.htm"], got)
        same_day = recent([("8-K", "2026-11-20", "0000000001-26-000020", "o.htm", "4.02"), ("8-K/A", "2026-11-20", "0000000001-26-000021", "oa.htm", "4.02")])
        self.assertEqual(len(t12.k8_events(same_day, 5, TODAY)), 1)   # the amendment of the same day reports the same item once
        self.assertEqual(t12.k8_events(recent([("8-K/A", "2026-11-20", "0000000001-26-000022", "oa.htm", "4.02")]), 5, TODAY)[0][1], "4.02")

    def test_within_a_tag_the_newest_filing_wins_and_one_item_takes_one_slot(self):   # R44 C-1 / C-2
        neutral = recent([("8-K", "2026-11-02", "0000000001-26-000031", "a.htm", "1.01"), ("8-K", "2026-11-03", "0000000001-26-000032", "b.htm", "1.02"),
                          ("8-K", "2026-11-04", "0000000001-26-000033", "c.htm", "2.02"), ("8-K", "2026-11-25", "0000000001-26-000034", "d.htm", "5.02")])
        self.assertEqual([r[1] for r in t12.k8_events(neutral, 5, TODAY)], ["5.02", "2.02", "1.02"])   # the newest event is kept, the 4-week-old 1.01 is not
        amended = recent([("8-K", "2026-11-10", "0000000001-26-000041", "o.htm", "4.02"), ("8-K/A", "2026-11-18", "0000000001-26-000042", "oa.htm", "4.02")])
        self.assertEqual(t12.k8_events(amended, 5, TODAY), [["2026-11-18", "4.02", "5/000000000126000042/oa.htm"]])   # amendment and original: one slot, the newest row

    def test_the_record_carries_k8_and_the_seal_block_passes_it_on_unchanged(self):
        rec = t12.company_record(recent([("8-K", "2026-11-20", "0000000001-26-000060", "k.htm", "2.02")]), 5, TODAY, None)
        self.assertEqual(rec["k8"], [["2026-11-20", "2.02", "5/000000000126000060/k.htm"]])
        self.assertIn("k8", dict(blocks._filing_sources()))


class RadarHeat(unittest.TestCase):
    def runtime(self, heat, now=NOW):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        base = oc.companyfacts_cache_dir(root)
        base.mkdir(parents=True, exist_ok=True)
        (base / "company_tickers.json").write_text(json.dumps({"0": {"cik_str": 5, "ticker": "MU", "title": "Micron"}, "1": {"cik_str": 6, "ticker": "AAOI", "title": "Applied Opto"}}), encoding="utf-8")
        oc.write_stamped_cache(root, "news_radar", {"heat": heat}, now=now, max_age_hours=24)
        return root

    def test_only_gated_fresh_rows_with_a_known_ticker_become_counts_and_a_date(self):
        heat = [{"cik": 5, "mentions": 6, "sources": ["a", "b", "c"], "n_sources": 3, "eight_k": False, "gate_ok": True, "first_seen": "2026-11-20T01:00:00Z", "last_seen": "2026-11-27T20:00:00Z"},
                {"cik": 6, "mentions": 9, "sources": ["a"], "n_sources": 1, "eight_k": False, "gate_ok": False, "first_seen": "2026-11-20T01:00:00Z", "last_seen": "2026-11-27T20:00:00Z"},
                {"cik": 99, "mentions": 4, "sources": ["a", "b"], "n_sources": 2, "eight_k": False, "gate_ok": True, "first_seen": "2026-11-20T01:00:00Z", "last_seen": "2026-11-27T20:00:00Z"}]
        self.assertEqual(blocks.radar_heat(self.runtime(heat), NOW), {"MU": ["2026-11-27", 6, 3, 0]})   # the ungated AAOI and the unknown CIK are out; nothing else is sealed
        old = [{**heat[0], "last_seen": "2026-11-01T20:00:00Z"}]
        self.assertEqual(blocks.radar_heat(self.runtime(old), NOW), {})   # a week-old heat is not shown

    def test_one_malformed_row_loses_only_itself(self):
        good = {"cik": 5, "mentions": 6, "sources": ["a", "b"], "n_sources": 2, "eight_k": False, "gate_ok": True, "last_seen": "2026-11-27T20:00:00Z"}
        bad = [{**good, "cik": 6, "mentions": "many"}, {**good, "cik": 6, "n_sources": None}, "junk", {"cik": "x"}]
        self.assertEqual(blocks.radar_heat(self.runtime(bad + [good]), NOW), {"MU": ["2026-11-27", 6, 2, 0]})

    def test_no_text_can_reach_the_seal_and_no_cache_gives_nothing(self):
        heat = [{"cik": 5, "mentions": 2, "sources": ["sec_8k"], "n_sources": 1, "eight_k": True, "gate_ok": True, "last_seen": "2026-11-27T20:00:00Z", "headline": "SECRET HEADLINE"}]
        got = blocks.radar_heat(self.runtime(heat), NOW)
        self.assertEqual(got, {"MU": ["2026-11-27", 2, 1, 1]})
        self.assertNotIn("SECRET", json.dumps(got))
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(blocks.radar_heat(Path(tmp), NOW), {})   # no fresh cache: no key at all
            self.assertEqual(blocks.deep_cards(Path(tmp), NOW, ["MU"]), {})


def real_receipt(kept: bool = True) -> dict:
    """Valid synthetic serenity-r5-receipt-v1 fixture matching r5 display schema without invoking retired backtest module."""
    return {
        "schema": "serenity-r5-receipt-v1",
        "kept": ["R01_REV_GROWTH_20"] if kept else [],
        "backtest": {
            "rules": {
                "R01_REV_GROWTH_20": {
                    "expect": "higher",
                    "verdict": "KEPT" if kept else "DROPPED",
                    "outcomes": {
                        "EXC12M": {
                            "PRIMARY": {
                                "test": {
                                    "enough": True,
                                    "mean_spread": 0.124,
                                    "quarters_with_spread": 4,
                                }
                            }
                        }
                    },
                }
            }
        },
    }


class R5Display(unittest.TestCase):
    def test_state_one_no_receipt_or_no_kept_evidence_shows_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(r5.display(Path(tmp)))
        self.assertIsNone(r5.display(ROOT))   # the repository holds no r5 receipt yet
        none_kept = real_receipt(kept=False)
        self.assertEqual(none_kept["kept"], [])
        self.assertIsNone(r5.display(ROOT, receipt=none_kept))   # a real receipt whose rules are all DROPPED / UNVALIDATED: no number
        for bad in ({}, {"schema": "other"}, {"schema": "serenity-r5-receipt-v1"}, {"schema": "serenity-r5-receipt-v1", "kept": ["R01_REV_GROWTH_20"]}, {"top20_display": {"oos": {"annualised_excess_pct": 5, "periods": 9}}}):
            self.assertIsNone(r5.display(ROOT, receipt=bad), bad)

    def test_state_two_the_real_receipt_gives_the_cover_figure_from_its_own_fields(self):
        receipt = real_receipt()
        self.assertEqual(receipt["kept"], ["R01_REV_GROWTH_20"])
        test = receipt["backtest"]["rules"]["R01_REV_GROWTH_20"]["outcomes"]["EXC12M"]["PRIMARY"]["test"]
        got = r5.display(ROOT, receipt=receipt)
        self.assertEqual(got, {"oos": [round(test["mean_spread"] * 100, 1), test["quarters_with_spread"]]})
        self.assertNotIn("pot", got)   # the receipt carries no per-name score: no pill is ever derived from it

    def test_only_kept_higher_rules_with_enough_test_data_count(self):
        receipt = real_receipt()
        block = receipt["backtest"]["rules"]["R01_REV_GROWTH_20"]
        for change in ({"verdict": "DROPPED"}, {"expect": "lower"}):
            tampered = json.loads(json.dumps(receipt))
            tampered["backtest"]["rules"]["R01_REV_GROWTH_20"].update(change)
            self.assertIsNone(r5.display(ROOT, receipt=tampered), change)
        thin = json.loads(json.dumps(receipt))
        thin["backtest"]["rules"]["R01_REV_GROWTH_20"]["outcomes"]["EXC12M"]["PRIMARY"]["test"]["enough"] = False
        self.assertIsNone(r5.display(ROOT, receipt=thin))
        nan = json.loads(json.dumps(receipt))
        nan["backtest"]["rules"]["R01_REV_GROWTH_20"]["outcomes"]["EXC12M"]["PRIMARY"]["test"]["mean_spread"] = float("nan")
        self.assertIsNone(r5.display(ROOT, receipt=nan))
        # two kept rules: the equal-weight mean, and n is the smallest quarter count
        two = json.loads(json.dumps(receipt))
        two["kept"] = ["R01_REV_GROWTH_20", "R02_REV_ACCEL_10PP"]
        other = json.loads(json.dumps(block))
        other["outcomes"]["EXC12M"]["PRIMARY"]["test"].update(mean_spread=0.1, quarters_with_spread=3)
        two["backtest"]["rules"]["R02_REV_ACCEL_10PP"] = other
        want = round((block["outcomes"]["EXC12M"]["PRIMARY"]["test"]["mean_spread"] + 0.1) / 2 * 100, 1)
        self.assertEqual(r5.display(ROOT, receipt=two), {"oos": [want, 3]})

    def test_it_reads_the_file_from_the_runtime_config_and_never_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / r5.RECEIPT).write_text(json.dumps(real_receipt()), encoding="utf-8")
            self.assertEqual(r5.display(root)["oos"][1], 4)
            (root / r5.RECEIPT).write_text("{not json", encoding="utf-8")
            self.assertIsNone(r5.display(root))


class SealedShapes(unittest.TestCase):
    def test_no_new_blob_key_and_the_extras_block_rides_in_the_top20_view_model(self):
        self.assertEqual(vm.VM_TOP20_KEY, "v213:vm:top20:v1")
        report = json.loads((ROOT / "tests/golive/fixtures/kv-prior/k013.bin").read_text(encoding="utf-8"))
        report["generated_at"] = "2026-11-27T01:00:00Z"
        body = vm.build_view_model_lazy(report, report_body=json.dumps(report), extras={"r5": {"oos": [12.3, 36]}})
        self.assertEqual(set(body), {vm.VM_TOP20_KEY, vm.VM_COMPANY_KEY})   # the same keys as before: no new PUT
        self.assertEqual(json.loads(body[vm.VM_TOP20_KEY])["r5"], {"oos": [12.3, 36]})


class ShippedFlagDefault(unittest.TestCase):
    def test_no_shipped_config_switches_the_flag_on(self):   # the owner switches V352_UX on later, by hand
        for f in [*(ROOT / "cloud").glob("wrangler*.toml"), *(ROOT / "config").glob("*.json"), ROOT / "install-v342-runtime.ps1", *(ROOT / "tools" / "golive").glob("*.ps1")]:
            self.assertNotIn("V352_UX", f.read_text(encoding="utf-8"), f.name)


if __name__ == "__main__":
    unittest.main()
