"""T05 unit tests: Yahoo fixtures, split/outlier quarantine, ECB FX, ADR TSM, KRW, R06-R09, shard <=100KB."""
from __future__ import annotations
import json, re, sys, unittest, urllib.error
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_t05_prices_fx as t05, public_prices_provider_gate as pgate, v342_sec_seal as seal, validated_rule_engine as vre  # noqa: E402
from adapters import ecb_fx_reference  # noqa: E402

FIXTURE_REPORT, NOW, ASOF = ROOT / "tests/golive/fixtures/kv-prior/k013.bin", datetime(2026, 11, 26, 18, 0, tzinfo=timezone.utc), date(2026, 11, 26)
def make_ecb_rss(rate_str: str = "1.1000", day_str: str = "2026-11-26") -> bytes:
    about = f"http://www.ecb.europa.eu/stats/exchange/eurofxref/html/eurofxref-graph-usd.en.html?date={day_str}&rate={rate_str}"
    return (f'<?xml version="1.0" encoding="utf-8"?><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns="http://purl.org/rss/1.0/" xmlns:cb="http://www.cbwiki.net/wiki/index.php/Specification_1.1" xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/"><channel><title>ECB</title><link>https://www.ecb.europa.eu</link><description>ECB</description><items><rdf:Seq><rdf:li rdf:resource="{about}"/></rdf:Seq></items></channel><item rdf:about="{about}"><title>{rate_str} USD = 1 EUR {day_str}</title><link>{about}</link><dc:date>{day_str}T14:15:00+01:00</dc:date><cb:statistics><cb:exchangeRate><cb:value frequency="daily" decimals="4">{rate_str}</cb:value><cb:baseCurrency unit_mult="0">EUR</cb:baseCurrency><cb:targetCurrency>USD</cb:targetCurrency></cb:exchangeRate></cb:statistics></item></rdf:RDF>').encode("utf-8")
def make_ecb_daily_xml(day_str: str = "2026-11-26") -> bytes:
    rates = "".join(f'<Cube currency="{c}" rate="{r}"/>' for c, r in (("USD", "1.1000"), ("JPY", "165.00"), ("KRW", "1540.00"), ("SEK", "11.0000"), ("CAD", "1.5400")))
    return f'<?xml version="1.0" encoding="UTF-8"?><gesmes:Envelope xmlns:gesmes="http://www.gesmes.org/xml/2002-08-01" xmlns="http://www.ecb.int/vocabulary/2002-08-01/eurofxref"><Cube><Cube time="{day_str}">{rates}</Cube></Cube></gesmes:Envelope>'.encode("utf-8")
def make_chart(points, *, currency: str = "USD", splits=None) -> bytes:
    return json.dumps({"chart": {"result": [{"meta": {"currency": currency}, "timestamp": [int(datetime(d.year, d.month, d.day, 16, 0, tzinfo=timezone.utc).timestamp()) for d, _, _ in points],
                                             "events": {"splits": splits or {}}, "indicators": {"quote": [{"close": [r for _, _, r in points]}], "adjclose": [{"adjclose": [a for _, a, _ in points]}]}}], "error": None}}).encode("utf-8")
def build_smooth_series(end_day: date, *, p_2y: float, p_1y: float, p_6m: float, p_end: float, peak_12m=None, trough_12m=None, split_day=None, split_ratio: float = 10.0, missing_day=None):
    d2, d1, d6, ds = end_day - timedelta(days=730), end_day - timedelta(days=365), end_day - timedelta(days=182), end_day - timedelta(days=760)
    dp = end_day - timedelta(days=270) if (peak_12m is not None and trough_12m is not None) else None
    dt = end_day - timedelta(days=220) if (peak_12m is not None and trough_12m is not None) else None
    kf = sorted([(ds, p_2y), (d2, p_2y), (d1, p_1y), *(([(dp, peak_12m), (dt, trough_12m)]) if dp and dt else []), (d6, p_6m), (end_day, p_end)], key=lambda x: x[0])
    def interp(day: date) -> float:
        for (d0, v0), (d1_, v1) in zip(kf, kf[1:]):
            if d0 <= day <= d1_: return v0 if (sp := (d1_ - d0).days) == 0 else v0 + (v1 - v0) * ((day - d0).days / sp)
        return kf[-1][1]
    rows, cur, anchors = [], ds, {d2, d1, d6, end_day, split_day, dp, dt}
    while cur <= end_day:
        if cur.weekday() < 5 or cur in anchors:
            if missing_day and cur == missing_day: rows.append((cur, None, None))
            else: adj = round(interp(cur), 6); rows.append((cur, adj, round(adj * split_ratio, 6) if split_day and cur < split_day else adj))
        cur += timedelta(days=1)
    return rows

class T05PricesFxTests(unittest.TestCase):
    def test_split_missing_adr_fx_outlier_r06_r09_and_shards(self):
        split_d, missing_d = date(2025, 6, 10), date(2026, 3, 12)
        sts = int(datetime(split_d.year, split_d.month, split_d.day, 16, 0, tzinfo=timezone.utc).timestamp())
        nvda_pts = build_smooth_series(ASOF, p_2y=100.0, p_1y=125.0, p_6m=180.0, p_end=225.0, peak_12m=250.0, trough_12m=175.0, split_day=split_d, split_ratio=10.0, missing_day=missing_d)
        bad_pts = build_smooth_series(ASOF, p_2y=100.0, p_1y=100.0, p_6m=100.0, p_end=100.0); bad_pts[-1] = (bad_pts[-1][0], 175.0, 175.0)
        resp = {ecb_fx_reference.REQUEST_URL: (make_ecb_rss(), "application/rss+xml"), t05.ECB_DAILY_XML_URL: (make_ecb_daily_xml(), "application/xml"),
                "TWDUSD%3DX": (make_chart([(ASOF - timedelta(days=1), 0.03125, 0.03125), (ASOF, 0.03125, 0.03125)], currency="USD"), "application/json"),
                "/chart/QQQ?": (make_chart(build_smooth_series(ASOF, p_2y=80.0, p_1y=95.0, p_6m=100.0, p_end=110.0)), "application/json"),
                "/chart/SOXX?": (make_chart(build_smooth_series(ASOF, p_2y=80.0, p_1y=95.0, p_6m=100.0, p_end=130.0)), "application/json"),
                "/chart/NVDA?": (make_chart(nvda_pts, splits={str(sts): {"date": sts, "numerator": 10, "denominator": 1, "splitRatio": "10:1"}}), "application/json"),
                "/chart/TSM?": (make_chart(build_smooth_series(ASOF, p_2y=120.0, p_1y=150.0, p_6m=180.0, p_end=200.0)), "application/json"),
                "/chart/000660.KS?": (make_chart(build_smooth_series(ASOF, p_2y=140000.0, p_1y=200000.0, p_6m=224000.0, p_end=280000.0), currency="KRW"), "application/json"),
                "/chart/3006.TW?": (make_chart(build_smooth_series(ASOF, p_2y=80.0, p_1y=90.0, p_6m=96.0, p_end=100.0), currency="TWD"), "application/json"),
                "/chart/HPS-A.TO?": (make_chart(build_smooth_series(ASOF, p_2y=100.0, p_1y=120.0, p_6m=130.0, p_end=140.0), currency="CAD"), "application/json"),
                "/chart/BAD1?": (make_chart(bad_pts), "application/json")}
        def fake_fetch(url: str):
            for k, v in resp.items():
                if url == k or k in url: return v
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        shares = {"NVDA": {"shares": 24_500_000_000.0, "asof": "2026-09-30", "basis": "common_shares", "source": "SEC_EDGAR_DEI"},
                  "TSM": {"shares": 25_930_000_000.0, "asof": "2025-12-31", "basis": "common_shares", "source": "SEC_EDGAR_DEI"},
                  "000660.KS": {"shares": 728_000_000.0, "asof": "2026-09-30", "basis": "common_shares", "source": "KRX_EXCHANGE"}}
        doc = t05.collect_prices_fx(now=NOW, symbols=["NVDA", "TSM", "000660.KS", "3006.TW", "HPS-A.TO", "BAD1", "MISS1"], fetch_fn=fake_fetch, shares_map=shares, lineage_map={}, min_interval=0.0, sleep_fn=lambda _: None)
        nvda = doc["symbols"]["NVDA"]
        self.assertEqual((nvda["price_state"], nvda["missing_bars"], len(nvda["splits"])), ("QUOTED", 1, 1))
        for k, exp, pl in (("price", 225.0, 5), ("ret_6m", 0.25, 5), ("ret_1y", 0.80, 5), ("ret_2y", 1.25, 5), ("cagr_2y", 0.50, 5), ("max_drawdown_12m", -0.30, 5), ("relative_qqq_6m", 0.15, 5), ("relative_soxx_6m", -0.05, 5), ("market_cap_usd", 225.0 * 24_500_000_000.0, 1)):
            self.assertAlmostEqual(nvda[k], exp, places=pl)
        by_rule = {r["rule_id"]: r["status"] for r in vre.evaluate(None, nvda, cutoff=ASOF, symbol="NVDA")["rules"]}
        self.assertEqual({k: by_rule[k] for k in ("R06_REL_MOMENTUM_6M", "R07_PRICE_2Y_POSITIVE", "R08_REL_MOMENTUM_SOXX_6M", "R09_MAX_DRAWDOWN_12M")},
                         {"R06_REL_MOMENTUM_6M": "PASS", "R07_PRICE_2Y_POSITIVE": "PASS", "R08_REL_MOMENTUM_SOXX_6M": "FAIL", "R09_MAX_DRAWDOWN_12M": "PASS"})
        tsm, krw, tw, bad, miss = (doc["symbols"][k] for k in ("TSM", "000660.KS", "3006.TW", "BAD1", "MISS1"))
        self.assertEqual((tsm["adr_ratio"], tsm["adr_underlying"]), (5, "2330.TW"))
        self.assertAlmostEqual(tsm["effective_shares"], 25_930_000_000.0 / 5.0, places=1); self.assertAlmostEqual(tsm["market_cap_usd"], 1_037_200_000_000.0, places=1)
        self.assertEqual((krw["price_state"], krw["fx_source"]), ("QUOTED", "eu_ecb_fx_reference_cross"))
        self.assertAlmostEqual(krw["price_usd"], 200.0, places=4); self.assertAlmostEqual(krw["market_cap_usd"], 200.0 * 728_000_000.0, delta=1000.0)
        self.assertEqual(tw["fx_source"], "yahoo_fx_fallback_unofficial"); self.assertAlmostEqual(tw["price_usd"], 100.0 * 0.03125, places=5)
        self.assertEqual((bad["price_state"], bad["price"], bad["outlier_jumps"][-1]["move_pct"], doc["quarantined"], miss["price_state"], miss["status"]),
                         ("QUOTED", 100.0, 75.0, [], "NO_QUOTE", "FETCH_FAILED"))
        self.assertIn("最新報價跳動未確認", bad["outlier_note"]); self.assertNotIn("已查核", bad["outlier_note"])
        shards, meta = t05.build_sealed_price_shards(doc, NOW)
        lazy_re = re.compile(re.search(r"SNAPSHOT_LAZY_KEY_RE = /(.+)/;", (ROOT / "cloud/src/v213/snapshot-seal.ts").read_text(encoding="utf-8")).group(1))
        self.assertGreaterEqual(len(shards), 3)
        for key, body in shards.items():
            self.assertRegex(key, lazy_re); self.assertLessEqual(len(body.encode("utf-8")), t05.PRICE_SHARD_MAX_BYTES)
            parsed = json.loads(body); self.assertEqual(parsed["schema"], "v213-price-shard-v1")
            for sym_key, row in parsed["rows"].items(): self.assertEqual(len(row), 5, sym_key)
        us, ca = json.loads(shards["v213:prices:v1:US"]), json.loads(shards["v213:prices:v1:CANADA"])
        self.assertTrue("NVDA" in us["rows"] and "BAD1" in us["rows"] and "MISS1" not in us["rows"] and "HPS-A.TO" in ca["rows"])
        self.assertEqual((us["metrics"]["BAD1"]["price_state"], us["metrics"]["MISS1"]["price_state"], meta["incompatible_markets"]), ("QUOTED", "NO_QUOTE", []))

    def test_shard_size_cap_seal_fallback_limiter_and_rights_gate(self):
        syms = {f"SYM{i:04d}": {"symbol": f"SYM{i:04d}", "market": "US", "currency": "USD", "price_state": "QUOTED", "status": "OK", "price": 123.45, "change_pct": 1.23, "asof": "2026-11-26", "price_usd": 123.45, "market_cap_usd": 1e10, "ret_6m": 0.1, "ret_6m_start": "2026-05-28", "ret_1y": 0.2, "ret_2y": 0.4, "cagr_2y": 0.18, "max_drawdown_12m": -0.15, "drawdown_start": "2025-11-26", "relative_qqq_6m": 0.05, "relative_soxx_6m": 0.02, "adr_ratio": None} for i in range(450)}
        big = {"schema": t05.CACHE_SCHEMA, "generated_at": "2026-11-26T18:00:00Z", "fx": {"rates": {"USD": {"usd_per_unit": 1.0}}}, "benchmarks": {}, "symbols": syms}
        shards, _ = t05.build_sealed_price_shards(big, NOW, max_bytes=100_000); dropped, meta = t05.build_sealed_price_shards(big, NOW, max_bytes=500)
        self.assertIn("v213:prices:v1:US", shards); self.assertLessEqual(len(shards["v213:prices:v1:US"].encode("utf-8")), 100_000)
        self.assertEqual((dropped, meta["oversized_markets"]), ({}, ["US"]))
        with TemporaryDirectory() as tmp:
            base, out = Path(tmp), Path(tmp) / "data/v342-sec-core/output"; report = json.loads(FIXTURE_REPORT.read_bytes())
            stamp = (NOW - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ"); report["coverage"]["sec_identity_retrieved_at"] = report["coverage"]["sec_annual_retrieved_at"] = stamp
            corrupt, stale, fresh = base / "corrupt.json", base / "stale.json", base / "fresh.json"
            corrupt.write_text("{broken", encoding="utf-8"); stale.write_text(json.dumps({"schema": t05.CACHE_SCHEMA, "generated_at": "2026-11-01T00:00:00Z", "fx": {"rates": {}}, "benchmarks": {}, "symbols": {}}), encoding="utf-8")
            t05.write_cache_atomic(fresh, {"schema": t05.CACHE_SCHEMA, "generated_at": "2026-11-26T17:30:00Z", "fx": {"rates": {"USD": {"usd_per_unit": 1.0}}}, "benchmarks": {}, "symbols": {"NVDA": {"symbol": "NVDA", "market": "US", "currency": "USD", "price_state": "QUOTED", "price": 150.0, "change_pct": 1.0, "asof": "2026-11-26", "price_usd": 150.0}}})
            with patch.object(seal, "SCRATCH", ROOT), patch.object(seal, "OUT", out):
                for p in (base / "missing.json", corrupt, stale): self.assertEqual(seal.price_lazy(NOW, path=p), {})
                lazy = seal.price_lazy(NOW, path=fresh); self.assertEqual(list(lazy), ["v213:prices:v1:US"])
            with patch.object(seal, "SCRATCH", base), patch.object(seal, "OUT", out):
                self.assertEqual((seal.write_run(report, b"sec", NOW, {})[1], seal.write_run(report, b"sec", NOW, lazy, salt="p1")[1]), (15, 16))
        clock, sleeps = {"t": 100.0}, []; lim = t05.RateLimiter(0.55, monotonic_fn=lambda: clock["t"], sleep_fn=lambda s: (sleeps.append(s), clock.__setitem__("t", clock["t"] + s)))
        lim.wait(); lim.wait(); lim.wait(); self.assertEqual(len(sleeps), 2); self.assertTrue(all(s >= 0.5 for s in sleeps))
        att = {"n": 0}
        with self.assertRaises(TimeoutError): t05.bounded_fetch("https://example.invalid/a", lambda _u: (_ for _ in ()).throw(TimeoutError("slow")) if not att.__setitem__("n", att["n"] + 1) else b"", t05.RateLimiter(0.0, sleep_fn=lambda _: None), max_retries=3, sleep_fn=lambda _: None)
        self.assertEqual(att["n"], 3); att["n"] = 0
        with self.assertRaises(urllib.error.HTTPError): t05.bounded_fetch("https://example.invalid/b", lambda u: (_ for _ in ()).throw(urllib.error.HTTPError(u, 404, "Not Found", {}, None)) if not att.__setitem__("n", att["n"] + 1) else b"", t05.RateLimiter(0.0, sleep_fn=lambda _: None), max_retries=3, sleep_fn=lambda _: None)
        self.assertEqual(att["n"], 1)
        pol = pgate.load_public_price_policy(ROOT, today=ASOF)
        self.assertEqual((pol["admitted"]["yahoo_finance_daily_prices"]["rights_status"], pol["admitted"]["yahoo_finance_daily_prices"]["audience"]), ("operator_accepted_unlicensed", "all_friends"))
        self.assertIn("eu_ecb_fx_reference", pol["admitted"]); self.assertNotIn("yahoo_finance_daily_prices", pgate.load_public_price_policy(ROOT, today=date(2028, 1, 1))["admitted"])

if __name__ == "__main__": unittest.main()
