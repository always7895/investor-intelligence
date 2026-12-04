// v3.5.2 T3 M3: free-text fallback speaks plain Chinese, never raw status codes.
import { describe, expect, it } from "vitest";
import { V342_NO_FREE_FORM_REPLY } from "../src/v213/v342-sec-growth";
import { hasAll } from "./helpers/flex-assert";

describe("M3 free-text fallback", () => {
  it("shows no raw status code", () => { expect(V342_NO_FREE_FORM_REPLY).not.toMatch(/NO_QUOTE|PAUSED|UNAVAILABLE|\b[A-Z]{2,}(?:_[A-Z0-9]+)+\b/); hasAll(V342_NO_FREE_FORM_REPLY, ["不提供即時股價與價格預測（Top20 只列日收盤）", "直接輸入股票代碼"]); });
});
