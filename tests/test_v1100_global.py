from datetime import date
from types import SimpleNamespace as NS

import pytest, sympy as sp

import dynamic_pool as dp, global_universe as gu

D, A = date(2026, 12, 14), pytest.approx
S = lambda c="TWD", **k: {m: [{"asOfDate": d, "currencyCode": c, "reportedValue": {"raw": v}} for d, v in r] for m, r in k.items()}
Q = lambda *v: [(f"202{5 + (i > 2)}-{('06-30', '09-30', '12-31', '03-31')[i % 4]}", x) for i, x in enumerate(v) if x]
I = lambda **k: NS(cfg=dp.load_config(), limits={}, fx_rates={"USD": 1.0, "TWD": 0.03, "GBP": 1.3}, bars=lambda s: [[20261201 + i, 50.0, 50.0, 1e6] for i in range(10)], **k)


def ev(sym, ser, **k):
    m = {}
    return gu.evaluate_global_symbol(sym, ser, D, I(**k), m_out=m)["flags"], m


def test_fill_only_bridge_tw_qtd_semi_ttm():
    f, m = ev("2344.TW", S(quarterlyTotalRevenue=Q(21018, 0, 26625, 38253, 59843, 82331), annualTotalRevenue=[("2024-12-31", 81610), ("2025-12-31", 89406)]))
    assert (m["revenue_yoy"], m["revenue_yoy_prev"]) == A((180427 / 62781 - 1, 59843 / 21018 - 1)) and "NONUS_AUDITED_RESIDUAL_BRIDGE" in f
    tw = {"2026-10": {"revenue_twd": 1.2e6, "revenue_ly_twd": 65e4}, "2026-11": {"revenue_twd": 1237863, "revenue_ly_twd": 679975}}
    f, m = ev("3450.TW", S(quarterlyTotalRevenue=Q(0, 1855743, 2121948, 2e6, 2.5e6, 3755855)), tw_months={"3450.TW": tw})
    assert (m["revenue_yoy"], m["revenue_yoy_prev"]) == A((0.9348, 1.0239), abs=1e-4) and "TW_MONTHLY_QTD_BRIDGE" in f
    assert not any(gu._tw_ym_pit_ok(y, D) for y in ("bad", "1800-01", None))
    h1, h2, h3 = sp.symbols("h1:4", positive=True)  # Theorem 39
    assert sp.simplify(h3 / h1 - 1 - ((h2 + h3) / (h1 + h2) - 1) * (h1 + h2) / h1) == 0
    f, m = ev("RPI.L", S("GBP", annualTotalRevenue=[("2024-12-31", 280.0), ("2025-12-31", 323.2)], trailingOperatingRevenue=[("2026-06-30", 444.6)]))
    assert "SEMI_TTM_BRIDGE" in f and (m["revenue_yoy"], m["revenue_yoy_prev"]) == A((444.6 / 323.2 - 1, 323.2 / 280 - 1))


def test_currency_split_prepay_facts():
    mx = {"quarterlyTotalRevenue": S("USD", q=Q(1, 2))["q"] + S("CLP", q=[("2026-09-30", 9.0)])["q"]}
    g, c, mixed = gu._ccy_guard(mx)
    assert (c, mixed, len(g["quarterlyTotalRevenue"])) == ("CLP", True, 1) and gu._ccy_guard(mx, "2025-12-31")[1:] == ("USD", False)
    r = lambda inp, ser, sh, sy: gu._split_relief("Y", D, inp, ser, "2026-12-14", [], sh, sy)
    assert r(NS(split_events=lambda s: [[20260401, 2, 1]]), {}, Q(0, 100.0, 0, 0, 0, 204.0), 1.04) == (A(0.02), "STOCK_SPLIT_ADJUSTED")
    assert r(NS(split_events=lambda s, a: [[20260401, 1, 10]]), {}, Q(0, 100.0, 0, 0, 0, 15.0), -0.85) == (A(0.50), "REVERSE_SPLIT_ADJUSTED")
    assert r(NS(split_events=lambda s, a: [[20260401, 1, 10]]), {}, Q(0, 10.0, 0, 0, 0, 10.1), 0.01) == (0.01, None)
    eq = lambda x: r(NS(), S(annualIssuanceOfCapitalStock=Q(0, 0, x), annualStockholdersEquity=Q(0, 1e3, 0, 0, 0, 1050)), Q(0, 100, 0, 0, 0, 120), 0.2)
    assert (eq(1e-9), eq(50)) == ((None, "SHARE_COUNT_PRO_RATA_SUSPECT"), (0.2, None))
    assert gu._prepay(S(quarterlyCurrentDeferredRevenue=Q(10, 10, 9, 9, 9, 20), quarterlyNonCurrentDeferredRevenue=Q(5, 5, 5, 5, 5, 10)), "2026-12-14") == (A(1.0), 30)
    w = "WeightedAverageNumberOfDilutedSharesOutstanding"
    rows = [{"end": "2025-09-30", "val": v, "filed": f} for v, f in ((10, "2025-11-01"), (30, "2026-11-01"))]
    assert [x["val"] for x in gu.compact_facts({"facts": {"us-gaap": {w: {"units": {"u": rows}}}}}, D)["facts"]["us-gaap"][w]["units"]["u"]] == [10, 30]
    assert gu._ACCT["계약부채"] == "CurrentDeferredRevenue" and "ORDER_PREPAY_LEADING" in gu.POSITIVE_SIGNAL_FLAGS


def test_fpi_overlay_and_cross_source_check():
    c = gu.connect()
    rows = [("quarterlyTotalRevenue", *x) for x in Q(100, 110, 120, 130, 150, 180)] + [("annualTotalRevenue", "2025-12-31", 450)]
    c.executemany("INSERT INTO fundamentals_pit VALUES ('TSMX', ?, ?, ?, '', ?, 'TWD', 2, 'y')", [(m, e, e, v) for m, e, v in rows])
    o = lambda rev: gu.fpi_overlay("TSMX", {"quarter_end": "2025-12-31", "basis_period": "FPI_ANNUAL", "revenue_ttm": rev}, D, I(global_pit=c))
    g = o(13.5)
    assert (g["quarter_end"], g["flags"][0], g["metrics"]["revenue_yoy"]) == ("2026-09-30", "FPI_QUARTERLY_OVERLAY", A(180 / 110 - 1))
    assert o(67.5) == {"mismatch": True, "flags": ["FPI_CROSS_SOURCE_MISMATCH"]}
