import { liveEnabled } from "./global-live";
import { OPTIONS_COVERAGE_KEY, OPTIONS_SHARD_KEYS, v342OriginalOptionsSourceStatus } from "./options-products";
import { envBool, isRecord, jsonResponse } from "./shared-kit";
import { pinPublicSnapshot, sealedHeader } from "./snapshot-seal";
import { authenticateV21AdminRequest, broadcastV342Sec, friendGateConfigured, handleV342Line, lineAccessMode, renderCheckV346, scheduledV342Sec, type V211Env, type VersionEnv } from "./v342-line";
export { V213BroadcastDedupe, V213FriendQaGate, V213FreeRelayRoute } from "./v342-line";

type V342Env = V211Env & VersionEnv & { V342_SEC_ONLY_MODE?: string; V213_COMPACT_QA_ENABLED?: string; FREE_RELAY_ENABLED?: string };
// Retired lanes stay forced off whatever the live config carries.
const safeEnv = (env: V342Env): V342Env => ({ ...env, V342_SEC_ONLY_MODE: "true", V213_COMPACT_QA_ENABLED: "false", FREE_RELAY_ENABLED: "false" });
const errCode = (e: unknown, fb: string) => (e instanceof Error ? e.message : fb);
async function runAdminPost(request: Request, env: V342Env, fn: (safe: V342Env) => Promise<unknown>, fbErr: string, mapStatus = false): Promise<Response> {
  try { await authenticateV21AdminRequest(request, env); } catch (e) { return jsonResponse({ ok: false, code: errCode(e, "V213_AUTH_FAILED") }, 401); }
  try { return jsonResponse(await fn(safeEnv(env))); } catch (e) { const code = errCode(e, fbErr); return jsonResponse({ ok: false, code }, mapStatus && /STATE|POINTER|CONCURRENT|COLLISION|ALREADY|MISMATCH|REPLAY|STALE|EXPIRED/.test(code) ? 409 : mapStatus ? 400 : 500); }
}
/** OPTIONS_SEALED_READY via compact options-coverage metadata first (no full JSON.parse of option shards on /health). */
async function swedenHealthFlag(env: V342Env): Promise<string> {
  try {
    const view = await pinPublicSnapshot(safeEnv(env)); if (view.integrity !== "sealed") return "PAUSED";
    if (view.hasSealedObject?.(OPTIONS_COVERAGE_KEY)) {
      const cov = await view.json<Record<string, unknown>>([OPTIONS_COVERAGE_KEY]);
      if (!v342OriginalOptionsSourceStatus(cov).fresh) return "PAUSED";
      if (Array.isArray(cov?.observed)) return cov.observed.some((g: unknown) => isRecord(g) && (g.jurisdiction === "SE" || g.venue === "NASDAQ_STOCKHOLM_OPTIONS")) ? "OPTIONS_SEALED_READY" : "OPTIONS_SEALED_NO_SWEDEN_ROWS";
    }
    const txt = await view.text([OPTIONS_SHARD_KEYS[0]]); if (!txt) return "PAUSED";
    const hdr = sealedHeader(txt, "v213-options-v2", "options");
    if (!v342OriginalOptionsSourceStatus(hdr ? { generated_at: hdr.generated_at } : null).fresh) return "PAUSED";
    const hasSt = (s: string | null) => s !== null && /"[^"]+\.ST"\s*:/.test(s);
    if (hasSt(txt)) return "OPTIONS_SEALED_READY";
    const shards = OPTIONS_SHARD_KEYS.slice(1).filter(k => view.hasSealedObject?.(k));
    return (await Promise.all(shards.map(k => view.text([k])))).some(hasSt) ? "OPTIONS_SEALED_READY" : "OPTIONS_SEALED_NO_SWEDEN_ROWS";
  } catch { return "PAUSED"; }
}
export default {
  async fetch(request: Request, env: V342Env, ctx: ExecutionContext): Promise<Response> {
    const { pathname } = new URL(request.url);
    if (pathname === "/health" && request.method === "GET") return jsonResponse({ ok: true, service: "investor-intelligence-v342-sec-only", product_version: "6.1.0", owner_only: lineAccessMode(env) === "owner_only", line_access_mode: lineAccessMode(env),
      friend_queue_configured: friendGateConfigured(env), ai_required: false, free_form_qa_enabled: false, source_method: "SEC_10K_ACC_BOUND_NO_QUOTE", sec_screened_universe: "GLOBAL_DYNAMIC_SERENITY_UNIVERSE", options_card_code: "FROZEN_B8_2_UNCHANGED", options_source_staleness: "CHECKED_ON_EACH_QUERY",
      global_live_lookup: liveEnabled(env) ? "EDGE_CACHED_PUBLIC_DELAYED" : "DISABLED", sweden: await swedenHealthFlag(env), broadcast_enabled: envBool(env.V21_SCHEDULED_PUSH_ENABLED, false), scheduled_push_enabled: envBool(env.V21_SCHEDULED_PUSH_ENABLED, false), global_live_enabled: liveEnabled(env), lazy_key_taifex_eod: true,
      runtime_publication_supported: true,
      release_requires_separate_operator_acceptance: true });
    if (pathname.startsWith("/v213/admin/free-relay-")) return jsonResponse({ ok: false, code: "V342_FREE_RELAY_DISABLED" }, 410);
    if (request.method === "POST" && (pathname === "/v213/admin/test-push" || pathname === "/v21/admin/test-push")) return runAdminPost(request, env, e => broadcastV342Sec(e, "test"), "V213_TEST_PUSH_FAILED", true);
    if (request.method === "POST" && pathname === "/v213/admin/render-check") return runAdminPost(request, env, renderCheckV346, "V213_RENDER_CHECK_FAILED");
    return handleV342Line(request, safeEnv(env), ctx);
  },
  async scheduled(controller: ScheduledController, env: V342Env, ctx: ExecutionContext): Promise<void> { ctx.waitUntil(scheduledV342Sec(safeEnv(env), controller.cron, controller.scheduledTime).then(() => undefined)); },
} satisfies ExportedHandler<V342Env>;
