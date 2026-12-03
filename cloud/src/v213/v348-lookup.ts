/**
 * v3.4.8 (T13): the reviewed non-US identity lookup. The producer (scripts/nonus_lookup_t13.py) seals the rows as the top-level `lk` of the company
 * view-model blob (`v213:vm:company:v1`, no new key); this module reads them behind the same report-digest binding as the cards, resolves a typed
 * symbol, cashtag or company word (IQE, IQE.L, SIVE, SIVE.ST ...) to one row, and answers with the identity or, for a sealed card, the card. An unknown
 * symbol gets a named reason, never the generic help text. Nothing here prices, ranks or forecasts; ISIN is shown only when the row holds one.
 */
import type { LineOutboundMessage } from "../line-messages";
import { hasSealedManifestObject, type PublicSnapshotView } from "./public-snapshot";
import { dataTimeText } from "./report-age";
import { companyShardCount, companyShardOf, readCompanyShard, sealedReportSha, VM_COMPANY_KEY } from "./v345-view-models";

export interface LookupRow {
  s: string; a: string[]; n: string; x: string; c: string; k: string; i: string | null; cv: 0 | 1; src: string;
}
export interface LookupHit { row: LookupRow; generatedAt: string }

const SYMBOL = /^[A-Z0-9][A-Z0-9.-]{0,14}$/;
const MARKETS = new Set(["UK", "SWEDEN", "EUROPE", "JAPAN", "KOREA", "TAIWAN", "CANADA"]);
const SRC_TEXT: Record<string, string> = { REVIEWED: "人工審核名錄", ID_SHARD: "交易所名錄", "REVIEWED+ID_SHARD": "人工審核名錄＋交易所名錄", UNIVERSE: "本輪研究名單" };
const text = (v: unknown, max: number): v is string => typeof v === "string" && v.length > 0 && v.length <= max;

const validRow = (r: unknown): r is LookupRow => !!r && typeof r === "object" && !Array.isArray(r)
  && typeof (r as LookupRow).s === "string" && SYMBOL.test((r as LookupRow).s)
  && Array.isArray((r as LookupRow).a) && (r as LookupRow).a.length <= 8 && (r as LookupRow).a.every(a => typeof a === "string" && SYMBOL.test(a))
  && text((r as LookupRow).n, 40) && text((r as LookupRow).x, 24) && text((r as LookupRow).c, 4) && MARKETS.has((r as LookupRow).k)
  && ((r as LookupRow).i === null || /^[A-Z]{2}[A-Z0-9]{9}\d$/.test((r as LookupRow).i as string))
  && ((r as LookupRow).cv === 0 || (r as LookupRow).cv === 1) && text((r as LookupRow).src, 24);

/** The sealed rows, or null when absent or malformed (a bad block is no lookup, never an error). */
export function parseLookup(raw: unknown): LookupRow[] | null {
  const lk = raw as { v?: unknown; rows?: unknown } | null | undefined;
  if (!lk || typeof lk !== "object" || lk.v !== 1 || !Array.isArray(lk.rows) || lk.rows.length > 200 || !lk.rows.every(validRow)) return null;
  return lk.rows as LookupRow[];
}

/** One row for a typed token: exact symbol first, then an alias; ambiguity (two rows claim the alias) resolves to none. */
export function resolveLookup(rows: LookupRow[], token: string): LookupRow | null {
  const up = token.toUpperCase();
  const exact = rows.find(r => r.s === up);
  if (exact) return exact;
  const hits = rows.filter(r => r.a.includes(up));
  return hits.length === 1 ? hits[0]! : null;
}

export async function loadSealedLookup(view: PublicSnapshotView, token: string, nowMs: number = Date.now()): Promise<LookupHit | null> {
  if (view.kind !== "snapshot" || view.integrity !== "sealed" || !hasSealedManifestObject(view, "v213:top20-report:latest") || !hasSealedManifestObject(view, VM_COMPANY_KEY)) return null;
  const sha = await sealedReportSha(view);   // hashed once per snapshot view (Neon R2 F3)
  if (sha === null) return null;
  // v3.5.8 M2: an exact symbol is answered from the shard of that symbol (the one its card is read from, shared per request, so 1 company get); shard 0 holds every
  // row for aliases and company words (and is the only place a v3.5.7 Worker looks), so a miss falls back to it.
  const first = companyShardOf(token, Math.max(companyShardCount(view), 1));
  let shard = await readCompanyShard(view, first, sha, nowMs);
  let rows = shard ? parseLookup(shard.lk) : null;
  let row = rows?.find(r => r.s === token.toUpperCase()) ?? null;
  if (!row && first !== 0) {
    shard = await readCompanyShard(view, 0, sha, nowMs);
    rows = shard ? parseLookup(shard.lk) : null;
  }
  if (!row) row = rows ? resolveLookup(rows, token) : null;
  return shard && row ? { row, generatedAt: shard.generated_at } : null;
}

export function lookupText(hit: LookupHit): string {
  const r = hit.row;
  return [
    `【非美股代碼查詢｜${r.s}】`,
    dataTimeText(hit.generatedAt),
    `名稱：${r.n}`,
    `交易所：${r.x}｜幣別：${r.c}｜市場：${r.k}`,
    r.i ? `ISIN：${r.i}` : "ISIN：本輪來源未提供（不以猜測補上）",
    `來源：${SRC_TEXT[r.src] ?? r.src}`,
    r.cv ? "已納入本輪研究名單，公司卡可輸入「Top20 公司 " + r.s + "」。" : "不在本輪 SEC 研究名單與價格／財報覆蓋（NOT_IN_SEALED_COHORT）；僅提供名錄身分，不提供價格與預測。",
    "公開研究，非投資建議",
  ].join("\n");
}

export const lookupMessages = (hit: LookupHit): LineOutboundMessage[] => [{ type: "text", text: lookupText(hit) }];

/** The named reason for a symbol-shaped query (typed in capitals) that no sealed list holds; null for plain words, which keep the generic reply. */
export function unknownSymbolReason(typed: string): string | null {
  return /^[A-Z][A-Z0-9.-]{0,14}$/.test(typed) ? `查無「${typed}」：不在本輪 SEC 研究名單、已封存期權資料與非美股名錄（UNKNOWN_SYMBOL）；不以猜測補代碼。` : null;
}

/** v3.5.6 K3: the one fact line of a covered non-US company card. */
export const NON_US_NOTE = "非美股：資料來源與期權涵蓋有限";
/** v3.5.6 K2: preferred, notes, warrants and rights are not the issuer's common stock; the typed code shows the issuer card with this line. */
export const SECONDARY_NOTE = "此代碼為優先股／票據，顯示發行公司";
export const SECONDARY_UNSUPPORTED = "此代碼為優先股／票據／權證（非普通股），本輪查無對應發行公司普通股，不提供公司卡、價格與預測。";
const SECONDARY_SHAPE = /^([A-Z]{1,5})-P[A-Z]?$/;
const SECONDARY_CLASSES = new Set(["PREFERRED_STOCK", "WARRANT", "RIGHTS"])   // not UNIT: the identity class tags any name with "units" (MLP common units, trust units);
const NOTE_TITLE = /\b(?:notes?|debentures?)\b.*\bdue\b|\bdue\s+(?:19|20)\d\d\b|\d(?:\.\d+)?%\s+(?:senior\s+|subordinated\s+)?notes?\b/i;
/** null: an ordinary code. Else the issuer's common-stock ticker when the symbol shape names it (BAC-PL -> BAC; the US dash form only, never a dot suffix), or null issuer for a title-only match (notes). */
export function secondaryKind(symbol: string, title?: string, secClass?: string): { issuer: string | null } | null {
  const shaped = SECONDARY_SHAPE.exec(symbol.toUpperCase());
  // a plain 1-5 letter ticker always keeps its normal card: the identity name regex tags a company named "Pro-Dex" as preferred
  const titled = !/^[A-Z]{1,5}$/.test(symbol.toUpperCase()) && ((secClass !== undefined && SECONDARY_CLASSES.has(secClass)) || (title !== undefined && NOTE_TITLE.test(title)));
  return shaped || titled ? { issuer: shaped ? shaped[1]! : null } : null;
}

/** v3.5.6: one fact line inside the first message (the top of its first bubble, or the head of a text), never a new message, so the 5-message LINE limit is untouched. */
export function withNote(msgs: LineOutboundMessage[], line: string): LineOutboundMessage[] {
  const [first, ...rest] = msgs;
  if (!first) return msgs;
  if (first.type === "text") return [{ ...first, text: `${line}
${first.text}` }, ...rest];
  const c = (first as { contents?: { type?: string; contents?: unknown[]; body?: { contents?: unknown[] } } }).contents;
  const bubble = c?.type === "carousel" ? c.contents?.[0] as { body?: { contents?: unknown[] } } | undefined : c;
  if (!bubble?.body?.contents) return msgs;
  const note = { type: "text", text: line, size: "xs", color: "#4A5058", wrap: true };
  const body = { ...bubble.body, contents: [note, ...bubble.body.contents] };
  const next = c?.type === "carousel" ? { ...c, contents: [{ ...bubble, body }, ...c.contents!.slice(1)] } : { ...bubble, body };
  return [{ ...first, contents: next } as LineOutboundMessage, ...rest];
}
