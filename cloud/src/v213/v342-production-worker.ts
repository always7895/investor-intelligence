/** v3.4.2 installed SEC-only Worker, existing LINE access mode and model-free. */
import { authenticateV21AdminRequest } from "../v21/admin";
import { handleV342Line, V342_SEC_CORE, type V211Env } from "./v342-line";
import { lineAccessMode } from "../v211/line-access";
import { friendGateConfigured } from "./friend-qa-gate";
import type { FreeRelayEnv } from "./free-relay";
import type { VersionEnv } from "./readiness";
import { v342SecLineAnswer } from "./v342-sec-growth";
import { renderCheckV346 } from "./v346-render-check";
import { broadcastV342Sec, scheduledV342Sec } from "./v342-broadcast";
import { pinPublicSnapshot } from "./public-snapshot";
import { OPTIONS_SHARD_KEYS } from "./market-observations";
import { v342OriginalOptionsSourceStatus } from "./v342-options-legacy";
import { envBool, isRecord, jsonResponse } from "./shared-kit";
export { V213BroadcastDedupe } from "./broadcast-dedupe";
export { V213FreeRelayRoute } from "./free-relay";
export { V213FriendQaGate } from "./friend-qa-gate";
type V342Env = V211Env & FreeRelayEnv & VersionEnv & { V342_OFFLINE_PREVIEW_ONLY?: string; V342_SEC_ONLY_MODE?: string; V213_COMPACT_QA_ENABLED?: string; V21_SCHEDULED_PUSH_ENABLED?: string; V213_LINE_ACCESS_MODE?: string };
const safeEnv = (env: V342Env): V342Env => ({ ...env, V342_SEC_ONLY_MODE: "true", V213_COMPACT_QA_ENABLED: "false", FREE_RELAY_ENABLED: "false", [V342_SEC_CORE]: v342SecLineAnswer });
const errCode = (e: unknown, fb: string) => (e instanceof Error ? e.message : fb), validationStatus = (code: string) => (/STATE|POINTER|CONCURRENT|COLLISION|ALREADY|MISMATCH|REPLAY|STALE|EXPIRED/.test(code) ? 409 : 400);
async function runAdminPost(request: Request, env: V342Env, fn: (safe: V342Env) => Promise<unknown>, fbErr: string, mapStatus = false): Promise<Response> {
  try { await authenticateV21AdminRequest(request, env); } catch (e) { return jsonResponse({ ok: false, code: errCode(e, "V213_AUTH_FAILED") }, 401); }
  try { return jsonResponse(await fn(safeEnv(env))); } catch (e) { const code = errCode(e, fbErr); return jsonResponse({ ok: false, code }, mapStatus ? validationStatus(code) : 500); }
}
async function swedenHealthFlag(env: V342Env): Promise<string> {
  try {
    const view = await pinPublicSnapshot(safeEnv(env)); if (view.integrity !== "sealed") return "PAUSED";
    const body = await view.json<unknown>(["v213:options:v2"]); if (!v342OriginalOptionsSourceStatus(body).fresh) return "PAUSED";
    const hasSweden = (doc: unknown) => isRecord(doc) && isRecord(doc.options) && Object.keys(doc.options).some(k => k.toUpperCase().endsWith(".ST"));
    if (hasSweden(body)) return "OPTIONS_SEALED_QUOTES_PAUSED";
    const extraKeys = OPTIONS_SHARD_KEYS.slice(1).filter(key => typeof view.hasSealedObject === "function" && view.hasSealedObject(key));
    return (await Promise.all(extraKeys.map(key => view.json<unknown>([key])))).some(hasSweden) ? "OPTIONS_SEALED_QUOTES_PAUSED" : "OPTIONS_SEALED_NO_SWEDEN_ROWS";
  } catch { return "PAUSED"; }
}
export default {
  async fetch(request: Request, env: V342Env, ctx: ExecutionContext): Promise<Response> {
    const { pathname } = new URL(request.url);
    if (pathname === "/health" && request.method === "GET") return jsonResponse({
      ok: true, service: "investor-intelligence-v342-sec-only", product_version: "4.0.0", owner_only: lineAccessMode(env) === "owner_only", line_access_mode: lineAccessMode(env),
      friend_queue_configured: friendGateConfigured(env), ai_required: false, free_form_qa_enabled: false, source_method: "SEC_10K_ACC_BOUND_NO_QUOTE",
      sec_screened_universe: "FROZEN_13_LAYER_SEC_COHORT", options_card_code: "FROZEN_B8_2_UNCHANGED", options_source_staleness: "CHECKED_ON_EACH_QUERY",
      sweden: await swedenHealthFlag(env), broadcast_enabled: envBool(env.V21_SCHEDULED_PUSH_ENABLED), runtime_publication_supported: true, release_requires_separate_operator_acceptance: true,
    });
    if (pathname.startsWith("/v213/admin/free-relay-")) return jsonResponse({ ok: false, code: "V342_FREE_RELAY_DISABLED" }, 410);
    if (request.method === "POST" && ["/v213/admin/test-push", "/v21/admin/test-push"].includes(pathname)) return runAdminPost(request, env, e => broadcastV342Sec(e, "test"), "V213_TEST_PUSH_FAILED", true);
    if (request.method === "POST" && pathname === "/v213/admin/render-check") return runAdminPost(request, env, renderCheckV346, "V213_RENDER_CHECK_FAILED");
    return handleV342Line(request, safeEnv(env), ctx);
  },
  async scheduled(controller: ScheduledController, env: V342Env, ctx: ExecutionContext): Promise<void> { ctx.waitUntil(scheduledV342Sec(safeEnv(env), controller.cron, controller.scheduledTime).then(() => undefined)); },
} satisfies ExportedHandler<V342Env>;