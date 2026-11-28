"""T04b: Non-US 2 revenue series (Korea DART, Japan EDINET v2, EU/Nordic/CA official IR), rights pins & secret hygiene."""
from __future__ import annotations

import io
import json
import sys
import unittest
import urllib.error
import zipfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

import nonus_revenue_t04a as t04a  # noqa: E402
import nonus_revenue_t04b as t04b  # noqa: E402
import revenue_trend as trend  # noqa: E402
import sec_core_b32 as sec_b32  # noqa: E402

GOLDEN_PATH = ROOT / "tests" / "fixtures" / "t04b-nonus-revenue-golden.json"
GOLDEN = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
REPORT_DAY = date.fromisoformat(GOLDEN["report_day"])


def _build_eu_ca(symbol: str) -> dict:
    spec = GOLDEN["eu_ca_ir"][symbol]
    obs: list[dict] = []
    annual: list[dict] = []
    nine_month: list[dict] = []
    for doc in spec["documents"]:
        if symbol == "ENR.DE":
            obs.extend(t04b.parse_siemens_energy_release(doc["excerpt"], filed=doc["filed"], source_url=doc["url"], source_sha256=doc["sha256"]))
        elif symbol == "XFAB.PA":
            obs.extend(t04b.parse_xfab_release(doc["excerpt"], filed=doc["filed"], source_url=doc["url"], source_sha256=doc["sha256"]))
        elif symbol == "SOI.PA":
            obs.extend(t04b.parse_soitec_release(doc["excerpt"], filed=doc["filed"], source_url=doc["url"], source_sha256=doc["sha256"]))
        elif symbol == "LPK.DE":
            parsed = t04b.parse_lpkf_release(doc["excerpt"], filed=doc["filed"], source_url=doc["url"], source_sha256=doc["sha256"])
            obs.extend(parsed["quarters"])
            nine_month.extend(parsed["nine_month"])
            annual.extend(parsed["annual"])
        elif symbol == "SIVE.ST":
            obs.extend(t04b.parse_sivers_release(doc["excerpt"], filed=doc["filed"], source_url=doc["url"], source_sha256=doc["sha256"]))
        elif symbol == "HPS-A.TO":
            obs.extend(t04b.parse_hps_report(doc["excerpt"], filed=doc["filed"], source_url=doc["url"], source_sha256=doc["sha256"]))
    return t04b.build_basis_from_quarters(
        obs,
        report_day=REPORT_DAY,
        source_label=spec["source_label"],
        source_url=spec["documents"][-1]["url"],
        symbol=symbol,
        annual_rows=annual,
        nine_month_rows=nine_month,
    )


def _zip_utf16_csv(text: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("XBRL_TO_CSV/jpcrp030000-asr-001.csv", text.encode("utf-16"))
    return buf.getvalue()


class UniverseAllowlistRightsAndRateLimitTests(unittest.TestCase):
    def test_exact_16_remaining_nonsec_capturers_after_t03_and_t04a(self):
        remaining = t04b.remaining_nonsec_capturers()
        self.assertEqual(len(remaining), 16)
        self.assertEqual(tuple(remaining), t04b.T04B_REMAINING_ISSUERS)
        self.assertEqual(set(remaining) & set(t04a.T04A_TW_ISSUERS), set())

    def test_sec_b32_and_t04a_allowlists_stay_isolated_and_t04b_blocks_bad_urls(self):
        self.assertEqual(sec_b32.ALLOWED_HOSTS, frozenset(("data.sec.gov", "www.sec.gov", "www.nasdaqtrader.com")))
        self.assertNotIn("opendart.fss.or.kr", sec_b32.ALLOWED_HOSTS)
        self.assertNotIn("api.edinet-fsa.go.jp", sec_b32.ALLOWED_HOSTS)
        self.assertNotIn("opendart.fss.or.kr", t04a.ALLOWED_HOSTS)
        self.assertIn("opendart.fss.or.kr", t04b.ALLOWED_HOSTS)
        self.assertIn("api.edinet-fsa.go.jp", t04b.ALLOWED_HOSTS)
        for bad in (
            "http://opendart.fss.or.kr/api/fnlttSinglAcntAll.json",
            "https://query1.finance.yahoo.com/v8/finance/chart/ENR.DE",
            "https://news.skhynix.com/en/q2-2026-business-results/",
            "https://api.edinet-fsa.go.jp:8443/api/v2/documents.json",
            "https://user:pass@www.lpkf.com/en/investor-relations",
            "https://www.xfab.com/investors#frag",
        ):
            with self.assertRaises(t04b.NonUsT04bError):
                t04b.assert_allowed_url(bad)

    def test_rights_pins_d3_rows_enabled_approved_and_host_bound(self):
        pins = t04b.load_rights_pins()
        expected = {
            "fss_dart_public_filings",
            "fsa_edinet_public_filings",
            "ir_siemens_energy",
            "ir_xfab",
            "ir_soitec",
            "ir_lpkf",
            "ir_sivers_cision",
            "ir_hammond_power_solutions",
        }
        self.assertEqual(set(pins), expected)
        for sid, row in pins.items():
            self.assertEqual(row["terms_review_status"], "approved", sid)
            self.assertTrue(row["runtime_enabled"], sid)
            self.assertTrue(row["line_display_eligible"], sid)
            self.assertTrue(set(row["allowed_hosts"]).issubset(t04b.ALLOWED_HOSTS), sid)

    def test_rate_limiter_enforces_at_most_2_req_per_sec_and_bounded_retries(self):
        self.assertGreaterEqual(t04b.PER_HOST_MIN_INTERVAL_S, 0.5)
        self.assertLessEqual(t04b.MAX_RETRIES, 3)

        clock = [100.0]
        sleeps: list[float] = []

        def fake_mono() -> float:
            return clock[0]

        def fake_sleep(dt: float) -> None:
            sleeps.append(dt)
            clock[0] += dt

        t04b._LAST_FETCH_BY_HOST.pop("api.edinet-fsa.go.jp", None)
        t04b._throttle_host("api.edinet-fsa.go.jp", monotonic_fn=fake_mono, sleep_fn=fake_sleep)
        clock[0] += 0.1
        t04b._throttle_host("api.edinet-fsa.go.jp", monotonic_fn=fake_mono, sleep_fn=fake_sleep)
        self.assertEqual(len(sleeps), 1)
        self.assertAlmostEqual(sleeps[0], t04b.PER_HOST_MIN_INTERVAL_S - 0.1, places=6)

        # Bounded retries on 503: 1 initial + MAX_RETRIES = 3 total attempts
        calls = [0]

        class _Fail503Opener:
            def open(self, req, timeout=30):
                calls[0] += 1
                raise urllib.error.HTTPError(req.full_url, 503, "Service Unavailable", {}, None)

        retry_sleeps: list[float] = []
        with self.assertRaises(t04b.NonUsT04bError) as ctx:
            t04b.fetch_public_bytes(
                "https://www.lpkf.com/en/investor-relations/publications/financial-reports",
                opener_factory=_Fail503Opener,
                sleep_fn=retry_sleeps.append,
            )
        self.assertEqual(ctx.exception.reason, "NONUS_T04B_HTTP_503")
        self.assertEqual(calls[0], 1 + t04b.MAX_RETRIES)


class SecretHygieneAndKeyMissingTests(unittest.TestCase):
    def test_unset_keys_fail_closed_with_key_missing_without_network(self):
        empty_env: dict[str, str] = {}
        for sym in t04b.T04B_KR_ISSUERS:
            res = t04b.fetch_dart_live(sym, report_day=REPORT_DAY, env=empty_env)
            self.assertEqual((res["status"], res["reason"], res["missing_env"]), ("UNAVAILABLE", "KEY_MISSING", "DART_API_KEY"))
            self.assertIsNone(res["revenue_trend_basis"])
        for sym in t04b.T04B_JP_ISSUERS:
            res = t04b.fetch_edinet_live(sym, report_day=REPORT_DAY, env=empty_env)
            self.assertEqual((res["status"], res["reason"], res["missing_env"]), ("UNAVAILABLE", "KEY_MISSING", "EDINET_API_KEY"))
            self.assertIsNone(res["revenue_trend_basis"])

    def test_api_keys_redacted_from_urls_and_never_persisted_in_outputs(self):
        secret_dart = "TEST_DART_SECRET_99999"
        secret_edinet = "TEST_EDINET_SECRET_88888"
        red_dart = t04b.redact_url_secrets(
            f"https://opendart.fss.or.kr/api/fnlttSinglAcntAll.json?crtfc_key={secret_dart}&corp_code=00164779&bsns_year=2026"
        )
        red_edinet = t04b.redact_url_secrets(
            f"https://api.edinet-fsa.go.jp/api/v2/documents.json?date=2026-11-11&type=2&Subscription-Key={secret_edinet}"
        )
        self.assertNotIn(secret_dart, red_dart)
        self.assertNotIn(secret_edinet, red_edinet)
        self.assertIn("corp_code=00164779", red_dart)
        self.assertIn("date=2026-11-11", red_edinet)

        # Even when live fetch runs with a dummy key, the serialized output never contains the key.
        payload_by_code = {
            (f["bsns_year"], f["reprt_code"]): json.dumps(f["payload"], ensure_ascii=False).encode("utf-8")
            for f in GOLDEN["kr_dart"]["000660.KS"]["filings"]
        }

        def fake_fetch(url: str) -> tuple[bytes, str]:
            qs = dict(pair.split("=", 1) for pair in url.split("?", 1)[1].split("&"))
            body = payload_by_code.get(
                (int(qs["bsns_year"]), qs["reprt_code"]),
                json.dumps({"status": "013", "message": "조회된 데이타가 없습니다"}).encode("utf-8"),
            )
            return body, t04b._sha256(body)

        res = t04b.fetch_dart_live(
            "000660.KS",
            report_day=REPORT_DAY,
            years=(2025, 2026),
            env={"DART_API_KEY": secret_dart},
            fetch_fn=fake_fetch,
        )
        self.assertEqual(res["status"], "OK")
        self.assertNotIn(secret_dart, json.dumps(res))


class GoldenEuNordicCanadaIrTests(unittest.TestCase):
    def test_enr_de_siemens_energy_eur_quarterly_basis(self):
        res = _build_eu_ca("ENR.DE")
        self.assertEqual((res["status"], res["currency"], res["quarter_end"]), ("OK", "EUR", "2026-09-30"))
        basis = res["revenue_trend_basis"]
        self.assertEqual(set(basis.keys()), trend.BASIS_KEYS)
        self.assertIsNotNone(trend.validate_basis(basis, REPORT_DAY))
        self.assertEqual(
            basis["revenue_quarters"],
            [
                {"end": "2025-12-31", "revenue": 9_675_000_000.0},
                {"end": "2026-03-31", "revenue": 10_294_000_000.0},
                {"end": "2026-06-30", "revenue": 11_447_000_000.0},
                {"end": "2026-09-30", "revenue": 12_826_000_000.0},
            ],
        )
        self.assertAlmostEqual(basis["yoy"], 12826 / 10428 - 1, places=6)
        self.assertAlmostEqual(basis["yoy_prev"], 11447 / 9745 - 1, places=6)
        self.assertEqual((res["revenue_trend"]["tier"], res["revenue_trend"]["currency"]), ("A", "EUR"))

    def test_xfab_pa_uses_ifrs_total_revenue_usd_not_non_ifrs(self):
        res = _build_eu_ca("XFAB.PA")
        self.assertEqual((res["status"], res["currency"], res["quarter_end"]), ("OK", "USD", "2026-09-30"))
        basis = res["revenue_trend_basis"]
        self.assertIsNotNone(trend.validate_basis(basis, REPORT_DAY))
        self.assertEqual(
            basis["revenue_quarters"],
            [
                {"end": "2025-12-31", "revenue": 222_300_000.0},
                {"end": "2026-03-31", "revenue": 195_600_000.0},
                {"end": "2026-06-30", "revenue": 199_800_000.0},
                {"end": "2026-09-30", "revenue": 194_400_000.0},
            ],
        )
        self.assertAlmostEqual(basis["yoy"], 194.4 / 228.6 - 1, places=6)
        self.assertAlmostEqual(basis["yoy_prev"], 199.8 / 215.3 - 1, places=6)
        self.assertEqual((res["revenue_trend"]["tier"], res["revenue_trend"]["currency"]), ("A", "USD"))

    def test_soi_pa_soitec_mar_fy_eur_quarterly_basis(self):
        res = _build_eu_ca("SOI.PA")
        self.assertEqual((res["status"], res["currency"], res["quarter_end"]), ("OK", "EUR", "2026-09-30"))
        basis = res["revenue_trend_basis"]
        self.assertIsNotNone(trend.validate_basis(basis, REPORT_DAY))
        self.assertEqual(
            basis["revenue_quarters"],
            [
                {"end": "2025-12-31", "revenue": 160_000_000.0},
                {"end": "2026-03-31", "revenue": 202_000_000.0},
                {"end": "2026-06-28", "revenue": 113_000_000.0},
                {"end": "2026-09-30", "revenue": 204_000_000.0},
            ],
        )
        self.assertAlmostEqual(basis["yoy"], 204 / 139 - 1, places=6)
        self.assertAlmostEqual(basis["yoy_prev"], 113 / 92 - 1, places=6)
        self.assertEqual((res["revenue_trend"]["tier"], res["revenue_trend"]["currency"]), ("A", "EUR"))

    def test_lpk_de_derives_q4_2025_with_two_operand_provenance_eur(self):
        res = _build_eu_ca("LPK.DE")
        self.assertEqual((res["status"], res["currency"], res["quarter_end"]), ("OK", "EUR", "2026-09-30"))
        basis = res["revenue_trend_basis"]
        self.assertIsNotNone(trend.validate_basis(basis, REPORT_DAY))
        self.assertEqual(
            basis["revenue_quarters"],
            [
                {"end": "2025-12-31", "revenue": 31_400_000.0},
                {"end": "2026-03-31", "revenue": 17_100_000.0},
                {"end": "2026-06-30", "revenue": 19_300_000.0},
                {"end": "2026-09-30", "revenue": 23_900_000.0},
            ],
        )
        # Q4 2025 derived FY25 - 9M25 preserves both filed dates in operands[0]
        self.assertEqual(len(basis["operands"][0]), 2)
        self.assertEqual((basis["operands"][0][0]["filed"], basis["operands"][0][1]["filed"]), ("2026-03-25", "2026-10-29"))  # latest comparative 9M25 restatement wins
        self.assertAlmostEqual(basis["yoy"], 23.9 / 24.8 - 1, places=6)
        self.assertAlmostEqual(basis["yoy_prev"], 19.3 / 33.8 - 1, places=6)
        self.assertEqual((res["revenue_trend"]["tier"], res["revenue_trend"]["currency"]), ("A", "EUR"))

    def test_sive_st_pdf_and_cision_html_sek_quarterly_basis(self):
        res = _build_eu_ca("SIVE.ST")
        self.assertEqual((res["status"], res["currency"], res["quarter_end"]), ("OK", "SEK", "2026-06-30"))
        basis = res["revenue_trend_basis"]
        self.assertIsNotNone(trend.validate_basis(basis, REPORT_DAY))
        self.assertEqual(
            basis["revenue_quarters"],
            [
                {"end": "2025-09-30", "revenue": 72_500_000.0},
                {"end": "2025-12-31", "revenue": 80_700_000.0},
                {"end": "2026-03-31", "revenue": 61_900_000.0},
                {"end": "2026-06-30", "revenue": 53_800_000.0},
            ],
        )
        self.assertAlmostEqual(basis["yoy"], 53.8 / 61.4 - 1, places=6)
        self.assertAlmostEqual(basis["yoy_prev"], 61.9 / 78.9 - 1, places=6)
        # Also verify Cision HTML parsing directly
        cision = GOLDEN["eu_ca_ir"]["SIVE.ST"]["cision_html_q2_2026"]
        parsed_html = t04b.parse_sivers_release(cision["html"].encode("utf-8"), filed=cision["filed"], source_url=cision["url"])
        self.assertEqual([(r["end"], r["val"]) for r in parsed_html], [("2025-06-30", 61_400_000.0), ("2026-06-30", 53_800_000.0)])

    def test_hps_a_to_hammond_power_solutions_cad_quarterly_basis(self):
        res = _build_eu_ca("HPS-A.TO")
        self.assertEqual((res["status"], res["currency"], res["quarter_end"]), ("OK", "CAD", "2026-09-26"))
        basis = res["revenue_trend_basis"]
        self.assertIsNotNone(trend.validate_basis(basis, REPORT_DAY))
        self.assertEqual(
            basis["revenue_quarters"],
            [
                {"end": "2025-12-31", "revenue": 254_092_000.0},
                {"end": "2026-03-28", "revenue": 264_840_000.0},
                {"end": "2026-06-27", "revenue": 324_802_000.0},
                {"end": "2026-09-26", "revenue": 446_263_000.0},
            ],
        )
        self.assertAlmostEqual(basis["yoy"], 446_263 / 218_341 - 1, places=6)
        self.assertAlmostEqual(basis["yoy_prev"], 324_802 / 224_419 - 1, places=6)
        self.assertEqual((res["revenue_trend"]["tier"], res["revenue_trend"]["currency"]), ("A", "CAD"))

    def test_unrecognized_ir_document_fails_closed_with_ir_format_unsupported(self):
        with self.assertRaises(t04b.NonUsT04bError) as ctx:
            t04b.parse_xfab_release(b"<html><body>No financial table here</body></html>", filed="2026-10-29", source_url="https://www.xfab.com/investors/news")
        self.assertEqual(ctx.exception.reason, "IR_FORMAT_UNSUPPORTED")


class GoldenKoreaDartAndJapanEdinetTests(unittest.TestCase):
    def test_kr_dart_sk_hynix_and_samsung_cfs_and_q4_derivation(self):
        sk = t04b.derive_dart_quarterly_basis("000660.KS", GOLDEN["kr_dart"]["000660.KS"]["filings"], report_day=REPORT_DAY)
        self.assertEqual((sk["status"], sk["currency"], sk["quarter_end"]), ("OK", "KRW", "2026-06-30"))
        basis = sk["revenue_trend_basis"]
        self.assertIsNotNone(trend.validate_basis(basis, REPORT_DAY))
        # Confirms CFS (24.4489T) won over OFS (20T) and Q4 2025 = FY - 9M = 32.8267T
        self.assertEqual(
            basis["revenue_quarters"],
            [
                {"end": "2025-09-30", "revenue": 24_448_900_000_000.0},
                {"end": "2025-12-31", "revenue": 32_826_700_000_000.0},
                {"end": "2026-03-31", "revenue": 52_576_300_000_000.0},
                {"end": "2026-06-30", "revenue": 79_318_700_000_000.0},
            ],
        )
        self.assertEqual(len(basis["operands"][1]), 2)
        self.assertEqual((basis["operands"][1][0]["filed"], basis["operands"][1][1]["filed"]), ("2026-03-19", "2025-11-14"))
        self.assertAlmostEqual(basis["yoy"], 79318.7 / 22232.0 - 1, places=5)

        sec = t04b.derive_dart_quarterly_basis("005930.KS", GOLDEN["kr_dart"]["005930.KS"]["filings"], report_day=REPORT_DAY)
        self.assertEqual((sec["status"], sec["currency"], sec["quarter_end"]), ("OK", "KRW", "2026-06-30"))
        self.assertEqual(sec["revenue_trend_basis"]["revenue_quarters"][1]["revenue"], 93_837_371_000_000.0)
        self.assertEqual(sec["revenue_trend_basis"]["revenue_quarters"][3]["revenue"], 171_499_470_000_000.0)

    def test_q4_guard_rejects_nonpositive_and_outlier_q4_without_extrapolating(self):
        sha = "a" * 64
        direct = {
            "2025-09-30": {"start": "2025-07-01", "end": "2025-09-30", "filed": "2025-11-10", "val": 100.0, "unit": "KRW", "source_sha256": sha},
            "2026-03-31": {"start": "2026-01-01", "end": "2026-03-31", "filed": "2026-05-10", "val": 110.0, "unit": "KRW", "source_sha256": sha},
        }
        bad_annual = [{"start": "2025-01-01", "end": "2025-12-31", "filed": "2026-03-15", "val": 800.0, "unit": "KRW", "source_sha256": sha}]
        nine_m = [{"start": "2025-01-01", "end": "2025-09-30", "filed": "2025-11-10", "val": 300.0, "unit": "KRW", "source_sha256": sha}]
        derived, rej = t04b.derive_q4_from_annual_and_9m(direct, bad_annual, nine_m)
        self.assertEqual(derived, {})
        self.assertEqual(rej[0]["reason"], "Q4_GUARD_OUTLIER")

    def test_jp_edinet_full_quarter_derivation_and_post_2024_semiannual_fail_closed(self):
        # 1. Hitachi (6501.T) full 3M/6M/9M/12M cumulative derivation via UTF-16 ZIP CSV
        h_spec = GOLDEN["jp_edinet"]["6501.T"]
        metas = t04b.parse_edinet_document_list(json.dumps(h_spec["documents_list"]).encode("utf-8"), edinet_code="E01737")
        self.assertEqual(len(metas), 6)
        rows = []
        for meta in metas:
            zbytes = _zip_utf16_csv(h_spec["csv_by_doc_id"][meta["doc_id"]])
            rows.extend(
                t04b.parse_edinet_csv_zip(
                    zbytes,
                    doc_id=meta["doc_id"],
                    doc_type_code=meta["doc_type_code"],
                    filed=meta["filed"],
                    period_start=meta["period_start"],
                    period_end=meta["period_end"],
                )
            )
        res_h = t04b.derive_edinet_quarterly_basis("6501.T", rows, report_day=REPORT_DAY)
        self.assertEqual((res_h["status"], res_h["currency"], res_h["quarter_end"]), ("OK", "JPY", "2026-09-30"))
        basis = res_h["revenue_trend_basis"]
        self.assertIsNotNone(trend.validate_basis(basis, REPORT_DAY))
        self.assertEqual(
            basis["revenue_quarters"],
            [
                {"end": "2025-12-31", "revenue": 2_600_000_000_000.0},
                {"end": "2026-03-31", "revenue": 2_800_000_000_000.0},
                {"end": "2026-06-30", "revenue": 2_520_000_000_000.0},
                {"end": "2026-09-30", "revenue": 2_860_000_000_000.0},
            ],
        )
        self.assertAlmostEqual(basis["yoy"], 2860 / 2500 - 1, places=6)
        self.assertAlmostEqual(basis["yoy_prev"], 2520 / 2250 - 1, places=6)

        # 2. Ibiden (4062.T) post-2024 FIEA semi-annual + annual only -> NO_PUBLIC_QUARTERLY (never splits 6M!)
        i_spec = GOLDEN["jp_edinet"]["4062.T"]
        i_metas = t04b.parse_edinet_document_list(json.dumps(i_spec["documents_list"]).encode("utf-8"), edinet_code="E00931")
        i_rows = []
        for meta in i_metas:
            i_rows.extend(
                t04b.parse_edinet_csv_zip(
                    i_spec["csv_by_doc_id"][meta["doc_id"]].encode("utf-8"),
                    doc_id=meta["doc_id"],
                    doc_type_code=meta["doc_type_code"],
                    filed=meta["filed"],
                    period_start=meta["period_start"],
                    period_end=meta["period_end"],
                )
            )
        res_i = t04b.derive_edinet_quarterly_basis("4062.T", i_rows, report_day=REPORT_DAY)
        self.assertEqual((res_i["status"], res_i["reason"]), ("UNAVAILABLE", "NO_PUBLIC_QUARTERLY"))
        self.assertEqual(res_i["detail"], "EDINET_SEMIANNUAL_ONLY_POST_2024_FIEA")
        self.assertIsNone(res_i["revenue_trend_basis"])


class CoverageSummaryTests(unittest.TestCase):
    def test_live_mode_coverage_without_dart_or_edinet_keys_covers_all_16(self):
        results: dict[str, dict] = {}
        for sym in t04b.T04B_EU_CA_ISSUERS:
            results[sym] = _build_eu_ca(sym)
        for sym in t04b.T04B_KR_ISSUERS:
            results[sym] = t04b.fetch_dart_live(sym, report_day=REPORT_DAY, env={})
        for sym in t04b.T04B_JP_ISSUERS:
            results[sym] = t04b.fetch_edinet_live(sym, report_day=REPORT_DAY, env={})

        cov = t04b.summarize_t04b_coverage(results, t04b.T04B_REMAINING_ISSUERS)
        self.assertEqual(cov["target_count"], 16)
        self.assertEqual(cov["quarterly_ratio"], "6/16")
        self.assertEqual(cov["ok_symbols"], ["ENR.DE", "HPS-A.TO", "LPK.DE", "SIVE.ST", "SOI.PA", "XFAB.PA"])
        self.assertEqual(len(cov["missing_reasons"]), 10)
        self.assertEqual(cov["by_reason"], {"KEY_MISSING": 10})


if __name__ == "__main__":
    unittest.main()
