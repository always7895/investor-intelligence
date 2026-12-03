/**
 * v3.5.1 (M1/M4/M5): the company metrics sealed by scripts/v351_metrics.py (`mx`) and their card text.
 * A card carries each metric as [value, period end, filed] or a named reason; a Top20 row carries the value or the reason only.
 * A cell that fails validation is dropped on its own (never fatal); a missing cell prints 「—」, never a blank.
 */
import { LINE_THEME as T, labelValue, pillRows, sectionHead, signColor, statLine, uiText } from "./line-theme";

export const MX_KEYS = ["roic", "roe", "dr", "nde", "fcf", "fm", "rc", "r2", "pc"] as const;
/** v3.5.2: sealed and validated like the others, but only the flag-ON deep card prints it (the v3.5.1 card lists MX_KEYS only). */
export const MX_EXTRA = ["gm", "r2s", "yb", "tb", "xs"] as const;   // x* = the non-SEC Yahoo figures in local currency, read only by the V352_UX card   // yoy and nim: a non-SEC name's revenue YoY and net margin from the Yahoo fundamentals cache   // v3.5.7 N1: r2s = the price move since the first close, sealed only when the history is under two years
export type MxExtraKey = Exclude<typeof MX_EXTRA[number], "xs">;
/** xs (non-SEC names, local currency): [roic, nde, fcf, fm, gm, yoy, nim], each a number or a reason code; read only by the V352_UX card. */
export const XS = ["roic", "nde", "fcf", "fm", "gm", "yoy", "nim"] as const;
export type MxKey = typeof MX_KEYS[number];
export type MxCardCell = [number, string, string] | string;
export type MxRowCell = number | string;
export type V351CardMetrics = Partial<Record<MxKey | MxExtraKey, MxCardCell>> & { xs?: Array<number | string> };
export type V351RowMetrics = Partial<Record<MxKey, MxRowCell>> & { r2s?: [number, number] };   // r2s on a row = [value %, days since the first close]

const DAY = /^\d{4}-\d{2}-\d{2}$/;
const REASON = /^[A-Z][A-Z0-9_]{2,39}$/;
const isObj = (v: unknown): v is Record<string, unknown> => !!v && typeof v === "object" && !Array.isArray(v);
const isDay = (v: unknown): v is string => typeof v === "string" && DAY.test(v) && new Date(v + "T00:00:00Z").toISOString().slice(0, 10) === v;
const LIMIT: Record<MxKey | MxExtraKey, number> = { roic: 1e6, roe: 1e6, dr: 1e6, nde: 1e4, fcf: 1e14, fm: 1e6, rc: 1e6, r2: 1e6, pc: 1e6, gm: 1e3, r2s: 1e6, yb: 2, tb: 2 };
const okNum = (key: MxKey | MxExtraKey, v: unknown): v is number => typeof v === "number" && Number.isFinite(v) && Math.abs(v) < LIMIT[key];
const okReason = (v: unknown): v is string => typeof v === "string" && REASON.test(v);

function clean(holder: { mx?: unknown }, cell: (key: MxKey | MxExtraKey, v: unknown) => boolean): void {
  if (holder.mx === undefined) return;
  if (!isObj(holder.mx)) { delete holder.mx; return; }
  for (const key of Object.keys(holder.mx)) if (!([...MX_KEYS, ...MX_EXTRA] as readonly string[]).includes(key) || !cell(key as MxKey, holder.mx[key])) delete holder.mx[key];
  if (Object.keys(holder.mx).length === 0) delete holder.mx;
}
const okXs = (v: unknown) => Array.isArray(v) && v.length === XS.length && v.every(x => okReason(x) || (typeof x === "number" && Number.isFinite(x) && Math.abs(x) < 1e18));
export const cleanCardMx = (card: { mx?: unknown }) => clean(card, (k, v) => (k as string) === "xs" ? okXs(v) : okReason(v) || (Array.isArray(v) && v.length === 3 && okNum(k, v[0]) && isDay(v[1]) && isDay(v[2])));
export const cleanRowMx = (row: { mx?: unknown }) => clean(row, (k, v) => k === "r2s" ? Array.isArray(v) && v.length === 2 && okNum(k, v[0]) && Number.isSafeInteger(v[1]) && (v[1] as number) >= 7 && (v[1] as number) <= 20_000 : okReason(v) || okNum(k, v));

const REASON_ZH: Record<string, string> = {
  NO_US_GAAP_FACTS: "非美國會計準則申報", NO_FACTS_FILE: "本機無此公司 SEC 財報檔", NO_BALANCE_SHEET: "無資產負債表資料", FACTS_STALE: "財報資料過舊", NO_OPERATING_INCOME_TTM: "缺近四季營業利益",
  NO_EQUITY: "缺股東權益", INVESTED_CAPITAL_NONPOSITIVE: "投入資本不為正", EQUITY_NONPOSITIVE: "股東權益不為正", NO_NET_INCOME_TTM: "缺近四季淨利",
  NO_LIABILITIES: "缺負債科目", ASSETS_NONPOSITIVE: "資產不為正", NO_DA_TTM: "缺折舊攤銷", EBITDA_NONPOSITIVE: "EBITDA 不為正", NO_CFO_TTM: "缺營業現金流",
  NO_CAPEX_TAG: "缺資本支出科目", TTM_PERIOD_MISMATCH: "各組成項目的期間不同期", NO_REVENUE_TTM: "缺近四季營收", REVENUE_HISTORY_UNDER_2Y: "營收歷史不足兩年", REVENUE_FY_STALE: "最近一個完整會計年度已過舊", REVENUE_NONPOSITIVE: "營收不為正",
  NO_PRICE_ROW: "無股價資料", NO_GROSS_PROFIT_TTM: "缺毛利科目", GM_OUT_OF_RANGE: "毛利率超出可顯示範圍", NO_QUOTE: "無報價", PRICE_HISTORY_UNDER_2Y: "股價歷史不足兩年",
  DISTRIBUTION_IN_WINDOW: "兩年內有配發，年化報酬未還原", TWO_YEAR_RETURN_BELOW_MINUS_100: "兩年跌幅達 100%", NO_PREPAYMENTS: "無預收款科目", YAHOO_NO_ITEM: "Yahoo 無此科目", YAHOO_ONE_YEAR_ONLY: "Yahoo 僅提供 4 季與 1 個年度，無年增可比", NONSEC_CACHE_MISSING: "Yahoo 基本面本輪未收到", NON_SEC: "非 SEC 申報者無此科目", PREPAY_STALE: "預收款科目已逾 400 天未申報", NO_FX_RATE: "無匯率可換算為美元", PREPAY_NEGLIGIBLE: "預收款占營收不足 0.05%", METRIC_ERROR: "計算失敗",
};
/** The reason as Chinese text; an unknown code prints a generic phrase, never the code. */
export const reasonZh = (code: string) => REASON_ZH[code] ?? "原因未列";
/** v3.5.7 (V352_UX only): the same text, except that no reason says 「期間不同」 (the flag-OFF card keeps its own wording). */
export const reasonZhUx = (code: string) => code === "TTM_PERIOD_MISMATCH" ? "組成項目的期末相差過大" : code === "NO_QUOTE" ? "價格來源（Yahoo）本輪未提供或在隔離" : reasonZh(code);

const short = (v: number) => { const a = Math.abs(v), s = v < 0 ? "-" : ""; return a >= 1e12 ? `${s}${Number((a / 1e12).toPrecision(3))}T` : a >= 1e9 ? `${s}${Number((a / 1e9).toPrecision(3))}B` : a >= 1e6 ? `${s}${Number((a / 1e6).toPrecision(3))}M` : `${s}${Math.round(a)}`; };
const signed = (v: number) => `${v >= 0 ? "+" : "-"}${Math.abs(v).toFixed(1)}%`;
const plain = (v: number) => `${v.toFixed(1)}%`;
const FORMAT: Record<MxKey, (v: number) => string> = { roic: plain, roe: plain, dr: plain, nde: v => `${v.toFixed(2)} 倍`, fcf: v => `US$ ${short(v)}`, fm: signed, rc: signed, r2: signed, pc: plain };
const LABEL: Record<MxKey, string> = {
  roic: "ROIC（投入資本報酬）", roe: "ROE（股東權益報酬）", dr: "負債比（負債／資產）", nde: "淨負債／EBITDA", fcf: "自由現金流（近四季）",
  fm: "FCF 率（自由現金流／營收）", rc: "營收 2Y 年複合成長", r2: "股價 2Y 年化報酬", pc: "預收款／合約負債覆蓋（占近四季營收）",
};
const DASH = "—";

/** A row cell as text: the figure, or 「—」 for a named reason or a missing cell. */
export const rowCell = (mx: V351RowMetrics | undefined, key: MxKey): string => { const v = mx?.[key]; return typeof v === "number" ? FORMAT[key](v) : DASH; };

/** The Top20 row's first line (one wrapped line of labelled bold figures) and its grey pills, each labelled with what it is; missing = 「—」. */
export interface Top20RowInput {
  rank: number; ticker: string; name: string | null; yoy: string; orders: string | null; mx?: V351RowMetrics; markers: readonly string[];
}
/** v3.5.4 FACT texts shared by every renderer. fy = [reported revenue YoY %, "T" trailing twelve months or "Q" latest quarter, why the estimate is withheld]; no forecast wording. */
export type RevFact = [number, "T" | "Q" | "Y" | "X" | "M" | "C", "CAP" | "INV" | "MEM" | "STALE"];   // STALE (v3.5.7): the revenue base is too old for an estimate, the reported YoY is still a fact
export const validRevFact = (v: unknown): v is RevFact => Array.isArray(v) && v.length === 3 && typeof v[0] === "number" && Number.isFinite(v[0]) && Math.abs(v[0]) < 100_000
  && (v[1] === "T" || v[1] === "Q" || v[1] === "Y" || v[1] === "X" || v[1] === "M" || v[1] === "C") && (v[2] === "CAP" || v[2] === "INV" || v[2] === "MEM" || v[2] === "STALE");
export const factYoyText = (fy: RevFact) => `${fy[1] === "T" ? "近 12 月" : fy[1] === "Y" ? "最近財年" : fy[1] === "X" ? "近四季對前一財年（期間不同）" : fy[1] === "M" ? "最新單月（TWSE／TPEx）" : fy[1] === "C" ? "年初至最新月累計（TWSE／TPEx）" : "最近一季"}營收年增 ${fy[0] >= 0 ? "+" : "-"}${Math.abs(fy[0]).toFixed(Math.abs(fy[0]) >= 100 ? 0 : 1)}%（${fy[2] === "STALE" ? "營收基礎已逾期，" : ""}不外推）`;
/** v3.5.4: while the pool is the fixed candidate list the title says so (N = the sealed candidate count), never 美股 or 全市場. */
export const top20Title = (pool: number) => `SEC 財報成長 Top20（觀察池 ${pool} 檔）`;
/** v3.5.7 N6: `weeks` under 100 (a history shorter than two years, at least 26 weeks) says 「近 N 週」 instead of 「自身兩年」. */
export const ppText = (pp: number, weeks?: number, price?: boolean) => price ? `估值位置：股價在自身近 ${weeks ?? 104} 週 ${pp}% 分位（營收取最近四季固定，P/S 分位同價格分位）` : weeks !== undefined && weeks < 100 ? `估值位置：P/S 在自身近 ${weeks} 週 ${pp}% 分位` : `估值位置：P/S 在自身兩年 ${pp}% 分位`;
/** The pills of line 2 in their fixed order (the byte trimming drops them from the right): order estimate, ROIC, debt ratio, FCF margin, prepayment coverage, markers. */
export const top20Pills = (x: Top20RowInput): string[] => [
  `訂單估 12M ${x.orders ?? DASH}`, `ROIC ${rowCell(x.mx, "roic")}`, `負債比 ${rowCell(x.mx, "dr")}`, `FCF 率 ${rowCell(x.mx, "fm")}`, `預收款覆蓋 ${rowCell(x.mx, "pc")}`, ...x.markers,
];
/** `pills` keeps that many pills from the left, `nameMax` that many code points of the Chinese name (R30 F3 byte budget); line 1 is never trimmed. */
export function top20RowLines(x: Top20RowInput, trim: { pills: number; nameMax: number } = { pills: Infinity, nameMax: Infinity }): unknown[] {
  const name = x.name && trim.nameMax > 0 ? Array.from(x.name).slice(0, trim.nameMax).join("") : "";
  return [
    uiText(`${x.rank}. ${x.ticker}${name ? ` ${name}` : ""}`, "xs", T.ink, { weight: "bold" }),
    statLine([
      { label: "營收 YoY", value: x.yoy },
      { label: "2Y 年化", value: rowCell(x.mx, "r2"), ...(rowCell(x.mx, "r2") === DASH ? { color: T.subtle } : {}) },
    ]),
    ...pillRows(top20Pills(x).slice(0, trim.pills), 3),
  ];
}

/** The company card's metric section: each metric with what it is, its value or named reason, and its period end and filing. */
export function metricLines(mx: V351CardMetrics | undefined): unknown[] {
  const out: unknown[] = [...sectionHead("財務體質指標（SEC XBRL，附期末與申報日）")];
  if (!mx) return [...out, uiText(`${DASH}（本輪封存未含此資料）`, "xs", T.subtle)];
  for (const key of MX_KEYS) {
    const cell = mx[key];
    if (cell === undefined) { out.push(labelValue(LABEL[key], `${DASH}（本輪未提供）`, { color: T.subtle })); continue; }   // dropped by validation or never sealed: still on the card
    if (typeof cell === "string") { out.push(labelValue(LABEL[key], `${DASH}（${reasonZh(cell)}）`, { color: T.subtle })); continue; }
    const [value, end, filed] = cell;
    out.push(labelValue(LABEL[key], FORMAT[key](value), { weight: "bold", color: key === "r2" || key === "fm" || key === "rc" ? signColor(FORMAT[key](value)) : T.ink }));
    out.push(uiText(key === "r2" ? `價格 as of ${end}（日收盤，非即時）` : `as of ${end}｜申報 ${filed}`, "xxs", T.subtle));
  }
  out.push(uiText("ROIC＝近四季營業利益×(1−稅率)÷(負債＋權益−現金)；FCF＝營業現金流−資本支出；預收款只是訂單下限，不是訂單。", "xxs", T.subtle));
  return out;
}
