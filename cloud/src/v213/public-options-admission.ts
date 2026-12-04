import catalog from "../../../config/public-options-provider-candidates.json";
import { dayUtcMs, hasExactKeys, hasOwn, httpsUrl, isRecord, nonEmptyStr } from "./shared-kit";
export const OPTION_RIGHTS_NOT_ADMITTED = "OPTION_RIGHTS_NOT_ADMITTED", OPTION_RIGHTS_NOT_ADMITTED_ZH = "期權報價未取得公開散布權利准入（OPTION_RIGHTS_NOT_ADMITTED）；僅限本機研究，不公開顯示。";
export class OptionRightsNotAdmittedError extends Error { readonly code = OPTION_RIGHTS_NOT_ADMITTED; constructor() { super(OPTION_RIGHTS_NOT_ADMITTED); this.name = "OptionRightsNotAdmittedError"; } }
export type PublicOptionAdmission = { readonly ok: true; readonly provider_id: string; readonly operator_accepted?: true } | { readonly ok: false; readonly reason: typeof OPTION_RIGHTS_NOT_ADMITTED };
const DENIED: PublicOptionAdmission = { ok: false, reason: OPTION_RIGHTS_NOT_ADMITTED }, DAY_MS = 86_400_000, VENUE_RE = /^[A-Z0-9][A-Z0-9_.-]{0,31}$/, OP_STATUS = "operator_accepted_unlicensed";
const TOP_FIELDS = new Set(["schema_version", "purpose", "automatic_activation", "owner_watchlist_inheritance", "ibkr_or_broker_account_fallback", "paid_fallback", "production_quote_provider_selected", "providers"]);
const ROOT_FALSE = ["automatic_activation", "owner_watchlist_inheritance", "ibkr_or_broker_account_fallback", "paid_fallback"], PROHIBITED_IDS = ["cboe_public_options_market_data", "marketdata_app_free_forever", "occ_public_market_data", "tradier_broker_market_data_api"];
const REQ_FIELDS = ["id", "name", "authority", "jurisdictions", "data_roles", "official_url", "rights_evidence_url", "rights_status", "automated_access_allowed", "rights_reviewed_at", "review_notes", "adapter_status", "runtime_enabled", "line_quote_eligible"];
const ALL_FIELDS = new Set([...REQ_FIELDS, "admitted_scopes", "review_valid_through", "operator_decision"]), SCOPE_KEYS = ["instrument_kind", "jurisdiction", "publication_scope", "quote_basis", "venue"];
const RIGHTS_STATUSES = new Set(["review_before_enable", "reviewed_public_access", "automated_access_prohibited", "licence_required", OP_STATUS]), ADAPTER_STATUSES = new Set(["not_implemented", "candidate_implemented", "adapter_reviewed", "not_permitted"]);
const OP_ADAPTERS = new Set(["candidate_implemented", "adapter_reviewed"]), REC_DOC = "docs/PUBLIC_OPTIONS_PROVIDER_RIGHTS_REVIEW.md", scopeTuple = (j: string, v: string, qb = "delayed") => JSON.stringify([j, v, "equity_option", qb, "public_line_quote"]);
const OPERATOR_ACCEPTED: Readonly<Record<string, { readonly decision: Readonly<Record<string, string>>; readonly scopes: ReadonlySet<string> }>> = {
  yahoo_finance_option_chain: { decision: { decision_id: "OPERATOR-DECISION-OPTIONS-DISPLAY-ALL-20261013", decided_at: "2026-10-13", record: REC_DOC }, scopes: new Set([scopeTuple("US", "US_LISTED_OPTIONS"), scopeTuple("US", "US_LISTED_OPTIONS", "previous_session_last")]) },
  nasdaq_nordic_option_chain: { decision: { decision_id: "OPERATOR-DECISION-OPTIONS-NORDIC-DISPLAY-20261017", decided_at: "2026-10-17", record: REC_DOC }, scopes: new Set([scopeTuple("SE", "NASDAQ_STOCKHOLM_OPTIONS")]) },
  nasdaq_public_option_chain: { decision: { decision_id: "OPERATOR-DECISION-V18-BOUNDARY-ITEMS-A1-A4-C1-C3-20261019", decided_at: "2026-10-19", record: REC_DOC }, scopes: new Set([scopeTuple("US", "US_LISTED_OPTIONS")]) },
};
const rightsReviewed = (p: Record<string, unknown>) => p.rights_status === "reviewed_public_access" && p.automated_access_allowed === true && p.adapter_status === "adapter_reviewed";
const exactScopeKey = (e: unknown): string | null => isRecord(e) && SCOPE_KEYS.every(k => typeof e[k] === "string") && Object.keys(e).length === 5 ? JSON.stringify([e.jurisdiction, e.venue, e.instrument_kind, e.quote_basis, e.publication_scope]) : null;
const sameDecision = (v: unknown, d: Readonly<Record<string, string>>) => isRecord(v) && hasExactKeys(v, Object.keys(d)) && Object.keys(d).every(k => v[k] === d[k]);
const pinnedOp = (id: unknown) => (typeof id === "string" && hasOwn(OPERATOR_ACCEPTED, id) ? OPERATOR_ACCEPTED[id] : undefined);
function operatorAccepted(p: Record<string, unknown>): boolean {
  const pinned = pinnedOp(p.id), scopes = p.admitted_scopes;
  return Boolean(pinned && Array.isArray(scopes) && scopes.length > 0 && p.rights_status === OP_STATUS && p.automated_access_allowed === null && typeof p.adapter_status === "string"
    && OP_ADAPTERS.has(p.adapter_status) && p.rights_reviewed_at === pinned.decision.decided_at && sameDecision(p.operator_decision, pinned.decision) && scopes.every(e => { const k = exactScopeKey(e); return k !== null && pinned.scopes.has(k); }));
}
function scopeFieldsOk(p: Record<string, unknown>, enabled: boolean, today: number): boolean {
  if (enabled && (!hasOwn(p, "admitted_scopes") || !hasOwn(p, "review_valid_through"))) return false;
  if (hasOwn(p, "review_valid_through")) { const through = dayUtcMs(p.review_valid_through), reviewed = dayUtcMs(p.rights_reviewed_at); if (through === null || reviewed === null || through < reviewed || (enabled && through < today)) return false; }
  if (hasOwn(p, "admitted_scopes")) {
    const scopes = p.admitted_scopes, jurs = p.jurisdictions; if (!Array.isArray(scopes) || !scopes.length || !Array.isArray(jurs)) return false;
    for (const e of scopes) if (!isRecord(e) || !hasExactKeys(e, SCOPE_KEYS) || SCOPE_KEYS.some(k => typeof e[k] !== "string") || !jurs.includes(e.jurisdiction)
      || !VENUE_RE.test(e.venue as string) || e.instrument_kind !== "equity_option" || (e.quote_basis !== "delayed" && e.quote_basis !== "previous_session_last") || e.publication_scope !== "public_line_quote") return false;
  }
  return true;
}
interface ProviderFacts { readonly id: string; readonly authority: string; readonly jurisdictions: string[]; readonly roles: string[]; readonly fullyEligible: boolean }
function checkProvider(p: Record<string, unknown>, today: number): ProviderFacts | null {
  if (Object.keys(p).some(k => !ALL_FIELDS.has(k)) || REQ_FIELDS.some(k => !hasOwn(p, k))) return null;
  const { id, jurisdictions, data_roles: roles, rights_status: st, adapter_status: ad, automated_access_allowed: auto, rights_reviewed_at: ra } = p;
  if (typeof id !== "string" || !id.trim() || id !== id.trim() || !Array.isArray(jurisdictions) || !jurisdictions.length || !Array.isArray(roles) || !roles.length
    || !httpsUrl(p.official_url) || !httpsUrl(p.rights_evidence_url) || !nonEmptyStr(p.review_notes) || typeof st !== "string" || !RIGHTS_STATUSES.has(st) || typeof ad !== "string" || !ADAPTER_STATUSES.has(ad) || (auto !== null && typeof auto !== "boolean")) return null;
  const revDay = dayUtcMs(ra);
  if (st === "review_before_enable") { if (auto !== null || ra !== null || ad === "not_permitted") return null; }
  else if (st === "automated_access_prohibited" || st === "licence_required") { if (auto !== false || revDay === null || revDay > today || ad !== "not_permitted") return null; }
  else if (st === OP_STATUS) { const pinned = pinnedOp(id); if (!pinned || auto !== null || !OP_ADAPTERS.has(ad) || revDay === null || revDay > today || ra !== pinned.decision.decided_at || !sameDecision(p.operator_decision, pinned.decision) || (Array.isArray(p.admitted_scopes) && !p.admitted_scopes.every(e => { const k = exactScopeKey(e); return k !== null && pinned.scopes.has(k); }))) return null; }
  else if (auto !== true || revDay === null || revDay > today || ad === "not_permitted") return null;
  if ((hasOwn(p, "operator_decision") && st !== OP_STATUS) || (PROHIBITED_IDS.includes(id) && (st !== "automated_access_prohibited" || auto !== false || ad !== "not_permitted")) || typeof p.runtime_enabled !== "boolean"
    || typeof p.line_quote_eligible !== "boolean" || p.runtime_enabled !== p.line_quote_eligible || (p.runtime_enabled && !(st === OP_STATUS ? operatorAccepted(p) : rightsReviewed(p))) || !scopeFieldsOk(p, p.runtime_enabled, today)) return null;
  return { id, authority: typeof p.authority === "string" ? p.authority.trim() : "", jurisdictions: jurisdictions.map(x => String(x).trim()).filter(Boolean), roles: roles.map(x => String(x).trim()).filter(Boolean), fullyEligible: p.runtime_enabled && p.line_quote_eligible && (rightsReviewed(p) || operatorAccepted(p)) };
}
function validCatalogProviders(root: unknown, today: number): Record<string, unknown>[] | null {
  if (!isRecord(root) || Object.keys(root).some(k => !TOP_FIELDS.has(k)) || root.schema_version !== 2 || ROOT_FALSE.some(f => root[f] !== false) || !Array.isArray(root.providers) || root.providers.length < 8) return null;
  const ids = new Set<string>(), auths = new Set<string>(), jurs = new Set<string>(), roles = new Set<string>(), rows: Record<string, unknown>[] = []; let eligible = 0;
  for (const item of root.providers) { if (!isRecord(item)) return null; const f = checkProvider(item, today); if (!f || ids.has(f.id)) return null; ids.add(f.id); if (f.authority) auths.add(f.authority); f.jurisdictions.forEach(x => jurs.add(x)); f.roles.forEach(x => roles.add(x)); if (f.fullyEligible) eligible++; rows.push(item); }
  if (PROHIBITED_IDS.some(id => !ids.has(id)) || jurs.size < 6 || auths.size < 8 || ![...roles].some(r => r.includes("quote")) || ![...roles].some(r => r.includes("open_interest"))) return null;
  return typeof root.production_quote_provider_selected === "boolean" && root.production_quote_provider_selected === (eligible > 0) ? rows : null;
}
let catalogForDay: { readonly today: number; readonly providers: Record<string, unknown>[] | null } | undefined;
const catalogProvidersFor = (today: number) => (catalogForDay?.today === today ? catalogForDay : (catalogForDay = { today, providers: validCatalogProviders(catalog as unknown, today) })).providers;
export function admitPublicOption(subject: unknown, nowMs = Date.now()): PublicOptionAdmission {
  try {
    if (!isRecord(subject) || !Number.isFinite(nowMs)) return DENIED;
    const today = Math.floor(nowMs / DAY_MS) * DAY_MS, providers = catalogProvidersFor(today); if (!providers) return DENIED;
    const c: Record<string, string> = {}; for (const f of ["provider_id", "jurisdiction", "venue", "instrument_kind", "quote_basis", "publication_scope"]) { const v = subject[f]; if (typeof v !== "string" || !v) return DENIED; c[f] = v; }
    const matches = providers.filter(i => i.id === c.provider_id); if (matches.length !== 1) return DENIED;
    const p = matches[0]!, accepted = operatorAccepted(p), rev = dayUtcMs(p.rights_reviewed_at), vt = dayUtcMs(p.review_valid_through);
    if (p.runtime_enabled !== true || p.line_quote_eligible !== true || !(rightsReviewed(p) || accepted) || rev === null || vt === null || rev > today || vt < today || vt < rev || !Array.isArray(p.admitted_scopes)) return DENIED;
    return !p.admitted_scopes.some(e => isRecord(e) && e.instrument_kind === c.instrument_kind && e.jurisdiction === c.jurisdiction && e.publication_scope === c.publication_scope && e.quote_basis === c.quote_basis && e.venue === c.venue)
      ? DENIED : accepted ? { ok: true, provider_id: c.provider_id!, operator_accepted: true } : { ok: true, provider_id: c.provider_id! };
  } catch { return DENIED; }
}