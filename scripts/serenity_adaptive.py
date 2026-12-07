"""Wave 1E adaptive Serenity: USD fusion, metadata-free archetypes, percentile scores, global tiers."""
import math
import statistics
from bisect import bisect_left, bisect_right

import serenity_archetypes as sa

TIERS = {"sec_gaap": 0, "sec_ifrs": 0, "tw_bulk": 1, "yahoo_fund": 2}  # authority tier, then freshest as_of
MONEY = ("revenue_ttm", "gross_profit", "cash", "debt", "ar", "inventory", "cfo", "net_income", "fcf", "capex", "rd")
SHARE = dict(gross_margin="gross_profit", fcf_margin="fcf", capex_to_revenue="capex", rd_to_revenue="rd", inv_to_rev="inventory")
PCT_ALIAS = {"rev_yoy": "revenue_yoy", "gm": "gross_margin"}
SUFFIX = {"TW": "TW", "TWO": "TW", "T": "JP", "KS": "KR", "KQ": "KR", "ST": "SE", "AX": "AU", "L": "UK", "HK": "HK", "TO": "CA", "V": "CA", "NS": "IN", "SI": "SG", "SW": "CH"}
A = sa.ARCHETYPES
MULTI_KW = dict(zip(A, (  # extra terms, substring-matched
    "半导体 晶圓 晶圆 設備 设备 光通讯 ccl 散熱 散热 伺服器 服务器 電源 电源", "软件 云端 资安", "制药 医材",
    "能源 原物料 原材料 航运 水泥 钢铁", "金控 银行 证券", "通路")))
SHAPE = dict(zip(A, (  # (feature, lo, hi, weight): evidence ramps 0->1 from lo to hi
    (("capex_to_revenue", .05, .2, 1), ("rd_to_revenue", .03, .1, .7), ("inv_to_rev", .05, .15, .7)),
    (("gross_margin", .55, .75, 2), ("fcf_margin", 0, .2, .7)),
    (("rd_to_revenue", .25, .5, 3), ("fcf_margin", 0, -.3, 1.5)),
    (("capex_to_revenue", .1, .3, 1.2), ("gross_margin", .4, .15, 1)),
    (),  # FIN: no COGS shape
    (("inv_to_rev", .08, .2, 1), ("cfo_to_ni", .9, 1.4, .7)))))
STATS = {
    "revenue_yoy": "rev_yoy_pctile", "revenue_accel": "rev_accel_pctile", "gross_margin_change": "gm_expand_pctile",
    "op_leverage": "op_lev_pctile", "fcf_conversion": "fcf_conv_pctile", "tw_3m_inflection": "tw_3m_inflection_pctile"}
PCT_W = dict(zip(STATS.values(), (.25, .15, .2, .15, .15, .1)))
PV5 = {k: k for k in (
    "revenue_yoy", "revenue_yoy_prev", "gross_margin", "gross_margin_change", "fcf_margin", "rpo_yoy",
    "capex_to_revenue", "inventory_yoy", "ar_yoy", "shares_yoy", "runway_quarters")}
PV5.update(revenue_ttm="revenue_ttm_usd", cfo="cfo_usd", net_income="net_income_usd", operating_leverage="op_leverage")
BADGES = (("atm_iv", .6, .3, "OPTIONS_IV", "HIGH", "CALM"),  # (input, hi, lo, badge, >= hi, <= lo)
          ("call_put_oi_ratio", 1.5, .67, "OPTIONS_OI", "CALL_DOMINANT", "PUT_DOMINANT"),
          ("inst_net_shares", 1, -1, "TW_INST", "NET_BUY", "NET_SELL"), ("ret_6m", .2, -.2, "PRICE_MOMENTUM", "UP", "DOWN"),
          ("vix", 25, 16, "MACRO_VIX", "STRESS", "CALM"), ("hy_oas", 5, 3.5, "MACRO_CREDIT", "STRESS", "CALM"))


def _num(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def _div(a, b):
    return None if a is None or b is None or b == 0 else a / b


def market_of(symbol):
    suf = symbol.rsplit(".", 1)[1].upper() if "." in symbol else ""
    return SUFFIX.get(suf, "EU" if len(suf) > 1 else "US")  # BRK.B stays US


def effective_growth(yoy, prev):
    if yoy is None or prev is None or prev >= 0:
        return yoy
    b = min(1.0, -prev / 0.2) / 2  # weak prior year: blend toward the 2Y CAGR
    return (1 + max(-0.9, yoy)) ** (1 - b) * (1 + max(-0.9, prev)) ** b - 1


def _normalize(src, fx):
    out = {k: _num(v) for k, v in src.items() if k not in MONEY and _num(v) is not None}
    for k, v in list(out.items()):
        if k.endswith("_pct"):
            out.setdefault(PCT_ALIAS.get(k[:-4], k[:-4]), v / 100)
    ccy = str(src.get("currency") or "USD").upper()
    fx = {"USD": 1.0, **fx}  # USD per unit; unknown stays None
    rate, loc = _num(fx.get(ccy)), {k: _num(src.get(k)) for k in MONEY}
    out.update({k + "_usd": v * rate for k, v in loc.items() if v is not None and rate is not None})
    cfo, ni = loc["cfo"], loc["net_income"]
    der = {k: _div(loc[n], loc["revenue_ttm"]) for k, n in SHARE.items()}
    der["cfo_to_ni"] = _div(cfo, ni) if (ni or 0) > 0 else None
    der["runway_quarters"] = _div(loc["cash"], -cfo / 4) if (cfo or 0) < 0 else None
    out.update({k: v for k, v in der.items() if v is not None and k not in out})
    dollar = [c * v for b in (src.get("bars") or ())[-20:] if (c := _num(b.get("close"))) and (v := _num(b.get("volume")))]
    adv, p_rate = out.pop("adv", None) or _div(sum(dollar), len(dollar)), _num(fx.get(str(src.get("price_currency") or ccy).upper()))
    if adv is not None and p_rate is not None:
        out["adv_usd"] = adv * p_rate
    return out, ccy


def build_unified_features(symbol, sources, fx_rates, macro=None):
    sym, names = str(symbol).upper(), [n for n in TIERS if isinstance(sources.get(n), dict)]
    order = sorted(sorted(names, key=lambda n: str(sources[n].get("as_of") or ""), reverse=True), key=TIERS.get)
    norm = {n: _normalize(sources[n], fx_rates or {}) for n in order}
    feats, prov = {"symbol": sym, "market": market_of(sym)}, {}
    for key in dict.fromkeys(k for n in order for k in norm[n][0]):
        prov[key] = win = next(n for n in order if key in norm[n][0])
        feats[key] = norm[win][0][key]
    feats["sector_text"] = " ".join(str(sources[n].get(k) or "") for n in order for k in ("sector_text", "industry")).strip()
    feats["sic"] = next((sources[n]["sic"] for n in order if sources[n].get("sic") is not None), None)
    y, prev = feats.get("revenue_yoy"), feats.get("revenue_yoy_prev")
    if y is not None and prev is not None:
        feats["revenue_stack_2y"], prov["revenue_stack_2y"] = (1 + y) * (1 + prev) - 1, prov["revenue_yoy"]
    rs = prov.get("revenue_ttm_usd")
    prov.update(source=rs or next(iter(order), None), currency=norm[rs][1] if rs else None)
    return {**feats, "provenance": prov, "options": sources.get("options_summary") or {}, "macro": macro or {}}


def infer_dynamic_archetype(symbol, *, sic=None, sector_text="", metrics=None):
    out = lambda arch, conf, basis, w: {"archetype": arch, "confidence": conf, "basis": basis, "blend_weights": w}
    cls = sa.classify_archetype(symbol, sic, sector_text or "")  # no metrics: shape step below
    if (basis := cls["basis"]) in ("SIC", "KEYWORD"):
        return out(cls["archetype"], .95 if basis == "SIC" else .85, basis, {cls["archetype"]: 1.0})
    text, cfg = str(sector_text or "").lower(), sa.load_config()["archetypes"]
    hits = {a: sum(k in text for k in (*cfg[a]["keywords"], *MULTI_KW[a].split())) for a in A}
    best = max(A, key=hits.get)
    if hits[best]:
        return out(best, .8, "KEYWORD_MULTILINGUAL", {best: 1.0})
    ramp = lambda x, lo, hi: 0.0 if x is None else min(1.0, max(0.0, (x - lo) / (hi - lo)))
    raw = {a: sum(w * ramp(_num((metrics or {}).get(k)), lo, hi) for k, lo, hi, w in SHAPE[a]) for a in A}
    if not any(raw.values()):
        return out(None, 0.0, "NO_EVIDENCE", {a: 1 / len(A) for a in A})
    z = sum(math.exp(v) for v in raw.values())
    w = {a: round(math.exp(v) / z, 6) for a, v in raw.items()}
    top = max(A, key=w.get)
    return out(top, w[top], "FINANCIAL_SHAPE", w)


def _infer(f):
    return infer_dynamic_archetype(f["symbol"], sic=f.get("sic"), sector_text=f.get("sector_text") or "", metrics=f)


def _stat_values(f):
    prev = f.get("revenue_yoy_prev")
    g = effective_growth(f.get("revenue_yoy"), prev)
    rest = (f.get(k) for k in ("gross_margin_change", "op_leverage", "fcf_margin", "tw_3m_inflection"))
    return dict(zip(STATS, (g, None if g is None or prev is None else g - prev, *rest)))


def compute_universe_stats(feature_rows):
    overall, by_arch = {k: [] for k in STATS}, {}
    for f in feature_rows:
        bucket = by_arch.setdefault(str(_infer(f)["archetype"]), {k: [] for k in STATS})
        for k, v in _stat_values(f).items():
            if v is not None:
                overall[k].append(v)
                bucket[k].append(v)
    for k in STATS:
        overall[k].sort()
    for bucket in by_arch.values():
        for k in STATS:
            bucket[k].sort()
    rank = lambda vals, x: (bisect_left(vals, x) + bisect_right(vals, x)) / 2 / len(vals)

    def pctile(key, value, archetype=None):  # adds archetype peers once >= 5
        vals, peer = overall.get(key), (by_arch.get(str(archetype)) or {}).get(key) or []
        if vals:
            return rank(vals, value) if len(peer) < 5 else (rank(vals, value) + rank(peer, value)) / 2

    median = {k: statistics.median(v) if v else None for k, v in overall.items()}
    return {"overall": overall, "by_archetype": by_arch, "median": median, "pctile": pctile}


def _core_score(symbol, arch, m):
    if m.get("revenue_yoy") is None:  # sparse: deterministic fallback
        legs = ((m.get("gross_margin_change"), .02, .04), (m.get("fcf_margin"), .1, .15))
        parts = [sa.log_asinh_sigmoid(v, mu, tau) for v, mu, tau in legs if v is not None]
        return (100 * sum(parts) / len(parts) if parts else 0.0), ["SPARSE_FALLBACK"]
    kw = sa.load_config()["archetypes"][arch]["keywords"][0]  # pins the archetype
    r = sa.precision_score_v5(symbol, None, kw, m)
    return float(r["score"]), list(r["flags"])


def _vetoes(f):
    g = lambda k, missing: missing if (x := _num(f.get(k))) is None else x  # missing never vetoes
    cfo, ni = _num(f.get("cfo_usd")), _num(f.get("net_income_usd"))
    burning = cfo is not None and cfo < 0 and (ni is None or ni <= 0)
    return [c for c, on in (
        ("TOXIC_DILUTION", g("shares_yoy", 0) >= .2), ("ACTIVE_ATM_VETO", g("active_atm", 0) >= .5),
        ("GROSS_PROFIT_NONPOSITIVE", g("gross_profit_usd", 1) <= 0), ("SEVERE_MARGIN_COLLAPSE", g("gross_margin_change", 0) <= -.1),
        ("RUNWAY_CRITICAL", burning and g("runway_quarters", 99) < 4)) if on]


def _badges(f, macro):
    src = {**f, **(f.get("options") or {}), **macro}
    vals = ((_num(src.get(k)), *rest) for k, *rest in BADGES)
    return [f"{b}_{up if x >= hi else down}" for x, hi, lo, b, up, down in vals if x is not None and not lo < x < hi]


def score_adaptive_serenity(features, universe_stats=None, macro=None):
    f, info = features, _infer(features)
    m = {k: f[s] for k, s in PV5.items() if f.get(s) is not None}  # fundamentals only
    arch, blend = info["archetype"], {a: w for a, w in info["blend_weights"].items() if w >= .05}
    parts = {a: _core_score(f["symbol"], a, m) for a in blend}
    core = round(sum(w * parts[a][0] for a, w in blend.items()) / sum(blend.values()), 6)
    prev, flags = f.get("revenue_yoy_prev"), list(parts[arch or A[0]][1])
    flags += [c for c, on in (
        ("NO_REVENUE_BASIS", f.get("revenue_ttm_usd") is None),
        ("EASY_COMP_2Y_STACK", prev is not None and prev < 0 < (f.get("revenue_yoy") or 0))) if on]
    raw = {k: universe_stats["pctile"](k, v, arch) for k, v in _stat_values(f).items() if v is not None} if universe_stats else {}
    pct = {STATS[k]: round(p, 6) for k, p in raw.items() if p is not None}
    wsum = sum(PCT_W[k] for k in pct)
    comp = round(100 * sum(PCT_W[k] * p for k, p in pct.items()) / wsum, 6) if wsum else None
    vetoes = _vetoes(f)
    score = 0.0 if vetoes else round(core if comp is None else (core + comp) / 2, 6)
    return {**{k: f.get(k) for k in ("symbol", "market", "revenue_ttm_usd", "adv_usd", "provenance")}, "score": score,
            "core_score": core, "percentile_composite": comp, "percentiles": pct, "archetype_info": info,
            "vetoes": vetoes, "forensic_flags": flags, "confirmation_badges": _badges(f, macro or f.get("macro") or {})}


def partition_global_tiers(scored_rows, *, main_top_n=20, main_buffer=10, discovery_top_n=20):
    main, disc = [], []
    for r in sorted((r for r in scored_rows if not r.get("vetoes")), key=lambda r: (-r["score"], r["symbol"])):
        rev, adv = _num(r.get("revenue_ttm_usd")) or 0, _num(r.get("adv_usd")) or 0
        if rev >= 200e6 and adv >= 5e6:
            main.append(r)
        elif 15e6 <= rev < 200e6 or (rev >= 200e6 and adv >= 300e3):
            tags = ["SMALL_CAP_DISCOVERY"] * (rev < 200e6) + ["LIQUIDITY_TIER_B"] * (adv < 5e6)
            disc.append({**r, "risk_tags": tags})
    tag = lambda xs, tier, start=0: [{"risk_tags": [], **x, "tier": tier, "rank": i} for i, x in enumerate(xs, start + 1)]
    pool, radar = main[:main_top_n], disc[:discovery_top_n]
    return {"main_pool": tag(pool, "MAIN"), "main_buffer": tag(main[main_top_n:main_top_n + main_buffer], "MAIN_BUFFER", main_top_n),
            "discovery_radar": tag(radar, "DISCOVERY"), "markets": sorted({r["market"] for r in pool + radar})}
