"""v3.4.6 (2b) estimate ladders: 營收預估 L1-L5, 訂單預估 L1-L5 and 股價成長預估 (T06, T07a/b, T08).

One pure module over already-collected per-ticker inputs (no network). Every estimate is labelled as an estimate (never observed),
carries a method label, as_of, a +/- band that is the BACKTESTED error of that method (n stated) and n/N coverage; a name with no
input at any level carries a named reason that is counted in n/N. Reuses revenue_trend (growth arithmetic, quarter windows),
revenue_consensus_quarterly (entry validation), order_forecast.add_months, build_t05_prices_fx (ADR map, market cap) and
config/option-adr-map-v1.json. Output is the separate `estimate_ladders` card block; order-forecast.ts's observed-only basis union is
untouched. Percent only for price growth, never a target price.

Input per ticker (all optional but `symbol`): see tests/fixtures/make_v346_ladders.py for a full example.
shortcut: backtest horizon is one quarter ahead (n is small); upgrade when >= 16 quarters per name are collected.
shortcut: P/S history uses today's FX and share count (ratio of multiples cancels both); upgrade with an FX history.
shortcut: the price-growth backtest drives the revenue term with the trailing YoY (the L4 method) because past ladder levels are not stored; upgrade when they are.
"""
from __future__ import annotations

import math
import re
import statistics
import sys
from datetime import date
from pathlib import Path
from typing import Any, Mapping

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_t05_prices_fx as t05  # noqa: E402
import revenue_consensus_quarterly as consensus  # noqa: E402
import revenue_trend as rt  # noqa: E402

SCHEMA = "estimate-ladders-v1"
ANCHOR_MAX_DAYS = rt.MAX_ANCHOR_DAYS
LAYER_MIN = 3                      # layer median needs >= 3 names, else the cohort median
PEER_CAP = 0.30                    # Neon R1 F3: a peer median never exceeds +30 %, and peers that hit the growth cap are left out of it
OWN_LABEL = "自身年增延續（±50%）"          # label of an L5 figure that rests on the name's own realised YoY
OWN_CLAMP = 0.50                   # a name with its own realised YoY extends it within [-50 %, +50 %]
PEER_LAYER_MIN = 5                 # v3.5.8 U9: the peer-growth estimate of a name with no own forecast uses the layer median from 5 names, else the pool median
SANITY = (0.3, 2.5)                # guidance vs TTM (a quarter guide vs TTM/4)
LIABILITY_MIN = 0.05               # contract liability / TTM
RPO_JUMP = 3.0
PS_MIN_SAMPLES = 60
PS_FACT_MIN = 26                   # v3.5.7 N6: the P/S percentile FACT needs this many weeks; the price band keeps PS_MIN_SAMPLES
FILING_LAG_DAYS = 45
PS_WEEKS = 104                     # the P/S band keeps the last 2y of weekly closes; the price backtest uses the whole 3y
# shortcut: overlapping 52-week windows inflate n, use non-overlapping windows when history grows
PX_HORIZON_WEEKS, PX_ORIGIN_STEP, PX_MIN_HISTORY, PX_BACKTEST_MIN = 52, 4, 40, 6
PX_BASE_RANGE = (-80.0, 300.0)     # base 12M implied change (percent) outside this is outside the model
PX_SPREAD_MAX = 300.0              # bull minus bear 12M (percentage points) above this is outside the model
PX_RANGE_REASON, PX_SPREAD_REASON = "超出模型可信範圍:基準12M超出-80%至+300%", "超出模型可信範圍:熊牛價差過大"
REV_LABELS = {
    1: "公司財測", 2: "分析師共識(>=3家)", 3: "趨勢法", 4: "歷史年增", 5: "同層成長中位數",
}
ORD_LABELS = {
    1: "RPO乘公司揭露認列比例", 2: "公司揭露年度新增訂單指引", 3: "RPO乘同層12個月認列比例",
    4: "預收款/合約負債(不是訂單)", 5: "營收推估需求量(非已簽約訂單)",   # L4/L5 wording is mandated by the plan
}
HALVED = "線性折半推估"
REV_HOLD = "不外推：年增過高或屬週期性"   # the reason old Workers print for a withheld revenue estimate (<= 60 chars)


def sig(x: float, n: int = 3) -> float:
    return float(f"{x:.{n}g}")


def _num(v: Any) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def _pos(v: Any) -> float | None:
    n = _num(v)
    return n if n is not None and n > 0 else None


def _day(v: Any) -> date | None:
    return rt._day(v)


def _growth(rates: list[float | None]) -> tuple[float | None, str | None]:
    """The TREND_YOY_V1 growth rule (middle value, clamped; |g| > 300% is outside the model). With a growth the second element is "CAPPED" when the clamp changed it (v3.5.4), else None."""
    have = [r for r in rates if r is not None]
    if not have:
        return None, "NO_ALIGNED_YOY"
    raw = rt._middle(have)
    if abs(raw) > rt.YOY_FAULT:
        return None, "YOY_OUT_OF_RANGE"
    g = min(rt.GROWTH_CAP, max(rt.GROWTH_FLOOR, raw))
    return g, "CAPPED" if g != raw else None


def _clamp(g: float) -> float:
    return min(rt.GROWTH_CAP, max(rt.GROWTH_FLOOR, g))


def _run(quarters: Any) -> list[dict[str, Any]]:
    """The newest contiguous run of positive quarters (oldest first); a gap ends the run."""
    rows = []
    for q in quarters if isinstance(quarters, list) else []:
        d, v = _day(q.get("end")) if isinstance(q, Mapping) else None, _pos(q.get("revenue")) if isinstance(q, Mapping) else None
        if d is not None and v is not None:
            rows.append((d, v))
    rows = sorted(set(rows))
    out = rows[-1:]
    for prev in reversed(rows[:-1]):
        if not rt.QUARTER_GAP_DAYS[0] <= (out[0][0] - prev[0]).days <= rt.QUARTER_GAP_DAYS[1]:
            break
        out.insert(0, prev)
    return [{"end": d.isoformat(), "revenue": v} for d, v in out]


def _base(inp: Mapping[str, Any], as_of: date) -> tuple[list[float] | None, date | None, str | None, str | None]:
    """(four base quarters oldest first, anchor, kind, reason). Annual-only names use annual/4 per quarter."""
    run = _run(inp.get("quarters"))
    if len(run) >= 4:
        last4 = run[-4:]
        anchor = _day(last4[-1]["end"])
        kind = "FILING" if inp.get("quarters_kind") == "FILING" else "MARKET"
        vals = [q["revenue"] for q in last4]
    else:
        ann = inp.get("annual")
        rev, end = (_pos(ann.get("revenue")), _day(ann.get("end"))) if isinstance(ann, Mapping) else (None, None)
        if rev is None or end is None:
            return None, None, None, "NO_REVENUE_BASE"
        anchor, kind, vals = end, "ANNUAL", [rev / 4] * 4
    if not 0 <= (as_of - anchor).days <= ANCHOR_MAX_DAYS:
        return None, None, None, "ANCHOR_STALE"
    return vals, anchor, kind, None


def _rates(inp: Mapping[str, Any]) -> list[float | None]:
    """YoY of the latest and the previous quarter: given, else from the series itself."""
    y, yp = _num(inp.get("yoy")), _num(inp.get("yoy_prev"))
    r = [q["revenue"] for q in _run(inp.get("quarters"))]
    if y is None and len(r) >= 5:
        y = r[-1] / r[-5] - 1
    if yp is None and len(r) >= 6:
        yp = r[-2] / r[-6] - 1
    return [y, yp]


def _annual_rate(inp: Mapping[str, Any]) -> float | None:
    ann = inp.get("annual")
    rev, prior = (_pos(ann.get("revenue")), _pos(ann.get("prior"))) if isinstance(ann, Mapping) else (None, None)
    if rev is None or prior is None:
        r = [q["revenue"] for q in _run(inp.get("quarters"))]
        return sum(r[-4:]) / sum(r[-8:-4]) - 1 if len(r) >= 8 else None
    return rev / prior - 1


def fact_yoy(inp: Mapping[str, Any]) -> tuple[float, str] | None:
    """The reported year-over-year revenue growth in percent, never extrapolated: ("T", trailing twelve months against the twelve before) when the quarters give it, ("Y", the latest fiscal year, annual-only names), else ("Q", the latest quarter)."""
    a = _annual_rate(inp)
    if a is not None:
        return round(a * 100, 1), "Y" if isinstance(inp.get("annual"), Mapping) else "T"
    q = _rates(inp)[0]
    if q is not None:
        return round(q * 100, 1), "Q"
    alt = inp.get("yoy_alt")   # v3.5.8 U4: [percent, kind, period end] of v358_u4.yoy_alt (Q, M, C = a period-on-year-ago figure; A = fiscal year; T = four quarters against the last fiscal year)
    if isinstance(alt, list) and len(alt) == 3 and _num(alt[0]) is not None and abs(alt[0]) < 100_000 and alt[1] in ("Q", "A", "T", "M", "C"):
        return round(float(alt[0]), 1), {"Q": "Q", "M": "M", "C": "C", "A": "Y", "T": "X"}[alt[1]]
    return None


def own_growth(inp: Mapping[str, Any]) -> float | None:
    """The name's own best growth (quarter rates, else annual): what a peer contributes to a layer median."""
    g, _ = _growth(_rates(inp))
    if g is None:
        a = _annual_rate(inp)
        g = None if a is None or abs(a) > rt.YOY_FAULT else _clamp(a)
    return g


# ------------------------------------------------------------------------------------------------ backtest
def _own_errors(r: list[float]) -> dict[str, list[float]]:
    """One-quarter-ahead absolute % errors of L3 (quarter rates) and L4 (annual rate) over one contiguous series."""
    out: dict[str, list[float]] = {"L3": [], "L4": []}
    for t in range(3, len(r) - 1):
        year_ago, actual = r[t - 3], r[t + 1]
        if t >= 5:
            g, _ = _growth([r[t] / r[t - 4] - 1, r[t - 1] / r[t - 5] - 1])
            if g is not None:
                out["L3"].append(abs(year_ago * (1 + g) - actual) / actual)
        if t >= 7:
            g = sum(r[t - 3:t + 1]) / sum(r[t - 7:t - 3]) - 1
            if abs(g) <= rt.YOY_FAULT:
                out["L4"].append(abs(year_ago * (1 + _clamp(g)) - actual) / actual)
    return out


def _l5_errors(name: str, series: Mapping[str, list[float]], layers: Mapping[str, str]) -> list[float]:
    r, errs = series[name], []
    peers = [k for k in series if k != name and layers.get(k) == layers.get(name)]
    if len(peers) < LAYER_MIN:
        peers = [k for k in series if k != name]
    for off in range(1, len(r) - 4):
        t = len(r) - 1 - off
        yo = [series[p][len(series[p]) - 1 - off] / series[p][len(series[p]) - 5 - off] - 1 for p in peers if len(series[p]) >= 5 + off]
        if t >= 3 and yo:
            errs.append(abs(r[t - 3] * (1 + _clamp(statistics.median(yo))) - r[t + 1]) / r[t + 1])
    return errs


def backtests(inputs: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """{"own": {name: {L3,L4,L5: [errors]}}, "pool": {L3,L4,L5: [errors]}} from every name's own quarterly history."""
    series = {k: [q["revenue"] for q in _run(v.get("quarters"))] for k, v in inputs.items()}
    series = {k: r for k, r in series.items() if len(r) >= 6}
    layers = {k: str(inputs[k].get("layer")) for k in series}
    own = {k: {**_own_errors(r), "L5": _l5_errors(k, series, layers)} for k, r in series.items()}
    pool = {m: [e for o in own.values() for e in o[m]] for m in ("L3", "L4", "L5")}
    return {"own": own, "pool": pool}


def band(bt: Mapping[str, Any], name: str, method: str, proxy: bool = False) -> dict[str, Any]:
    """+/- = median absolute 1Q error of the method: own history when n >= 3, else the pooled history of all names."""
    own = bt["own"].get(name, {}).get(method, [])
    pool = bt["pool"][method]
    errs, scope = (own, "own") if len(own) >= 3 else (pool, "pool") if len(pool) >= 3 else ([], None)
    pct = sig(statistics.median(errs) * 100) if errs else None
    return {"pct": pct, "n": len(errs), "scope": ("proxy_" + method if proxy and scope else scope), "h": "1Q"}


# ------------------------------------------------------------------------------------------------ revenue ladder
def _fwd(base: list[float], g: float) -> list[float]:
    return [b * (1 + g) for b in base]


def _l1(inp, base, anchor, ccy, as_of):
    g = inp.get("guidance")
    if not isinstance(g, Mapping):
        return "NO_GUIDANCE"
    amt, start, end = _pos(g.get("amount")), _day(g.get("start")), _day(g.get("end"))
    if amt is None or start is None or end is None or g.get("period") not in ("Q", "FY"):
        return "NO_GUIDANCE"
    if g.get("gaap") is not True:
        return "GUIDE_NON_GAAP"
    if g.get("currency") != ccy:
        return "GUIDE_CCY_MISMATCH"
    ttm = sum(base)
    q = g["period"] == "Q"
    gap, span = (start - anchor).days, (end - start).days
    if not (0 <= gap <= 110 and (60 <= span <= 106 if q else 350 <= span <= 380)):
        return "GUIDE_MISALIGNED"
    if not SANITY[0] <= amt / (ttm / 4 if q else ttm) <= SANITY[1]:
        return "GUIDE_OUT_OF_RANGE"
    if q:  # a one-quarter guide is the first forward quarter only, never x4; the rest follow its own yoy
        return {"f": [amt] + _fwd(base[1:], _clamp(amt / base[0] - 1)), "as_of": g.get("published") or as_of.isoformat()}
    return {"f": _fwd(base, _clamp(amt / ttm - 1)), "as_of": g.get("published") or as_of.isoformat()}


def _l2(inp, base, anchor, ccy, as_of):
    c = inp.get("consensus")
    if not isinstance(c, Mapping):
        return "NO_CONSENSUS"
    if not consensus.validate_consensus_entry(c):
        return "CONSENSUS_INVALID"
    if not 0 <= (as_of - date.fromisoformat(c["captured_at"][:10])).days <= 2:
        return "CONSENSUS_STALE"
    if c["currency"] != ccy:
        return "CONSENSUS_CCY_MISMATCH"
    qs = c["quarters"]
    if not rt.QUARTER_GAP_DAYS[0] <= ((_day(qs[0]["end"]) or anchor) - anchor).days <= rt.QUARTER_GAP_DAYS[1]:
        return "CONSENSUS_MISALIGNED"
    if not SANITY[0] <= qs[0]["revenue"] / (sum(base) / 4) <= SANITY[1]:   # the same gate as the company guide (L1)
        return "CONSENSUS_OUT_OF_RANGE"
    g1 = _clamp(qs[0]["revenue"] / base[0] - 1)
    f = [qs[0]["revenue"]]
    if len(qs) > 1:
        f.append(qs[1]["revenue"])
        g_last = _clamp(qs[1]["revenue"] / base[1] - 1)
        f += _fwd(base[2:], g_last)
    else:
        f += _fwd(base[1:], g1)
    return {"f": f, "as_of": c["captured_at"][:10]}


def _trend(base, g, as_of_day):
    return {"f": _fwd(base, g), "as_of": as_of_day}


def revenue_ladder(name: str, inp: Mapping[str, Any], as_of: date, cohorts: Mapping[str, Any], bt: Mapping[str, Any]) -> dict[str, Any]:
    base, anchor, kind, why = _base(inp, as_of)
    tried: list[str] = []
    if base is None:
        tried = [f"L{i}:{why}" for i in range(1, 6)]
        stale = fact_yoy(inp)   # v3.5.7 N8: a name whose base is stale still shows its reported YoY as a fact
        return {"lv": None, "reason": str(inp.get("why_no_data") or why), "tried": tried, **({"fy": [stale[0], stale[1], "STALE"]} if stale else {})}
    ccy = str(inp.get("rev_ccy") or "")
    out = None
    for lv, fn in ((1, _l1), (2, _l2)):
        res = fn(inp, base, anchor, ccy, as_of)
        if isinstance(res, dict):
            out = (lv, res)
            break
        tried.append(f"L{lv}:{res}")
    capped = False   # v3.5.4: the trend growth was clamped, so the shown 12M figure would be the cap, not the company
    if out is None:
        g3, why3 = _growth(_rates(inp)) if kind == "FILING" else (None, "NO_FILING_QUARTERS")
        if g3 is not None:
            out, capped = (3, _trend(base, g3, anchor.isoformat())), why3 == "CAPPED"
        else:
            tried.append(f"L3:{why3}")
            g4, why4 = _growth(_rates(inp)) if kind == "MARKET" else (None, "NO_HISTORY_BASIS")
            capped = g4 is not None and why4 == "CAPPED"
            a = _annual_rate(inp) if g4 is None else None
            if a is not None and abs(a) <= rt.YOY_FAULT:
                g4, capped = _clamp(a), _clamp(a) != a
            if g4 is not None:
                out = (4, _trend(base, g4, anchor.isoformat()))
            else:
                tried.append(f"L4:{why4}")
    label5 = REV_LABELS[5]
    if out is None:
        own = fact_yoy(inp)   # Neon R2 F1: the same rule as peer_estimate. A name with a realised YoY of its own (any kind) continues it within [-50 %, +50 %]; a name that shrinks is never given a positive growth
        if own is not None:
            raw = own[0] / 100
            g5 = max(-OWN_CLAMP, min(OWN_CLAMP, raw))
            out, capped, label5 = (5, _trend(base, g5, anchor.isoformat())), g5 != raw, OWN_LABEL   # past the clamp the figure is held (the card shows the fact, 「已封頂」)
        else:
            peers = [(k, g) for k, g in cohorts["growth"].items() if k != name and rt.GROWTH_FLOOR < g < rt.GROWTH_CAP]   # a peer on the growth clamp says nothing about the middle
            layer = [g for k, g in peers if cohorts["layer"].get(k) == inp.get("layer")]
            pick = layer if len(layer) >= LAYER_MIN else [g for _, g in peers]
            if not pick:
                tried.append("L5:NO_COHORT")
                return {"lv": None, "reason": str(inp.get("why_no_data") or "NO_COHORT"), "tried": tried}
            out, capped = (5, _trend(base, min(PEER_CAP, statistics.median(pick)), anchor.isoformat())), False
    lv, res = out
    fact = fact_yoy(inp)
    inv = _num(inp.get("inv_yoy"))
    hold = "CAP" if capped else "INV" if inv is not None and fact is not None and inv > fact[0] / 100 else "MEM" if inp.get("layer") == "memory" else None
    if hold:   # v3.5.4: a capped or cyclical growth is not extrapolated; the card shows the reported fact instead (fy = [yoy %, "T" or "Q", why])
        # v3.5.7: the clamped figures stay private (leading underscore, dropped in build_all) so the order L5 (CAP) and the price growth (N3 method B) can use them; the card still shows only the fact
        return {"lv": None, "reason": REV_HOLD, "tried": tried, "_base": base, "_f": res["f"], "_hold": hold, "_asof": res["as_of"],
                "_band": band(bt, name, "L5" if lv == 5 else "L4" if lv == 4 else "L3", proxy=lv <= 2), **({"fy": [fact[0], fact[1], hold]} if fact else {})}
    f, ttm = res["f"], sum(base)
    m6 = f[0] + f[1]
    return {
        "lv": lv, "label": label5 if lv == 5 else REV_LABELS[lv], "ccy": ccy, "m12": sig(sum(f)), "m6": sig(m6),
        "g12": sig((sum(f) / ttm - 1) * 100), "as_of": res["as_of"],
        "an": anchor.isoformat(),   # last actual quarter end: the T16 scorecard scores the quarters after it
        "band": band(bt, name, "L5" if lv == 5 else "L4" if lv == 4 else "L3", proxy=lv <= 2),
        "_f": f, "_base": base,
    }


# ------------------------------------------------------------------------------------------------ order ladder
def _stock(inp, as_of):
    o = inp.get("orders")
    amt, day = (_pos(o.get("amount")), _day(o.get("as_of"))) if isinstance(o, Mapping) else (None, None)
    if amt is None or day is None or not 0 <= (as_of - day).days <= ANCHOR_MAX_DAYS:
        return None
    return o


def _jump(o) -> bool:
    prior = _pos(o.get("prior"))
    return prior is not None and not 1 / RPO_JUMP <= o["amount"] / prior <= RPO_JUMP


def _share(o, key) -> float | None:
    s = _num(o.get(key))
    return s if s is not None and 0 < s <= 1 else None


def order_ladder(name: str, inp: Mapping[str, Any], rev: Mapping[str, Any], as_of: date, cohorts: Mapping[str, Any]) -> dict[str, Any]:
    tried: list[str] = []
    ccy = str(inp.get("rev_ccy") or "")
    o = _stock(inp, as_of)
    res = None
    if o is None:
        tried += ["L1:NO_STOCK", "L3:NO_STOCK"]
    elif _jump(o):
        tried += ["L1:RPO_JUMP", "L3:RPO_JUMP"]
    else:
        scope = " (部門)" if o.get("scope_kind") == "SEGMENT" else ""
        s12 = _share(o, "share12")
        if o.get("kind") == "RPO" and s12 is not None:
            s6 = _share(o, "share6")
            res = (1, o["amount"] * s12, o["amount"] * s6 if s6 else o["amount"] * s12 / 2, "" if s6 else HALVED, o["as_of"], scope)
        else:
            tried.append("L1:NO_TIMING")
    c = inp.get("claim")
    if res is None and isinstance(c, Mapping) and _pos(c.get("amount12")) and c.get("currency") == ccy and _day(c.get("as_of")):
        res = (2, c["amount12"], c["amount12"] / 2, HALVED, c["as_of"], "")
    elif res is None:
        tried.append("L2:NO_CLAIM")
    if res is None and o is not None and not _jump(o):
        shares = cohorts["share12"]
        peers = [(k, v) for k, v in shares.items() if k != name]
        layer = [v for k, v in peers if cohorts["layer"].get(k) == inp.get("layer")]
        pick = layer if len(layer) >= LAYER_MIN else [v for _, v in peers]
        if pick:
            s = statistics.median(pick)
            scope = " (部門)" if o.get("scope_kind") == "SEGMENT" else ""
            res = (3, o["amount"] * s, o["amount"] * s / 2, HALVED, o["as_of"], scope)
        else:
            tried.append("L3:NO_COHORT")
    if res is None:
        cl, ttm = inp.get("contract_liability"), sum(rev["_base"]) if rev.get("_base") else None
        amt = _pos(cl.get("amount")) if isinstance(cl, Mapping) else None
        cl_day = _day(cl.get("as_of")) if isinstance(cl, Mapping) else None
        if amt and ttm and amt / ttm >= LIABILITY_MIN and cl_day and 0 <= (as_of - cl_day).days <= ANCHOR_MAX_DAYS:   # same age rule as the RPO
            res = (4, amt, amt / 2, HALVED, cl["as_of"], "")
        else:
            tried.append("L4:NO_LIABILITY_FLOOR")
    cap = False
    if res is None:
        if rev.get("lv"):
            res = (5, rev["m12"], rev["m6"], "", rev["as_of"], "")
        elif rev.get("_hold") and rev.get("_f"):   # v3.5.7 N4 + fix round 1: L5 runs on the clamped growth of any held name (CAP, INV, MEM); the part carries cap=True and hd=the hold
            res, cap = (5, sig(sum(rev["_f"])), sig(rev["_f"][0] + rev["_f"][1]), "", rev["_asof"], ""), True
        else:
            tried.append("L5:NO_REVENUE_BASE")
            return {"lv": None, "reason": str(rev.get("reason") or "NO_REVENUE_BASE"), "tried": tried}
    lv, v12, v6, note, day, scope = res
    b = ({"pct": None, "n": 0, "scope": None, "h": "1Q", "why": "NO_ORDER_BACKTEST_HISTORY"} if lv < 4
         else {"pct": None, "n": 0, "scope": None, "h": "1Q", "why": "FLOOR_NOT_A_FORECAST"} if lv == 4 else rev["_band"] if cap else rev["band"])
    return {"lv": lv, "label": ORD_LABELS[lv] + scope, "ccy": ccy, "m12": sig(v12), "m6": sig(v6), "m6_note": note or None, "as_of": day, "band": b, **({"cap": True, "hd": rev["_hold"]} if cap else {})}


# ------------------------------------------------------------------------------------------------ price growth
def adr_ratio(symbol: str) -> int | None:
    """Common shares per ADS from config/option-adr-map-v1.json (TSM 5)."""
    row = t05.load_adr_map().get(symbol.upper())
    return int(row["ratio"]) if row else None


def market_cap_usd(inp: Mapping[str, Any]) -> float | None:
    p = inp.get("price")
    if not isinstance(p, Mapping):
        return None
    fx = _pos((p.get("fx") or {}).get(p.get("ccy"))) if p.get("ccy") != "USD" else 1.0
    res = t05.compute_market_cap(_pos(p.get("last")), fx, {"shares": p.get("shares_common"), "basis": "common_shares"},
                                 adr_ratio=adr_ratio(str(inp.get("symbol", ""))) if p.get("is_ads") else None)
    return res["market_cap_usd"]


def ps_now_usd(inp: Mapping[str, Any], ttm_local: float) -> float | None:
    cap = market_cap_usd(inp)
    fx = 1.0 if inp.get("rev_ccy") == "USD" else _pos(((inp.get("price") or {}).get("fx") or {}).get(inp.get("rev_ccy")))
    return None if cap is None or fx is None else cap / (ttm_local * fx)


def _closes(inp: Mapping[str, Any]) -> list[tuple[date, float]]:
    p = inp.get("price")
    rows = sorted((_day(d), _pos(c)) for d, c in (p.get("closes") or [])) if isinstance(p, Mapping) else []
    return [(d, c) for d, c in rows if d and c]


def ps_relative(inp: Mapping[str, Any], ttm_now: float, min_samples: int = PS_MIN_SAMPLES) -> list[float] | None:
    """Own 2y P/S divided by today's P/S: price_t / TTM_t (revenue known 45 days after quarter end) over price_now / TTM_now."""
    closes = _closes(inp)[-PS_WEEKS:]
    run = [(_day(q["end"]), q["revenue"]) for q in _run(inp.get("quarters"))]
    if not closes or len(run) < 4:
        return None
    last = closes[-1][1]
    out = []
    for d, c in closes:
        known = [v for e, v in run if (d - e).days >= FILING_LAG_DAYS]
        if len(known) >= 4:
            out.append((c / sum(known[-4:])) / (last / ttm_now))
    return out if len(out) >= min_samples else None


def _pct(xs: list[float], q: float) -> float:
    s = sorted(xs)
    k = (len(s) - 1) * q / 100
    lo, hi = math.floor(k), math.ceil(k)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def ps_percentile(inp: Mapping[str, Any], ttm_now: float) -> list[int] | None:
    """v3.5.4 FACT: where today's P/S sits in the name's own last 2y of weekly P/S, as [share of those weeks at or below today (0-100), weeks]; None under PS_FACT_MIN weeks (v3.5.7 N6: 26, the Worker says 「近 N 週」 below two years). No forecast."""
    rel = ps_relative(inp, ttm_now, PS_FACT_MIN)   # = past P/S over today's P/S, so <= 1 means that week was not dearer than today
    return [round(100 * sum(1 for r in rel if r <= 1) / len(rel)), len(rel)] if rel else None


def price_percentile(inp: Mapping[str, Any]) -> list[int] | None:
    """v3.5.8 U2: [share of the last <= 104 weekly closes at or below the last close (0-100), weeks] with at least PS_FACT_MIN weeks, for a name whose P/S history cannot be rebuilt (fewer than four quarters of revenue):
    with the revenue held at its latest four quarters the P/S percentile IS the price percentile (the Worker says so)."""
    closes = [c for _, c in _closes(inp)][-PS_WEEKS:]
    return [round(100 * sum(1 for c in closes if c <= closes[-1]) / len(closes)), len(closes)] if len(closes) >= PS_FACT_MIN else None


def _ttm_any(inp: Mapping[str, Any]) -> tuple[float, str] | None:
    """(twelve-month revenue, anchor day) of the newest four contiguous quarters, else the latest fiscal year, whatever its age: the base of a peer-growth estimate."""
    run = _run(inp.get("quarters"))
    if len(run) >= 4:
        return sum(q["revenue"] for q in run[-4:]), run[-1]["end"]
    ann = inp.get("annual")
    rev, end = (_pos(ann.get("revenue")), _day(ann.get("end"))) if isinstance(ann, Mapping) else (None, None)
    return (rev, end.isoformat()) if rev is not None and end is not None else None


def peer_estimate(name: str, inp: Mapping[str, Any], cohorts: Mapping[str, Any]) -> dict[str, Any] | None:
    """v3.5.8 U9, for a name with no growth estimate of its own (no usable revenue base, a stale one, no source): its own realised YoY continued within +-50 % (scope "S") when it has one, else the median revenue growth of the peers that have one and are not on the growth clamp
    (the layer from PEER_LAYER_MIN names, else the whole pool), at most +30 %, and the 12M revenue it gives on the name's own latest revenue base (when it has one).
    {"g": percent, "n": peers, "sc": "L" layer | "P" pool, "m12": amount, "ccy": currency, "an": anchor day}; None without a single peer. Never a company statement."""
    own = fact_yoy(inp)   # includes a stale, a monthly and a four-quarters-against-year figure
    if own is not None:
        g, pick, scope = max(-OWN_CLAMP, min(OWN_CLAMP, own[0] / 100)), [], "S"   # its own realised growth continued; a peer figure never overrides it (a name that shrinks is never given a positive one)
    else:
        peers = [(k, g) for k, g in cohorts["growth"].items() if k != name and rt.GROWTH_FLOOR < g < rt.GROWTH_CAP]   # a peer that sits on the clamp says nothing about the middle
        layer = [g for k, g in peers if cohorts["layer"].get(k) == inp.get("layer")]
        pick, scope = (layer, "L") if len(layer) >= PEER_LAYER_MIN else ([g for _, g in peers], "P")
        if not pick:
            return None
        g = min(PEER_CAP, statistics.median(pick))
    base = _ttm_any(inp)
    ccy = str(inp.get("rev_ccy") or "")
    return {"g": sig(g * 100), "n": len(pick), "sc": scope, **({"o": sig(own[0])} if own is not None and sig(g * 100) != sig(own[0]) else {}),   # o = the own figure that was clamped (shown as 已封頂)
            **({"m12": sig(base[0] * (1 + g)), "ccy": ccy, "an": base[1]} if base and re.fullmatch(r"[A-Z]{3}", ccy) else {})}


def px_backtest(inp: Mapping[str, Any]) -> dict[str, Any] | None:
    """Walk-forward test of the base case on the own price history: at each origin only closes before it and quarters filed 45+ days
    before it are used; error = |realized 12M return - predicted|, in percentage points. {"pct": median error, "n"} or None."""
    closes = _closes(inp)
    run = [(_day(q["end"]), q["revenue"]) for q in _run(inp.get("quarters"))]
    if len(closes) < PX_MIN_HISTORY + PX_HORIZON_WEEKS + 1 or len(run) < 8:
        return None
    ttm = []
    for d, _ in closes:
        known = [v for e, v in run if (d - e).days >= FILING_LAG_DAYS]
        ttm.append((sum(known[-4:]) if len(known) >= 4 else None, sum(known[-8:-4]) if len(known) >= 8 else None))
    errs = []
    for i in range(PX_MIN_HISTORY, len(closes) - PX_HORIZON_WEEKS, PX_ORIGIN_STEP):
        c, (t4, t8) = closes[i][1], ttm[i]
        rel = [(closes[k][1] / ttm[k][0]) / (c / t4) for k in range(i) if ttm[k][0]] if t4 and t8 else []
        if len(rel) >= PX_MIN_HISTORY:
            pred = (1 + _clamp(t4 / t8 - 1)) * _pct(rel, 50) - 1
            errs.append(abs(closes[i + PX_HORIZON_WEEKS][1] / c - 1 - pred) * 100)
    return {"pct": sig(_pct(errs, 50)), "n": len(errs)} if len(errs) >= PX_BACKTEST_MIN else None


def _shares(inp: Mapping[str, Any]) -> tuple[float | None, float | None, float]:
    sh = inp.get("shares")
    b, d = (_pos(sh.get("basic_now")), _pos(sh.get("diluted_latest"))) if isinstance(sh, Mapping) else (None, None)
    return b, d, b / d if b and d else 1.0


def price_growth(inp: Mapping[str, Any], rev: Mapping[str, Any]) -> dict[str, Any]:
    """implied change % = (rev_est/TTM) x (PS_band/current_PS) x (S_basic_now/S_diluted_latest) - 1, bear/base/bull = P/S 25/50/75th pct."""
    if not rev.get("lv"):
        return {"v": None, "reason": str(rev.get("reason") or "NO_REVENUE_BASE")}  # the revenue reason (ANCHOR_STALE, ...) carries through
    base, f = rev["_base"], rev["_f"]
    ttm = sum(base)
    ratio = {6: (base[2] + base[3] + f[0] + f[1]) / ttm, 12: sum(f) / ttm}
    b, d, sr = _shares(inp)
    rel = ps_relative(inp, ttm)
    why = None if rel else ("NO_QUOTE" if not isinstance(inp.get("price"), Mapping) else "PS_HISTORY_SHORT")
    if rel:
        mult = [_pct(rel, 25), _pct(rel, 50), _pct(rel, 75)]
        variant = "QUOTED"
    else:  # constant multiple; the spread is the revenue method's own backtested error
        e = (rev["band"]["pct"] or 0) / 100
        mult = [1 - e, 1.0, 1 + e]
        variant = "無報價情境"
    ps = ps_now_usd(inp, ttm) if rel else None
    h6, h12 = [sig((ratio[6] * m * sr - 1) * 100) for m in mult], [sig((ratio[12] * m * sr - 1) * 100) for m in mult]
    if not PX_BASE_RANGE[0] <= h12[1] <= PX_BASE_RANGE[1]:   # a number outside the model is not shown at all
        return {"v": None, "reason": PX_RANGE_REASON}
    if h12[2] - h12[0] > PX_SPREAD_MAX:   # R1 F03: no narrower fallback; a rejected band stays rejected with its reason
        return {"v": None, "reason": PX_SPREAD_REASON}
    bt = px_backtest(inp) if rel else None   # the band is the price method's own backtest error, never the revenue band
    band = ({"pct": bt["pct"], "n": bt["n"], "scope": "股價自身3年回測", "h": "12M"} if bt
            else {"pct": None, "n": 0, "scope": None, "h": "12M", "why": "股價回測樣本不足" if rel else "無報價，無股價回測" if why == "NO_QUOTE" else "P/S歷史不足，無股價回測"})
    return {
        "v": variant, "why": why, "sr": sig(sr, 4), "sr_ok": bool(b and d), "ps": None if ps is None else sig(ps),
        "adr": adr_ratio(str(inp.get("symbol", ""))) if (inp.get("price") or {}).get("is_ads") else None,
        "h6": h6, "h12": h12,
        "label": "P/S 25/50/75百分位" if rel else "固定倍數",
        "as_of": inp["price"]["closes"][-1][0] if rel else rev["as_of"], "band": band,
    }


def price_estimate(inp: Mapping[str, Any], rev: Mapping[str, Any], px: Mapping[str, Any]) -> list[Any] | None:
    """v3.5.7 N3 (owner override of U2), the 股價成長預估 12M as [method, base %, low %, high %]. Method "A" = the valuation ladder (price_growth: P/S 25/50/75 percentile band)
    when it passed its own sanity gates and its band is narrower than |base|; else "B" = the revenue growth estimate at a constant P/S with the revenue method's backtested band
    (also for a capped or cyclical name: the clamped growth, never the withheld one). None without a revenue base. Percent only, never a target price; low/high None = band undefined."""
    f, base = rev.get("_f"), rev.get("_base")
    if px.get("v") == "QUOTED":
        lo, mid, hi = px["h12"]
        if hi - lo < abs(mid):
            return ["A", mid, lo, hi]
    if not f or not base:
        return None
    ratio, sr = sum(f) / sum(base), _shares(inp)[2]
    pct = (rev.get("band") or rev.get("_band") or {}).get("pct")
    e = None if pct is None else pct / 100
    at = lambda m: sig((ratio * m * sr - 1) * 100)  # noqa: E731
    base_pct = at(1.0)
    if e is not None:
        return ["B", base_pct, at(1 - e), at(1 + e)]
    vol = _vol_1y(inp)   # fix round 1: no ladder band and no revenue band -> base +- 1 sigma of the stock's own 1-year weekly volatility (percentage points), flagged "V"
    return ["B", base_pct, None if vol is None else sig(max(-99.9, base_pct - vol)), None if vol is None else sig(base_pct + vol)] + (["V"] if vol is not None else [])


def _vol_1y(inp: Mapping[str, Any]) -> float | None:
    """1 sigma of the annualised 1-year realised volatility, in percent, from the sealed weekly closes (last 52 weekly log returns, >= 26 needed); None without them."""
    closes = [c for _, c in _closes(inp)][-53:]
    r = [math.log(b / a) for a, b in zip(closes, closes[1:])]
    return None if len(r) < 26 else float(f"{statistics.stdev(r) * math.sqrt(52) * 100:.3g}")


def potentials(inputs: Mapping[str, Mapping[str, Any]]) -> dict[str, list[str]]:
    """v3.5.7 N2, until the r5 receipt gives a per-name score: [level, trend] per name from data in hand. level = the name's reported revenue YoY (TTM when the quarters give it) as a percentile
    of the pool (>= 67 高, < 33 低, else 中); trend = YoY now against the previous quarter's YoY (+-5 percentage points 加速/減速, else 持平; no previous = 單期). Not a forecast; needs >= 5 names."""
    yoy = {k: f[0] for k, v in inputs.items() if (f := fact_yoy(v)) is not None}
    if len(yoy) < 5:
        return {}
    out = {}
    for k, y in yoy.items():
        p = 100 * sum(1 for x in yoy.values() if x <= y) / len(yoy)
        now, prev = _rates(inputs[k])
        d = None if now is None or prev is None else (now - prev) * 100
        out[k] = ["高" if p >= 67 else "低" if p < 33 else "中", "單期" if d is None else "加速" if d >= 5 else "減速" if d <= -5 else "持平"]
    return out


# ------------------------------------------------------------------------------------------------ assembly
def build_all(inputs: Mapping[str, Mapping[str, Any]], as_of: date) -> dict[str, Any]:
    """{"blocks": {symbol: block}, "coverage": {...}} for every name; no name is left blank."""
    bt = backtests(inputs)
    growth = {k: g for k, v in inputs.items() if (g := own_growth(v)) is not None and _base(v, as_of)[0] is not None}
    shares = {}
    for k, v in inputs.items():
        o = _stock(v, as_of)
        if o and o.get("kind") == "RPO" and _share(o, "share12") is not None and not _jump(o):
            shares[k] = _share(o, "share12")
    cohorts = {"growth": growth, "share12": shares, "layer": {k: v.get("layer") for k, v in inputs.items()}}
    blocks: dict[str, Any] = {}
    pot = potentials(inputs)
    cov: dict[str, dict[str, Any]] = {"rev": {}, "ord": {}, "px": {}}
    for name, inp in inputs.items():
        rev = revenue_ladder(name, inp, as_of, cohorts, bt)
        orders = order_ladder(name, inp, rev, as_of, cohorts)
        px = price_growth(inp, rev)
        base = _base(inp, as_of)[0]
        pp = ps_percentile(inp, sum(base)) if base else None
        pk = False
        if not pp and (pp := price_percentile(inp)):   # v3.5.8 U2: no P/S history to rebuild, so the percentile of the price itself (the revenue base held fixed)
            pk = True
        pg = price_estimate(inp, rev, px)
        pe = peer_estimate(name, inp, cohorts) if not rev.get("lv") and not rev.get("_hold") else None
        if pe and not pg:   # v3.5.8 U9: price growth at the constant own P/S = the peer growth; the band is the stock's own 1-year volatility when its weekly closes exist
            vol = _vol_1y(inp)
            pg = ["B", pe["g"]] + ([sig(max(-99.9, pe["g"] - vol)), sig(pe["g"] + vol), "V"] if vol is not None else [None, None])
        ph = [rev["_hold"], pg[1]] if pg and pg[0] == "B" and rev.get("_hold") and rev.get("_f") and rev.get("_base") else None   # the same figure as the B base (share ratio included), so label and number cannot differ   # fix round 3: a held name's price growth says which clamped growth it rests on
        blocks[name] = {"schema": SCHEMA, "as_of": as_of.isoformat(), "rev": rev, "ord": orders, "px": px, **({"pp": pp} if pp else {}), **({"pk": 1} if pk else {}), **({"pe": pe} if pe else {}), **({"pg": pg} if pg else {}), **({"ph": ph} if ph else {}), **({"pot": pot[name]} if name in pot else {})}
        for key, part, lvl in (("rev", rev, rev.get("lv")), ("ord", orders, orders.get("lv")), ("px", px, px.get("v"))):
            bucket = cov[key].setdefault("by_level" if lvl else "reasons", {})
            tag = str(lvl) if lvl else str(part.get("reason"))
            bucket[tag] = bucket.get(tag, 0) + 1
    n_all = len(inputs)
    coverage = {k: {"N": n_all, "n": sum(v.get("by_level", {}).values()), **v} for k, v in cov.items()}
    for block in blocks.values():
        block["cov"] = {k: [coverage[k]["n"], n_all] for k in coverage}
        for part in (block["rev"], block["ord"], block["px"]):
            for k in [k for k in part if k.startswith("_")]:   # the private figures (_f, _base, _hold, _asof, _band) never leave this module
                del part[k]
    return {"blocks": blocks, "coverage": coverage}
