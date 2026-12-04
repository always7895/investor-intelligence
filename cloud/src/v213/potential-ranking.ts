import { assertLineMessages, type LineOutboundMessage } from "../line-messages";
import { buildCompanyDataReportFlex, buildCompanyDataReportMessages, validateCompanyDataReport, type CompanyDataReport } from "./deep-analysis";
import { LINE_THEME as T, altSummary, bubble as flexBubble, bulletRow, chip, detailsButton, disclosureLine, divider, footBox, footnote, headerStyle, kvRow, labelValue, menuAction, meter, paperBox, phaseLadder, rankBadge, rowBox, section, statTile, uiBox, uiText } from "./line-theme";
import { flexCarousel, hasOwn, inInt, isFiniteNum, isRecord, lineSafe, packText } from "./shared-kit";
type Horizon = "m6" | "m12" | "m24";
export interface OrderCoverage { readonly as_of: string; readonly form: string; readonly filed: string; readonly coverage_pct: Readonly<Record<Horizon, number | null>>; readonly floor_growth_pct: Readonly<Record<Horizon, number | null>> }
export interface PotentialRecord { readonly rank: number; readonly ticker: string; readonly name: string; readonly industry_name: string; readonly phase: string; readonly strength: number; readonly revenue_yoy_pct: number | null; readonly rpo_yoy_pct: number | null; readonly gross_margin_change_pp: number | null; readonly operating_margin_change_pp: number | null; readonly dilution_yoy_pct: number | null; readonly next_review_at: string | null; readonly orders?: OrderCoverage | null; readonly orders_freshness?: "STALE_OR_UNVERIFIED" }
export interface PotentialRanking { readonly as_of: string; readonly quarter: string; readonly records: readonly PotentialRecord[]; readonly reports: Readonly<Record<string, unknown>> }
const HORIZONS: readonly [Horizon, string][] = [["m6", "6M"], ["m12", "1Y"], ["m24", "2Y"]], PHASE_ZH: Record<string, string> = { DISCOVERY: "初現（單一來源）", EARLY_VALIDATION: "驗證中（雙來源確認）", COMMERCIAL_VALIDATION: "商業驗證（公司開始獲利）", INSTITUTIONAL_VALIDATION: "法人進場" };
const TICKER = /^[A-Z]{1,5}$/, DAY = /^\d{4}-\d{2}-\d{2}$/, optNum = (v: unknown, max = Infinity) => v === null || (isFiniteNum(v) && Math.abs(v) <= max);
function readOrders(raw: any): OrderCoverage | null {
  if (!isRecord(raw) || !DAY.test(String(raw.as_of)) || !DAY.test(String(raw.filed)) || !/^(?:10-Q|10-K)$/.test(String(raw.form))) return null;
  for (const f of ["coverage_pct", "floor_growth_pct"]) if (!isRecord(raw[f]) || !HORIZONS.every(([k]) => optNum(raw[f][k], 100_000))) return null;
  const pick = (f: string) => Object.fromEntries(HORIZONS.map(([k]) => [k, raw[f][k]])) as Record<Horizon, number | null>;
  return { as_of: raw.as_of, form: raw.form, filed: raw.filed, coverage_pct: pick("coverage_pct"), floor_growth_pct: pick("floor_growth_pct") };
}
export function validatePotentialRanking(raw: unknown): PotentialRanking | null {
  const v = raw as any; if (!isRecord(v) || !DAY.test(String(v.as_of)) || !lineSafe(v.quarter, 20) || !Array.isArray(v.records) || !v.records.length || v.records.length > 20) return null;
  const seen = new Set<string>();
  for (const [i, r] of v.records.entries()) {
    if (!r || r.rank !== i + 1 || !TICKER.test(String(r.ticker)) || seen.has(r.ticker) || !lineSafe(r.name, 200) || !lineSafe(r.industry_name, 80)
      || typeof r.phase !== "string" || !hasOwn(PHASE_ZH, r.phase) || !inInt(r.strength, 0, 100)
      || ["revenue_yoy_pct", "rpo_yoy_pct", "gross_margin_change_pp", "operating_margin_change_pp", "dilution_yoy_pct"].some(k => !optNum(r[k])) || (r.next_review_at !== null && !DAY.test(String(r.next_review_at)))) return null;
    seen.add(r.ticker);
  }
  return { as_of: v.as_of, quarter: v.quarter, records: v.records.map((r: any) => ({ ...r, orders: readOrders(r.orders), orders_freshness: undefined })), reports: isRecord(v.reports) ? v.reports : {} };
}
const pct = (v: number | null, unit = "%") => v === null ? "未申報" : `${v >= 0 ? "+" : ""}${v.toFixed(1)}${unit}`, covText = (v: number | null) => v === null ? "未揭露" : `${v < 10 ? v.toFixed(1) : v.toFixed(0)}%`;
const floorText = (c: number | null, f: number | null) => f !== null ? `營收成長下限 ${f >= 0 ? "+" : ""}${f.toFixed(1)}%` : c !== null ? "需新訂單" : "—", ORDER_UNAVAIL = "訂單計算資料已過期或無法驗證";
const withheldNotice = (r: PotentialRanking) => r.records.some(x => x.orders_freshness) ? `${ORDER_UNAVAIL}的公司已略過；其餘排名仍依本輪產業資料。` : null;
const noOrdersMsg = (r: PotentialRanking) => withheldNotice(r) ? `${ORDER_UNAVAIL}；目前沒有任一可驗證的訂單認列期間。` : "本輪潛力榜沒有任何已核驗的訂單認列期間；不以推估補足。";
function ordersSection(row: PotentialRecord) {
  const o = row.orders;
  return !o ? section("訂單實現情境 / If orders deliver", [footnote(row.orders_freshness ? ORDER_UNAVAIL : "最新 10-Q／10-K 未揭露 RPO 認列時程或期間不一致；不推估。")], "context")
    : section("訂單實現情境 / If orders deliver", [rowBox(HORIZONS.map(([k, l]) => statTile(`${l} 已簽約覆蓋`, covText(o.coverage_pct[k]), undefined, floorText(o.coverage_pct[k], o.floor_growth_pct[k])))),
      bulletRow(`已簽約訂單（RPO，${o.as_of}）依 ${o.form}（${o.filed}）揭露時程認列，對比最近一季營收 × 期間季數；覆蓋超過 100% 才有營收成長下限（未計新接訂單）。`, { color: T.subtle })], "detail");
}
const bubble = (ranking: PotentialRanking, row: PotentialRecord) => flexBubble(uiBox([
  rowBox([chip(`#${row.rank}`), uiText(`資料驅動潛力榜 · ${row.rank}/${ranking.records.length}`, "xxs", T.headerMuted, { gravity: "center", flex: 1 })], { spacing: "md" }),
  uiText(row.ticker, "3xl", T.headerText, { weight: "bold" }), uiText(row.name, "md", T.headerText, { weight: "bold" }), uiText(row.industry_name, "xxs", T.headerSubtle), uiText(`舊版准入狀態：${PHASE_ZH[row.phase]}`, "xxs", T.headerMuted, { weight: "bold" })], { ...headerStyle, spacing: "md" }),
  paperBox([section("關鍵數據 / Key data", [rowBox([statTile("營收年增", pct(row.revenue_yoy_pct)), statTile("RPO年增", pct(row.rpo_yoy_pct)), statTile("資料強度", `${row.strength}`, row.strength)])], "key"),
    section("獲利與股本 / Margins & dilution", [kvRow("毛利率年變化", pct(row.gross_margin_change_pp, " 個百分點")), kvRow("營業利益率年變化", pct(row.operating_margin_change_pp, " 個百分點")), kvRow("稀釋後股數年變化", pct(row.dilution_yoy_pct))], "detail"),
    ordersSection(row), section("舊版准入狀態 / Legacy gate", [phaseLadder(row.phase), rowBox([labelValue("資料季度", ranking.quarter), labelValue("下次檢查", row.next_review_at ?? "下一份財報")], { spacing: "md" })], "context")]),
  footBox([detailsButton(`${row.ticker} 詳細報告`, `潛力報告 ${row.ticker}`), disclosureLine([`資料計算日 ${ranking.as_of}`, "BLS、SEC XBRL、證交所與櫃買中心官方資料計算", "不是預測或投資建議"])]));
const orderHorizonIndex = (row: PotentialRecord) => { if (!row.orders) return -1; for (let i = HORIZONS.length - 1; i >= 0; i--) if (row.orders.coverage_pct[HORIZONS[i]![0]] !== null) return i; return -1; };
export const orderRealizationBasis = (row: PotentialRecord): { key: Horizon; label: string; value: number } | null => { const i = orderHorizonIndex(row); return i < 0 ? null : { key: HORIZONS[i]![0], label: HORIZONS[i]![1], value: row.orders!.coverage_pct[HORIZONS[i]![0]]! }; };
export const orderRealizationRanking = (ranking: PotentialRanking): PotentialRecord[] => ranking.records.filter(r => orderHorizonIndex(r) >= 0).sort((a, b) => { const x = orderHorizonIndex(a), y = orderHorizonIndex(b); return y - x || b.orders!.coverage_pct[HORIZONS[y]![0]]! - a.orders!.coverage_pct[HORIZONS[x]![0]]! || a.rank - b.rank; });
const disclosureLabel = (row: PotentialRecord) => { const c = row.orders!.coverage_pct; return c.m6 !== null && c.m12 !== null && c.m24 !== null ? "6M／1Y／2Y 完整揭露" : "部分期間揭露"; };
const packRankingText = (lines: string[]) => packText(lines, "\n", 4900, 5, "POTENTIAL_RANKING_LINE_TOO_LONG", "POTENTIAL_RANKING_MESSAGE_COUNT_EXCEEDED");
export function buildOrderRealizationFlex(ranking: PotentialRanking): LineOutboundMessage[] | string {
  const rows = orderRealizationRanking(ranking); if (!rows.length) return noOrdersMsg(ranking);
  const gMax = [100, 100, 100]; for (const r of rows) { const i = orderHorizonIndex(r); gMax[i] = Math.max(gMax[i]!, r.orders!.coverage_pct[HORIZONS[i]![0]]!); }
  return flexCarousel(`訂單實現排序（${rows.length} 家，依最長已揭露期間分組）`, [flexBubble(
    uiBox([rowBox([chip("訂單實現排序"), uiText(`依最長已揭露期間分組排序 · ${rows.length} 家`, "xxs", T.headerMuted, { gravity: "center", flex: 1 })], { spacing: "md" }), uiText("若訂單如期實現", "xl", T.headerText, { weight: "bold" }), uiText("可部分揭露；2Y／1Y／6M 分組，各組內按覆蓋率排序", "xxs", T.headerSubtle)], { ...headerStyle, spacing: "sm" }),
    paperBox(rows.slice(0, 10).flatMap((r, i) => {
      const o = r.orders!, basis = orderRealizationBasis(r)!, block = rowBox([rankBadge(i + 1, i === 0), uiBox([rowBox([uiText(r.ticker, "md", T.ink, { weight: "bold", flex: 0 }), uiText(r.name, "xxs", T.subtle, { gravity: "center" })]), uiText(disclosureLabel(r), "xxs", T.subtle),
        rowBox([meter(basis.value, gMax[orderHorizonIndex(r)]!, T.ink, true), uiText(`${basis.label} ${covText(basis.value)}`, "xs", T.ink, { weight: "bold", flex: 0 })], { alignItems: "center" }),
        uiText(HORIZONS.map(([k, l]) => `${l} ${covText(o.coverage_pct[k])}（${floorText(o.coverage_pct[k], o.floor_growth_pct[k])}）`).join("｜"), "xs", T.muted)], { flex: 1, spacing: "xs" })], { spacing: "md" });
      return i > 0 ? [divider(), block] : [block];
    })), footBox([...(withheldNotice(ranking) ? [footnote(withheldNotice(ranking)!)] : []), disclosureLine(["覆蓋＝已簽約訂單在期間內依揭露時程認列的營收 ÷（最近一季營收 × 期間季數）。超過 100% 的部分是營收成長下限（訂單推算），未計新接訂單", "不是預測或投資建議"]), menuAction("回潛力榜", "潛力榜")]))]);
}
export function buildOrderRealizationText(ranking: PotentialRanking): LineOutboundMessage[] | string {
  const rows = orderRealizationRanking(ranking); if (!rows.length) return noOrdersMsg(ranking);
  return packRankingText(["【訂單實現排序】部分期間准入；依最長已揭露期間（2Y／1Y／6M）分組，各組內按已簽約覆蓋率排序；不同期間不能直接比較",
    ...rows.map((r, i) => `${i + 1}. ${r.ticker} ${r.name}｜${disclosureLabel(r)}｜` + HORIZONS.map(([k, l]) => `${l} ${covText(r.orders!.coverage_pct[k])}（${floorText(r.orders!.coverage_pct[k], r.orders!.floor_growth_pct[k])}）`).join("｜")),
    ...(withheldNotice(ranking) ? [withheldNotice(ranking)!] : []), "覆蓋＝已簽約訂單在期間內認列的營收 ÷（最近一季營收 × 期間季數）；超過 100% 才有營收成長下限（訂單推算，未計新接訂單）。非預測、非投資建議。"]);
}
export function buildPotentialRankingFlex(ranking: PotentialRanking): LineOutboundMessage[] {
  const bubbles = ranking.records.map(r => bubble(ranking, r)), msgs: LineOutboundMessage[] = [];
  for (let s = 0; s < bubbles.length; s += 5) msgs.push({ type: "flex", altText: altSummary({ topic: `資料驅動潛力榜第 ${s + 1}–${Math.min(s + 5, bubbles.length)} 名（共 ${bubbles.length}）`, status: "官方資料計算，非預測", next: "點公司看詳細報告" }), contents: { type: "carousel", contents: bubbles.slice(s, s + 5) } });
  assertLineMessages(msgs); return msgs;
}
export const buildPotentialRankingText = (ranking: PotentialRanking): LineOutboundMessage[] => packRankingText([`【資料驅動潛力榜】資料季度 ${ranking.quarter}｜計算日 ${ranking.as_of}`,
  "排序：舊版准入狀態（排除擁擠、緩解、受阻；受阻可能含融資條件，不等同營運論點失效）→ 雙來源確認優先 → 公開的資料強度公式；每產業最多 5 家。非預測、非投資建議。",
  ...ranking.records.map(r => `#${r.rank} ${r.ticker} ${r.name}｜${r.industry_name}｜舊版准入狀態 ${PHASE_ZH[r.phase]}｜強度 ${r.strength}｜營收 ${pct(r.revenue_yoy_pct)}｜RPO ${pct(r.rpo_yoy_pct)}` + (r.orders ? `｜1Y 已簽約覆蓋 ${covText(r.orders.coverage_pct.m12)}` : r.orders_freshness ? `｜${ORDER_UNAVAIL}` : "")),
  "訂單實現排序：輸入「訂單實現榜」。", `詳細報告：輸入「潛力報告 代號」，例如：潛力報告 ${ranking.records[0]!.ticker}`]);
export function buildPotentialReport(ranking: PotentialRanking, ticker: string, generatedAt: string, isText = false): LineOutboundMessage[] | string {
  const sym = ticker.toUpperCase(); if (!ranking.records.some(r => r.ticker === sym)) return `「${sym}」不在本輪資料驅動潛力榜中；不以其他公司或舊資料代替。`;
  const data: CompanyDataReport | null = validateCompanyDataReport(ranking.reports[sym], sym); if (!data) return `「${sym}」的詳細報告尚未產生或未通過驗證；不以樣板文字冒充。`;
  return isText ? buildCompanyDataReportMessages(data, generatedAt) : buildCompanyDataReportFlex(data, generatedAt, ["回潛力榜", "潛力榜"]);
}