// Sealed delayed quotes and listed-option observations through the real LINE routes. Synthetic values only.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { parseQuery } from "../src/core";
import { identityNameBucket, identitySymbolBucket } from "../src/v213/identity-shards";
import { observationSymbol, optionTickerKeys, loadOptionObservation } from "../src/v213/market-observations";
import { pinPublicSnapshot } from "../src/v213/public-snapshot";
import { v213PublicLineAnswer } from "../src/v213/v342-public-answer";
import { MemoryKv } from "./fake-kv";
import { admitSyntheticTickers, resetAdmissionToReal } from "./synthetic-option-admission";
import { syntheticCalls } from "./synthetic-coherent-options";
import { hasAll } from "./helpers/flex-assert";
import { standardMonthlyFixture } from "./helpers/r2a-standard-monthly";
import { sealReportEnv } from "./helpers/v342-world-helper";

vi.mock("../src/v213/public-options-admission", async importOriginal => { const real = await importOriginal<typeof import("../src/v213/public-options-admission")>(); return { ...real, admitPublicOption: vi.fn(real.admitPublicOption) }; });
beforeEach(() => { resetAdmissionToReal(); });
const RUN = "20260926T030000Z-abcdefabcde0", FIXED_NOW = new Date("2026-09-28T12:00:00.000Z").getTime();
class TrackingMemoryKv extends MemoryKv { readKeys: string[] = []; override async get<T = string>(key: string, type?: "text" | "json"): Promise<T | string | null> { this.readKeys.push(key); return super.get<T>(key, type); } }
async function sealedEnv(opts: { nowMs?: number; observationGeneratedAt?: string; omitObservations?: boolean; withPriceShard?: boolean; legacyKvKeys?: Record<string, string>; kv?: MemoryKv } = {}) {
  const now = opts.nowMs ?? FIXED_NOW, stamp = new Date(now - 30 * 60_000).toISOString().replace(/\.\d{3}Z$/, "Z"), { expiry, dte } = standardMonthlyFixture(now), obsStamp = opts.observationGeneratedAt ?? stamp;
  const feed = [{ id: "nasdaq-stockholm-main", url: "https://api.nasdaq.com/api/nordic/screener/shares?category=MAIN_MARKET&tableonly=false&market=STO", retrieved_at: stamp, sha256: "c".repeat(64), rows: 1 }];
  const lazy: Record<string, unknown> = {
    [`v213:identity:v2:sym:${identitySymbolBucket("SIVE")}`]: { schema: "v213-identity-shard-v2", kind: "symbol", bucket: "S", generated_at: stamp, feeds: feed, rows: [["SIVE", "NASDAQ STOCKHOLM", "SWEDEN", "Sweden", "Sivers Semiconductors", null, "COMMON_STOCK", "SEK", 0]] },
    "v213:identity:v2:sym:A": { schema: "v213-identity-shard-v2", kind: "symbol", bucket: "A", generated_at: stamp, feeds: feed, rows: [] },
    [`v213:identity:v2:name:${identityNameBucket("sivers semiconductors")}`]: { schema: "v213-identity-shard-v2", kind: "name", bucket: String(identityNameBucket("sivers semiconductors")), generated_at: stamp, rows: [["sivers semiconductors", "S", "SIVE", "NASDAQ STOCKHOLM"]] },
  };
  if (!opts.omitObservations) {
    lazy["v213:quotes:v1"] = { schema: "v213-quotes-v1", generated_at: obsStamp, quotes: { "SIVE.ST": { symbol: "SIVE.ST", price: 32.78, previous_close: 31.5, change_pct: 0.0406, currency: "SEK", asof: obsStamp, source: "Yahoo Finance (unofficial, delayed)", source_url: "https://finance.yahoo.com/quote/SIVE.ST" } } };
    lazy["v213:options:v2"] = { schema: "v213-options-v2", generated_at: obsStamp, options: { "VOLV-B.ST": { weekly: { unavailable: "合成：VOLV-B 週期權無雙邊報價" } }, AZN: { weekly: { unavailable: "合成：美股 AZN 週期權" } }, "AZN.ST": { weekly: { unavailable: "合成：斯德哥爾摩 AZN 週期權" } }, SIVE: { weekly: { unavailable: "Nasdaq Stockholm 無本週或下週到期的上市期權" }, monthly: { ticker: "SIVE", strategy: "COVERED_CALL", expiry, dte, spot: 32.78, currency: "SEK", multiplier: 100, quote_basis: "delayed", timestamp: obsStamp, source: "Nasdaq Nordic option chain (exchange public web API, delayed)", provenance: "https://api.nasdaq.com/api/nordic/instruments/TX2540138/option-chain", rights_status: "candidate_local_review", ...syntheticCalls(32.78, dte, 62, 34) } } } };
  }
  if (opts.withPriceShard) lazy["v213:prices:v1:SWEDEN"] = { schema: "v213-price-shard-v1", market: "SWEDEN", generated_at: stamp, sources: [{ id: "nasdaq-stockholm-main", url: "https://api.nasdaq.com/api/nordic/screener/shares" }], rows: { SIVE: [35.50, 2.5, stamp.slice(0, 10), "SEK", 0] } };
  return sealReportEnv(RUN, { stamp: new Date(now - 60_000).toISOString().replace(/\.\d{3}Z$/, "Z"), lazy, legacy: opts.legacyKvKeys, kv: opts.kv });
}
describe("sealed market observations", () => {
  it("TESTFIX1 rights NONE: denies the sealed observation route without opt-in", async () => { const body = JSON.stringify(await v213PublicLineAnswer(await sealedEnv() as never, parseQuery("SIVE 每月期權"))); expect(body).toContain("期權資料未通過公開驗收"); expect(body).not.toContain("62.00 SEK"); });
  beforeEach(() => { vi.useFakeTimers(); vi.setSystemTime(FIXED_NOW); });
  afterEach(() => { vi.useRealTimers(); });
  it("maps listings to observation symbols", () => { for (const [inp, exp] of [[{ symbol: "SIVE", market: "SWEDEN", venue: "NASDAQ STOCKHOLM" }, "SIVE.ST"], [{ symbol: "5351", market: "TAIWAN", venue: "TPEX" }, "5351.TWO"], [{ symbol: "2330", market: "TAIWAN", venue: "TWSE" }, "2330.TW"], [{ symbol: "NVDA", market: "US", venue: "NASDAQ" }, "NVDA"], [{ symbol: "4062", market: "JAPAN", venue: "TSE" }, "4062.T"], [{ symbol: "005930", market: "KOREA", venue: "KRX" }, "005930.KS"], [{ symbol: "SOI", market: "EUROPE", venue: "EURONEXT PARIS" }, "SOI.PA"]] as const) expect(observationSymbol(inp)).toBe(exp); });
  it("answers SIVE monthly options with the SEK observation and weekly with the exchange reason", async () => {
    admitSyntheticTickers("SIVE"); const env = await sealedEnv(), monthly = (await v213PublicLineAnswer(env as never, parseQuery("SIVE 每月期權")) as { text: string }[])[0]!.text, tiers = syntheticCalls(32.78, standardMonthlyFixture(FIXED_NOW).dte, 62, 34).suggestions;
    hasAll(monthly, ["SIVE", "備兌買權建議", "62.00 SEK", `建議賣出限價 ${tiers[0]!.limit_price}`, `每股 ${tiers[1]!.limit_price.toFixed(2)} SEK`, `每口（100 股）權利金 ${tiers[1]!.premium_per_contract.toFixed(2)} SEK`, "Nasdaq Nordic"]);
    expect(monthly).not.toContain("UNAVAILABLE"); expect(JSON.stringify(await v213PublicLineAnswer(env as never, parseQuery("SIVE 每週期權")))).toContain("無本週或下週到期的上市期權");
  });
  it("maps typed and looked-up tickers to option keys", () => { for (const [k, exp] of [["SIVE.ST", ["SIVE.ST"]], ["volv b", ["VOLV-B", "VOLV-B.ST"]], ["BRK.B", ["BRK-B", "BRK-B.ST"]], ["BRK/B", ["BRK-B", "BRK-B.ST"]], ["AZN", ["AZN", "AZN.ST"]]] as const) expect(optionTickerKeys(k)).toEqual([...exp]); });
  it("renders original source, timestamp and prices when observation is within 6h", async () => {
    admitSyntheticTickers("SIVE"); const fixedStamp = new Date(FIXED_NOW - 5.5 * 3600_000).toISOString().replace(/\.\d{3}Z$/, "Z"), monthly = (await v213PublicLineAnswer(await sealedEnv({ observationGeneratedAt: fixedStamp }) as never, parseQuery("SIVE 每月期權")) as { text: string }[])[0]!.text, tiers = syntheticCalls(32.78, standardMonthlyFixture(FIXED_NOW).dte, 62, 34).suggestions;
    hasAll(monthly, ["62.00 SEK", `建議賣出限價 ${tiers[0]!.limit_price}`, `每股 ${tiers[1]!.limit_price.toFixed(2)} SEK`, `每口（100 股）權利金 ${tiers[1]!.premium_per_contract.toFixed(2)} SEK`, "Nasdaq Nordic", "09-28 14:30（台北）", "https://api.nasdaq.com/api/nordic/instruments/TX2540138/option-chain"]);
    expect(monthly).not.toContain(fixedStamp); expect(monthly).not.toContain("UNAVAILABLE");
  });
  it("exercises actual option route at exactly 6h boundary and 6h + 1s", async () => {
    admitSyntheticTickers("SIVE"); const env = await sealedEnv({ observationGeneratedAt: new Date(FIXED_NOW - 6 * 3600_000).toISOString().replace(/\.\d{3}Z$/, "Z") }), view = await pinPublicSnapshot(env as never), at6h = (await v213PublicLineAnswer(env as never, parseQuery("SIVE 每月期權")) as { text: string }[])[0]!.text;
    hasAll(at6h, ["62.00 SEK", `建議賣出限價 ${syntheticCalls(32.78, standardMonthlyFixture(FIXED_NOW).dte, 62, 34).suggestions[0]!.limit_price}`]); expect(at6h).not.toContain("OPTION_DATA_UNAVAILABLE");
    expect(((await loadOptionObservation(view, "SIVE", "monthly", FIXED_NOW)) as { quote: { suggestions: unknown[] } }).quote.suggestions).toHaveLength(2);
    vi.setSystemTime(FIXED_NOW + 1000); const past = JSON.stringify(await v213PublicLineAnswer(env as never, parseQuery("SIVE 每月期權")));
    expect(past).toContain("期權報價不可用"); expect(past).not.toContain("62.00 SEK"); expect(await loadOptionObservation(view, "SIVE", "monthly", FIXED_NOW + 1000)).toBeNull();
  });
  it("does not revive direct legacy keys or illicit fallback when option object is omitted after sealer expiry", async () => {
    const payload = JSON.stringify({ schema: "v213-options-v2", generated_at: new Date(FIXED_NOW - 60_000).toISOString().replace(/\.\d{3}Z$/, "Z"), options: { SIVE: { monthly: { ticker: "SIVE", strategy: "COVERED_CALL", ...standardMonthlyFixture(FIXED_NOW), spot: 32.78, currency: "SEK", multiplier: 100, quote_basis: "delayed", timestamp: "2026-09-28T11:59:00Z", source: "Illicit Direct Key Fallback", provenance: "https://example.com/illicit", rights_status: "candidate_local_review", ...syntheticCalls(32.78, standardMonthlyFixture(FIXED_NOW).dte, 99) } } } });
    const kv = new TrackingMemoryKv(), env = await sealedEnv({ kv, omitObservations: true, legacyKvKeys: { "v213:options:v2": payload, "options:latest": payload, latest_options: payload } });
    kv.readKeys = []; const ans = JSON.stringify(await v213PublicLineAnswer(env as never, parseQuery("SIVE 每月期權")));
    expect(ans).toContain("期權報價不可用"); expect(ans).not.toContain("Illicit Direct Key Fallback"); expect(ans).not.toContain("99.00 SEK");
    for (const k of ["v213:options:v2", "options:latest", "latest_options"]) expect(kv.readKeys).not.toContain(k);
  });
});
