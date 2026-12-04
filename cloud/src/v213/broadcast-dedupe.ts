import { reserveFreePush } from "../v21/line-push-policy";
import { isFiniteNum, isRecord, jsonResponse } from "./shared-kit";
type DedupeState = { schema_version: 1; status: "pending" | "sent"; token: string; updated_at: string; expires_at: number; delivery_unknown?: boolean };
const VALID_KEYS = new Set(["schema_version", "status", "token", "updated_at", "expires_at", "delivery_unknown"]), TOKEN_RE = /^[A-Za-z0-9._:-]{1,128}$/, TTL_MS = 72 * 60 * 60_000;
const validState = (v: unknown): v is DedupeState => isRecord(v) && Object.keys(v).every(k => VALID_KEYS.has(k)) && v.schema_version === 1 && (v.status === "pending" || v.status === "sent")
  && typeof v.token === "string" && TOKEN_RE.test(v.token) && typeof v.updated_at === "string" && Number.isFinite(Date.parse(v.updated_at))
  && isFiniteNum(v.expires_at) && v.expires_at >= Date.parse(v.updated_at) && (v.delivery_unknown === undefined || typeof v.delivery_unknown === "boolean");
export class V213BroadcastDedupe {
  constructor(private readonly state: DurableObjectState) {}
  async fetch(request: Request): Promise<Response> {
    if (request.method !== "POST") return jsonResponse({ error: "METHOD_NOT_ALLOWED" }, 405);
    let body: Record<string, unknown>; try { const j = await request.json(); body = isRecord(j) ? j : {}; } catch { return jsonResponse({ error: "JSON_INVALID" }, 400); }
    if (body.action === "reserve_push") return reserveFreePush(this.state, body);
    if (typeof body.action !== "string" || (body.action !== "status" && typeof body.token !== "string") || Object.keys(body).some(k => k !== "action" && k !== "token")) return jsonResponse({ error: "REQUEST_INVALID" }, 400);
    const action = body.action, token = String(body.token ?? ""), now = Date.now(), cur = await this.state.storage.get<unknown>("state");
    if (cur !== undefined && !validState(cur)) return jsonResponse({ error: "DEDUPE_STATE_INVALID" }, 409);
    if (action === "claim") {
      if (typeof body.token !== "string" || !TOKEN_RE.test(token)) return jsonResponse({ error: "TOKEN_INVALID" }, 400);
      if (cur?.status === "sent") return jsonResponse({ claimed: false, status: "duplicate" });
      if (cur?.status === "pending") {
        if (cur.delivery_unknown || cur.expires_at <= now) { if (!cur.delivery_unknown) await this.state.storage.put("state", { ...cur, delivery_unknown: true, updated_at: new Date(now).toISOString(), expires_at: now + TTL_MS } satisfies DedupeState); return jsonResponse({ claimed: false, status: "delivery_unknown" }); }
        return jsonResponse({ claimed: false, status: "in_progress" });
      }
      await this.state.storage.put("state", { schema_version: 1, status: "pending", token, updated_at: new Date(now).toISOString(), expires_at: now + 10 * 60_000 } satisfies DedupeState);
      return jsonResponse({ claimed: true, status: "pending", token });
    }
    if (action === "complete" || action === "uncertain") {
      if (!cur || cur.status !== "pending" || cur.token !== token) return jsonResponse({ error: "CLAIM_MISMATCH" }, 409);
      const isComplete = action === "complete";
      await this.state.storage.put("state", { ...cur, status: isComplete ? "sent" : "pending", delivery_unknown: !isComplete, updated_at: new Date(now).toISOString(), expires_at: now + TTL_MS } satisfies DedupeState);
      return jsonResponse(isComplete ? { completed: true, status: "sent" } : { marked: true, status: "delivery_unknown" });
    }
    return action === "release" ? jsonResponse({ error: "UNSAFE_RELEASE_NOT_SUPPORTED" }, 409) : action === "status" ? jsonResponse({ state: cur ?? null }) : jsonResponse({ error: "ACTION_INVALID" }, 400);
  }
}
async function call(ns: DurableObjectNamespace, key: string, action: string, token: string): Promise<Record<string, unknown>> {
  const res = await ns.get(ns.idFromName(key)).fetch("https://dedupe.internal/action", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ action, token }) });
  const j = await res.json(), val = isRecord(j) ? j : {}; if (!res.ok) throw new Error(String(val.error ?? "V213_BROADCAST_DEDUPE_FAILED")); return val;
}
export async function runV213BroadcastOnce<T>(namespace: DurableObjectNamespace, key: string, send: () => Promise<T>): Promise<{ status: "sent" | "duplicate" | "in_progress" | "delivery_unknown"; value?: T }> {
  const token = crypto.randomUUID(), claim = await call(namespace, key, "claim", token);
  if (claim.claimed !== true) { if (claim.claimed !== false || (claim.status !== "duplicate" && claim.status !== "in_progress" && claim.status !== "delivery_unknown")) throw new Error("V213_BROADCAST_DEDUPE_RESPONSE_INVALID"); return { status: claim.status }; }
  if (claim.token !== token || claim.status !== "pending") throw new Error("V213_BROADCAST_DEDUPE_RESPONSE_INVALID");
  try {
    const value = await send(), done = await call(namespace, key, "complete", token);
    if (done.completed !== true || done.status !== "sent") throw new Error("V213_BROADCAST_DEDUPE_RESPONSE_INVALID"); return { status: "sent", value };
  } catch (error) { try { await call(namespace, key, "uncertain", token); } catch { /* retain fence */ } throw error; }
}