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
let dir = "", dir2 = "", dir3 = "";
let old: any, old2: any, old3: any;   // old = the 3.5.1 reader (3a6ded9), old2 = the 3.5.2 reader (14bfc4d), old3 = the live 3.5.3 reader (74f25ca)

beforeAll(async () => {
  dir = mkdtempSync(join(tmpdir(), "reader-3a6ded9-")).replace(/\\/g, "/");
  const tar = execFileSync("git", ["-C", REPO, "archive", "--format=tar", "3a6ded9", "cloud/src", "config"], { maxBuffer: 1 << 28 });
  execFileSync("tar", ["-x", "-C", dir], { input: tar });
  old = await import(/* @vite-ignore */ pathToFileURL(join(dir, "cloud/src/v213/v345-view-models.ts")).href);
  dir2 = mkdtempSync(join(tmpdir(), "reader-14bfc4d-")).replace(/\\/g, "/");
  execFileSync("tar", ["-x", "-C", dir2], { input: execFileSync("git", ["-C", REPO, "archive", "--format=tar", "14bfc4d", "cloud/src", "config"], { maxBuffer: 1 << 28 }) });
  old2 = await import(/* @vite-ignore */ pathToFileURL(join(dir2, "cloud/src/v213/v345-view-models.ts")).href);
  dir3 = mkdtempSync(join(tmpdir(), "reader-74f25ca-")).replace(/\\/g, "/");
  execFileSync("tar", ["-x", "-C", dir3], { input: execFileSync("git", ["-C", REPO, "archive", "--format=tar", "74f25ca", "cloud/src", "config"], { maxBuffer: 1 << 28 }) });
  old3 = await import(/* @vite-ignore */ pathToFileURL(join(dir3, "cloud/src/v213/v345-view-models.ts")).href);
}, 120_000);
afterAll(() => { for (const d of [dir, dir2, dir3]) if (d) rmSync(d, { recursive: true, force: true }); });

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

/** The v3.5.4 publisher shape (scripts/v345_view_models.card_block and compact_estimate): the model return is a named reason and no figure, a withheld revenue estimate is null beside its fact `fy`, `pp` rides along. */
const PX_REASON = "模型試算暫停：未通過橫斷面校準";
const withdrawnSeal = async () => {
  const base = (await world351()).top20;
  const est: Record<string, unknown> = {};
  base.rows.forEach((r, i) => { est[r.ticker] = i === 0 ? { rev: null, ord: null, px: null, fy: [256.3, "T", "CAP"], pp: 85 } : { rev: [3, "USD", 1.2e9], ord: null, px: null, rg: 12.3, pp: 40 }; });
  const env = await sealedEnvWithViewModels({ extra: { est, split: true } as any });
  const view = (await pinPublicSnapshot(env)) as any;
  const sha = await sha256Hex(await view.text(["v213:top20-report:latest"]));
  const raw = (key: string) => view.text([key]).then((t: string) => JSON.parse(t));
  const company = await raw("v213:vm:company:v1");
  const t0 = base.rows[0]!.ticker;
  company.cards[t0].estimate_ladders = { schema: "estimate-ladders-v1", as_of: "2026-11-27",
    rev: { lv: null, reason: "不外推：年增過高或屬週期性", tried: [], fy: [256.3, "T", "CAP"] }, ord: { lv: null, reason: "不外推：年增過高或屬週期性" }, px: { v: null, reason: PX_REASON },
    cov: { rev: [5, 61], ord: [3, 61], px: [0, 61] }, pp: [85, 104] };
  return { sha, top: await raw("v213:vm:top20:v1"), company, deep: await raw("v213:vm:company-deep:v1"), tickers: [t0, base.rows[1]!.ticker, base.rows[2]!.ticker] };
};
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

describe("v3.5.4 publisher shape: the three live readers (3a6ded9, 14bfc4d, 74f25ca) show nothing this round withdraws", () => {
  it("accept the seal, keep the rows and cards, and print no model return, no capped revenue figure and no band", async () => {
    const s = await withdrawnSeal();
    for (const [name, reader] of [["3a6ded9", old], ["14bfc4d", old2], ["74f25ca", old3]] as const) {
      const { top20, cards, vm } = renderWithOld(s, reader);
      expect(vm.rows.every((r: any) => r.est), name).toBe(true);   // an unknown key (fy, pp) is ignored, a null px and a null rev are valid
      const all = [...texts(top20), ...Object.values(cards).flatMap(texts)].join(String.fromCharCode(10));
      expect(all, name).not.toMatch(/股價成長 [+-]\d|熊\/基\/牛|P\/S 中位|P\/S中位|\+100%|僅百分比/);   // no price figure, no capped +100%
      expect(all, name).not.toContain("近 12 月營收年增");   // the fact line is the new Worker's to print (an old one shows the sealed annual YoY and the reason)
      if (name !== "3a6ded9") expect(all, name).toContain(`無預估：${PX_REASON}`);   // the company card block (3a6ded9 renders the same through its own wording)
      expect(texts(top20).filter(t => t.startsWith("12M預估｜營收 無預估")).length, name).toBe(1);   // the withheld row says 無預估, never a number
      expect(texts(top20).filter(t => t.startsWith("12M預估｜營收 USD 1.2B")).length, name).toBe(19);
      expect(all, name).toContain("不外推：年增過高或屬週期性");
    }
  });

  it("the live flag-ON readers (14bfc4d, 74f25ca) print no model return and no band on the Top20 or the deep card", async () => {
    const s = await withdrawnSeal();
    for (const [name, reader] of [["14bfc4d", old2], ["74f25ca", old3]] as const) {
      const vm = reader.parseV345Top20ViewModel(structuredClone(s.top), s.sha, NOW);
      const shard = reader.parseV345CompanyViewModel(structuredClone(s.company), s.sha, NOW);
      const top = reader.buildTop20FlexFromViewModel(vm, { ux: {} });
      const card = reader.buildCompanyCardFromViewModel(shard, s.tickers[0]!, { ux: {}, row: vm.rows[0] });
      for (const x of [texts(top), texts(card)]) {
        const flat = x.join(String.fromCharCode(10));
        expect(flat, name).not.toMatch(/熊 [+-]|牛 [+-]/);   // no band (14bfc4d still draws its column and slot, with a dash)
        expect(flat, name).not.toContain("+100%");
        for (const [i, t] of x.entries()) if (t === "模型試算報酬（12M）" || t === "試算 12M") expect(x[i + 1], `${name} ${t}`).not.toMatch(/^[+-]\d/);   // a slot that survives in an old reader carries no figure
      }
    }
  });
});
