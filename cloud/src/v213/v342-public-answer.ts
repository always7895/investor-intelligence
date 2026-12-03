/** v3.8.0 compact v342 public answer: the sealed option cards, option education, global option source status and the macro
 * data-request panels (potential ranking, order realization, macro data notes, macro card/deep), extracted from the retired
 * v213 rich menu. Callers: v342-options-legacy.ts and v342-macro.ts. */
import type { ParsedQuery } from "../core";
import { assertLineMessages, type LineOutboundMessage } from "../line-messages";
import { loadDetailedOptionObservation, loadOptionObservation, observationSymbol, optionStockholmQuery, optionTickerKeys } from "./market-observations";
import { adrNote, adrRoute, GLOBAL_SOURCE_STATUS_COMMAND, isGlobalSourceStatusCommand, marketHasOptions, nordicReadFailureReason, uncoveredReason } from "./option-routes";
import { buildOptionsCoverageMessages, loadOptionsCoverage } from "./options-coverage";
import { OPTIONS_MAX_AGE_DEFAULT_MS, optionsMaxAgeHoursText } from "./options-max-age";
import { findUsIdentityConflict, parseIdentityRequest, resolveGlobalIdentity, type GlobalIdentityCatalog, type GlobalIdentityRecord } from "./global-identity";
import { loadIdentityCatalogForQuery } from "./identity-shards";
import { buildCoveredCallMessages, validateCoveredCallCycle } from "./covered-call";
import { admitPublicOption, OPTION_RIGHTS_NOT_ADMITTED_ZH, OptionRightsNotAdmittedError } from "./public-options-admission";
import { pinPublicSnapshot } from "./public-snapshot";
import { freshPotentialCompanyData, loadFreshMacroDocument } from "./macro-freshness";
import { v213Top20LineAnswer } from "./top20-presentation";
import type { V213Top20Env } from "./top20-report";
import { LINE_THEME as T, altSummary, bulletRow, disclosureLine, footerStyle, menuAction, menuBox, menuText, productHeader, section, sectionTitle, shortAltText, noticeBanner } from "./line-theme";
import { humanizeStatusText } from "./status-labels";
import {
  buildEducationalStrategyFlex,
  buildEducationalStrategyText,
} from "./educational-options";
import {
  buildMacroDeepAnalysisFlex,
  buildMacroDeepAnalysisText,
  buildMacroIndustryCardFlex,
  buildMacroIndustryCardText,
  macroOverviewState,
  phaseKnowledgeWithheldNotice,
} from "./macro-industry-product";
import type {
  MacroDeepAnalysis,
  MacroIndustryCard,
  OptionContractQuote,
} from "./market-product-schema";
import { validateMacroDeepAnalysis, validateMacroIndustryCard } from "./market-product-schema";
import {
  buildOrderRealizationFlex, buildOrderRealizationText, buildPotentialRankingFlex, buildPotentialRankingText, buildPotentialReport,
  validatePotentialRanking,
} from "./potential-ranking";
import {
  buildOptionContractFlex,
  buildOptionContractText,
  OPTIONS_PRODUCT_KEY,
  optionsUnavailableReport,
} from "./options-product";

type Env = V213Top20Env & { V213_LINE_PRESENTATION?: string };

/** Industry card and deep analysis travel inside the sealed TOP5 overview (the seal admits one macro
 * object); legacy per-industry keys are read only as a fallback. Invalid entries are ignored. */
async function sealedMacroEntry(env: Env, view: Awaited<ReturnType<typeof pinPublicSnapshot>>, targetId: string, kind: "card" | "deep") {
  const overview = await loadFreshMacroDocument(env, view);
  if (!overview) return null;
  try {
    if (overview && kind === "card" && Array.isArray(overview.industries)) {
      const raw = (overview.industries as Record<string, unknown>[]).find(row => String(row?.industry_id ?? "").toLowerCase() === targetId);
      if (raw) return validateMacroIndustryCard(raw);
    }
    const deep = overview?.deep_analyses as Record<string, unknown> | undefined;
    if (kind === "deep" && deep && typeof deep === "object" && targetId in deep) return validateMacroDeepAnalysis(deep[targetId]);
  } catch {
    return null;
  }
  const legacy = await (kind === "card"
    ? view.json<MacroIndustryCard>([`v213:macro-industry:${targetId}`])
    : view.json<MacroDeepAnalysis>([`v213:macro-deep:${targetId}`]));
  return await loadFreshMacroDocument(env, view) ? legacy : null;
}

export const RICH_MENU_ACTIONS = Object.freeze([
  { label: "每日 TOP20 榜單", text: "TOP20" },
  { label: "宏觀產業分析", text: "宏觀產業分析" },
  { label: "期權與個股快查", text: "期權" },
]);

function panelTextMessages(
  title: string,
  subtitle: string,
  paragraphs: readonly string[],
  actions: readonly (readonly [string, string])[],
): LineOutboundMessage[] {
  const header = `${title}｜${subtitle}`;
  const actionText = actions.length > 0
    ? "快捷指令：\n" + actions.map(([label, command]) => `• ${label}：${command}`).join("\n")
    : "";
  const blocks: string[] = [header, ...paragraphs.map(humanizeStatusText), ...(actionText ? [actionText] : [])].filter(Boolean);

  for (const block of blocks) {
    if (block.length > 4900) throw new Error("V213_PANEL_BLOCK_TOO_LARGE");
  }

  const chunks: string[] = [];
  let current = "";
  for (const block of blocks) {
    if (!current) {
      current = block;
    } else if (current.length + 2 + block.length <= 4900) {
      current += "\n\n" + block;
    } else {
      chunks.push(current);
      current = block;
    }
  }
  if (current) chunks.push(current);

  if (chunks.length < 1 || chunks.length > 5) {
    throw new Error("V213_PANEL_MESSAGE_COUNT_EXCEEDED");
  }
  const messages: LineOutboundMessage[] = chunks.map(text => ({ type: "text", text }));
  assertLineMessages(messages);
  return messages;
}

function preferredNavActions(actions: readonly (readonly [string, string])[]): readonly (readonly [string, string])[] {
  if (actions.length <= 3) return actions;
  // Retain the data-requirements path and the exit while staying within three mobile buttons.
  const back = actions.find(([, command]) => command === "選單");
  const macro = actions.find(([, command]) => command === "宏觀資料說明");
  return [actions[0]!, macro ?? actions[1]!, back ?? actions[2]!];
}

function panel(
  title: string,
  subtitle: string,
  paragraphs: readonly string[],
  actions: readonly (readonly [string, string])[],
  isText = false,
  /** V20: shorter flex bullets and a one-line disclosure; text keeps full paragraphs and every action. */
  flex?: { bullets: readonly string[]; disclosure?: string; actions?: readonly (readonly [string, string])[]; plainBullets?: boolean; disclosureInFooter?: boolean },
): LineOutboundMessage[] {
  if (isText) return panelTextMessages(title, subtitle, paragraphs, actions);
  const bullets = flex?.bullets ?? paragraphs;
  const messages: LineOutboundMessage[] = [{ type: "flex", altText: altSummary({ topic: title, status: subtitle, next: actions[0]?.[0] ?? "點選下方按鈕" }),
    contents: { type: "carousel", contents: [{
    type: "bubble", size: "mega",
    header: productHeader("韭菜守護者 · 公開研究", title),
    body: menuBox([
      ...(flex?.plainBullets ? bullets.map(p => bulletRow(p)) : [section(subtitle, bullets.map(p => bulletRow(p)), "detail")]),
      ...(flex?.disclosure && !flex.disclosureInFooter ? [disclosureLine([flex.disclosure])] : []),
    ], { backgroundColor: T.paper, paddingAll: "lg" }),
    footer: menuBox([
      ...(flex?.disclosure && flex.disclosureInFooter ? [disclosureLine([flex.disclosure])] : []),
      ...preferredNavActions(flex?.actions ?? actions).map(([label, command]) => menuAction(label, command)),
    ], { ...footerStyle }),
  }] } }];
  assertLineMessages(messages);
  return messages;
}
const NAV = RICH_MENU_ACTIONS.map(a => [a.label, a.text] as const);

const STRATEGY_ALIASES: Record<string, "covered_call" | "cash_secured_put" | "bull_call_spread" | "protective_put"> = {
  covered_call: "covered_call",
  coveredcall: "covered_call",
  cc: "covered_call",
  "掩護性買權": "covered_call",
  "現股配買權": "covered_call",

  cash_secured_put: "cash_secured_put",
  cashsecuredput: "cash_secured_put",
  csp: "cash_secured_put",
  "現金擔保賣權": "cash_secured_put",
  "現金擔保賣出賣權": "cash_secured_put",

  bull_call_spread: "bull_call_spread",
  bullcallspread: "bull_call_spread",
  bcs: "bull_call_spread",
  "買權多頭價差": "bull_call_spread",
  "多頭價差": "bull_call_spread",

  protective_put: "protective_put",
  protectiveput: "protective_put",
  pp: "protective_put",
  "保護性賣權": "protective_put",
  "現股配賣權": "protective_put",
};

const ALIAS_SUFFIX = String.raw`期權指引|期权指引|期權建議|期权建议|選擇權推薦|选择权推荐|covered\s+call`;
const CYCLE_WORDS = String.raw`每週|每周|每月|weekly|monthly`;
const UNSUPPORTED_STRATEGY = String.raw`put|puts|call|calls|spread|spreads|csp|straddle|strangle|condor|iron condor|賣權|买权|買權|买权|價差|价差|現金擔保賣權|现金担保卖权|裸賣|裸卖|跨式|勒式`;

function optionsAliasHelp(isText: boolean): LineOutboundMessage[] {
  return panel(
    "期權指引指令說明",
    "公開備兌買權行情觀察",
    [
      "指令格式：輸入「股票代號 選擇權推薦」或「股票代號 covered call」（例：NVDA covered call、NVDA 每月期權指引）。",
      "週期設定：未指定週期時預設顯示「每週期權」；亦可指定「每週」或「每月」。",
      "策略範圍：本服務僅提供已封存之公開備兌買權（Covered Call）延遲行情觀察，非個人化投資建議，不下單。",
      "教學資源：如欲了解不同期權策略原理，請輸入「期權教學」。",
    ],
    [
      ["範例：NVDA covered call", "NVDA covered call"],
      ["期權策略教學", "期權教學"],
      ["回功能選單", "選單"],
    ],
    isText,
  );
}

function optionsUnsupportedStrategyHelp(ticker: string, strategy: string, isText: boolean): LineOutboundMessage[] {
  return panel(
    "策略尚未支援",
    `${ticker}｜僅提供備兌買權`,
    [
      `您查詢的策略「${strategy}」目前非公開行情觀察支援範圍。`,
      "本服務目前僅提供已封存之公開「備兌買權（Covered Call）」延遲行情觀察，無裸賣（Naked Option）、賣權（Put）、價差（Spread）等其他策略之報價或推估，且不下單、不連券商。",
      "如欲了解各類標準期權策略之損益模型與教學範例，請輸入「期權教學」。",
    ],
    [
      [`查 ${ticker} 每週期權`, `${ticker} 每週期權`],
      [`查 ${ticker} 每月期權`, `${ticker} 每月期權`],
      ["期權策略教學", "期權教學"],
      ["回功能選單", "選單"],
    ],
    isText,
  );
}

/** Exact v342 public commands only (options, option education/source status, macro data requests). Runs AFTER real LINE admission/rate limiting,
 * in the same request-pinned public view as Top20. No model or private fallback.
 * The primary macro home routes to TOP5 overview or shortfall report.
 */
export async function v213PublicLineAnswer(env: Env, query: ParsedQuery, answerOptions?: { readonly optionsMaxAgeMs?: number }): Promise<LineOutboundMessage[] | string | null> {
  // The option-observation age limit is a per-call argument (6 h unless the caller, the v3.4.3 option path, passes its own).
  const optionsMaxAgeMs = answerOptions?.optionsMaxAgeMs ?? OPTIONS_MAX_AGE_DEFAULT_MS;
  const isEnvText = env.V213_LINE_PRESENTATION === "text";
  // Trailing punctuation never changes a command ("TOP20。", "NVDA 每月期權！"; NFKC already folded full-width forms).
  const command = query.normalized.replace(/[\s。.!?~～]+$/u, "");
  const commandText = isEnvText || /文字\s*$/i.test(command);
  // v3.8.0: the v342 callers forward only option, option-education/source-status and macro data-request commands
  // (v342-options-legacy.ts, v342-macro.ts); the retired v213 bottleneck/Top20/menu/macro-home branches were removed.
  if (/^(?:宏觀資料說明|宏观资料说明)$/.test(command)) return panel("宏觀數據要求", "數值、期間、單位、發布日期必須分開", [
    "GDP：實質／名目及年度／季度口徑；CPI：指數水準不能當年增率；利率：政策利率不能當公司融資成本；匯率：必須有貨幣對與報價方向。",
    "保留原始來源、資料期、修訂、取得時間與再散布資格；World Bank、BLS、ECB來源健康不代表最新數值已完成驗收。",
    "Serenity是主要公開研究視角；Leopold為CONTEXT_ONLY。宏觀情境不能直接證明單一公司訂單、瓶頸或股價漲幅。",
  ], NAV, isEnvText);

  // --- Global options SOURCE and GAP status (metadata only; an exact command handled BEFORE the broad options matching) ---
  // The loader validates the sealed `v213:options-coverage:v1` object, cross-checks the canonical catalog and recomputes any admitted
  // row from the sealed options body of the same snapshot; the formatter prints only that verified result. It adds no market support.
  if (isGlobalSourceStatusCommand(command)) {
    const view = await pinPublicSnapshot(env);
    return buildOptionsCoverageMessages(await loadOptionsCoverage(view, Date.now(), optionsMaxAgeMs), true, optionsMaxAgeMs);
  }

  // --- Primary Options Entry: 期權 / 期權與個股快查 ---
  if (/^(?:期權|期权|選擇權|选择权|期權與個股快查|期权与个股快查)(?:\s*文字)?$/i.test(command)) {
    const isText = isEnvText || /文字\s*$/i.test(command);
    const view = await pinPublicSnapshot(env);
    const statusTextBase = view.integrity === "sealed"
      ? "保守期權三策略：備兌買權（持股賣買權）、現金擔保賣權（備現金賣賣權）、領口（持股＋買保護賣權＋賣買權）；觀察清單內美股（Yahoo Finance／Nasdaq，延遲、非官方）與 Nasdaq Stockholm（延遲）每小時更新；每週＝當週到期。清單外標的維持不可用；某策略無雙邊報價時只該策略顯示無資料。"
      : "OPTION_DATA_UNAVAILABLE：目前沒有已封存驗收的公開期權快照；舊鍵 options:latest／latest_options 殘留或存在本身不計為可用，不代表權利金為0或沒有風險。";
    const statusText = humanizeStatusText(`${statusTextBase} 各市場來源與缺口狀態：輸入「${GLOBAL_SOURCE_STATUS_COMMAND}」（僅來源說明，非即時報價）。`);

    const navActions = [
      ["範例：NVDA 每月期權", "NVDA 每月期權"],
      ["期權試算說明", "期權試算說明"],
      ["TOP20 個股入口", "TOP20"],
      ["回功能選單", "選單"],
    ] as const;

    if (isText) {
      const overviewMessages = panelTextMessages("期權與個股快查", "股票代號 → 每週／每月 → 報價與風險", [
        statusText,
        "查詢例：NVDA 每週期權、AAPL 每月期權（僅格式範例，不是推薦）。個股資訊請輸入股票代號；完整深度產品仍須封存驗收。",
        "「代號 每週期權／每月期權」只顯示已封存的延遲觀察：到期日/DTE、履約價、Bid/Ask、建議賣出限價、Delta、OI/成交量及收益（距到期 7 天以上標示年化，不足 7 天只列期間報酬）；限價不保證成交。未註明週期時顯示每週；每週為當週最近的到期日，本週已無週選才顯示下週。",
        "無自動報價時可用「期權試算說明」做本次輸入的算術試算；結果標示未驗證，不存持倉、不連IBKR、不下單。",
        "以下提供 4 種標準期權教學策略卡片（教學範例，非推薦）：",
      ], navActions);

      const eduMessages = buildEducationalStrategyText();
      const combined = [overviewMessages[0]!, ...eduMessages.slice(0, 4)];
      assertLineMessages(combined);
      return combined;
    }

    const overviewBubble = {
      type: "bubble" as const,
      size: "mega" as const,
      header: productHeader("韭菜守護者 · 公開研究", "期權與個股快查"),
      body: menuBox([
        sectionTitle("股票代號 → 每週／每月 → 報價與風險"),
        ...(view.integrity === "sealed" ? [] : [noticeBanner("caution", "當輪報價未封存", "僅顯示教學與查詢入口，不把舊報價當成即時資料")]),
        menuText(statusText, "sm", T.ink),
        menuText("本入口整合逐約報價查詢與 4 種標準期權策略教學範例；請向右滑動查看教學卡片。", "xs", T.subtle),
      ], { backgroundColor: T.paper, paddingAll: "xl" }),
      footer: menuBox(preferredNavActions(navActions).map(([label, cmd]) => menuAction(label, cmd)), { ...footerStyle }),
    };

    const eduFlex = buildEducationalStrategyFlex();
    const eduBubbles = (eduFlex[0] as any).contents.contents;
    const allBubbles = [overviewBubble, ...eduBubbles.slice(0, 4)];

    const messages: LineOutboundMessage[] = [{
      type: "flex",
      altText: shortAltText("期權與個股快查｜策略教學與公開報價"),
      contents: {
        type: "carousel",
        contents: allBubbles,
      },
    }];
    assertLineMessages(messages);
    return messages;
  }

  // --- Legacy / Direct latest options command ---
  if (/^(?:最新期權|最新期权)(?:\s*文字)?$/i.test(command)) {
    const isText = isEnvText || /文字\s*$/i.test(command);
    const view = await pinPublicSnapshot(env);
    return optionsUnavailableReport(
      "MARKET",
      null,
      view.integrity === "sealed"
        ? "當輪已封存快照的契約物件集合不含期權物件（OPTION_DATA_NOT_ADMITTED）；未封存殘留鍵不構成可用報價。"
        : "目前沒有已封存驗收的公開期權快照（OPTION_DATA_UNAVAILABLE）；舊殘留鍵不構成可用報價。",
      isText,
    );
  }

  // --- Data-driven potential ranking, sealed inside the TOP5 overview object ---
  const potentialReport = /^(?:潛力報告|潜力报告)\s*([A-Za-z]{1,5})(?:\s*文字)?$/i.exec(command);
  const orderView = /^(?:訂單實現榜|订单实现榜|訂單榜)(?:\s*文字)?$/i.test(command);
  if (potentialReport || orderView || /^(?:潛力榜|潜力榜|資料驅動潛力榜|潛力\s*top\s*20)(?:\s*文字)?$/i.test(command)) {
    const isText = isEnvText || /文字\s*$/i.test(command);
    const view = await pinPublicSnapshot(env);
    const overview = await loadFreshMacroDocument(env, view);
    const validatedRanking = validatePotentialRanking(overview?.potential_ranking);
    if (!validatedRanking) {
      const macro = macroOverviewState(overview);
      const knowledgeNotice = phaseKnowledgeWithheldNotice(macro.kind === "VALID" ? macro.overview : null);
      return panel("資料驅動潛力榜", "本輪未封存", [
        "資料暫不可用：本輪封存快照沒有可驗證的資料驅動潛力榜。",
        "不以模型生成、舊資料或其他清單代替。",
        ...(knowledgeNotice ? [knowledgeNotice] : []),
      ], [["TOP5 產業總覽", "TOP5產業總覽"], ["回功能選單", "選單"]], isText);
    }
    const ranking = freshPotentialCompanyData(validatedRanking, String(overview!.generated_at));
    if (potentialReport) return buildPotentialReport(ranking, potentialReport[1]!, String(overview!.generated_at), isText);
    if (orderView) return isText ? buildOrderRealizationText(ranking) : buildOrderRealizationFlex(ranking);
    return isText ? buildPotentialRankingText(ranking) : buildPotentialRankingFlex(ranking);
  }

  const cardMatch = /^(?:宏觀產業\s*卡片|宏觀產業卡片)\s+([A-Za-z0-9_-]+)(?:\s*文字)?$/i.exec(command);
  if (cardMatch) {
    const isText = isEnvText || /文字\s*$/i.test(command);
    const targetId = cardMatch[1]!.toLowerCase();
    const view = await pinPublicSnapshot(env);
    if (view.integrity === "sealed") {
      const card = await sealedMacroEntry(env, view, targetId, "card") as MacroIndustryCard | null;
      if (card) {
        return isText ? buildMacroIndustryCardText(card) : buildMacroIndustryCardFlex(card);
      }
    }
    const lines = [
      `MACRO_CARD_UNAVAILABLE：宏觀產業卡片「${targetId}」目前未在已驗收封存快照中。`,
      "不以模型生成、未經審查草稿或推測數據替代正式產業卡片。",
    ];
    return panel("宏觀產業卡片", "卡片未封存准入", lines, [["回 TOP5 產業總覽", "TOP5產業總覽"], ["回功能選單", "選單"]], isText);
  }

  const deepMatch = /^(?:宏觀產業\s*深度化分析|宏觀產業深度化分析)\s+([A-Za-z0-9_-]+)(?:\s*文字)?$/i.exec(command);
  if (deepMatch) {
    const isText = isEnvText || /文字\s*$/i.test(command);
    const targetId = deepMatch[1]!.toLowerCase();
    const view = await pinPublicSnapshot(env);
    if (view.integrity === "sealed") {
      const deep = await sealedMacroEntry(env, view, targetId, "deep") as MacroDeepAnalysis | null;
      if (deep) {
        return isText ? buildMacroDeepAnalysisText(deep) : buildMacroDeepAnalysisFlex(deep);
      }
    }
    const lines = [
      `MACRO_DEEP_UNAVAILABLE：產業「${targetId}」深度化分析未在已驗收封存快照中。`,
      "深度化分析必須具備需求→供給→瓶頸→定價→資本支出→競爭→受益者→催化劑→風險→證偽10維完整展開與公開文獻引用。",
    ];
    return panel("宏觀產業深度化分析", "深度報告未封存准入", lines, [["回 TOP5 產業總覽", "TOP5產業總覽"], ["回功能選單", "選單"]], isText);
  }

  // --- Standalone Educational Options Strategies ---
  const eduMatch = /^(?:期權教學|期權策略教學|期權教學範例|期權策略範例)(?:\s+([a-zA-Z0-9_\u4e00-\u9fa5]+))?(?:\s*文字)?$/i.exec(command);
  if (eduMatch) {
    const isText = isEnvText || /文字\s*$/i.test(command);
    const rawStrat = eduMatch[1]?.trim().toLowerCase();
    if (!rawStrat) {
      return isText ? buildEducationalStrategyText() : buildEducationalStrategyFlex();
    }
    const canonicalId = STRATEGY_ALIASES[rawStrat];
    if (!canonicalId) {
      const errLines = [
        `UNKNOWN_STRATEGY：未知的期權策略代號「${rawStrat}」。`,
        "系統僅提供以下四種標準教學範例策略：",
        "• covered_call（Covered Call / 掩護性買權）",
        "• cash_secured_put（Cash-Secured Put / 現金擔保賣權）",
        "• bull_call_spread（Bull Call Spread / 買權多頭價差）",
        "• protective_put（Protective Put / 保護性賣權）",
      ];
      return panel("期權策略教學", "未知策略代號", errLines, [["查看全部教學", "期權教學"], ["回功能選單", "選單"]], isText);
    }
    return isText ? buildEducationalStrategyText(canonicalId) : buildEducationalStrategyFlex(canonicalId);
  }

  // --- Options Quote Functional Queries ---
  // A ticker may carry a share class after a space as the stock lookup shows it (VOLV B, NDA SE, OCTV SDB).
  // Without a cycle word only the Chinese option words count after a ticker ("NVDA 期權"), so English such as
  // "call options" is never read as a ticker.
  // A ticker, or (operator 2026-09-27) a Chinese company name such as 台積電, resolved through the sealed identity shards.
  const TICKER = String.raw`[A-Z0-9][A-Z0-9./-]{0,14}(?: [A-Z]{1,3})?|[\u4e00-\u9fff]{2,8}`;

  // Check alias-only query without ticker
  if (new RegExp(`^(?:(?:${CYCLE_WORDS})\\s*)?(?:${ALIAS_SUFFIX})(?:\\s*文字)?$`, "i").test(command)) {
    return optionsAliasHelp(isEnvText || /文字\s*$/i.test(command));
  }

  // Check unsupported strategy query for a ticker
  const unsupportedMatch = new RegExp(`^(${TICKER})\\s*(?:(${CYCLE_WORDS})\\s*)?(${UNSUPPORTED_STRATEGY})(?:\\s*文字)?$`, "i").exec(command);
  if (unsupportedMatch && !["教學", "試算說明", "HELP", "TOP20"].includes(unsupportedMatch[1]!.toUpperCase())
    && !/每[週周月]|期[權权]|選擇權|选择权|教學|試算|指引|建議|建议|推薦|推荐|covered|options?/i.test(unsupportedMatch[1]!)) {
    return optionsUnsupportedStrategyHelp(unsupportedMatch[1]!.toUpperCase(), unsupportedMatch[3]!, isEnvText || /文字\s*$/i.test(command));
  }

  const quoteMatch = new RegExp(`^(${TICKER})\\s*(每週|每周|每月|weekly|monthly)\\s*(?:期權|期权|選擇權|选择权|options?)(?:\\s*文字)?$`, "i").exec(command)
    || new RegExp(`^(${TICKER})\\s*()(?:期權|期权|選擇權|选择权)(?:\\s*文字)?$`, "i").exec(command)
    || new RegExp(`^(?:(?:期權|期权|選擇權|选择权)\\s*|options?\\s+)(${TICKER})\\s*(每週|每周|每月|weekly|monthly)?(?:\\s*文字)?$`, "i").exec(command)
    || new RegExp(`^(${TICKER})\\s*(?:(${CYCLE_WORDS})\\s*)?(${ALIAS_SUFFIX})(?:\\s*文字)?$`, "i").exec(command);
  if (quoteMatch) {
    const isText = isEnvText || /文字\s*$/i.test(command);
    const typed = quoteMatch[1]!;
    const ticker = typed.toUpperCase();
    const periodRaw = quoteMatch[2];  // both forms: group 1 ticker, group 2 period (optional after 期權; weekly by default)
    const isAlias = Boolean(new RegExp(ALIAS_SUFFIX, "i").test(command));
    const period = periodRaw && /每月|monthly/i.test(periodRaw) ? "monthly" : "weekly";

    // Non-ticker words filter
    if (!["教學", "試算說明", "HELP", "TOP20"].includes(ticker)
      && !/每[週周月]|期[權权]|選擇權|选择权|教學|試算|指引|建議|建议|推薦|推荐|covered|options?/i.test(typed)) {
      const now = Date.now();
      const view = await pinPublicSnapshot(env);
      if (view.integrity === "sealed") {
        const label = period === "weekly" ? (isAlias && !periodRaw ? "每週期權（預設）" : "每週期權") : "每月期權";
        // Sealed delayed observations of the watch universe (US options and Nasdaq Stockholm options); a note (the ADR
        // route) is shown above the suggestion.
        let notInSnapshotAt = "";
        const answer = async (keys: string[], shown: string, note: string | null): Promise<{ handled: boolean; messages: LineOutboundMessage[] | null }> => {
          const detailed = await loadDetailedOptionObservation(view, keys, period, now, optionsMaxAgeMs);
          if (detailed.status === "FOUND") {
            // CALLER-B2: the identity target is ONLY the exact matched key the FOUND loader guarantees (quote + matchedKey): no case
            // folding, no separator rewriting, no invented alias, no fallback to the typed or shown text.
            const matchedKey = typeof detailed.ticker === "string" ? detailed.ticker : "";
            const stockholmQuery = optionStockholmQuery(matchedKey, detailed.quote!.currency);
            const identityQuery = matchedKey.trim() === "" ? null : (stockholmQuery || `ticker ${matchedKey}`);
            let identityCatalog: GlobalIdentityCatalog | null = null;
            if (identityQuery !== null) {
              // Channel safety is decided BEFORE any read and outside the read catch: the proposed query must parse into the one
              // channel this branch supports (an exact .ST suffix scheme, or the explicit ticker prefix). Not a catalog or rights
              // proof; it keeps an unsupported suffix body out of the name channel. No alias, no forced prefix/suffix metadata,
              // no generic US resolver for a Stockholm key.
              const parsedTarget = parseIdentityRequest(identityQuery).parsed;
              const channelOk = parsedTarget !== undefined
                && (stockholmQuery !== ""
                  ? parsedTarget.suffixHint?.rawSuffix === ".ST"
                  : parsedTarget.isTickerPrefix === true);
              if (channelOk) {
                try {
                  identityCatalog = await loadIdentityCatalogForQuery(view, identityQuery);  // at most one await; only this await is caught
                } catch {
                  identityCatalog = null;  // a validated loader builds well-formed indexes; a malformed shard is already null
                }
              }
            }
            // Unconditional rights recheck: after the optional lookup or its read exception, and before any conflict decision, report
            // or quote - even when the identity lookup was skipped. The renderer keeps its own recheck and typed-error catch.
            if (!admitPublicOption(detailed.quote!, Date.now()).ok) {
              return { handled: true, messages: optionsUnavailableReport(detailed.ticker ?? shown, period, OPTION_RIGHTS_NOT_ADMITTED_ZH, isText) };
            }
            // An empty, whitespace-only or unsupported-suffix target stays NO_EVIDENCE: no identity absence or verified claim.
            let conflictReason: string | null = null;
            if (identityCatalog) {
              const identity = stockholmQuery !== ""
                ? resolveGlobalIdentity(identityCatalog, stockholmQuery)   // existing canonical Stockholm venue resolver, semantics unchanged
                : findUsIdentityConflict(identityCatalog, matchedKey);     // accepted R2 helper: US rows of this exact matched spelling
              if (identity && identity.status === "UNAVAILABLE" && identity.reason.startsWith("IDENTITY_CONFLICT:")) {
                conflictReason = identity.reason;
              }
            }
            // null / no evidence / spelling mismatch keep the admitted-quote behaviour: no verified identity, absence or rights
            // admission is claimed. Bounded diagnostic only, never a numeric quote or a partial candidate.
            if (conflictReason) {
              return { handled: true, messages: optionsUnavailableReport(detailed.ticker ?? shown, period, `${conflictReason}（期權查詢不選擇其中任何一筆。）`, isText) };
            }
            let messages: LineOutboundMessage[];
            try {
              messages = buildCoveredCallMessages(detailed.quote!, label, isText ? "text" : "flex");
            } catch (error) {
              // Only the dedicated typed rights denial (the review window can close between the loader and the renderer) becomes the
              // truthful unavailable report; every other error still propagates and no older data is substituted.
              if (!(error instanceof OptionRightsNotAdmittedError)) throw error;
              return { handled: true, messages: optionsUnavailableReport(detailed.ticker ?? shown, period, OPTION_RIGHTS_NOT_ADMITTED_ZH, isText) };
            }
            return { handled: true, messages: note ? [{ type: "text", text: note } as LineOutboundMessage, ...messages].slice(0, 5) : messages };
          }
          if (detailed.status === "QUOTE_INVALID_OR_STALE") {
            return { handled: true, messages: optionsUnavailableReport(shown, period, "封存之期權觀察未通過驗證（報價無效或逾時），已拒絕顯示。", isText) };
          }
          if (detailed.status === "RIGHTS_NOT_ADMITTED") {
            // Truthful fixed reason: format-valid local observation without public rights admission is refused, never relabeled.
            return { handled: true, messages: optionsUnavailableReport(detailed.ticker ?? shown, period, OPTION_RIGHTS_NOT_ADMITTED_ZH, isText) };
          }
          if (detailed.status === "PERIOD_UNAVAILABLE") {
            const displayTicker = detailed.ticker ?? shown;
            const nordic = nordicReadFailureReason(displayTicker, detailed.unavailable);
            if (nordic) return { handled: true, messages: optionsUnavailableReport(displayTicker, period, (note ?? "") + nordic, isText, true) };
            const perStrategy = detailed.strategyReasons
              ? ["備兌買權：" + detailed.strategyReasons.cc,
                 "現金擔保賣權：" + detailed.strategyReasons.csp,
                 "領口策略：" + detailed.strategyReasons.collar].join("\n")
              : detailed.unavailable;
            const reason = perStrategy
              ? (note ?? "") + perStrategy + "（已封存之公開觀察）"
              : (note ?? "") + "本輪封存資料沒有 " + displayTicker +
                (period === "weekly" ? " 的每週期權" : " 的每月期權") + "觀察。";
            return { handled: true, messages: optionsUnavailableReport(displayTicker, period, reason, isText) };
          }
          if (detailed.status === "DOCUMENT_STALE") {
            return { handled: true, messages: optionsUnavailableReport(shown, period, `期權快照已逾時（產生於 ${detailed.docGeneratedAt}，超過 ${optionsMaxAgeHoursText(optionsMaxAgeMs)} 小時有效上限）；已拒絕顯示過期報價。`, isText) };
          }
          if (detailed.status === "DOCUMENT_INVALID_OR_UNREADABLE") {
            return { handled: true, messages: optionsUnavailableReport(shown, period, "封存期權物件無法驗證或讀取，已拒絕顯示。", isText) };
          }
          if (detailed.status === "DOCUMENT_ABSENT") {
            return { handled: true, messages: optionsUnavailableReport(shown, period, "當輪已封存快照不含期權物件（OPTION_DATA_NOT_ADMITTED）；無已驗證之公開報價。", isText) };
          }
          if (detailed.status === "SNAPSHOT_UNAVAILABLE") {
            return { handled: true, messages: optionsUnavailableReport(shown, period, "目前無已封存驗收之公開期權快照（OPTION_DATA_UNAVAILABLE）；殘留鍵不構成可用報價。", isText) };
          }
          // TICKER_NOT_IN_SNAPSHOT
          if (typeof detailed.docGeneratedAt === "string") notInSnapshotAt = detailed.docGeneratedAt;
          return { handled: false, messages: null };
        };

        let route = adrRoute(typed);
        if (!route && /^[A-Z0-9]/i.test(typed)) {
          const direct = await answer(optionTickerKeys(ticker), ticker, null);
          if (direct.handled) return direct.messages;
        }
        let record: GlobalIdentityRecord | null = null;
        if (!route) {
          const resolution = resolveGlobalIdentity(await loadIdentityCatalogForQuery(view, typed), typed);
          if (resolution.status === "RESOLVED") {
            record = resolution.record;
            route = adrRoute(observationSymbol(record));
          } else if (resolution.status === "NEEDS_MARKET_SELECTION") {
            const shown = resolution.candidates.slice(0, 5);
            const listed = shown.map(c => `${c.symbol}（${c.venue}）`).join("、");
            const omitted = resolution.candidates.length > shown.length
              ? `已顯示 ${shown.length}/${resolution.candidates.length} 筆候選，尚有其他掛牌未顯示；` : "";
            return optionsUnavailableReport(ticker, period, `此名稱對應多個掛牌：${listed}；${omitted}請以精確代號查詢期權。`, isText);
          } else if (resolution.status === "UNAVAILABLE" && resolution.reason.startsWith("IDENTITY_CONFLICT:")) {
            // ICON1: contradictory sealed identity rows; no listing is chosen. This name-resolution conflict stays separate from the
            // direct ticker answer and the configured ADR route above (separate contract), and the ADR route only ever tests its
            // QUOTED target. It is no longer a bypass of every conflict decision: a FOUND quote is checked on its own matched key
            // inside answer() (CALLER-B2), with rights admission taking precedence there.
            return optionsUnavailableReport(ticker, period, `${resolution.reason}（期權查詢不選擇其中任何一筆。）`, isText);
          }
        }
        if (route) {
          const viaAdr = await answer(optionTickerKeys(route.adr), route.adr, adrNote(route));
          return viaAdr.handled ? viaAdr.messages : optionsUnavailableReport(ticker, period, `${adrNote(route)}本輪封存資料沒有 ${route.adr} 的期權觀察。`, isText);
        }
        if (record && !marketHasOptions(record.market)) return optionsUnavailableReport(ticker, period, uncoveredReason(record), isText, true);
        if (record) {  // a name resolved to a US or Stockholm listing: that listing's own key only (no fallback to another market)
          const symbol = observationSymbol(record);
          const viaSymbol = await answer([symbol], symbol, null);
          return viaSymbol.handled ? viaSymbol.messages
            : optionsUnavailableReport(ticker, period, `${symbol}（${record.venue}）：本輪封存資料沒有此掛牌的期權觀察。`, isText);
        }
        return optionsUnavailableReport(ticker, period, `本輪封存快照未包含 ${ticker} 之期權觀察（本輪期權資料未收錄${notInSnapshotAt ? `；期權資料時間 ${notInSnapshotAt}` : ""}）；不推估無報價標的。`, isText);
      }
      return optionsUnavailableReport(
        ticker,
        period,
        // Reached only when the pinned snapshot is not sealed (the sealed branch above always returns).
        "目前無已封存驗收之公開期權快照（OPTION_DATA_UNAVAILABLE）；殘留鍵不構成可用報價。",
        isText,
      );
    }
  }

  return v213Top20LineAnswer(env, query);
}
