"""TREND_YOY_V1: lowest-priority revenue estimate of a Top20 card (lane V33b, operator 2026-11-03)."""
from __future__ import annotations

import calendar, math, re
from datetime import date, timedelta
from typing import Any, Mapping
import core_primitives as cp

SCHEMA, METHOD = "revenue-trend-v1", "TREND_YOY_V1"
GROWTH_FLOOR, GROWTH_CAP, YOY_FAULT, MAX_ANCHOR_DAYS, QUARTERS = -0.5, 1.0, 3.0, 200, 4
QUARTER_GAP_DAYS, Q4_NEIGHBOUR_BOUNDS = (76, 106), (0.5, 2.0)
CURRENCY, SHA256_RE = re.compile(r"^[A-Z]{3}$"), re.compile(r"^[0-9a-f]{64}$")
BASIS_KEYS = frozenset(("quarter_end", "yoy", "yoy_prev", "revenue_quarters", "operands", "source_sha256"))
FACT_KEYS = frozenset(("start", "end", "filed", "val", "unit"))
_num = cp.finite_float

def _day(value: Any) -> date | None:
    return d if (d := cp.parse_iso_day(value)) is not None and 1990 <= d.year <= 2100 else None

def window_end(anchor: date, months: int) -> date:
    """The last day of a `months` window that starts the day after `anchor`."""
    s = anchor + timedelta(days=1)
    idx = s.month - 1 + months
    y, m = s.year + idx // 12, idx % 12 + 1
    return date(y, m, min(s.day, calendar.monthrange(y, m)[1])) - timedelta(days=1)

def quarters_of(series: Mapping[Any, Any], latest_end: Any) -> list[dict[str, Any]] | None:
    """The four contiguous quarters ending at `latest_end` (oldest first), or None."""
    iso_s = lambda v: v if isinstance(v, str) else getattr(v, "isoformat", lambda: None)()
    values = {t[:10]: amt for k, v in series.items() if isinstance(t := iso_s(k), str) and _day(t[:10]) is not None and (amt := _num(v)) is not None}
    latest = t[:10] if isinstance(t := iso_s(latest_end), str) else None
    if _day(latest) is None or latest not in values: return None
    ends = sorted(e for e in values if e <= latest)[-QUARTERS:]
    if len(ends) != QUARTERS or ends[-1] != latest or any(not QUARTER_GAP_DAYS[0] <= (_day(b) - _day(a)).days <= QUARTER_GAP_DAYS[1] for a, b in zip(ends, ends[1:])):
        return None
    return [{"end": e, "revenue": values[e]} for e in ends]

def _middle(values: list[float]) -> float:
    s = sorted(values); n = len(s)
    return s[(n - 1) // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2

def _parse_quarters(raw: Any, anchor: date, *, exact_keys: bool) -> list[dict[str, Any]] | None:
    if not isinstance(raw, list) or len(raw) != QUARTERS: return None
    quarters: list[dict[str, Any]] = []
    for row in raw:
        if not isinstance(row, Mapping) or (exact_keys and set(row.keys()) != {"end", "revenue"}) or _day(row.get("end")) is None: return None
        if (rev := _num(row.get("revenue"))) is None or rev <= 0: return None
        quarters.append({"end": row["end"], "revenue": rev})
    ends = [_day(q["end"]) for q in quarters]
    if ends[-1] != anchor or any(not QUARTER_GAP_DAYS[0] <= (b - a).days <= QUARTER_GAP_DAYS[1] for a, b in zip(ends, ends[1:])): return None
    return quarters

def validate_basis(basis: Any, report_day: date | None = None) -> dict[str, Any] | None:
    """Validate a sealed `revenue_trend_basis` object; returns a clean copy or None (fail closed)."""
    if not isinstance(basis, Mapping) or set(basis.keys()) != BASIS_KEYS: return None
    anchor_text, sha256 = basis.get("quarter_end"), basis.get("source_sha256")
    if (anchor := _day(anchor_text)) is None or not isinstance(sha256, str) or not SHA256_RE.fullmatch(sha256): return None
    yoy_raw, prev_raw = basis.get("yoy"), basis.get("yoy_prev")
    yoy, yoy_prev = (None if yoy_raw is None else _num(yoy_raw)), (None if prev_raw is None else _num(prev_raw))
    if (yoy_raw is not None and yoy is None) or (prev_raw is not None and yoy_prev is None): return None
    if (quarters := _parse_quarters(basis.get("revenue_quarters"), anchor, exact_keys=True)) is None: return None
    raw_ops = basis.get("operands")
    if not isinstance(raw_ops, list) or len(raw_ops) != QUARTERS: return None
    currency: str | None = None; operands: list[list[dict[str, Any]]] = []
    for idx, (q, op_rows) in enumerate(zip(quarters, raw_ops)):
        if not isinstance(op_rows, list) or not 1 <= len(op_rows) <= 2: return None
        clean: list[dict[str, Any]] = []
        for f in op_rows:
            if not isinstance(f, Mapping) or set(f.keys()) != FACT_KEYS: return None
            fs, fe, ff, fv, fu = _day(f.get("start")), _day(f.get("end")), _day(f.get("filed")), _num(f.get("val")), f.get("unit")
            if None in (fs, fe, ff, fv) or fs > fe or ff < fe or (report_day is not None and ff > report_day) or not isinstance(fu, str) or not CURRENCY.fullmatch(fu):
                return None
            if currency is None: currency = fu
            elif fu != currency: return None
            clean.append({"start": f["start"], "end": f["end"], "filed": f["filed"], "val": fv, "unit": fu})
        if len(clean) == 1:
            f0 = clean[0]
            if f0["end"] != q["end"] or not 80 <= (_day(f0["end"]) - _day(f0["start"])).days <= 100 or not math.isclose(f0["val"], q["revenue"], rel_tol=1e-9, abs_tol=1e-6):
                return None
        else:
            op0, op1 = clean
            s0, s1 = (_day(op0["end"]) - _day(op0["start"])).days, (_day(op1["end"]) - _day(op1["start"])).days
            is_q4 = op0["start"] == op1["start"] and op0["end"] == q["end"] and 350 <= s0 <= 380 and 260 <= s1 <= 285 and 80 <= (_day(op0["end"]) - _day(op1["end"])).days <= 100
            q1_end = (_day(op1["start"]) - timedelta(days=1)).isoformat() if op1["start"] > op0["start"] else None
            is_q1 = q1_end == q["end"] and op0["end"] == op1["end"] and 170 <= s0 <= 195 and 80 <= s1 <= 100 and 80 <= (_day(q1_end) - _day(op0["start"])).days <= 100
            computed = op0["val"] - op1["val"]
            if not (is_q4 or is_q1) or not math.isfinite(computed) or computed <= 0 or not math.isclose(computed, q["revenue"], rel_tol=1e-9, abs_tol=1e-6):
                return None
            if idx > 0 or is_q1:
                nbs = ([quarters[idx - 1]["revenue"]] if idx > 0 else []) + ([quarters[idx + 1]["revenue"]] if idx + 1 < QUARTERS else [])
                lo, hi = Q4_NEIGHBOUR_BOUNDS
                if nbs and all(not lo * nb <= computed <= hi * nb for nb in nbs): return None
        operands.append(clean)
    return {"quarter_end": anchor_text, "yoy": yoy, "yoy_prev": yoy_prev, "revenue_quarters": quarters, "operands": operands, "source_sha256": sha256} if currency else None

def basis_currency(basis: Mapping[str, Any] | None) -> str | None:
    """Currency unit carried by a validated `revenue_trend_basis`."""
    ops = basis.get("operands") if isinstance(basis, Mapping) else None
    if isinstance(ops, list) and ops and isinstance(ops[0], list) and ops[0] and isinstance(ops[0][0], Mapping):
        unit = ops[0][0].get("unit")
        if isinstance(unit, str) and CURRENCY.fullmatch(unit): return unit
    return None

def build(fund: Mapping[str, Any] | None, report_day: date, basis: Mapping[str, Any] | None = None) -> dict[str, Any] | None:
    """The sealed `revenue_trend` object for one entry, or None when inputs are missing or invalid."""
    if not isinstance(fund, Mapping): return None
    if (raw_basis := basis if basis is not None else fund.get("revenue_trend_basis")) is not None:
        if (clean := validate_basis(raw_basis, report_day)) is None: return None
        raw, currency, anchor_text = clean["revenue_quarters"], basis_currency(clean), clean["quarter_end"]
        rate_inputs = (("latest", clean["yoy"]), ("previous", clean["yoy_prev"]))
    else:
        raw, currency, anchor_text = fund.get("revenue_quarters"), fund.get("revenue_unit"), fund.get("quarter_end")
        rate_inputs = (("latest", fund.get("revenue_yoy")), ("previous", fund.get("revenue_yoy_prev")))
    if (anchor := _day(anchor_text)) is None or not isinstance(currency, str) or not CURRENCY.match(currency): return None
    if (quarters := _parse_quarters(raw, anchor, exact_keys=False)) is None or not 0 <= (report_day - anchor).days <= MAX_ANCHOR_DAYS: return None
    source, source_url = fund.get("source"), fund.get("source_url")
    if not isinstance(source, str) or not source or len(source) > 80 or not isinstance(source_url, str) or not source_url.startswith("https://") or len(source_url) > 400:
        return None
    rates = [{"label": lbl, "value": r} for lbl, raw_r in rate_inputs if (r := _num(raw_r)) is not None]
    growth_raw = growth = capped = tier_b_reason = None; tier = "B"
    if rates:
        growth_raw = _middle([r["value"] for r in rates])
        if abs(growth_raw) > YOY_FAULT: tier_b_reason = "YOY_OUT_OF_RANGE"
        else:
            tier, growth = "A", min(GROWTH_CAP, max(GROWTH_FLOOR, growth_raw))
            capped = "UPPER" if growth_raw > GROWTH_CAP else "LOWER" if growth_raw < GROWTH_FLOOR else None
    else: tier_b_reason = "NO_ALIGNED_YOY"
    revs = [q["revenue"] for q in quarters]
    fwd = [r * (1 + growth) if tier == "A" else revs[3] for r in revs]
    base, a6, a12 = sum(revs), fwd[0] + fwd[1], sum(fwd)
    ttm6 = revs[2] + revs[3] + a6
    if not all(math.isfinite(v) and v > 0 for v in (*fwd, base, a6, a12, ttm6)): return None
    start = anchor + timedelta(days=1)
    return {"schema": SCHEMA, "method": METHOD, "currency": currency, "anchor": anchor_text, "tier": tier, "quarters": quarters,
            "rates": rates, "growth_raw": growth_raw, "growth": growth, "capped": capped, "tier_b_reason": tier_b_reason, "baseline": base,
            "m6": {"start": start.isoformat(), "end": window_end(anchor, 6).isoformat(), "amount": a6, "change": ttm6 / base - 1},
            "m12": {"start": start.isoformat(), "end": window_end(anchor, 12).isoformat(), "amount": a12, "change": a12 / base - 1},
            "source": source, "source_url": source_url}
