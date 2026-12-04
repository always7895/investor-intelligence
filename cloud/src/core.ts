import { formatCount, formatCurrency, formatPercent, formatTaipeiTimestamp } from "./v213/line-formatters";
import { statusLabelZh, humanizeStatusText } from "./v213/status-labels";
export type BotIntent = "help" | "morning_report" | "evening_report" | "latest_report" | "options" | "portfolio" | "ranking" | "source_views" | "health" | "memory_status" | "memory_enable" | "memory_disable" | "memory_clear" | "delete_data" | "job_result" | "global_equity_lookup" | "general_qa";
export type OptionPeriod = "weekly" | "monthly" | null;
export interface ParsedQuery { intent: BotIntent; ticker: string | null; period: OptionPeriod; referenceId: string | null; normalized: string }
const EXPLICIT_TICKER_TOKEN = "[A-Za-z0-9]{1,8}(?:[.-][A-Za-z0-9]{1,4})?", CONTEXTUAL_TICKER_TOKEN = "[A-Za-z][A-Za-z0-9]{0,5}(?:[.-][A-Za-z0-9]{1,4})?";
const CH_CTX = "(?:每週|每周|週選|周選|每月|月選|選擇權|选择权|期權|期权|評分|评分|股票|股價|股价|新聞|新闻|消息)", EN_CTX = "(?:weekly|monthly|options?|bid|ask|ranking|score|news)";
const IGNORED = new Set(["BID", "ASK", "IV", "DTE", "LINE", "BOT", "AI", "ETF", "CAGR", "HELP", "STATUS", "CALL", "PUT", "OPTION", "OPTIONS", "WEEK", "WEEKLY", "MONTH", "MONTHLY", "PRICE", "PRICES", "VALUE", "MARKET", "STOCK", "SHARE", "SHARES", "SELL", "BUY", "TOP", "FOR", "THE", "AND", "WHAT", "WHY", "HOW", "NEWS", "TODAY", "LATEST", "CURRENT"]);
const MACRO_ABBR = new Set(["GDP", "CPI", "PPI", "PMI", "FOMC", "FED", "ECB", "BOJ", "BOE", "IMF", "OECD", "OPEC", "EIA", "IEA", "DXY", "VIX", "USD", "EUR", "CNY", "TWD"]);
const GLOBAL_SUFFIXES = new Set(["TW", "TWO", "T", "KS", "KQ", "HK", "SS", "SH", "SZ", "BJ", "L", "ST", "AS", "PA", "DE", "SW", "BR", "MI"]);
export const normalizeText = (text: string) => text.normalize("NFKC").trim().replace(/\s+/g, " ");
const normCandidate = (raw: string | undefined): string | null => { const c = String(raw ?? "").replace(/^\$/, "").toUpperCase(); return !c || /^\d+$/.test(c) || IGNORED.has(c) || /^TOP\d*$/i.test(c) || !new RegExp(`^${EXPLICIT_TICKER_TOKEN}$`, "i").test(c) ? null : c; };
const CANDIDATE_RES = [new RegExp(`\\$(${EXPLICIT_TICKER_TOKEN})`, "gi"), new RegExp(`(?:ticker|symbol|stock|代號|代码|股票)\\s*(?:(?:is|為|是)\\s*)?[:：]?\\s*\\$?(${EXPLICIT_TICKER_TOKEN})`, "gi"), new RegExp(`(?:^|[^A-Za-z0-9])(${CONTEXTUAL_TICKER_TOKEN})\\s*(?=${CH_CTX})`, "gi"), new RegExp(`${CH_CTX}\\s*[:：]?\\s*\\$?(${CONTEXTUAL_TICKER_TOKEN})(?=$|[^A-Za-z0-9])`, "gi"), new RegExp(`${EN_CTX}\\s+(?:for|of|[:：])\\s*\\$?(${CONTEXTUAL_TICKER_TOKEN})(?=$|[^A-Za-z0-9])`, "gi")];
export function extractTicker(text: string): string | null {
  const norm = normalizeText(text);
  for (const re of CANDIDATE_RES) for (const m of norm.matchAll(re)) { const c = normCandidate(m[1]); if (c) return c; }
  for (const m of norm.matchAll(/(?:^|[^A-Za-z0-9])([A-Z][A-Z0-9]{0,5}(?:[.-][A-Z0-9]{1,4})?)(?=$|[^A-Za-z0-9])/g)) { const c = normCandidate(m[1]); if (c && !MACRO_ABBR.has(c)) return c; }
  return null;
}
export const extractPeriod = (text: string): OptionPeriod => { const n = normalizeText(text).toLowerCase(); return /(每週|每周|週選|周選|weekly|week)/i.test(n) ? "weekly" : /(每月|月選|monthly|month)/i.test(n) ? "monthly" : null; };
function isGlobalEquityLookupQuery(text: string): boolean {
  const t = text.trim(); if (!t || t.length > 64 || /(?:card_summary|data_report|narrative_analysis|卡片摘要|數據詳報|数据详报|深入分析|完整文字分析)/i.test(t)) return false;
  const prefixed = /^(?:股票|個股|公司|查股票|查股價|stock|ticker)\s*[:：]?\s*(.+)$/i.exec(t);
  if (prefixed) { const tail = prefixed[1]!.trim(); return Boolean(tail) && !/[?\uff1f]/.test(tail) && (/^[A-Za-z0-9][A-Za-z0-9.-]{0,11}(\.[A-Za-z]{2})?$/.test(tail) || tail.length <= 48); }
  const suf = /^([A-Za-z0-9][A-Za-z0-9.-]{0,11})\.([A-Za-z]{1,2})$/.exec(t); if (suf) return GLOBAL_SUFFIXES.has(suf[2]!.toUpperCase());
  if (/^\d{4,6}$/.test(t)) return true;
  if (/^[A-Za-z]{1,6}[A-Za-z0-9]{0,4}$/.test(t)) { const u = t.toUpperCase(); return !IGNORED.has(u) && !MACRO_ABBR.has(u); }
  return /\b(?:inc\.?|corp\.?|corporation|ltd|limited|co\.|company|holdings?|semiconductors?|technologies?|solutions)\b|股份有限公司|有限公司/i.test(t) && !/[?\uff1f]/.test(t) && !/(?:為什麼|為何|怎麼|如何|什麼是|什么|解释|解釋|分析|評價|建議|看法|影響|explain|what\b|why\b|how\b)/i.test(t);
}
const EXACT_INTENTS: Array<[RegExp, BotIntent]> = [[/^(help|幫助|帮助|說明|说明|功能|選單|菜单|menu|指令|怎麼用|怎么用)$/i, "help"], [/^(記憶狀態|记忆状态|memory status)$/i, "memory_status"], [/^(開啟記憶|开启记忆|enable memory)$/i, "memory_enable"], [/^(關閉記憶|关闭记忆|disable memory)$/i, "memory_disable"], [/^(清除本次對話|清除本次对话|清除對話|清除对话|clear conversation)$/i, "memory_clear"], [/^(刪除我的資料|删除我的资料|delete my data)$/i, "delete_data"]];
const SEARCH_INTENTS: Array<[RegExp, BotIntent]> = [[/(早報|早报|morning report|morning briefing)/i, "morning_report"], [/(晚報|晚报|evening report|evening briefing|盤前報告|盘前报告)/i, "evening_report"], [/(最新報告|最新报告|今日報告|今日报告|daily report|briefing)/i, "latest_report"], [/(選擇權|选择权|期權|期权|option|covered call|sell call|sell put|cash secured put|\bbid\b|\bask\b)/i, "options"], [/(持倉|持仓|部位|portfolio|position|我持有|資產配置|资产配置)/i, "portfolio"], [/(排名|評分|评分|score|ranking|top\s*\d*|前\s*20|排行)/i, "ranking"], [/(serenity|aschenbrenner|leopold|來源觀點|来源观点|原始觀點|原始观点)/i, "source_views"]];
export function parseQuery(text: string): ParsedQuery {
  const normalized = normalizeText(text), lowered = normalized.toLowerCase(), ticker = extractTicker(normalized), period = extractPeriod(normalized), referenceId = normalized.match(/(?:查看結果|查看结果|result)\s+([A-Z0-9]{6,16})/i)?.[1]?.toUpperCase() ?? null;
  const intent: BotIntent = EXACT_INTENTS.find(([re]) => re.test(normalized))?.[1] ?? (referenceId ? "job_result" : SEARCH_INTENTS.find(([re]) => re.test(lowered))?.[1]) ?? (/^(健康|狀態|状态|health|status|系統狀態|系统状态)$/i.test(normalized) ? "health" : isGlobalEquityLookupQuery(normalized) ? "global_equity_lookup" : "general_qa");
  return { intent, ticker, period, referenceId, normalized };
}
export function splitLineText(text: string, maxLength = 4900, maxMessages = 5): string[] {
  if (maxLength < 100) throw new Error("maxLength is too small"); const normalized = text.trim(); if (!normalized) return ["目前沒有可顯示的內容。"];
  const chunks: string[] = []; let current = ""; const flush = () => { if (current.trim()) chunks.push(current.trim()); current = ""; };
  for (const p of normalized.split(/\n{2,}/)) {
    if (p.length > maxLength) { flush(); for (let s = 0; s < p.length; s += maxLength) chunks.push(p.slice(s, s + maxLength)); continue; }
    const cand = current ? `${current}\n\n${p}` : p; if (cand.length > maxLength) { flush(); current = p; } else current = cand;
  }
  flush(); if (chunks.length <= maxMessages) return chunks;
  const limited = chunks.slice(0, maxMessages), suffix = "\n\n[內容過長，已截斷。請縮小問題範圍或指定股票／期間。]";
  limited[maxMessages - 1] = `${limited[maxMessages - 1]!.slice(0, maxLength - suffix.length)}${suffix}`; return limited;
}
const num = (v: unknown) => { const n = typeof v === "number" ? v : Number(v); return Number.isFinite(n) ? n : null; }, money = (v: unknown, ccy = "USD") => { const p = num(v); return p === null ? "未提供" : formatCurrency(p, ccy); };
const pct = (v: unknown, raw = false) => { const p = num(v); return p === null ? "未提供" : formatPercent(p, !raw); }, ts = (v: unknown) => formatTaipeiTimestamp(v ? String(v) : null);
const limitObs = (c: Record<string, unknown>, ccy: string): string => { const v = c.sell_limit_observation; if (!v || typeof v !== "object") return "無可用參考"; const lo = num((v as Record<string, unknown>).observed_limit_low), hi = num((v as Record<string, unknown>).observed_limit_high); return lo === null || hi === null ? "無可用參考" : `${formatCurrency(lo, ccy)}–${formatCurrency(hi, ccy)}`; };
const pendingDealTerms = (rec: Record<string, unknown>): string => { const raw = rec.corporate_action ?? rec.deal_terms ?? rec.deal ?? rec; if (!raw || typeof raw !== "object") return ""; const t = raw as Record<string, unknown>, ratio = num(t.exchange_ratio), buyer = typeof t.acquirer_symbol === "string" ? t.acquirer_symbol : ""; return ratio === null || ratio <= 0 || ratio > 10000 || !/^[A-Z][A-Z0-9.-]{0,14}$/.test(buyer) ? "" : `（每股換 ${ratio.toFixed(3)} 股 ${buyer}）`; };
const optionCandidateLines = (c: Record<string, unknown>, ccy: string): string[] => { const y = (c.annualized_yield_pct ?? {}) as Record<string, unknown>, oi = num(c.open_interest), vol = num(c.volume); return [`履約價：${money(c.strike, ccy)}`, `Bid ${money(c.bid, ccy)}　Ask ${money(c.ask, ccy)}　Mid ${money(c.midpoint, ccy)}`, `參考限價：${limitObs(c, ccy)}`, `價差：${pct(c.spread_pct_of_mid, true)}　OI：${oi === null ? "未提供" : formatCount(oi)}　成交量：${vol === null ? "未提供" : formatCount(vol)}`, `隱含波動率：${pct(c.implied_volatility_pct, true)}　Delta：${c.delta ?? "未提供"}`, `Bid/Mid/Ask 年化：${pct(y.bid, true)}／${pct(y.mid, true)}／${pct(y.ask, true)}`, `來源：${humanizeStatusText(String(c.quote_source ?? "未提供"))}　流動性：${c.liquidity_pass ? "正常" : "未通過"}`, `擷取：${ts(c.retrieved_at)}`]; };
export function formatOptionsAnswer(raw: unknown, ticker: string | null, period: OptionPeriod): string {
  if (!Array.isArray(raw)) return "目前沒有可讀取的公開期權資料。";
  const norm = ticker?.toUpperCase() ?? null, recs = raw.filter((x): x is Record<string, unknown> => !!x && typeof x === "object" && (!norm || String((x as Record<string, unknown>).ticker ?? "").toUpperCase() === norm));
  if (!recs.length) return norm ? `目前沒有 ${norm} 的公開期權資料。資料來源可能未涵蓋該市場。` : "目前沒有可顯示的公開期權資料。";
  const lines = ["公開期權 BID / ASK 報價觀察（唯讀、不下單）", "只使用獨立公共資料快照；不含持倉、帳戶、覆蓋口數或 IBKR 資料。Bid/Ask、Mid 與限價區間不保證成交。"];
  for (const r of recs) {
    const sym = String(r.ticker ?? "N/A"), state = String(r.status ?? "UNKNOWN"); lines.push("");
    if (state === "DEAL_PENDING_TARGET") { lines.push(`【${sym}】${statusLabelZh(state)}${pendingDealTerms(r)}`); continue; }
    lines.push(`【${sym}】`, `狀態：${statusLabelZh(state)}`, `來源：${humanizeStatusText(String(r.quote_source ?? "未提供"))}`, `資料時間：${ts(r.retrieved_at)}`);
    const periods = (r.periods ?? {}) as Record<string, unknown>;
    for (const pname of period ? [period] : ["weekly", "monthly"]) {
      const pr = periods[pname], label = pname === "weekly" ? "每週" : "每月"; if (!pr || typeof pr !== "object") { lines.push(`${label}：無資料`); continue; }
      const pRec = pr as Record<string, unknown>, pStat = String(pRec.status ?? "UNKNOWN"); lines.push("", `${label}：${statusLabelZh(pStat)}`, `到期：${pRec.expiration ?? "未提供"}　DTE：${pRec.actual_dte ?? "未提供"}`);
      if (pStat !== "OK") continue;
      for (const [k, head] of [["call_observations", "買權報價"], ["put_observations", "賣權報價"]] as const) {
        const sRaw = pRec[k]; if (!sRaw || typeof sRaw !== "object") continue; const st = sRaw as Record<string, unknown>, cands = Array.isArray(st.recommended_candidates) ? st.recommended_candidates : [];
        lines.push(`${head}：${statusLabelZh(st.status)}`); if (!cands.length) { lines.push("無符合公開資料與流動性條件的候選報價"); continue; }
        for (const c of cands.slice(0, 3)) { if (!c || typeof c !== "object") continue; const v = c as Record<string, unknown>; if (!v.retrieved_at && r.retrieved_at) v.retrieved_at = r.retrieved_at; lines.push(...optionCandidateLines(v, String(v.currency ?? r.currency ?? "USD"))); }
      }
    }
  }
  return [...lines, "", "所有結果都只是公共報價觀察。LINE Bot 不連接券商、不讀取任何人的持倉，也不建立、送出或修改委託。"].join("\n");
}
export const helpText = (): string => ["Investor Intelligence LINE Bot（公開資料模式）", "", "可用自然語言提問，例如：", "• 早報 / 晚報 / 最新報告", "• ALPHA 每週期權 BID ASK", "• BETA 每月期權", "• 目前排名 / ALPHA 評分", "• Serenity 原始觀點", "• Aschenbrenner 原始觀點", "• 系統狀態", "• 記憶狀態 / 開啟記憶 / 關閉記憶", "• 清除本次對話 / 刪除我的資料", "• 查看結果 ABC12345", "• 其他一般問題", "", "LINE 只讀取公開研究與公開期權快照，不具備 IBKR、券商帳戶、持倉或私人同步功能。記憶預設關閉且依租戶隔離；資料不足時會明確說明，不會捏造。"].join("\n");