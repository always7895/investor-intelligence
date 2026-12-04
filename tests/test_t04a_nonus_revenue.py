"""T04a: Non-US quarterly/monthly revenue series, TREND_YOY_V1 basis, rights pins, and ADR identity map."""
from __future__ import annotations
import json, sys, unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT / "scripts", ROOT): sys.path.insert(0, str(p))
import nonus_revenue_t04a as t04a, revenue_trend as trend, sec_core_b32 as sec_b32  # noqa: E402

GOLDEN = json.loads((ROOT / "tests/fixtures/t04a-nonus-revenue-golden.json").read_text(encoding="utf-8"))
REPORT_DAY = date.fromisoformat(GOLDEN["report_day"])

def _parse_fpi(ticker: str) -> dict:
    spec, obs, default_ccy = GOLDEN["fpi_6k"][ticker], [], None
    if "companyfacts" in spec: default_ccy = t04a.extract_ifrs_companyfacts(spec["companyfacts"], "0" * 64, report_day=REPORT_DAY)["primary_currency"]
    for ex in spec["exhibits"]:
        obs.extend(t04a.parse_sec_6k_exhibit(ex["html"].encode("utf-8"), filed=ex["filed"], source_url=ex["url"], accession=ex["accession"], default_currency=default_ccy))
    return t04a.build_basis_from_quarters(obs, report_day=REPORT_DAY, source_label="SEC EDGAR Form 6-K", source_url=obs[-1]["source_url"], adr_identity=t04a.load_adr_identity_map().get(ticker))

def _tw_raws():
    return tuple(json.dumps(GOLDEN["tw_openapi"][k], ensure_ascii=False).encode("utf-8") for k in ("twse_t187ap05_L", "tpex_mopsfin_t187ap05_O"))

class AllowlistAndRightsPinTests(unittest.TestCase):
    def test_allowlists_pins_and_6k_host_guard(self):
        self.assertNotIn("openapi.twse.com.tw", sec_b32.ALLOWED_HOSTS); self.assertNotIn("www.tpex.org.tw", sec_b32.ALLOWED_HOSTS)
        self.assertEqual(t04a.ALLOWED_HOSTS, frozenset(("data.sec.gov", "www.sec.gov", "openapi.twse.com.tw", "www.tpex.org.tw")))
        for bad in ("http://openapi.twse.com.tw/v1/opendata/t187ap05_L", "https://query1.finance.yahoo.com/v8/finance/chart/TSM", "https://mops.twse.com.tw/mops/web/index", "https://www.sec.gov:8443/Archives/edgar/data/1/a.htm", "https://user:pass@www.sec.gov/Archives/edgar/data/1/a.htm"):
            with self.assertRaises(t04a.NonUsSourceError): t04a.assert_allowed_url(bad)
        pins = t04a.load_rights_pins()
        self.assertEqual(set(pins), {"sec_edgar_fpi_6k_20f_40f", "twse_monthly_revenue_openapi", "tpex_monthly_revenue_openapi"})
        for row in pins.values():
            self.assertEqual(row["terms_review_status"], "approved"); self.assertTrue(set(row["allowed_hosts"]).issubset(t04a.ALLOWED_HOSTS))
        with self.assertRaises(t04a.NonUsSourceError): t04a.parse_sec_6k_exhibit(b"<html></html>", filed="2026-10-15", source_url="https://openapi.twse.com.tw/v1/opendata/t187ap05_L")

class GoldenFpi6KAndIfrsTests(unittest.TestCase):
    def test_fpi_6k_and_ifrs_series(self):
        res = _parse_fpi("TSM"); basis = res["revenue_trend_basis"]
        self.assertEqual((res["status"], res["currency"], res["quarter_end"]), ("OK", "TWD", "2026-09-30"))
        self.assertEqual(set(basis), trend.BASIS_KEYS); self.assertIsNotNone(trend.validate_basis(basis, REPORT_DAY))
        self.assertEqual(basis["revenue_quarters"], [{"end": d, "revenue": v} for d, v in (("2025-12-31", 1_046_090_000_000.0), ("2026-03-31", 1_134_100_000_000.0), ("2026-06-30", 1_270_380_000_000.0), ("2026-09-30", 1_494_240_000_000.0))])
        self.assertAlmostEqual(basis["yoy"], 1494.24 / 989.92 - 1, places=6); self.assertAlmostEqual(basis["yoy_prev"], 1270.38 / 933.79 - 1, places=6)
        self.assertEqual((res["revenue_trend"]["tier"], res["revenue_trend"]["currency"]), ("A", "TWD"))
        self.assertEqual((res["adr_identity"]["adr_symbol"], res["adr_identity"]["local_symbol"], res["adr_identity"]["adr_ratio"], res["adr_identity"]["separate_identity"], res["adr_identity"]["price_converted"]), ("TSM", "2330.TW", 5, True, False))
        ifrs = t04a.extract_ifrs_companyfacts(GOLDEN["fpi_6k"]["CCJ"]["companyfacts"], "c" * 64, report_day=REPORT_DAY)
        self.assertEqual((ifrs["primary_currency"], ifrs["annual_rows"][0]["unit"], ifrs["direct_quarterly"]["status"]), ("CAD", "CAD", "UNAVAILABLE"))
        self.assertGreaterEqual(len(ifrs["annual_rows"]), 1)
        ccj = _parse_fpi("CCJ"); cb = ccj["revenue_trend_basis"]
        self.assertEqual((ccj["status"], ccj["currency"], ccj["quarter_end"]), ("OK", "CAD", "2026-09-30"))
        self.assertEqual(cb["revenue_quarters"], [{"end": d, "revenue": v} for d, v in (("2025-12-31", 1_201_000_000.0), ("2026-03-31", 845_000_000.0), ("2026-06-30", 814_000_000.0), ("2026-09-30", 619_000_000.0))])
        self.assertAlmostEqual(cb["yoy"], 619 / 615 - 1, places=6); self.assertAlmostEqual(cb["yoy_prev"], 814 / 877 - 1, places=6)
        self.assertEqual((ccj["revenue_trend"]["tier"], ccj["revenue_trend"]["currency"], ccj["revenue_trend"]["baseline"]), ("A", "CAD", 3_479_000_000.0))
        asx, nbis, poet = _parse_fpi("ASX"), _parse_fpi("NBIS"), _parse_fpi("POET")
        self.assertEqual((asx["status"], asx["currency"], asx["quarter_end"], asx["revenue_trend_basis"]["revenue_quarters"][3]["revenue"], asx["adr_identity"]["local_symbol"], asx["adr_identity"]["adr_ratio"]), ("OK", "TWD", "2026-09-30", 244_161_000_000.0, "3711.TW", 2))
        self.assertEqual((nbis["status"], nbis["currency"], nbis["quarter_end"], nbis["revenue_trend_basis"]["revenue_quarters"][3]["revenue"], nbis["revenue_trend"]["tier"], nbis["revenue_trend"]["tier_b_reason"]), ("OK", "USD", "2026-09-30", 980_800_000.0, "B", "YOY_OUT_OF_RANGE"))
        self.assertEqual((poet["status"], poet["currency"], poet["quarter_end"], poet["revenue_trend_basis"]["revenue_quarters"][3]["revenue"], poet["revenue_trend"]["tier"], poet["revenue_trend"]["capped"]), ("OK", "USD", "2026-09-30", 1_026_087.0, "A", "UPPER"))

class TaiwanMonthlyOpenApiAndAggregationTests(unittest.TestCase):
    def test_twse_tpex_parsing_cold_rejection_aggregation_and_coverage(self):
        twse_raw, tpex_raw = _tw_raws()
        twse = t04a.parse_tw_monthly_feed(twse_raw, source_id="TWSE", source_url=t04a.TWSE_MONTHLY_URL, symbols=("2330.TW", "3711.TW", "3006.TW", "3661.TW", "6451.TW"))
        tpex = t04a.parse_tw_monthly_feed(tpex_raw, source_id="TPEX", source_url=t04a.TPEX_MONTHLY_URL, symbols=("3363.TWO", "5351.TWO"))
        self.assertEqual(set(twse), {"2330.TW", "3711.TW", "3006.TW", "3661.TW", "6451.TW"}); self.assertEqual(set(tpex), {"3363.TWO", "5351.TWO"})
        r2330, r3661 = twse["2330.TW"], twse["3661.TW"]
        self.assertEqual((r2330["latest_month"], r2330["currency"], r2330["monthly_revenue_twd"], r2330["source_sha256"]), ("2026-10", "TWD", 586_890_319_000.0, t04a._sha256(twse_raw)))
        self.assertAlmostEqual(r2330["monthly_yoy"], 0.597098, places=5)
        self.assertEqual((r3661["monthly_revenue_twd"], r3661["ytd_revenue_twd"]), (10_260_317_000.0, 48_060_430_000.0)); self.assertAlmostEqual(r3661["monthly_yoy"], 5.158077, places=5)
        cold = t04a.aggregate_tw_monthly_to_trend_basis("3661.TW", r3661["months"], report_day=REPORT_DAY, source_id="TWSE", source_url=t04a.TWSE_MONTHLY_URL)
        self.assertEqual((cold["status"], cold["reason"], cold["revenue_trend_basis"]), ("UNAVAILABLE", "MONTHLY_HISTORY_INSUFFICIENT", None))
        sha, vals = "f" * 64, {"2025-04": 3_100e6, "2025-05": 3_200e6, "2025-06": 3_300e6, "2025-07": 2_800e6, "2025-08": 2_900e6, "2025-09": 3_000e6, "2025-10": 1_666.156e6, "2025-11": 2_100e6, "2025-12": 2_400e6, "2026-01": 3_200e6, "2026-02": 3_400e6, "2026-03": 3_600e6, "2026-04": 3_800e6, "2026-05": 4_100e6, "2026-06": 4_400e6, "2026-07": 4_500e6, "2026-08": 5_000e6, "2026-09": 9_978.701e6, "2026-10": 10_260.317e6}
        months_3661 = {ym: {"ym": ym, "revenue_twd": val, "filed": f"{int(ym[:4]) + (int(ym[5:7]) == 12):04d}-{1 if int(ym[5:7]) == 12 else int(ym[5:7]) + 1:02d}-10", "source_url": t04a.TWSE_MONTHLY_URL, "source_sha256": sha} for ym, val in vals.items()}
        res = t04a.aggregate_tw_monthly_to_trend_basis("3661.TW", months_3661, report_day=REPORT_DAY, source_id="TWSE", source_url=t04a.TWSE_MONTHLY_URL)
        basis = res["revenue_trend_basis"]
        self.assertEqual((res["status"], res["currency"], res["quarter_end"], basis["source_sha256"]), ("OK", "TWD", "2026-09-30", sha))
        self.assertIsNotNone(trend.validate_basis(basis, REPORT_DAY))
        self.assertEqual([q["end"] for q in basis["revenue_quarters"]], ["2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"])
        self.assertAlmostEqual(basis["revenue_quarters"][3]["revenue"], 19_478_701_000.0, places=0)
        self.assertAlmostEqual(basis["yoy"], 19_478.701 / 8_700.0 - 1, places=5); self.assertAlmostEqual(basis["yoy_prev"], 12_300.0 / 9_600.0 - 1, places=5)
        self.assertEqual((res["revenue_trend"]["tier"], res["revenue_trend"]["currency"]), ("A", "TWD"))
        results = {t: _parse_fpi(t) for t in t04a.T04A_FPI_ISSUERS}
        tw = {**t04a.parse_tw_monthly_feed(twse_raw, source_id="TWSE", source_url=t04a.TWSE_MONTHLY_URL, symbols=t04a.T04A_TW_ISSUERS), **t04a.parse_tw_monthly_feed(tpex_raw, source_id="TPEX", source_url=t04a.TPEX_MONTHLY_URL, symbols=t04a.T04A_TW_ISSUERS)}
        for sym in t04a.T04A_TW_ISSUERS: results[sym] = t04a.aggregate_tw_monthly_to_trend_basis(sym, tw[sym]["months"], report_day=REPORT_DAY, source_id=tw[sym]["source_id"], source_url=tw[sym]["source_url"])
        cov = t04a.summarize_t04a_coverage(results, [*t04a.T04A_FPI_ISSUERS, *t04a.T04A_TW_ISSUERS])
        self.assertEqual((cov["quarterly_ratio"], cov["any_revenue_ratio"], len(cov["missing_reasons"])), ("5/10", "10/10", 5))
        self.assertTrue(all(r == "MONTHLY_HISTORY_INSUFFICIENT" for r in cov["missing_reasons"].values()))

if __name__ == "__main__": unittest.main()
