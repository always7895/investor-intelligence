import { extractTicker, normalizeText, type OptionPeriod } from "../core";
export type ResearchProductKind = "card_summary" | "data_report" | "narrative_analysis";
export interface ResearchProductRequest { readonly domain: "stock" | "options" | "macro" | null; readonly outputKind: ResearchProductKind; readonly ticker: string | null; readonly top20: boolean; readonly period: OptionPeriod }
const LABELS: ReadonlyArray<readonly [ResearchProductKind, readonly string[]]> = [
  ["card_summary", ["卡片摘要", "card_summary"]], ["data_report", ["完整詳細資料報告", "完整详细资料报告", "詳細資料報告", "详细资料报告", "數據詳報", "数据详报", "data_report"]],
  ["narrative_analysis", ["完整文字分析", "完整文字分析報告", "完整文字分析报告", "深入分析", "narrative_analysis"]],
];
const DOMAIN_LABELS = { stock: "股票", options: "期權", macro: "宏觀" } as const, KIND_LABELS = { card_summary: "卡片摘要", data_report: "數據詳報", narrative_analysis: "完整文字分析" } as const;
const SYM = "\\$?[A-Za-z0-9][A-Za-z0-9.-]{0,14}", OPT = "(?:期權|期权|選擇權|选择权|options?)", PER = "(?:每週|每周|每月|weekly|monthly)";
const STOCK_RE = new RegExp(`^(?:個股|个股|股票|stock)(?:\\s+(${SYM}))?$`, "i"), OPT_PFX_RE = new RegExp(`^(?:(${PER})\\s*)?${OPT}(?:\\s+(${SYM}))?$`, "i"), OPT_SFX_RE = new RegExp(`^(${SYM})\\s+(?:(${PER})\\s*)?${OPT}$`, "i");
type Target = Omit<ResearchProductRequest, "outputKind">;
const explicitSymbol = (v: string) => { const c = v.replace(/^\$/, "").toUpperCase(); return extractTicker(`ticker: ${v}`) === c ? c : null; };
function target(raw: string): Target | null {
  const value = raw.trim().replace(/^[:：]\s*|\s*[:：]$/g, "");
  if (!value) return { domain: null, ticker: null, top20: false, period: null };
  if (/^top\s*20$/i.test(value)) return { domain: "stock", ticker: null, top20: true, period: null };
  if (/^(?:宏觀|宏观|macro)$/i.test(value)) return { domain: "macro", ticker: null, top20: false, period: null };
  const stock = STOCK_RE.exec(value);
  if (stock) { const t = stock[1] ? explicitSymbol(stock[1]) : null; return stock[1] && !t ? null : { domain: "stock", ticker: t, top20: false, period: null }; }
  const opt = OPT_PFX_RE.exec(value) ?? OPT_SFX_RE.exec(value);
  if (opt) {
    const isPfx = Boolean(OPT_PFX_RE.exec(value)), sym = isPfx ? opt[2] : opt[1], pText = isPfx ? opt[1] : opt[2], t = sym ? explicitSymbol(sym) : null;
    return sym && !t ? null : { domain: "options", ticker: t, top20: false, period: pText ? (/每月|monthly/i.test(pText) ? "monthly" : "weekly") : null };
  }
  if (!/^(?:[A-Z][A-Z0-9.-]{0,14}|\$[A-Za-z0-9][A-Za-z0-9.-]{0,14})$/.test(value)) return null;
  const ticker = extractTicker(value); return ticker && ticker === value.replace(/^\$/, "").toUpperCase() ? { domain: "stock", ticker, top20: false, period: null } : null;
}
export function parseResearchProductRequest(raw: string): ResearchProductRequest | null {
  if (typeof raw !== "string" || raw.length > 200) return null;
  const text = normalizeText(raw).replace(/^(?:請(?:提供|給我|顯示|查看|開啟)|请(?:提供|给我|显示|查看|开启)|please (?:show|open))\s*/i, ""), lower = text.toLowerCase();
  for (const [outputKind, names] of LABELS) for (const name of names) {
    const f = name.toLowerCase();
    for (const r of [...(lower.endsWith(f) ? [text.slice(0, -name.length)] : []), ...(lower.startsWith(f) ? [text.slice(name.length)] : [])]) {
      const sel = target(r); if (sel) return Object.freeze({ ...sel, outputKind });
    }
  }
  return null;
}
export function unavailableResearchProduct(req: ResearchProductRequest): string {
  const domain = req.domain ? DOMAIN_LABELS[req.domain] : "尚未指定領域", period = req.period === "weekly" ? "；每週期權" : req.period === "monthly" ? "；每月期權" : "";
  const subject = req.top20 ? "Top20" : req.ticker ? `查詢代號 ${req.ticker}（未核驗證券身分）` : "未指定標的／宏觀整體";
  return ["RESEARCH_PRODUCT_NOT_SEALED", `要求：${domain}／${KIND_LABELS[req.outputKind]} (${req.outputKind})；${subject}${period}。`,
    "目前封存契約尚未包含這類獨立產物，不能提供已驗證、同輪綁定的該類報告。", "七欄卡片、證據詳情與本機財務候選不是完整詳報；不改送摘要或即席模型回答冒充。", "既有七欄摘要可另輸入「Top20」或「Top20 文字」。"].join("\n");
}
