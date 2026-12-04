#!/usr/bin/env python3
"""Build a public-only development option snapshot through an explicit closed DTO."""
from __future__ import annotations
import argparse, json, logging, time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import yfinance as yf
import corporate_actions, options_core as core
from fetch_options import CONFIG_DIR, DATA_DIR, DEFAULT_MARKET_PATH, DEFAULT_POLICY_PATH, atomic_write_json, get_option_suggestion, load_market_prices, load_policy, safe_float

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)
DEFAULT_SYMBOLS_PATH, DEFAULT_OUTPUT_PATH, MAX_PUBLIC_CANDIDATES = CONFIG_DIR / "line-public-symbols.json", DATA_DIR / "options_public_latest.json", 3
FORBIDDEN_KEYS = {"account", "account_id", "accountid", "acctid", "portfolio", "portfolio_weight", "holding", "holdings", "position", "positions", "shares", "whole_shares",
                  "position_quantity", "quantity", "cost_basis", "average_price", "averagecost", "market_value", "realized_pnl", "unrealized_pnl", "daily_pnl", "buying_power", "margin", "cash_balance"}
NEUTRAL_PRIVATE_INPUT_FIELDS = {"position_shares": (None, 0, 0.0), "covered_contract_capacity": (None, 0), "coverage_status": (None, "NOT_COVERED_OR_UNKNOWN", "NOT_APPLICABLE")}
PUBLIC_CANDIDATE_FIELDS = frozenset({"ticker", "option_type", "contract_symbol", "expiration", "actual_dte", "strike", "spot", "distance_from_spot_pct", "bid", "ask", "midpoint", "last", "spread",
                                     "spread_pct_of_mid", "volume", "open_interest", "implied_volatility_pct", "delta", "delta_status", "last_trade_at", "last_trade_age_days", "retrieved_at",
                                     "quote_source", "quote_delay_status", "two_sided_quote", "liquidity_pass", "liquidity_reasons", "quote_quality_rank", "sell_limit_observation",
                                     "annualized_yield_pct", "effective_sale_price", "put_break_even", "cash_secured_put_cash_requirement", "premium", "annualized_yield_pct_mid", "implied_vol"})
PUBLIC_CANDIDATE_INPUT_FIELDS = PUBLIC_CANDIDATE_FIELDS.union(NEUTRAL_PRIVATE_INPUT_FIELDS)
BROKER_MARKERS = ("ibkr", "interactive brokers", "client portal", "brokerage", "broker account", "portfolio.local", "private sync", "tenant-private")

def _check_fields(obj: dict[str, Any], allowed: set[str] | frozenset[str], message: str) -> None:
    if unknown := sorted(set(obj).difference(allowed)): raise ValueError(f"{message}: {', '.join(unknown)}")

def load_public_symbols(path: Path = DEFAULT_SYMBOLS_PATH) -> list[dict[str, Any]]:
    if not path.is_file(): raise FileNotFoundError(path)
    doc = json.loads(path.read_text("utf-8"))
    core.req(isinstance(doc, dict), "line-public-symbols.json must contain an object")
    _check_fields(doc, {"schema_version", "owner_watchlist_inheritance", "symbols"}, "line-public-symbols.json has unknown field(s)")
    core.req(doc.get("owner_watchlist_inheritance") is False, "LINE public symbols must not inherit the owner watchlist")
    core.req(isinstance(raw := doc.get("symbols"), list), "line-public-symbols.json must contain a symbols array")
    result, seen = [], set()
    for item in raw:
        if isinstance(item, str): value: dict[str, Any] = {"ticker": item}
        elif isinstance(item, dict): value = dict(item); _check_fields(value, {"ticker", "market_data_ticker", "currency"}, "LINE public symbol has unknown field(s)")
        else: raise ValueError("Each LINE public symbol must be a string or object")
        ticker = str(value.get("ticker") or "").strip().upper()
        core.req(ticker and ticker.replace(".", "").replace("-", "").isalnum(), f"Invalid LINE public ticker: {ticker!r}")
        core.req(ticker not in seen, f"Duplicate LINE public ticker: {ticker}"); seen.add(ticker)
        sym = str(value.get("market_data_ticker") or ticker).strip().upper()
        core.req(sym and sym.replace(".", "").replace("-", "").isalnum(), f"Invalid public market-data ticker: {sym!r}")
        ccy = str(value.get("currency") or "USD").strip().upper()
        core.req(ccy.isalpha() and len(ccy) == 3, f"Invalid public option currency: {ccy!r}")
        result.append({"ticker": ticker, "market_data_ticker": sym, "currency": ccy})
    return result

def _validate_public_value(value: Any, path: str = "$") -> Any:
    if isinstance(value, list): return [_validate_public_value(item, f"{path}[]") for item in value]
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in value.items():
            norm = str(k).replace("-", "_").casefold()
            core.req(norm not in FORBIDDEN_KEYS, f"Private key is forbidden at {path}.{k}")
            core.req(not any(m.replace(" ", "_") in norm for m in BROKER_MARKERS), f"Broker/private key marker at {path}.{k}")
            out[str(k)] = _validate_public_value(v, f"{path}.{k}")
        return out
    if isinstance(value, str): core.req(not any(m in value.casefold() for m in BROKER_MARKERS), f"Broker/private lineage at {path}")
    return value

def _public_candidate(item: dict[str, Any], path: str) -> dict[str, Any]:
    _check_fields(item, PUBLIC_CANDIDATE_INPUT_FIELDS, f"Unknown option candidate field(s) at {path}")
    for key, allowed in NEUTRAL_PRIVATE_INPUT_FIELDS.items():
        core.req(key not in item or item.get(key) in allowed, f"Non-neutral private field at {path}.{key}")
    core.req(str(item.get("quote_source") or "").casefold() == "yfinance", f"LINE public option candidate is not from yfinance at {path}")
    return {k: _validate_public_value(item[k], f"{path}.{k}") for k in PUBLIC_CANDIDATE_FIELDS if k in item}

def _public_observations(raw: Any, path: str) -> dict[str, Any]:
    source = raw if isinstance(raw, dict) else {}
    _check_fields(source, {"status", "recommended_candidates", "all_window_observations", "eligible_count", "window_observation_count"}, f"Unknown option observation group field(s) at {path}")
    observations = obs if isinstance(obs := source.get("all_window_observations"), list) else []
    eligible = [_public_candidate(item, f"{path}.all_window_observations[{idx}]") for idx, item in enumerate(observations) if isinstance(item, dict) and item.get("liquidity_pass") is True]
    return {"status": "OK" if eligible else "NO_ELIGIBLE_LIQUID_QUOTE", "recommended_candidates": eligible[:MAX_PUBLIC_CANDIDATES], "eligible_count": len(eligible), "window_observation_count": len(observations)}

def _base_record(ticker: str, provider_symbol: Any, currency: str, status: str, *, retrieved_at: str | None = None,
                 delay_status: str = "THIRD_PARTY_DELAY_UNKNOWN", eligible: bool = False, periods: dict[str, Any] | None = None, **extra: Any) -> dict[str, Any]:
    return {"schema_version": 1, "ticker": ticker, "provider_symbol": provider_symbol, "currency": currency, **extra, "retrieved_at": retrieved_at or datetime.now(timezone.utc).isoformat(),
            "status": status, "quote_source": "yfinance", "quote_delay_status": delay_status, "provider_scope": "public_only", "line_public_eligible": eligible,
            "ibkr_connected": False, "brokerage_data_included": False, "account_data_included": False, "position_data_included": False, "owner_watchlist_inherited": False,
            "periods": {} if periods is None else periods}

def to_public_record(raw: dict[str, Any], currency: str = "USD") -> dict[str, Any]:
    core.req(str(raw.get("quote_source") or "").casefold() == "yfinance", "LINE public option records must originate from yfinance")
    periods: dict[str, Any] = {}
    if isinstance(raw_periods := raw.get("periods"), dict):
        _check_fields(raw_periods, {"weekly", "monthly"}, "Unknown public option period(s)")
        for pname in ("weekly", "monthly"):
            if not isinstance(praw := raw_periods.get(pname), dict): continue
            _check_fields(praw, {"status", "target_dte", "expiration", "actual_dte", "covered_call", "cash_secured_put"}, f"Unknown {pname} option field(s)")
            period: dict[str, Any] = {k: praw.get(k) for k in ("target_dte", "expiration", "actual_dte")}
            period["status"] = praw.get("status", "UNKNOWN")
            if period["status"] == "OK":
                period["call_observations"] = _public_observations(praw.get("covered_call"), f"$.periods.{pname}.covered_call")
                period["put_observations"] = _public_observations(praw.get("cash_secured_put"), f"$.periods.{pname}.cash_secured_put")
            periods[pname] = period
    return _base_record(str(raw.get("ticker") or "").upper(), raw.get("provider_symbol"), currency, raw.get("status", "UNKNOWN"),
                        retrieved_at=raw.get("retrieved_at"), delay_status=raw.get("quote_delay_status", "THIRD_PARTY_DELAY_UNKNOWN"),
                        eligible=False, periods=periods, current_price=raw.get("current_price"))

failure_record = lambda item, status: _base_record(item["ticker"], item["market_data_ticker"], item["currency"], status, eligible=True, current_price=None)

def build_public_options(*, symbols_path: Path = DEFAULT_SYMBOLS_PATH, market_path: Path = DEFAULT_MARKET_PATH, policy_path: Path = DEFAULT_POLICY_PATH, output_path: Path = DEFAULT_OUTPUT_PATH, sleep_seconds: float = 1.0) -> list[dict[str, Any]]:
    symbols = load_public_symbols(symbols_path)
    core.req(symbols, "LINE public symbol catalog is empty; refusing to inherit owner symbols")
    pending, prices, policy, results = corporate_actions.pending_targets(corporate_actions.load_actions()), load_market_prices(market_path), load_policy(policy_path), []
    for idx, item in enumerate(symbols, start=1):
        ticker, sym = item["ticker"], item["market_data_ticker"]
        if ticker in pending: results.append(failure_record(item, "DEAL_PENDING_TARGET")); continue
        if not (price := prices.get(ticker)):
            try: price = safe_float(yf.Ticker(sym).fast_info.last_price)
            except Exception as exc: logger.warning("Public underlying quote failed for %s: %s", ticker, type(exc).__name__)
        if not price or price <= 0: results.append(_base_record(ticker, sym, item["currency"], "NO_UNDERLYING_PRICE", eligible=False)); continue
        logger.info("[%d/%d] public option snapshot for %s", idx, len(symbols), ticker)
        results.append(to_public_record(get_option_suggestion(ticker, price, policy=policy, position=None, yf_ticker=sym), item["currency"]))
        if sleep_seconds > 0: time.sleep(sleep_seconds)
    atomic_write_json(output_path, results); logger.info("Wrote %d development-only option records to %s; line_public_eligible=false", len(results), output_path); return results

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    for flag, default in (("--symbols", DEFAULT_SYMBOLS_PATH), ("--market", DEFAULT_MARKET_PATH), ("--policy", DEFAULT_POLICY_PATH), ("--output", DEFAULT_OUTPUT_PATH)):
        ap.add_argument(flag, type=Path, default=default)
    ap.add_argument("--sleep", type=float, default=1.0); args = ap.parse_args()
    try: records = build_public_options(symbols_path=args.symbols, market_path=args.market, policy_path=args.policy, output_path=args.output, sleep_seconds=max(0.0, args.sleep))
    except (FileNotFoundError, json.JSONDecodeError, ValueError) as exc: logger.error("LINE public option build failed: %s", exc); return 1
    print(json.dumps({"records": len(records), "output": str(args.output), "provider_scope": "public_only", "line_public_eligible": False, "ibkr_connected": False, "owner_watchlist_inherited": False}, ensure_ascii=False, indent=2))
    return 0

if __name__ == "__main__": raise SystemExit(main())
