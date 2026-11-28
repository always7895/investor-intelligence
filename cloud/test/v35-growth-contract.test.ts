// F12 (R1): the v3.4.5 Worker (git ref cf0727b) must still parse the eager Top20 report that v3.4.6 seals with the new
// revenue_trend_basis / quarterly_coverage fields. Separate file so the 2a slice carries it without the 2b view-model tests.
import { execFileSync } from "node:child_process";
import { mkdirSync, rmSync } from "node:fs";
import { resolve } from "node:path";
import { beforeAll, afterAll, describe, expect, it } from "vitest";

const REF_DIR = resolve(__dirname, ".ref-v345-growth");
let parseGrowthRef: (input: unknown) => unknown;

beforeAll(async () => {
  rmSync(REF_DIR, { recursive: true, force: true }); mkdirSync(REF_DIR, { recursive: true });
  execFileSync("git", ["archive", "--format=tar", "-o", resolve(REF_DIR, "ref.tar"), "cf0727b", "cloud/src", "config"], { cwd: resolve(__dirname, "../..") });
  execFileSync("tar", ["-xf", "ref.tar"], { cwd: REF_DIR });
  parseGrowthRef = (await import(/* @vite-ignore */ resolve(REF_DIR, "cloud/src/v213/v342-sec-growth.ts"))).parseV342SecGrowth;
});
afterAll(() => rmSync(REF_DIR, { recursive: true, force: true }));

describe("v3.4.5 <-> v3.4.6 eager report contract", () => {
  it("a v3.4.5 Worker still parses the eager Top20 report that carries revenue_trend_basis and quarterly_coverage (F12)", () => {
    const t = "2026-11-28T07:55:00Z", h = "d".repeat(64);
    const bound = Array.from({ length: 20 }, (_, i) => ({ ticker: "T" + i, state: "SEC_10K_TWO_YEAR_BOUND", research_layer_only: true, quote_state: "NO_QUOTE", price: null,
      sec_us_listing_identity_established: true, exchange: "NASDAQ", revenue_yoy: 0.2, net_income_margin: null, filed: "2026-08-01", period_end: "2026-06-30",
      source_acquired_at: t, source_sha256: h, accession_crosschecked: true, both_revenue_operands_sec_bound: true }));
    const unverified = Array.from({ length: 41 }, (_, i) => ({ ticker: "U" + i, state: "SEC_US_LISTING_IDENTITY_UNVERIFIED", research_layer_only: true, quote_state: "NO_QUOTE", price: null, sec_us_listing_identity_established: false }));
    const ranks = bound.map((r, i) => ({ rank: i + 1, ticker: r.ticker, score: 50, revenue_yoy: 0.2, annual_revenue_usd: 2e9, prior_annual_revenue_usd: 1.6e9, net_income_margin: null,
      original_layer: "L", filed: r.filed, period_end: r.period_end, source_acquired_at: t, source_sha256: h, both_revenue_operands_sec_bound: true, no_quote_branch_v1: true,
      no_quote_method: "B34_SEC_ONLY_EXPLICIT_NO_QUOTE_V1", price_state: "NO_QUOTE", last_price: null, quote_date: null, market_cap: null, long_term_return: null }));
    const report = { schema: "V342_SEC_GROWTH_TOP20_V2", method: "B34_SEC_ONLY_EXPLICIT_NO_QUOTE_V1", source: "V342_INSTALLED_SEC_REFRESH", qualification: "SEC_ACC_BOUND_SOURCE_QUALIFIED",
      publication_status: "QUALIFIED", published: true, generated_at: t, source_report_sha256: h, price_state: "NO_QUOTE", swedish_market_state: "PAUSED", guidance_state: "GUIDANCE_NOT_VERIFIED",
      owner_watchlist_inherited: false, model_calls: 0, options_scope: "OUT_OF_V342_FROZEN_B8_2",
      coverage: { scope: "US_SEC_ORIGINAL_13_LAYER_SCREENED_COHORT", frozen_industry_layer_count: 13, screened_symbol_count: 61, sec_listing_identity_count: 20, annual_two_period_sec_bound_count: 20,
        sec_identity_without_bound_annual_count: 0, unverified_sec_listing_identity_count: 41, typed_status_count: 61, ranked_count: 20, source_basis: "FROZEN_B8_2_13_LAYER_CAPTURERS_AND_SEC_EDGAR",
        sec_identity_retrieved_at: t, sec_annual_retrieved_at: t, latest_annual_filed_at: "2026-08-01", latest_annual_period_end: "2026-06-30",
        freshness_semantics: "SEC_ANNUAL_FILING_DATE_NOT_MARKET_QUOTE", swedish_status: "PAUSED_WITH_NO_APPROVED_PRICE" },
      universe: [...bound, ...unverified], ranks, records: ranks };
    expect(parseGrowthRef(report)).not.toBeNull();
    const next = { ...report, quarterly_coverage: { n: 37, of: 40 }, revenue_trend_basis: { T0: { quarter_end: "2026-09-30", yoy: 0.5, source_sha256: h } } };
    expect(parseGrowthRef(next)).not.toBeNull();
  });
});
