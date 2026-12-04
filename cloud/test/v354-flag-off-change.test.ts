// v3.5.4 (S17): flag-OFF output diff rules against 74f25ca (3.5.3 release).
import { rmSync } from "node:fs";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { afterAll, beforeAll, beforeEach, afterEach, describe, expect, it, vi } from "vitest";
import { buildCompanyCardFromViewModel, buildTop20FlexFromViewModel } from "../src/v213/v345-view-models";
import { buildV342Top20FlexMessages } from "../src/v213/v342-top20-card";
import { buildV342Top20Messages, formatV342Company, readV342Sealed } from "../src/v213/v342-sec-growth";
import { resetAdmissionToReal } from "./synthetic-option-admission";
import { fakeNow, macroMessages, macroOverview, world351 } from "./v352-world";
import { buildMacroIndustryCardFlex, buildMacroIndustryCardText, buildMacroTop5OverviewText } from "../src/v213/macro-industry-product";
import { uxWorld } from "./v352-ux-world";
import { textsOf } from "./helpers/flex-assert";
import { gitArchiveTemp } from "./helpers/v342-world-helper";

vi.mock("../src/v213/public-options-admission", async importOriginal => { const real = await importOriginal<typeof import("../src/v213/public-options-admission")>(); return { ...real, admitPublicOption: vi.fn(real.admitPublicOption) }; });
beforeEach(() => { resetAdmissionToReal(); fakeNow(); });
afterEach(() => { vi.useRealTimers(); });
const NL = "\n";
let dir = "", oldVm: any, oldSec: any, oldTop: any, oldMacro: any;
beforeAll(async () => { dir = gitArchiveTemp("74f25ca", "74f25ca"); [oldVm, oldSec, oldTop, oldMacro] = await Promise.all(["v345-view-models.ts", "v342-sec-growth.ts", "v342-top20-card.ts", "macro-industry-product.ts"].map(f => import(/* @vite-ignore */ pathToFileURL(join(dir, "cloud/src/v213", f)).href))); }, 120_000);
afterAll(() => { if (dir) rmSync(dir, { recursive: true, force: true }); });
const disclaimer = (xs: string[]) => xs.map(s => s.replace("不提供目標價或預測", "不提供價格預測").replace("非實績，不提供目標價", "非實績，不提供價格預測"));
const lines = (v: unknown): string[] => (typeof v === "string" ? [v] : textsOf(v, true)).flatMap(x => x.split(NL));
const dropPairs = (xs: string[], label: RegExp) => xs.filter((x, i) => !label.test(x) && !(i > 0 && label.test(xs[i - 1]!)));
const retitle = (xs: string[], pool: number) => { const at = xs.indexOf("SEC 財報成長 Top20"); return xs.map((x, i) => i === at ? `SEC 財報成長 Top20（觀察池 ${pool} 檔）` : x); };
const altsOk = (v: unknown, pool: number, price: string) => { const a = (v as { altText: string }[]).map(m => m.altText); expect(a[0]).toMatch(new RegExp(`^SEC 財報成長 Top20（觀察池 ${pool} 檔）總覽｜${price}｜非投資建議`)); for (const [i, t] of a.slice(1).entries()) expect(t).toMatch(new RegExp(`^SEC 財報成長 Top20 接續 ${i + 1}｜`)); };
const dropPriceBlock = (xs: string[]): string[] => { const out: string[] = []; for (let i = 0; i < xs.length; i++) { if (xs[i] !== "股價成長預估") { out.push(xs[i]!); continue; } i += 1; if (/^6M .*僅百分比$/.test(xs[i + 1] ?? "")) i += 2; } return out; };
describe("flag OFF: v3.5.4 against the live 3.5.3 (74f25ca)", () => {
  it("Top20 cards: no score, no model return, the pool in the title; nothing else moves", async () => {
    const { top20 } = await uxWorld(), old = lines(oldVm.buildTop20FlexFromViewModel(top20)), now = lines(buildTop20FlexFromViewModel(top20));
    const x = retitle(dropPairs(dropPairs(disclaimer(old), /^SEC 成長分 ?$/), /^｜股價成長估 12M $/).map(s => (s === "｜營收 YoY " ? "營收 YoY " : s).replace(/^(12M預估｜.*)｜股價成長 .*$/, "$1").replace("SEC 成長分｜營收 YoY｜12M 股價成長估｜2Y 年化；", "營收 YoY｜2Y 年化；")), top20.coverage.screened_symbol_count);
    expect(x).toEqual(now); altsOk(buildTop20FlexFromViewModel(top20), top20.coverage.screened_symbol_count, "日收盤");
    expect(now.join(NL)).not.toMatch(/成長分|股價成長估|股價成長 |美股|全市場/); expect(old.filter(s => s === "SEC 成長分 ").length).toBe(20);
  });
  it("company cards: no score, no 股價成長預估 block", async () => {
    const { ux, shardOf } = await uxWorld();
    for (const t of ["MU", "SNDK", "AAOI"]) { const { shard } = await shardOf(t); shard.cards[t] = ux.cards![t]; const old = lines(oldVm.buildCompanyCardFromViewModel(shard, t, {})), now = lines(buildCompanyCardFromViewModel(shard, t, {})); expect(dropPriceBlock(dropPairs(disclaimer(old), /^SEC 成長分$/)), t).toEqual(now); expect(now.join(NL), t).not.toMatch(/成長分|股價成長預估/); expect(old.includes("股價成長預估"), t).toBe(true); }
  });
  it("the text answers: no score on a row or on the company text; the pool in the title", async () => {
    const doc = (await readV342Sealed((await world351()).env))!;
    const top = disclaimer(lines(oldSec.buildV342Top20Messages(doc))).map(s => s.replace(/SEC 成長分 \d+\.\d{2}｜/, "").replace("【SEC 財報成長 Top20｜", `【SEC 財報成長 Top20（觀察池 ${doc.coverage.screened_symbol_count} 檔）｜`));
    expect(top).toEqual(lines(buildV342Top20Messages(doc)));
    expect(disclaimer(lines(oldSec.formatV342Company(doc, "MU")).filter(s => !/^SEC 財報（不含股價）分數：/.test(s)))).toEqual(lines(formatV342Company(doc, "MU"))); expect(lines(formatV342Company(doc, "MU")).join(NL)).not.toMatch(/分數|成長分/);
  });
  it("the macro card (FIX 1): no 機會分 in either flag state; it equals the 74f25ca builder with noScore on, which the flag-ON card already was", () => {
    const o = macroOverview(), now = lines(macroMessages()), card = (o as any).industries[0];
    expect(lines(oldMacro.buildMacroTop5OverviewFlex(o)).join(NL)).toMatch(/機會分/); expect(now).toEqual(lines(oldMacro.buildMacroTop5OverviewFlex(o, true)));
    expect(lines(buildMacroTop5OverviewText(o))).toEqual(lines(oldMacro.buildMacroTop5OverviewText(o, true))); expect(lines(buildMacroTop5OverviewText(o)).join(NL)).not.toMatch(/機會分|分數/);
    expect(lines(buildMacroIndustryCardFlex(card))).toEqual(lines(oldMacro.buildMacroIndustryCardFlex(card, true))); expect(lines(buildMacroIndustryCardText(card))).toEqual(lines(oldMacro.buildMacroIndustryCardText(card, true))); expect(now.join(NL)).not.toMatch(/機會分|分數/);
  });
  it("the legacy flex card: no score tile or column, the pool in the title", async () => {
    const doc = (await readV342Sealed((await world351()).env))!;
    const x = retitle(dropPairs(disclaimer(lines(oldTop.buildV342Top20FlexMessages(doc))), /^SEC 成長分$/).map(s => s.replace(/^(\d+\. [A-Z0-9.-]+)｜\d+\.\d{2}｜/, "$1｜").replace(/^排名｜SEC 成長分｜年度營收 YoY$/, "排名｜年度營收 YoY")), doc.coverage.screened_symbol_count);
    expect(x).toEqual(lines(buildV342Top20FlexMessages(doc))); altsOk(buildV342Top20FlexMessages(doc), doc.coverage.screened_symbol_count, "無報價"); expect(lines(buildV342Top20FlexMessages(doc)).join(NL)).not.toMatch(/成長分/);
  });
});
