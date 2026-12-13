import { describe, expect, it } from "vitest"; import { assertLineMessages } from "../src/line-messages"; import { buildTop20UxBubbles, buildTop20UxMessages } from "../src/v213/v352-ux"; import { viewModels } from "./test-harness";
const row = (rank: number, t: string, yoy: number) => [rank, t, "US", yoy, "BOTTLENECK_THESIS", "NONE", "COMMERCIAL_VALIDATION", "AI"];
const fixture = async () => { const raw = (await viewModels())["v213:vm:top20:v1"] as any, vm = typeof raw === "string" ? JSON.parse(raw) : structuredClone(raw); Object.assign(vm.rows[1], { ticker: "CORT", revenue_yoy: 0.128, period_end: "2025-12-31" }); vm.gt20 = { v: 1, asof: "2026-12-11", cov: [12000, 5000, 7000, 120, 45], mkts: { US: 2 }, rows: [row(1, "MU", 3.79), row(2, "cort", 0.64)] }; return vm; };
const hero = (b: any) => JSON.stringify(b.body.contents[0]);
describe("v8.0.0 T4: LINE Top20 list vs card YoY consistency", () => {
  it("MU/CORT cards lead with the list's quarterly YoY, annual FY YoY moves to the note; absent tickers keep FY behavior", async () => {
    const vm = await fixture(), b = buildTop20UxBubbles(vm, {}), cards = b.slice(2, 7), mu = hero(cards[0]), cort = hero(cards[1]), alab = hero(cards[2]);
    expect(cards.map(x => JSON.stringify(x).match(/"text":"(#\d+)"/)?.[1])).toEqual(["#1", "#2", "#3", "#4", "#5"]);
    expect(cards.map(x => JSON.stringify((x as any).header))).toEqual(vm.rows.slice(0, 5).map((r: any) => expect.stringContaining(`"${r.ticker}"`)));
    expect(mu).toContain('"營收 YoY"'); expect(mu).toContain('"+379%"'); expect(mu).toContain("最新一季對去年同季"); expect(mu).toContain("年度 YoY（FY2026） +256%");
    expect(cort).toContain('"+64.0%"'); expect(cort).toContain("年度 YoY（FY2025） +12.8%");
    expect(alab).not.toContain("營收 YoY\""); expect(alab).toContain("改列年度營收 YoY +115%");
    expect(JSON.stringify(b[1])).toContain("年增率為最新一季對去年同季");
    for (const x of b) expect(new TextEncoder().encode(JSON.stringify(x)).length).toBeLessThan(25_000);
    assertLineMessages(buildTop20UxMessages(vm, {}) as never);
    const nus = hero(buildTop20UxBubbles(vm, { cards: { CORT: { ticker: "CORT", mx: { xs: [null, null, null, null, null, 64, null] } } } } as never).slice(2, 7)[1]); expect(nus.match(/一季對去年同季/g)).toHaveLength(1); expect(nus).toContain("年度 YoY 未取得");  // non-US quarterly note is not repeated as the annual line
  });
});
