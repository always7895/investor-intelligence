// v3.4.6 (2b): estimate_ladders validation, rendering, and fail-soft drop.
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { assertLineMessages } from "../src/line-messages";
import { localizeLineMessages } from "../src/v213/status-labels";
import { buildCompanyCardFromViewModel, buildTop20FlexFromViewModel, estimateLines, parseEstimateLadders, parseV345CompanyViewModel, parseV345Top20ViewModel, top20EstimateLine } from "../src/v213/v345-view-models";
import { hasAll, lacksAll } from "./helpers/flex-assert";
import { clone, vmBase, vmEmptyCard, vmRow, vmShard } from "./helpers/v342-world-helper";

const blocks = JSON.parse(readFileSync(resolve(__dirname, "fixtures/v346-estimate-ladders.json"), "utf-8")) as Record<string, any>;
const SHA = "a".repeat(64), GEN = "2026-11-27T01:00:00Z", NOW = Date.parse("2026-11-27T01:05:00Z"), estS = (b: any) => JSON.stringify(estimateLines(b));
const shardWith = (block: unknown) => Object.assign(vmShard({ MU: { ...vmEmptyCard("MU"), state: "SEC_10K_TWO_YEAR_BOUND", rank: 3, score: 50, original_layer: "memory", annual_revenue_usd: 1e10, prior_annual_revenue_usd: 8e9, revenue_yoy: 0.2, net_income_margin: 0.1, filed: "2026-08-01", period_end: "2026-06-30", ...(block === undefined ? {} : { estimate_ladders: block }) } }, GEN, SHA), { sec_annual_retrieved_at: "2026-11-27T00:55:00Z" });
describe("estimate_ladders block", () => {
  it("accepts every sealed fixture block, including a named no-data reason", () => { for (const b of Object.values(blocks)) expect(parseEstimateLadders(b)).not.toBeNull(); expect(blocks.POET.rev.lv).toBeNull(); expect(blocks.POET.rev.reason).toMatch(/\S/); });
  it("shows user-facing scope text, the withheld price reason and no raw method tag (F10, F11, F6)", () => {
    const proxied = clone(blocks.MU); proxied.rev.band = { pct: 12, n: 5, scope: "proxy_L3", h: "1Q" }; expect(estS(proxied)).toContain("借用趨勢法回測"); expect(estS(proxied)).not.toContain("proxy_L3");
    const withheld = clone(blocks.MU); withheld.px = { v: null, reason: "超出模型可信範圍:基準12M超出-80%至+300%" }; expect(parseEstimateLadders(withheld)).not.toBeNull(); expect(estS(withheld)).not.toContain("超出模型可信範圍");
    const shard: any = shardWith(blocks.MU); shard.cards.MU.state = "SEC_IDENTITY_NO_BOUND_ANNUAL_FACTS"; shard.cards.MU.rank = null;
    const card = JSON.stringify(buildCompanyCardFromViewModel(parseV345CompanyViewModel(shard, SHA, NOW)!, "MU")!); expect(card).not.toContain("不產生推測訂單或價格"); expect(card).toContain("下方為方法推估");
  });
  it("refuses a $ target, a mislabelled order level and an unordered scenario triple", () => {
    const checkNull = (mutate: (b: any) => void) => { const b = clone(blocks.MU); mutate(b); expect(parseEstimateLadders(b)).toBeNull(); };
    checkNull(b => { b.px.label = "目標價 $120"; }); checkNull(b => { b.rev.label = "訂單推估"; }); checkNull(b => { b.px.h12 = [50, 10, 90]; });
    const l4 = Object.values(blocks).find(b => b.ord.lv === 4), badL5 = clone(Object.values(blocks).find(b => b.ord.lv === 5)!); badL5.ord.label = "已簽約訂單預估"; expect(parseEstimateLadders(badL5)).toBeNull();
    if (l4) { const badL4 = clone(l4); badL4.ord.label = "合約負債訂單"; expect(parseEstimateLadders(badL4)).toBeNull(); }
  });
  it("v3.4.9 (11): L4 carries the 預收款/合約負債(不是訂單) label; a v3.4.8 seal's old L4 wording still parses; an order claim does not", () => {
    for (const label of ["預收款/合約負債(不是訂單)", "合約負債下限(非完整訂單)"]) { const b = clone(blocks.MU); b.ord = { ...b.ord, lv: 4, label }; expect(parseEstimateLadders(b)).not.toBeNull(); }
    const bad = clone(blocks.MU); bad.ord = { ...bad.ord, lv: 4, label: "預收款訂單" }; expect(parseEstimateLadders(bad)).toBeNull();
  });
  it("renders method, as-of, band, n/N and percent only; never a $ or a price target", () => {
    const parsed = parseV345CompanyViewModel(shardWith(blocks.MU), SHA, NOW)!, text = estS(parsed.cards.MU!.estimate_ladders!);
    expect(parsed.cards.MU!.estimate_ladders).toBeDefined(); hasAll(text, ["營收預估", "訂單預估", "as of", "回測 n=", "覆蓋 58/61"]); lacksAll(text, ["股價成長預估", "僅百分比", "熊/基/牛"]); expect(text).not.toContain("$");
    const messages = buildCompanyCardFromViewModel(parsed, "MU")!, card = JSON.stringify(messages); assertLineMessages(messages); expect(card).toContain("預估為方法推估，非實績，不提供價格預測"); expect(card).not.toContain("｜不提供價格預測｜");
  });
  it("v3.5.0b B1: every revenue ladder level renders its Chinese method name, never 資料暫不可用 or an internal code (new and old seals)", () => {
    const names = ["公司財測", "分析師共識(>=3家)", "趨勢法", "歷史年增", "同層成長中位數"], oldSeal = ["公司財測", "分析師共識(>=3家)", "趨勢法 TREND_YOY_V1", "歷史年增 HISTORY_YOY_V1", "同層成長中位數"];
    for (const labels of [names, oldSeal]) labels.forEach((label, i) => { const b = clone(blocks.MU); b.rev = { ...b.rev, lv: i + 1, label }; expect(parseEstimateLadders(b), label).not.toBeNull(); const flat = JSON.stringify(localizeLineMessages([{ type: "text", text: "x", contents: estimateLines(b) }])); expect(flat).toContain(`L${i + 1} ${names[i]}"`); expect(flat).not.toContain("資料暫不可用"); expect(flat).not.toMatch(/[A-Z]+_[A-Z]+_V\d/); });
  });
  it("shows the no-price variant and the reason of a name with no input", () => { const noPrice = Object.values(blocks).find(b => b.px.v === "無報價情境"); if (noPrice) expect(estS(noPrice)).not.toContain("無報價情境"); expect(estS(blocks.POET)).toContain("無預估："); });
  it("v3.5.4: a price ladder an older seal still carries is never printed; the P/S percentile and a withheld revenue's reported YoY are facts with their own lines", () => {
    const b = clone(blocks.MU); b.px.v = "無報價情境"; b.px.why = "PS_HISTORY_SHORT"; b.px.label = "固定倍數"; lacksAll(estS(b), ["有報價但P/S歷史不足", "無報價情境", "股價成長預估", "固定倍數"]);
    const withFacts = clone(blocks.MU); withFacts.pp = [85, 104]; withFacts.rev = { lv: null, reason: "不外推：年增過高或屬週期性", fy: [256.3, "T", "CAP"] }; expect(parseEstimateLadders(withFacts)).not.toBeNull();
    const shown = estS(withFacts); hasAll(shown, ["估值位置：P/S 在自身兩年 85% 分位", "近 12 月營收年增 +256%（不外推）"]); expect(shown).not.toContain("無預估：不外推"); expect(estS(clone(blocks.MU))).not.toContain("估值位置");
    for (const bad of [[101, 5], [85], "85", [85, 0], [NaN, 5]]) { const x = clone(withFacts); x.pp = bad; expect(parseEstimateLadders(x)!.pp, JSON.stringify(bad)).toBeUndefined(); }
    for (const bad of [[256.3, "Z", "CAP"], [256.3, "T", "no"], [1e9, "T", "CAP"], "256"]) { const x = clone(withFacts); x.rev.fy = bad; expect(parseEstimateLadders(x)!.rev.fy, JSON.stringify(bad)).toBeUndefined(); }
    const q = clone(withFacts); q.rev.fy = [-12.34, "Q", "MEM"]; expect(estS(q)).toContain("最近一季營收年增 -12.3%（不外推）");
  });
  it("drops an invalid block instead of failing the card, and a v3.4.5 card without it is unchanged", () => {
    const bad = clone(blocks.MU); bad.px.h6 = [1, 2]; const dropped = parseV345CompanyViewModel(shardWith(bad), SHA, NOW)!; expect(dropped).not.toBeNull(); expect(dropped.cards.MU!.estimate_ladders).toBeUndefined();
    const card = JSON.stringify(buildCompanyCardFromViewModel(parseV345CompanyViewModel(shardWith(undefined), SHA, NOW)!, "MU")!); expect(card).toContain("｜不提供價格預測｜"); expect(card).not.toContain("預估（方法推估");
  });
});
const bTop = vmBase(GEN, SHA), EST = { rev: [3, "USD", 12.34e9], ord: [5, "USD", 9.8e9], px: ["無報價情境", 8.1] };
const top20With = (est: (i: number) => unknown) => ({ ...bTop, coverage: { ...bTop.coverage, sec_identity_retrieved_at: "2026-11-27T00:50:00Z", sec_annual_retrieved_at: "2026-11-27T00:55:00Z" }, rows: Array.from({ length: 20 }, (_, i) => ({ ...vmRow(i + 1), ticker: "TICK" + i, score: 60 - i, original_layer: "layer-" + i, revenue_yoy: 0.2, net_income_margin: 0.1, annual_revenue_usd: 1e10, prior_annual_revenue_usd: 8e9, name_zh: ["公司" + i, "電子"], ...(est(i) === undefined ? {} : { est: est(i) }) })) });
describe("Top20 row estimate line and non-US cards", () => {
  it("renders one compact line per row with the method tags, percent only, and never exceeds the Flex limits", () => {
    const vm = parseV345Top20ViewModel(top20With(() => EST), SHA, NOW)!, line = top20EstimateLine(EST as any); expect(vm.rows.every(r => r.est)).toBe(true);
    hasAll(line, ["營收", "USD 12.3B", "（趨勢）", "訂單", "營收推估需求量(非已簽約訂單)"]); lacksAll(line, ["股價成長", "+8.1%", "固定倍數"]); expect(line).not.toContain("$");
    const messages = buildTop20FlexFromViewModel(vm), text = JSON.stringify(messages); assertLineMessages(messages); for (const m of messages) expect(new TextEncoder().encode(JSON.stringify(m)).byteLength).toBeLessThan(50_000);
    hasAll(text, ["12M預估", "預估為方法推估，非實績，不提供價格預測"]); expect(JSON.stringify(buildTop20FlexFromViewModel(parseV345Top20ViewModel(top20With(() => undefined), SHA, NOW)!))).not.toContain("12M預估");
  });
  it("shows no-estimate wording for an absent level and drops an invalid est instead of failing", () => {
    expect(top20EstimateLine({ rev: null, ord: null, px: null })).toBe("12M預估｜營收 無預估｜訂單 無預估");
    expect(top20EstimateLine({ rev: null, ord: null, px: null, fy: [256.3, "T", "CAP"], pp: 85 })).toBe("近 12 月營收年增 +256%（不外推）｜訂單 無預估｜估值位置：P/S 在自身兩年 85% 分位");
    expect(top20EstimateLine({ rev: null, ord: null, px: null, fy: [200, "Y", "CAP"] })).toBe("最近財年營收年增 +200%（不外推）｜訂單 無預估");
    expect(top20EstimateLine({ rev: null, ord: [1, "USD", 5e9], px: null, fy: [256.3, "T", "CAP"] })).toBe("近 12 月營收年增 +256%（不外推）｜12M預估｜訂單 USD 5B（RPO）");
    expect(top20EstimateLine({ rev: [3, "USD", 1.2e9], ord: null, px: null, pp: 0 })).toBe("12M預估｜營收 USD 1.2B（趨勢）｜訂單 無預估｜估值位置：P/S 在自身兩年 0% 分位");
    const vm = parseV345Top20ViewModel(top20With(i => (i === 0 ? { rev: [9, "usd", -1], ord: null, px: null } : EST)), SHA, NOW)!; expect(vm).not.toBeNull(); expect(vm.rows[0]!.est).toBeUndefined(); expect(vm.rows[1]!.est).toBeDefined();
    const facts = parseV345Top20ViewModel(top20With(i => (i === 0 ? { ...EST, rev: null, fy: [256.3, "T", "CAP"], pp: 85 } : i === 1 ? { ...EST, fy: [1, "Z", "CAP"], pp: 101 } : EST)), SHA, NOW)!;
    expect(facts.rows[0]!.est).toMatchObject({ fy: [256.3, "T", "CAP"], pp: 85 }); expect(facts.rows[1]!.est).toBeDefined(); expect(facts.rows[1]!.est!.fy).toBeUndefined(); expect(facts.rows[1]!.est!.pp).toBeUndefined();
    hasAll(JSON.stringify(buildTop20FlexFromViewModel(facts)), ["近 12 月營收年增 +256%（不外推）", "估值位置：P/S 在自身兩年 85% 分位", "SEC 財報成長 Top20（觀察池 61 檔）"]);
  });
  it("a non-US capturer card (identity unverified, no SEC facts) shows the same estimate block through the company card path", () => {
    const shard = shardWith(blocks.POET) as any; shard.cards = { "000660.KS": { ...shard.cards.MU, ticker: "000660.KS", state: "SEC_US_LISTING_IDENTITY_UNVERIFIED", rank: null, score: null, original_layer: null, annual_revenue_usd: null, prior_annual_revenue_usd: null, revenue_yoy: undefined, net_income_margin: undefined, filed: undefined, period_end: undefined, estimate_ladders: blocks.MU } };
    const card = JSON.stringify(buildCompanyCardFromViewModel(parseV345CompanyViewModel(shard, SHA, NOW)!, "000660.KS")!); hasAll(card, ["營收預估", "訂單預估", "覆蓋 58/61"]); expect(card).not.toContain("股價成長預估");
  });
});
