import type { PublicSnapshotView } from "./public-snapshot";
import { type GlobalIdentityCatalog, type GlobalIdentityRecord, type SupportedMarket, normalizeCompanyName, parseIdentityRequest } from "./global-identity";
import { HEX64_RE, isClockFresh, isRecord, isUtcIso, strRange } from "./shared-kit";
const SCHEMA = "v213-identity-shard-v2", NAME_BUCKETS = 16, TOKEN_BUCKETS = 8, MAX_AGE_MS = 8 * 86400_000, FUTURE_SKEW_MS = 300_000, LEADING_TOKEN_MIN_LETTERS = 4, LEADING_TOKEN_CANDIDATES_MAX = 5, SYMBOL = /^[A-Z0-9][A-Z0-9 .\-]{0,14}$/;
const MARKETS = new Set<SupportedMarket>(["US", "UK", "SWEDEN", "EUROPE", "JAPAN", "KOREA", "CHINA_SHANGHAI", "CHINA_SHENZHEN", "CHINA_BEIJING", "HK", "TAIWAN", "UNKNOWN"]);
const CLASSES = new Set(["COMMON_STOCK", "ETF", "PREFERRED_STOCK", "WARRANT", "UNIT", "RIGHTS", "ADR", "REVIEW_REQUIRED"]), ZH_SOURCES = new Set(["TWSE", "TPEX", "OFFICIAL", "ZHWIKI", "WIKIDATA_LABEL"]);
interface ShardFeed { readonly id: string; readonly url: string; readonly retrieved_at: string; readonly sha256: string }
interface SymbolShard { readonly generated_at: string; readonly feeds: readonly ShardFeed[]; readonly rows: readonly GlobalIdentityRecord[] }
interface TokenRef { readonly name: string; readonly symbolBucket: string; readonly symbol: string; readonly venue: string }
export const identitySymbolKey = (b: string) => `v213:identity:v2:sym:${b}`, identityNameKey = (b: number) => `v213:identity:v2:name:${b}`, identityTokenKey = (b: number) => `v213:identity:v2:tok:${b}`;
const fnv1a = (text: string) => { let h = 0x811c9dc5; for (let i = 0; i < text.length; i++) h = Math.imul(h ^ text.charCodeAt(i), 0x01000193) >>> 0; return h; };
export const identityNameBucket = (normalized: string) => fnv1a(normalized) % NAME_BUCKETS, identityTokenBucket = (word: string) => fnv1a(word) % TOKEN_BUCKETS;
export const nameTokens = (name: string) => name.normalize("NFKC").toLowerCase().split(/[^\p{L}\p{N}]+/u).filter(Boolean);
export const identitySymbolBucket = (symbol: string) => { const c = symbol.charAt(0).toUpperCase(); return /^[A-Z0-9]$/.test(c) ? c : "_"; };
export function leadingTokenQuery(input: string): { words: string[]; name: string } | null {
  const folded = input.normalize("NFKC").toLowerCase();
  if (/[^\p{Script=Latin}\p{Script=Common}\p{Script=Inherited}]/u.test(folded) || (folded.match(/\p{Script=Latin}/gu) ?? []).length < LEADING_TOKEN_MIN_LETTERS) return null;
  const words = nameTokens(folded); return words.length ? { words, name: words.join(" ") } : null;
}
const validShard = (raw: unknown, kind: string, bucket: string, maxRows = Infinity): Record<string, unknown> | null =>
  isRecord(raw) && raw.schema === SCHEMA && raw.kind === kind && raw.bucket === bucket && isUtcIso(raw.generated_at) && isClockFresh(raw.generated_at, Date.now(), MAX_AGE_MS, FUTURE_SKEW_MS) && Array.isArray(raw.rows) && raw.rows.length <= maxRows ? raw : null;
const parseFeeds = (raw: unknown): ShardFeed[] | null => {
  if (!Array.isArray(raw) || !raw.length || raw.length > 16) return null; const feeds: ShardFeed[] = [];
  for (const f of raw) { if (!isRecord(f) || !strRange(f.id, 64) || !strRange(f.url, 300) || !f.url.startsWith("https://") || !strRange(f.retrieved_at, 30) || !strRange(f.sha256, 64) || !HEX64_RE.test(f.sha256)) return null; feeds.push({ id: f.id, url: f.url, retrieved_at: f.retrieved_at, sha256: f.sha256 }); }
  return feeds;
};
function parseSymbolShard(raw: unknown, bucket: string): SymbolShard | null {
  const sh = validShard(raw, "symbol", bucket, 50_000), feeds = sh ? parseFeeds(sh.feeds) : null; if (!sh || !feeds) return null; const rows: GlobalIdentityRecord[] = [];
  for (const r of sh.rows as unknown[]) {
    if (!Array.isArray(r) || (r.length !== 9 && r.length !== 10)) return null; const [symbol, venue, market, country, name, nativeName, cls, currency, fi, zh] = r;
    const zhOk = zh === undefined || zh === null || (Array.isArray(zh) && zh.length === 2 && strRange(zh[0], 40) && ZH_SOURCES.has(String(zh[1])));
    if (!zhOk || !strRange(symbol, 15) || !SYMBOL.test(symbol) || identitySymbolBucket(symbol) !== bucket || !strRange(venue, 40) || !MARKETS.has(market as SupportedMarket)
      || !strRange(country, 40) || !strRange(name, 300) || !(nativeName === null || strRange(nativeName, 100)) || !CLASSES.has(String(cls)) || !strRange(currency, 8) || !Number.isInteger(fi) || (fi as number) < 0 || (fi as number) >= feeds.length) return null;
    const feed = feeds[fi as number]!; rows.push({ symbol, native_symbol: symbol, venue, market: market as SupportedMarket, country, security_name: name, native_name: nativeName as string | null, security_class: String(cls), currency, source_feed: feed.id, source_url: feed.url, name_zh: Array.isArray(zh) ? String(zh[0]) : null, name_zh_source: Array.isArray(zh) ? String(zh[1]) : null });
  }
  return { generated_at: sh.generated_at as string, feeds, rows };
}
const parseNameShard = (raw: unknown, bucket: number): [string, string, string, string][] | null => { const sh = validShard(raw, "name", String(bucket)); return sh && (sh.rows as unknown[]).every(r => Array.isArray(r) && r.length === 4 && r.every(i => strRange(i, 300))) ? sh.rows as [string, string, string, string][] : null; };
const parseTokenShard = (raw: unknown, bucket: number): TokenRef[] | null => {
  const sh = validShard(raw, "token", String(bucket), 50_000); if (!sh) return null; const rows: TokenRef[] = [];
  for (const r of sh.rows as unknown[]) { if (!Array.isArray(r) || r.length !== 4) return null; const [name, sb, symbol, venue] = r; if (!strRange(name, 300) || !strRange(symbol, 15) || !SYMBOL.test(symbol) || sb !== identitySymbolBucket(symbol) || !strRange(venue, 40)) return null; rows.push({ name, symbolBucket: sb as string, symbol, venue }); }
  return rows;
};
const cmp = (a: string, b: string) => (a < b ? -1 : a > b ? 1 : 0), leadsWithWords = (rec: GlobalIdentityRecord, q: { name: string }) => [rec.security_name, rec.native_name ?? ""].some(v => { const n = nameTokens(v).join(" "); return n === q.name || n.startsWith(`${q.name} `); });
const spellings = (sym: string) => sym.includes(" ") ? [sym, sym.replace(/ /g, "-"), sym.replace(/ /g, ".")] : [sym];
async function leadingTokenRefs(view: PublicSnapshotView, q: { words: string[]; name: string }): Promise<{ total: number; refs: TokenRef[] } | null> {
  const bucket = identityTokenBucket(q.words[0]!), rows = parseTokenShard(await view.json<unknown>([identityTokenKey(bucket)]), bucket); if (!rows) return null;
  const matches = new Map<string, TokenRef>(); for (const r of rows) if ((r.name === q.name || r.name.startsWith(`${q.name} `)) && !matches.has(`${r.venue}:${r.symbol}`)) matches.set(`${r.venue}:${r.symbol}`, r);
  const refs = [...matches.values()].sort((a, b) => cmp(a.name, b.name) || cmp(a.venue, b.venue) || cmp(a.symbol, b.symbol)); return { total: refs.length, refs: refs.slice(0, LEADING_TOKEN_CANDIDATES_MAX) };
}
export async function loadIdentityCatalogForQuery(view: PublicSnapshotView, rawQuery: string, options: { readonly leadingToken?: boolean } = {}): Promise<GlobalIdentityCatalog | null> {
  if (view.integrity !== "sealed") return null; const { parsed } = parseIdentityRequest(rawQuery); if (!parsed) return null;
  const shards = new Map<string, SymbolShard | null>(), selected = new Map<string, GlobalIdentityRecord[]>(), visited = new Set<GlobalIdentityRecord>();
  const shardFor = async (b: string): Promise<SymbolShard | null> => { if (!shards.has(b)) shards.set(b, parseSymbolShard(await view.json<unknown>([identitySymbolKey(b)]), b)); return shards.get(b)!; };
  let generatedAt: string | null = null, feedDigest: string | null = null, leading: { total: number } | null = null;
  const take = (sh: SymbolShard, match: (r: GlobalIdentityRecord) => boolean) => { generatedAt ??= sh.generated_at; feedDigest ??= sh.feeds[0]!.sha256; for (const r of sh.rows) { if (!match(r) || visited.has(r)) continue; visited.add(r); (selected.get(`${r.venue}:${r.symbol}`) ?? selected.set(`${r.venue}:${r.symbol}`, []).get(`${r.venue}:${r.symbol}`)!).push(r); } };
  const body = (parsed.suffixHint ? parsed.suffixHint.symbolBody : parsed.cleanInput).toUpperCase();
  if (!parsed.isCompanyPrefix && SYMBOL.test(body)) { const sh = await shardFor(identitySymbolBucket(body)); if (!sh) return null; take(sh, r => spellings(r.symbol).includes(body)); }
  if (!parsed.isTickerPrefix && !parsed.suffixHint) {
    const norm = normalizeCompanyName(parsed.cleanInput), names = parseNameShard(await view.json<unknown>([identityNameKey(identityNameBucket(norm))]), identityNameBucket(norm)) ?? [];
    for (const [name, sb, sym, ven] of names) if (name === norm) { const sh = await shardFor(sb); if (sh) take(sh, r => r.symbol === sym && r.venue === ven); }
  }
  if (options.leadingToken && selected.size === 0 && !parsed.isTickerPrefix && !parsed.suffixHint) {
    const q = leadingTokenQuery(parsed.cleanInput), found = q ? await leadingTokenRefs(view, q) : null;
    if (q && found && found.refs.length > 0) {
      const listings: [SymbolShard, TokenRef][] = [];
      for (const ref of found.refs) { const sh = await shardFor(ref.symbolBucket), own = sh?.rows.filter(r => r.symbol === ref.symbol && r.venue === ref.venue) ?? []; if (!sh || !own.length || !own.some(r => leadsWithWords(r, q))) { listings.length = 0; break; } listings.push([sh, ref]); }
      if (listings.length === found.refs.length) { for (const [sh, ref] of listings) take(sh, r => r.symbol === ref.symbol && r.venue === ref.venue); leading = { total: found.total }; }
    }
  }
  if (parsed.isNumericTicker && !parsed.suffixHint && [...selected.values()].some(g => g.some(r => r.market === "TAIWAN"))) for (const [k, g] of selected) if (!g.some(r => r.market === "TAIWAN")) selected.delete(k);
  if (generatedAt === null) { const probe = await shardFor("A"); if (!probe) return null; generatedAt = probe.generated_at; feedDigest = probe.feeds[0]!.sha256; }
  const records = [...selected.values()].flat(), bySymbol: Record<string, number[]> = Object.create(null), byName: Record<string, number[]> = Object.create(null), byVenue: Record<string, number> = Object.create(null);
  records.forEach((r, i) => { byVenue[`${r.venue}:${r.symbol}`] ??= i; for (const s of spellings(r.symbol)) (bySymbol[s] ??= []).push(i); for (const n of new Set([r.security_name, r.native_name ?? ""].map(normalizeCompanyName).filter(Boolean))) (byName[n] ??= []).push(i); });
  if (leading) byName[normalizeCompanyName(parsed.cleanInput)] = records.map((_, i) => i);
  const official = new Set(Object.keys(byName)); records.forEach((r, i) => { const n = normalizeCompanyName(r.name_zh ?? ""); if (n && !official.has(n) && r.security_class !== "ADR") (byName[n] ??= []).push(i); });
  return { schema_version: 1, contract_id: "v213-global-identity-v1", generated_at: generatedAt, collection_receipts_sha256: feedDigest!, records_count: records.length, records, indexes: { by_venue_and_symbol: byVenue, by_symbol: bySymbol, by_name: byName }, ...(leading ? { leading_token: leading } : {}) };
}