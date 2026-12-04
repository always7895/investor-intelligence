import { configuredModelProfile } from "./model-profile";
import { HEX64_RE, envBool, hasExactKeys, hmacSha256Hex, httpsUrl, isRecord, jsonResponse, numClamp, sha256Hex } from "./shared-kit";
export interface FreeRelayEnv { V213_MODEL_PROFILE_JSON?: string; V213_FREE_RELAY_ROUTE?: DurableObjectNamespace; V21_SYNC_HMAC_SECRET?: string; FREE_RELAY_ENABLED?: string; FREE_RELAY_MAX_TTL_SECONDS?: string; LOCAL_LLM_MODEL?: string; LOCAL_LLM_MODEL_FROM_ROUTE?: string }
export interface FreeRelayRouteRecord { schema_version: 1; tunnel_mode: "quick_free_relay"; model: string; public_url: string; connected_at: string; expires_at: string; health_schema_version: 2; route_generation: string; consecutive_health_checks: 3 }
interface StoredRoute extends FreeRelayRouteRecord { accepted_at: string }
export interface FreeRelayClaimState { timestamp: number; nonces: string[] }
export interface FreeRelayRuntimeOverrides { LOCAL_LLM_BASE_URL: string; LOCAL_LLM_ALLOWED_HOSTS: string; LOCAL_LLM_MODEL: string; LOCAL_LLM_SHARED_SECRET: string; LOCAL_LLM_API_KEY: string }
const GENERATION_RE = /^[0-9a-f]{32}$/, MODEL_RE = /^[A-Za-z0-9][A-Za-z0-9._:/+\-]{0,199}$/, ROUTE_KEY = "route:current", SEEN_KEY = "route:seen-generations", CLAIM_KEY = "route:admin-claims";
const ROUTE_KEYS = ["schema_version", "tunnel_mode", "model", "public_url", "connected_at", "expires_at", "health_schema_version", "route_generation", "consecutive_health_checks"];
export const FREE_RELAY_SIGNATURE_PURPOSE = "ii-v213-free-relay-route-v1";
export function applyFreeRelayClaim(current: FreeRelayClaimState | null, timestamp: number, nonceSha256: string): FreeRelayClaimState {
  if (!Number.isInteger(timestamp) || timestamp <= 0 || !HEX64_RE.test(nonceSha256)) throw new Error("FREE_RELAY_CLAIM_INVALID");
  if (current && (timestamp < current.timestamp || (timestamp === current.timestamp && current.nonces.includes(nonceSha256)))) throw new Error("V21_SYNC_REPLAY");
  const nonces = current && timestamp === current.timestamp ? [...current.nonces, nonceSha256] : [nonceSha256];
  if (nonces.length > 16) throw new Error("V21_SYNC_REPLAY"); return { timestamp, nonces };
}
export const freeRelayEnabled = (env: FreeRelayEnv): boolean => envBool(env.FREE_RELAY_ENABLED), modelFromRoute = (env: Pick<FreeRelayEnv, "LOCAL_LLM_MODEL_FROM_ROUTE">): boolean => envBool(env.LOCAL_LLM_MODEL_FROM_ROUTE);
const maxTtlSeconds = (env: FreeRelayEnv) => numClamp(env.FREE_RELAY_MAX_TTL_SECONDS, 300, 60, 600), modelAccepted = (env: FreeRelayEnv, model: string) => { const exp = modelFromRoute(env) ? null : (configuredModelProfile(env)?.model ?? env.LOCAL_LLM_MODEL ?? "qwen38-q6").trim(); return MODEL_RE.test(model) && (exp === null || model === exp); };
const routeUrl = (value: unknown): URL | null => { const u = httpsUrl(value); return u && u.pathname === "/" && !u.search && !u.hash && /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.trycloudflare\.com$/.test(u.hostname.toLowerCase()) ? new URL(`${u.origin}/`) : null; };
export function parseFreeRelayRoute(raw: string, env: FreeRelayEnv, nowMs = Date.now()): FreeRelayRouteRecord {
  let val: unknown; try { val = JSON.parse(raw); } catch { throw new Error("FREE_RELAY_ROUTE_JSON_INVALID"); }
  if (!isRecord(val) || !hasExactKeys(val, ROUTE_KEYS)) throw new Error("FREE_RELAY_ROUTE_KEYS_INVALID");
  const conn = typeof val.connected_at === "string" ? Date.parse(val.connected_at) : Number.NaN, exp = typeof val.expires_at === "string" ? Date.parse(val.expires_at) : Number.NaN, url = routeUrl(val.public_url);
  if (val.schema_version !== 1 || val.tunnel_mode !== "quick_free_relay" || val.health_schema_version !== 2 || val.consecutive_health_checks !== 3 || typeof val.model !== "string" || !modelAccepted(env, val.model)
    || typeof val.route_generation !== "string" || !GENERATION_RE.test(val.route_generation) || !url || !Number.isFinite(conn) || !Number.isFinite(exp) || conn > nowMs + 30_000 || exp <= nowMs + 15_000 || exp > nowMs + maxTtlSeconds(env) * 1000 || exp <= conn) throw new Error("FREE_RELAY_ROUTE_INVALID");
  return { schema_version: 1, tunnel_mode: "quick_free_relay", model: val.model, public_url: url.origin, connected_at: new Date(conn).toISOString(), expires_at: new Date(exp).toISOString(), health_schema_version: 2, route_generation: val.route_generation, consecutive_health_checks: 3 };
}
const validHealth = (v: unknown, model: string): boolean => isRecord(v) && v.ok === true && v.service === "v213-local-llm-gateway" && v.health_schema_version === 2 && v.llama_reachable === true && v.selected_model_available === true && v.selected_model === model;
export async function verifyFreeRelayPublicHealth(route: FreeRelayRouteRecord): Promise<void> {
  for (let i = 0; i < 3; i++) {
    let res: Response; try { res = await fetch(`${route.public_url}/health`, { method: "GET", headers: { "cache-control": "no-store", pragma: "no-cache" }, redirect: "manual", signal: AbortSignal.timeout(8_000) }); } catch { throw new Error("FREE_RELAY_PUBLIC_HEALTH_FAILED"); }
    if (!res.ok || !validHealth(await res.json().catch(() => null), route.model)) throw new Error("FREE_RELAY_PUBLIC_HEALTH_MISMATCH");
  }
}
export function applyFreeRelayUpdate(current: StoredRoute | null, candidate: FreeRelayRouteRecord, seen: string[], nowMs = Date.now()): { route: StoredRoute; seen: string[]; action: "replace" | "heartbeat" } {
  if (Date.parse(candidate.expires_at) <= nowMs) throw new Error("FREE_RELAY_ROUTE_EXPIRED");
  const accepted = { ...candidate, accepted_at: new Date(nowMs).toISOString() };
  if (current && candidate.route_generation === current.route_generation) { if (candidate.model !== current.model || candidate.public_url !== current.public_url || candidate.connected_at !== current.connected_at || Date.parse(candidate.expires_at) <= Date.parse(current.expires_at)) throw new Error("FREE_RELAY_ROUTE_REPLAY"); return { route: accepted, seen, action: "heartbeat" }; }
  if (seen.includes(candidate.route_generation)) throw new Error("FREE_RELAY_ROUTE_REPLAY");
  if (current && Date.parse(candidate.connected_at) <= Date.parse(current.connected_at)) throw new Error("FREE_RELAY_ROUTE_STALE_GENERATION");
  return { route: accepted, seen: [...seen, candidate.route_generation].slice(-64), action: "replace" };
}
export class V213FreeRelayRoute {
  constructor(private readonly state: DurableObjectState) {}
  async fetch(request: Request): Promise<Response> {
    const url = new URL(request.url);
    if (request.method === "GET" && url.pathname === "/current") { const route = await this.state.storage.get<StoredRoute>(ROUTE_KEY); return !route || Date.parse(route.expires_at) <= Date.now() ? jsonResponse({ ok: false, code: "FREE_RELAY_UNAVAILABLE" }, 404) : jsonResponse(route); }
    if (request.method === "POST" && url.pathname === "/claim") {
      const claim = await request.json<{ timestamp: number; nonce_sha256: string }>().catch(() => null);
      try { await this.state.storage.transaction(async t => t.put(CLAIM_KEY, applyFreeRelayClaim((await t.get<FreeRelayClaimState>(CLAIM_KEY)) ?? null, Number(claim?.timestamp), String(claim?.nonce_sha256 ?? "")))); return jsonResponse({ ok: true }); } catch (e) { return jsonResponse({ ok: false, code: e instanceof Error ? e.message : "FREE_RELAY_CLAIM_FAILED" }, 409); }
    }
    if (request.method !== "POST" || url.pathname !== "/update") return new Response("Not found", { status: 404 });
    const cand = await request.json<FreeRelayRouteRecord>();
    try { const res = await this.state.storage.transaction(async t => { const a = applyFreeRelayUpdate((await t.get<StoredRoute>(ROUTE_KEY)) ?? null, cand, (await t.get<string[]>(SEEN_KEY)) ?? []); await t.put(ROUTE_KEY, a.route); await t.put(SEEN_KEY, a.seen); return a; }); return jsonResponse({ ok: true, action: res.action, route_generation: res.route.route_generation, expires_at: res.route.expires_at }); }
    catch (e) { return jsonResponse({ ok: false, code: e instanceof Error ? e.message : "FREE_RELAY_UPDATE_FAILED" }, 409); }
  }
}
const routeStub = (env: FreeRelayEnv): DurableObjectStub | null => freeRelayEnabled(env) && env.V213_FREE_RELAY_ROUTE ? env.V213_FREE_RELAY_ROUTE.get(env.V213_FREE_RELAY_ROUTE.idFromName("current-local-route")) : null;
async function postStub(env: FreeRelayEnv, path: string, body: unknown, errInv: string, errRej: string): Promise<Record<string, unknown>> {
  const stub = routeStub(env); if (!stub) throw new Error("FREE_RELAY_NOT_CONFIGURED");
  const res = await stub.fetch(`https://free-relay.internal${path}`, { method: "POST", body: JSON.stringify(body) }), parsed = await res.json<Record<string, unknown>>().catch(() => ({ ok: false, code: errInv }));
  if (!res.ok || parsed.ok !== true) throw new Error(String(parsed.code ?? errRej)); return parsed;
}
export const claimFreeRelayRefresh = async (env: FreeRelayEnv, timestamp: number, nonce: string): Promise<void> => { await postStub(env, "/claim", { timestamp, nonce_sha256: await sha256Hex(nonce) }, "FREE_RELAY_CLAIM_RESPONSE_INVALID", "FREE_RELAY_CLAIM_REJECTED"); };
export const updateFreeRelayRoute = async (body: string, env: FreeRelayEnv): Promise<Record<string, unknown>> => { if (!routeStub(env)) throw new Error("FREE_RELAY_NOT_CONFIGURED"); const route = parseFreeRelayRoute(body, env); await verifyFreeRelayPublicHealth(route); return postStub(env, "/update", route, "FREE_RELAY_UPDATE_RESPONSE_INVALID", "FREE_RELAY_UPDATE_REJECTED"); };
export async function currentFreeRelayRoute(env: FreeRelayEnv): Promise<FreeRelayRouteRecord | null> {
  const stub = routeStub(env); if (!stub) return null; let res: Response; try { res = await stub.fetch("https://free-relay.internal/current", { method: "GET" }); } catch { console.warn("V213_FREE_RELAY_CURRENT_READ_FAILED"); return null; }
  if (!res.ok) return null; const route = await res.json<StoredRoute>().catch(() => null); return route && Date.parse(route.expires_at) > Date.now() && typeof route.model === "string" && modelAccepted(env, route.model) && routeUrl(route.public_url) ? route : null;
}
export async function freeRelayRuntimeOverrides(env: FreeRelayEnv): Promise<FreeRelayRuntimeOverrides | null> {
  const route = await currentFreeRelayRoute(env), gwKey = route ? await freeRelayGatewaySecret(env, route.route_generation) : null;
  return route && gwKey ? { LOCAL_LLM_BASE_URL: route.public_url, LOCAL_LLM_ALLOWED_HOSTS: new URL(route.public_url).hostname, LOCAL_LLM_MODEL: route.model, LOCAL_LLM_SHARED_SECRET: gwKey, LOCAL_LLM_API_KEY: "" } : null;
}
export const freeRelayGatewaySecret = async (env: FreeRelayEnv, generation: string): Promise<string | null> => { const m = (env.V21_SYNC_HMAC_SECRET ?? "").trim(); return m.length >= 32 && GENERATION_RE.test(generation) ? hmacSha256Hex(m, `v213-free-relay-gateway.${generation}`) : null; };