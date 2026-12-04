import { helpText, parseQuery, type ParsedQuery } from "../core";
import { replyMessages, type LineOutboundMessage } from "../line-messages";
import { claimEvent, completeEvent, eventIsFresh, rateLimit, releaseEvent, replyText, verifyLineSignature, type LineEnv, type LineEvent, type LineTextMessage } from "../line";
import { manualOptionQuoteAnswer } from "../manual-options";
import type { QaEnv } from "../qa";
import { deriveTenantId, tenantHashSecret, tenantSecretsConfigured, timingSafeEqual, type LineSourceIdentity } from "../security";
import { deleteTenantData } from "../storage";
import { authenticateV21AdminRequest, type V21AdminEnv } from "../v21/admin";
import type { V21LinePushEnv } from "../v21/line-push";
import { isOwnerTenant, ownerPairingStatus, removeOwnerPairing, storeOwnerPairing } from "../v21/owner-storage";
import { classifyLineRequest, decideLineAccess, friendDeleteReply, lineAccessMode, resolveOwnerState, FRIEND_EDUCATION_SENTENCE, FRIEND_KV_ACTION_LIMIT_REPLY, FRIEND_RATE_REPLY, FRIEND_SERVICE_BUSY_REPLY, OWNER_ONLY_REPLY, type LineAccessContext, type LineRequestClass } from "../v211/line-access";
import { gateAdmit, type FriendQaGateEnv } from "./friend-qa-gate";
import { scopePublicSnapshot } from "./public-snapshot";
import { edgeReadiness, servingVersion, type VersionEnv } from "./readiness";
import { v342LegacyOptionsAnswer } from "./v342-options-legacy";
import { guardedV342FriendDeletion } from "./v342-friend-write-budget";
import { V342_HELP_TEXT, V342_NO_FREE_FORM_REPLY } from "./v342-sec-growth";
import { V352_FREE_FORM_REPLY } from "./v352-ux";
import { HEX64_RE, envBool, jsonResponse, numClamp, parseJson, sha256Hex, utf8Bytes } from "./shared-kit";
export const V342_SEC_CORE = Symbol("v342.sec-only-signed-source-report");
export interface V211Env extends QaEnv, LineEnv, V21AdminEnv, V21LinePushEnv, FriendQaGateEnv {
  V352_UX?: string; V213_LINE_ACCESS_MODE?: string; V342_SEC_ONLY_MODE?: string; V342_OFFLINE_PREVIEW_ONLY?: string;
  [V342_SEC_CORE]?: (env: V211Env, query: ParsedQuery) => Promise<LineOutboundMessage[] | string | null>; V21_OWNER_PAIRING_ENABLED?: string; V21_OWNER_PAIRING_CODE_HASH?: string; V21_MAX_WEBHOOK_BODY_BYTES?: string;
}
const HELP_SHARED = ["Top 20 依已通過驗收的報告展示；完整數據報告／深入分析須另經當輪資料與發布驗收，未就緒時不以摘要或模型文字代替。", "Serenity 是主要研究視角；Aschenbrenner 僅作背景，不加分或限制研究產業。來源目錄不代表已取用或已有獨立證據。"];
const v211HelpText = () => ["Investor Intelligence v4.0.0 全球無國界動態公開研究。", "你可以問：", "• Top20（全球股票每日動態 20 檔成長研究，嚴格套用 Serenity 標準）", "• NVDA / 2330.TW / Top20 公司 NVDA（個股深度財報、成長與風險門檻分析）",
  "• 宏觀產業分析 / 當輪產業分布 / 選單", "• NVDA 每月期權 / 期權（延遲公開期權或歷史波動率推估）", "• 最新報告 / 系統狀態 / 通知狀態", "全球動態觀察池依已封存公開財報與交易流動性產出，報價為日收盤、非即時，不提供價格預測、非目標價、不自動下單。"].join("\n");
const lineHelpText = () => [helpText(), "", v211HelpText(), "", "通知：輸入「通知狀態」查詢配對；配對不代表推送已上線。排程啟用、當輪資料／發布驗收、免費額度及送達狀態須分別確認。", ...HELP_SHARED].join("\n");
const friendHelpText = () => [helpText(), "", v211HelpText().replace("• 最新報告 / 系統狀態 / 通知狀態", "• 最新報告 / 系統狀態"), "", ...HELP_SHARED, FRIEND_EDUCATION_SENTENCE].join("\n");
const sourceFromEvent = (e: LineEvent): LineSourceIdentity | null => e.source && ["user", "group", "room"].includes(e.source.type) ? e.source : null;
const eventText = (e: LineEvent): string | null => e.type === "message" && e.message?.type === "text" ? String((e.message as LineTextMessage).text ?? "") : e.type === "postback" ? (e.postback?.data ?? null) : null;
const pairingCodeValid = async (env: V211Env, code: string) => { const expected = (env.V21_OWNER_PAIRING_CODE_HASH ?? "").trim().toLowerCase(); return envBool(env.V21_OWNER_PAIRING_ENABLED) && HEX64_RE.test(expected) && timingSafeEqual(await sha256Hex(code), expected); };
async function processPairing(env: V211Env, event: LineEvent, source: LineSourceIdentity, tenantId: string, text: string): Promise<boolean> {
  const match = text.normalize("NFKC").trim().match(/^(?:配對|配对|pair)\s+([A-Za-z0-9_-]{8,80})$/i); if (!match) return false;
  if (!event.replyToken || source.type !== "user" || !source.userId) return true;
  if (await ownerPairingStatus(env)) { if (await isOwnerTenant(env, tenantId)) await replyText(env, event.replyToken, "通知擁有者已完成配對。若要更換，先輸入「取消配對」。"); return true; }
  if (!(await rateLimit(env, tenantId, "v21_owner_pairing"))) return true;
  if (await env.EPHEMERAL_SECURITY_CACHE.get("v21:owner-pairing-code-used")) { await replyText(env, event.replyToken, "一次性配對碼已使用。請在本機重新產生配對碼。"); return true; }
  if (!(await pairingCodeValid(env, match[1] ?? ""))) { await replyText(env, event.replyToken, "配對碼無效或已停用。"); return true; }
  await storeOwnerPairing(env, tenantId, source.userId); await env.EPHEMERAL_SECURITY_CACHE.put("v21:owner-pairing-code-used", "used");
  await replyText(env, event.replyToken, "通知已安全配對。公開 Top 20 會在每天 08:00 與 21:00（Asia/Taipei）通過 freshness gate 後推送。"); return true;
}
const replyFriendAdmitFailure = async (env: V211Env, token: string, reason: "duplicate" | "rate" | "rate_kv" | "unavailable") => { if (reason !== "duplicate") await replyText(env, token, reason === "rate" ? FRIEND_RATE_REPLY : reason === "rate_kv" ? FRIEND_KV_ACTION_LIMIT_REPLY : FRIEND_SERVICE_BUSY_REPLY); };
const sendReply = (env: V211Env, token: string, res: LineOutboundMessage[] | string) => typeof res === "string" ? replyText(env, token, res) : replyMessages(env, token, res);
export async function processAuthorizedLineEvent(env: V211Env, _ctx: ExecutionContext, event: LineEvent, tenantId: string, access?: LineAccessContext): Promise<void> {
  const friend = access !== undefined && access.ownerState !== "owner";
  if (event.type === "follow") {
    if (!event.replyToken) return; if (!friend) { await replyText(env, event.replyToken, lineHelpText()); return; }
    const admitted = await gateAdmit(env, tenantId, event.webhookEventId, "follow"); return admitted.ok ? replyText(env, event.replyToken, friendHelpText()) : replyFriendAdmitFailure(env, event.replyToken, admitted.reason);
  }
  const text = eventText(event); if (!text || !event.replyToken) return; const normalized = text.normalize("NFKC").trim();
  if (friend) {
    const cls: LineRequestClass = classifyLineRequest(event.type, text);
    if (access.ownerState === "lookup_failed" && (cls.kind === "delete_data" || cls.kind === "memory")) { await replyText(env, event.replyToken, FRIEND_SERVICE_BUSY_REPLY); return; }
    const admitted = await gateAdmit(env, tenantId, event.webhookEventId, cls.kind === "delete_data" || cls.kind === "memory" ? "kv_write" : "public");
    if (!admitted.ok) return replyFriendAdmitFailure(env, event.replyToken, admitted.reason); if (cls.scope === "OWNER_ONLY") { await replyText(env, event.replyToken, OWNER_ONLY_REPLY); return; }
  }
  if (!friend && /^(?:取消配對|取消配对|unpair)$/i.test(normalized)) { await removeOwnerPairing(env, tenantId); await replyText(env, event.replyToken, "排程通知配對已取消。重新配對必須在本機產生新的單次配對碼。"); return; }
  if (!friend && /^(?:通知狀態|通知状态|notification status)$/i.test(normalized)) { const paired = access ? true : await isOwnerTenant(env, tenantId); await replyText(env, event.replyToken, paired ? "通知狀態：PAIRED（已配對）。本指令只確認配對；不代表排程已啟用、資料已通過發布驗收或 LINE 已送達。" : "通知狀態：NOT_PAIRED。"); return; }
  const query = parseQuery(text); if (!friend && !(await rateLimit(env, tenantId, query.intent))) { await replyText(env, event.replyToken, "請求過於頻繁，請稍後再試。"); return; }
  const manualOption = manualOptionQuoteAnswer(text); if (manualOption !== null) { await replyText(env, event.replyToken, manualOption); return; }
  if (query.intent === "delete_data") {
    if (friend) { const g = await guardedV342FriendDeletion(env, tenantId); await replyText(env, event.replyToken, g.ok ? friendDeleteReply(g.deleted) : FRIEND_SERVICE_BUSY_REPLY); return; }
    await removeOwnerPairing(env, tenantId); await replyText(env, event.replyToken, `你的 tenant-scoped 對話／工作與通知配對資料已刪除（${await deleteTenantData(env, tenantId)} 個項目）。重新啟用通知需要本機產生新的單次配對碼。`); return;
  }
  env = scopePublicSnapshot(env, friend ? "friend" : "owner");
  if ((query.intent === "help" || /^(?:說明|帮助|help)$/i.test(query.normalized)) && !/^(?:選單|菜单|menu)$/i.test(query.normalized)) { await replyText(env, event.replyToken, V342_HELP_TEXT); return; }
  const answer = (await env[V342_SEC_CORE]?.(env, query)) ?? (await v342LegacyOptionsAnswer(env, query));
  if (answer != null) { await sendReply(env, event.replyToken, answer); return; }
  await replyText(env, event.replyToken, env.V352_UX === "1" ? V352_FREE_FORM_REPLY : V342_NO_FREE_FORM_REPLY);
}
const runClaimed = async (env: V211Env, event: LineEvent, run: () => Promise<void>) => { if (!(await claimEvent(env, event.webhookEventId))) return; try { await run(); await completeEvent(env, event.webhookEventId); } catch (e) { await releaseEvent(env, event.webhookEventId); throw e; } };
async function processLineEvent(env: V211Env, ctx: ExecutionContext, event: LineEvent): Promise<void> {
  if (!eventIsFresh(event, env)) return; const source = sourceFromEvent(event); if (!source || source.type !== "user" || !tenantSecretsConfigured(env)) return;
  const tenantId = await deriveTenantId(source, tenantHashSecret(env)), text = eventText(event), pairingReq = Boolean(text?.normalize("NFKC").trim().match(/^(?:配對|配对|pair)\s+/i));
  if (lineAccessMode(env) === "all_friends") {
    const ownerState = await resolveOwnerState(env, tenantId), cls = classifyLineRequest(event.type, text);
    if (decideLineAccess("all_friends", ownerState, source.type, cls) === "deny_silent") return;
    const access: LineAccessContext = { mode: "all_friends", ownerState };
    if (ownerState !== "owner" && cls.kind === "pairing") { let paired = true; try { paired = await ownerPairingStatus(env); } catch { paired = true; } if (paired) return; }
    if (ownerState === "owner" || cls.kind === "pairing") { await runClaimed(env, event, async () => { if (pairingReq && text && (await processPairing(env, event, source, tenantId, text))) return; if (ownerState === "owner") await processAuthorizedLineEvent(env, ctx, event, tenantId, access); }); return; }
    await processAuthorizedLineEvent(env, ctx, event, tenantId, access); return;
  }
  const authorized = await isOwnerTenant(env, tenantId); if (!pairingReq && !authorized) return;
  await runClaimed(env, event, async () => { if (pairingReq && text && (await processPairing(env, event, source, tenantId, text))) return; if (authorized) await processAuthorizedLineEvent(env, ctx, event, tenantId); });
}
async function handleWebhook(request: Request, env: V211Env, ctx: ExecutionContext): Promise<Response> {
  const maxBytes = numClamp(env.V21_MAX_WEBHOOK_BODY_BYTES, 262144, 4096, 1_048_576, true), length = Number(request.headers.get("content-length") ?? "0");
  if ((Number.isFinite(length) && length > maxBytes)) return new Response("payload too large", { status: 413 });
  const rawBody = await request.text(); if (utf8Bytes(rawBody) > maxBytes) return new Response("payload too large", { status: 413 });
  if (!(await verifyLineSignature(rawBody, request.headers.get("x-line-signature"), env.LINE_CHANNEL_SECRET))) return new Response("invalid signature", { status: 401 });
  const payload = parseJson(rawBody) as { events?: LineEvent[] } | null; if (!payload) return new Response("invalid JSON", { status: 400 });
  const events = Array.isArray(payload.events) ? payload.events : []; if (events.length > 20) return new Response("too many events", { status: 413 });
  for (const event of events) ctx.waitUntil(processLineEvent(env, ctx, event).catch(e => console.error("V212_LINE_EVENT_FAILED", e instanceof Error ? (/^LINE_[A-Z0-9_]{1,40}/.exec(e.message)?.[0] ?? e.name) : "UNKNOWN")));
  return new Response("OK");
}
async function handleAdmin(request: Request, env: V211Env, pathname: string): Promise<Response> {
  try { await authenticateV21AdminRequest(request, env); return pathname === "/v21/admin/status" ? jsonResponse({ ok: true, product_version: "2.1.2", owner_paired: await ownerPairingStatus(env), public_snapshot_available: Boolean(await env.PUBLIC_CACHE.get("snapshot:current")) }) : new Response("Not found", { status: 404 }); }
  catch (e) { return jsonResponse({ ok: false, code: e instanceof Error ? e.message : "V212_ADMIN_FAILED" }, 401); }
}
type V342LineEnv = V211Env & VersionEnv & { V213_ACTIVATION_COMMIT_ENABLED?: string };
async function retiredActivation(request: Request, env: V342LineEnv, action: "commit" | "rollback" | "finalize"): Promise<Response> {
  if (action === "commit" && !envBool(env.V213_ACTIVATION_COMMIT_ENABLED)) return jsonResponse({ ok: false, code: "V213_ACTIVATION_COMMIT_DISABLED", action }, 403);
  try { await authenticateV21AdminRequest(request, env); } catch (e) { return jsonResponse({ ok: false, code: e instanceof Error ? e.message : "V213_AUTH_FAILED" }, 401); }
  return jsonResponse({ ok: false, code: "V342_ACTIVATION_RETIRED", action, worker_version: servingVersion(env) }, 410);
}
const RETIRED_ROUTES: Record<string, "rollback" | "finalize"> = { "/v213/admin/activation-rollback": "rollback", "/v213/admin/activation-finalize": "finalize" };
export async function handleV342Line(request: Request, env: V342LineEnv, ctx: ExecutionContext): Promise<Response> {
  const { pathname } = new URL(request.url);
  if (["/v21/admin/public-snapshot", "/v212/admin/top20-report", "/v213/admin/top20-report"].includes(pathname)) return jsonResponse({ ok: false, code: "V213_SEALED_PUBLICATION_REQUIRED" }, 410);
  if (pathname === "/v213/readiness") return edgeReadiness(request, env);
  if (request.method === "POST") {
    if (pathname === "/v213/admin/activation-bundle") { const v = servingVersion(env); return !v || request.headers.get("x-ii-expected-worker-version") !== v ? jsonResponse({ ok: false, code: "V213_ACTIVATION_SERVING_VERSION_MISMATCH", worker_version: v }, 409) : retiredActivation(request, env, "commit"); }
    if (RETIRED_ROUTES[pathname]) return retiredActivation(request, env, RETIRED_ROUTES[pathname]!);
    if (pathname === "/webhook") return handleWebhook(request, env, ctx);
    if (pathname.startsWith("/v21/admin/") || pathname.startsWith("/v212/admin/")) return handleAdmin(request, env, pathname);
  }
  return new Response("Not found", { status: 404 });
}