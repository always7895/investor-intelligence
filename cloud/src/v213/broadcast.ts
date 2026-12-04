import { runV213BroadcastOnce } from "./broadcast-dedupe";
import type { StorageEnv } from "../storage";
import { pinPublicSnapshot } from "./public-snapshot";
import { getOwnerPushTarget } from "../v21/owner-storage";
import { pushMessages, type V21LinePushEnv } from "../v21/line-push";
import { localDate } from "../v21/line-push-policy";
import { parseV21Top20 } from "../v21/top20";
import { readV213Top20Report, v213FieldLocale, v213ReportTimesAreFresh, v213EvidenceWithinWindow } from "./top20-report";
import { buildV213Top20Messages } from "./top20-presentation";
import { envBool } from "./shared-kit";
export interface V213BroadcastEnv extends StorageEnv, V21LinePushEnv { V213_BROADCAST_DEDUPE?: DurableObjectNamespace; V21_SCHEDULED_PUSH_ENABLED?: string; V21_TOP20_MAX_AGE_SECONDS?: string; V213_FIELD_LOCALE?: string; V213_LINE_PRESENTATION?: string }
export type V213BroadcastSlot = "morning" | "evening" | "test";
export async function broadcastV213Top20(env: V213BroadcastEnv, slot: V213BroadcastSlot, now = Date.now()): Promise<Record<string, unknown>> {
  if (slot !== "test" && !envBool(env.V21_SCHEDULED_PUSH_ENABLED)) return { status: "disabled" };
  const owner = await getOwnerPushTarget(env); if (!owner) return { status: "owner_not_paired" };
  const view = await pinPublicSnapshot(env), records = parseV21Top20(await view.json<unknown>(["v21:top20:latest"])); if (!records) return { status: "top20_unavailable" };
  const report = await readV213Top20Report(view); if (!report) return { status: "top20_report_unavailable" };
  if (report.records.some((i, idx) => i.ticker !== records[idx]?.ticker)) return { status: "top20_report_order_mismatch" };
  const stamp = (await view.text(["last_successful_pipeline_timestamp"])) ?? "";
  if (!v213ReportTimesAreFresh(env, stamp, [report.generated_at])
    || !(await v213EvidenceWithinWindow(report.records.map(r => ({ freshAsOf: r.orders_state_as_of, retrievedAt: r.retrieved_at, evidenceClass: r.evidence_class, sealTime: report.generated_at }))))) return { status: "stale" };
  const locale = v213FieldLocale(env.V213_FIELD_LOCALE), runId = view.runId ?? "unknown", date = localDate(now);
  const messages = buildV213Top20Messages(report, locale, env.V213_LINE_PRESENTATION === "text" ? "text" : "flex");
  if (slot === "test") await pushMessages(env, owner.lineUserId, messages);
  else {
    if (!env.V213_BROADCAST_DEDUPE) return { status: "dedupe_unavailable" };
    const delivery = await runV213BroadcastOnce(env.V213_BROADCAST_DEDUPE, `v213:broadcast:${date}:${slot}:${runId}`, () => pushMessages(env, owner.lineUserId, messages, { date, slot }));
    if (delivery.status !== "sent") return { status: delivery.status };
  }
  return { status: "sent", slot, run_id: runId, count: 20, format: "v213_seven_fields", field_locale: locale };
}
export const scheduledV213Broadcast = (env: V213BroadcastEnv, cron: string, now: number) =>
  cron === "0 0 * * *" ? broadcastV213Top20(env, "morning", now) : cron === "0 13 * * *" ? broadcastV213Top20(env, "evening", now) : Promise.resolve({ status: "unsupported_cron" });
