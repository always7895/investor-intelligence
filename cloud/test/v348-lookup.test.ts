// v3.4.8 (T13): the reviewed non-US lookup through v342SecLineAnswer with the golden rows of tests/fixtures/v348-lookup-lk.json (the Python builder output):
// a fixed hit list resolves, an unknown symbol gets a named reason (never the generic help text), a v3.4.7 seal (no `lk`) still answers.
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";
import { assertLineMessages } from "../src/line-messages";
import { parseQuery } from "../src/core";
import { parseLookup, resolveLookup, unknownSymbolReason } from "../src/v213/v348-lookup";
import { v342SecLineAnswer } from "../src/v213/v342-sec-growth";
import { GENERATED, sealedEnvWithViewModels } from "./v345-vm-fixture";

const LK = JSON.parse(readFileSync(resolve(__dirname, "../../tests/fixtures/v348-lookup-lk.json"), "utf-8"));
const T0 = Date.parse(GENERATED);
afterEach(() => { vi.useRealTimers(); });

async function ask(env: unknown, query: string): Promise<string | null> {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(T0 + 3600_000);
  const out = await v342SecLineAnswer(env as never, parseQuery(query));
  if (out === null) return null;
  if (Array.isArray(out) && out.every(m => (m as { type: string }).type === "flex")) assertLineMessages(out as never);
  return typeof out === "string" ? out : JSON.stringify(out);
}

describe("non-US quick lookup", () => {
  it("IQE and IQE.L (not in the sealed universe) answer with the identity, the exchange and the honest ISIN line", async () => {
    const env = await sealedEnvWithViewModels({ lk: LK });
    for (const q of ["IQE", "IQE.L", "iqe.l", "Top20 公司 IQE.L"]) {
      const out = (await ask(env, q))!;
      expect(out, q).toContain("IQE.L");
      expect(out).toContain("IQE plc");
      expect(out).toContain("交易所：LSE｜幣別：GBP｜市場：UK");
      expect(out).toContain("ISIN：本輪來源未提供");
      expect(out).toContain("NOT_IN_SEALED_COHORT");
      expect(out).not.toContain("收盤價");
    }
  });
  it("SIVE, SIVE.ST and company words resolve to the sealed company card of the home listing", async () => {
    const env = await sealedEnvWithViewModels({ lk: LK });
    for (const [q, symbol] of [["SIVE", "SIVE.ST"], ["SIVE.ST", "SIVE.ST"], ["SIVERS", "SIVE.ST"], ["Top20 公司 SIVE.ST", "SIVE.ST"], ["HPS.A", "HPS-A.TO"], ["SAMSUNG", "005930.KS"], ["IBIDEN", "4062.T"], ["ALCHIP", "3661.TW"]] as const) {
      const out = (await ask(env, q))!;
      expect(out, q).toContain("SEC 公司分析");
      expect(out).toContain(symbol);
    }
  });
  it("an unknown symbol names its reason; a plain lowercase word keeps the generic path; a v3.4.7 seal still answers", async () => {
    const env = await sealedEnvWithViewModels({ lk: LK });
    const unknown = (await ask(env, "ZZZZ"))!;
    expect(unknown).toContain("查無「ZZZZ」");
    expect(unknown).toContain("UNKNOWN_SYMBOL");
    expect(unknown).not.toContain("LINE 自由問答已停用");
    expect(await ask(env, "whatever")).toBeNull();
    const old = await sealedEnvWithViewModels();
    expect(await ask(old, "IQE.L")).toContain("UNKNOWN_SYMBOL");   // no lk: the named reason, not a crash
    expect(await ask(old, "SIVE.ST")).toContain("SEC 公司分析");    // the card path is untouched
  });
  it("a malformed lk is dropped, not fatal; an ambiguous alias resolves to nothing", async () => {
    expect(parseLookup({ v: 1, rows: [{ s: "BAD" }] })).toBeNull();
    expect(parseLookup({ v: 2, rows: [] })).toBeNull();
    const rows = parseLookup(LK)!;
    expect(rows.length).toBeGreaterThan(15);
    const a = { ...rows[0]!, s: "AAA.L", a: ["DUP"] }, b = { ...rows[0]!, s: "BBB.L", a: ["DUP"] };
    expect(resolveLookup([a, b], "DUP")).toBeNull();
    expect(resolveLookup([a, b], "aaa.l")?.s).toBe("AAA.L");
    expect(unknownSymbolReason("hello")).toBeNull();
    const env = await sealedEnvWithViewModels({ lk: { v: 1, rows: [{ s: "IQE.L" }] } });
    expect(await ask(env, "IQE.L")).toContain("UNKNOWN_SYMBOL");
  });
});

const REAL = process.env.REAL_VM_DIR;
describe.skipIf(!REAL)("real sealed blobs (REAL_VM_DIR)", () => {
  it("the fixed non-US hit list answers on the live-cache seal", async () => {
    const read = (name: string) => readFileSync(resolve(REAL!, name), "utf-8");
    const real = { report: read("report.json"), top20: read("v213_vm_top20_v1.json"), company: read("v213_vm_company_v1.json") };
    const env = await sealedEnvWithViewModels({ real });
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(Date.parse(JSON.parse(real.report).generated_at) + 3600_000);
    const hits: Array<[string, string]> = [["IQE", "IQE.L"], ["IQE.L", "IQE.L"], ["SIVE", "SIVE.ST"], ["SIVE.ST", "SIVE.ST"], ["IBIDEN", "4062.T"], ["SKHY", "000660.KS"],
      ["ESMT", "3006.TW"], ["HPS.A", "HPS-A.TO"], ["SAMSUNG", "005930.KS"], ["ALCHIP", "3661.TW"], ["TAIYOYUDEN", "6976.T"], ["ENR", "ENR.DE"]];
    let n = 0;
    for (const [q, symbol] of hits) {
      const out = await v342SecLineAnswer(env as never, parseQuery(q));
      if (out !== null && JSON.stringify(out).includes(symbol)) n += 1;
    }
    console.log(`REAL lookup hits ${n}/${hits.length}`);
    expect(n).toBe(hits.length);
    expect(JSON.stringify(await v342SecLineAnswer(env as never, parseQuery("ZZZZ")))).toContain("UNKNOWN_SYMBOL");
  });
});
