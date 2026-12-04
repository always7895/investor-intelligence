/** Typed schemas and strict validators for Macro Industry Products and Options Products. */
import { MONTHLY_DTE_BUCKET, WEEKLY_DTE_BUCKET } from "./option-recommendation-rules";
import { admitPublicOption } from "./public-options-admission";
import { dayUtcMs, failIf, hasOwn, inInt, inRange, isRecord, reqFinite, reqInt, reqStr } from "./shared-kit";
export { reqFinite as requireStrictFiniteNumber, reqInt as requireStrictInteger };

export interface MacroGrowthRate { readonly rate_pct: number; readonly units: string; readonly period: string; readonly type: "forecast" | "actual"; readonly publisher: string; readonly date: string; readonly source_id: string; readonly url?: string; readonly raw_passage?: string }
export interface MacroIndustryCard { readonly rank: number | null; readonly industry_id: string; readonly industry_name: string; readonly current_state: string; readonly outlook_12_36m: string; readonly growth: MacroGrowthRate | null; readonly demand_drivers: readonly string[]; readonly supply_constraint_chokepoint: string; readonly pricing: string; readonly value_chain_position: string; readonly beneficiaries_key_suppliers: readonly string[]; readonly catalysts: { readonly m6: string; readonly y1: string; readonly y2: string }; readonly risks_lifecycle: string; readonly opportunity_score: number; readonly confidence: { readonly data_completeness: number; readonly source_independence: number; readonly verification_status: string }; readonly admission_status?: "ADMITTED" | "NOT_PUBLICATION_QUALIFIED" }
export interface MacroDeepAnalysis { readonly industry_id: string; readonly industry_name: string; readonly demand: string; readonly supply: string; readonly bottleneck: string; readonly pricing: string; readonly capex: string; readonly competition: string; readonly beneficiaries: readonly string[]; readonly catalysts: { readonly m6: string; readonly y1: string; readonly y2: string }; readonly risks: readonly string[]; readonly killers: readonly string[]; readonly source_references: readonly { readonly source: string; readonly url: string; readonly period?: string; readonly passage?: string }[] }
export interface MacroTop5Overview { readonly title: "TOP5產業總覽"; readonly generated_at: string; readonly horizon: string; readonly qualified_count: number; readonly shortfall: number; readonly status: "ADMITTED_TOP5" | "SHORTFALL_NOT_QUALIFIED"; readonly shortfall_report?: string; readonly phase_knowledge_withheld?: PhaseKnowledgeWithheld; readonly industries: readonly MacroIndustryCard[] }
export interface OptionContractQuote { readonly ticker: string; readonly expiry: string; readonly dte: number; readonly strike: number; readonly type: "call" | "put"; readonly bid: number; readonly mid: number; readonly ask: number; readonly spread: number; readonly delta: number | null; readonly iv: number | null; readonly oi: number | null; readonly volume: number | null; readonly breakeven: null; readonly maxprofit: null; readonly maxloss: null; readonly annualized_yield: null; readonly assignment_risk: string; readonly liquidity_warning: string; readonly timestamp: string; readonly quote_basis: "realtime" | "delayed" | "asof_close"; readonly source: string; readonly provenance: string; readonly currency: "USD" | "SEK"; readonly multiplier: 100; readonly rights_status: "reviewed_public_access" | "candidate_local_review" | "unadmitted_third_party" | "review_before_enable" | "automated_access_prohibited" | "licence_required"; readonly admission_status: "ADMITTED" | "NOT_ADMITTED"; readonly provider_id?: string; readonly jurisdiction?: string; readonly venue?: string; readonly instrument_kind?: string; readonly publication_scope?: string }
export interface OptionEducationalStrategyCard { readonly strategy_id: "covered_call" | "cash_secured_put" | "bull_call_spread" | "protective_put"; readonly strategy_name: string; readonly illustrative_ticker: string; readonly expiry_dte: string; readonly strikes: string; readonly debit_credit: string; readonly breakeven: string; readonly maxprofit: string; readonly maxloss: string; readonly assignment_exercise_risk: string; readonly appropriate_scenarios: string; readonly inappropriate_scenarios: string; readonly disclaimer: "教學範例，非推薦"; readonly status: "SYNTHETIC_EDUCATIONAL"; readonly simulated_as_of: string; readonly payoff_reference: { readonly underlying_cost_basis: number; readonly contract_multiplier: number; readonly strike: number; readonly premium: number; readonly breakeven_price: number; readonly max_profit_amount: number | "UNBOUNDED"; readonly max_loss_amount: number; readonly net_credit_debit: number }; readonly assumptions: { readonly quantity_multiplier: string; readonly cost_basis: string; readonly collateral: string; readonly premium_fees: string; readonly exercise_assignment_tax: string; readonly specific_caveats: string } }
export interface PhaseKnowledgeWithheld { readonly affected_industries: number; readonly signals: number }
const STRICT_ISO_RE = /^\d{4}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])T(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d+)?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)$/;
const PERIOD_RE = /^(?:\d{4}|\d{4}-\d{4}|\d{4}\s*Q[1-4])$/i, DATE_PART_RE = /^\d{4}-(?:0[1-9]|1[0-2])(?:-(?:0[1-9]|[12]\d|3[01]))?$/;
const VALID_RIGHTS = ["reviewed_public_access", "candidate_local_review", "unadmitted_third_party", "review_before_enable", "automated_access_prohibited", "licence_required"] as const;
const VALID_STRAT_IDS = ["covered_call", "cash_secured_put", "bull_call_spread", "protective_put"] as const, COUNT_WORDS = ["company", "companies", "ticker", "家數", "候選家數"];
export function parseStrictIsoInstant(val: unknown, fieldName: string): number {
  const err = `INVALID_${fieldName.toUpperCase()}`, ts = typeof val === "string" && STRICT_ISO_RE.test(val.trim()) ? Date.parse(val.trim()) : NaN;
  failIf(!Number.isFinite(ts), err); return ts;
}
const reqObj = (raw: unknown, err: string): Record<string, unknown> => { failIf(!isRecord(raw), err); return raw as Record<string, unknown>; };
const reqArr = (v: unknown, err: string): string[] => { failIf(!Array.isArray(v) || v.length === 0, err); return (v as unknown[]).map(s => String(s).trim()); };
const reqCat = (v: unknown, err: string) => { const c = v as Record<string, unknown> | undefined; failIf(!c || typeof c.m6 !== "string" || typeof c.y1 !== "string" || typeof c.y2 !== "string", err); return { m6: (c!.m6 as string).trim(), y1: (c!.y1 as string).trim(), y2: (c!.y2 as string).trim() }; };
export function validateMacroGrowthRate(raw: unknown, opts?: { evaluatedAt?: string }): MacroGrowthRate | null {
  if (!isRecord(raw)) return null;
  const rate_pct = reqFinite(raw.rate_pct, "rate_pct"), units = reqStr(raw.units, "MISSING_GROWTH_UNITS"), period = reqStr(raw.period, "INVALID_GROWTH_PERIOD");
  failIf(!PERIOD_RE.test(period), "INVALID_GROWTH_PERIOD"); failIf(raw.type !== "forecast" && raw.type !== "actual", "INVALID_GROWTH_TYPE");
  const publisher = reqStr(raw.publisher, "MISSING_GROWTH_PUBLISHER"), date = reqStr(raw.date, "INVALID_GROWTH_DATE"); failIf(!DATE_PART_RE.test(date), "INVALID_GROWTH_DATE");
  const evalDate = (opts?.evaluatedAt ?? new Date().toISOString()).slice(0, 10);
  failIf((date.length === 4 ? `${date}-12-31` : date.length === 7 ? `${date}-28` : date) > evalDate, "FUTURE_GROWTH_DATE_REJECTED");
  const lu = units.toLowerCase(), lp = (typeof raw.raw_passage === "string" ? raw.raw_passage : "").toLowerCase();
  failIf(COUNT_WORDS.some(w => lu.includes(w)) || lp.includes("家數占比") || lp.includes("candidates percentage"), "COMPANY_COUNT_PERCENTAGE_CANNOT_BE_MARKET_GROWTH");
  const source_id = typeof raw.source_id === "string" ? raw.source_id.trim() : ""; failIf(!source_id, "UNADMITTED_GROWTH_SOURCE");
  const url = typeof raw.url === "string" && /^https?:\/\//i.test(raw.url.trim()) ? raw.url.trim() : undefined, raw_passage = typeof raw.raw_passage === "string" && raw.raw_passage.trim().length >= 10 ? raw.raw_passage.trim() : undefined;
  failIf(!url && !raw_passage, "SOURCE_BINDING_REQUIRED");
  return { rate_pct, units, period, type: raw.type as "forecast" | "actual", publisher, date, source_id, url, raw_passage };
}
export function validateMacroIndustryCard(raw: unknown, opts?: { evaluatedAt?: string }): MacroIndustryCard {
  const o = reqObj(raw, "INVALID_MACRO_INDUSTRY_CARD");
  let rank: number | null = null; if (o.rank !== null && o.rank !== undefined) { rank = reqInt(o.rank, "rank"); failIf(rank < 1, "INVALID_INDUSTRY_RANK"); }
  const str = (k: string, err: string) => reqStr(o[k], err), industry_id = str("industry_id", "INVALID_INDUSTRY_ID"), industry_name = str("industry_name", "INVALID_INDUSTRY_NAME");
  const current_state = str("current_state", "INVALID_CURRENT_STATE"), outlook_12_36m = str("outlook_12_36m", "INVALID_OUTLOOK_12_36M"), growth = o.growth ? validateMacroGrowthRate(o.growth, opts) : null;
  const demand_drivers = reqArr(o.demand_drivers, "INVALID_DEMAND_DRIVERS"), supply_constraint_chokepoint = str("supply_constraint_chokepoint", "INVALID_SUPPLY_CONSTRAINT");
  const pricing = str("pricing", "INVALID_PRICING"), value_chain_position = str("value_chain_position", "INVALID_VALUE_CHAIN_POSITION"), beneficiaries_key_suppliers = reqArr(o.beneficiaries_key_suppliers, "INVALID_BENEFICIARIES");
  const catalysts = reqCat(o.catalysts, "INVALID_CATALYSTS"), risks_lifecycle = str("risks_lifecycle", "INVALID_RISKS_LIFECYCLE"), opportunity_score = reqFinite(o.opportunity_score, "opportunity_score");
  failIf(!inRange(opportunity_score, 0, 100), "INVALID_OPPORTUNITY_SCORE");
  const c = o.confidence as Record<string, unknown> | undefined; failIf(!c || typeof c.data_completeness !== "number" || typeof c.source_independence !== "number" || typeof c.verification_status !== "string", "INVALID_CONFIDENCE");
  return { rank, industry_id, industry_name, current_state, outlook_12_36m, growth, demand_drivers, supply_constraint_chokepoint, pricing, value_chain_position, beneficiaries_key_suppliers, catalysts, risks_lifecycle, opportunity_score,
    confidence: { data_completeness: c!.data_completeness as number, source_independence: c!.source_independence as number, verification_status: String(c!.verification_status).trim() }, admission_status: growth !== null && rank !== null ? "ADMITTED" : "NOT_PUBLICATION_QUALIFIED" };
}
/** One closed strict predicate shared by root reconstruction and coverage presentation. */
export function validatePhaseKnowledgeWithheld(raw: unknown): PhaseKnowledgeWithheld {
  const o = reqObj(raw, "INVALID_PHASE_KNOWLEDGE_WITHHELD"); failIf(Reflect.ownKeys(o).length !== 2 || !hasOwn(o, "affected_industries") || !hasOwn(o, "signals"), "INVALID_PHASE_KNOWLEDGE_WITHHELD");
  const { affected_industries: a, signals: s } = o; failIf(!inInt(a, 0, Number.MAX_SAFE_INTEGER) || !inInt(s, 0, Number.MAX_SAFE_INTEGER) || (a === 0) !== (s === 0) || a > s, "INVALID_PHASE_KNOWLEDGE_WITHHELD");
  return { affected_industries: a as number, signals: s as number };
}
export function validateMacroTop5Overview(raw: unknown, opts?: { evaluatedAt?: string }): MacroTop5Overview {
  const o = reqObj(raw, "INVALID_MACRO_TOP5_OVERVIEW"); failIf(o.title !== "TOP5產業總覽", "INVALID_OVERVIEW_TITLE");
  const generated_at = reqStr(o.generated_at, "INVALID_GENERATED_AT"), horizon = reqStr(o.horizon, "INVALID_HORIZON"); failIf(!Array.isArray(o.industries), "INVALID_INDUSTRIES_LIST");
  const industries = (o.industries as unknown[]).map(c => validateMacroIndustryCard(c, opts)); failIf(industries.length > 5, "OVERVIEW_CARD_LIMIT");
  const seen = new Set<string>(); for (const c of industries) { const id = c.industry_id.trim(); failIf(!id || seen.has(id), "OVERVIEW_INDUSTRY_ID_EMPTY_OR_DUPLICATE"); seen.add(id); }
  const admitted = industries.filter(i => i.admission_status === "ADMITTED" && i.rank !== null), q = admitted.length, ranks = admitted.map(i => i.rank as number);
  failIf(ranks.some(r => !Number.isInteger(r) || r <= 0) || new Set(ranks).size !== q || [...ranks].sort((a, b) => a - b).join(",") !== Array.from({ length: q }, (_, k) => String(k + 1)).join(","), "OVERVIEW_ADMITTED_RANKS_INVALID");
  failIf(industries.some(i => i.admission_status !== "ADMITTED" && i.rank !== null), "OVERVIEW_NON_ADMITTED_RANK_PRESENT");
  return { title: "TOP5產業總覽", generated_at, horizon, qualified_count: q, shortfall: Math.max(0, 5 - q), status: q === 5 ? "ADMITTED_TOP5" : "SHORTFALL_NOT_QUALIFIED",
    shortfall_report: typeof o.shortfall_report === "string" ? o.shortfall_report.trim() : undefined, ...(hasOwn(o, "phase_knowledge_withheld") ? { phase_knowledge_withheld: validatePhaseKnowledgeWithheld(o.phase_knowledge_withheld) } : {}), industries };
}
export function validateMacroDeepAnalysis(raw: unknown): MacroDeepAnalysis {
  const o = reqObj(raw, "INVALID_MACRO_DEEP_ANALYSIS"), industry_id = reqStr(o.industry_id, "INVALID_DEEP_ANALYSIS_INDUSTRY_ID"), industry_name = reqStr(o.industry_name, "INVALID_DEEP_ANALYSIS_INDUSTRY_NAME");
  for (const f of ["demand", "supply", "bottleneck", "pricing", "capex", "competition"] as const) reqStr(o[f], `INVALID_DEEP_ANALYSIS_${f.toUpperCase()}`);
  const beneficiaries = reqArr(o.beneficiaries, "INVALID_DEEP_ANALYSIS_BENEFICIARIES"), catalysts = reqCat(o.catalysts, "INVALID_DEEP_ANALYSIS_CATALYSTS"), risks = reqArr(o.risks, "INVALID_DEEP_ANALYSIS_RISKS"), killers = reqArr(o.killers, "INVALID_DEEP_ANALYSIS_KILLERS");
  failIf(!Array.isArray(o.source_references), "INVALID_DEEP_ANALYSIS_SOURCES"); const s = (k: string) => (o[k] as string).trim();
  return { industry_id, industry_name, demand: s("demand"), supply: s("supply"), bottleneck: s("bottleneck"), pricing: s("pricing"), capex: s("capex"), competition: s("competition"), beneficiaries, catalysts, risks, killers,
    source_references: (o.source_references as Record<string, unknown>[]).map(r => ({ source: String(r.source ?? "").trim(), url: String(r.url ?? "").trim(), period: typeof r.period === "string" ? r.period.trim() : undefined, passage: typeof r.passage === "string" ? r.passage.trim() : undefined })) };
}
export function validateOptionContractQuote(raw: unknown, opts?: { evaluatedAt?: string; ticker?: string; period?: "weekly" | "monthly" }): OptionContractQuote {
  const o = reqObj(raw, "INVALID_OPTION_CONTRACT_QUOTE"), evalClock = opts?.evaluatedAt ? parseStrictIsoInstant(opts.evaluatedAt, "evaluation_clock") : Date.now();
  const ticker = String(o.ticker ?? "").toUpperCase().trim(), expiry = String(o.expiry ?? "").trim(), expDateUtc = dayUtcMs(expiry);
  failIf(!/^[A-Z0-9.-]{1,15}$/.test(ticker), "INVALID_QUOTE_TICKER"); failIf(Boolean(opts?.ticker && ticker !== opts.ticker.toUpperCase().trim()), "QUOTE_TICKER_MISMATCH"); failIf(expDateUtc === null, "INVALID_EXPIRY_FORMAT");
  const dte = reqInt(o.dte, "dte"); failIf(!inRange(dte, 0, 1000), "INVALID_DTE");
  if (opts?.period) { const [lo, hi] = opts.period === "weekly" ? WEEKLY_DTE_BUCKET : MONTHLY_DTE_BUCKET; failIf(dte < lo || dte > hi, "QUOTE_PERIOD_MISMATCH"); }
  const ed = new Date(evalClock), evalDateUtc = Date.UTC(ed.getUTCFullYear(), ed.getUTCMonth(), ed.getUTCDate()), calendarDte = Math.round((expDateUtc! - evalDateUtc) / 86_400_000);
  failIf(expDateUtc! < evalDateUtc || calendarDte < 0, "EXPIRED_CONTRACT_REJECTED"); failIf(Math.abs(dte - calendarDte) > 1, "EXPIRY_DTE_INCONSISTENT");
  const strike = reqFinite(o.strike, "strike"), type = String(o.type).toLowerCase() as "call" | "put"; failIf(strike <= 0, "INVALID_STRIKE"); failIf(type !== "call" && type !== "put", "INVALID_OPTION_TYPE");
  const bid = reqFinite(o.bid, "bid"), ask = reqFinite(o.ask, "ask"); failIf(bid < 0, "INVALID_BID"); failIf(ask < 0, "INVALID_ASK"); failIf(ask < bid, "CROSSED_MARKET_QUOTE_BID_EXCEEDS_ASK");
  const mid = reqFinite(o.mid, "mid"), spread = reqFinite(o.spread, "spread");
  failIf(Math.abs(mid - (bid + ask) / 2) > 0.001, "INVALID_MID_QUOTE_MUST_MATCH_BID_ASK_AVERAGE"); failIf(Math.abs(spread - (ask - bid)) > 0.001, "INVALID_SPREAD_MUST_MATCH_ASK_MINUS_BID");
  const optNum = (v: unknown, f: string, int: boolean) => v == null ? null : (int ? reqInt(v, f) : reqFinite(v, f));
  const delta = optNum(o.delta, "delta", false), iv = optNum(o.iv, "iv", false), oi = optNum(o.oi, "oi", true), volume = optNum(o.volume, "volume", true);
  failIf(delta !== null && (delta < -1 || delta > 1), "INVALID_DELTA_RANGE"); failIf(iv !== null && iv < 0, "INVALID_IV"); failIf(oi !== null && oi < 0, "INVALID_OI"); failIf(volume !== null && volume < 0, "INVALID_VOLUME");
  failIf(["breakeven", "maxprofit", "maxloss", "annualized_yield"].some(k => o[k] != null), "BARE_QUOTE_STRATEGY_METRICS_PROHIBITED");
  const quote_basis = String(o.quote_basis ?? "") as OptionContractQuote["quote_basis"]; failIf(quote_basis !== "realtime" && quote_basis !== "delayed" && quote_basis !== "asof_close", "INVALID_QUOTE_BASIS");
  failIf(o.currency !== "USD" && o.currency !== "SEK", "INVALID_CURRENCY"); failIf(o.multiplier !== 100, "INVALID_MULTIPLIER");
  const source = reqStr(o.source, "MISSING_QUOTE_SOURCE"), provenance = reqStr(o.provenance, "MISSING_QUOTE_PROVENANCE"), rights_status = o.rights_status as typeof VALID_RIGHTS[number]; failIf(!VALID_RIGHTS.includes(rights_status), "INVALID_RIGHTS_STATUS");
  const admission_status: "ADMITTED" | "NOT_ADMITTED" = admitPublicOption({ ...o, quote_basis }).ok ? "ADMITTED" : "NOT_ADMITTED";
  const timestamp = String(o.timestamp ?? ""), ts = parseStrictIsoInstant(timestamp, "quote_timestamp"), claimed = (k: string) => typeof o[k] === "string" ? (o[k] as string) : undefined;
  failIf(ts > evalClock + 300_000, "FUTURE_TIMESTAMP_REJECTED"); failIf((evalClock - ts) / 1000 > (quote_basis === "asof_close" ? 345_600 : 86_400), "STALE_TIMESTAMP_REJECTED");
  return { ticker, expiry, dte, strike, type, bid, mid, ask, spread, delta, iv, oi, volume, breakeven: null, maxprofit: null, maxloss: null, annualized_yield: null, assignment_risk: String(o.assignment_risk ?? "").trim(),
    liquidity_warning: String(o.liquidity_warning ?? "").trim(), timestamp, quote_basis, source, provenance, currency: o.currency as "USD" | "SEK", multiplier: 100, rights_status, admission_status,
    provider_id: claimed("provider_id"), jurisdiction: claimed("jurisdiction"), venue: claimed("venue"), instrument_kind: claimed("instrument_kind"), publication_scope: claimed("publication_scope") };
}
export function validateEducationalStrategyCard(raw: unknown): OptionEducationalStrategyCard {
  const o = reqObj(raw, "INVALID_EDUCATIONAL_STRATEGY_CARD"), strategy_id = o.strategy_id as typeof VALID_STRAT_IDS[number];
  failIf(!VALID_STRAT_IDS.includes(strategy_id), "INVALID_STRATEGY_ID"); failIf(o.disclaimer !== "教學範例，非推薦", "MANDATORY_EDUCATIONAL_DISCLAIMER_MISSING"); failIf(o.status !== "SYNTHETIC_EDUCATIONAL", "MANDATORY_SYNTHETIC_MARKER_MISSING");
  const pref = o.payoff_reference as Record<string, unknown> | undefined, a = o.assumptions as Record<string, unknown> | undefined; failIf(!pref || typeof pref !== "object", "INVALID_PAYOFF_REFERENCE");
  const contract_multiplier = reqInt(pref!.contract_multiplier, "contract_multiplier"); failIf(contract_multiplier !== 100, "INVALID_CONTRACT_MULTIPLIER");
  const aKeys = ["quantity_multiplier", "cost_basis", "collateral", "premium_fees", "exercise_assignment_tax", "specific_caveats"] as const; failIf(!a || !aKeys.every(k => typeof a[k] === "string"), "INVALID_STRATEGY_ASSUMPTIONS");
  const s = (k: string) => String(o[k] ?? "").trim();
  return { strategy_id, strategy_name: s("strategy_name"), illustrative_ticker: s("illustrative_ticker"), expiry_dte: s("expiry_dte"), strikes: s("strikes"), debit_credit: s("debit_credit"), breakeven: s("breakeven"),
    maxprofit: s("maxprofit"), maxloss: s("maxloss"), assignment_exercise_risk: s("assignment_exercise_risk"), appropriate_scenarios: s("appropriate_scenarios"), inappropriate_scenarios: s("inappropriate_scenarios"),
    disclaimer: "教學範例，非推薦", status: "SYNTHETIC_EDUCATIONAL", simulated_as_of: s("simulated_as_of"),
    payoff_reference: { underlying_cost_basis: reqFinite(pref!.underlying_cost_basis, "underlying_cost_basis"), contract_multiplier, strike: reqFinite(pref!.strike, "strike"), premium: reqFinite(pref!.premium, "premium"),
      breakeven_price: reqFinite(pref!.breakeven_price, "breakeven_price"), max_profit_amount: pref!.max_profit_amount === "UNBOUNDED" ? "UNBOUNDED" : reqFinite(pref!.max_profit_amount, "max_profit_amount"), max_loss_amount: reqFinite(pref!.max_loss_amount, "max_loss_amount"), net_credit_debit: reqFinite(pref!.net_credit_debit, "net_credit_debit") },
    assumptions: Object.fromEntries(aKeys.map(k => [k, String(a![k]).trim()])) as OptionEducationalStrategyCard["assumptions"] };
}
export const calculateCoveredCallPayoff = (stockCost: number, callStrike: number, callPremium: number) => ({ breakeven: stockCost - callPremium, maxprofit: (callStrike - stockCost) + callPremium, maxloss: stockCost - callPremium });
export const calculateCspPayoff = (putStrike: number, putPremium: number, multiplier = 100) => ({ breakeven: putStrike - putPremium, maxprofit: putPremium, maxloss: putStrike - putPremium, collateral: putStrike * multiplier });
export const calculateBullCallSpreadPayoff = (kLow: number, kHigh: number, netDebit: number) => ({ netDebit, breakeven: kLow + netDebit, maxprofit: (kHigh - kLow) - netDebit, maxloss: netDebit });
export const calculateProtectivePutPayoff = (stockCost: number, putStrike: number, putPremium: number) => ({ breakeven: stockCost + putPremium, maxprofit: "UNBOUNDED" as const, maxloss: (stockCost - putStrike) + putPremium });