/// <reference types="node" />
import { createHmac } from "node:crypto";
import { vi } from "vitest";
import approvedProfile from "../../config/v213-model-profile-v1.json";
import productionWorker from "../src/v213/v342-production-worker";
import { V213FriendQaGate } from "../src/v213/friend-qa-gate";
import { deriveTenantId } from "../src/security";
import { storeOwnerPairing } from "../src/v21/owner-storage";
import { asKv, MemoryKv } from "./fake-kv";

export const lineUser = (fill: string): string => "U" + fill.repeat(32);
export const OWNER_USER = lineUser("1"), FRIEND_A = lineUser("a"), FRIEND_B = lineUser("b"), FRIEND_C = lineUser("c"), MODEL_ANSWER = "SYNTHETIC_FRIEND_ANSWER_NOT_LIVE", QUESTION = "景氣循環如何影響企業融資？";
export interface GateOptions { failure?: "throw" | "malformed" | "hang"; }
export interface FixtureOptions { mode?: string | undefined; gate?: false | GateOptions; ownerPaired?: boolean; env?: Record<string, string>; }
const cloneVal = <T>(v: T): T => structuredClone(v);
export function memoryFriendGate(options: GateOptions = {}) {
  const values = new Map<string, unknown>(), calls: Array<{ action: string; body: Record<string, unknown> }> = []; let lock: Promise<unknown> = Promise.resolve();
  const view = (m: Map<string, unknown>) => ({ get: async (k: string) => cloneVal(m.get(k)), put: async (k: string, v: unknown) => { m.set(k, cloneVal(v)); }, delete: async (k: string) => m.delete(k), list: async (q: { prefix: string; limit: number }) => new Map([...m].filter(([k]) => k.startsWith(q.prefix)).slice(0, q.limit).map(([k, v]) => [k, cloneVal(v)] as const)) });
  const storage = { ...view(values), transaction: (cb: (txn: unknown) => Promise<unknown>) => { const run = lock.then(async () => { const d = new Map([...values].map(([k, v]) => [k, cloneVal(v)] as const)), res = await cb(view(d)); values.clear(); for (const [k, v] of d) values.set(k, v); return res; }); lock = run.then(() => undefined, () => undefined); return run; } };
  const instance = new V213FriendQaGate({ storage } as unknown as DurableObjectState), stub = { fetch: async (input: RequestInfo | URL, init?: RequestInit) => {
    const req = input instanceof Request ? input : new Request(input, init), p = await req.clone().json().then(v => v as Record<string, unknown>).catch(() => ({} as Record<string, unknown>)); calls.push({ action: String(p.action), body: p });
    if (options.failure === "throw") throw new Error("SYNTHETIC_GATE_DOWN"); if (options.failure === "hang") return new Promise<Response>(() => undefined);
    return options.failure === "malformed" ? new Response("not json at all", { status: 200 }) : instance.fetch(req);
  } };
  return { namespace: { idFromName: (n: string) => n, get: () => stub } as unknown as DurableObjectNamespace, values, calls, instance };
}
export async function lineFixture(options: FixtureOptions = {}) {
  if (vi.isMockFunction(globalThis.fetch) || vi.isMockFunction(globalThis.setTimeout)) throw new Error("SYNTHETIC_FIXTURE_ALREADY_OPEN");
  const publicKv = new MemoryKv(), privateKv = new MemoryKv(), securityKv = new MemoryKv(), gate = options.gate === false ? null : memoryFriendGate(options.gate ?? {});
  const env: Record<string, unknown> = {
    PUBLIC_CACHE: asKv(publicKv), TENANT_PRIVATE_CACHE: asKv(privateKv), EPHEMERAL_SECURITY_CACHE: asKv(securityKv), LINE_CHANNEL_SECRET: "SYNTHETIC_FRIEND_SIGNATURE_NOT_REAL", LINE_CHANNEL_ACCESS_TOKEN: "SYNTHETIC_FRIEND_REPLY_NOT_REAL",
    TENANT_HASH_SECRET: "SYNTHETIC_FRIEND_TENANT_NOT_REAL", TENANT_DATA_ENCRYPTION_KEY: "SYNTHETIC_FRIEND_DATA_NOT_REAL", MEMORY_FEATURE_AVAILABLE: "false", CURRENT_PUBLIC_DATA_ENABLED: "true", GENERAL_QA_ENABLED: "true", V213_COMPACT_QA_ENABLED: "true",
    LOCAL_LLM_BASE_URL: "https://synthetic-friend-model.example.test", LOCAL_LLM_ALLOWED_HOSTS: "synthetic-friend-model.example.test", LOCAL_LLM_SHARED_SECRET: "SYNTHETIC_FRIEND_MODEL_NOT_REAL", LOCAL_LLM_MODEL: approvedProfile.model, V213_MODEL_PROFILE_JSON: JSON.stringify(approvedProfile),
    ...(options.mode === undefined ? {} : { V213_LINE_ACCESS_MODE: options.mode }), ...(gate ? { V213_FRIEND_QA_GATE: gate.namespace } : {}), ...(options.env ?? {}),
  };
  const tenantOf = (u: string) => deriveTenantId({ type: "user", userId: u }, String(env.TENANT_HASH_SECRET));
  if (options.ownerPaired !== false) await storeOwnerPairing(env as never, await tenantOf(OWNER_USER), OWNER_USER);
  const prompts: string[] = [], replies: Array<{ token: string; text: string }> = [], urls: string[] = [], model = { handler: async () => new Response(JSON.stringify({ choices: [{ message: { content: MODEL_ANSWER } }] })) };
  const network = vi.spyOn(globalThis, "fetch").mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(input instanceof Request ? input.url : String(input)), body = JSON.parse(String(init?.body ?? "{}")); urls.push(url.origin + url.pathname);
    if (url.origin === "https://synthetic-friend-model.example.test" && url.pathname === "/v1/chat/completions") { prompts.push(JSON.stringify(body.messages)); return model.handler(); }
    if (url.origin === "https://api.line.me" && url.pathname === "/v2/bot/message/reply") { replies.push({ token: String(body.replyToken), text: (body.messages as Array<{ text?: string }>).map(m => m.text ?? JSON.stringify(m)).join("\n") }); return new Response("{}"); }
    throw new Error("UNEXPECTED_SYNTHETIC_FRIEND_TRANSPORT");
  });
  const realSetTimeout = globalThis.setTimeout.bind(globalThis) as (...args: any[]) => unknown, timers = vi.spyOn(globalThis, "setTimeout").mockImplementation(((h: any, ms?: number, ...a: any[]) => realSetTimeout(h, ms === 7000 ? 250 : ms, ...a)) as never);
  let seq = 0;
  async function deliver(userId: string, text: string | null, extra: { type?: string; sourceType?: string; wait?: boolean; eventId?: string } = {}) {
    const replyToken = `synthetic-reply-token-${++seq}`, type = extra.type ?? "message", src = extra.sourceType && extra.sourceType !== "user" ? { type: extra.sourceType, [`${extra.sourceType}Id`]: "C" + "9".repeat(32), userId } : { type: "user", userId };
    const body = JSON.stringify({ events: [{ type, timestamp: Date.now(), webhookEventId: extra.eventId ?? `synthetic-event-${seq}`, replyToken, source: src, ...(type === "message" ? { message: { type: "text", id: String(seq), text } } : {}) }] }), sig = createHmac("sha256", String(env.LINE_CHANNEL_SECRET)).update(body).digest("base64");
    const tasks: Promise<unknown>[] = [], ctx = { waitUntil: (t: Promise<unknown>) => { tasks.push(t); }, passThroughOnException() {} } as unknown as ExecutionContext;
    const response = await productionWorker.fetch(new Request("https://synthetic-worker.example.test/webhook", { method: "POST", headers: { "x-line-signature": sig }, body }), env as never, ctx);
    if (response.status !== 200) throw new Error(`SYNTHETIC_WEBHOOK_STATUS_${response.status}`);
    const settle = async () => { for (let seen = 0; seen < tasks.length;) { seen = tasks.length; await Promise.all(tasks); } };
    if (extra.wait !== false) await settle(); return { token: replyToken, tasks, settle };
  }
  const health = async () => (await (await productionWorker.fetch(new Request("https://synthetic-worker.example.test/health"), env as never, { waitUntil() {}, passThroughOnException() {} } as unknown as ExecutionContext)).json()) as Record<string, unknown>;
  const spies = { securityPut: vi.spyOn(securityKv, "put"), privatePut: vi.spyOn(privateKv, "put"), publicPut: vi.spyOn(publicKv, "put"), privateDelete: vi.spyOn(privateKv, "delete"), securityDelete: vi.spyOn(securityKv, "delete") };
  const writes = () => spies.securityPut.mock.calls.length + spies.privatePut.mock.calls.length + spies.publicPut.mock.calls.length + spies.privateDelete.mock.calls.length + spies.securityDelete.mock.calls.length;
  return { env, gate, replyTo: (id: string) => replies.find(r => id === r.token)?.text, publicKv, privateKv, securityKv, prompts, replies, urls, model, deliver, health, tenantOf, spies, writes, restore: () => { network.mockRestore(); timers.mockRestore(); } };
}
