import serenityMap from "../../../config/serenity-ticker-map-v1.json";
import { LINE_THEME as T, bubble, chip, detailsButton, disclosureLine, divider, flexCarousel, flexToText, footBox, footnote, hdrBox, labelValue, menuAction, noticeBanner, paperBox, rowBox, sectionHead, shortAltText, signColor, statTile, uiBox, uiText, type LineOutboundMessage } from "../line-messages";
import { V342_OPTIONS_MAX_AGE_MS, dayUtcMs, isFiniteNum, isRecord, normalizeText, positiveNum } from "./shared-kit";
import { pinPublicSnapshot, type PublicSnapshotView } from "./snapshot-seal";
import type { StorageEnv } from "./v342-line";
import { ADR_ALIASES, OPTION_STATUS_ZH, TAIFEX_UNDERLYINGS, adrLocalOf, adrNote, adrRoute, admitPublicOption, bsPriceDelta, buildCoveredCallMessages, exchangeDate, expiryDayOpen, impliedVol, isThirdFriday, loadOptionCycle, optionTickerKeys, optionsUnavailableReport, taifexCode, uncoveredReason, type CoveredCallCycle, type CoveredCallSuggestion, type OptionQuoteRequest, type StrategyLeg } from "./options-products";
import { MARKET_SUFFIX_SCHEMES, observationSymbol, resolveIdentity, suffixOf } from "./v348-lookup";
import { archetypeZh, hvText, parseV351CompanyDeepFor, VM_COMPANY_DEEP_KEY, type V345EvictedRow, type V349Hv } from "./v352-ux";

// ================= Guards: SSRF allowlist, offline switches, edge cache (no KV writes) =================
export interface GlobalLiveEnv extends StorageEnv { V342_GLOBAL_LIVE_ENABLED?: string; V342_GLOBAL_LIVE_DISABLED?: string; V342_OFFLINE_PREVIEW_ONLY?: string; LINE_CHANNEL_ACCESS_TOKEN?: string; GLOBAL_LIVE_FETCH?: typeof fetch }
type Fetch = typeof fetch; type N = number | null; type Row = Record<string, any>;
export interface EdgeOpts { fetchFn?: Fetch | null; cache?: Cache | null }
/** Live-verified free hosts only; other hosts, IP literals, ports, credentials and http fail closed. */
export const HOSTS = new Set("query1.finance.yahoo.com query2.finance.yahoo.com fc.yahoo.com openapi.twse.com.tw www.tpex.org.tw openapi.taifex.com.tw asx.api.markitdigital.com api.frankfurter.dev zh.wikipedia.org".split(" ")), TIMEOUT_MS = 3500, UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36", WIKI_UA = "InvestorIntelligence/6.0 (public-research)", SYM_RE = /^[A-Z0-9][A-Z0-9.\-]{0,19}$/;
const H = 3600, TWSE = "https://openapi.twse.com.tw/v1/", TPEX = "https://www.tpex.org.tw/openapi/v1/", YH = "https://query1.finance.yahoo.com/";
export const liveEnabled = (env: GlobalLiveEnv): boolean => env.V342_GLOBAL_LIVE_ENABLED === "true" && env.V342_GLOBAL_LIVE_DISABLED !== "true" && env.V342_OFFLINE_PREVIEW_ONLY !== "true" && env.LINE_CHANNEL_ACCESS_TOKEN !== "RENDER_CHECK_DRY_RUN";
export const allowedLiveUrl = (raw: string): URL | null => { try { const u = new URL(raw); return u.protocol === "https:" && (u.port === "" || u.port === "443") && HOSTS.has(u.hostname) && !u.username && !u.password ? u : null; } catch { return null; } };
export const assertAllowedEdgeUrl = (raw: string): URL => { const u = allowedLiveUrl(raw); if (!u) throw new Error("EDGE_URL_BLOCKED"); return u; };
const fetcher = (env: GlobalLiveEnv, f?: Fetch): Fetch | null => liveEnabled(env) ? f ?? env.GLOBAL_LIVE_FETCH ?? fetch : null;
const Y_ALT: Record<string, string> = { "query1.finance.yahoo.com": "query2.finance.yahoo.com", "query2.finance.yahoo.com": "query1.finance.yahoo.com" };
async function getRaw(url: string, f: Fetch, headers: Record<string, string> = {}): Promise<Response | null> {
  const once = async (u: URL) => { try { return await f(u.toString(), { headers: { "user-agent": u.hostname === "zh.wikipedia.org" ? WIKI_UA : UA, accept: "application/json,text/plain,*/*", ...headers }, redirect: "manual", signal: AbortSignal.timeout(TIMEOUT_MS) }); } catch { return null; } };
  const u = allowedLiveUrl(url); if (!u) return null;
  const r = await once(u), altHost = Y_ALT[u.hostname];
  if ((!r || r.status === 429 || r.status >= 500) && altHost) { void r?.body?.cancel().catch(() => {}); const alt = new URL(u.toString()); alt.hostname = altHost; return allowedLiveUrl(alt.toString()) ? once(alt) : r; }
  return r;
}
async function readJson(res: Response | null): Promise<unknown> { if (!res || res.status !== 200) { void res?.body?.cancel().catch(() => {}); return null; } try { const text = await res.text(); return text.length > 12_000_000 ? null : JSON.parse(text); } catch { return null; } }
const getJson = async (url: string, f: Fetch, headers?: Record<string, string>): Promise<unknown> => readJson(await getRaw(url, f, headers));
const edgeCache = (): Cache | null => { try { return (globalThis as { caches?: { default?: Cache } }).caches?.default ?? null; } catch { return null; } };
/** Cache derived (small) results, keyed by the upstream URL; failures are never cached. */
async function cached<T>(keyUrl: string, ttlSec: number, load: () => Promise<T | null>, cache = edgeCache(), fresh = false): Promise<T | null> {
  const key = new Request(`${keyUrl}${keyUrl.includes("?") ? "&" : "?"}__ii_cache=v6`); if (cache && !fresh) try { const hit = await cache.match(key); if (hit) return await hit.json() as T; } catch { /* cache is best effort */ }
  const val = await load(); if (val !== null && cache) try { await cache.put(key, new Response(JSON.stringify(val), { headers: { "content-type": "application/json", "cache-control": `public, max-age=${ttlSec}` } })); } catch { /* no-op on preview hosts */ } return val;
}
/** One allowlisted JSON source, shaped small before caching; no fetchFn means offline (null). */
const edgeGet = <T>(url: string, ttl: number, o: EdgeOpts, shape: (j: any) => T | null): Promise<T | null> => o.fetchFn ? cached(url, ttl, async () => { const j = await getJson(url, o.fetchFn!); try { return j === null ? null : shape(j); } catch { return null; } }, "cache" in o ? o.cache ?? null : edgeCache()) : Promise.resolve(null);
const num = (v: unknown): N => { const n = typeof v === "string" && v.trim() ? Number(v.replace(/,/g, "")) : v; return typeof n === "number" && Number.isFinite(n) ? n : null; }, field = (r: Row | undefined, re: RegExp): unknown => r && Object.entries(r).find(([k]) => re.test(k))?.[1], arr = (j: unknown) => Array.isArray(j) ? j as Row[] : null;

// ================= 4-layer resolver: L1 curated aliases → L2 sealed identity → L3 TWSE/TPEx registers → L4 zh.wikipedia → Yahoo =================
// L1 繁|简 high-frequency aliases (no network); every other Taiwan listing resolves through L3.
const CURATED = Object.fromEntries(("台積電|台积电|TSMC:2330.TW,川湖:2059.TW,信驊|信骅:5274.TWO,光聖|光圣:6442.TW,聯發科|联发科:2454.TW,鴻海|鸿海:2317.TW,廣達|广达:2382.TW,緯穎|纬颖:6669.TW,奇鋐:3017.TW,雙鴻|双鸿:3324.TW,健策:3653.TW,台達電|台达电:2308.TW,"
  + "元大台灣50|元大台湾50:0050.TW,日月光|日月光投控:3711.TW,聯電|联电:2303.TW,緯創|纬创:3231.TW,中華電|中华电:2412.TW,欣興:3037.TW,世芯:3661.TW,輝達|辉达|英偉達|英伟达:NVDA,蘋果|苹果:AAPL,微軟|微软:MSFT,谷歌:GOOGL,亞馬遜|亚马逊:AMZN,特斯拉:TSLA,臉書:META,"
  + "超微:AMD,美光:MU,博通:AVGO,高通:QCOM,應材:AMAT,甲骨文:ORCL,賽富時:CRM,法拉利:RACE,艾司摩爾|阿斯麥|阿斯麦:ASML.AS,艾司摩爾ADR:ASML,東京威力科創:8035.T,愛德萬測試:6857.T,雷泰光電:6920.T,豐田|丰田:7203.T,索尼:6758.T,任天堂:7974.T,軟銀|软银:9984.T,"
  + "三星:005930.KS,海力士:000660.KS,阿里巴巴:9988.HK,騰訊:0700.HK,比亞迪:1211.HK,諾和諾德:NOVO-B.CO,思愛普|思爱普:SAP.DE,西門子能源:ENR.DE,LVMH|路威酩軒:MC.PA,必和必拓:BHP.AX,聯合利華:ULVR.L,阿斯特捷利康|阿斯利康:AZN.L,思維|SIVE|SIVERS:SIVE.ST")
  .split(",").flatMap(e => { const [ns = "", sym = ""] = e.split(":"); return ns.split("|").map(n => [n, sym] as [string, string]); }));
// Serenity cashtags that collide with US tickers (SOI, ENR) only resolve through their names.
const SERENITY = serenityMap as { cashtags: Record<string, { symbol: string }>; names: Record<string, string | { symbol: string }> }, ALIASES = new Map<string, string>([...ADR_ALIASES, ...Object.entries(SERENITY.cashtags).filter(([k]) => !["SOI", "ENR"].includes(k)).map(([k, v]) => [k, v.symbol] as [string, string]), ...Object.entries(SERENITY.names).map(([k, v]) => [k.toUpperCase(), typeof v === "string" ? v : v.symbol] as [string, string]), ...Object.entries(CURATED).map(([k, v]) => [k.toUpperCase(), v] as [string, string])]);
const NUMERIC = new Map<string, string>([...TAIFEX_UNDERLYINGS.map(c => [c, `${c}.TW`] as [string, string]), ...[...new Set(ALIASES.values())].flatMap(s => { const m = /^(\d{4,6})\.[A-Z]{1,3}$/.exec(s); return m ? [[m[1]!, s] as [string, string]] : []; })]);
export const aliasSymbol = (text: string): string | null => ALIASES.get(normalizeText(text).toUpperCase()) ?? null;
const CHAT = /什[麼么]|怎[麼么]|如何|[嗎吗呢你我]|請問|请问|可以|推[薦荐]|[還还]是|[應应][該该]|[謝谢]/; // chat phrases must never reach L3/L4 search
export const isCjkName = (text: string) => /^[一-鿿㐀-䶿·・ー]{2,12}$/.test(text) && !CHAT.test(text);
export type GlobalResolution = { sym: string; via: "alias" | "suffix" | "numeric" | "identity" | "official" | "search" | "ticker"; name?: string } | { choices: string[]; typed: string };
const CJK = /[㐀-鿿]/, twRows = (sfx: string) => (j: unknown) => arr(j)?.map(r => [r["公司代號"] ?? r.SecuritiesCompanyCode, r["公司簡稱"] ?? r.CompanyAbbreviation, r["公司名稱"] ?? r.CompanyName, sfx].map(v => String(v ?? "").trim())) ?? null;
const twListed = async (o: EdgeOpts) => (await Promise.all([edgeGet(`${TWSE}opendata/t187ap03_L`, 24 * H, o, twRows("TW")), edgeGet(`${TPEX}mopsfin_t187ap03_O`, 24 * H, o, twRows("TWO"))])).flatMap(a => a ?? []);
const zhToEnglish = (q: string, o: EdgeOpts) => edgeGet(`https://zh.wikipedia.org/w/api.php?action=query&generator=search&gsrsearch=${encodeURIComponent(q)}&gsrlimit=3&prop=langlinks&lllang=en&format=json&formatversion=2&origin=*`, 6 * H, o, j => {
  const ll = (Object.values(j?.query?.pages ?? {}) as Row[]).sort((a, b) => a.index - b.index).map(p => p.langlinks?.[0]).find(Boolean), t = ll?.title ?? ll?.["*"];
  return typeof t === "string" ? t.replace(/\s*\(.*?\)|(?:,?\s+(?:Inc|Corp(?:oration)?|Co|Ltd|Limited|plc|AG|SE)\.?)+$/gi, "").trim() || null : null; });
const yahooSearch = (term: string, o: EdgeOpts) => edgeGet(`${YH}v1/finance/search?q=${encodeURIComponent(term)}&quotesCount=5&newsCount=0`, 6 * H, o, j => arr(j?.quotes)?.filter(x => typeof x.symbol === "string" && SYM_RE.test(x.symbol.toUpperCase()) && /^(?:EQUITY|ETF)$/.test(x.quoteType)).map(x => ({ symbol: String(x.symbol).toUpperCase(), exchange: String(x.exchange ?? "") })) ?? null);
/** L1 → L3 → L4 for a name or code; CJK goes through zh.wikipedia first because Yahoo search rejects raw CJK (HTTP 400). */
export async function resolveMultilingualSymbol(query: string, o: EdgeOpts = {}): Promise<{ symbol: string; layer: "L1" | "L3" | "L4" } | null> {
  const q = normalizeText(query), up = q.toUpperCase(), cjk = CJK.test(q), alias = aliasSymbol(q); if (!q || q.length > 20 || (cjk && CHAT.test(q))) return null; if (alias) return { symbol: alias, layer: "L1" };
  const code = /^\d{4,6}[A-Z]?(?:\.TWO?)?$/.test(up) ? up.replace(/\.TWO?$/, "") : null, r = cjk || code ? (await twListed(o)).find(([c, s, f]) => c && (c === code || s === q || f === q)) : null; if (r) return { symbol: `${r[0]}.${r[3]}`, layer: "L3" };
  const term = cjk ? await zhToEnglish(q, o) : code ?? up, quotes = term ? await yahooSearch(term, o) : null;
  const hit = cjk ? quotes?.find(x => !/^(?:PNK|OQB|OQX)$/.test(x.exchange)) : quotes?.find(x => x.symbol === up) ?? quotes?.find(x => x.symbol.startsWith(`${code ?? up}.`)); // CJK skips OTC ADR lines
  return hit ? { symbol: hit.symbol, layer: "L4" } : null;
}
/** L1 alias → explicit suffix → numeric code → bare ticker → L2 sealed identity → L3/L4 → market choices for unresolved numeric codes. */
export async function resolveGlobalSymbol(env: GlobalLiveEnv, view: PublicSnapshotView, typed: string, fetchFn?: Fetch): Promise<GlobalResolution | null> {
  const t = normalizeText(typed), up = t.toUpperCase(), f = fetcher(env, fetchFn), alias = aliasSymbol(t), numeric = /^\d{4,6}[A-Z]?$/.test(up), known = numeric ? NUMERIC.get(up) : undefined; if (alias) return { sym: alias, via: "alias" };
  if (suffixOf(up) && SYM_RE.test(up)) return { sym: up, via: "suffix" }; if (known) return { sym: known, via: "numeric" }; if (!numeric && /^[A-Z][A-Z0-9.\-]{0,9}$/.test(up)) return { sym: up, via: "ticker" };
  const id = await resolveIdentity(view, t).catch(() => null); if (id?.status === "RESOLVED") return { sym: observationSymbol(id.record), via: "identity", name: id.record.name_zh ?? id.record.security_name };
  if (id?.status === "NEEDS_MARKET_SELECTION") return { choices: [...new Set(id.candidates.map(observationSymbol))], typed: numeric ? up : t };
  const r = f && t.length <= 20 ? await resolveMultilingualSymbol(t, { fetchFn: f }).catch(() => null) : null; if (r) return { sym: r.symbol, via: r.layer === "L3" ? "official" : "search" };
  // 00xxx and lettered codes (00919, 00631L) are Taiwan ETF shapes; other 0-led codes (09988, 0700) are HKEX.
  return numeric ? { choices: /^00\d{3}$|[A-Z]$/.test(up) ? [`${up}.TW`, `${up}.TWO`] : up.length === 6 ? [`${up}.KS`, `${up}.KQ`] : up.startsWith("0") ? [`${up}.HK`] : [`${up}.TW`, `${up}.TWO`, `${up}.T`, `${up}.HK`], typed: up } : null;
}
export const choicesMessage = (r: { choices: string[]; typed: string }): LineOutboundMessage[] => [{ type: "text", text: `「${r.typed}」對應多個市場掛牌：${r.choices.join("、")}；請輸入含市場後綴的完整代碼（例如 ${r.choices[0]}）。` }];

// ================= Live equity (Yahoo chart + fundamentals timeseries) =================
export interface LiveFin { revYoy: number | null; revBasis: "Q" | "FY" | null; gm: number | null; om: number | null; nm: number | null; fcfm: number | null; sharesYoy: number | null; mcap: number | null; asOf: string | null; ccy: string | null; revA?: N[]; opA?: N[] }
export interface LiveEquity { sym: string; name: string | null; ccy: string; exch: string; px: number; date: string; d1: number | null; r6: number | null; r1: number | null; r2: number | null; hi52: number | null; lo52: number | null; hv20: number | null; hv60: number | null; fin: LiveFin | null; type?: string | null; edge?: EdgeEnrichment | null }
const SUBUNIT = new Map([["GBp", "GBP"], ["GBX", "GBP"], ["ZAc", "ZAR"], ["ILA", "ILS"]]);
/** Pence/cents/agorot quotes → main currency units (÷100). */
export const normalizeSubunitPrice = (price: N | undefined, currency: string | null | undefined) => { const to = currency ? SUBUNIT.get(currency) : undefined; return to && num(price) !== null ? { price: price! / 100, currency: to, normalizedFrom: currency! } : { price: price ?? null, currency: currency ?? null }; };
const YEAR_S = 365 * 86_400, hvOf = (logs: number[], n: number) => { if (logs.length < n) return null; const xs = logs.slice(-n), m = xs.reduce((a, b) => a + b, 0) / n, v = xs.reduce((a, b) => a + (b - m) ** 2, 0) / (n - 1); return Math.sqrt(v * 252); };
/** Daily closes → price, returns, 52W range and HV20/HV60 from adjusted-close log returns. */
export function parseChart(j: unknown, sym: string): Omit<LiveEquity, "fin"> | null {
  const r = isRecord(j) && isRecord(j.chart) && Array.isArray(j.chart.result) ? j.chart.result[0] : null, meta = isRecord(r) ? r.meta : null; if (!isRecord(meta) || !Array.isArray(r.timestamp) || typeof meta.currency !== "string" || !/^[A-Za-z]{3}$/.test(meta.currency)) return null;
  const q = r.indicators?.quote?.[0]?.close, adj = r.indicators?.adjclose?.[0]?.adjclose ?? q, off = isFiniteNum(meta.gmtoffset) ? meta.gmtoffset : 0; if (!Array.isArray(q) || !Array.isArray(adj)) return null;
  const pts = (r.timestamp as unknown[]).map((t, i) => ({ t: t as number, c: q[i] as number, a: adj[i] as number })).filter(p => isFiniteNum(p.t) && positiveNum(p.c) && positiveNum(p.a)); if (pts.length < 2) return null;
  const last = pts[pts.length - 1]!, k = SUBUNIT.has(meta.currency) ? 100 : 1, back = (s: number) => { const p = [...pts].reverse().find(x => x.t <= last.t - s); return p ? last.a / p.a - 1 : null; }, span = (last.t - pts[0]!.t) / YEAR_S, yr = pts.filter(p => p.t >= last.t - YEAR_S).map(p => p.c), logs = pts.slice(1).map((p, i) => Math.log(p.a / pts[i]!.a));
  return { sym, name: typeof meta.longName === "string" ? meta.longName : typeof meta.shortName === "string" ? meta.shortName : null, ccy: SUBUNIT.get(meta.currency) ?? meta.currency, type: typeof meta.instrumentType === "string" ? meta.instrumentType : null, exch: String(meta.fullExchangeName ?? meta.exchangeName ?? ""), px: last.c / k, date: new Date((last.t + off) * 1000).toISOString().slice(0, 10), d1: last.a / pts[pts.length - 2]!.a - 1, r6: back(YEAR_S / 2), r1: back(YEAR_S), r2: span >= 1.9 ? (last.a / pts[0]!.a) ** (1 / span) - 1 : null, hi52: yr.length ? Math.max(...yr) / k : null, lo52: yr.length ? Math.min(...yr) / k : null, hv20: hvOf(logs, 20), hv60: hvOf(logs, 60) };
}
const FIN_TYPES = ["quarterlyTotalRevenue", "annualTotalRevenue", "annualOperatingIncome", "quarterlyGrossProfit", "quarterlyOperatingIncome", "quarterlyNetIncome", "quarterlyFreeCashFlow", "quarterlyOperatingCashFlow", "quarterlyCapitalExpenditure", "quarterlyOrdinarySharesNumber", "annualOrdinarySharesNumber"];
/** Ratios only from reported values; a missing input leaves the ratio null instead of estimating it. */
export function parseFundamentals(j: unknown, px: number, pxCcy: string): LiveFin | null {
  const res = isRecord(j) && isRecord(j.timeseries) && Array.isArray(j.timeseries.result) ? j.timeseries.result : null; if (!res) return null; let ccy: string | null = null;
  const s = (type: string): Array<{ d: string; v: number }> => { const row = res.find((x: unknown) => isRecord(x) && Array.isArray(x.meta?.type) && x.meta.type[0] === type), arr = isRecord(row) && Array.isArray(row[type]) ? row[type] : [];
    return arr.flatMap((e: unknown) => isRecord(e) && typeof e.asOfDate === "string" && dayUtcMs(e.asOfDate) !== null && isRecord(e.reportedValue) && isFiniteNum(e.reportedValue.raw) ? (ccy ??= typeof e.currencyCode === "string" ? e.currencyCode : null,
    [{ d: e.asOfDate as string, v: e.reportedValue.raw as number }]) : []).sort((a: { d: string }, b: { d: string }) => a.d.localeCompare(b.d)); };
  const yoy = (xs: Array<{ d: string; v: number }>) => { const a = xs[xs.length - 1]; if (!a) return null; const b = xs.find(x => Math.abs(dayUtcMs(a.d)! - dayUtcMs(x.d)! - 365 * 86_400_000) <= 25 * 86_400_000); return b && b.v > 0 ? a.v / b.v - 1 : null; }, at = (xs: Array<{ d: string; v: number }>, d: string) => xs.find(x => x.d === d)?.v ?? null;
  const qr = s("quarterlyTotalRevenue"), ar = s("annualTotalRevenue"), last = qr[qr.length - 1], ttm = (xs: Array<{ d: string; v: number }>) => { const ds = qr.slice(-4).map(x => x.d); if (ds.length < 4) return null; const vs = ds.map(d => at(xs, d)); return vs.every(v => v !== null) ? (vs as number[]).reduce((a, b) => a + b, 0) : null; }, rev4 = ttm(qr);
  const ratio = (type: string) => { const xs = s(type), t4 = ttm(xs); return t4 !== null && rev4 ? t4 / rev4 : last && last.v ? (at(xs, last.d) ?? NaN) / last.v : null; }, clean = (v: number | null) => v === null || !Number.isFinite(v) ? null : v;
  const qy = yoy(qr), fcfRaw = s("quarterlyFreeCashFlow").length ? ratio("quarterlyFreeCashFlow") : (() => { const o = ttm(s("quarterlyOperatingCashFlow")), c = ttm(s("quarterlyCapitalExpenditure")); return o !== null && c !== null && rev4 ? (o + c) / rev4 : null; })(), shares = s("quarterlyOrdinarySharesNumber"), sharesA = s("annualOrdinarySharesNumber"), sh = shares[shares.length - 1]?.v ?? sharesA[sharesA.length - 1]?.v ?? null;
  const fin: LiveFin = { revYoy: clean(qy ?? yoy(ar)), revBasis: qy !== null ? "Q" : yoy(ar) !== null ? "FY" : null, gm: clean(ratio("quarterlyGrossProfit")), om: clean(ratio("quarterlyOperatingIncome")), nm: clean(ratio("quarterlyNetIncome")), fcfm: clean(fcfRaw), sharesYoy: clean(yoy(shares) ?? yoy(sharesA)), mcap: sh && ccy === pxCcy ? px * sh : null, asOf: last?.d ?? ar[ar.length - 1]?.d ?? null, ccy, revA: ar.map(x => x.v), opA: (o => ar.map(x => at(o, x.d)))(s("annualOperatingIncome")) };
  return Object.values(fin).some(v => Array.isArray(v) ? v.length : v !== null) ? fin : null;
}
export async function fetchLiveGlobalEquity(env: GlobalLiveEnv, sym: string, fetchFn?: Fetch, enrich = true): Promise<LiveEquity | null> {
  const f = fetcher(env, fetchFn), s = sym.toUpperCase(); if (!f || !SYM_RE.test(s)) return null; const now = Math.floor(Date.now() / 1000), enc = encodeURIComponent(s);
  const chartUrl = `https://query1.finance.yahoo.com/v8/finance/chart/${enc}?range=2y&interval=1d&includeAdjustedClose=true`, finUrl = `https://query1.finance.yahoo.com/ws/fundamentals-timeseries/v1/finance/timeseries/${enc}?type=${FIN_TYPES.join(",")}&period1=${now - 3 * 366 * 86_400}&period2=${now}`;
  const [chart, finJson, edge] = await Promise.allSettled([cached(chartUrl, 900, async () => parseChart(await getJson(chartUrl, f), s)), cached(finUrl, 900, async () => (await getJson(finUrl, f)) ?? null), enrich ? fetchEdgeEnrichment(s, { fetchFn: f }) : null]);
  const eq = (chart.status === "fulfilled" ? chart.value : null) ?? (/\.TWO?$/.test(s) ? await twDailyClose(s, { fetchFn: f }).catch(() => null) : null); if (!eq) return null; return { ...eq, fin: finJson.status === "fulfilled" ? parseFundamentals(finJson.value, eq.px, eq.ccy) : null, edge: edge.status === "fulfilled" ? edge.value : null };
}

const rocDay = (d: unknown) => { const s = String(d ?? "").trim(); return /^\d{7}$/.test(s) ? `${Number(s.slice(0, 3)) + 1911}-${s.slice(3, 5)}-${s.slice(5, 7)}` : new Date().toISOString().slice(0, 10); };
async function twDailyClose(sym: string, o: EdgeOpts): Promise<Omit<LiveEquity, "fin"> | null> {
  const [code = "", sfx] = sym.split("."), two = sfx === "TWO", row = (await twTable(two ? `${TPEX}tpex_mainboard_daily_close_quotes` : `${TWSE}exchangeReport/STOCK_DAY_ALL`, [/^(?:Name|CompanyName)$/i, /^(?:ClosingPrice|Close)$/i, /^Change$/i, /^Date$/i], o))?.[code];
  const px = num(row?.[1]); if (!positiveNum(px)) return null;
  const chg = num(row?.[2]), prev = chg !== null ? px - chg : null, d1 = prev && prev > 0 ? chg! / prev : null;
  return { sym, name: row?.[0] ? String(row[0]).trim() : null, ccy: "TWD", type: /^00\d{2,4}[A-Z]?$/i.test(code) ? "ETF" : "EQUITY", exch: two ? "TPEx 官方日收盤" : "TWSE 官方日收盤", px, date: rocDay(row?.[3]), d1, r6: null, r1: null, r2: null, hi52: null, lo52: null, hv20: null, hv60: null };
}

// ================= Free official enrichment: TWSE/TPEx valuation + monthly revenue, ADR parity, ^IRX/^VIX, ASX listed options =================
const twTable = (url: string, cols: RegExp[], o: EdgeOpts) => edgeGet(url, 6 * H, o, j => { const a = arr(j); return a && Object.fromEntries(a.map(r => [String(field(r, /代號|Code$/i) ?? "").trim(), cols.map(re => field(r, re) ?? null)])); });
/** Official PE/PB/yield and latest monthly revenue YoY/MoM/YTD with its 資料年月 label; per-code slices are cached, not whole-market arrays. */
async function twFundamentals(sym: string, o: EdgeOpts) {
  const [code = "", sfx] = sym.split("."), two = sfx === "TWO", [val = [], rev = [], prof = []] = (await Promise.all([twTable(two ? `${TPEX}tpex_mainboard_peratio_analysis` : `${TWSE}exchangeReport/BWIBBU_ALL`, [/PEratio|PriceEarningRatio/i, /PBratio|PriceBookRatio/i, /DividendYield|YieldRatio/i], o),
    twTable(two ? `${TPEX}mopsfin_t187ap05_O` : `${TWSE}opendata/t187ap05_L`, [/營業收入-去年同月增減/, /營業收入-上月比較增減/, /累計營業收入-前期比較增減/, /資料年月/], o), two ? null : twTable(`${TWSE}opendata/t187ap17_L`, [/毛利率/, /營業利益率/], o)])).map(t => t?.[code] ?? []);
  const tw = { pe: num(val[0]), pb: num(val[1]), yieldPct: num(val[2]), revYoYPct: num(rev[0]), revMoMPct: num(rev[1]), ytdYoYPct: num(rev[2]), revMonth: rev[3] == null ? null : String(rev[3]), grossPct: num(prof[0]), opMarginPct: num(prof[1]) };
  return Object.values(tw).some(v => v !== null) ? tw : null;
}
// Pairs missing from config/option-adr-map; AZN 1:1 live-verified (AZN 189.13 USD vs AZN.L 145.68 GBP).
const ADR_EXTRA: Record<string, [string, number]> = { "ASML.AS": ["ASML", 1], "AZN.L": ["AZN", 1] };
export const parityPair = (sym: string) => { const s = sym.toUpperCase(), local = adrRoute(s) ? s : adrLocalOf(s) ?? Object.keys(ADR_EXTRA).find(k => k === s || ADR_EXTRA[k]![0] === s), r = local ? adrRoute(local) : null; return local ? { local, adr: r?.adr ?? ADR_EXTRA[local]![0], ratio: r?.ratio ?? ADR_EXTRA[local]![1] } : null; };
export const computeAdrParityPct = (adrUsd: number, localPrice: number, ratio: number, localPerUsd: number): N => { const eq = localPrice * ratio / localPerUsd; return adrUsd > 0 && eq > 0 && Number.isFinite(eq) ? (adrUsd / eq - 1) * 100 : null; };
const quote1d = (sym: string, o: EdgeOpts, ttl = 900) => edgeGet(`${YH}v8/finance/chart/${encodeURIComponent(sym)}?range=1d&interval=1d`, ttl, o, j => { const m = j?.chart?.result?.[0]?.meta, p = num(m?.regularMarketPrice); return p === null ? null : { price: p, currency: String(m.currency) }; });
async function adrParity(sym: string, o: EdgeOpts) {
  const p = parityPair(sym); if (!p) return null; const [loc, adr, fx] = await Promise.all([quote1d(p.local, o), quote1d(p.adr, o), edgeGet("https://api.frankfurter.dev/v1/latest?from=USD", 6 * H, o, j => isRecord(j?.rates) ? j.rates as Row : null)]);
  const { price, currency: ccy } = normalizeSubunitPrice(loc?.price, loc?.currency), rate = !ccy ? null : ccy === "USD" ? 1 : num(fx?.[ccy]) ?? (await quote1d(`${ccy}=X`, o, H))?.price ?? null; // ECB has no TWD: Yahoo USD/<ccy> fallback
  return { ...p, localPrice: price, localCcy: ccy, adrPriceUsd: adr?.price ?? null, localPerUsd: rate, parityPct: adr && price !== null && rate ? computeAdrParityPct(adr.price, price, p.ratio, rate) : null };
}
const volRegime = (v: N) => v === null ? null : v < 15 ? "calm" : v < 25 ? "normal" : v < 35 ? "elevated" : "stress";
export async function macroRegime(o: EdgeOpts) { const [irx, vix] = await Promise.all([quote1d("^IRX", o, H), quote1d("^VIX", o, H)]), v = vix?.price ?? null; return { riskFreeRate: irx ? irx.price / 100 : null, vix: v, volRegime: volRegime(v) }; }
export async function fetchEdgeEnrichment(symbol: string, o: EdgeOpts) {
  const s = symbol.toUpperCase(); if (!SYM_RE.test(s)) return null; const [tw, adr, macro] = await Promise.all([/\.TWO?$/.test(s) ? twFundamentals(s, o) : null, adrParity(s, o), macroRegime(o)]); return { symbol: s, tw, adr, macro };
}
export type EdgeEnrichment = Awaited<ReturnType<typeof fetchEdgeEnrichment>>;
export interface AsxLeg { expiry: string; strike: number; type: "call" | "put"; bid: N; ask: N; last: N; oi: N; vol: N; size: N }
/** Official ASX listed options: data.expiryGroups(.items)[].exerciseGroups[].{call, put}. */
export const asxOptionChain = (base: string, o: EdgeOpts) => edgeGet(`https://asx.api.markitdigital.com/asx-research/1.0/derivatives/equity/${encodeURIComponent(base)}/options`, 900, o, j => {
  const legs = ([j?.data?.expiryGroups?.items, j?.data?.expiryGroups, j?.data?.items].find(Array.isArray) as Row[] | undefined)?.flatMap(g => (arr(g?.exerciseGroups) ?? []).flatMap(x => (["call", "put"] as const).flatMap((type): AsxLeg[] => {
    const l = x[type], strike = num(l?.priceExercise ?? x.priceExercise), expiry = String(l?.dateExpiry ?? x.dateExpiry ?? g.dateExpiry ?? "").slice(0, 10); return isRecord(l) && strike !== null && /^\d{4}-\d{2}-\d{2}$/.test(expiry) ? [{ expiry, strike, type, bid: num(l.priceBid), ask: num(l.priceAsk), last: num(l.priceLast), oi: num(l.openInterest), vol: num(l.volume), size: num(l.contractSize) }] : []; })));
  return legs?.length ? legs : null; });

// ================= Live company card + adaptive Serenity screen =================
const p1 = (v: number | null, signed = true) => v === null ? null : `${signed && v >= 0 ? "+" : ""}${(v * 100).toFixed(Math.abs(v) >= 1 ? 0 : 1)}%`, px = (v: number) => String(Number(v.toPrecision(v >= 1000 ? 6 : 4))), big = (v: number, ccy: string) => { const a = Math.abs(v), [d, u] = a >= 1e12 ? [1e12, "T"] : a >= 1e9 ? [1e9, "B"] : a >= 1e6 ? [1e6, "M"] : [1, ""]; return `${ccy} ${Number((v / d).toPrecision(3))}${u}`; };
const pp = (v: N) => v === null ? null : `${v >= 0 ? "+" : ""}${v.toFixed(1)}%`, n2 = (v: N) => v === null ? null : v.toFixed(2);
export const marketLabel = (sym: string) => { const s = suffixOf(sym); return s ? MARKET_SUFFIX_SCHEMES[s]!.exchangeName : "美股"; };
const ZH: Record<string, string> = { calm: "平靜", normal: "正常", elevated: "偏高", stress: "壓力", low: "低", mid: "中", high: "高", "insufficient-data": "資料不足", turnaround: "轉機", "cash-burner": "燒錢期", hypergrowth: "高速成長", compounder: "複利成長", mature: "成熟",
  DILUTION_VETO: "稀釋否決（股數年增 ≥20%）", DILUTION_WARN: "稀釋警示（股數年增 >5%）", BUYBACK_TAILWIND: "庫藏股／股數未增" };
export const isEtfQuote = (symbol: string, type?: string | null) => type === "ETF" || /^(?:SPY|QQQ|SMH|SOXX|IWM|TLT|GLD|EWT|EWJ|EWY|VOO|VTI|DIA|00\d{2,4}[A-Z]?\.TWO?)$/i.test(symbol);
export interface SerenityInput { symbol: string; type?: string | null; revenue?: N[]; operatingIncome?: N[]; netIncome?: N; fcf?: N; sharesYoY?: N; grossMargin?: N; pe?: N; price?: N; low52?: N; high52?: N; hv60?: N; vix?: N } // annual series oldest first, aligned
const fin = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v), unit = (v: number) => Math.max(0, Math.min(1, v)), mean = (a: number[]) => a.length ? a.reduce((x, y) => x + y, 0) / a.length : null, orNull = (v: number) => fin(v) ? v : null;
/** Continuous 4-pillar financial shape (2Y revenue stack, margin + operating leverage, FCF/NI conversion, dilution); NaN = missing input, never imputed; no target prices. */
export function scoreEdgeSerenity(i: SerenityInput) {
  const { price: p, low52: lo, high52: hi, hv60: hv, sharesYoY: d, fcf, netIncome: ni, grossMargin: gm } = i, rev = i.revenue ?? [], op = i.operatingIncome ?? [], flags: string[] = [];
  const context = { pe: fin(i.pe) && i.pe > 0 ? i.pe : null, pct52w: fin(p) && fin(lo) && fin(hi) && hi > lo ? unit((p - lo) / (hi - lo)) : null, hv60Regime: !fin(hv) ? null : hv < 0.25 ? "low" : hv < 0.5 ? "mid" : "high", vixRegime: volRegime(fin(i.vix) ? i.vix : null) };
  if (isEtfQuote(i.symbol, i.type)) return { kind: "etf" as const, score: null, veto: false, archetype: "etf", pillars: null, metrics: null, flags, context };
  const yoy = (a: N[], k: number) => { const c = a.at(-1 - k), b = a.at(-2 - k); return fin(c) && fin(b) && b > 0 ? c / b - 1 : NaN; }, mg = (k: number) => { const r = rev.at(-1 - k), o = op.at(-1 - k); return fin(r) && r > 0 && fin(o) ? o / r : NaN; };
  const g1 = yoy(rev, 0), stack = g1 + yoy(rev, 1), m0 = mg(0), dm = m0 - mg(1), lev = g1 > 0 ? yoy(op, 0) / g1 : NaN, conv = fin(fcf) && fin(ni) && ni > 0 ? fcf / ni : NaN;
  const pillars = { growth: fin(stack) ? unit((stack + 0.1) / 0.6) : null, margin: mean([unit((dm + 0.05) / 0.1), unit(lev / 2), fin(gm) ? unit(gm / 0.6) : NaN].filter(fin)), cash: !fin(fcf) || !fin(ni) ? null : ni > 0 ? unit(conv) : fcf > 0 ? 0.5 : 0, dilution: fin(d) ? unit(1 - d / 0.2) : null };
  const veto = fin(d) && d >= 0.2, have = Object.values(pillars).filter(fin), score = have.length >= 2 ? mean(have)! : null;
  for (const [on, f] of [[veto, "DILUTION_VETO"], [!veto && (d ?? NaN) > 0.05, "DILUTION_WARN"], [(d ?? NaN) <= 0, "BUYBACK_TAILWIND"]] as const) if (on) flags.push(f);
  const archetype = !fin(m0) || !fin(stack) ? "insufficient-data" : m0 < 0 ? (dm > 0 ? "turnaround" : "cash-burner") : stack > 0.6 ? "hypergrowth" : stack > 0.15 ? "compounder" : "mature";
  return { kind: "equity" as const, score: veto ? 0 : score === null ? null : Math.round(100 * score), veto, archetype, pillars, metrics: { stack: orNull(stack), opMargin: orNull(m0), marginDelta: orNull(dm), cashConv: orNull(conv) }, flags, context };
}
export function serenityQuickScreen(eq: LiveEquity): { lines: string[]; verdict: string } {
  const f = eq.fin, m = eq.edge?.macro, s = scoreEdgeSerenity({ symbol: eq.sym, type: eq.type, revenue: f?.revA, operatingIncome: f?.opA, netIncome: f?.nm, fcf: f?.fcfm, sharesYoY: f?.sharesYoy, grossMargin: f?.gm, price: eq.px, low52: eq.lo52, high52: eq.hi52, hv60: eq.hv60, vix: m?.vix }), c = s.context, P = s.pillars, k = s.metrics;
  const sc = (v: number | null) => v === null ? "缺資料（不推估）" : `${Math.round(v * 100)}/100`, regime = `市場體制：52 週位置 ${c.pct52w === null ? "缺" : `${Math.round(c.pct52w * 100)}%`}｜HV60 ${ZH[c.hv60Regime ?? ""] ?? "缺"}｜VIX ${m?.vix?.toFixed(1) ?? "缺"}（${ZH[c.vixRegime ?? ""] ?? "缺"}）｜13 週美債 ${m?.riskFreeRate == null ? "缺" : `${(m.riskFreeRate * 100).toFixed(2)}%`}`;
  if (!P || !k) return { lines: [regime], verdict: "ETF 不適用營收／利潤率／稀釋檢核" };
  return { lines: [`成長（2 年營收堆疊 ${p1(k.stack) ?? "缺"}）：${sc(P.growth)}`, `利潤率與營業槓桿（營益率 ${p1(k.opMargin) ?? "缺"}，年變 ${p1(k.marginDelta) ?? "缺"}；毛利率 ${p1(f?.gm ?? null, false) ?? "缺"}）：${sc(P.margin)}`, `現金轉換（FCF／淨利 ${k.cashConv === null ? "缺" : `${k.cashConv.toFixed(2)}x`}）：${sc(P.cash)}`,
    `資本紀律（股數年增 ${p1(f?.sharesYoy ?? null) ?? "缺"}）：${sc(P.dilution)}${s.flags.map(x => `｜${ZH[x]}`).join("")}`, `財務形態：${ZH[s.archetype]}｜${regime}`], verdict: s.veto ? "Serenity 快篩：稀釋否決 0/100" : `Serenity 快篩 ${s.score === null ? "資料不足（不推估）" : `${s.score}/100`}（${Object.values(P).filter(fin).length}/4 柱有資料）｜不提供目標價，非投資建議` };
}
export const EVICT_FIGURES = (row: V345EvictedRow) => [row.rk != null ? `最後封存名次 ${row.rk}` : "", row.yoy != null ? `營收 YoY ${p1(row.yoy)}` : "", row.gm != null ? `毛利率 ${p1(row.gm, false)}` : "", row.sy != null ? `股數年增 ${p1(row.sy)}` : ""].filter(Boolean).join("｜");
export interface LiveCardMeta { zh?: string | null; evicted?: { ev: string; reason: string; detail: string; archetype?: string; falsifier?: string }; note?: string; sealedNote?: string }
export function buildLiveGlobalCompanyMessages(eq: LiveEquity, meta: LiveCardMeta = {}): LineOutboundMessage[] {
  const f = eq.fin, tw = eq.edge?.tw, par = eq.edge?.adr?.parityPct != null ? eq.edge.adr : null, etf = isEtfQuote(eq.sym, eq.type), adr = adrRoute(eq.sym), tx = taifexCode(eq.sym), scr = serenityQuickScreen(eq), d1 = p1(eq.d1), tile = (l: string, v: string | null, sub?: string) => statTile(l, v ?? "缺資料", undefined, sub, v === null ? T.subtle : signColor(v)), fc = f?.ccy ?? eq.ccy;
  const body: unknown[] = [...(meta.evicted ? [noticeBanner("negative", `已於 ${meta.evicted.ev} 移出全球動態觀察池`, [meta.evicted.reason, meta.evicted.detail].filter(Boolean).join("｜"))] : []), ...(meta.note ? [footnote(meta.note)] : []),
    ...sectionHead(`報酬（日收盤，原幣 ${eq.ccy}）`), rowBox([tile("6M", p1(eq.r6)), tile("1Y", p1(eq.r1)), tile("2Y 年化", p1(eq.r2))]), uiText(`52 週區間 ${eq.lo52 === null ? "缺" : `${eq.ccy} ${px(eq.lo52)}～${px(eq.hi52!)}`}｜HV20 ${eq.hv20 === null ? "缺" : `${(eq.hv20 * 100).toFixed(1)}%`}｜HV60 ${eq.hv60 === null ? "缺" : `${(eq.hv60 * 100).toFixed(1)}%`}`, "xxs", T.subtle),
    ...(etf ? [] : [...sectionHead(`財報（Yahoo fundamentals，原幣 ${fc}）`, f?.asOf ? `最新季度期末 ${f.asOf}` : "本輪未取得財報時間序列"), rowBox([tile("營收 YoY", p1(f?.revYoy ?? null), f?.revBasis === "Q" ? "最近一季對去年同季" : f?.revBasis === "FY" ? "最近財年" : undefined), tile("毛利率", p1(f?.gm ?? null, false)), tile("營益率", p1(f?.om ?? null))]), rowBox([tile("淨利率", p1(f?.nm ?? null)), tile("FCF 率", p1(f?.fcfm ?? null)), tile("股數年增", p1(f?.sharesYoy ?? null))]), labelValue("市值（股價×最新股數）", f?.mcap ? big(f.mcap, eq.ccy) : "缺資料（股數或幣別不一致，不推估）")]),
    ...(tw ? [...sectionHead("台灣官方資料（TWSE／TPEx OpenAPI）", tw.revMonth ? `月營收資料年月 ${tw.revMonth}` : "證交所／櫃買中心公開資料"), rowBox([tile("本益比", n2(tw.pe)), tile("股價淨值比", n2(tw.pb)), tile("殖利率", pp(tw.yieldPct))]), uiText([`月營收 YoY ${pp(tw.revYoYPct) ?? "缺"}`, `MoM ${pp(tw.revMoMPct) ?? "缺"}`, `累計 YoY ${pp(tw.ytdYoYPct) ?? "缺"}`, ...(tw.grossPct === null ? [] : [`毛利率 ${tw.grossPct}%`]), ...(tw.opMarginPct === null ? [] : [`營益率 ${tw.opMarginPct}%`])].join("｜"), "xs", T.subtle)] : []),
    ...sectionHead(etf ? "ETF 原生觀察" : "Serenity 快篩（4 柱）", scr.verdict), ...scr.lines.map(l => uiText(l, "xs")), ...(meta.evicted?.archetype ? [footnote(`封存原型：${archetypeZh(meta.evicted.archetype)}`)] : []), ...(meta.evicted?.falsifier ? [footnote(`觀察與證偽：${meta.evicted.falsifier}`)] : []),
    ...(adr || tx || par || meta.sealedNote ? [divider(), ...(adr ? [footnote(`美國 ADR：${adr.adr}（1 ADR＝${adr.ratio} 股）；期權以 ADR 掛牌鏈顯示`)] : []), ...(par ? [footnote(`ADR 平價價差 ${pp(par.parityPct)}（${par.adr} USD ${px(par.adrPriceUsd!)} 對 ${par.local} ${par.localCcy} ${px(par.localPrice!)}×${par.ratio}÷${px(par.localPerUsd!)}；ECB／Yahoo 匯率）`)] : []), ...(tx ? [footnote(`期交所個股選擇權：${tx}（每日收盤 EOD 統計）`)] : []), ...(meta.sealedNote ? [footnote(meta.sealedNote)] : [])] : [])];
  const header = hdrBox([rowBox([chip(marketLabel(eq.sym)), uiText(eq.exch || "即時公開報價", "xs", T.headerMuted, { gravity: "center", flex: 1 })], { spacing: "md" }),
    rowBox([uiBox([uiText(eq.sym, "xl", T.headerText, { weight: "bold" }), uiText(meta.zh ?? eq.name ?? "名稱未提供", "xs", T.headerMuted)], { flex: 3, spacing: "xs" }),
    uiBox([uiText(`${eq.ccy} ${px(eq.px)}`, "lg", T.headerText, { weight: "bold", align: "end" }), uiText(`收盤 ${eq.date}`, "xxs", T.headerSubtle, { align: "end" }), ...(d1 ? [uiBox([chip(d1, T.paper, signColor(d1))], { layout: "horizontal", justifyContent: "flex-end" })] : [])],
    { flex: 2, spacing: "xs" })], { spacing: "md" })], { spacing: "md" });
  return flexCarousel(shortAltText(`${eq.sym} 即時公開資料｜${eq.ccy} ${px(eq.px)}｜非投資建議`), [bubble(header, paperBox(body, { spacing: "sm" }), footBox([rowBox([detailsButton("查期權", `${eq.sym} 期權`), detailsButton("每月期權", `${eq.sym} 每月期權`)]), rowBox([menuAction("Top20", "Top20"), menuAction("選單", "選單")]), disclosureLine([eq.exch.includes("官方") ? `${eq.exch}（公開資料）` : "延遲公開報價（Yahoo Finance，非官方）", "日收盤，非即時", "非投資建議"])]))]);
}

// ================= Live options: Yahoo chain → covered call / CSP / collar =================
interface YahooSession { cookie: string; crumb: string }
const newSession = async (f: Fetch): Promise<YahooSession | null> => {
  const r1 = await getRaw("https://fc.yahoo.com/", f), raw = (r1?.headers as Headers & { getSetCookie?: () => string[] } | undefined)?.getSetCookie?.() ?? [r1?.headers.get("set-cookie") ?? ""]; void r1?.body?.cancel().catch(() => {});
  const cookie = raw.flatMap(c => c.split(/,(?=\s*[A-Za-z0-9_]+=)/)).map(c => c.split(";")[0]!.trim()).filter(c => /^[A-Za-z0-9_]+=[^;\s]+$/.test(c)).join("; "); if (!cookie) return null;
  const r2 = await getRaw("https://query2.finance.yahoo.com/v1/test/getcrumb", f, { cookie }), crumb = r2 && r2.status === 200 ? (await r2.text().catch(() => "")).trim() : ""; return /^[A-Za-z0-9./_\-]{5,40}$/.test(crumb) ? { cookie, crumb } : null;
};
// fresh=true (after a 401/403) skips the cache read and overwrites the entry, so later queries reuse the new crumb.
const yahooSession = (f: Fetch, fresh = false) => cached<YahooSession>("https://query2.finance.yahoo.com/v1/test/getcrumb", 900, () => newSession(f), undefined, fresh);
const chainUrl = (sym: string, crumb: string, date?: number) => `https://query2.finance.yahoo.com/v7/finance/options/${encodeURIComponent(sym)}?crumb=${encodeURIComponent(crumb)}${date ? `&date=${date}` : ""}`;
interface Leg { strike: number; bid: number; ask: number; mid: number; iv: number; delta: number; basis: "QUOTE_IMPLIED" | "QUOTED_IV"; oi: number | null; vol: number | null }
const sellLimit = (l: Leg) => Math.max(l.bid, Math.floor(l.mid * 100 + 1e-9) / 100), buyLimit = (l: Leg) => Math.min(l.ask, Math.ceil(l.mid * 100 - 1e-9) / 100), nearest = (legs: Leg[], lo: number, hi: number, target: number) => legs.filter(l => l.delta >= lo && l.delta <= hi).sort((a, b) => Math.abs(a.delta - target) - Math.abs(b.delta - target))[0];
/** Builds the same cycle shape the sealed publisher emits, so one renderer and one rights gate serve both paths. */
export async function liveOptionCycle(env: GlobalLiveEnv, sym: string, period: "weekly" | "monthly", fetchFn?: Fetch): Promise<CoveredCallCycle | null> {
  const f = fetcher(env, fetchFn), s = sym.toUpperCase(); if (!f || !/^[A-Z][A-Z0-9.\-]{0,9}$/.test(s) || suffixOf(s)) return null; const now = Date.now(), today = exchangeDate(now, "US");
  return cached<CoveredCallCycle>(`https://query2.finance.yahoo.com/v7/finance/options/${encodeURIComponent(s)}?period=${period}&day=${today}`, 900, async () => {
    let sess = await yahooSession(f); if (!sess) return null; const rf = (await macroRegime({ fetchFn: f }).catch(() => null))?.riskFreeRate ?? 0.04; // live 13W T-bill, 4% only when unavailable
    const chainJson = async (date?: number): Promise<any> => { for (let i = 0; sess; i++) { const res = await getRaw(chainUrl(s, sess.crumb, date), f, { cookie: sess.cookie }); if ((res?.status !== 401 && res?.status !== 403) || i) return readJson(res); void res?.body?.cancel().catch(() => {}); sess = await yahooSession(f, true); } return null; };
    const first = await chainJson(), r0 = first?.optionChain?.result?.[0], spot = r0?.quote?.regularMarketPrice;
    if (!isRecord(r0) || !positiveNum(spot) || r0.quote?.currency !== "USD" || !Array.isArray(r0.expirationDates)) return null;
    const dte = (e: number) => Math.round((e * 1000 - dayUtcMs(today)!) / 86_400_000), exps = (r0.expirationDates as unknown[]).filter((e): e is number => isFiniteNum(e) && dte(e) >= 0 && (dte(e) > 0 || expiryDayOpen(now, "US")));
    const pick = period === "weekly" ? exps.filter(e => dte(e) <= 14).sort((a, b) => a - b)[0] : (exps.filter(e => dte(e) >= 7 && dte(e) <= 60 && isThirdFriday(new Date(e * 1000).toISOString().slice(0, 10))).sort((a, b) => Math.abs(dte(a) - 30) - Math.abs(dte(b) - 30))[0] ?? exps.filter(e => dte(e) >= 20 && dte(e) <= 60).sort((a, b) => Math.abs(dte(a) - 30) - Math.abs(dte(b) - 30))[0]);
    if (pick === undefined) return null; const days = dte(pick), years = Math.max(days, 1) / 365, chain = (r0.options?.[0]?.expirationDate === pick ? r0 : (await chainJson(pick))?.optionChain?.result?.[0])?.options?.[0]; if (!isRecord(chain)) return null;
    const legs = (rows: unknown, put: boolean): Leg[] => (Array.isArray(rows) ? rows : []).flatMap((o: any) => { const bid = o?.bid, ask = o?.ask, k = o?.strike; if (!positiveNum(bid) || !positiveNum(ask) || ask < bid || !positiveNum(k) || (put ? k >= spot : k <= spot)) return [];
      const m = (bid + ask) / 2; if ((ask - bid) / m > 0.5) return []; const iv = impliedVol(m, spot, k, years, put, rf), basis = iv ? "QUOTE_IMPLIED" as const : "QUOTED_IV" as const, sigma = iv ?? (isFiniteNum(o.impliedVolatility) && o.impliedVolatility > 0.01 ? o.impliedVolatility : null),
      d = sigma ? bsPriceDelta(spot, k, years, sigma, put, rf)?.[1] : undefined; return d === undefined ? [] : [{ strike: k, bid, ask, mid: m, iv: sigma!, delta: Number(d.toFixed(3)), basis, oi: isFiniteNum(o.openInterest) ? o.openInterest : null, vol: isFiniteNum(o.volume) ? o.volume : null }]; });
    const calls = legs(chain.calls, false), puts = legs(chain.puts, true), leg = (l: Leg, buy = false): StrategyLeg & { bid: number; ask: number } => ({ strike: l.strike, bid: l.bid, ask: l.ask, limit_price: buy ? buyLimit(l) : sellLimit(l), delta: l.delta, delta_basis: l.basis }), ann = (p: number) => p * 365 / Math.max(days, 1);
    const cc = (l: Leg, role: CoveredCallSuggestion["role"]): CoveredCallSuggestion => { const lim = sellLimit(l); return { ...leg(l), role, mid: l.mid, premium_per_contract: lim * 100, period_yield: lim / spot, annualized_yield: ann(lim / spot), upside_to_strike: l.strike / spot - 1, iv: l.iv, oi: l.oi, volume: l.vol, spread_pct: (l.ask - l.bid) / l.mid }; };
    const hi = nearest(calls, 0.05, 0.2, 0.2), bal = nearest(calls.filter(l => !hi || l.strike < hi.strike), 0.25, 0.35, 0.3), c1 = nearest(puts, 0.2, 0.3, 0.2), c2 = nearest(puts.filter(l => !c1 || l.strike > c1.strike), 0.2, 0.3, 0.3), pp = nearest(puts, 0.05, 0.25, 0.15), k1 = nearest(calls, 0.2, 0.3, 0.2), k2 = nearest(calls.filter(l => !k1 || l.strike < k1.strike), 0.2, 0.3, 0.3);
    const csp = ([[c1, "CONSERVATIVE"], [c2, "BALANCED"]] as const).flatMap(([l, role]) => l ? [l] : []).map((l, i) => { const lim = sellLimit(l); return { ...leg(l), role: i ? "BALANCED" as const : "CONSERVATIVE" as const, premium_per_contract: lim * 100, cash_required: l.strike * 100, annualized_yield: ann(lim / l.strike), breakeven: l.strike - lim, downside_buffer: 1 - l.strike / spot }; });
    const put = pp ? leg(pp, true) : null, collar = put ? [k1, k2].filter(Boolean).map((l, i) => { const call = leg(l!), net = call.limit_price - put.limit_price; return { role: i ? "BALANCED" as const : "CONSERVATIVE" as const, call, net_premium_per_share: net, max_loss_per_share: spot - put.strike - net, max_gain_per_share: call.strike - spot + net, break_even: spot - net, worst_case_net_per_share: call.bid - put.ask }; }) : [];
    const cycle: CoveredCallCycle = { ticker: s, strategy: "COVERED_CALL", expiry: new Date(pick * 1000).toISOString().slice(0, 10), dte: days, spot, currency: "USD", multiplier: 100, quote_basis: "delayed", timestamp: new Date(now).toISOString(),
      source: "Yahoo Finance option chain (unofficial, delayed)", provenance: `https://finance.yahoo.com/quote/${encodeURIComponent(s)}/options`, rights_status: "operator_accepted_unlicensed", provider_id: "yahoo_finance_option_chain", jurisdiction: "US", venue: "US_LISTED_OPTIONS",
      instrument_kind: "equity_option", publication_scope: "public_line_quote", delta_model: "E1|Q,0,-|Q,0,-", suggestions: ([[hi, "HIGH_STRIKE"], [bal, "BALANCED"]] as const).flatMap(([l, role]) => l ? [cc(l, role)] : []),
      strategies: { ...(hi || bal ? {} : { cc: { unavailable: "即時鏈無 Delta 0.05–0.35 的價外買權雙邊報價" } }), csp: csp.length ? { suggestions: csp } : { unavailable: "即時鏈無 Delta 0.20–0.30 的價外賣權雙邊報價" }, collar: collar.length && put ? { put, items: collar } : { unavailable: "即時鏈無可組成領口的保護賣權與買權" } } };
    return cycle.suggestions.length || csp.length || collar.length ? cycle : null;
  });
}

// ================= TAIFEX EOD (sealed v213:taifex-eod:v1) + historical-volatility fallback =================
const TAIFEX_KEY = "v213:taifex-eod:v1", TAIFEX_ATTRIBUTION = "資料來源：臺灣期貨交易所 選擇權每日交易行情（政府資料開放授權條款-第1版）；依原始開放資料再製，未獲資料提供機關背書。";
interface TaifexSummary { code: string; date: string; month: string; callOi: number; putOi: number; callVol: number; putVol: number; topCall: number[]; topPut: number[]; topOnly?: true }
/** Sealed v213-taifex-eod-v1 (scripts/v342_sec_seal.py taifex_eod_lazy): symbols[sym] = { contract, expiries: [{ e, c, p }] } nearest first, c/p = top-OI [strike, settlement, oi, vol]. */
const taifexSealedSummary = (doc: Record<string, unknown>, code: string): TaifexSummary | null => {
  const sym = Object.values(doc.symbols as Record<string, unknown>).find(s => isRecord(s) && String(s.contract).toUpperCase() === code) as Record<string, any> | undefined, exp = Array.isArray(sym?.expiries) ? sym.expiries[0] : undefined; if (!isRecord(exp)) return null;
  const legs = (side: unknown) => (Array.isArray(side) ? side : []).filter((r): r is number[] => Array.isArray(r) && r.length === 4 && positiveNum(r[0])), top = (rs: number[][]) => [...rs].sort((a, b) => (isFiniteNum(b[2]) ? b[2] : 0) - (isFiniteNum(a[2]) ? a[2] : 0)), c = top(legs(exp.c)), p = top(legs(exp.p)), sum = (rs: number[][], i: number) => rs.reduce((a, r) => a + (isFiniteNum(r[i]) ? r[i]! : 0), 0);
  return c.length || p.length ? { code, date: String(doc.trade_date ?? ""), month: String(exp.e ?? ""), callOi: sum(c, 2), putOi: sum(p, 2), callVol: sum(c, 3), putVol: sum(p, 3), topCall: c.slice(0, 3).map(r => r[0]!), topPut: p.slice(0, 3).map(r => r[0]!), topOnly: true } : null;
};
/** Regular-session rows only: TAIFEX open interest is not additive across sessions. Accepts the sealed v1 schema and the legacy `items` row list. */
export async function taifexEodSummary(view: PublicSnapshotView, code: string): Promise<TaifexSummary | null> {
  const norm = code.toUpperCase(); if (view.integrity !== "sealed" || !view.hasSealedObject?.(TAIFEX_KEY)) return null; const doc = await view.json<unknown>([TAIFEX_KEY]).catch(() => null);
  if (isRecord(doc) && doc.schema === "v213-taifex-eod-v1" && isRecord(doc.symbols)) return taifexSealedSummary(doc, norm);
  const items = isRecord(doc) && Array.isArray(doc.items) ? doc.items : Array.isArray(doc) ? doc : [];
  const rows = items.filter((r: unknown): r is Record<string, any> => isRecord(r) && String(r.contract_code).toUpperCase() === norm && (r.trading_session ?? "REGULAR") === "REGULAR" && /^\d{6}/.test(String(r.contract_month_week)) && positiveNum(Number(r.strike))); if (!rows.length) return null;
  const month = rows.map(r => String(r.contract_month_week)).sort()[0]!, cur = rows.filter(r => r.contract_month_week === month), side = (k: string) => cur.filter(r => String(r.option_type).toLowerCase().startsWith(k)), sum = (rs: Record<string, any>[], f: string) => rs.reduce((a, r) => a + (isFiniteNum(Number(r[f])) ? Number(r[f]) : 0), 0), top = (rs: Record<string, any>[]) => [...rs].sort((a, b) => Number(b.open_interest_contracts ?? 0) - Number(a.open_interest_contracts ?? 0)).slice(0, 3).map(r => Number(r.strike));
  const calls = side("c"), puts = side("p"); return { code: norm, date: String(cur[0]!.trade_date ?? ""), month, callOi: sum(calls, "open_interest_contracts"), putOi: sum(puts, "open_interest_contracts"), callVol: sum(calls, "volume_contracts"), putVol: sum(puts, "volume_contracts"), topCall: top(calls), topPut: top(puts) };
}
const taifexLines = (t: TaifexSummary, sym: string) => [`期交所個股選擇權 ${t.code}（${sym}）｜交易日 ${t.date || "未提供"}｜最近月份 ${t.month}`, `${t.topOnly ? "（前幾大未平倉履約價合計）" : ""}買權 OI ${t.callOi.toLocaleString("en-US")}／成交 ${t.callVol.toLocaleString("en-US")} 口｜賣權 OI ${t.putOi.toLocaleString("en-US")}／成交 ${t.putVol.toLocaleString("en-US")} 口｜P/C OI 比 ${t.callOi ? (t.putOi / t.callOi).toFixed(2) : "未定"}`, `未平倉最多履約價：買權 ${t.topCall.join("、") || "無"}｜賣權 ${t.topPut.join("、") || "無"}`, "每日收盤統計（EOD），非即時報價、不可執行；一般盤，OI 不跨盤別加總。", TAIFEX_ATTRIBUTION];
interface HvSource { ccy: string; spot: number; hv20: number | null; hv60: number | null; date: string; sealed?: V349Hv }
export const hvBandLines = (h: HvSource): string[] => { if (h.sealed) return [hvText(h.sealed, 7), hvText(h.sealed, 30)]; const band = (days: number, hv: number | null, tag: string) => { if (hv === null) return `${days} 日 ±1σ：${tag} 缺資料`; const m = hv * Math.sqrt(days / 365); return `${days} 日 ±1σ（${tag} ${(hv * 100).toFixed(1)}%）：${h.ccy} ${px(h.spot * Math.exp(-m))}～${px(h.spot * Math.exp(m))}（±${(m * 100).toFixed(1)}%）`; }; return [band(7, h.hv20, "HV20"), band(30, h.hv60, "HV60"), `現價 ${h.ccy} ${px(h.spot)}（${h.date} 收盤）`]; };
async function hvSource(env: GlobalLiveEnv, view: PublicSnapshotView, sym: string, fetchFn?: Fetch): Promise<HvSource | null> {
  const eq = await fetchLiveGlobalEquity(env, sym, fetchFn, false).catch(() => null); if (eq && (eq.hv20 !== null || eq.hv60 !== null)) return { ccy: eq.ccy, spot: eq.px, hv20: eq.hv20, hv60: eq.hv60, date: eq.date };
  if (!view.hasSealedObject?.(VM_COMPANY_DEEP_KEY)) return null; const op = parseV351CompanyDeepFor(await view.json<unknown>([VM_COMPANY_DEEP_KEY]).catch(() => null), sym)?.op, hv = op?.v ?? (op?.w?.[0] === "hv" ? op.w as V349Hv : op?.m?.[0] === "hv" ? op.m as V349Hv : undefined); return hv ? { ccy: hv[4], spot: hv[3], hv20: null, hv60: null, date: "", sealed: hv } : null;
}
const hvBubble = (sym: string, h: HvSource, head: string, extra: string[] = []) => bubble(hdrBox([uiText("歷史波動率推估（非掛牌期權報價）", "xs", T.headerMuted), uiText(`${sym}｜${head}`, "lg", T.headerText, { weight: "bold" })]), paperBox([noticeBanner("info", "價格區間推估，不是期權報價", `原幣 ${h.ccy}；以日收盤對數報酬年化，±1σ 約涵蓋 68% 情境，不保證`), ...hvBandLines(h).map(l => uiText(l, "sm", T.ink, { weight: "bold" })), ...extra.map(l => uiText(l, "xs", T.muted))], { spacing: "sm" }), footBox([rowBox([menuAction("期權教學", "期權教學"), menuAction("選單", "選單")]), disclosureLine(["歷史波動率推估（非掛牌期權報價）", "非投資建議、不下單"])]));

const listedCard = (alt: string, kicker: string, title: string, lines: string[], h: HvSource | null, disclose: string): LineOutboundMessage[] => flexCarousel(shortAltText(alt), [bubble(hdrBox([uiText(kicker, "xs", T.headerMuted), uiText(title, "lg", T.headerText, { weight: "bold" })]), paperBox([...lines.map((l, i) => uiText(l, i ? "xs" : "sm", i ? T.muted : T.ink, i ? {} : { weight: "bold" })),
  ...(h ? [...sectionHead("歷史波動率推估（非掛牌期權報價）", `原幣 ${h.ccy}`), ...hvBandLines(h).map(l => uiText(l, "xs"))] : [])], { spacing: "sm" }), footBox([rowBox([menuAction("期權教學", "期權教學"), menuAction("選單", "選單")]), disclosureLine([disclose, "非投資建議、不下單"])]))]);
/** Nearest listed ASX expiry: OI totals, P/C, top-OI strikes and the near-the-money call/put quotes. */
export const asxLines = (legs: AsxLeg[], spot: N, now: number): string[] | null => {
  const exp = legs.map(l => l.expiry).filter(e => e >= new Date(now).toISOString().slice(0, 10)).sort()[0], cur = legs.filter(l => l.expiry === exp), c = cur.filter(l => l.type === "call"), p = cur.filter(l => l.type === "put"), oi = (ls: AsxLeg[]) => ls.reduce((a, l) => a + (l.oi ?? 0), 0); if (!exp) return null;
  const top = (ls: AsxLeg[]) => [...ls].sort((a, b) => (b.oi ?? 0) - (a.oi ?? 0)).slice(0, 3).map(l => l.strike).join("、") || "無", atm = (ls: AsxLeg[]) => { const l = spot === null ? undefined : [...ls].sort((a, b) => Math.abs(a.strike - spot) - Math.abs(b.strike - spot))[0]; return l ? `${l.strike}（買 ${l.bid ?? "缺"}／賣 ${l.ask ?? "缺"}／成交 ${l.last ?? "缺"}）` : "缺"; };
  return [`最近到期 ${exp}｜每口 ${cur.find(l => l.size)?.size ?? "未提供"} 股`, `買權 OI ${oi(c).toLocaleString("en-US")}｜賣權 OI ${oi(p).toLocaleString("en-US")}｜P/C OI 比 ${oi(c) ? (oi(p) / oi(c)).toFixed(2) : "未定"}`, `未平倉最多履約價：買權 ${top(c)}｜賣權 ${top(p)}`, `近價平買權 ${atm(c)}｜近價平賣權 ${atm(p)}`, "資料來源：ASX 延遲公開端點（Markit Digital，非官方授權、操作者核准顯示）；非即時報價、不可執行。"];
};

/** Option quote router: sealed KV → ASX listed (.AX) → live Yahoo (US/ADR) → TAIFEX EOD (Taiwan) → native-currency HV bands. */
export async function resolveGlobalOptionsLive(env: GlobalLiveEnv, req: OptionQuoteRequest, fetchFn?: Fetch): Promise<LineOutboundMessage[]> {
  const view = await pinPublicSnapshot(env), now = Date.now(), res = await resolveGlobalSymbol(env, view, req.typed, fetchFn), done = (m: LineOutboundMessage[]) => (req.isText ? flexToText(m) : m).slice(0, 5);
  if (res && "choices" in res) return choicesMessage(res); const sym = res?.sym ?? req.typed.toUpperCase(), adr = adrRoute(sym), tx = taifexCode(sym), target = adr?.adr ?? sym, keys = optionTickerKeys(target);
  let period = req.period, label = req.label, note: string | null = null, look = await loadOptionCycle(view, keys, period, now, V342_OPTIONS_MAX_AGE_MS);
  if (look.status === "PERIOD_UNAVAILABLE" && !req.explicit && period === "weekly") { const mo = await loadOptionCycle(view, keys, "monthly", now, V342_OPTIONS_MAX_AGE_MS); if (mo.status === "FOUND") { look = mo; period = "monthly"; label = "每月期權（本檔無週選）"; note = "本檔本輪無每週期權，以下自動顯示最近每月期權觀察。"; } }
  const head: LineOutboundMessage[] = [...(adr ? [{ type: "text", text: adrNote(adr) } as const] : []), ...(note ? [{ type: "text", text: note } as const] : [])], eod = tx ? await taifexEodSummary(view, tx).catch(() => null) : null, eodMsg: LineOutboundMessage[] = eod && adr ? [{ type: "text", text: taifexLines(eod, sym).join("\n") }] : [];
  if (look.status === "FOUND") return done([...head, ...buildCoveredCallMessages(look.quote, label), ...eodMsg]);
  const ax = /^([A-Z0-9]{1,6})\.AX$/.exec(sym)?.[1], fx = fetcher(env, fetchFn), asx = ax && fx ? await asxOptionChain(ax, { fetchFn: fx }).catch(() => null) : null, hAsx = asx ? await hvSource(env, view, sym, fetchFn) : null, asxL = asx ? asxLines(asx, hAsx?.spot ?? null, now) : null;
  if (asxL) return done(listedCard(`${sym} ASX 掛牌期權摘要`, "ASX 官方掛牌個股期權 · 延遲公開資料", `${sym}｜${ax}`, asxL, hAsx, "ASX 延遲報價、非即時、不可執行"));
  const live = suffixOf(target) ? null : await liveOptionCycle(env, target, period, fetchFn).catch(() => null) ?? (period === "weekly" && !req.explicit ? await liveOptionCycle(env, target, "monthly", fetchFn).catch(() => null) : null);
  if (live && admitPublicOption(live, now).ok) return done([{ type: "text", text: `${target} 延遲公開報價（即時查詢快取），非投資建議、不下單。${adr ? `1 ADR = ${adr.ratio} 股 ${sym}。` : ""}` } as LineOutboundMessage, ...(adr ? [{ type: "text", text: adrNote(adr) } as const] : []), ...buildCoveredCallMessages(live, live.dte > 14 && period === "weekly" ? "每月期權（本檔無週選）" : label), ...eodMsg].slice(0, 5));
  const sealedWhy = look.status === "PERIOD_UNAVAILABLE" ? (look.strategyReasons ? `備兌買權：${look.strategyReasons.cc}\n現金擔保賣權：${look.strategyReasons.csp}\n領口策略：${look.strategyReasons.collar}` : look.unavailable ?? `本輪封存資料沒有 ${target} 的${period === "weekly" ? "每週" : "每月"}期權觀察。`) : OPTION_STATUS_ZH[look.status] ?? "本輪封存期權資料未收錄此標的。";
  const h = await hvSource(env, view, sym, fetchFn), mkt = suffixOf(sym), scheme = mkt ? MARKET_SUFFIX_SCHEMES[mkt]! : null, why = adr ? `${adrNote(adr)}${sealedWhy}` : scheme && scheme.market !== "SWEDEN" ? uncoveredReason(sym, scheme.market, scheme.exchangeName) : sealedWhy;
  if (tx && !adr) { const lines = eod ? taifexLines(eod, sym) : [`期交所列有個股選擇權 ${tx}；本輪封存未含期交所每日收盤（EOD）資料。`, TAIFEX_ATTRIBUTION]; return done(listedCard(`${sym} 期交所選擇權 EOD｜TWD 歷史波動區間`, "期交所個股選擇權 · 每日收盤統計", `${sym}｜${tx}`, lines, h, "EOD 統計非即時報價、不可執行")); }
  if (h) return done([...optionsUnavailableReport(sym, period, why, true), ...flexCarousel(shortAltText(`${sym} 歷史波動率推估（非掛牌期權報價）`), [hvBubble(sym, h, period === "weekly" ? "7 日／30 日 ±1σ" : "30 日 ±1σ", eod ? taifexLines(eod, sym) : [])])]);
  return done([...head, ...optionsUnavailableReport(sym, period, why, Boolean(mkt))]);
}
