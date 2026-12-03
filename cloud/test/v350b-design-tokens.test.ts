// v3.5.0b B3: the design tokens (Taiwan convention: up red, down green) drive every sign colour, and stay AA on the card grounds.
import { describe, expect, it } from "vitest";
import { TOKENS } from "../src/v213/design-tokens";
import { readdirSync, readFileSync as readSrc } from "node:fs";
import { resolve as resolvePath } from "node:path";
import { LINE_THEME as T, accentKpiTile, isZeroMove, noticeBanner, richText, signColor } from "../src/v213/line-theme";

const lum = (hex: string) => {
  const [r, g, b] = [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16) / 255).map(c => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r! + 0.7152 * g! + 0.0722 * b!;
};
const contrast = (a: string, b: string) => (Math.max(lum(a), lum(b)) + 0.05) / (Math.min(lum(a), lum(b)) + 0.05);

describe("design tokens", () => {
  it("a signed rise is red, a signed fall green, an unsigned figure ink, anything else the note grey", () => {
    expect(signColor("+3.2%")).toBe(TOKENS.up);
    expect(signColor("-3.2%")).toBe(TOKENS.down);
    expect(signColor("−3.2%")).toBe(TOKENS.down);
    expect(signColor("75.0%")).toBe(T.ink);
    expect(signColor("未揭露")).toBe(TOKENS.note);
  });
  it("zero change (+0.0%, -0.0%, +0, −0.00%) is neutral grey in every colouring path; +0.05% is still a rise", () => {
    for (const z of ["+0.0%", "-0.0%", "−0.00%", "+0", "+0.0 pp"]) { expect(isZeroMove(z), z).toBe(true); expect(signColor(z), z).toBe(TOKENS.neutral); }
    expect(isZeroMove("+0.05%")).toBe(false); expect(signColor("+0.05%")).toBe(TOKENS.up); expect(signColor("-0.1%")).toBe(TOKENS.down);
    expect(JSON.stringify(accentKpiTile("x", "≥+0.0%"))).toContain(TOKENS.neutral);
    expect(JSON.stringify(accentKpiTile("x", "≥+0.0%"))).not.toContain(TOKENS.up);
    const spans = (richText("a +0.0% b +2.0% c -1.0% d", "xs") as { contents: { text: string; color: string }[] }).contents;
    expect(spans.find(s => s.text === "+0.0%")!.color).toBe(TOKENS.neutral);
    expect(spans.find(s => s.text === "+2.0%")!.color).toBe(TOKENS.up);
  });
  it("red only means up: every alert/risk colour is the amber token, the up-red hex lives only in design-tokens.ts, and alert text stays AA", () => {
    expect([T.negative, T.paleNegative, T.headerAlert]).toEqual([TOKENS.alert, TOKENS.alertTint, TOKENS.alertOnDark]);
    for (const c of [T.negative, T.paleNegative, T.headerAlert, T.caution, T.paleCaution]) expect(c.toUpperCase(), c).not.toBe(TOKENS.up);
    expect(JSON.stringify(noticeBanner("negative", "t", "b"))).not.toContain(TOKENS.up);
    const dir = resolvePath(__dirname, "../src");
    const files = (d: string): string[] => readdirSync(d, { withFileTypes: true }).flatMap(e => e.isDirectory() ? files(resolvePath(d, e.name)) : e.name.endsWith(".ts") ? [resolvePath(d, e.name)] : []);
    const hits = files(dir).filter(f => !f.endsWith("design-tokens.ts") && readSrc(f, "utf-8").toUpperCase().includes(TOKENS.up));
    expect(hits).toEqual([]);
    // an alert never reads through the up colour: no source line mixes the alert tokens with T.up / signColor
    for (const f of files(dir)) for (const line of readSrc(f, "utf-8").split("\n")) if (/T\.(?:negative|paleNegative|headerAlert)/.test(line)) expect(line, f).not.toMatch(/T\.up\b|signColor/);
    for (const [fg, bg] of [[TOKENS.alert, T.paper], [TOKENS.alert, TOKENS.alertTint], [TOKENS.alertOnDark, T.headerBackground]] as const) expect(contrast(fg, bg)).toBeGreaterThanOrEqual(4.5);
  });
  it("LINE_THEME takes the header, card, note and up/down colours from the tokens", () => {
    expect([T.headerBackground, T.paper, T.subtle, T.up, T.down]).toEqual([TOKENS.headerDark, TOKENS.card, TOKENS.note, TOKENS.up, TOKENS.down]);
  });
  it("up and down stay at 4.5:1 on the card, the soft tint and the accent tints", () => {
    for (const ground of [T.paper, T.soft, T.accentTint, T.slateTint]) for (const color of [TOKENS.up, TOKENS.down]) expect(contrast(color, ground)).toBeGreaterThanOrEqual(4.5);
  });
});

// Payload contract against the v3.5.0-r1 Worker (git ba0d672), both ways, at render level: a body sealed with the new method names renders on the old
// Worker, and a body sealed with the old coded names renders on this one with the same text as the new names.
import { execFileSync } from "node:child_process";
import { mkdirSync, readFileSync, rmSync } from "node:fs";
import { resolve } from "node:path";
import { afterAll, beforeAll } from "vitest";
import { estimateLines, parseEstimateLadders } from "../src/v213/v345-view-models";

describe("estimate label payload contract vs ba0d672", () => {
  const REF_DIR = resolve(__dirname, ".ref-v350r1");
  const MU = JSON.parse(readFileSync(resolve(__dirname, "fixtures/v346-estimate-ladders.json"), "utf-8")).MU;
  let ref: typeof import("../src/v213/v345-view-models");
  beforeAll(async () => {
    rmSync(REF_DIR, { recursive: true, force: true }); mkdirSync(REF_DIR, { recursive: true });
    execFileSync("git", ["archive", "--format=tar", "-o", resolve(REF_DIR, "ref.tar"), "ba0d672", "cloud/src", "config"], { cwd: resolve(__dirname, "../..") });
    execFileSync("tar", ["-xf", "ref.tar"], { cwd: REF_DIR });
    ref = await import(/* @vite-ignore */ resolve(REF_DIR, "cloud/src/v213/v345-view-models.ts"));
  });
  afterAll(() => rmSync(REF_DIR, { recursive: true, force: true }));
  const withLabel = (lv: number, label: string) => { const b = JSON.parse(JSON.stringify(MU)); b.rev = { ...b.rev, lv, label }; return b; };

  it("the ba0d672 Worker parses and renders a body with the new method names; this Worker renders old and new names alike", () => {
    [["公司財測", "公司財測"], ["分析師共識(>=3家)", "分析師共識(>=3家)"], ["趨勢法", "趨勢法 TREND_YOY_V1"], ["歷史年增", "歷史年增 HISTORY_YOY_V1"], ["同層成長中位數", "同層成長中位數"]]
      .forEach(([name, old], i) => {
        const fresh = withLabel(i + 1, name!), legacy = withLabel(i + 1, old!);
        expect(ref.parseEstimateLadders(JSON.parse(JSON.stringify(fresh))), name).not.toBeNull();
        expect(() => ref.estimateLines(fresh)).not.toThrow();
        expect(parseEstimateLadders(JSON.parse(JSON.stringify(legacy))), old).not.toBeNull();
        expect(JSON.stringify(estimateLines(legacy))).toBe(JSON.stringify(estimateLines(fresh)));
      });
  });
});
