import adrMap from "../../../config/option-adr-map-v1.json";
import catalog from "../../../config/public-options-provider-candidates.json";
import predecessorCatalog from "./options-provider-catalog-4065fbe.json";
import { CURRENT_OPTIONS_CATALOG_VERSION } from "./options-provider-catalog-version";
import { type LineOutboundMessage } from "../line-messages";
import { statusLabelZh } from "./status-labels";
import { formatTaipeiTimestamp, formatVisibleMoment } from "./line-formatters";
import { isValidUtcIsoInstant, validateCoveredCallCycle } from "./covered-call";
import { OPTIONS_KEY, OPTIONS_SHARD_KEYS } from "./market-observations";
import { OPTIONS_MAX_AGE_DEFAULT_MS, optionsMaxAgeHoursText } from "./options-max-age";
import { admitPublicOption } from "./public-options-admission";
import type { PublicSnapshotView } from "./public-snapshot";
import { HEX64_RE, hasExactKeys, inInt, isRealDay, isRecord, isUtcIso, parseJson, sha256Hex, textMessages, utf8Bytes } from "./shared-kit";

export const OPTIONS_COVERAGE_KEY = "v213:options-coverage:v1";
const MAX_BODY_BYTES = 200_000, FUTURE_SKEW_MS = 300_000, MAX_PROVIDERS = 32, MAX_JURISDICTIONS = 32, MAX_LOCAL = 8, MAX_OBSERVED = 64, OBSERVED_SHOWN = 24, PAGE_LIMIT = 4400, MAX_PAGES = 5;
const COVERAGE_NOTES = new Set(["CATALOG_COUNT_IS_NOT_INDEPENDENT_CONFIRMATION", "DECLARED_IS_NOT_COLLECTED_OR_LIVE", "EOD_INDEX_AND_DELTA_NOT_ADMITTED_BY_THIS_VIEW", "NO_RAW_QUOTES_IN_THIS_OBJECT", "ORIGIN_LINEAGE_UNKNOWN_NO_CORROBORATION_METRIC", "UNCATALOGUED_JURISDICTIONS_ARE_NOT_COVERAGE"]);
const RIGHTS_ZH: Readonly<Record<string, string>> = Object.freeze({ review_before_enable: "啟用前需審查", reviewed_public_access: "已審閱公開存取條件（非已准入）", automated_access_prohibited: "禁止自動存取", licence_required: "須授權", operator_accepted_unlicensed: "操作者接受未授權風險（非已准入）" });
const ADAPTER_ZH: Readonly<Record<string, string>> = Object.freeze({ not_implemented: "未實作", candidate_implemented: "候選已實作（未驗收）", adapter_reviewed: "轉接器已審閱（非報價准入）", not_permitted: "禁止使用" });
const ID_RE = /^[a-z0-9_]{1,64}$/, CODE_RE = /^[A-Z0-9_]{1,12}$/, VENUE_RE = /^[A-Z0-9][A-Z0-9_.-]{0,31}$/, MARKET_RE = /^[A-Z]{2,12}$/, TICKER_KEY_RE = /^[A-Z0-9.\- ]{1,16}$/;
const BODY_KEYS = ["schema", "generated_at", "purpose", "options_link", "catalog_summary", "providers", "jurisdictions", "local_capabilities", "observed", "data_completeness", "notes"];
const PROV_KEYS = ["provider_id", "name", "authority", "jurisdictions", "data_roles", "rights_status", "rights_reviewed_at", "adapter_status", "runtime_enabled", "line_quote_eligible", "public_admission", "declared"];
const OBS_KEYS = ["provider_id", "jurisdiction", "venue", "instrument_kind", "quote_basis", "publication_scope", "cycle_count", "ticker_key_count", "quote_as_of_max"];
export interface CoverageProvider { provider_id: string; name: string; authority: string; jurisdictions: string[]; data_roles: string[]; rights_status: string; rights_reviewed_at: string | null; adapter_status: string; runtime_enabled: boolean; line_quote_eligible: boolean }
export interface CoverageJurisdiction { code: string; provider_ids: string[]; catalog_provider_count: number }
export interface CoverageObserved { provider_id: string; jurisdiction: string; venue: string; instrument_kind: string; quote_basis: string; publication_scope: string; cycle_count: number; ticker_key_count: number; quote_as_of_max: string }
export type ObservedState = "VERIFIED_ADMITTED_ROWS" | "VERIFIED_NO_ADMITTED_ROWS_IN_SEALED_OPTIONS_BODY" | "UNKNOWN_NO_OPTIONS_BODY" | "UNKNOWN_LINK_OR_COUNT_MISMATCH";
export type OptionsCoverageStatus = "SNAPSHOT_UNAVAILABLE" | "COVERAGE_ABSENT" | "COVERAGE_SCHEMA_INVALID" | "COVERAGE_STALE" | "OK";
export interface OptionsCoverageResult { readonly status: OptionsCoverageStatus; readonly generated_at?: string }
interface RenderProjection { readonly generated_at: string; readonly issued_at: number; readonly valid_until: number; readonly providers: readonly CoverageProvider[]; readonly jurisdictions: readonly CoverageJurisdiction[]; readonly local_markets: readonly string[]; readonly observed_state: ObservedState; readonly observed: readonly CoverageObserved[] | null; readonly observed_valid_until: number }
interface ValidatedBody { generated_at: string; link: { key: string; sha256: string; utf8_bytes: number } | null; provider_count: number; production_selected: boolean; providers: CoverageProvider[]; jurisdictions: CoverageJurisdiction[]; local_markets: string[]; observed: CoverageObserved[]; catalogVersion: string | null }
interface Derived { providers: CoverageProvider[]; jurisdictions: CoverageJurisdiction[]; local_markets: string[]; production_selected: boolean }
const ISSUED = new WeakMap<object, RenderProjection>();
const deepFreeze = <T>(v: T): T => { if (v !== null && typeof v === "object" && !Object.isFrozen(v)) { Object.freeze(v); Object.values(v as Record<string, unknown>).forEach(deepFreeze); } return v; };
const plain = (status: OptionsCoverageStatus, generated_at?: string): OptionsCoverageResult => Object.freeze(generated_at === undefined ? { status } : { status, generated_at });
const boundedText = (v: unknown, max: number): v is string => typeof v === "string" && v.length >= 1 && v.length <= max && !/[\u0000-\u001f]/.test(v);
const stringList = (v: unknown, re: RegExp, min: number, max: number): string[] | null => Array.isArray(v) && inInt(v.length, min, max) && v.every(x => typeof x === "string" && re.test(x)) ? [...v] as string[] : null;
const validInstant = (raw: unknown): raw is string => typeof raw === "string" && (raw.length === 20 || raw.length === 24) && isUtcIso(raw);
const sameList = (a: readonly unknown[], b: readonly unknown[]) => a.length === b.length && a.every((x, i) => x === b[i]), codeCmp = (a: string, b: string) => (a < b ? -1 : a > b ? 1 : 0);
function parseProvider(item: unknown, strictBody: boolean): CoverageProvider | null {
  if (!isRecord(item) || (strictBody && (!hasExactKeys(item, PROV_KEYS) || (item.public_admission !== "ADMITTED" && item.public_admission !== "NOT_ADMITTED") || item.declared !== "CATALOG_DECLARED_UNVERIFIED"))) return null;
  const pid = strictBody ? item.provider_id : item.id, jurisdictions = stringList(item.jurisdictions, CODE_RE, 1, 8), data_roles = stringList(item.data_roles, ID_RE, 1, 8);
  if (typeof pid !== "string" || !ID_RE.test(pid) || !boundedText(item.name, 120) || !boundedText(item.authority, 120) || !jurisdictions || !data_roles || typeof item.rights_status !== "string"
    || !(item.rights_status in RIGHTS_ZH) || !(item.rights_reviewed_at === null || isRealDay(item.rights_reviewed_at)) || typeof item.adapter_status !== "string" || !(item.adapter_status in ADAPTER_ZH)
    || typeof item.runtime_enabled !== "boolean" || typeof item.line_quote_eligible !== "boolean") return null;
  return { provider_id: pid, name: item.name, authority: item.authority, jurisdictions, data_roles, rights_status: item.rights_status, rights_reviewed_at: item.rights_reviewed_at as string | null, adapter_status: item.adapter_status, runtime_enabled: item.runtime_enabled, line_quote_eligible: item.line_quote_eligible };
}
export function validateOptionsCoverage(raw: unknown): ValidatedBody | null {
  if (!isRecord(raw)) return null;
  const v2 = raw.schema === "v213-options-coverage-v2";
  if (!hasExactKeys(raw, v2 ? [...BODY_KEYS, "catalog_version"] : BODY_KEYS) || (raw.schema !== "v213-options-coverage-v1" && !v2) || (v2 && (typeof raw.catalog_version !== "string" || !/^sha256:[0-9a-f]{64}$/.test(raw.catalog_version)))
    || raw.purpose !== "SOURCE_COVERAGE_METADATA_ONLY" || raw.data_completeness !== "NOT_REAUDITED" || !validInstant(raw.generated_at)) return null;
  let link: ValidatedBody["link"] = null;
  if (raw.options_link !== null) {
    const o = raw.options_link; if (!isRecord(o) || !hasExactKeys(o, ["key", "sha256", "utf8_bytes"]) || o.key !== OPTIONS_KEY || typeof o.sha256 !== "string" || !HEX64_RE.test(o.sha256) || !inInt(o.utf8_bytes, 1, 1_900_000)) return null;
    link = { key: o.key, sha256: o.sha256, utf8_bytes: o.utf8_bytes };
  }
  const s = raw.catalog_summary;
  if (!isRecord(s) || !hasExactKeys(s, ["catalog_provider_count", "public_admitted_provider_count", "production_provider_selected"]) || !inInt(s.catalog_provider_count, 0, MAX_PROVIDERS)
    || !inInt(s.public_admitted_provider_count, 0, MAX_PROVIDERS) || typeof s.production_provider_selected !== "boolean" || !Array.isArray(raw.notes) || raw.notes.length > 8
    || new Set(raw.notes).size !== raw.notes.length || !raw.notes.every(n => typeof n === "string" && COVERAGE_NOTES.has(n)) || !Array.isArray(raw.providers) || raw.providers.length > MAX_PROVIDERS
    || !Array.isArray(raw.jurisdictions) || raw.jurisdictions.length > MAX_JURISDICTIONS || !Array.isArray(raw.local_capabilities) || raw.local_capabilities.length > MAX_LOCAL || !Array.isArray(raw.observed) || raw.observed.length > MAX_OBSERVED) return null;
  const providers = raw.providers.map(x => parseProvider(x, true)); if (providers.some(p => p === null) || new Set(providers.map(p => p!.provider_id)).size !== providers.length) return null;
  const jurisdictions: CoverageJurisdiction[] = [], local_markets: string[] = [], observed: CoverageObserved[] = [];
  for (const j of raw.jurisdictions) {
    if (!isRecord(j) || !hasExactKeys(j, ["code", "provider_ids", "catalog_provider_count"]) || typeof j.code !== "string" || !CODE_RE.test(j.code)) return null;
    const ids = stringList(j.provider_ids, ID_RE, 1, 32); if (!ids || new Set(ids).size !== ids.length || j.catalog_provider_count !== ids.length) return null;
    jurisdictions.push({ code: j.code, provider_ids: ids, catalog_provider_count: ids.length });
  }
  for (const lc of raw.local_capabilities) {
    if (!isRecord(lc) || !hasExactKeys(lc, ["market", "capability", "status"]) || typeof lc.market !== "string" || !MARKET_RE.test(lc.market) || lc.capability !== "COVERED_CALL_DELAYED_LOCAL_CANDIDATE" || lc.status !== "LOCAL_UNADMITTED_NO_CATALOG_IDENTITY") return null;
    local_markets.push(lc.market);
  }
  for (const ob of raw.observed) {
    if (!isRecord(ob) || !hasExactKeys(ob, OBS_KEYS) || typeof ob.provider_id !== "string" || !ID_RE.test(ob.provider_id) || typeof ob.jurisdiction !== "string" || !CODE_RE.test(ob.jurisdiction)
      || typeof ob.venue !== "string" || !VENUE_RE.test(ob.venue) || ob.instrument_kind !== "equity_option" || ob.quote_basis !== "delayed" || ob.publication_scope !== "public_line_quote"
      || !inInt(ob.cycle_count, 1, 100_000) || !inInt(ob.ticker_key_count, 1, 100_000) || !validInstant(ob.quote_as_of_max)) return null;
    observed.push({ provider_id: ob.provider_id, jurisdiction: ob.jurisdiction, venue: ob.venue, instrument_kind: ob.instrument_kind, quote_basis: ob.quote_basis, publication_scope: ob.publication_scope, cycle_count: ob.cycle_count, ticker_key_count: ob.ticker_key_count, quote_as_of_max: ob.quote_as_of_max });
  }
  return { generated_at: raw.generated_at, link, provider_count: s.catalog_provider_count, production_selected: s.production_provider_selected, providers: providers as CoverageProvider[], jurisdictions, local_markets, observed, catalogVersion: v2 ? raw.catalog_version as string : null };
}
function deriveFromCatalog(root: unknown): Derived | null {
  if (!isRecord(root) || !Array.isArray(root.providers) || root.providers.length > MAX_PROVIDERS || typeof root.production_quote_provider_selected !== "boolean") return null;
  const providers: CoverageProvider[] = [], byCode = new Map<string, string[]>();
  for (const item of root.providers) { const p = parseProvider(item, false); if (!p) return null; providers.push(p); for (const c of new Set(p.jurisdictions)) byCode.set(c, [...(byCode.get(c) ?? []), p.provider_id]); }
  const routing = (adrMap as unknown as { covered_markets?: unknown }).covered_markets;
  if (new Set(providers.map(p => p.provider_id)).size !== providers.length || byCode.size > MAX_JURISDICTIONS || !isRecord(routing)) return null;
  const jurisdictions = [...byCode.entries()].sort((a, b) => codeCmp(a[0], b[0])).map(([code, ids]) => ({ code, provider_ids: ids, catalog_provider_count: ids.length })), local_markets = Object.keys(routing).sort(codeCmp);
  return local_markets.length <= MAX_LOCAL && local_markets.every(m => MARKET_RE.test(m)) ? { providers, jurisdictions, local_markets, production_selected: root.production_quote_provider_selected } : null;
}
const sameProvider = (a: CoverageProvider, b: CoverageProvider) => a.provider_id === b.provider_id && a.name === b.name && a.authority === b.authority && sameList(a.jurisdictions, b.jurisdictions) && sameList(a.data_roles, b.data_roles)
  && a.rights_status === b.rights_status && a.rights_reviewed_at === b.rights_reviewed_at && a.adapter_status === b.adapter_status && a.runtime_enabled === b.runtime_enabled && a.line_quote_eligible === b.line_quote_eligible;
const matchesDerived = (b: ValidatedBody, d: Derived) => b.provider_count === d.providers.length && b.production_selected === d.production_selected && b.providers.length === d.providers.length && b.providers.every((r, i) => sameProvider(r, d.providers[i]!))
  && b.jurisdictions.length === d.jurisdictions.length && b.jurisdictions.every((r, i) => r.code === d.jurisdictions[i]!.code && sameList(r.provider_ids, d.jurisdictions[i]!.provider_ids) && r.catalog_provider_count === d.jurisdictions[i]!.catalog_provider_count) && sameList(b.local_markets, d.local_markets);
const rowKey = (r: CoverageObserved) => `${r.provider_id}|${r.jurisdiction}|${r.venue}|${r.instrument_kind}|${r.quote_basis}|${r.publication_scope}`;
async function recomputeObserved(view: PublicSnapshotView, link: NonNullable<ValidatedBody["link"]>, now: number, maxAgeMs: number): Promise<{ rows: CoverageObserved[]; validUntil: number } | null> {
  const text = await view.text([OPTIONS_KEY]); if (text === null) return null;
  const sealed = typeof view.sealedDigest === "function" ? view.sealedDigest(OPTIONS_KEY) : undefined;
  if (sealed !== undefined ? (sealed.sha256 !== link.sha256 || sealed.utf8_bytes !== link.utf8_bytes) : (utf8Bytes(text) !== link.utf8_bytes || await sha256Hex(text) !== link.sha256)) return null;
  const doc = parseJson(text); if (!isRecord(doc) || doc.schema !== "v213-options-v2" || !isRecord(doc.options) || !isValidUtcIsoInstant(doc.generated_at)) return null;
  const docTime = Date.parse(doc.generated_at); if (docTime - now > FUTURE_SKEW_MS || now - docTime > maxAgeMs) return null;
  let allOptions: Record<string, unknown> = doc.options;
  if (typeof view.hasSealedObject === "function") for (const k of OPTIONS_SHARD_KEYS.slice(1)) {
    if (!view.hasSealedObject(k)) continue; const st = await view.text([k]); if (st === null) return null; const sh = parseJson(st);
    if (!isRecord(sh) || sh.schema !== "v213-options-v2" || !isRecord(sh.options) || sh.generated_at !== doc.generated_at) return null; allOptions = { ...sh.options, ...allOptions };
  }
  let validUntil = docTime + maxAgeMs; const groups = new Map<string, { row: CoverageObserved; tickers: Set<string>; asOf: number }>();
  for (const [ticker, cycles] of Object.entries(allOptions)) {
    if (!isRecord(cycles)) return null; if (!TICKER_KEY_RE.test(ticker)) continue;
    for (const period of ["weekly", "monthly"] as const) {
      if (!Object.hasOwn(cycles, period)) continue; const entry = cycles[period]; if (isRecord(entry) && typeof entry.unavailable === "string") continue;
      const cycle = validateCoveredCallCycle(entry, now, doc.generated_at, period, { sharedHistory: cycles._hv, maxAgeMs }); if (!cycle || cycle.ticker !== ticker || !validInstant(cycle.timestamp) || !admitPublicOption(cycle, now).ok) continue;
      const base: CoverageObserved = { provider_id: cycle.provider_id as string, jurisdiction: cycle.jurisdiction as string, venue: cycle.venue as string, instrument_kind: cycle.instrument_kind as string, quote_basis: cycle.quote_basis, publication_scope: cycle.publication_scope as string, cycle_count: 0, ticker_key_count: 0, quote_as_of_max: cycle.timestamp };
      const key = rowKey(base), stamp = Date.parse(cycle.timestamp), grp = groups.get(key) ?? { row: base, tickers: new Set<string>(), asOf: -Infinity };
      grp.row.cycle_count += 1; grp.tickers.add(ticker); if (stamp > grp.asOf) { grp.asOf = stamp; grp.row.quote_as_of_max = cycle.timestamp; } groups.set(key, grp); validUntil = Math.min(validUntil, stamp + maxAgeMs);
    }
  }
  return { rows: [...groups.values()].map(g => ({ ...g.row, ticker_key_count: g.tickers.size })).sort((a, b) => codeCmp(rowKey(a), rowKey(b))), validUntil };
}
const sameObserved = (left: readonly CoverageObserved[], right: readonly CoverageObserved[]) => {
  const sort = (xs: readonly CoverageObserved[]) => [...xs].sort((x, y) => codeCmp(rowKey(x), rowKey(y))), a = sort(left), b = sort(right);
  return a.length === b.length && a.every((r, i) => rowKey(r) === rowKey(b[i]!) && r.cycle_count === b[i]!.cycle_count && r.ticker_key_count === b[i]!.ticker_key_count && r.quote_as_of_max === b[i]!.quote_as_of_max);
};
export async function loadOptionsCoverage(view: PublicSnapshotView, now = Date.now(), maxAgeMs = OPTIONS_MAX_AGE_DEFAULT_MS): Promise<OptionsCoverageResult> {
  if (view.integrity !== "sealed") return plain("SNAPSHOT_UNAVAILABLE");
  if (typeof view.hasSealedObject !== "function" || !view.hasSealedObject(OPTIONS_COVERAGE_KEY)) return plain("COVERAGE_ABSENT");
  const text = await view.text([OPTIONS_COVERAGE_KEY]); if (text === null) return plain("COVERAGE_ABSENT");
  if (text.length > MAX_BODY_BYTES || utf8Bytes(text) > MAX_BODY_BYTES) return plain("COVERAGE_SCHEMA_INVALID");
  const raw = parseJson(text), valid = raw ? validateOptionsCoverage(raw) : null, current = deriveFromCatalog(catalog);
  if (!valid || !current || (valid.catalogVersion !== null && valid.catalogVersion !== CURRENT_OPTIONS_CATALOG_VERSION)) return plain("COVERAGE_SCHEMA_INVALID");
  const currentMatches = matchesDerived(valid, current), predecessor = valid.catalogVersion === null && !currentMatches ? deriveFromCatalog(predecessorCatalog) : null;
  const derived = currentMatches ? current : predecessor && matchesDerived(valid, predecessor) ? predecessor : null; if (!derived) return plain("COVERAGE_SCHEMA_INVALID");
  const generated = Date.parse(valid.generated_at); if (generated - now > FUTURE_SKEW_MS) return plain("COVERAGE_SCHEMA_INVALID"); if (now - generated > maxAgeMs) return plain("COVERAGE_STALE", valid.generated_at);
  let observedState: ObservedState = "UNKNOWN_NO_OPTIONS_BODY", observed: CoverageObserved[] | null = null, observedValidUntil = generated + maxAgeMs;
  if (valid.link !== null) {
    const rec = await recomputeObserved(view, valid.link, now, maxAgeMs);
    if (rec === null || !sameObserved(rec.rows, valid.observed)) observedState = "UNKNOWN_LINK_OR_COUNT_MISMATCH";
    else { observed = rec.rows; observedValidUntil = rec.validUntil; observedState = rec.rows.length === 0 ? "VERIFIED_NO_ADMITTED_ROWS_IN_SEALED_OPTIONS_BODY" : "VERIFIED_ADMITTED_ROWS"; }
  }
  const wrapper = plain("OK", valid.generated_at);
  ISSUED.set(wrapper, deepFreeze({ generated_at: valid.generated_at, issued_at: now, valid_until: generated + maxAgeMs, providers: derived.providers, jurisdictions: derived.jurisdictions, local_markets: derived.local_markets, observed_state: observedState, observed, observed_valid_until: observedValidUntil }));
  return wrapper;
}
const CAVEAT = "宣告 ≠ 已收集 ≠ 已准入 ≠ 即時；非報價、非涵蓋保證；EOD、指數、Delta 不在本視圖；本服務不下單。", NAV = ["快捷指令：", "• 期權功能入口：期權", "• 回功能選單：選單"], TITLE = "【全球期權來源與缺口】來源狀態說明（非即時報價、非涵蓋保證）";
const toMessages = (pages: readonly (readonly string[])[]): LineOutboundMessage[] => textMessages(pages.map((page, i) => [...(pages.length > 1 ? [`（第 ${i + 1}/${pages.length} 頁）`] : []), ...page, "", CAVEAT, ...(i === pages.length - 1 ? ["", ...NAV] : [])].join("\n")));
function paginate(lines: readonly string[]): string[][] | null {
  const budget = PAGE_LIMIT - CAVEAT.length - NAV.join("\n").length - 40, pages: string[][] = [[]]; let used = 0;
  for (const line of lines) { if (line.length > budget) return null; if (used + line.length + 1 > budget && pages[pages.length - 1]!.length > 0) { pages.push([]); used = 0; } pages[pages.length - 1]!.push(line); used += line.length + 1; }
  return pages.length <= MAX_PAGES ? pages : null;
}
function unavailable(status: string, generatedAt?: unknown, maxAgeMs = OPTIONS_MAX_AGE_DEFAULT_MS): LineOutboundMessage[] {
  const known = status === "SNAPSHOT_UNAVAILABLE" || status === "COVERAGE_ABSENT" || status === "COVERAGE_STALE" ? status : "COVERAGE_SCHEMA_INVALID";
  const reasons: Record<string, string> = { SNAPSHOT_UNAVAILABLE: "目前沒有已封存驗收的公開快照。", COVERAGE_ABSENT: "當輪已封存快照不含來源與缺口物件。",
    COVERAGE_STALE: `來源與缺口物件已逾時（產生於 ${validInstant(generatedAt) ? generatedAt : "未知"}，超過 ${optionsMaxAgeHoursText(maxAgeMs)} 小時有效上限）。`, COVERAGE_SCHEMA_INVALID: "來源與缺口物件未通過驗證、與目錄不符或不是由本模組驗證簽發，已拒絕顯示。" };
  return toMessages([[TITLE, `【注意】來源與缺口資訊暫不可用（${statusLabelZh(known)}）：${reasons[known]}`, "不以舊資料、快取或推測代替；沒有任何報價因此被視為可用。"]]);
}
export function buildOptionsCoverageMessages(result: OptionsCoverageResult, _isText = true, maxAgeMs = OPTIONS_MAX_AGE_DEFAULT_MS): LineOutboundMessage[] {
  if (result === null || typeof result !== "object") return unavailable("COVERAGE_SCHEMA_INVALID");
  const projection = ISSUED.get(result); if (!projection) return unavailable(result.status === "OK" ? "COVERAGE_SCHEMA_INVALID" : String(result.status), result.generated_at, maxAgeMs);
  const now = Date.now(); if (now > projection.valid_until || now < projection.issued_at - FUTURE_SKEW_MS) return unavailable("COVERAGE_STALE", projection.generated_at, maxAgeMs);
  let observed = projection.observed, observedState = projection.observed_state;
  if (observed !== null && observed.length > 0 && (now > projection.observed_valid_until || observed.some(r => !admitPublicOption(r, now).ok))) { observed = null; observedState = "UNKNOWN_LINK_OR_COUNT_MISMATCH"; }
  const lines: string[] = [TITLE, `快照產生時間：${formatTaipeiTimestamp(projection.generated_at)}`, "以下只是來源與缺口的中繼資料，不含任何價格。"];
  if (observedState === "VERIFIED_ADMITTED_ROWS" && observed && observed.length > 0) {
    lines.push("已驗證的公開准入資料（本 Worker 依自身目錄與封存期權本文重新計算；延遲備兌買權，非 EOD、非指數；標的數為封存期權文件的不同代號鍵，不是原生標的）：",
      ...observed.slice(0, OBSERVED_SHOWN).map(r => `• ${r.provider_id}｜${r.jurisdiction}/${r.venue}｜${r.cycle_count} 個週期、${r.ticker_key_count} 個代號鍵｜最新報價時間 ${formatVisibleMoment(r.quote_as_of_max)}`));
    if (observed.length > OBSERVED_SHOWN) lines.push(`（共 ${observed.length} 列，顯示 ${OBSERVED_SHOWN} 列，另有 ${observed.length - OBSERVED_SHOWN} 列未顯示）`);
  } else lines.push(observedState === "VERIFIED_NO_ADMITTED_ROWS_IN_SEALED_OPTIONS_BODY" ? "本快照的封存期權本文中，沒有任何通過目錄准入的週期；這只描述本快照，不代表其他地方沒有收集到資料（尚未重新稽核）。" : "已准入資料筆數與時間：未知（無法以封存期權本文證明或已過有效期）；不以 0 或推測代替。");
  if (projection.local_markets.length > 0) lines.push(`本機路由宣告（來自備兌買權路由設定，不是觀察到的資料；此本機生產路徑未取得目錄身分，不代表整個國家沒有目錄來源）：${projection.local_markets.join("、")}。`);
  const providerLines = projection.providers.map(r => `• ${r.provider_id}｜${r.authority}｜${r.jurisdictions.join("/")}｜權利:${RIGHTS_ZH[r.rights_status] ?? "權利未核實"}｜轉接:${ADAPTER_ZH[r.adapter_status] ?? "未核實"}｜宣告未驗證`);
  const jurisdictionLines = projection.jurisdictions.map(r => `• ${r.code}：目錄來源 ${r.catalog_provider_count} 筆（宣告，不代表已收集或可用）`);
  const tail = ["未列出的國家或地區：沒有目錄來源或屬未知，未列出不代表涵蓋；ADR 路徑是替代標的，不是本地市場期權。", "目錄筆數只是目錄筆數，不是獨立佐證；原始生產者血緣未知，不計佐證。"];
  const pages = paginate([...lines, `目錄宣告的來源（共 ${providerLines.length} 筆）：`, ...providerLines, "目錄涵蓋的司法管轄區（依目錄原文代碼，GLOBAL 只是角色代碼，不代表所有國家）：", ...jurisdictionLines, ...tail])
    ?? paginate([...lines, `目錄宣告的來源（共 ${providerLines.length} 筆，僅列代號）：${projection.providers.map(r => r.provider_id).join("、")}`, "目錄涵蓋的司法管轄區（依目錄原文代碼）：" + projection.jurisdictions.map(r => `${r.code}(${r.catalog_provider_count})`).join("、"), ...tail]);
  return pages === null ? unavailable("COVERAGE_SCHEMA_INVALID") : toMessages(pages);
}