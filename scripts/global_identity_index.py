#!/usr/bin/env python3
"""Strict Global Identity Catalog and Index Builder ('v213-global-identity-v1')."""
from __future__ import annotations
import argparse, csv, hashlib, io, json, os, re, sys
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping
SCHEMA_VERSION, CONTRACT_ID, MAX_FILE_BYTES = 1, "v213-global-identity-v1", 50 * 1024 * 1024; EXPECTED_OFFICIAL_URLS: dict[str, str] = {"nasdaq-listed": "https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt", "other-us-listed": "https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt", "twse-listed": "https://openapi.twse.com.tw/v1/opendata/t187ap03_L"}; VENUE_MAP_OTHER_US: dict[str, dict[str, str]] = {"A": {"venue": "NYSE American", "country": "United States", "market": "US"}, "N": {"venue": "NYSE", "country": "United States", "market": "US"}, "P": {"venue": "NYSE Arca", "country": "United States", "market": "US"}, "Z": {"venue": "Cboe BZX", "country": "United States", "market": "US"}, "V": {"venue": "IEX", "country": "United States", "market": "US"}}; DANGEROUS_OBJECT_KEYS = {"__proto__", "constructor", "prototype", "toString", "valueOf", "hasOwnProperty", "isPrototypeOf"}
class GlobalIdentityError(ValueError): pass
def _req(ok: Any, msg: str) -> None:
    if not ok: raise GlobalIdentityError(msg)
def _try(fn: Any, fmt: str, excs: Any = Exception):
    try: return fn()
    except excs as exc: raise GlobalIdentityError(f"{fmt}: {exc}") from exc
utc_now_iso = lambda: datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(65536): h.update(chunk)
    return h.hexdigest()
def _is_symlink_or_junction(path: Path) -> bool:
    try: return bool(path.is_symlink() or os.path.islink(path) or (hasattr(os.path, 'isjunction') and os.path.isjunction(path)) or (hasattr(path, 'is_junction') and path.is_junction()) or (sys.platform == 'win32' and getattr(os.lstat(path), 'st_file_attributes', 0) & 1024))
    except (OSError, ValueError): return True
def validate_path_safety(path: Path, must_exist: bool = True) -> Path:
    resolved = path.resolve(); _req(".." not in path.parts, f"Path traversal not permitted: {path}")
    if must_exist:
        _req(resolved.exists(), f"Path does not exist: {path}"); _req(not (_is_symlink_or_junction(path) or _is_symlink_or_junction(resolved)), f"Symlinks and junctions forbidden: {path}")
        for parent in path.parents: _req(not (parent.exists() and _is_symlink_or_junction(parent)), f"Ancestor symlink forbidden: {parent}")
    return resolved
@dataclass(frozen=True)
class GlobalIdentityRecord:
    venue: str; market: str; country: str; symbol: str; native_symbol: str; security_name: str; native_name: str | None; security_class: str; currency: str; source_feed: str; source_url: str
    def to_dict(self) -> dict[str, Any]: return asdict(self)
_CLASS_RULES = (    (re.compile(r"(?:\bpreferred\b|\bpfd\b|%\s*pr\b|\bseries\s+[a-z0-9]+\s+pref|\bpr[a-z]?\b|\b特別股\b)", re.I), "PREFERRED_STOCK"),    (re.compile(r"(?:\bwarrant\b|\bwarrants\b|\bwt\b|\bwts\b|\b認購權證\b|\b認售權證\b)", re.I), "WARRANT"),    (re.compile(r"(?:\bunits?\b|\bunt\b)", re.I), "UNIT"), (re.compile(r"(?:\brights?\b|\brts?\b)", re.I), "RIGHTS"),    (re.compile(r"(?:\bamerican\s+depositary\s+shares?\b|\bads\b|\badr\b|\bdepositary\s+shares?\b)", re.I), "ADR"),    (re.compile(r"\b(?:common stock|ordinary shares?|common shares?)\b", re.I), "COMMON_STOCK"),)
def classify_security(name: str, is_etf: bool) -> str: return "ETF" if is_etf else next((cls for rx, cls in _CLASS_RULES if rx.search(name)), "REVIEW_REQUIRED")
normalize_name_for_index = lambda name: re.sub(r"\s+", " ", name).strip().lower()
def parse_collection(collection_dir: Path) -> tuple[list[GlobalIdentityRecord], dict[str, list[dict[str, Any]]], str]:
    collection_dir = validate_path_safety(collection_dir, must_exist=True); _req(collection_dir.is_dir(), f"Collection path must be a directory: {collection_dir}"); _req((receipts_path := collection_dir / "receipts.json").is_file(), f"Missing receipts.json in collection: {collection_dir}"); validate_path_safety(receipts_path, must_exist=True); _req(receipts_path.stat().st_size <= MAX_FILE_BYTES, f"receipts.json exceeds size limit: {receipts_path}"); receipts_data = _try(lambda: json.loads(receipts_path.read_text(encoding="utf-8")), "Invalid receipts.json"); receipts_sha, sources = sha256_file(receipts_path), receipts_data.get("sources", []); _req(isinstance(sources, list) and sources, "receipts.json sources must be a non-empty list"); records, seen_venues_symbols, conflicts = [], {}, {}
    for src in sources:
        if not isinstance(src, dict) or (source_id := src.get("source")) not in EXPECTED_OFFICIAL_URLS: continue
        _req(EXPECTED_OFFICIAL_URLS[source_id] == (url := src.get("url", "")), f"Source URL mismatch for {source_id}: {url}")
        if not (json_file := collection_dir / f"{source_id}.json").is_file(): continue
        validate_path_safety(json_file, must_exist=True); _req(json_file.stat().st_size <= MAX_FILE_BYTES, f"Data file exceeds size limit: {json_file}"); exp = src.get("projectedSha256")
        if exp: _req((act := sha256_file(json_file)) == exp, f"Projected SHA256 mismatch for {source_id}: expected {exp}, got {act}")
        payload = _try(lambda: json.loads(json_file.read_text(encoding="utf-8")), f"Invalid JSON in {json_file}"); rows = payload if isinstance(payload, list) else next((payload[k] for k in ("data", "rows", "records") if isinstance(payload, dict) and isinstance(payload.get(k), list)), [])
        for row in rows:
            if not isinstance(row, dict): continue
            rec: GlobalIdentityRecord | None = None
            if source_id in ("nasdaq-listed", "other-us-listed"):
                sym = str((row.get("Symbol") if source_id == "nasdaq-listed" else (row.get("ACT Symbol") or row.get("Symbol"))) or "").strip().upper()
                if not sym or sym.startswith("FILE CREATION TIME") or str(row.get("Test Issue") or "N").strip().upper() == "Y": continue
                v_info = {"venue": "NASDAQ", "market": "US", "country": "United States"} if source_id == "nasdaq-listed" else VENUE_MAP_OTHER_US.get(str(row.get("Exchange") or "").strip().upper(), {"venue": "OTHER_US", "country": "United States", "market": "US"}); name = str(row.get("Security Name") or "").strip(); rec = GlobalIdentityRecord(venue=v_info["venue"], market=v_info["market"], country=v_info["country"], symbol=sym, native_symbol=sym, security_name=name, native_name=None, security_class=classify_security(name, str(row.get("ETF") or "N").strip().upper() == "Y"), currency="USD", source_feed=source_id, source_url=url)
            elif source_id == "twse-listed" and (code := str(row.get("公司代號") or row.get("Symbol") or "").strip()): name_zh, short_zh = str(row.get("公司名稱") or "").strip(), str(row.get("公司簡稱") or "").strip(); name_full = name_zh or short_zh; rec = GlobalIdentityRecord(venue="TWSE", market="TAIWAN", country="Taiwan", symbol=code, native_symbol=code, security_name=name_full, native_name=short_zh if short_zh != name_full else None, security_class="REVIEW_REQUIRED", currency="TWD", source_feed=source_id, source_url=url)
            if rec is not None:
                key, existing = f"{rec.venue}:{rec.symbol}", seen_venues_symbols.get(f"{rec.venue}:{rec.symbol}")
                if existing is None: seen_venues_symbols[key] = rec; records.append(rec)
                elif existing.security_name != rec.security_name or existing.security_class != rec.security_class: conflicts.setdefault(key, [existing.to_dict()]).append(rec.to_dict())
    return ([r for r in records if f"{r.venue}:{r.symbol}" not in conflicts] if conflicts else records), conflicts, receipts_sha
def build_catalog_and_indexes(records: list[GlobalIdentityRecord], conflicts: dict[str, list[dict[str, Any]]], receipts_sha: str) -> dict[str, Any]:
    by_venue_and_symbol, by_symbol, by_name = {}, {}, {}
    for idx, rec in enumerate(records):
        by_venue_and_symbol[f"{rec.venue}:{rec.symbol}"] = idx
        if (sym_key := rec.native_symbol.upper()) not in DANGEROUS_OBJECT_KEYS: by_symbol.setdefault(sym_key, []).append(idx)
        norm_name = ""
        if rec.security_name and (norm_name := normalize_name_for_index(rec.security_name)) and norm_name not in DANGEROUS_OBJECT_KEYS: by_name.setdefault(norm_name, []).append(idx)
        if rec.native_name and (norm_native := normalize_name_for_index(rec.native_name)) and norm_native != norm_name and norm_native not in DANGEROUS_OBJECT_KEYS: by_name.setdefault(norm_native, []).append(idx)
    return {"schema_version": SCHEMA_VERSION, "contract_id": CONTRACT_ID, "generated_at": utc_now_iso(), "collection_receipts_sha256": receipts_sha, "records_count": len(records), "indexed_symbols_count": len(by_symbol), "indexed_names_count": len(by_name), "conflicts_count": len(conflicts), "records": [r.to_dict() for r in records], "indexes": {"by_venue_and_symbol": by_venue_and_symbol, "by_symbol": by_symbol, "by_name": by_name}, "conflicts": conflicts}
ADDITIONAL_VENUE_PARSERS: dict[str, dict[str, Any]] = {    "TPEx": {"mic": "ROCO", "market": "TAIWAN", "country": "Taiwan", "ccy": "TWD", "suffix": ".TWO", "pad": 0, "sym": ("SecuritiesCompanyCode", "公司代號", "Code"), "name": ("CompanyName", "公司名稱", "Name")},    "JPX": {"mic": "XTKS", "market": "JAPAN", "country": "Japan", "ccy": "JPY", "suffix": ".T", "pad": 4, "sym": ("Local Code", "コード", "Code"), "name": ("Name (English)", "銘柄名", "Name")},    "KRX": {"mic": "XKRX", "market": "KOREA", "country": "Korea", "ccy": "KRW", "suffix": ".KS", "pad": 6, "sym": ("종목코드", "Code", "Symbol"), "name": ("회사명", "Name"), "route": ("시장구분", {"코스닥": ".KQ", "KOSDAQ": ".KQ"})},    "HKEX": {"mic": "XHKG", "market": "HONG_KONG", "country": "Hong Kong", "ccy": "HKD", "suffix": ".HK", "pad": 4, "sym": ("Stock Code", "Code"), "name": ("Name of Securities", "Name")},    "LSE": {"mic": "XLON", "market": "UK", "country": "United Kingdom", "ccy": "GBX", "suffix": ".L", "pad": 0, "sym": ("tidm", "TIDM", "Code"), "name": ("issuername", "Issuer Name", "Name")},    "Xetra": {"mic": "XETR", "market": "GERMANY", "country": "Germany", "ccy": "EUR", "suffix": ".DE", "pad": 0, "sym": ("Mnemonic", "Symbol"), "name": ("Instrument", "Name")},    "Euronext": {"mic": "XPAR", "market": "EUROPE", "country": "Europe", "ccy": "EUR", "suffix": ".PA", "pad": 0, "sym": ("Symbol",), "name": ("Name",), "route": ("Market", {"Euronext Paris": ".PA", "Euronext Amsterdam": ".AS", "Euronext Brussels": ".BR", "Euronext Lisbon": ".LS", "Euronext Milan": ".MI", "Oslo Børs": ".OL", "Euronext Dublin": ".IR"})},    "Nasdaq Nordic": {"mic": "XSTO", "market": "NORDIC", "country": "Nordic", "ccy": "SEK", "suffix": ".ST", "pad": 0, "sym": ("symbol", "Symbol"), "name": ("fullName", "Name"), "route": ("market", {"Stockholm": ".ST", "Helsinki": ".HE", "Copenhagen": ".CO", "Iceland": ".IC"})},    "TSX": {"mic": "XTSE", "market": "CANADA", "country": "Canada", "ccy": "CAD", "suffix": ".TO", "pad": 0, "sym": ("Symbol", "Root Ticker"), "name": ("Name", "Company")},    "ASX": {"mic": "XASX", "market": "AUSTRALIA", "country": "Australia", "ccy": "AUD", "suffix": ".AX", "pad": 0, "sym": ("ASX code", "Code"), "name": ("Company name", "Name")},    "SIX": {"mic": "XSWX", "market": "SWITZERLAND", "country": "Switzerland", "ccy": "CHF", "suffix": ".SW", "pad": 0, "sym": ("Symbol", "ShortName"), "name": ("Company", "Name")},    "NSE": {"mic": "XNSE", "market": "INDIA", "country": "India", "ccy": "INR", "suffix": ".NS", "pad": 0, "sym": ("SYMBOL", "Symbol"), "name": ("NAME OF COMPANY", "Name")},}
_ROUTE_CCY, _RE_YAHOO_SAFE = {".HE": "EUR", ".CO": "DKK", ".IC": "ISK", ".OL": "NOK"}, re.compile(r"^[A-Z0-9][A-Z0-9\-&]{0,14}$")
def canonical_yahoo_ticker(venue: str, native_symbol: str, route_value: str = "") -> str | None:
    spec, raw = ADDITIONAL_VENUE_PARSERS.get(venue), str(native_symbol or "").strip().upper()
    if spec is None or not raw: return None
    raw = re.sub(r"[\s./]+", "-", raw.rstrip(".") if venue == "LSE" else raw)
    if spec["pad"] and raw.isdigit(): raw = raw.zfill(spec["pad"])
    suffix = spec["suffix"]
    if "route" in spec: suffix = next((s for k, s in spec["route"][1].items() if k.upper() == str(route_value or "").strip().upper()), None if venue in ("Euronext", "Nasdaq Nordic") and route_value else suffix)
    return f"{raw}{suffix}" if suffix and _RE_YAHOO_SAFE.fullmatch(raw) else None
def parse_venue_rows(venue: str, rows: list[Mapping[str, Any]], *, source_url: str = "", adr_map: Mapping[str, str] | None = None) -> list[dict[str, Any]]:
    _req((spec := ADDITIONAL_VENUE_PARSERS.get(venue)) is not None, f"Unsupported venue: {venue}"); pick, out = (lambda row, keys: next((str(row[k]).strip() for k in keys if row.get(k) not in (None, "")), "")), {}
    for row in rows:
        if not isinstance(row, Mapping): continue
        native, name = pick(row, spec["sym"]), pick(row, spec["name"]); yahoo = canonical_yahoo_ticker(venue, native, pick(row, (spec["route"][0],)) if "route" in spec else ""); category = " ".join(str(row.get(k) or "") for k in ("category", "assetClass", "type", "Section/Products")).upper()
        if not yahoo or not name or any(t in category for t in ("TEST", "WARRANT", "BOND")): continue
        sec_class, suffix = classify_security(name, any(t in category for t in ("ETF", "ETN", "FUND"))), "." + yahoo.rsplit(".", 1)[1]; out.setdefault(yahoo, {"yahoo_symbol": yahoo, "native_symbol": native.upper(), "venue": venue, "venue_code": spec["mic"], "market": spec["market"], "country": spec["country"], "currency": str(row.get("currency") or row.get("Currency") or _ROUTE_CCY.get(suffix, spec["ccy"])).strip() or spec["ccy"], "name": name[:120], "security_class": "COMMON_STOCK" if sec_class == "REVIEW_REQUIRED" else sec_class, "adr": (adr_map or {}).get(yahoo) or (str(row.get("adr_ticker") or "").strip().upper() or None), "source_url": source_url})
    return [out[k] for k in sorted(out)]
def load_venue_roster(path: Path, venue: str, *, source_url: str = "", adr_map: Mapping[str, str] | None = None) -> list[dict[str, Any]]:
    path = validate_path_safety(Path(path), must_exist=True); _req(path.is_file() and path.stat().st_size <= MAX_FILE_BYTES, f"Roster file missing or over size limit: {path}"); text = path.read_text(encoding="utf-8-sig")
    if text.lstrip()[:1] in ("[", "{"): doc = json.loads(text); rows = doc if isinstance(doc, list) else next((doc[k] for k in ("data", "rows", "records") if isinstance(doc.get(k), list)), [])
    else: first = text.splitlines()[0] if text else ""; rows = list(csv.DictReader(io.StringIO(text), delimiter=max(",;|\t", key=first.count)))
    return parse_venue_rows(venue, rows, source_url=source_url, adr_map=adr_map)
roster_to_identity_rows = lambda records: [[r["yahoo_symbol"], r["venue"].upper(), r["market"], r["country"], r["name"], None, r["security_class"], r["currency"], 9, None] for r in records]
def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__); parser.add_argument("--collection", required=True, help="Path to collection directory"); parser.add_argument("--output", required=True, help="Path to output JSON file"); args = parser.parse_args(); collection_path, output_path = Path(args.collection), Path(args.output)
    try:
        _req(".." not in output_path.parts, "Path traversal not permitted in output path"); validate_path_safety(output_path.parent, must_exist=True); records, conflicts, receipts_sha = parse_collection(collection_path); output_path.write_text(json.dumps(build_catalog_and_indexes(records, conflicts, receipts_sha), ensure_ascii=False, indent=2), encoding="utf-8"); print(f"GLOBAL_IDENTITY_INDEX_SUCCESS: {len(records)} records indexed from {collection_path} to {output_path}"); return 0
    except Exception as exc: print(f"GLOBAL_IDENTITY_INDEX_ERROR: {exc}", file=sys.stderr); return 1
if __name__ == "__main__": sys.exit(main())
