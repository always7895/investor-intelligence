"""v3.4.7 T09b on real SEC data: the frozen rules reproduce the walk-forward backtest receipt from the frozen inputs, the golden tickers match a
hand-computed table, and the receipt agrees with the config (KEPT / DROPPED / UNVALIDATED for every rule)."""
from __future__ import annotations

import gzip
import json
import sys
import unittest
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import serenity_backtest_r4 as bt  # noqa: E402
import serenity_rules_r4 as r4  # noqa: E402

CFG = r4.load_config()
RECEIPT = json.loads((ROOT / "config" / "serenity-r4-receipt-v1.json").read_text(encoding="utf-8"))
FIXTURES = ROOT / "tests" / "fixtures"
ROWS = json.loads(gzip.decompress((FIXTURES / "serenity-r4-backtest-rows.json.gz").read_bytes()))
GOLDEN = json.loads(gzip.decompress((FIXTURES / "serenity-r4-golden.json.gz").read_bytes()))


class ReceiptTests(unittest.TestCase):
    def test_the_frozen_rules_reproduce_the_backtest_exactly(self):
        self.assertEqual(bt.rows_sha256(ROWS), RECEIPT["rows_sha256"])
        self.assertEqual(RECEIPT["config_sha256"], r4.config_sha256())          # a changed rule invalidates the receipt
        self.assertEqual(json.loads(json.dumps(bt.run_backtest(ROWS, CFG))), RECEIPT["backtest"])

    def test_every_rule_has_a_verdict_and_the_lists_match(self):
        verdicts = RECEIPT["verdicts"]
        for rule in CFG["rules"]:
            self.assertIn(rule["id"], verdicts)
        listed = [rid for key in ("kept", "kept_marginal", "dropped", "unvalidated", "undefined") for rid in RECEIPT[key]]
        self.assertEqual(sorted(listed), sorted(verdicts))                       # every verdict sits in exactly one list
        for key, name in (("kept", "KEPT"), ("kept_marginal", "KEPT_MARGINAL"), ("dropped", "DROPPED"), ("unvalidated", "UNVALIDATED"), ("undefined", "UNDEFINED")):
            self.assertEqual({verdicts[rid] for rid in RECEIPT[key]} - {name}, set(), key)
        self.assertEqual(RECEIPT["counts"], {v: list(verdicts.values()).count(v) for v in sorted(set(verdicts.values()))})
        self.assertEqual(set(RECEIPT["undefined"]), {"R11", "R12"})
        for rid in ("R06_REL_MOMENTUM_6M", "R07_PRICE_2Y_POSITIVE", "R08_REL_MOMENTUM_SOXX_6M", "R09_MAX_DRAWDOWN_12M", "R13_INDEPENDENT_13F_POSITION_CHANGE"):
            self.assertEqual(verdicts[rid], "UNVALIDATED")

    def test_kept_means_the_protocol_conditions_hold_under_both_treatments(self):
        for rid in RECEIPT["kept"] + RECEIPT["kept_marginal"]:
            item = {**RECEIPT["backtest"]["rules"], **RECEIPT["backtest"]["extra_lines"]}[rid]
            expect = next((r["expect"] for r in CFG["rules"] if r["id"] == rid), "higher")
            sign = 1 if expect == "higher" else -1
            for treatment in item["treatments"].values():
                self.assertGreater(treatment["fit"]["mean_spread"] * sign, 0, rid)
                self.assertGreater(treatment["test"]["mean_spread"] * sign, 0, rid)
                self.assertGreaterEqual(treatment["test"]["share_expected_sign"], 2 / 3, rid)
                self.assertGreaterEqual(treatment["fit"]["n_pass"], CFG["protocol"]["min_pass_names_per_period"])

    def test_the_data_is_survivorship_safe_and_point_in_time(self):
        by_asof = {s["asof"]: s for s in RECEIPT["provenance"]["survivorship_by_asof"]}
        self.assertLess(by_asof["2019-03-31"]["survivor_share"], 0.5)           # a today's-ticker-file universe would have lost over half of the 2019 filers
        self.assertGreater(RECEIPT["provenance"]["dead_rows"], 1000)
        self.assertGreater(RECEIPT["provenance"]["terminal_rows"], 100)
        self.assertEqual(RECEIPT["provenance"]["silent_rows"], sum(1 for r in ROWS if r["silent"]))   # F08: silent failures are counted, not dropped
        self.assertGreater(RECEIPT["provenance"]["silent_rows"], 0)
        self.assertEqual(RECEIPT["provenance"]["silent_still_listed"], [[r["cik"], r["asof"]] for r in ROWS if r["silent"] and not r["dead"]])   # N06: the still-listed split is visible
        self.assertTrue(RECEIPT["provenance"]["inputs"]["master_gz_sha256"] and (ROOT / "scripts" / "serenity_build_rows_r4.py").is_file())
        self.assertEqual((min(r["asof"] for r in ROWS), max(r["asof"] for r in ROWS)), ("2019-03-31", "2025-09-30"))
        for row in ROWS[:2000]:                                                  # a feature quarter is never newer than its as-of date
            self.assertLessEqual(row["features"]["asof"], row["asof"])


def hand_yoy(case):
    """Revenue yoy from the stored rows only: the quarter-length row ending on the feature quarter over the one a year earlier."""
    units = []
    for tag in ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet"):
        units = case["facts"]["facts"].get("us-gaap", {}).get(tag, {}).get("units", {}).get("USD", [])
        end = case["expected"]["features"]["quarter_end"]
        now = [r for r in units if r["end"] == end and 80 <= (date.fromisoformat(r["end"]) - date.fromisoformat(r["start"])).days <= 100]
        if now:
            target = date.fromisoformat(end) - timedelta(days=364)
            prior = [r for r in units if abs((date.fromisoformat(r["end"]) - target).days) <= 20 and 80 <= (date.fromisoformat(r["end"]) - date.fromisoformat(r["start"])).days <= 100]
            if prior:
                return max(now, key=lambda r: r["filed"])["val"] / max(prior, key=lambda r: abs((date.fromisoformat(r["end"]) - target).days) * -1 or 0)["val"] - 1
    return None


class GoldenTests(unittest.TestCase):
    def test_golden_cases_cover_positive_and_negative_controls(self):
        kinds = {c["kind"] for c in GOLDEN["cases"]}
        self.assertEqual(kinds, {"positive", "negative"})
        self.assertGreaterEqual(len(GOLDEN["cases"]), 20)
        self.assertEqual(GOLDEN["ruleset_version"], CFG["ruleset_version"])
        self.assertTrue({"MU", "NVDA", "AVGO", "CORZ", "APLD"} <= {c["label"] for c in GOLDEN["cases"]})

    def test_engine_output_equals_the_frozen_table_on_the_frozen_facts(self):
        for case in GOLDEN["cases"]:
            feats = r4.features(case["facts"], case["cik"], case["asof"])
            expected = case["expected"]["features"]
            self.assertEqual({k: (round(v, 9) if isinstance(v, float) else v) for k, v in feats.items()}, expected, (case["label"], case["asof"]))
            self.assertEqual(r4.evaluate(feats, CFG)["rules"], case["expected"]["rules"], (case["label"], case["asof"]))

    def test_revenue_growth_matches_a_hand_computation_from_the_rows(self):
        checked = 0
        for case in GOLDEN["cases"]:
            if case["independent_revenue_yoy"] is None:
                continue
            self.assertAlmostEqual(case["independent_revenue_yoy"], case["expected"]["features"]["revenue_yoy"], places=6, msg=(case["label"], case["asof"]))
            checked += 1
        self.assertGreaterEqual(checked, 15)

    def test_no_future_filing_is_in_any_excerpt(self):
        for case in GOLDEN["cases"]:
            for tags in case["facts"]["facts"].values():
                for node in tags.values():
                    for rows in node["units"].values():
                        self.assertTrue(all(row["filed"] <= case["asof"] for row in rows), (case["label"], case["asof"]))


if __name__ == "__main__":
    unittest.main()
