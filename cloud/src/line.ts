import { splitLineText } from "./core";
import { localizeObservedStatusText } from "./v213/status-labels";
import { hashOpaqueId, verifyLineSignature, type LineSourceIdentity, type SecurityEnv } from "./security";
import { numClamp } from "./v213/shared-kit";
export interface LineEnv extends SecurityEnv { EPHEMERAL_SECURITY_CACHE: KVNamespace; LINE_CHANNEL_SECRET: string; LINE_CHANNEL_ACCESS_TOKEN: string; MAX_REQUESTS_PER_MINUTE?: string; MAX_WEBHOOK_AGE_SECONDS?: string; LINE_REPLY_FETCH?: typeof fetch }
export interface LineTextMessage { id: string; type: "text"; text: string }
export interface LineEvent { type: string; webhookEventId?: string; replyToken?: string; timestamp?: number; source?: LineSourceIdentity; message?: LineTextMessage | Record<string, unknown>; postback?: { data?: string }; deliveryContext?: { isRedelivery?: boolean } }
export { verifyLineSignature };
const REPLY_URL = "https://api.line.me/v2/bot/message/reply", eventKey = async (id: string) => `line:event:${await hashOpaqueId(id)}`;
export function eventIsFresh(event: LineEvent, env: LineEnv): boolean {
  if (!event.timestamp) return true;
  const maxAge = numClamp(env.MAX_WEBHOOK_AGE_SECONDS, 600, 60, Infinity);
  return Math.max(0, Date.now() - event.timestamp) / 1000 <= (event.deliveryContext?.isRedelivery ? Math.max(maxAge, 86400) : maxAge);
}
export async function claimEvent(env: LineEnv, eventId: string | undefined): Promise<boolean> {
  if (!eventId) return true; const key = await eventKey(eventId); if (await env.EPHEMERAL_SECURITY_CACHE.get(key)) return false;
  await env.EPHEMERAL_SECURITY_CACHE.put(key, "processing", { expirationTtl: 120 }); return true;
}
export const completeEvent = async (env: LineEnv, eventId: string | undefined): Promise<void> => { if (eventId) await env.EPHEMERAL_SECURITY_CACHE.put(await eventKey(eventId), "done", { expirationTtl: 86400 }); };
export async function releaseEvent(env: LineEnv, eventId: string | undefined): Promise<void> {
  if (!eventId) return; const key = await eventKey(eventId); if (await env.EPHEMERAL_SECURITY_CACHE.get(key) === "processing") await env.EPHEMERAL_SECURITY_CACHE.delete(key);
}
export async function rateLimit(env: LineEnv, tenantId: string, intent: string): Promise<boolean> {
  const limit = numClamp(env.MAX_REQUESTS_PER_MINUTE, 12, 1, Infinity), key = `rate:${tenantId}:${intent}:${Math.floor(Date.now() / 60000)}`;
  const cur = Number((await env.EPHEMERAL_SECURITY_CACHE.get(key)) ?? "0"); if (Number.isFinite(cur) && cur >= limit) return false;
  await env.EPHEMERAL_SECURITY_CACHE.put(key, String((Number.isFinite(cur) ? cur : 0) + 1), { expirationTtl: 120 }); return true;
}
export async function replyText(env: LineEnv, replyToken: string, text: string): Promise<void> {
  const res = await (env.LINE_REPLY_FETCH ?? fetch)(REPLY_URL, {
    method: "POST", headers: { "content-type": "application/json", authorization: `Bearer ${env.LINE_CHANNEL_ACCESS_TOKEN}` },
    body: JSON.stringify({ replyToken, messages: splitLineText(localizeObservedStatusText(text), 4900, 5).map(chunk => ({ type: "text", text: chunk })) }),
  });
  if (!res.ok) throw new Error(`LINE_REPLY_${res.status};request_id=${res.headers.get("x-line-request-id") ?? "unknown"}`);
}
