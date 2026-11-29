// L0 payload contract between v3.4.6 (git ref d786c60) and this v3.4.7: each Worker must read the other's sealed payloads. v3.4.7 adds only
// an additive block (`l13f`) inside the existing Top20 view model, and additive fields (`qoq`, `panel`) in the sealed bottleneck v3
// `leopold` object: no new lazy key, so a v3.4.6 Worker reads a v3.4.7 seal and the reverse. The release order in RUNBOOK 7 still applies.
import { execFileSync } from "node:child_process";
import { existsSync, mkdirSync, rmSync } from "node:fs";
import { resolve } from "node:path";
import { createHash } from "node:crypto";
import { beforeAll, afterAll, describe, expect, it } from "vitest";
import { asKv, MemoryKv } from "./fake-kv";
import { sealUnboundReport } from "./sealed-report-migration";
import { doc } from "./bottleneck-v3-fixture";
import { SNAPSHOT_SEAL_KEY } from "../src/v213/snapshot-seal";
import { pinPublicSnapshot as pinCur } from "../src/v213/public-snapshot";
import { parseBottleneckV3 as parseCur } from "../src/v213/bottleneck-v3";
import { parseV345Top20ViewModel as parseTop20Cur } from "../src/v213/v345-view-models";

const V346_REF = "d786c60";
const REF_DIR = resolve(__dirname, ".ref-v346");
const RUN = "20261128T080000Z-abcdefabcde4";
const STAMP = "2026-11-28T08:00:00Z";
const sha = (t: string) => createHash("sha256").update(t).digest("hex");
let pinRef: typeof pinCur, parseRef: typeof parseCur, parseTop20Ref: (input: unknown, sha: string, nowMs?: number) => unknown;

beforeAll(async () => {
  rmSync(REF_DIR, { recursive: true, force: true }); mkdirSync(REF_DIR, { recursive: true });
  const tar = resolve(REF_DIR, "ref.tar");
  execFileSync("git", ["archive", "--format=tar", "-o", tar, V346_REF, "cloud/src", "config"], { cwd: resolve(__dirname, "../..") });
  execFileSync("tar", ["-xf", "ref.tar"], { cwd: REF_DIR });
  expect(existsSync(resolve(REF_DIR, "cloud/src/v213/snapshot-seal.ts"))).toBe(true);
  pinRef = (await import(/* @vite-ignore */ resolve(REF_DIR, "cloud/src/v213/public-snapshot.ts"))).pinPublicSnapshot;
  parseRef = (await import(/* @vite-ignore */ resolve(REF_DIR, "cloud/src/v213/bottleneck-v3.ts"))).parseBottleneckV3;
  parseTop20Ref = (await import(/* @vite-ignore */ resolve(REF_DIR, "cloud/src/v213/v345-view-models.ts"))).parseV345Top20ViewModel;
});
afterAll(() => rmSync(REF_DIR, { recursive: true, force: true }));

async function sealedEnv(lazy: Record<string, string>) {
  const kv = new MemoryKv();
  kv.values.set("v213:top20-report:latest", JSON.stringify({ generated_at: STAMP, synthetic: true }));
  kv.values.set("last_successful_pipeline_timestamp", STAMP);
  await sealUnboundReport(kv, RUN);
  const sealKey = `snapshot:${RUN}:${SNAPSHOT_SEAL_KEY}`;
  const seal = JSON.parse(kv.values.get(sealKey)!);
  for (const [key, body] of Object.entries(lazy)) {
    kv.values.set(`blob:v1:${sha(body)}`, body);
    seal.objects[key] = { sha256: sha(body), utf8_bytes: new TextEncoder().encode(body).byteLength };
  }
  const text = JSON.stringify(seal);
  kv.values.set(sealKey, text);
  const pointer = JSON.parse(kv.values.get("snapshot:current")!);
  pointer.seal_sha256 = sha(text);
  kv.values.set("snapshot:current", JSON.stringify(pointer));
  return { PUBLIC_CACHE: asKv(kv) } as any;
}

const sha64 = "d".repeat(64);
const row = (i: number) => ({
  rank: i, ticker: "T" + i, score: 50, original_layer: "L", revenue_yoy: 0.1, net_income_margin: null, annual_revenue_usd: 1e9,
  prior_annual_revenue_usd: 9e8, filed: "2026-08-01", period_end: "2026-06-30", price_state: "NO_QUOTE", has_option_card: false, option_shard: null, name_zh: null,
});
const vm346 = {
  schema: "V345_TOP20_VIEW_MODEL_V1", generated_at: STAMP, report_sha256: sha64, price_state: "NO_QUOTE",
  coverage: { frozen_industry_layer_count: 13, screened_symbol_count: 61, sec_listing_identity_count: 36, annual_two_period_sec_bound_count: 28,
    latest_annual_filed_at: "2026-08-01", latest_annual_period_end: "2026-06-30", sec_identity_retrieved_at: "2026-11-28T07:00:00Z", sec_annual_retrieved_at: "2026-11-28T07:00:00Z" },
  rows: Array.from({ length: 20 }, (_, i) => row(i + 1)),
};
const vm347 = {
  ...vm346,
  l13f: { v: 1, period: "2026-09-30", filed: "2026-11-16", lag_days: 47, late_days: 0, book_usd: 532680878, positions: 9, qoq: { NEW: 1, ADD: 1, TRIM: 3, EXIT: 19, UNCHANGED: 2 },
    periods_held: 8, cusip_map_complete: true, moves: [["SHAZ", "ADD", 0.4957]], panel: { ok: 7, total: 7 }, recon: { CONSISTENT: 5, DIVERGENT: 4 }, regime_review: false },
};
const now = Date.parse("2026-11-28T08:05:00Z");

describe("v3.4.6 <-> v3.4.7 sealed payload contract", () => {
  it("v3.4.6 reads a v3.4.7 Top20 view model with the l13f block; v3.4.7 reads a v3.4.6 one without them", () => {
    expect(parseTop20Ref(vm347, sha64, now)).not.toBeNull();
    expect(parseTop20Cur(vm347 as any, sha64, now)).not.toBeNull();
    expect(parseTop20Ref(vm346, sha64, now)).not.toBeNull();
    expect(parseTop20Cur(vm346 as any, sha64, now)).not.toBeNull();
  });
  it("both read a seal that lists the same lazy keys with the v3.4.7 view model body", async () => {
    const env = await sealedEnv({ "v213:vm:top20:v1": JSON.stringify(vm347) });
    expect((await pinRef(env)).integrity).toBe("sealed");
    expect((await pinCur(env)).integrity).toBe("sealed");
    const old = await sealedEnv({ "v213:vm:top20:v1": JSON.stringify(vm346) });
    expect((await pinRef(old)).integrity).toBe("sealed");
    expect((await pinCur(old)).integrity).toBe("sealed");
  });
  it("both parse a bottleneck v3 body whose leopold object carries the v3.4.7 qoq and panel fields", () => {
    const generated = Date.parse("2026-11-26T12:00:00Z");
    const next = doc(generated);
    (next.top[1] as any).leopold = { long_weight: 0.2, status: "HELD", qoq: { action: "ADD", shares_change_pct: 0.5 }, panel: { holders: 3, adds: 2, trims: 1 } };
    expect(parseCur(next, generated + 3600_000)).not.toBeNull();
    expect(parseRef(next, generated + 3600_000)).not.toBeNull();
  });
  it("the lazy key whitelist did not change: v3.4.7 added no lazy key (a rollback needs no seal rewrite)", () => {
    const now347 = execFileSync("git", ["show", `${V346_REF}:cloud/src/v213/snapshot-seal.ts`], { cwd: resolve(__dirname, "../..") }).toString();
    const cur = execFileSync("git", ["show", "HEAD:cloud/src/v213/snapshot-seal.ts"], { cwd: resolve(__dirname, "../..") }).toString();
    const re = /export const SNAPSHOT_LAZY_KEY_RE = (\/.+\/);/;
    // v3.5.1 added exactly one lazy key (the company-deep blob); a v3.5.0.x Worker refuses a seal that lists it, so V351_SPLIT_COMPANY=0 comes before a Worker rollback
    expect(cur.match(re)![1]!.replace("|company-deep:v1", "")).toBe(now347.match(re)![1]);
    expect(cur.match(re)![1]!).toContain("|company-deep:v1");
  });
});
