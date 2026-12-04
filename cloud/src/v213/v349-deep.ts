import K8_CONFIG from "../../../config/v352-8k-items-v1.json";
import { BASIS_ZH } from "./covered-call";
import { LINE_THEME as T, footnote, labelValue, sectionHead, uiText } from "./line-theme";
import { cleanKeys, hasOwn, inInt, isFiniteNum, isRealDay, isRecord, pctFmt, positiveNum, strRange } from "./shared-kit";
const SEC_PATH = /^\d{1,10}\/\d{18}\/[A-Za-z0-9_.-]{1,120}$/, EDGAR = "https://www.sec.gov/Archives/edgar/data/";
const path = (v: unknown) => v === null || (typeof v === "string" && SEC_PATH.test(v)), arr = (v: unknown, min: number, max: number): v is unknown[] => Array.isArray(v) && v.length >= min && v.length <= max, posOrNull = (v: unknown) => v === null || positiveNum(v);
export interface V349Deep { ly?: [string, string]; f13?: [string, string, number | null, number]; ev?: Array<[string, string, string | null, 0 | 1]>; ca?: [string, string, string | null, string, string | null]; ma?: Array<[string, string, string]>; atm?: V349Atm; on?: Array<[string, string, number | null, string | null, string]>; op?: V349Options; k8?: Array<[string, string, string]>; hm?: [string, number, number, 0 | 1] }
export const K8_ITEMS: Readonly<Record<string, { tag: "利多" | "利空" | "中性"; zh: string }>> = K8_CONFIG.items as never;
export type V349Hv = ["hv", number, number, number, string, number, number, "D" | "W"];
export type V349Cycle = ["ok" | "nm", string, number, number | null, number | null, string | null] | ["no", string] | V349Hv;
export interface V349Options { w?: V349Cycle; m?: V349Cycle; r?: [string, string | null, string, string | null]; a?: string; h?: number; v?: V349Hv }
export interface V349Atm { sh?: [string, string, string, number | null]; p?: [string, string, 0 | 1, number | null]; q?: [string, string | null, number | null, "tag" | "text", string | null]; ab?: [string, number | null] }
const MA_FORMS = new Set(["425", "DEFM14A", "PREM14A", "S-4", "SC TO-T", "SC 14D9"]), ATM_FLAGS = new Set(["ATM_BLOCK", "ATM_OVERHANG", "ATM_CAPACITY_UNKNOWN"]), F13_ACTIONS = new Set(["NEW", "ADD", "TRIM", "EXIT", "UNCHANGED"]);
const validAtm: Record<string, (v: unknown) => boolean> = {
  sh: v => arr(v, 4, 4) && (v[0] === "S-3" || v[0] === "S-3ASR") && isRealDay(v[1]) && typeof v[2] === "string" && SEC_PATH.test(v[2]) && posOrNull(v[3]),
  p: v => arr(v, 4, 4) && isRealDay(v[0]) && typeof v[1] === "string" && SEC_PATH.test(v[1]) && (v[2] === 0 || v[2] === 1) && posOrNull(v[3]),
  q: v => arr(v, 5, 5) && isRealDay(v[0]) && (v[1] === null || strRange(v[1], 200)) && posOrNull(v[2]) && (v[3] === "tag" || v[3] === "text") && path(v[4]) && (v[3] === "tag" ? v[1] === null && v[2] !== null : v[1] !== null),
  ab: v => arr(v, 2, 2) && typeof v[0] === "string" && ATM_FLAGS.has(v[0]) && (v[1] === null || (isFiniteNum(v[1]) && v[1] >= 0 && v[1] < 1e6)),
};
const validHv = (v: unknown[]) => v.length === 8 && inInt(v[1], 1, 400) && positiveNum(v[2]) && v[2] < 2000 && positiveNum(v[3]) && typeof v[4] === "string" && /^[A-Z]{3}$/.test(v[4]) && positiveNum(v[5]) && isFiniteNum(v[6]) && v[6] >= v[5] && (v[7] === "D" || v[7] === "W");
const validCycle = (v: unknown) => arr(v, 2, 8) && (v[0] === "no" ? v.length === 2 && strRange(v[1], 40) : v[0] === "hv" ? validHv(v) : (v[0] === "ok" || v[0] === "nm") && v.length === 6 && isRealDay(v[1]) && inInt(v[2], 0, 800) && (v[3] === null || (positiveNum(v[3]) && v[3] < 20)) && (v[4] === null || (isFiniteNum(v[4]) && v[4] >= 0 && v[4] <= 1)) && (v[5] === null || (typeof v[5] === "string" && v[5] in BASIS_ZH)));
const cleanBy = (obj: Record<string, unknown>, rules: Record<string, (v: unknown) => boolean>) => cleanKeys(obj, (k, v) => Boolean(rules[k]?.(v)));
const validOp: Record<string, (v: unknown) => boolean> = { w: validCycle, m: validCycle, a: v => typeof v === "string" && /^[A-Z.-]{1,8}$/.test(v), h: v => positiveNum(v) && v < 2000, v: v => arr(v, 8, 8) && v[0] === "hv" && validHv(v), r: v => arr(v, 4, 4) && strRange(v[0], 3) && (v[1] === null || strRange(v[1], 40)) && strRange(v[2], 40) && (v[3] === null || strRange(v[3], 40)) };
const valid: Record<string, (v: unknown) => boolean> = {
  ly: v => arr(v, 2, 2) && strRange(v[0], 24) && strRange(v[1], 24), f13: v => arr(v, 4, 4) && isRealDay(v[0]) && typeof v[1] === "string" && F13_ACTIONS.has(v[1]) && (v[2] === null || (isFiniteNum(v[2]) && v[2] >= -1 && v[2] <= 1000)) && isFiniteNum(v[3]) && v[3] >= 0,
  ev: v => arr(v, 1, 2) && v.every(e => arr(e, 4, 4) && isRealDay(e[0]) && strRange(e[1], 40) && path(e[2]) && (e[3] === 0 || e[3] === 1)), atm: v => isRecord(v) && cleanBy(v, validAtm) > 0, op: v => isRecord(v) && cleanBy(v, validOp) > 0,
  on: v => arr(v, 1, 2) && v.every(e => arr(e, 5, 5) && isRealDay(e[0]) && strRange(e[1], 260) && posOrNull(e[2]) && (e[3] === null || strRange(e[3], 60)) && (e[2] !== null || e[3] !== null) && typeof e[4] === "string" && SEC_PATH.test(e[4])),
  ma: v => arr(v, 1, 2) && v.every(e => arr(e, 3, 3) && typeof e[0] === "string" && MA_FORMS.has(e[0]) && isRealDay(e[1]) && typeof e[2] === "string" && SEC_PATH.test(e[2])),
  k8: v => arr(v, 1, 3) && v.every(e => arr(e, 3, 3) && isRealDay(e[0]) && typeof e[1] === "string" && hasOwn(K8_ITEMS, e[1]) && typeof e[2] === "string" && SEC_PATH.test(e[2])),
  hm: v => arr(v, 4, 4) && isRealDay(v[0]) && inInt(v[1], 1, 1e6) && inInt(v[2], 1, 20) && (v[3] === 0 || v[3] === 1) && (v[3] === 1 || (v[2] as number) >= 2), ca: v => arr(v, 5, 5) && strRange(v[0], 20) && strRange(v[1], 20) && (v[2] === null || strRange(v[2], 40)) && strRange(v[3], 15) && path(v[4]),
};
export const cleanDeep = (card: { dc?: unknown }) => { if (card.dc !== undefined && (!isRecord(card.dc) || cleanBy(card.dc, valid) === 0)) delete card.dc; };
const short = (v: number) => (v >= 1e9 ? `${Number((v / 1e9).toPrecision(3))}B` : v >= 1e6 ? `${Number((v / 1e6).toPrecision(3))}M` : String(Math.round(v)));
const secLink = (label: string, p: string) => uiText(`${label}｜sec.gov/Archives/edgar/data/${p}`, "xxs", T.muted, { action: { type: "uri", label: "SEC原文", uri: EDGAR + p } });
const KIND: Record<string, string> = { ALL_STOCK: "全股票併購", CASH: "現金併購", MIXED: "股票加現金併購", DISTRIBUTION: "分拆配發" }, STATUS: Record<string, string> = { PENDING: "待完成（登記不等於完成）", CLOSED: "已完成", TERMINATED: "已終止" }, ACTION: Record<string, string> = { NEW: "新進", ADD: "加碼", TRIM: "減碼", EXIT: "清倉", UNCHANGED: "持平" };
export function deepLines(dc: V349Deep | undefined, linkOnly = false): unknown[] {
  if (!dc) return []; const link = (label: string, p: string) => linkOnly ? uiText(`${label}｜點開看原文`, "xxs", T.muted, { action: { type: "uri", label: "SEC原文", uri: EDGAR + p } }) : secLink(label, p);
  const out: unknown[] = [...sectionHead("公司深度資料（逐項附日期與來源）")];
  if (dc.ly) out.push(labelValue("瓶頸層", `${dc.ly[1]}（${dc.ly[0]}）`));
  if (dc.ca) { const [k, s, c, o, p] = dc.ca; out.push(labelValue("公司行動", `${KIND[k] ?? k}｜${STATUS[s] ?? s}｜對象 ${o}${c ? `｜預計 ${c}` : ""}`, { weight: "bold" })); if (p) out.push(link("登記來源", p)); }
  for (const [f, fld, p] of dc.ma ?? []) out.push(labelValue("併購相關申報", `${f}｜${fld}`, { weight: "bold" }), link("申報原文（申報不等於交易成立）", p));
  if (dc.op) out.push(...optionLines(dc.op));
  if (dc.on) { for (const [fld, sent, amt, cust, p] of dc.on) out.push(labelValue("最新訂單消息", `${fld}${amt === null ? "" : `｜US$ ${short(amt)}`}${cust === null ? "" : `｜${customerLabel(sent, cust)} ${cust}`}`, { weight: "bold" }), footnote(`公司公告摘錄：${sent}`), link("公告原文", p)); out.push(footnote("公司公告摘錄（含未交貨訂單 / backlog 敘述），不代表財測")); }
  if (dc.atm) out.push(...atmLines(dc.atm));
  if (dc.f13) { const [per, act, pct, val] = dc.f13; out.push(labelValue("13F 持倉變動（線索）", `${ACTION[act] ?? act}${pct === null ? "" : ` ${pctFmt(pct, 1, true)}`}｜US$ ${short(val)}`), footnote(`Situational Awareness LP 13F-HR，季末 ${per}；季末部位，非即時，非公司事實；金額含買權名目價值`)); }
  for (const [d, h, p, rev] of dc.ev ?? []) { out.push(footnote(`${d}｜${h}｜${rev ? "已審核" : "內容待查"}`)); if (p) out.push(link("公告原文", p)); }
  return out;
}
const abText = (flag: string, pct: number | null) => flag === "ATM_BLOCK" ? `ATM 規模約佔市值 ${pct}%（研究規則門檻 50%）` : flag === "ATM_OVERHANG" ? `ATM 規模約佔市值 ${pct}%（研究規則門檻 5%）` : "有 ATM，但計畫規模或市值缺資料";
function atmLines(a: V349Atm): unknown[] {
  const out: unknown[] = [];
  if (a.ab) out.push(labelValue("ATM 規模", abText(a.ab[0], a.ab[1] === null ? null : Number(a.ab[1].toFixed(1))), { weight: "bold" }));
  if (a.sh) { const [f, fld, p, cap] = a.sh; out.push(labelValue("貨架註冊", `${f}｜${fld}｜${f === "S-3ASR" ? "自動貨架，未載明金額上限" : cap === null ? "封面未載明金額上限" : `封面上限 US$ ${short(cap)}`}`), secLink("註冊上限不是已售或剩餘金額", p)); }
  if (a.p) { const [fld, p, atm, cap] = a.p; out.push(labelValue("最新 424B5", `${fld}｜${atm ? `含 ATM 計畫${cap === null ? "（規模未載明）" : `（規模 US$ ${short(cap)}）`}` : "非 ATM 增發"}`), secLink("招股說明書", p)); }
  if (a.q) { const [fld, s, amt, via, p] = a.q; out.push(labelValue("10-Q 揭露 ATM 銷售", via === "tag" ? `${fld}｜XBRL 標記金額 US$ ${short(amt!)}` : `${fld}｜公司文件摘錄${amt === null ? "" : `｜US$ ${short(amt)}`}`)); if (s) out.push(footnote(s)); if (p) out.push(secLink("10-Q 原文", p)); }
  return out;
}
export const customerLabel = (sentence: string, name: string): string => /\b(?:orders?|awarded|awards?)\b/i.test(sentence) && new RegExp(`\\b(?:from|by)\\s+${name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}`).test(sentence) ? "客戶" : "相對方";
const BADGE_TEXT: Record<string, string> = { "13F": "13F", ATM: "ATM", MA: "併購", ORD: "訂單消息" }, RIGHTS_ZH: Record<string, string> = { licence_required: "需另行授權", automated_access_prohibited: "禁止自動存取", review_before_enable: "權利審查未完成", reviewed_public_access: "公開資料，但本服務未建置來源", operator_accepted_unlicensed: "營運者接受（未授權）的延遲來源", NO_PROVIDER: "權利矩陣沒有此市場的來源" }, JURISDICTION_ZH: Record<string, string> = { SE: "瑞典", TW: "台灣", JP: "日本", KR: "韓國", EU: "歐洲", DE: "德國", CA: "加拿大", UK: "英國", HK: "香港" };
export const cleanBadges = (row: { bd?: unknown }) => { if (row.bd !== undefined && (!Array.isArray(row.bd) || !row.bd.length || row.bd.length > 4 || !row.bd.every((b, i, all) => typeof b === "string" && b in BADGE_TEXT && all.indexOf(b) === i))) delete row.bd; };
export const badgeText = (bd: readonly string[] | undefined): string => (bd ?? []).map(b => BADGE_TEXT[b]).join("｜");
export const hvText = (c: V349Hv, days: number = c[1]): string => { const [, , hv, spot, ccy, , , hb] = c, px = (n: number) => String(Number(n.toPrecision(4))), move = hv / 100 * Math.sqrt(days / 365), [lo, hi] = days === c[1] ? [c[5], c[6]] : [spot * Math.exp(-move), spot * Math.exp(move)]; return `歷史波動推估（非期權報價）｜${days} 日 ±1σ ${ccy} ${px(lo)}～${px(hi)}（±${(move * 100).toFixed(1)}%）｜HV30 ${hv.toFixed(1)}%${hb === "W" ? "（26 週週收盤）" : ""}｜現價 ${px(spot)}`; };
function optionLines(o: V349Options): unknown[] {
  const cycle = (title: string, c: V349Cycle | undefined) => !c ? [] : c[0] === "no" ? [labelValue(title, `本輪無資料：${c[1]}`)] : c[0] === "hv" ? [labelValue(title, hvText(c))] : [labelValue(title, `${c[1]}（${c[2]} 天）｜IV ${c[3] === null ? `未提供${o.h ? `（HV30 ${o.h.toFixed(1)}%）` : ""}` : `${(c[3] * 100).toFixed(1)}%`}｜Delta ${c[4] === null ? "未提供" : c[4].toFixed(2)}${c[5] ? `（${BASIS_ZH[c[5] as keyof typeof BASIS_ZH]}）` : ""}${c[0] === "nm" ? "｜本週無合格週選，改列最近月選" : ""}`)];
  const rights = o.r ? [labelValue("期權", `${JURISDICTION_ZH[o.r[0]] ?? o.r[0]}市場：${RIGHTS_ZH[o.r[2]] ?? o.r[2]}${o.r[3] ? `；本輪讀取失敗（${o.r[3]}）` : "；本服務不抓取"}`), footnote("權利矩陣：config/public-options-provider-candidates.json；不是沒有期權，也不是已涵蓋")] : [];
  return [...rights, ...cycle("每週期權", o.w), ...cycle("每月期權", o.m), ...(o.a ? [footnote(`期權取自美股 ADR ${o.a} 的鏈（未平倉量 100 以上、Bid 為正）`)] : []), ...(o.r && !o.w && !o.m ? [] : [footnote(`延遲報價，非即時；平衡型一檔；Greeks 僅 Delta（沿用既有模型標記），非建議${[o.w, o.m].some(c => c?.[0] === "hv" || c?.[0] === "nm") ? "；歷史波動推估為價格區間，不是期權報價" : ""}`)])];
}