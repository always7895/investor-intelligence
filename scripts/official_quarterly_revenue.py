#!/usr/bin/env python3
"""Official comparative-quarter revenue records (Astra contract L18-5351-CURATED-01, operator 2026-09-27)."""
from __future__ import annotations
import json, urllib.parse
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Mapping
import core_primitives as cp

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config" / "official-quarterly-revenue-v1.json"
SCHEMA, EVIDENCE_VERSION = "official-quarterly-revenue-v1", "official-quarterly-revenue-evidence-v1"
MAX_OVERLAP_DELTA, MAX_CURRENT_YOY_DELTA, PREV_YOY_TOLERANCE, MAX_AMOUNT = 1000.0, 0.00001, 1e-12, 10 ** 15
PUBLISHER_HOSTS = {"etron.com"}
REASONS = ("NO_RECORD", "PERIOD_MISMATCH", "CURRENCY_UNVERIFIED", "CROSS_CHECK_MISMATCH", "INVALID_RECORD", "AMBIGUOUS_RECORD")
RECORD_KEYS = {"id", "symbol", "status", "issuer", "publisher", "applies_to_quarter_end", "previous_quarter_end", "currency", "unit",
               "unit_multiplier", "scope", "accounting_standard", "metric", "documents", "previous_pair", "current_pair", "restatement_check", "review"}
ISSUER_KEYS, PAIR_KEYS = {"name_en", "name_zh", "short_name_zh", "ticker", "exchange"}, {"current", "prior_year"}
DOCUMENT_KEYS = {"id", "title", "url", "publisher", "published_date", "retrieved_at", "byte_size", "sha256", "assurance"}
CLAIM_KEYS = {"amount", "start", "end", "period_kind", "document_id", "page_label", "note", "row"}
RESTATEMENT_KEYS = {"status", "document_id", "half_year_claims", "reconciliations"}
RECONCILIATION_KEYS = {"period", "half_year_amount", "current_quarter_amount", "derived_q1_amount", "q1_claim_amount", "difference"}
REVIEW_KEYS = {"checked_at", "receipt"}
FIXED = {"status": "VERIFIED", "currency": "TWD", "unit": "THOUSANDS", "unit_multiplier": 1000, "scope": "CONSOLIDATED", "accounting_standard": "IAS34_TW_FSC", "metric": "TOTAL_REVENUE"}

class RecordError(ValueError):
    def __init__(self, reason: str, detail: str) -> None: super().__init__(f"{reason}: {detail}"); self.reason = reason

def _fail(detail: str, reason: str = "INVALID_RECORD") -> RecordError: return RecordError(reason, detail)
def _req(cond: bool, detail: str, reason: str = "INVALID_RECORD") -> None:
    if not cond: raise _fail(detail, reason)

def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in pairs: _req(k not in out, f"duplicate JSON key {k!r}", "AMBIGUOUS_RECORD"); out[k] = v
    return out

def _object(value: Any, keys: set[str], where: str) -> dict[str, Any]:
    _req(isinstance(value, dict) and set(value) == keys, f"{where} must be an object with exactly {sorted(keys)}")
    return value

def _text(value: Any, limit: int, where: str) -> str:
    _req(isinstance(value, str) and bool(value.strip()) and len(value) <= limit and not any(ord(c) < 32 or 0x7f <= ord(c) < 0xa0 or 0xd800 <= ord(c) < 0xe000 for c in value),
         f"{where} must be a non-empty single-line string of at most {limit} characters")
    return value

def _date(value: Any, where: str) -> date:
    _req(isinstance(value, str) and len(value) == 10, f"{where} must be YYYY-MM-DD")
    try: day = date.fromisoformat(value)
    except ValueError as err: raise _fail(f"{where} is not a calendar date") from err
    _req(1990 <= day.year <= 2100, f"{where} is out of range")
    return day

def _utc(value: Any, where: str) -> datetime:
    _req((dt := cp.parse_utc_iso(value, strict_z=True)) is not None, f"{where} must be YYYY-MM-DDTHH:MM:SSZ")
    return dt  # type: ignore[return-value]

def _amount(value: Any, where: str) -> int:
    _req(not isinstance(value, bool) and isinstance(value, int) and 0 < value < MAX_AMOUNT, f"{where} must be a positive integer in source units")
    return value

quarter_end = lambda day: (day.month, day.day) in ((3, 31), (6, 30), (9, 30), (12, 31))
quarter_start = lambda end: date(end.year, end.month - 2, 1)
previous_quarter_end = lambda end: quarter_start(end) - timedelta(days=1)
year_earlier = lambda end: date(end.year - 1, end.month, end.day)
quarter_label = lambda end: f"{end.year}Q{(end.month - 1) // 3 + 1}"

def _claim(value: Any, documents: set[str], kind: str, start: date, end: date, where: str) -> int:
    c = _object(value, CLAIM_KEYS, where)
    _req(c["period_kind"] == kind, f"{where}.period_kind must be {kind}")
    _req(_date(c["start"], f"{where}.start") == start and _date(c["end"], f"{where}.end") == end, f"{where} must cover exactly {start} to {end}")
    _req(c["document_id"] in documents, f"{where}.document_id does not resolve within the record")
    for k in ("page_label", "note", "row"): _text(c[k], 60, f"{where}.{k}")
    return _amount(c["amount"], f"{where}.amount")

def validate_record(record: Any, as_of: datetime) -> dict[str, Any]:
    record = _object(record, RECORD_KEYS, "record")
    _text(record["id"], 80, "id"); _text(record["symbol"], 20, "symbol"); _text(record["publisher"], 120, "publisher")
    for k, exp in FIXED.items():
        v = record[k]; _req(not isinstance(v, bool) and v == exp and type(v) is type(exp), f"{k} must be {exp!r}")
    issuer = _object(record["issuer"], ISSUER_KEYS, "issuer")
    for k in ISSUER_KEYS: _text(issuer[k], 120, f"issuer.{k}")
    current, previous = _date(record["applies_to_quarter_end"], "applies_to_quarter_end"), _date(record["previous_quarter_end"], "previous_quarter_end")
    _req(quarter_end(current) and previous == previous_quarter_end(current), "previous_quarter_end must be the calendar quarter immediately before applies_to_quarter_end")
    docs = record["documents"]; _req(isinstance(docs, list) and 1 <= len(docs) <= 4, "documents must list one to four source documents")
    ids: set[str] = set(); retrieved_latest = None
    for idx, raw in enumerate(docs):
        w = f"documents[{idx}]"; d = _object(raw, DOCUMENT_KEYS, w); ident = _text(d["id"], 60, f"{w}.id")
        _req(ident not in ids, f"{w}.id is duplicated", "AMBIGUOUS_RECORD"); ids.add(ident)
        _text(d["title"], 160, f"{w}.title"); _text(d["publisher"], 120, f"{w}.publisher")
        url = _text(d["url"], 400, f"{w}.url"); parts = urllib.parse.urlsplit(url)
        _req(parts.scheme == "https" and parts.hostname in PUBLISHER_HOSTS and parts.netloc == parts.hostname and not parts.fragment and not parts.query and parts.path.startswith("/") and not any(c.isspace() or c in "\\@" for c in url),
             f"{w}.url must be an https URL on an admitted issuer host without credentials, port, query or fragment")
        sha = d["sha256"]; _req(isinstance(sha, str) and len(sha) == 64 and all(c in "0123456789abcdef" for c in sha), f"{w}.sha256 must be 64 lowercase hex characters")
        _amount(d["byte_size"], f"{w}.byte_size"); _req(d["assurance"] == "CPA_REVIEWED", f"{w}.assurance must be CPA_REVIEWED")
        pub, ret = _date(d["published_date"], f"{w}.published_date"), _utc(d["retrieved_at"], f"{w}.retrieved_at")
        _req(pub <= ret.date() and ret <= as_of, f"{w} must be published before retrieval and retrieved before the build clock")
        retrieved_latest = max(retrieved_latest or ret, ret)
    pairs = {name: (_claim(p["current"], ids, "QUARTER", quarter_start(end), end, f"{name}.current"),
                    _claim(p["prior_year"], ids, "QUARTER", quarter_start(year_earlier(end)), year_earlier(end), f"{name}.prior_year"))
             for name, end in (("previous_pair", previous), ("current_pair", current)) for p in [_object(record[name], PAIR_KEYS, name)]}
    chk = _object(record["restatement_check"], RESTATEMENT_KEYS, "restatement_check")
    _req(chk["status"] == f"MATCHED_THROUGH_{quarter_label(current)}" and chk["document_id"] in ids, "restatement_check must be MATCHED_THROUGH the applicable quarter with a resolvable document")
    halves = _object(chk["half_year_claims"], PAIR_KEYS, "restatement_check.half_year_claims")
    _req(current.month in (6, 12), "the half-year reconciliation needs a second or fourth quarter")
    expected = []
    for idx, (role, end) in enumerate((("current", current), ("prior_year", year_earlier(current)))):
        half = _claim(halves[role], ids, "HALF_YEAR", quarter_start(previous_quarter_end(end)), end, f"restatement_check.half_year_claims.{role}")
        _req(halves[role]["document_id"] == chk["document_id"], "the half-year claims must come from the restatement document")
        second, first = pairs["current_pair"][idx], pairs["previous_pair"][idx]
        _req(half - second == first, f"{role}: half-year {half} minus quarter {second} is not the earlier claim {first}")
        expected.append({"period": quarter_label(previous_quarter_end(end)), "half_year_amount": half, "current_quarter_amount": second, "derived_q1_amount": half - second, "q1_claim_amount": first, "difference": 0})
    recons = chk["reconciliations"]; _req(isinstance(recons, list) and len(recons) == 2, "restatement_check.reconciliations must hold the two reconciliations")
    for idx, row in enumerate(recons):
        _object(row, RECONCILIATION_KEYS, f"restatement_check.reconciliations[{idx}]")
        _req(not any(isinstance(v, bool) for v in row.values()) and row == expected[idx], f"restatement_check.reconciliations[{idx}] does not match the claims")
    rev = _object(record["review"], REVIEW_KEYS, "review"); checked = _utc(rev["checked_at"], "review.checked_at")
    _req((retrieved_latest is None or checked >= retrieved_latest) and checked <= as_of, "review.checked_at must follow retrieval and precede the build clock")
    _text(rev["receipt"], 80, "review.receipt")
    return record

def load(path: Path | None = None, as_of: datetime | None = None) -> tuple[list[dict[str, Any]], str]:
    clock = as_of or datetime.now(timezone.utc); _req(clock.tzinfo is not None, "the as-of clock must be timezone-aware")
    try: raw = (path or CONFIG).read_bytes()
    except OSError as err: raise _fail(f"config unreadable ({type(err).__name__})", "NO_RECORD") from err
    try: doc = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_keys, parse_constant=lambda tok: (_ for _ in ()).throw(_fail(f"non-finite {tok}")))
    except RecordError: raise
    except (UnicodeDecodeError, ValueError) as err: raise _fail("config is not valid UTF-8 JSON") from err
    doc = _object(doc, {"schema", "records"}, "config"); _req(doc["schema"] == SCHEMA, "wrong schema")
    records = doc["records"]; _req(isinstance(records, list) and 1 <= len(records) <= 20, "records must list one to twenty records")
    seen: set[tuple[str, str]] = set()
    for r in records:
        validate_record(r, clock); key = (r["symbol"], r["applies_to_quarter_end"])
        _req(key not in seen, f"two records for {key}", "AMBIGUOUS_RECORD"); seen.add(key)
    return records, cp.sha256_hex(raw)

def evidence(record: dict[str, Any], config_sha256: str, observed: Mapping[str, float], current_yoy: float, financial_currency: str) -> dict[str, Any]:
    mult, cur, prev, overlaps = record["unit_multiplier"], record["current_pair"], record["previous_pair"], {}
    for name, claim in (("current_current", cur["current"]), ("current_prior_year", cur["prior_year"]), ("previous_current", prev["current"])):
        seen, official = cp.pos_float(observed.get(claim["end"])), claim["amount"] * mult
        _req(seen is not None, f"Yahoo total for {claim['end']} missing", "CROSS_CHECK_MISMATCH")
        _req((delta := abs(seen - official)) <= MAX_OVERLAP_DELTA, f"Yahoo total for {claim['end']} differs by {delta} TWD", "CROSS_CHECK_MISMATCH")
        overlaps[name] = {"period_end": claim["end"], "official_twd": official, "yahoo_twd": seen, "delta_twd": delta}
    official_ratio = cur["current"]["amount"] / cur["prior_year"]["amount"] - 1
    _req((yoy := cp.finite_float(current_yoy)) is not None, "current YoY missing", "CROSS_CHECK_MISMATCH")
    _req((ratio_delta := abs(yoy - official_ratio)) <= MAX_CURRENT_YOY_DELTA, f"current YoY differs by {ratio_delta}", "CROSS_CHECK_MISMATCH")
    chk = record["restatement_check"]
    return {"version": EVIDENCE_VERSION, "config_sha256": config_sha256, "record_id": record["id"], "symbol": record["symbol"],
            "issuer_short_name_zh": record["issuer"]["short_name_zh"], "applies_to_quarter_end": record["applies_to_quarter_end"], "previous_quarter_end": record["previous_quarter_end"],
            **{k: record[k] for k in ("currency", "unit", "unit_multiplier", "scope", "accounting_standard", "metric")},
            "documents": [dict(d) for d in record["documents"]], "previous_pair": {r: dict(prev[r]) for r in ("current", "prior_year")},
            "current_pair": {r: dict(cur[r]) for r in ("current", "prior_year")},
            "restatement_check": {"status": chk["status"], "document_id": chk["document_id"], "half_year_claims": {r: dict(chk["half_year_claims"][r]) for r in ("current", "prior_year")}, "reconciliations": [dict(row) for row in chk["reconciliations"]]},
            "cross_check": {"financial_currency": financial_currency, "max_overlap_delta_twd": MAX_OVERLAP_DELTA, "max_current_yoy_ratio_delta": MAX_CURRENT_YOY_DELTA, **overlaps,
                            "current_yoy": {"official_ratio": official_ratio, "yahoo_ratio": yoy, "delta_ratio": ratio_delta}}}

def previous_yoy(record: dict[str, Any]) -> float: return record["previous_pair"]["current"]["amount"] / record["previous_pair"]["prior_year"]["amount"] - 1

@dataclass(frozen=True)
class Result:
    reason: str | None
    revenue_yoy_prev: float | None = None
    source: dict[str, Any] | None = None

def evaluate(symbol: str, revenue: Mapping[Any, Any], financial_currency: Any, current_yoy: float | None, *, as_of: datetime, path: Path | None = None) -> Result:
    try: records, digest = load(path, as_of)
    except RecordError as err: return Result(err.reason)
    if not (matches := [r for r in records if r["symbol"] == symbol]): return Result("NO_RECORD")
    obs = {stamp.date().isoformat() if hasattr(stamp, "date") else str(stamp)[:10]: v for stamp, val in revenue.items() if (v := cp.finite_float(val)) is not None}
    if len(ends := sorted(obs)) < 2 or len(app := [r for r in matches if r["applies_to_quarter_end"] == ends[-1] and r["previous_quarter_end"] == ends[-2]]) != 1:
        return Result("PERIOD_MISMATCH")
    rec = app[0]
    if financial_currency != rec["currency"]: return Result("CURRENCY_UNVERIFIED")
    try: return Result(None, previous_yoy(rec), evidence(rec, digest, obs, current_yoy, financial_currency))
    except RecordError as err: return Result(err.reason)

def _projection(value: Any, shape: Any) -> Any:
    if isinstance(shape, dict): return {k: _projection(value.get(k), sub) for k, sub in shape.items()} if isinstance(value, dict) else None
    if isinstance(shape, list): return [_projection(x, sub) for x, sub in zip(value, shape)] if isinstance(value, list) and len(value) == len(shape) else None
    return value

def seal_evidence(source: Any, *, symbol: str, quarter: Any, current_yoy: Any, prev_yoy: Any, as_of: datetime, path: Path | None = None) -> dict[str, Any]:
    _req(isinstance(source, dict) and source.get("version") == EVIDENCE_VERSION and source.get("symbol") == symbol, "evidence version or symbol")
    records, digest = load(path, as_of)
    _req(source.get("config_sha256") == digest, "evidence was built from a different config")
    matches = [r for r in records if r["symbol"] == symbol and r["applies_to_quarter_end"] == quarter and r["id"] == source.get("record_id")]
    _req(len(matches) == 1, "no record for the entry's symbol and quarter")
    rec, cross = matches[0], source.get("cross_check") if isinstance(source.get("cross_check"), dict) else {}
    obs = {row["period_end"]: row.get("yahoo_twd") for n in ("current_current", "current_prior_year", "previous_current") if isinstance(row := cross.get(n), dict) and isinstance(row.get("period_end"), str)}
    _req((currency := cross.get("financial_currency")) == rec["currency"], "financial currency", "CURRENCY_UNVERIFIED")
    rebuilt = evidence(rec, digest, obs, current_yoy, currency)
    _req(_projection(source, rebuilt) == rebuilt, "evidence differs from the reviewed record")
    _req((pv := cp.finite_float(prev_yoy)) is not None and abs(pv - previous_yoy(rec)) <= PREV_YOY_TOLERANCE, "previous YoY is not the official pair's")
    return rebuilt
