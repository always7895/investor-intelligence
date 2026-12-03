/** v3.8.0 compact v342 LINE Worker core: webhook HMAC verification, owner/all-friends admission, owner pairing and the
 * SEC-only answer dispatch. Extracted unchanged from the retired v2.1.1 owner Worker (v211/worker.ts) and the v2.1.3
 * production wrapper (production-worker.ts): only the paths the v342 SEC-only entrypoint can reach are kept. No model,
 * no general Q&A lane, no legacy Top20 renderer. */
import { helpText, parseQuery, type ParsedQuery } from "../core";
import { replyMessages, type LineOutboundMessage } from "../line-messages";
import {
  claimEvent,
  completeEvent,
  eventIsFresh,
  rateLimit,
  releaseEvent,
  replyText,
  verifyLineSignature,
  type LineEnv,
  type LineEvent,
  type LineTextMessage,
} from "../line";
import { manualOptionQuoteAnswer } from "../manual-options";
import type { QaEnv } from "../qa";
import { deriveTenantId, tenantHashSecret, tenantSecretsConfigured, timingSafeEqual, type LineSourceIdentity } from "../security";
import { deleteTenantData } from "../storage";
import { authenticateV21AdminRequest, type V21AdminEnv } from "../v21/admin";
import type { V21LinePushEnv } from "../v21/line-push";
import { isOwnerTenant, ownerPairingStatus, removeOwnerPairing, storeOwnerPairing } from "../v21/owner-storage";
import {
  classifyLineRequest,
  decideLineAccess,
  friendDeleteReply,
  lineAccessMode,
  resolveOwnerState,
  FRIEND_EDUCATION_SENTENCE,
  FRIEND_KV_ACTION_LIMIT_REPLY,
  FRIEND_RATE_REPLY,
  FRIEND_SERVICE_BUSY_REPLY,
  OWNER_ONLY_REPLY,
  type LineAccessContext,
  type LineRequestClass,
} from "../v211/line-access";
import { gateAdmit, type FriendQaGateEnv } from "./friend-qa-gate";
import { scopePublicSnapshot } from "./public-snapshot";
import { edgeReadiness, servingVersion, type VersionEnv } from "./readiness";
import { v342LegacyOptionsAnswer } from "./v342-options-legacy";
import { guardedV342FriendDeletion } from "./v342-friend-write-budget";
import { V342_HELP_TEXT, V342_NO_FREE_FORM_REPLY } from "./v342-sec-growth";
import { V352_FREE_FORM_REPLY } from "./v352-ux";

// Internal dependency injection only; a config string cannot install a handler.
export const V342_SEC_CORE = Symbol("v342.sec-only-signed-source-report");

export interface V211Env extends QaEnv, LineEnv, V21AdminEnv, V21LinePushEnv, FriendQaGateEnv {
  /** "1" selects the v3.5.2 card design and the plain-Chinese free-text reply; unset or anything else keeps v3.5.1. */
  V352_UX?: string;
  /** Exactly "all_friends" opens public features to every direct-chat friend; anything else is owner-only. */
  V213_LINE_ACCESS_MODE?: string;
  V342_SEC_ONLY_MODE?: string;
  V342_OFFLINE_PREVIEW_ONLY?: string;
  [V342_SEC_CORE]?: (env: V211Env, query: ParsedQuery) => Promise<LineOutboundMessage[] | string | null>;
  V21_OWNER_PAIRING_ENABLED?: string;
  V21_OWNER_PAIRING_CODE_HASH?: string;
  V21_MAX_WEBHOOK_BODY_BYTES?: string;
}

function envBool(value: string | undefined): boolean {
  return ["1", "true", "yes", "on"].includes((value ?? "").trim().toLowerCase());
}

function jsonResponse(value: unknown, status = 200): Response {
  return new Response(JSON.stringify(value), {
    status,
    headers: {
      "content-type": "application/json; charset=utf-8",
      "cache-control": "no-store",
      "x-content-type-options": "nosniff",
    },
  });
}

/** The v3.8.0 research help block shown on follow. */
function v211HelpText(): string {
  return [
    "Investor Intelligence v3.8.0 全球動態公開研究。",
    "你可以問：",
    "• Top20（全球股票每日動態 20 檔成長研究，嚴格套用 Serenity 標準）",
    "• NVDA / 2330.TW / Top20 公司 NVDA（個股深度財報、成長與風險門檻分析）",
    "• 宏觀產業分析 / 當輪產業分布 / 選單",
    "• NVDA 每月期權 / 期權（延遲公開期權或歷史波動率推估）",
    "• 最新報告 / 系統狀態 / 通知狀態",
    "全球動態觀察池依已封存公開財報與交易流動性產出，報價為日收盤、非即時，不提供價格預測、非目標價、不自動下單。",
  ].join("\n");
}

function lineHelpText(): string {
  return [
    helpText(),
    "",
    v211HelpText(),
    "",
    "通知：輸入「通知狀態」查詢配對；配對不代表推送已上線。排程啟用、當輪資料／發布驗收、免費額度及送達狀態須分別確認。",
    "Top 20 依已通過驗收的報告展示；完整數據報告／深入分析須另經當輪資料與發布驗收，未就緒時不以摘要或模型文字代替。",
    "Serenity 是主要研究視角；Aschenbrenner 僅作背景，不加分或限制研究產業。來源目錄不代表已取用或已有獨立證據。",
  ].join("\n");
}

/** Follow greeting and help for non-owners: no notification line (push and pairing are owner-only). */
function friendHelpText(): string {
  return [
    helpText(),
    "",
    v211HelpText().replace("• 最新報告 / 系統狀態 / 通知狀態", "• 最新報告 / 系統狀態"),
    "",
    "Top 20 依已通過驗收的報告展示；完整數據報告／深入分析須另經當輪資料與發布驗收，未就緒時不以摘要或模型文字代替。",
    "Serenity 是主要研究視角；Aschenbrenner 僅作背景，不加分或限制研究產業。來源目錄不代表已取用或已有獨立證據。",
    FRIEND_EDUCATION_SENTENCE,
  ].join("\n");
}

function sourceFromEvent(event: LineEvent): LineSourceIdentity | null {
  const source = event.source;
  if (!source || !["user", "group", "room"].includes(source.type)) return null;
  return source;
}

function eventText(event: LineEvent): string | null {
  if (event.type === "message" && event.message?.type === "text") {
    return String((event.message as LineTextMessage).text ?? "");
  }
  if (event.type === "postback") return event.postback?.data ?? null;
  return null;
}

async function sha256(value: string): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(value));
  return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
}

async function pairingCodeValid(env: V211Env, code: string): Promise<boolean> {
  const expected = (env.V21_OWNER_PAIRING_CODE_HASH ?? "").trim().toLowerCase();
  return (
    envBool(env.V21_OWNER_PAIRING_ENABLED) &&
    /^[0-9a-f]{64}$/.test(expected) &&
    timingSafeEqual(await sha256(code), expected)
  );
}

async function processPairing(
  env: V211Env,
  event: LineEvent,
  source: LineSourceIdentity,
  tenantId: string,
  text: string,
): Promise<boolean> {
  const match = text.normalize("NFKC").trim().match(/^(?:配對|配对|pair)\s+([A-Za-z0-9_-]{8,80})$/i);
  if (!match) return false;
  if (!event.replyToken || source.type !== "user" || !source.userId) return true;
  if (await ownerPairingStatus(env)) {
    if (await isOwnerTenant(env, tenantId)) {
      await replyText(env, event.replyToken, "通知擁有者已完成配對。若要更換，先輸入「取消配對」。");
    }
    return true;
  }
  if (!(await rateLimit(env, tenantId, "v21_owner_pairing"))) return true;
  if (await env.EPHEMERAL_SECURITY_CACHE.get("v21:owner-pairing-code-used")) {
    await replyText(env, event.replyToken, "一次性配對碼已使用。請在本機重新產生配對碼。");
    return true;
  }
  if (!(await pairingCodeValid(env, match[1] ?? ""))) {
    await replyText(env, event.replyToken, "配對碼無效或已停用。");
    return true;
  }
  await storeOwnerPairing(env, tenantId, source.userId);
  await env.EPHEMERAL_SECURITY_CACHE.put("v21:owner-pairing-code-used", "used");
  await replyText(
    env,
    event.replyToken,
    "通知已安全配對。公開 Top 20 會在每天 08:00 與 21:00（Asia/Taipei）通過 freshness gate 後推送。",
  );
  return true;
}

async function replyFriendAdmitFailure(
  env: V211Env,
  replyToken: string,
  reason: "duplicate" | "rate" | "rate_kv" | "unavailable",
): Promise<void> {
  if (reason === "duplicate") return;
  await replyText(
    env,
    replyToken,
    reason === "rate"
      ? FRIEND_RATE_REPLY
      : reason === "rate_kv"
        ? FRIEND_KV_ACTION_LIMIT_REPLY
        : FRIEND_SERVICE_BUSY_REPLY,
  );
}

/** One authorized LINE event on the SEC-only path. Without `access` this is the owner-only path. A friend is a non-owner
 * that the all_friends mode admitted: public features and own-data commands, nothing owner-coupled. */
export async function processAuthorizedLineEvent(
  env: V211Env,
  _ctx: ExecutionContext,
  event: LineEvent,
  tenantId: string,
  access?: LineAccessContext,
): Promise<void> {
  const friend = access !== undefined && access.ownerState !== "owner";
  if (event.type === "follow") {
    if (friend) {
      if (!event.replyToken) return;
      const admitted = await gateAdmit(env, tenantId, event.webhookEventId, "follow");
      if (!admitted.ok) return replyFriendAdmitFailure(env, event.replyToken, admitted.reason);
      await replyText(env, event.replyToken, friendHelpText());
      return;
    }
    if (event.replyToken) await replyText(env, event.replyToken, lineHelpText());
    return;
  }

  const text = eventText(event);
  if (!text || !event.replyToken) return;
  const normalized = text.normalize("NFKC").trim();
  if (friend) {
    const cls: LineRequestClass = classifyLineRequest(event.type, text);
    // A failed owner lookup may hide the real owner: data commands must not delete or rotate anything then.
    if (access.ownerState === "lookup_failed" && (cls.kind === "delete_data" || cls.kind === "memory")) {
      await replyText(env, event.replyToken, FRIEND_SERVICE_BUSY_REPLY);
      return;
    }
    const admitted = await gateAdmit(
      env,
      tenantId,
      event.webhookEventId,
      cls.kind === "delete_data" || cls.kind === "memory" ? "kv_write" : "public",
    );
    if (!admitted.ok) return replyFriendAdmitFailure(env, event.replyToken, admitted.reason);
    if (cls.scope === "OWNER_ONLY") {
      // One neutral text, identical whether or not an owner exists; nothing is read or written.
      await replyText(env, event.replyToken, OWNER_ONLY_REPLY);
      return;
    }
  }
  if (!friend && /^(?:取消配對|取消配对|unpair)$/i.test(normalized)) {
    await removeOwnerPairing(env, tenantId);
    await replyText(env, event.replyToken, "排程通知配對已取消。重新配對必須在本機產生新的單次配對碼。");
    return;
  }
  if (!friend && /^(?:通知狀態|通知状态|notification status)$/i.test(normalized)) {
    await replyText(
      env,
      event.replyToken,
      (access ? true : await isOwnerTenant(env, tenantId))
        ? "通知狀態：PAIRED（已配對）。本指令只確認配對；不代表排程已啟用、資料已通過發布驗收或 LINE 已送達。"
        : "通知狀態：NOT_PAIRED。",
    );
    return;
  }

  const query = parseQuery(text);
  // Friend traffic is metered in the Durable Object (admit above), never with KV writes.
  if (!friend && !(await rateLimit(env, tenantId, query.intent))) {
    await replyText(env, event.replyToken, "請求過於頻繁，請稍後再試。");
    return;
  }

  const manualOption = manualOptionQuoteAnswer(text);
  if (manualOption !== null) {
    await replyText(env, event.replyToken, manualOption);
    return;
  }

  if (query.intent === "delete_data" && friend) {
    // B8.2 own-tenant deletion, globally accounted for its writer-side KV mutations before any write.
    const guarded = await guardedV342FriendDeletion(env, tenantId);
    await replyText(env, event.replyToken, guarded.ok ? friendDeleteReply(guarded.deleted) : FRIEND_SERVICE_BUSY_REPLY);
    return;
  }
  if (query.intent === "delete_data") {
    await removeOwnerPairing(env, tenantId);
    const deleted = await deleteTenantData(env, tenantId);
    await replyText(
      env,
      event.replyToken,
      `你的 tenant-scoped 對話／工作與通知配對資料已刪除（${deleted} 個項目）。重新啟用通知需要本機產生新的單次配對碼。`,
    );
    return;
  }

  // One lazy public view for this authorized question. Never memoize on the Worker env shared by other events.
  env = scopePublicSnapshot(env, friend ? "friend" : "owner");

  // B36 R1: the cryptographically sealed SEC-only reader runs first; the original option renderer follows.
  // 選單/menu answers with the v342 function-menu card (through V342_SEC_CORE); every other help word keeps the help text.
  if ((query.intent === "help" || /^(?:說明|帮助|help)$/i.test(query.normalized)) && !/^(?:選單|菜单|menu)$/i.test(query.normalized)) {
    await replyText(env, event.replyToken, V342_HELP_TEXT);
    return;
  }
  const sec = await env[V342_SEC_CORE]?.(env, query);
  if (sec != null) {
    if (typeof sec === "string") await replyText(env, event.replyToken, sec);
    else await replyMessages(env, event.replyToken, sec);
    return;
  }
  const options = await v342LegacyOptionsAnswer(env, query);
  if (options != null) {
    if (typeof options === "string") await replyText(env, event.replyToken, options);
    else await replyMessages(env, event.replyToken, options);
    return;
  }
  await replyText(env, event.replyToken, env.V352_UX === "1" ? V352_FREE_FORM_REPLY : V342_NO_FREE_FORM_REPLY);
}

/** all_friends: the owner and the pairing enrolment keep the claim/complete KV path; every other direct-chat friend is
 * admitted without a single KV write (event dedupe and caps live in the friend gate Durable Object). */
async function processAllFriendsEvent(
  env: V211Env,
  ctx: ExecutionContext,
  event: LineEvent,
  source: LineSourceIdentity,
  tenantId: string,
  text: string | null,
  pairingRequest: boolean,
): Promise<void> {
  const ownerState = await resolveOwnerState(env, tenantId);
  const cls = classifyLineRequest(event.type, text);
  if (decideLineAccess("all_friends", ownerState, source.type, cls) === "deny_silent") return;
  const access: LineAccessContext = { mode: "all_friends", ownerState };
  if (ownerState !== "owner" && cls.kind === "pairing") {
    // Enrolment is only possible while nobody is paired; an unreadable pairing state also stays silent.
    let paired = true;
    try {
      paired = await ownerPairingStatus(env);
    } catch {
      paired = true;
    }
    if (paired) return;
  }
  if (ownerState === "owner" || cls.kind === "pairing") {
    if (!(await claimEvent(env, event.webhookEventId))) return;
    try {
      if (pairingRequest && text && (await processPairing(env, event, source, tenantId, text))) {
        await completeEvent(env, event.webhookEventId);
        return;
      }
      if (ownerState !== "owner") {
        await completeEvent(env, event.webhookEventId);
        return;
      }
      await processAuthorizedLineEvent(env, ctx, event, tenantId, access);
      await completeEvent(env, event.webhookEventId);
    } catch (error) {
      await releaseEvent(env, event.webhookEventId);
      throw error;
    }
    return;
  }
  await processAuthorizedLineEvent(env, ctx, event, tenantId, access);
}

async function processLineEvent(env: V211Env, ctx: ExecutionContext, event: LineEvent): Promise<void> {
  if (!eventIsFresh(event, env)) return;
  const source = sourceFromEvent(event);
  if (!source || source.type !== "user" || !tenantSecretsConfigured(env)) return;

  const tenantId = await deriveTenantId(source, tenantHashSecret(env));
  const text = eventText(event);
  const pairingRequest = Boolean(text?.normalize("NFKC").trim().match(/^(?:配對|配对|pair)\s+/i));
  if (lineAccessMode(env) === "all_friends") {
    await processAllFriendsEvent(env, ctx, event, source, tenantId, text, pairingRequest);
    return;
  }
  const authorized = await isOwnerTenant(env, tenantId);
  if (!pairingRequest && !authorized) return;
  if (!(await claimEvent(env, event.webhookEventId))) return;

  try {
    if (pairingRequest && text && (await processPairing(env, event, source, tenantId, text))) {
      await completeEvent(env, event.webhookEventId);
      return;
    }
    if (!authorized) {
      await completeEvent(env, event.webhookEventId);
      return;
    }
    await processAuthorizedLineEvent(env, ctx, event, tenantId);
    await completeEvent(env, event.webhookEventId);
  } catch (error) {
    await releaseEvent(env, event.webhookEventId);
    throw error;
  }
}

async function handleWebhook(request: Request, env: V211Env, ctx: ExecutionContext): Promise<Response> {
  const maxBytes = Math.max(4096, Math.min(1_048_576, Number(env.V21_MAX_WEBHOOK_BODY_BYTES ?? "262144") || 262144));
  const length = Number(request.headers.get("content-length") ?? "0");
  if (Number.isFinite(length) && length > maxBytes) return new Response("payload too large", { status: 413 });
  const rawBody = await request.text();
  if (new TextEncoder().encode(rawBody).length > maxBytes) return new Response("payload too large", { status: 413 });
  if (!(await verifyLineSignature(rawBody, request.headers.get("x-line-signature"), env.LINE_CHANNEL_SECRET))) {
    return new Response("invalid signature", { status: 401 });
  }

  let payload: { events?: LineEvent[] };
  try {
    payload = JSON.parse(rawBody) as { events?: LineEvent[] };
  } catch {
    return new Response("invalid JSON", { status: 400 });
  }
  const events = Array.isArray(payload.events) ? payload.events : [];
  if (events.length > 20) return new Response("too many events", { status: 413 });
  for (const event of events) {
    ctx.waitUntil(
      processLineEvent(env, ctx, event).catch((error) => {
        console.error("V212_LINE_EVENT_FAILED", error instanceof Error ? error.name : "UNKNOWN");
      }),
    );
  }
  return new Response("OK");
}

/** Signed v2.1 admin routes the v342 Worker still serves: authentication (HMAC/time/body/one-use nonce) always runs
 * first; only the read-only pairing status remains. */
async function handleAdmin(request: Request, env: V211Env, pathname: string): Promise<Response> {
  try {
    await authenticateV21AdminRequest(request, env);
    if (pathname === "/v21/admin/status") {
      const pointer = await env.PUBLIC_CACHE.get("snapshot:current");
      return jsonResponse({
        ok: true,
        product_version: "2.1.2",
        owner_paired: await ownerPairingStatus(env),
        public_snapshot_available: Boolean(pointer),
      });
    }
    return new Response("Not found", { status: 404 });
  } catch (error) {
    return jsonResponse({ ok: false, code: error instanceof Error ? error.message : "V212_ADMIN_FAILED" }, 401);
  }
}

type V342LineEnv = V211Env & VersionEnv & { V213_ACTIVATION_COMMIT_ENABLED?: string };

/** The retired v2.1.3 activation transaction (superseded by the v342 runtime publication): every precondition and the
 * signed-admin authentication keep their original order and status codes; an authenticated call changes nothing. */
async function retiredActivation(request: Request, env: V342LineEnv, action: "commit" | "rollback" | "finalize"): Promise<Response> {
  if (action === "commit" && String(env.V213_ACTIVATION_COMMIT_ENABLED ?? "false").toLowerCase() !== "true") {
    return jsonResponse({ ok: false, code: "V213_ACTIVATION_COMMIT_DISABLED", action }, 403);
  }
  try {
    await authenticateV21AdminRequest(request, env);
  } catch (error) {
    return jsonResponse({ ok: false, code: error instanceof Error ? error.message : "V213_AUTH_FAILED" }, 401);
  }
  return jsonResponse({ ok: false, code: "V342_ACTIVATION_RETIRED", action, worker_version: servingVersion(env) }, 410);
}

/** Every request the v342 entrypoint does not answer itself: retired writes, readiness, activation, webhook and admin. */
export async function handleV342Line(request: Request, env: V342LineEnv, ctx: ExecutionContext): Promise<Response> {
  const url = new URL(request.url);
  // Legacy single-object writes could replace sealed pointers: retired before authentication/nonce or storage access.
  if (["/v21/admin/public-snapshot", "/v212/admin/top20-report", "/v213/admin/top20-report"].includes(url.pathname)) {
    return jsonResponse({ ok: false, code: "V213_SEALED_PUBLICATION_REQUIRED" }, 410);
  }
  if (url.pathname === "/v213/readiness") return edgeReadiness(request, env);
  if (request.method === "POST" && url.pathname === "/v213/admin/activation-bundle") {
    // Before authentication's nonce write: stale serving code cannot commit.
    const version = servingVersion(env);
    if (!version || request.headers.get("x-ii-expected-worker-version") !== version) {
      return jsonResponse({ ok: false, code: "V213_ACTIVATION_SERVING_VERSION_MISMATCH", worker_version: version }, 409);
    }
    return retiredActivation(request, env, "commit");
  }
  if (request.method === "POST" && url.pathname === "/v213/admin/activation-rollback") return retiredActivation(request, env, "rollback");
  if (request.method === "POST" && url.pathname === "/v213/admin/activation-finalize") return retiredActivation(request, env, "finalize");
  if (request.method === "POST" && url.pathname === "/webhook") return handleWebhook(request, env, ctx);
  if (request.method === "POST" && (url.pathname.startsWith("/v21/admin/") || url.pathname.startsWith("/v212/admin/"))) {
    return handleAdmin(request, env, url.pathname);
  }
  return new Response("Not found", { status: 404 });
}
