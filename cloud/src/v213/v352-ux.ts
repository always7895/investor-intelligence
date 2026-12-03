/**
 * v3.5.2 UX (flag V352_UX=1, default OFF): the redesigned Top20 and company cards. Flag OFF = the v3.5.1 builders, byte for byte.
 * Owner 2026-11-30 (PLAN-V38-FINAL field definitions, phase A2):
 *  - Top20 = a cover (once: 規則組樣本外回測年化), five big cards (ranks 1-5) and ONE list bubble (ranks 6-20, rows tappable). A big card shows: 成長潛力 pill in the header,
 *    營收成長預估（12M） (or, when capped or cyclical, the reported YoY as a fact), 估值位置 (P/S percentile in its own two years), 2Y 年化報酬, and an event row only when an event exists. No 1Y on the Top20.
 *    v3.5.4: the 12M model price return and its 熊／牛 band are withdrawn everywhere (unvalidated point return).
 *    No score anywhere (the SEC growth score and the capture score still order the list but are never shown).
 *  - Everything else (6M and 1Y, fundamentals incl. 毛利率, orders, ATM, M&A, news, 13F, Serenity mentions, options summary, 10-K line, up to 5 events) is the company deep card, opened by 「完整報告」.
 * A missing figure is 「—」 plus a tiny reason; a figure the row does carry is never called absent. Colours come from design-tokens only. Inputs the sealed view models
 * do not carry yet (phase B) arrive as `UxContext`.
 */
import type { LineOutboundMessage } from "../line-messages";
import { TOKENS } from "./design-tokens";
import { LINE_THEME as T, chip, clampText, detailsButton, disclosureLine, headerStyle, menuAction, packCarousels, signColor } from "./line-theme";
import { dataTimeText } from "./report-age";
import { humanizeStatusText } from "./status-labels";
import type { PxGrowth, PxHold, V345CompanyCardViewModel, V345Quote, V345Top20ViewModel, V345Top20ViewModelRow, V352R5 } from "./v345-view-models";
import { customerLabel, deepLines, K8_ITEMS, type V349Deep } from "./v349-deep";
import { dsoNote, marginNote, peerNote, peerTitle, yoyNote, type PeerEst, type U4 } from "./v358-u4";
import { factYoyText, ppText, reasonZhUx as reasonZh, top20Title, XS, type MxKey, type RevFact } from "./v351-metrics";

export type UxTag = "利多" | "利空" | "中性" | "ATM" | "併購" | "訂單" | "13F" | "Serenity";
export interface UxEvent { date: string; tag: UxTag; text: string; src: string; url?: string }
const EDGAR = "https://www.sec.gov/Archives/edgar/data/";
/** `src` "pool" (v3.5.7 N2) = the level is the revenue-YoY percentile in the pool and the trend the YoY change (until the r5 receipt gives a per-name score; "單期" = no previous quarter); absent = the r5 definition. */
export interface UxPotential { level: "高" | "中" | "低"; trend: "加速" | "持平" | "減速" | "單期"; src?: "pool" }
/** Optional overrides (the previews and the tests use them; the Worker passes none): `news` = extra events, `d1` = 1-day change in percent, `potential` and `oos` = what the sealed
 * r5 block (`uxFromVm`) says, `cards` = the joined company cards of the Top20 names. Real data comes from the sealed blobs; nothing here is a default. */
export interface UxContext {
  cards?: Record<string, V345CompanyCardViewModel>; news?: Record<string, UxEvent[]>; d1?: Record<string, number>;
  potential?: Record<string, UxPotential>; oos?: { pct: number; n: number };
}
/** The r5 display block of the sealed Top20 as a context (B4): present only when the receipt existed at seal time. */
export function uxFromVm(vm: V345Top20ViewModel): UxContext {
  const r5: V352R5 | undefined = vm.r5;
  return {
    ...(r5?.oos ? { oos: { pct: r5.oos[0], n: r5.oos[1] } } : {}),
    ...(r5?.pot ? { potential: Object.fromEntries(Object.entries(r5.pot).map(([t, v]) => [t, { level: v[0], trend: v[1] } as UxPotential])) } : {}),
  };
}
/** An explicit override wins over the sealed block, name by name. */
const withSealed = (vm: V345Top20ViewModel, ux: UxContext): UxContext => {
  const real = uxFromVm(vm);
  return { ...ux, oos: ux.oos ?? real.oos, potential: { ...real.potential, ...ux.potential } };
};

const DASH = "—";
const NA = "來源未提供";   // fix round 1 (owner: no non-number): a missing figure prints a stated fact, not a dash
const QFACT: Record<string, string> = {
  OUTLIER_MOVE_GT_60PCT_NO_SPLIT: "價格查核隔離（單日漲跌逾 60% 且無拆股紀錄）", QUOTE_STALE: "最後報價逾 7 日", NOT_IN_PRICE_CACHE: "價格快取未收錄此代碼",
};
const quoteFact = (nq: string | undefined) => (nq && QFACT[nq]) ?? "價格來源（Yahoo）本輪未提供";
const DEEP_EVENTS = 5;
const BIG_CARDS = 5;
/** Lean nodes (no default spacing or wrap): twenty cards must pack into the five messages of one LINE reply. */
// U2: a text of 7 or more characters always wraps: a flex column never cuts a label with 「…」 (an explicit `extra` still wins)
const uiText = (text: string, size: string, color: string, extra: Record<string, unknown> = {}) => ({ type: "text", text: humanizeStatusText(text), size, color, ...(Array.from(text).length >= 7 ? { wrap: true } : {}), ...extra });
const uiBox = (contents: unknown[], extra: Record<string, unknown> = {}) => ({ type: "box", layout: "vertical", contents, ...extra });
const SHORT = [[1e12, "T"], [1e9, "B"], [1e6, "M"], [1e3, "K"]] as const;
const amt = (v: number, ccy: string) => {
  const a = Math.abs(v);
  let i = SHORT.findIndex(([d]) => a >= d);
  let n = i < 0 ? Math.round(a) : Number((a / SHORT[i]![0]).toPrecision(3));
  if (i > 0 && n >= 1000) { i -= 1; n = Number((a / SHORT[i]![0]).toPrecision(3)); }   // 999.6B reads 0.9996T, never 1000B
  return `${v < 0 ? "-" : ""}${ccy === "USD" ? "US$ " : `${ccy} `}${n}${i < 0 ? "" : SHORT[i]![1]}`;
};
const sgn = (v: number, digits = 1) => `${v >= 0 ? "+" : "-"}${Math.abs(v).toFixed(digits)}%`;
const sgnAuto = (v: number) => sgn(v, Math.abs(v) >= 100 ? 0 : 1);   // a 3-digit percentage prints without decimals so it fits a tile
const plain = (v: number) => `${v.toFixed(1)}%`;

/** Event tag: [solid fill, row tint]. Red = up (利多), green = down (利空), amber = dilution and orders (ATM, 訂單), grey = neutral. */
const TAG: Record<UxTag, [string, string]> = {
  利多: [TOKENS.up, TOKENS.upTint], 訂單: [TOKENS.alert, TOKENS.alertTint], 利空: [TOKENS.down, TOKENS.downTint], ATM: [TOKENS.alert, TOKENS.alertTint],
  併購: [T.accent, T.accentTint], Serenity: [T.accent, T.accentTint], 中性: [TOKENS.pillText, TOKENS.pill], "13F": [TOKENS.pillText, TOKENS.pill],
};
const tagPill = (tag: UxTag) => uiBox([uiText(tag, "xxs", T.onInk, { weight: "bold", align: "center" })],
  { backgroundColor: TAG[tag][0], cornerRadius: "xxl", paddingAll: "xs", width: tag === "Serenity" ? "52px" : "36px", height: "20px", flex: 0 });

/** The events the sealed deep block already holds (SEC filings, each with its date and form); the news classifier and the Serenity archive add more on top (phase B). */
export function eventsFromDeep(dc: V349Deep | undefined): UxEvent[] {
  const out: UxEvent[] = [];
  for (const [filed, sentence, amount, customer, p] of dc?.on ?? []) out.push({ date: filed, tag: "訂單", text: sentence, url: EDGAR + p,
    src: `SEC 8-K ${filed}${amount === null ? "" : `｜${amt(amount, "USD")}`}${customer === null ? "" : `｜${customerLabel(sentence, customer)} ${customer}`}` });
  for (const [filed, item, p] of dc?.k8 ?? []) out.push({ date: filed, tag: K8_ITEMS[item]!.tag, text: `8-K 項目 ${item}｜${K8_ITEMS[item]!.zh}`, url: EDGAR + p, src: `SEC 8-K ${filed}` });
  // the radar heat has no SEC link by design: it is a count and a date, not a document (the contract: every event has a date and a source; every SEC document has its link)
  if (dc?.hm) out.push({ date: dc.hm[0], tag: "中性", text: `新聞熱度：${dc.hm[1]} 則、${dc.hm[2]} 個來源${dc.hm[3] ? "（含 8-K）" : ""}`, src: "新聞雷達（只計數，不含標題）" });
  for (const [form, filed, p] of dc?.ma ?? []) out.push({ date: filed, tag: "併購", text: `${form} 申報（申報不等於交易成立）`, url: EDGAR + p, src: `SEC ${form} ${filed}` });
  if (dc?.atm?.p) { const [filed, p, atm, cap] = dc.atm.p; out.push({ date: filed, tag: "ATM", url: EDGAR + p, text: atm ? `424B5 含 ATM 增資計畫${cap === null ? "（規模未載明）" : `，規模 ${amt(cap, "USD")}`}` : "424B5 增發（非 ATM）", src: `SEC 424B5 ${filed}` }); }
  if (dc?.atm?.q) {
    const [filed, sentence, amount, via, p] = dc.atm.q;
    out.push({ date: filed, tag: "ATM", text: sentence ?? "10-Q 揭露 ATM 銷售", ...(p ? { url: EDGAR + p } : {}),
      src: `SEC 10-Q ${filed}｜已售${amount === null ? "金額未載明" : ` ${amt(amount, "USD")}`}（${via === "tag" ? "XBRL 標記" : "公司文件摘錄"}）` });
  }
  if (dc?.atm?.sh) {
    const [form, filed, p, cap] = dc.atm.sh;
    out.push({ date: filed, tag: "ATM", text: `${form} 貨架註冊（註冊上限不是已售金額）`, url: EDGAR + p,
      src: `SEC ${form} ${filed}｜${form === "S-3ASR" ? "自動貨架，未載明金額上限" : cap === null ? "封面未載明金額上限" : `封面上限 ${amt(cap, "USD")}`}` });
  }
  for (const [date, headline, p, reviewed] of dc?.ev ?? []) out.push({ date, tag: "中性", text: headline, ...(p ? { url: EDGAR + p } : {}), src: reviewed ? "公告（已審核）" : "公告（內容待查）" });
  if (dc?.f13) {
    const [period, action, pct, value] = dc.f13;
    out.push({ date: period, tag: "13F", text: `Situational Awareness LP 持倉${{ NEW: "新進", ADD: "加碼", TRIM: "減碼", EXIT: "清倉", UNCHANGED: "持平" }[action] ?? ""}（季末）`,
      src: `SEC 13F-HR ${period}｜${pct === null ? "變動未提供" : `變動 ${sgn(pct * 100)}`}｜${amt(value, "USD")}（非即時，含買權名目價值）` });
  }
  return out;
}
/** A row whose sealed marker says a filing exists but whose card is not joined: a tag-only chip, so the card never claims there is nothing (the date is unknown here). */
const BD_TAG: Record<string, UxTag> = { "13F": "13F", ATM: "ATM", MA: "併購", ORD: "訂單" };
export const eventsFromMarkers = (bd: readonly string[] | undefined, have: readonly UxEvent[]): UxEvent[] =>
  (bd ?? []).filter(b => BD_TAG[b] && !have.some(e => e.tag === BD_TAG[b])).map(b => ({ date: "", tag: BD_TAG[b]!, text: "有已封存的申報或揭露，詳見完整報告", src: "SEC 申報標記" }));
/** The newest event of every type first, the types in priority order (an older ATM or M&A filing is never pushed out by newer news, and a cap keeps the important types), then the rest by date up to the cap; shown newest first. */
export function pickEvents(events: readonly UxEvent[], max: number): UxEvent[] {
  // the same type, date and title is one event (two filings of one day): keep the newest accession link, so the slots carry distinct events
  // accession = the 18 digits of the second path part: its first 10 are the filer agent, so two accessions compare only when the agent matches, else the first seen stays; a merged row says how many
  const acc = (u?: string) => /\/(\d{10})(\d{8})\//.exec(u ?? "")?.slice(1, 3);
  const one = new Map<string, { e: UxEvent; n: number }>();
  for (const e of events) {
    const k = `${e.tag}|${e.date}|${e.text}`, o = one.get(k);
    if (!o) { one.set(k, { e, n: 1 }); continue; }
    const [a, b] = [acc(e.url), acc(o.e.url)];
    one.set(k, { e: a && b && a[0] === b[0] && a[1]! > b[1]! ? e : o.e, n: o.n + 1 });
  }
  const byDate = [...one.values()].map(({ e, n }) => n > 1 ? { ...e, src: `${e.src}｜同日 ${n} 件` } : e).sort((a, b) => b.date.localeCompare(a.date));
  const chosen = new Set<UxEvent>();
  for (const tag of PRIORITY) { const e = byDate.find(x => x.tag === tag); if (e && chosen.size < max) chosen.add(e); }
  for (const e of byDate) if (chosen.size < max) chosen.add(e);
  return byDate.filter(e => chosen.has(e));
}
/** The one chip of a Top20 card: dilution and bad news first, then deals and orders, then good news, then the rest; the newest of equals. */
const PRIORITY: UxTag[] = ["ATM", "利空", "併購", "訂單", "利多", "Serenity", "中性", "13F"];
export const topEvent = (events: readonly UxEvent[]): UxEvent | undefined =>
  [...events].sort((a, b) => PRIORITY.indexOf(a.tag) - PRIORITY.indexOf(b.tag) || b.date.localeCompare(a.date))[0];

type Mx = Partial<Record<MxKey | "gm", number | string>>;
interface Co {
  ticker: string; rank: number | null; zh: string | null; exchange?: string; q?: V345Quote; d1?: number;
  yoy: number | null; nim: number | null; gm: number | null; mx: Mx; unbound: boolean; potential?: UxPotential;
  /** v3.5.4: P/S percentile within the name's own two years (0-100), a fact; fy = the reported revenue YoY shown instead of a withheld estimate. */
  pp: number | null; fy: RevFact | null;
  /** v3.5.7: ppw = the weeks behind pp (N6), r2s = the price move since the first close when the history is under two years (N1), pg = 股價成長預估 12M (N3), pcNote = the date note of a prepayment ratio whose tag the filer stopped reporting (N5), why = the Chinese reason there is no revenue base (N4, N8). */
  ppw?: number; r2s: { v: number; days: number; first?: string } | null; pg: PxGrowth | null; pcNote: string | null; why: string;
  rev: { amt: string; g12: number | null; method: string; m12: number; ccy: string } | null; ord: { amt: string; note: string } | null;
  ev: UxEvent[]; hasOpt: boolean; asOf: string; tenK: string | null;
  /** Fields of the v3.5.1 company card the sections above do not show: market cap, net debt / EBITDA, FCF, original screening layer and the deep keys that are not events (ROE, 負債比 and 2Y revenue CAGR left the card by owner decision). */
  more: string; rest?: V349Deep; mxAsOf: string | null; estNote: string | null;
  /** fix round 1: the stated fact when there is no quote, and the source line of a non-SEC name's fundamentals. */
  qfact: string; nonSec: string | null; yoyNote: string | undefined;
  /** fix round 3: ph = the clamped growth a held name's price growth rests on; revHeld = the revenue estimate is withheld (not missing); baseClass = the reason is a missing-base one; potWhy = why there is no 成長潛力. */
  ph: PxHold | null; revHeld: boolean; baseClass: boolean; potWhy: string;
  /** v3.5.8 U4: the substitute numbers of the card, the peer-growth estimate (U9) and whether pp is the percentile of the price itself (U2). */
  u4: U4 | undefined; pe: PeerEst | null; pk: boolean;
}
const cellOf = (c: unknown): number | string | undefined => Array.isArray(c) ? c[0] as number : c as number | string | undefined;
const ORD_NOTE = ["", "RPO（剩餘履約義務）", "公司指引", "同層 RPO 推估", "非實際訂單：預收款／合約負債", "營收推估需求量，非已簽約訂單"];
const ORD_HOLD_NOTE = ["", "推估需求量（封頂，非已簽約）", "推估需求量（庫存增速高於營收，營收預估不外推，非已簽約）", "推估需求量（週期性記憶體，營收預估不外推，非已簽約）"];
/** v3.5.7 N4 and N8: the Chinese reason a name has no revenue base (the sealed reason code of the revenue or order estimate); an unknown code says the source is still to be added, never 「無預估」. */
const NO_BASE: Record<string, string> = {
  NO_REVENUE_BASE: "尚無營收來源", ANCHOR_STALE: "最新營收已逾期", NO_PERIODIC_REVENUE_SOURCE: "尚無定期營收來源", KR_DART_KEY_MISSING: "韓國財報來源待接入",
  JP_EDINET_KEY_MISSING: "日本財報來源待接入", TW_MONTHLY_HISTORY_INSUFFICIENT: "台灣月營收歷史不足", MONTHLY_HISTORY_INSUFFICIENT: "台灣月營收歷史不足",   // v3.5.8 U5: the sealed code has no TW_ prefix (ladder_inputs.NO_SOURCE), so the prefixed key never matched INPUT_ERROR: "營收資料讀取失敗", NO_COHORT: "同層無可比公司",
};
const noBaseZh = (reason: string | undefined) => (reason === undefined ? undefined : NO_BASE[reason]) ?? "營收來源待補";
const HOLD_ZH = "營收年增過高或屬週期性，不外推";
const DAYS = (a: string, b: string) => Math.round((Date.parse(b) - Date.parse(a)) / 86_400_000);
const REV_NOTE = ["", "財測", "共識", "趨勢", "歷史年增", "同層中位"];

/** One normalised input from a Top20 row, its joined company card (when given) and the phase B inputs. */
function coOf(row: V345Top20ViewModelRow | null, card: V345CompanyCardViewModel | undefined, ux: UxContext, asOf: string, events: number): Co {
  const ticker = (row?.ticker ?? card?.ticker)!;
  const q = card?.q ?? row?.q;
  const mx: Mx = {};
  const xs = card?.mx?.xs, ns0 = xs !== undefined;   // a non-SEC card: the Yahoo figures (local currency) live in xs and replace the SEC cells for this renderer only
  const xv = (k: typeof XS[number]) => xs?.[XS.indexOf(k)];
  for (const k of ["roic", "nde", "fcf", "fm", "pc", "r2", "gm"] as const) {
    const v = ns0 && k !== "r2" ? (k === "pc" ? "NON_SEC" : xv(k)) : cellOf(card?.mx?.[k]) ?? (k === "gm" ? undefined : row?.mx?.[k]);
    if (v !== undefined) mx[k] = v;
  }
  const lad = card?.estimate_ladders, est = row?.est;
  const rp = lad?.rev.lv != null ? lad.rev : null, op = lad?.ord.lv != null ? lad.ord : null;
  const pp = lad?.pp?.[0] ?? est?.pp ?? null;   // the card and its Top20 row seal the same figure
  const rev = rp ? { amt: amt(rp.m12!, rp.ccy!), g12: rp.g12 ?? null, method: rp.label ?? REV_NOTE[rp.lv!] ?? "", m12: rp.m12!, ccy: rp.ccy! }
    : est?.rev ? { amt: amt(est.rev[2], est.rev[1]), g12: est.rg ?? null, method: REV_NOTE[est.rev[0]] ?? "", m12: est.rev[2], ccy: est.rev[1] } : null;   // the row carries the ladder's own g12: the same figure as the company card
  const ord = op ? { amt: amt(op.m12!, op.ccy!), note: op.cap && op.lv === 5 ? ORD_HOLD_NOTE[{ CAP: 1, INV: 2, MEM: 3 }[op.hd ?? "CAP"]]! : ORD_NOTE[op.lv!] ?? "" }
    : est?.ord ? { amt: amt(est.ord[2], est.ord[1]), note: est.oc && est.ord[0] === 5 ? ORD_HOLD_NOTE[est.oc]! : ORD_NOTE[est.ord[0]] ?? "" } : null;
  const since = card?.mx?.r2s ?? row?.mx?.r2s;   // [value, last day, first day] on a card, [value, days] on a row
  const r2s = Array.isArray(since) ? since.length === 3 ? { v: since[0], days: DAYS(since[2], since[1]), first: since[2] } : { v: since[0] as number, days: since[1] as number } : null;
  const pcCell = card?.mx?.pc, others = Object.entries(card?.mx ?? {}).filter(([k, v]) => k !== "r2" && k !== "r2s" && k !== "pc" && Array.isArray(v)).map(([, v]) => (v as string[])[1]!).sort();
  const pcNote = Array.isArray(pcCell) && others.length && DAYS(pcCell[1], others[others.length - 1]!) > 100 ? `截至 ${pcCell[1].slice(0, 7)}，其後未申報` : null;
  const pt = lad?.pot ?? est?.pt;
  const fy = rp || est?.rev ? null : lad?.rev.fy ?? est?.fy ?? null;   // a shown estimate never carries a fact beside it
  const deepEvents = [...(ux.news?.[ticker] ?? []), ...eventsFromDeep(card?.dc)];
  const allEvents = [...deepEvents, ...(card?.dc ? [] : eventsFromMarkers(row?.bd, deepEvents))];
  const xc = (k: "yoy" | "nim") => { const v = xv(k); return typeof v === "number" ? v / 100 : null; };   // non-SEC names: Yahoo fundamentals-timeseries (S25 cache), percent
  const altYoy = xc("yoy"), altNim = xc("nim"), nsx = ns0 || altYoy !== null || altNim !== null, bound = card ? card.state === "SEC_10K_TWO_YEAR_BOUND" : true;
  const moreCcy = nsx ? lad?.rev.ccy ?? q?.c ?? "USD" : "USD";
  const rev$ = card?.annual_revenue_usd ?? row?.annual_revenue_usd ?? null, prior$ = card?.prior_annual_revenue_usd ?? row?.prior_annual_revenue_usd ?? null;
  const filed = card?.filed ?? row?.filed, end = card?.period_end ?? row?.period_end;
  return {
    ticker, rank: row?.rank ?? card?.rank ?? null, zh: (row?.name_zh ?? card?.name_zh)?.[0] ?? null, exchange: card?.exchange, q, d1: ux.d1?.[ticker],
    yoy: bound ? (card?.revenue_yoy ?? row?.revenue_yoy ?? null) : altYoy, nim: bound ? (card?.net_income_margin ?? row?.net_income_margin ?? null) : altNim, gm: typeof mx.gm === "number" ? mx.gm : null, mx, unbound: !bound && !nsx,
    qfact: quoteFact(card?.nq ?? row?.nq), nonSec: nsx ? `非 SEC 申報者：基本面來自 Yahoo fundamentals-timeseries，ROIC 以 21% 稅率近似${Array.isArray(card?.mx?.tb) ? `｜TTM＝FY${card.mx.tb[1].slice(0, 4)} 年度值` : ""}` : null,
    yoyNote: Array.isArray(card?.mx?.yb) ? `年度 YoY（FY${card.mx.yb[1].slice(0, 4)}）` : typeof xv("yoy") === "string" ? reasonZh(xv("yoy") as string) : altYoy !== null ? "最近一季對去年同季" : undefined,
    u4: card?.u4, pe: lad?.pe ?? null, pk: (lad?.pk ?? est?.pk) === 1,
    ph: lad?.ph ?? est?.ph ?? null, revHeld: (lad?.rev.reason ?? "").startsWith("不外推"), baseClass: lad?.rev.reason === undefined || lad.rev.reason in NO_BASE,
    potWhy: typeof xv("yoy") === "string" ? reasonZh(xv("yoy") as string) : (lad?.rev.reason ?? "") in NO_BASE ? noBaseZh(lad?.rev.reason) : "本檔無年增資料可排分位",
    potential: ux.potential?.[ticker] ?? (pt ? { level: pt[0], trend: pt[1], src: "pool" } as UxPotential : undefined), pp, fy, rev, ord,
    ppw: lad?.pp?.[1] ?? est?.pw, r2s, pg: lad?.pg ?? est?.pg ?? null, pcNote, why: noBaseZh(lad?.ord.reason ?? lad?.rev.reason), ev: pickEvents(allEvents, events), hasOpt: card?.has_option_card ?? row?.has_option_card ?? false, asOf,
    more: [`市值 ${q?.mc !== undefined ? `${amt(q.mc, "USD")}${q.ms === "Y" ? "（依 Yahoo 股數）" : ""}` : q ? "缺股數（有股價）" : quoteFact(card?.nq ?? row?.nq)}`, `淨負債／EBITDA ${fig(mx.nde, v => `${v.toFixed(2)} 倍`) ?? (typeof mx.nde === "string" ? reasonZh(mx.nde) : NA)}`,
      `自由現金流 ${fig(mx.fcf, v => amt(v, moreCcy)) ?? (typeof mx.fcf === "string" ? reasonZh(mx.fcf) : NA)}${typeof mx.fcf === "number" && card?.u4?.x ? `（原幣 ${card.u4.x[0]} 以 ${card.u4.x[2]} 匯率 ${card.u4.x[1]} 換算，${card.u4.x[3]}）` : ""}`, `原篩選層 ${card?.original_layer ?? row?.original_layer ?? "不在原篩選層"}`].join("｜"),
    mxAsOf: (() => { const c = Object.entries(card?.mx ?? {}).find(([k, v]) => k !== "r2" && k !== "r2s" && Array.isArray(v)); return c ? `財務比率：期末 ${(c[1] as string[])[1]}｜申報 ${(c[1] as string[])[2]}（SEC XBRL，近四季合計）` : null; })(),
    estNote: lad ? [`as of ${lad.as_of}`, rp ? `營收回測帶 ${rp.band!.pct === null ? "回測樣本不足" : `±${rp.band!.pct}%`}` : "",
      `覆蓋 營收 ${lad.cov.rev.join("/")}、訂單 ${lad.cov.ord.join("/")}`].filter(Boolean).join("｜") : null,
    rest: card?.dc && (card.dc.ly || card.dc.ca || card.dc.op || card.dc.atm?.ab)
      ? { ...(card.dc.ly ? { ly: card.dc.ly } : {}), ...(card.dc.ca ? { ca: card.dc.ca } : {}), ...(card.dc.op ? { op: card.dc.op } : {}), ...(card.dc.atm?.ab ? { atm: { ab: card.dc.atm.ab } } : {}) } : undefined,
    tenK: bound && filed && end ? `10-K 申報 ${filed}｜期末 ${end}${rev$ && prior$ ? `｜營收 ${amt(rev$, "USD")}（前一年 ${amt(prior$, "USD")}）` : ""}` : null,
  };
}

/** Section header: a 4px accent bar and the title, one spacing scale (lg above, sm inside). */
const title = (text: string, sub?: string) => [uiBox([uiBox([], { width: "4px", height: "14px", flex: 0, backgroundColor: T.accent, cornerRadius: "xs" }), uiText(text, "sm", T.ink, { weight: "bold", flex: 0 }),
  ...(sub ? [uiText(sub, "xxs", T.subtle, { gravity: "bottom", flex: 1 })] : [])], { layout: "horizontal", spacing: "sm", alignItems: "center", margin: "lg" })];
/** Decorative bar (the value is always printed as text too): a fill of `frac` (0-1, at least 3%) on a grey track. */
const bar = (frac: number, color: string, height = "6px") =>
  uiBox([uiBox([], { width: `${Math.max(3, Math.min(100, Math.round(frac * 100)))}%`, height, backgroundColor: color, cornerRadius: "md" })], { height, backgroundColor: T.border, cornerRadius: "md" });
/** Gauge under a ratio tile: 0-100 clamp of the value; a negative value is green (down token), a signed rise red, an unsigned ratio the accent. */
const gauge = (v: number, color: string) => bar(Math.min(Math.abs(v), 100) / 100, v < 0 ? T.down : color === T.ink ? T.accent : color, "4px");
/** A tile: grey label, bold figure (a longer figure steps down a size), optional gauge, optional tiny grey reason; a missing figure is 「—」 and its reason. */
const fits = (v: string | null, size: string) => v === null || size !== "xl" || v.length <= 6 ? size : v.length === 7 ? "lg" : "md";
const tile = (label: string, value: string | null, color: string, size: string, reason?: string, gv?: number | null) => uiBox([
  uiText(label, "xxs", T.subtle),
  value === null ? uiText(reason ?? NA, "xs", T.ink, { weight: "bold", wrap: true }) : uiText(value, fits(value, size), color, { weight: "bold" }),
  ...(value !== null && typeof gv === "number" ? [gauge(gv, color)] : []),
  ...(value !== null && reason ? [uiText(reason, "xxs", T.subtle, { wrap: true })] : []),
], { flex: 1, spacing: "xs", backgroundColor: T.soft, cornerRadius: "sm", paddingAll: "sm" });
const row3 = (tiles: unknown[]) => uiBox(tiles, { layout: "horizontal", spacing: "sm" });

const reasonOf = (v: number | string | undefined) => typeof v === "string" ? reasonZh(v) : undefined;
const fig = (v: number | string | undefined, f: (n: number) => string) => typeof v === "number" ? f(v) : null;
const pctOf = (v: number | null | undefined, f: (n: number) => string) => v === null || v === undefined ? null : f(v);
const colorOf = (s: string | null) => s === null ? T.subtle : signColor(s);
const TREND_FILL = { 加速: TOKENS.up, 持平: TOKENS.pillText, 減速: TOKENS.down, 單期: TOKENS.pillText } as const;
const MODEL = "模型估、非共識";

/** One labelled row: the label and its grey note on the left, the big bold figure on the right. */
const metric = (label: string, note: string, value: unknown[]) => uiBox([
  uiBox([uiText(label, "sm", T.ink, { weight: "bold" }), uiText(note, "xxs", T.subtle, { wrap: true })], { flex: 3, spacing: "xs" }),
  uiBox(value, { flex: 2, spacing: "xs", justifyContent: "center" }),
], { layout: "horizontal", spacing: "md" });
const big = (v: string | null, color: string, fact: string = NA) => v === null ? uiText(fact, "xs", T.ink, { weight: "bold", align: "end", wrap: true }) : uiText(v, v.length <= 6 ? "xl" : v.length <= 8 ? "lg" : "md", color, { weight: "bold", align: "end" });   // a long amount steps down so it is never cut

/** Revenue bars: the last twelve months (the 12M estimate divided by its own growth) against the 12M estimate, widths proportional to the larger one; both amounts are text. */
const revBars = (r: Co["rev"]): unknown[] => {
  if (!r || r.g12 === null || r.g12 <= -100) return [];
  const ttm = r.m12 / (1 + r.g12 / 100), top = Math.max(ttm, r.m12);
  const line = (label: string, v: number, color: string) => uiBox([uiText(label, "xxs", T.subtle, { flex: 2 }), uiBox([bar(v / top, color)], { flex: 5, justifyContent: "center" }), uiText(amt(v, r.ccy), "xxs", T.ink, { flex: 3, align: "end" })], { layout: "horizontal", spacing: "sm", alignItems: "center" });
  return [uiBox([line("近 12M", ttm, T.muted), line("12M 預估", r.m12, signColor(sgn(r.g12)))], { spacing: "xs" })];
};
/** Hero block of a big card: tinted rounded box (tint follows the sign), label above, large number, optional bars, one caption below. */
const hero = (label: string, value: string | null, caption: string, extra: unknown[] = [], ink?: string) => {
  const color = value === null ? T.subtle : ink ?? signColor(value), c = color === T.up ? TOKENS.upTint : color === T.down ? TOKENS.downTint : T.soft;
  return uiBox([uiText(label, "xs", T.ink, { weight: "bold" }), uiText(value ?? NA, value === null ? "md" : value.length > 8 ? "xl" : "xxl", color, { weight: "bold", wrap: true }), ...extra, uiText(caption, "xxs", T.subtle)],
    { spacing: "xs", backgroundColor: c, cornerRadius: "md", paddingAll: "md" });
};
/** One event chip: tag pill with the date right-aligned, the text, then the source (a filing links to its original). */
const evRow = (v: UxEvent, chars: number, link: boolean) => uiBox([
  // v3.5.7 N9: a marker without a date puts its text beside the pill (one row, no half-empty pill row above it)
  v.date ? uiBox([tagPill(v.tag), uiText(v.date, "xxs", T.subtle, { flex: 1, align: "end", gravity: "center" })], { layout: "horizontal", spacing: "md" })
    : uiBox([tagPill(v.tag), uiText(clampText(v.text, chars), "xs", T.ink, { flex: 1, wrap: true, gravity: "center" })], { layout: "horizontal", spacing: "md", alignItems: "center" }),
  ...(v.date ? [uiText(clampText(v.text, chars), "xs", T.ink, { maxLines: 2, wrap: true })] : []),
  uiText(`${v.src}${link && v.url ? "｜點開看原文" : ""}`, "xxs", T.subtle, { wrap: true, ...(link && v.url ? { action: { type: "uri", label: "SEC原文", uri: v.url } } : {}) }),
], { spacing: "xs", backgroundColor: TAG[v.tag][1], cornerRadius: "md", paddingAll: "sm" });
const potentialText = (p: UxPotential | undefined) => p ? `${p.level}・${p.trend}` : null;
const POOL_LABEL = "營收年增分位＋趨勢（非預測）";
/** v3.5.7 N1: the wording of the since-listing figure (a history under two years): annualised from one year on, the total return below it. */
const sinceNote = (s: { days: number }) => s.days >= 365 ? `自上市年化 ${(s.days / 365.25).toFixed(1)} 年` : s.days >= 60 ? `上市以來 ${Math.round(s.days / 30.44)} 月` : `上市以來 ${s.days} 日`;
const afterNote = (s: { days: number }) => s.days >= 365 ? `避開跳動後年化 ${(s.days / 365.25).toFixed(1)} 年` : s.days >= 60 ? `避開跳動後 ${Math.round(s.days / 30.44)} 月` : `避開跳動後 ${s.days} 日`;
const sinceLabel = (s: { days: number }) => s.days >= 365 ? "自上市年化報酬" : "上市以來報酬";
/** v3.5.7 N3: 股價成長預估 12M, percent only. */
const PG_METHOD = { A: "A：P/S 歷史分位", B: "B：營收增速×固定 P/S" } as const;
const pgBand = (g: PxGrowth) => g[2] === null ? "區間＝1 年波動 ±1σ（本檔無週收盤，只列基準值）" : `${g[4] === "V" ? "區間＝1 年波動 ±1σ" : "區間"} ${sgnAuto(g[2])} ~ ${sgnAuto(g[3]!)}`;
/** fix round 3: a held name says which growth the number rests on (label and number agree). */
const pgHold = (c: Co) => c.ph ? c.ph[0] === "CAP" ? `依封頂成長 ${sgnAuto(c.ph[1])} 推估` : `依${c.ph[0] === "INV" ? "庫存" : "週期"}成長 ${sgnAuto(c.ph[1])} 推估（營收預估本身不外推）` : null;
const pgNote = (c: Co) => c.pg ? `${c.pe && c.pg[0] === "B" ? (c.pe.sc === "S" ? "B：自身年增×固定 P/S" : "B：同業增速×固定 P/S") : PG_METHOD[c.pg[0]]}${pgHold(c) ? `｜${pgHold(c)}` : ""}${c.pe && c.pg[0] === "B" ? `｜${peerNote(c.pe)}` : ""}｜${pgBand(c.pg)}｜模型估、非目標價` : `${c.why}，無法推估｜非目標價`;
const pgValue = (c: Co) => c.pg ? sgnAuto(c.pg[1]) : null;

/** A big Top20 card (ranks 1-5): the header with the potential pill, 營收成長預估 as the big number (or the reported YoY as a fact when the estimate is withheld), 估值位置, 2Y 年化 actual, and an event row only when there is an event. */
function topBubble(c: Co): unknown {
  const g = c.rev?.g12 ?? null, yoy = pctOf(c.yoy, v => sgnAuto(v * 100));
  const revValue = g !== null ? sgnAuto(g) : c.rev ? c.rev.amt : null;   // no ladder, no growth rate: the sealed 12M amount is the figure, never 「無預估」
  const revNote = c.rev ? (g !== null ? `${c.rev.amt}｜${c.rev.method}` : `12M 預估金額｜增速未提供｜${c.rev.method}`) : yoy !== null ? `營收預估缺；改列年度營收 YoY ${yoy}（非預估）` : `營收預估缺（${c.why}）`;
  const r2 = fig(c.mx.r2, sgnAuto), since = r2 === null ? c.r2s : null;   // v3.5.7 N1: the 2Y figure is empty only because the history is short
  const ev = topEvent(c.ev);
  return {
    type: "bubble", size: "mega",
    header: uiBox([
      uiBox([chip(`#${c.rank}`), uiBox([uiText(c.ticker, "xl", T.headerText, { weight: "bold" }), ...(c.zh ? [uiText(c.zh, "xs", T.headerMuted)] : [])], { flex: 1, spacing: "xs" })], { layout: "horizontal", spacing: "md", alignItems: "center" }),
      ...(c.potential ? [uiBox([chip(`成長潛力 ${potentialText(c.potential)}`)], { layout: "horizontal" }), ...(c.potential.src === "pool" ? [uiText(POOL_LABEL, "xxs", T.headerSubtle)] : [])] : []),   // a name without any revenue YoY has no pill
    ], { ...headerStyle, paddingAll: "lg", spacing: "md" }),
    body: uiBox([
      // v3.5.4: a capped or cyclical revenue growth is shown as the reported fact, never as an estimate
      c.fy ? hero("營收年增（已實現，非預估）", sgnAuto(c.fy[0]), factYoyText(c.fy), [], colorOf(sgnAuto(c.fy[0])))
        : hero("營收成長預估（12M）", revValue ?? (c.revHeld ? HOLD_ZH : c.why), revNote, revBars(c.rev), g !== null ? colorOf(revValue) : T.ink),
      metric("股價成長預估 12M", pgNote(c), [big(pgValue(c), colorOf(pgValue(c)), c.why)]),
      ...(c.pp !== null ? [uiText(ppText(c.pp, c.ppw, c.pk), "xs", T.ink)] : []),
      since ? metric(`${sinceLabel(since)}（日收盤）`, `${sinceNote(since)}，非預估`, [big(sgnAuto(since.v), colorOf(sgnAuto(since.v)))])
        : metric("2Y 年化報酬（日收盤）", c.mx.r2 === undefined ? "本輪未提供" : typeof c.mx.r2 === "string" ? reasonZh(c.mx.r2) : "近兩年，非預估", [big(r2, colorOf(r2), typeof c.mx.r2 === "string" ? reasonZh(c.mx.r2) : c.qfact)]),
      ...(ev ? [evRow(ev, 30, false)] : []),
    ], { paddingAll: "lg", spacing: "lg", backgroundColor: T.paper }),
    footer: uiBox([detailsButton("完整報告", `Top20 公司 ${c.ticker}`), uiText("預估為模型估、非共識、非目標價｜報酬為日收盤｜非投資建議", "xxs", T.subtle, { align: "center" })], { paddingAll: "lg", spacing: "sm", backgroundColor: T.paper }),
  };
}

/** Ranks 6-20 in ONE bubble, one compact row each: rank badge, ticker over short name, right-aligned 營收成長預估, 2Y 年化, potential pill.
 * Tapping a row opens that company's deep card. Raw nodes keep it small. */
function listBubble(cos: Co[], first: number): unknown {
  const hasPot = cos.some(c => c.potential);   // without the r5 receipt the column is not drawn at all
  const val = (v: string | null, flex?: number) => ({ type: "text", text: v ?? NA, size: "xs", weight: "bold", color: v === null ? T.subtle : signColor(v), align: "end", ...(v === null ? { wrap: true } : {}), ...(flex ? { flex } : {}) });
  const head = (t: string, extra: Record<string, unknown> = {}) => ({ type: "text", text: t, size: "xxs", color: T.subtle, wrap: true, ...extra });
  const SLOT = "58px";
  // v3.5.7: the 股價成長預估 column (value over its method letter) and the 2Y column (value over the since-listing note when the history is short)
  const stack = (v: string | null, note: string | null, flex: number) => ({ type: "text", size: "xs", align: "end", ...(v === null || note ? { wrap: true } : {}), flex, contents: [{ type: "span", text: v ?? NA, weight: "bold", color: v === null ? T.subtle : signColor(v) }, ...(note ? [{ type: "span", text: `
${note}`, size: "xxs", color: T.subtle }] : [])] });
  const pill = (p: UxPotential | undefined) => p
    ? { type: "box", layout: "vertical", width: SLOT, flex: 0, backgroundColor: TREND_FILL[p.trend], cornerRadius: "xxl", paddingAll: "xs", contents: [{ type: "text", text: potentialText(p), size: "xxs", weight: "bold", color: T.onInk, align: "center" }] }
    : { type: "box", layout: "vertical", width: SLOT, flex: 0, contents: [] };
  // R47 P2-3: a withheld revenue estimate shows the reported YoY (the same fact as the Top20 card and the deep card) with a tiny note, never a bare dash
  const grow = (c: Co) => c.fy ? stack(sgnAuto(c.fy[0]), `${c.fy[1] === "T" ? "近12月" : c.fy[1] === "Y" ? "最近財年" : c.fy[1] === "X" ? "近四季對前財年" : c.fy[1] === "M" ? "最新單月" : c.fy[1] === "C" ? "累計" : "最近一季"}年增，不外推`, 2)
    : val(c.rev?.g12 == null ? null : sgnAuto(c.rev.g12), 2);   // F3: the list is the biggest bubble, so its decoration (mini bars, alternating tints) was cut before any information
  return {
    type: "bubble", size: "mega",
    header: uiBox([uiBox([chip(`#${first}–${first + cos.length - 1}`), uiText("其餘名單", "xs", T.headerMuted, { gravity: "center", flex: 1 })], { layout: "horizontal", spacing: "md" })], { ...headerStyle, paddingAll: "lg" }),
    body: uiBox([
      { type: "box", layout: "horizontal", spacing: "sm", contents: [{ type: "box", layout: "vertical", width: "22px", flex: 0, contents: [] }, head("公司", { flex: 3 }), head("營收成長預估", { flex: 2, align: "end" }), head("股價成長預估", { flex: 2, align: "end" }), head("2Y 年化", { flex: 2, align: "end" }), ...(hasPot ? [head("潛力", { width: SLOT, flex: 0, align: "center" })] : [])] },
      ...cos.map(c => ({ type: "box", layout: "horizontal", spacing: "sm", alignItems: "center", paddingAll: "xs", action: { type: "message", label: "完整報告", text: `Top20 公司 ${c.ticker}` }, contents: [
        { type: "box", layout: "vertical", width: "22px", height: "22px", flex: 0, justifyContent: "center", backgroundColor: T.accentTint, cornerRadius: "xxl", contents: [{ type: "text", text: String(c.rank), size: "xxs", weight: "bold", color: T.accent, align: "center" }] },
        { type: "text", size: "xs", color: T.ink, flex: 3, wrap: true, contents: [{ type: "span", text: `${c.ticker}
`, weight: "bold" }, { type: "span", text: clampText(c.zh ?? "（無名稱）", 6), size: "xxs", color: T.subtle }] },
        grow(c), stack(pgValue(c), c.pg ? c.pg[0] === "A" ? "A 分位" : c.ph ? "B 依封頂成長" : "B 固定P/S" : "無營收基礎", 2),
        fig(c.mx.r2, sgnAuto) === null && c.r2s ? stack(sgnAuto(c.r2s.v), sinceNote(c.r2s), 2) : val(fig(c.mx.r2, sgnAuto), 2), ...(hasPot ? [pill(c.potential)] : []),
      ] })),
      ...(cos.some(c => c.potential?.src === "pool") ? [uiText(`潛力＝${POOL_LABEL}`, "xxs", T.subtle, { wrap: true })] : []),
      uiText("股價成長預估為模型估、非目標價（A 或 B 為方法）；點任一列看該公司完整報告", "xxs", T.subtle, { align: "center", wrap: true }),
    ], { paddingAll: "md", spacing: "xs", backgroundColor: T.paper }),
  };
}

const MKT_ZH: Record<string, string> = { US: "美", TW: "台", JP: "日", KR: "韓", SE: "瑞", DE: "德", EU: "歐", CA: "加", UK: "英", HK: "港" };

/** Compact global Serenity Top20 summary lines for the cover card when sealed `vm.gt20` exists (denylist-clean). */
function globalTop20Lines(vm: V345Top20ViewModel): unknown[] {
  const g = vm.gt20;
  if (!g) return [];
  const mktsText = Object.entries(g.mkts).map(([k, n]) => `${MKT_ZH[k] ?? k}${n}`).join("／");
  const total = g.cov[0] > 0 ? `全球 ${g.cov[0].toLocaleString("en-US")} 檔掃描｜` : "";
  const nonUs = g.rows.filter(r => r[2] !== "US").slice(0, 6)
    .map(r => `#${r[0]} ${r[1]}（${MKT_ZH[r[2]] ?? r[2]}${r[3] === null ? "" : ` ${sgnAuto(r[3] * 100)}`}）`).join("、");
  return [
    uiText(`全球動態 Top20（Serenity 嚴格標準，${g.asof}）：${total}入選涵蓋 ${mktsText}。`, "xxs", T.ink, { wrap: true }),
    ...(nonUs ? [uiText(`非美入選：${nonUs}`, "xxs", T.subtle, { wrap: true })] : []),
  ];
}

/** The first bubble: the rule set's out-of-sample backtest annualised return (once for the whole list) and what the cards show. */
function headBubble(vm: V345Top20ViewModel, ux: UxContext): unknown {
  const o = ux.oos, v = o ? sgnAuto(o.pct) : null;
  return {
    type: "bubble", size: "mega",
    header: uiBox([
      uiBox([chip("Top20"), uiText(vm.gt20 ? "全球動態 Top20｜Serenity 嚴格標準" : "SEC 財報成長", "xs", T.headerMuted, { gravity: "center", flex: 1 })], { layout: "horizontal", spacing: "md" }),
      uiText(top20Title(vm.coverage.screened_symbol_count), "lg", T.headerText, { weight: "bold" }),
      uiText(dataTimeText(vm.generated_at), "xxs", T.headerSubtle, { wrap: true }),
    ], { ...headerStyle, spacing: "sm", paddingAll: "lg" }),
    body: uiBox([
      ...(o ? [
        uiBox([uiText(`規則組樣本外回測年化（${o.n} 期）`, "sm", T.ink, { weight: "bold" }), uiText("通過檢定的規則，通過組相對未通過組的 12M 超額報酬，樣本外平均；整份榜單只列這一次", "xxs", T.subtle, { wrap: true })], { spacing: "xs" }),
        uiBox([uiText(v!, "3xl", signColor(v!), { weight: "bold" })], { layout: "horizontal", spacing: "md", alignItems: "center" }),
      ] : [uiText("規則組回測進行中", "xs", T.subtle)]),   // no r5 receipt yet: one grey line, no number
      { type: "separator", color: T.border },
      ...globalTop20Lines(vm),
      uiText(`研究範圍：全市場動態觀察池，候選 ${vm.coverage.screened_symbol_count}；SEC 身分 ${vm.coverage.sec_listing_identity_count}；雙年度可驗證 ${vm.coverage.annual_two_period_sec_bound_count}；最新年度申報 ${vm.coverage.latest_annual_filed_at}；財報期末 ${vm.coverage.latest_annual_period_end}；${vm.gt20 ? "涵蓋全球與 SEC 公開申報，依當輪可驗證來源更新。" : "不代表整個美國股市。"}`, "xxs", T.subtle, { wrap: true }),
      uiText("前 5 名各一張大卡：營收成長預估、估值位置、2Y 年化報酬、成長潛力與一則重要事件。", "xs", T.ink, { wrap: true }),
      uiText("第 6 至 20 名在最後一張清單，點任一列看完整報告（1Y、6M、基本面、訂單、ATM、併購、新聞、13F 都在裡面）。向右滑。", "xs", T.subtle, { wrap: true }),
    ], { paddingAll: "lg", spacing: "lg", backgroundColor: T.paper }),
    footer: uiBox([detailsButton("文字版", "Top20 文字"), detailsButton("宏觀產業", "宏觀產業分析"), menuAction("回選單", "選單"), disclosureLine(["營收預估為模型估、非共識", "報酬為日收盤，非即時", "非投資建議"])],
      { paddingAll: "lg", spacing: "sm", backgroundColor: T.paper }),
  };
}

/** The Top20 as 7 bubbles: the cover, five big cards (ranks 1-5) and one list bubble (ranks 6-20): 5 per carousel, so 2 messages. */
export function buildTop20UxBubbles(vm: V345Top20ViewModel, ux: UxContext): unknown[] {
  const asOf = vm.coverage.sec_annual_retrieved_at;
  ux = withSealed(vm, ux);
  const cos = vm.rows.map(r => coOf(r, ux.cards?.[r.ticker], ux, asOf, DEEP_EVENTS));
  return [headBubble(vm, ux), ...cos.slice(0, BIG_CARDS).map(topBubble), ...(cos.length > BIG_CARDS ? [listBubble(cos.slice(BIG_CARDS), BIG_CARDS + 1)] : [])];
}
export function buildTop20UxMessages(vm: V345Top20ViewModel, ux: UxContext): LineOutboundMessage[] {
  return packCarousels(buildTop20UxBubbles(vm, ux), index => index === 0 ? `${top20Title(vm.coverage.screened_symbol_count)}｜日收盤｜非投資建議` : `SEC 財報成長 Top20 接續 ${index}｜日收盤｜非投資建議`, vm.generated_at);
}

/** The deep card ("完整報告"): returns, fundamentals, 12M estimates with 成長潛力, and up to five dated events with their sources. */
function deepBubble(c: Co): unknown {
  const px = c.q ? `${c.q.c === "USD" ? "$" : `${c.q.c} `}${c.q.p}` : null;
  const ret = (v: number | undefined) => v === undefined ? null : sgnAuto(v);
  const r2 = fig(c.mx.r2, sgnAuto);
  const yoy = pctOf(c.yoy, v => sgn(v * 100)), nim = pctOf(c.nim, v => plain(v * 100));
  const miss = c.unbound ? "缺兩期年度財報（SEC）" : undefined;
  const e = (label: string, value: string, sub: string, color: string = T.ink) => uiBox([
    uiBox([uiText(label, "xs", T.subtle, { flex: 3 }), uiText(value, "md", color, { flex: 2, align: "end", weight: "bold" })], { layout: "horizontal", spacing: "sm" }),
    uiText(sub, "xxs", T.subtle, { wrap: true }),
  ], { spacing: "xs" });
  // v3.5.8 U7: a window that holds the checked one-day jump is dropped; the return since the jump stands in for it, labelled
  const cleared = c.q?.on && c.r2s?.first ? sgnAuto(c.r2s.v) : null, clearedNote = (w: string) => `${w} 窗含單日跳動，改列查核後報酬（自 ${c.r2s?.first} 起，約 ${Math.max(1, Math.round((c.r2s?.days ?? 0) / 30.44))} 月）`, clearedLabel = `${Math.max(1, Math.round((c.r2s?.days ?? 0) / 30.44))} 月內查核後`;   // the months come from the sealed days, never from a fixed label
  const body: unknown[] = [
    ...(c.unbound ? [uiText(c.u4 ? "缺兩期年度財報（SEC）：下列欄位改列替代數字並註明方法；無替代者以原因文字標示，不代表零成長。" : "缺兩期年度財報（SEC）：下列欄位以原因文字標示，不代表零成長。", "xxs", T.caution, { weight: "bold", wrap: true })] : []),
    ...title("報酬"),
    row3([tile("6M", ret(c.q?.r6) ?? (c.q && c.q.r6 === undefined ? cleared : null), colorOf(ret(c.q?.r6) ?? (c.q && c.q.r6 === undefined ? cleared : null)), "xl", c.q ? c.q.r6 === undefined ? (cleared ? clearedNote("6M") : "此檔來源未提供 6M") : undefined : c.qfact),
      tile(c.q && c.q.r1 === undefined && cleared ? clearedLabel : "1Y", ret(c.q?.r1) ?? (c.q && c.q.r1 === undefined ? cleared : null), colorOf(ret(c.q?.r1) ?? (c.q && c.q.r1 === undefined ? cleared : null)), "xl", c.q ? c.q.r1 === undefined ? (cleared ? clearedNote("1Y") : "此檔來源未提供 1Y") : undefined : c.qfact),
      r2 === null && c.r2s ? tile(c.q?.on ? "查核後報酬" : sinceLabel(c.r2s), sgnAuto(c.r2s.v), colorOf(sgnAuto(c.r2s.v)), "xl", c.q?.on && c.r2s.first ? `自 ${c.r2s.first} 起，${afterNote(c.r2s)}（2Y 窗含單日跳動），非預估` : sinceNote(c.r2s)) : tile("2Y 年化", r2, colorOf(r2), "xl", reasonOf(c.mx.r2) ?? (c.q ? undefined : c.qfact))]),
    uiText(c.q ? `收盤 ${c.q.d}（日收盤，非即時）｜2Y 為年化報酬${c.q.on ? `｜${c.q.on}` : ""}` : c.qfact, "xxs", T.subtle, { wrap: true }),
    ...title(c.nonSec ? "Yahoo 財報（當地幣別）" : "基本面"),
    row3([tile("營收 YoY", yoy ?? (c.u4?.y ? sgn(c.u4.y[0]) : null), colorOf(yoy ?? (c.u4?.y ? sgn(c.u4.y[0]) : null)), "md", yoy === null && c.u4?.y ? yoyNote(c.u4.y) : yoy !== null ? c.yoyNote : c.yoyNote ?? miss),
      tile("淨利率", nim ?? (c.u4?.n ? plain(c.u4.n[0]) : null), T.ink, "md", nim === null && c.u4?.n ? marginNote("n", c.u4.n) : nim !== null ? undefined : miss ?? (c.nim === null ? (c.nonSec ? "Yahoo 無此科目" : "未取得相符 SEC 分子") : undefined), (c.nim ?? (c.u4?.n ? c.u4.n[0] / 100 : null)) === null ? null : (c.nim ?? c.u4!.n![0] / 100) * 100),
      tile("毛利率", pctOf(c.gm, plain) ?? (c.u4?.g ? plain(c.u4.g[0]) : null), T.ink, "md", c.gm === null && c.u4?.g ? marginNote("g", c.u4.g) : c.gm !== null ? undefined : miss ?? (c.gm === null ? (typeof c.mx.gm === "string" ? reasonZh(c.mx.gm) : "本輪封存未含此科目") : undefined), c.gm ?? c.u4?.g?.[0] ?? null)]),
    row3([tile("ROIC", fig(c.mx.roic, plain) ?? (c.u4?.r ? plain(c.u4.r[0]) : null), T.ink, "md", fig(c.mx.roic, plain) === null && c.u4?.r ? marginNote("r", c.u4.r) : reasonOf(c.mx.roic), typeof c.mx.roic === "number" ? c.mx.roic : c.u4?.r?.[0] ?? null),
      tile("FCF 率", fig(c.mx.fm, v => sgn(v)) ?? (c.u4?.f ? sgn(c.u4.f[0]) : null), colorOf(fig(c.mx.fm, v => sgn(v)) ?? (c.u4?.f ? sgn(c.u4.f[0]) : null)), "md", fig(c.mx.fm, v => sgn(v)) === null && c.u4?.f ? marginNote("f", c.u4.f) : reasonOf(c.mx.fm), typeof c.mx.fm === "number" ? c.mx.fm : c.u4?.f?.[0] ?? null),
      fig(c.mx.pc, plain) === null && c.u4?.d ? tile("預收款覆蓋（改列 DSO）", `${c.u4.d[0].toFixed(1)} 天`, T.ink, "md", dsoNote(c.u4.d))
        : tile("預收款覆蓋", fig(c.mx.pc, plain), T.ink, "md", c.pcNote ?? reasonOf(c.mx.pc))]),
    ...(c.mxAsOf || c.nonSec ? [uiText(c.nonSec ?? c.mxAsOf!, "xxs", T.subtle, { wrap: true })] : []),
    ...(c.tenK ? [uiText(c.tenK, "xxs", T.subtle, { wrap: true })] : []),
    ...title("預估（12M）", `${MODEL}，非實績；股價成長為模型估、非目標價`),
    ...(c.fy ? [e("營收年增（已實現，非預估）", sgnAuto(c.fy[0]), factYoyText(c.fy), signColor(sgn(c.fy[0])))] : []),
    ...(c.fy && !c.pe ? [] : c.rev?.g12 != null ? [e("營收成長預估", sgnAuto(c.rev.g12), `${c.rev.amt}｜${c.rev.method}`, signColor(sgn(c.rev.g12)))]
      : c.rev ? [e("營收成長預估", c.rev.amt, `12M 預估金額｜增速未提供｜${c.rev.method}`)]
      : c.pe ? [e(peerTitle(c.pe), sgnAuto(c.pe.g), `${peerNote(c.pe)}${c.pe.m12 ? `｜12M ${amt(c.pe.m12, c.pe.ccy!)}（以 ${c.pe.an} 起算的近四季營收為基準）` : ""}`, colorOf(sgnAuto(c.pe.g)))]
      : [e("營收成長預估", c.revHeld ? HOLD_ZH : c.why, c.revHeld ? "已實現年增見上方事實，估計不外推" : c.baseClass ? "來源：Yahoo fundamentals-timeseries 或 SEC，本輪不足 4 季" : "營收基礎本輪缺", T.ink)]),
    ...revBars(c.rev),
    e("股價成長預估 12M", pgValue(c) ?? c.why, pgNote(c), pgValue(c) === null ? T.ink : colorOf(pgValue(c))),
    c.pp !== null ? uiText(ppText(c.pp, c.ppw, c.pk), "xs", T.ink, { wrap: true }) : e("估值位置", "P/S 歷史不足", "需 26 週以上 P/S 歷史與 4 季營收；本檔不足或價格來源本輪未提供", T.ink),
    c.potential ? e("成長潛力", `${c.potential.level}｜${c.potential.trend}`, c.potential.src === "pool" ? POOL_LABEL : "r5 規則組分位＋營收趨勢（不含股價變動）", T.ink) : e("成長潛力", c.potWhy, "無營收年增資料，無法排分位", T.ink),
    c.ord ? e("訂單估", c.ord.amt, c.ord.note || "方法推估") : c.pe?.m12 ? e("訂單估", amt(c.pe.m12, c.pe.ccy!), `推估需求量（非已簽約），依${c.pe.sc === "S" ? "自身年增延續" : "同業增速"}推估｜以 ${c.pe.an} 起算的近四季營收為基準`) : e("訂單估", c.why, "同營收預估：無營收基礎，無法推估需求量", T.ink),
    ...(c.estNote ? [uiText(c.estNote, "xxs", T.subtle, { wrap: true })] : []),
    ...title("其他資料", "市值、淨負債、現金流、篩選層、期權與公司行動"),
    uiText(c.more, "xxs", T.subtle, { wrap: true }),
    ...(c.rest ? deepLines(c.rest, true).slice(2) : []),
    ...title("重要事件", `最多 ${DEEP_EVENTS} 筆，每類先取最新；附日期與來源`),
    ...(c.ev.length ? c.ev.map(v => evRow(v, 36, true))
      : [uiText("近期無已確認事件（來源：SEC 申報，非即時新聞）", "xs", T.subtle, { wrap: true })]),
  ];
  const d1 = c.d1 === undefined ? [] : [chip(sgn(c.d1), T.paper, signColor(sgn(c.d1)))];
  return {
    type: "bubble", size: "mega",
    header: uiBox([
      uiBox([chip(c.rank !== null ? `#${c.rank}` : "未入 Top20"), uiText(c.exchange ?? "SEC 公司分析", "xs", T.headerMuted, { gravity: "center", flex: 1 })], { layout: "horizontal", spacing: "md" }),
      uiBox([
        uiBox([uiText(c.ticker, "xxl", T.headerText, { weight: "bold" }), ...(c.zh ? [uiText(c.zh, "md", T.headerMuted)] : [])], { flex: 3, spacing: "xs" }),
        uiBox([uiText(px ?? "報價未提供", px === null ? "sm" : "xl", T.headerText, { weight: "bold", align: "end", wrap: true }), uiText(c.q ? c.q.d : c.qfact, "xxs", T.headerSubtle, { align: "end", wrap: true }), ...d1.map(x => uiBox([x], { layout: "horizontal", justifyContent: "flex-end" }))], { flex: 2, spacing: "xs" }),
      ], { layout: "horizontal", spacing: "md" }),
    ], { ...headerStyle, spacing: "md" }),
    body: uiBox(body, { paddingAll: "lg", spacing: "md", backgroundColor: T.paper }),
    footer: uiBox([
      uiBox([...(c.hasOpt ? [detailsButton("期權", `${c.ticker} 期權`)] : []), detailsButton("Top20", "Top20")], { layout: "horizontal", spacing: "sm" }),
      disclosureLine([`資料基準 ${c.asOf}`, "公開研究，非投資建議"]),
    ], { paddingAll: "lg", spacing: "sm", backgroundColor: T.paper }),
  };
}
/** One company deep card. With the sealed Top20 row of the same name it is built by the same `coOf` as the Top20 card, so both show the same 12M estimates. */
export function buildCompanyUxMessages(card: V345CompanyCardViewModel, generatedAt: string, asOf: string, ux: UxContext, hasOptionCard?: boolean, row?: V345Top20ViewModelRow): LineOutboundMessage[] {
  const co = coOf(row ?? null, card, ux, asOf, DEEP_EVENTS);
  if (hasOptionCard !== undefined) co.hasOpt = hasOptionCard;
  return packCarousels([deepBubble(co)], () => `SEC 公司分析 ${card.ticker}｜日收盤｜非投資建議`, generatedAt);
}

/** The usage text of 「公司」: plain Chinese (the flag-OFF text prints a machine code). */
export const V352_COMPANY_USAGE_TEXT = "個股深度分析：輸入「Top20 公司 NVDA」，或直接輸入股票代碼（例如 NVDA、2330.TW）。本輪全球動態觀察池候選之外的代碼不會被補造財務；報價為日收盤，非即時；非投資建議。";
/** The reply to a free-text question: plain Chinese, no machine code. */
export const V352_FREE_FORM_REPLY = "目前不提供自由問答。你可以輸入「Top20」看全球動態成長榜，「Top20 公司 NVDA」或直接輸入股票代碼（例如 NVDA、2330.TW）看公司分析，「宏觀產業分析」看產業，或輸入「選單」看全部功能。報價為日收盤，非即時；非投資建議。";
