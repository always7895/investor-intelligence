"""Stage 1F review ruling: delta-uncertainty independent-side model (pure offline math)."""
from __future__ import annotations
import re
from typing import Any
import option_delta_model as bs, options_core as core

MODEL_SCHEMA, MODEL_KEYS = "STAGE1E_PER_SIDE_V1", frozenset(("schema", "calls", "puts"))
MODES, MODE_BASES = ("SOURCE_IV", "SOURCE_DELTA", "MID_IV", "HISTORICAL_VOL"), {"SOURCE_IV": "QUOTED_IV", "SOURCE_DELTA": "QUOTED", "MID_IV": "QUOTE_IMPLIED", "HISTORICAL_VOL": "HISTORICAL_VOL"}
DELTA_UNCERTAINTY_TRIGGER, LIMIT_TICK = 0.10, core.LIMIT_TICK
REASON_MONOTONE = "Delta 不確定性過高的履約價非單調；僅剔除此不確定合約"
REASON_MISSING_HISTORY = "Delta 不確定側缺少經核驗的 61 筆調整後收盤價 HV20/HV60，不提供該側策略"
REASON_INVALID_IV = "該雙邊報價不能建立可核驗的逐腿 IV 區間；僅剔除此合約"
finite, positive, quote_ok, decimal_tick_limit = core.is_finite, core.is_positive, core.quote_ok, core.decimal_tick_limit
_WIRE_RE = re.compile(r"E1\|[QH-],[0-9]{1,5},(?:-|[0-9]+(?:\.[0-9]+)?)\|[QH-],[0-9]{1,5},(?:-|[0-9]+(?:\.[0-9]+)?)")
is_side_model = lambda value: isinstance(value, str) and value.startswith("E1|")
valid_side_model = lambda value, history: parsed_side_model(value) is not None
cycle_model_wire = lambda calls, puts, call_chosen, put_chosen: f"E1|{side_model_wire(calls, call_chosen)}|{side_model_wire(puts, put_chosen)}"
_tolerant_price = lambda value, target, spot, strike: abs(value - target) <= 1e-9 + max(spot, strike, abs(target)) * 1e-9
_fits = lambda a, b, put: a["delta_exact"] <= b["delta_exact"] + 1e-12 if put else a["delta_exact"] >= b["delta_exact"] - 1e-12
_entry = lambda row, *, mode, sigma, bounds, exact: {"strike": row["strike"], "bid": row["bid"], "ask": row["ask"], "mode": mode, "sigma": sigma, "iv_bid": bounds[0], "iv_ask": bounds[1], "delta_exact": exact}
_leg_result = lambda row, value, basis, sigma: {**row, "delta": round(value, 3), "delta_exact": value, "delta_basis": basis, "iv": None if basis in ("HISTORICAL_VOL", "QUOTED") else round(sigma, 4) if sigma is not None else None}

def _iv_bracket(row: dict[str, Any], spot: float, years: float, put: bool) -> tuple[float, float] | None:
    inv = bs.implied_vol_put if put else bs.implied_vol
    low, high = inv(row["bid"], spot, row["strike"], years), inv(row["ask"], spot, row["strike"], years)
    return (low, high) if low is not None and high is not None and finite(low) and positive(high) and 0 <= low <= high else None

def _delta(spot: float, strike: float, years: float, sigma: float, put: bool) -> float | None:
    v = bs.bs_call_delta(spot, strike, years, sigma, digits=None)
    return 1 - v if put and v is not None else v

def quote_delta_uncertainty(row: dict[str, Any], spot: float, dte: int, *, put: bool) -> float | None:
    if not quote_ok(row) or not positive(spot) or not finite(dte) or dte < 0: return None
    if (bracket := _iv_bracket(row, spot, years := max(dte, 1) / 365, put)) is None: return None
    left, right = (_delta(spot, row["strike"], years, iv, put) for iv in bracket)
    return abs(right - left) if finite(left) and finite(right) else None

def is_uncertain(row: dict[str, Any], spot: float, dte: int, *, put: bool) -> bool:
    return (diff := quote_delta_uncertainty(row, spot, dte, put=put)) is not None and diff > DELTA_UNCERTAINTY_TRIGGER

def _source_delta(row: dict[str, Any], put: bool) -> float | None:
    v = row.get("delta")
    return None if not finite(v) or not -1 <= v <= 1 else (-v if put and v < 0 else (v if not put and v >= 0 else None))

def _eligible_note(row: dict[str, Any], spot: float, put: bool) -> str | None:
    strike, side = row.get("strike"), "Put" if put else "Call"
    if not positive(strike) or (strike >= spot if put else strike <= spot): return None
    if not quote_ok(row): return f"{side} 賣出 Bid／買進 Ask 非有效雙邊報價；跳過此合約"
    return f"{side} 履約價不可精確顯示到分；跳過此合約" if round(strike, 2) != strike else None

def _monotone_side(rows: list[dict[str, Any]], put: bool, skipped: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not rows: return []
    ordered = sorted(rows, key=lambda r: (r["strike"], r["bid"], r["ask"]))
    if not any(r["_wide"] for r in ordered): return ordered
    tight, accepted = [r for r in ordered if not r["_wide"]], []
    for row in ordered:
        if not row["_wide"]: accepted.append(row); continue
        lower, future_tight = (accepted[-1] if accepted else None), next((r for r in tight if r["strike"] > row["strike"]), None)
        if (lower is not None and not _fits(lower, row, put)) or (future_tight is not None and not _fits(row, future_tight, put)):
            skipped.append({"strike": row["strike"], "reason": REASON_MONOTONE}); continue
        accepted.append(row)
    return accepted

def calculate_side(rows: list[dict[str, Any]], spot: float, dte: int, history: dict[str, Any] | None, *, put: bool = False, cent_exact_only: bool = True) -> dict[str, Any]:
    side_name, skipped, eligible = "puts" if put else "calls", [], []
    for row in rows:
        note = _eligible_note(row, spot, put)
        if not cent_exact_only and note is not None and "履約價不可精確顯示到分" in note: note = None
        if note is not None: skipped.append({"strike": row.get("strike") if positive(row.get("strike")) else None, "reason": note})
        elif quote_ok(row) and (row["strike"] < spot if put else row["strike"] > spot) and (not cent_exact_only or round(row["strike"], 2) == row["strike"]): eligible.append(row)
    if not eligible: return {"side": side_name, "basis": None, "computed": [], "skipped": skipped, "reason": "本側沒有可核驗、價外、雙邊的完整合約"}
    basis = "HISTORICAL_VOL" if any(is_uncertain(r, spot, dte, put=put) for r in eligible) else "QUOTE_IMPLIED"
    if not positive(spot) or not finite(dte) or dte < 0: return {"side": side_name, "basis": basis, "computed": [], "skipped": skipped, "reason": "現價或到期天數不可核驗"}
    if basis == "HISTORICAL_VOL" and (sigmas := bs._history_sigmas(history)) is None:
        return {"side": side_name, "basis": basis, "computed": [], "skipped": skipped, "reason": REASON_MISSING_HISTORY}
    years, inv, computed = max(dte, 1) / 365, (bs.implied_vol_put if put else bs.implied_vol), []
    for raw in eligible:
        sigma = iv_bid = iv_ask = exact = None; mode = ""
        if basis == "HISTORICAL_VOL":
            if (bracket := _iv_bracket(raw, spot, years, put)) is None: skipped.append({"strike": raw["strike"], "reason": REASON_INVALID_IV}); continue
            iv_bid, iv_ask = bracket; sigma, mode = max(iv_bid, min(iv_ask, max(*sigmas))), "HISTORICAL_VOL"  # type: ignore[misc]
            if not positive(sigma): skipped.append({"strike": raw["strike"], "reason": REASON_INVALID_IV}); continue
            exact = _delta(spot, raw["strike"], years, sigma, put)
        else:
            if positive(raw.get("iv")) and (exact := _delta(spot, raw["strike"], years, raw["iv"], put)) is not None: sigma, mode = raw["iv"], "SOURCE_IV"
            if exact is None and (source := _source_delta(raw, put)) is not None: exact, mode = source, "SOURCE_DELTA"
            if exact is None and positive(sigma := inv((raw["bid"] + raw["ask"]) / 2, spot, raw["strike"], years)): exact, mode = _delta(spot, raw["strike"], years, sigma, put), "MID_IV"
        if exact is None or not finite(exact) or not 0 <= exact <= 1: skipped.append({"strike": raw["strike"], "reason": "無可核驗的逐腿 Delta，僅剔除此合約"}); continue
        if basis == "HISTORICAL_VOL" and model_based_limit(raw, spot, dte, sigma, put=put, buy=False) is None:  # type: ignore[arg-type]
            skipped.append({"strike": raw["strike"], "reason": "歷史波動率腿無有效 0.01 價格格點，已拒絕此合約"}); continue
        computed.append({**_leg_result(raw, exact, MODE_BASES[mode], sigma), "_wide": is_uncertain(raw, spot, dte, put=put),
                         "_entry": _entry(raw, mode=mode, sigma=sigma, bounds=(iv_bid, iv_ask), exact=exact)})
    computed = _monotone_side(computed, put, skipped)
    reason = None if computed else (REASON_MISSING_HISTORY if basis == "HISTORICAL_VOL" and history is None else "本側已跳過無效或 Delta 非單調合約，無可用履約價")
    return {"side": side_name, "basis": basis, "computed": computed, "skipped": skipped, "reason": reason}

def side_model_wire(result: dict[str, Any], chosen: list[dict[str, Any]]) -> str:
    first = next((x["strike"] for x in result["skipped"] if x["reason"] == REASON_MONOTONE), None)
    return f"{({'QUOTE_IMPLIED': 'Q', 'HISTORICAL_VOL': 'H', None: '-'}[result['basis']])},{len(result['skipped'])},{str(first) if first is not None else '-'}"

def parsed_side_model(value: Any) -> dict[str, tuple[str | None, int, float | None]] | None:
    if not is_side_model(value) or len(value) > 100 or _WIRE_RE.fullmatch(value) is None: return None
    out: dict[str, tuple[str | None, int, float | None]] = {}
    for name, part in zip(("calls", "puts"), value.split("|")[1:]):
        letter, count, example = part.split(","); n = int(count)
        if n > 100000 or (example != "-" and n == 0): return None
        ex = None if example == "-" else float(example)
        if ex is not None and not positive(ex): return None
        out[name] = ({"Q": "QUOTE_IMPLIED", "H": "HISTORICAL_VOL", "-": None}[letter], n, ex)
    return out

def model_based_limit(leg: dict[str, Any], spot: float, dte: int, sigma: float, *, put: bool, buy: bool) -> float | None:
    if not quote_ok(leg) or not positive(spot) or not positive(sigma): return None
    th = (bs.bs_put_price if put else bs.bs_call_price)(spot, leg["strike"], max(dte, 1) / 365, sigma)
    return decimal_tick_limit(leg["bid"], leg["ask"], th, buy=buy) if finite(th) else None

def limit_from_computed(row: dict[str, Any], spot: float, dte: int, *, put: bool = False, buy: bool = False) -> float | None:
    if row.get("delta_basis") != "HISTORICAL_VOL": return None
    return model_based_limit(row, spot, dte, row["_entry"].get("sigma") if isinstance(row.get("_entry"), dict) else None, put=put, buy=buy)  # type: ignore[arg-type]

def model_leg_consistent(leg: Any, model: Any, history: Any, spot: float, dte: int, *, put: bool, buy: bool = False, band: tuple[float, float] | None = None) -> bool:
    if not isinstance(leg, dict) or not quote_ok(leg) or not positive(spot) or not finite(dte) or dte < 0: return False
    if (parsed := parsed_side_model(model)) is None or not finite(shown := leg.get("delta")) or not 0 <= shown <= 1: return False
    basis, leg_basis, years = parsed["puts" if put else "calls"][0], leg.get("delta_basis"), max(dte, 1) / 365
    sigma = exact = None
    if basis == "HISTORICAL_VOL":
        if (sigmas := bs._history_sigmas(history)) is None or leg_basis != "HISTORICAL_VOL" or (bracket := _iv_bracket(leg, spot, years, put)) is None: return False
        sigma = min(bracket[1], max(*sigmas, bracket[0]))
        if not positive(sigma) or ("iv" in leg and leg["iv"] is not None): return False
        exact = _delta(spot, leg["strike"], years, sigma, put)
        if "limit_price" in leg and ((lim := model_based_limit(leg, spot, dte, sigma, put=put, buy=buy)) is None or not finite(leg.get("limit_price")) or abs(leg["limit_price"] - lim) > 1e-8): return False
    elif basis == "QUOTE_IMPLIED":
        if is_uncertain(leg, spot, dte, put=put) or leg_basis not in ("QUOTE_IMPLIED", "QUOTED_IV", "QUOTED"): return False
        if leg_basis == "QUOTED":
            if "iv" in leg and leg["iv"] is not None: return False
            exact = shown
        elif leg_basis == "QUOTED_IV":
            if "iv" in leg and positive(leg["iv"]): sigma = leg["iv"]
            else: exact = shown
        else:
            sigma = (bs.implied_vol_put if put else bs.implied_vol)((leg["bid"] + leg["ask"]) / 2, spot, leg["strike"], years)
            if not positive(sigma) or ("iv" in leg and (not finite(leg["iv"]) or abs(leg["iv"] - round(sigma, 4)) > .00005 + 1e-12)): return False
        if sigma is not None: exact = _delta(spot, leg["strike"], years, sigma, put)
    else: return False
    return exact is not None and finite(exact) and abs(shown - exact) <= .0005 + 1e-12 and (band is None or (isinstance(band, (tuple, list)) and len(band) == 2 and 0 <= band[0] <= exact <= band[1] <= 1))
