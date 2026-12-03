/**
 * v3.4.5 (T02): Seal-time pre-joined Top20 and company card view-model reader and renderer.
 * Eliminates Worker-side JSON parsing and array joins over the raw SEC report and option shards
 * by reading the sealed lazy view models (`v213:vm:top20:v1`, `v213:vm:company:v1[:s1..s4]`)
 * cryptographically bound to `v213:top20-report:latest` via `report_sha256`.
 * Any missing, stale or digest-mismatched view model fails closed (returns null) so the caller
 * falls back cleanly to the live report builders.
 */
import { assertLineMessages, type LineOutboundMessage } from "../line-messages";
import { hasSealedManifestObject, type PublicSnapshotView } from "./public-snapshot";
import {
  LINE_THEME as T, chip, detailsButton, disclosureLine, divider, footnote, headerStyle, pill,
  kpiTile, labelValue, menuAction, noticeBanner, packCarousels, railTitle, sectionHead, shortAltText, uiBox, uiText,
} from "./line-theme";
import { dataTimeText } from "./report-age";
import type { V342UniverseState } from "./v342-sec-growth";
import { badgeText, cleanBadges, cleanDeep, deepLines, type V349Deep } from "./v349-deep";
import { scoreLines, top20ScoreLine, validCardScore, validTop20Score, type CardScore, type Top20Score } from "./v350-scorecard";
import { buildCompanyUxMessages, buildTop20UxMessages, type UxContext } from "./v352-ux";
import { cleanU4, validPe, type PeerEst, type U4 } from "./v358-u4";
import { cleanCardMx, cleanRowMx, factYoyText, metricLines, ppText, top20Pills, top20RowLines, top20Title, validRevFact, type RevFact, type Top20RowInput, type V351CardMetrics, type V351RowMetrics } from "./v351-metrics";

export const VM_TOP20_KEY = "v213:vm:top20:v1";
export const VM_COMPANY_KEY = "v213:vm:company:v1";
export const VM_COMPANY_SHARD_KEYS = [
  "v213:vm:company:v1",
  "v213:vm:company:v1:s1",
  "v213:vm:company:v1:s2",
  "v213:vm:company:v1:s3",
  "v213:vm:company:v1:s4",
] as const;

/** v3.5.8 O3: `route` of a hash-routed split; the card of a symbol is in shard companyShardOf(symbol, shard_count) and nowhere else. */
export const VM_COMPANY_ROUTE = "fnv1a32";
/** FNV-1a 32 bit over the UTF-8 bytes of the uppercase symbol: the same function as scripts/v345_view_models.py company_shard_of. */
export function companyShardOf(symbol: string, shardCount: number): number {
  let h = 0x811c9dc5;
  for (const b of new TextEncoder().encode(symbol.toUpperCase())) { h ^= b; h = Math.imul(h, 0x01000193) >>> 0; }
  return (h >>> 16) % shardCount;   // the high half: the low bit of FNV-1a is only the parity of the input bytes
}

/** v3.5.1 (M2): the sourced deep blocks of every card as their own sealed blob; absent on older seals, whose cards carry `dc` inline (both are read). */
export const VM_COMPANY_DEEP_KEY = "v213:vm:company-deep:v1";
export const VM_TOP20_SCHEMA = "V345_TOP20_VIEW_MODEL_V1";
export const VM_COMPANY_SCHEMA = "V345_COMPANY_VIEW_MODEL_V1";
export const VM_COMPANY_DEEP_SCHEMA = "V351_COMPANY_DEEP_VIEW_MODEL_V1";

const SHA = /^[0-9a-f]{64}$/;
const TICKER = /^[A-Z0-9][A-Z0-9.-]{0,14}$/;
const DAY = /^\d{4}-\d{2}-\d{2}$/;
const UTC = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/;
const OPTION_SHARD_SET = new Set([
  "v213:options:v2", "v213:options:v2:s1", "v213:options:v2:s2", "v213:options:v2:s3", "v213:options:v2:s4",
]);
const STATES = new Set<V342UniverseState>([
  "SEC_10K_TWO_YEAR_BOUND",
  "SEC_IDENTITY_NO_BOUND_ANNUAL_FACTS",
  "SEC_US_LISTING_IDENTITY_UNVERIFIED",
]);
const MAX_AGE_MS = 14 * 3600 * 1000;
const DEEP_MAX_AGE_MS = 48 * 3600 * 1000;   // the deep blob is stamped with a day (as_of), so its own limit is wider than the core's 14 h
const DISCLOSURE = ["價格／股價報酬／市值：無報價（沒有已核准來源）", "不提供價格預測", "公開研究，非投資建議"];
const ENCODER = new TextEncoder();

export interface V345Top20ViewModelRow {
  rank: number;
  ticker: string;
  score: number;
  original_layer: string;
  revenue_yoy: number;
  net_income_margin: number | null;
  annual_revenue_usd: number;
  prior_annual_revenue_usd: number;
  filed: string;
  period_end: string;
  price_state: "NO_QUOTE";
  has_option_card: boolean;
  option_shard: string | null;
  name_zh: [string, string] | null;
  /** v3.4.6 (2c): one-line estimate of the row ([level, ccy, 12M] / [variant, base 12M %]; null = no estimate); absent on v3.4.5 seals. */
  est?: Top20Estimate;
  /** v3.4.8 (8a): sealed T05 daily-close quote, or the named reason there is none; both absent on v3.4.7 seals (NO_QUOTE as before). */
  q?: V345Quote;
  nq?: string;
  /** v3.4.9 (13): markers of the sourced lines the company card has ("13F", "ATM", "MA", "ORD"); absent on v3.4.8 seals. */
  bd?: Array<"13F" | "ATM" | "MA" | "ORD">;
  /** v3.5.1 (M4): ROIC, debt ratio, FCF margin, 2Y annualised price return and prepayment coverage as a value or a named reason; absent on v3.5.0.x seals. */
  mx?: V351RowMetrics;
}

/** price (local currency), currency, quote date, market cap in USD, 6M and 1Y return in percent (T05 daily closes, never real time). */
export interface V345Quote { p: number; c: string; d: string; mc?: number; r6?: number; r1?: number; on?: string; ms?: "Y" }

export interface Top20Estimate {
  rev: [number, string, number] | null; ord: [number, string, number] | null; px: ["QUOTED" | "無報價情境", number] | null;
  /** v3.5.2: the revenue ladder's own g12 (percent), the figure the company card shows. A key of its own, NOT a fourth element of `rev`: the v3.5.1 reader drops a row estimate whose `rev`
   * is not exactly three elements, but ignores a key it does not know (tests/v352-old-worker-contract). Absent on an older seal. */
  rg?: number;
  /** v3.5.4: the 12M model return is withdrawn, so `px` is always null on a new seal (an older seal may still carry a figure; no renderer reads it) and the v3.5.3 band pair (pb, ph) is gone.
   * Additive keys (old readers ignore them): `fy` = the reported revenue YoY when the revenue estimate is withheld as capped or cyclical, `pp` = the P/S percentile (0-100) within the name's own two years. */
  fy?: RevFact; pp?: number;
  /** v3.5.7 (additive, older readers ignore them): pw = the weeks behind pp, pg = the 股價成長預估 12M, pt = the 成長潛力 from the pool (revenue YoY percentile and trend), oc = 1 when the order estimate ran on the capped growth. */
  pw?: number; pg?: PxGrowth; ph?: PxHold; pt?: [string, string]; oc?: 1 | 2 | 3;
  /** v3.5.8: 1 when pp is the percentile of the price itself (P/S history too short to rebuild). */
  pk?: 1;
}
/** v3.5.7 N3: [method "A" (P/S historical percentile band) | "B" (revenue growth x a constant P/S), base %, low %, high %]; low and high are null when the band is undefined. Percent only, never a target price. */
export type PxGrowth = ["A" | "B", number, number | null, number | null] | ["A" | "B", number, number, number, "V"] | ["B", number, number, number, "V"];
export const validPxGrowth = (v: unknown): v is PxGrowth => Array.isArray(v) && (v.length === 4 || (v.length === 5 && v[4] === "V")) && (v[0] === "A" || v[0] === "B") && isFiniteNum(v[1]) && v[1] > -100 && v[1] < 100_000
  && [v[2], v[3]].every(x => x === null || (isFiniteNum(x) && x > -100 && x < 100_000)) && (v[2] === null) === (v[3] === null) && (v[2] === null || (v[2] <= v[1] && v[1] <= (v[3] as number)));
/** fix round 3: a held name's price growth rests on its clamped growth: [hold, that growth in percent]. */
export type PxHold = ["CAP" | "INV" | "MEM", number];
export const validPxHold = (v: unknown): v is PxHold => Array.isArray(v) && v.length === 2 && (v[0] === "CAP" || v[0] === "INV" || v[0] === "MEM") && isFiniteNum(v[1]) && v[1] > -100 && v[1] < 100_000;
const validPot = (v: unknown): v is [string, string] => Array.isArray(v) && v.length === 2 && ["高", "中", "低"].includes(v[0] as string) && ["加速", "持平", "減速", "單期"].includes(v[1] as string);

/** v3.5.2 (B4): the r5 receipt's Top20 display block: the rule set's out-of-sample annualised return [pct, periods] and the potential [level, trend] per name. Absent until the receipt exists. */
export interface V352R5 { oos?: [number, number]; pot?: Record<string, [string, string]> }

/** Global Serenity Top20 compact additive summary sealed inside v213:vm:top20:v1 (zero extra KV blobs; older Workers ignore it). */
export type V380GlobalTop20Row = [number, string, string, number | null, string, string, string | null, string];
export interface V380GlobalTop20 {
  v: 1;
  asof: string;
  cov: [number, number, number, number, number];
  mkts: Record<string, number>;
  rows: V380GlobalTop20Row[];
}

/** v3.4.8 (5b): T11b quarterly rotation, [ticker, rank, move, reason] of the all-SEC Top20 and [id, name, rank, move, reason] of the BLS industries;
 * `label` (the SEC-score proxy note) is set until the anchor audit passes. Absent on v3.4.7 seals. */
export interface V345Rotation {
  v: 1; q: string; label: string | null;
  co: Array<[string, number, string, string]>; ind: Array<[string, string, number, string, string]>;
}

export interface V345Top20ViewModel {
  schema: typeof VM_TOP20_SCHEMA;
  generated_at: string;
  report_sha256: string;
  price_state: "NO_QUOTE";
  coverage: {
    frozen_industry_layer_count: number;
    screened_symbol_count: number;
    sec_listing_identity_count: number;
    annual_two_period_sec_bound_count: number;
    latest_annual_filed_at: string;
    latest_annual_period_end: string;
    sec_identity_retrieved_at: string;
    sec_annual_retrieved_at: string;
  };
  rows: V345Top20ViewModelRow[];
  rot?: V345Rotation;
  /** v3.5.0 (T16): estimate scorecard summary; absent on v3.4.9 seals. */
  sc?: Top20Score;
  /** v3.5.2 (B4): see V352R5; absent until the r5 receipt exists. */
  r5?: V352R5;
  /** Global Serenity dynamic Top20 summary (additive, absent on older seals). */
  gt20?: V380GlobalTop20;
}

export interface V345CompanyCardViewModel {
  ticker: string;
  state: V342UniverseState;
  price_state: "NO_QUOTE";
  has_option_card: boolean;
  option_shard: string | null;
  name_zh: [string, string] | null;
  rank: number | null;
  score: number | null;
  original_layer: string | null;
  annual_revenue_usd: number | null;
  prior_annual_revenue_usd: number | null;
  q?: V345Quote;
  nq?: string;
  exchange?: string;
  revenue_yoy?: number;
  net_income_margin?: number | null;
  filed?: string;
  period_end?: string;
  /** v3.4.6 (2b): estimates (never observed values) with method label, as_of, backtested band and n/N; absent on v3.4.5 seals. */
  estimate_ladders?: EstimateLadders;
  /** v3.4.9 (T12): sourced deep block (layer, 13F, public events, corporate action, M&A filings, ATM, order news); absent on v3.4.8 seals. */
  dc?: V349Deep;
  /** v3.5.1 (M1/M5): metrics with period end and filing, or a named reason each; absent on v3.5.0.x seals. */
  mx?: V351CardMetrics;
  /** v3.5.8 U4: substitute numbers (each with its method kind) for the fields the card has no real figure for; absent on older seals. */
  u4?: U4;
}

export interface EstimateBand { pct: number | null; n: number; scope: string | null; h: string; why?: string }
export interface EstimatePart {
  /** v3.5.4: a withheld revenue estimate (lv null) may carry the reported YoY as a fact. */
  fy?: RevFact;
  lv: number | null; reason?: string; label?: string; ccy?: string; m12?: number; m6?: number; g12?: number; m6_note?: string | null;
  as_of?: string; band?: EstimateBand;
  /** v3.5.7 N4: an order estimate (L5) that ran on the clamped growth of a capped name. */
  cap?: boolean; hd?: "CAP" | "INV" | "MEM";
}
export interface EstimatePrice {
  v: "QUOTED" | "無報價情境" | null; reason?: string; label?: string; as_of?: string; band?: EstimateBand; why?: string | null;
  h6?: [number, number, number]; h12?: [number, number, number]; ps?: number | null; adr?: number | null; sr?: number; sr_ok?: boolean;
}
export interface EstimateLadders {
  schema: "estimate-ladders-v1"; as_of: string; rev: EstimatePart; ord: EstimatePart; px: EstimatePrice;
  cov: { rev: [number, number]; ord: [number, number]; px: [number, number] };
  /** v3.5.4: [P/S percentile within the name's own two years (0-100), weekly samples]; absent without a quote or a long enough history. */
  pp?: [number, number];
  /** v3.5.7: the 股價成長預估 12M (see PxGrowth) and the 成長潛力 [level, trend] from the pool. */
  pg?: PxGrowth; ph?: PxHold; pot?: [string, string];
  /** v3.5.8: pk = 1 when pp is the percentile of the price itself (no P/S history to rebuild); pe = the peer-growth estimate of a name with no growth estimate of its own (U9). */
  pk?: 1; pe?: PeerEst;
  /** v3.5.0 (T16): scored past estimates of this name; absent on v3.4.9 seals. */
  sc?: CardScore;
}

export interface V345CompanyViewModelShard {
  schema: typeof VM_COMPANY_SCHEMA;
  generated_at: string;
  report_sha256: string;
  price_state: "NO_QUOTE";
  sec_annual_retrieved_at: string;
  shard_index: number;
  shard_count: number;
  route?: string;
  cards: Record<string, V345CompanyCardViewModel>;
  evicted?: Record<string, V345EvictedRow>;
  lk?: unknown;
}

/** v3.5.9: a name that left the dynamic pool. One small row, never a card: `ev` is the day it left, `rk` and `v` its last sealed rank and SEC indicator value, `n` its name. */
export interface V345EvictedRow { ev: string; rk?: number | null; v?: number | null; n?: string }
export const EVICTED_KEEP_DAYS = 14;

const isObj = (v: unknown): v is Record<string, unknown> => !!v && typeof v === "object" && !Array.isArray(v);
const isFiniteNum = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);
const isDay = (v: unknown): v is string => {
  if (typeof v !== "string" || !DAY.test(v)) return false;
  const ms = Date.parse(v + "T00:00:00Z");
  return Number.isFinite(ms) && new Date(ms).toISOString().slice(0, 10) === v;
};
const isUtc = (v: unknown): v is string => {
  if (typeof v !== "string" || !UTC.test(v)) return false;
  const ms = Date.parse(v);
  return Number.isFinite(ms) && new Date(ms).toISOString().slice(0, 19) + "Z" === v;
};
const isValidZh = (v: unknown): v is [string, string] | null =>
  v === null || (Array.isArray(v) && v.length === 2 && typeof v[0] === "string" && typeof v[1] === "string"
    && v[0].length > 0 && v[0].length <= 40 && v[1].length > 0 && v[1].length <= 24);
const isOptionShard = (v: unknown): v is string | null =>
  v === null || (typeof v === "string" && OPTION_SHARD_SET.has(v));
const MOVE = /^(?:NEW|=|[+-]\d{1,3})$/;
const txt = (v: unknown, max: number) => typeof v === "string" && v.length > 0 && v.length <= max;
const validRotation = (r: unknown): r is V345Rotation => isObj(r) && r.v === 1 && typeof r.q === "string" && /^\d{4}Q[1-4]$/.test(r.q)
  && (r.label === null || txt(r.label, 40))
  && Array.isArray(r.co) && r.co.length <= 20 && r.co.every(e => Array.isArray(e) && e.length === 4 && typeof e[0] === "string" && TICKER.test(e[0])
    && Number.isSafeInteger(e[1]) && e[1] >= 1 && e[1] <= 20 && typeof e[2] === "string" && MOVE.test(e[2]) && txt(e[3], 40))
  && Array.isArray(r.ind) && r.ind.length <= 10 && r.ind.every(e => Array.isArray(e) && e.length === 5 && txt(e[0], 40) && txt(e[1], 40)
    && Number.isSafeInteger(e[2]) && e[2] >= 1 && e[2] <= 10 && typeof e[3] === "string" && MOVE.test(e[3]) && txt(e[4], 40));
const validGlobalTop20 = (g: unknown): g is V380GlobalTop20 => isObj(g) && g.v === 1 && isDay(g.asof)
  && Array.isArray(g.cov) && g.cov.length === 5 && g.cov.every(n => Number.isSafeInteger(n) && (n as number) >= 0)
  && isObj(g.mkts) && Object.entries(g.mkts).every(([k, v]) => /^[A-Z]{2,8}$/.test(k) && Number.isSafeInteger(v) && (v as number) >= 1 && (v as number) <= 20)
  && Array.isArray(g.rows) && g.rows.length >= 1 && g.rows.length <= 20 && g.rows.every(r =>
    Array.isArray(r) && r.length === 8
    && Number.isSafeInteger(r[0]) && (r[0] as number) >= 1 && (r[0] as number) <= 20
    && typeof r[1] === "string" && TICKER.test(r[1])
    && typeof r[2] === "string" && /^[A-Z]{2,8}$/.test(r[2])
    && (r[3] === null || (isFiniteNum(r[3]) && Math.abs(r[3]) < 10_000))
    && txt(r[4], 24) && txt(r[5], 24)
    && (r[6] === null || txt(r[6], 32))
    && typeof r[7] === "string" && r[7].length <= 24);
const isPct = (v: unknown) => v === undefined || (isFiniteNum(v) && v > -100 && v < 100_000);
const validQuote = (q: unknown): q is V345Quote => isObj(q) && isFiniteNum(q.p) && q.p > 0 && typeof q.c === "string" && /^[A-Z]{3}$/.test(q.c)
  && isDay(q.d) && (q.mc === undefined || (isFiniteNum(q.mc) && q.mc > 0)) && isPct(q.r6) && isPct(q.r1) && (q.on === undefined || (typeof q.on === "string" && q.on.length <= 60)) && (q.ms === undefined || q.ms === "Y");
/** A bad quote is dropped, never fatal: the sealed SEC facts stay readable and the row shows NO_QUOTE. */
function cleanQuote(x: { q?: unknown; nq?: unknown }): void {
  if (x.q !== undefined && !validQuote(x.q)) delete x.q;
  if (x.nq !== undefined && (typeof x.nq !== "string" || x.nq.length === 0 || x.nq.length > 40 || x.q !== undefined)) delete x.nq;
}

export async function sha256Hex(raw: string): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", ENCODER.encode(raw));
  return Array.from(new Uint8Array(digest), b => b.toString(16).padStart(2, "0")).join("");
}

function isFreshUtc(stamp: string, nowMs: number): boolean {
  const ms = Date.parse(stamp);
  return Number.isFinite(ms) && ms <= nowMs + 300_000 && ms >= nowMs - MAX_AGE_MS;
}

export function parseV345Top20ViewModel(
  input: unknown,
  expectedReportSha256: string,
  nowMs: number = Date.now(),
): V345Top20ViewModel | null {
  if (
    !isObj(input)
    || input.schema !== VM_TOP20_SCHEMA
    || !isUtc(input.generated_at)
    || !isFreshUtc(input.generated_at, nowMs)
    || typeof input.report_sha256 !== "string"
    || !SHA.test(input.report_sha256)
    || input.report_sha256 !== expectedReportSha256
    || input.price_state !== "NO_QUOTE"
    || !isObj(input.coverage)
    || !Array.isArray(input.rows)
    || input.rows.length !== 20
  ) return null;

  const cov = input.coverage;
  if (
    !isFiniteNum(cov.frozen_industry_layer_count)
    || !isFiniteNum(cov.screened_symbol_count)
    || !isFiniteNum(cov.sec_listing_identity_count)
    || !isFiniteNum(cov.annual_two_period_sec_bound_count)
    || !isDay(cov.latest_annual_filed_at)
    || !isDay(cov.latest_annual_period_end)
    || !isUtc(cov.sec_identity_retrieved_at)
    || !isUtc(cov.sec_annual_retrieved_at)
  ) return null;

  const seen = new Set<string>();
  for (let i = 0; i < 20; i++) {
    const row = input.rows[i];
    if (
      !isObj(row)
      || row.rank !== i + 1
      || typeof row.ticker !== "string"
      || !TICKER.test(row.ticker)
      || seen.has(row.ticker)
      || !isFiniteNum(row.score) || row.score < 0 || row.score > 100
      || typeof row.original_layer !== "string" || !row.original_layer
      || !isFiniteNum(row.revenue_yoy)
      || !(row.net_income_margin === null || isFiniteNum(row.net_income_margin))
      || !isFiniteNum(row.annual_revenue_usd) || row.annual_revenue_usd <= 0
      || !isFiniteNum(row.prior_annual_revenue_usd) || row.prior_annual_revenue_usd <= 0
      || !isDay(row.filed)
      || !isDay(row.period_end)
      || row.price_state !== "NO_QUOTE"
      || typeof row.has_option_card !== "boolean"
      || !isOptionShard(row.option_shard)
      || (row.has_option_card !== (row.option_shard !== null))
      || !isValidZh(row.name_zh)
    ) return null;
    // an invalid estimate is dropped, never fatal: the sealed SEC row stays readable
    if (row.est !== undefined && !validTop20Est(row.est)) delete row.est;
    else if (isObj(row.est) && row.est.rg !== undefined && !(isFiniteNum(row.est.rg) && Math.abs(row.est.rg) < 100_000)) delete row.est.rg;   // a bad growth costs only itself
    if (isObj(row.est)) {   // a bad fact costs only itself
      if (row.est.fy !== undefined && !validRevFact(row.est.fy)) delete row.est.fy;
      if (row.est.pp !== undefined && !(isFiniteNum(row.est.pp) && row.est.pp >= 0 && row.est.pp <= 100)) delete row.est.pp;
      if (row.est.pw !== undefined && !(Number.isSafeInteger(row.est.pw) && (row.est.pw as number) >= 1 && (row.est.pw as number) <= 1000)) delete row.est.pw;
      if (row.est.pg !== undefined && !validPxGrowth(row.est.pg)) delete row.est.pg;
      if (row.est.pt !== undefined && !validPot(row.est.pt)) delete row.est.pt;
      if (row.est.ph !== undefined && !(validPxHold(row.est.ph) && row.est.pg !== undefined)) delete row.est.ph;
      if (row.est.oc !== undefined && row.est.oc !== 1 && row.est.oc !== 2 && row.est.oc !== 3) delete row.est.oc;
    }
    cleanQuote(row);
    cleanBadges(row);
    cleanRowMx(row);
    seen.add(row.ticker);
  }
  // an invalid rotation block is dropped, never fatal
  if (input.rot !== undefined && !validRotation(input.rot)) delete input.rot;
  if (input.sc !== undefined && !validTop20Score(input.sc)) delete input.sc;
  if (input.r5 !== undefined && !cleanR5(input)) delete input.r5;
  if (input.gt20 !== undefined && !validGlobalTop20(input.gt20)) delete input.gt20;
  return input as unknown as V345Top20ViewModel;
}

const validAmt = (t: unknown) => t === null || (Array.isArray(t) && t.length === 3 && Number.isSafeInteger(t[0]) && t[0] >= 1 && t[0] <= 5
  && typeof t[1] === "string" && /^[A-Z]{3}$/.test(t[1]) && isFiniteNum(t[2]) && t[2] > 0);
const LEVELS = ["高", "中", "低"], TRENDS = ["加速", "持平", "減速"];
/** Keeps the valid halves of the r5 block (oos, pot), drops the invalid ones; false = nothing valid is left. */
function cleanR5(holder: { r5?: unknown }): boolean {
  const r = holder.r5;
  if (!isObj(r)) return false;
  const oos = r.oos, pot = r.pot;
  if (!(Array.isArray(oos) && oos.length === 2 && isFiniteNum(oos[0]) && Math.abs(oos[0]) < 10_000 && Number.isSafeInteger(oos[1]) && oos[1] >= 1 && oos[1] <= 10_000)) delete r.oos;
  if (isObj(pot)) {
    for (const [t, v] of Object.entries(pot)) if (!TICKER.test(t) || !(Array.isArray(v) && v.length === 2 && LEVELS.includes(v[0] as string) && TRENDS.includes(v[1] as string))) delete pot[t];
    if (Object.keys(pot).length === 0 || Object.keys(pot).length > 40) delete r.pot;
  } else delete r.pot;
  for (const k of Object.keys(r)) if (k !== "oos" && k !== "pot") delete r[k];
  return r.oos !== undefined || r.pot !== undefined;
}
const validTop20Est = (e: unknown) => isObj(e) && validAmt(e.rev) && validAmt(e.ord)
  && (e.px === null || (Array.isArray(e.px) && e.px.length === 2 && (e.px[0] === "QUOTED" || e.px[0] === "無報價情境") && isFiniteNum(e.px[1]) && e.px[1] > -100 && e.px[1] < 100_000));

export function parseV345CompanyViewModel(
  input: unknown,
  expectedReportSha256: string,
  nowMs: number = Date.now(),
): V345CompanyViewModelShard | null {
  if (
    !isObj(input)
    || input.schema !== VM_COMPANY_SCHEMA
    || !isUtc(input.generated_at)
    || !isFreshUtc(input.generated_at, nowMs)
    || typeof input.report_sha256 !== "string"
    || !SHA.test(input.report_sha256)
    || input.report_sha256 !== expectedReportSha256
    || input.price_state !== "NO_QUOTE"
    || !isUtc(input.sec_annual_retrieved_at)
    || !Number.isSafeInteger(input.shard_index) || (input.shard_index as number) < 0
    || !Number.isSafeInteger(input.shard_count) || (input.shard_count as number) < 1
    || (input.shard_index as number) >= (input.shard_count as number)
    || !isObj(input.cards)
  ) return null;

  const validCards = (cards: Record<string, unknown>): boolean => {
  for (const [key, card] of Object.entries(cards)) {
    if (
      !TICKER.test(key)
      || !isObj(card)
      || card.ticker !== key
      || !STATES.has(card.state as V342UniverseState)
      || card.price_state !== "NO_QUOTE"
      || typeof card.has_option_card !== "boolean"
      || !isOptionShard(card.option_shard)
      || (card.has_option_card !== (card.option_shard !== null))
      || !isValidZh(card.name_zh)
      || !(card.rank === null || (Number.isSafeInteger(card.rank) && (card.rank as number) >= 1 && (card.rank as number) <= 20))
      || !(card.score === null || (isFiniteNum(card.score) && card.score >= 0 && card.score <= 100))
      || !(card.original_layer === null || (typeof card.original_layer === "string" && card.original_layer.length > 0))
      || !(card.annual_revenue_usd === null || (isFiniteNum(card.annual_revenue_usd) && card.annual_revenue_usd > 0))
      || !(card.prior_annual_revenue_usd === null || (isFiniteNum(card.prior_annual_revenue_usd) && card.prior_annual_revenue_usd > 0))
    ) return false;
    // an invalid estimate block is dropped, never fatal: the sealed SEC facts stay readable
    if (card.estimate_ladders !== undefined && parseEstimateLadders(card.estimate_ladders) === null) delete card.estimate_ladders;
    cleanQuote(card);
    cleanDeep(card);
    cleanCardMx(card);
    cleanU4(card);
    if (card.state === "SEC_10K_TWO_YEAR_BOUND") {
      if (
        !isFiniteNum(card.revenue_yoy)
        || !(card.net_income_margin === null || isFiniteNum(card.net_income_margin))
        || !isDay(card.filed)
        || !isDay(card.period_end)
      ) return false;
    }
  }
  return true;
  };
  if (!validCards(input.cards)) return null;
  // v3.5.9: `evicted` holds small rows of the names that left the pool; a malformed row is dropped (it only loses its own answer), a non-object container rejects the shard
  if (input.evicted !== undefined) {
    if (!isObj(input.evicted)) return null;
    for (const [sym, row] of Object.entries(input.evicted)) {
      const ok = isObj(row) && isDay(row.ev) && (row.rk == null || isFiniteNum(row.rk)) && (row.v == null || isFiniteNum(row.v)) && (row.n === undefined || typeof row.n === "string");
      if (!ok) delete (input.evicted as Record<string, unknown>)[sym];
    }
  }
  return input as unknown as V345CompanyViewModelShard;
}

/** v3.5.1 (M2): one deep blob judged on its own: its schema id and its own as_of day, never the core's digest or clock. null = skip it (the core card is unaffected). */
export function parseV351CompanyDeep(input: unknown, nowMs: number = Date.now()): Record<string, V349Deep> | null {
  if (!isObj(input) || input.schema !== VM_COMPANY_DEEP_SCHEMA || !isDay(input.as_of) || !isObj(input.cards)) return null;
  const ms = Date.parse(input.as_of + "T00:00:00Z");
  if (ms > nowMs + 86_400_000 || ms < nowMs - DEEP_MAX_AGE_MS) return null;
  const out: Record<string, V349Deep> = {};
  for (const [ticker, dc] of Object.entries(input.cards)) {
    const holder: { dc?: unknown } = { dc };
    if (TICKER.test(ticker)) cleanDeep(holder);
    if (holder.dc !== undefined) out[ticker] = holder.dc as V349Deep;
  }
  return out;
}

/** One name's deep block from the company-deep blob, judged by the same envelope rules and the same per-key validator as parseV351CompanyDeep but without touching the other names (Neon R1 F7). */
export function parseV351CompanyDeepFor(input: unknown, ticker: string, nowMs: number = Date.now()): V349Deep | null {
  if (!isObj(input) || input.schema !== VM_COMPANY_DEEP_SCHEMA || !isDay(input.as_of) || !isObj(input.cards) || !TICKER.test(ticker)) return null;
  const ms = Date.parse(input.as_of + "T00:00:00Z");
  if (ms > nowMs + 86_400_000 || ms < nowMs - DEEP_MAX_AGE_MS) return null;
  const holder: { dc?: unknown } = { dc: input.cards[ticker] };
  cleanDeep(holder);
  return (holder.dc as V349Deep | undefined) ?? null;
}

const ORDER_FLOOR_LABEL = "預收款/合約負債(不是訂單)";
const ORDER_FLOOR_LABEL_V348 = "合約負債下限(非完整訂單)";   // a v3.4.8 seal still carries this L4 wording
const ORDER_DEMAND_LABEL = "營收推估需求量(非已簽約訂單)";
const isBand = (b: unknown): b is EstimateBand => isObj(b) && (b.pct === null || isFiniteNum(b.pct)) && Number.isSafeInteger(b.n)
  && (b.scope === null || typeof b.scope === "string") && typeof b.h === "string";
const isTriple = (t: unknown): t is [number, number, number] =>
  Array.isArray(t) && t.length === 3 && t.every(x => isFiniteNum(x) && x > -100 && x < 100_000) && t[0] <= t[1] && t[1] <= t[2];
const isPair = (c: unknown) => Array.isArray(c) && c.length === 2 && Number.isSafeInteger(c[0]) && Number.isSafeInteger(c[1]) && c[0] <= c[1];

function validPart(p: unknown, order: boolean): p is EstimatePart {
  if (!isObj(p)) return false;
  if (p.lv === null) return typeof p.reason === "string" && p.reason.length > 0 && p.reason.length <= 60 && p.m12 === undefined;
  if (!Number.isSafeInteger(p.lv) || (p.lv as number) < 1 || (p.lv as number) > 5) return false;
  const label = p.label;
  if (typeof label !== "string" || label.length === 0 || label.length > 40) return false;
  // L4/L5 order labels carry 訂單 only inside the mandated negation; revenue labels never carry it
  if (!order && label.includes("訂單")) return false;
  if (order && p.lv === 4 && label !== ORDER_FLOOR_LABEL && label !== ORDER_FLOOR_LABEL_V348) return false;
  if (order && p.lv === 5 && label !== ORDER_DEMAND_LABEL) return false;
  return typeof p.ccy === "string" && /^[A-Z]{3}$/.test(p.ccy) && isFiniteNum(p.m12) && p.m12 > 0 && isFiniteNum(p.m6) && p.m6 > 0
    && (order || isFiniteNum(p.g12)) && isDay(p.as_of) && isBand(p.band);
}

/** Validates one sealed `estimate_ladders` block; null = refuse (the card then renders without it). Text must never carry a $ price target. */
export function parseEstimateLadders(b: unknown): EstimateLadders | null {
  if (!isObj(b) || b.schema !== "estimate-ladders-v1" || !isDay(b.as_of) || !isObj(b.cov)
    || !isPair(b.cov.rev) || !isPair(b.cov.ord) || !isPair(b.cov.px)
    || !validPart(b.rev, false) || !validPart(b.ord, true) || !isObj(b.px)) return null;
  const px = b.px;
  if (px.v === null) { if (typeof px.reason !== "string" || px.reason.length === 0 || px.reason.length > 60) return null; }
  else if ((px.v !== "QUOTED" && px.v !== "無報價情境") || !isTriple(px.h6) || !isTriple(px.h12) || typeof px.label !== "string"
    || !isDay(px.as_of) || !isBand(px.band)) return null;
  if (b.sc !== undefined && !validCardScore(b.sc)) delete b.sc;   // an invalid scorecard is dropped on its own
  if (isObj(b.rev) && b.rev.fy !== undefined && !validRevFact(b.rev.fy)) delete b.rev.fy;
  if (b.pg !== undefined && !validPxGrowth(b.pg)) delete b.pg;
  if (b.pot !== undefined && !validPot(b.pot)) delete b.pot;
  if (b.pk !== undefined && b.pk !== 1) delete b.pk;
  if (b.pe !== undefined && !validPe(b.pe)) delete b.pe;
  if (b.ph !== undefined && !(validPxHold(b.ph) && b.pg !== undefined)) delete b.ph;
  if (isObj(b.ord) && b.ord.cap !== undefined && b.ord.cap !== true) delete b.ord.cap;
  if (isObj(b.ord) && b.ord.hd !== undefined && b.ord.hd !== "CAP" && b.ord.hd !== "INV" && b.ord.hd !== "MEM") delete b.ord.hd;
  if (b.pp !== undefined && !(Array.isArray(b.pp) && b.pp.length === 2 && isFiniteNum(b.pp[0]) && b.pp[0] >= 0 && b.pp[0] <= 100 && Number.isSafeInteger(b.pp[1]) && b.pp[1] >= 1)) delete b.pp;
  return JSON.stringify(b).includes("$") ? null : (b as unknown as EstimateLadders);
}

const SHORT = [[1e12, "T"], [1e9, "B"], [1e6, "M"], [1e3, "K"]] as const;
const amt = (v: number, ccy: string) => {
  const [div, unit] = SHORT.find(([d]) => v >= d) ?? [1, ""];
  return `${ccy} ${Number((v / div).toPrecision(3))}${unit}`;
};
const pctS = (v: number) => (v >= 0 ? "+" : "") + v + "%";
const SCOPE_TEXT: Record<string, string> = { own: "自身歷史", pool: "全體歷史" };
const scopeText = (s: string | null) => s === null ? "-" : s.startsWith("proxy_") ? "借用趨勢法回測" : SCOPE_TEXT[s] ?? s;
const bandText = (b: EstimateBand) => b.pct === null ? `±未定（${b.why ?? "回測不足"}）`
  : `±${b.pct}%（${b.h}回測 n=${b.n}，${scopeText(b.scope)}）`;

/** An older seal carries the internal method code after the Chinese name ("趨勢法 TREND_YOY_V1"); the owner sees the name only. */
const methodName = (label: string) => label.replace(/\s*[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+/g, "").trim();

/** The card lines of the estimate block (all text is estimate wording; percent only for price growth). */
export function estimateLines(e: EstimateLadders): unknown[] {
  const out: unknown[] = [...sectionHead("預估（方法推估，非實績、非目標價）")];
  const part = (title: string, p: EstimatePart, cov: [number, number], growth: boolean) => {
    if (p.lv === null) { out.push(labelValue(title, p.fy ? factYoyText(p.fy) : `無預估：${p.reason}（覆蓋 ${cov[0]}/${cov[1]}）`, p.fy ? { weight: "bold" } : undefined)); return; }
    out.push(labelValue(title, `L${p.lv} ${methodName(p.label!)}`, { weight: "bold" }));
    out.push(footnote(`12M ${amt(p.m12!, p.ccy!)}${growth ? `（${pctS(p.g12!)}）` : ""}｜6M ${amt(p.m6!, p.ccy!)}${p.m6_note ? `（${p.m6_note}）` : ""}`));
    out.push(footnote(`as of ${p.as_of}｜${bandText(p.band!)}｜覆蓋 ${cov[0]}/${cov[1]}`));
  };
  part("營收預估", e.rev, e.cov.rev, true);
  part("訂單預估", e.ord, e.cov.ord, false);
  if (e.pp) out.push(uiText(ppText(e.pp[0]), "sm", T.ink, { weight: "bold" }));   // v3.5.4: a fact about today's P/S, not a model return (that was withdrawn: the price ladder is no longer shown)
  if (e.sc) out.push(...scoreLines(e.sc, e.rev.ccy ?? ""));
  return out;
}

const REV_TAG = ["", "財測", "共識", "趨勢", "歷史年增", "同層中位"];
const ORD_TAG = ["", "RPO", "公司指引", "同層RPO", ORDER_FLOOR_LABEL, ORDER_DEMAND_LABEL];
/** The one compact Top20 row line: 12M revenue and order estimates with their method tags (a withheld revenue estimate reads as its reported YoY fact), then the P/S percentile fact. */
export function top20EstimateLine(e: Top20Estimate): string {
  const part = (t: readonly [number, string, number] | null, tags: string[]) => t ? `${amt(t[2], t[1])}（${tags[t[0]]}）` : "無預估";
  const fact = !e.rev && e.fy, P = "12M預估｜";   // R48 N2: the forecast prefix sits only before a forecast part, never before the reported YoY fact
  const rev = fact ? factYoyText(e.fy!) : `${P}營收 ${part(e.rev, REV_TAG)}`;
  return [rev, `${fact && e.ord ? P : ""}訂單 ${part(e.ord, ORD_TAG)}`, ...(e.pp === undefined ? [] : [ppText(e.pp)])].join("｜");
}

/** v3.4.8 (8a): the quote lines of a row or card; the reason (or the old NO_QUOTE line) when nothing is sealed. */
export function quoteLines(x: { q?: V345Quote; nq?: string }, fallback: string): unknown[] {
  const q = x.q;
  if (!q) return [labelValue("股價／報酬／市值", x.nq ? `無報價（${x.nq}）` : fallback)];
  const ret = (v: number | undefined) => (v === undefined ? "未提供" : pctS(v));
  return [
    labelValue("收盤價", `${q.c} ${q.p}（${q.d}）`, { weight: "bold" }),
    labelValue("市值", q.mc === undefined ? "未提供" : amt(q.mc, "USD")),
    labelValue("報酬 6M／1Y", `${ret(q.r6)}／${ret(q.r1)}`),
    footnote("日收盤價，非即時；報酬依還原收盤計算；來源為非官方日線"),
  ];
}
const MOVE_TEXT = (m: string) => m === "NEW" ? "新進" : m === "=" ? "持平" : m.startsWith("+") ? `上升${m.slice(1)}` : `下降${m.slice(1)}`;
/** The one rotation line of a Top20 row (rank in the quarterly all-SEC list, its move and the reason), or null when the name is not in that list. */
export function rotationLine(rot: V345Rotation | undefined, ticker: string): string | null {
  const e = rot?.co.find(c => c[0] === ticker);
  return !rot || !e ? null : `輪替榜 ${rot.q} #${e[1]}（${MOVE_TEXT(e[2])}）${e[3]}${rot.label ? `｜${rot.label}` : ""}`.replace(/評分|分數/g, "指標");   // v3.5.4: no score wording on a card (the sealed reason and label still say 評分 and 分數代理)
}
/** The lines under the macro Top5: the reason each overview industry holds or moved its rotation rank (nothing without a sealed rotation). */
export function rotationIndustryLines(rot: V345Rotation | undefined, industries: ReadonlyArray<{ industry_id: string; industry_name: string }>): string[] {
  if (!rot || rot.ind.length === 0) return [];
  return [`產業輪替 ${rot.q}（季度重排，名次變動需達門檻）`, ...industries.map(i => {
    const e = rot.ind.find(r => r[0].toLowerCase() === String(i.industry_id).toLowerCase());
    return `${i.industry_name.split(" (")[0]}：${e ? `輪替榜 #${e[2]}（${MOVE_TEXT(e[3])}）${e[4]}`.replace(/評分|分數/g, "指標") : "未列入輪替榜"}`;
  })];
}
const QUOTE_DISCLOSURE = "價格／報酬／市值：日收盤（非即時，非官方來源）";
const withQuoteDisclosure = (lines: string[], quoted: boolean) => lines.map(d => quoted && d === DISCLOSURE[0] ? QUOTE_DISCLOSURE : d);

const pctSigned = (v: number) => (v >= 0 ? "+" : "") + (v * 100).toFixed(1) + "%";
const pctPlain = (v: number) => (v * 100).toFixed(1) + "%";
const usd = (v: number) => "US$" + Math.round(v).toLocaleString("en-US");

/** One Top20 summary row (v3.5.1 M4, v3.5.4: no score and no model price return): line 1 = revenue YoY, 2Y annualised; line 2 = grey pills; missing = 「—」. */
const rowInput = (x: V345Top20ViewModelRow): Top20RowInput => ({
  rank: x.rank, ticker: x.ticker, name: x.name_zh ? x.name_zh[0] : null, yoy: pctSigned(x.revenue_yoy),
  orders: x.est?.ord ? amt(x.est.ord[2], x.est.ord[1]) : null, mx: x.mx,
  markers: badgeText(x.bd) ? badgeText(x.bd).split("｜") : [],
});
interface RowTrim { pills: number; nameMax: number }
const summaryRow = (x: V345Top20ViewModelRow, trim: RowTrim) => [uiBox(top20RowLines(rowInput(x), trim), { spacing: "xs" })];

/** R30 F3: the two summary bubbles share the first message, so each has a fixed byte budget (together under the 46,000 B carousel limit with its frame). */
export const TOP20_SUMMARY_BUDGET = [23_400, 22_500] as const;
const TOP20_PILL_FLOOR = 2;
const jsonBytes = (v: unknown) => ENCODER.encode(JSON.stringify(v)).length;

/** Fixed JSON sizes of a pill (without its text) and of an empty pill row, measured once per isolate. */
let PILL_FIXED: { pill: number; group: number } | undefined;
const pillFixed = () => PILL_FIXED ??= { pill: jsonBytes(pill("")) - 2, group: jsonBytes(uiBox([], { layout: "horizontal", spacing: "xs" })) };
/** UTF-8 size of a string as JSON text, quotes included. */
const strBytes = (text: string) => ENCODER.encode(text).length + (text.match(/["\\]/g)?.length ?? 0) + 2;

/** Deterministic trimming of one summary bubble until it fits `budget`: pills go from the right (the row with the most pills first, the lower rank on a tie) down to
 * the floor of two, then Chinese names shrink to four characters and then vanish, then the last pills go. Line 1 of every row (four labelled figures) is never cut.
 * R31 G2 (free plan, 10 ms CPU): the bubble is serialised once, each trimmed pill or name subtracts its own JSON bytes, and one exact serialisation checks the result
 * (up to two more rounds only if that check fails: at most 4 serialisations per bubble), so the work does not grow with the number of trimmed pills.
 * Throws TOP20_SUMMARY_OVER_BUDGET when nothing is left to trim (the caller then logs and serves the legacy report). */
function fitSummary(rows: readonly V345Top20ViewModelRow[], build: (trims: RowTrim[]) => unknown, budget: number): RowTrim[] {
  const trims: RowTrim[] = rows.map(() => ({ pills: Infinity, nameMax: Infinity }));
  const pills = rows.map(x => top20Pills(rowInput(x)));
  const shown = (i: number) => Math.min(trims[i]!.pills, pills[i]!.length);
  const nameLen = (i: number) => Math.min(trims[i]!.nameMax, rows[i]!.name_zh ? Array.from(rows[i]!.name_zh![0]).length : 0);
  const title = (i: number, nameMax: number) => {
    const name = rows[i]!.name_zh ? Array.from(rows[i]!.name_zh![0]).slice(0, nameMax).join("") : "";
    return `${rows[i]!.rank}. ${rows[i]!.ticker}${name ? ` ${name}` : ""}`;
  };
  let est = jsonBytes(build(trims));
  const fixed = est > budget ? pillFixed() : undefined;
  const dropPill = (floor: number) => {
    let best = -1;
    for (let i = 0; i < rows.length; i++) if (shown(i) > floor && (best < 0 || shown(i) >= shown(best))) best = i;
    if (best < 0) return false;
    const n = shown(best), alone = (n - 1) % 3 === 0;   // pills sit in rows of three: the last one alone takes its row box with it
    est -= fixed!.pill + strBytes(pills[best]![n - 1]!) - 2 + 1 + (alone ? fixed!.group : 0);
    trims[best]!.pills = n - 1;
    return true;
  };
  const shortenName = () => {
    let best = -1, bestLen = 0;
    for (let i = 0; i < rows.length; i++) if (nameLen(i) > 0 && nameLen(i) >= bestLen) { best = i; bestLen = nameLen(i); }
    if (best < 0) return false;
    const to = bestLen > 4 ? 4 : 0;
    est -= strBytes(title(best, bestLen)) - strBytes(title(best, to));
    trims[best]!.nameMax = to;
    return true;
  };
  for (let round = 0; est > budget || round > 0; round++) {
    while (est > budget) if (!(dropPill(TOP20_PILL_FLOOR) || shortenName() || dropPill(0))) throw new Error("TOP20_SUMMARY_OVER_BUDGET");
    const exact = jsonBytes(build(trims));
    if (exact <= budget) break;
    if (round >= 2) throw new Error("TOP20_SUMMARY_OVER_BUDGET");
    est = exact;
  }
  return trims;
}

/** The 22 Top20 bubbles in order (two summary bubbles, then one per rank); exported so the tests can size each one. */
export function buildTop20Bubbles(vm: V345Top20ViewModel): unknown[] {
  const c = vm.coverage;
  const anyQuote = vm.rows.some(r => r.q !== undefined);
  const summaryOf = (trims: RowTrim[]) => ({
    type: "bubble", size: "mega",
    header: uiBox([
      uiBox([chip("總覽"), uiText("SEC 財報成長｜已封存公開研究", "xs", T.headerMuted, { gravity: "center", flex: 1 })],
        { layout: "horizontal", spacing: "md" }),
      uiText(top20Title(c.screened_symbol_count), "xxl", T.headerText, { weight: "bold" }),
      uiText(`本輪計算 ${vm.generated_at}`, "xs", T.headerSubtle),
      uiText(dataTimeText(vm.generated_at), "xs", T.headerSubtle, { wrap: true }),
      uiText(anyQuote ? "價格：各列日收盤（非即時）｜非投資建議" : "價格 無報價｜非投資建議", "xxs", T.headerMuted, { weight: "bold" }),
    ], { ...headerStyle, spacing: "md" }),
    body: uiBox([
      uiBox([
        kpiTile("候選", String(c.screened_symbol_count)),
        kpiTile("SEC 身分", String(c.sec_listing_identity_count)),
        kpiTile("雙年度可驗證", String(c.annual_two_period_sec_bound_count)),
      ], { layout: "horizontal", spacing: "sm" }),
      labelValue("最新年度申報", c.latest_annual_filed_at, { weight: "bold" }),
      labelValue("財報所屬期末", c.latest_annual_period_end),
      footnote(`研究範圍：原 B8.2 ${c.frozen_industry_layer_count} 產業層，${c.screened_symbol_count} 候選；不代表整個美國股市。`),
      divider(),
      railTitle("榜單一覽 1–10", "營收 YoY｜2Y 年化；灰標＝訂單估、ROIC、負債比、FCF 率、預收款覆蓋、13F／ATM／併購／訂單消息；「—」＝無資料"),
      ...vm.rows.slice(0, 10).flatMap((x, i) => summaryRow(x, trims[i]!)),
      ...(vm.sc ? [footnote(top20ScoreLine(vm.sc))] : []),
    ], { paddingAll: "lg", spacing: "md", backgroundColor: T.paper }),
    footer: uiBox([
      detailsButton("Top20 文字版", "Top20 文字"),
      detailsButton("宏觀產業分析", "宏觀產業分析"),
      menuAction("回功能選單", "選單"),
      disclosureLine([anyQuote ? "SEC 申報日不是行情日；報價為各列日收盤" : "SEC 申報日不是行情日；方法：只用 SEC 財報（不含股價）", ...withQuoteDisclosure(DISCLOSURE, anyQuote)]),
    ], { paddingAll: "lg", spacing: "sm", backgroundColor: T.paper }),
  });

  const summaryTailOf = (trims: RowTrim[]) => ({
    type: "bubble", size: "mega",
    header: uiBox([
      uiBox([chip("總覽"), uiText("SEC 財報成長 Top20｜11–20", "xs", T.headerMuted, { gravity: "center", flex: 1 })], { layout: "horizontal", spacing: "md" }),
      uiText(dataTimeText(vm.generated_at), "xxs", T.headerSubtle, { wrap: true }),
    ], { ...headerStyle, spacing: "sm" }),
    body: uiBox([
      railTitle("榜單一覽 11–20", "欄位同上一張；非投資建議"),
      ...vm.rows.slice(10).flatMap((x, i) => summaryRow(x, trims[i]!)),
    ], { paddingAll: "lg", spacing: "md", backgroundColor: T.paper }),
  });

  const head = vm.rows.slice(0, 10), tail = vm.rows.slice(10);
  const summary = summaryOf(fitSummary(head, trims => summaryOf(trims), TOP20_SUMMARY_BUDGET[0]));
  const summaryTail = summaryTailOf(fitSummary(tail, trims => summaryTailOf(trims), TOP20_SUMMARY_BUDGET[1]));

  const rowBubbles = vm.rows.map((x) => {
    const title = x.name_zh ? `${x.ticker} ${x.name_zh[0]}` : x.ticker;
    return {
      type: "bubble", size: "mega",
      header: uiBox([
        uiBox([chip(`#${x.rank}`), uiText("SEC 財報成長 Top20", "xs", T.headerMuted, { gravity: "center", flex: 1 }),
          x.q ? chip(`收盤 ${x.q.d}`) : chip("無報價", T.cycleCaution, T.cycleCautionText)], { layout: "horizontal", spacing: "md" }),
        uiText(title, "xxl", T.headerText, { weight: "bold" }),
        uiText(`原篩選層：${x.original_layer}`, "xs", T.headerSubtle),
        uiText(x.q ? "日收盤價（非即時）｜非投資建議" : "價格 無報價｜非投資建議", "xxs", T.headerMuted, { weight: "bold" }),
      ], { ...headerStyle, spacing: "md" }),
      body: uiBox([
        uiBox([
          kpiTile("年度營收 YoY", pctSigned(x.revenue_yoy)),
          kpiTile("淨利率", x.net_income_margin === null ? "未提供" : pctSigned(x.net_income_margin)),
        ], { layout: "horizontal", spacing: "sm" }),
        labelValue("本年度營收", usd(x.annual_revenue_usd), { weight: "bold" }),
        labelValue("上一年度營收", usd(x.prior_annual_revenue_usd)),
        ...sectionHead("10-K 申報資料"),
        labelValue("10-K 申報日", x.filed),
        labelValue("財務期間終點", x.period_end),
        ...sectionHead("收盤報價"),
        ...quoteLines(x, x.est ? "無報價（無已核准即時報價；預估用日收盤 P/S）" : "無報價（無已核准來源）"),
        ...(rotationLine(vm.rot, x.ticker) ? [footnote(rotationLine(vm.rot, x.ticker)!)] : []),
        ...(x.bd ? [footnote(`標記：${badgeText(x.bd)}（公司分析內有附日期與來源的對應申報或揭露）`)] : []),
        ...(x.net_income_margin === null ? [footnote("淨利率：未取得相符 SEC 分子")] : []),
        ...(x.est ? [footnote(top20EstimateLine(x.est))] : []),
      ], { paddingAll: "lg", spacing: "md", backgroundColor: T.paper }),
      footer: uiBox([
        ...(x.has_option_card ? [detailsButton(`${x.ticker} 期權`, `${x.ticker} 期權`)] : []),
        detailsButton(`${x.ticker} 公司分析`, `Top20 公司 ${x.ticker}`),
        disclosureLine([`資料基準 ${c.sec_annual_retrieved_at}（擷取時間，非行情日期）`,
          ...withQuoteDisclosure(x.est ? DISCLOSURE.map(d => d === "不提供價格預測" ? "預估為方法推估，非實績，不提供價格預測" : d) : DISCLOSURE, x.q !== undefined)]),
      ], { paddingAll: "lg", spacing: "sm", backgroundColor: T.paper }),
    };
  });

  return [summary, summaryTail, ...rowBubbles];
}

/** `options.ux` (flag V352_UX, default OFF): the v3.5.2 card design instead of the v3.5.1 one; without it the output is unchanged. */
export function buildTop20FlexFromViewModel(vm: V345Top20ViewModel, options: { ux?: UxContext | false } = {}): LineOutboundMessage[] {
  if (options.ux) return buildTop20UxMessages(vm, options.ux);
  const priceTag = vm.rows.some(r => r.q !== undefined) ? "日收盤" : "無報價";
  const messages = packCarousels(buildTop20Bubbles(vm), (index) => index === 0
    ? `${top20Title(vm.coverage.screened_symbol_count)}總覽｜${priceTag}｜非投資建議`
    : `SEC 財報成長 Top20 接續 ${index}｜${priceTag}｜非投資建議`, vm.generated_at);
  assertLineMessages(messages);
  return messages;
}

export function buildCompanyCardFromViewModel(
  shard: V345CompanyViewModelShard,
  rawSymbol: string,
  options: { hasOptionCard?: boolean; ux?: UxContext | false; row?: V345Top20ViewModelRow } = {},
): LineOutboundMessage[] | null {
  const symbol = rawSymbol.toUpperCase();
  const card = Object.prototype.hasOwnProperty.call(shard.cards, symbol) ? shard.cards[symbol] : undefined;
  if (!card) return null;
  if (options.ux) return buildCompanyUxMessages(card, shard.generated_at, shard.sec_annual_retrieved_at, options.ux, options.hasOptionCard, options.row);
  const bound = card.state === "SEC_10K_TWO_YEAR_BOUND";
  const stateText = bound ? "兩年度 SEC 10-K 財報 accession 核對"
    : card.state === "SEC_IDENTITY_NO_BOUND_ANNUAL_FACTS" ? "有 SEC 掛牌身分，但缺可核對的兩期年度財報"
    : "無法確認本輪 SEC 美國上市身分；未補造公司財務。";
  const stateChip = bound ? "10-K 兩年度已核對"
    : card.state === "SEC_IDENTITY_NO_BOUND_ANNUAL_FACTS" ? "缺兩期財報" : "身分未確認";
  const title = card.name_zh ? `${symbol} ${card.name_zh[0]}` : symbol;
  const hasOpt = options.hasOptionCard ?? card.has_option_card;

  const header = uiBox([
    uiBox([
      chip(card.rank !== null ? `#${card.rank}/20` : "未入 Top20"),
      uiText("SEC 公司分析", "xs", T.headerMuted, { gravity: "center", flex: 1 }),
      chip(stateChip, bound ? T.paper : T.cycleCaution, bound ? T.onAccent : T.cycleCautionText),
    ], { layout: "horizontal", spacing: "md" }),
    uiText(title, "xxl", T.headerText, { weight: "bold" }),
    ...(card.exchange ? [uiText(card.exchange, "xs", T.headerSubtle)] : []),
    uiText(dataTimeText(shard.generated_at), "xs", T.headerSubtle, { wrap: true }),
    uiText(card.q ? "日收盤價（非即時）｜非投資建議" : "價格 無報價｜非投資建議", "xxs", T.headerMuted, { weight: "bold" }),
  ], { ...headerStyle, spacing: "md" });

  const body: unknown[] = [uiText("研究狀態：" + stateText, "xs", T.muted), ...(card.q || card.nq ? [...sectionHead("收盤報價"), ...quoteLines(card, "")] : [])];
  if (bound) {
    body.push(uiBox([
      kpiTile("年度營收 YoY", pctPlain(card.revenue_yoy!)),
      kpiTile("淨利率", card.net_income_margin === null || card.net_income_margin === undefined ? "未取得" : pctPlain(card.net_income_margin)),
    ], { layout: "horizontal", spacing: "sm" }));
    if (card.net_income_margin === null || card.net_income_margin === undefined) {
      body.push(footnote("毛利／淨利率資料：未取得相符 SEC 分子"));
    }
    body.push(
      ...sectionHead("10-K 申報資料"),
      labelValue("10-K 申報日", card.filed!, { weight: "bold" }),
      labelValue("財務期間終點", card.period_end!),
    );
    if (card.rank !== null && card.annual_revenue_usd !== null && card.prior_annual_revenue_usd !== null && card.original_layer !== null) {
      body.push(
        labelValue("本年度營收", usd(card.annual_revenue_usd)),
        labelValue("上一年度營收", usd(card.prior_annual_revenue_usd)),
        labelValue("原篩選層", card.original_layer),
      );
    } else {
      body.push(footnote("本輪未進入 Top20；不能推論公司營收為零。"));
    }
    body.push(footnote("原始證據：SEC companyfacts + submissions accession 雙年度匹配"));
  } else {
    body.push(noticeBanner("caution", "缺資料≠零成長", card.estimate_ladders ? "沒有已核實訂單或價格；下方為方法推估。" : "不產生推測訂單或價格。"));
  }

  body.push(...metricLines(card.mx));
  if (card.estimate_ladders) body.push(...estimateLines(card.estimate_ladders));
  body.push(...deepLines(card.dc));

  const footer = uiBox([
    ...(hasOpt ? [detailsButton(`${symbol} 期權`, `${symbol} 期權`)] : []),
    detailsButton("Top20 排行", "Top20"),
    disclosureLine([
      `資料基準 ${shard.sec_annual_retrieved_at}（擷取時間，非行情日期）`,
      card.q ? QUOTE_DISCLOSURE : card.nq ? `股價／已實現報酬：無報價（${card.nq}）` : "股價／已實現報酬：無報價",
      card.estimate_ladders ? "預估為方法推估，非實績，不提供價格預測" : "不提供價格預測",
      "公開研究，非投資建議",
    ]),
  ], { paddingAll: "lg", spacing: "sm", backgroundColor: T.paper });

  const bubble = {
    type: "bubble", size: "mega", header,
    body: uiBox(body, { paddingAll: "lg", spacing: "md", backgroundColor: T.paper }),
    footer,
  };
  const messages: LineOutboundMessage[] = [{
    type: "flex",
    altText: shortAltText(`SEC 公司分析 ${symbol}｜${stateChip}｜${card.q ? "日收盤" : "無報價"}｜非投資建議`, shard.generated_at),
    contents: { type: "carousel", contents: [bubble] },
  }];
  assertLineMessages(messages);
  return messages;
}

/** v3.5.8 M3 (Neon R1 F7): the sha256 of the sealed top20-report is computed ONCE per snapshot view (the Top20 and the company path of one request used to hash its 72 KB twice). */
const REPORT_SHA = new WeakMap<object, Promise<string | null>>();
export function sealedReportSha(view: PublicSnapshotView): Promise<string | null> {
  let hit = REPORT_SHA.get(view);
  if (!hit) {
    hit = view.text(["v213:top20-report:latest"]).then(raw => (raw === null ? null : sha256Hex(raw)));
    REPORT_SHA.set(view, hit);
    hit.catch(() => REPORT_SHA.delete(view));
  }
  return hit;
}

export async function loadSealedTop20ViewModel(
  view: PublicSnapshotView,
  nowMs: number = Date.now(),
): Promise<V345Top20ViewModel | null> {
  if (
    view.kind !== "snapshot"
    || view.integrity !== "sealed"
    || !hasSealedManifestObject(view, "v213:top20-report:latest")
    || !hasSealedManifestObject(view, VM_TOP20_KEY)
  ) return null;
  const expectedSha = await sealedReportSha(view);
  if (expectedSha === null) return null;
  const rawVm = await view.json<unknown>([VM_TOP20_KEY]);
  return parseV345Top20ViewModel(rawVm, expectedSha, nowMs);
}

/** The contiguous company keys the seal lists (a manifest lookup, no KV read). */
export function companyShardCount(view: PublicSnapshotView): number {
  let count = 0;
  while (count < VM_COMPANY_SHARD_KEYS.length && hasSealedManifestObject(view, VM_COMPANY_SHARD_KEYS[count]!)) count++;
  return count;
}

// One company-shard KV get per request: the card loader and the non-US lookup share the parsed shard of this view.
const SHARD_MEMO = new WeakMap<object, Map<number, Promise<V345CompanyViewModelShard | null>>>();
export function readCompanyShard(view: PublicSnapshotView, idx: number, expectedSha: string, nowMs: number): Promise<V345CompanyViewModelShard | null> {
  let memo = SHARD_MEMO.get(view);
  if (!memo) { memo = new Map(); SHARD_MEMO.set(view, memo); }
  let hit = memo.get(idx);
  if (!hit) {
    hit = view.json<unknown>([VM_COMPANY_SHARD_KEYS[idx]!]).then(raw => parseV345CompanyViewModel(raw, expectedSha, nowMs));
    memo.set(idx, hit);
    hit.catch(() => memo!.delete(idx));
  }
  return hit;
}

export async function loadSealedCompanyViewModelFor(
  view: PublicSnapshotView,
  rawSymbol: string,
  nowMs: number = Date.now(),
): Promise<{ shard: V345CompanyViewModelShard; card: V345CompanyCardViewModel } | null> {
  if (
    view.kind !== "snapshot"
    || view.integrity !== "sealed"
    || !hasSealedManifestObject(view, "v213:top20-report:latest")
    || !hasSealedManifestObject(view, VM_COMPANY_KEY)
  ) return null;
  const expectedSha = await sealedReportSha(view);
  if (expectedSha === null) return null;
  const symbol = rawSymbol.toUpperCase();
  const count = companyShardCount(view);
  // v3.5.8 O3: a hash-routed seal is read with ONE KV get (its shard); a single-key seal (v3.5.7 and older) is the same path with count 1;
  // an older sequentially split seal has no `route`, so a miss scans the remaining shards as before.
  const first = companyShardOf(symbol, Math.max(count, 1));
  for (const idx of [first, ...Array.from({ length: count }, (_, i) => i).filter(i => i !== first)]) {
    const shard = await readCompanyShard(view, idx, expectedSha, nowMs);
    if (!shard) return null;
    if (Object.prototype.hasOwnProperty.call(shard.cards, symbol)) {
      const card = shard.cards[symbol]!;
      if (card.dc !== undefined || !hasSealedManifestObject(view, VM_COMPANY_DEEP_KEY)) return { shard, card };   // an old seal carries `dc` inline
      const dc = parseV351CompanyDeepFor(await view.json<unknown>([VM_COMPANY_DEEP_KEY]).catch(() => null), symbol, nowMs);   // this symbol only (Neon R2 F3)
      if (!dc) return { shard, card };   // a bad or stale deep blob costs the deep lines only
      const joined = { ...card, dc };
      return { shard: { ...shard, cards: { ...shard.cards, [symbol]: joined } }, card: joined };   // callers render from the shard
    }
    if (shard.shard_count <= 1 || (shard.route === VM_COMPANY_ROUTE && shard.shard_count === count)) break;   // the symbol is not in this seal
  }
  return null;
}

/** v3.5.9: the evicted row of a symbol that is no longer in the pool, when it left within EVICTED_KEEP_DAYS days; null otherwise (the caller then keeps the not-found text).
 *  Same one-shard read as the card (the shard read is memoised per pinned view), so a company question still costs one KV get. */
export async function loadSealedEvictedFor(
  view: PublicSnapshotView,
  rawSymbol: string,
  nowMs: number = Date.now(),
): Promise<(V345EvictedRow & { symbol: string }) | null> {
  if (
    view.kind !== "snapshot"
    || view.integrity !== "sealed"
    || !hasSealedManifestObject(view, "v213:top20-report:latest")
    || !hasSealedManifestObject(view, VM_COMPANY_KEY)
  ) return null;
  const expectedSha = await sealedReportSha(view);
  if (expectedSha === null) return null;
  const symbol = rawSymbol.toUpperCase();
  const count = companyShardCount(view);
  const shard = await readCompanyShard(view, companyShardOf(symbol, Math.max(count, 1)), expectedSha, nowMs);
  const row = shard?.evicted && Object.prototype.hasOwnProperty.call(shard.evicted, symbol) ? shard.evicted[symbol] : undefined;
  if (!row) return null;
  const age = (nowMs - Date.parse(row.ev + "T00:00:00Z")) / 86_400_000;
  return age >= -1 && age <= EVICTED_KEEP_DAYS + 1 ? { symbol, ...row } : null;
}
