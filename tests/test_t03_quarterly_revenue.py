"""T03: Quarterly revenue derivation, Q4 guard, separate sealed revenue_trend_basis, and coverage (SPIKE-F13 option B)."""
from __future__ import annotations

import copy
import json
import sys
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

import bottleneck_top20_v3 as engine  # noqa: E402
import publish_sealed_snapshot as publisher  # noqa: E402
import revenue_trend as trend  # noqa: E402
import sec_core_b33 as b33  # noqa: E402
from tests.test_bottleneck_top20_v3 import fixture_names_for  # noqa: E402

GOLDEN_PATH = ROOT / "tests" / "fixtures" / "t03-sec-companyfacts-golden.json"
GOLDEN = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
REPORT_DAY = date.fromisoformat(GOLDEN["report_day"])


def _issuer(ticker: str) -> tuple[int, str, dict]:
    row = GOLDEN["issuers"][ticker]
    return row["cik"], row["source_sha256"], copy.deepcopy(row["companyfacts"])


def _annual_fund(cik: int, sha: str, basis: dict | None = None) -> dict:
    base = {
        "source": "SEC_EDGAR_ACC_BOUND_10K",
        "source_url": f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json",
        "form": "10-K",
        "filed": "2026-02-25",
        "accession": "0001045810-26-000001",
        "revenue": 215_938_000_000.0,
        "revenue_unit": "USD",
        "quarter_end": "2025-12-31",
        "revenue_yoy": 0.65,
        "revenue_yoy_prev": None,
        "gross_margin_change": None,
        "rpo_yoy": None,
        "shares_yoy": None,
        "rpo": None,
        "evidence_sha256": sha,
        "both_annual_acc_bound": True,
    }
    if basis is not None:
        base["revenue_trend_basis"] = basis
    return base


class GoldenCompanyfactsTests(unittest.TestCase):
    def test_nvda_january_fy_derived_q4_and_trend(self):
        cik, sha, facts = _issuer("NVDA")
        q = b33.derive_quarterly_revenue(facts, sha, report_day=REPORT_DAY)
        self.assertEqual((q["status"], q["reason"]), ("OK", None))
        basis = q["revenue_trend_basis"]
        self.assertEqual(basis["quarter_end"], "2026-07-26")
        self.assertEqual(basis["source_sha256"], sha)
        self.assertEqual(
            basis["revenue_quarters"],
            [
                {"end": "2025-10-26", "revenue": 57_006_000_000.0},
                {"end": "2026-01-25", "revenue": 68_127_000_000.0},
                {"end": "2026-04-26", "revenue": 81_615_000_000.0},
                {"end": "2026-07-26", "revenue": 96_221_000_000.0},
            ],
        )
        # Q4 2026-01-25 is derived FY - 9M; both filed dates preserved in operands.
        q4_ops = basis["operands"][1]
        self.assertEqual(len(q4_ops), 2)
        self.assertEqual((q4_ops[0]["val"], q4_ops[0]["filed"]), (215_938_000_000.0, "2026-02-25"))
        self.assertEqual((q4_ops[1]["val"], q4_ops[1]["filed"]), (147_811_000_000.0, "2025-11-19"))
        self.assertAlmostEqual(basis["yoy"], 1.058511, places=5)
        self.assertAlmostEqual(basis["yoy_prev"], 0.852276, places=5)

        tr = trend.build(_annual_fund(cik, sha, basis), REPORT_DAY)
        self.assertIsNotNone(tr)
        self.assertEqual((tr["anchor"], tr["tier"], tr["capped"]), ("2026-07-26", "A", None))
        self.assertAlmostEqual(tr["growth"], 0.955394, places=5)
        self.assertAlmostEqual(tr["baseline"], 302_969_000_000.0, places=0)
        self.assertAlmostEqual(round(tr["m6"]["amount"]), 244_684_303_184)
        self.assertAlmostEqual(round(tr["m12"]["amount"]), 592_423_730_362)

    def test_mu_53_week_q4_98_days_tier_b_flat(self):
        cik, sha, facts = _issuer("MU")
        q = b33.derive_quarterly_revenue(facts, sha, report_day=REPORT_DAY)
        self.assertEqual(q["status"], "OK")
        basis = q["revenue_trend_basis"]
        self.assertEqual(basis["quarter_end"], "2026-09-03")
        q4_ops = basis["operands"][3]
        self.assertEqual(len(q4_ops), 2)
        self.assertEqual((date.fromisoformat(q4_ops[0]["end"]) - date.fromisoformat(q4_ops[1]["end"])).days, 98)
        self.assertEqual((q4_ops[0]["filed"], q4_ops[1]["filed"]), ("2026-10-09", "2026-06-25"))
        self.assertEqual(basis["revenue_quarters"][3]["revenue"], 54_229_000_000.0)
        self.assertAlmostEqual(basis["yoy"], 3.792665, places=5)
        self.assertAlmostEqual(basis["yoy_prev"], 3.457155, places=5)

        tr = trend.build(_annual_fund(cik, sha, basis), REPORT_DAY)
        self.assertEqual((tr["tier"], tr["tier_b_reason"]), ("B", "YOY_OUT_OF_RANGE"))
        self.assertEqual(tr["baseline"], 133_188_000_000.0)
        self.assertEqual(tr["m6"]["amount"], 108_458_000_000.0)
        self.assertEqual(tr["m12"]["amount"], 216_916_000_000.0)

    def test_avgo_and_mrvl_golden_series_and_trends(self):
        cik_a, sha_a, facts_a = _issuer("AVGO")
        qa = b33.derive_quarterly_revenue(facts_a, sha_a, report_day=REPORT_DAY)
        self.assertEqual(qa["status"], "OK")
        ba = qa["revenue_trend_basis"]
        self.assertEqual(ba["quarter_end"], "2026-08-02")
        self.assertEqual(ba["revenue_quarters"][0], {"end": "2025-11-02", "revenue": 18_015_000_000.0})
        self.assertEqual(len(ba["operands"][0]), 2)
        self.assertEqual((ba["operands"][0][0]["filed"], ba["operands"][0][1]["filed"]), ("2025-12-18", "2026-09-10"))
        tra = trend.build(_annual_fund(cik_a, sha_a, ba), REPORT_DAY)
        self.assertEqual((tra["tier"], tra["anchor"]), ("A", "2026-08-02"))
        self.assertAlmostEqual(tra["growth"], 0.666871, places=5)
        self.assertEqual(tra["baseline"], 89_104_000_000.0)

        cik_m, sha_m, facts_m = _issuer("MRVL")
        qm = b33.derive_quarterly_revenue(facts_m, sha_m, report_day=REPORT_DAY)
        self.assertEqual(qm["status"], "OK")
        bm = qm["revenue_trend_basis"]
        self.assertEqual(bm["quarter_end"], "2026-08-01")
        self.assertEqual(bm["revenue_quarters"][1], {"end": "2026-01-31", "revenue": 2_218_700_000.0})
        self.assertEqual(len(bm["operands"][1]), 2)
        self.assertEqual((bm["operands"][1][0]["filed"], bm["operands"][1][1]["filed"]), ("2026-03-11", "2025-12-03"))
        trm = trend.build(_annual_fund(cik_m, sha_m, bm), REPORT_DAY)
        self.assertEqual((trm["tier"], trm["anchor"]), ("A", "2026-08-01"))
        self.assertAlmostEqual(trm["growth"], 0.320584, places=5)
        self.assertEqual(trm["baseline"], 9_450_300_000.0)

    def test_crwv_restatement_rounding_uses_latest_filed_9m(self):
        cik, sha, facts = _issuer("CRWV")
        # Confirm both original (3,559,096,000) and restated (3,559,000,000) 9M rows exist in fixture.
        usd_rows = facts["facts"]["us-gaap"]["RevenueFromContractWithCustomerExcludingAssessedTax"]["units"]["USD"]
        nine_m_vals = {r["val"] for r in usd_rows if r.get("start") == "2025-01-01" and r.get("end") == "2025-09-30"}
        self.assertIn(3_559_096_000, nine_m_vals)
        self.assertIn(3_559_000_000, nine_m_vals)

        q = b33.derive_quarterly_revenue(facts, sha, report_day=REPORT_DAY)
        self.assertEqual(q["status"], "OK")
        basis = q["revenue_trend_basis"]
        self.assertEqual(basis["revenue_quarters"][0], {"end": "2025-12-31", "revenue": 1_572_000_000.0})
        self.assertEqual(basis["operands"][0][1]["val"], 3_559_000_000.0)
        self.assertEqual((basis["operands"][0][0]["filed"], basis["operands"][0][1]["filed"]), ("2026-03-02", "2026-11-12"))
        tr = trend.build(_annual_fund(cik, sha, basis), REPORT_DAY)
        self.assertEqual((tr["tier"], tr["capped"], tr["growth"]), ("A", "UPPER", 1.0))
        self.assertEqual(tr["baseline"], 9_886_000_000.0)
        self.assertEqual(tr["m6"]["amount"], 7_300_000_000.0)
        self.assertEqual(tr["m12"]["amount"], 19_772_000_000.0)

    def test_tsm_and_nbis_return_no_series_ifrs_reason(self):
        for ticker in ("TSM", "NBIS"):
            _, sha, facts = _issuer(ticker)
            q = b33.derive_quarterly_revenue(facts, sha, report_day=REPORT_DAY)
            self.assertEqual(q["status"], "UNAVAILABLE", ticker)
            self.assertEqual(q["reason"], "NO_SERIES_IFRS", ticker)
            self.assertIsNone(q["revenue_trend_basis"], ticker)


class Q4GuardTests(unittest.TestCase):
    def _synthetic_facts(self, fy_val: float, ytd_val: float, q1_next_val: float | None = 110.0) -> dict:
        rows = [
            {"start": "2025-01-01", "end": "2025-03-31", "filed": "2025-05-01", "val": 100.0, "form": "10-Q"},
            {"start": "2025-04-01", "end": "2025-06-30", "filed": "2025-08-01", "val": 100.0, "form": "10-Q"},
            {"start": "2025-07-01", "end": "2025-09-30", "filed": "2025-11-01", "val": 100.0, "form": "10-Q"},
            {"start": "2025-01-01", "end": "2025-09-30", "filed": "2025-11-01", "val": ytd_val, "form": "10-Q"},
            {"start": "2025-01-01", "end": "2025-12-31", "filed": "2026-02-20", "val": fy_val, "form": "10-K"},
        ]
        if q1_next_val is not None:
            rows.append({"start": "2026-01-01", "end": "2026-03-31", "filed": "2026-05-01", "val": q1_next_val, "form": "10-Q"})
            rows.append({"start": "2026-04-01", "end": "2026-06-30", "filed": "2026-08-01", "val": q1_next_val, "form": "10-Q"})
        return {"cik": 999999, "facts": {"us-gaap": {"Revenues": {"units": {"USD": rows}}}}}

    def test_negative_derived_q4_rejected_with_both_filed_dates(self):
        facts = self._synthetic_facts(fy_val=280.0, ytd_val=300.0)  # Q4 = -20
        q = b33.derive_quarterly_revenue(facts, "a" * 64, report_day=date(2026, 9, 1))
        self.assertEqual(q["status"], "UNAVAILABLE")
        self.assertEqual(q["reason"], "Q4_GUARD_NEGATIVE")
        self.assertIsNone(q["revenue_trend_basis"])
        self.assertEqual(len(q["q4_rejections"]), 1)
        rej = q["q4_rejections"][0]
        self.assertEqual(rej["val"], -20.0)
        self.assertEqual([op["filed"] for op in rej["operands"]], ["2026-02-20", "2025-11-01"])

    def test_outlier_derived_q4_outside_both_neighbours_rejected(self):
        # Q3=100, Q1=110; derived Q4 = 260 (> 2x both 100 and 110)
        facts = self._synthetic_facts(fy_val=560.0, ytd_val=300.0, q1_next_val=110.0)
        q = b33.derive_quarterly_revenue(facts, "b" * 64, report_day=date(2026, 9, 1))
        self.assertEqual((q["status"], q["reason"]), ("UNAVAILABLE", "Q4_GUARD_OUTLIER"))
        self.assertIsNone(q["revenue_trend_basis"])
        self.assertEqual([op["filed"] for op in q["q4_rejections"][0]["operands"]], ["2026-02-20", "2025-11-01"])

        # Low outlier: Q3=100, Q1=110; derived Q4 = 40 (< 0.5x both 100 and 110)
        facts_low = self._synthetic_facts(fy_val=340.0, ytd_val=300.0, q1_next_val=110.0)
        q_low = b33.derive_quarterly_revenue(facts_low, "c" * 64, report_day=date(2026, 9, 1))
        self.assertEqual((q_low["status"], q_low["reason"]), ("UNAVAILABLE", "Q4_GUARD_OUTLIER"))

    def test_latest_q4_outlier_fails_closed(self):
        # Latest quarter itself is a derived Q4 = 300 vs Q3 = 100 (no Q1 yet)
        facts = self._synthetic_facts(fy_val=600.0, ytd_val=300.0, q1_next_val=None)
        q = b33.derive_quarterly_revenue(facts, "d" * 64, report_day=date(2026, 4, 1))
        self.assertEqual((q["status"], q["reason"]), ("UNAVAILABLE", "Q4_GUARD_OUTLIER"))
        self.assertIsNone(q["revenue_trend_basis"])

    def test_step_up_matching_one_neighbour_is_accepted(self):
        # Q3=100, Q4=240 (2.4x Q3), Q1=220 (Q4 is 1.09x Q1 -> within [0.5x, 2x] of Q1)
        facts = self._synthetic_facts(fy_val=540.0, ytd_val=300.0, q1_next_val=220.0)
        q = b33.derive_quarterly_revenue(facts, "e" * 64, report_day=date(2026, 9, 1))
        self.assertEqual(q["status"], "OK")
        self.assertEqual(q["q4_rejections"], [])
        self.assertEqual(q["revenue_trend_basis"]["revenue_quarters"][1]["revenue"], 240.0)


class SeparateBasisScoreAndSealerTests(unittest.TestCase):
    def setUp(self):
        saved = publisher.company_deep_report.load_order_scenarios
        publisher.company_deep_report.load_order_scenarios = lambda *args, **kwargs: {}
        self.addCleanup(setattr, publisher.company_deep_report, "load_order_scenarios", saved)
        registry_dir = tempfile.TemporaryDirectory()
        self.addCleanup(registry_dir.cleanup)
        registry = Path(registry_dir.name) / "order-claims-v2.json"
        registry.write_text(json.dumps({"schema": "order-claims-v2", "issuers": {}, "documents": [], "claims": []}), encoding="utf-8")
        saved_registry = publisher.order_claims.REGISTRY_PATH
        publisher.order_claims.REGISTRY_PATH = registry
        self.addCleanup(setattr, publisher.order_claims, "REGISTRY_PATH", saved_registry)

    def test_strict_ranked_fund_preserves_pinned_score_fields(self):
        cik, sha, facts = _issuer("NVDA")
        q = b33.derive_quarterly_revenue(facts, sha, report_day=REPORT_DAY)
        row_without = {
            "ticker": "NVDA", "cik": cik, "both_revenue_operands_sec_bound": True,
            "form": "10-K", "filed": "2026-02-25", "accession": "0001045810-26-000001",
            "revenue_usd": 215_938_000_000.0, "period_end": "2026-01-25",
            "revenue_yoy": 0.654321, "revenue_yoy_prev": None, "source_sha256": sha,
        }
        row_with = {**row_without, "revenue_trend_basis": q["revenue_trend_basis"]}
        f_without = b33.strict_ranked_fund("NVDA", cik, {"NVDA": row_without})
        f_with = b33.strict_ranked_fund("NVDA", cik, {"NVDA": row_with})
        # Score inputs and capture_score are identical
        self.assertEqual(engine.capture_score(f_without), engine.capture_score(f_with))
        for k in ("quarter_end", "revenue_yoy", "revenue_yoy_prev", "gross_margin_change", "rpo_yoy", "shares_yoy", "revenue"):
            self.assertEqual(f_without[k], f_with[k], k)
        self.assertEqual(f_with["revenue_trend_basis"]["quarter_end"], "2026-07-26")

    def test_sealer_emits_basis_and_trend_without_touching_annual_fundamentals_or_lineage(self):
        cik, sha, facts = _issuer("NVDA")
        q = b33.derive_quarterly_revenue(facts, sha, report_day=REPORT_DAY)
        basis = q["revenue_trend_basis"]
        fund = _annual_fund(cik, sha, basis)
        now = datetime(2026, 11, 26, 12, 0, tzinfo=timezone.utc)
        entry = {
            "rank": 1, "symbol": "NVDA", "name": "NVIDIA Corp", "layer": "compute", "archetype": "COMPOUNDER", "score": 82.0,
            "role": "demand anchor", "role_source": {"url": "https://x.com/a/status/1", "date": "2026-09-03"},
            "score_parts": {"layer_heat": 10, "capture": 25, "lead": 15, "confirmation": 15, "size": 10, "penalty": 0},
            "fundamentals": fund,
            "market": {"source": "Yahoo", "source_url": "https://finance.yahoo.com/quote/NVDA", "asof": "2026-11-25",
                       "ret_6m": 0.4, "ret_1y": 0.9, "cagr_2y": 0.8, "currency": "USD", "price": 150.0},
            "market_cap_usd": 3e12, "serenity": None, "leopold": None,
        }
        doc = {
            "schema": "v213-bottleneck-top20-v3", "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "leads": {},
            "top": [{**entry, "rank": i + 1, "symbol": "NVDA" if i == 0 else f"S{i}"} for i in range(12)],
            "industries": [{"rank": 1, "id": "compute", "name_zh": "算力", "chain": "compute", "leopold_constraint": "x",
                            "explosiveness": 60.0, "median_revenue_yoy": 0.5, "median_acceleration": 0.1,
                            "median_return_6m": 0.4, "fund_13f_weight": 0.1, "serenity_heat": 10.0, "news": None}],
        }
        saved = publisher.build_zh_names.names_for
        publisher.build_zh_names.names_for = fixture_names_for({})
        try:
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "v3.json"
                path.write_text(json.dumps(doc), encoding="utf-8")
                sealed_entry = json.loads(publisher.lazy_bottleneck_v3_body(path, now)[publisher.BOTTLENECK_V3_KEY])["top"][0]
                self.assertEqual(sealed_entry["fundamentals"]["quarter_end"], "2025-12-31")
                self.assertEqual(sealed_entry["fundamentals"]["revenue_yoy"], 0.65)
                self.assertNotIn("revenue_trend_basis", sealed_entry["fundamentals"])
                self.assertEqual(sealed_entry["revenue_trend_basis"], basis)
                self.assertEqual(sealed_entry["revenue_trend"]["anchor"], "2026-07-26")

                # Tampered basis fails closed: neither basis nor trend is sealed
                bad_doc = copy.deepcopy(doc)
                bad_doc["top"][0]["fundamentals"]["revenue_trend_basis"]["source_sha256"] = "not-a-sha"
                path.write_text(json.dumps(bad_doc), encoding="utf-8")
                bad_entry = json.loads(publisher.lazy_bottleneck_v3_body(path, now)[publisher.BOTTLENECK_V3_KEY])["top"][0]
                self.assertNotIn("revenue_trend_basis", bad_entry)
                self.assertNotIn("revenue_trend", bad_entry)
        finally:
            publisher.build_zh_names.names_for = saved

    def test_coverage_summary_counts_and_named_reasons(self):
        _, sha_nvda, facts_nvda = _issuer("NVDA")
        _, sha_tsm, facts_tsm = _issuer("TSM")
        _, sha_nbis, facts_nbis = _issuer("NBIS")
        q_map = {
            "NVDA": b33.derive_quarterly_revenue(facts_nvda, sha_nvda, report_day=REPORT_DAY),
            "TSM": b33.derive_quarterly_revenue(facts_tsm, sha_tsm, report_day=REPORT_DAY),
            "NBIS": b33.derive_quarterly_revenue(facts_nbis, sha_nbis, report_day=REPORT_DAY),
        }
        cov = b33.summarize_quarterly_coverage(["NVDA", "TSM", "NBIS", "000660.KS"], ["NVDA", "TSM", "NBIS"], q_map)
        self.assertEqual(cov["ratio"], "1/3")
        self.assertEqual(cov["total_ratio"], "1/4")
        self.assertEqual(cov["missing_reasons"], {"000660.KS": "NO_SEC_IDENTITY", "NBIS": "NO_SERIES_IFRS", "TSM": "NO_SERIES_IFRS"})


if __name__ == "__main__":
    unittest.main()
