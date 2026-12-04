import { assertLineMessages, type LineOutboundMessage } from "../line-messages";
import { LINE_THEME as T, altSummary, bubble, chip, clampText, disclosureLine, footerStyle, headerStyle, menuAction, menuBox, menuText, noticeBanner, paperBox, rowBox, uiBox, uiText } from "./line-theme";
import { formatCurrency, formatTaipeiTimestamp } from "./line-formatters";
import { humanizeStatusText } from "./status-labels";
import { validateOptionContractQuote, type OptionContractQuote } from "./market-product-schema";
import { admitPublicOption, OptionRightsNotAdmittedError } from "./public-options-admission";
import { quoteBasisZh, rightsZh, sourceZh } from "./source-labels";
import { shortDteNoticeZh } from "./option-recommendation-rules";
import { flexCarousel, textMessages } from "./shared-kit";
export const OPTIONS_PRODUCT_KEY = "v213:options-chain:latest";
const formatMoney = (val: number, ccy = "USD") => formatCurrency(val, ccy);
const requireAdmitted = (q: OptionContractQuote) => { if (!admitPublicOption(q).ok) throw new OptionRightsNotAdmittedError(); };
const clipDiagnostic = (text: string, limit: number) => text.length <= limit ? text : clampText(text, limit);
function quoteTile(pairs: readonly (readonly [string, string])[]) {
  const valText = pairs.map(([, v]) => v).join("/");
  return uiBox([{ type: "text", size: "xs", wrap: true, contents: [{ type: "span", text: `${pairs.map(([l]) => l).join("/")}\n`, color: T.subtle, size: "xs" },
    { type: "span", text: valText, color: pairs.every(([, v]) => v === "未取得" || v === "未取得 / 未取得") ? T.subtle : T.ink, size: valText.length > 14 ? "xs" : "sm", weight: "bold" }] }], { flex: 1, backgroundColor: T.accentTint, cornerRadius: "md", paddingAll: "sm" });
}
export function buildOptionContractBubble(quote: OptionContractQuote, period: "weekly" | "monthly" | undefined) {
  requireAdmitted(quote);
  const nonexecTag = quote.quote_basis !== "realtime" ? "【非即時可執行報價】" : "【即時參考報價】", monthlyNotice = period === "monthly" ? shortDteNoticeZh(quote.dte) : null;
  return bubble(
    menuBox([{ type: "text", size: "xs", wrap: true, contents: [{ type: "span", text: `公開期權${nonexecTag}\n`, size: "xs", color: T.headerMuted }, { type: "span", text: `${quote.ticker} ${quote.expiry} ${quote.strike}${quote.type.toUpperCase()}`, size: "lg", color: T.headerText, weight: "bold" },
      { type: "span", text: `\nDTE ${quote.dte}｜基準：${quoteBasisZh(quote.quote_basis)}｜${quote.currency}（${quote.multiplier}股/口）`, size: "xs", color: T.headerSubtle }] }, ...(monthlyNotice ? [chip(monthlyNotice, T.cycleCaution, T.cycleCautionText)] : [])], { ...headerStyle }),
    paperBox([
      ...(quote.quote_basis !== "realtime" ? [noticeBanner("info", "延遲報價", "非即時成交；委託前向券商核對")] : []),
      uiBox([{ type: "text", size: "3xl", weight: "bold", wrap: true, contents: [{ type: "span", text: "中價權利金\n", size: "xs", color: T.subtle, weight: "regular" },
        { type: "span", text: formatMoney(quote.mid, quote.currency), size: "3xl", color: T.ink, weight: "bold" }, { type: "span", text: "\n年化報酬：未提供", size: "xs", color: T.subtle, weight: "regular" }] }], { spacing: "sm" }),
      rowBox([quoteTile([["Bid", formatMoney(quote.bid, quote.currency)], ["Ask", formatMoney(quote.ask, quote.currency)], ["Spread", formatMoney(quote.spread, quote.currency)]]),
        quoteTile([["Delta", quote.delta !== null ? quote.delta.toFixed(3) : "未取得"], ["IV", quote.iv !== null ? `${(quote.iv * 100).toFixed(1)}%` : "未取得"]]), quoteTile([["OI / 量", `${quote.oi ?? "未取得"} / ${quote.volume ?? "未取得"}`]])]),
    ], { spacing: "sm" }),
    uiBox([{ type: "text", size: "xxs", color: T.subtle, wrap: true, contents: [
      { type: "span", text: "來源｜", color: T.subtle, weight: "bold" }, { type: "span", text: `${formatTaipeiTimestamp(quote.timestamp)}｜${sourceZh(quote.source)}\n`, color: T.subtle },
      { type: "span", text: "權利｜", color: T.subtle, weight: "bold" }, { type: "span", text: `${rightsZh(quote.rights_status)}｜出處 ${quote.provenance}\n`, color: T.subtle },
      { type: "span", text: "風險｜", color: T.subtle, weight: "bold" }, { type: "span", text: `指派：${humanizeStatusText(quote.assignment_risk)}；流動性：${humanizeStatusText(quote.liquidity_warning)}；成交不保證；非投資建議、不下單`, color: T.subtle },
    ] }, menuAction("查看期權策略教學", "期權教學"), menuAction("回功能選單", "選單")], { ...footerStyle }),
  );
}
export function buildOptionContractFlex(quote: OptionContractQuote, opts?: Parameters<typeof validateOptionContractQuote>[1]): LineOutboundMessage[] {
  const v = validateOptionContractQuote(quote, opts); requireAdmitted(v);
  return flexCarousel(altSummary({ topic: `${v.ticker} ${v.expiry} ${v.strike}${v.type.toUpperCase()} 期權報價`, status: v.quote_basis !== "realtime" ? "非即時可執行，僅供參考" : "即時參考報價", next: "點選查看期權策略教學", date: v.timestamp }), [buildOptionContractBubble(v, opts?.period)]);
}
export function buildOptionContractText(quote: OptionContractQuote, opts?: Parameters<typeof validateOptionContractQuote>[1]): LineOutboundMessage[] {
  const v = validateOptionContractQuote(quote, opts); requireAdmitted(v); const monthlyNotice = opts?.period === "monthly" ? shortDteNoticeZh(v.dte) : null;
  return textMessages([[`【公開期權合約報價】${v.ticker} ${v.expiry} ${v.strike}${v.type.toUpperCase()}`, `報價性質：${v.quote_basis !== "realtime" ? "【非即時可執行報價 · 僅供參考】" : "【即時參考報價】"}`,
    `DTE：${v.dte} 天｜基準：${quoteBasisZh(v.quote_basis)}｜來源：${sourceZh(v.source)}｜幣別：${v.currency}（乘數 ${v.multiplier}）`, ...(monthlyNotice ? [monthlyNotice] : []),
    `行情：Bid ${formatMoney(v.bid, v.currency)} ｜ Mid ${formatMoney(v.mid, v.currency)} ｜ Ask ${formatMoney(v.ask, v.currency)}`, `Spread：${formatMoney(v.spread, v.currency)}`,
    `Greeks：Delta ${v.delta !== null ? v.delta.toFixed(3) : "未提供"} ｜ IV ${v.iv !== null ? `${(v.iv * 100).toFixed(1)}%` : "未提供"}`,
    `市場深度：OI ${v.oi !== null ? v.oi : "未提供"} ｜ 成交量 ${v.volume !== null ? v.volume : "未提供"}`, `指派風險：${v.assignment_risk}`, `流動性提示：${v.liquidity_warning}`,
    `報價時間：${formatTaipeiTimestamp(v.timestamp)}｜憑證：${v.provenance}｜權利審查：${rightsZh(v.rights_status)}`, "", "快捷指令：期權教學、期權試算說明、選單"].filter(Boolean).join("\n")]);
}
function compactUnavailableReport(ticker: string, periodLabel: string, reason: string, isText: boolean): LineOutboundMessage[] {
  const shown = clipDiagnostic(humanizeStatusText(reason), 2000), headline = `${ticker} 目前沒有可顯示的公開${periodLabel}報價`;
  if (isText) return textMessages([[`【期權｜${ticker}】${headline}`, `原因：${shown}`, "", "快捷指令：期權教學、選單"].join("\n")]);
  return flexCarousel(altSummary({ topic: `${ticker} ${periodLabel}`, status: "無公開期權報價", next: "查看原因" }), [bubble(
    menuBox([menuText(`韭菜守護者 · ${periodLabel}`, "xs", T.headerMuted), { ...menuText(ticker, "xl", T.headerText), weight: "bold" }], { ...headerStyle }),
    uiBox([uiText(headline, "sm", T.ink)], { paddingAll: "lg", backgroundColor: T.paper }),
    menuBox([uiText(`原因：${shown}`, "xxs", T.subtle), menuAction("期權策略教學", "期權教學"), menuAction("回功能選單", "選單")], { ...footerStyle }),
  )]);
}
export function optionsUnavailableReport(ticker: string, period: "weekly" | "monthly" | null, reason: string, isText = false, compact = false): LineOutboundMessage[] {
  const periodLabel = period === "weekly" ? "每週期權" : period === "monthly" ? "每月期權" : "期權";
  if (compact) return compactUnavailableReport(ticker, periodLabel, reason, isText);
  const expiryCtx = reason.includes("最近到期") ? reason.slice(reason.indexOf("最近到期")) : /本次回應有 \d{4}-\d{2}-\d{2}\s*[（(]\s*\d{1,4}\s*天\s*[）)](?:週選)?(?:上市)?買權/.exec(reason)?.[0] ?? "";
  const listedExpiries = [...expiryCtx.matchAll(/(\d{4}-\d{2}-\d{2})\s*[（(]\s*(\d{1,4})\s*天\s*[）)]/g)].slice(0, 6).map(m => `${m[1]} · DTE ${m[2]}`), title = `期權報價不可用 · ${ticker} ${periodLabel}`;
  const actions: (readonly [string, string])[] = [...(period === "weekly" ? [[`查 ${ticker} 每月期權`, `${ticker} 每月期權`] as const] : period === "monthly" ? [[`查 ${ticker} 每週期權`, `${ticker} 每週期權`] as const] : []),
    ["期權策略教學", "期權教學"], ["期權試算說明", "期權試算說明"], ["TOP20 個股入口", "TOP20"], ["回功能選單", "選單"]];
  if (isText) {
    const text = [`【${title}】`, `【注意】查詢標的 ${ticker} 之 ${periodLabel} 目前無已封存驗收之公開報價。`, `原因說明：${clipDiagnostic(humanizeStatusText(reason), 9000)}`,
      "系統嚴格拒絕使用模型推估、Black-Scholes 定價模型猜測或舊殘留快照冒充市場即時行情。", "無合格真實雙邊報價時，Strike、Bid/Mid/Ask、Delta、OI、Volume 等欄位維持未提供。",
      "您可使用下方「期權教學」查看標準策略教學卡片，或使用「期權試算說明」進行無持倉算術試算。", "", "快捷指令：", ...actions.map(([l, c]) => `• ${l}：${c}`)].join("\n");
    const msgs: LineOutboundMessage[] = [];
    for (let start = 0; start < text.length;) { let end = Math.min(start + 4800, text.length); if (end < text.length && /[\uD800-\uDBFF]/.test(text[end - 1]!)) end--; msgs.push({ type: "text", text: text.slice(start, end) }); start = end; }
    assertLineMessages(msgs); return msgs;
  }
  return flexCarousel(altSummary({ topic: title, status: "無已封存驗收之公開報價", next: actions[0]?.[0] ?? "期權策略教學" }), [bubble(
    menuBox([{ type: "text", size: "xs", wrap: true, contents: [{ type: "span", text: "韭菜守護者 · 期權查詢\n", size: "xs", color: T.headerMuted }, { type: "span", text: "期權報價不可用", size: "xl", color: T.headerText, weight: "bold" }, { type: "span", text: `\n${ticker} ${periodLabel}｜嚴格無猜測`, size: "xs", color: T.headerAlert }] }], { ...headerStyle }),
    uiBox([noticeBanner("caution", `暫無${period === "weekly" ? "每週" : period === "monthly" ? "每月" : ""}候選報價`, "無已驗收的封存報價；不以模型價格替代"), uiText("未驗收欄位維持未提供；不以舊報價或模型推算補齊", "xs", T.subtle),
      ...(listedExpiries.length ? [uiText("已列到期（非報價）", "xxs", T.subtle), ...Array.from({ length: Math.ceil(listedExpiries.length / 2) }, (_, i) => rowBox(listedExpiries.slice(i * 2, i * 2 + 2).map(v => chip(v, T.soft, T.ink))))] : [])], { backgroundColor: T.paper, paddingAll: "lg", spacing: "sm" }),
    menuBox([disclosureLine([`原因：${clipDiagnostic(humanizeStatusText(reason), 2000)}`, "拒用模型／Black-Scholes 猜價", "缺值欄位維持未提供", "非投資建議、不下單"]), ...actions.slice(0, 2).map(([l, c]) => menuAction(l, c))], { ...footerStyle }),
  )]);
}