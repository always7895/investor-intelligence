// S21 B4: L1 render fixture builder, unit-run only (run_l1.py is not executed). Covers the sealed Top20 render and the 潛力榜 render with a company
// name that carries quotes, an apostrophe and an ampersand, and asserts the banned-word list is empty in every rendered message.
import { readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { assertLineMessages } from "../../src/line-messages";
import { buildOrderRealizationText, buildPotentialRankingFlex, buildPotentialRankingText, validatePotentialRanking } from "../../src/v213/potential-ranking";
import { buildV342Top20Messages, parseV342SecGrowth } from "../../src/v213/v342-sec-growth";

const FIXTURES = resolve(dirname(fileURLToPath(import.meta.url)), "../../../tests/golive/fixtures");
const BANNED = ["成長分", "機會分", "分數", "評分", "熊", "牛", "爆發力", "EPS 情境", "目標價"];
const hits = (messages: unknown) => {
  const text = JSON.stringify(messages).replace(/非目標價/g, "");
  return BANNED.filter(w => text.replaceAll("非目標價", "").includes(w));
};

export const QUOTED_NAME = `O'Brien "Ace" & Sons, Inc.`;
const row = (rank: number, ticker: string, name: string) => ({
  rank, ticker, name, industry_name: "合成產業", phase: rank === 1 ? "COMMERCIAL_VALIDATION" : "DISCOVERY", strength: 70 - rank,
  revenue_yoy_pct: 25.5, rpo_yoy_pct: rank === 1 ? 68.4 : null, gross_margin_change_pp: 2.5, operating_margin_change_pp: -1.2,
  dilution_yoy_pct: 1.0, next_review_at: "2026-12-08",
});
/** The L1 fixture builder: one 潛力榜 whose first row has a quote/apostrophe company name, plus its company report. */
export function buildL1PotentialFixture() {
  return JSON.parse(JSON.stringify({
    as_of: "2026-09-25", quarter: "2026 Q2", records: [row(1, "SYNA", QUOTED_NAME), row(2, "SYNB", "Synthetic SYNB Corp.")],
    reports: { SYNA: {
      ticker: "SYNA", name: QUOTED_NAME, as_of: "2026-09-25", boundary: "官方資料的計算與整理；不是投資建議、價格預測或機率",
      phase: { phase: "COMMERCIAL_VALIDATION", next_review_at: "2026-12-08" },
      sections: [{ title: "營運動能", text: "營收年增 +25.5%（合成）" }, { title: "證偽條件", text: "RPO 年增降至 -10% 以下（合成）" }],
      source_references: [{ source: "SEC XBRL company facts", url: "https://data.sec.gov/api/xbrl/companyfacts/CIK0000000001.json" }],
    } },
  }));
}

describe("S21 L1 render fixture builder", () => {
  it("sealed Top20 render (kv-cycle1 fixture) has zero banned words and valid LINE messages", () => {
    const objects = JSON.parse(readFileSync(join(FIXTURES, "kv-cycle1.json"), "utf8")).objects as Record<string, string>;
    const key = Object.keys(objects).find(k => k.endsWith(":v213:top20-report:latest"))!;
    const report = parseV342SecGrowth(JSON.parse(objects[key]!));
    expect(report).not.toBeNull();
    for (const ux of [false, true]) {
      const messages = buildV342Top20Messages(report!, ux);
      expect(() => assertLineMessages(messages)).not.toThrow();
      expect(hits(messages)).toEqual([]);
    }
  });

  it("潛力榜 with a quote/apostrophe company name: accepted, rendered, name intact, banned words 0", () => {
    const ranking = validatePotentialRanking(buildL1PotentialFixture());
    expect(ranking).not.toBeNull();
    expect(ranking!.records[0]!.name).toBe(QUOTED_NAME);
    const outputs = [buildPotentialRankingFlex(ranking!), buildPotentialRankingText(ranking!), buildOrderRealizationText(ranking!)];
    for (const messages of outputs) {
      if (typeof messages === "string") { expect(hits(messages)).toEqual([]); continue; }
      expect(() => assertLineMessages(messages)).not.toThrow();
      expect(() => JSON.parse(JSON.stringify(messages))).not.toThrow();
      expect(hits(messages)).toEqual([]);
    }
    expect(JSON.stringify(outputs[0])).toContain(JSON.stringify(QUOTED_NAME).slice(1, -1));
  });
});
