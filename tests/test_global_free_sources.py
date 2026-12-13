"""Offline tests for scripts/global_free_sources.py; every fetch goes through a mocked fetch_fn."""; import contextlib, html, io, json, os, time; from unittest import mock; from datetime import date; from urllib.error import HTTPError; from urllib.parse import urlsplit; import pytest; import global_free_sources as g
def fake(routes, calls):
    """url-substring -> bytes | JSON-able | Exception | iterator of those; unmatched -> 404."""
    def fetch(url):
        calls.append(url); val = next((v for k, v in routes.items() if k in url), HTTPError(url, 404, "nf", None, None)); val = next(val) if hasattr(val, "__next__") else val
        if isinstance(val, Exception): raise val
        return val if isinstance(val, bytes) else json.dumps(val).encode()
    return fetch
def chain(symbol, routes, calls=None, **kw): return g.fetch_global_options_chain(symbol, fetch_fn=fake(routes, [] if calls is None else calls), **kw)
def test_config_integrity_and_ssrf_allowlist():
    for src in g.SRC.values(): assert {"ttl_seconds", "license", "delay_label", "authority_rank", "urls"} <= set(src); assert all(urlsplit(u).scheme == "https" and urlsplit(u).hostname in g.ALLOWED for u in src["urls"].values())
    blob = json.dumps(g.CFG).lower(); assert "cboe" not in blob and "stooq" not in blob; assert g._assert_allowed_host("https://api.gleif.org/api/v1/lei-records") == "api.gleif.org"
    for bad in ("http://api.gleif.org/", "https://127.0.0.1/", "https://localhost/", "https://[::1]/", "https://evil.example.com/", "https://api.gleif.org:8443/", "https://u@api.gleif.org/"):
        with pytest.raises(ValueError): g._assert_allowed_host(bad)
def test_taiwan_full_market_merges_twse_and_tpex(tmp_path): calls, tw, two = [], lambda **kv: [{"Code": "2330", **kv}], lambda **kv: [{"SecuritiesCompanyCode": "5274", **kv}]; routes = {"t187ap03_L": tw(**{"公司簡稱": "台積電"}), "BWIBBU_ALL": tw(PEratio="23.00"), "t187ap17_L": tw(**{"毛利率(%)": "66.79"}), "STOCK_DAY_ALL": tw(ClosingPrice="2,260.00") + [{"Code": "2059", "Name": "川湖", "ClosingPrice": "--"}], "t187ap05_L": tw(**{"營業收入-去年同月增減(%)": "59.7"}), "MI_MARGN": tw(**{"融資今日餘額": "26601"}), "T86": {"fields": ["證券代號", "三大法人買賣超股數"], "data": [["2330", "1,234,567"]]}, "mopsfin_t187ap03_O": two(CompanyAbbreviation="信驊"), "peratio_analysis": two(PriceEarningRatio="78.18"), "mopsfin_t187ap06_O_ci": two(**{"營業收入": "1000", "營業毛利（毛損）": "702.3", "本期淨利（淨損）": "445.7"})}; out = g.fetch_taiwan_full_market(cache_dir=tmp_path, fetch_fn=fake(routes, calls)); t, a, r = out["2330.TW"], out["5274.TWO"], out["2059.TW"]; assert [t[k] for k in ("name_zh", "close", "pe", "rev_yoy_pct", "gm_pct", "margin_bal", "inst_net_shares", "cash")] == \
        ["台積電", 2260.0, 23.0, 59.7, 66.79, 26601.0, 1234567.0, None]; assert [a[k] for k in ("name_zh", "pe", "gm_pct", "om_pct", "nm_pct", "inst_net_shares")] == ["信驊", 78.18, 70.23, None, 44.57, None]; assert "institutional" in a["source_meta"]["failed_roles"] and (r["name_zh"], r["close"]) == ("川湖", None) and len(calls) == 16
def test_option_parsers_taifex_asx_hkex_tmx(): row = lambda cp, sess="一般", c="TXO": {"Contract": c, "ContractMonth(Week)": "202612", "StrikePrice": "23000", "CallPut": cp, "Close": "-", "Volume": "10", "OpenInterest": "300", "TradingSession": sess}; tw = chain("^TWII", {"MarketReportOpt": [row("買權"), row("賣權"), row("買權", "盤後"), row("買權", c="CDO")]}); assert tw["ok"] and len(tw["contracts"]) == 2 and tw["call_put_oi_ratio"] == 1.0 and tw["contracts"][0]["price"] is None; side = lambda t, px, oi: {"chainType": t, "dateExpiry": "2026-12-17", "priceExercise": 23, "priceLast": px, "volume": 8, "openInterest": oi}; items = [{"exerciseGroups": [{"call": side("Call", 33.6, 200), "put": side("Put", 0, 100)}]}]; au = chain("BHP.AX", {"/BHP/options": {"data": {"expiryGroups": {"items": items}}}}); assert (au["ok"], au["currency"], au["call_put_oi_ratio"], au["contracts"][1]["price"]) == (True, "AUD", 2.0, None); rows = "30DEC26   335.00 C   10.00 11.00 9.00 10.50 -1.00 35 512 287 -39\r\n30DEC26   335.00 P   1 1 1 11.00 N/A 30 40 100 2"; report = f"CLASS TCH - TENCENT HOLDINGS LTD   CLOSING PRICE HK$ 334.400\r\n\r\n{rows}\r\n\r\nCLASS XYZ - OTHER\r\n".encode(); calls = []; hk = chain("0700.HK", {"dqe261204": report}, calls, asof_date=date(2026, 12, 6)); assert [u[-10:-4] for u in calls] == ["261204"] and (hk["spot"], hk["atm_iv"], hk["implied_move_pct"]) == (334.4, 0.325, 6.43); rec = {"call": {"expiry_date": "2026-12-11", "strike_price": 248, "last_price": 21.8, "volume": 75, "open_interest": 10, "volatility": 32.0}}; ca = chain("RY.TO", {"m-x.ca": f"<tr data-row='{html.escape(json.dumps(rec))}'>".encode()}); assert ca["ok"] and ca["contracts"][0]["iv"] == 0.32 and ca["exchange"] == "MX"
def test_yahoo_crumb_retry_and_fail_closed(): opt = lambda p: {"strike": 360.0, "lastPrice": p, "volume": 5, "openInterest": 9, "impliedVolatility": 0.4, "expiration": 1796947200}; body = {"optionChain": {"result": [{"quote": {"regularMarketPrice": 358.4}, "options": [{"calls": [opt(7.0)], "puts": [opt(9.0)]}]}]}}; calls = []; res = chain("TSM", {"getcrumb": b"abc", "/options/TSM": iter([HTTPError("u", 401, "x", None, None), body])}, calls); assert res["ok"] and res["source_id"] == "yahoo_options" and (res["atm_iv"], res["implied_move_pct"]) == (0.4, 4.46); assert sum("getcrumb" in u for u in calls) == 2 and calls[-1].endswith("crumb=abc") and res["expirations"] == ["2026-12-11"]; bad = chain("TSM", {"getcrumb": b"abc", "/options/TSM": HTTPError("u", 500, "x", None, None), "api.nasdaq.com": b"not json"}); assert not bad["ok"] and "yahoo_options:" in bad["reason"] and "nasdaq_us_options:" in bad["reason"] and bad["contracts"] == []; assert "INSTRUMENT_ID_REQUIRED" in chain("ERIC-B.ST", {})["reason"] and not chain("BHP.AX", {"/BHP/": {"data": {}}})["ok"]
def test_fx_macro_and_adr_parity(tmp_path): chart = lambda px: {"chart": {"result": [{"meta": {"regularMarketPrice": px, "regularMarketTime": 1796418901}}]}}; routes = {"frankfurter": {"date": "2026-12-04", "rates": {"EUR": 0.92584}}, "id=DGS10": b"date,DGS10\n2026-12-03,4.10\n2026-12-04,.\n", "id=T10Y2Y": b"d,v\n2026-12-04,0.55\n", "id=BAML": b"d,v\n2026-12-04,2.95\n", "%5EIRX": chart(4.25), "%5EVIX": chart(21.67), "%5ETNX": chart(4.2), "TWD%3DX": chart(31.5)}; m = g.fetch_fx_and_macro(cache_dir=tmp_path, fetch_fn=fake(routes, [])); assert (m["risk_free_rate"], m["vix"], m["tnx_10y"], m["hy_spread"], m["yield_curve_2s10s"]) == (0.0425, 21.67, 4.2, 2.95, 0.55); assert m["fx_usd_rates"] == {"USD": 1.0, "EUR": 0.92584, "TWD": 31.5} and m["asof"] == "2026-12-04"; assert list(m["source_meta"]["errors"]) == ["DTB3"] and m["source_meta"]["dates"]["DGS10"] == "2026-12-03"; adr = g.compute_adr_parity(2260, "TWD", 358.41, 5, m["fx_usd_rates"]); assert (adr["valid"], adr["implied_adr_usd"], adr["spread_pct"]) == (True, 358.7302, -0.0892); assert not g.compute_adr_parity(2260, "TWD", 358.41, 0, {})["valid"] and not g.compute_adr_parity(None, "JPY", 1, 1, {"JPY": 150})["valid"]
def test_ttl_cache_hit_then_expiry(tmp_path):
    calls, routes = [], {"/BHP/": {"data": {"expiryGroups": {"items": []}}}}
    for _ in range(2): chain("BHP.AX", routes, calls, cache_dir=tmp_path)
    assert len(calls) == 1; [os.utime(p, (time.time() - 10_000,) * 2) for p in tmp_path.iterdir()]; chain("BHP.AX", routes, calls, cache_dir=tmp_path); assert len(calls) == 2
def test_taifex_stock_option_auto_mapping_and_per_host_user_agents(monkeypatch):
    assert g.SRC["taifex_options"]["ids"]["2330.TW"] == "CDO" and g.ROUTES[".TW"] == "taifex_options"; row = lambda c: {"Contract": c, "ContractMonth(Week)": "202612", "StrikePrice": "1000", "CallPut": "買權", "Close": "12", "Volume": "1", "OpenInterest": "5", "TradingSession": "一般"}; res = chain("2330.TW", {"MarketReportOpt": [row("CDO"), row("TXO")]}); assert res["ok"] and res["currency"] == "TWD" and [c["strike"] for c in res["contracts"]] == [1000.0]; seen = []; monkeypatch.setattr(g._OPENER, "open", lambda req, timeout: seen.append(req) or io.BytesIO(b"{}")); monkeypatch.setenv("SEC_CONTACT_EMAIL", "research@example.com"); monkeypatch.delenv("SEC_USER_AGENT", raising=False)
    for url in ("https://zh.wikipedia.org/w/api.php", "https://www.sec.gov/files/company_tickers_exchange.json", "https://api.gleif.org/api/v1/x"): assert g._http_get(url) == b"{}"
    wiki, sec, other = (r.get_header("User-agent") for r in seen); assert wiki == g.CFG["user_agents"]["zh.wikipedia.org"] and "research@example.com" in sec and other == g._HEADERS["User-Agent"]


def test_ce149_wikidata_exchanges_treasury_curve_and_tw_regulatory_notices():
    """CE-149: free Wikidata exchange feed, PIT US Treasury curve (macro only) and TWSE/TPEx attention/disposition tags all fail closed."""
    import inspect
    import build_identity_shards as shards
    import industry_rotation as ir

    def binding(qid, ticker, en, tw=None):
        row = {"ex": {"value": f"http://www.wikidata.org/entity/{qid}"}, "ticker": {"value": ticker}, "en": {"value": en}}
        return {**row, "tw": {"value": tw}} if tw else row

    good = [binding(qid, f"W{i}", f"Co {qid} {i}") for qid in shards.WIKIDATA_VENUES for i in range(60)]
    bad = [binding("Q171240", "bad ticker!", "Bad"), binding("Q171240", "NONAME", ""), binding("Q999", "OTHER", "Unknown exchange"), "junk", {"ex": 1}]
    extra = [binding("Q171240", "vod", "Vodafone Group", "沃達豐"), binding("Q171240", "VOD", "Vodafone Group plc")]
    rows = shards.parse_feed(shards.WIKIDATA_FEED, json.dumps({"results": {"bindings": good + bad + extra}}).encode())
    assert len(rows) == 9 * 60 + 1 >= shards.MINIMUM_ROWS[shards.WIKIDATA_FEED] and shards.WIKIDATA_FEED in shards.OPTIONAL_FEEDS
    assert {r[1] for r in rows} == {"LSE", "IDX", "SET", "BURSA", "TASE", "TADAWUL", "GPW", "BME", "JSE"}
    assert next(r for r in rows if r[0] == "VOD") == ["VOD", "LSE", "UK", "United Kingdom", "Vodafone Group", "沃達豐", "COMMON_STOCK", "GBX"]
    with pytest.raises(Exception):
        shards.parse_feed(shards.WIKIDATA_FEED, b"<html>rate limited</html>")
    with pytest.raises(shards.IdentityShardError, match="IDENTITY_WIKIDATA_SCHEMA"):
        shards.parse_feed(shards.WIKIDATA_FEED, json.dumps({"results": {}}).encode())
    direct = ({"id": "lse-main-market", "rows": 1}, [["VOD", "LSE", "UK", "United Kingdom", "VODAFONE GROUP PLC", None, "COMMON_STOCK", "GBX"]])
    filled = shards.wikidata_fill_only([({"id": shards.WIKIDATA_FEED, "rows": len(rows)}, rows), direct])
    assert filled[0] == direct and filled[1][0]["rows"] == len(rows) - 1 and all(r[0] != "VOD" for r in filled[1][1])

    csv_raw = b'Date,"1 Mo","2 Yr","10 Yr","30 Yr"\n12/11/2026,4.29,4.74,4.88,5.26\n12/10/2026,4.29,4.78,4.93,5.30\n'
    assert ir.parse_treasury_yield_curve_csv(csv_raw) == {"date": "2026-12-11", "y2": 4.74, "y10": 4.88, "y30": 5.26, "spread_10y_2y_bps": 14.0, "source": "home.treasury.gov daily par yield curve"}
    assert ir.parse_treasury_yield_curve_csv(csv_raw, date(2026, 12, 10))["spread_10y_2y_bps"] == 15.0
    for raw, as_of in ((b"<html>maintenance</html>", None), (b"Date,2 Yr\n12/11/2026,4.7\n", None), (b'Date,"2 Yr","10 Yr","30 Yr"\n12/11/2026,x,4.8,5\n', None), (csv_raw, date(2026, 12, 9))):
        with pytest.raises(ValueError):
            ir.parse_treasury_yield_curve_csv(raw, as_of)
    seen, curve = [], {"2025": csv_raw.replace(b"2026", b"2025").replace(b"12/11", b"12/31"), "2026": b'Date,"2 Yr","10 Yr","30 Yr"\n'}
    def opener(url):
        seen.append(url); body = curve[url.split("/all?")[0][-4:]]
        return lambda *_a, **_k: contextlib.nullcontext(io.BytesIO(body))
    with mock.patch.object(ir.cp, "opener_for", opener), mock.patch.object(ir.cp, "read_bounded_stream", lambda r, _n: r.read()):
        assert ir.fetch_treasury_yields(date(2026, 1, 1))["date"] == "2025-12-31" and len(seen) == 2  # January falls back to last year's CSV
        curve["2025"] = b"<html>down</html>"; assert ir.fetch_treasury_yields(date(2026, 1, 1)) is None
    assert "treasury" not in inspect.getsource(ir.rank_companies) and "treasury" not in str(inspect.signature(ir.build_rotation))

    payloads = {
        "twse_attention": json.dumps([{"Code": "2330", "Name": "TSMC"}, {"Code": "", "Name": ""}]).encode(),
        "twse_disposition": json.dumps([{"Code": "2330"}]).encode(),
        "tpex_attention": json.dumps([{"SecuritiesCompanyCode": "1591"}]).encode(),
        "tpex_disposition": json.dumps([{"SecuritiesCompanyCode": "8155"}]).encode(),
    }
    assert g.parse_tw_regulatory_notices(payloads) == {"2330.TW": {"attention": True, "disposition": True}, "1591.TWO": {"attention": True, "disposition": False}, "8155.TWO": {"attention": False, "disposition": True}}
    for broken in (b"", b"<html>busy</html>", b'{"error": 1}', b'["x"]'):
        with pytest.raises(Exception):
            g.parse_tw_regulatory_notices({**payloads, "tpex_disposition": broken})
    routes = {urlsplit(u).path: payloads[role] for role, u in g.SRC["tw_regulatory"]["urls"].items()}
    assert g.fetch_tw_regulatory_notices(cache_dir=None, fetch_fn=fake(routes, []))["8155.TWO"]["disposition"] is True
    assert g.fetch_tw_regulatory_notices(cache_dir=None, fetch_fn=fake({"tpex_disposal": b"<html/>", **routes}, [])) is None


def test_r1_wikidata_normalization_xlsx_bounds_treasury_staleness_and_tw_regulatory_windows():
    """R1: Wikidata fail-closed + ticker/venue canonicalization + non-common filter; OOXML XFD bound; Treasury per-row/staleness; TW notice windows + PIT + URL allowlist."""
    import build_identity_shards as shards
    import core_primitives as cp
    import industry_rotation as ir

    b = lambda qid, t, en: {"ex": {"value": f"http://www.wikidata.org/entity/{qid}"}, "ticker": {"value": t}, "en": {"value": en}}
    with pytest.raises(shards.IdentityShardError, match="IDENTITY_WIKIDATA_SCHEMA"):
        shards.parse_wikidata_listings(json.dumps({"results": {"bindings": []}}).encode())
    rows = shards.parse_wikidata_listings(json.dumps({"results": {"bindings": [b("Q171240", "VOD.L", "Vodafone"), b("Q171240", "BT.A", "BT Group"), b("Q59551", "PKO.WA", "PKO BP"), b("Q171240", "SMT", "Scottish Mortgage Investment Trust"), b("Q171240", "ISF", "iShares Core FTSE 100 UCITS ETF"), b("Q2006583", "9999", "Saudi REIT Fund")]}}).encode())
    assert [r[:2] for r in rows] == [["PKO", "GPW"], ["BT.A", "LSE"], ["VOD", "LSE"]] and "P582" in shards.WIKIDATA_QUERY and "P576" in shards.WIKIDATA_QUERY
    assert shards._wd_ticker("700.HK", ("HKEX", "HK", "Hong Kong", "HKD")) == "0700" and shards._wd_ticker("SAP.DE", None) == "SAP"
    filled = shards.wikidata_fill_only([({"id": shards.WIKIDATA_FEED}, rows), ({"id": "lse"}, [["VOD", "LONDON STOCK EXCHANGE", "UK"]])])
    assert [r[0] for r in filled[1][1]] == ["PKO", "BT.A"]  # venue alias canonicalized before the taken check
    assert shards._xl_col("XFD1", 0) == 16383 and shards._xl_col("C1", 2) == 2
    for ref, nxt in (("XFE1", 0), (None, 16384), ("A1", 3)):
        with pytest.raises(ValueError, match="XLSX_COLUMN_RANGE"):
            shards._xl_col(ref, nxt)

    head = b'Date,"2 Yr","10 Yr","30 Yr"\n'
    assert ir.parse_treasury_yield_curve_csv(head + b"12/11/2026,,,\n12/10/2026,4.78,4.93,5.30\n", date(2026, 12, 11))["date"] == "2026-12-10"
    with pytest.raises(ValueError):
        ir.parse_treasury_yield_curve_csv(head + b"12/31/2099,4,4,4\n")  # default as_of is today: no future rows
    served, curve = [], {"2026": head + b"01/02/2026,4.7,4.8,5.2\n", "2025": head + b"12/31/2025,4.7,4.8,5.2\n"}
    def opener(url):
        served.append(url.split("/all?")[0][-4:])
        return lambda *_a, **_k: contextlib.nullcontext(io.BytesIO(curve[served[-1]]))
    with mock.patch.object(ir.cp, "opener_for", opener), mock.patch.object(ir.cp, "read_bounded_stream", lambda r, _n: r.read()):
        assert ir.fetch_treasury_yields(date(2026, 1, 12)) is not None and ir.fetch_treasury_yields(date(2026, 1, 13)) is None  # 11 days stale
        curve["2026"] = b"<html/>"; served.clear(); assert ir.fetch_treasury_yields(date(2026, 3, 2)) is None and served == ["2026"]  # no prior-year fallback after Jan 10

    p = lambda role, rows: {role: json.dumps(rows).encode()}
    today = date(2026, 7, 15)
    disp = [{"Code": "2330", "DispositionPeriod": "1150710~1150723"}, {"Code": "2317", "DispositionPeriod": "115/06/24～115/07/09"}, {"Code": "2454", "DispositionPeriod": "1150720~1150801"}, {"Code": "1234", "Date": "1150716"}, {"Code": "123456", "DispositionPeriod": ""}, {"Code": "12345"}]
    assert g.parse_tw_regulatory_notices(p("twse_disposition", disp), today) == {"2330.TW": {"attention": False, "disposition": True}}
    for bad in ({}, p("tpex_attention", [{"Symbol": "1591"}])):
        with pytest.raises(ValueError, match="TW_REGULATORY_SCHEMA"):
            g.parse_tw_regulatory_notices(bad, today)
    assert g.fetch_tw_regulatory_notices(cache_dir=None, fetch_fn=fake({}, []), as_of=date(2020, 1, 2)) is None  # historical as_of never reads today's live list
    calls = []; routes = {urlsplit(u).path: [{"Code": "2330"}] for u in g.SRC["tw_regulatory"]["urls"].values()}
    assert g.fetch_tw_regulatory_notices(cache_dir=None, fetch_fn=fake(routes, calls)) is not None and len(calls) == 4
    with mock.patch.dict(g.SRC["tw_regulatory"]["urls"], {"twse_attention": "https://openapi.twse.com.tw/v1/exchangeReport/X"}):
        calls.clear(); assert g.fetch_tw_regulatory_notices(cache_dir=None, fetch_fn=fake(routes, calls)) is None and not any("exchangeReport" in c for c in calls)
    for bad in ("https://openapi.twse.com.tw/v1/announcement/../exchangeReport/X", "https://openapi.twse.com.tw/v1/announcement/%2e%2e/exchangeReport/X"):  # R2: ".." traversal refused before fetch
        with mock.patch.dict(g.SRC["tw_regulatory"]["urls"], {"twse_attention": bad}):
            calls.clear(); assert g.fetch_tw_regulatory_notices(cache_dir=None, fetch_fn=fake(routes, calls)) is None and not any("exchangeReport" in c for c in calls)
    assert g.fetch_tw_regulatory_notices(cache_dir=None, fetch_fn=fake(routes, []), as_of=date(2020, 1, 1)) is None
    assert g.fetch_tw_regulatory_notices(cache_dir=None, fetch_fn=fake(routes, []), as_of=g.datetime.now(g.timezone.utc).date()) is not None  # UTC day, not host-local date.today()
    assert g._OPENER and any(isinstance(h, cp.NoRedirectHandler) for h in g._OPENER.handlers) and cp.NoRedirectHandler().redirect_request(None, None, 302, "", {}, "https://evil.example.com/") is None
