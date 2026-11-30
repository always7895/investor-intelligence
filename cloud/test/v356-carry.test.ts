// v3.5.6 (S22) K2 / K3: a preferred / note code shows the issuer's common-stock card with one line; a covered non-US card carries one fact line.
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";
import { parseQuery } from "../src/core";
import { assertLineMessages } from "../src/line-messages";
import { NON_US_NOTE, SECONDARY_NOTE, secondaryKind, withNote } from "../src/v213/v348-lookup";
import { v342SecLineAnswer } from "../src/v213/v342-sec-growth";
import { GENERATED, sealedEnvWithViewModels } from "./v345-vm-fixture";

const LK = JSON.parse(readFileSync(resolve(__dirname, "../../tests/fixtures/v348-lookup-lk.json"), "utf-8"));
afterEach(() => { vi.useRealTimers(); });
async function ask(env: unknown, query: string): Promise<string | null> {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(Date.parse(GENERATED) + 3600_000);
  const out = await v342SecLineAnswer(env as never, parseQuery(query));
  return out === null ? null : typeof out === "string" ? out : JSON.stringify(out);
}
const count = (s: string, w: string) => s.split(w).length - 1;

describe("K2 security type", () => {
  it("classifies by symbol shape, SEC class or note title; an ordinary code is null", () => {
    expect(secondaryKind("MU-PA")).toEqual({ issuer: "MU" });
    for (const dotted of ["AI.PA", "X.PR", "Y.UN", "Y.U", "ABC.WS"]) expect(secondaryKind(dotted), dotted).toBeNull();
    expect(secondaryKind("BRK-B")).toBeNull();
    expect(secondaryKind("ET", "Energy Transfer LP Common Units", "UNIT")).toBeNull();   // MLP / trust common units are their own company
    expect(secondaryKind("XYZ-NT", "Acme Corp 6.5% Senior Notes due 2030")).toEqual({ issuer: null });
    expect(secondaryKind("XYZ/P", "Acme Series A", "PREFERRED_STOCK")).toEqual({ issuer: null });
    expect(secondaryKind("PDEX", "Pro-Dex Inc", "PREFERRED_STOCK")).toBeNull();   // plain ticker: the name regex mislabels it
    expect(secondaryKind("BAC-PL", "Bank of America 5.5% Preferred", "PREFERRED_STOCK")).toEqual({ issuer: "BAC" });
    expect(secondaryKind("MU", "Micron Technology Inc Common Stock", "COMMON_STOCK")).toBeNull();
    expect(secondaryKind("HPS-A")).toBeNull();
  });
  it("a preferred code shows the issuer card with one line; an issuer outside the seal falls to the named unknown reason", async () => {
    const env = await sealedEnvWithViewModels({ lk: LK });
    const out = (await ask(env, "MU-PA"))!;
    expect(count(out, SECONDARY_NOTE)).toBe(1);
    expect(out).toContain("SEC 公司分析");
    expect(await ask(env, "ZZZZ-PA")).toContain("UNKNOWN_SYMBOL");
    expect(await ask(env, "ZZZZ-PA")).not.toContain("優先股");
    for (const q of ["AI.PA", "X.PR", "Y.UN", "MU.PA"]) expect(await ask(env, q), q).not.toContain(SECONDARY_NOTE);
    expect(await ask(env, "BRK-B")).not.toContain(SECONDARY_NOTE);
    expect(await ask(env, "Top20 公司 MU-PA")).toContain(SECONDARY_NOTE);
    expect(await ask(env, "SOI.PA")).toContain("SOI.PA");   // a Paris listing is still the lookup row, not a preferred
    expect(await ask(env, "SOI.PA")).not.toContain(SECONDARY_NOTE);
  });
});

describe("K3 non-US card line", () => {
  it("a covered non-US company card carries the fact line once; a US card does not", async () => {
    const env = await sealedEnvWithViewModels({ lk: LK });
    for (const q of ["SAMSUNG", "SIVE.ST", "IBIDEN"]) expect(count((await ask(env, q))!, NON_US_NOTE), q).toBe(1);
    expect(await ask(env, "MU")).not.toContain(NON_US_NOTE);
    expect(await ask(env, "IQE.L")).not.toContain(NON_US_NOTE);   // identity-only row: its own text already says so
  });
});

describe("the note never adds a message", () => {
  it("a card at the 5-message maximum keeps its last (options-uncovered) message and stays valid LINE", async () => {
    const env = await sealedEnvWithViewModels({ lk: LK });
    vi.useFakeTimers({ toFake: ["Date"] }); vi.setSystemTime(Date.parse(GENERATED) + 3600_000);
    const card = (await v342SecLineAnswer(env as never, parseQuery("SAMSUNG"))) as any[];
    const five = [...card, ...[1, 2, 3].map(i => ({ type: "text", text: `option ${i}` })), { type: "text", text: "OPTIONS_UNCOVERED" }].slice(0, 5);
    const out = withNote(five as never, NON_US_NOTE) as any[];
    expect(out).toHaveLength(five.length);
    expect(out.at(-1).text).toBe("OPTIONS_UNCOVERED");
    expect(JSON.stringify(out[0])).toContain(NON_US_NOTE);
    assertLineMessages(out.filter(m => m.type === "flex") as never);
    expect(card).toHaveLength(1);   // the live answer itself: one card message, the line inside its bubble
  });
});
