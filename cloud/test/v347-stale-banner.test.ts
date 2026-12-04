import { afterEach, describe, expect, it, vi } from "vitest";
import { assertLineMessages } from "../src/line-messages";
import { parseQuery } from "../src/core";
import { SEAL_STALE_AFTER_MS } from "../src/v213/report-age";
import { v342SecLineAnswer } from "../src/v213/v342-sec-growth";
import { GENERATED, sealedEnvWithViewModels } from "./v345-vm-fixture";

const HOUR = 3600_000, T0 = Date.parse(GENERATED);
afterEach(() => { vi.useRealTimers(); });
async function answer(env: unknown, query: string, ageMs: number): Promise<string> { vi.useFakeTimers({ toFake: ["Date"] }); vi.setSystemTime(T0 + ageMs); const out = await v342SecLineAnswer(env as never, parseQuery(query)), messages = out as any[]; if (Array.isArray(out) && out.every(m => m.type === "flex")) assertLineMessages(messages); return JSON.stringify(out); }
const routes = [["view-model flex", {}, ["Top20", "Top20 公司 AAOI", "瓶頸詳情 AAOI"]], ["report flex", { tamperSha: true }, ["Top20", "Top20 公司 AAOI", "瓶頸詳情 AAOI"]], ["report text", { tamperSha: true }, ["Top20 文字"]]] as const;
describe("stale-seal banner on the production route", () => {
  it("the one constant is one slot interval (8 h) plus one hour", () => { expect(SEAL_STALE_AFTER_MS).toBe(9 * HOUR); });
  for (const [name, opts, queries] of routes) it.each(queries)(`${name}: %s shows 資料時間, 舊資料 only after 9 h`, async query => { const env = await sealedEnvWithViewModels(opts), fresh = await answer(env, query, 2 * HOUR); expect(fresh.includes("應用光電")).toBe(name === "view-model flex"); expect(fresh).toContain("資料時間"); expect(fresh).not.toContain("舊資料"); expect(await answer(env, query, 9 * HOUR)).not.toContain("舊資料"); const stale = await answer(env, query, 9 * HOUR + 60_000); expect(stale).toContain("舊資料"); expect(stale.length - fresh.length).toBeLessThan(400); });
});