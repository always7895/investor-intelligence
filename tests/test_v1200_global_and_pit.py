from datetime import date, datetime, timezone

import pytest

import global_universe as gu


def test_lift_compaction_and_repair_cooldown():
    assert gu.sticky_rank(["a", "b", "c"], {"a": 10, "b": 12, "c": 14}, top_n=3)["order"] == ["c", "a", "b"]
    r = lambda v, f: {"end": "2026-06-30", "val": v, "filed": f}
    rows = [r(850, "2026-08-01"), r(102, "2026-08-01"), r(870, "2026-09-01"), r(870, "2026-10-01")]
    got = gu.compact_facts({"facts": {"us-gaap": {"Revenues": {"units": {"USD": rows}}}}}, date(2026, 12, 14))
    assert [x["val"] for x in got["facts"]["us-gaap"]["Revenues"]["units"]["USD"]] == [102, 850, 870]
    ser = lambda *d: [{"asOfDate": x, "reportedValue": {"raw": 1.0}} for x in d]
    s = {"annualTotalRevenue": ser("2024-12-31", "2025-12-31"), "quarterlyTotalRevenue": ser("2026-06-30")}
    now = datetime(2026, 12, 14, tzinfo=timezone.utc)
    assert not gu.nonsec_needs_repair(s, "2026-11-20T00:00:00Z", now) and gu.nonsec_needs_repair(s, "2026-10-01T00:00:00Z", now)


def test_currency_week_and_sector():
    assert gu._norm_ccy("CNH") == ("CNY", 1.0) and gu._localize_sector("JP", "Machinery") == "日本・精密機械設備"
    assert gu._wk_norm(0.1, [0, 91, 182, 273, 364, 455, 553], 6) == pytest.approx(1.1 * 91 / 98 - 1)
    assert gu._wk_norm(0.1, [0, 91, 182, 273, 364, 455, 546], 6) == 0.1
    bars = [[20261201 + i, 1500.0] for i in range(5)]
    assert gu._lse_scale_check("IL", "ILS", 0.27, bars, 20261231, "2026-09-30", 1e8, 5e7, None, [], None, {}) == (pytest.approx(0.0027), "ILA", False)
    s = {"quarterlyCurrentDeferredRevenue": [{"asOfDate": "2025-06-30", "reportedValue": {"raw": 5.0}}, {"asOfDate": "2026-06-30", "reportedValue": {"raw": 10.0}}]}
    assert gu._prepay(s, "2026-12-14")[0] == pytest.approx(1.0) and gu._prepay(s, "2026-12-14", "2026-06-30", 1e4) == (None, None)


def test_theorems_42_44_and_fpi_batch_order(tmp_path):
    from types import SimpleNamespace
    conn = gu.connect(":memory:")
    for y, fx in ((2025, 0.10), (2026, 0.05)):
        gu.upsert_fx_daily(conn, [{"ccy": "TRY", "rate_date": f"{y}-06-30", "usd_per_unit": fx, "source_id": "t"}])
    qs = [("2025-03-31", 100.0), ("2025-06-30", 100.0), ("2025-09-30", 100.0), ("2025-12-31", 100.0), ("2026-03-31", 180.0), ("2026-06-30", 180.0), ("2026-09-30", 180.0), ("2026-12-31", 180.0)]
    ser = {"quarterlyTotalRevenue": [{"asOfDate": d, "currencyCode": "TRY", "reportedValue": {"raw": v}} for d, v in qs], "quarterlyGrossProfit": [{"asOfDate": d, "currencyCode": "TRY", "reportedValue": {"raw": v}} for d, v in qs], "quarterlyOrdinarySharesNumber": [{"asOfDate": "2025-12-31", "reportedValue": {"raw": 1e7}}, {"asOfDate": "2026-12-31", "reportedValue": {"raw": 1e7}}]}
    cfg = gu._read_json(gu.ROOT / "config/dynamic-pool-v1.json")
    inp = SimpleNamespace(cfg=cfg, global_identity={"AAA.TO": {"name": "Tech Software", "market": "CA", "currency": "TRY"}}, fx_rates={"USD": 1.0, "TRY": 0.05, "CAD": 0.72}, global_pit=conn, limits={"dilution_broken_pct": 20.0, "atm_block_pct_of_market_cap": 50.0}, bars=lambda _s: [[20261201 + i, 200.0, 200.0, 1e6] for i in range(25)])
    m_out = {}
    row = gu.evaluate_global_symbol("AAA.TO", ser, date(2026, 12, 31), inp, m_out=m_out)
    assert "FX_DEVALUATION_DEFLATED" in row["flags"] and row["yoy"] < 0.80
    assert row["gross_margin"] is None and "GROSS_MARGIN_COGS_MISSING" in row["flags"] and "VALUATION_GP_PROXY_UPPER" in row["flags"] and m_out["gp_run_usd"] > 0
    assert row["industry"] == "加拿大・企業軟體與雲端"
    batch, _, _ = gu.select_nonsec_batch(tmp_path, batch_size=5, store={"symbols": {}}, fpi_symbols=["ZZZZF", "TSM", "YYYYY", "ASML"], fpi_batch_size=2)
    assert batch[:2] == ["ASML", "TSM"]
    conn.close()
