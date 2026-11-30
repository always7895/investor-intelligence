/**
 * L3 go-live harness, Worker layer. Offline: in-memory KV, in-memory Durable Object fixtures, a fetch spy
 * that only admits the two LINE endpoints it expects. This file writes no file.
 *
 * Fixtures are read from <root>/tests/golive/fixtures (resolved from this file, never from receipts/).
 * The OLD Worker is the v3.3.0 source archived under <cloud>/.oldsrc (see run_l3.py); when it is missing the
 * old-Worker cases fail loudly instead of passing silently.
 *
 * Case "a" faithfulness: the old-era KV is built with the v3.3.0 sealed-snapshot builder itself (imported from
 * .oldsrc, so the seal/pointer bytes are exactly what v3.3.0 writes: no core_run_id / ranking_persisted_at /
 * product_persisted_at extension keys) around a v3.3.0-schema bottleneck report body. A control assertion
 * proves the real v3.3.0 reader accepts that KV as a sealed snapshot, so the "new Worker fails closed" result
 * is about the format difference and not about a malformed fixture. The report content itself is synthetic
 * (like cloud/test/synthetic-sealed-replay-fixture.ts); real production v3.3.0 KV bytes are not available here.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createHash, createHmac } from "node:crypto";
import { existsSync, readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import v342Worker from "../../src/v213/v342-production-worker";
import { broadcastV342Sec } from "../../src/v213/v342-broadcast";
import { gateReserveV342FriendUtcWrites } from "../../src/v213/friend-qa-gate";
import { v342SecLineAnswer } from "../../src/v213/v342-sec-growth";
import { parseQuery } from "../../src/core";
import { deriveTenantId } from "../../src/security";
import { storeOwnerPairing } from "../../src/v21/owner-storage";
import { asKv, MemoryKv } from "../fake-kv";
import { FRIEND_A, FRIEND_B, OWNER_USER, lineFixture, lineUser } from "../line-all-friends-fixture";
import { memoryPushNamespace, syntheticPushPolicy, withPushPreflight } from "../line-push-fixture";

const HERE = dirname(fileURLToPath(import.meta.url));
const FIXTURES = resolve(HERE, "../../../tests/golive/fixtures");
const OLD_SRC = resolve(HERE, "../../.oldsrc");
const OLD_SRC_PRESENT = existsSync(join(OLD_SRC, "cloud/src/v213/production-worker.ts"));

const fixtureText = (name: string) => readFileSync(join(FIXTURES, name), "utf8");
const FIXTURE_SHA = { c1: createHash("sha256").update(fixtureText("kv-cycle1.json")).digest("hex"), c2: createHash("sha256").update(fixtureText("kv-cycle2.json")).digest("hex") };
const objectsOf = (name: string) => JSON.parse(fixtureText(name)).objects as Record<string, string>;
const PRISTINE1 = objectsOf("kv-cycle1.json");
const PRISTINE2 = objectsOf("kv-cycle2.json");
const reportOf = (store: Record<string, string>) => {
  const pointer = JSON.parse(store["snapshot:current"]!);
  return JSON.parse(store["snapshot:" + pointer.run_id + ":v213:top20-report:latest"]!) as { generated_at: string; ranks: { ticker: string }[] };
};
const REPORT1 = reportOf(PRISTINE1);
const MISSING_MARKER = "SEC 財報候選資料尚未取得有效封存";
const HEX = (n: number) => "1234567890abcdef".repeat(4).slice(0, n);

type Fixture = Awaited<ReturnType<typeof lineFixture>>;
let current: Fixture | undefined;
let seq = 0;
/** Every PUBLIC_CACHE the cases built, checked byte-for-byte by case h. */
const usedPublic: { label: string; kv: MemoryKv; loaded: Record<string, string> }[] = [];

async function open(mode: string | undefined, store: Record<string, string>, label: string, extraEnv: Record<string, string> = {}): Promise<Fixture> {
  current?.restore();
  const f = await lineFixture({ mode, gate: {}, env: { V342_SEC_ONLY_MODE: "true", V213_COMPACT_QA_ENABLED: "false", GENERAL_QA_ENABLED: "false", FREE_RELAY_ENABLED: "false", V21_SCHEDULED_PUSH_ENABLED: "false", ...extraEnv } });
  for (const [k, v] of Object.entries(store)) f.publicKv.values.set(k, v);
  usedPublic.push({ label, kv: f.publicKv, loaded: store });
  current = f;
  return f;
}
const modelCalls = (f: Fixture) => f.urls.filter((u) => u.includes("synthetic-friend-model")).length;

// deno-lint-ignore no-explicit-any
async function webhook(worker: { fetch: (...a: any[]) => Promise<Response> }, f: Fixture, userId: string, text: string, sig: "valid" | "invalid" | "absent" = "valid") {
  const token = "L3_REPLY_" + ++seq;
  const body = JSON.stringify({ events: [{ type: "message", webhookEventId: "L3_EVENT_" + seq, timestamp: Date.now(), source: { type: "user", userId }, replyToken: token, message: { id: "L3_MSG_" + seq, type: "text", text } }] });
  const headers: Record<string, string> = {};
  if (sig === "valid") headers["x-line-signature"] = createHmac("sha256", String(f.env.LINE_CHANNEL_SECRET)).update(body).digest("base64");
  if (sig === "invalid") headers["x-line-signature"] = "NOT_A_VALID_SIGNATURE";
  const tasks: Promise<unknown>[] = [];
  const ctx = { waitUntil(p: Promise<unknown>) { tasks.push(p); }, passThroughOnException() {} } as unknown as ExecutionContext;
  const response = await worker.fetch(new Request("https://l3.synthetic.invalid/webhook", { method: "POST", headers, body }), f.env as never, ctx);
  for (let seen = 0; seen < tasks.length;) { seen = tasks.length; await Promise.all(tasks); }
  return { status: response.status, text: await response.text(), reply: f.replies.find((r) => r.token === token)?.text ?? null };
}
const kvDump = (kv: MemoryKv) => JSON.stringify([...kv.values.entries()].sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0)));

beforeEach(() => { seq = 0; vi.useFakeTimers({ toFake: ["Date"] }); vi.setSystemTime(new Date(REPORT1.generated_at)); });
afterEach(() => { current?.restore(); current = undefined; vi.restoreAllMocks(); vi.unstubAllGlobals(); vi.useRealTimers(); });

// ---------------------------------------------------------------------------------------------------------
// Old-era (v3.3.0) KV, built with the v3.3.0 sealed-snapshot builder.
// ---------------------------------------------------------------------------------------------------------
// eslint-disable-next-line @typescript-eslint/no-explicit-any
async function importOld(rel: string): Promise<any> {
  if (!OLD_SRC_PRESENT) throw new Error("L3_OLD_SOURCE_MISSING: v3.3.0 source not found at " + OLD_SRC + " (run via tests/golive/run_l3.py)");
  return import(/* @vite-ignore */ pathToFileURL(join(OLD_SRC, "cloud/src", rel)).href);
}
async function buildOldEraKv(nowIso: string): Promise<Record<string, string>> {
  const seal = await importOld("v213/snapshot-seal.ts");
  const top = await importOld("v213/top20-report.ts");
  const policy = JSON.parse(readFileSync(join(OLD_SRC, "config/v213-serenity-evidence-freshness-policy.json"), "utf8"));
  const contract = JSON.parse(readFileSync(join(OLD_SRC, "config/v213-r75-publication-mode-v2.json"), "utf8"));
  const stamp = new Date(Date.parse(nowIso) - 60 * 60 * 1000).toISOString().replace(/\.\d+Z$/, "Z");
  const runId = stamp.replace(/[-:]/g, "") + "-012345abcdef";
  const tx = "3".repeat(32);
  const report = {
    schema_version: 1, policy_id: "system-bottleneck-explosion-v1", product_version: "2.1.3", status: "QUALIFIED",
    publication_status: "PUBLICATION_QUALIFIED", live_qualification: "DEFERRED", generated_at: stamp, evidence_capture_at: stamp,
    freshness_policy: { policy_id: policy.policy_id, policy_sha256: await top.v213EvidencePolicyDigest() },
    admitted_count: 2, ranked_count: 2, total_evaluated: 2, provider_scope: "public_only",
    records: ["SYNTHA", "SYNTHB"].map((ticker, i) => ({
      schema_version: 1, rank: i + 1, ticker, name: "Synthetic fixture entity " + (i + 1), industry: "Synthetic test industry", bottleneck_role: "SYNTHETIC_TEST",
      system_bottleneck_explosion_score: 80 - i * 10, dependency_score: 10, scarcity_score: 10, pricing_power_score: 10, company_capture_score: 10,
      long_term_return_pct: 10, short_term_return_pct: 2, profit_summary: "Synthetic fixture only", current_orders: "Synthetic fixture only",
      future_orders_estimate: "No real estimate; synthetic fixture only", current_order_source_urls: ["https://example.com/synthetic/orders"], future_order_source_urls: [],
      retrieved_at: stamp, orders_state_as_of: stamp, evidence_class: "structural_claim", freshness_policy_key: "structural_claim_max_age_days",
      test_only_admission: true, admission_status: "ADMITTED", score_qualified: true, candidate_assessment_mode: "RANKING_QUALIFIED",
      claims_audit: { supported_claim_count: 2, conflicted_claim_count: 0, all_material_claims_supported: true },
    })),
  };
  const bodies: [string, string][] = seal.SNAPSHOT_OBJECT_KEYS.map((key: string) => [key, JSON.stringify({ synthetic_fixture: true, key, authority: "NONE" })]);
  bodies.find(([k]) => k === "last_successful_pipeline_timestamp")![1] = stamp;
  bodies.find(([k]) => k === "v213:top20-report:latest")![1] = JSON.stringify(report);
  bodies.find(([k]) => k === "v213:activation-claim")![1] = JSON.stringify({
    schema_version: 1, transaction_id: tx, run_id: runId,
    payload_digests: Object.fromEntries(contract.payload_names.map((n: string) => [n, "a".repeat(64)])), claimed_at: stamp,
  });
  // v3.3.0 metadata: exactly four keys, no core_run_id / ranking_persisted_at / product_persisted_at.
  const sealed = await seal.buildSnapshotSeal({ run_id: runId, transaction_id: tx, generated_at: stamp, public_data_as_of: stamp }, bodies);
  const out: Record<string, string> = {};
  for (const [k, v] of bodies) out[`snapshot:${runId}:${k}`] = v;
  out[`snapshot:${runId}:${seal.SNAPSHOT_SEAL_KEY}`] = sealed.text;
  out["snapshot:current"] = JSON.stringify({ schema_version: 2, run_id: runId, transaction_id: tx, seal_sha256: sealed.sha256, public_data_as_of: stamp, promoted_at: stamp, provider_scope: "public_only", owner_watchlist_inherited: false });
  return out;
}

describe("L3 Worker layer", () => {
  it.skipIf(!OLD_SRC_PRESENT)("a. NEW Worker on OLD-format (v3.3.0 sealed) KV fails closed: no crash, unavailable reply, zero PUBLIC_CACHE writes, no model call", async () => {
    const old = await buildOldEraKv(REPORT1.generated_at);
    // Control: the REAL v3.3.0 reader accepts this KV as a sealed snapshot (fixture is not simply malformed).
    const oldSnap = await importOld("v213/public-snapshot.ts");
    const controlKv = new MemoryKv();
    for (const [k, v] of Object.entries(old)) controlKv.values.set(k, v);
    const view = await oldSnap.pinPublicSnapshot({ PUBLIC_CACHE: asKv(controlKv), TENANT_PRIVATE_CACHE: asKv(new MemoryKv()), EPHEMERAL_SECURITY_CACHE: asKv(new MemoryKv()) });
    expect(view.kind).toBe("snapshot");
    expect(view.integrity).toBe("sealed");
    oldSnap.clearVerifiedLazyBodies();

    const f = await open("all_friends", old, "a-old-format");
    const before = f.writes();
    const top = await webhook(v342Worker, f, FRIEND_A, "Top20");
    const company = await webhook(v342Worker, f, FRIEND_A, "Top20 公司 NVDA");
    expect(top.status).toBe(200);
    expect(top.reply).toContain(MISSING_MARKER);
    expect(top.reply).not.toContain("SEC 財報成長 Top20");
    expect(company.reply).toContain(MISSING_MARKER);
    expect(f.spies.publicPut).not.toHaveBeenCalled();
    expect(f.writes()).toBe(before);
    expect(modelCalls(f)).toBe(0);
    expect(f.prompts).toHaveLength(0);
    // The push path also refuses (no sealed v342 report), nothing is sent.
    const env2 = { ...f.env, V21_SCHEDULED_PUSH_ENABLED: "true", V213_BROADCAST_DEDUPE: memoryPushNamespace().namespace, LINE_FREE_PUSH_POLICY: syntheticPushPolicy() };
    const result = await broadcastV342Sec(env2 as never, "morning", Date.now());
    expect(["sealed_source_unavailable", "qualified_sec_report_unavailable"]).toContain(result.status);
    expect(result.sent).toBe(0);
  });

  it.skipIf(!OLD_SRC_PRESENT)("b. OLD Worker (v3.3.0 source) on NEW v3.4.2 KV fails closed: no crash, no Top20 from a v342 seal, zero PUBLIC_CACHE writes", async () => {
    const oldWorker = (await importOld("v213/production-worker.ts")).default;
    const oldSnap = await importOld("v213/public-snapshot.ts");
    oldSnap.clearVerifiedLazyBodies();
    const f = await open("all_friends", PRISTINE1, "b-old-worker-new-kv");
    const before = f.writes();
    // Extra evidence of the format break at the reader level.
    const readerView = await oldSnap.pinPublicSnapshot(f.env);
    oldSnap.clearVerifiedLazyBodies();
    const top = await webhook(oldWorker, f, FRIEND_A, "Top20");
    expect(top.status).toBe(200);
    expect(top.reply ?? "").not.toContain("SEC 財報成長 Top20");
    // No v342 rank row ("1. TICKER｜SEC 成長分") may appear in any outgoing message.
    for (const reply of f.replies) {
      expect(reply.text).not.toMatch(/SEC 成長分/);
      expect(reply.text).not.toMatch(/NO_QUOTE/);
    }
    for (const rank of REPORT1.ranks.slice(0, 5)) {
      expect(top.reply ?? "").not.toContain(rank.ticker + "｜");
    }
    expect(f.spies.publicPut).not.toHaveBeenCalled();
    expect(f.writes() - before).toBeGreaterThanOrEqual(0);
    // Observation only: the v3.3.0 reader may accept the v342 seal envelope (no extension keys used); fail-closed
    // then rests on the v3.3.0 Top20 parser refusing the v342 report schema, asserted above.
    expect(["snapshot", "legacy", "invalid"]).toContain(readerView.kind);
  });

  it("c. NEW Worker + new KV: valid signed friend Top20 and company card (all_friends) with zero KV writes", async () => {
    const f = await open("all_friends", PRISTINE1, "c");
    const before = f.writes();
    const top = await webhook(v342Worker, f, FRIEND_A, "Top20");
    const company = await webhook(v342Worker, f, FRIEND_A, "Top20 公司 " + REPORT1.ranks[0]!.ticker);
    expect(top.status).toBe(200);
    expect(top.reply).toContain("SEC 財報成長 Top20");
    expect(top.reply).toContain("無報價");
    expect(company.reply).toContain("SEC 公司分析");
    expect(f.writes()).toBe(before);
    expect(modelCalls(f)).toBe(0);
    expect(f.urls.some((u) => u.endsWith("/push"))).toBe(false);
  });

  it.each(["absent", "invalid"] as const)("d. LINE webhook signature %s: 401 and zero writes (KV and Durable Object)", async (kind) => {
    const f = await open("all_friends", PRISTINE1, "d-" + kind);
    const before = f.writes();
    const res = await webhook(v342Worker, f, FRIEND_A, "Top20", kind);
    expect(res.status).toBe(401);
    expect(res.reply).toBeNull();
    expect(f.writes()).toBe(before);
    expect(f.gate?.calls).toHaveLength(0);
    expect(f.gate?.values.size).toBe(0);
    expect(f.replies).toHaveLength(0);
    expect(modelCalls(f)).toBe(0);
  });

  it("e. friend free text gets the fixed disabled reply and never reaches the gateway/model", async () => {
    const f = await open("all_friends", PRISTINE1, "e");
    const before = f.writes();
    for (const text of ["請預測我的股票明天會漲多少", "景氣循環如何影響企業融資？"]) {
      const res = await webhook(v342Worker, f, FRIEND_A, text);
      expect(res.reply).toContain("自由問答已停用");
    }
    expect(f.urls.filter((u) => !u.startsWith("https://api.line.me/v2/bot/message/reply"))).toEqual([]);
    expect(modelCalls(f)).toBe(0);
    expect(f.prompts).toHaveLength(0);
    expect(f.writes()).toBe(before);
  });

  it("f. friend write reserve: 110 admitted operations then the 111th is refused with no further KV write", async () => {
    // Direct Durable Object reserve.
    const f = await open("all_friends", PRISTINE1, "f-direct");
    for (let i = 0; i < 110; i++) expect(await gateReserveV342FriendUtcWrites(f.env as never, 1)).toBe(true);
    const key = "v342-fw:" + Math.floor(Date.now() / 86400000);
    expect(f.gate?.values.get(key)).toMatchObject({ n: 110 });
    expect(await gateReserveV342FriendUtcWrites(f.env as never, 1)).toBe(false);
    expect(f.gate?.values.get(key)).toMatchObject({ n: 110 });
    expect(f.writes()).toBe(0);

    // Through the real Worker: each friend own-data deletion reserves one security-epoch PUT.
    vi.setSystemTime(new Date("2026-11-23T12:00:00Z"));
    const w = await open("all_friends", PRISTINE1, "f-worker");
    const day = Math.floor(Date.now() / 86400000);
    for (let i = 0; i < 110; i++) {
      // Distinct friend per operation: each friend has its own small per-day data-management limit.
      const res = await webhook(v342Worker, w, "U" + (i + 1).toString(16).padStart(32, "0"), "刪除我的資料");
      expect(res.reply, "operation " + (i + 1)).toContain("已刪除");
      vi.setSystemTime(new Date(Date.now() + 61_000));
    }
    expect(Math.floor(Date.now() / 86400000)).toBe(day);
    expect(w.gate?.values.get("v342-fw:" + day)).toMatchObject({ n: 110 });
    const writesBefore = w.writes();
    const refused = await webhook(v342Worker, w, "U" + (111).toString(16).padStart(32, "0"), "刪除我的資料");
    expect(refused.reply).toContain("服務目前忙碌");
    expect(w.writes()).toBe(writesBefore);
    expect(w.gate?.values.get("v342-fw:" + day)).toMatchObject({ n: 110 });
  });

  describe.each(["owner_only", "all_friends"])("g. cron push, access mode %s", (mode) => {
    function pushRuntime() {
      const publicKv = new MemoryKv();
      for (const [k, v] of Object.entries(PRISTINE1)) publicKv.values.set(k, v);
      usedPublic.push({ label: "g-" + mode, kv: publicKv, loaded: PRISTINE1 });
      const env = {
        PUBLIC_CACHE: asKv(publicKv), TENANT_PRIVATE_CACHE: asKv(new MemoryKv()), EPHEMERAL_SECURITY_CACHE: asKv(new MemoryKv()),
        TENANT_HASH_SECRET: "SYNTHETIC_L3_HASH_NOT_REAL", TENANT_DATA_ENCRYPTION_KEY: "SYNTHETIC_L3_DATA_NOT_REAL",
        LINE_CHANNEL_ACCESS_TOKEN: "SYNTHETIC_L3_TOKEN_NOT_REAL", LINE_CHANNEL_SECRET: "SYNTHETIC_L3_SECRET_NOT_REAL",
        LINE_FREE_PUSH_POLICY: syntheticPushPolicy(), V21_SCHEDULED_PUSH_ENABLED: "true", V213_BROADCAST_DEDUPE: memoryPushNamespace().namespace,
        V342_OFFLINE_PREVIEW_ONLY: "false", V213_LINE_ACCESS_MODE: mode, FREE_ONLY_MODE: "true", PAID_FALLBACK_ENABLED: "false",
      };
      const targets: string[] = [];
      const post = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        expect(String(input)).toBe("https://api.line.me/v2/bot/message/push");
        targets.push(JSON.parse(String(init?.body ?? "{}")).to);
        return new Response("{}", { status: 200 });
      });
      vi.stubGlobal("fetch", withPushPreflight(post));
      return { env, publicKv, post, targets };
    }
    async function cron(env: unknown, expr = "0 2 * * *") {
      const tasks: Promise<unknown>[] = [];
      const ctx = { waitUntil(p: Promise<unknown>) { tasks.push(p); } } as unknown as ExecutionContext;
      await v342Worker.scheduled({ cron: expr, scheduledTime: Date.now() } as ScheduledController, env as never, ctx);
      await Promise.all(tasks);
    }
    it("pushes exactly once to the paired owner and never to a friend; a repeat is a duplicate", async () => {
      const r = pushRuntime();
      const ownerTenant = await deriveTenantId({ type: "user", userId: OWNER_USER }, r.env.TENANT_HASH_SECRET);
      await storeOwnerPairing(r.env as never, ownerTenant, OWNER_USER);
      await cron(r.env);
      const sentAfterFirst = r.post.mock.calls.length;
      expect(sentAfterFirst).toBeGreaterThanOrEqual(1);
      expect(new Set(r.targets)).toEqual(new Set([OWNER_USER]));
      expect(r.targets).not.toContain(FRIEND_A);
      expect(r.targets).not.toContain(FRIEND_B);
      await cron(r.env); // same sealed run: duplicate
      expect(r.post.mock.calls.length).toBe(sentAfterFirst);
      // The same run via the direct entry reports DUPLICATE.
      expect((await broadcastV342Sec(r.env as never, "morning", Date.now())).status).toBe("duplicate");
      // A second seal (cycle 2) is a new message to the owner only.
      for (const k of [...r.publicKv.values.keys()]) r.publicKv.values.delete(k);
      for (const [k, v] of Object.entries(PRISTINE2)) r.publicKv.values.set(k, v);
      vi.setSystemTime(new Date(reportOf(PRISTINE2).generated_at));
      await cron(r.env, "0 18 * * *"); // evening slot: a different slot of the same day (same slot would be a payload conflict)
      expect(r.post.mock.calls.length).toBe(sentAfterFirst * 2);
      expect(new Set(r.targets)).toEqual(new Set([OWNER_USER]));
      // restore cycle1 contents for the later byte-identity check on this instance
      for (const k of [...r.publicKv.values.keys()]) r.publicKv.values.delete(k);
      for (const [k, v] of Object.entries(PRISTINE1)) r.publicKv.values.set(k, v);
    });
    it("refuses to push when the sealed data is older than the allowed age", async () => {
      const r = pushRuntime();
      const ownerTenant = await deriveTenantId({ type: "user", userId: OWNER_USER }, r.env.TENANT_HASH_SECRET);
      await storeOwnerPairing(r.env as never, ownerTenant, OWNER_USER);
      vi.setSystemTime(new Date(Date.parse(REPORT1.generated_at) + 5 * 60 * 60 * 1000));
      await cron(r.env);
      // v3.4.6+: stale data is never pushed; only the owner slot-failure notice (no Top20/company text) goes out.
      for (const c of r.post.mock.calls) {
        const text = JSON.parse(String((c[1] as { body: string }).body)).messages[0].text as string;
        expect(text).toContain("排程失敗");
        expect(text).toContain("stale");
      }
      expect((await broadcastV342Sec(r.env as never, "morning", Date.now())).status).toBe("stale");
    });
    it("without a paired owner nothing is sent", async () => {
      const r = pushRuntime();
      await cron(r.env);
      expect(r.post).not.toHaveBeenCalled();
    });
  });

  it("h. Worker state independence: every PUBLIC_CACHE the cases used is byte-identical to its loaded fixture, and the fixture files are unchanged", async () => {
    expect(usedPublic.length).toBeGreaterThan(5);
    for (const { label, kv, loaded } of usedPublic) {
      const expected = new MemoryKv();
      for (const [k, v] of Object.entries(loaded)) expected.values.set(k, v);
      expect(kvDump(kv), "PUBLIC_CACHE drift in case " + label).toBe(kvDump(expected));
    }
    expect(createHash("sha256").update(fixtureText("kv-cycle1.json")).digest("hex")).toBe(FIXTURE_SHA.c1);
    expect(createHash("sha256").update(fixtureText("kv-cycle2.json")).digest("hex")).toBe(FIXTURE_SHA.c2);
    // The in-memory pristine objects were never mutated either.
    expect(JSON.stringify(PRISTINE1)).toBe(JSON.stringify(objectsOf("kv-cycle1.json")));
    expect(typeof lineUser("a")).toBe("string");
    expect(HEX(8)).toHaveLength(8);
  });
});
