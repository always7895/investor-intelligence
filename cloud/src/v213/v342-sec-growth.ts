import type { ParsedQuery } from "../core";
import type { LineOutboundMessage } from "../line-messages";
import type { StorageEnv } from "../storage";
import { resolveGlobalIdentity } from "./global-identity";
import { loadIdentityCatalogForQuery } from "./identity-shards";
import { hasSealedManifestObject, pinPublicSnapshot, type PublicSnapshotView } from "./public-snapshot";
import { dataTimeText } from "./report-age";
import { HEX64_RE, TICKER_RE, inRange, isFiniteNum, isRealDay, isRecord, isUtcIso, nonEmptyStr, packText, pctFmt, positiveNum, usdFmt } from "./shared-kit";
import { buildV342CompanyMessages } from "./v342-company-card";
import { loadV342MacroSnapshot, v342MacroLineAnswer } from "./v342-macro";
import { V342_COMPANY_USAGE_TEXT, V342_HELP_TEXT, V342_RICH_MENU_ACTIONS, buildV342MenuMessages, buildV342SystemStatusMessages } from "./v342-menu";
import { v342OptionCardFor, v342OptionNotCoveredMessage, v342OriginalOptionsSourceStatus } from "./v342-options-legacy";
import { buildV342Top20FlexMessages } from "./v342-top20-card";
import { buildCompanyCardFromViewModel, buildTop20FlexFromViewModel, loadSealedCompanyViewModelFor, loadSealedEvictedFor, loadSealedTop20ViewModel } from "./v345-view-models";
import { loadSealedLookup, lookupMessages, lookupPrefixMatches, NON_US_NOTE, SECONDARY_NOTE, secondaryKind, unknownSymbolReason, withNote } from "./v348-lookup";
import { top20Title } from "./v351-metrics";
import { uxFromVm, V352_COMPANY_USAGE_TEXT } from "./v352-ux";
export { V342_HELP_TEXT, V342_RICH_MENU_ACTIONS };

export type V342UniverseState = "SEC_10K_TWO_YEAR_BOUND" | "SEC_IDENTITY_NO_BOUND_ANNUAL_FACTS" | "SEC_US_LISTING_IDENTITY_UNVERIFIED";
export type V342GrowthRow = { rank: number; ticker: string; score: number; original_layer: string; revenue_yoy: number; net_income_margin: number | null; annual_revenue_usd: number; prior_annual_revenue_usd: number; filed: string; period_end: string; source_sha256: string; source_acquired_at: string; both_revenue_operands_sec_bound: true; no_quote_branch_v1: true; no_quote_method: "B34_SEC_ONLY_EXPLICIT_NO_QUOTE_V1"; price_state: "NO_QUOTE"; last_price: null; quote_date: null; market_cap: null; long_term_return: null };
export type V342UniverseRow = { ticker: string; state: V342UniverseState; research_layer_only: true; quote_state: "NO_QUOTE"; price: null; sec_us_listing_identity_established: boolean; exchange?: string; revenue_yoy?: number; net_income_margin?: number | null; filed?: string; period_end?: string; source_sha256?: string; source_acquired_at?: string; accession_crosschecked?: boolean; both_revenue_operands_sec_bound?: boolean };
export type V342GrowthReport = { schema: "V342_SEC_GROWTH_TOP20_V2"; method: "B34_SEC_ONLY_EXPLICIT_NO_QUOTE_V1"; source: "V342_INSTALLED_SEC_REFRESH"; qualification: "SEC_ACC_BOUND_SOURCE_QUALIFIED"; publication_status: "QUALIFIED"; published: true; generated_at: string; source_report_sha256: string; price_state: "NO_QUOTE"; swedish_market_state: "PAUSED"; guidance_state: "GUIDANCE_NOT_VERIFIED"; model_calls: 0; owner_watchlist_inherited: false; options_scope: "OUT_OF_V342_FROZEN_B8_2"; coverage: { scope: "US_SEC_ORIGINAL_13_LAYER_SCREENED_COHORT"; frozen_industry_layer_count: number; screened_symbol_count: number; sec_listing_identity_count: number; annual_two_period_sec_bound_count: number; sec_identity_without_bound_annual_count: number; unverified_sec_listing_identity_count: number; typed_status_count: number; ranked_count: 20; source_basis: "FROZEN_B8_2_13_LAYER_CAPTURERS_AND_SEC_EDGAR"; sec_identity_retrieved_at: string; sec_annual_retrieved_at: string; latest_annual_filed_at: string; latest_annual_period_end: string; freshness_semantics: "SEC_ANNUAL_FILING_DATE_NOT_MARKET_QUOTE"; swedish_status: "PAUSED_WITH_NO_APPROVED_PRICE" }; ranks: V342GrowthRow[]; records: V342GrowthRow[]; universe: V342UniverseRow[] };
type Env = StorageEnv & { V342_OFFLINE_PREVIEW_ONLY?: string; V213_LINE_PRESENTATION?: string; V352_UX?: string };
const BARE_SHAPE = /^[A-Za-z][A-Z0-9a-z.-]{0,14}$/, NUM_BARE = /^(?:\d{4}|\d{6})(?:\.(?:TW|TWO|T|KS|KQ|HK|SS|SZ|SI))?$/i, ASIAN_SUF = [".TW", ".TWO", ".T", ".KS", ".KQ", ".HK", ".SS", ".SZ"] as const, States = new Set<V342UniverseState>(["SEC_10K_TWO_YEAR_BOUND", "SEC_IDENTITY_NO_BOUND_ANNUAL_FACTS", "SEC_US_LISTING_IDENTITY_UNVERIFIED"]);
const MISSING_TEXT = "SEC 財報候選資料尚未取得有效封存或已逾有效時效，未以舊報價或未核實資料替代。";
export const V342_NO_FREE_FORM_REPLY = "LINE 自由問答已停用。可使用「Top20」、「宏觀產業分析」、「Top20 公司 AAOI」或直接輸入股票代碼（例如 AAOI）查詢已核驗 SEC 年度營收；不提供即時股價與價格預測（Top20 只列日收盤）；期權卡片另依封存來源與時效檢查；輸入「選單」看全部功能。";
const instant = (x: unknown): x is string => isUtcIso(x, true), tickerOk = (x: unknown): x is string => typeof x === "string" && TICKER_RE.test(x) && !x.includes("_");
const matchAll = (o: Record<string, unknown>, pairs: Readonly<Record<string, unknown>>) => Object.entries(pairs).every(([k, v]) => o[k] === v);
const REPORT_CONST = { schema: "V342_SEC_GROWTH_TOP20_V2", method: "B34_SEC_ONLY_EXPLICIT_NO_QUOTE_V1", source: "V342_INSTALLED_SEC_REFRESH", qualification: "SEC_ACC_BOUND_SOURCE_QUALIFIED", publication_status: "QUALIFIED", published: true, price_state: "NO_QUOTE", swedish_market_state: "PAUSED", guidance_state: "GUIDANCE_NOT_VERIFIED", model_calls: 0, owner_watchlist_inherited: false, options_scope: "OUT_OF_V342_FROZEN_B8_2" };
const COV_CONST = { scope: "US_SEC_ORIGINAL_13_LAYER_SCREENED_COHORT", ranked_count: 20, source_basis: "FROZEN_B8_2_13_LAYER_CAPTURERS_AND_SEC_EDGAR", freshness_semantics: "SEC_ANNUAL_FILING_DATE_NOT_MARKET_QUOTE", swedish_status: "PAUSED_WITH_NO_APPROVED_PRICE" };
export function parseV342SecGrowth(input: unknown): V342GrowthReport | null {
  if (!isRecord(input) || !matchAll(input, REPORT_CONST) || !instant(input.generated_at) || typeof input.source_report_sha256 !== "string" || !HEX64_RE.test(input.source_report_sha256)
    || !isRecord(input.coverage) || !Array.isArray(input.ranks) || input.ranks.length !== 20 || !Array.isArray(input.records) || input.records.length !== 20
    || !Array.isArray(input.universe) || input.universe.length < 20 || input.universe.length > 65 || JSON.stringify(input.ranks) !== JSON.stringify(input.records)) return null;
  const gen = Date.parse(input.generated_at), cov = input.coverage, maxLag = 90 * 60 * 1000;
  if (!matchAll(cov, COV_CONST) || !Number.isInteger(cov.frozen_industry_layer_count) || (cov.frozen_industry_layer_count as number) < 1 || cov.screened_symbol_count !== input.universe.length
    || cov.typed_status_count !== input.universe.length || !instant(cov.sec_identity_retrieved_at) || !instant(cov.sec_annual_retrieved_at) || !isRealDay(cov.latest_annual_filed_at) || !isRealDay(cov.latest_annual_period_end)) return null;
  for (const s of [cov.sec_identity_retrieved_at, cov.sec_annual_retrieved_at]) { const t = Date.parse(s); if (gen - t > maxLag || t > gen + 120_000) return null; }
  const counts: Record<V342UniverseState, number> = { SEC_10K_TWO_YEAR_BOUND: 0, SEC_IDENTITY_NO_BOUND_ANNUAL_FACTS: 0, SEC_US_LISTING_IDENTITY_UNVERIFIED: 0 }, byTicker = new Map<string, V342UniverseRow>();
  for (const row of input.universe) {
    if (!isRecord(row) || !tickerOk(row.ticker) || byTicker.has(row.ticker) || !States.has(row.state as V342UniverseState) || row.research_layer_only !== true || row.quote_state !== "NO_QUOTE" || row.price !== null || typeof row.sec_us_listing_identity_established !== "boolean") return null;
    counts[row.state as V342UniverseState]++;
    if (row.state === "SEC_US_LISTING_IDENTITY_UNVERIFIED") { if (row.sec_us_listing_identity_established !== false || "exchange" in row || "revenue_yoy" in row) return null; }
    else if (row.sec_us_listing_identity_established !== true || !nonEmptyStr(row.exchange)) return null;
    if (row.state === "SEC_10K_TWO_YEAR_BOUND") {
      if (!isFiniteNum(row.revenue_yoy) || !(row.net_income_margin === null || isFiniteNum(row.net_income_margin)) || !isRealDay(row.filed) || !isRealDay(row.period_end) || !instant(row.source_acquired_at)
        || typeof row.source_sha256 !== "string" || !HEX64_RE.test(row.source_sha256) || row.accession_crosschecked !== true || row.both_revenue_operands_sec_bound !== true) return null;
    } else if ("source_sha256" in row || "revenue_yoy" in row) return null;
    byTicker.set(row.ticker, row as V342UniverseRow);
  }
  if (counts.SEC_10K_TWO_YEAR_BOUND !== cov.annual_two_period_sec_bound_count || counts.SEC_IDENTITY_NO_BOUND_ANNUAL_FACTS !== cov.sec_identity_without_bound_annual_count
    || counts.SEC_US_LISTING_IDENTITY_UNVERIFIED !== cov.unverified_sec_listing_identity_count || counts.SEC_10K_TWO_YEAR_BOUND + counts.SEC_IDENTITY_NO_BOUND_ANNUAL_FACTS !== cov.sec_listing_identity_count) return null;
  const seen = new Set<string>();
  for (let i = 0; i < 20; i++) {
    const r = input.ranks[i], u = isRecord(r) && typeof r.ticker === "string" ? byTicker.get(r.ticker) : undefined;
    if (!isRecord(r) || r.rank !== i + 1 || typeof r.ticker !== "string" || seen.has(r.ticker) || u?.state !== "SEC_10K_TWO_YEAR_BOUND"
      || !inRange(r.score, 0, 100) || !isFiniteNum(r.revenue_yoy) || !positiveNum(r.annual_revenue_usd) || !positiveNum(r.prior_annual_revenue_usd)
      || !(r.net_income_margin === null || isFiniteNum(r.net_income_margin)) || !nonEmptyStr(r.original_layer) || !isRealDay(r.filed) || !isRealDay(r.period_end) || !instant(r.source_acquired_at)
      || typeof r.source_sha256 !== "string" || !HEX64_RE.test(r.source_sha256) || r.both_revenue_operands_sec_bound !== true || r.no_quote_branch_v1 !== true
      || r.no_quote_method !== "B34_SEC_ONLY_EXPLICIT_NO_QUOTE_V1" || r.price_state !== "NO_QUOTE" || r.last_price !== null || r.quote_date !== null || r.market_cap !== null || r.long_term_return !== null
      || r.filed !== u.filed || r.source_sha256 !== u.source_sha256) return null;
    seen.add(r.ticker);
  }
  return input as V342GrowthReport;
}
export function buildV342Top20Messages(report: V342GrowthReport, ux = false): LineOutboundMessage[] {
  const c = report.coverage;
  return packText([
    `【${top20Title(c.screened_symbol_count)}｜已封存公開研究，非投資建議】`, dataTimeText(report.generated_at),
    `本輪計算：${report.generated_at}｜最新年度申報：${c.latest_annual_filed_at}｜財報所屬期末：${c.latest_annual_period_end}`,
    `研究範圍：原 B8.2 ${c.frozen_industry_layer_count} 產業層／${c.screened_symbol_count} 候選，\nSEC 身分 ${c.sec_listing_identity_count}、年度雙申報可驗證 ${c.annual_two_period_sec_bound_count}、Top20 20；不代表整個美國股市。`,
    ux ? "方法：Serenity 原篩選邏輯與 Leopold 13F 保留；只用 SEC 年度財報，不含股價因子。" : "方法：Serenity 原篩選邏輯與 Leopold 13F 保留；只用 SEC 財報（不含股價）的明示方法，非含價原策略。",
    ux ? "本文字版不含股價；不提供價格預測。" : "價格／股價報酬／市值：無報價（沒有已核准來源）；不提供價格預測。",
    ...report.ranks.map(x => `${x.rank}. ${x.ticker}｜年度營收 YoY ${pctFmt(x.revenue_yoy)}｜申報 ${x.filed}${ux ? "" : "｜無報價"}`),
  ], "\n", 4900, 5, "V342_ROW_TOO_LARGE", "V342_MESSAGES_EXCEEDED");
}
export function formatV342Company(report: V342GrowthReport, raw: string, ux = false): string {
  const symbol = raw.toUpperCase(), row = report.universe.find(x => x.ticker === symbol);
  if (!row) return "此代碼未出現在本輪原始 13 層 SEC 研究候選名單；不代表其他證券未上市或未成長。";
  const summary = row.state === "SEC_10K_TWO_YEAR_BOUND" ? "兩年度 SEC 10-K 財報 accession 核對" : row.state === "SEC_IDENTITY_NO_BOUND_ANNUAL_FACTS" ? "有 SEC 掛牌身分，但缺可核對的兩期年度財報" : "無法確認本輪 SEC 美國上市身分；未補造公司財務。";
  const lines = [`【SEC 公司分析｜${symbol}】`, dataTimeText(report.generated_at), `研究狀態：${summary}`, `資料基準：${report.coverage.sec_annual_retrieved_at}（擷取時間，非行情日期）`, ux ? "本文字版不含股價；不提供價格預測。" : "股價／已實現報酬：無報價；不提供價格預測。"];
  if (row.state === "SEC_10K_TWO_YEAR_BOUND") {
    const rank = report.ranks.find(x => x.ticker === symbol);
    lines.push(`年度營收 YoY：${pctFmt(row.revenue_yoy!)}`, `10-K 申報日：${row.filed}`, `財務期間終點：${row.period_end}`,
      `毛利／淨利率資料：${row.net_income_margin === null ? "未取得相符 SEC 分子" : pctFmt(row.net_income_margin!)}`, "原始證據：SEC companyfacts + submissions accession 雙年度匹配",
      ...(rank ? [`本輪研究排名：${rank.rank}/20`, `本年度營收：${usdFmt(rank.annual_revenue_usd)}`, `上一年度營收：${usdFmt(rank.prior_annual_revenue_usd)}`, `原篩選層：${rank.original_layer}`] : ["本輪未進入 Top20；不能推論公司營收為零。"]));
  } else lines.push("缺資料≠零成長；不產生推測訂單或價格。");
  return [...lines, "不包含本期權利金／歷史價格；原期權卡片仍依 B8.2 封存來源與時效獨立判斷。"].join("\n");
}
const BARE_STOPLIST = new Set(["HELP", "MENU", "STATUS", "HEALTH", "TEST", "HELLO", "HI", "THANKS", "THANK", "PLEASE", "OK", "OKAY", "YES", "NO", "WHAT", "WHEN", "WHERE", "WHICH", "WHO", "WHY", "HOW", "THAT", "THIS", "WITH", "FROM", "HAVE", "WILL", "YOUR", "ABOUT", "PRICE", "STOCK", "NEWS", "TODAY", "TOP", "TOP20", "OPTION", "OPTIONS", "CALL", "CALLS", "PUT", "PUTS", "WEEKLY", "MONTHLY", "COVERED", "COMPANY", "REPORT", "RANKING", "SCORE", "BUY", "SELL", "DELETE", "CLEAR", "MEMORY", "START", "STOP", "HEY", "BOT", "LINE", "AI", "GPT", "CHAT"]);
export const v342BareTickerToken = (text: string): string | null => {
  if (NUM_BARE.test(text)) { const up = text.toUpperCase(); return /^\d{4}$/.test(up) && Number(up) >= 1900 && Number(up) <= 2100 ? null : up; }
  if (!BARE_SHAPE.test(text)) return null; const up = text.toUpperCase(); return BARE_STOPLIST.has(up) || (text !== up && text.length < 4) ? null : up;
};
export type V342QueryKind = { kind: "top20" | "company" | "bare" | "menu" | "company-usage" | "system-status"; ticker?: string; text?: boolean };
const TEXT_KINDS: Array<[RegExp, "top20" | "menu" | "system-status"]> = [[/^(?:(?:sec\s*(?:財報)?成長\s*)?top\s*20(?:\s*榜單)?|每日\s*top\s*20\s*榜單)(?:\s*(文字|text))?$/i, "top20"], [/^(?:選單|菜单|menu|功能導覽|功能导航)(?:\s*(文字|text))?$/i, "menu"], [/^(?:系統狀態|系统状态)(?:\s*(文字|text))?$/i, "system-status"]];
const COMPANY_PATTERNS = [/^(?:(?:top\s*20\s*)?公司|top\s*20\s*個股|company)\s+([A-Z0-9][A-Z0-9.-]{0,14})$/i, /^(?:瓶頸詳情|瓶颈详情)\s+([A-Z0-9][A-Z0-9.-]{0,14})(?:\s*(?:文字|text))?$/i, /^([A-Z0-9][A-Z0-9.-]{0,14})\s+(?:詳情|详情)(?:\s*(?:文字|text))?$/i];
export function v342QueryKind(query: ParsedQuery): V342QueryKind | null {
  const t = query.normalized.trim();
  for (const [re, kind] of TEXT_KINDS) { const m = re.exec(t); if (m) return { kind, text: m[1] !== undefined }; }
  if (/^(?:(?:top\s*20\s*)?公司(?:\s*(?:查詢|股票代碼|股票代号|代碼|代号))?|company)$/i.test(t)) return { kind: "company-usage" };
  for (const re of COMPANY_PATTERNS) { const m = re.exec(t); if (m) { const tk = m[1]!.toUpperCase(); return /^\d{4}$/.test(tk) && Number(tk) >= 1900 && Number(tk) <= 2100 ? null : { kind: "company", ticker: tk }; } }
  const bare = v342BareTickerToken(t); return bare ? { kind: "bare", ticker: bare } : null;
}
export async function readV342Sealed(env: Env): Promise<V342GrowthReport | null> {
  const view = await pinPublicSnapshot(env);
  return view.kind === "snapshot" && view.integrity === "sealed" && hasSealedManifestObject(view, "v213:top20-report:latest") ? parseV342SecGrowth(await view.json(["v213:top20-report:latest"])) : null;
}
const uxOn = (env: Env) => env.V352_UX === "1", isDocFresh = (doc: V342GrowthReport | null, now = Date.now()) => { if (!doc) return false; const g = Date.parse(doc.generated_at); return g <= now + 300_000 && g >= now - 14 * 3_600_000; };
const readFreshV342Report = async (env: Env) => { const d = await readV342Sealed(env); return isDocFresh(d) ? d : null; };
const uxRowFor = async (env: Env, view: PublicSnapshotView, ticker: string) => { if (!uxOn(env)) return { ux: undefined, row: undefined }; const vm = await loadSealedTop20ViewModel(view, Date.now()).catch(() => null); return { ux: vm ? uxFromVm(vm) : {}, row: vm?.rows.find(r => r.ticker === ticker) }; };
const EVICT_REASON_ZH: Record<string, string> = {
  DILUTION_BLOCK: "股權稀釋硬門檻未過（股數年增達 20% 以上）", ATM_BLOCK: "ATM 增資占市值比超標未過", ATM_SALES_BLOCK: "近季 ATM 實際發行占市值超標未過",
  STRUCTURAL_EQUITY_DISQUALIFIER: "結構性股權稀釋失格", REVENUE_TTM_BELOW_MIN: "近四季營收未達 Serenity 規模門檻", GROSS_PROFIT_NONPOSITIVE: "近四季毛利未轉正",
  SEVERE_MARGIN_COLLAPSE: "毛利率年減幅度觸及風控門檻", YOY_NOT_CONFIRMED_2Q: "營收年增未達連續兩季確認門檻", PERIOD_LENGTH_MISMATCH: "季度財報序列缺漏且未達門檻",
  FUNDING_RUNWAY_CRITICAL: "現金續航力不足", PRICE_BELOW_MIN: "日收盤價低於流動性下限", ILLIQUID: "成交金額低於流動性下限",
  STALE_FACTS: "最新財報期數已逾時效上限", PHASE_GATE_EXITED: "舊版准入階段門檻未過", OUTSCORED: "SEC 指標值低於動態觀察池門檻", POOL_CUTOVER: "動態觀察池切換未入選",
  TOXIC_FINANCING: "觸發高稀釋／有毒融資風控門檻", NON_RELIANCE_ON_FINANCIALS: "財報重編或不可依賴警示", DEBT_ACCELERATION: "債務加速到期／違約風險警示",
  DELISTING_OR_DEREGISTRATION: "面臨下市或撤銷註冊風險", ACQUISITION_DRIVEN: "成長主要由未明併購驅動，待檢核內生營收", LATE_FILING_NOTICE: "財報遲交（NT 10-K/Q）風控未過",
  DEAL_PENDING_TARGET: "併購待完成標的排除於觀察池", INSUFFICIENT_QUARTER_HISTORY: "季度財報歷史不足，無法通過 Serenity 連續檢核",
  REVENUE_CONCEPT_PARTIAL: "營收揭露口徑不完整，尚待補全", NO_FX_RATE: "缺乏有效即時／日收匯率換算基準", NO_PRICE_DATA: "缺乏連續日線流動性資料",
  NO_REVENUE_BASIS: "無足夠可驗證營收基礎", BANKRUPTCY: "破產或重整申報風險", LISTING_DEFICIENCY: "交易所上市合規異常警示",
  NON_OPERATING_FINANCIAL_SIC: "非營運性金融或空殼產業分類排除", SHELL_OR_SPAC_SIC: "空殼或 SPAC 產業分類排除",
  THESIS_KILLER_8K_1_03: "8-K 破產或重整申報風控排除", THESIS_KILLER_8K_2_04: "8-K 債務加速到期或違約風控排除",
  THESIS_KILLER_8K_3_01: "8-K 交易所下市或合規異常風控排除", THESIS_KILLER_8K_4_02: "8-K 財報不可依賴重編風控排除",
  THESIS_KILLER_BANKRUPTCY: "破產或重整申報風險", THESIS_KILLER_DEBT_ACCELERATION: "債務加速到期／違約風險警示",
  THESIS_KILLER_LISTING_DEFICIENCY: "交易所上市合規異常警示", THESIS_KILLER_NON_RELIANCE_ON_FINANCIALS: "財報重編或不可依賴警示",
  REVENUE_UNIT_NON_USD: "非美元財報單位未換匯，待核實",
};
const EC_ZH: Record<string, string> = { NONE: "無稀釋壓抑", MATERIAL_OVERHANG: "存在稀釋壓抑", STRUCTURAL_DISQUALIFIER: "結構性失格", DESTROYED: "嚴重稀釋否決" };
async function v342EvictedAnswer(view: PublicSnapshotView, ticker: string, now: number): Promise<LineOutboundMessage[] | null> {
  const row = await loadSealedEvictedFor(view, ticker, now).catch(() => null); if (!row) return null;
  const last = [row.rk != null ? `最後封存名次 ${row.rk}` : "", row.v != null ? `SEC 指標值 ${row.v.toFixed(1)}` : ""].filter(Boolean).join("，");
  const figs = [row.yoy != null ? `營收 YoY ${pctFmt(row.yoy, 1, true)}` : "", row.gm != null ? `毛利率 ${pctFmt(row.gm, 1)}` : "", row.sy != null ? `股數年增 ${pctFmt(row.sy, 1, true)}` : ""].filter(Boolean).join("｜");
  const diag = [row.rsn ? `Serenity 檢核：${EVICT_REASON_ZH[row.rsn] ?? row.rsn}` : "", row.ec ? `資本紀律：${EC_ZH[row.ec] ?? row.ec}` : "", figs, row.fl ? `觀察與證偽：${row.fl}` : ""].filter(Boolean).join("；");
  return [{ type: "text", text: `${row.symbol}${row.n ? `（${row.n}）` : ""}已於 ${row.ev} 移出觀察池。${last ? `${last}。` : ""}${diag ? `${diag}。` : ""}此為研究觀察，非投資建議。` }];
}
const NON_US_SUF = /\.(?:TW|TWO|T|KS|KQ|HK|ST|L|TO|PA|DE|AS|BR|MI|AX|SW|NS|SI|HE|CO|OL|IC|LS|IR)$/i;
const withNonUsNote = async (view: PublicSnapshotView, ticker: string, now: number, card: LineOutboundMessage[] | null): Promise<LineOutboundMessage[] | null> => {
  if (!card || !ticker.includes(".")) return card;
  if (NON_US_SUF.test(ticker)) return withNote(card, NON_US_NOTE);
  const hit = await loadSealedLookup(view, ticker, now).catch(() => null); return hit && hit.row.cv && hit.row.s === ticker ? withNote(card, NON_US_NOTE) : card;
};
async function resolveSymbolHit(view: PublicSnapshotView, token: string, now: number) {
  const up = token.toUpperCase(), direct = await loadSealedCompanyViewModelFor(view, up, now).catch(() => null);
  if (direct) return { canonical: up, vmHit: direct, looked: null as Awaited<ReturnType<typeof loadSealedLookup>> | null, collision: null as string[] | null };
  if (/^(?:\d{4}|\d{6})$/.test(up) && !(/^\d{4}$/.test(up) && Number(up) >= 1900 && Number(up) <= 2100)) {
    const cands = ASIAN_SUF.map(sf => up + sf);
    const [vms, evs, lkHits] = await Promise.all([
      Promise.all(cands.map(async s => [s, await loadSealedCompanyViewModelFor(view, s, now).catch(() => null)] as const)),
      Promise.all(cands.map(async s => [s, await loadSealedEvictedFor(view, s, now).catch(() => null)] as const)),
      lookupPrefixMatches(view, up, now).catch(() => []),
    ]);
    const vmMap = new Map(vms.filter(([, v]) => v !== null) as Array<[string, NonNullable<typeof vms[number][1]>]>);
    const evSet = new Set(evs.filter(([, e]) => e !== null).map(([s]) => s));
    const lkMap = new Map(lkHits.map(h => [h.row.s, h]));
    const matched = [...new Set([...vmMap.keys(), ...evSet, ...lkMap.keys()])];
    if (matched.length > 1) return { canonical: up, vmHit: null, looked: null, collision: matched };
    if (matched.length === 1) {
      const s = matched[0]!;
      return { canonical: s, vmHit: vmMap.get(s) ?? null, looked: evSet.has(s) ? null : (lkMap.get(s) ?? null), collision: null };
    }
  }
  const looked = await loadSealedLookup(view, up, now).catch(() => null);
  if (looked) { const s = looked.row.s, vm = s !== up ? await loadSealedCompanyViewModelFor(view, s, now).catch(() => null) : null; return { canonical: s, vmHit: vm, looked, collision: null }; }
  return { canonical: up, vmHit: null, looked: null, collision: null };
}
async function v342SecondaryAnswer(view: PublicSnapshotView, ticker: string, now: number): Promise<LineOutboundMessage[] | null> {
  let title: string | undefined, cls: string | undefined;
  try { const cat = await loadIdentityCatalogForQuery(view, ticker), res = cat ? resolveGlobalIdentity(cat, ticker) : null; if (res?.status === "RESOLVED" && res.record.market !== "US") return null; if (res?.status === "RESOLVED") { title = res.record.security_name; cls = res.record.security_class; } } catch { /* optional shards */ }
  const kind = secondaryKind(ticker, title, cls); if (!kind?.issuer) return null;
  const hit = await loadSealedCompanyViewModelFor(view, kind.issuer, now).catch(() => null), card = hit ? buildCompanyCardFromViewModel(hit.shard, kind.issuer) : null;
  return card ? withNote(card, SECONDARY_NOTE) : null;
}
const cap5 = (msgs: LineOutboundMessage[]) => msgs.slice(0, 5);
const numericCollisionMsg = (typed: string, syms: string[]): LineOutboundMessage[] => [{ type: "text", text: `此數字代碼「${typed}」對應多個市場掛牌：${syms.join("、")}；請輸入含市場後綴的完整代碼（例如 ${syms[0]}）。` }];
async function v342BareTickerAnswer(env: Env, ticker: string, typed: string): Promise<LineOutboundMessage[] | null> {
  const view = await pinPublicSnapshot(env), now = Date.now(), hit = await resolveSymbolHit(view, ticker, now), sym = hit.canonical;
  if (hit.collision) return numericCollisionMsg(ticker, hit.collision);
  const options = await v342OptionCardFor(env, sym).catch(() => null);
  if (hit.vmHit) {
    const [uxRow, notCovered] = await Promise.all([uxRowFor(env, view, sym), options ? Promise.resolve(null) : v342OptionNotCoveredMessage(env, sym).catch(() => null)]);
    return cap5([...(await withNonUsNote(view, sym, now, buildCompanyCardFromViewModel(hit.vmHit.shard, sym, { hasOptionCard: options != null, ...uxRow })) ?? []), ...(options ?? []), ...(notCovered ? [notCovered] : [])]);
  }
  const gone = await v342EvictedAnswer(view, sym, now); if (gone) return cap5([...gone, ...(options ?? [])]);
  if (hit.looked) return cap5([...lookupMessages(hit.looked), ...(options ?? [])]);
  const doc = await readV342Sealed(env), inU = isDocFresh(doc, now) && doc!.universe.some(x => x.ticker === sym);
  if (!inU && !options) { const secondary = await v342SecondaryAnswer(view, sym, now); if (secondary) return secondary; const reason = unknownSymbolReason(typed); return reason ? [{ type: "text", text: reason }] : null; }
  const company = inU ? (uxOn(env) ? [{ type: "text", text: formatV342Company(doc!, sym, true) } as LineOutboundMessage] : buildV342CompanyMessages(doc!, sym, { hasOptionCard: options != null })) : null;
  const notCovered = inU && !options ? await v342OptionNotCoveredMessage(env, sym).catch(() => null) : null;
  return cap5([...(company ?? []), ...(options ?? []), ...(notCovered ? [notCovered] : [])]);
}
async function v342SystemStatusAnswer(env: Env, isText: boolean): Promise<LineOutboundMessage[]> {
  const [sec, macro, view] = await Promise.all([readFreshV342Report(env), loadV342MacroSnapshot(env), pinPublicSnapshot(env)]);
  const rawOpt = view.integrity === "sealed" ? await view.json<unknown>(["v213:options:v2"]).catch(() => null) : null, opt = v342OriginalOptionsSourceStatus(rawOpt);
  return buildV342SystemStatusMessages({ version: "4.0.0", secStatus: sec ? "已封存有效" : "未取得有效封存或已逾時", secGeneratedAt: sec?.generated_at ?? null, macroStatus: macro.doc ? "已封存有效" : "本輪資料未收錄", macroAsOf: macro.basisAsOf ?? macro.asOf, optionsStatus: opt.fresh ? "已封存有效" : opt.reason === "STALE" ? "已逾時" : "本輪未收錄", optionsAsOf: opt.as_of }, isText);
}
export async function v342SecLineAnswer(env: Env, query: ParsedQuery): Promise<LineOutboundMessage[] | string | null> {
  const macro = await v342MacroLineAnswer(env, query, () => readFreshV342Report(env)); if (macro !== null) return macro;
  const action = v342QueryKind(query); if (!action) return null;
  const asText = Boolean(action.text || env.V213_LINE_PRESENTATION === "text");
  if (action.kind === "menu") return buildV342MenuMessages(asText);
  if (action.kind === "system-status") return v342SystemStatusAnswer(env, asText);
  if (action.kind === "company-usage") return uxOn(env) ? V352_COMPANY_USAGE_TEXT : V342_COMPANY_USAGE_TEXT;
  if (action.kind === "bare") return v342BareTickerAnswer(env, action.ticker!, query.normalized.trim());
  if (action.kind === "top20") {
    if (!asText) { const vm = await loadSealedTop20ViewModel(await pinPublicSnapshot(env), Date.now()).catch(() => null); if (vm) { try { return buildTop20FlexFromViewModel(vm, { ux: uxOn(env) ? {} : undefined }); } catch (e) { console.error("TOP20_VM_RENDER_FAILED_LEGACY_FALLBACK", e instanceof Error ? e.message : String(e)); } } }
    const doc = await readFreshV342Report(env); if (!doc) return MISSING_TEXT;
    if (asText || uxOn(env)) return buildV342Top20Messages(doc, uxOn(env));
    try { return buildV342Top20FlexMessages(doc); } catch { return buildV342Top20Messages(doc); }
  }
  const view = await pinPublicSnapshot(env), now = Date.now(), rawTicker = action.ticker!, hit = await resolveSymbolHit(view, rawTicker, now), ticker = hit.canonical;
  if (hit.collision) return numericCollisionMsg(rawTicker, hit.collision);
  const options = await v342OptionCardFor(env, ticker).catch(() => null);
  if (hit.vmHit) { const built = await withNonUsNote(view, ticker, now, buildCompanyCardFromViewModel(hit.vmHit.shard, ticker, { hasOptionCard: options != null, ...(await uxRowFor(env, view, ticker)) })); if (built) return cap5([...built, ...(options ?? [])]); }
  const gone = await v342EvictedAnswer(view, ticker, now); if (gone) return cap5([...gone, ...(options ?? [])]);
  if (hit.looked) return cap5([...lookupMessages(hit.looked), ...(options ?? [])]);
  const doc = await readFreshV342Report(env); if (!doc) return MISSING_TEXT;
  if (!doc.universe.some(x => x.ticker === ticker)) { const sec = await v342SecondaryAnswer(view, ticker, now); if (sec) return sec; }
  return uxOn(env) ? formatV342Company(doc, ticker, true) : buildV342CompanyMessages(doc, ticker, { hasOptionCard: options != null }) ?? formatV342Company(doc, ticker);
}