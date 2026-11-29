/**
 * v3.5.2 UX phase A (flag V352_UX=1, default OFF): the redesigned Top20 and company cards. Flag OFF = the v3.5.1 builders, byte for byte.
 * Brief: no score anywhere (the SEC growth score and the capture score still order the list but are never shown); one card per company with a header band,
 * returns (6M / 1Y / 2Y annualised), fundamentals, 12M estimates and up to four dated events; "—" plus a tiny reason for every missing figure.
 * Colours come from design-tokens only. Events and the 1-day change are inputs (`UxContext`): the news classifier and the 1D quote are phase B data work.
 */
import type { LineOutboundMessage } from "../line-messages";
import { TOKENS } from "./design-tokens";
import { LINE_THEME as T, chip, clampText, detailsButton, disclosureLine, headerStyle, menuAction, packCarousels, signColor } from "./line-theme";
import { dataTimeText } from "./report-age";
import type { V345CompanyCardViewModel, V345Quote, V345Top20ViewModel, V345Top20ViewModelRow } from "./v345-view-models";
import type { V349Deep } from "./v349-deep";
import { humanizeStatusText } from "./status-labels";
import { reasonZh, type MxKey } from "./v351-metrics";

export type UxTag = "利多" | "利空" | "中性" | "ATM" | "併購" | "訂單" | "13F";
export interface UxEvent { date: string; tag: UxTag; text: string; src: string }
/** Inputs the sealed view models do not carry yet (phase B): `news` = classified news, `d1` = 1-day change in percent, `cards` = the joined company cards of the Top20 names. */
export interface UxContext { cards?: Record<string, V345CompanyCardViewModel>; news?: Record<string, UxEvent[]>; d1?: Record<string, number> }

const DASH = "—";
const MAX_EVENTS = 4;
/** Lean nodes (no default spacing / wrap): twenty cards must pack into the five messages of one LINE reply. */
const uiText = (text: string, size: string, color: string, extra: Record<string, unknown> = {}) => ({ type: "text", text: humanizeStatusText(text), size, color, ...extra });
const uiBox = (contents: unknown[], extra: Record<string, unknown> = {}) => ({ type: "box", layout: "vertical", contents, ...extra });
const SHORT = [[1e12, "T"], [1e9, "B"], [1e6, "M"], [1e3, "K"]] as const;
const amt = (v: number, ccy: string) => { const [div, unit] = SHORT.find(([d]) => v >= d) ?? [1, ""]; return `${ccy === "USD" ? "US$ " : `${ccy} `}${Number((v / div).toPrecision(3))}${unit}`; };
const sgn = (v: number, digits = 1) => `${v >= 0 ? "+" : "-"}${Math.abs(v).toFixed(digits)}%`;
const plain = (v: number) => `${v.toFixed(1)}%`;

/** Event tag: [solid fill, row tint]. Red = up, green = down, amber = dilution (ATM), grey = neutral. */
const TAG: Record<UxTag, [string, string]> = {
  利多: [TOKENS.up, TOKENS.upTint], 訂單: [TOKENS.up, TOKENS.upTint], 利空: [TOKENS.down, TOKENS.downTint], ATM: [TOKENS.alert, TOKENS.alertTint],
  併購: [T.accent, T.accentTint], 中性: [TOKENS.pillText, TOKENS.pill], "13F": [TOKENS.pillText, TOKENS.pill],
};
const tagPill = (tag: UxTag) => uiBox([uiText(tag, "xxs", T.onInk, { weight: "bold", align: "center" })],
  { backgroundColor: TAG[tag][0], cornerRadius: "xxl", paddingAll: "xs", width: "36px", flex: 0 });

/** The events the sealed deep block already holds (SEC filings, each with its date and form); the news classifier adds 利多 / 利空 on top (phase B). */
export function eventsFromDeep(dc: V349Deep | undefined): UxEvent[] {
  const out: UxEvent[] = [];
  for (const [filed, sentence] of dc?.on ?? []) out.push({ date: filed, tag: "訂單", text: sentence, src: `SEC 8-K ${filed}` });
  for (const [form, filed] of dc?.ma ?? []) out.push({ date: filed, tag: "併購", text: `${form} 申報（申報不等於交易成立）`, src: `SEC ${form} ${filed}` });
  if (dc?.atm?.p) { const [filed, , atm, cap] = dc.atm.p; out.push({ date: filed, tag: "ATM", text: atm ? `424B5 含 ATM 增資計畫${cap === null ? "" : `，規模 ${amt(cap, "USD")}`}` : "424B5 增發（非 ATM）", src: `SEC 424B5 ${filed}` }); }
  if (dc?.atm?.q) { const [filed, sentence] = dc.atm.q; out.push({ date: filed, tag: "ATM", text: sentence ?? "10-Q 揭露 ATM 銷售", src: `SEC 10-Q ${filed}` }); }
  if (dc?.atm?.sh) { const [form, filed] = dc.atm.sh; out.push({ date: filed, tag: "ATM", text: `${form} 貨架註冊（註冊上限不是已售金額）`, src: `SEC ${form} ${filed}` }); }
  for (const [date, headline, , reviewed] of dc?.ev ?? []) out.push({ date, tag: "中性", text: headline, src: reviewed ? "公告（已審核）" : "公告（內容待查）" });
  if (dc?.f13) out.push({ date: dc.f13[0], tag: "13F", text: `Situational Awareness LP 持倉${{ NEW: "新進", ADD: "加碼", TRIM: "減碼", EXIT: "清倉", UNCHANGED: "持平" }[dc.f13[1]] ?? ""}（季末，非即時）`, src: `SEC 13F-HR ${dc.f13[0]}` });
  return out;
}
const newest = (events: UxEvent[], max: number) => [...events].sort((a, b) => b.date.localeCompare(a.date)).slice(0, max);

type Mx = Partial<Record<MxKey, number | string>>;
interface Co {
  ticker: string; rank: number | null; zh: string | null; exchange?: string; q?: V345Quote; d1?: number;
  yoy: number | null; nim: number | null; mx: Mx; unbound: boolean;
  px: { base: number; low: number | null; high: number | null; method: string } | null;
  rev: { amt: string; g12: number | null } | null; ord: { amt: string; note: string } | null;
  ev: UxEvent[]; hasOpt: boolean; asOf: string; tenK: string | null;
}
const cellOf = (c: unknown): number | string | undefined => Array.isArray(c) ? c[0] as number : c as number | string | undefined;
const ORD_NOTE = ["", "RPO（剩餘履約義務）", "公司指引", "同層 RPO 推估", "非實際訂單：預收款／合約負債", "營收推估需求量，非已簽約訂單"];
const REV_NOTE = ["", "財測", "共識", "趨勢", "歷史年增", "同層中位"];

/** One normalised input from a Top20 row, its joined company card (when given) and the phase B inputs. */
function coOf(row: V345Top20ViewModelRow | null, card: V345CompanyCardViewModel | undefined, ux: UxContext, asOf: string, maxEvents = MAX_EVENTS): Co {
  const ticker = (row?.ticker ?? card?.ticker)!;
  const mx: Mx = {};
  for (const k of ["roic", "dr", "fm", "pc", "r2"] as const) { const v = cellOf(card?.mx?.[k]) ?? row?.mx?.[k]; if (v !== undefined) mx[k] = v; }
  const lad = card?.estimate_ladders, est = row?.est;
  const rp = lad?.rev.lv != null ? lad.rev : null, op = lad?.ord.lv != null ? lad.ord : null;
  const px = lad?.px.v ? { base: lad.px.h12![1], low: lad.px.h12![0], high: lad.px.h12![2], method: lad.px.v === "QUOTED" ? "P/S 中位法" : "固定倍數法" }
    : est?.px ? { base: est.px[1], low: null, high: null, method: est.px[0] === "QUOTED" ? "P/S 中位法" : "固定倍數法" } : null;
  const rev = rp ? { amt: amt(rp.m12!, rp.ccy!), g12: rp.g12 ?? null } : est?.rev ? { amt: amt(est.rev[2], est.rev[1]), g12: null } : null;
  const ord = op ? { amt: amt(op.m12!, op.ccy!), note: ORD_NOTE[op.lv!] ?? "" } : est?.ord ? { amt: amt(est.ord[2], est.ord[1]), note: ORD_NOTE[est.ord[0]] ?? "" } : null;
  const bound = card ? card.state === "SEC_10K_TWO_YEAR_BOUND" : true;
  const rev$ = card?.annual_revenue_usd ?? row?.annual_revenue_usd ?? null, prior$ = card?.prior_annual_revenue_usd ?? row?.prior_annual_revenue_usd ?? null;
  const filed = card?.filed ?? row?.filed, end = card?.period_end ?? row?.period_end;
  return {
    ticker, rank: row?.rank ?? card?.rank ?? null, zh: (row?.name_zh ?? card?.name_zh)?.[0] ?? null, exchange: card?.exchange, q: card?.q ?? row?.q, d1: ux.d1?.[ticker],
    yoy: bound ? (card?.revenue_yoy ?? row?.revenue_yoy ?? null) : null, nim: bound ? (card?.net_income_margin ?? row?.net_income_margin ?? null) : null, mx, unbound: !bound,
    px, rev, ord, ev: newest([...(ux.news?.[ticker] ?? []), ...eventsFromDeep(card?.dc)], maxEvents), hasOpt: card?.has_option_card ?? row?.has_option_card ?? false, asOf,
    tenK: bound && filed && end ? `10-K 申報 ${filed}｜期末 ${end}${rev$ && prior$ ? `｜營收 ${amt(rev$, "USD")}（前一年 ${amt(prior$, "USD")}）` : ""}` : null,
  };
}

const title = (text: string, sub?: string) => [{ type: "separator", margin: "lg", color: T.border }, uiBox([uiText(text, "sm", T.ink, { weight: "bold", flex: 0 }), ...(sub ? [uiText(sub, "xxs", T.subtle, { gravity: "bottom", flex: 1, wrap: true })] : [])], { layout: "horizontal", spacing: "sm" })];
/** A tile: grey label, bold figure, optional tiny grey reason; a missing figure is 「—」 and its reason. */
const tile = (label: string, value: string | null, color: string, size: string, reason?: string) => uiBox([
  uiText(label, "xxs", T.subtle),
  uiText(value ?? DASH, size, value === null ? T.subtle : color, { weight: "bold" }),
  ...(value === null || reason ? [uiText(reason ?? "未提供", "xxs", T.subtle, { wrap: true })] : []),
], { flex: 1, spacing: "xs", backgroundColor: T.soft, cornerRadius: "md", paddingAll: "md" });
const row3 = (tiles: unknown[]) => uiBox(tiles, { layout: "horizontal", spacing: "sm" });

const reasonOf = (v: number | string | undefined) => typeof v === "string" ? reasonZh(v) : undefined;
const fig = (v: number | string | undefined, f: (n: number) => string) => typeof v === "number" ? f(v) : null;
const pctOf = (v: number | null | undefined, f: (n: number) => string) => v === null || v === undefined ? null : f(v);

/** Returns / fundamentals / estimates / events / footer of one company, shared by the Top20 card and the company card. */
function companyBubble(c: Co, kind: "top20" | "company"): unknown {
  const px = c.q ? `${c.q.c === "USD" ? "$" : `${c.q.c} `}${c.q.p}` : null;
  const ret = (v: number | undefined) => v === undefined ? null : sgn(v);
  const r2 = fig(c.mx.r2, v => sgn(v));
  const yoy = pctOf(c.yoy, v => sgn(v * 100)), nim = pctOf(c.nim, v => plain(v * 100));
  const miss = c.unbound ? "缺兩期年度財報" : undefined;
  const e = (label: string, value: string, sub: string, color: string = T.ink) => uiBox([
    uiBox([uiText(label, "xs", T.subtle, { flex: 2 }), uiText(value, "md", color, { flex: 3, align: "end", weight: "bold" })], { layout: "horizontal", spacing: "sm" }),
    uiText(sub, "xxs", T.subtle, { wrap: true }),
  ], { spacing: "xs" });
  const body: unknown[] = [
    ...(c.unbound ? [uiText("缺兩期年度財報：下列欄位以「—」標示，不代表零成長。", "xxs", T.caution, { weight: "bold", wrap: true })] : []),
    uiText("報酬", "sm", T.ink, { weight: "bold" }),
    row3([tile("6M", ret(c.q?.r6), signColor(ret(c.q?.r6) ?? ""), "xl", c.q ? undefined : "無報價"), tile("1Y", ret(c.q?.r1), signColor(ret(c.q?.r1) ?? ""), "xl", c.q ? undefined : "無報價"),
      tile("2Y 年化", r2, signColor(r2 ?? ""), "xl", reasonOf(c.mx.r2))]),
    uiText(c.q ? `收盤 ${c.q.d}（日收盤，非即時）｜2Y 為年化報酬` : "本輪無報價來源", "xxs", T.subtle, { wrap: true }),
    ...title("基本面"),
    row3([tile("營收 YoY", yoy, signColor(yoy ?? ""), "md", miss), tile("淨利率", nim, T.ink, "md", miss ?? (c.nim === null ? "未取得相符 SEC 分子" : undefined)), tile("ROIC", fig(c.mx.roic, plain), T.ink, "md", reasonOf(c.mx.roic))]),
    row3([tile("負債比", fig(c.mx.dr, plain), T.ink, "md", reasonOf(c.mx.dr)), tile("FCF 率", fig(c.mx.fm, v => sgn(v)), signColor(fig(c.mx.fm, v => sgn(v)) ?? ""), "md", reasonOf(c.mx.fm)),
      tile("預收款覆蓋", fig(c.mx.pc, plain), T.ink, "md", reasonOf(c.mx.pc))]),
    ...(kind === "company" && c.tenK ? [uiText(c.tenK, "xxs", T.subtle, { wrap: true })] : []),
    ...title("預估（12M）", "方法推估，非實績，不提供目標價"),
    c.px ? e("股價成長估", sgn(c.px.base), `${c.px.low !== null ? `區間 ${sgn(c.px.low)} ～ ${sgn(c.px.high!)}（熊／牛情境）` : "區間未提供"}｜${c.px.method}`, signColor(sgn(c.px.base)))
      : e("股價成長估", DASH, "無預估", T.subtle),
    c.rev ? e("營收估", c.rev.amt, `12M${c.rev.g12 !== null ? `｜較近年 ${sgn(c.rev.g12)}` : ""}`) : e("營收估", DASH, "無預估", T.subtle),
    c.ord ? e("訂單估", c.ord.amt, c.ord.note || "方法推估") : e("訂單估", DASH, "無預估", T.subtle),
    ...title("事件", "最新 4 筆，附日期與來源"),
    ...(c.ev.length ? c.ev.map(v => uiBox([tagPill(v.tag), uiBox([uiText(clampText(v.text, 36), "xs", T.ink, { maxLines: 2, wrap: true }), uiText(`${v.date}｜${v.src}`, "xxs", T.subtle, { wrap: true })], { flex: 1, spacing: "xs" })],
      { layout: "horizontal", spacing: "md", backgroundColor: TAG[v.tag][1], cornerRadius: "md", paddingAll: "sm" }))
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
      uiBox([...(c.hasOpt ? [detailsButton(`${c.ticker} 期權`, `${c.ticker} 期權`)] : []), ...(kind === "top20" ? [detailsButton(`${c.ticker} 完整報告`, `Top20 公司 ${c.ticker}`)] : [detailsButton("Top20 排行", "Top20")])],
        { layout: "horizontal", spacing: "sm" }),
      disclosureLine([`資料基準 ${c.asOf}`, "公開研究，非投資建議"]),
    ], { paddingAll: "lg", spacing: "sm", backgroundColor: T.paper }),
  };
}

/** The compact index: rank, ticker over Chinese name, 1Y, 2Y annualised and the newest event as a tag (integers, so 20 rows fit 300 px; raw nodes keep 20 rows near 15 KB). */
function indexBubble(vm: V345Top20ViewModel, cos: Co[]): unknown {
  const val = (v: string | null) => ({ type: "text", text: v ?? DASH, size: "xs", weight: "bold", color: v === null ? T.subtle : signColor(v), flex: 2, align: "end" });
  const head = (t: string, extra: Record<string, unknown> = {}) => ({ type: "text", text: t, size: "xxs", color: T.subtle, ...extra });
  const blank = { type: "box", layout: "vertical", width: "36px", flex: 0, contents: [] };
  const slot = (c: Co) => c.ev[0] ? { type: "box", layout: "vertical", width: "36px", flex: 0, backgroundColor: TAG[c.ev[0].tag][0], cornerRadius: "xxl", paddingAll: "xs",
    contents: [{ type: "text", text: c.ev[0].tag, size: "xxs", weight: "bold", color: T.onInk, align: "center" }] } : blank;
  return {
    type: "bubble", size: "mega",
    header: uiBox([
      uiBox([chip("總覽"), uiText("SEC 財報成長 Top20", "xs", T.headerMuted, { gravity: "center", flex: 1 })], { layout: "horizontal", spacing: "md" }),
      uiText(dataTimeText(vm.generated_at), "xxs", T.headerSubtle, { wrap: true }),
    ], { ...headerStyle, spacing: "sm" }),
    body: uiBox([
      { type: "box", layout: "horizontal", spacing: "sm", contents: [head("#", { flex: 0 }), head("公司", { flex: 4 }), head("1Y", { flex: 2, align: "end" }), head("2Y 年化", { flex: 2, align: "end" }), blank] },
      ...cos.map(c => ({ type: "box", layout: "horizontal", spacing: "sm", alignItems: "center", paddingTop: "xs", contents: [
        { type: "text", text: String(c.rank), size: "xs", weight: "bold", color: T.ink, flex: 0 },
        { type: "text", size: "xs", color: T.ink, flex: 4, wrap: true, contents: [{ type: "span", text: `${c.ticker}\n`, weight: "bold" }, { type: "span", text: clampText(c.zh ?? DASH, 8), size: "xxs", color: T.subtle }] },
        val(c.q?.r1 === undefined ? null : sgn(c.q.r1, 0)), val(fig(c.mx.r2, v => sgn(v, 0))), slot(c),
      ] })),
    ], { paddingAll: "md", spacing: "xs", backgroundColor: T.paper }),
    footer: uiBox([
      detailsButton("Top20 文字版", "Top20 文字"), detailsButton("宏觀產業分析", "宏觀產業分析"), menuAction("回功能選單", "選單"),
      disclosureLine(["1Y、2Y 年化為日收盤報酬；右側為最新事件，向右滑看每家公司完整卡", "公開研究，非投資建議"]),
    ], { paddingAll: "lg", spacing: "sm", backgroundColor: T.paper }),
  };
}

/** The Top20 as 21 bubbles: the index first, then one card per company in rank order. */
export function buildTop20UxBubbles(vm: V345Top20ViewModel, ux: UxContext, maxEvents = MAX_EVENTS): unknown[] {
  const asOf = vm.coverage.sec_annual_retrieved_at;
  const cos = vm.rows.map(r => coOf(r, ux.cards?.[r.ticker], ux, asOf, maxEvents));
  return [indexBubble(vm, cos), ...cos.map(c => companyBubble(c, "top20"))];
}
/** One LINE reply holds at most 5 messages: if the 21 bubbles need more, every card loses its oldest event, one level at a time (3, 2, 1, 0 events), until they fit. */
export function buildTop20UxMessages(vm: V345Top20ViewModel, ux: UxContext): LineOutboundMessage[] {
  const alt = (index: number) => index === 0 ? "SEC 財報成長 Top20 一覽｜日收盤｜非投資建議" : `SEC 財報成長 Top20 接續 ${index}｜日收盤｜非投資建議`;
  for (let max = MAX_EVENTS; max >= 0; max--) {
    try { return packCarousels(buildTop20UxBubbles(vm, ux, max), alt, vm.generated_at); }
    catch (error) { if (!(error instanceof Error) || error.message !== "LINE_MESSAGE_COUNT_INVALID") throw error; }
  }
  throw new Error("TOP20_UX_OVER_FIVE_MESSAGES");
}
/** One company card (the same sections as the Top20 card, plus the one-line 10-K block). */
export function buildCompanyUxMessages(card: V345CompanyCardViewModel, generatedAt: string, asOf: string, ux: UxContext, hasOptionCard?: boolean): LineOutboundMessage[] {
  const co = coOf(null, card, ux, asOf);
  if (hasOptionCard !== undefined) co.hasOpt = hasOptionCard;
  return packCarousels([companyBubble(co, "company")], () => `SEC 公司分析 ${card.ticker}｜日收盤｜非投資建議`, generatedAt);
}

/** The reply to a free-text question: plain Chinese, no machine code. */
export const V352_FREE_FORM_REPLY = "目前不提供自由問答。你可以輸入「Top20」看成長榜，「Top20 公司 AAOI」或直接輸入股票代碼（例如 AAOI）看公司分析，「宏觀產業分析」看產業，或輸入「選單」看全部功能。報價為日收盤，非即時；期權另查「代碼 期權」；非投資建議。";
