"""v11.0.0 T3: Theorems 36/37, B2, B8, B10, D1 FPI overlay."""
from datetime import date
from types import SimpleNamespace
import bottleneck_top20_v3 as top, dynamic_pool as dp

CFG, Q = dp.load_config(), "2026-09-30"
U = lambda xs, k: {"units": {"shares": [dict(zip(k, x)) for x in xs]}}
sy = lambda a, b, w=(), ev=(): top.split_adjusted_shares({"facts": {"dei": {"EntityCommonStockSharesOutstanding": U([("2025-11-17", a, "2025-11-19"), ("2026-11-16", b, "2026-11-17")], ("end", "val", "filed"))}, "us-gaap": {"WeightedAverageNumberOfDilutedSharesOutstanding": U(w, ("start", "end", "val", "filed"))}}}, Q, ev)
blocked = lambda y: dp.gate_reason({"stale": False, "shares_yoy": y}, False, None, {"price_ok": True, "dv_ok": True}, None, {CFG["gates"]["dilution_pct_policy_key"]: 25}, CFG) == "DILUTION_BLOCK"


def test_theorem36_splits_and_b2():
    ev = dp.Inputs.split_events(SimpleNamespace(_sp={"POWL": {"sp": [[20260402, 3, 1], [20270101, 2, 1], ["x"]]}}), "POWL", "2026-12-11")
    w0, w1 = ("2025-07-01", "2025-09-30", 12.167, "2025-11-19"), ("2026-07-01", Q, 36.68, "2026-11-17")
    assert ev == [[20260402, 3.0, 1.0]]
    for y, _, f in (sy(12.092, 36.458, [w0, (*w0[:2], 36.502, "2026-11-17"), w1]), sy(12.092, 36.458, [w0, w1], ev)):
        assert abs(y - 0.005) < 0.001 and f == ["STOCK_SPLIT_ADJUSTED"] and not blocked(y)
    assert blocked(sy(12.092, 36.458)[0]) and blocked(sy(10, 13.29)[0]) and blocked(sy(10, 60)[0]) and top._shares_yoy(60, 10) == 5.0
    y, _, f = sy(10, 3, ev=[[20260402, 1.0, 10.0]])
    assert blocked(y) and f == ["REVERSE_SPLIT_ADJUSTED"] and sy(10, 4) == (None, None, ["SHARE_COUNT_DISCONTINUITY"])


def test_theorem37_sloan_one_sided():
    q = lambda v: {e: {"val": v / 4} for e in ("2025-12-31", "2026-03-31", "2026-06-30", Q)}
    sb = lambda **s: dp._sloan_basis(lambda pk, t: s.get(pk, {}), Q, 9424.0, 3929.0, True)
    assert sb(pq_fvg=q(6498), pq_nid=q(2000), pq_cfd=q(100)) == {"net_income": 926.0, "cfo": 3829.0, "sloan_cont_ops": True}
    assert sb(pq_nic=q(7424))["net_income"] == 7424.0 and sb(pq_fvg=q(-2e3), pq_nid=q(-500)) == sb() == {"net_income": 9424.0, "cfo": 3929.0}


def test_b10_prepay_sum_b8_order_lead():
    i = lambda a, b: {"units": {"USD": [{"end": "2025-09-30", "val": a, "filed": "2025-10-30"}, {"end": Q, "val": b, "filed": "2026-10-30"}]}}
    pit = {"facts": {"us-gaap": {"ContractWithCustomerLiabilityCurrent": i(100e6, 150e6), "DeferredRevenueNoncurrent": i(50e6, 120e6)}}}
    of = lambda ry: dp._order_flags(None, pit, Q, "2026-11-01", 1e9, ry, None)
    assert dp._prepay(pit, Q, "2026-11-01", 1e9, {}) == {"prepayment_yoy": 0.8} and of(0.75) == ["PREPAYMENT_RPO_CONFIRMED"] and of(0.3)[1] == "ORDER_PREPAY_LEADING"


def test_d1_fpi_overlay_keeps_sec_tier1_veto(monkeypatch):
    m = {"basis_period": "FPI_ANNUAL", "fresh_days": 550, "quarter_end": "2025-12-31", "revenue_yoy_prev": None}
    ov = {"metrics": {"quarter_end": Q, "revenue_yoy_prev": 0.55, "revenue_ttm": 5.0}, "quality": None}
    monkeypatch.setattr(dp.t11, "fpi_overlay", lambda *a: ov, raising=False)
    fuse = lambda q, kl=(): dp._fpi_fuse(None, "NBIS", m, date(2026, 12, 11), q, [], None, {"kl": kl}, CFG)
    assert fuse("YOY_NOT_CONFIRMED_2Q") == ({"quarter_end": Q, "revenue_yoy_prev": 0.55}, None, ["FPI_QUARTERLY_OVERLAY"])
    assert fuse("LATE_FILING_NOTICE", [["LATE_FILING_NOTICE", "2026-12-01", "NT 20-F"]])[1] == "LATE_FILING_NOTICE"
    ov["mismatch"] = True
    assert fuse(None) == (m, None, ["FPI_CROSS_SOURCE_MISMATCH"])
