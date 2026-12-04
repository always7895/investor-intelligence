import { describe, it, expect } from "vitest";
import { parseQuery } from "../src/core";
import { v342IsLegacyOptionRequest, v342OriginalOptionsSourceStatus, v342LegacyOptionsAnswer } from "../src/v213/v342-options-legacy";
describe("B36 R1 frozen B8.2 options source/as-of boundary", () => {
  it("classifies original options commands but not SEC Top20 or free text", () => {
    expect(v342IsLegacyOptionRequest(parseQuery("期權"))).toBe(true); expect(v342IsLegacyOptionRequest(parseQuery("AAPL 每月期權"))).toBe(true);
    expect(v342IsLegacyOptionRequest(parseQuery("Top20"))).toBe(false); expect(v342IsLegacyOptionRequest(parseQuery("公司成長率呢"))).toBe(false);
  });
  it("only verified in-window option source timestamp is fresh", () => {
    const now = Date.parse("2026-11-23T12:00:00Z");
    expect(v342OriginalOptionsSourceStatus({ generated_at: "2026-11-23T09:00:00Z" }, now).reason).toBe("FRESH");
    expect(v342OriginalOptionsSourceStatus({ generated_at: "2026-11-23T02:00:00Z" }, now).reason).toBe("STALE");
    expect(v342OriginalOptionsSourceStatus({ generated_at: "2026-11-24T12:00:00Z" }, now).fresh).toBe(false);
    expect(v342OriginalOptionsSourceStatus({}, now).reason).toBe("ABSENT_OR_UNVERIFIED");
    expect(v342OriginalOptionsSourceStatus({ generated_at: "forged" }, now).as_of).toBeNull();
  });
  it("unsealed source refuses option claims without invoking any model/endpoint", async () => {
    let calls = 0; const env = { PUBLIC_CACHE: { get: async () => { calls++; return null; } } } as any;
    const response = await v342LegacyOptionsAnswer(env, parseQuery("期權"));
    expect(typeof response).toBe("string"); expect(response).toContain("期權資料未取得有效封存"); expect(calls).toBeGreaterThanOrEqual(1);
  });
});
