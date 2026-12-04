// v3.4.8 (8a): sealed T05 quote on Top20 rows and company cards through v342SecLineAnswer + v3.4.7 payload contract.
import { existsSync, readFileSync, rmSync } from "node:fs";
import { resolve } from "node:path";
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { assertLineMessages } from "../src/line-messages";
import { parseQuery } from "../src/core";
import { parseV345CompanyViewModel, parseV345Top20ViewModel } from "../src/v213/v345-view-models";
import { canonicalJson, isUtcIso, numClamp, reqInt, TICKER_RE } from "../src/v213/shared-kit";
import { v342SecLineAnswer } from "../src/v213/v342-sec-growth";
import { GENERATED, sealedEnvWithViewModels } from "./v345-vm-fixture";
import { hasAll } from "./helpers/flex-assert";
import { gitArchiveInto, vmBase, vmEmptyCard, vmRow, vmShard } from "./helpers/v342-world-helper";

const T0 = Date.parse(GENERATED), Q = { q: { p: 40.9, c: "USD", d: "2026-11-27", mc: 3.7e9, r6: 12.3, r1: -45.6 } }, NQ = { nq: "QUARANTINED" }, V347_REF = "ca47ef9", REF_DIR = resolve(__dirname, ".ref-v347");
afterEach(() => { vi.useRealTimers(); });
async function ask(env: unknown, query: string, at = T0 + 3600_000): Promise<string> { vi.useFakeTimers({ toFake: ["Date"] }); vi.setSystemTime(at); const out = await v342SecLineAnswer(env as never, parseQuery(query)); if (Array.isArray(out) && out.every(m => (m as { type: string }).type === "flex")) assertLineMessages(out as never); return JSON.stringify(out); }
describe("sealed quote on the production route", () => {
  it("Top20 rows and the company card show price, date, market cap, 6M and 1Y; a row without a quote shows its reason", async () => {
    const env = await sealedEnvWithViewModels({ quotes: { AAOI: Q, MU: NQ } }), top = await ask(env, "Top20"), card = await ask(env, "Top20 公司 AAOI");
    hasAll(top, ["收盤價", "USD 40.9（2026-11-27）", "USD 3.7B", "+12.3%／-45.6%", "日收盤價，非即時", "無報價（QUARANTINED）", "無報價（無已核准來源）"]);
    hasAll(card, ["USD 40.9（2026-11-27）", "日收盤價（非即時）"]); expect(card).not.toContain("價格 無報價"); expect(await ask(env, "Top20 公司 MU")).toContain("無報價（QUARANTINED）");
  });
  it("a v3.4.7 seal (no q, no nq) renders NO_QUOTE exactly as before", async () => {
    const env = await sealedEnvWithViewModels(), top = await ask(env, "Top20"), card = await ask(env, "Top20 公司 AAOI");
    expect(top).toContain("價格 無報價｜非投資建議"); expect(top).not.toContain("收盤價"); expect(card).toContain("股價／已實現報酬：無報價"); expect(card).not.toContain("收盤價");
  });
  it("an invalid quote is dropped, never fatal: the row and the card still render with NO_QUOTE", async () => {
    const env = await sealedEnvWithViewModels({ quotes: { AAOI: { q: { p: -1, c: "usd", d: "2026-11-27" }, nq: "x" }, MU: { q: { ...Q.q, r6: 1e9 } } } }), top = await ask(env, "Top20");
    expect(top).toContain("應用光電"); expect(top).not.toContain("收盤價"); expect(await ask(env, "Top20 公司 AAOI")).toContain("價格 無報價");
  });
  it("the stale banner and the quote line coexist within the render-check limits", async () => { hasAll(await ask(await sealedEnvWithViewModels({ quotes: { AAOI: Q } }), "Top20", T0 + 10 * 3600_000), ["舊資料", "收盤價"]); });
});
describe("v3.4.7 <-> v3.4.8 payload contract", () => {
  let parseTop20Ref: any, parseCompanyRef: any, buildTop20Ref: any, buildCompanyRef: any;
  beforeAll(async () => { gitArchiveInto(V347_REF, REF_DIR); expect(existsSync(resolve(REF_DIR, "cloud/src/v213/v345-view-models.ts"))).toBe(true); ({ parseV345Top20ViewModel: parseTop20Ref, parseV345CompanyViewModel: parseCompanyRef, buildTop20FlexFromViewModel: buildTop20Ref, buildCompanyCardFromViewModel: buildCompanyRef } = await import(/* @vite-ignore */ resolve(REF_DIR, "cloud/src/v213/v345-view-models.ts"))); });
  afterAll(() => rmSync(REF_DIR, { recursive: true, force: true }));
  it("each Worker parses AND renders the other's Top20 and company bodies (price_state stays the NO_QUOTE literal; q, nq, rot and lk are additive)", () => {
    const sha = "d".repeat(64), now = T0 + 60_000, lk = JSON.parse(readFileSync(resolve(__dirname, "../../tests/fixtures/v348-lookup-lk.json"), "utf-8")), rot = { v: 1, q: "2026Q3", label: null, co: [["T1", 1, "NEW", "首次排名"]], ind: [["alpha", "Synthetic alpha", 1, "NEW", "首次排名"]] };
    for (const [extra, label] of [[{}, "v3.4.7 body"], [Q, "v3.4.8 body with q"], [NQ, "v3.4.8 body with nq"]] as const) {
      const body = vmBase(GENERATED, sha, { rot, rows: Array.from({ length: 20 }, (_, i) => vmRow(i + 1, extra)) }), shard = vmShard({ AAOI: vmEmptyCard("AAOI", extra) }, GENERATED, sha, { lk }), refTop = parseTop20Ref(structuredClone(body), sha, now), refShard = parseCompanyRef(structuredClone(shard), sha, now);
      expect(refTop, `ref reads ${label}`).not.toBeNull(); expect(parseV345Top20ViewModel(structuredClone(body), sha, now), `cur reads ${label}`).not.toBeNull();
      expect(refShard, `ref reads card ${label}`).not.toBeNull(); expect(parseV345CompanyViewModel(structuredClone(shard), sha, now), `cur reads card ${label}`).not.toBeNull();
      const refCard = buildCompanyRef(refShard, "AAOI") as never[] | null, refFlex = buildTop20Ref(refTop) as never[];
      expect(refCard, `ref renders card ${label}`).not.toBeNull(); assertLineMessages(refCard as never); expect(refFlex.length, `ref renders Top20 ${label}`).toBeGreaterThan(0); assertLineMessages(refFlex as never);
    }
  });
});
describe("R1 regressions: sequential cleaning and shared-kit edge cases", () => {
  it("an invalid quote keeps its valid nq reason; an invalid pg also drops the ph that depends on it", () => {
    const sha = "d".repeat(64), est = { rev: null, ord: null, px: null, pg: ["A", 1e9, null, null], ph: ["CAP", 5] };
    const top = parseV345Top20ViewModel(vmBase(GENERATED, sha, { rows: Array.from({ length: 20 }, (_, i) => vmRow(i + 1, i === 0 ? { q: { p: -1, c: "USD", d: "2026-11-27" }, nq: "QUARANTINED", est } : {})) }), sha, T0 + 60_000)!;
    expect([top.rows[0]!.q, top.rows[0]!.nq, top.rows[0]!.est?.pg, top.rows[0]!.est?.ph]).toEqual([undefined, "QUARANTINED", undefined, undefined]);
    const card = parseV345CompanyViewModel(vmShard({ AAOI: vmEmptyCard("AAOI", { q: { p: 0, c: "USD", d: "2026-11-27" }, nq: "QUARANTINED" }) }, GENERATED, sha), sha, T0 + 60_000)!;
    expect([card.cards.AAOI!.q, card.cards.AAOI!.nq]).toEqual([undefined, "QUARANTINED"]);
  });
  it("canonicalJson drops undefined keys like JSON.stringify; numClamp, reqInt, isUtcIso and TICKER_RE reject edge inputs", () => {
    expect(canonicalJson({ b: 1, a: undefined, c: [undefined, 2] })).toBe("{\"b\":1,\"c\":[null,2]}");
    expect(() => canonicalJson({ x: Number.NaN })).toThrow("NONFINITE_CANONICAL_JSON"); expect(() => canonicalJson(Number.POSITIVE_INFINITY)).toThrow("NONFINITE_CANONICAL_JSON");
    expect([numClamp(undefined, 5, 1, 10), numClamp("  ", 5, 1, 10), numClamp("Infinity", 5, 1, 10, true), numClamp("0", 5, 1, 10, true), numClamp("0", 5, 1, 10), numClamp("99", 5, 1, 10)]).toEqual([5, 5, 5, 5, 1, 10]);
    expect(() => reqInt(2 ** 53, "n")).toThrow("STRICT_INTEGER_REQUIRED"); expect(reqInt(42, "n")).toBe(42);
    expect([isUtcIso("0000-01-01T00:00:00Z", true), isUtcIso("0000-01-01T00:00:00Z"), isUtcIso("2026-11-27T01:00:00Z", true)]).toEqual([false, false, true]);
    expect([TICKER_RE.test("A".repeat(15)), TICKER_RE.test("A".repeat(16))]).toEqual([true, false]);
  });
});
const REAL = process.env.REAL_VM_DIR;
describe.skipIf(!REAL)("real sealed blobs (REAL_VM_DIR)", () => {
  it("every company card of the live-cache seal is quoted or names why, and Top20 and company routes render", async () => {
    const read = (name: string) => readFileSync(resolve(REAL!, name), "utf-8"), real = { report: read("report.json"), top20: read("v213_vm_top20_v1.json"), company: read("v213_vm_company_v1.json") }, cards = Object.values(JSON.parse(real.company).cards) as Array<{ q?: unknown; nq?: string }>, quoted = cards.filter(c => c.q).length;
    console.log(`REAL cards quoted ${quoted}/${cards.length}; top20 rows quoted ${(JSON.parse(real.top20).rows as Array<{ q?: unknown }>).filter(r => r.q).length}/20`);
    expect(quoted).toBeGreaterThanOrEqual(58); expect(cards.filter(c => !c.q && !c.nq)).toHaveLength(0);
    const env = await sealedEnvWithViewModels({ real }), at = Date.parse(JSON.parse(real.report).generated_at) + 3600_000;
    expect(await ask(env, "Top20", at)).toContain("收盤價"); expect(await ask(env, `Top20 公司 ${(JSON.parse(real.top20).rows as Array<{ ticker: string }>)[0]!.ticker}`, at)).toContain("收盤價");
  });
});
