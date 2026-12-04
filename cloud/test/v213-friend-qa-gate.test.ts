/// <reference types="node" />
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import policy from "../../config/v213-compact-qa-v1.json";
import * as fg from "../src/v213/friend-qa-gate";
import { memoryFriendGate } from "./line-all-friends-fixture";

const [TX, TY, TZ] = ["X", "Y", "Z"].map(k => `SYNTHETIC_TENANT_${k}_`.padEnd(43, k.toLowerCase())) as [string, string, string];
const START = new Date("2026-10-12T04:00:30+08:00"), OK = { ok: true }, GR = { status: "granted" }, busy = (reason: string) => ({ status: "busy", reason });
const setup = (env: Record<string, string> = {}) => { const gate = memoryFriendGate(); return { gate, env: { V213_FRIEND_QA_GATE: gate.namespace, ...env } as fg.FriendQaGateEnv }; };
const lane = (g: ReturnType<typeof memoryFriendGate>) => Object.values(((g.values.get("lane") as { leases?: Record<string, unknown> } | undefined)?.leases ?? {}));
const acq = (e: fg.FriendQaGateEnv, t: string, o = false, att = fg.newAttemptId()) => fg.gateAcquire(e, t, att, o), adm = fg.gateAdmit, rel = fg.gateRelease, atTime = (s: string | number) => vi.setSystemTime(new Date(s));
beforeEach(() => { vi.useFakeTimers({ toFake: ["Date"] }); vi.setSystemTime(START); });
afterEach(() => { vi.useRealTimers(); });
describe("limits and the model-call timing clamp", () => {
  it("keeps acquire wait + compact timeout + margin inside the absolute budget, whatever the env says", () => {
    expect([fg.COMPACT_TIMEOUT_MS, fg.COMPACT_ABSOLUTE_BUDGET_MS]).toEqual([policy.timeout_ms, policy.absolute_budget_ms]);
    expect(fg.MAX_ACQUIRE_WAIT_MS + fg.COMPACT_TIMEOUT_MS + fg.ACQUIRE_MARGIN_MS).toBeLessThanOrEqual(fg.COMPACT_ABSOLUTE_BUDGET_MS); expect(fg.DEFAULT_ACQUIRE_WAIT_MS).toBeLessThanOrEqual(fg.MAX_ACQUIRE_WAIT_MS);
    for (const v of ["999999", "28000", "6001", "Infinity"]) expect(fg.friendQaLimits({ V213_FRIEND_QA_ACQUIRE_WAIT_MS: v }).acquireWaitMs + fg.COMPACT_TIMEOUT_MS + fg.ACQUIRE_MARGIN_MS).toBeLessThanOrEqual(fg.COMPACT_ABSOLUTE_BUDGET_MS);
    expect(fg.friendQaLimits({ V213_FRIEND_QA_ACQUIRE_WAIT_MS: "-5" }).acquireWaitMs).toBe(0); expect(fg.clampFriendQaLimits({ acquireWaitMs: 1e9, leaseMs: 1, globalInFlight: 99, queueMax: 99 })).toMatchObject({ acquireWaitMs: fg.MAX_ACQUIRE_WAIT_MS, leaseMs: fg.COMPACT_ABSOLUTE_BUDGET_MS + 2000, globalInFlight: 4, queueMax: 8 });
  });
  it("defaults to the gateway's one generation, a lease longer than the budget, and 150 job writes", () => {
    expect(fg.friendQaLimits({})).toEqual({ globalInFlight: 1, queueMax: 2, acquireWaitMs: fg.DEFAULT_ACQUIRE_WAIT_MS, leaseMs: fg.DEFAULT_LEASE_MS, jobWritesPerDay: fg.DEFAULT_JOB_WRITES_PER_DAY });
    expect(fg.DEFAULT_LEASE_MS).toBeGreaterThan(fg.COMPACT_ABSOLUTE_BUDGET_MS); expect(fg.DEFAULT_JOB_WRITES_PER_DAY).toBe(150);
    for (const [v, e] of [["0", 1], ["3", 3], ["9", 4], ["abc", 1], ["", 1]] as const) expect(fg.friendQaLimits({ V213_FRIEND_QA_GLOBAL_INFLIGHT: v }).globalInFlight).toBe(e);
    expect([fg.friendQaLimits({ V213_FRIEND_QA_QUEUE_MAX: "99" }).queueMax, fg.friendQaLimits({ V213_FRIEND_JOB_WRITES_PER_DAY: "abc" }).jobWritesPerDay]).toEqual([8, 150]);
  });
  it("puts the day boundary at 00:00 +08:00 with no time-zone library", () => { const before = Date.parse("2026-10-12T23:59:59.999+08:00"); expect(fg.taipeiDayBucket(Date.parse("2026-10-13T00:00:00.000+08:00"))).toBe(fg.taipeiDayBucket(before) + 1); expect(fg.taipeiDayBucket(Date.parse("2026-10-12T00:00:00.000+08:00"))).toBe(fg.taipeiDayBucket(before)); expect(fg.taipeiDayBucket(Date.parse("2026-10-12T00:00:00Z"))).toBe(fg.taipeiDayBucket(Date.parse("2026-10-12T15:59:00Z"))); });
});
describe("admit: dedupe and public-read caps", () => {
  it("dedupes an event for 24 hours and then forgets it", async () => { const { env } = setup(); expect(await adm(env, TX, "event-1", "public")).toEqual(OK); expect(await adm(env, TX, "event-1", "public")).toEqual({ ok: false, reason: "duplicate" }); expect(await adm(env, TY, "event-1", "public")).toEqual({ ok: false, reason: "duplicate" }); atTime(START.getTime() + 24 * 3_600_000 + 1000); expect(await adm(env, TX, "event-1", "public")).toEqual(OK); });
  it("does not count a duplicate or a follow against the read caps", async () => { const { env } = setup(); for (let i = 0; i < fg.FRIEND_PUBLIC_PER_MINUTE + 5; i++) { expect((await adm(env, TX, "same-event", "public")).ok).toBe(i === 0); expect(await adm(env, TX, `follow-${i}`, "follow")).toEqual(OK); } expect(await adm(env, TX, "next", "public")).toEqual(OK); });
  it("allows 20 reads a minute and 400 a Taipei day per friend, independently per friend", async () => {
    const { env } = setup(), minutes = fg.FRIEND_PUBLIC_PER_DAY / fg.FRIEND_PUBLIC_PER_MINUTE;
    for (let i = 0; i < fg.FRIEND_PUBLIC_PER_MINUTE; i++) expect(await adm(env, TX, `m-${i}`, "public")).toEqual(OK);
    expect(await adm(env, TX, "m-over", "public")).toEqual({ ok: false, reason: "rate" }); expect(await adm(env, TY, "y-1", "public")).toEqual(OK);
    for (let m = 1; m < minutes; m++) { atTime(START.getTime() + m * 60_000); for (let i = 0; i < fg.FRIEND_PUBLIC_PER_MINUTE; i++) expect(await adm(env, TX, `d-${m}-${i}`, "public")).toEqual(OK); }
    atTime(START.getTime() + minutes * 60_000); expect(await adm(env, TX, "day-over", "public")).toEqual({ ok: false, reason: "rate" }); atTime("2026-10-13T00:00:05+08:00"); expect(await adm(env, TX, "next-day", "public")).toEqual(OK);
  });
  it("caps the KV-writing data commands per friend per Taipei day", async () => {
    const { env } = setup(); for (let i = 0; i < fg.FRIEND_KV_WRITE_ACTIONS_PER_DAY; i++) expect(await adm(env, TX, `kv-${i}`, "kv_write")).toEqual(OK);
    expect(await adm(env, TX, "kv-over", "kv_write")).toEqual({ ok: false, reason: "rate_kv" }); expect(await adm(env, TY, "kv-y", "kv_write")).toEqual(OK);
    atTime("2026-10-12T23:59:59+08:00"); expect(await adm(env, TX, "kv-late", "kv_write")).toEqual({ ok: false, reason: "rate_kv" }); atTime("2026-10-13T00:00:01+08:00"); expect(await adm(env, TX, "kv-tomorrow", "kv_write")).toEqual(OK);
  });
});
describe("acquire: the shared model lane", () => {
  it("grants one slot, makes the same friend wait, and gives up after the bounded wait", async () => { const { env, gate } = setup({ V213_FRIEND_QA_ACQUIRE_WAIT_MS: "30" }), first = fg.newAttemptId(); expect(await acq(env, TX, false, first)).toEqual(GR); expect(lane(gate)).toHaveLength(1); expect(await acq(env, TY)).toEqual(busy("wait_timeout")); expect(lane(gate)).toHaveLength(1); await rel(env, first); await rel(env, first); expect(lane(gate)).toHaveLength(0); expect(await acq(env, TY)).toEqual(GR); });
  it("answers busy at once when the waiting room is full or disabled", async () => {
    const { env } = setup({ V213_FRIEND_QA_QUEUE_MAX: "0", V213_FRIEND_QA_ACQUIRE_WAIT_MS: "5000" }), started = performance.now(); expect(await acq(env, TX)).toEqual(GR); expect(await acq(env, TY)).toEqual(busy("queue_full")); expect(performance.now() - started).toBeLessThan(1000);
    const noWait = setup({ V213_FRIEND_QA_ACQUIRE_WAIT_MS: "0" }); expect(await acq(noWait.env, TX)).toEqual(GR); expect(await acq(noWait.env, TY)).toEqual(busy("queue_full"));
  });
  it("serves waiting friends first-come-first-served as slots free, and lets only QUEUE_MAX wait", async () => {
    const { env, gate } = setup({ V213_FRIEND_QA_QUEUE_MAX: "2", V213_FRIEND_QA_ACQUIRE_WAIT_MS: "4000" }), [a, b, c] = [fg.newAttemptId(), fg.newAttemptId(), fg.newAttemptId()], order: string[] = [];
    expect(await acq(env, TX, false, a)).toEqual(GR);
    const wait = (t: string, att: string, tag: string, n: number) => ({ p: acq(env, t, false, att).then(r => { order.push(`${tag}:${r.status}`); return r; }), ready: vi.waitFor(() => expect(gate.calls.filter(x => x.action === "acquire")).toHaveLength(n)).then(() => new Promise(r => setTimeout(r, 20))) });
    const s2 = wait(TY, b, "B", 2); await s2.ready; const s3 = wait(TZ, c, "C", 3); await s3.ready; expect(await acq(env, `${TX}-4`)).toEqual(busy("queue_full"));
    await rel(env, a); expect(await s2.p).toEqual(GR); expect(order).toEqual(["B:granted"]); await rel(env, b); expect(await s3.p).toEqual(GR); expect(order).toEqual(["B:granted", "C:granted"]); await rel(env, c); expect(lane(gate)).toHaveLength(0);
  });
  it("registers a waiting place atomically: concurrent requests never exceed QUEUE_MAX or give one friend two places", async () => {
    const reason = (r: Awaited<ReturnType<typeof fg.gateAcquire>>) => r.status === "busy" ? r.reason : r.status, s1 = setup({ V213_FRIEND_QA_QUEUE_MAX: "1", V213_FRIEND_QA_ACQUIRE_WAIT_MS: "120" }), s2 = setup({ V213_FRIEND_QA_QUEUE_MAX: "4", V213_FRIEND_QA_ACQUIRE_WAIT_MS: "120" });
    expect(await acq(s1.env, TX)).toEqual(GR); expect((await Promise.all([acq(s1.env, TY), acq(s1.env, TZ)])).map(reason).sort()).toEqual(["queue_full", "wait_timeout"]);
    expect(await acq(s2.env, TX)).toEqual(GR); expect((await Promise.all([acq(s2.env, TY), acq(s2.env, TY)])).map(reason).sort()).toEqual(["tenant_busy", "wait_timeout"]);
  });
  it("frees a timed-out waiting place for the next friend", async () => { const { env } = setup({ V213_FRIEND_QA_QUEUE_MAX: "1", V213_FRIEND_QA_ACQUIRE_WAIT_MS: "30" }); expect(await acq(env, TX)).toEqual(GR); expect(await acq(env, TY)).toEqual(busy("wait_timeout")); expect(await acq(env, TZ)).toEqual(busy("wait_timeout")); });
  it("allows one in flight and one waiting per friend, never a third", async () => { const { env, gate } = setup({ V213_FRIEND_QA_GLOBAL_INFLIGHT: "2", V213_FRIEND_QA_ACQUIRE_WAIT_MS: "4000" }), first = fg.newAttemptId(); expect(await acq(env, TX, false, first)).toEqual(GR); const second = acq(env, TX); await vi.waitFor(() => expect(gate.calls.filter(c => c.action === "acquire")).toHaveLength(2)); await new Promise(r => setTimeout(r, 20)); expect(await acq(env, TX)).toEqual(busy("tenant_busy")); expect(await acq(env, TY)).toEqual(GR); await rel(env, first); expect(await second).toEqual(GR); });
  it("does not charge the 3/min and 30/day counts for a wait that timed out", async () => { const { env } = setup({ V213_FRIEND_QA_QUEUE_MAX: "1", V213_FRIEND_QA_ACQUIRE_WAIT_MS: "30" }), holder = fg.newAttemptId(); expect(await acq(env, TX, false, holder)).toEqual(GR); for (let i = 0; i < fg.FRIEND_MODEL_PER_MINUTE + 1; i++) expect(await acq(env, TY)).toEqual(busy("wait_timeout")); await rel(env, holder); for (let i = 0; i < fg.FRIEND_MODEL_PER_MINUTE; i++) { const att = fg.newAttemptId(); expect(await acq(env, TY, false, att)).toEqual(GR); await rel(env, att); } expect(await acq(env, TY)).toEqual(busy("tenant_rate_minute")); });
  it("limits each friend to 3 model questions a minute and 30 a Taipei day", async () => {
    const { env } = setup(), cycle = async (t: string) => { const att = fg.newAttemptId(), r = await acq(env, t, false, att); if (r.status === "granted") await rel(env, att); return r; };
    for (let i = 0; i < fg.FRIEND_MODEL_PER_MINUTE; i++) expect(await cycle(TX)).toEqual(GR); expect(await cycle(TX)).toEqual(busy("tenant_rate_minute")); expect(await cycle(TY)).toEqual(GR);
    for (let m = 1; m < fg.FRIEND_MODEL_PER_DAY / fg.FRIEND_MODEL_PER_MINUTE; m++) { atTime(START.getTime() + m * 60_000); for (let i = 0; i < fg.FRIEND_MODEL_PER_MINUTE; i++) expect(await cycle(TX)).toEqual(GR); }
    atTime("2026-10-12T23:59:50+08:00"); expect(await cycle(TX)).toEqual(busy("tenant_rate_day")); atTime("2026-10-13T00:00:10+08:00"); expect(await cycle(TX)).toEqual(GR);
  });
  it("expires a lease that was never released, so a crashed Worker cannot leak a slot", async () => { const { env, gate } = setup({ V213_FRIEND_QA_ACQUIRE_WAIT_MS: "0" }); expect(await acq(env, TX)).toEqual(GR); expect(await acq(env, TY)).toEqual(busy("queue_full")); atTime(START.getTime() + fg.DEFAULT_LEASE_MS - 1000); expect(await acq(env, TY)).toEqual(busy("queue_full")); atTime(START.getTime() + fg.DEFAULT_LEASE_MS + 1000); expect(await acq(env, TY)).toEqual(GR); expect(lane(gate)).toHaveLength(1); });
  it("serves the owner at once while friends are saturated, and the owner still counts toward the cap", async () => { const { env, gate } = setup({ V213_FRIEND_QA_QUEUE_MAX: "0" }), friend = fg.newAttemptId(), owner = fg.newAttemptId(); expect(await acq(env, TX, false, friend)).toEqual(GR); expect(await acq(env, TY)).toEqual(busy("queue_full")); expect(await acq(env, TZ, true, owner)).toEqual(GR); expect(lane(gate)).toHaveLength(2); await rel(env, friend); expect(await acq(env, TY)).toEqual(busy("queue_full")); await rel(env, owner); expect(await acq(env, TY)).toEqual(GR); });
});
describe("job writes: the daily cap on parked friend jobs", () => {
  it("allows cap/2 parked jobs a Taipei day, then refuses until 00:00 +08:00", async () => { const { env } = setup({ V213_FRIEND_JOB_WRITES_PER_DAY: "5" }); expect(fg.FRIEND_JOB_WRITES_PER_JOB).toBe(2); expect([await fg.gateReserveJobWrites(env), await fg.gateReserveJobWrites(env), await fg.gateReserveJobWrites(env)]).toEqual([true, true, false]); atTime("2026-10-12T23:59:59+08:00"); expect(await fg.gateReserveJobWrites(env)).toBe(false); atTime("2026-10-13T00:00:01+08:00"); expect(await fg.gateReserveJobWrites(env)).toBe(true); });
  it("refuses everything when the cap is zero", async () => { expect(await fg.gateReserveJobWrites(setup({ V213_FRIEND_JOB_WRITES_PER_DAY: "0" }).env)).toBe(false); });
});
describe("storage hygiene and failure handling", () => {
  it("holds only hashes, counters, expiries and leases, and prunes what has expired", async () => {
    const { env, gate } = setup(), att = fg.newAttemptId(); await adm(env, TX, "raw-webhook-event-id", "public"); await adm(env, TX, undefined, "kv_write"); await acq(env, TX, false, att); await rel(env, att); await fg.gateReserveJobWrites(env);
    const dump = JSON.stringify([...gate.values]), hashX = await fg.gateTenantKey(TX); expect(dump).not.toContain(TX); expect(dump).not.toContain("raw-webhook-event-id"); expect(dump).toContain(hashX); expect([...gate.values.keys()].every(k => /^(ev|rm|rd|qm|qd|kd|jw|lane)(:|$)/.test(k))).toBe(true);
    atTime(START.getTime() + 4 * 86_400_000); await adm(env, TY, "later-event", "public"); const keys = [...gate.values.keys()]; expect(keys.some(k => k.includes(hashX))).toBe(false); expect(keys.filter(k => k.startsWith("ev:"))).toHaveLength(1); expect(keys.filter(k => k.startsWith("jw:"))).toHaveLength(0);
  });
  it("fails closed when unbound, throwing or answering garbage; release never throws", async () => { expect(fg.friendGateConfigured({})).toBe(false); for (const env of [{}, { V213_FRIEND_QA_GATE: memoryFriendGate({ failure: "throw" }).namespace }, { V213_FRIEND_QA_GATE: memoryFriendGate({ failure: "malformed" }).namespace }]) { expect(await adm(env, TX, "e", "public")).toEqual({ ok: false, reason: "unavailable" }); expect(await acq(env, TX)).toEqual(busy("unavailable")); expect(await fg.gateReserveJobWrites(env)).toBe(false); await expect(rel(env, fg.newAttemptId())).resolves.toBeUndefined(); } });
  it("treats a bound Durable Object that never answers as unavailable within a bound", async () => { const env = { V213_FRIEND_QA_GATE: memoryFriendGate({ failure: "hang" }).namespace, V213_FRIEND_QA_ACQUIRE_WAIT_MS: "0" }, t0 = performance.now(); const res = await Promise.all([adm(env, TX, "e", "public"), acq(env, TX), acq(env, TX, true), fg.gateReserveJobWrites(env), rel(env, fg.newAttemptId())]); expect(res.slice(0, 4)).toEqual([{ ok: false, reason: "unavailable" }, busy("unavailable"), busy("unavailable"), false]); expect(performance.now() - t0).toBeLessThan(fg.GATE_CALL_TIMEOUT_MS + 1500); }, 10_000);
  it("rejects malformed requests without touching storage", async () => {
    const { gate } = setup(), stub = gate.namespace.get(gate.namespace.idFromName("x")), post = (b: unknown) => stub.fetch("https://friend-qa-gate.internal/action", { method: "POST", body: typeof b === "string" ? b : JSON.stringify(b) });
    for (const b of ["not json", { action: "nope" }, { action: "admit", th: "short", kind: "public" }, { action: "admit", th: "a".repeat(43), kind: "weird" }, { action: "acquire", th: "a".repeat(43), att: "a".repeat(32), owner: "yes" }, { action: "job_writes", n: 99, cap: 1 }]) expect((await post(b)).status).toBe(400);
    expect((await stub.fetch("https://friend-qa-gate.internal/action", { method: "GET" })).status).toBe(405); expect(gate.values.size).toBe(0);
  });
});
