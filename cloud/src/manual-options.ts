import { limitMiddle, MONTHLY_DTE_BUCKET, roundTick, shortDteNoticeZh, WEEKLY_DTE_BUCKET } from "./v213/option-recommendation-rules";
import { hasPersonalDisclosure, inRange } from "./v213/shared-kit";
export type ManualOptionType = "call" | "put";
export interface ManualOptionInput { ticker: string; optionType: ManualOptionType; spot: number; strike: number; bid: number; ask: number; dte: number; currency: string }
const COMMAND = /^(?:期權試算|期权试算|option(?:s)?\s+calc(?:ulator)?)(?:\s+|$)/i, HELP = /^(?:期權試算說明|期权试算说明|option(?:s)?\s+calc(?:ulator)?\s+help)$/i;
const DECIMAL = /^(?:0|[1-9]\d*)(?:\.\d+)?$/, INTEGER = /^(?:0|[1-9]\d*)$/, TICKER = /^[A-Z][A-Z0-9]{0,7}(?:[.-][A-Z0-9]{1,4})?$/, CURRENCY = /^[A-Z]{3}$/;
const FIELD_ALIASES: Record<string, keyof ManualOptionInput> = {
  ticker: "ticker", symbol: "ticker", 代號: "ticker", 代码: "ticker", type: "optionType", optiontype: "optionType", 類型: "optionType", 类型: "optionType",
  spot: "spot", price: "spot", 現價: "spot", 现价: "spot", strike: "strike", k: "strike", 履約價: "strike", 行权价: "strike",
  bid: "bid", 買價: "bid", 买价: "bid", ask: "ask", 賣價: "ask", 卖价: "ask", dte: "dte", days: "dte", 天數: "dte", 天数: "dte", currency: "currency", ccy: "currency", 幣別: "currency", 币别: "currency",
};
const PRIVATE_FIELDS = new Set(["account", "accountid", "portfolio", "position", "positions", "holding", "holdings", "shares", "quantity", "contracts", "cost", "costbasis", "averageprice", "pnl", "margin", "buyingpower", "帳戶", "账户", "持倉", "持仓", "持有", "股數", "股数", "口數", "口数", "成本", "損益", "损益", "保證金", "保证金"]);
const usage = () => "手動期權試算格式：\n期權試算 ticker=ALPHA type=call spot=100 strike=110 bid=2.50 ask=2.80 dte=7 currency=USD\n\ntype 只接受 call / put；currency 可省略，預設 USD。\n輸入值只用於本次即時計算，不會查詢券商、持倉或帳戶，也不會成為公開行情快照。";
const err = (reason: string) => `手動期權試算輸入錯誤：${reason}\n\n${usage()}`, strictNum = (v: string, f: string): number | string => !DECIMAL.test(v) ? `${f} 必須是非負十進位數字` : Number.isFinite(Number(v)) ? Number(v) : `${f} 超出可計算範圍`;
const optType = (v: string): ManualOptionType | null => { const n = v.toLowerCase(); return ["call", "c", "買權", "买权"].includes(n) ? "call" : ["put", "p", "賣權", "卖权"].includes(n) ? "put" : null; };
const round = (v: number, digits = 2) => Math.round((v + Number.EPSILON) * 10 ** digits) / 10 ** digits, money = (v: number, ccy: string) => `${ccy} ${round(v).toFixed(2)}`, pct = (v: number) => `${round(v).toFixed(2)}%`;
const ann = (c: number, cap: number, dte: number) => c < 0 || cap <= 0 || dte <= 0 ? 0 : (c / cap) * (365 / dte) * 100;
const periodLabel = (dte: number) => inRange(dte, WEEKLY_DTE_BUCKET[0], WEEKLY_DTE_BUCKET[1]) ? "每週觀察區間" : inRange(dte, MONTHLY_DTE_BUCKET[0], MONTHLY_DTE_BUCKET[1]) ? "每月觀察區間" : "自訂到期區間";
export function parseManualOptionInput(text: string): ManualOptionInput | string | null {
  const norm = text.normalize("NFKC").trim(); if (HELP.test(norm)) return usage(); if (!COMMAND.test(norm)) return null;
  if (hasPersonalDisclosure(norm)) return err("不接受個人持倉、帳戶、成本、損益或保證金資料");
  const body = norm.replace(COMMAND, "").trim(); if (!body) return usage();
  const raw: Partial<Record<keyof ManualOptionInput, string>> = {};
  for (const tok of body.split(/\s+/)) {
    const sep = tok.indexOf("="); if (sep <= 0 || sep === tok.length - 1) return err("所有欄位都必須使用 key=value 且以空格分隔");
    const k = tok.slice(0, sep).toLowerCase().replace(/[_-]/g, ""), v = tok.slice(sep + 1);
    if (PRIVATE_FIELDS.has(k)) return err("不接受任何持倉、帳戶或個人財務欄位");
    const can = FIELD_ALIASES[k]; if (!can) return err(`未知欄位 ${k}`); if (raw[can] !== undefined) return err(`欄位 ${k} 重複`);
    raw[can] = v;
  }
  for (const req of ["ticker", "optionType", "spot", "strike", "bid", "ask", "dte"] as const) if (raw[req] === undefined) return err(`缺少必要欄位 ${req}`);
  const ticker = String(raw.ticker).toUpperCase(); if (!TICKER.test(ticker)) return err("ticker 格式無效");
  const optionType = optType(String(raw.optionType)); if (!optionType) return err("type 只接受 call 或 put");
  const nums = {} as Record<"spot" | "strike" | "bid" | "ask", number>;
  for (const f of ["spot", "strike", "bid", "ask"] as const) { const v = strictNum(String(raw[f]), f); if (typeof v === "string") return err(v); nums[f] = v; }
  const { spot, strike, bid, ask } = nums; if (!INTEGER.test(String(raw.dte))) return err("dte 必須是整數天數");
  const dte = Number(raw.dte), currency = String(raw.currency ?? "USD").toUpperCase();
  if (spot <= 0 || spot > 1_000_000) return err("spot 必須大於 0 且在合理範圍內");
  if (strike <= 0 || strike > 1_000_000) return err("strike 必須大於 0 且在合理範圍內");
  if (bid < 0 || ask <= 0 || ask > 1_000_000) return err("bid / ask 超出合理範圍");
  if (ask < bid) return err("ask 不得小於 bid"); if (dte < 1 || dte > 730) return err("dte 必須介於 1 到 730 天"); if (!CURRENCY.test(currency)) return err("currency 必須是三碼英文字母");
  return { ticker, optionType, spot, strike, bid, ask, dte, currency };
}
export function formatManualOptionQuote(i: ManualOptionInput): string {
  const mid = (i.bid + i.ask) / 2, spread = i.ask - i.bid, spreadPct = mid > 0 ? (spread / mid) * 100 : 0, low = i.bid + spread * 0.25;
  const cap = i.optionType === "call" ? i.spot : i.strike, yields = [i.bid, mid, i.ask].map(v => ann(v, cap, i.dte)), dist = i.optionType === "call" ? (i.strike / i.spot - 1) * 100 : (1 - i.strike / i.spot) * 100;
  const liq = i.bid > 0 && spreadPct <= 40 ? "僅通過基本雙邊價差檢查；尚無 OI、成交量或報價時間可驗證" : "基本雙邊價差檢查未通過；不可視為具流動性的報價", notice = shortDteNoticeZh(i.dte);
  return [
    "手動期權報價試算（USER_SUPPLIED_NOT_VERIFIED）", `【${i.ticker}】${i.optionType.toUpperCase()}｜DTE ${i.dte}｜${periodLabel(i.dte)}`,
    `現價 ${money(i.spot, i.currency)}｜履約價 ${money(i.strike, i.currency)}｜距現價 ${pct(dist)}`, `Bid ${money(i.bid, i.currency)}｜Ask ${money(i.ask, i.currency)}｜Mid ${money(mid, i.currency)}`,
    `Spread ${money(spread, i.currency)}｜Spread / Mid ${pct(spreadPct)}`, `非約束性限價觀察 ${money(low, i.currency)}–${money(mid, i.currency)}｜中間檔 ${money(limitMiddle(roundTick(low), roundTick(mid)), i.currency)}`,
    `Bid / Mid / Ask 年化權利金觀察 ${pct(yields[0]!)} / ${pct(yields[1]!)} / ${pct(yields[2]!)}`, ...(notice ? [notice] : []),
    ...(i.optionType === "call" ? [`履約時每股有效出售價觀察 ${money(i.strike + i.bid, i.currency)} / ${money(i.strike + mid, i.currency)} / ${money(i.strike + i.ask, i.currency)}`]
      : [`每股損益平衡觀察 ${money(i.strike - i.bid, i.currency)} / ${money(i.strike - mid, i.currency)} / ${money(i.strike - i.ask, i.currency)}`, `標準一口現金履約額 ${money(i.strike * 100, i.currency)}`]),
    `流動性：${liq}`, "資料完全由本次訊息提供；系統沒有抓取或驗證行情，不連接券商、不讀取持倉、不下單，也不保存成公開快照。", "此結果是算術觀察，不是推薦、成交保證或個人化投資建議。",
  ].join("\n");
}
export const manualOptionQuoteAnswer = (text: string): string | null => { const p = parseManualOptionInput(text); return p === null || typeof p === "string" ? p : formatManualOptionQuote(p); };
