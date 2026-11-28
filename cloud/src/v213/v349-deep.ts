/**
 * v3.4.9 (T12): the per-company deep block `dc` sealed inside the company view-model card (scripts/v349_seal_blocks.py) and its card lines.
 * Every line states its own date and, for SEC documents, links the filing; a key that fails validation is dropped on its own (never fatal), and
 * a card without a key says nothing about it. A v3.4.8 Worker ignores `dc`; this reader ignores any key it does not know.
 */
import { LINE_THEME as T, divider, footnote, labelValue, uiText } from "./line-theme";

const DAY = /^\d{4}-\d{2}-\d{2}$/;
const SEC_PATH = /^\d{1,10}\/\d{18}\/[A-Za-z0-9_.-]{1,120}$/;
const EDGAR = "https://www.sec.gov/Archives/edgar/data/";
const isObj = (v: unknown): v is Record<string, unknown> => !!v && typeof v === "object" && !Array.isArray(v);
const isNum = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);
const isDay = (v: unknown): v is string => typeof v === "string" && DAY.test(v) && Number.isFinite(Date.parse(v + "T00:00:00Z"))
  && new Date(v + "T00:00:00Z").toISOString().slice(0, 10) === v;
const txt = (v: unknown, max: number) => typeof v === "string" && v.length > 0 && v.length <= max;
const path = (v: unknown) => v === null || (typeof v === "string" && SEC_PATH.test(v));
const arr = (v: unknown, min: number, max: number): v is unknown[] => Array.isArray(v) && v.length >= min && v.length <= max;

export interface V349Deep {
  ly?: [string, string];
  f13?: [string, string, number | null, number];
  ev?: Array<[string, string, string | null, 0 | 1]>;
  ca?: [string, string, string | null, string, string | null];
  ma?: Array<[string, string, string]>;
}

const MA_FORMS = new Set(["425", "DEFM14A", "PREM14A", "S-4", "SC TO-T", "SC 14D9"]);
const F13_ACTIONS = new Set(["NEW", "ADD", "TRIM", "EXIT", "UNCHANGED"]);
const valid: Record<string, (v: unknown) => boolean> = {
  ly: v => arr(v, 2, 2) && txt(v[0], 24) && txt(v[1], 24),
  f13: v => arr(v, 4, 4) && isDay(v[0]) && typeof v[1] === "string" && F13_ACTIONS.has(v[1]) && (v[2] === null || (isNum(v[2]) && v[2] >= -1 && v[2] <= 1000)) && isNum(v[3]) && v[3] >= 0,
  ev: v => arr(v, 1, 2) && v.every(e => arr(e, 4, 4) && isDay(e[0]) && txt(e[1], 40) && path(e[2]) && (e[3] === 0 || e[3] === 1)),
  ma: v => arr(v, 1, 2) && v.every(e => arr(e, 3, 3) && typeof e[0] === "string" && MA_FORMS.has(e[0]) && isDay(e[1]) && typeof e[2] === "string" && SEC_PATH.test(e[2])),
  ca: v => arr(v, 5, 5) && txt(v[0], 20) && txt(v[1], 20) && (v[2] === null || txt(v[2], 40)) && txt(v[3], 15) && path(v[4]),
};

/** Drops every key that is unknown or invalid; the whole `dc` goes when nothing is left. */
export function cleanDeep(card: { dc?: unknown }): void {
  if (card.dc === undefined) return;
  if (!isObj(card.dc)) { delete card.dc; return; }
  for (const key of Object.keys(card.dc)) if (!valid[key] || !valid[key]!(card.dc[key])) delete card.dc[key];
  if (Object.keys(card.dc).length === 0) delete card.dc;
}

const short = (v: number) => (v >= 1e9 ? `${Number((v / 1e9).toPrecision(3))}B` : v >= 1e6 ? `${Number((v / 1e6).toPrecision(3))}M` : String(Math.round(v)));
const secLink = (label: string, p: string) => uiText(`${label}｜sec.gov/Archives/edgar/data/${p}`, "xxs", T.muted,
  { action: { type: "uri", label: "SEC原文", uri: EDGAR + p } });
const KIND: Record<string, string> = { ALL_STOCK: "全股票併購", CASH: "現金併購", MIXED: "股票加現金併購", DISTRIBUTION: "分拆配發" };
const STATUS: Record<string, string> = { PENDING: "待完成（登記不等於完成）", CLOSED: "已完成", TERMINATED: "已終止" };
const ACTION: Record<string, string> = { NEW: "新進", ADD: "加碼", TRIM: "減碼", EXIT: "清倉", UNCHANGED: "持平" };

/** The card lines of the deep block ([] without one). */
export function deepLines(dc: V349Deep | undefined): unknown[] {
  if (!dc) return [];
  const out: unknown[] = [divider(), uiText("公司深度資料（逐項附日期與來源）", "xs", T.muted, { weight: "bold" })];
  if (dc.ly) out.push(labelValue("瓶頸層", `${dc.ly[1]}（${dc.ly[0]}）`));
  if (dc.ca) {
    const [kind, status, close, other, p] = dc.ca;
    out.push(labelValue("公司行動", `${KIND[kind] ?? kind}｜${STATUS[status] ?? status}｜對象 ${other}${close ? `｜預計 ${close}` : ""}`, { weight: "bold" }));
    if (p) out.push(secLink("登記來源", p));
  }
  for (const [form, filed, p] of dc.ma ?? []) {
    out.push(labelValue("併購相關申報", `${form}｜${filed}`, { weight: "bold" }));
    out.push(secLink("申報原文（申報不等於交易成立）", p));
  }
  if (dc.f13) {
    const [period, action, pct, value] = dc.f13;
    out.push(labelValue("13F 持倉變動（線索）", `${ACTION[action] ?? action}${pct === null ? "" : ` ${pct >= 0 ? "+" : ""}${(pct * 100).toFixed(1)}%`}｜US$ ${short(value)}`));
    out.push(footnote(`Situational Awareness LP 13F-HR，季末 ${period}；季末部位，非即時，非公司事實`));
  }
  for (const [date, headline, p, reviewed] of dc.ev ?? []) {
    out.push(footnote(`${date}｜${headline}｜${reviewed ? "已審核" : "內容待查"}`));
    if (p) out.push(secLink("公告原文", p));
  }
  return out;
}
