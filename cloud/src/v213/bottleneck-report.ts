import type { ParsedQuery } from "../core";
import type { FieldLocale } from "./field-labels";
import { pinPublicSnapshot, type PublicSnapshotView } from "./public-snapshot";
import { HEX64_RE, inRange, isRecord, isUtcIso, lineSafe, parseJson } from "./shared-kit";
import { V213_TOP20_DISPLAY_COLUMNS, type V213Top20Env, type V213Top20Report } from "./top20-report";
export const INSUFFICIENT_EVIDENCE_MESSAGE = "系統瓶頸爆發 Top20 核心證據不足（INSUFFICIENT_EVIDENCE）；候選標的尚未取得獨立一級瓶頸與股權捕捉佐證。依政策扣留排名，不退回舊榜單、不補零至20名。 / Top20 bottleneck evidence insufficient; no legacy fallback.";
export interface V213BottleneckClaimsAudit { supported_claim_count: number; conflicted_claim_count: number; all_material_claims_supported: boolean }
export interface V213BottleneckRecord { schema_version: 1; rank: number; ticker: string; name: string; industry: string; bottleneck_role: string; system_bottleneck_explosion_score: number; dependency_score: number; scarcity_score: number; pricing_power_score: number; company_capture_score: number; long_term_return_pct?: number | null; short_term_return_pct?: number | null; profit_summary: string; current_orders: string; future_orders_estimate: string; current_order_source_urls?: string[]; future_order_source_urls?: string[]; retrieved_at: string; orders_state_as_of: string; evidence_class: string; freshness_policy_key: string; test_only_admission: true; admission_status: string; score_qualified: boolean | null; candidate_assessment_mode: string; claims_audit: V213BottleneckClaimsAudit }
export interface V213BottleneckReport { schema_version: 1; policy_id: "system-bottleneck-explosion-v1"; product_version: "2.1.3"; status: "QUALIFIED" | "INSUFFICIENT_EVIDENCE"; publication_status: "NOT_PUBLICATION_QUALIFIED" | "PUBLICATION_QUALIFIED"; live_qualification: "DEFERRED" | "ACTIVE"; generated_at: string; freshness_policy: { policy_id: string; policy_sha256: string }; evidence_capture_at: string; admitted_count: number; ranked_count: number; total_evaluated: number; records: V213BottleneckRecord[]; provider_scope: "public_only" }
const TICKER_RE = /^[A-Z0-9][A-Z0-9.-]{0,14}$/, lineSafeText = (v: unknown, max: number): v is string => lineSafe(v, max) && !v.includes("｜");
export function parseV213BottleneckReport(raw: unknown): V213BottleneckReport | null {
  if (!isRecord(raw)) return null; const fp = raw.freshness_policy as Record<string, unknown> | undefined;
  if (raw.schema_version !== 1 || raw.policy_id !== "system-bottleneck-explosion-v1" || raw.product_version !== "2.1.3" || raw.provider_scope !== "public_only" || !isUtcIso(raw.generated_at) || !isUtcIso(raw.evidence_capture_at)
    || !isRecord(fp) || typeof fp.policy_id !== "string" || typeof fp.policy_sha256 !== "string" || !HEX64_RE.test(fp.policy_sha256) || !Array.isArray(raw.records) || raw.records.length > 20
    || !["QUALIFIED", "INSUFFICIENT_EVIDENCE"].includes(String(raw.status)) || !["NOT_PUBLICATION_QUALIFIED", "PUBLICATION_QUALIFIED"].includes(String(raw.publication_status)) || !["DEFERRED", "ACTIVE"].includes(String(raw.live_qualification))) return null;
  const { admitted_count: adm, ranked_count: rnk, total_evaluated: tot } = raw;
  if (!Number.isInteger(adm) || !Number.isInteger(rnk) || !Number.isInteger(tot) || adm < 0 || rnk < 0 || tot < adm || adm < rnk || rnk > 20 || rnk !== raw.records.length) return null;
  const records: V213BottleneckRecord[] = [], seen = new Set<string>();
  for (let i = 0; i < raw.records.length; i++) {
    const r = raw.records[i]; if (!isRecord(r)) return null; const ticker = typeof r.ticker === "string" ? r.ticker.toUpperCase().trim() : ""; if (!TICKER_RE.test(ticker) || seen.has(ticker)) return null; seen.add(ticker);
    if (r.schema_version !== 1 || r.rank !== i + 1 || !lineSafeText(r.name, 120) || !lineSafeText(r.industry, 100) || !lineSafeText(r.bottleneck_role, 50)
      || !inRange(r.system_bottleneck_explosion_score, 0, 100) || !inRange(r.dependency_score, 0, 12) || !inRange(r.scarcity_score, 0, 14) || !inRange(r.pricing_power_score, 0, 12) || !inRange(r.company_capture_score, 0, 12)
      || !lineSafeText(r.profit_summary, 120) || !lineSafeText(r.current_orders, 150) || !lineSafeText(r.future_orders_estimate, 170) || !isUtcIso(r.retrieved_at) || !isUtcIso(r.orders_state_as_of)
      || typeof r.evidence_class !== "string" || typeof r.freshness_policy_key !== "string" || r.test_only_admission !== true || r.admission_status !== "ADMITTED"
      || r.score_qualified !== true || r.candidate_assessment_mode !== "RANKING_QUALIFIED" || (i > 0 && r.system_bottleneck_explosion_score > raw.records[i - 1].system_bottleneck_explosion_score)) return null;
    const a = r.claims_audit; if (!isRecord(a) || !Number.isInteger(a.supported_claim_count) || a.supported_claim_count <= 0 || typeof a.conflicted_claim_count !== "number" || a.conflicted_claim_count > 0 || a.all_material_claims_supported !== true) return null;
    records.push({ schema_version: 1, rank: r.rank, ticker, name: r.name, industry: r.industry, bottleneck_role: r.bottleneck_role,
      system_bottleneck_explosion_score: r.system_bottleneck_explosion_score, dependency_score: r.dependency_score, scarcity_score: r.scarcity_score, pricing_power_score: r.pricing_power_score, company_capture_score: r.company_capture_score,
      long_term_return_pct: typeof r.long_term_return_pct === "number" ? r.long_term_return_pct : null, short_term_return_pct: typeof r.short_term_return_pct === "number" ? r.short_term_return_pct : null,
      profit_summary: r.profit_summary, current_orders: r.current_orders, future_orders_estimate: r.future_orders_estimate,
      current_order_source_urls: Array.isArray(r.current_order_source_urls) ? r.current_order_source_urls : [], future_order_source_urls: Array.isArray(r.future_order_source_urls) ? r.future_order_source_urls : [],
      retrieved_at: r.retrieved_at, orders_state_as_of: r.orders_state_as_of, evidence_class: r.evidence_class, freshness_policy_key: r.freshness_policy_key, test_only_admission: true,
      admission_status: r.admission_status, score_qualified: true, candidate_assessment_mode: "RANKING_QUALIFIED", claims_audit: { supported_claim_count: a.supported_claim_count, conflicted_claim_count: a.conflicted_claim_count, all_material_claims_supported: true } });
  }
  return { schema_version: 1, policy_id: "system-bottleneck-explosion-v1", product_version: "2.1.3", status: raw.status, publication_status: raw.publication_status, live_qualification: raw.live_qualification, generated_at: raw.generated_at, freshness_policy: fp as { policy_id: string; policy_sha256: string }, evidence_capture_at: raw.evidence_capture_at, admitted_count: adm, ranked_count: records.length, total_evaluated: tot, records, provider_scope: "public_only" };
}
export const bottleneckReportToTop20Report = (report: V213BottleneckReport): V213Top20Report => ({
  schema_version: 2, product_version: "2.1.3", generated_at: report.generated_at, freshness_policy: report.freshness_policy, evidence_capture_at: report.evidence_capture_at,
  display_columns: [...V213_TOP20_DISPLAY_COLUMNS] as unknown as V213Top20Report["display_columns"], long_term_definition: "trailing_2y_adjusted_close_cagr", short_term_definition: "trailing_6m_adjusted_close_price_return", provider_scope: "public_only", owner_watchlist_inherited: false,
  records: report.records.map(r => ({ schema_version: 2, rank: r.rank, ticker: r.ticker, name: r.name, industry: r.industry, profit_summary: r.profit_summary, current_orders: r.current_orders, future_orders_estimate: r.future_orders_estimate,
    long_term_return_pct: r.long_term_return_pct ?? null, short_term_return_pct: r.short_term_return_pct ?? null, two_year_total_return_pct: null, two_year_return_evidence: null,
    long_term_window: "2y_cagr", short_term_window: "6m_price_return", market_source: "yfinance", profit_source: "sec_edgar", orders_as_of: r.orders_state_as_of, orders_state_as_of: r.orders_state_as_of,
    orders_confidence: r.current_orders && r.current_orders !== "未揭露（無可靠公開訂單數字）" ? "EVIDENCE_BOUND" : "UNAVAILABLE",
    current_order_source_urls: Array.isArray(r.current_order_source_urls) ? r.current_order_source_urls : [], future_order_source_urls: Array.isArray(r.future_order_source_urls) ? r.future_order_source_urls : [],
    numeric_total_order_estimate_prohibited: true, retrieved_at: r.retrieved_at, evidence_class: r.evidence_class, freshness_policy_key: r.freshness_policy_key, test_only_admission: r.test_only_admission, provider_scope: "public_only", owner_watchlist_inherited: false })),
});
export const formatV213BottleneckReport = (report: V213BottleneckReport, _locale: FieldLocale = "zh-TW") =>
  report.status === "INSUFFICIENT_EVIDENCE" || report.records.length === 0 ? INSUFFICIENT_EVIDENCE_MESSAGE
    : ["排名｜股票｜瓶頸角色｜行業別｜現在訂單｜未來預估", ...report.records.map(r => [`#${r.rank}`, r.ticker, r.bottleneck_role, r.industry, r.current_orders, r.future_orders_estimate].join("｜"))].join("\n");
export async function readV213BottleneckReport(view: PublicSnapshotView): Promise<V213BottleneckReport | null> {
  if (view.integrity !== "sealed" || view.kind !== "snapshot") return null;
  const raw = await view.text(["v213:top20-report:latest", "v213:bottleneck-report:latest"]);
  return !raw || raw.length > 2_097_152 ? null : parseV213BottleneckReport(parseJson(raw));
}
export async function v213BottleneckTop20Answer(env: V213Top20Env, query: ParsedQuery): Promise<string | null> {
  if (query.ticker || query.intent !== "ranking" || !/(?:top\s*20|前\s*20|排行|排名)/i.test(query.normalized)) return null;
  const r = await readV213BottleneckReport(await pinPublicSnapshot(env));
  return r && r.status !== "INSUFFICIENT_EVIDENCE" && r.records.length > 0 ? formatV213BottleneckReport(r, "zh-TW") : INSUFFICIENT_EVIDENCE_MESSAGE;
}