import { parseQuery } from "../core";
import { manualOptionQuoteAnswer } from "../manual-options";
import { isOwnerTenant } from "../v21/owner-storage";
export type LineAccessMode = "owner_only" | "all_friends";
type OwnerState = "owner" | "not_owner" | "lookup_failed";
type LineAccessScope = "OWNER_ONLY" | "PER_FRIEND_OWN_DATA" | "ALL_FRIENDS";
type LineRequestKind = "follow" | "unpair" | "notification_status" | "pairing" | "delete_data" | "job_result" | "memory" | "general_qa" | "manual_option" | "portfolio_refusal" | "public_read";
export interface LineRequestClass { scope: LineAccessScope; kind: LineRequestKind }
export interface LineAccessContext { mode: LineAccessMode; ownerState: OwnerState }
export const lineAccessMode = (env: { V213_LINE_ACCESS_MODE?: unknown }): LineAccessMode => env.V213_LINE_ACCESS_MODE === "all_friends" ? "all_friends" : "owner_only";
export const OWNER_ONLY_REPLY = "此功能僅限服務擁有者使用。Top 20、瓶頸榜、期權觀察、個股查詢與 AI 問答都可以直接使用，輸入「說明」查看。", FRIEND_SERVICE_BUSY_REPLY = "服務目前忙碌或暫時無法處理，這則訊息沒有被處理，請稍後再試。", FRIEND_RATE_REPLY = "請求過於頻繁，請稍後再試。";
export const FRIEND_KV_ACTION_LIMIT_REPLY = "資料管理指令（刪除資料、記憶設定）每日次數有限，今日已達上限，請明天（台北時間 00:00 後）再試。", FRIEND_AI_MINUTE_LIMIT_REPLY = "AI 問答每分鐘最多 3 次，請稍後再試。", FRIEND_EDUCATION_SENTENCE = "本服務只提供公開資料的教育性研究與觀察，不提供個人化投資建議，也不接受或處理你的持倉、帳戶或券商資料。";
export const friendDeleteReply = (deleted: number) => `你的 tenant-scoped 對話／工作資料已刪除（${deleted} 個項目）。`;
const OWNER_PATTERNS: Array<[RegExp, LineRequestKind]> = [[/^(?:取消配對|取消配对|unpair)$/i, "unpair"], [/^(?:通知狀態|通知状态|notification status)$/i, "notification_status"], [/^(?:配對|配对|pair)\s+/i, "pairing"]], MEM_INTENTS = new Set(["memory_status", "memory_enable", "memory_disable", "memory_clear"]);
export function classifyLineRequest(eventType: string, text: string | null): LineRequestClass {
  if (eventType === "follow") return { scope: "ALL_FRIENDS", kind: "follow" }; const norm = (text ?? "").normalize("NFKC").trim();
  for (const [re, kind] of OWNER_PATTERNS) if (re.test(norm)) return { scope: "OWNER_ONLY", kind };
  if (text === null) return { scope: "ALL_FRIENDS", kind: "public_read" }; if (manualOptionQuoteAnswer(text) !== null) return { scope: "ALL_FRIENDS", kind: "manual_option" };
  const { intent } = parseQuery(text); if (intent === "delete_data" || intent === "job_result" || intent === "general_qa") return { scope: "PER_FRIEND_OWN_DATA", kind: intent };
  return MEM_INTENTS.has(intent) ? { scope: "PER_FRIEND_OWN_DATA", kind: "memory" } : { scope: "ALL_FRIENDS", kind: intent === "portfolio" ? "portfolio_refusal" : "public_read" };
}
export function decideLineAccess(mode: LineAccessMode, ownerState: OwnerState, sourceType: string, cls: LineRequestClass): "allow" | "deny_silent" | "owner_only_reply" {
  if (sourceType !== "user") return "deny_silent"; if (ownerState === "owner") return "allow";
  if (mode !== "all_friends") return cls.kind === "pairing" && ownerState === "not_owner" ? "allow" : "deny_silent";
  return cls.scope !== "OWNER_ONLY" ? "allow" : cls.kind === "pairing" ? (ownerState === "not_owner" ? "allow" : "deny_silent") : "owner_only_reply";
}
export const resolveOwnerState = async (env: Parameters<typeof isOwnerTenant>[0], tenantId: string): Promise<OwnerState> => { try { return (await isOwnerTenant(env, tenantId)) ? "owner" : "not_owner"; } catch { return "lookup_failed"; } };
