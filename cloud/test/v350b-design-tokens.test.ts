// v3.5.0b B3: design tokens drive every sign colour and stay AA on the card grounds; estimate label contract vs ba0d672.
import { readdirSync, readFileSync, rmSync } from "node:fs";
import { resolve } from "node:path";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { TOKENS } from "../src/v213/design-tokens";
import { LINE_THEME as T, accentKpiTile, isZeroMove, noticeBanner, richText, signColor } from "../src/v213/line-theme";
import { estimateLines, parseEstimateLadders } from "../src/v213/v345-view-models";
import { gitArchiveInto } from "./helpers/v342-world-helper";

const lum = (hex: string) => { const [r, g, b] = [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16) / 255).map(c => c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4); return 0.2126 * r! + 0.7152 * g! + 0.0722 * b!; };
const contrast = (a: string, b: string) => (Math.max(lum(a), lum(b)) + 0.05) / (Math.min(lum(a), lum(b)) + 0.05);
describe("design tokens", () => {
  it("a signed rise is red, a signed fall green, an unsigned figure ink, anything else the note grey", () => { for (const [inp, exp] of [["+3.2%", TOKENS.up], ["-3.2%", TOKENS.down], ["−3.2%", TOKENS.down], ["75.0%", T.ink], ["未揭露", TOKENS.note]] as const) expect(signColor(inp)).toBe(exp); });
  it("zero change (+0.0%, -0.0%, +0, −0.00%) is neutral grey in every colouring path; +0.05% is still a rise", () => {
    for (const z of ["+0.0%", "-0.0%", "−0.00%", "+0", "+0.0 pp"]) { expect(isZeroMove(z), z).toBe(true); expect(signColor(z), z).toBe(TOKENS.neutral); }
    expect(isZeroMove("+0.05%")).toBe(false); expect(signColor("+0.05%")).toBe(TOKENS.up); expect(signColor("-0.1%")).toBe(TOKENS.down);
    expect(JSON.stringify(accentKpiTile("x", "≥+0.0%"))).toContain(TOKENS.neutral); expect(JSON.stringify(accentKpiTile("x", "≥+0.0%"))).not.toContain(TOKENS.up);
    const spans = (richText("a +0.0% b +2.0% c -1.0% d", "xs") as { contents: { text: string; color: string }[] }).contents; expect(spans.find(s => s.text === "+0.0%")!.color).toBe(TOKENS.neutral); expect(spans.find(s => s.text === "+2.0%")!.color).toBe(TOKENS.up);
  });
  it("red only means up: every alert/risk colour is the amber token, the up-red hex lives only in design-tokens.ts, and alert text stays AA", () => {
    expect([T.negative, T.paleNegative, T.headerAlert]).toEqual([TOKENS.alert, TOKENS.alertTint, TOKENS.alertOnDark]);
    for (const c of [T.negative, T.paleNegative, T.headerAlert, T.caution, T.paleCaution]) expect(c.toUpperCase(), c).not.toBe(TOKENS.up);
    expect(JSON.stringify(noticeBanner("negative", "t", "b"))).not.toContain(TOKENS.up);
    const files = (d: string): string[] => readdirSync(d, { withFileTypes: true }).flatMap(e => e.isDirectory() ? files(resolve(d, e.name)) : e.name.endsWith(".ts") ? [resolve(d, e.name)] : []);
    const allSrc = files(resolve(__dirname, "../src")); expect(allSrc.filter(f => !f.endsWith("design-tokens.ts") && readFileSync(f, "utf-8").toUpperCase().includes(TOKENS.up))).toEqual([]);
    for (const f of allSrc) for (const line of readFileSync(f, "utf-8").split("\n")) if (/T\.(?:negative|paleNegative|headerAlert)/.test(line)) expect(line, f).not.toMatch(/T\.up\b|signColor/);
    for (const [fg, bg] of [[TOKENS.alert, T.paper], [TOKENS.alert, TOKENS.alertTint], [TOKENS.alertOnDark, T.headerBackground]] as const) expect(contrast(fg, bg)).toBeGreaterThanOrEqual(4.5);
  });
  it("LINE_THEME takes the header, card, note and up/down colours from the tokens", () => { expect([T.headerBackground, T.paper, T.subtle, T.up, T.down]).toEqual([TOKENS.headerDark, TOKENS.card, TOKENS.note, TOKENS.up, TOKENS.down]); });
  it("up and down stay at 4.5:1 on the card, the soft tint and the accent tints", () => { for (const ground of [T.paper, T.soft, T.accentTint, T.slateTint]) for (const color of [TOKENS.up, TOKENS.down]) expect(contrast(color, ground)).toBeGreaterThanOrEqual(4.5); });
});
describe("estimate label payload contract vs ba0d672", () => {
  const REF_DIR = resolve(__dirname, ".ref-v350r1"), MU = JSON.parse(readFileSync(resolve(__dirname, "fixtures/v346-estimate-ladders.json"), "utf-8")).MU; let ref: typeof import("../src/v213/v345-view-models");
  beforeAll(async () => { gitArchiveInto("ba0d672", REF_DIR); ref = await import(/* @vite-ignore */ resolve(REF_DIR, "cloud/src/v213/v345-view-models.ts")); });
  afterAll(() => rmSync(REF_DIR, { recursive: true, force: true }));
  const withLabel = (lv: number, label: string) => { const b = JSON.parse(JSON.stringify(MU)); b.rev = { ...b.rev, lv, label }; return b; };
  it("the ba0d672 Worker parses and renders a body with the new method names; this Worker renders old and new names alike", () => {
    [["公司財測", "公司財測"], ["分析師共識(>=3家)", "分析師共識(>=3家)"], ["趨勢法", "趨勢法 TREND_YOY_V1"], ["歷史年增", "歷史年增 HISTORY_YOY_V1"], ["同層成長中位數", "同層成長中位數"]].forEach(([name, old], i) => {
      const fresh = withLabel(i + 1, name!), legacy = withLabel(i + 1, old!);
      expect(ref.parseEstimateLadders(JSON.parse(JSON.stringify(fresh))), name).not.toBeNull(); expect(() => ref.estimateLines(fresh)).not.toThrow();
      expect(parseEstimateLadders(JSON.parse(JSON.stringify(legacy))), old).not.toBeNull(); expect(JSON.stringify(estimateLines(legacy))).toBe(JSON.stringify(estimateLines(fresh)));
    });
  });
});
