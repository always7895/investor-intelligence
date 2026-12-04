#!/usr/bin/env python3
"""v4.0 Workbench (local-only) 4-way options: zero-cost public source router, HV / Parkinson + Black-Scholes reference bands,
and SELL_CALL / SELL_PUT / BUY_CALL / BUY_PUT per weekly and monthly cycle (config/workbench-options-v1.json).

Dual track: every output carries track=WORKBENCH_LOCAL_ONLY and public_kv=False; nothing here is imported by the seal.
Buy-side gates fail closed: a rejected strategy lists every failed gate in `rejection_reasons` instead of a contract.
Sell fills are the bid, buy fills the ask (mid is shown as a benchmark only)."""
from __future__ import annotations

import math
import sys
from datetime import date
from pathlib import Path
from typing import Any, Iterable

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core_primitives as cp  # noqa: E402
import option_delta_model as bs  # noqa: E402
import option_recommendation_rules as rules  # noqa: E402
import options_core as core  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
CFG_PATH, ADR_PATH = ROOT / "config/workbench-options-v1.json", ROOT / "config/option-adr-map-v1.json"
TRACK = {"track": "WORKBENCH_LOCAL_ONLY", "public_kv": False}
STRATEGIES = ("SELL_CALL", "SELL_PUT", "BUY_CALL", "BUY_PUT")
SUFFIX_MARKET = {"": "US", "TW": "TW", "TWO": "TW", "T": "JP", "KS": "KR", "KQ": "KR", "ST": "SE", "DE": "DE", "PA": "EU", "AS": "EU",
                 "BR": "EU", "MI": "EU", "MC": "EU", "L": "UK", "TO": "CA", "HK": "HK", "AX": "AU", "NS": "IN", "BO": "IN"}
_f = cp.finite_float
_r = lambda x, n=6: None if x is None else round(x, n)  # noqa: E731


def load_cfg(path: Path | None = None) -> dict[str, Any]:
    return cp.read_json(Path(path or CFG_PATH))


def load_adr_map(path: Path | None = None) -> dict[str, dict[str, Any]]:
    """{listing: {adr, ratio, ratio_verified}}: the reviewed public `listings` (20-F ratio) first, then the Workbench-only liquid ADR list."""
    doc = cp.safe_read_json(Path(path or ADR_PATH), {}) or {}
    out = {str(k).upper(): {"adr": str(v["adr"]).upper(), "ratio": v.get("ratio"), "ratio_verified": True}
           for k, v in (doc.get("listings") or {}).items() if isinstance(v, dict) and v.get("adr")}
    for k, v in (doc.get("workbench_liquid_adrs") or {}).items():
        if isinstance(v, dict) and v.get("adr"):
            out.setdefault(str(k).upper(), {"adr": str(v["adr"]).upper(), "ratio": v.get("ratio"), "ratio_verified": False})
    return out


def market_of(symbol: str) -> str:
    s = str(symbol).strip().upper()
    return SUFFIX_MARKET.get(s.rsplit(".", 1)[1] if "." in s else "", "GLOBAL")


def liquidity_reasons(row: dict[str, Any], *, max_spread: float, min_oi: float, min_vol: float = 0) -> list[str]:
    bid, ask, out = _f(row.get("bid")), _f(row.get("ask")), []
    if not (bid and bid > 0): out.append("BID_NOT_POSITIVE")
    if not core.is_two_sided(bid, ask): out.append("NO_TWO_SIDED_QUOTE")
    elif (ask - bid) / ((ask + bid) / 2) > max_spread + 1e-12: out.append("SPREAD_TOO_WIDE")
    if (_f(row.get("oi")) or 0) < min_oi: out.append("OPEN_INTEREST_LOW")
    if (_f(row.get("volume")) or 0) < min_vol: out.append("VOLUME_LOW")
    return out


def resolve_option_source(symbol: str, *, adr_chain: dict[str, Any] | None = None, cfg: dict[str, Any] | None = None,
                          adr_map: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    """US / SE public delayed chains, TW local TAIFEX EOD (Workbench only), a liquid US ADR chain (bid > 0 and OI >= 100), else the honest
    NO_LICENSED_PUBLIC_CHAIN status (the caller then shows theoretical reference bands only)."""
    cfg = cfg or load_cfg()
    adr_map = load_adr_map() if adr_map is None else adr_map
    sym, mkt = str(symbol).strip().upper(), market_of(symbol)
    base, adr = {"symbol": sym, "market": mkt, "underlying": sym, **TRACK}, adr_map.get(sym)
    if mkt in cfg["sources"]:
        src = cfg["sources"][mkt]
        return {**base, "route": src["route"], "status": src["quote_basis"], "providers": list(src["providers"]), "flags": list(src["flags"]),
                "executable": bool(src["executable"]), **({"adr_alternate": adr["adr"]} if adr else {})}
    if adr:
        liq, rows = cfg["adr_liquidity"], (adr_chain or {}).get("rows") or []
        if any((_f(r.get("bid")) or 0) > liq["min_bid_exclusive"] and (_f(r.get("oi")) or 0) >= liq["min_open_interest"] for r in rows):
            us = cfg["sources"]["US"]
            return {**base, "route": "US_ADR_CHAIN", "underlying": adr["adr"], "adr_ratio": adr["ratio"], "adr_ratio_verified": adr["ratio_verified"],
                    "status": us["quote_basis"], "providers": list(us["providers"]), "flags": [*us["flags"], "ADR_PROXY"], "executable": True}
        reason = "ADR_CHAIN_ILLIQUID" if rows else "ADR_CHAIN_NOT_READ"
    else:
        reason = "NO_LIQUID_US_ADR"
    return {**base, "route": "THEORETICAL", "status": "NO_LICENSED_PUBLIC_CHAIN", "providers": [], "executable": False,
            "flags": ["THEORETICAL_REFERENCE_ONLY", reason], "adr": adr["adr"] if adr else None}


def _ann(xs: list[float]) -> float:
    m = math.fsum(xs) / len(xs)
    return math.sqrt(math.fsum((x - m) ** 2 for x in xs) / (len(xs) - 1)) * math.sqrt(252)


def hv(closes: Iterable[Any], window: int) -> float | None:
    c = [x for x in (_f(v) for v in closes) if x and x > 0]
    return _ann([math.log(b / a) for a, b in zip(c[-window - 1:], c[-window:])]) if len(c) >= window + 1 and window >= 2 else None


def parkinson(highs: Iterable[Any], lows: Iterable[Any], window: int) -> float | None:
    pairs = [(h, lo) for h, lo in ((_f(a), _f(b)) for a, b in zip(highs, lows)) if h and lo and 0 < lo <= h][-window:]
    return math.sqrt(math.fsum(math.log(h / lo) ** 2 for h, lo in pairs) / (4 * math.log(2) * window)) * math.sqrt(252) if len(pairs) == window else None


def vol_pack(bars: list[dict[str, Any]], cfg: dict[str, Any] | None = None) -> dict[str, float | None]:
    """{hv20, hv30, hv60, parkinson} (annualised, decimals) from [{close, high, low}] daily bars, oldest first."""
    t = (cfg or load_cfg())["theoretical"]
    out = {f"hv{w}": _r(hv([b.get("close") for b in bars], w)) for w in t["hv_windows"]}
    out["parkinson"] = _r(parkinson([b.get("high") for b in bars], [b.get("low") for b in bars], t["parkinson_window"]))
    return out


def _strike_for_call_delta(spot: float, years: float, vol: float, target: float, rate: float) -> float | None:
    """Bisection on the strike; None when the [0.2, 5] x spot bracket does not enclose the target delta (never a silent clamp)."""
    lo, hi = spot * 0.2, spot * 5.0
    d_lo, d_hi = bs.bs_call_delta(spot, lo, years, vol, rate, None), bs.bs_call_delta(spot, hi, years, vol, rate, None)
    if d_lo is None or d_hi is None or not d_lo >= target >= d_hi: return None
    for _ in range(80):
        mid = (lo + hi) / 2
        if (d := bs.bs_call_delta(spot, mid, years, vol, rate, None)) is None: return None
        lo, hi = (mid, hi) if d > target else (lo, mid)
    k = round((lo + hi) / 2, 2)
    return k if k > 0 else None


def theoretical_bands(spot: float | None, vol: float | None, dte: int, *, cfg: dict[str, Any]) -> dict[str, Any] | None:
    """Black-Scholes strike / premium / breakeven references at the conservative deltas. THEORETICAL_REFERENCE_ONLY: never a quote."""
    t = cfg["theoretical"]
    if not (core.is_positive(spot) and core.is_positive(vol)): return None
    years, rate = rules.effective_days(dte) / 365, t["rate"]
    out = {"basis": "THEORETICAL_REFERENCE_ONLY", "vol": round(vol, 4), "dte": dte, "expected_move_1sigma_pct": round(vol * math.sqrt(years) * 100, 3), "bands": {}}
    for name, put, deltas in (("SELL_CALL", False, t["call_deltas"]), ("SELL_PUT", True, t["put_deltas"])):
        rows = []
        for d in deltas:
            k = _strike_for_call_delta(spot, years, vol, 1 - d if put else d, rate)
            p = (bs.bs_put_price if put else bs.bs_call_price)(spot, k, years, vol, rate) if k else None
            if k and p is not None:
                rows.append({"abs_delta": d, "strike": k, "premium": round(p, 4), "breakeven": round(k - p if put else k + p, 4)})
        out["bands"][name] = rows
    return out


def _day(v: Any) -> date | None:
    return v if isinstance(v, date) else core.iso_date(v)


def cycle_expiries(expiries: Iterable[Any], as_of: date, verified: Iterable[date] = (), venue: str = "US") -> dict[str, date]:
    """WEEKLY = the calendar-week rule; MONTHLY = the standard third Friday with the verified holiday shift (TAIFEX: the third Wednesday)."""
    ds = sorted({d for d in map(_day, expiries) if d})
    w = rules.select_weekly_expiry(ds, as_of)
    if venue == "TAIFEX":
        m = next((d for d in ds if 0 <= (d - as_of).days <= rules.MONTHLY_DTE_BUCKET[1] and d == rules._nth_weekday(d.year, d.month, 2, 3)), None)
    else:
        m = rules.select_monthly_expiry(ds, as_of, verified_monthly_expiries=tuple(verified))
    return {k: v for k, v in (("WEEKLY", w.expiry if w else None), ("MONTHLY", m)) if v}


def _em_pct(iv: float | None, dte: int) -> float | None:
    return iv * math.sqrt(rules.effective_days(dte) / 365) * 100 if core.is_positive(iv) else None


def _leg(r: dict[str, Any], spot: float) -> dict[str, Any]:
    return {"strike": r["strike"], "bid": r["bid"], "ask": r["ask"], "mid": round((r["bid"] + r["ask"]) / 2, 4), "delta": r.get("delta"), "iv": r.get("iv"),
            "oi": r.get("oi"), "volume": r.get("volume"), "moneyness": round(r["strike"] / spot, 4)}


def _theta_pct(r: dict[str, Any], spot: float, dte: int, call: bool, rate: float) -> float | None:
    if (th := _f(r.get("theta"))) is not None: return round(abs(th) / r["ask"] * 100, 3)
    iv, price = _f(r.get("iv")), (bs.bs_call_price if call else bs.bs_put_price)
    if not iv or dte <= 1: return None
    p0, p1 = price(spot, r["strike"], dte / 365, iv, rate), price(spot, r["strike"], (dte - 1) / 365, iv, rate)
    return round((p0 - p1) / p0 * 100, 3) if p0 and p1 is not None else None


def _sell(rows: list[dict[str, Any]], kind: str, spot: float, ctx: dict[str, Any], cfg: dict[str, Any]) -> dict[str, Any]:
    s, put = cfg["sell"], kind == "SELL_PUT"
    lo, hi = s["delta_band"]
    cands = [r for r in rows if r.get("type") == ("P" if put else "C") and (r["strike"] < spot if put else r["strike"] > spot)
             and (d := _f(r.get("delta"))) is not None and (d < 0 if put else d > 0) and lo - 1e-9 <= abs(d) <= hi + 1e-9
             and not liquidity_reasons(r, max_spread=s["max_spread_mid"], min_oi=s["min_open_interest"])]
    if not cands: return {"status": "NO_CANDIDATE", "reasons": ["NO_TWO_SIDED_CONSERVATIVE_DELTA_CONTRACT"], "flags": []}
    flags: list[str] = []
    if not put and ctx.get("phase") in cfg["cap_risk_phases"]:
        pick, pref = max(cands, key=lambda r: r["strike"]), "HIGH_STRIKE"
        flags.append("CAP_RISK_EARLY_INFLECTION")
    else:
        pick, pref = min(cands, key=lambda r: (abs(abs(r["delta"]) - rules.MIDDLE_DELTA), r["strike"] if put else -r["strike"])), "BALANCED"
    out = {"status": "CANDIDATE", **_leg(pick, spot), "entry_fill": pick["bid"], "preference": pref, "premium_yield_pct": round(pick["bid"] / spot * 100, 3), "flags": flags}
    if put:
        eff, floor = pick["strike"] - pick["bid"], _f(ctx.get("bear_floor"))
        out["effective_net_assignment_price"] = round(eff, 4)
        flags.append("BEAR_FLOOR_ADR_UNCONVERTED" if ctx.get("bear_floor_adr_unconverted") else "BEAR_FLOOR_UNKNOWN" if floor is None
                     else "MARGIN_OF_SAFETY_OK" if eff <= floor else "MARGIN_OF_SAFETY_THIN")
    else:
        out["called_away_return_pct"] = round((pick["strike"] - spot + pick["bid"]) / spot * 100, 3)
    return out


def _buy(rows: list[dict[str, Any]], kind: str, spot: float, ctx: dict[str, Any], cfg: dict[str, Any], dte: int, expiry: date, as_of: date,
         source: dict[str, Any]) -> dict[str, Any]:
    call, g, reasons = kind == "BUY_CALL", cfg[kind.lower()], []
    near = [(abs(r["strike"] - spot), r["strike"], x) for r in rows if r.get("type") == ("C" if call else "P") and (x := _f(r.get("iv"))) and x > 0]
    atm = _f(ctx.get("atm_iv")) or (min(near)[2] if near else None)   # the IV of the listed strike closest to spot, not a chain median
    rank, hv30 = _f(ctx.get("iv_rank")), _f(ctx.get("hv30"))
    ratio = atm / hv30 if atm and hv30 and hv30 > 0 else None
    if rank is None and ratio is None: reasons.append("IV_CONTEXT_MISSING")
    elif (rank is not None and rank > g["iv_rank_max"]) or (ratio is not None and ratio > g["iv_hv30_max"]): reasons.append("IV_TOO_RICH")   # every available vol gate must pass
    phase, marks = ctx.get("phase"), {str(x) for x in (*(ctx.get("vetoes") or ()), *(ctx.get("flags") or ()))}
    if call:
        if phase not in g["phases"]: reasons.append(f"PHASE_NOT_ELIGIBLE:{phase}")
        reasons += [f"VETO:{v}" for v in g["vetoes"] if v in marks or v == phase]
        cat, gap = _f(ctx.get("catalyst_days")), _f(ctx.get("expectation_gap"))
        asym = cat is not None and 0 <= cat <= g["catalyst_max_days"]
        if not asym and not (gap is not None and gap > 0): reasons.append("NO_CATALYST_60D_OR_EXPECTATION_GAP")
        bands = [g["delta_core"], *([g["delta_catalyst"]] if asym else [])]
    else:
        hedge = ctx.get("mode") == "PROTECTIVE_HEDGE" and bool(ctx.get("long_top20"))
        if not (ctx.get("bearish") or phase in g["bear_phases"] or marks & set(g["bear_flags"]) or hedge): reasons.append("NO_BEARISH_TRIGGER_OR_PROTECTIVE_HEDGE")
        bands = [g["delta_abs"]]
    if not source.get("executable"): reasons.append(f"SOURCE_NOT_EXECUTABLE:{source.get('status')}")
    best, seen = None, set()
    for r in rows:
        if r.get("type") != ("C" if call else "P"): continue
        rr = liquidity_reasons(r, max_spread=g["max_spread_mid"], min_oi=g["min_open_interest"], min_vol=g["min_volume"])
        d, ask, em = _f(r.get("delta")), _f(r.get("ask")), _em_pct(_f(r.get("iv")) or atm, dte)
        if d is None or not (d > 0 if call else d < 0) or not any(lo - 1e-9 <= abs(d) <= hi + 1e-9 for lo, hi in bands): rr.append("DELTA_OUT_OF_BAND")
        be = be_move = None
        if ask and ask > 0:
            be = r["strike"] + ask if call else r["strike"] - ask
            if be <= 0: rr.append("BREAKEVEN_NONPOSITIVE")
            be_move = (be / spot - 1) * 100 if call else (1 - be / spot) * 100
            if em is None or be_move > g["breakeven_em_mult"] * em: rr.append("BREAKEVEN_BEYOND_1_25X_EXPECTED_MOVE")
        if rr:
            seen.update(rr)
        elif best is None or be_move < best[2]:
            best = (r, be, be_move, em)
    if best is None: reasons += sorted(f"CONTRACT:{x}" for x in (seen or {"NO_CONTRACTS_IN_CYCLE"}))
    if reasons: return {"status": "REJECTED", "rejection_reasons": reasons}
    r, be, be_move, em = best
    ed, n = _day(ctx.get("earnings_date")), max(1, int(ctx.get("contracts") or 1))
    return {"status": "CANDIDATE", **_leg(r, spot), "entry_fill": r["ask"], "contracts": n, "max_loss_usd": round(r["ask"] * cfg["contract_multiplier"] * n, 2),
            "daily_theta_decay_pct": _theta_pct(r, spot, dte, call, cfg["theoretical"]["rate"]), "breakeven_price": round(be, 4),
            "breakeven_move_pct": round(be_move, 3), "expected_move_1sigma_pct": round(em, 3),
            "flags": ["EARNINGS_IV_CRUSH_RISK"] if ed and as_of <= ed <= expiry else []}


def recommend_4way_options(chain: dict[str, Any] | None, ctx: dict[str, Any] | None = None, *, as_of: date, source: dict[str, Any] | None = None,
                           cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    """All four strategies for the WEEKLY and MONTHLY cycle. chain = {spot, rows: [{type C|P, strike, expiry, bid, ask, delta, iv, oi, volume}],
    verified_monthly}; ctx = Serenity / valuation context (phase, vetoes, flags, catalyst_days, expectation_gap, iv_rank, hv30 or vol, bear_floor,
    earnings_date, bearish, mode, long_top20, contracts). Without an executable chain only theoretical sell references are shown.
    US_ADR_CHAIN: prices are the ADR's (USD); the local-currency ctx spot is never used, and a local bear_floor is compared only after an explicit
    bear_floor_usd or a conversion (fx_rate USD per local unit x adr_ratio local shares per ADS), else BEAR_FLOOR_ADR_UNCONVERTED."""
    cfg, ctx, chain = cfg or load_cfg(), dict(ctx or {}), chain or {}
    source = source or {"route": "US_PUBLIC_CHAIN", "status": "DELAYED_PUBLIC", "executable": True, "flags": ["INDICATIVE"]}
    vp = ctx.get("vol") or {}
    ctx.setdefault("hv30", vp.get("hv30"))
    adr = source.get("route") == "US_ADR_CHAIN"
    spot = cp.pos_float(chain.get("spot")) if adr else (cp.pos_float(chain.get("spot")) or cp.pos_float(ctx.get("spot")))
    if adr:
        local, usd = _f(ctx.get("bear_floor")), _f(ctx.get("bear_floor_usd"))
        fx, ratio = cp.pos_float(ctx.get("fx_rate")), cp.pos_float(ctx.get("adr_ratio") or (source.get("adr_ratio") if source.get("adr_ratio_verified") else None))
        if usd is None and local is not None and fx and ratio: usd = local * fx * ratio
        ctx["bear_floor"], ctx["bear_floor_adr_unconverted"] = usd, usd is None and local is not None
    rows = [r for r in chain.get("rows") or [] if isinstance(r, dict) and core.is_positive(r.get("strike")) and _day(r.get("expiry"))]
    out = {"symbol": source.get("symbol"), "as_of": as_of.isoformat(), "source": source, **TRACK, "cycles": {}}
    if source.get("route") == "THEORETICAL" or not rows or not spot:
        vols = [v for v in (_f(vp.get("hv30")), _f(vp.get("parkinson")), _f(ctx.get("hv30"))) if v]
        why = source.get("status") if source.get("route") == "THEORETICAL" or rows else "NO_CHAIN_ROWS"
        rej = {"status": "REJECTED", "rejection_reasons": [f"NO_EXECUTABLE_PUBLIC_QUOTE:{why}"]}
        for label, key in (("WEEKLY", "weekly_dte"), ("MONTHLY", "monthly_dte")):
            tb = theoretical_bands(spot, max(vols) if vols else None, cfg["theoretical"][key], cfg=cfg)
            ref = lambda k: {"status": "THEORETICAL_REFERENCE_ONLY", "bands": tb["bands"][k], "vol": tb["vol"]} if tb else {"status": "NO_VOL_HISTORY"}  # noqa: E731
            out["cycles"][label] = {"dte": cfg["theoretical"][key], "expected_move_1sigma_pct": tb and tb["expected_move_1sigma_pct"],
                                    "SELL_CALL": ref("SELL_CALL"), "SELL_PUT": ref("SELL_PUT"), "BUY_CALL": dict(rej), "BUY_PUT": dict(rej)}
        return out
    venue = "TAIFEX" if source.get("route") == "TAIFEX_EOD_LOCAL" else "US"
    for label, exp in cycle_expiries([r["expiry"] for r in rows], as_of, chain.get("verified_monthly") or (), venue).items():
        cyc, dte = [r for r in rows if _day(r["expiry"]) == exp], (exp - as_of).days
        res = {"expiry": exp.isoformat(), "dte": dte, **{k: _sell(cyc, k, spot, ctx, cfg) for k in STRATEGIES[:2]},
               **{k: _buy(cyc, k, spot, ctx, cfg, dte, exp, as_of, source) for k in STRATEGIES[2:]}}
        for k in STRATEGIES[:2]:
            if not source.get("executable") and res[k]["status"] == "CANDIDATE":
                res[k]["status"] = "EOD_REFERENCE"
                res[k]["flags"].append(str(source.get("status")))
        out["cycles"][label] = res
    return out
