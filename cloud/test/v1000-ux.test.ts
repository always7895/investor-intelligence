import { describe, expect, it } from "vitest"; import { parseQuery } from "../src/v213/shared-kit"; import { EVICT_REASON_ZH, v342QueryKind } from "../src/v213/v342-sec-growth"; import { buildTop20UxBubbles } from "../src/v213/v352-ux"; import { viewModels } from "./test-harness";
const gt = async (cov0: number) => { const raw = (await viewModels())["v213:vm:top20:v1"] as any, vm = typeof raw === "string" ? JSON.parse(raw) : structuredClone(raw); vm.gt20 = { v: 1, asof: "2026-12-11", cov: [cov0, 5, 7, 1, 1], mkts: { US: 1, SE: 1 }, rows: [[1, "MU", "US", 0.5, "BOTTLENECK_THESIS", "NONE", null, "AI"], [2, "ABC.ST", "SE", 0.2, "BOTTLENECK_THESIS", "NONE", null, "x"]] }; return JSON.stringify(buildTop20UxBubbles(vm, {})[1]); };
describe("v10.0.0 T4: radar aliases, gt20 footer, labels", () => {
  it("radar card titles route to radar; tickers stay bare", () => {
    for (const q of ["小型潛力雷達", "小型潜力雷达", "小型雷達", "小型雷达", "潛力雷達", "雷達", "小型股", "小型潛力股"]) expect(v342QueryKind(parseQuery(q))).toEqual({ kind: "radar", text: false });
    expect(v342QueryKind(parseQuery("小型潛力雷達 文字"))).toEqual({ kind: "radar", text: true }); expect(v342QueryKind(parseQuery("NVDA"))?.kind).toBe("bare");
  });
  it("gt20 footer never prints 全球 0 檔掃描; Sweden reads 瑞典", async () => { const zero = await gt(0), some = await gt(1234); expect(zero).not.toContain("全球 0 檔"); expect(zero).toContain("美股可投 1"); expect(some).toContain("全球 1,234 檔掃描"); expect(some).toContain("瑞典"); });
  it("QUARTER_FEED_GAP has a Chinese label", () => { expect(EVICT_REASON_ZH.QUARTER_FEED_GAP).toBe("季報來源缺季，待補齊"); });
});
