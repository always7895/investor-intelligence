/**
 * v3.5.2 UX phase A (flag V352_UX=1, default OFF): the options card. One bubble: the covered call, the cash-secured put and the collar, each tier as
 * strike with its distance from the spot, the premium PER SHARE (the old card quoted per contract, which made a 1-day option look like a large income),
 * and the period yield; a yield is annualised only from 7 days to expiry on (labelled), never for a shorter option. The rights gate is the same one the
 * v3.5.1 builder applies, and the non-US notices are kept.
 */
import { assertLineMessages, type LineOutboundMessage } from "../line-messages";
import {
  buildCoveredCallMessages, cspShown, collarShown, displayTiers, money, OPERATOR_ACCEPTED_NOTICE_ZH, pct, PREVIOUS_SESSION_BASIS, previousSessionLabelZh, weekNoteZh,
  type CoveredCallCycle,
} from "./covered-call";
import { altSummary, chip, detailsButton, disclosureLine, headerStyle, LINE_THEME as T, menuAction, uiBox, uiText } from "./line-theme";
import { effectiveDays } from "./option-recommendation-rules";
import { admitPublicOption, OptionRightsNotAdmittedError } from "./public-options-admission";

/** From this many days to expiry on, a yield is also shown annualised; below it only the period yield is shown. */
export const ANNUALISE_FROM_DTE = 7;

interface Tier { strike: number; premium: number; bid: number; delta: number | null; iv: number | null; base: number }
const ROLE_SHORT = { HIGH_STRIKE: "高履約價", MIDDLE: "中間型", BALANCED: "平衡型" } as const;
const dist = (strike: number, spot: number) => { const d = (strike / spot - 1) * 100; return `${d >= 0 ? "+" : "-"}${Math.abs(d).toFixed(1)}%`; };

/** Yield line of one tier: the period yield always; the annualised one only from ANNUALISE_FROM_DTE days. `base` = the money the premium is earned on (spot, strike or spot). */
const yieldLine = (premium: number, base: number, dte: number) => {
  const period = premium / base;
  return dte >= ANNUALISE_FROM_DTE ? `期間收益 ${pct(period, 2)}（${dte} 天）｜年化 ${pct(period * 365 / effectiveDays(dte))}（非保證）` : `期間收益 ${pct(period, 2)}（${dte === 0 ? "今日到期" : `${dte} 天`}，天期短不年化）`;
};

function tierBox(c: CoveredCallCycle, label: string, t: Tier, side: "call" | "put", first: boolean) {
  const d = dist(t.strike, c.spot);
  return uiBox([
    uiBox([uiText(`${label} 履約 ${money(t.strike, c.currency)}`, "sm", T.ink, { weight: "bold", flex: 3 }), uiText(`距現價 ${d}`, "xs", T.ink, { weight: "bold", flex: 2, align: "end" })], { layout: "horizontal", spacing: "sm" }),
    uiText(`每股權利金 ${money(t.premium, c.currency)}（限價）｜Bid ${money(t.bid, c.currency)}`, "xs", T.ink),
    uiText(yieldLine(t.premium, t.base, c.dte), "xs", T.ink, { weight: "bold" }),
    uiText(`Delta ${t.delta === null ? "未提供" : t.delta.toFixed(2)}｜IV ${t.iv === null ? "本策略來源未附" : `${(t.iv * 100).toFixed(1)}%`}｜${side === "call" ? "股價高於履約價可能被買走" : "股價低於履約價需買進正股"}`, "xxs", T.subtle),
  ], { spacing: "xs", backgroundColor: first ? T.accentTint : T.soft, cornerRadius: "md", paddingAll: "md" });
}
const section = (title: string, sub: string, rows: unknown[]) => [{ type: "separator", margin: "lg", color: T.border }, uiText(title, "sm", T.ink, { weight: "bold" }), uiText(sub, "xxs", T.subtle), ...rows];

export function buildOptionsUxMessages(cycle: CoveredCallCycle, periodLabel: string): LineOutboundMessage[] {
  const admission = admitPublicOption(cycle);
  if (!admission.ok) throw new OptionRightsNotAdmittedError();
  const rawCsp = cycle.strategies?.csp, rawCollar = cycle.strategies?.collar;
  const hasPut = (rawCsp && !("unavailable" in rawCsp)) || (rawCollar && !("unavailable" in rawCollar));
  if (cycle.quote_observation && !cycle.suggestions.length && !hasPut) return buildCoveredCallMessages(cycle, periodLabel, "flex");   // observation-only row: the existing card
  const cc = displayTiers(cycle), csp = cspShown(cycle), collar = collarShown(cycle);
  const carried = cycle.quote_basis === PREVIOUS_SESSION_BASIS;
  const week = weekNoteZh(cycle, false);
  const body: unknown[] = [
    ...(carried ? [uiText(previousSessionLabelZh(cycle.timestamp), "xxs", T.caution, { weight: "bold" })] : []),
    ...(cycle.dte < ANNUALISE_FROM_DTE ? [uiText(`距到期只剩 ${cycle.dte} 天：只列期間收益，不年化；短天期的年化數字會被放大，不能拿來和長天期比。`, "xxs", T.caution, { weight: "bold" })] : []),
    ...section("備兌買權（持股賣出買權）", "每股權利金＝你賣出後收到的錢；上漲收益封頂於履約價",
      cc.length ? cc.map((x, i) => tierBox(cycle, ROLE_SHORT[x.role], { strike: x.strike, premium: x.limit_price, bid: x.bid, delta: x.delta ?? null, iv: x.iv ?? null, base: cycle.spot }, "call", i === 0))
        : [uiText("本輪沒有符合條件的備兌買權", "xs", T.subtle)]),
    ...section("現金擔保賣權（備足現金賣出賣權）", "收益以履約價備妥的現金計；跌破履約價可能被指派買股",
      "block" in csp ? csp.block.suggestions.map((x, i) => tierBox(cycle, i === 0 ? "保守" : "平衡", { strike: x.strike, premium: x.limit_price, bid: x.bid, delta: x.delta, iv: null, base: x.strike }, "put", i === 0))
        : [uiText("本輪沒有符合條件的現金擔保賣權", "xs", T.subtle)]),
    ...section("領口（持股＋買保護賣權＋賣買權）", "淨權利金＝賣買權收入－買保護賣權支出（每股）",
      "block" in collar ? collar.block.items.map((x, i) => uiBox([
        uiText(`${i === 0 ? "保守" : "平衡"} 賣 Call 履約 ${money(x.call.strike, cycle.currency)}｜距現價 ${dist(x.call.strike, cycle.spot)}`, "sm", T.ink, { weight: "bold" }),
        uiText(`每股淨權利金 ${x.net_premium_per_share < 0 ? "-" : "+"}${money(Math.abs(x.net_premium_per_share), cycle.currency)}｜買保護 Put 履約 ${money(collar.block.put.strike, cycle.currency)}`, "xs", T.ink),
        uiText(`${yieldLine(x.net_premium_per_share, cycle.spot, cycle.dte)}`, "xs", T.ink, { weight: "bold" }),
        uiText(`最大損失每股 ${money(x.max_loss_per_share, cycle.currency)}｜最大獲利每股 ${money(x.max_gain_per_share, cycle.currency)}（到期估算）`, "xxs", T.subtle),
      ], { spacing: "xs", backgroundColor: i === 0 ? T.accentTint : T.soft, cornerRadius: "md", paddingAll: "md" })) : [uiText("本輪沒有符合條件的領口策略", "xs", T.subtle)]),
    ...(admission.operator_accepted === true ? [uiText(OPERATOR_ACCEPTED_NOTICE_ZH, "xxs", T.subtle)] : []),
    ...(cycle.currency !== "USD" ? [uiText(`${cycle.currency} 計價的非美國市場期權：僅顯示依權利矩陣可顯示的延遲公開來源，不是即時報價。`, "xxs", T.subtle)] : []),
  ];
  const ticker = cycle.ticker;
  const messages: LineOutboundMessage[] = [{ type: "flex", altText: altSummary({ topic: `${ticker} ${cycle.expiry} 期權`, status: `${carried ? "前一時段報價" : "延遲報價"}，非投資建議`, next: "每股權利金與期間收益" }),
    contents: { type: "carousel", contents: [{
      type: "bubble", size: "mega",
      header: uiBox([
        uiBox([chip(periodLabel.startsWith("每月") ? "每月" : "每週"), uiText(`${carried ? "前一時段報價" : "延遲報價"}｜非即時`, "xs", T.headerMuted, { gravity: "center", flex: 1 })], { layout: "horizontal", spacing: "md" }),
        uiText(`${ticker}｜到期 ${cycle.expiry}`, "xl", T.headerText, { weight: "bold" }),
        uiBox([chip(cycle.dte === 0 ? "今日到期" : `${cycle.dte} 天`), chip(`現價 ${money(cycle.spot, cycle.currency)}`), ...(week ? [chip(week)] : [])], { layout: "horizontal", spacing: "sm" }),
      ], { ...headerStyle, spacing: "md" }),
      body: uiBox(body, { paddingAll: "lg", spacing: "md", backgroundColor: T.paper }),
      footer: uiBox([
        detailsButton(`${ticker} 完整報價與出處`, `${ticker} ${periodLabel.startsWith("每月") ? "每月" : "每週"}期權 文字`), menuAction("期權策略教學", "期權教學"),
        disclosureLine(["風險：可能被指派、漲幅封頂或買進正股", "權利金為限價，成交前不計收益；收益率非保證", "非投資建議；不下單"]),
      ], { paddingAll: "lg", spacing: "sm", backgroundColor: T.paper }),
    }] } }];
  assertLineMessages(messages);
  return messages;
}
