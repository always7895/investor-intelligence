// v3.5.0.3 <-> v3.5.1 payload contract at render level (git ref a573c04 = the live v3.5.0.3 Worker).
// Both ways: the new Worker reads and renders a v3.5.0.3 seal (single company blob with inline dc, no mx) and a v3.5.1 seal (core + deep keys, mx);
// the old Worker parses and renders the new core and Top20 blobs. KNOWN BREAK (documented, fail closed): a v3.5.0.3 Worker refuses a seal that
// LISTS the deep key, so a Worker rollback is only done after RUNBOOK 7.2 put the pointer back on the pre-install seal (never the Worker alone).
import { execFileSync } from "node:child_process";
import { existsSync, mkdirSync, rmSync } from "node:fs";
import { resolve } from "node:path";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { assertLineMessages } from "../src/line-messages";
import { pinPublicSnapshot as pinCur } from "../src/v213/public-snapshot";
import {
  buildCompanyCardFromViewModel, loadSealedCompanyViewModelFor, parseV351CompanyDeep, VM_COMPANY_DEEP_KEY, VM_COMPANY_KEY,
} from "../src/v213/v345-view-models";
import { sealedEnvWithViewModels, NOW } from "./v345-vm-fixture";
import { loadSealedTop20ViewModel } from "../src/v213/v345-view-models";

const REF = "a573c04";
const REF_DIR = resolve(__dirname, ".ref-v3503");
let pinRef: typeof pinCur, parseCompanyRef: (i: unknown, sha: string, n?: number) => any, parseTop20Ref: (i: unknown, sha: string, n?: number) => any;
let buildCompanyRef: (shard: unknown, symbol: string) => any, buildTop20Ref: (vm: unknown) => any;
const flat = (m: unknown) => JSON.stringify(m);

beforeAll(async () => {
  rmSync(REF_DIR, { recursive: true, force: true }); mkdirSync(REF_DIR, { recursive: true });
  execFileSync("git", ["archive", "--format=tar", "-o", resolve(REF_DIR, "ref.tar"), REF, "cloud/src", "config"], { cwd: resolve(__dirname, "../..") });
  execFileSync("tar", ["-xf", "ref.tar"], { cwd: REF_DIR });
  expect(existsSync(resolve(REF_DIR, "cloud/src/v213/snapshot-seal.ts"))).toBe(true);
  pinRef = (await import(/* @vite-ignore */ resolve(REF_DIR, "cloud/src/v213/public-snapshot.ts"))).pinPublicSnapshot;
  const vm = await import(/* @vite-ignore */ resolve(REF_DIR, "cloud/src/v213/v345-view-models.ts"));
  parseCompanyRef = vm.parseV345CompanyViewModel; parseTop20Ref = vm.parseV345Top20ViewModel;
  buildCompanyRef = vm.buildCompanyCardFromViewModel; buildTop20Ref = vm.buildTop20FlexFromViewModel;
});
afterAll(() => rmSync(REF_DIR, { recursive: true, force: true }));
beforeEach(() => { vi.useFakeTimers({ toFake: ["Date"] }); vi.setSystemTime(NOW); });
afterEach(() => { vi.useRealTimers(); });

const PATH = "1633978/000119312526442758/d163169dex991.htm";
const DC_ALL = { ly: ["memory", "記憶體"], f13: ["2026-09-30", "ADD", 0.5, 4e8], ev: [["2026-11-02", "標題", PATH, 1]] };   // a sourced deep block of the v3.4.9 shape
const MX_CARD = { roic: [22.1, "2026-06-30", "2026-08-01"], dr: [29.4, "2026-06-30", "2026-08-01"], fm: "NO_CAPEX_TAG", r2: [57.4, "2026-11-27", "2026-11-27"], pc: [8.1, "2026-06-30", "2026-08-01"], roe: "EQUITY_NONPOSITIVE" };
const MX_ROW = { roic: 22.1, dr: 29.4, fm: "NO_CAPEX_TAG", r2: 57.4, pc: 8.1 };
const first = async (env: any) => { const vm = await loadSealedTop20ViewModel((await pinCur(env)) as any, NOW); return vm!.rows[0]!.ticker; };

describe("v3.5.0.3 <-> v3.5.1 company blob split", () => {
  it("the new Worker reads an old seal (single company blob, inline dc, no mx) and renders the deep lines", async () => {
    const t = await first(await sealedEnvWithViewModels({}));
    const old = await sealedEnvWithViewModels({ deep: { [t]: DC_ALL as any }, bd: { [t]: ["13F"] } });
    const got = await loadSealedCompanyViewModelFor((await pinCur(old)) as any, t, NOW);
    expect(got?.card.dc).toBeDefined();
    const text = flat(buildCompanyCardFromViewModel(got!.shard, t)!);
    expect(text).toContain("公司深度資料");
    expect(text).not.toMatch(/undefined|NaN/);
  });

  it("the new Worker joins the deep blob to its card, and skips a stale, foreign-schema or oversized-field deep blob without losing the core card", async () => {
    const env0 = await sealedEnvWithViewModels({});
    const t = await first(env0);
    const split = await sealedEnvWithViewModels({ deep: { [t]: DC_ALL as any }, extra: { split: true, mx: { [t]: MX_CARD } } });
    const merged = await loadSealedCompanyViewModelFor((await pinCur(split)) as any, t, NOW);
    expect(merged?.card.dc?.ly).toEqual(["memory", "記憶體"]);
    expect(merged?.card.mx?.roic).toEqual(MX_CARD.roic);
    expect(flat(buildCompanyCardFromViewModel(merged!.shard, t)!)).toContain("公司深度資料");   // the callers render from the shard, so the join must be in it
    const day = (shift: number) => new Date(NOW + shift * 86_400_000).toISOString().slice(0, 10);
    const bad = [
      JSON.stringify({ schema: "V351_COMPANY_DEEP_VIEW_MODEL_V1", as_of: day(-5), cards: { [t]: DC_ALL } }),   // stale on its own clock
      JSON.stringify({ schema: "V999_FUTURE", as_of: day(0), cards: { [t]: DC_ALL } }),                       // schema the Worker does not know
      JSON.stringify({ schema: "V351_COMPANY_DEEP_VIEW_MODEL_V1", as_of: day(0), cards: { [t]: { ly: "not a pair" } } }),   // an invalid block is dropped alone
      "not json",
    ];
    for (const deepBody of bad) {
      const env = await sealedEnvWithViewModels({ deep: { [t]: DC_ALL as any }, extra: { split: true, mx: { [t]: MX_CARD } }, deepBody });
      const got = await loadSealedCompanyViewModelFor((await pinCur(env)) as any, t, NOW);
      expect(got, deepBody.slice(0, 40)).not.toBeNull();            // the core card is judged on its own
      expect(got!.card.dc).toBeUndefined();
      expect(got!.card.mx?.roic).toEqual(MX_CARD.roic);
      assertLineMessages(buildCompanyCardFromViewModel(got!.shard, t)!);
    }
  });

  it("each key has its own freshness: a fresh deep blob never rescues a stale core, and a stale core never takes the deep blob down", async () => {
    const env0 = await sealedEnvWithViewModels({});
    const t = await first(env0);
    const env = await sealedEnvWithViewModels({ deep: { [t]: DC_ALL as any }, extra: { split: true } });
    expect(await loadSealedCompanyViewModelFor((await pinCur(env)) as any, t, NOW + 15 * 3600_000)).toBeNull();   // core older than 14 h: fail closed
    const day = new Date(NOW).toISOString().slice(0, 10);
    expect(parseV351CompanyDeep({ schema: "V351_COMPANY_DEEP_VIEW_MODEL_V1", as_of: day, cards: { [t]: DC_ALL } }, NOW + 15 * 3600_000)).not.toBeNull();   // the deep blob is judged by its own day
    expect(parseV351CompanyDeep({ schema: "V351_COMPANY_DEEP_VIEW_MODEL_V1", as_of: day, cards: { [t]: DC_ALL } }, NOW + 4 * 86_400_000)).toBeNull();
  });

  it("the old Worker parses AND renders the new core, Top20 rows with mx and a card whose dc moved out (it ignores mx; the deep lines are what it loses)", async () => {
    const env0 = await sealedEnvWithViewModels({});
    const t = await first(env0);
    const env = await sealedEnvWithViewModels({ deep: { [t]: DC_ALL as any }, bd: { [t]: ["13F"] }, extra: { split: true, mx: { [t]: MX_CARD }, rowMx: { [t]: MX_ROW } } });
    const view = (await pinCur(env)) as any;
    const rawReport = await view.text(["v213:top20-report:latest"]);
    const sha = (await import("../src/v213/v345-view-models")).sha256Hex;
    const expected = await sha(rawReport);
    const company = parseCompanyRef(await view.json([VM_COMPANY_KEY]), expected, NOW);
    expect(company).not.toBeNull();
    const msgs = buildCompanyRef(company, t);
    assertLineMessages(msgs);
    expect(flat(msgs)).not.toContain("公司深度資料");
    const top20 = parseTop20Ref(await view.json(["v213:vm:top20:v1"]), expected, NOW);
    expect(top20?.rows[0]?.mx?.roic).toBe(22.1);                    // parsed through, ignored by the old renderer
    assertLineMessages(buildTop20Ref(top20));
  });

  it("KNOWN BREAK: a v3.5.0.3 Worker refuses (fail closed) a seal that lists the deep key; the v3.5.1 Worker and a flag-off seal are fine", async () => {
    const t = await first(await sealedEnvWithViewModels({}));
    const withDeep = await sealedEnvWithViewModels({ deep: { [t]: DC_ALL as any }, extra: { split: true } });
    expect((await pinCur(withDeep)).integrity).toBe("sealed");
    expect((await pinRef(withDeep)).integrity).not.toBe("sealed");
    const flagOff = await sealedEnvWithViewModels({ deep: { [t]: DC_ALL as any } });                 // a seal in the old single-blob shape (a local V351_SPLIT_COMPANY=0 run)
    expect((await pinCur(flagOff)).integrity).toBe("sealed");
    expect((await pinRef(flagOff)).integrity).toBe("sealed");
    expect(VM_COMPANY_DEEP_KEY).toBe("v213:vm:company-deep:v1");
  });
});
