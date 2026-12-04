import type { ParsedQuery } from "../core";
import { publicJson, type StorageEnv } from "../storage";
import { v213ReportAgeFresh } from "../v213/report-age";
import { hasExactKeys, httpsUrl, inRange, isFiniteNum, isRealDay, isRecord } from "../v213/shared-kit";
export type V21ScoringVersion = "serenity-first-v2.1.0" | "system-operationalization-v2.1.3-diversified";
export interface V21Evidence { source_id: string; tier: string; claim_type: string; title: string; url: string; as_of: string }
export type V21AschenbrennerOverlay = { domain: "A" | "B" | "C" | null; fit_score: number; included_in_serenity_score: false; attribution: string }
  | { domain: "A" | "B" | "C" | null; fit_score: number; included_in_serenity_score: false; attribution: string; status: "DISCOVERY_ONLY"; company_fact_authority: false; current_holdings_verified: false; thesis_published_at: null; scenario_adjustment: "UNAVAILABLE" };
export interface V21Top20Record {
  ticker: string; name: string; serenity_score: number; serenity_raw_score: number; risk_penalty: number; data_quality: number; rating: string; category: string;
  serenity_factors: Record<string, number>; risk_flags: string[]; aschenbrenner_overlay: V21AschenbrennerOverlay; evidence: V21Evidence[]; evidence_count: number; source_count: number;
  scoring_version: V21ScoringVersion; line_public_eligible: true; provider_scope: "public_only"; owner_watchlist_inherited: false; rank: number; generated_at: string; as_of: string;
}
const RECORD_KEYS = new Set(["ticker", "name", "serenity_score", "serenity_raw_score", "risk_penalty", "data_quality", "rating", "category", "serenity_factors", "risk_flags", "aschenbrenner_overlay", "evidence", "evidence_count", "source_count", "scoring_version", "line_public_eligible", "provider_scope", "owner_watchlist_inherited", "rank", "generated_at", "as_of"]);
const FACTOR_KEYS = new Set(["demand_wave", "chokepoint", "pricing_power", "replacement_friction", "tam_capture", "valuation_expectations", "evidence_quality"]), EVIDENCE_KEYS = new Set(["source_id", "tier", "claim_type", "title", "url", "as_of"]);
const FILING_KEYS = new Set([...EVIDENCE_KEYS, "family", "publication_date", "period_end", "accession_number", "primary", "claim_primary", "provenance_only", "can_prove_positive_serenity_factor", "retrieval_timestamp_used_as_publication_date"]);
const OVERLAY_KEYS = new Set(["domain", "fit_score", "included_in_serenity_score", "attribution"]), DISCOVERY_KEYS = new Set([...OVERLAY_KEYS, "status", "company_fact_authority", "current_holdings_verified", "thesis_published_at", "scenario_adjustment"]);
const SCORING_VERSIONS = new Set<V21ScoringVersion>(["serenity-first-v2.1.0", "system-operationalization-v2.1.3-diversified"]), validTs = (v: unknown): v is string => typeof v === "string" && v.length <= 40 && Number.isFinite(Date.parse(v));
function validFilingProvenance(item: Record<string, unknown>): boolean {
  if (!hasExactKeys(item, FILING_KEYS) || item.source_id !== "sec_edgar" || item.family !== "regulator_filing" || item.tier !== "T0"
    || item.claim_type !== "filing_publication_provenance" || item.primary !== true || item.claim_primary !== true || item.provenance_only !== true
    || item.can_prove_positive_serenity_factor !== false || item.retrieval_timestamp_used_as_publication_date !== false || !isRealDay(item.publication_date) || item.as_of !== item.publication_date
    || !(item.period_end === "" || isRealDay(item.period_end)) || (item.period_end !== "" && String(item.period_end) > item.publication_date)
    || Date.parse(item.publication_date) > Date.now() + 300_000 || typeof item.accession_number !== "string" || !/^\d{10}-\d{2}-\d{6}$/.test(item.accession_number)) return false;
  const u = httpsUrl(item.url), m = u ? /^\/Archives\/edgar\/data\/\d+\/(\d{18})\/$/.exec(u.pathname) : null;
  return Boolean(u && u.hostname === "www.sec.gov" && !u.port && !u.search && !u.hash && m?.[1] === item.accession_number.replaceAll("-", ""));
}
const validEvidence = (v: unknown): v is V21Evidence => isRecord(v) && (v.claim_type === "filing_publication_provenance" ? validFilingProvenance(v) : hasExactKeys(v, EVIDENCE_KEYS))
  && typeof v.source_id === "string" && Boolean(v.source_id) && typeof v.tier === "string" && typeof v.claim_type === "string" && typeof v.title === "string" && validTs(v.as_of) && httpsUrl(v.url) !== null;
export function parseV21Top20(raw: unknown): V21Top20Record[] | null {
  if (!Array.isArray(raw) || raw.length !== 20) return null;
  const result: V21Top20Record[] = [], seen = new Set<string>();
  for (let i = 0; i < raw.length; i++) {
    const item = raw[i]; if (!isRecord(item) || !hasExactKeys(item, RECORD_KEYS)) return null;
    const ticker = String(item.ticker ?? "").toUpperCase(); if (!/^[A-Z0-9][A-Z0-9.-]{0,14}$/.test(ticker) || ticker.includes("..") || seen.has(ticker)) return null; seen.add(ticker);
    const ver = item.scoring_version as V21ScoringVersion, div = ver === "system-operationalization-v2.1.3-diversified";
    if (item.rank !== i + 1 || !inRange(item.serenity_score, 0, 100) || !inRange(item.serenity_raw_score, 0, 100) || !isFiniteNum(item.risk_penalty) || item.risk_penalty < 0 || !inRange(item.data_quality, 0, 1)
      || typeof item.name !== "string" || typeof item.rating !== "string" || typeof item.category !== "string" || !SCORING_VERSIONS.has(ver) || item.line_public_eligible !== true || item.provider_scope !== "public_only"
      || item.owner_watchlist_inherited !== false || !validTs(item.generated_at) || !validTs(item.as_of) || !Array.isArray(item.risk_flags) || item.risk_flags.some(x => typeof x !== "string")
      || !Array.isArray(item.evidence) || item.evidence.length < (div ? 2 : 1) || item.evidence.some(x => !validEvidence(x)) || item.evidence_count !== item.evidence.length || !Number.isInteger(item.source_count) || Number(item.source_count) < (div ? 2 : 1)) return null;
    if ((div && new Set((item.evidence as V21Evidence[]).map(e => e.source_id)).size !== item.source_count) || !isRecord(item.serenity_factors) || !hasExactKeys(item.serenity_factors, FACTOR_KEYS)
      || Object.values(item.serenity_factors).some(x => !isFiniteNum(x)) || (div && (item.serenity_factors.chokepoint !== 0 || item.serenity_factors.replacement_friction !== 0))) return null;
    const ov = item.aschenbrenner_overlay; if (!isRecord(ov)) return null;
    const isOld4 = hasExactKeys(ov, OVERLAY_KEYS), isSafe9 = hasExactKeys(ov, DISCOVERY_KEYS);
    if ((!isOld4 && !isSafe9) || !["A", "B", "C", null].includes(ov.domain as string | null) || !inRange(ov.fit_score, 0, 100) || ov.included_in_serenity_score !== false || ov.attribution !== "system_operationalization_not_aschenbrenner_stock_score"
      || (isSafe9 && (ov.status !== "DISCOVERY_ONLY" || ov.company_fact_authority !== false || ov.current_holdings_verified !== false || ov.thesis_published_at !== null || ov.scenario_adjustment !== "UNAVAILABLE"))) return null;
    result.push({ ...(item as unknown as V21Top20Record), ticker });
  }
  const ordered = [...result].sort((a, b) => b.serenity_score - a.serenity_score || b.data_quality - a.data_quality || a.ticker.localeCompare(b.ticker));
  return ordered.some((x, i) => x.ticker !== result[i]?.ticker) ? null : result;
}
const scoreLabel = (i: V21Top20Record) => i.scoring_version === "system-operationalization-v2.1.3-diversified" ? "系統量化分" : "舊版系統量化分";
export function formatV21Top20(records: V21Top20Record[], title: string): string {
  const div = records.every(i => i.scoring_version === "system-operationalization-v2.1.3-diversified");
  return [title, div ? "Serenity 公開邏輯高擬真重建 + 多來源系統量化（非 Serenity 官方公式、排名或背書；非個人化投資建議）" : "舊版專案系統量化（非 Serenity 官方公式或背書；非個人化投資建議）",
    ...records.map(i => `${i.rank}. ${i.ticker}｜${scoreLabel(i)} ${i.serenity_score}/100｜品質 ${Math.round(i.data_quality * 100)}%｜${i.rating}`),
    "Aschenbrenner A/B/C 是獨立 infrastructure overlay，不計入系統量化分。", div ? "101 個來源是受審查目錄；本輪 live source federation 另外驗證實際使用家族，Yahoo/yfinance 僅為 T3 觀測。" : "來源目錄不等於本輪實際取用；未啟用來源不會冒充已取用。"].join("\n");
}
export function formatV21Top20Detail(item: V21Top20Record): string {
  const f = item.serenity_factors;
  return [`#${item.rank} ${item.ticker}｜${scoreLabel(item)} ${item.serenity_score}/100｜資料品質 ${Math.round(item.data_quality * 100)}%`, `${item.name}｜${item.category}`,
    `需求 ${f.demand_wave ?? 0}｜瓶頸 ${f.chokepoint ?? 0}｜定價 ${f.pricing_power ?? 0}｜替代摩擦 ${f.replacement_friction ?? 0}`,
    `TAM ${f.tam_capture ?? 0}｜估值 ${f.valuation_expectations ?? 0}｜證據 ${f.evidence_quality ?? 0}｜風險扣分 ${item.risk_penalty}`,
    `風險：${item.risk_flags.length ? item.risk_flags.join("、") : "無重大結構化旗標"}`, `Aschenbrenner：Domain ${item.aschenbrenner_overlay.domain ?? "N/A"}，fit ${item.aschenbrenner_overlay.fit_score}（不計入系統量化分）`,
    "公開證據：", ...item.evidence.slice(0, 5).map(e => `• ${e.title}｜${e.url}`)].join("\n");
}
const asksV21Detail = (q: ParsedQuery) => Boolean(q.ticker && /(?:為什麼|为什么|原因|證據|证据|評分|评分|score|ranking|rank|why)/i.test(q.normalized));
export async function v21Top20Answer(env: StorageEnv, query: ParsedQuery): Promise<string | null> {
  if (query.intent !== "ranking" && !asksV21Detail(query)) return null;
  const records = parseV21Top20(await publicJson<unknown>(env, ["v21:top20:latest"])); if (!records) return "目前沒有通過嚴格驗證的 v2.1 公開 Top 20。";
  if (!v213ReportAgeFresh(records.map(r => r.generated_at))) return "目前的 v2.1 公開 Top 20 已超過報告有效時間，等待下一次更新。";
  if (query.ticker) { const item = records.find(r => r.ticker === query.ticker); return item ? formatV21Top20Detail(item) : `目前 Top 20 中沒有 ${query.ticker}。`; }
  return formatV21Top20(records, "Investor Intelligence v2.1 公開 Top 20");
}