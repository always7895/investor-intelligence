import type { LineEnv } from "./line";
import { utf8Bytes } from "./v213/shared-kit";
import { localizeLineMessages } from "./v213/status-labels";
export type LineOutboundMessage = { type: "text"; text: string } | { type: "flex"; altText: string; contents: Record<string, unknown> };
export const LINE_CAROUSEL_FRAME_BYTES = '{"type":"carousel","contents":[]}'.length;
export async function replyMessages(env: LineEnv, replyToken: string, messages: readonly LineOutboundMessage[]): Promise<void> {
  const localized = localizeLineMessages(messages); assertLineMessages(localized);
  const res = await (env.LINE_REPLY_FETCH ?? fetch)("https://api.line.me/v2/bot/message/reply", {
    method: "POST", headers: { "content-type": "application/json", authorization: `Bearer ${env.LINE_CHANNEL_ACCESS_TOKEN}` }, body: JSON.stringify({ replyToken, messages: localized }),
  });
  if (!res.ok) throw new Error(`LINE_REPLY_${res.status};request_id=${res.headers.get("x-line-request-id") ?? "unknown"}`);
}
export function plainBubbleArray(value: unknown): value is Record<string, unknown>[] {
  try {
    if (!Array.isArray(value) || Object.getPrototypeOf(value) !== Array.prototype || Object.getOwnPropertyDescriptor(Array.prototype, "toJSON") || Object.getOwnPropertyDescriptor(Object.prototype, "toJSON")) return false;
    const keys = Reflect.ownKeys(value); if (keys.length !== value.length + 1 || keys[value.length] !== "length") return false;
    for (let i = 0; i < value.length; i++) {
      if (keys[i] !== String(i)) return false;
      const e = Object.getOwnPropertyDescriptor(value, String(i)), b = e?.value, p = b && typeof b === "object" ? Object.getPrototypeOf(b) : undefined;
      if (!e?.enumerable || !("value" in e) || (p !== Object.prototype && p !== null) || Object.getOwnPropertyDescriptor(b, "toJSON")) return false;
      const t = Object.getOwnPropertyDescriptor(b, "type"); if (!t?.enumerable || !("value" in t)) return false;
    }
    return true;
  } catch { return false; }
}
function plainCarousel(container: Record<string, unknown>): boolean {
  try {
    const p = Object.getPrototypeOf(container), keys = Reflect.ownKeys(container);
    if ((p !== Object.prototype && p !== null) || Object.getOwnPropertyDescriptor(Object.prototype, "toJSON")) return false;
    if (keys.length !== 2 || !((keys[0] === "type" && keys[1] === "contents") || (keys[0] === "contents" && keys[1] === "type"))) return false;
    const t = Object.getOwnPropertyDescriptor(container, "type"), c = Object.getOwnPropertyDescriptor(container, "contents");
    return Boolean(t?.enumerable && "value" in t && t.value === "carousel" && c?.enumerable && "value" in c && plainBubbleArray(c.value));
  } catch { return false; }
}
export function assertLineMessages(messages: readonly LineOutboundMessage[]): void {
  if (!Array.isArray(messages) || messages.length < 1 || messages.length > 5) throw new Error("LINE_MESSAGE_COUNT_INVALID");
  for (const m of messages) {
    if (m.type === "text") { if (!m.text || m.text.length > 4900) throw new Error("LINE_TEXT_SIZE_INVALID"); continue; }
    if (m.type !== "flex" || !m.altText || m.altText.length > 400) throw new Error("LINE_FLEX_ALT_INVALID");
    const c = m.contents; if (c.type !== "carousel" || !Array.isArray(c.contents) || c.contents.length < 1 || c.contents.length > 5) throw new Error("LINE_FLEX_CAROUSEL_INVALID");
    const plain = plainCarousel(c); let total = plain ? LINE_CAROUSEL_FRAME_BYTES + c.contents.length - 1 : utf8Bytes(c), ok = true;
    for (const b of c.contents) { const n = b ? utf8Bytes(b) : 0; if (plain) total += n; if (!b || b.type !== "bubble" || n > 28000) ok = false; }
    if (total > 48000) throw new Error("LINE_FLEX_CAROUSEL_TOO_LARGE"); if (!ok) throw new Error("LINE_FLEX_BUBBLE_INVALID");
    for (const b of c.contents) assertFlexNode(b, "bubble");
  }
}
// Read-only LINE Messaging API Flex schema check: catches payloads LINE would reject with HTTP 400 (e.g. `width` on a text component).
const keySet = (s: string) => new Set(s.split(" "));
const POS = "flex margin position offsetTop offsetBottom offsetStart offsetEnd action";
const FLEX_KEYS: Record<string, Set<string>> = {
  bubble: keySet("type size direction header hero body footer styles action"),
  box: keySet(`type layout contents backgroundColor borderColor borderWidth cornerRadius width maxWidth height maxHeight spacing paddingAll paddingTop paddingBottom paddingStart paddingEnd justifyContent alignItems background ${POS}`),
  image: keySet(`type url size aspectRatio aspectMode backgroundColor align gravity ${POS}`),
  text: keySet(`type text contents adjustMode size scaling align gravity wrap lineSpacing maxLines weight color style decoration ${POS}`),
  span: keySet("type text color size weight style decoration"),
  button: keySet(`type height style color gravity adjustMode scaling ${POS}`),
  separator: keySet("type margin color"),
};
const HEX = /^#[0-9A-Fa-f]{6}([0-9A-Fa-f]{2})?$/, SPACE = /^(none|xs|sm|md|lg|xl|xxl|\d+(\.\d+)?px)$/, BORDER = /^(none|light|normal|medium|semi-bold|bold|\d+(\.\d+)?px)$/;
const SPACE_KEYS = ["spacing", "margin", "cornerRadius", "paddingAll", "paddingTop", "paddingBottom", "paddingStart", "paddingEnd"], COLOR_KEYS = ["color", "backgroundColor", "borderColor"];
const isObj = (v: unknown): v is Record<string, unknown> => Boolean(v) && typeof v === "object" && !Array.isArray(v);
const nonEmpty = (v: unknown) => typeof v === "string" && v.length > 0;
function assertFlexNode(node: unknown, want?: "bubble" | "box" | "hero" | "span"): void {
  const bad = () => { throw new Error("LINE_FLEX_SCHEMA_INVALID"); };
  if (!isObj(node)) return bad();
  const type = node.type, allowed = typeof type === "string" ? FLEX_KEYS[type] : undefined;
  const wantOk = want === "hero" ? (type === "box" || type === "image") : want ? type === want : (type !== "bubble" && type !== "span");
  if (!allowed || !wantOk) return bad();
  for (const k of Object.keys(node)) if (!allowed.has(k)) bad();
  for (const k of COLOR_KEYS) if (node[k] !== undefined && !(typeof node[k] === "string" && HEX.test(node[k] as string))) bad();
  for (const k of SPACE_KEYS) if (node[k] !== undefined && !(typeof node[k] === "string" && SPACE.test(node[k] as string))) bad();
  if (node.borderWidth !== undefined && !(typeof node.borderWidth === "string" && BORDER.test(node.borderWidth))) bad();
  if (node.action !== undefined && (!isObj(node.action) || !nonEmpty(node.action.type))) bad();
  switch (type) {
    case "bubble":
      if (!(["header", "hero", "body", "footer"] as const).some(k => node[k] !== undefined)) bad();
      for (const k of ["header", "body", "footer"] as const) if (node[k] !== undefined) assertFlexNode(node[k], "box");
      if (node.hero !== undefined) assertFlexNode(node.hero, "hero");
      break;
    case "box":
      if (!(node.layout === "horizontal" || node.layout === "vertical" || node.layout === "baseline") || !Array.isArray(node.contents)) bad();
      for (const child of node.contents as unknown[]) assertFlexNode(child); break;
    case "text":
      if (node.text !== undefined && node.contents !== undefined) bad();
      if (node.text !== undefined) { if (!nonEmpty(node.text)) bad(); }
      else if (!Array.isArray(node.contents) || node.contents.length < 1) bad();
      else for (const s of node.contents) assertFlexNode(s, "span");
      break;
    case "image": if (!nonEmpty(node.url)) bad(); break;
    case "span": if (!nonEmpty(node.text)) bad(); break;
    case "button":
      if (!isObj(node.action) || !nonEmpty(node.action.type)) bad();
      if (node.height !== undefined && node.height !== "sm" && node.height !== "md") bad();
      break;
  }
}
