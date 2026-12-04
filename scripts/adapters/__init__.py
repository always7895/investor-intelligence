from __future__ import annotations
from typing import Any
from .base import ADAPTERS, AdapterError, ParsedBatch, adapter, parse_source_payload, register_adapter  # noqa: F401
from . import ecb_fx_reference as _ecb_fx_reference  # noqa: F401
from .ecb_fx_reference import ECBFxReferenceAdapter
register_adapter(ECBFxReferenceAdapter()); EVIDENCE_BUILDERS = {"eu_ecb_fx_reference": _ecb_fx_reference.evidence_items}
def build_evidence_items(batch: ParsedBatch, *, registry_version: str) -> list[dict[str, Any]]:
    if (b := EVIDENCE_BUILDERS.get(batch.source_id)) is None: raise AdapterError(f"No reviewed evidence builder registered for {batch.source_id}")
    return b(batch, registry_version=registry_version)
