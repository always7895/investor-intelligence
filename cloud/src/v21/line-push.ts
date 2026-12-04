import { splitLineText } from "../core";
import { assertLineMessages, type LineOutboundMessage } from "../line-messages";
import { localizeLineMessages, localizeObservedStatusText } from "../v213/status-labels";
import { LinePushGateError, localDate, parseFlatPushObject, parseFreePushPolicy, pushDigest, reservePush, validateQuota, PUSH_DEADLINE_MS, type PushSlot } from "./line-push-policy";
export interface V21LinePushEnv { LINE_CHANNEL_ACCESS_TOKEN: string; LINE_FREE_PUSH_POLICY?: string; V213_BROADCAST_DEDUPE?: DurableObjectNamespace; FREE_ONLY_MODE?: string; PAID_FALLBACK_ENABLED?: string }
const API = "https://api.line.me/v2/bot", LINE_USER_ID_RE = /^U[0-9a-f]{32}$/i;
export const pushText = async (env: V21LinePushEnv, lineUserId: string, text: string, slot?: PushSlot) => pushMessages(env, lineUserId, splitLineText(localizeObservedStatusText(text), 4900, 5).map(c => ({ type: "text", text: c })), slot);
async function boundedJson(response: Response): Promise<Record<string, unknown>> {
  if (response.status !== 200 || !/^application\/json(?:\s*;|$)/i.test(response.headers.get("content-type") ?? "") || !response.body) { void response.body?.cancel().catch(() => {}); throw new LinePushGateError("LINE_PUSH_PREFLIGHT_UNAVAILABLE"); }
  const reader = response.body.getReader(), chunks: Uint8Array[] = []; let size = 0;
  try {
    for (;;) { const next = await reader.read(); if (next.done) break; size += next.value.byteLength; if (size > 4096) { void reader.cancel().catch(() => {}); throw new LinePushGateError("LINE_PUSH_PREFLIGHT_INVALID"); } chunks.push(next.value); }
  } finally { reader.releaseLock(); }
  const bytes = new Uint8Array(size); for (let off = 0, i = 0; i < chunks.length; i++) { bytes.set(chunks[i]!, off); off += chunks[i]!.byteLength; }
  try { return parseFlatPushObject(new TextDecoder("utf-8", { fatal: true }).decode(bytes)); } catch { throw new LinePushGateError("LINE_PUSH_PREFLIGHT_INVALID"); }
}
export async function pushMessages(env: V21LinePushEnv, lineUserId: string, messages: readonly LineOutboundMessage[], slot?: PushSlot): Promise<void> {
  if (typeof lineUserId !== "string" || !LINE_USER_ID_RE.test(lineUserId)) throw new LinePushGateError("V21_LINE_PUSH_TARGET_INVALID");
  const localized = localizeLineMessages(messages); assertLineMessages(localized); const policy = parseFreePushPolicy(env.LINE_FREE_PUSH_POLICY);
  if ((env.FREE_ONLY_MODE !== undefined && env.FREE_ONLY_MODE !== "true") || (env.PAID_FALLBACK_ENABLED !== undefined && env.PAID_FALLBACK_ENABLED !== "false")) throw new LinePushGateError("LINE_FREE_ONLY_REQUIRED");
  const namespace = env.V213_BROADCAST_DEDUPE; if (!namespace) throw new LinePushGateError("LINE_PUSH_BUDGET_REQUIRED");
  const cred = env.LINE_CHANNEL_ACCESS_TOKEN; if (typeof cred !== "string" || cred.length > 8192 || !/^[\x21-\x7e]+$/.test(cred)) throw new LinePushGateError("LINE_PUSH_CREDENTIAL_UNAVAILABLE");
  const body = JSON.stringify({ to: lineUserId, messages: localized, notificationDisabled: false }), controller = new AbortController();
  let phase = "PREFLIGHT", timer: ReturnType<typeof setTimeout>;
  const alive = () => { if (controller.signal.aborted) throw new LinePushGateError("LINE_PUSH_DEADLINE_EXCEEDED"); };
  const deadline = new Promise<never>((_, reject) => { timer = setTimeout(() => { controller.abort(); reject(new LinePushGateError("LINE_PUSH_DEADLINE_EXCEEDED")); }, PUSH_DEADLINE_MS); });
  const execute = async () => {
    const headers = { authorization: `Bearer ${cred}` }, get = async (p: string) => { alive(); return boundedJson(await fetch(`${API}${p}`, { method: "GET", headers, redirect: "manual", signal: controller.signal })); };
    const info = await get("/info"); if (typeof info.userId !== "string" || !LINE_USER_ID_RE.test(info.userId) || await pushDigest(info.userId) !== policy.channel_sha256) throw new LinePushGateError("LINE_PUSH_CHANNEL_MISMATCH");
    const usage = validateQuota(await get("/message/quota"), await get("/message/quota/consumption"), policy);
    alive(); phase = "BUDGET"; const day = localDate(Date.now()), retryKey = await reservePush(namespace, policy, usage, await pushDigest(body), slot, controller.signal);
    alive(); parseFreePushPolicy(JSON.stringify(policy)); if (localDate(Date.now()) !== day) throw new LinePushGateError("LINE_PUSH_DAY_CHANGED");
    phase = "TRANSPORT"; const res = await fetch(`${API}/message/push`, { method: "POST", redirect: "manual", signal: controller.signal, headers: { ...headers, "content-type": "application/json", "X-Line-Retry-Key": retryKey }, body });
    void res.body?.cancel().catch(() => {}); if (res.status !== 200) throw new LinePushGateError(`V21_LINE_PUSH_${res.status}`);
  };
  try { await Promise.race([execute(), deadline]); } catch (e) { if (e instanceof LinePushGateError) throw e; throw new LinePushGateError(phase === "TRANSPORT" ? "LINE_PUSH_TRANSPORT_UNCERTAIN" : `LINE_PUSH_${phase}_UNAVAILABLE`); } finally { clearTimeout(timer!); }
}