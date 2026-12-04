#!/usr/bin/env python3
"""Reviewed corporate-action registry and bounded SEC merger-form discovery."""
from __future__ import annotations
import argparse, json, re, sys, urllib.request
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse
import core_primitives as cp

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG, DEFAULT_LAYERS = ROOT / "config" / "corporate-actions-v1.json", ROOT / "config" / "bottleneck-layers-v3.json"
DEFAULT_TICKERS = ROOT / "data" / "cache" / "v21" / "company_tickers_exchange.json"
REGISTRY_FIELDS = frozenset({"schema_version", "entries"})
ENTRY_FIELDS = frozenset({"target_market", "target_symbol", "acquirer_market", "acquirer_symbol", "kind", "exchange_ratio",
                          "cash_per_share", "currency", "announced_on", "expected_close", "status", "status_on", "source_url", "source_date", "review_by"})
DISTRIBUTION_FIELDS = frozenset({"target_market", "target_symbol", "kind", "status", "distribution_date", "related_market",
                                 "related_symbol", "shares_per_share", "source_url", "source_date", "review_by"})
FORMS = frozenset({"425", "DEFM14A", "PREM14A", "S-4", "SC TO-T", "SC 14D9"})
SEC_FORMS_URL, TICKERS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json", "https://www.sec.gov/files/company_tickers_exchange.json"
SYMBOL, CLOSE = re.compile(r"[A-Z0-9][A-Z0-9.-]{0,14}\Z"), re.compile(r"(?:20\d{2}-(?:H[12]|Q[1-4])|(?:first|second) half of calendar year 20\d{2})\Z")
MAX_FILE, MAX_SUBMISSION = 256 * 1024, 24 * 1024 * 1024

def _req(cond: bool, code: str) -> None:
    if not cond: raise ValueError(code)
def _pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in items: _req(k not in out, "CORPORATE_ACTION_DUPLICATE_JSON_KEY"); out[k] = v
    return out
def _json(raw: bytes, bound: int) -> Any:
    _req(len(raw) <= bound, "CORPORATE_ACTION_INPUT_TOO_LARGE")
    return json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs, parse_constant=lambda _: (_ for _ in ()).throw(ValueError("NONFINITE_JSON")))
def _day(value: Any) -> date:
    _req((d := cp.parse_iso_day(value)) is not None, "CORPORATE_ACTION_BAD_DATE")
    return d  # type: ignore[return-value]
_finite_positive = lambda v: cp.pos_float(v) is not None

def _filing_url(value: Any) -> bool:
    if not isinstance(value, str) or len(value) > 400 or any(ord(c) < 33 for c in value): return False
    try: p = urlparse(value)
    except ValueError: return False
    return (p.scheme == "https" and p.hostname == "www.sec.gov" and not p.username and not p.password and p.port is None
            and not p.query and not p.fragment and re.fullmatch(r"/Archives/edgar/data/\d{1,10}/\d{18}/[A-Za-z0-9_.-]+\.html?", p.path) is not None)

load_actions = lambda path=None, *, today=None: load_actions_bytes(Path(DEFAULT_CONFIG if path is None else path).read_bytes(), today=today)

def _check_syms(raw: dict[str, Any], second: str, c_sym: str, c_mkt: str, c_self: str) -> None:
    for k in ("target_symbol", second): _req(isinstance(raw[k], str) and bool(SYMBOL.fullmatch(raw[k])), c_sym)
    _req(raw["target_symbol"] != raw[second], c_self)
    _req(raw["target_market"] == "US" and raw[second.replace("_symbol", "_market")] == "US", c_mkt)

def load_actions_bytes(raw: bytes, *, today: date | None = None) -> dict[str, Any]:
    _req(type(raw) is bytes, "CORPORATE_ACTION_BYTES_REQUIRED"); doc = _json(raw, MAX_FILE)
    _req(isinstance(doc, dict) and set(doc) == REGISTRY_FIELDS and type(doc["schema_version"]) is int and doc["schema_version"] == 1 and isinstance(doc["entries"], list), "CORPORATE_ACTION_SCHEMA")
    _req(len(doc["entries"]) <= 200, "CORPORATE_ACTION_LIMIT"); today = date.today() if today is None else today; _req(isinstance(today, date), "CORPORATE_ACTION_CLOCK")
    entries, pending, dist_keys = [], set(), set()
    for r in doc["entries"]:
        _req(isinstance(r, dict), "CORPORATE_ACTION_ENTRY_FIELDS")
        if r.get("kind") == "DISTRIBUTION":
            _req(set(r) in (DISTRIBUTION_FIELDS, DISTRIBUTION_FIELDS | {"entitlement_receipts"}), "CORPORATE_ACTION_DISTRIBUTION_FIELDS")
            _req(r["status"] == "CLOSED", "CORPORATE_ACTION_DISTRIBUTION_NOT_CLOSED")
            _check_syms(r, "related_symbol", "CORPORATE_ACTION_DISTRIBUTION_SYMBOL", "CORPORATE_ACTION_DISTRIBUTION_MARKET", "CORPORATE_ACTION_DISTRIBUTION_SELF")
            _req(_finite_positive(r["shares_per_share"]) and r["shares_per_share"] <= 10000, "CORPORATE_ACTION_DISTRIBUTION_RATIO")
            _req(_filing_url(r["source_url"]), "CORPORATE_ACTION_DISTRIBUTION_SOURCE")
            dd, sd, rv = _day(r["distribution_date"]), _day(r["source_date"]), _day(r["review_by"]) if r["review_by"] is not None else None
            _req(sd >= dd and (rv is None or rv >= dd), "CORPORATE_ACTION_DISTRIBUTION_CHRONOLOGY")
            if "entitlement_receipts" in r:
                from distribution_adjusted_returns import validate_entitlement_receipts
                validate_entitlement_receipts(r["entitlement_receipts"])
                _req(not any(_day(x["approved_on"]) < sd for x in r["entitlement_receipts"]), "CORPORATE_ACTION_ENTITLEMENT_REVIEW_DATE")
            if sd > today or ("entitlement_receipts" in r and any(_day(x["approved_on"]) > today for x in r["entitlement_receipts"])): continue
            key = (r["target_symbol"], r["distribution_date"], r["related_symbol"])
            _req(key not in dist_keys, "CORPORATE_ACTION_DUPLICATE_DISTRIBUTION"); dist_keys.add(key); entries.append({**r, "flags": []}); continue
        _req(set(r) == ENTRY_FIELDS, "CORPORATE_ACTION_ENTRY_FIELDS")
        _check_syms(r, "acquirer_symbol", "CORPORATE_ACTION_SYMBOL", "CORPORATE_ACTION_MARKET_UNSUPPORTED", "CORPORATE_ACTION_SELF_DEAL")
        _req(r["kind"] in ("ALL_STOCK", "CASH", "MIXED"), "CORPORATE_ACTION_KIND"); _req(r["status"] in ("PENDING", "CLOSED", "TERMINATED"), "CORPORATE_ACTION_STATUS")
        _req(_filing_url(r["source_url"]), "CORPORATE_ACTION_SOURCE")
        ann, st_on, src_on, rev_on = _day(r["announced_on"]), _day(r["status_on"]), _day(r["source_date"]), _day(r["review_by"]) if r["review_by"] is not None else None
        _req(st_on >= ann and src_on >= st_on and (rev_on is None or rev_on >= ann), "CORPORATE_ACTION_CHRONOLOGY")
        close, ratio, cash = r["expected_close"], r["exchange_ratio"], r["cash_per_share"]
        _req(isinstance(close, str) and (bool(CLOSE.fullmatch(close)) or cp.canonical_day(close)), "CORPORATE_ACTION_CLOSE_WINDOW")
        if r["kind"] in ("ALL_STOCK", "MIXED"): _req(_finite_positive(ratio), "CORPORATE_ACTION_RATIO")
        else: _req(ratio is None, "CORPORATE_ACTION_CASH_RATIO")
        if r["kind"] in ("CASH", "MIXED"): _req(_finite_positive(cash) and isinstance(r["currency"], str) and bool(re.fullmatch("[A-Z]{3}", r["currency"])), "CORPORATE_ACTION_CASH")
        else: _req(cash is None and r["currency"] is None, "CORPORATE_ACTION_ALL_STOCK_CASH")
        if src_on > today: continue
        if r["status"] == "PENDING": _req(r["target_symbol"] not in pending, "CORPORATE_ACTION_DUPLICATE_PENDING_TARGET"); pending.add(r["target_symbol"])
        entries.append({**r, "flags": (["REVIEW_DATE_UNSET"] if rev_on is None else ["REVIEW_OVERDUE"] if rev_on < today else []) if r["status"] == "PENDING" else []})
    return {"schema_version": 1, "entries": entries}

pending_targets = lambda doc: {e["target_symbol"]: e for e in doc["entries"] if e["status"] == "PENDING"}

def _put_note(notes: dict[str, dict[str, Any]], syms: tuple[str, str], note: dict[str, Any]) -> None:
    for s in syms: _req(s not in notes or notes[s] == note, "CORPORATE_ACTION_NOTE_CONFLICT"); notes[s] = note

def public_notes(doc: dict[str, Any], *, asof: date) -> dict[str, dict[str, Any]]:
    notes: dict[str, dict[str, Any]] = {}
    for e in doc["entries"]:
        if e["status"] == "PENDING" and _day(e["announced_on"]) <= asof:
            _put_note(notes, (e["target_symbol"], e["acquirer_symbol"]), {k: e[k] for k in ("target_symbol", "acquirer_symbol", "kind", "status", "exchange_ratio", "cash_per_share", "currency", "expected_close", "source_url")})
    for rows in completed_distributions(doc, asof=asof).values():
        for e in rows: _put_note(notes, (e["target_symbol"], e["related_symbol"]), distribution_note(e))
    return notes

def completed_distributions(doc: dict[str, Any], *, asof: date | None = None) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for e in doc["entries"]:
        if e["kind"] == "DISTRIBUTION" and e["status"] == "CLOSED" and (asof is None or _day(e["distribution_date"]) <= asof):
            grouped.setdefault(e["target_symbol"], []).append(e)
    for rows in grouped.values(): rows.sort(key=lambda x: (x["distribution_date"], x["related_symbol"]))
    return grouped
distribution_note = lambda entry: {k: entry[k] for k in ("target_market", "target_symbol", "kind", "status", "distribution_date", "related_market", "related_symbol", "shares_per_share", "source_url", "source_date", "review_by")}
def _us_layer_symbols(layers_path: Path) -> list[str]:
    import active_pool
    if Path(layers_path) == DEFAULT_LAYERS and active_pool.load(Path(layers_path).parent.parent) is not None:
        return sorted(s for s in active_pool.symbols(Path(layers_path).parent.parent) if "." not in s and SYMBOL.fullmatch(s))
    doc = _json(Path(layers_path).read_bytes(), MAX_SUBMISSION); _req(isinstance(doc, dict) and isinstance(doc.get("layers"), list), "CORPORATE_ACTION_LAYERS")
    syms: set[str] = set()
    for layer in doc["layers"]:
        _req(isinstance(layer, dict) and isinstance(layer.get("capturers"), list), "CORPORATE_ACTION_LAYERS")
        for cap in layer["capturers"]:
            _req(isinstance(sym := cap.get("symbol") if isinstance(cap, dict) else None, str), "CORPORATE_ACTION_LAYER_SYMBOL")
            if "." not in sym and SYMBOL.fullmatch(sym): syms.add(sym)
    return sorted(syms)

def _cik_map(body: bytes) -> dict[str, int]:
    doc = _json(body, MAX_SUBMISSION); _req(isinstance(doc, dict) and isinstance(doc.get("fields"), list) and isinstance(doc.get("data"), list), "CORPORATE_ACTION_CIK_MAP")
    fields = doc["fields"]; _req("ticker" in fields and "cik" in fields and len(fields) == len(set(fields)), "CORPORATE_ACTION_CIK_FIELDS")
    out: dict[str, int] = {}
    for raw in doc["data"]:
        _req(isinstance(raw, list) and len(raw) == len(fields), "CORPORATE_ACTION_CIK_ROW")
        row = dict(zip(fields, raw)); t, c = row["ticker"], row["cik"]
        if isinstance(t, str) and type(c) is int and c > 0: out[t.upper()] = c
    return out

def merger_rows(recent: Any, today: date, days: int = 30) -> list[tuple[str, str, str, str]]:
    _req(isinstance(recent, dict), "CORPORATE_ACTION_SEC_RECENT")
    cols = [recent.get(k) for k in ("form", "filingDate", "accessionNumber", "primaryDocument")]
    _req(not any(not isinstance(x, list) for x in cols) and len({len(x) for x in cols}) == 1, "CORPORATE_ACTION_SEC_COLUMNS")
    cutoff, rows = today - timedelta(days=days), []
    for form, filed, acc, pri in zip(*cols):
        if form not in FORMS or not cutoff <= _day(filed) <= today: continue
        _req(all(isinstance(v, str) and len(v) <= 120 for v in (acc, pri)), "CORPORATE_ACTION_SEC_ROW"); rows.append((form, filed, acc, pri))
    return rows

def discover_filings(*, today: date, fetch: Callable[[str], bytes], cik_by: dict[str, int], layers_path: Path = DEFAULT_LAYERS, config_path: Path = DEFAULT_CONFIG) -> dict[str, Any]:
    actions, syms, results, missing = load_actions(config_path, today=today), _us_layer_symbols(layers_path), [], []
    reg = {v for e in actions["entries"] for v in (e.get("target_symbol"), e.get("acquirer_symbol"), e.get("related_symbol")) if v is not None}
    for sym in syms:
        if type(cik := cik_by.get(sym)) is not int or not 0 < cik < 10**10: missing.append(sym); continue
        url = SEC_FORMS_URL.format(cik=cik); data = _json(fetch(url), MAX_SUBMISSION)
        recent = data.get("filings", {}).get("recent") if isinstance(data, dict) else None
        for form, filed, acc, _ in merger_rows(recent, today):
            results.append({"symbol": sym, "form": form, "filed": filed, "accession": acc, "sec_submissions_url": url, "registered": sym in reg})
    results.sort(key=lambda r: (r["symbol"], r["filed"], r["form"], r["accession"]))
    return {"as_of": today.isoformat(), "window_days": 30, "checked_symbols": syms, "missing_ciks": missing, "filings": results,
            "unregistered": [r for r in results if not r["registered"]], "review_overdue": [r["target_symbol"] for r in actions["entries"] if "REVIEW_OVERDUE" in r["flags"]]}

def _sec_fetch(url: str) -> bytes:
    _req(url.startswith("https://data.sec.gov/submissions/CIK") and url.endswith(".json") or url == TICKERS_URL, "CORPORATE_ACTION_SEC_HOST")
    from sec_contact_headers import sec_identity_headers
    with urllib.request.urlopen(urllib.request.Request(url, headers=sec_identity_headers("InvestorIntelligence/CorporateActions")), timeout=30) as resp: return resp.read()

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("command", choices=("validate", "discover")); ap.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    ap.add_argument("--layers", type=Path, default=DEFAULT_LAYERS); ap.add_argument("--tickers", type=Path, default=DEFAULT_TICKERS)
    ap.add_argument("--as-of", type=str, default=date.today().isoformat()); ap.add_argument("--fixture-dir", type=Path, default=None)
    args = ap.parse_args(argv)
    try:
        today = _day(args.as_of)
        if args.command == "validate":
            acts = load_actions(args.config, today=today); out = {"status": "OK", "entries": len(acts["entries"]), "overdue": [r["target_symbol"] for r in acts["entries"] if r["flags"]]}
        else:
            fetch = _sec_fetch if args.fixture_dir is None else (lambda u: (args.fixture_dir / u.rsplit("/", 1)[-1]).read_bytes())
            map_body = args.tickers.read_bytes() if (args.fixture_dir is not None or args.tickers.exists()) else fetch(TICKERS_URL)
            out = discover_filings(today=today, fetch=fetch, cik_by=_cik_map(map_body), layers_path=args.layers, config_path=args.config)
        print(json.dumps(out, ensure_ascii=False, sort_keys=True))
        return 2 if args.command == "discover" and (out["unregistered"] or out["missing_ciks"]) else 0
    except (OSError, ValueError, KeyError, TypeError, OverflowError, UnicodeError, RuntimeError) as err:
        print(json.dumps({"status": "FAILED", "reason": type(err).__name__, "code": str(err)[:100]})); return 1

if __name__ == "__main__": sys.exit(main())
