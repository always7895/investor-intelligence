// v3.6.0 T05 (reply side): every Flex message and text answer the Worker builds for Top20, company (US and non-US), macro, options and the potential ranking, with the V352_UX flag
// unset and "1", is scanned for the denylist of config/denylist-v1.json (scores, target price, 12M model return, legacy words). The sealed side is tests/test_v360_denylist.py.
// Synthetic worlds only; no network. The last test injects banned words and must fail on each.
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { parseQuery } from "../src/core";
import { buildCompanyCardFromViewModel, buildTop20FlexFromViewModel } from "../src/v213/v345-view-models";
import { buildMacroIndustryCardFlex, buildMacroIndustryCardText, buildMacroTop5OverviewText } from "../src/v213/macro-industry-product";
import { buildPotentialRankingFlex, buildPotentialRankingText, buildOrderRealizationFlex, buildOrderRealizationText, buildPotentialReport, validatePotentialRanking } from "../src/v213/potential-ranking";
import { buildCoveredCallMessages } from "../src/v213/covered-call";
import { v342SecLineAnswer } from "../src/v213/v342-sec-growth";
import { GENERATED, sealedEnvWithViewModels } from "./v345-vm-fixture";
import { fakeNow, macroMessages, macroOverview, optionsCycle, optionsMessages, world351 } from "./v352-world";
import { uxWorld } from "./v352-ux-world";
import { resetAdmissionToReal } from "./synthetic-option-admission";

vi.mock("../src/v213/public-options-admission", async importOriginal => {
  const real = await importOriginal<typeof import("../src/v213/public-options-admission")>();
  return { ...real, admitPublicOption: vi.fn(real.admitPublicOption) };
});

const POLICY = JSON.parse(readFileSync(resolve(__dirname, "../../config/denylist-v1.json"), "utf-8")) as { words: string[] };
const WORDS = POLICY.words.map(w => new RegExp(w));
const LK = JSON.parse(readFileSync(resolve(__dirname, "../../tests/fixtures/v348-lookup-lk.json"), "utf-8"));

/** Every string value of a reply (Flex JSON, alt texts, text answers). */
const strings = (v: unknown): string[] => typeof v === "string" ? [v] : !v || typeof v !== "object" ? [] : Object.values(v).flatMap(strings);
const hits = (v: unknown): string[] => strings(v).flatMap(s => WORDS.filter(w => w.test(s)).map(w => `${w.source}: ${s.slice(0, 60)}`));

beforeEach(() => { resetAdmissionToReal(); fakeNow(); });
afterEach(() => { vi.useRealTimers(); });

const potentialRow = (rank: number, ticker: string) => ({
  rank, ticker, name: `Synthetic ${ticker} Corp.`, industry_name: "合成產業", phase: rank === 1 ? "COMMERCIAL_VALIDATION" : "DISCOVERY",
  strength: 70 - rank, revenue_yoy_pct: 25.5, rpo_yoy_pct: rank === 1 ? 68.4 : null, gross_margin_change_pp: 2.5,
  operating_margin_change_pp: -1.2, dilution_yoy_pct: 1.0, next_review_at: "2026-12-08",
});
const POTENTIAL = validatePotentialRanking({
  as_of: "2026-09-25", quarter: "2026 Q2", records: [potentialRow(1, "SYNA"), potentialRow(2, "SYNB")],
  reports: { SYNA: { ticker: "SYNA", name: "Synthetic SYNA Corp.", as_of: "2026-09-25", boundary: "官方資料的計算與整理；不是投資建議、價格預測或機率",
    phase: { phase: "COMMERCIAL_VALIDATION", next_review_at: "2026-12-08" },
    sections: [{ title: "營運動能", text: "營收年增 +25.5%（合成）" }, { title: "訂單能見度", text: "RPO 年增 +68.4%（合成）" }, { title: "證偽條件", text: "RPO 年增降至 -10% 以下（合成）" }],
    source_references: [{ source: "SEC XBRL company facts", url: "https://data.sec.gov/api/xbrl/companyfacts/CIK0000000001.json" }] } },
})!;

describe("denylist over every reply the Worker builds", () => {
  it("Worker answers (Top20 flex and text, company, bare ticker, non-US lookup, unknown) are clean with the flag unset and on", async () => {
    const { env } = await world351();
    const lkEnv = await sealedEnvWithViewModels({ lk: LK });
    let n = 0;
    for (const flag of [undefined, "1"]) {
      for (const [world, queries] of [[env, ["Top20", "Top20 文字", "Top20 公司 MU", "MU", "ZZZZ", "公司"]], [lkEnv, ["IQE.L", "SIVE.ST", "Top20 公司 SIVE.ST", "SAMSUNG", "ZZZZ"]]] as const) {
        for (const q of queries) {
          const out = await v342SecLineAnswer({ ...world, ...(flag ? { V352_UX: flag } : {}) } as never, parseQuery(q));
          expect(hits(out), `${flag ?? "off"} ${q}`).toEqual([]);
          if (out !== null) n++;
        }
      }
    }
    expect(n).toBeGreaterThan(14);   // the scan really saw answers
  });

  it("view-model cards (Top20 and company, flag off and on, US and a name with reasons) are clean", async () => {
    const { top20, ux, shardOf } = await uxWorld();
    const { env } = await world351();
    const { top20: plain } = await world351();
    for (const [label, msgs] of [["top20 off", buildTop20FlexFromViewModel(plain)], ["top20 on", buildTop20FlexFromViewModel(top20, { ux })]] as const)
      expect(hits(msgs), label).toEqual([]);
    for (const t of ["MU", "SNDK", "AAOI", "SEI", "MTSI"]) {
      const { shard } = await shardOf(t);
      shard.cards[t] = ux.cards![t];
      expect(hits(buildCompanyCardFromViewModel(shard, t, {})), `${t} off`).toEqual([]);
      expect(hits(buildCompanyCardFromViewModel(shard, t, { ux })), `${t} on`).toEqual([]);
    }
    expect(env).toBeTruthy();
  });

  it("macro (overview flex and text, every industry card flex and text), options (flex and text) and the potential ranking are clean", () => {
    const o = macroOverview() as { industries: never[] };
    const all: [string, unknown][] = [["macro flex", macroMessages()], ["macro text", buildMacroTop5OverviewText(o as never)],
      ["options flex", optionsMessages()], ["options text", buildCoveredCallMessages(optionsCycle() as never, "每月期權", "text")]];
    for (const [i, card] of o.industries.entries()) all.push([`macro card ${i} flex`, buildMacroIndustryCardFlex(card)], [`macro card ${i} text`, buildMacroIndustryCardText(card)]);
    all.push(["potential flex", buildPotentialRankingFlex(POTENTIAL)], ["potential text", buildPotentialRankingText(POTENTIAL)],
      ["order flex", buildOrderRealizationFlex(POTENTIAL)], ["order text", buildOrderRealizationText(POTENTIAL)],
      ["report flex", buildPotentialReport(POTENTIAL, "SYNA", "2026-09-25T12:00:00Z")], ["report text", buildPotentialReport(POTENTIAL, "SYNA", "2026-09-25T12:00:00Z", true)]);
    for (const [label, msgs] of all) expect(hits(msgs), label).toEqual([]);
    expect(all.length).toBeGreaterThanOrEqual(20);
  });

  it("it fails on every injected banned word, in a flex payload and in a text answer", async () => {
    const { top20 } = await world351();
    const flex = buildTop20FlexFromViewModel(top20);
    expect(hits(flex)).toEqual([]);
    for (const bad of ["SEC 成長分 80.00", "機會分數：90/100", "目標價 120", "EPS 情境 +18%", "爆發力 9", "monopoly", "2Y CAGR +40%", "評分 4"]) {
      const poisoned = JSON.parse(JSON.stringify(flex));
      poisoned[0].altText = `${poisoned[0].altText}｜${bad}`;
      expect(hits(poisoned), bad).not.toEqual([]);
      expect(hits(`文字答覆 ${bad}`), bad).not.toEqual([]);
    }
    expect(hits("非目標價、不提供價格預測")).toEqual([]);   // the one allowed phrase
  });

  it("compact sr.{ue, fq, lc, vg, rt} renders cleanly with V352_UX=\"1\", zero 資料暫不可用, zero denylist hits, and zero V352_UX=\"0\" change", async () => {
    const { ux, shardOf } = await uxWorld();
    const { shard } = await shardOf("MU");
    const base = structuredClone(ux.cards!.MU!);
    delete base.sr;
    if (base.dc) delete base.dc.op;
    const withSr = {
      ...structuredClone(base),
      sr: {
        ar: "HARDWARE_SUPPLY_BOTTLENECK", th: "BOTTLENECK_THESIS", ec: "NONE",
        op: ["營業槓桿擴張"], rf: ["毛利率收斂須觀察"], fl: ["連續兩季營收年增低於 20%"],
        ue: "增量利益率高於營業利益率，單位經濟改善", fq: "應計品質穩健",
        lc: "供應鏈領先正向（2330.TW）", vg: "EV/毛利 14.2倍｜歷史實績", rt: "次季營收年增低於 20% 即觸發證偽",
      },
    };
    const offBase = buildCompanyCardFromViewModel({ ...shard, cards: { ...shard.cards, MU: base } }, "MU", {});
    const offWithSr = buildCompanyCardFromViewModel({ ...shard, cards: { ...shard.cards, MU: withSr } }, "MU", {});
    expect(JSON.stringify(offWithSr)).toBe(JSON.stringify(offBase));
    const onMsgs = buildCompanyCardFromViewModel({ ...shard, cards: { ...shard.cards, MU: withSr } }, "MU", { ux });
    expect(hits(onMsgs)).toEqual([]);
    const flat = JSON.stringify(onMsgs);
    expect(flat).not.toContain("資料暫不可用");
    for (const v of [withSr.sr.ue, withSr.sr.fq, withSr.sr.lc, withSr.sr.vg, withSr.sr.rt]) expect(flat).toContain(v);
  });
});
