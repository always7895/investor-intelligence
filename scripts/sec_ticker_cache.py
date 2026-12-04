from __future__ import annotations
from datetime import datetime, timezone
import hashlib, json, re
from pathlib import Path
ORIGIN, SCHEMA, MAX_BYTES, MAX_SIDECAR_BYTES = "https://www.sec.gov/files/company_tickers_exchange.json", "sec-ticker-acquisition-v1", 32 * 1024 * 1024, 4096
def _unique(pairs):
    res = {}
    for k, v in pairs:
        if k in res: raise ValueError("SEC_CACHE_DUPLICATE_KEY")
        res[k] = v
    return res
def _nonfinite(_): raise ValueError("SEC_CACHE_NONFINITE")
_parse = lambda raw: json.loads(raw.decode("utf-8"), object_pairs_hook=_unique, parse_constant=_nonfinite)
def validate_body(body: bytes) -> None:
    if len(body) > MAX_BYTES: raise ValueError("SEC_CACHE_TOO_LARGE")
    doc = _parse(body)
    if not isinstance(doc, dict) or "schema" in doc or not isinstance(doc.get("fields"), list) or not isinstance(doc.get("data"), list): raise ValueError("SEC_CACHE_BODY_SCHEMA")
sidecar_path = lambda cache: cache.with_suffix(".acquisition.json")
def acquisition_bytes(body: bytes, acquired: datetime) -> bytes:
    validate_body(body)
    if acquired.tzinfo is None or acquired.utcoffset() is None: raise ValueError("SEC_CACHE_ACQUISITION")
    return json.dumps({"schema": SCHEMA, "origin_url": ORIGIN, "acquired_at": acquired.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "body_sha256": hashlib.sha256(body).hexdigest()}, separators=(",", ":")).encode("utf-8")
def acquired_at(body: bytes, cache: Path) -> datetime | None:
    validate_body(body)
    try:
        with sidecar_path(cache).open("rb") as fh: raw = fh.read(MAX_SIDECAR_BYTES + 1)
        if len(raw) > MAX_SIDECAR_BYTES: return None
        doc = _parse(raw); return None if not isinstance(doc, dict) or set(doc) != {'schema', 'origin_url', 'acquired_at', 'body_sha256'} or doc['schema'] != SCHEMA or (doc['origin_url'] != ORIGIN) or (not isinstance(doc['body_sha256'], str)) or (re.fullmatch('[0-9a-f]{64}', doc['body_sha256']) is None) or (hashlib.sha256(body).hexdigest() != doc['body_sha256']) or (not isinstance((stamp := doc['acquired_at']), str)) or (re.fullmatch('\\d{4}-\\d{2}-\\d{2}T\\d{2}:\\d{2}:\\d{2}Z', stamp) is None) else datetime.strptime(stamp, '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=timezone.utc)
    except (OSError, ValueError, UnicodeError, RecursionError): return None
