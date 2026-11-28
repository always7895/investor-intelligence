"""v3.4.7 T09b: frozen r4 config, point-in-time features, walk-forward backtest logic, invariance (a person's error cannot change the output)
and the KEPT / DROPPED receipt. Synthetic data here; the real-data golden and receipt checks sit in test_v347_serenity_receipt.py."""
from __future__ import annotations

import builtins
import hashlib
import json
import random
import re
import sys
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import serenity_backtest_r4 as bt  # noqa: E402
import serenity_rules_r4 as r4  # noqa: E402
import validated_rule_engine as vre  # noqa: E402

CFG = r4.load_config()


class FrozenConfigTests(unittest.TestCase):
    def test_pinned_sources_have_not_drifted(self):
        for path, sha in CFG["sources_pinned"].items():
            self.assertEqual(hashlib.sha256((ROOT / path).read_bytes()).hexdigest(), sha, path)

    def test_rule_constants_equal_the_r3_hypotheses_verbatim(self):
        by_id = {rule["id"]: rule for rule in CFG["rules"]}
        self.assertEqual(len(by_id), 13)
        for rid, text, family, feature, threshold, op in vre.RULES:
            frozen = by_id[rid]
            self.assertEqual((frozen["text_zh"], frozen["family"], frozen["feature"], frozen["threshold"], frozen["op"]), (text, family, feature, threshold, op), rid)
        self.assertEqual({r["status"] for r in CFG["rules"] if r["id"] in ("R11", "R12")}, {"UNDEFINED"})

    def test_layers_and_factors_sum_to_100_and_every_rule_is_cited(self):
        self.assertEqual(sum(layer["weight"] for layer in CFG["layers_5"].values()), 100)
        self.assertEqual((sum(CFG["factors_9"]["weights"].values()), CFG["factors_9"]["total"], len(CFG["factors_9"]["weights"])), (100, 100, 9))
        self.assertEqual(len(CFG["layers_5"]), 5)
        for rule in CFG["rules"]:
            self.assertTrue(rule["citations"], rule["id"])
            for cite in rule["citations"]:
                if "file" in cite:
                    self.assertTrue((ROOT / cite["file"]).is_file(), cite["file"])
        self.assertTrue(all(h["file"] and (ROOT / h["file"]).is_file() for h in CFG["hard_filters"]))
        self.assertEqual(CFG["ruleset_version"], "r4-frozen-v1")

    def test_protocol_is_fit_2019_2023_test_2024_on(self):
        self.assertEqual((CFG["protocol"]["fit"], CFG["protocol"]["test"][0]), (["2019-03-31", "2023-12-31"], "2024-03-31"))


def fact_row(end, val, filed=None):
    start = (date.fromisoformat(end) - timedelta(days=89)).isoformat()
    return {"start": start, "end": end, "val": val, "filed": filed or (date.fromisoformat(end) + timedelta(days=35)).isoformat(), "form": "10-Q", "fp": "Q"}


class PointInTimeTests(unittest.TestCase):
    ENDS = ["2024-03-31", "2024-06-30", "2024-09-30", "2024-12-31", "2025-03-31", "2025-06-30"]

    def facts(self, restated=False):
        revenue = [100.0, 100.0, 100.0, 100.0, 150.0, 200.0]
        rows = [fact_row(e, v) for e, v in zip(self.ENDS, revenue)]
        if restated:
            rows.append({**fact_row("2025-03-31", 90.0, filed="2026-01-15")})   # a later restatement of the 2025-03-31 quarter
        return {"cik": 1, "facts": {"us-gaap": {"Revenues": {"units": {"USD": rows}}}}}

    def test_rows_filed_after_asof_are_invisible(self):
        late = r4.pit_facts(self.facts(restated=True), "2025-09-30")["facts"]["us-gaap"]["Revenues"]["units"]["USD"]
        self.assertFalse(any(row["filed"] > "2025-09-30" for row in late))
        full = r4.pit_facts(self.facts(), "2025-06-30")["facts"]["us-gaap"]["Revenues"]["units"]["USD"]
        self.assertEqual(max(row["end"] for row in full), "2025-03-31")   # the 2025-06-30 quarter is filed 2025-08-04: not yet known on 2025-06-30

    def test_features_use_only_what_was_filed(self):
        early = r4.features(self.facts(), 1, "2025-05-15")
        self.assertEqual(early["quarter_end"], "2025-03-31")
        self.assertAlmostEqual(early["revenue_yoy"], 0.5)
        later = r4.features(self.facts(), 1, "2025-09-30")
        self.assertEqual(later["quarter_end"], "2025-06-30")
        self.assertAlmostEqual(later["revenue_yoy"], 1.0)
        self.assertAlmostEqual(later["revenue_acceleration"], 0.5)
        self.assertIsNone(r4.features(self.facts(), 1, "2024-02-01"))   # nothing filed yet


class EngineTests(unittest.TestCase):
    def test_pass_fail_unknown_and_the_offering_marker(self):
        feats = {"revenue_yoy": 0.25, "revenue_acceleration": 0.05, "gross_margin_change": None, "rpo_yoy": 0.2, "shares_yoy": 0.05, "offerings_12m": 2,
                 "late_notices_12m": 0, "capture_score": 12.0}
        got = r4.evaluate(feats)
        self.assertEqual(got["rules"], {"R01_REV_GROWTH_20": "PASS", "R02_REV_ACCEL_10PP": "FAIL", "R03_GM_EXPAND_2PP": "UNKNOWN", "R04_RPO_GROWTH_20": "PASS",
                                        "R05_DILUTION_BELOW_5": "PASS", "R10_ATM_MATERIAL_DILUTION": "PASS"})   # boundaries are inclusive for >= and <=
        self.assertEqual(r4.evaluate(None)["rules"]["R01_REV_GROWTH_20"], "UNKNOWN")
        self.assertEqual(r4.evaluate({**feats, "late_notices_12m": 1})["killers"], ["LATE_FILING_NOTICE"])
        self.assertNotIn("R06_REL_MOMENTUM_6M", got["rules"])   # price rules are not computable from SEC data


class InvarianceTests(unittest.TestCase):
    """A person's error (a wrong Serenity post, a wrong 13F position) cannot change the rule output: the engine never reads either."""

    ROWS = [{"cik": "1", "asof": "2025-06-30", "features": {"revenue_yoy": 0.3, "revenue_acceleration": 0.12, "gross_margin_change": 0.03, "rpo_yoy": None,
                                                             "shares_yoy": 0.01, "offerings_12m": 0, "late_notices_12m": 0, "capture_score": 18.0}}]

    def test_output_is_identical_whatever_the_person_inputs_say(self):
        baseline = r4.output_sha256(r4.run(self.ROWS))
        reads: list[str] = []
        real_open, real_read_text, real_read_bytes = builtins.open, Path.read_text, Path.read_bytes

        def spy_open(file, *a, **k):
            reads.append(str(file))
            return real_open(file, *a, **k)

        def spy_text(self, *a, **k):
            reads.append(str(self))
            return real_read_text(self, *a, **k)

        def spy_bytes(self, *a, **k):
            reads.append(str(self))
            return real_read_bytes(self, *a, **k)

        import serenity_signals, leopold_positions  # noqa: E401,I001
        with mock.patch.object(serenity_signals, "OUTPUT", Path("/nonexistent/serenity.json"), create=True), \
                mock.patch.object(leopold_positions, "OUTPUT", Path("/nonexistent/leopold.json")), \
                mock.patch.object(leopold_positions, "build", side_effect=AssertionError("person input read")), \
                mock.patch.object(builtins, "open", spy_open), mock.patch.object(Path, "read_text", spy_text), mock.patch.object(Path, "read_bytes", spy_bytes):
            mutated = r4.output_sha256(r4.run(self.ROWS))
        self.assertEqual(mutated, baseline)
        self.assertTrue(all(path.replace("\\", "/").endswith("config/serenity-rules-r4-v1.json") for path in reads), reads)   # the only file the engine reads is the frozen config

    def test_the_engine_and_the_backtest_do_not_mention_a_person_source(self):
        for name in ("serenity_rules_r4.py", "serenity_backtest_r4.py"):
            code = re.sub(r'""".*?"""', "", (ROOT / "scripts" / name).read_text(encoding="utf-8"), flags=re.S)
            for forbidden in ("serenity_signals", "leopold_positions", "aleabitoreddit", "serenity_excluded"):
                self.assertNotIn(forbidden, code, (name, forbidden))

    def test_cfg_inputs_policy_states_it(self):
        self.assertIn("No Serenity post", CFG["inputs_policy"])


def synthetic_rows(seed=1, names=70):
    rng = random.Random(seed)
    quarters, d = [], date(2019, 3, 31)
    while d <= date(2025, 9, 30):
        quarters.append(d.isoformat())
        month = d.month + 3
        year = d.year + (month > 12)
        month = month - 12 if month > 12 else month
        nxt = date(year, month, 28) + timedelta(days=4)
        d = nxt - timedelta(days=nxt.day)
    rows = []
    for q in quarters:
        for n in range(names):
            yoy, gm, sh = rng.uniform(-0.2, 0.8), rng.uniform(-0.05, 0.1), rng.uniform(-0.02, 0.3)
            offers = rng.choice([0, 0, 1, 2])
            outcome = 0.6 * yoy - 0.25 * (offers > 0) + rng.gauss(0, 0.15)    # growth persists and an offering hurts; margin and dilution carry no signal
            rows.append({"cik": str(n), "asof": q, "terminal": False, "outcome": outcome, "features": {
                "revenue_yoy": yoy, "revenue_acceleration": rng.uniform(-0.1, 0.3), "gross_margin_change": gm, "rpo_yoy": None, "shares_yoy": sh,
                "offerings_12m": offers, "late_notices_12m": 0, "capture_score": 10 + 10 * yoy}})
    return rows


class BacktestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = synthetic_rows()
        cls.receipt = bt.run_backtest(cls.rows, CFG)

    def test_signal_rules_are_kept_and_noise_rules_dropped(self):
        rules = self.receipt["rules"]
        self.assertEqual(rules["R01_REV_GROWTH_20"]["verdict"], "KEPT", rules["R01_REV_GROWTH_20"]["reasons"])
        self.assertEqual(rules["R10_ATM_MATERIAL_DILUTION"]["verdict"], "KEPT", rules["R10_ATM_MATERIAL_DILUTION"]["reasons"])   # expect "lower": an offering marks worse names
        self.assertEqual(rules["R03_GM_EXPAND_2PP"]["verdict"], "DROPPED")
        self.assertEqual(rules["R05_DILUTION_BELOW_5"]["verdict"], "DROPPED")
        self.assertEqual(self.receipt["extra_lines"]["CAPTURE_SCORE_TOP_QUINTILE"]["verdict"], "KEPT")

    def test_price_undefined_and_panel_rules_are_not_silently_kept(self):
        rules = self.receipt["rules"]
        for rid in ("R06_REL_MOMENTUM_6M", "R07_PRICE_2Y_POSITIVE", "R08_REL_MOMENTUM_SOXX_6M", "R09_MAX_DRAWDOWN_12M", "R13_INDEPENDENT_13F_POSITION_CHANGE"):
            self.assertEqual(rules[rid]["verdict"], "UNVALIDATED", rid)
        self.assertEqual((rules["R11"]["verdict"], rules["R12"]["verdict"]), ("UNDEFINED", "UNDEFINED"))
        self.assertEqual(sum(self.receipt["counts"].values()), 13 + 2)

    def test_fit_and_test_periods_use_their_own_quarters_only(self):
        r1 = self.receipt["rules"]["R01_REV_GROWTH_20"]["treatments"]["PESSIMISTIC_TERMINAL_MINUS_100"]
        self.assertEqual((r1["fit"]["quarters"], r1["test"]["quarters"]), (20, 7))   # 2019Q1..2023Q4 and 2024Q1..2025Q3
        self.assertGreater(r1["test"]["mean_spread"], 0)
        self.assertIsNotNone(r1["test_mean_ci95"])

    def test_deterministic(self):
        self.assertEqual(json.dumps(bt.run_backtest(self.rows, CFG), sort_keys=True), json.dumps(self.receipt, sort_keys=True))

    def test_a_rule_that_works_only_in_the_fit_period_is_dropped(self):
        flipped = [dict(row, outcome=-row["outcome"] if row["asof"] >= "2024-01-01" else row["outcome"]) for row in self.rows]
        got = bt.run_backtest(flipped, CFG)["rules"]["R01_REV_GROWTH_20"]
        self.assertEqual(got["verdict"], "DROPPED")
        self.assertTrue(any(reason.startswith("TEST_SIGN") for reason in got["reasons"]))

    def test_terminal_names_count_as_minus_100_and_the_optimistic_treatment_must_agree(self):
        killed = [dict(row, terminal=True) if (row["features"]["revenue_yoy"] < 0 and row["asof"] >= "2024-01-01" and int(row["cik"]) % 2) else row for row in self.rows]
        got = bt.run_backtest(killed, CFG)["rules"]["R01_REV_GROWTH_20"]["treatments"]
        self.assertGreater(got["PESSIMISTIC_TERMINAL_MINUS_100"]["test"]["mean_spread"], got["EXCLUDE_TERMINAL"]["test"]["mean_spread"])

    def test_silent_members_count_as_gone_only_in_the_third_treatment(self):
        silent = [dict(row, outcome=None, silent=True) if (row["features"]["revenue_yoy"] < 0 and row["asof"] >= "2024-01-01" and int(row["cik"]) % 2) else row for row in self.rows]
        got = bt.run_backtest(silent, CFG)["rules"]["R01_REV_GROWTH_20"]["treatments"]
        self.assertGreater(got[bt.TREATMENTS[2]]["test"]["mean_spread"], got[bt.TREATMENTS[0]]["test"]["mean_spread"])
        self.assertEqual(got[bt.TREATMENTS[1]]["test"]["n_pass"], got[bt.TREATMENTS[0]]["test"]["n_pass"])   # the other treatments still drop them

    def test_a_ci_spanning_zero_is_kept_only_as_marginal(self):
        good = {"fit": {"enough": True, "mean_spread": 0.1}, "test": {"enough": True, "mean_spread": 0.1, "share_expected_sign": 1.0}}
        verdict = lambda ci: bt._decide({name: dict(good, test_mean_ci95=ci) for name in bt.TREATMENTS}, "higher")[0]  # noqa: E731
        self.assertEqual((verdict([0.02, 0.2]), verdict([-0.01, 0.2]), verdict(None)), ("KEPT", "KEPT_MARGINAL", "KEPT_MARGINAL"))
        third = lambda ci: bt._decide({name: dict(good, test_mean_ci95=[0.02, 0.2] if name != bt.TREATMENTS[2] else ci) for name in bt.TREATMENTS}, "higher")[0]  # noqa: E731
        self.assertEqual(third([-0.01, 0.2]), "KEPT_MARGINAL")   # N05: the third treatment's CI counts, not only the primary one

    def test_too_few_names_is_not_enough_to_keep(self):
        few = [row for row in self.rows if int(row["cik"]) < 3]
        got = bt.run_backtest(few, CFG)["rules"]["R01_REV_GROWTH_20"]
        self.assertEqual(got["verdict"], "DROPPED")
        self.assertTrue(any(reason.startswith("N_TOO_SMALL") for reason in got["reasons"]))


if __name__ == "__main__":
    unittest.main()
