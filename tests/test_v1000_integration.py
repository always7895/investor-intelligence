"""v10.0.0 T5: US FCF float guard, QUARTER_FEED_GAP waiting_global, model_version 10.0.0 cutover."""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_options_and_collectors import PQ_CFG, PQ_DAY, pq_doc, q8, r, t11  # noqa: E402
from test_v800_pool import _c, _cfg, _ledger, _pool, _seed, _stub_eval, dp  # noqa: E402


def _fcf_flags(cfo):
    d = pq_doc({"NetCashProvidedByUsedInOperatingActivities": q8(r(cfo)), "PaymentsToAcquirePropertyPlantAndEquipment": q8(r(0.05))})
    return dp.check(d, t11.facts_metrics(d, 7, PQ_DAY), None, PQ_DAY, PQ_CFG)[1]


def test_us_fcf_confirmed_needs_fcf_not_above_revenue():
    assert "FCF_POSITIVE_CONFIRMED" in _fcf_flags(0.3)
    assert "FCF_POSITIVE_CONFIRMED" not in _fcf_flags(1.5)  # PAYS-shape client float
    fl = []
    assert dp.cyclical_peak_phase({"flags": ["CASHFLOW_FLOAT_ANOMALY", "X"]}, {}, fl, None) is None and fl == ["CASHFLOW_FLOAT_ANOMALY"]


def test_quarter_feed_gap_waits_above_floor_only():
    cfg, day, cand = _cfg(top_n=2, buffer=1), "2026-12-01", _pool(A=90, B=80, C=70)
    assert "QUARTER_FEED_GAP" in dp._WG_EXITS
    for sym, rev in (("BIG.T", 3e8), ("SMALL.T", 5e7)):
        cand[sym] = _c(sym, 40, market="JP", eligible=False, exit_reason="QUARTER_FEED_GAP", revenue_ttm_usd=rev)
    entry = dp.advance(None, day, cand, 0, cfg)
    entry.update(names={}, last_scores={}, last_ranks={})
    wg = dp.pool_doc(entry, cand, {"days": {day: entry}}, cfg, day)["waiting_global"]
    assert "BIG.T" in wg and "SMALL.T" not in wg


def test_model_version_10_cutover_spends_no_quota(tmp_path, monkeypatch):
    assert dp.load_config()["rotation"]["model_version"] == "12.0.0"
    assert dp.RADAR_EXITS == (None, "REVENUE_TTM_BELOW_MIN", "ILLIQUID")
    cfg, d1, d2 = _cfg(), "2026-12-10", "2026-12-11"
    _stub_eval(monkeypatch, {d2: _pool(A=90, N=85, B=80, C=70)})
    _seed(tmp_path, d1, _pool(A=90, B=80, C=70, D=60), cfg, mv="10.0.0")
    dp.run_days(SimpleNamespace(cfg=cfg), [d2], tmp_path)
    e = _ledger(tmp_path)["days"][d2]
    assert e["rebaseline"] == {"from": "10.0.0", "to": "12.0.0"} and e["changes"] == 0 and e["exited"] == {"D": "POOL_CUTOVER"}


def test_v1100_e2e_fpi_overlay_and_zh_signal_labels():
    from datetime import date
    import global_universe as gu, v342_sec_seal as seal
    conn = gu.connect()
    qrows = [("2025-06-30", 105e6), ("2025-09-30", 146e6), ("2025-12-31", 210e6), ("2026-03-31", 350e6), ("2026-06-30", 620e6), ("2026-09-30", 980e6)]
    conn.executemany("INSERT INTO fundamentals_pit VALUES ('NBISX', 'quarterlyTotalRevenue', ?, ?, '', ?, 'USD', 2, 'yh')", [(e, e, v) for e, v in qrows])
    conn.executemany("INSERT INTO fundamentals_pit VALUES ('NBISX', 'quarterlyGrossProfit', ?, ?, '', ?, 'USD', 2, 'yh')", [(e, e, v * 0.58) for e, v in qrows])
    conn.execute("INSERT INTO fundamentals_pit VALUES ('NBISX', 'annualTotalRevenue', '2025-12-31', '2026-03-15', '', 530e6, 'USD', 2, 'yh')")
    inp = SimpleNamespace(cfg=dp.load_config(), limits={"dilution_broken_pct": 20.0, "atm_block_pct_of_market_cap": 50.0}, fx_rates={"USD": 1.0}, global_pit=conn, bars=lambda s: [[20261201 + i, 40.0, 40.0, 5e5] for i in range(10)])
    sec_m = {"basis_period": "FPI_ANNUAL", "fresh_days": 550, "quarter_end": "2025-12-31", "revenue_ttm": 529.8e6, "revenue_yoy": 3.5, "revenue_yoy_prev": None, "stale": False}
    m, q, fl = dp._fpi_fuse(inp, "NBISX", sec_m, date(2026, 12, 11), "YOY_NOT_CONFIRMED_2Q", [], None, {}, inp.cfg, is_fpi=True, u_fx=1.0)
    assert m["quarter_end"] == "2026-09-30" and q is None and "FPI_QUARTERLY_OVERLAY" in fl and m["revenue_yoy"] > 5.0
    for k in ("STOCK_SPLIT_ADJUSTED", "REVERSE_SPLIT_ADJUSTED", "SHARE_COUNT_PRO_RATA_SUSPECT", "SHARE_COUNT_DISCONTINUITY", "FPI_QUARTERLY_OVERLAY", "FPI_CROSS_SOURCE_MISMATCH", "CURRENCY_MIXED_SERIES", "SLOAN_CONTINUING_OPS_BASIS", "SLOAN_ROA_SPARED", "SEMI_TTM_BRIDGE", "TW_MONTHLY_QTD_BRIDGE", "ORDER_PREPAY_LEADING", "ADR_RATIO_UNVERIFIED"):
        zh = seal._SR_SIG_ZH[k]
        assert 2 <= len(zh) <= 40 and all(ord(ch) <= 0xFFFF for ch in zh)
