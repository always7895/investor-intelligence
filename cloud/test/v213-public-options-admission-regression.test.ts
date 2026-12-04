import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import catalog from "../../config/public-options-provider-candidates.json";
import { processAuthorizedLineEvent } from "../src/v213/v342-line";
import { buildCoveredCallMessages, validateCoveredCallCycle } from "../src/v213/covered-call";
import { normalizeCompanyName } from "../src/v213/global-identity";
import { identityNameBucket } from "../src/v213/identity-shards";
import { loadDetailedOptionObservation } from "../src/v213/market-observations";
import { admitPublicOption, OPTION_RIGHTS_NOT_ADMITTED, OptionRightsNotAdmittedError } from "../src/v213/public-options-admission";
import { pinPublicSnapshot } from "../src/v213/public-snapshot";
import { syntheticCalls } from "./synthetic-coherent-options";
import { lacksAll } from "./helpers/flex-assert";
import { sealReportEnv } from "./helpers/v342-world-helper";

const RUN = "20260927T040000Z-abcdefabcde3", FIXED_NOW = new Date("2026-09-30T12:00:00.000Z").getTime(), stamp = new Date(FIXED_NOW - 30 * 60_000).toISOString().replace(/\.\d{3}Z$/, "Z");
const expiry = new Date(FIXED_NOW + 16 * 86400_000).toISOString().slice(0, 10), weeklyExpiry = new Date(FIXED_NOW + 7 * 86400_000).toISOString().slice(0, 10);
const FEEDS = [{ id: "twse-listed", url: "https://openapi.twse.com.tw/v1/opendata/t187ap03_L", retrieved_at: stamp, sha256: "c".repeat(64), rows: 1 }];
const TSM_MONTHLY = { ticker: "TSM", strategy: "COVERED_CALL", expiry, dte: 16, spot: 300, currency: "USD", multiplier: 100, quote_basis: "delayed", timestamp: stamp, source: "Yahoo Finance option chain (unofficial, delayed)", provenance: "https://finance.yahoo.com/quote/TSM/options", rights_status: "unadmitted_third_party", ...syntheticCalls(300, 16, 330) };
const tier = TSM_MONTHLY.suggestions[0]!, QUOTE_MARKERS = [tier.strike.toFixed(2), `$${tier.limit_price}`, `OI ${tier.oi}`, `成交量 ${tier.volume}`, "中價"];
const DENIED = { ok: false, reason: OPTION_RIGHTS_NOT_ADMITTED }, providers = (catalog as unknown as { providers: Array<Record<string, unknown>> }).providers;
async function sealedEnv(style: "text" | "flex" = "text") {
  const shard = (bucket: string, rows: unknown[]) => ({ schema: "v213-identity-shard-v2", kind: "symbol", bucket, generated_at: stamp, feeds: FEEDS, rows });
  const nvdaMonthly = { ...structuredClone(TSM_MONTHLY), ticker: "NVDA" }, nvdaWeekly = { ...structuredClone(nvdaMonthly), dte: 7, expiry: weeklyExpiry, ...syntheticCalls(300, 7, 330) };
  const lazy: Record<string, unknown> = {
    "v213:identity:v2:sym:2": shard("2", [["2330", "TWSE", "TAIWAN", "Taiwan", "Taiwan Semiconductor Manufacturing", null, "COMMON_STOCK", "TWD", 0, ["台積電", "TWSE"]]]),
    "v213:identity:v2:sym:N": shard("N", [["NVDA", "NASDAQ", "US", "United States", "NVIDIA Corp", null, "COMMON_STOCK", "USD", 0, ["輝達", "ZHWIKI"]]]),
    "v213:quotes:v1": { schema: "v213-quotes-v1", generated_at: stamp, quotes: { "2330.TW": { symbol: "2330.TW", price: 1500, previous_close: 1490, change_pct: 0.0067, currency: "TWD", asof: stamp, source: "Yahoo Finance (unofficial, delayed)", source_url: "https://finance.yahoo.com/quote/2330.TW" } } },
    "v213:options:v2": { schema: "v213-options-v2", generated_at: stamp, options: { TSM: { monthly: structuredClone(TSM_MONTHLY) }, NVDA: { weekly: nvdaWeekly, monthly: nvdaMonthly } } },
  };
  for (const [name, bucket, symbol, venue] of [[normalizeCompanyName("台積電"), "2", "2330", "TWSE"], [normalizeCompanyName("輝達"), "N", "NVDA", "NASDAQ"]]) {
    const key = `v213:identity:v2:name:${identityNameBucket(name!)}`; ((lazy[key] ??= { schema: "v213-identity-shard-v2", kind: "name", bucket: String(identityNameBucket(name!)), generated_at: stamp, rows: [] }) as { rows: unknown[] }).rows.push([name, bucket, symbol, venue]);
  }
  return sealReportEnv(RUN, { stamp: new Date(FIXED_NOW - 60_000).toISOString().replace(/\.\d{3}Z$/, "Z"), lazy, env: { V213_LINE_PRESENTATION: style } });
}
async function actualReply(env: any, command: string) {
  let messages: any[] = [];
  const network = vi.fn(async (url: string, init: RequestInit) => { if (url !== "https://api.line.me/v2/bot/message/reply") throw new Error("NETWORK_FORBIDDEN"); messages = JSON.parse(String(init.body)).messages; return new Response("{}", { status: 200 }); });
  vi.stubGlobal("fetch", network);
  await processAuthorizedLineEvent({ ...env, LINE_CHANNEL_SECRET: "SYNTHETIC_NOT_REAL", LINE_CHANNEL_ACCESS_TOKEN: "SYNTHETIC_NOT_REAL", CURRENT_PUBLIC_DATA_ENABLED: "true" },
    { waitUntil() { throw new Error("MODEL_JOB_FORBIDDEN"); } } as any, { type: "message", replyToken: "SYNTHETIC_REPLY", timestamp: FIXED_NOW, message: { id: "SYNTHETIC_MESSAGE", type: "text", text: command } }, "SYNTHETIC_TENANT");
  expect(network).toHaveBeenCalledTimes(1); return JSON.stringify(messages);
}
const expectDeniedWithoutQuote = (reply: string) => { expect(reply).toContain("期權資料未通過公開驗收"); lacksAll(reply, QUOTE_MARKERS); };
afterEach(() => vi.unstubAllGlobals()); beforeEach(() => { vi.setSystemTime(FIXED_NOW); });
describe("OPTIONS_TEST_POLICY1 real catalog: public options rights NONE", () => {
  it("uses the real, unmocked predicate and a catalog whose only enabled provider is the pinned operator-accepted one", () => {
    expect(vi.isMockFunction(admitPublicOption)).toBe(false); const enabled = providers.filter(p => p.runtime_enabled === true || p.line_quote_eligible === true);
    for (const p of enabled) { expect(["yahoo_finance_option_chain", "nasdaq_nordic_option_chain", "nasdaq_public_option_chain"]).toContain(p.id); expect(p.rights_status).toBe("operator_accepted_unlicensed"); }
    expect((catalog as unknown as { production_quote_provider_selected: unknown }).production_quote_provider_selected).toBe(enabled.length > 0); expect(providers.length).toBeGreaterThan(0);
  });
  it("denies a structurally valid cycle whatever rights label or claimed identity the payload carries", () => {
    const cycle = validateCoveredCallCycle(structuredClone(TSM_MONTHLY), FIXED_NOW, stamp, "monthly"); expect(cycle).not.toBeNull();
    expect(admitPublicOption(cycle, FIXED_NOW)).toEqual(DENIED); expect(admitPublicOption({ ...cycle, rights_status: "reviewed_public_access", admission_status: "ADMITTED" }, FIXED_NOW)).toEqual(DENIED);
    const scope = { jurisdiction: "US", venue: "SYNTHETIC", instrument_kind: "equity_option", quote_basis: "delayed", publication_scope: "public_line_quote" };
    for (const id of [...providers.map(p => String(p.id)), "synthetic-test-only-not-in-catalog"]) expect(admitPublicOption({ ...cycle, ...scope, provider_id: id }, FIXED_NOW)).toEqual(DENIED);
  });
  it("the renderer refuses independently with the typed rights error in text and flex", () => {
    const cycle = validateCoveredCallCycle(structuredClone(TSM_MONTHLY), FIXED_NOW, stamp, "monthly")!; expect(cycle).not.toBeNull();
    for (const style of ["text", "flex"] as const) expect(() => buildCoveredCallMessages(cycle, "每月期權", style)).toThrow(OptionRightsNotAdmittedError);
  });
  it("the loader reports RIGHTS_NOT_ADMITTED for a valid sealed row and returns no quote", async () => {
    const detailed = await loadDetailedOptionObservation(await pinPublicSnapshot(await sealedEnv() as never), "TSM", "monthly", FIXED_NOW);
    expect(detailed.status).toBe("RIGHTS_NOT_ADMITTED"); expect((detailed as { quote?: unknown }).quote).toBeUndefined();
  });
  for (const style of ["text", "flex"] as const) {
    it(`${style}: direct ticker and covered-call aliases show the rights denial and no quote value`, async () => { const env = await sealedEnv(style); for (const cmd of ["TSM 每月期權", "NVDA 期權指引", "NVDA covered call", "NVDA monthly covered call", "NVDA 每週期權"]) expectDeniedWithoutQuote(await actualReply(env, cmd)); });
    it(`${style}: the TSMC -> TSM ADR route shows the rights denial and no quote value`, async () => { const env = await sealedEnv(style); for (const cmd of ["TSMC 每月期權", "台積電 每月期權"]) expectDeniedWithoutQuote(await actualReply(env, cmd)); });
  }
});
