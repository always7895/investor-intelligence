// Industry card and deep analysis are read from inside the sealed TOP5 overview (synthetic data only).
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { v213PublicLineAnswer } from "../src/v213/v342-public-answer";
import { parseQuery } from "../src/core";
import { macroDocument, macroEnv } from "./macro-freshness-fixture";

async function sealedEnv() {
  const doc: any = macroDocument(); delete doc.potential_ranking;
  Object.assign(doc.deep_analyses.beta, { bottleneck: "合成瓶頸（RPO）", capex: "本資料集未量測買方資本支出；不以推估代替" });
  return (await macroEnv(doc)).env as never;
}
beforeEach(() => { vi.useFakeTimers(); vi.setSystemTime(new Date("2026-09-25T12:30:00Z")); });
afterEach(() => { vi.useRealTimers(); });
it("renders the deep analysis embedded in the sealed overview", async () => { const body = JSON.stringify(await v213PublicLineAnswer(await sealedEnv(), parseQuery("宏觀產業 深度化分析 beta"))); expect(body).not.toContain("MACRO_DEEP_UNAVAILABLE"); expect(body).toContain("合成瓶頸（RPO）"); expect(body).toContain("本資料集未量測買方資本支出"); });
it("renders the industry card embedded in the sealed overview", async () => { const body = JSON.stringify(await v213PublicLineAnswer(await sealedEnv(), parseQuery("宏觀產業 卡片 gamma"))); expect(body).not.toContain("MACRO_CARD_UNAVAILABLE"); expect(body).toContain("合成產業 gamma"); });
it("an industry outside the sealed overview stays unavailable", async () => { expect(JSON.stringify(await v213PublicLineAnswer(await sealedEnv(), parseQuery("宏觀產業 深度化分析 omega")))).toContain("產業深度分析暫不可用"); });
