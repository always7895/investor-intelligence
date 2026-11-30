/**
 * v3.5.2 UX (flag V352_UX=1, default OFF): the redesigned Top20 and company cards. Flag OFF = the v3.5.1 builders, byte for byte.
 * Owner 2026-11-30 (PLAN-V38-FINAL field definitions, phase A2):
 *  - Top20 = a cover (once: 規則組樣本外回測年化), five big cards (ranks 1-5) and ONE list bubble (ranks 6-20, rows tappable). A big card shows: 成長潛力 pill in the header,
 *    模型試算報酬（12M） with its 熊／牛 band (歷史倍數試算，非目標價), 營收成長預估（12M）, 2Y 年化報酬, and an event row only when an event exists. No 1Y on the Top20.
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
import type { V345CompanyCardViewModel, V345Quote, V345Top20ViewModel, V345Top20ViewModelRow, V352R5 } from "./v345-view-models";
import { customerLabel, deepLines, K8_ITEMS, type V349Deep } from "./v349-deep";
import { reasonZh, type MxKey } from "./v351-metrics";

export type UxTag = "利多" | "利空" | "中性" | "ATM" | "併購" | "訂單" | "13F" | "Serenity";
export interface UxEvent { date: string; tag: UxTag; text: string; src: string; url?: string }
const EDGAR = "https://www.sec.gov/Archives/edgar/data/";
export interface UxPotential { level: "高" | "中" | "低"; trend: "加速" | "持平" | "減速" }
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
  px: { base: number; low: number | null; high: number | null; method: string; band: number | null } | null;
  rev: { amt: string; g12: number | null; method: string; m12: number; ccy: string } | null; ord: { amt: string; note: string } | null;
  ev: UxEvent[]; hasOpt: boolean; asOf: string; tenK: string | null;
  /** Fields of the v3.5.1 company card the sections above do not show: market cap, net debt / EBITDA, FCF, original screening layer and the deep keys that are not events (ROE, 負債比 and 2Y revenue CAGR left the card by owner decision). */
  more: string; rest?: V349Deep; mxAsOf: string | null; estNote: string | null;
}
const cellOf = (c: unknown): number | string | undefined => Array.isArray(c) ? c[0] as number : c as number | string | undefined;
const ORD_NOTE = ["", "RPO（剩餘履約義務）", "公司指引", "同層 RPO 推估", "非實際訂單：預收款／合約負債", "營收推估需求量，非已簽約訂單"];
const REV_NOTE = ["", "財測", "共識", "趨勢", "歷史年增", "同層中位"];

/** One normalised input from a Top20 row, its joined company card (when given) and the phase B inputs. */
function coOf(row: V345Top20ViewModelRow | null, card: V345CompanyCardViewModel | undefined, ux: UxContext, asOf: string, events: number): Co {
  const ticker = (row?.ticker ?? card?.ticker)!;
  const q = card?.q ?? row?.q;
  const mx: Mx = {};
  for (const k of ["roic", "nde", "fcf", "fm", "pc", "r2", "gm"] as const) { const v = cellOf(card?.mx?.[k]) ?? (k === "gm" ? undefined : row?.mx?.[k]); if (v !== undefined) mx[k] = v; }
  const lad = card?.estimate_ladders, est = row?.est;
  const rp = lad?.rev.lv != null ? lad.rev : null, op = lad?.ord.lv != null ? lad.ord : null;
  const method = (v: string | null | undefined) => v === "QUOTED" ? "P/S 中位法" : "固定倍數法";
  const px = lad?.px.v ? { base: lad.px.h12![1], low: lad.px.h12![0], high: lad.px.h12![2], method: method(lad.px.v), band: lad.px.band?.pct ?? null }
    : est?.px ? { base: est.px[1], low: est.ph?.[0] ?? null, high: est.ph?.[1] ?? null, method: method(est.px[0]), band: est.pb ?? null } : null;   // the sealed row carries the same band as the card (v3.5.3); an older seal has none
  const rev = rp ? { amt: amt(rp.m12!, rp.ccy!), g12: rp.g12 ?? null, method: rp.label ?? REV_NOTE[rp.lv!] ?? "", m12: rp.m12!, ccy: rp.ccy! }
    : est?.rev ? { amt: amt(est.rev[2], est.rev[1]), g12: est.rg ?? null, method: REV_NOTE[est.rev[0]] ?? "", m12: est.rev[2], ccy: est.rev[1] } : null;   // the row carries the ladder's own g12: the same figure as the company card
  const ord = op ? { amt: amt(op.m12!, op.ccy!), note: ORD_NOTE[op.lv!] ?? "" } : est?.ord ? { amt: amt(est.ord[2], est.ord[1]), note: ORD_NOTE[est.ord[0]] ?? "" } : null;
  const deepEvents = [...(ux.news?.[ticker] ?? []), ...eventsFromDeep(card?.dc)];
  const allEvents = [...deepEvents, ...(card?.dc ? [] : eventsFromMarkers(row?.bd, deepEvents))];
  const bound = card ? card.state === "SEC_10K_TWO_YEAR_BOUND" : true;
  const rev$ = card?.annual_revenue_usd ?? row?.annual_revenue_usd ?? null, prior$ = card?.prior_annual_revenue_usd ?? row?.prior_annual_revenue_usd ?? null;
  const filed = card?.filed ?? row?.filed, end = card?.period_end ?? row?.period_end;
  return {
    ticker, rank: row?.rank ?? card?.rank ?? null, zh: (row?.name_zh ?? card?.name_zh)?.[0] ?? null, exchange: card?.exchange, q, d1: ux.d1?.[ticker],
    yoy: bound ? (card?.revenue_yoy ?? row?.revenue_yoy ?? null) : null, nim: bound ? (card?.net_income_margin ?? row?.net_income_margin ?? null) : null, gm: typeof mx.gm === "number" ? mx.gm : null, mx, unbound: !bound,
    potential: ux.potential?.[ticker], px, rev, ord, ev: pickEvents(allEvents, events), hasOpt: card?.has_option_card ?? row?.has_option_card ?? false, asOf,
    more: [`市值 ${q?.mc === undefined ? DASH : amt(q.mc, "USD")}`, `淨負債／EBITDA ${fig(mx.nde, v => `${v.toFixed(2)} 倍`) ?? DASH}`,
      `自由現金流 ${fig(mx.fcf, v => amt(v, "USD")) ?? DASH}`, `原篩選層 ${card?.original_layer ?? row?.original_layer ?? DASH}`].join("｜"),
    mxAsOf: (() => { const c = Object.entries(card?.mx ?? {}).find(([k, v]) => k !== "r2" && Array.isArray(v)); return c ? `財務比率：期末 ${(c[1] as string[])[1]}｜申報 ${(c[1] as string[])[2]}（SEC XBRL，近四季合計）` : null; })(),
    estNote: lad ? [`as of ${lad.as_of}`, rp ? `營收回測帶 ${rp.band!.pct === null ? "未定" : `±${rp.band!.pct}%`}` : "", lad.px.v ? `模型試算回測帶 ${lad.px.band!.pct === null ? "未定" : `±${lad.px.band!.pct}%`}` : "",
      `覆蓋 營收 ${lad.cov.rev.join("/")}、訂單 ${lad.cov.ord.join("/")}、股價 ${lad.cov.px.join("/")}`].filter(Boolean).join("｜") : null,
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
  uiText(value ?? DASH, fits(value, size), value === null ? T.subtle : color, { weight: "bold" }),
  ...(value !== null && typeof gv === "number" ? [gauge(gv, color)] : []),
  ...(value === null || reason ? [uiText(reason ?? "未提供", "xxs", T.subtle, { wrap: true })] : []),
], { flex: 1, spacing: "xs", backgroundColor: T.soft, cornerRadius: "sm", paddingAll: "sm" });
const row3 = (tiles: unknown[]) => uiBox(tiles, { layout: "horizontal", spacing: "sm" });

const reasonOf = (v: number | string | undefined) => typeof v === "string" ? reasonZh(v) : undefined;
const fig = (v: number | string | undefined, f: (n: number) => string) => typeof v === "number" ? f(v) : null;
const pctOf = (v: number | null | undefined, f: (n: number) => string) => v === null || v === undefined ? null : f(v);
const colorOf = (s: string | null) => s === null ? T.subtle : signColor(s);
const TREND_FILL = { 加速: TOKENS.up, 持平: TOKENS.pillText, 減速: TOKENS.down } as const;
const MODEL = "模型估、非共識";

/** One labelled row: the label and its grey note on the left, the big bold figure on the right. */
const metric = (label: string, note: string, value: unknown[]) => uiBox([
  uiBox([uiText(label, "sm", T.ink, { weight: "bold" }), uiText(note, "xxs", T.subtle, { wrap: true })], { flex: 3, spacing: "xs" }),
  uiBox(value, { flex: 2, spacing: "xs", justifyContent: "center" }),
], { layout: "horizontal", spacing: "md" });
const big = (v: string | null, color: string) => uiText(v ?? DASH, v === null || v.length <= 6 ? "xl" : v.length <= 8 ? "lg" : "md", v === null ? T.subtle : color, { weight: "bold", align: "end" });   // a long amount steps down so it is never cut

/** U1: the 12M model return is shown only when its backtest band exists and is at most this many percentage points wide each way; a wider band means the model's own error is larger than the figure, so it is withheld. */
export const PX_BAND_MAX = 100;
type Px = NonNullable<Co["px"]>;
export const pxShown = (px: Co["px"]): px is Px => px !== null && px.band !== null && px.band >= 0 && px.band <= PX_BAND_MAX;
/** The one grey line that replaces a withheld model return (one helper for the Top20 card, the list and the deep card). */
const pxWhy = (px: Co["px"], deep: boolean) => px === null || px.band === null || px.band < 0 ? "無回測區間，不試算" : deep ? `回測誤差 ±${px.band}%，不試算` : "試算報酬：回測誤差過大，不試算";
/** "熊 x% ／ 牛 y%｜歷史倍數試算，非目標價": the band under the model figure. */
const bandLine = (px: Px, method?: boolean) => `${px.low !== null ? `熊 ${sgnAuto(px.low)} ／ 牛 ${sgnAuto(px.high!)}` : "區間未提供"}｜歷史倍數試算，非目標價${method ? `｜${px.method}` : ""}`;
/** Range bar of a shown model return: grey track from 熊 to 牛 with a marker at the base, the two end values in tiny grey text under it; the text line keeps all three numbers. */
const rangeBar = (px: Px): unknown[] => px.low === null || px.high === null ? [] : [uiBox([
  uiBox([], { flex: Math.max(1, Math.round((px.base - px.low) * 10)), height: "6px", backgroundColor: T.frame, cornerRadius: "md" }),
  uiBox([], { flex: 0, width: "4px", height: "12px", backgroundColor: T.ink, cornerRadius: "xs" }),
  uiBox([], { flex: Math.max(1, Math.round((px.high - px.base) * 10)), height: "6px", backgroundColor: T.border, cornerRadius: "md" }),
], { layout: "horizontal", alignItems: "center" }),
  uiBox([uiText(`熊 ${sgnAuto(px.low)}`, "xxs", T.subtle, { flex: 1 }), uiText(`牛 ${sgnAuto(px.high)}`, "xxs", T.subtle, { flex: 1, align: "end" })], { layout: "horizontal" })];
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
  return uiBox([uiText(label, "xs", T.ink, { weight: "bold" }), uiText(value ?? DASH, value !== null && value.length > 8 ? "xl" : "xxl", color, { weight: "bold" }), ...extra, uiText(caption, "xxs", T.subtle)],
    { spacing: "xs", backgroundColor: c, cornerRadius: "md", paddingAll: "md" });
};
/** One event chip: tag pill with the date right-aligned, the text, then the source (a filing links to its original). */
const evRow = (v: UxEvent, chars: number, link: boolean) => uiBox([
  uiBox([tagPill(v.tag), ...(v.date ? [uiText(v.date, "xxs", T.subtle, { flex: 1, align: "end", gravity: "center" })] : [])], { layout: "horizontal", spacing: "md" }),
  uiText(clampText(v.text, chars), "xs", T.ink, { maxLines: 2, wrap: true }),
  uiText(`${v.src}${link && v.url ? "｜點開看原文" : ""}`, "xxs", T.subtle, { wrap: true, ...(link && v.url ? { action: { type: "uri", label: "SEC原文", uri: v.url } } : {}) }),
], { spacing: "xs", backgroundColor: TAG[v.tag][1], cornerRadius: "md", paddingAll: "sm" });
const potentialText = (p: UxPotential | undefined) => p ? `${p.level}・${p.trend}` : null;

/** A big Top20 card (ranks 1-5): the header with the potential pill, 模型試算報酬 as the big number, 營收成長預估, 2Y 年化 actual, and an event row only when there is an event. */
function topBubble(c: Co): unknown {
  const g = c.rev?.g12 ?? null, yoy = pctOf(c.yoy, v => sgnAuto(v * 100));
  const revValue = g !== null ? sgnAuto(g) : c.rev ? c.rev.amt : null;   // no ladder, no growth rate: the sealed 12M amount is the figure, never 「無預估」
  const revNote = c.rev ? (g !== null ? `${c.rev.amt}｜${c.rev.method}` : `12M 預估金額｜增速未提供｜${c.rev.method}`) : yoy !== null ? `無預估；改列年度營收 YoY ${yoy}（非預估）` : "無預估";
  const r2 = fig(c.mx.r2, sgnAuto);
  const ev = topEvent(c.ev), px = pxShown(c.px) ? c.px : null;
  const rev = metric("營收成長預估（12M）", revNote, [big(revValue, g !== null ? colorOf(revValue) : T.ink)]);
  return {
    type: "bubble", size: "mega",
    header: uiBox([
      uiBox([chip(`#${c.rank}`), uiBox([uiText(c.ticker, "xl", T.headerText, { weight: "bold" }), ...(c.zh ? [uiText(c.zh, "xs", T.headerMuted)] : [])], { flex: 1, spacing: "xs" })], { layout: "horizontal", spacing: "md", alignItems: "center" }),
      ...(c.potential ? [uiBox([chip(`成長潛力 ${potentialText(c.potential)}`)], { layout: "horizontal" })] : []),   // no r5 receipt yet: no pill
    ], { ...headerStyle, paddingAll: "lg", spacing: "md" }),
    body: uiBox([
      // U1: a withheld model return hands the hero slot to the revenue growth estimate, with one grey line saying why
      ...(px ? [hero("模型試算報酬（12M）", sgnAuto(px.base), bandLine(px), rangeBar(px)), rev, ...revBars(c.rev)]
        : [hero("營收成長預估（12M）", revValue, revNote, revBars(c.rev), g !== null ? colorOf(revValue) : T.ink), uiText(pxWhy(c.px, false), "xxs", T.subtle)]),
      metric("2Y 年化報酬（日收盤）", c.mx.r2 === undefined ? "本輪未提供" : typeof c.mx.r2 === "string" ? reasonZh(c.mx.r2) : "近兩年，非預估", [big(r2, colorOf(r2))]),
      ...(ev ? [evRow(ev, 30, false)] : []),
    ], { paddingAll: "lg", spacing: "lg", backgroundColor: T.paper }),
    footer: uiBox([detailsButton("完整報告", `Top20 公司 ${c.ticker}`), uiText("模型試算非目標價、非共識｜報酬為日收盤｜非投資建議", "xxs", T.subtle, { align: "center" })], { paddingAll: "lg", spacing: "sm", backgroundColor: T.paper }),
  };
}

/** Ranks 6-20 in ONE bubble, one compact row each: rank badge, ticker over short name, right-aligned 營收成長預估, 模型試算報酬 12M (only when some row shows one), 2Y 年化, potential pill.
 * Tapping a row opens that company's deep card. Raw nodes keep it small. */
function listBubble(cos: Co[], first: number): unknown {
  const hasPot = cos.some(c => c.potential);   // without the r5 receipt the column is not drawn at all
  const hasPx = cos.some(c => pxShown(c.px));   // U1: when every row withholds the model return, the column is not drawn either
  const val = (v: string | null, flex?: number) => ({ type: "text", text: v ?? DASH, size: "xs", weight: "bold", color: v === null ? T.subtle : signColor(v), align: "end", ...(flex ? { flex } : {}) });
  const head = (t: string, extra: Record<string, unknown> = {}) => ({ type: "text", text: t, size: "xxs", color: T.subtle, wrap: true, ...extra });
  const SLOT = "58px";
  const pill = (p: UxPotential | undefined) => p
    ? { type: "box", layout: "vertical", width: SLOT, flex: 0, backgroundColor: TREND_FILL[p.trend], cornerRadius: "xxl", paddingAll: "xs", contents: [{ type: "text", text: potentialText(p), size: "xxs", weight: "bold", color: T.onInk, align: "center" }] }
    : { type: "box", layout: "vertical", width: SLOT, flex: 0, contents: [] };
  const grow = (c: Co) => val(c.rev?.g12 == null ? null : sgnAuto(c.rev.g12), 2);   // F3: the list is the biggest bubble, so its decoration (mini bars, alternating tints) was cut before any information
  return {
    type: "bubble", size: "mega",
    header: uiBox([uiBox([chip(`#${first}–${first + cos.length - 1}`), uiText("其餘名單", "xs", T.headerMuted, { gravity: "center", flex: 1 })], { layout: "horizontal", spacing: "md" })], { ...headerStyle, paddingAll: "lg" }),
    body: uiBox([
      { type: "box", layout: "horizontal", spacing: "sm", contents: [{ type: "box", layout: "vertical", width: "22px", flex: 0, contents: [] }, head("公司", { flex: 3 }), head("營收成長預估", { flex: 2, align: "end" }), ...(hasPx ? [head("試算 12M", { flex: 2, align: "end" })] : []), head("2Y 年化", { flex: 2, align: "end" }), ...(hasPot ? [head("潛力", { width: SLOT, flex: 0, align: "center" })] : [])] },
      ...cos.map(c => ({ type: "box", layout: "horizontal", spacing: "sm", alignItems: "center", paddingAll: "xs", action: { type: "message", label: "完整報告", text: `Top20 公司 ${c.ticker}` }, contents: [
        { type: "box", layout: "vertical", width: "22px", height: "22px", flex: 0, justifyContent: "center", backgroundColor: T.accentTint, cornerRadius: "xxl", contents: [{ type: "text", text: String(c.rank), size: "xxs", weight: "bold", color: T.accent, align: "center" }] },
        { type: "text", size: "xs", color: T.ink, flex: 3, wrap: true, contents: [{ type: "span", text: `${c.ticker}
`, weight: "bold" }, { type: "span", text: clampText(c.zh ?? DASH, 6), size: "xxs", color: T.subtle }] },
        grow(c), ...(hasPx ? [pxShown(c.px) ? val(sgnAuto(c.px.base), 2) : { ...val(null, 2), text: "不試算", size: "xxs", weight: "regular" }] : []), val(fig(c.mx.r2, sgnAuto), 2), ...(hasPot ? [pill(c.potential)] : []),
      ] })),
      uiText("點任一列看該公司完整報告", "xxs", T.subtle, { align: "center" }),
    ], { paddingAll: "md", spacing: "xs", backgroundColor: T.paper }),
  };
}

/** The first bubble: the rule set's out-of-sample backtest annualised return (once for the whole list) and what the cards show. */
function headBubble(vm: V345Top20ViewModel, ux: UxContext): unknown {
  const o = ux.oos, v = o ? sgnAuto(o.pct) : null;
  return {
    type: "bubble", size: "mega",
    header: uiBox([
      uiBox([chip("Top20"), uiText("SEC 財報成長", "xs", T.headerMuted, { gravity: "center", flex: 1 })], { layout: "horizontal", spacing: "md" }),
      uiText(dataTimeText(vm.generated_at), "xxs", T.headerSubtle, { wrap: true }),
    ], { ...headerStyle, spacing: "sm", paddingAll: "lg" }),
    body: uiBox([
      ...(o ? [
        uiBox([uiText(`規則組樣本外回測年化（${o.n} 期）`, "sm", T.ink, { weight: "bold" }), uiText("通過檢定的規則，通過組相對未通過組的 12M 超額報酬，樣本外平均；整份榜單只列這一次", "xxs", T.subtle, { wrap: true })], { spacing: "xs" }),
        uiBox([uiText(v!, "3xl", signColor(v!), { weight: "bold" })], { layout: "horizontal", spacing: "md", alignItems: "center" }),
      ] : [uiText("規則組回測進行中", "xs", T.subtle)]),   // no r5 receipt yet: one grey line, no number
      { type: "separator", color: T.border },
      uiText(`研究範圍：原 B8.2 ${vm.coverage.frozen_industry_layer_count} 產業層，候選 ${vm.coverage.screened_symbol_count}；SEC 身分 ${vm.coverage.sec_listing_identity_count}；雙年度可驗證 ${vm.coverage.annual_two_period_sec_bound_count}；最新年度申報 ${vm.coverage.latest_annual_filed_at}；財報期末 ${vm.coverage.latest_annual_period_end}；不代表整個美國股市。`, "xxs", T.subtle, { wrap: true }),
      uiText("前 5 名各一張大卡：模型試算報酬、營收成長預估、2Y 年化報酬、成長潛力與一則重要事件。", "xs", T.ink, { wrap: true }),
      uiText("第 6 至 20 名在最後一張清單，點任一列看完整報告（1Y、6M、基本面、訂單、ATM、併購、新聞、13F 都在裡面）。向右滑。", "xs", T.subtle, { wrap: true }),
    ], { paddingAll: "lg", spacing: "lg", backgroundColor: T.paper }),
    footer: uiBox([detailsButton("文字版", "Top20 文字"), detailsButton("宏觀產業", "宏觀產業分析"), menuAction("回選單", "選單"), disclosureLine(["模型試算非目標價、非共識", "報酬為日收盤，非即時", "非投資建議"])],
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
  return packCarousels(buildTop20UxBubbles(vm, ux), index => index === 0 ? "SEC 財報成長 Top20｜日收盤｜非投資建議" : `SEC 財報成長 Top20 接續 ${index}｜日收盤｜非投資建議`, vm.generated_at);
}

/** The deep card ("完整報告"): returns, fundamentals, 12M estimates with 成長潛力, and up to five dated events with their sources. */
function deepBubble(c: Co): unknown {
  const px = c.q ? `${c.q.c === "USD" ? "$" : `${c.q.c} `}${c.q.p}` : null;
  const ret = (v: number | undefined) => v === undefined ? null : sgnAuto(v);
  const r2 = fig(c.mx.r2, sgnAuto);
  const yoy = pctOf(c.yoy, v => sgn(v * 100)), nim = pctOf(c.nim, v => plain(v * 100));
  const miss = c.unbound ? "缺兩期年度財報" : undefined;
  const e = (label: string, value: string, sub: string, color: string = T.ink) => uiBox([
    uiBox([uiText(label, "xs", T.subtle, { flex: 3 }), uiText(value, "md", color, { flex: 2, align: "end", weight: "bold" })], { layout: "horizontal", spacing: "sm" }),
    uiText(sub, "xxs", T.subtle, { wrap: true }),
  ], { spacing: "xs" });
  const body: unknown[] = [
    ...(c.unbound ? [uiText("缺兩期年度財報：下列欄位以「—」標示，不代表零成長。", "xxs", T.caution, { weight: "bold", wrap: true })] : []),
    ...title("報酬"),
    row3([tile("6M", ret(c.q?.r6), colorOf(ret(c.q?.r6)), "xl", c.q ? undefined : "無報價"), tile("1Y", ret(c.q?.r1), colorOf(ret(c.q?.r1)), "xl", c.q ? undefined : "無報價"), tile("2Y 年化", r2, colorOf(r2), "xl", reasonOf(c.mx.r2))]),
    uiText(c.q ? `收盤 ${c.q.d}（日收盤，非即時）｜2Y 為年化報酬` : "本輪無報價來源", "xxs", T.subtle, { wrap: true }),
    ...title("基本面"),
    row3([tile("營收 YoY", yoy, colorOf(yoy), "md", miss), tile("淨利率", nim, T.ink, "md", miss ?? (c.nim === null ? "未取得相符 SEC 分子" : undefined), c.nim === null ? null : c.nim * 100),
      tile("毛利率", pctOf(c.gm, plain), T.ink, "md", miss ?? (c.gm === null ? (typeof c.mx.gm === "string" ? reasonZh(c.mx.gm) : "本輪封存未含") : undefined), c.gm)]),
    row3([tile("ROIC", fig(c.mx.roic, plain), T.ink, "md", reasonOf(c.mx.roic), typeof c.mx.roic === "number" ? c.mx.roic : null), tile("FCF 率", fig(c.mx.fm, v => sgn(v)), colorOf(fig(c.mx.fm, v => sgn(v))), "md", reasonOf(c.mx.fm), typeof c.mx.fm === "number" ? c.mx.fm : null),
      tile("預收款覆蓋", fig(c.mx.pc, plain), T.ink, "md", reasonOf(c.mx.pc))]),
    ...(c.mxAsOf ? [uiText(c.mxAsOf, "xxs", T.subtle, { wrap: true })] : []),
    ...(c.tenK ? [uiText(c.tenK, "xxs", T.subtle, { wrap: true })] : []),
    ...title("預估（12M）", `${MODEL}，非實績，不提供目標價`),
    c.rev?.g12 != null ? e("營收成長預估", sgnAuto(c.rev.g12), `${c.rev.amt}｜${c.rev.method}`, signColor(sgn(c.rev.g12)))
      : c.rev ? e("營收成長預估", c.rev.amt, `12M 預估金額｜增速未提供｜${c.rev.method}`) : e("營收成長預估", DASH, "無預估", T.subtle),
    ...revBars(c.rev),
    ...(pxShown(c.px) ? [e("模型試算報酬（12M）", sgnAuto(c.px.base), bandLine(c.px, true), signColor(sgn(c.px.base))), ...rangeBar(c.px)]
      : [e("模型試算報酬（12M）", DASH, pxWhy(c.px, true), T.subtle)]),
    c.potential ? e("成長潛力", `${c.potential.level}｜${c.potential.trend}`, "r5 規則組分位＋營收趨勢（不含股價變動）", T.ink) : e("成長潛力", DASH, "尚未提供", T.subtle),
    c.ord ? e("訂單估", c.ord.amt, c.ord.note || "方法推估") : e("訂單估", DASH, "無預估", T.subtle),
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
        uiBox([uiText(px ?? DASH, "xl", T.headerText, { weight: "bold", align: "end" }), uiText(c.q ? c.q.d : "無報價", "xxs", T.headerSubtle, { align: "end" }), ...d1.map(x => uiBox([x], { layout: "horizontal", justifyContent: "flex-end" }))], { flex: 2, spacing: "xs" }),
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
export const V352_COMPANY_USAGE_TEXT = "公司 SEC 分析：輸入「Top20 公司 AAOI」，或直接輸入股票代碼（例如 AAOI）。本輪原始 13 層 SEC 研究候選之外的代碼不會被補造財務；報價為日收盤，非即時；非投資建議。";
/** The reply to a free-text question: plain Chinese, no machine code. */
export const V352_FREE_FORM_REPLY = "目前不提供自由問答。你可以輸入「Top20」看成長榜，「Top20 公司 AAOI」或直接輸入股票代碼（例如 AAOI）看公司分析，「宏觀產業分析」看產業，或輸入「選單」看全部功能。報價為日收盤，非即時；非投資建議。";
