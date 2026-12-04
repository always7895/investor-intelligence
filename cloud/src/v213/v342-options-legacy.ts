import { parseQuery, type ParsedQuery } from "../core";
import type { LineOutboundMessage } from "../line-messages";
import type { StorageEnv } from "../storage";
import { OPTIONS_SHARD_KEYS, optionTickerKeys } from "./market-observations";
import { V342_OPTIONS_MAX_AGE_MS } from "./options-max-age";
import { GLOBAL_SOURCE_STATUS_COMMAND, isGlobalSourceStatusCommand } from "./option-routes";
import { pinPublicSnapshot } from "./public-snapshot";
import { isRecord } from "./shared-kit";
import { v213PublicLineAnswer } from "./v342-public-answer";
import { parseV351CompanyDeepFor, VM_COMPANY_DEEP_KEY } from "./v345-view-models";
import { hvText, type V349Hv, type V349Options } from "./v349-deep";
type Env = StorageEnv & { V213_LINE_PRESENTATION?: string };
const MAX_AGE_MS = V342_OPTIONS_MAX_AGE_MS, OPT_EDU = /^(?:期權教學|期權策略教學|期權教學範例|期權策略範例)(?:\s+[a-zA-Z0-9_\u4e00-\u9fa5]+)?(?:\s*文字)?$/i, GLOBAL_ALIAS = /^(?:全球期權來源狀態|全球期权来源状态)(?:\s*文字)?$/;
const UNAVAIL_ALT = /期權報價不可用 · ([A-Za-z0-9][A-Za-z0-9.\-]{0,14}) (每週期權|每月期權|期權)/, UNAVAIL_COMPACT_ALT = /^([A-Za-z0-9][A-Za-z0-9.\-]{0,14}) (每週期權|每月期權|期權)/;
const UNAVAIL_COMPACT_TEXT = /^【期權｜([A-Za-z0-9][A-Za-z0-9.\-]{0,14})】.{0,40}?目前沒有可顯示的公開(每週期權|每月期權|期權)報價/, TICKER_RE = /^[A-Za-z0-9][A-Za-z0-9.\-]{0,14}$/;
export const v342IsLegacyOptionRequest = (q: ParsedQuery) => /期權|期权|選擇權|选择权|covered\s*call|options?|option\s*data|全球期權/.test(q.normalized.toLowerCase());
export function v342OriginalOptionsSourceStatus(body: unknown, now = Date.now()): { fresh: boolean; as_of: string | null; reason: "FRESH" | "STALE" | "ABSENT_OR_UNVERIFIED" } {
  if (!isRecord(body) || typeof body.generated_at !== "string") return { fresh: false, as_of: null, reason: "ABSENT_OR_UNVERIFIED" };
  const stamp = Date.parse(body.generated_at); if (!Number.isFinite(stamp) || !/^\d{4}-\d{2}-\d{2}T/.test(body.generated_at)) return { fresh: false, as_of: null, reason: "ABSENT_OR_UNVERIFIED" };
  return stamp > now + 300000 || now - stamp > MAX_AGE_MS ? { fresh: false, as_of: body.generated_at, reason: "STALE" } : { fresh: true, as_of: body.generated_at, reason: "FRESH" };
}
export async function v342LegacyOptionsAnswer(env: Env, query: ParsedQuery): Promise<LineOutboundMessage[] | string | null> {
  if (!v342IsLegacyOptionRequest(query)) return null; const cmd = query.normalized.replace(/[\s。.!?~～]+$/u, "");
  if (OPT_EDU.test(cmd) || isGlobalSourceStatusCommand(cmd) || GLOBAL_ALIAS.test(cmd)) {
    const mapped = GLOBAL_ALIAS.test(cmd) ? { ...query, normalized: GLOBAL_SOURCE_STATUS_COMMAND + (/文字\s*$/i.test(cmd) ? " 文字" : "") } : query;
    return v213PublicLineAnswer(env as Parameters<typeof v213PublicLineAnswer>[0], mapped, { optionsMaxAgeMs: MAX_AGE_MS });
  }
  const view = await pinPublicSnapshot(env); if (view.integrity !== "sealed") return "原有期權資料未取得有效封存，報價與覆蓋率不可驗證；不把舊資料冒充當輪資訊。";
  const st = v342OriginalOptionsSourceStatus(await view.json<unknown>(["v213:options:v2"]));
  if (!st.fresh) return `原有 B8.2 期權卡片來源目前 ${st.reason}。${st.as_of ? `已觀測來源時間：${st.as_of}；` : "來源日期：UNKNOWN；"}已暫停新的權利金／Delta／策略行情展示；下一輪封存發布（台北 09:00／17:00／01:00）後恢復。來源名錄不是實際可用覆蓋率。`;
  const answer = await v213PublicLineAnswer(env as Parameters<typeof v213PublicLineAnswer>[0], query, { optionsMaxAgeMs: MAX_AGE_MS });
  return Array.isArray(answer) ? withHvFallback(view, answer) : answer;
}
const unavailableOf = (m: LineOutboundMessage): RegExpExecArray | null => {
  const head = m.type === "flex" ? (m as { altText?: string }).altText : m.type === "text" ? (m as { text: string }).text.slice(0, 160) : undefined;
  return typeof head !== "string" ? null : UNAVAIL_ALT.exec(head) ?? (m.type === "flex" && head.includes("無公開期權報價") ? UNAVAIL_COMPACT_ALT.exec(head) : m.type === "text" ? UNAVAIL_COMPACT_TEXT.exec(head) : null);
};
const US_SHARE_CLASS = /^[A-Z]{1,5}\.[AB]$/;
const strictOptionKeys = (upper: string): string[] => (upper.includes(".") ? (US_SHARE_CLASS.test(upper) ? [upper, upper.replace(/\./g, "-")] : [upper]) : optionTickerKeys(upper));
export async function withHvFallback(view: Pick<Awaited<ReturnType<typeof pinPublicSnapshot>>, "hasSealedObject" | "json">, messages: LineOutboundMessage[]): Promise<LineOutboundMessage[]> {
  try {
    const hits = messages.map(unavailableOf), found = hits.find(Boolean);
    if (!found || typeof view.hasSealedObject !== "function" || !view.hasSealedObject(VM_COMPANY_DEEP_KEY)) return messages;
    const ticker = found[1]!.toUpperCase(), period = found[2] === "每週期權" ? "weekly" : found[2] === "每月期權" ? "monthly" : null;
    const deepRaw = await view.json<unknown>([VM_COMPANY_DEEP_KEY]).catch(() => null);
    const op: V349Options | undefined = (strictOptionKeys(ticker).map(k => parseV351CompanyDeepFor(deepRaw, k)).find(Boolean) ?? undefined)?.op;
    const week: V349Hv | undefined = op?.w?.[0] === "hv" ? op.w : op?.v, month: V349Hv | undefined = op?.m?.[0] === "hv" ? op.m : undefined;
    const lines = [...(period !== "monthly" && week ? [["每週", hvText(week, 7)]] : []), ...(period !== "weekly" && month ? [["每月", hvText(month, 30)]] : [])] as string[][];
    if (!lines.length) return messages;
    return messages.map((m, i) => {
      if (!hits[i]) return m;
      if (m.type === "text") { const t = (m as { text: string }).text, cut = t.indexOf("\n"); return { ...m, text: `${t.slice(0, cut)}\n${lines.map(([l, v]) => `${l}：${v}`).join("\n")}${t.slice(cut)}` } as LineOutboundMessage; }
      const flex = m as unknown as { contents: { contents: Array<{ body: { contents: unknown[] } }> } };
      return { ...m, contents: { ...flex.contents, contents: flex.contents.contents.map(b => ({ ...b, body: { ...b.body, contents: [{ type: "text", text: "歷史波動推估（非期權報價）", size: "sm", weight: "bold", wrap: true }, ...lines.map(([l, v]) => ({ type: "text", text: `${l}：${v}`, size: "xs", wrap: true })), ...b.body.contents.slice(1)] } })) } } as unknown as LineOutboundMessage;
    });
  } catch { return messages; }
}
async function sealedFreshOptions(env: Env, ticker: string) {
  if (!TICKER_RE.test(ticker)) return null; const view = await pinPublicSnapshot(env); if (view.integrity !== "sealed") return null;
  const body = await view.json<unknown>(["v213:options:v2"]), st = v342OriginalOptionsSourceStatus(body); return st.fresh ? { view, body, st, upper: ticker.toUpperCase() } : null;
}
export async function v342OptionCardFor(env: Env, ticker: string): Promise<LineOutboundMessage[] | null> {
  const ctx = await sealedFreshOptions(env, ticker); if (!ctx) return null; const keys = strictOptionKeys(ctx.upper); let period: "weekly" | "monthly" | null = null;
  for (const sk of OPTIONS_SHARD_KEYS) {
    let doc: unknown = ctx.body; if (sk !== OPTIONS_SHARD_KEYS[0]) { if (typeof ctx.view.hasSealedObject !== "function" || !ctx.view.hasSealedObject(sk)) continue; doc = await ctx.view.json<unknown>([sk]); }
    const opts = isRecord(doc) && isRecord(doc.options) ? doc.options : undefined;
    const hit = opts ? keys.map(k => opts[k]).find(e => isRecord(e) && ((isRecord(e.weekly) && !("unavailable" in e.weekly)) || (isRecord(e.monthly) && !("unavailable" in e.monthly)))) : undefined;
    if (isRecord(hit)) { period = isRecord(hit.weekly) && !("unavailable" in hit.weekly) ? "weekly" : "monthly"; break; }
  }
  if (!period) return null; const ans = await v342LegacyOptionsAnswer(env, parseQuery(period === "weekly" ? `期權 ${ctx.upper}` : `${ctx.upper} 每月期權`));
  return Array.isArray(ans) && ans.some(m => m.type === "flex") ? ans : null;
}
export async function v342OptionNotCoveredMessage(env: Env, ticker: string): Promise<LineOutboundMessage | null> {
  const ctx = await sealedFreshOptions(env, ticker);
  return ctx?.st.as_of ? { type: "text", text: `本輪期權資料未收錄 ${ctx.upper}（期權資料時間 ${ctx.st.as_of}）；公司卡片仍依 SEC 申報提供，下一輪封存發布後再查。` } : null;
}