// v3.4.8 (5b): the T11b rotation reason per rank move on Top20 rows and under the macro Top5, through v342SecLineAnswer. A v3.4.7 seal (no `rot`)
// renders as before; an invalid block is dropped and never blocks the answer.
import { afterEach, describe, expect, it, vi } from "vitest";
import { assertLineMessages } from "../src/line-messages";
import { parseQuery } from "../src/core";
import { rotationIndustryLines, rotationLine } from "../src/v213/v345-view-models";
import { v342SecLineAnswer } from "../src/v213/v342-sec-growth";
import { macroDocument } from "./macro-freshness-fixture";
import { GENERATED, sealedEnvWithViewModels } from "./v345-vm-fixture";

const T0 = Date.parse(GENERATED);
const LABEL = "SEC 分數代理，未經人工層級驗證";
const SHOWN = "SEC 指標代理，未經人工層級驗證";   // v3.5.4: a card prints no score wording
const ROT = {
  v: 1, q: "2026Q3", label: LABEL,
  co: [["AAOI", 3, "+2", "評分領先上一名次達門檻"], ["MU", 1, "=", "評分變動未達門檻，名次維持"], ["NEWCO", 2, "NEW", "首次排名"]],
  ind: [["alpha", "Synthetic alpha", 1, "NEW", "首次排名"], ["gamma", "Synthetic gamma", 2, "-1", "被下一名次超越達門檻"]],
};
afterEach(() => { vi.useRealTimers(); });

async function ask(env: unknown, query: string, at = T0 + 3600_000): Promise<string> {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(at);
  const out = await v342SecLineAnswer(env as never, parseQuery(query));
  if (Array.isArray(out) && out.every(m => (m as { type: string }).type === "flex")) assertLineMessages(out as never);
  return JSON.stringify(out);
}

describe("rotation reasons on the Top20 rows", () => {
  it("a row in the quarterly list shows rank, move, reason and the proxy label; a row outside it shows nothing", async () => {
    const env = await sealedEnvWithViewModels({ rot: ROT });
    const top = await ask(env, "Top20");
    expect(top).toContain("輪替榜 2026Q3 #3（上升2）指標領先上一名次達門檻｜" + SHOWN);
    expect(top).toContain("輪替榜 2026Q3 #1（持平）指標變動未達門檻，名次維持");
    expect(top).not.toMatch(/評分|分數/);
    expect(top.split("輪替榜 2026Q3").length - 1).toBe(2);    // AAOI and MU are Top20 rows; NEWCO is not
    const unlabelled = await ask(await sealedEnvWithViewModels({ rot: { ...ROT, label: null } }), "Top20");
    expect(unlabelled).not.toContain(LABEL);
    expect(unlabelled).not.toContain(SHOWN);
  });
  it("a v3.4.7 seal and an invalid block render without the line", async () => {
    for (const rot of [undefined, { ...ROT, q: "Q3" }, { ...ROT, co: [["AAOI", 99, "+2", "x"]] }]) {
      const top = await ask(await sealedEnvWithViewModels({ rot }), "Top20");
      expect(top).toContain("應用光電");
      expect(top).not.toContain("輪替榜");
    }
  });
  it("the helpers: NEW and down moves, unknown names", () => {
    expect(rotationLine(ROT as never, "NEWCO")).toContain("新進");
    expect(rotationLine(ROT as never, "ZZZ")).toBeNull();
    expect(rotationLine(undefined, "AAOI")).toBeNull();
    expect(rotationIndustryLines(ROT as never, [{ industry_id: "gamma", industry_name: "合成 (Synthetic)" }, { industry_id: "beta", industry_name: "乙" }]))
      .toEqual(["產業輪替 2026Q3（季度重排，名次變動需達門檻）", "合成：輪替榜 #2（下降1）被下一名次超越達門檻", "乙：未列入輪替榜"]);
  });
});

describe("rotation reasons under the macro Top5", () => {
  const macro = () => macroDocument(GENERATED, "2026-11-27");
  it("every overview industry shows its rotation rank and reason, or that it is not listed", async () => {
    const env = await sealedEnvWithViewModels({ rot: ROT, macro: macro() });
    for (const query of ["宏觀產業分析", "宏觀產業分析 文字"]) {
      const out = await ask(env, query);
      expect(out, query).toContain("產業輪替 2026Q3");
      expect(out).toContain("輪替榜 #1（新進）首次排名");
      expect(out).toContain("輪替榜 #2（下降1）被下一名次超越達門檻");
      expect(out).toContain("未列入輪替榜");
    }
  });
  it("without a sealed rotation the macro answer is unchanged", async () => {
    const env = await sealedEnvWithViewModels({ macro: macro() });
    const out = await ask(env, "宏觀產業分析");
    expect(out).toContain("合成產業");
    expect(out).not.toContain("輪替");
  });
});
