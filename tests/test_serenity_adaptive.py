"""Offline tests for serenity_adaptive."""
import pytest

import serenity_adaptive as ad

S, FX = ad.score_adaptive_serenity, {"TWD": .031, "JPY": .0067, "KRW": .00073, "SEK": .095}
HW, SW, BIO, EN, FIN, CON = ad.A
GLOBAL = {  # src, ccy, local rev, sector, market, arch
    "TSM": ("sec_ifrs", "TWD", 3.5e12, "Semiconductors", "US", HW),
    "2330.TW": ("tw_bulk", "TWD", 3.6e12, "半導體業", "TW", HW),
    "2059.TW": ("tw_bulk", "TWD", 1.2e10, "電腦及週邊設備業", "TW", HW),
    "5274.TWO": ("tw_bulk", "TWD", 7e9, "半导体", "TW", HW),
    "8035.T": ("yahoo_fund", "JPY", 2.4e12, "Semiconductor Equipment", "JP", HW),
    "000660.KS": ("yahoo_fund", "KRW", 6.6e13, "Semiconductors", "KR", HW),
    "BHP.AX": ("yahoo_fund", "USD", 5.6e10, "Metals & Mining", "AU", EN),
    "SIVE.ST": ("yahoo_fund", "SEK", 3.2e8, "Semiconductors", "SE", HW)}


def feats(sym, src="sec_gaap", ccy="USD", rev=1e9, sector="semiconductor", adv=2e7, extra=None, yf=None, **more):
    base = {"currency": ccy, "revenue_ttm": rev, "gross_profit": rev / 2, "sector_text": sector, "revenue_yoy": .3,
            "revenue_yoy_prev": .1, "gross_margin_change": .03, **(extra or {})}
    srcs = {"yahoo_fund": {"adv": adv, **(yf or {})}, **more}
    srcs[src] = {**srcs.get(src, {}), **base}
    return ad.build_unified_features(sym, srcs, FX)


@pytest.mark.parametrize("sym", GLOBAL)
def test_global_fx_fusion(sym):
    src, ccy, rev, sector, market, arch = GLOBAL[sym]
    f = feats(sym, src, ccy, rev, sector)
    r = S(f)
    assert f["revenue_ttm_usd"] == pytest.approx(rev * FX.get(ccy, 1))
    assert (f["market"], f["provenance"]["source"], f["provenance"]["currency"]) == (market, src, ccy)
    assert "NO_REVENUE_BASIS" not in r["forensic_flags"] and r["score"] > 0
    assert r["archetype_info"]["archetype"] == arch


def test_tw_bulk_authority_and_missing_fx():
    tw = {"currency": "TWD", "revenue_ttm": 1e10, "rev_yoy_pct": 25, "gm_pct": 40}
    f = ad.build_unified_features("2059.TW", {"tw_bulk": tw, "yahoo_fund": {"revenue_yoy": .9}}, FX)
    assert (f["revenue_yoy"], f["gross_margin"], f["provenance"]["revenue_yoy"]) == (.25, .4, "tw_bulk")
    nofx = ad.build_unified_features("X.ST", {"yahoo_fund": {"currency": "SEK", "revenue_ttm": 1e9}}, {})
    assert "revenue_ttm_usd" not in nofx and "NO_REVENUE_BASIS" in S(nofx)["forensic_flags"]


@pytest.mark.parametrize("m,arch", [
    ({"gross_margin": .8, "rd_to_revenue": .2, "fcf_margin": .25}, SW),
    ({"gross_margin": .85, "rd_to_revenue": .6, "fcf_margin": -.5}, BIO),
    ({"gross_margin": .15, "capex_to_revenue": .25}, EN),
    ({"gross_margin": .45, "capex_to_revenue": .3, "rd_to_revenue": .08, "inv_to_rev": .12}, HW)])
def test_shape_inference(m, arch):
    info = ad.infer_dynamic_archetype("9999.T", metrics=m)
    assert (info["archetype"], info["basis"]) == (arch, "FINANCIAL_SHAPE") and info["confidence"] > 1 / 6
    assert ad.infer_dynamic_archetype("9999.T")["basis"] == "NO_EVIDENCE"  # no default


@pytest.mark.parametrize("text,arch", [("雲端資安", SW), ("生技製藥", BIO), ("鋼鐵", EN), ("金控", FIN),
                                       ("食品通路", CON), ("软件", SW), ("散热", HW)])
def test_chinese_keywords(text, arch):
    assert ad.infer_dynamic_archetype("1234.TW", sector_text=text)["archetype"] == arch


def test_recession_bottleneck_outranks_peers():
    peers = [feats(f"P{i}", extra={"revenue_yoy": y, "revenue_yoy_prev": 0, "gross_margin_change": -.02})
             for i, y in enumerate((-.15, -.1, -.08, -.06, -.05, -.05, -.04, -.02, 0, .01))]
    star = feats("STAR", extra={"revenue_yoy": .14, "revenue_yoy_prev": .02, "gross_margin_change": .05,
                                "op_leverage": .2, "fcf": 1.5e8})
    stats = ad.compute_universe_stats(peers + [star])
    assert stats["median"]["revenue_yoy"] == pytest.approx(-.05)
    t = ad.partition_global_tiers([S(f, stats) for f in peers + [star]], main_top_n=5)
    top = t["main_pool"][0]
    assert top["symbol"] == "STAR" and len(t["main_buffer"]) == 6
    assert top["percentile_composite"] > 80 and top["percentiles"]["rev_yoy_pctile"] > .9


def test_discovery_radar():
    t = ad.partition_global_tiers([S(feats("SIVE.ST", "yahoo_fund", "SEK", 3.2e8, adv=4e6)),
                                   S(feats("MID", rev=5e8, adv=1e6)), S(feats("BIG"))])
    radar = {r["symbol"]: r for r in t["discovery_radar"]}
    assert [r["symbol"] for r in t["main_pool"]] == ["BIG"] and t["markets"] == ["SE", "US"]
    assert radar["SIVE.ST"]["revenue_ttm_usd"] == pytest.approx(3.04e7) and radar["SIVE.ST"]["score"] > 0
    assert radar["SIVE.ST"]["risk_tags"] == ["SMALL_CAP_DISCOVERY", "LIQUIDITY_TIER_B"]
    assert radar["MID"]["risk_tags"] == ["LIQUIDITY_TIER_B"]


@pytest.mark.parametrize("extra,code", [
    ({"shares_yoy": .2}, "TOXIC_DILUTION"), ({"gross_margin_change": -.1}, "SEVERE_MARGIN_COLLAPSE"),
    ({"active_atm": .5}, "ACTIVE_ATM_VETO"), ({"gross_profit": -1}, "GROSS_PROFIT_NONPOSITIVE"),
    ({"cash": 1e8, "cfo": -2e8}, "RUNWAY_CRITICAL")])
def test_hard_vetoes(extra, code):
    r = S(feats("BAD", extra=extra))
    assert code in r["vetoes"] and r["score"] == 0.0
    assert not any(ad.partition_global_tiers([r]).values())


def test_score_ignores_options_momentum_macro():
    stats = ad.compute_universe_stats([feats(f"U{i}", extra={"revenue_yoy": i / 10}) for i in range(6)])
    a = S(feats("X", options_summary={"atm_iv": .25}, yf={"ret_6m": 0}), stats)
    b = S(feats("X", options_summary={"atm_iv": .9, "call_put_oi_ratio": 2}, yf={"ret_6m": .5}), stats, {"vix": 30})
    assert (a["score"], a["core_score"]) == (b["score"], b["core_score"])
    assert a["confirmation_badges"] == ["OPTIONS_IV_CALM"]
    assert b["confirmation_badges"] == ["OPTIONS_IV_HIGH", "OPTIONS_OI_CALL_DOMINANT", "PRICE_MOMENTUM_UP", "MACRO_VIX_STRESS"]


def test_two_year_stack():
    f = feats("RB", extra={"revenue_yoy": .5, "revenue_yoy_prev": -.4})
    assert f["revenue_stack_2y"] == pytest.approx(-.1)
    assert ad.effective_growth(.5, -.4) == pytest.approx((1.5 * .6) ** .5 - 1)
    assert "EASY_COMP_2Y_STACK" in S(f)["forensic_flags"]
