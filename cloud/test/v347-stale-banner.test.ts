// F14 / PLAN-V36 S3a: Top20 and company cards show 資料時間, and 舊資料 once the sealed snapshot is older than one slot interval plus grace.
import { describe, expect, it } from "vitest";
import { buildBottleneckDetail, buildBottleneckTop20Messages, parseBottleneckV3 } from "../src/v213/bottleneck-v3";
import { SEAL_STALE_AFTER_MS } from "../src/v213/report-age";
import { doc, HOUR } from "./bottleneck-v3-fixture";

const GENERATED = Date.parse("2026-11-28T01:00:00Z");
const render = (now: number, style: "text" | "flex") => {
  const parsed = parseBottleneckV3(doc(GENERATED), now)!;
  const clock = Date.now;
  Date.now = () => now;   // the renderers read the clock themselves
  try {
    return JSON.stringify([buildBottleneckTop20Messages(parsed, style), buildBottleneckDetail(parsed, "S1", style)]);
  } finally {
    Date.now = clock;
  }
};

describe("stale-seal banner", () => {
  it("the one constant is one slot interval (8 h) plus one hour", () => {
    expect(SEAL_STALE_AFTER_MS).toBe(9 * HOUR);
  });
  it.each(["text", "flex"] as const)("fresh %s render shows 資料時間 and no 舊資料", style => {
    const out = render(GENERATED + 2 * HOUR, style);
    expect(out).toContain("資料時間");
    expect(out).not.toContain("舊資料");
  });
  it.each(["text", "flex"] as const)("stale %s render adds the 舊資料 warning to the Top20 and the company card", style => {
    const out = render(GENERATED + 9 * HOUR + 60_000, style);
    expect(out.match(/舊資料/g)!.length).toBeGreaterThanOrEqual(2);
    expect(render(GENERATED + 9 * HOUR, style)).not.toContain("舊資料");   // the boundary itself is still fresh
  });
});
