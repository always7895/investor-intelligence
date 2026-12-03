// v3.5.1 (git ref 3a6ded9 = the live Worker) <-> v3.5.2 macro blob contract at render level, both ways.
// The sealed macro object gains an optional `rotation_history`: the live Worker reads the overview by named fields and must render the same bytes
// with or without it; this Worker must render a live seal (no key) and a malformed key without losing the Top5.
import { execFileSync } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, rmSync } from "node:fs";
import { resolve } from "node:path";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { assertLineMessages } from "../src/line-messages";
import { buildMacroTop5OverviewFlex, buildMacroTop5OverviewText, macroOverviewState } from "../src/v213/macro-industry-product";
import { rotationHistoryLines } from "../src/v213/v342-macro";

const REF = "3a6ded9";
const REF_DIR = resolve(__dirname, ".ref-v352m");
type Doc = Record<string, any>;
const fixture = () => JSON.parse(readFileSync(resolve(__dirname, "fixtures/v344-macro-body.json"), "utf-8")) as Doc;
const HISTORY = { v: 1, since: "2026-10-01", events: [{ d: "2026-10-12", in: [["networking", "網通", "BLS PPI 年增 +3.1%→+12.3%"]], out: [["aerospace", "航太", "SEC 營收年增 +9.0%→+1.2%"]] }] };
let oldState: (raw: unknown) => any, oldFlex: (o: any) => unknown, oldText: (o: any) => unknown;

beforeAll(async () => {
  rmSync(REF_DIR, { recursive: true, force: true }); mkdirSync(REF_DIR, { recursive: true });
  execFileSync("git", ["archive", "--format=tar", "-o", resolve(REF_DIR, "ref.tar"), REF, "cloud/src", "config"], { cwd: resolve(__dirname, "../..") });
  execFileSync("tar", ["-xf", "ref.tar"], { cwd: REF_DIR });
  expect(existsSync(resolve(REF_DIR, "cloud/src/v213/macro-industry-product.ts"))).toBe(true);
  const mod = await import(/* @vite-ignore */ resolve(REF_DIR, "cloud/src/v213/macro-industry-product.ts"));
  oldState = mod.macroOverviewState; oldFlex = mod.buildMacroTop5OverviewFlex; oldText = mod.buildMacroTop5OverviewText;
});
afterAll(() => rmSync(REF_DIR, { recursive: true, force: true }));

describe("macro blob with and without rotation_history", () => {
  it("the live (3a6ded9) Worker validates and renders the new blob exactly as the old one", () => {
    const old = fixture(), next = { ...fixture(), rotation_history: HISTORY };
    const a = oldState(old), b = oldState(next);
    expect([a.kind, b.kind]).toEqual(["VALID", "VALID"]);
    expect(JSON.stringify(b.overview)).toBe(JSON.stringify(a.overview));
    expect(JSON.stringify(oldFlex(b.overview))).toBe(JSON.stringify(oldFlex(a.overview)));
    expect(JSON.stringify(oldText(b.overview))).toBe(JSON.stringify(oldText(a.overview)));
  });
  it("the builder option noScore false still equals the live Worker (no Worker path uses it since v3.5.4: the default is noScore true)", () => {
    const overview = (oldState(fixture()) as any).overview;
    expect(JSON.stringify(buildMacroTop5OverviewFlex(overview, false))).toBe(JSON.stringify(oldFlex(overview)));
    expect(JSON.stringify(buildMacroTop5OverviewText(overview, false))).toBe(JSON.stringify(oldText(overview)));
    expect(JSON.stringify(buildMacroTop5OverviewFlex(overview))).not.toContain("機會分");
    expect(JSON.stringify(buildMacroTop5OverviewFlex(overview, true))).not.toContain("機會分");
  });
  it("this Worker validates and renders the same Top5 with the key, without it and with a malformed one", () => {
    const base = macroOverviewState(fixture());
    expect(base.kind).toBe("VALID");
    const flexBase = JSON.stringify(buildMacroTop5OverviewFlex((base as any).overview));
    for (const rotation_history of [HISTORY, undefined, "x", { v: 1, since: 3, events: "bad" }]) {
      const s = macroOverviewState({ ...fixture(), ...(rotation_history === undefined ? {} : { rotation_history }) });
      expect(s.kind).toBe("VALID");
      const out = buildMacroTop5OverviewFlex((s as any).overview);
      assertLineMessages(out);
      expect(JSON.stringify(out)).toBe(flexBase);
      assertLineMessages(buildMacroTop5OverviewText((s as any).overview));
    }
  });
  it("the history lines: both blob generations give a recompute line, only the new one gives the rotation", () => {
    const at = "2026-10-19T08:00:00Z";
    const old = rotationHistoryLines(fixture(), at);
    expect(old).toHaveLength(2);
    expect(old[1]).toContain("上次重算：10-19 16:00（台北）");
    const next = rotationHistoryLines({ ...fixture(), rotation_history: HISTORY }, at);
    expect(next.join("\n")).toContain("移入 網通：BLS PPI 年增 +3.1%→+12.3%");
    expect(next.join("\n")).toContain("移出 航太：SEC 營收年增 +9.0%→+1.2%");
    expect(rotationHistoryLines({ ...fixture(), rotation_history: { v: 1, since: 3, events: "bad" } }, at)).toEqual(old);
  });
});
