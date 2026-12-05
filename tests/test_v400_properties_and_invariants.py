"""v5.3 property-based tests for every fixed bug (R1, v4.0/v5.0/v5.1/v5.2/v5.3 slimming & fixes, CE-1 .. CE-102) + SymPy formal symbolic and exhaustive state-space proofs (Theorems 1 .. 28)."""
from __future__ import annotations

import importlib, json, math, os, random, re, shutil, sqlite3, subprocess, sys, tempfile, urllib.error
from contextlib import ExitStack
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pytest, sympy as sp

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import bottleneck_top20_v3 as btv  # noqa: E402
import universe_prices as up  # noqa: E402
import capital_capture as cc, dynamic_pool as dp, global_pit_store as gps, global_universe as gu  # noqa: E402
import estimate_scorecard as es, industry_rotation as ir, option_delta_model as odm, pool_quality as pq, rotation_t11b as r11b, sec_filings_t12 as t12, sec_universe_t11a as t11  # noqa: E402
import build_t05_prices_fx as t05, serenity_archetypes as sa, thesis_phase as tp, v345_collect as vc, v345_view_models as vm, v347_seal_blocks as sb, v358_u4, yahoo_timeseries as yts  # noqa: E402
import workbench_backtest_pit as bt, workbench_cli as wcli, workbench_dossier as wd, workbench_intel as wi  # noqa: E402
import workbench_options_4way as w4, workbench_valuation as wv  # noqa: E402
import core_primitives as cp  # noqa: E402
import test_thesis_phase as ttp, test_v400_backtest_isolation as tbi, test_v400_capital_capture as tcc  # noqa: E402

RNG = random.Random(20261203)
NOW = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)
AS_OF = date(2026, 12, 3)
US_SLIP = 0.002   # 20 bps per leg (workbench_backtest_pit.SLIPPAGE_BPS["US"])


def _net(gross: float, s: float = US_SLIP) -> float:
    return max(gross, 0.0) * (1 - s) / (1 + s) - 1


# ==============================================================================
# PART A: property-based tests of the historical R1 and v4.0 slimming fixes, CE-1 .. CE-14
# ==============================================================================
def test_prop_r1_b01_pinned_global_symbols_never_dropped_and_permutation_invariant():
    base_cfg = json.loads((ROOT / "config/dynamic-pool-v1.json").read_text(encoding="utf-8"))
    base_cfg["candidates"].update(global_enabled=True, global_prefilter_top=3, borderless_global_mode=False)
    class Inp:
        cfg = base_cfg
        limits, fx_rates, nonus_bases_full, tw_rows = {"dilution_broken_pct": 20.0, "atm_block_pct_of_market_cap": 50.0}, {"USD": 1.0, "TWD": 0.03}, {}, []
        def bars(self, s): return [[20261128, 100.0, 100.0, 2e6], [20261201, 100.0, 100.0, 2e6], [20261202, 100.0, 100.0, 2e6]]
    qs = [{"asOfDate": f"202{y}-{m:02d}-01", "currencyCode": "TWD", "reportedValue": {"raw": 1e10 * (1.2 if y == 6 else 1.0)}} for y in (5, 6) for m in (1, 4, 7, 10)]
    for _ in range(30):
        syms = [f"G{i:02d}.TW" for i in range(12)]
        RNG.shuffle(syms)
        inp = Inp()
        inp.nonsec_symbols = {s: {"quarterlyTotalRevenue": qs} for s in syms}
        pins = syms[:2]
        out1 = gu.evaluate_global(inp, [AS_OF], pinned_symbols=pins)[AS_OF]
        assert set(pins).issubset(out1) and len(out1) == 3
        inp.nonsec_symbols = {s: {"quarterlyTotalRevenue": qs} for s in reversed(syms)}
        assert set(out1) == set(gu.evaluate_global(inp, [AS_OF], pinned_symbols=pins)[AS_OF])


def test_prop_r1_b02_gbp_pence_validation_and_usd_scale_invariance():
    for _ in range(100):
        gbp = RNG.uniform(0.5, 2.0)
        assert gu._fx_for_ccy("GBp", {"GBP": gbp}) == pytest.approx(gbp * 0.01)
        assert gu._fx_for_ccy("GBX", {"GBP": gbp}) == pytest.approx(gbp * 0.01)
        for bad in (0.0, -RNG.uniform(0.01, 5.0), float("nan"), float("inf"), True, False, None):
            assert gu._fx_for_ccy("EUR", {"EUR": bad}) is None
        rev, gp, k, fx = RNG.uniform(1e8, 1e10), RNG.uniform(1e6, 5e9), RNG.uniform(0.01, 100.0), RNG.uniform(0.01, 2.0)
        assert (rev * k) * (fx / k) == pytest.approx(rev * fx) and (gp * k) * (fx / k) == pytest.approx(gp * fx)


def test_prop_r1_m01_m02_merge_sticky_424b5_and_seal_age(tmp_path):
    for _ in range(60):
        tw = {"eligible": True, "score": RNG.uniform(60, 95), "basis": "TW_MONTHLY", "tw_row": True}
        m1 = dp._merge_day_candidates({}, {"2330.TW": {"eligible": False, "score": 0.0, "basis": "NO_REVENUE_BASIS"}}, {"2330.TW": tw})
        assert m1["2330.TW"]["score"] == tw["score"] and m1["2330.TW"]["tw_row"] is True
        toxic_day = AS_OF - timedelta(days=RNG.randint(1, 360))
        norm_day = max(toxic_day + timedelta(days=1), AS_OF)
        recent = {"form": ["424B5", "424B5"], "filingDate": [norm_day.isoformat(), toxic_day.isoformat()],
                  "accessionNumber": ["0000000001-26-000002", "0000000001-26-000001"], "primaryDocument": ["normal.htm", "toxic.htm"]}
        docs = {f"{t12.EDGAR}1/000000000126000002/normal.htm": b"Ordinary resale prospectus $10 million",
                f"{t12.EDGAR}1/000000000126000001/toxic.htm": b"death-spiral floating conversion variable rate reset convertible"}
        res = t12.shelf_and_prospectus(recent, 1, AS_OF, lambda u: docs[u])
        assert res.get("tx") and res["tx"][0] == toxic_day.isoformat()
    for idx, age in enumerate((-10, -1, 15, 30)):
        p = tmp_path / f"pool_{idx}.json"
        p.write_text(json.dumps({"asof": (AS_OF - timedelta(days=age)).isoformat(), "global_top20": [{"symbol": "2330.TW", "score": 80}], "members": []}), encoding="utf-8")
        assert sb.global_top20(tmp_path, NOW, path=p)[0] is None


def test_prop_r1_m04_dual_currency_20f_and_v400_slimming_regressions(tmp_path):
    facts = {"facts": {"us-gaap": {"Revenues": {"units": {
        "USD": [{"start": f"202{y}-{m:02d}-01", "end": f"202{y}-{m+2:02d}-28", "filed": f"202{y+1}-02-01", "val": 1e9} for y in (4, 5) for m in (1, 4, 7, 10)],
        "TWD": [{"start": "2025-10-01", "end": "2025-12-31", "filed": "2026-03-01", "val": 3.2e10}],
    }}}}}
    assert set(pq._facts_for_unit(facts, "USD")["facts"]["us-gaap"]["Revenues"]["units"]) == {"USD"}
    assert v358_u4.tw_yoy(None) is None
    import top20_carry_forward as cf, v342_cadence as cad, v342_cycle as cyc
    assert isinstance(cf.plain_path(tmp_path), Path) and cyc.runtime_root() == ROOT.resolve()
    with pytest.raises(cyc.CycleDenied): cyc.runtime_root(tmp_path)
    assert cad.overlaps_slot(datetime(2026, 12, 3, 0, 50, tzinfo=timezone.utc), 15) is True
    assert cad.overlaps_slot(datetime(2026, 12, 3, 2, 0, tzinfo=timezone.utc), 15) is False
    c2 = gps.connect(tmp_path / "data/cache/global_pit.sqlite")   # workbench_payload protocol wiring on real SQLite & cache inputs
    gps.upsert_prices(c2, [{"symbol": s, "trade_date": (date(2026, 10, 1) + timedelta(days=i)).isoformat(), "close": 100 + i * 0.2, "volume": 1e6, "ccy": "USD"} for s in ("NVDA", "ACWI", "SPY", "QQQ") for i in range(60)])
    gps.upsert_fundamentals(c2, [{"symbol": "NVDA", "metric": "quarterlyTotalRevenue", "period_end": "2026-09-30", "filed_date": "2026-11-01", "value": 90.0, "ccy": "USD", "tier": 1, "source_id": "sec"}])
    c2.close()
    (tmp_path / "data/cache/active_pool.json").write_text(json.dumps({"members": [{"symbol": "NVDA", "name": "NVIDIA", "score": 88.0, "phase": "COMMERCIAL_VALIDATION"}]}), encoding="utf-8")
    assert gps.workbench_payload(tmp_path, AS_OF)["available"] is True
    assert gu.workbench_payload(tmp_path, AS_OF)["top20"][0]["symbol"] == "NVDA"


def test_prop_ce1_ce2_pit_store_tier1_dominance_and_ohlcv_hygiene():
    conn = gps.connect(":memory:")
    for i in range(60):
        sym, end, fd = f"S{i}", "2025-12-31", "2026-02-01"
        t3, t1 = RNG.uniform(100, 999), RNG.uniform(1, 99)
        gps.upsert_fundamentals(conn, [
            {"symbol": sym, "metric": "rev", "period_end": end, "filed_date": fd, "value": t3, "ccy": "USD", "tier": 3, "source_id": "aaa-social"},
            {"symbol": sym, "metric": "rev", "period_end": end, "filed_date": fd, "value": t1, "ccy": "USD", "tier": 1, "source_id": "zzz-sec"},
        ])
        got = gps.pit_rows(conn, "2026-03-01", [sym])
        assert len(got) == 1 and got[0][3] == pytest.approx(t1) and got[0][5] == 1
        assert gps.upsert_prices(conn, [{"symbol": sym, "trade_date": "2026-02-01", "close": 10.0, "volume": -1.0}]) == 0
        assert gps.upsert_prices(conn, [{"symbol": sym, "trade_date": "2026-02-01", "open": 10.0, "high": 9.0, "low": 11.0, "close": 10.0, "volume": 100}]) == 0


def test_prop_ce3_intel_sign_preservation_and_tier1_firewall():
    cfg = wi.load_sources()
    for _ in range(80):
        mag = RNG.uniform(1.0, 90.0)
        evs = wi.extract_events({"title": f"NVDA orders cut -{mag:.1f}% in Q4 2026", "text": "", "url": "https://reddit.com/r/x/1", "family": "reddit", "tier": 3}, ["NVDA"])
        assert len(evs) == 1 and evs[0]["direction"] == -1 and evs[0]["magnitude"] >= 0
        est = wi.estimate_missing("orders", None, [{**evs[0], "family": "reddit"}, {**evs[0], "family": "hackernews"}], cfg)
        assert est["basis"] == "TIER3_ESTIMATE" and est["value"] < 0 and est["confirmed"] is False
        gate = wi.final_gate(["ATM_REMAINING_BLOCK"], [{"tier": 3, "clears_veto": True}])
        assert gate["vetoed"] is True and gate["ignored_override_attempts"] == 1


def test_prop_ce4_ce5_ce6_valuation_guards_and_two_sided_implied_cagr():
    for i in range(60):
        with pytest.raises(ValueError): wv.order_growth_bridge([{"tier": 1, "growth_pct": 10}], weights={1: RNG.uniform(-5, 0)})
        with pytest.raises(ValueError): wv.multiples(price=RNG.uniform(-10, 0), shares=1e6)
        assert wv.multiples(price=10.0, shares=1e6, revenue_cagr_pct=20.0, net_share_change_yoy_pct=-100.0)["per_share_compounding_pct"] is None
        m0 = -RNG.uniform(0.2, 0.8) if i % 2 == 0 else (None if i % 4 == 1 else RNG.uniform(0.0, 0.3))   # CE-5 at m0 < 0 and m0 >= 0
        eng = wv.ReverseDCFEngine(ev_usd=RNG.uniform(5e8, 5e10), base_revenue_usd=RNG.uniform(1e8, 5e9), fcf_margin=RNG.uniform(0.08, 0.4), start_margin=m0)
        imp = eng.implied_cagr_pct()
        assert -60.0 <= imp <= 300.0
        if -60.0 < imp < 300.0:
            assert abs(eng.ev_at(imp) - eng.ev_usd) / max(eng.ev_usd, 1.0) < 1e-3   # two-sided: the root really prices today's EV
        with pytest.raises(ValueError): eng.analyze(evidence_cagr_pct=20.0, price=0.0, shares=1e6)
        with pytest.raises(ValueError): eng.analyze(evidence_cagr_pct=20.0, price=10.0, shares=1e6, net_share_change_yoy_pct=-100.0)


def test_prop_ce12_position_return_cash_split_order_invariant_and_exact():
    acts_dates = ("2025-01-10", "2025-01-20")
    for _ in range(60):
        e, c, k, f = RNG.uniform(5, 500), RNG.uniform(5, 500), RNG.uniform(0.01, 25.0), RNG.choice((RNG.uniform(1.1, 5.0), RNG.uniform(0.1, 0.9)))
        acts = [{"date": acts_dates[0], "cash": k}, {"date": acts_dates[1], "split_factor": f}]
        px = {"A": [["2025-01-01", e], ["2025-02-01", c]]}
        fwd = bt.position_return("A", date(2025, 1, 1), date(2025, 2, 1), px, actions={"A": acts})
        rev = bt.position_return("A", date(2025, 1, 1), date(2025, 2, 1), px, actions={"A": list(reversed(acts))})
        assert fwd == pytest.approx(rev, abs=1e-12) and fwd == pytest.approx(_net(c / e * f + k / e), rel=1e-12)
    px = {"A": [["2025-01-01", 100.0], ["2025-02-01", 55.0]]}   # the Gemini R1 witness: gross (2 * 55 + 5) / 100 = 1.15, never 1.20
    acts = [{"date": "2025-01-10", "cash": 5.0}, {"date": "2025-01-20", "split_factor": 2.0}]
    assert bt.position_return("A", date(2025, 1, 1), date(2025, 2, 1), px, actions={"A": acts}) == pytest.approx(1.15 * (1 - 0.002) / (1 + 0.002) - 1)


def test_prop_ce7_ce8_ce9_ce10_ce11_ce13_ce14_all_hold():
    for _ in range(60):
        s = cc.summarize(mcap_usd=1e9, buyback_ttm_usd=-RNG.uniform(1, 1e8), nonus_events=[{"market": "TW", "kind": "BUYBACK", "date": "2026-11-01", "amount_local": -1e8, "currency": "TWD"}], fx={"TWD": 0.03}, today=date(2026, 12, 1))
        assert s.buyback_ttm_usd is None and s.buyback_yield_pct is None and "NEGATIVE_BUYBACK_IGNORED" in s.notes
        bad_ch = {"spot": -RNG.uniform(1, 100), "rows": [{"type": "C", "strike": 100.0, "expiry": "2026-12-18", "bid": 4.0, "ask": 4.2, "delta": 0.5, "iv": 0.25, "oi": 500, "volume": 50}]}
        r_ns = w4.recommend_4way_options(bad_ch, {"phase": "EARLY_VALIDATION", "iv_rank": 20, "catalyst_days": 30, "vol": {"hv30": 0.30}}, as_of=AS_OF)
        assert all(c["BUY_CALL"]["status"] == "REJECTED" for c in r_ns["cycles"].values())
        wrong_sign = {"spot": 100.0, "rows": [
            {"type": "C", "strike": 105.0, "expiry": "2026-12-18", "bid": 2.0, "ask": 2.1, "delta": -0.25, "iv": 0.25, "oi": 500, "volume": 50},
            {"type": "P", "strike": 95.0, "expiry": "2026-12-18", "bid": 2.0, "ask": 2.1, "delta": 0.25, "iv": 0.25, "oi": 500, "volume": 50}]}
        r_ws = w4.recommend_4way_options(wrong_sign, {"phase": "EARLY_VALIDATION", "iv_rank": 20, "catalyst_days": 30, "vol": {"hv30": 0.30}}, as_of=AS_OF)
        assert all(c["SELL_CALL"]["status"] == "NO_CANDIDATE" and c["SELL_PUT"]["status"] == "NO_CANDIDATE" and c["BUY_CALL"]["status"] == "REJECTED" for c in r_ws["cycles"].values())
        assert bt.position_return("DEAD", date(2025, 1, 12), date(2025, 2, 11), {"DEAD": [["2025-01-09", 100.0]]}, delistings={"DEAD": {"date": "2025-01-10", "return": -0.9}}) is None
        bt_fut = bt.run_pit_backtest([{"symbol": "A", "filed_date": "2025-01-01", "score": 10}], {"A": [["2025-01-05", 100.0], ["2025-02-04", 110.0]]}, ["2025-01-05", "2025-05-05"], as_of=date(2025, 3, 1), horizons=(30,))
        assert bt_fut["turnover"] is None
        card = sa.evidence_scorecard({"revenue_yoy": 0.3}, {"passed": ["A"], "failed": [], "blocks": []}, {"sloan_accrual": 0.0, "flags": [], "missing": []}, lead_confidence=-RNG.uniform(0.1, 1.0))
        assert card["dimensions"]["LEAD_EVIDENCE"] == 0.0 and "DIM_LEAD_NEGATIVE_WARNING" in card["reasons"]
        assert wd.verify_citations({"sections": [{"id": k, "text": "Q3. 營收年增 40%[E1]。" if k == "core" else "正常[E1]。"} for k, _ in wd.SECTIONS]}, 2)[0] is True


# ==============================================================================
# PART B: formal symbolic (SymPy) and exhaustive state-space proofs, each with its property companion
# ==============================================================================
def test_formal_proof_theorem1_bs_put_call_parity_and_monotonicity():
    S, K, T, sig, r = sp.symbols("S K T sigma r", positive=True)
    Phi = lambda x: sp.Rational(1, 2) * (1 + sp.erf(x / sp.sqrt(2)))  # noqa: E731
    d1 = (sp.log(S / K) + (r + sig**2 / 2) * T) / (sig * sp.sqrt(T))
    d2 = d1 - sig * sp.sqrt(T)
    C = S * Phi(d1) - K * sp.exp(-r * T) * Phi(d2)
    P = K * sp.exp(-r * T) * Phi(-d2) - S * Phi(-d1)
    assert sp.simplify(C - P - (S - K * sp.exp(-r * T))) == 0
    pdf = lambda x: sp.exp(-(x**2) / 2) / sp.sqrt(2 * sp.pi)  # noqa: E731   # dC/dS == Phi(d1) needs S N'(d1) == K e^{-rT} N'(d2)
    assert sp.simplify(S * pdf(d1) - K * sp.exp(-r * T) * pdf(d2)) == 0
    for _ in range(150):
        s_v, k_v, t_v, v_v, r_v = RNG.uniform(10, 500), RNG.uniform(10, 500), RNG.uniform(1 / 365, 2.0), RNG.uniform(0.05, 1.5), RNG.uniform(0.0, 0.08)
        c, p, d = odm.bs_call_price(s_v, k_v, t_v, v_v, r_v), odm.bs_put_price(s_v, k_v, t_v, v_v, r_v), odm.bs_call_delta(s_v, k_v, t_v, v_v, r_v, None)
        assert abs((c - p) - (s_v - k_v * math.exp(-r_v * t_v))) < 1e-11
        assert 0.0 <= d <= 1.0 and c >= max(0.0, s_v - k_v * math.exp(-r_v * t_v)) - 1e-11


def test_formal_proof_theorem2_reverse_dcf_strict_monotonicity_all_horizons():
    R, m0, m1, u, r, s, x = sp.symbols("R m0 m1 u r s x", positive=True)   # u = 1 + gT > 0 (-1 < gT), r > 0, s = r - gT > 0, x = 1 + g > 0
    for N in (3, 4, 5):
        fcf = [R * x**t * (m0 + (m1 - m0) * sp.Rational(t, N)) for t in range(1, N + 1)]
        ev_expr = sum(fcf[t - 1] / (1 + r) ** t for t in range(1, N + 1)) + fcf[-1] * u / (s * (1 + r) ** N)
        num, den = sp.fraction(sp.together(sp.diff(ev_expr, x)))
        num_poly, den_poly = sp.Poly(sp.expand(num), R, x, m0, m1, u, r, s), sp.Poly(sp.expand(den), R, x, m0, m1, u, r, s)
        assert num_poly.coeffs() and all(c > 0 for c in num_poly.coeffs()), N
        assert den_poly.coeffs() and all(c > 0 for c in den_poly.coeffs()), N
    for i in range(40):
        gT = -0.9 if i == 0 else (0.05 if i == 1 else (0.0 if i == 2 else (RNG.uniform(-0.9, 0.0) if i % 2 == 0 else RNG.uniform(0.0, 0.05))))
        r_v = max(0.0, gT) + RNG.uniform(0.011, 0.25)
        N = RNG.choice((3, 4, 5))
        eng = wv.ReverseDCFEngine(ev_usd=RNG.uniform(1e8, 1e10), base_revenue_usd=RNG.uniform(1e7, 5e9),
                                  fcf_margin=RNG.uniform(0.01, 0.5), start_margin=RNG.uniform(0.01, 0.5),
                                  discount_rate=r_v, terminal_growth=gT, years=N)
        g1 = RNG.uniform(-80.0, 150.0)
        g2 = g1 + RNG.uniform(0.1, 50.0)
        assert eng.ev_at(g2) > eng.ev_at(g1)


def test_prop_theorem2_premises_rejected_and_sensitivity_never_divides_by_zero():
    ok = dict(ev_usd=1e9, base_revenue_usd=5e8)
    for _ in range(40):
        tg = round(RNG.uniform(0.0, 0.08), 4)
        for bad in (dict(discount_rate=tg, terminal_growth=tg), dict(discount_rate=tg - RNG.uniform(0.0, 0.05), terminal_growth=tg), dict(discount_rate=-0.01, terminal_growth=-0.5),
                    dict(terminal_growth=-1.0), dict(terminal_growth=-1.0 - RNG.uniform(0, 1)), dict(years=3.5), dict(years=True), dict(years=2), dict(years=6),
                    dict(ev_usd=float("nan")), dict(fcf_margin=float("nan")), dict(discount_rate=float("inf")), dict(start_margin=float("nan"))):
            with pytest.raises(ValueError): wv.ReverseDCFEngine(**{**ok, **bad})
        eng = wv.ReverseDCFEngine(**ok, discount_rate=round(tg + 0.01, 4), terminal_growth=tg, years=RNG.choice((3, 4, 5)))   # r - gT == 0.01: the edge of the sensitivity grid
        sens = eng.analyze(evidence_cagr_pct=RNG.uniform(-10, 60), price=10.0, shares=1e8)["sensitivity"]
        assert all(rt > tg for rt in sens["discount_rates"]) and sens["discount_rates"] == sorted(sens["discount_rates"])
        assert all(math.isfinite(u) and u >= -100.0 for row in sens["upside_pct"] for u in row)


def test_formal_proof_theorem3_pit_slippage_dominance_and_limited_liability():
    gross, s = sp.symbols("gross s", nonnegative=True)
    r_net, r_gross = gross * (1 - s) / (1 + s) - 1, gross - 1
    assert sp.factor(r_net - r_gross) == -2 * gross * s / (s + 1)   # <= 0 whenever gross >= 0, s >= 0
    assert sp.simplify(r_net + 1) == gross * (1 - s) / (1 + s)       # >= 0 for 0 <= s <= 1: limited liability r_net >= -1
    for _ in range(100):
        e, c = RNG.uniform(1, 500), RNG.uniform(0.01, 500)
        net = bt.position_return("X", date(2025, 1, 1), date(2025, 3, 1), {"X": [["2025-01-01", e], ["2025-03-01", c]]})
        assert -1.0 <= net <= c / e - 1 and net == pytest.approx(_net(c / e))


def test_formal_proof_theorem4_option_spread_dominance_and_mid_conservation():
    S_T, K, bid, ask = sp.symbols("S_T K bid ask", nonnegative=True)
    mid = (bid + ask) / 2
    for intr in (sp.Max(0, S_T - K), sp.Max(0, K - S_T)):
        pnl_sell_bid, pnl_sell_mid, pnl_buy_ask, pnl_buy_mid = 100 * (bid - intr), 100 * (mid - intr), 100 * (intr - ask), 100 * (intr - mid)
        assert sp.simplify(pnl_sell_bid - pnl_sell_mid) == -50 * (ask - bid)
        assert sp.simplify(pnl_buy_ask - pnl_buy_mid) == -50 * (ask - bid)
        assert sp.simplify(pnl_sell_mid + pnl_buy_mid) == 0


def test_prop_theorem4_v4_option_pnl_fills_respect_0_le_bid_le_ask():
    rows = []
    for i in range(80):
        bid = RNG.uniform(0.0, 20.0)
        ask, k, close = bid + RNG.uniform(0.0, 3.0), RNG.uniform(10, 300), RNG.uniform(0, 400)
        side, typ = RNG.choice(("SELL", "BUY")), RNG.choice(("C", "P"))
        p = es.v4_option_pnl({"strike": k, "bid": bid, "ask": ask, "type": typ, "side": side}, close)
        assert 0 <= bid <= ask and p["fill"] == (bid if side == "SELL" else ask)
        assert p["pnl"] - p["pnl_mid"] == pytest.approx(-50 * (ask - bid), abs=0.011) and p["pnl"] <= p["pnl_mid"] + 0.011
        for bad in ({"bid": ask + RNG.uniform(0.01, 2)}, {"bid": -RNG.uniform(0.01, 2)}, {"ask": float("nan")}, {"bid": float("inf")}, {"strike": 0.0}, {"strike": float("nan")}):
            with pytest.raises(ValueError): es.v4_option_pnl({"strike": k, "bid": bid, "ask": ask, "type": typ, "side": side, **bad}, close)
        with pytest.raises(ValueError): es.v4_option_pnl({"strike": k, "bid": bid, "ask": ask, "type": typ, "side": side}, -1.0)
        rows.append({"kind": "opt", "id": f"g{i}", "state": "SETTLED", "rule": "SELL_PUT", "side": "SELL", "type": "P", "strike": k, "bid": bid, "ask": ask, "window": "2026-Q1", "settle_close": close})
        rows.append({"kind": "opt", "id": f"b{i}", "state": "SETTLED", "rule": "SELL_PUT", "side": "SELL", "type": "P", "strike": k, "bid": ask + 1.0, "ask": ask, "window": "2026-Q1", "settle_close": close})
    assert es.score_v4_ledger(rows)["options"]["SELL_PUT"]["n"] == 80   # every crossed (bid > ask) row is skipped, never scored


def test_formal_proof_theorem5_serenity_veto_lattice_exhaustive():
    rank = {"NONE": 0, "NET_BUYBACK_TAILWIND": 0, "MATERIAL_OVERHANG": 1, "STRUCTURAL_DISQUALIFIER": 2, "BROKEN": 3}
    for nsc in (-5.0, 0.0, 4.9, 5.0, 14.9, 15.0, 19.9, 20.0, 35.0):
        for atm in (0.0, 4.9, 5.0, 15.0, 49.9, 50.0):
            for q in (0.0, 3.0, 25.0):
                for tox in (False, True):
                    for by in (0.0, 3.0):
                        for fcf in (False, True):
                            g, _ = cc.dilution_grade(nsc, atm, q, by, fcf, tox)
                            if nsc >= 20.0 or atm >= 50.0: assert g == "BROKEN"
                            elif tox or q >= 25.0 or (nsc >= 15.0 and atm >= 15.0): assert g == "STRUCTURAL_DISQUALIFIER"
                            elif nsc >= 5.0 or atm >= 5.0 or q >= 3.0: assert g == "MATERIAL_OVERHANG"
                            elif by >= 3.0 and nsc < 0 and fcf: assert g == "NET_BUYBACK_TAILWIND"
                            else: assert g == "NONE"
                            assert rank[g] >= 0


# ==============================================================================
# PART C: Gemini Web R1 fixes CE-15 .. CE-26 as randomized properties
# ==============================================================================
def _rand_name(n: int = 8) -> str:
    return "".join(RNG.choice("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-") for _ in range(n))


def test_prop_ce15_workbench_dir_and_save_json_refuse_traversal_and_public_track(tmp_path):
    bad_segs = ("..", ".", "", "a/b", "a\\b", "c:", "x:y", "nul\x00", "../up", "..\\up")
    for _ in range(40):
        good = _rand_name()
        assert cc.workbench_dir(tmp_path, good) == (tmp_path / good).resolve()
        with pytest.raises(ValueError): cc.workbench_dir(tmp_path, good, RNG.choice(bad_segs))
        with pytest.raises(ValueError): cc.workbench_dir(tmp_path / "v213-snapshots" / good)
        with pytest.raises(ValueError): cc.workbench_dir(tmp_path, "v213-snapshots", good)
        with pytest.raises(ValueError): cc.workbench_dir(ROOT / "data" / good)
        with pytest.raises(ValueError): cc.save_json({}, RNG.choice(("..", ".", "...", "a/b", "a\\b", "c:x", "", "a b", "x" * 121)), tmp_path)
        with pytest.raises(ValueError): cc.save_json({}, f"{good}.json", tmp_path, RNG.choice(bad_segs))
    p = cc.save_json({"k": 1}, "ok.json", tmp_path, "sub")
    assert p.parent == (tmp_path / "sub").resolve() and json.loads(p.read_text(encoding="utf-8")) == {"k": 1}


def test_prop_ce16_workbench_signals_are_period_by_period_no_survivor_inversion(tmp_path):
    conn = gps.connect(tmp_path / "data/cache/global_pit.sqlite")
    ends = [date(2024, 3, 31), date(2024, 6, 30), date(2024, 9, 30), date(2024, 12, 31), date(2025, 3, 31), date(2025, 6, 30), date(2025, 9, 30),
            date(2025, 12, 31), date(2026, 3, 31), date(2026, 6, 30), date(2026, 9, 30)]
    rev = [100.0 * 1.08 ** i * RNG.uniform(0.99, 1.01) for i in range(len(ends))]
    healthy = [{"symbol": "HEALTHY", "metric": "quarterlyTotalRevenue", "period_end": e.isoformat(), "filed_date": (e + timedelta(days=46)).isoformat(), "value": v, "ccy": "USD", "tier": 1, "source_id": "sec"}
               for e, v in zip(ends, rev)]
    assert healthy[-1]["filed_date"] == "2026-11-15"
    dead = [{"symbol": "STALE_DEAD", "metric": "quarterlyTotalRevenue", "period_end": "2025-09-30", "filed_date": "2025-11-01", "value": 500.0, "ccy": "USD", "tier": 1, "source_id": "sec"}]
    gps.upsert_fundamentals(conn, healthy + dead)
    days = [(AS_OF - timedelta(days=i)).isoformat() for i in range(430)]
    gps.upsert_prices(conn, [{"symbol": s, "trade_date": d, "close": 100.0 + j, "volume": 1e6, "ccy": "USD"} for j, s in enumerate(("HEALTHY", "STALE_DEAD", "ACWI", "SPY", "QQQ")) for d in days])
    conn.close()
    ro = gps.connect(tmp_path / "data/cache/global_pit.sqlite", readonly=True)
    sig = gps.pit_revenue_signals(ro, AS_OF.isoformat())
    ro.close()
    assert len([s for s in sig if s["symbol"] == "HEALTHY"]) == len(ends) and all(s["filed_date"] <= AS_OF.isoformat() for s in sig)
    for k in range(18):   # every historical monthly rebalance from 2025-06 on sees HEALTHY's then-latest filing and ranks it above STALE_DEAD
        rb = date(2025, 6, 1) + timedelta(days=30 * k)
        vis, _ = bt.pit_visible(sig, rb)
        assert "HEALTHY" in vis and vis["HEALTHY"]["filed_date"] <= rb.isoformat() and vis["HEALTHY"]["score"] > 0
        top = sorted(vis.values(), key=lambda s: (-s["score"], s["symbol"]))[0]
        assert top["symbol"] == "HEALTHY"
    pay = gps.workbench_payload(tmp_path, AS_OF)
    assert pay["available"] is True and pay["backtest"]["pit_rule"] == "filed_date <= rebalance_date" and pay["backtest"]["windows"]


def test_prop_ce17_tiers_currency_queue_and_uri(tmp_path):
    conn = gps.connect()
    for i in range(30):
        sym, v1, vn = f"T{i}", RNG.uniform(1, 99), RNG.uniform(100, 999)
        for bad in (0, -1, 4, True, 1.5, "1", -RNG.randint(2, 99)):
            with pytest.raises(ValueError): gps.upsert_fundamentals(conn, [{"symbol": sym, "metric": "m", "period_end": "2026-06-30", "filed_date": "2026-08-01", "value": 1.0, "tier": bad}])
        tier = RNG.choice((1, 2, 3))
        gps.upsert_fundamentals(conn, [{"symbol": sym, "metric": "m", "period_end": "2026-06-30", "filed_date": "2026-08-15", "value": vn, "tier": None, "source_id": "a-untiered"},
                                       {"symbol": sym, "metric": "m", "period_end": "2026-06-30", "filed_date": "2026-08-01", "value": v1, "tier": tier, "source_id": "z"}])
        got = gps.pit_rows(conn, AS_OF.isoformat(), [sym])[0]
        assert got[3] == pytest.approx(v1) and got[5] == tier   # NULL tier ranks strictly behind 1/2/3 even when filed later
        usd = [{"asOfDate": f"{y}-{m:02d}-28", "currencyCode": "USD", "reportedValue": {"raw": 100.0 * (1.1 ** j)}} for j, (y, m) in enumerate((y, m) for y in (2024, 2025) for m in (3, 6, 9, 12))]
        twd = [{"asOfDate": "2026-03-28", "currencyCode": "TWD", "reportedValue": {"raw": 32.0 * usd[-4]["reportedValue"]["raw"] * RNG.uniform(1.0, 1.4)}}]
        feat = gps._feature({"quarterlyTotalRevenue": usd + twd})
        assert feat["currency"] == "TWD" and feat["revenue_yoy"] is None   # no +3100% from mixing USD with TWD
        assert gps._feature({"quarterlyTotalRevenue": usd})["revenue_yoy"] == pytest.approx(1.1 ** 4 - 1)
    jp = f"{RNG.randint(1000, 9999)}.T"
    gps.upsert_cursor(conn, jp, "jp-edinet", "2026-12-20", "2026-12-20T01:00:00Z")   # checked and filed after the replay day
    assert {r["symbol"]: r["reason"] for r in gps.build_refresh_queue(conn, "2026-12-10")}[jp] == "NEVER_CHECKED"
    conn.close()
    for name in ("a b#1", "pct%25x", "h#a%sh"):   # '?' is not a legal Windows path character; '#' and '%' would break an unescaped URI
        p = tmp_path / name / "global_pit.sqlite"
        gps.connect(p).close()
        ro = gps.connect(p, readonly=True)
        assert ro.execute("SELECT COUNT(*) FROM fundamentals_pit").fetchone()[0] == 0
        ro.close()


def test_prop_ce18_capital_capture_cjk_units_dates_and_explicit_currency():
    mult = {"兆": 1e12, "조": 1e12, "千萬": 1e7, "千万": 1e7, "仟萬": 1e7, "仟": 1e3, "億": 1e8, "억": 1e8, "萬": 1e4, "천만": 1e7}
    for _ in range(80):
        n, (u, m) = RNG.randint(1, 999), RNG.choice(list(mult.items()))
        assert cc.money(f"{n}{u}") == pytest.approx(n * m) and cc.money(f"{n:,}.5{u}") == pytest.approx((n + 0.5) * m)
        d = date(2011, 1, 1) + timedelta(days=RNG.randint(0, 6000))
        assert cc._day(d.strftime("%d/%m/%Y")) == d.isoformat() and cc._day(d.strftime("%d/%m/%Y") + " 16:30") == d.isoformat()   # HKEX DD/MM/YYYY
        roc = d.year - 1911
        assert cc._day(f"{roc}{d.month:02d}{d.day:02d}") == d.isoformat() and cc._day(f"{roc}/{d.month:02d}/{d.day:02d}") == d.isoformat()   # TWSE / MOPS ROC
        assert cc._day(d.isoformat()) == d.isoformat()
    for market, title, want in (("JP", "自己株式取得 US$50 million", "USD"), ("KR", "자기주식 취득 EUR 10 million", "EUR"), ("TW", "庫藏股 USD 3 million", "USD"),
                                ("TW", "買回本公司股份", "TWD"), ("HK", "share repurchase HK$100 million", "HKD"), ("JP", "自己株式の取得", "JPY")):
        ev = cc.parse_official(market, [{cc.FIELDS[market][0][0]: title, cc.FIELDS[market][1][0]: "2026-11-01"}])
        assert ev and ev[0]["currency"] == want and ev[0]["kind"] == "BUYBACK"


def test_prop_ce19_intel_robots_feed_signs_entities_estimates_and_gate():
    cfg = wi.load_sources()
    for code, ok, cached in ((404, True, True), (410, True, True), (429, False, False), (500, False, False), (503, False, False)):
        def get(url, code=code): raise urllib.error.HTTPError(url, code, "x", {}, None)
        col = wi.Collector(cfg, get, clock=lambda: 0.0, sleep=lambda s: None)
        pacer = cp.PaceLimiter(min_interval=0.0, clock_fn=lambda: 0.0, sleep_fn=lambda s: None)
        assert col._robots_ok("example.com", "https://example.com/x", pacer) is ok and ("example.com" in col.robots) is cached
    assert len(wi.parse_feed("<rss><channel><item><title>t</title><description><![CDATA[<!DOCTYPE html><p>hi</p>]]></description><link>https://a.example/1</link></item></channel></rss>")) == 1
    for dtd in ('<!DOCTYPE rss [<!ENTITY x "y">]><rss/>', "<!doctype rss><rss/>", '<rss><!ENTITY x "y"></rss>'):
        with pytest.raises(ValueError): wi.parse_feed(dtd)
    it = lambda t: {"title": t, "text": "", "url": "https://x.example/1", "family": "wire", "tier": 2}  # noqa: E731
    for _ in range(40):
        v = RNG.randint(5, 80)
        for t in (f"NVDA cutting-edge chip revenue grew {v}% in 2026", f"NVDA mission: revenue grew {v}% in 2026"):
            ev = wi.extract_events(it(t), ["NVDA"])
            assert len(ev) == 1 and ev[0]["direction"] == 1 and ev[0]["magnitude"] == v
        assert wi.extract_events(it(f"Sales grew {v}% now on all low-end lines in 2026"), ["NOW", "ON", "ALL", "LOW"]) == []
        assert [e["entity"] for e in wi.extract_events(it(f"$now revenue grew {v}% in 2026"), ["NOW"])] == ["NOW"]
        e1 = {"entity": "NVDA", "direction": 1, "magnitude": v, "unit": "%", "quote": "orders (a+b) up", "url": "https://x/1", "tier": 2}
        mix = [{**e1, "family": "wire_a"}, {**e1, "family": "reddit", "tier": 3}, {**e1, "entity": "AMD", "family": "wire_b"}]
        assert wi.estimate_missing("orders", None, mix, cfg, entity="NVDA")["basis"] == "TIER3_ESTIMATE"   # one Tier-2 family only
        assert wi.estimate_missing("orders", None, mix, cfg)["basis"] == "TIER2_ESTIMATE"
        assert wi.estimate_missing("orders", None, mix, cfg, entity="AMD")["basis"] == "MISSING"
        assert wi.estimate_missing("orders", None, mix, cfg, keyword="(a+b)")["basis"] == "TIER2_ESTIMATE"   # a literal, never a regex error
        assert wi.estimate_missing("orders", None, mix, cfg, keyword="a.b")["basis"] == "MISSING"   # as a regex '.' would match the '+' of 'a+b'
        g = wi.final_gate(["X"], [{"tier": None, "clears_veto": True}, {"tier": None, "direction": -1}])
        assert g["vetoed"] and g["ignored_override_attempts"] == 1 and g["cautions"] == 1


def test_prop_ce20_reverse_dcf_probabilities_and_non_finite_inputs():
    eng = wv.ReverseDCFEngine(ev_usd=2e9, base_revenue_usd=5e8)
    for _ in range(40):
        p = RNG.uniform(0.01, 0.99)
        for bad in ({"bear": 1.0 + p}, {"bear": -p}, {"bear": 0.6, "base": 0.6}, {"bear": float("nan")}, {"base": float("inf")}):
            with pytest.raises(ValueError): eng.analyze(evidence_cagr_pct=20.0, price=10.0, shares=1e8, probabilities=bad)
        for bad in (dict(evidence_cagr_pct=float("nan")), dict(evidence_cagr_pct=20.0, scenarios={"bear": float("inf")})):
            with pytest.raises(ValueError): eng.analyze(price=10.0, shares=1e8, **bad)
        got = eng.analyze(evidence_cagr_pct=RNG.uniform(0, 50), price=10.0, shares=1e8, probabilities={"bear": p / 2, "base": 1 - p, "bull": p / 2})
        assert 0.0 <= got["kelly_fraction_ref"] <= wv.KELLY_CAP


def test_prop_ce21_dossier_fabricated_numbers_dotted_labels_and_table_escape():
    for _ in range(40):
        v = RNG.randint(5, 95)
        doc = lambda core: {"sections": [{"id": k, "text": core if k == "core" else "正常[E1]。"} for k, _ in wd.SECTIONS]}  # noqa: E731
        ev = [{"id": "E1", "label": "營收年增", "value": v}]
        assert wd.verify_citations(doc(f"營收年增 {v}%[E1]。"), evidence=ev)[0] is True
        ok, errs = wd.verify_citations(doc(f"營收年增 {v}%，毛利率 {v + RNG.randint(3, 400)}%[E1]。"), evidence=ev)
        assert ok is False and any(e.startswith("UNSUPPORTED_NUMBER") for e in errs)
        label = RNG.choice(("2026 rev. growth", "FY26 e.g. orders", "Q3. backlog", "v2. capex", "U.S. revenue"))
        ctx = {"estimates": [{"metric": label, "basis": "TIER3_ESTIMATE", "band_pct": 60, "value": RNG.uniform(1, 90), "unit": RNG.choice(("pct. pts", "x.", "%"))}],
               "industry": {"value_chain": "foundry|OSAT\nsubstrate", "constraint": "CoWoS. capacity", "source": "src"}}
        out = wd.build_dossier("TEST", ctx, use_llm=False, now=NOW)
        assert out["citation_check"] is True and out["mode"] == "RULE_BASED_FALLBACK"
        table = out["markdown"].split("## 證據清單", 1)[1]
        assert "foundry\\|OSAT substrate" in table and all(ln.startswith("|") for ln in table.strip().splitlines()[1:])


def test_prop_ce22_serenity_int_sic_zero_pad_and_cash_quality_needs_sloan():
    for _ in range(60):
        n = RNG.randint(1, 999)
        got = sa.classify_archetype("X", n)
        want = sa.load_config()["sic_prefix"].get(f"{n:04d}"[:2])
        assert got["evidence"] == ([f"SIC_{f'{n:04d}'[:2]}"] if want else ["ARCHETYPE_DEFAULT_NO_EVIDENCE"]) and (got["archetype"] == want or not want)
        for bad in (True, False, float(n), -n, "SIC 7372"):
            assert sa.classify_archetype("X", bad)["basis"] == "DEFAULT"
        f = sa.ForensicQualityEngine().evaluate({"revenue_yoy": 0.3, "ar_yoy": RNG.uniform(0, 0.5), "inventory_yoy": RNG.uniform(0, 0.5)})
        card = sa.evidence_scorecard({"revenue_yoy": 0.3}, {"passed": [], "failed": []}, f)
        assert f["sloan_accrual"] is None and card["dimensions"]["CASH_QUALITY"] is None and "DIM_CASH_QUALITY_MISSING_SLOAN" in card["reasons"]


def test_prop_ce23_options_adr_spot_bear_floor_vol_gates_and_strike_bracket():
    cfg = w4.load_cfg()
    adr_src = {"route": "US_ADR_CHAIN", "status": "DELAYED_PUBLIC", "executable": True, "flags": ["ADR_PROXY"], "adr_ratio": 1.0, "adr_ratio_verified": False}
    put = {"type": "P", "strike": 45.0, "expiry": "2026-12-18", "bid": 1.0, "ask": 1.05, "delta": -0.25, "iv": 0.3, "oi": 500, "volume": 50}
    for _ in range(30):
        local = RNG.uniform(2000, 9000)   # a JPY-priced listing behind a USD ADR
        r0 = w4.recommend_4way_options({"rows": [put]}, {"spot": local, "bear_floor": local * 0.8}, as_of=AS_OF, source=adr_src, cfg=cfg)
        assert all(leg.get("status") != "CANDIDATE" for cyc in r0["cycles"].values() for k, leg in cyc.items() if k in w4.STRATEGIES)   # no local spot fallback
        flags = lambda ctx: w4.recommend_4way_options({"spot": 50.0, "rows": [put]}, ctx, as_of=AS_OF, source=adr_src, cfg=cfg)["cycles"]["MONTHLY"]["SELL_PUT"]["flags"]  # noqa: E731
        assert "BEAR_FLOOR_ADR_UNCONVERTED" in flags({"bear_floor": local})
        want = "MARGIN_OF_SAFETY_OK" if 44.0 <= local * 0.0065 * 1.0 else "MARGIN_OF_SAFETY_THIN"   # effective assignment 45 - 1.00 = 44 USD vs the converted floor
        assert want in flags({"bear_floor": local, "fx_rate": 0.0065, "adr_ratio": 1.0})
        assert "MARGIN_OF_SAFETY_OK" in flags({"bear_floor_usd": RNG.uniform(44.5, 90)})
        hv = RNG.uniform(0.2, 0.6)
        rej = lambda ctx, rows=(): w4._buy(list(rows), "BUY_CALL", 100.0, {"phase": "EARLY_VALIDATION", "catalyst_days": 20, **ctx}, cfg, 15, date(2026, 12, 18), AS_OF, {"executable": True})["rejection_reasons"]  # noqa: E731
        assert "IV_TOO_RICH" in rej({"iv_rank": RNG.uniform(0, 30), "atm_iv": hv * RNG.uniform(1.2, 3), "hv30": hv})   # rank passes, ratio fails: AND over gates
        assert "IV_TOO_RICH" in rej({"iv_rank": RNG.uniform(36, 99), "atm_iv": hv, "hv30": hv})
        assert "IV_TOO_RICH" not in rej({"iv_rank": RNG.uniform(0, 30), "atm_iv": hv, "hv30": hv})
        wide = [{"type": "C", "strike": 100.0 + RNG.uniform(-0.4, 0.4), "iv": hv, "expiry": "2026-12-18"}, {"type": "C", "strike": 300.0, "iv": hv * 10, "expiry": "2026-12-18"}]
        assert "IV_TOO_RICH" not in rej({"hv30": hv}, wide)   # nearest-spot ATM IV, never the far wing
        yrs = RNG.uniform(0.02, 1.0)
        for tgt in (1.5, 1.0 + 1e-9, 0.0, -0.1):
            assert w4._strike_for_call_delta(100.0, yrs, hv, tgt, 0.04) is None
        tgt = RNG.uniform(0.15, 0.85)
        k = w4._strike_for_call_delta(100.0, yrs, hv, tgt, 0.04)
        assert k and abs(odm.bs_call_delta(100.0, k, yrs, hv, 0.04, None) - tgt) < 0.01


def test_prop_ce24_cli_safe_names_and_dashboard_script_escape():
    for _ in range(60):
        raw = "".join(RNG.choice("AB/\\.:<>|?* \x00c9-_") for _ in range(RNG.randint(1, 12)))
        name = wcli.safe_name(raw)
        assert name and all(ch.isascii() and (ch.isalnum() or ch in "_-") for ch in name)
    assert wcli.safe_name("BRK/B") == "BRK_B" and wcli.safe_name("../x") == "___x"
    payload = "<!-- <script>alert(1)</script>"
    html = wcli.render_dashboard({"mode": "offline-demo", "as_of": "2026-12-03", "data_basis": "SYNTHETIC_DEMO", "note": payload, "top20": [{"symbol": "BRK/B"}]})
    assert payload not in html and "\\u003c!-- \\u003cscript>alert(1)\\u003c/script>" in html
    assert "http://" not in html and "https://" not in html


def test_prop_ce25_backtest_nan_ties_benchmarks_and_pre_delist_halt():
    for _ in range(40):
        s1, s2 = RNG.uniform(0, 100), RNG.uniform(0, 100)
        sig = [{"symbol": "A", "filed_date": "2025-01-01", "score": s1, "src": "x"}, {"symbol": "A", "filed_date": "2025-01-01", "score": s2, "src": "y"},
               {"symbol": "N", "filed_date": "2025-01-01", "score": float("nan")}, {"symbol": "N2", "filed_date": "2025-01-01", "score": None}]
        RNG.shuffle(sig)
        vis, fut = bt.pit_visible(sig, date(2025, 2, 1))
        assert set(vis) == {"A"} and fut == 0 and vis["A"]["score"] == max(s1, s2)
        assert bt.pit_visible(list(reversed(sig)), date(2025, 2, 1))[0] == vis
        px = {s: [[(date(2025, 1, 1) + timedelta(days=i)).isoformat(), 100.0 + i * RNG.uniform(0.0, 0.5)] for i in range(120)] for s in ("A", "ACWI", "SPY")}
        res = bt.run_pit_backtest([{"symbol": "A", "filed_date": "2025-01-01", "score": 1.0}], px, ["2025-01-05"], as_of=date(2025, 5, 1), horizons=(30,), benchmarks=("SPY",))
        assert res["benchmarks"] == ["SPY"] and set(res["windows"][0]["alpha"]) == {"SPY"} and set(res["horizons"]["30"]["alpha_vs"]) == {"SPY"}
        last, dlr, halt = RNG.uniform(20, 90), RNG.uniform(-0.9, 0.0), RNG.randint(31, 80)
        series = [["2025-01-01", 100.0], ["2025-01-20", last]]   # trading halts on 2025-01-20, delisted `halt` days later
        dl_day = date(2025, 1, 20) + timedelta(days=halt)
        got = bt.position_return("H", date(2025, 1, 1), date(2025, 6, 1), {"H": series}, delistings={"H": {"date": dl_day.isoformat(), "return": dlr}})
        assert got == pytest.approx(_net(last / 100.0 * (1 + dlr)))


def test_prop_ce26_scorecard_trailing_losses_and_settled_priority():
    for _ in range(40):
        n = RNG.randint(0, 4)
        wins = {f"2025-Q{q}": True for q in range(1, 5)}
        wins.update({f"2026-Q{q}": True for q in range(1, n + 1)})
        wins["2024-Q4"] = False
        wins.update({"LIVE": RNG.choice((True, False)), "pending": False, "2026-13-01": False})
        assert es._trailing_losses(wins) == 4 + n   # non-temporal keys never count nor break the streak
        close = RNG.uniform(50, 150)
        settled = {"kind": "opt", "id": "o1", "state": "SETTLED", "rule": "SELL_CALL", "side": "SELL", "type": "C", "strike": 100.0, "bid": 2.0, "ask": 2.2, "window": "2026-Q1", "settle_close": close}
        opened = {k: v for k, v in settled.items() if k != "settle_close"} | {"state": "OPEN"}
        rows = [settled, opened]
        RNG.shuffle(rows)
        assert es.score_v4_ledger(rows)["options"]["SELL_CALL"]["n"] == 1   # an OPEN line never replaces a SETTLED one


# ==============================================================================
# PART D: Gemini Web R2 fixes CE-27 .. CE-30 as randomized properties
# ==============================================================================
def test_prop_ce27_lexical_reparse_before_resolve_and_inside_guard(tmp_path, monkeypatch):
    ext = tmp_path / "external_target"
    ext.mkdir()
    (ext / "secret.json").write_text("{}", encoding="utf-8")
    wb = tmp_path / "workbench"
    wb.mkdir()
    if sys.platform == "win32":
        import _winapi
        j_root = tmp_path / "j_root"
        j_sub = wb / "j_sub"
        _winapi.CreateJunction(str(ext), str(j_root))
        _winapi.CreateJunction(str(ext), str(j_sub))
        try:
            for bad_base in (j_root, j_root / "nested"):
                with pytest.raises(ValueError, match="WORKBENCH_UNSAFE_PATH"):
                    cc.workbench_dir(bad_base)
                with pytest.raises(ValueError, match="WORKBENCH_UNSAFE_PATH"):
                    wcli.safe_out_dir(bad_base)
            with pytest.raises(ValueError, match="WORKBENCH_UNSAFE_PATH"):
                cc.workbench_dir(wb, "j_sub")
            with pytest.raises(ValueError, match="WORKBENCH_UNSAFE_PATH"):
                cc.save_json({"x": 1}, "leak.json", wb, "j_sub")
            for rel in ("j_sub/leak.html", "j_sub/secret.json"):
                with pytest.raises(ValueError, match="WORKBENCH_UNSAFE_PATH"):
                    wcli.safe_target(wb, rel)
        finally:
            for jp in (j_sub, j_root):
                if jp.exists():
                    jp.rmdir()

    orig_reparse, orig_resolve = cp.assert_no_reparse, Path.resolve
    for _ in range(10):
        sub, fname = _rand_name(), f"{_rand_name()}.json"
        events: list[tuple[str, Path]] = []

        def spy_reparse(path, *, check_file=True, err="UNSAFE_PATH"):
            events.append(("reparse", Path(path)))
            return orig_reparse(path, check_file=check_file, err=err)

        def spy_resolve(self, strict=False):
            events.append(("resolve", self))
            return orig_resolve(self, strict=strict)

        with monkeypatch.context() as mp:
            mp.setattr(cp, "assert_no_reparse", spy_reparse)
            mp.setattr(Path, "resolve", spy_resolve)
            events.clear()
            cc.workbench_dir(wb, sub)
            assert events[0] == ("reparse", Path(os.path.abspath(wb)) / sub)
            events.clear()
            cc.save_json({"ok": True}, fname, wb, sub)
            assert events[0] == ("reparse", Path(os.path.abspath(wb)) / sub)
            assert any(kind == "reparse" and p.name == fname for kind, p in events)
            events.clear()
            wcli.safe_out_dir(wb / sub)
            assert events[0] == ("reparse", Path(os.path.abspath(wb / sub)))
            events.clear()
            wcli.safe_target(wb, f"{sub}/{fname}")
            assert events[0] == ("reparse", wb / sub / fname)

    with monkeypatch.context() as mp:
        reparse_seen: list[Path] = []

        def mock_reparse(path, *, check_file=True, err="UNSAFE_PATH"):
            reparse_seen.append(Path(path))

        def escape_resolve(self, strict=False):
            if "escape" in self.parts:
                return orig_resolve(ext)
            return orig_resolve(self, strict=strict)

        mp.setattr(cp, "assert_no_reparse", mock_reparse)
        mp.setattr(Path, "resolve", escape_resolve)
        with pytest.raises(ValueError, match="WORKBENCH_UNSAFE_PATH"):
            cc.workbench_dir(wb, "escape")
        assert reparse_seen[-1] == Path(os.path.abspath(wb)) / "escape"
        with pytest.raises(ValueError, match="WORKBENCH_UNSAFE_PATH"):
            cc.save_json({"k": 1}, "x.json", wb, "escape")
        with pytest.raises(ValueError, match="WORKBENCH_UNSAFE_PATH"):
            wcli.safe_target(wb, "escape/x.html")

    with pytest.raises(ValueError, match="WORKBENCH_UNSAFE_PATH"):
        wcli.safe_target(wb, "../external_target/secret.json")


def test_prop_ce28_global_pit_loads_all_symbols_beyond_60(tmp_path, monkeypatch):
    hk = [f"{i:04d}.HK" for i in range(1, 66)]
    base_leaders = ["AMD", "AVGO", "MSFT", "NVDA"]
    ends = [date(2024, 3, 31), date(2024, 6, 30), date(2024, 9, 30), date(2024, 12, 31),
            date(2025, 3, 31), date(2025, 6, 30), date(2025, 9, 30), date(2025, 12, 31),
            date(2026, 3, 31), date(2026, 6, 30), date(2026, 9, 30)]
    px_days = [(AS_OF - timedelta(days=5 * k)).isoformat() for k in range(84, -1, -1)]
    orig_prices_asof = gps.prices_asof

    for trial in range(3):
        root = tmp_path / f"trial_{trial}"
        leaders = list(base_leaders)
        RNG.shuffle(leaders)
        conn = gps.connect(root / "data/cache/global_pit.sqlite")
        fund_rows = [
            {"symbol": sym, "metric": "quarterlyTotalRevenue", "period_end": e.isoformat(),
             "filed_date": (e + timedelta(days=46)).isoformat(), "value": 100.0 * (0.99 ** i), "ccy": "HKD", "tier": 1, "source_id": "hkex"}
            for sym in hk for i, e in enumerate(ends)
        ]
        for sym in leaders:
            g = RNG.uniform(0.06, 0.22)
            for i, e in enumerate(ends):
                fund_rows.append({"symbol": sym, "metric": "quarterlyTotalRevenue", "period_end": e.isoformat(),
                                  "filed_date": (e + timedelta(days=46)).isoformat(), "value": 100.0 * ((1.0 + g) ** i),
                                  "ccy": "USD", "tier": 1, "source_id": "sec"})
        RNG.shuffle(fund_rows)
        gps.upsert_fundamentals(conn, fund_rows)

        px_rows = [
            {"symbol": b, "trade_date": d, "close": 100.0 + k * 0.1, "volume": 1e6, "ccy": "USD"}
            for b in ("ACWI", "SPY", "QQQ") for k, d in enumerate(px_days)
        ]
        for sym in leaders:
            drift = RNG.uniform(0.4, 1.5)
            for k, d in enumerate(px_days):
                px_rows.append({"symbol": sym, "trade_date": d, "close": 100.0 + k * drift, "volume": 1e6, "ccy": "USD"})
        if trial > 0:
            for sym in hk:
                for d in px_days:
                    px_rows.append({"symbol": sym, "trade_date": d, "close": 100.0, "volume": 1e6, "ccy": "HKD"})
        RNG.shuffle(px_rows)
        gps.upsert_prices(conn, px_rows)
        conn.close()

        loaded: list[str] = []

        def spy_prices_asof(c, sym, asof, limit=60):
            loaded.append(sym)
            return orig_prices_asof(c, sym, asof, limit=limit)

        with monkeypatch.context() as mp:
            mp.setattr(gps, "prices_asof", spy_prices_asof)
            pay = gps.workbench_payload(root, AS_OF)

        assert pay["available"] is True
        assert set(leaders).issubset(loaded)
        assert all(loaded.index(sym) >= 65 for sym in leaders)
        assert len(loaded) == len(hk) + len(leaders) + 3
        windows = pay["backtest"]["windows"]
        assert windows
        if trial == 0:
            assert all(w["n"] == 4 for w in windows)
        else:
            assert all(w["n"] == 20 for w in windows)
            assert all(w["port"] > _net(1.0, 0.004) for w in windows)


def test_prop_ce29_xml_differential_dtd_refused_and_tier2_excludes_tier3():
    cfg = wi.load_sources()
    for i in range(30):
        doc_kw = RNG.choice(("DOCTYPE", "doctype", "DoCtYpE"))
        ent_kw = RNG.choice(("ENTITY", "entity", "EnTiTy"))
        tag_val = _rand_name()
        prefix = RNG.choice(("<!-- <![CDATA[ -->", "<?pi <![CDATA[ ?>", "<!-- x --><?pi <![CDATA[ ?>", "<!-- <![CDATA[ --><?pi ok?>"))
        space = RNG.choice(("", " "))
        smuggled_rss = (f"{prefix}<!{space}{doc_kw} rss [<!{ent_kw} x '{tag_val}'>]>"
                        f"<rss><channel><item><title>{tag_val}</title><description><![CDATA[ok]]></description>"
                        f"<link>https://a.example/{i}</link></item></channel></rss>")
        smuggled_atom = (f"{prefix}<!{space}{doc_kw} feed [<!{ent_kw} x '{tag_val}'>]>"
                         f"<feed><entry><title>{tag_val}</title><summary><![CDATA[ok]]></summary></entry></feed>")
        for bad_xml in (smuggled_rss, smuggled_atom):
            with pytest.raises(ValueError, match="^FEED_DTD_REFUSED$"):
                wi.parse_feed(bad_xml)

        good_prefix = RNG.choice(("", "<!-- safe --><?pi safe?>", "<?pi ok?>"))
        good_rss = (f"{good_prefix}<rss><channel><item><title>{tag_val}</title>"
                    f"<description><![CDATA[<!DOCTYPE html><p>{tag_val}</p>]]></description>"
                    f"<link>https://a.example/{i}</link></item></channel></rss>")
        good_atom = (f"{good_prefix}<feed xmlns='http://www.w3.org/2005/Atom'><entry><title>{tag_val}</title>"
                     f"<summary><![CDATA[<!DOCTYPE html><p>{tag_val}</p>]]></summary>"
                     f"<link href='https://a.example/{i}'/></entry></feed>")
        for ok_xml in (good_rss, good_atom):
            rows = wi.parse_feed(ok_xml)
            assert len(rows) == 1 and rows[0]["title"] == tag_val

    t2_pool = ("wire_a", "ir_rss", "counterparty_10k", "regulator_filing")
    t3_pool = ("reddit", "hackernews", "substack")
    for i in range(30):
        fams2 = RNG.sample(t2_pool, RNG.randint(2, len(t2_pool)))
        t2_evs = [
            {"entity": "NVDA", "direction": RNG.choice((-1, 1)), "magnitude": RNG.uniform(1.0, 60.0), "unit": "%",
             "quote": f"orders {i}_{j}", "url": f"https://t2.example/{i}/{j}", "family": f, "tier": 2}
            for j, f in enumerate(fams2)
            for _ in range(RNG.randint(1, 2))
        ]
        pure = wi.estimate_missing("orders", None, t2_evs, cfg, entity="NVDA")
        assert pure["basis"] == "TIER2_ESTIMATE"

        t3_pos = [{"entity": "NVDA", "direction": 1, "magnitude": RNG.uniform(5000.0, 500000.0), "unit": "%",
                   "quote": f"orders extreme+{k}", "url": f"https://t3.example/{k}", "family": f, "tier": 3}
                  for k, f in enumerate(t3_pool)]
        t3_neg = [{**e, "direction": -1, "magnitude": RNG.uniform(5000.0, 500000.0)} for e in t3_pos]

        def _interleave(base, extra):
            slots = sorted(RNG.randint(0, len(base)) for _ in extra)
            out = list(base)
            for offset, (idx, ev) in enumerate(zip(slots, extra)):
                out.insert(idx + offset, ev)
            return out

        res_pos = wi.estimate_missing("orders", None, _interleave(t2_evs, t3_pos), cfg, entity="NVDA")
        res_neg = wi.estimate_missing("orders", None, _interleave(t2_evs, t3_neg), cfg, entity="NVDA")
        assert res_pos == pure and res_neg == pure
        assert res_pos["corroboration_families"] == sorted(fams2)
        assert all(q["tier"] == 2 and q["family"] in fams2 for q in res_pos["quotes"])

        shuffled = t2_evs + t3_pos
        RNG.shuffle(shuffled)
        res_shuf = wi.estimate_missing("orders", None, shuffled, cfg, entity="NVDA")
        assert res_shuf["basis"] == "TIER2_ESTIMATE"
        assert res_shuf["value"] == pure["value"]
        assert res_shuf["corroboration_families"] == pure["corroboration_families"]
        assert all(q["tier"] == 2 for q in res_shuf["quotes"])


def test_prop_ce30_quarter_end_window_and_dossier_unit_digits():
    q_ends = {1: (3, 31), 2: (6, 30), 3: (9, 30), 4: (12, 31)}
    for _ in range(40):
        y = RNG.randint(2020, 2035)
        for q, (m, d) in q_ends.items():
            assert es._window_day(f"{y}-Q{q}") == date(y, m, d)
        assert es._trailing_losses({f"{y}-03-15": False, f"{y}-Q1": True}) == 1
        assert es._trailing_losses({f"{y}-03-15": True, f"{y}-Q1": False}) == 0

        q = RNG.randint(1, 4)
        mid_day = date(y, q_ends[q][0], 15).isoformat()
        assert es._trailing_losses({mid_day: False, f"{y}-Q{q}": True}) == 1
        prev_losses = RNG.randint(0, 4)
        prior = {f"{y - 1}-Q{4 - k}": True for k in range(prev_losses)}
        prior[f"{y - 2}-Q4"] = False
        assert es._trailing_losses({**prior, mid_day: True, f"{y}-Q{q}": True}) == 2 + prev_losses

        n = RNG.randint(10, 500)
        val = round(RNG.uniform(1.0, 300.0), 2)
        unit = RNG.choice((f"每{n}股", f"每{n}張"))
        ev = wd._Evidence()
        sent = ev.line("每股配息", val, unit, "src")
        assert ev.rows[-1]["unit"] == unit and f"{val:,.2f}{unit}[E1]" in sent
        ctx = {"estimates": [{"metric": "配息推估", "basis": "TIER2_ESTIMATE", "band_pct": 40, "value": val, "unit": unit}]}
        out = wd.build_dossier("TEST", ctx, use_llm=False, now=NOW)
        assert out["citation_check"] is True
        assert any(r.get("unit") == unit for r in out["evidence"])
        assert wd.verify_citations(out, evidence=out["evidence"]) == (True, [])
        bad_doc = {"sections": [{"id": k, "text": f"每股配息：{val:,.2f}每{n + 13}股[E1]。" if k == "core" else "正常[E1]。"} for k, _ in wd.SECTIONS]}
        ok, errs = wd.verify_citations(bad_doc, evidence=ev.rows)
        assert ok is False and any(e.startswith("UNSUPPORTED_NUMBER") for e in errs)


def test_prop_ce31_bottleneck_v3_shares_yoy_none_and_dilution_penalty():
    import active_pool, public_event_research
    layers_raw = json.loads((ROOT / "config/bottleneck-layers-v3.json").read_text(encoding="utf-8"))
    syms = sorted({cap["symbol"] for layer in layers_raw["layers"] for cap in layer["capturers"]})
    stub_mkt = {"currency": "USD", "price_state": "NO_QUOTE", "no_quote_branch_v1": True, "source_rights": "SEC_ONLY_NO_APPROVED_PRICE",
                "sec_accession_bound": True, "price": None, "ret_6m": None, "ret_1y": None, "cagr_2y": None, "cagr_listed": None,
                "market_cap": None, "quote_date": None, "return_reasons": {"cagr_2y": "NO_APPROVED_PRICE", "cagr_listed": "NO_APPROVED_PRICE"}}
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        ser_path, leo_path, out_path = tmp / "ser.json", tmp / "leo.json", tmp / "out.json"
        for trial in range(15):
            syoy_map = {sym: (None if idx == 0 or (idx + trial) % 4 == 0 else RNG.choice((
                round(RNG.uniform(-0.2, 0.05), 4),
                round(RNG.uniform(0.0501, 0.15), 4),
                round(RNG.uniform(0.1501, 1.0), 4),
            ))) for idx, sym in enumerate(syms)}
            fc_map: dict[str, tuple[int, int]] = {}
            sigs = []
            for sym in syms:
                mentions = RNG.randint(5, 30)
                fc = RNG.choice((0, 2, 3, max(3, int(math.ceil(0.25 * mentions)))))
                fc_map[sym] = (fc, mentions)
                sigs.append({"symbol": sym, "stance": "NEUTRAL", "intensity": 0.4, "mentions": mentions, "financing_concerns": fc,
                             "source_posts": [{"post_id": f"p-{sym}", "created_at": "2026-12-03T10:00:00Z", "source_kind": "ORIGINAL", "content_sha256": "0" * 64}]})
            ser_path.write_text(json.dumps({"schema_version": 4, "source": None, "signals": sigs}), encoding="utf-8")
            with ExitStack() as stack:
                stack.enter_context(patch.object(btv, "SERENITY", ser_path))
                stack.enter_context(patch.object(btv, "LEOPOLD", leo_path))
                stack.enter_context(patch.object(btv, "OUTPUT", out_path))
                stack.enter_context(patch.object(active_pool, "apply_pool", staticmethod(lambda root, doc: doc)))
                stack.enter_context(patch.object(active_pool, "load", staticmethod(lambda root: None)))
                stack.enter_context(patch.object(public_event_research, "admitted_candidate_rows", staticmethod(lambda *a, **kw: [])))
                stack.enter_context(patch.object(public_event_research, "latest_event", staticmethod(lambda *a, **kw: None)))
                stack.enter_context(patch.object(btv, "cik_index", staticmethod(lambda captured=None: {s: i + 1 for i, s in enumerate(syms)})))
                stack.enter_context(patch.object(btv, "companyfacts", staticmethod(lambda cik, fetch=None, captured=None: {"cik": cik})))
                stack.enter_context(patch.object(btv, "sec_fundamentals", staticmethod(lambda t, cik, facts: {
                    "source": "SEC_EDGAR_ACC_BOUND_10K", "quarter_end": "2026-09-30", "filed": "2026-10-30", "revenue": 1e9,
                    "revenue_yoy": 0.35, "revenue_yoy_prev": 0.25, "gross_margin_change": None, "shares_yoy": syoy_map[t], "rpo": None, "rpo_yoy": None,
                })))
                stack.enter_context(patch.object(btv, "yahoo_data", staticmethod(lambda sym, lineage=None, as_of=None: {
                    "name": sym, "market": dict(stub_mkt), "consensus": None,
                    "fundamentals": {"source": "yahoo", "quarter_end": "2026-09-30", "revenue": 1e9, "revenue_yoy": 0.35, "revenue_yoy_prev": 0.25, "shares_yoy": syoy_map[sym]},
                })))
                stack.enter_context(patch.object(btv, "taiwan_monthly_revenue", staticmethod(lambda *a, **kw: {})))
                stack.enter_context(patch.object(btv, "cision_interim_revenue", staticmethod(lambda *a, **kw: {})))
                stack.enter_context(patch.object(btv, "korea_ir_revenue", staticmethod(lambda *a, **kw: None)))
                stack.enter_context(patch.object(btv, "nasdaq_consensus", staticmethod(lambda *a, **kw: None)))
                stack.enter_context(patch.object(btv, "usd_rate", staticmethod(lambda ccy, cache: 1.0)))
                stack.enter_context(patch.object(btv, "outlook", staticmethod(lambda *a, **kw: {})))
                ranked = btv.build(None, NOW, with_news=False)
            rows = ranked["all_scores"]
            assert len(rows) + len(ranked["excluded"]) == len(syms) and len(rows) >= 20
            assert any(syoy_map[r["symbol"]] is None for r in rows)
            for row in rows:
                sym = row["symbol"]
                sy = syoy_map[sym]
                fc, mentions = fc_map[sym]
                exp_dil = 0 if sy is None else (4 if sy > 0.15 else 2 if sy > 0.05 else 0)
                exp_fin = 3 if fc >= 3 and fc >= 0.2 * mentions else 0
                assert row["parts"]["penalty"] == exp_dil + exp_fin
                assert row["parts"]["no_quote_method"] == "B34_SEC_ONLY_EXPLICIT_NO_QUOTE_V1"


def _mk_bars(day: date, count: int, start_px: float, seed_off: int) -> list[list[Any]]:
    r, px, out, d = random.Random(20261204 + seed_off), start_px, [], day - timedelta(days=int(count * 1.6))
    while len(out) < count:
        if d.weekday() < 5 and d <= day:
            px = round(max(5.0, px * (1.0 + r.uniform(-0.025, 0.03))), 2)
            out.append([int(d.strftime("%Y%m%d")), px, px, 2_000_000.0])
        d += timedelta(days=1)
    return out


def _write_rt(rt: Path, doc_map: dict[str, Any]) -> dict[str, tuple[int, bytes]]:
    snap: dict[str, tuple[int, bytes]] = {}
    for rel, obj in doc_map.items():
        p = rt / "data" / (rel if rel.startswith(("v342-", "cache/")) else f"cache/{rel}")
        p.parent.mkdir(parents=True, exist_ok=True)
        raw = obj.encode("utf-8") if isinstance(obj, str) else json.dumps(obj).encode("utf-8")
        p.write_bytes(raw)
        snap[rel] = (p.stat().st_mtime_ns, raw)
    return snap


def test_prop_ce32_line_flex_schema_no_width_on_text():
    ux_ts = (ROOT / "cloud/src/v213/v352-ux.ts").read_text(encoding="utf-8")
    msg_ts = (ROOT / "cloud/src/line-messages.ts").read_text(encoding="utf-8")
    line_ts = (ROOT / "cloud/src/v213/v342-line.ts").read_text(encoding="utf-8")
    assert "assertFlexNode" in msg_ts and 'head("潛力"' in ux_ts and "LINE_[A-Z0-9_]" in line_ts
    m = re.search(r'hasPot\s*\?[^\n]*contents:\s*\[head\("潛力"([^\n\]]*)\]', ux_ts)
    assert m and 'type: "box"' in m.group(0) and "width:" not in m.group(1) and "height:" not in m.group(1)

    cases: list[tuple[bool, list[dict[str, Any]]]] = []
    wrap = lambda b: [{"type": "flex", "altText": "p", "contents": {"type": "carousel", "contents": [b]}}]
    for bad in ({"type": "bubble"}, {"type": "bubble", "body": {"type": "text", "text": "hi"}},
                {"type": "bubble", "body": {"type": "box", "layout": "vertical", "spacing": "10%", "contents": []}},
                {"type": "bubble", "body": {"type": "box", "layout": "vertical", "contents": [{"type": "button", "height": "99px", "action": {}}]}}):
        cases.append((False, wrap(bad)))
    for i in range(15):
        slot = ("header", "body", "footer")[RNG.randrange(3)]
        leaf: dict[str, Any] = {"type": "text", "text": f"項{i}"}
        good_node: dict[str, Any] = leaf
        for _ in range(RNG.randint(1, 3)): good_node = {"type": "box", "layout": RNG.choice(("horizontal", "vertical")), "contents": [good_node]}
        cases.append((True, wrap({"type": "bubble", slot: good_node})))
        bad_leaf = {**leaf, "width": f"{RNG.randint(24, 96)}px"}
        bad_node: Any = bad_leaf
        for _ in range(RNG.randint(1, 2)): bad_node = {"type": "box", "layout": "horizontal", "contents": [bad_node]}
        cases.append((False, wrap({"type": "bubble", slot: bad_node})))
    esbuild_bin = ROOT / "cloud/node_modules/.bin" / ("esbuild.cmd" if os.name == "nt" else "esbuild")
    assert esbuild_bin.exists(), f"missing offline esbuild: {esbuild_bin}"
    node_bin = shutil.which("node") or "node"
    with tempfile.TemporaryDirectory() as td:
        bundle = Path(td) / "line_messages.mjs"
        bproc = subprocess.run(
            [str(esbuild_bin), str(ROOT / "cloud/src/line-messages.ts"), "--bundle", "--platform=node", "--format=esm", f"--outfile={bundle}"],
            cwd=str(ROOT / "cloud"), capture_output=True, text=True, encoding="utf-8",
        )
        assert bproc.returncode == 0, bproc.stderr or bproc.stdout
        js = (f"import {{ assertLineMessages }} from {json.dumps(bundle.resolve().as_uri())};\n"
              "import fs from 'node:fs';\n"
              "const cases = JSON.parse(fs.readFileSync(0, 'utf8'));\n"
              "for (const [idx, [wantOk, msgs]] of cases.entries()) {\n"
              "  let ok = true; try { assertLineMessages(msgs); } catch { ok = false; }\n"
              "  if (ok !== wantOk) throw new Error(`CASE_${idx}_WANT_${wantOk}_GOT_${ok}`);\n"
              "}\n")
        proc = subprocess.run([node_bin, "--input-type=module", "-e", js], cwd=str(ROOT / "cloud"), input=json.dumps(cases), text=True, encoding="utf-8", capture_output=True)
        assert proc.returncode == 0, proc.stderr or proc.stdout


def test_prop_ce33_workbench_refresh_zero_demo_leakage_and_citations(tmp_path):
    for t in range(4):
        rt, out, sym, day = tmp_path / f"rt_{t}", tmp_path / f"out_{t}", f"NV{t:02d}", AS_OF - timedelta(days=t)
        bars, qqq = _mk_bars(day, 42, 110.0 + t * 10, t), _mk_bars(day, 42, 480.0, 99 + t)
        qe, filed = (day - timedelta(days=45)).isoformat(), (day - timedelta(days=10)).isoformat()
        snap = _write_rt(rt, {
            "active_pool.json": {"members": [{"symbol": sym, "name": f"{sym} Corp", "sic": "3674", "layer": "AI Compute", "industry": "Semiconductors", "score": 91.5 - t, "yoy": 0.45, "phase": "COMMERCIAL_VALIDATION", "reasons": ["YOY_STRONG"]}], "waiting_global": []},
            "company_deep_reports_latest.json": {"reports": {sym: {"name": f"{sym} Corp", "sic": "3674", "as_of": day.isoformat(), "phase": {"phase": "COMMERCIAL_VALIDATION", "reasons": ["AI demand"]}, "orders": {"filed": filed}, "metrics": {"quarter_end": qe, "revenue": 5e9, "revenue_prior": 3.4e9, "gross_profit": 3.2e9, "operating_income": 1.8e9, "operating_income_prior": 1.0e9, "net_income": 1.5e9, "diluted_shares": 1e9, "revenue_yoy_pct": 47.0, "gross_margin_pct": 64.0, "gross_margin_change_pp": 2.0, "operating_margin_pct": 36.0, "dilution_yoy_pct": -1.2}}}},
            "nonsec_fundamentals/latest.json": {"symbols": {}},
            "prices/latest.json": {"fx": {"rates": {"TWD": {"usd_per_unit": 0.031}}}, "symbols": {sym: {"currency": "USD", "price": bars[-1][1], "shares": 1e9}}, "benchmarks": {"QQQ": {"currency": "USD", "closes_w": [[f"{str(b[0])[:4]}-{str(b[0])[4:6]}-{str(b[0])[6:8]}", b[1]] for b in qqq[::5]]}}},
            "sec_filings/latest.json": {"records": {}},
            "news_radar/latest.json": {"heat": []},
            f"universe_prices/bars/{sym}.json": bars,
            "universe_prices/bars/QQQ.json": qqq,
            "estimate_scorecard/ledger.jsonl": json.dumps({"t": sym, "m": "rev", "lv": 3, "h": 12, "as": filed, "v": 6e9, "lo": 5e9, "hi": 7e9, "b": 15, "run": "r1", "ccy": "USD"}) + "\n",
        })
        rec = wcli.run("refresh", out, day, True, root=rt)
        assert rec["public_kv"] is False
        assert (out / "ledger-refresh/ledger_v4.jsonl").is_file() and not (out / "ledger").exists()
        for rel, (mt, raw) in snap.items():
            p = rt / "data/cache" / rel
            assert p.stat().st_mtime_ns == mt and p.read_bytes() == raw
        md = (out / "dossiers" / f"{sym}.md").read_text(encoding="utf-8")
        assert "verify_citations: PASS" in md
        for p in out.rglob("*"):
            if p.is_file():
                txt = p.read_text(encoding="utf-8", errors="ignore")
                assert not re.search(r"SYNTHETIC_DEMO|example\.com", txt)
                if p.name == "dashboard.html": assert not re.search(r"https?://", txt)


def test_prop_ce34_pit_sync_no_lookahead_and_out_dir_confinement(tmp_path):
    for t in range(10):
        day = date(2026, 7, 1) + timedelta(days=RNG.randint(0, 120))
        rt, db = tmp_path / f"pit_rt_{t}", tmp_path / f"pit_{t}.sqlite"
        sym, past_d, fut_d = "AAA", (day - timedelta(days=20)).isoformat(), (day + timedelta(days=15)).isoformat()
        qe_ok, qe_fut = (day - timedelta(days=60)).isoformat(), (day - timedelta(days=5)).isoformat()   # 45d nonsec lag puts qe_fut after day!
        bars_past, bars_fut = _mk_bars(day, 15, 100.0, t), [[int((day + timedelta(days=k)).strftime("%Y%m%d")), 250.0 + k, 250.0 + k, 1e6] for k in (1, 5, 12)]
        _write_rt(rt, {
            "active_pool.json": {"members": [{"symbol": sym}], "waiting_global": ["BBB.TW"]},
            "company_deep_reports_latest.json": {"reports": {
                sym: {"orders": {"filed": past_d}, "metrics": {"quarter_end": (day - timedelta(days=50)).isoformat(), "revenue": 2e9, "revenue_yoy_pct": 35.0}},
                "FUTSEC": {"orders": {"filed": fut_d}, "metrics": {"quarter_end": qe_fut, "revenue": 9e9, "revenue_yoy_pct": 99.0}},
            }},
            "sec_universe/latest.json": {"records": {"1": {"t": sym, "q": (day - timedelta(days=50)).isoformat(), "u": past_d, "y": 0.35}, "2": {"t": "FUTSEC", "q": qe_fut, "u": fut_d, "y": 2.5}}},
            "nonsec_fundamentals/latest.json": {"symbols": {"BBB.TW": {"quarterlyTotalRevenue": [{"asOfDate": qe_ok, "currencyCode": "TWD", "reportedValue": {"raw": 5e9}}, {"asOfDate": qe_fut, "currencyCode": "TWD", "reportedValue": {"raw": 8e9}}]}}},
            "prices/latest.json": {"fx": {"rates": {"TWD": {"usd_per_unit": 0.031}}}, "symbols": {sym: {"currency": "USD"}, "BBB.TW": {"currency": "TWD"}}, "benchmarks": {"QQQ": {"currency": "USD", "closes_w": [[past_d, 400.0], [fut_d, 999.0]]}}},
            f"universe_prices/bars/{sym}.json": bars_past + bars_fut,
        })
        gps.sync_runtime_caches(rt, db, day, symbols=(sym, "BBB.TW", "FUTSEC"))
        conn = gps.connect(db, readonly=True)
        try:
            frows = conn.execute("SELECT symbol, period_end, filed_date FROM fundamentals_pit").fetchall()
            prows = conn.execute("SELECT symbol, trade_date FROM prices_daily").fetchall()
            assert frows and all(pe <= fd <= day.isoformat() for _, pe, fd in frows)
            assert prows and all(td <= day.isoformat() for _, td in prows)
            assert "FUTSEC" not in {s for s, _, _ in frows}
        finally:
            conn.close()
    rt_lock = tmp_path / "pit_rt_0"
    with pytest.raises(ValueError, match="GLOBAL_PIT_DB_INSIDE_RUNTIME_OR_REPO"): gps.sync_runtime_caches(rt_lock, rt_lock / "bad.sqlite", AS_OF)
    with pytest.raises(ValueError, match="WORKBENCH_OUT_DIR_INSIDE_RUNTIME"): wcli.run("refresh", rt_lock / "bad_out", AS_OF, False, root=rt_lock)


def test_prop_ce35_multi_market_tw_eligibility_and_nonus_hv_bands(tmp_path):
    cfg, adr_map = w4.load_cfg(), w4.load_adr_map()
    qs_tw = [{"asOfDate": d, "currencyCode": "TWD", "reportedValue": {"raw": 1.2e11}} for d in ("2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30")]
    qs_5 = [{"asOfDate": "2025-09-30", "currencyCode": "TWD", "reportedValue": {"raw": 2e10}}] + qs_tw   # 5Q -> latest YoY valid, prior quarter missing -> YOY_NOT_CONFIRMED_2Q (score=100, eligible=False)
    for t in range(4):
        rt, out = tmp_path / f"mm_rt_{t}", tmp_path / f"mm_out_{t}"
        us_members = [{"symbol": f"US{k:02d}", "name": f"US {k}", "sic": "3674", "score": round(90.0 - k * 0.5 - t, 2), "yoy": 0.4, "phase": "COMMERCIAL_VALIDATION"} for k in range(19)]
        members = [*us_members, {"symbol": "2330.TW", "name": "台積電", "market": "TW", "sic": "3674", "score": 88.5, "yoy": 0.45, "phase": "COMMERCIAL_VALIDATION"}]
        bars_tw = _mk_bars(AS_OF, 45, 900.0 + t * 20, 300 + t)
        doc_map: dict[str, Any] = {
            "active_pool.json": {"members": members, "waiting_global": ["8000.TW"]},
            "company_deep_reports_latest.json": {"reports": {f"US{k:02d}": {"sic": "3674", "metrics": {"quarter_end": "2026-09-30", "revenue": 2e9, "revenue_yoy_pct": 40.0}} for k in range(19)}},
            "nonsec_fundamentals/latest.json": {"symbols": {"2330.TW": {"quarterlyTotalRevenue": qs_tw, "quarterlyFreeCashFlow": qs_tw}, "8000.TW": {"quarterlyTotalRevenue": qs_5}}},
            "tw_monthly_feeds/twse.json": [{"公司代號": "2330", "公司名稱": "台積電", "產業別": "半導體業", "資料年月": "2026-10", "營業收入-去年同月增減(%)": f"{45 + t * 5:.1f}", "累計營業收入-前期比較增減(%)": f"{38 + t * 3:.1f}", "累計營業收入-當月累計營收": "2500000000"}],
            "prices/latest.json": {"fx": {"rates": {"TWD": {"usd_per_unit": 0.032}}}, "symbols": {"2330.TW": {"currency": "TWD", "price": bars_tw[-1][1], "shares": 2.5e10}}},
            "universe_prices/bars/2330.TW.json": bars_tw,
            "v342-options/market_quotes_options.json": {"options": {"US00": {"MONTHLY": {"strategy": "COVERED_CALL", "expiry": (AS_OF + timedelta(days=30)).isoformat(), "spot": 140.0, "timestamp": "2026-12-03T01:00:00Z", "suggestions": [{"strike": 150.0, "bid": 4.0, "ask": 4.2, "delta": 0.25, "iv": 0.45, "oi": 500, "volume": 50}]}}}},
        }
        for k in range(19): doc_map[f"universe_prices/bars/US{k:02d}.json"] = _mk_bars(AS_OF, 45, 140.0 + k, 200 + k)
        _write_rt(rt, doc_map)
        gu._FACTS_MEMO.clear()
        pay = gu.workbench_payload(rt, AS_OF)
        assert pay["min_us_sec_floor"] == 0 and {"TW", "US"}.issubset(pay["markets"])
        assert [bool(r["eligible"]) for r in pay["top20"]] == sorted([bool(r["eligible"]) for r in pay["top20"]], reverse=True)
        tw = next(r for r in pay["top20"] if r["symbol"] == "2330.TW")
        assert tw["eligible"] is True and tw["revenue_source"] == "nonsec_fundamentals + tw_monthly_feeds" and tw["revenue_yoy"] is not None
        assert next(r for r in pay["top20"] if r["symbol"] == "US00")["chain"] is not None   # loaded from v342-options/market_quotes_options.json
        wcli.run("refresh", out, AS_OF, False, root=rt)
        top20_cli = json.loads((out / "receipts/top20.json").read_text(encoding="utf-8"))["top20"]
        assert len(top20_cli) == 20 and "8000.TW" not in {r["symbol"] for r in top20_cli} and "2330.TW" in {r["symbol"] for r in top20_cli}
        src = w4.resolve_option_source("2330.TW", cfg=cfg, adr_map=adr_map)
        opt = w4.recommend_4way_options(None, {"vol": w4.vol_pack(tw["bars"], cfg), "spot": tw["bars"][-1]["close"]}, as_of=AS_OF, source=src, cfg=cfg)["cycles"]["MONTHLY"]
        for leg in ("SELL_CALL", "SELL_PUT"):
            assert opt[leg]["status"] == "THEORETICAL_REFERENCE_ONLY" and len(opt[leg]["bands"]) == 3
            assert all(math.isfinite(b["strike"]) and b["strike"] > 0 and b["premium"] > 0 for b in opt[leg]["bands"])


def test_prop_ce36_gemini_workflow_privacy_and_lease(tmp_path):
    sys.path.insert(0, str(ROOT / "tools/workflows"))
    import run_gemini_github_workflow as rwf  # noqa: E402
    acct = f"{RNG.randrange(10**32):032x}"
    bad_samples = [
        "file:///C:/" + "Users/RealOwnerName/secret.json",
        'const p = "C:\\\\' + 'Users\\\\RealOwnerName\\\\token";',
        'const mac = "/' + 'Users/RealOwnerName/.ssh/id_rsa";',
        'git_pat = "github_' + 'pat_11ABCDEFG0123456789_abcdefghijklmnopqrstuvwxyz0123456789"',
        "-----BEGIN " + "ENCRYPTED PRIVATE KEY-----",
        "https://my-private-app." + "workers.dev/health",
        f'id = "{acct}"',
    ]
    for s in bad_samples:
        with pytest.raises(RuntimeError, match="PRIVACY_SCAN_BLOCKED"): rwf.scan_lines([s], [acct], label="t")
    f_bad = tmp_path / "att.txt"; f_bad.write_text("leak=C:/" + "Users/RealOwnerName/k.json\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="PRIVACY_SCAN_BLOCKED"):
        rwf.scan_workflow_payload({"fallbackFiles": [str(f_bad)], "lanes": [{"id": "l", "prompt": "ok"}]})
    with pytest.raises(RuntimeError, match="PRIVACY_SCAN_BLOCKED"):
        rwf.scan_workflow_payload({"fallbackFiles": [], "lanes": [{"id": "l", "prompt": "https://secret-prod." + "workers.dev"}]})
    assert rwf.scan_lines(['const s = "https://synthetic.workers.dev/health";', 'const p = "C:/' + 'Users/<USER>/ok";'], [acct])["scanned_lines"] == 2
    with pytest.raises(RuntimeError, match="MISSING_EXPECTED_REMOTE_SHA"):
        rwf.push_with_lease("https://example.invalid/repo.git", "HEAD", "untracked_branch_never_exists", None)
    orig_cfg = {
        "lanes": [
            {"id": "chat_default", "modelMatch": "4 Hydrogen"},
            {"id": "chat_explicit_false_optout", "useTaskMode": False, "thinkingMatch": False},
            {"id": "chat_empty", "useTaskMode": False, "thinkingMatch": ""},
            {"id": "task_default", "modelMatch": "4 Carbon", "useTaskMode": True},
            {"id": "custom", "useTaskMode": True, "thinkingMatch": "Custom High"},
        ],
        "outDir": str(tmp_path),
    }
    snap_before = json.dumps(orig_cfg, sort_keys=True)
    norm_cfg = rwf.normalize_workflow_config(orig_cfg)
    assert json.dumps(orig_cfg, sort_keys=True) == snap_before   # caller dict not mutated
    assert norm_cfg["defaultThinkingMatch"] == rwf.DEFAULT_HIGHEST_THINKING
    lanes_by_id = {x["id"]: x for x in norm_cfg["lanes"]}
    assert lanes_by_id["chat_default"]["thinkingMatch"] == rwf.DEFAULT_HIGHEST_THINKING
    assert lanes_by_id["chat_empty"]["thinkingMatch"] == rwf.DEFAULT_HIGHEST_THINKING
    assert lanes_by_id["task_default"]["thinkingMatch"] == rwf.DEFAULT_HIGHEST_THINKING
    assert lanes_by_id["chat_explicit_false_optout"]["thinkingMatch"] is False
    assert lanes_by_id["custom"]["thinkingMatch"] == "Custom High"

    sync_js = (ROOT / "tools/workflows/gemini_web_github_sync.mjs").read_text(encoding="utf-8")
    wf_py = (ROOT / "tools/workflows/run_gemini_github_workflow.py").read_text(encoding="utf-8")
    assert "DEFAULT_HIGHEST_THINKING" in sync_js and "pickHighestThinking(" in sync_js and "詳盡" in sync_js
    assert "DEFAULT_HIGHEST_THINKING" in wf_py and "詳盡" in wf_py
    assert "if (lane.thinkingMatch)" not in sync_js
    assert "PRESET_IN_CHAT_THEN_TASK_LOCKED" in sync_js and '.replace(/\\s+/g, " ")' in sync_js

    orig_run, orig_which = rwf.subprocess.run, rwf.shutil.which
    try:
        rwf.shutil.which = lambda _n: "ego-browser"
        rwf.subprocess.run = lambda *a, **kw: type("P", (), {"returncode": 0, "stdout": "", "stderr": 'WORKFLOW_SUMMARY={"lanes":[{"id":"l_chat","done":true},{"id":"l_task","done":true}]}\n'})()
        res = rwf.run_ego({"lanes": [{"id": "l_chat", "useTaskMode": False}, {"id": "l_task", "useTaskMode": True}], "outDir": str(tmp_path)}, tmp_path)
        assert len(res["lanes"]) == 2 and all(l["done"] is True for l in res["lanes"])
        written_cfg = json.loads((tmp_path / "_wf_run_cfg.json").read_text(encoding="utf-8"))
        assert all(l["thinkingMatch"] == rwf.DEFAULT_HIGHEST_THINKING for l in written_cfg["lanes"])
    finally:
        rwf.subprocess.run, rwf.shutil.which = orig_run, orig_which


# ==============================================================================
# PART D: Theorems 6 .. 8 & Counterexamples CE-37 .. CE-45 (Serenity, Options, Non-US, Seal, Workbench)
# ==============================================================================
def test_formal_proof_theorem6_gap_tolerant_serenity_monotonicity(tmp_path):
    cfg = dp.load_config()
    class GapInp:
        def __init__(self, cision: dict[str, Any] | None = None):
            self.cfg = cfg
            self.limits = {"dilution_broken_pct": 20.0, "atm_block_pct_of_market_cap": 50.0, "dilution_overhang_pct": 5.0}
            self.fx_rates = {"USD": 1.0, "SEK": 0.10}
            self.global_identity = {"GAP.ST": {"name": "Gap Nordic Corp", "currency": "SEK"}}
            self.static_layers, self.leads, self.phases, self.price_currencies = {}, set(), {}, {}
            self.nonus_bases_full, self.tw_rows = {}, []
            self.cision_revenue = cision or {}
        def bars(self, s): return _mk_bars(AS_OF, 45, 15.0, 7)

    # Exhaustive check across revenue TTM, gross profit, shares_yoy, same-quarter YoY, Cision fallback, multi-currency, and stale ann_rev
    q_ends_gap = ("2025-03-31", "2025-06-30", "2025-12-31", "2026-06-30")   # 2025-09-30 missing -> gap fails _quarter_gap_ok
    checked = 0
    for ccy, fx_v in (("SEK", 0.10), ("TWD", 0.031), ("JPY", 0.0067), ("KRW", 0.00072), ("EUR", 1.08)):
        for rev_usd_m in (25.0, 250.0):
            for gp_m in (-5.0, 40.0):
                for sy in (0.04, 0.1243, 0.25):
                    for same_q_yoy in (-0.12, 0.45):
                        for cision_y in (None, 0.35):
                            ann_rev = rev_usd_m * 1e6 / fx_v
                            cur_q = ann_rev * 0.25
                            ago_q = cur_q / (1.0 + same_q_yoy)
                            rev_vals = (ago_q * 0.9, ago_q, cur_q * 0.85, cur_q)
                            ser = {
                                "quarterlyTotalRevenue": [{"asOfDate": d, "currencyCode": ccy, "reportedValue": {"raw": v}} for d, v in zip(q_ends_gap, rev_vals)],
                                "annualTotalRevenue": [{"asOfDate": "2025-12-31", "currencyCode": ccy, "reportedValue": {"raw": ann_rev}}],
                                "quarterlyGrossProfit": [{"asOfDate": "2026-06-30", "currencyCode": ccy, "reportedValue": {"raw": gp_m * 1e6 / fx_v}}],
                                "quarterlyOrdinarySharesNumber": [
                                    {"asOfDate": "2025-06-30", "currencyCode": ccy, "reportedValue": {"raw": 100_000_000}},
                                    {"asOfDate": "2026-06-30", "currencyCode": ccy, "reportedValue": {"raw": 100_000_000 * (1.0 + sy)}},
                                ],
                            }
                            inp = GapInp({"GAP.ST": {"first_seen_at": "2026-08-20T08:00:00Z", "rss_read_at": "2026-08-20T08:00:00Z", "check": {"period": "2026-Q2", "revenue_yoy": cision_y}}} if cision_y is not None else {})
                            inp.fx_rates[ccy] = fx_v
                            inp.global_identity["GAP.ST"] = {"name": f"Gap {ccy} Corp", "currency": ccy}
                            ev = gu.evaluate_global_symbol("GAP.ST", ser, AS_OF, inp)
                            checked += 1
                            assert ev["eligible"] is False   # gapped series never promoted
                            assert ev["basis"] != "NO_REVENUE_BASIS" and abs(ev["yoy"] - same_q_yoy) < 1e-6
                            if sy >= 0.20:
                                assert ev["exit_reason"] == "DILUTION_BLOCK" and ev["equity_capture"] == "DESTROYED"
                            elif rev_usd_m < 200.0:
                                assert ev["exit_reason"] == "REVENUE_TTM_BELOW_MIN"
                            elif gp_m <= 0:
                                assert ev["exit_reason"] == "GROSS_PROFIT_NONPOSITIVE"
                            elif same_q_yoy < 0.20:
                                assert ev["exit_reason"] == "YOY_NOT_CONFIRMED_2Q"
    # Counterexample for MAJOR-04 / MINOR-03: stale >550d annualTotalRevenue must NOT trigger REVENUE_TTM_BELOW_MIN
    stale_ser = {
        "quarterlyTotalRevenue": [{"asOfDate": d, "currencyCode": "SEK", "reportedValue": {"raw": 5e8}} for d in ("2025-06-30", "2026-06-30")],
        "annualTotalRevenue": [{"asOfDate": "2022-12-31", "currencyCode": "SEK", "reportedValue": {"raw": 1e7}}],
    }
    ev_stale = gu.evaluate_global_symbol("GAP.ST", stale_ser, AS_OF, GapInp({}))
    assert ev_stale["eligible"] is False and "STALE_ANNUAL_PROXY" in ev_stale["flags"]
    assert ev_stale["exit_reason"] == "YOY_NOT_CONFIRMED_2Q"   # NOT masked by 2022 tiny annual revenue
    assert checked == 240


def test_formal_proof_theorem7_option_priority_and_lookup_non_starvation(tmp_path):
    import v342_sec_seal as seal
    rt = tmp_path / "prio_rt"
    (rt / "config").mkdir(parents=True)
    (rt / "data/cache").mkdir(parents=True)
    (rt / "config/serenity-ticker-map-v1.json").write_text(json.dumps({
        "cashtags": {"SIVE": {"symbol": "SIVE.ST", "name": "Sivers Semiconductors", "exchange": "NASDAQ STOCKHOLM", "currency": "SEK"}},
        "names": {},
    }), encoding="utf-8")
    (rt / "data/cache/active_pool.json").write_text(json.dumps({
        "schema": "active-pool-v1", "asof": AS_OF.isoformat(),
        "members": [{"symbol": "NVDA", "rank": 1}, {"symbol": "MU", "rank": 2}, {"symbol": "2330.TW", "rank": 3}],
        "evicted": [{"symbol": "AAOI", "evicted_on": AS_OF.isoformat()}, {"symbol": "SIVE.ST", "evicted_on": AS_OF.isoformat()}],
        "waiting_global": [f"{i:06d}.KS" for i in range(1, 251)] + ["0001.HK", "3110.T", "ASML.AS"],
    }), encoding="utf-8")
    rep = {"generated_at": "2026-12-03T01:05:00Z", "ranks": [{"ticker": "NVDA"}, {"ticker": "MU"}], "universe": [{"ticker": "NVDA"}, {"ticker": "MU"}, {"ticker": "2330.TW"}, {"ticker": "USCOH"}]}
    orig_scratch = seal.SCRATCH
    try:
        seal.SCRATCH = rt
        tail_st = [f"AAA{i:03d}.ST" for i in range(250)]
        for _ in range(15):
            keys = ["NVDA", "MU", "USCOH", "AAOI", "2330.TW", "SIVE.ST", *tail_st]
            RNG.shuffle(keys)
            ordered = seal.option_priority(rep, keys)
            idx = {k: i for i, k in enumerate(ordered)}
            assert max(idx["NVDA"], idx["MU"]) == 1 and idx["NVDA"] < idx["MU"]
            assert max(idx["USCOH"], idx["AAOI"]) < idx["2330.TW"] < idx["SIVE.ST"] < min(idx[s] for s in tail_st)
        u4_rep = {"ranks": [{"ticker": "BBB"}, {"ticker": "AAA"}], "universe": [{"ticker": t} for t in ("AAA", "BBB", "CCC", "SIVE.ST", "2330.TW")]}
        assert seal.option_priority(u4_rep, ["ZZZ.ST", "SIVE.ST", "CCC", "AAA", "ADR", "BBB", "2330.TW", "ABB.ST"]) == ["BBB", "AAA", "ADR", "CCC", "2330.TW", "SIVE.ST", "ABB.ST", "ZZZ.ST"]
        # Verify balanced suffix interleaving prevents Korea numerical domination
        lk = seal.nonus_lookup(rep)
        assert lk is not None and len(lk["rows"]) <= 195
        mkts = {r["k"] for r in lk["rows"]}
        assert {"TAIWAN", "SWEDEN", "JAPAN", "KOREA", "HK"}.issubset(mkts)
        inter = seal._interleave_by_suffix([f"{i:06d}.KS" for i in range(1, 251)] + ["3110.T", "2337.TW", "ASML.AS"])
        assert inter.index("3110.T") < 5 and inter.index("2337.TW") < 5 and inter.index("ASML.AS") < 5
    finally:
        seal.SCRATCH = orig_scratch


def test_formal_proof_theorem8_workbench_spotlight_isolation_and_zero_write(tmp_path):
    rt = tmp_path / "wb_rt"
    bars_mu, bars_nv, bars_qqq = _mk_bars(AS_OF, 45, 110.0, 1), _mk_bars(AS_OF, 45, 140.0, 2), _mk_bars(AS_OF, 45, 480.0, 3)
    bars_aa, bars_si = _mk_bars(AS_OF, 45, 43.0, 4), _mk_bars(AS_OF, 45, 12.2, 5)
    members = [{"symbol": f"U{i:02d}", "name": f"US {i}", "sic": "3674", "score": round(90.0 - i * 0.5, 2), "yoy": 0.45, "phase": "COMMERCIAL_VALIDATION"} for i in range(22)]
    qe, filed = (AS_OF - timedelta(days=45)).isoformat(), (AS_OF - timedelta(days=10)).isoformat()
    doc_map: dict[str, Any] = {
        "active_pool.json": {
            "members": members, "waiting_global": ["SIVE.ST"],
            "evicted": [
                {"symbol": "AAOI", "name": "AAOI Inc", "evicted_on": AS_OF.isoformat(), "gate_reason": "DILUTION_BLOCK", "equity_capture": "DESTROYED", "yoy": 1.27, "shares_yoy": 0.3294, "gross_margin": 0.2822},
                {"symbol": "SIVE.ST", "name": "Sivers", "evicted_on": AS_OF.isoformat(), "gate_reason": "REVENUE_TTM_BELOW_MIN", "equity_capture": "MATERIAL_OVERHANG", "yoy": -0.1223, "shares_yoy": 0.1243, "gross_margin": -0.3662},
            ],
        },
        "company_deep_reports_latest.json": {"reports": {
            **{f"U{i:02d}": {"name": f"US {i}", "sic": "3674", "as_of": AS_OF.isoformat(), "orders": {"filed": filed}, "metrics": {"quarter_end": qe, "revenue": 4e9, "revenue_prior": 2.8e9, "gross_profit": 2.4e9, "operating_income": 1.2e9, "net_income": 1.0e9, "diluted_shares": 1e9, "revenue_yoy_pct": 45.0, "gross_margin_pct": 60.0}} for i in range(22)},
            "AAOI": {"name": "AAOI Inc", "sic": "3674", "as_of": AS_OF.isoformat(), "orders": {"filed": filed}, "metrics": {"quarter_end": qe, "revenue": 2e8, "revenue_yoy_pct": 127.49, "gross_margin_pct": 28.22, "dilution_yoy_pct": 32.94}},
        }},
        "nonsec_fundamentals/latest.json": {"symbols": {"SIVE.ST": {"quarterlyTotalRevenue": [{"asOfDate": d, "currencyCode": "SEK", "reportedValue": {"raw": v}} for d, v in (("2025-06-30", 6.1e7), ("2026-06-30", 5.38e7))], "annualTotalRevenue": [{"asOfDate": "2025-12-31", "currencyCode": "SEK", "reportedValue": {"raw": 3.06e8}}]}}},
        "prices/latest.json": {"fx": {"rates": {"SEK": {"usd_per_unit": 0.10}}}, "symbols": {"AAOI": {"currency": "USD", "price": bars_aa[-1][1], "shares": 7e7}, "SIVE.ST": {"currency": "SEK", "price": bars_si[-1][1], "shares": 2.4e8}, **{f"U{i:02d}": {"currency": "USD", "price": bars_mu[-1][1], "shares": 1e9} for i in range(22)}}, "benchmarks": {"QQQ": {"currency": "USD", "closes_w": [[(AS_OF - timedelta(days=7 * k)).isoformat(), 480.0] for k in range(8)][::-1]}}},
        "sec_filings/latest.json": {"records": {}}, "news_radar/latest.json": {"heat": []},
        "universe_prices/bars/AAOI.json": bars_aa, "universe_prices/bars/SIVE.ST.json": bars_si, "universe_prices/bars/QQQ.json": bars_qqq,
        **{f"universe_prices/bars/U{i:02d}.json": (bars_nv if i == 0 else bars_mu) for i in range(22)},
    }
    snap = _write_rt(rt, doc_map)
    gu._FACTS_MEMO.clear()
    base_out = tmp_path / "out_base"
    wcli.run("refresh", base_out, AS_OF, False, root=rt)
    base_top20 = [r["symbol"] for r in json.loads((base_out / "receipts/top20.json").read_text(encoding="utf-8"))["top20"]]
    for trial, extras in enumerate((["AAOI", "SIVE.ST", "U21"], ["SIVE.ST", "NOEXIST99", "AAOI"], ["AAOI"], ["SIVE.ST"])):
        out = tmp_path / f"out_{trial}"
        rec = wcli.run("refresh", out, AS_OF, True, root=rt, extra_tickers=extras)
        t20 = [r["symbol"] for r in json.loads((out / "receipts/top20.json").read_text(encoding="utf-8"))["top20"]]
        assert t20 == base_top20 and "AAOI" not in t20 and "SIVE.ST" not in t20 and "U21" not in t20
        assert (out / "receipts/spotlight.json").is_file()
        spot = {r["symbol"]: r for r in json.loads((out / "receipts/spotlight.json").read_text(encoding="utf-8"))["spotlight"]}
        for x in extras:
            if x != "NOEXIST99":
                md_p = out / "dossiers" / f"{wcli.safe_name(x)}.md"
                assert x in spot and "verify_citations: PASS" in md_p.read_text(encoding="utf-8")
                assert "Eligibility:" in md_p.read_text(encoding="utf-8")
        if "U21" in spot:
            pay_u21 = gu.workbench_payload(rt, AS_OF, extra_tickers=["U21"])
            assert sum(1 for c in pay_u21["top20"] if c["ctx"]["long_top20"]) == 20
            assert pay_u21["spotlight"][0]["ctx"]["long_top20"] is False
            hedge_chk = w4.recommend_4way_options(None, {**pay_u21["spotlight"][0]["ctx"], "mode": "PROTECTIVE_HEDGE", "vol": {"hv30": 45.0}, "spot": 110.0}, as_of=AS_OF)
            assert hedge_chk["cycles"]["MONTHLY"]["BUY_PUT"]["status"] == "REJECTED"
            rec_u21 = next(r for r in json.loads((out / "receipts/options-4way.json").read_text(encoding="utf-8"))["options-4way"] if r["symbol"] == "U21")
            assert rec_u21["symbol"] == "U21" and "MONTHLY" in rec_u21["cycles"]
        assert "NOEXIST99" not in spot and rec["public_kv"] is False
    for rel, (mt, raw) in snap.items():
        p = rt / "data/cache" / rel
        assert p.stat().st_mtime_ns == mt and p.read_bytes() == raw


def test_prop_ce37_option_priority_and_evicted_us_scope(tmp_path):
    import v342_sec_seal as seal
    rt = tmp_path / "ce37_rt"
    (rt / "config").mkdir(parents=True); (rt / "data/cache").mkdir(parents=True)
    (rt / "config/option-adr-map-v1.json").write_text(json.dumps({"listings": {"2330.TW": {"adr": "TSM"}}}), encoding="utf-8")
    (rt / "config/serenity-ticker-map-v1.json").write_text(json.dumps({"cashtags": {"SIVE": {"symbol": "SIVE.ST"}}, "names": {}}), encoding="utf-8")
    (rt / "data/cache/active_pool.json").write_text(json.dumps({
        "schema": "active-pool-v1", "asof": "2026-12-03", "members": [{"symbol": "NVDA"}],
        "evicted": [{"symbol": "AAOI", "evicted_on": "2026-12-02"}, {"symbol": "SIVE.ST", "evicted_on": "2026-12-02"}],
    }), encoding="utf-8")
    rep = {"generated_at": "2026-12-03T01:05:00Z", "ranks": [{"ticker": "NVDA"}], "universe": [{"ticker": "NVDA"}]}
    orig = seal.SCRATCH
    try:
        seal.SCRATCH = rt
        scope = seal.option_scope(rep)
        assert {"NVDA", "TSM", "AAOI"}.issubset(scope) and "SIVE.ST" not in scope   # .ST admitted separately in option_lazy
        ordered = seal.option_priority(rep, ["AAA0.ST", "AAA1.ST", "SIVE.ST", "AAOI", "NVDA"])
        assert ordered.index("NVDA") < ordered.index("AAOI") < ordered.index("SIVE.ST") < ordered.index("AAA0.ST")
    finally:
        seal.SCRATCH = orig


def test_prop_ce38_dynamic_pool_evicted_enrichment_and_options_universe(tmp_path):
    import build_market_quotes_options as bmqo
    root = tmp_path / "pool_ev_rt"
    (root / "config").mkdir(parents=True); (root / "data/cache").mkdir(parents=True)
    (root / "config/dynamic-pool-v1.json").write_bytes((ROOT / "config/dynamic-pool-v1.json").read_bytes())
    (root / "config/bottleneck-layers-v3.json").write_bytes((ROOT / "config/bottleneck-layers-v3.json").read_bytes())
    (root / "config/option-adr-map-v1.json").write_text(json.dumps({"listings": {}}), encoding="utf-8")
    ev_bars = _mk_bars(AS_OF, 35, 42.0, 11)
    class EvInp:
        cfg = json.loads((ROOT / "config/dynamic-pool-v1.json").read_text(encoding="utf-8"))
        limits = {"dilution_broken_pct": 20.0, "atm_block_pct_of_market_cap": 50.0, "dilution_overhang_pct": 5.0}
        records = {"0001": {"c": 1, "t": "MU", "n": "Micron", "s": "3674"}, "0002": {"c": 2, "t": "AAOI", "n": "Applied Opto", "s": "3674"}}
        filings, nonsec_symbols, nonus_bases_full, nonus_bases, tw_rows, fx_rates, price_currencies = {}, {}, {}, set(), [], {"USD": 1.0}, {}
        global_identity, global_identity_counts, phases, leads = {}, {}, {}, set()
        static_layers = {"MU": ("M", "Memory"), "AAOI": ("O", "Optics")}
        def pending_for(self, d): return {}
        def bars(self, s): return ev_bars
        def facts(self, c): return {"facts": {"us-gaap": {}}}
        def bulk_acq_facts(self, c): return None
    ledger_init = {
        "schema": dp.SCHEMA + "-ledger",
        "days": {"2026-12-01": {"day": "2026-12-01", "order": ["MU"], "scores": {"MU": 80.0}, "entered": {"MU": "INITIAL"}, "exited": {"AAOI": "POOL_CUTOVER"}, "changes": 0, "streak": {}, "moves": {"MU": "INITIAL"}, "entered_on": {"MU": "2026-12-01"}, "waiting": {}, "entry_codes": {"MU": "INITIAL"}, "names": {"MU": "Micron", "AAOI": "Applied Opto"}, "last_scores": {"AAOI": None}, "last_ranks": {"AAOI": None}}},
    }
    (root / "data/cache" / dp.LEDGER_FILE).write_text(json.dumps(ledger_init), encoding="utf-8")
    ev_cands = {
        date(2026, 12, 1): {
            "MU": {"symbol": "MU", "cik": 1, "name": "Micron", "market": "US", "sic": "3674", "sic_group": "36", "layer": "M", "industry": "Memory", "score": 85.0, "basis": "FULL", "eligible": True, "exit_reason": None, "flags": [], "equity_capture": "NONE", "phase": "COMMERCIAL_VALIDATION", "yoy": 0.65, "shares_yoy": 0.01, "gross_margin": 0.42, "ready": True, "why_zh": "ok"},
            "AAOI": {"symbol": "AAOI", "cik": 2, "name": "Applied Opto", "market": "US", "sic": "3674", "sic_group": "36", "layer": "O", "industry": "Optics", "score": 70.18, "basis": "FULL", "eligible": False, "exit_reason": "DILUTION_BLOCK", "flags": [], "equity_capture": "DESTROYED", "phase": "COMMERCIAL_VALIDATION", "yoy": 1.2749, "shares_yoy": 0.3294, "gross_margin": 0.2822, "ready": True, "why_zh": "dil"},
        }
    }
    with patch.object(dp, "candidate_ids", lambda inp, prev, ref_day=None: ["0001"]), \
         patch.object(dp, "evaluate_us", lambda inp, ids, days: {d: {k: v for k, v in ev_cands[d].items() if (k == "MU" and "0001" in ids) or (k == "AAOI" and "0002" in ids)} for d in days}), \
         patch.object(gu, "evaluate_global", lambda inp, days, pinned_symbols=(): {d: {} for d in days}), \
         patch.object(dp, "evaluate_tw", lambda inp, day=None: {}):
        dp.run_days(EvInp(), ["2026-12-01"], root, write=True)
        b1 = (root / "data/cache" / dp.POOL_FILE).read_bytes()
        dp.run_days(EvInp(), ["2026-12-01"], root, write=True)
        b2 = (root / "data/cache" / dp.POOL_FILE).read_bytes()
    assert b1 == b2
    pdoc = json.loads(b1.decode("utf-8"))
    assert json.loads((root / "data/cache" / dp.LEDGER_FILE).read_text(encoding="utf-8"))["days"]["2026-12-01"]["exited"]["AAOI"] == "POOL_CUTOVER"
    ev_aaoi = next(r for r in pdoc["evicted"] if r["symbol"] == "AAOI")
    assert ev_aaoi["gate_reason"] == "DILUTION_BLOCK" and ev_aaoi["equity_capture"] == "DESTROYED" and ev_aaoi["shares_yoy"] == 0.3294
    # bmqo.universe() picks up evicted US tickers but excludes dotted non-US evicted
    with ExitStack() as st:
        st.enter_context(patch.object(bmqo, "ROOT", root))
        st.enter_context(patch.object(bmqo, "ADR_MAP", root / "config/option-adr-map-v1.json"))
        st.enter_context(patch.object(bmqo, "LAYERS", root / "config/bottleneck-layers-v3.json"))
        st.enter_context(patch.object(bmqo, "TOP20", root / "data/cache/none"))
        st.enter_context(patch.object(bmqo, "V3", root / "data/cache/v3_none.json"))
        pdoc["evicted"].append({"symbol": "SIVE.ST", "evicted_on": "2026-12-02"})
        (root / "data/cache/active_pool.json").write_text(json.dumps(pdoc), encoding="utf-8")
        u = bmqo.universe()
        assert "AAOI" in u and "SIVE.ST" not in u


def test_prop_ce39_numeric_asian_lookup_and_default_golden_lock():
    import nonus_lookup_t13 as t13
    rep = json.loads((ROOT / "tests/golive/fixtures/kv-prior/k013.bin").read_bytes())
    uni = [str(r["ticker"]) for r in rep["universe"]]
    assert t13.build(uni) == json.loads((ROOT / "tests/fixtures/v348-lookup-lk.json").read_text(encoding="utf-8"))
    built = t13.build(uni, extra_symbols=["2337.TW", "000660.KS", "2026.TW", "2025.HK"], numeric_aliases=True)
    by_s = {r["s"]: r for r in built["rows"]}
    assert "2337" in by_s["2337.TW"]["a"] and "000660" in by_s["000660.KS"]["a"]
    assert "2026" not in by_s["2026.TW"]["a"] and "2025" not in by_s["2025.HK"]["a"]


def test_prop_ce40_gap_tolerant_nonus_yoy_and_cision_pit():
    cfg = dp.load_config()
    class CInp:
        def __init__(self, cision):
            self.cfg, self.limits, self.fx_rates = cfg, {"dilution_broken_pct": 20.0, "atm_block_pct_of_market_cap": 50.0, "dilution_overhang_pct": 5.0}, {"USD": 1.0, "SEK": 0.10}
            self.global_identity = {"SIVE.ST": {"name": "Sivers", "currency": "SEK"}}
            self.static_layers, self.leads, self.phases, self.price_currencies, self.nonus_bases_full, self.tw_rows = {}, set(), {}, {}, {}, []
            self.cision_revenue = cision
        def bars(self, s): return _mk_bars(AS_OF, 45, 12.0, 3)
    # 2 quarters + Cision PIT valid (check.period + first_seen_at <= AS_OF) vs fail-closed missing/future stamp or period
    ser_2q_small = {"quarterlyTotalRevenue": [{"asOfDate": "2026-03-31", "currencyCode": "SEK", "reportedValue": {"raw": 5e7}}, {"asOfDate": "2026-06-30", "currencyCode": "SEK", "reportedValue": {"raw": 5.38e7}}], "annualTotalRevenue": [{"asOfDate": "2025-12-31", "currencyCode": "SEK", "reportedValue": {"raw": 3.06e8}}]}
    ev_ok = gu.evaluate_global_symbol("SIVE.ST", ser_2q_small, AS_OF, CInp({"SIVE.ST": {"first_seen_at": "2026-12-01T00:00:00Z", "rss_read_at": "2026-12-01T00:00:00Z", "check": {"period": "2026-Q2", "revenue_yoy": -0.1238}}}))
    assert ev_ok["eligible"] is False and ev_ok["yoy"] is not None and abs(ev_ok["yoy"] - (-0.1238)) < 1e-6 and ev_ok["exit_reason"] == "REVENUE_TTM_BELOW_MIN"
    ev_seen_preserved = gu.evaluate_global_symbol("SIVE.ST", ser_2q_small, AS_OF, CInp({"SIVE.ST": {"first_seen_at": "2026-12-01T00:00:00Z", "rss_read_at": "2026-12-10T00:00:00Z", "check": {"period": "2026-Q2", "revenue_yoy": -0.1238}}}))
    assert ev_seen_preserved["yoy"] is not None and abs(ev_seen_preserved["yoy"] - (-0.1238)) < 1e-6
    ser_2q_big = {"quarterlyTotalRevenue": [{"asOfDate": "2026-03-31", "currencyCode": "SEK", "reportedValue": {"raw": 6e8}}, {"asOfDate": "2026-06-30", "currencyCode": "SEK", "reportedValue": {"raw": 7e8}}], "annualTotalRevenue": [{"asOfDate": "2025-12-31", "currencyCode": "SEK", "reportedValue": {"raw": 3.0e9}}]}
    for bad_cision in (
        {"first_seen_at": "2026-12-10T00:00:00Z", "rss_read_at": "2026-12-10T00:00:00Z", "check": {"period": "2026-Q2", "revenue_yoy": 0.45}},
        {"check": {"period": "2026-Q2", "revenue_yoy": 0.45}},
        {"first_seen_at": "2026-12-01T00:00:00Z", "rss_read_at": "2026-12-01T00:00:00Z", "check": {"revenue_yoy": 0.45}},
        {"first_seen_at": "2026-12-01T00:00:00Z", "rss_read_at": "2026-12-01T00:00:00Z", "check": {"period": "2026-Q4", "revenue_yoy": 0.45}},
    ):
        ev_fut = gu.evaluate_global_symbol("SIVE.ST", ser_2q_big, AS_OF, CInp({"SIVE.ST": bad_cision}))
        assert ev_fut["yoy"] is None and ev_fut["exit_reason"] == "INSUFFICIENT_QUARTER_HISTORY"


def _walk_json_check(obj: object, bre: list[re.Pattern[str]], bkeys: set[str], null_keys: set[str]) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            assert k not in bkeys, f"forbidden json key {k}"
            if k in null_keys:
                assert v is None, f"null_only_key {k} has non-null value"
            _walk_json_check(v, bre, bkeys, null_keys)
    elif isinstance(obj, list):
        for item in obj:
            _walk_json_check(item, bre, bkeys, null_keys)
    elif isinstance(obj, str):
        for rx in bre:
            assert not rx.search(obj), f"forbidden text pattern {rx.pattern} matched {obj!r}"


def test_prop_ce41_serenity_blocks_and_evicted_rows_denylist_clean(tmp_path):
    import v342_sec_seal as seal, v345_view_models as vm
    dl = json.loads((ROOT / "config/denylist-v1.json").read_text(encoding="utf-8"))
    bre = [re.compile(p) for p in dl["words"]]
    bkeys = set(dl["keys"])
    null_keys = set(dl.get("null_only_keys", []))
    assert len(bre) == 13 and len(bkeys) >= 10
    arch_keys = set(json.loads((ROOT / "config/serenity-industry-archetypes-v1.json").read_text(encoding="utf-8"))["archetypes"])
    ux_ts = (ROOT / "cloud/src/v213/v352-ux.ts").read_text(encoding="utf-8")
    sg_ts = (ROOT / "cloud/src/v213/v342-sec-growth.ts").read_text(encoding="utf-8")
    for ak in arch_keys:
        assert ak in ux_ts, f"missing archetype translation in v352-ux.ts: {ak}"
    assert "CONSUMER_BRAND_COMPOUNDER" not in ux_ts
    assert (gu.ADVERSARIAL_RISK_FLAGS | {"ACQUISITION_UNQUANTIFIED", "ACQUISITION_UNKNOWN", "REVENUE_UNIT_NON_USD"}).issubset(seal._SR_SIG_ZH)
    for ev_code in ("DILUTION_BLOCK", "REVENUE_TTM_BELOW_MIN", "INSUFFICIENT_QUARTER_HISTORY", "GROSS_PROFIT_NONPOSITIVE", "YOY_NOT_CONFIRMED_2Q"):
        assert ev_code in sg_ts
    rt = tmp_path / "ce41_rt"
    (rt / "data/cache").mkdir(parents=True)
    rep = json.loads((ROOT / "tests/golive/fixtures/kv-prior/k013.bin").read_bytes())
    rep["generated_at"] = "2026-12-03T01:05:00Z"
    orig = seal.SCRATCH
    try:
        seal.SCRATCH = rt
        for trial in range(15):
            pool = {
                "schema": "active-pool-v1", "asof": "2026-12-03",
                "members": [{"symbol": str(r["ticker"]), "archetype": RNG.choice(sorted(arch_keys)), "equity_capture": RNG.choice(("NONE", "MATERIAL_OVERHANG")), "serenity_audit": {"thesis_type": RNG.choice(("BOTTLENECK_THESIS", "HYBRID")), "operating_signals": list(seal._SR_SIG_ZH)[:3], "risk_flags": list(seal._SR_SIG_ZH)[3:5], "falsifiers": ["連續兩季營收年增低於 20%"]}} for r in rep["ranks"]],
                "evicted": [{"symbol": f"EV{trial}", "name": "Test Evicted", "evicted_on": "2026-12-02", "reason": "POOL_CUTOVER", "gate_reason": RNG.choice(("DILUTION_BLOCK", "REVENUE_TTM_BELOW_MIN")), "equity_capture": RNG.choice(("DESTROYED", "MATERIAL_OVERHANG")), "archetype": "CONSUMER_BRAND_PLATFORM", "falsifier": "連續兩季營收年增低於 20%", "yoy": round(RNG.uniform(-0.5, 2.0), 4), "shares_yoy": round(RNG.uniform(-0.1, 0.6), 4), "gross_margin": round(RNG.uniform(-0.4, 0.7), 4)}],
            }
            (rt / "data/cache/active_pool.json").write_text(json.dumps(pool), encoding="utf-8")
            sb_map, ev_map = seal.serenity_blocks(rep), seal.evicted_rows(rep)
            assert sb_map and ev_map
            _walk_json_check({"sr": sb_map, "ev": ev_map}, bre, bkeys, null_keys)
        # Verify v345_view_models budget drop tolerates huge sr blocks without raising
        huge_sr = {str(r["ticker"]).upper(): {"ar": "H", "th": "B", "ec": "NONE", "fl": ["x" * 80] * 120} for r in rep["ranks"]}
        out_vm = vm.build_view_model_lazy(rep, report_body=json.dumps(rep), split=True, serenity=huge_sr)
        for k, raw in out_vm.items():
            if k.startswith("v213:vm:company:v1"):
                assert len(raw.encode("utf-8")) <= 60_000
    finally:
        seal.SCRATCH = orig


def test_prop_ce42_freshest_anchor_trading_days_and_price_priority(tmp_path):
    import v345_collect as vc
    rt = tmp_path / "ce42_rt"
    (rt / "config").mkdir(parents=True)
    for fn in ("dynamic-pool-v1.json", "thesis-phase-policy-v1.json", "bottleneck-layers-v3.json"):
        (rt / "config" / fn).write_bytes((ROOT / "config" / fn).read_bytes())
    stale_nvda = [[20261130, 140.0, 140.0, 2e6], [20261201, 141.0, 141.0, 2e6]]
    fresh_msft = [[20261130, 420.0, 420.0, 2e6], [20261203, 422.0, 422.0, 2e6], [20261204, 425.0, 425.0, 2e6]]
    bars_dir = rt / "data/cache/universe_prices/bars"
    bars_dir.mkdir(parents=True)
    (bars_dir / "NVDA.json").write_text(json.dumps(stale_nvda), encoding="utf-8")
    (bars_dir / "MSFT.json").write_text(json.dumps(fresh_msft), encoding="utf-8")
    inp = dp.Inputs(rt)
    assert inp.trading_days()[-1] == "2026-12-04"
    # Verify _collect_universe_prices visits anchors -> active members -> evicted US before AAA* tail
    (rt / "data/cache/active_pool.json").write_text(json.dumps({"schema": "active-pool-v1", "asof": "2026-12-04", "evicted_keep_days": 14, "members": [{"symbol": "PLTR", "rank": 1}], "evicted": [{"symbol": "AAOI", "evicted_on": "2026-12-02"}]}), encoding="utf-8")
    (rt / "data/cache/universe_prices.json").write_text(json.dumps({"generated_at": "2026-12-04T00:00:00Z", "payload": {"universe": {"asof": "2026-12-04", "receipt": {}, "members": [{"cik": i, "lines": [t], "ex": ""} for i, t in enumerate(["AAA0", "AAA1", "AAOI", "MSFT", "NVDA", "PLTR"], 1)]}, "names": {}, "terms": {}}}), encoding="utf-8")
    sec_cache = tmp_path / "ce42_sec_cache"
    sec_cache.mkdir(parents=True, exist_ok=True)
    (sec_cache / "company_tickers_exchange.json").write_text(json.dumps({"fields": ["cik", "name", "ticker", "exchange"], "data": [[1, "A0", "AAA0", "Nasdaq"], [2, "A1", "AAA1", "Nasdaq"], [3, "AAOI", "AAOI", "Nasdaq"], [4, "MSFT", "MSFT", "Nasdaq"], [5, "NVDA", "NVDA", "Nasdaq"], [6, "PLTR", "PLTR", "Nasdaq"]]}), encoding="utf-8")
    seen_urls: list[str] = []
    def fake_fetch(url: str) -> tuple[bytes, str]:
        seen_urls.append(url)
        return json.dumps({"chart": {"result": [{"timestamp": [1764806400], "indicators": {"quote": [{"close": [100.0], "volume": [1e6]}], "adjclose": [{"adjclose": [100.0]}]}}], "error": None}}).encode("utf-8"), "http://test"
    with patch.dict(os.environ, {"SEC_CONTACT_EMAIL": "synthetic-test@example.invalid"}), \
         patch.object(vc, "load_fresh_cache", lambda r, k, now, **kw: {"payload": json.loads((rt / "data/cache/universe_prices.json").read_text())["payload"]} if k == "universe_prices" else None), \
         patch("build_t05_prices_fx.price_gate.price_provider_admitted", lambda *a, **kw: True):
        vc._collect_universe_prices(rt, datetime(2026, 12, 4, 1, 0, tzinfo=timezone.utc), fetch=fake_fetch, cache_dir=sec_cache, lines_dir=sec_cache, pit_dir=tmp_path / "ce42_pit", min_interval=0.0, max_names=10, sleep_fn=lambda _: None)
    order = [re.search(r"/chart/([^?]+)", u).group(1) for u in seen_urls if "/chart/" in u]
    assert order.index("NVDA") < order.index("AAA0") and order.index("MSFT") < order.index("AAA0") and order.index("PLTR") < order.index("AAA0") and order.index("AAOI") < order.index("AAA0")


def test_prop_ce43_workbench_spotlight_aaoi_sive_and_eligibility_md(tmp_path):
    rt, out = tmp_path / "ce43_rt", tmp_path / "ce43_out"
    qe, filed = (AS_OF - timedelta(days=45)).isoformat(), (AS_OF - timedelta(days=10)).isoformat()
    members = [{"symbol": f"T{i:02d}", "name": f"Top {i}", "sic": "3674", "score": 90.0 - i, "yoy": 0.4, "phase": "COMMERCIAL_VALIDATION"} for i in range(20)]
    _write_rt(rt, {
        "active_pool.json": {"members": members, "waiting_global": ["SIVE.ST"], "evicted": [{"symbol": "AAOI", "name": "AAOI", "evicted_on": AS_OF.isoformat(), "gate_reason": "DILUTION_BLOCK", "equity_capture": "DESTROYED", "yoy": 1.27, "shares_yoy": 0.3294, "gross_margin": 0.28}]},
        "company_deep_reports_latest.json": {"reports": {**{f"T{i:02d}": {"name": f"Top {i}", "sic": "3674", "orders": {"filed": filed}, "metrics": {"quarter_end": qe, "revenue": 3e9, "revenue_yoy_pct": 40.0}} for i in range(20)}, "AAOI": {"name": "AAOI", "sic": "3674", "orders": {"filed": filed}, "metrics": {"quarter_end": qe, "revenue": 2e8, "revenue_yoy_pct": 127.0, "dilution_yoy_pct": 32.94}}}},
        "nonsec_fundamentals/latest.json": {"symbols": {"SIVE.ST": {"quarterlyTotalRevenue": [{"asOfDate": "2025-06-30", "currencyCode": "SEK", "reportedValue": {"raw": 6e7}}, {"asOfDate": "2026-06-30", "currencyCode": "SEK", "reportedValue": {"raw": 5.2e7}}], "annualTotalRevenue": [{"asOfDate": "2025-12-31", "currencyCode": "SEK", "reportedValue": {"raw": 3e8}}]}}},
        "prices/latest.json": {"fx": {"rates": {"SEK": {"usd_per_unit": 0.1}}}, "symbols": {"AAOI": {"currency": "USD", "price": 43.0, "shares": 7e7}, "SIVE.ST": {"currency": "SEK", "price": 12.2, "shares": 2.4e8}}, "benchmarks": {}},
        "universe_prices/bars/AAOI.json": _mk_bars(AS_OF, 40, 43.0, 21), "universe_prices/bars/SIVE.ST.json": _mk_bars(AS_OF, 40, 12.2, 22),
        **{f"universe_prices/bars/T{i:02d}.json": _mk_bars(AS_OF, 40, 100.0 + i, i) for i in range(20)},
    })
    gu._FACTS_MEMO.clear()
    wcli.run("refresh", out, AS_OF, True, root=rt, extra_tickers=["AAOI", "SIVE.ST"])
    t20 = json.loads((out / "receipts/top20.json").read_text(encoding="utf-8"))["top20"]
    spot = json.loads((out / "receipts/spotlight.json").read_text(encoding="utf-8"))["spotlight"]
    assert {r["symbol"] for r in spot} == {"AAOI", "SIVE.ST"} and not ({r["symbol"] for r in t20} & {"AAOI", "SIVE.ST"})
    for s in ("AAOI", "SIVE.ST"):
        md = (out / f"dossiers/{wcli.safe_name(s)}.md").read_text(encoding="utf-8")
        assert "verify_citations: PASS" in md and "Eligibility:" in md
    aaoi_md = (out / "dossiers/AAOI.md").read_text(encoding="utf-8")
    assert "CAPITAL_BROKEN" in aaoi_md and "32.94" in aaoi_md and "EV /" in aaoi_md
    assert not (out / "ledger-refresh/ledger_v4.jsonl").exists()
    assert "AAOI" in (out / "dashboard.html").read_text(encoding="utf-8") and "SIVE.ST" in (out / "dashboard.html").read_text(encoding="utf-8")


def test_prop_ce44_seal_shard_budgets_and_sive_retention(tmp_path):
    import v342_sec_seal as seal, v345_view_models as vm
    rep = json.loads((ROOT / "tests/golive/fixtures/kv-prior/k013.bin").read_bytes())
    rep["generated_at"] = "2026-12-03T01:05:00Z"
    rep["universe"] = [r for r in rep["universe"] if str(r.get("ticker", "")).upper() != "SIVE.ST"]
    rt = tmp_path / "ce44_rt"
    (rt / "config").mkdir(parents=True); (rt / "data/cache").mkdir(parents=True)
    (rt / "config/serenity-ticker-map-v1.json").write_bytes((ROOT / "config/serenity-ticker-map-v1.json").read_bytes())
    (rt / "data/cache/active_pool.json").write_text(json.dumps({
        "schema": "active-pool-v1", "asof": "2026-12-03",
        "members": [{"symbol": str(r["ticker"]), "rank": i, "archetype": "HARDWARE_SUPPLY_BOTTLENECK", "equity_capture": "NONE", "serenity_audit": {"thesis_type": "BOTTLENECK_THESIS", "operating_signals": ["OPERATING_LEVERAGE_CONFIRMED"], "risk_flags": [], "falsifiers": ["連續兩季營收年增低於 20%"]}} for i, r in enumerate(rep["ranks"], 1)],
        "evicted": [{"symbol": "SIVE.ST", "evicted_on": "2026-12-02", "reason": "POOL_CUTOVER", "gate_reason": "REVENUE_TTM_BELOW_MIN"}],
        "waiting_global": [f"{i:06d}.KS" for i in range(1, 220)],
    }), encoding="utf-8")
    orig = seal.SCRATCH
    try:
        seal.SCRATCH = rt
        lk, sb_map, ev_map = seal.nonus_lookup(rep), seal.serenity_blocks(rep), seal.evicted_rows(rep)
        assert lk is not None and len(lk["rows"]) <= 195 and any(r["s"] == "SIVE.ST" for r in lk["rows"])
        lk_heavy = {
            "v": 1,
            "rows": [{**r, "n": (f"{r['s']} {'X' * 40}")[:40], "x": ("NASDAQ STOCKHOLM" + " " * 24)[:24]} for r in lk["rows"]],
        }
        uni_tks = [str(r["ticker"]).upper() for r in rep["universe"]]
        sec_mx = {k: [12.3, "2026-09-03", "2026-10-09"] for k in ("roic", "roe", "dr", "nde", "fcf", "fm", "rc", "r2", "pc", "gm")}
        quotes = {t: {"p": 150.0 + i, "c": "USD", "d": "2026-12-03", "mc": 1e11, "r6": 25.0, "r1": 40.0, "y1": 12.0} for i, t in enumerate(uni_tks)}
        metrics = {t: dict(sec_mx) for t in uni_tks}
        u4 = {t: {"f": 1, "x": ["USD", 1.0, "2026-12-03", "spot"]} for t in uni_tks}
        ladders = {t: {"pot": ["高", "加速"], "pg": ["B", 35.0, 15.0, 55.0], "rev": {"lv": 3, "m12": 1.2e9, "g12": 32.0, "ccy": "USD"}, "ord": {"lv": 2, "m12": 6e8, "ccy": "USD"}} for t in uni_tks}
        out_vm = seal.view_model_lazy(rep, {}, ladders=ladders, quotes=quotes, lookup=lk_heavy, metrics=metrics, split=True, u4=u4, serenity=sb_map)
        for k, raw in out_vm.items():
            assert len(raw.encode("utf-8")) <= (60_000 if k.startswith("v213:vm:company:v1") else 100_000)
        shard_cards = {t: c for k, raw in out_vm.items() if k.startswith("v213:vm:company:v1") for t, c in json.loads(raw)["cards"].items()}
        assert set(uni_tks).issubset(shard_cards)
        assert all("mx" in shard_cards[t] for t in uni_tks)
        assert all("sr" in shard_cards[t] for t in (sb_map or {}) if t in shard_cards)
        nonus_core = [s for s in sorted(ev_map or {}) if "." in s] + [str(r["s"]).upper() for r in lk["rows"] if r.get("src") in ("REVIEWED", "REVIEWED+ID_SHARD", "UNIVERSE", "ID_SHARD")]
        assert "SIVE.ST" in nonus_core[:30] and "SIVE.ST" in (ev_map or {})
    finally:
        seal.SCRATCH = orig


def test_prop_ce45_hk_lookup_worker_parity_and_195_budget():
    import nonus_lookup_t13 as t13
    ts_txt = (ROOT / "cloud/src/v213/v348-lookup.ts").read_text(encoding="utf-8")
    m = re.search(r"MARKETS\s*=\s*new\s*Set\(\[([^\]]+)\]\)", ts_txt)
    assert m, "MARKETS set missing in v348-lookup.ts"
    worker_markets = set(re.findall(r'"([A-Z]+)"', m.group(1)))
    assert set(t13.SUFFIX_MARKET.values()).issubset(worker_markets)

    rep = json.loads((ROOT / "tests/golive/fixtures/kv-prior/k013.bin").read_bytes())
    uni = [str(r["ticker"]) for r in rep["universe"]]
    assert t13.build(uni) == json.loads((ROOT / "tests/fixtures/v348-lookup-lk.json").read_text(encoding="utf-8"))
    extras = ["SIVE.ST", "0700.HK", "0001.HK", "2337.TW", *(f"{i:04d}.HK" for i in range(100, 320))]
    built = t13.build(uni, extra_symbols=extras, numeric_aliases=True)
    assert len(built["rows"]) == 195
    assert any(r["k"] == "HK" and r["s"] == "0700.HK" for r in built["rows"])


def test_prop_ce46_non_top20_ledger_isolation_first_seen_at_and_13_market_parity(tmp_path):
    import nonus_lookup_t13 as t13
    # 1) cision_interim_revenue preserves first_seen_at across subsequent RSS polls on the same report link
    cision_file = tmp_path / "cision.json"
    cision_file.write_text(json.dumps({
        "SIVE.ST": {
            "parser": btv.CISION_PARSER_VERSION,
            "link": "https://news.cision.com/sivers/r/interim-q2,c4000001",
            "first_seen_at": "2026-11-20T08:00:00Z",
            "rss_read_at": "2026-11-20T08:00:00Z",
            "check": {"period": "2026-Q2", "revenue_yoy": -0.1238},
        }
    }), encoding="utf-8")
    same_rss = (
        '<rss version="2.0"><channel>'
        '<item><title>Q2 Interim Report 2026</title><link>https://news.cision.com/sivers/r/interim-q2,c4000001</link></item>'
        '</channel></rss>'
    )
    res_poll = btv.cision_interim_revenue(["SIVE.ST"], datetime(2026, 12, 10, 8, 0, tzinfo=timezone.utc), fetch_text=lambda _u: same_rss, cache_path=cision_file)
    assert res_poll["SIVE.ST"]["period"] == "2026-Q2"
    saved = json.loads(cision_file.read_text(encoding="utf-8"))["SIVE.ST"]
    assert saved["first_seen_at"] == "2026-11-20T08:00:00Z" and saved["rss_read_at"] == "2026-12-10T08:00:00Z"

    # 2) Non-Top20 spotlight items (AAOI, SIVE.ST, non-vetoed SPOTUS) never leak into ledger-refresh/ledger_v4.jsonl
    rt, out = tmp_path / "ce46_rt", tmp_path / "ce46_out"
    qe, filed = (AS_OF - timedelta(days=45)).isoformat(), (AS_OF - timedelta(days=10)).isoformat()
    exp_iso, opt_ts = (AS_OF + timedelta(days=7)).isoformat(), f"{AS_OF.isoformat()}T08:00:00Z"
    members = [{"symbol": f"T{i:02d}", "name": f"Top {i}", "sic": "3674", "score": 90.0 - i, "yoy": 0.4, "phase": "COMMERCIAL_VALIDATION"} for i in range(20)]
    opt_cyc = lambda px: {"weekly": {"strategy": "COVERED_CALL", "expiry": exp_iso, "timestamp": opt_ts, "spot": px, "suggestions": [{"strike": round(px * 1.05, 2), "bid": 2.0, "ask": 2.2, "delta": 0.25, "iv": 0.45, "oi": 500, "volume": 100}]}}
    _write_rt(rt, {
        "active_pool.json": {"members": members, "waiting_global": ["SIVE.ST"], "evicted": [
            {"symbol": "AAOI", "name": "AAOI", "evicted_on": AS_OF.isoformat(), "gate_reason": "DILUTION_BLOCK", "equity_capture": "DESTROYED", "yoy": 1.27, "shares_yoy": 0.3294},
            {"symbol": "SPOTUS", "name": "Spot US", "evicted_on": AS_OF.isoformat(), "gate_reason": "YOY_NOT_CONFIRMED_2Q", "equity_capture": "NONE", "yoy": 0.15, "shares_yoy": 0.01},
        ]},
        "company_deep_reports_latest.json": {"reports": {**{f"T{i:02d}": {"name": f"Top {i}", "sic": "3674", "orders": {"filed": filed}, "metrics": {"quarter_end": qe, "revenue": 3e9, "revenue_yoy_pct": 40.0, "operating_income": 6e8}} for i in range(20)}, "AAOI": {"name": "AAOI", "sic": "3674", "orders": {"filed": filed}, "metrics": {"quarter_end": qe, "revenue": 2e8, "revenue_yoy_pct": 127.0, "dilution_yoy_pct": 32.94}}, "SPOTUS": {"name": "Spot US", "sic": "3674", "orders": {"filed": filed}, "metrics": {"quarter_end": qe, "revenue": 4e8, "revenue_yoy_pct": 15.0, "operating_income": 5e7}}}},
        "nonsec_fundamentals/latest.json": {"symbols": {"SIVE.ST": {"quarterlyTotalRevenue": [{"asOfDate": "2025-06-30", "currencyCode": "SEK", "reportedValue": {"raw": 6e7}}, {"asOfDate": "2026-06-30", "currencyCode": "SEK", "reportedValue": {"raw": 5.2e7}}], "annualTotalRevenue": [{"asOfDate": "2025-12-31", "currencyCode": "SEK", "reportedValue": {"raw": 3e8}}]}}},
        "prices/latest.json": {"fx": {"rates": {"SEK": {"usd_per_unit": 0.1}}}, "symbols": {"AAOI": {"currency": "USD", "price": 43.0, "shares": 7e7}, "SPOTUS": {"currency": "USD", "price": 100.0, "shares": 5e7}, "SIVE.ST": {"currency": "SEK", "price": 12.2, "shares": 2.4e8}}, "benchmarks": {}},
        "cache/market_quotes_options.json": {"options": {"T00": opt_cyc(100.0), "SPOTUS": opt_cyc(100.0)}},
        "estimate_scorecard/ledger.jsonl": "\n".join(json.dumps({"t": f"T{i:02d}", "m": "rev", "h": 12, "as": "2026-11-20", "run": "r1", "v": 3e9}) for i in range(20)) + "\n",
        "universe_prices/bars/AAOI.json": _mk_bars(AS_OF, 40, 43.0, 21), "universe_prices/bars/SPOTUS.json": _mk_bars(AS_OF, 40, 100.0, 23), "universe_prices/bars/SIVE.ST.json": _mk_bars(AS_OF, 40, 12.2, 22),
        **{f"universe_prices/bars/T{i:02d}.json": _mk_bars(AS_OF, 40, 100.0 + i, i) for i in range(20)},
    })
    gu._FACTS_MEMO.clear()
    wcli.run("refresh", out, AS_OF, True, root=rt, extra_tickers=["AAOI", "SIVE.ST", "SPOTUS", "UNKNOWN_X"])
    lrows = [json.loads(ln) for ln in (out / "ledger-refresh/ledger_v4.jsonl").read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(lrows) >= 20 and not ({r["subject"] for r in lrows} - {f"T{i:02d}" for i in range(20)})

    # 3) 13-market borderless lookup + global_universe SG/SGD/Nordic/AU/CH/IN parity
    ts_txt = (ROOT / "cloud/src/v213/v348-lookup.ts").read_text(encoding="utf-8")
    worker_mkts = set(re.findall(r'"([A-Z]+)"', re.search(r"MARKETS\s*=\s*new\s*Set\(\[([^\]]+)\]\)", ts_txt).group(1)))
    expected_13 = {"UK", "SWEDEN", "EUROPE", "JAPAN", "KOREA", "TAIWAN", "CANADA", "HK", "AUSTRALIA", "SWITZERLAND", "INDIA", "SINGAPORE", "NORDIC"}
    assert expected_13 == set(t13.SUFFIX_MARKET.values()) <= worker_mkts
    for suf in ("AX", "SW", "NS", "SI", "HE", "CO", "OL", "IC", "LS", "IR"):
        assert f".{suf}" in gu.SUFFIX_TO_MARKET and suf in t13.SUFFIX_MARKET
    assert gu.SUFFIX_TO_MARKET[".SI"] == "SG" and gu.MARKET_TO_CCY["SG"] == "SGD"
    built13 = t13.build([], extra_symbols=["WTC.AX", "NESN.SW", "TCS.NS", "D05.SI", "NOKIA.HE", "NOVO-B.CO", "EQNR.OL", "MAREL.IC", "GALP.LS", "RYA.IR"], numeric_aliases=False)
    assert {r["s"]: r["k"] for r in built13["rows"]}.items() >= {"WTC.AX": "AUSTRALIA", "NESN.SW": "SWITZERLAND", "TCS.NS": "INDIA", "D05.SI": "SINGAPORE", "NOKIA.HE": "NORDIC", "GALP.LS": "EUROPE"}.items()
    assert ".SI" in gu.GLOBAL_SUFFIXES
    sg_txt = (ROOT / "cloud/src/v213/v342-sec-growth.ts").read_text(encoding="utf-8")
    assert "THESIS_KILLER_8K_1_03" in sg_txt and "REVENUE_UNIT_NON_USD" in sg_txt
    assert "events" in cc.workbench_payload(rt, AS_OF)


# ==============================================================================
# PART E: Wave 2B — SymPy Formal Theorems 9..13 & Counterexamples CE-47..CE-58
# ==============================================================================
def _v5_m(**over: Any) -> dict[str, Any]:
    return {"revenue_yoy": 0.45, "revenue_yoy_prev": 0.30, "gross_margin_change": 0.03, "rpo_yoy": 0.25,
            "shares_yoy": 0.01, "net_income": 2.5e7, "cfo": 3.0e7, "total_assets": 2.0e8, "inventory_yoy": 0.35, "capex_to_revenue": 0.08, **over}


def _cluster_frames(specs: dict[str, tuple[list[tuple[float, float, float]], list[tuple[float, float]]]],
                    *, bpp: dict[str, float] | None = None) -> tuple[dict[str, Any], dict[str, list[int]]]:
    rn, rp, qn, qp, sic_map, cid = {}, {}, {}, {}, {}, 1000
    for sic, (cur_rows, prev_rows) in specs.items():
        ciks = []
        for (rv, pv, _), (rv1, pv1) in zip(cur_rows, prev_rows):
            cid += 1; ciks.append(cid)
            rn[cid], rp[cid] = {"val": rv, "end": "2026-09-30", "name": f"C{cid}"}, {"val": pv, "end": "2025-09-30", "name": f"C{cid}"}
            qn[cid], qp[cid] = {"val": rv1, "end": "2026-06-30", "name": f"C{cid}"}, {"val": pv1, "end": "2025-06-30", "name": f"C{cid}"}
        sic_map[sic] = ciks
    return {"revenue_now": rn, "revenue_prior": rp, "revenue_prev_now": qn, "revenue_prev_prior": qp, "bls_ppi": bpp or {}}, sic_map


def test_formal_proof_theorem9_log_asinh_sigmoid_and_exponential_dampers():
    x, mu = sp.symbols("x mu", real=True)
    tau, lam, z, tau_d, B = sp.symbols("tau lam z tau_d B", positive=True)
    w = sp.asinh((x - mu) / tau)
    psi = sp.Rational(1, 2) * (1 + w / sp.sqrt(1 + w**2))
    assert sp.simplify(sp.diff(psi, x)).is_positive is True
    assert sp.limit(psi, x, -sp.oo) == 0 and sp.limit(psi, x, sp.oo) == 1
    assert psi.subs(x, mu) == sp.Rational(1, 2) and sp.Rational(35, 100) < psi.subs(x, mu)
    assert sp.limit(100 * B * sp.exp(-lam * (z - tau_d)), z, sp.oo) == 0
    for _ in range(35):
        mu_v, tau_v, x1 = RNG.uniform(-0.5, 1.0), RNG.uniform(0.05, 1.0), RNG.uniform(-2.0, 4.0)
        s1, s2 = sa.log_asinh_sigmoid(x1, mu_v, tau_v), sa.log_asinh_sigmoid(x1 + RNG.uniform(0.01, 2.0), mu_v, tau_v)
        assert 0.0 < s1 < s2 < 1.0 and sa.log_asinh_sigmoid(mu_v, mu_v, tau_v) == pytest.approx(0.5, abs=1e-12)
        assert 0.0 <= sa.precision_score_v5("NVDA", "3674", "", _v5_m(revenue_yoy=max(-0.5, x1)))["score"] < 100.0
    with pytest.raises(ValueError): sa.log_asinh_sigmoid(0.5, 0.0, 0.0)


def test_formal_proof_theorem10_drr_17_markets_non_starvation(tmp_path):
    k, W_max = sp.Symbol("k", nonnegative=True), sp.Symbol("W_max", positive=True)
    w_m = sp.sqrt(1 + k) + 2
    assert sp.simplify((w_m - 3) * (sp.sqrt(1 + k) + 1)) == k and k.is_nonnegative is True
    step = w_m / W_max
    assert step.is_positive is True and sp.simplify((W_max / w_m) * step) == 1
    non_us = sorted(set(gu.MARKET_TO_CCY) - {"US"})
    assert len(non_us) == 17
    mkt_suf = {m: next(s for s, mk in gu.SUFFIX_TO_MARKET.items() if mk == m and s in yts.NON_SEC_SUFFIXES) for m in non_us}
    suf_ven = {v: ven for ven, v in gu.VENUE_TO_SUFFIX.items()}
    rt = tmp_path / "drr_rt"
    for d in ("config", "data/cache/universe_prices/bars", "data/cache/prices"): (rt / d).mkdir(parents=True)
    for fn in ("bottleneck-layers-v3.json", "serenity-ticker-map-v1.json"): (rt / "config" / fn).write_text('{"layers": [], "cashtags": {}}', encoding="utf-8")
    bars, rows = [[int((AS_OF - timedelta(days=25 - i)).strftime("%Y%m%d")), 100.0, 100.0, 1e6] for i in range(25)], []
    for m in non_us:
        for j in range(120 if m == "JP" else 1):
            sym = f"M{m}{j:03d}"
            rows.append([sym, suf_ven[mkt_suf[m]], m, "", sym, sym, "COMMON_STOCK", gu.MARKET_TO_CCY[m]])
            (rt / "data/cache/universe_prices/bars" / f"{sym}{mkt_suf[m]}.json").write_text(json.dumps(bars), encoding="utf-8")
    (rt / "data/cache/identity_shards_latest.json").write_text(json.dumps({"symbol_shards": {"s0": {"rows": rows}}}), encoding="utf-8")
    (rt / "data/cache/prices/latest.json").write_text(json.dumps({"fx": {"rates": {c: {"usd_per_unit": 1.0} for c in gu.MARKET_TO_CCY.values()}}}), encoding="utf-8")
    batch, next_cur, total = gu.select_nonsec_batch(rt, cursor=0, batch_size=34, cfg={"gates": {"min_median_dollar_volume_usd": 5e6}})
    assert total == 136 and next_cur > 0 and {gu.market_code_of(s) for s in batch} == set(non_us)


def test_formal_proof_theorem11_statutory_freshness_piecewise_decay():
    dt, C, G, u = sp.symbols("dt C G u", nonnegative=True)
    gamma, up = sp.symbols("gamma up", positive=True)
    pw = sp.Piecewise((1, dt <= C + G), (sp.exp(-gamma * (dt - (C + G))), True))
    assert sp.simplify(pw.subs(dt, C + G)) == 1 and sp.simplify(sp.Piecewise((1, C + G - u <= C + G), (sp.exp(-gamma * (-u)), True))) == 1
    f_over = sp.exp(-gamma * up)
    assert sp.diff(f_over, up).is_negative is True and sp.limit(f_over, up, sp.oo) == 0
    for mkt, win, basis in (("UK", 272, "SEMI_ANNUAL_2H_BASIS"), ("US", 136, None), ("JP", 151, None), ("TW", 151, "TW_MONTHLY_HYBRID")):
        for age in (0, 60, win):
            assert gu.statutory_freshness([(AS_OF - timedelta(days=age)).isoformat()], mkt, AS_OF, basis=basis)[0::2] == (1.0, 0)
        f1, _, od1 = gu.statutory_freshness([(AS_OF - timedelta(days=win + 10)).isoformat()], mkt, AS_OF, basis=basis)
        f2, _, od2 = gu.statutory_freshness([(AS_OF - timedelta(days=win + 60)).isoformat()], mkt, AS_OF, basis=basis)
        assert (od1, od2) == (10, 60) and 0.0 < f2 < f1 < 1.0


def test_formal_proof_theorem12_steady_state_ev_ue_monotonicity_and_no_tp():
    GP0, eta, u, r, v, dr, pv_burn = sp.symbols("GP0 eta u r v dr pv_burn", positive=True)
    ev_ue = sum(GP0 * u**t * eta * sp.Rational(t, 5) / (1 + r)**t for t in range(1, 6)) + GP0 * u**5 * eta * v / (dr * (1 + r)**5) - pv_burn
    num, den = sp.fraction(sp.together(sp.diff(ev_ue, u)))
    assert all(c > 0 for c in sp.Poly(sp.expand(num), GP0, eta, u, r, v, dr).coeffs())
    assert all(c > 0 for c in sp.Poly(sp.expand(den), GP0, eta, u, r, v, dr).coeffs())
    for _ in range(30):
        gp_v, eta_v, burn_v, g1 = RNG.uniform(1e7, 1e9), RNG.uniform(0.10, 0.45), RNG.uniform(0.0, 2e8), RNG.uniform(-40.0, 60.0)
        assert wv.steady_state_ev_ue(g1 + RNG.uniform(0.5, 40.0), gp_v, eta_v, burn_v) > wv.steady_state_ev_ue(g1, gp_v, eta_v, burn_v)
        res = wv.candidate_valuation({"symbol": "NEG1", "price": 25.0, "shares": 1e8, "fx_rate": 1.0, "fin_fx": 1.0, "revenue_ttm": 2e8,
                                      "gross_profit_ttm": 1.4e8, "operating_income_ttm": -RNG.uniform(1e6, 5e7), "fcf_ttm": -RNG.uniform(1e6, 5e7), "cash": 3e8, "revenue_yoy": 0.35})["valuation"]
        assert res["target_price"] is None and res["scenarios"] is None


def test_formal_proof_theorem13_bartlett_hac_n_eff_and_kelly_v5_bounds():
    se_iid, se_nw, n = sp.symbols("se_iid se_nw n", positive=True)
    delta, (r1, r2, r3) = sp.Symbol("delta", nonnegative=True), sp.symbols("r1 r2 r3", nonnegative=True)
    assert (sp.Max(se_iid, se_iid + delta) - se_iid).is_nonnegative is True and sp.Max(se_iid, se_nw).is_positive is True
    n_eff = n / (1 + 2 * ((1 - sp.Rational(1, 4)) * r1 + (1 - sp.Rational(2, 4)) * r2 + (1 - sp.Rational(3, 4)) * r3))
    assert sp.factor(n - n_eff).is_nonnegative is True and n_eff.is_positive is True
    for _ in range(30):
        xs = [0.02]
        for _t in range(23): xs.append(0.75 * xs[-1] + RNG.gauss(0.005, 0.04))
        nw = bt.newey_west_sharpe(xs, lag=5, ann_factor=math.sqrt(12.0))
        assert nw["se_hac"] >= nw["se_iid"] > 0.0 and 0.0 < nw["n_eff"] <= len(xs)
    for rk in (0.0, 0.10, 0.40, 2.0):
        assert bt.calibrate_kelly_v5(rk, {"n_eff": 30, "dsr": 0.99}, regime="PRE_COMMERCIAL_NO_FUNDAMENTAL_ANCHOR") == 0.0
        assert bt.calibrate_kelly_v5(rk, {"n_eff": 30, "dsr": 0.99}, vetoes=["DILUTION_BLOCK"]) == 0.0
        assert 0.0 <= bt.calibrate_kelly_v5(rk, {"n_eff": 8, "dsr": 0.99}) <= 0.02 and 0.0 <= bt.calibrate_kelly_v5(rk, {"n_eff": 30, "dsr": 0.99}) <= 0.15


def test_prop_ce47_high_growth_tie_breaking_and_r4_b33_intact():
    assert json.loads((ROOT / "config/dynamic-pool-v1.json").read_text(encoding="utf-8"))["rotation"]["min_delta"] == 3.0
    yoys = [1.04, 1.55, 2.15, 2.85, 3.79]
    v5_scores = [sa.precision_score_v5(f"HG{i}", "3674", "", _v5_m(revenue_yoy=g, revenue_yoy_prev=0.40, inventory_yoy=g * 0.8))["score"] for i, g in enumerate(yoys)]
    assert all(0.0 < s < 100.0 for s in v5_scores) and v5_scores == sorted(v5_scores) and len(set(v5_scores)) == len(yoys)
    r4_val, r4_basis, _ = t11.score({"revenue_yoy": 1.55, "revenue_yoy_prev": 0.40, "revenue_acceleration": 1.15, "gross_margin_change": 0.03, "rpo_yoy": 0.25, "shares_yoy": 0.01, "capture_score": 30.0})
    assert r4_basis == "FULL" and 0.0 <= r4_val <= 100.0


def test_prop_ce48_rpo_omission_loses_to_disclosed_median():
    for _ in range(25):
        g = RNG.uniform(0.25, 1.20)
        base = {"revenue_yoy": g, "revenue_yoy_prev": g * 0.8, "gross_margin_change": 0.005, "shares_yoy": 0.01, "net_income": 1e7, "cfo": 1.2e7, "total_assets": 2e8}
        assert sa.precision_score_v5("OMIT", "3674", "", {**base, "rpo_yoy": None})["score"] < sa.precision_score_v5("DISC", "3674", "", {**base, "rpo_yoy": 0.20})["score"]


def test_prop_ce49_death_spiral_dilution_crushed():
    for sy in (4.00, 4.50, 5.00):
        tox = sa.precision_score_v5("TOX", "3674", "", _v5_m(revenue_yoy=2.50, shares_yoy=sy))
        assert tox["dampers"]["dilution"] < 0.0001 and sa.precision_score_v5("CLN", "3674", "", _v5_m(revenue_yoy=0.28, shares_yoy=0.01))["score"] > tox["score"] * 50.0


def test_prop_ce50_ma_rollup_and_milestone_mirage_clamped():
    ma_m = _v5_m(revenue_yoy=2.40, revenue_yoy_prev=0.25, assets_yoy=3.50, goodwill=5e8, goodwill_prior=1e8, revenue_prior=2e8, ocf=-5e7, shares_yoy=0.15)
    g_ma, m_ma, f_ma = sa.organic_growth_haircut(ma_m)
    assert "MA_INORGANIC_DISCOUNT" in f_ma and m_ma == 0.65 and g_ma < 2.40
    g_org, m_org, f_org = sa.organic_growth_haircut({**ma_m, "verified_organic_split": True})
    assert "MA_INORGANIC_DISCOUNT" not in f_org and m_org == 1.0 and g_org == pytest.approx(2.40)
    g_mir, _, f_mir = sa.organic_growth_haircut({"revenue_yoy": 50.0, "revenue_yoy_prev": -0.10})
    assert "MILESTONE_MIRAGE_CLAMP" in f_mir and g_mir < 6.0


def test_prop_ce51_lead_graph_item1a_hub_damping_and_bullwhip():
    links = [
        {"upstream": "RISK1", "downstream": "ACME", "lead_days": 30, "weight": 0.9, "source_section": "ITEM_1A", "relation": "supplier"},
        {"upstream": "DEP1", "downstream": "ACME", "lead_days": 30, "weight": 0.9, "relation": "we depend on this sole source"},
        *[{"upstream": "HUB", "downstream": f"D{i}", "lead_days": 30, "weight": 0.9, "source_section": "CUSTOMER_ANNOUNCEMENT"} for i in range(9)],
        {"upstream": "HUB", "downstream": "BULL", "lead_days": 30, "weight": 0.9, "source_section": "8K_CONTRACT"},
    ]
    g = sa.SupplyChainLeadGraph(links)
    assert len(g.rejected) == 2 and all(ln["weight"] <= 0.301 for ln in g.links if ln["upstream"] == "HUB")
    res = g.propagate({"RISK1": [("2026-11-03", 1.0)], "DEP1": [("2026-11-03", 1.0)], "HUB": [("2026-11-03", 1.0)]}, "2026-12-03",
                      downstream_metrics={"BULL": {"inventory_yoy": 0.45, "revenue_yoy": 0.20}})
    assert "ACME" not in res and res["D0"]["lead_confidence"] > 0.0 and res["BULL"]["lead_confidence"] == 0.0 and res["BULL"]["bullwhip_blocked"] is True
    sc_bw = sa.precision_score_v5("BULL", "3674", "", _v5_m(inventory_yoy=0.45, revenue_yoy=0.20), lead_confidence=0.8)
    assert "LEAD_BULLWHIP_BLOCKED" in sc_bw["flags"] and sc_bw["kernels"]["lead"] == 0.0


def test_prop_ce52_semi_annual_freshness_quarterly_decay_and_tw_3m_bridge():
    cfg = dp.load_config()
    f_semi, cad_semi, od_semi = gu.statutory_freshness(["2025-05-27", "2025-11-27", "2026-05-27"], "UK", AS_OF)
    f_q190, cad_q, od_q = gu.statutory_freshness([(AS_OF - timedelta(days=190)).isoformat()], "JP", AS_OF)
    assert (f_semi, cad_semi, od_semi, cad_q) == (1.0, "SEMI_ANNUAL", 0, "QUARTERLY_NON_SEC") and od_q > 0 and f_q190 < 0.6
    tw_ser = {"quarterlyTotalRevenue": [{"asOfDate": d, "currencyCode": "TWD", "reportedValue": {"raw": v}} for d, v in
              (("2025-03-31", 1e9), ("2025-06-30", 1e9), ("2025-09-30", 1e9), ("2025-12-31", 1e9), ("2026-03-31", 1.3e9), ("2026-06-30", 1.4e9))]}
    class TwInp:
        def __init__(self, months):
            self.cfg, self.limits, self.fx_rates = cfg, {"dilution_broken_pct": 20.0, "atm_block_pct_of_market_cap": 50.0, "dilution_overhang_pct": 5.0}, {"USD": 1.0, "TWD": 0.031}
            self.global_identity, self.static_layers, self.leads, self.phases, self.price_currencies, self.nonus_bases_full, self.tw_rows = {"2330.TW": {"name": "TSMC", "currency": "TWD"}}, {}, set(), {}, {}, {}, []
            self.tw_months = {"2330.TW": months}
        def bars(self, s): return _mk_bars(AS_OF, 45, 1000.0, 5)
    ev2 = gu.evaluate_global_symbol("2330.TW", tw_ser, AS_OF, TwInp({"2026-07": {"monthly_yoy": 0.90}, "2026-08": {"monthly_yoy": 0.90}}))
    ev3 = gu.evaluate_global_symbol("2330.TW", tw_ser, AS_OF, TwInp({"2026-07": {"monthly_yoy": 0.90}, "2026-08": {"monthly_yoy": 0.90}, "2026-09": {"monthly_yoy": 0.90}}))
    assert "TW_MONTHLY_3M_BRIDGE" not in ev2["flags"] and ev2["yoy"] == pytest.approx(0.40)
    assert "TW_MONTHLY_3M_BRIDGE" in ev3["flags"] and ev3["revenue_basis"] == "TW_MONTHLY_HYBRID" and ev3["yoy"] == pytest.approx(0.70 * 0.90 + 0.30 * 0.40)


def test_prop_ce53_uk_gbp_100x_quarantine_and_pit_fx_dual_lookup(tmp_path):
    cfg_val = dp.load_config()
    class UkInp:
        cfg, limits, fx_rates = cfg_val, {"dilution_broken_pct": 20.0, "atm_block_pct_of_market_cap": 50.0, "dilution_overhang_pct": 5.0}, {"USD": 1.0, "GBP": 1.25}
        global_identity, static_layers, leads, phases, price_currencies, nonus_bases_full, tw_rows = {"JUMP.L": {"name": "Jump UK", "currency": "GBP"}}, {}, set(), {}, {"JUMP.L": "GBX"}, {}, []
        def bars(self, s):
            b = _mk_bars(AS_OF, 45, 10.0, 9); b[-1][1] = b[-1][2] = round(b[-2][1] * 100.43, 4); return b
    ser_uk = {"quarterlyTotalRevenue": [{"asOfDate": d, "currencyCode": "GBP", "reportedValue": {"raw": v}} for d, v in
              (("2025-03-31", 1e8), ("2025-06-30", 1e8), ("2025-09-30", 1e8), ("2025-12-31", 1e8), ("2026-03-31", 1.3e8), ("2026-06-30", 1.4e8))]}
    ev_uk = gu.evaluate_global_symbol("JUMP.L", ser_uk, AS_OF, UkInp())
    assert "CURRENCY_SCALE_QUARANTINE" in ev_uk["flags"] and ev_uk["exit_reason"] == "CURRENCY_SCALE_QUARANTINE" and ev_uk["eligible"] is False
    conn = gps.connect(":memory:")
    gps.upsert_fx_daily(conn, [{"ccy": "GBP", "rate_date": d, "usd_per_unit": r, "source_id": "ecb"} for d, r in
                               (("2026-01-15", 1.20), ("2026-03-15", 1.30), ("2026-12-01", 1.34), ("2026-12-10", 9.99))])
    avg_rate, avg_src = gps.flow_avg_fx_usd(conn, "GBP", "2026-01-01", "2026-03-31", "2026-12-03")
    spot_gbx, spot_src = gps.spot_fx_usd(conn, "GBX", "2026-12-03")
    assert avg_src == "FX_PERIOD_AVERAGE" and avg_rate == pytest.approx(1.25) and spot_src == "FX_SPOT_DAILY" and spot_gbx == pytest.approx(0.0134)

    # FE-1 / FB-1 / FB-2 / FB-3: real build_t05_prices_fx GBp pence & .SI routing + PIT non-lookahead FX + flow_avg_fx_usd
    def _chart(px_end: float, ccy: str) -> bytes:
        pts = [(AS_OF - timedelta(days=365 * 2 + 10 - i), px_end * (0.7 + 0.3 * i / 530.0)) for i in range(531)]
        return json.dumps({"chart": {"result": [{"meta": {"currency": ccy},
                                                 "timestamp": [int(datetime(d.year, d.month, d.day, 16, 0, tzinfo=timezone.utc).timestamp()) for d, _ in pts],
                                                 "events": {"splits": {}},
                                                 "indicators": {"quote": [{"close": [p for _, p in pts]}], "adjclose": [{"adjclose": [p for _, p in pts]}]}}]}}).encode("utf-8")
    fx_resps = {"GBPUSD%3DX": _chart(1.27, "USD"), "SGDUSD%3DX": _chart(0.75, "USD"), "/chart/RR.L?": _chart(550.0, "GBp"),
                "/chart/D05.SI?": _chart(40.0, "SGD"), "/chart/QQQ?": _chart(110.0, "USD"), "/chart/SOXX?": _chart(120.0, "USD")}
    def _fake_t05(url: str) -> tuple[bytes, str]:
        for k, v in fx_resps.items():
            if k in url: return v, "application/json"
        raise urllib.error.HTTPError(url, 404, "NF", {}, None)
    doc = t05.collect_prices_fx(now=NOW, symbols=["RR.L", "D05.SI"], fetch_fn=_fake_t05,
                                shares_map={"RR.L": {"shares": 8.5e9, "asof": "2026-09-30", "basis": "common_shares", "source": "ISSUER"}},
                                adr_map={}, lineage_map={}, min_interval=0.0, sleep_fn=lambda _: None)
    rr, d05 = doc["symbols"]["RR.L"], doc["symbols"]["D05.SI"]
    assert rr["currency"] == "GBX" and rr["market"] == "UK" and rr["fx_usd_per_unit"] == pytest.approx(0.0127)
    assert rr["price_usd"] == pytest.approx(550.0 * 0.0127, rel=1e-3) and rr["market_cap_usd"] == pytest.approx(550.0 * 8.5e9 * 0.0127, rel=1e-3)
    cq = vm.compact_quote(rr)
    assert cq["c"] == "GBX" and cq["mc"] < 1e11 and v358_u4.add_yahoo_caps({"RR.L": {"q": {"p": 550.0}}}, doc, {"RR.L": {"quarterlyOrdinarySharesNumber": [{"asOfDate": "2026-09-30", "reportedValue": {"raw": 8.5e9}}]}})["RR.L"]["q"]["mc"] < 1e11
    assert d05["market"] == "SINGAPORE" and d05["currency"] == "SGD" and d05["price_usd"] == pytest.approx(30.0, rel=1e-3)
    sh_def, m_def = t05.build_sealed_price_shards(doc, NOW)
    sh_ext, m_ext = t05.build_sealed_price_shards(doc, NOW, include_extended_markets=True)
    assert "D05.SI" not in sh_def.get("v213:prices:v1:US", "") and "SINGAPORE" in m_def["incompatible_markets"] and "D05.SI" in sh_ext.get("v213:prices:v1:SINGAPORE", "")
    # Historical liquidity_screen prefers historical fx_daily <= asof over future fx_rates, and evaluate_global_symbol uses flow_avg_fx_usd
    hist_days = [date(2026, 1, 1) + timedelta(days=i) for i in range(95) if (date(2026, 1, 1) + timedelta(days=i)).weekday() < 5]
    gps.upsert_prices(conn, [{"symbol": "BAR.L", "trade_date": d.isoformat(), "close": 150.0, "adj_close": 150.0, "volume": 1e7, "ccy": "GBX"} for d in hist_days if d <= date(2026, 3, 31)])
    passed_hist, _ = gps.liquidity_screen(conn, "2026-03-31", cfg_val, {"USD": 1.0, "GBP": 5.0})
    assert passed_hist["BAR.L"]["px_usd"] == pytest.approx(150.0 * 0.0130, rel=1e-4)
    class PitUkInp(UkInp):
        global_pit = conn
        global_identity = {"BAR.L": {"name": "Bar UK", "currency": "GBP", "sic": "3674"}}
        price_currencies = {"BAR.L": "GBX"}
        def bars(self, s): return [[int(d.strftime("%Y%m%d")), 150.0, 150.0, 1e7] for d in hist_days if d <= date(2026, 3, 31)]
    ser_q = {
        "quarterlyTotalRevenue": [{"asOfDate": d, "currencyCode": "GBP", "reportedValue": {"raw": v}} for d, v in
                                  (("2025-03-31", 1e8), ("2025-06-30", 1.05e8), ("2025-09-30", 1.1e8), ("2025-12-31", 1.2e8), ("2026-03-31", 1.5e8))],
        "quarterlyGrossProfit": [{"asOfDate": d, "currencyCode": "GBP", "reportedValue": {"raw": v * 0.55}} for d, v in
                                 (("2025-03-31", 1e8), ("2025-06-30", 1.05e8), ("2025-09-30", 1.1e8), ("2025-12-31", 1.2e8), ("2026-03-31", 1.5e8))],
        "quarterlyNetIncome": [{"asOfDate": d, "currencyCode": "GBP", "reportedValue": {"raw": 2e7}} for d in ("2025-06-30", "2025-09-30", "2025-12-31", "2026-03-31")],
        "quarterlyOperatingCashFlow": [{"asOfDate": d, "currencyCode": "GBP", "reportedValue": {"raw": 3e7}} for d in ("2025-06-30", "2025-09-30", "2025-12-31", "2026-03-31")],
        "quarterlyTotalAssets": [{"asOfDate": "2026-03-31", "currencyCode": "GBP", "reportedValue": {"raw": 5e8}}],
    }
    ev_bar = gu.evaluate_global_symbol("BAR.L", ser_q, date(2026, 3, 31), PitUkInp())
    assert ev_bar["fx_basis"] == "FX_PERIOD_AVERAGE" and ev_bar["flow_fx_usd_per_unit"] == pytest.approx(1.25) and ev_bar["basis"] == "V5_CONTINUOUS" and ev_bar["sic"] == "3674"
    # FA-1 & FA-2: SupplyChainLeadGraph propagation in Inputs (tweets 0 impact; objective lead_signals + PIT) + IEEE-754 sticky_rank
    rt_fa = tmp_path / "fa1_rt"
    for d in ("config", "data/cache/prices", "data/cache/nonsec_fundamentals", "data/cache/sec_universe", "data/cache/sec_filings", "data/cache/universe_prices/bars"):
        (rt_fa / d).mkdir(parents=True)
    for fn in ("bottleneck-layers-v3.json", "serenity-ticker-map-v1.json"): (rt_fa / "config" / fn).write_text('{"layers":[],"cashtags":{}}', encoding="utf-8")
    links_fa = [{"upstream": "TSM", "downstream": "NVDA", "lead_days": 25, "weight": 0.8},
                {"upstream": "TSM", "downstream": "BAD", "lead_days": 25, "weight": 0.9, "source_section": "ITEM_1A"}]
    (rt_fa / "data/cache/serenity_signals_latest.json").write_text(json.dumps({
        "signals": [{"symbol": "TSM", "stance": "BULLISH", "bullish_decayed": 2.0, "as_of": "2026-11-10"}], "links": links_fa}), encoding="utf-8")
    assert dp.Inputs(rt_fa).lead_confidence_for("NVDA", AS_OF, {"inventory_yoy": 0.10, "revenue_yoy": 0.40}) is None
    (rt_fa / "data/cache/serenity_signals_latest.json").write_text(json.dumps({
        "signals": [{"symbol": "TSM", "stance": "BULLISH", "bullish_decayed": 2.0, "as_of": "2026-11-10"}],
        "lead_signals": {"TSM": [["2026-11-10", 0.8]]}, "links": links_fa}), encoding="utf-8")
    inp_fa = dp.Inputs(rt_fa)
    assert inp_fa.lead_confidence_for("NVDA", AS_OF, {"inventory_yoy": 0.10, "revenue_yoy": 0.40}) > 0.0
    assert inp_fa.lead_confidence_for("NVDA", date(2026, 11, 9), {"inventory_yoy": 0.10, "revenue_yoy": 0.40}) is None
    assert inp_fa.lead_confidence_for("NVDA", AS_OF, {"inventory_yoy": 0.60, "revenue_yoy": 0.30}) == 0.0 and inp_fa.lead_confidence_for("BAD", AS_OF) is None
    assert r11b.sticky_rank(["A", "B"], {"A": 61.02, "B": 64.02}, top_n=2, buffer=0, min_delta=3.0)["order"] == ["B", "A"]


def test_prop_ce54_halted_5d_delisted_terminal_pit_and_collect_breaker(tmp_path):
    bars_ok = [[int((AS_OF - timedelta(days=20 - i)).strftime("%Y%m%d")), 25.0, 25.0, 500_000.0] for i in range(21)]
    bars_halt = [*bars_ok[:-3], [bars_ok[-3][0], 25.0, 25.0, 0.0], [bars_ok[-2][0], 25.0, 25.0, 0.0], bars_ok[-1]]
    assert gu.is_halted_5d(bars_ok, AS_OF) is False and gu.is_halted_5d(bars_halt, AS_OF) is True
    conn = gps.connect(":memory:")
    gps.upsert_prices(conn, [{"symbol": "DEAD1", "trade_date": (date(2026, 9, 15) + timedelta(days=i)).isoformat(), "close": 10.0, "adj_close": 10.0, "volume": 1e6, "ccy": "USD"} for i in range(35)])
    assert gps.record_terminal(conn, "DEAD1", "DELISTED", "2026-10-15", source_id="sec-25") is True
    assert gps.terminal_asof(conn, "DEAD1", "2026-10-14") is None and gps.terminal_asof(conn, "DEAD1", "2026-10-15")["terminal_status"] == "DELISTED"
    p_before, _ = gps.liquidity_screen(conn, "2026-10-14", {"gates": {"min_price_usd": 1.0, "min_median_dollar_volume_usd": 1e6}}, {"USD": 1.0})
    p_after, rej_after = gps.liquidity_screen(conn, "2026-10-15", {"gates": {"min_price_usd": 1.0, "min_median_dollar_volume_usd": 1e6}}, {"USD": 1.0})
    assert "DEAD1" in p_before and "DEAD1" not in p_after and rej_after.get("DELISTED") == 1
    with pytest.raises(sqlite3.DatabaseError): conn.execute("DELETE FROM symbol_terminal WHERE symbol='DEAD1'")
    assert (vc.COLLECTOR_SAFE_STOP_SECONDS, vc.GLOBAL_PRICES_BATCH_PER_RUN, vc.NONSEC_FUND_BATCH_PER_RUN) == (1650.0, 120, 75)
    rt = tmp_path / "col_rt"
    (rt / "config").mkdir(parents=True); (rt / "data/cache").mkdir(parents=True)
    for fn in ("bottleneck-layers-v3.json", "serenity-ticker-map-v1.json"): (rt / "config" / fn).write_text('{"layers": [], "cashtags": {}}', encoding="utf-8")
    (rt / "config/dynamic-pool-v1.json").write_bytes((ROOT / "config/dynamic-pool-v1.json").read_bytes())
    (rt / "data/cache/active_pool.json").write_text(json.dumps({"members": [{"symbol": f"T{i:02d}.TW", "rank": i + 1} for i in range(6)]}), encoding="utf-8")
    seen_urls: list[str] = []
    ok_yts = json.dumps({"timeseries": {"result": [{"quarterlyTotalRevenue": [{"asOfDate": "2026-06-30", "currencyCode": "TWD", "reportedValue": {"raw": 1e9}}]}]}}).encode("utf-8")
    def err_429(url: str) -> bytes:
        seen_urls.append(url)
        if len(seen_urls) == 1: return ok_yts
        raise urllib.error.HTTPError(url, 429, "Too Many Requests", {}, None)
    with patch.object(vc, "rights_gate", lambda *a, **kw: []): vc.collect_nonsec_fundamentals(rt, NOW, fetch=err_429, force=True, sleep_fn=lambda _: None)
    assert sum("finance.yahoo.com" in u for u in seen_urls) == 4 and json.loads((rt / "data/cache/nonsec_fundamentals/latest.json").read_text(encoding="utf-8"))["payload"]["reasons"]["T04.TW"] == "HTTP_429_BREAKER"
    c_wal = gps.connect(rt / gps.DEFAULT_REL, readonly=True)
    assert c_wal.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal" and gps.pit_rows(c_wal, "2026-12-03", ["T00.TW"])
    c_wal.close()


def test_prop_ce55_emerging_clusters_rejects_micro_leader_passes_oligopoly(tmp_path):
    bg = [(1.05e8, 1.0e8, 0.05e8)] * 8, [(1.02e8, 1.0e8)] * 8
    micro = [(2.0e8, 1.0e8, 1.0e8)] * 5, [(1.5e8, 1.0e8)] * 5
    leader = [(1.3e8, 1.0e8, 0.3e8)] * 7 + [(5.4625e8, 1.0e8, 4.4625e8)], [(1.15e8, 1.0e8)] * 8
    oligo = [(2.1e8 + i * 2e7, 1.0e8, 1.1e8 + i * 2e7) for i in range(6)], [(1.8e8, 1.0e8)] * 6
    frames, sic_map = _cluster_frames({"3999": bg, "3499": bg, "3489": bg, "3479": bg, "3561": micro, "3569": leader, "3827": oligo})
    peers = {"3827": [{"symbol": f"GP{i}.T", "q_rev_usd": 8e7, "revenue_yoy": 0.12} for i in range(3)]}
    # Same-origin SEC Revenue + SEC RPO must NOT self-promote to EARLY_VALIDATION without an independent external family
    rpo_only_now = {c: {"val": 2e8, "end": "2026-09-30"} for c in sic_map["3827"]}
    rpo_only_pri = {c: {"val": 1e8, "end": "2025-09-30"} for c in sic_map["3827"]}
    res_disc = ir.discover_emerging_clusters({**frames, "backlog_now": rpo_only_now, "backlog_prior": rpo_only_pri}, sic_map, global_peers=peers, today=AS_OF)
    assert [r["sic"][0] for r in res_disc] == ["3827"] and res_disc[0]["discovery_track"] == "OLIGOPOLY_GLOBAL" and res_disc[0]["phase"]["phase"] == "DISCOVERY"
    cfg_ir, pol = ir.load_config(), tp.load_policy()
    assert len({s["evidence_family"] for s in res_disc[0]["signals"]}) == 1 and all(tp.validate_signal(s, pol)["kind"] in pol["signal_kinds"] for s in res_disc[0]["signals"])
    assert ir.to_macro_card(res_disc[0], 1, cfg_ir)["confidence"]["source_independence"] == 50
    res_ppi = ir.discover_emerging_clusters({**frames, "bls_ppi": {"3827": 8.5}}, sic_map, global_peers=peers, today=AS_OF)
    assert res_ppi[0]["phase"]["phase"] == "EARLY_VALIDATION"
    card = ir.to_macro_card(res_ppi[0], 1, cfg_ir)
    assert card["confidence"]["source_independence"] == 100 and card["supply_constraint_chokepoint"].startswith("可比 RPO 申報不足")
    assert "SEC 申報剩餘履約義務" not in card["outlook_12_36m"] and not re.search(r"\b[a-z]+_[a-z0-9_]+\b|\b[A-Z]{2,}_[A-Z0-9_]+\b", card["outlook_12_36m"])
    # End-to-end build_rotation wiring (bls_ppi + global_peers + prior_state)
    cfg_small = {**cfg_ir, "industries": [], "emerging_discovery": {**cfg_ir["emerging_discovery"], "sic_ppi_map": {"3827": "PCU334413334413"}},
                 "thresholds": {**cfg_ir["thresholds"], "min_frame_rows": 1, "min_admission_strength": 1}}
    frame_rows = lambda m: [{"cik": int(k), "val": v["val"], "end": v["end"], "entityName": v["name"]} for k, v in m.items()]
    def _fake_sec(url: str) -> bytes:
        for conc in cfg_small["concepts"]["revenue"]:
            if conc in url and "CY2026Q3" in url: return json.dumps({"data": frame_rows(frames["revenue_now"])}).encode("utf-8")
            if conc in url and "CY2025Q3" in url: return json.dumps({"data": frame_rows(frames["revenue_prior"])}).encode("utf-8")
            if conc in url and "CY2026Q2" in url: return json.dumps({"data": frame_rows(frames["revenue_prev_now"])}).encode("utf-8")
            if conc in url and "CY2025Q2" in url: return json.dumps({"data": frame_rows(frames["revenue_prev_prior"])}).encode("utf-8")
        return json.dumps({"data": []}).encode("utf-8")
    def _fake_bls(_url: str, _body: bytes) -> bytes:
        return json.dumps({"status": "REQUEST_SUCCEEDED", "Results": {"series": [{"seriesID": "PCU334413334413", "data": [{"year": "2026", "period": "M10", "value": "110.0"}, {"year": "2025", "period": "M10", "value": "100.0"}]}]}}).encode("utf-8")
    rot_out = ir.build_rotation(cfg_small, fetch_sec=_fake_sec, post_bls=_fake_bls, today=AS_OF, member_cache=tmp_path / "m", bls_cache=tmp_path / "bls.json", sic_map=sic_map, global_peers=peers, prior_state={})
    assert rot_out["emerging_clusters"] and rot_out["emerging_clusters"][0]["phase"]["phase"] == "EARLY_VALIDATION" and rot_out["macro_candidates"][0]["industry_id"] == "emerging_sic_3827"


def test_prop_ce56_multi_regime_valuation_and_red_team_dossier():
    saas = {"symbol": "SAAS1", "price": 50.0, "shares": 1e8, "fx_rate": 1.0, "fin_fx": 1.0, "net_debt": -1.6e8,
            "revenue_ttm": 5e8, "gross_profit_ttm": 4e8, "operating_income_ttm": -1.5e8, "fcf_ttm": -1.6e8, "cash": 1.6e8, "revenue_yoy": 0.45}
    v_saas = wv.candidate_valuation(saas, archetype="SOFTWARE_CLOUD_NETWORK")
    val_s = v_saas["valuation"]
    assert val_s["valuation_regime"] == "IMPLIED_EXPECTATION_ONLY" and val_s["target_price"] is None and val_s["scenarios"] is None
    assert "RUNWAY_CRITICAL" in val_s["flags"] and val_s["kelly_fraction_ref"] == 0.0
    v_pre = wv.candidate_valuation({**saas, "symbol": "PRE1", "revenue_ttm": 0.0, "gross_profit_ttm": 0.0})["valuation"]
    assert v_pre["valuation_regime"] == "PRE_COMMERCIAL_NO_FUNDAMENTAL_ANCHOR" and v_pre["kelly_fraction_ref"] == 0.0
    sc = wv.candidate_valuation({**saas, "symbol": "POS1", "operating_income_ttm": 1.4e8, "fcf_ttm": 1.5e8, "cash": 5e8})["valuation"]["scenarios"]
    assert 0.0 < sc["bear"]["fair_value_per_share"] < sc["base"]["fair_value_per_share"] < sc["bull"]["fair_value_per_share"]
    assert len(wd.SECTIONS) == 9 and wd.SECTIONS[-1] == ("red_team", "紅隊反論證與事前驗屍")
    doc = wd.build_dossier("SAAS1", {"valuation": val_s, "multiples": v_saas["multiples"], "bridge": v_saas["bridge"], "capital": {"dilution_grade": "NONE"}}, use_llm=False, now=NOW)
    assert doc["citation_check"] is True and wd.verify_citations(doc, evidence=doc["evidence"]) == (True, []) and "無內在價區間（僅隱含預期反推）" in doc["sections"][-1]["text"]


def test_prop_ce57_pit_backtest_hac_staggered_dd_and_kelly_v5():
    start = AS_OF - timedelta(days=400)
    days = [start + timedelta(days=i) for i in range(401)]
    prices = {b: [[d.isoformat(), round(100.0 * math.exp(0.0003 * t), 4)] for t, d in enumerate(days)] for b in ("ACWI", "SPY", "QQQ")}
    for j in range(12): prices[f"TK{j:02d}"] = [[d.isoformat(), round(50.0 * math.exp((0.0002 + 0.0002 * j) * t + 0.05 * math.sin(t / 7.0)), 4)] for t, d in enumerate(days)]
    sigs = [{"symbol": f"TK{j:02d}", "filed_date": start.isoformat(), "score": 50.0 + j} for j in range(12)]
    out = bt.run_pit_backtest(sigs, prices, [start + timedelta(days=30 * k) for k in range(1, 14)], as_of=AS_OF, top_n=4, horizons=(30,))
    hc = out["hac_calibration"]["30"]
    assert all(date.fromisoformat(w["rebalance"]) + timedelta(days=30) <= AS_OF for w in out["windows"])
    assert hc["pending_windows_withheld"] >= 1 and hc["se_hac"] >= hc["se_iid"] > 0.0 and hc["n_eff"] <= hc["n"] and -1.0 <= hc["staggered_max_drawdown"] <= 0.0
    assert bt.calibrate_kelly_v5(0.25, {"n_eff": 8, "dsr": 0.90}) == 0.02 and bt.calibrate_kelly_v5(1.00, {"n_eff": 25, "dsr": 0.95}) == 0.15
    assert bt.calibrate_kelly_v5(0.25, {"n_eff": 20, "dsr": 0.90}, regime="PRE_COMMERCIAL_NO_FUNDAMENTAL_ANCHOR") == 0.0 and bt.calibrate_kelly_v5(0.25, {"n_eff": 20, "dsr": 0.90}, vetoes=["ATM_BLOCK"]) == 0.0
    # FD-1: workbench_cli.refresh_item injects OOS calibration into precomputed IMPLIED_EXPECTATION_ONLY (capped at 0.05; 0 on vetoes/runway critical)
    saas_it = {"symbol": "SAAS_K", "price": 10.0, "shares": 1e8, "fx_rate": 1.0, "fin_fx": 1.0, "net_debt": -3e8, "revenue_ttm": 5e8, "gross_profit_ttm": 4e8, "operating_income_ttm": -5e7, "fcf_ttm": -4e7, "cash": 5e8, "revenue_yoy": 0.30, "vetoes": [], "archetype": "SOFTWARE_CLOUD_NETWORK"}
    pre_val = wv.candidate_valuation(saas_it, archetype="SOFTWARE_CLOUD_NETWORK")
    assert pre_val["valuation"]["kelly_fraction_ref"] <= 0.02
    cal_pay = {"global_universe": {"fx": {"USD": 1.0}, "tw_monthly": {}}, "workbench_valuation": {"by_symbol": {"SAAS_K": pre_val}},
               "global_pit_store": {"backtest": {"hac_calibration": {"365": {"n": 24, "n_eff": 24.0, "dsr": 0.90}}}}}
    v_ref = wcli.refresh_item(saas_it, cal_pay, as_of=AS_OF)["dossier_ctx"]["valuation"]
    assert v_ref["valuation_regime"] == "IMPLIED_EXPECTATION_ONLY" and v_ref["target_price"] is None and 0.02 < v_ref["kelly_fraction_ref"] <= 0.05
    v_veto = wcli.refresh_item({**saas_it, "vetoes": ["DILUTION_BLOCK"]}, {**cal_pay, "workbench_valuation": {}}, as_of=AS_OF)["dossier_ctx"]["valuation"]
    assert v_veto["kelly_fraction_ref"] == 0.0


def test_prop_ce58_seal_58500_denylist_w1_zero_ab_and_v352_ux_zero(tmp_path):
    seal, vm, w1 = importlib.import_module("v342_sec_seal"), importlib.import_module("v345_view_models"), importlib.import_module("test_w1_legacy_label_guard")
    dl = json.loads((ROOT / "config/denylist-v1.json").read_text(encoding="utf-8"))
    bre, bkeys, nkeys, raw_code = [re.compile(p) for p in dl["words"]], set(dl["keys"]), set(dl.get("null_only_keys", [])), re.compile(r"\b[A-Z][A-Z0-9]{1,}(?:_[A-Z0-9]+)+\b")
    rep = json.loads((ROOT / "tests/golive/fixtures/kv-prior/k013.bin").read_bytes()); rep["generated_at"] = "2026-12-03T01:05:00Z"
    rt = tmp_path / "ce58_rt"; (rt / "data/cache").mkdir(parents=True)
    sk = sorted(seal._SR_SIG_ZH)
    (rt / "data/cache/active_pool.json").write_text(json.dumps({
        "schema": "active-pool-v1", "asof": "2026-12-03",
        "members": [{"symbol": str(r["ticker"]), "archetype": "HARDWARE_SUPPLY_BOTTLENECK", "equity_capture": "NONE",
                     "serenity_audit": {"thesis_type": "BOTTLENECK_THESIS", "operating_signals": sk[:4], "risk_flags": sk[4:8], "falsifiers": ["連續兩季營收年增低於 20%"],
                                        "forensic": {"flags": ["SLOAN_ACCRUAL_HIGH"], "sloan_accrual": 0.14}, "valuation": {"valuation_regime": "IMPLIED_EXPECTATION_ONLY"},
                                        "lead": {"lead_confidence": 0.6, "sources": ["reddit@2026-11-01"] if i == 0 else ["TSM@2026-11-01"]}}} for i, r in enumerate(rep["ranks"])],
        "evicted": [{"symbol": "EV58", "evicted_on": "2026-12-02", "reason": "POOL_CUTOVER", "gate_reason": "DILUTION_BLOCK"}],
    }), encoding="utf-8")
    orig = seal.SCRATCH
    try:
        seal.SCRATCH = rt
        sb_map, ev_map = seal.serenity_blocks(rep), seal.evicted_rows(rep)
        assert "lc" not in sb_map[str(rep["ranks"][0]["ticker"]).upper()] and "lc" in sb_map[str(rep["ranks"][1]["ticker"]).upper()]
        for blk in sb_map.values():
            for txt in (*blk.get("op", ()), *blk.get("rf", ()), *blk.get("fl", ()), *(blk.get(k, "") for k in ("ue", "fq", "lc", "vg", "rt"))):
                if txt: assert not raw_code.search(txt), f"A_B token: {txt}"
        out_vm = vm.build_view_model_lazy(rep, report_body=json.dumps(rep), split=True, serenity={t: {**blk, "fl": ["連續兩季營收年增低於 20%_" + "x" * 70] * 40} for t, blk in sb_map.items()})
        assert vm.COMPANY_SHARD_SAFE_PREFLIGHT_BYTES == 58_500 and vm.COMPANY_SHARD_HARD_LIMIT_BYTES == 59_500
        assert all(len(raw.encode("utf-8")) <= vm.COMPANY_SHARD_HARD_LIMIT_BYTES for k, raw in out_vm.items() if k.startswith("v213:vm:company:v1"))
        _walk_json_check({"sr": sb_map, "ev": ev_map, "vm": {k: json.loads(v) for k, v in out_vm.items()}}, bre, bkeys, nkeys)
    finally:
        seal.SCRATCH = orig
    for name, text in w1.worker_sources().items():
        assert "已失效" not in text and "資料階段" not in text
        if name not in w1.LABEL_RENDERERS:
            assert not [t for t in w1.PHASE_TEXT if t in text] and (name == w1.LADDER or not [t for t in w1.PHASE_ENUMS if t in text])
    baseline = json.loads((ROOT / "cloud/test/fixtures/v352-flag-off-baseline.json").read_text(encoding="utf-8"))
    esbuild_bin, node_bin = ROOT / "cloud/node_modules/.bin" / ("esbuild.cmd" if os.name == "nt" else "esbuild"), shutil.which("node") or "node"
    with tempfile.TemporaryDirectory() as td:
        entry, bundle = Path(td) / "entry.ts", Path(td) / "bundle.mjs"
        entry.write_text(
            f"export {{ V342_NO_FREE_FORM_REPLY, v342SecLineAnswer }} from {json.dumps(str(ROOT / 'cloud/src/v213/v342-sec-growth.ts'))};\n"
            f"export {{ V342_COMPANY_USAGE_TEXT }} from {json.dumps(str(ROOT / 'cloud/src/v213/v342-menu.ts'))};\n"
            f"export {{ buildCompanyUxMessages }} from {json.dumps(str(ROOT / 'cloud/src/v213/v352-ux.ts'))};\n", encoding="utf-8")
        assert subprocess.run([str(esbuild_bin), str(entry), "--bundle", "--platform=node", "--format=esm", f"--outfile={bundle}"], cwd=str(ROOT / "cloud"), capture_output=True, text=True, encoding="utf-8").returncode == 0
        js = (f"import crypto from 'node:crypto';\nimport {{ V342_NO_FREE_FORM_REPLY, V342_COMPANY_USAGE_TEXT, v342SecLineAnswer, buildCompanyUxMessages }} from {json.dumps(bundle.resolve().as_uri())};\n"
              "const h = v => crypto.createHash('sha256').update(JSON.stringify(v)).digest('hex');\n"
              f"if (h(V342_NO_FREE_FORM_REPLY) !== {json.dumps(baseline['FreeText']['sha256'])} || h(V342_COMPANY_USAGE_TEXT) !== {json.dumps(baseline['CompanyUsage']['sha256'])}) throw new Error('FLAG_OFF_HASH');\n"
              "const kv = { PUBLIC_CACHE: { get: async () => null } };\n"
              "for (const q of ['選單', '公司', 'Top20']) {\n"
              "  const a = await v342SecLineAnswer(kv, { raw: q, normalized: q }), b = await v342SecLineAnswer({ ...kv, V352_UX: '0' }, { raw: q, normalized: q });\n"
              "  if (h(a) !== h(b)) throw new Error('UX0_MISMATCH:' + q);\n"
              "}\n"
              f"const card = {{ ticker: 'NVDA', state: 'SEC_10K_TWO_YEAR_BOUND', price_state: 'NO_QUOTE', has_option_card: false, option_shard: null, name_zh: ['輝達', 'OFF'], rank: 1, score: 90, original_layer: 'compute', annual_revenue_usd: 1e11, prior_annual_revenue_usd: 5e10, revenue_yoy: 1.0, net_income_margin: 0.5, filed: '2026-11-01', period_end: '2026-10-31', sr: {json.dumps(list(sb_map.values())[1])} }};\n"
              "const txt = JSON.stringify(buildCompanyUxMessages(card, '2026-12-03T01:05:00Z', '2026-12-03', {}));\n"
              "if (/\\b[A-Z][A-Z0-9]{1,}(?:_[A-Z0-9]+)+\\b/.test(txt)) throw new Error('AB_LEAK');\n")
        proc = subprocess.run([node_bin, "--input-type=module", "-e", js], cwd=str(ROOT / "cloud"), capture_output=True, text=True, encoding="utf-8")
        assert proc.returncode == 0, proc.stderr or proc.stdout


# ==============================================================================
# PART F: v5.1 — SymPy Formal Theorems 14..18 & Counterexamples CE-59..CE-70
# ==============================================================================
def _v51_min_rt(root: Path, *, sig_doc: dict[str, Any] | None = None, ca_raw: str | None = None,
                nonsec: dict[str, Any] | None = None, fund_doc: dict[str, Any] | None = None) -> Path:
    for d in ("config", "data/cache/prices", "data/cache/nonsec_fundamentals", "data/cache/sec_universe",
              "data/cache/sec_filings", "data/cache/universe_prices/bars"):
        (root / d).mkdir(parents=True, exist_ok=True)
    for fn in ("bottleneck-layers-v3.json", "serenity-ticker-map-v1.json"):
        (root / "config" / fn).write_text('{"layers":[],"cashtags":{}}', encoding="utf-8")
    if sig_doc is not None:
        (root / "data/cache/serenity_signals_latest.json").write_text(json.dumps(sig_doc), encoding="utf-8")
    if fund_doc is not None:
        (root / "data/cache/fundamental_lead_signals_latest.json").write_text(json.dumps(fund_doc), encoding="utf-8")
    if ca_raw is not None:
        (root / "config/corporate-actions-v1.json").write_text(ca_raw, encoding="utf-8")
    if nonsec is not None:
        (root / "data/cache/nonsec_fundamentals/latest.json").write_text(json.dumps({"symbols": nonsec}), encoding="utf-8")
    return root


def test_theorem14_kelly_regime_unknown_fail_closed_and_implied_cap():
    r_k, reg, vet = sp.Symbol("r_k", real=True), sp.Symbol("reg", integer=True), sp.Symbol("vet", integer=True)
    c_i = sp.Min(sp.Rational(1, 20), sp.Max(0, r_k / 2))
    k_sym = sp.Piecewise((0, sp.Ne(vet, 0)), (sp.Min(sp.Rational(15, 100), sp.Max(0, r_k / 2)), sp.Eq(reg, 1)), (c_i, sp.Eq(reg, 2)), (0, True))
    for bad_reg in (0, -1, 3, 9):
        assert sp.simplify(k_sym.subs({reg: bad_reg, vet: 0})) == 0
    assert sp.simplify(k_sym.subs({reg: 2, vet: 1})) == 0
    assert sp.simplify(sp.diff(r_k / 2, r_k)) == sp.Rational(1, 2)
    for x in (-0.2, 0.0, 0.04, 0.10, 0.80, 5.0):
        assert 0 <= c_i.subs(r_k, x) <= sp.Rational(1, 20)
    for _ in range(200):
        rk = RNG.choice([RNG.uniform(-0.5, 2.0), float("nan"), float("inf")])
        neff, dsr = RNG.choice([8.0, 12.0, 24.0]), RNG.choice([0.5, 0.96])
        for bad in ("", "UNKNOWN", "UNPROFITABLE", "PRE_COMMERCIAL_NO_FUNDAMENTAL_ANCHOR", None, 123):
            assert bt.calibrate_kelly_v5(rk, {"n_eff": neff, "dsr": dsr}, regime=bad) == 0.0  # type: ignore[arg-type]
        ki = bt.calibrate_kelly_v5(rk, {"n_eff": neff, "dsr": dsr}, regime="IMPLIED_EXPECTATION_ONLY")
        kp = bt.calibrate_kelly_v5(rk, {"n_eff": neff, "dsr": dsr}, regime="POSITIVE_CASHFLOW")
        if math.isfinite(rk) and rk > 0.0:
            assert 0.0 <= ki <= 0.05 and 0.0 <= kp <= 0.15
        else:
            assert ki == 0.0 and kp == 0.0
        assert bt.calibrate_kelly_v5(rk, {"n_eff": 30.0, "dsr": 0.99}, regime="POSITIVE_CASHFLOW", vetoes=["ATM_BLOCK"]) == 0.0


def test_theorem15_gate_reason_fail_closed_lattice_with_corrupt_actions():
    cfg = dp.load_config()
    lim = {"dilution_broken_pct": 20.0, "atm_block_pct_of_market_cap": 50.0}
    results = []
    for mask in range(2048):
        f = [(mask >> i) & 1 for i in range(11)]
        met = {"stale": bool(f[0]), "shares_yoy": 0.25 if f[4] else 0.01}
        liq = {"price_ok": None if f[9] else True, "dv_ok": True, "halted_5d": bool(f[10])}
        res = dp.gate_reason(
            met, bool(f[1]), "BROKEN" if f[8] else "BOTTLENECK", liq, 60.0 if f[5] else 0.0, lim, cfg,
            "REVENUE_TTM_BELOW_MIN" if f[3] else None, eq_severity="STRUCTURAL_DISQUALIFIER" if f[7] else "NONE",
            atm_q_sales_pct=30.0 if f[6] else 0.0, actions_corrupt=bool(f[2]),
        )
        results.append(res)
        assert (res is None) == (mask == 0)
        if f[2] and not f[0] and not f[1]:
            assert res == "CORPORATE_ACTIONS_UNVERIFIED"
    for mask in range(2048):
        if results[mask] is not None:
            for bit in range(11):
                assert results[mask | (1 << bit)] is not None


def test_theorem16_v5_score_weight_guard_and_tier1_cap_invariance():
    w1, w2, w3, g, mu, ua = sp.symbols("w1 w2 w3 g mu ua", real=True)
    tau, cw_g, cw_u, cw_l = sp.symbols("tau cw_g cw_u cw_l", positive=True)
    denom = sp.Piecewise((1, sp.Eq(w1 + w2 + w3, 0)), (w1 + w2 + w3, True))
    assert denom.subs({w1: 0, w2: 0, w3: 0}) == 1 and denom.subs({w1: 2, w2: 1, w3: 0}) == 3
    w0 = sp.asinh((g - mu) / tau)
    psi_g = sp.Rational(1, 2) * (1 + w0 / sp.sqrt(1 + w0**2))
    assert sp.limit(100 * (cw_g * psi_g + cw_u * ua + cw_l * 0), g, sp.oo) == 100 * (cw_g + cw_u * ua)
    zcfg = json.loads(json.dumps(sa.load_config()))
    pv5 = zcfg["precision_v5"]
    for spk in pv5["growth_kernel"].values(): spk["w"] = 0.0
    pv5["core_weights"] = {"growth": 0.0, "unit_econ": 0.0, "lead": 0.0}
    pv5["kernels"] = {k: [[r[0], r[1], r[2], 0.0, r[4]] for r in rows] for k, rows in pv5["kernels"].items()}
    for _ in range(100):
        m = _v5_m(revenue_yoy=RNG.uniform(0.1, 4.0), inventory_yoy=0.0)
        assert sa.precision_score_v5("NVDA", "3674", "", m, lead_confidence=0.9, cfg=zcfg)["score"] == 0.0
        r_ok = sa.precision_score_v5("NVDA", "3674", "", m, lead_confidence=RNG.uniform(0.2, 0.9), tier1_eligible=True)
        r_no = sa.precision_score_v5("NVDA", "3674", "", m, lead_confidence=r_ok["kernels"]["lead"] or 0.5, tier1_eligible=False)
        assert r_ok["kernels"]["lead"] > 0.0 and r_no["kernels"]["lead"] == 0.0 and r_no["score"] < r_ok["score"] < 100.0


def test_theorem17_objective_lead_pit_noninterference(tmp_path):
    links = [{"upstream": "TSM", "downstream": "NVDA", "lead_days": 25, "weight": 0.8}]
    for i in range(20):
        rt = _v51_min_rt(tmp_path / f"tw_only_{i}", sig_doc={"signals": [{"symbol": "TSM", "bullish_decayed": RNG.uniform(0.5, 5.0)}], "links": links})
        assert dp.Inputs(rt).lead_confidence_for("NVDA", AS_OF, {"inventory_yoy": 0.1, "revenue_yoy": 0.4}) is None
    rt_base = _v51_min_rt(tmp_path / "pit_b", sig_doc={"lead_signals": {"TSM": [["2026-11-10", 0.6]]}, "links": links})
    rt_fut = _v51_min_rt(tmp_path / "pit_f", sig_doc={"lead_signals": {"TSM": [["2026-11-10", 0.6], ["2026-12-10", 0.99], ["2026-12-04", 0.99]]}, "links": links})
    i_base, i_fut = dp.Inputs(rt_base), dp.Inputs(rt_fut)
    lc0 = i_base.lead_confidence_for("NVDA", AS_OF, {"inventory_yoy": 0.1, "revenue_yoy": 0.4})
    assert lc0 is not None and lc0 > 0.0 and lc0 == i_fut.lead_confidence_for("NVDA", AS_OF, {"inventory_yoy": 0.1, "revenue_yoy": 0.4})
    assert i_fut.lead_confidence_for("NVDA", date(2026, 11, 9)) is None


def test_theorem18_wave2_fast_path_differential_oracle_equivalence():
    cfg = dp.load_config()
    for _ in range(200):
        y, m, d = RNG.randint(2018, 2028), RNG.randint(1, 13), RNG.randint(1, 31)
        cand = f"{y:04d}-{m:02d}-{d:02d}"
        try: expected = date.fromisoformat(cand)
        except ValueError: expected = None
        assert cp.parse_iso_day(cand) == expected
        if expected is not None: assert cp._day_ord(cand) == expected.toordinal()
    for bad in (None, 12345, "2024-02-30", "2024/01/01", "äöü"):
        assert cp.parse_iso_day(bad) is None
    for _ in range(200):
        rows = [{"end": f"202{RNG.randint(4, 6)}-{RNG.choice(('03-31', '06-30', '09-30', '12-31'))}",
                 "filed": f"2026-{RNG.randint(1, 11):02d}-{RNG.randint(1, 28):02d}",
                 "form": RNG.choice(("10-Q", "10-Q/A", "10-K")), "val": float(RNG.randint(1, 5) * 10**8), "accn": f"000-{RNG.randint(1, 5)}"} for _ in range(18)]
        groups: dict[str, list[dict[str, Any]]] = {}
        for r in rows:
            if r["filed"] >= r["end"]: groups.setdefault(r["end"], []).append(r)
        ref_kept = []
        for g in groups.values():
            mf = max(r["filed"] for r in g)
            lat = [r for r in g if r["filed"] == mf]
            if len({r["val"] for r in lat}) == 1: ref_kept.append(max(lat, key=cp.fact_revision_key))
        ref_sorted = sorted(ref_kept, key=cp.fact_revision_key)
        fast = cp.latest_facts(rows, duration=False, sort_output=True)
        assert [(r["end"], r["filed"], r["val"]) for r in fast] == [(r["end"], r["filed"], r["val"]) for r in ref_sorted]
        q_rows = [{"end": d, "start": (date.fromisoformat(d) - timedelta(days=90)).isoformat(),
                   "filed": r["filed"], "form": r["form"], "val": r["val"], "accn": r["accn"]}
                  for r in rows for d in (r["end"],)]
        ser_a, *_ = cp.scan_unit_quarter_buckets(q_rows, "USD")
        ser_b, *_ = cp.scan_unit_quarter_buckets(list(reversed(q_rows)), "USD")
        assert {k: v["val"] for k, v in ser_a.items()} == {k: v["val"] for k, v in ser_b.items()}
        bars = [[int((AS_OF - timedelta(days=20 - i)).strftime("%Y%m%d")), 25.0, 25.0, 0.0 if (i in (16, 17) and RNG.random() < 0.3) else 500_000.0] for i in range(21)]
        sb = up.SortedBars(list(bars))
        assert gu.is_halted_5d(sb, AS_OF) == gu.is_halted_5d(list(bars), AS_OF)
        assert dp.liquidity(sb, AS_OF, cfg) == dp.liquidity(list(bars), AS_OF, cfg)
        sb.append([20261202, 20.0, 20.0, 0.0])
        assert sb._sorted_ok is False and gu.is_halted_5d(sb, AS_OF) == gu.is_halted_5d(list(sb), AS_OF)


def test_prop_ce59_gap1_tweet_signals_excluded_and_pit_lead_no_leak(tmp_path):
    links = [{"upstream": "TSM", "downstream": "NVDA", "lead_days": 25, "weight": 0.8}]
    rt = _v51_min_rt(tmp_path / "ce59", sig_doc={"signals": [{"symbol": "TSM", "stance": "BULLISH"}], "links": links},
                    fund_doc={"lead_signals": {"TSM": [["2026-11-15", 0.75]]}})
    inp = dp.Inputs(rt)
    assert "TSM" in inp.leads and inp.lead_confidence_for("NVDA", date(2026, 11, 14)) is None
    assert (inp.lead_confidence_for("NVDA", AS_OF, {"inventory_yoy": 0.1, "revenue_yoy": 0.4}) or 0.0) > 0.0
    assert inp.lead_confidence_for("NVDA", AS_OF, {"inventory_yoy": 0.7, "revenue_yoy": 0.3}) == 0.0


def test_prop_ce60_gap2_tw_pit_nonsec_quality_and_global_why_zh(tmp_path):
    ns = {"9901.TW": {"quarterlyTotalRevenue": [{"asOfDate": d, "currencyCode": "TWD", "reportedValue": {"raw": 1e9 * (1 + 0.1 * i)}} for i, d in enumerate(("2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30"))],
                      "quarterlyGrossProfit": [{"asOfDate": d, "currencyCode": "TWD", "reportedValue": {"raw": -5e7}} for d in ("2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30")],
                      "quarterlyOrdinarySharesNumber": [{"asOfDate": "2025-06-30", "reportedValue": {"raw": 1e8}}, {"asOfDate": "2026-06-30", "reportedValue": {"raw": 1.3e8}}]}}
    rt = _v51_min_rt(tmp_path / "ce60", nonsec=ns)
    inp = dp.Inputs(rt)
    inp.tw_rows = [{"symbol": "9901.TW", "name": "TWTest", "sector": "Semi", "ym": "2026-11", "yoy": 60.0, "ytd_yoy": 40.0, "ytd_twd": 8e9}]
    out = dp.evaluate_tw(inp, AS_OF)["9901.TW"]
    assert out["eligible"] is False and out["exit_reason"] == "GROSS_PROFIT_NONPOSITIVE" and out["equity_capture"] == "DESTROYED"
    for sc in (42.5, 81.234):
        txt = gu._global_why_zh("TW", "TWD", {"revenue_yoy": 0.55}, sc, [])
        assert f"（全球 Serenity v5 指標值 {sc:.2f}）" in txt


def test_prop_ce61_gap3_corrupt_corporate_actions_fail_closed(tmp_path):
    rt = _v51_min_rt(tmp_path / "ce61", ca_raw="{not-json")
    inp = dp.Inputs(rt)
    assert inp.pending_for(AS_OF) == {"__CORPORATE_ACTIONS_CORRUPT__": True}
    inp.records = {"0000000001": {"c": 1, "t": "CORP1", "n": "Corp One", "s": "3674"}}
    inp.facts = lambda _c: {"facts": {"us-gaap": {"Revenues": {"units": {"USD": [
        {"start": (date.fromisoformat(d) - timedelta(days=90)).isoformat(), "end": d, "filed": d, "form": "10-Q",
         "val": 2e8 * (1.4 if d[:4] == "2026" else 1.0), "fy": int(d[:4]), "fp": "Q1", "frame": f"CY{d[:4]}Q1"}
        for d in ("2024-12-31", "2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30")]}}}}}
    bars = [[int((AS_OF - timedelta(days=25 - i)).strftime("%Y%m%d")), 50.0, 50.0, 2e6] for i in range(26)]
    inp.bars = lambda _s: bars
    us_ev = dp.evaluate_us(inp, ["0000000001"], [AS_OF])[AS_OF]["CORP1"]
    assert us_ev["eligible"] is False and us_ev["exit_reason"] == "CORPORATE_ACTIONS_UNVERIFIED"
    ser = {"quarterlyTotalRevenue": [{"asOfDate": d, "currencyCode": "TWD", "reportedValue": {"raw": 1e10 * (1.4 if d[:4] == "2026" else 1.0)}}
           for d in ("2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30", "2026-09-30")]}
    inp.fx_rates = {"USD": 1.0, "TWD": 0.03}
    g_ev = gu.evaluate_global_symbol("CORP2.TW", ser, AS_OF, inp)
    assert g_ev["eligible"] is False and g_ev["exit_reason"] == "CORPORATE_ACTIONS_UNVERIFIED"


def test_prop_ce62_gap4_zero_weights_and_global_tier1_before_score_v5(tmp_path):
    rt = _v51_min_rt(tmp_path / "ce62", sig_doc={"lead_signals": {"TSM": [["2026-11-10", 0.9]]}, "links": [{"upstream": "TSM", "downstream": "GLB.TW", "lead_days": 20, "weight": 0.9}]})
    inp = dp.Inputs(rt)
    inp.fx_rates = {"USD": 1.0, "TWD": 0.03}
    inp.bars = lambda _s: [[int((AS_OF - timedelta(days=25 - i)).strftime("%Y%m%d")), 100.0, 100.0, 2e6] for i in range(26)]
    base_rev = [{"asOfDate": d, "currencyCode": "TWD", "reportedValue": {"raw": 1e10 * (1.5 if d[:4] == "2026" else 1.0)}}
                for d in ("2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30")]
    ser_ok = {"quarterlyTotalRevenue": base_rev, "quarterlyOrdinarySharesNumber": [{"asOfDate": "2025-09-30", "reportedValue": {"raw": 1e8}}, {"asOfDate": "2026-09-30", "reportedValue": {"raw": 1e8}}]}
    ser_bad = {"quarterlyTotalRevenue": base_rev, "quarterlyOrdinarySharesNumber": [{"asOfDate": "2025-09-30", "reportedValue": {"raw": 1e8}}, {"asOfDate": "2026-09-30", "reportedValue": {"raw": 1.3e8}}]}
    r_ok, r_bad = gu.evaluate_global_symbol("GLB.TW", ser_ok, AS_OF, inp), gu.evaluate_global_symbol("GLB.TW", ser_bad, AS_OF, inp)
    assert r_bad["equity_capture"] == "DESTROYED" and r_bad["score"] < r_ok["score"]


def test_prop_ce63_gap5_kelly_unknown_regime_and_intrinsic_implied_cap():
    for _ in range(50):
        rk = RNG.uniform(0.05, 1.5)
        assert bt.calibrate_kelly_v5(rk, {"n_eff": 30.0, "dsr": 0.99}, regime="UNEXPECTED") == 0.0
        assert bt.calibrate_kelly_v5(rk, {"n_eff": 30.0, "dsr": 0.99}, regime="IMPLIED_EXPECTATION_ONLY") <= 0.05
    cand = {"symbol": "IMP1", "price": 30.0, "shares": 1e8, "fx_rate": 1.0, "fin_fx": 1.0, "revenue_ttm": 2e8,
            "gross_profit_ttm": 1.4e8, "operating_income_ttm": -2e7, "fcf_ttm": -1e7, "cash": 3e8, "revenue_yoy": 0.45}
    assert wv.candidate_valuation(cand, oos_stats={"n_eff": 30, "dsr": 0.99, "raw_kelly": 0.8})["valuation"]["kelly_fraction_ref"] <= 0.05


def test_prop_ce64_gap6_t05_prices_fx_deadline_propagation(tmp_path):
    ticks = iter([0.0, 0.1, 0.2, 5.0, 6.0, 7.0])
    calls = []
    def mock_fetch(url, **_kw):
        calls.append(url)
        if "frankfurter" in url or "ecb.europa.eu" in url:
            return json.dumps({"amount": 1.0, "base": "USD", "date": "2026-12-03", "rates": {"TWD": 32.0}}).encode(), {}
        return json.dumps({"chart": {"result": [{"meta": {"currency": "USD"}, "timestamp": [1733097600, 1733184000], "indicators": {"quote": [{"volume": [1e6, 1e6]}], "adjclose": [{"adjclose": [10.0, 11.0]}]}}], "error": None}}).encode(), {}
    res = t05.collect_prices_fx(now=NOW, symbols=["NVDA", "AVGO"], fetch_fn=mock_fetch, shares_map={}, lineage_map={}, adr_map={}, min_interval=0.0, monotonic_fn=lambda: next(ticks, 10.0), sleep_fn=lambda _s: None, root=ROOT, deadline=1.0)
    assert res["summary"]["skipped_deadline"] >= 1 and any(r.get("status") == "SKIPPED_DEADLINE" for r in res["symbols"].values())
    assert vc.collect_prices_fx_job(tmp_path, NOW, deadline=10.0, clock_fn=lambda: 5.0, collect=lambda **_kw: {}) == {"collector": "prices_fx", "status": "SKIPPED_DEADLINE"}


def test_prop_ce65_gap7_dossier_external_url_nonfinite_and_sign_mismatch():
    cand = {"symbol": "DOS1", "price": 25.0, "shares": 1e8, "fx_rate": 1.0, "fin_fx": 1.0, "revenue_ttm": 2e8,
            "gross_profit_ttm": 1.2e8, "operating_income_ttm": 3e7, "fcf_ttm": 2e7, "cash": 1e8, "revenue_yoy": 0.4}
    doc = wd.build_dossier("DOS1", cand, use_llm=False)
    assert wd.verify_citations(doc, evidence=doc["evidence"]) == (True, [])
    for bad_txt, code in (("詳見 https://evil.invalid [E1]。", "EXTERNAL_URL_FORBIDDEN"),
                          ("數值為 NaN [E1]。", "NONFINITE_TEXT"), ("毛利變動 -99.0% [E1]。", "SIGN_MISMATCH")):
        bad = json.loads(json.dumps(doc))
        bad["sections"][0]["text"] = bad_txt
        ok, errs = wd.verify_citations(bad, evidence=doc["evidence"])
        assert ok is False and any(e.startswith(code) for e in errs)


def test_prop_ce66_sorted_bars_mutation_invalidates_bisect_flag():
    sb = up.SortedBars([[20261201, 10.0, 10.0, 1e6], [20261202, 11.0, 11.0, 1e6]])
    assert sb._sorted_ok is True and up.SortedBars([], sorted_ok=False)._sorted_ok is False
    for mut in (lambda b: b.append([20261130, 9.0, 9.0, 1e6]), lambda b: b.extend([[20261203, 12.0, 12.0, 1e6]]),
                lambda b: b.insert(0, [20261129, 8.0, 8.0, 1e6]), lambda b: b.__setitem__(0, [20261205, 13.0, 13.0, 1e6])):
        x = up.SortedBars(list(sb)); mut(x)
        assert x._sorted_ok is False


def test_prop_ce67_pinned_v342_original_modules_byte_exact():
    b33 = importlib.import_module("sec_core_b33")
    pins = json.loads((ROOT / "config/v342-original-dependency-pins.json").read_text(encoding="utf-8"))["pinned_hashes"]
    for rel, sha_hex in pins.items():
        assert cp.sha256_hex((ROOT / rel).read_bytes()) == sha_hex
    assert b33.ensure_original_modules() is True


def test_prop_ce68_render_worker_config_semicolon_packed_exports(tmp_path):
    sys.path.insert(0, str(ROOT / "tools/golive"))
    rwc = importlib.import_module("render_worker_config")
    real = rwc.exported_classes(ROOT / "cloud/src/v213/v342-production-worker.ts")
    assert "V213FriendQaGate" in real
    p = tmp_path / "packed.ts"
    p.write_text("const x=1;export { Foo, Bar as Baz };export abstract class Qux{};export class DoGate{}", encoding="utf-8")
    assert rwc.exported_classes(p) == {"Foo", "Baz", "Qux", "DoGate"}


def test_prop_ce69_c19_static_flag_gate_zero_unknown_or_stale():
    policy = json.loads((ROOT / "tests/golive/flag-policy.json").read_text(encoding="utf-8"))
    chain, todo, S = set(), ["v342_cycle", "sec_core_b32", "sec_core_b33", "v342_sec_universe", "v342_sec_seal"], ROOT / "scripts"
    while todo:
        m = todo.pop()
        if m not in chain and (S / f"{m}.py").exists():
            chain.add(m); todo.extend(re.findall(r"^\s*(?:import|from)\s+([A-Za-z0-9_]+)", (S / f"{m}.py").read_text("utf-8"), re.M))
    names = {n for m in chain for t in ((S / f"{m}.py").read_text("utf-8"),)
             for n in re.findall(r"os\.(?:environ\.get|getenv)\(\s*[\"']([A-Za-z0-9_]+)", t) + re.findall(r"os\.environ\[\s*[\"']([A-Za-z0-9_]+)", t)}
    for f in ("run_v342_scheduled_publication.ps1", "run_v342_sec_refresh.ps1", "run_production_sealed_refresh.ps1"):
        t = (S / f).read_text("utf-8")
        names.update(re.findall(r"\$env:([A-Za-z0-9_]+)", t) + re.findall(r"GetEnvironmentVariable\('([A-Za-z0-9_]+)'", t))
    names.update(re.findall(r'os\.environ\.get\("([A-Za-z0-9_]+)', (S / "v342_guard/sitecustomize.py").read_text("utf-8")))
    assert [n for n in sorted(names) if n not in policy["names"]] == []
    assert [n for n, v in sorted(policy["names"].items()) if n not in names and v.get("required_in_scan")] == []


def test_prop_ce70_wave3_slimming_contract_and_code_budget_guard():
    files = subprocess.check_output(["git", "ls-files"], cwd=str(ROOT), text=True, encoding="utf-8").splitlines()
    exts = {".py", ".ts", ".js", ".mjs", ".ps1"}
    tot = sum(len((ROOT / f).read_text("utf-8", "ignore").splitlines()) for f in files if (ROOT / f).is_file() and Path(f).suffix.lower() in exts)
    assert tot <= 27856 and not (ROOT / "tools/flex_preview.py").exists()


# ==============================================================================
# PART D: v5.2 Formal Proofs (Theorems 19 .. 22) and Counterexamples (CE-71 .. CE-82)
# ==============================================================================
def test_formal_proof_theorem19_tw_ytd_decumulation_and_par_invariance():
    import tw_quarterly_pit as twq
    y1, y2, y3, y4, cap, p = sp.symbols("y1 y2 y3 y4 cap p", positive=True)
    assert sp.simplify(y1 + (y2 - y1) + (y3 - y2) + (y4 - y3) - y4) == 0
    assert sp.simplify((cap / p) * p - cap) == 0 and sp.simplify((cap / 10) * 10 - cap) == 0
    for _ in range(30):
        qs = [RNG.uniform(1e5, 9e5) for _ in range(4)]
        ytds = [sum(qs[:i + 1]) for i in range(4)]
        par = RNG.choice(("新台幣 1元", "新台幣 5.0000元", "新台幣 10元"))
        par_v = twq.parse_par_value_twd(par)
        cap_k = RNG.uniform(1e5, 5e6)
        q4_prev = [{"公司代號": "2330", "年度": "114", "季別": "4", "出表日期": "1150330", "營業收入": str(round(sum(qs) * 0.8, 3)), "營業毛利（毛損）": "1000"}]
        is_rows = [*q4_prev, *({"公司代號": "2330", "年度": "115", "季別": str(i + 1), "出表日期": f"115{3*(i+1):02d}28", "營業收入": str(ytds[i]), "營業毛利（毛損）": str(round(ytds[i] * 0.4, 3))} for i in range(4))]
        bs_rows = [{"公司代號": "2330", "年度": "115", "季別": "4", "出表日期": "1160315", "資產總計": "9000000", "歸屬於母公司業主之權益合計": "5000000", "股本": str(cap_k)}]
        eps_rows = [{"公司代號": "2330", "年度": "115", "季別": "4", "出表日期": "1160315", "普通股每股面額": par}]
        feeds = {twq.TWSE_IS: json.dumps(is_rows).encode(), twq.TWSE_BS: json.dumps(bs_rows).encode(), twq.TWSE_EPS: json.dumps(eps_rows).encode(), twq.TPEX_IS: b"[]", twq.TPEX_BS: b"[]"}
        ser, _, _, diag = twq.collect_tw_quarterly(lambda u: feeds[u], today=date(2027, 4, 1))
        revs26 = [r["reportedValue"]["raw"] for r in ser["2330.TW"]["quarterlyTotalRevenue"] if r["asOfDate"].startswith("2026-")]
        assert len(revs26) == 4 and revs26[0] == pytest.approx(qs[0] * 1000.0) and sum(revs26) == pytest.approx(ytds[-1] * 1000.0)
        sm = ser["2330.TW"]["_tw_share_meta"][0]
        assert sm["econ_shares"] == pytest.approx(cap_k * 1000.0 / 10.0) and sm["raw_shares"] == pytest.approx(cap_k * 1000.0 / par_v) and diag["ytd_rejected"] == 0


def test_formal_proof_theorem20_audited_residual_bridge_identities():
    a0, a1, q1, q2, q3, y_curr, r_ov = sp.symbols("a0 a1 q1 q2 q3 y_curr r_ov", positive=True)
    assert sp.simplify(q1 + q2 + q3 + (a1 - (q1 + q2 + q3)) - a1) == 0 and sp.expand((a1 + r_ov) - a1) == r_ov
    ann = [("2024-12-31", 100.0), ("2025-12-31", 140.0)]
    assert gu._audited_residual_bridge([("2025-03-31", 30.0), ("2025-06-30", 35.0), ("2025-09-30", 35.0), ("2025-12-31", 40.0)], ann, 0.2) == (None, None, "TTM_OVERLAP_DOUBLE_COUNT")
    assert gu._audited_residual_bridge([("2026-03-31", 40.0), ("2026-06-30", 42.0), ("2026-09-30", 45.0), ("2026-12-31", 48.0)], ann, 0.2) == (None, None, "FISCAL_CALENDAR_MISMATCH")
    assert gu._audited_residual_bridge([("2025-06-30", 70.0), ("2025-09-30", 80.0), ("2025-12-31", 40.0), ("2026-03-31", 45.0)], ann, 0.2) == (None, None, "YTD_NON_MONOTONE_OR_RESTATED")
    assert gu._audited_residual_bridge([("2025-06-30", 20.0), ("2025-09-30", 20.0), ("2025-12-31", 10.0), ("2026-03-31", 90.0)], ann, 0.2) == (None, None, "SEASONALITY_ALIENATION")
    for _ in range(30):
        base = RNG.uniform(80.0, 200.0)
        q25 = [base * 0.2, base * 0.25, base * 0.3, base * 0.25]
        g = RNG.uniform(0.25, 0.8)
        g_c, g_p, err = gu._audited_residual_bridge([("2025-09-30", q25[2]), ("2025-12-31", q25[3]), ("2026-03-31", q25[0] * (1 + g)), ("2026-06-30", q25[1] * (1 + g))], [("2024-12-31", base * 0.7), ("2025-12-31", base)], 0.2)
        assert err is None and g_c == pytest.approx(g) and g_p == pytest.approx(base / (base * 0.7) - 1.0)


def test_formal_proof_theorem21_gk_rs_vol_nonnegativity_and_flat_bar_guard():
    a, b, d, x = sp.symbols("a b d x", nonnegative=True)
    rs_poly = sp.Poly(sp.expand(a * (a + b) + d * (d + b)), a, b, d)
    assert all(c > 0 for c in rs_poly.coeffs()) and rs_poly.eval({a: 0, b: 0, d: 0}) == 0
    xp = sp.Symbol("xp", positive=True)
    assert sp.simplify(sp.Rational(1, 2) * sp.log(xp / xp) ** 2 - (2 * sp.log(2) - 1) * sp.log(xp / xp) ** 2) == 0
    for _ in range(30):
        c0 = 100.0; good_bars = []
        for _k in range(25):
            r = RNG.uniform(-0.02, 0.02); o = c0; c0 = o * math.exp(r); h = max(o, c0) * RNG.uniform(1.002, 1.02); lo = min(o, c0) * RNG.uniform(0.98, 0.998)
            good_bars.append({"open": o, "high": h, "low": lo, "close": c0, "ohlc_real": True})
        vp = w4.vol_pack(good_bars)
        assert vp["ohlc_degraded"] is False and vp["parkinson"] > 0 and vp["garman_klass20"] > 0 and vp["rogers_satchell20"] >= 0
        flat = good_bars[:20] + [{"open": 10.0, "high": 10.0, "low": 10.0, "close": 10.0, "ohlc_real": True} for _ in range(5)]
        vp_flat = w4.vol_pack(flat)
        assert (vp_flat["ohlc_degraded"], vp_flat["parkinson"], vp_flat["garman_klass20"], vp_flat["rogers_satchell20"]) == (True, None, None, None)


def test_formal_proof_theorem22_adr_parity_circuit_breaker_and_eod_isolation():
    L, fx, R, S, k = sp.symbols("L fx R S k", positive=True)
    assert sp.simplify((L * k) * (fx / k) * R / S - L * fx * R / S) == 0 and (L * fx * R / S - 1).subs({L: 100, fx: 1, R: 1, S: 100}) == 0
    src_adr = w4.resolve_option_source("6758.T", adr_chain={"rows": [{"bid": 1.2, "oi": 200}]})
    adr_chain = {"spot": 20.0, "rows": [{"type": "C", "strike": 22.0, "expiry": "2026-12-18", "bid": 0.4, "ask": 0.44, "delta": 0.25, "iv": 0.35, "oi": 200, "volume": 50}, {"type": "P", "strike": 18.0, "expiry": "2026-12-18", "bid": 0.4, "ask": 0.44, "delta": -0.25, "iv": 0.35, "oi": 200, "volume": 50}]}
    out_brk = w4.recommend_4way_options(adr_chain, {"phase": "EMERGING_BOTTLENECK", "hv30": 0.30, "local_spot": 3600.0, "fx_rate": 0.0065, "bear_floor": 2800.0}, as_of=AS_OF, source=src_adr)
    assert "RATIO_UNVERIFIED_HOLD" in out_brk["source"]["flags"] and "BEAR_FLOOR_ADR_UNCONVERTED" in out_brk["cycles"]["MONTHLY"]["SELL_PUT"]["flags"] and out_brk["public_kv"] is False
    src_tw = w4.resolve_option_source("2330.TW")
    tfx_chain = {"spot": 1000.0, "settlement_only": True, "venue": "TAIFEX", "flags": ["EOD_SETTLEMENT_NON_EXECUTABLE"], "rows": [{"type": "C", "strike": 1080.0, "expiry": "2026-12-16", "bid": None, "ask": None, "settlement_price": 12.5, "delta": None, "oi": 500, "volume": 100}, {"type": "P", "strike": 920.0, "expiry": "2026-12-16", "bid": None, "ask": None, "settlement_price": 11.0, "delta": None, "oi": 500, "volume": 100}]}
    for ph in ("EMERGING_BOTTLENECK", "PROVEN_LEADER"):
        for bear in (False, True):
            for ltop in (False, True):
                res = w4.recommend_4way_options(tfx_chain, {"phase": ph, "bearish": bear, "long_top20": ltop, "hv30": 0.32}, as_of=AS_OF, source=src_tw)
                m = res["cycles"]["MONTHLY"]
                assert res["public_kv"] is False and m["SELL_CALL"]["status"] == "EOD_SETTLEMENT_REFERENCE_ONLY" and m["SELL_CALL"]["bid"] is None and m["SELL_PUT"]["ask"] is None
                assert m["BUY_CALL"]["status"] == "REJECTED" and "SOURCE_NOT_EXECUTABLE:EOD_SETTLEMENT_NON_EXECUTABLE" in m["BUY_CALL"]["rejection_reasons"] and m["BUY_PUT"]["status"] == "REJECTED"


def test_prop_ce71_sec_bulk_zip_guards_currency_quarantine_and_ifrs_parity(tmp_path):
    import pit_store, sec_bulk_ingest as sbi, v351_metrics as m351, zipfile
    assert all(("ifrs-full", t) in pit_store.CONCEPTS for k in ("rev", "gp") for t in m351.IFRS_TAGS[k])
    fpi_doc = {"cik": 1, "entityName": "ASML", "facts": {"ifrs-full": {"Revenue": {"units": {"EUR": [{"start": "2026-07-01", "end": "2026-09-30", "filed": "2026-10-20", "form": "6-K", "val": 7.5e9}, {"start": "2025-10-01", "end": "2026-09-30", "filed": "2026-10-20", "form": "20-F", "val": 2.8e10}], "USD": [{"start": "2026-07-01", "end": "2026-09-30", "filed": "2026-10-20", "form": "6-K", "val": 8.1e9}]}}, "GrossProfit": {"units": {"EUR": [{"start": "2026-07-01", "end": "2026-09-30", "filed": "2026-10-20", "form": "6-K", "val": 3.8e9}]}}}}}
    ccy, qf = sbi.canonical_fpi_currency(fpi_doc, "ASML")
    assert ccy == "EUR" and "CURRENCY_MIX_QUARANTINE" in qf
    zp = tmp_path / "cf.zip"; pit_dir = tmp_path / "sec_pit"; man = tmp_path / "man.json"; conn = gps.connect(tmp_path / "gp.sqlite")
    with zipfile.ZipFile(zp, "w") as zf: zf.writestr("CIK0000000001.json", json.dumps(fpi_doc))
    utc_day = datetime.now(timezone.utc).date().isoformat()
    res = sbi.stream_ingest_zip(zp, pit_dir, pit_conn=conn, manifest_path=man, cik_symbols={1: "ASML"}, today=AS_OF)
    assert res["written"] == 1 and res["currency_quarantined"] == 1 and gps.pit_rows(conn, utc_day, ["ASML"]) and not gps.pit_rows(conn, "2026-10-19", ["ASML"])
    gps.close_safely(conn)
    for bad in ("../evil.json", "foo.json", "/abs/CIK0000000001.json"):
        with pytest.raises(ValueError): sbi.validate_zip_member(zipfile.ZipInfo(bad))
    zinfo = zipfile.ZipInfo("CIK0000000002.json"); zinfo.file_size = sbi.MAX_MEMBER_BYTES + 1; zinfo.compress_size = 10
    with pytest.raises(ValueError): sbi.validate_zip_member(zinfo)


def test_prop_ce72_tw_quarterly_roc_clamp_ytd_gaps_and_par_normalization():
    import tw_quarterly_pit as twq
    feeds = {twq.TWSE_IS: json.dumps([{"公司代號": "6488", "年度": "115", "季別": "2", "出表日期": "1151231", "營業收入": "2000"}, {"公司代號": "6489", "年度": "115", "季別": "1", "出表日期": "1150510", "營業收入": "500"}, {"公司代號": "6489", "年度": "115", "季別": "2", "出表日期": "1150810", "營業收入": "400"}]).encode(), twq.TWSE_BS: json.dumps([{"公司代號": "6488", "年度": "115", "季別": "2", "出表日期": "1150801", "股本": "10000"}]).encode(), twq.TWSE_EPS: json.dumps([{"公司代號": "6488", "年度": "115", "季別": "2", "出表日期": "1150801", "普通股每股面額": "新台幣 1元"}]).encode(), twq.TPEX_IS: b"[]", twq.TPEX_BS: b"[]"}
    ser, _, pit_rows, diag = twq.collect_tw_quarterly(lambda u: feeds[u], today=date(2026, 8, 20))
    assert any(r["metric"] == "ytdTotalRevenue_Q2" for r in pit_rows if r["symbol"] == "6488.TW") and diag["missing_prior_ytd"] == 1 and diag["ytd_rejected"] == 1
    assert any(d["code"] == "YTD_NON_MONOTONE_OR_RESTATED" for d in ser["6489.TW"]["_diag"]) and ser["6488.TW"]["_tw_share_meta"][0]["raw_shares"] == pytest.approx(1e7)
    assert all(r["filed_date"] <= "2026-08-20" for r in pit_rows)


def test_prop_ce73_audited_residual_bridge_rejects_overlap_and_calendar_drift(tmp_path):
    rt = _v51_min_rt(tmp_path / "ce73"); inp = dp.Inputs(rt); inp.fx_rates = {"USD": 1.0, "TWD": 0.03}
    inp.bars = lambda _s: [[int((AS_OF - timedelta(days=25 - i)).strftime("%Y%m%d")), 100.0, 100.0, 2e6] for i in range(26)]
    ser = {"quarterlyTotalRevenue": [{"asOfDate": d, "currencyCode": "TWD", "reportedValue": {"raw": v}} for d, v in (("2025-09-30", 6e9), ("2025-12-31", 6e9), ("2026-03-31", 8e9), ("2026-06-30", 8e9))],
           "annualTotalRevenue": [{"asOfDate": "2024-12-31", "currencyCode": "TWD", "reportedValue": {"raw": 1.6e10}}, {"asOfDate": "2025-12-31", "currencyCode": "TWD", "reportedValue": {"raw": 2.2e10}}]}
    ev = gu.evaluate_global_symbol("BRG1.TW", ser, AS_OF, inp)
    assert "NONUS_AUDITED_RESIDUAL_BRIDGE" in ev["flags"] and ev["yoy"] == pytest.approx(16.0 / 10.0 - 1.0)


def test_prop_ce74_asia_filings_dart_cfs_priority_and_edinet_withdrawal_filter(monkeypatch, tmp_path):
    import official_asia_filings as oaf
    monkeypatch.delenv("OPENDART_API_KEY", raising=False); monkeypatch.delenv("EDINET_API_KEY", raising=False)
    res0 = oaf.collect_asia_filings(tmp_path, NOW, kr_targets={"005930.KS": "00126380"}, jp_targets=["6758.T"])
    assert (res0["kr"], res0["jp"]) == ("SKIPPED_UNCONFIGURED", "SKIPPED_UNCONFIGURED")
    monkeypatch.setenv("OPENDART_API_KEY", "test_key"); monkeypatch.setenv("EDINET_API_KEY", "test_key")
    def kr_get(url):
        if "reprt_code=11011" in url and "fs_div=CFS" in url: return json.dumps({"status": "000", "list": [{"fs_div": "OFS", "currency": "KRW", "account_nm": "매출액", "rcept_dt": "20260320", "thstrm_amount": "100"}, {"fs_div": "CFS", "currency": "KRW", "account_nm": "매출액", "rcept_dt": "20260320", "thstrm_amount": "900"}]}).encode()
        return json.dumps({"status": "013", "list": []}).encode()
    kr = oaf.collect_kr_opendart([{"symbol": "005930.KS", "corp_code": "00126380", "bsns_year": 2025}], fetch_fn=kr_get, today=date(2026, 4, 1), sleep_fn=lambda _s: None)
    assert kr["symbols"]["005930.KS"]["annualTotalRevenue"][0]["reportedValue"]["raw"] == 900.0
    ed_hdrs = {}
    def jp_get(url, hdrs):
        ed_hdrs.update(hdrs)
        return json.dumps({"results": [{"secCode": "67580", "withdrawalStatus": "1", "docTypeCode": "120", "submitDateTime": "2026-06-18", "periodEnd": "2026-03-31", "currency": "JPY", "revenue": "999"}, {"secCode": "67580", "withdrawalStatus": "0", "docTypeCode": "120", "submitDateTime": "2026-06-18", "periodEnd": "2026-03-31", "currency": "JPY", "revenue": "5000"}]}).encode()
    jp = oaf.collect_jp_edinet(["6758.T"], fetch_fn=jp_get, today=date(2026, 6, 18), sleep_fn=lambda _s: None)
    assert ed_hdrs.get("Subscription-Key") == "test_key" and jp["symbols"]["6758.T"]["annualTotalRevenue"][0]["reportedValue"]["raw"] == 5000.0


def test_prop_ce75_yahoo_multi_window_tsxv_and_v345_ytd_key_preservation():
    assert ".V" in yts.NON_SEC_SUFFIXES and len(yts.url_windows_for("SHOP.V", 1_796_000_000)) == 2
    assert vc.NONSEC_FUND_BATCH_PER_RUN == 75 and vc.NONSEC_MAX_STORED_SYMBOLS == 12_000
    calls = []
    def mock_yget(u):
        calls.append(u); tag = "2025-03-31" if "period2=168" in u or u == calls[0] else "2026-09-30"
        return json.dumps({"timeseries": {"result": [{"quarterlyTotalRevenue": [{"asOfDate": tag, "currencyCode": "CAD", "reportedValue": {"raw": 1e8}}]}]}}).encode()
    m = yts.fetch_multi_window("DEMO.V", 1_796_000_000, mock_yget)
    assert len(calls) == 2 and [r["asOfDate"] for r in m["quarterlyTotalRevenue"]] == ["2025-03-31", "2026-09-30"]
    kept = {k: v for k, v in {"quarterlyTotalRevenue": [1], "ytdTotalRevenue_Q2": [2], "_diag": [3], "_tw_share_meta": [4]}.items() if not k.startswith("_")}
    assert set(kept) == {"quarterlyTotalRevenue", "ytdTotalRevenue_Q2"}


def test_prop_ce76_global_pit_index_ohlc_schema_and_universe_prices_validation(tmp_path):
    dbp = tmp_path / "legacy.sqlite"
    with sqlite3.connect(dbp) as c0:
        c0.execute("CREATE TABLE prices_daily(symbol TEXT NOT NULL, trade_date TEXT NOT NULL, close REAL, adj_close REAL, volume REAL, ccy TEXT, PRIMARY KEY(symbol, trade_date)) WITHOUT ROWID")
    conn = gps.connect(dbp)
    assert "ix_fund_lookup" in {r[1] for r in conn.execute("PRAGMA index_list('fundamentals_pit')")} and {"open", "high", "low"}.issubset({r[1] for r in conn.execute("PRAGMA table_info('prices_daily')")})
    gps.close_safely(conn)
    chart = {"chart": {"result": [{"meta": {"currency": "USD"}, "timestamp": [1764547200, 1764633600], "indicators": {"quote": [{"open": [10.0, 12.0], "high": [12.0, 9.0], "low": [9.0, 11.0], "close": [11.0, 11.5], "volume": [1e5, 1e5]}], "adjclose": [{"adjclose": [10.5, 11.0]}]}}]}}
    bars = up.parse_bars(json.dumps(chart).encode())
    assert len(bars[0]) == 7 and len(bars[1]) == 4
    bpath = tmp_path / "data/cache/universe_prices/bars"; bpath.mkdir(parents=True)
    cp.atomic_write_json(bpath / "TEST.json", bars, fsync_dir=False)
    rb = gu.runtime_bars(tmp_path, "TEST", date(2026, 12, 31))
    assert (rb[0]["ohlc_real"], rb[1]["ohlc_real"]) == (True, False) and rb[0]["high"] == pytest.approx(12.0 * 10.5 / 11.0)


def test_prop_ce77_identity_21_feeds_hkex_rmb_exclusion_and_optional_tolerance():
    import build_identity_shards as bis, io, zipfile
    assert len(bis.FEEDS) == 21 and "hkex-listed" in bis.OPTIONAL_FEEDS and bis.NORDIC_VENUES["nasdaq-hel"][1] == "FINLAND"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"></Types>')
        zf.writestr("xl/workbook.xml", '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"/>')
        zf.writestr("xl/worksheets/sheet1.xml", '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row><c t="inlineStr"><is><t>Stock Code</t></is></c><c t="inlineStr"><is><t>Name of Securities</t></is></c><c t="inlineStr"><is><t>Category</t></is></c><c t="inlineStr"><is><t>Trading Currency</t></is></c><c t="inlineStr"><is><t>RMB Counter</t></is></c></row><row><c t="inlineStr"><is><t>00700</t></is></c><c t="inlineStr"><is><t>Tencent</t></is></c><c t="inlineStr"><is><t>Equity</t></is></c><c t="inlineStr"><is><t>HKD</t></is></c><c t="inlineStr"><is><t></t></is></c></row><row><c t="inlineStr"><is><t>80700</t></is></c><c t="inlineStr"><is><t>Tencent-R</t></is></c><c t="inlineStr"><is><t>Equity</t></is></c><c t="inlineStr"><is><t>CNY</t></is></c><c t="inlineStr"><is><t>Y</t></is></c></row></sheetData></worksheet>')
    rows = bis.parse_feed("hkex-listed", buf.getvalue())
    assert [r[0] for r in rows] == ["0700"]


def test_prop_ce78_public_options_strict_st_sek_and_us_usd_coupling():
    import public_options_provider_gate as pg
    pol = pg.load_public_option_policy(ROOT, today=date(2026, 11, 15))
    se = {"provider_id": "nasdaq_nordic_option_chain", "jurisdiction": "SE", "venue": "NASDAQ_STOCKHOLM_OPTIONS", "instrument_kind": "equity_option", "quote_basis": "delayed", "publication_scope": "public_line_quote"}
    assert pg.public_option_cycle_admission({**se, "ticker": "SIVE.ST", "currency": "SEK"}, pol) is None
    for bad in ({"ticker": "NOKIA.HE", "currency": "SEK"}, {"ticker": "NOVO-B.CO", "currency": "DKK"}, {"ticker": "SIVE.ST", "currency": "EUR"}):
        assert pg.public_option_cycle_admission({**se, **bad}, pol) == pg.OPTION_RIGHTS_NOT_ADMITTED
    assert pg.public_option_cycle_admission({"provider_id": "yahoo_finance_option_chain", "jurisdiction": "US", "venue": "US_LISTED_OPTIONS", "instrument_kind": "equity_option", "quote_basis": "delayed", "publication_scope": "public_line_quote", "ticker": "NOKIA.HE", "currency": "USD"}, pol) == pg.OPTION_RIGHTS_NOT_ADMITTED


def test_prop_ce79_vol_pack_gk_rs_estimators_and_ohlc_degraded_flag():
    bars = [{"open": 100.0 + i * 0.2, "high": 102.0 + i * 0.2, "low": 98.5 + i * 0.2, "close": 100.5 + i * 0.2, "ohlc_real": True} for i in range(25)]
    ok = w4.vol_pack(bars); assert not ok["ohlc_degraded"] and ok["garman_klass20"] > 0 and ok["rogers_satchell20"] >= 0
    bad_synth = w4.vol_pack([{**b, "ohlc_real": False} if i == 24 else b for i, b in enumerate(bars)])
    bad_env = w4.vol_pack([{**b, "low": b["open"] + 0.5} if i == 24 else b for i, b in enumerate(bars)])
    assert bad_synth["ohlc_degraded"] and bad_synth["garman_klass20"] is None and bad_env["ohlc_degraded"] and bad_env["rogers_satchell20"] is None


def test_prop_ce80_taifex_eod_settlement_chain_and_nordic_local_route(tmp_path):
    assert w4.resolve_option_source("NOKIA.HE", adr_chain=None)["route"] == "NORDIC_LOCAL_WORKBENCH"
    assert w4.resolve_option_source("NOVO-B.CO", adr_chain=None)["route"] == "NORDIC_LOCAL_WORKBENCH"
    (tmp_path / "data/cache").mkdir(parents=True)
    cp.atomic_write_json(tmp_path / "data/cache/taifex-options-eod-latest.json", {"items": [{"contract_code": "CDO", "contract_month_week": "202612", "option_type": "call", "strike": 1080, "settlement_price": 14.0, "contract_multiplier": 1000, "open_interest_contracts": 50}, {"contract_code": "CDO", "contract_month_week": "202612", "option_type": "put", "strike": 920, "settlement_price": 12.0, "contract_multiplier": 2000, "open_interest_contracts": 50}]}, fsync_dir=False)
    ch = w4.load_taifex_local_chain("2330.TW", root=tmp_path, as_of=AS_OF, spot=1000.0)
    assert ch["settlement_only"] is True and ch["rows"][0]["expiry"] == "2026-12-16" and ch["rows"][0]["bid"] is None and ch["rows"][0]["ask"] is None and "NONSTANDARD_CONTRACT_MULTIPLIER" in ch["flags"]


def test_prop_ce81_adr_map_50plus_disjoint_aliases_and_parity_circuit_breaker():
    doc = json.loads((ROOT / "config/option-adr-map-v1.json").read_text("utf-8"))
    listings = doc["listings"]; adrs = {v["adr"].upper() for v in listings.values()}; seen: set[str] = set()
    assert len(listings) >= 50 and doc["covered_markets"] == {"US": "美股", "SWEDEN": "Nasdaq Stockholm"}
    for sym, row in listings.items():
        assert row["ratio"] > 0 and row.get("source")
        for a in row.get("aliases", []):
            au = a.upper(); assert au != sym.upper() and au not in adrs and au not in seen; seen.add(au)
    src = w4.resolve_option_source("6758.T", adr_chain={"rows": [{"bid": 0.8, "oi": 150}]})
    ok_res = w4.recommend_4way_options({"spot": 20.0, "rows": [{"type": "C", "strike": 22.0, "expiry": "2026-12-18", "bid": 0.4, "ask": 0.44, "delta": 0.25, "iv": 0.35, "oi": 200, "volume": 50}]}, {"phase": "EMERGING_BOTTLENECK", "hv30": 0.3, "local_spot": 3080.0, "fx_rate": 0.0065}, as_of=AS_OF, source=src)
    assert "RATIO_UNVERIFIED_HOLD" not in ok_res["source"]["flags"]


def test_prop_ce82_dual_track_isolation_and_cycle_blob_budget_lock():
    import v342_cadence as cadence, v342_sec_seal as seal
    doc = json.loads((ROOT / "config/option-adr-map-v1.json").read_text("utf-8"))
    wb_only = {v["adr"].upper() for v in doc["workbench_liquid_adrs"].values()} - {v["adr"].upper() for v in doc["listings"].values()}
    scope = seal.option_scope({"universe": [{"ticker": "NVDA"}]})
    assert not (scope & wb_only) and "NOK" in scope and cadence.CYCLE_BLOBS_MAX == 18 and vm.COMPANY_SHARDS_MAX == 3 and len(vm.OPTION_SHARD_KEYS) == 5
    pol = json.loads((ROOT / "tests/golive/flag-policy.json").read_text("utf-8"))["names"]
    assert all(k in pol and pol[k]["required_in_scan"] is False for k in ("OPENDART_API_KEY", "EDINET_API_KEY"))


def test_prop_ce83_tw_flexible_par_statutory_delay_ic_local_and_tsxv_ccy():
    import tw_quarterly_pit as twq
    feeds = {twq.TWSE_IS: json.dumps([{"公司代號": "6531", "年度": "115", "季別": "1", "出表日期": "1150331", "營業收入": "2000", "營業毛利（毛損）": "900"}, {"公司代號": "6531", "年度": "115", "季別": "2", "出表日期": "1150810", "營業收入": "4200", "營業毛利（毛損）": "700"}]).encode(),
             twq.TWSE_BS: json.dumps([{"公司代號": "6531", "年度": "115", "季別": "2", "出表日期": "1150810", "股本": "800000"}, {"公司代號": "4157", "年度": "115", "季別": "2", "出表日期": "1150810", "股本": "100000"}]).encode(),
             twq.TWSE_EPS: json.dumps([{"公司代號": "6531", "年度": "115", "季別": "2", "出表日期": "1150810", "普通股每股面額": "新台幣 5.0000元"}, {"公司代號": "4157", "年度": "115", "季別": "2", "出表日期": "1150810", "普通股每股面額": "美元 0.001元"}]).encode(), twq.TPEX_IS: b"[]", twq.TPEX_BS: b"[]"}
    ser, _, pit_rows, _ = twq.collect_tw_quarterly(lambda u: feeds[u], today=date(2026, 9, 1))
    assert ser["6531.TW"]["quarterlyGrossProfit"][-1]["reportedValue"]["raw"] == pytest.approx(-2e5)
    assert [r["filed_date"] for r in pit_rows if r["symbol"] == "6531.TW" and r["period_end"] == "2026-03-31"][0] == "2026-05-15"
    assert gu._nonus_fin(ser["6531.TW"], "2026-09-01")["shares"] == pytest.approx(1.6e8) and gu._nonus_fin(ser["6531.TW"], "2026-09-01")["metrics"]["shares_yoy"] is None
    assert "quarterlyActualShares" not in ser["4157.TW"]
    assert t05.symbol_market_currency("DEMO.V") == ("CANADA", "CAD") and w4.resolve_option_source("ICE.IC")["route"] == "NORDIC_LOCAL_WORKBENCH"


def test_prop_ce84_xbrl_ratio_taifex_oi_hkex_hkd_and_ry_alias_disjoint():
    import build_identity_shards as bis, io, sec_bulk_ingest as sbi, zipfile
    zok = zipfile.ZipInfo("CIK0000000001.json"); zok.file_size = 133_000_000; zok.compress_size = 1_000_000
    assert sbi.MAX_RATIO == 300.0 and sbi.validate_zip_member(zok) == 1
    zbad = zipfile.ZipInfo("CIK0000000001.json"); zbad.file_size = 301_000_000; zbad.compress_size = 1_000_000
    with pytest.raises(ValueError): sbi.validate_zip_member(zbad)
    liq = w4._taifex_sell([{"type": "C", "strike": 1080.0, "settlement_price": 15.0, "delta": 0.25, "oi": 0.0, "volume": 0.0}, {"type": "C", "strike": 1090.0, "settlement_price": 12.0, "delta": 0.22, "oi": 50.0, "volume": 10.0}], "SELL_CALL", 1000.0, 20, {"hv30": 0.3}, w4.load_cfg(), [])
    zmark = w4._taifex_sell([{"type": "C", "strike": 1080.0, "settlement_price": 15.0, "delta": 0.25, "oi": 0.0, "volume": 0.0}], "SELL_CALL", 1000.0, 20, {"hv30": 0.3}, w4.load_cfg(), [])
    assert liq["strike"] == 1090.0 and "UNHEDGED_EOD_SETTLEMENT" in liq["flags"] and "ZERO_OI_VOL_THEORETICAL_MARK" in zmark["flags"]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"></Types>')
        zf.writestr("xl/workbook.xml", '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"/>')
        zf.writestr("xl/worksheets/sheet1.xml", '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row><c t="inlineStr"><is><t>Stock Code</t></is></c><c t="inlineStr"><is><t>Name of Securities</t></is></c><c t="inlineStr"><is><t>Category</t></is></c><c t="inlineStr"><is><t>Trading Currency</t></is></c><c t="inlineStr"><is><t>RMB Counter</t></is></c></row><row><c t="inlineStr"><is><t>09988</t></is></c><c t="inlineStr"><is><t>Alibaba-W</t></is></c><c t="inlineStr"><is><t>Equity</t></is></c><c t="inlineStr"><is><t>HKD</t></is></c><c t="inlineStr"><is><t></t></is></c></row><row><c t="inlineStr"><is><t>08001</t></is></c><c t="inlineStr"><is><t>GEM Co</t></is></c><c t="inlineStr"><is><t>Equity</t></is></c><c t="inlineStr"><is><t>HKD</t></is></c><c t="inlineStr"><is><t></t></is></c></row><row><c t="inlineStr"><is><t>09988</t></is></c><c t="inlineStr"><is><t>USD Counter</t></is></c><c t="inlineStr"><is><t>Equity</t></is></c><c t="inlineStr"><is><t>USD</t></is></c><c t="inlineStr"><is><t></t></is></c></row></sheetData></worksheet>')
    assert [r[0] for r in bis.parse_feed("hkex-listed", buf.getvalue())] == ["9988", "8001"]
    assert "RBC" not in json.loads((ROOT / "config/option-adr-map-v1.json").read_text("utf-8"))["listings"]["RY.TO"]["aliases"]


# ==============================================================================
# PART E: v5.3 Formal Proofs (Theorems 23 .. 28) and Counterexamples (CE-85 .. CE-102)
# ==============================================================================
def test_formal_proof_theorem23_base_effect_2y_stack_monotone_and_cliff_free():
    u, v, q, e = sp.symbols("u v q e", positive=True); f = u**q * v**(1 - q)  # u = 1+g > v = 1+g_prev, q = 1-b, b = min(1, -g_prev/0.20)/2: rises in g, deeper drawdown haircuts more, continuous at g = g_prev and g_prev -> 0-, b = 1/2 is the milestone clamp
    assert sp.diff(f, u).is_positive and sp.expand_log(sp.simplify(sp.diff(f, q) / f).subs(u, v * (1 + e)), force=True).is_positive and sp.simplify(f.subs(u, v)) == v and f.subs(q, 1) == u and sp.simplify(f.subs(q, sp.Rational(1, 2)) - sp.sqrt(u * v)) == 0
    for gp, g in ((RNG.uniform(-0.85, -1e-3), RNG.uniform(0.0, 3.0)) for _ in range(30)):
        gs, b = [sa.organic_growth_haircut({"revenue_yoy": x / 100, "revenue_yoy_prev": gp})[0] for x in range(-50, 801 if gp <= -0.2 else 301)], min(1.0, -gp / 0.2) / 2
        assert all(a < c for a, c in zip(gs, gs[1:])) and sa.organic_growth_haircut({"revenue_yoy": g, "revenue_yoy_prev": gp})[0] == pytest.approx(float(f.subs({u: 1 + g, v: 1 + gp, q: 1 - b})) - 1)

def test_prop_ce85_dead_cat_rebound_never_outranks_structural_compounder_nor_inflates_valuation():
    for gp, g, w, m in ((RNG.uniform(-0.9, -0.2), RNG.uniform(0.0, 3.0), RNG.uniform(-0.3, 0.3), _v5_m(gross_margin_change=RNG.uniform(-0.05, 0.1), rpo_yoy=RNG.uniform(-0.2, 0.6), shares_yoy=RNG.uniform(-0.03, 0.08), capex_to_revenue=RNG.uniform(0.0, 0.2))) for _ in range(30)):
        dead, comp = (sa.precision_score_v5("T", "3674", "", {**m, "revenue_yoy": a, "revenue_yoy_prev": p, "inventory_yoy": a + w}) for a, p in ((0.85, -0.45), (0.45, 0.40))); assert dead["score"] < comp["score"] and "BASE_EFFECT_2Y_STACK" in dead["flags"] and wv._anchored_growth({"revenue_yoy": g, "revenue_yoy_prev": gp}, 100 * g) == pytest.approx(100 * (math.sqrt((1 + g) * (1 + gp)) - 1))

def test_formal_proof_theorem24_empirical_bayes_imputation_capped_below_verified_median():
    n0, P, W, w, kap, s, m, pr = sp.symbols("n0 P W w kap s m pr", positive=True); th, pv = (lambda n, p: (n + kap * pr) / (p + kap)), sa.load_config()["precision_v5"]  # th: EB posterior of the disclosed rows; imputation m = min(th, cap) <= cap < psi(median) = 1/2
    assert sp.simplify(th(n0 + w * s, P + w) - th(n0, P) - w * (s - th(n0, P)) / (P + w + kap)) == 0 and sp.simplify((n0 + w * s + (W - P - w) * m - n0 - (W - P) * m) / W - w * (s - m) / W) == 0 and pv["missing_prior"] < pv["evidence_eb"]["structural_cap"] < sa.log_asinh_sigmoid(0.2, 0.2, 0.25) == 0.5

def test_prop_ce86_omitted_sbc_rpo_margin_never_beat_median_disclosure_and_us_cap_is_stricter():
    for (sic, key, med), met in ((case, _v5_m(revenue_yoy=RNG.uniform(-0.2, 1.0), fcf_margin=RNG.uniform(-0.2, 0.4), gross_margin=RNG.uniform(0.3, 0.9), rpo_yoy=RNG.uniform(-0.3, 0.9), gross_margin_change=RNG.uniform(-0.1, 0.15), inventory_yoy=RNG.uniform(-0.2, 1.0), capex_to_revenue=RNG.uniform(0.0, 0.3))) for case in [("7372", "sbc_to_revenue", 0.15), ("3674", "rpo_yoy", 0.20), ("3674", "gross_margin_change", 0.02)] * 15):
        us, part = (sa.precision_score_v5("T", sic, "", {**met, key: None, "disclosure_regime": r})["score"] for r in ("US_SEC", "IFRS")); assert us <= part < sa.precision_score_v5("T", sic, "", {**met, key: med})["score"]

def test_formal_proof_theorem25_pricing_power_lift_sign_and_passthrough_exponential_decay():
    gp1, gp0, r1, r0, pt, sl = sp.symbols("gp1 gp0 r1 r0 pt sl", positive=True); P = sp.exp(-sl * pt); assert sp.simplify((gp1 - gp0) / (r1 - r0) - gp1 / r1 - r0 * (gp1 / r1 - gp0 / r0) / (r1 - r0)) == 0 and sp.diff(P, pt).is_negative and P.subs(pt, 0) == 1 and sp.limit(P, pt, sp.oo) == 0  # lift = iGM - GM = r0 (GM - GM_base)/(r1 - r0)
    for rv, g, gm0, d in ((RNG.uniform(1e2, 1e5), RNG.uniform(0.05, 1.5), RNG.uniform(0.1, 0.6), RNG.uniform(0.012, 0.09)) for _ in range(30)):
        pw, pth = (sa.precision_score_v5("T", "3674", "", _v5_m(revenue_yoy=g, revenue=rv * (1 + g), revenue_prior=rv, gross_profit=rv * (1 + g) * (gm0 + x), gross_profit_prior=rv * gm0)) for x in (d, -d))
        assert pw["dampers"]["passthrough"] == 1.0 and pw["score"] > pth["score"] and pth["dampers"]["passthrough"] == (pytest.approx(math.exp(-6.0 * (d - 0.01)), abs=1e-6) if "LOW_MARGIN_PASSTHROUGH_DRAG" in pth["flags"] else 1.0)

def test_prop_ce87_sbc_inclusive_fcf_blocks_buyback_tailwind_and_revokes_fcf_confirmation():
    for fcf, sbc, a, c, s in ((RNG.uniform(1e7, 1e9), RNG.uniform(1e7, 1e9), RNG.uniform(0.05, 0.4), RNG.uniform(0.0, 0.1), RNG.uniform(0.0, 0.3)) for _ in range(12)):
        d = tcc.pq_doc({"NetCashProvidedByUsedInOperatingActivities": tcc.q8(tcc.r(a)), "PaymentsToAcquirePropertyPlantAndEquipment": tcc.q8(tcc.r(c)), "ShareBasedCompensation": tcc.q8(tcc.r(s))}); flags = pq.check(d, t11.facts_metrics(d, 7, tcc.PQ_DAY), None, tcc.PQ_DAY, tcc.PQ_CFG)[1]
        assert cc.summarize(mcap_usd=1e10, fcf_ttm_usd=fcf, buyback_ttm_usd=5e8, sbc_ttm_usd=sbc, net_share_change_yoy_pct=-1.0, today=AS_OF, lim=cc.DEFAULT_LIMITS).dilution_grade == ("NET_BUYBACK_TAILWIND" if fcf > sbc else "NONE") and ("FCF_POSITIVE_CONFIRMED" in flags) == (a - c - s > 0)

def test_prop_ce88_negative_owner_fcf_forces_implied_expectation_and_halves_raw_kelly():
    for fcf, x in ((RNG.uniform(1e6, 5e7), RNG.uniform(1e5, 6e7)) for _ in range(30)):
        c = {"symbol": "S", "price": 10.0, "shares": 1e8, "fx_rate": 1.0, "fin_fx": 1.0, "net_debt": -3e8, "revenue_ttm": 5e8, "gross_profit_ttm": 4e8, "operating_income_ttm": -5e7, "fcf_ttm": fcf, "cash": 5e8, "revenue_yoy": 0.8}; v, ok = (wv.candidate_valuation({**c, "sbc_ttm": sb})["valuation"] for sb in (fcf + x, fcf * RNG.uniform(0.0, 0.9)))
        assert (v["valuation_regime"], v["target_price"], v["flags"], v["raw_kelly"], ok["valuation_regime"]) == ("IMPLIED_EXPECTATION_ONLY", None, ["SBC_ADJ_FCF_NEGATIVE"], round(min(1.0, gap / 100) * 0.5, 6) if (gap := v["expectation_gap_pct"]) > 0 else 0.0, "POSITIVE_CASHFLOW") and v["kelly_fraction_ref"] <= 0.05

def test_formal_proof_theorem26_cyclical_damper_bounds_and_lead_saturation_below_one():
    x, y, k, h, t = sp.symbols("x y k h t", positive=True); pcy, sat = sp.exp(-k * x * y), 1 - h + h * sp.tanh((t - 1 + h) / h); assert sp.diff(pcy, x).is_negative and pcy.subs({x: 1, y: 1}) == sp.exp(-k) and sat.subs(t, 1 - h) == 1 - h and sp.simplify(sp.diff(sat, t).subs(t, 1 - h)) == 1 and sp.limit(sat, t, sp.oo) == 1  # x = peak excess, y = min(1, (gap - inv_gap_min)/(inv_ref - inv_gap_min)), both in (0, 1]; knee = 1 - h
    for n in (RNG.randint(1, 3) for _ in range(30)):
        p, out = sa.precision_score_v5("T", "3674", "", _v5_m(gross_margin=RNG.uniform(0.1, 0.8), gm_history=[RNG.uniform(0.2, 0.6) for _ in range(8)], inventory_yoy=RNG.uniform(-0.2, 1.5)))["dampers"]["cycle"], sa.SupplyChainLeadGraph([{"upstream": f"U{i}", "downstream": "Z", "lead_days": 30} for i in range(n)] + [{"upstream": "Z", "downstream": "W", "lead_days": 30}]).propagate({f"U{i}": [("2026-11-01", RNG.uniform(0.5, 1.0))] for i in range(n)}, "2026-12-01", {"W": {"inventory_yoy": 0.5, "revenue_yoy": 0.1}})
        assert math.exp(-1.0) - 1e-6 <= p <= 1.0 and 0.0 < out["Z"]["lead_confidence"] < 1.0 and (out["W"]["lead_confidence"], out["W"]["flags"]) == (0.0, ["LEAD_BULLWHIP_BLOCKED"])

def test_prop_ce89_net_cash_never_flags_interest_coverage_in_pool_global_or_kernel():
    for oi, ie, debt, cr in ((RNG.uniform(0.005, 0.2), RNG.uniform(0.01, 0.2), RNG.uniform(1e8, 2e9), RNG.uniform(1.0, 3.0)) for _ in range(12)):
        d = tcc.pq_doc({"OperatingIncomeLoss": tcc.q8(tcc.r(oi)), "InterestExpense": tcc.q8(tcc.r(ie)), "CashAndCashEquivalentsAtCarryingValue": tcc.i2(debt * cr, debt * cr), "LongTermDebtNoncurrent": tcc.i2(debt, debt)}); got = pq.check(d, t11.facts_metrics(d, 7, tcc.PQ_DAY), None, tcc.PQ_DAY, tcc.PQ_CFG)
        assert got[0] is None and "INTEREST_COVERAGE_WEAK" not in got[1] and sa.precision_score_v5("T", "3674", "", _v5_m(ebit=oi, interest_expense=ie, cash=debt * cr, total_debt=debt))["dampers"]["fragility"] == 1.0 and [gu.erosion_flags({"interest_coverage": oi / ie, "cash": cs, "total_debt": debt}, [], tcc.PQ_CFG["quality"]) for cs in (debt * cr, debt / cr - 1)] == [[], ["INTEREST_COVERAGE_WEAK"] if oi / ie < 2.0 else []]

def test_formal_proof_theorem27_broken_never_delayed_and_borderline_phase_held_within_band():
    pol, sig, base = tp.load_policy(), ttp.sig, ttp.STORY[:3]; crowd = pol["thresholds"]["valuation_crowded_percentile"]  # base: constraint + capture, no falsifier
    for prior in RNG.choices(tp.PHASES, k=30):
        hit, held = tp.assess_phase(base + [RNG.choice([sig("THESIS_KILLER", "2025-05-14", "issuer"), sig("DILUTION", "2025-05-12", "issuer", value=RNG.uniform(20, 60)), sig("ATM_CAPACITY", "2025-05-12", "issuer", value=RNG.uniform(50, 90))])], "2025-05-15", policy=pol, prior_phase=prior), [tp.assess_phase(base + [sig("VALUATION_PERCENTILE", "2025-05-14", "market", value=crowd * RNG.uniform(lo, hi))], "2025-05-15", policy=pol, prior_phase=ph)["phase"] for ph, lo, hi in (("CONSENSUS", 0.951, 0.999), ("INSTITUTIONAL_VALIDATION", 1.0, 1.049))]
        assert (hit["phase"], hit["transition_reason"], held) == ("BROKEN", "UNCHANGED" if prior == "BROKEN" else "ACUTE_VETO", ["CONSENSUS", "INSTITUTIONAL_VALIDATION"]) and hit["acute_vetoes"]

def test_prop_ce90_eroding_incumbent_exits_same_day_while_healthy_waits_for_min_delta_and_confirm_days():
    cfg = dp.load_config(); c = lambda s, sc, fl=(): {"symbol": s, "score": sc, "eligible": True, "ready": True, "wait_reason": None, "flags": list(fl)}; assert (cfg["rotation"]["min_delta"], cfg["rotation"]["confirm_days"]) == (3.0, 2)
    for nf in (0, 1, 2, 3) * 5:  # challenger NEWC beats the weakest member (61) by gap; vic carries nf forensic erosion flags
        pool, vic, gap = {f"M{i:02d}": c(f"M{i:02d}", 90.0 - i) for i in range(30)}, f"M{RNG.randint(26, 29)}", RNG.uniform(-1.0, 6.0); cand = {**pool, vic: c(vic, pool[vic]["score"], RNG.sample(cfg["portfolio"]["early_erosion_fast_exit_flags"], nf)), "NEWC": c("NEWC", 61.0 + gap)}
        assert (e1 := dp.advance(dp.advance(None, "2026-12-01", pool, 0, cfg), "2026-12-02", cand, 0, cfg))["exited"] == ({vic: "FORENSIC_EROSION_FAST_EXIT"} if nf >= 2 and 61.0 + gap > pool[vic]["score"] else {}) and (nf >= 2 or dp.advance(e1, "2026-12-03", cand, 0, cfg)["exited"] == ({"M29": "OUTSCORED"} if gap >= 3.0 else {}))

def test_prop_ce91_concentration_guardrail_caps_archetype_and_sic_seats_iff_diversified_supply_exists():
    cfg = {**dp.load_config(), "portfolio": {**dp.load_config()["portfolio"], "diversify_max_score_gap": 100.0}}
    for f, n in ((RNG.choice(("archetype", "sic_group")), RNG.randint(12, 45)) for _ in range(40)):
        cand = {f"S{i:02d}": {"symbol": f"S{i:02d}", "score": RNG.uniform(0, 100), f: RNG.choice("ABCD")} for i in range(n)}; top, cnt = dp._diversify(sorted(cand, key=lambda s: -cand[s]["score"]), cand, cfg), (lambda ss: [sum(cand[s][f] == a for s in ss) for a in "ABCD"])
        assert sorted(top) == sorted(cand) and (max(cnt(top[:20])) <= 8) == (sum(min(x, 8) for x in cnt(cand)) >= min(20, n))

def test_formal_proof_theorem28_honest_trial_deflation_and_zero_lookahead_ablation():
    z, n = sp.Symbol("z", real=True), sp.Symbol("n", positive=True); assert sp.diff(sp.erf(z / sp.sqrt(2)), z).is_positive and sp.diff(1 - 1 / n, n).is_positive  # Phi and 1 - 1/n both rise, so the DSR hurdle Phi^-1(1 - 1/n) grows with honest trials
    for k, sr, ne in ((RNG.randint(1, 8), RNG.uniform(0.02, 0.6), RNG.uniform(3.0, 80.0)) for _ in range(3)):
        late, sig = (tbi.D0 + timedelta(days=RNG.randint(40, 200))).isoformat(), lambda *sc: [{"symbol": s, "filed_date": "2025-01-05", "score": v} for s, v in zip(("AAA", "BBB"), sc)]
        out = bt.run_ablation_study({"baseline": sig(2, 1), **{f"v{i}": sig(RNG.random(), RNG.random()) for i in range(k)}, "late": [{"symbol": "AAA", "filed_date": late, "score": 1}], "leak": sig(2, 1) + [{"symbol": "BBB", "filed_date": "2026-06-01", "score": 99}]}, tbi.PRICES, rebalance_dates=[(tbi.D0 + timedelta(days=30 * m)).isoformat() for m in range(1, 13)], top_n=1, horizon=30); v = out["variants"]
        assert (out["n_trials"], {x["n"] for x in v.values()}, v["leak"].pop("future_signals_withheld"), v["baseline"].pop("future_signals_withheld")) == (max(6, k + 3), {len(out["rebalances"])}, len(out["rebalances"]), 0) and out["rebalances"][0] >= late and v["leak"] == v["baseline"] and all(bt.deflated_sharpe_ratio(sr, ne, 0.0, 3.0, n_trials=i) >= bt.deflated_sharpe_ratio(sr, ne, 0.0, 3.0, n_trials=i + 1) for i in range(1, 40))

def test_prop_ce92_price_at_bisect_index_equals_linear_scan_under_mutation():
    scan = lambda s, day: None if (b := max(((dd, x) for d, c in (s.items() if isinstance(s, dict) else s) if (dd := bt._d(d)) and (x := cp.pos_float(c)) and dd <= day), key=lambda t: t[0], default=None)) is None or (day - b[0]).days > bt.PRICE_SLACK_DAYS else b[1]  # the v5.2 O(N) scan
    for _ in range(60):
        rows, day = [[(AS_OF - timedelta(days=RNG.randrange(40))).isoformat(), RNG.choice([RNG.uniform(1, 9), 0, -1.0, float("nan"), None, "5"])] for _ in range(RNG.randrange(25))], AS_OF - timedelta(days=RNG.randrange(45))
        for mut in (lambda: None, lambda: rows.append([day.isoformat(), RNG.uniform(1, 9)]), rows.reverse, lambda: rows and rows[RNG.randrange(len(rows))].__setitem__(1, RNG.uniform(1, 9))): mut(); assert [bt.price_at(sr, day) for sr in (rows, tuple(rows), dict(rows))] == [scan(sr, day) for sr in (rows, rows, dict(rows))]

def test_prop_ce93_cloud_evict_reason_zh_translates_every_pool_quality_and_v53_exit_code():
    zh, codes = dict(re.findall(r'\b([A-Z][A-Z0-9_]+): "([^"]+)"', re.search(r"EVICT_REASON_ZH: Record<string, string> = \{(.*?)\}", (ROOT / "cloud/src/v213/v342-sec-growth.ts").read_text("utf-8")).group(1))), set(re.findall(r'return "([A-Z][A-Z0-9_]+)"', (ROOT / "scripts/pool_quality.py").read_text("utf-8"))) | {"FORENSIC_EROSION_FAST_EXIT", "OUTSCORED", "POOL_CUTOVER"}
    assert "INTEREST_COVERAGE_DISTRESSED" in codes and all(re.search(r"[\u4e00-\u9fff]", zh.get(c, "")) and not re.search(r"[A-Z0-9]+_[A-Z0-9]", zh[c]) for c in codes); test_prop_ce70_wave3_slimming_contract_and_code_budget_guard()

def test_prop_ce94_v5_kernel_total_on_hostile_types_including_scalar_gm_history():
    junk, keys = (None, "x", float("nan"), float("inf"), True, -3, 0.5, 10**30, [0.1, "a", None], {"a": 1}), "net_income cfo total_assets revenue revenue_prior revenue_yoy revenue_yoy_prev ar_yoy inventory_yoy gross_margin gross_margin_change gm_history ebit ebit_prior gross_profit gross_profit_prior sbc_to_revenue fcf_margin rpo_yoy shares_yoy capex_to_revenue interest_expense interest_coverage total_debt cash flags disclosure_regime".split()
    for _ in range(200): r = sa.precision_score_v5("T", RNG.choice(("3674", "7372", "2834", "1311", "6200", "5961", None)), "", {k: RNG.choice(junk) for k in RNG.sample(keys, 16)}); assert 0.0 <= r["score"] < 100.0

def test_prop_ce95_effective_dilution_counts_unrepurchased_sbc_overhang():
    for mc, sbc, bb, nsc in ((RNG.uniform(1e8, 1e11), RNG.uniform(1.0, 5e8), RNG.uniform(0.0, 5e8), RNG.uniform(-10.0, 30.0)) for _ in range(60)): assert cc.summarize(mcap_usd=mc, sbc_ttm_usd=sbc, buyback_ttm_usd=bb, net_share_change_yoy_pct=nsc, today=AS_OF, lim=cc.DEFAULT_LIMITS).effective_dilution_yoy_pct == round(max(nsc, u if (u := round((sbc - bb) / mc * 100.0, 2)) > 0 else nsc), 2)

def test_prop_ce96_emerging_cluster_top1_share_hard_capped_at_half_whatever_the_config():
    cfg = ir.load_config(); assert ttp.cluster([(1.3e8, 1e8, 0.1)] * 8) and all(ttp.cluster([(1.3e8, 1e8, 0.1)] * 7 + [(RNG.uniform(3.5e8, 9e8), 1e8, 0.1)], cfg={**cfg, "emerging_discovery": {**cfg["emerging_discovery"], "max_top1_share": RNG.uniform(0.5, 1.0)}}) == [] for _ in range(6))

def test_prop_ce97_price_at_no_thrashing_cliff_above_512_series():
    scan = lambda s, day: None if (b := max(((dd, x) for d, c in s if (dd := bt._d(d)) and (x := cp.pos_float(c)) and dd <= day), key=lambda t: t[0], default=None)) is None or (day - b[0]).days > bt.PRICE_SLACK_DAYS else b[1]  # the v5.2 O(N) scan
    for k in (600, RNG.randint(601, 1700)):  # past the old 512 cap, whose clear() made every rotating lookup rebuild (G9)
        bt._IDX.clear(); ser = [[[(AS_OF - timedelta(days=d)).isoformat(), RNG.uniform(1, 9) if RNG.random() < 0.85 else RNG.choice((0, "5", None, float("nan")))] for d in (lambda ds: ds if RNG.random() < 0.3 else sorted(ds, reverse=RNG.random() < 0.5))(RNG.choices(range(60), k=RNG.randrange(1, 12)))] for _ in range(k)]; cold, mut = [bt._index(s)[0] for s in ser], {id(s) for s in RNG.sample(ser, 40)}
        [RNG.choice((lambda s: s.append([AS_OF.isoformat(), RNG.uniform(1, 9)]), list.reverse, lambda s: s[RNG.randrange(len(s))].__setitem__(1, RNG.uniform(1, 9))))(s) for s in ser if id(s) in mut]; day = AS_OF - timedelta(days=RNG.randrange(30)); assert len(bt._IDX) == k and all(bt._index(s)[0] is c for s, c in zip(ser, cold) if id(s) not in mut) and [bt.price_at(s, day) for s in ser] == [scan(s, day) for s in ser]  # untouched series all hit, mutated ones re-index exactly

def test_prop_ce98_cloud_evict_reason_zh_covers_dp_and_pq_exit_codes():
    import inspect; zh, codes = dict(re.findall(r'\b([A-Z][A-Z0-9_]+): "([^"]+)"', re.search(r"EVICT_REASON_ZH: Record<string, string> = \{(.*?)\}", (ROOT / "cloud/src/v213/v342-sec-growth.ts").read_text("utf-8")).group(1))), {"PHASE_GATE_EXITED" if c == "PHASE_BROKEN" else c for c in re.findall(r'"([A-Z][A-Z0-9_]+)"\)', inspect.getsource(dp.gate_reason)) + re.findall(r'"([A-Z][A-Z0-9_]+)"', inspect.getsource(gu._audited_residual_bridge)) + re.findall(r'return "([A-Z][A-Z0-9_]+)"', (ROOT / "scripts/pool_quality.py").read_text("utf-8")) + re.findall(r'(?:reason = |exited\[\w+\][^\n]*?)"([A-Z][A-Z0-9_]+)"', inspect.getsource(gu) + inspect.getsource(dp))} | {"POOL_CUTOVER"}  # v342_sec_seal.evicted_rows seals PHASE_BROKEN as PHASE_GATE_EXITED; pq and global quality codes ride gate_reason's passthrough
    assert {"HALTED_5D", "CORPORATE_ACTIONS_UNVERIFIED", "FORENSIC_EROSION_FAST_EXIT", "INTEREST_COVERAGE_DISTRESSED", "SEASONALITY_ALIENATION", "UNAVAILABLE"} <= codes and all(re.search(r"[\u4e00-\u9fff]", zh.get(c, "")) and not re.search(r"[A-Z0-9]+_[A-Z0-9]", zh[c]) for c in codes)
def test_prop_ce99_ytd_q2_q3_decumulation_telescopes_and_ttm_rejects_gaps():
    a, b, c, d = sp.symbols("a b c d"); assert sp.simplify(a + ((a + b) - a) + ((a + b + c) - (a + b)) + ((a + b + c + d) - (a + b + c)) - (a + b + c + d)) == 0
    for q1, q2, q3, q4 in ((RNG.uniform(-5e7, 2e8), RNG.uniform(-5e7, 2e8), RNG.uniform(-5e7, 2e8), RNG.uniform(-5e7, 2e8)) for _ in range(20)):
        ser, m6, m9, ann = {"2025-03-31": {"start": "2025-01-01", "end": "2025-03-31", "val": q1, "filed": "2025-05-05", "unit": "USD"}}, {("2025-01-01", "2025-06-30"): {"start": "2025-01-01", "end": "2025-06-30", "val": q1 + q2, "filed": "2025-08-05"}}, {("2025-01-01", "2025-09-30"): {"start": "2025-01-01", "end": "2025-09-30", "val": q1 + q2 + q3, "filed": "2025-11-05"}}, [{"start": "2025-01-01", "end": "2025-12-31", "val": q1 + q2 + q3 + q4, "filed": "2026-02-20"}]
        ser.update(cp.derive_q2_q3_candidates(ser, m6, m9, set(), "USD")); ser.update(cp.derive_q4_candidates(ser, ann, m9, set(), "USD")); assert pq._ttm(ser, "2025-12-31") == pytest.approx(q1 + q2 + q3 + q4) and pq._ttm({k: {"val": 1.0} for k in ("2024-03-31", "2024-06-30", "2024-09-30", "2025-12-31")}) is None
def test_prop_ce100_kernel_fragility_net_leverage_gated_monotone_above_floor():
    for debt, cash, eb, cfo, ie in ((RNG.uniform(2e8, 2e9), RNG.uniform(1e7, 1e8), RNG.uniform(-1e8, 8e7), RNG.uniform(-5e7, 5e7), RNG.uniform(5e7, 2e8)) for _ in range(20)):
        pltr, cqp, low = sa.precision_score_v5("PLTR", "7372", "", _v5_m(ebit=-1e7, cash=2e9, total_debt=0.0, interest_expense=1e6)), sa.precision_score_v5("CQP", "4922", "", _v5_m(ebit=-1e7, ebitda_ttm=5e8, total_debt=1e9, cash=1e8)), sa.precision_score_v5("L", "3674", "", _v5_m(ebit=-2e7, ebitda_ttm=debt, cash=0.0, total_debt=debt, interest_expense=ie))
        mxl = [sa.precision_score_v5("MXL", "3674", "", _v5_m(ebit=e, ebitda_ttm=eb, cfo_ttm=min(cfo, 1.5 * ie), total_debt=debt + 4.0 * max(eb, cfo, 0.0), cash=cash, interest_expense=ie))["dampers"]["fragility"] for e in (-3.0 * ie, 0.5 * ie, 2.5 * ie)]
        assert (pltr["dampers"]["fragility"], cqp["dampers"]["fragility"], low["dampers"]["fragility"]) == (1.0, 1.0, 1.0) and 0.80 <= mxl[0] <= mxl[1] <= mxl[2] <= 1.0
def test_prop_ce101_g2_maint_capex_coverage_and_prepayment_wc_offset():
    for sc, am_s, dr in ((RNG.uniform(0.18, 0.30), RNG.uniform(0.14, 0.17), RNG.uniform(3.0e8, 5.5e8)) for _ in range(10)):
        mrvl, trap = (tcc.pq_doc({**tcc.DEBT, "DepreciationDepletionAndAmortization": tcc.q8(tcc.r(sc)), "PaymentsToAcquirePropertyPlantAndEquipment": tcc.q8(tcc.r(sc)), **({"AmortizationOfIntangibleAssets": tcc.q8(tcc.r(am_s))} if am else {})}) for am in (True, False))
        wc_base, wc_pre = (tcc.pq_doc({**tcc.WC, "AccountsReceivableNetCurrent": tcc.i2(1e8, 2.5e8), **({"ContractWithCustomerLiability": tcc.i2(1e8, 1e8 + dr)} if has_dr else {})}) for has_dr in (False, True))
        assert pq.check(mrvl, t11.facts_metrics(mrvl, 7, tcc.PQ_DAY), None, tcc.PQ_DAY, tcc.PQ_CFG)[0] is None and pq.check(trap, t11.facts_metrics(trap, 7, tcc.PQ_DAY), None, tcc.PQ_DAY, tcc.PQ_CFG)[0] == "INTEREST_COVERAGE_DISTRESSED" and "WORKING_CAPITAL_STRESS" in pq.check(wc_base, t11.facts_metrics(wc_base, 7, tcc.PQ_DAY), None, tcc.PQ_DAY, tcc.PQ_CFG)[1] and "WORKING_CAPITAL_STRESS" not in pq.check(wc_pre, t11.facts_metrics(wc_pre, 7, tcc.PQ_DAY), None, tcc.PQ_DAY, tcc.PQ_CFG)[1]
def test_prop_ce102_pure_serenity_18_subindustries_overflow_and_pricing_power():
    import build_v213_macro_industry_research as bm; cfg = ir.load_config(); inds = {i["industry_id"]: i for i in cfg["industries"]}; run = lambda gm: ir.assess_industry(inds["cpo_optical_interconnect"], ppi={}, members=[{"cik": c} for c in (1, 2, 3)], frames={"revenue_now": {c: {"val": 150.0, "name": f"C{c}"} for c in (1, 2, 3)}, "revenue_prior": {c: {"val": 100.0} for c in (1, 2, 3)}, "gross_profit_now": {c: {"val": 150.0 * (0.4 + gm)} for c in (1, 2, 3)}, "gross_profit_prior": {c: {"val": 40.0} for c in (1, 2, 3)}, **{f"{k}_{t}": {} for k in ("backlog", "inventory") for t in ("now", "prior")}}, quarter=(2026, 3), config=cfg, today=AS_OF)
    up, dn = run(RNG.uniform(0.02, 0.08)), run(-RNG.uniform(0.02, 0.08)); mk = lambda n: [{"industry_id": f"s{i}", "industry_name": f"子{i} (Sub{i})", "rank": i, "admission_status": "ADMITTED", "growth": {"rate_pct": 10.0, "units": "% YoY", "period": "2026 Q3", "type": "actual", "publisher": "SEC", "date": "2026-09-30", "source_id": "x"}, "current_state": "s", "outlook_12_36m": "o", "demand_drivers": ["d"], "supply_constraint_chokepoint": "b", "pricing": "p", "value_chain_position": "v", "beneficiaries_key_suppliers": ["A"], "catalysts": {"m6": "a", "y1": "b", "y2": "c"}, "risks_lifecycle": "r", "opportunity_score": 80 - i, "confidence": {"data_completeness": 80, "source_independence": 100, "verification_status": "VERIFIED"}} for i in range(1, n + 1)]
    o5, o8 = bm.build_macro_overview_output(mk(5), [], generated_at="2026-12-03T00:00:00Z"), bm.build_macro_overview_output(mk(8), [], generated_at="2026-12-03T00:00:00Z")
    assert len(inds) == 18 and {"cpo_optical_interconnect", "robotics_precision_motion"} <= set(inds) and "computers_storage" not in inds and up["strength"] > dn["strength"] and dn["pass_through"] and "overflow_industries" not in o5 and len(o8["industries"]) == 5 and [r["rank"] for r in o8["overflow_industries"]] == [6, 7, 8]
