import { parseQuery, type ParsedQuery } from "../core";
import { assertLineMessages, type LineOutboundMessage } from "../line-messages";
import {
  buildBottleneckDetail, buildBottleneckTop20Messages, buildIndustryExplosionMessages, findBottleneckEntry, loadBottleneckV3,
} from "./bottleneck-v3";
import { loadDetailedOptionObservation, loadOptionObservation, observationSymbol, optionStockholmQuery, optionTickerKeys } from "./market-observations";
import { adrNote, adrRoute, GLOBAL_SOURCE_STATUS_COMMAND, isGlobalSourceStatusCommand, marketHasOptions, nordicReadFailureReason, uncoveredReason } from "./option-routes";
import { buildOptionsCoverageMessages, loadOptionsCoverage } from "./options-coverage";
import { OPTIONS_MAX_AGE_DEFAULT_MS, optionsMaxAgeHoursText } from "./options-max-age";
import { findUsIdentityConflict, parseIdentityRequest, resolveGlobalIdentity, type GlobalIdentityCatalog, type GlobalIdentityRecord } from "./global-identity";
import { loadIdentityCatalogForQuery } from "./identity-shards";
import { buildCoveredCallMessages, validateCoveredCallCycle } from "./covered-call";
import { buildOptionsUxMessages } from "./v352-options-ux";
import { admitPublicOption, OPTION_RIGHTS_NOT_ADMITTED_ZH, OptionRightsNotAdmittedError } from "./public-options-admission";
import { pinPublicSnapshot } from "./public-snapshot";
import { freshPotentialCompanyData, loadFreshMacroDocument } from "./macro-freshness";
import { v213Top20LineAnswer } from "./top20-presentation";
import { loadV213FreshTop20Report, v213TimesAreFresh, v213EvidenceWithinWindow, V213_STALE_RECORDS_MESSAGE, type V213Top20Env } from "./top20-report";
import { LINE_THEME as T, altSummary, bulletRow, disclosureLine, footerStyle, menuAction, menuBox, menuText, productHeader, section, sectionTitle, shortAltText, noticeBanner } from "./line-theme";
import { humanizeStatusText } from "./status-labels";
import { formatVisibleMoment } from "./line-formatters";
import {
  buildEducationalStrategyFlex,
  buildEducationalStrategyText,
} from "./educational-options";
import {
  buildMacroDeepAnalysisFlex,
  buildMacroDeepAnalysisText,
  buildMacroIndustryCardFlex,
  buildMacroIndustryCardText,
  buildMacroTop5OverviewFlex,
  buildMacroTop5OverviewText,
  macroHomeShortfallLine,
  macroOverviewState,
  macroShortfallReport,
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

type Env = V213Top20Env & { V213_LINE_PRESENTATION?: string; V352_UX?: string };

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
const V3_UNAVAILABLE = "瓶頸爆發 TOP20 目前沒有已封存且在時效內的資料，未以舊資料替代。輸入「七欄Top20」可看舊版七欄榜。";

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

/** Exact rich-menu commands only. Runs AFTER real LINE admission/rate limiting,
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
  const guidanceOptions = {guidanceMachineEnabled: env.V213_GUIDANCE_MACHINE_ENABLED === "1",
    guidanceWireEnabled: env.V213_GUIDANCE_WIRE_ENABLED === "1"};
  let guidanceView: ReturnType<typeof pinPublicSnapshot> | undefined;
  const guidanceDocument = async () => loadBottleneckV3(await (guidanceView ??= pinPublicSnapshot(env)), guidanceOptions);

  // --- Bottleneck-explosion Top20 v3 and the Leopold-led industry ranking (sealed lazy object) ---
  // It replaced the original ranking, so the plain ranking words lead here too ("七欄Top20" keeps the old report).
  if (/^(?:top\s*20|瓶頸爆發榜|瓶頸\s*top\s*20|瓶頸(?:排名|排行|榜)|前\s*(?:20|二十)\s*名?|排名|排行榜?)(?:\s*文字)?$/i.test(command)) {
    const doc = await guidanceDocument();
    if (doc) return buildBottleneckTop20Messages(doc, commandText ? "text" : "flex");
    if (guidanceOptions.guidanceMachineEnabled) return V3_UNAVAILABLE; // requested sealed binding failure cannot reach older seven-field fallback
    // Without a valid, fresh v3 document: the words that reached the certified Top20 path before v3 (TOP20, 前20, 排行,
    // 排名; the matcher of loadV213FreshTop20Report) keep it; every other v3 word names the unavailable product instead of
    // reaching an older list (Astra review 2026-09-27).
    if (!/(?:top\s*20|前\s*20|排行|排名)/i.test(command)) return V3_UNAVAILABLE;
  }
  const bottleneckDetail = /^(?:瓶頸詳情|瓶颈详情|瓶頸|瓶颈)\s*([A-Za-z0-9][A-Za-z0-9.\-]{0,15})(?:\s*文字)?$/i.exec(command);
  if (bottleneckDetail) {
    const doc = await guidanceDocument();
    return doc ? buildBottleneckDetail(doc, bottleneckDetail[1]!, commandText ? "text" : "flex")
      : "瓶頸爆發 TOP20 目前沒有已封存且在時效內的資料，未以舊資料替代。";
  }
  // "NVDA 詳情" opens the detail only for a current Top20 company; any other ticker keeps its research answer.
  const tickerDetail = /^([A-Za-z0-9][A-Za-z0-9.\-]{0,15})\s*(?:詳情|详情)(?:\s*文字)?$/i.exec(command);
  if (tickerDetail) {
    const doc = await guidanceDocument();
    if (!doc && guidanceOptions.guidanceMachineEnabled) return V3_UNAVAILABLE;
    if (doc && findBottleneckEntry(doc, tickerDetail[1]!)) return buildBottleneckDetail(doc, tickerDetail[1]!, commandText ? "text" : "flex");
  }
  if (/^(?:產業爆發榜|产业爆发榜|產業爆發|产业爆发|產業(?:排名|排行榜?|榜)|产业(?:排名|排行榜?|榜))(?:\s*文字)?$/i.test(command)) {
    const doc = await guidanceDocument();
    return doc ? buildIndustryExplosionMessages(doc, commandText ? "text" : "flex") : "產業爆發榜目前沒有已封存且在時效內的資料，未以舊資料替代。";
  }
  if (/^(?:七欄\s*top\s*20|舊版\s*top\s*20)(?:\s*文字)?$/i.test(command)) {
    return v213Top20LineAnswer(env, { ...query, normalized: /文字\s*$/.test(command) ? "Top20 文字" : "Top20" });
  }
  if (/^(?:選單|菜单|menu|功能導覽|功能导航)(?:\s*文字)?$/i.test(command)) {
    return panel("研究功能導覽", "五類功能 · 三個主要捷徑 · 不連券商 · 不自動下單", [
      "A｜TOP20：瓶頸爆發 TOP20（Serenity／Leopold 線索＋財報、訂單與交易所報價）；輸入「瓶頸詳情 代號」（例：瓶頸詳情 NVDA）看單一公司完整卡片。歷史報酬不是未來預測。",
      "B｜宏觀產業分析：TOP5產業總覽與12–36M因果鏈分析；輸入「產業爆發榜」看 Leopold 因果鏈產業排序。",
      "C｜期權與個股快查：輸入「代號 每月期權」或「代號 每週期權」（例：NVDA 每月期權，格式範例非推薦）看備兌買權建議；直接輸入代號或名稱（例：2330、SIVE）查延遲報價；「期權教學」看策略範例。",
      "D｜資料驅動潛力榜：輸入「潛力榜」；依官方資料每日重算，輸入「潛力報告 代號」看逐項數據報告，「訂單實現榜」看已簽約訂單覆蓋排序。",
      "E｜舊版七欄榜請輸入「七欄Top20」。本服務不連券商、不下單，內容非投資建議。",
    ], NAV, commandText, { bullets: [
      "A｜TOP20／瓶頸；D｜潛力榜／訂單實現榜",
      "B｜宏觀產業分析；E｜七欄Top20",
      "C｜輸入代號查個股、期權教學；NVDA 每月期權",
    ], disclosure: "歷史報酬非未來預測；不連券商、不自動下單；非投資建議｜舊榜「七欄Top20」｜完整說明「選單 文字」", actions: NAV.slice(0, 2), plainBullets: true, disclosureInFooter: true });
  }

  // --- Primary Macro Home Entry: 宏觀產業分析 & TOP5 產業總覽 ---
  if (/^(?:宏觀產業分析|宏观产业分析)(?:\s*文字)?$/i.test(command)) {
    const isText = isEnvText || /文字\s*$/i.test(command);
    const view = await pinPublicSnapshot(env);

    // 1. Route choice and counts come only from the shared root validator, never from a raw claimed status or count.
    let macro = macroOverviewState(await loadFreshMacroDocument(env, view));
    if (macro.kind === "VALID" && macro.overview.status === "ADMITTED_TOP5") {
      return isText ? buildMacroTop5OverviewText(macro.overview) : buildMacroTop5OverviewFlex(macro.overview);
    }
    // 2. Load Top20 before revalidating both fallback data sources against the final clock.
    const report = await loadV213FreshTop20Report(env, parseQuery("Top20"));
    // The fallback awaits unrelated readers too: counts and phase metadata must use the final clock.
    macro = macroOverviewState(await loadFreshMacroDocument(env, view));
    // No storage reads follow: evaluate company evidence against the final execution clock too.
    const reportEvidenceFresh = report && typeof report !== "string" ? await v213EvidenceWithinWindow(report.records.map(r => ({
      freshAsOf: r.orders_state_as_of, retrievedAt: r.retrieved_at, evidenceClass: r.evidence_class, sealTime: report.generated_at,
    }))) : false;
    // Only a validated overview carries its time metadata; an absent or invalid root shows the UNKNOWN notice.
    const knowledgeNotice = phaseKnowledgeWithheldNotice(macro.kind === "VALID" ? macro.overview : null);
    const shortfallLine = macroHomeShortfallLine(macro);
    const productLine = macro.kind === "VALID"
      ? "MACRO_PRODUCT_NOT_ADMITTED：本輪已封存之宏觀總覽未達 5 個合格產業，不構成已驗收的 TOP5 報告。GDP、CPI、利率、匯率等值不得由來源健康狀態或候選資料直接升格發布。"
      : macro.kind === "INVALID"
        ? "MACRO_PRODUCT_INVALID：本輪已封存之宏觀總覽未通過驗證，已拒絕使用，不據以推論任何合格產業數。GDP、CPI、利率、匯率等值不得由來源健康狀態或候選資料直接升格發布。"
        : "MACRO_PRODUCT_NOT_SEALED：目前尚無已驗收的獨立宏觀報告。GDP、CPI、利率、匯率等值不得由來源健康狀態或候選資料直接升格發布。";

    const navActions = [
      ["TOP5 產業總覽", "TOP5產業總覽"],
      ["TOP20 公司證據", "TOP20"],
      ["宏觀數據要求", "宏觀資料說明"],
      ["回功能選單", "選單"],
    ] as const;

    if (!report || typeof report === "string") {
      const errLines = [
        shortfallLine,
        `當輪產業資料不可用：${typeof report === "string" ? report : "TOP20_UNAVAILABLE"}。`,
        "不以舊快照、候選宏觀資料或模型猜測補齊。",
        ...(knowledgeNotice ? [knowledgeNotice] : []),
        "工程規範：系統拒絕捏造未查證之行業、拒絕以候選公司家數占比冒充市場成長率、拒絕湊數發布偽 TOP5。",
      ];
      return panel("宏觀產業分析", "當輪產業資料不可用 · 短缺通報", errLines, navActions, isText);
    }

    if (!reportEvidenceFresh) {
      const staleLines = [
        shortfallLine,
        "公司資料過期：" + V213_STALE_RECORDS_MESSAGE,
        ...(knowledgeNotice ? [knowledgeNotice] : []),
      ];
      return panel("宏觀產業分析", "公司資料過期 · 短缺通報", staleLines, navActions, isText);
    }

    // Report is fresh: compute candidate distribution with explicit disclaimers
    const sectors = new Map<string, string[]>();
    for (const row of report.records) sectors.set(row.industry, [...(sectors.get(row.industry) ?? []), row.ticker]);
    const groups = [...sectors].sort((a, b) => b[1].length - a[1].length || a[0].localeCompare(b[0]));

    const visibleGroups = groups.slice(0, 5);
    const lines = [
      shortfallLine,
      productLine,
      "以下僅為當輪候選公司家數占比（參考資訊，不是市值／營收權重，不代表全球產業排名，非 TOP5 宏觀產業分析）：",
      ...(knowledgeNotice ? [knowledgeNotice] : []),
      `當輪時間：${formatVisibleMoment(report.generated_at)}；樣本20家公司。`,
      ...(groups.length > visibleGroups.length
        ? [`摘要顯示${visibleGroups.length}/${groups.length}類；其餘${groups.length - visibleGroups.length}類請看完整文字`] : []),
      ...visibleGroups.map(([industry, tickers]) => `${industry}｜${tickers.length}/20家（${(tickers.length / 20 * 100).toFixed(0)}%）\n${tickers.join("、")}`),
      "傳導框架：需求→交付／產能→營收及毛利→現金流／融資→每股價值；每條關係均須另有公司證據。",
    ];

    if (isText) {
      const fullLines = [
        "【宏觀產業分析｜TOP5 准入門檻未達成 · 短缺通報】",
        shortfallLine,
        productLine,
        "以下僅為當輪候選公司家數占比（參考資訊，不是市值／營收權重，不代表全球產業排名，非 TOP5 宏觀產業分析）：",
        ...(knowledgeNotice ? [knowledgeNotice] : []),
        `當輪時間：${formatVisibleMoment(report.generated_at)}；樣本20家公司。`,
        ...groups.map(([industry, tickers]) => `${industry}｜${tickers.length}/20家（${(tickers.length / 20 * 100).toFixed(0)}%）\n${tickers.join("、")}`),
        "傳導框架：需求→交付／產能→營收及毛利→現金流／融資→每股價值；每條關係均須另有公司證據。",
        "",
        "快捷指令：",
        ...navActions.map(([label, cmd]) => `• ${label}：${cmd}`),
      ];
      return [{ type: "text", text: fullLines.map(humanizeStatusText).join("\n") }];
    }

    return panel("宏觀產業分析", "TOP5 准入門檻未達成 · 短缺通報", lines, navActions, false);
  }

  // --- Direct TOP5 產業總覽 ---
  if (/^(?:TOP5(?:產業總覽|產業)?|宏觀(?:產業)?總覽)(?:\s*文字)?$/i.test(command)) {
    const isText = isEnvText || /文字\s*$/i.test(command);
    const view = await pinPublicSnapshot(env);
    const macro = macroOverviewState(await loadFreshMacroDocument(env, view));
    if (macro.kind === "VALID" && macro.overview.status === "ADMITTED_TOP5") {
      return isText ? buildMacroTop5OverviewText(macro.overview) : buildMacroTop5OverviewFlex(macro.overview);
    }
    // A validated partial overview reports its own N (never a fixed 0); an absent or invalid root reports an UNKNOWN count.
    return macroShortfallReport(macro.kind === "VALID" ? macro.overview.qualified_count : null, isText,
      macro.kind === "VALID" ? macro.overview : null);
  }

  // Compatibility route: 当轮候选公司产业分布 (preserved separately)
  if (/^(?:當輪產業分布|当轮产业分布|產業分布|产业分布|TOP20產業分布)(?:\s*文字)?$/i.test(command)) {
    const macroText = isEnvText || /文字\s*$/i.test(command);
    const report = await loadV213FreshTop20Report(env, parseQuery("Top20"));
    const actions = [["TOP20 公司證據", "TOP20"], ["宏觀產業分析", "宏觀產業分析"], ["回功能選單", "選單"]] as const;
    if (!report || typeof report === "string") {
      return panel("當輪產業分布", "當輪產業資料不可用", [
        typeof report === "string" ? report : "TOP20_UNAVAILABLE",
        "不以舊快照、候選宏觀資料或模型猜測補齊。",
      ], actions, macroText);
    }
    if (!(await v213EvidenceWithinWindow(report.records.map(r => ({ freshAsOf: r.orders_state_as_of, retrievedAt: r.retrieved_at, evidenceClass: r.evidence_class, sealTime: report.generated_at }))))) {
      return panel("當輪產業分布", "公司資料過期", [V213_STALE_RECORDS_MESSAGE], actions, macroText);
    }
    const sectors = new Map<string, string[]>();
    for (const row of report.records) sectors.set(row.industry, [...(sectors.get(row.industry) ?? []), row.ticker]);
    const groups = [...sectors].sort((a, b) => b[1].length - a[1].length || a[0].localeCompare(b[0]));
    if (macroText) {
      const lines = [
        "MACRO_PRODUCT_NOT_SEALED：目前尚無已驗收的獨立宏觀報告。GDP、CPI、利率、匯率等值不得由來源健康狀態或候選資料直接升格發布。",
        "以上是候選公司家數占比，不是市值／營收權重，也不代表全球產業排名或投資配置比例。",
        `當輪時間：${formatVisibleMoment(report.generated_at)}；樣本20家公司。`,
        ...groups.map(([industry, tickers]) => `${industry}｜${tickers.length}/20家（${(tickers.length / 20 * 100).toFixed(0)}%）\n${tickers.join("、")}`),
        "傳導框架：需求→交付／產能→營收及毛利→現金流／融資→每股價值；每條關係均須另有公司證據。",
      ];
      return panel("當輪產業分布", "當輪候選公司分布 · 宏觀深度報告請看宏觀產業分析", lines, actions, true);
    }
    const visibleGroups = groups.slice(0, 5);
    const lines = [
      "MACRO_PRODUCT_NOT_SEALED：目前尚無已驗收的獨立宏觀報告。GDP、CPI、利率、匯率等值不得由來源健康狀態或候選資料直接升格發布。",
      "以上是候選公司家數占比，不是市值／營收權重，也不代表全球產業排名或投資配置比例。",
      `當輪時間：${formatVisibleMoment(report.generated_at)}；樣本20家公司。`,
      ...(groups.length > visibleGroups.length
        ? [`摘要顯示${visibleGroups.length}/${groups.length}類；其餘${groups.length - visibleGroups.length}類請看完整文字`] : []),
      ...visibleGroups.map(([industry, tickers]) => `${industry}｜${tickers.length}/20家（${(tickers.length / 20 * 100).toFixed(0)}%）\n${tickers.join("、")}`),
      "傳導框架：需求→交付／產能→營收及毛利→現金流／融資→每股價值；每條關係均須另有公司證據。",
    ];
    return panel("當輪產業分布", "當輪候選公司分布 · 宏觀深度報告請看宏觀產業分析", lines,
      [["完整產業分布文字", "當輪產業分布 文字"], ...actions], false);
  }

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
        "「代號 每週期權／每月期權」只顯示已封存的延遲觀察：到期日/DTE、履約價、Bid/Ask、建議賣出限價、Delta、OI/成交量及年化收益；限價不保證成交。未註明週期時顯示每週；每週為當週最近的到期日，本週已無週選才顯示下週。",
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
        "POTENTIAL_RANKING_UNAVAILABLE：本輪封存快照沒有可驗證的資料驅動潛力榜。",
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
              messages = env.V352_UX === "1" && !isText ? buildOptionsUxMessages(detailed.quote!, label) : buildCoveredCallMessages(detailed.quote!, label, isText ? "text" : "flex");   // V352_UX: v3.5.2 card, default OFF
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
            if (nordic) return { handled: true, messages: optionsUnavailableReport(displayTicker, period, (note ?? "") + nordic, isText) };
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
        if (record && !marketHasOptions(record.market)) return optionsUnavailableReport(ticker, period, uncoveredReason(record), isText);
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
