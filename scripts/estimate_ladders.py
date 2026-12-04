"""v3.4.6 (2b) estimate ladders: 營收預估 L1-L5, 訂單預估 L1-L5 and 股價成長預估 (T06, T07a/b, T08)."""
from __future__ import annotations

import math, re, statistics, sys
from datetime import date
from pathlib import Path
from typing import Any, Mapping
sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_t05_prices_fx as t05, core_primitives as cp, revenue_consensus_quarterly as consensus, revenue_trend as rt  # noqa: E402

SCHEMA, ANCHOR_MAX_DAYS, LAYER_MIN, PEER_CAP = "estimate-ladders-v1", rt.MAX_ANCHOR_DAYS, 3, 0.30
OWN_LABEL, OWN_CLAMP, PEER_LAYER_MIN, SANITY, LIABILITY_MIN, RPO_JUMP = "自身年增延續（±50%）", 0.50, 5, (0.3, 2.5), 0.05, 3.0
PS_MIN_SAMPLES, PS_FACT_MIN, FILING_LAG_DAYS, PS_WEEKS = 60, 26, 45, 104
PX_HORIZON_WEEKS, PX_ORIGIN_STEP, PX_MIN_HISTORY, PX_BACKTEST_MIN, PX_BASE_RANGE, PX_SPREAD_MAX = 52, 4, 40, 6, (-80.0, 300.0), 300.0
PX_RANGE_REASON, PX_SPREAD_REASON = "超出模型可信範圍:基準12M超出-80%至+300%", "超出模型可信範圍:熊牛價差過大"
REV_LABELS = {1: "公司財測", 2: "分析師共識(>=3家)", 3: "趨勢法", 4: "歷史年增", 5: "同層成長中位數"}
ORD_LABELS = {1: "RPO乘公司揭露認列比例", 2: "公司揭露年度新增訂單指引", 3: "RPO乘同層12個月認列比例", 4: "預收款/合約負債(不是訂單)", 5: "營收推估需求量(非已簽約訂單)"}
HALVED, REV_HOLD = "線性折半推估", "不外推：年增過高或屬週期性"

sig = lambda x, n=3: float(f"{x:.{n}g}")
_num, _pos, _day = cp.finite_float, cp.pos_float, rt._day
_clamp = lambda g: min(rt.GROWTH_CAP, max(rt.GROWTH_FLOOR, g))
_fwd = lambda base, g: [b * (1 + g) for b in base]

def _growth(rates: list[float | None]) -> tuple[float | None, str | None]:
    if not (have := [r for r in rates if r is not None]): return None, "NO_ALIGNED_YOY"
    if abs(raw := rt._middle(have)) > rt.YOY_FAULT: return None, "YOY_OUT_OF_RANGE"
    g = _clamp(raw)
    return g, "CAPPED" if g != raw else None

def _run(quarters: Any) -> list[dict[str, Any]]:
    rows = sorted({(d, v) for q in (quarters if isinstance(quarters, list) else []) if isinstance(q, Mapping) and (d := _day(q.get("end"))) and (v := _pos(q.get("revenue")))})
    out = rows[-1:]
    for prev in reversed(rows[:-1]):
        if not rt.QUARTER_GAP_DAYS[0] <= (out[0][0] - prev[0]).days <= rt.QUARTER_GAP_DAYS[1]: break
        out.insert(0, prev)
    return [{"end": d.isoformat(), "revenue": v} for d, v in out]

def _base(inp: Mapping[str, Any], as_of: date) -> tuple[list[float] | None, date | None, str | None, str | None]:
    run = _run(inp.get("quarters"))
    if len(run) >= 4:
        l4 = run[-4:]; anchor, kind, vals = _day(l4[-1]["end"]), ("FILING" if inp.get("quarters_kind") == "FILING" else "MARKET"), [q["revenue"] for q in l4]
    else:
        ann = inp.get("annual")
        rev, end = (_pos(ann.get("revenue")), _day(ann.get("end"))) if isinstance(ann, Mapping) else (None, None)
        if rev is None or end is None: return None, None, None, "NO_REVENUE_BASE"
        anchor, kind, vals = end, "ANNUAL", [rev / 4] * 4
    return (None, None, None, "ANCHOR_STALE") if not 0 <= (as_of - anchor).days <= ANCHOR_MAX_DAYS else (vals, anchor, kind, None)

def _rates(inp: Mapping[str, Any]) -> list[float | None]:
    y, yp, r = _num(inp.get("yoy")), _num(inp.get("yoy_prev")), [q["revenue"] for q in _run(inp.get("quarters"))]
    return [y if y is not None else (r[-1] / r[-5] - 1 if len(r) >= 5 else None), yp if yp is not None else (r[-2] / r[-6] - 1 if len(r) >= 6 else None)]

def _annual_rate(inp: Mapping[str, Any]) -> float | None:
    ann = inp.get("annual"); rev, prior = (_pos(ann.get("revenue")), _pos(ann.get("prior"))) if isinstance(ann, Mapping) else (None, None)
    if rev and prior: return rev / prior - 1
    r = [q["revenue"] for q in _run(inp.get("quarters"))]
    return sum(r[-4:]) / sum(r[-8:-4]) - 1 if len(r) >= 8 else None

def fact_yoy(inp: Mapping[str, Any]) -> tuple[float, str] | None:
    if (a := _annual_rate(inp)) is not None: return round(a * 100, 1), "Y" if isinstance(inp.get("annual"), Mapping) else "T"
    if (q := _rates(inp)[0]) is not None: return round(q * 100, 1), "Q"
    alt = inp.get("yoy_alt")
    if isinstance(alt, list) and len(alt) == 3 and _num(alt[0]) is not None and abs(alt[0]) < 100_000 and alt[1] in ("Q", "A", "T", "M", "C"):
        return round(float(alt[0]), 1), {"Q": "Q", "M": "M", "C": "C", "A": "Y", "T": "X"}[alt[1]]
    return None

def own_growth(inp: Mapping[str, Any]) -> float | None:
    g, _ = _growth(_rates(inp))
    return _clamp(a) if g is None and (a := _annual_rate(inp)) is not None and abs(a) <= rt.YOY_FAULT else g

def _own_errors(r: list[float]) -> dict[str, list[float]]:
    out: dict[str, list[float]] = {"L3": [], "L4": []}
    for t in range(3, len(r) - 1):
        y0, act = r[t - 3], r[t + 1]
        if t >= 5 and (g := _growth([r[t] / r[t - 4] - 1, r[t - 1] / r[t - 5] - 1])[0]) is not None: out["L3"].append(abs(y0 * (1 + g) - act) / act)
        if t >= 7 and abs(g4 := sum(r[t - 3:t + 1]) / sum(r[t - 7:t - 3]) - 1) <= rt.YOY_FAULT: out["L4"].append(abs(y0 * (1 + _clamp(g4)) - act) / act)
    return out

def _l5_errors(name: str, series: Mapping[str, list[float]], layers: Mapping[str, str]) -> list[float]:
    r, errs = series[name], []
    peers = [k for k in series if k != name and layers.get(k) == layers.get(name)]
    if len(peers) < LAYER_MIN: peers = [k for k in series if k != name]
    for off in range(1, len(r) - 4):
        t, yo = len(r) - 1 - off, [series[p][len(series[p]) - 1 - off] / series[p][len(series[p]) - 5 - off] - 1 for p in peers if len(series[p]) >= 5 + off]
        if t >= 3 and yo: errs.append(abs(r[t - 3] * (1 + _clamp(statistics.median(yo))) - r[t + 1]) / r[t + 1])
    return errs

def backtests(inputs: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    series = {k: r for k, v in inputs.items() if len(r := [q["revenue"] for q in _run(v.get("quarters"))]) >= 6}
    layers = {k: str(inputs[k].get("layer")) for k in series}
    own = {k: {**_own_errors(r), "L5": _l5_errors(k, series, layers)} for k, r in series.items()}
    return {"own": own, "pool": {m: [e for o in own.values() for e in o[m]] for m in ("L3", "L4", "L5")}}

def band(bt: Mapping[str, Any], name: str, method: str, proxy: bool = False) -> dict[str, Any]:
    own, pool = bt["own"].get(name, {}).get(method, []), bt["pool"][method]
    errs, scope = (own, "own") if len(own) >= 3 else (pool, "pool") if len(pool) >= 3 else ([], None)
    return {"pct": sig(statistics.median(errs) * 100) if errs else None, "n": len(errs), "scope": ("proxy_" + method if proxy and scope else scope), "h": "1Q"}

def _l1(inp, base, anchor, ccy, as_of):
    if not isinstance(g := inp.get("guidance"), Mapping): return "NO_GUIDANCE"
    amt, st, en = _pos(g.get("amount")), _day(g.get("start")), _day(g.get("end"))
    if amt is None or st is None or en is None or g.get("period") not in ("Q", "FY"): return "NO_GUIDANCE"
    if g.get("gaap") is not True: return "GUIDE_NON_GAAP"
    if g.get("currency") != ccy: return "GUIDE_CCY_MISMATCH"
    ttm, q = sum(base), g["period"] == "Q"
    if not (0 <= (st - anchor).days <= 110 and (60 <= (en - st).days <= 106 if q else 350 <= (en - st).days <= 380)): return "GUIDE_MISALIGNED"
    if not SANITY[0] <= amt / (ttm / 4 if q else ttm) <= SANITY[1]: return "GUIDE_OUT_OF_RANGE"
    return {"f": ([amt] + _fwd(base[1:], _clamp(amt / base[0] - 1))) if q else _fwd(base, _clamp(amt / ttm - 1)), "as_of": g.get("published") or as_of.isoformat()}

def _l2(inp, base, anchor, ccy, as_of):
    if not isinstance(c := inp.get("consensus"), Mapping): return "NO_CONSENSUS"
    if not consensus.validate_consensus_entry(c): return "CONSENSUS_INVALID"
    if not 0 <= (as_of - date.fromisoformat(c["captured_at"][:10])).days <= 2: return "CONSENSUS_STALE"
    if c["currency"] != ccy: return "CONSENSUS_CCY_MISMATCH"
    qs = c["quarters"]
    if not rt.QUARTER_GAP_DAYS[0] <= ((_day(qs[0]["end"]) or anchor) - anchor).days <= rt.QUARTER_GAP_DAYS[1]: return "CONSENSUS_MISALIGNED"
    if not SANITY[0] <= qs[0]["revenue"] / (sum(base) / 4) <= SANITY[1]: return "CONSENSUS_OUT_OF_RANGE"
    f = [qs[0]["revenue"]] + ([qs[1]["revenue"]] + _fwd(base[2:], _clamp(qs[1]["revenue"] / base[1] - 1)) if len(qs) > 1 else _fwd(base[1:], _clamp(qs[0]["revenue"] / base[0] - 1)))
    return {"f": f, "as_of": c["captured_at"][:10]}

def _pick_peers(pairs: list[tuple[str, float]], layer_val: Any, layers: Mapping[str, Any], min_layer: int) -> tuple[list[float], bool]:
    lay = [v for k, v in pairs if layers.get(k) == layer_val]
    return (lay, True) if len(lay) >= min_layer else ([v for _, v in pairs], False)

def revenue_ladder(name: str, inp: Mapping[str, Any], as_of: date, cohorts: Mapping[str, Any], bt: Mapping[str, Any]) -> dict[str, Any]:
    base, anchor, kind, why = _base(inp, as_of)
    if base is None:
        stale = fact_yoy(inp)
        return {"lv": None, "reason": str(inp.get("why_no_data") or why), "tried": [f"L{i}:{why}" for i in range(1, 6)], **({"fy": [stale[0], stale[1], "STALE"]} if stale else {})}
    ccy, tried, out, capped, label5 = str(inp.get("rev_ccy") or ""), [], None, False, REV_LABELS[5]
    for lv, fn in ((1, _l1), (2, _l2)):
        if isinstance(res := fn(inp, base, anchor, ccy, as_of), dict): out = (lv, res); break
        tried.append(f"L{lv}:{res}")
    if out is None:
        g3, w3 = _growth(_rates(inp)) if kind == "FILING" else (None, "NO_FILING_QUARTERS")
        if g3 is not None: out, capped = (3, {"f": _fwd(base, g3), "as_of": anchor.isoformat()}), w3 == "CAPPED"
        else:
            tried.append(f"L3:{w3}")
            g4, w4 = _growth(_rates(inp)) if kind == "MARKET" else (None, "NO_HISTORY_BASIS")
            capped = g4 is not None and w4 == "CAPPED"
            if g4 is None and (a := _annual_rate(inp)) is not None and abs(a) <= rt.YOY_FAULT: g4, capped = _clamp(a), _clamp(a) != a
            if g4 is not None: out = (4, {"f": _fwd(base, g4), "as_of": anchor.isoformat()})
            else: tried.append(f"L4:{w4}")
    if out is None:
        if (own := fact_yoy(inp)) is not None:
            raw = own[0] / 100; g5 = max(-OWN_CLAMP, min(OWN_CLAMP, raw)); out, capped, label5 = (5, {"f": _fwd(base, g5), "as_of": anchor.isoformat()}), g5 != raw, OWN_LABEL
        else:
            pick, _ = _pick_peers([(k, g) for k, g in cohorts["growth"].items() if k != name and rt.GROWTH_FLOOR < g < rt.GROWTH_CAP], inp.get("layer"), cohorts["layer"], LAYER_MIN)
            if not pick: return {"lv": None, "reason": str(inp.get("why_no_data") or "NO_COHORT"), "tried": tried + ["L5:NO_COHORT"]}
            out = (5, {"f": _fwd(base, min(PEER_CAP, statistics.median(pick))), "as_of": anchor.isoformat()})
    lv, res = out; fact, inv = fact_yoy(inp), _num(inp.get("inv_yoy"))
    hold = "CAP" if capped else "INV" if inv is not None and fact is not None and inv > fact[0] / 100 else "MEM" if inp.get("layer") == "memory" else None
    b = band(bt, name, "L5" if lv == 5 else "L4" if lv == 4 else "L3", proxy=lv <= 2)
    if hold: return {"lv": None, "reason": REV_HOLD, "tried": tried, "_base": base, "_f": res["f"], "_hold": hold, "_asof": res["as_of"], "_band": b, **({"fy": [fact[0], fact[1], hold]} if fact else {})}
    f, ttm = res["f"], sum(base)
    return {"lv": lv, "label": label5 if lv == 5 else REV_LABELS[lv], "ccy": ccy, "m12": sig(sum(f)), "m6": sig(f[0] + f[1]), "g12": sig((sum(f) / ttm - 1) * 100), "as_of": res["as_of"], "an": anchor.isoformat(), "band": b, "_f": f, "_base": base}

_stock = lambda inp, as_of: o if isinstance(o := inp.get("orders"), Mapping) and _pos(o.get("amount")) and (d := _day(o.get("as_of"))) and 0 <= (as_of - d).days <= ANCHOR_MAX_DAYS else None
_jump = lambda o: (p := _pos(o.get("prior"))) is not None and not 1 / RPO_JUMP <= o["amount"] / p <= RPO_JUMP
_share = lambda o, key: s if (s := _num(o.get(key))) is not None and 0 < s <= 1 else None

def order_ladder(name: str, inp: Mapping[str, Any], rev: Mapping[str, Any], as_of: date, cohorts: Mapping[str, Any]) -> dict[str, Any]:
    tried, ccy, o, res = [], str(inp.get("rev_ccy") or ""), _stock(inp, as_of), None
    if o is None: tried += ["L1:NO_STOCK", "L3:NO_STOCK"]
    elif _jump(o): tried += ["L1:RPO_JUMP", "L3:RPO_JUMP"]
    elif o.get("kind") == "RPO" and (s12 := _share(o, "share12")) is not None:
        s6 = _share(o, "share6")
        res = (1, o["amount"] * s12, o["amount"] * s6 if s6 else o["amount"] * s12 / 2, "" if s6 else HALVED, o["as_of"], " (部門)" if o.get("scope_kind") == "SEGMENT" else "")
    else: tried.append("L1:NO_TIMING")
    c = inp.get("claim")
    if res is None and isinstance(c, Mapping) and _pos(c.get("amount12")) and c.get("currency") == ccy and _day(c.get("as_of")):
        res = (2, c["amount12"], c["amount12"] / 2, HALVED, c["as_of"], "")
    elif res is None: tried.append("L2:NO_CLAIM")
    if res is None and o is not None and not _jump(o):
        pick, _ = _pick_peers([(k, v) for k, v in cohorts["share12"].items() if k != name], inp.get("layer"), cohorts["layer"], LAYER_MIN)
        if pick: s = statistics.median(pick); res = (3, o["amount"] * s, o["amount"] * s / 2, HALVED, o["as_of"], " (部門)" if o.get("scope_kind") == "SEGMENT" else "")
        else: tried.append("L3:NO_COHORT")
    if res is None:
        cl, ttm = inp.get("contract_liability"), sum(rev["_base"]) if rev.get("_base") else None
        amt, cld = (_pos(cl.get("amount")), _day(cl.get("as_of"))) if isinstance(cl, Mapping) else (None, None)
        if amt and ttm and amt / ttm >= LIABILITY_MIN and cld and 0 <= (as_of - cld).days <= ANCHOR_MAX_DAYS: res = (4, amt, amt / 2, HALVED, cl["as_of"], "")
        else: tried.append("L4:NO_LIABILITY_FLOOR")
    cap = False
    if res is None:
        if rev.get("lv"): res = (5, rev["m12"], rev["m6"], "", rev["as_of"], "")
        elif rev.get("_hold") and rev.get("_f"): res, cap = (5, sig(sum(rev["_f"])), sig(rev["_f"][0] + rev["_f"][1]), "", rev["_asof"], ""), True
        else: return {"lv": None, "reason": str(rev.get("reason") or "NO_REVENUE_BASE"), "tried": tried + ["L5:NO_REVENUE_BASE"]}
    lv, v12, v6, note, day, scope = res
    b = {"pct": None, "n": 0, "scope": None, "h": "1Q", "why": "NO_ORDER_BACKTEST_HISTORY" if lv < 4 else "FLOOR_NOT_A_FORECAST"} if lv <= 4 else (rev["_band"] if cap else rev["band"])
    return {"lv": lv, "label": ORD_LABELS[lv] + scope, "ccy": ccy, "m12": sig(v12), "m6": sig(v6), "m6_note": note or None, "as_of": day, "band": b, **({"cap": True, "hd": rev["_hold"]} if cap else {})}

adr_ratio = lambda symbol: int(row["ratio"]) if (row := t05.load_adr_map().get(symbol.upper())) else None

def market_cap_usd(inp: Mapping[str, Any]) -> float | None:
    if not isinstance(p := inp.get("price"), Mapping): return None
    fx = 1.0 if p.get("ccy") == "USD" else _pos((p.get("fx") or {}).get(p.get("ccy")))
    return t05.compute_market_cap(_pos(p.get("last")), fx, {"shares": p.get("shares_common"), "basis": "common_shares"}, adr_ratio=adr_ratio(str(inp.get("symbol", ""))) if p.get("is_ads") else None)["market_cap_usd"]

def ps_now_usd(inp: Mapping[str, Any], ttm_local: float) -> float | None:
    cap, fx = market_cap_usd(inp), 1.0 if inp.get("rev_ccy") == "USD" else _pos(((inp.get("price") or {}).get("fx") or {}).get(inp.get("rev_ccy")))
    return None if cap is None or fx is None else cap / (ttm_local * fx)

def _closes(inp: Mapping[str, Any]) -> list[tuple[date, float]]:
    p = inp.get("price")
    return sorted((d, c) for d_s, c_v in ((p.get("closes") or []) if isinstance(p, Mapping) else []) if (d := _day(d_s)) and (c := _pos(c_v)))

def ps_relative(inp: Mapping[str, Any], ttm_now: float, min_samples: int = PS_MIN_SAMPLES) -> list[float] | None:
    closes, run = _closes(inp)[-PS_WEEKS:], [(_day(q["end"]), q["revenue"]) for q in _run(inp.get("quarters"))]
    if not closes or len(run) < 4: return None
    last = closes[-1][1]
    out = [(c / sum(kn[-4:])) / (last / ttm_now) for d, c in closes if len(kn := [v for e, v in run if (d - e).days >= FILING_LAG_DAYS]) >= 4]
    return out if len(out) >= min_samples else None

def _pct(xs: list[float], q: float) -> float:
    s, k = sorted(xs), (len(xs) - 1) * q / 100; lo, hi = math.floor(k), math.ceil(k)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)

def ps_percentile(inp: Mapping[str, Any], ttm_now: float) -> list[int] | None:
    return [round(100 * sum(r <= 1 for r in rel) / len(rel)), len(rel)] if (rel := ps_relative(inp, ttm_now, PS_FACT_MIN)) else None

def price_percentile(inp: Mapping[str, Any]) -> list[int] | None:
    closes = [c for _, c in _closes(inp)][-PS_WEEKS:]
    return [round(100 * sum(c <= closes[-1] for c in closes) / len(closes)), len(closes)] if len(closes) >= PS_FACT_MIN else None

def _ttm_any(inp: Mapping[str, Any]) -> tuple[float, str] | None:
    if len(run := _run(inp.get("quarters"))) >= 4: return sum(q["revenue"] for q in run[-4:]), run[-1]["end"]
    ann = inp.get("annual"); rev, end = (_pos(ann.get("revenue")), _day(ann.get("end"))) if isinstance(ann, Mapping) else (None, None)
    return (rev, end.isoformat()) if rev is not None and end is not None else None

def peer_estimate(name: str, inp: Mapping[str, Any], cohorts: Mapping[str, Any]) -> dict[str, Any] | None:
    if (own := fact_yoy(inp)) is not None: g, pick, scope = max(-OWN_CLAMP, min(OWN_CLAMP, own[0] / 100)), [], "S"
    else:
        pick, in_lay = _pick_peers([(k, g) for k, g in cohorts["growth"].items() if k != name and rt.GROWTH_FLOOR < g < rt.GROWTH_CAP], inp.get("layer"), cohorts["layer"], PEER_LAYER_MIN)
        if not pick: return None
        g, scope = min(PEER_CAP, statistics.median(pick)), ("L" if in_lay else "P")
    base, ccy = _ttm_any(inp), str(inp.get("rev_ccy") or "")
    return {"g": sig(g * 100), "n": len(pick), "sc": scope, **({"o": sig(own[0])} if own is not None and sig(g * 100) != sig(own[0]) else {}), **({"m12": sig(base[0] * (1 + g)), "ccy": ccy, "an": base[1]} if base and re.fullmatch(r"[A-Z]{3}", ccy) else {})}

def px_backtest(inp: Mapping[str, Any]) -> dict[str, Any] | None:
    closes, run = _closes(inp), [(_day(q["end"]), q["revenue"]) for q in _run(inp.get("quarters"))]
    if len(closes) < PX_MIN_HISTORY + PX_HORIZON_WEEKS + 1 or len(run) < 8: return None
    ttm = [(sum(kn[-4:]) if len(kn := [v for e, v in run if (d - e).days >= FILING_LAG_DAYS]) >= 4 else None, sum(kn[-8:-4]) if len(kn) >= 8 else None) for d, _ in closes]
    errs = []
    for i in range(PX_MIN_HISTORY, len(closes) - PX_HORIZON_WEEKS, PX_ORIGIN_STEP):
        c, (t4, t8) = closes[i][1], ttm[i]
        rel = [(closes[k][1] / ttm[k][0]) / (c / t4) for k in range(i) if ttm[k][0]] if t4 and t8 else []
        if len(rel) >= PX_MIN_HISTORY: errs.append(abs(closes[i + PX_HORIZON_WEEKS][1] / c - 1 - ((1 + _clamp(t4 / t8 - 1)) * _pct(rel, 50) - 1)) * 100)
    return {"pct": sig(_pct(errs, 50)), "n": len(errs)} if len(errs) >= PX_BACKTEST_MIN else None

def _shares(inp: Mapping[str, Any]) -> tuple[float | None, float | None, float]:
    sh = inp.get("shares"); b, d = (_pos(sh.get("basic_now")), _pos(sh.get("diluted_latest"))) if isinstance(sh, Mapping) else (None, None)
    return b, d, b / d if b and d else 1.0

def price_growth(inp: Mapping[str, Any], rev: Mapping[str, Any]) -> dict[str, Any]:
    if not rev.get("lv"): return {"v": None, "reason": str(rev.get("reason") or "NO_REVENUE_BASE")}
    base, f = rev["_base"], rev["_f"]; ttm = sum(base); r6, r12 = (base[2] + base[3] + f[0] + f[1]) / ttm, sum(f) / ttm
    b, d, sr = _shares(inp); rel = ps_relative(inp, ttm); why = None if rel else ("NO_QUOTE" if not isinstance(inp.get("price"), Mapping) else "PS_HISTORY_SHORT")
    e = (rev["band"]["pct"] or 0) / 100; mult, variant = ([_pct(rel, q) for q in (25, 50, 75)], "QUOTED") if rel else ([1 - e, 1.0, 1 + e], "無報價情境")
    ps, h6, h12 = (ps_now_usd(inp, ttm) if rel else None), [sig((r6 * m * sr - 1) * 100) for m in mult], [sig((r12 * m * sr - 1) * 100) for m in mult]
    if not PX_BASE_RANGE[0] <= h12[1] <= PX_BASE_RANGE[1]: return {"v": None, "reason": PX_RANGE_REASON}
    if h12[2] - h12[0] > PX_SPREAD_MAX: return {"v": None, "reason": PX_SPREAD_REASON}
    bt = px_backtest(inp) if rel else None
    bnd = {"pct": bt["pct"], "n": bt["n"], "scope": "股價自身3年回測", "h": "12M"} if bt else {"pct": None, "n": 0, "scope": None, "h": "12M", "why": "股價回測樣本不足" if rel else "無報價，無股價回測" if why == "NO_QUOTE" else "P/S歷史不足，無股價回測"}
    return {"v": variant, "why": why, "sr": sig(sr, 4), "sr_ok": bool(b and d), "ps": None if ps is None else sig(ps), "adr": adr_ratio(str(inp.get("symbol", ""))) if (inp.get("price") or {}).get("is_ads") else None, "h6": h6, "h12": h12, "label": "P/S 25/50/75百分位" if rel else "固定倍數", "as_of": inp["price"]["closes"][-1][0] if rel else rev["as_of"], "band": bnd}

def price_estimate(inp: Mapping[str, Any], rev: Mapping[str, Any], px: Mapping[str, Any]) -> list[Any] | None:
    if px.get("v") == "QUOTED" and px["h12"][2] - px["h12"][0] < abs(px["h12"][1]): return ["A", px["h12"][1], px["h12"][0], px["h12"][2]]
    if not (f := rev.get("_f")) or not (base := rev.get("_base")): return None
    ratio, sr, pct = sum(f) / sum(base), _shares(inp)[2], (rev.get("band") or rev.get("_band") or {}).get("pct")
    at = lambda m: sig((ratio * m * sr - 1) * 100); bp = at(1.0)
    if pct is not None: e = pct / 100; return ["B", bp, at(1 - e), at(1 + e)]
    vol = _vol_1y(inp)
    return ["B", bp, None if vol is None else sig(max(-99.9, bp - vol)), None if vol is None else sig(bp + vol)] + (["V"] if vol is not None else [])

def _vol_1y(inp: Mapping[str, Any]) -> float | None:
    closes = [c for _, c in _closes(inp)][-53:]; r = [math.log(b / a) for a, b in zip(closes, closes[1:])]
    return None if len(r) < 26 else float(f"{statistics.stdev(r) * math.sqrt(52) * 100:.3g}")

def potentials(inputs: Mapping[str, Mapping[str, Any]]) -> dict[str, list[str]]:
    yoy = {k: f[0] for k, v in inputs.items() if (f := fact_yoy(v)) is not None}
    if len(yoy) < 5: return {}
    out = {}
    for k, y in yoy.items():
        p, (now, prev) = 100 * sum(x <= y for x in yoy.values()) / len(yoy), _rates(inputs[k])
        d = None if now is None or prev is None else (now - prev) * 100
        out[k] = ["高" if p >= 67 else "低" if p < 33 else "中", "單期" if d is None else "加速" if d >= 5 else "減速" if d <= -5 else "持平"]
    return out

def build_all(inputs: Mapping[str, Mapping[str, Any]], as_of: date) -> dict[str, Any]:
    bt, pot, cov, blocks = backtests(inputs), potentials(inputs), {"rev": {}, "ord": {}, "px": {}}, {}
    cohorts = {"growth": {k: g for k, v in inputs.items() if (g := own_growth(v)) is not None and _base(v, as_of)[0] is not None}, "share12": {k: s for k, v in inputs.items() if (o := _stock(v, as_of)) and o.get("kind") == "RPO" and (s := _share(o, "share12")) is not None and not _jump(o)}, "layer": {k: v.get("layer") for k, v in inputs.items()}}
    for name, inp in inputs.items():
        rev = revenue_ladder(name, inp, as_of, cohorts, bt); orders, px, base = order_ladder(name, inp, rev, as_of, cohorts), price_growth(inp, rev), _base(inp, as_of)[0]
        pp, pk = ps_percentile(inp, sum(base)) if base else None, False
        if not pp and (pp := price_percentile(inp)): pk = True
        pg, pe = price_estimate(inp, rev, px), (peer_estimate(name, inp, cohorts) if not rev.get("lv") and not rev.get("_hold") else None)
        if pe and not pg:
            vol = _vol_1y(inp); pg = ["B", pe["g"]] + ([sig(max(-99.9, pe["g"] - vol)), sig(pe["g"] + vol), "V"] if vol is not None else [None, None])
        ph = [rev["_hold"], pg[1]] if pg and pg[0] == "B" and rev.get("_hold") and rev.get("_f") and rev.get("_base") else None
        blocks[name] = {"schema": SCHEMA, "as_of": as_of.isoformat(), "rev": rev, "ord": orders, "px": px, **({"pp": pp} if pp else {}), **({"pk": 1} if pk else {}), **({"pe": pe} if pe else {}), **({"pg": pg} if pg else {}), **({"ph": ph} if ph else {}), **({"pot": pot[name]} if name in pot else {})}
        for key, part, lvl in (("rev", rev, rev.get("lv")), ("ord", orders, orders.get("lv")), ("px", px, px.get("v"))):
            b = cov[key].setdefault("by_level" if lvl else "reasons", {}); tag = str(lvl) if lvl else str(part.get("reason")); b[tag] = b.get(tag, 0) + 1
    n_all = len(inputs); coverage = {k: {"N": n_all, "n": sum(v.get("by_level", {}).values()), **v} for k, v in cov.items()}
    for block in blocks.values():
        block["cov"] = {k: [coverage[k]["n"], n_all] for k in coverage}
        for part in (block["rev"], block["ord"], block["px"]):
            for k in [k for k in part if k.startswith("_")]: del part[k]
    return {"blocks": blocks, "coverage": coverage}
