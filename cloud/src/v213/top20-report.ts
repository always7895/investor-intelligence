import { fieldLabel, type FieldLocale } from "./field-labels";
import { isPublicCitationUrl } from "./public-citation";
import { validateTwoYearReturnCandidate, type TwoYearReturnEvidence } from "./top20-return-evidence";
import type { StorageEnv } from "../storage";
import { pinPublicSnapshot, type PublicSnapshotView } from "./public-snapshot";
import type { ParsedQuery } from "../core";
import { INSUFFICIENT_EVIDENCE_MESSAGE, bottleneckReportToTop20Report, readV213BottleneckReport } from "./bottleneck-report";
import evidencePolicy from "../../../config/v213-serenity-evidence-freshness-policy.json";
import { v213ReportAgeFresh } from "./report-age";
import { formatVisibleMoment } from "./line-formatters";
import { HEX64_RE, TICKER_RE, canonicalJson, clampNum, hasExactKeys, isFiniteNum, isRecord, lineSafe, parseJson, pctFmt, sha256Hex, utf8Bytes } from "./shared-kit";
export { v213ReportAgeFresh, v213ReportMaxAgeSeconds } from "./report-age";

export const EVIDENCE_CLASS_POLICY_KEY: Readonly<Record<string, string>> = { current_state_claim: "current_state_claim_max_age_days", market_observation: "market_observation_max_age_days", market_high_confidence: "market_high_confidence_freshest_max_age_days", structural_claim: "structural_claim_max_age_days" };
export const v213PolicyBindingMatches = async (binding: { policy_id?: unknown; policy_sha256?: unknown } | null | undefined): Promise<boolean> =>
  Boolean(isRecord(binding) && binding.policy_id === (evidencePolicy as { policy_id: string }).policy_id && typeof binding.policy_sha256 === "string" && HEX64_RE.test(binding.policy_sha256) && (await sha256Hex(canonicalJson(evidencePolicy))) === binding.policy_sha256);
export const v213EvidencePolicyDigest = () => sha256Hex(canonicalJson(evidencePolicy));
export interface EvidenceObservation { freshAsOf: string; retrievedAt?: string | null; evidenceClass?: string; sealTime?: string | null }
const stampWithin = (raw: unknown, observedAt: number, maxSec: number) => { if (typeof raw !== "string" || !raw) return null; const ms = Date.parse(raw), age = (observedAt - ms) / 1000; return Number.isFinite(ms) && Number.isFinite(age) && age >= -300 && age <= maxSec ? ms : null; };
export async function v213EvidenceWithinWindow(observations: readonly EvidenceObservation[], observedAt = Date.now()): Promise<boolean> {
  if (observations.length === 0) return false;
  const trusted = evidencePolicy as Record<string, unknown>;
  for (const o of observations) {
    const days = o.evidenceClass ? trusted[EVIDENCE_CLASS_POLICY_KEY[o.evidenceClass] ?? ""] : undefined; if (!isFiniteNum(days) || days <= 0 || stampWithin(o.freshAsOf, observedAt, days * 86400) === null) return false;
    const retMs = stampWithin(o.retrievedAt ?? "", observedAt, days * 86400), sealMs = o.sealTime ? Date.parse(o.sealTime) : NaN; if (retMs === null || (Number.isFinite(sealMs) && retMs > sealMs + 300_000)) return false;
  }
  return true;
}
export function v213TestOnlyDisclosure(captureAt: string | null | undefined, locale: FieldLocale = "bilingual"): string {
  const s = captureAt ? formatVisibleMoment(captureAt) : "-";
  return locale === "en" ? `[Test-only display] Rankings below were produced by the licensed test-qualification path; data captured ${s}; parts of the original disclosures date from 2025 and have not undergone formal current-state verification.`
    : locale === "zh-TW" ? `【僅供測試展示】以下排名經測試資格流程產生；資料擷取於 ${s}，部分原始披露為 2025 年，尚未完成正式現況驗證。`
    : `【僅供測試展示】以下排名經測試資格流程產生；資料擷取於 ${s}，部分原始披露為 2025 年，尚未完成正式現況驗證。 / [Test-only display] Rankings produced by the licensed test-qualification path; captured ${s}; parts of the original disclosures date from 2025, formal current-state verification pending.`;
}
export function v213AdmissionDisclosure(report: Pick<V213Top20Report, "records" | "evidence_capture_at">, locale: FieldLocale = "bilingual"): string {
  if (report.records.some(r => r.test_only_admission === true)) return v213TestOnlyDisclosure(report.evidence_capture_at, locale);
  const s = report.evidence_capture_at ? formatVisibleMoment(report.evidence_capture_at) : "-", zh = `【研究候選（未完成獨立核實）】公開資料排名，公司主張未達獨立雙來源驗證；資料擷取 ${s}。`, en = `[Research candidates] Public-data ranking; company claims are not independently corroborated; data captured ${s}.`;
  return locale === "en" ? en : locale === "zh-TW" ? zh : `${zh} / ${en}`;
}
export const v213FieldLocale = (value?: string): FieldLocale => { const l = (value ?? "bilingual").trim().toLowerCase(); return ["en", "english"].includes(l) ? "en" : ["zh-tw", "zh"].includes(l) ? "zh-TW" : "bilingual"; };
export type V213Top20Env = StorageEnv & { V213_FIELD_LOCALE?: string; V21_TOP20_MAX_AGE_SECONDS?: string; V213_GUIDANCE_MACHINE_ENABLED?: string; V213_GUIDANCE_WIRE_ENABLED?: string };
export interface V213ReportReference { readonly snapshot: string; readonly reportSha256: string }
const reportReferences = new WeakMap<V213Top20Report, V213ReportReference>();
export const getV213ReportReference = (r: V213Top20Report): V213ReportReference | null => reportReferences.get(r) ?? null;
function freezeReport(report: V213Top20Report, snapshot: string, reportSha256: string) {
  for (const row of report.records) { Object.freeze(row.current_order_source_urls); Object.freeze(row.future_order_source_urls); if (row.two_year_return_evidence) Object.freeze(row.two_year_return_evidence); Object.freeze(row); }
  Object.freeze(report.records); Object.freeze(report.display_columns); Object.freeze(report); reportReferences.set(report, Object.freeze({ snapshot, reportSha256 })); return report;
}
export async function readV213Top20Report(view: PublicSnapshotView): Promise<V213Top20Report | null> {
  if (view.kind === "invalid") return null; const raw = await view.text(["v213:top20-report:latest"]); if (raw === null || raw.length > 2_097_152) return null;
  const value = parseJson(raw), report = value ? parseV213Top20Report(value) : null;
  return report && (await v213PolicyBindingMatches(report.freshness_policy)) && utf8Bytes(raw) <= 2_097_152 ? freezeReport(report, view.kind === "legacy" ? "legacy" : `s:${view.runId}`, await sha256Hex(raw)) : null;
}
export const V213_STALE_RECORDS_MESSAGE = "公司資料取得時間已過期或無效，不能以新的報告日期掩蓋舊資料。 / Company retrieval time is stale or invalid.";
export const v213TimesAreFresh = (env: Pick<V213Top20Env, "V21_TOP20_MAX_AGE_SECONDS">, times: readonly (string | null)[], observedAt = Date.now()): boolean => {
  const limit = clampNum(Number(env.V21_TOP20_MAX_AGE_SECONDS ?? "7200") || 7200, 300, 86400); return times.length > 0 && times.every(v => stampWithin(v, observedAt, limit) !== null);
};
export const v213ReportTimesAreFresh = (env: Pick<V213Top20Env, "V21_TOP20_MAX_AGE_SECONDS">, sealStamp: string | null | undefined, reportTimes: readonly (string | null | undefined)[], observedAt = Date.now()): boolean => {
  if (!v213TimesAreFresh(env, [sealStamp ?? null], observedAt)) return false; const seal = Date.parse(sealStamp ?? ""); return v213ReportAgeFresh(reportTimes, observedAt) && reportTimes.every(v => Date.parse(v ?? "") <= seal + 300_000);
};
const obsFromReport = (r: { generated_at: string; records: ReadonlyArray<{ orders_state_as_of: string; retrieved_at: string; evidence_class: string }> }) =>
  r.records.map(row => ({ freshAsOf: row.orders_state_as_of, retrievedAt: row.retrieved_at, evidenceClass: row.evidence_class, sealTime: r.generated_at }));
const STALE_MSG = "七欄 Top20 資料已過期或時間無效，請等待新鮮公開資料。 / Seven-field Top20 is stale or invalid; fresh public data is required.";
async function freshnessError(env: V213Top20Env, stamp: string | null, doc: { generated_at: string; freshness_policy?: { policy_id?: unknown; policy_sha256?: unknown }; records: ReadonlyArray<{ orders_state_as_of: string; retrieved_at: string; evidence_class: string }> }, checkPolicy: boolean): Promise<string | null> {
  if (!v213ReportTimesAreFresh(env, stamp, [doc.generated_at])) return STALE_MSG;
  return !v213ReportTimesAreFresh(env, stamp, doc.records.map(r => r.retrieved_at)) || (checkPolicy && !(await v213PolicyBindingMatches(doc.freshness_policy))) || !(await v213EvidenceWithinWindow(obsFromReport(doc))) ? V213_STALE_RECORDS_MESSAGE : null;
}
export async function loadV213FreshTop20Report(env: V213Top20Env, query: ParsedQuery): Promise<V213Top20Report | string | null> {
  if (query.ticker || query.intent !== "ranking" || !/(?:top\s*20|前\s*20|排行|排名)/i.test(query.normalized)) return null;
  const view = await pinPublicSnapshot(env);
  if (view.integrity === "sealed") {
    const b = await readV213BottleneckReport(view);
    if (b && b.status === "QUALIFIED" && b.records.length > 0) {
      const err = await freshnessError(env, await view.text(["last_successful_pipeline_timestamp"]), b, true); if (err) return err;
      return freezeReport(bottleneckReportToTop20Report(b), `s:${view.runId}`, await sha256Hex((await view.text(["v213:top20-report:latest", "v213:bottleneck-report:latest"])) ?? ""));
    }
  }
  const report = await readV213Top20Report(view);
  if (view.integrity === "legacy" && view.runId === null && report) return INSUFFICIENT_EVIDENCE_MESSAGE;
  if (!report) return (view.integrity === "sealed" || view.kind === "invalid") ? INSUFFICIENT_EVIDENCE_MESSAGE : "七欄 Top20 報告尚未通過驗證；不退回五欄。 / Seven-field Top20 unavailable; no five-field fallback.";
  return (await freshnessError(env, await view.text(["last_successful_pipeline_timestamp"]), report, false)) ?? report;
}
export async function v213Top20ReportAnswer(env: V213Top20Env, query: ParsedQuery): Promise<string | null> {
  const result = await loadV213FreshTop20Report(env, query); if (!result || typeof result === "string") return result;
  if (!(await v213EvidenceWithinWindow(obsFromReport(result)))) return V213_STALE_RECORDS_MESSAGE;
  const locale = v213FieldLocale(env.V213_FIELD_LOCALE); return [v213TestOnlyDisclosure(result.evidence_capture_at, locale), formatV213Top20Report(result, locale)].join("\n");
}
export interface V213Top20ReportRecord { schema_version: 2; rank: number; ticker: string; name: string; long_term_return_pct: number | null; short_term_return_pct: number | null; two_year_total_return_pct?: number | null; two_year_return_evidence?: TwoYearReturnEvidence | null; industry: string; profit_summary: string; current_orders: string; future_orders_estimate: string; long_term_window: "2y_cagr"; short_term_window: "6m_price_return"; market_source: "yfinance"; profit_source: "sec_edgar"; orders_as_of: string; orders_confidence: string; current_order_source_urls: string[]; future_order_source_urls: string[]; numeric_total_order_estimate_prohibited: true; retrieved_at: string; orders_state_as_of: string; evidence_class: string; freshness_policy_key: string; test_only_admission: boolean; provider_scope: "public_only"; owner_watchlist_inherited: false }
export interface V213Top20Report { schema_version: 2; product_version: "2.1.3"; generated_at: string; freshness_policy: { policy_id: string; policy_sha256: string }; evidence_capture_at: string; display_columns: ["股票", "長期投資報酬率（近2年年化）", "短期投資報酬率（近6個月）", "行業別", "獲利簡述", "公司現在訂單", "未來訂單預估"]; long_term_definition: "trailing_2y_adjusted_close_cagr"; short_term_definition: "trailing_6m_adjusted_close_price_return"; records: V213Top20ReportRecord[]; provider_scope: "public_only"; owner_watchlist_inherited: false }
export const V213_TOP20_DISPLAY_COLUMNS = ["股票", "長期投資報酬率（近2年年化）", "短期投資報酬率（近6個月）", "行業別", "獲利簡述", "公司現在訂單", "未來訂單預估"] as const;
export const V213_TOP20_DISPLAY_COLUMNS_EN = ["Ticker", "Long-term return (2Y annualized)", "Short-term return (6M)", "Industry", "Profit summary", "Current orders", "Future order outlook"] as const;
export const V213_TOP20_DISPLAY_COLUMNS_BILINGUAL = [fieldLabel("ticker"), fieldLabel("long_term_return_pct"), fieldLabel("short_term_return_pct"), fieldLabel("industry"), fieldLabel("profit_summary"), fieldLabel("current_orders"), fieldLabel("future_orders_estimate")] as const;
export const V213_NO_CURRENT_ORDERS = "未揭露（無可靠公開訂單數字）", V213_NO_FUTURE_ORDER_ESTIMATE = "無可靠公開預估";
const REQUIRED_RECORD_KEYS = new Set(["schema_version", "rank", "ticker", "name", "long_term_return_pct", "short_term_return_pct", "industry", "profit_summary", "current_orders", "future_orders_estimate", "long_term_window", "short_term_window", "market_source", "profit_source", "orders_as_of", "orders_confidence", "current_order_source_urls", "future_order_source_urls", "numeric_total_order_estimate_prohibited", "retrieved_at", "orders_state_as_of", "evidence_class", "freshness_policy_key", "test_only_admission", "provider_scope", "owner_watchlist_inherited"]);
const OPTIONAL_RECORD_KEYS = new Set(["two_year_total_return_pct", "two_year_return_evidence"]), DOCUMENT_KEYS = new Set(["schema_version", "product_version", "generated_at", "freshness_policy", "evidence_capture_at", "display_columns", "long_term_definition", "short_term_definition", "records", "provider_scope", "owner_watchlist_inherited"]);
const retPctOrNull = (v: unknown): v is number | null => v === null || (isFiniteNum(v) && v >= -100), httpsUrls = (v: unknown): v is string[] => Array.isArray(v) && v.length <= 8 && v.every(isPublicCitationUrl), lineSafeText = (v: unknown, max: number): v is string => lineSafe(v, max) && !v.includes("｜");
function orderEvidenceSemantics(item: Record<string, unknown>): boolean {
  if (typeof item.orders_as_of !== "string" || typeof item.orders_confidence !== "string" || !httpsUrls(item.current_order_source_urls) || !httpsUrls(item.future_order_source_urls)) return false;
  const conf = item.orders_confidence.trim(); if (!conf || conf.length > 80) return false;
  return conf === "UNAVAILABLE" ? (item.orders_as_of === "" || Number.isFinite(Date.parse(item.orders_as_of))) && item.current_orders === V213_NO_CURRENT_ORDERS
    && item.future_orders_estimate === V213_NO_FUTURE_ORDER_ESTIMATE && item.current_order_source_urls.length === 0 && item.future_order_source_urls.length === 0 : Number.isFinite(Date.parse(item.orders_as_of));
}
function parseTop20ReportWithBounds(raw: unknown, exactTwenty: boolean): V213Top20Report | null {
  if (!isRecord(raw) || !hasExactKeys(raw, DOCUMENT_KEYS)) return null;
  const fp = raw.freshness_policy as { policy_id?: unknown; policy_sha256?: unknown };
  if (raw.schema_version !== 2 || raw.product_version !== "2.1.3" || raw.provider_scope !== "public_only" || raw.owner_watchlist_inherited !== false || raw.long_term_definition !== "trailing_2y_adjusted_close_cagr"
    || raw.short_term_definition !== "trailing_6m_adjusted_close_price_return" || typeof raw.generated_at !== "string" || !Number.isFinite(Date.parse(raw.generated_at)) || !isRecord(fp) || typeof fp.policy_id !== "string"
    || typeof fp.policy_sha256 !== "string" || !HEX64_RE.test(fp.policy_sha256) || typeof raw.evidence_capture_at !== "string" || !Number.isFinite(Date.parse(raw.evidence_capture_at)) || !Array.isArray(raw.display_columns)
    || raw.display_columns.length !== V213_TOP20_DISPLAY_COLUMNS.length || raw.display_columns.some((v, i) => v !== V213_TOP20_DISPLAY_COLUMNS[i]) || !Array.isArray(raw.records) || (exactTwenty ? raw.records.length !== 20 : raw.records.length < 1 || raw.records.length > 20)) return null;
  const records: V213Top20ReportRecord[] = [], seen = new Set<string>();
  for (let i = 0; i < raw.records.length; i += 1) {
    const item = raw.records[i];
    if (!isRecord(item) || !Object.keys(item).every(k => REQUIRED_RECORD_KEYS.has(k) || OPTIONAL_RECORD_KEYS.has(k)) || ![...REQUIRED_RECORD_KEYS].every(k => k in item)) return null;
    const ticker = typeof item.ticker === "string" ? item.ticker.toUpperCase() : "";
    if (item.schema_version !== 2 || item.rank !== i + 1 || !TICKER_RE.test(ticker) || ticker.includes("_") || seen.has(ticker) || !lineSafeText(item.name, 120) || !retPctOrNull(item.long_term_return_pct)
      || !retPctOrNull(item.short_term_return_pct) || !lineSafeText(item.industry, 100) || !lineSafeText(item.profit_summary, 120) || !lineSafeText(item.current_orders, 150) || !lineSafeText(item.future_orders_estimate, 170)
      || item.long_term_window !== "2y_cagr" || item.short_term_window !== "6m_price_return" || item.market_source !== "yfinance" || item.profit_source !== "sec_edgar" || !orderEvidenceSemantics(item)
      || item.numeric_total_order_estimate_prohibited !== true || item.provider_scope !== "public_only" || item.owner_watchlist_inherited !== false || typeof item.retrieved_at !== "string" || !Number.isFinite(Date.parse(item.retrieved_at))
      || typeof item.orders_state_as_of !== "string" || !Number.isFinite(Date.parse(item.orders_state_as_of)) || typeof item.evidence_class !== "string" || EVIDENCE_CLASS_POLICY_KEY[item.evidence_class] === undefined
      || item.freshness_policy_key !== EVIDENCE_CLASS_POLICY_KEY[item.evidence_class] || typeof item.test_only_admission !== "boolean" || (i > 0 && item.test_only_admission !== raw.records[0].test_only_admission)) return null;
    let twoYearPct: number | null | undefined, twoYearEv: TwoYearReturnEvidence | null | undefined;
    if ("two_year_total_return_pct" in item || "two_year_return_evidence" in item) {
      const rawPct = item.two_year_total_return_pct, rawEv = item.two_year_return_evidence; if (rawPct != null && !rawEv) return null;
      if (rawEv != null) { const evVal = validateTwoYearReturnCandidate(rawEv, ticker, typeof item.retrieved_at === "string" ? item.retrieved_at : undefined); if (!evVal.valid) return null; twoYearEv = rawEv as TwoYearReturnEvidence; if (rawPct != null) { if (!isFiniteNum(rawPct) || rawPct < -100 || Math.abs(rawPct - evVal.totalReturnPct!) > 0.05) return null; twoYearPct = rawPct; } else twoYearPct = evVal.totalReturnPct; }
      else if (rawPct === null) { twoYearPct = null; twoYearEv = null; }
    }
    seen.add(ticker); const cleaned: V213Top20ReportRecord = { ...(item as unknown as V213Top20ReportRecord), ticker };
    if (twoYearPct !== undefined) cleaned.two_year_total_return_pct = twoYearPct; if (twoYearEv !== undefined) cleaned.two_year_return_evidence = twoYearEv; records.push(cleaned);
  }
  return { ...(raw as unknown as V213Top20Report), records };
}
export const parseV213Top20Report = (raw: unknown) => parseTop20ReportWithBounds(raw, true), parseV213BoundedTop20Report = (raw: unknown) => parseTop20ReportWithBounds(raw, false);
const percent = (v: number | null) => v === null ? "N/A" : pctFmt(v / 100, 1, true);
export const v213Top20DisplayHeader = (locale: FieldLocale) => locale === "en" ? V213_TOP20_DISPLAY_COLUMNS_EN : locale === "bilingual" ? V213_TOP20_DISPLAY_COLUMNS_BILINGUAL : V213_TOP20_DISPLAY_COLUMNS;
export const v213Top20DisplayValues = (i: V213Top20ReportRecord) => [i.ticker, percent(i.long_term_return_pct), percent(i.short_term_return_pct), i.industry, i.profit_summary, i.current_orders, i.future_orders_estimate];
export const formatV213Top20Report = (report: V213Top20Report, locale: FieldLocale = "zh-TW") => [v213Top20DisplayHeader(locale).join("｜"), ...report.records.map(i => v213Top20DisplayValues(i).join("｜"))].join("\n");