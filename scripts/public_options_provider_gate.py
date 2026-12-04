#!/usr/bin/env python3
"""Fail closed until a reviewed free public option-quote provider or pinned operator display decision is admitted."""
from __future__ import annotations

import copy, json, re, tomllib
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
import core_primitives as cp

ROOT = Path(__file__).resolve().parents[1]
REQUIRED_PROVIDER_FIELDS = {"id", "name", "authority", "jurisdictions", "data_roles", "official_url", "rights_evidence_url", "rights_status", "automated_access_allowed", "rights_reviewed_at", "review_notes", "adapter_status", "runtime_enabled", "line_quote_eligible"}
OPERATOR_ACCEPTED_STATUS, ADAPTER_REVIEWED = "operator_accepted_unlicensed", "adapter_reviewed"
ALLOWED_RIGHTS_STATUSES = {"review_before_enable", "reviewed_public_access", "automated_access_prohibited", "licence_required", OPERATOR_ACCEPTED_STATUS}
ALLOWED_ADAPTER_STATUSES = {"not_implemented", "candidate_implemented", ADAPTER_REVIEWED, "not_permitted"}
AUTOMATION_PROHIBITED_PROVIDER_IDS = {"cboe_public_options_market_data", "marketdata_app_free_forever", "occ_public_market_data", "tradier_broker_market_data_api"}
_DEC_RECORD = "docs/PUBLIC_OPTIONS_PROVIDER_RIGHTS_REVIEW.md"
OPERATOR_ACCEPTED_PROVIDERS = {
    "yahoo_finance_option_chain": {"operator_decision": {"decision_id": "OPERATOR-DECISION-OPTIONS-DISPLAY-ALL-20261013", "decided_at": "2026-10-13", "record": _DEC_RECORD}, "scopes": frozenset({("US", "US_LISTED_OPTIONS", "equity_option", "delayed", "public_line_quote"), ("US", "US_LISTED_OPTIONS", "equity_option", "previous_session_last", "public_line_quote")})},
    "nasdaq_nordic_option_chain": {"operator_decision": {"decision_id": "OPERATOR-DECISION-OPTIONS-NORDIC-DISPLAY-20261017", "decided_at": "2026-10-17", "record": _DEC_RECORD}, "scopes": frozenset({("SE", "NASDAQ_STOCKHOLM_OPTIONS", "equity_option", "delayed", "public_line_quote")})},
    "nasdaq_public_option_chain": {"operator_decision": {"decision_id": "OPERATOR-DECISION-V18-BOUNDARY-ITEMS-A1-A4-C1-C3-20261019", "decided_at": "2026-10-19", "record": _DEC_RECORD}, "scopes": frozenset({("US", "US_LISTED_OPTIONS", "equity_option", "delayed", "public_line_quote")})},
}
OPERATOR_ACCEPTED_ADAPTER_STATUSES, OPTIONAL_PROVIDER_FIELDS = {"candidate_implemented", ADAPTER_REVIEWED}, {"admitted_scopes", "review_valid_through", "operator_decision"}
SCOPE_KEYS, CARRIED_QUOTE_BASIS = {"jurisdiction", "venue", "instrument_kind", "quote_basis", "publication_scope"}, "previous_session_last"
ALLOWED_INSTRUMENT_KINDS, ALLOWED_QUOTE_BASES, ALLOWED_PUBLICATION_SCOPES = {"equity_option"}, {"delayed", CARRIED_QUOTE_BASIS}, {"public_line_quote"}
VENUE_RE = re.compile(r"^[A-Z0-9][A-Z0-9_.-]{0,31}$")
IDENTITY_FIELDS = ("provider_id", "jurisdiction", "venue", "instrument_kind", "quote_basis", "publication_scope")
OPTION_RIGHTS_NOT_ADMITTED = "OPTION_RIGHTS_NOT_ADMITTED"
OPTION_RIGHTS_UNAVAILABLE_ZH = "期權報價未取得公開散布權利准入（OPTION_RIGHTS_NOT_ADMITTED）；僅限本機研究，不公開顯示。"

class PublicOptionsProviderError(ValueError):
    """Raised when public option-provider configuration cannot be audited."""

def _object(path: Path) -> dict[str, Any]:
    try: value = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc: raise PublicOptionsProviderError(f"Invalid JSON in {path}: {exc}") from exc
    if not isinstance(value, dict): raise PublicOptionsProviderError(f"Expected an object in {path}")
    return value

def _safe_https(value: Any) -> bool:
    try: p = urlsplit(str(value or "")); return p.scheme.casefold() == "https" and bool(p.hostname) and not p.username and not p.password and p.port in (None, 443)
    except ValueError: return False

def _review_date(value: Any) -> bool:
    d = cp.parse_iso_day(value); return d is not None and d <= cp.utc_now().date()

_rights_reviewed = lambda p: p.get("rights_status") == "reviewed_public_access" and p.get("automated_access_allowed") is True and p.get("adapter_status") == ADAPTER_REVIEWED
_scope_tuple = lambda entry: tuple(entry[k] for k in ("jurisdiction", "venue", "instrument_kind", "quote_basis", "publication_scope")) if isinstance(entry, dict) and set(entry) == SCOPE_KEYS and all(isinstance(entry[k], str) for k in SCOPE_KEYS) else None

def _operator_accepted(p: dict[str, Any]) -> bool:
    pid, scopes = p.get("id"), p.get("admitted_scopes"); pinned = OPERATOR_ACCEPTED_PROVIDERS.get(pid) if isinstance(pid, str) else None
    return bool(pinned and isinstance(scopes, list) and scopes and p.get("rights_status") == OPERATOR_ACCEPTED_STATUS and p.get("automated_access_allowed") is None and p.get("adapter_status") in OPERATOR_ACCEPTED_ADAPTER_STATUSES and p.get("rights_reviewed_at") == pinned["operator_decision"]["decided_at"] and p.get("operator_decision") == pinned["operator_decision"] and all(_scope_tuple(e) in pinned["scopes"] for e in scopes))

_display_admissible = lambda p: _rights_reviewed(p) or _operator_accepted(p)

def _scope_findings(label: str, p: dict[str, Any], *, enabled: bool, today: date) -> list[str]:
    findings: list[str] = []
    if enabled and ("admitted_scopes" not in p or "review_valid_through" not in p): findings.append(f"{label}: enabled/eligible provider requires admitted_scopes and review_valid_through")
    if "review_valid_through" in p:
        through, reviewed = cp.parse_iso_day(p.get("review_valid_through")), cp.parse_iso_day(p.get("rights_reviewed_at"))
        if through is None: findings.append(f"{label}: review_valid_through must be a real YYYY-MM-DD date")
        elif reviewed is None or through < reviewed: findings.append(f"{label}: review_valid_through must not precede a valid rights_reviewed_at")
        elif enabled and through < today: findings.append(f"{label}: review_valid_through has passed for an enabled/eligible provider")
    if "admitted_scopes" in p:
        scopes, jurs = p.get("admitted_scopes"), p.get("jurisdictions")
        if not isinstance(scopes, list) or not scopes: return findings + [f"{label}: admitted_scopes must be a non-empty array"]
        for e in scopes:
            if _scope_tuple(e) is None: findings.append(f"{label}: each admitted scope needs exactly the string keys {sorted(SCOPE_KEYS)}"); continue
            findings.extend(f"{label}: {msg}" for bad, msg in ((not isinstance(jurs, list) or e["jurisdiction"] not in jurs, "scope jurisdiction must be one of the provider jurisdictions"), (not VENUE_RE.fullmatch(e["venue"]), "scope venue is malformed"), (e["instrument_kind"] not in ALLOWED_INSTRUMENT_KINDS, "scope instrument_kind is not an admissible kind"), (e["quote_basis"] not in ALLOWED_QUOTE_BASES, "scope quote_basis is not admissible"), (e["publication_scope"] not in ALLOWED_PUBLICATION_SCOPES, "scope publication_scope is not admissible")) if bad)
    return findings

_RIGHTS_RULES = {
    "automated_access_prohibited": (False, "==", "not_permitted", "prohibited source must set automated_access_allowed=false", "prohibited source requires a review date", "prohibited source adapter must be not_permitted"),
    "licence_required": (False, "==", "not_permitted", "licence-required source cannot allow unlicensed automated access", "licence-required source requires a review date", "licence-required source adapter must be not_permitted"),
    "reviewed_public_access": (True, "!=", "not_permitted", "reviewed public access requires automated_access_allowed=true", "reviewed public access requires a review date", "reviewed public access cannot use a not_permitted adapter"),
}
_DEV_EXPECTED = {"official_authority": False, "rights_status": "unreviewed", "production_eligible": False, "line_live_fetch_eligible": False, "runtime_enabled": False, "paid": False, "ibkr_or_broker_derived": False, "may_be_used_when_current_public_data_enabled": False, "may_be_published_as_current": False, "replacement_required_before_external_live_options": True}

def audit_public_options_providers(root: Path = ROOT, today: date | None = None) -> tuple[list[str], dict[str, Any]]:
    findings, day = [], today or cp.utc_now().date()
    candidates, development, runtime = _object(root / "config" / "public-options-provider-candidates.json"), _object(root / "config" / "public-options-development-provider.json"), _object(root / "config" / "runtime-policy.json")
    wrangler, builder = tomllib.loads((root / "cloud" / "wrangler.toml").read_text(encoding="utf-8")), (root / "scripts" / "build_line_public_options.py").read_text(encoding="utf-8")
    req_top = {"schema_version", "purpose", "automatic_activation", "owner_watchlist_inheritance", "ibkr_or_broker_account_fallback", "paid_fallback", "production_quote_provider_selected", "providers"}
    if unk_top := sorted(set(candidates).difference(req_top)): findings.append("public-options-provider-candidates.json: unknown top-level field(s): " + ", ".join(unk_top))
    if candidates.get("schema_version") != 2: findings.append("public-options-provider-candidates.json: schema_version must be 2")
    for k in ("automatic_activation", "owner_watchlist_inheritance", "ibkr_or_broker_account_fallback", "paid_fallback"):
        if candidates.get(k) is not False: findings.append(f"public-options-provider-candidates.json: {k} must be false")
    if type(candidates.get("production_quote_provider_selected")) is not bool: findings.append("public-options-provider-candidates.json: production_quote_provider_selected must be a boolean")
    if not isinstance(providers := candidates.get("providers"), list): raise PublicOptionsProviderError("public options candidates require a providers array")
    if len(providers) < 8: findings.append("public options candidate catalog must contain at least eight providers")
    ids, jurs, auths, roles, eligible_ids = set(), set(), set(), set(), []
    counts = {"full": 0, "rev_elig": 0, "attempt": 0, "rej": 0, "pend": 0, "rev_acc": 0, "op_acc": 0}
    for i, p in enumerate(providers):
        lbl = f"providers[{i}]"
        if not isinstance(p, dict): findings.append(f"{lbl}: provider must be an object"); continue
        if unk := sorted(set(p).difference(REQUIRED_PROVIDER_FIELDS | OPTIONAL_PROVIDER_FIELDS)): findings.append(f"{lbl}: unknown field(s): {', '.join(unk)}")
        if mis := sorted(REQUIRED_PROVIDER_FIELDS.difference(p)): findings.append(f"{lbl}: missing field(s): {', '.join(mis)}")
        pid = str(p.get("id") or "").strip()
        if not pid: findings.append(f"{lbl}: id is required")
        elif pid in ids: findings.append(f"{lbl}: duplicate id {pid}")
        ids.add(pid); tag = pid or lbl
        if auth := str(p.get("authority") or "").strip(): auths.add(auth)
        for src, bag, key in ((p.get("jurisdictions"), jurs, "jurisdictions"), (p.get("data_roles"), roles, "data_roles")):
            if not isinstance(src, list) or not src: findings.append(f"{tag}: {key} cannot be empty")
            else: bag.update(str(x).strip() for x in src if str(x).strip())
        for f in ("official_url", "rights_evidence_url"):
            if not _safe_https(p.get(f)): findings.append(f"{tag}: {f} must be safe HTTPS")
        if not isinstance(p.get("review_notes"), str) or not p["review_notes"].strip(): findings.append(f"{tag}: review_notes are required")
        rs, ad, auto, rev_at = p.get("rights_status"), p.get("adapter_status"), p.get("automated_access_allowed"), p.get("rights_reviewed_at")
        if rs not in ALLOWED_RIGHTS_STATUSES: findings.append(f"{tag}: invalid rights_status")
        if ad not in ALLOWED_ADAPTER_STATUSES: findings.append(f"{tag}: invalid adapter_status")
        if auto is not None and type(auto) is not bool: findings.append(f"{tag}: automated_access_allowed must be true, false or null")
        if rs == "review_before_enable":
            counts["pend"] += 1
            for cond, msg in ((auto is not None, "pending rights review requires automated_access_allowed=null"), (rev_at is not None, "pending rights review requires rights_reviewed_at=null"), (ad == "not_permitted", "pending source cannot be marked not_permitted without a decision")):
                if cond: findings.append(f"{pid}: {msg}")
        elif rs in _RIGHTS_RULES:
            exp_auto, op, bad_ad, m_auto, m_date, m_ad = _RIGHTS_RULES[rs]
            counts["rej" if rs == "automated_access_prohibited" else "rev_acc" if rs == "reviewed_public_access" else "pend"] += (0 if rs == "licence_required" else 1)
            for cond, msg in ((auto is not exp_auto, m_auto), (not _review_date(rev_at), m_date), (ad != bad_ad if op == "==" else ad == bad_ad, m_ad)):
                if cond: findings.append(f"{pid}: {msg}")
        elif rs == OPERATOR_ACCEPTED_STATUS:
            counts["op_acc"] += 1; pinned = OPERATOR_ACCEPTED_PROVIDERS.get(pid)
            for cond, msg in ((pinned is None, f"{OPERATOR_ACCEPTED_STATUS} is accepted only for the pinned operator decisions"), (auto is not None, "operator-accepted provider requires automated_access_allowed=null (no rights review exists)"), (ad not in OPERATOR_ACCEPTED_ADAPTER_STATUSES, "operator-accepted provider requires a candidate or reviewed adapter"), (not _review_date(rev_at), "operator-accepted provider requires a real, non-future decision date")):
                if cond: findings.append(f"{pid}: {msg}")
            if pinned is not None:
                dec = pinned["operator_decision"]
                if p.get("operator_decision") != dec: findings.append(f"{pid}: operator_decision must equal the pinned operator decision")
                if rev_at != dec["decided_at"]: findings.append(f"{pid}: operator-accepted provider requires rights_reviewed_at equal to the decision date")
                if isinstance(p.get("admitted_scopes"), list) and not all(_scope_tuple(e) in pinned["scopes"] for e in p["admitted_scopes"]): findings.append(f"{pid}: admitted_scopes must be a subset of the pinned operator-accepted scopes")
        if "operator_decision" in p and rs != OPERATOR_ACCEPTED_STATUS: findings.append(f"{tag}: operator_decision is allowed only with rights_status {OPERATOR_ACCEPTED_STATUS}")
        if pid in AUTOMATION_PROHIBITED_PROVIDER_IDS:
            for cond, msg in ((rs != "automated_access_prohibited", "provider is pinned as automation-prohibited"), (auto is not False, "pinned provider cannot allow automated access"), (ad != "not_permitted", "pinned provider cannot receive an executable adapter")):
                if cond: findings.append(f"{pid}: {msg}")
        for f in ("runtime_enabled", "line_quote_eligible"):
            if type(p.get(f)) is not bool: findings.append(f"{tag}: {f} must be a boolean")
        en, le, rev, acc = p.get("runtime_enabled") is True, p.get("line_quote_eligible") is True, _rights_reviewed(p), _operator_accepted(p)
        if en or le:
            counts["attempt"] += 1
            if rs == OPERATOR_ACCEPTED_STATUS:
                if not acc: findings.append(f"{pid}: enabled/eligible operator-accepted provider does not satisfy its pinned decision")
            else:
                for cond, msg in ((rs != "reviewed_public_access", "enabled/eligible provider lacks rights review"), (auto is not True, "enabled/eligible provider does not allow automation"), (ad != ADAPTER_REVIEWED, "enabled/eligible provider lacks reviewed adapter")):
                    if cond: findings.append(f"{pid}: {msg}")
        if en != le: findings.append(f"{pid}: runtime_enabled and line_quote_eligible must change atomically")
        if en and le and (rev or acc):
            counts["full"] += 1; eligible_ids.append(pid)
            if rev: counts["rev_elig"] += 1
        findings.extend(_scope_findings(tag, p, enabled=en or le, today=day))
    if AUTOMATION_PROHIBITED_PROVIDER_IDS.difference(ids): findings.append("automation-prohibited provider decisions were removed from the catalog")
    for bad, msg in ((len(jurs) < 6, "public options candidates lack jurisdictional diversity"), (len(auths) < 8, "public options candidates lack authority diversity"), (not any("quote" in r for r in roles), "public options candidates lack quote-oriented roles"), (not any("open_interest" in r for r in roles), "public options candidates lack open-interest roles")):
        if bad: findings.append(msg)
    for k, exp in _DEV_EXPECTED.items():
        if development.get(k) != exp: findings.append(f"public-options-development-provider.json: {k} must be {exp!r}")
    if development.get("provider_id") != "yfinance_unreviewed_delayed": findings.append("Development provider must be explicitly identified as unreviewed yfinance")
    vars_doc = wrangler.get("vars") if isinstance(wrangler.get("vars"), dict) else {}
    cur_en = str(vars_doc.get("CURRENT_PUBLIC_DATA_ENABLED") or "").casefold() == "true"
    line, data = (runtime.get(k) if isinstance(runtime.get(k), dict) else {} for k in ("line", "data"))
    for bad, msg in ((counts["rev_elig"] == 0 and cur_en, "cloud/wrangler.toml: CURRENT_PUBLIC_DATA_ENABLED must remain false without an eligible provider"), (counts["full"] == 0 and candidates.get("production_quote_provider_selected") is not False, "production_quote_provider_selected must remain false"), (counts["full"] > 0 and candidates.get("production_quote_provider_selected") is not True, "eligible provider requires explicit production_quote_provider_selected=true"), ("import yfinance as yf" not in builder, "Public option builder development-provider classification is stale"), ("fetch_options_ibkr" in builder or "options_service" in builder, "Public option builder must not import broker/provider orchestration"), (line.get("ibkr_bridge") is not False or line.get("brokerage_connection") is not False, "runtime-policy.json: LINE broker boundary must remain false"), (data.get("required_sources_must_be_free") is not True, "runtime-policy.json: public option sources must remain free-only")):
        if bad: findings.append(msg)
    summary = {"candidate_count": len(providers), "authority_count": len(auths), "jurisdiction_count": len(jurs), "data_role_count": len(roles), "pending_rights_count": counts["pend"], "automation_prohibited_count": counts["rej"], "reviewed_public_access_count": counts["rev_acc"], "operator_accepted_count": counts["op_acc"], "runtime_enabled_count": sum(isinstance(v, dict) and v.get("runtime_enabled") is True for v in providers), "line_quote_eligible_count": sum(isinstance(v, dict) and v.get("line_quote_eligible") is True for v in providers), "attempted_activation_count": counts["attempt"], "fully_eligible_count": counts["full"], "fully_eligible_provider_ids": sorted(eligible_ids), "development_provider": development.get("provider_id"), "production_provider_selected": candidates.get("production_quote_provider_selected")}
    return findings, summary

class PublicOptionPolicy:
    __slots__ = ("_providers",)
    def __init__(self, providers: dict[str, dict[str, Any]]) -> None: object.__setattr__(self, "_providers", copy.deepcopy(providers))
    def __setattr__(self, name: str, value: Any) -> None: raise AttributeError("PublicOptionPolicy is immutable")
    def provider_ids(self) -> list[str]: return sorted(self._providers)
    def provider(self, provider_id: str) -> dict[str, Any] | None: return copy.deepcopy(self._providers.get(provider_id))

def load_public_option_policy(root: Path = ROOT, today: date | None = None) -> PublicOptionPolicy:
    try:
        day = today or cp.utc_now().date(); findings, _ = audit_public_options_providers(root, today=day)
        cat = _object(root / "config" / "public-options-provider-candidates.json"); provs = cat.get("providers")
        if findings or cat.get("production_quote_provider_selected") is not True or not isinstance(provs, list): return PublicOptionPolicy({})
        elig: dict[str, dict[str, Any]] = {}
        for p in provs:
            if not isinstance(p, dict): return PublicOptionPolicy({})
            if not (p.get("runtime_enabled") is True and p.get("line_quote_eligible") is True and _display_admissible(p)): continue
            rev, thr = cp.parse_iso_day(p.get("rights_reviewed_at")), cp.parse_iso_day(p.get("review_valid_through"))
            if rev is None or thr is None or rev > day or thr < day or thr < rev or not (_safe_https(p.get("official_url")) and _safe_https(p.get("rights_evidence_url"))) or not isinstance(p.get("admitted_scopes"), list) or not p["admitted_scopes"]: continue
            elig[str(p["id"])] = p
        return PublicOptionPolicy(elig)
    except Exception: return PublicOptionPolicy({})

def public_option_cycle_admission(cycle: Any, policy: Any) -> str | None:
    if not isinstance(policy, PublicOptionPolicy) or not isinstance(cycle, dict): return OPTION_RIGHTS_NOT_ADMITTED
    claimed = {f: cycle.get(f) for f in IDENTITY_FIELDS}
    if any(type(v) is not str or not v for v in claimed.values()): return OPTION_RIGHTS_NOT_ADMITTED
    p = policy.provider(claimed["provider_id"]); scopes = p.get("admitted_scopes") if p else None
    return None if isinstance(scopes, list) and any(isinstance(s, dict) and all(s.get(k) == claimed[k] for k in SCOPE_KEYS) for s in scopes) else OPTION_RIGHTS_NOT_ADMITTED

def main() -> int:
    try: findings, summary = audit_public_options_providers()
    except (FileNotFoundError, json.JSONDecodeError, tomllib.TOMLDecodeError, PublicOptionsProviderError, OSError) as exc: print(f"PUBLIC OPTIONS PROVIDER GATE FAILED\n- {exc}"); return 1
    if findings: print("PUBLIC OPTIONS PROVIDER GATE FAILED"); [print(f"- {f}") for f in findings]; return 1
    print("PUBLIC OPTIONS PROVIDER GATE PASSED"); print(json.dumps(summary, ensure_ascii=False, sort_keys=True)); return 0

if __name__ == "__main__": raise SystemExit(main())
