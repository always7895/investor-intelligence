import { assertLineMessages, LINE_CAROUSEL_FRAME_BYTES, plainBubbleArray, type LineOutboundMessage } from "../line-messages";
import { formatDate } from "./line-formatters";
import { TOKENS } from "./design-tokens";
import { clampNum, utf8Bytes } from "./shared-kit";
import { humanizeStatusText } from "./status-labels";
export const LINE_THEME = Object.freeze({
  ink: "#111418", muted: "#4A5058", paper: TOKENS.card, border: "#E5E7EB", soft: "#F4F5F7", subtle: TOKENS.note, frame: "#D5D9DF",
  headerBackground: TOKENS.headerDark, headerGradientCenter: "#1E2228", headerGradientEnd: "#4A525E", headerText: "#FFFFFF", headerMuted: "#E6E9ED", headerSubtle: "#C9CED6", headerAlert: TOKENS.alertOnDark,
  strong: "#1D2127", strongEnd: "#3A414B", slateTint: "#ECEEF1", slateTitle: "#111418", quietTint: "#F7F8F9", quietTitle: "#4A5058", button: "#ECEEF1", onAccent: "#111418", onInk: "#FFFFFF", cycleCaution: "#FDE68A", cycleCautionText: "#78350F",
  pill: TOKENS.pill, pillText: TOKENS.pillText, up: TOKENS.up, down: TOKENS.down, flat: TOKENS.neutral, negative: TOKENS.alert, paleNegative: TOKENS.alertTint, caution: "#9A3412", paleCaution: "#FFF7ED", accent: "#344F70", accentTint: "#EEF3F8",
});
const T = LINE_THEME;
export const menuText = (text: string, size = "sm", color: string = T.ink) => ({ type: "text", text: humanizeStatusText(text), size, color, wrap: true });
export const menuBox = (contents: unknown[], extra: Record<string, unknown> = {}) => ({ type: "box", layout: "vertical", spacing: "md", contents, ...extra });
const SHORT_LABELS: Array<[RegExp, string]> = [[/每週期權|每周期權/, "查週選"], [/每月期權/, "查月選"], [/TOP20 個股入口|每日 TOP20|TOP20 榜單/, "看TOP20"], [/期權與個股快查/, "期權快查"], [/完整產業分布文字/, "產業文字"], [/深度化分析|深度分析/, "深度分析"], [/瓶頸詳情|完整數據與網址/, "瓶頸詳情"], [/策略教學|期權教學/, "策略教學"], [/返回.*TOP20|回.*TOP20/i, "回TOP20"], [/回功能選單/, "回選單"]];
export function shortActionLabel(label: string): string {
  const clean = label.trim(); if (Array.from(clean).length <= 6) return clean;
  if ((/每週期權|每周期權/.test(clean) || /每月期權/.test(clean)) && !/查/.test(clean)) return clampText(clean, 6);
  return SHORT_LABELS.find(([re]) => re.test(clean))?.[1] ?? clampText(clean, 6);
}
export const menuAction = (label: string, command: string) => ({ type: "button", style: "secondary", height: "md", color: T.button, action: { type: "message", label: shortActionLabel(label), text: command } });
export const headerGradient = Object.freeze({ type: "linearGradient", angle: "135deg", startColor: T.headerBackground, centerColor: T.headerGradientCenter, centerPosition: "45%", endColor: T.headerGradientEnd });
export const headerStyle = Object.freeze({ backgroundColor: T.headerBackground, background: headerGradient, paddingAll: "xl" }), footerStyle = Object.freeze({ backgroundColor: T.paper, paddingAll: "md", spacing: "sm" });
export const isZeroMove = (value: string) => /^[-−+]0(?:\.0+)?(?![\d.])/.test(value.trim());
export function signColor(value: string): string { const t = value.trim(); return isZeroMove(t) ? T.flat : /^[-−]\d/.test(t) ? T.down : /^\+\d/.test(t) ? T.up : /^\d/.test(t) ? T.ink : T.subtle; }
export const uiText = (text: string, size = "sm", color: string = T.ink, extra: Record<string, unknown> = {}) => ({ type: "text", text: humanizeStatusText(text), size, color, wrap: true, ...extra });
export const uiBox = (contents: unknown[], extra: Record<string, unknown> = {}) => ({ type: "box", layout: "vertical", spacing: "sm", contents, ...extra });
export const rowBox = (contents: unknown[], extra: Record<string, unknown> = {}) => uiBox(contents, { layout: "horizontal", spacing: "sm", ...extra });
export const paperBox = (contents: unknown[], extra: Record<string, unknown> = {}) => uiBox(contents, { paddingAll: "lg", spacing: "md", backgroundColor: T.paper, ...extra });
export const footBox = (contents: unknown[], extra: Record<string, unknown> = {}) => uiBox(contents, { paddingAll: "lg", spacing: "sm", backgroundColor: T.paper, ...extra });
export const hdrBox = (contents: unknown[], extra: Record<string, unknown> = {}) => uiBox(contents, { ...headerStyle, spacing: "sm", ...extra });
export const bubble = (header: unknown, body: unknown, footer?: unknown) => footer === undefined ? { type: "bubble", size: "mega", header, body } : { type: "bubble", size: "mega", header, body, footer };
export const chip = (text: string, backgroundColor: string = T.paper, color: string = T.onAccent) => uiBox([uiText(text, "xxs", color, { weight: "bold", align: "center" })], { backgroundColor, cornerRadius: "xxl", paddingStart: "md", paddingEnd: "md", paddingTop: "xs", paddingBottom: "xs", flex: 0, justifyContent: "center" });
export const sectionTitle = (text: string, color: string = T.ink, afterFirst = false) => uiText(text, "xs", color, { weight: "bold", ...(afterFirst ? { margin: "lg" } : {}) });
export const labelValue = (label: string, value: string, valueExtra: Record<string, unknown> = {}, flex = 1) => uiBox([uiText(label, "xxs", T.subtle), uiText(value, "sm", T.ink, valueExtra)], { flex, spacing: "xs" });
export const kpiTile = (label: string, value: string, color: string = signColor(value)) => uiBox([uiText(label, "xxs", T.subtle), uiText(value, value.length > 10 ? "md" : value.length > 7 ? "lg" : "xl", color, { weight: "bold" })], { flex: 1, spacing: "xs", backgroundColor: T.soft, cornerRadius: "md", paddingAll: "md" });
export function accentKpiTile(label: string, value: string) {
  const color = isZeroMove(value.replace(/^≥/, "")) ? T.flat : /^≥[-−]\d/.test(value) ? T.down : /^≥\+\d/.test(value) ? T.up : /^(?:≥\d|(?:US)?[$€£]\d)/.test(value) ? T.ink : signColor(value);
  const body = ["未揭露", "需新訂單"].includes(value)
    ? [uiText(label, "xs", T.subtle), rowBox([uiBox([uiText(value, "xs", T.ink, { weight: "bold", wrap: false })], { flex: 0, backgroundColor: T.paper, cornerRadius: "xxl", paddingStart: "sm", paddingEnd: "sm", paddingTop: "xs", paddingBottom: "xs" })], { spacing: "sm" })]
    : [{ type: "text", size: "sm", wrap: true, contents: [{ type: "span", text: `${label}\n`, size: "xs", color: T.subtle }, { type: "span", text: value, size: value.length > 10 ? "md" : value.length > 7 ? "lg" : "xl", color, weight: "bold" }] }];
  return uiBox(body, { flex: 1, spacing: "xs", backgroundColor: T.accentTint, cornerRadius: "md", paddingAll: "sm" });
}
export const accentHeading = (title: string) => rowBox([uiBox([], { width: "3px", height: "16px", flex: 0, backgroundColor: T.accent }), uiText(title, "xs", T.ink, { weight: "bold" })]);
const SECTION_TONES = Object.freeze({ key: [T.strong, T.onInk], detail: [T.slateTint, T.slateTitle], context: [T.quietTint, T.quietTitle] } as const), strongGradient = Object.freeze({ type: "linearGradient", angle: "90deg", startColor: T.strong, endColor: T.strongEnd });
export type SectionTone = keyof typeof SECTION_TONES;
export const section = (title: string, contents: unknown[], tone: SectionTone = "detail") => {
  const [tint, titleColor] = SECTION_TONES[tone];
  return uiBox([uiBox([uiText(title, "sm", titleColor, { weight: "bold" })], { backgroundColor: tint, ...(tone === "key" ? { background: strongGradient } : {}), paddingStart: "md", paddingEnd: "md", paddingTop: "sm", paddingBottom: "sm" }), uiBox(contents, { paddingAll: "md", spacing: "md" })], { borderColor: T.frame, borderWidth: "light", cornerRadius: "md", spacing: "none" });
};
export const panel = (contents: unknown[], tone: "soft" | "neutral" | "caution" = "neutral") => uiBox(contents, { backgroundColor: tone === "soft" ? T.soft : tone === "caution" ? T.paleCaution : T.paper, borderColor: tone === "soft" ? T.frame : tone === "caution" ? "#FED7AA" : T.border, borderWidth: "light", cornerRadius: "md", paddingAll: "lg", spacing: "md" });
export const divider = () => ({ type: "separator", color: T.border, margin: "md" }), sectionHead = (title: string, note?: string): unknown[] => [divider(), uiText(title, "xs", T.ink, { weight: "bold" }), ...(note ? [uiText(note, "xxs", T.subtle)] : [])];
export const pill = (text: string, tone: "grey" | "alert" = "grey") => ({ type: "box", layout: "vertical", flex: 0, backgroundColor: tone === "alert" ? T.paleNegative : T.pill, cornerRadius: "xxl", paddingAll: "sm", contents: [{ type: "text", text: humanizeStatusText(text), size: "xxs", color: tone === "alert" ? T.negative : T.pillText }] });
export const pillRows = (texts: readonly string[], perRow = 4): unknown[] => Array.from({ length: Math.ceil(texts.length / perRow) }, (_, i) => rowBox(texts.slice(i * perRow, i * perRow + perRow).map(t => pill(t)), { spacing: "xs" }));
export const statLine = (parts: ReadonlyArray<{ label: string; value: string; color?: string }>, size = "xxs") => ({ type: "text", size, wrap: true, color: T.subtle, contents: parts.flatMap((p, i) => [{ type: "span", text: `${i === 0 ? "" : "｜"}${p.label} ` }, { type: "span", text: p.value, weight: "bold", color: p.color ?? signColor(p.value) }]) });
export const productHeader = (eyebrow: string, title: string, extra: unknown[] = []) => hdrBox([uiText(eyebrow, "xs", T.headerMuted), uiText(title, "lg", T.headerText, { weight: "bold" }), ...extra]);
const noticeBody = (title: string, body?: string): string | undefined => { if (!body) return body; const trimmed = body.trimStart(); if (trimmed === title) return ""; for (const d of ["：", ":"]) if (trimmed.startsWith(`${title}${d}`)) return trimmed.slice(title.length + 1).trimStart(); return body; };
export function noticeBanner(kind: "caution" | "info" | "negative", title: string, body?: string) {
  const [tint, strong] = kind === "caution" ? [T.paleCaution, T.caution] : kind === "negative" ? [T.paleNegative, T.negative] : [T.accentTint, T.accent], normalizedBody = noticeBody(title, body);
  return rowBox([uiBox([], { backgroundColor: strong, width: "4px", flex: 0, cornerRadius: "2px" }), uiBox([uiText(title, "sm", strong, { weight: "bold" }), ...(normalizedBody ? [uiText(normalizedBody, "xs", T.ink)] : [])], { flex: 1, spacing: "xs" })], { spacing: "md", backgroundColor: tint, cornerRadius: "md", paddingAll: "md" });
}
export const noticeText = (title: string, body?: string) => { const nb = noticeBody(title, body); return `【注意】${title}${nb ? `：${nb}` : ""}`; }, footnote = (text: string) => uiText(text, "xxs", T.subtle);
const FIGURE = /((?<![\w.$-])[+\-−]\d[\d,]*(?:\.\d+)?\s?(?:%|個百分點|pp)?(?![\d-])|US\$[\d,]+(?:\.\d+)?[BMK]?|(?<![\w.])\d[\d,]*(?:\.\d+)?%)/g;
export function richText(text: string, size = "xs", color: string = T.ink, extra: Record<string, unknown> = {}) {
  const parts = text.split(FIGURE).filter(p => p.length > 0); if (parts.length < 2 || parts.length > 60) return uiText(text, size, color, extra);
  const re = new RegExp(`^${FIGURE.source}$`);
  return { type: "text", size, color, wrap: true, contents: parts.map(part => re.test(part) ? { type: "span", text: part, weight: "bold", color: isZeroMove(part) ? T.flat : /^[-−]\d/.test(part) ? T.down : /^\+\d/.test(part) ? T.up : T.ink } : { type: "span", text: part, color }), ...extra };
}
export const meter = (value: number, max = 100, fill: string = T.ink, grow = false) => ({ type: "box", layout: "vertical", backgroundColor: T.border, height: "6px", cornerRadius: "3px", ...(grow ? { flex: 1 } : {}), contents: [{ type: "box", layout: "vertical", contents: [], width: `${Math.max(2, clampNum(Math.round((value / max) * 100), 0, 100))}%`, height: "6px", cornerRadius: "3px", backgroundColor: fill }] });
export const rankBadge = (rank: number | string, lead = false) => uiBox([uiText(String(rank), "sm", lead ? T.onInk : T.ink, { weight: "bold", align: "center" })], { width: "30px", height: "30px", cornerRadius: "8px", justifyContent: "center", flex: 0, backgroundColor: lead ? T.ink : T.slateTint, ...(lead ? { background: { type: "linearGradient", angle: "135deg", startColor: T.headerBackground, endColor: T.headerGradientEnd } } : { borderColor: T.frame, borderWidth: "light" }) });
export const railTitle = (title: string, sub?: string) => rowBox([{ type: "box", layout: "vertical", contents: [], width: "4px", backgroundColor: T.ink, cornerRadius: "2px" }, uiBox([uiText(title, "sm", T.ink, { weight: "bold" }), ...(sub ? [uiText(sub, "xxs", T.subtle)] : [])], { spacing: "none", flex: 1 })], { spacing: "md" });
const RAIL = "#B8BEC6";
export const timelineStep = (marker: string, contents: unknown[], last = false, lead = false) => rowBox([
  uiBox([uiBox([uiText(marker, "xxs", lead ? T.onInk : T.ink, { weight: "bold", align: "center" })], { width: "22px", height: "22px", cornerRadius: "11px", justifyContent: "center", backgroundColor: lead ? T.ink : T.paper, borderColor: T.ink, borderWidth: "medium" }), ...(last ? [] : [rowBox([{ type: "box", layout: "vertical", contents: [], width: "2px", backgroundColor: RAIL, flex: 1 }], { justifyContent: "center", flex: 1 })])], { width: "22px", flex: 0, spacing: "xs" }),
  uiBox(contents, { flex: 1, spacing: "xs", paddingBottom: last ? "none" : "lg" })], { spacing: "md" });
export const statTile = (label: string, value: string, bar?: number, sub?: string) => uiBox([uiText(label, "xxs", T.subtle), uiText(value, value.length > 10 ? "md" : value.length > 7 ? "lg" : "xl", signColor(value), { weight: "bold" }), ...(bar === undefined ? [] : [meter(bar)]), ...(sub ? [uiText(sub, "xxs", T.subtle)] : [])], { flex: 1, spacing: "xs", backgroundColor: T.soft, cornerRadius: "md", paddingAll: "md" });
export const PHASE_STEPS = ["DISCOVERY", "EARLY_VALIDATION", "COMMERCIAL_VALIDATION", "INSTITUTIONAL_VALIDATION", "CONSENSUS", "RELIEVING"] as const;
const PHASE_SHORT = ["初現", "驗證", "商業", "法人", "共識", "緩解"];
export const phaseLadder = (phase: string) => { const at = PHASE_STEPS.indexOf(phase as typeof PHASE_STEPS[number]); return uiBox([rowBox(PHASE_STEPS.map((_, i) => ({ type: "box", layout: "vertical", contents: [], height: "8px", cornerRadius: "4px", flex: 1, backgroundColor: phase === "BROKEN" ? T.paleNegative : i < at ? T.strongEnd : i === at ? T.ink : T.border })), { spacing: "xs" }), rowBox(PHASE_SHORT.map((lbl, i) => uiText(lbl, "xxs", i === at ? T.ink : T.subtle, { align: "center", flex: 1, ...(i === at ? { weight: "bold" } : {}) })), { spacing: "xs" })], { spacing: "xs" }); };
const SHADES = [T.ink, T.strongEnd, T.subtle, "#8A919B", "#B8BEC6", "#D5D9DF"];
export const stackedBar = (parts: readonly { label: string; weight: number }[]) => {
  const total = parts.reduce((s, p) => s + p.weight, 0) || 1;
  return uiBox([rowBox(parts.map((p, i) => ({ type: "box", layout: "vertical", contents: [], height: "10px", flex: Math.max(1, Math.round((p.weight / total) * 100)), backgroundColor: SHADES[i % SHADES.length] })), { spacing: "none", cornerRadius: "5px" }),
    ...Array.from({ length: Math.ceil(parts.length / 3) }, (_, row) => rowBox(parts.slice(row * 3, row * 3 + 3).map((p, off) => rowBox([{ type: "box", layout: "vertical", contents: [], width: "8px", height: "8px", cornerRadius: "2px", backgroundColor: SHADES[(row * 3 + off) % SHADES.length] }, uiText(`${p.label} ${p.weight}`, "xxs", T.muted, { flex: 1 })], { spacing: "xs", flex: 1, alignItems: "center" })), { spacing: "sm" }))], { spacing: "sm" });
};
export const clampText = (text: string, maxChars: number): string => { const chars = Array.from(text); return chars.length <= maxChars ? text : `${chars.slice(0, Math.max(1, maxChars - 1)).join("")}…`; };
export const BULLET_DOT_SIZE = "6px", BUTTON_LABEL_MAX = 20;
const bulletDot = () => ({ type: "box", layout: "vertical", contents: [], width: BULLET_DOT_SIZE, height: BULLET_DOT_SIZE, cornerRadius: "3px", backgroundColor: T.ink, flex: 0, offsetTop: "6px" });
export const bulletRow = (text: string, options: { size?: string; maxLines?: number; color?: string; weight?: "bold" | "regular" } = {}) => { const { size = "xs", maxLines, color = T.ink, weight } = options; return rowBox([bulletDot(), uiText(text, size, color, { flex: 1, ...(maxLines ? { maxLines } : {}), ...(weight === "bold" ? { weight } : {}) })]); };
const VAGUE_LABELS = new Set(["詳情", "更多", "詳細", "查看", "查看更多", "Details", "More", "details", "more"]);
export const detailsButton = (label: string, command: string) => { if (VAGUE_LABELS.has(label.trim())) throw new Error("V20_BUTTON_LABEL_VAGUE"); return menuAction(clampText(label, BUTTON_LABEL_MAX), command); };
export const bulletList = (items: readonly string[], options: { max?: number; size?: string; maxLines?: number; more?: { label: string; command: string } } = {}): unknown[] => { const { max = 5, size = "xs", maxLines, more } = options, shown = items.slice(0, max), rest = items.length - shown.length; return [...shown.map(item => bulletRow(item, { size, maxLines })), ...(rest > 0 ? [uiText(`另有 ${rest} 項`, "xs", T.subtle), ...(more ? [detailsButton(more.label, more.command)] : [])] : [])]; };
export const kvRow = (label: string, value: string, options: { emphasis?: boolean; maxLines?: number; color?: string; sub?: string } = {}) => { const { emphasis = false, maxLines, color = signColor(value), sub } = options, row = rowBox([uiText(label, "xs", T.subtle, { flex: 2, gravity: "top" }), uiText(value, emphasis ? "md" : "sm", color, { flex: 3, align: "end", weight: "bold", ...(maxLines ? { maxLines } : {}) })]); return sub === undefined ? row : uiBox([row, uiText(sub, "xs", T.subtle, { align: "end" })], { spacing: "xs" }); };
export const barRow = (label: string, value: number, display: string, max = 100) => rowBox([uiText(label, "xs", T.subtle, { flex: 2 }), uiBox([meter(value, max, T.ink, true)], { flex: 3, justifyContent: "center" }), uiText(display, "xs", signColor(display), { flex: 2, align: "end", weight: "bold" })], { alignItems: "center" });
export const disclosureLine = (parts: readonly string[]) => uiText(parts.filter(p => p.length > 0).join("｜"), "xxs", T.subtle);
export interface DisclosureGroup { label: string; text: string }
export function disclosureGroups(groups: readonly DisclosureGroup[]) {
  if (groups.length > 3) throw new Error("LINE_DISCLOSURE_GROUP_LIMIT");
  return groups.filter(({ label, text }) => label.trim() && text.trim()).map(({ label, text }) => ({ type: "text", size: "xxs", color: T.subtle, wrap: true, contents: [{ type: "span", text: `${label}｜`, color: T.subtle, weight: "bold" }, { type: "span", text: text.replace(/[\r\n]+/g, " "), color: T.subtle }] }));
}
export const heroStat = (label: string, value: string, sub?: string, color: string = signColor(value)) => uiBox([uiText(label, "xs", T.subtle), uiText(value, value.length > 10 ? "xl" : "3xl", color, { weight: "bold" }), ...(sub ? [uiText(sub, "xs", T.subtle)] : [])], { spacing: "xs" });
export function verdictLine(text: string | null | undefined) { if (!text || /^\s*$/.test(text)) return undefined; let n = 0; for (const _ of text) if (++n > 24) return undefined; return uiText(text, "sm", T.ink, { weight: "bold" }); }
export const altSummary = (parts: { topic: string; status: string; next: string; date?: string }) => clampText(`${clampText(parts.topic, 28)}｜${formatDate(parts.date ?? new Date())}｜${clampText(parts.status, 12)}｜${clampText(parts.next, 10)}`, 60);
export const shortAltText = (text: string, date?: string): string => clampText(`${clampText(text, 42)}｜${formatDate(date ?? new Date())}`, 60);
export function packCarousels(bubbles: readonly unknown[], altText: (index: number, total: number) => string, asOf?: string): LineOutboundMessage[] {
  const groups: unknown[][] = [], additive = plainBubbleArray(bubbles); let lastBytes: number | null = null;
  for (let i = 0; i < bubbles.length; i++) {
    const b = bubbles[i], last = groups[groups.length - 1]; let bBytes = 0;
    if (last && last.length < 5 && (additive ? ((lastBytes ??= LINE_CAROUSEL_FRAME_BYTES + utf8Bytes(last[0])), (bBytes = utf8Bytes(b)), lastBytes + 1 + bBytes <= 46_000) : utf8Bytes({ type: "carousel", contents: [...last, b] }) <= 46_000)) {
      last.push(b); if (lastBytes !== null) lastBytes += 1 + bBytes;
    } else { groups.push([b]); lastBytes = null; }
  }
  const messages: LineOutboundMessage[] = groups.map((contents, index) => ({ type: "flex", altText: shortAltText(altText(index, groups.length), asOf), contents: { type: "carousel", contents } }));
  assertLineMessages(messages); return messages;
}