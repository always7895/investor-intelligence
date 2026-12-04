// L0 payload contract between v3.4.6 (d786c60) and v3.4.7+.
import { existsSync, rmSync } from "node:fs";
import { resolve } from "node:path";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { gitArchiveInto, gitShowFile, sealReportEnv, vmBase, vmRow } from "./helpers/v342-world-helper";
import { pinPublicSnapshot as pinCur } from "../src/v213/public-snapshot";
import { parseV345Top20ViewModel as parseTop20Cur } from "../src/v213/v345-view-models";

const V346_REF = "d786c60", REF_DIR = resolve(__dirname, ".ref-v346"), RUN = "20261128T080000Z-abcdefabcde4", STAMP = "2026-11-28T08:00:00Z";
let pinRef: typeof pinCur, parseTop20Ref: any;
beforeAll(async () => {
  gitArchiveInto(V346_REF, REF_DIR); expect(existsSync(resolve(REF_DIR, "cloud/src/v213/snapshot-seal.ts"))).toBe(true);
  pinRef = (await import(/* @vite-ignore */ resolve(REF_DIR, "cloud/src/v213/public-snapshot.ts"))).pinPublicSnapshot;
  parseTop20Ref = (await import(/* @vite-ignore */ resolve(REF_DIR, "cloud/src/v213/v345-view-models.ts"))).parseV345Top20ViewModel;
});
afterAll(() => rmSync(REF_DIR, { recursive: true, force: true }));
const sealedEnv = (lazy: Record<string, string>) => sealReportEnv(RUN, { stamp: STAMP, report: { generated_at: STAMP, synthetic: true }, lazy });
const sha64 = "d".repeat(64), now = Date.parse("2026-11-28T08:05:00Z"), b = vmBase(STAMP, sha64);
const vm346 = { ...b, coverage: { ...b.coverage, sec_identity_retrieved_at: "2026-11-28T07:00:00Z", sec_annual_retrieved_at: "2026-11-28T07:00:00Z" }, rows: Array.from({ length: 20 }, (_, i) => vmRow(i + 1)) };
const vm347 = { ...vm346, l13f: { v: 1, period: "2026-09-30", filed: "2026-11-16", lag_days: 47, late_days: 0, book_usd: 532680878, positions: 9, qoq: { NEW: 1, ADD: 1, TRIM: 3, EXIT: 19, UNCHANGED: 2 }, periods_held: 8, cusip_map_complete: true, moves: [["SHAZ", "ADD", 0.4957]], panel: { ok: 7, total: 7 }, recon: { CONSISTENT: 5, DIVERGENT: 4 }, regime_review: false } };
describe("v3.4.6 <-> v3.4.7 sealed payload contract", () => {
  it("v3.4.6 reads a v3.4.7 Top20 view model with the l13f block; v3.4.7 reads a v3.4.6 one without them", () => { for (const body of [vm347, vm346]) { expect(parseTop20Ref(body, sha64, now)).not.toBeNull(); expect(parseTop20Cur(body as any, sha64, now)).not.toBeNull(); } });
  it("both read a seal that lists the same lazy keys with the v3.4.7 view model body", async () => { for (const body of [vm347, vm346]) { const env = await sealedEnv({ "v213:vm:top20:v1": JSON.stringify(body) }); expect((await pinRef(env)).integrity).toBe("sealed"); expect((await pinCur(env)).integrity).toBe("sealed"); } });
  it("the lazy key whitelist did not change: v3.4.7 added no lazy key (a rollback needs no seal rewrite)", () => {
    const re = /export const SNAPSHOT_LAZY_KEY_RE = (\/.+\/);/, cur = gitShowFile("HEAD", "cloud/src/v213/snapshot-seal.ts").match(re)![1]!;
    expect(cur.replace("|company-deep:v1", "")).toBe(gitShowFile(V346_REF, "cloud/src/v213/snapshot-seal.ts").match(re)![1]); expect(cur).toContain("|company-deep:v1");
  });
});
