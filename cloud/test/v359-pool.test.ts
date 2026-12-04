// v3.5.9 dynamic pool: 20..65 names and evicted symbol replies.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { parseQuery } from "../src/core";
import { pinPublicSnapshot as pin } from "../src/v213/public-snapshot";
import { parseV342SecGrowth, v342SecLineAnswer } from "../src/v213/v342-sec-growth";
import { loadSealedCompanyViewModelFor, loadSealedEvictedFor, VM_COMPANY_KEY } from "../src/v213/v345-view-models";
import { loadSealedLookup } from "../src/v213/v348-lookup";
import { hasAll } from "./helpers/flex-assert";
import { NOW, sealedEnvWithViewModels } from "./v345-vm-fixture";

const SHA = "a".repeat(64);
function report(n: number) {
  const universe: any[] = [], ranks: any[] = [];
  for (let i = 0; i < n; i++) {
    const ticker = `T${String(i).padStart(2, "0")}`;
    if (i < 20) {
      universe.push({ ticker, state: "SEC_10K_TWO_YEAR_BOUND", research_layer_only: true, quote_state: "NO_QUOTE", price: null, sec_us_listing_identity_established: true, exchange: "Nasdaq", revenue_yoy: 0.5, net_income_margin: 0.1, source_sha256: SHA, source_acquired_at: "2026-12-01T00:30:00Z", filed: "2026-10-09", period_end: "2026-09-03", accession_crosschecked: true, both_revenue_operands_sec_bound: true });
      ranks.push({ rank: i + 1, ticker, score: 80 - i, original_layer: "memory", revenue_yoy: 0.5, net_income_margin: 0.1, annual_revenue_usd: 2e9, prior_annual_revenue_usd: 1e9, filed: "2026-10-09", period_end: "2026-09-03", source_sha256: SHA, source_acquired_at: "2026-12-01T00:30:00Z", both_revenue_operands_sec_bound: true, no_quote_branch_v1: true, no_quote_method: "B34_SEC_ONLY_EXPLICIT_NO_QUOTE_V1", price_state: "NO_QUOTE", last_price: null, quote_date: null, market_cap: null, long_term_return: null });
    } else universe.push({ ticker, state: "SEC_US_LISTING_IDENTITY_UNVERIFIED", research_layer_only: true, quote_state: "NO_QUOTE", price: null, sec_us_listing_identity_established: false });
  }
  return {
    schema: "V342_SEC_GROWTH_TOP20_V2", method: "B34_SEC_ONLY_EXPLICIT_NO_QUOTE_V1", source: "V342_INSTALLED_SEC_REFRESH", qualification: "SEC_ACC_BOUND_SOURCE_QUALIFIED", publication_status: "QUALIFIED",
    published: true, generated_at: "2026-12-01T01:05:00Z", source_report_sha256: SHA, price_state: "NO_QUOTE", swedish_market_state: "PAUSED", guidance_state: "GUIDANCE_NOT_VERIFIED",
    owner_watchlist_inherited: false, model_calls: 0, options_scope: "OUT_OF_V342_FROZEN_B8_2", ranks, records: structuredClone(ranks), universe,
    coverage: { scope: "US_SEC_ORIGINAL_13_LAYER_SCREENED_COHORT", frozen_industry_layer_count: 14, screened_symbol_count: n, sec_listing_identity_count: 20, annual_two_period_sec_bound_count: 20, sec_identity_without_bound_annual_count: 0, unverified_sec_listing_identity_count: n - 20, typed_status_count: n, ranked_count: 20, source_basis: "FROZEN_B8_2_13_LAYER_CAPTURERS_AND_SEC_EDGAR", sec_identity_retrieved_at: "2026-12-01T00:30:00Z", sec_annual_retrieved_at: "2026-12-01T00:30:00Z", latest_annual_filed_at: "2026-10-09", latest_annual_period_end: "2026-09-03", freshness_semantics: "SEC_ANNUAL_FILING_DATE_NOT_MARKET_QUOTE", swedish_status: "PAUSED_WITH_NO_APPROVED_PRICE" },
  };
}
describe("v3.5.9 the Worker reads a pool of 20..65 names instead of 61", () => {
  it("accepts a 30-name pool (Top20 + 10 buffer) and the old 61", () => { for (const n of [30, 61, 20]) expect(parseV342SecGrowth(report(n))).not.toBeNull(); });
  it("still refuses a pool outside 20..65, a coverage count that disagrees with the universe, and a non-integer layer count", () => {
    expect(parseV342SecGrowth(report(19))).toBeNull(); expect(parseV342SecGrowth(report(66))).toBeNull();
    for (const k of ["screened_symbol_count", "typed_status_count", "frozen_industry_layer_count"] as const) { const bad: any = report(30); bad.coverage[k] = k === "frozen_industry_layer_count" ? 0 : k === "screened_symbol_count" ? 61 : 29; expect(parseV342SecGrowth(bad)).toBeNull(); }
  });
});
describe("v3.5.9 a symbol that left the pool", () => {
  beforeEach(() => { vi.useFakeTimers({ toFake: ["Date"] }); vi.setSystemTime(NOW); });
  afterEach(() => { vi.useRealTimers(); });
  const evictedEnv = async () => { const one: any = await ((await pin(await sealedEnvWithViewModels({}))) as any).json([VM_COMPANY_KEY]); return sealedEnvWithViewModels({ companyShards: [JSON.stringify({ ...one, evicted: { ZZZZ: { ev: "2026-11-25", rk: 28, v: 70.7, n: "TEST CORP" }, OLDX: { ev: "2026-11-01", rk: 5, v: 90 }, NORK: { ev: "2026-11-26" } } })] }); };
  const text = (out: any) => typeof out === "string" ? out : Array.isArray(out) ? out.map((m: any) => m.text ?? JSON.stringify(m)).join("\n") : "";
  it("answers with the day it left and its last sealed rank and value, no card and no price", async () => {
    const env = await evictedEnv(), out = text(await v342SecLineAnswer(env, parseQuery("ZZZZ")));
    hasAll(out, ["ZZZZ（TEST CORP）已於 2026-11-25 移出觀察池", "最後封存名次 28", "SEC 指標值 70.7"]); expect(out).not.toContain("SEC 公司分析");
    expect(text(await v342SecLineAnswer(env, parseQuery("NORK")))).toContain("已於 2026-11-26 移出觀察池");
  });
  it("after 14 days the existing not-found text answers", async () => { const out = text(await v342SecLineAnswer(await evictedEnv(), parseQuery("OLDX"))); expect(out).not.toContain("移出觀察池"); expect(out).toContain("UNKNOWN_SYMBOL"); });
  it("non-US evicted symbol in lk (cv: 0) still answers evicted and shares the single report digest across lookup/evicted/card", async () => {
    const lk = { v: 1, rows: [{ s: "000660.KS", a: ["SKHY"], n: "SK hynix", x: "KRX", c: "KRW", k: "KOREA", i: null, cv: 0, src: "REVIEWED" }, { s: "SIVE.ST", a: ["SIVE"], n: "Sivers Semiconductors", x: "Nasdaq Stockholm", c: "SEK", k: "SWEDEN", i: null, cv: 0, src: "REVIEWED" }] };
    const one: any = await ((await pin(await sealedEnvWithViewModels({ lk }))) as any).json([VM_COMPANY_KEY]), cards = { ...one.cards }; delete cards["000660.KS"]; delete cards["SIVE.ST"];
    const env = await sealedEnvWithViewModels({ lk, companyShards: [JSON.stringify({ ...one, cards, evicted: { "000660.KS": { ev: "2026-11-25", rk: 18, v: 74.2, n: "SK hynix" }, "SIVE.ST": { ev: "2026-11-25", rk: 25, v: 55.0, n: "Sivers Semiconductors" } } })] });
    for (const [q, exp] of [["SIVE.ST", "SIVE.ST（Sivers Semiconductors）已於 2026-11-25 移出觀察池"], ["Top20 公司 000660.KS", "000660.KS（SK hynix）已於 2026-11-25 移出觀察池"], ["000660.KS 詳情", "000660.KS（SK hynix）已於 2026-11-25 移出觀察池"]] as const) { const out = text(await v342SecLineAnswer(env, parseQuery(q))); expect(out).toContain(exp); expect(out).not.toContain("NOT_IN_SEALED_COHORT"); }
    const view = (await pin(env)) as any, digest = vi.spyOn(crypto.subtle, "digest");
    await loadSealedCompanyViewModelFor(view, "MU", NOW); await loadSealedEvictedFor(view, "000660.KS", NOW); await loadSealedLookup(view, "000660.KS", NOW);
    const big = digest.mock.calls.filter(c => (c[1] as ArrayBuffer | Uint8Array).byteLength > 20_000).length; digest.mockRestore(); expect(big).toBe(1);
  });
});
