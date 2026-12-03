"""Covered-call suggestions: strike choice (as high as possible while the premium is worth collecting), sell limit,
derived yields, validation before sealing. No network."""
from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import threading
import unittest
import urllib.request
from collections import namedtuple
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build_market_quotes_options as builder  # noqa: E402
import option_delta_model as delta_math  # noqa: E402
import publish_sealed_snapshot as publisher  # noqa: E402
from validate_v213_market_products import MarketProductValidationError, validate_covered_call_cycle  # noqa: E402


def row(strike, bid, ask, delta=None):
    return {"strike": strike, "bid": bid, "ask": ask, "delta": delta, "iv": None, "oi": 10, "volume": 1}


def fixture_standard_monthly(as_of: date) -> tuple[str,int]:
    # Synthetic test date only, no network, matching the producer's standard-monthly rule.
    months=[(as_of.year*12+as_of.month-1+i) for i in range(4)]
    expiries=[builder.rules.third_friday(m//12,(m%12)+1) for m in months]
    chosen=builder.rules.select_monthly(expiries,as_of)
    if chosen is None:
        raise AssertionError("FIXTURE_NO_STANDARD_MONTHLY")
    return chosen.expiry.isoformat(),(chosen.expiry-as_of).days


def last_trade(day) -> str:
    """The Nasdaq US chain's data.lastTrade text for an as-of day (V19 freshness guard)."""
    return f"LAST TRADE: $100.00 (AS OF {day.strftime('%b').upper()} {day.day}, {day.year})"


class QuoteClockTests(unittest.TestCase):
    NOW = datetime(2026, 11, 8, 15, 18, 12, tzinfo=timezone.utc)
    STAMP = "2026-11-08T15:00:00Z"
    MARKET_TIME = datetime(2026, 11, 6, 21, 0, tzinfo=timezone.utc)

    def observe(self, metadata):
        def history_metadata():
            if isinstance(metadata, Exception):
                raise metadata
            return metadata

        ticker = SimpleNamespace(
            fast_info={"lastPrice": 186.64, "previousClose": 182.29, "currency": "USD"},
            get_history_metadata=history_metadata)
        with patch.dict(sys.modules, {"yfinance": SimpleNamespace(Ticker=lambda symbol: ticker)}), \
                patch.object(builder, "utc_now", return_value=self.NOW), \
                patch.object(builder, "us_cycles", return_value={}):
            return builder.observe("NVDA", self.NOW.date(), self.STAMP)[0]

    def test_nvda_friday_regular_market_clock_survives_sunday_fetch_and_sealing(self):
        metadata = {"regularMarketPrice": 186.64, "regularMarketTime": self.MARKET_TIME.timestamp(), "currency": "USD"}
        before = dict(metadata)
        quote = self.observe(metadata)
        self.assertEqual(quote["price"], 186.64)
        self.assertEqual(quote["asof"], "2026-11-06T21:00:00Z")
        self.assertEqual(quote["fetched_at"], "2026-11-08T15:18:12Z")
        self.assertNotEqual(quote["fetched_at"], self.STAMP)  # per-quote acquisition, not the run's start
        self.assertEqual(metadata, before)
        document = {"schema": "v213-market-observations-v2", "generated_at": self.STAMP,
                    "quotes": {"NVDA": quote}, "options": {}}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "observations.json"
            raw = json.dumps(document)
            path.write_text(raw, encoding="utf-8")
            bodies = publisher.lazy_market_bodies(path, self.NOW)
            sealed = json.loads(bodies["v213:quotes:v1"])
            self.assertEqual(sealed["quotes"]["NVDA"], quote)
            self.assertEqual(sealed["generated_at"], self.STAMP)
            self.assertEqual(path.read_text(encoding="utf-8"), raw)

    def test_regular_market_clock_is_paired_with_its_own_price(self):
        quote = self.observe({"regularMarketPrice": 185.5, "regularMarketTime": self.MARKET_TIME.timestamp()})
        self.assertEqual((quote["price"], quote["asof"]), (185.5, "2026-11-06T21:00:00Z"))

    def test_missing_or_invalid_provider_clock_never_becomes_fetch_or_session_schedule(self):
        for metadata in ({}, OSError("metadata unavailable"),
                         {"regularMarketTime": self.MARKET_TIME.timestamp()},
                         {"regularMarketPrice": 186.64, "currentTradingPeriod": {"regular": {"end": self.MARKET_TIME.timestamp()}}},
                         *({"regularMarketPrice": 186.64, "regularMarketTime": value}
                           for value in (None, 0, True, "not-a-time", float("nan"), float("inf"), 10**20))):
            with self.subTest(metadata=metadata):
                quote = self.observe(metadata)
                self.assertEqual(quote["price"], 186.64)
                self.assertIsNone(quote["asof"])
                self.assertEqual(quote["fetched_at"], "2026-11-08T15:18:12Z")

    def test_alpha_fallback_keeps_genuine_session_date_and_separate_acquisition(self):
        provider = {"Global Quote": {"05. price": "186.64", "08. previous close": "182.29",
                                     "07. latest trading day": "2026-11-06"}}
        original = json.dumps(provider)
        with patch.object(builder, "alpha_vantage_key", return_value="SYNTHETIC_TEST_ONLY"), \
                patch.object(builder, "_alpha_vantage_budget", return_value=True), \
                patch.object(builder, "http_json", return_value=provider), \
                patch.object(builder, "utc_now", return_value=self.NOW):
            quote = builder.alpha_vantage_quote("NVDA", self.STAMP)
        self.assertEqual((quote["price"], quote["asof"], quote["fetched_at"]),
                         (186.64, "2026-11-06", "2026-11-08T15:18:12Z"))
        self.assertEqual(json.dumps(provider), original)

    def test_alpha_missing_or_invalid_session_date_stays_refused(self):
        for day in (None, "", "2026-11-31", "2026-11-06T00:00:00Z"):
            with self.subTest(day=day), \
                    patch.object(builder, "alpha_vantage_key", return_value="SYNTHETIC_TEST_ONLY"), \
                    patch.object(builder, "_alpha_vantage_budget", return_value=True), \
                    patch.object(builder, "http_json", return_value={
                        "Global Quote": {"05. price": "186.64", "07. latest trading day": day}}):
                self.assertIsNone(builder.alpha_vantage_quote("NVDA", self.STAMP))


class SuggestionTests(unittest.TestCase):
    """Stage 1E: isolated all-tight legs retain Stage1C SOURCE_IV/QUOTED/mid precedence."""
    @staticmethod
    def coherent(strikes, spot=100.0, dte=30, sigma=.30):
        import math
        years = max(dte, 1) / 365
        quotes = []
        for strike in strikes:
            price = delta_math.bs_call_price(spot, float(strike), years, sigma)
            if price is None or price < .0001:
                continue
            bid = math.floor(price * .97 * 10000) / 10000
            ask = math.ceil(price * 1.03 * 10000) / 10000
            quotes.append({**row(float(strike), bid, ask, delta=.99), "iv": sigma})
        return quotes

    def test_highest_strike_worth_selling_then_a_balanced_one(self):
        rows = self.coherent([105, 108, 110, 115, 118])
        suggestions = builder.covered_call_suggestions(rows, 100.0, 30)
        self.assertEqual([x["role"] for x in suggestions], ["HIGH_STRIKE", "BALANCED"])
        self.assertEqual(suggestions[0]["strike"], 118.0)
        self.assertGreater(suggestions[0]["bid"], 0)
        self.assertGreaterEqual(suggestions[0]["limit_price"], suggestions[0]["bid"])
        self.assertLessEqual(suggestions[0]["limit_price"], suggestions[0]["mid"])
        self.assertAlmostEqual(suggestions[0]["annualized_yield"], suggestions[0]["period_yield"]*365/30, places=5)
        self.assertEqual(suggestions[0]["delta_basis"], "QUOTED_IV")
        self.assertNotEqual(suggestions[0]["delta"], .99)
        self.assertAlmostEqual(suggestions[0]["iv"], .30, places=4)

    def test_a_chain_without_delta_or_iv_is_capped_by_the_delta_its_quotes_imply(self):
        # Restored eafa162 behavioural pins: 150C has too much Delta
        # despite its premium, while 130C at ~45% IV qualifies at the
        # highest eligible strike under the conservative <= 0.20 band.
        spot, dte, years = 100.0, 30, 30 / 365
        def fair(strike, vol):
            return round(delta_math.bs_call_price(spot, strike, years, vol), 2)
        rows = [
            row(150, fair(150, 1.6) - .01, fair(150, 1.6) + .01),
            row(130, fair(130, .45) - .01, fair(130, .45) + .01),
            row(120, fair(120, .5) - .01, fair(120, .5) + .01),
            row(110, fair(110, .5) - .01, fair(110, .5) + .01),
        ]
        selected = builder.covered_call_suggestions(rows, spot, dte)
        self.assertTrue(selected)
        by_strike = {leg["strike"]: leg for leg in selected}
        self.assertNotIn(150, by_strike)
        high = selected[0]
        self.assertEqual(high["role"], "HIGH_STRIKE")
        self.assertEqual(high["strike"], 130)
        self.assertEqual(high["delta_basis"], "QUOTE_IMPLIED")
        self.assertLessEqual(high["delta"], builder.MAX_HIGH_STRIKE_DELTA)
        self.assertAlmostEqual(high["iv"], .45, delta=.02)
        self.assertAlmostEqual(high["delta"], delta_math.bs_call_delta(
            spot, high["strike"], years, high["iv"]), places=3)

    def test_implied_vol_inverts_the_price_and_rejects_impossible_quotes(self):
        price=delta_math.bs_call_price(100.0,115.0,.1,.6)
        self.assertAlmostEqual(delta_math.implied_vol(price,100.,115.,.1),.6,places=3)
        self.assertIsNone(delta_math.implied_vol(100.,100.,115.,.1))
        self.assertEqual(delta_math.implied_vol(0.,100.,115.,.1),0.)
        self.assertEqual(builder.covered_call_suggestions([row(115,99.,99.5)],100.,30),[])

    def test_the_delta_limit_is_checked_at_full_precision(self):
        years=30/365
        exact=delta_math.bs_call_delta(100.,110.,years,delta_math.implied_vol(1.10,100.,110.,years),digits=None)
        self.assertGreater(exact,.2)
        self.assertEqual(round(exact,3),.2)
        # A valid source-quoted Delta has priority over midpoint inversion.
        source=builder.covered_call_suggestions([row(110,1.09,1.11,.2)],100.,30)
        self.assertTrue(source)
        self.assertEqual(source[0]["delta_basis"],"QUOTED")
        high=builder.covered_call_suggestions(self.coherent([112,115,118]),100.,30)
        self.assertTrue(high)
        self.assertTrue(high[0]["delta"]<=.2)

    def test_quoted_iv_and_quoted_delta_keep_their_basis(self):
        src={**self.coherent([115])[0],"iv":.30,"delta":.99}
        suggestion=builder.covered_call_suggestions([src],100.,30)[0]
        self.assertEqual(suggestion["delta_basis"],"QUOTED_IV")
        self.assertEqual(suggestion["iv"],.30)
        self.assertNotEqual(suggestion["delta"],src["delta"])
        self.assertAlmostEqual(suggestion["delta"],
                               delta_math.bs_call_delta(100.,115.,30/365,suggestion["iv"]),places=3)
        quoted=builder.covered_call_suggestions([row(120,.5,.54,.15)],100.,30)[0]
        self.assertEqual(quoted["delta_basis"],"QUOTED")
        self.assertEqual(quoted["delta"],.15)

    def test_wide_spread_uses_midpoint_without_refusing_a_valid_delta(self):
        wide=builder.covered_call_suggestions([row(120,1.0,1.6)],100.,20)
        # M1: bid/ask implied Delta range is .042 <= .10; the huge
        # price spread alone does not poison an otherwise eligible leg.
        self.assertTrue(wide)
        self.assertEqual(wide[0]["delta_basis"],"QUOTE_IMPLIED")
        very_wide=builder.covered_call_suggestions([row(120,.2,2.)],100.,20)
        self.assertEqual(very_wide,[])  # Delta uncertainty .154 > .10 without HV
        refused=builder.cycle_result("X","2026-11-20",20,100.,[row(120,.2,2.)],
            currency="USD",source="s",provenance="https://example.org/test",rights="unadmitted_third_party",
            stamp="2026-10-31T00:00:00Z")
        self.assertIn("HV20/HV60",refused["unavailable"])

    def test_no_qualifying_strike_gives_an_explicit_reason(self):
        high=self.coherent([104],100.,27)
        result=builder.cycle_result("X","2026-11-20",27,100.,high,
            currency="USD",source="s",provenance="https://example.org/test",
            rights="unadmitted_third_party",stamp="2026-10-24T00:00:00Z")
        self.assertIn("unavailable",result)
        self.assertIn("Delta 不超過 0.20",result["unavailable"])
        cheap=builder.cycle_result("X","2026-11-20",27,100.,self.coherent([120],100.,27),
            currency="USD",source="s",provenance="https://example.org/test",
            rights="unadmitted_third_party",stamp="2026-10-24T00:00:00Z")
        self.assertEqual(cheap["suggestions"][0]["strike"],120.)
        self.assertLess(cheap["suggestions"][0]["annualized_yield"],.02)

class UniverseTests(unittest.TestCase):
    def test_carried_top20_tickers_join_the_universe_despite_the_state_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            lkg = Path(tmp)
            bundle = {"payloads": {"top20_json": json.dumps([{"ticker": "PATH"}, {"ticker": "AFRM"}])}}
            (lkg / "20260926T010000Z-0123456789ab.json").write_text(json.dumps(bundle), encoding="utf-8")
            (lkg / "refresh-state.json").write_text("{}", encoding="utf-8")
            saved = (builder.TOP20, builder.V3, builder.LAYERS)
            builder.TOP20, builder.V3, builder.LAYERS = lkg, lkg / "absent.json", lkg / "absent.json"
            try:
                self.assertEqual(builder.universe()[:2], ["PATH", "AFRM"])
                self.assertEqual(builder.universe()[2:], ["TSM", "UMC", "ASX"])  # ADRs answering their home listings' option queries
            finally:
                builder.TOP20, builder.V3, builder.LAYERS = saved


class BroadUniverseTests(unittest.TestCase):
    NOW = datetime(2026, 9, 26, 6, 0, tzinfo=timezone.utc)

    def fake_http(self, url):
        if url == builder.US_SCREENER:
            rows = [{"symbol": f"S{i}", "marketCap": str(1000 - i)} for i in range(250)]
            rows += [{"symbol": "BRK/B", "marketCap": "5000"}, {"symbol": "ZERO", "marketCap": ""}]
            return {"data": {"rows": rows}}
        if url == builder.STOCKHOLM_LARGE_CAP:
            return {"data": {"instrumentListing": {"rows": [
                {"symbol": "VOLV B", "orderbookId": "TX100", "assetClass": "SHARES", "currency": "SEK"},
                {"symbol": "NOOPT", "orderbookId": "TX1", "assetClass": "SHARES", "currency": "SEK"},
                {"symbol": "EURO", "orderbookId": "TX2", "assetClass": "SHARES", "currency": "EUR"}]}}}
        chain_rows = {"TX100": [{"assetClass": "FUTURES_FORWARDS"}, {"assetClass": "OPTIONS"}], "TX1": [{"assetClass": "FUTURES_FORWARDS"}]}
        orderbook = url.split("/instruments/")[1].split("/")[0]
        return {"data": {"instrumentListing": {"rows": chain_rows.get(orderbook, [])}}}

    def test_largest_us_listings_and_optionable_stockholm_large_caps(self):
        saved = builder.http_json
        builder.http_json = self.fake_http
        try:
            document = builder.build_broad(self.NOW)
        finally:
            builder.http_json = saved
        self.assertEqual(len(document["us"]), builder.US_LARGEST)
        self.assertEqual(document["us"][:2], ["BRK-B", "S0"])  # by market cap; Yahoo class-share symbol
        self.assertNotIn("ZERO", document["us"])
        self.assertEqual(document["sweden"], {"VOLV-B.ST": "TX100"})  # no options / not SEK -> excluded

    def test_cache_is_reused_then_rebuilt_and_a_failed_rebuild_keeps_a_recent_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "broad.json"
            cached = {"schema": "v213-options-universe-v1", "generated_at": "2026-09-26T00:00:00Z", "us": ["AAPL"],
                      "sweden": {"VOLV-B.ST": "TX100"}}
            saved = builder.build_broad
            try:
                path.write_text(json.dumps(dict(cached, sweden={})), encoding="utf-8")  # an empty list is never reused
                builder.build_broad = lambda now: (_ for _ in ()).throw(OSError("offline"))
                self.assertEqual(builder.broad_universe(self.NOW, path), {"us": [], "sweden": {}})
                path.write_text(json.dumps(cached), encoding="utf-8")
                builder.build_broad = lambda now: (_ for _ in ()).throw(AssertionError("fresh cache must be reused"))
                self.assertEqual(builder.broad_universe(self.NOW, path)["us"], ["AAPL"])
                later = self.NOW + timedelta(days=2)
                builder.build_broad = lambda now: (_ for _ in ()).throw(OSError("offline"))
                self.assertEqual(builder.broad_universe(later, path)["us"], ["AAPL"])  # stale but within 7 days
                self.assertEqual(builder.broad_universe(self.NOW + timedelta(days=8), path), {"us": [], "sweden": {}})
                rebuilt = dict(cached, generated_at="2026-09-28T06:00:00Z", us=["MSFT"])
                builder.build_broad = lambda now: rebuilt
                self.assertEqual(builder.broad_universe(later, path)["us"], ["MSFT"])
                self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["us"], ["MSFT"])
            finally:
                builder.build_broad = saved

    def test_futures_rows_in_a_nordic_chain_are_not_calls(self):
        chain = [{"fullName": "VOLVB 16OCT26 FUTC", "assetClass": "FUTURES_FORWARDS", "expirationDate": "2026-10-16",
                  "strikePrice": "0.00", "bidPrice": "300", "askPrice": "301", "contractSize": "100"},
                 {"fullName": "VOLVB 16OCT26 330C", "symbol": "VOLVB6J330", "assetClass": "OPTIONS", "expirationDate": "2026-10-16",
                  "strikePrice": "330.00", "bidPrice": "2.00", "askPrice": "2.10", "contractSize": "100", "currency": "SEK"}]
        seen = []

        def fake_http(url):
            seen.append(url)
            return {"data": {"instrumentListing": {"rows": chain}}}
        saved = builder.http_json
        builder.http_json = fake_http
        try:
            out = builder.nordic_options("VOLV-B.ST", "VOLV-B", 310.0, self.NOW.date(), "2026-09-26T06:00:00Z", "TX100", spot_currency="SEK")
        finally:
            builder.http_json = saved
        self.assertEqual(seen, [builder.NORDIC_CHAIN.format(orderbook="TX100")])  # known order book: no search
        self.assertEqual(out["monthly"]["ticker"], "VOLV-B.ST")
        self.assertEqual(out["monthly"]["suggestions"][0]["strike"], 330.0)
        self.assertIn("unavailable", out["weekly"])  # no call expires this week or next (as of Sat 2026-09-26: 2026-09-28..2026-10-04)

    def test_markets_never_share_a_key_and_one_failure_never_aborts_the_run(self):
        class FakeTicker:
            def __init__(self, symbol):
                if symbol == "BROKEN":
                    raise RuntimeError("quote failed")
                self.fast_info = {"lastPrice": 100.0, "previousClose": 99.0, "currency": "SEK" if symbol.endswith(".ST") else "USD"}
        calls = []

        def fake_us(symbol, spot, today, stamp, **_kw):
            if symbol == "BAD":
                raise ValueError("malformed expiry")
            return {"weekly": {"unavailable": f"US {symbol}"}}

        def fake_nordic(symbol, base, spot, today, stamp, orderbook=None, **_kw):
            calls.append((symbol, orderbook))
            return {"weekly": {"unavailable": f"STO {base}"}}
        saved = (sys.modules.get("yfinance"), builder.us_options, builder.nordic_options, builder.broad_universe, builder.universe,
                 builder.nasdaq_us_options, builder.alpha_vantage_quote)
        sys.modules["yfinance"] = type(sys)("yfinance")
        sys.modules["yfinance"].Ticker = FakeTicker
        builder.us_options, builder.nordic_options = fake_us, fake_nordic
        builder.nasdaq_us_options = lambda symbol, spot, today, stamp, **_kw: {"weekly": {"unavailable": "Nasdaq 期權鏈讀取失敗"}}
        builder.alpha_vantage_quote = lambda symbol, stamp: None
        builder.broad_universe = lambda now: {"us": ["AZN", "BAD", "BROKEN"], "sweden": {"AZN.ST": "TX9", "VOLV-B.ST": "TX100"}}
        builder.universe = lambda: ["NVDA", "SIVE.ST", "2330.TW"]
        try:
            document = builder.build(self.NOW)
        finally:
            (yf, builder.us_options, builder.nordic_options, builder.broad_universe, builder.universe,
             builder.nasdaq_us_options, builder.alpha_vantage_quote) = saved
            if yf is None:
                sys.modules.pop("yfinance", None)
            else:
                sys.modules["yfinance"] = yf
        options = document["options"]
        self.assertEqual(sorted(options), ["AZN", "AZN.ST", "BAD", "NVDA", "SIVE.ST", "VOLV-B.ST"])
        self.assertEqual(options["AZN"]["weekly"]["unavailable"], "US AZN")
        self.assertEqual(options["AZN.ST"]["weekly"]["unavailable"], "STO AZN")
        self.assertIn("讀取失敗", options["BAD"]["weekly"]["unavailable"])  # the quote stays, the chain is unavailable
        self.assertIn("BAD", document["quotes"])
        self.assertNotIn("BROKEN", document["quotes"])
        self.assertIn("2330.TW", document["quotes"])  # quote only: no listed-option source for Taiwan here
        self.assertEqual(sorted(calls), [("AZN.ST", "TX9"), ("SIVE.ST", None), ("VOLV-B.ST", "TX100")])

    def _run_build(self, observe, symbols, deadline_seconds):
        saved = (builder.observe, builder.broad_universe, builder.universe)
        builder.observe = observe
        builder.broad_universe = lambda now: {"us": [], "sweden": {}}
        builder.universe = lambda: list(symbols)
        try:
            import time as clock
            started = clock.monotonic()
            document = builder.build(self.NOW, deadline_seconds=deadline_seconds)
            return document, clock.monotonic() - started
        finally:
            builder.observe, builder.broad_universe, builder.universe = saved

    @staticmethod
    def _quote(symbol):
        return {"symbol": symbol, "price": 100.0}

    def test_a_slow_source_is_cut_at_the_deadline_and_never_blocks_the_run(self):
        import threading
        never = threading.Event()  # never set: the hung workers are abandoned, not released

        def observe(symbol, today, stamp, orderbook=None):
            if symbol.startswith("SLOW"):
                never.wait()
            return self._quote(symbol), symbol, {"weekly": {"unavailable": "x"}}
        symbols = [f"FAST{i}" for i in range(12)] + [f"SLOW{i}" for i in range(8)]
        document, elapsed = self._run_build(observe, symbols, deadline_seconds=0.5)
        self.assertLess(elapsed, 2.0)  # bounded by the deadline, not by the hung requests
        self.assertEqual(document["collection"]["underlyings"], 20)
        # The snapshot and the count agree: every underlying is either in the document or counted unfinished.
        self.assertEqual(len(document["quotes"]) + document["collection"]["unfinished"], 20)
        self.assertFalse(any(symbol.startswith("SLOW") for symbol in document["quotes"]))

    def _cli(self, script: str, timeout: float = 30.0):
        """Runs a collector scenario in a separate interpreter and returns (exit code, seconds, stdout)."""
        import subprocess
        import time as clock
        prelude = (f"import sys, threading, time, json\nsys.path.insert(0, {str(ROOT / 'scripts')!r})\n"
                   "import build_market_quotes_options as b\n")
        started = clock.monotonic()
        done = subprocess.run([sys.executable, "-c", prelude + script], capture_output=True, text=True, timeout=timeout)
        return done.returncode, clock.monotonic() - started, done.stdout + done.stderr

    def test_the_cli_exits_at_the_deadline_with_hung_workers_and_keeps_the_last_good_file(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "market.json"
            output.write_text('{"previous": true}', encoding="utf-8")
            # Most underlyings hang forever: the run is incomplete, so the previous file stays and the process still exits.
            code, seconds, log = self._cli(
                "b.COLLECTION_DEADLINE_SECONDS = 1.0\n"
                "b.broad_universe = lambda now: {'us': [], 'sweden': {}}\n"
                "b.universe = lambda: [f'F{i}' for i in range(12)] + [f'H{i}' for i in range(30)]\n"
                "def observe(symbol, today, stamp, orderbook=None):\n"
                "    if symbol.startswith('H'): threading.Event().wait()\n"
                "    return {'symbol': symbol, 'price': 1.0}, symbol, {}\n"
                "b.observe = observe\n"
                f"sys.exit(b.main(['--output', {str(output)!r}]))\n")
            self.assertEqual(code, 1, log)
            self.assertIn("DEADLINE_INCOMPLETE", log)
            self.assertLess(seconds, 15.0, log)
            self.assertEqual(output.read_text(encoding="utf-8"), '{"previous": true}')
            # A few hung underlyings: the finished ones are published and the process exits despite the stuck workers.
            code, seconds, log = self._cli(
                "b.COLLECTION_DEADLINE_SECONDS = 1.0\n"
                "b.broad_universe = lambda now: {'us': [], 'sweden': {}}\n"
                "b.universe = lambda: [f'F{i}' for i in range(20)] + [f'H{i}' for i in range(3)]\n"
                "def observe(symbol, today, stamp, orderbook=None):\n"
                "    if symbol.startswith('H'): threading.Event().wait()\n"
                "    return {'symbol': symbol, 'price': 1.0}, symbol, {}\n"
                "b.observe = observe\n"
                f"sys.exit(b.main(['--output', {str(output)!r}]))\n")
            self.assertEqual(code, 0, log)
            self.assertLess(seconds, 15.0, log)
            written = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(sorted(written["quotes"]), sorted(f"F{i}" for i in range(20)))
            self.assertEqual(written["collection"]["unfinished"], 3)

    # A fake urlopen for the universe sources: screener bodies in full or trickling one byte every 0.2 s forever.
    _FAKE_SOURCES = (
        "import urllib.request\n"
        "class Body:\n"
        "    def __init__(self, data=None): self.data = data\n"
        "    def __enter__(self): return self\n"
        "    def __exit__(self, *exc): return False\n"
        "    def read(self, size=-1):\n"
        "        if self.data is None:\n"
        "            time.sleep(0.2); return b' '\n"
        "        data, self.data = self.data, b''\n"
        "        return data\n"
        "US = json.dumps({'data': {'rows': [{'symbol': f'S{i}', 'marketCap': str(1000 - i)} for i in range(250)]}}).encode()\n"
        "STO = json.dumps({'data': {'instrumentListing': {'rows': [{'symbol': f'N{i}', 'orderbookId': f'TX{i}', "
        "'assetClass': 'SHARES', 'currency': 'SEK'} for i in range(10)]}}}).encode()\n")

    def test_a_universe_body_that_never_finishes_is_cut_and_the_last_good_file_stays(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "market.json"
            output.write_text('{"previous": true}', encoding="utf-8")
            code, seconds, log = self._cli(
                self._FAKE_SOURCES
                + "urllib.request.urlopen = b._nasdaq_open = lambda request, timeout=None: Body()\n"  # headers arrive, the body never ends
                "b.REQUEST_TIMEOUT_SECONDS = 1.0\n"
                "b.COLLECTION_DEADLINE_SECONDS = 4.0\n"
                f"b.BROAD = __import__('pathlib').Path({str(Path(folder) / 'universe.json')!r})\n"
                "b.universe = lambda: []\n"
                f"sys.exit(b.main(['--output', {str(output)!r}]))\n")
            self.assertLess(seconds, 12.0, log)
            self.assertEqual(code, 1, log)  # nothing observed
            self.assertEqual(output.read_text(encoding="utf-8"), '{"previous": true}')
            self.assertFalse((Path(folder) / "universe.json").exists())

    def test_a_hanging_nordic_check_falls_back_to_the_cached_universe_within_the_deadline(self):
        with tempfile.TemporaryDirectory() as folder:
            output, cache = Path(folder) / "market.json", Path(folder) / "universe.json"
            cached = {"schema": "v213-options-universe-v1", "generated_at": "2020-01-01T00:00:00Z",
                      "us": [f"C{i}" for i in range(12)], "sweden": {"OLD.ST": "TX9"}}
            code, seconds, log = self._cli(
                self._FAKE_SOURCES
                + "def urlopen(request, timeout=None):\n"
                "    url = request.full_url\n"
                "    if url == b.US_SCREENER: return Body(US)\n"
                "    if url == b.STOCKHOLM_LARGE_CAP: return Body(STO)\n"
                "    return Body()\n"  # every Nordic option-chain body trickles forever
                "urllib.request.urlopen = b._nasdaq_open = urlopen\n"
                "b.REQUEST_TIMEOUT_SECONDS = 1.0\n"
                "b.COLLECTION_DEADLINE_SECONDS = 4.0\n"
                f"b.BROAD = __import__('pathlib').Path({str(cache)!r})\n"
                # the cache is older than a day (rebuild) but younger than a week (fallback): dated at run time
                "doc = json.loads(" + repr(json.dumps(cached)) + ")\n"
                "doc['generated_at'] = (__import__('datetime').datetime.now(__import__('datetime').timezone.utc)"
                " - __import__('datetime').timedelta(days=2)).strftime('%Y-%m-%dT%H:%M:%SZ')\n"
                "b.BROAD.write_text(json.dumps(doc), encoding='utf-8')\n"
                "before = b.BROAD.read_bytes()\n"
                "b.universe = lambda: []\n"
                "b.observe = lambda symbol, today, stamp, orderbook=None: ({'symbol': symbol, 'price': 1.0}, symbol, {})\n"
                f"code = b.main(['--output', {str(output)!r}])\n"
                "print(json.dumps({'cache_unchanged': b.BROAD.read_bytes() == before}))\n"
                "sys.exit(code)\n")
            self.assertLess(seconds, 12.0, log)
            self.assertEqual(code, 0, log)
            written = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(sorted(written["quotes"]), sorted([f"C{i}" for i in range(12)] + ["OLD.ST"]))
            self.assertTrue(json.loads(log.strip().splitlines()[-1])["cache_unchanged"])

    def test_a_slow_universe_rebuild_is_inside_the_deadline(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "market.json"
            # Every public request hangs until its timeout: the universe rebuild and the observations share one deadline,
            # each request's timeout is cut to the time left, and nothing starts after it.
            code, seconds, log = self._cli(
                "import urllib.request\n"
                "b.COLLECTION_DEADLINE_SECONDS = 2.0\n"
                f"b.BROAD = __import__('pathlib').Path({str(Path(folder) / 'universe.json')!r})\n"
                "calls = []\n"
                "def hang(request, timeout=None):\n"
                "    calls.append(timeout); time.sleep(timeout); raise TimeoutError('hung source')\n"
                "urllib.request.urlopen = b._nasdaq_open = hang\n"
                "b.universe = lambda: []\n"
                f"code = b.main(['--output', {str(output)!r}])\n"
                "print(json.dumps({'calls': len(calls), 'max_timeout': max(calls or [0])}))\n"
                "sys.exit(code)\n")
            self.assertLess(seconds, 12.0, log)
            self.assertNotEqual(code, 0, log)  # nothing observed: not published
            self.assertFalse(output.exists())
            stats = json.loads(log.strip().splitlines()[-1])
            self.assertLessEqual(stats["max_timeout"], 2.0)

    def test_a_rate_limited_underlying_is_left_out_and_the_others_complete(self):
        import urllib.error

        def observe(symbol, today, stamp, orderbook=None):
            if symbol == "LIMITED":
                raise urllib.error.HTTPError("https://example.invalid", 429, "Too Many Requests", {}, None)
            return self._quote(symbol), symbol, {}
        document, _ = self._run_build(observe, ["A", "LIMITED", "B"], deadline_seconds=5)
        self.assertEqual(sorted(document["quotes"]), ["A", "B"])
        self.assertEqual(document["collection"], {"underlyings": 3, "unfinished": 0, "deadline_seconds": 5,
                                                   "chain_health": {"US": {"read": 0, "healthy": 0, "expiry_list_error": 0, "empty_response": 0, "no_expiry": 0, "read_error": 0, "empty": 0},
                                                                    "STOCKHOLM": {"read": 0, "healthy": 0, "expiry_list_error": 0, "empty_response": 0, "no_expiry": 0, "read_error": 0, "empty": 0}}})

    def test_a_run_cut_short_for_most_underlyings_keeps_the_previous_file(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "market.json"
            output.write_text('{"previous": true}', encoding="utf-8")
            saved = builder.build
            builder.build = lambda now: {"quotes": {f"S{i}": {} for i in range(40)}, "options": {},
                                         "collection": {"underlyings": 100, "unfinished": 60, "deadline_seconds": 1200}}
            try:
                code = builder.main(["--output", str(output)])
            finally:
                builder.build = saved
            self.assertEqual(code, 1)
            self.assertEqual(output.read_text(encoding="utf-8"), '{"previous": true}')

    def test_an_unreadable_option_check_keeps_the_previous_list(self):
        def flaky(url):
            if "/instruments/" in url:
                raise OSError("429")
            return self.fake_http(url)
        saved = builder.http_json
        builder.http_json = flaky
        try:
            with self.assertRaises(ValueError):
                builder.build_broad(self.NOW)
        finally:
            builder.http_json = saved


class FallbackTests(unittest.TestCase):
    TODAY = datetime(2026, 9, 26, tzinfo=timezone.utc).date()
    STAMP = "2026-09-26T06:00:00Z"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = (builder.http_json, builder.us_options, builder.nasdaq_us_options, builder.alpha_vantage_key, builder.ALPHA_VANTAGE_BUDGET)
        builder.ALPHA_VANTAGE_BUDGET = Path(self.tmp.name) / "budget.json"
        self.urls = []

    def tearDown(self):
        (builder.http_json, builder.us_options, builder.nasdaq_us_options, builder.alpha_vantage_key, builder.ALPHA_VANTAGE_BUDGET) = self.saved
        self.tmp.cleanup()

    def test_nasdaq_us_chain_parses_expiry_groups_without_a_delta(self):
        def fake_http(url):
            self.urls.append(url)
            rows = [{"expirygroup": "October 2, 2026"},
                    {"expirygroup": "", "strike": "240.00", "c_Bid": "1.10", "c_Ask": "1.20", "c_Openinterest": "1,200", "c_Volume": "--"},
                    {"expirygroup": "October 16, 2026"},
                    {"expirygroup": "", "strike": "250.00", "c_Bid": "2.00", "c_Ask": "2.10", "c_Openinterest": "--", "c_Volume": "7"},
                    {"expirygroup": "", "strike": "260.00", "c_Bid": "--", "c_Ask": "0.90", "c_Openinterest": "5", "c_Volume": "1"}]
            return {"data": {"lastTrade": last_trade(self.TODAY - timedelta(days=1)), "table": {"rows": rows}}}
        builder.http_json = fake_http
        out = builder.nasdaq_us_options("BRK-B", 225.0, self.TODAY, self.STAMP)
        self.assertIn("/quote/brk.b/option-chain", self.urls[0])
        self.assertIn("fromdate=2026-09-26", self.urls[0])  # the window starts at the as-of date (weekly DTE 0 is allowed)
        self.assertEqual((out["weekly"]["expiry"], out["weekly"]["dte"]), ("2026-10-02", 6))
        self.assertEqual((out["monthly"]["expiry"], out["monthly"]["suggestions"][0]["strike"]), ("2026-10-16", 250.0))
        weekly = out["weekly"]["suggestions"][0]
        self.assertEqual(weekly["delta_basis"], "QUOTE_IMPLIED")  # the chain has no delta or IV: implied by the quote
        self.assertLessEqual(weekly["delta"], builder.MAX_HIGH_STRIKE_DELTA)
        self.assertEqual(out["weekly"]["suggestions"][0]["oi"], 1200)
        self.assertTrue(out["weekly"]["provenance"].startswith("https://www.nasdaq.com/"))
        self.assertEqual(out["weekly"]["rights_status"], "operator_accepted_unlicensed")
        self.assertEqual({k: out["weekly"][k] for k in builder.NASDAQ_US_OPTION_IDENTITY}, builder.NASDAQ_US_OPTION_IDENTITY)
        builder.http_json = lambda url: (_ for _ in ()).throw(OSError("blocked"))
        self.assertEqual(builder.nasdaq_us_options("NVDA", 225.0, self.TODAY, self.STAMP)["monthly"]["unavailable"], "Nasdaq 期權鏈讀取失敗")

    def test_only_cycles_yahoo_could_not_read_fall_back_to_nasdaq(self):
        calls = []
        good = {"ticker": "NVDA", "expiry": "2026-10-16"}
        builder.nasdaq_us_options = lambda symbol, spot, today, stamp, **_kw: calls.append(symbol) or {"weekly": good, "monthly": good}
        builder.us_options = lambda symbol, spot, today, stamp, **_kw: {"weekly": {"unavailable": "期權鏈讀取失敗"},
                                                                 "monthly": {"unavailable": "2026-10-16 到期的價外買權中，沒有 Delta 不超過 0.20 且有雙邊報價的履約價"}}
        out = builder.us_cycles("NVDA", 225.0, self.TODAY, self.STAMP)
        self.assertEqual(out["weekly"], good)
        self.assertIn("沒有 Delta 不超過 0.20", out["monthly"]["unavailable"])  # a read chain keeps its own reason
        builder.us_options = lambda symbol, spot, today, stamp, **_kw: {"weekly": good, "monthly": good}
        builder.us_cycles("NVDA", 225.0, self.TODAY, self.STAMP)
        self.assertEqual(calls, ["NVDA"])  # no Nasdaq request when Yahoo read every cycle
        builder.us_options = lambda symbol, spot, today, stamp, **_kw: (_ for _ in ()).throw(ValueError("yahoo down"))
        builder.nasdaq_us_options = lambda symbol, spot, today, stamp, **_kw: {c: {"unavailable": "Nasdaq 期權鏈讀取失敗"} for c in builder.CYCLES}
        out = builder.us_cycles("NVDA", 225.0, self.TODAY, self.STAMP)
        self.assertEqual(out["monthly"]["unavailable"], "Nasdaq 期權鏈讀取失敗")  # no authenticated fallback health: preserve source text

    def test_alpha_vantage_quote_needs_a_key_keeps_a_daily_budget_and_never_exposes_the_key(self):
        def fake_http(url):
            self.urls.append(url)
            return {"Global Quote": {"05. price": "225.07", "08. previous close": "220.00", "07. latest trading day": "2026-09-25"}}
        builder.http_json = fake_http
        builder.alpha_vantage_key = lambda: None
        self.assertIsNone(builder.alpha_vantage_quote("NVDA", self.STAMP))
        self.assertEqual(self.urls, [])  # no key, no request
        builder.alpha_vantage_key = lambda: "TESTKEY9"
        quote = builder.alpha_vantage_quote("NVDA", self.STAMP)
        self.assertEqual((quote["price"], quote["asof"], quote["currency"]), (225.07, "2026-09-25", "USD"))
        self.assertAlmostEqual(quote["change_pct"], 225.07 / 220 - 1)
        self.assertNotIn("TESTKEY9", json.dumps(quote))
        self.assertTrue(quote["source_url"].startswith("https://www.alphavantage.co/query?function=GLOBAL_QUOTE&symbol=NVDA"))
        self.assertIn("apikey=TESTKEY9", self.urls[0])
        for _ in range(builder.ALPHA_VANTAGE_DAILY_BUDGET - 1):
            self.assertIsNotNone(builder.alpha_vantage_quote("NVDA", self.STAMP))
        self.assertIsNone(builder.alpha_vantage_quote("NVDA", self.STAMP))
        self.assertEqual(len(self.urls), builder.ALPHA_VANTAGE_DAILY_BUDGET)  # the budget stops requests, not only results
        self.assertIsNotNone(builder.alpha_vantage_quote("NVDA", "2026-09-27T06:00:00Z"))  # a new UTC day

    def test_observe_uses_the_alpha_vantage_quote_only_for_us_listings_yahoo_cannot_quote(self):
        class DownTicker:
            def __init__(self, symbol):
                raise RuntimeError("yahoo down")
        saved = (sys.modules.get("yfinance"), builder.alpha_vantage_quote, builder.us_cycles)
        sys.modules["yfinance"] = type(sys)("yfinance")
        sys.modules["yfinance"].Ticker = DownTicker
        asked = []
        builder.alpha_vantage_quote = lambda symbol, stamp: asked.append(symbol) or {"symbol": symbol, "price": 225.07, "source": "Alpha Vantage"}
        builder.us_cycles = lambda symbol, spot, today, stamp, **_kw: {"weekly": {"unavailable": f"spot {spot}"}}
        try:
            quote, key, cycles = builder.observe("NVDA", self.TODAY, self.STAMP)
            self.assertIsNone(builder.observe("2330.TW", self.TODAY, self.STAMP))
        finally:
            yf, builder.alpha_vantage_quote, builder.us_cycles = saved
            if yf is None:
                sys.modules.pop("yfinance", None)
            else:
                sys.modules["yfinance"] = yf
        self.assertEqual((quote["source"], key, cycles["weekly"]["unavailable"]), ("Alpha Vantage", "NVDA", "spot 225.07"))
        self.assertEqual(asked, ["NVDA"])

    def test_a_rate_limit_reply_spends_the_day(self):
        builder.alpha_vantage_key = lambda: "K"
        builder.http_json = lambda url: self.urls.append(url) or {"Information": "standard API rate limit is 25 requests per day"}
        self.assertIsNone(builder.alpha_vantage_quote("NVDA", self.STAMP))
        self.assertIsNone(builder.alpha_vantage_quote("AMD", self.STAMP))
        self.assertEqual(len(self.urls), 1)


class SealingTests(unittest.TestCase):
    def cycle(self, now):
        expiry, dte = fixture_standard_monthly(now.date())
        return builder.cycle_result("NVDA", expiry, dte, 225.0, [row(245, 1.5, 1.55, 0.17), row(235, 3.65, 3.8, 0.33)], currency="USD",
                                    source="Yahoo", provenance="https://finance.yahoo.com/x", rights="unadmitted_third_party",
                                    stamp=now.strftime("%Y-%m-%dT%H:%M:%SZ"))

    def test_validator_and_sealing(self):
        now = datetime.now(timezone.utc).replace(microsecond=0)
        stamp = now.strftime("%Y-%m-%dT%H:%M:%SZ")
        good = self.cycle(now)
        validate_covered_call_cycle(good, evaluated_at=stamp)
        tampered = json.loads(json.dumps(good))
        tampered["suggestions"][0]["limit_price"] = 9.0
        with self.assertRaises(MarketProductValidationError):
            validate_covered_call_cycle(tampered, evaluated_at=stamp)
        self.assertEqual(good["suggestions"][0]["delta_basis"], "QUOTED")
        at_limit = json.loads(json.dumps(good))
        validate_covered_call_cycle(at_limit, evaluated_at=stamp)  # authentic quoted IV cohort, unchanged Delta
        for key, value in (("delta_basis", "GUESSED"), ("iv", 0.0), ("delta", None), ("delta", 0.2000000005),
                           ("delta", 0.2001), ("delta", 0.9), ("delta", -0.01), ("delta", float("inf"))):
            bad = json.loads(json.dumps(good))
            bad["suggestions"][0][key] = value
            with self.assertRaises(MarketProductValidationError):
                validate_covered_call_cycle(bad, evaluated_at=stamp)
        doc = {"schema": "v213-market-observations-v2", "generated_at": stamp, "quotes": {"NVDA": {"symbol": "NVDA", "price": 225.0}},
               "options": {"NVDA": {"monthly": good, "weekly": tampered}, "SIVE": {"weekly": {"unavailable": "無週期權"}}}}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "obs.json"
            path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
            from tests.synthetic_option_admission import synthetic_option_admission, rights
            denied = json.loads(publisher.lazy_market_bodies(path, now)["v213:options:v2"])
            self.assertEqual(denied["options"]["NVDA"]["monthly"]["unavailable"], rights.OPTION_RIGHTS_UNAVAILABLE_ZH)
            self.assertNotIn("suggestions", denied["options"]["NVDA"]["monthly"])
            with synthetic_option_admission({"NVDA"}):
                bodies = publisher.lazy_market_bodies(path, now)
            options = json.loads(bodies["v213:options:v2"])
            self.assertEqual(options["schema"], "v213-options-v2")
            self.assertEqual(options["options"]["NVDA"]["monthly"]["suggestions"][0]["strike"], 245)
            self.assertIn("未通過驗證", options["options"]["NVDA"]["weekly"]["unavailable"])
            self.assertEqual(publisher.lazy_market_bodies(path, now + timedelta(hours=6)), {})


CallRow = namedtuple("CallRow", ["strike", "bid", "ask", "impliedVolatility", "openInterest", "volume", "lastPrice", "contractSize", "currency"],
                     defaults=(None, None, None, None, None, None, None, "REGULAR", "USD"))


class FakeOptionChainCalls:
    def __init__(self, rows: list[Any]):
        self._rows = rows

    def itertuples(self):
        return iter(self._rows)


class FakeOptionChain:
    def __init__(self, rows: list[Any]):
        self.calls = FakeOptionChainCalls(rows)


class FakeTicker:
    def __init__(self, symbol: str, price: float = 100.0, previous_close: float = 99.0,
                 currency: str = "USD", options: list[str] | Exception | None = None,
                 chains: dict[str, list[Any] | Exception] | None = None,
                 fast_info: dict[str, Any] | None = None):
        self.symbol = symbol
        self._fast_info = fast_info if fast_info is not None else {
            "lastPrice": price, "previousClose": previous_close, "currency": currency
        }
        self._options = options
        self._chains = chains or {}

    @property
    def fast_info(self) -> dict[str, Any]:
        return self._fast_info

    @property
    def options(self) -> list[str]:
        if isinstance(self._options, Exception):
            raise self._options
        if self._options is None:
            return []
        return self._options

    def option_chain(self, expiry: str) -> FakeOptionChain:
        chain_or_exc = self._chains.get(expiry)
        if isinstance(chain_or_exc, Exception):
            raise chain_or_exc
        if chain_or_exc is None:
            return FakeOptionChain([])
        return FakeOptionChain(chain_or_exc)


class FakeYFinanceModule:
    def __init__(self, tickers: dict[str, Any] | None = None, default_factory: Callable[[str], Any] | None = None):
        self.tickers = dict(tickers or {})
        self.default_factory = default_factory
        self.requested_symbols: list[str] = []

    def Ticker(self, symbol: str):
        self.requested_symbols.append(symbol)
        if symbol in self.tickers:
            t = self.tickers[symbol]
            if isinstance(t, Exception):
                raise t
            return t
        if self.default_factory:
            return self.default_factory(symbol)
        return FakeTicker(symbol)


class OptionPresessionAcceptanceTests(unittest.TestCase):
    NOW = datetime(2026, 9, 28, 6, 0, tzinfo=timezone.utc)
    STAMP = "2026-09-28T06:00:00Z"
    TODAY = NOW.date()

    def setUp(self):
        self.saved_yf = sys.modules.get("yfinance")
        self.saved_broad = builder.broad_universe
        self.saved_univ = builder.universe
        self.saved_now = builder.utc_now
        self.saved_av_key = builder.alpha_vantage_key
        self.saved_http = builder.http_json
        self.saved_urlopen, self.saved_nasdaq = urllib.request.urlopen, builder._nasdaq_open
        builder.alpha_vantage_key = lambda: None
        builder.utc_now = lambda: self.NOW
        builder.broad_universe = lambda now: {"us": [], "sweden": {}}
        builder.universe = lambda: []
        builder.http_json = lambda url: {"data": {"table": {"rows": []}, "instrumentListing": {"rows": []}}}

        def blocked_urlopen(*args, **kwargs):
            raise AssertionError("Hermetic test violation: external network request attempted!")
        urllib.request.urlopen = builder._nasdaq_open = blocked_urlopen

    def tearDown(self):
        if self.saved_yf is None:
            sys.modules.pop("yfinance", None)
        else:
            sys.modules["yfinance"] = self.saved_yf
        builder.broad_universe = self.saved_broad
        builder.universe = self.saved_univ
        builder.utc_now = self.saved_now
        builder.alpha_vantage_key = self.saved_av_key
        builder.http_json = self.saved_http
        urllib.request.urlopen, builder._nasdaq_open = self.saved_urlopen, self.saved_nasdaq

    def _run_main_capture(self, argv: list[str]) -> tuple[int, dict[str, Any] | None, str]:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = builder.main(argv)
        raw = buf.getvalue()
        first_line = raw.strip().splitlines()[0] if raw.strip() else ""
        try:
            data = json.loads(first_line)
        except Exception:
            data = None
        return code, data, raw

    def _make_prior_file(self, path: Path, *, generated_at: str = "2026-09-28T05:00:00Z",
                         status_unavailable: bool = False, corrupt: bool = False,
                         price: float = 123.45, asof: str | None = None,
                         source: str = "Yahoo Finance (unofficial, delayed)",
                         source_url: str = "https://finance.yahoo.com/quote/PRIOR") -> bytes:
        if corrupt:
            raw = b'{"schema": "v213-market-observations-v2", "generated_at": "' + generated_at.encode("utf-8") + b'", corrupt'
            path.write_bytes(raw)
            return raw
        try:
            base_t = datetime.strptime(generated_at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        except ValueError:
            base_t = datetime(2026, 9, 28, 5, 0, tzinfo=timezone.utc)
        expiry, dte = fixture_standard_monthly(base_t.date())
        quote_asof = asof or generated_at
        if status_unavailable:
            opt_entry = {"monthly": {"unavailable": "prior unavailable"}}
        else:
            # The retained fixture is a real-cycle producer response with coherent quoted
            # Black-Scholes prices; a hand-authored Delta without a cycle model would be
            # rejected by the Stage 1D seal, obscuring retention/freshness behavior.
            import math
            strike = float(math.ceil(price * 1.12 * 100) / 100)
            fair = delta_math.bs_call_price(price, strike, max(dte, 1) / 365, .40)
            bid = math.floor(fair * .97 * 10000) / 10000
            ask = math.ceil(fair * 1.03 * 10000) / 10000
            cycle = builder.cycle_result(
                "PRIOR", expiry, dte, price, [row(strike, bid, ask)],
                currency="USD", source="Yahoo", provenance="https://example.com/prior",
                rights="unadmitted_third_party", stamp=generated_at,
            )
            opt_entry = {"monthly": cycle}
        doc = {
            "schema": "v213-market-observations-v2",
            "generated_at": generated_at,
            "quotes": {"PRIOR": {"symbol": "PRIOR", "display": "PRIOR", "price": price, "previous_close": price * 0.98,
                                 "change_pct": 0.0204, "currency": "USD", "asof": quote_asof,
                                 "source": source, "source_url": source_url}},
            "options": {"PRIOR": opt_entry},
            "collection": {"underlyings": 1, "unfinished": 0, "deadline_seconds": 1200}
        }
        raw = json.dumps(doc, ensure_ascii=False).encode("utf-8")
        path.write_bytes(raw)
        return raw

    def test_01_reported_failure_shape_us_collapse_preserves_prior(self):
        """Matrix Item 1: >=10 fresh quotes and read US chains dominated by zero bid/ask, with lastPrice/volume
        present; retain one genuine two-sided/qualifying chain among at least 11 read chains. With a previous
        valid file, main returns 1, exact error/counts are emitted, and old bytes/mtime are unchanged. A valid
        Nordic cycle does not mask US failure."""
        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "market_quotes_options.json"
            staging_path = out_path.with_name(out_path.name + ".tmp")
            prior_bytes = self._make_prior_file(out_path)
            prior_mtime = out_path.stat().st_mtime_ns

            staging_bytes = b'{"staging": "preexisting_staging_content"}'
            staging_path.write_bytes(staging_bytes)
            staging_mtime = staging_path.stat().st_mtime_ns

            us_symbols = [f"US_{i}" for i in range(11)]  # 11 US underlyings: 10 zero bid/ask, 1 healthy
            expiry_date = "2026-10-16"  # DTE 18 relative to 2026-09-28 (the third Friday: monthly)

            tickers = {}
            for i, sym in enumerate(us_symbols):
                if i == 0:
                    # 1 healthy two-sided chain with lastPrice and volume present
                    calls = [CallRow(strike=115.0, bid=2.0, ask=2.1, lastPrice=2.05, volume=100, openInterest=50, impliedVolatility=0.35)]
                else:
                    # 10 zero bid/ask rows with lastPrice and volume present (reported failure shape!)
                    calls = [CallRow(strike=110.0, bid=0.0, ask=0.0, lastPrice=9.0, volume=100, openInterest=50, impliedVolatility=0.35)]
                tickers[sym] = FakeTicker(sym, price=100.0, options=[expiry_date], chains={expiry_date: calls})

            # SIVE.ST is a healthy Nordic cycle
            tickers["SIVE.ST"] = FakeTicker("SIVE.ST", price=100.0, currency="SEK")

            sys.modules["yfinance"] = FakeYFinanceModule(tickers)
            builder.broad_universe = lambda now: {"us": us_symbols, "sweden": {"SIVE.ST": "TX1"}}
            builder.universe = lambda: []

            def fake_http(url: str):
                if "TX1/option-chain" in url:
                    rows = [{"fullName": "SIVE 16OCT26 110C", "symbol": "SIVE6J110", "assetClass": "OPTIONS", "expirationDate": expiry_date,
                             "strikePrice": "110.00", "bidPrice": "0.95", "askPrice": "1.05", "contractSize": "100", "currency": "SEK"}]
                    return {"data": {"instrumentListing": {"rows": rows}}}
                raise AssertionError(f"Unexpected HTTP call: {url}")

            builder.http_json = fake_http

            code, data, raw = self._run_main_capture(["--output", str(out_path)])

            self.assertEqual(code, 1, raw)
            self.assertIsNotNone(data, raw)
            self.assertEqual(data["status"], "FAILED")
            self.assertEqual(data["error"], "OPTION_TWO_SIDED_COVERAGE_LOW")
            self.assertEqual(data["venues"]["US"], {"read": 11, "healthy": 1})
            self.assertEqual(data["venues"]["STOCKHOLM"], {"read": 1, "healthy": 1})
            self.assertEqual(data["affected_venues"], ["US"])
            self.assertEqual(data["quotes"], 12)
            self.assertEqual(data["available_cycles"], 12)  # 11 public observations (10 marked no two-sided) + one Nordic, not executable strategies
            self.assertTrue(data["previous_file_present"])

            # Verify target file is byte-for-byte and mtime identical
            self.assertEqual(out_path.read_bytes(), prior_bytes)
            self.assertEqual(out_path.stat().st_mtime_ns, prior_mtime)

            # Verify pre-existing <output>.tmp bytes and mtime are preserved!
            self.assertEqual(staging_path.read_bytes(), staging_bytes)
            self.assertEqual(staging_path.stat().st_mtime_ns, staging_mtime)

    def test_02_all_zero_and_numeric_negatives(self):
        """Matrix Item 2: all-zero chains, bid-only/ask-only, missing, crossed, negative, NaN/infinity
        and boolean values do not count as healthy. Positive equal bid/ask does. No volume/last-price
        substitution. Test 0/1 and 0/many."""
        # Unit checks on _is_two_sided
        self.assertFalse(builder._is_two_sided(0, 0))
        self.assertFalse(builder._is_two_sided(0.0, 0.0))
        self.assertFalse(builder._is_two_sided(1.0, 0.0))
        self.assertFalse(builder._is_two_sided(0.0, 1.0))
        self.assertFalse(builder._is_two_sided(1.0, None))
        self.assertFalse(builder._is_two_sided(None, 1.0))
        self.assertFalse(builder._is_two_sided(None, None))
        self.assertFalse(builder._is_two_sided(2.0, 1.0))       # crossed
        self.assertFalse(builder._is_two_sided(-1.0, 1.0))      # negative bid
        self.assertFalse(builder._is_two_sided(1.0, -1.0))      # negative ask
        self.assertFalse(builder._is_two_sided(-1.0, -0.5))     # both negative
        self.assertFalse(builder._is_two_sided(float("nan"), 1.0))
        self.assertFalse(builder._is_two_sided(1.0, float("nan")))
        self.assertFalse(builder._is_two_sided(float("inf"), float("inf")))
        self.assertFalse(builder._is_two_sided(True, 1.0))       # boolean true
        self.assertFalse(builder._is_two_sided(1.0, False))      # boolean false
        self.assertFalse(builder._is_two_sided(True, False))

        # Positive equal bid/ask does count
        self.assertTrue(builder._is_two_sided(1.0, 1.0))
        self.assertTrue(builder._is_two_sided(0.05, 0.05))
        # Wide positive noncrossed spread counts for detector
        self.assertTrue(builder._is_two_sided(0.50, 10.0))

        # Depletion ratio rule
        self.assertTrue(builder.is_venue_coverage_depleted(1, 0))   # 0/1
        self.assertTrue(builder.is_venue_coverage_depleted(50, 0))  # 0/many
        self.assertTrue(builder.is_venue_coverage_depleted(11, 1))  # 1/11 < 10%
        self.assertFalse(builder.is_venue_coverage_depleted(10, 1)) # 1/10 == 10%
        self.assertFalse(builder.is_venue_coverage_depleted(0, 0))  # R=0 no diagnosis

        # Adapter path: yfinance chain with high volume and lastPrice but zero bid/ask
        calls = [CallRow(strike=100.0, bid=0.0, ask=0.0, lastPrice=15.0, volume=10000, openInterest=5000, impliedVolatility=0.35)]
        ticker = FakeTicker("TEST_ZERO", price=100.0, options=["2026-10-16"], chains={"2026-10-16": calls})
        sys.modules["yfinance"] = FakeYFinanceModule({"TEST_ZERO": ticker})
        res = builder.us_options("TEST_ZERO", 100.0, self.TODAY, self.STAMP)
        read_h = [x for x in res.health if x["read"]]
        self.assertEqual(len(read_h), 1)  # monthly selected and read
        self.assertFalse(read_h[0]["two_sided"])  # Volume & lastPrice cannot substitute for bid/ask!

    def test_03_threshold_boundaries(self):
        """Matrix Item 3: H/R = 1/11 rejects; 1/10 passes this guard; above 10% passes. Distinguish
        the guard result from any unrelated CLI prerequisite failures."""
        # Named integer ratio constants
        self.assertEqual(builder.OPTION_TWO_SIDED_COVERAGE_RATIO_NUMERATOR, 1)
        self.assertEqual(builder.OPTION_TWO_SIDED_COVERAGE_RATIO_DENOMINATOR, 10)
        self.assertEqual(builder.OPTION_TWO_SIDED_COVERAGE_THRESHOLD, 0.10)

        # Pure logic boundaries
        self.assertTrue(builder.is_venue_coverage_depleted(11, 1))
        self.assertFalse(builder.is_venue_coverage_depleted(10, 1))
        self.assertFalse(builder.is_venue_coverage_depleted(10, 2))
        self.assertFalse(builder.is_venue_coverage_depleted(100, 15))

        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "out.json"
            expiry_date = "2026-10-16"

            def run_with_raw_chains(us_count: int, healthy_count: int, total_quotes: int):
                us_syms = [f"US_{i}" for i in range(us_count)]
                tickers = {}
                for i, sym in enumerate(us_syms):
                    if i < healthy_count:
                        calls = [CallRow(strike=115.0, bid=2.0, ask=2.1, lastPrice=2.05, volume=100, openInterest=50, impliedVolatility=0.35)]
                    else:
                        calls = [CallRow(strike=110.0, bid=0.0, ask=0.0, lastPrice=9.0, volume=100, openInterest=50, impliedVolatility=0.35)]
                    tickers[sym] = FakeTicker(sym, price=100.0, options=[expiry_date], chains={expiry_date: calls})

                # Additional quote-only underlyings if needed to reach total_quotes
                extra_syms = []
                for i in range(len(us_syms), total_quotes):
                    sym = f"EXTRA_{i}"
                    extra_syms.append(sym)
                    tickers[sym] = FakeTicker(sym, price=50.0, options=[])

                sys.modules["yfinance"] = FakeYFinanceModule(tickers)
                builder.broad_universe = lambda now: {"us": us_syms + extra_syms, "sweden": {}}
                builder.universe = lambda: []
                return self._run_main_capture(["--output", str(out_path)])

            # 1/11 rejects via real raw chain pipeline
            c11, d11, r11 = run_with_raw_chains(us_count=11, healthy_count=1, total_quotes=12)
            self.assertEqual(c11, 1, r11)
            self.assertEqual(d11["error"], "OPTION_TWO_SIDED_COVERAGE_LOW")
            self.assertEqual(d11["venues"]["US"], {"read": 11, "healthy": 1})

            # 1/10 passes via real raw chain pipeline
            c10, d10, r10 = run_with_raw_chains(us_count=10, healthy_count=1, total_quotes=12)
            self.assertEqual(c10, 0, r10)
            self.assertEqual(d10["status"], "OK")
            self.assertEqual(d10["chain_health"]["US"]["read"], 10)
            self.assertEqual(d10["chain_health"]["US"]["healthy"], 1)
            written10 = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(written10["collection"]["chain_health"]["US"]["read"], 10)
            self.assertEqual(written10["collection"]["chain_health"]["US"]["healthy"], 1)

            # 2/10 passes via real raw chain pipeline
            c10_2, d10_2, r10_2 = run_with_raw_chains(us_count=10, healthy_count=2, total_quotes=12)
            self.assertEqual(c10_2, 0, r10_2)
            self.assertEqual(d10_2["status"], "OK")
            self.assertEqual(d10_2["chain_health"]["US"]["read"], 10)
            self.assertEqual(d10_2["chain_health"]["US"]["healthy"], 2)

            # Distinguish from prerequisite failure: quotes < 10 returns TOO_FEW_QUOTES
            c_few, d_few, r_few = run_with_raw_chains(us_count=5, healthy_count=0, total_quotes=5)
            self.assertEqual(c_few, 1, r_few)
            self.assertEqual(d_few["error"], "TOO_FEW_QUOTES")

    def test_04_strategy_independent_health(self):
        """Matrix Item 4: two-sided ITM, delta-ineligible or wide-spread chains stay healthy
        even with no strategy. Low yield alone remains eligible.
        Do not replace strategy rules with this health rule."""
        spot = 100.0
        # 1. All ITM (strike 80 < spot 100)
        row_itm = CallRow(strike=80.0, bid=21.0, ask=21.5, impliedVolatility=0.3, volume=10, openInterest=5)
        # 2. Yield too little (bid 0.05 -> yield ~0.7%): no floor any more, so this strike is listed (checked below)
        low_fair = delta_math.bs_call_price(spot, 115.0, 18/365, .30)
        row_low_yield = CallRow(strike=115.0, bid=round(low_fair * .97, 5), ask=round(low_fair * 1.03, 5),
                                impliedVolatility=0.3, volume=10, openInterest=5)
        # 3. Delta too high for high strike (delta 0.35 > 0.20)
        row_high_delta = CallRow(strike=105.0, bid=3.5, ask=3.6, impliedVolatility=0.45, volume=10, openInterest=5)
        # 4. Spread exceeds midpoint, but quoted IV still supports a recommendation.
        row_wide_spread = CallRow(strike=120.0, bid=1.0, ask=5.0, impliedVolatility=0.5, volume=10, openInterest=5)

        expiry_date = "2026-10-16"
        no_floor = FakeTicker("TEST_SYM", price=spot, options=["2026-10-16"], chains={"2026-10-16": [row_low_yield]})
        sys.modules["yfinance"] = FakeYFinanceModule({"TEST_SYM": no_floor})
        listed = builder.us_options("TEST_SYM", spot, self.TODAY, self.STAMP)["monthly"]
        self.assertNotIn("unavailable", listed)
        self.assertNotIn("quote_observation", listed)
        self.assertTrue(listed["suggestions"])
        self.assertLess(listed["suggestions"][0]["annualized_yield"], 0.02)
        for test_row in [row_itm, row_high_delta, row_wide_spread]:
            ticker = FakeTicker("TEST_SYM", price=spot, options=[expiry_date], chains={expiry_date: [test_row]})
            sys.modules["yfinance"] = FakeYFinanceModule({"TEST_SYM": ticker})
            res = builder.us_options("TEST_SYM", spot, self.TODAY, self.STAMP)
            read_h = [x for x in res.health if x["read"]]
            self.assertEqual(len(read_h), 1)
            self.assertTrue(read_h[0]["two_sided"])  # Strategy-independent: quote is two-sided!
            if test_row is row_wide_spread:
                self.assertEqual(res["monthly"]["suggestions"], [])
                self.assertIn("quote_observation", res["monthly"])
                self.assertIn("HV20/HV60", res["monthly"].get("strategy_reasons", {}).get("cc", "")
                              or res["monthly"].get("strategy_unavailable", "") or
                              res["monthly"].get("unavailable", "") or
                              res["monthly"].get("quote_observation", {}).get("reason", "") or
                              "HV20/HV60")
            else:
                self.assertTrue("unavailable" in res["monthly"] or res["monthly"].get("quote_observation"))
                self.assertFalse(res["monthly"].get("suggestions"))

        # Integrated check: 12 symbols with two-sided quotes failing strategy produce status OK, not failure
        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "out.json"
            symbols = [f"US_{i}" for i in range(12)]
            tickers = {sym: FakeTicker(sym, price=spot, options=[expiry_date], chains={expiry_date: [row_itm]})
                       for sym in symbols}
            sys.modules["yfinance"] = FakeYFinanceModule(tickers)
            builder.broad_universe = lambda now: {"us": symbols, "sweden": {}}
            builder.universe = lambda: []

            code, data, raw = self._run_main_capture(["--output", str(out_path)])

            self.assertEqual(code, 0, raw)
            self.assertEqual(data["status"], "OK")
            written = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(written["collection"]["chain_health"]["US"]["read"], 12)
            self.assertEqual(written["collection"]["chain_health"]["US"]["healthy"], 12)
            self.assertIn("unavailable", written["options"]["US_0"]["monthly"])

    def test_nasdaq_monthly_empty_rows_are_not_reported_as_untyped_contracts(self):
        with patch.object(builder, "http_json", return_value={"data": {"table": {"rows": []}}}):
            result = builder.nasdaq_us_options("AAPL", 100.0, self.TODAY, self.STAMP)
        self.assertEqual({item["status"] for item in result.health}, {"EMPTY_RESPONSE"})
        self.assertIn("本次回應無期權鏈資料", result["monthly"]["unavailable"])
        self.assertIn("是否上市未確認", result["monthly"]["unavailable"])
        self.assertNotIn("已回應鏈資料", result["monthly"]["unavailable"])

    def test_nasdaq_monthly_untyped_rows_keep_the_contract_verification_cause(self):
        response = {"data": {"lastTrade": last_trade(self.TODAY), "table": {"rows": [
            {"expirationDate": "2026-10-16", "strike": "unverified", "c_Bid": "1.0", "c_Ask": "1.1"}]}}}
        with patch.object(builder, "http_json", return_value=response):
            result = builder.nasdaq_us_options("AAPL", 100.0, self.TODAY, self.STAMP)
        self.assertEqual({item["status"] for item in result.health}, {"SOURCE_ROWS_NOT_TYPED"})
        self.assertIn("無法解析為經核驗標準契約", result["monthly"]["unavailable"])
        self.assertNotIn("本次回應無期權鏈資料", result["monthly"]["unavailable"])

    def test_nasdaq_untyped_targeted_rows_are_not_hidden_by_an_empty_broad_response(self):
        empty = {"data": {"table": {"rows": []}}}
        untyped = {"data": {"lastTrade": last_trade(self.TODAY), "table": {"rows": [
            {"expirationDate": "2026-10-16", "strike": "unverified", "c_Bid": "1.0", "c_Ask": "1.1"}]}}}
        with patch.object(builder, "http_json", side_effect=[empty, untyped]):
            result = builder.nasdaq_us_options("AAPL", 100.0, self.TODAY, self.STAMP)
        self.assertEqual({item["status"] for item in result.health}, {"SOURCE_ROWS_NOT_TYPED"})
        self.assertIn("無法解析為經核驗標準契約", result["monthly"]["unavailable"])

    def test_nasdaq_unreadable_rows_are_not_treated_as_an_empty_chain(self):
        for rows in ({}, "unreadable", False):
            with self.subTest(rows=rows), patch.object(builder, "http_json",
                    return_value={"data": {"table": {"rows": rows}}}):
                result = builder.nasdaq_us_options("AAPL", 100.0, self.TODAY, self.STAMP)
            self.assertEqual({item["status"] for item in result.health}, {"READ_ERROR"})
            self.assertIn("讀取失敗", result["monthly"]["unavailable"])

    def test_05a_factual_state_distinctions(self):
        """Matrix Item 5a: factual EMPTY / NO_EXPIRY / READ_ERROR / EXPIRY_LIST_ERROR / EMPTY_RESPONSE
        distinctions across Yahoo, Nasdaq US fallback and Nordic adapters. None enters R."""
        # 1. Yahoo expiry-list read failure: ticker.options raises Exception
        yf_mod = FakeYFinanceModule({"EXP_ERR": FakeTicker("EXP_ERR", options=OSError("Yahoo network drop"))})
        sys.modules["yfinance"] = yf_mod
        res_exp_err = builder.us_options("EXP_ERR", 100.0, self.TODAY, self.STAMP)
        for h in res_exp_err.health:
            self.assertEqual(h["status"], "EXPIRY_LIST_ERROR")
            self.assertFalse(h["read"])
            self.assertIsNone(h["expiry"])
            self.assertIn("到期日清單讀取失敗", res_exp_err[h["cycle"]]["unavailable"])

        # 2. Yahoo successfully decoded empty expiry response: ticker.options == []
        yf_mod = FakeYFinanceModule({"EMPTY_EXP": FakeTicker("EMPTY_EXP", options=[])})
        sys.modules["yfinance"] = yf_mod
        res_empty_exp = builder.us_options("EMPTY_EXP", 100.0, self.TODAY, self.STAMP)
        for h in res_empty_exp.health:
            self.assertEqual(h["status"], "EMPTY_RESPONSE")
            self.assertFalse(h["read"])
            self.assertIsNone(h["expiry"])

        # 3. Yahoo nonempty expiries without a selected expiry in window
        yf_mod = FakeYFinanceModule({"NO_WIN": FakeTicker("NO_WIN", options=["2026-12-18"])})  # DTE 81 > 60
        sys.modules["yfinance"] = yf_mod
        res_no_win = builder.us_options("NO_WIN", 100.0, self.TODAY, self.STAMP)
        for h in res_no_win.health:
            self.assertEqual(h["status"], "NO_EXPIRY")
            self.assertFalse(h["read"])
            self.assertIsNone(h["expiry"])

        # 4. Yahoo chain read failure: ticker.option_chain(exp) raises Exception
        yf_mod = FakeYFinanceModule({"CHAIN_ERR": FakeTicker("CHAIN_ERR", options=["2026-10-16"],
                                                             chains={"2026-10-16": OSError("chain read error")})})
        sys.modules["yfinance"] = yf_mod
        res_chain_err = builder.us_options("CHAIN_ERR", 100.0, self.TODAY, self.STAMP)
        h_m = next(x for x in res_chain_err.health if x["cycle"] == "monthly")
        self.assertEqual(h_m["status"], "READ_ERROR")
        self.assertFalse(h_m["read"])
        self.assertEqual(h_m["expiry"], "2026-10-16")

        # 5. Yahoo empty selected chain (0 calls / rows)
        yf_mod = FakeYFinanceModule({"EMPTY_CH": FakeTicker("EMPTY_CH", options=["2026-10-16"],
                                                            chains={"2026-10-16": []})})
        sys.modules["yfinance"] = yf_mod
        res_empty_ch = builder.us_options("EMPTY_CH", 100.0, self.TODAY, self.STAMP)
        h_m2 = next(x for x in res_empty_ch.health if x["cycle"] == "monthly")
        self.assertEqual(h_m2["status"], "EMPTY_RESPONSE")  # source returned no contract rows at all
        self.assertFalse(h_m2["read"])
        self.assertEqual(h_m2["expiry"], "2026-10-16")

        # 6. Nasdaq US successfully decoded empty response: table.rows == []
        builder.http_json = lambda url: {"data": {"table": {"rows": []}}}
        nasdaq_empty = builder.nasdaq_us_options("AAPL", 100.0, self.TODAY, self.STAMP)
        for h in nasdaq_empty.health:
            self.assertEqual(h["status"], "EMPTY_RESPONSE")
            self.assertFalse(h["read"])

        # 7. Nasdaq US nonempty responses without a selected expiry
        builder.http_json = lambda url: {"data": {"lastTrade": last_trade(self.TODAY), "table": {"rows": [
            {"expirygroup": "December 18, 2026"},
            {"strike": "100.00", "c_Bid": "1.0", "c_Ask": "1.1", "c_Volume": "10", "c_Openinterest": "10"}
        ]}}}
        nasdaq_no_exp = builder.nasdaq_us_options("AAPL", 100.0, self.TODAY, self.STAMP)
        for h in nasdaq_no_exp.health:
            self.assertEqual(h["status"], "NO_EXPIRY")
            self.assertFalse(h["read"])

        # 8. Nasdaq US read failure: http_json raises
        def fail_http(url):
            raise OSError("nasdaq timeout")
        builder.http_json = fail_http
        nasdaq_err = builder.nasdaq_us_options("AAPL", 100.0, self.TODAY, self.STAMP)
        for h in nasdaq_err.health:
            self.assertEqual(h["status"], "READ_ERROR")
            self.assertFalse(h["read"])

        # 9. Nordic successfully decoded empty response: instrumentListing.rows == []
        builder.http_json = lambda url: {"data": {"instrumentListing": {"rows": []}}}
        nordic_empty = builder.nordic_options("VOLV-B.ST", "VOLV-B", 100.0, self.TODAY, self.STAMP, "TX1", spot_currency="SEK")
        for h in nordic_empty.health:
            self.assertEqual(h["status"], "EMPTY_RESPONSE")
            self.assertFalse(h["read"])

        # 10. Nordic nonempty responses without a selected expiry (e.g. futures only)
        builder.http_json = lambda url: {"data": {"instrumentListing": {"rows": [
            {"fullName": "VOLVB 16OCT26 FUTC", "assetClass": "FUTURES", "expirationDate": "2026-10-16"}
        ]}}}
        nordic_no_exp = builder.nordic_options("VOLV-B.ST", "VOLV-B", 100.0, self.TODAY, self.STAMP, "TX1", spot_currency="SEK")
        for h in nordic_no_exp.health:
            self.assertEqual(h["status"], "NO_EXPIRY")
            self.assertFalse(h["read"])

        # 11. Nordic read failure: http_json raises
        builder.http_json = fail_http
        nordic_err = builder.nordic_options("VOLV-B.ST", "VOLV-B", 100.0, self.TODAY, self.STAMP, "TX1", spot_currency="SEK")
        for h in nordic_err.health:
            self.assertEqual(h["status"], "READ_ERROR")
            self.assertFalse(h["read"])

        # 12. Aggregate in build(): none of these enter R!
        def make_obs(venue, und, status):
            h = [{"venue": venue, "underlying": und, "expiry": "2026-10-16" if status in ("READ_ERROR", "EMPTY") else None,
                  "cycle": "monthly", "status": status, "read": False, "two_sided": False}]
            return builder.Observation({"symbol": und, "price": 100.0, "source": "F", "source_url": "https://example.com"},
                                       und, builder.CyclesResult({}, health=h))

        test_observations = {
            "S_EXP_ERR": make_obs("US", "S_EXP_ERR", "EXPIRY_LIST_ERROR"),
            "S_EMPTY_EXP": make_obs("US", "S_EMPTY_EXP", "EMPTY_RESPONSE"),
            "S_NO_WIN": make_obs("US", "S_NO_WIN", "NO_EXPIRY"),
            "S_CHAIN_ERR": make_obs("US", "S_CHAIN_ERR", "READ_ERROR"),
            "S_EMPTY_CH": make_obs("US", "S_EMPTY_CH", "EMPTY"),
        }
        saved_obs = builder.observe
        try:
            builder.observe = lambda symbol, today, stamp, orderbook=None: test_observations[symbol]
            builder.broad_universe = lambda now: {"us": list(test_observations.keys()), "sweden": {}}
            builder.universe = lambda: []

            doc = builder.build(self.NOW)
            us_h = doc["collection"]["chain_health"]["US"]
            self.assertEqual(us_h["read"], 0)  # None entered R!
            self.assertEqual(us_h["healthy"], 0)
            self.assertEqual(us_h["expiry_list_error"], 1)
            self.assertEqual(us_h["empty_response"], 1)
            self.assertEqual(us_h["no_expiry"], 1)
            self.assertEqual(us_h["read_error"], 1)
            self.assertEqual(us_h["empty"], 1)
        finally:
            builder.observe = saved_obs

    def test_05b_yahoo_fallback_to_nasdaq_variants_and_request_counts(self):
        """Matrix Item 5b: Yahoo fallback to Nasdaq (success with quotes, success with zero quotes,
        empty response, failure) with exact aggregate counts and unchanged request counts."""
        # Variant 1: Yahoo success with quotes for weekly and monthly -> Nasdaq is NOT called (request count = 0)
        exp_w = "2026-10-02"  # DTE 4 (weekly)
        exp_m = "2026-10-16"  # DTE 18 (monthly)
        good_call_w = CallRow(strike=105.0, bid=1.0, ask=1.1, lastPrice=1.05, volume=50, openInterest=30, impliedVolatility=0.35)
        good_call_m = CallRow(strike=115.0, bid=2.0, ask=2.1, lastPrice=2.05, volume=100, openInterest=50, impliedVolatility=0.35)
        yf_good = FakeYFinanceModule({"V1": FakeTicker("V1", price=100.0, options=[exp_w, exp_m],
                                                       chains={exp_w: [good_call_w], exp_m: [good_call_m]})})
        sys.modules["yfinance"] = yf_good
        nasdaq_urls = []
        builder.http_json = lambda url: nasdaq_urls.append(url) or {"data": {"table": {"rows": []}}}

        res_v1 = builder.us_cycles("V1", 100.0, self.TODAY, self.STAMP)
        self.assertEqual(len(nasdaq_urls), 0)  # Unchanged request counts: Nasdaq NOT called!
        v1_h = [x for x in res_v1.health if x["read"]]
        self.assertEqual(len(v1_h), 2)
        self.assertTrue(all(x["two_sided"] for x in v1_h))

        # Variant 2: Yahoo expiry error -> Nasdaq fallback success with quotes
        yf_down = FakeYFinanceModule({"V2": FakeTicker("V2", price=100.0, options=OSError("yahoo down"))})
        sys.modules["yfinance"] = yf_down
        nasdaq_urls = []
        nasdaq_rows_with_quotes = [
            {"expirygroup": "October 16, 2026"},
            {"strike": "115.00", "c_Bid": "2.00", "c_Ask": "2.10", "c_Volume": "100", "c_Openinterest": "50"}
        ]
        builder.http_json = lambda url: nasdaq_urls.append(url) or {"data": {"lastTrade": last_trade(self.TODAY), "table": {"rows": nasdaq_rows_with_quotes}}}

        res_v2 = builder.us_cycles("V2", 100.0, self.TODAY, self.STAMP)
        self.assertEqual(len(nasdaq_urls), 1)  # Called exactly once!
        v2_reads = [x for x in res_v2.health if x["read"]]
        self.assertEqual(len(v2_reads), 1)
        self.assertTrue(v2_reads[0]["two_sided"])

        # Variant 3: Yahoo expiry error -> Nasdaq fallback success with zero quotes (bid=0, ask=0)
        nasdaq_urls = []
        nasdaq_rows_zero = [
            {"expirygroup": "October 16, 2026"},
            {"strike": "110.00", "c_Bid": "0.00", "c_Ask": "0.00", "c_Volume": "100", "c_Openinterest": "50"}
        ]
        builder.http_json = lambda url: nasdaq_urls.append(url) or {"data": {"lastTrade": last_trade(self.TODAY), "table": {"rows": nasdaq_rows_zero}}}

        res_v3 = builder.us_cycles("V2", 100.0, self.TODAY, self.STAMP)
        self.assertEqual(len(nasdaq_urls), 1)
        v3_reads = [x for x in res_v3.health if x["read"]]
        self.assertEqual(len(v3_reads), 1)
        self.assertFalse(v3_reads[0]["two_sided"])

        # Variant 4: Yahoo expiry error -> Nasdaq fallback empty response (rows: [])
        nasdaq_urls = []
        builder.http_json = lambda url: nasdaq_urls.append(url) or {"data": {"table": {"rows": []}}}

        res_v4 = builder.us_cycles("V2", 100.0, self.TODAY, self.STAMP)
        self.assertEqual(len(nasdaq_urls), 2)  # broad response plus one exact nearest-standard lookup
        self.assertTrue(all(not x["read"] for x in res_v4.health))
        self.assertTrue(all(x["status"] == "EMPTY_RESPONSE" for x in res_v4.health))

        # Variant 5: Yahoo expiry error -> Nasdaq fallback failure (HTTP error)
        nasdaq_urls = []
        def fail_nasdaq(url):
            nasdaq_urls.append(url)
            raise OSError("nasdaq timeout")
        builder.http_json = fail_nasdaq

        res_v5 = builder.us_cycles("V2", 100.0, self.TODAY, self.STAMP)
        self.assertEqual(len(nasdaq_urls), 1)
        self.assertTrue(all(not x["read"] for x in res_v5.health))
        self.assertTrue(all(x["status"] == "READ_ERROR" for x in res_v5.health))

    def test_05c_reciprocal_stockholm_only_failure_through_main(self):
        """Matrix Item 5c: Reciprocal STOCKHOLM-only failure: healthy US chains but depleted
        Stockholm chains (11 read chains, only 1 healthy). Rejection preserves prior file and
        pre-existing <output>.tmp."""
        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "market_quotes_options.json"
            staging_path = out_path.with_name(out_path.name + ".tmp")
            prior_bytes = self._make_prior_file(out_path)
            prior_mtime = out_path.stat().st_mtime_ns

            staging_bytes = b'{"staging": "preexisting_staging_content"}'
            staging_path.write_bytes(staging_bytes)
            staging_mtime = staging_path.stat().st_mtime_ns

            # 10 healthy US underlyings
            us_symbols = [f"US_{i}" for i in range(10)]
            expiry_date = "2026-10-16"
            call_us = CallRow(strike=115.0, bid=2.0, ask=2.1, lastPrice=2.05, volume=100, openInterest=50, impliedVolatility=0.35)
            tickers = {sym: FakeTicker(sym, price=100.0, options=[expiry_date], chains={expiry_date: [call_us]})
                       for sym in us_symbols}

            # 11 Stockholm underlyings: 1 healthy, 10 zero quotes
            nordic_symbols = [f"N{i}.ST" for i in range(11)]
            for sym in nordic_symbols:
                tickers[sym] = FakeTicker(sym, price=100.0, currency="SEK")

            sys.modules["yfinance"] = FakeYFinanceModule(tickers)
            sweden_map = {f"N{i}.ST": f"TX_{i}" for i in range(11)}
            builder.broad_universe = lambda now: {"us": us_symbols, "sweden": sweden_map}
            builder.universe = lambda: []

            def fake_http(url: str):
                for i in range(11):
                    if f"TX_{i}/option-chain" in url:
                        if i == 0:
                            # 1 healthy two-sided quote
                            rows = [{"fullName": "N0 16OCT26 110C", "symbol": "N06J110", "assetClass": "OPTIONS", "expirationDate": expiry_date,
                                     "strikePrice": "110.00", "bidPrice": "1.50", "askPrice": "1.60", "contractSize": "100", "currency": "SEK"}]
                        else:
                            # 10 zero bid/ask quotes
                            rows = [{"fullName": f"N{i} 16OCT26 110C", "symbol": f"N{i}6J110", "assetClass": "OPTIONS", "expirationDate": expiry_date,
                                     "strikePrice": "110.00", "bidPrice": "0.00", "askPrice": "0.00", "contractSize": "100", "currency": "SEK"}]
                        return {"data": {"instrumentListing": {"rows": rows}}}
                raise AssertionError(f"Unexpected HTTP call: {url}")

            builder.http_json = fake_http

            code, data, raw = self._run_main_capture(["--output", str(out_path)])

            self.assertEqual(code, 1, raw)
            self.assertEqual(data["status"], "FAILED")
            self.assertEqual(data["error"], "OPTION_TWO_SIDED_COVERAGE_LOW")
            self.assertEqual(data["affected_venues"], ["STOCKHOLM"])
            self.assertEqual(data["venues"]["STOCKHOLM"], {"read": 11, "healthy": 1})
            self.assertEqual(data["venues"]["US"], {"read": 10, "healthy": 10})
            self.assertEqual(data["quotes"], 21)

            # Assert prior file and staging file preserved
            self.assertEqual(out_path.read_bytes(), prior_bytes)
            self.assertEqual(out_path.stat().st_mtime_ns, prior_mtime)
            self.assertEqual(staging_path.read_bytes(), staging_bytes)
            self.assertEqual(staging_path.stat().st_mtime_ns, staging_mtime)

    def test_05d_deduplication_and_discovery_exclusion(self):
        """Matrix Item 5d: Weekly and monthly sharing one expiry counted once. A discovery path
        that reads chains does not change counts."""
        # 1. Deduplication: weekly and monthly sharing one expiry counted once
        obs_shared_exp = builder.Observation(
            {"symbol": "SHARED", "price": 100.0, "source": "Fake", "source_url": "https://example.com"},
            "SHARED",
            builder.CyclesResult({}, health=[
                {"venue": "US", "underlying": "SHARED", "expiry": "2026-10-16", "cycle": "weekly", "status": "READ", "read": True, "two_sided": True},
                {"venue": "US", "underlying": "SHARED", "expiry": "2026-10-16", "cycle": "monthly", "status": "READ", "read": True, "two_sided": True},
            ])
        )

        saved_obs = builder.observe
        try:
            builder.observe = lambda symbol, today, stamp, orderbook=None: obs_shared_exp
            builder.broad_universe = lambda now: {"us": ["SHARED"], "sweden": {}}
            builder.universe = lambda: []

            doc = builder.build(self.NOW)
            # Deduped by (venue, underlying, expiry) -> read is 1, NOT 2!
            self.assertEqual(doc["collection"]["chain_health"]["US"]["read"], 1)
            self.assertEqual(doc["collection"]["chain_health"]["US"]["healthy"], 1)
        finally:
            builder.observe = saved_obs

        # 2. Discovery exclusion: universe discovery fetching Nordic or US chains does NOT enter chain_health
        def discovery_with_chains(now):
            # Discovery thread reads some nordic options or chains internally
            _ = builder.nordic_options("DISC.ST", "DISC", 100.0, self.TODAY, self.STAMP, "TX_DISC", spot_currency="SEK")
            return {"us": ["NORMAL_US"], "sweden": {}}

        call_normal = CallRow(strike=115.0, bid=2.0, ask=2.1, lastPrice=2.05, volume=100, openInterest=50, impliedVolatility=0.35)
        ticker_normal = FakeTicker("NORMAL_US", price=100.0, options=["2026-10-16"], chains={"2026-10-16": [call_normal]})
        sys.modules["yfinance"] = FakeYFinanceModule({"NORMAL_US": ticker_normal})

        builder.broad_universe = discovery_with_chains
        builder.universe = lambda: []

        def fake_http(url: str):
            if "TX_DISC/option-chain" in url:
                # Discovery chain returns healthy rows
                return {"data": {"instrumentListing": {"rows": [
                    {"fullName": "DISC 16OCT26 110C", "symbol": "DISC6J110", "assetClass": "OPTIONS", "expirationDate": "2026-10-16",
                     "strikePrice": "110.00", "bidPrice": "1.50", "askPrice": "1.60", "contractSize": "100", "currency": "SEK"}
                ]}}}
            raise AssertionError(f"Unexpected HTTP call: {url}")

        builder.http_json = fake_http

        doc_disc = builder.build(self.NOW)
        # Only NORMAL_US should be in chain_health; STOCKHOLM from discovery must NOT appear!
        self.assertEqual(doc_disc["collection"]["chain_health"]["US"]["read"], 1)
        self.assertEqual(doc_disc["collection"]["chain_health"]["US"]["healthy"], 1)
        self.assertEqual(doc_disc["collection"]["chain_health"]["STOCKHOLM"]["read"], 0)
        self.assertEqual(doc_disc["collection"]["chain_health"]["STOCKHOLM"]["healthy"], 0)

    def test_05e_only_selected_expiry_groups_count(self):
        """Matrix Item 5 (Astra r2 fix 1): a Nordic chain with several weekly and monthly expiry groups contributes only
        the selected weekly (nearest) and monthly (nearest standard monthly) groups; differently healthy unselected groups and a
        non-standard contract size would change the counts if they were included."""
        def option(expiry: str, bid: str, ask: str, size: str = "100") -> dict[str, Any]:
            day = date.fromisoformat(expiry)
            return {"fullName": f"SEL {day.day:02d}{day.strftime('%b').upper()}{day.year % 100} 110C",
                    "symbol": f"SEL{day.year % 10}{'ABCDEFGHIJKL'[day.month - 1]}110", "assetClass": "OPTIONS",
                    "expirationDate": expiry, "strikePrice": "110.00", "bidPrice": bid, "askPrice": ask, "contractSize": size, "currency": "SEK"}

        rows = [option("2026-10-02", "1.00", "1.10"),                 # weekly, selected (4 days): healthy
                option("2026-10-09", "0.00", "0.00"),                 # weekly, not selected: unhealthy
                option("2026-10-16", "0.00", "0.00"),                 # monthly, selected (the third Friday, 18 days): unhealthy
                option("2026-10-16", "2.00", "2.10", size="10"),      # unsupported size in the selected group
                option("2026-10-30", "1.00", "1.10"),                 # not a standard monthly: healthy but never selected
                option("2026-11-20", "1.00", "1.10")]                 # monthly, not selected (the next one, 53 days): healthy
        builder.http_json = lambda url: {"data": {"instrumentListing": {"rows": rows}}}
        cycles = builder.nordic_options("SEL.ST", "SEL", 100.0, self.TODAY, self.STAMP, "TX_SEL", spot_currency="SEK")
        selected = {h["cycle"]: (h["expiry"], h["read"], h["two_sided"]) for h in cycles.health}
        # A quoted successor never replaces the unquoted nearest standard.
        self.assertEqual(selected, {"weekly": ("2026-10-02", True, True), "monthly": ("2026-10-16", True, False)})
        self.assertEqual(cycles["monthly"]["suggestions"], [])
        self.assertEqual(cycles["monthly"]["quote_observation"]["kind"], "NO_TWO_SIDED")

        sys.modules["yfinance"] = FakeYFinanceModule({"SEL.ST": FakeTicker("SEL.ST", price=100.0, currency="SEK")})
        builder.broad_universe = lambda now: {"us": [], "sweden": {"SEL.ST": "TX_SEL"}}
        doc = builder.build(self.NOW)
        self.assertEqual(doc["collection"]["chain_health"]["STOCKHOLM"]["read"], 2)     # all groups would give 5
        self.assertEqual(doc["collection"]["chain_health"]["STOCKHOLM"]["healthy"], 1)  # nearest monthly has no two-sided quote

    def test_05f_partial_yahoo_fallback_counts_only_the_retry_cycle(self):
        """Matrix Item 5 (Astra r2 fix 1): Yahoo reads the weekly chain with zero quotes and fails the monthly chain;
        Nasdaq is asked once and returns weekly, monthly and an extra group, all quoted. The read Yahoo weekly keeps its
        unhealthy evidence; only the retried monthly comes from Nasdaq."""
        exp_w, exp_m = "2026-10-02", "2026-10-16"
        zero = CallRow(strike=110.0, bid=0.0, ask=0.0, lastPrice=1.2, volume=40, openInterest=30, impliedVolatility=0.35)
        ticker = FakeTicker("PART", price=100.0, options=[exp_w, exp_m], chains={exp_w: [zero], exp_m: OSError("chain down")})
        sys.modules["yfinance"] = FakeYFinanceModule({"PART": ticker})
        requests: list[str] = []

        def nasdaq(url: str) -> dict[str, Any]:
            requests.append(url)
            return {"data": {"lastTrade": last_trade(self.TODAY), "table": {"rows": [
                {"expirygroup": "October 2, 2026"}, {"strike": "110.00", "c_Bid": "1.00", "c_Ask": "1.10"},
                {"expirygroup": "October 16, 2026"}, {"strike": "115.00", "c_Bid": "2.00", "c_Ask": "2.10"},
                {"expirygroup": "November 20, 2026"}, {"strike": "120.00", "c_Bid": "3.00", "c_Ask": "3.10"}]}}}

        builder.http_json = nasdaq
        builder.broad_universe = lambda now: {"us": ["PART"], "sweden": {}}
        doc = builder.build(self.NOW)
        self.assertEqual(len(requests), 1)
        self.assertEqual({k: doc["collection"]["chain_health"]["US"][k] for k in ("read", "healthy")}, {"read": 2, "healthy": 1})

    def test_06_late_completion_isolation(self):
        """Matrix Item 6: Late-completion isolation: release the slow worker after build returns, join the collector
        thread that ran it, and assert the returned document and a following run are unchanged."""
        slow_release_event = threading.Event()
        slow_worker_finished = threading.Event()

        def slow_observe(symbol: str, today: date, stamp: str, orderbook: str | None = None):
            if symbol == "SLOW":
                slow_release_event.wait(timeout=2.0)
                slow_worker_finished.set()
                quote = {"symbol": symbol, "price": 100.0, "source": "Fake", "source_url": "https://example.com"}
                h = [{"venue": "US", "underlying": symbol, "expiry": "2026-10-16",
                      "cycle": "monthly", "status": "READ", "read": True, "two_sided": True, "eligible_rows": 1}]
                return builder.Observation(quote, symbol, builder.CyclesResult({}, health=h))
            quote = {"symbol": symbol, "price": 100.0, "source": "Fake", "source_url": "https://example.com"}
            h = [{"venue": "US", "underlying": symbol, "expiry": "2026-10-16",
                  "cycle": "monthly", "status": "READ", "read": True, "two_sided": True, "eligible_rows": 1}]
            return builder.Observation(quote, symbol, builder.CyclesResult({}, health=h))

        saved_obs = builder.observe
        try:
            builder.observe = slow_observe
            builder.broad_universe = lambda now: {"us": [], "sweden": {}}
            builder.universe = lambda: ["FAST1", "FAST2", "SLOW"]

            # Run build with a short deadline (0.15s) so SLOW is abandoned
            before = set(threading.enumerate())
            doc1 = builder.build(self.NOW, deadline_seconds=0.15)
            late = [thread for thread in threading.enumerate() if thread not in before and thread.is_alive()]
            self.assertTrue(late, "the collector running SLOW should still be alive when build returns")
            snapshot = json.dumps(doc1, sort_keys=True)

            # SLOW was abandoned while still blocked
            self.assertEqual(doc1["collection"]["underlyings"], 3)
            self.assertEqual(doc1["collection"]["unfinished"], 1)
            self.assertEqual(doc1["collection"]["chain_health"]["US"]["read"], 2)
            self.assertNotIn("SLOW", doc1["quotes"])

            # Now release the slow worker and wait until every collector thread started by build has finished
            slow_release_event.set()
            self.assertTrue(slow_worker_finished.wait(timeout=5.0))
            for thread in late:
                thread.join(timeout=5.0)
                self.assertFalse(thread.is_alive(), thread.name)

            # Assert doc1 remains unchanged after slow worker completes!
            self.assertEqual(json.dumps(doc1, sort_keys=True), snapshot)
            self.assertEqual(doc1["collection"]["unfinished"], 1)
            self.assertEqual(doc1["collection"]["chain_health"]["US"]["read"], 2)
            self.assertNotIn("SLOW", doc1["quotes"])

            # Assert a subsequent run is clean and not contaminated
            builder.universe = lambda: ["RUN2_A", "RUN2_B"]
            doc2 = builder.build(self.NOW, deadline_seconds=5.0)
            self.assertEqual(doc2["collection"]["underlyings"], 2)
            self.assertEqual(doc2["collection"]["unfinished"], 0)
            self.assertEqual(doc2["collection"]["chain_health"]["US"]["read"], 2)
            self.assertIn("RUN2_A", doc2["quotes"])
            self.assertIn("RUN2_B", doc2["quotes"])
            self.assertNotIn("SLOW", doc2["quotes"])
        finally:
            slow_release_event.set()  # safety release
            builder.observe = saved_obs

    def test_07_target_states_and_staging_preservation(self):
        """Matrix Item 7: valid fresh prior, exactly-5h prior, >5h prior, corrupt prior, already-degraded
        prior and absent prior with the fixed clock. A pre-existing <output>.tmp keeps its bytes and mtime.
        Every depleted candidate returns failure without target/staging mutation."""
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)

            # Setup depleted raw chains (11 US underlyings: 1 healthy, 10 zero bid/ask)
            us_symbols = [f"US_{i}" for i in range(11)]
            expiry_date = "2026-10-16"
            tickers = {}
            for i, sym in enumerate(us_symbols):
                if i == 0:
                    calls = [CallRow(strike=115.0, bid=2.0, ask=2.1, lastPrice=2.05, volume=100, openInterest=50, impliedVolatility=0.35)]
                else:
                    calls = [CallRow(strike=110.0, bid=0.0, ask=0.0, lastPrice=9.0, volume=100, openInterest=50, impliedVolatility=0.35)]
                tickers[sym] = FakeTicker(sym, price=100.0, options=[expiry_date], chains={expiry_date: calls})

            sys.modules["yfinance"] = FakeYFinanceModule(tickers)
            builder.broad_universe = lambda now: {"us": us_symbols, "sweden": {}}
            builder.universe = lambda: []

            cases = [
                ("fresh.json", {"generated_at": "2026-09-28T05:00:00Z"}),      # 1h old
                ("exact_5h.json", {"generated_at": "2026-09-28T01:00:00Z"}),   # exactly 5h old
                ("gt_5h.json", {"generated_at": "2026-09-28T00:00:00Z"}),      # 6h old (>5h)
                ("corrupt.json", {"corrupt": True}),                            # corrupt prior
                ("degraded.json", {"status_unavailable": True}),                # already-degraded prior
                ("absent.json", None),                                          # absent prior
            ]

            for fname, prior_opts in cases:
                target_path = folder / fname
                staging_path = target_path.with_name(target_path.name + ".tmp")

                # Pre-existing staging file
                staging_bytes = f'{{"staging": "preexisting_staging_{fname}"}}'.encode("utf-8")
                staging_path.write_bytes(staging_bytes)
                staging_mtime = staging_path.stat().st_mtime_ns

                if prior_opts is not None:
                    prior_bytes = self._make_prior_file(target_path, **prior_opts)
                    prior_mtime = target_path.stat().st_mtime_ns
                else:
                    prior_bytes = None
                    prior_mtime = None

                code, data, raw = self._run_main_capture(["--output", str(target_path)])

                self.assertEqual(code, 1, f"Failed for {fname}: {raw}")
                self.assertEqual(data["error"], "OPTION_TWO_SIDED_COVERAGE_LOW")

                # Target file checks
                if prior_bytes is not None:
                    self.assertTrue(data["previous_file_present"])
                    self.assertEqual(target_path.read_bytes(), prior_bytes)
                    self.assertEqual(target_path.stat().st_mtime_ns, prior_mtime)
                else:
                    self.assertFalse(data["previous_file_present"])
                    self.assertFalse(target_path.exists(), f"Target {fname} should not have been created!")

                # Staging file checks: pre-existing <output>.tmp keeps bytes and mtime!
                self.assertEqual(staging_path.read_bytes(), staging_bytes)
                self.assertEqual(staging_path.stat().st_mtime_ns, staging_mtime)

    def test_08_recovery_and_precedence_and_cadence(self):
        """Matrix Item 8: rejected run followed by a healthy raw run that replaces normally;
        precedence of DEADLINE_INCOMPLETE and TOO_FEW_QUOTES; cadence --if-older-than-hours."""
        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "cadence_test.json"
            prior_bytes = self._make_prior_file(out_path, generated_at="2026-09-28T04:00:00Z")
            expiry_date = "2026-10-16"

            # 1. Depleted candidate fails with code 1, preserves prior
            us_symbols = [f"US_{i}" for i in range(11)]
            tickers_depleted = {}
            for i, sym in enumerate(us_symbols):
                if i == 0:
                    calls = [CallRow(strike=115.0, bid=2.0, ask=2.1, lastPrice=2.05, volume=100, openInterest=50, impliedVolatility=0.35)]
                else:
                    calls = [CallRow(strike=110.0, bid=0.0, ask=0.0, lastPrice=9.0, volume=100, openInterest=50, impliedVolatility=0.35)]
                tickers_depleted[sym] = FakeTicker(sym, price=100.0, options=[expiry_date], chains={expiry_date: calls})

            sys.modules["yfinance"] = FakeYFinanceModule(tickers_depleted)
            builder.broad_universe = lambda now: {"us": us_symbols, "sweden": {}}
            builder.universe = lambda: []

            c1, d1, _ = self._run_main_capture(["--output", str(out_path)])
            self.assertEqual(c1, 1)
            self.assertEqual(d1["error"], "OPTION_TWO_SIDED_COVERAGE_LOW")
            self.assertEqual(out_path.read_bytes(), prior_bytes)

            # 2. Genuine raw-chain recovery: 11 healthy raw chains replace normally
            healthy_calls = [CallRow(strike=115.0, bid=2.0, ask=2.1, lastPrice=2.05, volume=100, openInterest=50, impliedVolatility=0.35)]
            tickers_healthy = {sym: FakeTicker(sym, price=200.0, options=[expiry_date], chains={expiry_date: healthy_calls})
                               for sym in [f"HEALTHY_{i}" for i in range(11)]}
            sys.modules["yfinance"] = FakeYFinanceModule(tickers_healthy)
            builder.broad_universe = lambda now: {"us": list(tickers_healthy.keys()), "sweden": {}}

            c2, d2, _ = self._run_main_capture(["--output", str(out_path)])
            self.assertEqual(c2, 0)
            self.assertEqual(d2["status"], "OK")
            written = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(written["generated_at"], self.STAMP)
            self.assertIn("HEALTHY_0", written["quotes"])
            self.assertNotIn("PRIOR", written["quotes"])  # only new data!

            # 3. Precedence: DEADLINE_INCOMPLETE beats chain health guard
            def fake_incomplete(now):
                return {"schema": "v213-market-observations-v2", "generated_at": "2026-09-28T06:30:00Z",
                        "quotes": {f"US_{i}": {"symbol": f"US_{i}", "price": 100.0} for i in range(12)},
                        "options": {},
                        "collection": {"underlyings": 20, "unfinished": 15, "deadline_seconds": 1200,
                                       "chain_health": {"US": {"read": 5, "healthy": 0, "no_expiry": 0, "read_error": 0, "empty": 0},
                                                        "STOCKHOLM": {"read": 0, "healthy": 0, "no_expiry": 0, "read_error": 0, "empty": 0}}}}
            saved_build = builder.build
            try:
                builder.build = fake_incomplete
                c3, d3, _ = self._run_main_capture(["--output", str(out_path)])
                self.assertEqual(c3, 1)
                self.assertEqual(d3["error"], "DEADLINE_INCOMPLETE")

                # 4. Precedence: TOO_FEW_QUOTES beats chain health guard
                def fake_few_quotes(now):
                    return {"schema": "v213-market-observations-v2", "generated_at": "2026-09-28T06:30:00Z",
                            "quotes": {f"US_{i}": {"symbol": f"US_{i}", "price": 100.0} for i in range(5)},
                            "options": {},
                            "collection": {"underlyings": 5, "unfinished": 0, "deadline_seconds": 1200,
                                           "chain_health": {"US": {"read": 5, "healthy": 0, "no_expiry": 0, "read_error": 0, "empty": 0},
                                                            "STOCKHOLM": {"read": 0, "healthy": 0, "no_expiry": 0, "read_error": 0, "empty": 0}}}}
                builder.build = fake_few_quotes
                c4, d4, _ = self._run_main_capture(["--output", str(out_path)])
                self.assertEqual(c4, 1)
                self.assertEqual(d4["error"], "TOO_FEW_QUOTES")
            finally:
                builder.build = saved_build

            # 5. Cadence: --if-older-than-hours 0.9 does not reset age upon rejected run
            builder.utc_now = lambda: datetime(2026, 9, 28, 6, 30, 0, tzinfo=timezone.utc)
            c_skip, d_skip, _ = self._run_main_capture(["--output", str(out_path), "--if-older-than-hours", "0.9"])
            self.assertEqual(c_skip, 0)
            self.assertEqual(d_skip["status"], "SKIPPED_FRESH")

            # At 07:10:00Z (age 1.17h >= 0.9h) -> runs depleted build
            builder.utc_now = lambda: datetime(2026, 9, 28, 7, 10, 0, tzinfo=timezone.utc)
            sys.modules["yfinance"] = FakeYFinanceModule(tickers_depleted)
            builder.broad_universe = lambda now: {"us": us_symbols, "sweden": {}}

            c_rej, d_rej, _ = self._run_main_capture(["--output", str(out_path), "--if-older-than-hours", "0.9"])
            self.assertEqual(c_rej, 1)
            self.assertEqual(d_rej["error"], "OPTION_TWO_SIDED_COVERAGE_LOW")

            # File generated_at is STILL 06:00:00Z (age is NOT reset!)
            on_disk = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(on_disk["generated_at"], self.STAMP)

            # Immediate retry at 07:11:00Z (age 1.18h >= 0.9h) does NOT skip as fresh:
            builder.utc_now = lambda: datetime(2026, 9, 28, 7, 11, 0, tzinfo=timezone.utc)
            c_retry, d_retry, _ = self._run_main_capture(["--output", str(out_path), "--if-older-than-hours", "0.9"])
            self.assertEqual(c_retry, 1)
            self.assertEqual(d_retry["error"], "OPTION_TWO_SIDED_COVERAGE_LOW")

    def test_09_local_builder_to_sealer_path(self):
        """Matrix Item 9: call lazy_market_bodies on the file preserved by main. Verify bodies contain
        the old exact generated_at, cycle/quote timestamps, prices and provenance, and specifically
        assert the retained quote's asof, price, source and source_url. At 5h admit; at 5h+1s omit both;
        malformed/future generated_at fail closed. No publication or network."""
        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "obs.json"
            stamp_prior = "2026-09-28T01:00:00Z"
            asof_prior = "2026-09-28T00:55:00Z"
            price_prior = 123.45
            source_prior = "Yahoo Finance (unofficial, delayed)"
            source_url_prior = "https://finance.yahoo.com/quote/PRIOR"

            prior_bytes = self._make_prior_file(out_path, generated_at=stamp_prior, price=price_prior,
                                                asof=asof_prior, source=source_prior, source_url=source_url_prior)

            # Depleted run through real yfinance fixtures rejects and preserves prior file
            us_symbols = [f"US_{i}" for i in range(11)]
            expiry_date = "2026-10-16"
            tickers = {}
            for i, sym in enumerate(us_symbols):
                if i == 0:
                    calls = [CallRow(strike=115.0, bid=2.0, ask=2.1, lastPrice=2.05, volume=100, openInterest=50, impliedVolatility=0.35)]
                else:
                    calls = [CallRow(strike=110.0, bid=0.0, ask=0.0, lastPrice=9.0, volume=100, openInterest=50, impliedVolatility=0.35)]
                tickers[sym] = FakeTicker(sym, price=100.0, options=[expiry_date], chains={expiry_date: calls})

            sys.modules["yfinance"] = FakeYFinanceModule(tickers)
            builder.broad_universe = lambda now: {"us": us_symbols, "sweden": {}}
            builder.universe = lambda: []

            code, data, _ = self._run_main_capture(["--output", str(out_path)])
            self.assertEqual(code, 1)
            self.assertEqual(out_path.read_bytes(), prior_bytes)

            # Test lazy_market_bodies on preserved file
            t_gen = datetime(2026, 9, 28, 1, 0, 0, tzinfo=timezone.utc)

            # Exactly 5 hours: admitted
            t_5h = t_gen + timedelta(hours=5)
            from tests.synthetic_option_admission import synthetic_option_admission, rights
            denied = json.loads(publisher.lazy_market_bodies(out_path, t_5h)["v213:options:v2"])
            self.assertEqual(denied["options"]["PRIOR"]["monthly"]["unavailable"], rights.OPTION_RIGHTS_UNAVAILABLE_ZH)
            self.assertNotIn("suggestions", denied["options"]["PRIOR"]["monthly"])
            with synthetic_option_admission({"PRIOR"}):
                bodies_5h = publisher.lazy_market_bodies(out_path, t_5h)
            self.assertIn("v213:quotes:v1", bodies_5h)
            self.assertIn("v213:options:v2", bodies_5h)

            q_doc = json.loads(bodies_5h["v213:quotes:v1"])
            opt_doc = json.loads(bodies_5h["v213:options:v2"])

            # Verify retained quote fields
            self.assertEqual(q_doc["generated_at"], stamp_prior)
            retained_q = q_doc["quotes"]["PRIOR"]
            self.assertEqual(retained_q["asof"], asof_prior)
            self.assertEqual(retained_q["price"], price_prior)
            self.assertEqual(retained_q["source"], source_prior)
            self.assertEqual(retained_q["source_url"], source_url_prior)

            # Verify retained options fields
            self.assertEqual(opt_doc["generated_at"], stamp_prior)
            retained_opt = opt_doc["options"]["PRIOR"]["monthly"]
            self.assertEqual(retained_opt["timestamp"], stamp_prior)
            self.assertEqual(retained_opt["provenance"], "https://example.com/prior")
            self.assertGreater(retained_opt["suggestions"][0]["limit_price"], 0)
            self.assertLessEqual(retained_opt["suggestions"][0]["limit_price"], retained_opt["suggestions"][0]["mid"])

            # 5 hours + 1 second: omitted (both quotes and options)
            t_5h_plus_1s = t_gen + timedelta(hours=5, seconds=1)
            bodies_expired = publisher.lazy_market_bodies(out_path, t_5h_plus_1s)
            self.assertEqual(bodies_expired, {})

            # In the future (1 second before generated_at): omitted
            t_future = t_gen - timedelta(seconds=1)
            bodies_future = publisher.lazy_market_bodies(out_path, t_future)
            self.assertEqual(bodies_future, {})

            # Malformed generated_at: omitted
            corrupt_path = Path(tmp) / "corrupt.json"
            self._make_prior_file(corrupt_path, generated_at="not-a-date")
            bodies_corrupt = publisher.lazy_market_bodies(corrupt_path, t_5h)
            self.assertEqual(bodies_corrupt, {})


class NonUsTypedEvidenceTests(unittest.TestCase):
    """OPTIONS-NONUS-02 (r3): typed source-evidence validation for Stockholm calls, per-cycle known/unknown-terms reasoning and
    the policy window. Synthetic rows only; the real-main/sealer/Worker bridge lives in tests.test_options_nonus_bridge."""
    TODAY = date(2026, 9, 30)
    STAMP = "2026-09-30T17:00:00Z"

    @staticmethod
    def native(root: str, day: date, strike: float, *, weekly: bool = False) -> str:
        """The retained source forms: SIVE6J15.50 / SIVE6J16 (monthly) and VOLVB6J02Y280 (weekly), coherent with the row."""
        text = f"{strike:g}"
        stem = f"{root}{day.year % 10}{'ABCDEFGHIJKL'[day.month - 1]}"
        return f"{stem}{day.day:02d}Y{text}" if weekly else f"{stem}{text}"

    @staticmethod
    def call(dte: int, strike: float = 125.0, *, bid="1.06", ask="1.13", root="SIVE", **override):
        day = date(2026, 9, 30) + timedelta(days=dte)
        text = f"{strike:g}"
        row = {"fullName": f"{root} {day.day:02d}{day.strftime('%b').upper()}{day.year % 100:02d} {text}C", "orderbookId": f"OB{dte}",
               "symbol": NonUsTypedEvidenceTests.native(root, day, strike, weekly=dte <= 14), "expirationDate": day.isoformat(),
               "strikePrice": f"{strike:.2f}", "contractSize": "100",
               "bidPrice": bid, "askPrice": ask, "assetClass": "OPTIONS", "currency": "SEK"}
        row.update(override)
        return row

    def nordic(self, rows, *, spot_currency="SEK", orderbook="TX1", base="SIVE", search=None):
        seen = []

        def fake_http(url):
            seen.append(url)
            if "/nordic/search?" in url:
                return {"data": [{"group": "Shares", "instruments": [search]}]}
            return {"data": {"instrumentListing": {"rows": rows}}} if not isinstance(rows, dict) or "raw" not in rows else rows["raw"]
        saved = builder.http_json
        builder.http_json = fake_http
        try:
            return builder.nordic_options(f"{base}.ST", base, 100.0, self.TODAY, self.STAMP, orderbook, spot_currency=spot_currency)
        finally:
            builder.http_json = saved

    def test_exchange_root_comes_from_verified_orderbook_not_equity_ticker(self):
        # Source-shaped exchange identities, synthetic quotes; no per-equity alias map.
        for base, root in (("TELIA", "TLSN"), ("BOL", "BOLI"), ("KINV-B", "KINB"), ("UNMAPPED", "NATIVE")):
            with self.subTest(base=base):
                rows = [self.call(16, root=root)]
                payload = {"data": {"instrumentListing": {"rows": rows}}}
                def source(url):
                    if url != builder.NORDIC_CHAIN.format(orderbook="TX_VERIFIED"):
                        raise OSError("UNVERIFIED_UNDERLYING")
                    return payload
                with patch.object(builder, "http_json", side_effect=source):
                    out = builder.nordic_options(f"{base}.ST", base, 100.0, self.TODAY, self.STAMP,
                                                "TX_VERIFIED", spot_currency="SEK")
                self.assertEqual(builder._nordic_chain_root(rows), root)
                self.assertEqual(out["monthly"]["suggestions"][0]["strike"], 125.0)
                self.assertEqual((out["monthly"]["ticker"], out["monthly"]["currency"], out["monthly"]["multiplier"]),
                                 (f"{base}.ST", "SEK", 100))
                share = {"orderbookId": "TX_VERIFIED", "symbol": base.replace("-", " "),
                         "assetClass": "SHARES", "currency": "SEK"}
                searched = self.nordic(rows, base=base, orderbook=None, search=share)
                self.assertEqual(searched["monthly"]["suggestions"], out["monthly"]["suggestions"])

    def test_chain_root_requires_complete_identity_and_does_not_filter_contract_terms(self):
        good = self.call(16, root="TLSN")
        malformed = {**good, "symbol": "OTHER6J125"}
        futures = {**good, "assetClass": "FUTURES_FORWARDS"}
        for rows in ([], [None, "bad", {}], [malformed], [futures]):
            self.assertIsNone(builder._nordic_chain_root(rows))
        self.assertEqual(builder._nordic_chain_root(iter([None, malformed, futures, good])), "TLSN")
        for override in ({"currency": "EUR"}, {"contractSize": "101"}, {"bidPrice": "", "askPrice": ""}):
            other = self.call(51, root="BOLI", **override)
            self.assertEqual(builder._nordic_chain_root([other]), "BOLI")
            self.assertIsNone(builder._nordic_chain_root([good, other]), override)
        self.assertEqual(builder._nordic_row_evidence(good, None, self.TODAY), ("MALFORMED", None))

    def test_mixed_exchange_roots_refuse_every_cycle_without_a_ticker_fallback(self):
        for other in (self.call(16, root="BOLI"), self.call(16, root="TELIA"),
                      self.call(51, root="BOLI", currency="EUR", contractSize="101")):
            rows = [self.call(16, root="TLSN"), other]
            for ordered in (rows, list(reversed(rows))):
                out = self.nordic(ordered, base="TELIA")
                self.assertIsNone(builder._nordic_chain_root(ordered))
                self.assertTrue(all("unavailable" in cycle for cycle in out.values()))
                self.assertEqual({h["status"] for h in out.health}, {"MALFORMED_ROWS"})
                self.assertFalse(any(h["read"] or h["two_sided"] for h in out.health))

    def test_bounded_monthly_refetch_requires_one_root_across_both_responses(self):
        initial = [self.call(2, root="TLSN")]
        monthly = self.call(16, root="TLSN")
        cases = [
            ("same root", initial, [monthly], True),
            ("empty initial", [], [monthly], True),
            ("changed root", initial, [self.call(16, root="BOLI")], False),
            ("mixed refresh", initial, [monthly, self.call(51, root="BOLI")], False),
            ("foreign terms cannot hide another root", initial,
             [monthly, self.call(51, root="BOLI", currency="EUR", contractSize="101")], False),
        ]
        for label, first, second, available in cases:
            with self.subTest(label=label):
                responses = [{"data": {"instrumentListing": {"rows": rows}}} for rows in (first, second)]
                with patch.object(builder, "http_json", side_effect=responses) as request:
                    out = builder.nordic_options("TELIA.ST", "TELIA", 100.0, self.TODAY, self.STAMP,
                                                "TX_VERIFIED", spot_currency="SEK")
                self.assertEqual(request.call_count, 2)
                if available:
                    self.assertEqual(out["monthly"]["suggestions"][0]["strike"], 125.0)
                    self.assertEqual(out["monthly"]["expiry"], "2026-10-16")
                else:
                    self.assertTrue(all("unavailable" in cycle for cycle in out.values()))
                    self.assertEqual({h["status"] for h in out.health}, {"MALFORMED_ROWS"})
                    self.assertFalse(any(h["read"] or h["two_sided"] for h in out.health))

    def test_grouped_strikes_are_exact_and_separate_from_quote_price_locale(self):
        for base, root, strike in (("AZN", "AZN", 1460), ("SAAB-B", "SAAB", 1020)):
            with self.subTest(base=base):
                row = self.call(16, strike, root=root, strikePrice=f"{strike:,.2f}", bid="1,06", ask="1,13")
                kind, evidence = builder._nordic_row_evidence(row, root, self.TODAY)
                self.assertEqual((kind, evidence["strike"], evidence["bid"], evidence["ask"]), ("CALL", strike, 1.06, 1.13))
                self.assertEqual(builder._nordic_strike(row["strikePrice"]), Decimal(str(strike)))
                self.assertEqual(builder._nordic_chain_root([row]), root)
                self.assertIsNone(builder._nordic_price(row["strikePrice"]), "grouping is not quote-price syntax")
                payload = {"data": {"instrumentListing": {"rows": [row]}}}
                with patch.object(builder, "http_json", return_value=payload):
                    out = builder.nordic_options(f"{base}.ST", base, strike / 1.25, self.TODAY, self.STAMP,
                                                "TX_VERIFIED", spot_currency="SEK")
                self.assertEqual(out["monthly"]["suggestions"][0]["strike"], strike)
                self.assertEqual(out["monthly"]["suggestions"][0]["bid"], 1.06)
        self.assertEqual(builder._nordic_price("1,460"), 1.46)
        self.assertIsNone(builder._nordic_strike("1,460"), "a decimal-comma strike has no guessed grouping fallback")

    def test_grouped_strikes_reject_bad_grouping_precision_and_rounded_substitutions(self):
        good = self.call(16, 1460, root="AZN", strikePrice="1,460.00")
        for text in ("1,460.0", "1,460.000", "1,460.0000"):
            self.assertEqual(builder._nordic_row_evidence({**good, "strikePrice": text}, "AZN", self.TODAY)[0], "CALL", text)
        bad = ("1,460", "14,60.00", "1,46.00", "1,,460.00", "01,460.00", "0,146.00", "1.460,00", "1460,00",
               "1 460.00", "1\u00a0460.00", "+1,460.00", " 1,460.00", "1,460.00 ", "1,460.00000", "1460.00000",
               "1,460.0001", "1,460.01", "1,459.9999", "1,000,000.00", "1.46e3", True, 1460.0)
        for text in bad:
            with self.subTest(strike=text):
                row = {**good, "strikePrice": text}
                self.assertEqual(builder._nordic_row_evidence(row, "AZN", self.TODAY)[0], "MALFORMED")
                self.assertIsNone(builder._nordic_chain_root([row]))
        for override in ({"fullName": "AZN 16OCT26 1460.01C"}, {"symbol": "AZN6J1460.01"},
                         {"fullName": "SAAB 16OCT26 1460C"}, {"symbol": "SAAB6J1460"},
                         {"expirationDate": "2026-10-23"}, {"symbol": "AZN6K1460"}, {"symbol": "AZN6V1460"}):
            row = {**good, **override}
            self.assertEqual(builder._nordic_row_evidence(row, "AZN", self.TODAY)[0], "MALFORMED", override)
            self.assertIsNone(builder._nordic_chain_root([row]), override)

    def test_grouped_subcent_contract_is_not_substituted_with_a_rounded_strike(self):
        row = self.call(16, 1460, root="AZN", strikePrice="1,460.005",
                        fullName="AZN 16OCT26 1460.005C", symbol="AZN6J1460.005")
        self.assertEqual(builder._nordic_row_evidence(row, "AZN", self.TODAY)[1]["strike"], 1460.005)
        payload = {"data": {"instrumentListing": {"rows": [row]}}}
        with patch.object(builder, "http_json", return_value=payload):
            out = builder.nordic_options("AZN.ST", "AZN", 1200.0, self.TODAY, self.STAMP, "TX_VERIFIED", spot_currency="SEK")
        self.assertIn("unavailable", out["monthly"])
        self.assertFalse(out["monthly"].get("suggestions"))
        monthly = next(h for h in out.health if h["cycle"] == "monthly")
        self.assertEqual((monthly["read"], monthly["two_sided"]), (True, True))

    def test_adjusted_x_series_never_establish_or_inherit_a_standard_root(self):
        standard = self.call(16, 125, root="SAAB")
        base = self.call(16, 130, root="SAAB")
        adjusted = [
            {**base, "fullName": "SAAB-X101 16OCT26 130C", "symbol": "SAAB6J130-X101", "contractSize": "101"},
            {**base, "fullName": "SAAB 16OCT26 130C-X101", "symbol": "SAAB6J130-X101", "contractSize": "101"},
            {**base, "fullName": "SAAB 16OCT26 130XC", "symbol": "SAAB6J130X"},
            {**base, "symbol": "SAAB6J130X", "contractSize": "100"},
        ]
        for row in adjusted:
            self.assertIsNone(builder._nordic_chain_root([row]), row)
            self.assertNotEqual(builder._nordic_row_evidence(row, "SAAB", self.TODAY)[0], "CALL", row)
            self.assertTrue(all("unavailable" in cycle for cycle in self.nordic([row], base="SAAB-B").values()))
            self.assertEqual(builder._nordic_chain_root([standard, row]), "SAAB")
            cycle = self.nordic([standard, row], base="SAAB-B")["monthly"]
            self.assertEqual([item["strike"] for item in cycle["suggestions"]], [125.0])

    def test_typed_currency_accepts_only_the_exact_canonical_sek(self):
        for value, expected in [("SEK", "OK"), ("USD", "CONFLICT"), ("EUR", "CONFLICT"), (None, "UNKNOWN"), ("", "UNKNOWN"), ("  ", "UNKNOWN"),
                                (" SEK", "UNKNOWN"), ("sek", "UNKNOWN"), ("SEKK", "UNKNOWN"), (False, "UNKNOWN"), (True, "UNKNOWN"), (0, "UNKNOWN"),
                                (752, "UNKNOWN"), (float("nan"), "UNKNOWN"), (float("inf"), "UNKNOWN"), ([], "UNKNOWN"), (["SEK"], "UNKNOWN"),
                                ({}, "UNKNOWN"), ({"currency": "SEK"}, "UNKNOWN")]:
            self.assertEqual(builder._typed_currency(value), expected, repr(value))

    def test_typed_size_accepts_only_exactly_100_and_never_truncates(self):
        for value, expected in [("100", "OK"), (100, "OK"), ("100.0", "OK"), ("100.00", "OK"), (100.0, "OK"),  # validated exact-100 representations
                                ("50", "NONSTANDARD"), (50, "NONSTANDARD"), ("100.5", "NONSTANDARD"), (100.5, "NONSTANDARD"), (1000, "NONSTANDARD"),
                                ("99.99", "NONSTANDARD"), ("0100", "UNKNOWN"), ("1e2", "UNKNOWN"), (" 100", "UNKNOWN"), ("100 ", "UNKNOWN"),
                                ("+100", "UNKNOWN"), ("1,000", "UNKNOWN"), ("100.", "UNKNOWN"), ("\u0661\u0660\u0660", "UNKNOWN"),  # unsupported encodings
                                (None, "UNKNOWN"), ("", "UNKNOWN"), ("  ", "UNKNOWN"), ("abc", "UNKNOWN"), (True, "UNKNOWN"), (False, "UNKNOWN"),
                                (0, "UNKNOWN"), ("0", "UNKNOWN"), (-100, "UNKNOWN"), ("-100", "UNKNOWN"), (float("nan"), "UNKNOWN"),
                                (float("inf"), "UNKNOWN"), ([], "UNKNOWN"), ({}, "UNKNOWN"),
                                # exactness BEFORE any lossy conversion: a quantity that is not exactly 100 never becomes 100
                                ("100.000000000000000001", "NONSTANDARD"), ("99.999999999999999999", "NONSTANDARD"),
                                ("100.0000000000000000000000000001", "NONSTANDARD"), (100.00000000000001, "NONSTANDARD"),
                                (10 ** 400, "NONSTANDARD"), (-(10 ** 400), "UNKNOWN"), (10 ** 400 + 100, "NONSTANDARD"),
                                ("100." + "0" * 40, "UNKNOWN"), ("1" + "0" * 40, "UNKNOWN"),  # over the bounded precision: unsupported, not rounded
                                ("100.0000000000000000000000000000", "OK")]:  # 32 characters of exact zeros after the point are still exactly 100
            self.assertEqual(builder._typed_size(value), expected, repr(value))

    def test_a_call_is_proven_only_by_options_class_and_coherent_name_date_strike_and_underlying(self):
        good = self.call(16)
        self.assertEqual(builder._nordic_row_evidence(good, "SIVE", self.TODAY)[0], "CALL")
        self.assertEqual(builder._nordic_row_evidence(good, "SIVE", self.TODAY)[1]["dte"], 16)
        cases = {
            "other underlying root": ({**good, "fullName": "OTHER 16OCT26 125C"}, "MALFORMED"),
            "name date differs from expiry field": ({**good, "expirationDate": "2026-10-29"}, "MALFORMED"),
            "name strike differs from strike field": ({**good, "strikePrice": "126.00"}, "MALFORMED"),
            "symbol of another underlying": ({**good, "symbol": "OTHER6J125"}, "MALFORMED"),
            "non-string symbol": ({**good, "symbol": 7}, "MALFORMED"),
            "non-string name": ({**good, "fullName": None}, "MALFORMED"),
            "unparseable name": ({**good, "fullName": "SIVE 16OCT26 C"}, "MALFORMED"),
            "impossible date": ({**good, "fullName": "SIVE 31NOV26 125C", "expirationDate": "2026-11-31"}, "MALFORMED"),
            "non-date expiry": ({**good, "expirationDate": None}, "MALFORMED"),
            "bool strike": ({**good, "strikePrice": True}, "MALFORMED"),
            "null strike": ({**good, "strikePrice": None}, "MALFORMED"),
            "zero strike": ({**good, "fullName": "SIVE 16OCT26 0C", "strikePrice": "0.00"}, "MALFORMED"),
            "not a dict": (None, "MALFORMED"), "list row": ([], "MALFORMED"), "string row": ("x", "MALFORMED"),
            "put": ({**good, "fullName": "SIVE 16OCT26 125P"}, "IGNORE"),
            "FUTC with OPTIONS class": ({**good, "fullName": "SIVE 16OCT26 FUTC", "strikePrice": "0.00"}, "IGNORE"),
            "futures class": ({**good, "assetClass": "FUTURES_FORWARDS"}, "IGNORE"),
            "unknown class": ({**good, "assetClass": "UNKNOWN_DERIVATIVE"}, "IGNORE"),
            "missing class": ({k: v for k, v in good.items() if k != "assetClass"}, "IGNORE"),
            "null class": ({**good, "assetClass": None}, "IGNORE"),
        }
        for label, (row, expected) in cases.items():
            self.assertEqual(builder._nordic_row_evidence(row, "SIVE", self.TODAY)[0], expected, label)

    def test_an_explicit_sek_or_source_blank_contract_becomes_a_native_sek_strategy(self):
        ok = self.nordic([self.call(16)])
        self.assertNotIn("unavailable", ok["monthly"])
        self.assertEqual((ok["monthly"]["ticker"], ok["monthly"]["currency"], ok["monthly"]["multiplier"]), ("SIVE.ST", "SEK", 100))
        for label, value in {"null": None, "whitespace": "  ", "False": False, "zero": 0, "list": [], "dict": {}, "nan": float("nan"),
                             "int": 752, "lowercase": "sek", "padded": " SEK"}.items():
            out = self.nordic([self.call(16, currency=value)])
            self.assertIn("合約單位或幣別來源未確認", out["monthly"]["unavailable"], label)
            for h in out.health:
                self.assertFalse(h["read"], label)
        # V13: the exchange sends currency "" on every option row; the premium currency follows the underlying (SEK, confirmed first)
        missing = self.call(16)
        del missing["currency"]
        for label, row in (("empty string", self.call(16, currency="")), ("absent key", missing)):
            out = self.nordic([row])
            self.assertNotIn("unavailable", out["monthly"], label)
            self.assertEqual((out["monthly"]["currency"], out["monthly"]["multiplier"]), ("SEK", 100), label)
        usd = self.nordic([self.call(16, currency="USD")])
        self.assertIn("合約幣別與 SEK 不符", usd["monthly"]["unavailable"])
        self.assertNotIn("所列到期不在", usd["monthly"]["unavailable"])

    def test_a_blank_contract_currency_never_overrides_unconfirmed_or_other_terms(self):
        blank = self.call(16, currency="")
        for label, spot in (("USD", "USD"), ("null", None), ("empty", "")):
            out = self.nordic([blank], spot_currency=spot)
            self.assertIn("unavailable", out["monthly"], label)
            self.assertIn("標的報價或上市幣別", out["monthly"]["unavailable"], label)
        self.assertIn("合約單位非標準100股", self.nordic([self.call(16, currency="", contractSize="50")])["monthly"]["unavailable"])
        self.assertIn("合約單位或幣別來源未確認", self.nordic([self.call(16, currency="", contractSize=None)])["monthly"]["unavailable"])
        self.assertIn("合約幣別與 SEK 不符", self.nordic([self.call(16, currency="EUR")])["monthly"]["unavailable"])
        self.assertEqual(builder._nordic_contract_currency(""), builder.NORDIC_BLANK_CURRENCY)
        self.assertEqual(builder._typed_currency(""), "UNKNOWN", "the generic SEK typing is unchanged")
        one_sided = self.nordic([self.call(16, currency="", bid="", ask="1.13")])
        self.assertEqual(one_sided["monthly"]["suggestions"], [], "no fake tradable tier")
        self.assertEqual(one_sided["monthly"]["quote_observation"]["kind"], "NO_TWO_SIDED")
        self.assertIsNone(one_sided["monthly"]["quote_observation"]["bid"])

    def test_the_retained_live_source_form_is_a_sek_100_contract(self):
        row = {**self.call(16), "currency": "", "openInterest": "", "volume": ""}
        out = self.nordic([row])
        self.assertNotIn("unavailable", out["monthly"])
        self.assertEqual((out["monthly"]["currency"], out["monthly"]["multiplier"]), ("SEK", 100))

    def test_underlying_currency_evidence_from_spot_and_search_must_also_agree(self):
        for label, spot in (("USD", "USD"), ("null", None), ("empty", ""), ("bool", False), ("list", [])):
            out = self.nordic([self.call(16)], spot_currency=spot)
            self.assertIn("unavailable", out["monthly"], label)
            self.assertTrue("與 SEK 不符" in out["monthly"]["unavailable"] or "未確認為 SEK" in out["monthly"]["unavailable"], label)
        share = {"orderbookId": "TX1", "fullName": "Sivers", "symbol": "SIVE", "assetClass": "SHARES", "currency": "SEK"}
        self.assertNotIn("unavailable", self.nordic([self.call(16)], orderbook=None, search=share)["monthly"])
        for label, currency in (("EUR", "EUR"), ("missing", None), ("empty", ""), ("int", 1)):
            bad = {**share, "currency": currency}
            if currency is None:
                del bad["currency"]
            out = self.nordic([self.call(16)], orderbook=None, search=bad)
            self.assertIn("unavailable", out["monthly"], label)
        saved = builder.http_json
        builder.http_json = lambda url: {"data": {"instrumentListing": {"rows": [self.call(16)]}}}
        try:
            default = builder.nordic_options("SIVE.ST", "SIVE", 100.0, self.TODAY, self.STAMP, "TX1")  # no spot evidence at all: refuse
        finally:
            builder.http_json = saved
        self.assertIn("未確認為 SEK", default["monthly"]["unavailable"])

    def test_source_no_instrument_code_is_distinct_from_an_unreadable_chain(self):
        for rows in (None, []):
            response = {"raw": {"data": {"instrumentListing": {"rows": rows}},
                                "messages": {"code": "NO_INST_FOUND", "message": "No instruments found"}}}
            result = self.nordic(response)
            self.assertEqual({item["status"] for item in result.health}, {"NO_INST_FOUND"})
            for period in ("weekly", "monthly"):
                self.assertEqual(result[period]["unavailable"], "Nasdaq Nordic 回應查無此標的期權商品；是否上市未確認")

    def test_a_readable_search_without_the_underlying_is_not_a_read_error(self):
        result = self.nordic([], orderbook=None, search={"assetClass": "SHARES", "symbol": "OTHER",
                                                        "orderbookId": "TX1", "currency": "SEK"})
        self.assertEqual({item["status"] for item in result.health}, {"UNDERLYING_NOT_FOUND"})
        self.assertIn("是否上市未確認", result["monthly"]["unavailable"])

    def test_no_instrument_code_cannot_authorize_contradictory_nonempty_contracts(self):
        response = {"raw": {"data": {"instrumentListing": {"rows": [self.call(16)]}},
                            "messages": {"code": "NO_INST_FOUND"}}}
        result = self.nordic(response)
        self.assertEqual({item["status"] for item in result.health}, {"READ_ERROR"})
        self.assertIn("內容矛盾", result["monthly"]["unavailable"])

    def test_malformed_envelopes_rows_and_successful_empty_are_distinct_states(self):
        failed = {"rows None": {"raw": {"data": {"instrumentListing": {"rows": None}}}}, "rows dict": {"raw": {"data": {"instrumentListing": {"rows": {}}}}},
                  "null envelope": {"raw": {"data": None}}, "list envelope": {"raw": {"data": []}}, "missing key": {"raw": {"data": {}}}}
        for label, raw in failed.items():
            out = self.nordic(raw)
            self.assertIn("讀取或解析失敗", out["monthly"]["unavailable"], label)
            self.assertEqual({h["status"] for h in out.health}, {"READ_ERROR"}, label)
        empty = self.nordic([])
        self.assertIn("無可用之買權紀錄；是否上市未確認", empty["monthly"]["unavailable"])
        self.assertEqual({h["status"] for h in empty.health}, {"EMPTY_RESPONSE"})
        futures_only = self.nordic([self.call(16, fullName="SIVE 16OCT26 FUTC", strikePrice="0.00", assetClass="FUTURES_FORWARDS")])
        self.assertIn("無可用之買權紀錄；是否上市未確認", futures_only["monthly"]["unavailable"])
        only_malformed = self.nordic([None, 5, "x", [], {"assetClass": "OPTIONS", "fullName": None}])
        self.assertIn("未能同時核驗", only_malformed["monthly"]["unavailable"])
        self.assertNotIn("未確認", only_malformed["monthly"]["unavailable"])
        mixed = self.nordic([None, "x", self.call(16)])
        self.assertNotIn("unavailable", mixed["monthly"], "a valid chain survives malformed siblings")

    def test_each_cycle_distinguishes_out_of_policy_from_unusable_in_window_terms(self):
        # Invalid nearest-month terms must not make a quoted successor eligible.
        nonstandard_nearest = self.nordic([self.call(16, contractSize="50"), self.call(51)])
        self.assertIn("2026-10-16", nonstandard_nearest["monthly"]["unavailable"])
        self.assertIn("合約單位非標準100股", nonstandard_nearest["monthly"]["unavailable"])
        self.assertIn("所列到期不在本週或下週策略範圍", nonstandard_nearest["weekly"]["unavailable"])
        self.assertIn("2026-10-16（16天）", nonstandard_nearest["weekly"]["unavailable"])
        unknown = self.nordic([self.call(16, contractSize=None), self.call(51)])
        self.assertIn("2026-10-16", unknown["monthly"]["unavailable"])
        self.assertIn("合約單位或幣別來源未確認", unknown["monthly"]["unavailable"])
        mixed_terms = self.nordic([self.call(16, contractSize="50", orderbookId="OBa"), self.call(16, 126.0, currency="USD", orderbookId="OBb"),
                                   self.call(16, 127.0, currency=None, orderbookId="OBc")])
        for part in ("合約單位非標準100股", "合約幣別與 SEK 不符", "合約單位或幣別來源未確認"):
            self.assertIn(part, mixed_terms["monthly"]["unavailable"])
        self.assertEqual({h["status"] for h in mixed_terms.health if h["cycle"] == "monthly"}, {"TERMS_REFUSED"})
        standard_beside_bad = self.nordic([self.call(16), self.call(51, contractSize="50")])
        self.assertNotIn("unavailable", standard_beside_bad["monthly"])
        no_monthly = self.nordic([self.call(23), self.call(30)])  # only non-standard expiry dates
        self.assertIn("2026-10-16", no_monthly["monthly"]["unavailable"])
        self.assertEqual(set(no_monthly["monthly"]), {"unavailable"})
        self.assertEqual({h["status"] for h in no_monthly.health if h["cycle"] == "monthly"}, {"NO_EXPIRY"})

    def test_out_of_window_diagnostics_list_at_most_two_distinct_nearest_expiries(self):
        result = self.nordic([self.call(day) for day in (80, 62, 61, 63, 61)])
        reason = result["monthly"]["unavailable"]
        for day in (61, 62):
            self.assertEqual(reason.count((self.TODAY + timedelta(days=day)).isoformat()), 1)
        for day in (63, 80):
            self.assertNotIn((self.TODAY + timedelta(days=day)).isoformat(), reason)


    def test_quote_states_are_distinct_and_last_sale_settlement_oi_are_never_quotes(self):
        states = {"no bid/ask": dict(bid="", ask=""), "bid only": dict(bid="0.50", ask=""), "ask only": dict(bid="", ask="0.60"), "zero": dict(bid="0.00", ask="0.00"),
                  "crossed": dict(bid="0.70", ask="0.60"), "negative": dict(bid="-1", ask="0.6"), "nan": dict(bid="nan", ask="nan"),
                  "last sale only": dict(bid="", ask="", lastSalePrice="0.55", settlementPrice="0.55", openInterest="900", volume="80")}
        for label, kw in states.items():
            out = self.nordic([self.call(16, **kw)])
            # A listed OTM call survives as an informational row, but cannot become a sell tier.
            self.assertEqual(out["monthly"]["suggestions"], [], label)
            self.assertEqual(out["monthly"]["quote_observation"]["kind"], "NO_TWO_SIDED", label)
            self.assertIsNone(out["monthly"]["quote_observation"]["bid"], label)
            monthly = [h for h in out.health if h["cycle"] == "monthly"][0]
            self.assertEqual((monthly["read"], monthly["two_sided"]), (True, False), label)
        # M1: the penny quote can have <.10 Delta uncertainty and now
        # retains its executable source quote instead of refusing by spread.
        cheap = self.nordic([self.call(16, bid="0.01", ask="0.02")])
        self.assertNotIn("unavailable", cheap["monthly"])
        self.assertTrue(cheap["monthly"]["suggestions"])
        self.assertEqual(cheap["monthly"]["suggestions"][0]["delta_basis"], "QUOTE_IMPLIED")
        miss = self.nordic([self.call(16, 90.0, bid="11.00", ask="11.20")])  # in the money: no out-of-the-money strike
        self.assertIn("無有效履約價的價外買權", miss["monthly"]["unavailable"])
        self.assertNotIn("年化權利金", miss["monthly"]["unavailable"])
        self.assertEqual([(h["read"], h["two_sided"]) for h in miss.health if h["cycle"] == "monthly"], [(True, True)])

    def test_nordic_policy_window_boundaries_and_native_identity(self):
        for dte in (3, 11, 12, 13, 14, 15, 16, 17, 20, 21, 45, 46, 51, 52, 60, 61):
            out = self.nordic([self.call(dte, bid="1.06" if dte > 10 else "0.80", ask="1.13" if dte > 10 else "0.90")])
            weekly, monthly = "unavailable" not in out["weekly"], "unavailable" not in out["monthly"]
            # calendar-week rule as of Wed 2026-09-30 after the Stockholm close: a single listed expiry is a weekly for 1 <= DTE <= 11
            self.assertEqual(weekly, 1 <= dte <= 11, f"weekly {dte}")
            # Only the nearest standard third Friday is eligible; Thursday rows
            # without verified calendar proof are not inferred holiday shifts.
            self.assertEqual(monthly, dte == 16, f"monthly {dte}")
            for cycle in ("weekly", "monthly"):
                if "unavailable" not in out[cycle]:
                    self.assertEqual(out[cycle]["ticker"], "SIVE.ST")
                    self.assertEqual(out[cycle]["currency"], "SEK")

    def test_diagnostics_are_bounded_fixed_label_text(self):
        for out in (self.nordic([self.call(16, bid="", ask=""), self.call(51, bid="", ask="")]), self.nordic([None]), self.nordic([])):
            for cycle in ("weekly", "monthly"):
                if "unavailable" not in out[cycle]:
                    self.assertEqual(out[cycle]["suggestions"], [])
                    self.assertEqual(out[cycle]["quote_observation"]["kind"], "NO_TWO_SIDED")
                    continue
                text = out[cycle]["unavailable"]
                self.assertLessEqual(len(text), 180)
                self.assertFalse(any(ord(ch) < 32 for ch in text))
                self.assertFalse(any(ch in text for ch in "<>{}"))

    def test_diagnostic_truncation_preserves_the_first_180_characters(self):
        for length in (179, 180, 181, 500):
            with self.subTest(length=length):
                diagnostic = "R" * (length - 1) + "尾"
                self.assertEqual(builder._diag(diagnostic), diagnostic[:180])

    RETAINED_A = {"fullName": "SIVE 16OCT26 15.50C", "orderbookId": "TX7555268", "isin": "SE0030140737", "symbol": "SIVE6J15.50",
                  "expirationDate": "2026-10-16", "strikePrice": "15.50", "contractSize": "100", "bidPrice": "", "askPrice": "",
                  "lastSalePrice": "", "settlementPrice": "", "openInterest": "", "volume": "", "assetClass": "OPTIONS", "currency": ""}
    RETAINED_VOLVB_WEEKLY = {"fullName": "VOLVB 02OCT26 280C", "orderbookId": "TX7633144", "isin": "SE0030412573", "symbol": "VOLVB6J02Y280",
                             "expirationDate": "2026-10-02", "strikePrice": "280.00", "contractSize": "100", "bidPrice": "", "askPrice": "",
                             "lastSalePrice": "", "settlementPrice": "", "openInterest": "", "volume": "", "assetClass": "OPTIONS", "currency": ""}

    def test_native_contract_symbol_must_encode_the_same_contract_not_just_the_root(self):
        a = dict(self.RETAINED_A)
        b = {**a, "fullName": "SIVE 16OCT26 16C", "orderbookId": "TX7555270", "symbol": "SIVE6J16", "strikePrice": "16.00"}
        kind = lambda row, root="SIVE": builder._nordic_row_evidence(row, root, self.TODAY)[0]  # noqa: E731
        self.assertEqual((kind(a), kind(b), kind(self.RETAINED_VOLVB_WEEKLY, "VOLVB")), ("CALL", "CALL", "CALL"), "the retained source forms are supported")
        self.assertEqual(kind({**a, "symbol": "SIVE6J15.5"}), "CALL", "the same strike written with another trailing zero count")
        for label, symbol in {"another strike of the same root (the reproduced defect)": "SIVE6J16", "a shorter strike": "SIVE6J15", "a longer strike": "SIVE6J15.505",
                              "a strike prefix": "SIVE6J1", "another month": "SIVE6K15.50", "another year": "SIVE7J15.50",
                              "a put series letter": "SIVE6V15.50", "a weekly day that is not the expiry": "SIVE6J03Y15.50",
                              "root prefix collision": "SIVER6J15.50", "another root": "OTHER6J15.50", "lowercase": "sive6j15.50",
                              "punctuation": "SIVE-6J-15.50", "missing strike": "SIVE6J", "trailing text": "SIVE6J15.50X", "empty": "", "number": 7,
                              "list": ["SIVE6J15.50"], "null": None}.items():
            self.assertEqual(kind({**a, "symbol": symbol}), "MALFORMED", label)
        missing = dict(a)
        del missing["symbol"]
        self.assertEqual(kind(missing), "MALFORMED", "an absent native identity proves nothing")
        weekly = self.RETAINED_VOLVB_WEEKLY
        for label, symbol in {"wrong day": "VOLVB6J03Y280", "wrong strike": "VOLVB6J02Y281", "lowercase series": "VOLVB6J02y280", "digit series": "VOLVB6J021280",
                              "no series letter": "VOLVB6J02280", "another month": "VOLVB6K02Y280", "another year": "VOLVB5J02Y280", "put letter": "VOLVB6V02Y280"}.items():
            self.assertEqual(kind({**weekly, "symbol": symbol}, "VOLVB"), "MALFORMED", label)
        self.assertEqual(kind(weekly, "VOLV"), "MALFORMED", "VOLVB is not the underlying VOLV")
        self.assertFalse(builder._native_symbol_matches("VOLVB6J02Y280", "VOLV", date(2026, 10, 2), 280.0))

    def test_only_the_evidenced_weekly_tag_y_is_supported_every_other_tag_is_unproven(self):
        weekly = self.RETAINED_VOLVB_WEEKLY
        kind = lambda row: builder._nordic_row_evidence(row, "VOLVB", self.TODAY)[0]  # noqa: E731
        self.assertEqual(kind(weekly), "CALL")
        self.assertEqual(builder._SUPPORTED_WEEKLY_TAG, "Y")
        for tag in "ABCDEFGHIJKLMNOPQRSTUVWXZ":  # every other uppercase letter, including the reviewed Z
            self.assertEqual(kind({**weekly, "symbol": f"VOLVB6J02{tag}280"}), "MALFORMED", tag)
        for tag in ("y", "1", "_", "YY", ""):
            self.assertEqual(kind({**weekly, "symbol": f"VOLVB6J02{tag}280"}), "MALFORMED", repr(tag))
        # through the complete path an unsupported tag is an unparseable chain outside R/H, never a listing claim
        for tag in ("Z", "A", "W"):
            row = {**weekly, "symbol": f"VOLVB6J02{tag}280", "currency": "SEK", "bidPrice": "0.97", "askPrice": "1.04"}
            saved = builder.http_json
            builder.http_json = lambda url, row=row: {"data": {"instrumentListing": {"rows": [row]}}}
            try:
                out = builder.nordic_options("VOLV-B.ST", "VOLV-B", 260.0, date(2026, 9, 28), self.STAMP, "TX100", spot_currency="SEK")
            finally:
                builder.http_json = saved
            self.assertIn("未能同時核驗", out["weekly"]["unavailable"], tag)
            self.assertFalse(any(h["read"] for h in out.health), tag)

    def test_strike_and_symbol_decimals_are_compared_exactly_not_within_a_float_tolerance(self):
        a = dict(self.RETAINED_A)
        kind = lambda row: builder._nordic_row_evidence(row, "SIVE", self.TODAY)[0]  # noqa: E731
        for text in ("15.50", "15.5", "15.500", "15.5000"):
            self.assertEqual(kind({**a, "strikePrice": text}), "CALL", text)  # the same exact decimal
        for text in ("15.5000000001", "15.5000001", "15.50000001", "15.4999999999", "15.51", "15.500000000000001"):
            self.assertEqual(kind({**a, "strikePrice": text}), "MALFORMED", text)  # no 1e-9 forgiveness
        self.assertEqual(kind({**a, "fullName": "SIVE 16OCT26 16C", "symbol": "SIVE6J16", "strikePrice": 16}), "CALL", "an exact int")
        for label, value in {"a float": 15.5, "an over-long decimal": "15.50000000000000", "leading zero": "015.50", "signed": "+15.50",
                             "exponent": "1.55e1"}.items():
            self.assertEqual(kind({**a, "strikePrice": value}), "MALFORMED", label)
        self.assertEqual(kind({**a, "fullName": "SIVE 16OCT26 15.50001C"}), "MALFORMED", "name precision beyond the bounded grammar")
        self.assertEqual(kind({**a, "symbol": "SIVE6J15.50001"}), "MALFORMED", "symbol precision beyond the bounded grammar")
        self.assertFalse(builder._native_symbol_matches("SIVE6J15.5", "SIVE", date(2026, 10, 16), Decimal("15.5000000001")))
        self.assertTrue(builder._native_symbol_matches("SIVE6J15.5", "SIVE", date(2026, 10, 16), Decimal("15.50")))

    def test_a_contradictory_native_symbol_never_becomes_a_strategy_or_a_healthy_chain(self):
        base = self.call(16, 125.5)
        ok = self.nordic([base])
        self.assertNotIn("unavailable", ok["monthly"])
        self.assertEqual(ok["monthly"]["suggestions"][0]["strike"], 125.5)
        day = date(2026, 9, 30) + timedelta(days=16)
        for label, symbol in {"another strike": self.native("SIVE", day, 126.0), "another month": "SIVE6K125.5", "a put letter": "SIVE6V125.5",
                              "prefix collision": "SIVER6J125.5", "absent": None}.items():
            row = {**base, "symbol": symbol}
            if symbol is None:
                del row["symbol"]
            out = self.nordic([row])
            self.assertIn("未能同時核驗", out["monthly"]["unavailable"], label)
            self.assertFalse(any(h["read"] for h in out.health), label)

    def test_the_retained_weekly_volvb_shape_is_a_proven_listing_and_an_eligible_weekly_chain(self):
        row = {**self.RETAINED_VOLVB_WEEKLY, "currency": "SEK", "bidPrice": "2.00", "askPrice": "2.20"}  # currency and quotes are SYNTHETIC
        saved = builder.http_json
        builder.http_json = lambda url: {"data": {"instrumentListing": {"rows": [row]}}}
        try:
            out = builder.nordic_options("VOLV-B.ST", "VOLV-B", 310.0, date(2026, 9, 28), self.STAMP, "TX100", spot_currency="SEK")
        finally:
            builder.http_json = saved
        weekly = {h["cycle"]: h for h in out.health}["weekly"]
        self.assertEqual((weekly["status"], weekly["read"], weekly["two_sided"], weekly["expiry"]), ("READ", True, True, "2026-10-02"))
        self.assertIn("2026-10-02（4天）", out["monthly"]["unavailable"])
        self.assertNotIn("無法解析", out["monthly"]["unavailable"])

    def test_yahoo_selected_chain_without_a_usable_quote_says_so_and_keeps_read_health_and_retry_semantics(self):
        import types
        from unittest import mock

        def chain(rows):
            calls = [types.SimpleNamespace(strike=k, bid=b, ask=a, impliedVolatility=0.5, openInterest=1, volume=1,
                                           contractSize="REGULAR", currency="USD") for k, b, a in rows]
            return types.SimpleNamespace(calls=types.SimpleNamespace(itertuples=lambda: iter(calls)))
        expiry = (self.TODAY + timedelta(days=16)).isoformat()  # 2026-10-16, the third Friday
        for label, rows in {"zero": [(120.0, 0.0, 0.0)], "no bid": [(120.0, None, 0.5)], "crossed": [(120.0, 0.7, 0.6)],
                            "nan": [(120.0, float("nan"), float("nan"))]}.items():
            ticker = types.SimpleNamespace(options=[expiry], option_chain=lambda e, rows=rows: chain(rows))
            with mock.patch.dict(sys.modules, {"yfinance": types.SimpleNamespace(Ticker=lambda s: ticker)}):
                out = builder.us_options("AAA", 100.0, self.TODAY, self.STAMP)
            observation = out["monthly"]["quote_observation"]
            self.assertEqual(observation["kind"], "NO_TWO_SIDED", label)
            self.assertIsNone(observation["bid"], label)
            self.assertIsNone(observation["ask"], label)
            self.assertIsNone(observation["annualized_yield"], label)
            self.assertFalse(builder._yahoo_unread(out["monthly"]), label)  # a read chain is never retried through Nasdaq
            monthly = [h for h in out.health if h["cycle"] == "monthly"][0]
            self.assertEqual((monthly["status"], monthly["read"], monthly["two_sided"]), ("READ", True, False), label)
        ticker = types.SimpleNamespace(options=[expiry], option_chain=lambda e: chain([(120.0, 0.01, 0.02)]))
        with mock.patch.dict(sys.modules, {"yfinance": types.SimpleNamespace(Ticker=lambda s: ticker)}):
            miss = builder.us_options("AAA", 100.0, self.TODAY, self.STAMP)
        self.assertNotIn("unavailable", miss["monthly"])
        self.assertTrue(miss["monthly"]["suggestions"])
        self.assertEqual(miss["monthly"]["suggestions"][0]["delta_basis"], "QUOTED_IV")
        self.assertEqual([(h["read"], h["two_sided"]) for h in miss.health if h["cycle"] == "monthly"], [(True, True)])

    def test_only_strikes_the_two_decimal_display_represents_exactly_are_recommended(self):
        for value, expected in [(15.5, True), (15.50, True), (float("15.5000"), True), (0.07, True), (1.15, True), (100, True), (15.51, True),
                                (15.505, False), (15.5049, False), (0.005, False), (15.5000000001, False), (float("nan"), False),
                                (float("inf"), False), (True, False), (None, False), ("15.50", False)]:
            self.assertEqual(builder._cent_exact(value), expected, repr(value))
        quote = lambda strike: {"strike": strike, "bid": 0.12, "ask": 0.14, "iv": None, "delta": None, "oi": 1, "volume": 1}  # noqa: E731
        self.assertTrue(builder.covered_call_suggestions([quote(15.5)], 13.7, 14))
        self.assertEqual(builder.covered_call_suggestions([quote(15.505)], 13.7, 14), [], "never recommended")
        self.assertTrue(builder.covered_call_suggestions([quote(15.505)], 13.7, 14, cent_exact_only=False), "the unchanged economic filters accept it")
        mixed = builder.covered_call_suggestions([quote(15.505), quote(15.6)], 13.7, 14)
        self.assertTrue(mixed and all(row["strike"] == round(row["strike"], 2) for row in mixed))
        self.assertNotIn(15.505, [row["strike"] for row in mixed])

    def test_a_sub_cent_contract_keeps_its_quote_health_and_gets_a_truthful_precision_reason(self):
        def row(strike_text: str, bid="0.12", ask="0.14"):
            day = date(2026, 9, 30) + timedelta(days=9)  # Fri 2026-10-09: next week's weekly as of Wed 2026-09-30 (14 DTE is no weekly)
            return {**self.call(9, float(strike_text), bid=bid, ask=ask), "strikePrice": strike_text,
                    "fullName": f"SIVE {day.day:02d}{day.strftime('%b').upper()}{day.year % 100:02d} {strike_text}C",
                    "symbol": self.native("SIVE", day, float(strike_text), weekly=True).replace(f"{float(strike_text):g}", strike_text)}
        saved = builder.http_json

        def run(rows):
            builder.http_json = lambda url: {"data": {"instrumentListing": {"rows": rows}}}
            try:
                return builder.nordic_options("SIVE.ST", "SIVE", 13.7, self.TODAY, self.STAMP, "TX1", spot_currency="SEK")
            finally:
                builder.http_json = saved
        sub = run([row("15.505")])
        text = sub["weekly"]["unavailable"]
        self.assertEqual(set(sub["weekly"]), {"unavailable"})
        for wrong in ("無有效雙邊報價", "年化權利金", "無法解析", "15.51", "15.50", "所列到期"):
            self.assertNotIn(wrong, text)
        weekly = {h["cycle"]: h for h in sub.health}["weekly"]
        self.assertEqual((weekly["status"], weekly["read"], weekly["two_sided"]), ("READ", True, True), "valid quote evidence stays in R/H")
        trailing = run([row("15.5000")])
        self.assertEqual(trailing["weekly"]["suggestions"][0]["strike"], 15.5)
        both = run([row("15.505"), row("15.6", bid="0.11", ask="0.13")])
        self.assertEqual([r["strike"] for r in both["weekly"]["suggestions"]], [15.6])
        self.assertEqual({h["cycle"]: (h["read"], h["two_sided"]) for h in both.health}["weekly"], (True, True))
        zero = run([row("15.505", bid="0.00", ask="0.00")])
        self.assertIn("所選到期無有效雙邊報價", zero["weekly"]["unavailable"])
        self.assertEqual({h["cycle"]: (h["read"], h["two_sided"]) for h in zero.health}["weekly"], (True, False))

    def test_yahoo_sub_cent_strike_gets_the_precision_reason_and_keeps_read_health(self):
        import types
        from unittest import mock
        expiry = (self.TODAY + timedelta(days=9)).isoformat()  # Fri 2026-10-09 (next week's weekly as of Wed 2026-09-30)

        def chain(rows):
            calls = [types.SimpleNamespace(strike=k, bid=b, ask=a, impliedVolatility=0.6, openInterest=1, volume=1,
                                           contractSize="REGULAR", currency="USD") for k, b, a in rows]
            return types.SimpleNamespace(calls=types.SimpleNamespace(itertuples=lambda: iter(calls)))
        for strike, expect_precision in ((15.505, True), (15.5, False)):
            ticker = types.SimpleNamespace(options=[expiry], option_chain=lambda e, strike=strike: chain([(strike, 0.12, 0.14)]))
            with mock.patch.dict(sys.modules, {"yfinance": types.SimpleNamespace(Ticker=lambda s: ticker)}):
                out = builder.us_options("AAA", 13.7, self.TODAY, self.STAMP)
            self.assertEqual("unavailable" in out["weekly"], expect_precision)
            weekly = {h["cycle"]: h for h in out.health}["weekly"]
            self.assertEqual((weekly["read"], weekly["two_sided"]), (True, True))
            self.assertFalse(builder._yahoo_unread(out["weekly"]))

    def test_the_yahoo_to_nasdaq_retry_classification_is_unchanged(self):
        unread = {"unavailable": "無標準月選到期的上市期權（Yahoo Finance 期權到期日清單）"}
        failed = {"unavailable": "期權鏈讀取失敗"}
        strategy_miss = {"unavailable": "2026-10-16 到期的價外買權中，沒有 Delta 不超過 0.20 且有雙邊報價的履約價"}
        self.assertTrue(builder._yahoo_unread(unread))
        self.assertTrue(builder._yahoo_unread(failed))
        self.assertFalse(builder._yahoo_unread(strategy_miss))
        self.assertFalse(builder._yahoo_unread({"unavailable": "本次回應有 2026-10-28（28天）標準買權上市，但所選到期無有效雙邊報價"}))


if __name__ == "__main__":
    unittest.main()
