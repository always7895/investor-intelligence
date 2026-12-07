import { assertLineMessages, claimEvent, completeEvent, eventIsFresh, rateLimit, releaseEvent, replyMessages, replyText, type LineEnv, type LineEvent, type LineOutboundMessage, type LineTextMessage } from "../line-messages";
import { manualOptionQuoteAnswer } from "./options-products";
import { HEX64_RE, R75_PUBLICATION_MODE_CONTRACT_ID, SEAL_STALE_AFTER_MS, decryptTenantJson, deriveTenantId, encryptTenantJson, envBool, hashOpaqueId, hasExactKeys, hmacSha256Hex, inInt, isFiniteNum, isRealDay, isRecord, jsonResponse, localizeLineMessages, numClamp, parseJson, parseQuery, r75PublicationModeContractHash, sha256Hex, tenantDataEncryptionKey, tenantHashSecret, tenantSecretsConfigured, timingSafeEqual, toHex, utf8Bytes, verifyLineSignature, type LineSourceIdentity, type SecurityEnv } from "./shared-kit";
import { pinPublicSnapshot, scopePublicSnapshot } from "./snapshot-seal";
import { V342_HELP_TEXT, V342_NO_FREE_FORM_REPLY, V342_RICH_MENU_ACTIONS, buildV342Top20Messages, readV342Sealed, v342SecLineAnswer } from "./v342-sec-growth";
import { V352_FREE_FORM_REPLY } from "./v352-ux";

// ================= Tenant storage: deletion epoch + encrypted owner pairing =================
export interface StorageEnv extends SecurityEnv { PUBLIC_CACHE: KVNamespace; TENANT_PRIVATE_CACHE: KVNamespace; EPHEMERAL_SECURITY_CACHE: KVNamespace; TENANT_DELETION_EPOCH_TTL_SECONDS?: string }
const EPOCH_RE = /^(?:0|[0-9a-f]{32})$/, epochKey = (t: string) => `tenant-delete-epoch:${t}`, OWNER_POINTER_KEY = "v21:owner-line:tenant", TENANT_ID_RE = /^[A-Za-z0-9_-]{43}$/, LINE_USER_ID_RE = /^U[0-9a-f]{32}$/i, targetKey = (t: string, ep: string) => `tenant:${t}:${ep}:v21:owner-line:push-target`;
export const tenantWriteEpoch = async (env: StorageEnv, tenantId: string): Promise<string> => { const v = (await env.EPHEMERAL_SECURITY_CACHE.get(epochKey(tenantId)))?.trim() || "0"; if (!EPOCH_RE.test(v)) throw new Error("TENANT_WRITE_EPOCH_INVALID"); return v; };
/** Rotating the epoch first makes any in-flight write land under a dead prefix before the listing delete. */
export const deleteTenantData = async (env: StorageEnv, tenantId: string): Promise<number> => { await env.EPHEMERAL_SECURITY_CACHE.put(epochKey(tenantId), toHex(crypto.getRandomValues(new Uint8Array(16))), { expirationTtl: numClamp(env.TENANT_DELETION_EPOCH_TTL_SECONDS, 86400, 86400, 172800) });
  const names: string[] = []; for (let cursor: string | undefined; ;) { const p = await env.TENANT_PRIVATE_CACHE.list({ prefix: `tenant:${tenantId}:`, cursor }); names.push(...p.keys.map(k => k.name)); if (p.list_complete) break; cursor = p.cursor;
  } for (const n of names) await env.TENANT_PRIVATE_CACHE.delete(n); return names.length; };
export const storeOwnerPairing = async (env: StorageEnv, tenantId: string, lineUserId: string): Promise<void> => {
  if (!TENANT_ID_RE.test(tenantId) || !LINE_USER_ID_RE.test(lineUserId)) throw new Error("V21_OWNER_PAIRING_INPUT_INVALID"); const existing = await env.TENANT_PRIVATE_CACHE.get(OWNER_POINTER_KEY); if (existing && existing !== tenantId) throw new Error("V21_OWNER_ALREADY_PAIRED");
  const epoch = await tenantWriteEpoch(env, tenantId), key = targetKey(tenantId, epoch), abortIfChanged = async (delPtr: boolean) => { if ((await tenantWriteEpoch(env, tenantId)) !== epoch) { await env.TENANT_PRIVATE_CACHE.delete(key); if (delPtr) await env.TENANT_PRIVATE_CACHE.delete(OWNER_POINTER_KEY); throw new Error("V21_OWNER_PAIRING_EPOCH_CHANGED"); } };
  await env.TENANT_PRIVATE_CACHE.put(key, await encryptTenantJson(tenantId, { lineUserId, pairedAt: new Date().toISOString() }, tenantDataEncryptionKey(env))); await abortIfChanged(false); await env.TENANT_PRIVATE_CACHE.put(OWNER_POINTER_KEY, tenantId); await abortIfChanged(true);
};
export const getOwnerPushTarget = async (env: StorageEnv): Promise<{ tenantId: string; lineUserId: string; pairedAt: string } | null> => { const tenantId = (await env.TENANT_PRIVATE_CACHE.get(OWNER_POINTER_KEY))?.trim() ?? ""; if (!TENANT_ID_RE.test(tenantId)) return null;
  const enc = await env.TENANT_PRIVATE_CACHE.get(targetKey(tenantId, await tenantWriteEpoch(env, tenantId))); if (!enc) return null; const t = await decryptTenantJson<{ lineUserId: string; pairedAt: string }>(tenantId, enc, tenantDataEncryptionKey(env));
  return t && LINE_USER_ID_RE.test(t.lineUserId) && Number.isFinite(Date.parse(t.pairedAt)) ? { tenantId, lineUserId: t.lineUserId, pairedAt: t.pairedAt } : null; };
const isOwnerTenant = async (env: StorageEnv, tenantId: string) => TENANT_ID_RE.test(tenantId) && (await getOwnerPushTarget(env))?.tenantId === tenantId, ownerPairingStatus = async (env: StorageEnv) => (await getOwnerPushTarget(env)) !== null;
const removeOwnerPairing = async (env: StorageEnv, tenantId: string): Promise<boolean> => { if (((await env.TENANT_PRIVATE_CACHE.get(OWNER_POINTER_KEY))?.trim() ?? "") !== tenantId) return false; const epoch = await tenantWriteEpoch(env, tenantId); await env.TENANT_PRIVATE_CACHE.delete(OWNER_POINTER_KEY); await env.TENANT_PRIVATE_CACHE.delete(targetKey(tenantId, epoch)); return true; };
export interface V21AdminEnv extends StorageEnv { V21_SYNC_HMAC_SECRET?: string; V21_MAX_SYNC_BODY_BYTES?: string; V21_MAX_SYNC_AGE_SECONDS?: string }
/** HMAC(ts.nonce.body) with a one-time nonce; used by the test-push and render-check admin routes. */
export const authenticateV21AdminRequest = async (request: Request, env: V21AdminEnv): Promise<string> => {
  const key = (env.V21_SYNC_HMAC_SECRET ?? "").trim(); if (key.length < 32) throw new Error("V21_SYNC_KEY_NOT_CONFIGURED"); const ts = request.headers.get("x-ii-v21-timestamp") ?? "", nonce = request.headers.get("x-ii-v21-nonce") ?? "", sig = request.headers.get("x-ii-v21-signature") ?? "";
  if (!/^\d{10}$/.test(ts) || !/^[0-9a-f]{32}$/.test(nonce) || !HEX64_RE.test(sig)) throw new Error("V21_SYNC_AUTH_INVALID"); const maxAge = numClamp(env.V21_MAX_SYNC_AGE_SECONDS, 300, 60, 900, true); if (Math.abs(Math.floor(Date.now() / 1000) - Number(ts)) > maxAge) throw new Error("V21_SYNC_REQUEST_STALE");
  const body = await request.text(); if (utf8Bytes(body) > numClamp(env.V21_MAX_SYNC_BODY_BYTES, 5_000_000, 4096, 5_000_000, true)) throw new Error("V21_SYNC_BODY_TOO_LARGE"); if (!timingSafeEqual(await hmacSha256Hex(key, `${ts}.${nonce}.${body}`), sig)) throw new Error("V21_SYNC_SIGNATURE_INVALID");
  const replayKey = `v21:sync-nonce:${await hashOpaqueId(nonce)}`; if (await env.EPHEMERAL_SECURITY_CACHE.get(replayKey)) throw new Error("V21_SYNC_REPLAY"); await env.EPHEMERAL_SECURITY_CACHE.put(replayKey, "used", { expirationTtl: maxAge * 2 }); return body;
};

// ================= Friend access: per-tenant admission quotas in a Durable Object =================
export type LineAccessMode = "owner_only" | "all_friends";
type OwnerState = "owner" | "not_owner" | "lookup_failed"; export interface LineAccessContext { mode: LineAccessMode; ownerState: OwnerState }
export const lineAccessMode = (env: { V213_LINE_ACCESS_MODE?: unknown }): LineAccessMode => env.V213_LINE_ACCESS_MODE === "all_friends" ? "all_friends" : "owner_only";
const OWNER_ONLY_REPLY = "此功能僅限服務擁有者使用。Top 20、宏觀產業、期權觀察與個股查詢都可以直接使用，輸入「說明」查看。", BUSY_REPLY = "服務目前忙碌或暫時無法處理，這則訊息沒有被處理，請稍後再試。", RATE_REPLY = "請求過於頻繁，請稍後再試。", KV_LIMIT_REPLY = "資料管理指令（刪除資料）每日次數有限，今日已達上限，請明天（台北時間 00:00 後）再試。", EDUCATION = "本服務只提供公開資料的教育性研究與觀察，不提供個人化投資建議，也不接受或處理你的持倉、帳戶或券商資料。";
const OWNER_PATTERNS: Array<[RegExp, "unpair" | "notification_status" | "pairing"]> = [[/^(?:取消配對|取消配对|unpair)$/i, "unpair"], [/^(?:通知狀態|通知状态|notification status)$/i, "notification_status"], [/^(?:配對|配对|pair)\s+/i, "pairing"]];
export const classifyLineRequest = (eventType: string, text: string | null): { scope: "OWNER_ONLY" | "ALL_FRIENDS"; kind: string } => { if (eventType === "follow") return { scope: "ALL_FRIENDS", kind: "follow" }; const norm = (text ?? "").normalize("NFKC").trim(); for (const [re, kind] of OWNER_PATTERNS) if (re.test(norm)) return { scope: "OWNER_ONLY", kind }; return { scope: "ALL_FRIENDS", kind: text !== null && parseQuery(text).intent === "delete_data" ? "delete_data" : "public_read" }; };
export interface FriendQaGateEnv { V213_FRIEND_QA_GATE?: DurableObjectNamespace }
export const FRIEND_PUBLIC_PER_MINUTE = 20, FRIEND_PUBLIC_PER_DAY = 400, FRIEND_KV_WRITE_ACTIONS_PER_DAY = 5, V342_FRIEND_ADDITIONAL_UTC_WRITES_MAX = 110;
const MINUTE_MS = 60_000, DAY_MS = 86_400_000, TAIPEI_MS = 8 * 3_600_000, OPAQUE_ID = /^[A-Za-z0-9_-]{8,64}$/, taipeiDay = (ms: number) => Math.floor((ms + TAIPEI_MS) / DAY_MS), dayExpiry = (day: number) => (day + 3) * DAY_MS - TAIPEI_MS;
export const friendGateConfigured = (env: FriendQaGateEnv) => typeof env.V213_FRIEND_QA_GATE?.idFromName === "function";
const callGate = async (env: FriendQaGateEnv, body: Record<string, unknown>): Promise<Record<string, unknown> | null> => {
  let timer: ReturnType<typeof setTimeout> | undefined; const ns = env.V213_FRIEND_QA_GATE, once = (async () => { try { if (!ns || typeof ns.idFromName !== "function") return null; const res = await ns.get(ns.idFromName("friend-qa-gate-v1")).fetch("https://friend-qa-gate.internal/action", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) }); const v = res.ok ? await res.json() as unknown : null; return isRecord(v) ? v : null; } catch { return null; } })();
  try { return await Promise.race([once, new Promise<null>(r => { timer = setTimeout(() => r(null), 2000); })]); } finally { if (timer !== undefined) clearTimeout(timer); }
};
export const gateAdmit = async (env: FriendQaGateEnv, tenantId: string, eventId: string | undefined, kind: "follow" | "public" | "kv_write"): Promise<{ ok: true } | { ok: false;
  reason: "duplicate" | "rate" | "rate_kv" | "unavailable" }> => { const r = await callGate(env, { action: "admit", th: await hashOpaqueId(`friend-qa-gate:v1:${tenantId}`), kind, ...(eventId ? { ev: await hashOpaqueId(`friend-event:v1:${eventId}`) } : {}) });
  return r?.ok === true ? { ok: true } : { ok: false, reason: r?.ok === false && ["duplicate", "rate", "rate_kv"].includes(String(r.reason)) ? r.reason as "duplicate" | "rate" | "rate_kv" : "unavailable" }; };
export const gateReserveV342FriendUtcWrites = async (env: FriendQaGateEnv, count: number): Promise<boolean> => inInt(count, 1, V342_FRIEND_ADDITIONAL_UTC_WRITES_MAX) && (await callGate(env, { action: "v342_friend_utc_writes", n: count }))?.ok === true;
type Counter = { n: number; exp: number };
const readPost = async (request: Request): Promise<Record<string, unknown> | Response> => { if (request.method !== "POST") return jsonResponse({ error: "METHOD_NOT_ALLOWED" }, 405); try { const j = await request.json(); return isRecord(j) ? j : {}; } catch { return jsonResponse({ error: "JSON_INVALID" }, 400); } };
export class V213FriendQaGate {
  private lastPrune = 0; constructor(private readonly state: DurableObjectState) {}
  async fetch(request: Request): Promise<Response> { const body = await readPost(request); if (body instanceof Response) return body; try { return body.action === "admit" ? await this.admit(body) : body.action === "v342_friend_utc_writes" ? await this.utcWrites(body) : jsonResponse({ error: "ACTION_INVALID" }, 400); } catch { return jsonResponse({ error: "FRIEND_GATE_FAILED" }, 500); } }
  private async admit(body: Record<string, unknown>): Promise<Response> {
    const th = typeof body.th === "string" && OPAQUE_ID.test(body.th) ? body.th : null, ev = body.ev === undefined ? undefined : typeof body.ev === "string" && OPAQUE_ID.test(body.ev) ? body.ev : null, kind = String(body.kind); if (!th || ev === null || !["follow", "public", "kv_write"].includes(kind)) return jsonResponse({ error: "REQUEST_INVALID" }, 400);
    const now = Date.now(), min = Math.floor(now / MINUTE_MS), day = taipeiDay(now), bump = (txn: DurableObjectTransaction, key: string, old: Counter | undefined, exp: number) => txn.put(key, { n: (old?.n ?? 0) + 1, exp } satisfies Counter);
    const result = await this.state.storage.transaction(async txn => {
      if (ev) { const seen = await txn.get<number>(`ev:${ev}`); if (typeof seen === "number" && seen > now) return { ok: false, reason: "duplicate" }; await txn.put(`ev:${ev}`, now + DAY_MS); } if (kind === "follow") return { ok: true };
      const rm = await txn.get<Counter>(`rm:${th}:${min}`), rd = await txn.get<Counter>(`rd:${th}:${day}`); if ((rm?.n ?? 0) >= FRIEND_PUBLIC_PER_MINUTE || (rd?.n ?? 0) >= FRIEND_PUBLIC_PER_DAY) return { ok: false, reason: "rate" };
      if (kind === "kv_write") { const kd = await txn.get<Counter>(`kd:${th}:${day}`); if ((kd?.n ?? 0) >= FRIEND_KV_WRITE_ACTIONS_PER_DAY) return { ok: false, reason: "rate_kv" }; await bump(txn, `kd:${th}:${day}`, kd, dayExpiry(day)); }
      await bump(txn, `rm:${th}:${min}`, rm, (min + 3) * MINUTE_MS); await bump(txn, `rd:${th}:${day}`, rd, dayExpiry(day)); return { ok: true };
    });
    await this.maybePrune(now); return jsonResponse(result);
  }
  private async utcWrites(body: Record<string, unknown>): Promise<Response> { const n = body.n; if (!inInt(n, 1, V342_FRIEND_ADDITIONAL_UTC_WRITES_MAX)) return jsonResponse({ ok: false }, 400);
    const utcDay = Math.floor(Date.now() / DAY_MS), ok = await this.state.storage.transaction(async txn => { const key = `v342-fw:${utcDay}`, used = (await txn.get<Counter>(key))?.n ?? 0;
    if (!inInt(used, 0, V342_FRIEND_ADDITIONAL_UTC_WRITES_MAX) || used + n > V342_FRIEND_ADDITIONAL_UTC_WRITES_MAX) return false; await txn.put(key, { n: used + n, exp: (utcDay + 2) * DAY_MS } satisfies Counter); return true; }); return jsonResponse({ ok }); }
  private async maybePrune(now: number): Promise<void> { if (now - this.lastPrune < 5 * MINUTE_MS) return; this.lastPrune = now; try { for (const prefix of ["ev:", "rm:", "rd:", "qm:", "qd:", "kd:", "jw:", "v342-fw:", "lane"]) for (const [k, v] of await this.state.storage.list<unknown>({ prefix, limit: 1000 })) { const exp = typeof v === "number" ? v : isRecord(v) ? Number(v.exp) : NaN; if (prefix === "lane" || (Number.isFinite(exp) && exp <= now)) await this.state.storage.delete(k); } } catch { /* expiry is re-checked on read */ } }
}
/** Friend deletes are budgeted against the shared free-plan daily KV write cap before any write happens. */
export async function guardedV342FriendDeletion(env: StorageEnv & FriendQaGateEnv, tenantId: string): Promise<{ ok: true; deleted: number } | { ok: false }> {
  if (!env.V213_FRIEND_QA_GATE || !tenantId) return { ok: false }; const prefix = `tenant:${tenantId}:`, seen = new Set<string>(); let cursor: string | undefined;
  try {
    for (let pages = 0; pages < V342_FRIEND_ADDITIONAL_UTC_WRITES_MAX; pages++) { const page = await env.TENANT_PRIVATE_CACHE.list({ prefix, cursor }); if (!page || !Array.isArray(page.keys) || typeof page.list_complete !== "boolean") return { ok: false };
      for (const row of page.keys) { if (!row.name.startsWith(prefix) || seen.has(row.name)) return { ok: false }; seen.add(row.name); if (seen.size >= V342_FRIEND_ADDITIONAL_UTC_WRITES_MAX) return { ok: false }; } if (page.list_complete) { cursor = undefined; break;
      } if (!page.cursor || page.cursor === cursor) return { ok: false }; cursor = page.cursor; }
    if (cursor) return { ok: false }; const count = seen.size + 1, day = Math.floor(Date.now() / DAY_MS); if (!(await gateReserveV342FriendUtcWrites(env, count))) return { ok: false }; let written = 0;
    const wrap = <T extends object>(target: T, method: string) => new Proxy(target, { get(t, k) { const v = Reflect.get(t, k); if (k !== method) return typeof v === "function" ? v.bind(t) : v; return async (...a: unknown[]) => { if (Math.floor(Date.now() / DAY_MS) !== day || written >= count) throw new Error("V342_FRIEND_WRITE_BUDGET_EXHAUSTED_OR_DAY_CHANGED"); written++; return (v as (...x: unknown[]) => Promise<unknown>).apply(t, a); }; } });
    return { ok: true, deleted: await deleteTenantData({ ...env, TENANT_PRIVATE_CACHE: wrap(env.TENANT_PRIVATE_CACHE, "delete"), EPHEMERAL_SECURITY_CACHE: wrap(env.EPHEMERAL_SECURITY_CACHE, "put") }, tenantId) };
  } catch { return { ok: false }; }
}
/** Retired free relay; still exported because the live wrangler config binds this Durable Object class. */
export class V213FreeRelayRoute { async fetch(): Promise<Response> { return jsonResponse({ ok: false, code: "V342_FREE_RELAY_DISABLED" }, 410); } }

// ================= Push: free-plan policy + quota preflight + one reservation per slot =================
export interface PushSlot { date: string; slot: "morning" | "evening" }
export class LinePushGateError extends Error {}
interface FreePushPolicy { schema_version: 1; channel_sha256: string; billing_month: string; billing_timezone: string; free_message_limit: number; reviewed_at: string; free_plan_verified: true; paid_expansion_disabled: true }
export const PUSH_DEADLINE_MS = 10_000, localDate = (now: number, timeZone = "Asia/Taipei"): string => { const parts = new Intl.DateTimeFormat("en-US", { timeZone, year: "numeric", month: "2-digit", day: "2-digit" }).formatToParts(new Date(now)); return ["year", "month", "day"].map(t => parts.find(p => p.type === t)!.value).join("-"); };
const UUID = /^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/, asObj = (v: unknown) => isRecord(v) ? v : {}, PUSH_ERRORS = ["LINE_PUSH_ALREADY_ATTEMPTED", "LINE_PUSH_PAYLOAD_CONFLICT", "LINE_FREE_QUOTA_EXHAUSTED", "LINE_PUSH_DAILY_LIMIT", "LINE_PUSH_LEDGER_INVALID", "LINE_PUSH_LEDGER_IDENTITY_INVALID"], fail = (code: string): never => { throw new LinePushGateError(code); };
export const parseFlatPushObject = (text: string): Record<string, unknown> => { const v: unknown = JSON.parse(text); if (!isRecord(v) || Object.values(v).some(i => i !== null && typeof i === "object")) throw new Error("FLAT_OBJECT_REQUIRED"); const seen = new Set<string>(); for (const tok of text.matchAll(/"(?:\\.|[^"\\])*"/g)) { if (!/^\s*:/.test(text.slice(tok.index! + tok[0].length))) continue; const key = JSON.parse(tok[0]) as string; if (seen.has(key)) throw new Error("DUPLICATE_KEY"); seen.add(key); } return v; };
export const parseFreePushPolicy = (raw: unknown, now = Date.now()): FreePushPolicy => {
  if (typeof raw !== "string" || !raw || raw.length > 4096) fail("LINE_FREE_PLAN_REVIEW_REQUIRED");
  try { const v = parseFlatPushObject(raw as string), rev = typeof v.reviewed_at === "string" ? Date.parse(v.reviewed_at) : NaN; if (!hasExactKeys(v, ["schema_version", "channel_sha256", "billing_month", "billing_timezone", "free_message_limit", "reviewed_at", "free_plan_verified",
    "paid_expansion_disabled"]) || v.schema_version !== 1 || v.free_plan_verified !== true || v.paid_expansion_disabled !== true || typeof v.channel_sha256 !== "string" || !HEX64_RE.test(v.channel_sha256) || typeof v.billing_month !== "string" || !/^\d{4}-\d{2}$/.test(v.billing_month) || typeof v.billing_timezone !== "string" || v.billing_timezone.length > 80 || !inInt(v.free_message_limit,
    1, 1_000_000) || !Number.isFinite(rev) || new Date(rev).toISOString() !== v.reviewed_at || rev > now || now - rev > 31 * DAY_MS || localDate(rev, v.billing_timezone).slice(0, 7) !== v.billing_month || localDate(now, v.billing_timezone).slice(0, 7) !== v.billing_month) throw new Error();
    return v as unknown as FreePushPolicy; } catch { return fail("LINE_FREE_PLAN_REVIEW_INVALID_OR_EXPIRED"); }
};
export const validateQuota = (quota: unknown, consumption: unknown, policy: FreePushPolicy): number => { const q = asObj(quota), c = asObj(consumption); if (!hasExactKeys(q, ["type", "value"]) || q.type !== "limited" || !inInt(q.value, 0, Number.MAX_SAFE_INTEGER) || q.value !== policy.free_message_limit || !hasExactKeys(c, ["totalUsage"]) || !inInt(c.totalUsage, 0, Number.MAX_SAFE_INTEGER)) fail("LINE_FREE_QUOTA_UNVERIFIED"); if ((c.totalUsage as number) >= (q.value as number)) fail("LINE_FREE_QUOTA_EXHAUSTED"); return c.totalUsage as number; };
const LEDGER_KEYS = ["schema_version", "channel_sha256", "billing_timezone", "month", "limit", "usage_high_water", "reserved_month", "day", "reserved_day"], ATTEMPT_KEYS = ["schema_version", "body_sha256", "retry_key", "reserved_at"];
/** Durable ledger: one attempt per operation, at most two pushes per Taipei day, never past the free monthly quota. */
export const reserveFreePush = async (state: DurableObjectState, body: Record<string, unknown>): Promise<Response> => {
  try {
    if (!hasExactKeys(body, ["action", "policy", "usage", "operation_sha256", "body_sha256", "day"]) || body.action !== "reserve_push" || typeof body.operation_sha256 !== "string" || !HEX64_RE.test(body.operation_sha256) || typeof body.body_sha256 !== "string" || !HEX64_RE.test(body.body_sha256) || body.day !== localDate(Date.now()) || !inInt(body.usage, 0, Number.MAX_SAFE_INTEGER)) fail("LINE_PUSH_RESERVATION_INVALID");
    const policy = parseFreePushPolicy(body.policy), usage = body.usage as number, op = body.operation_sha256 as string, digest = body.body_sha256 as string, day = String(body.day);
    return await state.storage.transaction(async txn => {
      const ledger = await txn.get<Record<string, unknown>>("push:ledger"); if (ledger === undefined && (await txn.list({ prefix: "push:", limit: 1 })).size) fail("LINE_PUSH_LEDGER_INVALID");
      if (ledger !== undefined) { if (!hasExactKeys(asObj(ledger), LEDGER_KEYS) || ledger.schema_version !== 1 || typeof ledger.month !== "string" || !isRealDay(`${ledger.month}-01`) || ledger.month > policy.billing_month || !isRealDay(ledger.day) || (ledger.day as string) > day || !inInt(ledger.limit, 0,
        Number.MAX_SAFE_INTEGER) || !inInt(ledger.usage_high_water, 0, Number.MAX_SAFE_INTEGER) || !inInt(ledger.reserved_month, 0, Number.MAX_SAFE_INTEGER) || !inInt(ledger.reserved_day, 0, 2)) fail("LINE_PUSH_LEDGER_INVALID");
        if (ledger.channel_sha256 !== policy.channel_sha256 || ledger.billing_timezone !== policy.billing_timezone || (ledger.month === policy.billing_month && ledger.limit !== policy.free_message_limit)) fail("LINE_PUSH_LEDGER_IDENTITY_INVALID"); }
      const attemptKey = `push:attempt:${op}`, prior = await txn.get<Record<string, unknown>>(attemptKey); if (prior !== undefined) { if (!hasExactKeys(asObj(prior),
        ATTEMPT_KEYS) || prior.schema_version !== 1 || typeof prior.body_sha256 !== "string" || !HEX64_RE.test(prior.body_sha256) || typeof prior.retry_key !== "string" || !UUID.test(prior.retry_key) || typeof prior.reserved_at !== "string" || new Date(Date.parse(prior.reserved_at)).toISOString() !== prior.reserved_at) fail("LINE_PUSH_LEDGER_INVALID");
        fail(prior.body_sha256 === digest ? "LINE_PUSH_ALREADY_ATTEMPTED" : "LINE_PUSH_PAYLOAD_CONFLICT"); }
      const same = ledger?.month === policy.billing_month, reserved = same ? Number(ledger!.reserved_month) : 0, used = Math.max(same ? Number(ledger!.usage_high_water) : 0, usage), today = ledger?.day === day ? Number(ledger!.reserved_day) : 0;
      if (used + reserved + 1 > policy.free_message_limit) fail("LINE_FREE_QUOTA_EXHAUSTED"); if (today >= 2) fail("LINE_PUSH_DAILY_LIMIT"); parseFreePushPolicy(body.policy); if (day !== localDate(Date.now())) fail("LINE_PUSH_SLOT_INVALID");
      const retryKey = crypto.randomUUID(); await txn.put({ "push:ledger": { schema_version: 1, channel_sha256: policy.channel_sha256, billing_timezone: policy.billing_timezone, month: policy.billing_month, limit: policy.free_message_limit, usage_high_water: used, reserved_month: reserved + 1, day, reserved_day: today + 1 }, [attemptKey]: { schema_version: 1, body_sha256: digest, retry_key: retryKey, reserved_at: new Date().toISOString() } });
      return jsonResponse({ reserved: true, retry_key: retryKey, operation_sha256: op, body_sha256: digest });
    });
  } catch (e) { return jsonResponse({ error: e instanceof LinePushGateError ? e.message : "LINE_PUSH_BUDGET_UNAVAILABLE" }, 409); }
};
export const reservePush = async (namespace: DurableObjectNamespace, policy: FreePushPolicy, usage: number, bodySha: string, slot: PushSlot | undefined, signal: AbortSignal): Promise<string> => {
  const day = localDate(Date.now()); if (slot && (slot.date !== day || (slot.slot !== "morning" && slot.slot !== "evening"))) fail("LINE_PUSH_SLOT_INVALID"); const operation = await sha256Hex(slot ? `scheduled:${day}:${slot.slot}` : `manual:${bodySha}`); if (signal.aborted) fail("LINE_PUSH_DEADLINE_EXCEEDED");
  const res = await namespace.get(namespace.idFromName(`v213:free-push:${policy.channel_sha256}`)).fetch("https://dedupe.internal/action", { method: "POST", signal, headers: { "content-type": "application/json" }, body: JSON.stringify({ action: "reserve_push", policy: JSON.stringify(policy), usage, operation_sha256: operation, body_sha256: bodySha, day }) }), val = asObj(await res.json());
  if (!res.ok) fail(typeof val.error === "string" && PUSH_ERRORS.includes(val.error) ? val.error : "LINE_PUSH_BUDGET_UNAVAILABLE"); if (!hasExactKeys(val, ["reserved", "retry_key", "operation_sha256", "body_sha256"]) || val.reserved !== true || val.operation_sha256 !== operation || val.body_sha256 !== bodySha || typeof val.retry_key !== "string" || !UUID.test(val.retry_key)) fail("LINE_PUSH_RESERVATION_UNVERIFIED"); return val.retry_key as string;
};
export interface V21LinePushEnv { LINE_CHANNEL_ACCESS_TOKEN: string; LINE_FREE_PUSH_POLICY?: string; V213_BROADCAST_DEDUPE?: DurableObjectNamespace; FREE_ONLY_MODE?: string; PAID_FALLBACK_ENABLED?: string }
const LINE_API = "https://api.line.me/v2/bot";
/** Reads a body chunk by chunk and cancels it once it passes maxBytes (null), so chunked bodies without Content-Length cannot exhaust memory. */
const readCapped = async (body: ReadableStream<Uint8Array>, maxBytes: number): Promise<Uint8Array | null> => {
  const reader = body.getReader(), chunks: Uint8Array[] = []; let size = 0; try { for (;;) { const next = await reader.read(); if (next.done) break; size += next.value.byteLength; if (size > maxBytes) { void reader.cancel().catch(() => {}); return null; } chunks.push(next.value); } } finally { reader.releaseLock(); }
  const bytes = new Uint8Array(size); let off = 0; for (const c of chunks) { bytes.set(c, off); off += c.byteLength; } return bytes;
};
export const boundedText = async (request: Request, maxBytes: number): Promise<string | null> => { if (!request.body) return ""; const bytes = await readCapped(request.body, maxBytes); return bytes && new TextDecoder().decode(bytes); };
/** Streams at most 4 KiB from LINE preflight endpoints before parsing. */
const boundedJson = async (response: Response): Promise<Record<string, unknown>> => {
  if (response.status !== 200 || !/^application\/json(?:\s*;|$)/i.test(response.headers.get("content-type") ?? "") || !response.body) { void response.body?.cancel().catch(() => {}); fail("LINE_PUSH_PREFLIGHT_UNAVAILABLE"); }
  const bytes = await readCapped(response.body!, 4096); if (!bytes) fail("LINE_PUSH_PREFLIGHT_INVALID"); try { return parseFlatPushObject(new TextDecoder("utf-8", { fatal: true }).decode(bytes!)); } catch { return fail("LINE_PUSH_PREFLIGHT_INVALID"); }
};
export const pushMessages = async (env: V21LinePushEnv, lineUserId: string, messages: readonly LineOutboundMessage[], slot?: PushSlot): Promise<void> => {
  if (typeof lineUserId !== "string" || !LINE_USER_ID_RE.test(lineUserId)) fail("V21_LINE_PUSH_TARGET_INVALID"); const localized = localizeLineMessages(messages); assertLineMessages(localized); const policy = parseFreePushPolicy(env.LINE_FREE_PUSH_POLICY);
  if ((env.FREE_ONLY_MODE !== undefined && env.FREE_ONLY_MODE !== "true") || (env.PAID_FALLBACK_ENABLED !== undefined && env.PAID_FALLBACK_ENABLED !== "false")) fail("LINE_FREE_ONLY_REQUIRED"); const namespace = env.V213_BROADCAST_DEDUPE; if (!namespace) return fail("LINE_PUSH_BUDGET_REQUIRED");
  const cred = env.LINE_CHANNEL_ACCESS_TOKEN; if (typeof cred !== "string" || cred.length > 8192 || !/^[\x21-\x7e]+$/.test(cred)) fail("LINE_PUSH_CREDENTIAL_UNAVAILABLE"); const body = JSON.stringify({ to: lineUserId, messages: localized, notificationDisabled: false }), controller = new AbortController(); let phase = "PREFLIGHT", timer: ReturnType<typeof setTimeout> | undefined;
  const alive = () => { if (controller.signal.aborted) fail("LINE_PUSH_DEADLINE_EXCEEDED"); }, headers = { authorization: `Bearer ${cred}` }, get = async (p: string) => { alive(); return boundedJson(await fetch(`${LINE_API}${p}`, { method: "GET", headers, redirect: "manual", signal: controller.signal })); };
  const execute = async () => { const info = await get("/info"); if (typeof info.userId !== "string" || !LINE_USER_ID_RE.test(info.userId) || await sha256Hex(info.userId) !== policy.channel_sha256) fail("LINE_PUSH_CHANNEL_MISMATCH");
    const usage = validateQuota(await get("/message/quota"), await get("/message/quota/consumption"), policy); alive(); phase = "BUDGET"; const day = localDate(Date.now()), retryKey = await reservePush(namespace, policy, usage, await sha256Hex(body), slot, controller.signal); alive();
    parseFreePushPolicy(JSON.stringify(policy)); if (localDate(Date.now()) !== day) fail("LINE_PUSH_DAY_CHANGED"); phase = "TRANSPORT"; const res = await fetch(`${LINE_API}/message/push`,
    { method: "POST", redirect: "manual", signal: controller.signal, headers: { ...headers, "content-type": "application/json", "X-Line-Retry-Key": retryKey }, body }); void res.body?.cancel().catch(() => {}); if (res.status !== 200) fail(`V21_LINE_PUSH_${res.status}`); };
  try { await Promise.race([execute(), new Promise<never>((_, reject) => { timer = setTimeout(() => { controller.abort(); reject(new LinePushGateError("LINE_PUSH_DEADLINE_EXCEEDED")); }, PUSH_DEADLINE_MS); })]); } catch (e) { if (e instanceof LinePushGateError) throw e; fail(phase === "TRANSPORT" ? "LINE_PUSH_TRANSPORT_UNCERTAIN" : `LINE_PUSH_${phase}_UNAVAILABLE`); } finally { clearTimeout(timer); }
};

// ================= Broadcast dedupe Durable Object + scheduled slots =================
type DedupeState = { schema_version: 1; status: "pending" | "sent"; token: string; updated_at: string; expires_at: number; delivery_unknown?: boolean };
const DEDUPE_KEYS = new Set(["schema_version", "status", "token", "updated_at", "expires_at", "delivery_unknown"]), TOKEN_RE = /^[A-Za-z0-9._:-]{1,128}$/, DEDUPE_TTL_MS = 72 * 3_600_000,
  validState = (v: unknown): v is DedupeState => isRecord(v) && Object.keys(v).every(k => DEDUPE_KEYS.has(k)) && v.schema_version === 1 && (v.status === "pending" || v.status === "sent") && typeof v.token === "string" && TOKEN_RE.test(v.token) && typeof v.updated_at === "string" && Number.isFinite(Date.parse(v.updated_at)) && isFiniteNum(v.expires_at) && v.expires_at >= Date.parse(v.updated_at) && (v.delivery_unknown === undefined || typeof v.delivery_unknown === "boolean");
export class V213BroadcastDedupe {
  constructor(private readonly state: DurableObjectState) {}
  async fetch(request: Request): Promise<Response> {
    const body = await readPost(request); if (body instanceof Response) return body; if (body.action === "reserve_push") return reserveFreePush(this.state, body);
    if (typeof body.action !== "string" || (body.action !== "status" && typeof body.token !== "string") || Object.keys(body).some(k => k !== "action" && k !== "token")) return jsonResponse({ error: "REQUEST_INVALID" }, 400);
    const action = body.action, token = String(body.token ?? ""), now = Date.now(), stamp = new Date(now).toISOString(), cur = await this.state.storage.get<unknown>("state"); if (cur !== undefined && !validState(cur)) return jsonResponse({ error: "DEDUPE_STATE_INVALID" }, 409);
    if (action === "claim") { if (!TOKEN_RE.test(token)) return jsonResponse({ error: "TOKEN_INVALID" }, 400); if (cur?.status === "sent") return jsonResponse({ claimed: false, status: "duplicate" });
      if (cur?.status === "pending") { if (cur.delivery_unknown || cur.expires_at <= now) { if (!cur.delivery_unknown) await this.state.storage.put("state", { ...cur, delivery_unknown: true, updated_at: stamp, expires_at: now + DEDUPE_TTL_MS } satisfies DedupeState);
      return jsonResponse({ claimed: false, status: "delivery_unknown" }); } return jsonResponse({ claimed: false, status: "in_progress" }); } await this.state.storage.put("state", { schema_version: 1, status: "pending", token, updated_at: stamp, expires_at: now + 10 * MINUTE_MS } satisfies DedupeState);
      return jsonResponse({ claimed: true, status: "pending", token }); }
    if (action === "complete" || action === "uncertain") { if (!cur || cur.status !== "pending" || cur.token !== token) return jsonResponse({ error: "CLAIM_MISMATCH" }, 409); const done = action === "complete"; await this.state.storage.put("state", { ...cur, status: done ? "sent" : "pending", delivery_unknown: !done, updated_at: stamp, expires_at: now + DEDUPE_TTL_MS } satisfies DedupeState); return jsonResponse(done ? { completed: true, status: "sent" } : { marked: true, status: "delivery_unknown" }); }
    return action === "release" ? jsonResponse({ error: "UNSAFE_RELEASE_NOT_SUPPORTED" }, 409) : action === "status" ? jsonResponse({ state: cur ?? null }) : jsonResponse({ error: "ACTION_INVALID" }, 400);
  }
}
const callDedupe = async (ns: DurableObjectNamespace, key: string, action: string, token: string): Promise<Record<string, unknown>> => { const res = await ns.get(ns.idFromName(key)).fetch("https://dedupe.internal/action", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ action, token }) }), val = asObj(await res.json()); if (!res.ok) throw new Error(String(val.error ?? "V213_BROADCAST_DEDUPE_FAILED")); return val; };
export const runV213BroadcastOnce = async <T>(namespace: DurableObjectNamespace, key: string, send: () => Promise<T>): Promise<{ status: "sent" | "duplicate" | "in_progress" | "delivery_unknown"; value?: T }> => {
  const token = crypto.randomUUID(), claim = await callDedupe(namespace, key, "claim", token); if (claim.claimed !== true) { if (claim.claimed !== false || !["duplicate", "in_progress", "delivery_unknown"].includes(String(claim.status))) throw new Error("V213_BROADCAST_DEDUPE_RESPONSE_INVALID"); return { status: claim.status as "duplicate" | "in_progress" | "delivery_unknown" }; }
  if (claim.token !== token || claim.status !== "pending") throw new Error("V213_BROADCAST_DEDUPE_RESPONSE_INVALID");
  try { const value = await send(), done = await callDedupe(namespace, key, "complete", token); if (done.completed !== true || done.status !== "sent") throw new Error("V213_BROADCAST_DEDUPE_RESPONSE_INVALID"); return { status: "sent", value }; } catch (error) { try { await callDedupe(namespace, key, "uncertain", token); } catch { /* keep the fence */ } throw error; }
};
type BroadcastEnv = StorageEnv & V21LinePushEnv & { V21_SCHEDULED_PUSH_ENABLED?: string; V21_HEARTBEAT_ALERT_ENABLED?: string };
export type V213BroadcastSlot = "morning" | "evening" | "test";
const SLOT_FAILURES = new Set(["sealed_source_unavailable", "qualified_sec_report_unavailable", "stale", "dedupe_unavailable", "delivery_unknown"]);
export const HEARTBEAT_CRON = "40 * * * *";
export const broadcastV342Sec = async (env: BroadcastEnv, slot: V213BroadcastSlot, now = Date.now()): Promise<Record<string, unknown>> => {
  if (!["morning", "evening", "test"].includes(slot)) return { status: "unsupported_slot" }; if (slot !== "test" && !envBool(env.V21_SCHEDULED_PUSH_ENABLED)) return { status: "disabled", sent: 0 };
  const scoped = scopePublicSnapshot(env), view = await pinPublicSnapshot(scoped); if (view.integrity !== "sealed" || !view.runId) return { status: "sealed_source_unavailable", sent: 0 }; const report = await readV342Sealed(scoped); if (!report) return { status: "qualified_sec_report_unavailable", sent: 0 };
  const generated = Date.parse(report.generated_at); if (generated > now + 120_000 || generated < now - 4 * 3_600_000) return { status: "stale", sent: 0 }; const owner = await getOwnerPushTarget(env); if (!owner) return { status: "owner_not_paired", sent: 0 }; if (!env.V213_BROADCAST_DEDUPE) return { status: "dedupe_unavailable", sent: 0 };
  const messages = buildV342Top20Messages(report), res = await runV213BroadcastOnce(env.V213_BROADCAST_DEDUPE, `v342:sec-growth:${view.runId}`, () => pushMessages(env, owner.lineUserId, messages, slot === "test" ? undefined : { date: localDate(now), slot })); return { status: res.status, slot, run_id: view.runId, format: "v342_sec_growth_no_quote", sent: res.status === "sent" ? messages.length : 0, model_calls: 0 };
};
const pushOwnerOnce = async (env: BroadcastEnv, key: string, text: string): Promise<string> => { try { const owner = await getOwnerPushTarget(env); if (!owner || !env.V213_BROADCAST_DEDUPE) return "alert_skipped"; const r = await runV213BroadcastOnce(env.V213_BROADCAST_DEDUPE, key, () => pushMessages(env, owner.lineUserId, [{ type: "text", text }])); return r.status === "sent" ? "alert_sent" : `alert_${r.status}`; } catch { return "alert_error"; } };
const heartbeatV342 = async (env: BroadcastEnv, now: number): Promise<Record<string, unknown>> => {
  let pointer: Record<string, unknown> | null = null, readFailed = false; try { const t = await env.PUBLIC_CACHE.get("snapshot:current", "text"), raw = typeof t === "string" && t.length <= 2048 ? parseJson(t) : null; pointer = isRecord(raw) ? raw : null; } catch { readFailed = true; }
  const stamp = Date.parse(String(pointer?.promoted_at ?? pointer?.public_data_as_of ?? "")), run = typeof pointer?.run_id === "string" && /^[A-Za-z0-9._:-]{1,64}$/.test(pointer.run_id) ? pointer.run_id : null; if (run && Number.isFinite(stamp) && now - stamp <= SEAL_STALE_AFTER_MS) return { status: "fresh", age_hours: Math.max(0, Math.floor((now - stamp) / 36e5)), sent: 0 };
  const readable = run !== null && Number.isFinite(stamp), hours = readable ? Math.floor((now - stamp) / 36e5) : null, text = `【排程中斷】已封存資料${readable ? `自 ${new Date(stamp).toISOString().slice(0, 16)}Z 起已 ${hours} 小時未更新` : "無法讀取封存指標"}，本機排程可能已停止。請查看 state/STATUS.md。`, key = readable ? `v349:heartbeat:${run}:${new Date(stamp + SEAL_STALE_AFTER_MS).toISOString().slice(0, 13)}` : `v349:heartbeat:none:${new Date(now).toISOString().slice(0, 10)}`;
  return { status: readable ? "stale_pointer" : readFailed ? "kv_read_failed" : "pointer_unreadable", age_hours: hours, sent: 0, alert: await pushOwnerOnce(env, key, text) };
};
export const scheduledV342Sec = async (env: BroadcastEnv, cron: string, now: number): Promise<Record<string, unknown>> => {
  const pushOn = envBool(env.V21_SCHEDULED_PUSH_ENABLED, false); // push off: no LINE push, no KV read/write unless the heartbeat alert is opted in
  if (cron === HEARTBEAT_CRON && (pushOn || envBool(env.V21_HEARTBEAT_ALERT_ENABLED, false))) return heartbeatV342(env, now); if (!pushOn) return { status: "disabled", sent: 0 }; const slot: V213BroadcastSlot | undefined = cron === "0 2 * * *" ? "morning" : cron === "0 10 * * *" || cron === "0 18 * * *" ? "evening" : undefined; if (!slot) return { status: "unsupported_cron", sent: 0 };
  let result: Record<string, unknown>; try { result = await broadcastV342Sec(env, slot, now); } catch (e) { result = { status: "slot_error", sent: 0, reason: e instanceof Error ? e.message.slice(0, 60) : "UNKNOWN" }; }
  const st = String(result.status), hour = new Date(now).toISOString().slice(0, 13); if (st === "slot_error" || SLOT_FAILURES.has(st)) result.alert = await pushOwnerOnce(env, `v346:slot-fail:${hour}:${slot}`, `【排程失敗】${slot}（${hour.slice(11)}Z）時段未送出：${String(result.reason ?? st)}。請查看 state/STATUS.md。`); return result;
};

// ================= Readiness probe =================
export type VersionEnv = { CF_VERSION_METADATA?: { id: string }; V213_LINE_ACCESS_MODE?: string };
const VERSION = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
export const servingVersion = (env: VersionEnv): string | null => { const id = env.CF_VERSION_METADATA?.id; return typeof id === "string" && VERSION.test(id) ? id : null; };
export const edgeReadiness = async (request: Request, env: VersionEnv): Promise<Response> => {
  const url = new URL(request.url), challenge = url.searchParams.get("challenge") ?? "", expected = url.searchParams.get("expected_version"), version = servingVersion(env);
  const code = request.method !== "GET" || url.search.length > 240 || !/^[0-9a-f]{32}$/.test(challenge) || (expected !== null && !VERSION.test(expected)) || [...url.searchParams.keys()].some(k => k !== "challenge" && k !== "expected_version") || url.searchParams.getAll("challenge").length !== 1 || url.searchParams.getAll("expected_version").length > 1 ? "V213_READINESS_REQUEST_INVALID" : !version ? "V213_READINESS_VERSION_UNAVAILABLE" : expected && version !== expected ? "V213_READINESS_VERSION_MISMATCH" : "";
  const result = code ? { ready: false, code, worker_version: version, challenge, no_write: true } : { schema_version: 1, ready: true, worker_version: version, challenge, publication_contract_id: R75_PUBLICATION_MODE_CONTRACT_ID, publication_contract_sha256: await r75PublicationModeContractHash(), compatibility: "PASS", no_write: true, line_access_mode: lineAccessMode(env) };
  return new Response(JSON.stringify(result), { status: code ? 409 : 200, headers: { "content-type": "application/json", "cache-control": "no-store, max-age=0", "x-content-type-options": "nosniff", "x-ii-serving-version": version ?? "unavailable" } });
};

// ================= LINE webhook → access decision → answer =================
export interface V211Env extends LineEnv, StorageEnv, V21AdminEnv, V21LinePushEnv, FriendQaGateEnv { V352_UX?: string; V213_LINE_ACCESS_MODE?: string; V342_OFFLINE_PREVIEW_ONLY?: string; V342_GLOBAL_LIVE_ENABLED?: string; V342_GLOBAL_LIVE_DISABLED?: string; GLOBAL_LIVE_FETCH?: typeof fetch; V21_OWNER_PAIRING_ENABLED?: string; V21_OWNER_PAIRING_CODE_HASH?: string; V21_MAX_WEBHOOK_BODY_BYTES?: string; V21_SCHEDULED_PUSH_ENABLED?: string; V21_HEARTBEAT_ALERT_ENABLED?: string }
const followText = (friend: boolean) => ["歡迎使用 Investor Intelligence v6.0.1 全球公開研究（Serenity 嚴格標準）。", V342_HELP_TEXT, friend ? EDUCATION : "通知：輸入「通知狀態」查詢配對；配對不代表推送已上線。排程啟用、當輪資料／發布驗收、免費額度及送達狀態須分別確認。"].join("\n\n");
const eventText = (e: LineEvent): string | null => e.type === "message" && e.message?.type === "text" ? String((e.message as LineTextMessage).text ?? "") : e.type === "postback" ? (e.postback?.data ?? null) : null, sendReply = (env: V211Env, token: string, res: LineOutboundMessage[] | string) => typeof res === "string" ? replyText(env, token, res) : replyMessages(env, token, res);
const admitFailure = async (env: V211Env, token: string, reason: "duplicate" | "rate" | "rate_kv" | "unavailable") => { if (reason !== "duplicate") await replyText(env, token, reason === "rate" ? RATE_REPLY : reason === "rate_kv" ? KV_LIMIT_REPLY : BUSY_REPLY); };
const processPairing = async (env: V211Env, event: LineEvent, source: LineSourceIdentity, tenantId: string, text: string): Promise<boolean> => {
  const m = text.normalize("NFKC").trim().match(/^(?:配對|配对|pair)\s+([A-Za-z0-9_-]{8,80})$/i); if (!m) return false; if (!event.replyToken || source.type !== "user" || !source.userId) return true; const replyTok = event.replyToken;
  if (await ownerPairingStatus(env)) { if (await isOwnerTenant(env, tenantId)) await replyText(env, replyTok, "通知擁有者已完成配對。若要更換，先輸入「取消配對」。"); return true; }
  if (!(await rateLimit(env, tenantId, "v21_owner_pairing"))) return true; if (await env.EPHEMERAL_SECURITY_CACHE.get("v21:owner-pairing-code-used")) { await replyText(env, replyTok, "一次性配對碼已使用。請在本機重新產生配對碼。"); return true; }
  const expected = (env.V21_OWNER_PAIRING_CODE_HASH ?? "").trim().toLowerCase(); if (!(envBool(env.V21_OWNER_PAIRING_ENABLED) && HEX64_RE.test(expected) && timingSafeEqual(await sha256Hex(m[1] ?? ""), expected))) { await replyText(env, replyTok, "配對碼無效或已停用。"); return true; }
  await storeOwnerPairing(env, tenantId, source.userId); await env.EPHEMERAL_SECURITY_CACHE.put("v21:owner-pairing-code-used", "used"); await replyText(env, replyTok, "通知已安全配對。排程啟用後，公開 Top 20 於每天 02:00、10:00、18:00（Asia/Taipei）時段通過 freshness gate 才推送，每日最多 2 則。"); return true;
};
export const processAuthorizedLineEvent = async (env: V211Env, _ctx: ExecutionContext, event: LineEvent, tenantId: string, access?: LineAccessContext): Promise<void> => {
  const friend = access !== undefined && access.ownerState !== "owner", replyTok = event.replyToken;
  if (event.type === "follow") { if (!replyTok) return; if (!friend) return replyText(env, replyTok, followText(false)); const admitted = await gateAdmit(env, tenantId, event.webhookEventId, "follow"); return admitted.ok ? replyText(env, replyTok, followText(true)) : admitFailure(env, replyTok, admitted.reason); }
  const text = eventText(event); if (!text || !replyTok) return; const normalized = text.normalize("NFKC").trim(), query = parseQuery(text);
  if (friend) { const cls = classifyLineRequest(event.type, text); if (access.ownerState === "lookup_failed" && cls.kind === "delete_data") return replyText(env, replyTok, BUSY_REPLY); const admitted = await gateAdmit(env, tenantId, event.webhookEventId, cls.kind === "delete_data" ? "kv_write" : "public"); if (!admitted.ok) return admitFailure(env, replyTok, admitted.reason); if (cls.scope === "OWNER_ONLY") return replyText(env, replyTok, OWNER_ONLY_REPLY); }
  else { if (/^(?:取消配對|取消配对|unpair)$/i.test(normalized)) { await removeOwnerPairing(env, tenantId); return replyText(env, replyTok, "排程通知配對已取消。重新配對必須在本機產生新的單次配對碼。"); } if (/^(?:通知狀態|通知状态|notification status)$/i.test(normalized)) return replyText(env, replyTok, access || await isOwnerTenant(env, tenantId) ? "通知狀態：PAIRED（已配對）。本指令只確認配對；不代表排程已啟用、資料已通過發布驗收或 LINE 已送達。" : "通知狀態：NOT_PAIRED。"); if (!(await rateLimit(env, tenantId, query.intent))) return replyText(env, replyTok, RATE_REPLY); }
  const manual = manualOptionQuoteAnswer(text); if (manual !== null) return replyText(env, replyTok, manual);
  if (query.intent === "delete_data") { if (friend) { const g = await guardedV342FriendDeletion(env, tenantId); return replyText(env, replyTok, g.ok ? `你的 tenant-scoped 資料已刪除（${g.deleted} 個項目）。` : BUSY_REPLY); } await removeOwnerPairing(env, tenantId); return replyText(env, replyTok, `你的 tenant-scoped 資料與通知配對已刪除（${await deleteTenantData(env, tenantId)} 個項目）。重新啟用通知需要本機產生新的單次配對碼。`); }
  const scoped = scopePublicSnapshot(env); if ((query.intent === "help" || /^(?:說明|帮助|help)$/i.test(query.normalized)) && !/^(?:選單|菜单|menu)$/i.test(query.normalized)) return replyText(scoped, replyTok, V342_HELP_TEXT);
  const answer = await v342SecLineAnswer(scoped, query); await (answer != null ? sendReply(scoped, replyTok, answer) : replyText(scoped, replyTok, scoped.V352_UX === "1" ? V352_FREE_FORM_REPLY : V342_NO_FREE_FORM_REPLY));
};
const runClaimed = async (env: V211Env, event: LineEvent, run: () => Promise<void>) => { if (!(await claimEvent(env, event.webhookEventId))) return; try { await run(); await completeEvent(env, event.webhookEventId); } catch (e) { await releaseEvent(env, event.webhookEventId); throw e; } };
const processLineEvent = async (env: V211Env, ctx: ExecutionContext, event: LineEvent): Promise<void> => {
  if (!eventIsFresh(event, env)) return; const source = event.source && ["user", "group", "room"].includes(event.source.type) ? event.source : null; if (!source || source.type !== "user" || !tenantSecretsConfigured(env)) return;
  const tenantId = await deriveTenantId(source, tenantHashSecret(env)), text = eventText(event), pairingReq = /^(?:配對|配对|pair)\s+/i.test(text?.normalize("NFKC").trim() ?? ""), pairThen = (authorized: boolean, access?: LineAccessContext) => runClaimed(env, event, async () => { if (pairingReq && text && (await processPairing(env, event, source, tenantId, text))) return; if (authorized) await processAuthorizedLineEvent(env, ctx, event, tenantId, access); });
  if (lineAccessMode(env) !== "all_friends") { const authorized = await isOwnerTenant(env, tenantId); return pairingReq || authorized ? pairThen(authorized) : undefined; }
  let ownerState: OwnerState; try { ownerState = (await isOwnerTenant(env, tenantId)) ? "owner" : "not_owner"; } catch { ownerState = "lookup_failed"; } const cls = classifyLineRequest(event.type, text), access: LineAccessContext = { mode: "all_friends", ownerState };
  if (ownerState === "owner") return pairThen(true, access); if (cls.kind === "pairing") { if (ownerState !== "not_owner") return; let paired = true; try { paired = await ownerPairingStatus(env); } catch { paired = true; } return paired ? undefined : pairThen(false, access); }
  return processAuthorizedLineEvent(env, ctx, event, tenantId, access);
};
const handleWebhook = async (request: Request, env: V211Env, ctx: ExecutionContext): Promise<Response> => {
  const maxBytes = numClamp(env.V21_MAX_WEBHOOK_BODY_BYTES, 262144, 4096, 1_048_576, true), length = Number(request.headers.get("content-length") ?? "0"); if (Number.isFinite(length) && length > maxBytes) return new Response("payload too large", { status: 413 });
  const rawBody = await boundedText(request, maxBytes); if (rawBody === null) return new Response("payload too large", { status: 413 }); if (!(await verifyLineSignature(rawBody, request.headers.get("x-line-signature"), env.LINE_CHANNEL_SECRET))) return new Response("invalid signature", { status: 401 });
  const payload = parseJson(rawBody) as { events?: LineEvent[] } | null; if (!payload) return new Response("invalid JSON", { status: 400 }); const events = Array.isArray(payload.events) ? payload.events : []; if (events.length > 20) return new Response("too many events", { status: 413 });
  for (const event of events) ctx.waitUntil(processLineEvent(env, ctx, event).catch(e => console.error("V212_LINE_EVENT_FAILED", e instanceof Error ? (/^LINE_[A-Z0-9_]{1,40}/.exec(e.message)?.[0] ?? e.name) : "UNKNOWN"))); return new Response("OK");
};
export const handleV342Line = async (request: Request, env: V211Env & VersionEnv, ctx: ExecutionContext): Promise<Response> => { const { pathname } = new URL(request.url); return pathname === "/v213/readiness" ? edgeReadiness(request, env) : request.method === "POST" && pathname === "/webhook" ? handleWebhook(request, env, ctx) : new Response("Not found", { status: 404 }); };

// ================= Render check: every menu route renders without network or KV writes =================
const REPLY_URL = "https://api.line.me/v2/bot/message/reply", memoryKv = () => { const m = new Map<string, string>(); return { get: async (k: string) => m.get(k) ?? null, put: async (k: string, v: string) => { m.set(k, v); }, delete: async (k: string) => { m.delete(k); }, list: async () => ({ keys: [], list_complete: true }) } as unknown as KVNamespace; };
export const V346_RENDER_ROUTES: readonly string[] = [...new Set([...V342_RICH_MENU_ACTIONS.map(a => a.text), "選單", "系統狀態", "公司查詢", "宏觀產業分析", "期權教學", "全球期權來源狀態"])];
export const renderCheckV346 = async (env: V211Env): Promise<{ ok: boolean; routes: number; failed: string[]; line_calls: 0 }> => {
  const failed: string[] = [];
  for (const text of V346_RENDER_ROUTES) { let replies = 0; const stub = (async (input: RequestInfo | URL, init?: RequestInit) => { if (String(input) !== REPLY_URL) throw new Error("RENDER_CHECK_NETWORK_FORBIDDEN"); replies += (JSON.parse(String(init?.body)) as { messages: unknown[] }).messages.length; return new Response("{}", { status: 200 }); }) as typeof fetch;
    try { const dry = { ...env, TENANT_PRIVATE_CACHE: memoryKv(), EPHEMERAL_SECURITY_CACHE: memoryKv(), LINE_CHANNEL_ACCESS_TOKEN: "RENDER_CHECK_DRY_RUN", LINE_REPLY_FETCH: stub, GLOBAL_LIVE_FETCH: stub } as V211Env; await processAuthorizedLineEvent(dry, { waitUntil: () => { throw new Error("RENDER_CHECK_JOB_LANE_FORBIDDEN"); } } as unknown as ExecutionContext, { type: "message", replyToken: "RENDER_CHECK", message: { id: "RENDER_CHECK", type: "text", text } } as never, "render-check"); if (replies === 0) failed.push(text); } catch { failed.push(text); } }
  return { ok: failed.length === 0, routes: V346_RENDER_ROUTES.length, failed, line_calls: 0 };
};
