import { assertLineMessages, type LineOutboundMessage } from "../line-messages";
import { LINE_THEME as T, altSummary, bubble, chip, clampText, disclosureLine, footerStyle, headerStyle, menuAction, menuBox, menuText, noticeBanner, rowBox, uiBox, uiText } from "./line-theme";
import { humanizeStatusText } from "./status-labels";
import { flexCarousel, textMessages } from "./shared-kit";
const clipDiagnostic = (text: string, limit: number) => text.length <= limit ? text : clampText(text, limit);
function compactUnavailableReport(ticker: string, periodLabel: string, reason: string, isText: boolean): LineOutboundMessage[] {
  const shown = clipDiagnostic(humanizeStatusText(reason), 2000), headline = `${ticker} 目前沒有可顯示的公開${periodLabel}報價`;
  if (isText) return textMessages([[`【期權｜${ticker}】${headline}`, `原因：${shown}`, "", "快捷指令：期權教學、選單"].join("\n")]);
  return flexCarousel(altSummary({ topic: `${ticker} ${periodLabel}`, status: "無公開期權報價", next: "查看原因" }), [bubble(menuBox([menuText(`韭菜守護者 · ${periodLabel}`, "xs", T.headerMuted), { ...menuText(ticker, "xl", T.headerText), weight: "bold" }], { ...headerStyle }), uiBox([uiText(headline, "sm", T.ink)], { paddingAll: "lg", backgroundColor: T.paper }), menuBox([uiText(`原因：${shown}`, "xxs", T.subtle), menuAction("期權策略教學", "期權教學"), menuAction("回功能選單", "選單")], { ...footerStyle }))]);
}
export function optionsUnavailableReport(ticker: string, period: "weekly" | "monthly" | null, reason: string, isText = false, compact = false): LineOutboundMessage[] {
  const periodLabel = period === "weekly" ? "每週期權" : period === "monthly" ? "每月期權" : "期權"; if (compact) return compactUnavailableReport(ticker, periodLabel, reason, isText);
  const expiryCtx = reason.includes("最近到期") ? reason.slice(reason.indexOf("最近到期")) : /本次回應有 \d{4}-\d{2}-\d{2}\s*[（(]\s*\d{1,4}\s*天\s*[）)](?:週選)?(?:上市)?買權/.exec(reason)?.[0] ?? "";
  const listedExpiries = [...expiryCtx.matchAll(/(\d{4}-\d{2}-\d{2})\s*[（(]\s*(\d{1,4})\s*天\s*[）)]/g)].slice(0, 6).map(m => `${m[1]} · DTE ${m[2]}`), title = `期權報價不可用 · ${ticker} ${periodLabel}`;
  const actions: (readonly [string, string])[] = [...(period === "weekly" ? [[`查 ${ticker} 每月期權`, `${ticker} 每月期權`] as const] : period === "monthly" ? [[`查 ${ticker} 每週期權`, `${ticker} 每週期權`] as const] : []), ["期權策略教學", "期權教學"], ["期權試算說明", "期權試算說明"], ["TOP20 個股入口", "TOP20"], ["回功能選單", "選單"]];
  if (isText) {
    const text = [`【${title}】`, `【注意】查詢標的 ${ticker} 之 ${periodLabel} 目前無已封存驗收之公開報價。`, `原因說明：${clipDiagnostic(humanizeStatusText(reason), 9000)}`, "系統嚴格拒絕使用模型推估、Black-Scholes 定價模型猜測或舊殘留快照冒充市場即時行情。", "無合格真實雙邊報價時，Strike、Bid/Mid/Ask、Delta、OI、Volume 等欄位維持未提供。", "您可使用下方「期權教學」查看標準策略教學卡片，或使用「期權試算說明」進行無持倉算術試算。", "", "快捷指令：", ...actions.map(([l, c]) => `• ${l}：${c}`)].join("\n"), msgs: LineOutboundMessage[] = [];
    for (let start = 0; start < text.length;) { let end = Math.min(start + 4800, text.length); if (end < text.length && /[\uD800-\uDBFF]/.test(text[end - 1]!)) end--; msgs.push({ type: "text", text: text.slice(start, end) }); start = end; }
    assertLineMessages(msgs); return msgs;
  }
  return flexCarousel(altSummary({ topic: title, status: "無已封存驗收之公開報價", next: actions[0]?.[0] ?? "期權策略教學" }), [bubble(menuBox([{ type: "text", size: "xs", wrap: true, contents: [{ type: "span", text: "韭菜守護者 · 期權查詢\n", size: "xs", color: T.headerMuted }, { type: "span", text: "期權報價不可用", size: "xl", color: T.headerText, weight: "bold" }, { type: "span", text: `\n${ticker} ${periodLabel}｜嚴格無猜測`, size: "xs", color: T.headerAlert }] }], { ...headerStyle }), uiBox([noticeBanner("caution", `暫無${period === "weekly" ? "每週" : period === "monthly" ? "每月" : ""}候選報價`, "無已驗收的封存報價；不以模型價格替代"), uiText("未驗收欄位維持未提供；不以舊報價或模型推算補齊", "xs", T.subtle), ...(listedExpiries.length ? [uiText("已列到期（非報價）", "xxs", T.subtle), ...Array.from({ length: Math.ceil(listedExpiries.length / 2) }, (_, i) => rowBox(listedExpiries.slice(i * 2, i * 2 + 2).map(v => chip(v, T.soft, T.ink))))] : [])], { backgroundColor: T.paper, paddingAll: "lg", spacing: "sm" }), menuBox([disclosureLine([`原因：${clipDiagnostic(humanizeStatusText(reason), 2000)}`, "拒用模型／Black-Scholes 猜價", "缺值欄位維持未提供", "非投資建議、不下單"]), ...actions.slice(0, 2).map(([l, c]) => menuAction(l, c))], { ...footerStyle }))]);
}
