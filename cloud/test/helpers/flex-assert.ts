import { expect } from "vitest";
import { LINE_THEME as T } from "../../src/v213/line-theme";
import { TOKENS } from "../../src/v213/design-tokens";

export type JsonDoc = Record<string, any>;
export const bytesOf = (v: unknown) => new TextEncoder().encode(JSON.stringify(v)).length;
export const nodesOf = (v: unknown, pred: (n: JsonDoc) => boolean): JsonDoc[] => !v || typeof v !== "object" ? []
  : Array.isArray(v) ? v.flatMap(i => nodesOf(i, pred)) : [...(pred(v as JsonDoc) ? [v as JsonDoc] : []), ...Object.values(v).flatMap(i => nodesOf(i, pred))];
export const textsOf = (v: unknown, includeButtons = false): string[] => nodesOf(v, n => typeof n.text === "string" && (includeButtons || n.type !== "button")).map(n => n.text as string);
export const bubblesOf = (v: unknown) => nodesOf(v, n => n.type === "bubble");
const UX_TAGS = new Set(["利多", "利空", "中性", "ATM", "併購", "訂單", "13F", "Serenity"]);
export const evRows = (v: unknown) => nodesOf(v, n => n.type === "box" && n.cornerRadius === "md" && n.contents?.[0]?.layout === "horizontal" && UX_TAGS.has(textsOf(n.contents[0])[0]!));
export const colorsOfText = (v: unknown, text: string) => nodesOf(v, n => n.text === text).map(n => n.color);
export const BANNED_UX_WORDS = ["成長分", "機會分", "分數", "評分", "熊", "牛", "爆發力", "EPS 情境", "目標價"];
export const findBannedWords = (v: unknown) => BANNED_UX_WORDS.filter(w => JSON.stringify(v).replaceAll("非目標價", "").includes(w));
export const hasAll = (v: string | readonly string[], xs: readonly string[], tag = "") => { for (const x of xs) expect(v, tag ? `${tag} ${x}` : x).toContain(x); };
export const lacksAll = (v: string | readonly string[], xs: readonly string[], tag = "") => { for (const x of xs) expect(v, tag ? `${tag} ${x}` : x).not.toContain(x); };
const COLOR_KEYS = new Set(["color", "backgroundColor", "borderColor", "startColor", "endColor", "centerColor"]), BIG = new Set(["xl", "xxl", "3xl", "4xl", "5xl"]);
export const collectHexes = (v: unknown, out = new Set<string>()): Set<string> => {
  if (Array.isArray(v)) v.forEach(i => collectHexes(i, out));
  else if (v && typeof v === "object") for (const [k, x] of Object.entries(v)) if (COLOR_KEYS.has(k) && typeof x === "string" && x.startsWith("#")) out.add(x.toUpperCase()); else collectHexes(x, out);
  return out;
};
export const BASE_UX_PALETTE = new Set<string>(([...Object.values(T), ...Object.values(TOKENS)] as unknown[]).filter((v): v is string => typeof v === "string" && v.startsWith("#")).map(v => v.toUpperCase()));
const lum = (hex: string) => { const [r, g, b] = [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16) / 255).map(c => c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4); return 0.2126 * r! + 0.7152 * g! + 0.0722 * b!; };
const ratio = (a: string, b: string) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x! + 0.05) / (y! + 0.05); };
export function contrastFailures(v: unknown, grounds: string[] = ["#FFFFFF"], out: string[] = []): string[] {
  if (Array.isArray(v)) { v.forEach(i => contrastFailures(i, grounds, out)); return out; }
  if (!v || typeof v !== "object" || (v as JsonDoc).type === "button") return out;
  const n = v as JsonDoc, g = n.type === "box" && (n.backgroundColor || n.background) ? [...(n.backgroundColor ? [String(n.backgroundColor)] : []), ...(n.background ? [n.background.startColor, n.background.centerColor, n.background.endColor].filter(Boolean) : [])] : grounds;
  const check = (text: string, color: string | undefined, size: string | undefined) => { if (color) for (const bg of g) if (ratio(color, bg) < (BIG.has(size ?? "") ? 3 : 4.5)) out.push(`${text.slice(0, 20)} ${color} on ${bg} = ${ratio(color, bg).toFixed(2)}`); };
  if (n.type === "text" && typeof n.text === "string") check(n.text, n.color, n.size);
  if (n.type === "text" && Array.isArray(n.contents)) for (const s of n.contents) check(s.text, s.color ?? n.color, s.size ?? n.size);
  for (const x of Object.values(n)) if (x && typeof x === "object") contrastFailures(x, g, out);
  return out;
}
