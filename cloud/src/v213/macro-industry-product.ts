import { assertLineMessages, type LineOutboundMessage } from "../line-messages";
import { statusLabelZh, humanizeStatusText } from "./status-labels";
import { sourceZh } from "./source-labels";
import { formatVisibleMoment } from "./line-formatters";
import { LINE_THEME as T, altSummary, bubble, chip, detailsButton, divider, footerStyle, footnote, headerStyle, menuAction, menuBox, menuText, meter, panel, packCarousels, paperBox, railTitle, rankBadge, richText, rowBox, stackedBar, statTile, timelineStep, uiBox, uiText } from "./line-theme";
import { validateMacroDeepAnalysis, validateMacroIndustryCard, validateMacroTop5Overview, validatePhaseKnowledgeWithheld, type MacroDeepAnalysis, type MacroGrowthRate, type MacroIndustryCard, type MacroTop5Overview } from "./market-product-schema";
import { flexCarousel, hasOwn, isRecord, packText, textMessages, utf8Bytes } from "./shared-kit";
export const MACRO_PRODUCT_KEY = "v213:macro-industry:latest";
export const formatGrowthRate = (growth: MacroGrowthRate | null): string => !growth ? "UNAVAILABLE（無已驗收來源之獨立市場成長率）"
  : `${growth.rate_pct > 0 ? "+" : ""}${growth.rate_pct.toFixed(1)}${growth.units}（${growth.period}｜${growth.type === "forecast" ? "預估" : "實際"}｜${growth.source_id ? `來源代號：${growth.source_id}｜` : ""}發布者：${growth.publisher}｜日期：${growth.date}）`;
const growthLabel = (g: MacroGrowthRate | null) => g?.source_id === "sec-xbrl-frames-revenue" && g.type === "actual" && g.units === "% YoY" ? "申報企業樣本營收年增" : g ? "來源成長率（口徑未確認）" : "成長率（口徑未提供）";
const splitName = (name: string): [string, string | null] => { const m = /^(.*?[一-鿿].*?)\s*[（(]([A-Za-z][^（）()]*)[）)]\s*$/.exec(name); return m ? [m[1]!.trim(), m[2]!.trim()] : [name, null]; };
type Rich = typeof richText;
const plain: Rich = (text, size = "xs", color = T.ink, extra = {}) => uiText(text, size, color, extra), fitted = <B>(build: (rt: Rich) => B): B => { const rich = build(richText); return utf8Bytes(rich) <= 24_000 ? rich : build(plain); };
const tagged = (tag: string, text: string, rt: Rich = richText) => rowBox([uiBox([uiText(tag, "xxs", T.ink, { weight: "bold", align: "center" })], { backgroundColor: T.slateTint, cornerRadius: "sm", paddingTop: "xs", paddingBottom: "xs", width: "40px", flex: 0 }), rt(text, "xs", T.ink, { flex: 1 })]);
const SCORE_PARTS = [{ label: "需求能見度", weight: 25 }, { label: "瓶頸緊繃度", weight: 25 }, { label: "定價權", weight: 20 }, { label: "價值鏈捕獲", weight: 15 }, { label: "催化劑清晰度", weight: 15 }] as const;
const catText = (c: { m6: string; y1: string; y2: string }) => `6M ${c.m6}｜1Y ${c.y1}｜2Y ${c.y2}`;
export function phaseKnowledgeWithheldNotice(carrier?: unknown): string | null {
  const unknown = "階段知悉時間覆蓋未確認（不假設零；不代表公司論點失效）。";
  if (!isRecord(carrier) || !hasOwn(carrier, "phase_knowledge_withheld")) return unknown;
  try {
    const k = validatePhaseKnowledgeWithheld(carrier.phase_knowledge_withheld); if (k.signals === 0) return null;
    const shown = (v: number) => v > 9999 ? "9999+" : String(v);
    return `部分階段時間證據未計入本次判斷：至少 ${shown(k.affected_industries)} 個產業、至少 ${shown(k.signals)} 筆訊號（非完整覆蓋；缺口本身不代表公司論點失效）。`;
  } catch (e) { if (e instanceof Error && e.message === "INVALID_PHASE_KNOWLEDGE_WITHHELD") return unknown; throw e; }
}
export function buildMacroOverviewBubble(overview: MacroTop5Overview, noScore = true) {
  const knowledgeNotice = phaseKnowledgeWithheldNotice(overview), isShortfall = overview.status === "SHORTFALL_NOT_QUALIFIED" || overview.qualified_count < 5;
  const statusBadge = isShortfall ? `【未達准入門檻 · 短缺通報】合格產業僅 ${overview.qualified_count}/5` : `【正式准入 TOP5】基準日：${formatVisibleMoment(overview.generated_at)}`;
  const rows = overview.industries.map(ind => {
    const [zh, en] = splitName(ind.industry_name);
    return rowBox([rankBadge(ind.rank !== null ? ind.rank : "—", ind.rank === 1), uiBox([uiText(zh, "sm", T.ink, { weight: "bold" }), ...(en ? [uiText(en, "xxs", T.subtle)] : []),
      ...(noScore ? [] : [rowBox([meter(ind.opportunity_score, 100, T.ink, true), uiText(`${ind.opportunity_score}`, "xs", T.ink, { weight: "bold", flex: 0 })], { alignItems: "center" })])], { flex: 1, spacing: "xs" })], { spacing: "md" });
  });
  return bubble(
    menuBox([menuText("韭菜守護者 · 宏觀產業研究", "xs", T.headerMuted), { ...menuText(overview.title, "xl", T.headerText), weight: "bold" }, menuText(`觀察週期：${overview.horizon}｜${statusBadge}`, "xs", isShortfall ? T.headerAlert : T.headerMuted)], { ...headerStyle }),
    paperBox([
      uiBox([uiBox([chip(isShortfall ? `短缺 ${overview.qualified_count}/5` : "正式准入 TOP5", isShortfall ? T.negative : T.ink, T.onInk)], { layout: "horizontal" }),
        uiText(isShortfall ? `短缺通報：符合高標準市場成長率、瓶頸與價值鏈證據之合格產業候選僅 ${overview.qualified_count} 個（未達 5 個門檻）。系統拒絕假裝湊滿 5 個或捏造虛假排名。` : "依量化機會準則動態評選，非固定前五大清單；不以候選公司家數占比冒充市場成長率。", "xs", isShortfall ? T.negative : T.muted),
        ...(knowledgeNotice ? [uiText(knowledgeNotice, "xs", T.muted)] : [])], { backgroundColor: isShortfall ? T.paleNegative : T.soft, paddingAll: "md", cornerRadius: "md", spacing: "sm" }),
      noScore ? railTitle("評選名單") : railTitle("評選名單", "條長＝機會分數（0–100）"), ...(rows.length > 0 ? rows : [uiText("（當前無合格准入產業）", "xs", T.muted)]),
      divider(), ...(noScore ? [] : [railTitle("機會分數構成（System Operationalization）"), stackedBar(SCORE_PARTS)]), footnote(noScore ? "依 BLS 與 SEC 資料排序，非投資成功機率。" : "工程化排序指標，非投資成功機率。")], { spacing: "lg" }),
    menuBox([...overview.industries.slice(0, 3).map(ind => detailsButton(`第${ind.rank !== null ? ind.rank : "1"}名產業卡片`, `宏觀產業 卡片 ${ind.industry_id}`)), menuAction("宏觀數據要求", "宏觀資料說明"), menuAction("回功能選單", "選單")].slice(0, 4), { ...footerStyle }));
}
export const buildMacroIndustryCardBubble = (card: MacroIndustryCard, noScore = true) => fitted(rt => industryCardBubble(card, rt, noScore));
function industryCardBubble(card: MacroIndustryCard, rt: Rich, noScore: boolean) {
  const growthText = formatGrowthRate(card.growth), rankLabel = card.rank !== null ? `第 ${card.rank} 名` : "未排定（未准入）", [zh, en] = splitName(card.industry_name);
  const confidenceBadge = `資料完整度 ${card.confidence.data_completeness}%｜來源獨立性 ${card.confidence.source_independence}%｜核驗：${statusLabelZh(card.confidence.verification_status)}`;
  const growthValue = card.growth ? `${card.growth.rate_pct > 0 ? "+" : ""}${card.growth.rate_pct.toFixed(1)}${card.growth.units.trim().startsWith("%") ? "%" : ""}` : "未取得";
  return bubble(
    menuBox([rowBox([chip(rankLabel), uiText("宏觀產業", "xxs", T.headerMuted, { weight: "bold", gravity: "center", flex: 1 })], { spacing: "md" }), { ...menuText(zh, "xl", T.headerText), weight: "bold" }, ...(en ? [menuText(en, "xxs", T.headerSubtle)] : []),
      menuText(noScore ? "依 BLS PPI 與 SEC 資料排序（非機率）" : `機會分數：${card.opportunity_score}/100（量化評分，非機率）`, "xs", T.headerSubtle)], { ...headerStyle }),
    paperBox([
      rowBox([statTile(growthLabel(card.growth), growthValue, undefined, card.growth?.period), statTile("資料完整度", `${card.confidence.data_completeness}%`, card.confidence.data_completeness), statTile("來源獨立性", `${card.confidence.source_independence}%`, card.confidence.source_independence)]),
      uiBox([railTitle("當前狀態與 12–36M 展望"), rt(`現況：${card.current_state}`), rt(`展望：${card.outlook_12_36m}`)]),
      uiBox([railTitle(`${growthLabel(card.growth)}（非總市場／TAM）`), uiText(growthText, "xxs", card.growth ? T.muted : T.negative)]), divider(),
      uiBox([railTitle("需求驅動與供給瓶頸（Chokepoint）"), tagged("需求", card.demand_drivers.join("；"), rt), tagged("瓶頸", card.supply_constraint_chokepoint, rt), tagged("定價", card.pricing, rt)]),
      uiBox([railTitle("價值鏈位置與主要受益者"), tagged("位置", card.value_chain_position, rt), tagged("受益", card.beneficiaries_key_suppliers.join("、"), rt)]),
      uiBox([railTitle("催化劑時程（6M / 1Y / 2Y）"), uiBox([timelineStep("6M", [rt(card.catalysts.m6, "xs")], false, true), timelineStep("1Y", [rt(card.catalysts.y1, "xs")]), timelineStep("2Y", [rt(card.catalysts.y2, "xs")], true)], { spacing: "none", paddingTop: "sm" })]),
      panel([uiText("生命週期與風險", "xxs", T.caution, { weight: "bold" }), rt(card.risks_lifecycle, "xs", T.muted)], "caution")], { spacing: "lg" }),
    menuBox([menuText(confidenceBadge, "xxs", T.muted), menuAction("深度化分析（10維因果）", `宏觀產業 深度化分析 ${card.industry_id}`), menuAction("回 TOP5 產業總覽", "TOP5產業總覽"), menuAction("回功能選單", "選單")], { ...footerStyle }));
}
const DEEP_STEPS = [["需求傳導", "Demand"], ["供給現況", "Supply"], ["核心瓶頸", "Bottleneck"], ["定價機制", "Pricing"], ["資本支出", "Capex"], ["競爭格局", "Competition"], ["核心受益廠商", "Beneficiaries"], ["催化時程", "Catalysts"], ["主要產業風險", "Risks"]] as const;
export const buildMacroDeepAnalysisBubble = (analysis: MacroDeepAnalysis) => fitted(rt => deepAnalysisBubble(analysis, rt));
function deepAnalysisBubble(a: MacroDeepAnalysis, rt: Rich) {
  const sourcesText = a.source_references.map(s => `• ${sourceZh(s.source)}：${s.url}${s.passage ? `（${s.passage}）` : ""}`).join("\n"), [zh, en] = splitName(a.industry_name);
  const bodies: unknown[][] = [[rt(a.demand)], [rt(a.supply)], [rt(a.bottleneck)], [rt(a.pricing)], [rt(a.capex)], [rt(a.competition)], [rt(a.beneficiaries.join("、"))], [tagged("6M", a.catalysts.m6, rt), tagged("1Y", a.catalysts.y1, rt), tagged("2Y", a.catalysts.y2, rt)], a.risks.map(r => rt(`• ${r}`, "xs", T.muted))];
  return bubble(
    menuBox([menuText("宏觀產業 · 深度化分析（10維因果鏈展開）", "xs", T.headerMuted), { ...menuText(zh, "xl", T.headerText), weight: "bold" }, ...(en ? [menuText(en, "xxs", T.headerSubtle)] : []), menuText("需求→供給→瓶頸→定價→資本支出→競爭→受益者→催化劑→風險→證偽", "xxs", T.headerMuted)], { ...headerStyle }),
    paperBox([...DEEP_STEPS.map(([t, enL], i) => timelineStep(String(i + 1), [rowBox([uiText(t, "sm", T.ink, { weight: "bold", flex: 0 }), uiText(enL, "xxs", T.subtle, { gravity: "center" })]), ...bodies[i]!], false, i === 2)),
      timelineStep("10", [uiText("邏輯證偽點 (Thesis Killers)", "sm", T.negative, { weight: "bold" }), uiBox(a.killers.map(k => rt(`⚠️ ${k}`, "xs", T.negative)), { backgroundColor: T.paleNegative, paddingAll: "md", cornerRadius: "md", spacing: "sm" })], true)], { spacing: "none" }),
    menuBox([menuText("【來源憑證依據】\n" + (sourcesText || "無外部引用"), "xxs", T.muted), menuAction("查看該產業卡片", `宏觀產業 卡片 ${a.industry_id}`), menuAction("回 TOP5 產業總覽", "TOP5產業總覽"), menuAction("回功能選單", "選單")], { ...footerStyle }));
}
export const buildMacroTop5OverviewFlex = (overview: MacroTop5Overview, noScore = true): LineOutboundMessage[] => { const v = validateMacroTop5Overview(overview); return packCarousels([buildMacroOverviewBubble(v, noScore), ...v.industries.slice(0, 5).map(c => buildMacroIndustryCardBubble(c, noScore))], i => i === 0 ? `TOP5產業總覽（合格候選：${v.qualified_count}家）` : "TOP5產業總覽 · 接續卡片"); };
export function buildMacroTop5OverviewText(overview: MacroTop5Overview, noScore = true): LineOutboundMessage[] {
  const v = validateMacroTop5Overview(overview), note = phaseKnowledgeWithheldNotice(v);
  const lines = [`【${v.title}】`, `報告產生時間：${formatVisibleMoment(v.generated_at)}｜觀察週期：${v.horizon}`, `准入狀態：${v.status === "ADMITTED_TOP5" ? "合格准入 TOP5" : "未達准入門檻（短缺通報）"}`, `合格候選數：${v.qualified_count}/5（短缺：${v.shortfall}）`, "",
    ...(v.shortfall > 0 ? ["短缺通報：符合高標準市場成長率、瓶頸與價值鏈證據之合格產業候選不足 5 個。系統拒絕湊數假裝滿額。", ""] : []), ...(note ? [note, ""] : []), "評選名單摘要：",
    ...v.industries.map(ind => [`── ${ind.rank !== null ? `第 ${ind.rank} 名` : "未定排名"}：${ind.industry_name}${noScore ? "" : `（機會分：${ind.opportunity_score}）`}──`, `現況：${ind.current_state}`, `12-36M 展望：${ind.outlook_12_36m}`, `${growthLabel(ind.growth)}（非總市場／TAM）：${formatGrowthRate(ind.growth)}`,
      `需求驅動：${ind.demand_drivers.join("；")}`, `供給瓶頸：${ind.supply_constraint_chokepoint}`, `定價機制：${ind.pricing}`, `主要受益者：${ind.beneficiaries_key_suppliers.join("、")}`, `催化劑：${catText(ind.catalysts)}`, `生命週期與風險：${ind.risks_lifecycle}`].join("\n")),
    "", "快捷指令：", ...v.industries.map(i => `• 查看卡片：宏觀產業 卡片 ${i.industry_id}`), "• 深度化分析指令：宏觀產業 深度化分析 [ID]", "• 宏觀數據要求：宏觀資料說明", "• 回功能選單：選單"];
  const full = lines.join("\n"); return full.length <= 4900 ? textMessages([full]) : packText(lines, "\n", 4800, 10, "MACRO_OVERVIEW_LINE_TOO_LONG", "MACRO_OVERVIEW_TOO_MANY_MESSAGES");
}
export const buildMacroIndustryCardFlex = (card: MacroIndustryCard, noScore = true): LineOutboundMessage[] => { const v = validateMacroIndustryCard(card), rk = v.rank !== null ? `第${v.rank}名` : "未定排名"; return flexCarousel(altSummary({ topic: `宏觀產業卡片：${v.industry_name}`, status: noScore ? rk : `${rk}，機會分數 ${v.opportunity_score}/100`, next: "點選查看 10 維深度化分析" }), [buildMacroIndustryCardBubble(v, noScore)]); };
export const buildMacroIndustryCardText = (card: MacroIndustryCard, noScore = true): LineOutboundMessage[] => {
  const v = validateMacroIndustryCard(card), rk = v.rank !== null ? `第 ${v.rank} 名` : "未定排名";
  return textMessages([humanizeStatusText([`【宏觀產業卡片 · ${rk}】${v.industry_name}`, ...(noScore ? [] : [`機會分數：${v.opportunity_score}/100（System Operationalization 量化評分，非機率）`]),
    `核驗狀態：${statusLabelZh(v.confidence.verification_status)}（完整度 ${v.confidence.data_completeness}%，獨立性 ${v.confidence.source_independence}%）`, "", `當前現況：${v.current_state}`, `12–36M 展望：${v.outlook_12_36m}`,
    `${growthLabel(v.growth)}（非總市場／TAM）：${humanizeStatusText(formatGrowthRate(v.growth))}`, `需求驅動：${v.demand_drivers.join("；")}`, `供給瓶頸：${v.supply_constraint_chokepoint}`, `定價能力：${v.pricing}`,
    `價值鏈位置：${v.value_chain_position}`, `關鍵受益者：${v.beneficiaries_key_suppliers.join("、")}`, `催化時程：${catText(v.catalysts)}`, `風險與週期：${v.risks_lifecycle}`, "",
    "快捷指令：", `• 深度化分析：宏觀產業 深度化分析 ${v.industry_id}`, "• 回總覽：TOP5產業總覽", "• 回功能選單：選單"].join("\n"))]);
};
export const buildMacroDeepAnalysisFlex = (analysis: MacroDeepAnalysis): LineOutboundMessage[] => { const v = validateMacroDeepAnalysis(analysis); return flexCarousel(altSummary({ topic: `宏觀產業深度化分析：${v.industry_name}`, status: "10 維因果鏈與來源憑證", next: "點選回產業卡片" }), [buildMacroDeepAnalysisBubble(v)]); };
export const buildMacroDeepAnalysisText = (analysis: MacroDeepAnalysis): LineOutboundMessage[] => {
  const v = validateMacroDeepAnalysis(analysis), src = v.source_references.map(s => `• ${sourceZh(s.source)}：${s.url}${s.passage ? `（${s.passage}）` : ""}`).join("\n");
  return textMessages([[`【宏觀產業 深度化分析】${v.industry_name}`, "10維因果鏈展開：需求→供給→瓶頸→定價→資本支出→競爭→受益者→催化劑→風險→證偽", "", `1. 需求傳導 (Demand)：${v.demand}`, `2. 供給現況 (Supply)：${v.supply}`, `3. 核心瓶頸 (Bottleneck)：${v.bottleneck}`,
    `4. 定價機制 (Pricing)：${v.pricing}`, `5. 資本支出 (Capex)：${v.capex}`, `6. 競爭格局 (Competition)：${v.competition}`, `7. 關鍵受益廠商 (Beneficiaries)：${v.beneficiaries.join("、")}`, `8. 催化時程 (Catalysts)：${catText(v.catalysts)}`,
    "9. 產業風險 (Risks)：", ...v.risks.map(r => `• ${r}`), "10. 證偽指標 (Thesis Killers)：", ...v.killers.map(k => `⚠️ ${k}`), "", "【來源憑證】", src || "無外部引用", "", `快捷指令：查看卡片「宏觀產業 卡片 ${v.industry_id}」、回總覽「TOP5產業總覽」、回選單「選單」`].join("\n")]);
};
const KNOWN_OVERVIEW_VALIDATION_ERRORS = new Set(["INVALID_MACRO_TOP5_OVERVIEW", "INVALID_OVERVIEW_TITLE", "INVALID_GENERATED_AT", "INVALID_HORIZON", "INVALID_INDUSTRIES_LIST", "OVERVIEW_CARD_LIMIT", "OVERVIEW_INDUSTRY_ID_EMPTY_OR_DUPLICATE", "OVERVIEW_ADMITTED_RANKS_INVALID", "OVERVIEW_NON_ADMITTED_RANK_PRESENT", "INVALID_PHASE_KNOWLEDGE_WITHHELD", "INVALID_MACRO_INDUSTRY_CARD", "STRICT_FINITE_NUMBER_REQUIRED: rank", "STRICT_INTEGER_REQUIRED: rank", "INVALID_INDUSTRY_RANK", "INVALID_INDUSTRY_ID", "INVALID_INDUSTRY_NAME", "INVALID_CURRENT_STATE", "INVALID_OUTLOOK_12_36M", "INVALID_DEMAND_DRIVERS", "INVALID_SUPPLY_CONSTRAINT", "INVALID_PRICING", "INVALID_VALUE_CHAIN_POSITION", "INVALID_BENEFICIARIES", "INVALID_CATALYSTS", "INVALID_RISKS_LIFECYCLE", "STRICT_FINITE_NUMBER_REQUIRED: opportunity_score", "INVALID_OPPORTUNITY_SCORE", "INVALID_CONFIDENCE", "STRICT_FINITE_NUMBER_REQUIRED: rate_pct", "MISSING_GROWTH_UNITS", "INVALID_GROWTH_PERIOD", "INVALID_GROWTH_TYPE", "MISSING_GROWTH_PUBLISHER", "INVALID_GROWTH_DATE", "FUTURE_GROWTH_DATE_REJECTED", "COMPANY_COUNT_PERCENTAGE_CANNOT_BE_MARKET_GROWTH", "UNADMITTED_GROWTH_SOURCE", "SOURCE_BINDING_REQUIRED"]);
export type MacroOverviewState = { readonly kind: "VALID"; readonly overview: MacroTop5Overview } | { readonly kind: "ABSENT" } | { readonly kind: "INVALID" };
export const macroOverviewState = (raw: unknown): MacroOverviewState => { if (raw == null) return { kind: "ABSENT" }; try { return { kind: "VALID", overview: validateMacroTop5Overview(raw) }; } catch (e) { if (e instanceof Error && KNOWN_OVERVIEW_VALIDATION_ERRORS.has(e.message)) return { kind: "INVALID" }; throw e; } };
export const macroHomeShortfallLine = (state: MacroOverviewState): string => state.kind === "VALID"
  ? `【注意】TOP5合格產業不足：本輪已封存並通過驗證之 TOP5 宏觀產業總覽僅 ${state.overview.qualified_count} 個合格產業（短缺 ${state.overview.shortfall}/5；未達准入門檻，不排名發布）。`
  : `【注意】TOP5合格產業不足：${state.kind === "INVALID" ? "本輪已封存之 TOP5 宏觀產業總覽未通過驗證，已拒絕使用" : "目前沒有已封存之 TOP5 宏觀產業總覽"}；合格產業數未知（不假設為 0）。`;
export function macroShortfallReport(admittedCount: number | null, isText = false, overview?: unknown): LineOutboundMessage[] {
  const note = phaseKnowledgeWithheldNotice(overview), title = "TOP5產業總覽 · 准入門檻未達成";
  const lines = [admittedCount === null ? "MACRO_TOP5_SHORTFALL：當輪合格產業候選數未知（封存總覽缺少或未通過驗證；不假設為 0）。" : `MACRO_TOP5_SHORTFALL：當輪合格產業候選僅 ${admittedCount} 個（不足 5 個）。`,
    "依據工程規範，系統拒絕捏造未查證之行業、拒絕以公司家數占比冒充市場成長率、拒絕湊數發布偽 TOP5。", "必須具備發布者、日期、計算期間、口徑與成長率 RATE 之客觀公開文獻，方可准入評選。", "目前正式封存契約尚未包含已驗收的 5 個產業產物。", ...(note ? [note] : [])];
  if (isText) return textMessages([humanizeStatusText([`【${title}】`, ...lines, "", "快捷指令：", "• 宏觀數據要求：宏觀資料說明", "• 回功能選單：選單"].join("\n"))]);
  const b = bubble(menuBox([menuText("韭菜守護者 · 宏觀產業研究", "xs", T.headerMuted), { ...menuText("TOP5 准入門檻未達成", "xl", T.headerText), weight: "bold" }, menuText(admittedCount === null ? "短缺通報：合格數未知" : `短缺通報：合格僅 ${admittedCount}/5 個`, "xs", T.headerAlert)], { ...headerStyle }),
    menuBox(lines.map(p => menuText(p, "sm", T.ink)), { backgroundColor: T.paper, paddingAll: "lg" }), menuBox(([["宏觀數據要求", "宏觀資料說明"], ["回功能選單", "選單"]] as const).map(([l, c]) => menuAction(l, c)), { ...footerStyle }));
  const msgs = flexCarousel(altSummary({ topic: title, status: "資料不足", next: "查看資料缺口" }), [b]); assertLineMessages(msgs); return msgs;
}