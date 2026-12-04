"""Listing lineage and the long-term return that respects it."""
from __future__ import annotations
import json, math, re
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Iterable
import core_primitives as cp

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config" / "listing-lineage-v1.json"
KINDS, BASES = ("SPINOFF", "RESUMPTION", "IPO", "NEW_EQUITY"), ("TWO_YEAR", "SINCE_REGULAR_WAY", "UNAVAILABLE")
CLAIMS, REQUIRED_CLAIMS = ("kind", "event_date", "regular_way_start", "related_entity"), ("kind", "event_date", "regular_way_start")
MAX_EVENT_TO_TRADING_DAYS, SESSION_TOLERANCE_DAYS, MIN_ANNUALIZE_DAYS, TWO_YEARS_DAYS, MAX_SOURCES = 60, 7, 365, 730, 4
TWO_YEAR_MIN_DAYS, FUTURE_TOLERANCE_DAYS, _SYMBOL = TWO_YEARS_DAYS - 5, 1, re.compile(r"^[A-Z0-9][A-Z0-9.\-]{0,11}$")
parse_date, _finite = cp.parse_iso_day, cp.finite_float
_text = lambda v, lo, hi: v if isinstance(v, str) and lo <= len(v.strip()) <= hi else None

def clean_record(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict) or raw.get("kind") not in KINDS: return None
    ev, start = parse_date(raw.get("event_date")), parse_date(raw.get("regular_way_start"))
    if ev is None or start is None or not timedelta(0) <= start - ev <= timedelta(days=MAX_EVENT_TO_TRADING_DAYS): return None
    rel = raw.get("related_entity")
    if raw["kind"] == "IPO":
        if rel is not None: return None
        entity = None
    else:
        if not isinstance(rel, dict) or not _text(rel.get("name"), 1, 80): return None
        if (sym := rel.get("symbol")) is not None and not (isinstance(sym, str) and _SYMBOL.match(sym)): return None
        entity = {"name": rel["name"].strip(), "symbol": sym}
    if not isinstance(sources := raw.get("sources"), list) or not 1 <= len(sources) <= MAX_SOURCES: return None
    clean_sources, covered = [], set()
    for src in sources:
        if not isinstance(src, dict): return None
        url, pub, claims, evd = src.get("url"), parse_date(src.get("published_at")), src.get("claims"), _text(src.get("evidence"), 10, 400)
        if not (isinstance(url, str) and url.startswith("https://") and len(url) <= 400) or pub is None or not evd or not isinstance(claims, list) or not claims or any(c not in CLAIMS for c in claims): return None
        covered.update(claims)
        clean_sources.append({"url": url, "published_at": src["published_at"], "claims": sorted(set(claims), key=CLAIMS.index), "evidence": evd.strip()})
    if not set(REQUIRED_CLAIMS) <= covered or (entity is not None and "related_entity" not in covered): return None
    return {"kind": raw["kind"], "event_date": raw["event_date"], "regular_way_start": raw["regular_way_start"], "related_entity": entity, "sources": clean_sources}

def load(path: Path | None = None) -> dict[str, dict[str, Any]]:
    doc = json.loads((path or CONFIG).read_text(encoding="utf-8"))
    if doc.get("schema_version") != 1 or not isinstance(doc.get("listings"), dict): raise ValueError("LISTING_LINEAGE_SCHEMA")
    records = {}
    for sym, raw in doc["listings"].items():
        if (rec := clean_record(raw)) is None: raise ValueError(f"LISTING_LINEAGE_RECORD {sym}")
        records[sym] = rec
    return records

def request_start(asof: date, years: int = 3) -> date:
    try: return asof.replace(year=asof.year - years)
    except ValueError: return asof.replace(year=asof.year - years, day=28)

def annualize(base: float, end: float, days: int) -> float | None:
    if not (math.isfinite(base) and math.isfinite(end)) or base <= 0 or end <= 0 or days < MIN_ANNUALIZE_DAYS: return None
    try: return _finite((end / base) ** (365.25 / days) - 1)
    except (OverflowError, ZeroDivisionError): return None

def truncated(history_start: str | None, requested_from: str | None) -> bool:
    first, wanted = parse_date(history_start), parse_date(requested_from)
    return first is not None and wanted is not None and (first - wanted).days > SESSION_TOLERANCE_DAYS

def long_term_returns(bars: Iterable[tuple[date, float]], lineage: dict[str, Any] | None, requested_from: date) -> dict[str, Any]:
    clean = sorted((d, float(c)) for d, c in bars if isinstance(c, (int, float)) and math.isfinite(float(c)) and float(c) > 0)
    start = parse_date(lineage["regular_way_start"]) if lineage else None
    eligible = [(d, c) for d, c in clean if start is None or d >= start]
    out: dict[str, Any] = {"history_start": str(clean[0][0]) if clean else None, "history_request_start": str(requested_from),
                           "lineage": lineage or {"kind": "UNKNOWN"}, "ret_6m": None, "ret_1y": None, "cagr_2y": None,
                           "cagr_listed": None, "cagr_listed_start": None, "cagr_listed_span_days": None, "long_term_basis": "UNAVAILABLE"}
    out["history_truncated"] = truncated(out["history_start"], out["history_request_start"])
    if not eligible: return out
    first_day, last_day, last = eligible[0][0], eligible[-1][0], eligible[-1][1]
    out.update(asof=str(last_day), price=last)
    for label, days in (("ret_6m", 182), ("ret_1y", 365), ("ret_2y", TWO_YEARS_DAYS)):
        base = next((c for d, c in reversed(eligible) if d <= last_day - timedelta(days=days)), None)
        try: out[label] = _finite(last / base - 1) if base and (last_day - first_day).days >= days - 5 else None
        except (OverflowError, ZeroDivisionError): out[label] = None
    two = out.pop("ret_2y")
    try: out["cagr_2y"] = _finite((1 + two) ** 0.5 - 1) if two is not None and two > -1 else None
    except (OverflowError, ZeroDivisionError): out["cagr_2y"] = None
    if out["cagr_2y"] is not None: out["long_term_basis"] = "TWO_YEAR"
    elif start is not None and first_day == start and (val := annualize(eligible[0][1], last, span := (last_day - first_day).days)) is not None:
        out.update(cagr_listed=val, cagr_listed_start=str(first_day), cagr_listed_span_days=span, long_term_basis="SINCE_REGULAR_WAY")
    return out

def clean_market_lineage(market: dict[str, Any], report_day: date | None = None) -> dict[str, Any]:
    two = _finite(market.get("cagr_2y"))
    if "lineage" not in market and "long_term_basis" not in market: return {"cagr_2y": two}
    invalid = {"lineage": {"kind": "UNKNOWN"}, "history_request_start": None, "cagr_listed": None, "cagr_listed_start": None, "cagr_listed_span_days": None, "cagr_2y": None, "long_term_basis": "UNAVAILABLE"}
    raw = market.get("lineage")
    lineage = {"kind": "UNKNOWN"} if raw == {"kind": "UNKNOWN"} else clean_record(raw)
    asof, req = parse_date(market.get("asof")), parse_date(market.get("history_request_start"))
    if lineage is None or asof is None or req is None or req > asof or (report_day is not None and asof > report_day + timedelta(days=FUTURE_TOLERANCE_DAYS)): return invalid
    known = lineage["kind"] != "UNKNOWN"; regular = parse_date(lineage["regular_way_start"]) if known else None
    if regular is not None and regular > asof: return invalid
    seg_start = regular if known else parse_date(market.get("history_start"))
    basis, listed, since, span = market.get("long_term_basis"), market.get("cagr_listed"), market.get("cagr_listed_start"), market.get("cagr_listed_span_days")
    nothing_listed = listed is None and since is None and span is None
    if basis == "TWO_YEAR": ok = two is not None and nothing_listed and seg_start is not None and (asof - seg_start).days >= TWO_YEAR_MIN_DAYS
    elif basis == "UNAVAILABLE": ok = two is None and nothing_listed
    elif basis == "SINCE_REGULAR_WAY": ok = two is None and known and since == lineage["regular_way_start"] and (lf := _finite(listed)) is not None and lf > -1 and type(span) is int and span >= MIN_ANNUALIZE_DAYS and span == (asof - regular).days
    else: ok = False
    if not ok: return invalid
    return {"lineage": lineage, "history_request_start": market["history_request_start"], "cagr_2y": two, "cagr_listed": listed, "cagr_listed_start": since, "cagr_listed_span_days": span, "long_term_basis": basis}
