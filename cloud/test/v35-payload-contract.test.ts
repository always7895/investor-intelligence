// L0 payload contract between adjacent releases: the v3.4.5 Worker (extracted from git ref cf0727b) and this v3.4.6 Worker
// must each read the other's sealed payloads without failing. The one known break is documented as a test: a seal that lists a
// CANADA price shard is refused (fail closed) by v3.4.5, so the Worker v3.4.6 goes first and the first v3.4.6 slot seals prices (V346_SEAL_PRICES default on; both flags off before a Worker rollback).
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

const V345_REF = "cf0727b";
const REF_DIR = resolve(__dirname, ".ref-v345");
const RUN = "20261128T080000Z-abcdefabcde4";
const STAMP = "2026-11-28T08:00:00Z";
const sha = (t: string) => createHash("sha256").update(t).digest("hex");
let pinRef: typeof pinCur, parseRef: typeof parseCur, parseCompanyRef: (input: unknown, sha: string, nowMs?: number) => unknown, parseTop20Ref: (input: unknown, sha: string, nowMs?: number) => unknown;

beforeAll(async () => {
  rmSync(REF_DIR, { recursive: true, force: true }); mkdirSync(REF_DIR, { recursive: true });
  const tar = resolve(REF_DIR, "ref.tar");
  execFileSync("git", ["archive", "--format=tar", "-o", tar, V345_REF, "cloud/src", "config"], { cwd: resolve(__dirname, "../..") });
  execFileSync("tar", ["-xf", "ref.tar"], { cwd: REF_DIR });
  expect(existsSync(resolve(REF_DIR, "cloud/src/v213/snapshot-seal.ts"))).toBe(true);
  pinRef = (await import(/* @vite-ignore */ resolve(REF_DIR, "cloud/src/v213/public-snapshot.ts"))).pinPublicSnapshot;
  parseRef = (await import(/* @vite-ignore */ resolve(REF_DIR, "cloud/src/v213/bottleneck-v3.ts"))).parseBottleneckV3;
  parseCompanyRef = (await import(/* @vite-ignore */ resolve(REF_DIR, "cloud/src/v213/v345-view-models.ts"))).parseV345CompanyViewModel;
  parseTop20Ref = (await import(/* @vite-ignore */ resolve(REF_DIR, "cloud/src/v213/v345-view-models.ts"))).parseV345Top20ViewModel;
});
afterAll(() => rmSync(REF_DIR, { recursive: true, force: true }));

/** A sealed run; `lazy` keys are added as content-addressed blobs and listed in the seal manifest like the real publisher does. */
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
const price = (market: string) => JSON.stringify({ schema: "v213-prices-v1", market, synthetic: true });

describe("v3.4.5 <-> v3.4.6 sealed payload contract", () => {
  it("v3.4.5 Worker reads a v3.4.6 seal without the opt-in price shards, and v3.4.6 reads a v3.4.5 seal", async () => {
    const plain = await sealedEnv({});
    expect((await pinRef(plain)).integrity).toBe("sealed");
    expect((await pinCur(plain)).integrity).toBe("sealed");
  });
  it("both read a seal listing only price markets that v3.4.5 already knew", async () => {
    const env = await sealedEnv({ "v213:prices:v1:US": price("US"), "v213:prices:v1:TAIWAN": price("TAIWAN") });
    expect((await pinRef(env)).integrity).toBe("sealed");
    expect((await pinCur(env)).integrity).toBe("sealed");
  });
  it("KNOWN BREAK: a seal listing CANADA is read by v3.4.6 but refused (fail closed) by v3.4.5", async () => {
    const env = await sealedEnv({ "v213:prices:v1:CANADA": price("CANADA") });
    expect((await pinCur(env)).integrity).toBe("sealed");
    expect((await pinRef(env)).integrity).not.toBe("sealed");
  });
  it("both parse a bottleneck v3 body with and without the new revenue_trend_basis field", () => {
    const generated = Date.parse("2026-11-26T12:00:00Z");
    const old = doc(generated), next = doc(generated);
    (next.top[1] as any).revenue_trend_basis = { quarter_end: "2026-09-30", yoy: 0.5, yoy_prev: 0.4, revenue_quarters: [], operands: [], source_sha256: "a".repeat(64) };
    for (const body of [old, next]) {
      expect(parseCur(body, generated + 3600_000)).not.toBeNull();
      expect(parseRef(body, generated + 3600_000)).not.toBeNull();
    }
  });
  it("a v3.4.5 Worker still reads a company view model whose cards carry the v3.4.6 estimate_ladders field", () => {
    const sha64 = "b".repeat(64);
    const card = {
      ticker: "MU", state: "SEC_IDENTITY_NO_BOUND_ANNUAL_FACTS", price_state: "NO_QUOTE", has_option_card: false, option_shard: null, name_zh: null,
      rank: null, score: null, original_layer: null, annual_revenue_usd: null, prior_annual_revenue_usd: null,
      estimate_ladders: { schema: "estimate-ladders-v1", as_of: "2026-11-28", rev: { lv: null, reason: "NO_PERIODIC_REVENUE_SOURCE" } },
    };
    const shard = { schema: "V345_COMPANY_VIEW_MODEL_V1", generated_at: "2026-11-28T08:00:00Z", report_sha256: sha64, price_state: "NO_QUOTE",
      sec_annual_retrieved_at: "2026-11-28T07:55:00Z", shard_index: 0, shard_count: 1, cards: { MU: card } };
    const now = Date.parse("2026-11-28T08:05:00Z");
    expect(parseCompanyRef(shard, sha64, now)).not.toBeNull();
    expect(parseCompanyRef({ ...shard, cards: { MU: { ...card, estimate_ladders: undefined } } }, sha64, now)).not.toBeNull();
  });
  it("a v3.4.5 Worker still reads a Top20 view model whose rows carry the v3.4.6 est field", () => {
    const sha64 = "c".repeat(64);
    const row = (i: number) => ({
      rank: i, ticker: "T" + i, score: 50, original_layer: "L", revenue_yoy: 0.1, net_income_margin: null, annual_revenue_usd: 1e9,
      prior_annual_revenue_usd: 9e8, filed: "2026-08-01", period_end: "2026-06-30", price_state: "NO_QUOTE", has_option_card: false,
      option_shard: null, name_zh: null, est: { rev: [3, "USD", 1.2e9], ord: null, px: ["QUOTED", 8.1] },
    });
    const vm = { schema: "V345_TOP20_VIEW_MODEL_V1", generated_at: "2026-11-28T08:00:00Z", report_sha256: sha64, price_state: "NO_QUOTE",
      coverage: { frozen_industry_layer_count: 13, screened_symbol_count: 61, sec_listing_identity_count: 36, annual_two_period_sec_bound_count: 28,
        latest_annual_filed_at: "2026-08-01", latest_annual_period_end: "2026-06-30", sec_identity_retrieved_at: "2026-11-28T07:00:00Z",
        sec_annual_retrieved_at: "2026-11-28T07:00:00Z" },
      rows: Array.from({ length: 20 }, (_, i) => row(i + 1)) };
    expect(parseTop20Ref(vm, sha64, Date.parse("2026-11-28T08:05:00Z"))).not.toBeNull();
  });
});
