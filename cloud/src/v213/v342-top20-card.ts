/**
 * v3.4.4: the v3.4.0 Flex Top20 visual design (line-theme header band, KPI tiles, label/value rows, carousels of at most
 * five bubbles) fed by the v342 SEC report fields. Every field comes from the sealed report; a field without data shows its
 * honest state (NO_QUOTE, 未提供). No price, return, target or forecast field exists on any bubble. The text builder in
 * v342-sec-growth.ts stays as the fallback when this one cannot be built.
 */
import { assertLineMessages, type LineOutboundMessage } from "../line-messages";
import { LINE_THEME as T, chip, detailsButton, disclosureLine, divider, footnote, headerStyle, kpiTile, labelValue, menuAction,
  packCarousels, railTitle, uiBox, uiText } from "./line-theme";
import { dataTimeText } from "./report-age";
import type { V342GrowthReport, V342GrowthRow } from "./v342-sec-growth";

const pct = (v: number) => (v >= 0 ? "+" : "") + (v * 100).toFixed(1) + "%";
const usd = (v: number) => "US$" + Math.round(v).toLocaleString("en-US");
const DISCLOSURE = ["價格／股價報酬／市值：NO_QUOTE（沒有已核准來源）", "不提供目標價或預測", "公開研究，非投資建議"];

function summaryBubble(report: V342GrowthReport) {
  const c = report.coverage;
  return {
    type: "bubble", size: "mega",
    header: uiBox([
      uiBox([chip("總覽"), uiText("SEC 財報成長｜已封存公開研究", "xs", T.headerMuted, { gravity: "center", flex: 1 })],
        { layout: "horizontal", spacing: "md" }),
      uiText("SEC 財報成長 Top20", "xxl", T.headerText, { weight: "bold" }),
      uiText(`本輪計算 ${report.generated_at}`, "xs", T.headerSubtle),
      uiText(dataTimeText(report.generated_at), "xs", T.headerSubtle, { wrap: true }),
      uiText("價格 NO_QUOTE｜非投資建議", "xxs", T.headerMuted, { weight: "bold" }),
    ], { ...headerStyle, spacing: "md" }),
    body: uiBox([
      uiBox([
        kpiTile("候選", String(c.screened_symbol_count)),
        kpiTile("SEC 身分", String(c.sec_listing_identity_count)),
        kpiTile("雙年度可驗證", String(c.annual_two_period_sec_bound_count)),
      ], { layout: "horizontal", spacing: "sm" }),
      labelValue("最新年度申報", c.latest_annual_filed_at, { weight: "bold" }),
      labelValue("財報所屬期末", c.latest_annual_period_end),
      footnote(`研究範圍：原 B8.2 ${c.frozen_industry_layer_count} 產業層，${c.screened_symbol_count} 候選；不代表整個美國股市。`),
      divider(),
      railTitle("榜單一覽", "排名｜SEC 成長分｜年度營收 YoY"),
      ...report.ranks.map((x) => uiText(`${x.rank}. ${x.ticker}｜${x.score.toFixed(2)}｜${pct(x.revenue_yoy)}`, "xxs", T.muted)),
    ], { paddingAll: "lg", spacing: "md", backgroundColor: T.paper }),
    footer: uiBox([
      detailsButton("Top20 文字版", "Top20 文字"),
      detailsButton("宏觀產業分析", "宏觀產業分析"),
      menuAction("回功能選單", "選單"),
      disclosureLine([`SEC 申報日不是行情日；方法：SEC-only NO_QUOTE`, ...DISCLOSURE]),
    ], { paddingAll: "lg", spacing: "sm", backgroundColor: T.paper }),
  };
}

function rowBubble(report: V342GrowthReport, x: V342GrowthRow) {
  const margin = x.net_income_margin;
  return {
    type: "bubble", size: "mega",
    header: uiBox([
      uiBox([chip(`#${x.rank}`), uiText("SEC 財報成長 Top20", "xs", T.headerMuted, { gravity: "center", flex: 1 }),
        chip("NO_QUOTE", T.cycleCaution, T.cycleCautionText)], { layout: "horizontal", spacing: "md" }),
      uiText(x.ticker, "xxl", T.headerText, { weight: "bold" }),
      uiText(`原篩選層：${x.original_layer}`, "xs", T.headerSubtle),
      uiText("價格 NO_QUOTE｜非投資建議", "xxs", T.headerMuted, { weight: "bold" }),
    ], { ...headerStyle, spacing: "md" }),
    body: uiBox([
      uiBox([
        kpiTile("SEC 成長分", x.score.toFixed(2)),
        kpiTile("年度營收 YoY", pct(x.revenue_yoy)),
        kpiTile("淨利率", margin === null || margin === undefined ? "未提供" : pct(margin)),
      ], { layout: "horizontal", spacing: "sm" }),
      labelValue("本年度營收", usd(x.annual_revenue_usd), { weight: "bold" }),
      labelValue("上一年度營收", usd(x.prior_annual_revenue_usd)),
      divider(),
      labelValue("10-K 申報日", x.filed),
      labelValue("財務期間終點", x.period_end),
      labelValue("股價／報酬／市值", "NO_QUOTE（無已核准來源）"),
      ...(margin === null || margin === undefined ? [footnote("淨利率：未取得相符 SEC 分子")] : []),
    ], { paddingAll: "lg", spacing: "md", backgroundColor: T.paper }),
    footer: uiBox([
      detailsButton(`${x.ticker} 公司分析`, `Top20 公司 ${x.ticker}`),
      disclosureLine([`資料基準 ${report.coverage.sec_annual_retrieved_at}（擷取時間，非行情日期）`, ...DISCLOSURE]),
    ], { paddingAll: "lg", spacing: "sm", backgroundColor: T.paper }),
  };
}

/** One summary bubble then one bubble per ranked company, five bubbles per message (21 bubbles = 5 messages). */
export function buildV342Top20FlexMessages(report: V342GrowthReport): LineOutboundMessage[] {
  const bubbles = [summaryBubble(report), ...report.ranks.map((x) => rowBubble(report, x))];
  const messages = packCarousels(bubbles, (index) => index === 0
    ? "SEC 財報成長 Top20 總覽｜NO_QUOTE｜非投資建議"
    : `SEC 財報成長 Top20 接續 ${index}｜NO_QUOTE｜非投資建議`, report.generated_at);
  assertLineMessages(messages);
  return messages;
}
