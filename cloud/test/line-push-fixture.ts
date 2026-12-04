/** Synthetic LINE entitlement/API and transactional DO fixtures, never a live review. */
import { createHash } from "node:crypto";
import { vi } from "vitest";
import { V213BroadcastDedupe } from "../src/v213/broadcast-dedupe";
import { localDate } from "../src/v21/line-push-policy";
export const SYNTHETIC_BOT_ID = String.fromCharCode(85) + "f".repeat(32), SYNTHETIC_CHANNEL_HASH = createHash("sha256").update(SYNTHETIC_BOT_ID).digest("hex");
export const syntheticPushPolicy = (overrides: Record<string, unknown> = {}) => JSON.stringify({ schema_version: 1, channel_sha256: SYNTHETIC_CHANNEL_HASH, billing_month: localDate(Date.now()).slice(0, 7), billing_timezone: "Asia/Taipei", free_message_limit: 200, reviewed_at: new Date().toISOString(), free_plan_verified: true, paid_expansion_disabled: true, ...overrides });
export function withPushPreflight(transport: (...args: any[]) => Promise<Response>, usage = 0, quota = 200) {
  return vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    if (url === "https://api.line.me/v2/bot/info") return Response.json({ userId: SYNTHETIC_BOT_ID });
    if (url === "https://api.line.me/v2/bot/message/quota") return Response.json({ type: "limited", value: quota });
    return url === "https://api.line.me/v2/bot/message/quota/consumption" ? Response.json({ totalUsage: usage }) : transport(input, init);
  });
}
export function memoryPushNamespace(faults: { failComplete?: boolean; failBudgetCommit?: boolean; loseBudgetAck?: boolean } = {}) {
  const stores = new Map<string, Map<string, unknown>>(), stubs = new Map<string, unknown>();
  const namespace = { idFromName: (name: string) => name, get: (id: string) => {
    if (stubs.has(id)) return stubs.get(id);
    const values = new Map<string, unknown>(); stores.set(id, values);
    const api = (m: Map<string, unknown>) => ({
      get: async (k: string) => structuredClone(m.get(k)), delete: async (k: string) => m.delete(k),
      put: async (k: string | Record<string, unknown>, v?: unknown) => { if (typeof k === "string") { if (faults.failComplete && (v as any)?.status === "sent") { faults.failComplete = false; throw new Error("SYNTHETIC_COMPLETE_FAILED"); } m.set(k, structuredClone(v)); } else for (const [n, item] of Object.entries(k)) m.set(n, structuredClone(item)); },
      list: async (o: { prefix: string; limit: number }) => new Map([...m].filter(([k]) => k.startsWith(o.prefix)).slice(0, o.limit)),
    });
    const state = { storage: { ...api(values), transaction: async (cb: (txn: unknown) => Promise<unknown>) => { const draft = structuredClone(values), res = await cb(api(draft)); if (faults.failBudgetCommit) { faults.failBudgetCommit = false; throw new Error("SYNTHETIC_BUDGET_COMMIT_FAILED"); } values.clear(); for (const [k, v] of draft) values.set(k, v); return res; } } } as unknown as DurableObjectState;
    const instance = new V213BroadcastDedupe(state); let chain = Promise.resolve();
    const stub = { fetch: (input: RequestInfo | URL, init?: RequestInit) => { const req = input instanceof Request ? input : new Request(input, init), res = chain.then(async () => { const action = (await req.clone().json() as any).action, response = await instance.fetch(req); if (faults.loseBudgetAck && action === "reserve_push" && response.ok) { faults.loseBudgetAck = false; throw new Error("SYNTHETIC_BUDGET_ACK_LOST"); } return response; }); chain = res.then(() => undefined, () => undefined); return res; } };
    stubs.set(id, stub); return stub;
  } } as unknown as DurableObjectNamespace;
  return { namespace, stores, faults };
}
