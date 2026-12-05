#!/usr/bin/env python3
"""Global identity shards for the LINE stock lookup (contract v213-identity-shard-v2)."""
from __future__ import annotations
import argparse, csv, html, io, json, re, sys, unicodedata, urllib.request, zipfile, xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path
from stat import S_ISREG
from typing import Any, Callable
import nasdaq_open
ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT / "scripts"))
import core_primitives as cp, sec_ticker_cache  # noqa: E402
from global_identity_index import classify_security  # noqa: E402
OUTPUT, ZH_NAMES = ROOT / "data" / "cache" / "identity_shards_latest.json", ROOT / "data" / "cache" / "zh_names_latest.json"; ZH_SOURCES, SCHEMA, NAME_BUCKETS, TOKEN_BUCKETS = {"OFFICIAL", "ZHWIKI", "WIKIDATA_LABEL"}, "v213-identity-shard-v2", 16, 8; IDENTITY_MAX_AGE_DAYS, WEEKLY_REFRESH_HOURS, USER_AGENT = 8, 168.0, "Mozilla/5.0 (InvestorIntelligence public identity directory)"; FEEDS = {    "nasdaq-listed": "https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt", "other-us-listed": "https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt",    "twse-listed": "https://openapi.twse.com.tw/v1/opendata/t187ap03_L", "tpex-listed": "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap03_O",    "nasdaq-stockholm-main": "https://api.nasdaq.com/api/nordic/screener/shares?category=MAIN_MARKET&tableonly=false&market=STO",    "nasdaq-stockholm-first-north": "https://api.nasdaq.com/api/nordic/screener/shares?category=FIRST_NORTH&tableonly=false&market=STO",    "jpx-listed": "https://www.jpx.co.jp/english/markets/statistics-equities/misc/tvdivq0000001vg2-att/data_e.xlsx",    "krx-listed": "https://kind.krx.co.kr/corpgeneral/corpList.do?method=download&searchType=13",    "euronext-equities": "https://live.euronext.com/en/pd_es/data/stocks/download?mics=dm_all_stock&initialLetter=&fe_type=csv&fe_decimal_separator=.&fe_date_format=d%2Fm%2FY",    "lse-main-market": "https://api.londonstockexchange.com/api/v1/components/refresh#markets=MAINMARKET", "lse-aim": "https://api.londonstockexchange.com/api/v1/components/refresh#markets=AIM",    "hkex-listed": "https://www.hkex.com.hk/eng/services/trading/securities/securitieslists/ListOfSecurities.xlsx", "xetra-listed": "https://www.cashmarket.deutsche-boerse.com/resource/blob/1528/493c9874435403284b5333f007891663/data/t7-xetr-allTradableInstruments.csv",    "nse-listed": "https://archives.nseindia.com/content/equities/EQUITY_L.csv", "asx-listed": "https://www.asx.com.au/asx/research/ASXListedCompanies.csv",    "tmx-tsx": "https://www.tsx.com/json/company-directory/search/tsx/.*", "tmx-tsxv": "https://www.tsx.com/json/company-directory/search/tsxv/.*",    "sgx-listed": "https://api.sgx.com/securities/v1.1?excludetypes=bonds", "nasdaq-hel": "https://api.nasdaq.com/api/nordic/screener/shares?category=MAIN_MARKET&tableonly=false&market=HEL",    "nasdaq-cph": "https://api.nasdaq.com/api/nordic/screener/shares?category=MAIN_MARKET&tableonly=false&market=CPH", "nasdaq-ice": "https://api.nasdaq.com/api/nordic/screener/shares?category=MAIN_MARKET&tableonly=false&market=ICE",}
OPTIONAL_FEEDS, US_FEEDS = {"lse-main-market", "lse-aim", "hkex-listed", "xetra-listed", "nse-listed", "asx-listed", "tmx-tsx", "tmx-tsxv", "sgx-listed", "nasdaq-hel", "nasdaq-cph", "nasdaq-ice"}, ("nasdaq-listed", "other-us-listed"); EURONEXT_VENUES = {"Euronext Paris": ("EURONEXT PARIS", "France"), "Euronext Growth Paris": ("EURONEXT PARIS", "France"), "Euronext Amsterdam": ("EURONEXT AMSTERDAM", "Netherlands"), "Euronext Brussels": ("EURONEXT BRUSSELS", "Belgium"), "Euronext Growth Brussels": ("EURONEXT BRUSSELS", "Belgium"), "Euronext Milan": ("BORSA ITALIANA", "Italy"), "Euronext Growth Milan": ("BORSA ITALIANA", "Italy")}; KRX_MARKETS, OTHER_US_VENUES = {"유가": ("KRX", "KOSPI"), "유가증권": ("KRX", "KOSPI"), "코스닥": ("KOSDAQ", "KOSDAQ")}, {"A": "NYSE American", "N": "NYSE", "P": "NYSE Arca", "Z": "Cboe BZX", "V": "IEX"}; MINIMUM_ROWS = {"nasdaq-listed": 3000, "other-us-listed": 3000, "twse-listed": 800, "tpex-listed": 600, "nasdaq-stockholm-main": 250, "nasdaq-stockholm-first-north": 150, "jpx-listed": 3000, "krx-listed": 1500, "euronext-equities": 800, "lse-main-market": 800, "lse-aim": 400, "hkex-listed": 500, "xetra-listed": 300, "nse-listed": 500, "asx-listed": 500, "tmx-tsx": 300, "tmx-tsxv": 300, "sgx-listed": 200, "nasdaq-hel": 50, "nasdaq-cph": 50, "nasdaq-ice": 10}; NORDIC_VENUES = {"nasdaq-hel": ("NASDAQ HELSINKI", "FINLAND", "Finland", "EUR"), "nasdaq-cph": ("NASDAQ COPENHAGEN", "DENMARK", "Denmark", "DKK"), "nasdaq-ice": ("NASDAQ ICELAND", "ICELAND", "Iceland", "ISK")}; _SYMBOL, SEC_FEED, SEC_URL = re.compile(r"^[A-Z0-9][A-Z0-9 .\-]{0,14}$"), "sec-company-tickers-exchange", sec_ticker_cache.ORIGIN; SEC_CACHE, SEC_MAX_BYTES, SEC_MAX_AGE = ROOT / "data" / "cache" / "v21" / "company_tickers_exchange.json", 32 * 1024 * 1024, timedelta(days=7); SEC_VENUES, SEC_FIELDS, Fetch = {"Nasdaq": "NASDAQ", "NYSE": "NYSE"}, ("cik", "name", "ticker", "exchange"), Callable[[str], bytes]; LSE_API, LSE_COMPONENT = "https://api.londonstockexchange.com/api/v1/components/refresh", "block_content:9524a5dd-7053-4f7a-ac75-71d12db796b4"
class IdentityShardError(RuntimeError): pass
def _req(ok, msg, cls=IdentityShardError):
    if not ok: raise cls(msg)
def _try(fn, default=None, exc=Exception):
    try: return fn()
    except exc: return default() if callable(default) else default
def lse_post(url: str) -> bytes:
    mkt = url.split("#markets=", 1)[1]; body = {"path": "live-markets/market-data-dashboard/price-explorer", "parameters": "", "components": [{"componentId": LSE_COMPONENT, "parameters": f"markets={mkt}&categories=EQUITY&page=0&size=3000"}]}
    with urllib.request.urlopen(urllib.request.Request(LSE_API, data=json.dumps(body).encode("utf-8"), method="POST", headers={"User-Agent": USER_AGENT, "Content-Type": "application/json", "Accept": "application/json"}), timeout=120) as resp: return resp.read()
lse_rows = lambda raw: next((list(item["value"]["content"]) for comp in json.loads(raw.decode("utf-8")) for item in comp.get("content") or [] if item.get("name") == "priceexplorersearch"), None) or _req(False, "LSE_PRICE_EXPLORER_MISSING", ValueError)
def http_get(url: str) -> bytes:
    if url.startswith(LSE_API): return lse_post(url)
    with nasdaq_open.opener_for(url)(urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"}), timeout=60) as resp: return resp.read()
normalize_name = lambda name: re.sub(r"\s+", " ", name.strip().lower())
def fnv1a_utf16(text: str) -> int: val = 0x811C9DC5; [(val := ((val ^ int(u[2:4] + u[0:2], 16)) * 0x01000193) & 0xFFFFFFFF) for u in text.encode("utf-16-le").hex(" ", 2).split()]; return val
name_tokens = lambda name: [w for w in re.split(r"[\W_]+", unicodedata.normalize("NFKC", name).lower()) if w]; latin_word = lambda word: all("LATIN" in unicodedata.name(ch, "") for ch in word if ch.isalpha()); leading_name = lambda name: " ".join(w) if (w := name_tokens(name)) and latin_word(w[0]) else ""; token_bucket = lambda word: fnv1a_utf16(word) % TOKEN_BUCKETS; symbol_bucket = lambda sym: sym[:1].upper() if re.fullmatch(r"[A-Z0-9]", sym[:1].upper()) else "_"
def build_token_shards(records: list[list[Any]], stamp: str) -> dict[str, dict[str, Any]]:
    shards, seen = {}, set()
    for row in sorted(records, key=lambda x: (x[0], x[1])):
        for name in {leading_name(row[4]), leading_name(row[5] or "")} - {""}:
            if (name, row[1], row[0]) not in seen: seen.add((name, row[1], row[0])); b = str(token_bucket(name.split(" ", 1)[0])); shards.setdefault(b, {"schema": SCHEMA, "kind": "token", "bucket": b, "generated_at": stamp, "rows": []})["rows"].append([name, symbol_bucket(row[0]), row[0], row[1]])
    [s["rows"].sort() for s in shards.values()]; return shards
def xlsx_rows(raw: bytes) -> list[list[str]]: ns, book = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}", zipfile.ZipFile(io.BytesIO(raw)); shared = ["".join(n.text or "" for n in it.iter(ns + "t")) for it in ET.fromstring(book.read("xl/sharedStrings.xml")).findall(ns + "si")] if "xl/sharedStrings.xml" in book.namelist() else []; return [["".join(n.text or "" for n in c.iter(ns + "t")) if c.get("t") == "inlineStr" else (shared[int(t)] if c.get("t") == "s" and t else t) for c in row.findall(ns + "c") for t in (c.findtext(ns + "v") or "",)] for row in ET.fromstring(book.read("xl/worksheets/sheet1.xml")).iter(ns + "row")]
def parse_feed(feed: str, raw: bytes) -> list[list[Any]]:
    rows: list[list[Any]] = []
    if feed in US_FEEDS: rows = [[sym, "NASDAQ" if feed == "nasdaq-listed" else OTHER_US_VENUES.get((r.get("Exchange") or "").strip().upper(), "OTHER_US"), "US", "United States", name, None, classify_security(name, (r.get("ETF") or "N").strip().upper() == "Y"), "USD"] for r in csv.DictReader(io.StringIO("\n".join(ln for ln in raw.decode("utf-8", "replace").splitlines() if ln and not ln.startswith("File Creation Time"))), delimiter="|") if (sym := (r.get("Symbol") or r.get("ACT Symbol") or "").strip().upper()) and (r.get("Test Issue") or "N").strip().upper() != "Y" for name in ((r.get("Security Name") or "").strip(),)]
    elif feed in ("twse-listed", "tpex-listed"): keys = ("公司代號", "公司名稱", "公司簡稱") if feed == "twse-listed" else ("SecuritiesCompanyCode", "CompanyName", "CompanyAbbreviation"); rows = [[code, "TWSE" if feed == "twse-listed" else "TPEX", "TAIWAN", "Taiwan", full or short, short if short and short != (full or short) else None, "COMMON_STOCK", "TWD"] for r in json.loads(raw.decode("utf-8")) for code, full, short in (tuple(str(r.get(k) or "").strip() for k in keys),) if code]
    elif feed == "jpx-listed": tbl = xlsx_rows(raw); ci, ni, si = (tbl[0].index(k) for k in ("Local Code", "Name (English)", "Section/Products")); rows = [[r[ci].strip().upper(), "TSE", "JAPAN", "Japan", r[ni].strip(), None, "ETF" if "ETF" in (sec := r[si].upper()) else "REVIEW_REQUIRED" if "REIT" in sec or "PRO MARKET" in sec else "COMMON_STOCK", "JPY"] for r in tbl[1:] if len(r) > max(ci, ni, si) and r[ci]]
    elif feed == "krx-listed": rows = [[cs[2].upper(), KRX_MARKETS[cs[1]][0], "KOREA", "Korea", cs[0], cs[0], "COMMON_STOCK", "KRW"] for rh in re.findall(r"<tr>(.*?)</tr>", raw.decode("euc-kr", "replace"), re.S)[1:] if len(cs := [html.unescape(re.sub(r"<[^>]+>", "", c)).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", rh, re.S)]) >= 3 and cs[1] in KRX_MARKETS]
    elif feed == "euronext-equities": rows = [[r[2].strip().upper(), EURONEXT_VENUES[r[3]][0], "EUROPE", EURONEXT_VENUES[r[3]][1], r[0].strip(), None, "COMMON_STOCK", r[4].strip() or "EUR"] for r in csv.reader(io.StringIO(raw.decode("utf-8-sig", "replace")), delimiter=";") if len(r) >= 5 and r[3] in EURONEXT_VENUES and r[0] != "Name"]
    elif feed.startswith("lse-"): rows = [[sym, "LSE", "UK", "United Kingdom", str(r.get("issuername") or r.get("description") or "").strip(), None, "ADR" if re.search(r"\b(GDR|ADR|DEPOSITARY)\b", desc) else "PREFERRED_STOCK" if re.search(r"\bPREF", desc) else "COMMON_STOCK", str(r.get("currency") or "GBX").strip() or "GBX"] for r in lse_rows(raw) for sym, desc in ((str(r.get("tidm") or "").strip().upper(), str(r.get("description") or "").upper()),) if sym and str(r.get("category") or "").upper() == "EQUITY"]
    elif feed == "hkex-listed":
        tbl = xlsx_rows(raw); hi = next(i for i, r in enumerate(tbl) if "Stock Code" in r); hdr = tbl[hi]; ci, ni, cati, ccyi, rmbi = (hdr.index(k) for k in ("Stock Code", "Name of Securities", "Category", "Trading Currency", "RMB Counter"))
        rows = [[code.lstrip("0").zfill(4), "HKEX", "HK", "Hong Kong", name, None, classify_security(name, False), "HKD"] for r in tbl[hi + 1:] if len(r) > max(ci, ni, cati, ccyi) and r[cati].strip() == "Equity" and (r[ccyi].strip().upper() or "HKD") == "HKD" and (code := r[ci].strip()).isdigit() and not (len(code) == 5 and code.startswith("8")) and not (rmbi < len(r) and r[rmbi].strip()) for name in (r[ni].strip(),)]
    elif feed == "xetra-listed":
        lines = raw.decode("utf-8-sig", "replace").splitlines(); hi = next(i for i, ln in enumerate(lines) if ln.startswith("Product Status;"))
        rows = [[sym, "XETRA", "EUROPE", "Germany", name, None, "COMMON_STOCK", (r.get("Currency") or "EUR").strip() or "EUR"] for r in csv.DictReader(io.StringIO("\n".join(lines[hi:])), delimiter=";") if (r.get("Product Status") or "").strip() == "Active" and (r.get("MIC Code") or "").strip() == "XETR" and (r.get("Instrument Type") or "").strip() == "CS" and (sym := (r.get("Mnemonic") or "").strip().upper()) and (name := (r.get("Instrument") or "").strip())]
    elif feed == "nse-listed":
        rows = [[s["SYMBOL"].upper(), "NSE", "INDIA", "India", s["NAME OF COMPANY"], None, "COMMON_STOCK", "INR"] for r in csv.DictReader(io.StringIO(raw.decode("utf-8-sig", "replace"))) for s in ({k.strip(): (v or "").strip() for k, v in r.items() if k},) if s.get("SERIES") in ("EQ", "BE") and s.get("SYMBOL") and s.get("NAME OF COMPANY")]
    elif feed == "asx-listed":
        lines = raw.decode("utf-8-sig", "replace").splitlines(); hi = next(i for i, ln in enumerate(lines) if "ASX code" in ln)
        rows = [[sym, "ASX", "AUSTRALIA", "Australia", name, None, "COMMON_STOCK", "AUD"] for r in csv.DictReader(io.StringIO("\n".join(lines[hi:]))) if (sym := (r.get("ASX code") or "").strip().upper()) and (name := (r.get("Company name") or "").strip())]
    elif feed in ("tmx-tsx", "tmx-tsxv"):
        ven = "TSX" if feed == "tmx-tsx" else "TSXV"; rows = [[sym, ven, "CANADA", "Canada", name, None, classify_security(name, False), "CAD"] for r in (json.loads(raw.decode("utf-8")).get("results") or ()) if isinstance(r, dict) and (sym := str(r.get("symbol") or "").strip().upper()) and (name := str(r.get("name") or "").strip())]
    elif feed == "sgx-listed":
        rows = [[sym, "SGX", "SINGAPORE", "Singapore", name, None, classify_security(name, False), str(r.get("cur") or "SGD").strip() or "SGD"] for r in ((json.loads(raw.decode("utf-8")).get("data") or {}).get("prices") or ()) if isinstance(r, dict) and str(r.get("type") or "").lower() in ("stocks", "equity") and (sym := str(r.get("nc") or "").strip().upper()) and (name := str(r.get("n") or "").strip())]
    else:
        ven, mkt, ctry, d_ccy = NORDIC_VENUES.get(feed, ("NASDAQ STOCKHOLM", "SWEDEN", "Sweden", "SEK")); rows = [[sym, ven, mkt, ctry, str(r.get("fullName") or "").strip(), None, "COMMON_STOCK", str(r.get("currency") or d_ccy).strip() or d_ccy] for r in json.loads(raw.decode("utf-8"))["data"]["instrumentListing"]["rows"] if (sym := str(r.get("symbol") or "").strip().upper()) and str(r.get("assetClass") or "SHARES").upper() == "SHARES"]
    return [[r[0], *r[1:4], r[4][:300], (r[5][:100] if r[5] else None), *r[6:]] for r in rows if _SYMBOL.fullmatch(r[0]) and r[4]]
_sec_cik = lambda v: None if isinstance(v, bool) else (n if (n := v if isinstance(v, int) else (int(v) if isinstance(v, str) and re.fullmatch(r"[0-9]{1,10}", v) else None)) is not None and 0 < n <= 9_999_999_999 else None)
def load_sec_cache(path: Path, now: datetime, minimum: int, *, provenance: dict[str, str] | None = None) -> tuple[bytes, datetime, list[list[Any]], int]:
    try:
        before = path.stat(); _req(S_ISREG(before.st_mode), "IDENTITY_SEC_CACHE_NOT_A_FILE"); _req(before.st_size <= SEC_MAX_BYTES, "IDENTITY_SEC_CACHE_TOO_LARGE")
        with path.open("rb") as fh: raw = fh.read(SEC_MAX_BYTES + 1)
        _req(len(raw) <= SEC_MAX_BYTES, "IDENTITY_SEC_CACHE_TOO_LARGE"); after = path.stat(); _req(len(raw) == before.st_size and (after.st_size, after.st_mtime_ns) == (before.st_size, before.st_mtime_ns), "IDENTITY_SEC_CACHE_CHANGED"); acquired = sec_ticker_cache.acquired_at(raw, path); mod = acquired if acquired is not None else datetime.fromtimestamp(before.st_mtime, timezone.utc); _req(now - mod >= timedelta(0), "IDENTITY_SEC_CACHE_FUTURE"); _req(now - mod <= SEC_MAX_AGE, "IDENTITY_SEC_CACHE_STALE"); doc = json.loads(raw.decode("utf-8")); fields, data = (doc.get("fields"), doc.get("data")) if isinstance(doc, dict) else (None, None); _req(isinstance(fields, list) and isinstance(data, list) and all(isinstance(n, str) for n in fields) and len(set(fields)) == len(fields) and all(fields.count(n) == 1 for n in SEC_FIELDS), "IDENTITY_SEC_CACHE_SCHEMA"); at, accepted, skipped = {n: fields.index(n) for n in SEC_FIELDS}, {}, 0
        for item in data:
            _req(isinstance(item, list) and len(item) == len(fields), "IDENTITY_SEC_CACHE_SCHEMA"); ex, sym, name, cik = item[at["exchange"]], item[at["ticker"]], item[at["name"]], _sec_cik(item[at["cik"]])
            if not isinstance(ex, str) or ex not in SEC_VENUES or not isinstance(sym, str) or not isinstance(name, str) or cik is None or _SYMBOL.fullmatch(sym := sym.strip()) is None or (lens := _try(lambda n=name.strip(): (len(n.encode("utf-16-le", "strict")) // 2, len(normalize_name(n).encode("utf-16-le", "strict")) // 2), None, UnicodeEncodeError)) is None or not (0 < lens[0] <= 300 and 0 < lens[1] <= 300): skipped += 1; continue
            name, key = name.strip(), (SEC_VENUES[ex], sym)
            if key in accepted: _req(accepted[key] == (name, cik), "IDENTITY_SEC_CACHE_CONFLICT"); continue
            accepted[key] = (name, cik)
        rows = [[sym, v, "US", "United States", name, None, "REVIEW_REQUIRED", "USD"] for (v, sym), (name, _) in sorted(accepted.items(), key=lambda it: (it[0][1], it[0][0]))]; _req(len(rows) >= minimum and {r[1] for r in rows} == set(SEC_VENUES.values()), f"IDENTITY_SEC_CACHE_COVERAGE {len(rows)}")
        if provenance is not None: provenance.update(retrieval_basis="ACQUISITION_SIDECAR" if acquired is not None else "LOCAL_CACHE_MTIME_UNVERIFIED", cache_integrity="ORIGIN_BODY_ACQUISITION_BOUND" if acquired is not None else "UNVERIFIED")
        return raw, mod.replace(microsecond=0), rows, skipped
    except IdentityShardError: raise
    except Exception as err: raise IdentityShardError(f"IDENTITY_SEC_CACHE_FAILED {type(err).__name__}") from None
def load_zh_names(path: Path | None = None) -> tuple[dict[str, list[str]], dict[str, Any] | None]:
    doc = cp.safe_read_json(path or ZH_NAMES); names = doc.get("names") if isinstance(doc, dict) and doc.get("schema") == "v213-zh-names-v1" else None
    if not isinstance(names, dict): return {}, None
    kept = {k: [v[0], v[1]] for k, v in names.items() if isinstance(v, list) and len(v) == 2 and isinstance(v[0], str) and 0 < len(v[0]) <= 40 and v[1] in ZH_SOURCES}; return kept, {"id": "zh-names", "url": "https://www.wikidata.org/", "retrieved_at": doc.get("generated_at"), "sha256": cp.sha256_hex(json.dumps(kept, ensure_ascii=False, sort_keys=True).encode("utf-8")), "rows": len(kept)}
zh_name = lambda row, names: [str(row[5] or row[4])[:40], row[1]] if row[2] == "TAIWAN" else names.get(f"{row[2]}:{row[0]}")
def build(fetch: Fetch = http_get, now: datetime | None = None, zh: tuple[dict[str, list[str]], dict[str, Any] | None] | None = None, *, sec_cache: Path | None = SEC_CACHE, minimum_rows: dict[str, int] | None = None) -> dict[str, Any]:
    now, minimums = now or cp.utc_now(), MINIMUM_ROWS if minimum_rows is None else {**MINIMUM_ROWS, **minimum_rows}; zh_names, zh_feed = zh if zh is not None else load_zh_names(); stamp, feeds, records, seen, skipped, degraded, entries, us_entries, us_err = now.strftime("%Y-%m-%dT%H:%M:%SZ"), [], [], {}, [], [], [], [], None
    for feed in US_FEEDS:
        try: raw = fetch(FEEDS[feed]); parsed = parse_feed(feed, raw); _req(len(parsed) >= minimums[feed], f"IDENTITY_FEED_TOO_SMALL {feed}: {len(parsed)}"); us_entries.append(({"id": feed, "url": FEEDS[feed], "retrieved_at": stamp, "sha256": cp.sha256_hex(raw), "rows": len(parsed)}, parsed))
        except IdentityShardError as err: us_err = err; break
        except Exception as err: us_err = IdentityShardError(f"IDENTITY_FEED_FAILED {feed}: {type(err).__name__}"); break
    if us_err is None: entries.extend(us_entries)
    else:
        if sec_cache is None: raise us_err
        prov: dict[str, str] = {}
        try: raw, ret, parsed, rskip = load_sec_cache(sec_cache, now, minimums["nasdaq-listed"], provenance=prov)
        except IdentityShardError as se: raise us_err from se
        entries.append(({"id": SEC_FEED, "url": SEC_URL, "retrieved_at": ret.strftime("%Y-%m-%dT%H:%M:%SZ"), "sha256": cp.sha256_hex(raw), "rows": len(parsed), **prov, "fallback_for": list(US_FEEDS), "fallback_reason": str(us_err), "rows_skipped": rskip}, parsed))
    for feed, url in FEEDS.items():
        if feed in US_FEEDS: continue
        try: raw = fetch(url); parsed = parse_feed(feed, raw); _req(len(parsed) >= minimums[feed], f"IDENTITY_FEED_TOO_SMALL {feed}: {len(parsed)}"); entries.append(({"id": feed, "url": url, "retrieved_at": stamp, "sha256": cp.sha256_hex(raw), "rows": len(parsed)}, parsed))
        except IdentityShardError:
            if feed in OPTIONAL_FEEDS: skipped.append(feed); continue
            raise
        except Exception as err:
            if feed in OPTIONAL_FEEDS: skipped.append(feed)
            else: degraded.append(f"{feed}:{type(err).__name__}")
    for rec, parsed in entries:
        idx = len(feeds); feeds.append(rec)
        for row in parsed:
            zhv = zh_name(row, zh_names); ident, kept = (*row[2:8], tuple(zhv) if zhv else None), seen.setdefault((row[1], row[0]), set())
            if ident not in kept: kept.add(ident); records.append([*row, idx, zhv])
    if any(f.get("fallback_for") for f in feeds): stamp = min(f["retrieved_at"] for f in feeds)
    sym_sh, name_sh, name_seen = {}, {}, set()
    for row in sorted(records, key=lambda x: (x[0], x[1])):
        b = symbol_bucket(row[0]); sym_sh.setdefault(b, {"schema": SCHEMA, "kind": "symbol", "bucket": b, "generated_at": stamp, "feeds": feeds, "rows": []})["rows"].append(row)
        for nm in {normalize_name(row[4]), normalize_name(row[5] or ""), normalize_name(row[9][0] if row[9] else "")} - {""}:
            if (nm, b, row[0], row[1]) not in name_seen: name_seen.add((nm, b, row[0], row[1])); nb = str(fnv1a_utf16(nm) % NAME_BUCKETS); name_sh.setdefault(nb, {"schema": SCHEMA, "kind": "name", "bucket": nb, "generated_at": stamp, "rows": []})["rows"].append([nm, b, row[0], row[1]])
    return {"schema": SCHEMA, "generated_at": stamp, "feeds": feeds, "records": len(records), "zh_names": zh_feed, "zh_named_records": sum(1 for r in records if r[9]), "skipped_optional_feeds": skipped, **({"degraded_feeds": degraded} if degraded else {}), "symbol_shards": sym_sh, "name_shards": name_sh, "token_shards": build_token_shards(records, stamp)}
dumps = lambda value: json.dumps(value, ensure_ascii=False, separators=(",", ":"))
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); ap.add_argument("--output", type=Path, default=OUTPUT); ap.add_argument("--if-older-than-hours", type=float, default=0.0); ap.add_argument("--weekly", action="store_true"); args = ap.parse_args(argv); min_age = max(args.if_older_than_hours, WEEKLY_REFRESH_HOURS) if args.weekly else args.if_older_than_hours
    if min_age > 0 and args.output.exists() and (res := _try(lambda: (prev := json.loads(args.output.read_bytes().decode("utf-8")), ts := cp.parse_utc_iso(prev["generated_at"], strict_z=True), age := (cp.utc_now() - ts).total_seconds() / 3600 if ts else 1e9, (load_zh_names()[1] or {}).get("sha256") != ((prev.get("zh_names") or {}).get("sha256")), prev.get("feeds") if isinstance(prev.get("feeds"), list) else [], prev), None, (OSError, ValueError, KeyError))) and res[2] < min_age and not res[3] and not any(isinstance(f, dict) and f.get("id") == SEC_FEED and f.get("fallback_for") == list(US_FEEDS) for f in res[4]) and isinstance(res[5].get("token_shards"), dict) and not res[5].get("degraded_feeds"): print(json.dumps({"status": "SKIPPED_FRESH", "age_hours": round(res[2], 1)})); return 0
    try: doc = build()
    except IdentityShardError as err: print(json.dumps({"status": "FAILED", "error": str(err)})); return 1
    largest = max(len(dumps(s).encode("utf-8")) for s in [*doc["symbol_shards"].values(), *doc["name_shards"].values(), *doc.get("token_shards", {}).values()])
    if largest > 1_900_000: print(json.dumps({"status": "FAILED", "error": f"IDENTITY_SHARD_TOO_LARGE {largest}"})); return 1
    cp.atomic_write_bytes(args.output, dumps(doc).encode("utf-8"), fsync_dir=False); fb, df = [f for f in doc["feeds"] if f.get("fallback_for")], doc.get("degraded_feeds") or []; summary: dict[str, Any] = {"status": "+".join(n for n, on in (("DEGRADED_US_FALLBACK", fb), ("DEGRADED_FEEDS", df)) if on) or "OK", "records": doc["records"], "symbol_shards": len(doc["symbol_shards"]), "name_shards": len(doc["name_shards"]), "token_shards": len(doc.get("token_shards", {})), "largest_shard_bytes": largest, "feeds": {f["id"]: f["rows"] for f in doc["feeds"]}, **({"fallback": {"feed": fb[0]["id"], "retrieved_at": fb[0]["retrieved_at"], "retrieval_basis": fb[0]["retrieval_basis"], "reason": fb[0]["fallback_reason"]}} if fb else {}), **({"degraded_feeds": df} if df else {})}; print(json.dumps(summary)); return 2 if fb or df else 0
if __name__ == "__main__": sys.exit(main())
