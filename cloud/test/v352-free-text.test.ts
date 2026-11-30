// v3.5.2 T3 M3: the free-text fallback reply speaks plain Chinese, never a raw status code (NO_QUOTE and the like).
import { describe, expect, it } from "vitest";
import { V342_NO_FREE_FORM_REPLY } from "../src/v213/v342-sec-growth";

describe("M3 free-text fallback", () => {
  it("shows no raw status code", () => {
    expect(V342_NO_FREE_FORM_REPLY).not.toMatch(/NO_QUOTE|PAUSED|UNAVAILABLE|\b[A-Z]{2,}(?:_[A-Z0-9]+)+\b/);
    expect(V342_NO_FREE_FORM_REPLY).toContain("不提供即時股價與價格預測（Top20 只列日收盤）");
    expect(V342_NO_FREE_FORM_REPLY).toContain("直接輸入股票代碼");
  });
});
