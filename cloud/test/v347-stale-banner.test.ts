// F14 / PLAN-V36 S3a (R2 N02): the production path (V342_SEC_ONLY_MODE: v342SecLineAnswer -> v345 view-model cards, or the v342 report cards when
// the view model is absent) shows 資料時間 on every sealed card, and 舊資料 once the seal is older than one slot interval plus grace.
import { afterEach, describe, expect, it, vi } from "vitest";
import { assertLineMessages } from "../src/line-messages";
import { parseQuery } from "../src/core";
import { SEAL_STALE_AFTER_MS } from "../src/v213/report-age";
import { v342SecLineAnswer } from "../src/v213/v342-sec-growth";
import { GENERATED, sealedEnvWithViewModels } from "./v345-vm-fixture";

const HOUR = 3600_000;
const T0 = Date.parse(GENERATED);
afterEach(() => { vi.useRealTimers(); });

async function answer(env: unknown, query: string, ageMs: number): Promise<string> {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(T0 + ageMs);
  const out = await v342SecLineAnswer(env as never, parseQuery(query));
  const messages = out as any[];
  if (Array.isArray(out) && out.every(m => m.type === "flex")) assertLineMessages(messages);   // render-check limits: bubble 28000 B, carousel 48000 B
  return JSON.stringify(out);
}

// view model path (normal seal) and report path (tampered view-model digest falls back to the v342 report cards), flex and text
const routes = [
  ["view-model flex", {}, ["Top20", "Top20 公司 AAOI", "瓶頸詳情 AAOI"]],
  ["report flex", { tamperSha: true }, ["Top20", "Top20 公司 AAOI", "瓶頸詳情 AAOI"]],
  ["report text", { tamperSha: true }, ["Top20 文字"]],
] as const;

describe("stale-seal banner on the production route", () => {
  it("the one constant is one slot interval (8 h) plus one hour", () => {
    expect(SEAL_STALE_AFTER_MS).toBe(9 * HOUR);
  });
  for (const [name, opts, queries] of routes) {
    it.each(queries)(`${name}: %s shows 資料時間, 舊資料 only after 9 h`, async query => {
      const env = await sealedEnvWithViewModels(opts);
      const fresh = await answer(env, query, 2 * HOUR);
      expect(fresh.includes("應用光電")).toBe(name === "view-model flex");   // proves which route answered
      expect(fresh).toContain("資料時間");
      expect(fresh).not.toContain("舊資料");
      expect(await answer(env, query, 9 * HOUR)).not.toContain("舊資料");   // the boundary itself is still fresh
      const stale = await answer(env, query, 9 * HOUR + 60_000);
      expect(stale).toContain("舊資料");
      expect(stale.length - fresh.length).toBeLessThan(400);   // one short line per card; Flex stays far below the render-check limit
    });
  }
});
