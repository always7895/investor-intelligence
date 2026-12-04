#!/usr/bin/env python3
from __future__ import annotations
import hashlib, json
from dataclasses import asdict, dataclass, field as _dc_field
from datetime import datetime, timezone
from typing import Any, Mapping, Protocol
from urllib.parse import urlsplit
class AdapterError(ValueError): pass
def _req(ok: Any, msg: str) -> None:
    if not ok: raise AdapterError(msg)
@dataclass(frozen=True)
class _MintedReceiptMarker: minted_by: str = "fetch_public_source_observations"
@dataclass(frozen=True)
class FetchReceipt: source_id: str; canonical_url: str; retrieved_at: str; http_status: int; content_sha256: str; _mint_marker: _MintedReceiptMarker; transport_metadata: Mapping[str, Any] = _dc_field(default_factory=dict)
def _freeze_mapping(value: Mapping[str, Any]) -> Mapping[str, Any]:
    _req(isinstance(value, Mapping), "transport_metadata must be a mapping"); frozen: dict[str, Any] = {}
    for key, item in value.items(): _req(isinstance(key, str), "transport_metadata keys must be strings"); frozen[key] = _freeze_mapping(item) if isinstance(item, Mapping) else tuple(_freeze_mapping(v) if isinstance(v, Mapping) else v for v in item) if isinstance(item, (list, tuple)) else item
    return _FrozenMapping(frozen)
class _FrozenMapping(Mapping[str, Any]):
    def __init__(self, data: dict[str, Any]) -> None: self._data = data
    def __getitem__(self, key: str) -> Any: return self._data[key]
    def __iter__(self): return iter(self._data)
    def __len__(self) -> int: return len(self._data)
    def __repr__(self) -> str: return f"_FrozenMapping({self._data!r})"
def mint_fetch_receipt(*, source_id: str, canonical_url: str, retrieved_at: str, http_status: int, body: bytes, transport_metadata: Mapping[str, Any] | None = None) -> FetchReceipt: _req(type(http_status) is int and 100 <= http_status <= 599, "receipt http_status must be an actual int status"); _req(isinstance(source_id, str) and source_id.strip(), "receipt source_id must be a non-empty string"); _req(isinstance(canonical_url, str) and isinstance(retrieved_at, str), "receipt canonical_url/retrieved_at must be strings"); _validate_receipt_url(canonical_url); datetime.fromisoformat(retrieved_at.replace("Z", "+00:00")); return FetchReceipt(source_id=source_id, canonical_url=canonical_url, retrieved_at=retrieved_at, http_status=http_status, content_sha256=sha256_bytes(body), _mint_marker=_MintedReceiptMarker(), transport_metadata=_freeze_mapping(transport_metadata or {}))
def _validate_receipt_url(url: str) -> None: parts = urlsplit(url); _req(parts.scheme == "https" and parts.netloc, "receipt canonical_url must be a host-bound HTTPS URL"); _req(parts.username is None and parts.password is None, "receipt canonical_url must be credential-free")
def validate_fetch_receipt(receipt: Any, *, source_id: str, content: bytes | None = None, expected_urls: tuple[str, ...] | None = None) -> FetchReceipt: _req(isinstance(receipt, FetchReceipt), "fetch receipt must be a minted FetchReceipt"); _req(receipt._mint_marker.minted_by == "fetch_public_source_observations", "fetch receipt was not minted by the fetch owner"); _req(type(receipt.http_status) is int and receipt.http_status == 200, "fetch receipt must carry the actual int 200 status"); _req(isinstance(receipt.content_sha256, str) and len(receipt.content_sha256) == 64, "fetch receipt content hash must be 64-hex"); _req(content is None or receipt.content_sha256 == sha256_bytes(content), "fetch receipt hash does not bind the raw content"); _req(receipt.source_id == source_id, "fetch receipt source_id does not match the canonical source"); _validate_receipt_url(receipt.canonical_url); _req(expected_urls is None or receipt.canonical_url in expected_urls, "fetch receipt canonical_url does not match the expected source pair"); return receipt
@dataclass(frozen=True)
class ParsedBatch:
    source_id: str; parser_version: str; retrieved_at: str; content_sha256: str; schema_sha256: str; record_count: int; records: tuple[Mapping[str, Any], ...]; warnings: tuple[str, ...] = ()
    def as_dict(self, *, include_records: bool = True) -> dict[str, Any]: value = asdict(self); return value if include_records else {k: v for k, v in value.items() if k != "records"}
class SourceAdapter(Protocol):
    source_id: str; parser_version: str
    def parse(self, content: bytes, *, content_type: str, retrieved_at: str, context: Mapping[str, Any]) -> ParsedBatch: ...
ADAPTERS: dict[str, SourceAdapter] = {}
def utc_iso(value: str | datetime) -> str:
    if isinstance(value, datetime): parsed = value
    else:
        text = str(value).strip()
        try: parsed = datetime.fromisoformat(f"{text[:-1]}+00:00" if text.endswith("Z") else text)
        except ValueError as exc: raise AdapterError("retrieved_at must be ISO-8601") from exc
    _req(parsed.tzinfo is not None, "retrieved_at must include a timezone"); return parsed.astimezone(timezone.utc).isoformat()
sha256_bytes = lambda value: hashlib.sha256(value).hexdigest()
def canonical_json(value: Any) -> str:
    try: return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc: raise AdapterError("Adapter output must contain finite JSON values") from exc
def _type_name(v: Any) -> str: return 'null' if v is None else 'boolean' if isinstance(v, bool) else 'integer' if isinstance(v, int) and (not isinstance(v, bool)) else {float: 'number', str: 'string', list: 'array', dict: 'object'}.get(type(v), 'number' if isinstance(v, float) else 'string' if isinstance(v, str) else 'array' if isinstance(v, list) else 'object' if isinstance(v, dict) else type(v).__name__)
def schema_fingerprint(records: tuple[Mapping[str, Any], ...]) -> str:
    fields: dict[str, set[str]] = {}
    for record in records:
        for key, value in record.items(): fields.setdefault(str(key), set()).add(_type_name(value))
    return sha256_bytes(canonical_json({k: sorted(types) for k, types in sorted(fields.items(), key=lambda i: i[0])}).encode("utf-8"))
def make_batch(*, source_id: str, parser_version: str, content: bytes, retrieved_at: str | datetime, records: list[Mapping[str, Any]], warnings: list[str] | None = None) -> ParsedBatch:
    _req(normalized_records := tuple(dict(record) for record in records), f"{source_id} payload produced no validated records")
    for record in normalized_records: canonical_json(record)
    return ParsedBatch(source_id=source_id, parser_version=parser_version, retrieved_at=utc_iso(retrieved_at), content_sha256=sha256_bytes(content), schema_sha256=schema_fingerprint(normalized_records), record_count=len(normalized_records), records=normalized_records, warnings=tuple(warnings or []))
def register_adapter(adapter: SourceAdapter) -> SourceAdapter: _req(source_id := str(adapter.source_id).strip(), "Adapter source_id is required"); _req(source_id not in ADAPTERS, f"Duplicate adapter registration: {source_id}"); ADAPTERS[source_id] = adapter; return adapter
def adapter(source_id: str) -> SourceAdapter:
    try: return ADAPTERS[source_id]
    except KeyError as exc: raise AdapterError(f"No reviewed adapter registered for {source_id}") from exc
def parse_source_payload(source_id: str, content: bytes, *, content_type: str, retrieved_at: str | datetime, context: Mapping[str, Any] | None = None) -> ParsedBatch: _req(isinstance(content, bytes) and content, "Authoritative source payload must be non-empty bytes"); _req(len(content) <= 250_000_000, "Authoritative source payload exceeds the hard 250 MB boundary"); return adapter(source_id).parse(content, content_type=str(content_type or "").casefold(), retrieved_at=utc_iso(retrieved_at), context=dict(context or {}))
def _unique_json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs: _req(key not in result, "Official JSON contains duplicate fields"); result[key] = value
    return result
_reject_json_constant = lambda value: (_ for _ in ()).throw(AdapterError("Official JSON contains nonfinite values"))
def json_document(content: bytes) -> Any:
    try: return json.loads(content.decode("utf-8-sig"), object_pairs_hook=_unique_json_object, parse_constant=_reject_json_constant)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc: raise AdapterError("Official JSON payload is invalid") from exc
def scalar(value: Any, *, allow_none: bool = True) -> Any:
    if value is None and allow_none: return None
    _req(isinstance(value, (str, int, float, bool)), "Expected a JSON scalar value"); canonical_json(value); return value
def build_evidence_item(batch: ParsedBatch, record: Mapping[str, Any], *, claim_id: str, claim_type: str, canonical_url: str, field_values: Mapping[str, Any], registry_version: str, published_at: str | None = None, as_of: str | None = None, revision_or_vintage: str | None = None) -> dict[str, Any]: _req(field_values, "Evidence field_values cannot be empty"); _req(all(v is not None and not isinstance(v, (dict, list, tuple, set)) for v in field_values.values()), "Evidence field_values must be non-null scalars"); return {"claim_id": str(claim_id), "claim_type": str(claim_type), "source_id": batch.source_id, "canonical_url": str(canonical_url), "published_at": published_at, "as_of": as_of, "retrieved_at": batch.retrieved_at, "content_sha256": batch.content_sha256, "parser_version": batch.parser_version, "registry_version": str(registry_version), "stance": "support", "field_values": dict(field_values), "material_fields": sorted(field_values), "revision_or_vintage": revision_or_vintage, "adapter_schema_sha256": batch.schema_sha256, "record_sha256": sha256_bytes(canonical_json(record).encode("utf-8"))}
