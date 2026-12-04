"""Black-Scholes primitives and historical inputs used by the active side model."""
from __future__ import annotations
import math
from typing import Any
import options_core as core

_RATE, _number, _positive = 0.04, core.is_finite, core.is_positive
_cdf = lambda value: 0.5 * math.erfc(-value / math.sqrt(2))

def _terms(spot: float, strike: float, years: float, vol: float, rate: float) -> tuple[float, float, float] | None:
    if not all(_positive(v) for v in (spot, strike, years, vol)) or not _number(rate): return None
    try:
        total, discounted = vol * math.sqrt(years), strike * math.exp(-rate * years)
        if not _positive(total) or not _number(discounted): return None
        d1 = (math.log(spot) - math.log(strike) + rate * years) / total + total / 2
        d2 = d1 - total
        return (d1, d2, discounted) if not (math.isnan(d1) or math.isnan(d2)) else None
    except (ValueError, OverflowError, ZeroDivisionError): return None

def bs_call_delta(spot: float, strike: float, years: float, vol: float, rate: float = _RATE, digits: int | None = 3) -> float | None:
    if (terms := _terms(spot, strike, years, vol, rate)) is None: return None
    exact = _cdf(terms[0])
    return exact if digits is None else round(exact, digits)

def _price(spot: float, strike: float, years: float, vol: float, rate: float, put: bool) -> float | None:
    if not all(_positive(v) for v in (spot, strike, years)) or not _number(vol) or vol < 0 or not _number(rate): return None
    try:
        if vol == 0:
            disc = strike * math.exp(-rate * years)
            return max(disc - spot if put else spot - disc, 0.0) if _number(disc) else None
        if (terms := _terms(spot, strike, years, vol, rate)) is None: return None
        d1, d2, disc = terms
        price = disc * _cdf(-d2) - spot * _cdf(-d1) if put else spot * _cdf(d1) - disc * _cdf(d2)
        return max(price, 0.0) if _number(price) else None
    except (ValueError, OverflowError): return None

bs_call_price = lambda spot, strike, years, vol, rate=_RATE: _price(spot, strike, years, vol, rate, False)
bs_put_price = lambda spot, strike, years, vol, rate=_RATE: _price(spot, strike, years, vol, rate, True)

def _invert(price: float, spot: float, strike: float, years: float, put: bool) -> float | None:
    if not _number(price) or price < 0 or not all(_positive(v) for v in (spot, strike, years)): return None
    lower = _price(spot, strike, years, 0.0, _RATE, put)
    try: upper = strike * math.exp(-_RATE * years) if put else spot
    except (ValueError, OverflowError): return None
    if lower is None or not _number(upper) or price < lower or price >= upper: return None
    if price == lower: return 0.0
    low, high = 0.0, 1.0
    while True:
        if (hp := _price(spot, strike, years, high, _RATE, put)) is None: return None
        if hp >= price: break
        low, high = high, high * 2
        if not math.isfinite(high): return None
    for _ in range(100):
        mid = low / 2 + high / 2
        if mid == low or mid == high or (mp := _price(spot, strike, years, mid, _RATE, put)) is None:
            if mid != low and mid != high: return None
            break
        if mp < price: low = mid
        else: high = mid
    return sigma if _positive(sigma := low / 2 + high / 2) else None

implied_vol = lambda price, spot, strike, years: _invert(price, spot, strike, years, False)
implied_vol_put = lambda price, spot, strike, years: _invert(price, spot, strike, years, True)

def _history_sigmas(history: Any) -> tuple[float, float] | None:
    if not isinstance(history, dict) or not _number(history.get("observations")) or history["observations"] != 61: return None
    hv20, hv60 = history.get("hv20"), history.get("hv60")
    return (hv20, hv60) if _number(hv20) and _number(hv60) and min(hv20, hv60) >= 0 else None
