import { describe, expect, it } from "vitest"; import * as G from "../src/v213/global-live"; import { v342BareTickerToken } from "../src/v213/v342-sec-growth"; import { NUM_SYM, parseLookup, resolveLookup, shToSs } from "../src/v213/v348-lookup"; import { fakeFetch } from "./test-harness";
const row = (s: string, k: string) => ({ s, a: [], n: "Name", x: "X", c: "CCY", k, i: null, cv: 0 as const, src: "ID_SHARD" }), lk = (k: string) => parseLookup({ v: 1, rows: [row("PKO.WA", k)] });
describe("R1 markets registry: lookup shard markets, numeric suffixes, .SH -> .SS", () => {
  it("accepts price_market POLAND and never admits US into non-US lookup shards", () => { expect(lk("POLAND")).not.toBeNull(); expect(lk("EUROPE")).not.toBeNull(); expect(lk("US")).toBeNull(); });
  it("NUM_SYM / NUM_BARE cover Saudi .SR and BSE India .BO", () => { for (const s of ["2222.SR", "500325.BO"]) { expect(NUM_SYM.test(s)).toBe(true); expect(v342BareTickerToken(s)).toBe(s); } });
  it("normalizes 600519.SH to 600519.SS in resolveLookup", () => { expect(shToSs("600519.sh")).toBe("600519.SS"); expect(resolveLookup([row("600519.SS", "CHINA_SHANGHAI")], "600519.SH")?.s).toBe("600519.SS"); });
  it("normalizes 600519.SH to 600519.SS in resolveMultilingualSymbol", async () => { const f = fakeFetch([[/q=600519\.SS&/, { quotes: [{ symbol: "600519.SS", exchange: "SHH", quoteType: "EQUITY" }] }]]); expect(await G.resolveMultilingualSymbol("600519.SH", { fetchFn: f.fn, cache: null } as G.EdgeOpts)).toEqual({ symbol: "600519.SS", layer: "L4" }); });
});
