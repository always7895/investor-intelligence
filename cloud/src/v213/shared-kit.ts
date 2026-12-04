import { assertLineMessages, type LineOutboundMessage } from "../line-messages";
const ENCODER = new TextEncoder(), UTC_ISO_RE = /^(?!0000)\d{4}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])T(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d+)?Z$/;
export const DAY_RE = /^(?!0000)\d{4}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])$/, TICKER_RE = /^[A-Z0-9][A-Z0-9.\-]{0,14}$/, HEX64_RE = /^[0-9a-f]{64}$/;
export const isRecord = (v: unknown): v is Record<string, any> => typeof v === "object" && v !== null && !Array.isArray(v);
export const isFiniteNum = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v), positiveNum = (v: unknown): v is number => isFiniteNum(v) && v > 0;
export const inRange = (v: unknown, lo: number, hi: number): v is number => isFiniteNum(v) && v >= lo && v <= hi, inInt = (v: unknown, lo: number, hi: number): v is number => Number.isInteger(v) && (v as number) >= lo && (v as number) <= hi;
export const hasOwn = (o: object, k: string): boolean => Object.prototype.hasOwnProperty.call(o, k);
export function hasExactKeys(o: Record<string, unknown>, expected: readonly string[] | ReadonlySet<string>): boolean {
  const keys = Object.keys(o);
  return Array.isArray(expected) ? keys.length === expected.length && expected.every(k => hasOwn(o, k)) : keys.length === (expected as ReadonlySet<string>).size && keys.every(k => (expected as ReadonlySet<string>).has(k));
}
export const strRange = (v: unknown, max: number): v is string => typeof v === "string" && v.length > 0 && v.length <= max;
export const nonEmptyStr = (v: unknown, max = Infinity): v is string => typeof v === "string" && v.trim().length > 0 && v.length <= max, lineSafe = (v: unknown, max: number): v is string => nonEmptyStr(v, max) && !/[\r\n]/.test(v);
export const closeTo = (v: number, expected: number, absTol = 1e-4): boolean => Number.isFinite(expected) && Math.abs(v - expected) <= Math.max(absTol, Math.abs(expected) * 1e-3);
export const allFin = (xs: readonly unknown[]): xs is number[] => xs.every(isFiniteNum), allClose = (a: readonly number[], b: readonly number[], absTol = 1e-4): boolean => a.length === b.length && a.every((v, i) => closeTo(v, b[i]!, absTol));
export const clampNum = (v: number, lo: number, hi: number): number => Math.max(lo, Math.min(hi, v));
export const numClamp = (raw: string | undefined, def: number, min: number, max: number, zeroFb = false) => { if (raw === undefined || !raw.trim()) return clampNum(def, min, max); const n = Number(raw); return clampNum(!Number.isFinite(n) || (zeroFb && n === 0) ? def : n, min, max); };
export const failIf = (cond: boolean, err: string): void => { if (cond) throw new Error(err); };
export function reqFinite(v: unknown, field: string): number { if (!isFiniteNum(v)) throw new Error(`STRICT_FINITE_NUMBER_REQUIRED: ${field}`); return v; }
export function reqInt(v: unknown, field: string): number { const n = reqFinite(v, field); if (!Number.isSafeInteger(n)) throw new Error(`STRICT_INTEGER_REQUIRED: ${field}`); return n; }
export function reqStr(v: unknown, err: string): string { if (typeof v !== "string" || !v.trim()) throw new Error(err); return v.trim(); }
export const delIf = (o: Record<string, any>, k: string, bad: boolean) => { if (o[k] !== undefined && bad) delete o[k]; };
export const cleanRules = (o: Record<string, any>, rules: ReadonlyArray<readonly [string, boolean]>) => { for (const [k, bad] of rules) delIf(o, k, bad); };
export const cleanKeys = (obj: Record<string, unknown>, keep: (k: string, v: unknown) => boolean) => { for (const k of Object.keys(obj)) if (!keep(k, obj[k])) delete obj[k]; return Object.keys(obj).length; };
export function httpsUrl(raw: unknown): URL | null {
  if (typeof raw !== "string") return null;
  try { const u = new URL(raw); return u.protocol === "https:" && u.hostname !== "" && u.username === "" && u.password === "" && (!u.port || u.port === "443") ? u : null; } catch { return null; }
}
export function hasPersonalDisclosure(text: string): boolean {
  const n = text.normalize("NFKC");
  return /(?:我(?:目前)?(?:持有|持倉|持仓|買了|买了|賣了|卖了)|我的(?:持倉|持仓|部位|投資組合|投资组合|券商|帳戶|账户|成本|均價|均价|股數|股数|損益|损益|保證金|保证金|購買力|购买力))/i.test(n)
    || /(?:\bmy\s+(?:portfolio|positions?|broker(?:age)?\s+account|account|cost\s+basis|average\s+price|margin|buying\s+power|p&l)\b|\bi\s+(?:own|hold|bought|sold)\b|\bi\s+have\s+\d+(?:\.\d+)?\s+(?:shares?|contracts?)\b)/i.test(n);
}
export function dayUtcMs(raw: unknown): number | null {
  if (typeof raw !== "string" || !DAY_RE.test(raw)) return null; const ms = Date.parse(`${raw}T00:00:00Z`); return Number.isFinite(ms) && new Date(ms).toISOString().slice(0, 10) === raw ? ms : null;
}
export const isRealDay = (raw: unknown): raw is string => dayUtcMs(raw) !== null;
export function isUtcIso(raw: unknown, exactNoFrac = false): raw is string {
  if (typeof raw !== "string") return false;
  if (exactNoFrac) { if (!/^(?!0000)\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/.test(raw)) return false; const ms = Date.parse(raw); return Number.isFinite(ms) && `${new Date(ms).toISOString().slice(0, 19)}Z` === raw; }
  if (!UTC_ISO_RE.test(raw)) return false; const ms = Date.parse(raw); if (!Number.isFinite(ms)) return false; const iso = new Date(ms).toISOString(); return raw.includes(".") ? iso === raw : iso === raw.replace("Z", ".000Z");
}
export const isClockFresh = (stamp: unknown, nowMs: number, maxAgeMs: number, futureSkewMs = 300_000): boolean => { const ms = typeof stamp === "string" ? Date.parse(stamp) : NaN; return Number.isFinite(ms) && nowMs - ms <= maxAgeMs && ms - nowMs <= futureSkewMs; };
export const toHex = (buf: ArrayBuffer | Uint8Array): string => Array.from(buf instanceof Uint8Array ? buf : new Uint8Array(buf), b => b.toString(16).padStart(2, "0")).join("");
export const utf8Bytes = (v: unknown): number => ENCODER.encode(typeof v === "string" ? v : JSON.stringify(v)).length, parseJson = (raw: string): unknown => { try { return JSON.parse(raw); } catch { return null; } };
export const pctFmt = (v: number, digits = 1, signed = false): string => `${signed && v >= 0 ? "+" : ""}${(v * 100).toFixed(digits)}%`, usdFmt = (v: number): string => `US$${Math.round(v).toLocaleString("en-US")}`;
export const taipeiDateTime = (ms: number): string => new Date(ms + 28_800_000).toISOString().replace("T", " ").slice(0, 16);
export const sha256Hex = async (raw: string): Promise<string> => toHex(await crypto.subtle.digest("SHA-256", ENCODER.encode(raw)));
export const hmacSha256Hex = async (secret: string, raw: string): Promise<string> => toHex(await crypto.subtle.sign("HMAC", await crypto.subtle.importKey("raw", ENCODER.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]), ENCODER.encode(raw)));
export function canonicalJson(node: unknown): string {
  if (typeof node === "number" && !Number.isFinite(node)) throw new Error("NONFINITE_CANONICAL_JSON");
  if (node === null || typeof node !== "object") return JSON.stringify(node) ?? "null";
  if (Array.isArray(node)) return `[${node.map(canonicalJson).join(",")}]`;
  const r = node as Record<string, unknown>; return `{${Object.keys(r).filter(k => r[k] !== undefined).sort().map(k => `${JSON.stringify(k)}:${canonicalJson(r[k])}`).join(",")}}`;
}
export const envBool = (v: string | undefined, def = false): boolean => v === undefined ? def : ["1", "true", "yes", "on"].includes(v.trim().toLowerCase());
export const jsonResponse = (value: unknown, status = 200): Response => new Response(JSON.stringify(value), { status, headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store", "x-content-type-options": "nosniff" } });
export async function postDoJson(ns: DurableObjectNamespace, name: string, path: string, payload?: unknown): Promise<{ status: number; data: Record<string, any> | null }> {
  const res = await ns.get(ns.idFromName(name)).fetch(`https://do.internal${path}`, { method: "POST", headers: { "content-type": "application/json; charset=utf-8" }, body: payload === undefined ? undefined : JSON.stringify(payload) });
  return { status: res.status, data: await res.json().catch(() => null) as Record<string, any> | null };
}
export function packTextChunks(blocks: readonly string[], sep: string, maxChars: number, maxMsgs: number, errLong: string, errCount: string): string[] {
  const chunks: string[] = []; let cur = "";
  for (const b of blocks) { if (b.length > maxChars) throw new Error(errLong); if (!cur) cur = b; else if (cur.length + sep.length + b.length <= maxChars) cur += sep + b; else { chunks.push(cur); cur = b; } }
  if (cur) chunks.push(cur); if (chunks.length < 1 || chunks.length > maxMsgs) throw new Error(errCount); return chunks;
}
export const flexCarousel = (altText: string, bubbles: unknown[]): LineOutboundMessage[] => { const msgs: LineOutboundMessage[] = [{ type: "flex", altText, contents: { type: "carousel", contents: bubbles } }]; assertLineMessages(msgs); return msgs; };
export const textMessages = (texts: readonly string[]): LineOutboundMessage[] => { const msgs: LineOutboundMessage[] = texts.map(text => ({ type: "text", text })); assertLineMessages(msgs); return msgs; };
export const packText = (blocks: readonly string[], sep: string, maxChars: number, maxMsgs: number, errLong: string, errCount: string): LineOutboundMessage[] => textMessages(packTextChunks(blocks, sep, maxChars, maxMsgs, errLong, errCount));