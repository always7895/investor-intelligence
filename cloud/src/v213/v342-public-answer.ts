/** Compact v342 public answer: sealed options, option education, coverage and macro data-request panels. */
import type { ParsedQuery } from "../core";
import { type LineOutboundMessage } from "../line-messages";
import { loadDetailedOptionObservation, observationSymbol, optionStockholmQuery, optionTickerKeys } from "./market-observations";
import { adrNote, adrRoute, GLOBAL_SOURCE_STATUS_COMMAND, isGlobalSourceStatusCommand, marketHasOptions, nordicReadFailureReason, uncoveredReason } from "./option-routes";
import { buildOptionsCoverageMessages, loadOptionsCoverage } from "./options-coverage";
import { OPTIONS_MAX_AGE_DEFAULT_MS, optionsMaxAgeHoursText } from "./options-max-age";
import { findUsIdentityConflict, parseIdentityRequest, resolveGlobalIdentity, type GlobalIdentityCatalog, type GlobalIdentityRecord } from "./global-identity";
import { loadIdentityCatalogForQuery } from "./identity-shards";
import { buildCoveredCallMessages } from "./covered-call";
import { admitPublicOption, OPTION_RIGHTS_NOT_ADMITTED_ZH, OptionRightsNotAdmittedError } from "./public-options-admission";
import { pinPublicSnapshot } from "./public-snapshot";
import { freshPotentialCompanyData, loadFreshMacroDocument } from "./macro-freshness";
import { v213Top20LineAnswer } from "./top20-presentation";
import type { V213Top20Env } from "./top20-report";
import { LINE_THEME as T, altSummary, bubble, bulletRow, footerStyle, menuAction, menuBox, menuText, productHeader, section, sectionTitle, shortAltText, noticeBanner } from "./line-theme";
import { humanizeStatusText } from "./status-labels";
import { buildEducationalStrategyFlex, buildEducationalStrategyText } from "./educational-options";
import { buildMacroDeepAnalysisFlex, buildMacroDeepAnalysisText, buildMacroIndustryCardFlex, buildMacroIndustryCardText, macroOverviewState, phaseKnowledgeWithheldNotice } from "./macro-industry-product";
import { validateMacroDeepAnalysis, validateMacroIndustryCard, type MacroDeepAnalysis, type MacroIndustryCard } from "./market-product-schema";
import { buildOrderRealizationFlex, buildOrderRealizationText, buildPotentialRankingFlex, buildPotentialRankingText, buildPotentialReport, validatePotentialRanking } from "./potential-ranking";
import { optionsUnavailableReport } from "./options-product";
import { flexCarousel, packText, textMessages } from "./shared-kit";

type Env = V213Top20Env & { V213_LINE_PRESENTATION?: string };
async function sealedMacroEntry(env: Env, view: Awaited<ReturnType<typeof pinPublicSnapshot>>, targetId: string, kind: "card" | "deep") {
  const overview = await loadFreshMacroDocument(env, view); if (!overview) return null;
  try {
    if (kind === "card" && Array.isArray(overview.industries)) { const raw = (overview.industries as Record<string, unknown>[]).find(r => String(r?.industry_id ?? "").toLowerCase() === targetId); if (raw) return validateMacroIndustryCard(raw); }
    const deep = overview.deep_analyses as Record<string, unknown> | undefined; if (kind === "deep" && deep && typeof deep === "object" && targetId in deep) return validateMacroDeepAnalysis(deep[targetId]);
  } catch { return null; }
  const legacy = await (kind === "card" ? view.json<MacroIndustryCard>([`v213:macro-industry:${targetId}`]) : view.json<MacroDeepAnalysis>([`v213:macro-deep:${targetId}`]));
  return await loadFreshMacroDocument(env, view) ? legacy : null;
}
export const RICH_MENU_ACTIONS = Object.freeze([{ label: "每日 TOP20 榜單", text: "TOP20" }, { label: "宏觀產業分析", text: "宏觀產業分析" }, { label: "期權與個股快查", text: "期權" }]);
const NAV = RICH_MENU_ACTIONS.map(a => [a.label, a.text] as const), MACRO_NAV = [["回 TOP5 產業總覽", "TOP5產業總覽"], ["回功能選單", "選單"]] as const;
const panelTextMessages = (title: string, subtitle: string, paragraphs: readonly string[], actions: readonly (readonly [string, string])[]): LineOutboundMessage[] => {
  const act = actions.length > 0 ? "快捷指令：\n" + actions.map(([l, c]) => `• ${l}：${c}`).join("\n") : "";
  return packText([`${title}｜${subtitle}`, ...paragraphs.map(humanizeStatusText), ...(act ? [act] : [])].filter(Boolean), "\n\n", 4900, 5, "V213_PANEL_BLOCK_TOO_LARGE", "V213_PANEL_MESSAGE_COUNT_EXCEEDED");
};
const preferredNavActions = (actions: readonly (readonly [string, string])[]) => actions.length <= 3 ? actions : [actions[0]!, actions.find(([, c]) => c === "宏觀資料說明") ?? actions[1]!, actions.find(([, c]) => c === "選單") ?? actions[2]!];
const panel = (title: string, subtitle: string, paragraphs: readonly string[], actions: readonly (readonly [string, string])[], isText = false): LineOutboundMessage[] =>
  isText ? panelTextMessages(title, subtitle, paragraphs, actions) : flexCarousel(altSummary({ topic: title, status: subtitle, next: actions[0]?.[0] ?? "點選下方按鈕" }), [bubble(
    productHeader("韭菜守護者 · 公開研究", title), menuBox([section(subtitle, paragraphs.map(p => bulletRow(p)), "detail")], { backgroundColor: T.paper, paddingAll: "lg" }), menuBox(preferredNavActions(actions).map(([l, c]) => menuAction(l, c)), { ...footerStyle }))]);
type EduStrat = "covered_call" | "cash_secured_put" | "bull_call_spread" | "protective_put";
const STRATEGY_ALIASES: Record<string, EduStrat> = Object.fromEntries(([["covered_call", ["covered_call", "coveredcall", "cc", "掩護性買權", "現股配買權"]], ["cash_secured_put", ["cash_secured_put", "cashsecuredput", "csp", "現金擔保賣權", "現金擔保賣出賣權"]], ["bull_call_spread", ["bull_call_spread", "bullcallspread", "bcs", "買權多頭價差", "多頭價差"]], ["protective_put", ["protective_put", "protectiveput", "pp", "保護性賣權", "現股配賣權"]]] as Array<[EduStrat, string[]]>).flatMap(([id, ks]) => ks.map(k => [k, id])));
const ALIAS_SUFFIX = String.raw`期權指引|期权指引|期權建議|期权建议|選擇權推薦|选择权推荐|covered\s+call`, CYCLE_WORDS = String.raw`每週|每周|每月|weekly|monthly`, TICKER = String.raw`[A-Z0-9][A-Z0-9./-]{0,14}(?: [A-Z]{1,3})?|[\u4e00-\u9fff]{2,8}`;
const UNSUPPORTED_STRATEGY = String.raw`put|puts|call|calls|spread|spreads|csp|straddle|strangle|condor|iron condor|賣權|买权|買權|买权|價差|价差|現金擔保賣權|现金担保卖权|裸賣|裸卖|跨式|勒式`;
export async function v213PublicLineAnswer(env: Env, query: ParsedQuery, answerOptions?: { readonly optionsMaxAgeMs?: number }): Promise<LineOutboundMessage[] | string | null> {
  const optionsMaxAgeMs = answerOptions?.optionsMaxAgeMs ?? OPTIONS_MAX_AGE_DEFAULT_MS, isEnvText = env.V213_LINE_PRESENTATION === "text", command = query.normalized.replace(/[\s。.!?~～]+$/u, ""), isText = isEnvText || /文字\s*$/i.test(command);
  if (/^(?:宏觀資料說明|宏观资料说明)$/.test(command)) return panel("宏觀數據要求", "數值、期間、單位、發布日期必須分開", [
    "GDP：實質／名目及年度／季度口徑；CPI：指數水準不能當年增率；利率：政策利率不能當公司融資成本；匯率：必須有貨幣對與報價方向。",
    "保留原始來源、資料期、修訂、取得時間與再散布資格；World Bank、BLS、ECB來源健康不代表最新數值已完成驗收。",
    "Serenity是主要公開研究視角；Leopold為CONTEXT_ONLY。宏觀情境不能直接證明單一公司訂單、瓶頸或股價漲幅。"], NAV, isEnvText);
  if (isGlobalSourceStatusCommand(command)) return buildOptionsCoverageMessages(await loadOptionsCoverage(await pinPublicSnapshot(env), Date.now(), optionsMaxAgeMs), true, optionsMaxAgeMs);
  if (/^(?:期權|期权|選擇權|选择权|期權與個股快查|期权与个股快查)(?:\s*文字)?$/i.test(command)) {
    const view = await pinPublicSnapshot(env);
    const base = view.integrity === "sealed"
      ? "保守期權三策略：備兌買權（持股賣買權）、現金擔保賣權（備現金賣賣權）、領口（持股＋買保護賣權＋賣買權）；觀察清單內美股（Yahoo Finance／Nasdaq，延遲、非官方）與 Nasdaq Stockholm（延遲）每小時更新；每週＝當週到期。清單外標的維持不可用；某策略無雙邊報價時只該策略顯示無資料。"
      : "OPTION_DATA_UNAVAILABLE：目前沒有已封存驗收的公開期權快照；舊鍵 options:latest／latest_options 殘留或存在本身不計為可用，不代表權利金為0或沒有風險。";
    const statusText = humanizeStatusText(`${base} 各市場來源與缺口狀態：輸入「${GLOBAL_SOURCE_STATUS_COMMAND}」（僅來源說明，非即時報價）。`), navActions = [["範例：NVDA 每月期權", "NVDA 每月期權"], ["期權試算說明", "期權試算說明"], ["TOP20 個股入口", "TOP20"], ["回功能選單", "選單"]] as const;
    if (isText) {
      const ov = panelTextMessages("期權與個股快查", "股票代號 → 每週／每月 → 報價與風險", [statusText, "查詢例：NVDA 每週期權、AAPL 每月期權（僅格式範例，不是推薦）。個股資訊請輸入股票代號；完整深度產品仍須封存驗收。",
        "「代號 每週期權／每月期權」只顯示已封存的延遲觀察：到期日/DTE、履約價、Bid/Ask、建議賣出限價、Delta、OI/成交量及收益（距到期 7 天以上標示年化，不足 7 天只列期間報酬）；限價不保證成交。未註明週期時顯示每週；每週為當週最近的到期日，本週已無週選才顯示下週。",
        "無自動報價時可用「期權試算說明」做本次輸入的算術試算；結果標示未驗證，不存持倉、不連IBKR、不下單。", "以下提供 4 種標準期權教學策略卡片（教學範例，非推薦）："], navActions);
      return textMessages([ov[0]!, ...buildEducationalStrategyText().slice(0, 4)].map(m => (m as { text: string }).text));
    }
    return flexCarousel(shortAltText("期權與個股快查｜策略教學與公開報價"), [bubble(productHeader("韭菜守護者 · 公開研究", "期權與個股快查"),
      menuBox([sectionTitle("股票代號 → 每週／每月 → 報價與風險"), ...(view.integrity === "sealed" ? [] : [noticeBanner("caution", "當輪報價未封存", "僅顯示教學與查詢入口，不把舊報價當成即時資料")]), menuText(statusText, "sm", T.ink), menuText("本入口整合逐約報價查詢與 4 種標準期權策略教學範例；請向右滑動查看教學卡片。", "xs", T.subtle)], { backgroundColor: T.paper, paddingAll: "xl" }),
      menuBox(preferredNavActions(navActions).map(([l, c]) => menuAction(l, c)), { ...footerStyle })), ...(buildEducationalStrategyFlex()[0] as any).contents.contents.slice(0, 4)]);
  }
  if (/^(?:最新期權|最新期权)(?:\s*文字)?$/i.test(command)) {
    const view = await pinPublicSnapshot(env);
    return optionsUnavailableReport("MARKET", null, view.integrity === "sealed" ? "當輪已封存快照的契約物件集合不含期權物件（OPTION_DATA_NOT_ADMITTED）；未封存殘留鍵不構成可用報價。" : "目前沒有已封存驗收的公開期權快照（OPTION_DATA_UNAVAILABLE）；舊殘留鍵不構成可用報價。", isText);
  }
  const potentialReport = /^(?:潛力報告|潜力报告)\s*([A-Za-z]{1,5})(?:\s*文字)?$/i.exec(command), orderView = /^(?:訂單實現榜|订单实现榜|訂單榜)(?:\s*文字)?$/i.test(command);
  if (potentialReport || orderView || /^(?:潛力榜|潜力榜|資料驅動潛力榜|潛力\s*top\s*20)(?:\s*文字)?$/i.test(command)) {
    const overview = await loadFreshMacroDocument(env, await pinPublicSnapshot(env)), validated = validatePotentialRanking(overview?.potential_ranking);
    if (!validated) { const macro = macroOverviewState(overview), note = phaseKnowledgeWithheldNotice(macro.kind === "VALID" ? macro.overview : null); return panel("資料驅動潛力榜", "本輪未封存", ["資料暫不可用：本輪封存快照沒有可驗證的資料驅動潛力榜。", "不以模型生成、舊資料或其他清單代替。", ...(note ? [note] : [])], [["TOP5 產業總覽", "TOP5產業總覽"], ["回功能選單", "選單"]], isText); }
    const ranking = freshPotentialCompanyData(validated, String(overview!.generated_at));
    return potentialReport ? buildPotentialReport(ranking, potentialReport[1]!, String(overview!.generated_at), isText) : orderView ? (isText ? buildOrderRealizationText(ranking) : buildOrderRealizationFlex(ranking)) : (isText ? buildPotentialRankingText(ranking) : buildPotentialRankingFlex(ranking));
  }
  const cardMatch = /^(?:宏觀產業\s*卡片|宏觀產業卡片)\s+([A-Za-z0-9_-]+)(?:\s*文字)?$/i.exec(command), deepMatch = /^(?:宏觀產業\s*深度化分析|宏觀產業深度化分析)\s+([A-Za-z0-9_-]+)(?:\s*文字)?$/i.exec(command);
  if (cardMatch || deepMatch) {
    const isCard = Boolean(cardMatch), id = (cardMatch ?? deepMatch)![1]!.toLowerCase(), view = await pinPublicSnapshot(env), entry = view.integrity === "sealed" ? await sealedMacroEntry(env, view, id, isCard ? "card" : "deep") : null;
    if (entry) return isCard ? (isText ? buildMacroIndustryCardText(entry as MacroIndustryCard) : buildMacroIndustryCardFlex(entry as MacroIndustryCard)) : (isText ? buildMacroDeepAnalysisText(entry as MacroDeepAnalysis) : buildMacroDeepAnalysisFlex(entry as MacroDeepAnalysis));
    return isCard ? panel("宏觀產業卡片", "卡片未封存准入", [`MACRO_CARD_UNAVAILABLE：宏觀產業卡片「${id}」目前未在已驗收封存快照中。`, "不以模型生成、未經審查草稿或推測數據替代正式產業卡片。"], MACRO_NAV, isText)
      : panel("宏觀產業深度化分析", "深度報告未封存准入", [`MACRO_DEEP_UNAVAILABLE：產業「${id}」深度化分析未在已驗收封存快照中。`, "深度化分析必須具備需求→供給→瓶頸→定價→資本支出→競爭→受益者→催化劑→風險→證偽10維完整展開與公開文獻引用。"], MACRO_NAV, isText);
  }
  const eduMatch = /^(?:期權教學|期權策略教學|期權教學範例|期權策略範例)(?:\s+([a-zA-Z0-9_\u4e00-\u9fa5]+))?(?:\s*文字)?$/i.exec(command);
  if (eduMatch) {
    const rawStrat = eduMatch[1]?.trim().toLowerCase(); if (!rawStrat) return isText ? buildEducationalStrategyText() : buildEducationalStrategyFlex();
    const id = STRATEGY_ALIASES[rawStrat]; if (!id) return panel("期權策略教學", "未知策略代號", [`UNKNOWN_STRATEGY：未知的期權策略代號「${rawStrat}」。`, "系統僅提供以下四種標準教學範例策略：", "• covered_call（Covered Call / 掩護性買權）", "• cash_secured_put（Cash-Secured Put / 現金擔保賣權）", "• bull_call_spread（Bull Call Spread / 買權多頭價差）", "• protective_put（Protective Put / 保護性賣權）"], [["查看全部教學", "期權教學"], ["回功能選單", "選單"]], isText);
    return isText ? buildEducationalStrategyText(id) : buildEducationalStrategyFlex(id);
  }
  if (new RegExp(`^(?:(?:${CYCLE_WORDS})\\s*)?(?:${ALIAS_SUFFIX})(?:\\s*文字)?$`, "i").test(command)) return panel("期權指引指令說明", "公開備兌買權行情觀察", [
    "指令格式：輸入「股票代號 選擇權推薦」或「股票代號 covered call」（例：NVDA covered call、NVDA 每月期權指引）。", "週期設定：未指定週期時預設顯示「每週期權」；亦可指定「每週」或「每月」。",
    "策略範圍：本服務僅提供已封存之公開備兌買權（Covered Call）延遲行情觀察，非個人化投資建議，不下單。", "教學資源：如欲了解不同期權策略原理，請輸入「期權教學」。"], [["範例：NVDA covered call", "NVDA covered call"], ["期權策略教學", "期權教學"], ["回功能選單", "選單"]], isText);
  const unsupported = new RegExp(`^(${TICKER})\\s*(?:(${CYCLE_WORDS})\\s*)?(${UNSUPPORTED_STRATEGY})(?:\\s*文字)?$`, "i").exec(command), nonTicker = (s: string) => ["教學", "試算說明", "HELP", "TOP20"].includes(s.toUpperCase()) || /每[週周月]|期[權权]|選擇權|选择权|教學|試算|指引|建議|建议|推薦|推荐|covered|options?/i.test(s);
  if (unsupported && !nonTicker(unsupported[1]!)) { const t = unsupported[1]!.toUpperCase(); return panel("策略尚未支援", `${t}｜僅提供備兌買權`, [`您查詢的策略「${unsupported[3]!}」目前非公開行情觀察支援範圍。`, "本服務目前僅提供已封存之公開「備兌買權（Covered Call）」延遲行情觀察，無裸賣（Naked Option）、賣權（Put）、價差（Spread）等其他策略之報價或推估，且不下單、不連券商。", "如欲了解各類標準期權策略之損益模型與教學範例，請輸入「期權教學」。"], [[`查 ${t} 每週期權`, `${t} 每週期權`], [`查 ${t} 每月期權`, `${t} 每月期權`], ["期權策略教學", "期權教學"], ["回功能選單", "選單"]], isText); }
  const quoteMatch = new RegExp(`^(${TICKER})\\s*(${CYCLE_WORDS})\\s*(?:期權|期权|選擇權|选择权|options?)(?:\\s*文字)?$`, "i").exec(command) || new RegExp(`^(${TICKER})\\s*()(?:期權|期权|選擇權|选择权)(?:\\s*文字)?$`, "i").exec(command)
    || new RegExp(`^(?:(?:期權|期权|選擇權|选择权)\\s*|options?\\s+)(${TICKER})\\s*(${CYCLE_WORDS})?(?:\\s*文字)?$`, "i").exec(command) || new RegExp(`^(${TICKER})\\s*(?:(${CYCLE_WORDS})\\s*)?(${ALIAS_SUFFIX})(?:\\s*文字)?$`, "i").exec(command);
  if (quoteMatch && !nonTicker(quoteMatch[1]!)) {
    const typed = quoteMatch[1]!, ticker = typed.toUpperCase(), periodRaw = quoteMatch[2], explicitPeriod = Boolean(periodRaw), period = periodRaw && /每月|monthly/i.test(periodRaw) ? "monthly" : "weekly", now = Date.now(), view = await pinPublicSnapshot(env);
    if (view.integrity !== "sealed") return optionsUnavailableReport(ticker, period, "目前無已封存驗收之公開期權快照（OPTION_DATA_UNAVAILABLE）；殘留鍵不構成可用報價。", isText);
    const label = period === "weekly" ? (new RegExp(ALIAS_SUFFIX, "i").test(command) && !periodRaw ? "每週期權（預設）" : "每週期權") : "每月期權"; let notInSnapshotAt = "";
    const renderFound = async (d: Awaited<ReturnType<typeof loadDetailedOptionObservation>>, shown: string, lbl: string, note: string | null) => {
      const effPeriod = d.period ?? period;
      const matched = typeof d.ticker === "string" ? d.ticker : "", stQ = optionStockholmQuery(matched, d.quote!.currency), idQ = matched.trim() === "" ? null : (stQ || `ticker ${matched}`); let catalog: GlobalIdentityCatalog | null = null;
      if (idQ !== null) { const p = parseIdentityRequest(idQ).parsed; if (p && (stQ !== "" ? p.suffixHint?.rawSuffix === ".ST" : p.isTickerPrefix === true)) { try { catalog = await loadIdentityCatalogForQuery(view, idQ); } catch { catalog = null; } } }
      if (!admitPublicOption(d.quote!, Date.now()).ok) return { handled: true, messages: optionsUnavailableReport(d.ticker ?? shown, effPeriod, OPTION_RIGHTS_NOT_ADMITTED_ZH, isText) };
      const idRes = catalog ? (stQ !== "" ? resolveGlobalIdentity(catalog, stQ) : findUsIdentityConflict(catalog, matched)) : null;
      if (idRes?.status === "UNAVAILABLE" && idRes.reason.startsWith("IDENTITY_CONFLICT:")) return { handled: true, messages: optionsUnavailableReport(d.ticker ?? shown, effPeriod, `${idRes.reason}（期權查詢不選擇其中任何一筆。）`, isText) };
      try { const msgs = buildCoveredCallMessages(d.quote!, lbl, isText ? "text" : "flex"); return { handled: true, messages: note ? [{ type: "text", text: note } as LineOutboundMessage, ...msgs].slice(0, 5) : msgs }; }
      catch (err) { if (!(err instanceof OptionRightsNotAdmittedError)) throw err; return { handled: true, messages: optionsUnavailableReport(d.ticker ?? shown, effPeriod, OPTION_RIGHTS_NOT_ADMITTED_ZH, isText) }; }
    };
    const answer = async (keys: string[], shown: string, note: string | null): Promise<{ handled: boolean; messages: LineOutboundMessage[] | null }> => {
      const d = await loadDetailedOptionObservation(view, keys, period, now, optionsMaxAgeMs);
      if (d.status === "FOUND") return renderFound(d, shown, label, note);
      if (d.status === "PERIOD_UNAVAILABLE") {
        if (!explicitPeriod && period === "weekly") {
          const mo = await loadDetailedOptionObservation(view, keys, "monthly", now, optionsMaxAgeMs);
          if (mo.status === "FOUND") return renderFound(mo, shown, "每月期權（本檔無週選）", note ?? "本檔本輪無每週期權，以下自動顯示最近每月期權觀察。");
        }
        const disp = d.ticker ?? shown, nordic = nordicReadFailureReason(disp, d.unavailable);
        if (nordic) return { handled: true, messages: optionsUnavailableReport(disp, period, (note ?? "") + nordic, isText, true) };
        const perStrat = d.strategyReasons ? `備兌買權：${d.strategyReasons.cc}\n現金擔保賣權：${d.strategyReasons.csp}\n領口策略：${d.strategyReasons.collar}` : d.unavailable;
        return { handled: true, messages: optionsUnavailableReport(disp, period, perStrat ? `${note ?? ""}${perStrat}（已封存之公開觀察）` : `${note ?? ""}本輪封存資料沒有 ${disp} 的${period === "weekly" ? "每週期權" : "每月期權"}觀察。`, isText) };
      }
      const errMap: Partial<Record<typeof d.status, [string, string]>> = {
        QUOTE_INVALID_OR_STALE: [shown, "封存之期權觀察未通過驗證（報價無效或逾時），已拒絕顯示。"], RIGHTS_NOT_ADMITTED: [d.ticker ?? shown, OPTION_RIGHTS_NOT_ADMITTED_ZH],
        DOCUMENT_STALE: [shown, `期權快照已逾時（產生於 ${d.docGeneratedAt}，超過 ${optionsMaxAgeHoursText(optionsMaxAgeMs)} 小時有效上限）；已拒絕顯示過期報價。`],
        DOCUMENT_INVALID_OR_UNREADABLE: [shown, "封存期權物件無法驗證或讀取，已拒絕顯示。"], DOCUMENT_ABSENT: [shown, "當輪已封存快照不含期權物件（OPTION_DATA_NOT_ADMITTED）；無已驗證之公開報價。"],
        SNAPSHOT_UNAVAILABLE: [shown, "目前無已封存驗收之公開期權快照（OPTION_DATA_UNAVAILABLE）；殘留鍵不構成可用報價。"] };
      if (errMap[d.status]) return { handled: true, messages: optionsUnavailableReport(errMap[d.status]![0], period, errMap[d.status]![1], isText) };
      if (typeof d.docGeneratedAt === "string") notInSnapshotAt = d.docGeneratedAt; return { handled: false, messages: null };
    };
    let route = adrRoute(typed); if (!route && /^[A-Z0-9]/i.test(typed)) { const direct = await answer(optionTickerKeys(ticker), ticker, null); if (direct.handled) return direct.messages; }
    let record: GlobalIdentityRecord | null = null;
    if (!route) {
      const res = resolveGlobalIdentity(await loadIdentityCatalogForQuery(view, typed), typed);
      if (res.status === "RESOLVED") { record = res.record; route = adrRoute(observationSymbol(record)); }
      else if (res.status === "NEEDS_MARKET_SELECTION") { const shown = res.candidates.slice(0, 5), omitted = res.candidates.length > shown.length ? `已顯示 ${shown.length}/${res.candidates.length} 筆候選，尚有其他掛牌未顯示；` : ""; return optionsUnavailableReport(ticker, period, `此名稱對應多個掛牌：${shown.map(c => `${c.symbol}（${c.venue}）`).join("、")}；${omitted}請以精確代號查詢期權。`, isText); }
      else if (res.status === "UNAVAILABLE" && res.reason.startsWith("IDENTITY_CONFLICT:")) return optionsUnavailableReport(ticker, period, `${res.reason}（期權查詢不選擇其中任何一筆。）`, isText);
    }
    if (route) { const via = await answer(optionTickerKeys(route.adr), route.adr, adrNote(route)); return via.handled ? via.messages : optionsUnavailableReport(ticker, period, `${adrNote(route)}本輪封存資料沒有 ${route.adr} 的期權觀察。`, isText); }
    if (record && !marketHasOptions(record.market)) return optionsUnavailableReport(ticker, period, uncoveredReason(record), isText, true);
    if (record) { const sym = observationSymbol(record), via = await answer([sym], sym, null); return via.handled ? via.messages : optionsUnavailableReport(ticker, period, `${sym}（${record.venue}）：本輪封存資料沒有此掛牌的期權觀察。`, isText); }
    return optionsUnavailableReport(ticker, period, `本輪封存快照未包含 ${ticker} 之期權觀察（本輪期權資料未收錄${notInSnapshotAt ? `；期權資料時間 ${notInSnapshotAt}` : ""}）；不推估無報價標的。`, isText);
  }
  return v213Top20LineAnswer(env, query);
}