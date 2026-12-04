"""Shared option-recommendation rules: current-week weekly, nearest standard monthly, and middle tier (twin: cloud/src/v213/option-recommendation-rules.ts)."""
from __future__ import annotations
import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterable, Sequence
import options_core as core

WEEKLY_DTE_BUCKET, MONTHLY_DTE_BUCKET, MONTHLY_TARGET_DTE = (0, 14), (0, 60), 30
MONTHLY_RULE_THIRD_FRIDAY, MONTHLY_RULE_HOLIDAY_SHIFT, MONTHLY_RULE_LATER_LISTED = "THIRD_FRIDAY", "HOLIDAY_SHIFT", "LATER_LISTED"
MONTHLY_RULES = (MONTHLY_RULE_THIRD_FRIDAY, MONTHLY_RULE_HOLIDAY_SHIFT, MONTHLY_RULE_LATER_LISTED)
MIN_ANNUALIZATION_DAYS, SHORT_DTE_NOTICE_MAX = 1, 2
MIDDLE_DELTA, MIDDLE_MONEYNESS, CONSERVATIVE_DELTA_BAND = 0.25, 1.025, (0.20, 0.30)
PROTECTIVE_PUT_DELTA, PROTECTIVE_PUT_DELTA_BAND, DELTA_BAND_TOLERANCE = 0.15, (0.05, 0.25), 0.0005
MAX_QUOTE_IMPLIED_SPREAD_RATIO, DELTA_MODEL_BASES, WEEK_CURRENT, WEEK_NEXT = 0.25, ("QUOTE_IMPLIED", "HISTORICAL_VOL"), "CURRENT", "NEXT"
EXPIRY_DAY_CLOSE_LOCAL_MINUTES, US_SESSION_OPEN_LOCAL_MINUTES = {"US": 16 * 60, "STOCKHOLM": 17 * 60 + 30, "TAIFEX": 13 * 60 + 30}, 9 * 60 + 30
parse_utc_instant = core.parse_utc_instant
effective_days = lambda dte: max(int(dte), MIN_ANNUALIZATION_DAYS)
third_friday = lambda year, month: _nth_weekday(year, month, 4, 3)
week_end = lambda day: day + timedelta(days=6 - day.weekday())
weekly_window_end = lambda as_of: week_end(as_of) + timedelta(days=7)
round_tick = lambda value, tick=0.01: round(math.floor(value / tick + 0.5 + 1e-9) * tick, 2)

def _nth_weekday(year: int, month: int, weekday: int, nth: int) -> date:
    if nth > 0:
        first = date(year, month, 1)
        return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (nth - 1))
    last = date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1)
    return last - timedelta(days=(last.weekday() - weekday) % 7)

def _utc_offset_hours(now_utc: datetime, venue: str) -> int:
    year = now_utc.year
    if venue == "US":
        return -4 if datetime.combine(_nth_weekday(year, 3, 6, 2), datetime.min.time(), timezone.utc) + timedelta(hours=7) <= now_utc < datetime.combine(_nth_weekday(year, 11, 6, 1), datetime.min.time(), timezone.utc) + timedelta(hours=6) else -5
    if venue == "STOCKHOLM":
        return 2 if datetime.combine(_nth_weekday(year, 3, 6, -1), datetime.min.time(), timezone.utc) + timedelta(hours=1) <= now_utc < datetime.combine(_nth_weekday(year, 10, 6, -1), datetime.min.time(), timezone.utc) + timedelta(hours=1) else 1
    if venue == "TAIFEX": return 8
    raise ValueError(f"UNKNOWN_VENUE: {venue}")

def exchange_local(now_utc: datetime, venue: str) -> datetime:
    core.req(now_utc.tzinfo is not None, "NAIVE_INSTANT")
    moment = now_utc.astimezone(timezone.utc)
    return (moment + timedelta(hours=_utc_offset_hours(moment, venue))).replace(tzinfo=None)

exchange_date = lambda now_utc, venue: exchange_local(now_utc, venue).date()
expiry_day_open = lambda now_utc, venue: (loc := exchange_local(now_utc, venue)).hour * 60 + loc.minute < EXPIRY_DAY_CLOSE_LOCAL_MINUTES[venue]
us_regular_session_open = lambda now_utc: (loc := exchange_local(now_utc, "US")).weekday() < 5 and US_SESSION_OPEN_LOCAL_MINUTES <= loc.hour * 60 + loc.minute < EXPIRY_DAY_CLOSE_LOCAL_MINUTES["US"]

@dataclass(frozen=True)
class WeeklyChoice:
    expiry: date
    week: str

def select_weekly_expiry(expiries: Iterable[date], as_of: date, *, expiry_day_open_now: bool = True) -> WeeklyChoice | None:
    current_end, listed = week_end(as_of), sorted({d for d in expiries if isinstance(d, date)})
    for d in listed:
        if d < as_of or (d == as_of and not expiry_day_open_now): continue
        if d <= current_end: return WeeklyChoice(d, WEEK_CURRENT)
    for d in listed:
        if current_end < d <= current_end + timedelta(days=7): return WeeklyChoice(d, WEEK_NEXT)
    return None

@dataclass(frozen=True)
class MonthlyChoice:
    expiry: date
    rule: str

def select_monthly(expiries: Iterable[date], as_of: date, *, expiry_day_open_now: bool = True, verified_monthly_expiries: Iterable[date] = ()) -> MonthlyChoice | None:
    listed, verified = {d for d in expiries if isinstance(d, date) and not isinstance(d, datetime)}, set(verified_monthly_expiries)
    for offset in range(4):
        year, m0 = divmod(as_of.year * 12 + as_of.month - 1 + offset, 12); nominal = third_friday(year, m0 + 1)
        shifts = [d for d in verified if nominal - timedelta(days=4) <= d < nominal]
        expected = max(shifts) if shifts else nominal
        if expected < as_of or (expected == as_of and not expiry_day_open_now): continue
        return MonthlyChoice(expected, MONTHLY_RULE_HOLIDAY_SHIFT if shifts else MONTHLY_RULE_THIRD_FRIDAY) if (expected - as_of).days <= MONTHLY_DTE_BUCKET[1] and expected in listed else None
    return None

select_monthly_expiry = lambda expiries, as_of, *, expiry_day_open_now=True, verified_monthly_expiries=(): c.expiry if (c := select_monthly(expiries, as_of, expiry_day_open_now=expiry_day_open_now, verified_monthly_expiries=verified_monthly_expiries)) else None
weekly_week_for = lambda expiry, as_of: None if expiry < as_of or expiry > weekly_window_end(as_of) else (WEEK_CURRENT if expiry <= week_end(as_of) else WEEK_NEXT)

def pick_middle(candidates: Sequence[dict[str, Any]], high_strike: float, balanced_strike: float, spot: float) -> dict[str, Any] | None:
    if not (between := [r for r in candidates if balanced_strike < r["strike"] < high_strike]): return None
    return min(between, key=lambda r: (abs(r["delta"] - MIDDLE_DELTA), -r["strike"])) if all(r.get("delta") is not None for r in between) else min(between, key=lambda r: (abs(r["strike"] / spot - MIDDLE_MONEYNESS), -r["strike"]))

def limit_middle(low: float, high: float, tick: float = 0.01) -> float:
    lo, hi = min(low, high), max(low, high)
    return min(max(round_tick((lo + hi) / 2, tick), lo), hi)
