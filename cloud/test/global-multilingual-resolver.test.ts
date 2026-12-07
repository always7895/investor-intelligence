import { describe, expect, it, vi } from "vitest";
import * as G from "../src/v213/global-live";
import { parseOptionQuote } from "../src/v213/options-products";
import { fnv1a32 } from "../src/v213/shared-kit";
import { pinPublicSnapshot } from "../src/v213/snapshot-seal";
import { v342BareTickerToken, v342QueryKind } from "../src/v213/v342-sec-growth";
import { NOW, OPT_STAMP, asKv, chart, fakeFetch, kvOf, sealedStore, type Route } from "./test-harness";

const S = G.scoreEdgeSerenity, U = G.normalizeSubunitPrice, Q = (symbol: string, exchange: string) => ({ symbol, exchange, quoteType: "EQUITY" });
export const ROUTES: Route[] = [
  [/t187ap03_L/, [{ 公司代號: "6442", 公司簡稱: "光聖", 公司名稱: "光聖股份有限公司" }]], [/t187ap03_O/, [{ SecuritiesCompanyCode: "5274", CompanyAbbreviation: "信驊" }]],
  [/gsrsearch=%E6%9D%B1/, { query: { pages: [{ index: 2, langlinks: [{ title: "Tokyo" }] }, { index: 1, langlinks: [{ title: "Tokyo Electron Limited" }] }] } }],
  [/q=Tokyo%20Electron&/, { quotes: [Q("TOELY", "PNK"), Q("8035.T", "JPX")] }], [/q=VOLV-B&/, { quotes: [Q("VOLV-B.ST", "STO")] }],
  [/BWIBBU_ALL/, [{ Code: "2317" }, { Code: "2330", PEratio: "22.5", DividendYield: "1.6", PBratio: "6.1" }]],
  [/t187ap05_L/, [{ 公司代號: "2330", 資料年月: "11510", "營業收入-去年同月增減(%)": "35.2", "營業收入-上月比較增減(%)": "-3.1", "累計營業收入-前期比較增減(%)": "31.4" }]], [/t187ap17_L/, [{ 公司代號: "2330", "毛利率(%)": "59.1", "營業利益率(%)": "49.5" }]],
  [/api\.frankfurter\.dev\/v1\/latest\?from=USD/, { amount: 1, base: "USD", rates: { AUD: 1.5 } }],
  [/2330\.TW\?/, chart(1000, "TWD")], [/TSM\?/, chart(200)], [/TWD%3DX\?/, chart(32, "TWD")], [/BHP\.AX\?/, chart(45, "AUD")], [/BHP\?/, chart(60)], [/AZN\.L\?/, chart(14568, "GBp")], [/AZN\?/, chart(189.13)], [/GBP%3DX\?/, chart(0.77, "GBP")], [/%5EIRX\?/, chart(4.2)], [/%5EVIX\?/, chart(27)],
];
const net = (routes = ROUTES) => { const f = fakeFetch(routes); return { ...f, opts: { fetchFn: f.fn, cache: null } as G.EdgeOpts }; };
const R = (q: string, o = net().opts) => G.resolveMultilingualSymbol(q, o), L = (symbol: string, layer: string) => ({ symbol, layer });

describe("case-insensitive tickers and the uppercase-only English-word stoplist", () => {
  it.each([["tsm", "TSM"], ["mu", "MU"], ["amd", "AMD"], ["tm", "TM"], ["v", "V"], ["ko", "KO"], ["sive", "SIVE"], ["nvda", "NVDA"], ["aapl", "AAPL"], ["Sive.St", "SIVE.ST"], ["2330.tw", "2330.TW"], ["Asml.as", "ASML.AS"], ["BHP.AX", "BHP.AX"], ["005930.ks", "005930.KS"], ["abcdefghijklmno", "ABCDEFGHIJKLMNO"]])("bare %s", (raw, sym) => expect(v342BareTickerToken(raw)).toBe(sym));
  it("UPPERCASE NOW/ON/BE/ALL/IT/SO/HAS are tickers; lowercase or mixed case is chatter; pure chatter never is", () => {
    for (const t of ["NOW", "ON", "BE", "ALL", "IT", "SO", "HAS", "A"]) expect(v342BareTickerToken(t)).toBe(t);
    for (const t of ["now", "on", "be", "it", "so", "Now", "a", "i", "the", "you"]) expect(v342BareTickerToken(t)).toBeNull();
    for (const t of ["HELP", "hello", "THANKS", "2024", "hi there", "abcdefghijklmnop"]) expect(v342BareTickerToken(t)).toBeNull();
    for (const t of ["2330", "5274"]) expect(v342QueryKind({ normalized: t })).toMatchObject({ kind: "bare" }); for (const t of ["信驊", "元大台灣50"]) expect(v342QueryKind({ normalized: t })).toMatchObject({ kind: "name" });
    for (const c of ["台積電可以買嗎？", "請問大盤如何", "台積電".repeat(7)]) expect(v342QueryKind({ normalized: c })).toBeNull();
  });
});

describe("4-layer resolver: L1 aliases, L2 sealed identity, L3 TWSE/TPEx, L4 zh.wikipedia -> Yahoo", () => {
  it("L1 aliases need no network", async () => {
    const { calls, opts } = net();
    for (const [q, s] of [["川湖", "2059.TW"], ["輝達", "NVDA"], ["英伟达", "NVDA"], ["台积电", "2330.TW"], ["東京威力科創", "8035.T"], ["sive", "SIVE.ST"], ["思維", "SIVE.ST"], ["元大台灣50", "0050.TW"], ["必和必拓", "BHP.AX"]] as const) expect(await R(q, opts)).toEqual(L(s, "L1"));
    expect(calls).toEqual([]);
  });
  it("L2 sealed identity shards resolve names and codes; an unknown numeric code offers market choices", async () => {
    vi.useFakeTimers({ toFake: ["Date"] }); vi.setSystemTime(NOW);
    const norm = "合成矽晶", row = ["8888", "TWSE", "TAIWAN", "Taiwan", "Synthetic Silicon Corp", null, "COMMON_STOCK", "TWD", 0, ["合成矽晶", "TWSE"]], shard = (kind: string, bucket: string, rows: unknown[]) => ({ schema: "v213-identity-shard-v2", kind, bucket, generated_at: OPT_STAMP, feeds: [{ sha256: "c".repeat(64) }], rows });
    const view = await pinPublicSnapshot({ PUBLIC_CACHE: asKv(kvOf(await sealedStore({ "v213:identity:v2:sym:8": shard("symbol", "8", [row]), [`v213:identity:v2:name:${fnv1a32(norm) % 16}`]: shard("name", String(fnv1a32(norm) % 16), [[norm, "8", "8888", "TWSE"]]) }))) } as never), off = { V342_GLOBAL_LIVE_ENABLED: "false" } as never;
    expect(await G.resolveGlobalSymbol(off, view, "合成矽晶")).toEqual({ sym: "8888.TW", via: "identity", name: "合成矽晶" }); expect(await G.resolveGlobalSymbol(off, view, "8888")).toMatchObject({ sym: "8888.TW", via: "identity" });
    expect(await G.resolveGlobalSymbol(off, view, "7777")).toEqual({ choices: ["7777.TW", "7777.TWO", "7777.T", "7777.HK"], typed: "7777" }); expect(await G.resolveGlobalSymbol(off, view, "sive.st")).toEqual({ sym: "SIVE.ST", via: "suffix" }); vi.useRealTimers();
  });
  it("L3 official registers (t187ap03_L / mopsfin_t187ap03_O); L4 sends a research User-Agent to Wikipedia and no raw CJK or OTC lines to Yahoo", async () => {
    expect(await R("光聖股份有限公司")).toEqual(L("6442.TW", "L3")); expect(await R("5274")).toEqual(L("5274.TWO", "L3"));
    const { calls, opts } = net(); expect(await R("東京電子", opts)).toEqual(L("8035.T", "L4"));
    const wiki = calls.find(c => c.url.includes("zh.wikipedia.org"))!, yahoo = calls.find(c => c.url.includes("finance/search"))!;
    expect(wiki.headers["user-agent"]).toBe("InvestorIntelligence/6.0 (public-research)"); expect(yahoo.headers["user-agent"]).toMatch(/^Mozilla\//); expect(calls.filter(c => c.url.includes("finance/search")).every(c => !/%E[4-9]/.test(c.url))).toBe(true);
    expect(await R("volv-b")).toEqual(L("VOLV-B.ST", "L4")); expect(await R("不存在公司")).toBeNull(); expect(await R("光聖股份有限公司", {})).toBeNull();
  });
  it("the chat guard keeps conversational CJK away from every layer", async () => { const { calls, opts } = net(); for (const q of ["請問大盤如何", "台積電可以買嗎"]) expect(await R(q, opts)).toBeNull(); expect(calls).toEqual([]); });
  it("edge cache hit skips fetch", async () => {
    const store = new Map<string, Response>(), { calls, opts } = net(), cache = { match: async (r: Request) => store.get(r.url)?.clone(), put: async (r: Request, v: Response) => void store.set(r.url, v) } as unknown as Cache;
    for (let i = 0; i < 2; i++) expect(await R("volv-b", { ...opts, cache })).toEqual(L("VOLV-B.ST", "L4")); expect(calls.length).toBe(1);
  });
});

describe("prices, enrichment, ETF cards and adaptive Edge Serenity", () => {
  it("GBp/ZAc/ILA subunits normalise in the helper and the chart parser", () => {
    expect(U(4500, "GBp")).toEqual({ price: 45, currency: "GBP", normalizedFrom: "GBp" }); expect([U(1250, "ZAc"), U(300, "ILA")].map(x => [x.price, x.currency])).toEqual([[12.5, "ZAR"], [3, "ILS"]]);
    for (const c of ["GBP", "USD", "TWD", "SEK", "JPY"]) expect(U(45, c)).toEqual({ price: 45, currency: c });
    const ts = [1, 2, 3].map(d => d * 86_400); expect(G.parseChart({ chart: { result: [{ meta: { currency: "GBp", instrumentType: "EQUITY" }, timestamp: ts, indicators: { quote: [{ close: [14000, 14400, 14568] }] } }] } }, "AZN.L")).toMatchObject({ ccy: "GBP", px: 145.68, hi52: 145.68, lo52: 140, type: "EQUITY" });
  });
  it("TWSE official PE/PB/yield + monthly YoY, TWD=X ADR parity and dynamic ^IRX/^VIX regime", async () => {
    const e = (await G.fetchEdgeEnrichment("2330.tw", net().opts))!;
    expect(e.tw).toEqual({ pe: 22.5, pb: 6.1, yieldPct: 1.6, revYoYPct: 35.2, revMoMPct: -3.1, ytdYoYPct: 31.4, revMonth: "11510", grossPct: 59.1, opMarginPct: 49.5 });
    expect(e.adr).toMatchObject({ adr: "TSM", localCcy: "TWD", localPerUsd: 32 }); expect(e.adr!.parityPct).toBeCloseTo(28, 6); expect(e.macro).toEqual({ riskFreeRate: 0.042, vix: 27, volRegime: "elevated" });
    expect(await G.macroRegime(net([[/%5EIRX\?/, chart(3.1)], [/%5EVIX\?/, chart(12)]]).opts)).toMatchObject({ riskFreeRate: 0.031, vix: 12, volRegime: "calm" });
  });
  it("api.frankfurter.dev/v1 AUD parity; AZN ADR is 1:1 with pence normalised", async () => {
    const { calls, opts } = net(); expect((await G.fetchEdgeEnrichment("BHP.AX", opts))!.adr).toMatchObject({ localPerUsd: 1.5, parityPct: 0 }); expect(calls.some(c => c.url === "https://api.frankfurter.dev/v1/latest?from=USD")).toBe(true);
    const azn = (await G.fetchEdgeEnrichment("AZN", net().opts))!.adr!; expect(azn).toMatchObject({ local: "AZN.L", ratio: 1, localPrice: 145.68, localCcy: "GBP", localPerUsd: 0.77 }); expect(azn.parityPct).toBeCloseTo((189.13 / (145.68 / 0.77) - 1) * 100, 6);
  });
  it("live card: TW official block, ADR parity and an ETF-native card (0050.TW, SPY) without equity warnings", async () => {
    const edge = await G.fetchEdgeEnrichment("2330.TW", net().opts), eq = { sym: "2330.TW", name: null, ccy: "TWD", exch: "TWSE", px: 1000, date: "2026-12-04", d1: 0.01, r6: 0.2, r1: 0.5, r2: 0.3, hi52: 1100, lo52: 700, hv20: 0.3, hv60: 0.35, fin: null, type: "EQUITY", edge };
    const tw = JSON.stringify(G.buildLiveGlobalCompanyMessages(eq)); for (const t of ["台灣官方資料", "月營收資料年月 11510", "MoM -3.1%", "ADR 平價價差 +28.0%", "VIX 27.0（偏高）", "Serenity 快篩"]) expect(tw).toContain(t);
    for (const sym of ["SPY", "0050.TW"]) { const etf = JSON.stringify(G.buildLiveGlobalCompanyMessages({ ...eq, sym, ccy: "USD", type: "ETF", edge: null })); expect(etf).toContain("ETF 原生觀察"); for (const t of ["財報（Yahoo", "缺資料（不推估）", "稀釋否決", "稀釋警示"]) expect(etf).not.toContain(t); }
  });
  it("scoreEdgeSerenity: ETF path skips equity flags; dilution veto, warn and buyback adapt to the inputs", () => {
    expect(["0050.TW", "0056.TW", "SPY", "IWM", "EWT", "TSM"].map(s => G.isEtfQuote(s))).toEqual([true, true, true, true, true, false]); expect(G.isEtfQuote("ARKK", "ETF")).toBe(true);
    expect(S({ symbol: "0050.TW", sharesYoY: 0.3, price: 150, low52: 100, high52: 200, vix: 12 })).toMatchObject({ kind: "etf", flags: [], context: { pct52w: 0.5, vixRegime: "calm" } });
    const base = { symbol: "ACME", revenue: [100, 120, 150], operatingIncome: [10, 15, 22], netIncome: 20, fcf: 18 }; expect(S({ ...base, sharesYoY: 0.25 })).toMatchObject({ veto: true, score: 0, flags: ["DILUTION_VETO"] }); expect(S({ ...base, sharesYoY: 0.08 }).flags).toEqual(["DILUTION_WARN"]);
    const ok = S({ ...base, sharesYoY: -0.02 }); expect(ok).toMatchObject({ veto: false, archetype: "compounder", flags: ["BUYBACK_TAILWIND"], metrics: { cashConv: 0.9 } }); expect(ok.score).toBeGreaterThan(70);
  });
});

describe("option command parsing in any case", () => {
  it.each([["tsm 期權", "tsm", "weekly"], ["sive 期權", "sive", "weekly"], ["台積電 期權", "台積電", "weekly"], ["2454 期權", "2454", "weekly"], ["BHP.AX 期權", "BHP.AX", "weekly"], ["NVDA 每月期權", "NVDA", "monthly"], ["元大台灣50 期權", "元大台灣50", "weekly"], ["amd options", "amd", "weekly"]] as const)("%s", (raw, typed, period) => {
    expect(parseOptionQuote(raw)).toMatchObject({ typed, period }); expect(v342QueryKind({ normalized: raw })).toEqual({ kind: "options" });
  });
});

describe("resilience failover and resolved-alias fallback", () => {
  it("fails over query1 429 to query2; falls back to TWSE STOCK_DAY_ALL; never returns null for a resolved Chinese alias", async () => {
    const emptyKv = asKv(kvOf({})), siveOk = { chart: { result: [{ meta: { currency: "SEK", instrumentType: "EQUITY" }, timestamp: [1_780_000_000, 1_780_086_400], indicators: { quote: [{ close: [11.2, 11.46] }] } }] } };
    const failover = fakeFetch([[/^https:\/\/query1\.finance\.yahoo\.com\/v8\/finance\/chart\/SIVE\.ST/, {}, 429], [/^https:\/\/query2\.finance\.yahoo\.com\/v8\/finance\/chart\/SIVE\.ST/, siveOk], ...ROUTES]);
    const liveSive = await G.fetchLiveGlobalEquity({ PUBLIC_CACHE: emptyKv, V342_GLOBAL_LIVE_ENABLED: "true" } as never, "SIVE.ST", failover.fn, false);
    expect(liveSive).toMatchObject({ sym: "SIVE.ST", px: 11.46, ccy: "SEK" }); expect(failover.calls.some(c => c.url.startsWith("https://query2.finance.yahoo.com/"))).toBe(true);
    const twFallback = fakeFetch([[/v8\/finance\/chart\//, {}, 429], [/STOCK_DAY_ALL/, [{ Date: "1151204", Code: "2330", Name: "台積電", ClosingPrice: "1000.00", Change: "+10.00" }]], ...ROUTES]);
    const live2330 = await G.fetchLiveGlobalEquity({ PUBLIC_CACHE: emptyKv, V342_GLOBAL_LIVE_ENABLED: "true" } as never, "2330.TW", twFallback.fn);
    expect(live2330).toMatchObject({ sym: "2330.TW", ccy: "TWD", px: 1000, date: "2026-12-04" });
    const downEnv = { PUBLIC_CACHE: emptyKv, TENANT_PRIVATE_CACHE: emptyKv, EPHEMERAL_SECURITY_CACHE: emptyKv, V342_GLOBAL_LIVE_ENABLED: "false" } as never;
    const { v342SecLineAnswer } = await import("../src/v213/v342-sec-growth"); const { parseQuery } = await import("../src/v213/shared-kit");
    const ans = await v342SecLineAnswer(downEnv, parseQuery("台積電"));
    expect(Array.isArray(ans) && ans[0]?.type === "text" ? ans[0].text : "").toContain("台積電（2330.TW）");
  });
});

describe("Wave 1 C2: 5-digit and leveraged Taiwan ETF codes, uppercase AI", () => {
  it("00919 / 00631L route as bare symbols in any case; uppercase AI is a ticker, lowercase ai is chatter; years stay excluded", () => {
    for (const [raw, sym] of [["00919", "00919"], ["00631L", "00631L"], ["00631l", "00631L"], ["00919.tw", "00919.TW"], ["AI", "AI"]]) expect(v342BareTickerToken(raw!)).toBe(sym);
    for (const t of ["ai", "Ai", "2024", "1999"]) expect(v342BareTickerToken(t)).toBeNull(); for (const t of ["00919", "00631L", "AI"]) expect(v342QueryKind({ normalized: t })).toMatchObject({ kind: "bare" });
  });
  it("unresolved 5-digit / lettered codes offer Taiwan listings, not Hong Kong", async () => {
    const view = await pinPublicSnapshot({ PUBLIC_CACHE: asKv(kvOf({})) } as never), off = { V342_GLOBAL_LIVE_ENABLED: "false" } as never;
    expect(await G.resolveGlobalSymbol(off, view, "00919")).toEqual({ choices: ["00919.TW", "00919.TWO"], typed: "00919" }); expect(await G.resolveGlobalSymbol(off, view, "00631l")).toEqual({ choices: ["00631L.TW", "00631L.TWO"], typed: "00631L" });
    for (const hk of ["09988", "03690", "01299", "02318"]) expect(await G.resolveGlobalSymbol(off, view, hk)).toEqual({ choices: [`${hk}.HK`], typed: hk });
    expect(await G.resolveGlobalSymbol(off, view, "005930")).toEqual({ sym: "005930.KS", via: "numeric" }); expect(await G.resolveGlobalSymbol(off, view, "099990")).toEqual({ choices: ["099990.KS", "099990.KQ"], typed: "099990" });
  });
});
