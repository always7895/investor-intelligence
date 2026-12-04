import { assertLineMessages, type LineOutboundMessage } from "../line-messages";
import { hasSealedManifestObject, type PublicSnapshotView } from "./public-snapshot";
import { LINE_THEME as T, bubble, chip, detailsButton, disclosureLine, divider, footBox, footnote, headerStyle, kpiTile, labelValue, menuAction, noticeBanner, packCarousels, paperBox, pill, railTitle, rowBox, sectionHead, shortAltText, uiBox, uiText } from "./line-theme";
import { dataTimeText } from "./report-age";
import type { V342UniverseState } from "./v342-sec-growth";
import { badgeText, cleanBadges, cleanDeep, deepLines, type V349Deep } from "./v349-deep";
import { scoreLines, top20ScoreLine, validCardScore, validTop20Score, type CardScore, type Top20Score } from "./v350-scorecard";
import { buildCompanyUxMessages, buildTop20UxMessages, type UxContext } from "./v352-ux";
import { cleanU4, validPe, type PeerEst, type U4 } from "./v358-u4";
import { cleanCardMx, cleanRowMx, factYoyText, metricLines, ppText, top20Pills, top20RowLines, top20Title, validRevFact, type RevFact, type Top20RowInput, type V351CardMetrics, type V351RowMetrics } from "./v351-metrics";
import { HEX64_RE, TICKER_RE, cleanRules, delIf, hasOwn, inInt, inRange, isClockFresh, isFiniteNum, isRealDay, isRecord, isUtcIso, nonEmptyStr, pctFmt, positiveNum, sha256Hex, strRange, usdFmt, utf8Bytes } from "./shared-kit";
export { sha256Hex };
export const VM_TOP20_KEY = "v213:vm:top20:v1", VM_COMPANY_KEY = "v213:vm:company:v1", VM_COMPANY_DEEP_KEY = "v213:vm:company-deep:v1";
export const VM_COMPANY_SHARD_KEYS = ["v213:vm:company:v1", "v213:vm:company:v1:s1", "v213:vm:company:v1:s2", "v213:vm:company:v1:s3", "v213:vm:company:v1:s4"] as const;
export const VM_COMPANY_ROUTE = "fnv1a32", EVICTED_KEEP_DAYS = 14, TOP20_SUMMARY_BUDGET = [23_400, 22_500] as const;
export const VM_TOP20_SCHEMA = "V345_TOP20_VIEW_MODEL_V1", VM_COMPANY_SCHEMA = "V345_COMPANY_VIEW_MODEL_V1", VM_COMPANY_DEEP_SCHEMA = "V351_COMPANY_DEEP_VIEW_MODEL_V1";
const ENCODER = new TextEncoder(), MOVE = /^(?:NEW|=|[+-]\d{1,3})$/, CCY_RE = /^[A-Z]{3}$/, MAX_AGE_MS = 14 * 3600_000, DEEP_MAX_AGE_MS = 48 * 3600_000;
const OPTION_SHARDS = new Set(["v213:options:v2", "v213:options:v2:s1", "v213:options:v2:s2", "v213:options:v2:s3", "v213:options:v2:s4"]);
const STATES = new Set<V342UniverseState>(["SEC_10K_TWO_YEAR_BOUND", "SEC_IDENTITY_NO_BOUND_ANNUAL_FACTS", "SEC_US_LISTING_IDENTITY_UNVERIFIED"]);
const DISCLOSURE = ["價格／股價報酬／市值：無報價（沒有已核准來源）", "不提供價格預測", "公開研究，非投資建議"], LEVELS = ["高", "中", "低"], TRENDS = ["加速", "持平", "減速"];
export const companyShardOf = (symbol: string, shardCount: number): number => { let h = 0x811c9dc5; for (const b of ENCODER.encode(symbol.toUpperCase())) { h ^= b; h = Math.imul(h, 0x01000193) >>> 0; } return (h >>> 16) % shardCount; };
export interface V345Top20ViewModelRow { rank: number; ticker: string; score: number; original_layer: string; revenue_yoy: number; net_income_margin: number | null; annual_revenue_usd: number; prior_annual_revenue_usd: number; filed: string; period_end: string; price_state: "NO_QUOTE"; has_option_card: boolean; option_shard: string | null; name_zh: [string, string] | null; est?: Top20Estimate; q?: V345Quote; nq?: string; bd?: Array<"13F" | "ATM" | "MA" | "ORD">; mx?: V351RowMetrics }
export interface V345Quote { p: number; c: string; d: string; mc?: number; r6?: number; r1?: number; on?: string; ms?: "Y" }
export interface Top20Estimate { rev: [number, string, number] | null; ord: [number, string, number] | null; px: ["QUOTED" | "無報價情境", number] | null; rg?: number; fy?: RevFact; pp?: number; pw?: number; pg?: PxGrowth; ph?: PxHold; pt?: [string, string]; oc?: 1 | 2 | 3; pk?: 1 }
export type PxGrowth = ["A" | "B", number, number | null, number | null] | ["A" | "B", number, number, number, "V"] | ["B", number, number, number, "V"];
export type PxHold = ["CAP" | "INV" | "MEM", number];
export interface V352R5 { oos?: [number, number]; pot?: Record<string, [string, string]> }
export type V380GlobalTop20Row = [number, string, string, number | null, string, string, string | null, string];
export interface V380GlobalTop20 { v: 1; asof: string; cov: [number, number, number, number, number]; mkts: Record<string, number>; rows: V380GlobalTop20Row[] }
export interface V345Rotation { v: 1; q: string; label: string | null; co: Array<[string, number, string, string]>; ind: Array<[string, string, number, string, string]> }
export interface V345Top20ViewModel { schema: typeof VM_TOP20_SCHEMA; generated_at: string; report_sha256: string; price_state: "NO_QUOTE"; coverage: { frozen_industry_layer_count: number; screened_symbol_count: number; sec_listing_identity_count: number; annual_two_period_sec_bound_count: number; latest_annual_filed_at: string; latest_annual_period_end: string; sec_identity_retrieved_at: string; sec_annual_retrieved_at: string }; rows: V345Top20ViewModelRow[]; rot?: V345Rotation; sc?: Top20Score; r5?: V352R5; gt20?: V380GlobalTop20 }
export interface V345SerenityBlock { ar: string; th: string; ec: string; op?: string[]; rf?: string[]; fl?: string[]; ue?: string; fq?: string; lc?: string; vg?: string; rt?: string }
export interface V345CompanyCardViewModel { ticker: string; state: V342UniverseState; price_state: "NO_QUOTE"; has_option_card: boolean; option_shard: string | null; name_zh: [string, string] | null; rank: number | null; score: number | null; original_layer: string | null; annual_revenue_usd: number | null; prior_annual_revenue_usd: number | null; q?: V345Quote; nq?: string; exchange?: string; revenue_yoy?: number; net_income_margin?: number | null; filed?: string; period_end?: string; estimate_ladders?: EstimateLadders; dc?: V349Deep; mx?: V351CardMetrics; u4?: U4; sr?: V345SerenityBlock }
export interface EstimateBand { pct: number | null; n: number; scope: string | null; h: string; why?: string }
export interface EstimatePart { fy?: RevFact; lv: number | null; reason?: string; label?: string; ccy?: string; m12?: number; m6?: number; g12?: number; m6_note?: string | null; as_of?: string; band?: EstimateBand; cap?: boolean; hd?: "CAP" | "INV" | "MEM" }
export interface EstimatePrice { v: "QUOTED" | "無報價情境" | null; reason?: string; label?: string; as_of?: string; band?: EstimateBand; why?: string | null; h6?: [number, number, number]; h12?: [number, number, number]; ps?: number | null; adr?: number | null; sr?: number; sr_ok?: boolean }
export interface EstimateLadders { schema: "estimate-ladders-v1"; as_of: string; rev: EstimatePart; ord: EstimatePart; px: EstimatePrice; cov: { rev: [number, number]; ord: [number, number]; px: [number, number] }; pp?: [number, number]; pg?: PxGrowth; ph?: PxHold; pot?: [string, string]; pk?: 1; pe?: PeerEst; sc?: CardScore }
export interface V345CompanyViewModelShard { schema: typeof VM_COMPANY_SCHEMA; generated_at: string; report_sha256: string; price_state: "NO_QUOTE"; sec_annual_retrieved_at: string; shard_index: number; shard_count: number; route?: string; cards: Record<string, V345CompanyCardViewModel>; evicted?: Record<string, V345EvictedRow>; lk?: unknown }
export interface V345EvictedRow { ev: string; rk?: number | null; v?: number | null; n?: string; rsn?: string; ec?: string; yoy?: number | null; sy?: number | null; gm?: number | null; ar?: string; fl?: string }
const strList = (v: unknown, max: number, n: number): v is string[] => Array.isArray(v) && v.length <= n && v.every(x => strRange(x, max));
const SR_OPT_KEYS = ["ue", "fq", "lc", "vg", "rt"] as const, SR_BAD = /(?<!非)目標價|\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b/, validSrOpt = (v: unknown): v is string => strRange(v, 64) && !SR_BAD.test(v);
const validSerenity = (v: unknown): v is V345SerenityBlock => isRecord(v) && strRange(v.ar, 40) && strRange(v.th, 24) && strRange(v.ec, 32)
  && (v.op === undefined || strList(v.op, 40, 6)) && (v.rf === undefined || strList(v.rf, 40, 8)) && (v.fl === undefined || strList(v.fl, 80, 5))
  && SR_OPT_KEYS.every(k => v[k] === undefined || validSrOpt(v[k]));
const cleanSerenity = (c: { sr?: unknown }) => { const sr = c.sr; if (isRecord(sr)) cleanRules(sr, SR_OPT_KEYS.map(k => [k, !validSrOpt(sr[k])] as const)); delIf(c, "sr", !validSerenity(c.sr)); };
const isUtc = (v: unknown): v is string => isUtcIso(v, true), inBounds = (v: unknown): v is number => isFiniteNum(v) && v > -100 && v < 100_000, tickerStr = (v: unknown): v is string => typeof v === "string" && TICKER_RE.test(v) && !v.includes("_");
export const validPxGrowth = (v: unknown): v is PxGrowth => Array.isArray(v) && (v.length === 4 || (v.length === 5 && v[4] === "V")) && (v[0] === "A" || v[0] === "B") && inBounds(v[1]) && [v[2], v[3]].every(x => x === null || inBounds(x)) && (v[2] === null) === (v[3] === null) && (v[2] === null || (v[2] <= v[1] && v[1] <= (v[3] as number)));
export const validPxHold = (v: unknown): v is PxHold => Array.isArray(v) && v.length === 2 && ["CAP", "INV", "MEM"].includes(v[0] as string) && inBounds(v[1]);
const validPot = (v: unknown): v is [string, string] => Array.isArray(v) && v.length === 2 && LEVELS.includes(v[0] as string) && [...TRENDS, "單期"].includes(v[1] as string);
const isValidZh = (v: unknown): v is [string, string] | null => v === null || (Array.isArray(v) && v.length === 2 && strRange(v[0], 40) && strRange(v[1], 24)), isOptShard = (v: unknown): v is string | null => v === null || (typeof v === "string" && OPTION_SHARDS.has(v));
const validRotation = (r: unknown): r is V345Rotation => isRecord(r) && r.v === 1 && typeof r.q === "string" && /^\d{4}Q[1-4]$/.test(r.q) && (r.label === null || strRange(r.label, 40))
  && Array.isArray(r.co) && r.co.length <= 20 && r.co.every(e => Array.isArray(e) && e.length === 4 && tickerStr(e[0]) && inInt(e[1], 1, 20) && typeof e[2] === "string" && MOVE.test(e[2]) && strRange(e[3], 40))
  && Array.isArray(r.ind) && r.ind.length <= 10 && r.ind.every(e => Array.isArray(e) && e.length === 5 && strRange(e[0], 40) && strRange(e[1], 40) && inInt(e[2], 1, 10) && typeof e[3] === "string" && MOVE.test(e[3]) && strRange(e[4], 40));
const validGlobalTop20 = (g: unknown): g is V380GlobalTop20 => isRecord(g) && g.v === 1 && isRealDay(g.asof) && Array.isArray(g.cov) && g.cov.length === 5 && g.cov.every(n => Number.isSafeInteger(n) && (n as number) >= 0)
  && isRecord(g.mkts) && Object.entries(g.mkts).every(([k, v]) => /^[A-Z]{2,8}$/.test(k) && inInt(v, 1, 20)) && Array.isArray(g.rows) && inInt(g.rows.length, 1, 20)
  && g.rows.every(r => Array.isArray(r) && r.length === 8 && inInt(r[0], 1, 20) && tickerStr(r[1]) && typeof r[2] === "string" && /^[A-Z]{2,8}$/.test(r[2]) && (r[3] === null || (isFiniteNum(r[3]) && Math.abs(r[3]) < 10_000)) && strRange(r[4], 24) && strRange(r[5], 24) && (r[6] === null || strRange(r[6], 32)) && typeof r[7] === "string" && r[7].length <= 24);
const isPct = (v: unknown) => v === undefined || inBounds(v), validQuote = (q: unknown): q is V345Quote => isRecord(q) && positiveNum(q.p) && typeof q.c === "string" && CCY_RE.test(q.c) && isRealDay(q.d) && (q.mc === undefined || positiveNum(q.mc)) && isPct(q.r6) && isPct(q.r1) && (q.on === undefined || (typeof q.on === "string" && q.on.length <= 60)) && (q.ms === undefined || q.ms === "Y");
const cleanQuote = (x: { q?: unknown; nq?: unknown }) => { delIf(x, "q", !validQuote(x.q)); delIf(x, "nq", !strRange(x.nq, 40) || x.q !== undefined); };
const validAmt = (t: unknown) => t === null || (Array.isArray(t) && t.length === 3 && inInt(t[0], 1, 5) && typeof t[1] === "string" && CCY_RE.test(t[1]) && positiveNum(t[2]));
const validTop20Est = (e: unknown) => isRecord(e) && validAmt(e.rev) && validAmt(e.ord) && (e.px === null || (Array.isArray(e.px) && e.px.length === 2 && (e.px[0] === "QUOTED" || e.px[0] === "無報價情境") && inBounds(e.px[1])));
function cleanR5(holder: { r5?: unknown }): boolean {
  const r = holder.r5; if (!isRecord(r)) return false;
  if (!(Array.isArray(r.oos) && r.oos.length === 2 && isFiniteNum(r.oos[0]) && Math.abs(r.oos[0]) < 10_000 && inInt(r.oos[1], 1, 10_000))) delete r.oos;
  if (isRecord(r.pot)) { for (const [t, v] of Object.entries(r.pot)) if (!tickerStr(t) || !(Array.isArray(v) && v.length === 2 && LEVELS.includes(v[0]) && TRENDS.includes(v[1]))) delete r.pot[t]; if (!Object.keys(r.pot).length || Object.keys(r.pot).length > 40) delete r.pot; } else delete r.pot;
  for (const k of Object.keys(r)) if (k !== "oos" && k !== "pot") delete r[k];
  return r.oos !== undefined || r.pot !== undefined;
}
const validHeader = (input: unknown, schema: string, expectedSha: string, nowMs: number): input is Record<string, any> =>
  isRecord(input) && input.schema === schema && isUtc(input.generated_at) && isClockFresh(input.generated_at, nowMs, MAX_AGE_MS) && typeof input.report_sha256 === "string" && HEX64_RE.test(input.report_sha256) && input.report_sha256 === expectedSha && input.price_state === "NO_QUOTE";
export function parseV345Top20ViewModel(input: unknown, expectedReportSha256: string, nowMs = Date.now()): V345Top20ViewModel | null {
  if (!validHeader(input, VM_TOP20_SCHEMA, expectedReportSha256, nowMs) || !isRecord(input.coverage) || !Array.isArray(input.rows) || input.rows.length !== 20) return null;
  const cov = input.coverage;
  if (!["frozen_industry_layer_count", "screened_symbol_count", "sec_listing_identity_count", "annual_two_period_sec_bound_count"].every(k => isFiniteNum(cov[k])) || !isRealDay(cov.latest_annual_filed_at) || !isRealDay(cov.latest_annual_period_end) || !isUtc(cov.sec_identity_retrieved_at) || !isUtc(cov.sec_annual_retrieved_at)) return null;
  const seen = new Set<string>();
  for (let i = 0; i < 20; i++) {
    const r = input.rows[i];
    if (!isRecord(r) || r.rank !== i + 1 || !tickerStr(r.ticker) || seen.has(r.ticker) || !inRange(r.score, 0, 100) || !nonEmptyStr(r.original_layer) || !isFiniteNum(r.revenue_yoy) || !(r.net_income_margin === null || isFiniteNum(r.net_income_margin))
      || !positiveNum(r.annual_revenue_usd) || !positiveNum(r.prior_annual_revenue_usd) || !isRealDay(r.filed) || !isRealDay(r.period_end) || r.price_state !== "NO_QUOTE" || typeof r.has_option_card !== "boolean" || !isOptShard(r.option_shard) || r.has_option_card !== (r.option_shard !== null) || !isValidZh(r.name_zh)) return null;
    delIf(r, "est", !validTop20Est(r.est));
    if (isRecord(r.est)) { const e = r.est; cleanRules(e, [["rg", !(isFiniteNum(e.rg) && Math.abs(e.rg) < 100_000)], ["fy", !validRevFact(e.fy)], ["pp", !inRange(e.pp, 0, 100)], ["pw", !inInt(e.pw, 1, 1000)], ["pg", !validPxGrowth(e.pg)], ["pt", !validPot(e.pt)], ["oc", ![1, 2, 3].includes(e.oc)]]); delIf(e, "ph", !(validPxHold(e.ph) && e.pg !== undefined)); }
    cleanQuote(r); cleanBadges(r); cleanRowMx(r); seen.add(r.ticker);
  }
  cleanRules(input, [["rot", !validRotation(input.rot)], ["sc", !validTop20Score(input.sc)], ["r5", !cleanR5(input)], ["gt20", !validGlobalTop20(input.gt20)]]);
  return input as V345Top20ViewModel;
}
export function parseV345CompanyViewModel(input: unknown, expectedReportSha256: string, nowMs = Date.now()): V345CompanyViewModelShard | null {
  if (!validHeader(input, VM_COMPANY_SCHEMA, expectedReportSha256, nowMs) || !isUtc(input.sec_annual_retrieved_at) || !Number.isSafeInteger(input.shard_index) || input.shard_index < 0 || !Number.isSafeInteger(input.shard_count) || input.shard_count < 1 || input.shard_index >= input.shard_count || !isRecord(input.cards)) return null;
  for (const [key, c] of Object.entries(input.cards)) {
    if (!tickerStr(key) || !isRecord(c) || c.ticker !== key || !STATES.has(c.state) || c.price_state !== "NO_QUOTE" || typeof c.has_option_card !== "boolean" || !isOptShard(c.option_shard) || c.has_option_card !== (c.option_shard !== null) || !isValidZh(c.name_zh)
      || !(c.rank === null || inInt(c.rank, 1, 20)) || !(c.score === null || inRange(c.score, 0, 100)) || !(c.original_layer === null || nonEmptyStr(c.original_layer)) || !(c.annual_revenue_usd === null || positiveNum(c.annual_revenue_usd)) || !(c.prior_annual_revenue_usd === null || positiveNum(c.prior_annual_revenue_usd))) return null;
    delIf(c, "estimate_ladders", parseEstimateLadders(c.estimate_ladders) === null); cleanQuote(c); cleanDeep(c); cleanCardMx(c); cleanU4(c); cleanSerenity(c);
    if (c.state === "SEC_10K_TWO_YEAR_BOUND" && (!isFiniteNum(c.revenue_yoy) || !(c.net_income_margin === null || isFiniteNum(c.net_income_margin)) || !isRealDay(c.filed) || !isRealDay(c.period_end))) return null;
  }
  if (input.evicted !== undefined) {
    if (!isRecord(input.evicted)) return null;
    for (const [sym, row] of Object.entries(input.evicted)) {
      if (!(isRecord(row) && isRealDay(row.ev) && (row.rk == null || isFiniteNum(row.rk)) && (row.v == null || isFiniteNum(row.v)) && (row.n === undefined || typeof row.n === "string"))) delete input.evicted[sym];
      else cleanRules(row, [["rsn", !strRange(row.rsn, 40)], ["ec", !strRange(row.ec, 32)], ["ar", !strRange(row.ar, 40)], ["fl", !strRange(row.fl, 80)],
        ["yoy", !(row.yoy === null || inBounds(row.yoy))], ["sy", !(row.sy === null || inBounds(row.sy))], ["gm", !(row.gm === null || inBounds(row.gm))]]);
    }
  }
  return input as V345CompanyViewModelShard;
}
const validDeepEnvelope = (input: unknown, nowMs: number): input is Record<string, any> => { if (!isRecord(input) || input.schema !== VM_COMPANY_DEEP_SCHEMA || !isRealDay(input.as_of) || !isRecord(input.cards)) return false; const ms = Date.parse(input.as_of + "T00:00:00Z"); return ms <= nowMs + 86_400_000 && ms >= nowMs - DEEP_MAX_AGE_MS; };
export function parseV351CompanyDeep(input: unknown, nowMs = Date.now()): Record<string, V349Deep> | null {
  if (!validDeepEnvelope(input, nowMs)) return null; const out: Record<string, V349Deep> = {};
  for (const [t, dc] of Object.entries(input.cards)) { const h: { dc?: unknown } = { dc }; if (tickerStr(t)) cleanDeep(h); if (h.dc !== undefined) out[t] = h.dc as V349Deep; }
  return out;
}
export const parseV351CompanyDeepFor = (input: unknown, ticker: string, nowMs = Date.now()): V349Deep | null => { if (!validDeepEnvelope(input, nowMs) || !tickerStr(ticker)) return null; const h: { dc?: unknown } = { dc: input.cards[ticker] }; cleanDeep(h); return (h.dc as V349Deep | undefined) ?? null; };
const ORDER_FLOOR_LABEL = "預收款/合約負債(不是訂單)", ORDER_FLOOR_LABEL_V348 = "合約負債下限(非完整訂單)", ORDER_DEMAND_LABEL = "營收推估需求量(非已簽約訂單)";
const isBand = (b: unknown): b is EstimateBand => isRecord(b) && (b.pct === null || isFiniteNum(b.pct)) && Number.isSafeInteger(b.n) && (b.scope === null || typeof b.scope === "string") && typeof b.h === "string";
const isTriple = (t: unknown): t is [number, number, number] => Array.isArray(t) && t.length === 3 && t.every(inBounds) && (t[0] as number) <= (t[1] as number) && (t[1] as number) <= (t[2] as number);
const isPair = (c: unknown) => Array.isArray(c) && c.length === 2 && Number.isSafeInteger(c[0]) && Number.isSafeInteger(c[1]) && c[0] <= c[1];
function validPart(p: unknown, order: boolean): p is EstimatePart {
  if (!isRecord(p)) return false; if (p.lv === null) return strRange(p.reason, 60) && p.m12 === undefined;
  if (!inInt(p.lv, 1, 5) || !strRange(p.label, 40) || (!order && p.label.includes("訂單")) || (order && ((p.lv === 4 && p.label !== ORDER_FLOOR_LABEL && p.label !== ORDER_FLOOR_LABEL_V348) || (p.lv === 5 && p.label !== ORDER_DEMAND_LABEL)))) return false;
  return typeof p.ccy === "string" && CCY_RE.test(p.ccy) && positiveNum(p.m12) && positiveNum(p.m6) && (order || isFiniteNum(p.g12)) && isRealDay(p.as_of) && isBand(p.band);
}
export function parseEstimateLadders(b: unknown): EstimateLadders | null {
  if (!isRecord(b) || b.schema !== "estimate-ladders-v1" || !isRealDay(b.as_of) || !isRecord(b.cov) || !isPair(b.cov.rev) || !isPair(b.cov.ord) || !isPair(b.cov.px) || !validPart(b.rev, false) || !validPart(b.ord, true) || !isRecord(b.px)) return null;
  const px = b.px; if (px.v === null) { if (!strRange(px.reason, 60)) return null; } else if ((px.v !== "QUOTED" && px.v !== "無報價情境") || !isTriple(px.h6) || !isTriple(px.h12) || typeof px.label !== "string" || !isRealDay(px.as_of) || !isBand(px.band)) return null;
  if (isRecord(b.rev)) delIf(b.rev, "fy", !validRevFact(b.rev.fy)); if (isRecord(b.ord)) cleanRules(b.ord, [["cap", b.ord.cap !== true], ["hd", !["CAP", "INV", "MEM"].includes(String(b.ord.hd))]]);
  cleanRules(b, [["sc", !validCardScore(b.sc)], ["pg", !validPxGrowth(b.pg)], ["pot", !validPot(b.pot)], ["pk", b.pk !== 1], ["pe", !validPe(b.pe)],
    ["pp", !(Array.isArray(b.pp) && b.pp.length === 2 && inRange(b.pp[0], 0, 100) && Number.isSafeInteger(b.pp[1]) && b.pp[1] >= 1)]]);
  delIf(b, "ph", !(validPxHold(b.ph) && b.pg !== undefined));
  return JSON.stringify(b).includes("$") ? null : (b as unknown as EstimateLadders);
}
const SHORT = [[1e12, "T"], [1e9, "B"], [1e6, "M"], [1e3, "K"]] as const, amt = (v: number, ccy: string) => { const [div, u] = SHORT.find(([d]) => v >= d) ?? [1, ""]; return `${ccy} ${Number((v / div).toPrecision(3))}${u}`; };
const pctS = (v: number) => (v >= 0 ? "+" : "") + v + "%", SCOPE_TEXT: Record<string, string> = { own: "自身歷史", pool: "全體歷史" };
const scopeText = (s: string | null) => s === null ? "-" : s.startsWith("proxy_") ? "借用趨勢法回測" : SCOPE_TEXT[s] ?? s, bandText = (b: EstimateBand) => b.pct === null ? `±未定（${b.why ?? "回測不足"}）` : `±${b.pct}%（${b.h}回測 n=${b.n}，${scopeText(b.scope)}）`, methodName = (l: string) => l.replace(/\s*[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+/g, "").trim();
export function estimateLines(e: EstimateLadders): unknown[] {
  const out: unknown[] = [...sectionHead("預估（方法推估，非實績、非目標價）")];
  const part = (title: string, p: EstimatePart, cov: [number, number], growth: boolean) => {
    if (p.lv === null) { out.push(labelValue(title, p.fy ? factYoyText(p.fy) : `無預估：${p.reason}（覆蓋 ${cov[0]}/${cov[1]}）`, p.fy ? { weight: "bold" } : undefined)); return; }
    out.push(labelValue(title, `L${p.lv} ${methodName(p.label!)}`, { weight: "bold" }), footnote(`12M ${amt(p.m12!, p.ccy!)}${growth ? `（${pctS(p.g12!)}）` : ""}｜6M ${amt(p.m6!, p.ccy!)}${p.m6_note ? `（${p.m6_note}）` : ""}`), footnote(`as of ${p.as_of}｜${bandText(p.band!)}｜覆蓋 ${cov[0]}/${cov[1]}`));
  };
  part("營收預估", e.rev, e.cov.rev, true); part("訂單預估", e.ord, e.cov.ord, false);
  if (e.pp) out.push(uiText(ppText(e.pp[0]), "sm", T.ink, { weight: "bold" })); if (e.sc) out.push(...scoreLines(e.sc, e.rev.ccy ?? "")); return out;
}
const REV_TAG = ["", "財測", "共識", "趨勢", "歷史年增", "同層中位"], ORD_TAG = ["", "RPO", "公司指引", "同層RPO", ORDER_FLOOR_LABEL, ORDER_DEMAND_LABEL];
export const top20EstimateLine = (e: Top20Estimate): string => { const part = (t: readonly [number, string, number] | null, tags: string[]) => t ? `${amt(t[2], t[1])}（${tags[t[0]]}）` : "無預估", fact = !e.rev && e.fy, P = "12M預估｜"; return [fact ? factYoyText(e.fy!) : `${P}營收 ${part(e.rev, REV_TAG)}`, `${fact && e.ord ? P : ""}訂單 ${part(e.ord, ORD_TAG)}`, ...(e.pp === undefined ? [] : [ppText(e.pp)])].join("｜"); };
export const quoteLines = (x: { q?: V345Quote; nq?: string }, fallback: string): unknown[] => {
  const q = x.q; if (!q) return [labelValue("股價／報酬／市值", x.nq ? `無報價（${x.nq}）` : fallback)];
  const ret = (v: number | undefined) => v === undefined ? "未提供" : pctS(v);
  return [labelValue("收盤價", `${q.c} ${q.p}（${q.d}）`, { weight: "bold" }), labelValue("市值", q.mc === undefined ? "未提供" : amt(q.mc, "USD")), labelValue("報酬 6M／1Y", `${ret(q.r6)}／${ret(q.r1)}`), footnote("日收盤價，非即時；報酬依還原收盤計算；來源為非官方日線")];
};
const MOVE_TEXT = (m: string) => m === "NEW" ? "新進" : m === "=" ? "持平" : m.startsWith("+") ? `上升${m.slice(1)}` : `下降${m.slice(1)}`;
export const rotationLine = (rot: V345Rotation | undefined, ticker: string): string | null => { const e = rot?.co.find(c => c[0] === ticker); return !rot || !e ? null : `輪替榜 ${rot.q} #${e[1]}（${MOVE_TEXT(e[2])}）${e[3]}${rot.label ? `｜${rot.label}` : ""}`.replace(/評分|分數/g, "指標"); };
export const rotationIndustryLines = (rot: V345Rotation | undefined, industries: ReadonlyArray<{ industry_id: string; industry_name: string }>): string[] => !rot || rot.ind.length === 0 ? [] : [`產業輪替 ${rot.q}（季度重排，名次變動需達門檻）`, ...industries.map(i => { const e = rot.ind.find(r => r[0].toLowerCase() === String(i.industry_id).toLowerCase()); return `${i.industry_name.split(" (")[0]}：${e ? `輪替榜 #${e[2]}（${MOVE_TEXT(e[3])}）${e[4]}`.replace(/評分|分數/g, "指標") : "未列入輪替榜"}`; })];
const QUOTE_DISCLOSURE = "價格／報酬／市值：日收盤（非即時，非官方來源）", withQuoteDisclosure = (lines: string[], quoted: boolean) => lines.map(d => quoted && d === DISCLOSURE[0] ? QUOTE_DISCLOSURE : d);
const rowInput = (x: V345Top20ViewModelRow): Top20RowInput => ({ rank: x.rank, ticker: x.ticker, name: x.name_zh ? x.name_zh[0] : null, yoy: pctFmt(x.revenue_yoy, 1, true), orders: x.est?.ord ? amt(x.est.ord[2], x.est.ord[1]) : null, mx: x.mx, markers: badgeText(x.bd) ? badgeText(x.bd).split("｜") : [] });
interface RowTrim { pills: number; nameMax: number }
const summaryRow = (x: V345Top20ViewModelRow, trim: RowTrim) => [uiBox(top20RowLines(rowInput(x), trim), { spacing: "xs" })];
let PILL_FIXED: { pill: number; group: number } | undefined;
const pillFixed = () => PILL_FIXED ??= { pill: utf8Bytes(pill("")) - 2, group: utf8Bytes(rowBox([], { spacing: "xs" })) }, strBytes = (t: string) => utf8Bytes(t) + (t.match(/["\\]/g)?.length ?? 0) + 2;
function fitSummary(rows: readonly V345Top20ViewModelRow[], build: (trims: RowTrim[]) => unknown, budget: number): RowTrim[] {
  const trims: RowTrim[] = rows.map(() => ({ pills: Infinity, nameMax: Infinity })), pills = rows.map(x => top20Pills(rowInput(x)));
  const shown = (i: number) => Math.min(trims[i]!.pills, pills[i]!.length), nameLen = (i: number) => Math.min(trims[i]!.nameMax, rows[i]!.name_zh ? Array.from(rows[i]!.name_zh![0]).length : 0);
  const title = (i: number, max: number) => `${rows[i]!.rank}. ${rows[i]!.ticker}${rows[i]!.name_zh ? ` ${Array.from(rows[i]!.name_zh![0]).slice(0, max).join("")}` : ""}`;
  let est = utf8Bytes(build(trims)); const fixed = est > budget ? pillFixed() : undefined;
  const dropPill = (floor: number) => { let best = -1; for (let i = 0; i < rows.length; i++) if (shown(i) > floor && (best < 0 || shown(i) >= shown(best))) best = i; if (best < 0) return false; const n = shown(best); est -= fixed!.pill + strBytes(pills[best]![n - 1]!) - 2 + 1 + ((n - 1) % 3 === 0 ? fixed!.group : 0); trims[best]!.pills = n - 1; return true; };
  const shortenName = () => { let best = -1, bestLen = 0; for (let i = 0; i < rows.length; i++) if (nameLen(i) > 0 && nameLen(i) >= bestLen) { best = i; bestLen = nameLen(i); } if (best < 0) return false; const to = bestLen > 4 ? 4 : 0; est -= strBytes(title(best, bestLen)) - strBytes(title(best, to)); trims[best]!.nameMax = to; return true; };
  for (let round = 0; est > budget || round > 0; round++) { while (est > budget) if (!(dropPill(2) || shortenName() || dropPill(0))) throw new Error("TOP20_SUMMARY_OVER_BUDGET"); const exact = utf8Bytes(build(trims)); if (exact <= budget) break; if (round >= 2) throw new Error("TOP20_SUMMARY_OVER_BUDGET"); est = exact; }
  return trims;
}
export function buildTop20Bubbles(vm: V345Top20ViewModel): unknown[] {
  const c = vm.coverage, anyQuote = vm.rows.some(r => r.q !== undefined);
  const summaryOf = (trims: RowTrim[]) => bubble(uiBox([
    rowBox([chip("總覽"), uiText("SEC 財報成長｜已封存公開研究", "xs", T.headerMuted, { gravity: "center", flex: 1 })], { spacing: "md" }), uiText(top20Title(c.screened_symbol_count), "xxl", T.headerText, { weight: "bold" }),
    uiText(`本輪計算 ${vm.generated_at}`, "xs", T.headerSubtle), uiText(dataTimeText(vm.generated_at), "xs", T.headerSubtle, { wrap: true }), uiText(anyQuote ? "價格：各列日收盤（非即時）｜非投資建議" : "價格 無報價｜非投資建議", "xxs", T.headerMuted, { weight: "bold" })], { ...headerStyle, spacing: "md" }),
    paperBox([rowBox([kpiTile("候選", String(c.screened_symbol_count)), kpiTile("SEC 身分", String(c.sec_listing_identity_count)), kpiTile("雙年度可驗證", String(c.annual_two_period_sec_bound_count))]),
      labelValue("最新年度申報", c.latest_annual_filed_at, { weight: "bold" }), labelValue("財報所屬期末", c.latest_annual_period_end),
      footnote(`研究範圍：原 B8.2 ${c.frozen_industry_layer_count} 產業層，${c.screened_symbol_count} 候選；不代表整個美國股市。`), divider(),
      railTitle("榜單一覽 1–10", "營收 YoY｜2Y 年化；灰標＝訂單估、ROIC、負債比、FCF 率、預收款覆蓋、13F／ATM／併購／訂單消息；「—」＝無資料"),
      ...vm.rows.slice(0, 10).flatMap((x, i) => summaryRow(x, trims[i]!)), ...(vm.sc ? [footnote(top20ScoreLine(vm.sc))] : [])]),
    footBox([detailsButton("Top20 文字版", "Top20 文字"), detailsButton("宏觀產業分析", "宏觀產業分析"), menuAction("回功能選單", "選單"), disclosureLine([anyQuote ? "SEC 申報日不是行情日；報價為各列日收盤" : "SEC 申報日不是行情日；方法：只用 SEC 財報（不含股價）", ...withQuoteDisclosure(DISCLOSURE, anyQuote)])]));
  const summaryTailOf = (trims: RowTrim[]) => bubble(
    uiBox([rowBox([chip("總覽"), uiText("SEC 財報成長 Top20｜11–20", "xs", T.headerMuted, { gravity: "center", flex: 1 })], { spacing: "md" }), uiText(dataTimeText(vm.generated_at), "xxs", T.headerSubtle, { wrap: true })], { ...headerStyle, spacing: "sm" }),
    paperBox([railTitle("榜單一覽 11–20", "欄位同上一張；非投資建議"), ...vm.rows.slice(10).flatMap((x, i) => summaryRow(x, trims[i]!))]));
  const summary = summaryOf(fitSummary(vm.rows.slice(0, 10), summaryOf, TOP20_SUMMARY_BUDGET[0])), summaryTail = summaryTailOf(fitSummary(vm.rows.slice(10), summaryTailOf, TOP20_SUMMARY_BUDGET[1]));
  const rowBubbles = vm.rows.map(x => bubble(uiBox([
    rowBox([chip(`#${x.rank}`), uiText("SEC 財報成長 Top20", "xs", T.headerMuted, { gravity: "center", flex: 1 }), x.q ? chip(`收盤 ${x.q.d}`) : chip("無報價", T.cycleCaution, T.cycleCautionText)], { spacing: "md" }),
    uiText(x.name_zh ? `${x.ticker} ${x.name_zh[0]}` : x.ticker, "xxl", T.headerText, { weight: "bold" }), uiText(`原篩選層：${x.original_layer}`, "xs", T.headerSubtle), uiText(x.q ? "日收盤價（非即時）｜非投資建議" : "價格 無報價｜非投資建議", "xxs", T.headerMuted, { weight: "bold" })], { ...headerStyle, spacing: "md" }),
    paperBox([rowBox([kpiTile("年度營收 YoY", pctFmt(x.revenue_yoy, 1, true)), kpiTile("淨利率", x.net_income_margin === null ? "未提供" : pctFmt(x.net_income_margin, 1, true))]),
      labelValue("本年度營收", usdFmt(x.annual_revenue_usd), { weight: "bold" }), labelValue("上一年度營收", usdFmt(x.prior_annual_revenue_usd)),
      ...sectionHead("10-K 申報資料"), labelValue("10-K 申報日", x.filed), labelValue("財務期間終點", x.period_end),
      ...sectionHead("收盤報價"), ...quoteLines(x, x.est ? "無報價（無已核准即時報價；預估用日收盤 P/S）" : "無報價（無已核准來源）"),
      ...(rotationLine(vm.rot, x.ticker) ? [footnote(rotationLine(vm.rot, x.ticker)!)] : []), ...(x.bd ? [footnote(`標記：${badgeText(x.bd)}（公司分析內有附日期與來源的對應申報或揭露）`)] : []),
      ...(x.net_income_margin === null ? [footnote("淨利率：未取得相符 SEC 分子")] : []), ...(x.est ? [footnote(top20EstimateLine(x.est))] : [])]),
    footBox([...(x.has_option_card ? [detailsButton(`${x.ticker} 期權`, `${x.ticker} 期權`)] : []), detailsButton(`${x.ticker} 公司分析`, `Top20 公司 ${x.ticker}`),
      disclosureLine([`資料基準 ${c.sec_annual_retrieved_at}（擷取時間，非行情日期）`, ...withQuoteDisclosure(x.est ? DISCLOSURE.map(d => d === "不提供價格預測" ? "預估為方法推估，非實績，不提供價格預測" : d) : DISCLOSURE, x.q !== undefined)])])));
  return [summary, summaryTail, ...rowBubbles];
}
export function buildTop20FlexFromViewModel(vm: V345Top20ViewModel, options: { ux?: UxContext | false } = {}): LineOutboundMessage[] {
  if (options.ux) return buildTop20UxMessages(vm, options.ux);
  const priceTag = vm.rows.some(r => r.q !== undefined) ? "日收盤" : "無報價";
  const messages = packCarousels(buildTop20Bubbles(vm), i => i === 0 ? `${top20Title(vm.coverage.screened_symbol_count)}總覽｜${priceTag}｜非投資建議` : `SEC 財報成長 Top20 接續 ${i}｜${priceTag}｜非投資建議`, vm.generated_at);
  assertLineMessages(messages); return messages;
}
export function buildCompanyCardFromViewModel(shard: V345CompanyViewModelShard, rawSymbol: string, options: { hasOptionCard?: boolean; ux?: UxContext | false; row?: V345Top20ViewModelRow } = {}): LineOutboundMessage[] | null {
  const symbol = rawSymbol.toUpperCase(), card = hasOwn(shard.cards, symbol) ? shard.cards[symbol] : undefined; if (!card) return null;
  if (options.ux) return buildCompanyUxMessages(card, shard.generated_at, shard.sec_annual_retrieved_at, options.ux, options.hasOptionCard, options.row);
  const bound = card.state === "SEC_10K_TWO_YEAR_BOUND", hasOpt = options.hasOptionCard ?? card.has_option_card;
  const stateText = bound ? "兩年度 SEC 10-K 財報 accession 核對" : card.state === "SEC_IDENTITY_NO_BOUND_ANNUAL_FACTS" ? "有 SEC 掛牌身分，但缺可核對的兩期年度財報" : "無法確認本輪 SEC 美國上市身分；未補造公司財務。";
  const stateChip = bound ? "10-K 兩年度已核對" : card.state === "SEC_IDENTITY_NO_BOUND_ANNUAL_FACTS" ? "缺兩期財報" : "身分未確認";
  const header = uiBox([
    rowBox([chip(card.rank !== null ? `#${card.rank}/20` : "未入 Top20"), uiText("SEC 公司分析", "xs", T.headerMuted, { gravity: "center", flex: 1 }), chip(stateChip, bound ? T.paper : T.cycleCaution, bound ? T.onAccent : T.cycleCautionText)], { spacing: "md" }),
    uiText(card.name_zh ? `${symbol} ${card.name_zh[0]}` : symbol, "xxl", T.headerText, { weight: "bold" }), ...(card.exchange ? [uiText(card.exchange, "xs", T.headerSubtle)] : []),
    uiText(dataTimeText(shard.generated_at), "xs", T.headerSubtle, { wrap: true }), uiText(card.q ? "日收盤價（非即時）｜非投資建議" : "價格 無報價｜非投資建議", "xxs", T.headerMuted, { weight: "bold" })], { ...headerStyle, spacing: "md" });
  const body: unknown[] = [uiText("研究狀態：" + stateText, "xs", T.muted), ...(card.q || card.nq ? [...sectionHead("收盤報價"), ...quoteLines(card, "")] : [])];
  if (bound) {
    body.push(rowBox([kpiTile("年度營收 YoY", pctFmt(card.revenue_yoy!)), kpiTile("淨利率", card.net_income_margin == null ? "未取得" : pctFmt(card.net_income_margin))]));
    if (card.net_income_margin == null) body.push(footnote("毛利／淨利率資料：未取得相符 SEC 分子"));
    body.push(...sectionHead("10-K 申報資料"), labelValue("10-K 申報日", card.filed!, { weight: "bold" }), labelValue("財務期間終點", card.period_end!));
    if (card.rank !== null && card.annual_revenue_usd !== null && card.prior_annual_revenue_usd !== null && card.original_layer !== null) body.push(labelValue("本年度營收", usdFmt(card.annual_revenue_usd)), labelValue("上一年度營收", usdFmt(card.prior_annual_revenue_usd)), labelValue("原篩選層", card.original_layer));
    else body.push(footnote("本輪未進入 Top20；不能推論公司營收為零。"));
    body.push(footnote("原始證據：SEC companyfacts + submissions accession 雙年度匹配"));
  } else body.push(noticeBanner("caution", "缺資料≠零成長", card.estimate_ladders ? "沒有已核實訂單或價格；下方為方法推估。" : "不產生推測訂單或價格。"));
  body.push(...metricLines(card.mx), ...(card.estimate_ladders ? estimateLines(card.estimate_ladders) : []), ...deepLines(card.dc));
  const footer = footBox([...(hasOpt ? [detailsButton(`${symbol} 期權`, `${symbol} 期權`)] : []), detailsButton("Top20 排行", "Top20"),
    disclosureLine([`資料基準 ${shard.sec_annual_retrieved_at}（擷取時間，非行情日期）`, card.q ? QUOTE_DISCLOSURE : card.nq ? `股價／已實現報酬：無報價（${card.nq}）` : "股價／已實現報酬：無報價", card.estimate_ladders ? "預估為方法推估，非實績，不提供價格預測" : "不提供價格預測", "公開研究，非投資建議"])]);
  const messages: LineOutboundMessage[] = [{ type: "flex", altText: shortAltText(`SEC 公司分析 ${symbol}｜${stateChip}｜${card.q ? "日收盤" : "無報價"}｜非投資建議`, shard.generated_at), contents: { type: "carousel", contents: [bubble(header, paperBox(body), footer)] } }];
  assertLineMessages(messages); return messages;
}
const REPORT_SHA = new WeakMap<object, Promise<string | null>>(), SHARD_MEMO = new WeakMap<object, Map<number, Promise<V345CompanyViewModelShard | null>>>();
export function sealedReportSha(view: PublicSnapshotView): Promise<string | null> { let hit = REPORT_SHA.get(view); if (!hit) { hit = view.text(["v213:top20-report:latest"]).then(raw => raw === null ? null : sha256Hex(raw)); REPORT_SHA.set(view, hit); hit.catch(() => REPORT_SHA.delete(view)); } return hit; }
const canLoadVm = (v: PublicSnapshotView, key: string) => v.kind === "snapshot" && v.integrity === "sealed" && hasSealedManifestObject(v, "v213:top20-report:latest") && hasSealedManifestObject(v, key);
export async function loadSealedTop20ViewModel(view: PublicSnapshotView, nowMs = Date.now()): Promise<V345Top20ViewModel | null> {
  if (!canLoadVm(view, VM_TOP20_KEY)) return null; const sha = await sealedReportSha(view); return sha === null ? null : parseV345Top20ViewModel(await view.json<unknown>([VM_TOP20_KEY]), sha, nowMs);
}
export const companyShardCount = (view: PublicSnapshotView): number => { let n = 0; while (n < VM_COMPANY_SHARD_KEYS.length && hasSealedManifestObject(view, VM_COMPANY_SHARD_KEYS[n]!)) n++; return n; };
export function readCompanyShard(view: PublicSnapshotView, idx: number, expectedSha: string, nowMs: number): Promise<V345CompanyViewModelShard | null> {
  let memo = SHARD_MEMO.get(view); if (!memo) { memo = new Map(); SHARD_MEMO.set(view, memo); }
  let hit = memo.get(idx); if (!hit) { hit = view.json<unknown>([VM_COMPANY_SHARD_KEYS[idx]!]).then(raw => parseV345CompanyViewModel(raw, expectedSha, nowMs)); memo.set(idx, hit); hit.catch(() => memo!.delete(idx)); } return hit;
}
export async function loadSealedCompanyViewModelFor(view: PublicSnapshotView, rawSymbol: string, nowMs = Date.now()): Promise<{ shard: V345CompanyViewModelShard; card: V345CompanyCardViewModel } | null> {
  if (!canLoadVm(view, VM_COMPANY_KEY)) return null; const expectedSha = await sealedReportSha(view); if (expectedSha === null) return null;
  const symbol = rawSymbol.toUpperCase(), count = companyShardCount(view), first = companyShardOf(symbol, Math.max(count, 1));
  for (const idx of [first, ...Array.from({ length: count }, (_, i) => i).filter(i => i !== first)]) {
    const shard = await readCompanyShard(view, idx, expectedSha, nowMs); if (!shard) return null;
    if (hasOwn(shard.cards, symbol)) {
      const card = shard.cards[symbol]!; if (card.dc !== undefined || !hasSealedManifestObject(view, VM_COMPANY_DEEP_KEY)) return { shard, card };
      const dc = parseV351CompanyDeepFor(await view.json<unknown>([VM_COMPANY_DEEP_KEY]).catch(() => null), symbol, nowMs); if (!dc) return { shard, card };
      const joined = { ...card, dc }; return { shard: { ...shard, cards: { ...shard.cards, [symbol]: joined } }, card: joined };
    }
    if (shard.shard_count <= 1 || (shard.route === VM_COMPANY_ROUTE && shard.shard_count === count)) break;
  }
  return null;
}
export async function loadSealedEvictedFor(view: PublicSnapshotView, rawSymbol: string, nowMs = Date.now()): Promise<(V345EvictedRow & { symbol: string }) | null> {
  if (!canLoadVm(view, VM_COMPANY_KEY)) return null; const expectedSha = await sealedReportSha(view), symbol = rawSymbol.toUpperCase(); if (expectedSha === null) return null;
  const shard = await readCompanyShard(view, companyShardOf(symbol, Math.max(companyShardCount(view), 1)), expectedSha, nowMs), row = shard?.evicted && hasOwn(shard.evicted, symbol) ? shard.evicted[symbol] : undefined;
  if (!row) return null; const age = (nowMs - Date.parse(row.ev + "T00:00:00Z")) / 86_400_000; return age >= -1 && age <= EVICTED_KEEP_DAYS + 1 ? { symbol, ...row } : null;
}