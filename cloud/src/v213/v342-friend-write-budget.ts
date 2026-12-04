/** B48 v342-only: bound friend own-data deletion by the accepted 950 UTC-day account envelope WITHOUT changing B8.2 owner/older lanes. */
import { deleteTenantData, type StorageEnv } from "../storage";
import { gateReserveV342FriendUtcWrites, V342_FRIEND_ADDITIONAL_UTC_WRITES_MAX, type FriendQaGateEnv } from "./friend-qa-gate";
const DAY_MS = 86_400_000;
type Env = StorageEnv & FriendQaGateEnv;
export type GuardedDeleteResult = { ok: true; deleted: number } | { ok: false };
export async function guardedV342FriendDeletion(env: Env, tenantId: string): Promise<GuardedDeleteResult> {
  if (!env.V213_FRIEND_QA_GATE || !tenantId) return { ok: false };
  const prefix = `tenant:${tenantId}:`, seen = new Set<string>(); let cursor: string | undefined;
  try {
    for (let pages = 0; pages < V342_FRIEND_ADDITIONAL_UTC_WRITES_MAX; pages++) {
      const page = await env.TENANT_PRIVATE_CACHE.list({ prefix, cursor });
      if (!page || !Array.isArray(page.keys) || typeof page.list_complete !== "boolean") return { ok: false };
      for (const row of page.keys) { if (!row.name.startsWith(prefix) || seen.has(row.name)) return { ok: false }; seen.add(row.name); if (seen.size >= V342_FRIEND_ADDITIONAL_UTC_WRITES_MAX) return { ok: false }; }
      if (page.list_complete) { cursor = undefined; break; }
      if (!page.cursor || page.cursor === cursor) return { ok: false };
      cursor = page.cursor;
    }
    if (cursor) return { ok: false };
    const count = seen.size + 1, day = Math.floor(Date.now() / DAY_MS);
    if (!(await gateReserveV342FriendUtcWrites(env, count))) return { ok: false };
    let written = 0;
    const counted = (fn: (...args: any[]) => Promise<unknown>) => async (...args: any[]) => {
      if (Math.floor(Date.now() / DAY_MS) !== day || written >= count) throw new Error("V342_FRIEND_WRITE_BUDGET_EXHAUSTED_OR_DAY_CHANGED");
      written++; return fn(...args);
    };
    const wrap = <T extends object>(target: T, method: string) => new Proxy(target, {
      get(t, k) { if (k === method) return counted((...a) => (Reflect.get(t, k) as (...x: any[]) => Promise<unknown>).apply(t, a)); const v = Reflect.get(t, k); return typeof v === "function" ? v.bind(t) : v; },
    });
    return { ok: true, deleted: await deleteTenantData({ ...env, TENANT_PRIVATE_CACHE: wrap(env.TENANT_PRIVATE_CACHE, "delete"), EPHEMERAL_SECURITY_CACHE: wrap(env.EPHEMERAL_SECURITY_CACHE, "put") }, tenantId) };
  } catch { return { ok: false }; }
}
