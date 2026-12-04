import { LINE_THEME as T, labelValue, pillRows, sectionHead, signColor, statLine, uiText } from "./line-theme";
import { cleanKeys, inInt, isFiniteNum, isRealDay, isRecord } from "./shared-kit";
export const MX_KEYS = ["roic", "roe", "dr", "nde", "fcf", "fm", "rc", "r2", "pc"] as const, MX_EXTRA = ["gm", "r2s", "yb", "tb", "xs"] as const, XS = ["roic", "nde", "fcf", "fm", "gm", "yoy", "nim"] as const;
export type MxExtraKey = Exclude<typeof MX_EXTRA[number], "xs">;
export type MxKey = typeof MX_KEYS[number];
export type MxCardCell = [number, string, string] | string;
export type MxRowCell = number | string;
export type V351CardMetrics = Partial<Record<MxKey | MxExtraKey, MxCardCell>> & { xs?: Array<number | string> };
export type V351RowMetrics = Partial<Record<MxKey, MxRowCell>> & { r2s?: [number, number] };
const REASON = /^[A-Z][A-Z0-9_]{2,39}$/, DASH = "—", ALL_MX = new Set<string>([...MX_KEYS, ...MX_EXTRA]);
const LIMIT: Record<MxKey | MxExtraKey, number> = { roic: 1e6, roe: 1e6, dr: 1e6, nde: 1e4, fcf: 1e14, fm: 1e6, rc: 1e6, r2: 1e6, pc: 1e6, gm: 1e3, r2s: 1e6, yb: 2, tb: 2 };
const okNum = (k: MxKey | MxExtraKey, v: unknown): v is number => isFiniteNum(v) && Math.abs(v) < LIMIT[k], okReason = (v: unknown): v is string => typeof v === "string" && REASON.test(v);
const clean = (h: { mx?: unknown }, cell: (k: MxKey | MxExtraKey, v: unknown) => boolean) => { if (h.mx === undefined) return; if (!isRecord(h.mx) || !cleanKeys(h.mx, (k, v) => ALL_MX.has(k) && cell(k as MxKey, v))) delete h.mx; };
const okXs = (v: unknown) => Array.isArray(v) && v.length === XS.length && v.every(x => okReason(x) || (isFiniteNum(x) && Math.abs(x) < 1e18));
export const cleanCardMx = (card: { mx?: unknown }) => clean(card, (k, v) => (k as string) === "xs" ? okXs(v) : okReason(v) || (Array.isArray(v) && v.length === 3 && okNum(k, v[0]) && isRealDay(v[1]) && isRealDay(v[2])));
export const cleanRowMx = (row: { mx?: unknown }) => clean(row, (k, v) => k === "r2s" ? Array.isArray(v) && v.length === 2 && okNum(k, v[0]) && inInt(v[1], 7, 20_000) : okReason(v) || okNum(k, v));
const REASON_ZH: Record<string, string> = {
  NO_US_GAAP_FACTS: "非美國會計準則申報", NO_FACTS_FILE: "本機無此公司 SEC 財報檔", NO_BALANCE_SHEET: "無資產負債表資料", FACTS_STALE: "財報資料過舊", NO_OPERATING_INCOME_TTM: "缺近四季營業利益",
  NO_EQUITY: "缺股東權益", INVESTED_CAPITAL_NONPOSITIVE: "投入資本不為正", EQUITY_NONPOSITIVE: "股東權益不為正", NO_NET_INCOME_TTM: "缺近四季淨利", NO_LIABILITIES: "缺負債科目",
  ASSETS_NONPOSITIVE: "資產不為正", NO_DA_TTM: "缺折舊攤銷", EBITDA_NONPOSITIVE: "EBITDA 不為正", NO_CFO_TTM: "缺營業現金流", NO_CAPEX_TAG: "缺資本支出科目",
  TTM_PERIOD_MISMATCH: "各組成項目的期間不同期", NO_REVENUE_TTM: "缺近四季營收", REVENUE_HISTORY_UNDER_2Y: "營收歷史不足兩年", REVENUE_FY_STALE: "最近一個完整會計年度已過舊",
  REVENUE_NONPOSITIVE: "營收不為正", NO_PRICE_ROW: "無股價資料", NO_GROSS_PROFIT_TTM: "缺毛利科目", GM_OUT_OF_RANGE: "毛利率超出可顯示範圍", NO_QUOTE: "無報價",
  PRICE_HISTORY_UNDER_2Y: "股價歷史不足兩年", DISTRIBUTION_IN_WINDOW: "兩年內有配發，年化報酬未還原", TWO_YEAR_RETURN_BELOW_MINUS_100: "兩年跌幅達 100%", NO_PREPAYMENTS: "無預收款科目",
  YAHOO_NO_ITEM: "Yahoo 無此科目", YAHOO_ONE_YEAR_ONLY: "Yahoo 僅提供 4 季與 1 個年度，無年增可比", NONSEC_CACHE_MISSING: "Yahoo 基本面本輪未收到", NON_SEC: "非 SEC 申報者無此科目",
  PREPAY_STALE: "預收款科目已逾 400 天未申報", NO_FX_RATE: "無匯率可換算為美元", PREPAY_NEGLIGIBLE: "預收款占營收不足 0.05%", METRIC_ERROR: "計算失敗",
};
export const reasonZh = (code: string) => REASON_ZH[code] ?? "原因未列";
export const reasonZhUx = (code: string) => code === "TTM_PERIOD_MISMATCH" ? "組成項目的期末相差過大" : code === "NO_QUOTE" ? "價格來源（Yahoo）本輪未提供或在隔離" : reasonZh(code);
const short = (v: number) => { const a = Math.abs(v), s = v < 0 ? "-" : ""; return a >= 1e12 ? `${s}${Number((a / 1e12).toPrecision(3))}T` : a >= 1e9 ? `${s}${Number((a / 1e9).toPrecision(3))}B` : a >= 1e6 ? `${s}${Number((a / 1e6).toPrecision(3))}M` : `${s}${Math.round(a)}`; };
const signed = (v: number) => `${v >= 0 ? "+" : "-"}${Math.abs(v).toFixed(1)}%`, plain = (v: number) => `${v.toFixed(1)}%`;
const FORMAT: Record<MxKey, (v: number) => string> = { roic: plain, roe: plain, dr: plain, nde: v => `${v.toFixed(2)} 倍`, fcf: v => `US$ ${short(v)}`, fm: signed, rc: signed, r2: signed, pc: plain };
const LABEL: Record<MxKey, string> = { roic: "ROIC（投入資本報酬）", roe: "ROE（股東權益報酬）", dr: "負債比（負債／資產）", nde: "淨負債／EBITDA", fcf: "自由現金流（近四季）", fm: "FCF 率（自由現金流／營收）", rc: "營收 2Y 年複合成長", r2: "股價 2Y 年化報酬", pc: "預收款／合約負債覆蓋（占近四季營收）" };
export const rowCell = (mx: V351RowMetrics | undefined, key: MxKey): string => { const v = mx?.[key]; return typeof v === "number" ? FORMAT[key](v) : DASH; };
export interface Top20RowInput { rank: number; ticker: string; name: string | null; yoy: string; orders: string | null; mx?: V351RowMetrics; markers: readonly string[] }
export type RevFact = [number, "T" | "Q" | "Y" | "X" | "M" | "C", "CAP" | "INV" | "MEM" | "STALE"];
export const validRevFact = (v: unknown): v is RevFact => Array.isArray(v) && v.length === 3 && isFiniteNum(v[0]) && Math.abs(v[0]) < 100_000 && ["T", "Q", "Y", "X", "M", "C"].includes(String(v[1])) && ["CAP", "INV", "MEM", "STALE"].includes(String(v[2]));
const FY_LABEL: Record<RevFact[1], string> = { T: "近 12 月", Y: "最近財年", X: "近四季對前一財年（期間不同）", M: "最新單月（TWSE／TPEx）", C: "年初至最新月累計（TWSE／TPEx）", Q: "最近一季" };
export const factYoyText = (fy: RevFact) => `${FY_LABEL[fy[1]]}營收年增 ${fy[0] >= 0 ? "+" : "-"}${Math.abs(fy[0]).toFixed(Math.abs(fy[0]) >= 100 ? 0 : 1)}%（${fy[2] === "STALE" ? "營收基礎已逾期，" : ""}不外推）`;
export const top20Title = (pool: number) => `SEC 財報成長 Top20（觀察池 ${pool} 檔）`;
export const ppText = (pp: number, weeks?: number, price?: boolean) => price ? `估值位置：股價在自身近 ${weeks ?? 104} 週 ${pp}% 分位（營收取最近四季固定，P/S 分位同價格分位）` : weeks !== undefined && weeks < 100 ? `估值位置：P/S 在自身近 ${weeks} 週 ${pp}% 分位` : `估值位置：P/S 在自身兩年 ${pp}% 分位`;
export const top20Pills = (x: Top20RowInput): string[] => [`訂單估 12M ${x.orders ?? DASH}`, `ROIC ${rowCell(x.mx, "roic")}`, `負債比 ${rowCell(x.mx, "dr")}`, `FCF 率 ${rowCell(x.mx, "fm")}`, `預收款覆蓋 ${rowCell(x.mx, "pc")}`, ...x.markers];
export function top20RowLines(x: Top20RowInput, trim: { pills: number; nameMax: number } = { pills: Infinity, nameMax: Infinity }): unknown[] {
  const name = x.name && trim.nameMax > 0 ? Array.from(x.name).slice(0, trim.nameMax).join("") : "";
  return [uiText(`${x.rank}. ${x.ticker}${name ? ` ${name}` : ""}`, "xs", T.ink, { weight: "bold" }), statLine([{ label: "營收 YoY", value: x.yoy }, { label: "2Y 年化", value: rowCell(x.mx, "r2"), ...(rowCell(x.mx, "r2") === DASH ? { color: T.subtle } : {}) }]), ...pillRows(top20Pills(x).slice(0, trim.pills), 3)];
}
export function metricLines(mx: V351CardMetrics | undefined): unknown[] {
  const out: unknown[] = [...sectionHead("財務體質指標（SEC XBRL，附期末與申報日）")];
  if (!mx) return [...out, uiText(`${DASH}（本輪封存未含此資料）`, "xs", T.subtle)];
  for (const key of MX_KEYS) {
    const cell = mx[key];
    if (cell === undefined || typeof cell === "string") { out.push(labelValue(LABEL[key], `${DASH}（${cell === undefined ? "本輪未提供" : reasonZh(cell)}）`, { color: T.subtle })); continue; }
    const [val, end, filed] = cell, txt = FORMAT[key](val);
    out.push(labelValue(LABEL[key], txt, { weight: "bold", color: key === "r2" || key === "fm" || key === "rc" ? signColor(txt) : T.ink }),
      uiText(key === "r2" ? `價格 as of ${end}（日收盤，非即時）` : `as of ${end}｜申報 ${filed}`, "xxs", T.subtle));
  }
  out.push(uiText("ROIC＝近四季營業利益×(1−稅率)÷(負債＋權益−現金)；FCF＝營業現金流−資本支出；預收款只是訂單下限，不是訂單。", "xxs", T.subtle));
  return out;
}
