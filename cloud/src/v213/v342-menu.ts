/**
 * v3.4.4: the single source for the v342 rich-menu actions, the help text, the function menu card and system status.
 * Every button text here (and every text a v3.4.0 rich-menu button sent) must resolve to a working v342 route; the table test
 * in cloud/test/v344-ui-restore.test.ts drives each one through processAuthorizedLineEvent.
 */
import { assertLineMessages, type LineOutboundMessage } from "../line-messages";
import { LINE_THEME as T, chip, detailsButton, disclosureLine, divider, footnote, headerStyle, labelValue, menuAction, shortAltText,
  uiBox, uiText } from "./line-theme";

export const V342_RICH_MENU_ACTIONS = Object.freeze([
  { label: "每日 TOP20 榜單", text: "Top20", note: "SEC 年度營收成長排名，價格 NO_QUOTE" },
  { label: "宏觀產業分析", text: "宏觀產業分析", note: "TOP5 產業總覽與 12–36 個月因果鏈（BLS PPI＋SEC XBRL）" },
  { label: "期權與個股快查", text: "期權", note: "期權卡片與直接輸入代號（來源與時效另行檢查）" },
  { label: "公司 SEC 分析", text: "公司查詢", note: "輸入「Top20 公司 AAOI」或直接輸入股票代碼" },
  { label: "功能說明", text: "說明", note: "指令一覽" },
] as const);

/** The same text the Worker answers for 說明/help. It names every rich-menu action. */
export const V342_HELP_TEXT = "功能：" + V342_RICH_MENU_ACTIONS.map((a) => a.text).join("｜") +
  "｜Top20 公司 股票代碼（例：Top20 公司 AAOI）｜直接輸入股票代碼｜選單｜系統狀態｜期權教學｜全球期權來源狀態｜通知狀態。" +
  "SEC 年度財報價格一律 NO_QUOTE；宏觀產業來自 BLS 與 SEC 資料，本輪未收錄時會明說；期權卡片維持封存來源與時效限制；" +
  "沒有模型問答、預測股價或下單。";

export function buildV342MenuMessages(text = false): LineOutboundMessage[] {
  if (text) {
    const lines = [
      "【研究功能選單｜韭菜守護者 · 公開研究】",
      "不連券商｜不自動下單｜非投資建議",
      ...V342_RICH_MENU_ACTIONS.map((a) => `• ${a.label}（${a.text}）：${a.note}`),
      "• 其他常用指令：當輪產業分布｜產業爆發榜｜宏觀資料說明｜期權教學｜全球期權來源狀態｜系統狀態｜瓶頸詳情 AAOI",
      "價格／股價報酬／市值：NO_QUOTE（沒有已核准來源）；不提供目標價或預測。",
    ];
    const messages: LineOutboundMessage[] = [{ type: "text", text: lines.join("\n") }];
    assertLineMessages(messages);
    return messages;
  }
  const bubble = {
    type: "bubble", size: "mega",
    header: uiBox([
      uiBox([chip("功能導覽"), uiText("韭菜守護者 · 公開研究", "xs", T.headerMuted, { gravity: "center", flex: 1 })],
        { layout: "horizontal", spacing: "md" }),
      uiText("研究功能選單", "xl", T.headerText, { weight: "bold" }),
      uiText("不連券商｜不自動下單｜非投資建議", "xxs", T.headerMuted, { weight: "bold" }),
    ], { ...headerStyle, spacing: "md" }),
    body: uiBox([
      ...V342_RICH_MENU_ACTIONS.filter((a) => a.text !== "說明").flatMap((a) => [
        uiText(a.label, "sm", T.ink, { weight: "bold" }), footnote(a.note)]),
      divider(),
      footnote("進階指令：當輪產業分布｜產業爆發榜｜期權教學｜全球期權來源狀態｜系統狀態"),
      footnote("價格／股價報酬／市值：NO_QUOTE（沒有已核准來源）；不提供目標價或預測。"),
    ], { paddingAll: "lg", spacing: "sm", backgroundColor: T.paper }),
    footer: uiBox([
      detailsButton("每日 TOP20 榜單", "Top20"),
      detailsButton("宏觀產業分析", "宏觀產業分析"),
      detailsButton("期權與個股快查", "期權"),
      menuAction("系統狀態", "系統狀態"),
      disclosureLine(["公開研究，非投資建議", "直接輸入股票代碼（例：AAOI）查公司｜輸入「說明」看完整指令"]),
    ], { paddingAll: "lg", spacing: "sm", backgroundColor: T.paper }),
  };
  const messages: LineOutboundMessage[] = [{ type: "flex", altText: shortAltText("研究功能選單｜Top20｜宏觀產業｜期權"),
    contents: { type: "carousel", contents: [bubble] } }];
  assertLineMessages(messages);
  return messages;
}

export type V342SystemStatusSummary = {
  readonly version: string;
  readonly secStatus: string;
  readonly secGeneratedAt: string | null;
  readonly macroStatus: string;
  readonly macroAsOf: string | null;
  readonly optionsStatus: string;
  readonly optionsAsOf: string | null;
};

export function buildV342SystemStatusMessages(info: V342SystemStatusSummary, text = false): LineOutboundMessage[] {
  const secLine = info.secGeneratedAt ? `${info.secStatus}（${info.secGeneratedAt}）` : info.secStatus;
  const macroLine = info.macroAsOf ? `${info.macroStatus}（${info.macroAsOf}）` : info.macroStatus;
  const optLine = info.optionsAsOf ? `${info.optionsStatus}（${info.optionsAsOf}）` : info.optionsStatus;
  if (text) {
    const messages: LineOutboundMessage[] = [{
      type: "text",
      text: [
        `【系統狀態｜v${info.version} 公開封存模式】`,
        "模式：SEC-only 公開研究（無自由問答、無券商連線、不下單）",
        `SEC Top20：${secLine}`,
        `宏觀產業分析：${macroLine}`,
        `期權資料：${optLine}`,
        "發布時段：每日 UTC 01:00／09:00／17:00（台北 09:00／17:00／01:00）",
      ].join("\n"),
    }];
    assertLineMessages(messages);
    return messages;
  }
  const bubble = {
    type: "bubble", size: "mega",
    header: uiBox([
      uiBox([chip(`v${info.version}`), uiText("公開封存狀態", "xs", T.headerMuted, { gravity: "center", flex: 1 })],
        { layout: "horizontal", spacing: "md" }),
      uiText("系統狀態", "xl", T.headerText, { weight: "bold" }),
      uiText("無自由問答｜不連券商｜非投資建議", "xxs", T.headerMuted, { weight: "bold" }),
    ], { ...headerStyle, spacing: "md" }),
    body: uiBox([
      labelValue("SEC Top20 封存", secLine, { weight: "bold" }),
      labelValue("宏觀產業分析", macroLine),
      labelValue("期權觀測資料", optLine),
      divider(),
      labelValue("封存發布時段", "UTC 01/09/17（台北 09/17/01）"),
      disclosureLine(["僅反映目前封存快照狀態，不代表即時行情"]),
    ], { paddingAll: "lg", spacing: "sm", backgroundColor: T.paper }),
    footer: uiBox([
      detailsButton("每日 TOP20 榜單", "Top20"),
      detailsButton("宏觀產業分析", "宏觀產業分析"),
      menuAction("全球期權來源狀態", "全球期權來源狀態"),
      menuAction("回功能選單", "選單"),
    ], { paddingAll: "lg", spacing: "sm", backgroundColor: T.paper }),
  };
  const messages: LineOutboundMessage[] = [{
    type: "flex",
    altText: shortAltText(`系統狀態｜v${info.version}｜${info.secStatus}`),
    contents: { type: "carousel", contents: [bubble] },
  }];
  assertLineMessages(messages);
  return messages;
}

export const V342_COMPANY_USAGE_TEXT = "公司 SEC 分析：輸入「Top20 公司 AAOI」，或直接輸入股票代碼（例如 AAOI）。本輪原始 13 層 SEC 研究候選之外的代碼不會被補造財務；價格 NO_QUOTE，非投資建議。";
