/**
 * v3.4.4: the v3.4.0 macro industry product on the v342 path. The producer seals `v213:macro-industry:latest` (BLS PPI + SEC XBRL
 * industry rotation via build_v213_macro_industry_research.py); this module reads it through the unchanged freshness/validation gates
 * and answers with the v3.4.0 macro Flex cards (with cached rotation as-of age shown). When the key is absent, stale or invalid the
 * answer is an honest macro card ("本輪資料未收錄" and the as-of time), never the free-form refusal. No model call, no price, no forecast.
 */
import type { ParsedQuery } from "../core";
import { assertLineMessages, type LineOutboundMessage } from "../line-messages";
import type { StorageEnv } from "../storage";
import { loadFreshMacroDocument } from "./macro-freshness";
import { buildMacroDeepAnalysisFlex, buildMacroDeepAnalysisText, buildMacroIndustryCardFlex, buildMacroIndustryCardText,
  buildMacroTop5OverviewFlex, buildMacroTop5OverviewText, MACRO_PRODUCT_KEY, macroOverviewState } from "./macro-industry-product";
import { validateMacroDeepAnalysis, validateMacroIndustryCard } from "./market-product-schema";
import { pinPublicSnapshot } from "./public-snapshot";
import { LINE_THEME as T, chip, detailsButton, disclosureLine, divider, footnote, footerStyle, headerStyle, menuAction, menuBox,
  menuText, railTitle, sectionHead, shortAltText, uiBox, uiText } from "./line-theme";
import { formatVisibleMoment } from "./line-formatters";
import { v213PublicLineAnswer } from "./v342-public-answer";
import { loadSealedTop20ViewModel, rotationIndustryLines, type V345Rotation } from "./v345-view-models";
import type { V342GrowthReport } from "./v342-sec-growth";

type Env = StorageEnv & { V21_TOP20_MAX_AGE_SECONDS?: string; V213_LINE_PRESENTATION?: string; V352_UX?: string };
/** The v342 Worker publishes every 8 h and serves Top20 up to 14 h old; the macro object gets the same window (the generic
 * v213 limit of 2 h would hide it for most of every cycle). */
export const V342_MACRO_MAX_AGE_SECONDS = "50400";
export const V342_MACRO_MAX_AGE_HOURS = 14;

type Kind = { kind: "home" | "explosion" | "distribution" } | { kind: "card" | "deep"; id: string } | { kind: "delegate" };
const HOME = /^(?:宏觀產業分析|宏观产业分析|TOP5(?:產業總覽|產業)?|宏觀(?:產業)?總覽)(?:\s*文字)?$/i;
const EXPLOSION = /^(?:產業爆發榜|产业爆发榜|產業爆發|产业爆发|產業(?:排名|排行榜?|榜)|产业(?:排名|排行榜?|榜))(?:\s*文字)?$/i;
const DISTRIBUTION = /^(?:當輪產業分布|当轮产业分布|產業分布|产业分布|TOP20產業分布)(?:\s*文字)?$/i;
const CARD = /^(?:宏觀產業\s*卡片|宏觀產業卡片)\s+([A-Za-z0-9_-]+)(?:\s*文字)?$/i;
const DEEP = /^(?:宏觀產業\s*深度化分析|宏觀產業深度化分析)\s+([A-Za-z0-9_-]+)(?:\s*文字)?$/i;
const DELEGATE = /^(?:宏觀資料說明|宏观资料说明|潛力榜|潜力榜|資料驅動潛力榜|潛力\s*top\s*20|訂單實現榜|订单实现榜|訂單榜|(?:潛力報告|潜力报告)\s*[A-Za-z]{1,5})(?:\s*文字)?$/i;

export function v342MacroKind(command: string): Kind | null {
  if (HOME.test(command)) return { kind: "home" };
  if (EXPLOSION.test(command)) return { kind: "explosion" };
  if (DISTRIBUTION.test(command)) return { kind: "distribution" };
  const card = CARD.exec(command);
  if (card) return { kind: "card", id: card[1]!.toLowerCase() };
  const deep = DEEP.exec(command);
  if (deep) return { kind: "deep", id: deep[1]!.toLowerCase() };
  return DELEGATE.test(command) ? { kind: "delegate" } : null;
}

export type V342MacroUnavailableReason = "ABSENT" | "STALE" | "INVALID" | "NOT_QUALIFIED" | "ENTRY_MISSING";

function reasonLines(reason: V342MacroUnavailableReason, asOf: string | null, detail?: string): string[] {
  const at = asOf ? `已封存資料時間：${asOf}` : "已封存資料時間：尚未取得";
  const lines = reason === "STALE" ? [`宏觀產業資料已逾 ${V342_MACRO_MAX_AGE_HOURS} 小時時效，未以舊資料替代。`, at]
    : reason === "INVALID" ? ["封存的宏觀產業資料未通過驗證，已拒絕使用。", at]
      : reason === "NOT_QUALIFIED" ? [`本輪計算結果：${detail ?? "合格產業 0/5"}（未達准入門檻，不湊數發布）。`, at]
        : reason === "ENTRY_MISSING" ? [`${detail ?? "該項目"}不在本輪封存的宏觀產業資料。`, at]
          : ["目前沒有已封存的宏觀產業資料。", at];
  return ["本輪資料未收錄。", ...lines, "不以舊快照、候選公司家數占比或模型猜測補齊；下一輪封存發布（台北 09:00／17:00／01:00）後恢復。"];
}

/** The honest macro card: "本輪資料未收錄" plus the as-of time (or its absence). Flex by default, text on request. */
export function buildV342MacroUnavailableMessages(reason: V342MacroUnavailableReason, asOf: string | null, text = false, detail?: string,
  title = "宏觀產業分析"): LineOutboundMessage[] {
  const lines = reasonLines(reason, asOf, detail);
  const messages: LineOutboundMessage[] = text
    ? [{ type: "text", text: [`【${title}｜本輪資料未收錄】`, ...lines.slice(1), "", "快捷指令：", "• 看 SEC Top20：Top20", "• 回功能選單：選單"].join("\n") }]
    : [{ type: "flex", altText: shortAltText(`${title}｜本輪資料未收錄`, asOf ?? undefined), contents: { type: "carousel", contents: [{
      type: "bubble", size: "mega",
      header: menuBox([
        uiBox([chip("宏觀產業"), uiText("BLS PPI＋SEC XBRL", "xxs", T.headerMuted, { gravity: "center", flex: 1 })], { layout: "horizontal", spacing: "md" }),
        { ...menuText(title, "xl", T.headerText), weight: "bold" },
        menuText("本輪資料未收錄", "xs", T.headerAlert),
      ], { ...headerStyle }),
      body: menuBox([
        ...lines.map((line, i) => menuText(line, i === 0 ? "md" : "sm", i === 0 ? T.ink : T.muted)),
        disclosureLine(["公開研究，非投資建議", "價格／預測不提供"]),
      ], { backgroundColor: T.paper, paddingAll: "lg" }),
      footer: menuBox([detailsButton("看 SEC Top20", "Top20"), menuAction("回功能選單", "選單")], { ...footerStyle }),
    }] } }];
  assertLineMessages(messages);
  return messages;
}

function rotationAsOf(doc: Record<string, unknown> | null): string | null {
  const basis = doc?.data_basis;
  return basis && typeof basis === "object" && !Array.isArray(basis) && typeof (basis as Record<string, unknown>).as_of === "string"
    ? (basis as { as_of: string }).as_of : null;
}

function appendRotationBasis(messages: LineOutboundMessage[], basisAsOf: string | null, generatedAt: string, isText: boolean): LineOutboundMessage[] {
  if (!basisAsOf) return messages;
  const note = `輪動資料快取基準日：${basisAsOf}（本輪封存：${generatedAt}）`;
  const cloned = JSON.parse(JSON.stringify(messages)) as LineOutboundMessage[];
  if (isText) {
    const first = cloned[0] as { type: string; text?: string } | undefined;
    if (first?.type === "text" && typeof first.text === "string") first.text = `${note}\n${first.text}`;
  } else {
    const first = cloned[0] as { type: string; contents?: { contents?: Array<{ body?: { contents?: unknown[] } }> } } | undefined;
    const bodyContents = first?.contents?.contents?.[0]?.body?.contents;
    if (Array.isArray(bodyContents)) bodyContents.push(footnote(note));
  }
  assertLineMessages(cloned);
  return cloned;
}

/** v3.4.8 (5b): the rotation reason lines under the Top5 overview (a clone; text answers get them first, Flex gets footnotes). */
function appendLines(messages: LineOutboundMessage[], lines: string[], isText: boolean): LineOutboundMessage[] {
  if (lines.length === 0) return messages;
  const cloned = JSON.parse(JSON.stringify(messages)) as LineOutboundMessage[];
  if (isText) {
    const first = cloned[0] as { type: string; text?: string } | undefined;
    if (first?.type === "text" && typeof first.text === "string") first.text = `${first.text}\n${lines.join("\n")}`;
  } else {
    const first = cloned[0] as { type: string; contents?: { contents?: Array<{ body?: { contents?: unknown[] } }> } } | undefined;
    const bodyContents = first?.contents?.contents?.[0]?.body?.contents;
    if (Array.isArray(bodyContents)) bodyContents.push(...sectionHead(lines[0]!), ...lines.slice(1).map(line => footnote(line)));
  }
  assertLineMessages(cloned);
  return cloned;
}

const DAY = /^\d{4}-\d{2}-\d{2}$/;
const nonEmpty = (v: unknown, max: number): v is string => typeof v === "string" && v.length > 0 && v.length <= max;
const triples = (v: unknown): v is Array<[string, string, string]> => Array.isArray(v) && v.length <= 5
  && v.every(e => Array.isArray(e) && e.length === 3 && nonEmpty(e[0], 60) && nonEmpty(e[1], 40) && nonEmpty(e[2], 60));
const moves = (v: unknown): v is Array<[string, string, number, number]> => Array.isArray(v) && v.length <= 5
  && v.every(e => Array.isArray(e) && e.length === 4 && nonEmpty(e[0], 60) && nonEmpty(e[1], 40) && Number.isSafeInteger(e[2]) && Number.isSafeInteger(e[3]));

/** v3.5.2 (T3 M1): the lines under the Top5: the last TOP5 change with its driving BLS PPI / XBRL figure move, and when the seal last recomputed.
 * `rotation_history` is read by named fields; a missing or malformed block (older seals) only drops the change lines, never the answer. */
export function rotationHistoryLines(doc: Record<string, unknown> | null, generatedAt: string, noScore = false): string[] {
  const plain = (why: string) => noScore ? why.replace(/（機會分 [+-][\d.]+）/, "").replace(/評分|分數/g, "指標") : why;   // the points delta is a score too: the figure move stays
  const lines = ["TOP5 輪動紀錄"];
  const h = doc?.rotation_history as { v?: unknown; since?: unknown; events?: unknown } | null | undefined;
  if (h && h.v === 1 && typeof h.since === "string" && DAY.test(h.since) && Array.isArray(h.events)) {
    const e = h.events[0] as { d?: unknown; in?: unknown; out?: unknown; mv?: unknown } | undefined;
    if (!e) lines.push(`自 ${h.since} 起 TOP5 無異動`);
    else if (typeof e.d === "string" && DAY.test(e.d) && triples(e.in) && triples(e.out) && (e.mv === undefined || moves(e.mv))) {
      lines.push(`最近一次輪動：${e.d}`,
        ...e.in.map(([, name, why]) => `移入 ${name}：${plain(why)}`), ...e.out.map(([, name, why]) => `移出 ${name}：${plain(why)}`),
        ...(e.mv ?? []).map(([, name, from, to]) => `名次變動 ${name}：#${from}→#${to}`));
    }
  }
  lines.push(`上次重算：${formatVisibleMoment(generatedAt)}（每次封存重算；TOP5 沒變就不列新輪動）`);
  return lines;
}

function buildDistributionMessages(report: V342GrowthReport, isText: boolean): LineOutboundMessage[] {
  const layers = new Map<string, string[]>();
  for (const row of report.ranks) layers.set(row.original_layer, [...(layers.get(row.original_layer) ?? []), row.ticker]);
  const groups = [...layers].sort((a, b) => b[1].length - a[1].length || a[0].localeCompare(b[0]));
  const disclaimer = "以下僅為當輪 SEC Top20 候選公司家數占比，不是市值／營收權重，不代表全球產業排名，非 TOP5 宏觀產業分析。";
  if (isText) {
    const text = [
      "【當輪產業分布｜SEC Top20 候選層分布】",
      `本輪計算：${report.generated_at}｜樣本：20 家公司（原 13 產業層 SEC 候選）`,
      disclaimer,
      ...groups.map(([layer, tickers]) => `• ${layer}｜${tickers.length}/20 家（${Math.round((tickers.length / 20) * 100)}%）：${tickers.join("、")}`),
      "",
      "快捷指令：",
      "• 看 SEC Top20：Top20",
      "• 看宏觀產業分析：宏觀產業分析",
      "• 回功能選單：選單",
    ].join("\n");
    const messages: LineOutboundMessage[] = [{ type: "text", text }];
    assertLineMessages(messages);
    return messages;
  }
  const visible = groups.slice(0, 6);
  const bubble = {
    type: "bubble", size: "mega",
    header: uiBox([
      uiBox([chip("當輪分布"), uiText("SEC Top20 候選層統計", "xs", T.headerMuted, { gravity: "center", flex: 1 })],
        { layout: "horizontal", spacing: "md" }),
      uiText("當輪產業分布", "xl", T.headerText, { weight: "bold" }),
      uiText(`本輪計算 ${report.generated_at}｜樣本 20 家`, "xs", T.headerSubtle),
    ], { ...headerStyle, spacing: "md" }),
    body: uiBox([
      uiText(disclaimer, "xs", T.muted),
      divider(),
      railTitle("產業層家數占比", "非市值／營收權重"),
      ...visible.map(([layer, tickers]) => uiText(`${layer}｜${tickers.length}/20 家（${Math.round((tickers.length / 20) * 100)}%）：${tickers.join("、")}`, "xs", T.ink)),
      ...(groups.length > visible.length ? [footnote(`摘要顯示 ${visible.length}/${groups.length} 層；輸入「當輪產業分布 文字」看完整清單`)] : []),
      disclosureLine(["價格 無報價", "公開研究，非投資建議"]),
    ], { paddingAll: "lg", spacing: "sm", backgroundColor: T.paper }),
    footer: uiBox([
      detailsButton("完整分布文字", "當輪產業分布 文字"),
      detailsButton("宏觀產業分析", "宏觀產業分析"),
      detailsButton("看 SEC Top20", "Top20"),
      menuAction("回功能選單", "選單"),
    ], { ...footerStyle }),
  };
  const messages: LineOutboundMessage[] = [{
    type: "flex",
    altText: shortAltText("當輪產業分布｜SEC Top20 候選層家數占比", report.generated_at),
    contents: { type: "carousel", contents: [bubble] },
  }];
  assertLineMessages(messages);
  return messages;
}

export async function loadV342MacroSnapshot(env: Env): Promise<{ doc: Record<string, unknown> | null; asOf: string | null; basisAsOf: string | null; rot?: V345Rotation }> {
  const view = await pinPublicSnapshot(env);
  const doc = await loadFreshMacroDocument({ ...env, V21_TOP20_MAX_AGE_SECONDS: V342_MACRO_MAX_AGE_SECONDS }, view);
  if (doc) {
    const rot = (await loadSealedTop20ViewModel(view).catch(() => null))?.rot;   // 5b: never blocks the macro answer
    return { doc, asOf: typeof doc.generated_at === "string" ? doc.generated_at : null, basisAsOf: rotationAsOf(doc), ...(rot ? { rot } : {}) };
  }
  let asOf: string | null = null;
  let basisAsOf: string | null = null;
  try {
    const raw = view.integrity === "sealed" ? await view.json<unknown>([MACRO_PRODUCT_KEY]) : null;
    if (raw && typeof raw === "object" && !Array.isArray(raw)) {
      const rec = raw as Record<string, unknown>;
      if (typeof rec.generated_at === "string") asOf = rec.generated_at;
      basisAsOf = rotationAsOf(rec);
    }
  } catch { asOf = null; basisAsOf = null; }
  return { doc: null, asOf, basisAsOf };
}

function missingReason(asOf: string | null): V342MacroUnavailableReason { return asOf ? "STALE" : "ABSENT"; }

const EXPLOSION_NOTE = "產業爆發榜（Leopold 因果鏈）本輪未提供；以下為 BLS PPI＋SEC XBRL 資料計算的產業排序。";

export async function v342MacroLineAnswer(
  env: Env,
  query: ParsedQuery,
  loadSecReport?: () => Promise<V342GrowthReport | null>,
): Promise<LineOutboundMessage[] | string | null> {
  const command = query.normalized.replace(/[\s。.!?~～]+$/u, "");
  const kind = v342MacroKind(command);
  if (!kind) return null;
  const isText = env.V213_LINE_PRESENTATION === "text" || /文字\s*$/i.test(command);
  const noScore = true;   // owner rule (v3.5.4): no score on the macro card in either flag state; rank, rotation lines and the figure move stay
  if (kind.kind === "delegate") {
    const normalized = /^(?:宏觀資料說明|宏观资料说明)\s*文字$/i.test(command)
      ? command.replace(/\s*文字$/i, "") : query.normalized;
    return v213PublicLineAnswer(
      { ...env, V21_TOP20_MAX_AGE_SECONDS: V342_MACRO_MAX_AGE_SECONDS, ...(isText ? { V213_LINE_PRESENTATION: "text" } : {}) },
      { ...query, normalized },
    );
  }
  if (kind.kind === "distribution") {
    const report = loadSecReport ? await loadSecReport() : null;
    if (!report) return buildV342MacroUnavailableMessages("ABSENT", null, isText, "當輪 SEC Top20 產業分布", "當輪產業分布");
    return buildDistributionMessages(report, isText);
  }
  const { doc, asOf, basisAsOf, rot } = await loadV342MacroSnapshot(env);
  if (kind.kind === "card" || kind.kind === "deep") {
    let entry: unknown = null;
    if (doc) {
      try {
        if (kind.kind === "card") {
          const raw = Array.isArray(doc.industries) ? (doc.industries as Record<string, unknown>[]).find((row) => String(row?.industry_id ?? "").toLowerCase() === kind.id) : undefined;
          entry = raw ? validateMacroIndustryCard(raw) : null;
        } else {
          const deep = doc.deep_analyses as Record<string, unknown> | undefined;
          entry = deep && typeof deep === "object" && kind.id in deep ? validateMacroDeepAnalysis(deep[kind.id]) : null;
        }
      } catch { entry = null; }
    }
    const label = kind.kind === "card" ? `宏觀產業卡片「${kind.id}」` : `宏觀產業「${kind.id}」深度化分析`;
    if (!entry) return buildV342MacroUnavailableMessages(doc ? "ENTRY_MISSING" : missingReason(asOf), asOf, isText, label, kind.kind === "card" ? "宏觀產業卡片" : "宏觀產業深度化分析");
    const rendered = kind.kind === "card"
      ? (isText ? buildMacroIndustryCardText(entry as never, noScore) : buildMacroIndustryCardFlex(entry as never, noScore))
      : (isText ? buildMacroDeepAnalysisText(entry as never) : buildMacroDeepAnalysisFlex(entry as never));
    return appendRotationBasis(rendered, basisAsOf, asOf ?? "", isText);
  }
  // home / explosion: the TOP5 overview and its industry cards
  const state = macroOverviewState(doc);
  if (!doc) return buildV342MacroUnavailableMessages(missingReason(asOf), asOf, isText);
  if (state.kind !== "VALID") return buildV342MacroUnavailableMessages("INVALID", asOf, isText);
  if (state.overview.industries.length === 0) {
    return buildV342MacroUnavailableMessages("NOT_QUALIFIED", state.overview.generated_at, isText, `合格產業 ${state.overview.qualified_count}/5`);
  }
  const overview = appendLines(appendLines(appendRotationBasis(
    isText ? buildMacroTop5OverviewText(state.overview, noScore) : buildMacroTop5OverviewFlex(state.overview, noScore),
    basisAsOf,
    state.overview.generated_at,
    isText,
  ), rotationHistoryLines(doc, state.overview.generated_at, noScore), isText), rotationIndustryLines(rot, state.overview.industries), isText);
  if (kind.kind !== "explosion") return overview;
  const combined = [{ type: "text", text: EXPLOSION_NOTE } as LineOutboundMessage, ...overview];
  assertLineMessages(combined);
  return combined;
}
