#!/usr/bin/env python3
"""TAIFEX dataset 11320 (DailyMarketReportOpt) daily options EOD -> local observation JSON; workbench-only, never a live quote."""
from __future__ import annotations
import argparse, json, platform, re, ssl, sys
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any
SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path: sys.path.insert(0, str(SCRIPT_DIR))  # python -I leaves the script directory off sys.path
import core_primitives as cp  # noqa: E402
SOURCE, URL, MAX_BYTES, MAX_ROWS, TAIPEI = "taifex_options_eod", "https://openapi.taifex.com.tw/v1/DailyMarketReportOpt", 24_000_000, 60000, timezone(timedelta(hours=8))
FIELDS = frozenset({"Date", "Contract", "ContractMonth(Week)", "StrikePrice", "CallPut", "Open", "High", "Low", "Close", "Volume", "SettlementPrice", "OpenInterest", "BestBid", "BestAsk", "HistoricalHigh", "HistoricalLow", "TradingHalt", "TradingSession"})
PRICES, TEXT = ("Open", "High", "Low", "Close", "SettlementPrice", "BestBid", "BestAsk", "HistoricalHigh", "HistoricalLow"), ("Date", "Contract", "ContractMonth(Week)", "CallPut", "TradingSession", "TradingHalt")  # TEXT: the fixed-width export pads these; number() strips its own input, StrikePrice stays verbatim
CALL_PUT, SESSIONS, HALT = {"買權": "call", "賣權": "put"}, {"一般": "REGULAR", "盤後": "AFTER_HOURS"}, {"": "NOT_REPORTED", "是": "HALTED", "否": "NOT_HALTED"}
ATTRIBUTION = {"provider": "臺灣期貨交易所", "dataset": "選擇權每日交易行情", "dataset_url": "https://data.gov.tw/dataset/11320", "dataset_version": None, "license": "政府資料開放授權條款-第1版", "license_url": "https://data.gov.tw/license", "notice": "依原始開放資料再製；未獲資料提供機關背書。"}
# The daily export carries no multiplier, expiry day, currency, Greeks or executable quote: none is inferred; sessions stay distinct, OI is never summed.
FIXED = {"record_type": "exchange_option_eod", "source_id": SOURCE, "provider_id": "taifex_public_options", "source_url": URL, "origin": "taifex.com.tw", "venue": "TAIFEX", "open_interest_not_additive_across_sessions": True, "quote_time": None, "feed_type": "END_OF_DAY", "price_unit_status": "UNRESOLVED_CONTRACT_SPEC", "currency": None, "contract_multiplier": None, "expiration_date": None, "actual_dte": None, "delta": None, "publication_eligible": False, "line_quote_eligible": False, "executable_quote": False}
def number(raw: str, *, integer: bool = False, positive: bool = False) -> float | int | None:
    if (text := raw.strip()) in ("", "-", "--", "---"): cp.req(not positive, "TAIFEX_EOD_REQUIRED_NUMBER"); return None
    cp.req(re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", text) is not None, "TAIFEX_EOD_INVALID_NUMBER"); value = Decimal(text)
    cp.req(value <= 2**53 - 1 and not (positive and value <= 0) and not (integer and value != value.to_integral_value()), "TAIFEX_EOD_INVALID_NUMBER")
    return int(value) if integer else float(value)
def parse(rows: Any, retrieved: datetime, content_sha256: str) -> list[dict[str, Any]]:
    """All-or-nothing: one unexpected row refuses the whole batch with a fixed TAIFEX_EOD_* code, never provider text."""
    cp.req(isinstance(rows, list) and 1 <= len(rows) <= MAX_ROWS, "TAIFEX_EOD_INVALID_ROWS"); today, items, seen, days = retrieved.astimezone(TAIPEI).date(), [], set(), set()
    for row in rows:
        cp.req(isinstance(row, dict) and set(row) == FIELDS, "TAIFEX_EOD_SCHEMA_CHANGED"); cp.req(all(isinstance(v, str) and len(v) <= 64 for v in row.values()), "TAIFEX_EOD_INVALID_FIELD_TYPE")
        row = row | {k: row[k].strip() for k in TEXT}; raw_day, code, series, strike_text = row["Date"], row["Contract"], row["ContractMonth(Week)"], row["StrikePrice"]
        cp.req(re.fullmatch(r"[0-9]{8}", raw_day) is not None and (day := cp.parse_iso_day(f"{raw_day[:4]}-{raw_day[4:6]}-{raw_day[6:]}")) is not None, "TAIFEX_EOD_INVALID_DATE"); days.add(day); cp.req(0 <= (today - day).days <= 7, "TAIFEX_EOD_DATE_OUT_OF_RANGE"); cp.req(len(days) == 1, "TAIFEX_EOD_MIXED_DATES")
        cp.req(re.fullmatch(r"[A-Z0-9]{1,12}", code) is not None and re.fullmatch(r"[0-9]{6}(?:[WF][1-5])?", series) is not None and 1 <= int(series[4:6]) <= 12, "TAIFEX_EOD_INVALID_CONTRACT")
        cp.req(row["CallPut"] in CALL_PUT and row["TradingSession"] in SESSIONS and row["TradingHalt"] in HALT, "TAIFEX_EOD_UNKNOWN_ENUM")
        strike, kind, session, p = number(strike_text, positive=True), CALL_PUT[row["CallPut"]], SESSIONS[row["TradingSession"]], {k: number(row[k]) for k in PRICES}
        cp.req((key := (code, series, Decimal(strike_text.strip()), kind, session)) not in seen, "TAIFEX_EOD_DUPLICATE_CONTRACT_SESSION"); seen.add(key)
        hi, lo, bid, ask = p["High"], p["Low"], p["BestBid"], p["BestAsk"]; ohlc = (p["Open"], hi, lo, p["Close"]); cp.req(all(v is None for v in ohlc) or (None not in ohlc and lo <= p["Open"] <= hi and lo <= p["Close"] <= hi), "TAIFEX_EOD_INCONSISTENT_OHLC")  # a no-trade bar is all "-"; a half-empty bar is corrupt
        items.append({**FIXED, "contract_code": code, "contract_month_week": series, "option_type": kind, "strike": strike, "strike_source_text": strike_text, "trade_date": day.isoformat(), "trading_session": session,
                      "trading_halt_status": HALT[row["TradingHalt"]], "open": p["Open"], "high": hi, "low": lo, "last_trade_price": p["Close"], "settlement_price": p["SettlementPrice"], "last_best_bid": bid, "last_best_ask": ask,
                      "volume_contracts": number(row["Volume"], integer=True), "open_interest_contracts": number(row["OpenInterest"], integer=True), "age_calendar_days": (today - day).days,
                      "quote_status": "NO_POSITIVE_TWO_SIDED_OBSERVATION" if not (bid and ask) else "CROSSED_EOD_OBSERVATION" if bid > ask else "UNTIMED_EOD_OBSERVATION",
                      "attribution": {**ATTRIBUTION, "data_date": day.isoformat(), "source_year": day.year}, "retrieved_at": retrieved.isoformat(), "content_sha256": content_sha256})
    return items
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__); ap.add_argument("--fetch", action="store_true", required=True, help="explicitly authorize the public network read"); ap.add_argument("--source", choices=(SOURCE,), required=True); ap.add_argument("--output", type=Path, required=True); args = ap.parse_args(argv)
    try:  # fail closed: any refusal exits 1 and leaves the last good output untouched
        body = cp.make_https_getter(allowed_hosts={"openapi.taifex.com.tw"}, headers={"User-Agent": "InvestorIntelligence-PublicRSS/1.0", "Accept": "application/json"}, max_bytes=MAX_BYTES, use_certifi=True, exc_cls=ValueError)(URL)
        items = parse(json.loads(body.decode("utf-8-sig"), object_pairs_hook=cp._no_dup_pairs), datetime.now(timezone.utc), cp.sha256_hex(body)); runtime = {"python": platform.python_version(), "openssl": ssl.OPENSSL_VERSION, "transport": "CERTIFI" if "certifi" in sys.modules else "SYSTEM"}
        cp.atomic_write_json(args.output, {"schema_version": 1, "status": "OK", "mode": "LOCAL_PUBLIC_SOURCE_OBSERVATIONS", "runtime": runtime, "publication_eligible": False, "sources": [{"source_id": SOURCE, "status": "OK", "record_count": len(items), "warnings": []}], "items": items}, indent=2, newline=True)
    except Exception as exc:
        print(json.dumps({"status": "FAILED", "source_id": SOURCE, "failure_code": msg if re.fullmatch(r"[A-Z][A-Z0-9_:]+", msg := str(exc)) else type(exc).__name__}), file=sys.stderr); return 1
    print(json.dumps({"status": "OK", "source_id": SOURCE, "record_count": len(items), "trade_date": items[0]["trade_date"], "transport": runtime["transport"]})); return 0
if __name__ == "__main__": raise SystemExit(main())
