/**
 * v3.4.9 (T12): the per-company deep block `dc` sealed inside the company view-model card (scripts/v349_seal_blocks.py) and its card lines.
 * Every line states its own date and, for SEC documents, links the filing; a key that fails validation is dropped on its own (never fatal), and
 * a card without a key says nothing about it. A v3.4.8 Worker ignores `dc`; this reader ignores any key it does not know.
 */
import K8_CONFIG from "../../../config/v352-8k-items-v1.json";
import { BASIS_ZH } from "./covered-call";
import { LINE_THEME as T, footnote, labelValue, sectionHead, uiText } from "./line-theme";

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
  atm?: V349Atm;
  /** [filed, the company's own sentence, amount USD | null, customer | null, EDGAR path]: 8-K Item 1.01 / 7.01 / 8.01 and Ex.99 excerpts about an order, supply agreement, backlog or award. */
  on?: Array<[string, string, number | null, string | null, string]>;
  op?: V349Options;
  /** v3.5.2: [filed, 8-K item code of config/v352-8k-items-v1.json, EDGAR path] (max 3), newest first. */
  k8?: Array<[string, string, string]>;
  /** v3.5.2: the news radar's gated heat [last seen day, mentions, source groups, 8-K 0/1]: counts and a date only, never a headline. */
  hm?: [string, number, number, 0 | 1];
}
/** The 8-K item table (item -> tag and Chinese label), shared with the sealer. */
export const K8_ITEMS: Readonly<Record<string, { tag: "利多" | "利空" | "中性"; zh: string }>> = K8_CONFIG.items as never;
/** Option summary: a US name has w (weekly) and m (monthly) as ["ok", expiry, dte, IV | null, delta | null, delta basis | null] or ["no", reason]; a non-US name has
 * r = [jurisdiction, provider id | null, rights status, sealed read failure | null] from the options rights matrix. */
export type V349Cycle = ["ok" | "nm", string, number, number | null, number | null, string | null] | ["no", string] | V349Hv;
/** v3.5.8 U1: ["hv", horizon days, HV30 %, last close, currency, low, high, "D" daily | "W" 26 weekly closes]: the +-1 sigma range of that horizon from historical volatility, never an option quote. "nm" = the nearest monthly quote shown in the weekly slot. */
export type V349Hv = ["hv", number, number, number, string, number, number, "D" | "W"];
export interface V349Options { w?: V349Cycle; m?: V349Cycle; r?: [string, string | null, string, string | null]; a?: string; h?: number; v?: V349Hv }
/** Shelf (S-3 / S-3ASR, registered ceiling), newest 424B5 (ATM flag, program size), 10-Q disclosed ATM sale and the thesis_phase block reason. */
export interface V349Atm {
  sh?: [string, string, string, number | null];
  p?: [string, string, 0 | 1, number | null];
  q?: [string, string | null, number | null, "tag" | "text", string | null];
  ab?: [string, number | null];
}

const MA_FORMS = new Set(["425", "DEFM14A", "PREM14A", "S-4", "SC TO-T", "SC 14D9"]);
const ATM_FLAGS = new Set(["ATM_BLOCK", "ATM_OVERHANG", "ATM_CAPACITY_UNKNOWN"]);
const posOrNull = (v: unknown) => v === null || (isNum(v) && v > 0);
const validAtm: Record<string, (v: unknown) => boolean> = {
  sh: v => arr(v, 4, 4) && (v[0] === "S-3" || v[0] === "S-3ASR") && isDay(v[1]) && typeof v[2] === "string" && SEC_PATH.test(v[2]) && posOrNull(v[3]),
  p: v => arr(v, 4, 4) && isDay(v[0]) && typeof v[1] === "string" && SEC_PATH.test(v[1]) && (v[2] === 0 || v[2] === 1) && posOrNull(v[3]),
  q: v => arr(v, 5, 5) && isDay(v[0]) && (v[1] === null || txt(v[1], 200)) && posOrNull(v[2]) && (v[3] === "tag" || v[3] === "text") && path(v[4])
    && (v[3] === "tag" ? v[1] === null && v[2] !== null : v[1] !== null),
  ab: v => arr(v, 2, 2) && typeof v[0] === "string" && ATM_FLAGS.has(v[0]) && (v[1] === null || (isNum(v[1]) && v[1] >= 0 && v[1] < 1e6)),
};
const validHv = (v: unknown[]) => v.length === 8 && Number.isSafeInteger(v[1]) && (v[1] as number) >= 1 && (v[1] as number) <= 400 && isNum(v[2]) && v[2] > 0 && v[2] < 2000 && isNum(v[3]) && v[3] > 0
  && typeof v[4] === "string" && /^[A-Z]{3}$/.test(v[4]) && isNum(v[5]) && v[5] > 0 && isNum(v[6]) && v[6] >= v[5] && (v[7] === "D" || v[7] === "W");
const validCycle = (v: unknown) => arr(v, 2, 8) && (v[0] === "no" ? v.length === 2 && txt(v[1], 40) : v[0] === "hv" ? validHv(v)
  : (v[0] === "ok" || v[0] === "nm") && v.length === 6 && isDay(v[1]) && Number.isSafeInteger(v[2]) && (v[2] as number) >= 0 && (v[2] as number) <= 800
    && (v[3] === null || (isNum(v[3]) && v[3] > 0 && v[3] < 20)) && (v[4] === null || (isNum(v[4]) && v[4] >= 0 && v[4] <= 1))
    && (v[5] === null || (typeof v[5] === "string" && v[5] in BASIS_ZH)));
const validOp: Record<string, (v: unknown) => boolean> = {
  w: validCycle, m: validCycle,
  a: v => typeof v === "string" && /^[A-Z.-]{1,8}$/.test(v),
  h: v => isNum(v) && v > 0 && v < 2000,
  v: v => arr(v, 8, 8) && v[0] === "hv" && validHv(v),
  r: v => arr(v, 4, 4) && txt(v[0], 3) && (v[1] === null || txt(v[1], 40)) && txt(v[2], 40) && (v[3] === null || txt(v[3], 40)),
};
const F13_ACTIONS = new Set(["NEW", "ADD", "TRIM", "EXIT", "UNCHANGED"]);
const valid: Record<string, (v: unknown) => boolean> = {
  ly: v => arr(v, 2, 2) && txt(v[0], 24) && txt(v[1], 24),
  f13: v => arr(v, 4, 4) && isDay(v[0]) && typeof v[1] === "string" && F13_ACTIONS.has(v[1]) && (v[2] === null || (isNum(v[2]) && v[2] >= -1 && v[2] <= 1000)) && isNum(v[3]) && v[3] >= 0,
  ev: v => arr(v, 1, 2) && v.every(e => arr(e, 4, 4) && isDay(e[0]) && txt(e[1], 40) && path(e[2]) && (e[3] === 0 || e[3] === 1)),
  atm: v => isObj(v) && cleanKeys(v, validAtm) > 0,
  op: v => isObj(v) && cleanKeys(v, validOp) > 0,
  on: v => arr(v, 1, 2) && v.every(e => arr(e, 5, 5) && isDay(e[0]) && txt(e[1], 260) && posOrNull(e[2]) && (e[3] === null || txt(e[3], 60))
    && (e[2] !== null || e[3] !== null) && typeof e[4] === "string" && SEC_PATH.test(e[4])),
  ma: v => arr(v, 1, 2) && v.every(e => arr(e, 3, 3) && typeof e[0] === "string" && MA_FORMS.has(e[0]) && isDay(e[1]) && typeof e[2] === "string" && SEC_PATH.test(e[2])),
  k8: v => arr(v, 1, 3) && v.every(e => arr(e, 3, 3) && isDay(e[0]) && typeof e[1] === "string" && Object.hasOwn(K8_ITEMS, e[1]) && typeof e[2] === "string" && SEC_PATH.test(e[2])),
  hm: v => arr(v, 4, 4) && isDay(v[0]) && Number.isSafeInteger(v[1]) && (v[1] as number) >= 1 && (v[1] as number) <= 1e6 && Number.isSafeInteger(v[2]) && (v[2] as number) >= 1
    && (v[2] as number) <= 20 && (v[3] === 0 || v[3] === 1) && (v[3] === 1 || (v[2] as number) >= 2),   // the radar gate: an 8-K or at least two independent source groups
  ca: v => arr(v, 5, 5) && txt(v[0], 20) && txt(v[1], 20) && (v[2] === null || txt(v[2], 40)) && txt(v[3], 15) && path(v[4]),
};

/** Drops every key that is unknown or invalid; returns how many are left. */
function cleanKeys(obj: Record<string, unknown>, rules: Record<string, (v: unknown) => boolean>): number {
  for (const key of Object.keys(obj)) if (!rules[key] || !rules[key]!(obj[key])) delete obj[key];
  return Object.keys(obj).length;
}

/** Drops every key that is unknown or invalid; the whole `dc` goes when nothing is left. */
export function cleanDeep(card: { dc?: unknown }): void {
  if (card.dc === undefined) return;
  if (!isObj(card.dc) || cleanKeys(card.dc, valid) === 0) delete card.dc;
}

const short = (v: number) => (v >= 1e9 ? `${Number((v / 1e9).toPrecision(3))}B` : v >= 1e6 ? `${Number((v / 1e6).toPrecision(3))}M` : String(Math.round(v)));
const secLink = (label: string, p: string) => uiText(`${label}｜sec.gov/Archives/edgar/data/${p}`, "xxs", T.muted,
  { action: { type: "uri", label: "SEC原文", uri: EDGAR + p } });
const KIND: Record<string, string> = { ALL_STOCK: "全股票併購", CASH: "現金併購", MIXED: "股票加現金併購", DISTRIBUTION: "分拆配發" };
const STATUS: Record<string, string> = { PENDING: "待完成（登記不等於完成）", CLOSED: "已完成", TERMINATED: "已終止" };
const ACTION: Record<string, string> = { NEW: "新進", ADD: "加碼", TRIM: "減碼", EXIT: "清倉", UNCHANGED: "持平" };

/** The card lines of the deep block ([] without one). */
export function deepLines(dc: V349Deep | undefined, linkOnly = false): unknown[] {
  if (!dc) return [];
  // linkOnly (v3.5.3 cards): a source link reads 「點開看原文」 like the event rows do, never the raw URL as text; the default keeps the v3.5.1 text byte for byte
  const link = (label: string, p: string) => linkOnly ? uiText(`${label}｜點開看原文`, "xxs", T.muted, { action: { type: "uri", label: "SEC原文", uri: EDGAR + p } }) : secLink(label, p);
  const out: unknown[] = [...sectionHead("公司深度資料（逐項附日期與來源）")];
  if (dc.ly) out.push(labelValue("瓶頸層", `${dc.ly[1]}（${dc.ly[0]}）`));
  if (dc.ca) {
    const [kind, status, close, other, p] = dc.ca;
    out.push(labelValue("公司行動", `${KIND[kind] ?? kind}｜${STATUS[status] ?? status}｜對象 ${other}${close ? `｜預計 ${close}` : ""}`, { weight: "bold" }));
    if (p) out.push(link("登記來源", p));
  }
  for (const [form, filed, p] of dc.ma ?? []) {
    out.push(labelValue("併購相關申報", `${form}｜${filed}`, { weight: "bold" }));
    out.push(link("申報原文（申報不等於交易成立）", p));
  }
  if (dc.op) out.push(...optionLines(dc.op));
  if (dc.on) {
    for (const [filed, sentence, amount, customer, p] of dc.on) {
      out.push(labelValue("最新訂單消息", `${filed}${amount === null ? "" : `｜US$ ${short(amount)}`}${customer === null ? "" : `｜${customerLabel(sentence, customer)} ${customer}`}`, { weight: "bold" }));
      out.push(footnote(`公司公告摘錄：${sentence}`));
      out.push(link("公告原文", p));
    }
    out.push(footnote("公司公告摘錄（含未交貨訂單 / backlog 敘述），不代表財測"));
  }
  if (dc.atm) out.push(...atmLines(dc.atm));
  if (dc.f13) {
    const [period, action, pct, value] = dc.f13;
    out.push(labelValue("13F 持倉變動（線索）", `${ACTION[action] ?? action}${pct === null ? "" : ` ${pct >= 0 ? "+" : ""}${(pct * 100).toFixed(1)}%`}｜US$ ${short(value)}`));
    out.push(footnote(`Situational Awareness LP 13F-HR，季末 ${period}；季末部位，非即時，非公司事實；金額含買權名目價值`));
  }
  for (const [date, headline, p, reviewed] of dc.ev ?? []) {
    out.push(footnote(`${date}｜${headline}｜${reviewed ? "已審核" : "內容待查"}`));
    if (p) out.push(link("公告原文", p));
  }
  return out;
}

const AB_TEXT = (flag: string, pct: number | null) => flag === "ATM_BLOCK" ? `ATM 規模約佔市值 ${pct}%（研究規則門檻 50%）`
  : flag === "ATM_OVERHANG" ? `ATM 規模約佔市值 ${pct}%（研究規則門檻 5%）`
  : "有 ATM，但計畫規模或市值缺資料";

/** ATM lines: the shelf ceiling and the latest 424B5 are registrations, not sales; only the 10-Q line states what was sold, in the company's own words or tag. */
function atmLines(a: V349Atm): unknown[] {
  const out: unknown[] = [];
  if (a.ab) out.push(labelValue("ATM 規模", AB_TEXT(a.ab[0], a.ab[1] === null ? null : Number(a.ab[1].toFixed(1))), { weight: "bold" }));
  if (a.sh) {
    const [form, filed, p, cap] = a.sh;
    out.push(labelValue("貨架註冊", `${form}｜${filed}｜${form === "S-3ASR" ? "自動貨架，未載明金額上限" : cap === null ? "封面未載明金額上限" : `封面上限 US$ ${short(cap)}`}`));
    out.push(secLink("註冊上限不是已售或剩餘金額", p));
  }
  if (a.p) {
    const [filed, p, atm, cap] = a.p;
    out.push(labelValue("最新 424B5", `${filed}｜${atm ? `含 ATM 計畫${cap === null ? "（規模未載明）" : `（規模 US$ ${short(cap)}）`}` : "非 ATM 增發"}`));
    out.push(secLink("招股說明書", p));
  }
  if (a.q) {
    const [filed, sentence, amount, via, p] = a.q;
    out.push(labelValue("10-Q 揭露 ATM 銷售", via === "tag" ? `${filed}｜XBRL 標記金額 US$ ${short(amount!)}` : `${filed}｜公司文件摘錄${amount === null ? "" : `｜US$ ${short(amount)}`}`));
    if (sentence) out.push(footnote(sentence));
    if (p) out.push(secLink("10-Q 原文", p));
  }
  return out;
}

/** 客戶 only when the sentence makes the name the buyer of the registrant's goods (order / award wording after from / by); every other with / for / to name is 相對方. */
export const customerLabel = (sentence: string, name: string): string =>
  /\b(?:orders?|awarded|awards?)\b/i.test(sentence) && new RegExp(`\\b(?:from|by)\\s+${name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}`).test(sentence) ? "客戶" : "相對方";

const BADGE_TEXT: Record<string, string> = { "13F": "13F", ATM: "ATM", MA: "併購", ORD: "訂單消息" };
/** Top20 row markers: a known code each, in the sealed order, at most once; an invalid list is dropped (never fatal). */
export function cleanBadges(row: { bd?: unknown }): void {
  if (row.bd === undefined) return;
  const ok = Array.isArray(row.bd) && row.bd.length >= 1 && row.bd.length <= 4 && row.bd.every((b, i, all) => typeof b === "string" && b in BADGE_TEXT && all.indexOf(b) === i);
  if (!ok) delete row.bd;
}
/** "13F｜ATM｜併購｜訂單消息" of a row, or "" without markers. */
export const badgeText = (bd: readonly string[] | undefined): string => (bd ?? []).map(b => BADGE_TEXT[b]).join("｜");

const RIGHTS_ZH: Record<string, string> = {
  licence_required: "需另行授權", automated_access_prohibited: "禁止自動存取", review_before_enable: "權利審查未完成", reviewed_public_access: "公開資料，但本服務未建置來源",
  operator_accepted_unlicensed: "營運者接受（未授權）的延遲來源", NO_PROVIDER: "權利矩陣沒有此市場的來源",
};
const JURISDICTION_ZH: Record<string, string> = { SE: "瑞典", TW: "台灣", JP: "日本", KR: "韓國", EU: "歐洲", DE: "德國", CA: "加拿大", UK: "英國", HK: "香港" };

/** v3.5.8 U1: the HV30 +-1 sigma range text of an hv cycle, for `days` calendar days (the cycle's own horizon unless given: spot x exp(+/- HV x sqrt(days / 365))). Shared by the company card and the standalone option card. */
export function hvText(c: V349Hv, days: number = c[1]): string {
  const [, , hv, spot, ccy, , , hb] = c, px = (n: number) => String(Number(n.toPrecision(4))), move = hv / 100 * Math.sqrt(days / 365);
  const [low, high] = days === c[1] ? [c[5], c[6]] : [spot * Math.exp(-move), spot * Math.exp(move)];
  return `歷史波動推估（非期權報價）｜${days} 日 ±1σ ${ccy} ${px(low)}～${px(high)}（±${(move * 100).toFixed(1)}%）｜HV30 ${hv.toFixed(1)}%${hb === "W" ? "（26 週週收盤）" : ""}｜現價 ${px(spot)}`;
}

/** Weekly and monthly option summary (delayed observation, IV and delta with the label of the existing model) or, for a non-US name, the rights-matrix reason. */
function optionLines(o: V349Options): unknown[] {
  const cycle = (title: string, c: V349Cycle | undefined) => {
    if (!c) return [];
    if (c[0] === "no") return [labelValue(title, `本輪無資料：${c[1]}`)];
    if (c[0] === "hv") return [labelValue(title, hvText(c))];
    const [, expiry, dte, iv, delta, basis] = c;
    return [labelValue(title, `${expiry}（${dte} 天）｜IV ${iv === null ? `未提供${o.h ? `（HV30 ${o.h.toFixed(1)}%）` : ""}` : `${(iv * 100).toFixed(1)}%`}｜Delta ${delta === null ? "未提供" : delta.toFixed(2)}${basis ? `（${BASIS_ZH[basis as keyof typeof BASIS_ZH]}）` : ""}${c[0] === "nm" ? "｜本週無合格週選，改列最近月選" : ""}`)];
  };
  const rights = o.r ? [labelValue("期權", `${JURISDICTION_ZH[o.r[0]] ?? o.r[0]}市場：${RIGHTS_ZH[o.r[2]] ?? o.r[2]}${o.r[3] ? `；本輪讀取失敗（${o.r[3]}）` : "；本服務不抓取"}`),
    footnote("權利矩陣：config/public-options-provider-candidates.json；不是沒有期權，也不是已涵蓋")] : [];
  const adr = o.a ? [footnote(`期權取自美股 ADR ${o.a} 的鏈（未平倉量 100 以上、Bid 為正）`)] : [];
  return [...rights, ...cycle("每週期權", o.w), ...cycle("每月期權", o.m), ...adr, ...(o.r && !o.w && !o.m ? [] : [footnote(`延遲報價，非即時；平衡型一檔；Greeks 僅 Delta（沿用既有模型標記），非建議${[o.w, o.m].some(c => c?.[0] === "hv" || c?.[0] === "nm") ? "；歷史波動推估為價格區間，不是期權報價" : ""}`)])];
}
