/** v3.4.3 NOTE (operator 2026-11-26): the v3.4.3 publisher never seals v213:quotes:v1. */
import type { PublicSnapshotView } from "./public-snapshot";
import { parseObjectMember, sealedHeader } from "./sealed-slice";
import { isRecord } from "./shared-kit";
export const ALPHA_VANTAGE_HOST = "www.alphavantage.co", SPOT_UNAVAILABLE_ZH = "現價暫不可用", ALPHA_VANTAGE_SOURCE_LABEL = "Alpha Vantage GLOBAL_QUOTE（免費金鑰，最近交易日；Yahoo 備援）";
const ALPHA_VANTAGE_FAMILIES: ReadonlySet<string> = new Set(["alpha_vantage_market", "alpha_vantage_adjusted"]);
const OPTIONS_SPOT_UNAVAILABLE_ZH = `${SPOT_UNAVAILABLE_ZH}，本輪不提供此標的的備兌買權建議。`, QUOTES_SCHEMA = "v213-quotes-v1", OPTIONS_SCHEMA = "v213-options-v2", QUOTES_KEY = "v213:quotes:v1";
export function isAlphaVantageProvenance(row: unknown): boolean {
  if (!isRecord(row)) return false;
  if (row.source === ALPHA_VANTAGE_SOURCE_LABEL || (typeof row.source_family === "string" && ALPHA_VANTAGE_FAMILIES.has(row.source_family)) || (typeof row.source_id === "string" && ALPHA_VANTAGE_FAMILIES.has(row.source_id))) return true;
  if (typeof row.source_url !== "string") return false;
  try { return new URL(row.source_url).hostname === ALPHA_VANTAGE_HOST; } catch { return false; }
}
const alphaVantageKeys = (doc: unknown) => { const ks = new Set<string>(); if (isRecord(doc) && isRecord(doc.quotes)) for (const [k, r] of Object.entries(doc.quotes)) if (isAlphaVantageProvenance(r)) ks.add(k); return ks; };
export const withheldOptionCycles = (cycles: unknown): unknown => isRecord(cycles) ? Object.fromEntries(Object.keys(cycles).map(p => [p, { unavailable: OPTIONS_SPOT_UNAVAILABLE_ZH }])) : cycles;
export function withAlphaVantageOwnerOnly(inner: PublicSnapshotView): PublicSnapshotView {
  if (inner.integrity === "invalid") return inner;
  return Object.freeze<PublicSnapshotView>({
    runId: inner.runId, kind: inner.kind, integrity: inner.integrity, text: ks => inner.text(ks),
    ...(inner.sealRunId === undefined ? {} : { sealRunId: inner.sealRunId }), ...(inner.sealSha256 === undefined ? {} : { sealSha256: inner.sealSha256 }),
    ...(typeof inner.hasSealedObject === "function" ? { hasSealedObject: (k: string) => inner.hasSealedObject!(k) } : {}),
    ...(typeof inner.sealedDigest === "function" ? { sealedDigest: (k: string) => inner.sealedDigest!(k) } : {}),
    async withheldOptionKey(key: string): Promise<boolean> {
      const qt = await inner.text([QUOTES_KEY]); if (qt === null) return false;
      const hdr = sealedHeader(qt, QUOTES_SCHEMA, "quotes");
      if (hdr !== undefined) { const row = parseObjectMember(qt, hdr, key, typeof inner.sealedDigest === "function" ? inner.sealedDigest(QUOTES_KEY)?.sha256 : undefined); if (row !== undefined) return row !== null && isAlphaVantageProvenance(row); }
      return alphaVantageKeys(await inner.json<unknown>([QUOTES_KEY])).has(key);
    },
    async json<T>(logicalKeys: string[]): Promise<T | null> {
      const doc = await inner.json<unknown>(logicalKeys); if (!isRecord(doc)) return doc as T | null;
      if (doc.schema === QUOTES_SCHEMA && isRecord(doc.quotes)) return { ...doc, quotes: Object.fromEntries(Object.entries(doc.quotes).filter(([, r]) => !isAlphaVantageProvenance(r))) } as T;
      if (doc.schema === OPTIONS_SCHEMA && isRecord(doc.options)) {
        const restricted = alphaVantageKeys(await inner.json<unknown>([QUOTES_KEY]));
        return restricted.size ? { ...doc, options: Object.fromEntries(Object.entries(doc.options).map(([k, c]) => [k, restricted.has(k) ? withheldOptionCycles(c) : c])) } as T : doc as T;
      }
      return doc as T;
    },
  });
}
