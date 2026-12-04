#!/usr/bin/env python3
"""Local-only holdings-aware weekly and monthly option quote analysis."""
from __future__ import annotations
import json, logging, math, os, time
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any
import yfinance as yf
import option_recommendation_rules as rules, options_core as core
from local_research_config import DEFAULT_LOCAL_UNIVERSE_PATH, UNIVERSE_ENV, load_research_universe

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)
BASE_DIR = Path(__file__).resolve().parents[1]
CONFIG_DIR, DATA_DIR = BASE_DIR / "config", BASE_DIR / "data" / "cache"
DEFAULT_POLICY_PATH, DEFAULT_PORTFOLIO_PATH, DEFAULT_MARKET_PATH = CONFIG_DIR / "options-policy.json", CONFIG_DIR / "portfolio.local.json", DATA_DIR / "market_latest.json"
DEFAULT_POLICY: dict[str, Any] = {
    "schema_version": 1,
    "periods": {"weekly": {"selection": "calendar_week", "target_dte": 7, "minimum_dte": 0, "maximum_dte": 14},
                "monthly": {"selection": "monthly", "target_dte": rules.MONTHLY_TARGET_DTE, "minimum_dte": rules.MONTHLY_DTE_BUCKET[0], "maximum_dte": rules.MONTHLY_DTE_BUCKET[1]}},
    "covered_call": {"enabled": True, "require_position_shares": 100, "minimum_otm_pct": 0.05, "maximum_otm_pct": 0.20, "maximum_candidates": 3},
    "cash_secured_put": {"enabled": True, "minimum_otm_pct": 0.05, "maximum_otm_pct": 0.20, "maximum_candidates": 3},
    "liquidity": {"require_two_sided_quote": True, "maximum_spread_pct_of_mid": 0.40, "minimum_open_interest": 5, "minimum_volume": 0, "maximum_last_trade_age_days": 7},
    "sell_limit_policy": {"lower_fraction_above_bid": 0.25, "upper_reference": "midpoint", "minimum_tick": 0.01},
}
safe_float, safe_int = core.parse_float, core.safe_int
round_price = lambda value, tick=0.01: None if value is None else round(round(value / (step := 0.01 if tick <= 0 else tick)) * step, 2)
atomic_write_json = lambda path, value: core.atomic_write_json(path, value, indent=2, default=str, ensure_ascii=False, mkstemp_fsync=True)
parse_expiration = lambda value: datetime.strptime(value[:10], "%Y-%m-%d").date()
days_to_expiration = lambda exp, today=None: (parse_expiration(exp) - (today or rules.exchange_date(datetime.now(timezone.utc), "US"))).days
annualized_yield_pct = lambda credit, cap, dte: None if credit is None or credit < 0 or cap <= 0 or dte < 0 else round(credit / cap * (365 / rules.effective_days(dte)) * 100, 2)

def load_json(path: Path, default: Any) -> Any:
    if not path.is_file(): return default
    try: return json.loads(path.read_text("utf-8"))
    except json.JSONDecodeError as exc: raise ValueError(f"Invalid JSON in {path}: {exc}") from exc

def deep_merge(base: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
    out = json.loads(json.dumps(base))
    for k, v in overlay.items(): out[k] = deep_merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out

def load_policy(path: Path = DEFAULT_POLICY_PATH) -> dict[str, Any]:
    core.req(isinstance(doc := load_json(path, {}), dict), "options-policy.json must contain an object")
    return deep_merge(DEFAULT_POLICY, doc)

def load_watchlist(path: Path | None = None) -> list[dict[str, Any]]:
    selected = Path(path) if path is not None else DEFAULT_LOCAL_UNIVERSE_PATH
    return [] if path is None and not selected.is_file() and not os.getenv(UNIVERSE_ENV) else load_research_universe(path)

def normalize_position(item: dict[str, Any], source: str) -> dict[str, Any] | None:
    ticker, shares = str(item.get("ticker") or item.get("symbol") or "").strip().upper(), safe_float(item.get("shares") if "shares" in item else item.get("position"))
    if not ticker or shares is None: return None
    whole = max(0, math.floor(shares))
    return {"ticker": ticker, "market_data_ticker": str(item.get("market_data_ticker") or ticker), "exchange": item.get("exchange"),
            "currency": item.get("currency"), "shares": shares, "whole_shares": whole, "covered_contract_capacity": whole // 100, "source": source, "as_of": item.get("as_of")}

def load_portfolio(path: Path = DEFAULT_PORTFOLIO_PATH) -> dict[str, dict[str, Any]]:
    doc, source = None, "none"
    if raw := os.environ.get("PORTFOLIO_JSON"):
        try: doc, source = json.loads(raw), "environment"
        except json.JSONDecodeError as exc: raise ValueError("PORTFOLIO_JSON is invalid JSON") from exc
    elif path.is_file(): doc, source = load_json(path, {}), "portfolio.local.json"
    if doc is None: return {}
    positions = doc.get("positions") if isinstance(doc, dict) else doc
    core.req(isinstance(positions, list), "Portfolio must contain a positions array")
    return {norm["ticker"]: norm for item in positions if isinstance(item, dict) and (norm := normalize_position(item, source))}

def select_expiration(expirations: list[str], period: dict[str, Any], today: date | None = None) -> tuple[str | None, int | None, str]:
    now_utc = datetime.now(timezone.utc)
    current, day_open, sel = today or rules.exchange_date(now_utc, "US"), (rules.expiry_day_open(now_utc, "US") if today is None else True), period.get("selection")
    if sel in ("calendar_week", "monthly") or period.get("target_dte") == rules.MONTHLY_TARGET_DTE:
        listed: dict[date, str] = {}
        for v in expirations:
            try: listed.setdefault(parse_expiration(v), v)
            except (TypeError, ValueError): continue
        expiry = (choice.expiry if (choice := rules.select_weekly_expiry(listed, current, expiry_day_open_now=day_open)) else None) if sel == "calendar_week" else rules.select_monthly_expiry(listed, current, expiry_day_open_now=day_open)
        return (listed[expiry], (expiry - current).days, "OK") if expiry else (None, None, "NO_EXPIRATION_IN_WINDOW")
    target, lo, hi, candidates = int(period.get("target_dte", 7)), int(period.get("minimum_dte", 1)), int(period.get("maximum_dte", 60)), []
    for v in expirations:
        try:
            if lo <= (dte := days_to_expiration(v, current)) <= hi: candidates.append((dte, v))
        except (TypeError, ValueError): continue
    return (*min(candidates, key=lambda i: (abs(i[0] - target), i[0]))[::-1], "OK") if candidates else (None, None, "NO_EXPIRATION_IN_WINDOW")

def parse_timestamp(value: Any) -> datetime | None:
    if value is None or value == "": return None
    if isinstance(value, datetime): parsed = value
    else:
        try: parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError: return None
    return (parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)

def sell_limit_observation(bid: float | None, ask: float | None, policy: dict[str, Any]) -> dict[str, float | None]:
    tick, frac = safe_float(policy.get("minimum_tick")) or 0.01, 0.25 if (f := safe_float(policy.get("lower_fraction_above_bid"))) is None else min(max(f, 0.0), 1.0)
    if bid is None or ask is None or bid <= 0 or ask < bid: return {"bid_floor": bid, "reference_mid": None, "observed_limit_low": None, "observed_limit_high": None}
    mid = (bid + ask) / 2
    return {"bid_floor": round_price(bid, tick), "reference_mid": round_price(mid, tick), "observed_limit_low": round_price(bid + (ask - bid) * frac, tick), "observed_limit_high": round_price(mid, tick)}

def row_value(row: Any, key: str) -> Any:
    try: return row.get(key)
    except AttributeError:
        try: return row[key]
        except (KeyError, TypeError): return None

def option_observation(row: Any, *, option_type: str, ticker: str, spot: float, expiration: str, dte: int, policy: dict[str, Any], position: dict[str, Any] | None, retrieved_at: str) -> dict[str, Any] | None:
    strike = safe_float(row_value(row, "strike"))
    if strike is None or strike <= 0 or spot <= 0: return None
    bid, ask, last = safe_float(row_value(row, "bid")), safe_float(row_value(row, "ask")), safe_float(row_value(row, "lastPrice"))
    vol, oi, iv = safe_int(row_value(row, "volume")), safe_int(row_value(row, "openInterest")), safe_float(row_value(row, "impliedVolatility"))
    last_trade, two_sided = parse_timestamp(row_value(row, "lastTradeDate")), bid is not None and ask is not None and bid > 0 and ask >= bid
    mid, spread = ((bid + ask) / 2, ask - bid) if two_sided else (None, None)  # type: ignore[operator]
    spread_pct, age_days = (spread / mid if spread is not None and mid and mid > 0 else None), ((datetime.now(timezone.utc) - last_trade).total_seconds() / 86400 if last_trade is not None else None)
    is_call = option_type == "call"; dist_pct, capital, pmap = (strike / spot - 1 if is_call else 1 - strike / spot), (spot if is_call else strike), {"bid": bid, "mid": mid, "ask": ask}
    yields, liq = {k: annualized_yield_pct(v, capital, dte) for k, v in pmap.items()}, policy.get("liquidity", {})
    max_spread, min_oi, min_vol, max_age = safe_float(liq.get("maximum_spread_pct_of_mid")), safe_int(liq.get("minimum_open_interest")), safe_int(liq.get("minimum_volume")), safe_float(liq.get("maximum_last_trade_age_days"))
    reasons = [m for c, m in ((bool(liq.get("require_two_sided_quote", True)) and not two_sided, "No valid two-sided BID/ASK quote"),
                              (max_spread is not None and (spread_pct is None or spread_pct > max_spread), "Bid/ask spread exceeds policy"),
                              (oi < min_oi, f"Open interest below {min_oi}"), (vol < min_vol, f"Volume below {min_vol}"),
                              (max_age is not None and age_days is not None and age_days > max_age, "Last trade is stale")) if c]
    spread_q = max(0.0, 1.0 - spread_pct / max_spread) if spread_pct is not None and max_spread and max_spread > 0 else 0.0
    rank = round(spread_q * 35 + min(oi / 100.0, 1.0) * 20 + min(vol / 50.0, 1.0) * 10 + min((yields["bid"] or 0.0) / 100.0, 1.0) * 20 + min(max(dist_pct, 0.0) / 0.20, 1.0) * 15, 2)
    cov_cap, iv_pct = safe_int((position or {}).get("covered_contract_capacity")), (round(iv * 100, 2) if iv is not None else None)
    return {"ticker": ticker, "option_type": option_type, "contract_symbol": row_value(row, "contractSymbol"), "expiration": expiration, "actual_dte": dte,
            "strike": round(strike, 4), "spot": round(spot, 4), "distance_from_spot_pct": round(dist_pct * 100, 2), "bid": round_price(bid), "ask": round_price(ask),
            "midpoint": round_price(mid), "last": round_price(last), "spread": round_price(spread), "spread_pct_of_mid": round(spread_pct * 100, 2) if spread_pct is not None else None,
            "volume": vol, "open_interest": oi, "implied_volatility_pct": iv_pct, "delta": None, "delta_status": "NOT_SUPPLIED_BY_YFINANCE",
            "last_trade_at": last_trade.isoformat() if last_trade else None, "last_trade_age_days": round(age_days, 2) if age_days is not None else None,
            "retrieved_at": retrieved_at, "quote_source": "yfinance", "quote_delay_status": "THIRD_PARTY_DELAY_UNKNOWN", "two_sided_quote": two_sided,
            "liquidity_pass": not reasons, "liquidity_reasons": reasons, "quote_quality_rank": rank, "sell_limit_observation": sell_limit_observation(bid, ask, policy.get("sell_limit_policy", {})),
            "annualized_yield_pct": yields, "effective_sale_price": {k: round(strike + v, 2) if v is not None else None for k, v in pmap.items()} if is_call else None,
            "put_break_even": None if is_call else {k: round(strike - v, 2) if v is not None else None for k, v in pmap.items()},
            "cash_secured_put_cash_requirement": None if is_call else round(strike * 100, 2), "position_shares": safe_float((position or {}).get("shares")),
            "covered_contract_capacity": cov_cap, "coverage_status": ("COVERED" if cov_cap >= 1 else "NOT_COVERED_OR_UNKNOWN") if is_call else "NOT_APPLICABLE",
            "premium": round_price(mid if mid is not None else bid if bid is not None else last), "annualized_yield_pct_mid": yields.get("mid"), "implied_vol": iv_pct}

def candidate_rows(frame: Any, *, option_type: str, ticker: str, spot: float, expiration: str, dte: int, policy: dict[str, Any], position: dict[str, Any] | None, retrieved_at: str) -> list[dict[str, Any]]:
    cfg = policy.get("covered_call" if option_type == "call" else "cash_secured_put", {})
    lo, hi = safe_float(cfg.get("minimum_otm_pct")) or 0.05, safe_float(cfg.get("maximum_otm_pct")) or 0.20
    if frame is None or getattr(frame, "empty", True): return []
    obs_list: list[dict[str, Any]] = []
    for _, row in frame.iterrows():
        strike = safe_float(row_value(row, "strike"))
        if strike is not None and ((spot * (1 + lo) <= strike <= spot * (1 + hi)) if option_type == "call" else (spot * (1 - hi) <= strike <= spot * (1 - lo))):
            if obs := option_observation(row, option_type=option_type, ticker=ticker, spot=spot, expiration=expiration, dte=dte, policy=policy, position=position, retrieved_at=retrieved_at):
                obs_list.append(obs)
    obs_list.sort(key=lambda i: (bool(i.get("liquidity_pass")), float(i.get("quote_quality_rank") or 0), int(i.get("open_interest") or 0)), reverse=True)
    return obs_list

def summarized_candidates(observations: list[dict[str, Any]], maximum: int, *, require_covered: bool = False) -> dict[str, Any]:
    eligible = [i for i in observations if i.get("liquidity_pass") and (not require_covered or int(i.get("covered_contract_capacity") or 0) >= 1)]
    return {"status": "OK" if eligible else "NO_ELIGIBLE_LIQUID_CONTRACT", "recommended_candidates": eligible[:maximum], "all_window_observations": observations, "eligible_count": len(eligible), "window_observation_count": len(observations)}

def get_option_suggestion(ticker: str, current_price: float, *, policy: dict[str, Any] | None = None, position: dict[str, Any] | None = None, yf_ticker: str | None = None) -> dict[str, Any]:
    policy, sym, retrieved_at = policy or load_policy(), yf_ticker or ticker, datetime.now(timezone.utc).isoformat()
    base: dict[str, Any] = {"schema_version": 2, "ticker": ticker, "provider_symbol": sym, "current_price": current_price, "retrieved_at": retrieved_at,
                            "quote_source": "yfinance", "quote_delay_status": "THIRD_PARTY_DELAY_UNKNOWN",
                            "position": position or {"ticker": ticker, "shares": None, "whole_shares": None, "covered_contract_capacity": 0, "source": "unavailable"}, "periods": {}, "suggestions": {}}
    try: instrument = yf.Ticker(sym); expirations = list(instrument.options or [])
    except Exception as exc: logger.warning("Options expiration fetch failed for %s: %s", ticker, exc); return {**base, "status": "PROVIDER_ERROR", "error": str(exc)}
    if not expirations: return {**base, "status": "NO_LISTED_OPTIONS"}
    any_period = False
    for pname, ppolicy in policy.get("periods", {}).items():
        expiration, dte, exp_status = select_expiration(expirations, ppolicy)
        if not expiration or dte is None: base["periods"][pname] = {"status": exp_status, "target_dte": ppolicy.get("target_dte")}; continue
        try: chain = instrument.option_chain(expiration)
        except Exception as exc: base["periods"][pname] = {"status": "CHAIN_PROVIDER_ERROR", "expiration": expiration, "actual_dte": dte, "error": str(exc)}; continue
        calls = candidate_rows(chain.calls, option_type="call", ticker=ticker, spot=current_price, expiration=expiration, dte=dte, policy=policy, position=position, retrieved_at=retrieved_at)
        puts = candidate_rows(chain.puts, option_type="put", ticker=ticker, spot=current_price, expiration=expiration, dte=dte, policy=policy, position=position, retrieved_at=retrieved_at)
        csum = summarized_candidates(calls, safe_int(policy.get("covered_call", {}).get("maximum_candidates")) or 3, require_covered=True)
        psum = summarized_candidates(puts, safe_int(policy.get("cash_secured_put", {}).get("maximum_candidates")) or 3)
        base["periods"][pname] = {"status": "OK", "target_dte": ppolicy.get("target_dte"), "expiration": expiration, "actual_dte": dte, "covered_call": csum, "cash_secured_put": psum}
        any_period = True
        base["suggestions"][pname] = {"sell_call": (csum["recommended_candidates"] or [None])[0], "sell_put": (psum["recommended_candidates"] or [None])[0],
                                      "covered_call_candidates": csum["recommended_candidates"], "cash_secured_put_candidates": psum["recommended_candidates"]}
    base["status"] = "OK" if any_period else "NO_USABLE_EXPIRATION_OR_CHAIN"
    return base

def load_market_prices(path: Path = DEFAULT_MARKET_PATH) -> dict[str, float]:
    doc = load_json(path, [])
    return {t: p for i in doc if isinstance(i, dict) and (t := str(i.get("ticker") or "").upper()) and (p := safe_float(i.get("current_price"))) and p > 0} if isinstance(doc, list) else {}

def fetch_all_options(*, watchlist_path: Path | None = None, portfolio_path: Path = DEFAULT_PORTFOLIO_PATH, market_path: Path = DEFAULT_MARKET_PATH, policy_path: Path = DEFAULT_POLICY_PATH, output_dir: Path = DATA_DIR) -> list[dict[str, Any]]:
    policy, watchlist, portfolio, prices = load_policy(policy_path), load_watchlist(watchlist_path), load_portfolio(portfolio_path), load_market_prices(market_path)
    metadata = {str(i.get("ticker") or "").upper(): i for i in watchlist if i.get("ticker")}
    tickers = list(dict.fromkeys([*metadata, *portfolio]))
    core.req(tickers, "Local option analysis requires an ignored research universe or local portfolio")
    results: list[dict[str, Any]] = []
    for idx, ticker in enumerate(tickers, start=1):
        pos = portfolio.get(ticker)
        sym = str(pos["market_data_ticker"]) if pos and pos.get("market_data_ticker") else str(metadata.get(ticker, {}).get("market_data_ticker") or ticker)
        if not (price := prices.get(ticker)):
            try: price = safe_float(yf.Ticker(sym).fast_info.last_price)
            except Exception as exc: logger.warning("Underlying quote failed for %s: %s", ticker, exc)
        if not price or price <= 0: results.append({"schema_version": 2, "ticker": ticker, "provider_symbol": sym, "status": "NO_UNDERLYING_PRICE", "position": pos}); continue
        logger.info("[%d/%d] %s @ %.2f, covered capacity=%d", idx, len(tickers), ticker, price, int((pos or {}).get("covered_contract_capacity") or 0))
        results.append(get_option_suggestion(ticker, price, policy=policy, position=pos, yf_ticker=sym)); time.sleep(1.0)
    output_dir.mkdir(parents=True, exist_ok=True)
    atomic_write_json(output_dir / f"options_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.json", results)
    atomic_write_json(output_dir / "options_latest.json", results)
    logger.info("Option observations saved for %d symbols", len(results))
    return results

def main() -> int:
    for r in fetch_all_options():
        print(f"{r.get('ticker', 'N/A')}: {r.get('status', 'UNKNOWN')}")
        for period, v in (r.get("periods") or {}).items():
            print(f"  {period}: {v.get('status')} expiry={v.get('expiration')} dte={v.get('actual_dte')}")
            for skey in ("covered_call", "cash_secured_put"):
                cands = (v.get(skey) or {}).get("recommended_candidates") or []
                print(f"    {skey}: {(v.get(skey) or {}).get('status')} ({len(cands)} candidates)")
                for i in cands: print("      strike={strike} bid={bid} ask={ask} mid={midpoint} spread={spread_pct_of_mid}% OI={open_interest} volume={volume}".format(**i))
    return 0

if __name__ == "__main__": raise SystemExit(main())
