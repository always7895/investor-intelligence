#!/usr/bin/env python3
"""Validator for v2.1.3 Market Products (Macro Industry & Options)."""
from __future__ import annotations
import json, math, re, sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import option_delta_side_model as side_math, option_historical_volatility as history_vol, option_recommendation_rules as rules, options_core as core

class MarketProductValidationError(Exception): pass

VALID_PERIOD_RE = re.compile(r"^(?:\d{4}|\d{4}-\d{4}|\d{4}\s*Q[1-4])$", re.I)
VALID_DATE_RE = re.compile(r"^\d{4}-(?:0[1-9]|1[0-2])(?:-(?:0[1-9]|[12]\d|3[01]))?$")
ISO_INSTANT_RE = re.compile(r"^\d{4}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])T(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d+)?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)$")
MAX_HIGH_STRIKE_DELTA, CARRIED_QUOTE_BASIS, CARRIED_MAX_AGE_SECONDS = 0.20, "previous_session_last", 4 * 86400
PERIOD_DTE_BUCKETS = {"weekly": rules.WEEKLY_DTE_BUCKET, "monthly": rules.MONTHLY_DTE_BUCKET}
STRATEGY_NAMES, STRATEGY_LABEL_KEYS = ("cc", "csp", "collar"), ("rights_status", "provider_id", "quote_basis", "timestamp")
STRATEGY_DELTA_BASES, STRATEGY_ROLES = (*rules.DELTA_MODEL_BASES, "QUOTED", "QUOTED_IV"), (["CONSERVATIVE"], ["CONSERVATIVE", "BALANCED"])
STRATEGY_UNAVAILABLE_MAX, STRATEGY_DEGRADED_TEXT = 200, "報價未通過驗證"
STRATEGY_LEG_KEYS = frozenset({"strike", "bid", "ask", "limit_price", "delta", "delta_basis"})
STRATEGY_CSP_KEYS = STRATEGY_LEG_KEYS | {"role", "premium_per_contract", "cash_required", "annualized_yield", "breakeven", "downside_buffer"}
STRATEGY_COLLAR_KEYS = frozenset({"role", "call", "net_premium_per_share", "max_loss_per_share", "max_gain_per_share", "break_even", "worst_case_net_per_share"})
COVERAGE_SCHEMA, COVERAGE_PURPOSE, COVERAGE_OPTIONS_KEY, MAX_COVERAGE_BODY_BYTES = "v213-options-coverage-v1", "SOURCE_COVERAGE_METADATA_ONLY", "v213:options:v2", 200_000
COVERAGE_NOTES = frozenset({"CATALOG_COUNT_IS_NOT_INDEPENDENT_CONFIRMATION", "DECLARED_IS_NOT_COLLECTED_OR_LIVE", "EOD_INDEX_AND_DELTA_NOT_ADMITTED_BY_THIS_VIEW",
                            "NO_RAW_QUOTES_IN_THIS_OBJECT", "ORIGIN_LINEAGE_UNKNOWN_NO_CORROBORATION_METRIC", "UNCATALOGUED_JURISDICTIONS_ARE_NOT_COVERAGE"})
_COVERAGE_RIGHTS = frozenset({"review_before_enable", "reviewed_public_access", "automated_access_prohibited", "licence_required", "operator_accepted_unlicensed"})
_COVERAGE_ADAPTERS = frozenset({"not_implemented", "candidate_implemented", "adapter_reviewed", "not_permitted"})
_COVERAGE_ID, _COVERAGE_CODE = re.compile(r"[a-z0-9_]{1,64}"), re.compile(r"[A-Z0-9_]{1,12}")
_COVERAGE_VENUE, _COVERAGE_HEX, _COVERAGE_INSTANT = re.compile(r"[A-Z0-9][A-Z0-9_.-]{0,31}"), re.compile(r"[0-9a-f]{64}"), re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{3})?Z")

_req = lambda cond, code: core.req(cond, code, MarketProductValidationError)
_finite_number = lambda value, name: core.require_finite(value, name, MarketProductValidationError)

def _exact(v, keys, code: str) -> dict:
    _req(isinstance(v, dict) and set(v) == set(keys), code); return v

def _agree_map(item: dict, expected_map: dict[str, float], code: str, *, suffix: str | None = None) -> None:
    for name, expected in expected_map.items():
        tol = 0.005 + 1e-9 if name == "premium_per_contract" else 1e-4
        _req(math.isfinite(expected) and abs(_finite_number(item.get(name), name) - expected) <= max(tol, abs(expected) * 1e-3),
             f"{code}_DERIVED_MISMATCH: {name}" if suffix is None else f"{code}{suffix}")

def _parse_utc(value: str | datetime | None, code: str, *, default_now: bool = False) -> datetime | None:
    if isinstance(value, datetime): return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str):
        try: return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as err: raise MarketProductValidationError(code) from err
    return datetime.now(timezone.utc) if default_now else None

def _strict_date(raw, code: str) -> date:
    parsed = core.iso_date(raw) if isinstance(raw, str) else None
    _req(parsed is not None and parsed.isoformat() == raw, code); return parsed  # type: ignore[return-value]

def validate_growth_rate(growth: dict, evaluated_at: str | None = None) -> None:
    _req(isinstance(growth, dict), "GROWTH_RATE_MUST_BE_DICT"); _req(core.is_finite(growth.get("rate_pct")), "INVALID_RATE_PCT")
    units, period = str(growth.get("units", "")).strip(), str(growth.get("period", "")).strip()
    _req(units, "MISSING_GROWTH_UNITS"); _req(period and VALID_PERIOD_RE.match(period), "INVALID_GROWTH_PERIOD")
    _req(growth.get("type") in ("forecast", "actual"), "GROWTH_TYPE_MUST_BE_FORECAST_OR_ACTUAL")
    _req(str(growth.get("publisher", "")).strip(), "MISSING_GROWTH_PUBLISHER")
    d = str(growth.get("date", "")).strip(); _req(d and VALID_DATE_RE.match(d), "INVALID_GROWTH_DATE")
    eval_str = evaluated_at[:10] if evaluated_at else datetime.now(timezone.utc).strftime("%Y-%m-%d")
    _req((f"{d}-12-31" if len(d) == 4 else f"{d}-28" if len(d) == 7 else d) <= eval_str, "FUTURE_GROWTH_DATE_REJECTED")
    u_low, p_low = units.lower(), str(growth.get("raw_passage", "")).lower()
    for bad in ("company", "companies", "ticker", "家數", "候選家數", "candidates percentage"):
        _req(bad not in u_low and bad not in p_low, f"COMPANY_COUNT_PERCENTAGE_FORBIDDEN_AS_MARKET_GROWTH: {bad}")
    _req(str(growth.get("source_id", "")).strip(), "UNADMITTED_GROWTH_SOURCE")
    _req(str(growth.get("url", "")).strip().startswith(("http://", "https://")) or len(str(growth.get("raw_passage", "")).strip()) >= 10, "SOURCE_BINDING_REQUIRED")

def validate_macro_overview(overview: dict) -> None:
    _req(isinstance(overview, dict), "OVERVIEW_MUST_BE_DICT"); _req(overview.get("title") == "TOP5產業總覽", "TITLE_MUST_BE_TOP5產業總覽")
    _req((h := overview.get("horizon")) and "12" in str(h), "HORIZON_MUST_CONTAIN_12_36M")
    industries = overview.get("industries", []); _req(isinstance(industries, list), "INDUSTRIES_MUST_BE_LIST")
    if (qualified := overview.get("qualified_count", len(industries))) < 5:
        _req(overview.get("status") != "ADMITTED_TOP5", "STATUS_CANNOT_BE_ADMITTED_IF_QUALIFIED_LESS_THAN_5")
        _req(overview.get("shortfall_report"), "SHORTFALL_REPORT_REQUIRED_WHEN_UNDER_FIVE")
    else:
        _req(overview.get("shortfall", max(0, 5 - qualified)) == 0, "SHORTFALL_MUST_BE_ZERO_WHEN_AT_LEAST_FIVE")
    for idx, ind in enumerate(industries):
        _req((rank := ind.get("rank")) is None or rank == idx + 1, f"INVALID_RANK: expected {idx + 1}, got {rank}")
        _req(core.is_finite(score := ind.get("opportunity_score", 0)) and 0 <= score <= 100, f"OPPORTUNITY_SCORE_OUT_OF_BOUNDS: {score}")
        if growth := ind.get("growth"): validate_growth_rate(growth)

def validate_educational_strategy(card: dict) -> None:
    _req(isinstance(card, dict), "STRATEGY_CARD_MUST_BE_DICT"); sid = card.get("strategy_id")
    _req(sid in ("covered_call", "cash_secured_put", "bull_call_spread", "protective_put"), f"UNKNOWN_STRATEGY_ID: {sid}")
    _req(card.get("disclaimer") == "教學範例，非推薦", "MANDATORY_DISCLAIMER_MISSING")
    _req(card.get("status") == "SYNTHETIC_EDUCATIONAL", "MANDATORY_SYNTHETIC_MARKER_MISSING")
    _req(sid != "protective_put" or "UNBOUNDED" in str(card.get("maxprofit", "")), "PROTECTIVE_PUT_MAXPROFIT_MUST_BE_UNBOUNDED")
    col = card.get("assumptions", {}).get("collateral", "").lower()
    _req(sid != "cash_secured_put" or any(w in col for w in ("全額現金", "100%", "cash")), "CSP_COLLATERAL_ASSUMPTION_MISSING")
    _req(sid != "covered_call" or any(w in col for w in ("現股", "underlying")), "COVERED_CALL_COLLATERAL_ASSUMPTION_MISSING")

def validate_option_quote(quote: dict, evaluated_at: str | None = None) -> None:
    _req(isinstance(quote, dict), "QUOTE_MUST_BE_DICT")
    bid, ask, mid = [_finite_number(quote.get(f), f) for f in ("strike", "dte", "bid", "ask", "mid")][2:]
    _req(bid >= 0 and ask >= 0, "NEGATIVE_BID_OR_ASK_FORBIDDEN"); _req(ask >= bid, "CROSSED_QUOTE_BID_EXCEEDS_ASK")
    _req(abs(mid - (bid + ask) / 2) <= 0.001, f"MID_MUST_EQUAL_BID_ASK_AVERAGE: expected {(bid+ask)/2}, got {mid}")
    _req(all(quote.get(k) is None for k in ("breakeven", "maxprofit", "maxloss", "annualized_yield")), "BARE_QUOTE_STRATEGY_METRICS_PROHIBITED")
    _req(quote.get("currency") in ("USD", "SEK"), "INVALID_CURRENCY"); _req(quote.get("multiplier") == 100, "INVALID_MULTIPLIER")
    _req(str(quote.get("source", "")).strip(), "MISSING_QUOTE_SOURCE"); _req(str(quote.get("provenance", "")).strip(), "MISSING_QUOTE_PROVENANCE")
    _req(quote.get("rights_status") in ("reviewed_public_access", "candidate_local_review", "unadmitted_third_party", "review_before_enable", "licence_required", "automated_access_prohibited"), "INVALID_RIGHTS_STATUS")
    _req((d := quote.get("delta")) is None or (core.is_finite(d) and -1.0 <= d <= 1.0), f"DELTA_OUT_OF_RANGE: {d}")
    ts_str = str(quote.get("timestamp", "")).strip(); _req(ts_str and ISO_INSTANT_RE.match(ts_str), "INVALID_QUOTE_TIMESTAMP")
    dt, eval_dt = datetime.fromisoformat(ts_str.replace("Z", "+00:00")), (datetime.fromisoformat(evaluated_at.replace("Z", "+00:00")) if evaluated_at else datetime.now(timezone.utc))
    _req((dt - eval_dt).total_seconds() <= 300, "FUTURE_TIMESTAMP_REJECTED")
    basis = quote.get("quote_basis", "delayed")
    _req((eval_dt - dt).total_seconds() <= (900 if basis == "realtime" else 3600 if basis == "delayed" else 345600), "STALE_TIMESTAMP_REJECTED")
    if expiry_str := quote.get("expiry"):
        exp_dt, mid_dt = datetime.fromisoformat(expiry_str + "T00:00:00+00:00"), eval_dt.replace(hour=0, minute=0, second=0, microsecond=0)
        cal_dte = round((exp_dt - mid_dt).total_seconds() / 86400)
        _req(exp_dt >= mid_dt and cal_dte >= 0, "EXPIRED_CONTRACT_REJECTED"); _req(abs(quote["dte"] - cal_dte) <= 1, "EXPIRY_DTE_INCONSISTENT")

def _execution_quote(leg: dict, *, buy: bool, code: str, model_based: bool = False) -> tuple:
    bid = None if leg.get("bid") is None else _finite_number(leg["bid"], "bid")
    ask = None if leg.get("ask") is None else _finite_number(leg["ask"], "ask")
    limit = _finite_number(leg.get("limit_price"), "limit_price")
    _req({"bid", "ask"} <= set(leg) and not any(s is not None and s <= 0 for s in (bid, ask)), f"{code}_PRICES_INCONSISTENT")
    _req(bid is not None and ask is not None, f"{code}_TWO_SIDED_IV_BRACKET_REQUIRED")
    _req(bid <= limit <= ask, f"{code}_PRICES_INCONSISTENT")  # type: ignore[operator]
    mid = (bid + ask) / 2  # type: ignore[operator]
    _req(not buy or (limit <= mid + 1e-9 if model_based else limit >= mid - 1e-9), f"{code}_BUY_LIMIT_OUTSIDE_MODEL_MID_BOUNDS")
    _req(buy or limit <= mid + 1e-9, f"{code}_PRICES_INCONSISTENT"); return bid, ask, mid, limit

def has_two_sided_recommendations(cycle: dict) -> bool:
    legs = list(cycle.get("suggestions", [])) + ([cycle["middle_suggestion"]] if cycle.get("middle_suggestion") is not None else [])
    strats = cycle.get("strategies", {}); legs.extend(strats.get("csp", {}).get("suggestions", []))
    if "put" in (collar := strats.get("collar", {})): legs.extend([collar["put"], *(i["call"] for i in collar["items"])])
    return bool(legs) and all(leg["bid"] is not None and leg["ask"] is not None for leg in legs)

def _history_evidence_valid(cycle: dict) -> bool:
    if "historical_volatility" not in cycle: return False
    try:
        cap = rules.exchange_date(rules.parse_utc_instant(cycle.get("timestamp")), "STOCKHOLM" if cycle.get("currency") == "SEK" else "US")
        return history_vol.valid_historical_volatility(cycle["historical_volatility"], cycle.get("ticker"), cycle.get("currency"), cap)
    except (TypeError, ValueError, AttributeError): return False

def _cycle_delta_model(cycle: dict):
    history = cycle.get("historical_volatility") if _history_evidence_valid(cycle) else None
    return m if side_math.valid_side_model(m := cycle.get("delta_model"), history) else None

def _strategy_leg(leg, *, buy: bool, spot: float, put: bool, band: tuple[float, float], code: str, dte: int, model, history: dict | None = None) -> dict:
    _exact(leg, STRATEGY_LEG_KEYS, f"{code}_SHAPE"); strike = _finite_number(leg.get("strike"), "strike")
    bid, ask, mid, limit = _execution_quote(leg, buy=buy, code=code, model_based=side_math.is_side_model(model) and leg.get("delta_basis") == "HISTORICAL_VOL")
    _req((0 < strike < spot) if put else (strike > spot > 0), f"{code}_STRIKE_NOT_OUT_OF_THE_MONEY"); _req(strike == round(strike, 2), f"{code}_STRIKE_NOT_CENT_EXACT")
    delta = _finite_number(leg.get("delta"), "delta"); _req(0 < delta <= 1, "INVALID_DELTA_RANGE")
    _req(band[0] - rules.DELTA_BAND_TOLERANCE <= delta <= band[1] + rules.DELTA_BAND_TOLERANCE, f"{code}_DELTA_OUTSIDE_BAND")
    _req(leg.get("delta_basis") in STRATEGY_DELTA_BASES and leg.get("delta_basis") is not None, "INVALID_DELTA_BASIS")
    _req(side_math.model_leg_consistent(leg, model, history, spot, dte, put=put, buy=buy, band=band), f"{code}_SIDE_DELTA_MODEL_INCONSISTENT")
    return {"strike": strike, "bid": bid, "ask": ask, "mid": mid, "limit": limit}

def _strategy_label(block: dict, cycle: dict, items_key: str, extra: tuple = ()) -> list:
    _exact(block, {items_key, *extra, *STRATEGY_LABEL_KEYS}, "STRATEGY_BLOCK_KEYS")
    for k in STRATEGY_LABEL_KEYS: _req(block[k] == cycle.get(k), f"STRATEGY_LABEL_MISMATCH: {k}")
    items = block[items_key]
    _req(isinstance(items, list) and 1 <= len(items) <= 2 and all(isinstance(i, dict) for i in items), "STRATEGY_ITEM_COUNT")
    _req([i.get("role") for i in items] in STRATEGY_ROLES, "STRATEGY_ROLES"); return items

def validate_strategy_block(name: str, block, cycle: dict) -> None:
    _req(name in STRATEGY_NAMES and isinstance(block, dict), "STRATEGY_BLOCK_INVALID")
    if "unavailable" in block:
        _req(set(block) == {"unavailable"} and isinstance(t := block["unavailable"], str) and t.strip() and len(t) <= STRATEGY_UNAVAILABLE_MAX, "STRATEGY_UNAVAILABLE_INVALID"); return
    _req(name != "cc", "STRATEGY_CC_BLOCK_MUST_BE_UNAVAILABLE")
    spot, dte = _finite_number(cycle.get("spot"), "spot"), cycle.get("dte")
    _req(isinstance(dte, int) and not isinstance(dte, bool) and dte >= 0, "INVALID_DTE")
    days, band, model = rules.effective_days(dte), rules.CONSERVATIVE_DELTA_BAND, _cycle_delta_model(cycle)
    _req(model is not None, "VALID_COMMON_DELTA_MODEL_REQUIRED")
    history = cycle.get("historical_volatility") if _history_evidence_valid(cycle) else None
    if name == "csp":
        items = _strategy_label(block, cycle, "suggestions")
        for item in items:
            _exact(item, STRATEGY_CSP_KEYS, "CSP_SHAPE")
            leg = _strategy_leg({k: item[k] for k in STRATEGY_LEG_KEYS}, buy=False, spot=spot, put=True, band=band, code="CSP", dte=dte, model=model, history=history)
            _agree_map(item, {"premium_per_contract": leg["limit"] * 100, "cash_required": leg["strike"] * 100, "annualized_yield": leg["limit"] / leg["strike"] * 365 / days,
                              "breakeven": leg["strike"] - leg["limit"], "downside_buffer": 1 - leg["strike"] / spot}, "CSP")
        _req(len(items) != 2 or items[1]["strike"] > items[0]["strike"], "CSP_BALANCED_NOT_HIGHER"); return
    items = _strategy_label(block, cycle, "items", ("put",))
    put = _strategy_leg(block["put"], buy=True, spot=spot, put=True, band=rules.PROTECTIVE_PUT_DELTA_BAND, code="COLLAR_PUT", dte=dte, model=model, history=history)
    for item in items:
        _exact(item, STRATEGY_COLLAR_KEYS, "COLLAR_SHAPE")
        call = _strategy_leg(item["call"], buy=False, spot=spot, put=False, band=band, code="COLLAR_CALL", dte=dte, model=model, history=history)
        net = call["limit"] - put["limit"]
        _agree_map(item, {"net_premium_per_share": net, "max_loss_per_share": spot - put["strike"] - net,
                          "max_gain_per_share": call["strike"] - spot + net, "break_even": spot - net, "worst_case_net_per_share": call["bid"] - put["ask"]}, "COLLAR")
    _req(len(items) != 2 or items[1]["call"]["strike"] < items[0]["call"]["strike"], "COLLAR_BALANCED_NOT_LOWER")

def validate_strategies(cycle: dict) -> None:
    strategies, suggestions = cycle.get("strategies"), cycle.get("suggestions")
    _req(isinstance(strategies, dict) and strategies and set(strategies) <= set(STRATEGY_NAMES), "STRATEGIES_INVALID")
    _req(suggestions != [] or isinstance(strategies.get("cc"), dict), "STRATEGY_CC_UNAVAILABLE_REQUIRED")
    _req(suggestions == [] or "cc" not in strategies, "STRATEGY_CC_PRESENT_WITH_SUGGESTIONS")
    for name, block in strategies.items(): validate_strategy_block(name, block, cycle)
    _req(not (suggestions == [] and cycle.get("quote_observation") is None and all("unavailable" in strategies.get(n, {"unavailable": ""}) for n in ("csp", "collar"))), "COVERED_CALL_SUGGESTION_COUNT")

def degrade_bad_strategy_blocks(cycle):
    if not isinstance(cycle, dict) or "strategies" not in cycle: return cycle
    out, strategies = dict(cycle), cycle["strategies"]
    if not isinstance(strategies, dict): del out["strategies"]; return out
    kept = {}
    for name, block in strategies.items():
        if name not in STRATEGY_NAMES: continue
        try: validate_strategy_block(name, block, cycle); kept[name] = block
        except (MarketProductValidationError, TypeError, ValueError, KeyError, AttributeError, OverflowError):
            if name != "cc": kept[name] = {"unavailable": STRATEGY_DEGRADED_TEXT}
    if kept: out["strategies"] = kept
    else: del out["strategies"]
    return out

def _validate_observation(obs: dict, cycle: dict, spot: float, dte: int, annual_days: int, period: str | None) -> None:
    _req(period == "monthly" and cycle.get("suggestions") == [] and "middle_suggestion" not in cycle, "MONTHLY_OBSERVATION_NOT_A_STRATEGY")
    _exact(obs, ("kind", "strike", "bid", "ask", "last", "annualized_yield", "oi", "volume"), "MONTHLY_OBSERVATION_SHAPE")
    _req(obs["kind"] in ("TWO_SIDED", "NO_TWO_SIDED"), "MONTHLY_OBSERVATION_SHAPE")
    strike = _finite_number(obs["strike"], "observation.strike")
    _req(strike > spot > 0 and strike == round(strike, 2) and dte >= 0, "MONTHLY_OBSERVATION_STRIKE_DTE")
    _req(all(obs[n] is None or (type(obs[n]) is int and obs[n] >= 0) for n in ("oi", "volume")), "MONTHLY_OBSERVATION_LIQUIDITY")
    if obs["kind"] == "TWO_SIDED":
        bid, ask = _finite_number(obs["bid"], "observation.bid"), _finite_number(obs["ask"], "observation.ask")
        _req(0 < bid <= ask and obs["last"] is None, "MONTHLY_OBSERVATION_TWO_SIDED"); price = bid
    else:
        _req(obs["bid"] is None and obs["ask"] is None, "MONTHLY_OBSERVATION_NOT_TWO_SIDED")
        price = None if obs["last"] is None else _finite_number(obs["last"], "observation.last")
        _req(price is None or price > 0, "MONTHLY_OBSERVATION_LAST")
    if price is None: _req(obs["annualized_yield"] is None, "MONTHLY_OBSERVATION_ANNUALIZED")
    else: _agree_map(obs, {"annualized_yield": price / spot * 365 / annual_days}, "MONTHLY_OBSERVATION_ANNUALIZED", suffix="")
    if "strategies" in cycle: validate_strategies(cycle)

def validate_covered_call_cycle(cycle: dict, evaluated_at: str | datetime | None = None, document_at: str | datetime | None = None,
                                period: str | None = None, *, allow_previous_session: bool = False) -> None:
    _req(isinstance(cycle, dict) and cycle.get("strategy") == "COVERED_CALL", "COVERED_CALL_CYCLE_INVALID")
    carried = allow_previous_session and cycle.get("quote_basis") == CARRIED_QUOTE_BASIS
    _req(cycle.get("currency") in ("USD", "SEK") and cycle.get("multiplier") == 100 and (cycle.get("quote_basis") == "delayed" or carried), "COVERED_CALL_CONTRACT_TERMS_INVALID")
    _req(not carried or (evaluated_at is not None and cycle.get("currency") == "USD" and isinstance(cycle.get("asof_date"), str)), "CARRIED_QUOTE_US_CAPTURE_REQUIRED")
    _req(str(cycle.get("source", "")).strip() and str(cycle.get("provenance", "")).startswith("https://"), "MISSING_QUOTE_PROVENANCE")
    ts_str = str(cycle.get("timestamp", "")).strip(); _req(ts_str and ISO_INSTANT_RE.match(ts_str) and ts_str.endswith("Z"), "INVALID_QUOTE_TIMESTAMP")
    dt, eval_dt = _parse_utc(ts_str, "INVALID_QUOTE_TIMESTAMP"), _parse_utc(evaluated_at, "INVALID_EVALUATION_TIMESTAMP", default_now=True)
    _req(dt <= eval_dt, "FUTURE_TIMESTAMP_REJECTED")  # type: ignore[operator]
    _req((eval_dt - dt).total_seconds() <= (CARRIED_MAX_AGE_SECONDS if carried else 5 * 3600), "STALE_TIMESTAMP_REJECTED")  # type: ignore[operator]
    _req(not carried or rules.us_regular_session_open(dt), "CARRIED_QUOTE_CAPTURE_NOT_IN_SESSION")  # type: ignore[arg-type]
    if document_at is not None and (doc_dt := _parse_utc(document_at, "INVALID_DOCUMENT_TIMESTAMP")):
        _req((dt - doc_dt).total_seconds() <= 300, "ROW_TIMESTAMP_LATER_THAN_DOCUMENT")  # type: ignore[operator]
    history_valid, model = _history_evidence_valid(cycle), _cycle_delta_model(cycle)
    _req("historical_volatility" not in cycle or history_valid, "INVALID_HISTORICAL_VOLATILITY_EVIDENCE")
    _req("delta_model" not in cycle or model is not None, "INVALID_COMMON_DELTA_MODEL")
    venue, source_day = ("STOCKHOLM" if cycle.get("currency") == "SEK" else "US"), None
    if "source_quote_date" in cycle:
        source_day, cap_day = _strict_date(cycle["source_quote_date"], "INVALID_SOURCE_QUOTE_DATE"), rules.exchange_date(dt, venue)  # type: ignore[arg-type]
        _req(source_day <= cap_day and source_day <= rules.exchange_date(eval_dt, venue), "FUTURE_SOURCE_QUOTE_DATE")  # type: ignore[arg-type]
        _req((cap_day - source_day).days <= 4, "STALE_SOURCE_QUOTE_DATE")
    dte = cycle.get("dte"); _req(isinstance(dte, int) and not isinstance(dte, bool) and 0 <= dte <= 60, "INVALID_DTE")
    if period is not None and (bucket := PERIOD_DTE_BUCKETS.get(period)) is not None: _req(bucket[0] <= dte <= bucket[1], "DTE_OUTSIDE_PERIOD_BUCKET")
    try: expiry = datetime.strptime(str(cycle.get("expiry")), "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except ValueError as err: raise MarketProductValidationError("INVALID_EXPIRY_FORMAT") from err
    _req(expiry.date() >= eval_dt.date(), "EXPIRED_CONTRACT_REJECTED")  # type: ignore[union-attr]
    if evaluated_at and carried:
        today = rules.exchange_date(eval_dt.astimezone(timezone.utc), "US")  # type: ignore[union-attr]
        _req(not (expiry.date() < today or (expiry.date() == today and not rules.expiry_day_open(eval_dt.astimezone(timezone.utc), "US"))),  # type: ignore[union-attr]
             "EXPIRY_DAY_SESSION_CLOSED" if expiry.date() == today else "EXPIRED_CONTRACT_REJECTED")
    elif evaluated_at:
        _req(abs((expiry.date() - eval_dt.date()).days - dte) <= 1, "EXPIRY_DTE_INCONSISTENT")  # type: ignore[union-attr]
        _req(dte != 0 or rules.expiry_day_open(eval_dt.astimezone(timezone.utc), venue), "EXPIRY_DAY_SESSION_CLOSED")  # type: ignore[union-attr]
    if (asof_raw := cycle.get("asof_date")) is not None:
        asof = _strict_date(asof_raw, "INVALID_ASOF_DATE"); _req((expiry.date() - asof).days == dte, "ASOF_DTE_INCONSISTENT")
        _req(abs((asof - dt.date()).days) <= 1, "ASOF_DATE_NOT_NEAR_TIMESTAMP")  # type: ignore[union-attr]
        _req(source_day is None or source_day <= asof, "SOURCE_QUOTE_DATE_AFTER_ASOF")
        expected_week = rules.weekly_week_for(expiry.date(), asof); _req(period != "weekly" or expected_week is not None, "DTE_OUTSIDE_PERIOD_BUCKET")
        _req(cycle.get("weekly_week") is None or cycle.get("weekly_week") == expected_week, "WEEKLY_WEEK_INCONSISTENT")
    _req(cycle.get("weekly_week") is None or (cycle.get("weekly_week") in (rules.WEEK_CURRENT, rules.WEEK_NEXT) and period != "monthly"), "INVALID_WEEKLY_WEEK")
    friday = rules.third_friday(expiry.year, expiry.month); shifted, on_friday = friday - timedelta(days=4) <= expiry.date() < friday, expiry.date() == friday
    if (monthly_rule := cycle.get("monthly_rule")) is not None:
        _req(monthly_rule in rules.MONTHLY_RULES and period != "weekly", "INVALID_MONTHLY_RULE")
        _req((on_friday or shifted) and (monthly_rule != rules.MONTHLY_RULE_THIRD_FRIDAY or on_friday) and (monthly_rule != rules.MONTHLY_RULE_HOLIDAY_SHIFT or shifted), "MONTHLY_RULE_INCONSISTENT")
    _req("monthly_nonstandard" not in cycle, "MONTHLY_UNPROVEN_EXPIRY")
    _req(period != "monthly" or on_friday or (monthly_rule in (rules.MONTHLY_RULE_HOLIDAY_SHIFT, rules.MONTHLY_RULE_LATER_LISTED) and shifted), "MONTHLY_UNPROVEN_EXPIRY")
    spot, annual_days = _finite_number(cycle.get("spot"), "spot"), rules.effective_days(dte)
    if (obs := cycle.get("quote_observation")) is not None: _validate_observation(obs, cycle, spot, dte, annual_days, period); return
    suggestions = cycle.get("suggestions")
    _req(isinstance(suggestions, list) and (1 <= len(suggestions) <= 2 or (not suggestions and "strategies" in cycle)), "COVERED_CALL_SUGGESTION_COUNT")
    _req(all(isinstance(i, dict) for i in suggestions), "COVERED_CALL_SUGGESTION_SHAPE")
    _req([i.get("role") for i in suggestions] in ([], ["HIGH_STRIKE"], ["HIGH_STRIKE", "BALANCED"]), "COVERED_CALL_ROLES")
    def check_item(item: dict) -> float:
        strike = _finite_number(item.get("strike"), "strike"); _, _, exp_mid, limit = _execution_quote(item, buy=False, code="COVERED_CALL")
        _req(strike > spot > 0, "COVERED_CALL_STRIKE_NOT_OUT_OF_THE_MONEY"); _req(strike == round(strike, 2), "COVERED_CALL_STRIKE_NOT_CENT_EXACT")
        _req(abs(_finite_number(item.get("mid"), "mid") - exp_mid) <= 0.001, "COVERED_CALL_PRICES_INCONSISTENT")
        _agree_map(item, {"premium_per_contract": limit * 100, "period_yield": limit / spot, "annualized_yield": limit / spot * 365 / annual_days, "upside_to_strike": strike / spot - 1}, "COVERED_CALL")
        delta = item.get("delta"); _req(delta is None or 0 <= _finite_number(delta, "delta") <= 1, "INVALID_DELTA_RANGE")
        _req(item.get("role") != "HIGH_STRIKE" or (delta is not None and _finite_number(delta, "delta") <= MAX_HIGH_STRIKE_DELTA), "COVERED_CALL_HIGH_STRIKE_DELTA_ABOVE_LIMIT")
        _req(item.get("delta_basis") in STRATEGY_DELTA_BASES, "INVALID_DELTA_BASIS")
        band = (0.0, MAX_HIGH_STRIKE_DELTA) if item.get("role") == "HIGH_STRIKE" else None
        _req(model is not None and side_math.model_leg_consistent(item, model, cycle.get("historical_volatility") if history_valid else None, spot, dte, put=False, band=band), "COVERED_CALL_SIDE_DELTA_MODEL_INCONSISTENT")
        _req(item.get("iv") is None or _finite_number(item["iv"], "iv") > 0, "INVALID_IMPLIED_VOLATILITY")
        for k in ("oi", "volume", "spread_pct"): _req((val := item.get(k)) is None or _finite_number(val, k) >= 0, f"INVALID_LIQUIDITY_FIELD: {k}")
        return strike
    for item in suggestions: check_item(item)
    _req(len(suggestions) != 2 or suggestions[0]["strike"] > suggestions[1]["strike"], "COVERED_CALL_HIGH_STRIKE_NOT_HIGHER")
    if (middle := cycle.get("middle_suggestion")) is not None:
        _req(isinstance(middle, dict), "COVERED_CALL_MIDDLE_SHAPE"); _req(len(suggestions) == 2, "COVERED_CALL_MIDDLE_NEEDS_TWO_NEIGHBOURS")
        _req(middle.get("role") == "MIDDLE", "COVERED_CALL_MIDDLE_ROLE"); _req(suggestions[0]["strike"] > check_item(middle) > suggestions[1]["strike"], "COVERED_CALL_MIDDLE_NOT_BETWEEN")
    if "strategies" in cycle: validate_strategies(cycle)
    else: _req(suggestions, "COVERED_CALL_SUGGESTION_COUNT")
    _req(not carried or has_two_sided_recommendations(cycle), "CARRIED_QUOTE_TWO_SIDED_REQUIRED")

def coverage_instant(value) -> bool:
    if not isinstance(value, str) or len(value) not in (20, 24) or _COVERAGE_INSTANT.fullmatch(value) is None: return False
    try: datetime.strptime(value[:19], "%Y-%m-%dT%H:%M:%S"); return True
    except ValueError: return False

def validate_options_coverage_document(doc: dict) -> None:
    pat = lambda v, rx: isinstance(v, str) and rx.fullmatch(v) is not None
    def plist(v, rx, hi, code): _req(isinstance(v, list) and 1 <= len(v) <= hi and all(pat(i, rx) for i in v), code); return v
    base = ("schema", "generated_at", "purpose", "options_link", "catalog_summary", "providers", "jurisdictions", "local_capabilities", "observed", "data_completeness", "notes")
    ver = isinstance(doc, dict) and doc.get("schema") == "v213-options-coverage-v2"
    _exact(doc, (*base, "catalog_version") if ver else base, "COVERAGE_SCHEMA_INVALID")
    _req(doc["schema"] in (COVERAGE_SCHEMA, "v213-options-coverage-v2") and doc["purpose"] == COVERAGE_PURPOSE and doc["data_completeness"] == "NOT_REAUDITED" and coverage_instant(doc["generated_at"]), "COVERAGE_HEADER_INVALID")
    _req(not ver or pat(doc["catalog_version"], re.compile(r"sha256:[0-9a-f]{64}")), "COVERAGE_CATALOG_VERSION_INVALID")
    if (link := doc["options_link"]) is not None:
        _exact(link, ("key", "sha256", "utf8_bytes"), "COVERAGE_LINK_INVALID")
        _req(link["key"] == COVERAGE_OPTIONS_KEY and pat(link["sha256"], _COVERAGE_HEX) and type(link["utf8_bytes"]) is int and 1 <= link["utf8_bytes"] <= 1_900_000, "COVERAGE_LINK_INVALID")
    summary = _exact(doc["catalog_summary"], ("catalog_provider_count", "public_admitted_provider_count", "production_provider_selected"), "COVERAGE_SUMMARY_INVALID")
    _req(all(type(summary[k]) is int and 0 <= summary[k] <= 32 for k in ("catalog_provider_count", "public_admitted_provider_count")) and type(summary["production_provider_selected"]) is bool, "COVERAGE_SUMMARY_INVALID")
    notes = doc["notes"]
    _req(isinstance(notes, list) and len(notes) <= 8 and len(set(notes)) == len(notes) and all(isinstance(n, str) and n in COVERAGE_NOTES for n in notes), "COVERAGE_NOTES_INVALID")
    _req(all(isinstance(doc[k], list) and len(doc[k]) <= lim for k, lim in (("providers", 32), ("jurisdictions", 32), ("local_capabilities", 8), ("observed", 64))), "COVERAGE_BOUNDS_INVALID")
    pids, expected = [], {}
    for r in doc["providers"]:
        _exact(r, ("provider_id", "name", "authority", "jurisdictions", "data_roles", "rights_status", "rights_reviewed_at", "adapter_status", "runtime_enabled", "line_quote_eligible", "public_admission", "declared"), "COVERAGE_PROVIDER_INVALID")
        plist(r["jurisdictions"], _COVERAGE_CODE, 8, "COVERAGE_PROVIDER_INVALID"); plist(r["data_roles"], _COVERAGE_ID, 8, "COVERAGE_PROVIDER_INVALID")
        _req(r["rights_reviewed_at"] is None or core.iso_date(r["rights_reviewed_at"]) is not None, "COVERAGE_PROVIDER_INVALID")
        _req(pat(r["provider_id"], _COVERAGE_ID) and all(isinstance(r[k], str) and 1 <= len(r[k]) <= 120 and not any(ord(c) < 32 for c in r[k]) for k in ("name", "authority"))
             and r["rights_status"] in _COVERAGE_RIGHTS and r["adapter_status"] in _COVERAGE_ADAPTERS and type(r["runtime_enabled"]) is bool
             and type(r["line_quote_eligible"]) is bool and r["public_admission"] in ("ADMITTED", "NOT_ADMITTED") and r["declared"] == "CATALOG_DECLARED_UNVERIFIED", "COVERAGE_PROVIDER_INVALID")
        pids.append(r["provider_id"])
        for c in r["jurisdictions"]:
            if r["provider_id"] not in (ids := expected.setdefault(c, [])): ids.append(r["provider_id"])
    _req(len(set(pids)) == len(pids), "COVERAGE_PROVIDER_INVALID"); _req(summary["catalog_provider_count"] == len(doc["providers"]), "COVERAGE_SUMMARY_INVALID")
    for r in doc["jurisdictions"]:
        _exact(r, ("code", "provider_ids", "catalog_provider_count"), "COVERAGE_JURISDICTION_INVALID")
        ids = plist(r["provider_ids"], _COVERAGE_ID, 32, "COVERAGE_JURISDICTION_INVALID")
        _req(pat(r["code"], _COVERAGE_CODE) and r["catalog_provider_count"] == len(ids) and type(r["catalog_provider_count"]) is int, "COVERAGE_JURISDICTION_INVALID")
    _req([(r["code"], r["provider_ids"]) for r in doc["jurisdictions"]] == sorted(expected.items()), "COVERAGE_JURISDICTION_INVALID")
    for r in doc["local_capabilities"]:
        _exact(r, ("market", "capability", "status"), "COVERAGE_LOCAL_INVALID")
        _req(pat(r["market"], re.compile(r"[A-Z]{2,12}")) and r["capability"] == "COVERED_CALL_DELAYED_LOCAL_CANDIDATE" and r["status"] == "LOCAL_UNADMITTED_NO_CATALOG_IDENTITY", "COVERAGE_LOCAL_INVALID")
    for r in doc["observed"]:
        _exact(r, ("provider_id", "jurisdiction", "venue", "instrument_kind", "quote_basis", "publication_scope", "cycle_count", "ticker_key_count", "quote_as_of_max"), "COVERAGE_OBSERVED_INVALID")
        _req(pat(r["provider_id"], _COVERAGE_ID) and pat(r["jurisdiction"], _COVERAGE_CODE) and pat(r["venue"], _COVERAGE_VENUE)
             and r["instrument_kind"] == "equity_option" and r["quote_basis"] == "delayed" and r["publication_scope"] == "public_line_quote"
             and type(r["cycle_count"]) is int and 1 <= r["cycle_count"] <= 100000 and type(r["ticker_key_count"]) is int and 1 <= r["ticker_key_count"] <= 100000
             and coverage_instant(r["quote_as_of_max"]), "COVERAGE_OBSERVED_INVALID")

def main():
    if len(sys.argv) < 2 or not (fp := Path(sys.argv[1])).exists():
        print("Usage: validate_v213_market_products.py <path_to_json>" if len(sys.argv) < 2 else f"File not found: {sys.argv[1]}"); sys.exit(1)
    data = json.loads(fp.read_text("utf-8"))
    try:
        if isinstance(data, dict) and data.get("title") == "TOP5產業總覽": validate_macro_overview(data); print("Macro overview validation PASSED.")
        elif isinstance(data, list) and data and "strategy_id" in data[0]:
            for card in data: validate_educational_strategy(card)
            print(f"Educational strategies validation PASSED ({len(data)} cards).")
        elif isinstance(data, dict) and "bid" in data and "ask" in data: validate_option_quote(data); print("Option quote validation PASSED.")
        else: print("Unknown product structure; skipping.")
    except MarketProductValidationError as e: print(f"Validation FAILED: {e}"); sys.exit(1)

if __name__ == "__main__": main()
