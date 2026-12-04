/** Covered-call, CSP and collar validator and LINE card builder (mirror of validate_covered_call_cycle). */
import { type LineOutboundMessage } from "../line-messages";
import { splitLineText } from "../core";
import { sourceZh } from "./source-labels";
import { formatVisibleMoment } from "./line-formatters";
import { OPTIONS_MAX_AGE_DEFAULT_MS } from "./options-max-age";
import { effectiveDays, dayMs, exchangeDate, expiryDayOpen, MONTHLY_DTE_BUCKET, monthlyRuleConsistent, usRegularSessionOpen, WEEKLY_DTE_BUCKET, weeklyWeekFor, DELTA_MODEL_BASES, type MonthlyRule, type WeeklyWeek } from "./option-recommendation-rules";
import { admitPublicOption, OptionRightsNotAdmittedError } from "./public-options-admission";
import { validHistoricalVolatility, type HistoricalVolatility } from "./historical-volatility";
import { isSideCycleDeltaModel, validSideCycleDeltaModel, parseSideDeltaModel, sideModelLegConsistent, type SideCycleDeltaModel } from "./option-delta-side-model";
import { LINE_THEME as T, accentHeading, altSummary, bubble, chip, detailsButton, divider, footerStyle, footnote, menuAction, productHeader, rowBox, uiBox, uiText } from "./line-theme";
import { closeTo, dayUtcMs, flexCarousel, hasExactKeys, hasOwn, inInt, inRange, isFiniteNum, isRecord, isUtcIso, nonEmptyStr, positiveNum, textMessages } from "./shared-kit";
export interface DeltaModel { basis: "QUOTE_IMPLIED" | "HISTORICAL_VOL"; sigma: number; iv_bid: number; iv_ask: number }
export interface CoveredCallSuggestion { role: "HIGH_STRIKE" | "MIDDLE" | "BALANCED"; strike: number; bid: number; ask: number | null; mid: number | null; limit_price: number; premium_per_contract: number; period_yield: number; annualized_yield: number; upside_to_strike: number; delta: number | null; iv: number | null; oi: number | null; volume: number | null; spread_pct: number | null; delta_basis: DeltaModel["basis"] }
export const PREVIOUS_SESSION_BASIS = "previous_session_last", PREVIOUS_SESSION_MAX_AGE_MS = 4 * 86_400_000, ANNUALIZE_MIN_DTE = 7;
export const CONSERVATIVE_DELTA_BAND = [0.20, 0.30] as const, PROTECTIVE_PUT_DELTA_BAND = [0.05, 0.25] as const;
export const STRATEGY_DEGRADED_TEXT = "報價未通過驗證", OPERATOR_ACCEPTED_NOTICE_ZH = "依營運者決定顯示；本資料未取得再散布授權。";
export const BASIS_ZH = { QUOTE_IMPLIED: "買賣報價 IV 模型", HISTORICAL_VOL: "逐腿歷史波動率模型", QUOTED_IV: "來源 IV 模型", QUOTED: "來源 Delta" } as const;
export { isUtcIso as isValidUtcIsoInstant };
export interface StrategyLeg { strike: number; bid: number | null; ask: number | null; limit_price: number; delta: number; delta_basis: DeltaModel["basis"] }
export interface SellStrategyLeg extends StrategyLeg { bid: number }
export interface BuyStrategyLeg extends StrategyLeg { ask: number }
export interface CspItem extends SellStrategyLeg { role: "CONSERVATIVE" | "BALANCED"; premium_per_contract: number; cash_required: number; annualized_yield: number; breakeven: number; downside_buffer: number }
export interface CollarItem { role: "CONSERVATIVE" | "BALANCED"; call: SellStrategyLeg; net_premium_per_share: number; max_loss_per_share: number; max_gain_per_share: number; break_even: number; worst_case_net_per_share: number }
export interface StrategyLabel { rights_status: string; provider_id: string; quote_basis: string; timestamp: string }
export interface StrategyUnavailable { unavailable: string }
export type CspBlock = ({ suggestions: CspItem[] } & StrategyLabel) | StrategyUnavailable;
export type CollarBlock = ({ put: BuyStrategyLeg; items: CollarItem[] } & StrategyLabel) | StrategyUnavailable;
export interface CycleStrategies { cc?: StrategyUnavailable; csp?: CspBlock; collar?: CollarBlock }
export interface MonthlyQuoteObservation { kind: "TWO_SIDED" | "NO_TWO_SIDED"; strike: number; bid: number | null; ask: number | null; last: number | null; annualized_yield: number | null; oi: number | null; volume: number | null }
export interface CoveredCallCycle { ticker: string; strategy: "COVERED_CALL"; expiry: string; dte: number; spot: number; currency: "USD" | "SEK"; multiplier: 100; quote_basis: "delayed" | typeof PREVIOUS_SESSION_BASIS; timestamp: string; source: string; provenance: string; rights_status: string; provider_id?: string; jurisdiction?: string; venue?: string; instrument_kind?: string; publication_scope?: string; suggestions: CoveredCallSuggestion[]; strategies?: CycleStrategies; quote_observation?: MonthlyQuoteObservation; middle_suggestion?: CoveredCallSuggestion; asof_date?: string; weekly_week?: WeeklyWeek; source_quote_date?: string; historical_volatility?: HistoricalVolatility; delta_model?: DeltaModel | SideCycleDeltaModel; monthly_rule?: MonthlyRule }
const DELTA_BASES = new Set<string>([...DELTA_MODEL_BASES, "QUOTED", "QUOTED_IV"]), MAX_HIGH_STRIKE_DELTA = 0.20, DELTA_BAND_TOLERANCE = 0.0005, PERIOD_DTE: Record<string, readonly [number, number]> = { weekly: WEEKLY_DTE_BUCKET, monthly: MONTHLY_DTE_BUCKET };
const HV_KEYS = ["ticker", "currency", "hv20", "hv60", "observations", "start_date_20", "start_date_60", "asof_date", "source_url", "source_sha256", "price_basis"] as const;
const OBS_KEYS = ["kind", "strike", "bid", "ask", "last", "annualized_yield", "oi", "volume"] as const, STRATEGY_NAMES = ["cc", "csp", "collar"] as const, LABEL_KEYS = ["rights_status", "provider_id", "quote_basis", "timestamp"] as const, LEG_KEYS = ["strike", "bid", "ask", "limit_price", "delta", "delta_basis"] as const;
const CSP_KEYS = [...LEG_KEYS, "role", "premium_per_contract", "cash_required", "annualized_yield", "breakeven", "downside_buffer"] as const, COLLAR_KEYS = ["role", "call", "net_premium_per_share", "max_loss_per_share", "max_gain_per_share", "break_even", "worst_case_net_per_share"] as const;
const finFields = (o: Record<string, any>, ks: readonly string[]) => ks.every(k => isFiniteNum(o[k])), closePairs = (xs: ReadonlyArray<readonly [number, number, number?]>) => xs.every(([a, b, t]) => closeTo(a, b, t)), sameCent = (n: number) => Math.round(n * 100) / 100 === n;
const validLimitQuote = (bid: unknown, ask: unknown, limit: unknown, buy: boolean, modelBased = false) => {
  if (!positiveNum(limit) || !positiveNum(bid) || !isFiniteNum(ask) || bid > ask || limit < bid || limit > ask) return false;
  const mid = bid / 2 + ask / 2; return buy ? (modelBased ? limit <= mid + 1e-9 : limit >= mid - 1e-9 && limit <= ask) : limit <= mid + 1e-9;
};
const hasHistoricalEvidence = (c: Record<string, unknown>) => hasOwn(c, "historical_volatility") && typeof c.ticker === "string" && typeof c.currency === "string" && isUtcIso(c.timestamp) && validHistoricalVolatility(c.historical_volatility, c.ticker, c.currency, exchangeDate(Date.parse(c.timestamp), c.currency === "SEK" ? "STOCKHOLM" : "US"));
const cycleDeltaModel = (c: Record<string, unknown>): SideCycleDeltaModel | null => isSideCycleDeltaModel(c.delta_model) && validSideCycleDeltaModel(c.delta_model, hasHistoricalEvidence(c) ? c.historical_volatility as HistoricalVolatility : undefined) ? c.delta_model : null;
const cycleLegConsistent = (item: Record<string, unknown>, model: DeltaModel | SideCycleDeltaModel, c: Record<string, any>, put: boolean, band?: readonly [number, number], buy = false) =>
  isSideCycleDeltaModel(model) && sideModelLegConsistent(item, model, hasHistoricalEvidence(c) ? c.historical_volatility as HistoricalVolatility : undefined, c.spot, c.dte, put, band, buy);
function validMonthlyQuoteObservation(raw: unknown, c: Record<string, any>): raw is MonthlyQuoteObservation {
  if (!isRecord(raw) || !hasExactKeys(raw, OBS_KEYS) || !["TWO_SIDED", "NO_TWO_SIDED"].includes(String(raw.kind)) || !isFiniteNum(raw.strike) || raw.strike <= c.spot || !sameCent(raw.strike) || !inInt(c.dte, 0, 60)
    || ["oi", "volume"].some(k => raw[k] !== null && !(Number.isInteger(raw[k]) && raw[k] >= 0))) return false;
  const two = raw.kind === "TWO_SIDED", quote = two ? raw.bid : raw.last;
  if (two ? (!positiveNum(raw.bid) || !isFiniteNum(raw.ask) || raw.ask < raw.bid || raw.last !== null) : (raw.bid !== null || raw.ask !== null || (raw.last !== null && !positiveNum(raw.last)))) return false;
  return quote === null ? raw.annualized_yield === null : isFiniteNum(raw.annualized_yield) && closeTo(raw.annualized_yield, quote / c.spot * 365 / effectiveDays(c.dte));
}
/** Validate a covered-call cycle (with optional previous-session carry-forward and shared HV). */
export function validateCoveredCallCycle(raw: unknown, now?: number, documentGeneratedAt?: string, period?: "weekly" | "monthly",
  options?: { readonly allowPreviousSession?: boolean; readonly sharedHistory?: unknown; readonly maxAgeMs?: number }): CoveredCallCycle | null {
  if (!raw || typeof raw !== "object") return null;
  const orig = raw as Record<string, any>, hist = orig.historical_volatility, shared = options?.sharedHistory, compact = hist === "@" ? shared : hist;
  if ((hist === "@" && !Array.isArray(shared)) || (Array.isArray(compact) && compact.length !== HV_KEYS.length)) return null;
  const c = Array.isArray(compact) ? { ...orig, historical_volatility: Object.fromEntries(HV_KEYS.map((k, i) => [k, compact[i]])) } : orig;
  const carried = c.quote_basis === PREVIOUS_SESSION_BASIS && options?.allowPreviousSession === true;
  if (c.strategy !== "COVERED_CALL" || (c.currency !== "USD" && c.currency !== "SEK") || c.multiplier !== 100 || (c.quote_basis !== "delayed" && !carried) || typeof c.ticker !== "string" || !/^[A-Z0-9.\- ]{1,16}$/.test(c.ticker)
    || typeof c.expiry !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(c.expiry) || !inInt(c.dte, 0, 60) || !positiveNum(c.spot) || typeof c.source !== "string" || typeof c.provenance !== "string" || !c.provenance.startsWith("https://")
    || !isUtcIso(c.timestamp) || !Array.isArray(c.suggestions) || c.suggestions.length > 2 || (carried && (!isFiniteNum(now) || c.currency !== "USD" || typeof c.asof_date !== "string"))) return null;
  const rowTime = Date.parse(c.timestamp), venue = c.currency === "SEK" ? "STOCKHOLM" : "US";
  if (isFiniteNum(now) && (now - rowTime > (carried ? PREVIOUS_SESSION_MAX_AGE_MS : (options?.maxAgeMs ?? OPTIONS_MAX_AGE_DEFAULT_MS)) || rowTime - now > 300_000 || (carried && !usRegularSessionOpen(rowTime)))) return null;
  if (typeof documentGeneratedAt === "string" && documentGeneratedAt.length > 0) { const docTime = Date.parse(documentGeneratedAt); if (Number.isFinite(docTime) && rowTime - docTime > 300_000) return null; }
  if (period && PERIOD_DTE[period] && !inInt(c.dte, PERIOD_DTE[period][0], PERIOD_DTE[period][1])) return null;
  const expiryMs = dayUtcMs(c.expiry); if (expiryMs === null) return null;
  if (isFiniteNum(now)) {
    const dayDiff = Math.round((expiryMs - Date.parse(`${new Date(now).toISOString().slice(0, 10)}T00:00:00Z`)) / 86_400_000);
    if (dayDiff < 0) return null;
    if (carried) { const today = exchangeDate(now, "US"); if (c.expiry < today || (c.expiry === today && !expiryDayOpen(now, "US"))) return null; }
    else if ((c.dte === 0 && !expiryDayOpen(now, venue)) || Math.abs(dayDiff - c.dte) > 1) return null;
  }
  const asofMs = c.asof_date == null ? null : dayMs(c.asof_date);
  if (c.asof_date != null) {
    if (asofMs === null || Math.round((expiryMs - asofMs) / 86_400_000) !== c.dte || Math.abs(asofMs - Date.parse(`${new Date(rowTime).toISOString().slice(0, 10)}T00:00:00Z`)) > 86_400_000) return null;
    const expectedWeek = weeklyWeekFor(c.expiry, c.asof_date); if ((period === "weekly" && expectedWeek === null) || (c.weekly_week != null && c.weekly_week !== expectedWeek)) return null;
  }
  if (hasOwn(c, "source_quote_date")) {
    const sourceDay = dayUtcMs(c.source_quote_date), captureDay = dayMs(exchangeDate(rowTime, venue));
    if (sourceDay === null || captureDay === null || sourceDay > captureDay || captureDay - sourceDay > 4 * 86_400_000 || (asofMs !== null && sourceDay > asofMs) || (isFiniteNum(now) && (c.source_quote_date as string) > exchangeDate(now, venue))) return null;
  }
  if (hasOwn(c, "historical_volatility") && !hasHistoricalEvidence(c)) return null;
  const model = cycleDeltaModel(c);
  if ((hasOwn(c, "delta_model") && model === null) || (c.weekly_week != null && ((c.weekly_week !== "CURRENT" && c.weekly_week !== "NEXT") || period === "monthly"))
    || (c.monthly_rule != null && (period === "weekly" || typeof c.monthly_rule !== "string" || !monthlyRuleConsistent(c.expiry, c.monthly_rule))) || hasOwn(c, "monthly_nonstandard")
    || (period === "monthly" && !(monthlyRuleConsistent(c.expiry, "THIRD_FRIDAY") || (typeof c.monthly_rule === "string" && monthlyRuleConsistent(c.expiry, c.monthly_rule))))) return null;
  const roles = c.suggestions.map((i: any) => i?.role).join(","); if (roles !== "" && roles !== "HIGH_STRIKE" && roles !== "HIGH_STRIKE,BALANCED") return null;
  const itemValid = (item: any): boolean => {
    if (!item || typeof item !== "object" || !finFields(item, ["strike", "bid", "limit_price", "premium_per_contract", "period_yield", "annualized_yield", "upside_to_strike"]) || !(item.strike > c.spot) || !sameCent(item.strike)
      || !validLimitQuote(item.bid, item.ask, item.limit_price, false) || !isFiniteNum(item.mid) || !closePairs([[item.mid, item.bid / 2 + item.ask / 2], [item.premium_per_contract, item.limit_price * 100, 0.005 + 1e-9],
        [item.period_yield, item.limit_price / c.spot], [item.annualized_yield, item.limit_price / c.spot * 365 / effectiveDays(c.dte)], [item.upside_to_strike, item.strike / c.spot - 1]])) return false;
    if ((item.delta != null && !inRange(item.delta, 0, 1)) || (item.role === "HIGH_STRIKE" && !(isFiniteNum(item.delta) && item.delta <= MAX_HIGH_STRIKE_DELTA))
      || (item.delta_basis != null && !DELTA_BASES.has(item.delta_basis)) || model === null || !cycleLegConsistent(item, model, c, false, item.role === "HIGH_STRIKE" ? [0, MAX_HIGH_STRIKE_DELTA] : undefined) || (item.iv != null && !positiveNum(item.iv))) return false;
    return ["oi", "volume", "spread_pct"].every(k => item[k] == null || (isFiniteNum(item[k]) && item[k] >= 0));
  };
  if (!c.suggestions.every(itemValid) || (c.suggestions.length === 2 && !(c.suggestions[0].strike > c.suggestions[1].strike))) return null;
  if (c.middle_suggestion != null && (c.suggestions.length !== 2 || c.middle_suggestion.role !== "MIDDLE" || !itemValid(c.middle_suggestion) || !(c.suggestions[0].strike > c.middle_suggestion.strike && c.middle_suggestion.strike > c.suggestions[1].strike))) return null;
  if (c.quote_observation !== undefined) {
    if (period !== "monthly" || c.suggestions.length !== 0 || c.middle_suggestion !== undefined || !validMonthlyQuoteObservation(c.quote_observation, c)) return null;
    if (c.strategies === undefined) return c as CoveredCallCycle;
    const kept = sanitizeStrategies(c, true); return kept == null ? null : { ...c, strategies: kept } as CoveredCallCycle;
  }
  const strategies = sanitizeStrategies(c);
  if (strategies === null) return null;
  if (strategies === undefined) { if (c.suggestions.length === 0) return null; if (c.strategies === undefined) return c as CoveredCallCycle; const { strategies: _dropped, ...rest } = c; return rest as CoveredCallCycle; }
  return { ...c, strategies } as CoveredCallCycle;
}
const validRoles = (items: any[]) => items.length === 1 ? items[0]?.role === "CONSERVATIVE" : items.length === 2 && items[0]?.role === "CONSERVATIVE" && items[1]?.role === "BALANCED";
const unavailableValid = (b: unknown): b is StrategyUnavailable => isRecord(b) && hasExactKeys(b, ["unavailable"]) && nonEmptyStr(b.unavailable, 200);
function legValid(leg: unknown, spot: number, kind: { buy: boolean; put: boolean; band: readonly [number, number] }, model: DeltaModel | SideCycleDeltaModel, c: Record<string, any>): boolean {
  if (!isRecord(leg) || !LEG_KEYS.every(k => hasOwn(leg, k)) || !finFields(leg, ["strike", "limit_price", "delta"]) || !(kind.put ? leg.strike > 0 && leg.strike < spot : leg.strike > spot && spot > 0) || !sameCent(leg.strike)
    || !validLimitQuote(leg.bid, leg.ask, leg.limit_price, kind.buy, typeof model === "string" && leg.delta_basis === "HISTORICAL_VOL") || !cycleLegConsistent(leg, model, c, kind.put, kind.band, kind.buy)
    || !(leg.delta > 0 && leg.delta <= 1) || !(leg.delta >= kind.band[0] - DELTA_BAND_TOLERANCE && leg.delta <= kind.band[1] + DELTA_BAND_TOLERANCE)) return false;
  return typeof leg.delta_basis === "string" && DELTA_BASES.has(leg.delta_basis);
}
function labelValid(b: Record<string, any>, c: Record<string, any>, itemsKey: string, extra: readonly string[] = []): any[] | null {
  if (!hasExactKeys(b, [itemsKey, ...extra, ...LABEL_KEYS]) || LABEL_KEYS.some(k => (b[k] ?? null) !== (c[k] ?? null))) return null;
  const items = b[itemsKey]; return Array.isArray(items) && (items.length === 1 || items.length === 2) && items.every(isRecord) && validRoles(items) ? items : null;
}
function strategyBlockValid(name: "csp" | "collar", b: unknown, c: Record<string, any>): boolean {
  if (unavailableValid(b)) return true;
  if (!isRecord(b) || "unavailable" in b || !isFiniteNum(c.spot) || !Number.isInteger(c.dte) || c.dte < 0) return false;
  const spot: number = c.spot, days = effectiveDays(c.dte), model = cycleDeltaModel(c); if (model === null) return false;
  if (name === "csp") {
    const items = labelValid(b, c, "suggestions"); if (!items) return false;
    for (const i of items) if (!hasExactKeys(i, CSP_KEYS) || !legValid(i, spot, { buy: false, put: true, band: CONSERVATIVE_DELTA_BAND }, model, c)
      || !finFields(i, ["premium_per_contract", "cash_required", "annualized_yield", "breakeven", "downside_buffer"])
      || !closePairs([[i.premium_per_contract, i.limit_price * 100, 0.005 + 1e-9], [i.cash_required, i.strike * 100], [i.annualized_yield, i.limit_price / i.strike * 365 / days], [i.breakeven, i.strike - i.limit_price], [i.downside_buffer, 1 - i.strike / spot]])) return false;
    return items.length === 1 || items[1].strike > items[0].strike;
  }
  const items = labelValid(b, c, "items", ["put"]); if (!items || !isRecord(b.put) || !hasExactKeys(b.put, LEG_KEYS) || !legValid(b.put, spot, { buy: true, put: true, band: PROTECTIVE_PUT_DELTA_BAND }, model, c)) return false;
  const put = b.put as BuyStrategyLeg;
  for (const i of items) {
    if (!hasExactKeys(i, COLLAR_KEYS) || !isRecord(i.call) || !hasExactKeys(i.call, LEG_KEYS) || !legValid(i.call, spot, { buy: false, put: false, band: CONSERVATIVE_DELTA_BAND }, model, c)) return false;
    const call = i.call as SellStrategyLeg, net = call.limit_price - put.limit_price;
    if (!finFields(i, ["net_premium_per_share", "max_loss_per_share", "max_gain_per_share", "break_even", "worst_case_net_per_share"])
      || !closePairs([[i.net_premium_per_share, net], [i.max_loss_per_share, spot - put.strike - net], [i.max_gain_per_share, call.strike - spot + net], [i.break_even, spot - net], [i.worst_case_net_per_share, call.bid - put.ask]])) return false;
  }
  return items.length === 1 || items[1].call.strike < items[0].call.strike;
}
function sanitizeStrategies(c: Record<string, unknown>, validatedObs = false): CycleStrategies | null | undefined {
  const raw = c.strategies; if (!isRecord(raw)) return undefined; if (!Array.isArray(c.suggestions)) return null;
  const kept: Record<string, unknown> = {};
  for (const name of STRATEGY_NAMES) { if (!hasOwn(raw, name)) continue; const b = raw[name]; if (name === "cc") { if (unavailableValid(b)) kept.cc = b; continue; } kept[name] = strategyBlockValid(name, b, c) ? b : { unavailable: STRATEGY_DEGRADED_TEXT }; }
  if (Object.keys(kept).length === 0) return undefined;
  const noCc = c.suggestions.length === 0; if ((noCc && !isRecord(kept.cc)) || (!noCc && "cc" in kept)) return null;
  const real = (n: "csp" | "collar") => isRecord(kept[n]) && !("unavailable" in kept[n]);
  return noCc && !validatedObs && !real("csp") && !real("collar") ? null : kept as CycleStrategies;
}
const money = (v: number, cur: string) => cur === "USD" ? `$${v.toFixed(2)}` : `${v.toFixed(2)} ${cur}`, pct = (v: number, digits = 1) => `${(v * 100).toFixed(digits)}%`;
const quoteMoneyExact = (v: number | null, cur: string, calc = false) => { if (v === null) return "未提供"; const s = calc ? Number(v.toPrecision(15)) : v, amt = sameCent(s) ? s.toFixed(2) : String(s); return cur === "USD" ? `$${amt}` : `${amt} ${cur}`; };
const sourceObservationZh = (c: CoveredCallCycle) => `來源頁報價觀察日期 ${c.source_quote_date ?? "未提供"}（非本卡試算現價之觀察日期）；${c.source_quote_date && c.source.startsWith("Nasdaq US option chain") ? "來源 lastTrade 指正股／asOf 指報價表；不代表期權腿成交時間；" : ""}本卡試算現價及各期權腿的觀察時間未提供`;
const quoteMid = (b: number | null, a: number | null) => b === null || a === null ? null : b / 2 + a / 2;
const liquidityZh = (b: number | null, a: number | null) => { const m = quoteMid(b, a); if (b === null || a === null || m === null) return "流動性警示：單邊報價；中價／價差無法計算"; const sp = (a - b) / m; return `價差占中價 ${pct(sp, 0)}${sp > 0.25 ? "；流動性警示：價差寬，限價可能無法成交" : ""}`; };
const countZh = (v: number | null | undefined) => isFiniteNum(v) ? String(v) : "未提供";
function deltaBasisZh(c: CoveredCallCycle): string | null {
  const parsed = typeof c.delta_model === "string" ? parseSideDeltaModel(c.delta_model) : null; if (!parsed) return null;
  const lines: string[] = [];
  for (const [k, label] of [["calls", "買權"], ["puts", "賣權"]] as const) {
    const [basis, skipped, ex] = parsed[k]; if (basis === null) continue;
    if (basis === "HISTORICAL_VOL") { const h = c.historical_volatility; if (!h) return null; lines.push(`${label} Delta 採歷史波動率模型：20日HV20 ${pct(h.hv20, 2)}、60日HV60 ${pct(h.hv60, 2)}；各腿依其 Bid／Ask 隱含波動率上下界限制；截至 ${h.asof_date}，估算非成交保證`); }
    else lines.push(`${label} Delta 採報價隱含模型：依來源波動率、來源 Delta 或逐腿雙邊中價推算`);
    if (ex !== null) lines.push(`${label} 已個別跳過 ${skipped} 筆不適格腿，其中履約價 ${ex} 的 Delta 非單調；其餘腿保留`);
  }
  return lines.join("；");
}
const ROLE = { HIGH_STRIKE: "高履約價（不易被賣掉）", MIDDLE: "中間型（權利金與被指派機率居中）", BALANCED: "平衡型（收較多權利金）" } as const, ORDINAL_ZH = ["一", "二", "三"] as const;
const displayTiers = (c: CoveredCallCycle) => { const [h, b] = c.suggestions; return h ? [h, ...(c.middle_suggestion ? [c.middle_suggestion] : []), ...(b ? [b] : [])] : []; };
const weekNoteZh = (c: CoveredCallCycle, combined = false) => c.weekly_week === "CURRENT" ? "本週到期" : c.weekly_week === "NEXT" ? (combined ? `本週已無剩餘週選；下週最早到期日即標準月選 ${c.expiry}，與每月期權為同一合約` : "本週已無剩餘週選，顯示下週最早到期日")
  : c.monthly_rule === "HOLIDAY_SHIFT" ? "該月第三個星期五無到期日，顯示當週最後一個上市到期日" : c.monthly_rule === "LATER_LISTED" ? "本月標準月選已到期或未上市，顯示下一個標準月選" : null;
export const previousSessionLabelZh = (captureIso: string) => {
  const parts = new Intl.DateTimeFormat("en-CA", { timeZone: "America/New_York", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).formatToParts(new Date(Date.parse(captureIso)));
  const p = (t: string) => parts.find(i => i.type === t)!.value; return `前一交易時段最後報價（${p("year")}-${p("month")}-${p("day")} ${p("hour")}:${p("minute")} 美東）；開盤後價格會變動`;
};
const NO_STRAT = "封存資料未提供此策略的篩選結果；無法判定賣權鏈或報價是否可用", CSP_TITLE = "現金擔保賣權（備足現金賣出賣權）", COLLAR_TITLE = "領口策略（持股＋買保護賣權＋賣買權）", CC_TITLE = "備兌買權（持股賣出買權）";
type CspData = Extract<CspBlock, { suggestions: CspItem[] }>; type CollarData = Extract<CollarBlock, { items: CollarItem[] }>; type Shown<T> = { block: T } | { none: string };
const stratShown = <K extends "csp" | "collar">(c: CoveredCallCycle, k: K): Shown<K extends "csp" ? CspData : CollarData> => { const b = c.strategies?.[k]; return !b ? { none: NO_STRAT } : "unavailable" in b ? { none: b.unavailable } : { block: b as any }; };
const ccNone = (c: CoveredCallCycle) => c.strategies?.cc?.unavailable ?? "本輪沒有符合條件的備兌買權", legDeltaZh = (l: StrategyLeg) => `Delta ${l.delta.toFixed(2)}（約 ${Math.round(l.delta * 100)}%，${BASIS_ZH[l.delta_basis]}）`;
const bidAskZh = (l: Pick<StrategyLeg, "bid" | "ask">, cur: string) => `Bid ${quoteMoneyExact(l.bid, cur)}／中價 ${quoteMoneyExact(quoteMid(l.bid, l.ask), cur, true)}／Ask ${quoteMoneyExact(l.ask, cur)}`;
const tierNameZh = (role: string) => role === "CONSERVATIVE" ? "保守型（Delta 約 0.20 起）" : "平衡型（收較多權利金）", signedMoney = (v: number, cur: string) => `${v < 0 ? "-" : "+"}${money(Math.abs(v), cur)}`, signedPct = (v: number) => `${v < 0 ? "-" : "+"}${pct(Math.abs(v))}`, perContract = (v: number) => v * 100;
const annualizes = (c: CoveredCallCycle) => c.dte >= ANNUALIZE_MIN_DTE, annualOf = (period: number, c: CoveredCallCycle) => period * 365 / effectiveDays(c.dte), noAnnualZh = (c: CoveredCallCycle) => `${c.dte === 0 ? "今日到期" : `剩 ${c.dte} 天`}，不年化`;
const shortPeriodNoticeZh = (dte: number) => dte >= 0 && dte < ANNUALIZE_MIN_DTE ? `${dte === 0 ? "今日到期" : `距到期僅 ${dte} 天`}：只列期間報酬，不換算年化（天數太短，年化數字無法重複）。` : null;
const yieldZh = (p: number, c: CoveredCallCycle) => annualizes(c) ? `期間報酬 ${pct(p, 2)}｜年化 ${pct(annualOf(p, c))}` : `期間報酬 ${pct(p, 2)}（${noAnnualZh(c)}）`;
const perContractNote = (ps: number[], c: CoveredCallCycle) => `每口（100 股）權利金 ${ps.map(p => money(p, c.currency)).join("／")}，僅供對照；上列為每股`, perContractShort = (ps: number[], c: CoveredCallCycle) => `每口（×100）：${ps.map(p => money(p, c.currency)).join("／")}`;
interface CardContext { cycle: CoveredCallCycle; periodLabel: string; carried: boolean; carriedLabel: string | null; operatorNotice: string | null; monthlyNotice: string | null; dteZh: string; spotLabel: string; deltaBasis: string | null }
function cardContext(cycle: CoveredCallCycle, periodLabel: string): CardContext {
  const carried = cycle.quote_basis === PREVIOUS_SESSION_BASIS;
  return { cycle, periodLabel, carried, carriedLabel: carried ? previousSessionLabelZh(cycle.timestamp) : null, deltaBasis: deltaBasisZh(cycle), monthlyNotice: periodLabel === "每月期權" ? shortPeriodNoticeZh(cycle.dte) : null, operatorNotice: null, dteZh: carried ? `擷取時 ${cycle.dte} 天` : cycle.dte === 0 ? "今日到期" : `${cycle.dte} 天`, spotLabel: carried ? "前一時段現價" : "現價" };
}
const strategyHero = (label: string, value: string) => uiBox([{ type: "text", size: "3xl", weight: "bold", wrap: true, contents: [{ type: "span", text: `${label}\n`, size: "xs", color: T.subtle, weight: "regular" }, { type: "span", text: value, size: "3xl", color: T.ink, weight: "bold" }] }], { backgroundColor: T.accentTint, cornerRadius: "md", paddingAll: "sm" });
const strategyTableRow = (vals: string[], first = false) => rowBox(vals.map((v, i) => uiText(v, "xs", T.ink, { flex: 1, align: i ? "end" : "start", weight: "bold" })), { backgroundColor: first ? T.accentTint : T.soft, cornerRadius: "md", paddingAll: "sm" });
function overviewRows(ctx: CardContext) {
  const { cycle: c } = ctx, cc = displayTiers(c)[0], csp = stratShown(c, "csp"), collar = stratShown(c, "collar");
  const row = (name: string, value: string) => rowBox([uiText(name, "xs", T.ink, { flex: 1, weight: "bold" }), uiText(value, "xs", T.ink, { flex: 2, align: "end" })], { backgroundColor: T.soft, cornerRadius: "md", paddingAll: "sm" });
  return [row("備兌買權", cc ? `履約 ${money(cc.strike, c.currency)}｜${yieldCasesZh(cc.limit_price, cc.bid, c.spot, c)}` : "無資料"),
    row("現金擔保賣權", "none" in csp ? "無資料" : `履約 ${money(csp.block.suggestions[0]!.strike, c.currency)}｜${yieldCasesZh(csp.block.suggestions[0]!.limit_price, csp.block.suggestions[0]!.bid, csp.block.suggestions[0]!.strike, c)}`),
    row("領口策略", "none" in collar ? "無資料" : `Call ${money(collar.block.items[0]!.call.strike, c.currency)}｜淨每股 ${signedMoney(collar.block.items[0]!.net_premium_per_share, c.currency)}`)];
}
function headerBox(ctx: CardContext, eyebrow: string) {
  const { cycle: c } = ctx, wn = weekNoteZh(c, ctx.periodLabel.includes("週選與月選同到期"));
  return productHeader(`${eyebrow} · ${ctx.periodLabel} · ${ctx.carried ? "前一時段報價" : "延遲報價"}`, `${c.ticker}｜到期 ${c.expiry}`, [
    rowBox([chip(ctx.dteZh), chip(`${ctx.spotLabel} ${money(c.spot, c.currency)}`), chip(`計價 ${c.currency}`)]), ...(wn ? [rowBox([chip(wn)])] : []), ...(ctx.monthlyNotice ? [chip(ctx.monthlyNotice, T.cycleCaution, T.cycleCautionText)] : [])]);
}
const LIMIT_SELECTION_RULE = "LIMIT：報價隱含腿由中價向下取0.01起掛；歷史波動率腿採模型價並限制在Bid至中價間；未成交每15分鐘最多降0.01、每時段最多4次且不低於Bid；不保證成交";
const BUY_LIMIT_RULE = "LIMIT：報價隱含Put由中價向上取0.01起掛、不高於Ask；歷史波動率買進腿依模型價向上取0.01且不高於中價或Ask；不保證成交";
const MODEL_LIMIT_WARNING = "歷史波動率腿採模型起始限價，位於真實Bid至中價間；寬價差可能無法成交，成交前不計收益", PENDING_LIMIT_NOTICE = "限價成交前不計入收益";
const yieldCasesZh = (limit: number, bid: number, capital: number, c: CoveredCallCycle) => { const a = limit / capital, b = bid / capital; return annualizes(c) ? `LIMIT年化 ${pct(annualOf(a, c))}／Bid情境年化 ${pct(annualOf(b, c))}；\n${PENDING_LIMIT_NOTICE}` : `期間報酬 ${pct(a, 2)}／Bid ${pct(b, 2)}（不年化）；\n${PENDING_LIMIT_NOTICE}`; };
const yieldHero = (limit: number, bid: number, capital: number, c: CoveredCallCycle, tail = ""): [string, string] => { const a = limit / capital, b = bid / capital; return annualizes(c) ? [`首檔年化：LIMIT／Bid情境${tail}`, `${pct(annualOf(a, c))}／${pct(annualOf(b, c))}`] : [`首檔期間報酬：LIMIT／Bid情境${tail}（${noAnnualZh(c)}）`, `${pct(a, 2)}／${pct(b, 2)}`]; };
const bidCaseZh = (bid: number, cap: number, c: CoveredCallCycle) => `Bid情境：權利金 每股 ${money(bid, c.currency)}｜${annualizes(c) ? `${yieldZh(bid / cap, c)}（非保證）` : `期間報酬 ${pct(bid / cap, 2)}（${noAnnualZh(c)}，非保證）`}`;
const hvWarn = (basis: string) => basis === "HISTORICAL_VOL" ? [MODEL_LIMIT_WARNING] : [], tierHead = (idx: number, name: string) => `建議${ORDINAL_ZH[idx] ?? String(idx + 1)}：${name}`;
const ccTierLines = (c: CoveredCallCycle, item: CoveredCallSuggestion, idx: number): string[] => {
  const basis = BASIS_ZH[item.delta_basis];
  return [tierHead(idx, ROLE[item.role]), `履約價 ${money(item.strike, c.currency)}（距現價 +${pct(item.upside_to_strike)}）｜建議賣出限價 ${quoteMoneyExact(item.limit_price, c.currency)}（${bidAskZh(item, c.currency)}）`,
    LIMIT_SELECTION_RULE, ...hvWarn(item.delta_basis), `LIMIT權利金 每股 ${money(item.limit_price, c.currency)}｜${yieldZh(item.period_yield, c)}｜Delta ${item.delta == null ? "未提供" : `${item.delta.toFixed(2)}${basis ? `（${basis}）` : ""}`}`,
    `${bidCaseZh(item.bid, c.spot, c)}；${PENDING_LIMIT_NOTICE}`, `流動性：OI ${countZh(item.oi)}｜成交量 ${countZh(item.volume)}｜${liquidityZh(item.bid, item.ask)}`];
};
const cspTierLines = (c: CoveredCallCycle, item: CspItem, idx: number): string[] => {
  const cur = c.currency;
  return [tierHead(idx, tierNameZh(item.role)), `履約價 ${money(item.strike, cur)}（低於現價 ${pct(item.downside_buffer)}）｜建議賣出限價 ${quoteMoneyExact(item.limit_price, cur)}（${bidAskZh(item, cur)}）`,
    LIMIT_SELECTION_RULE, liquidityZh(item.bid, item.ask), ...hvWarn(item.delta_basis),
    `LIMIT權利金 每股 ${money(item.limit_price, cur)}｜需備現金 ${money(item.cash_required, cur)}｜${yieldZh(item.limit_price / item.strike, c)}（以備妥現金計）｜損益兩平 ${money(item.breakeven, cur)}`,
    `${bidCaseZh(item.bid, item.strike, c)}；${PENDING_LIMIT_NOTICE}`, `被指派機率參考：${legDeltaZh(item)}`];
};
const collarPutLines = (c: CoveredCallCycle, put: BuyStrategyLeg) => [
  `保護賣權（買進）履約價 ${money(put.strike, c.currency)}｜建議買入限價 ${quoteMoneyExact(put.limit_price, c.currency)}（${bidAskZh(put, c.currency)}）｜${legDeltaZh(put)}`,
  BUY_LIMIT_RULE, liquidityZh(put.bid, put.ask), ...hvWarn(put.delta_basis)];
function collarTierLines(c: CoveredCallCycle, put: BuyStrategyLeg, item: CollarItem, idx: number): string[] {
  const cur = c.currency, net = item.net_premium_per_share, cons = item.call.bid - put.ask;
  const ny = (v: number) => annualizes(c) ? `淨權利金期間報酬 ${pct(v / c.spot, 2)}｜年化 ${pct(annualOf(v / c.spot, c))}` : `淨權利金期間報酬 ${pct(v / c.spot, 2)}（${noAnnualZh(c)}）`;
  return [tierHead(idx, tierNameZh(item.role)),
    `賣出買權履約價 ${money(item.call.strike, cur)}（距現價 ${signedPct(item.call.strike / c.spot - 1)}）｜建議賣出限價 ${quoteMoneyExact(item.call.limit_price, cur)}（${bidAskZh(item.call, cur)}）｜${legDeltaZh(item.call)}`,
    LIMIT_SELECTION_RULE, liquidityZh(item.call.bid, item.call.ask), ...hvWarn(item.call.delta_basis),
    `LIMIT淨權利金（${net >= 0 ? "收入" : "支出"}）每股 ${money(Math.abs(net), cur)}｜${ny(net)}`, `Bid情境（Call Bid－Put Ask）：淨權利金 每股 ${signedMoney(cons, cur)}｜${ny(cons)}（非保證，非總報酬）；${PENDING_LIMIT_NOTICE}`,
    `以限價計：最大損失 ${money(perContract(item.max_loss_per_share), cur)}／口｜最大獲利 ${money(perContract(item.max_gain_per_share), cur)}／口｜損益兩平 ${money(item.break_even, cur)}`,
    `以 Call Bid／Put Ask 最不利報價計：最大損失 ${money(perContract(c.spot - put.strike - cons), cur)}／口（非保證成交）`];
}
const footerBox = (risk: string, buttons: unknown[] = []) => uiBox([{ type: "text", size: "xxs", color: T.subtle, wrap: true, contents: [{ type: "span", text: "風險｜", color: T.subtle, weight: "bold" }, { type: "span", text: `${risk}；非投資建議；不下單`, color: T.subtle }] }, ...buttons], footerStyle);
const detailButtons = (ctx: CardContext) => [detailsButton(`${ctx.cycle.ticker} 完整報價與出處`, `${ctx.cycle.ticker} ${ctx.periodLabel.includes("每月") ? "每月" : "每週"}期權 文字`), menuAction("期權策略教學", "期權教學")];
const cardBubble = (ctx: CardContext, eyebrow: string, body: unknown, risk: string) => bubble(headerBox(ctx, eyebrow), body, footerBox(risk, detailButtons(ctx)));
const yieldHeaderLine = (c: CoveredCallCycle) => accentHeading(`履約價（距現價）｜LIMIT權利金／股｜${annualizes(c) ? "LIMIT／Bid年化" : "LIMIT／Bid期間報酬"}`);
function ccDetailBubble(ctx: CardContext) {
  const { cycle: c } = ctx, tiers = displayTiers(c);
  const rows = tiers.map((i, idx) => rowBox([uiText(`${["①", "②", "③"][idx] ?? ""}${money(i.strike, c.currency)}（${signedPct(i.upside_to_strike)}）`, "xs", T.ink, { flex: 1, weight: "bold" }), uiText(money(i.limit_price, c.currency), "xs", T.ink, { flex: 1, align: "end", weight: "bold" }), uiText(yieldCasesZh(i.limit_price, i.bid, c.spot, c), "xs", T.ink, { flex: 2, align: "end", weight: "bold" })], { backgroundColor: idx === 0 ? T.accentTint : T.soft, cornerRadius: "md", paddingAll: "sm" }));
  return cardBubble(ctx, "備兌買權", uiBox([
    uiBox([...(tiers.length ? [strategyHero(...yieldHero(tiers[0]!.limit_price, tiers[0]!.bid, c.spot, c)), uiText(PENDING_LIMIT_NOTICE, "xs", T.subtle)] : []), ...(ctx.deltaBasis ? [uiText(ctx.deltaBasis, "xs", T.subtle)] : []), yieldHeaderLine(c)], { spacing: "sm" }),
    uiBox(rows.length ? rows : [chip("無符合檔位")], { spacing: "xs" }), ...(tiers.length ? [footnote(perContractShort(tiers.map(i => i.premium_per_contract), c)), divider()] : []),
    ...tiers.map((i, idx) => uiText(ccTierLines(c, i, idx).join("\n"), "xs", T.ink))], { paddingAll: "lg", spacing: "md" }), "正股仍有下跌風險；可能被指派、漲幅封頂");
}
function cspDetailBubble(ctx: CardContext, block: CspData) {
  const { cycle: c } = ctx, first = block.suggestions[0]!, rows = block.suggestions.map((i, idx) => strategyTableRow([`${idx === 0 ? "①" : "②"}${money(i.strike, c.currency)}（${signedPct(-i.downside_buffer)}）`, money(i.limit_price, c.currency), yieldCasesZh(i.limit_price, i.bid, i.strike, c)], idx === 0));
  return cardBubble(ctx, "現金擔保賣權", uiBox([
    uiBox([strategyHero(...yieldHero(first.limit_price, first.bid, first.strike, c, "（以備妥現金計）")), uiText(PENDING_LIMIT_NOTICE, "xs", T.subtle), ...(ctx.deltaBasis ? [uiText(ctx.deltaBasis, "xs", T.subtle)] : []), yieldHeaderLine(c)]),
    uiBox(rows), footnote(perContractShort(block.suggestions.map(i => i.premium_per_contract), c)), divider(), ...block.suggestions.map((i, idx) => uiText(cspTierLines(c, i, idx).join("\n"), "xs", T.ink))], { paddingAll: "lg", spacing: "sm" }), "可能被指派買股；損失可超過權利金");
}
function collarDetailBubble(ctx: CardContext, block: CollarData) {
  const { cycle: c } = ctx, first = block.items[0]!, rows = block.items.map((i, idx) => strategyTableRow([`${idx === 0 ? "①" : "②"}${money(i.call.strike, c.currency)}（${signedPct(i.call.strike / c.spot - 1)}）`, signedMoney(i.net_premium_per_share, c.currency), money(perContract(i.max_loss_per_share), c.currency)], idx === 0));
  return cardBubble(ctx, "領口策略", uiBox([
    uiBox([strategyHero("首檔淨權利金／股（買賣相抵）", signedMoney(first.net_premium_per_share, c.currency)), accentHeading("Call履約（距現價）｜淨權利金／股｜最大損失／口")]),
    uiBox(rows), footnote(`每口（×100）：${block.items.map(i => signedMoney(perContract(i.net_premium_per_share), c.currency)).join("／")}`),
    ...(ctx.deltaBasis ? [uiText(ctx.deltaBasis, "xs", T.subtle)] : []), divider(), uiText(collarPutLines(c, block.put).join("\n"), "xs", T.ink),
    ...block.items.map((i, idx) => uiText(collarTierLines(c, block.put, i, idx).join("\n"), "xs", T.ink)), uiText("每組100股＋買1口Put＋賣1口Call", "xxs", T.subtle)], { paddingAll: "lg", spacing: "sm" }), "保護需付費；下跌有界、上漲封頂");
}
function disclosureBubble(ctx: CardContext) {
  const { cycle: c } = ctx, tiers = displayTiers(c), csp = stratShown(c, "csp"), collar = stratShown(c, "collar"), shortNotice = shortPeriodNoticeZh(c.dte);
  const lines = [
    `來源：${sourceZh(c.source)}，${ctx.carried ? "前一交易時段擷取時間" : "擷取時間"} ${formatVisibleMoment(c.timestamp)}；${sourceObservationZh(c)}；${c.provenance}`,
    ...(ctx.operatorNotice ? [ctx.operatorNotice] : []), ...(ctx.carriedLabel ? [ctx.carriedLabel] : []), "公開延遲；非投資建議；年化非保證；不下單",
    ...(ctx.deltaBasis ? [ctx.deltaBasis] : []), ...(c.historical_volatility ? [`歷史來源：Yahoo Finance 日線調整後收盤價；${c.historical_volatility.source_url}`] : []),
    "單邊報價不參與策略建議；同一到期日買權與賣權分側驗證，各腿可使用不同波動率；沒有共同IV交集門檻", PENDING_LIMIT_NOTICE,
    ...(tiers.length ? [annualizes(c) ? "期間收益＝限價÷現價；年化收益＝期間收益×365÷DTE" : "期間報酬＝限價÷現價（剩餘不足 7 天，不換算年化）",
      "最高履約價為價外、Delta 不高於 0.20 且有有效雙邊報價者，不設年化收益下限；超履約可能被指派、上漲收益封頂；正股仍有下跌風險"] : []),
    ...("block" in csp ? ["跌破履約價可能被指派；被指派時需以履約價買進正股（100股），損失可大於權利金"] : []), ...("block" in collar ? ["保護賣權需付權利金；下跌有界，上漲於Call履約價封頂；最大盈虧為到期估算"] : []),
    ...(c.suggestions.length === 0 ? [`【備兌買權】無資料：${ccNone(c)}`] : []), ...("none" in csp ? [`【${CSP_TITLE}】無資料：${csp.none}`] : []), ...("none" in collar ? [`【${COLLAR_TITLE}】無資料：${collar.none}`] : []),
    annualizes(c) ? "Bid情境是報價側保守比較，非保證成交或總報酬；領口淨權利金年化＝淨額÷現價×365÷DTE" : "Bid情境是報價側保守比較，非保證成交或總報酬；領口只列淨權利金期間報酬（淨額÷現價）", ...(shortNotice ? [shortNotice] : [])];
  return bubble(productHeader("期權策略", "資料來源與說明"), uiBox(lines.map(l => uiText(l, "xxs", T.subtle)), { paddingAll: "lg", spacing: "sm" }));
}
function textStrategyLines(c: CoveredCallCycle): string[] {
  const lines: string[] = [], csp = stratShown(c, "csp"), collar = stratShown(c, "collar");
  if (c.suggestions.length === 0) lines.push(`【備兌買權】無資料：${ccNone(c)}`);
  if ("none" in csp) lines.push(`【${CSP_TITLE}】無資料：${csp.none}`);
  else { lines.push(`【${CSP_TITLE}】前提：賣出 1 口賣權並備足履約價 × 100 的現金；股價跌破履約價可能被指派；被指派時需以履約價買進正股（100股）。`); csp.block.suggestions.forEach((i, idx) => lines.push([...cspTierLines(c, i, idx), perContractNote([i.premium_per_contract], c)].join("\n"))); }
  if ("none" in collar) lines.push(`【${COLLAR_TITLE}】無資料：${collar.none}`);
  else { const { put } = collar.block; lines.push(`【${COLLAR_TITLE}】前提：持有 100 股，買進 1 口賣權並賣出 1 口買權；保護賣權需付權利金，下跌損失以保護賣權為界，上漲收益封頂。`, collarPutLines(c, put).join("\n"));
    collar.block.items.forEach((i, idx) => lines.push([...collarTierLines(c, put, i, idx), `每口（100 股）淨權利金 ${signedMoney(perContract(i.net_premium_per_share), c.currency)}，僅供對照；上列為每股`].join("\n"))); }
  return lines;
}
function monthlyObservationMessages(c: CoveredCallCycle, style: "flex" | "text", operatorAccepted: boolean): LineOutboundMessage[] {
  const o = c.quote_observation!, csp = stratShown(c, "csp"), collar = stratShown(c, "collar"), hasBid = o.kind === "TWO_SIDED";
  const shortNotice = shortPeriodNoticeZh(c.dte), rateLabel = annualizes(c) ? "參考年化 " : "參考期間報酬 ";
  const rate = o.annualized_yield === null ? (annualizes(c) ? "無可用權利金價，年化不計" : "無可用權利金價，期間報酬不計") : annualizes(c) ? pct(o.annualized_yield) : `${pct(o.annualized_yield * effectiveDays(c.dte) / 365, 2)}（${noAnnualZh(c)}）`;
  const elig = hasBid ? "未符合保守策略篩選，非策略" : "無雙邊報價，非策略", band = hasBid ? `Bid ${money(o.bid!, c.currency)}／Ask ${money(o.ask!, c.currency)}` : `無雙邊報價；Last ${o.last !== null ? money(o.last, c.currency) : "來源未提供"}`, prem = hasBid ? "以Bid估算、非保證" : "由Last推算、無雙邊報價、不可執行";
  const txt = [`【每月期權｜上市買權報價觀察（非交易建議）】${c.ticker}`, `到期 ${c.expiry}（DTE ${c.dte}）｜履約價 ${money(o.strike, c.currency)}`, `${band}｜${rateLabel}${rate}（${prem}；${elig}）`, `OI ${countZh(o.oi)}｜成交量 ${countZh(o.volume)}`,
    ...(shortNotice ? [shortNotice] : []), `來源 ${sourceZh(c.source)}｜擷取 ${formatVisibleMoment(c.timestamp)}`, sourceObservationZh(c), "延遲來源觀察，非可執行報價；不自動下單。"].concat(textStrategyLines(c), operatorAccepted ? [OPERATOR_ACCEPTED_NOTICE_ZH] : []);
  if (style === "text") return textMessages(splitLineText(txt.join("\n")));
  return flexCarousel(altSummary({ topic: `${c.ticker} 月期權報價觀察`, status: elig, next: "查看文字來源" }), [bubble(
    productHeader("每月期權・報價觀察", `到期 ${c.expiry}`, [uiText(`${c.ticker}｜DTE ${c.dte}｜${c.currency}`, "xxs", T.headerMuted)]),
    uiBox([uiText(`履約價 ${money(o.strike, c.currency)}`, "lg", T.ink, { weight: "bold" }), uiText(band, "sm", T.ink), uiText(rateLabel + rate, "sm", T.ink, { weight: "bold" }),
      chip(elig, T.soft, T.subtle), uiText(`期限 ${c.expiry}｜${prem}`, "xs", T.muted), ...(shortNotice ? [uiText(shortNotice, "xs", T.muted)] : []),
      uiText(`OI ${countZh(o.oi)}｜成交量 ${countZh(o.volume)}`, "xs", T.subtle), uiText(`擷取 ${formatVisibleMoment(c.timestamp)}｜${sourceZh(c.source)}`, "xxs", T.subtle),
      uiText(sourceObservationZh(c), "xxs", T.subtle), uiText(`備兌買權：${ccNone(c)}`, "xs", T.subtle),
      uiText(`現金擔保賣權：${"none" in csp ? csp.none : "已核驗獨立策略報價"}`, "xs", T.subtle), uiText(`領口策略：${"none" in collar ? collar.none : "已核驗獨立策略報價"}`, "xs", T.subtle),
      ...(operatorAccepted ? [uiText(OPERATOR_ACCEPTED_NOTICE_ZH, "xxs", T.subtle)] : [])], { paddingAll: "lg", spacing: "sm" }),
    footerBox("報價非可執行，流動性與指派風險；非投資建議、不下單"))]);
}
export function buildCoveredCallMessages(cycle: CoveredCallCycle, periodLabel: string, style: "flex" | "text"): LineOutboundMessage[] {
  const admission = admitPublicOption(cycle); if (!admission.ok) throw new OptionRightsNotAdmittedError();
  const rawCsp = cycle.strategies?.csp, rawCollar = cycle.strategies?.collar;
  if (cycle.quote_observation && !cycle.suggestions.length && !((rawCsp && !("unavailable" in rawCsp)) || (rawCollar && !("unavailable" in rawCollar)))) return monthlyObservationMessages(cycle, style, admission.operator_accepted === true);
  const combinedExpiry = periodLabel === "每週期權" && monthlyRuleConsistent(cycle.expiry, "THIRD_FRIDAY");
  const ctx = cardContext(cycle, combinedExpiry ? "每月期權（週選與月選同到期，合併顯示）" : periodLabel); ctx.operatorNotice = admission.operator_accepted === true ? OPERATOR_ACCEPTED_NOTICE_ZH : null;
  const { carried, carriedLabel, operatorNotice, dteZh, spotLabel } = ctx, shortNotice = shortPeriodNoticeZh(cycle.dte);
  if (style === "text") {
    const wn = weekNoteZh(cycle, combinedExpiry);
    return textMessages(splitLineText([
      `【${cycle.suggestions.length > 0 ? "備兌買權建議" : "期權策略"}｜${cycle.ticker} ${ctx.periodLabel}】到期 ${cycle.expiry}（${carried ? dteZh : `${cycle.dte} 天`}）｜${spotLabel} ${money(cycle.spot, cycle.currency)}（計價 ${cycle.currency}）`,
      ...(carriedLabel ? [carriedLabel] : []), ...(wn ? [`${wn}${cycle.asof_date ? `（以交易所當地日期 ${cycle.asof_date} 判斷）` : ""}`] : []), ...(shortNotice ? [shortNotice] : []), ...(ctx.deltaBasis ? [ctx.deltaBasis] : []),
      ...(cycle.historical_volatility ? [`歷史來源：Yahoo Finance 日線調整後收盤價；${cycle.historical_volatility.source_url}`] : []),
      ...(cycle.suggestions.length > 0 ? [`【${CC_TITLE}】前提：持有 100 股、賣出 1 口買權；股價超過履約價時可能被指派，上漲收益封頂於履約價。`, annualizes(cycle) ? "期間收益＝限價÷現價；年化收益＝期間收益×365÷DTE" : "期間報酬＝限價÷現價（剩餘不足 7 天，不換算年化）"] : []),
      ...displayTiers(cycle).map((i, idx) => [...ccTierLines(cycle, i, idx), perContractNote([i.premium_per_contract], cycle)].join("\n")), ...textStrategyLines(cycle),
      `來源：${sourceZh(cycle.source)}（延遲報價，${carried ? "前一交易時段擷取時間" : "擷取時間"} ${formatVisibleMoment(cycle.timestamp)}；${sourceObservationZh(cycle)}）${cycle.provenance}`,
      ...(operatorNotice ? [operatorNotice] : []), "公開行情觀察，非個人化投資建議；延遲／非即時可執行；年化收益非保證報酬；正股仍承擔下跌風險；賣出賣權可能被指派買進正股；本服務不下單。"].join("\n")));
  }
  const csp = stratShown(cycle, "csp"), collar = stratShown(cycle, "collar"), avail = Number(displayTiers(cycle).length > 0) + Number("block" in csp) + Number("block" in collar);
  const overview = cardBubble(ctx, "三種保守期權策略", uiBox([uiBox([strategyHero("可用策略", `${avail} / 3`), accentHeading("策略對照")]),
    uiBox(overviewRows(ctx)), divider(), uiText("賣權年化以備妥現金計；各檔報價見策略頁，出處與缺漏原因見末頁", "xxs", T.subtle)], { paddingAll: "lg", spacing: "sm" }), "可能虧損、指派及漲幅封頂");
  return flexCarousel(altSummary({ topic: `${cycle.ticker} ${cycle.expiry} 三種保守期權策略`, status: `${carried ? "前一時段報價" : "延遲報價"}，非投資建議`, next: "左右滑動查看備兌買權、賣權與領口" }), [
    overview, ...(cycle.suggestions.length > 0 ? [ccDetailBubble(ctx)] : []), ...("block" in csp ? [cspDetailBubble(ctx, csp.block)] : []), ...("block" in collar ? [collarDetailBubble(ctx, collar.block)] : []), disclosureBubble(ctx)]);
}