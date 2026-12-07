import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { assertLineMessages } from "../src/line-messages";
import { liveOptionCycle, resolveGlobalOptionsLive, taifexEodSummary } from "../src/v213/global-live";
import { bsPriceDelta, buildOptionsCoverageMessages, loadOptionCycle, parseOptionQuote } from "../src/v213/options-products";
import { parseQuery } from "../src/v213/shared-kit";
import { parseObjectMember, pinPublicSnapshot, readSealedSnapshot, sealedHeader } from "../src/v213/snapshot-seal";
import { v342SecLineAnswer } from "../src/v213/v342-sec-growth";
import { NOW, OPT_STAMP, asKv, chart, fakeFetch, kvOf, optionsDoc, sealedStore, textOf, type Route } from "./test-harness";

const EXP = Date.parse("2026-11-27T00:00:00Z") / 1000, YEARS = 5 / 365, CRUMB_KEY = "https://query2.finance.yahoo.com/v1/test/getcrumb?__ii_cache=v6";
const leg = (spot: number, k: number, put: boolean) => { const [p] = bsPriceDelta(spot, k, YEARS, 0.5, put, 0.042)!; return { strike: k, bid: +(p * 0.97).toFixed(2), ask: +(p * 1.03).toFixed(2), openInterest: 900, volume: 120, impliedVolatility: 0.5 }; };
const chain = (spot: number) => ({ optionChain: { result: [{ quote: { regularMarketPrice: spot, currency: "USD" }, expirationDates: [EXP], options: [{ expirationDate: EXP, calls: [1.02, 1.04, 1.06, 1.08].map(m => leg(spot, Math.round(spot * m), false)), puts: [0.92, 0.94, 0.96, 0.98].map(m => leg(spot, Math.round(spot * m), true)) }] }] } });
const daily = (n: number, ccy: string) => { const t = Array.from({ length: n }, (_, i) => 1_780_000_000 + i * 86_400); return { chart: { result: [{ meta: { currency: ccy, instrumentType: "EQUITY" }, timestamp: t, indicators: { quote: [{ close: t.map((_, i) => 2500 * (1 + 0.02 * Math.sin(i))) }] } }] } }; };
const leg2 = (k: number, oi: number, bid: number) => ({ priceExercise: k, openInterest: oi, priceBid: bid, priceAsk: bid + 0.1, priceLast: bid, volume: 5, contractSize: 100, dateExpiry: "2099-01-21T00:00:00" });
const YAHOO: Route[] = [[/fc\.yahoo\.com/, new Response("", { headers: { "set-cookie": "A3=fresh-cookie; Path=/; Secure" } })], [/getcrumb/, "NEWCRUMB22"], [/v7\/finance\/options\/.*crumb=OLDCRUMB1/, {}, 401], [/v7\/finance\/options\/AMD/, chain(150)], [/v7\/finance\/options\/TSM/, chain(200)], [/%5EIRX/, chart(4.2)], [/%5EVIX/, chart(18)],
  [/markitdigital/, { data: { expiryGroups: { items: [{ exerciseGroups: [{ call: leg2(44, 120, 1.2), put: leg2(44, 300, 0.8) }, { call: leg2(48, 50, 0.3), put: { priceExercise: null } }] }] } } }], [/7203\.T\?/, daily(80, "JPY")]];
const TAIFEX = { items: ["DVO", "CDO"].flatMap(code => [["C", 1000, 500, 40], ["C", 1100, 900, 70], ["P", 900, 700, 30], ["P", 950, 100, 5]].map(([t, k, oi, v]) => ({ contract_code: code, trade_date: "2026-11-20", contract_month_week: "202612", strike: k, option_type: t === "C" ? "Call" : "Put", open_interest_contracts: oi, volume_contracts: v, trading_session: "REGULAR" }))).concat([{ contract_code: "DVO", trade_date: "2026-11-20", contract_month_week: "202612", strike: 1000, option_type: "Call", open_interest_contracts: 99_999, volume_contracts: 1, trading_session: "AFTER_HOURS" }]) };
const COVERAGE = { schema: "v213-options-coverage-v1", generated_at: OPT_STAMP, observed: [{ provider_id: "yahoo_finance_option_chain", jurisdiction: "US", venue: "US_LISTED_OPTIONS", instrument_kind: "equity_option", quote_basis: "delayed", publication_scope: "public_line_quote", quote_as_of_max: OPT_STAMP, cycle_count: 2, ticker_key_count: 2 }] };
const world = async (live = false) => { const f = fakeFetch(YAHOO); return { f, env: { PUBLIC_CACHE: asKv(kvOf(await sealedStore({ "v213:options:v2": optionsDoc(), "v213:taifex-eod:v1": TAIFEX, "v213:options-coverage:v1": COVERAGE }))), V342_GLOBAL_LIVE_ENABLED: live ? "true" : "false", GLOBAL_LIVE_FETCH: f.fn } as never }; };
const ask = async (env: unknown, q: string) => { const m = await v342SecLineAnswer(env as never, parseQuery(q)); assertLineMessages(m as never); return textOf(m); };
let store: Map<string, Response>;
beforeEach(() => { vi.useFakeTimers({ toFake: ["Date"] }); vi.setSystemTime(NOW); store = new Map(); vi.stubGlobal("caches", { default: { match: async (r: Request) => store.get(r.url)?.clone(), put: async (r: Request, v: Response) => void store.set(r.url, v) } }); });
afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers(); });

describe("sealed options", () => {
  it("NVDA monthly and SIVE.ST weekly are admitted; a weekly request falls back to the sealed monthly; unsealed or stale is refused", async () => {
    const { env } = await world(), view = await pinPublicSnapshot(env);
    expect(await loadOptionCycle(view, ["NVDA"], "monthly", NOW)).toMatchObject({ status: "FOUND", ticker: "NVDA" }); expect(await loadOptionCycle(view, ["SIVE.ST"], "weekly", NOW)).toMatchObject({ status: "FOUND" });
    expect(await loadOptionCycle(view, ["NVDA"], "monthly", NOW + 30 * 3600_000)).toMatchObject({ status: "DOCUMENT_STALE" }); expect(await loadOptionCycle(await pinPublicSnapshot({ PUBLIC_CACHE: asKv(kvOf({})) } as never), ["NVDA"], "monthly", NOW)).toEqual({ status: "SNAPSHOT_UNAVAILABLE" });
    const nvda = await ask(env, "NVDA 期權"); for (const s of ["本檔本輪無每週期權", "NVDA", "2026-12-18"]) expect(nvda).toContain(s);
    for (const q of ["sive 期權", "Sive.St 期權"]) { const t = await ask(env, q); expect(t).toContain("SIVE.ST"); expect(t).toContain("SEK"); }
  });
  it("global source/gap coverage (async) lists admitted rows from the seal and degrades without one", async () => {
    const { env } = await world(), cov = textOf(await buildOptionsCoverageMessages(await pinPublicSnapshot(env), NOW));
    for (const s of ["已准入的公開資料", "yahoo_finance_option_chain｜US/US_LISTED_OPTIONS｜2 個週期", "目錄宣告的來源"]) expect(cov).toContain(s); expect(await ask(env, "全球期權來源與缺口")).toContain("已准入的公開資料");
    expect(textOf(await buildOptionsCoverageMessages(await pinPublicSnapshot({ PUBLIC_CACHE: asKv(kvOf({})) } as never), NOW))).toContain("來源與缺口資訊暫不可用");
  });
  it("a fallback seal without v213:options* (vm, prices, taifex-eod kept) answers option queries as absent and never throws", async () => {
    const env = { PUBLIC_CACHE: asKv(kvOf(await sealedStore({ "v213:taifex-eod:v1": TAIFEX, "v213:prices:v1:US": { schema: "v213-price-shard-v1" } }))), V342_GLOBAL_LIVE_ENABLED: "false" } as never, view = await pinPublicSnapshot(env);
    expect(await loadOptionCycle(view, ["NVDA"], "monthly", NOW)).toEqual({ status: "DOCUMENT_ABSENT" }); expect(await ask(env, "NVDA 期權")).toContain("當輪已封存快照不含期權物件"); expect(await ask(env, "全球期權來源與缺口")).toContain("不含來源與缺口物件");
  });
});

describe("live and fallback option routes", () => {
  it("Yahoo crumb 401 retries once, then overwrites the edge-cached crumb so the next symbol reuses it", async () => {
    const { f, env } = await world(true); store.set(CRUMB_KEY, new Response(JSON.stringify({ cookie: "A3=old", crumb: "OLDCRUMB1" })));
    const amd = await liveOptionCycle(env, "AMD", "weekly", f.fn); expect(amd).toMatchObject({ ticker: "AMD", expiry: "2026-11-27", dte: 5, provider_id: "yahoo_finance_option_chain" }); expect(amd!.suggestions.length).toBeGreaterThan(0);
    expect(await store.get(CRUMB_KEY)!.clone().json()).toEqual({ cookie: "A3=fresh-cookie", crumb: "NEWCRUMB22" });
    const before = f.calls.length; expect(await liveOptionCycle(env, "TSM", "weekly", f.fn)).not.toBeNull(); const after = f.calls.slice(before).map(c => c.url);
    expect(after.some(u => u.includes("getcrumb") || u.includes("fc.yahoo.com") || u.includes("OLDCRUMB1"))).toBe(false); expect(f.calls.filter(c => c.url.includes("OLDCRUMB1"))).toHaveLength(1);
  });
  it("amd options / tsm 期權 answer from the live chain; 台積電 期權 routes to the TSM ADR with its ratio", async () => {
    const { env } = await world(true); store.set(CRUMB_KEY, new Response(JSON.stringify({ cookie: "A3=c", crumb: "NEWCRUMB22" })));
    expect(await ask(env, "amd options")).toContain("AMD 延遲公開報價（即時查詢快取）"); const tsm = await ask(env, "台積電 期權");
    for (const s of ["TSM 延遲公開報價", "1 ADR = 5 股 2330.TW", "期交所個股選擇權 CDO（2330.TW）"]) expect(tsm).toContain(s); expect(await ask(env, "tsm 期權")).toContain("TSM 延遲公開報價");
  });
  it("ASX .AX uses the official listed chain (expiryGroups.items[].exerciseGroups[])", async () => {
    const { f, env } = await world(true), t = textOf(await resolveGlobalOptionsLive(env, parseOptionQuote("BHP.AX 期權")!, f.fn));
    for (const s of ["ASX 官方掛牌個股期權", "最近到期 2099-01-21", "P/C OI 比 1.76"]) expect(t).toContain(s);
  });
  it("TAIFEX EOD is regular-session only (2454 期權 -> DVO); 元大台灣50 has no TAIFEX listing; others fall back to native HV20/HV60 bands", async () => {
    const { env } = await world(), view = await pinPublicSnapshot(env);
    expect(await taifexEodSummary(view, "DVO")).toEqual({ code: "DVO", date: "2026-11-20", month: "202612", callOi: 1400, putOi: 800, callVol: 110, putVol: 35, topCall: [1100, 1000], topPut: [900, 950] });
    const tw = await ask(env, "2454 期權"); for (const s of ["期交所個股選擇權 DVO（2454.TW）", "P/C OI 比 0.57", "非即時報價"]) expect(tw).toContain(s);
    expect(await ask(env, "元大台灣50 期權")).toContain("期交所未列有此股個股選擇權");
    const live = await world(true), jp = await ask(live.env, "7203.T 期權"); for (const s of ["歷史波動率推估（非掛牌期權報價）", "HV20", "HV60", "JPY"]) expect(jp).toContain(s);
  });
});

describe("Wave 1 C2: TAIFEX sealed v1 format and 10 ms CPU seal reads", () => {
  const V1 = { schema: "v213-taifex-eod-v1", trade_date: "2026-11-20", generated_at: OPT_STAMP, feed_type: "END_OF_DAY", session: "REGULAR", executable_quote: false, attribution: {}, symbols: { "2454.TW": { contract: "DVO", expiries: [{ e: "202612", c: [[1100, 12.5, 900, 70], [1000, 40, 500, 40]], p: [[900, 8, 700, 30], [950, null, 100, 5]] }, { e: "202701", c: [[1200, 5, 9999, 1]], p: [] }] } } };
  it("taifexEodSummary reads the Python v213-taifex-eod-v1 seal (nearest expiry, [strike, settlement, oi, vol]) as well as legacy items", async () => {
    const env = { PUBLIC_CACHE: asKv(kvOf(await sealedStore({ "v213:taifex-eod:v1": V1 }))), V342_GLOBAL_LIVE_ENABLED: "false" } as never, view = await pinPublicSnapshot(env);
    expect(await taifexEodSummary(view, "DVO")).toEqual({ code: "DVO", date: "2026-11-20", month: "202612", callOi: 1400, putOi: 800, callVol: 110, putVol: 35, topCall: [1100, 1000], topPut: [900, 950], topOnly: true });
    expect(await taifexEodSummary(view, "CDO")).toBeNull(); const tw = await ask(env, "2454 期權"); for (const s of ["期交所個股選擇權 DVO（2454.TW）", "交易日 2026-11-20", "前幾大未平倉履約價合計", "P/C OI 比 0.57"]) expect(tw).toContain(s);
    expect((await taifexEodSummary(await pinPublicSnapshot((await world()).env), "DVO"))?.topOnly).toBeUndefined();
    expect(await taifexEodSummary(await pinPublicSnapshot((await world()).env), "dvo")).toMatchObject({ code: "DVO", callOi: 1400, topCall: [1100, 1000] }); expect(await taifexEodSummary(view, "dvo")).toMatchObject({ code: "DVO", topOnly: true });
    const wide = { ...V1, symbols: { "2454.TW": { contract: "DVO", expiries: [{ e: "202612", c: [[1000, 1, 10, 1], [1100, 1, 900, 2], [1200, 1, 50, 3], [1300, 1, 500, 4]], p: [] }] } } }, wv = await pinPublicSnapshot({ PUBLIC_CACHE: asKv(kvOf(await sealedStore({ "v213:taifex-eod:v1": wide }))) } as never);
    expect(await taifexEodSummary(wv, "DVO")).toMatchObject({ callOi: 1460, callVol: 10, topCall: [1100, 1300, 1200], topPut: [], putOi: 0 });
  });
  it("a SHA-256-sealed member lookup skips the whole-body JSON.parse; the unsealed path still validates it", () => {
    const text = JSON.stringify({ schema: "v213-options-v2", generated_at: OPT_STAMP, options: { NVDA: { a: 1 }, AMD: { b: 2 } } }), header = sealedHeader(text, "v213-options-v2", "options")!, spy = vi.spyOn(JSON, "parse"), whole = () => spy.mock.calls.filter(([s]) => s === text).length;
    try { expect(parseObjectMember(text, header, "AMD", "f".repeat(64))).toEqual({ b: 2 }); expect(whole()).toBe(0); expect(parseObjectMember(text, header, "AMD")).toEqual({ b: 2 }); expect(whole()).toBe(1); } finally { spy.mockRestore(); }
  });
  it("readSealedSnapshot fetches the eager objects in parallel and still verifies every digest", async () => {
    const kv = kvOf(await sealedStore()); let inflight = 0, peak = 0; const get = async (k: string) => { inflight++; peak = Math.max(peak, inflight); await Promise.resolve(); try { return await kv.get(k); } finally { inflight--; } };
    expect((await readSealedSnapshot((await kv.get("snapshot:current"))!, get)).objects.size).toBeGreaterThanOrEqual(13); expect(peak).toBeGreaterThan(1);
    const key = [...kv.values.keys()].find(k => k.endsWith(":scores:latest"))!; kv.values.set(key, kv.values.get(key)! + " "); await expect(readSealedSnapshot((await kv.get("snapshot:current"))!, get)).rejects.toThrow("V213_SNAPSHOT_SEAL_INVALID");
  });
});
