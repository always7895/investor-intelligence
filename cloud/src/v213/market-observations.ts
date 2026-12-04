import type { PublicSnapshotView } from "./public-snapshot";
import { MARKET_SUFFIX_SCHEMES, type GlobalIdentityRecord } from "./global-identity";
import { validateCoveredCallCycle, isValidUtcIsoInstant, type CoveredCallCycle } from "./covered-call";
import { admitPublicOption, OPTION_RIGHTS_NOT_ADMITTED_ZH } from "./public-options-admission";
import { withheldOptionCycles } from "./alpha-vantage-viewer";
import { parseObjectMember, sealedHeader } from "./sealed-slice";
import { OPTIONS_MAX_AGE_DEFAULT_MS } from "./options-max-age";
import { hasOwn, isClockFresh, isFiniteNum, isRecord, positiveNum, strRange } from "./shared-kit";
export const QUOTES_KEY = "v213:quotes:v1", OPTIONS_KEY = "v213:options:v2", OPTIONS_SHARD_KEYS = [OPTIONS_KEY, "v213:options:v2:s1", "v213:options:v2:s2"] as const;
export interface DelayedQuote { symbol: string; price: number; previous_close: number | null; change_pct: number | null; currency: string | null; asof: string | null; fetched_at: string | null; source: string; source_url: string }
const EUROPE_VENUE: Record<string, string> = { "EURONEXT PARIS": "PA", "EURONEXT AMSTERDAM": "AS", "EURONEXT BRUSSELS": "BR", "BORSA ITALIANA": "MI" };
export function observationSymbol(record: Pick<GlobalIdentityRecord, "symbol" | "market" | "venue">): string {
  const base = record.symbol.replace(/ /g, "-"), ven = record.venue.toUpperCase();
  return record.market === "SWEDEN" ? `${base}.ST` : record.market === "TAIWAN" ? `${base}.${ven === "TPEX" ? "TWO" : "TW"}` : record.market === "JAPAN" ? `${base}.T`
    : record.market === "UK" ? `${base.replace(/\./g, "-")}.L` : record.market === "KOREA" ? `${base}.${ven === "KOSDAQ" ? "KQ" : "KS"}` : record.market === "EUROPE" && EUROPE_VENUE[ven] ? `${base}.${EUROPE_VENUE[ven]}` : base;
}
const quoteClock = (v: unknown) => typeof v === "string" && Number.isFinite(Date.parse(v)) ? v : null, obsClock = (asof: unknown, gen: unknown) => { const c = quoteClock(asof); return c !== null && Date.parse(c) !== Date.parse(String(gen)) ? c : null; };
export async function loadDelayedQuote(view: PublicSnapshotView, symbol: string, now = Date.now()): Promise<DelayedQuote | null> {
  if (view.integrity !== "sealed") return null; const doc = await view.json<{ schema?: unknown; generated_at?: unknown; quotes?: Record<string, DelayedQuote> }>([QUOTES_KEY]);
  if (!doc || doc.schema !== "v213-quotes-v1" || !isClockFresh(doc.generated_at, now, OPTIONS_MAX_AGE_DEFAULT_MS) || !isRecord(doc.quotes)) return null;
  const q = hasOwn(doc.quotes, symbol) ? doc.quotes[symbol] : undefined; if (!q || !positiveNum(q.price) || typeof q.source_url !== "string" || !q.source_url.startsWith("https://")) return null;
  const asof = obsClock(q.asof, doc.generated_at); return { ...q, asof, fetched_at: quoteClock(q.fetched_at) ?? (asof === null ? quoteClock(q.asof) : null) };
}
export const priceShardKey = (market: string) => `v213:prices:v1:${market}`, PRICE_MAX_AGE_MS = 4 * 86400_000;
export const PRICE_SOURCE_LABEL: Record<string, string> = { "nasdaq-us-screener": "Nasdaq 股票篩選器（延遲）", "twse-day-all": "臺灣證交所每日收盤", "tpex-daily-close": "櫃買中心每日收盤", "nasdaq-stockholm-main": "Nasdaq Nordic 斯德哥爾摩（延遲）", "nasdaq-stockholm-first-north": "Nasdaq Nordic First North（延遲）", "euronext-equities": "Euronext 收盤", "yahoo-daily-close": "Yahoo Finance 日收盤（非官方）", "lse-main-market": "倫敦證交所主板（延遲）", "lse-aim": "倫敦證交所 AIM（延遲）" };
export async function loadListingPrice(view: PublicSnapshotView, record: Pick<GlobalIdentityRecord, "symbol" | "market" | "venue">, now = Date.now()): Promise<DelayedQuote | null> {
  if (view.integrity !== "sealed") return null; const doc = await view.json<{ schema?: unknown; market?: unknown; generated_at?: unknown; sources?: unknown; rows?: Record<string, unknown> }>([priceShardKey(record.market)]);
  if (!doc || doc.schema !== "v213-price-shard-v1" || doc.market !== record.market || !Array.isArray(doc.sources) || !isRecord(doc.rows) || !isClockFresh(doc.generated_at, now, PRICE_MAX_AGE_MS)) return null;
  const k = record.market === "EUROPE" ? `${record.venue.toUpperCase()}|${record.symbol}` : record.symbol, row = hasOwn(doc.rows, k) ? doc.rows[k] : undefined; if (!Array.isArray(row) || row.length !== 5) return null;
  const [price, chg, asof, ccy, srcIdx] = row, src = Number.isInteger(srcIdx) ? (doc.sources as { id?: unknown; url?: unknown; retrieved_at?: unknown }[])[srcIdx as number] : undefined;
  if (!positiveNum(price) || !(chg === null || isFiniteNum(chg)) || !(asof === null || (typeof asof === "string" && /^\d{4}-\d{2}-\d{2}$/.test(asof))) || typeof ccy !== "string" || ccy.length > 8 || !src || typeof src.url !== "string" || !src.url.startsWith("https://") || typeof src.id !== "string") return null;
  return { symbol: record.symbol, price, previous_close: null, change_pct: chg === null ? null : (chg as number) / 100, currency: ccy, asof: obsClock(asof, doc.generated_at), fetched_at: quoteClock(src.retrieved_at) ?? quoteClock(doc.generated_at), source: PRICE_SOURCE_LABEL[src.id] ?? src.id, source_url: src.url };
}
export const optionTickerKeys = (raw: string): string[] => { const upper = raw.trim().toUpperCase(), base = upper.replace(/\.ST$/, "").replace(/[\s./]+/g, "-"); return upper.endsWith(".ST") ? [`${base}.ST`] : [base, `${base}.ST`]; };
export const optionStockholmQuery = (matchedKey: string, currency: string) => matchedKey.endsWith(".ST") ? matchedKey : (currency === "SEK" ? `${matchedKey}.ST` : "");
function optionMarketIsCoherent(cycle: CoveredCallCycle): boolean {
  const dot = cycle.ticker.lastIndexOf("."), stMkt = MARKET_SUFFIX_SCHEMES[".ST"]?.market, market = dot >= 0 ? MARKET_SUFFIX_SCHEMES[cycle.ticker.slice(dot)]?.market : (optionStockholmQuery(cycle.ticker, cycle.currency) ? stMkt : "US");
  if (!market || market === "UNKNOWN") return true;
  const contract = market === "US" ? { currency: "USD", jurisdictions: ["US"] } : market === stMkt ? { currency: "SEK", jurisdictions: ["SE"] } : undefined;
  return !contract || (cycle.currency === contract.currency && (cycle.jurisdiction === undefined || contract.jurisdictions.includes(cycle.jurisdiction)));
}
export type OptionObservation = { quote: unknown } | { unavailable: string } | null;
export type OptionDiagnosticStatus = "SNAPSHOT_UNAVAILABLE" | "DOCUMENT_ABSENT" | "DOCUMENT_INVALID_OR_UNREADABLE" | "DOCUMENT_STALE" | "TICKER_NOT_IN_SNAPSHOT" | "PERIOD_UNAVAILABLE" | "QUOTE_INVALID_OR_STALE" | "RIGHTS_NOT_ADMITTED" | "FOUND";
export interface DetailedOptionObservation { status: OptionDiagnosticStatus; quote?: CoveredCallCycle; unavailable?: string; strategyReasons?: { cc: string; csp: string; collar: string }; docGeneratedAt?: string; ticker?: string; period?: "weekly" | "monthly" }
type OptionsDocument = { schema?: unknown; generated_at?: unknown; options?: Record<string, Record<string, unknown>> };
async function optionsDocumentForKeys(view: PublicSnapshotView, keys: readonly string[], storeKey: string = OPTIONS_KEY): Promise<OptionsDocument | undefined> {
  try {
    const text = await view.text([storeKey]); if (text === null) return undefined; const header = sealedHeader(text, "v213-options-v2", "options"); if (!header) return undefined;
    const sha = typeof view.sealedDigest === "function" ? view.sealedDigest(storeKey)?.sha256 : undefined, options: Record<string, Record<string, unknown>> = {};
    for (const key of keys) { const m = parseObjectMember(text, header, key, sha); if (m === undefined) return undefined; if (m === null) continue; options[key] = (typeof view.withheldOptionKey === "function" && await view.withheldOptionKey(key) ? withheldOptionCycles(m) : m) as Record<string, unknown>; break; }
    return { schema: "v213-options-v2", generated_at: header.generated_at, options };
  } catch { return undefined; }
}
export async function loadDetailedOptionObservation(view: PublicSnapshotView, candidateKeys: string | readonly string[], period: "weekly" | "monthly", now = Date.now(), maxAgeMs: number = OPTIONS_MAX_AGE_DEFAULT_MS): Promise<DetailedOptionObservation> {
  if (view.integrity !== "sealed") return { status: "SNAPSHOT_UNAVAILABLE", period };
  if (typeof view.hasSealedObject === "function" && !view.hasSealedObject(OPTIONS_KEY)) return { status: "DOCUMENT_ABSENT", period };
  const keys = typeof candidateKeys === "string" ? [candidateKeys] : candidateKeys, doc = (await optionsDocumentForKeys(view, keys)) ?? await view.json<OptionsDocument>([OPTIONS_KEY]);
  if (!isRecord(doc) || doc.schema !== "v213-options-v2" || !isRecord(doc.options) || !isValidUtcIsoInstant(doc.generated_at)) return { status: "DOCUMENT_INVALID_OR_UNREADABLE", period };
  const docGeneratedAt = String(doc.generated_at), docTime = Date.parse(docGeneratedAt);
  if (docTime - now > 300_000) return { status: "DOCUMENT_INVALID_OR_UNREADABLE", docGeneratedAt, period }; if (now - docTime > maxAgeMs) return { status: "DOCUMENT_STALE", docGeneratedAt, period };
  let source = doc.options, matchedKey = keys.find(k => hasOwn(source, k));
  if (matchedKey === undefined && typeof view.hasSealedObject === "function") for (const sk of OPTIONS_SHARD_KEYS.slice(1)) {
    if (!view.hasSealedObject(sk)) continue; const sh = (await optionsDocumentForKeys(view, keys, sk)) ?? await view.json<OptionsDocument>([sk]);
    if (!isRecord(sh) || sh.schema !== "v213-options-v2" || !isRecord(sh.options) || sh.generated_at !== doc.generated_at) continue;
    const hit = keys.find(k => hasOwn(sh.options!, k)); if (hit !== undefined) { matchedKey = hit; source = sh.options; break; }
  }
  if (matchedKey === undefined) return { status: "TICKER_NOT_IN_SNAPSHOT", docGeneratedAt, period };
  const cycles = source[matchedKey]; if (!isRecord(cycles)) return { status: "DOCUMENT_INVALID_OR_UNREADABLE", docGeneratedAt, period };
  if (!hasOwn(cycles, period)) return { status: "PERIOD_UNAVAILABLE", ticker: matchedKey, docGeneratedAt, period };
  const entry = cycles[period] as Record<string, unknown> | undefined;
  if (isRecord(entry) && typeof entry.unavailable === "string") {
    const cand = entry.strategy_reasons, validReasons = isRecord(cand) && Object.keys(cand).length === 3 && (["cc", "csp", "collar"] as const).every(n => hasOwn(cand, n) && typeof cand[n] === "string" && strRange(cand[n].trim(), 180));
    return { status: "PERIOD_UNAVAILABLE", unavailable: entry.unavailable.slice(0, 200), ...(validReasons ? { strategyReasons: cand as { cc: string; csp: string; collar: string } } : {}), ticker: matchedKey, docGeneratedAt, period };
  }
  if (!isRecord(entry)) return { status: "QUOTE_INVALID_OR_STALE", ticker: matchedKey, docGeneratedAt, period };
  const cycle = validateCoveredCallCycle(entry, now, docGeneratedAt, period, { allowPreviousSession: true, sharedHistory: cycles._hv, maxAgeMs });
  if (!cycle || cycle.ticker !== matchedKey) return { status: "QUOTE_INVALID_OR_STALE", ticker: matchedKey, docGeneratedAt, period };
  if (!admitPublicOption(cycle, now).ok) return { status: "RIGHTS_NOT_ADMITTED", ticker: matchedKey, docGeneratedAt, period };
  return optionMarketIsCoherent(cycle) ? { status: "FOUND", quote: cycle, ticker: matchedKey, docGeneratedAt, period } : { status: "QUOTE_INVALID_OR_STALE", ticker: matchedKey, docGeneratedAt, period };
}
export async function loadOptionObservation(view: PublicSnapshotView, ticker: string | readonly string[], period: "weekly" | "monthly", now = Date.now()): Promise<OptionObservation> {
  const d = await loadDetailedOptionObservation(view, ticker, period, now); return d.status === "FOUND" ? { quote: d.quote } : d.status === "PERIOD_UNAVAILABLE" && d.unavailable ? { unavailable: d.unavailable } : d.status === "RIGHTS_NOT_ADMITTED" ? { unavailable: OPTION_RIGHTS_NOT_ADMITTED_ZH } : null;
}