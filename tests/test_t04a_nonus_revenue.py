"""T04a: Non-US 1 quarterly/monthly revenue series, TREND_YOY_V1 basis, rights pins, and ADR identity map."""
from __future__ import annotations

import json
import sys
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

import nonus_revenue_t04a as t04a  # noqa: E402
import revenue_trend as trend  # noqa: E402
import sec_core_b32 as sec_b32  # noqa: E402

GOLDEN_PATH = ROOT / "tests" / "fixtures" / "t04a-nonus-revenue-golden.json"
GOLDEN = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
REPORT_DAY = date.fromisoformat(GOLDEN["report_day"])


def _parse_fpi(ticker: str) -> dict:
    spec = GOLDEN["fpi_6k"][ticker]
    obs = []
    default_ccy = None
    if "companyfacts" in spec:
        ifrs = t04a.extract_ifrs_companyfacts(spec["companyfacts"], "0" * 64, report_day=REPORT_DAY)
        default_ccy = ifrs["primary_currency"]
    for ex in spec["exhibits"]:
        obs.extend(
            t04a.parse_sec_6k_exhibit(
                ex["html"].encode("utf-8"),
                filed=ex["filed"],
                source_url=ex["url"],
                accession=ex["accession"],
                default_currency=default_ccy,
            )
        )
    adr_map = t04a.load_adr_identity_map()
    return t04a.build_basis_from_quarters(
        obs,
        report_day=REPORT_DAY,
        source_label="SEC EDGAR Form 6-K",
        source_url=obs[-1]["source_url"],
        adr_identity=adr_map.get(ticker),
    )


class AllowlistAndRightsPinTests(unittest.TestCase):
    def test_sec_b32_allowlist_stays_sec_only_while_t04a_adds_twse_tpex(self):
        self.assertNotIn("openapi.twse.com.tw", sec_b32.ALLOWED_HOSTS)
        self.assertNotIn("www.tpex.org.tw", sec_b32.ALLOWED_HOSTS)
        self.assertEqual(
            t04a.ALLOWED_HOSTS,
            frozenset(("data.sec.gov", "www.sec.gov", "openapi.twse.com.tw", "www.tpex.org.tw")),
        )
        for bad in (
            "http://openapi.twse.com.tw/v1/opendata/t187ap05_L",
            "https://query1.finance.yahoo.com/v8/finance/chart/TSM",
            "https://mops.twse.com.tw/mops/web/index",
            "https://www.sec.gov:8443/Archives/edgar/data/1/a.htm",
            "https://user:pass@www.sec.gov/Archives/edgar/data/1/a.htm",
        ):
            with self.assertRaises(t04a.NonUsSourceError):
                t04a.assert_allowed_url(bad)

    def test_rights_pins_approved_and_host_bound(self):
        pins = t04a.load_rights_pins()
        self.assertEqual(
            set(pins),
            {"sec_edgar_fpi_6k_20f_40f", "twse_monthly_revenue_openapi", "tpex_monthly_revenue_openapi"},
        )
        for row in pins.values():
            self.assertEqual(row["terms_review_status"], "approved")
            self.assertTrue(set(row["allowed_hosts"]).issubset(t04a.ALLOWED_HOSTS))

    def test_6k_parser_refuses_non_www_sec_gov_host(self):
        with self.assertRaises(t04a.NonUsSourceError):
            t04a.parse_sec_6k_exhibit(
                b"<html></html>",
                filed="2026-10-15",
                source_url="https://openapi.twse.com.tw/v1/opendata/t187ap05_L",
            )


class GoldenFpi6KAndIfrsTests(unittest.TestCase):
    def test_tsm_6k_quarterly_twd_and_separate_adr_identity(self):
        res = _parse_fpi("TSM")
        self.assertEqual((res["status"], res["currency"], res["quarter_end"]), ("OK", "TWD", "2026-09-30"))
        basis = res["revenue_trend_basis"]
        self.assertEqual(set(basis.keys()), trend.BASIS_KEYS)
        self.assertIsNotNone(trend.validate_basis(basis, REPORT_DAY))
        self.assertEqual(
            basis["revenue_quarters"],
            [
                {"end": "2025-12-31", "revenue": 1_046_090_000_000.0},
                {"end": "2026-03-31", "revenue": 1_134_100_000_000.0},
                {"end": "2026-06-30", "revenue": 1_270_380_000_000.0},
                {"end": "2026-09-30", "revenue": 1_494_240_000_000.0},
            ],
        )
        self.assertAlmostEqual(basis["yoy"], 1494.24 / 989.92 - 1, places=6)
        self.assertAlmostEqual(basis["yoy_prev"], 1270.38 / 933.79 - 1, places=6)
        self.assertEqual((res["revenue_trend"]["tier"], res["revenue_trend"]["currency"]), ("A", "TWD"))
        # TSM ADR <-> 2330.TW kept as separate identity with ratio 5 for T08, no price conversion
        self.assertEqual(res["adr_identity"]["adr_symbol"], "TSM")
        self.assertEqual(res["adr_identity"]["local_symbol"], "2330.TW")
        self.assertEqual(res["adr_identity"]["adr_ratio"], 5)
        self.assertTrue(res["adr_identity"]["separate_identity"])
        self.assertFalse(res["adr_identity"]["price_converted"])

    def test_ccj_40f_ifrs_and_6k_mda_cad_quarterly_series(self):
        spec = GOLDEN["fpi_6k"]["CCJ"]
        ifrs = t04a.extract_ifrs_companyfacts(spec["companyfacts"], "c" * 64, report_day=REPORT_DAY)
        self.assertEqual(ifrs["primary_currency"], "CAD")
        self.assertGreaterEqual(len(ifrs["annual_rows"]), 1)
        self.assertEqual(ifrs["annual_rows"][0]["unit"], "CAD")
        self.assertEqual(ifrs["direct_quarterly"]["status"], "UNAVAILABLE")

        res = _parse_fpi("CCJ")
        self.assertEqual((res["status"], res["currency"], res["quarter_end"]), ("OK", "CAD", "2026-09-30"))
        basis = res["revenue_trend_basis"]
        self.assertEqual(
            basis["revenue_quarters"],
            [
                {"end": "2025-12-31", "revenue": 1_201_000_000.0},
                {"end": "2026-03-31", "revenue": 845_000_000.0},
                {"end": "2026-06-30", "revenue": 814_000_000.0},
                {"end": "2026-09-30", "revenue": 619_000_000.0},
            ],
        )
        self.assertAlmostEqual(basis["yoy"], 619 / 615 - 1, places=6)
        self.assertAlmostEqual(basis["yoy_prev"], 814 / 877 - 1, places=6)
        self.assertEqual((res["revenue_trend"]["tier"], res["revenue_trend"]["currency"]), ("A", "CAD"))
        self.assertEqual(res["revenue_trend"]["baseline"], 3_479_000_000.0)

    def test_asx_nbis_and_poet_6k_quarterly_series_and_trends(self):
        asx = _parse_fpi("ASX")
        self.assertEqual((asx["status"], asx["currency"], asx["quarter_end"]), ("OK", "TWD", "2026-09-30"))
        self.assertEqual(asx["revenue_trend_basis"]["revenue_quarters"][3]["revenue"], 244_161_000_000.0)
        self.assertEqual(asx["adr_identity"]["local_symbol"], "3711.TW")
        self.assertEqual(asx["adr_identity"]["adr_ratio"], 2)

        nbis = _parse_fpi("NBIS")
        self.assertEqual((nbis["status"], nbis["currency"], nbis["quarter_end"]), ("OK", "USD", "2026-09-30"))
        self.assertEqual(nbis["revenue_trend_basis"]["revenue_quarters"][3]["revenue"], 980_800_000.0)
        self.assertEqual((nbis["revenue_trend"]["tier"], nbis["revenue_trend"]["tier_b_reason"]), ("B", "YOY_OUT_OF_RANGE"))

        poet = _parse_fpi("POET")
        self.assertEqual((poet["status"], poet["currency"], poet["quarter_end"]), ("OK", "USD", "2026-09-30"))
        self.assertEqual(poet["revenue_trend_basis"]["revenue_quarters"][3]["revenue"], 1_026_087.0)
        self.assertEqual((poet["revenue_trend"]["tier"], poet["revenue_trend"]["capped"]), ("A", "UPPER"))


class TaiwanMonthlyOpenApiAndAggregationTests(unittest.TestCase):
    def test_twse_2330_and_3661_plus_tpex_monthly_feed_parsing(self):
        twse_raw = json.dumps(GOLDEN["tw_openapi"]["twse_t187ap05_L"], ensure_ascii=False).encode("utf-8")
        tpex_raw = json.dumps(GOLDEN["tw_openapi"]["tpex_mopsfin_t187ap05_O"], ensure_ascii=False).encode("utf-8")
        twse = t04a.parse_tw_monthly_feed(
            twse_raw, source_id="TWSE", source_url=t04a.TWSE_MONTHLY_URL,
            symbols=("2330.TW", "3711.TW", "3006.TW", "3661.TW", "6451.TW"),
        )
        tpex = t04a.parse_tw_monthly_feed(
            tpex_raw, source_id="TPEX", source_url=t04a.TPEX_MONTHLY_URL,
            symbols=("3363.TWO", "5351.TWO"),
        )
        self.assertEqual(set(twse), {"2330.TW", "3711.TW", "3006.TW", "3661.TW", "6451.TW"})
        self.assertEqual(set(tpex), {"3363.TWO", "5351.TWO"})

        # 2330.TW (TWSE separate identity from TSM ADR)
        r2330 = twse["2330.TW"]
        self.assertEqual((r2330["latest_month"], r2330["currency"]), ("2026-10", "TWD"))
        self.assertEqual(r2330["monthly_revenue_twd"], 586_890_319_000.0)
        self.assertAlmostEqual(r2330["monthly_yoy"], 0.597098, places=5)
        self.assertEqual(r2330["source_sha256"], t04a._sha256(twse_raw))

        # 3661.TW (Alchip)
        r3661 = twse["3661.TW"]
        self.assertEqual(r3661["monthly_revenue_twd"], 10_260_317_000.0)
        self.assertAlmostEqual(r3661["monthly_yoy"], 5.158077, places=5)
        self.assertEqual(r3661["ytd_revenue_twd"], 48_060_430_000.0)

        # Single-month cold snapshot must NOT invent quarters -> MONTHLY_HISTORY_INSUFFICIENT
        cold = t04a.aggregate_tw_monthly_to_trend_basis(
            "3661.TW", r3661["months"], report_day=REPORT_DAY,
            source_id="TWSE", source_url=t04a.TWSE_MONTHLY_URL,
        )
        self.assertEqual((cold["status"], cold["reason"]), ("UNAVAILABLE", "MONTHLY_HISTORY_INSUFFICIENT"))
        self.assertIsNone(cold["revenue_trend_basis"])

    def test_3661_and_2330_calendar_quarter_aggregation_produces_valid_t03_basis(self):
        sha = "f" * 64
        # 18 months (2025-04..2026-09) + 2026-10 (partial Q4 -> ignored, never extrapolated)
        months_3661 = {}
        monthly_vals = {
            "2025-04": 3_100e6, "2025-05": 3_200e6, "2025-06": 3_300e6,  # 2Q25 = 9,600M
            "2025-07": 2_800e6, "2025-08": 2_900e6, "2025-09": 3_000e6,  # 3Q25 = 8,700M
            "2025-10": 1_666.156e6, "2025-11": 2_100e6, "2025-12": 2_400e6,  # 4Q25 = 6,166.156M
            "2026-01": 3_200e6, "2026-02": 3_400e6, "2026-03": 3_600e6,  # 1Q26 = 10,200M
            "2026-04": 3_800e6, "2026-05": 4_100e6, "2026-06": 4_400e6,  # 2Q26 = 12,300M
            "2026-07": 4_500e6, "2026-08": 5_000e6, "2026-09": 9_978.701e6,  # 3Q26 = 19,478.701M
            "2026-10": 10_260.317e6,  # partial Q4 -> must not form 2026-12-31
        }
        for ym, val in monthly_vals.items():
            yr, mo = int(ym[:4]), int(ym[5:7])
            filed_yr, filed_mo = (yr + 1, 1) if mo == 12 else (yr, mo + 1)
            months_3661[ym] = {
                "ym": ym, "revenue_twd": val, "filed": f"{filed_yr:04d}-{filed_mo:02d}-10",
                "source_url": t04a.TWSE_MONTHLY_URL, "source_sha256": sha,
            }
        res = t04a.aggregate_tw_monthly_to_trend_basis(
            "3661.TW", months_3661, report_day=REPORT_DAY,
            source_id="TWSE", source_url=t04a.TWSE_MONTHLY_URL,
        )
        self.assertEqual((res["status"], res["currency"], res["quarter_end"]), ("OK", "TWD", "2026-09-30"))
        basis = res["revenue_trend_basis"]
        self.assertIsNotNone(trend.validate_basis(basis, REPORT_DAY))
        self.assertEqual(basis["source_sha256"], sha)
        self.assertEqual([q["end"] for q in basis["revenue_quarters"]], ["2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"])
        self.assertAlmostEqual(basis["revenue_quarters"][3]["revenue"], 19_478_701_000.0, places=0)
        self.assertAlmostEqual(basis["yoy"], 19_478.701 / 8_700.0 - 1, places=5)
        self.assertAlmostEqual(basis["yoy_prev"], 12_300.0 / 9_600.0 - 1, places=5)
        self.assertEqual((res["revenue_trend"]["tier"], res["revenue_trend"]["currency"]), ("A", "TWD"))

    def test_coverage_summary_reports_exact_ratios_and_named_reasons(self):
        results = {t: _parse_fpi(t) for t in t04a.T04A_FPI_ISSUERS}
        twse_raw = json.dumps(GOLDEN["tw_openapi"]["twse_t187ap05_L"], ensure_ascii=False).encode("utf-8")
        tpex_raw = json.dumps(GOLDEN["tw_openapi"]["tpex_mopsfin_t187ap05_O"], ensure_ascii=False).encode("utf-8")
        tw = {
            **t04a.parse_tw_monthly_feed(twse_raw, source_id="TWSE", source_url=t04a.TWSE_MONTHLY_URL, symbols=t04a.T04A_TW_ISSUERS),
            **t04a.parse_tw_monthly_feed(tpex_raw, source_id="TPEX", source_url=t04a.TPEX_MONTHLY_URL, symbols=t04a.T04A_TW_ISSUERS),
        }
        for sym in t04a.T04A_TW_ISSUERS:
            results[sym] = t04a.aggregate_tw_monthly_to_trend_basis(
                sym, tw[sym]["months"], report_day=REPORT_DAY, source_id=tw[sym]["source_id"], source_url=tw[sym]["source_url"],
            )
        cov = t04a.summarize_t04a_coverage(results, [*t04a.T04A_FPI_ISSUERS, *t04a.T04A_TW_ISSUERS])
        self.assertEqual(cov["quarterly_ratio"], "5/10")
        self.assertEqual(cov["any_revenue_ratio"], "10/10")
        self.assertEqual(len(cov["missing_reasons"]), 5)
        self.assertTrue(all(r == "MONTHLY_HISTORY_INSUFFICIENT" for r in cov["missing_reasons"].values()))


if __name__ == "__main__":
    unittest.main()
