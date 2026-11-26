/** Delayed public quotes and listed-option observations for the watch universe
 * (scripts/build_market_quotes_options.py), sealed as lazy objects `v213:quotes:v1` and `v213:options:v2`.
 * Observation only: never an order. Documents older than MAX_AGE_MS are ignored (the caller shows unavailable). */
import type { PublicSnapshotView } from "./public-snapshot";
import { MARKET_SUFFIX_SCHEMES, type GlobalIdentityRecord } from "./global-identity";
import { validateCoveredCallCycle, isValidUtcIsoInstant, type CoveredCallCycle } from "./covered-call";
import { admitPublicOption, OPTION_RIGHTS_NOT_ADMITTED_ZH } from "./public-options-admission";
import { withheldOptionCycles } from "./alpha-vantage-viewer";
import { parseObjectMember, sealedHeader } from "./sealed-slice";
import { OPTIONS_MAX_AGE_DEFAULT_MS } from "./options-max-age";

export const QUOTES_KEY = "v213:quotes:v1";
export const OPTIONS_KEY = "v213:options:v2";
/** V3.4.3 option shards: the publisher splits the options document into at most three sealed bodies of <= 100 KB, all of schema
 * v213-options-v2 with the same generated_at. OPTIONS_KEY (shard 0) always exists when options exist; a seal without the other two
 * keys (every older seal) is read exactly as before. */
export const OPTIONS_SHARD_KEYS = [OPTIONS_KEY, "v213:options:v2:s1", "v213:options:v2:s2"] as const;

export interface DelayedQuote {
  symbol: string; price: number; previous_close: number | null; change_pct: number | null; currency: string | null;
  /** Provider observation clock only; null when absent or a legacy ingestion-clock collision. */
  asof: string | null;
  /** Acquisition clock, independent of observation freshness; null when not recorded. */
  fetched_at: string | null;
  source: string; source_url: string;
}

function fresh(generated: unknown, now: number): boolean {
  const time = typeof generated === "string" ? Date.parse(generated) : NaN;
  return Number.isFinite(time) && now - time <= OPTIONS_MAX_AGE_DEFAULT_MS && time - now <= 300_000;
}

/** The Yahoo Finance symbol for a listing in the identity directory. */
export function observationSymbol(record: Pick<GlobalIdentityRecord, "symbol" | "market" | "venue">): string {
  const base = record.symbol.replace(/ /g, "-");
  if (record.market === "SWEDEN") return `${base}.ST`;
  if (record.market === "TAIWAN") return `${base}.${record.venue.toUpperCase() === "TPEX" ? "TWO" : "TW"}`;
  if (record.market === "JAPAN") return `${base}.T`;
  if (record.market === "UK") return `${base.replace(/\./g, "-")}.L`;
  if (record.market === "KOREA") return `${base}.${record.venue.toUpperCase() === "KOSDAQ" ? "KQ" : "KS"}`;
  const europe: Record<string, string> = { "EURONEXT PARIS": "PA", "EURONEXT AMSTERDAM": "AS", "EURONEXT BRUSSELS": "BR", "BORSA ITALIANA": "MI" };
  if (record.market === "EUROPE" && europe[record.venue.toUpperCase()]) return `${base}.${europe[record.venue.toUpperCase()]}`;
  return base;
}

function quoteClock(value: unknown): string | null {
  return typeof value === "string" && Number.isFinite(Date.parse(value)) ? value : null;
}

/** Legacy producers wrote generated_at into asof. Equivalent ISO spellings are the same ingestion instant. */
function observationClock(asof: unknown, generated: unknown): string | null {
  const clock = quoteClock(asof);
  return clock !== null && Date.parse(clock) !== Date.parse(String(generated)) ? clock : null;
}

export async function loadDelayedQuote(view: PublicSnapshotView, symbol: string, now = Date.now()): Promise<DelayedQuote | null> {
  if (view.integrity !== "sealed") return null;
  const doc = await view.json<{ schema?: unknown; generated_at?: unknown; quotes?: Record<string, DelayedQuote> }>([QUOTES_KEY]);
  if (!doc || doc.schema !== "v213-quotes-v1" || !fresh(doc.generated_at, now) || !doc.quotes || typeof doc.quotes !== "object") return null;
  const quote = Object.hasOwn(doc.quotes, symbol) ? doc.quotes[symbol] : undefined;
  if (!quote || typeof quote.price !== "number" || !Number.isFinite(quote.price) || quote.price <= 0
    || typeof quote.source_url !== "string" || !quote.source_url.startsWith("https://")) return null;
  const asof = observationClock(quote.asof, doc.generated_at);
  return { ...quote, asof, fetched_at: quoteClock(quote.fetched_at) ?? (asof === null ? quoteClock(quote.asof) : null) };
}

export const priceShardKey = (market: string) => `v213:prices:v1:${market}`;
const PRICE_MAX_AGE_MS = 4 * 86400_000;  // Friday's close is still the latest on Monday morning
export const PRICE_SOURCE_LABEL: Record<string, string> = {
  "nasdaq-us-screener": "Nasdaq 股票篩選器（延遲）", "twse-day-all": "臺灣證交所每日收盤", "tpex-daily-close": "櫃買中心每日收盤",
  "nasdaq-stockholm-main": "Nasdaq Nordic 斯德哥爾摩（延遲）", "nasdaq-stockholm-first-north": "Nasdaq Nordic First North（延遲）",
  "euronext-equities": "Euronext 收盤", "yahoo-daily-close": "Yahoo Finance 日收盤（非官方）",
  "lse-main-market": "倫敦證交所主板（延遲）", "lse-aim": "倫敦證交所 AIM（延遲）",
};

/** The delayed daily price of any listed identity from its market's sealed price shard (scripts/build_price_shards.py,
 * official bulk feeds); null when the shard is missing, stale or has no row. change_pct is a fraction like v1 quotes. */
export async function loadListingPrice(view: PublicSnapshotView, record: Pick<GlobalIdentityRecord, "symbol" | "market" | "venue">,
  now = Date.now()): Promise<DelayedQuote | null> {
  if (view.integrity !== "sealed") return null;
  const doc = await view.json<{ schema?: unknown; market?: unknown; generated_at?: unknown; sources?: unknown; rows?: Record<string, unknown> }>([priceShardKey(record.market)]);
  if (!doc || doc.schema !== "v213-price-shard-v1" || doc.market !== record.market || !Array.isArray(doc.sources)
    || !doc.rows || typeof doc.rows !== "object") return null;
  const generated = typeof doc.generated_at === "string" ? Date.parse(doc.generated_at) : NaN;
  if (!Number.isFinite(generated) || now - generated > PRICE_MAX_AGE_MS || generated - now > 300_000) return null;
  const key = record.market === "EUROPE" ? `${record.venue.toUpperCase()}|${record.symbol}` : record.symbol;
  const row = Object.hasOwn(doc.rows, key) ? doc.rows[key] : undefined;
  if (!Array.isArray(row) || row.length !== 5) return null;
  const [price, changePct, asof, currency, sourceIndex] = row;
  const source = Number.isInteger(sourceIndex) ? (doc.sources as { id?: unknown; url?: unknown; retrieved_at?: unknown }[])[sourceIndex as number] : undefined;
  if (typeof price !== "number" || !Number.isFinite(price) || price <= 0 || !(changePct === null || (typeof changePct === "number" && Number.isFinite(changePct)))
    || !(asof === null || (typeof asof === "string" && /^\d{4}-\d{2}-\d{2}$/.test(asof))) || typeof currency !== "string" || currency.length > 8
    || !source || typeof source.url !== "string" || !source.url.startsWith("https://") || typeof source.id !== "string") return null;
  return { symbol: record.symbol, price, previous_close: null, change_pct: changePct === null ? null : (changePct as number) / 100, currency,
    asof: observationClock(asof, doc.generated_at), fetched_at: quoteClock(source.retrieved_at) ?? quoteClock(doc.generated_at),
    source: PRICE_SOURCE_LABEL[source.id] ?? source.id, source_url: source.url };
}

/** The options keys to try for a typed or looked-up ticker, in order (scripts/build_market_quotes_options.py keys US
 * listings by their Yahoo symbol and Stockholm listings with the .ST suffix). Share-class separators become "-". A bare
 * ticker prefers the US listing and falls back to Stockholm (AZN -> AZN then AZN.ST; VOLV B -> VOLV-B then VOLV-B.ST;
 * SIVE also matches the older unsuffixed key); an explicit .ST never falls back to another market. */
export function optionTickerKeys(raw: string): string[] {
  const upper = raw.trim().toUpperCase();
  const base = upper.replace(/\.ST$/, "").replace(/[\s./]+/g, "-");
  return upper.endsWith(".ST") ? [`${base}.ST`] : [base, `${base}.ST`];
}

/** Preserve the caller's exact Stockholm target, including the legacy unsuffixed SEK key. No identity-query grammar. */
export function optionStockholmQuery(matchedKey: string, currency: string): string {
  return matchedKey.endsWith(".ST") ? matchedKey : (currency === "SEK" ? `${matchedKey}.ST` : "");
}

/** Positive incoherence only: unknown suffixes have no market evidence. The format contract defines only USD/SEK. */
function optionMarketIsCoherent(cycle: CoveredCallCycle): boolean {
  const dot = cycle.ticker.lastIndexOf(".");
  const stockholmMarket = MARKET_SUFFIX_SCHEMES[".ST"]?.market;
  const market = dot >= 0
    ? MARKET_SUFFIX_SCHEMES[cycle.ticker.slice(dot)]?.market
    : (optionStockholmQuery(cycle.ticker, cycle.currency) ? stockholmMarket : "US");
  if (!market || market === "UNKNOWN") return true;
  // Contract jurisdictions use ISO alpha-2 codes, not identity-catalog market names.
  const contract = market === "US" ? { currency: "USD", jurisdictions: ["US"] }
    : market === stockholmMarket ? { currency: "SEK", jurisdictions: ["SE"] } : undefined;
  if (!contract) return true; // Other markets have no contract-defined currency/jurisdiction vocabulary here.
  return cycle.currency === contract.currency
    && (cycle.jurisdiction === undefined || contract.jurisdictions.includes(cycle.jurisdiction));
}

/** A covered-call cycle (validated by the caller), an explicit unavailability reason, or null. */
export type OptionObservation = { quote: unknown } | { unavailable: string } | null;

export type OptionDiagnosticStatus =
  | "SNAPSHOT_UNAVAILABLE"
  | "DOCUMENT_ABSENT"
  | "DOCUMENT_INVALID_OR_UNREADABLE"
  | "DOCUMENT_STALE"
  | "TICKER_NOT_IN_SNAPSHOT"
  | "PERIOD_UNAVAILABLE"
  | "QUOTE_INVALID_OR_STALE"
  | "RIGHTS_NOT_ADMITTED"
  | "FOUND";

export interface DetailedOptionObservation {
  status: OptionDiagnosticStatus;
  quote?: CoveredCallCycle;
  unavailable?: string;
  strategyReasons?: { cc: string; csp: string; collar: string };
  docGeneratedAt?: string;
  ticker?: string;
  period?: "weekly" | "monthly";
}

type OptionsDocument = { schema?: unknown; generated_at?: unknown; options?: Record<string, Record<string, unknown>> };

/** The options document reduced to the candidate underlying's own DEPTH-1 entry, read from the verified text without parsing the other tickers
 * (the full document is 1-2 MB; one question needs one entry; the member index of sealed-slice.ts is built once per isolate and digest). `undefined` = not decidable this way: the caller runs the unchanged
 * full-parse path, which stays the authority for every invalid, unusual or ambiguous shape. A non-owner view withholds an Alpha Vantage
 * derived underlying exactly as its json() does (alpha-vantage-viewer.ts). */
async function optionsDocumentForKeys(view: PublicSnapshotView, keys: readonly string[], storeKey: string = OPTIONS_KEY): Promise<OptionsDocument | undefined> {
  try {
    const text = await view.text([storeKey]);
    if (text === null) return undefined;
    const header = sealedHeader(text, "v213-options-v2", "options");
    if (header === undefined) return undefined;
    const sealedSha256 = typeof view.sealedDigest === "function" ? view.sealedDigest(storeKey)?.sha256 : undefined;
    const options: Record<string, Record<string, unknown>> = {};
    for (const key of keys) {
      const member = parseObjectMember(text, header, key, sealedSha256);
      if (member === undefined) return undefined;
      if (member === null) continue;
      options[key] = (typeof view.withheldOptionKey === "function" && await view.withheldOptionKey(key) ? withheldOptionCycles(member) : member) as Record<string, unknown>;
      break;  // the first candidate key that exists wins, as keys.find() does below
    }
    return { schema: "v213-options-v2", generated_at: header.generated_at, options };
  } catch {
    return undefined;
  }
}

/** Detailed sealed observation for underlying candidate keys and cycle with typed diagnostic status. */
export async function loadDetailedOptionObservation(
  view: PublicSnapshotView,
  candidateKeys: string | readonly string[],
  period: "weekly" | "monthly",
  now = Date.now(),
  maxAgeMs: number = OPTIONS_MAX_AGE_DEFAULT_MS,
): Promise<DetailedOptionObservation> {
  if (view.integrity !== "sealed") {
    return { status: "SNAPSHOT_UNAVAILABLE", period };
  }
  if (typeof view.hasSealedObject === "function" && !view.hasSealedObject(OPTIONS_KEY)) {
    return { status: "DOCUMENT_ABSENT", period };
  }
  const wanted = typeof candidateKeys === "string" ? [candidateKeys] : candidateKeys;
  const doc = (await optionsDocumentForKeys(view, wanted)) ?? await view.json<OptionsDocument>([OPTIONS_KEY]);
  if (!doc || typeof doc !== "object" || doc.schema !== "v213-options-v2" || !doc.options || typeof doc.options !== "object" || Array.isArray(doc.options)) {
    return { status: "DOCUMENT_INVALID_OR_UNREADABLE", period };
  }
  // The document instant must be a real UTC instant before any age judgement: an unparseable generated_at is an invalid
  // document, not a measured stale age (which would otherwise print "produced at not-a-time, over 6h").
  if (!isValidUtcIsoInstant(doc.generated_at)) {
    return { status: "DOCUMENT_INVALID_OR_UNREADABLE", period };
  }
  const docGeneratedAt = String(doc.generated_at);
  const docTime = Date.parse(docGeneratedAt);  // finite: isValidUtcIsoInstant already accepted it
  // Distinguish a future-invalid document from a measured past-age staleness. A document more than the <=5min clock
  // tolerance in the future is invalid (not "produced at <future>, over the 6h limit"); only a genuinely too-old
  // document is stale. The exact 5min tolerance and 6h maximum are unchanged (amendment-02 / I3).
  if (docTime - now > 300_000) {
    return { status: "DOCUMENT_INVALID_OR_UNREADABLE", docGeneratedAt, period };
  }
  if (now - docTime > maxAgeMs) {
    return { status: "DOCUMENT_STALE", docGeneratedAt, period };
  }
  const keys = typeof candidateKeys === "string" ? [candidateKeys] : candidateKeys;
  let source: NonNullable<OptionsDocument["options"]> = doc.options;
  let matchedKey = keys.find(k => Object.hasOwn(source, k));
  if (matchedKey === undefined && typeof view.hasSealedObject === "function") {
    // Option shards (V3.4.3): only when the seal lists them; an older single-key seal never reaches this loop.
    for (const shardKey of OPTIONS_SHARD_KEYS.slice(1)) {
      if (!view.hasSealedObject(shardKey)) continue;
      const shard = (await optionsDocumentForKeys(view, wanted, shardKey)) ?? await view.json<OptionsDocument>([shardKey]);
      if (!shard || typeof shard !== "object" || shard.schema !== "v213-options-v2" || !shard.options || typeof shard.options !== "object"
        || Array.isArray(shard.options) || shard.generated_at !== doc.generated_at) continue;
      const hit = keys.find(k => Object.hasOwn(shard.options!, k));
      if (hit !== undefined) { matchedKey = hit; source = shard.options; break; }
    }
  }
  if (matchedKey === undefined) {
    return { status: "TICKER_NOT_IN_SNAPSHOT", docGeneratedAt, period };
  }
  const cycles = source[matchedKey];
  if (!cycles || typeof cycles !== "object" || Array.isArray(cycles)) {
    // A present ticker whose value is not a cycle record is a corrupt document, not a missing period.
    return { status: "DOCUMENT_INVALID_OR_UNREADABLE", docGeneratedAt, period };
  }
  if (!Object.hasOwn(cycles, period)) {
    return { status: "PERIOD_UNAVAILABLE", ticker: matchedKey, docGeneratedAt, period };
  }
  const entry = cycles[period] as Record<string, unknown> | undefined;
  if (entry && typeof entry === "object" && !Array.isArray(entry) && typeof entry.unavailable === "string") {
    const candidate = entry.strategy_reasons;
    const names = ["cc", "csp", "collar"] as const;
    const validReasons = candidate && typeof candidate === "object" && !Array.isArray(candidate)
      && Object.keys(candidate).length === 3 && names.every(name =>
        Object.hasOwn(candidate, name) && typeof (candidate as Record<string, unknown>)[name] === "string"
        && (candidate as Record<string, string>)[name]!.trim().length > 0
        && (candidate as Record<string, string>)[name]!.length <= 180);
    return { status: "PERIOD_UNAVAILABLE", unavailable: entry.unavailable.slice(0, 200),
      ...(validReasons ? { strategyReasons: candidate as { cc: string; csp: string; collar: string } } : {}),
      ticker: matchedKey, docGeneratedAt, period };
  }
  if (!entry || typeof entry !== "object" || Array.isArray(entry)) {
    // The period key is present but its value is malformed: distinct from a producer-declared unavailable/missing period.
    return { status: "QUOTE_INVALID_OR_STALE", ticker: matchedKey, docGeneratedAt, period };
  }
  // The only caller that opts into the previous-session carry-forward basis (its own age, session and expiry rules live in the
  // validator); the coverage page and every format-only caller keep refusing it.
  const cycle = validateCoveredCallCycle(entry, now, docGeneratedAt, period,
    { allowPreviousSession: true, sharedHistory: cycles._hv, maxAgeMs });
  // OPTIONBIND1: the cycle must belong to the key it was selected under (exact string equality; no trim, case folding or alias
  // repair). A foreign cycle under this key is an invalid row, decided before rights admission, with no fallback to another key.
  if (!cycle || cycle.ticker !== matchedKey) {
    return { status: "QUOTE_INVALID_OR_STALE", ticker: matchedKey, docGeneratedAt, period };
  }
  // Format-valid is NOT public-admitted: the trusted catalog (public-options-admission.ts) decides, after the safe structural read and
  // before any quote is returned or rendered. A rights label, source text or sealed-document membership never admits a row.
  if (!admitPublicOption(cycle, now).ok) {
    return { status: "RIGHTS_NOT_ADMITTED", ticker: matchedKey, docGeneratedAt, period };
  }
  // O3: rights denial keeps precedence over the new market/currency/jurisdiction check.
  if (!optionMarketIsCoherent(cycle)) {
    return { status: "QUOTE_INVALID_OR_STALE", ticker: matchedKey, docGeneratedAt, period };
  }
  return { status: "FOUND", quote: cycle, ticker: matchedKey, docGeneratedAt, period };
}

/** The sealed observation for one underlying and cycle (the first of the given keys that exists): a quote, an explicit
 * unavailability reason, or null. */
export async function loadOptionObservation(view: PublicSnapshotView, ticker: string | readonly string[], period: "weekly" | "monthly", now = Date.now()): Promise<OptionObservation> {
  const detailed = await loadDetailedOptionObservation(view, ticker, period, now);
  if (detailed.status === "FOUND") return { quote: detailed.quote };
  if (detailed.status === "PERIOD_UNAVAILABLE" && detailed.unavailable) return { unavailable: detailed.unavailable };
  if (detailed.status === "RIGHTS_NOT_ADMITTED") return { unavailable: OPTION_RIGHTS_NOT_ADMITTED_ZH };
  return null;
}
