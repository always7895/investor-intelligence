/** v3.4.3: LINE Flex company card built from formatV342Company fields; no price, target or forecast field exists on the card. */
import { type LineOutboundMessage } from "../line-messages";
import { LINE_THEME as T, bubble, chip, detailsButton, disclosureLine, divider, footBox, footnote, hdrBox, headerStyle, kpiTile, labelValue, noticeBanner, paperBox, rowBox, shortAltText, uiText } from "./line-theme";
import { dataTimeText } from "./report-age";
import { flexCarousel, pctFmt, usdFmt } from "./shared-kit";
import type { V342GrowthReport } from "./v342-sec-growth";
export type V342CompanyCardOptions = { hasOptionCard?: boolean };
/** One bubble per symbol; null when outside the 61-name screened cohort. */
export function buildV342CompanyMessages(report: V342GrowthReport, raw: string, options: V342CompanyCardOptions = {}): LineOutboundMessage[] | null {
  const symbol = raw.toUpperCase(), row = report.universe.find(x => x.ticker === symbol); if (!row) return null;
  const rank = report.ranks.find(x => x.ticker === symbol), bound = row.state === "SEC_10K_TWO_YEAR_BOUND";
  const stateText = bound ? "兩年度 SEC 10-K 財報 accession 核對" : row.state === "SEC_IDENTITY_NO_BOUND_ANNUAL_FACTS" ? "有 SEC 掛牌身分，但缺可核對的兩期年度財報" : "無法確認本輪 SEC 美國上市身分；未補造公司財務。";
  const stateChip = bound ? "10-K 兩年度已核對" : row.state === "SEC_IDENTITY_NO_BOUND_ANNUAL_FACTS" ? "缺兩期財報" : "身分未確認";
  const header = hdrBox([
    rowBox([chip(rank ? `#${rank.rank}/20` : "未入 Top20"), uiText("SEC 公司分析", "xs", T.headerMuted, { gravity: "center", flex: 1 }),
      chip(stateChip, bound ? T.paper : T.cycleCaution, bound ? T.onAccent : T.cycleCautionText)], { spacing: "md" }),
    uiText(symbol, "xxl", T.headerText, { weight: "bold" }), ...(row.exchange ? [uiText(row.exchange, "xs", T.headerSubtle)] : []),
    uiText(dataTimeText(report.generated_at), "xs", T.headerSubtle, { wrap: true }), uiText("價格 無報價｜非投資建議", "xxs", T.headerMuted, { weight: "bold" }),
  ], { ...headerStyle, spacing: "md" });
  const body: unknown[] = [uiText("研究狀態：" + stateText, "xs", T.muted)];
  if (bound) {
    body.push(rowBox([kpiTile("年度營收 YoY", pctFmt(row.revenue_yoy!, 1, false)), kpiTile("淨利率", row.net_income_margin === null || row.net_income_margin === undefined ? "未取得" : pctFmt(row.net_income_margin, 1, false))]));
    if (row.net_income_margin === null || row.net_income_margin === undefined) body.push(footnote("毛利／淨利率資料：未取得相符 SEC 分子"));
    body.push(divider(), labelValue("10-K 申報日", row.filed!, { weight: "bold" }), labelValue("財務期間終點", row.period_end!));
    if (rank) body.push(labelValue("本年度營收", usdFmt(rank.annual_revenue_usd)), labelValue("上一年度營收", usdFmt(rank.prior_annual_revenue_usd)), labelValue("原篩選層", rank.original_layer));
    else body.push(footnote("本輪未進入 Top20；不能推論公司營收為零。"));
    body.push(footnote("原始證據：SEC companyfacts + submissions accession 雙年度匹配"));
  } else body.push(noticeBanner("caution", "缺資料≠零成長", "不產生推測訂單或價格。"));
  const footer = footBox([...(options.hasOptionCard ? [detailsButton(`${symbol} 期權`, `${symbol} 期權`)] : []), detailsButton("Top20 排行", "Top20"),
    disclosureLine([`資料基準 ${report.coverage.sec_annual_retrieved_at}（擷取時間，非行情日期）`, "股價／已實現報酬：無報價", "不提供價格預測", "公開研究，非投資建議"])]);
  return flexCarousel(shortAltText(`SEC 公司分析 ${symbol}｜${stateChip}｜無報價｜非投資建議`, report.generated_at), [bubble(header, paperBox(body), footer)]);
}
