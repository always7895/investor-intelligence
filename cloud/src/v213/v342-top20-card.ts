import { type LineOutboundMessage } from "../line-messages";
import { LINE_THEME as T, bubble, chip, detailsButton, disclosureLine, divider, footBox, footnote, hdrBox, headerStyle, kpiTile, labelValue, menuAction, packCarousels, paperBox, railTitle, rowBox, uiText } from "./line-theme";
import { dataTimeText } from "./report-age";
import { pctFmt, usdFmt } from "./shared-kit";
import type { V342GrowthReport, V342GrowthRow } from "./v342-sec-growth";
import { top20Title } from "./v351-metrics";
const DISCLOSURE = ["價格／股價報酬／市值：無報價（沒有已核准來源）", "不提供價格預測", "公開研究，非投資建議"];
const summaryBubble = (report: V342GrowthReport) => {
  const c = report.coverage;
  return bubble(
    hdrBox([rowBox([chip("總覽"), uiText("SEC 財報成長｜已封存公開研究", "xs", T.headerMuted, { gravity: "center", flex: 1 })], { spacing: "md" }),
      uiText(top20Title(c.screened_symbol_count), "xxl", T.headerText, { weight: "bold" }), uiText(`本輪計算 ${report.generated_at}`, "xs", T.headerSubtle),
      uiText(dataTimeText(report.generated_at), "xs", T.headerSubtle, { wrap: true }), uiText("價格 無報價｜非投資建議", "xxs", T.headerMuted, { weight: "bold" })], { ...headerStyle, spacing: "md" }),
    paperBox([rowBox([kpiTile("候選", String(c.screened_symbol_count)), kpiTile("SEC 身分", String(c.sec_listing_identity_count)), kpiTile("雙年度可驗證", String(c.annual_two_period_sec_bound_count))]),
      labelValue("最新年度申報", c.latest_annual_filed_at, { weight: "bold" }), labelValue("財報所屬期末", c.latest_annual_period_end),
      footnote(`研究範圍：原 B8.2 ${c.frozen_industry_layer_count} 產業層，${c.screened_symbol_count} 候選；不代表整個美國股市。`), divider(),
      railTitle("榜單一覽", "排名｜年度營收 YoY"), ...report.ranks.map(x => uiText(`${x.rank}. ${x.ticker}｜${pctFmt(x.revenue_yoy, 1, true)}`, "xxs", T.muted))]),
    footBox([detailsButton("Top20 文字版", "Top20 文字"), detailsButton("宏觀產業分析", "宏觀產業分析"), menuAction("回功能選單", "選單"), disclosureLine(["SEC 申報日不是行情日；方法：只用 SEC 財報（不含股價）", ...DISCLOSURE])]),
  );
};
const rowBubble = (report: V342GrowthReport, x: V342GrowthRow) => {
  const m = x.net_income_margin;
  return bubble(
    hdrBox([rowBox([chip(`#${x.rank}`), uiText("SEC 財報成長 Top20", "xs", T.headerMuted, { gravity: "center", flex: 1 }), chip("無報價", T.cycleCaution, T.cycleCautionText)], { spacing: "md" }),
      uiText(x.ticker, "xxl", T.headerText, { weight: "bold" }), uiText(`原篩選層：${x.original_layer}`, "xs", T.headerSubtle), uiText("價格 無報價｜非投資建議", "xxs", T.headerMuted, { weight: "bold" })], { ...headerStyle, spacing: "md" }),
    paperBox([rowBox([kpiTile("年度營收 YoY", pctFmt(x.revenue_yoy, 1, true)), kpiTile("淨利率", m == null ? "未提供" : pctFmt(m, 1, true))]),
      labelValue("本年度營收", usdFmt(x.annual_revenue_usd), { weight: "bold" }), labelValue("上一年度營收", usdFmt(x.prior_annual_revenue_usd)), divider(),
      labelValue("10-K 申報日", x.filed), labelValue("財務期間終點", x.period_end), labelValue("股價／報酬／市值", "無報價（無已核准來源）"),
      ...(m == null ? [footnote("淨利率：未取得相符 SEC 分子")] : [])]),
    footBox([detailsButton(`${x.ticker} 公司分析`, `Top20 公司 ${x.ticker}`), disclosureLine([`資料基準 ${report.coverage.sec_annual_retrieved_at}（擷取時間，非行情日期）`, ...DISCLOSURE])]),
  );
};
export const buildV342Top20FlexMessages = (report: V342GrowthReport): LineOutboundMessage[] =>
  packCarousels([summaryBubble(report), ...report.ranks.map(x => rowBubble(report, x))], i => i === 0 ? `${top20Title(report.coverage.screened_symbol_count)}總覽｜無報價｜非投資建議` : `SEC 財報成長 Top20 接續 ${i}｜無報價｜非投資建議`, report.generated_at);
