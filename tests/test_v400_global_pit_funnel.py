"""v4.0 global PIT store (SQLite WAL), 3-stage borderless funnel, multi-exchange roster adapters and borderless pool wiring."""
from __future__ import annotations

import json, sqlite3, sys, time
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import dynamic_pool as dp, global_identity_index as gii, global_pit_store as gps, global_universe as gu  # noqa: E402

CFG = dp.load_config()
LIMITS = json.loads((ROOT / "config/thesis-phase-policy-v1.json").read_text(encoding="utf-8"))["thresholds"]
DAY, ASOF = date(2026, 12, 1), "2026-12-01"
ENDS = ["2024-12-31", "2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]
GROWING = [100e6, 110e6, 120e6, 130e6, 150e6, 175e6, 210e6, 260e6]
FX = {"USD": 1.0, "KRW": 0.00075, "JPY": 0.0065, "GBP": 1.27}


def weekdays(end: date, n: int) -> list[str]:
    out, d = [], end
    while len(out) < n:
        if d.weekday() < 5: out.append(d.isoformat())
        d -= timedelta(days=1)
    return out[::-1]


def fund_rows(sym, vals, metric="quarterlyTotalRevenue", ccy="KRW", lag=40, ends=ENDS):
    return [{"symbol": sym, "metric": metric, "period_end": e, "filed_date": (date.fromisoformat(e) + timedelta(days=lag)).isoformat(), "value": v, "ccy": ccy, "source_id": "kr-opendart"} for e, v in zip(ends, vals)]


def price_rows(sym, px, vol, ccy, end=date(2026, 11, 30), n=70):
    return [{"symbol": sym, "trade_date": d, "close": px, "adj_close": px, "volume": vol, "ccy": ccy} for d in weekdays(end, n)]


@pytest.fixture()
def conn():
    c = gps.connect(); yield c; c.close()


def test_disk_store_is_wal_and_schema_complete(tmp_path):
    c = gps.connect(tmp_path / "data/cache/global_pit.sqlite")
    tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert c.execute("PRAGMA journal_mode").fetchone()[0] == "wal" and {"prices_daily", "fundamentals_pit", "filings_cursor"} <= tables
    c.close()
    ro = gps.open_runtime_store(tmp_path)
    assert isinstance(ro, sqlite3.Connection) and gps.open_runtime_store(tmp_path / "missing") is None
    with pytest.raises(sqlite3.OperationalError): ro.execute("INSERT INTO filings_cursor VALUES ('A','s',NULL,NULL,NULL)")
    ro.close()


def test_point_in_time_reads_have_zero_look_ahead(conn):
    rows = fund_rows("AAA.KS", GROWING) + [{"symbol": "AAA.KS", "metric": "quarterlyTotalRevenue", "period_end": "2026-09-30", "filed_date": "2026-12-20", "value": 999e6, "ccy": "KRW", "source_id": "restated"},
                                           {"symbol": "AAA.KS", "metric": "quarterlyTotalRevenue", "period_end": "2026-12-31", "filed_date": "2027-02-01", "value": 900e6, "ccy": "KRW"},
                                           {"symbol": "AAA.KS", "metric": "quarterlyTotalRevenue", "period_end": "2026-06-30", "filed_date": "2026-06-01", "value": 1.0}]   # filed before its period end: dropped
    assert gps.upsert_fundamentals(conn, rows) == len(GROWING) + 2
    seen = lambda asof: [(r["asOfDate"], r["reportedValue"]["raw"]) for r in gps.pit_series(conn, asof)["AAA.KS"]["quarterlyTotalRevenue"]]  # noqa: E731
    assert seen(ASOF)[-1] == ("2026-09-30", 260e6) and seen("2026-12-20")[-1] == ("2026-09-30", 999e6) and seen("2027-02-01")[-1] == ("2026-12-31", 900e6)
    assert "2026-09-30" not in dict(seen("2026-11-08"))   # filed 2026-11-09
    gps.upsert_prices(conn, price_rows("AAA.KS", 100.0, 1, "KRW") + [{"symbol": "AAA.KS", "trade_date": "2026-12-02", "close": 5.0, "volume": 9, "ccy": "KRW"}])
    assert gps.prices_asof(conn, "AAA.KS", ASOF, 5)[-1][0] == "2026-11-30" and gps.prices_asof(conn, "AAA.KS", "2026-12-02", 1)[0][1] == 5.0


@pytest.mark.parametrize("ccy,want", [("USD", 1.0), ("KRW", 0.00075), ("GBp", 0.0127), ("GBX", 0.0127), ("CHF", None), ("", None)])
def test_fx_usd_matches_global_universe(ccy, want):
    got = gps.fx_usd(ccy, FX)
    assert (got is None and want is None) or got == pytest.approx(want)
    assert gu._fx_for_ccy(ccy, FX) == got


def test_stage0_liquidity_over_25000_rows(conn):
    end, rows = date(2026, 11, 30), []
    for i in range(500):
        kind = i % 5   # 0 pass, 1 price below, 2 illiquid, 3 no fx, 4 stale
        px, vol, ccy = (1000.0, 1e6, "JPY") if kind in (0, 4) else (100.0, 1e6, "JPY") if kind == 1 else (1000.0, 1e3, "JPY") if kind == 2 else (1000.0, 1e6, "CHF")
        rows += price_rows(f"S{i:03d}.T", px, vol, ccy, end - timedelta(days=30) if kind == 4 else end, 50)
    future = [{"symbol": "S000.T", "trade_date": "2026-12-02", "close": 0.01, "adj_close": 0.01, "volume": 1, "ccy": "JPY"}]
    assert gps.upsert_prices(conn, rows + future) == 25_001
    t0 = time.perf_counter(); passed, rejected = gps.liquidity_screen(conn, ASOF, CFG, FX)
    assert time.perf_counter() - t0 < 10.0
    assert (len(passed), rejected) == (100, {"NO_PRICE_DATA": 0, "NO_FX_RATE": 100, "STALE_PRICE": 100, "PRICE_BELOW_MIN": 100, "ILLIQUID": 100})
    assert passed["S000.T"] == {"px_usd": 6.5, "dv_usd": 6.5e6, "last": "2026-11-30", "ccy": "JPY"}


@pytest.mark.parametrize("sym,filed,checked,reason", [
    ("AAPL", "2026-11-01", "2026-12-13T01:00:00Z", "STALE_CADENCE"), ("2330.TW", "2026-11-10", "2026-12-05T01:00:00Z", "TW_MONTHLY_DUE"),
    ("7203.T", None, None, "NEVER_CHECKED"), ("005930.KS", "2026-06-01", "2026-12-14T01:00:00Z", "QUARTERLY_FILING_DUE"),
    ("BHP.AX", "2026-11-20", "2026-12-01T01:00:00Z", None), ("0700.HK", "2026-11-20", "2026-12-20T01:00:00Z", "NEVER_CHECKED"),
    ("9984.T", "2026-12-20", "2026-12-14T01:00:00Z", "QUARTERLY_FILING_DUE")])
def test_stage1_refresh_queue_by_jurisdiction(conn, sym, filed, checked, reason):
    if checked: gps.upsert_cursor(conn, sym, gps.JURISDICTIONS[gps.jurisdiction_of(sym)][0], filed, checked)
    queue = {r["symbol"]: r for r in gps.build_refresh_queue(conn, "2026-12-15", [sym])}
    assert (queue[sym]["reason"] if sym in queue else None) == reason


def test_stage1_orders_by_priority_then_symbol(conn):
    for s, chk in (("AAA", "2026-12-10T00:00:00Z"), ("BBB", "2026-12-12T00:00:00Z"), ("CCC", "2026-12-10T00:00:00Z")): gps.upsert_cursor(conn, s, "sec-edgar", "2026-12-01", chk)
    assert [r["symbol"] for r in gps.build_refresh_queue(conn, "2026-12-15", ["NEW.T"])] == ["NEW.T", "AAA", "CCC", "BBB"]
    assert len(gps.build_refresh_queue(conn, "2026-12-15", limit=2)) == 2


@pytest.mark.parametrize("tier,stored", [(None, None), (1, 1), (2, 2), (3, 3)])
def test_tier_none_stays_null_and_ranks_last(conn, tier, stored):
    gps.upsert_fundamentals(conn, [{"symbol": "T", "metric": "m", "period_end": "2026-09-30", "filed_date": "2026-10-30", "value": 1.0, "tier": tier, "source_id": "a"},
                                   {"symbol": "T", "metric": "m", "period_end": "2026-09-30", "filed_date": "2026-10-01", "value": 2.0, "tier": 3, "source_id": "b"}])
    assert conn.execute("SELECT tier FROM fundamentals_pit WHERE source_id='a'").fetchone()[0] == stored
    assert gps.pit_rows(conn, ASOF)[0][3] == (2.0 if tier is None else 1.0)   # untiered never beats Tier 3


@pytest.mark.parametrize("tier", [0, -1, 4, True, 1.0, "1"])
def test_invalid_tier_raises(conn, tier):
    with pytest.raises(ValueError, match="INVALID_TIER"):
        gps.upsert_fundamentals(conn, [{"symbol": "T", "metric": "m", "period_end": "2026-09-30", "filed_date": "2026-10-30", "value": 1.0, "tier": tier}])


def test_feature_ignores_a_reporting_currency_switch():
    usd = [{"asOfDate": e, "currencyCode": "USD", "reportedValue": {"raw": v}} for e, v in zip(ENDS, GROWING)]
    twd = [{"asOfDate": "2026-12-31", "currencyCode": "TWD", "reportedValue": {"raw": 9e9}}]
    feat = gps._feature({"quarterlyTotalRevenue": usd + twd, "quarterlyGrossProfit": [{"asOfDate": "2026-12-31", "currencyCode": "USD", "reportedValue": {"raw": 1.0}}]})
    assert (feat["revenue_yoy"], feat["currency"], feat["reason"]) == (None, "TWD", "INSUFFICIENT_QUARTER_HISTORY")   # no +3100% from mixing units
    assert gps._feature({"quarterlyTotalRevenue": usd})["currency"] == "USD"


def test_readonly_uri_escapes_special_characters_and_sidecars_are_checked(tmp_path):
    p = tmp_path / "a b#%25[x]" / "global_pit.sqlite"   # '?' cannot exist in a Windows path; '#' and '%' would break an unescaped URI
    gps.connect(p).close()
    ro = gps.connect(p, readonly=True)
    assert ro.execute("SELECT COUNT(*) FROM prices_daily").fetchone()[0] == 0
    ro.close()
    (tmp_path / "x.sqlite-wal").mkdir()
    with pytest.raises(ValueError, match="GLOBAL_PIT_UNSAFE_PATH"): gps.connect(tmp_path / "x.sqlite")


def test_pit_revenue_signals_are_per_filing_and_deterministic(conn, tmp_path):
    ends12 = [(date(2024, 3, 31) + timedelta(days=91 * i)).isoformat() for i in range(8)]
    grow = [{**r, "tier": 1, "source_id": "sec"} for r in fund_rows("HEALTHY", GROWING, ccy="USD", ends=ends12)]
    dead = [{**r, "tier": 1, "source_id": "sec"} for r in fund_rows("STALE_DEAD", [100e6] * 5, ccy="USD", ends=ends12[:5])]
    noisy = [{**r, "tier": 2, "source_id": "x"} for r in fund_rows("TIER2", GROWING, ccy="USD", ends=ends12)] + [{**r, "tier": None} for r in fund_rows("UNTIERED", GROWING, ccy="USD", ends=ends12)]
    gps.upsert_fundamentals(conn, grow + dead + noisy)
    sig = gps.pit_revenue_signals(conn, ASOF)
    by = lambda s: [(x["filed_date"], x["score"], x["basis"]) for x in sig if x["symbol"] == s]  # noqa: E731
    assert {x["symbol"] for x in sig} == {"HEALTHY", "STALE_DEAD"} and sig == sorted(sig, key=lambda x: (x["symbol"], x["filed_date"]))
    h = by("HEALTHY")
    assert [b for _, _, b in h] == ["INSUFFICIENT_QUARTER_HISTORY"] * 4 + ["PIT_REVENUE_YOY"] * 4 and h[0][1] == 0.0
    assert h[4][1] == pytest.approx(150 / 100 - 1) and h[-1][1] == pytest.approx(260 / 130 - 1)   # each filing sees only history filed by then
    assert by("STALE_DEAD")[-1][1:] == (0.0, "PIT_REVENUE_YOY") and all(fd <= ASOF for fd, _, _ in h)
    assert gps.pit_revenue_signals(conn, h[4][0]) == [x for x in sig if x["filed_date"] <= h[4][0]]
    single = gps.connect(); gps.upsert_fundamentals(single, [{**fund_rows("NVDA", [90.0], ccy="USD", ends=["2026-09-30"])[0], "tier": 1}])
    assert gps.pit_revenue_signals(single, ASOF) == [{"symbol": "NVDA", "filed_date": "2026-11-09", "score": 0.0, "basis": "INSUFFICIENT_QUARTER_HISTORY"}]
    single.close()


def seed_kr(conn):
    gps.upsert_fundamentals(conn, fund_rows("000660.KS", [v * 1400 for v in GROWING]) + fund_rows("000660.KS", [v * 1400 * 0.5 for v in GROWING], "quarterlyGrossProfit")
                            + fund_rows("000660.KS", [9e12], ends=["2026-12-31"], lag=45))   # filed 2027-02-14: invisible on DAY
    gps.upsert_prices(conn, price_rows("000660.KS", 200_000.0, 200_000, "KRW") + price_rows("THIN.KS", 200_000.0, 10, "KRW"))


def test_stage2_funnel_features_and_borderless_ranking(conn):
    seed_kr(conn); gps.upsert_fundamentals(conn, fund_rows("THIN.KS", GROWING))
    out = gps.run_global_funnel(conn, ASOF, CFG, FX)
    feat = out["features"]["000660.KS"]
    assert out["stage0"] == {"scanned": 2, "passed": 1, "rejected": {"NO_PRICE_DATA": 0, "NO_FX_RATE": 0, "STALE_PRICE": 0, "PRICE_BELOW_MIN": 0, "ILLIQUID": 1}}
    assert (out["ranked"], feat["quarter_end"], feat["revenue_yoy"], feat["gross_margin"]) == (["000660.KS"], "2026-09-30", pytest.approx(260 / 130 - 1), pytest.approx(0.5))
    assert out["refresh_queue"][0]["reason"] == "NEVER_CHECKED" and gps.run_global_funnel(conn, ASOF, CFG, FX) == out


def pit_inp(conn, cfg=CFG):
    return SimpleNamespace(cfg=cfg, limits=LIMITS, fx_rates=FX, nonsec_symbols={}, nonus_bases_full={}, tw_rows=[], global_identity={"000660.KS": {"name": "SK hynix", "market": "KR", "currency": "KRW"}},
                           static_layers={"000660.KS": ("memory", "記憶體")}, phases={}, leads=set(), pending={}, bars=lambda s: [], fallback_names={}, global_pit=conn)


def test_evaluate_global_reads_the_pit_store_only_in_borderless_mode(conn):
    seed_kr(conn)
    row = gu.evaluate_global(pit_inp(conn), [DAY])[DAY]["000660.KS"]
    assert (row["eligible"], row["ready"], row["quarter"], row["quote_currency"], row["archetype"]) == (True, True, "2026-09-30", "KRW", "HARDWARE_SUPPLY_BOTTLENECK")
    assert row["liquidity"]["px_usd"] == pytest.approx(150.0)
    legacy = {**CFG, "candidates": {**CFG["candidates"], "borderless_global_mode": False}}
    assert gu.evaluate_global(pit_inp(conn, legacy), [DAY])[DAY] == {}   # legacy mode never touches the store


def test_borderless_config_and_collection_reserve():
    g, c = CFG["gates"], CFG["candidates"]
    assert (g["min_us_sec_floor"], g["sec_collection_reserve"], c["borderless_global_mode"], c["borderless_prefilter_top"]) == (0, 24, True, 0)
    us = {f"U{i}": {"symbol": f"U{i}", "cik": i, "name": "u", "market": "US", "eligible": True, "ready": True, "score": 50.0 - i, "flags": [], "phase": None, "basis": "FULL", "yoy": 0.5} for i in range(30)}
    assert len(dp._sec_core_reserve({"order": []}, us, CFG)) == 24 and dp._sec_core_reserve({"order": []}, us, {"gates": {"min_us_sec_floor": 0}}) == []
    assert dp._global_coverage({}, [{"market": "KR", "archetype": "HARDWARE_SUPPLY_BOTTLENECK"}], SimpleNamespace(cfg=CFG))["archetypes_in_top20"] == {"HARDWARE_SUPPLY_BOTTLENECK": 1}


@pytest.mark.parametrize("venue,native,route,want", [
    ("TPEx", "6488", "", "6488.TWO"), ("JPX", "7203", "", "7203.T"), ("JPX", "130a", "", "130A.T"), ("KRX", "5930", "유가", "005930.KS"), ("KRX", "247540", "코스닥", "247540.KQ"),
    ("HKEX", "700", "", "0700.HK"), ("LSE", "BP.", "", "BP.L"), ("LSE", "BT.A", "", "BT-A.L"), ("Xetra", "SAP", "", "SAP.DE"), ("Euronext", "ASML", "Euronext Amsterdam", "ASML.AS"),
    ("Euronext", "X", "Unknown venue", None), ("Nasdaq Nordic", "VOLV B", "Stockholm", "VOLV-B.ST"), ("Nasdaq Nordic", "NOKIA", "Helsinki", "NOKIA.HE"), ("TSX", "RCI.B", "", "RCI-B.TO"),
    ("ASX", "BHP", "", "BHP.AX"), ("SIX", "NESN", "", "NESN.SW"), ("NSE", "RELIANCE", "", "RELIANCE.NS"), ("NYSE", "IBM", "", None), ("JPX", "", "", None)])
def test_canonical_yahoo_tickers(venue, native, route, want):
    assert gii.canonical_yahoo_ticker(venue, native, route) == want


def test_roster_parsers_files_and_identity_roundtrip(tmp_path):
    krx = gii.parse_venue_rows("KRX", [{"종목코드": "5930", "회사명": "삼성전자", "시장구분": "유가"}, {"종목코드": "247540", "회사명": "에코프로비엠", "시장구분": "코스닥"}, {"종목코드": "5930", "회사명": "dup"}])
    assert [(r["yahoo_symbol"], r["venue_code"], r["currency"], r["security_class"]) for r in krx] == [("005930.KS", "XKRX", "KRW", "COMMON_STOCK"), ("247540.KQ", "XKRX", "KRW", "COMMON_STOCK")]
    lse = gii.parse_venue_rows("LSE", [{"tidm": "AZN", "issuername": "AstraZeneca PLC", "category": "EQUITY"}, {"tidm": "ISF", "issuername": "iShares Core FTSE", "category": "ETF"}, {"tidm": "W1", "issuername": "x", "category": "WARRANT"}], adr_map={"AZN.L": "AZN"})
    assert [(r["yahoo_symbol"], r["security_class"], r["adr"], r["currency"]) for r in lse] == [("AZN.L", "COMMON_STOCK", "AZN", "GBX"), ("ISF.L", "ETF", None, "GBX")]
    nordic = gii.parse_venue_rows("Nasdaq Nordic", [{"symbol": "NOVO B", "fullName": "Novo Nordisk", "market": "Copenhagen"}])
    assert (nordic[0]["yahoo_symbol"], nordic[0]["currency"]) == ("NOVO-B.CO", "DKK")
    (tmp_path / "asx.csv").write_text("ASX code;Company name;GICs industry group\nBHP;BHP GROUP LIMITED;Materials\nCBA;COMMONWEALTH BANK;Banks\n", encoding="utf-8")
    asx = gii.load_venue_roster(tmp_path / "asx.csv", "ASX", source_url="https://www.asx.com.au/")
    roster, counts = gu.load_global_identity_roster({"symbol_shards": {"0": {"rows": gii.roster_to_identity_rows(asx)}}})
    assert (sorted(roster), counts, roster["BHP.AX"]["currency"], gu.market_code_of("NESN.SW")) == (["BHP.AX", "CBA.AX"], {"AU": 2}, "AUD", "CH")
    with pytest.raises(gii.GlobalIdentityError): gii.parse_venue_rows("NYSE", [])
    with pytest.raises(gii.GlobalIdentityError): gii.load_venue_roster(tmp_path / ".." / "x.csv", "ASX")
    assert gii.EXPECTED_OFFICIAL_URLS["twse-listed"].startswith("https://openapi.twse.com.tw/")


def test_workbench_payload_loads_us_leaders_beyond_60_numeric_asian_tickers(tmp_path, monkeypatch):
    import workbench_backtest_pit as bt

    asian = [f"{i:04d}.HK" for i in range(1, 66)]
    us = ["AMD", "AVGO", "META", "MSFT", "NVDA"]
    ends10 = ["2024-06-30", "2024-09-30", "2024-12-31", "2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]
    low_vals = [100e6 * (1.01 ** k) for k in range(len(ends10))]
    high_vals = [100e6 * (1.25 ** k) for k in range(len(ends10))]
    days = weekdays(date(2026, 11, 30), 280)

    c = gps.connect(tmp_path / gps.DEFAULT_REL)
    f_rows = [
        *[{**r, "tier": 1, "source_id": "hkex-news"} for s in asian for r in fund_rows(s, low_vals, ccy="HKD", ends=ends10)],
        *[{**r, "tier": 1, "source_id": "sec-edgar"} for s in us for r in fund_rows(s, high_vals, ccy="USD", ends=ends10)],
    ]
    p_rows = [
        *[{"symbol": s, "trade_date": d, "close": 100.0, "adj_close": 100.0, "volume": 1e6, "ccy": "HKD"} for s in asian for d in days],
        *[{"symbol": b, "trade_date": d, "close": 100.0, "adj_close": 100.0, "volume": 1e6, "ccy": "USD"} for b in ("ACWI", "SPY", "QQQ") for d in days],
        *[{"symbol": s, "trade_date": d, "close": 100.0 + idx, "adj_close": 100.0 + idx, "volume": 1e6, "ccy": "USD"} for s in us for idx, d in enumerate(days)],
    ]
    gps.upsert_fundamentals(c, f_rows)
    gps.upsert_prices(c, p_rows)
    c.close()

    seen = {}
    orig = bt.run_pit_backtest

    def spy(signals, prices, rebalances, **kw):
        seen["signals"], seen["prices"] = signals, prices
        return orig(signals, prices, rebalances, **kw)

    monkeypatch.setattr(bt, "run_pit_backtest", spy)
    pay = gps.workbench_payload(tmp_path, DAY)

    assert pay["available"] is True
    assert list(seen["prices"]) == [*asian, *us, "ACWI", "SPY", "QQQ"]
    assert all(len(seen["prices"][s]) == len(days) for s in us)
    for rb in (date(2025, 12, 6), date(2026, 11, 1)):
        vis, _ = bt.pit_visible(seen["signals"], rb)
        assert [s["symbol"] for s in sorted(vis.values(), key=lambda s: (-s["score"], s["symbol"]))[:5]] == us
    windows = pay["backtest"]["windows"]
    assert windows and all(w["n"] == 20 and w["port"] > 0 and w["alpha"]["ACWI"] > 0 for w in windows)
    assert pay["backtest"]["horizons"]["30"]["n"] == 12 and pay["backtest"]["horizons"]["180"]["n"] > 0
