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


class JumpMaskTests(unittest.TestCase):
    def test_only_windows_containing_the_jump_are_masked(self):
        start = date(2025, 1, 1)
        bars = [(start + timedelta(days=i), 100.0, 100.0) for i in range(700)]
        bars += [(start + timedelta(days=700 + i), 180.0, 180.0) for i in range(100)]  # +80% on day 700, then flat
        jumps = t05.find_unexplained_jumps(bars, {})
        self.assertEqual([j["date"] for j in jumps], [(start + timedelta(days=700)).isoformat()])
        m = t05.mask_jump_windows(t05.compute_returns_and_drawdown(bars), jumps)
        self.assertEqual(m["price"], 180.0)
        self.assertIsNone(m["ret_6m"]) if m["ret_6m_start"] < jumps[0]["date"] else self.assertIsNotNone(m["ret_6m"])
        self.assertIsNone(m["cagr_2y"]) if m["ret_2y"] is None else None
        self.assertIn("單日 +80%，已查核", m["outlier_note"])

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
        class Resp:
            status_code, content = 200, b'{"data": 1}'
        with patch("curl_cffi.requests.get", return_value=Resp()) as get:
            self.assertEqual(builder.http_json("https://api.nasdaq.com/api/nordic/search?searchText=SIVE"), {"data": 1})
        self.assertEqual(get.call_args.kwargs["impersonate"], "chrome")
        with patch("curl_cffi.requests.get", return_value=type("R", (), {"status_code": 403, "content": b""})()):
            with self.assertRaises(OSError):
                builder.http_json("https://api.nasdaq.com/api/nordic/search?searchText=SIVE")
        with patch("curl_cffi.requests.get") as get, patch("urllib.request.urlopen", side_effect=OSError("urllib used")):
            with self.assertRaises(OSError):
                builder.http_json("https://example.com/x")
        get.assert_not_called()


class RecordedNasdaqFixtureTests(unittest.TestCase):
    """Fixtures recorded 2026-12-01 through curl_cffi (api.nasdaq.com): SIVE.ST Nordic search + chain, US FN NVT MTSI.
    urllib.request.urlopen is made to raise, so every read below provably goes through curl_cffi (_nasdaq_open)."""
    TODAY, STAMP = date(2026, 12, 1), "2026-12-01T14:00:00Z"
    F = ROOT / "tests" / "fixtures" / "v357"

    def get(self, url, **kwargs):
        self.assertEqual(kwargs.get("impersonate"), "chrome")
        name = ("nordic_search_SIVE" if "/nordic/search" in url else "nordic_chain_SIVE" if "/nordic/instruments/" in url
                else next("nasdaq_us_chain_" + s for s in ("FN", "NVT", "MTSI") if f"/quote/{s.lower()}/" in url))
        self.calls.append(url)
        return type("R", (), {"status_code": 200, "content": (self.F / (name + ".json")).read_bytes()})()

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

    def test_us_weekly_names_parse_from_nasdaq(self):
        for symbol, spot in (("FN", 325.79), ("NVT", 112.61), ("MTSI", 223.85)):
            with self.subTest(symbol=symbol):
                out = self.run_case(lambda: builder.nasdaq_us_options(symbol, spot, self.TODAY, self.STAMP))
                self.assertNotIn("READ_ERROR", {h["status"] for h in out.health})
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


if __name__ == "__main__":
    unittest.main()
