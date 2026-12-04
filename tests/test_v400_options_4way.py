"""v4.0 Workbench 4-way options: zero-cost source router, HV / Parkinson / Black-Scholes reference bands, weekly + monthly cycles,
conservative sell legs and the fail-closed BUY_CALL / BUY_PUT gates. Offline, synthetic rows only."""
from __future__ import annotations

import json
import math
import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import option_delta_model as bs  # noqa: E402
import workbench_options_4way as w4  # noqa: E402

CFG, AS_OF, SPOT = w4.load_cfg(), date(2026, 12, 1), 100.0
US = {"route": "US_PUBLIC_CHAIN", "status": "DELAYED_PUBLIC", "executable": True, "flags": ["INDICATIVE"]}
BASE_CTX = {"phase": "EARLY_VALIDATION", "iv_rank": 30, "hv30": 0.38, "catalyst_days": 30, "bear_floor": 95.0, "earnings_date": "2026-12-10"}


def row(t, k, d, bid, ask, exp="2026-12-18", **kw):
    return {"type": t, "strike": k, "expiry": exp, "bid": bid, "ask": ask, "delta": d, "iv": 0.40, "oi": 500, "volume": 50, **kw}


def chain(**patch_calls):
    rows = []
    for exp in ("2026-12-04", "2026-12-18"):
        rows += [row("C", 100.0, 0.52, 3.0, 3.2, exp), row("C", 105.0, 0.25, 1.5, 1.6, exp), row("C", 110.0, 0.21, 0.8, 0.86, exp),
                 row("P", 100.0, -0.48, 3.0, 3.2, exp), row("P", 95.0, -0.27, 1.4, 1.5, exp), row("P", 90.0, -0.15, 0.5, 0.55, exp)]
    rows = [{**r, **patch_calls} if r["type"] == "C" and patch_calls else r for r in rows]
    return {"spot": SPOT, "rows": rows}


def rec(ctx=None, ch=None, source=US):
    return w4.recommend_4way_options(ch or chain(), {**BASE_CTX, **(ctx or {})}, as_of=AS_OF, source=source, cfg=CFG)


@pytest.mark.parametrize("symbol,adr_chain,route,status,flag", [
    ("AAPL", None, "US_PUBLIC_CHAIN", "DELAYED_PUBLIC", "INDICATIVE"),
    ("SIVE.ST", None, "NORDIC_PUBLIC_CHAIN", "DELAYED_PUBLIC", "INDICATIVE"),
    ("2330.TW", None, "TAIFEX_EOD_LOCAL", "EOD_NON_EXECUTABLE", "NEVER_PUBLIC_KV"),
    ("6758.T", {"rows": [{"bid": 0.5, "oi": 100}]}, "US_ADR_CHAIN", "DELAYED_PUBLIC", "ADR_PROXY"),
    ("6758.T", {"rows": [{"bid": 0.5, "oi": 99}]}, "THEORETICAL", "NO_LICENSED_PUBLIC_CHAIN", "ADR_CHAIN_ILLIQUID"),
    ("6758.T", {"rows": [{"bid": 0.0, "oi": 900}]}, "THEORETICAL", "NO_LICENSED_PUBLIC_CHAIN", "ADR_CHAIN_ILLIQUID"),
    ("6758.T", None, "THEORETICAL", "NO_LICENSED_PUBLIC_CHAIN", "ADR_CHAIN_NOT_READ"),
    ("DEMO.DE", None, "THEORETICAL", "NO_LICENSED_PUBLIC_CHAIN", "NO_LIQUID_US_ADR"),
    ("BHP.AX", None, "THEORETICAL", "NO_LICENSED_PUBLIC_CHAIN", "NO_LIQUID_US_ADR"),
    ("RELIANCE.NS", None, "THEORETICAL", "NO_LICENSED_PUBLIC_CHAIN", "THEORETICAL_REFERENCE_ONLY"),
])
def test_router(symbol, adr_chain, route, status, flag):
    got = w4.resolve_option_source(symbol, adr_chain=adr_chain, cfg=CFG)
    assert (got["route"], got["status"], flag in got["flags"], got["public_kv"], got["track"]) == (route, status, True, False, "WORKBENCH_LOCAL_ONLY")
    if route == "US_ADR_CHAIN":
        assert (got["underlying"], got["adr_ratio_verified"]) == ("SONY", False)
    if symbol == "2330.TW":
        assert (got["executable"], got["adr_alternate"]) == (False, "TSM")


def test_adr_map_keeps_public_listings_and_adds_global_workbench_adrs():
    doc = json.loads((ROOT / "config/option-adr-map-v1.json").read_text("utf-8"))
    assert {k: (v["adr"], v["ratio"]) for k, v in doc["listings"].items()} == {"2330.TW": ("TSM", 5), "2303.TW": ("UMC", 5), "3711.TW": ("ASX", 2)}
    assert doc["covered_markets"] == {"US": "美股", "SWEDEN": "Nasdaq Stockholm"}
    assert {v["market"] for v in doc["workbench_liquid_adrs"].values()} >= {"TW", "JP", "KR", "EU", "UK", "CA", "HK"}
    m = w4.load_adr_map()
    assert (m["2330.TW"]["ratio_verified"], m["ASML.AS"]["adr"], m["9988.HK"]["ratio_verified"]) == (True, "ASML", False)


def test_hv_parkinson_and_vol_pack():
    closes = [100 * (1.01 if i % 2 else 1.0) for i in range(70)]
    assert w4.hv(closes, 20) == pytest.approx(math.log(1.01) * math.sqrt(20 / 19) * math.sqrt(252), rel=1e-6)
    assert w4.hv(closes[:20], 20) is None
    hi, lo = [math.exp(0.02)] * 25, [1.0] * 25
    assert w4.parkinson(hi, lo, 20) == pytest.approx(math.sqrt(0.02 ** 2 / (4 * math.log(2))) * math.sqrt(252))
    vp = w4.vol_pack([{"close": c, "high": c * 1.01, "low": c * 0.99} for c in closes], CFG)
    assert set(vp) == {"hv20", "hv30", "hv60", "parkinson"} and all(v > 0 for v in vp.values())


def test_theoretical_bands_hit_target_deltas():
    tb = w4.theoretical_bands(100.0, 0.30, 30, cfg=CFG)
    assert tb["basis"] == "THEORETICAL_REFERENCE_ONLY"
    calls, puts = tb["bands"]["SELL_CALL"], tb["bands"]["SELL_PUT"]
    assert [c["strike"] for c in calls] == sorted(c["strike"] for c in calls) and all(c["strike"] > 100 for c in calls)
    assert all(p["strike"] < 100 and p["breakeven"] < p["strike"] for p in puts)
    for c in calls:
        assert bs.bs_call_delta(100.0, c["strike"], 30 / 365, 0.30, 0.04, None) == pytest.approx(c["abs_delta"], abs=0.002)
        assert c["breakeven"] == pytest.approx(c["strike"] + c["premium"], abs=1e-3)
    assert w4.theoretical_bands(100.0, None, 30, cfg=CFG) is None


def test_theoretical_route_shows_sell_references_and_rejects_buys():
    src = w4.resolve_option_source("DEMO.DE", cfg=CFG)
    out = w4.recommend_4way_options(None, {"spot": 50.0, "vol": {"hv30": 0.3, "parkinson": 0.35}}, as_of=AS_OF, source=src, cfg=CFG)
    for cyc in out["cycles"].values():
        assert (cyc["SELL_CALL"]["status"], cyc["SELL_CALL"]["vol"], cyc["SELL_PUT"]["status"]) == ("THEORETICAL_REFERENCE_ONLY", 0.35, "THEORETICAL_REFERENCE_ONLY")
        assert cyc["BUY_CALL"]["rejection_reasons"] == cyc["BUY_PUT"]["rejection_reasons"] == ["NO_EXECUTABLE_PUBLIC_QUOTE:NO_LICENSED_PUBLIC_CHAIN"]


@pytest.mark.parametrize("dates,venue,verified,want", [
    (["2026-12-04", "2026-12-18"], "US", (), {"WEEKLY": "2026-12-04", "MONTHLY": "2026-12-18"}),
    (["2026-12-04", "2026-12-17"], "US", (date(2026, 12, 17),), {"WEEKLY": "2026-12-04", "MONTHLY": "2026-12-17"}),
    (["2026-12-02", "2026-12-16"], "TAIFEX", (), {"WEEKLY": "2026-12-02", "MONTHLY": "2026-12-16"}),
    (["2026-12-11"], "US", (), {"WEEKLY": "2026-12-11"}),
])
def test_cycles(dates, venue, verified, want):
    assert {k: v.isoformat() for k, v in w4.cycle_expiries(dates, AS_OF, verified, venue).items()} == want


def test_sell_call_balanced_vs_early_inflection_high_strike():
    early = rec()["cycles"]["MONTHLY"]["SELL_CALL"]
    mature = rec({"phase": "SCALING"})["cycles"]["MONTHLY"]["SELL_CALL"]
    assert (early["strike"], early["preference"], early["flags"]) == (110.0, "HIGH_STRIKE", ["CAP_RISK_EARLY_INFLECTION"])
    assert (mature["strike"], mature["preference"], mature["entry_fill"], mature["flags"]) == (105.0, "BALANCED", 1.5, [])


@pytest.mark.parametrize("floor,flag", [(95.0, "MARGIN_OF_SAFETY_OK"), (90.0, "MARGIN_OF_SAFETY_THIN"), (None, "BEAR_FLOOR_UNKNOWN")])
def test_sell_put_margin_of_safety(floor, flag):
    got = rec({"bear_floor": floor})["cycles"]["MONTHLY"]["SELL_PUT"]
    assert (got["strike"], got["effective_net_assignment_price"], got["flags"]) == (95.0, 93.6, [flag])


def test_buy_call_passes_with_full_disclosures():
    out = rec()
    got = out["cycles"]["MONTHLY"]["BUY_CALL"]
    assert (got["status"], got["strike"], got["entry_fill"], got["max_loss_usd"], got["breakeven_price"], got["breakeven_move_pct"]) == ("CANDIDATE", 100.0, 3.2, 320.0, 103.2, 3.2)
    assert got["flags"] == ["EARNINGS_IV_CRUSH_RISK"] and out["cycles"]["WEEKLY"]["BUY_CALL"]["flags"] == []
    assert got["daily_theta_decay_pct"] > 0 and got["expected_move_1sigma_pct"] == pytest.approx(0.40 * math.sqrt(17 / 365) * 100, abs=1e-3)
    assert (out["public_kv"], out["track"]) == (False, "WORKBENCH_LOCAL_ONLY")


@pytest.mark.parametrize("ctx,calls,reason", [
    ({"iv_rank": 50, "hv30": 0.20}, {}, "IV_TOO_RICH"),
    ({"iv_rank": 50}, {}, "IV_TOO_RICH"),
    ({"iv_rank": 30, "hv30": 0.20}, {}, "IV_TOO_RICH"),
    ({"iv_rank": None, "hv30": None}, {}, "IV_CONTEXT_MISSING"),
    ({"phase": "MATURE"}, {}, "PHASE_NOT_ELIGIBLE:MATURE"),
    ({"vetoes": ["ATM_SALES_OVERHANG"]}, {}, "VETO:ATM_SALES_OVERHANG"),
    ({"phase": "BROKEN"}, {}, "VETO:BROKEN"),
    ({"catalyst_days": None}, {}, "NO_CATALYST_60D_OR_EXPECTATION_GAP"),
    ({"catalyst_days": 90, "expectation_gap": 0.0}, {}, "NO_CATALYST_60D_OR_EXPECTATION_GAP"),
    ({}, {"bid": 0.0}, "CONTRACT:BID_NOT_POSITIVE"),
    ({}, {"oi": 99}, "CONTRACT:OPEN_INTEREST_LOW"),
    ({}, {"volume": 9}, "CONTRACT:VOLUME_LOW"),
    ({}, {"bid": 1.0, "ask": 1.5}, "CONTRACT:SPREAD_TOO_WIDE"),
    ({}, {"iv": 0.05}, "CONTRACT:BREAKEVEN_BEYOND_1_25X_EXPECTED_MOVE"),
    ({}, {"delta": 0.80}, "CONTRACT:DELTA_OUT_OF_BAND"),
])
def test_buy_call_fails_closed_with_explicit_reasons(ctx, calls, reason):
    got = rec(ctx, chain(**calls))["cycles"]["MONTHLY"]["BUY_CALL"]
    assert got["status"] == "REJECTED" and reason in got["rejection_reasons"] and "strike" not in got


def test_buy_call_expectation_gap_substitutes_for_catalyst():
    assert rec({"catalyst_days": None, "expectation_gap": 0.2})["cycles"]["MONTHLY"]["BUY_CALL"]["status"] == "CANDIDATE"


@pytest.mark.parametrize("ctx,status,reason", [
    ({}, "REJECTED", "NO_BEARISH_TRIGGER_OR_PROTECTIVE_HEDGE"),
    ({"phase": "BROKEN"}, "CANDIDATE", None),
    ({"flags": ["8K_KILLER"]}, "CANDIDATE", None),
    ({"bearish": True}, "CANDIDATE", None),
    ({"mode": "PROTECTIVE_HEDGE", "long_top20": True}, "CANDIDATE", None),
    ({"mode": "PROTECTIVE_HEDGE", "long_top20": False}, "REJECTED", "NO_BEARISH_TRIGGER_OR_PROTECTIVE_HEDGE"),
    ({"phase": "BROKEN", "iv_rank": 45, "hv30": 0.30}, "REJECTED", "IV_TOO_RICH"),
    ({"phase": "BROKEN", "iv_rank": 45, "hv30": 0.40}, "REJECTED", "IV_TOO_RICH"),   # a cheap iv/hv30 never rescues a rich IV rank (AND, not OR)
    ({"phase": "BROKEN", "iv_rank": 38, "hv30": 0.30}, "REJECTED", "IV_TOO_RICH"),   # nor the reverse
    ({"phase": "BROKEN", "iv_rank": None, "hv30": 0.35}, "CANDIDATE", None),
])
def test_buy_put_triggers_and_gates(ctx, status, reason):
    got = rec(ctx)["cycles"]["MONTHLY"]["BUY_PUT"]
    assert got["status"] == status
    if reason:
        assert reason in got["rejection_reasons"]
    else:
        assert (got["strike"], got["entry_fill"], got["breakeven_price"], got["max_loss_usd"]) == (100.0, 3.2, 96.8, 320.0)


def test_eod_source_never_executes_buys_and_marks_sells():
    src = w4.resolve_option_source("2330.TW", cfg=CFG)
    ch = {"spot": SPOT, "rows": [{**r, "expiry": "2026-12-16" if r["expiry"] == "2026-12-18" else "2026-12-02"} for r in chain()["rows"]]}
    for cyc in rec({"phase": "BROKEN"}, ch, src)["cycles"].values():
        assert cyc["SELL_PUT"]["status"] == "EOD_REFERENCE" and "EOD_NON_EXECUTABLE" in cyc["SELL_PUT"]["flags"]
        assert "SOURCE_NOT_EXECUTABLE:EOD_NON_EXECUTABLE" in cyc["BUY_PUT"]["rejection_reasons"]


def test_atm_iv_is_the_strike_closest_to_spot_not_a_chain_median():
    ch = chain()
    for r in ch["rows"]:
        if r["type"] == "C" and r["strike"] != 100.0: r["iv"] = 0.90   # a rich wing would move a median; the ATM strike decides
    assert rec({"iv_rank": None, "hv30": 0.38}, ch)["cycles"]["MONTHLY"]["BUY_CALL"]["status"] == "CANDIDATE"
    for r in ch["rows"]:
        if r["type"] == "C" and r["strike"] == 100.0: r["iv"] = 0.90
    assert "IV_TOO_RICH" in rec({"iv_rank": None, "hv30": 0.38}, ch)["cycles"]["MONTHLY"]["BUY_CALL"]["rejection_reasons"]


@pytest.mark.parametrize("years,vol,target", [(2.0, 3.0, 0.25), (30 / 365, 0.30, 1.5), (30 / 365, 0.30, -0.1)])
def test_strike_for_delta_refuses_targets_outside_the_bracket(years, vol, target):
    assert w4._strike_for_call_delta(100.0, years, vol, target, 0.04) is None   # no silent clamp at 5 x spot (vol 300%, 2y: delta(500) ~ 0.96)
    assert w4._strike_for_call_delta(100.0, 30 / 365, 0.30, 0.25, 0.04) > 100.0


ADR = {"route": "US_ADR_CHAIN", "status": "DELAYED_PUBLIC", "executable": True, "flags": ["INDICATIVE", "ADR_PROXY"], "underlying": "SONY", "adr_ratio": None, "adr_ratio_verified": False}


@pytest.mark.parametrize("ctx,flag", [
    ({"bear_floor": 2800.0, "spot": 3200.0}, "BEAR_FLOOR_ADR_UNCONVERTED"),        # a local (JPY) floor is never compared with a USD ADR price
    ({"bear_floor": 2800.0, "bear_floor_usd": 95.0}, "MARGIN_OF_SAFETY_OK"),
    ({"bear_floor": 2800.0, "fx_rate": 0.0065, "adr_ratio": 5}, "MARGIN_OF_SAFETY_THIN"),   # 2800 x 0.0065 x 5 = 91.0 USD per ADS < 93.6
    ({"bear_floor": 2800.0, "fx_rate": 0.0070, "adr_ratio": 5}, "MARGIN_OF_SAFETY_OK"),     # 98.0 >= 93.6
    ({}, "BEAR_FLOOR_UNKNOWN"),
])
def test_adr_route_keeps_usd_and_local_currency_apart(ctx, flag):
    out = w4.recommend_4way_options(chain(), {"phase": "SCALING", **ctx}, as_of=AS_OF, source=ADR, cfg=CFG)
    leg = out["cycles"]["MONTHLY"]["SELL_PUT"]
    assert (leg["strike"], leg["moneyness"]) == (95.0, 0.95)   # priced from the ADR chain spot (100 USD), never the local 3200
    assert leg["flags"] == [flag]
    assert w4.recommend_4way_options({"rows": chain()["rows"]}, {"spot": 3200.0}, as_of=AS_OF, source=ADR, cfg=CFG)["cycles"]["WEEKLY"]["SELL_PUT"]["status"] == "NO_VOL_HISTORY"
