// L3 Worker layer (run offline by tests/golive/run_l3.py as `vitest run test/golive`).
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { V342_NO_FREE_FORM_REPLY } from "../../src/v213/v342-sec-growth";
import { renderCheckV346, scheduledV342Sec } from "../../src/v213/v342-line";
import * as prod from "../../src/v213/v342-production-worker";
import { FRIEND, NOW, OWNER, lineWorld, viewModels } from "../test-harness";

const worker = prod.default, CTX = { waitUntil() {}, passThroughOnException() {} } as unknown as ExecutionContext, VERSION = "0123abcd-0123-4abc-8def-0123456789ab", CHALLENGE = "f".repeat(32);
let network: ReturnType<typeof vi.spyOn>;
beforeEach(() => { vi.useFakeTimers({ toFake: ["Date"] }); vi.setSystemTime(NOW); network = vi.spyOn(globalThis, "fetch").mockRejectedValue(new Error("NETWORK_FORBIDDEN_IN_L3")); });
afterEach(() => { vi.restoreAllMocks(); vi.useRealTimers(); });
const json = async (path: string, env: unknown) => (await worker.fetch(new Request("https://worker.test" + path), env as never, CTX)).json() as Promise<Record<string, unknown>>;

describe("L3 Worker layer", () => {
  it("/v213/readiness answers the challenge with the serving version and refuses malformed probes without writes", async () => {
    const w = await lineWorld({}, { CF_VERSION_METADATA: { id: VERSION } }), ok = await worker.fetch(new Request(`https://worker.test/v213/readiness?challenge=${CHALLENGE}&expected_version=${VERSION}`), w.env as never, CTX);
    expect(ok.status).toBe(200); expect(await ok.json()).toMatchObject({ ready: true, worker_version: VERSION, challenge: CHALLENGE, compatibility: "PASS", no_write: true, line_access_mode: "all_friends" });
    for (const q of ["challenge=xyz", `challenge=${CHALLENGE}&extra=1`, `challenge=${CHALLENGE}&expected_version=${VERSION.replace("0123abcd", "99999999")}`]) expect((await worker.fetch(new Request(`https://worker.test/v213/readiness?${q}`), w.env as never, CTX)).status).toBe(409);
    expect(w.writes()).toBe(0);
  });
  it("/health declares v6.0.1, push off and fail-closed global live opt-in; sweden reads coverage first without full-parsing option shards", async () => {
    const w = await lineWorld(), { V342_GLOBAL_LIVE_ENABLED: _ignored, ...unsetEnv } = w.env as Record<string, unknown>;
    expect(await json("/health", unsetEnv)).toMatchObject({ ok: true, product_version: "6.0.1", scheduled_push_enabled: false, broadcast_enabled: false, global_live_enabled: false, global_live_lookup: "DISABLED", lazy_key_taifex_eod: true, free_form_qa_enabled: false, ai_required: false, line_access_mode: "all_friends", friend_queue_configured: true, sweden: "PAUSED" });
    expect(await json("/health", { ...w.env, V342_GLOBAL_LIVE_ENABLED: "true" })).toMatchObject({ global_live_enabled: true, global_live_lookup: "EDGE_CACHED_PUBLIC_DELAYED", lazy_key_taifex_eod: true });
    const covDoc = { schema: "v213-options-coverage-v2", generated_at: new Date(NOW).toISOString(), observed: [{ provider_id: "nasdaq_nordic_option_chain", jurisdiction: "SE", venue: "NASDAQ_STOCKHOLM_OPTIONS", instrument_kind: "equity_option", quote_basis: "delayed", publication_scope: "public_line_quote", cycle_count: 1, ticker_key_count: 1, quote_as_of_max: new Date(NOW).toISOString() }] };
    const wCov = await lineWorld({ "v213:options-coverage:v1": covDoc }), pubSpy = vi.spyOn(wCov.pub, "get");
    expect(await json("/health", wCov.env)).toMatchObject({ sweden: "OPTIONS_SEALED_READY" }); expect(pubSpy.mock.calls.filter(([k]) => String(k).includes("options:v2"))).toEqual([]);
    const wShard = await lineWorld({ "v213:options:v2": { schema: "v213-options-v2", generated_at: new Date(NOW).toISOString(), options: { "SIVE.ST": {} } } });
    expect(await json("/health", wShard.env)).toMatchObject({ sweden: "OPTIONS_SEALED_READY" }); expect(network).not.toHaveBeenCalled();
  });
  it("renderCheckV346 renders every menu route with no network and no KV write", async () => {
    const w = await lineWorld(await viewModels()), r = await renderCheckV346(w.env as never);
    expect(r).toMatchObject({ ok: true, failed: [], line_calls: 0 }); expect(r.routes).toBeGreaterThan(5); expect(network).not.toHaveBeenCalled(); expect(w.writes()).toBe(0);
  });
  it("exports the three Durable Object classes the wrangler config binds; the retired relay answers 410", async () => {
    for (const k of ["V213BroadcastDedupe", "V213FriendQaGate", "V213FreeRelayRoute"] as const) expect(typeof prod[k]).toBe("function");
    expect((await new prod.V213FreeRelayRoute().fetch()).status).toBe(410);
    expect((await worker.fetch(new Request("https://worker.test/v213/admin/free-relay-x"), {} as never, CTX)).status).toBe(410);
  });
  it.each(["0 2 * * *", "0 10 * * *", "0 18 * * *", "40 * * * *"])("cron %s with push disabled: status disabled, sent 0, no push, no KV read or write", async cron => {
    const w = await lineWorld(), tasks: Promise<unknown>[] = [], reads = vi.spyOn(w.pub, "get");
    expect(await scheduledV342Sec(w.env as never, cron, NOW)).toEqual({ status: "disabled", sent: 0 });
    await worker.scheduled({ cron, scheduledTime: NOW } as ScheduledController, w.env as never, { waitUntil: (p: Promise<unknown>) => tasks.push(p) } as unknown as ExecutionContext); await Promise.all(tasks);
    expect(network).not.toHaveBeenCalled(); expect(reads).not.toHaveBeenCalled(); expect(w.writes()).toBe(0); expect([...w.dedupe.objects.keys()]).toEqual([]);
  });
});

describe("L3 webhook", () => {
  it("signed friend Top20 and company card reply from the seal with zero KV writes", async () => {
    const w = await lineWorld(await viewModels()), top = await w.post(worker, FRIEND, "Top20 文字"), card = await w.post(worker, FRIEND, "Top20 公司 MU");
    expect(top.status).toBe(200); expect(top.text).toContain("SEC 財報成長 Top20"); expect(card.messages?.[0]?.type).toBe("flex"); expect(card.text).toContain("MU");
    expect(w.writes()).toBe(0); expect(network).not.toHaveBeenCalled();
  });
  it.each(["absent", "invalid"] as const)("signature %s: 401, no reply, no KV or Durable Object write", async sig => {
    const w = await lineWorld(), res = await w.post(worker, FRIEND, "Top20", sig);
    expect(res.status).toBe(401); expect(res.messages).toBeNull(); expect(w.writes()).toBe(0); expect(w.gate.objects.size).toBe(0);
  });
  it("friend free text gets the fixed disabled reply; owner-only commands are refused to friends", async () => {
    const w = await lineWorld();
    for (const q of ["請預測我的股票明天會漲多少", "景氣循環如何影響企業融資？"]) expect((await w.post(worker, FRIEND, q)).text).toContain(V342_NO_FREE_FORM_REPLY.slice(0, 20));
    expect((await w.post(worker, FRIEND, "取消配對")).text).toContain("此功能僅限服務擁有者使用"); expect(w.writes()).toBe(0); expect(network).not.toHaveBeenCalled();
  });
  it("owner_only mode ignores an unpaired user; friend data deletion is budgeted through the gate", async () => {
    const solo = await lineWorld({}, { V213_LINE_ACCESS_MODE: "owner_only" }); expect((await solo.post(worker, OWNER, "Top20")).messages).toBeNull(); expect(solo.replies).toHaveLength(0);
    const w = await lineWorld(), del = await w.post(worker, FRIEND, "刪除我的資料"); expect(del.text).toContain("已刪除");
    expect([...[...w.gate.objects.values()][0]!.data.keys()].some(k => k.startsWith("v342-fw:"))).toBe(true);
  });
});
