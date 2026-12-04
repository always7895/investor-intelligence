import { parseQuery } from "../core";
import { manualOptionQuoteAnswer } from "../manual-options";
import { isOwnerTenant } from "../v21/owner-storage";
import { hasPersonalDisclosure } from "../v213/shared-kit";
export type LineAccessMode = "owner_only" | "all_friends";
export type OwnerState = "owner" | "not_owner" | "lookup_failed";
export type LineAccessScope = "OWNER_ONLY" | "PER_FRIEND_OWN_DATA" | "ALL_FRIENDS";
export type LineRequestKind = "follow" | "unpair" | "notification_status" | "pairing" | "delete_data" | "job_result" | "memory" | "general_qa" | "manual_option" | "portfolio_refusal" | "public_read";
export type LineAccessDecision = "allow" | "deny_silent" | "owner_only_reply";
export interface LineRequestClass { scope: LineAccessScope; kind: LineRequestKind }
export interface LineAccessContext { mode: LineAccessMode; ownerState: OwnerState }
export const lineAccessMode = (env: { V213_LINE_ACCESS_MODE?: unknown }): LineAccessMode => env.V213_LINE_ACCESS_MODE === "all_friends" ? "all_friends" : "owner_only";
export const OWNER_ONLY_REPLY = "此功能僅限服務擁有者使用。Top 20、瓶頸榜、期權觀察、個股查詢與 AI 問答都可以直接使用，輸入「說明」查看。";
export const FRIEND_AI_BUSY_REPLY = "目前 AI 問答暫時無法處理，這則問題沒有被處理，請稍後再試。Top 20、瓶頸榜、期權等公開查詢不受影響。", FRIEND_SERVICE_BUSY_REPLY = "服務目前忙碌或暫時無法處理，這則訊息沒有被處理，請稍後再試。";
export const FRIEND_AI_OWN_BUSY_REPLY = "你前一個 AI 問題還在處理中，請等它回覆後再問。", FRIEND_RATE_REPLY = "請求過於頻繁，請稍後再試。";
export const FRIEND_KV_ACTION_LIMIT_REPLY = "資料管理指令（刪除資料、記憶設定）每日次數有限，今日已達上限，請明天（台北時間 00:00 後）再試。", FRIEND_AI_MINUTE_LIMIT_REPLY = "AI 問答每分鐘最多 3 次，請稍後再試。";
export const FRIEND_AI_DAY_LIMIT_REPLY = "今日 AI 問答次數已達上限（每日 30 次），請明天（台北時間 00:00 後）再試。", FRIEND_EDUCATION_SENTENCE = "本服務只提供公開資料的教育性研究與觀察，不提供個人化投資建議，也不接受或處理你的持倉、帳戶或券商資料。";
export const FRIEND_PORTFOLIO_REFUSAL = "本服務只處理公開資料，不接受也不提供個人持倉、帳戶或券商資料。請改問公開的產業、個股或期權觀察。";
export const friendDeleteReply = (deleted: number) => `你的 tenant-scoped 對話／工作資料已刪除（${deleted} 個項目）。`;
export const friendJobReply = (id: string) => `問題已收到，參考編號 ${id}。請稍後在這個聊天室輸入「查看結果 ${id}」，1 小時內有效；推播僅限擁有者，只有你自己的聊天室能查看這個結果。`;
const OWNER_PATTERNS: Array<[RegExp, LineRequestKind]> = [[/^(?:取消配對|取消配对|unpair)$/i, "unpair"], [/^(?:通知狀態|通知状态|notification status)$/i, "notification_status"], [/^(?:配對|配对|pair)\s+/i, "pairing"]];
const MEM_INTENTS = new Set(["memory_status", "memory_enable", "memory_disable", "memory_clear"]);
export function classifyLineRequest(eventType: string, text: string | null): LineRequestClass {
  if (eventType === "follow") return { scope: "ALL_FRIENDS", kind: "follow" };
  const norm = (text ?? "").normalize("NFKC").trim();
  for (const [re, kind] of OWNER_PATTERNS) if (re.test(norm)) return { scope: "OWNER_ONLY", kind };
  if (text === null) return { scope: "ALL_FRIENDS", kind: "public_read" };
  if (manualOptionQuoteAnswer(text) !== null) return { scope: "ALL_FRIENDS", kind: "manual_option" };
  const { intent } = parseQuery(text);
  if (intent === "delete_data" || intent === "job_result" || intent === "general_qa") return { scope: "PER_FRIEND_OWN_DATA", kind: intent };
  return MEM_INTENTS.has(intent) ? { scope: "PER_FRIEND_OWN_DATA", kind: "memory" } : { scope: "ALL_FRIENDS", kind: intent === "portfolio" ? "portfolio_refusal" : "public_read" };
}
export function decideLineAccess(mode: LineAccessMode, ownerState: OwnerState, sourceType: string, cls: LineRequestClass): LineAccessDecision {
  if (sourceType !== "user") return "deny_silent"; if (ownerState === "owner") return "allow";
  if (mode !== "all_friends") return cls.kind === "pairing" && ownerState === "not_owner" ? "allow" : "deny_silent";
  return cls.scope !== "OWNER_ONLY" ? "allow" : cls.kind === "pairing" ? (ownerState === "not_owner" ? "allow" : "deny_silent") : "owner_only_reply";
}
export const resolveOwnerState = async (env: Parameters<typeof isOwnerTenant>[0], tenantId: string): Promise<OwnerState> => { try { return (await isOwnerTenant(env, tenantId)) ? "owner" : "not_owner"; } catch { return "lookup_failed"; } };
export const friendPortfolioDisclosure = hasPersonalDisclosure;
export function friendPreModelRefusal(q: string, maxChars: unknown): string | null {
  const n = Number(maxChars ?? "3000"), limit = Number.isFinite(n) ? Math.max(200, n) : 3000;
  return q.length > limit ? `問題過長（上限 ${limit} 字）。` : hasPersonalDisclosure(q) ? FRIEND_PORTFOLIO_REFUSAL : null;
}