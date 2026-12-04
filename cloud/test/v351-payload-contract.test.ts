// v3.5.0.3 <-> v3.5.1 payload contract at render level (a573c04 = live v3.5.0.3 Worker).
import { existsSync, rmSync } from "node:fs";
import { resolve } from "node:path";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { assertLineMessages } from "../src/line-messages";
import { pinPublicSnapshot as pinCur } from "../src/v213/public-snapshot";
import { buildCompanyCardFromViewModel, loadSealedCompanyViewModelFor, loadSealedTop20ViewModel, parseV351CompanyDeep, sha256Hex, VM_COMPANY_DEEP_KEY, VM_COMPANY_KEY } from "../src/v213/v345-view-models";
import { sealedEnvWithViewModels, NOW } from "./v345-vm-fixture";
import { flat, gitArchiveInto } from "./helpers/v342-world-helper";

const REF = "a573c04", REF_DIR = resolve(__dirname, ".ref-v3503"), PATH = "1633978/000119312526442758/d163169dex991.htm";
const DC_ALL = { ly: ["memory", "記憶體"], f13: ["2026-09-30", "ADD", 0.5, 4e8], ev: [["2026-11-02", "標題", PATH, 1]] };
const MX_CARD = { roic: [22.1, "2026-06-30", "2026-08-01"], dr: [29.4, "2026-06-30", "2026-08-01"], fm: "NO_CAPEX_TAG", r2: [57.4, "2026-11-27", "2026-11-27"], pc: [8.1, "2026-06-30", "2026-08-01"], roe: "EQUITY_NONPOSITIVE" };
const first = async () => (await loadSealedTop20ViewModel((await pinCur(await sealedEnvWithViewModels({}))) as any, NOW))!.rows[0]!.ticker;
let pinRef: typeof pinCur, parseCompanyRef: any, parseTop20Ref: any, buildCompanyRef: any, buildTop20Ref: any;
beforeAll(async () => {
  gitArchiveInto(REF, REF_DIR); expect(existsSync(resolve(REF_DIR, "cloud/src/v213/snapshot-seal.ts"))).toBe(true);
  pinRef = (await import(/* @vite-ignore */ resolve(REF_DIR, "cloud/src/v213/public-snapshot.ts"))).pinPublicSnapshot;
  ({ parseV345CompanyViewModel: parseCompanyRef, parseV345Top20ViewModel: parseTop20Ref, buildCompanyCardFromViewModel: buildCompanyRef, buildTop20FlexFromViewModel: buildTop20Ref } = await import(/* @vite-ignore */ resolve(REF_DIR, "cloud/src/v213/v345-view-models.ts")));
});
afterAll(() => rmSync(REF_DIR, { recursive: true, force: true }));
beforeEach(() => { vi.useFakeTimers({ toFake: ["Date"] }); vi.setSystemTime(NOW); });
afterEach(() => { vi.useRealTimers(); });
describe("v3.5.0.3 <-> v3.5.1 company blob split", () => {
  it("the new Worker reads an old seal (single company blob, inline dc, no mx) and renders the deep lines", async () => {
    const t = await first(), got = await loadSealedCompanyViewModelFor((await pinCur(await sealedEnvWithViewModels({ deep: { [t]: DC_ALL as any }, bd: { [t]: ["13F"] } }))) as any, t, NOW);
    expect(got?.card.dc).toBeDefined(); const text = flat(buildCompanyCardFromViewModel(got!.shard, t)!); expect(text).toContain("公司深度資料"); expect(text).not.toMatch(/undefined|NaN/);
  });
  it("the new Worker joins the deep blob to its card, and skips a stale, foreign-schema or oversized-field deep blob without losing the core card", async () => {
    const t = await first(), split = await sealedEnvWithViewModels({ deep: { [t]: DC_ALL as any }, extra: { split: true, mx: { [t]: MX_CARD } } }), merged = await loadSealedCompanyViewModelFor((await pinCur(split)) as any, t, NOW);
    expect(merged?.card.dc?.ly).toEqual(["memory", "記憶體"]); expect(merged?.card.mx?.roic).toEqual(MX_CARD.roic); expect(flat(buildCompanyCardFromViewModel(merged!.shard, t)!)).toContain("公司深度資料");
    const day = (shift: number) => new Date(NOW + shift * 86_400_000).toISOString().slice(0, 10);
    for (const deepBody of [JSON.stringify({ schema: "V351_COMPANY_DEEP_VIEW_MODEL_V1", as_of: day(-5), cards: { [t]: DC_ALL } }), JSON.stringify({ schema: "V999_FUTURE", as_of: day(0), cards: { [t]: DC_ALL } }), JSON.stringify({ schema: "V351_COMPANY_DEEP_VIEW_MODEL_V1", as_of: day(0), cards: { [t]: { ly: "not a pair" } } }), "not json"]) {
      const got = await loadSealedCompanyViewModelFor((await pinCur(await sealedEnvWithViewModels({ deep: { [t]: DC_ALL as any }, extra: { split: true, mx: { [t]: MX_CARD } }, deepBody }))) as any, t, NOW);
      expect(got, deepBody.slice(0, 40)).not.toBeNull(); expect(got!.card.dc).toBeUndefined(); expect(got!.card.mx?.roic).toEqual(MX_CARD.roic); assertLineMessages(buildCompanyCardFromViewModel(got!.shard, t)!);
    }
  });
  it("each key has its own freshness: a fresh deep blob never rescues a stale core, and a stale core never takes the deep blob down", async () => {
    const t = await first(), env = await sealedEnvWithViewModels({ deep: { [t]: DC_ALL as any }, extra: { split: true } }), day = new Date(NOW).toISOString().slice(0, 10);
    expect(await loadSealedCompanyViewModelFor((await pinCur(env)) as any, t, NOW + 15 * 3600_000)).toBeNull();
    expect(parseV351CompanyDeep({ schema: "V351_COMPANY_DEEP_VIEW_MODEL_V1", as_of: day, cards: { [t]: DC_ALL } }, NOW + 15 * 3600_000)).not.toBeNull();
    expect(parseV351CompanyDeep({ schema: "V351_COMPANY_DEEP_VIEW_MODEL_V1", as_of: day, cards: { [t]: DC_ALL } }, NOW + 4 * 86_400_000)).toBeNull();
  });
  it("the old Worker parses AND renders the new core, Top20 rows with mx and a card whose dc moved out (it ignores mx; the deep lines are what it loses)", async () => {
    const t = await first(), env = await sealedEnvWithViewModels({ deep: { [t]: DC_ALL as any }, bd: { [t]: ["13F"] }, extra: { split: true, mx: { [t]: MX_CARD }, rowMx: { [t]: { roic: 22.1, dr: 29.4, fm: "NO_CAPEX_TAG", r2: 57.4, pc: 8.1 } } } });
    const view = (await pinCur(env)) as any, expected = await sha256Hex(await view.text(["v213:top20-report:latest"])), company = parseCompanyRef(await view.json([VM_COMPANY_KEY]), expected, NOW);
    expect(company).not.toBeNull(); const msgs = buildCompanyRef(company, t); assertLineMessages(msgs); expect(flat(msgs)).not.toContain("公司深度資料");
    const top20 = parseTop20Ref(await view.json(["v213:vm:top20:v1"]), expected, NOW); expect(top20?.rows[0]?.mx?.roic).toBe(22.1); assertLineMessages(buildTop20Ref(top20));
  });
  it("KNOWN BREAK: a v3.5.0.3 Worker refuses (fail closed) a seal that lists the deep key; the v3.5.1 Worker and a flag-off seal are fine", async () => {
    const t = await first(), withDeep = await sealedEnvWithViewModels({ deep: { [t]: DC_ALL as any }, extra: { split: true } }), flagOff = await sealedEnvWithViewModels({ deep: { [t]: DC_ALL as any } });
    expect((await pinCur(withDeep)).integrity).toBe("sealed"); expect((await pinRef(withDeep)).integrity).not.toBe("sealed");
    expect((await pinCur(flagOff)).integrity).toBe("sealed"); expect((await pinRef(flagOff)).integrity).toBe("sealed"); expect(VM_COMPANY_DEEP_KEY).toBe("v213:vm:company-deep:v1");
  });
});
