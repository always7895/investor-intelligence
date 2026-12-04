import type { LineOutboundMessage } from "../line-messages";
import { hasSealedManifestObject, type PublicSnapshotView } from "./public-snapshot";
import { dataTimeText } from "./report-age";
import { isRecord, strRange } from "./shared-kit";
import { companyShardCount, companyShardOf, readCompanyShard, sealedReportSha, VM_COMPANY_KEY } from "./v345-view-models";
export interface LookupRow { s: string; a: string[]; n: string; x: string; c: string; k: string; i: string | null; cv: 0 | 1; src: string }
export interface LookupHit { row: LookupRow; generatedAt: string }
const SYMBOL = /^[A-Z0-9][A-Z0-9.-]{0,14}$/, MARKETS = new Set(["UK", "SWEDEN", "EUROPE", "JAPAN", "KOREA", "TAIWAN", "CANADA", "HK", "AUSTRALIA", "SWITZERLAND", "INDIA", "SINGAPORE", "NORDIC"]);
const SRC_TEXT: Record<string, string> = { REVIEWED: "人工審核名錄", ID_SHARD: "交易所名錄", "REVIEWED+ID_SHARD": "人工審核名錄＋交易所名錄", UNIVERSE: "本輪研究名單", POOL: "全球動態觀察池名錄", "POOL+ID_SHARD": "全球動態觀察池＋交易所名錄" };
const validRow = (r: unknown): r is LookupRow => isRecord(r) && typeof r.s === "string" && SYMBOL.test(r.s) && Array.isArray(r.a) && r.a.length <= 8
  && r.a.every(a => typeof a === "string" && SYMBOL.test(a)) && strRange(r.n, 40) && strRange(r.x, 24) && strRange(r.c, 4) && MARKETS.has(String(r.k))
  && (r.i === null || /^[A-Z]{2}[A-Z0-9]{9}\d$/.test(String(r.i))) && (r.cv === 0 || r.cv === 1) && strRange(r.src, 24);
export const parseLookup = (raw: unknown): LookupRow[] | null => isRecord(raw) && raw.v === 1 && Array.isArray(raw.rows) && raw.rows.length <= 200 && raw.rows.every(validRow) ? raw.rows : null;
export function resolveLookup(rows: LookupRow[], token: string): LookupRow | null {
  const up = token.toUpperCase(), exact = rows.find(r => r.s === up); if (exact) return exact;
  const hits = rows.filter(r => r.a.includes(up)); if (hits.length === 1) return hits[0]!;
  if (/^(?:\d{4}|\d{6})$/.test(up) && !(Number(up) >= 1900 && Number(up) <= 2100)) {
    const suff = rows.filter(r => r.s.startsWith(`${up}.`));
    if (suff.length === 1) return suff[0]!;
  }
  return null;
}
export async function loadSealedLookup(view: PublicSnapshotView, token: string, nowMs: number = Date.now()): Promise<LookupHit | null> {
  if (view.kind !== "snapshot" || view.integrity !== "sealed" || !hasSealedManifestObject(view, "v213:top20-report:latest") || !hasSealedManifestObject(view, VM_COMPANY_KEY)) return null;
  const sha = await sealedReportSha(view); if (sha === null) return null;
  const first = companyShardOf(token, Math.max(companyShardCount(view), 1));
  let shard = await readCompanyShard(view, first, sha, nowMs), rows = shard ? parseLookup(shard.lk) : null, row = rows?.find(r => r.s === token.toUpperCase()) ?? null;
  if (!row && first !== 0) { shard = await readCompanyShard(view, 0, sha, nowMs); rows = shard ? parseLookup(shard.lk) : null; }
  if (!row) row = rows ? resolveLookup(rows, token) : null;
  return shard && row ? { row, generatedAt: shard.generated_at } : null;
}
export async function lookupPrefixMatches(view: PublicSnapshotView, prefix: string, nowMs: number = Date.now()): Promise<LookupHit[]> {
  if (!/^(?:\d{4}|\d{6})$/.test(prefix) || (prefix.length === 4 && Number(prefix) >= 1900 && Number(prefix) <= 2100)) return [];
  if (view.kind !== "snapshot" || view.integrity !== "sealed" || !hasSealedManifestObject(view, "v213:top20-report:latest") || !hasSealedManifestObject(view, VM_COMPANY_KEY)) return [];
  const sha = await sealedReportSha(view); if (sha === null) return [];
  const shard = await readCompanyShard(view, 0, sha, nowMs), rows = shard ? parseLookup(shard.lk) : null;
  return shard && rows ? rows.filter(r => r.s.startsWith(`${prefix}.`)).map(row => ({ row, generatedAt: shard.generated_at })) : [];
}
export const lookupText = ({ row: r, generatedAt }: LookupHit): string => [
  `【非美股代碼查詢｜${r.s}】`, dataTimeText(generatedAt), `名稱：${r.n}`, `交易所：${r.x}｜幣別：${r.c}｜市場：${r.k}`,
  r.i ? `ISIN：${r.i}` : "ISIN：本輪來源未提供（不以猜測補上）", `來源：${SRC_TEXT[r.src] ?? r.src}`,
  r.cv ? `已納入本輪研究名單，公司卡可輸入「Top20 公司 ${r.s}」。` : "不在本輪 SEC 研究名單與價格／財報覆蓋（NOT_IN_SEALED_COHORT）；僅提供名錄身分，不提供價格與預測。", "公開研究，非投資建議",
].join("\n");
export const lookupMessages = (hit: LookupHit): LineOutboundMessage[] => [{ type: "text", text: lookupText(hit) }];
const NUM_SYM = /^(?:\d{4}|\d{6})(?:\.(?:TW|TWO|T|KS|KQ|HK|SS|SZ|SI))?$/;
export const unknownSymbolReason = (typed: string) => {
  if (/^[A-Z][A-Z0-9.-]{0,14}$/.test(typed)) return `查無「${typed}」：不在本輪 SEC 研究名單、已封存期權資料與非美股名錄（UNKNOWN_SYMBOL）；不以猜測補代碼。`;
  if (NUM_SYM.test(typed) && !(/^\d{4}$/.test(typed) && Number(typed) >= 1900 && Number(typed) <= 2100)) {
    return `查無「${typed}」：不在本輪全球動態觀察池、已封存期權資料與非美股名錄（UNKNOWN_SYMBOL）；不以猜測補代碼。`;
  }
  return null;
};
export const NON_US_NOTE = "非美股：資料來源與期權涵蓋有限", SECONDARY_NOTE = "此代碼為優先股／票據，顯示發行公司", SECONDARY_UNSUPPORTED = "此代碼為優先股／票據／權證（非普通股），本輪查無對應發行公司普通股，不提供公司卡、價格與預測。";
const SECONDARY_SHAPE = /^([A-Z]{1,5})-P[A-Z]?$/, SECONDARY_CLASSES = new Set(["PREFERRED_STOCK", "WARRANT", "RIGHTS"]), NOTE_TITLE = /\b(?:notes?|debentures?)\b.*\bdue\b|\bdue\s+(?:19|20)\d\d\b|\d(?:\.\d+)?%\s+(?:senior\s+|subordinated\s+)?notes?\b/i;
export function secondaryKind(symbol: string, title?: string, secClass?: string): { issuer: string | null } | null {
  const up = symbol.toUpperCase(), shaped = SECONDARY_SHAPE.exec(up);
  const titled = !/^[A-Z]{1,5}$/.test(up) && ((secClass !== undefined && SECONDARY_CLASSES.has(secClass)) || (title !== undefined && NOTE_TITLE.test(title)));
  return shaped || titled ? { issuer: shaped ? shaped[1]! : null } : null;
}
export function withNote(msgs: LineOutboundMessage[], line: string): LineOutboundMessage[] {
  const [first, ...rest] = msgs; if (!first) return msgs;
  if (first.type === "text") return [{ ...first, text: `${line}\n${first.text}` }, ...rest];
  const c = (first as { contents?: { type?: string; contents?: unknown[]; body?: { contents?: unknown[] } } }).contents, bubble = c?.type === "carousel" ? c.contents?.[0] as { body?: { contents?: unknown[] } } | undefined : c;
  if (!bubble?.body?.contents) return msgs;
  const body = { ...bubble.body, contents: [{ type: "text", text: line, size: "xs", color: "#4A5058", wrap: true }, ...bubble.body.contents] };
  return [{ ...first, contents: c?.type === "carousel" ? { ...c, contents: [{ ...bubble, body }, ...c.contents!.slice(1)] } : { ...bubble, body } } as LineOutboundMessage, ...rest];
}
