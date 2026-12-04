/** Friend admission gate Durable Object & client (V213_LINE_ACCESS_MODE=all_friends). */
import policy from "../../../config/v213-compact-qa-v1.json";
import { hashOpaqueId } from "../security";
import { clampNum, inInt, isRecord, jsonResponse } from "./shared-kit";

export interface FriendQaGateEnv { V213_FRIEND_QA_GATE?: DurableObjectNamespace; V213_FRIEND_QA_GLOBAL_INFLIGHT?: string; V213_FRIEND_QA_QUEUE_MAX?: string; V213_FRIEND_QA_ACQUIRE_WAIT_MS?: string; V213_FRIEND_JOB_WRITES_PER_DAY?: string }
export const FRIEND_PUBLIC_PER_MINUTE = 20, FRIEND_PUBLIC_PER_DAY = 400, FRIEND_MODEL_PER_MINUTE = 3, FRIEND_MODEL_PER_DAY = 30, FRIEND_KV_WRITE_ACTIONS_PER_DAY = 5, FRIEND_JOB_WRITES_PER_JOB = 2;
const MINUTE_MS = 60_000, DAY_MS = 86_400_000, TAIPEI_OFFSET_MS = 8 * 3_600_000, GATE_NAME = "friend-qa-gate-v1", OPAQUE_ID = /^[A-Za-z0-9_-]{8,64}$/;
export const COMPACT_TIMEOUT_MS: number = policy.timeout_ms, COMPACT_ABSOLUTE_BUDGET_MS: number = policy.absolute_budget_ms, ACQUIRE_MARGIN_MS = 2000;
export const MAX_ACQUIRE_WAIT_MS = COMPACT_ABSOLUTE_BUDGET_MS - COMPACT_TIMEOUT_MS - ACQUIRE_MARGIN_MS, DEFAULT_ACQUIRE_WAIT_MS = 5000, DEFAULT_LEASE_MS = COMPACT_ABSOLUTE_BUDGET_MS + 12_000;
export const DEFAULT_JOB_WRITES_PER_DAY = 150, V342_FRIEND_ADDITIONAL_UTC_WRITES_MAX = 110, GATE_CALL_TIMEOUT_MS = 2000, GATE_ACQUIRE_SLACK_MS = 1500;
export interface FriendQaLimits { globalInFlight: number; queueMax: number; acquireWaitMs: number; leaseMs: number; jobWritesPerDay: number }
const intIn = (v: unknown, fb: number, min: number, max: number) => { const n = typeof v === "string" || typeof v === "number" ? Number(v) : NaN; return Number.isFinite(n) ? clampNum(Math.trunc(n), min, max) : fb; };
export const clampFriendQaLimits = (raw: Partial<Record<keyof FriendQaLimits, unknown>>): FriendQaLimits => ({ globalInFlight: intIn(raw.globalInFlight, 1, 1, 4), queueMax: intIn(raw.queueMax, 2, 0, 8), acquireWaitMs: intIn(raw.acquireWaitMs, DEFAULT_ACQUIRE_WAIT_MS, 0, MAX_ACQUIRE_WAIT_MS), leaseMs: intIn(raw.leaseMs, DEFAULT_LEASE_MS, COMPACT_ABSOLUTE_BUDGET_MS + 2000, 120_000), jobWritesPerDay: intIn(raw.jobWritesPerDay, DEFAULT_JOB_WRITES_PER_DAY, 0, 1000) });
export const friendQaLimits = (env: FriendQaGateEnv): FriendQaLimits => clampFriendQaLimits({ globalInFlight: env.V213_FRIEND_QA_GLOBAL_INFLIGHT, queueMax: env.V213_FRIEND_QA_QUEUE_MAX, acquireWaitMs: env.V213_FRIEND_QA_ACQUIRE_WAIT_MS, jobWritesPerDay: env.V213_FRIEND_JOB_WRITES_PER_DAY });
export const taipeiDayBucket = (ms: number) => Math.floor((ms + TAIPEI_OFFSET_MS) / DAY_MS);
const dayExpiry = (day: number) => (day + 3) * DAY_MS - TAIPEI_OFFSET_MS;
export type FriendRequestKind = "follow" | "public" | "kv_write";
export type AdmitResult = { ok: true } | { ok: false; reason: "duplicate" | "rate" | "rate_kv" | "unavailable" };
export type AcquireBusyReason = "tenant_rate_minute" | "tenant_rate_day" | "tenant_busy" | "queue_full" | "wait_timeout" | "unavailable";
export type AcquireResult = { status: "granted" } | { status: "busy"; reason: AcquireBusyReason };
const gateStub = (env: FriendQaGateEnv) => env.V213_FRIEND_QA_GATE && typeof env.V213_FRIEND_QA_GATE.idFromName === "function" ? env.V213_FRIEND_QA_GATE.get(env.V213_FRIEND_QA_GATE.idFromName(GATE_NAME)) : null;
export const friendGateConfigured = (env: FriendQaGateEnv) => Boolean(env.V213_FRIEND_QA_GATE) && typeof env.V213_FRIEND_QA_GATE?.idFromName === "function";
export const gateTenantKey = (tenantId: string) => hashOpaqueId(`friend-qa-gate:v1:${tenantId}`), newAttemptId = () => crypto.randomUUID().replace(/-/g, "");
async function callGate(env: FriendQaGateEnv, body: Record<string, unknown>, timeoutMs = GATE_CALL_TIMEOUT_MS): Promise<Record<string, unknown> | null> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  const once = (async () => {
    try { const stub = gateStub(env); if (!stub) return null; const res = await stub.fetch("https://friend-qa-gate.internal/action", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) }); if (!res.ok) return null; const v = await res.json() as unknown; return isRecord(v) ? v : null; } catch { return null; }
  })();
  try { return await Promise.race([once, new Promise<null>(r => { timer = setTimeout(() => r(null), timeoutMs); })]); } finally { if (timer !== undefined) clearTimeout(timer); }
}
export async function gateAdmit(env: FriendQaGateEnv, tenantId: string, eventId: string | undefined, kind: FriendRequestKind): Promise<AdmitResult> {
  const r = await callGate(env, { action: "admit", th: await gateTenantKey(tenantId), kind, ...(eventId ? { ev: await hashOpaqueId(`friend-event:v1:${eventId}`) } : {}) });
  return r?.ok === true ? { ok: true } : r?.ok === false && ["duplicate", "rate", "rate_kv"].includes(String(r.reason)) ? { ok: false, reason: r.reason as "duplicate" | "rate" | "rate_kv" } : { ok: false, reason: "unavailable" };
}
export async function gateAcquire(env: FriendQaGateEnv, tenantId: string, attemptId: string, owner: boolean): Promise<AcquireResult> {
  const limits = friendQaLimits(env), r = await callGate(env, { action: "acquire", th: await gateTenantKey(tenantId), att: attemptId, owner, limits }, owner ? GATE_CALL_TIMEOUT_MS : limits.acquireWaitMs + GATE_ACQUIRE_SLACK_MS);
  return r?.status === "granted" ? { status: "granted" } : r?.status === "busy" && ["tenant_rate_minute", "tenant_rate_day", "tenant_busy", "queue_full", "wait_timeout"].includes(String(r.reason)) ? { status: "busy", reason: r.reason as AcquireBusyReason } : { status: "busy", reason: "unavailable" };
}
export const gateRelease = async (env: FriendQaGateEnv, attemptId: string) => { await callGate(env, { action: "release", att: attemptId, limits: friendQaLimits(env) }); };
export const gateReserveV342FriendUtcWrites = async (env: FriendQaGateEnv, count: number): Promise<boolean> => inInt(count, 1, V342_FRIEND_ADDITIONAL_UTC_WRITES_MAX) && (await callGate(env, { action: "v342_friend_utc_writes", n: count }))?.ok === true;
export const gateReserveJobWrites = async (env: FriendQaGateEnv): Promise<boolean> => (await callGate(env, { action: "job_writes", n: FRIEND_JOB_WRITES_PER_JOB, cap: friendQaLimits(env).jobWritesPerDay }))?.ok === true;
type Counter = { n: number; exp: number }; type Lease = { t: string; o: boolean; exp: number }; type Lane = { leases: Record<string, Lease> };
type Waiter = { t: string; att: string; limits: FriendQaLimits; done: boolean; timer?: ReturnType<typeof setTimeout>; resolve: (r: AcquireResult) => void };
const object = (v: unknown): Record<string, unknown> => (isRecord(v) ? v : {}), opaqueId = (v: unknown): string | null => (typeof v === "string" && OPAQUE_ID.test(v) ? v : null);
const bump = async (txn: DurableObjectTransaction, key: string, old: Counter | undefined, exp: number, inc = 1) => txn.put(key, { n: (old?.n ?? 0) + inc, exp } satisfies Counter);
const bumpQuota = async (txn: DurableObjectTransaction, kind: "rm" | "qm", th: string, now: number, qm?: Counter, qd?: Counter) => {
  const min = Math.floor(now / MINUTE_MS), day = taipeiDayBucket(now), dKind = kind === "rm" ? "rd" : "qd";
  await bump(txn, `${kind}:${th}:${min}`, qm ?? await txn.get<Counter>(`${kind}:${th}:${min}`), (min + 3) * MINUTE_MS);
  await bump(txn, `${dKind}:${th}:${day}`, qd ?? await txn.get<Counter>(`${dKind}:${th}:${day}`), dayExpiry(day));
};
export class V213FriendQaGate {
  private waiters: Waiter[] = []; private waking = false; private wakeAgain = false; private lastPrune = 0;
  constructor(private readonly state: DurableObjectState) {}
  async fetch(request: Request): Promise<Response> {
    if (request.method !== "POST") return jsonResponse({ error: "METHOD_NOT_ALLOWED" }, 405);
    let body: Record<string, unknown>; try { body = object(await request.json()); } catch { return jsonResponse({ error: "JSON_INVALID" }, 400); }
    const handlers: Record<string, (b: Record<string, unknown>) => Promise<Response>> = { admit: b => this.admit(b), acquire: b => this.acquire(b), release: b => this.release(b), job_writes: b => this.jobWrites(b), v342_friend_utc_writes: b => this.v342FriendUtcWrites(b) };
    const fn = typeof body.action === "string" ? handlers[body.action] : undefined; if (!fn) return jsonResponse({ error: "ACTION_INVALID" }, 400);
    try { return await fn(body); } catch { return jsonResponse({ error: "FRIEND_GATE_FAILED" }, 500); }
  }
  private async admit(body: Record<string, unknown>): Promise<Response> {
    const th = opaqueId(body.th), ev = body.ev === undefined ? undefined : opaqueId(body.ev), kind = body.kind;
    if (!th || ev === null || !["follow", "public", "kv_write"].includes(String(kind))) return jsonResponse({ error: "REQUEST_INVALID" }, 400);
    const now = Date.now(), min = Math.floor(now / MINUTE_MS), day = taipeiDayBucket(now);
    const result = await this.state.storage.transaction(async txn => {
      if (ev) { const seen = await txn.get<number>(`ev:${ev}`); if (typeof seen === "number" && seen > now) return { ok: false, reason: "duplicate" }; await txn.put(`ev:${ev}`, now + DAY_MS); }
      if (kind === "follow") return { ok: true };
      const [rm, rd] = [await txn.get<Counter>(`rm:${th}:${min}`), await txn.get<Counter>(`rd:${th}:${day}`)];
      if ((rm?.n ?? 0) >= FRIEND_PUBLIC_PER_MINUTE || (rd?.n ?? 0) >= FRIEND_PUBLIC_PER_DAY) return { ok: false, reason: "rate" };
      if (kind === "kv_write") { const kd = await txn.get<Counter>(`kd:${th}:${day}`); if ((kd?.n ?? 0) >= FRIEND_KV_WRITE_ACTIONS_PER_DAY) return { ok: false, reason: "rate_kv" }; await bump(txn, `kd:${th}:${day}`, kd, dayExpiry(day)); }
      await bumpQuota(txn, "rm", th, now, rm, rd); return { ok: true };
    });
    await this.maybePrune(now); return jsonResponse(result);
  }
  private async acquire(body: Record<string, unknown>): Promise<Response> {
    const th = opaqueId(body.th), att = opaqueId(body.att); if (!th || !att || typeof body.owner !== "boolean") return jsonResponse({ error: "REQUEST_INVALID" }, 400);
    const owner = body.owner, limits = clampFriendQaLimits(object(body.limits)), now = Date.now(), min = Math.floor(now / MINUTE_MS), day = taipeiDayBucket(now);
    let settle: (r: AcquireResult) => void = () => undefined; const outcome = new Promise<AcquireResult>(r => { settle = r; });
    const waiter: Waiter = { t: th, att, limits, done: false, resolve: v => { if (waiter.done) return; waiter.done = true; if (waiter.timer !== undefined) clearTimeout(waiter.timer); settle(v); } };
    let decision: "granted" | "wait" | AcquireResult;
    try {
      decision = await this.state.storage.transaction(async (txn): Promise<"granted" | "wait" | AcquireResult> => {
        const lane = this.liveLane(await txn.get<Lane>("lane"), now);
        if (owner) { lane.leases[att] = { t: th, o: true, exp: now + limits.leaseMs }; await txn.put("lane", lane); return "granted"; }
        const [qm, qd] = [await txn.get<Counter>(`qm:${th}:${min}`), await txn.get<Counter>(`qd:${th}:${day}`)];
        if ((qm?.n ?? 0) >= FRIEND_MODEL_PER_MINUTE) return { status: "busy", reason: "tenant_rate_minute" };
        if ((qd?.n ?? 0) >= FRIEND_MODEL_PER_DAY) return { status: "busy", reason: "tenant_rate_day" };
        const others = this.waiters.filter(e => e.att !== att); if (others.some(e => e.t === th)) return { status: "busy", reason: "tenant_busy" };
        const leases = Object.values(lane.leases);
        if (leases.length < limits.globalInFlight && !leases.some(l => l.t === th) && others.length === 0) { lane.leases[att] = { t: th, o: false, exp: now + limits.leaseMs }; await txn.put("lane", lane); await bumpQuota(txn, "qm", th, now, qm, qd); return "granted"; }
        if (others.length >= limits.queueMax || limits.acquireWaitMs <= 0) return { status: "busy", reason: "queue_full" };
        this.waiters = [...others, waiter]; return "wait";
      });
    } catch (e) { this.dropWaiter(att); throw e; }
    if (decision !== "wait") this.dropWaiter(att);
    if (decision === "granted") { await this.maybePrune(now); return jsonResponse({ status: "granted" }); }
    if (decision !== "wait") return jsonResponse(decision);
    waiter.timer = setTimeout(() => { this.dropWaiter(att); waiter.resolve({ status: "busy", reason: "wait_timeout" }); }, limits.acquireWaitMs);
    if (waiter.done) clearTimeout(waiter.timer); void this.wake(); const res = await outcome; await this.maybePrune(now); return jsonResponse(res);
  }
  private async release(body: Record<string, unknown>): Promise<Response> {
    const att = opaqueId(body.att); if (!att) return jsonResponse({ error: "REQUEST_INVALID" }, 400);
    await this.releaseLease(att); await this.wake(); return jsonResponse({ released: true });
  }
  private async v342FriendUtcWrites(body: Record<string, unknown>): Promise<Response> {
    const n = body.n; if (!inInt(n, 1, V342_FRIEND_ADDITIONAL_UTC_WRITES_MAX)) return jsonResponse({ ok: false }, 400);
    const utcDay = Math.floor(Date.now() / DAY_MS);
    const ok = await this.state.storage.transaction(async txn => {
      const key = `v342-fw:${utcDay}`, used = (await txn.get<Counter>(key))?.n ?? 0;
      if (!inInt(used, 0, V342_FRIEND_ADDITIONAL_UTC_WRITES_MAX) || used + n > V342_FRIEND_ADDITIONAL_UTC_WRITES_MAX) return false;
      await txn.put(key, { n: used + n, exp: (utcDay + 2) * DAY_MS } satisfies Counter); return true;
    });
    return jsonResponse({ ok });
  }
  private async jobWrites(body: Record<string, unknown>): Promise<Response> {
    const n = Number(body.n), cap = Number(body.cap); if (!inInt(n, 1, 4) || !inInt(cap, 0, 1000)) return jsonResponse({ error: "REQUEST_INVALID" }, 400);
    const day = taipeiDayBucket(Date.now());
    const ok = await this.state.storage.transaction(async txn => { const cur = await txn.get<Counter>(`jw:${day}`); if ((cur?.n ?? 0) + n > cap) return false; await bump(txn, `jw:${day}`, cur, dayExpiry(day), n); return true; });
    return jsonResponse({ ok });
  }
  private dropWaiter = (id: string) => { this.waiters = this.waiters.filter(e => e.att !== id); };
  private liveLane(stored: Lane | undefined, now: number): Lane { const leases: Record<string, Lease> = {}; for (const [k, l] of Object.entries(stored?.leases ?? {})) if (l.exp > now) leases[k] = l; return { leases }; }
  private async wake(): Promise<void> {
    if (this.waking) { this.wakeAgain = true; return; } this.waking = true;
    try {
      do {
        this.wakeAgain = false;
        while (this.waiters.length > 0) {
          let chosen: Waiter | null = null;
          try { chosen = await this.state.storage.transaction(async txn => { const now = Date.now(), lane = this.liveLane(await txn.get<Lane>("lane"), now), leases = Object.values(lane.leases), hit = this.waiters.find(e => !e.done && leases.length < e.limits.globalInFlight && !leases.some(l => l.t === e.t)); if (!hit) return null; lane.leases[hit.att] = { t: hit.t, o: false, exp: now + hit.limits.leaseMs }; await txn.put("lane", lane); await bumpQuota(txn, "qm", hit.t, now); return hit; }); } catch { chosen = null; }
          if (!chosen) break;
          this.dropWaiter(chosen.att); if (chosen.done) { await this.releaseLease(chosen.att); continue; } chosen.resolve({ status: "granted" });
        }
      } while (this.wakeAgain);
    } finally { this.waking = false; }
  }
  private async releaseLease(att: string): Promise<void> { const now = Date.now(); await this.state.storage.transaction(async txn => { const lane = this.liveLane(await txn.get<Lane>("lane"), now); delete lane.leases[att]; await txn.put("lane", lane); }); }
  private async maybePrune(now: number): Promise<void> {
    if (now - this.lastPrune < 5 * MINUTE_MS) return; this.lastPrune = now;
    try { for (const prefix of ["ev:", "rm:", "rd:", "qm:", "qd:", "kd:", "jw:", "v342-fw:"]) for (const [k, v] of await this.state.storage.list<unknown>({ prefix, limit: 1000 })) { const exp = typeof v === "number" ? v : Number(object(v).exp); if (Number.isFinite(exp) && exp <= now) await this.state.storage.delete(k); } } catch { /* expiry re-checked on read */ }
  }
}