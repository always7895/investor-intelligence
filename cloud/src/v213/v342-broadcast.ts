import type { V213BroadcastEnv, V213BroadcastSlot } from "./broadcast";
import { readV342Sealed, buildV342Top20Messages } from "./v342-sec-growth";
import { pinPublicSnapshot } from "./public-snapshot";
import { runV213BroadcastOnce } from "./broadcast-dedupe";
import { getOwnerPushTarget } from "../v21/owner-storage";
import { pushMessages } from "../v21/line-push";
import { localDate } from "../v21/line-push-policy";
import { SEAL_STALE_AFTER_MS } from "./report-age";
import { envBool, isRecord, parseJson } from "./shared-kit";
export type V342BroadcastEnv = V213BroadcastEnv & { V21_SCHEDULED_PUSH_ENABLED?: string; V213_BROADCAST_DEDUPE?: DurableObjectNamespace };
const MAX_PUSH_DATA_AGE = 4 * 60 * 60 * 1000, SLOT_FAILURES = new Set(["sealed_source_unavailable", "qualified_sec_report_unavailable", "stale", "dedupe_unavailable", "delivery_unknown"]);
export const HEARTBEAT_CRON = "40 * * * *";
export async function broadcastV342Sec(env: V342BroadcastEnv, slot: V213BroadcastSlot, now = Date.now()): Promise<Record<string, unknown>> {
  if (!["morning", "evening", "test"].includes(slot)) return { status: "unsupported_slot" };
  if (slot !== "test" && !envBool(env.V21_SCHEDULED_PUSH_ENABLED)) return { status: "disabled", sent: 0 };
  const view = await pinPublicSnapshot(env); if (view.kind !== "snapshot" || view.integrity !== "sealed" || !view.runId) return { status: "sealed_source_unavailable", sent: 0 };
  const report = await readV342Sealed(env); if (!report || report.published !== true || report.publication_status !== "QUALIFIED") return { status: "qualified_sec_report_unavailable", sent: 0 };
  const generated = Date.parse(report.generated_at); if (!Number.isFinite(generated) || generated > now + 120000 || generated < now - MAX_PUSH_DATA_AGE) return { status: "stale", sent: 0 };
  const owner = await getOwnerPushTarget(env); if (!owner) return { status: "owner_not_paired", sent: 0 };
  if (!env.V213_BROADCAST_DEDUPE) return { status: "dedupe_unavailable", sent: 0 };
  const messages = buildV342Top20Messages(report), res = await runV213BroadcastOnce(env.V213_BROADCAST_DEDUPE, `v342:sec-growth:${view.runId}`, () => pushMessages(env, owner.lineUserId, messages, slot === "test" ? undefined : { date: localDate(now), slot }));
  return { status: res.status, slot, run_id: view.runId, format: "v342_sec_growth_no_quote", sent: res.status === "sent" ? messages.length : 0, model_calls: 0 };
}
async function pushOwnerOnce(env: V342BroadcastEnv, key: string, text: string): Promise<string> {
  try {
    const owner = await getOwnerPushTarget(env); if (!owner || !env.V213_BROADCAST_DEDUPE) return "alert_skipped";
    const r = await runV213BroadcastOnce(env.V213_BROADCAST_DEDUPE, key, () => pushMessages(env, owner.lineUserId, [{ type: "text", text }]));
    return r.status === "sent" ? "alert_sent" : `alert_${r.status}`;
  } catch { return "alert_error"; }
}
export const alertOwnerSlotFailure = (env: V342BroadcastEnv, slot: V213BroadcastSlot, reason: string, now = Date.now()): Promise<string> => {
  const hour = new Date(now).toISOString().slice(0, 13);
  return pushOwnerOnce(env, `v346:slot-fail:${hour}:${slot}`, `【排程失敗】${slot}（${hour.slice(11)}Z）時段未送出：${reason}。請查看 state/STATUS.md。`);
};
export async function heartbeatV342(env: V342BroadcastEnv, now = Date.now()): Promise<Record<string, unknown>> {
  if (!envBool(env.V21_SCHEDULED_PUSH_ENABLED)) return { status: "disabled", sent: 0 };
  let pointer: Record<string, unknown> | null = null, readFailed = false;
  try { const text = await env.PUBLIC_CACHE.get("snapshot:current", "text"), raw = typeof text === "string" && text.length <= 2048 ? parseJson(text) : null; pointer = isRecord(raw) ? raw : null; } catch { readFailed = true; }
  const stamp = Date.parse(String(pointer?.promoted_at ?? pointer?.public_data_as_of ?? "")), run = typeof pointer?.run_id === "string" && /^[A-Za-z0-9._:-]{1,64}$/.test(pointer.run_id) ? pointer.run_id : null;
  if (run && Number.isFinite(stamp) && now - stamp <= SEAL_STALE_AFTER_MS) return { status: "fresh", age_hours: Math.max(0, Math.floor((now - stamp) / 36e5)), sent: 0 };
  const readable = run !== null && Number.isFinite(stamp), hours = readable ? Math.floor((now - stamp) / 36e5) : null;
  const text = `【排程中斷】已封存資料${readable ? `自 ${new Date(stamp).toISOString().slice(0, 16)}Z 起已 ${hours} 小時未更新` : "無法讀取封存指標"}，本機排程可能已停止。請查看 state/STATUS.md。`;
  const key = readable ? `v349:heartbeat:${run}:${new Date(stamp + SEAL_STALE_AFTER_MS).toISOString().slice(0, 13)}` : `v349:heartbeat:none:${new Date(now).toISOString().slice(0, 10)}`;
  return { status: readable ? "stale_pointer" : readFailed ? "kv_read_failed" : "pointer_unreadable", age_hours: hours, sent: 0, alert: await pushOwnerOnce(env, key, text) };
}
export async function scheduledV342Sec(env: V342BroadcastEnv, cron: string, now: number): Promise<Record<string, unknown>> {
  if (cron === HEARTBEAT_CRON) return heartbeatV342(env, now);
  const slot: V213BroadcastSlot | undefined = cron === "0 2 * * *" ? "morning" : cron === "0 10 * * *" || cron === "0 18 * * *" ? "evening" : undefined;
  if (!slot) return { status: "unsupported_cron", sent: 0 };
  let result: Record<string, unknown>;
  try { result = await broadcastV342Sec(env, slot, now); } catch (e) { result = { status: "slot_error", sent: 0, reason: e instanceof Error ? e.message.slice(0, 60) : "UNKNOWN" }; }
  const st = String(result.status); if (st === "slot_error" || SLOT_FAILURES.has(st)) result.alert = await alertOwnerSlotFailure(env, slot, String(result.reason ?? st), now);
  return result;
}