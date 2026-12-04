#!/usr/bin/env python3
"""Previous-session carry-forward for covered-call suggestions (quote basis previous_session_last)."""
from __future__ import annotations
import copy, json, os, re
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterable
import option_recommendation_rules as rules, options_core as core, public_options_provider_gate as option_rights
from validate_v213_market_products import CARRIED_MAX_AGE_SECONDS, CARRIED_QUOTE_BASIS, MarketProductValidationError, has_two_sided_recommendations, validate_covered_call_cycle, validate_strategies

ROOT = Path(__file__).resolve().parents[1]
STATE_SCHEMA, STATE_FILE_NAME, STATE_ENV, MAX_STATE_BYTES = "v213-options-carry-v1", "options_carry_forward.json", "V213_OPTIONS_CARRY_STATE", 8_000_000
PERIODS, NO_TWO_SIDED_REASON, CARRIED_PROVIDER_ID = ("weekly", "monthly"), "所選到期無有效雙邊報價", "yahoo_finance_option_chain"
TICKER_RE = re.compile(r"^[A-Z0-9][A-Z0-9\-]{0,15}$")
CYCLE_KEYS = frozenset({"ticker", "strategy", "expiry", "dte", "spot", "currency", "multiplier", "quote_basis", "timestamp", "source", "provenance", "rights_status", "provider_id", "jurisdiction", "venue", "instrument_kind", "publication_scope", "suggestions", "middle_suggestion", "asof_date", "weekly_week", "monthly_rule", "strategies", "source_quote_date", "historical_volatility", "delta_model"})
REQUIRED_CYCLE_KEYS = CYCLE_KEYS - {"middle_suggestion", "weekly_week", "monthly_rule", "strategies", "source_quote_date", "historical_volatility"}
SUGGESTION_KEYS = frozenset({"role", "strike", "bid", "ask", "mid", "limit_price", "premium_per_contract", "period_yield", "annualized_yield", "upside_to_strike", "delta", "delta_basis", "iv", "oi", "volume", "spread_pct"})
_instant, _iso = core.parse_utc_instant, core.iso_utc

def default_state_path(output: Path | None = None) -> Path:
    override = os.environ.get(STATE_ENV, "").strip()
    return Path(override) if override else (Path(output).parent if output is not None else ROOT / "data" / "cache") / STATE_FILE_NAME

def _closed_shape(cycle: Any) -> bool:
    if not isinstance(cycle, dict) or not REQUIRED_CYCLE_KEYS <= set(cycle) <= CYCLE_KEYS: return False
    suggestions = cycle.get("suggestions")
    items = [*(suggestions if isinstance(suggestions, list) else []), *([cycle["middle_suggestion"]] if "middle_suggestion" in cycle else [])]
    return (bool(items) or isinstance(cycle.get("strategies"), dict)) and all(isinstance(i, dict) and set(i) == SUGGESTION_KEYS for i in items)

def _stored_cycle_ok(ticker: str, period: str, cycle: Any, now: datetime) -> bool:
    try:
        if period not in PERIODS or not isinstance(ticker, str) or not TICKER_RE.fullmatch(ticker) or not _closed_shape(cycle): return False
        if cycle["ticker"] != ticker or cycle["quote_basis"] != "delayed" or cycle["provider_id"] != CARRIED_PROVIDER_ID: return False
        if not isinstance(cycle["timestamp"], str) or not cycle["timestamp"].endswith("Z"): return False
        captured = _instant(cycle["timestamp"])
        if not rules.us_regular_session_open(captured) or not 0 <= (now - captured).total_seconds() <= CARRIED_MAX_AGE_SECONDS: return False
        today, expiry = rules.exchange_date(now, "US"), date.fromisoformat(cycle["expiry"])
        if expiry < today or (expiry == today and not rules.expiry_day_open(now, "US")): return False
        validate_covered_call_cycle(cycle, evaluated_at=captured, document_at=cycle["timestamp"], period=period)
        return has_two_sided_recommendations(cycle)
    except (MarketProductValidationError, KeyError, TypeError, ValueError, AttributeError, OverflowError): return False

def load_state(path: Path, now: datetime) -> dict[str, dict[str, dict[str, Any]]]:
    try:
        if path.stat().st_size > MAX_STATE_BYTES: return {}
        doc = json.loads(path.read_bytes().decode("utf-8"))
    except (OSError, ValueError): return {}
    if not isinstance(doc, dict) or set(doc) != {"schema", "generated_at", "cycles"} or doc["schema"] != STATE_SCHEMA or not isinstance(doc["cycles"], dict): return {}
    state: dict[str, dict[str, dict[str, Any]]] = {}
    for ticker, per_period in doc["cycles"].items():
        if isinstance(per_period, dict):
            for period, cycle in per_period.items():
                if _stored_cycle_ok(ticker, period, cycle, now): state.setdefault(ticker, {})[period] = cycle
    return state

class CarryForward:
    def __init__(self, path: Path | None = None, *, policy: Any | None = None) -> None:
        self.path, self._policy = (Path(path) if path is not None else default_state_path()), policy
        self.cycles: dict[str, dict[str, dict[str, Any]]] = {}; self.dirty = self._loaded = False
        self.summary = {"state_entries": 0, "captured": 0, "carried": 0}

    def _policy_for(self, now: datetime) -> Any:
        if self._policy is None: self._policy = option_rights.load_public_option_policy(today=now.astimezone(timezone.utc).date())
        return self._policy

    def load(self, now: datetime) -> None:
        self.cycles = load_state(self.path, now); self._loaded = True
        self.summary["state_entries"] = sum(len(per) for per in self.cycles.values())

    def capture(self, options: dict[str, Any], now: datetime) -> int:
        if not self._loaded: self.load(now)
        before = copy.deepcopy(self.cycles)
        for ticker in list(self.cycles):
            for period in list(self.cycles[ticker]):
                if not _stored_cycle_ok(ticker, period, self.cycles[ticker][period], now): del self.cycles[ticker][period]
            if not self.cycles[ticker]: del self.cycles[ticker]
        captured, policy = 0, self._policy_for(now)
        if rules.us_regular_session_open(now):
            for ticker, per_period in options.items():
                if not isinstance(per_period, dict): continue
                for period in PERIODS:
                    if (isinstance(c := per_period.get(period), dict) and "unavailable" not in c and c.get("provider_id") == CARRIED_PROVIDER_ID
                            and option_rights.public_option_cycle_admission(c, policy) is None and _stored_cycle_ok(ticker, period, c, now)):
                        self.cycles.setdefault(ticker, {})[period] = copy.deepcopy(c); captured += 1
        self.dirty = self.dirty or self.cycles != before; self.summary["captured"] = captured; return captured

    def _carried(self, ticker: str, period: str, expiry: str, now: datetime) -> dict[str, Any] | None:
        captured = self.cycles.get(ticker, {}).get(period)
        if captured is None or captured.get("expiry") != expiry or not _stored_cycle_ok(ticker, period, captured, now): return None
        carried = copy.deepcopy(captured); carried["quote_basis"] = CARRIED_QUOTE_BASIS
        for block in (carried.get("strategies") or {}).values():
            if isinstance(block, dict) and "quote_basis" in block: block["quote_basis"] = CARRIED_QUOTE_BASIS
        try:
            if option_rights.public_option_cycle_admission(carried, self._policy_for(now)) is not None: return None
            validate_covered_call_cycle(carried, evaluated_at=now, document_at=_iso(now), period=period, allow_previous_session=True)
            return carried
        except (MarketProductValidationError, TypeError, ValueError, KeyError, AttributeError, OverflowError): return None

    def apply(self, options: dict[str, Any], health: Iterable[dict[str, Any]], now: datetime) -> int:
        if not self._loaded: self.load(now)
        carried = 0
        for item in health:
            if not (isinstance(item, dict) and item.get("venue") == "US" and item.get("status") == "READ" and item.get("read") is True
                    and item.get("two_sided") is False and item.get("cycle") in PERIODS and isinstance(item.get("expiry"), str) and isinstance(item.get("underlying"), str)): continue
            ticker, period = item["underlying"], item["cycle"]
            per_period = options.get(ticker)
            if not isinstance(live := (per_period.get(period) if isinstance(per_period, dict) else None), dict): continue
            ordinary = set(live) == {"unavailable"} and NO_TWO_SIDED_REASON in str(live["unavailable"])
            strategies, no_live = live.get("strategies"), not live.get("strategies")
            if isinstance(strategies, dict) and strategies and all(isinstance(b, dict) and "unavailable" in b for b in strategies.values()):
                try: validate_strategies(live); no_live = True
                except MarketProductValidationError: continue
            observational = (period == "monthly" and live.get("quote_basis") == "delayed" and isinstance(live.get("quote_observation"), dict)
                             and live["quote_observation"].get("kind") == "NO_TWO_SIDED" and live.get("suggestions") == [] and no_live)
            if (ordinary or observational) and (replacement := self._carried(ticker, period, item["expiry"], now)) is not None:
                per_period[period] = replacement; carried += 1
        self.summary["carried"] = carried; return carried

    def update(self, options: dict[str, Any], health: Iterable[dict[str, Any]], now: datetime) -> dict[str, int]:
        self.load(now); self.capture(options, now); self.apply(options, list(health), now); return dict(self.summary)

    def save(self, now: datetime) -> bool:
        if not self.dirty: return False
        try: core.atomic_write_json(self.path, {"schema": STATE_SCHEMA, "generated_at": _iso(now), "cycles": self.cycles}, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        except (OSError, ValueError): return False
        self.dirty = False; return True
