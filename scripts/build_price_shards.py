#!/usr/bin/env python3
"""Delayed daily prices for every listing the stock lookup can resolve."""
from __future__ import annotations

import argparse, csv, hashlib, http.client, io, json, re, sys, time, urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
import nasdaq_open
from core_primitives import atomic_write_bytes, finite_float, parse_utc_iso, sha256_hex

ROOT, OUTPUT, IDENTITY = Path(__file__).resolve().parents[1], Path(__file__).resolve().parents[1] / "data/cache/price_shards_latest.json", Path(__file__).resolve().parents[1] / "data/cache/identity_shards_latest.json"
YAHOO_URL, YAHOO_MARKETS, YAHOO_MINIMUM, YAHOO_BATCH = "https://finance.yahoo.com/", {"JAPAN": {"TSE": "T"}, "KOREA": {"KRX": "KS", "KOSDAQ": "KQ"}}, {"JAPAN": 2000, "KOREA": 1200}, 400
SCHEMA, USER_AGENT = "v213-price-shard-v1", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) InvestorIntelligence public price directory"
FEEDS = {"nasdaq-us-screener": ("US", "https://api.nasdaq.com/api/screener/stocks?tableonly=true&download=true"), "twse-day-all": ("TAIWAN", "https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL"),
         "tpex-daily-close": ("TAIWAN", "https://www.tpex.org.tw/openapi/v1/tpex_mainboard_daily_close_quotes"),
         "nasdaq-stockholm-main": ("SWEDEN", "https://api.nasdaq.com/api/nordic/screener/shares?category=MAIN_MARKET&tableonly=false&market=STO"),
         "nasdaq-stockholm-first-north": ("SWEDEN", "https://api.nasdaq.com/api/nordic/screener/shares?category=FIRST_NORTH&tableonly=false&market=STO"),
         "euronext-equities": ("EUROPE", "https://live.euronext.com/en/pd_es/data/stocks/download?mics=dm_all_stock&initialLetter=&fe_type=csv&fe_decimal_separator=.&fe_date_format=d%2Fm%2FY"),
         "lse-main-market": ("UK", "https://api.londonstockexchange.com/api/v1/components/refresh#markets=MAINMARKET"), "lse-aim": ("UK", "https://api.londonstockexchange.com/api/v1/components/refresh#markets=AIM")}
US_ASOF_URL, OPTIONAL_FEEDS = "https://api.nasdaq.com/api/screener/stocks?tableonly=true&limit=1", {"lse-main-market", "lse-aim"}
MINIMUM_ROWS = {"nasdaq-us-screener": 3000, "twse-day-all": 800, "tpex-daily-close": 600, "nasdaq-stockholm-main": 250, "nasdaq-stockholm-first-north": 150, "euronext-equities": 800, "lse-main-market": 800, "lse-aim": 400}
EURONEXT_VENUES = {"Euronext Paris": "EURONEXT PARIS", "Euronext Growth Paris": "EURONEXT PARIS", "Euronext Amsterdam": "EURONEXT AMSTERDAM", "Euronext Brussels": "EURONEXT BRUSSELS", "Euronext Growth Brussels": "EURONEXT BRUSSELS", "Euronext Milan": "BORSA ITALIANA", "Euronext Growth Milan": "BORSA ITALIANA"}
MONTHS = {m: i for i, m in enumerate(("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"), 1)}
Fetch, LSE_API, LSE_COMPONENT = Callable[[str], bytes], "https://api.londonstockexchange.com/api/v1/components/refresh", "block_content:9524a5dd-7053-4f7a-ac75-71d12db796b4"
class PriceShardError(RuntimeError): pass

def lse_post(url: str) -> bytes:
    body = {"path": "live-markets/market-data-dashboard/price-explorer", "parameters": "",
            "components": [{"componentId": LSE_COMPONENT, "parameters": f"markets={url.split('#markets=', 1)[1]}&categories=EQUITY&page=0&size=3000"}]}
    req = urllib.request.Request(LSE_API, data=json.dumps(body).encode("utf-8"), method="POST", headers={"User-Agent": USER_AGENT, "Content-Type": "application/json", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r: return r.read()  # noqa: S310

def lse_rows(raw: bytes) -> list[dict[str, Any]]:
    for comp in json.loads(raw.decode("utf-8")):
        for item in comp.get("content") or []:
            if item.get("name") == "priceexplorersearch": return list(item["value"]["content"])
    raise ValueError("LSE_PRICE_EXPLORER_MISSING")

def http_get(url: str) -> bytes:
    if url.startswith(LSE_API): return lse_post(url)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json, text/csv, */*"})
    for attempt in range(3):
        try:
            with nasdaq_open.opener_for(url)(req, timeout=120) as r: return r.read()  # noqa: S310
        except http.client.IncompleteRead:
            if attempt == 2: raise
            time.sleep(3)
    raise AssertionError("unreachable")

def number(value: Any) -> float | None:
    return finite_float(str(value if value is not None else "").replace("$", "").replace(",", "").replace("%", "").strip())
roc_date = lambda v: f"{int(m.group(1)) + 1911:04d}-{m.group(2)}-{m.group(3)}" if (m := re.fullmatch(r"(\d{2,3})(\d{2})(\d{2})", str(v or "").strip())) else None
pct_from_change = lambda close, change: None if close is None or change is None or close - change <= 0 else round(change / (close - change) * 100, 3)
stated_date = lambda text: f"{m.group(3)}-{MONTHS[m.group(1)]:02d}-{int(m.group(2)):02d}" if (m := re.search(r"([A-Z][a-z]{2})\s+(\d{1,2}),\s+(\d{4})", str(text or ""))) and m.group(1) in MONTHS else None

def parse_feed(feed: str, raw: bytes, retrieved: str, asof_hint: str | None = None) -> dict[str, list[Any]]:
    rows: dict[str, list[Any]] = {}
    if feed == "nasdaq-us-screener":
        data = json.loads(raw.decode("utf-8"))["data"]; asof = stated_date(data.get("asOf") or data.get("asof") or "") or asof_hint
        for r in data["rows"]:
            sym, px = str(r.get("symbol") or "").strip().upper().replace("/", ".").replace("^", "-"), number(r.get("lastsale"))
            if sym and px and px > 0: rows[sym] = [px, number(r.get("pctchange")), asof, "USD"]
    elif feed in ("twse-day-all", "tpex-daily-close"):
        ck, pk = ("Code", "ClosingPrice") if feed == "twse-day-all" else ("SecuritiesCompanyCode", "Close")
        for r in json.loads(raw.decode("utf-8")):
            close, chg = number(r.get(pk)), number(r.get("Change"))
            if r.get(ck) and close and close > 0: rows[str(r[ck]).strip()] = [close, pct_from_change(close, chg), roc_date(r.get("Date")), "TWD"]
    elif feed.startswith(("nasdaq-stockholm", "lse-")):
        src, sk, pk, chgk, fk, fval, dflt = ((json.loads(raw.decode("utf-8"))["data"]["instrumentListing"]["rows"], "symbol", "lastSalePrice", "percentageChange", "assetClass", "SHARES", "SEK")
                                             if feed.startswith("nasdaq-stockholm") else (lse_rows(raw), "tidm", "lastprice", "percentualchange", "category", "EQUITY", "GBX"))
        for r in src:
            sym, px = str(r.get(sk) or "").strip().upper(), number(r.get(pk))
            if sym and px and px > 0 and str(r.get(fk) or fval).upper() == fval: rows[sym] = [px, number(r.get(chgk)), None, str(r.get("currency") or dflt)]
    elif feed == "euronext-equities":
        for r in csv.reader(io.StringIO(raw.decode("utf-8-sig", "replace")), delimiter=";"):
            if len(r) >= 15 and r[3] in EURONEXT_VENUES and r[2].strip() and (px := number(r[13]) or number(r[8])) and px > 0:
                day = re.fullmatch(r"(\d{2})/(\d{2})/(\d{4})", r[14].strip()[:10])
                rows[f"{EURONEXT_VENUES[r[3]]}|{r[2].strip().upper()}"] = [px, None, f"{day.group(3)}-{day.group(2)}-{day.group(1)}" if day else None, r[4].strip() or "EUR"]
    return rows

def build(fetch: Fetch = http_get, now: datetime | None = None) -> dict[str, Any]:
    now = now or datetime.now(timezone.utc); stamp = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    shards: dict[str, dict[str, Any]] = {}; failed: list[str] = []; skipped: list[str] = []
    for feed, (market, url) in FEEDS.items():
        bucket = skipped if feed in OPTIONAL_FEEDS else failed
        try:
            raw, hint = fetch(url), None
            if feed == "nasdaq-us-screener":
                try: hint = stated_date(json.loads(fetch(US_ASOF_URL).decode("utf-8"))["data"].get("asof") or "")
                except Exception: hint = None
            parsed = parse_feed(feed, raw, stamp, hint)
        except Exception as err: bucket.append(f"{feed}:{type(err).__name__}"); continue
        if len(parsed) < MINIMUM_ROWS[feed]: bucket.append(f"{feed}:TOO_SMALL:{len(parsed)}"); continue
        shard = shards.setdefault(market, {"schema": SCHEMA, "market": market, "generated_at": stamp, "sources": [], "rows": {}})
        idx = len(shard["sources"]); shard["sources"].append({"id": feed, "url": url, "retrieved_at": stamp, "sha256": sha256_hex(raw), "rows": len(parsed)})
        for k, r in parsed.items(): shard["rows"].setdefault(k, [*r, idx])
    for feed in [*failed, *skipped]: shards.pop(FEEDS[feed.split(":", 1)[0]][0], None)
    if not shards: raise PriceShardError("PRICE_FEEDS_ALL_FAILED " + ",".join([*failed, *skipped]))
    return {"schema": SCHEMA, "generated_at": stamp, "failed": failed, "skipped_optional_feeds": skipped, "shards": shards}

def yahoo_symbols(identity: Path = IDENTITY) -> dict[str, dict[str, str]]:
    doc = json.loads(identity.read_bytes().decode("utf-8")); out = {m: {} for m in YAHOO_MARKETS}; variants: dict[tuple[str, str], list[list[Any]]] = {}
    for sh in doc["symbol_shards"].values():
        for r in sh["rows"]: variants.setdefault((r[1], r[0]), []).append(r)
    for (venue, sym), rs in variants.items():
        mkt = rs[0][2]; suffix = YAHOO_MARKETS.get(mkt, {}).get(venue)
        if suffix and len({r[2] for r in rs}) == 1 and all(r[6] == "COMMON_STOCK" for r in rs): out[mkt][f"{sym}.{suffix}"] = sym
    return out

def yahoo_shard(market: str, symbols: dict[str, str], now: datetime, download: Callable[..., Any] | None = None) -> dict[str, Any] | None:
    if download is None: import yfinance as yf; download = yf.download
    stamp, ccy, rows, names = now.strftime("%Y-%m-%dT%H:%M:%SZ"), ("JPY" if market == "JAPAN" else "KRW"), {}, sorted(symbols)
    for start in range(0, len(names), YAHOO_BATCH):
        batch = names[start:start + YAHOO_BATCH]
        try: close = download(batch, period="7d", interval="1d", group_by="column", threads=True, progress=False, auto_adjust=False)["Close"]
        except Exception: continue
        for y in batch:
            if y not in getattr(close, "columns", []): continue
            s = close[y].dropna()
            if s.empty or not float(s.iloc[-1]) > 0: continue
            last, prior = float(s.iloc[-1]), (float(s.iloc[-2]) if len(s) > 1 else None)
            rows[symbols[y]] = [round(last, 4), round((last / prior - 1) * 100, 3) if prior else None, str(s.index[-1].date()), ccy, 0]
    if len(rows) < YAHOO_MINIMUM[market]: return None
    return {"schema": SCHEMA, "market": market, "generated_at": stamp, "sources": [{"id": "yahoo-daily-close", "url": YAHOO_URL, "retrieved_at": stamp, "sha256": sha256_hex(json.dumps(rows, sort_keys=True)), "rows": len(rows)}], "rows": rows}

def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--output", type=Path, default=OUTPUT); p.add_argument("--if-older-than-hours", type=float, default=0.0); p.add_argument("--yahoo-every-hours", type=float, default=20.0)
    args = p.parse_args(argv); now, prev = datetime.now(timezone.utc), None
    _age = lambda d: (now - parse_utc_iso(d["generated_at"])).total_seconds() / 3600
    try: prev = json.loads(args.output.read_bytes().decode("utf-8")); age = _age(prev)
    except (OSError, ValueError, KeyError, TypeError): age = None
    if age is not None and age < args.if_older_than_hours: print(json.dumps({"status": "SKIPPED_FRESH", "age_hours": round(age, 1)})); return 0
    try: doc = build(now=now)
    except PriceShardError as err: print(json.dumps({"status": "FAILED", "error": str(err)})); return 1
    try: wanted = yahoo_symbols()
    except (OSError, ValueError, KeyError, TypeError): wanted = {}
    for mkt, syms in wanted.items():
        try: k_age = _age(((prev or {}).get("shards") or {}).get(mkt))
        except (TypeError, KeyError, ValueError): k_age = None
        if k_age is not None and k_age < args.yahoo_every_hours: continue
        if sh := yahoo_shard(mkt, syms, now): doc["shards"][mkt] = sh
        else: doc["failed"].append(f"yahoo-{mkt.lower()}:TOO_SMALL")
    for mkt, sh in ((prev or {}).get("shards") or {}).items(): doc["shards"].setdefault(mkt, sh)
    largest = max(len(json.dumps(sh, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) for sh in doc["shards"].values())
    if largest > 1_900_000: print(json.dumps({"status": "FAILED", "error": f"PRICE_SHARD_TOO_LARGE {largest}"})); return 1
    atomic_write_bytes(args.output, json.dumps(doc, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8"), fsync_dir=False)
    print(json.dumps({"status": "OK", "markets": {m: len(s["rows"]) for m, s in doc["shards"].items()}, "failed": doc["failed"], "skipped_optional_feeds": doc["skipped_optional_feeds"], "largest_shard_bytes": largest}))
    return 0 if not doc["failed"] else 2

if __name__ == "__main__": sys.exit(main())
