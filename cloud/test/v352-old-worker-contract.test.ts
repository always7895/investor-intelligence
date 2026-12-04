// Rollback safety (R43 B-1): the LIVE v3.5.1/3.5.2/3.5.3 readers render newer additive seals identically without dropping 12M estimates or withdrawing S18 guards.
import { rmSync } from "node:fs";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest";
import { pinPublicSnapshot } from "../src/v213/public-snapshot";
import { sha256Hex } from "../src/v213/v345-view-models";
import { sealedEnvWithViewModels, NOW } from "./v345-vm-fixture";
import { world351 } from "./v352-world";
import { textsOf } from "./helpers/flex-assert";
import { gitArchiveTemp } from "./helpers/v342-world-helper";

vi.mock("../src/v213/public-options-admission", async importOriginal => { const real = await importOriginal<typeof import("../src/v213/public-options-admission")>(); return { ...real, admitPublicOption: vi.fn(real.admitPublicOption) }; });
const PATH = "1633978/000119312526442758/d163169dex991.htm", texts = (v: unknown) => textsOf(v, true), dirs: string[] = [];
let old: any, old2: any, old3: any;
beforeAll(async () => { const loadRev = (rev: string) => { const d = gitArchiveTemp(rev, `reader-${rev}`); dirs.push(d); return import(/* @vite-ignore */ pathToFileURL(join(d, "cloud/src/v213/v345-view-models.ts")).href); }; [old, old2, old3] = await Promise.all(["3a6ded9", "14bfc4d", "74f25ca"].map(loadRev)); }, 120_000);
afterAll(() => { for (const d of dirs) rmSync(d, { recursive: true, force: true }); });
async function readSeal(env: unknown) { const view = (await pinPublicSnapshot(env as never)) as any, sha = await sha256Hex(await view.text(["v213:top20-report:latest"])), raw = (k: string) => view.text([k]).then((t: string) => JSON.parse(t)); return { sha, top: await raw("v213:vm:top20:v1"), company: await raw("v213:vm:company:v1"), deep: await raw("v213:vm:company-deep:v1") }; }
async function seal(fresh: boolean, band = fresh) {
  const base = (await world351()).top20, est: Record<string, unknown> = {}, rowMx: Record<string, unknown> = {}, mx: Record<string, unknown> = {};
  base.rows.forEach((r, i) => {
    est[r.ticker] = { rev: [3, "USD", 1.2e9], ord: i % 2 ? null : [2, "USD", 5e8], px: ["QUOTED", 18], ...(fresh ? { rg: 12.3 + i } : {}), ...(band ? { pb: 60, ph: [-5, 40] } : {}) }; rowMx[r.ticker] = { roic: 22.1 + i, dr: 29.4, fm: 44.3, r2: 57.4, pc: 8.1 };
    mx[r.ticker] = { roic: [80.5, "2026-09-03", "2026-10-09"], roe: [61.4, "2026-09-03", "2026-10-09"], dr: [29.4, "2026-09-03", "2026-10-09"], nde: "EBITDA_NONPOSITIVE", fcf: [5.9e10, "2026-09-03", "2026-10-09"], fm: [-44.3, "2026-09-03", "2026-10-09"], rc: [130.3, "2026-09-03", "2026-10-09"], r2: [-8.2, "2026-11-27", "2026-11-27"], pc: "NO_PREPAYMENTS", ...(fresh ? { gm: [72.1, "2026-09-03", "2026-10-09"] } : {}) };
  });
  const [a, b, c] = [base.rows[0]!.ticker, base.rows[1]!.ticker, base.rows[2]!.ticker], deep: Record<string, unknown> = { [a]: { ly: ["memory", "記憶體"], ev: [["2026-11-02", "標題", PATH, 1]], ...(fresh ? { k8: [["2026-11-20", "4.02", PATH]], hm: ["2026-11-26", 6, 3, 0] } : {}) }, ...(fresh ? { [b]: { k8: [["2026-11-20", "2.02", PATH]] } } : {}) };
  return { ...await readSeal(await sealedEnvWithViewModels({ deep: deep as any, extra: { est, rowMx, mx, split: true, ...(fresh ? { top20: { r5: { oos: [12.3, 36], pot: { [a]: ["高", "加速"], [c]: ["低", "減速"] } } } } : {}) } as any })), tickers: [a, b, c] };
}
function renderWithOld(s: Awaited<ReturnType<typeof seal>>, reader: any = old) {
  const vm = reader.parseV345Top20ViewModel(structuredClone(s.top), s.sha, NOW), shard = reader.parseV345CompanyViewModel(structuredClone(s.company), s.sha, NOW), dcs = reader.parseV351CompanyDeep(structuredClone(s.deep), NOW);
  expect(vm, "the old reader accepts the Top20 blob").not.toBeNull(); expect(shard, "the old reader accepts the company blob").not.toBeNull();
  return { top20: reader.buildTop20FlexFromViewModel(vm), cards: Object.fromEntries(s.tickers.map(t => [t, reader.buildCompanyCardFromViewModel({ ...shard, cards: { ...shard.cards, [t]: { ...shard.cards[t], ...(dcs?.[t] ? { dc: dcs[t] } : {}) } } }, t, {})])), vm };
}
const PX_REASON = "模型試算暫停：未通過橫斷面校準";
const withdrawnSeal = async () => {
  const base = (await world351()).top20, est: Record<string, unknown> = {}; base.rows.forEach((r, i) => { est[r.ticker] = i === 0 ? { rev: null, ord: null, px: null, fy: [256.3, "T", "CAP"], pp: 85 } : { rev: [3, "USD", 1.2e9], ord: null, px: null, rg: 12.3, pp: 40 }; });
  const s = await readSeal(await sealedEnvWithViewModels({ extra: { est, split: true } as any })), t0 = base.rows[0]!.ticker;
  s.company.cards[t0].estimate_ladders = { schema: "estimate-ladders-v1", as_of: "2026-11-27", rev: { lv: null, reason: "不外推：年增過高或屬週期性", tried: [], fy: [256.3, "T", "CAP"] }, ord: { lv: null, reason: "不外推：年增過高或屬週期性" }, px: { v: null, reason: PX_REASON }, cov: { rev: [5, 61], ord: [3, 61], px: [0, 61] }, pp: [85, 104] };
  return { ...s, tickers: [t0, base.rows[1]!.ticker, base.rows[2]!.ticker] };
};
describe("rollback safety: the 3a6ded9 and the 14bfc4d readers on a v3.5.2 / v3.5.3 seal", () => {
  it("renders every Top20 message and company card exactly as it renders the equivalent v3.5.1 seal, and keeps every 12M estimate line", async () => {
    const [oldSeal, newSeal] = [await seal(false), await seal(true)]; expect(JSON.stringify(newSeal.top)).not.toBe(JSON.stringify(oldSeal.top)); expect(JSON.stringify(newSeal.company)).not.toBe(JSON.stringify(oldSeal.company)); expect(JSON.stringify(newSeal.top)).toContain('"pb":60');
    for (const [reader, prior] of [[old, oldSeal], [old2, await seal(true, false)]] as const) { const [before, after] = [renderWithOld(prior, reader), renderWithOld(newSeal, reader)]; expect(JSON.stringify(after.top20)).toBe(JSON.stringify(before.top20)); expect(JSON.stringify(after.cards)).toBe(JSON.stringify(before.cards)); expect(texts(after.top20).filter(t => t.startsWith("12M預估｜營收")).length).toBe(20); for (const row of after.vm.rows) expect(row.est, row.ticker).toBeDefined(); }
  });
  it("the new fields are ignored by the old validators, not rejected: rows keep their estimate, cards keep their metrics, a card with only new deep keys shows no deep block", async () => {
    const s = await seal(true), { vm } = renderWithOld(s), shard = old.parseV345CompanyViewModel(structuredClone(s.company), s.sha, NOW), dcs = old.parseV351CompanyDeep(structuredClone(s.deep), NOW);
    expect(vm.rows[0].est.rev).toEqual([3, "USD", 1.2e9]); expect(Object.keys(shard.cards[s.tickers[0]!].mx).sort()).toEqual(["dr", "fcf", "fm", "nde", "pc", "r2", "rc", "roe", "roic"]);
    expect(Object.keys(dcs[s.tickers[0]!]).sort()).toEqual(["ev", "ly"]); expect(dcs[s.tickers[1]!]).toBeUndefined();
  });
});
describe("v3.5.4 publisher shape: the three live readers (3a6ded9, 14bfc4d, 74f25ca) show nothing this round withdraws", () => {
  it("accept the seal, keep the rows and cards, and print no model return, no capped revenue figure and no band", async () => {
    const s = await withdrawnSeal();
    for (const [name, reader] of [["3a6ded9", old], ["14bfc4d", old2], ["74f25ca", old3]] as const) {
      const { top20, cards, vm } = renderWithOld(s, reader), all = [...texts(top20), ...Object.values(cards).flatMap(texts)].join("\n");
      expect(vm.rows.every((r: any) => r.est), name).toBe(true); expect(all, name).not.toMatch(/股價成長 [+-]\d|熊\/基\/牛|P\/S 中位|P\/S中位|\+100%|僅百分比/); expect(all, name).not.toContain("近 12 月營收年增");
      if (name !== "3a6ded9") expect(all, name).toContain(`無預估：${PX_REASON}`);
      expect(texts(top20).filter(t => t.startsWith("12M預估｜營收 無預估")).length, name).toBe(1); expect(texts(top20).filter(t => t.startsWith("12M預估｜營收 USD 1.2B")).length, name).toBe(19); expect(all, name).toContain("不外推：年增過高或屬週期性");
    }
  });
  it("the live flag-ON readers (14bfc4d, 74f25ca) print no model return and no band on the Top20 or the deep card", async () => {
    const s = await withdrawnSeal();
    for (const [name, reader] of [["14bfc4d", old2], ["74f25ca", old3]] as const) {
      const vm = reader.parseV345Top20ViewModel(structuredClone(s.top), s.sha, NOW), shard = reader.parseV345CompanyViewModel(structuredClone(s.company), s.sha, NOW), top = reader.buildTop20FlexFromViewModel(vm, { ux: {} }), card = reader.buildCompanyCardFromViewModel(shard, s.tickers[0]!, { ux: {}, row: vm.rows[0] });
      for (const x of [texts(top), texts(card)]) { const flat = x.join("\n"); expect(flat, name).not.toMatch(/熊 [+-]|牛 [+-]/); expect(flat, name).not.toContain("+100%"); for (const [i, t] of x.entries()) if (t === "模型試算報酬（12M）" || t === "試算 12M") expect(x[i + 1], `${name} ${t}`).not.toMatch(/^[+-]\d/); }
    }
  });
});
