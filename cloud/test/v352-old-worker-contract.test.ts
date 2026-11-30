// Rollback safety (R43 B-1): the LIVE v3.5.1 reader (the exact 3a6ded9 renderer, taken from git) must render a v3.5.2 seal exactly as it renders the equivalent v3.5.1 seal.
// The new seal differs only by additive data (row growth `rg`, 毛利率 `gm`, deep keys `k8` / `hm`, the Top20 block `r5`); every field shape the old validators accept is unchanged,
// so the old Worker ignores what it does not know and drops nothing it used to show (in particular the 12M estimate line).
import { execFileSync } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest";
import { pinPublicSnapshot } from "../src/v213/public-snapshot";
import { sha256Hex } from "../src/v213/v345-view-models";
import { sealedEnvWithViewModels, NOW } from "./v345-vm-fixture";
import { world351 } from "./v352-world";

vi.mock("../src/v213/public-options-admission", async importOriginal => {
  const real = await importOriginal<typeof import("../src/v213/public-options-admission")>();
  return { ...real, admitPublicOption: vi.fn(real.admitPublicOption) };
});

const PATH = "1633978/000119312526442758/d163169dex991.htm";
const REPO = resolve(__dirname, "../..").replace(/\\/g, "/");
let dir = "", dir2 = "";
let old: any, old2: any;   // old = the 3.5.1 reader (3a6ded9), old2 = the live 3.5.2 reader (14bfc4d)

beforeAll(async () => {
  dir = mkdtempSync(join(tmpdir(), "reader-3a6ded9-")).replace(/\\/g, "/");
  const tar = execFileSync("git", ["-C", REPO, "archive", "--format=tar", "3a6ded9", "cloud/src", "config"], { maxBuffer: 1 << 28 });
  execFileSync("tar", ["-x", "-C", dir], { input: tar });
  old = await import(/* @vite-ignore */ pathToFileURL(join(dir, "cloud/src/v213/v345-view-models.ts")).href);
  dir2 = mkdtempSync(join(tmpdir(), "reader-14bfc4d-")).replace(/\\/g, "/");
  execFileSync("tar", ["-x", "-C", dir2], { input: execFileSync("git", ["-C", REPO, "archive", "--format=tar", "14bfc4d", "cloud/src", "config"], { maxBuffer: 1 << 28 }) });
  old2 = await import(/* @vite-ignore */ pathToFileURL(join(dir2, "cloud/src/v213/v345-view-models.ts")).href);
}, 120_000);
afterAll(() => { for (const d of [dir, dir2]) if (d) rmSync(d, { recursive: true, force: true }); });

const texts = (v: unknown): string[] => !v || typeof v !== "object" ? [] : Array.isArray(v) ? v.flatMap(texts)
  : [...(typeof (v as any).text === "string" ? [(v as any).text as string] : []), ...Object.values(v).flatMap(texts)];

/** One sealed world; `fresh` = the v3.5.2 additions on top of the v3.5.1 content (same report, same rows). */
async function seal(fresh: boolean, band = fresh) {
  const base = (await world351()).top20;
  const est: Record<string, unknown> = {}, rowMx: Record<string, unknown> = {}, mx: Record<string, unknown> = {};
  base.rows.forEach((r, i) => {
    est[r.ticker] = { rev: [3, "USD", 1.2e9], ord: i % 2 ? null : [2, "USD", 5e8], px: ["QUOTED", 18], ...(fresh ? { rg: 12.3 + i } : {}), ...(band ? { pb: 60, ph: [-5, 40] } : {}) };
    rowMx[r.ticker] = { roic: 22.1 + i, dr: 29.4, fm: 44.3, r2: 57.4, pc: 8.1 };
    mx[r.ticker] = { roic: [80.5, "2026-09-03", "2026-10-09"], roe: [61.4, "2026-09-03", "2026-10-09"], dr: [29.4, "2026-09-03", "2026-10-09"], nde: "EBITDA_NONPOSITIVE",
      fcf: [5.9e10, "2026-09-03", "2026-10-09"], fm: [-44.3, "2026-09-03", "2026-10-09"], rc: [130.3, "2026-09-03", "2026-10-09"], r2: [-8.2, "2026-11-27", "2026-11-27"], pc: "NO_PREPAYMENTS",
      ...(fresh ? { gm: [72.1, "2026-09-03", "2026-10-09"] } : {}) };
  });
  const [a, b, c] = [base.rows[0]!.ticker, base.rows[1]!.ticker, base.rows[2]!.ticker];
  const deep: Record<string, unknown> = {
    [a]: { ly: ["memory", "記憶體"], ev: [["2026-11-02", "標題", PATH, 1]], ...(fresh ? { k8: [["2026-11-20", "4.02", PATH]], hm: ["2026-11-26", 6, 3, 0] } : {}) },
    ...(fresh ? { [b]: { k8: [["2026-11-20", "2.02", PATH]] } } : {}),   // a name whose only deep key is new: the old reader drops the whole `dc`, as if there were none
  };
  const env = await sealedEnvWithViewModels({
    deep: deep as any,
    extra: { est, rowMx, mx, split: true, ...(fresh ? { top20: { r5: { oos: [12.3, 36], pot: { [a]: ["高", "加速"], [c]: ["低", "減速"] } } } } : {}) } as any,
  });
  const view = (await pinPublicSnapshot(env)) as any;
  const sha = await sha256Hex(await view.text(["v213:top20-report:latest"]));
  const raw = (key: string) => view.text([key]).then((t: string) => JSON.parse(t));
  return { sha, top: await raw("v213:vm:top20:v1"), company: await raw("v213:vm:company:v1"), deep: await raw("v213:vm:company-deep:v1"), tickers: [a, b, c] };
}

/** What the live v3.5.1 Worker renders from one seal: the Top20 messages and the company cards of three names (deep blob joined as v345 does). */
function renderWithOld(s: Awaited<ReturnType<typeof seal>>, old: any = olds()[0]) {
  const vm = old.parseV345Top20ViewModel(structuredClone(s.top), s.sha, NOW);
  const shard = old.parseV345CompanyViewModel(structuredClone(s.company), s.sha, NOW);
  const dcs = old.parseV351CompanyDeep(structuredClone(s.deep), NOW);
  expect(vm, "the old reader accepts the Top20 blob").not.toBeNull();
  expect(shard, "the old reader accepts the company blob").not.toBeNull();
  const cards = Object.fromEntries(s.tickers.map(t => {
    const card = { ...shard.cards[t], ...(dcs?.[t] ? { dc: dcs[t] } : {}) };
    return [t, old.buildCompanyCardFromViewModel({ ...shard, cards: { ...shard.cards, [t]: card } }, t, {})];
  }));
  return { top20: old.buildTop20FlexFromViewModel(vm), cards, vm };
}

const olds = () => [old, old2];
describe("rollback safety: the 3a6ded9 and the 14bfc4d readers on a v3.5.2 / v3.5.3 seal", () => {
  it("renders every Top20 message and company card exactly as it renders the equivalent v3.5.1 seal, and keeps every 12M estimate line", async () => {
    const [oldSeal, newSeal] = [await seal(false), await seal(true)];
    expect(JSON.stringify(newSeal.top)).not.toBe(JSON.stringify(oldSeal.top));   // the seals really differ
    expect(JSON.stringify(newSeal.company)).not.toBe(JSON.stringify(oldSeal.company));
    expect(JSON.stringify(newSeal.top)).toContain('"pb":60');   // v3.5.3: the band keys are in the new seal
    // each live reader: its output on the 3.5.3 seal equals its output on the seal it was built for (3a6ded9: the 3.5.1 seal; 14bfc4d: the 3.5.2 seal, which differs from 3.5.3 only by pb / ph)
    for (const [reader, prior] of [[old, oldSeal], [old2, await seal(true, false)]] as const) {
      const [before, after] = [renderWithOld(prior, reader), renderWithOld(newSeal, reader)];
      expect(JSON.stringify(after.top20)).toBe(JSON.stringify(before.top20));
      expect(JSON.stringify(after.cards)).toBe(JSON.stringify(before.cards));
      // the line the first draft of phase B made the old reader drop (a 4-element revenue tuple failed its validator)
      expect(texts(after.top20).filter(t => t.startsWith("12M預估｜營收")).length).toBe(20);
      for (const row of after.vm.rows) expect(row.est, row.ticker).toBeDefined();
    }
  });

  it("the new fields are ignored by the old validators, not rejected: rows keep their estimate, cards keep their metrics, a card with only new deep keys shows no deep block", async () => {
    const s = await seal(true);
    const { vm } = renderWithOld(s);
    expect(vm.rows[0].est.rev).toEqual([3, "USD", 1.2e9]);
    const shard = old.parseV345CompanyViewModel(structuredClone(s.company), s.sha, NOW);
    expect(Object.keys(shard.cards[s.tickers[0]!].mx).sort()).toEqual(["dr", "fcf", "fm", "nde", "pc", "r2", "rc", "roe", "roic"]);   // gm is stripped per key
    const dcs = old.parseV351CompanyDeep(structuredClone(s.deep), NOW);
    expect(Object.keys(dcs[s.tickers[0]!]).sort()).toEqual(["ev", "ly"]);   // k8 and hm are stripped per key
    expect(dcs[s.tickers[1]!]).toBeUndefined();   // only new keys: nothing left
  });
});
