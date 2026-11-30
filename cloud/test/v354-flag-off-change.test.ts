// v3.5.4 (S17): the flag-OFF output CHANGES on purpose. This test replaces the byte identity of v353-flag-off-identity (against 14bfc4d) with a listed change set against the live 3.5.3 release
// (74f25ca, taken from git). The old reader's visible text (every `text` and `altText` of a card, or every line of a text answer) is rewritten by the rules below and must then equal the new
// output EXACTLY and in order, so a changed line that no rule names fails the test. Structure (the boxes of a removed tile) follows the removed texts; colours and sizes are covered by the card tests.
//   T1  the 12M model price return is gone: the row stat 「股價成長估 12M」 and its value, the row footnote tail 「｜股價成長 …」, the company card block 「股價成長預估」 (label, method, 6M/12M line, as-of line)
//   T2  no score: 「SEC 成長分」 tile or stat and its value on the Top20 rows, the rank cards, the company card and the legacy card; the text lines' 「SEC 成長分 NN.NN｜」; 「SEC 財報（不含股價）分數」
//       (also the rotation line of a rank card: 「評分」 and 「分數」 print as 「指標」, covered by v348-rotation.test.ts)
//   FIX 1  the macro cards print no 機會分 / 分數 (both flag states) and the order-linked 「股價預估」 figure is withdrawn on every path (order-forecast parse; see v213-order-forecast-v3 and v213-bottleneck-v3 tests)
//   v3.5.5 (S19)  the word 目標價 is gone from every disclaimer: 「不提供目標價或預測」 reads 「不提供價格預測」 and 「非實績，不提供目標價」 reads 「非實績，不提供價格預測」 (Top20 rows and rank cards, company card, legacy card, both text answers); the same word goes from the menu text and the free-text refusal 「不提供即時股價與目標價」 (hash fixture FreeText; v352-free-text.test.ts)
//   T5  the Top20 title says the pool: 「SEC 財報成長 Top20（觀察池 N 檔）」 on the cover, the alt text, the text answer and the legacy card (N = the sealed candidate count)
//   v3.5.6 (S22)  K1: the 預收款覆蓋 value of a name whose deposit date differs from its balance date (ALAB-like) is computed on the revenue TTM at the deposit date (was TTM_PERIOD_MISMATCH); K3: a covered non-US company card leads with one text 「非美股：資料來源與期權涵蓋有限」; K2: a preferred / note code (formerly UNKNOWN_SYMBOL) shows its issuer card with one line. Neither touches the cards compared below (v356-carry.test.ts)
import { execFileSync } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";
import { afterAll, beforeAll, beforeEach, afterEach, describe, expect, it, vi } from "vitest";
import { buildCompanyCardFromViewModel, buildTop20FlexFromViewModel } from "../src/v213/v345-view-models";
import { buildV342Top20FlexMessages } from "../src/v213/v342-top20-card";
import { buildV342Top20Messages, formatV342Company, readV342Sealed } from "../src/v213/v342-sec-growth";
import { resetAdmissionToReal } from "./synthetic-option-admission";
import { fakeNow, macroMessages, macroOverview, world351 } from "./v352-world";
import { buildMacroIndustryCardFlex, buildMacroIndustryCardText, buildMacroTop5OverviewText } from "../src/v213/macro-industry-product";
import { uxWorld } from "./v352-ux-world";

vi.mock("../src/v213/public-options-admission", async importOriginal => {
  const real = await importOriginal<typeof import("../src/v213/public-options-admission")>();
  return { ...real, admitPublicOption: vi.fn(real.admitPublicOption) };
});
beforeEach(() => { resetAdmissionToReal(); fakeNow(); });
afterEach(() => { vi.useRealTimers(); });

const REPO = resolve(__dirname, "../..").replace(/[\\]/g, "/");
let dir = "", oldVm: any, oldSec: any, oldTop: any, oldMacro: any;
beforeAll(async () => {
  dir = mkdtempSync(join(tmpdir(), "reader-74f25ca-")).replace(/[\\]/g, "/");
  execFileSync("tar", ["-x", "-C", dir], { input: execFileSync("git", ["-C", REPO, "archive", "--format=tar", "74f25ca", "cloud/src", "config"], { maxBuffer: 1 << 28 }) });
  const at = (f: string) => pathToFileURL(join(dir, "cloud/src/v213", f)).href;
  oldVm = await import(/* @vite-ignore */ at("v345-view-models.ts"));
  oldSec = await import(/* @vite-ignore */ at("v342-sec-growth.ts"));
  oldTop = await import(/* @vite-ignore */ at("v342-top20-card.ts"));
  oldMacro = await import(/* @vite-ignore */ at("macro-industry-product.ts"));
}, 120_000);
afterAll(() => { if (dir) rmSync(dir, { recursive: true, force: true }); });

const NL = String.fromCharCode(10);
/** v3.5.5 rule: the disclaimer wording without 目標價 (the old reader's lines are rewritten). */
const disclaimer = (xs: string[]) => xs.map(s => s.replace("不提供目標價或預測", "不提供價格預測").replace("非實績，不提供目標價", "非實績，不提供價格預測"));
/** Every visible string of a payload in order (`text`); a text answer is split into its lines. The alt texts are checked on their own: the carousels pack by bytes, so fewer bytes can move a bubble to the previous message. */
const visible = (v: unknown): string[] => !v || typeof v !== "object" ? [] : Array.isArray(v) ? v.flatMap(visible)
  : [...(typeof (v as { text?: unknown }).text === "string" ? [(v as { text: string }).text] : []), ...Object.values(v).flatMap(visible)];
const alts = (v: unknown) => (v as { altText: string }[]).map(m => m.altText);
const lines = (v: unknown): string[] => (typeof v === "string" ? [v] : visible(v)).flatMap(x => x.split(NL));
/** Drops every label matching `label` together with the value text that follows it. */
const dropPairs = (xs: string[], label: RegExp) => xs.filter((x, i) => !label.test(x) && !(i > 0 && label.test(xs[i - 1]!)));
/** The title of the cover (the first plain 「SEC 財報成長 Top20」) carries the pool. */
const retitle = (xs: string[], pool: number) => {
  const at = xs.indexOf("SEC 財報成長 Top20");
  return xs.map((x, i) => i === at ? `SEC 財報成長 Top20（觀察池 ${pool} 檔）` : x);
};
/** The first message's alt text names the pool and the rest keep their numbered form. */
const altsOk = (v: unknown, pool: number, price: string) => {
  const a = alts(v);
  expect(a[0]).toMatch(new RegExp(`^SEC 財報成長 Top20（觀察池 ${pool} 檔）總覽｜${price}｜非投資建議`));
  for (const [i, t] of a.slice(1).entries()) expect(t).toMatch(new RegExp(`^SEC 財報成長 Top20 接續 ${i + 1}｜`));
};
/** T1 on a company card: the 股價成長預估 block is label, method, then (a quoted name) the 6M/12M line and its as-of line. */
function dropPriceBlock(xs: string[]): string[] {
  const out: string[] = [];
  for (let i = 0; i < xs.length; i++) {
    if (xs[i] !== "股價成長預估") { out.push(xs[i]!); continue; }
    i += 1;   // its value
    if (/^6M .*僅百分比$/.test(xs[i + 1] ?? "")) i += 2;   // the 6M/12M line and the as-of line of the price block
  }
  return out;
}

describe("flag OFF: v3.5.4 against the live 3.5.3 (74f25ca)", () => {
  it("Top20 cards: no score, no model return, the pool in the title; nothing else moves", async () => {
    const { top20 } = await uxWorld();
    const old = lines(oldVm.buildTop20FlexFromViewModel(top20)), now = lines(buildTop20FlexFromViewModel(top20));
    let x = dropPairs(disclaimer(old), /^SEC 成長分 ?$/);
    x = dropPairs(x, /^｜股價成長估 12M $/);
    x = x.map(s => s === "｜營收 YoY " ? "營收 YoY " : s)   // the first stat of the row line lost its separator
      .map(s => s.replace(/^(12M預估｜.*)｜股價成長 .*$/, "$1"))
      .map(s => s.replace("SEC 成長分｜營收 YoY｜12M 股價成長估｜2Y 年化；", "營收 YoY｜2Y 年化；"));
    x = retitle(x, top20.coverage.screened_symbol_count);
    expect(x).toEqual(now);
    altsOk(buildTop20FlexFromViewModel(top20), top20.coverage.screened_symbol_count, "日收盤");
    expect(now.join(NL)).not.toMatch(/成長分|股價成長估|股價成長 |美股|全市場/);
    expect(old.filter(s => s === "SEC 成長分 ").length).toBe(20);   // the rule removed something: 20 rows
  });

  it("company cards: no score, no 股價成長預估 block", async () => {
    const { ux, shardOf } = await uxWorld();
    for (const t of ["MU", "SNDK", "AAOI"]) {
      const { shard } = await shardOf(t);
      shard.cards[t] = ux.cards![t];
      const old = lines(oldVm.buildCompanyCardFromViewModel(shard, t, {})), now = lines(buildCompanyCardFromViewModel(shard, t, {}));
      expect(dropPriceBlock(dropPairs(disclaimer(old), /^SEC 成長分$/)), t).toEqual(now);
      expect(now.join(NL), t).not.toMatch(/成長分|股價成長預估/);
      expect(old.includes("股價成長預估"), t).toBe(true);
    }
  });

  it("the text answers: no score on a row or on the company text; the pool in the title", async () => {
    const { env } = await world351();
    const doc = (await readV342Sealed(env))!;
    const top = disclaimer(lines(oldSec.buildV342Top20Messages(doc))).map(s => s.replace(/SEC 成長分 \d+\.\d{2}｜/, "")).map(s => s.replace("【SEC 財報成長 Top20｜", `【SEC 財報成長 Top20（觀察池 ${doc.coverage.screened_symbol_count} 檔）｜`));
    expect(top).toEqual(lines(buildV342Top20Messages(doc)));
    expect(disclaimer(lines(oldSec.formatV342Company(doc, "MU")).filter(s => !/^SEC 財報（不含股價）分數：/.test(s)))).toEqual(lines(formatV342Company(doc, "MU")));
    expect(lines(formatV342Company(doc, "MU")).join(NL)).not.toMatch(/分數|成長分/);
  });

  it("the macro card (FIX 1): no 機會分 in either flag state; it equals the 74f25ca builder with noScore on, which the flag-ON card already was", () => {
    const o = macroOverview();
    const oldDefault = lines(oldMacro.buildMacroTop5OverviewFlex(o)), now = lines(macroMessages());
    expect(oldDefault.join(NL)).toMatch(/機會分/);   // the rule removed something
    expect(now).toEqual(lines(oldMacro.buildMacroTop5OverviewFlex(o, true)));
    expect(lines(buildMacroTop5OverviewText(o))).toEqual(lines(oldMacro.buildMacroTop5OverviewText(o, true)));
    expect(lines(buildMacroTop5OverviewText(o)).join(NL)).not.toMatch(/機會分|分數/);
    const card = (o as any).industries[0];
    expect(lines(buildMacroIndustryCardFlex(card))).toEqual(lines(oldMacro.buildMacroIndustryCardFlex(card, true)));
    expect(lines(buildMacroIndustryCardText(card))).toEqual(lines(oldMacro.buildMacroIndustryCardText(card, true)));
    expect(now.join(NL)).not.toMatch(/機會分|分數/);
    // the rotation facts stay (v344-ui-restore: rank, rotation line, the figure move)
  });

  it("the legacy flex card: no score tile or column, the pool in the title", async () => {
    const { env } = await world351();
    const doc = (await readV342Sealed(env))!;
    const old = lines(oldTop.buildV342Top20FlexMessages(doc));
    let x = dropPairs(disclaimer(old), /^SEC 成長分$/).map(s => s.replace(/^(\d+\. [A-Z0-9.-]+)｜\d+\.\d{2}｜/, "$1｜")).map(s => s === "排名｜SEC 成長分｜年度營收 YoY" ? "排名｜年度營收 YoY" : s);
    x = retitle(x, doc.coverage.screened_symbol_count);
    expect(x).toEqual(lines(buildV342Top20FlexMessages(doc)));
    altsOk(buildV342Top20FlexMessages(doc), doc.coverage.screened_symbol_count, "無報價");
    expect(lines(buildV342Top20FlexMessages(doc)).join(NL)).not.toMatch(/成長分/);
  });
});
