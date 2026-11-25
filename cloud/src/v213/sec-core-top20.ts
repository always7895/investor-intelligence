/**
 * B32 scratch-only SEC-first Top20 candidate presentation contract.
 * NOT wired into the v213 sealed reader, broadcast, LINE or KV.
 * Seven-field report requires daily price returns; silently coercing the
 * SEC-only candidate would be an incorrect representation.
 */
export type SecCoreCandidateRecord = {
  rank: number; ticker: string; score: number; revenue_yoy: number;
  period_end: string; filed: string; source_sha256: string; source_acquired_at: string;
  last_price: null; quote_date: null;
  price_state: "NO_QUOTE"; swedish_market_state: "PAUSED";
  excluded_factors: string[]; factor_scores: Record<string, number>;
};
export type SecCoreCandidateTop20 = {
  schema: "B32_SEC_CORE_TOP20_V1";
  qualification: "SEC_FACTS_ONLY_LOCAL_CANDIDATE_NOT_PUBLICATION_QUALIFIED";
  published: false; computed_at: string;
  price_status: "NO_QUOTE"; swedish_status: "PAUSED";
  guidance_status: "GUIDANCE_NOT_VERIFIED";
  is_full_407_card_universe: false; cohort_only: true;
  ranks: SecCoreCandidateRecord[];
};
const priceTerms = ["price_liquidity", "price_momentum", "price_valuation"];
const sha256 = /^[a-f0-9]{64}$/;
const day = /^\d{4}-\d{2}-\d{2}$/;
const ticker = /^[A-Z]{2,5}$/;
function obj(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
function date(text: unknown): number | null {
  if (typeof text !== "string" || !day.test(text)) return null;
  const parsed = Date.parse(text + "T00:00:00Z");
  return Number.isFinite(parsed) && new Date(parsed).toISOString().slice(0, 10) === text ? parsed : null;
}
function instant(text: unknown): number | null {
  if (typeof text !== "string" || !/^\d{4}-\d{2}-\d{2}T\d\d:\d\d:\d\dZ$/.test(text)) return null;
  const parsed = Date.parse(text);
  return Number.isFinite(parsed) ? parsed : null;
}
/** Candidate-only, fail-closed. Refuse v213 seven-field and injected-price payloads. */
export function parseSecCoreCandidateTop20(raw: unknown): SecCoreCandidateTop20 | null {
  if (!obj(raw) || raw.schema !== "B32_SEC_CORE_TOP20_V1" ||
      raw.qualification !== "SEC_FACTS_ONLY_LOCAL_CANDIDATE_NOT_PUBLICATION_QUALIFIED" ||
      raw.published !== false || raw.price_status !== "NO_QUOTE" ||
      raw.swedish_status !== "PAUSED" || raw.guidance_status !== "GUIDANCE_NOT_VERIFIED" ||
      raw.is_full_407_card_universe !== false || raw.cohort_only !== true ||
      !Array.isArray(raw.ranks) || raw.ranks.length !== 20) return null;
  const clock = instant(raw.computed_at);
  if (clock === null || clock > Date.now() + 120000) return null;
  const seen = new Set<string>();
  for (let i = 0; i < raw.ranks.length; ++i) {
    const row = raw.ranks[i];
    if (!obj(row) || row.rank !== i + 1 || typeof row.ticker !== "string" ||
        !ticker.test(row.ticker) || seen.has(row.ticker) ||
        typeof row.score !== "number" || !Number.isFinite(row.score) ||
        row.score < 0 || row.score > 100 ||
        typeof row.revenue_yoy !== "number" || !Number.isFinite(row.revenue_yoy) ||
        row.last_price !== null || row.quote_date !== null ||
        row.price_state !== "NO_QUOTE" || row.swedish_market_state !== "PAUSED" ||
        typeof row.source_sha256 !== "string" || !sha256.test(row.source_sha256) ||
        !obj(row.factor_scores) || !Array.isArray(row.excluded_factors) ||
        !priceTerms.every(k => (row.excluded_factors as string[]).includes(k)) ||
        priceTerms.some(k => k in (row.factor_scores as Record<string, unknown>))) return null;
    const filed = date(row.filed);
    const period = date(row.period_end);
    const acquired = instant(row.source_acquired_at);
    if (filed === null || period === null || acquired === null ||
        filed > clock || period > filed || acquired > clock + 120000 ||
        clock - filed > 540 * 86400000) return null;
    seen.add(row.ticker);
  }
  return raw as unknown as SecCoreCandidateTop20;
}
export function formatSecCoreCandidateTop20(raw: unknown, locale: "zh" | "en" = "zh"): string | null {
  const data = parseSecCoreCandidateTop20(raw);
  if (!data) return null;
  const zh = locale === "zh";
  const banner = zh
    ? "【僅供離線研究／尚未正式發布】SEC 財報候選 Top20（限本次 Nasdaq 樣本，非全市場）"
    : "[Offline research only / not published] SEC filing Top20 candidates (sampled Nasdaq cohort, not full market)";
  const note = zh
    ? "行情：NO_QUOTE（沒有已核准每日報價，所有價格因子已排除）。瑞典：PAUSED。財測：GUIDANCE_NOT_VERIFIED；申報日期不是今日股價日期。"
    : "Quotes: NO_QUOTE (no approved daily price; all price factors excluded). Sweden: PAUSED. Guidance: NOT VERIFIED. Filing dates are not current stock prices.";
  const rows = data.ranks.map(r => zh
    ? [String(r.rank) + ". " + r.ticker, "SEC 分數 " + r.score.toFixed(2), "年度營收年增 " + (r.revenue_yoy * 100).toFixed(1) + "%",
       "申報 " + r.filed, "無報價"].join("｜")
    : [String(r.rank) + ". " + r.ticker, "SEC score " + r.score.toFixed(2), "annual revenue YoY " + (r.revenue_yoy * 100).toFixed(1) + "%",
       "filed " + r.filed, "NO QUOTE"].join(" | "));
  return [banner, zh ? "計算時間：" + data.computed_at : "Calculated at: " + data.computed_at, note, ...rows].join("\n");
}
