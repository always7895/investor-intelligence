"""v10.0.0 T1: global parity (master plan section 6 T1)."""
from datetime import date
from types import SimpleNamespace

import pytest

import global_universe as gu


def _ser(**keys):
    return {k: [{"asOfDate": d, "reportedValue": {"raw": v}} for d, v in rows] for k, rows in keys.items()}


def test_nt_period_on_or_after_filing_is_invalid_and_cured_by_next_base_form():
    rows = [("10-Q", "2026-12-09", "2026-10-26")]
    assert gu.nt_cured_on(rows, "NT 10-Q", "2026-12-04", "2026-12-04") == "2026-12-09"
    assert gu.nt_cured_on([("10-Q", "2026-12-09", "2026-07-26")], "NT 10-Q", "2026-12-04", "2026-10-26") is None


def test_subunit_quotes_convert_at_one_hundredth_of_the_major_unit():
    assert [gu._norm_ccy(c) for c in ("ILA", "ZAC", "ZAc", "GBX", "usd")] == [("ILS", 0.01), ("ZAR", 0.01), ("ZAR", 0.01), ("GBP", 0.01), ("USD", 1.0)]
    assert gu.fx_usd("ILA", {"ILS": 0.3}) == pytest.approx(0.003) and gu.fx_usd("ZAC", {}) is None and gu.fx_usd("USD", None) == 1.0
    assert [gu.MARKET_QUOTE_CCY[m] for m in ("IL", "ZA", "UK", "JP")] == ["ILA", "ZAC", "GBX", "JPY"]


FY_Q = [("2025-03-31", 100.0), ("2025-06-30", 110.0), ("2025-12-31", 130.0), ("2026-03-31", 150.0)]


def test_fy_residual_fill_is_atomic_across_the_flow_family():
    ann = [("2025-12-31", 460.0)]
    rm = gu._rows_view(_ser(quarterlyTotalRevenue=FY_Q, annualTotalRevenue=ann, quarterlyNetIncome=[(d, v / 10) for d, v in FY_Q], annualNetIncome=[("2025-12-31", 50.0)]), "2026-06-30")
    assert dict(gu._pit_rows(rm, "quarterlyTotalRevenue", "2026-06-30"))["2025-09-30"] == 120.0
    assert dict(gu._pit_rows(rm, "quarterlyNetIncome", "2026-06-30"))["2025-09-30"] == pytest.approx(16.0)
    # 6274.TWO shape: NI lacks its annual row, so revenue is not filled either
    rm = gu._rows_view(_ser(quarterlyTotalRevenue=FY_Q, annualTotalRevenue=ann, quarterlyNetIncome=[(d, v / 10) for d, v in FY_Q]), "2026-06-30")
    assert "2025-09-30" not in dict(gu._pit_rows(rm, "quarterlyTotalRevenue", "2026-06-30"))
    # residual outside [3%, 70%] of the year, or an annual row not yet visible: no fill
    for a, asof in ((345.0, "2026-06-30"), (460.0, "2025-12-30")):
        rm = gu._rows_view(_ser(quarterlyTotalRevenue=FY_Q, annualTotalRevenue=[("2025-12-31", a)]), asof)
        assert "2025-09-30" not in dict(gu._pit_rows(rm, "quarterlyTotalRevenue", "2026-06-30"))


def test_semi_annual_h2_and_ytd9m_identities():
    semi = _ser(quarterlyTotalRevenue=[("2024-06-30", 40.0), ("2024-12-31", 60.0), ("2025-06-30", 50.0)], annualTotalRevenue=[("2025-12-31", 130.0)])
    rm = gu._rows_view(semi, "2026-03-31", "HK")
    assert dict(gu._pit_rows(rm, "quarterlyTotalRevenue", "2026-03-31"))["2025-12-31"] == 80.0
    ytd = {f"ytd{b}_Q3": [("2025-09-30", y)] for b, y in (("TotalRevenue", 360.0), ("GrossProfit", 36.0), ("OperatingIncome", 18.0), ("NetIncome", 9.0))}
    q = [("2025-03-31", 100.0), ("2025-06-30", 110.0)]
    rm = gu._rows_view(_ser(quarterlyTotalRevenue=q, quarterlyGrossProfit=[(d, v / 10) for d, v in q], **ytd), "2025-12-31")
    assert dict(gu._pit_rows(rm, "quarterlyTotalRevenue", "2025-12-31"))["2025-09-30"] == 150.0
    assert dict(gu._pit_rows(rm, "quarterlyGrossProfit", "2025-12-31"))["2025-09-30"] == pytest.approx(15.0)
    del ytd["ytdNetIncome_Q3"]
    rm = gu._rows_view(_ser(quarterlyTotalRevenue=q, **ytd), "2025-12-31")
    assert "2025-09-30" not in dict(gu._pit_rows(rm, "quarterlyTotalRevenue", "2025-12-31"))


PAIR_Q = [("2025-06-30", 100.0), ("2025-12-31", 120.0), ("2026-03-31", 150.0), ("2026-06-30", 200.0), ("2026-09-30", 260.0)]


def test_paired_quarter_keeps_divergence_ratio_and_operating_pair():
    s = _ser(quarterlyTotalRevenue=PAIR_Q, quarterlyAccountsReceivable=[("2025-06-30", 50.0), ("2026-06-30", 150.0), ("2026-09-30", 170.0)],
             quarterlyOperatingIncome=[("2025-06-30", 5.0), ("2026-06-30", 30.0)], quarterlyGrossProfit=[("2025-06-30", 40.0), ("2026-06-30", 90.0)],
             quarterlyOrdinarySharesNumber=[("2025-06-30", 100.0), ("2026-09-30", 110.0)])
    ends = [d for d, _ in PAIR_Q[-4:]]
    out = gu._parity_pack(s, "2026-10-31", ends, [], PAIR_Q, 0.5)
    assert (1 + out[10]) / 1.5 == pytest.approx((150.0 / 50.0) / (200.0 / 100.0))
    assert out[9] == pytest.approx(0.10)
    assert gu._op_pair(s, "2026-10-31", 70.0, None, 730.0, None) == (30.0, 5.0, 200.0, 100.0)
    assert gu._paired_gm_chg(s, "2026-10-31") == pytest.approx(0.45 - 0.40)


def test_goodwill_rollup_mirror():
    s = _ser(quarterlyGoodwill=[("2025-06-30", 100.0), ("2026-06-30", 600.0)])
    gwd, ixd, stress = gu._gw_pack(s, "2026-10-31", "2026-06-30", 1000.0, -0.01, (1.0, 1.0, 10.0, 10.0), 800.0, 0.45)
    assert (gwd, ixd, stress) == (500.0, None, True)
    assert gu._gw_pack(s, "2026-10-31", "2026-06-30", 1000.0, 0.01, (1.0, 1.0, 10.0, 10.0), 800.0, 0.45)[2] is False
    assert gu._gw_pack({}, "2026-10-31", "2026-06-30", 1000.0, -0.01, (None, None, 1.0, None), None, 0.45) == (None, None, False)


def test_quarter_feed_gap_is_not_seasonality():
    ann = [("2024-12-31", 300.0), ("2025-12-31", 400.0)]
    assert gu._audited_residual_bridge([("2025-06-30", 90.0), ("2025-12-31", 110.0), ("2026-03-31", 120.0)], ann, 0.2) == (None, None, "QUARTER_FEED_GAP")
    assert gu._audited_residual_bridge(PAIR_Q[:4], ann, 0.2) == (None, None, "QUARTER_FEED_GAP")


def test_tw_monthly_revenue_visible_from_the_11th_of_next_month():
    assert not gu._tw_ym_pit_ok("2026-11", date(2026, 12, 5)) and gu._tw_ym_pit_ok("2026-11", date(2026, 12, 11))


def test_collector_and_archetype_helpers():
    assert [gu.identity_to_yahoo_symbol(s, v, m) for s, v, m in (("BBD.B", "TSX", "CA"), ("BA.", "LSE", "UK"), ("7203", "TSE", "JP"), ("BRK.B", "NYSE", "US"))] == ["BBD-B.TO", "BA.L", "7203.T", None]
    semi = _ser(quarterlyTotalRevenue=[("2025-06-30", 1.0), ("2025-12-31", 1.0), ("2026-06-30", 1.0)])
    assert not gu.nonsec_needs_repair(semi, market="HK") and gu.nonsec_needs_repair(_ser(quarterlyTotalRevenue=[("2026-03-31", 1.0), ("2026-06-30", 1.0)]))
    inp = SimpleNamespace(records={"1": {"t": "TSM", "s": "3674"}}, root=gu.ROOT)
    assert gu._adr_sic(inp, "2330.tw") == "3674" and gu._adr_sic(inp, "0000.TW") is None


def test_r1_quote_currency_follows_listing_subunits(tmp_path):
    import json, sqlite3
    from unittest.mock import patch
    import core_primitives as cp
    import publish_sealed_snapshot as pub
    from tests.test_security_and_invariants import AS_OF, _v51_min_rt, dp
    from tests.test_v800_global import _ser as _ser7
    inp = dp.Inputs(_v51_min_rt(tmp_path / "rt"))  # USD-quoted London line: 0.90 USD, not 0.90 GBP = 1.14 USD
    inp.fx_rates, inp.global_identity = {"USD": 1.0, "GBP": 1.27}, {"USDQ.L": {"currency": "USD"}}
    inp.bars = lambda _s: [[int(f"{AS_OF:%Y%m%d}"), 0.90, 0.90, 2e6]] * 100
    row = gu.evaluate_global_symbol("USDQ.L", _ser7(quarterlyTotalRevenue=1e10), AS_OF, inp)
    assert (row["quote_currency"], row["exit_reason"]) == ("USD", "PRICE_BELOW_MIN")
    conn, seen = sqlite3.connect(":memory:"), {}  # a name outside Stage-0 keeps its prices_daily ccy
    conn.executescript(gu.SCHEMA)
    funnel = {"series": {}, "ranked": [], "features": {}, "slices": {"1234.TA": [["2026-12-10", 1.0, 1.0, 1.0, 1.0, "ILS"]]}}
    view = SimpleNamespace(cfg={"candidates": {"borderless_global_mode": True}}, global_pit=conn)
    with patch.object(gu, "run_global_funnel", lambda *a: funnel), patch.object(gu, "evaluate_global_symbol", lambda s, ser, d, v, **kw: seen.setdefault(s, v.price_currencies.get(s))):
        gu._evaluate_global(view, [AS_OF], only={"1234.TA"})
    assert seen == {"1234.TA": "ILS"}
    bars = tmp_path / "rt/data/cache/universe_prices/bars"
    for sym, vol in (("JOX.JO", 1e5), ("TAX.TA", 5e3)):  # 1000 minor units: R5.5M -> $55k/day, ILA 5M -> $14k/day
        (bars / cp.bar_cache_name(sym)).write_text(json.dumps([[20261101 + i, 1000.0 + i % 3, 1000.0 + i % 3, vol] for i in range(25)]))
    fx = {"USD": 1.0, "ZAR": 0.055, "ILS": 0.28}
    assert [gu._stage0_tier(tmp_path / "rt", s, {"market": m, "currency": c}, fx, 5e6, 2) for s, m, c in (("JOX.JO", "ZA", "ZAR"), ("TAX.TA", "IL", "ILS"))] == [None, None]
    assert [pub.quote_currency(s) for s in ("X.TA", "X.JO", "X.L")] == [("ILS", 0.01), ("ZAR", 0.01), ("GBP", 0.01)] and pub.quote_currency("X.TA", "USD") == ("USD", 1.0)


def test_r1_half_year_basis_only_in_semi_markets_with_true_halves():
    gapped = {"quarterlyTotalRevenue": [("2024-06-30", 100.0), ("2024-12-31", 110.0), ("2025-06-30", 105.0)], "annualTotalRevenue": [("2024-12-31", 400.0), ("2025-12-31", 444.4)]}
    for mkt in ("JP", "TW", "HK"):  # JP/TW never; HK Q2 + Q4 = 210 < 80% of FY 400 proves 3-month rows
        rm = gu._rows_view(_ser(**gapped), "2026-06-30", mkt)
        assert "2025-12-31" not in dict(gu._pit_rows(rm, "quarterlyTotalRevenue", "2026-06-30"))
        assert not gu._semi_cadence(dict(gapped["quarterlyTotalRevenue"]), mkt, dict(gapped["annualTotalRevenue"]))
    halves = {"2024-06-30": 190.0, "2024-12-31": 210.0, "2025-06-30": 200.0}
    assert gu._semi_cadence(halves, "HK", {"2024-12-31": 400.0}) and not gu._semi_cadence({**halves, "2025-03-31": 90.0}, "DE")
    one, two = _ser(quarterlyTotalRevenue=[("2026-06-30", 1.0)]), _ser(quarterlyTotalRevenue=[("2025-12-31", 1.0), ("2026-06-30", 1.0)])
    assert gu.nonsec_needs_repair(one, market="DE") and gu.nonsec_needs_repair(one, market="UK") and gu.nonsec_needs_repair(two, market="JP")
    assert not gu.nonsec_needs_repair(two, market="HK")


def test_r1_goodwill_rows_must_be_near_the_quarter():
    s = _ser(quarterlyGoodwill=[("2021-06-30", 100.0), ("2022-06-30", 600.0)])
    assert gu._gw_pack(s, "2026-10-31", "2026-09-30", 1000.0, -0.01, (1.0, 1.0, 10.0, 10.0), 800.0, 0.45) == (None, None, False)
