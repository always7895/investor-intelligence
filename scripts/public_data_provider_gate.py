#!/usr/bin/env python3
"""Fail-closed rights gate for non-options public data providers (T02 / v3.4.5)."""
from __future__ import annotations

import copy, json, re
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from core_primitives import parse_iso_day

ROOT = Path(__file__).resolve().parents[1]
CATALOG_PATH = ROOT / "config" / "public-data-provider-rights-v1.json"
OPERATOR_ACCEPTED_STATUS, ADAPTER_REVIEWED, DATA_RIGHTS_NOT_ADMITTED = "operator_accepted_unlicensed", "adapter_reviewed", "DATA_RIGHTS_NOT_ADMITTED"
ALLOWED_RIGHTS_STATUSES = frozenset({"review_before_enable", "reviewed_public_access", "automated_access_prohibited", "licence_required", OPERATOR_ACCEPTED_STATUS})
ALLOWED_ADAPTER_STATUSES = frozenset({"not_implemented", "candidate_implemented", ADAPTER_REVIEWED, "not_permitted"})
OPERATOR_ACCEPTED_ADAPTER_STATUSES = frozenset({"candidate_implemented", ADAPTER_REVIEWED})
REQUIRED_TOP_FIELDS = frozenset({"schema_version", "purpose", "automatic_activation", "owner_watchlist_inheritance", "ibkr_or_broker_account_fallback", "paid_fallback", "providers"})
REQUIRED_PROVIDER_FIELDS = frozenset({"id", "name", "authority", "jurisdictions", "data_roles", "official_url", "rights_evidence_url", "rights_status", "automated_access_allowed", "rights_reviewed_at", "review_notes", "adapter_status", "runtime_enabled", "line_display_eligible"})
OPTIONAL_PROVIDER_FIELDS = frozenset({"admitted_scopes", "review_valid_through", "operator_decision"})
SCOPE_KEYS = frozenset({"jurisdiction", "venue", "data_kind", "publication_scope"})
ALLOWED_DATA_KINDS = frozenset({"equity_daily_adjusted_close", "analyst_consensus", "listing_directory", "issuer_monthly_revenue", "exchange_notice_metadata", "statutory_financial_filings", "issuer_zh_names", "macro_ppi_series", "issuer_fundamentals_timeseries"})
ALLOWED_PUBLICATION_SCOPES = frozenset({"public_line_display"})
DATE_RE, VENUE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$"), re.compile(r"^[A-Z0-9][A-Z0-9_.-]{0,31}$")
IDENTITY_FIELDS = ("provider_id", "jurisdiction", "venue", "data_kind", "publication_scope")
OPERATOR_ACCEPTED_DATA_PROVIDERS: dict[str, dict[str, Any]] = {
    "yahoo_finance_daily_quotes": {"operator_decision": {"decision_id": "OPERATOR-DECISION-V35-RESTORE-SCOPE-20261126", "decision_item": "D1", "decided_at": "2026-11-26", "record": "docs/PUBLIC_OPTIONS_PROVIDER_RIGHTS_REVIEW.md"}, "scopes": frozenset({(m, "YAHOO_FINANCE_EQUITY", "equity_daily_adjusted_close", "public_line_display") for m in ("US", "TW", "SE", "EU", "JP", "KR", "UK", "HK")})},
    "yahoo_finance_earnings_trend": {"operator_decision": {"decision_id": "OPERATOR-DECISION-V35-RESTORE-SCOPE-20261126", "decision_item": "D2", "decided_at": "2026-11-26", "record": "docs/PUBLIC_OPTIONS_PROVIDER_RIGHTS_REVIEW.md"}, "scopes": frozenset({("GLOBAL", "YAHOO_EARNINGS_TREND", "analyst_consensus", "public_line_display")})},
    "yahoo_finance_fundamentals_timeseries": {"operator_decision": {"decision_id": "OPERATOR-DECISION-V42-D3-20261201", "decision_item": "D3", "decided_at": "2026-12-01", "record": "CHANGELOG.md"}, "scopes": frozenset({("GLOBAL", "YAHOO_FUNDAMENTALS_TIMESERIES", "issuer_fundamentals_timeseries", "public_line_display")})},
}
PINNED_REVIEWED_PUBLIC_PROVIDER_IDS = frozenset({"twse_openapi_public", "tpex_openapi_public", "fss_dart_public_filings", "fsa_edinet_public_filings", "wikidata_zh_labels", "bls_public_data_ppi"})


class PublicDataProviderError(ValueError):
    """Raised when public data-provider configuration cannot be audited."""


def _object(path: Path) -> dict[str, Any]:
    try: val = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError: raise
    except json.JSONDecodeError as exc: raise PublicDataProviderError(f"Invalid JSON in {path}: {exc}") from exc
    if not isinstance(val, dict): raise PublicDataProviderError(f"Expected an object in {path}")
    return val

def _safe_https(value: Any) -> bool:
    try: p = urlsplit(str(value or "")); port = p.port
    except ValueError: return False
    return bool(p.scheme.casefold() == "https" and p.hostname and not p.username and not p.password and port in (None, 443))

def _date_value(value: Any) -> date | None: return parse_iso_day(value)
def _review_date(value: Any, today: date) -> bool: return (d := _date_value(value)) is not None and d <= today
def _scope_tuple(entry: Any) -> tuple[str, ...] | None:
    if not isinstance(entry, dict) or set(entry) != SCOPE_KEYS or not all(isinstance(entry[k], str) for k in SCOPE_KEYS): return None
    return tuple(entry[k] for k in ("jurisdiction", "venue", "data_kind", "publication_scope"))

def _rights_reviewed(p: dict[str, Any]) -> bool:
    return p.get("rights_status") == "reviewed_public_access" and p.get("automated_access_allowed") is True and p.get("adapter_status") == ADAPTER_REVIEWED

def _operator_accepted(p: dict[str, Any]) -> bool:
    pid = p.get("id"); pinned = OPERATOR_ACCEPTED_DATA_PROVIDERS.get(pid) if isinstance(pid, str) else None
    scopes = p.get("admitted_scopes")
    return bool(pinned and isinstance(scopes, list) and scopes and p.get("rights_status") == OPERATOR_ACCEPTED_STATUS and p.get("automated_access_allowed") is None
                and p.get("adapter_status") in OPERATOR_ACCEPTED_ADAPTER_STATUSES and p.get("rights_reviewed_at") == pinned["operator_decision"]["decided_at"]
                and p.get("operator_decision") == pinned["operator_decision"] and all(_scope_tuple(e) in pinned["scopes"] for e in scopes))

def _display_admissible(p: dict[str, Any]) -> bool: return _rights_reviewed(p) or _operator_accepted(p)

def _scope_findings(label: str, p: dict[str, Any], *, enabled: bool, today: date) -> list[str]:
    f: list[str] = []
    if enabled and ("admitted_scopes" not in p or "review_valid_through" not in p):
        f.append(f"{label}: enabled/eligible provider requires admitted_scopes and review_valid_through")
    if "review_valid_through" in p:
        through, reviewed = _date_value(p.get("review_valid_through")), _date_value(p.get("rights_reviewed_at"))
        if through is None: f.append(f"{label}: review_valid_through must be a real YYYY-MM-DD date")
        elif reviewed is None or through < reviewed: f.append(f"{label}: review_valid_through must not precede a valid rights_reviewed_at")
        elif enabled and through < today: f.append(f"{label}: review_valid_through has passed for an enabled/eligible provider")
    if "admitted_scopes" in p:
        scopes, jurs = p.get("admitted_scopes"), p.get("jurisdictions")
        if not isinstance(scopes, list) or not scopes: return f + [f"{label}: admitted_scopes must be a non-empty array"]
        for e in scopes:
            if not isinstance(e, dict) or set(e) != SCOPE_KEYS or not all(isinstance(e[k], str) for k in SCOPE_KEYS):
                f.append(f"{label}: each admitted scope needs exactly the string keys {sorted(SCOPE_KEYS)}"); continue
            if not isinstance(jurs, list) or e["jurisdiction"] not in jurs: f.append(f"{label}: scope jurisdiction must be one of the provider jurisdictions")
            if not VENUE_RE.fullmatch(e["venue"]): f.append(f"{label}: scope venue is malformed")
            if e["data_kind"] not in ALLOWED_DATA_KINDS: f.append(f"{label}: scope data_kind is not admissible")
            if e["publication_scope"] not in ALLOWED_PUBLICATION_SCOPES: f.append(f"{label}: scope publication_scope is not admissible")
    return f

def audit_public_data_providers(root: Path = ROOT, today: date | None = None) -> tuple[list[str], dict[str, Any]]:
    f: list[str] = []; day = today or datetime.now(timezone.utc).date()
    cat = _object(root / "config" / "public-data-provider-rights-v1.json")
    for kind, keys in (("unknown", sorted(set(cat) - REQUIRED_TOP_FIELDS)), ("missing", sorted(REQUIRED_TOP_FIELDS - set(cat)))):
        if keys: f.append(f"public-data-provider-rights-v1.json: {kind} top-level field(s): {', '.join(keys)}")
    if cat.get("schema_version") != 1: f.append("public-data-provider-rights-v1.json: schema_version must be 1")
    for key in ("automatic_activation", "owner_watchlist_inheritance", "ibkr_or_broker_account_fallback", "paid_fallback"):
        if cat.get(key) is not False: f.append(f"public-data-provider-rights-v1.json: {key} must be false")
    providers = cat.get("providers")
    if not isinstance(providers, list) or len(providers) < 8: raise PublicDataProviderError("public data rights catalog requires at least 8 providers")
    ids: set[str] = set(); eligible_ids: list[str] = []; op_ids: list[str] = []; rev_ids: list[str] = []
    for idx, p in enumerate(providers):
        lbl = f"providers[{idx}]"
        if not isinstance(p, dict): f.append(f"{lbl}: provider must be an object"); continue
        for kind, keys in (("unknown", sorted(set(p) - (REQUIRED_PROVIDER_FIELDS | OPTIONAL_PROVIDER_FIELDS))), ("missing", sorted(REQUIRED_PROVIDER_FIELDS - set(p)))):
            if keys: f.append(f"{lbl}: {kind} field(s): {', '.join(keys)}")
        raw_id = p.get("id")
        if not isinstance(raw_id, str) or not raw_id.strip() or raw_id != raw_id.strip():
            f.append(f"{lbl}: id must be a non-empty trimmed string"); pid = ""
        else:
            pid = raw_id
            if pid in ids: f.append(f"{lbl}: duplicate id {pid}")
            ids.add(pid)
        tag = pid or lbl
        for fld in ("official_url", "rights_evidence_url"):
            if not _safe_https(p.get(fld)): f.append(f"{tag}: {fld} must be safe HTTPS")
        if not isinstance(p.get("review_notes"), str) or not p["review_notes"].strip(): f.append(f"{tag}: review_notes are required")
        for lf in ("jurisdictions", "data_roles"):
            if not isinstance(p.get(lf), list) or not p[lf]: f.append(f"{tag}: {lf} cannot be empty")
        st, ad, auto, r_at = p.get("rights_status"), p.get("adapter_status"), p.get("automated_access_allowed"), p.get("rights_reviewed_at")
        if st not in ALLOWED_RIGHTS_STATUSES: f.append(f"{tag}: invalid rights_status")
        if ad not in ALLOWED_ADAPTER_STATUSES: f.append(f"{tag}: invalid adapter_status")
        if auto is not None and type(auto) is not bool: f.append(f"{tag}: automated_access_allowed must be true, false or null")
        if st == "reviewed_public_access":
            rev_ids.append(pid)
            if auto is not True: f.append(f"{pid}: reviewed public access requires automated_access_allowed=true")
            if not _review_date(r_at, day): f.append(f"{pid}: reviewed public access requires a valid non-future review date")
            if ad == "not_permitted": f.append(f"{pid}: reviewed public access cannot use not_permitted adapter")
        elif st == OPERATOR_ACCEPTED_STATUS:
            op_ids.append(pid); pinned = OPERATOR_ACCEPTED_DATA_PROVIDERS.get(pid)
            if pinned is None: f.append(f"{pid}: {OPERATOR_ACCEPTED_STATUS} is accepted only for pinned operator decisions")
            if auto is not None: f.append(f"{pid}: operator-accepted provider requires automated_access_allowed=null")
            if ad not in OPERATOR_ACCEPTED_ADAPTER_STATUSES: f.append(f"{pid}: operator-accepted provider requires candidate or reviewed adapter")
            if not _review_date(r_at, day): f.append(f"{pid}: operator-accepted provider requires a real non-future decision date")
            if pinned is not None:
                dec = pinned["operator_decision"]
                if p.get("operator_decision") != dec: f.append(f"{pid}: operator_decision must equal the pinned operator decision")
                if r_at != dec["decided_at"]: f.append(f"{pid}: rights_reviewed_at must equal the pinned decision date")
                if isinstance(p.get("admitted_scopes"), list) and not all(_scope_tuple(e) in pinned["scopes"] for e in p["admitted_scopes"]):
                    f.append(f"{pid}: admitted_scopes must be a subset of pinned operator-accepted scopes")
        elif st == "review_before_enable" and (auto is not None or r_at is not None or ad == "not_permitted"):
            f.append(f"{pid}: pending rights review invariants violated")
        elif st in ("automated_access_prohibited", "licence_required") and (auto is not False or not _review_date(r_at, day) or ad != "not_permitted"):
            f.append(f"{pid}: prohibited/licence-required invariants violated")
        if "operator_decision" in p and st != OPERATOR_ACCEPTED_STATUS: f.append(f"{tag}: operator_decision allowed only with {OPERATOR_ACCEPTED_STATUS}")
        for fld in ("runtime_enabled", "line_display_eligible"):
            if type(p.get(fld)) is not bool: f.append(f"{tag}: {fld} must be a boolean")
        en, disp = p.get("runtime_enabled") is True, p.get("line_display_eligible") is True
        if en != disp: f.append(f"{pid}: runtime_enabled and line_display_eligible must change atomically")
        if en or disp:
            if st == OPERATOR_ACCEPTED_STATUS and not _operator_accepted(p): f.append(f"{pid}: enabled operator-accepted provider fails pinned decision check")
            elif st != OPERATOR_ACCEPTED_STATUS and not _rights_reviewed(p): f.append(f"{pid}: enabled provider lacks rights review and reviewed adapter")
        if en and disp and _display_admissible(p): eligible_ids.append(pid)
        f.extend(_scope_findings(tag, p, enabled=en or disp, today=day))
    missing_pinned = sorted((set(OPERATOR_ACCEPTED_DATA_PROVIDERS) | PINNED_REVIEWED_PUBLIC_PROVIDER_IDS) - ids)
    if missing_pinned: f.append(f"pinned data providers missing from catalog: {', '.join(missing_pinned)}")
    return f, {"provider_count": len(providers), "operator_accepted_ids": sorted(op_ids), "reviewed_public_access_ids": sorted(rev_ids), "fully_eligible_ids": sorted(eligible_ids), "fully_eligible_count": len(eligible_ids)}

class PublicDataProviderPolicy:
    __slots__ = ("_providers",)
    def __init__(self, providers: dict[str, dict[str, Any]]) -> None: object.__setattr__(self, "_providers", copy.deepcopy(providers))
    def __setattr__(self, name: str, value: Any) -> None: raise AttributeError("PublicDataProviderPolicy is immutable")
    def provider_ids(self) -> list[str]: return sorted(self._providers)
    def provider(self, provider_id: str) -> dict[str, Any] | None:
        found = self._providers.get(provider_id); return copy.deepcopy(found) if found is not None else None

def load_public_data_policy(root: Path = ROOT, today: date | None = None) -> PublicDataProviderPolicy:
    try:
        day = today or datetime.now(timezone.utc).date()
        findings, _ = audit_public_data_providers(root, today=day)
        if findings: return PublicDataProviderPolicy({})
        eligible: dict[str, dict[str, Any]] = {}
        for p in _object(root / "config" / "public-data-provider-rights-v1.json")["providers"]:
            if not (p.get("runtime_enabled") is True and p.get("line_display_eligible") is True and _display_admissible(p)): continue
            rev, thru = _date_value(p.get("rights_reviewed_at")), _date_value(p.get("review_valid_through"))
            if rev is None or thru is None or rev > day or thru < day or thru < rev: continue
            eligible[str(p["id"])] = p
        return PublicDataProviderPolicy(eligible)
    except Exception: return PublicDataProviderPolicy({})

def public_data_source_admission(claim: Any, policy: Any) -> str | None:
    if not isinstance(policy, PublicDataProviderPolicy) or not isinstance(claim, dict): return DATA_RIGHTS_NOT_ADMITTED
    claimed = {fld: claim.get(fld) for fld in IDENTITY_FIELDS}
    if any(type(v) is not str or not v for v in claimed.values()): return DATA_RIGHTS_NOT_ADMITTED
    p = policy.provider(claimed["provider_id"]); scopes = p.get("admitted_scopes") if p else None
    if isinstance(scopes, list) and any(isinstance(s, dict) and all(s.get(k) == claimed[k] for k in SCOPE_KEYS) for s in scopes): return None
    return DATA_RIGHTS_NOT_ADMITTED

def main() -> int:
    try: findings, summary = audit_public_data_providers()
    except (FileNotFoundError, json.JSONDecodeError, PublicDataProviderError, OSError) as exc: print(f"PUBLIC DATA PROVIDER GATE FAILED\n- {exc}"); return 1
    if findings:
        print("PUBLIC DATA PROVIDER GATE FAILED"); [print(f"- {item}") for item in findings]; return 1
    print("PUBLIC DATA PROVIDER GATE PASSED"); print(json.dumps(summary, ensure_ascii=False, sort_keys=True)); return 0

if __name__ == "__main__": raise SystemExit(main())
