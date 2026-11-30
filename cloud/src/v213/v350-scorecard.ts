/**
 * v3.5.0 (T16): the estimate scorecard sealed by scripts/estimate_scorecard.py. `sc` of an estimate_ladders block = the scored past estimates of that
 * name ([kind, horizon months, level, estimate, actual, hit 0|1|null]) with the hit rate of each method [hits, n]; `sc` of the Top20 view model = the
 * ledger size and the hit rate per method. An invalid `sc` is dropped on its own (never fatal); a v3.4.9 Worker ignores it.
 */
import { footnote, labelValue } from "./line-theme";

const isObj = (v: unknown): v is Record<string, unknown> => !!v && typeof v === "object" && !Array.isArray(v);
const num = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);
const count = (v: unknown): v is number => Number.isSafeInteger(v) && (v as number) >= 0 && (v as number) < 1e7;
const hitRate = (v: unknown) => Array.isArray(v) && v.length === 2 && count(v[0]) && count(v[1]) && v[0] <= v[1];
const method = (k: unknown) => typeof k === "string" && /^rev:L[1-5]$/.test(k);   // v3.5.4: the 12M price return is withdrawn, so a scored px row or a px hit rate (old seal) makes the whole `sc` invalid and it is dropped
const rates = (v: unknown) => isObj(v) && Object.keys(v).length <= 6 && Object.entries(v).every(([k, r]) => method(k) && hitRate(r));
const row = (r: unknown) => Array.isArray(r) && r.length === 6 && r[0] === "rev" && (r[1] === 6 || r[1] === 12)
  && method(`${r[0]}:${r[2]}`) && num(r[3]) && num(r[4]) && (r[5] === null || r[5] === 0 || r[5] === 1);

export interface CardScore { p: Array<[string, number, string, number, number, 0 | 1 | null]>; hr: Record<string, [number, number]> }
export interface Top20Score { rec: number; n: number; m: Record<string, [number, number]> }

export const validCardScore = (v: unknown): v is CardScore => isObj(v) && Array.isArray(v.p) && v.p.length >= 1 && v.p.length <= 4 && v.p.every(row) && rates(v.hr);
export const validTop20Score = (v: unknown): v is Top20Score => isObj(v) && count(v.rec) && count(v.n) && v.n <= v.rec && rates(v.m);

const METHOD_TEXT = (k: string) => `營收 ${k.slice(4)}`;
const rate = (r: [number, number]) => `${r[0]}/${r[1]}（${Math.round((r[0] / r[1]) * 100)}%）`;
const SHORT = [[1e12, "T"], [1e9, "B"], [1e6, "M"], [1e3, "K"]] as const;
const amt = (v: number, ccy: string) => { const [d, u] = SHORT.find(([x]) => v >= x) ?? [1, ""]; return `${ccy} ${Number((v / d).toPrecision(3))}${u}`; };

/** The card lines under the estimate block: 上期預估 vs 實際 per scored estimate and the hit rate of its method. */
export function scoreLines(sc: CardScore, ccy: string): unknown[] {
  const out: unknown[] = [];
  for (const [kind, h, lv, est, act, hit] of sc.p) {
    const text = `預估 ${amt(est, ccy)}｜實際 ${amt(act, ccy)}`;
    out.push(labelValue(`上期預估 vs 實際（${METHOD_TEXT(`${kind}:${lv}`)} ${h}M）`, `${text}｜${hit === null ? "未定義區間" : hit ? "命中" : "未命中"}`));
  }
  const rates = [...new Set(sc.p.map(([kind, , lv]) => `${kind}:${lv}`))].flatMap((k) => (sc.hr[k]?.[1] ? [`${METHOD_TEXT(k)} ${rate(sc.hr[k])}`] : []));
  if (rates.length) out.push(footnote(`命中率 ${rates.join("、")}｜營收命中=實際落在回測帶內；已到期樣本少時僅供參考`));
  return out;
}

/** The one Top20 summary line of the scorecard. */
export function top20ScoreLine(sc: Top20Score): string {
  const m = Object.entries(sc.m).map(([k, r]) => `${METHOD_TEXT(k)} ${rate(r)}`).join("、");
  return sc.n === 0 ? `預估核對｜已登錄 ${sc.rec} 筆，尚無到期可核對` : `預估核對｜已登錄 ${sc.rec} 筆，已核對 ${sc.n} 筆｜命中率 ${m || "尚無可判定的區間"}`;
}
