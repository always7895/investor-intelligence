"""v11.0.0 T3: Theorems 36/37, B2, B8, B10, D1 FPI overlay."""
from datetime import date
from types import SimpleNamespace
import bottleneck_top20_v3 as top, dynamic_pool as dp

CFG, Q = dp.load_config(), "2026-09-30"
U = lambda xs, k: {"units": {"shares": [dict(zip(k, x)) for x in xs]}}
sy = lambda a, b, w=(), ev=(): top.split_adjusted_shares({"facts": {"dei": {"EntityCommonStockSharesOutstanding": U([("2025-11-17", a, "2025-11-19"), ("2026-11-16", b, "2026-11-17")], ("end", "val", "filed"))}, "us-gaap": {"WeightedAverageNumberOfDilutedSharesOutstanding": U(w, ("start", "end", "val", "filed"))}}}, Q, ev)
blocked = lambda y: dp.gate_reason({"stale": False, "shares_yoy": y}, False, None, {"price_ok": True, "dv_ok": True}, None, {CFG["gates"]["dilution_pct_policy_key"]: 25}, CFG) == "DILUTION_BLOCK"


def test_theorem36_splits_and_b2():
    ev = dp.Inputs.split_events(SimpleNamespace(_sp={"POWL": {"sp": [[20260402, 3, 1], [20270101, 2, 1], ["x"]]}}), "POWL", date(2026, 12, 11))
    w0, w1 = ("2025-07-01", "2025-09-30", 12.167, "2025-11-19"), ("2026-07-01", Q, 36.68, "2026-11-17")
    assert ev == [[20260402, 3.0, 1.0]]
    for y, _, f in (sy(12.092, 36.458, [w0, (*w0[:2], 36.502, "2026-11-17"), w1]), sy(12.092, 36.458, [w0, w1], ev)):
        assert abs(y - 0.005) < 0.001 and f == ["STOCK_SPLIT_ADJUSTED"] and not blocked(y)
    eq = {"facts": {"dei": {"EntityCommonStockSharesOutstanding": U([("2025-11-19", 10, "2025-11-19"), ("2026-11-16", 102, "2026-11-17")], ("end", "val", "filed"))}, "us-gaap": {"WeightedAverageNumberOfDilutedSharesOutstanding": U([(*w0[:2], 10, "2025-11-19"), (*w0[:2], 100, "2026-11-17"), (*w1[:2], 102, "2026-11-17")], ("start", "end", "val", "filed"))}}}
    assert abs(top.split_adjusted_shares(eq, Q)[0] - 0.02) < 1e-6
    assert blocked(sy(12.092, 36.458)[0]) and blocked(sy(10, 13.29)[0]) and blocked(sy(10, 60)[0]) and top._shares_yoy(60, 10) == 5.0
    y, _, f = sy(10, 3, ev=[[20260402, 1.0, 10.0]])
    assert blocked(y) and f == ["REVERSE_SPLIT_ADJUSTED"] and sy(10, 4) == (None, None, ["SHARE_COUNT_DISCONTINUITY"])


def test_theorem37_sloan_one_sided():
    q = lambda v: {e: {"val": v / 4} for e in ("2025-12-31", "2026-03-31", "2026-06-30", Q)}
    sb = lambda **s: dp._sloan_basis(lambda pk, t: s.get(pk, {}), Q, 9424.0, 3929.0, True)
    assert sb(pq_fvg=q(6498), pq_nid=q(2000), pq_cfd=q(100)) == {"net_income": 926.0, "cfo": 3829.0, "sloan_cont_ops": True}
    assert sb(pq_nic=q(7424))["net_income"] == 7424.0 and sb(pq_nic={Q: {"val": 1800.0}}) == sb(pq_fvg=q(-2e3), pq_nid=q(-500)) == sb() == {"net_income": 9424.0, "cfo": 3929.0}


def test_b10_prepay_sum_b8_order_lead():
    i = lambda a, b: {"units": {"USD": [{"end": "2025-09-30", "val": a, "filed": "2025-10-30"}, {"end": Q, "val": b, "filed": "2026-10-30"}]}}
    pit = {"facts": {"us-gaap": {"ContractWithCustomerLiabilityCurrent": i(100e6, 150e6), "DeferredRevenueNoncurrent": i(50e6, 120e6)}}}
    of = lambda ry: dp._order_flags(None, pit, Q, "2026-11-01", 1e9, ry, None)
    assert dp._prepay(pit, Q, "2026-11-01", 1e9, {}) == {"prepayment_yoy": 0.8} and of(0.75) == ["PREPAYMENT_RPO_CONFIRMED"] and of(0.3)[1] == "ORDER_PREPAY_LEADING"


def test_d1_fpi_overlay_keeps_sec_tier1_veto(tmp_path, monkeypatch):
    import global_universe as gu
    m = {"basis_period": "FPI_ANNUAL", "fresh_days": 550, "quarter_end": "2025-12-31", "revenue_yoy_prev": None}
    ov = {"metrics": {"quarter_end": Q, "revenue_yoy_prev": 0.55, "revenue_ttm": 5.0}, "quality": None}
    monkeypatch.setattr(dp.t11, "fpi_overlay", lambda *a: ov, raising=False)
    fuse = lambda q, kl=(), mm=m: dp._fpi_fuse(None, "NBIS", mm, date(2026, 12, 11), q, [], None, {"kl": kl}, CFG)
    assert fuse("YOY_NOT_CONFIRMED_2Q") == ({"quarter_end": Q, "revenue_yoy_prev": 0.55}, None, ["FPI_QUARTERLY_OVERLAY"])
    dm = {**m, "shares_yoy": 0.4, "rpo_yoy": 0.35}
    ov["metrics"].update(shares_yoy=None, rpo_yoy=None, offerings_12m=None)
    fm = fuse("YOY_NOT_CONFIRMED_2Q", mm=dm)[0]
    assert (fm["shares_yoy"], fm["rpo_yoy"], fuse("DILUTION_BLOCK", mm=dm)[1]) == (0.4, 0.35, "DILUTION_BLOCK") and blocked(fm["shares_yoy"])
    assert fuse("LATE_FILING_NOTICE", [["LATE_FILING_NOTICE", "2026-12-01", "NT 20-F"]])[1] == "LATE_FILING_NOTICE"
    ov["mismatch"] = True
    assert fuse(None) == (m, None, ["FPI_CROSS_SOURCE_MISMATCH"])
    rt, pit, fc, d, cid = tmp_path / "rt", tmp_path / "Cache/sec_pit", tmp_path / "fc", date(2026, 12, 11), "0000999999"
    wt = lambda rel, s: ((p := rt / "data/cache" / rel).parent.mkdir(parents=True, exist_ok=True), p.write_text(s))
    wt("sec_universe/latest.json", '{"records":{"0000999999":{"c":999999,"t":"FXF","n":"FX FPI","s":"3674"}}}')
    wt("prices/latest.json", '{"fx":{"rates":{"TWD":{"usd_per_unit":0.03}}}}')
    wt("universe_prices/bars/FXF.json", str([[20261001 + i, 50.0, 50.0, 5e5] for i in range(28)] + [[20261201 + i, 50.0, 50.0, 5e5] for i in range(11)]))
    pit.mkdir(parents=True); fc.mkdir()
    gu.write(pit, {"v": 2, "cik": 999999, "facts": {"ifrs-full": {"Revenue": {"units": {"TWD": [{"start": f"{y}-01-01", "end": f"{y}-12-31", "val": v, "filed": f"{y + 1}-04-15", "form": "20-F"} for y, v in ((2024, 1e10), (2025, 1.6e10))]}}}}})
    monkeypatch.setattr(dp.t11, "fpi_overlay", lambda *a: None)
    with dp.Inputs(rt, cfg=CFG, fast_cache_dir=fc) as i1:
        assert dp.evaluate_us(i1, [cid], [d])[d]["FXF"]["exit_reason"] == "YOY_NOT_CONFIRMED_2Q"
    monkeypatch.setattr(dp.t11, "fpi_overlay", lambda *a: {"quarter_end": Q, "metrics": {"quarter_end": Q, "revenue_yoy": 0.6, "revenue_yoy_prev": 0.5, "revenue_acceleration": 0.1, "gross_margin": 0.55, "gross_margin_change": 0.03, "revenue_ttm_usd": 6e8, "fcf_ttm": 3e7, "sbc_ttm": 1e7, "owner_fcf_ttm": 2e7, "buyback_ttm": 3e8, "shares_yoy": -0.04}, "quality": None, "flags": ["FPI_QUARTERLY_OVERLAY"]})
    with dp.Inputs(rt, cfg=CFG, fast_cache_dir=fc) as w, dp.Inputs(rt, cfg=CFG) as c:
        rw, rc = dp.evaluate_us(w, [cid], [d])[d]["FXF"], dp.evaluate_us(c, [cid], [d])[d]["FXF"]
    assert rw["eligible"] and rw["score"] == rc["score"] and "CASHFLOW_FLOAT_ANOMALY" not in rw["flags"]
