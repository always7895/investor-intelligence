import { clampNum, formatDate, hashOpaqueId, humanizeStatusText, localizeLineMessages, localizeObservedStatusText, numClamp, splitLineText, utf8Bytes, verifyLineSignature, type LineSourceIdentity, type SecurityEnv } from "./v213/shared-kit";

export interface LineEnv extends SecurityEnv { EPHEMERAL_SECURITY_CACHE: KVNamespace; LINE_CHANNEL_SECRET: string; LINE_CHANNEL_ACCESS_TOKEN: string; MAX_REQUESTS_PER_MINUTE?: string; MAX_WEBHOOK_AGE_SECONDS?: string; LINE_REPLY_FETCH?: typeof fetch }
export interface LineTextMessage { id: string; type: "text"; text: string }
export interface LineEvent { type: string; webhookEventId?: string; replyToken?: string; timestamp?: number; source?: LineSourceIdentity; message?: LineTextMessage | Record<string, unknown>; postback?: { data?: string }; deliveryContext?: { isRedelivery?: boolean } }
export type LineOutboundMessage = { type: "text"; text: string } | { type: "flex"; altText: string; contents: Record<string, unknown> };
export const LINE_CAROUSEL_FRAME_BYTES = '{"type":"carousel","contents":[]}'.length;
export { verifyLineSignature };

// ---- LINE transport: replay claim, freshness, rate limit, reply ----
const REPLY_URL = "https://api.line.me/v2/bot/message/reply", eventKey = async (id: string) => `line:event:${await hashOpaqueId(id)}`;
export const eventIsFresh = (event: LineEvent, env: LineEnv): boolean => {
  if (!event.timestamp) return true;
  const maxAge = numClamp(env.MAX_WEBHOOK_AGE_SECONDS, 600, 60, Infinity);
  return Math.max(0, Date.now() - event.timestamp) / 1000 <= (event.deliveryContext?.isRedelivery ? Math.max(maxAge, 86400) : maxAge);
};
export async function claimEvent(env: LineEnv, eventId: string | undefined): Promise<boolean> {
  if (!eventId) return true;
  const key = await eventKey(eventId);
  if (await env.EPHEMERAL_SECURITY_CACHE.get(key)) return false;
  await env.EPHEMERAL_SECURITY_CACHE.put(key, "processing", { expirationTtl: 120 });
  return true;
}
export const completeEvent = async (env: LineEnv, eventId: string | undefined): Promise<void> => { if (eventId) await env.EPHEMERAL_SECURITY_CACHE.put(await eventKey(eventId), "done", { expirationTtl: 86400 }); };
export async function releaseEvent(env: LineEnv, eventId: string | undefined): Promise<void> {
  if (!eventId) return;
  const key = await eventKey(eventId);
  if (await env.EPHEMERAL_SECURITY_CACHE.get(key) === "processing") await env.EPHEMERAL_SECURITY_CACHE.delete(key);
}
export async function rateLimit(env: LineEnv, tenantId: string, intent: string): Promise<boolean> {
  const limit = numClamp(env.MAX_REQUESTS_PER_MINUTE, 12, 1, Infinity), key = `rate:${tenantId}:${intent}:${Math.floor(Date.now() / 60000)}`, cur = Number((await env.EPHEMERAL_SECURITY_CACHE.get(key)) ?? "0");
  if (Number.isFinite(cur) && cur >= limit) return false;
  await env.EPHEMERAL_SECURITY_CACHE.put(key, String((Number.isFinite(cur) ? cur : 0) + 1), { expirationTtl: 120 });
  return true;
}
const postReply = async (env: LineEnv, body: unknown): Promise<void> => {
  const res = await (env.LINE_REPLY_FETCH ?? fetch)(REPLY_URL, { method: "POST", headers: { "content-type": "application/json", authorization: `Bearer ${env.LINE_CHANNEL_ACCESS_TOKEN}` }, body: JSON.stringify(body) });
  if (!res.ok) throw new Error(`LINE_REPLY_${res.status};request_id=${res.headers.get("x-line-request-id") ?? "unknown"}`);
};
export const replyText = (env: LineEnv, replyToken: string, text: string): Promise<void> => postReply(env, { replyToken, messages: splitLineText(localizeObservedStatusText(text), 4900, 5).map(chunk => ({ type: "text", text: chunk })) });
export async function replyMessages(env: LineEnv, replyToken: string, messages: readonly LineOutboundMessage[]): Promise<void> { const localized = localizeLineMessages(messages); assertLineMessages(localized); await postReply(env, { replyToken, messages: localized }); }

// ---- Flex schema guard: rejects payloads LINE would refuse (size, count, unknown keys) ----
export function assertLineMessages(messages: readonly LineOutboundMessage[]): void {
  if (!Array.isArray(messages) || messages.length < 1 || messages.length > 5) throw new Error("LINE_MESSAGE_COUNT_INVALID");
  for (const m of messages) {
    if (m.type === "text") { if (!m.text || m.text.length > 4900) throw new Error("LINE_TEXT_SIZE_INVALID"); continue; }
    if (m.type !== "flex" || !m.altText || m.altText.length > 400) throw new Error("LINE_FLEX_ALT_INVALID");
    const c = m.contents; if (c.type !== "carousel" || !Array.isArray(c.contents) || c.contents.length < 1 || c.contents.length > 5) throw new Error("LINE_FLEX_CAROUSEL_INVALID");
    let ok = true; for (const b of c.contents) if (!b || b.type !== "bubble" || utf8Bytes(b) > 28000) ok = false;
    if (utf8Bytes(c) > 48000) throw new Error("LINE_FLEX_CAROUSEL_TOO_LARGE");
    if (!ok) throw new Error("LINE_FLEX_BUBBLE_INVALID");
    for (const b of c.contents) assertFlexNode(b, "bubble");
  }
}
const keySet = (s: string) => new Set(s.split(" ")), POS = "flex margin position offsetTop offsetBottom offsetStart offsetEnd action", FLEX_KEYS: Record<string,
  Set<string>> = { bubble: keySet("type size direction header hero body footer styles action"),
  box: keySet(`type layout contents backgroundColor borderColor borderWidth cornerRadius width maxWidth height maxHeight spacing paddingAll paddingTop paddingBottom paddingStart paddingEnd justifyContent alignItems background ${POS}`),
  image: keySet(`type url size aspectRatio aspectMode backgroundColor align gravity ${POS}`), text: keySet(`type text contents adjustMode size scaling align gravity wrap lineSpacing maxLines weight color style decoration ${POS}`), span: keySet("type text color size weight style decoration"),
  button: keySet(`type height style color gravity adjustMode scaling ${POS}`), separator: keySet("type margin color") };
const HEX = /^#[0-9A-Fa-f]{6}([0-9A-Fa-f]{2})?$/, SPACE = /^(none|xs|sm|md|lg|xl|xxl|\d+(\.\d+)?px)$/, BORDER = /^(none|light|normal|medium|semi-bold|bold|\d+(\.\d+)?px)$/, SPACE_KEYS = keySet("spacing margin cornerRadius paddingAll paddingTop paddingBottom paddingStart paddingEnd"), COLOR_KEYS = keySet("color backgroundColor borderColor"), isObj = (v: unknown): v is Record<string, unknown> => Boolean(v) && typeof v === "object" && !Array.isArray(v), nonEmpty = (v: unknown) => typeof v === "string" && v.length > 0;
function flexBad(): never { throw new Error("LINE_FLEX_SCHEMA_INVALID"); }
function assertFlexNode(node: unknown, want?: "bubble" | "box" | "hero" | "span"): void {
  if (!isObj(node)) flexBad();
  const type = node.type, allowed = typeof type === "string" ? FLEX_KEYS[type] : undefined, wantOk = want === "hero" ? (type === "box" || type === "image") : want ? type === want : (type !== "bubble" && type !== "span");
  if (!allowed || !wantOk) flexBad();
  for (const k in node) {
    if (!Object.prototype.hasOwnProperty.call(node, k)) continue; if (!allowed.has(k)) flexBad();
    const v = node[k]; if (v === undefined) continue;
    if (COLOR_KEYS.has(k) && !(typeof v === "string" && HEX.test(v))) flexBad(); else if (SPACE_KEYS.has(k) && !(typeof v === "string" && SPACE.test(v))) flexBad();
  }
  if (node.borderWidth !== undefined && !(typeof node.borderWidth === "string" && BORDER.test(node.borderWidth))) flexBad();
  if (node.action !== undefined && (!isObj(node.action) || !nonEmpty(node.action.type))) flexBad();
  switch (type) {
    case "bubble": if (node.header === undefined && node.hero === undefined && node.body === undefined && node.footer === undefined) flexBad(); for (const k of ["header", "body", "footer"] as const) if (node[k] !== undefined) assertFlexNode(node[k], "box"); if (node.hero !== undefined) assertFlexNode(node.hero, "hero"); break;
    case "box": if (!(node.layout === "horizontal" || node.layout === "vertical" || node.layout === "baseline") || !Array.isArray(node.contents)) flexBad(); for (const child of node.contents as unknown[]) assertFlexNode(child); break;
    case "text": if (node.text !== undefined && node.contents !== undefined) flexBad(); if (node.text !== undefined) { if (!nonEmpty(node.text)) flexBad(); } else if (!Array.isArray(node.contents) || node.contents.length < 1) flexBad(); else for (const s of node.contents) assertFlexNode(s, "span"); break;
    case "image": case "span": if (!nonEmpty(type === "image" ? node.url : node.text)) flexBad(); break;
    case "button": if (!isObj(node.action) || !nonEmpty(node.action.type)) flexBad(); if (node.height !== undefined && node.height !== "sm" && node.height !== "md") flexBad(); break;
  }
}
export const flexCarousel = (altText: string, bubbles: unknown[]): LineOutboundMessage[] => { const msgs: LineOutboundMessage[] = [{ type: "flex", altText, contents: { type: "carousel", contents: bubbles } }]; assertLineMessages(msgs); return msgs; };
export const textMessages = (texts: readonly string[]): LineOutboundMessage[] => { const msgs: LineOutboundMessage[] = texts.map(text => ({ type: "text", text })); assertLineMessages(msgs); return msgs; };
export function packText(blocks: readonly string[], sep: string, maxChars: number, maxMsgs: number, errLong: string, errCount: string): LineOutboundMessage[] {
  const chunks: string[] = []; let cur = "";
  for (const b of blocks) { if (b.length > maxChars) throw new Error(errLong); if (!cur) cur = b; else if (cur.length + sep.length + b.length <= maxChars) cur += sep + b; else { chunks.push(cur); cur = b; } }
  if (cur) chunks.push(cur); if (chunks.length < 1 || chunks.length > maxMsgs) throw new Error(errCount);
  return textMessages(chunks);
}
/** "文字" variants: one renderer per product, text is derived from the same Flex so both views never drift. */
export function flexToText(messages: readonly LineOutboundMessage[]): LineOutboundMessage[] {
  const lines: string[] = [], walk = (n: unknown): void => {
    if (Array.isArray(n)) { n.forEach(walk); return; } if (!isObj(n)) return;
    if (n.type === "text") { const t = typeof n.text === "string" ? n.text : Array.isArray(n.contents) ? n.contents.map(s => (isObj(s) && typeof s.text === "string" ? s.text : "")).join("") : ""; if (t.trim()) lines.push(t.trim()); return; }
    if (n.type === "button") { const a = n.action as Record<string, unknown> | undefined; if (a?.type === "message") lines.push(`• ${String(a.label)}：${String(a.text)}`); return; }
    for (const k of ["header", "hero", "body", "footer", "contents"]) if (n[k] !== undefined) walk(n[k]);
  };
  for (const m of messages) { if (m.type === "text") lines.push(m.text); else { lines.push(`【${m.altText}】`); walk(m.contents); } lines.push(""); }
  return textMessages(splitLineText(lines.join("\n"), 4900, 5));
}

// ---- UI kit (theme tokens + Flex builders) ----
export const TOKENS = Object.freeze({ up: "#C62828", down: "#1B7A2B", neutral: "#5F6670", alert: "#92400E", alertTint: "#FFFBEB", alertOnDark: "#FCD34D", headerDark: "#000000", card: "#FFFFFF", note: "#5F6670", pill: "#F1F2F4", pillText: "#4A5058", upTint: "#FDECEC", downTint: "#E6F4EA" });
export const LINE_THEME = Object.freeze({ ink: "#111418", muted: "#4A5058", paper: TOKENS.card, border: "#E5E7EB", soft: "#F4F5F7", subtle: TOKENS.note, frame: "#D5D9DF", headerBackground: TOKENS.headerDark, headerGradientCenter: "#1E2228", headerGradientEnd: "#4A525E", headerText: "#FFFFFF",
  headerMuted: "#E6E9ED", headerSubtle: "#C9CED6", headerAlert: TOKENS.alertOnDark, strong: "#1D2127", strongEnd: "#3A414B", slateTint: "#ECEEF1", slateTitle: "#111418", quietTint: "#F7F8F9", quietTitle: "#4A5058", button: "#ECEEF1", onAccent: "#111418", onInk: "#FFFFFF", cycleCaution: "#FDE68A",
  cycleCautionText: "#78350F", pill: TOKENS.pill, pillText: TOKENS.pillText, up: TOKENS.up, down: TOKENS.down, flat: TOKENS.neutral, negative: TOKENS.alert, paleNegative: TOKENS.alertTint, caution: "#9A3412", paleCaution: "#FFF7ED", accent: "#344F70", accentTint: "#EEF3F8" });
const T = LINE_THEME, SURROGATE_RE = /[\uD800-\uDFFF]/, cpLen = (s: string) => SURROGATE_RE.test(s) ? Array.from(s).length : s.length;
const SHORT_LABELS: Array<[RegExp, string]> = [[/每週期權|每周期權/, "查週選"], [/每月期權/, "查月選"], [/TOP20 個股入口|每日 TOP20|TOP20 榜單/, "看TOP20"], [/期權與個股快查/, "期權快查"], [/完整產業分布文字/, "產業文字"], [/深度化分析|深度分析/, "深度分析"], [/瓶頸詳情|完整數據與網址/, "瓶頸詳情"], [/策略教學|期權教學/, "策略教學"], [/返回.*TOP20|回.*TOP20/i, "回TOP20"], [/回功能選單/, "回選單"]];
const shortActionLabel = (label: string): string => { const clean = label.trim(); if (cpLen(clean) <= 6) return clean; if (/每週期權|每周期權|每月期權/.test(clean) && !/查/.test(clean)) return clampText(clean, 6); return SHORT_LABELS.find(([re]) => re.test(clean))?.[1] ?? clampText(clean, 6); };
export const clampText = (text: string, maxChars: number): string => { const chars = SURROGATE_RE.test(text) ? Array.from(text) : null, n = chars ? chars.length : text.length; if (n <= maxChars) return text; const keep = Math.max(1, maxChars - 1); return `${chars ? chars.slice(0, keep).join("") : text.slice(0, keep)}…`; };
export const headerStyle = Object.freeze({ backgroundColor: T.headerBackground, background: Object.freeze({ type: "linearGradient", angle: "135deg", startColor: T.headerBackground, centerColor: T.headerGradientCenter, centerPosition: "45%", endColor: T.headerGradientEnd }), paddingAll: "xl" }), footerStyle = Object.freeze({ backgroundColor: T.paper, paddingAll: "md", spacing: "sm" });
export const isZeroMove = (value: string) => /^[-−+]0(?:\.0+)?(?![\d.])/.test(value.trim()), signColor = (value: string): string => { const t = value.trim(); return isZeroMove(t) ? T.flat : /^[-−]\d/.test(t) ? T.down : /^\+\d/.test(t) ? T.up : /^\d/.test(t) ? T.ink : T.subtle; };
export const uiText = (text: string, size = "sm", color: string = T.ink, extra: Record<string, unknown> = {}) => ({ type: "text", text: humanizeStatusText(text), size, color, wrap: true, ...extra }), uiBox = (contents: unknown[], extra: Record<string, unknown> = {}) => ({ type: "box", layout: "vertical", spacing: "sm", contents, ...extra }), rowBox = (contents: unknown[], extra: Record<string, unknown> = {}) => uiBox(contents, { layout: "horizontal", spacing: "sm", ...extra });
export const paperBox = (contents: unknown[], extra: Record<string, unknown> = {}) => uiBox(contents, { paddingAll: "lg", spacing: "md", backgroundColor: T.paper, ...extra }), footBox = (contents: unknown[], extra: Record<string, unknown> = {}) => uiBox(contents, { paddingAll: "lg", spacing: "sm", backgroundColor: T.paper, ...extra }), hdrBox = (contents: unknown[], extra: Record<string, unknown> = {}) => uiBox(contents, { ...headerStyle, spacing: "sm", ...extra });
export const bubble = (header: unknown, body: unknown, footer?: unknown) => footer === undefined ? { type: "bubble", size: "mega", header, body } : { type: "bubble", size: "mega", header, body, footer };
export const menuAction = (label: string, command: string) => ({ type: "button", style: "secondary", height: "md", color: T.button, action: { type: "message", label: shortActionLabel(label), text: command } }), detailsButton = (label: string, command: string) => menuAction(clampText(label, 20), command);
export const chip = (text: string, backgroundColor: string = T.paper, color: string = T.onAccent) => uiBox([uiText(text, "xxs", color, { weight: "bold", align: "center" })], { backgroundColor, cornerRadius: "xxl", paddingStart: "md", paddingEnd: "md", paddingTop: "xs", paddingBottom: "xs", flex: 0, justifyContent: "center" });
export const labelValue = (label: string, value: string, valueExtra: Record<string, unknown> = {}, flex = 1) => uiBox([uiText(label, "xxs", T.subtle), uiText(value, "sm", T.ink, valueExtra)], { flex, spacing: "xs" });
export const statTile = (label: string, value: string, bar?: number, sub?: string, color: string = signColor(value)) => uiBox([uiText(label, "xxs", T.subtle), uiText(value, value.length > 10 ? "md" : value.length > 7 ? "lg" : "xl", color, { weight: "bold" }), ...(bar === undefined ? [] : [meter(bar)]), ...(sub ? [uiText(sub, "xxs", T.subtle)] : [])], { flex: 1, spacing: "xs", backgroundColor: T.soft, cornerRadius: "md", paddingAll: "md" });
export const divider = () => ({ type: "separator", color: T.border, margin: "md" }), footnote = (text: string) => uiText(text, "xxs", T.subtle), sectionHead = (title: string, note?: string): unknown[] => [divider(), uiText(title, "xs", T.ink, { weight: "bold" }), ...(note ? [uiText(note, "xxs", T.subtle)] : [])];
const TONES = { key: [T.strong, T.onInk], detail: [T.slateTint, T.slateTitle], context: [T.quietTint, T.quietTitle] } as const;
export const section = (title: string, contents: unknown[], tone: keyof typeof TONES = "detail") => uiBox([uiBox([uiText(title, "sm", TONES[tone][1], { weight: "bold" })], { backgroundColor: TONES[tone][0], ...(tone === "key" ? { background: { type: "linearGradient", angle: "90deg", startColor: T.strong, endColor: T.strongEnd } } : {}), paddingStart: "md", paddingEnd: "md", paddingTop: "sm", paddingBottom: "sm" }), uiBox(contents, { paddingAll: "md", spacing: "md" })], { borderColor: T.frame, borderWidth: "light", cornerRadius: "md", spacing: "none" });
export const panel = (contents: unknown[], tone: "soft" | "caution" | "neutral" = "neutral") => uiBox(contents, { backgroundColor: tone === "soft" ? T.soft : tone === "caution" ? T.paleCaution : T.paper, borderColor: tone === "caution" ? "#FED7AA" : tone === "soft" ? T.frame : T.border, borderWidth: "light", cornerRadius: "md", paddingAll: "lg", spacing: "md" });
export const productHeader = (eyebrow: string, title: string, extra: unknown[] = []) => hdrBox([uiText(eyebrow, "xs", T.headerMuted), uiText(title, "lg", T.headerText, { weight: "bold" }), ...extra]);
export const accentHeading = (title: string) => rowBox([uiBox([], { width: "3px", height: "16px", flex: 0, backgroundColor: T.accent }), uiText(title, "xs", T.ink, { weight: "bold" })]);
export const noticeBanner = (kind: "caution" | "info" | "negative", title: string, body?: string) => { const [tint, strong] = kind === "caution" ? [T.paleCaution, T.caution] : kind === "negative" ? [T.paleNegative, T.negative] : [T.accentTint, T.accent],
  b = body?.trimStart().replace(new RegExp(`^${title.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?:[：:]|$)`), "").trimStart(); return rowBox([uiBox([], { backgroundColor: strong, width: "4px", flex: 0, cornerRadius: "2px" }),
  uiBox([uiText(title, "sm", strong, { weight: "bold" }), ...(b ? [uiText(b, "xs", T.ink)] : [])], { flex: 1, spacing: "xs" })], { spacing: "md", backgroundColor: tint, cornerRadius: "md", paddingAll: "md" }); };
const FIGURE = /((?<![\w.$-])[+\-−]\d[\d,]*(?:\.\d+)?\s?(?:%|個百分點|pp)?(?![\d-])|US\$[\d,]+(?:\.\d+)?[BMK]?|(?<![\w.])\d[\d,]*(?:\.\d+)?%)/g, FIGURE_EXACT = new RegExp(`^${FIGURE.source}$`);
export const richText = (text: string, size = "xs", color: string = T.ink, extra: Record<string, unknown> = {}) => { const parts = text.split(FIGURE).filter(p => p.length > 0); return parts.length < 2 || parts.length > 60 ? uiText(text, size, color, extra) : { type: "text", size, color, wrap: true, contents: parts.map(p => { const c = signColor(p); return FIGURE_EXACT.test(p) ? { type: "span", text: p, weight: "bold", color: c === T.subtle ? T.ink : c } : { type: "span", text: p, color }; }), ...extra }; };
export const meter = (value: number, max = 100, fill: string = T.ink, grow = false) => ({ type: "box", layout: "vertical", backgroundColor: T.border, height: "6px", cornerRadius: "3px", ...(grow ? { flex: 1 } : {}), contents: [{ type: "box", layout: "vertical", contents: [], width: `${Math.max(2, clampNum(Math.round((value / max) * 100), 0, 100))}%`, height: "6px", cornerRadius: "3px", backgroundColor: fill }] });
export const rankBadge = (rank: number | string, lead = false) => uiBox([uiText(String(rank), "sm", lead ? T.onInk : T.ink, { weight: "bold", align: "center" })], { width: "30px", height: "30px", cornerRadius: "8px", justifyContent: "center", flex: 0, backgroundColor: lead ? T.ink : T.slateTint, ...(lead ? {} : { borderColor: T.frame, borderWidth: "light" }) });
export const railTitle = (title: string, sub?: string) => rowBox([uiBox([], { width: "4px", backgroundColor: T.ink, cornerRadius: "2px", flex: 0 }), uiBox([uiText(title, "sm", T.ink, { weight: "bold" }), ...(sub ? [uiText(sub, "xxs", T.subtle)] : [])], { spacing: "none", flex: 1 })], { spacing: "md" });
export const timelineStep = (marker: string, contents: unknown[], last = false, lead = false) => rowBox([uiBox([uiBox([uiText(marker, "xxs", lead ? T.onInk : T.ink, { weight: "bold", align: "center" })],
  { width: "22px", height: "22px", cornerRadius: "11px", justifyContent: "center", backgroundColor: lead ? T.ink : T.paper, borderColor: T.ink, borderWidth: "medium" }),
  ...(last ? [] : [rowBox([uiBox([], { width: "2px", backgroundColor: "#B8BEC6", flex: 1 })], { justifyContent: "center", flex: 1 })])], { width: "22px", flex: 0, spacing: "xs" }), uiBox(contents, { flex: 1, spacing: "xs", paddingBottom: last ? "none" : "lg" })], { spacing: "md" });
const PHASE_STEPS = ["DISCOVERY", "EARLY_VALIDATION", "COMMERCIAL_VALIDATION", "INSTITUTIONAL_VALIDATION", "CONSENSUS", "RELIEVING"], PHASE_SHORT = ["初現", "驗證", "商業", "法人", "共識", "緩解"];
export const phaseLadder = (phase: string) => { const at = PHASE_STEPS.indexOf(phase); return uiBox([rowBox(PHASE_STEPS.map((_, i) => uiBox([], { height: "8px", cornerRadius: "4px", flex: 1, backgroundColor: phase === "BROKEN" ? T.paleNegative : i < at ? T.strongEnd : i === at ? T.ink : T.border })), { spacing: "xs" }), rowBox(PHASE_SHORT.map((lbl, i) => uiText(lbl, "xxs", i === at ? T.ink : T.subtle, { align: "center", flex: 1, ...(i === at ? { weight: "bold" } : {}) })), { spacing: "xs" })], { spacing: "xs" }); };
export const kvRow = (label: string, value: string) => rowBox([uiText(label, "xs", T.subtle, { flex: 2, gravity: "top" }), uiText(value, "sm", signColor(value), { flex: 3, align: "end", weight: "bold" })]);
export const bulletRow = (text: string, color: string = T.ink) => rowBox([uiBox([], { width: "6px", height: "6px", cornerRadius: "3px", backgroundColor: T.ink, flex: 0, offsetTop: "6px" }), uiText(text, "xs", color, { flex: 1 })]);
export const disclosureLine = (parts: readonly string[]) => uiText(parts.filter(p => p.length > 0).join("｜"), "xxs", T.subtle), disclosureGroups = (groups: readonly { label: string; text: string }[]) => groups.filter(g => g.label.trim() && g.text.trim()).map(g => ({ type: "text", size: "xxs", color: T.subtle, wrap: true, contents: [{ type: "span", text: `${g.label}｜`, color: T.subtle, weight: "bold" }, { type: "span", text: g.text.replace(/[\r\n]+/g, " "), color: T.subtle }] }));
export const altSummary = (p: { topic: string; status: string; next: string; date?: string }) => clampText(`${clampText(p.topic, 28)}｜${formatDate(p.date ?? new Date())}｜${clampText(p.status, 12)}｜${clampText(p.next, 10)}`, 60), shortAltText = (text: string, date?: string): string => clampText(`${clampText(text, 42)}｜${formatDate(date ?? new Date())}`, 60);
export function packCarousels(bubbles: readonly unknown[], altText: (index: number, total: number) => string, asOf?: string): LineOutboundMessage[] {
  const groups: unknown[][] = []; let lastBytes = 0;
  for (const b of bubbles) { const size = utf8Bytes(b), last = groups[groups.length - 1]; if (last && last.length < 5 && lastBytes + 1 + size <= 46_000) { last.push(b); lastBytes += 1 + size; } else { groups.push([b]); lastBytes = LINE_CAROUSEL_FRAME_BYTES + size; } }
  const messages: LineOutboundMessage[] = groups.map((contents, i) => ({ type: "flex", altText: shortAltText(altText(i, groups.length), asOf), contents: { type: "carousel", contents } }));
  assertLineMessages(messages); return messages;
}
