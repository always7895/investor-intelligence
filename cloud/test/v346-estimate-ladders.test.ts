// v3.4.6 (2b): the estimate_ladders card block: validation (labels, no $ target text, percent only), rendering, and fail-soft drop.
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { assertLineMessages } from "../src/line-messages";
import {
  buildCompanyCardFromViewModel, estimateLines, parseEstimateLadders, parseV345CompanyViewModel, VM_COMPANY_SCHEMA,
} from "../src/v213/v345-view-models";

type Doc = Record<string, any>;
const blocks = JSON.parse(readFileSync(resolve(__dirname, "fixtures/v346-estimate-ladders.json"), "utf-8")) as Record<string, any>;
const SHA = "a".repeat(64);
const NOW = Date.parse("2026-11-27T01:05:00Z");
const clone = (v: unknown): any => JSON.parse(JSON.stringify(v));

function shardWith(block: unknown) {
  return {
    schema: VM_COMPANY_SCHEMA, generated_at: "2026-11-27T01:00:00Z", report_sha256: SHA, price_state: "NO_QUOTE",
    sec_annual_retrieved_at: "2026-11-27T00:55:00Z", shard_index: 0, shard_count: 1,
    cards: {
      MU: {
        ticker: "MU", state: "SEC_10K_TWO_YEAR_BOUND", price_state: "NO_QUOTE", has_option_card: false, option_shard: null, name_zh: null,
        rank: 3, score: 50, original_layer: "memory", annual_revenue_usd: 1e10, prior_annual_revenue_usd: 8e9, revenue_yoy: 0.2,
        net_income_margin: 0.1, filed: "2026-08-01", period_end: "2026-06-30", ...(block === undefined ? {} : { estimate_ladders: block }),
      },
    },
  };
}

describe("estimate_ladders block", () => {
  it("accepts every sealed fixture block, including a named no-data reason", () => {
    for (const b of Object.values(blocks)) expect(parseEstimateLadders(b)).not.toBeNull();
    expect(blocks.POET.rev.lv).toBeNull();
    expect(blocks.POET.rev.reason).toMatch(/\S/);
  });

  it("refuses a $ target, a mislabelled order level and an unordered scenario triple", () => {
    const withDollar = clone(blocks.MU); withDollar.px.label = "目標價 $120";
    expect(parseEstimateLadders(withDollar)).toBeNull();
    const l4 = Object.values(blocks).find(b => b.ord.lv === 4);
    const l5 = Object.values(blocks).find(b => b.ord.lv === 5)!;
    const badL5 = clone(l5); badL5.ord.label = "已簽約訂單預估";
    expect(parseEstimateLadders(badL5)).toBeNull();
    if (l4) { const badL4 = clone(l4); badL4.ord.label = "合約負債訂單"; expect(parseEstimateLadders(badL4)).toBeNull(); }
    const badRev = clone(blocks.MU); badRev.rev.label = "訂單推估";
    expect(parseEstimateLadders(badRev)).toBeNull();
    const unordered = clone(blocks.MU); unordered.px.h12 = [50, 10, 90];
    expect(parseEstimateLadders(unordered)).toBeNull();
  });

  it("renders method, as-of, band, n/N and percent only; never a $ or a price target", () => {
    const parsed = parseV345CompanyViewModel(shardWith(blocks.MU), SHA, NOW)!;
    expect(parsed.cards.MU!.estimate_ladders).toBeDefined();
    const text = JSON.stringify(estimateLines(parsed.cards.MU!.estimate_ladders!));
    for (const word of ["營收預估", "訂單預估", "股價成長預估", "as of", "回測 n=", "覆蓋 58/61", "僅百分比"]) expect(text).toContain(word);
    expect(text).not.toContain("$");
    const messages = buildCompanyCardFromViewModel(parsed, "MU")!;
    assertLineMessages(messages);
    const card = JSON.stringify(messages);
    expect(card).toContain("預估為方法推估，非實績，不提供目標價");
    expect(card).not.toContain("不提供目標價或預測");
  });

  it("shows the no-price variant and the reason of a name with no input", () => {
    const noPrice = Object.values(blocks).find(b => b.px.v === "無報價情境");
    if (noPrice) expect(JSON.stringify(estimateLines(noPrice as any))).toContain("無報價情境");
    expect(JSON.stringify(estimateLines(blocks.POET as any))).toContain("無預估：");
  });

  it("drops an invalid block instead of failing the card, and a v3.4.5 card without it is unchanged", () => {
    const bad = clone(blocks.MU); bad.px.h6 = [1, 2];
    const dropped = parseV345CompanyViewModel(shardWith(bad), SHA, NOW)!;
    expect(dropped).not.toBeNull();
    expect(dropped.cards.MU!.estimate_ladders).toBeUndefined();
    const plain = parseV345CompanyViewModel(shardWith(undefined), SHA, NOW)!;
    const card = JSON.stringify(buildCompanyCardFromViewModel(plain, "MU")!);
    expect(card).toContain("不提供目標價或預測");
    expect(card).not.toContain("預估（方法推估");
  });
});
