import { HEX64_RE, hasExactKeys, inInt, isRealDay, isRecord, jsonResponse, sha256Hex } from "../v213/shared-kit";
export interface FreePushPolicy { schema_version: 1; channel_sha256: string; billing_month: string; billing_timezone: string; free_message_limit: number; reviewed_at: string; free_plan_verified: true; paid_expansion_disabled: true }
export interface PushSlot { date: string; slot: "morning" | "evening" }
export class LinePushGateError extends Error {}
export const PUSH_DEADLINE_MS = 10_000, pushDigest = (text: string) => sha256Hex(text);
const UUID = /^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/, asObj = (v: unknown) => isRecord(v) ? v : {}, PUSH_ERRORS = ["LINE_PUSH_ALREADY_ATTEMPTED", "LINE_PUSH_PAYLOAD_CONFLICT", "LINE_FREE_QUOTA_EXHAUSTED", "LINE_PUSH_DAILY_LIMIT", "LINE_PUSH_LEDGER_INVALID", "LINE_PUSH_LEDGER_IDENTITY_INVALID"];
export function parseFlatPushObject(text: string): Record<string, unknown> {
  const v: unknown = JSON.parse(text); if (!isRecord(v) || Object.values(v).some(i => i !== null && typeof i === "object")) throw new Error("FLAT_OBJECT_REQUIRED");
  const seen = new Set<string>(); for (const tok of text.matchAll(/"(?:\\.|[^"\\])*"/g)) { if (!/^\s*:/.test(text.slice(tok.index! + tok[0].length))) continue; const key = JSON.parse(tok[0]) as string; if (seen.has(key)) throw new Error("DUPLICATE_KEY"); seen.add(key); }
  return v;
}
export const localDate = (now: number, timeZone = "Asia/Taipei"): string => { const parts = new Intl.DateTimeFormat("en-US", { timeZone, year: "numeric", month: "2-digit", day: "2-digit" }).formatToParts(new Date(now)); return ["year", "month", "day"].map(t => parts.find(p => p.type === t)!.value).join("-"); };
export function parseFreePushPolicy(raw: unknown, now = Date.now()): FreePushPolicy {
  if (typeof raw !== "string" || !raw || raw.length > 4096) throw new LinePushGateError("LINE_FREE_PLAN_REVIEW_REQUIRED");
  try {
    const v = parseFlatPushObject(raw), rev = typeof v.reviewed_at === "string" ? Date.parse(v.reviewed_at) : NaN;
    if (!hasExactKeys(v, ["schema_version", "channel_sha256", "billing_month", "billing_timezone", "free_message_limit", "reviewed_at", "free_plan_verified", "paid_expansion_disabled"])
      || v.schema_version !== 1 || v.free_plan_verified !== true || v.paid_expansion_disabled !== true || typeof v.channel_sha256 !== "string" || !HEX64_RE.test(v.channel_sha256)
      || typeof v.billing_month !== "string" || !/^\d{4}-\d{2}$/.test(v.billing_month) || typeof v.billing_timezone !== "string" || v.billing_timezone.length > 80 || !inInt(v.free_message_limit, 1, 1_000_000) || !Number.isFinite(rev) || new Date(rev).toISOString() !== v.reviewed_at || rev > now || now - rev > 31 * 86400_000
      || localDate(rev, v.billing_timezone).slice(0, 7) !== v.billing_month || localDate(now, v.billing_timezone).slice(0, 7) !== v.billing_month) throw new Error();
    return v as unknown as FreePushPolicy;
  } catch { throw new LinePushGateError("LINE_FREE_PLAN_REVIEW_INVALID_OR_EXPIRED"); }
}
export function validateQuota(quota: unknown, consumption: unknown, policy: FreePushPolicy): number {
  const q = asObj(quota), c = asObj(consumption);
  if (!hasExactKeys(q, ["type", "value"]) || q.type !== "limited" || !inInt(q.value, 0, Number.MAX_SAFE_INTEGER) || q.value !== policy.free_message_limit || !hasExactKeys(c, ["totalUsage"]) || !inInt(c.totalUsage, 0, Number.MAX_SAFE_INTEGER)) throw new LinePushGateError("LINE_FREE_QUOTA_UNVERIFIED");
  if (c.totalUsage >= q.value) throw new LinePushGateError("LINE_FREE_QUOTA_EXHAUSTED"); return c.totalUsage;
}
export async function reserveFreePush(state: DurableObjectState, body: Record<string, unknown>): Promise<Response> {
  try {
    if (!hasExactKeys(body, ["action", "policy", "usage", "operation_sha256", "body_sha256", "day"]) || body.action !== "reserve_push" || typeof body.operation_sha256 !== "string" || !HEX64_RE.test(body.operation_sha256) || typeof body.body_sha256 !== "string" || !HEX64_RE.test(body.body_sha256) || body.day !== localDate(Date.now()) || !inInt(body.usage, 0, Number.MAX_SAFE_INTEGER)) throw new LinePushGateError("LINE_PUSH_RESERVATION_INVALID");
    const policy = parseFreePushPolicy(body.policy), usage = body.usage, op = body.operation_sha256, digest = body.body_sha256, day = String(body.day);
    return await state.storage.transaction(async txn => {
      const ledger = await txn.get<Record<string, unknown>>("push:ledger"); if (ledger === undefined && (await txn.list({ prefix: "push:", limit: 1 })).size) throw new LinePushGateError("LINE_PUSH_LEDGER_INVALID");
      if (ledger !== undefined) {
        if (!hasExactKeys(asObj(ledger), ["schema_version", "channel_sha256", "billing_timezone", "month", "limit", "usage_high_water", "reserved_month", "day", "reserved_day"]) || ledger.schema_version !== 1 || typeof ledger.month !== "string" || !isRealDay(`${ledger.month}-01`) || ledger.month > policy.billing_month || !isRealDay(ledger.day) || ledger.day > day || !inInt(ledger.limit, 0, Number.MAX_SAFE_INTEGER) || !inInt(ledger.usage_high_water, 0, Number.MAX_SAFE_INTEGER) || !inInt(ledger.reserved_month, 0, Number.MAX_SAFE_INTEGER) || !inInt(ledger.reserved_day, 0, 2)) throw new LinePushGateError("LINE_PUSH_LEDGER_INVALID");
        if (ledger.channel_sha256 !== policy.channel_sha256 || ledger.billing_timezone !== policy.billing_timezone || (ledger.month === policy.billing_month && ledger.limit !== policy.free_message_limit)) throw new LinePushGateError("LINE_PUSH_LEDGER_IDENTITY_INVALID");
      }
      const attemptKey = `push:attempt:${op}`, prior = await txn.get<Record<string, unknown>>(attemptKey);
      if (prior !== undefined) {
        if (!hasExactKeys(asObj(prior), ["schema_version", "body_sha256", "retry_key", "reserved_at"]) || prior.schema_version !== 1 || typeof prior.body_sha256 !== "string" || !HEX64_RE.test(prior.body_sha256) || typeof prior.retry_key !== "string" || !UUID.test(prior.retry_key) || typeof prior.reserved_at !== "string" || !Number.isFinite(Date.parse(prior.reserved_at)) || new Date(prior.reserved_at).toISOString() !== prior.reserved_at) throw new LinePushGateError("LINE_PUSH_LEDGER_INVALID");
        throw new LinePushGateError(prior.body_sha256 === digest ? "LINE_PUSH_ALREADY_ATTEMPTED" : "LINE_PUSH_PAYLOAD_CONFLICT");
      }
      const sameMonth = ledger?.month === policy.billing_month, reserved = sameMonth ? Number(ledger!.reserved_month) : 0, used = Math.max(sameMonth ? Number(ledger!.usage_high_water) : 0, usage), today = ledger?.day === day ? Number(ledger!.reserved_day) : 0;
      if (used + reserved + 1 > policy.free_message_limit) throw new LinePushGateError("LINE_FREE_QUOTA_EXHAUSTED"); if (today >= 2) throw new LinePushGateError("LINE_PUSH_DAILY_LIMIT");
      parseFreePushPolicy(body.policy); if (day !== localDate(Date.now())) throw new LinePushGateError("LINE_PUSH_SLOT_INVALID");
      const retryKey = crypto.randomUUID();
      await txn.put({ "push:ledger": { schema_version: 1, channel_sha256: policy.channel_sha256, billing_timezone: policy.billing_timezone, month: policy.billing_month, limit: policy.free_message_limit, usage_high_water: used, reserved_month: reserved + 1, day, reserved_day: today + 1 }, [attemptKey]: { schema_version: 1, body_sha256: digest, retry_key: retryKey, reserved_at: new Date().toISOString() } });
      return jsonResponse({ reserved: true, retry_key: retryKey, operation_sha256: op, body_sha256: digest });
    });
  } catch (e) { return jsonResponse({ error: e instanceof LinePushGateError ? e.message : "LINE_PUSH_BUDGET_UNAVAILABLE" }, 409); }
}
export async function reservePush(namespace: DurableObjectNamespace, policy: FreePushPolicy, usage: number, bodySha: string, slot: PushSlot | undefined, signal: AbortSignal): Promise<string> {
  const day = localDate(Date.now()); if (slot && (slot.date !== day || (slot.slot !== "morning" && slot.slot !== "evening"))) throw new LinePushGateError("LINE_PUSH_SLOT_INVALID");
  const operation = await pushDigest(slot ? `scheduled:${day}:${slot.slot}` : `manual:${bodySha}`); if (signal.aborted) throw new LinePushGateError("LINE_PUSH_DEADLINE_EXCEEDED");
  const res = await namespace.get(namespace.idFromName(`v213:free-push:${policy.channel_sha256}`)).fetch("https://dedupe.internal/action", { method: "POST", signal, headers: { "content-type": "application/json" }, body: JSON.stringify({ action: "reserve_push", policy: JSON.stringify(policy), usage, operation_sha256: operation, body_sha256: bodySha, day }) });
  const val = asObj(await res.json());
  if (!res.ok) throw new LinePushGateError(typeof val.error === "string" && PUSH_ERRORS.includes(val.error) ? val.error : "LINE_PUSH_BUDGET_UNAVAILABLE");
  if (!hasExactKeys(val, ["reserved", "retry_key", "operation_sha256", "body_sha256"]) || val.reserved !== true || val.operation_sha256 !== operation || val.body_sha256 !== bodySha || typeof val.retry_key !== "string" || !UUID.test(val.retry_key)) throw new LinePushGateError("LINE_PUSH_RESERVATION_UNVERIFIED");
  return val.retry_key;
}