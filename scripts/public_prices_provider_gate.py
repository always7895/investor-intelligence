#!/usr/bin/env python3
"""Fail-closed provider rights gate for T05 daily equity prices and FX reference rates.

Mirrors scripts/public_options_provider_gate.py: pins operator-accepted unlicensed Yahoo daily
prices (Operator Decision D1, 2026-11-26, all_friends) to the exact provider id, decision record,
and admitted scopes. Any drift, expiry, disabled flag or unknown provider fails closed.
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
PRICES_CATALOG_PATH = ROOT / "config" / "public-prices-provider-candidates.json"

OPERATOR_ACCEPTED_STATUS = "operator_accepted_unlicensed"
ALLOWED_RIGHTS_STATUSES = {
    "review_before_enable",
    "reviewed_public_access",
    "automated_access_prohibited",
    "licence_required",
    OPERATOR_ACCEPTED_STATUS,
}
ALLOWED_ADAPTER_STATUSES = {"not_implemented", "candidate_implemented", "adapter_reviewed", "not_permitted"}
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

OPERATOR_ACCEPTED_PRICE_PROVIDERS = {
    "yahoo_finance_daily_prices": {
        "operator_decision": {
            "decision_id": "OPERATOR-DECISION-V35-RESTORE-SCOPE-20261126",
            "item": "D1",
            "decided_at": "2026-11-26",
            "record": "_archive/rollout-v330-20261108/OPERATOR-DECISION-V35-RESTORE-SCOPE-20261126.txt",
        },
        "audience": "all_friends",
        "scopes": frozenset({
            ("GLOBAL", "YAHOO_CHART_1D", "equity_daily_adjusted_close", "daily_adjusted_close", "public_line_quote"),
        }),
    },
}

REQUIRED_FIELDS = {
    "id", "name", "authority", "jurisdictions", "data_roles", "official_url",
    "rights_evidence_url", "rights_status", "automated_access_allowed",
    "rights_reviewed_at", "review_notes", "adapter_status",
    "runtime_enabled", "line_quote_eligible",
}
SCOPE_KEYS = ("jurisdiction", "venue", "instrument_kind", "quote_basis", "publication_scope")


class PublicPricesProviderError(ValueError):
    """Raised when the public prices provider catalog fails closed."""


def _safe_https(value: Any) -> bool:
    try:
        parsed = urlsplit(str(value or ""))
        return (parsed.scheme.casefold() == "https" and bool(parsed.hostname)
                and not parsed.username and not parsed.password and parsed.port in (None, 443))
    except ValueError:
        return False


def _parse_day(value: Any) -> date | None:
    if not isinstance(value, str) or not DATE_RE.fullmatch(value):
        return None
    try:
        parsed = date.fromisoformat(value)
        return parsed if parsed.isoformat() == value else None
    except ValueError:
        return None


def _scope_tuples(raw: Any) -> frozenset[tuple[str, str, str, str, str]]:
    if not isinstance(raw, list) or not raw:
        return frozenset()
    out: set[tuple[str, str, str, str, str]] = set()
    for row in raw:
        if not isinstance(row, dict) or set(row) != set(SCOPE_KEYS):
            return frozenset()
        vals = tuple(str(row[k]) for k in SCOPE_KEYS)
        if any(not v for v in vals):
            return frozenset()
        out.add(vals)
    return frozenset(out)


def load_public_price_policy(root: Path | None = None, *, today: date | None = None) -> dict[str, Any]:
    """Audit catalog and return admitted provider map; fails closed (empty admitted set) on any defect."""
    check_day = today or datetime.now(timezone.utc).date()
    catalog_path = (root / "config" / "public-prices-provider-candidates.json") if root else PRICES_CATALOG_PATH
    admitted: dict[str, dict[str, Any]] = {}
    findings: list[str] = []
    try:
        doc = json.loads(catalog_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"admitted": {}, "findings": ["CATALOG_UNAVAILABLE"]}
    if not isinstance(doc, dict) or doc.get("schema_version") != 1 or not isinstance(doc.get("providers"), list):
        return {"admitted": {}, "findings": ["CATALOG_SCHEMA_INVALID"]}
    if doc.get("automatic_activation") is not False or doc.get("ibkr_or_broker_account_fallback") is not False or doc.get("paid_fallback") is not False:
        return {"admitted": {}, "findings": ["CATALOG_SAFETY_FLAGS_INVALID"]}

    for row in doc["providers"]:
        if not isinstance(row, dict) or not REQUIRED_FIELDS <= set(row):
            findings.append("PROVIDER_FIELDS_INCOMPLETE")
            continue
        pid = str(row["id"])
        status = row["rights_status"]
        if status not in ALLOWED_RIGHTS_STATUSES or row["adapter_status"] not in ALLOWED_ADAPTER_STATUSES:
            findings.append(f"PROVIDER_ENUM_INVALID:{pid}")
            continue
        if not _safe_https(row["official_url"]) or not _safe_https(row["rights_evidence_url"]):
            findings.append(f"PROVIDER_URL_INVALID:{pid}")
            continue
        if not (row["runtime_enabled"] is True and row["line_quote_eligible"] is True):
            continue
        valid_through = _parse_day(row.get("review_valid_through"))
        reviewed_at = _parse_day(row.get("rights_reviewed_at"))
        scopes = _scope_tuples(row.get("admitted_scopes"))
        if valid_through is None or reviewed_at is None or check_day > valid_through or not scopes:
            findings.append(f"PROVIDER_WINDOW_OR_SCOPE_INVALID:{pid}")
            continue
        if status == OPERATOR_ACCEPTED_STATUS:
            pin = OPERATOR_ACCEPTED_PRICE_PROVIDERS.get(pid)
            if (pin is None or row.get("operator_decision") != pin["operator_decision"]
                    or row.get("audience") != pin["audience"]
                    or not scopes <= pin["scopes"]
                    or row["adapter_status"] not in {"candidate_implemented", "adapter_reviewed"}):
                findings.append(f"PROVIDER_PIN_MISMATCH:{pid}")
                continue
        elif status == "reviewed_public_access":
            if row["automated_access_allowed"] is not True or row["adapter_status"] != "adapter_reviewed":
                findings.append(f"PROVIDER_REVIEWED_INVALID:{pid}")
                continue
        else:
            findings.append(f"PROVIDER_RIGHTS_NOT_ADMITTED:{pid}")
            continue
        admitted[pid] = {
            "id": pid,
            "rights_status": status,
            "audience": str(row.get("audience") or "all_friends"),
            "review_valid_through": valid_through.isoformat(),
            "scopes": scopes,
            "operator_decision": row.get("operator_decision"),
        }
    return {"admitted": admitted, "findings": findings}


def price_provider_admitted(provider_id: str, root: Path | None = None, *, today: date | None = None) -> bool:
    policy = load_public_price_policy(root, today=today)
    return provider_id in policy["admitted"]
