"""T05 unit tests: frozen Yahoo chart fixtures, split/outlier quarantine, ECB FX, ADR TSM,
KRW listing, hand-checked 6M/1Y/2Y returns + R06-R09 inputs, shard <= 100 KB, NO_QUOTE fallback,
rate limiter / retries, and Yahoo D1 rights pin. Offline only."""
from __future__ import annotations

import json
import math
import re
import sys
import unittest
import urllib.error
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build_t05_prices_fx as t05  # noqa: E402
import public_prices_provider_gate as pgate  # noqa: E402
import v342_sec_seal as seal  # noqa: E402
import validated_rule_engine as vre  # noqa: E402
from adapters import ecb_fx_reference  # noqa: E402

FIXTURE_REPORT = ROOT / "tests/golive/fixtures/kv-prior/k013.bin"
NOW = datetime(2026, 11, 26, 18, 0, 0, tzinfo=timezone.utc)
ASOF = date(2026, 11, 26)


def make_ecb_rss(rate_str: str = "1.1000", day_str: str = "2026-11-26") -> bytes:
    about = f"http://www.ecb.europa.eu/stats/exchange/eurofxref/html/eurofxref-graph-usd.en.html?date={day_str}&rate={rate_str}"
    xml = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"'
        ' xmlns="http://purl.org/rss/1.0/"'
        ' xmlns:cb="http://www.cbwiki.net/wiki/index.php/Specification_1.1"'
        ' xmlns:dc="http://purl.org/dc/elements/1.1/"'
        ' xmlns:dcterms="http://purl.org/dc/terms/">'
        "<channel>"
        "<title>ECB | US dollar (USD) - Euro foreign exchange reference rates</title>"
        "<link>https://www.ecb.europa.eu/stats/exchange/eurofxref/html/index.en.html</link>"
        "<description>ECB reference rates</description>"
        f'<items><rdf:Seq><rdf:li rdf:resource="{about}"/></rdf:Seq></items>'
        "<dc:publisher>European Central Bank</dc:publisher>"
        "<dcterms:license>http://www.ecb.europa.eu/home/html/disclaimer.en.html</dcterms:license>"
        "</channel>"
        f'<item rdf:about="{about}">'
        f"<title>{rate_str} USD = 1 EUR {day_str} ECB Reference rate</title>"
        f"<link>{about}</link>"
        "<description>1 EUR buys USD</description>"
        f"<dc:date>{day_str}T14:15:00+01:00</dc:date>"
        "<dc:language>en</dc:language>"
        "<cb:statistics>"
        "<cb:country>U2</cb:country>"
        "<cb:institutionAbbrev>ECB</cb:institutionAbbrev>"
        "<cb:exchangeRate>"
        f'<cb:value frequency="daily" decimals="4">{rate_str}</cb:value>'
        '<cb:baseCurrency unit_mult="0">EUR</cb:baseCurrency>'
        "<cb:targetCurrency>USD</cb:targetCurrency>"
        "<cb:rateType>Reference rate</cb:rateType>"
        "</cb:exchangeRate>"
        "</cb:statistics>"
        "</item>"
        "</rdf:RDF>"
    )
    return xml.encode("utf-8")


def make_ecb_daily_xml(day_str: str = "2026-11-26") -> bytes:
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<gesmes:Envelope xmlns:gesmes="http://www.gesmes.org/xml/2002-08-01"'
        ' xmlns="http://www.ecb.int/vocabulary/2002-08-01/eurofxref">'
        "<Cube>"
        f'<Cube time="{day_str}">'
        '<Cube currency="USD" rate="1.1000"/>'
        '<Cube currency="JPY" rate="165.00"/>'
        '<Cube currency="KRW" rate="1540.00"/>'
        '<Cube currency="SEK" rate="11.0000"/>'
        '<Cube currency="CAD" rate="1.5400"/>'
        "</Cube>"
        "</Cube>"
        "</gesmes:Envelope>"
    )
    return xml.encode("utf-8")


def make_chart(
    points: list[tuple[date, float | None, float | None]],
    *,
    currency: str = "USD",
    splits: dict[str, dict] | None = None,
) -> bytes:
    timestamps = [int(datetime(d.year, d.month, d.day, 16, 0, tzinfo=timezone.utc).timestamp()) for d, _, _ in points]
    adj = [a for _, a, _ in points]
    raw = [r for _, _, r in points]
    payload = {
        "chart": {
            "result": [{
                "meta": {"currency": currency},
                "timestamp": timestamps,
                "events": {"splits": splits or {}},
                "indicators": {
                    "quote": [{"close": raw}],
                    "adjclose": [{"adjclose": adj}],
                },
            }],
            "error": None,
        }
    }
    return json.dumps(payload).encode("utf-8")


def build_smooth_series(
    end_day: date,
    *,
    p_2y: float,
    p_1y: float,
    p_6m: float,
    p_end: float,
    peak_12m: float | None = None,
    trough_12m: float | None = None,
    split_day: date | None = None,
    split_ratio: float = 10.0,
    missing_day: date | None = None,
) -> list[tuple[date, float | None, float | None]]:
    """Build daily points over ~2.2 years with exact anchor values at -730d, -365d, -182d, 0d."""
    d_2y = end_day - timedelta(days=730)
    d_1y = end_day - timedelta(days=365)
    d_6m = end_day - timedelta(days=182)
    d_start = end_day - timedelta(days=760)
    # Keyframe interpolation ensures smooth daily steps (< 5% per day)
    keyframes: list[tuple[date, float]] = [(d_start, p_2y), (d_2y, p_2y), (d_1y, p_1y)]
    d_peak = end_day - timedelta(days=270) if (peak_12m is not None and trough_12m is not None) else None
    d_trough = end_day - timedelta(days=220) if (peak_12m is not None and trough_12m is not None) else None
    if d_peak is not None and d_trough is not None:
        keyframes.extend([(d_peak, peak_12m), (d_trough, trough_12m)])
    keyframes.extend([(d_6m, p_6m), (end_day, p_end)])
    keyframes.sort(key=lambda x: x[0])

    def _interp(day: date) -> float:
        for i in range(len(keyframes) - 1):
            d0, v0 = keyframes[i]
            d1, v1 = keyframes[i + 1]
            if d0 <= day <= d1:
                span = (d1 - d0).days
                return v0 if span == 0 else v0 + (v1 - v0) * ((day - d0).days / span)
        return keyframes[-1][1]

    rows: list[tuple[date, float | None, float | None]] = []
    cur = d_start
    anchors = {d_2y, d_1y, d_6m, end_day, split_day, d_peak, d_trough}
    while cur <= end_day:
        if cur.weekday() < 5 or cur in anchors:
            if missing_day and cur == missing_day:
                rows.append((cur, None, None))
            else:
                adj = round(_interp(cur), 6)
                raw = round(adj * split_ratio, 6) if (split_day and cur < split_day) else adj
                rows.append((cur, adj, raw))
        cur += timedelta(days=1)
    return rows


class T05PricesFxTests(unittest.TestCase):
    def test_split_day_missing_day_adr_tsm_krw_and_hand_return_math_with_r06_r09(self):
        split_d = date(2025, 6, 10)
        missing_d = date(2026, 3, 12)
        split_ts = int(datetime(split_d.year, split_d.month, split_d.day, 16, 0, tzinfo=timezone.utc).timestamp())

        # NVDA: 2y=100, 1y=125, peak=250, trough=175 (-30% DD), 6m=180, end=225 (+25% 6m, +80% 1y, +125% 2y, +50% CAGR)
        nvda_pts = build_smooth_series(
            ASOF, p_2y=100.0, p_1y=125.0, p_6m=180.0, p_end=225.0,
            peak_12m=250.0, trough_12m=175.0, split_day=split_d, split_ratio=10.0, missing_day=missing_d,
        )
        nvda_splits = {str(split_ts): {"date": split_ts, "numerator": 10, "denominator": 1, "splitRatio": "10:1"}}

        # QQQ: 6m +10% (100 -> 110); SOXX: 6m +30% (100 -> 130)
        qqq_pts = build_smooth_series(ASOF, p_2y=80.0, p_1y=95.0, p_6m=100.0, p_end=110.0)
        soxx_pts = build_smooth_series(ASOF, p_2y=80.0, p_1y=95.0, p_6m=100.0, p_end=130.0)

        # TSM ADR (5:1 ratio): ADS price = $200, SEC common shares = 25,930,000,000 -> ADS eq = 5,186,000,000 -> mcap = $1,037.2B
        tsm_pts = build_smooth_series(ASOF, p_2y=120.0, p_1y=150.0, p_6m=180.0, p_end=200.0)

        # 000660.KS (KRW): price = 280,000 KRW; ECB USD/EUR=1.10, KRW/EUR=1540 -> USD/KRW = 1.10/1540 -> $200.00 USD
        krw_pts = build_smooth_series(ASOF, p_2y=140000.0, p_1y=200000.0, p_6m=224000.0, p_end=280000.0)

        # 3006.TW (TWD via Yahoo TWDUSD=X = 0.03125)
        tw_pts = build_smooth_series(ASOF, p_2y=80.0, p_1y=90.0, p_6m=96.0, p_end=100.0)
        twd_fx_pts = [(ASOF - timedelta(days=1), 0.03125, 0.03125), (ASOF, 0.03125, 0.03125)]

        # HPS-A.TO (Canada CAD; ECB CAD/EUR=1.54 -> USD/CAD=1.10/1.54)
        cad_pts = build_smooth_series(ASOF, p_2y=100.0, p_1y=120.0, p_6m=130.0, p_end=140.0)

        # OUTLIER: >60% unsplit single-day jump (100 -> 175) -> QUARANTINED
        bad_pts = build_smooth_series(ASOF, p_2y=100.0, p_1y=100.0, p_6m=100.0, p_end=100.0)
        bad_pts[-1] = (bad_pts[-1][0], 175.0, 175.0)

        responses: dict[str, tuple[bytes, str]] = {
            ecb_fx_reference.REQUEST_URL: (make_ecb_rss(), "application/rss+xml"),
            t05.ECB_DAILY_XML_URL: (make_ecb_daily_xml(), "application/xml"),
            "TWDUSD%3DX": (make_chart(twd_fx_pts, currency="USD"), "application/json"),
            "/chart/QQQ?": (make_chart(qqq_pts, currency="USD"), "application/json"),
            "/chart/SOXX?": (make_chart(soxx_pts, currency="USD"), "application/json"),
            "/chart/NVDA?": (make_chart(nvda_pts, currency="USD", splits=nvda_splits), "application/json"),
            "/chart/TSM?": (make_chart(tsm_pts, currency="USD"), "application/json"),
            "/chart/000660.KS?": (make_chart(krw_pts, currency="KRW"), "application/json"),
            "/chart/3006.TW?": (make_chart(tw_pts, currency="TWD"), "application/json"),
            "/chart/HPS-A.TO?": (make_chart(cad_pts, currency="CAD"), "application/json"),
            "/chart/BAD1?": (make_chart(bad_pts, currency="USD"), "application/json"),
        }

        def fake_fetch(url: str) -> tuple[bytes, str]:
            if url in responses:
                return responses[url]
            for needle, val in responses.items():
                if needle in url:
                    return val
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)

        shares = {
            "NVDA": {"shares": 24_500_000_000.0, "asof": "2026-09-30", "basis": "common_shares", "source": "SEC_EDGAR_DEI"},
            "TSM": {"shares": 25_930_000_000.0, "asof": "2025-12-31", "basis": "common_shares", "source": "SEC_EDGAR_DEI"},
            "000660.KS": {"shares": 728_000_000.0, "asof": "2026-09-30", "basis": "common_shares", "source": "KRX_EXCHANGE"},
        }

        doc = t05.collect_prices_fx(
            now=NOW,
            symbols=["NVDA", "TSM", "000660.KS", "3006.TW", "HPS-A.TO", "BAD1", "MISS1"],
            fetch_fn=fake_fetch,
            shares_map=shares,
            lineage_map={},
            min_interval=0.0,
            sleep_fn=lambda _: None,
        )

        # 1. NVDA: split day accepted, missing day handled, exact hand-computed returns & drawdown
        nvda = doc["symbols"]["NVDA"]
        self.assertEqual(nvda["price_state"], "QUOTED")
        self.assertEqual(nvda["missing_bars"], 1)
        self.assertEqual(len(nvda["splits"]), 1)
        self.assertAlmostEqual(nvda["price"], 225.0, places=5)
        self.assertAlmostEqual(nvda["ret_6m"], 0.25, places=5)
        self.assertAlmostEqual(nvda["ret_1y"], 0.80, places=5)
        self.assertAlmostEqual(nvda["ret_2y"], 1.25, places=5)
        self.assertAlmostEqual(nvda["cagr_2y"], 0.50, places=5)
        self.assertAlmostEqual(nvda["max_drawdown_12m"], -0.30, places=5)
        self.assertAlmostEqual(nvda["relative_qqq_6m"], 0.15, places=5)
        self.assertAlmostEqual(nvda["relative_soxx_6m"], -0.05, places=5)
        self.assertAlmostEqual(nvda["market_cap_usd"], 225.0 * 24_500_000_000.0, places=1)

        # Verify direct compatibility with scripts/validated_rule_engine.py R06-R09
        screen = vre.evaluate(None, nvda, cutoff=ASOF, symbol="NVDA")
        by_rule = {r["rule_id"]: r["status"] for r in screen["rules"]}
        self.assertEqual(by_rule["R06_REL_MOMENTUM_6M"], "PASS")
        self.assertEqual(by_rule["R07_PRICE_2Y_POSITIVE"], "PASS")
        self.assertEqual(by_rule["R08_REL_MOMENTUM_SOXX_6M"], "FAIL")
        self.assertEqual(by_rule["R09_MAX_DRAWDOWN_12M"], "PASS")

        # 2. TSM ADR (5:1 ratio): market cap uses common_shares / 5
        tsm = doc["symbols"]["TSM"]
        self.assertEqual(tsm["adr_ratio"], 5)
        self.assertEqual(tsm["adr_underlying"], "2330.TW")
        self.assertAlmostEqual(tsm["effective_shares"], 25_930_000_000.0 / 5.0, places=1)
        self.assertAlmostEqual(tsm["market_cap_usd"], 1_037_200_000_000.0, places=1)

        # 3. KRW name (000660.KS): ECB cross rate USD/KRW = 1.10 / 1540.0
        krw = doc["symbols"]["000660.KS"]
        self.assertEqual(krw["price_state"], "QUOTED")
        self.assertEqual(krw["fx_source"], "eu_ecb_fx_reference_cross")
        self.assertAlmostEqual(krw["price_usd"], 200.0, places=4)
        self.assertAlmostEqual(krw["market_cap_usd"], 200.0 * 728_000_000.0, delta=1000.0)

        # 4. TWD fallback via Yahoo TWDUSD=X
        tw = doc["symbols"]["3006.TW"]
        self.assertEqual(tw["fx_source"], "yahoo_fx_fallback_unofficial")
        self.assertAlmostEqual(tw["price_usd"], 100.0 * 0.03125, places=5)

        # 5. Outlier quarantined (named) and missing symbol -> NO_QUOTE
        bad = doc["symbols"]["BAD1"]
        self.assertEqual(bad["price_state"], "QUOTED")  # v3.5.7: a last-bar jump (100 -> 175) is unconfirmed: previous close stays the price
        self.assertEqual(bad["price"], 100.0)
        self.assertIn("最新報價跳動未確認", bad["outlier_note"])
        self.assertNotIn("已查核", bad["outlier_note"])
        self.assertEqual(bad["outlier_jumps"][-1]["move_pct"], 75.0)
        self.assertEqual(doc["quarantined"], [])

        miss = doc["symbols"]["MISS1"]
        self.assertEqual(miss["price_state"], "NO_QUOTE")
        self.assertEqual(miss["status"], "FETCH_FAILED")

        # 6. Sealed shards compatibility with SNAPSHOT_LAZY_KEY_RE & CANADA reported
        shards, meta = t05.build_sealed_price_shards(doc, NOW)
        ts_src = (ROOT / "cloud/src/v213/snapshot-seal.ts").read_text(encoding="utf-8")
        re_str = re.search(r"SNAPSHOT_LAZY_KEY_RE = /(.+)/;", ts_src).group(1)
        lazy_re = re.compile(re_str)
        self.assertGreaterEqual(len(shards), 3)
        for key, body in shards.items():
            self.assertRegex(key, lazy_re)
            self.assertLessEqual(len(body.encode("utf-8")), t05.PRICE_SHARD_MAX_BYTES)
            parsed = json.loads(body)
            self.assertEqual(parsed["schema"], "v213-price-shard-v1")
            for sym_key, row in parsed["rows"].items():
                self.assertEqual(len(row), 5, sym_key)
        us_shard = json.loads(shards["v213:prices:v1:US"])
        self.assertIn("NVDA", us_shard["rows"])
        self.assertIn("BAD1", us_shard["rows"])  # v3.5.7: jump masks returns only, last close stays
        self.assertNotIn("MISS1", us_shard["rows"])
        self.assertEqual(us_shard["metrics"]["BAD1"]["price_state"], "QUOTED")
        self.assertEqual(us_shard["metrics"]["MISS1"]["price_state"], "NO_QUOTE")
        self.assertIn("v213:prices:v1:CANADA", shards)
        ca_shard = json.loads(shards["v213:prices:v1:CANADA"])
        self.assertIn("HPS-A.TO", ca_shard["rows"])
        self.assertEqual(meta["incompatible_markets"], [])

    def test_shard_size_cap_enforced_under_100kb(self):
        # Construct an intentionally oversized US market payload and verify <= 100 KB enforcement
        syms = {}
        for i in range(450):
            s = f"SYM{i:04d}"
            syms[s] = {
                "symbol": s, "market": "US", "currency": "USD", "price_state": "QUOTED", "status": "OK",
                "price": 123.45, "change_pct": 1.23, "asof": "2026-11-26",
                "price_usd": 123.45, "market_cap_usd": 1e10, "ret_6m": 0.1, "ret_6m_start": "2026-05-28",
                "ret_1y": 0.2, "ret_2y": 0.4, "cagr_2y": 0.18, "max_drawdown_12m": -0.15,
                "drawdown_start": "2025-11-26", "relative_qqq_6m": 0.05, "relative_soxx_6m": 0.02, "adr_ratio": None,
            }
        doc = {
            "schema": t05.CACHE_SCHEMA, "generated_at": "2026-11-26T18:00:00Z",
            "fx": {"rates": {"USD": {"usd_per_unit": 1.0}}}, "benchmarks": {}, "symbols": syms,
        }
        shards, _ = t05.build_sealed_price_shards(doc, NOW, max_bytes=100_000)
        self.assertIn("v213:prices:v1:US", shards)
        self.assertLessEqual(len(shards["v213:prices:v1:US"].encode("utf-8")), 100_000)
        # With an impossibly tight budget, oversized shard is dropped cleanly instead of exceeding cap
        dropped, meta = t05.build_sealed_price_shards(doc, NOW, max_bytes=500)
        self.assertEqual(dropped, {})
        self.assertEqual(meta["oversized_markets"], ["US"])

    def test_no_quote_fallback_and_non_blocking_sec_seal(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            out = base / "data/v342-sec-core/output"
            report = json.loads(FIXTURE_REPORT.read_bytes())
            stamp = (NOW - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
            report["coverage"]["sec_identity_retrieved_at"] = stamp
            report["coverage"]["sec_annual_retrieved_at"] = stamp

            with patch.object(seal, "SCRATCH", ROOT), patch.object(seal, "OUT", out):
                # Missing cache file -> {} (never raises)
                self.assertEqual(seal.price_lazy(NOW, path=base / "missing.json"), {})
                # Corrupt cache file -> {} (never raises)
                corrupt = base / "corrupt.json"
                corrupt.write_text("{broken", encoding="utf-8")
                self.assertEqual(seal.price_lazy(NOW, path=corrupt), {})
                # Stale cache file -> {}
                stale = base / "stale.json"
                stale.write_text(json.dumps({
                    "schema": t05.CACHE_SCHEMA, "generated_at": "2026-11-01T00:00:00Z",
                    "fx": {"rates": {}}, "benchmarks": {}, "symbols": {},
                }), encoding="utf-8")
                self.assertEqual(seal.price_lazy(NOW, path=stale), {})

                # Fresh cache -> seals valid lazy price shard alongside SEC objects
                fresh = base / "fresh.json"
                t05.write_cache_atomic(fresh, {
                    "schema": t05.CACHE_SCHEMA, "generated_at": "2026-11-26T17:30:00Z",
                    "fx": {"rates": {"USD": {"usd_per_unit": 1.0}}}, "benchmarks": {},
                    "symbols": {"NVDA": {"symbol": "NVDA", "market": "US", "currency": "USD", "price_state": "QUOTED",
                                         "price": 150.0, "change_pct": 1.0, "asof": "2026-11-26", "price_usd": 150.0}},
                })
                lazy = seal.price_lazy(NOW, path=fresh)
                self.assertEqual(list(lazy.keys()), ["v213:prices:v1:US"])

            # SEC seal still succeeds with 15 objects when price_lazy is empty, and 16 objects when 1 price shard is added
            with patch.object(seal, "SCRATCH", base), patch.object(seal, "OUT", out):
                _, count_empty = seal.write_run(report, b"sec", NOW, {})
                self.assertEqual(count_empty, 15)
                _, count_with_price = seal.write_run(report, b"sec", NOW, lazy, salt="p1")
                self.assertEqual(count_with_price, 16)

    def test_rate_limiter_bounded_retries_and_yahoo_rights_pin(self):
        # Rate limiter enforces <= 2 req/s
        clock = {"t": 100.0}
        sleeps: list[float] = []

        def fake_sleep(s: float) -> None:
            sleeps.append(s)
            clock["t"] += s

        lim = t05.RateLimiter(0.55, monotonic_fn=lambda: clock["t"], sleep_fn=fake_sleep)
        lim.wait()
        lim.wait()
        lim.wait()
        self.assertEqual(len(sleeps), 2)
        self.assertTrue(all(s >= 0.5 for s in sleeps))

        # Bounded retries: 3 attempts on URLError, 1 attempt on HTTP 404
        attempts = {"n": 0}

        def always_timeout(_url: str):
            attempts["n"] += 1
            raise TimeoutError("slow")

        with self.assertRaises(TimeoutError):
            t05.bounded_fetch("https://example.invalid/a", always_timeout,
                              t05.RateLimiter(0.0, sleep_fn=lambda _: None), max_retries=3, sleep_fn=lambda _: None)
        self.assertEqual(attempts["n"], 3)

        attempts["n"] = 0

        def not_found(url: str):
            attempts["n"] += 1
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)

        with self.assertRaises(urllib.error.HTTPError):
            t05.bounded_fetch("https://example.invalid/b", not_found,
                              t05.RateLimiter(0.0, sleep_fn=lambda _: None), max_retries=3, sleep_fn=lambda _: None)
        self.assertEqual(attempts["n"], 1)

        # Yahoo D1 rights pin gate: admitted today, rejected after expiry
        policy = pgate.load_public_price_policy(ROOT, today=ASOF)
        self.assertIn("yahoo_finance_daily_prices", policy["admitted"])
        self.assertEqual(policy["admitted"]["yahoo_finance_daily_prices"]["rights_status"], "operator_accepted_unlicensed")
        self.assertEqual(policy["admitted"]["yahoo_finance_daily_prices"]["audience"], "all_friends")
        self.assertIn("eu_ecb_fx_reference", policy["admitted"])
        expired = pgate.load_public_price_policy(ROOT, today=date(2028, 1, 1))
        self.assertNotIn("yahoo_finance_daily_prices", expired["admitted"])


if __name__ == "__main__":
    unittest.main()
