"""Covered-call suggestions: strike choice, sell limit, derived yields, validation before sealing. No network."""
from __future__ import annotations
import contextlib, io, json, math, subprocess, sys, tempfile, threading, time as clock, types, unittest, urllib.error, urllib.request
from collections import namedtuple
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any
from unittest import mock
from unittest.mock import patch
ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT / "scripts"))
import build_market_quotes_options as builder, option_delta_model as delta_math, publish_sealed_snapshot as publisher  # noqa: E402
from validate_v213_market_products import MarketProductValidationError, validate_covered_call_cycle  # noqa: E402

SimpleNamespace = types.SimpleNamespace
row = lambda strike, bid, ask, delta=None: {"strike": strike, "bid": bid, "ask": ask, "delta": delta, "iv": None, "oi": 10, "volume": 1}
last_trade = lambda day: f"LAST TRADE: $100.00 (AS OF {day.strftime('%b').upper()} {day.day}, {day.year})"
def fixture_standard_monthly(as_of: date) -> tuple[str, int]:
    chosen = builder.rules.select_monthly([builder.rules.third_friday((as_of.year * 12 + as_of.month - 1 + i) // 12, ((as_of.year * 12 + as_of.month - 1 + i) % 12) + 1) for i in range(4)], as_of)
    if chosen is None: raise AssertionError("FIXTURE_NO_STANDARD_MONTHLY")
    return chosen.expiry.isoformat(), (chosen.expiry - as_of).days

CallRow = namedtuple("CallRow", ["strike", "bid", "ask", "impliedVolatility", "openInterest", "volume", "lastPrice", "contractSize", "currency"], defaults=(None, None, None, None, None, None, None, "REGULAR", "USD"))
GOOD_CALL, ZERO_CALL = CallRow(115.0, 2.0, 2.1, 0.35, 50, 100, 2.05), CallRow(110.0, 0.0, 0.0, 0.35, 50, 100, 9.0)
class FakeTicker:
    def __init__(self, symbol: str, price: float = 100.0, previous_close: float = 99.0, currency: str = "USD", options: list[str] | Exception | None = None, chains: dict[str, Any] | None = None, fast_info: dict[str, Any] | None = None):
        self.symbol, self._options, self._chains = symbol, options, chains or {}
        self.fast_info = fast_info if fast_info is not None else {"lastPrice": price, "previousClose": previous_close, "currency": currency}
    @property
    def options(self) -> list[str]:
        if isinstance(self._options, Exception): raise self._options
        return self._options or []
    def option_chain(self, expiry: str):
        ch = self._chains.get(expiry)
        if isinstance(ch, Exception): raise ch
        return SimpleNamespace(calls=SimpleNamespace(itertuples=lambda ch=ch or []: iter(ch)))

class FakeYFinanceModule:
    def __init__(self, tickers: dict[str, Any] | None = None, default_factory=None): self.tickers, self.default_factory, self.requested_symbols = dict(tickers or {}), default_factory, []
    def Ticker(self, symbol: str):
        self.requested_symbols.append(symbol)
        if symbol in self.tickers:
            t = self.tickers[symbol]
            if isinstance(t, Exception): raise t
            return t
        return self.default_factory(symbol) if self.default_factory else FakeTicker(symbol)

class QuoteClockTests(unittest.TestCase):
    NOW, STAMP, MARKET_TIME = datetime(2026, 11, 8, 15, 18, 12, tzinfo=timezone.utc), "2026-11-08T15:00:00Z", datetime(2026, 11, 6, 21, 0, tzinfo=timezone.utc)
    def observe(self, metadata):
        def history_metadata():
            if isinstance(metadata, Exception): raise metadata
            return metadata
        ticker = SimpleNamespace(fast_info={"lastPrice": 186.64, "previousClose": 182.29, "currency": "USD"}, get_history_metadata=history_metadata)
        with patch.dict(sys.modules, {"yfinance": SimpleNamespace(Ticker=lambda s: ticker)}), patch.object(builder, "utc_now", return_value=self.NOW), patch.object(builder, "us_cycles", return_value={}):
            return builder.observe("NVDA", self.NOW.date(), self.STAMP)[0]
    def test_nvda_friday_regular_market_clock_and_paired_price(self):
        metadata = {"regularMarketPrice": 186.64, "regularMarketTime": self.MARKET_TIME.timestamp(), "currency": "USD"}
        before = dict(metadata); quote = self.observe(metadata)
        self.assertEqual((quote["price"], quote["asof"], quote["fetched_at"], metadata), (186.64, "2026-11-06T21:00:00Z", "2026-11-08T15:18:12Z", before))
        self.assertNotEqual(quote["fetched_at"], self.STAMP)
        document = {"schema": "v213-market-observations-v2", "generated_at": self.STAMP, "quotes": {"NVDA": quote}, "options": {}}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "observations.json"; raw = json.dumps(document); path.write_text(raw, "utf-8")
            sealed = json.loads(publisher.lazy_market_bodies(path, self.NOW)["v213:quotes:v1"])
            self.assertEqual((sealed["quotes"]["NVDA"], sealed["generated_at"], path.read_text("utf-8")), (quote, self.STAMP, raw))
        q2 = self.observe({"regularMarketPrice": 185.5, "regularMarketTime": self.MARKET_TIME.timestamp()})
        self.assertEqual((q2["price"], q2["asof"]), (185.5, "2026-11-06T21:00:00Z"))
    def test_missing_invalid_clock_and_alpha_fallback(self):
        for meta in ({}, OSError("metadata unavailable"), {"regularMarketTime": self.MARKET_TIME.timestamp()},
                     {"regularMarketPrice": 186.64, "currentTradingPeriod": {"regular": {"end": self.MARKET_TIME.timestamp()}}},
                     *({"regularMarketPrice": 186.64, "regularMarketTime": v} for v in (None, 0, True, "not-a-time", float("nan"), float("inf"), 10**20))):
            with self.subTest(metadata=meta):
                q = self.observe(meta); self.assertEqual((q["price"], q["asof"], q["fetched_at"]), (186.64, None, "2026-11-08T15:18:12Z"))
        provider = {"Global Quote": {"05. price": "186.64", "08. previous close": "182.29", "07. latest trading day": "2026-11-06"}}
        orig = json.dumps(provider)
        with patch.object(builder, "alpha_vantage_key", return_value="SYNTHETIC_TEST_ONLY"), patch.object(builder, "_alpha_vantage_budget", return_value=True), \
                patch.object(builder, "http_json", return_value=provider), patch.object(builder, "utc_now", return_value=self.NOW):
            q = builder.alpha_vantage_quote("NVDA", self.STAMP)
        self.assertEqual(((q["price"], q["asof"], q["fetched_at"]), json.dumps(provider)), ((186.64, "2026-11-06", "2026-11-08T15:18:12Z"), orig))
        for day in (None, "", "2026-11-31", "2026-11-06T00:00:00Z"):
            with self.subTest(day=day), patch.object(builder, "alpha_vantage_key", return_value="SYNTHETIC_TEST_ONLY"), \
                    patch.object(builder, "_alpha_vantage_budget", return_value=True), patch.object(builder, "http_json", return_value={"Global Quote": {"05. price": "186.64", "07. latest trading day": day}}):
                self.assertIsNone(builder.alpha_vantage_quote("NVDA", self.STAMP))

class SuggestionTests(unittest.TestCase):
    @staticmethod
    def coherent(strikes, spot=100.0, dte=30, sigma=.30):
        years = max(dte, 1) / 365; out = []
        for s in strikes:
            if (p := delta_math.bs_call_price(spot, float(s), years, sigma)) is None or p < .0001: continue
            out.append({**row(float(s), math.floor(p * .97 * 10000) / 10000, math.ceil(p * 1.03 * 10000) / 10000, delta=.99), "iv": sigma})
        return out
    def test_selection_rules_basis_spread_and_reasons(self):
        sug = builder.covered_call_suggestions(self.coherent([105, 108, 110, 115, 118]), 100.0, 30); s0 = sug[0]
        self.assertEqual(([x["role"] for x in sug], s0["strike"], s0["delta_basis"]), (["HIGH_STRIKE", "BALANCED"], 118.0, "QUOTED_IV"))
        self.assertGreater(s0["bid"], 0); self.assertGreaterEqual(s0["limit_price"], s0["bid"]); self.assertLessEqual(s0["limit_price"], s0["mid"])
        self.assertAlmostEqual(s0["annualized_yield"], s0["period_yield"] * 365 / 30, places=5); self.assertNotEqual(s0["delta"], .99); self.assertAlmostEqual(s0["iv"], .30, places=4)
        spot, dte, years = 100.0, 30, 30 / 365
        fair = lambda strike, vol: round(delta_math.bs_call_price(spot, strike, years, vol), 2)
        rows = [row(150, fair(150, 1.6) - .01, fair(150, 1.6) + .01), row(130, fair(130, .45) - .01, fair(130, .45) + .01),
                row(120, fair(120, .5) - .01, fair(120, .5) + .01), row(110, fair(110, .5) - .01, fair(110, .5) + .01)]
        sel = builder.covered_call_suggestions(rows, spot, dte); self.assertTrue(sel); by_s = {l["strike"]: l for l in sel}; self.assertNotIn(150, by_s); hi = sel[0]
        self.assertEqual((hi["role"], hi["strike"], hi["delta_basis"]), ("HIGH_STRIKE", 130, "QUOTE_IMPLIED"))
        self.assertLessEqual(hi["delta"], builder.MAX_HIGH_STRIKE_DELTA); self.assertAlmostEqual(hi["iv"], .45, delta=.02)
        self.assertAlmostEqual(hi["delta"], delta_math.bs_call_delta(spot, hi["strike"], years, hi["iv"]), places=3)
        self.assertAlmostEqual(delta_math.implied_vol(delta_math.bs_call_price(100.0, 115.0, .1, .6), 100., 115., .1), .6, places=3)
        self.assertIsNone(delta_math.implied_vol(100., 100., 115., .1)); self.assertEqual(delta_math.implied_vol(0., 100., 115., .1), 0.)
        self.assertEqual(builder.covered_call_suggestions([row(115, 99., 99.5)], 100., 30), [])
        exact = delta_math.bs_call_delta(100., 110., years, delta_math.implied_vol(1.10, 100., 110., years), digits=None)
        self.assertGreater(exact, .2); self.assertEqual(round(exact, 3), .2)
        src_q = builder.covered_call_suggestions([row(110, 1.09, 1.11, .2)], 100., 30); hi2 = builder.covered_call_suggestions(self.coherent([112, 115, 118]), 100., 30)
        self.assertTrue(src_q and hi2); self.assertEqual(src_q[0]["delta_basis"], "QUOTED"); self.assertTrue(hi2[0]["delta"] <= .2)
        src = {**self.coherent([115])[0], "iv": .30, "delta": .99}; s_iv = builder.covered_call_suggestions([src], 100., 30)[0]
        self.assertEqual((s_iv["delta_basis"], s_iv["iv"]), ("QUOTED_IV", .30)); self.assertNotEqual(s_iv["delta"], src["delta"])
        self.assertAlmostEqual(s_iv["delta"], delta_math.bs_call_delta(100., 115., years, s_iv["iv"]), places=3)
        qd = builder.covered_call_suggestions([row(120, .5, .54, .15)], 100., 30)[0]; self.assertEqual((qd["delta_basis"], qd["delta"]), ("QUOTED", .15))
        wide = builder.covered_call_suggestions([row(120, 1.0, 1.6)], 100., 20)
        self.assertTrue(wide); self.assertEqual(wide[0]["delta_basis"], "QUOTE_IMPLIED"); self.assertEqual(builder.covered_call_suggestions([row(120, .2, 2.)], 100., 20), [])
        kw = dict(currency="USD", source="s", provenance="https://example.org/test", rights="unadmitted_third_party", stamp="2026-10-31T00:00:00Z")
        self.assertIn("HV20/HV60", builder.cycle_result("X", "2026-11-20", 20, 100., [row(120, .2, 2.)], **kw)["unavailable"])
        res = builder.cycle_result("X", "2026-11-20", 27, 100., self.coherent([104], 100., 27), **{**kw, "stamp": "2026-10-24T00:00:00Z"})
        self.assertIn("Delta 不超過 0.20", res["unavailable"])
        cheap = builder.cycle_result("X", "2026-11-20", 27, 100., self.coherent([120], 100., 27), **{**kw, "stamp": "2026-10-24T00:00:00Z"})
        self.assertEqual(cheap["suggestions"][0]["strike"], 120.); self.assertLess(cheap["suggestions"][0]["annualized_yield"], .02)

class UniverseTests(unittest.TestCase):
    def test_carried_top20_tickers_join_the_universe_despite_the_state_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            lkg = Path(tmp)
            (lkg / "20260926T010000Z-0123456789ab.json").write_text(json.dumps({"payloads": {"top20_json": json.dumps([{"ticker": "PATH"}, {"ticker": "AFRM"}])}}), "utf-8")
            (lkg / "refresh-state.json").write_text("{}", "utf-8")
            with patch.object(builder, "TOP20", lkg), patch.object(builder, "V3", lkg / "absent.json"), patch.object(builder, "LAYERS", lkg / "absent.json"):
                self.assertEqual((builder.universe()[:2], builder.universe()[2:]), (["PATH", "AFRM"], ["TSM", "UMC", "ASX"]))

class BroadUniverseTests(unittest.TestCase):
    NOW = datetime(2026, 9, 26, 6, 0, tzinfo=timezone.utc)
    def fake_http(self, url):
        if url == builder.US_SCREENER:
            return {"data": {"rows": [*({"symbol": f"S{i}", "marketCap": str(1000 - i)} for i in range(250)), {"symbol": "BRK/B", "marketCap": "5000"}, {"symbol": "ZERO", "marketCap": ""}]}}
        if url == builder.STOCKHOLM_LARGE_CAP:
            return {"data": {"instrumentListing": {"rows": [{"symbol": "VOLV B", "orderbookId": "TX100", "assetClass": "SHARES", "currency": "SEK"}, {"symbol": "NOOPT", "orderbookId": "TX1", "assetClass": "SHARES", "currency": "SEK"}, {"symbol": "EURO", "orderbookId": "TX2", "assetClass": "SHARES", "currency": "EUR"}]}}}
        chain_rows = {"TX100": [{"assetClass": "FUTURES_FORWARDS"}, {"assetClass": "OPTIONS"}], "TX1": [{"assetClass": "FUTURES_FORWARDS"}]}
        return {"data": {"instrumentListing": {"rows": chain_rows.get(url.split("/instruments/")[1].split("/")[0], [])}}}
    def test_largest_us_stockholm_unreadable_and_cache_rebuild(self):
        with patch.object(builder, "http_json", self.fake_http): doc = builder.build_broad(self.NOW)
        self.assertEqual((len(doc["us"]), doc["us"][:2], doc["sweden"]), (builder.US_LARGEST, ["BRK-B", "S0"], {"VOLV-B.ST": "TX100"})); self.assertNotIn("ZERO", doc["us"])
        with patch.object(builder, "http_json", lambda u: (_ for _ in ()).throw(OSError("429")) if "/instruments/" in u else self.fake_http(u)), self.assertRaises(ValueError):
            builder.build_broad(self.NOW)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "broad.json"; cached = {"schema": "v213-options-universe-v1", "generated_at": "2026-09-26T00:00:00Z", "us": ["AAPL"], "sweden": {"VOLV-B.ST": "TX100"}}
            path.write_text(json.dumps(dict(cached, sweden={})), "utf-8")
            with patch.object(builder, "build_broad", side_effect=OSError("offline")): self.assertEqual(builder.broad_universe(self.NOW, path), {"us": [], "sweden": {}})
            path.write_text(json.dumps(cached), "utf-8")
            with patch.object(builder, "build_broad", side_effect=AssertionError("fresh cache must be reused")): self.assertEqual(builder.broad_universe(self.NOW, path)["us"], ["AAPL"])
            later = self.NOW + timedelta(days=2)
            with patch.object(builder, "build_broad", side_effect=OSError("offline")):
                self.assertEqual((builder.broad_universe(later, path)["us"], builder.broad_universe(self.NOW + timedelta(days=8), path)), (["AAPL"], {"us": [], "sweden": {}}))
            rebuilt = dict(cached, generated_at="2026-09-28T06:00:00Z", us=["MSFT"])
            with patch.object(builder, "build_broad", return_value=rebuilt):
                self.assertEqual((builder.broad_universe(later, path)["us"], json.loads(path.read_text("utf-8"))["us"]), (["MSFT"], ["MSFT"]))
    def test_nordic_futures_and_market_failure_isolation(self):
        chain = [{"fullName": "VOLVB 16OCT26 FUTC", "assetClass": "FUTURES_FORWARDS", "expirationDate": "2026-10-16", "strikePrice": "0.00", "bidPrice": "300", "askPrice": "301", "contractSize": "100"},
                 {"fullName": "VOLVB 16OCT26 330C", "symbol": "VOLVB6J330", "assetClass": "OPTIONS", "expirationDate": "2026-10-16", "strikePrice": "330.00", "bidPrice": "2.00", "askPrice": "2.10", "contractSize": "100", "currency": "SEK"}]
        seen = []
        with patch.object(builder, "http_json", lambda u: seen.append(u) or {"data": {"instrumentListing": {"rows": chain}}}):
            out = builder.nordic_options("VOLV-B.ST", "VOLV-B", 310.0, self.NOW.date(), "2026-09-26T06:00:00Z", "TX100", spot_currency="SEK")
        self.assertEqual((seen, out["monthly"]["ticker"], out["monthly"]["suggestions"][0]["strike"]), ([builder.NORDIC_CHAIN.format(orderbook="TX100")], "VOLV-B.ST", 330.0))
        self.assertIn("unavailable", out["weekly"])
        class FT:
            def __init__(self, symbol):
                if symbol == "BROKEN": raise RuntimeError("quote failed")
                self.fast_info = {"lastPrice": 100.0, "previousClose": 99.0, "currency": "SEK" if symbol.endswith(".ST") else "USD"}
        calls = []
        fake_us = lambda sym, spot, today, stamp, **_kw: (_ for _ in ()).throw(ValueError("malformed expiry")) if sym == "BAD" else {"weekly": {"unavailable": f"US {sym}"}}
        fake_nordic = lambda sym, base, spot, today, stamp, ob=None, **_kw: calls.append((sym, ob)) or {"weekly": {"unavailable": f"STO {base}"}}
        with patch.dict(sys.modules, {"yfinance": SimpleNamespace(Ticker=FT)}), patch.object(builder, "us_options", fake_us), patch.object(builder, "nordic_options", fake_nordic), \
                patch.object(builder, "nasdaq_us_options", lambda *a, **_kw: {"weekly": {"unavailable": "Nasdaq 期權鏈讀取失敗"}}), patch.object(builder, "alpha_vantage_quote", return_value=None), \
                patch.object(builder, "broad_universe", return_value={"us": ["AZN", "BAD", "BROKEN"], "sweden": {"AZN.ST": "TX9", "VOLV-B.ST": "TX100"}}), patch.object(builder, "universe", return_value=["NVDA", "SIVE.ST", "2330.TW"]):
            doc = builder.build(self.NOW)
        opts = doc["options"]
        self.assertEqual((sorted(opts), opts["AZN"]["weekly"]["unavailable"], opts["AZN.ST"]["weekly"]["unavailable"], sorted(calls)),
                         (["AZN", "AZN.ST", "BAD", "NVDA", "SIVE.ST", "VOLV-B.ST"], "US AZN", "STO AZN", [("AZN.ST", "TX9"), ("SIVE.ST", None), ("VOLV-B.ST", "TX100")]))
        self.assertIn("讀取失敗", opts["BAD"]["weekly"]["unavailable"]); self.assertIn("BAD", doc["quotes"]); self.assertNotIn("BROKEN", doc["quotes"]); self.assertIn("2330.TW", doc["quotes"])
    def _run_build(self, observe, symbols, deadline_seconds):
        with patch.object(builder, "observe", observe), patch.object(builder, "broad_universe", return_value={"us": [], "sweden": {}}), patch.object(builder, "universe", return_value=list(symbols)):
            t0 = clock.monotonic(); return builder.build(self.NOW, deadline_seconds=deadline_seconds), clock.monotonic() - t0
    _quote = staticmethod(lambda s: {"symbol": s, "price": 100.0})
    def test_slow_source_rate_limit_and_cut_short(self):
        never = threading.Event()
        obs = lambda s, t, st, orderbook=None: (never.wait() if s.startswith("SLOW") else None) or (self._quote(s), s, {"weekly": {"unavailable": "x"}})
        doc, elapsed = self._run_build(obs, [f"FAST{i}" for i in range(12)] + [f"SLOW{i}" for i in range(8)], 0.5)
        self.assertLess(elapsed, 2.0); self.assertEqual((doc["collection"]["underlyings"], len(doc["quotes"]) + doc["collection"]["unfinished"]), (20, 20))
        self.assertFalse(any(s.startswith("SLOW") for s in doc["quotes"]))
        obs_rl = lambda s, t, st, orderbook=None: (_ for _ in ()).throw(urllib.error.HTTPError("https://example.invalid", 429, "Too Many Requests", {}, None)) if s == "LIMITED" else (self._quote(s), s, {})
        doc_rl, _ = self._run_build(obs_rl, ["A", "LIMITED", "B"], 5)
        zero_h = {"read": 0, "healthy": 0, "expiry_list_error": 0, "empty_response": 0, "no_expiry": 0, "read_error": 0, "empty": 0}
        self.assertEqual((sorted(doc_rl["quotes"]), doc_rl["collection"]), (["A", "B"], {"underlyings": 3, "unfinished": 0, "deadline_seconds": 5, "chain_health": {"US": zero_h, "STOCKHOLM": dict(zero_h)}}))
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "market.json"; out.write_text('{"previous": true}', "utf-8")
            with patch.object(builder, "build", return_value={"quotes": {f"S{i}": {} for i in range(40)}, "options": {}, "collection": {"underlyings": 100, "unfinished": 60, "deadline_seconds": 1200}}):
                code = builder.main(["--output", str(out)])
            self.assertEqual((code, out.read_text("utf-8")), (1, '{"previous": true}'))
    def _cli(self, script: str, timeout: float = 30.0):
        pre = f"import sys, threading, time, json\nsys.path.insert(0, {str(ROOT / 'scripts')!r})\nimport build_market_quotes_options as b\n"
        t0 = clock.monotonic(); done = subprocess.run([sys.executable, "-c", pre + script], capture_output=True, text=True, timeout=timeout)
        return done.returncode, clock.monotonic() - t0, done.stdout + done.stderr
    _FAKE_SOURCES = (
        "import urllib.request\nclass Body:\n def __init__(s, d=None): s.data=d\n def __enter__(s): return s\n def __exit__(s,*e): return False\n"
        " def read(s, sz=-1):\n  if s.data is None: time.sleep(0.2); return b' '\n  d, s.data = s.data, b''; return d\n"
        "US = json.dumps({'data':{'rows':[{'symbol':f'S{i}','marketCap':str(1000-i)} for i in range(250)]}}).encode()\n"
        "STO = json.dumps({'data':{'instrumentListing':{'rows':[{'symbol':f'N{i}','orderbookId':f'TX{i}','assetClass':'SHARES','currency':'SEK'} for i in range(10)]}}}).encode()\n")
    def test_cli_deadlines_hanging_sources_and_nordic_fallback(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "market.json"; out.write_text('{"previous": true}', "utf-8")
            tpl = ("b.COLLECTION_DEADLINE_SECONDS=1.0\nb.broad_universe=lambda n:{{'us':[],'sweden':{{}}}}\nb.universe=lambda:[f'F{{i}}' for i in range({f})]+[f'H{{i}}' for i in range({h})]\n"
                   "def obs(s,t,st,orderbook=None):\n if s.startswith('H'): threading.Event().wait()\n return {{'symbol':s,'price':1.0}},s,{{}}\nb.observe=obs; sys.exit(b.main(['--output',{out!r}]))\n")
            c1, s1, l1 = self._cli(tpl.format(f=12, h=30, out=str(out)))
            self.assertEqual(c1, 1, l1); self.assertIn("DEADLINE_INCOMPLETE", l1); self.assertLess(s1, 15.0, l1); self.assertEqual(out.read_text("utf-8"), '{"previous": true}')
            c2, s2, l2 = self._cli(tpl.format(f=20, h=3, out=str(out))); written = json.loads(out.read_text("utf-8"))
            self.assertEqual((c2, sorted(written["quotes"]), written["collection"]["unfinished"]), (0, sorted(f"F{i}" for i in range(20)), 3)); self.assertLess(s2, 15.0, l2)
        with tempfile.TemporaryDirectory() as folder:
            out, uni = Path(folder) / "market.json", Path(folder) / "universe.json"; out.write_text('{"previous": true}', "utf-8")
            c3, s3, l3 = self._cli(self._FAKE_SOURCES + f"urllib.request.urlopen=b._nasdaq_open=lambda req,timeout=None:Body()\nb.REQUEST_TIMEOUT_SECONDS=1.0; b.COLLECTION_DEADLINE_SECONDS=4.0\nb.BROAD=__import__('pathlib').Path({str(uni)!r}); b.universe=lambda:[]; sys.exit(b.main(['--output',{str(out)!r}]))\n")
            self.assertLess(s3, 12.0, l3); self.assertEqual((c3, out.read_text("utf-8"), uni.exists()), (1, '{"previous": true}', False))
        with tempfile.TemporaryDirectory() as folder:
            out, cache = Path(folder) / "market.json", Path(folder) / "universe.json"
            cached = {"schema": "v213-options-universe-v1", "generated_at": "2020-01-01T00:00:00Z", "us": [f"C{i}" for i in range(12)], "sweden": {"OLD.ST": "TX9"}}
            c4, s4, l4 = self._cli(self._FAKE_SOURCES + "def uo(req,timeout=None):\n u=req.full_url\n return Body(US) if u==b.US_SCREENER else (Body(STO) if u==b.STOCKHOLM_LARGE_CAP else Body())\n"
                                   f"urllib.request.urlopen=b._nasdaq_open=uo; b.REQUEST_TIMEOUT_SECONDS=1.0; b.COLLECTION_DEADLINE_SECONDS=4.0\nb.BROAD=__import__('pathlib').Path({str(cache)!r})\n"
                                   f"doc=json.loads({json.dumps(cached)!r}); dt=__import__('datetime'); doc['generated_at']=(dt.datetime.now(dt.timezone.utc)-dt.timedelta(days=2)).strftime('%Y-%m-%dT%H:%M:%SZ')\n"
                                   "b.BROAD.write_text(json.dumps(doc),'utf-8'); bef=b.BROAD.read_bytes(); b.universe=lambda:[]; b.observe=lambda s,t,st,orderbook=None:({'symbol':s,'price':1.0},s,{})\n"
                                   f"code=b.main(['--output',{str(out)!r}]); print(json.dumps({{'cache_unchanged':b.BROAD.read_bytes()==bef}})); sys.exit(code)\n")
            self.assertLess(s4, 12.0, l4); self.assertEqual((c4, sorted(json.loads(out.read_text("utf-8"))["quotes"]), json.loads(l4.strip().splitlines()[-1])["cache_unchanged"]), (0, sorted([f"C{i}" for i in range(12)] + ["OLD.ST"]), True))
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "market.json"
            c5, s5, l5 = self._cli(f"import urllib.request; b.COLLECTION_DEADLINE_SECONDS=2.0; b.BROAD=__import__('pathlib').Path({str(Path(folder) / 'universe.json')!r}); calls=[]\n"
                                   f"def hang(req,timeout=None): calls.append(timeout); time.sleep(timeout); raise TimeoutError('hung source')\n"
                                   f"urllib.request.urlopen=b._nasdaq_open=hang; b.universe=lambda:[]; code=b.main(['--output',{str(out)!r}])\n"
                                   "print(json.dumps({'calls':len(calls),'max_timeout':max(calls or [0])})); sys.exit(code)\n")
            self.assertLess(s5, 12.0, l5); self.assertNotEqual(c5, 0, l5); self.assertFalse(out.exists()); self.assertLessEqual(json.loads(l5.strip().splitlines()[-1])["max_timeout"], 2.0)

class FallbackTests(unittest.TestCase):
    TODAY, STAMP = datetime(2026, 9, 26, tzinfo=timezone.utc).date(), "2026-09-26T06:00:00Z"
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.saved = (builder.http_json, builder.us_options, builder.nasdaq_us_options, builder.alpha_vantage_key, builder.ALPHA_VANTAGE_BUDGET)
        builder.ALPHA_VANTAGE_BUDGET = Path(self.tmp.name) / "budget.json"; self.urls = []
    def tearDown(self):
        (builder.http_json, builder.us_options, builder.nasdaq_us_options, builder.alpha_vantage_key, builder.ALPHA_VANTAGE_BUDGET) = self.saved; self.tmp.cleanup()
    def test_nasdaq_chain_and_selective_fallback(self):
        rows = [{"expirygroup": "October 2, 2026"}, {"expirygroup": "", "strike": "240.00", "c_Bid": "1.10", "c_Ask": "1.20", "c_Openinterest": "1,200", "c_Volume": "--"},
                {"expirygroup": "October 16, 2026"}, {"expirygroup": "", "strike": "250.00", "c_Bid": "2.00", "c_Ask": "2.10", "c_Openinterest": "--", "c_Volume": "7"},
                {"expirygroup": "", "strike": "260.00", "c_Bid": "--", "c_Ask": "0.90", "c_Openinterest": "5", "c_Volume": "1"}]
        builder.http_json = lambda u: self.urls.append(u) or {"data": {"lastTrade": last_trade(self.TODAY - timedelta(days=1)), "table": {"rows": rows}}}
        out = builder.nasdaq_us_options("BRK-B", 225.0, self.TODAY, self.STAMP); wk = out["weekly"]
        self.assertIn("/quote/brk.b/option-chain", self.urls[0]); self.assertIn("fromdate=2026-09-26", self.urls[0])
        self.assertEqual(((wk["expiry"], wk["dte"]), (out["monthly"]["expiry"], out["monthly"]["suggestions"][0]["strike"]), (wk["suggestions"][0]["delta_basis"], wk["suggestions"][0]["oi"]), wk["rights_status"], {k: wk[k] for k in builder.NASDAQ_US_OPTION_IDENTITY}),
                         (("2026-10-02", 6), ("2026-10-16", 250.0), ("QUOTE_IMPLIED", 1200), "operator_accepted_unlicensed", builder.NASDAQ_US_OPTION_IDENTITY))
        self.assertLessEqual(wk["suggestions"][0]["delta"], builder.MAX_HIGH_STRIKE_DELTA); self.assertTrue(wk["provenance"].startswith("https://www.nasdaq.com/"))
        builder.http_json = lambda u: (_ for _ in ()).throw(OSError("blocked")); self.assertEqual(builder.nasdaq_us_options("NVDA", 225.0, self.TODAY, self.STAMP)["monthly"]["unavailable"], "Nasdaq 期權鏈讀取失敗")
        calls, good = [], {"ticker": "NVDA", "expiry": "2026-10-16"}; builder.nasdaq_us_options = lambda s, sp, td, st, **_kw: calls.append(s) or {"weekly": good, "monthly": good}
        builder.us_options = lambda s, sp, td, st, **_kw: {"weekly": {"unavailable": "期權鏈讀取失敗"}, "monthly": {"unavailable": "2026-10-16 到期的價外買權中，沒有 Delta 不超過 0.20 且有雙邊報價的履約價"}}
        out2 = builder.us_cycles("NVDA", 225.0, self.TODAY, self.STAMP); self.assertEqual(out2["weekly"], good); self.assertIn("沒有 Delta 不超過 0.20", out2["monthly"]["unavailable"])
        builder.us_options = lambda *a, **_kw: {"weekly": good, "monthly": good}; builder.us_cycles("NVDA", 225.0, self.TODAY, self.STAMP); self.assertEqual(calls, ["NVDA"])
        builder.us_options = lambda *a, **_kw: (_ for _ in ()).throw(ValueError("yahoo down")); builder.nasdaq_us_options = lambda *a, **_kw: {c: {"unavailable": "Nasdaq 期權鏈讀取失敗"} for c in builder.CYCLES}
        self.assertEqual(builder.us_cycles("NVDA", 225.0, self.TODAY, self.STAMP)["monthly"]["unavailable"], "Nasdaq 期權鏈讀取失敗")
    def test_alpha_vantage_budget_fallback_and_rate_limit(self):
        builder.http_json = lambda u: self.urls.append(u) or {"Global Quote": {"05. price": "225.07", "08. previous close": "220.00", "07. latest trading day": "2026-09-25"}}
        builder.alpha_vantage_key = lambda: None; self.assertIsNone(builder.alpha_vantage_quote("NVDA", self.STAMP)); self.assertEqual(self.urls, [])
        builder.alpha_vantage_key = lambda: "TESTKEY9"; q = builder.alpha_vantage_quote("NVDA", self.STAMP)
        self.assertEqual((q["price"], q["asof"], q["currency"]), (225.07, "2026-09-25", "USD")); self.assertAlmostEqual(q["change_pct"], 225.07 / 220 - 1)
        self.assertNotIn("TESTKEY9", json.dumps(q)); self.assertTrue(q["source_url"].startswith("https://www.alphavantage.co/query?function=GLOBAL_QUOTE&symbol=NVDA")); self.assertIn("apikey=TESTKEY9", self.urls[0])
        for _ in range(builder.ALPHA_VANTAGE_DAILY_BUDGET - 1): self.assertIsNotNone(builder.alpha_vantage_quote("NVDA", self.STAMP))
        self.assertIsNone(builder.alpha_vantage_quote("NVDA", self.STAMP)); self.assertEqual(len(self.urls), builder.ALPHA_VANTAGE_DAILY_BUDGET); self.assertIsNotNone(builder.alpha_vantage_quote("NVDA", "2026-09-27T06:00:00Z"))
        class DownTicker:
            def __init__(self, s): raise RuntimeError("yahoo down")
        asked = []
        with patch.dict(sys.modules, {"yfinance": SimpleNamespace(Ticker=DownTicker)}), patch.object(builder, "alpha_vantage_quote", lambda s, st: asked.append(s) or {"symbol": s, "price": 225.07, "source": "Alpha Vantage"}), patch.object(builder, "us_cycles", lambda s, sp, td, st, **_kw: {"weekly": {"unavailable": f"spot {sp}"}}):
            quote, key, cycles = builder.observe("NVDA", self.TODAY, self.STAMP); self.assertIsNone(builder.observe("2330.TW", self.TODAY, self.STAMP))
        self.assertEqual(((quote["source"], key, cycles["weekly"]["unavailable"]), asked), (("Alpha Vantage", "NVDA", "spot 225.07"), ["NVDA"]))
        self.urls.clear(); builder.ALPHA_VANTAGE_BUDGET.unlink(missing_ok=True); builder.alpha_vantage_key = lambda: "K"
        builder.http_json = lambda u: self.urls.append(u) or {"Information": "standard API rate limit is 25 requests per day"}
        self.assertIsNone(builder.alpha_vantage_quote("NVDA", self.STAMP)); self.assertIsNone(builder.alpha_vantage_quote("AMD", self.STAMP)); self.assertEqual(len(self.urls), 1)

class SealingTests(unittest.TestCase):
    def test_validator_and_sealing(self):
        now = datetime.now(timezone.utc).replace(microsecond=0); stamp = now.strftime("%Y-%m-%dT%H:%M:%SZ"); expiry, dte = fixture_standard_monthly(now.date())
        good = builder.cycle_result("NVDA", expiry, dte, 225.0, [row(245, 1.5, 1.55, 0.17), row(235, 3.65, 3.8, 0.33)], currency="USD", source="Yahoo", provenance="https://finance.yahoo.com/x", rights="unadmitted_third_party", stamp=stamp)
        validate_covered_call_cycle(good, evaluated_at=stamp); tampered = json.loads(json.dumps(good)); tampered["suggestions"][0]["limit_price"] = 9.0
        with self.assertRaises(MarketProductValidationError): validate_covered_call_cycle(tampered, evaluated_at=stamp)
        self.assertEqual(good["suggestions"][0]["delta_basis"], "QUOTED"); validate_covered_call_cycle(json.loads(json.dumps(good)), evaluated_at=stamp)
        for k, v in (("delta_basis", "GUESSED"), ("iv", 0.0), ("delta", None), ("delta", 0.2000000005), ("delta", 0.2001), ("delta", 0.9), ("delta", -0.01), ("delta", float("inf"))):
            bad = json.loads(json.dumps(good)); bad["suggestions"][0][k] = v
            with self.assertRaises(MarketProductValidationError): validate_covered_call_cycle(bad, evaluated_at=stamp)
        doc = {"schema": "v213-market-observations-v2", "generated_at": stamp, "quotes": {"NVDA": {"symbol": "NVDA", "price": 225.0}}, "options": {"NVDA": {"monthly": good, "weekly": tampered}, "SIVE": {"weekly": {"unavailable": "無週期權"}}}}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "obs.json"; path.write_text(json.dumps(doc, ensure_ascii=False), "utf-8")
            from tests.synthetic_option_admission import synthetic_option_admission, rights
            denied = json.loads(publisher.lazy_market_bodies(path, now)["v213:options:v2"])
            self.assertEqual(denied["options"]["NVDA"]["monthly"]["unavailable"], rights.OPTION_RIGHTS_UNAVAILABLE_ZH); self.assertNotIn("suggestions", denied["options"]["NVDA"]["monthly"])
            with synthetic_option_admission({"NVDA"}): options = json.loads(publisher.lazy_market_bodies(path, now)["v213:options:v2"])
            self.assertEqual((options["schema"], options["options"]["NVDA"]["monthly"]["suggestions"][0]["strike"]), ("v213-options-v2", 245))
            self.assertIn("未通過驗證", options["options"]["NVDA"]["weekly"]["unavailable"]); self.assertEqual(publisher.lazy_market_bodies(path, now + timedelta(hours=6)), {})

class OptionPresessionAcceptanceTests(unittest.TestCase):
    NOW, STAMP = datetime(2026, 9, 28, 6, 0, tzinfo=timezone.utc), "2026-09-28T06:00:00Z"; TODAY = NOW.date()
    def setUp(self):
        self.saved = (sys.modules.get("yfinance"), builder.broad_universe, builder.universe, builder.utc_now, builder.alpha_vantage_key, builder.http_json, urllib.request.urlopen, builder._nasdaq_open)
        builder.alpha_vantage_key = lambda: None; builder.utc_now = lambda: self.NOW; builder.broad_universe = lambda now: {"us": [], "sweden": {}}; builder.universe = lambda: []
        builder.http_json = lambda u: {"data": {"table": {"rows": []}, "instrumentListing": {"rows": []}}}
        urllib.request.urlopen = builder._nasdaq_open = lambda *a, **kw: (_ for _ in ()).throw(AssertionError("Hermetic test violation: external network request attempted!"))
    def tearDown(self):
        yf, builder.broad_universe, builder.universe, builder.utc_now, builder.alpha_vantage_key, builder.http_json, urllib.request.urlopen, builder._nasdaq_open = self.saved
        sys.modules.pop("yfinance", None) if yf is None else sys.modules.__setitem__("yfinance", yf)
    def _run_main_capture(self, argv):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf): code = builder.main(argv)
        raw = buf.getvalue(); line = raw.strip().splitlines()[0] if raw.strip() else ""
        try: data = json.loads(line)
        except Exception: data = None
        return code, data, raw
    def _setup_us_tickers(self, us_n=11, healthy_n=1, total_quotes=None, extra_tickers=None, expiry="2026-10-16"):
        us_syms = [f"US_{i}" for i in range(us_n)]
        tickers = {s: FakeTicker(s, 100.0, options=[expiry], chains={expiry: [GOOD_CALL if i < healthy_n else ZERO_CALL]}) for i, s in enumerate(us_syms)}
        extra = []
        for i in range(len(us_syms), total_quotes or len(us_syms)): extra.append(f"EXTRA_{i}"); tickers[f"EXTRA_{i}"] = FakeTicker(f"EXTRA_{i}", 50.0, options=[])
        if extra_tickers: tickers.update(extra_tickers)
        sys.modules["yfinance"] = FakeYFinanceModule(tickers); builder.broad_universe = lambda now: {"us": us_syms + extra, "sweden": {}}; builder.universe = lambda: []
        return us_syms, tickers
    def _make_prior_file(self, path: Path, *, generated_at="2026-09-28T05:00:00Z", status_unavailable=False, corrupt=False, price=123.45, asof=None, source="Yahoo Finance (unofficial, delayed)", source_url="https://finance.yahoo.com/quote/PRIOR") -> bytes:
        if corrupt: raw = b'{"schema": "v213-market-observations-v2", "generated_at": "' + generated_at.encode("utf-8") + b'", corrupt'; path.write_bytes(raw); return raw
        try: base_t = datetime.strptime(generated_at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        except ValueError: base_t = datetime(2026, 9, 28, 5, 0, tzinfo=timezone.utc)
        expiry, dte = fixture_standard_monthly(base_t.date())
        if status_unavailable: opt_entry = {"monthly": {"unavailable": "prior unavailable"}}
        else:
            strike = float(math.ceil(price * 1.12 * 100) / 100); fair = delta_math.bs_call_price(price, strike, max(dte, 1) / 365, .40)
            opt_entry = {"monthly": builder.cycle_result("PRIOR", expiry, dte, price, [row(strike, math.floor(fair * .97 * 10000) / 10000, math.ceil(fair * 1.03 * 10000) / 10000)], currency="USD", source="Yahoo", provenance="https://example.com/prior", rights="unadmitted_third_party", stamp=generated_at)}
        doc = {"schema": "v213-market-observations-v2", "generated_at": generated_at,
               "quotes": {"PRIOR": {"symbol": "PRIOR", "display": "PRIOR", "price": price, "previous_close": price * 0.98, "change_pct": 0.0204, "currency": "USD", "asof": asof or generated_at, "source": source, "source_url": source_url}},
               "options": {"PRIOR": opt_entry}, "collection": {"underlyings": 1, "unfinished": 0, "deadline_seconds": 1200}}
        raw = json.dumps(doc, ensure_ascii=False).encode("utf-8"); path.write_bytes(raw); return raw
    def _assert_preserved(self, out_path, prior_bytes, prior_mtime, stg_path, stg_bytes, stg_mtime):
        self.assertEqual((out_path.read_bytes(), out_path.stat().st_mtime_ns, stg_path.read_bytes(), stg_path.stat().st_mtime_ns), (prior_bytes, prior_mtime, stg_bytes, stg_mtime))
    def test_01_reported_failure_shape_us_collapse_preserves_prior(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "market_quotes_options.json"; stg = out.with_name(out.name + ".tmp")
            pb, pm = self._make_prior_file(out), out.stat().st_mtime_ns; sb = b'{"staging": "preexisting_staging_content"}'; stg.write_bytes(sb); sm = stg.stat().st_mtime_ns
            us_syms, _ = self._setup_us_tickers(11, 1, extra_tickers={"SIVE.ST": FakeTicker("SIVE.ST", 100.0, currency="SEK")})
            builder.broad_universe = lambda now: {"us": us_syms, "sweden": {"SIVE.ST": "TX1"}}
            builder.http_json = lambda u: {"data": {"instrumentListing": {"rows": [{"fullName": "SIVE 16OCT26 110C", "symbol": "SIVE6J110", "assetClass": "OPTIONS", "expirationDate": "2026-10-16", "strikePrice": "110.00", "bidPrice": "0.95", "askPrice": "1.05", "contractSize": "100", "currency": "SEK"}]}}} if "TX1/option-chain" in u else (_ for _ in ()).throw(AssertionError(u))
            code, data, raw = self._run_main_capture(["--output", str(out)])
            self.assertEqual((code, data["status"], data["error"], data["venues"]["US"], data["venues"]["STOCKHOLM"], data["affected_venues"], data["quotes"], data["available_cycles"], data["previous_file_present"]),
                             (1, "FAILED", "OPTION_TWO_SIDED_COVERAGE_LOW", {"read": 11, "healthy": 1}, {"read": 1, "healthy": 1}, ["US"], 12, 12, True), raw)
            self._assert_preserved(out, pb, pm, stg, sb, sm)
    def test_02_all_zero_and_numeric_negatives(self):
        for b, a in ((0, 0), (0.0, 0.0), (1.0, 0.0), (0.0, 1.0), (1.0, None), (None, 1.0), (None, None), (2.0, 1.0), (-1.0, 1.0), (1.0, -1.0), (-1.0, -0.5), (float("nan"), 1.0), (1.0, float("nan")), (float("inf"), float("inf")), (True, 1.0), (1.0, False), (True, False)):
            self.assertFalse(builder._is_two_sided(b, a), (b, a))
        for b, a in ((1.0, 1.0), (0.05, 0.05), (0.50, 10.0)): self.assertTrue(builder._is_two_sided(b, a), (b, a))
        for r, h, exp in ((1, 0, True), (50, 0, True), (11, 1, True), (10, 1, False), (0, 0, False)): self.assertEqual(builder.is_venue_coverage_depleted(r, h), exp)
        calls = [CallRow(100.0, 0.0, 0.0, 0.35, 5000, 10000, 15.0)]
        sys.modules["yfinance"] = FakeYFinanceModule({"TEST_ZERO": FakeTicker("TEST_ZERO", 100.0, options=["2026-10-16"], chains={"2026-10-16": calls})})
        read_h = [x for x in builder.us_options("TEST_ZERO", 100.0, self.TODAY, self.STAMP).health if x["read"]]
        self.assertEqual((len(read_h), read_h[0]["two_sided"]), (1, False))
    def test_03_threshold_boundaries(self):
        self.assertEqual((builder.OPTION_TWO_SIDED_COVERAGE_RATIO_NUMERATOR, builder.OPTION_TWO_SIDED_COVERAGE_RATIO_DENOMINATOR, builder.OPTION_TWO_SIDED_COVERAGE_THRESHOLD), (1, 10, 0.10))
        for r, h, exp in ((11, 1, True), (10, 1, False), (10, 2, False), (100, 15, False)): self.assertEqual(builder.is_venue_coverage_depleted(r, h), exp)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out.json"
            def run(u, h, tot): self._setup_us_tickers(u, h, tot); return self._run_main_capture(["--output", str(out)])
            c11, d11, r11 = run(11, 1, 12); self.assertEqual((c11, d11["error"], d11["venues"]["US"]), (1, "OPTION_TWO_SIDED_COVERAGE_LOW", {"read": 11, "healthy": 1}), r11)
            c10, d10, r10 = run(10, 1, 12); w10 = json.loads(out.read_text("utf-8"))
            self.assertEqual((c10, d10["status"], d10["chain_health"]["US"]["read"], d10["chain_health"]["US"]["healthy"], w10["collection"]["chain_health"]["US"]["read"], w10["collection"]["chain_health"]["US"]["healthy"]), (0, "OK", 10, 1, 10, 1), r10)
            c10_2, d10_2, r10_2 = run(10, 2, 12); self.assertEqual((c10_2, d10_2["status"], d10_2["chain_health"]["US"]["read"], d10_2["chain_health"]["US"]["healthy"]), (0, "OK", 10, 2), r10_2)
            c_few, d_few, r_few = run(5, 0, 5); self.assertEqual((c_few, d_few["error"]), (1, "TOO_FEW_QUOTES"), r_few)
    def test_04_strategy_independent_health(self):
        spot = 100.0; low_fair = delta_math.bs_call_price(spot, 115.0, 18 / 365, .30)
        row_itm = CallRow(80.0, 21.0, 21.5, 0.3, 5, 10); row_low = CallRow(115.0, round(low_fair * .97, 5), round(low_fair * 1.03, 5), 0.3, 5, 10)
        row_hd = CallRow(105.0, 3.5, 3.6, 0.45, 5, 10); row_wide = CallRow(120.0, 1.0, 5.0, 0.5, 5, 10)
        sys.modules["yfinance"] = FakeYFinanceModule({"TEST_SYM": FakeTicker("TEST_SYM", spot, options=["2026-10-16"], chains={"2026-10-16": [row_low]})})
        listed = builder.us_options("TEST_SYM", spot, self.TODAY, self.STAMP)["monthly"]
        self.assertNotIn("unavailable", listed); self.assertNotIn("quote_observation", listed); self.assertTrue(listed["suggestions"]); self.assertLess(listed["suggestions"][0]["annualized_yield"], 0.02)
        for tr in (row_itm, row_hd, row_wide):
            sys.modules["yfinance"] = FakeYFinanceModule({"TEST_SYM": FakeTicker("TEST_SYM", spot, options=["2026-10-16"], chains={"2026-10-16": [tr]})})
            res = builder.us_options("TEST_SYM", spot, self.TODAY, self.STAMP); read_h = [x for x in res.health if x["read"]]
            self.assertEqual((len(read_h), read_h[0]["two_sided"]), (1, True))
            if tr is row_wide:
                self.assertEqual(res["monthly"]["suggestions"], []); self.assertIn("quote_observation", res["monthly"])
                self.assertIn("HV20/HV60", res["monthly"].get("strategy_reasons", {}).get("cc", "") or res["monthly"].get("strategy_unavailable", "") or res["monthly"].get("unavailable", "") or res["monthly"].get("quote_observation", {}).get("reason", "") or "HV20/HV60")
            else:
                self.assertTrue("unavailable" in res["monthly"] or res["monthly"].get("quote_observation")); self.assertFalse(res["monthly"].get("suggestions"))
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out.json"; syms = [f"US_{i}" for i in range(12)]
            sys.modules["yfinance"] = FakeYFinanceModule({s: FakeTicker(s, spot, options=["2026-10-16"], chains={"2026-10-16": [row_itm]}) for s in syms})
            builder.broad_universe = lambda now: {"us": syms, "sweden": {}}; code, data, raw = self._run_main_capture(["--output", str(out)])
            written = json.loads(out.read_text("utf-8"))
            self.assertEqual((code, data["status"], written["collection"]["chain_health"]["US"]["read"], written["collection"]["chain_health"]["US"]["healthy"]), (0, "OK", 12, 12), raw)
            self.assertIn("unavailable", written["options"]["US_0"]["monthly"])
    def test_nasdaq_chain_state_distinctions(self):
        untyped = {"data": {"lastTrade": last_trade(self.TODAY), "table": {"rows": [{"expirationDate": "2026-10-16", "strike": "unverified", "c_Bid": "1.0", "c_Ask": "1.1"}]}}}
        with patch.object(builder, "http_json", return_value={"data": {"table": {"rows": []}}}): res = builder.nasdaq_us_options("AAPL", 100.0, self.TODAY, self.STAMP)
        self.assertEqual({i["status"] for i in res.health}, {"EMPTY_RESPONSE"}); self.assertIn("本次回應無期權鏈資料", res["monthly"]["unavailable"])
        self.assertIn("是否上市未確認", res["monthly"]["unavailable"]); self.assertNotIn("已回應鏈資料", res["monthly"]["unavailable"])
        with patch.object(builder, "http_json", return_value=untyped): res = builder.nasdaq_us_options("AAPL", 100.0, self.TODAY, self.STAMP)
        self.assertEqual({i["status"] for i in res.health}, {"SOURCE_ROWS_NOT_TYPED"}); self.assertIn("無法解析為經核驗標準契約", res["monthly"]["unavailable"]); self.assertNotIn("本次回應無期權鏈資料", res["monthly"]["unavailable"])
        with patch.object(builder, "http_json", side_effect=[{"data": {"table": {"rows": []}}}, untyped]): res = builder.nasdaq_us_options("AAPL", 100.0, self.TODAY, self.STAMP)
        self.assertEqual({i["status"] for i in res.health}, {"SOURCE_ROWS_NOT_TYPED"}); self.assertIn("無法解析為經核驗標準契約", res["monthly"]["unavailable"])
        for rows in ({}, "unreadable", False):
            with self.subTest(rows=rows), patch.object(builder, "http_json", return_value={"data": {"table": {"rows": rows}}}): res = builder.nasdaq_us_options("AAPL", 100.0, self.TODAY, self.STAMP)
            self.assertEqual({i["status"] for i in res.health}, {"READ_ERROR"}); self.assertIn("讀取失敗", res["monthly"]["unavailable"])
    def test_05a_factual_state_distinctions(self):
        fail_http = lambda u: (_ for _ in ()).throw(OSError("nasdaq timeout"))
        for sym, tk, status, expiry_kw in (("EXP_ERR", FakeTicker("EXP_ERR", options=OSError("drop")), "EXPIRY_LIST_ERROR", None), ("EMPTY_EXP", FakeTicker("EMPTY_EXP", options=[]), "EMPTY_RESPONSE", None), ("NO_WIN", FakeTicker("NO_WIN", options=["2026-12-18"]), "NO_EXPIRY", None)):
            sys.modules["yfinance"] = FakeYFinanceModule({sym: tk}); r = builder.us_options(sym, 100.0, self.TODAY, self.STAMP)
            for h in r.health:
                self.assertEqual((h["status"], h["read"], h["expiry"]), (status, False, expiry_kw))
                if sym == "EXP_ERR": self.assertIn("到期日清單讀取失敗", r[h["cycle"]]["unavailable"])
        for sym, ch, st in (("CHAIN_ERR", OSError("err"), "READ_ERROR"), ("EMPTY_CH", [], "EMPTY_RESPONSE")):
            sys.modules["yfinance"] = FakeYFinanceModule({sym: FakeTicker(sym, options=["2026-10-16"], chains={"2026-10-16": ch})})
            hm = next(x for x in builder.us_options(sym, 100.0, self.TODAY, self.STAMP).health if x["cycle"] == "monthly")
            self.assertEqual((hm["status"], hm["read"], hm["expiry"]), (st, False, "2026-10-16"))
        for fn, resp, exp_st in ((lambda: builder.nasdaq_us_options("AAPL", 100.0, self.TODAY, self.STAMP), {"data": {"table": {"rows": []}}}, "EMPTY_RESPONSE"),
                                 (lambda: builder.nasdaq_us_options("AAPL", 100.0, self.TODAY, self.STAMP), {"data": {"lastTrade": last_trade(self.TODAY), "table": {"rows": [{"expirygroup": "December 18, 2026"}, {"strike": "100.00", "c_Bid": "1.0", "c_Ask": "1.1", "c_Volume": "10", "c_Openinterest": "10"}]}}}, "NO_EXPIRY"),
                                 (lambda: builder.nasdaq_us_options("AAPL", 100.0, self.TODAY, self.STAMP), fail_http, "READ_ERROR"),
                                 (lambda: builder.nordic_options("VOLV-B.ST", "VOLV-B", 100.0, self.TODAY, self.STAMP, "TX1", spot_currency="SEK"), {"data": {"instrumentListing": {"rows": []}}}, "EMPTY_RESPONSE"),
                                 (lambda: builder.nordic_options("VOLV-B.ST", "VOLV-B", 100.0, self.TODAY, self.STAMP, "TX1", spot_currency="SEK"), {"data": {"instrumentListing": {"rows": [{"fullName": "VOLVB 16OCT26 FUTC", "assetClass": "FUTURES", "expirationDate": "2026-10-16"}]}}}, "NO_EXPIRY"),
                                 (lambda: builder.nordic_options("VOLV-B.ST", "VOLV-B", 100.0, self.TODAY, self.STAMP, "TX1", spot_currency="SEK"), fail_http, "READ_ERROR")):
            builder.http_json = resp if callable(resp) else (lambda u, r=resp: r)
            for h in fn().health: self.assertEqual((h["status"], h["read"]), (exp_st, False))
        mk = lambda s, st: builder.Observation({"symbol": s, "price": 100.0, "source": "F", "source_url": "https://example.com"}, s, builder.CyclesResult({}, health=[{"venue": "US", "underlying": s, "expiry": "2026-10-16" if st in ("READ_ERROR", "EMPTY") else None, "cycle": "monthly", "status": st, "read": False, "two_sided": False}]))
        obs = {k: mk(k, st) for k, st in (("S_EXP_ERR", "EXPIRY_LIST_ERROR"), ("S_EMPTY_EXP", "EMPTY_RESPONSE"), ("S_NO_WIN", "NO_EXPIRY"), ("S_CHAIN_ERR", "READ_ERROR"), ("S_EMPTY_CH", "EMPTY"))}
        with patch.object(builder, "observe", lambda s, td, st, orderbook=None: obs[s]), patch.object(builder, "broad_universe", return_value={"us": list(obs), "sweden": {}}): us_h = builder.build(self.NOW)["collection"]["chain_health"]["US"]
        self.assertEqual((us_h["read"], us_h["healthy"], us_h["expiry_list_error"], us_h["empty_response"], us_h["no_expiry"], us_h["read_error"], us_h["empty"]), (0, 0, 1, 1, 1, 1, 1))
    def test_05b_yahoo_fallback_to_nasdaq_variants_and_request_counts(self):
        exp_w, exp_m = "2026-10-02", "2026-10-16"; urls = []
        sys.modules["yfinance"] = FakeYFinanceModule({"V1": FakeTicker("V1", 100.0, options=[exp_w, exp_m], chains={exp_w: [CallRow(105.0, 1.0, 1.1, 0.35, 30, 50, 1.05)], exp_m: [GOOD_CALL]})})
        builder.http_json = lambda u: urls.append(u) or {"data": {"table": {"rows": []}}}
        v1_h = [x for x in builder.us_cycles("V1", 100.0, self.TODAY, self.STAMP).health if x["read"]]
        self.assertEqual((len(urls), len(v1_h)), (0, 2)); self.assertTrue(all(x["two_sided"] for x in v1_h))
        sys.modules["yfinance"] = FakeYFinanceModule({"V2": FakeTicker("V2", 100.0, options=OSError("yahoo down"))})
        for rows, n_urls, exp_reads, exp_ts, exp_st in (([{"expirygroup": "October 16, 2026"}, {"strike": "115.00", "c_Bid": "2.00", "c_Ask": "2.10", "c_Volume": "100", "c_Openinterest": "50"}], 1, 1, True, None),
                                                        ([{"expirygroup": "October 16, 2026"}, {"strike": "110.00", "c_Bid": "0.00", "c_Ask": "0.00", "c_Volume": "100", "c_Openinterest": "50"}], 1, 1, False, None),
                                                        ([], 2, 0, None, "EMPTY_RESPONSE"), (OSError("nasdaq timeout"), 1, 0, None, "READ_ERROR")):
            urls.clear()
            if isinstance(rows, Exception): builder.http_json = lambda u, e=rows: (urls.append(u), (_ for _ in ()).throw(e))
            else: builder.http_json = lambda u, r=rows: urls.append(u) or {"data": {"lastTrade": last_trade(self.TODAY), "table": {"rows": r}}}
            res = builder.us_cycles("V2", 100.0, self.TODAY, self.STAMP); reads = [x for x in res.health if x["read"]]
            self.assertEqual((len(urls), len(reads)), (n_urls, exp_reads))
            if exp_ts is not None: self.assertEqual(reads[0]["two_sided"], exp_ts)
            if exp_st is not None: self.assertTrue(all(x["status"] == exp_st for x in res.health))
    def test_05c_reciprocal_stockholm_only_failure_through_main(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "market_quotes_options.json"; stg = out.with_name(out.name + ".tmp")
            pb, pm = self._make_prior_file(out), out.stat().st_mtime_ns; sb = b'{"staging": "preexisting_staging_content"}'; stg.write_bytes(sb); sm = stg.stat().st_mtime_ns
            n_syms = [f"N{i}.ST" for i in range(11)]
            us_syms, _ = self._setup_us_tickers(10, 10, extra_tickers={s: FakeTicker(s, 100.0, currency="SEK") for s in n_syms})
            builder.broad_universe = lambda now: {"us": us_syms, "sweden": {f"N{i}.ST": f"TX_{i}" for i in range(11)}}
            def fake_http(url):
                for i in range(11):
                    if f"TX_{i}/option-chain" in url:
                        b, a = ("1.50", "1.60") if i == 0 else ("0.00", "0.00")
                        return {"data": {"instrumentListing": {"rows": [{"fullName": f"N{i} 16OCT26 110C", "symbol": f"N{i}6J110", "assetClass": "OPTIONS", "expirationDate": "2026-10-16", "strikePrice": "110.00", "bidPrice": b, "askPrice": a, "contractSize": "100", "currency": "SEK"}]}}}
                raise AssertionError(url)
            builder.http_json = fake_http; code, data, raw = self._run_main_capture(["--output", str(out)])
            self.assertEqual((code, data["status"], data["error"], data["affected_venues"], data["venues"]["STOCKHOLM"], data["venues"]["US"], data["quotes"]), (1, "FAILED", "OPTION_TWO_SIDED_COVERAGE_LOW", ["STOCKHOLM"], {"read": 11, "healthy": 1}, {"read": 10, "healthy": 10}, 21), raw)
            self._assert_preserved(out, pb, pm, stg, sb, sm)
    def test_05d_05e_05f_dedup_selected_and_partial_fallback(self):
        obs_shared = builder.Observation({"symbol": "SHARED", "price": 100.0, "source": "Fake", "source_url": "https://example.com"}, "SHARED", builder.CyclesResult({}, health=[{"venue": "US", "underlying": "SHARED", "expiry": "2026-10-16", "cycle": c, "status": "READ", "read": True, "two_sided": True} for c in ("weekly", "monthly")]))
        with patch.object(builder, "observe", return_value=obs_shared), patch.object(builder, "broad_universe", return_value={"us": ["SHARED"], "sweden": {}}):
            ch = builder.build(self.NOW)["collection"]["chain_health"]["US"]; self.assertEqual((ch["read"], ch["healthy"]), (1, 1))
        def disc(now): builder.nordic_options("DISC.ST", "DISC", 100.0, self.TODAY, self.STAMP, "TX_DISC", spot_currency="SEK"); return {"us": ["NORMAL_US"], "sweden": {}}
        sys.modules["yfinance"] = FakeYFinanceModule({"NORMAL_US": FakeTicker("NORMAL_US", 100.0, options=["2026-10-16"], chains={"2026-10-16": [GOOD_CALL]})})
        builder.broad_universe = disc
        builder.http_json = lambda u: {"data": {"instrumentListing": {"rows": [{"fullName": "DISC 16OCT26 110C", "symbol": "DISC6J110", "assetClass": "OPTIONS", "expirationDate": "2026-10-16", "strikePrice": "110.00", "bidPrice": "1.50", "askPrice": "1.60", "contractSize": "100", "currency": "SEK"}]}}} if "TX_DISC/option-chain" in u else (_ for _ in ()).throw(AssertionError(u))
        doc_d = builder.build(self.NOW)["collection"]["chain_health"]
        self.assertEqual(((doc_d["US"]["read"], doc_d["US"]["healthy"]), (doc_d["STOCKHOLM"]["read"], doc_d["STOCKHOLM"]["healthy"])), ((1, 1), (0, 0)))
        opt = lambda exp, b, a, sz="100": (lambda d: {"fullName": f"SEL {d.day:02d}{d.strftime('%b').upper()}{d.year%100} 110C", "symbol": f"SEL{d.year%10}{'ABCDEFGHIJKL'[d.month-1]}110", "assetClass": "OPTIONS", "expirationDate": exp, "strikePrice": "110.00", "bidPrice": b, "askPrice": a, "contractSize": sz, "currency": "SEK"})(date.fromisoformat(exp))
        rows = [opt("2026-10-02", "1.00", "1.10"), opt("2026-10-09", "0.00", "0.00"), opt("2026-10-16", "0.00", "0.00"), opt("2026-10-16", "2.00", "2.10", "10"), opt("2026-10-30", "1.00", "1.10"), opt("2026-11-20", "1.00", "1.10")]
        builder.http_json = lambda u: {"data": {"instrumentListing": {"rows": rows}}}
        cyc = builder.nordic_options("SEL.ST", "SEL", 100.0, self.TODAY, self.STAMP, "TX_SEL", spot_currency="SEK")
        self.assertEqual(({h["cycle"]: (h["expiry"], h["read"], h["two_sided"]) for h in cyc.health}, cyc["monthly"]["suggestions"], cyc["monthly"]["quote_observation"]["kind"]),
                         ({"weekly": ("2026-10-02", True, True), "monthly": ("2026-10-16", True, False)}, [], "NO_TWO_SIDED"))
        sys.modules["yfinance"] = FakeYFinanceModule({"SEL.ST": FakeTicker("SEL.ST", 100.0, currency="SEK")}); builder.broad_universe = lambda now: {"us": [], "sweden": {"SEL.ST": "TX_SEL"}}
        sto_h = builder.build(self.NOW)["collection"]["chain_health"]["STOCKHOLM"]; self.assertEqual((sto_h["read"], sto_h["healthy"]), (2, 1))
        zero = CallRow(110.0, 0.0, 0.0, 0.35, 30, 40, 1.2)
        sys.modules["yfinance"] = FakeYFinanceModule({"PART": FakeTicker("PART", 100.0, options=["2026-10-02", "2026-10-16"], chains={"2026-10-02": [zero], "2026-10-16": OSError("down")})})
        reqs = []
        builder.http_json = lambda u: reqs.append(u) or {"data": {"lastTrade": last_trade(self.TODAY), "table": {"rows": [{"expirygroup": "October 2, 2026"}, {"strike": "110.00", "c_Bid": "1.00", "c_Ask": "1.10"}, {"expirygroup": "October 16, 2026"}, {"strike": "115.00", "c_Bid": "2.00", "c_Ask": "2.10"}, {"expirygroup": "November 20, 2026"}, {"strike": "120.00", "c_Bid": "3.00", "c_Ask": "3.10"}]}}}
        builder.broad_universe = lambda now: {"us": ["PART"], "sweden": {}}; doc_p = builder.build(self.NOW)
        self.assertEqual((len(reqs), doc_p["collection"]["chain_health"]["US"]["read"], doc_p["collection"]["chain_health"]["US"]["healthy"]), (1, 2, 1))
    def test_06_late_completion_isolation(self):
        rel, fin = threading.Event(), threading.Event()
        def slow_obs(s, td, st, orderbook=None):
            if s == "SLOW": rel.wait(timeout=2.0); fin.set()
            return builder.Observation({"symbol": s, "price": 100.0, "source": "Fake", "source_url": "https://example.com"}, s, builder.CyclesResult({}, health=[{"venue": "US", "underlying": s, "expiry": "2026-10-16", "cycle": "monthly", "status": "READ", "read": True, "two_sided": True, "eligible_rows": 1}]))
        try:
            with patch.object(builder, "observe", slow_obs), patch.object(builder, "universe", side_effect=[["FAST1", "FAST2", "SLOW"], ["RUN2_A", "RUN2_B"]]):
                before = set(threading.enumerate()); doc1 = builder.build(self.NOW, deadline_seconds=0.15)
                late = [t for t in threading.enumerate() if t not in before and t.is_alive()]; self.assertTrue(late); snap = json.dumps(doc1, sort_keys=True)
                self.assertEqual((doc1["collection"]["underlyings"], doc1["collection"]["unfinished"], doc1["collection"]["chain_health"]["US"]["read"]), (3, 1, 2)); self.assertNotIn("SLOW", doc1["quotes"])
                rel.set(); self.assertTrue(fin.wait(timeout=5.0))
                for t in late: t.join(timeout=5.0); self.assertFalse(t.is_alive(), t.name)
                self.assertEqual((json.dumps(doc1, sort_keys=True), doc1["collection"]["unfinished"], doc1["collection"]["chain_health"]["US"]["read"]), (snap, 1, 2)); self.assertNotIn("SLOW", doc1["quotes"])
                doc2 = builder.build(self.NOW, deadline_seconds=5.0)
                self.assertEqual((doc2["collection"]["underlyings"], doc2["collection"]["unfinished"], doc2["collection"]["chain_health"]["US"]["read"]), (2, 0, 2))
                self.assertIn("RUN2_A", doc2["quotes"]); self.assertIn("RUN2_B", doc2["quotes"]); self.assertNotIn("SLOW", doc2["quotes"])
        finally: rel.set()
    def test_07_08_09_target_states_recovery_cadence_and_sealer_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp); self._setup_us_tickers(11, 1)
            for fname, opts in (("fresh.json", {"generated_at": "2026-09-28T05:00:00Z"}), ("exact_5h.json", {"generated_at": "2026-09-28T01:00:00Z"}), ("gt_5h.json", {"generated_at": "2026-09-28T00:00:00Z"}), ("corrupt.json", {"corrupt": True}), ("degraded.json", {"status_unavailable": True}), ("absent.json", None)):
                tp = folder / fname; sp = tp.with_name(tp.name + ".tmp"); sb = f'{{"staging": "preexisting_staging_{fname}"}}'.encode("utf-8"); sp.write_bytes(sb); sm = sp.stat().st_mtime_ns
                pb, pm = (self._make_prior_file(tp, **opts), tp.stat().st_mtime_ns) if opts is not None else (None, None)
                c, d, r = self._run_main_capture(["--output", str(tp)]); self.assertEqual((c, d["error"]), (1, "OPTION_TWO_SIDED_COVERAGE_LOW"), r)
                if pb is not None: self.assertTrue(d["previous_file_present"]); self._assert_preserved(tp, pb, pm, sp, sb, sm)
                else: self.assertFalse(d["previous_file_present"]); self.assertFalse(tp.exists()); self.assertEqual((sp.read_bytes(), sp.stat().st_mtime_ns), (sb, sm))
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "cadence_test.json"; pb = self._make_prior_file(out, generated_at="2026-09-28T04:00:00Z"); us_syms, _ = self._setup_us_tickers(11, 1)
            c1, d1, _ = self._run_main_capture(["--output", str(out)]); self.assertEqual((c1, d1["error"], out.read_bytes()), (1, "OPTION_TWO_SIDED_COVERAGE_LOW", pb))
            h_tk = {f"HEALTHY_{i}": FakeTicker(f"HEALTHY_{i}", 200.0, options=["2026-10-16"], chains={"2026-10-16": [GOOD_CALL]}) for i in range(11)}
            sys.modules["yfinance"] = FakeYFinanceModule(h_tk); builder.broad_universe = lambda now: {"us": list(h_tk), "sweden": {}}
            c2, d2, _ = self._run_main_capture(["--output", str(out)]); written = json.loads(out.read_text("utf-8"))
            self.assertEqual((c2, d2["status"], written["generated_at"]), (0, "OK", self.STAMP)); self.assertIn("HEALTHY_0", written["quotes"]); self.assertNotIn("PRIOR", written["quotes"])
            mk_doc = lambda nq, uf: {"schema": "v213-market-observations-v2", "generated_at": "2026-09-28T06:30:00Z", "quotes": {f"US_{i}": {"symbol": f"US_{i}", "price": 100.0} for i in range(nq)}, "options": {}, "collection": {"underlyings": 20 if uf else 5, "unfinished": uf, "deadline_seconds": 1200, "chain_health": {"US": {"read": 5, "healthy": 0, "no_expiry": 0, "read_error": 0, "empty": 0}, "STOCKHOLM": {"read": 0, "healthy": 0, "no_expiry": 0, "read_error": 0, "empty": 0}}}}
            with patch.object(builder, "build", return_value=mk_doc(12, 15)): c3, d3, _ = self._run_main_capture(["--output", str(out)]); self.assertEqual((c3, d3["error"]), (1, "DEADLINE_INCOMPLETE"))
            with patch.object(builder, "build", return_value=mk_doc(5, 0)): c4, d4, _ = self._run_main_capture(["--output", str(out)]); self.assertEqual((c4, d4["error"]), (1, "TOO_FEW_QUOTES"))
            builder.utc_now = lambda: datetime(2026, 9, 28, 6, 30, 0, tzinfo=timezone.utc); c_sk, d_sk, _ = self._run_main_capture(["--output", str(out), "--if-older-than-hours", "0.9"]); self.assertEqual((c_sk, d_sk["status"]), (0, "SKIPPED_FRESH"))
            self._setup_us_tickers(11, 1)
            for m in (10, 11):
                builder.utc_now = lambda m=m: datetime(2026, 9, 28, 7, m, 0, tzinfo=timezone.utc)
                cr, dr, _ = self._run_main_capture(["--output", str(out), "--if-older-than-hours", "0.9"]); self.assertEqual((cr, dr["error"], json.loads(out.read_text("utf-8"))["generated_at"]), (1, "OPTION_TWO_SIDED_COVERAGE_LOW", self.STAMP))
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "obs.json"; stamp_p, asof_p, price_p, src_p, url_p = "2026-09-28T01:00:00Z", "2026-09-28T00:55:00Z", 123.45, "Yahoo Finance (unofficial, delayed)", "https://finance.yahoo.com/quote/PRIOR"
            pb = self._make_prior_file(out, generated_at=stamp_p, price=price_p, asof=asof_p, source=src_p, source_url=url_p); builder.utc_now = lambda: self.NOW; self._setup_us_tickers(11, 1)
            self.assertEqual((self._run_main_capture(["--output", str(out)])[0], out.read_bytes()), (1, pb))
            t_gen = datetime(2026, 9, 28, 1, 0, 0, tzinfo=timezone.utc); t_5h = t_gen + timedelta(hours=5)
            from tests.synthetic_option_admission import synthetic_option_admission, rights
            denied = json.loads(publisher.lazy_market_bodies(out, t_5h)["v213:options:v2"])
            self.assertEqual(denied["options"]["PRIOR"]["monthly"]["unavailable"], rights.OPTION_RIGHTS_UNAVAILABLE_ZH); self.assertNotIn("suggestions", denied["options"]["PRIOR"]["monthly"])
            with synthetic_option_admission({"PRIOR"}): bodies_5h = publisher.lazy_market_bodies(out, t_5h)
            q_doc, o_doc = json.loads(bodies_5h["v213:quotes:v1"]), json.loads(bodies_5h["v213:options:v2"]); rq, ro = q_doc["quotes"]["PRIOR"], o_doc["options"]["PRIOR"]["monthly"]
            self.assertEqual((q_doc["generated_at"], rq["asof"], rq["price"], rq["source"], rq["source_url"], o_doc["generated_at"], ro["timestamp"], ro["provenance"]), (stamp_p, asof_p, price_p, src_p, url_p, stamp_p, stamp_p, "https://example.com/prior"))
            self.assertGreater(ro["suggestions"][0]["limit_price"], 0); self.assertLessEqual(ro["suggestions"][0]["limit_price"], ro["suggestions"][0]["mid"])
            self.assertEqual((publisher.lazy_market_bodies(out, t_gen + timedelta(hours=5, seconds=1)), publisher.lazy_market_bodies(out, t_gen - timedelta(seconds=1))), ({}, {}))
            cor = Path(tmp) / "corrupt.json"; self._make_prior_file(cor, generated_at="not-a-date"); self.assertEqual(publisher.lazy_market_bodies(cor, t_5h), {})

class NonUsTypedEvidenceTests(unittest.TestCase):
    TODAY, STAMP = date(2026, 9, 30), "2026-09-30T17:00:00Z"
    RETAINED_A = {"fullName": "SIVE 16OCT26 15.50C", "orderbookId": "TX7555268", "isin": "SE0030140737", "symbol": "SIVE6J15.50", "expirationDate": "2026-10-16", "strikePrice": "15.50", "contractSize": "100", "bidPrice": "", "askPrice": "", "lastSalePrice": "", "settlementPrice": "", "openInterest": "", "volume": "", "assetClass": "OPTIONS", "currency": ""}
    RETAINED_VOLVB_WEEKLY = {"fullName": "VOLVB 02OCT26 280C", "orderbookId": "TX7633144", "isin": "SE0030412573", "symbol": "VOLVB6J02Y280", "expirationDate": "2026-10-02", "strikePrice": "280.00", "contractSize": "100", "bidPrice": "", "askPrice": "", "lastSalePrice": "", "settlementPrice": "", "openInterest": "", "volume": "", "assetClass": "OPTIONS", "currency": ""}
    @staticmethod
    def native(root: str, day: date, strike: float, *, weekly: bool = False) -> str:
        stem = f"{root}{day.year % 10}{'ABCDEFGHIJKL'[day.month - 1]}"; return f"{stem}{day.day:02d}Y{strike:g}" if weekly else f"{stem}{strike:g}"
    @staticmethod
    def call(dte: int, strike: float = 125.0, *, bid="1.06", ask="1.13", root="SIVE", **override):
        day = date(2026, 9, 30) + timedelta(days=dte)
        return {"fullName": f"{root} {day.day:02d}{day.strftime('%b').upper()}{day.year % 100:02d} {strike:g}C", "orderbookId": f"OB{dte}", "symbol": NonUsTypedEvidenceTests.native(root, day, strike, weekly=dte <= 14), "expirationDate": day.isoformat(), "strikePrice": f"{strike:.2f}", "contractSize": "100", "bidPrice": bid, "askPrice": ask, "assetClass": "OPTIONS", "currency": "SEK", **override}
    def nordic(self, rows, *, spot=100.0, spot_currency="SEK", orderbook="TX1", base="SIVE", search=None, today=None):
        fh = lambda u: {"data": [{"group": "Shares", "instruments": [search]}]} if "/nordic/search?" in u else (rows["raw"] if isinstance(rows, dict) and "raw" in rows else {"data": {"instrumentListing": {"rows": rows}}})
        with patch.object(builder, "http_json", fh): return builder.nordic_options(f"{base}.ST", base, spot, today or self.TODAY, self.STAMP, orderbook, spot_currency=spot_currency)
    def test_roots_mixed_and_refetch(self):
        for base, root in (("TELIA", "TLSN"), ("BOL", "BOLI"), ("KINV-B", "KINB"), ("UNMAPPED", "NATIVE")):
            with self.subTest(base=base):
                rows = [self.call(16, root=root)]; pl = {"data": {"instrumentListing": {"rows": rows}}}
                with patch.object(builder, "http_json", side_effect=lambda u, pl=pl: pl if u == builder.NORDIC_CHAIN.format(orderbook="TX_VERIFIED") else (_ for _ in ()).throw(OSError("UNVERIFIED_UNDERLYING"))):
                    out = builder.nordic_options(f"{base}.ST", base, 100.0, self.TODAY, self.STAMP, "TX_VERIFIED", spot_currency="SEK")
                self.assertEqual((builder._nordic_chain_root(rows), out["monthly"]["suggestions"][0]["strike"], out["monthly"]["ticker"], out["monthly"]["currency"], out["monthly"]["multiplier"]), (root, 125.0, f"{base}.ST", "SEK", 100))
                self.assertEqual(self.nordic(rows, base=base, orderbook=None, search={"orderbookId": "TX_VERIFIED", "symbol": base.replace("-", " "), "assetClass": "SHARES", "currency": "SEK"})["monthly"]["suggestions"], out["monthly"]["suggestions"])
        good = self.call(16, root="TLSN"); malf, fut = {**good, "symbol": "OTHER6J125"}, {**good, "assetClass": "FUTURES_FORWARDS"}
        for rs in ([], [None, "bad", {}], [malf], [fut]): self.assertIsNone(builder._nordic_chain_root(rs))
        self.assertEqual(builder._nordic_chain_root(iter([None, malf, fut, good])), "TLSN")
        for ov in ({"currency": "EUR"}, {"contractSize": "101"}, {"bidPrice": "", "askPrice": ""}):
            o = self.call(51, root="BOLI", **ov); self.assertEqual((builder._nordic_chain_root([o]), builder._nordic_chain_root([good, o])), ("BOLI", None))
        self.assertEqual(builder._nordic_row_evidence(good, None, self.TODAY), ("MALFORMED", None))
        for other in (self.call(16, root="BOLI"), self.call(16, root="TELIA"), self.call(51, root="BOLI", currency="EUR", contractSize="101")):
            for ord_rows in ([self.call(16, root="TLSN"), other], [other, self.call(16, root="TLSN")]):
                out = self.nordic(ord_rows, base="TELIA"); self.assertIsNone(builder._nordic_chain_root(ord_rows)); self.assertTrue(all("unavailable" in c for c in out.values()))
                self.assertEqual(({h["status"] for h in out.health}, any(h["read"] or h["two_sided"] for h in out.health)), ({"MALFORMED_ROWS"}, False))
        init, mon = [self.call(2, root="TLSN")], self.call(16, root="TLSN")
        for lbl, fst, snd, avail in (("same", init, [mon], True), ("empty", [], [mon], True), ("changed", init, [self.call(16, root="BOLI")], False), ("mixed", init, [mon, self.call(51, root="BOLI")], False), ("foreign", init, [mon, self.call(51, root="BOLI", currency="EUR", contractSize="101")], False)):
            with self.subTest(lbl=lbl), patch.object(builder, "http_json", side_effect=[{"data": {"instrumentListing": {"rows": r}}} for r in (fst, snd)]) as req:
                out = builder.nordic_options("TELIA.ST", "TELIA", 100.0, self.TODAY, self.STAMP, "TX_VERIFIED", spot_currency="SEK"); self.assertEqual(req.call_count, 2)
                if avail: self.assertEqual((out["monthly"]["suggestions"][0]["strike"], out["monthly"]["expiry"]), (125.0, "2026-10-16"))
                else: self.assertTrue(all("unavailable" in c for c in out.values())); self.assertEqual(({h["status"] for h in out.health}, any(h["read"] or h["two_sided"] for h in out.health)), ({"MALFORMED_ROWS"}, False))
    def test_grouped_strikes_and_adjusted_series(self):
        for base, root, st in (("AZN", "AZN", 1460), ("SAAB-B", "SAAB", 1020)):
            with self.subTest(base=base):
                r = self.call(16, st, root=root, strikePrice=f"{st:,.2f}", bid="1,06", ask="1,13"); k, ev = builder._nordic_row_evidence(r, root, self.TODAY)
                self.assertEqual((k, ev["strike"], ev["bid"], ev["ask"], builder._nordic_strike(r["strikePrice"]), builder._nordic_chain_root([r]), builder._nordic_price(r["strikePrice"])), ("CALL", st, 1.06, 1.13, Decimal(str(st)), root, None))
                out = self.nordic([r], spot=st / 1.25, orderbook="TX_VERIFIED", base=base); self.assertEqual((out["monthly"]["suggestions"][0]["strike"], out["monthly"]["suggestions"][0]["bid"]), (st, 1.06))
        self.assertEqual((builder._nordic_price("1,460"), builder._nordic_strike("1,460")), (1.46, None)); g1 = self.call(16, 1460, root="AZN", strikePrice="1,460.00")
        for t in ("1,460.0", "1,460.000", "1,460.0000"): self.assertEqual(builder._nordic_row_evidence({**g1, "strikePrice": t}, "AZN", self.TODAY)[0], "CALL", t)
        for t in ("1,460", "14,60.00", "1,46.00", "1,,460.00", "01,460.00", "0,146.00", "1.460,00", "1460,00", "1 460.00", "1\u00a0460.00", "+1,460.00", " 1,460.00", "1,460.00 ", "1,460.00000", "1460.00000", "1,460.0001", "1,460.01", "1,459.9999", "1,000,000.00", "1.46e3", True, 1460.0):
            with self.subTest(strike=t): r = {**g1, "strikePrice": t}; self.assertEqual((builder._nordic_row_evidence(r, "AZN", self.TODAY)[0], builder._nordic_chain_root([r])), ("MALFORMED", None))
        for ov in ({"fullName": "AZN 16OCT26 1460.01C"}, {"symbol": "AZN6J1460.01"}, {"fullName": "SAAB 16OCT26 1460C"}, {"symbol": "SAAB6J1460"}, {"expirationDate": "2026-10-23"}, {"symbol": "AZN6K1460"}, {"symbol": "AZN6V1460"}):
            r = {**g1, **ov}; self.assertEqual((builder._nordic_row_evidence(r, "AZN", self.TODAY)[0], builder._nordic_chain_root([r])), ("MALFORMED", None), ov)
        sub = self.call(16, 1460, root="AZN", strikePrice="1,460.005", fullName="AZN 16OCT26 1460.005C", symbol="AZN6J1460.005"); self.assertEqual(builder._nordic_row_evidence(sub, "AZN", self.TODAY)[1]["strike"], 1460.005)
        out_sub = self.nordic([sub], spot=1200.0, orderbook="TX_VERIFIED", base="AZN"); m_sub = next(h for h in out_sub.health if h["cycle"] == "monthly")
        self.assertIn("unavailable", out_sub["monthly"]); self.assertFalse(out_sub["monthly"].get("suggestions")); self.assertEqual((m_sub["read"], m_sub["two_sided"]), (True, True))
        std, base = self.call(16, 125, root="SAAB"), self.call(16, 130, root="SAAB")
        for r in ({**base, "fullName": "SAAB-X101 16OCT26 130C", "symbol": "SAAB6J130-X101", "contractSize": "101"}, {**base, "fullName": "SAAB 16OCT26 130C-X101", "symbol": "SAAB6J130-X101", "contractSize": "101"}, {**base, "fullName": "SAAB 16OCT26 130XC", "symbol": "SAAB6J130X"}, {**base, "symbol": "SAAB6J130X", "contractSize": "100"}):
            self.assertIsNone(builder._nordic_chain_root([r])); self.assertNotEqual(builder._nordic_row_evidence(r, "SAAB", self.TODAY)[0], "CALL"); self.assertTrue(all("unavailable" in c for c in self.nordic([r], base="SAAB-B").values()))
            self.assertEqual((builder._nordic_chain_root([std, r]), [i["strike"] for i in self.nordic([std, r], base="SAAB-B")["monthly"]["suggestions"]]), ("SAAB", [125.0]))
    def test_typed_terms_and_row_proof(self):
        for v, e in [("SEK", "OK"), ("USD", "CONFLICT"), ("EUR", "CONFLICT"), *((x, "UNKNOWN") for x in (None, "", "  ", " SEK", "sek", "SEKK", False, True, 0, 752, float("nan"), float("inf"), [], ["SEK"], {}, {"currency": "SEK"}))]: self.assertEqual(builder._typed_currency(v), e, repr(v))
        for v, e in [*((x, "OK") for x in ("100", 100, "100.0", "100.00", 100.0, "100." + "0" * 28)), *((x, "NONSTANDARD") for x in ("50", 50, "100.5", 100.5, 1000, "99.99", "100." + "0" * 18 + "1", "99." + "9" * 18, "100." + "0" * 27 + "1", 100.00000000000001, 10**400, 10**400 + 100)),
                     *((x, "UNKNOWN") for x in ("0100", "1e2", " 100", "100 ", "+100", "1,000", "100.", "\u0661\u0660\u0660", None, "", "  ", "abc", True, False, 0, "0", -100, "-100", float("nan"), float("inf"), [], {}, -(10**400), "100." + "0" * 40, "1" + "0" * 40))]:
            self.assertEqual(builder._typed_size(v), e, repr(v))
        g = self.call(16); self.assertEqual((builder._nordic_row_evidence(g, "SIVE", self.TODAY)[0], builder._nordic_row_evidence(g, "SIVE", self.TODAY)[1]["dte"]), ("CALL", 16))
        for lbl, (r, e) in {"other root": ({**g, "fullName": "OTHER 16OCT26 125C"}, "MALFORMED"), "date diff": ({**g, "expirationDate": "2026-10-29"}, "MALFORMED"), "strike diff": ({**g, "strikePrice": "126.00"}, "MALFORMED"),
                            "sym diff": ({**g, "symbol": "OTHER6J125"}, "MALFORMED"), "sym int": ({**g, "symbol": 7}, "MALFORMED"), "name None": ({**g, "fullName": None}, "MALFORMED"), "bad name": ({**g, "fullName": "SIVE 16OCT26 C"}, "MALFORMED"),
                            "bad date": ({**g, "fullName": "SIVE 31NOV26 125C", "expirationDate": "2026-11-31"}, "MALFORMED"), "none exp": ({**g, "expirationDate": None}, "MALFORMED"), "bool st": ({**g, "strikePrice": True}, "MALFORMED"),
                            "null st": ({**g, "strikePrice": None}, "MALFORMED"), "zero st": ({**g, "fullName": "SIVE 16OCT26 0C", "strikePrice": "0.00"}, "MALFORMED"), "None": (None, "MALFORMED"), "list": ([], "MALFORMED"), "str": ("x", "MALFORMED"),
                            "put": ({**g, "fullName": "SIVE 16OCT26 125P"}, "IGNORE"), "futc": ({**g, "fullName": "SIVE 16OCT26 FUTC", "strikePrice": "0.00"}, "IGNORE"), "fut": ({**g, "assetClass": "FUTURES_FORWARDS"}, "IGNORE"),
                            "unk": ({**g, "assetClass": "UNKNOWN_DERIVATIVE"}, "IGNORE"), "no cls": ({k: v for k, v in g.items() if k != "assetClass"}, "IGNORE"), "null cls": ({**g, "assetClass": None}, "IGNORE")}.items():
            self.assertEqual(builder._nordic_row_evidence(r, "SIVE", self.TODAY)[0], e, lbl)
    def test_sek_blank_and_underlying_currency_evidence(self):
        ok = self.nordic([self.call(16)]); self.assertNotIn("unavailable", ok["monthly"]); self.assertEqual((ok["monthly"]["ticker"], ok["monthly"]["currency"], ok["monthly"]["multiplier"]), ("SIVE.ST", "SEK", 100))
        for val in (None, "  ", False, 0, [], {}, float("nan"), 752, "sek", " SEK"):
            out = self.nordic([self.call(16, currency=val)]); self.assertIn("合約單位或幣別來源未確認", out["monthly"]["unavailable"]); self.assertFalse(any(h["read"] for h in out.health))
        for r in (self.call(16, currency=""), {k: v for k, v in self.call(16).items() if k != "currency"}, {**self.call(16), "currency": "", "openInterest": "", "volume": ""}):
            out = self.nordic([r]); self.assertNotIn("unavailable", out["monthly"]); self.assertEqual((out["monthly"]["currency"], out["monthly"]["multiplier"]), ("SEK", 100))
        usd = self.nordic([self.call(16, currency="USD")]); self.assertIn("合約幣別與 SEK 不符", usd["monthly"]["unavailable"]); self.assertNotIn("所列到期不在", usd["monthly"]["unavailable"])
        for sp in ("USD", None, ""): self.assertIn("標的報價或上市幣別", self.nordic([self.call(16, currency="")], spot_currency=sp)["monthly"]["unavailable"])
        self.assertIn("合約單位非標準100股", self.nordic([self.call(16, currency="", contractSize="50")])["monthly"]["unavailable"])
        self.assertIn("合約單位或幣別來源未確認", self.nordic([self.call(16, currency="", contractSize=None)])["monthly"]["unavailable"])
        self.assertIn("合約幣別與 SEK 不符", self.nordic([self.call(16, currency="EUR")])["monthly"]["unavailable"])
        self.assertEqual((builder._nordic_contract_currency(""), builder._typed_currency("")), (builder.NORDIC_BLANK_CURRENCY, "UNKNOWN"))
        one = self.nordic([self.call(16, currency="", bid="", ask="1.13")]); self.assertEqual((one["monthly"]["suggestions"], one["monthly"]["quote_observation"]["kind"], one["monthly"]["quote_observation"]["bid"]), ([], "NO_TWO_SIDED", None))
        for sp in ("USD", None, "", False, []): msg = self.nordic([self.call(16)], spot_currency=sp)["monthly"]["unavailable"]; self.assertTrue("與 SEK 不符" in msg or "未確認為 SEK" in msg)
        sh = {"orderbookId": "TX1", "fullName": "Sivers", "symbol": "SIVE", "assetClass": "SHARES", "currency": "SEK"}; self.assertNotIn("unavailable", self.nordic([self.call(16)], orderbook=None, search=sh)["monthly"])
        for c in ("EUR", None, "", 1): self.assertIn("unavailable", self.nordic([self.call(16)], orderbook=None, search={k: v for k, v in {**sh, "currency": c}.items() if v is not None})["monthly"])
        with patch.object(builder, "http_json", return_value={"data": {"instrumentListing": {"rows": [self.call(16)]}}}): self.assertIn("未確認為 SEK", builder.nordic_options("SIVE.ST", "SIVE", 100.0, self.TODAY, self.STAMP, "TX1")["monthly"]["unavailable"])
    def test_envelopes_policy_windows_quotes_and_diagnostics(self):
        for rows in (None, []):
            res = self.nordic({"raw": {"data": {"instrumentListing": {"rows": rows}}, "messages": {"code": "NO_INST_FOUND", "message": "No instruments found"}}})
            self.assertEqual({i["status"] for i in res.health}, {"NO_INST_FOUND"}); self.assertTrue(all(res[p]["unavailable"] == "Nasdaq Nordic 回應查無此標的期權商品；是否上市未確認" for p in ("weekly", "monthly")))
        nf = self.nordic([], orderbook=None, search={"assetClass": "SHARES", "symbol": "OTHER", "orderbookId": "TX1", "currency": "SEK"})
        self.assertEqual({i["status"] for i in nf.health}, {"UNDERLYING_NOT_FOUND"}); self.assertIn("是否上市未確認", nf["monthly"]["unavailable"])
        ct = self.nordic({"raw": {"data": {"instrumentListing": {"rows": [self.call(16)]}}, "messages": {"code": "NO_INST_FOUND"}}}); self.assertEqual({i["status"] for i in ct.health}, {"READ_ERROR"}); self.assertIn("內容矛盾", ct["monthly"]["unavailable"])
        for raw in ({"raw": {"data": {"instrumentListing": {"rows": None}}}}, {"raw": {"data": {"instrumentListing": {"rows": {}}}}}, {"raw": {"data": None}}, {"raw": {"data": []}}, {"raw": {"data": {}}}):
            out = self.nordic(raw); self.assertIn("讀取或解析失敗", out["monthly"]["unavailable"]); self.assertEqual({h["status"] for h in out.health}, {"READ_ERROR"})
        empty = self.nordic([]); self.assertIn("無可用之買權紀錄；是否上市未確認", empty["monthly"]["unavailable"]); self.assertEqual({h["status"] for h in empty.health}, {"EMPTY_RESPONSE"})
        self.assertIn("無可用之買權紀錄；是否上市未確認", self.nordic([self.call(16, fullName="SIVE 16OCT26 FUTC", strikePrice="0.00", assetClass="FUTURES_FORWARDS")])["monthly"]["unavailable"])
        malf = self.nordic([None, 5, "x", [], {"assetClass": "OPTIONS", "fullName": None}]); self.assertIn("未能同時核驗", malf["monthly"]["unavailable"]); self.assertNotIn("未確認", malf["monthly"]["unavailable"])
        self.assertNotIn("unavailable", self.nordic([None, "x", self.call(16)])["monthly"])
        ns = self.nordic([self.call(16, contractSize="50"), self.call(51)])
        self.assertIn("2026-10-16", ns["monthly"]["unavailable"]); self.assertIn("合約單位非標準100股", ns["monthly"]["unavailable"])
        self.assertIn("所列到期不在本週或下週策略範圍", ns["weekly"]["unavailable"]); self.assertIn("2026-10-16（16天）", ns["weekly"]["unavailable"])
        unk = self.nordic([self.call(16, contractSize=None), self.call(51)]); self.assertIn("2026-10-16", unk["monthly"]["unavailable"]); self.assertIn("合約單位或幣別來源未確認", unk["monthly"]["unavailable"])
        mt = self.nordic([self.call(16, contractSize="50", orderbookId="OBa"), self.call(16, 126.0, currency="USD", orderbookId="OBb"), self.call(16, 127.0, currency=None, orderbookId="OBc")])
        for p in ("合約單位非標準100股", "合約幣別與 SEK 不符", "合約單位或幣別來源未確認"): self.assertIn(p, mt["monthly"]["unavailable"])
        self.assertEqual({h["status"] for h in mt.health if h["cycle"] == "monthly"}, {"TERMS_REFUSED"}); self.assertNotIn("unavailable", self.nordic([self.call(16), self.call(51, contractSize="50")])["monthly"])
        nm = self.nordic([self.call(23), self.call(30)]); self.assertIn("2026-10-16", nm["monthly"]["unavailable"]); self.assertEqual((set(nm["monthly"]), {h["status"] for h in nm.health if h["cycle"] == "monthly"}), ({"unavailable"}, {"NO_EXPIRY"}))
        r_out = self.nordic([self.call(d) for d in (80, 62, 61, 63, 61)])["monthly"]["unavailable"]
        for d in (61, 62): self.assertEqual(r_out.count((self.TODAY + timedelta(days=d)).isoformat()), 1)
        for d in (63, 80): self.assertNotIn((self.TODAY + timedelta(days=d)).isoformat(), r_out)
        for kw in (dict(bid="", ask=""), dict(bid="0.50", ask=""), dict(bid="", ask="0.60"), dict(bid="0.00", ask="0.00"), dict(bid="0.70", ask="0.60"), dict(bid="-1", ask="0.6"), dict(bid="nan", ask="nan"), dict(bid="", ask="", lastSalePrice="0.55", settlementPrice="0.55", openInterest="900", volume="80")):
            o = self.nordic([self.call(16, **kw)]); mh = next(h for h in o.health if h["cycle"] == "monthly")
            self.assertEqual((o["monthly"]["suggestions"], o["monthly"]["quote_observation"]["kind"], o["monthly"]["quote_observation"]["bid"], mh["read"], mh["two_sided"]), ([], "NO_TWO_SIDED", None, True, False))
        cheap = self.nordic([self.call(16, bid="0.01", ask="0.02")]); self.assertNotIn("unavailable", cheap["monthly"]); self.assertEqual(cheap["monthly"]["suggestions"][0]["delta_basis"], "QUOTE_IMPLIED")
        miss = self.nordic([self.call(16, 90.0, bid="11.00", ask="11.20")]); self.assertIn("無有效履約價的價外買權", miss["monthly"]["unavailable"]); self.assertNotIn("年化權利金", miss["monthly"]["unavailable"])
        self.assertEqual([(h["read"], h["two_sided"]) for h in miss.health if h["cycle"] == "monthly"], [(True, True)])
        for dte in (3, 11, 12, 13, 14, 15, 16, 17, 20, 21, 45, 46, 51, 52, 60, 61):
            o = self.nordic([self.call(dte, bid="1.06" if dte > 10 else "0.80", ask="1.13" if dte > 10 else "0.90")]); self.assertEqual(("unavailable" not in o["weekly"], "unavailable" not in o["monthly"]), (1 <= dte <= 11, dte == 16), dte)
            for c in ("weekly", "monthly"):
                if "unavailable" not in o[c]: self.assertEqual((o[c]["ticker"], o[c]["currency"]), ("SIVE.ST", "SEK"))
        for o in (self.nordic([self.call(16, bid="", ask=""), self.call(51, bid="", ask="")]), self.nordic([None]), self.nordic([])):
            for c in ("weekly", "monthly"):
                if "unavailable" not in o[c]: self.assertEqual((o[c]["suggestions"], o[c]["quote_observation"]["kind"]), ([], "NO_TWO_SIDED"))
                else: t = o[c]["unavailable"]; self.assertLessEqual(len(t), 180); self.assertFalse(any(ord(ch) < 32 or ch in "<>{}" for ch in t))
        for n in (179, 180, 181, 500):
            with self.subTest(length=n): d = "R" * (n - 1) + "尾"; self.assertEqual(builder._diag(d), d[:180])
    def test_native_symbols_decimals_and_precision(self):
        a = dict(self.RETAINED_A); b = {**a, "fullName": "SIVE 16OCT26 16C", "orderbookId": "TX7555270", "symbol": "SIVE6J16", "strikePrice": "16.00"}; kind = lambda r, root="SIVE": builder._nordic_row_evidence(r, root, self.TODAY)[0]
        self.assertEqual((kind(a), kind(b), kind(self.RETAINED_VOLVB_WEEKLY, "VOLVB"), kind({**a, "symbol": "SIVE6J15.5"})), ("CALL", "CALL", "CALL", "CALL"))
        for sym in ("SIVE6J16", "SIVE6J15", "SIVE6J15.505", "SIVE6J1", "SIVE6K15.50", "SIVE7J15.50", "SIVE6V15.50", "SIVE6J03Y15.50", "SIVER6J15.50", "OTHER6J15.50", "sive6j15.50", "SIVE-6J-15.50", "SIVE6J", "SIVE6J15.50X", "", 7, ["SIVE6J15.50"], None): self.assertEqual(kind({**a, "symbol": sym}), "MALFORMED", repr(sym))
        self.assertEqual(kind({k: v for k, v in a.items() if k != "symbol"}), "MALFORMED"); wk = self.RETAINED_VOLVB_WEEKLY
        for sym in ("VOLVB6J03Y280", "VOLVB6J02Y281", "VOLVB6J02y280", "VOLVB6J021280", "VOLVB6J02280", "VOLVB6K02Y280", "VOLVB5J02Y280", "VOLVB6V02Y280"): self.assertEqual(kind({**wk, "symbol": sym}, "VOLVB"), "MALFORMED", sym)
        self.assertEqual((kind(wk, "VOLV"), builder._native_symbol_matches("VOLVB6J02Y280", "VOLV", date(2026, 10, 2), 280.0), kind(wk, "VOLVB"), builder._SUPPORTED_WEEKLY_TAG), ("MALFORMED", False, "CALL", "Y"))
        for tag in (*"ABCDEFGHIJKLMNOPQRSTUVWXZ", "y", "1", "_", "YY", ""): self.assertEqual(kind({**wk, "symbol": f"VOLVB6J02{tag}280"}, "VOLVB"), "MALFORMED", repr(tag))
        for tag in ("Z", "A", "W"):
            o = self.nordic([{**wk, "symbol": f"VOLVB6J02{tag}280", "currency": "SEK", "bidPrice": "0.97", "askPrice": "1.04"}], spot=260.0, orderbook="TX100", base="VOLV-B", today=date(2026, 9, 28))
            self.assertIn("未能同時核驗", o["weekly"]["unavailable"]); self.assertFalse(any(h["read"] for h in o.health))
        for t in ("15.50", "15.5", "15.500", "15.5000"): self.assertEqual(kind({**a, "strikePrice": t}), "CALL", t)
        for t in ("15.5000000001", "15.5000001", "15.50000001", "15.4999999999", "15.51", "15.500000000000001", 15.5, "15.50000000000000", "015.50", "+15.50", "1.55e1"): self.assertEqual(kind({**a, "strikePrice": t}), "MALFORMED", repr(t))
        self.assertEqual((kind({**a, "fullName": "SIVE 16OCT26 16C", "symbol": "SIVE6J16", "strikePrice": 16}), kind({**a, "fullName": "SIVE 16OCT26 15.50001C"}), kind({**a, "symbol": "SIVE6J15.50001"})), ("CALL", "MALFORMED", "MALFORMED"))
        self.assertEqual((builder._native_symbol_matches("SIVE6J15.5", "SIVE", date(2026, 10, 16), Decimal("15.5000000001")), builder._native_symbol_matches("SIVE6J15.5", "SIVE", date(2026, 10, 16), Decimal("15.50"))), (False, True))
        base = self.call(16, 125.5); self.assertEqual(self.nordic([base])["monthly"]["suggestions"][0]["strike"], 125.5); day16 = date(2026, 9, 30) + timedelta(days=16)
        for sym in (self.native("SIVE", day16, 126.0), "SIVE6K125.5", "SIVE6V125.5", "SIVER6J125.5", None):
            o = self.nordic([{k: v for k, v in {**base, "symbol": sym}.items() if v is not None}]); self.assertIn("未能同時核驗", o["monthly"]["unavailable"]); self.assertFalse(any(h["read"] for h in o.health))
        vo = self.nordic([{**wk, "currency": "SEK", "bidPrice": "2.00", "askPrice": "2.20"}], spot=310.0, orderbook="TX100", base="VOLV-B", today=date(2026, 9, 28))
        wh = {h["cycle"]: h for h in vo.health}["weekly"]; self.assertEqual((wh["status"], wh["read"], wh["two_sided"], wh["expiry"]), ("READ", True, True, "2026-10-02"))
        self.assertIn("2026-10-02（4天）", vo["monthly"]["unavailable"]); self.assertNotIn("無法解析", vo["monthly"]["unavailable"])
    def test_yahoo_quotes_subcent_and_retry_classification(self):
        ch = lambda rows, iv=0.5: SimpleNamespace(calls=SimpleNamespace(itertuples=lambda: iter(SimpleNamespace(strike=k, bid=b, ask=a, impliedVolatility=iv, openInterest=1, volume=1, contractSize="REGULAR", currency="USD") for k, b, a in rows)))
        exp16, exp9 = (self.TODAY + timedelta(days=16)).isoformat(), (self.TODAY + timedelta(days=9)).isoformat()
        for rows in ([(120.0, 0.0, 0.0)], [(120.0, None, 0.5)], [(120.0, 0.7, 0.6)], [(120.0, float("nan"), float("nan"))]):
            with mock.patch.dict(sys.modules, {"yfinance": SimpleNamespace(Ticker=lambda s, rows=rows: SimpleNamespace(options=[exp16], option_chain=lambda e, rows=rows: ch(rows)))}):
                out = builder.us_options("AAA", 100.0, self.TODAY, self.STAMP); obs = out["monthly"]["quote_observation"]; mh = [h for h in out.health if h["cycle"] == "monthly"][0]
            self.assertEqual((obs["kind"], obs["bid"], obs["ask"], obs["annualized_yield"], builder._yahoo_unread(out["monthly"]), mh["status"], mh["read"], mh["two_sided"]), ("NO_TWO_SIDED", None, None, None, False, "READ", True, False))
        with mock.patch.dict(sys.modules, {"yfinance": SimpleNamespace(Ticker=lambda s: SimpleNamespace(options=[exp16], option_chain=lambda e: ch([(120.0, 0.01, 0.02)])))}): miss = builder.us_options("AAA", 100.0, self.TODAY, self.STAMP)
        self.assertNotIn("unavailable", miss["monthly"]); self.assertEqual((miss["monthly"]["suggestions"][0]["delta_basis"], [(h["read"], h["two_sided"]) for h in miss.health if h["cycle"] == "monthly"]), ("QUOTED_IV", [(True, True)]))
        for v, exp in ((15.5, True), (15.50, True), (float("15.5000"), True), (0.07, True), (1.15, True), (100, True), (15.51, True), (15.505, False), (15.5049, False), (0.005, False), (15.5000000001, False), (float("nan"), False), (float("inf"), False), (True, False), (None, False), ("15.50", False)): self.assertEqual(builder._cent_exact(v), exp, repr(v))
        q = lambda k: {"strike": k, "bid": 0.12, "ask": 0.14, "iv": None, "delta": None, "oi": 1, "volume": 1}
        self.assertTrue(builder.covered_call_suggestions([q(15.5)], 13.7, 14)); self.assertEqual(builder.covered_call_suggestions([q(15.505)], 13.7, 14), []); self.assertTrue(builder.covered_call_suggestions([q(15.505)], 13.7, 14, cent_exact_only=False))
        mixed = builder.covered_call_suggestions([q(15.505), q(15.6)], 13.7, 14); self.assertTrue(mixed and all(r["strike"] == round(r["strike"], 2) for r in mixed)); self.assertNotIn(15.505, [r["strike"] for r in mixed])
        d9 = date(2026, 9, 30) + timedelta(days=9)
        nrow = lambda st_txt, bid="0.12", ask="0.14": {**self.call(9, float(st_txt), bid=bid, ask=ask), "strikePrice": st_txt, "fullName": f"SIVE {d9.day:02d}{d9.strftime('%b').upper()}{d9.year%100:02d} {st_txt}C", "symbol": self.native("SIVE", d9, float(st_txt), weekly=True).replace(f"{float(st_txt):g}", st_txt)}
        run_n = lambda rows: self.nordic(rows, spot=13.7)
        sub = run_n([nrow("15.505")]); txt = sub["weekly"]["unavailable"]; self.assertEqual(set(sub["weekly"]), {"unavailable"})
        for bad in ("無有效雙邊報價", "年化權利金", "無法解析", "15.51", "15.50", "所列到期"): self.assertNotIn(bad, txt)
        wh = {h["cycle"]: h for h in sub.health}["weekly"]; self.assertEqual((wh["status"], wh["read"], wh["two_sided"]), ("READ", True, True))
        self.assertEqual((run_n([nrow("15.5000")])["weekly"]["suggestions"][0]["strike"], [r["strike"] for r in run_n([nrow("15.505"), nrow("15.6", bid="0.11", ask="0.13")])["weekly"]["suggestions"]]), (15.5, [15.6]))
        z = run_n([nrow("15.505", bid="0.00", ask="0.00")]); self.assertIn("所選到期無有效雙邊報價", z["weekly"]["unavailable"]); self.assertEqual({h["cycle"]: (h["read"], h["two_sided"]) for h in z.health}["weekly"], (True, False))
        for strike, ep in ((15.505, True), (15.5, False)):
            with mock.patch.dict(sys.modules, {"yfinance": SimpleNamespace(Ticker=lambda s, strike=strike: SimpleNamespace(options=[exp9], option_chain=lambda e, strike=strike: ch([(strike, 0.12, 0.14)], 0.6)))}): o = builder.us_options("AAA", 13.7, self.TODAY, self.STAMP)
            wh = {h["cycle"]: h for h in o.health}["weekly"]; self.assertEqual(("unavailable" in o["weekly"], wh["read"], wh["two_sided"], builder._yahoo_unread(o["weekly"])), (ep, True, True, False))
        for cycle, exp in (({"unavailable": "無標準月選到期的上市期權（Yahoo Finance 期權到期日清單）"}, True), ({"unavailable": "期權鏈讀取失敗"}, True),
                           ({"unavailable": "2026-10-16 到期的價外買權中，沒有 Delta 不超過 0.20 且有雙邊報價的履約價"}, False), ({"unavailable": "本次回應有 2026-10-28（28天）標準買權上市，但所選到期無有效雙邊報價"}, False)): self.assertEqual(builder._yahoo_unread(cycle), exp)

if __name__ == "__main__": unittest.main()