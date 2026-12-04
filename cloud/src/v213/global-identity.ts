import { parseResearchProductRequest } from "./research-product-request";
import { hasOwn } from "./shared-kit";
export type SupportedMarket = "US" | "UK" | "SWEDEN" | "EUROPE" | "JAPAN" | "KOREA" | "CHINA_SHANGHAI" | "CHINA_SHENZHEN" | "CHINA_BEIJING" | "HK" | "TAIWAN" | "UNKNOWN";
export interface GlobalIdentityRecord { venue: string; market: SupportedMarket; country: string; symbol: string; native_symbol: string; security_name: string; native_name?: string | null; name_zh?: string | null; name_zh_source?: string | null; security_class: string; currency: string; source_feed: string; source_url: string }
export interface GlobalIdentityCatalog { schema_version: 1; contract_id: "v213-global-identity-v1"; generated_at: string; collection_receipts_sha256: string; records_count: number; indexed_symbols_count?: number; indexed_names_count?: number; conflicts_count?: number; records: GlobalIdentityRecord[]; indexes: { by_venue_and_symbol: Record<string, number>; by_symbol: Record<string, number[]>; by_name: Record<string, number[]> }; conflicts?: Record<string, unknown[]>; leading_token?: { total: number } }
export type GlobalIdentityResolution = { status: "RESOLVED"; record: GlobalIdentityRecord; candidateCount: 1; query: string } | { status: "NEEDS_MARKET_SELECTION"; query: string; candidates: GlobalIdentityRecord[] } | { status: "UNAVAILABLE"; query: string; reason: string; attemptedMarket?: SupportedMarket } | { status: "INVALID_REQUEST"; query: string; reason: string };
export interface SuffixVenueScheme { market: SupportedMarket; country: string; exchangeName: string; canonicalVenues: ReadonlySet<string> }
export interface ParsedIdentityRequest { cleanInput: string; isExplicitPrefix: boolean; isCompanyQuery: boolean; isTickerPrefix: boolean; isCompanyPrefix: boolean; suffixHint?: { rawSuffix: string; scheme: SuffixVenueScheme; symbolBody: string }; isBareTickerCandidate: boolean; isNumericTicker: boolean }
const SUFFIX_TABLE: ReadonlyArray<[string, SupportedMarket, string, string, string[]]> = [
  [".TW", "TAIWAN", "Taiwan", "臺灣證券交易所（TWSE）", ["TWSE", "TAIWAN STOCK EXCHANGE", "XTAI"]], [".TWO", "TAIWAN", "Taiwan", "證券櫃檯買賣中心（TPEx）", ["TPEX", "TAIPEI EXCHANGE", "ROCO", "OTC"]],
  [".T", "JAPAN", "Japan", "東京證券交易所（TSE）", ["TSE", "TOKYO STOCK EXCHANGE", "XTKS"]], [".KS", "KOREA", "Korea", "韓國交易所（KRX/KOSPI）", ["KRX", "KOSPI", "XKRX"]], [".KQ", "KOREA", "Korea", "韓國交易所（KOSDAQ）", ["KOSDAQ", "XKOS"]],
  [".HK", "HK", "Hong Kong", "香港交易所（HKEX）", ["HKEX", "HONG KONG STOCK EXCHANGE", "XHKG", "SEHK"]], [".SS", "CHINA_SHANGHAI", "China", "上海證券交易所（SSE）", ["SSE", "SHANGHAI STOCK EXCHANGE", "XSHG"]],
  [".SH", "CHINA_SHANGHAI", "China", "上海證券交易所（SSE）", ["SSE", "SHANGHAI STOCK EXCHANGE", "XSHG"]], [".SZ", "CHINA_SHENZHEN", "China", "深圳證券交易所（SZSE）", ["SZSE", "SHENZHEN STOCK EXCHANGE", "XSHE"]],
  [".BJ", "CHINA_BEIJING", "China", "北京證券交易所（BSE）", ["BSE", "BEIJING STOCK EXCHANGE", "XBSE"]], [".L", "UK", "United Kingdom", "倫敦證券交易所（LSE）", ["LSE", "LONDON STOCK EXCHANGE", "XLON"]],
  [".ST", "SWEDEN", "Sweden", "斯德哥爾摩證券交易所（Nasdaq Stockholm）", ["NASDAQ STOCKHOLM", "STOCKHOLM STOCK EXCHANGE", "XSTO", "STOCKHOLM"]],
  [".AS", "EUROPE", "Netherlands", "泛歐交易所阿姆斯特丹（Euronext Amsterdam）", ["EURONEXT AMSTERDAM", "AMSTERDAM", "XAMS"]], [".PA", "EUROPE", "France", "泛歐交易所巴黎（Euronext Paris）", ["EURONEXT PARIS", "PARIS", "XPAR"]],
  [".DE", "EUROPE", "Germany", "法蘭克福證券交易所（XETRA）", ["XETRA", "FRANKFURT", "FRANKFURT STOCK EXCHANGE", "XETR", "FRA"]], [".SW", "EUROPE", "Switzerland", "瑞士證券交易所（SIX Swiss Exchange）", ["SIX", "SIX SWISS EXCHANGE", "XSWX"]],
  [".BR", "EUROPE", "Belgium", "泛歐交易所布魯塞爾（Euronext Brussels）", ["EURONEXT BRUSSELS", "BRUSSELS", "XBRU"]], [".MI", "EUROPE", "Italy", "義大利證券交易所（Borsa Italiana）", ["BORSA ITALIANA", "MILAN", "XMIL"]]];
export const MARKET_SUFFIX_SCHEMES: Record<string, SuffixVenueScheme> = Object.fromEntries(SUFFIX_TABLE.map(([suf, market, country, exchangeName, v]) => [suf, { market, country, exchangeName, canonicalVenues: new Set(v) }]));
export const RESERVED_BOT_COMMANDS = new Set(["TOP20", "TOP10", "TOP5", "TOP", "HELP", "STATUS", "HEALTH", "MENU", "OPTIONS", "PORTFOLIO", "RANKING", "SOURCES", "SETTINGS", "早報", "早报", "晚報", "晚报", "最新報告", "今日報告", "今日报告", "盤前報告", "盘前报告", "宏觀", "宏观", "宏觀產業", "宏观产业", "宏觀產業分析", "宏观产业分析", "TOP5產業總覽", "當輪產業分布", "当轮产业分布", "宏觀資料說明", "宏观资料说明", "期權", "期权", "選擇權", "选择权", "期權與個股快查", "期权与个股快查", "最新期權", "最新期权", "期權教學", "期权教学", "期權試算說明", "期权试算说明", "選單", "菜单", "幫助", "帮助", "說明", "说明", "健康", "狀態", "状态", "功能", "功能導覽", "記憶狀態", "记忆状态", "開啟記憶", "开启记忆", "關閉記憶", "关闭记忆", "清除本次對話", "清除本次对话", "清除對話", "清除对话", "刪除我的資料", "删除我的资料", "查看結果", "查看结果"]);
export const AMBIGUOUS_MACRO_TOKENS = new Set(["GDP", "CPI", "PPI", "PMI", "FOMC", "FED", "ECB", "BOJ", "BOE", "IMF", "OECD", "OPEC", "EIA", "IEA", "DXY", "VIX", "USD", "EUR", "CNY", "TWD"]);
const DANGEROUS_KEYS = new Set(["__proto__", "constructor", "prototype", "toString", "valueOf", "hasOwnProperty", "isPrototypeOf"]), IDENTITY_FIELDS = ["native_symbol", "market", "country", "security_name", "native_name", "security_class", "currency", "name_zh", "name_zh_source"] as const;
const CONFLICT_SHOWN_MAX = 5, QUOTED_IDENTITY_SPELLING = /^[A-Za-z0-9][A-Za-z0-9 .-]{0,14}$/, hasConfusable = (text: string) => [...text].some((_, i) => { const c = text.charCodeAt(i); return c >= 0xff01 && c <= 0xff5e; });
export const normalizeCompanyName = (name: string): string => name.trim().toLowerCase().replace(/\s+/g, " ");
export function parseIdentityRequest(text: string): { parsed?: ParsedIdentityRequest; error?: string } {
  if (!text || typeof text !== "string") return { error: "INVALID_EMPTY_REQUEST" };
  const raw = text.trim(); if (!raw) return { error: "INVALID_EMPTY_REQUEST" }; if (raw.length > 100) return { error: "QUERY_TOO_LONG" };
  if (/<[^>]+>|javascript:|https?:\/\//i.test(raw)) return { error: "INVALID_CHARACTERS" }; if (hasConfusable(raw)) return { error: "CONFUSABLE_UNICODE_TICKER_REJECTED" };
  const upper = raw.toUpperCase();
  if (RESERVED_BOT_COMMANDS.has(upper) || RESERVED_BOT_COMMANDS.has(raw) || /^TOP\s*\d*/i.test(raw)) return { error: "RESERVED_BOT_COMMAND" };
  if (AMBIGUOUS_MACRO_TOKENS.has(upper)) return { error: "AMBIGUOUS_MACRO_TERM" };
  if (/^(?:查看結果|查看结果|result)\s+[A-Za-z0-9]+/i.test(raw)) return { error: "RESERVED_JOB_RESULT" };
  if (parseResearchProductRequest(raw)) return { error: "RESEARCH_PRODUCT_REQUEST" };
  const prefixMatch = /^(?:(股票|個股|查股價|查詢股價|stock|ticker)|(公司))\s*[:：]?\s*(.+)$/i.exec(raw), isExplicitPrefix = prefixMatch !== null, isTickerPrefix = Boolean(prefixMatch?.[1]), isCompanyPrefix = Boolean(prefixMatch?.[2]);
  const cleanInput = (prefixMatch ? prefixMatch[3]!.trim() : raw).trim(), cleanUpper = cleanInput.toUpperCase();
  if (!cleanInput) return { error: "INVALID_EMPTY_REQUEST" }; if (RESERVED_BOT_COMMANDS.has(cleanUpper) || AMBIGUOUS_MACRO_TOKENS.has(cleanUpper)) return { error: "RESERVED_BOT_COMMAND" };
  let suffixHint: ParsedIdentityRequest["suffixHint"];
  for (const [rawSuffix, scheme] of Object.entries(MARKET_SUFFIX_SCHEMES)) if (cleanUpper.endsWith(rawSuffix)) { const symbolBody = cleanInput.slice(0, -rawSuffix.length).trim().toUpperCase(); if (/^[A-Za-z0-9.-]{1,10}$/.test(symbolBody)) { suffixHint = { rawSuffix, scheme, symbolBody }; break; } }
  const hasCompanyMarker = /(?:\b(?:inc|corp|corporation|ltd|limited|co|company|holdings?|semiconductors?)\b|股份有限公司|有限公司)/i.test(cleanInput) && !/[?？]|(?:為什麼|如何|什麼是|怎么|為何|explain|what|why|how|影響|看法|分析|建議)/i.test(cleanInput);
  const isNumericTicker = /^\d{4,6}$/.test(cleanInput), isBareTickerCandidate = !suffixHint && /^[A-Za-z]{1,6}(?:\.[A-Za-z]{1,2})?$/.test(cleanInput);
  return { parsed: { cleanInput, isExplicitPrefix, isCompanyQuery: isCompanyPrefix || hasCompanyMarker || (isExplicitPrefix && !isBareTickerCandidate && !isNumericTicker && !suffixHint), isTickerPrefix, isCompanyPrefix, suffixHint, isBareTickerCandidate, isNumericTicker } };
}
const safeIndexGet = (catalog: GlobalIdentityCatalog, idx: Record<string, number[]> | undefined, key: string): GlobalIdentityRecord[] =>
  DANGEROUS_KEYS.has(key) || !idx || !hasOwn(idx, key) || !Array.isArray(idx[key]) ? [] : idx[key]!.filter(i => typeof i === "number" && Number.isInteger(i) && i >= 0 && i < catalog.records.length).map(i => catalog.records[i]!);
const sameVariant = (a: GlobalIdentityRecord, b: GlobalIdentityRecord) => IDENTITY_FIELDS.every(f => (a[f] ?? null) === (b[f] ?? null));
const spellings = (r: GlobalIdentityRecord) => [r.symbol, r.native_symbol].map(v => v.toUpperCase()).flatMap(v => v.includes(" ") ? [v, v.replace(/ /g, "-"), v.replace(/ /g, ".")] : [v]);
function keyGroupReader(catalog: GlobalIdentityCatalog) {
  const cache = new Map<string, Map<string, GlobalIdentityRecord[]>>();
  return (sym: string) => { let groups = cache.get(sym); if (!groups) { groups = new Map(); const seen = new Set<GlobalIdentityRecord>(); for (const rec of safeIndexGet(catalog, catalog.indexes.by_symbol, sym)) { if (seen.has(rec) || !spellings(rec).includes(sym)) continue; seen.add(rec); const k = `${rec.venue}:${rec.symbol}`; groups.set(k, [...(groups.get(k) ?? []), rec]); } cache.set(sym, groups); } return groups; };
}
function relevantKeyGroups(readGroups: ReturnType<typeof keyGroupReader>, seeds: readonly GlobalIdentityRecord[]) {
  const observed = new Map<string, GlobalIdentityRecord[]>(), result = new Map<string, GlobalIdentityRecord[]>();
  for (const row of seeds) { const k = `${row.venue}:${row.symbol}`; observed.set(k, [...(observed.get(k) ?? []), row]); }
  for (const [k, rows] of observed) { const seen = new Set<GlobalIdentityRecord>(), members: GlobalIdentityRecord[] = []; for (const row of [...(readGroups(rows[0]!.symbol.toUpperCase()).get(k) ?? []), ...rows]) if (!seen.has(row)) { seen.add(row); members.push(row); } result.set(k, members); }
  return result;
}
const groupConflicts = (g: readonly GlobalIdentityRecord[]) => g.some(r => !sameVariant(g[0]!, r));
function identityConflict(query: string, keys: Iterable<string>, attemptedMarket?: SupportedMarket): GlobalIdentityResolution {
  const sorted = [...new Set(keys)].sort(), shown = sorted.slice(0, CONFLICT_SHOWN_MAX);
  return { status: "UNAVAILABLE", query, reason: `IDENTITY_CONFLICT: 本快照對 ${sorted.length} 個掛牌有互相矛盾的身分紀錄（顯示 ${shown.length}/${sorted.length}）：${shown.join("、")}；不選擇任何一筆。`, ...(attemptedMarket ? { attemptedMarket } : {}) };
}
function finishGroups(query: string, groups: Map<string, GlobalIdentityRecord[]>, notFound: string, attemptedMarket?: SupportedMarket): GlobalIdentityResolution {
  const conflicts: string[] = [], all: GlobalIdentityRecord[] = [];
  for (const [k, grp] of groups) (groupConflicts(grp) ? conflicts.push(k) : all.push(grp[0]!));
  if (conflicts.length > 0) return identityConflict(query, conflicts, attemptedMarket);
  return all.length === 1 ? { status: "RESOLVED", record: all[0]!, candidateCount: 1, query } : all.length > 1 ? { status: "NEEDS_MARKET_SELECTION", query, candidates: all } : { status: "UNAVAILABLE", query, reason: notFound, ...(attemptedMarket ? { attemptedMarket } : {}) };
}
export function resolveGlobalIdentity(catalog: GlobalIdentityCatalog | null, rawQuery: string): GlobalIdentityResolution {
  const { parsed, error } = parseIdentityRequest(rawQuery); if (error || !parsed) return { status: "INVALID_REQUEST", query: rawQuery, reason: error ?? "INVALID_REQUEST" };
  const { cleanInput, isExplicitPrefix, isCompanyQuery, isTickerPrefix, isCompanyPrefix, suffixHint, isBareTickerCandidate, isNumericTicker } = parsed;
  if (DANGEROUS_KEYS.has(cleanInput) || DANGEROUS_KEYS.has(cleanInput.toLowerCase())) return { status: "UNAVAILABLE", query: rawQuery, reason: `IDENTIFIER_UNAVAILABLE: 查詢字串「${cleanInput}」為保留屬性名稱，無已封存證券身分紀錄。` };
  if (!catalog) return { status: "UNAVAILABLE", query: rawQuery, reason: "IDENTITY_CATALOG_UNAVAILABLE: 目前公開快照未封存全球身分目錄（publisher migration deferred）。", attemptedMarket: suffixHint?.scheme.market };
  const readGroups = keyGroupReader(catalog);
  if (suffixHint) {
    const { symbolBody, scheme } = suffixHint, seeds = [...readGroups(symbolBody).values()].flat().filter(r => scheme.canonicalVenues.has(r.venue.trim().toUpperCase()));
    return finishGroups(rawQuery, relevantKeyGroups(readGroups, seeds), `SOURCE_UNAVAILABLE: 代號 ${cleanInput} 在指定市場（${scheme.country} / ${scheme.exchangeName}）無已封存之公開證券身分紀錄。`, scheme.market);
  }
  const symMatches = !isCompanyPrefix && (isBareTickerCandidate || isNumericTicker || isExplicitPrefix) ? safeIndexGet(catalog, catalog.indexes.by_symbol, cleanInput.toUpperCase()) : [];
  const nameMatches = !isTickerPrefix ? safeIndexGet(catalog, catalog.indexes.by_name, normalizeCompanyName(cleanInput)) : [];
  const notFound = isCompanyPrefix || isCompanyQuery ? `COMPANY_NAME_UNAVAILABLE: 公司名稱「${cleanInput}」未在已封存公開身分目錄中找到精確符合項目。` : `IDENTIFIER_UNAVAILABLE: 代號「${cleanInput.toUpperCase()}」目前未在已封存公開身分目錄中。`;
  return finishGroups(rawQuery, relevantKeyGroups(readGroups, [...symMatches, ...nameMatches]), notFound);
}
export function findUsIdentityConflict(catalog: GlobalIdentityCatalog | null, symbolSpelling: string): GlobalIdentityResolution | null {
  if (!catalog) return null; const { parsed, error } = parseIdentityRequest(symbolSpelling); if (error || !parsed) return null;
  const { cleanInput, isExplicitPrefix, isCompanyQuery, isCompanyPrefix, suffixHint } = parsed;
  if (suffixHint || isExplicitPrefix || isCompanyQuery || isCompanyPrefix || !QUOTED_IDENTITY_SPELLING.test(cleanInput) || DANGEROUS_KEYS.has(cleanInput) || DANGEROUS_KEYS.has(cleanInput.toLowerCase())) return null;
  const readGroups = keyGroupReader(catalog), seeds = [...readGroups(cleanInput.toUpperCase()).values()].flat(); if (!seeds.length) return null;
  const conflicts = [...relevantKeyGroups(readGroups, seeds)].filter(([, g]) => g.some(r => r.market === "US") && groupConflicts(g)).map(([k]) => k);
  if (!conflicts.length) return null;
  const res = identityConflict(`ticker ${symbolSpelling}`, conflicts, "US"); if (res.status !== "UNAVAILABLE") throw new Error(`OPTIONICON_R2_UNEXPECTED_STATUS:${res.status}`); return res;
}