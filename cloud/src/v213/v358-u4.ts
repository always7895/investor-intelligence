/**
 * v3.5.8 U4 (owner rule: every displayed field is a number, or a labelled substitute number with its method; a reason text alone is a failure).
 * `u4` rides on a sealed company card (scripts/v358_u4.py) and holds only the substitutes of fields the card has no real figure for:
 * y revenue growth, n net margin, g gross-margin substitute, r ROIC substitute, f FCF rate, d DSO in days; each [value, kind, period end].
 * `pe` of an estimate block is the peer-growth estimate of a name with no growth estimate of its own. A key that fails validation is dropped on its own (never fatal).
 */
const DAY = /^\d{4}-\d{2}-\d{2}$/;
const MONTH = /^\d{4}-\d{2}(-\d{2})?$/;
const isNum = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);
const isObj = (v: unknown): v is Record<string, unknown> => !!v && typeof v === "object" && !Array.isArray(v);

export type U4Cell = [number, string, string];
export interface U4 { y?: U4Cell; n?: U4Cell; g?: U4Cell; r?: U4Cell; f?: U4Cell; d?: U4Cell; /** [currency, USD per unit, rate day, source]: the rate a foreign filer's free cash flow was converted with */ x?: [string, number, string, string] }
/** v3.5.8 U9 [growth %, peers, "L" layer | "P" pool, 12M revenue | null, currency | null, anchor day | null]-shaped object of an estimate block. */
export interface PeerEst { g: number; n: number; sc: "L" | "P" | "S"; /** the own growth that was clamped to g (shown as 已封頂) */ o?: number; m12?: number; ccy?: string; an?: string }

const KINDS: Record<Exclude<keyof U4, "x">, string> = { y: "QATMC", n: "TA", g: "XOP", r: "ESD", f: "QY", d: "TQA" };
const okCell = (key: Exclude<keyof U4, "x">, v: unknown): v is U4Cell => Array.isArray(v) && v.length === 3 && isNum(v[0]) && Math.abs(v[0]) < (key === "d" ? 100_000 : 1e6)
  && typeof v[1] === "string" && v[1].length === 1 && KINDS[key].includes(v[1]) && typeof v[2] === "string" && MONTH.test(v[2]);

/** Drops every unknown or invalid key of `card.u4`; the whole block goes when nothing is left. */
export function cleanU4(card: { u4?: unknown }): void {
  if (card.u4 === undefined) return;
  if (!isObj(card.u4)) { delete card.u4; return; }
  for (const key of Object.keys(card.u4)) {
    if (key === "x") { const x = card.u4.x; if (!(Array.isArray(x) && x.length === 4 && typeof x[0] === "string" && /^[A-Z]{3}$/.test(x[0]) && isNum(x[1]) && x[1] > 0 && x[1] < 1e6 && typeof x[2] === "string" && DAY.test(x[2]) && typeof x[3] === "string" && x[3].length <= 40)) delete card.u4.x; continue; }
    if (!(key in KINDS) || !okCell(key as Exclude<keyof U4, "x">, card.u4[key])) delete card.u4[key];
  }
  if (Object.keys(card.u4).length === 0) delete card.u4;
}
export const validPe = (v: unknown): v is PeerEst => isObj(v) && isNum(v.g) && v.g > -100 && v.g < 100_000 && Number.isSafeInteger(v.n) && (v.n as number) >= (v.sc === "S" ? 0 : 1) && (v.sc === "L" || v.sc === "P" || v.sc === "S")
  && (v.o === undefined || (isNum(v.o) && v.o > -100_000 && v.o < 100_000)) && (v.m12 === undefined || (isNum(v.m12) && v.m12 > 0 && typeof v.ccy === "string" && /^[A-Z]{3}$/.test(v.ccy) && typeof v.an === "string" && DAY.test(v.an)));

const month = (end: string) => end.slice(0, 7);
const asOf = (end: string) => `截至 ${month(end)}`;
/** The method of a revenue-growth substitute, in words. */
const EXTREME = 1000;   // a ratio past +-1000 % comes from a tiny base: the card says so
export const extremeNote = (v: number) => Math.abs(v) > EXTREME ? "｜極端值：分母（營收或前期營收）極小，比率失真" : "";
export const yoyNote = (c: U4Cell): string => ({
  Q: `最近一季對去年同季｜${asOf(c[2])}`, A: `年度 YoY（FY${c[2].slice(0, 4)}，最近兩個財年）｜${asOf(c[2])}`,
  T: `近四季合計對前一財年（期間不同，非同期 YoY）｜${asOf(c[2])}`, M: `台灣單月營收 YoY（${month(c[2])}，TWSE／TPEx 公開資料）`, C: `台灣累計營收 YoY（1 至 ${month(c[2]).slice(5)} 月，TWSE／TPEx 公開資料）`,
} as Record<string, string>)[c[1]]! + extremeNote(c[0]);
export const marginNote = (key: "n" | "g" | "r" | "f", c: U4Cell): string => ({
  n: { T: `近四季淨利÷營收｜${asOf(c[2])}`, A: `年度淨利÷營收｜${asOf(c[2])}` },
  g: { X: `（營收−未含折舊的銷貨成本）÷營收，毛利率近似｜${asOf(c[2])}`, O: `無毛利科目，改列營業利益率（替代指標）｜${asOf(c[2])}`, P: `無毛利與營業利益科目，改列稅前利益率（替代指標）｜${asOf(c[2])}` },
  r: { E: `無營業利益科目，以稅前利益近似 EBIT，稅率 21%｜${asOf(c[2])}`, S: `投入資本不為正，改列稅後營業利益÷總資產（替代指標）｜${asOf(c[2])}`, D: `負債取最近可得一季（較早），其餘同期｜${asOf(c[2])}` },
  f: { Y: `無近四季資本支出，改列最近財年 FCF 率｜${asOf(c[2])}`, Q: `近四季營業現金流＋資本支出｜${asOf(c[2])}` },
} as Record<string, Record<string, string>>)[key]![c[1]]! + extremeNote(c[0]);
export const dsoNote = (c: U4Cell): string => `應收帳款天數 DSO（替代指標，非預收款覆蓋）｜${c[1] === "Q" ? "最新一季營收年化" : c[1] === "A" ? "年度營收" : "近四季營收"}｜${asOf(c[2])}`;
export const peerNote = (p: PeerEst): string => p.sc === "S" ? `自身已實現年增${p.o !== undefined ? ` ${p.o >= 0 ? "+" : ""}${p.o}% 已封頂為 ${p.g >= 0 ? "+" : ""}${p.g}%` : "延續"}、非目標價（上下限 ±50%），非公司預估` : `同業增速推估（${p.sc === "L" ? "同層" : "全池"}中位數，${p.n} 檔，上限 +30%），非公司預估、非目標價`;
export const peerTitle = (p: PeerEst): string => p.sc === "S" ? "營收成長預估（自身年增延續）" : "營收成長預估（同業增速推估）";
