import type { ParsedQuery } from "../core";
import { assertLineMessages, type LineOutboundMessage } from "../line-messages";
import type { StorageEnv } from "../storage";
import { loadFreshMacroDocument } from "./macro-freshness";
import { buildMacroDeepAnalysisFlex, buildMacroDeepAnalysisText, buildMacroIndustryCardFlex, buildMacroIndustryCardText, buildMacroTop5OverviewFlex, buildMacroTop5OverviewText, MACRO_PRODUCT_KEY, macroOverviewState } from "./macro-industry-product";
import { validateMacroDeepAnalysis, validateMacroIndustryCard } from "./market-product-schema";
import { pinPublicSnapshot } from "./public-snapshot";
import { LINE_THEME as T, bubble, chip, detailsButton, disclosureLine, divider, footnote, footerStyle, headerStyle, menuAction, menuBox, menuText, paperBox, railTitle, rowBox, sectionHead, shortAltText, uiBox, uiText } from "./line-theme";
import { formatVisibleMoment } from "./line-formatters";
import { flexCarousel, isRealDay, isRecord, strRange } from "./shared-kit";
import { v213PublicLineAnswer } from "./v342-public-answer";
import { loadSealedTop20ViewModel, rotationIndustryLines, type V345Rotation } from "./v345-view-models";
import type { V342GrowthReport } from "./v342-sec-growth";
type Env = StorageEnv & { V21_TOP20_MAX_AGE_SECONDS?: string; V213_LINE_PRESENTATION?: string; V352_UX?: string };
export const V342_MACRO_MAX_AGE_SECONDS = "50400", V342_MACRO_MAX_AGE_HOURS = 14;
export type V342MacroUnavailableReason = "ABSENT" | "STALE" | "INVALID" | "NOT_QUALIFIED" | "ENTRY_MISSING";
type Kind = { kind: "home" | "explosion" | "distribution" } | { kind: "card" | "deep"; id: string } | { kind: "delegate" };
const KIND_PATTERNS: Array<[RegExp, Kind["kind"]]> = [[/^(?:宏觀產業分析|宏观产业分析|TOP5(?:產業總覽|產業)?|宏觀(?:產業)?總覽)(?:\s*文字)?$/i, "home"], [/^(?:產業爆發榜|产业爆发榜|產業爆發|产业爆发|產業(?:排名|排行榜?|榜)|产业(?:排名|排行榜?|榜))(?:\s*文字)?$/i, "explosion"], [/^(?:當輪產業分布|当轮产业分布|產業分布|产业分布|TOP20產業分布)(?:\s*文字)?$/i, "distribution"], [/^(?:宏觀資料說明|宏观资料说明|潛力榜|潜力榜|資料驅動潛力榜|潛力\s*top\s*20|訂單實現榜|订单实现榜|訂單榜|(?:潛力報告|潜力报告)\s*[A-Za-z]{1,5})(?:\s*文字)?$/i, "delegate"]];
export function v342MacroKind(command: string): Kind | null {
  for (const [re, kind] of KIND_PATTERNS) if (re.test(command)) return { kind } as Kind;
  const c = /^(?:宏觀產業\s*卡片|宏觀產業卡片)\s+([A-Za-z0-9_-]+)(?:\s*文字)?$/i.exec(command); if (c) return { kind: "card", id: c[1]!.toLowerCase() };
  const d = /^(?:宏觀產業\s*深度化分析|宏觀產業深度化分析)\s+([A-Za-z0-9_-]+)(?:\s*文字)?$/i.exec(command); return d ? { kind: "deep", id: d[1]!.toLowerCase() } : null;
}
function reasonLines(reason: V342MacroUnavailableReason, asOf: string | null, detail?: string): string[] {
  const body = reason === "STALE" ? `宏觀產業資料已逾 ${V342_MACRO_MAX_AGE_HOURS} 小時時效，未以舊資料替代。` : reason === "INVALID" ? "封存的宏觀產業資料未通過驗證，已拒絕使用。" : reason === "NOT_QUALIFIED" ? `本輪計算結果：${detail ?? "合格產業 0/5"}（未達准入門檻，不湊數發布）。` : reason === "ENTRY_MISSING" ? `${detail ?? "該項目"}不在本輪封存的宏觀產業資料。` : "目前沒有已封存的宏觀產業資料。";
  return ["本輪資料未收錄。", body, asOf ? `已封存資料時間：${asOf}` : "已封存資料時間：尚未取得", "不以舊快照、候選公司家數占比或模型猜測補齊；下一輪封存發布（台北 09:00／17:00／01:00）後恢復。"];
}
export function buildV342MacroUnavailableMessages(reason: V342MacroUnavailableReason, asOf: string | null, text = false, detail?: string, title = "宏觀產業分析"): LineOutboundMessage[] {
  const lines = reasonLines(reason, asOf, detail);
  if (text) { const msgs: LineOutboundMessage[] = [{ type: "text", text: [`【${title}｜本輪資料未收錄】`, ...lines.slice(1), "", "快捷指令：", "• 看 SEC Top20：Top20", "• 回功能選單：選單"].join("\n") }]; assertLineMessages(msgs); return msgs; }
  return flexCarousel(shortAltText(`${title}｜本輪資料未收錄`, asOf ?? undefined), [bubble(
    menuBox([rowBox([chip("宏觀產業"), uiText("BLS PPI＋SEC XBRL", "xxs", T.headerMuted, { gravity: "center", flex: 1 })], { spacing: "md" }), { ...menuText(title, "xl", T.headerText), weight: "bold" }, menuText("本輪資料未收錄", "xs", T.headerAlert)], { ...headerStyle }),
    menuBox([...lines.map((l, i) => menuText(l, i === 0 ? "md" : "sm", i === 0 ? T.ink : T.muted)), disclosureLine(["公開研究，非投資建議", "價格／預測不提供"])], { backgroundColor: T.paper, paddingAll: "lg" }),
    menuBox([detailsButton("看 SEC Top20", "Top20"), menuAction("回功能選單", "選單")], { ...footerStyle }))]);
}
const rotationAsOf = (doc: Record<string, unknown> | null) => isRecord(doc?.data_basis) && typeof doc!.data_basis.as_of === "string" ? doc!.data_basis.as_of : null;
function patchFirst(messages: LineOutboundMessage[], isText: boolean, onText: (t: string) => string, onBody: (b: unknown[]) => void): LineOutboundMessage[] {
  const cloned = JSON.parse(JSON.stringify(messages)) as LineOutboundMessage[], first = cloned[0] as any;
  if (isText) { if (first?.type === "text" && typeof first.text === "string") first.text = onText(first.text); } else { const body = first?.contents?.contents?.[0]?.body?.contents; if (Array.isArray(body)) onBody(body); }
  assertLineMessages(cloned); return cloned;
}
const appendRotationBasis = (msgs: LineOutboundMessage[], basisAsOf: string | null, genAt: string, isText: boolean) => basisAsOf ? patchFirst(msgs, isText, t => `輪動資料快取基準日：${basisAsOf}（本輪封存：${genAt}）\n${t}`, b => b.push(footnote(`輪動資料快取基準日：${basisAsOf}（本輪封存：${genAt}）`))) : msgs;
const appendLines = (msgs: LineOutboundMessage[], lines: string[], isText: boolean) => !lines.length ? msgs : patchFirst(msgs, isText, t => `${t}\n${lines.join("\n")}`, b => b.push(...sectionHead(lines[0]!), ...lines.slice(1).map(footnote)));
const triples = (v: unknown): v is Array<[string, string, string]> => Array.isArray(v) && v.length <= 5 && v.every(e => Array.isArray(e) && e.length === 3 && strRange(e[0], 60) && strRange(e[1], 40) && strRange(e[2], 60));
const moves = (v: unknown): v is Array<[string, string, number, number]> => Array.isArray(v) && v.length <= 5 && v.every(e => Array.isArray(e) && e.length === 4 && strRange(e[0], 60) && strRange(e[1], 40) && Number.isSafeInteger(e[2]) && Number.isSafeInteger(e[3]));
export function rotationHistoryLines(doc: Record<string, unknown> | null, generatedAt: string, noScore = false): string[] {
  const plain = (why: string) => noScore ? why.replace(/（機會分 [+-][\d.]+）/, "").replace(/評分|分數/g, "指標") : why, lines = ["TOP5 輪動紀錄"], h = isRecord(doc?.rotation_history) ? doc!.rotation_history : null;
  if (h && h.v === 1 && isRealDay(h.since) && Array.isArray(h.events)) {
    const e = isRecord(h.events[0]) ? h.events[0] : null;
    if (!e) lines.push(`自 ${h.since} 起 TOP5 無異動`);
    else if (isRealDay(e.d) && triples(e.in) && triples(e.out) && (e.mv === undefined || moves(e.mv))) lines.push(`最近一次輪動：${e.d}`, ...e.in.map(([, n, w]) => `移入 ${n}：${plain(w)}`), ...e.out.map(([, n, w]) => `移出 ${n}：${plain(w)}`), ...(moves(e.mv) ? e.mv : []).map(([, n, f, t]) => `名次變動 ${n}：#${f}→#${t}`));
  }
  lines.push(`上次重算：${formatVisibleMoment(generatedAt)}（每次封存重算；TOP5 沒變就不列新輪動）`); return lines;
}
function buildDistributionMessages(report: V342GrowthReport, isText: boolean): LineOutboundMessage[] {
  const layers = new Map<string, string[]>(); for (const r of report.ranks) layers.set(r.original_layer, [...(layers.get(r.original_layer) ?? []), r.ticker]);
  const groups = [...layers].sort((a, b) => b[1].length - a[1].length || a[0].localeCompare(b[0])), disc = "以下僅為當輪 SEC Top20 候選公司家數占比，不是市值／營收權重，不代表全球產業排名，非 TOP5 宏觀產業分析。";
  if (isText) { const msgs: LineOutboundMessage[] = [{ type: "text", text: ["【當輪產業分布｜SEC Top20 候選層分布】", `本輪計算：${report.generated_at}｜樣本：20 家公司（原 13 產業層 SEC 候選）`, disc, ...groups.map(([l, ts]) => `• ${l}｜${ts.length}/20 家（${Math.round((ts.length / 20) * 100)}%）：${ts.join("、")}`), "", "快捷指令：", "• 看 SEC Top20：Top20", "• 看宏觀產業分析：宏觀產業分析", "• 回功能選單：選單"].join("\n") }]; assertLineMessages(msgs); return msgs; }
  const vis = groups.slice(0, 6);
  return flexCarousel(shortAltText("當輪產業分布｜SEC Top20 候選層家數占比", report.generated_at), [bubble(
    uiBox([rowBox([chip("當輪分布"), uiText("SEC Top20 候選層統計", "xs", T.headerMuted, { gravity: "center", flex: 1 })], { spacing: "md" }), uiText("當輪產業分布", "xl", T.headerText, { weight: "bold" }), uiText(`本輪計算 ${report.generated_at}｜樣本 20 家`, "xs", T.headerSubtle)], { ...headerStyle, spacing: "md" }),
    paperBox([uiText(disc, "xs", T.muted), divider(), railTitle("產業層家數占比", "非市值／營收權重"), ...vis.map(([l, ts]) => uiText(`${l}｜${ts.length}/20 家（${Math.round((ts.length / 20) * 100)}%）：${ts.join("、")}`, "xs", T.ink)), ...(groups.length > vis.length ? [footnote(`摘要顯示 ${vis.length}/${groups.length} 層；輸入「當輪產業分布 文字」看完整清單`)] : []), disclosureLine(["價格 無報價", "公開研究，非投資建議"])], { spacing: "sm" }),
    uiBox([detailsButton("完整分布文字", "當輪產業分布 文字"), detailsButton("宏觀產業分析", "宏觀產業分析"), detailsButton("看 SEC Top20", "Top20"), menuAction("回功能選單", "選單")], { ...footerStyle }))]);
}
export async function loadV342MacroSnapshot(env: Env): Promise<{ doc: Record<string, unknown> | null; asOf: string | null; basisAsOf: string | null; rot?: V345Rotation }> {
  const view = await pinPublicSnapshot(env), doc = await loadFreshMacroDocument({ ...env, V21_TOP20_MAX_AGE_SECONDS: V342_MACRO_MAX_AGE_SECONDS }, view);
  if (doc) { const rot = (await loadSealedTop20ViewModel(view).catch(() => null))?.rot; return { doc, asOf: typeof doc.generated_at === "string" ? doc.generated_at : null, basisAsOf: rotationAsOf(doc), ...(rot ? { rot } : {}) }; }
  let asOf: string | null = null, basisAsOf: string | null = null;
  try { const raw = view.integrity === "sealed" ? await view.json<unknown>([MACRO_PRODUCT_KEY]) : null; if (isRecord(raw)) { if (typeof raw.generated_at === "string") asOf = raw.generated_at; basisAsOf = rotationAsOf(raw); } } catch { asOf = null; basisAsOf = null; }
  return { doc: null, asOf, basisAsOf };
}
const EXPLOSION_NOTE = "產業爆發榜（Leopold 因果鏈）本輪未提供；以下為 BLS PPI＋SEC XBRL 資料計算的產業排序。";
export async function v342MacroLineAnswer(env: Env, query: ParsedQuery, loadSecReport?: () => Promise<V342GrowthReport | null>): Promise<LineOutboundMessage[] | string | null> {
  const cmd = query.normalized.replace(/[\s。.!?~～]+$/u, ""), kind = v342MacroKind(cmd); if (!kind) return null;
  const isText = env.V213_LINE_PRESENTATION === "text" || /文字\s*$/i.test(cmd), noScore = true;
  if (kind.kind === "delegate") return v213PublicLineAnswer({ ...env, V21_TOP20_MAX_AGE_SECONDS: V342_MACRO_MAX_AGE_SECONDS, ...(isText ? { V213_LINE_PRESENTATION: "text" } : {}) }, { ...query, normalized: /^(?:宏觀資料說明|宏观资料说明)\s*文字$/i.test(cmd) ? cmd.replace(/\s*文字$/i, "") : query.normalized });
  if (kind.kind === "distribution") { const rep = loadSecReport ? await loadSecReport() : null; return rep ? buildDistributionMessages(rep, isText) : buildV342MacroUnavailableMessages("ABSENT", null, isText, "當輪 SEC Top20 產業分布", "當輪產業分布"); }
  const { doc, asOf, basisAsOf, rot } = await loadV342MacroSnapshot(env), miss = asOf ? "STALE" : "ABSENT";
  if (kind.kind === "card" || kind.kind === "deep") {
    let entry: unknown = null;
    if (doc) { try {
      if (kind.kind === "card") { const raw = Array.isArray(doc.industries) ? (doc.industries as Record<string, unknown>[]).find(r => String(r?.industry_id ?? "").toLowerCase() === kind.id) : undefined; entry = raw ? validateMacroIndustryCard(raw) : null; }
      else { const deep = doc.deep_analyses as Record<string, unknown> | undefined; entry = deep && typeof deep === "object" && kind.id in deep ? validateMacroDeepAnalysis(deep[kind.id]) : null; }
    } catch { entry = null; } }
    if (!entry) return buildV342MacroUnavailableMessages(doc ? "ENTRY_MISSING" : miss, asOf, isText, kind.kind === "card" ? `宏觀產業卡片「${kind.id}」` : `宏觀產業「${kind.id}」深度化分析`, kind.kind === "card" ? "宏觀產業卡片" : "宏觀產業深度化分析");
    return appendRotationBasis(kind.kind === "card" ? (isText ? buildMacroIndustryCardText(entry as never, noScore) : buildMacroIndustryCardFlex(entry as never, noScore)) : (isText ? buildMacroDeepAnalysisText(entry as never) : buildMacroDeepAnalysisFlex(entry as never)), basisAsOf, asOf ?? "", isText);
  }
  const state = macroOverviewState(doc);
  if (!doc) return buildV342MacroUnavailableMessages(miss, asOf, isText); if (state.kind !== "VALID") return buildV342MacroUnavailableMessages("INVALID", asOf, isText);
  if (!state.overview.industries.length) return buildV342MacroUnavailableMessages("NOT_QUALIFIED", state.overview.generated_at, isText, `合格產業 ${state.overview.qualified_count}/5`);
  const base = appendRotationBasis(isText ? buildMacroTop5OverviewText(state.overview, noScore) : buildMacroTop5OverviewFlex(state.overview, noScore), basisAsOf, state.overview.generated_at, isText);
  const overview = appendLines(appendLines(base, rotationHistoryLines(doc, state.overview.generated_at, noScore), isText), rotationIndustryLines(rot, state.overview.industries), isText);
  if (kind.kind !== "explosion") return overview;
  const combined = [{ type: "text", text: EXPLOSION_NOTE } as LineOutboundMessage, ...overview]; assertLineMessages(combined); return combined;
}