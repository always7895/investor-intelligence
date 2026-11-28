/**
 * v3.4.3: LINE Flex company card built from the same fields as formatV342Company (the text form stays as the
 * fallback/altText source). Only line-theme.ts helpers; no price, target or forecast field exists on the card.
 */
import { assertLineMessages, type LineOutboundMessage } from "../line-messages";
import { LINE_THEME as T, chip, detailsButton, disclosureLine, divider, footnote, headerStyle, kpiTile, labelValue,
  noticeBanner, shortAltText, uiBox, uiText } from "./line-theme";
import { dataTimeText } from "./report-age";
import type { V342GrowthReport } from "./v342-sec-growth";

const pct = (v: number) => (v * 100).toFixed(1) + "%";
const usd = (v: number) => "US$" + Math.round(v).toLocaleString("en-US");

export type V342CompanyCardOptions = { hasOptionCard?: boolean };

/** One bubble per symbol; null when the symbol is outside the 61-name screened cohort (the caller keeps the text answer). */
export function buildV342CompanyMessages(report: V342GrowthReport, raw: string, options: V342CompanyCardOptions = {}): LineOutboundMessage[] | null {
  const symbol = raw.toUpperCase();
  const row = report.universe.find(x => x.ticker === symbol);
  if (!row) return null;
  const rank = report.ranks.find(x => x.ticker === symbol);
  const bound = row.state === "SEC_10K_TWO_YEAR_BOUND";
  const stateText = bound ? "兩年度 SEC 10-K 財報 accession 核對"
    : row.state === "SEC_IDENTITY_NO_BOUND_ANNUAL_FACTS" ? "有 SEC 掛牌身分，但缺可核對的兩期年度財報"
    : "無法確認本輪 SEC 美國上市身分；未補造公司財務。";
  const stateChip = bound ? "10-K 兩年度已核對" : row.state === "SEC_IDENTITY_NO_BOUND_ANNUAL_FACTS" ? "缺兩期財報" : "身分未確認";
  const header = uiBox([
    uiBox([
      chip(rank ? `#${rank.rank}/20` : "未入 Top20"),
      uiText("SEC 公司分析", "xs", T.headerMuted, { gravity: "center", flex: 1 }),
      chip(stateChip, bound ? T.paper : T.cycleCaution, bound ? T.onAccent : T.cycleCautionText),
    ], { layout: "horizontal", spacing: "md" }),
    uiText(symbol, "xxl", T.headerText, { weight: "bold" }),
    ...(row.exchange ? [uiText(row.exchange, "xs", T.headerSubtle)] : []),
    uiText(dataTimeText(report.generated_at), "xs", T.headerSubtle, { wrap: true }),
    uiText("價格 NO_QUOTE｜非投資建議", "xxs", T.headerMuted, { weight: "bold" }),
  ], { ...headerStyle, spacing: "md" });
  const body: unknown[] = [uiText("研究狀態：" + stateText, "xs", T.muted)];
  if (bound) {
    body.push(uiBox([
      kpiTile("年度營收 YoY", pct(row.revenue_yoy!)),
      kpiTile("淨利率", row.net_income_margin === null || row.net_income_margin === undefined ? "未取得" : pct(row.net_income_margin)),
      ...(rank ? [kpiTile("SEC 成長分", rank.score.toFixed(2))] : []),
    ], { layout: "horizontal", spacing: "sm" }));
    if (row.net_income_margin === null || row.net_income_margin === undefined) body.push(footnote("毛利／淨利率資料：未取得相符 SEC 分子"));
    body.push(divider(),
      labelValue("10-K 申報日", row.filed!, { weight: "bold" }),
      labelValue("財務期間終點", row.period_end!));
    if (rank) body.push(
      labelValue("本年度營收", usd(rank.annual_revenue_usd)),
      labelValue("上一年度營收", usd(rank.prior_annual_revenue_usd)),
      labelValue("原篩選層", rank.original_layer));
    else body.push(footnote("本輪未進入 Top20；不能推論公司營收為零。"));
    body.push(footnote("原始證據：SEC companyfacts + submissions accession 雙年度匹配"));
  } else {
    body.push(noticeBanner("caution", "缺資料≠零成長", "不產生推測訂單或價格。"));
  }
  const footer = uiBox([
    ...(options.hasOptionCard ? [detailsButton(`${symbol} 期權`, `${symbol} 期權`)] : []),
    detailsButton("Top20 排行", "Top20"),
    disclosureLine([
      `資料基準 ${report.coverage.sec_annual_retrieved_at}（擷取時間，非行情日期）`,
      "股價／已實現報酬：NO_QUOTE",
      "不提供目標價或預測",
      "公開研究，非投資建議",
    ]),
  ], { paddingAll: "lg", spacing: "sm", backgroundColor: T.paper });
  const bubble = { type: "bubble", size: "mega", header,
    body: uiBox(body, { paddingAll: "lg", spacing: "md", backgroundColor: T.paper }), footer };
  const messages: LineOutboundMessage[] = [{ type: "flex",
    altText: shortAltText(`SEC 公司分析 ${symbol}｜${stateChip}｜NO_QUOTE｜非投資建議`, report.generated_at),
    contents: { type: "carousel", contents: [bubble] } }];
  assertLineMessages(messages);
  return messages;
}
