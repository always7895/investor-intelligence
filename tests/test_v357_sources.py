"""v3.5.7 free-source fixes: C1 jump mask, C2 curl_cffi opener, C3 yahoo_timeseries collector (recorded fixture, no network)."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build_market_quotes_options as builder  # noqa: E402
import build_t05_prices_fx as t05  # noqa: E402
import v345_collect as offslot  # noqa: E402
import yahoo_timeseries as yts  # noqa: E402

FIXTURE = (ROOT / "tests" / "fixtures" / "yahoo_timeseries_SIVE.ST.json").read_bytes()
NOW = datetime(2026, 12, 1, 12, 0, 0, tzinfo=timezone.utc)


class FakeResponse:
    """The slice of a curl_cffi streaming Response that scripts/nasdaq_open.py reads."""
    def __init__(self, status: int = 200, content: bytes = b"{}") -> None:
        self.status_code, self.content = status, content

    def iter_content(self, chunk_size: int = 65536):
        for i in range(0, len(self.content), chunk_size):
            yield self.content[i:i + chunk_size]

    def close(self) -> None:
        pass


class JumpMaskTests(unittest.TestCase):
    START = date(2025, 1, 1)

    def series(self, moves: dict[int, float], n: int = 800):
        """Flat 100 with a multiplicative step at each given day index (same step on adj and raw close)."""
        level, out = 100.0, []
        for i in range(n):
            level *= moves.get(i, 1.0)
            out.append((self.START + timedelta(days=i), level, level))
        return out

    def test_only_windows_containing_the_jump_are_masked(self):
        bars = self.series({700: 1.8})  # +80% on day 700, then flat
        quarantine, jumps, _ = t05.assess_outliers(bars, {})
        self.assertIsNone(quarantine)
        self.assertEqual([j["date"] for j in jumps], [(self.START + timedelta(days=700)).isoformat()])
        m = t05.mask_jump_windows(t05.compute_returns_and_drawdown(bars), jumps)
        self.assertEqual(m["price"], 180.0)
        self.assertLess(m["ret_6m_start"], jumps[0]["date"])
        self.assertIsNone(m["ret_6m"])
        self.assertIsNone(m["ret_2y"])
        self.assertIsNone(m["cagr_2y"])
        self.assertIn("單日 +80%，已查核", m["outlier_note"])

    def test_an_unexplained_jump_then_an_unadjusted_split_still_quarantines(self):
        bars = self.series({100: 1.8, 300: 0.25})  # reviewer case: +80% then a /4 the adjusted close missed
        splits = {self.START + timedelta(days=300): {"date": (self.START + timedelta(days=300)).isoformat(), "ratio": "4:1"}}
        quarantine, _, _ = t05.assess_outliers(bars, splits)
        self.assertEqual(quarantine["reason"], "SPLIT_UNADJUSTED_OUTLIER")
        self.assertEqual(quarantine["date"], (self.START + timedelta(days=300)).isoformat())

    def test_a_split_factor_jump_without_a_listed_split_quarantines(self):
        for step in (2.0, 0.25, 0.2, 0.1, 3.0):  # a 1/2 split is -50%, below the 60% guard: not seen here, as before
            with self.subTest(step=step):
                quarantine, _, _ = t05.assess_outliers(self.series({400: step}), {})
                self.assertEqual(quarantine["reason"], "SPLIT_UNADJUSTED_OUTLIER")
        self.assertIsNone(t05.assess_outliers(self.series({400: 1.738}), {})[0])  # SIVE.ST +73.8% is no split factor

    def test_a_clean_split_is_verified_and_two_jumps_are_both_masked(self):
        bars = self.series({100: 1.8, 400: 0.3})
        quarantine, jumps, _ = t05.assess_outliers(bars, {})
        self.assertIsNone(quarantine)
        self.assertEqual(len(jumps), 2)

    def test_a_jump_on_the_last_bar_keeps_the_previous_close(self):
        end = date(2026, 11, 26)
        bars = [(end - timedelta(days=799 - i), 100.0, 100.0) for i in range(799)] + [(end, 175.0, 175.0)]
        quarantine, jumps, _ = t05.assess_outliers(bars, {})
        self.assertIsNone(quarantine)
        self.assertEqual(jumps[-1]["date"], end.isoformat())

    def test_a_jump_before_the_window_start_keeps_the_return(self):
        out = t05.mask_jump_windows({"ret_6m": 0.1, "ret_6m_start": "2026-06-01", "ret_1y": 0.5, "ret_1y_start": "2025-12-01",
                                     "ret_2y": None, "drawdown_start": "2025-12-01", "max_drawdown_12m": -0.2},
                                    [{"date": "2025-03-16", "move_pct": 74.0}])
        self.assertEqual((out["ret_6m"], out["ret_1y"], out["max_drawdown_12m"]), (0.1, 0.5, -0.2))
        out = t05.mask_jump_windows({"ret_6m": 0.1, "ret_6m_start": "2026-06-01", "ret_1y": 0.5, "ret_1y_start": "2025-12-01",
                                     "ret_2y": None, "drawdown_start": "2025-12-01", "max_drawdown_12m": -0.2},
                                    [{"date": "2026-03-16", "move_pct": 74.0}])
        self.assertEqual((out["ret_6m"], out["ret_1y"], out["max_drawdown_12m"]), (0.1, None, None))
        self.assertEqual(out["outlier_note"], "含 2026-03-16 單日 +74%，已查核")


class NasdaqOpenerTests(unittest.TestCase):
    def test_api_nasdaq_goes_through_curl_cffi_and_others_through_urllib(self):
        with patch("curl_cffi.requests.get", return_value=FakeResponse(200, b'{"data": 1}')) as get:
            self.assertEqual(builder.http_json("https://api.nasdaq.com/api/nordic/search?searchText=SIVE"), {"data": 1})
        self.assertEqual(get.call_args.kwargs["impersonate"], "chrome")
        with patch("curl_cffi.requests.get", return_value=FakeResponse(403, b"")):
            with self.assertRaises(OSError):
                builder.http_json("https://api.nasdaq.com/api/nordic/search?searchText=SIVE")
        with patch("curl_cffi.requests.get") as get, patch("urllib.request.urlopen", side_effect=OSError("urllib used")):
            with self.assertRaises(OSError):
                builder.http_json("https://example.com/x")
        get.assert_not_called()


class NasdaqOpenTests(unittest.TestCase):
    def test_body_is_cut_at_the_size_cap_and_other_hosts_keep_urllib(self):
        import urllib.request
        import nasdaq_open
        req = urllib.request.Request("https://api.nasdaq.com/api/x")
        with patch("curl_cffi.requests.get", return_value=FakeResponse(200, b"x" * 300)):
            with self.assertRaises(ValueError):
                nasdaq_open.open_nasdaq(req, timeout=5, max_bytes=100)
            self.assertEqual(nasdaq_open.open_nasdaq(req, timeout=5).read(), b"x" * 300)
        self.assertIs(nasdaq_open.opener_for("https://api.nasdaq.com/api/x"), nasdaq_open.open_nasdaq)
        self.assertIs(nasdaq_open.opener_for("https://www.nasdaq.com/x"), urllib.request.urlopen)

    def test_every_other_api_nasdaq_caller_reaches_curl_cffi_not_urllib(self):
        import build_identity_shards
        import build_price_shards
        import bottleneck_top20_v3
        import v213_multi_source_fidelity
        url = "https://api.nasdaq.com/api/screener/stocks?tableonly=true&download=true"
        with patch("curl_cffi.requests.get", return_value=FakeResponse(200, b'{"data": {"rows": []}}')) as get,                 patch("urllib.request.urlopen", side_effect=AssertionError("urllib used")):
            self.assertEqual(build_identity_shards.http_get(url), b'{"data": {"rows": []}}')
            self.assertEqual(build_price_shards.http_get(url), b'{"data": {"rows": []}}')
            self.assertEqual(v213_multi_source_fidelity.request_text(url), '{"data": {"rows": []}}')
            bottleneck_top20_v3.nasdaq_consensus("NVDA", None)  # swallows its own errors; the request must still reach curl_cffi
        self.assertGreaterEqual(get.call_count, 4)


class RecordedNasdaqFixtureTests(unittest.TestCase):
    """Fixtures recorded 2026-12-01 through curl_cffi (api.nasdaq.com): SIVE.ST Nordic search + chain, US FN NVT MTSI.
    urllib.request.urlopen is made to raise, so every read below provably goes through curl_cffi (_nasdaq_open)."""
    TODAY, STAMP = date(2026, 12, 1), "2026-12-01T14:00:00Z"
    F = ROOT / "tests" / "fixtures" / "v357"
    US = {"FN": 325.79, "NVT": 112.61, "MTSI": 223.85, "ASX": 33.265, "GFS": 38.14, "LEU": 88.41, "MOD": 143.03, "PWR": 596.01, "SEI": 64.73}  # last trade of each recording

    def get(self, url, **kwargs):
        self.assertEqual(kwargs.get("impersonate"), "chrome")
        name = ("nordic_search_SIVE" if "/nordic/search" in url else "nordic_chain_SIVE" if "/nordic/instruments/" in url
                else next("nasdaq_us_chain_" + s for s in self.US if f"/quote/{s.lower()}/" in url))
        self.calls.append(url)
        return FakeResponse(200, (self.F / (name + ".json")).read_bytes())

    def run_case(self, fn):
        self.calls: list[str] = []
        with patch("curl_cffi.requests.get", side_effect=self.get), patch("urllib.request.urlopen", side_effect=AssertionError("urllib used")):
            out = fn()
        self.assertTrue(self.calls and all(u.startswith("https://api.nasdaq.com/") for u in self.calls))
        return out

    def test_sive_st_monthly_chain_parses(self):
        out = self.run_case(lambda: builder.nordic_options("SIVE.ST", "SIVE", 12.5, self.TODAY, self.STAMP, spot_currency="SEK"))
        self.assertEqual(len(self.calls), 2)  # search + chain
        monthly = [h for h in out.health if h["cycle"] == "monthly"][0]
        self.assertEqual((monthly["status"], monthly["expiry"]), ("READ", "2026-12-18"))
        self.assertNotIn("unavailable", out["monthly"])

    def test_all_nine_us_weekly_names_parse_and_state_the_no_weekly_fact(self):
        for symbol, spot in self.US.items():
            with self.subTest(symbol=symbol):
                out = self.run_case(lambda: builder.nasdaq_us_options(symbol, spot, self.TODAY, self.STAMP))
                self.assertEqual({h["cycle"]: h["status"] for h in out.health}, {"weekly": "NO_EXPIRY", "monthly": "READ"})
                self.assertEqual(out["weekly"], {"unavailable": "Nasdaq 無本週或下週到期的上市期權"})  # the recorded 2026-12-01 chain lists no weekly expiry
                self.assertNotIn("unavailable", out["monthly"])


class YahooTimeseriesTests(unittest.TestCase):
    def test_parse_fixture_keeps_yahoo_keys_and_drops_padding(self):
        got = yts.parse(FIXTURE)
        for key in ("quarterlyTotalRevenue", "quarterlyGrossProfit", "quarterlyNetIncome", "quarterlyOperatingIncome", "quarterlyFreeCashFlow",
                    "annualTotalDebt", "annualCashAndCashEquivalents", "annualStockholdersEquity", "annualEBITDA", "annualTotalRevenue",
                    "annualNetIncome", "annualFreeCashFlow", "annualOperatingIncome"):
            self.assertTrue(got[key], key)
            self.assertEqual(set(got[key][0]), {"asOfDate", "currencyCode", "reportedValue"})
        view = yts.revenue_view(got)
        self.assertEqual((view["currency"], view["quarters"][-1]["end"]), ("SEK", "2026-06-30"))
        self.assertAlmostEqual(view["yoy"], 53.8 / 61.3 - 1, places=5)  # exact year-ago quarter
        self.assertEqual((view["ttm"], view["ttm_basis"], view["ttm_end"]), (306557000.0, "ANNUAL", "2025-12-31"))  # 2025-09-30 missing: latest annual value
        only_annual = {"annualTotalRevenue": [{"asOfDate": "2025-03-31", "currencyCode": "EUR", "reportedValue": {"raw": 100.0}},
                                              {"asOfDate": "2026-03-31", "currencyCode": "EUR", "reportedValue": {"raw": 120.0}}]}
        self.assertEqual(yts.revenue_view(yts.parse(json.dumps({"timeseries": {"result": [{"annualTotalRevenue": only_annual["annualTotalRevenue"]}]}}).encode()))["annual"],
                         {"end": "2026-03-31", "revenue": 120.0, "prior": 100.0})  # Soitec-style: annual rows only
        self.assertAlmostEqual(view["gross_margin"], -19.7 / 53.8, places=5)
        with self.assertRaises(ValueError):
            yts.parse(b'{"timeseries":{"result":[]}}')

    def test_collector_writes_cache_ladder_reads_it_and_breaker_stops(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "config").mkdir()
            (root / "config" / "bottleneck-layers-v3.json").write_text(json.dumps(
                {"layers": [{"id": "L", "capturers": [{"symbol": s} for s in ("SIVE.ST", "NVDA", "AAA.T", "BBB.T", "CCC.T", "DDD.T")]}]}), encoding="utf-8")
            seen: list[str] = []

            def fetch(url: str) -> bytes:
                seen.append(url)
                if "SIVE.ST" in url:
                    return FIXTURE
                raise OSError("down")
            with patch.object(offslot, "rights_gate", return_value=["x"]):
                res = offslot.collect_nonsec_fundamentals(root, NOW, fetch=fetch, sleep_fn=lambda s: None)
            self.assertEqual(res["status"], "PARTIAL")
            self.assertEqual(len([u for u in seen if "timeseries" in u]), 4)  # SIVE + 3 failures, then the breaker: DDD.T never fetched
            self.assertNotIn("NVDA", "".join(seen))
            payload = offslot.load_fresh_cache(root, "nonsec_fundamentals", NOW)["payload"]
            self.assertEqual(list(payload["symbols"]), ["SIVE.ST"])
            self.assertEqual(payload["symbols"]["SIVE.ST"]["quarterlyNetIncome"][-1]["reportedValue"]["raw"], -115000000.0)
            self.assertEqual(payload["reasons"]["DDD.T"], "FEED_BREAKER_OR_DEADLINE")
            self.assertEqual(offslot.collect_nonsec_fundamentals(root, NOW, fetch=fetch)["status"], "SKIPPED_FRESH")


class LadderReadsNonSecCacheTests(unittest.TestCase):
    def test_quarters_and_annual_pair_both_reach_the_input(self):
        import shutil
        import ladder_inputs as li
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "config").mkdir()
            shutil.copy(ROOT / "config" / "bottleneck-layers-v3.json", root / "config")
            row = yts.parse(FIXTURE)
            row["annualTotalRevenue"].insert(0, {"asOfDate": "2024-12-31", "currencyCode": "SEK", "reportedValue": {"raw": 250000000.0}})
            offslot.write_stamped_cache(root, "nonsec_fundamentals", {"symbols": {"SIVE.ST": row}}, now=NOW, max_age_hours=96.0)
            inp = li.build_inputs({"universe": [{"ticker": "SIVE.ST"}], "ranks": []}, root, NOW)["SIVE.ST"]
        self.assertEqual(inp["rev_ccy"], "SEK")
        self.assertEqual(inp["quarters"][-1], {"end": "2026-06-30", "revenue": 53800000.0})
        self.assertEqual(inp["annual"], {"end": "2025-12-31", "revenue": 306557000.0, "prior": 250000000.0})  # beside the quarters, for annual YoY
        self.assertEqual((inp["ttm_basis"], inp["ttm_end"]), ("ANNUAL", "2025-12-31"))
        self.assertNotIn("why_no_data", inp)


if __name__ == "__main__":
    unittest.main()
