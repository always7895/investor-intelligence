#!/usr/bin/env python3
"""Fail-closed rights gate for non-options public data providers (T02 / v3.4.5).

Follows the exact safety-invariant pattern of scripts/public_options_provider_gate.py:
- Single canonical catalog: config/public-data-provider-rights-v1.json
- Operator-accepted unlicensed sources (Yahoo daily quotes D1, Yahoo earningsTrend D2)
  are pinned to their exact provider_id, operator_decision and admitted scopes.
  They are NOT rights reviews and NEVER licences.
- Reviewed public-access sources (TWSE/TPEx OGDLv1, FSS DART, FSA EDINET, Wikidata CC0/CC-BY-SA,
  BLS Public Domain, D6/D3) require automated_access_allowed=True, valid review window, and
  reviewed adapter before runtime_enabled/line_display_eligible can flip on atomically.
- Any single malformed, forged, expired or inconsistent provider voids the entire catalog
  (fail closed, empty policy admits nothing).
"""
from __future__ import annotations

import copy
import json
import re
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
CATALOG_PATH = ROOT / "config" / "public-data-provider-rights-v1.json"

OPERATOR_ACCEPTED_STATUS = "operator_accepted_unlicensed"
ADAPTER_REVIEWED = "adapter_reviewed"
ALLOWED_RIGHTS_STATUSES = frozenset({
    "review_before_enable",
    "reviewed_public_access",
    "automated_access_prohibited",
    "licence_required",
    OPERATOR_ACCEPTED_STATUS,
})
ALLOWED_ADAPTER_STATUSES = frozenset({
    "not_implemented",
    "candidate_implemented",
    ADAPTER_REVIEWED,
    "not_permitted",
})
OPERATOR_ACCEPTED_ADAPTER_STATUSES = frozenset({"candidate_implemented", ADAPTER_REVIEWED})

REQUIRED_TOP_FIELDS = frozenset({
    "schema_version",
    "purpose",
    "automatic_activation",
    "owner_watchlist_inheritance",
    "ibkr_or_broker_account_fallback",
    "paid_fallback",
    "providers",
})
REQUIRED_PROVIDER_FIELDS = frozenset({
    "id",
    "name",
    "authority",
    "jurisdictions",
    "data_roles",
    "official_url",
    "rights_evidence_url",
    "rights_status",
    "automated_access_allowed",
    "rights_reviewed_at",
    "review_notes",
    "adapter_status",
    "runtime_enabled",
    "line_display_eligible",
})
OPTIONAL_PROVIDER_FIELDS = frozenset({"admitted_scopes", "review_valid_through", "operator_decision"})
SCOPE_KEYS = frozenset({"jurisdiction", "venue", "data_kind", "publication_scope"})
ALLOWED_DATA_KINDS = frozenset({
    "equity_daily_adjusted_close",
    "analyst_consensus",
    "listing_directory",
    "issuer_monthly_revenue",
    "exchange_notice_metadata",
    "statutory_financial_filings",
    "issuer_zh_names",
    "macro_ppi_series",
    "issuer_fundamentals_timeseries",
})
ALLOWED_PUBLICATION_SCOPES = frozenset({"public_line_display"})
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
VENUE_RE = re.compile(r"^[A-Z0-9][A-Z0-9_.-]{0,31}$")
IDENTITY_FIELDS = ("provider_id", "jurisdiction", "venue", "data_kind", "publication_scope")
DATA_RIGHTS_NOT_ADMITTED = "DATA_RIGHTS_NOT_ADMITTED"

# Pinned operator-accepted unlicensed sources (R/OPERATOR-DECISION-V35-RESTORE-SCOPE-20261126.txt,
# folded into docs/PUBLIC_OPTIONS_PROVIDER_RIGHTS_REVIEW.md). Not a rights review and never a licence.
OPERATOR_ACCEPTED_DATA_PROVIDERS: dict[str, dict[str, Any]] = {
    "yahoo_finance_daily_quotes": {
        "operator_decision": {
            "decision_id": "OPERATOR-DECISION-V35-RESTORE-SCOPE-20261126",
            "decision_item": "D1",
            "decided_at": "2026-11-26",
            "record": "docs/PUBLIC_OPTIONS_PROVIDER_RIGHTS_REVIEW.md",
        },
        "scopes": frozenset({
            (market, "YAHOO_FINANCE_EQUITY", "equity_daily_adjusted_close", "public_line_display")
            for market in ("US", "TW", "SE", "EU", "JP", "KR", "UK", "HK")
        }),
    },
    "yahoo_finance_earnings_trend": {
        "operator_decision": {
            "decision_id": "OPERATOR-DECISION-V35-RESTORE-SCOPE-20261126",
            "decision_item": "D2",
            "decided_at": "2026-11-26",
            "record": "docs/PUBLIC_OPTIONS_PROVIDER_RIGHTS_REVIEW.md",
        },
        "scopes": frozenset({
            ("GLOBAL", "YAHOO_EARNINGS_TREND", "analyst_consensus", "public_line_display"),
        }),
    },
    # D3 (PLAN-V42-FINAL, 2026-12-01): the public, key-free fundamentals-timeseries endpoint behind scripts/yahoo_timeseries.py.
    "yahoo_finance_fundamentals_timeseries": {
        "operator_decision": {
            "decision_id": "OPERATOR-DECISION-V42-D3-20261201",
            "decision_item": "D3",
            "decided_at": "2026-12-01",
            "record": "CHANGELOG.md",
        },
        "scopes": frozenset({
            ("GLOBAL", "YAHOO_FUNDAMENTALS_TIMESERIES", "issuer_fundamentals_timeseries", "public_line_display"),
        }),
    },
}

# Pinned reviewed public-access providers required in the catalog (D3/D6).
PINNED_REVIEWED_PUBLIC_PROVIDER_IDS = frozenset({
    "twse_openapi_public",
    "tpex_openapi_public",
    "fss_dart_public_filings",
    "fsa_edinet_public_filings",
    "wikidata_zh_labels",
    "bls_public_data_ppi",
})


class PublicDataProviderError(ValueError):
    """Raised when public data-provider configuration cannot be audited."""


def _object(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise
    except json.JSONDecodeError as exc:
        raise PublicDataProviderError(f"Invalid JSON in {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise PublicDataProviderError(f"Expected an object in {path}")
    return value


def _safe_https(value: Any) -> bool:
    try:
        parsed = urlsplit(str(value or ""))
        port = parsed.port
    except ValueError:
        return False
    return bool(
        parsed.scheme.casefold() == "https"
        and parsed.hostname
        and not parsed.username
        and not parsed.password
        and port in (None, 443)
    )


def _date_value(value: Any) -> date | None:
    if not isinstance(value, str) or not DATE_RE.fullmatch(value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _review_date(value: Any, today: date) -> bool:
    parsed = _date_value(value)
    return parsed is not None and parsed <= today


def _scope_tuple(entry: Any) -> tuple[str, ...] | None:
    if not isinstance(entry, dict) or set(entry) != SCOPE_KEYS or not all(isinstance(entry[k], str) for k in SCOPE_KEYS):
        return None
    return tuple(entry[k] for k in ("jurisdiction", "venue", "data_kind", "publication_scope"))


def _rights_reviewed(provider: dict[str, Any]) -> bool:
    return (
        provider.get("rights_status") == "reviewed_public_access"
        and provider.get("automated_access_allowed") is True
        and provider.get("adapter_status") == ADAPTER_REVIEWED
    )


def _operator_accepted(provider: dict[str, Any]) -> bool:
    provider_id = provider.get("id")
    pinned = OPERATOR_ACCEPTED_DATA_PROVIDERS.get(provider_id) if isinstance(provider_id, str) else None
    scopes = provider.get("admitted_scopes")
    if pinned is None or not isinstance(scopes, list) or not scopes:
        return False
    tuples = [_scope_tuple(entry) for entry in scopes]
    return (
        provider.get("rights_status") == OPERATOR_ACCEPTED_STATUS
        and provider.get("automated_access_allowed") is None
        and provider.get("adapter_status") in OPERATOR_ACCEPTED_ADAPTER_STATUSES
        and provider.get("rights_reviewed_at") == pinned["operator_decision"]["decided_at"]
        and provider.get("operator_decision") == pinned["operator_decision"]
        and all(item in pinned["scopes"] for item in tuples)
    )


def _display_admissible(provider: dict[str, Any]) -> bool:
    return _rights_reviewed(provider) or _operator_accepted(provider)


def _scope_findings(label: str, provider: dict[str, Any], *, enabled: bool, today: date) -> list[str]:
    findings: list[str] = []
    if enabled and ("admitted_scopes" not in provider or "review_valid_through" not in provider):
        findings.append(f"{label}: enabled/eligible provider requires admitted_scopes and review_valid_through")
    if "review_valid_through" in provider:
        through = _date_value(provider.get("review_valid_through"))
        reviewed = _date_value(provider.get("rights_reviewed_at"))
        if through is None:
            findings.append(f"{label}: review_valid_through must be a real YYYY-MM-DD date")
        elif reviewed is None or through < reviewed:
            findings.append(f"{label}: review_valid_through must not precede a valid rights_reviewed_at")
        elif enabled and through < today:
            findings.append(f"{label}: review_valid_through has passed for an enabled/eligible provider")
    if "admitted_scopes" in provider:
        scopes = provider.get("admitted_scopes")
        jurisdictions = provider.get("jurisdictions")
        if not isinstance(scopes, list) or not scopes:
            findings.append(f"{label}: admitted_scopes must be a non-empty array")
            return findings
        for entry in scopes:
            if not isinstance(entry, dict) or set(entry) != SCOPE_KEYS or not all(isinstance(entry[k], str) for k in SCOPE_KEYS):
                findings.append(f"{label}: each admitted scope needs exactly the string keys {sorted(SCOPE_KEYS)}")
                continue
            if not isinstance(jurisdictions, list) or entry["jurisdiction"] not in jurisdictions:
                findings.append(f"{label}: scope jurisdiction must be one of the provider jurisdictions")
            if not VENUE_RE.fullmatch(entry["venue"]):
                findings.append(f"{label}: scope venue is malformed")
            if entry["data_kind"] not in ALLOWED_DATA_KINDS:
                findings.append(f"{label}: scope data_kind is not admissible")
            if entry["publication_scope"] not in ALLOWED_PUBLICATION_SCOPES:
                findings.append(f"{label}: scope publication_scope is not admissible")
    return findings


def audit_public_data_providers(root: Path = ROOT, today: date | None = None) -> tuple[list[str], dict[str, Any]]:
    findings: list[str] = []
    day = today or datetime.now(timezone.utc).date()
    catalog = _object(root / "config" / "public-data-provider-rights-v1.json")

    unknown_top = sorted(set(catalog) - REQUIRED_TOP_FIELDS)
    missing_top = sorted(REQUIRED_TOP_FIELDS - set(catalog))
    if unknown_top:
        findings.append(f"public-data-provider-rights-v1.json: unknown top-level field(s): {', '.join(unknown_top)}")
    if missing_top:
        findings.append(f"public-data-provider-rights-v1.json: missing top-level field(s): {', '.join(missing_top)}")
    if catalog.get("schema_version") != 1:
        findings.append("public-data-provider-rights-v1.json: schema_version must be 1")
    for key in ("automatic_activation", "owner_watchlist_inheritance", "ibkr_or_broker_account_fallback", "paid_fallback"):
        if catalog.get(key) is not False:
            findings.append(f"public-data-provider-rights-v1.json: {key} must be false")

    providers = catalog.get("providers")
    if not isinstance(providers, list) or len(providers) < 8:
        raise PublicDataProviderError("public data rights catalog requires at least 8 providers")

    ids: set[str] = set()
    eligible_ids: list[str] = []
    operator_accepted_ids: list[str] = []
    reviewed_public_ids: list[str] = []

    for index, provider in enumerate(providers):
        label = f"providers[{index}]"
        if not isinstance(provider, dict):
            findings.append(f"{label}: provider must be an object")
            continue
        unknown = sorted(set(provider) - (REQUIRED_PROVIDER_FIELDS | OPTIONAL_PROVIDER_FIELDS))
        missing = sorted(REQUIRED_PROVIDER_FIELDS - set(provider))
        if unknown:
            findings.append(f"{label}: unknown field(s): {', '.join(unknown)}")
        if missing:
            findings.append(f"{label}: missing field(s): {', '.join(missing)}")

        raw_id = provider.get("id")
        if not isinstance(raw_id, str) or not raw_id.strip() or raw_id != raw_id.strip():
            findings.append(f"{label}: id must be a non-empty trimmed string")
            pid = ""
        else:
            pid = raw_id
            if pid in ids:
                findings.append(f"{label}: duplicate id {pid}")
            ids.add(pid)

        for field in ("official_url", "rights_evidence_url"):
            if not _safe_https(provider.get(field)):
                findings.append(f"{pid or label}: {field} must be safe HTTPS")
        if not isinstance(provider.get("review_notes"), str) or not provider["review_notes"].strip():
            findings.append(f"{pid or label}: review_notes are required")
        if not isinstance(provider.get("jurisdictions"), list) or not provider["jurisdictions"]:
            findings.append(f"{pid or label}: jurisdictions cannot be empty")
        if not isinstance(provider.get("data_roles"), list) or not provider["data_roles"]:
            findings.append(f"{pid or label}: data_roles cannot be empty")

        status = provider.get("rights_status")
        adapter = provider.get("adapter_status")
        automation = provider.get("automated_access_allowed")
        reviewed_at = provider.get("rights_reviewed_at")
        if status not in ALLOWED_RIGHTS_STATUSES:
            findings.append(f"{pid or label}: invalid rights_status")
        if adapter not in ALLOWED_ADAPTER_STATUSES:
            findings.append(f"{pid or label}: invalid adapter_status")
        if automation is not None and type(automation) is not bool:
            findings.append(f"{pid or label}: automated_access_allowed must be true, false or null")

        if status == "reviewed_public_access":
            reviewed_public_ids.append(pid)
            if automation is not True:
                findings.append(f"{pid}: reviewed public access requires automated_access_allowed=true")
            if not _review_date(reviewed_at, day):
                findings.append(f"{pid}: reviewed public access requires a valid non-future review date")
            if adapter == "not_permitted":
                findings.append(f"{pid}: reviewed public access cannot use not_permitted adapter")
        elif status == OPERATOR_ACCEPTED_STATUS:
            operator_accepted_ids.append(pid)
            pinned = OPERATOR_ACCEPTED_DATA_PROVIDERS.get(pid)
            if pinned is None:
                findings.append(f"{pid}: {OPERATOR_ACCEPTED_STATUS} is accepted only for pinned operator decisions")
            if automation is not None:
                findings.append(f"{pid}: operator-accepted provider requires automated_access_allowed=null")
            if adapter not in OPERATOR_ACCEPTED_ADAPTER_STATUSES:
                findings.append(f"{pid}: operator-accepted provider requires candidate or reviewed adapter")
            if not _review_date(reviewed_at, day):
                findings.append(f"{pid}: operator-accepted provider requires a real non-future decision date")
            if pinned is not None:
                decision = pinned["operator_decision"]
                if provider.get("operator_decision") != decision:
                    findings.append(f"{pid}: operator_decision must equal the pinned operator decision")
                if reviewed_at != decision["decided_at"]:
                    findings.append(f"{pid}: rights_reviewed_at must equal the pinned decision date")
                scopes = provider.get("admitted_scopes")
                if isinstance(scopes, list) and not all(_scope_tuple(e) in pinned["scopes"] for e in scopes):
                    findings.append(f"{pid}: admitted_scopes must be a subset of pinned operator-accepted scopes")
        elif status == "review_before_enable":
            if automation is not None or reviewed_at is not None or adapter == "not_permitted":
                findings.append(f"{pid}: pending rights review invariants violated")
        elif status in ("automated_access_prohibited", "licence_required"):
            if automation is not False or not _review_date(reviewed_at, day) or adapter != "not_permitted":
                findings.append(f"{pid}: prohibited/licence-required invariants violated")

        if "operator_decision" in provider and status != OPERATOR_ACCEPTED_STATUS:
            findings.append(f"{pid or label}: operator_decision allowed only with {OPERATOR_ACCEPTED_STATUS}")

        for field in ("runtime_enabled", "line_display_eligible"):
            if type(provider.get(field)) is not bool:
                findings.append(f"{pid or label}: {field} must be a boolean")
        enabled = provider.get("runtime_enabled") is True
        display = provider.get("line_display_eligible") is True
        if enabled != display:
            findings.append(f"{pid}: runtime_enabled and line_display_eligible must change atomically")
        if enabled or display:
            if status == OPERATOR_ACCEPTED_STATUS:
                if not _operator_accepted(provider):
                    findings.append(f"{pid}: enabled operator-accepted provider fails pinned decision check")
            elif not _rights_reviewed(provider):
                findings.append(f"{pid}: enabled provider lacks rights review and reviewed adapter")
        if enabled and display and _display_admissible(provider):
            eligible_ids.append(pid)

        findings.extend(_scope_findings(pid or label, provider, enabled=enabled or display, today=day))

    missing_pinned = sorted((set(OPERATOR_ACCEPTED_DATA_PROVIDERS) | PINNED_REVIEWED_PUBLIC_PROVIDER_IDS) - ids)
    if missing_pinned:
        findings.append(f"pinned data providers missing from catalog: {', '.join(missing_pinned)}")

    summary = {
        "provider_count": len(providers),
        "operator_accepted_ids": sorted(operator_accepted_ids),
        "reviewed_public_access_ids": sorted(reviewed_public_ids),
        "fully_eligible_ids": sorted(eligible_ids),
        "fully_eligible_count": len(eligible_ids),
    }
    return findings, summary


class PublicDataProviderPolicy:
    """Immutable deep-copied admission snapshot for non-options public data sources."""

    __slots__ = ("_providers",)

    def __init__(self, providers: dict[str, dict[str, Any]]) -> None:
        object.__setattr__(self, "_providers", copy.deepcopy(providers))

    def __setattr__(self, name: str, value: Any) -> None:
        raise AttributeError("PublicDataProviderPolicy is immutable")

    def provider_ids(self) -> list[str]:
        return sorted(self._providers)

    def provider(self, provider_id: str) -> dict[str, Any] | None:
        found = self._providers.get(provider_id)
        return copy.deepcopy(found) if found is not None else None


def load_public_data_policy(root: Path = ROOT, today: date | None = None) -> PublicDataProviderPolicy:
    """Fail-closed admission loader: any audit finding yields an empty policy admitting nothing."""
    try:
        day = today or datetime.now(timezone.utc).date()
        findings, _ = audit_public_data_providers(root, today=day)
        if findings:
            return PublicDataProviderPolicy({})
        catalog = _object(root / "config" / "public-data-provider-rights-v1.json")
        eligible: dict[str, dict[str, Any]] = {}
        for provider in catalog["providers"]:
            if not (provider.get("runtime_enabled") is True and provider.get("line_display_eligible") is True and _display_admissible(provider)):
                continue
            reviewed = _date_value(provider.get("rights_reviewed_at"))
            through = _date_value(provider.get("review_valid_through"))
            if reviewed is None or through is None or reviewed > day or through < day or through < reviewed:
                continue
            eligible[str(provider["id"])] = provider
        return PublicDataProviderPolicy(eligible)
    except Exception:
        return PublicDataProviderPolicy({})


def public_data_source_admission(claim: Any, policy: Any) -> str | None:
    """Return None only when claim matches an admitted scope of an eligible provider, else DATA_RIGHTS_NOT_ADMITTED."""
    if not isinstance(policy, PublicDataProviderPolicy) or not isinstance(claim, dict):
        return DATA_RIGHTS_NOT_ADMITTED
    claimed: dict[str, str] = {}
    for field in IDENTITY_FIELDS:
        value = claim.get(field)
        if type(value) is not str or not value:
            return DATA_RIGHTS_NOT_ADMITTED
        claimed[field] = value
    provider = policy.provider(claimed["provider_id"])
    scopes = provider.get("admitted_scopes") if provider else None
    if not isinstance(scopes, list):
        return DATA_RIGHTS_NOT_ADMITTED
    for scope in scopes:
        if isinstance(scope, dict) and all(scope.get(k) == claimed[k] for k in SCOPE_KEYS):
            return None
    return DATA_RIGHTS_NOT_ADMITTED


def main() -> int:
    try:
        findings, summary = audit_public_data_providers()
    except (FileNotFoundError, json.JSONDecodeError, PublicDataProviderError, OSError) as exc:
        print(f"PUBLIC DATA PROVIDER GATE FAILED\n- {exc}")
        return 1
    if findings:
        print("PUBLIC DATA PROVIDER GATE FAILED")
        for finding in findings:
            print(f"- {finding}")
        return 1
    print("PUBLIC DATA PROVIDER GATE PASSED")
    print(json.dumps(summary, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
