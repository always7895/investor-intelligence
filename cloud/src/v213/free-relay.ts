import { HEX64_RE, jsonResponse } from "./shared-kit";
export interface FreeRelayEnv { V213_MODEL_PROFILE_JSON?: string; V213_FREE_RELAY_ROUTE?: DurableObjectNamespace; V21_SYNC_HMAC_SECRET?: string; FREE_RELAY_ENABLED?: string; FREE_RELAY_MAX_TTL_SECONDS?: string; LOCAL_LLM_MODEL?: string; LOCAL_LLM_MODEL_FROM_ROUTE?: string }
interface FreeRelayRouteRecord { schema_version: 1; tunnel_mode: "quick_free_relay"; model: string; public_url: string; connected_at: string; expires_at: string; health_schema_version: 2; route_generation: string; consecutive_health_checks: 3 }
interface StoredRoute extends FreeRelayRouteRecord { accepted_at: string }
interface FreeRelayClaimState { timestamp: number; nonces: string[] }
const ROUTE_KEY = "route:current", SEEN_KEY = "route:seen-generations", CLAIM_KEY = "route:admin-claims";
function applyFreeRelayClaim(current: FreeRelayClaimState | null, timestamp: number, nonceSha256: string): FreeRelayClaimState {
  if (!Number.isInteger(timestamp) || timestamp <= 0 || !HEX64_RE.test(nonceSha256)) throw new Error("FREE_RELAY_CLAIM_INVALID");
  if (current && (timestamp < current.timestamp || (timestamp === current.timestamp && current.nonces.includes(nonceSha256)))) throw new Error("V21_SYNC_REPLAY");
  const nonces = current && timestamp === current.timestamp ? [...current.nonces, nonceSha256] : [nonceSha256]; if (nonces.length > 16) throw new Error("V21_SYNC_REPLAY"); return { timestamp, nonces };
}
function applyFreeRelayUpdate(current: StoredRoute | null, candidate: FreeRelayRouteRecord, seen: string[], nowMs = Date.now()): { route: StoredRoute; seen: string[]; action: "replace" | "heartbeat" } {
  if (Date.parse(candidate.expires_at) <= nowMs) throw new Error("FREE_RELAY_ROUTE_EXPIRED"); const accepted = { ...candidate, accepted_at: new Date(nowMs).toISOString() };
  if (current && candidate.route_generation === current.route_generation) { if (candidate.model !== current.model || candidate.public_url !== current.public_url || candidate.connected_at !== current.connected_at || Date.parse(candidate.expires_at) <= Date.parse(current.expires_at)) throw new Error("FREE_RELAY_ROUTE_REPLAY"); return { route: accepted, seen, action: "heartbeat" }; }
  if (seen.includes(candidate.route_generation)) throw new Error("FREE_RELAY_ROUTE_REPLAY"); if (current && Date.parse(candidate.connected_at) <= Date.parse(current.connected_at)) throw new Error("FREE_RELAY_ROUTE_STALE_GENERATION");
  return { route: accepted, seen: [...seen, candidate.route_generation].slice(-64), action: "replace" };
}
export class V213FreeRelayRoute {
  constructor(private readonly state: DurableObjectState) {}
  async fetch(request: Request): Promise<Response> {
    const url = new URL(request.url);
    if (request.method === "GET" && url.pathname === "/current") { const route = await this.state.storage.get<StoredRoute>(ROUTE_KEY); return !route || Date.parse(route.expires_at) <= Date.now() ? jsonResponse({ ok: false, code: "FREE_RELAY_UNAVAILABLE" }, 404) : jsonResponse(route); }
    if (request.method === "POST" && url.pathname === "/claim") { const claim = await request.json<{ timestamp: number; nonce_sha256: string }>().catch(() => null); try { await this.state.storage.transaction(async t => t.put(CLAIM_KEY, applyFreeRelayClaim((await t.get<FreeRelayClaimState>(CLAIM_KEY)) ?? null, Number(claim?.timestamp), String(claim?.nonce_sha256 ?? "")))); return jsonResponse({ ok: true }); } catch (e) { return jsonResponse({ ok: false, code: e instanceof Error ? e.message : "FREE_RELAY_CLAIM_FAILED" }, 409); } }
    if (request.method !== "POST" || url.pathname !== "/update") return new Response("Not found", { status: 404 });
    const cand = await request.json<FreeRelayRouteRecord>();
    try { const res = await this.state.storage.transaction(async t => { const a = applyFreeRelayUpdate((await t.get<StoredRoute>(ROUTE_KEY)) ?? null, cand, (await t.get<string[]>(SEEN_KEY)) ?? []); await t.put(ROUTE_KEY, a.route); await t.put(SEEN_KEY, a.seen); return a; }); return jsonResponse({ ok: true, action: res.action, route_generation: res.route.route_generation, expires_at: res.route.expires_at }); } catch (e) { return jsonResponse({ ok: false, code: e instanceof Error ? e.message : "FREE_RELAY_UPDATE_FAILED" }, 409); }
  }
}
