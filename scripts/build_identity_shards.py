#!/usr/bin/env python3
"""Global identity shards for the LINE stock lookup (contract v213-identity-shard-v2)."""; from __future__ import annotations; import argparse, csv, gzip, hashlib, html, io, json, os, re, sys, unicodedata, urllib.request, zipfile, xml.etree.ElementTree as ET; from dataclasses import asdict, dataclass; from datetime import date, datetime, timedelta, timezone; from pathlib import Path; from stat import S_ISREG; from typing import Any, Callable, Mapping; ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT / "scripts"))
import core_primitives as cp  # noqa: E402
ORIGIN, ACQ_SCHEMA, MAX_BYTES, MAX_SIDECAR_BYTES = "https://www.sec.gov/files/company_tickers_exchange.json", "sec-ticker-acquisition-v1", 32 * 1024 * 1024, 4096; _unique, _nonfinite, sidecar_path = (lambda pairs: (lambda res: [(cp.req(k not in res, "SEC_CACHE_DUPLICATE_KEY"), res.__setitem__(k, v)) for k, v in pairs] and None or res)({})), (lambda _: cp.req(False, "SEC_CACHE_NONFINITE")), (lambda cache: cache.with_suffix(".acquisition.json")); _parse = lambda raw: json.loads(raw.decode("utf-8"), object_pairs_hook=_unique, parse_constant=_nonfinite)
def validate_body(body: bytes) -> None: cp.req(len(body) <= MAX_BYTES, "SEC_CACHE_TOO_LARGE"); doc = _parse(body); cp.req(isinstance(doc, dict) and "schema" not in doc and isinstance(doc.get("fields"), list) and isinstance(doc.get("data"), list), "SEC_CACHE_BODY_SCHEMA")
def acquisition_bytes(body: bytes, acquired: datetime) -> bytes: validate_body(body); cp.req(acquired.tzinfo is not None and acquired.utcoffset() is not None, "SEC_CACHE_ACQUISITION"); return cp.compact_json({"schema": ACQ_SCHEMA, "origin_url": ORIGIN, "acquired_at": acquired.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "body_sha256": cp.sha256_hex(body)}).encode("utf-8")
def acquired_at(body: bytes, cache: Path) -> datetime | None:
    validate_body(body)
    try:
        with sidecar_path(cache).open("rb") as fh: raw = fh.read(MAX_SIDECAR_BYTES + 1)
        if len(raw) > MAX_SIDECAR_BYTES: return None
        doc = _parse(raw); return None if not isinstance(doc, dict) or set(doc) != {"schema", "origin_url", "acquired_at", "body_sha256"} or doc["schema"] != ACQ_SCHEMA or doc["origin_url"] != ORIGIN or not isinstance(doc["body_sha256"], str) or re.fullmatch("[0-9a-f]{64}", doc["body_sha256"]) is None or cp.sha256_hex(body) != doc["body_sha256"] or not isinstance((stamp := doc["acquired_at"]), str) or re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", stamp) is None else datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (OSError, ValueError, UnicodeError, RecursionError): return None
SCHEMA_VERSION, CONTRACT_ID, MAX_FILE_BYTES = 1, "v213-global-identity-v1", 50 * 1024 * 1024; EXPECTED_OFFICIAL_URLS: dict[str, str] = {"nasdaq-listed": "https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt", "other-us-listed": "https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt", "twse-listed": "https://openapi.twse.com.tw/v1/opendata/t187ap03_L"}
class GlobalIdentityError(ValueError): pass
_gii_req, utc_now_iso = (lambda ok, msg: cp.req(ok, msg, GlobalIdentityError)), cp.utc_iso
sha256_file = lambda path: cp.sha256_hex(path.read_bytes())
def _is_symlink_or_junction(path: Path) -> bool:
    try: return bool(path.is_symlink() or os.path.islink(path) or (hasattr(os.path, "isjunction") and os.path.isjunction(path)) or (hasattr(path, "is_junction") and path.is_junction()) or (sys.platform == "win32" and getattr(os.lstat(path), "st_file_attributes", 0) & 1024))
    except (OSError, ValueError): return True
def validate_path_safety(path: Path, must_exist: bool = True) -> Path:
    resolved = path.resolve(); _gii_req(".." not in path.parts, f"Path traversal not permitted: {path}")
    if must_exist: _gii_req(resolved.exists(), f"Path does not exist: {path}"); _gii_req(not (_is_symlink_or_junction(path) or _is_symlink_or_junction(resolved)), f"Symlinks and junctions forbidden: {path}"); [_gii_req(not (parent.exists() and _is_symlink_or_junction(parent)), f"Ancestor symlink forbidden: {parent}") for parent in path.parents]
    return resolved
@dataclass(frozen=True)
class GlobalIdentityRecord:
    venue: str; market: str; country: str; symbol: str; native_symbol: str; security_name: str; native_name: str | None; security_class: str; currency: str; source_feed: str; source_url: str
    def to_dict(self) -> dict[str, Any]: return asdict(self)
_CLASS_RULES = ((re.compile(r"(?:\bpreferred\b|\bpfd\b|%\s*pr\b|\bseries\s+[a-z0-9]+\s+pref|\bpr[a-z]?\b|\b特別股\b)", re.I), "PREFERRED_STOCK"), (re.compile(r"(?:\bwarrant\b|\bwarrants\b|\bwt\b|\bwts\b|\b認購權證\b|\b認售權證\b)", re.I), "WARRANT"), (re.compile(r"(?:\bunits?\b|\bunt\b)", re.I), "UNIT"), (re.compile(r"(?:\brights?\b|\brts?\b)", re.I), "RIGHTS"), (re.compile(r"(?:\bamerican\s+depositary\s+shares?\b|\bads\b|\badr\b|\bdepositary\s+shares?\b)", re.I), "ADR"), (re.compile(r"\b(?:common stock|ordinary shares?|common shares?)\b", re.I), "COMMON_STOCK")); classify_security, normalize_name_for_index = (lambda name, is_etf: "ETF" if is_etf else next((cls for rx, cls in _CLASS_RULES if rx.search(name)), "REVIEW_REQUIRED")), (lambda name: re.sub(r"\s+", " ", name).strip().lower())
_eq_cls = lambda n: "COMMON_STOCK" if (c := classify_security(n, False)) == "REVIEW_REQUIRED" else c
ADDITIONAL_VENUE_PARSERS: dict[str, dict[str, Any]] = {"TPEx": {"mic": "ROCO", "market": "TAIWAN", "country": "Taiwan", "ccy": "TWD", "suffix": ".TWO", "pad": 0, "sym": ("SecuritiesCompanyCode", "公司代號", "Code"), "name": ("CompanyName", "公司名稱", "Name")}, "JPX": {"mic": "XTKS", "market": "JAPAN", "country": "Japan", "ccy": "JPY", "suffix": ".T", "pad": 4, "sym": ("Local Code", "コード", "Code"), "name": ("Name (English)", "銘柄名", "Name")}, "KRX": {"mic": "XKRX", "market": "KOREA", "country": "Korea", "ccy": "KRW", "suffix": ".KS", "pad": 6, "sym": ("종목코드", "Code", "Symbol"), "name": ("회사명", "Name"), "route": ("시장구분", {"코스닥": ".KQ", "KOSDAQ": ".KQ"})}, "HKEX": {"mic": "XHKG", "market": "HONG_KONG", "country": "Hong Kong", "ccy": "HKD", "suffix": ".HK", "pad": 4, "sym": ("Stock Code", "Code"), "name": ("Name of Securities", "Name")}, "LSE": {"mic": "XLON", "market": "UK", "country": "United Kingdom", "ccy": "GBX", "suffix": ".L", "pad": 0, "sym": ("tidm", "TIDM", "Code"), "name": ("issuername", "Issuer Name", "Name")}, "Xetra": {"mic": "XETR", "market": "GERMANY", "country": "Germany", "ccy": "EUR", "suffix": ".DE", "pad": 0, "sym": ("Mnemonic", "Symbol"), "name": ("Instrument", "Name")}, "Euronext": {"mic": "XPAR", "market": "EUROPE", "country": "Europe", "ccy": "EUR", "suffix": ".PA", "pad": 0, "sym": ("Symbol",), "name": ("Name",), "route": ("Market", {"Euronext Paris": ".PA", "Euronext Amsterdam": ".AS", "Euronext Brussels": ".BR", "Euronext Lisbon": ".LS", "Euronext Milan": ".MI", "Oslo Børs": ".OL", "Euronext Dublin": ".IR"})}, "Nasdaq Nordic": {"mic": "XSTO", "market": "NORDIC", "country": "Nordic", "ccy": "SEK", "suffix": ".ST", "pad": 0, "sym": ("symbol", "Symbol"), "name": ("fullName", "Name"), "route": ("market", {"Stockholm": ".ST", "Helsinki": ".HE", "Copenhagen": ".CO", "Iceland": ".IC"})}, "TSX": {"mic": "XTSE", "market": "CANADA", "country": "Canada", "ccy": "CAD", "suffix": ".TO", "pad": 0, "sym": ("Symbol", "Root Ticker"), "name": ("Name", "Company")}, "ASX": {"mic": "XASX", "market": "AUSTRALIA", "country": "Australia", "ccy": "AUD", "suffix": ".AX", "pad": 0, "sym": ("ASX code", "Code"), "name": ("Company name", "Name")}, "SIX": {"mic": "XSWX", "market": "SWITZERLAND", "country": "Switzerland", "ccy": "CHF", "suffix": ".SW", "pad": 0, "sym": ("Symbol", "ShortName"), "name": ("Company", "Name")}, "NSE": {"mic": "XNSE", "market": "INDIA", "country": "India", "ccy": "INR", "suffix": ".NS", "pad": 0, "sym": ("SYMBOL", "Symbol"), "name": ("NAME OF COMPANY", "Name")}}
_ROUTE_CCY, _RE_YAHOO_SAFE = {".HE": "EUR", ".CO": "DKK", ".IC": "ISK", ".OL": "NOK"}, re.compile(r"^[A-Z0-9][A-Z0-9\-&]{0,14}$")
def canonical_yahoo_ticker(venue: str, native_symbol: str, route_value: str = "") -> str | None:
    spec, raw = ADDITIONAL_VENUE_PARSERS.get(venue), str(native_symbol or "").strip().upper()
    if spec is None or not raw: return None
    raw = re.sub(r"[\s./]+", "-", raw.rstrip(".") if venue == "LSE" else raw); raw = raw.zfill(spec["pad"]) if spec["pad"] and raw.isdigit() else raw; suffix = next((s for k, s in spec["route"][1].items() if k.upper() == str(route_value or "").strip().upper()), None if venue in ("Euronext", "Nasdaq Nordic") and route_value else spec["suffix"]) if "route" in spec else spec["suffix"]; return f"{raw}{suffix}" if suffix and _RE_YAHOO_SAFE.fullmatch(raw) else None
def parse_venue_rows(venue: str, rows: list[Mapping[str, Any]], *, source_url: str = "", adr_map: Mapping[str, str] | None = None) -> list[dict[str, Any]]:
    _gii_req((spec := ADDITIONAL_VENUE_PARSERS.get(venue)) is not None, f"Unsupported venue: {venue}"); pick, out = (lambda row, keys: next((str(row[k]).strip() for k in keys if row.get(k) not in (None, "")), "")), {}
    for row in rows:
        if not isinstance(row, Mapping): continue
        native, name = pick(row, spec["sym"]), pick(row, spec["name"]); yahoo = canonical_yahoo_ticker(venue, native, pick(row, (spec["route"][0],)) if "route" in spec else ""); category = " ".join(str(row.get(k) or "") for k in ("category", "assetClass", "type", "Section/Products")).upper()
        if not yahoo or not name or any(t in category for t in ("TEST", "WARRANT", "BOND")): continue
        sec_class, suffix = classify_security(name, any(t in category for t in ("ETF", "ETN", "FUND"))), "." + yahoo.rsplit(".", 1)[1]; out.setdefault(yahoo, {"yahoo_symbol": yahoo, "native_symbol": native.upper(), "venue": venue, "venue_code": spec["mic"], "market": spec["market"], "country": spec["country"], "currency": str(row.get("currency") or row.get("Currency") or _ROUTE_CCY.get(suffix, spec["ccy"])).strip() or spec["ccy"], "name": name[:120], "security_class": "COMMON_STOCK" if sec_class == "REVIEW_REQUIRED" else sec_class, "adr": (adr_map or {}).get(yahoo) or (str(row.get("adr_ticker") or "").strip().upper() or None), "source_url": source_url})
    return [out[k] for k in sorted(out)]
def load_venue_roster(path: Path, venue: str, *, source_url: str = "", adr_map: Mapping[str, str] | None = None) -> list[dict[str, Any]]: path = validate_path_safety(Path(path), must_exist=True); _gii_req(path.is_file() and path.stat().st_size <= MAX_FILE_BYTES, f"Roster file missing or over size limit: {path}"); text = path.read_text(encoding="utf-8-sig"); rows = (doc if isinstance(doc := json.loads(text), list) else next((doc[k] for k in ("data", "rows", "records") if isinstance(doc.get(k), list)), [])) if text.lstrip()[:1] in ("[", "{") else list(csv.DictReader(io.StringIO(text), delimiter=max(",;|\t", key=(text.splitlines()[0] if text else "").count))); return parse_venue_rows(venue, rows, source_url=source_url, adr_map=adr_map)
roster_to_identity_rows = lambda records: [[r["yahoo_symbol"], r["venue"].upper(), r["market"], r["country"], r["name"], None, r["security_class"], r["currency"], 9, None] for r in records]
FORMS, QUARTERS, REFRESH_HOURS, URL = frozenset(("10-K", "10-K405", "10-KT", "10-Q", "20-F", "40-F")), 12, 20.0, "https://www.sec.gov/Archives/edgar/full-index/{year}/QTR{q}/form.gz"; quarters, quarter_end, _fetched_at = (lambda today, n=QUARTERS: [(y, q0 + 1) for y, q0 in (divmod(today.year * 4 + (today.month - 1) // 3 - i, 4) for i in range(n))]), (lambda year, q: date(year, 3 * q, 1).replace(day=[31, 30, 30, 31][q - 1])), (lambda path: (cp.parse_utc_iso(doc.get("fetched"), strict_z=True) if isinstance(doc := cp.safe_read_json(path), dict) else None) or datetime.min.replace(tzinfo=timezone.utc))
def parse(raw: bytes) -> dict[int, list[Any]]:
    out = {}
    for line in (gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw).decode("latin-1").splitlines():
        if len(parts := line.rstrip().rsplit(None, 3)) == 4 and parts[3].startswith("edgar/") and (head := parts[0].split(None, 1)) and head[0] in FORMS and parts[1].isdigit() and len(parts[2]) == 10 and parts[2][4] == "-" and ((cik := int(parts[1])) not in out or (filed := parts[2]) > out[cik][0]): out[cik] = [parts[2], head[0], head[1].strip() if len(head) > 1 else ""]
    return out
def load_cached(cache_dir: Path, today: date, n: int = QUARTERS) -> dict[int, dict[str, str]]: out: dict[int, dict[str, str]] = {}; [cp.try_do(lambda d=doc: out.update((int(cik), {"lf": lf, "form": fm, "name": nm}) for cik, (lf, fm, nm) in d["filers"].items()), None, (ValueError, TypeError)) for year, q in reversed(quarters(today, n)) if isinstance(doc := cp.safe_read_json(cache_dir / f"{year}Q{q}.json"), dict) and isinstance(doc.get("filers"), dict)]; return out
def refresh(cache_dir: Path, today: date, now: datetime, fetch: Callable[[str], bytes], n: int = QUARTERS) -> dict[str, Any]:
    fetched = failed = 0
    for year, q in quarters(today, n):
        target = cache_dir / f"{year}Q{q}.json"
        if target.is_file() and ((at := _fetched_at(target)).date() > quarter_end(year, q) + timedelta(days=1) or 0 <= (now - at).total_seconds() < REFRESH_HOURS * 3600): continue
        try: filers = parse(fetch(URL.format(year=year, q=q)))
        except (OSError, ValueError, EOFError): failed += 1; continue
        cp.atomic_write_bytes(target, cp.compact_json({"fetched": cp.utc_iso(now), "filers": {str(c): v for c, v in sorted(filers.items())}}).encode("utf-8"), fsync_dir=False); fetched += 1
    return {"fetched": fetched, "failed": failed, "cached": sum((cache_dir / f"{y}Q{q}.json").is_file() for y, q in quarters(today, n))}
OUTPUT, ZH_NAMES = ROOT / "data" / "cache" / "identity_shards_latest.json", ROOT / "data" / "cache" / "zh_names_latest.json"; ZH_SOURCES, SCHEMA, NAME_BUCKETS, TOKEN_BUCKETS = {"OFFICIAL", "ZHWIKI", "WIKIDATA_LABEL"}, "v213-identity-shard-v2", 16, 8; IDENTITY_MAX_AGE_DAYS, WEEKLY_REFRESH_HOURS, USER_AGENT = 8, 168.0, "Mozilla/5.0 (InvestorIntelligence public identity directory)"; FEEDS = {"nasdaq-listed": "https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt", "other-us-listed": "https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt", "twse-listed": "https://openapi.twse.com.tw/v1/opendata/t187ap03_L", "tpex-listed": "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap03_O", "nasdaq-stockholm-main": "https://api.nasdaq.com/api/nordic/screener/shares?category=MAIN_MARKET&tableonly=false&market=STO", "nasdaq-stockholm-first-north": "https://api.nasdaq.com/api/nordic/screener/shares?category=FIRST_NORTH&tableonly=false&market=STO", "jpx-listed": "https://www.jpx.co.jp/english/markets/statistics-equities/misc/tvdivq0000001vg2-att/data_e.xlsx", "krx-listed": "https://kind.krx.co.kr/corpgeneral/corpList.do?method=download&searchType=13", "euronext-equities": "https://live.euronext.com/en/pd_es/data/stocks/download?mics=dm_all_stock&initialLetter=&fe_type=csv&fe_decimal_separator=.&fe_date_format=d%2Fm%2FY", "lse-main-market": "https://api.londonstockexchange.com/api/v1/components/refresh#markets=MAINMARKET", "lse-aim": "https://api.londonstockexchange.com/api/v1/components/refresh#markets=AIM", "hkex-listed": "https://www.hkex.com.hk/eng/services/trading/securities/securitieslists/ListOfSecurities.xlsx", "xetra-listed": "https://www.cashmarket.deutsche-boerse.com/resource/blob/1528/493c9874435403284b5333f007891663/data/t7-xetr-allTradableInstruments.csv", "nse-listed": "https://archives.nseindia.com/content/equities/EQUITY_L.csv", "asx-listed": "https://www.asx.com.au/asx/research/ASXListedCompanies.csv", "tmx-tsx": "https://www.tsx.com/json/company-directory/search/tsx/.*", "tmx-tsxv": "https://www.tsx.com/json/company-directory/search/tsxv/.*", "sgx-listed": "https://api.sgx.com/securities/v1.1?excludetypes=bonds", "nasdaq-hel": "https://api.nasdaq.com/api/nordic/screener/shares?category=MAIN_MARKET&tableonly=false&market=HEL", "nasdaq-cph": "https://api.nasdaq.com/api/nordic/screener/shares?category=MAIN_MARKET&tableonly=false&market=CPH", "nasdaq-ice": "https://api.nasdaq.com/api/nordic/screener/shares?category=MAIN_MARKET&tableonly=false&market=ICE"}
OPTIONAL_FEEDS, US_FEEDS = {"lse-main-market", "lse-aim", "hkex-listed", "xetra-listed", "nse-listed", "asx-listed", "tmx-tsx", "tmx-tsxv", "sgx-listed", "nasdaq-hel", "nasdaq-cph", "nasdaq-ice"}, ("nasdaq-listed", "other-us-listed"); EURONEXT_VENUES = {"Euronext Paris": ("EURONEXT PARIS", "France"), "Euronext Growth Paris": ("EURONEXT PARIS", "France"), "Euronext Amsterdam": ("EURONEXT AMSTERDAM", "Netherlands"), "Euronext Brussels": ("EURONEXT BRUSSELS", "Belgium"), "Euronext Growth Brussels": ("EURONEXT BRUSSELS", "Belgium"), "Euronext Milan": ("BORSA ITALIANA", "Italy"), "Euronext Growth Milan": ("BORSA ITALIANA", "Italy")}; KRX_MARKETS, OTHER_US_VENUES = {"유가": ("KRX", "KOSPI"), "유가증권": ("KRX", "KOSPI"), "코스닥": ("KOSDAQ", "KOSDAQ")}, {"A": "NYSE American", "N": "NYSE", "P": "NYSE Arca", "Z": "Cboe BZX", "V": "IEX"}; MINIMUM_ROWS = {"nasdaq-listed": 3000, "other-us-listed": 3000, "twse-listed": 800, "tpex-listed": 600, "nasdaq-stockholm-main": 250, "nasdaq-stockholm-first-north": 150, "jpx-listed": 3000, "krx-listed": 1500, "euronext-equities": 800, "lse-main-market": 800, "lse-aim": 400, "hkex-listed": 500, "xetra-listed": 300, "nse-listed": 500, "asx-listed": 500, "tmx-tsx": 300, "tmx-tsxv": 300, "sgx-listed": 200, "nasdaq-hel": 50, "nasdaq-cph": 50, "nasdaq-ice": 10}; NORDIC_VENUES = {"nasdaq-hel": ("NASDAQ HELSINKI", "FINLAND", "Finland", "EUR"), "nasdaq-cph": ("NASDAQ COPENHAGEN", "DENMARK", "Denmark", "DKK"), "nasdaq-ice": ("NASDAQ ICELAND", "ICELAND", "Iceland", "ISK")}; _SYMBOL, SEC_FEED, SEC_URL = re.compile(r"^[A-Z0-9][A-Z0-9 .\-]{0,14}$"), "sec-company-tickers-exchange", ORIGIN; SEC_CACHE, SEC_MAX_BYTES, SEC_MAX_AGE = ROOT / "data" / "cache" / "v21" / "company_tickers_exchange.json", 32 * 1024 * 1024, timedelta(days=7); SEC_VENUES, SEC_FIELDS, Fetch = {"Nasdaq": "NASDAQ", "NYSE": "NYSE"}, ("cik", "name", "ticker", "exchange"), Callable[[str], bytes]; LSE_API, LSE_COMPONENT = cp.LSE_API, cp.LSE_COMPONENT
class IdentityShardError(RuntimeError): pass
_req, _try, lse_post, lse_rows = (lambda ok, msg, cls=IdentityShardError: cp.req(ok, msg, cls)), cp.try_call, (lambda url: cp.lse_post(url, USER_AGENT)), cp.lse_rows
def http_get(url: str) -> bytes:
    if url.startswith(LSE_API): return lse_post(url)
    with cp.opener_for(url)(urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"}), timeout=60) as resp: return resp.read()
normalize_name = lambda name: re.sub(r"\s+", " ", name.strip().lower())
def fnv1a_utf16(text: str) -> int: val = 0x811C9DC5; [(val := ((val ^ int(u[2:4] + u[0:2], 16)) * 0x01000193) & 0xFFFFFFFF) for u in text.encode("utf-16-le").hex(" ", 2).split()]; return val
name_tokens, latin_word, token_bucket, symbol_bucket = (lambda name: [w for w in re.split(r"[\W_]+", unicodedata.normalize("NFKC", name).lower()) if w]), (lambda word: all("LATIN" in unicodedata.name(ch, "") for ch in word if ch.isalpha())), (lambda word: fnv1a_utf16(word) % TOKEN_BUCKETS), (lambda sym: sym[:1].upper() if re.fullmatch(r"[A-Z0-9]", sym[:1].upper()) else "_"); leading_name = lambda name: " ".join(w) if (w := name_tokens(name)) and latin_word(w[0]) else ""
def build_token_shards(records: list[list[Any]], stamp: str) -> dict[str, dict[str, Any]]:
    shards, seen = {}, set()
    for row in sorted(records, key=lambda x: (x[0], x[1])):
        for name in {leading_name(row[4]), leading_name(row[5] or "")} - {""}:
            if (name, row[1], row[0]) not in seen: seen.add((name, row[1], row[0])); b = str(token_bucket(name.split(" ", 1)[0])); shards.setdefault(b, {"schema": SCHEMA, "kind": "token", "bucket": b, "generated_at": stamp, "rows": []})["rows"].append([name, symbol_bucket(row[0]), row[0], row[1]])
    [s["rows"].sort() for s in shards.values()]; return shards
def xlsx_rows(raw: bytes) -> list[list[str]]: ns, book = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}", zipfile.ZipFile(io.BytesIO(raw)); shared = ["".join(n.text or "" for n in it.iter(ns + "t")) for it in ET.fromstring(book.read("xl/sharedStrings.xml")).findall(ns + "si")] if "xl/sharedStrings.xml" in book.namelist() else []; return [["".join(n.text or "" for n in c.iter(ns + "t")) if c.get("t") == "inlineStr" else (shared[int(t)] if c.get("t") == "s" and t else t) for c in row.findall(ns + "c") for t in (c.findtext(ns + "v") or "",)] for row in ET.fromstring(book.read("xl/worksheets/sheet1.xml")).iter(ns + "row")]
_krx_cells = lambda raw: [cs for rh in re.findall(r"<tr>(.*?)</tr>", raw.decode("euc-kr", "replace"), re.S)[1:] if len(cs := [html.unescape(re.sub(r"<[^>]+>", "", c)).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", rh, re.S)]) >= 3 and cs[1] in KRX_MARKETS]
_asx_rows = lambda raw: (lambda lines: list(csv.DictReader(io.StringIO("\n".join(lines[next(i for i, ln in enumerate(lines) if "ASX code" in ln):])))))(raw.decode("utf-8-sig", "replace").splitlines())
SECTOR_SUFFIX, SECTOR_SKIP = {"TSE": ".T", "KRX": ".KS", "KOSDAQ": ".KQ", "ASX": ".AX"}, {"", "-", "NOT APPLIC", "CLASS PEND"}
def feed_sectors(feed: str, raw: bytes) -> dict[str, str]:
    """Official exchange sector per Yahoo symbol (JPX 33/17 sector, KRX 업종 col 3, ASX GICS group); a missing column gives {}."""
    pairs: list[tuple[str, str, str]] = []
    if feed == "jpx-listed": tbl = xlsx_rows(raw); hdr = [h.strip().lower() for h in tbl[0]]; ci, ki = hdr.index("local code"), next((hdr.index(k) for k in ("33 sector(name)", "33 sector name", "17 sector(name)", "17 sector name") if k in hdr), None); pairs = [(r[ci], "TSE", r[ki]) for r in tbl[1:] if ki is not None and len(r) > max(ci, ki)]
    elif feed == "krx-listed": pairs = [(cs[2], KRX_MARKETS[cs[1]][0], cs[3]) for cs in _krx_cells(raw) if len(cs) >= 4]
    elif feed == "asx-listed": pairs = [(r.get("ASX code") or "", "ASX", next((v or "" for k, v in r.items() if k and k.strip().lower() == "gics industry group"), "")) for r in _asx_rows(raw)]
    return {f"{c.strip().upper()}{SECTOR_SUFFIX[v]}": sec[:80] for c, v, s in pairs if c.strip() and (sec := s.strip()).upper() not in SECTOR_SKIP}
def parse_feed(feed: str, raw: bytes) -> list[list[Any]]:
    rows: list[list[Any]] = []
    if feed in US_FEEDS: rows = [[sym, "NASDAQ" if feed == "nasdaq-listed" else OTHER_US_VENUES.get((r.get("Exchange") or "").strip().upper(), "OTHER_US"), "US", "United States", name, None, classify_security(name, (r.get("ETF") or "N").strip().upper() == "Y"), "USD"] for r in csv.DictReader(io.StringIO("\n".join(ln for ln in raw.decode("utf-8", "replace").splitlines() if ln and not ln.startswith("File Creation Time"))), delimiter="|") if (sym := (r.get("Symbol") or r.get("ACT Symbol") or "").strip().upper()) and (r.get("Test Issue") or "N").strip().upper() != "Y" for name in ((r.get("Security Name") or "").strip(),)]
    elif feed in ("twse-listed", "tpex-listed"): keys = ("公司代號", "公司名稱", "公司簡稱") if feed == "twse-listed" else ("SecuritiesCompanyCode", "CompanyName", "CompanyAbbreviation"); rows = [[code, "TWSE" if feed == "twse-listed" else "TPEX", "TAIWAN", "Taiwan", full or short, short if short and short != (full or short) else None, "COMMON_STOCK", "TWD"] for r in json.loads(raw.decode("utf-8")) for code, full, short in (tuple(str(r.get(k) or "").strip() for k in keys),) if code]
    elif feed == "jpx-listed": tbl = xlsx_rows(raw); ci, ni, si = (tbl[0].index(k) for k in ("Local Code", "Name (English)", "Section/Products")); rows = [[r[ci].strip().upper(), "TSE", "JAPAN", "Japan", r[ni].strip(), None, "ETF" if "ETF" in (sec := r[si].upper()) else "REVIEW_REQUIRED" if "REIT" in sec or "PRO MARKET" in sec else "COMMON_STOCK", "JPY"] for r in tbl[1:] if len(r) > max(ci, ni, si) and r[ci]]
    elif feed == "krx-listed": rows = [[cs[2].upper(), KRX_MARKETS[cs[1]][0], "KOREA", "Korea", cs[0], cs[0], "COMMON_STOCK", "KRW"] for cs in _krx_cells(raw)]
    elif feed == "euronext-equities": rows = [[r[2].strip().upper(), EURONEXT_VENUES[r[3]][0], "EUROPE", EURONEXT_VENUES[r[3]][1], r[0].strip(), None, "COMMON_STOCK", r[4].strip() or "EUR"] for r in csv.reader(io.StringIO(raw.decode("utf-8-sig", "replace")), delimiter=";") if len(r) >= 5 and r[3] in EURONEXT_VENUES and r[0] != "Name"]
    elif feed.startswith("lse-"): rows = [[sym, "LSE", "UK", "United Kingdom", str(r.get("issuername") or r.get("description") or "").strip(), None, "ADR" if re.search(r"\b(GDR|ADR|DEPOSITARY)\b", desc) else "PREFERRED_STOCK" if re.search(r"\bPREF", desc) else "COMMON_STOCK", str(r.get("currency") or "GBX").strip() or "GBX"] for r in lse_rows(raw) for sym, desc in ((str(r.get("tidm") or "").strip().upper(), str(r.get("description") or "").upper()),) if sym and str(r.get("category") or "").upper() == "EQUITY"]
    elif feed == "hkex-listed": tbl = xlsx_rows(raw); hdr = tbl[hi := next(i for i, r in enumerate(tbl) if "Stock Code" in r)]; ci, ni, cati, ccyi, rmbi = (hdr.index(k) for k in ("Stock Code", "Name of Securities", "Category", "Trading Currency", "RMB Counter")); rows = [[code.lstrip("0").zfill(4), "HKEX", "HK", "Hong Kong", name, None, _eq_cls(name), "HKD"] for r in tbl[hi + 1:] if len(r) > max(ci, ni, cati, ccyi) and r[cati].strip() == "Equity" and (r[ccyi].strip().upper() or "HKD") == "HKD" and (code := r[ci].strip()).isdigit() and not (len(code) == 5 and code.startswith("8")) and not (rmbi < len(r) and r[rmbi].strip()) for name in (r[ni].strip(),)]
    elif feed == "xetra-listed": lines = raw.decode("utf-8-sig", "replace").splitlines(); hi = next(i for i, ln in enumerate(lines) if ln.startswith("Product Status;")); rows = [[sym, "XETRA", "EUROPE", "Germany", name, None, "COMMON_STOCK", (r.get("Currency") or "EUR").strip() or "EUR"] for r in csv.DictReader(io.StringIO("\n".join(lines[hi:])), delimiter=";") if (r.get("Product Status") or "").strip() == "Active" and (r.get("MIC Code") or "").strip() == "XETR" and (r.get("Instrument Type") or "").strip() == "CS" and (sym := (r.get("Mnemonic") or "").strip().upper()) and (name := (r.get("Instrument") or "").strip())]
    elif feed == "nse-listed": rows = [[s["SYMBOL"].upper(), "NSE", "INDIA", "India", s["NAME OF COMPANY"], None, "COMMON_STOCK", "INR"] for r in csv.DictReader(io.StringIO(raw.decode("utf-8-sig", "replace"))) for s in ({k.strip(): (v or "").strip() for k, v in r.items() if k},) if s.get("SERIES") in ("EQ", "BE") and s.get("SYMBOL") and s.get("NAME OF COMPANY")]
    elif feed == "asx-listed": rows = [[sym, "ASX", "AUSTRALIA", "Australia", name, None, "COMMON_STOCK", "AUD"] for r in _asx_rows(raw) if (sym := (r.get("ASX code") or "").strip().upper()) and (name := (r.get("Company name") or "").strip())]
    elif feed in ("tmx-tsx", "tmx-tsxv"): ven = "TSX" if feed == "tmx-tsx" else "TSXV"; rows = [[sym, ven, "CANADA", "Canada", name, None, _eq_cls(name), "CAD"] for r in (json.loads(raw.decode("utf-8")).get("results") or ()) if isinstance(r, dict) and (sym := str(r.get("symbol") or "").strip().upper()) and (name := str(r.get("name") or "").strip())]
    elif feed == "sgx-listed": rows = [[sym, "SGX", "SINGAPORE", "Singapore", name, None, _eq_cls(name), str(r.get("cur") or "SGD").strip() or "SGD"] for r in ((json.loads(raw.decode("utf-8")).get("data") or {}).get("prices") or ()) if isinstance(r, dict) and str(r.get("type") or "").lower() in ("stocks", "equity") and (sym := str(r.get("nc") or "").strip().upper()) and (name := str(r.get("n") or "").strip())]
    else: ven, mkt, ctry, d_ccy = NORDIC_VENUES.get(feed, ("NASDAQ STOCKHOLM", "SWEDEN", "Sweden", "SEK")); rows = [[sym, ven, mkt, ctry, str(r.get("fullName") or "").strip(), None, "COMMON_STOCK", str(r.get("currency") or d_ccy).strip() or d_ccy] for r in json.loads(raw.decode("utf-8"))["data"]["instrumentListing"]["rows"] if (sym := str(r.get("symbol") or "").strip().upper()) and str(r.get("assetClass") or "SHARES").upper() == "SHARES"]
    return [[r[0], *r[1:4], r[4][:300], (r[5][:100] if r[5] else None), *r[6:]] for r in rows if _SYMBOL.fullmatch(r[0]) and r[4]]
_sec_cik = lambda v: None if isinstance(v, bool) else (n if (n := v if isinstance(v, int) else (int(v) if isinstance(v, str) and re.fullmatch(r"[0-9]{1,10}", v) else None)) is not None and 0 < n <= 9_999_999_999 else None)
def load_sec_cache(path: Path, now: datetime, minimum: int, *, provenance: dict[str, str] | None = None) -> tuple[bytes, datetime, list[list[Any]], int]:
    try:
        before = path.stat(); _req(S_ISREG(before.st_mode), "IDENTITY_SEC_CACHE_NOT_A_FILE"); _req(before.st_size <= SEC_MAX_BYTES, "IDENTITY_SEC_CACHE_TOO_LARGE")
        with path.open("rb") as fh: raw = fh.read(SEC_MAX_BYTES + 1)
        _req(len(raw) <= SEC_MAX_BYTES, "IDENTITY_SEC_CACHE_TOO_LARGE"); after = path.stat(); _req(len(raw) == before.st_size and (after.st_size, after.st_mtime_ns) == (before.st_size, before.st_mtime_ns), "IDENTITY_SEC_CACHE_CHANGED"); acquired = acquired_at(raw, path); mod = acquired if acquired is not None else datetime.fromtimestamp(before.st_mtime, timezone.utc); _req(now - mod >= timedelta(0), "IDENTITY_SEC_CACHE_FUTURE"); _req(now - mod <= SEC_MAX_AGE, "IDENTITY_SEC_CACHE_STALE"); doc = json.loads(raw.decode("utf-8")); fields, data = (doc.get("fields"), doc.get("data")) if isinstance(doc, dict) else (None, None); _req(isinstance(fields, list) and isinstance(data, list) and all(isinstance(n, str) for n in fields) and len(set(fields)) == len(fields) and all(fields.count(n) == 1 for n in SEC_FIELDS), "IDENTITY_SEC_CACHE_SCHEMA"); at, accepted, skipped = {n: fields.index(n) for n in SEC_FIELDS}, {}, 0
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
zh_name, dumps = (lambda row, names: [str(row[5] or row[4])[:40], row[1]] if row[2] == "TAIWAN" else names.get(f"{row[2]}:{row[0]}")), (lambda value: json.dumps(value, ensure_ascii=False, separators=(",", ":")))
def build(fetch: Fetch = http_get, now: datetime | None = None, zh: tuple[dict[str, list[str]], dict[str, Any] | None] | None = None, *, sec_cache: Path | None = SEC_CACHE, minimum_rows: dict[str, int] | None = None) -> dict[str, Any]:
    now, minimums = now or cp.utc_now(), MINIMUM_ROWS if minimum_rows is None else {**MINIMUM_ROWS, **minimum_rows}; zh_names, zh_feed = zh if zh is not None else load_zh_names(); stamp, feeds, records, seen, skipped, degraded, entries, us_entries, us_err, sectors = now.strftime("%Y-%m-%dT%H:%M:%SZ"), [], [], {}, [], [], [], [], None, {}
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
        try: raw = fetch(url); parsed = parse_feed(feed, raw); _req(len(parsed) >= minimums[feed], f"IDENTITY_FEED_TOO_SMALL {feed}: {len(parsed)}"); entries.append(({"id": feed, "url": url, "retrieved_at": stamp, "sha256": cp.sha256_hex(raw), "rows": len(parsed)}, parsed)); sectors.update(_try(lambda: feed_sectors(feed, raw), {}))  # optional enrichment: never fails the feed
        except IdentityShardError:
            if feed in OPTIONAL_FEEDS: skipped.append(feed); continue
            raise
        except Exception as err: (skipped if feed in OPTIONAL_FEEDS else degraded).append(feed if feed in OPTIONAL_FEEDS else f"{feed}:{type(err).__name__}")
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
    return {"schema": SCHEMA, "generated_at": stamp, "feeds": feeds, "records": len(records), "zh_names": zh_feed, "zh_named_records": sum(1 for r in records if r[9]), "skipped_optional_feeds": skipped, **({"degraded_feeds": degraded} if degraded else {}), "symbol_shards": sym_sh, "name_shards": name_sh, "token_shards": build_token_shards(records, stamp), **({"sectors": dict(sorted(sectors.items()))} if sectors else {})}
dumps = lambda value: json.dumps(value, ensure_ascii=False, separators=(",", ":"))
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); ap.add_argument("--output", type=Path, default=OUTPUT); ap.add_argument("--if-older-than-hours", type=float, default=0.0); ap.add_argument("--weekly", action="store_true"); args = ap.parse_args(argv); min_age = max(args.if_older_than_hours, WEEKLY_REFRESH_HOURS) if args.weekly else args.if_older_than_hours
    if min_age > 0 and args.output.exists() and (res := _try(lambda: (prev := json.loads(args.output.read_bytes().decode("utf-8")), ts := cp.parse_utc_iso(prev["generated_at"], strict_z=True), (cp.utc_now() - ts).total_seconds() / 3600 if ts else 1e9, (load_zh_names()[1] or {}).get("sha256") != ((prev.get("zh_names") or {}).get("sha256")), prev.get("feeds") if isinstance(prev.get("feeds"), list) else [], prev), None, (OSError, ValueError, KeyError))) and res[2] < min_age and not res[3] and not any(isinstance(f, dict) and f.get("id") == SEC_FEED and f.get("fallback_for") == list(US_FEEDS) for f in res[4]) and isinstance(res[5].get("token_shards"), dict) and not res[5].get("degraded_feeds"): print(json.dumps({"status": "SKIPPED_FRESH", "age_hours": round(res[2], 1)})); return 0
    try: doc = build()
    except IdentityShardError as err: print(json.dumps({"status": "FAILED", "error": str(err)})); return 1
    largest = max(len(dumps(s).encode("utf-8")) for s in [*doc["symbol_shards"].values(), *doc["name_shards"].values(), *doc.get("token_shards", {}).values()])
    if largest > 1_900_000: print(json.dumps({"status": "FAILED", "error": f"IDENTITY_SHARD_TOO_LARGE {largest}"})); return 1
    cp.atomic_write_bytes(args.output, dumps(doc).encode("utf-8"), fsync_dir=False); fb, df = [f for f in doc["feeds"] if f.get("fallback_for")], doc.get("degraded_feeds") or []; summary: dict[str, Any] = {"status": "+".join(n for n, on in (("DEGRADED_US_FALLBACK", fb), ("DEGRADED_FEEDS", df)) if on) or "OK", "records": doc["records"], "symbol_shards": len(doc["symbol_shards"]), "name_shards": len(doc["name_shards"]), "token_shards": len(doc.get("token_shards", {})), "largest_shard_bytes": largest, "feeds": {f["id"]: f["rows"] for f in doc["feeds"]}, **({"fallback": {"feed": fb[0]["id"], "retrieved_at": fb[0]["retrieved_at"], "retrieval_basis": fb[0]["retrieval_basis"], "reason": fb[0]["fallback_reason"]}} if fb else {}), **({"degraded_feeds": df} if df else {})}; print(json.dumps(summary)); return 2 if fb or df else 0
from core_primitives import atomic_write_bytes
import time
# --- merged from build_zh_names.py
ZH_OUTPUT, TITLE_CACHE, OFFICIAL = ROOT / "data/cache/zh_names_latest.json", ROOT / "data/cache/zh_names_titles.json", ROOT / "config/company-zh-names-v1.json"
ZH_SCHEMA, ZH_USER_AGENT = "v213-zh-names-v1", "InvestorIntelligence-research/1.0 (https://github.com/always7895/investor-intelligence)"
SPARQL, ZHWIKI_API, TITLE_TTL_SECONDS = "https://query.wikidata.org/sparql", "https://zh.wikipedia.org/w/api.php", 30 * 86400
EXCHANGES = {"Q82059": "US", "Q13677": "US", "Q217475": "JAPAN", "Q495372": "KOREA", "Q495364": "KOREA", "Q491503": "KOREA", "Q1019992": "SWEDEN", "Q2385849": "EUROPE", "Q478720": "EUROPE", "Q1146518": "EUROPE", "Q936563": "EUROPE", "Q171240": "UK", "Q496672": "HK"}
QUERY = 'SELECT ?item ?ticker ?ex ?title ?tw ?hant ?pub WHERE { VALUES ?ex { %s } ?item p:P414 ?st . ?st ps:P414 ?ex ; pq:P249 ?ticker . FILTER NOT EXISTS { ?st pq:P582 ?ended } OPTIONAL { ?art schema:about ?item ; schema:isPartOf <https://zh.wikipedia.org/> ; schema:name ?title . } OPTIONAL { ?item rdfs:label ?tw FILTER(lang(?tw) = "zh-tw") } OPTIONAL { ?item rdfs:label ?hant FILTER(lang(?hant) = "zh-hant") } OPTIONAL { ?item wdt:P31 wd:Q891723 . BIND("1" AS ?pub) } }'
CJK, LEGAL_SUFFIX, PARENTHETICAL, TAG = re.compile(r"[㐀-䶿一-鿿豈-﫿]"), re.compile(r"(股份有限公司|有限责任公司|有限責任公司|有限公司|有限|公司)$"), re.compile(r"\s*[（(][^）)]*[）)]\s*$"), re.compile(r"<[^>]+>")
SOURCES, IDENTITY = ("OFFICIAL", "ZHWIKI", "WIKIDATA_LABEL"), ROOT / "data/cache/identity_shards_latest.json"
SUFFIX_MARKET = {"TW": "TAIWAN", "TWO": "TAIWAN", "KS": "KOREA", "KQ": "KOREA", "T": "JAPAN", "ST": "SWEDEN", "PA": "EUROPE", "AS": "EUROPE", "BR": "EUROPE", "MI": "EUROPE", "L": "UK", "HK": "HK"}
ZH_Fetch = Callable[[str], bytes]
def ZH_http_get(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": ZH_USER_AGENT, "Accept": "application/json"}), timeout=120) as r: return r.read()
clean_name, ticker_key = (lambda raw: (name if CJK.search(name := shorter if CJK.search(shorter := LEGAL_SUFFIX.sub("", base).strip()) else base) and len(name) <= 40 else None) if raw and (base := PARENTHETICAL.sub("", TAG.sub("", raw)).strip()) is not None else None), (lambda market, ticker: f"{market}:{t}" if re.fullmatch(r"[A-Z0-9][A-Z0-9 .\-]{0,14}", t := (t0.lstrip("0").zfill(4) if market == "HK" and (t0 := ticker.strip().upper()).isdigit() else ticker.strip().upper())) else None)
def listings(fetch: ZH_Fetch) -> list[dict[str, str]]:
    rows = [{k: v["value"] for k, v in b.items()} for b in json.loads(fetch(SPARQL + "?format=json&query=" + urllib.parse.quote(QUERY % " ".join("wd:" + i for i in EXCHANGES))).decode("utf-8"))["results"]["bindings"]]
    if len(rows) < 1000: raise RuntimeError(f"ZH_NAMES_LISTINGS_TOO_FEW {len(rows)}")
    return rows
def render_titles(titles: list[str], cache: dict[str, Any], fetch: ZH_Fetch, now: float, max_parse: int, checkpoint: Callable[[dict[str, Any]], None] | None = None) -> int:
    parsed = 0
    for title in titles:
        if (entry := cache.get(title)) and now - entry.get("at", 0) < TITLE_TTL_SECONDS: continue
        if parsed >= max_parse: break
        try: shown = json.loads(fetch(ZHWIKI_API + "?action=parse&prop=displaytitle&format=json&formatversion=2&variant=zh-tw&page=" + urllib.parse.quote(title)).decode("utf-8")).get("parse", {}).get("displaytitle")
        except Exception: continue
        cache[title] = {"tw": TAG.sub("", shown or "").strip() or None, "at": now}; parsed += 1
        if checkpoint and parsed % 200 == 0: checkpoint(cache)
        time.sleep(0.05)
    return parsed
def load_official(path: Path = OFFICIAL) -> dict[str, list[str]]:
    names: dict[str, list[str]] = {}
    for e in json.loads(path.read_text(encoding="utf-8"))["names"]:
        key, name, src, url = ticker_key(e["market"], e["symbol"]), clean_name(e["name_zh"]), str(e.get("source") or "OFFICIAL"), str(e.get("source_url", ""))
        if not key or not name or not url.startswith("https://") or src not in ("OFFICIAL", "ZHWIKI") or (src == "ZHWIKI" and not url.startswith("https://zh.wikipedia.org/")): raise ValueError(f"ZH_OFFICIAL_ENTRY_INVALID {e.get('symbol')}")
        names[key] = [name, src]
    return names
listing_key = lambda symbol: (lambda base, dot, suffix: (lambda mkt, body: f"{mkt}:{(body.replace('-', ' ') if mkt == 'SWEDEN' else body.replace('-', '.') if mkt == 'US' else (body.lstrip('0').zfill(4) if mkt == 'HK' and body.isdigit() else body))}")(*((SUFFIX_MARKET[suffix], base) if dot and suffix in SUFFIX_MARKET else ("US", symbol.upper()))))(*symbol.upper().rpartition("."))
def names_for(symbols: list[str], identity_path: Path | None = None, names_path: Path | None = None, official_path: Path | None = None) -> dict[str, list[str]]:
    keys = {s: listing_key(s) for s in symbols}; wanted, found, conflicted = set(keys.values()), {}, set()
    try: found.update({k: v for k, v in load_official(official_path or OFFICIAL).items() if k in wanted})
    except (OSError, ValueError, KeyError, TypeError): pass
    try:
        doc, retained, first_named = json.loads((identity_path or IDENTITY).read_bytes().decode("utf-8")), {}, {}
        for sh in doc["symbol_shards"].values():
            for row in sh["rows"]:
                if (key := f"{row[2]}:{row[0]}") in wanted and key not in found:
                    retained[(str(row[1]), key)] = retained.get((str(row[1]), key), 0) + 1
                    if key not in first_named and len(row) >= 10 and row[9]: first_named[key] = list(row[9])
        conflicted.update(k for (_v, k), cnt in retained.items() if cnt > 1); found.update({k: n for k, n in first_named.items() if k not in conflicted})
    except (OSError, ValueError, KeyError, TypeError, AttributeError): pass
    try: names = json.loads((names_path or ZH_OUTPUT).read_bytes().decode("utf-8"))["names"]; [found.__setitem__(k, list(names[k])) for k in wanted - set(found) - conflicted if isinstance(names.get(k), list)]
    except (OSError, ValueError, KeyError, TypeError): pass
    return {s: found[k] for s, k in keys.items() if k in found}
def ZH_build(fetch: ZH_Fetch = ZH_http_get, now: datetime | None = None, cache: dict[str, Any] | None = None, max_parse: int = 400, official: dict[str, list[str]] | None = None, checkpoint: Callable[[dict[str, Any]], None] | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    now, cache, rows = now or datetime.now(timezone.utc), ({} if cache is None else cache), listings(fetch); titles = sorted({r["title"] for r in rows if r.get("title")}); parsed = render_titles(titles, cache, fetch, now.timestamp(), max_parse, checkpoint); cands, public, names, amb = {}, {}, {}, 0
    for r in rows:
        if not (key := ticker_key(EXCHANGES[r["ex"].rsplit("/", 1)[1]], r["ticker"])): continue
        t = r.get("title"); name, src = (clean_name((cache.get(t) or {}).get("tw")), "ZHWIKI") if t else (None, "ZHWIKI"); name, src = (name, src) if name else (clean_name(r.get("tw") or r.get("hant")), "WIKIDATA_LABEL")
        if name: cands.setdefault(key, set()).add((name, src)); (public.setdefault(key, set()).add(name) if r.get("pub") else None)
    for key, found in cands.items():
        best = {n for n, s in found if s == "ZHWIKI"} or {n for n, _ in found}; best = (best & public[key]) if len(best) > 1 and len(best & public.get(key, set())) == 1 else best
        if len(best) == 1: n = next(iter(best)); names[key] = [n, "ZHWIKI" if (n, "ZHWIKI") in found else "WIKIDATA_LABEL"]
        else: amb += 1
    names.update(official if official is not None else load_official()); doc = {"schema": ZH_SCHEMA, "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "sources": [{"id": "OFFICIAL", "url": "config/company-zh-names-v1.json"}, {"id": "ZHWIKI", "url": "https://zh.wikipedia.org/ (zh-tw display title)"}, {"id": "WIKIDATA_LABEL", "url": "https://www.wikidata.org/ (zh-tw/zh-hant label)"}], "stats": {"listings": len(rows), "titles": len(titles), "rendered_this_run": parsed, "names": len(names), "ambiguous_dropped": amb}, "names": dict(sorted(names.items()))}; return doc, cache
write_json = lambda path, value: atomic_write_bytes(path, json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), fsync_dir=False)
def ZH_main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); [p.add_argument(k, **kw) for k, kw in (("--output", {"type": Path, "default": ZH_OUTPUT}), ("--if-older-than-hours", {"type": float, "default": 0.0}), ("--max-parse", {"type": int, "default": 400}))]; args, now = p.parse_args(argv), datetime.now(timezone.utc)
    try: cache = c if isinstance(c := json.loads(TITLE_CACHE.read_text(encoding="utf-8")), dict) else {}
    except (OSError, ValueError): cache = {}
    try: prev = json.loads(args.output.read_text(encoding="utf-8")); age, pending = (now - datetime.strptime(prev["generated_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)).total_seconds() / 3600, prev.get("stats", {}).get("rendered_this_run", 0) >= args.max_parse
    except (OSError, ValueError, KeyError, TypeError): age, pending = None, False
    if age is not None and age < args.if_older_than_hours and not pending: print(json.dumps({"status": "SKIPPED_FRESH", "age_hours": round(age, 1)})); return 0
    try: doc, cache = ZH_build(now=now, cache=cache, max_parse=args.max_parse, checkpoint=lambda v: write_json(TITLE_CACHE, v))
    except Exception as err: print(json.dumps({"status": "FAILED", "error": f"{type(err).__name__}: {str(err)[:160]}"})); return 1
    for path, val in ((TITLE_CACHE, cache), (args.output, doc)): write_json(path, val)
    print(json.dumps({"status": "OK", **doc["stats"]})); return 0
if __name__ == "__main__": sys.exit(ZH_main(sys.argv[2:]) if sys.argv[1:2] == ["--zh-names"] else main())  # --zh-names: the merged Chinese-name collector
