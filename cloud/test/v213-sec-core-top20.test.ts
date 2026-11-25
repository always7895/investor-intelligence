import { describe, it, expect } from "vitest";
import { existsSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { parseSecCoreCandidateTop20, formatSecCoreCandidateTop20 } from "../src/v213/sec-core-top20";

function fixture() {
  const records = Array.from({ length: 20 }, (_, i) => ({
    rank: i + 1, ticker: "T" + String.fromCharCode(65 + i) + "X", score: 70-i,
    revenue_yoy: 0.2, period_end: "2025-12-31", filed: "2026-02-01",
    source_sha256: "a".repeat(64), source_acquired_at: "2026-11-22T16:00:00Z",
    last_price: null, quote_date: null, price_state: "NO_QUOTE",
    swedish_market_state: "PAUSED", excluded_factors: ["price_momentum","price_valuation","price_liquidity"],
    factor_scores: { revenue_yoy: 60, revenue_scale: 40 },
  }));
  return {
    schema: "B32_SEC_CORE_TOP20_V1", qualification: "SEC_FACTS_ONLY_LOCAL_CANDIDATE_NOT_PUBLICATION_QUALIFIED",
    published: false, computed_at: "2026-11-22T16:10:00Z",
    price_status: "NO_QUOTE", swedish_status: "PAUSED",
    guidance_status: "GUIDANCE_NOT_VERIFIED", is_full_407_card_universe: false,
    cohort_only: true, ranks: records,
  };
}
describe("B32 SEC-only candidate presentation is fail-closed", () => {
  it("shows NO_QUOTE, PAUSED, filing vs calculated date and candid research boundary", () => {
    const data = fixture();
    expect(parseSecCoreCandidateTop20(data)).not.toBeNull();
    const zh = formatSecCoreCandidateTop20(data, "zh")!;
    expect(zh).toContain("NO_QUOTE");
    expect(zh).toContain("PAUSED");
    expect(zh).toContain("GUIDANCE_NOT_VERIFIED");
    expect(zh).toContain("尚未正式發布");
    expect(zh).toContain("申報 2026-02-01");
    const en = formatSecCoreCandidateTop20(data, "en")!;
    expect(en).toContain("not published");
    expect(en).toContain("Filing dates are not current stock prices.");
  });
  it("rejects a forged live-publication admission claim", () => {
    const x = fixture() as any;
    x.published = true;
    expect(parseSecCoreCandidateTop20(x)).toBeNull();
  });
  it("rejects injected stale price without quote provenance", () => {
    const x = fixture() as any;
    x.ranks[0].last_price = 42;
    expect(parseSecCoreCandidateTop20(x)).toBeNull();
  });
  it("rejects price factors silently put back into the rank", () => {
    const x = fixture() as any;
    x.ranks[0].factor_scores.price_momentum = 100;
    expect(parseSecCoreCandidateTop20(x)).toBeNull();
  });
  it("rejects undated facts and duplicate issuer rows", () => {
    const a = fixture() as any;
    a.ranks[0].filed = "2020-02-01";
    expect(parseSecCoreCandidateTop20(a)).toBeNull();
    const b = fixture() as any;
    b.ranks[0].ticker = b.ranks[1].ticker;
    expect(parseSecCoreCandidateTop20(b)).toBeNull();
  });
  it("rejects missing rows and unlicensed Swedish continuation", () => {
    const a = fixture() as any;
    a.ranks.pop();
    expect(parseSecCoreCandidateTop20(a)).toBeNull();
    const b = fixture() as any;
    b.swedish_status = "ACTIVE";
    expect(parseSecCoreCandidateTop20(b)).toBeNull();
  });
  it("rejects earlier seven-field report schema", () => {
    expect(parseSecCoreCandidateTop20({ schema: "v213-top20-report-v2", records:[] })).toBeNull();
  });
  it("checks the real SEC candidate in scratch when present", () => {
    const path = fileURLToPath(new URL("../../../run-data/top20-sec-core.json", import.meta.url));
    if (!existsSync(path)) return;
    const actual = JSON.parse(readFileSync(path, "utf8"));
    if (actual.schema === "B33_ORIGINAL_LAYER_SEC_CORE_TOP20_V1") {
      // B33 ranker is not the B32 price-free presentation schema; no silent fallback.
      expect(parseSecCoreCandidateTop20(actual)).toBeNull();
      return;
    }
    expect(parseSecCoreCandidateTop20(actual)).not.toBeNull();
    const message = formatSecCoreCandidateTop20(actual, "zh")!;
    expect(message).toContain("NO_QUOTE");
    expect(message).toContain("PAUSED");
    expect(message.length).toBeLessThan(4900);
  });
});
