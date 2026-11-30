// v3.4.6 (2b): the estimate_ladders card block: validation (labels, no $ target text, percent only), rendering, and fail-soft drop.
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { assertLineMessages } from "../src/line-messages";
import { localizeLineMessages } from "../src/v213/status-labels";
import {
  buildCompanyCardFromViewModel, buildTop20FlexFromViewModel, estimateLines, parseEstimateLadders, parseV345CompanyViewModel,
  parseV345Top20ViewModel, top20EstimateLine, VM_COMPANY_SCHEMA, VM_TOP20_SCHEMA,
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

  it("shows user-facing scope text, the withheld price reason and no raw method tag (F10, F11, F6)", () => {
    const proxied = clone(blocks.MU); proxied.rev.band = { pct: 12, n: 5, scope: "proxy_L3", h: "1Q" };
    const text = JSON.stringify(estimateLines(proxied));
    expect(text).toContain("借用趨勢法回測");
    expect(text).not.toContain("proxy_L3");
    const withheld = clone(blocks.MU); withheld.px = { v: null, reason: "超出模型可信範圍:基準12M超出-80%至+300%" };
    expect(parseEstimateLadders(withheld)).not.toBeNull();
    expect(JSON.stringify(estimateLines(withheld))).not.toContain("超出模型可信範圍");   // v3.5.4: the price ladder is not rendered at all
    const shard: any = shardWith(blocks.MU); shard.cards.MU.state = "SEC_IDENTITY_NO_BOUND_ANNUAL_FACTS"; shard.cards.MU.rank = null;
    const card = JSON.stringify(buildCompanyCardFromViewModel(parseV345CompanyViewModel(shard, SHA, NOW)!, "MU")!);
    expect(card).not.toContain("不產生推測訂單或價格");
    expect(card).toContain("下方為方法推估");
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

  it("v3.4.9 (11): L4 carries the 預收款/合約負債(不是訂單) label; a v3.4.8 seal's old L4 wording still parses; an order claim does not", () => {
    for (const label of ["預收款/合約負債(不是訂單)", "合約負債下限(非完整訂單)"]) {
      const b = clone(blocks.MU); b.ord = { ...b.ord, lv: 4, label };
      expect(parseEstimateLadders(b)).not.toBeNull();
    }
    const bad = clone(blocks.MU); bad.ord = { ...bad.ord, lv: 4, label: "預收款訂單" };
    expect(parseEstimateLadders(bad)).toBeNull();
  });

  it("renders method, as-of, band, n/N and percent only; never a $ or a price target", () => {
    const parsed = parseV345CompanyViewModel(shardWith(blocks.MU), SHA, NOW)!;
    expect(parsed.cards.MU!.estimate_ladders).toBeDefined();
    const text = JSON.stringify(estimateLines(parsed.cards.MU!.estimate_ladders!));
    for (const word of ["營收預估", "訂單預估", "as of", "回測 n=", "覆蓋 58/61"]) expect(text).toContain(word);
    for (const word of ["股價成長預估", "僅百分比", "熊/基/牛"]) expect(text).not.toContain(word);   // v3.5.4: the 12M model return is withdrawn on every card
    expect(text).not.toContain("$");
    const messages = buildCompanyCardFromViewModel(parsed, "MU")!;
    assertLineMessages(messages);
    const card = JSON.stringify(messages);
    expect(card).toContain("預估為方法推估，非實績，不提供價格預測");
    expect(card).not.toContain("｜不提供價格預測｜");   // the generic disclosure item is replaced by the estimate one
  });

  it("v3.5.0b B1: every revenue ladder level renders its Chinese method name, never 資料暫不可用 or an internal code (new and old seals)", () => {
    const names = ["公司財測", "分析師共識(>=3家)", "趨勢法", "歷史年增", "同層成長中位數"];
    const oldSeal = ["公司財測", "分析師共識(>=3家)", "趨勢法 TREND_YOY_V1", "歷史年增 HISTORY_YOY_V1", "同層成長中位數"];
    for (const labels of [names, oldSeal]) labels.forEach((label, i) => {
      const b = clone(blocks.MU); b.rev = { ...b.rev, lv: i + 1, label };
      expect(parseEstimateLadders(b), label).not.toBeNull();
      const flat = JSON.stringify(localizeLineMessages([{ type: "text", text: "x", contents: estimateLines(b) }]));
      expect(flat).toContain(`L${i + 1} ${names[i]}"`);
      expect(flat).not.toContain("資料暫不可用");
      expect(flat).not.toMatch(/[A-Z]+_[A-Z]+_V\d/);
    });
  });

  it("shows the no-price variant and the reason of a name with no input", () => {
    const noPrice = Object.values(blocks).find(b => b.px.v === "無報價情境");
    if (noPrice) expect(JSON.stringify(estimateLines(noPrice as any))).not.toContain("無報價情境");   // v3.5.4: no price ladder text
    expect(JSON.stringify(estimateLines(blocks.POET as any))).toContain("無預估：");
  });

  it("v3.5.4: a price ladder an older seal still carries is never printed; the P/S percentile and a withheld revenue's reported YoY are facts with their own lines", () => {
    const b = clone(blocks.MU); b.px.v = "無報價情境"; b.px.why = "PS_HISTORY_SHORT"; b.px.label = "固定倍數";
    const text = JSON.stringify(estimateLines(b));
    for (const word of ["有報價但P/S歷史不足", "無報價情境", "股價成長預估", "固定倍數"]) expect(text).not.toContain(word);
    const withFacts = clone(blocks.MU);
    withFacts.pp = [85, 104]; withFacts.rev = { lv: null, reason: "不外推：年增過高或屬週期性", fy: [256.3, "T", "CAP"] };
    expect(parseEstimateLadders(withFacts)).not.toBeNull();
    const shown = JSON.stringify(estimateLines(withFacts));
    expect(shown).toContain("估值位置：P/S 在自身兩年 85% 分位");
    expect(shown).toContain("近 12 月營收年增 +256%（不外推）");
    expect(shown).not.toContain("無預估：不外推");
    expect(JSON.stringify(estimateLines(clone(blocks.MU)))).not.toContain("估值位置");
    for (const bad of [[101, 5], [85], "85", [85, 0], [NaN, 5]]) { const x = clone(withFacts); x.pp = bad; expect(parseEstimateLadders(x)!.pp, JSON.stringify(bad)).toBeUndefined(); }
    for (const bad of [[256.3, "X", "CAP"], [256.3, "T", "no"], [1e9, "T", "CAP"], "256"]) { const x = clone(withFacts); x.rev.fy = bad; expect(parseEstimateLadders(x)!.rev.fy, JSON.stringify(bad)).toBeUndefined(); }
    const q = clone(withFacts); q.rev.fy = [-12.34, "Q", "MEM"];
    expect(JSON.stringify(estimateLines(q))).toContain("最近一季營收年增 -12.3%（不外推）");
  });

  it("drops an invalid block instead of failing the card, and a v3.4.5 card without it is unchanged", () => {
    const bad = clone(blocks.MU); bad.px.h6 = [1, 2];
    const dropped = parseV345CompanyViewModel(shardWith(bad), SHA, NOW)!;
    expect(dropped).not.toBeNull();
    expect(dropped.cards.MU!.estimate_ladders).toBeUndefined();
    const plain = parseV345CompanyViewModel(shardWith(undefined), SHA, NOW)!;
    const card = JSON.stringify(buildCompanyCardFromViewModel(plain, "MU")!);
    expect(card).toContain("｜不提供價格預測｜");
    expect(card).not.toContain("預估（方法推估");
  });
});

function top20With(est: (i: number) => unknown) {
  return {
    schema: VM_TOP20_SCHEMA, generated_at: "2026-11-27T01:00:00Z", report_sha256: SHA, price_state: "NO_QUOTE",
    coverage: { frozen_industry_layer_count: 13, screened_symbol_count: 61, sec_listing_identity_count: 36, annual_two_period_sec_bound_count: 28,
      latest_annual_filed_at: "2026-08-01", latest_annual_period_end: "2026-06-30", sec_identity_retrieved_at: "2026-11-27T00:50:00Z",
      sec_annual_retrieved_at: "2026-11-27T00:55:00Z" },
    rows: Array.from({ length: 20 }, (_, i) => ({
      rank: i + 1, ticker: "TICK" + i, score: 60 - i, original_layer: "layer-" + i, revenue_yoy: 0.2, net_income_margin: 0.1, annual_revenue_usd: 1e10,
      prior_annual_revenue_usd: 8e9, filed: "2026-08-01", period_end: "2026-06-30", price_state: "NO_QUOTE", has_option_card: false, option_shard: null,
      name_zh: ["公司" + i, "電子"], ...(est(i) === undefined ? {} : { est: est(i) }),
    })),
  };
}
const EST = { rev: [3, "USD", 12.34e9], ord: [5, "USD", 9.8e9], px: ["無報價情境", 8.1] };

describe("Top20 row estimate line and non-US cards", () => {
  it("renders one compact line per row with the method tags, percent only, and never exceeds the Flex limits", () => {
    const vm = parseV345Top20ViewModel(top20With(() => EST), SHA, NOW)!;
    expect(vm.rows.every(r => r.est)).toBe(true);
    const line = top20EstimateLine(EST as any);
    for (const word of ["營收", "USD 12.3B", "（趨勢）", "訂單", "營收推估需求量(非已簽約訂單)"]) expect(line).toContain(word);
    for (const word of ["股價成長", "+8.1%", "固定倍數"]) expect(line).not.toContain(word);   // v3.5.4: no model return on any row line
    expect(line).not.toContain("$");
    const messages = buildTop20FlexFromViewModel(vm);
    assertLineMessages(messages);
    for (const m of messages) expect(new TextEncoder().encode(JSON.stringify(m)).byteLength).toBeLessThan(50_000);
    const text = JSON.stringify(messages);
    expect(text).toContain("12M預估");
    expect(text).toContain("預估為方法推估，非實績，不提供價格預測");
    expect(JSON.stringify(buildTop20FlexFromViewModel(parseV345Top20ViewModel(top20With(() => undefined), SHA, NOW)!))).not.toContain("12M預估");
  });

  it("shows no-estimate wording for an absent level and drops an invalid est instead of failing", () => {
    expect(top20EstimateLine({ rev: null, ord: null, px: null })).toBe("12M預估｜營收 無預估｜訂單 無預估");   // the prefix stays when there is no fact (R47 F8: the old line, minus the withdrawn price part)
    expect(top20EstimateLine({ rev: null, ord: null, px: null, fy: [256.3, "T", "CAP"], pp: 85 })).toBe("近 12 月營收年增 +256%（不外推）｜訂單 無預估｜估值位置：P/S 在自身兩年 85% 分位");
    expect(top20EstimateLine({ rev: null, ord: null, px: null, fy: [200, "Y", "CAP"] })).toBe("近 12 月".replace("近 12 月", "最近財年") + "營收年增 +200%（不外推）｜訂單 無預估");   // R47 F5: an annual-only name says fiscal year
    expect(top20EstimateLine({ rev: null, ord: [1, "USD", 5e9], px: null, fy: [256.3, "T", "CAP"] })).toBe("近 12 月營收年增 +256%（不外推）｜12M預估｜訂單 USD 5B（RPO）");   // R48 N2: the prefix never sits on the reported fact
    expect(top20EstimateLine({ rev: [3, "USD", 1.2e9], ord: null, px: null, pp: 0 })).toBe("12M預估｜營收 USD 1.2B（趨勢）｜訂單 無預估｜估值位置：P/S 在自身兩年 0% 分位");
    const vm = parseV345Top20ViewModel(top20With(i => (i === 0 ? { rev: [9, "usd", -1], ord: null, px: null } : EST)), SHA, NOW)!;
    expect(vm).not.toBeNull();
    expect(vm.rows[0]!.est).toBeUndefined();
    expect(vm.rows[1]!.est).toBeDefined();
    const facts = parseV345Top20ViewModel(top20With(i => (i === 0 ? { ...EST, rev: null, fy: [256.3, "T", "CAP"], pp: 85 } : i === 1 ? { ...EST, fy: [1, "X", "CAP"], pp: 101 } : EST)), SHA, NOW)!;
    expect(facts.rows[0]!.est).toMatchObject({ fy: [256.3, "T", "CAP"], pp: 85 });
    expect(facts.rows[1]!.est).toBeDefined();   // a bad fact costs only itself
    expect(facts.rows[1]!.est!.fy).toBeUndefined();
    expect(facts.rows[1]!.est!.pp).toBeUndefined();
    const text = JSON.stringify(buildTop20FlexFromViewModel(facts));
    expect(text).toContain("近 12 月營收年增 +256%（不外推）");
    expect(text).toContain("估值位置：P/S 在自身兩年 85% 分位");
    expect(text).toContain("SEC 財報成長 Top20（觀察池 61 檔）");
  });

  it("a non-US capturer card (identity unverified, no SEC facts) shows the same estimate block through the company card path", () => {
    const shard = shardWith(blocks.POET) as any;
    shard.cards = { "000660.KS": { ...shard.cards.MU, ticker: "000660.KS", state: "SEC_US_LISTING_IDENTITY_UNVERIFIED", rank: null, score: null,
      original_layer: null, annual_revenue_usd: null, prior_annual_revenue_usd: null, revenue_yoy: undefined, net_income_margin: undefined,
      filed: undefined, period_end: undefined, estimate_ladders: blocks.MU } };
    const parsed = parseV345CompanyViewModel(shard, SHA, NOW)!;
    const card = JSON.stringify(buildCompanyCardFromViewModel(parsed, "000660.KS")!);
    for (const word of ["營收預估", "訂單預估", "覆蓋 58/61"]) expect(card).toContain(word);
    expect(card).not.toContain("股價成長預估");
  });
});
