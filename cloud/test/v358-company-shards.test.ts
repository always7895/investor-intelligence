// v3.5.8 O3: the company view model split into hash-routed shards. One shard read per card; single-key seal still renders.
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { parseQuery } from "../src/core";
import { pinPublicSnapshot as pin } from "../src/v213/public-snapshot";
import { v342SecLineAnswer } from "../src/v213/v342-sec-growth";
import { companyShardOf, loadSealedCompanyViewModelFor, loadSealedEvictedFor, loadSealedTop20ViewModel, VM_COMPANY_KEY, VM_COMPANY_ROUTE, VM_COMPANY_SHARD_KEYS } from "../src/v213/v345-view-models";
import { GENERATED, NOW, sealedEnvWithViewModels } from "./v345-vm-fixture";

beforeEach(() => { vi.useFakeTimers({ toFake: ["Date"] }); vi.setSystemTime(NOW); });
afterEach(() => { vi.useRealTimers(); });
const PY: Array<[string, number, number]> = [["MU", 1, 2], ["AAOI", 0, 1], ["SIVE.ST", 1, 0], ["000660.KS", 0, 2], ["2330.TW", 1, 0], ["NVDA", 0, 0]];
const LK = JSON.parse(readFileSync(resolve(__dirname, "../../tests/fixtures/v348-lookup-lk.json"), "utf-8"));
const counted = (view: any) => { const keys: string[] = []; return { view: { ...view, json: (k: string[]) => { keys.push(k[0]!); return view.json(k); } } as any, company: () => keys.filter(k => k.startsWith(VM_COMPANY_KEY)) }; };
async function shardedEnv(total: number, route: string | undefined = VM_COMPANY_ROUTE, move?: (groups: Array<Record<string, unknown>>) => Array<Record<string, unknown>>) {
  const one = await ((await pin(await sealedEnvWithViewModels({}))) as any).json([VM_COMPANY_KEY]), groups = Array.from({ length: total }, () => ({} as Record<string, unknown>));
  for (const [t, c] of Object.entries(one.cards)) groups[companyShardOf(t, total)]![t] = c;
  const evicted = move?.(groups) ?? groups.map(() => ({}));
  return { env: await sealedEnvWithViewModels({ companyShards: groups.map((cards, i) => JSON.stringify({ ...one, ...(route ? { route } : {}), shard_index: i, shard_count: total, cards, evicted: evicted[i] })) }), tickers: Object.keys(one.cards), groups };
}
describe("v3.5.8 company shards", () => {
  it("the routing function equals the Python one", () => { for (const [s, two, three] of PY) { expect(companyShardOf(s, 2)).toBe(two); expect(companyShardOf(s.toLowerCase(), 3)).toBe(three); } expect(companyShardOf("MU", 1)).toBe(0); });
  it.each([2, 3])("%i shards: every card is found with exactly one company KV get", async total => {
    const { env, tickers, groups } = await shardedEnv(total); expect(groups.every(g => Object.keys(g).length > 0)).toBe(true);
    for (const t of tickers) { const c = counted(await pin(env)), hit = await loadSealedCompanyViewModelFor(c.view, t, NOW); expect(hit?.card.ticker).toBe(t); expect(c.company()).toEqual([VM_COMPANY_SHARD_KEYS[companyShardOf(t, total)]]); }
  });
  it("an unknown symbol on a routed seal costs one get and renders nothing", async () => { const c = counted(await pin((await shardedEnv(2)).env)); expect(await loadSealedCompanyViewModelFor(c.view, "ZZZZ", NOW)).toBeNull(); expect(c.company().length).toBe(1); });
  it("a single-key seal (v3.5.7 data) still renders with one get; a split without `route` is scanned", async () => {
    const c = counted(await pin(await sealedEnvWithViewModels({}))), top = (await loadSealedTop20ViewModel(c.view, NOW))!.rows[0]!.ticker;
    expect((await loadSealedCompanyViewModelFor(c.view, top, NOW))?.card.ticker).toBe(top); expect(c.company()).toEqual([VM_COMPANY_KEY]);
    const legacy = await shardedEnv(2, undefined); for (const t of legacy.tickers.slice(0, 5)) expect((await loadSealedCompanyViewModelFor((await pin(legacy.env)) as any, t, NOW))?.card.ticker).toBe(t);
  });
  it("`evicted` holds small rows (v3.5.9): read only after the active cards missed, one shard get, a bad row is dropped", async () => {
    const victim = (await shardedEnv(3)).tickers[0]!, row = { ev: "2026-11-25", rk: 28, v: 70.7, n: "TEST CORP" };
    const moved = await shardedEnv(3, VM_COMPANY_ROUTE, groups => groups.map(g => { if (!(victim in g)) return {}; delete g[victim]; return { [victim]: row, BADROW: { ev: "yesterday" } }; })), c = counted(await pin(moved.env));
    expect(await loadSealedCompanyViewModelFor(c.view, victim, NOW)).toBeNull(); expect(await loadSealedEvictedFor(c.view, victim, NOW)).toMatchObject({ symbol: victim, ev: "2026-11-25", rk: 28 });
    expect(c.company().length).toBe(1); expect(await loadSealedEvictedFor(c.view, "BADROW", NOW)).toBeNull();
    const other = moved.tickers.find(t => t !== victim)!; expect((await loadSealedCompanyViewModelFor((await pin(moved.env)) as any, other, NOW))?.card.ticker).toBe(other);
    vi.setSystemTime(Date.parse("2026-12-12T00:00:00Z")); expect(await loadSealedEvictedFor((await pin(moved.env)) as any, victim, Date.now())).toBeNull();
    const bad = await shardedEnv(3, VM_COMPANY_ROUTE, groups => groups.map(() => ({ ZZZZ: { ticker: "ZZZZ" } }))); expect(await loadSealedCompanyViewModelFor((await pin(bad.env)) as any, bad.tickers[0]!, NOW)).not.toBeNull();
  });
});
describe("v3.5.8 M2: one company-blob KV get per request on the whole path", () => {
  async function shardedWithLk() {
    const one = await ((await pin(await sealedEnvWithViewModels({ lk: LK }))) as any).json([VM_COMPANY_KEY]), groups = [{}, {}, {}] as Array<Record<string, unknown>>;
    for (const [t, c] of Object.entries(one.cards)) groups[companyShardOf(t, 3)]![t] = c;
    const bodies = groups.map((cards, i) => { const { lk, ...rest } = one, own = { ...lk, rows: lk.rows.filter((r: { s: string }) => companyShardOf(r.s, 3) === i) }; return JSON.stringify({ ...rest, route: VM_COMPANY_ROUTE, shard_index: i, shard_count: 3, cards, evicted: {}, ...(i === 0 ? { lk } : own.rows.length ? { lk: own } : {}) }); });
    const env = await sealedEnvWithViewModels({ companyShards: bodies, lk: LK }), kv = env.PUBLIC_CACHE, rawGet = kv.get.bind(kv), gets: string[] = [];
    kv.get = (async (key: string, type?: any) => { const v = await rawGet(key, type); if (typeof v === "string" ? v.includes("V345_COMPANY_VIEW_MODEL_V1") : v && (v as any).schema === "V345_COMPANY_VIEW_MODEL_V1") gets.push(key); return v; }) as any;
    return { env, gets, one };
  }
  it("a US symbol and 000660.KS each read exactly one company shard; a lookup-only alias reads up to three (the cost is stated, see the next test)", async () => {
    const { env, gets, one } = await shardedWithLk(); vi.setSystemTime(Date.parse(GENERATED) + 3600_000); const us = Object.keys(one.cards).find(t => !t.includes("."))!;
    for (const [q, needle] of [[us, us], ["Top20 公司 000660.KS", "000660.KS"], ["SIVE.ST", "SIVE.ST"]] as const) { gets.length = 0; expect(JSON.stringify(await v342SecLineAnswer(env as never, parseQuery(q))), q).toContain(needle); expect(gets.length, q).toBe(1); }
    gets.length = 0; expect(JSON.stringify(await v342SecLineAnswer(env as never, parseQuery("SAMSUNG")))).toContain("005930.KS"); expect(gets.length).toBeLessThanOrEqual(2);
  });
  it.each([["SOITEC", "SOI.PA", 3], ["SOI.PA", "SOI.PA", 1], ["SKHYNIX", "000660.KS", 3], ["Top20 公司 000660.KS", "000660.KS", 1]] as const)("3-shard alias cost: \"%s\" answers %s with %i company shard gets", async (q, card, want) => {
    vi.setSystemTime(Date.parse(GENERATED) + 3600_000); if (want === 3) expect(new Set([companyShardOf(q, 3), 0, companyShardOf(card, 3)]).size).toBe(3);
    const { env, gets } = await shardedWithLk(); expect(JSON.stringify(await v342SecLineAnswer(env as never, parseQuery(q)))).toContain(card); expect(gets.length).toBe(want);
  });
});
