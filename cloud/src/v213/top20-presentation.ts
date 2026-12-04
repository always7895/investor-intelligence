import type { ParsedQuery } from "../core";
import { assertLineMessages, type LineOutboundMessage } from "../line-messages";
import type { FieldLocale } from "./field-labels";
import "./company-evidence-report";
import { buildTop20DeepAnalysisMessages, companyDataReportFromSealed } from "./deep-analysis";
import { pinPublicSnapshot } from "./public-snapshot";
import { LINE_THEME as T, altSummary, bubble, chip, detailsButton, disclosureLine, divider, footBox, footnote, hdrBox, headerStyle, kpiTile, labelValue, paperBox, rowBox, uiBox, uiText } from "./line-theme";
import { parseResearchProductRequest, unavailableResearchProduct } from "./research-product-request";
import { getTwoYearTotalReturnDisplay } from "./top20-return-evidence";
import { formatTaipeiTimestamp, formatVisibleMoment } from "./line-formatters";
import { legacyCompanyNameLabel } from "./verified-legacy-company-names";
import { packText, parseJson } from "./shared-kit";
import { getV213ReportReference, loadV213FreshTop20Report, parseV213BoundedTop20Report, parseV213Top20Report, v213FieldLocale, v213EvidenceWithinWindow, v213AdmissionDisclosure, V213_STALE_RECORDS_MESSAGE, v213Top20DisplayHeader, v213Top20DisplayValues, type V213Top20Env, type V213Top20Report, type V213Top20ReportRecord } from "./top20-report";
type PresentationEnv = V213Top20Env & { V213_LINE_PRESENTATION?: string };
const NOTICE = "歷史報酬，非預測；公開研究，非投資建議。 / Historical returns, not forecasts. Public research, not investment advice.";
const SCENARIO_STATUS = "6個月／1年／2年：實現、延遲及未實現訂單的價格預測／漲跌幅，尚缺逐筆訂單與估值依據；不是零成長或零風險。時程見深度化分析。";
export const companyText = (record: V213Top20ReportRecord, labels: readonly string[]) =>
  `── ${record.rank}/20 · ${record.ticker}｜原文：${record.name} ──\n中文名稱：${legacyCompanyNameLabel(record.ticker, record.name)}\n` + v213Top20DisplayValues(record).map((v, i) => `${labels[i]}：${v}`).join("\n");
export function buildV213Top20Messages(report: V213Top20Report, locale: FieldLocale = "bilingual", style: "flex" | "text" = "flex"): LineOutboundMessage[] {
  const parsed = parseV213Top20Report(report) ?? (getV213ReportReference(report) !== null ? parseV213BoundedTop20Report(report) : null); if (!parsed) throw new Error("V213_PRESENTATION_REPORT_INVALID");
  const reference = getV213ReportReference(report), labels = v213Top20DisplayHeader(locale), localTime = formatTaipeiTimestamp(report.generated_at), admission = v213AdmissionDisclosure(report, locale);
  if (style === "text") {
    const prefix = `Top20 · 七欄摘要 / Seven-field summary\n報告產生（台北）：${localTime}\n${admission}\n${NOTICE}`, chunks: string[] = []; let chunk = prefix;
    for (const r of report.records) { const block = `\n\n${companyText(r, labels)}`; if (chunk.length + block.length > 4900) { chunks.push(chunk); chunk = prefix; } if (chunk.length + block.length > 4900) throw new Error("V213_PRESENTATION_ROW_TOO_LARGE"); chunk += block; }
    chunks.push(chunk); return packText(chunks, "\n", 4900, 5, "V213_PRESENTATION_ROW_TOO_LARGE", "V213_PRESENTATION_COUNT");
  }
  const testOnly = report.records.some(r => r.test_only_admission === true), stamp = new Date(report.generated_at).toISOString();
  const disclosure = disclosureLine([testOnly ? "僅供測試展示，尚未完成正式現況驗證" : "研究候選（未完成獨立核實），公司主張未達獨立雙來源驗證",
    `資料擷取 ${report.evidence_capture_at ? formatVisibleMoment(report.evidence_capture_at) : "-"}｜報告產生 ${localTime}`,
    "歷史報酬，非預測；公開研究，非投資建議", "6個月／1年／2年情境推算尚缺逐筆訂單與估值依據，不是零成長或零風險", "完整免責與英文版：輸入「Top20 文字」"]);
  const bubbles = report.records.map(r => {
    const vals = v213Top20DisplayValues(r);
    return bubble(
      hdrBox([rowBox([chip(`#${r.rank}`), uiText("研究候選 · 七欄摘要", "xs", T.headerMuted, { gravity: "center", flex: 1 }), ...(testOnly ? [chip("測試展示", T.cycleCaution, T.cycleCautionText)] : [])], { spacing: "md" }),
        uiBox([uiText(labels[0]!, "xs", T.headerMuted), uiText(vals[0]!, "xl", T.headerText, { weight: "bold" })], { spacing: "none" }),
        uiText(`原文：${r.name}`, "lg", T.headerText, { weight: "bold" }), uiText(`中文名稱：${legacyCompanyNameLabel(r.ticker, r.name)}`, "xxs", T.headerSubtle), uiText("歷史報酬，非預測 / Not forecasts", "xxs", T.headerMuted, { weight: "bold" })], { ...headerStyle, spacing: "md" }),
      paperBox([rowBox([kpiTile("2Y 總報酬", getTwoYearTotalReturnDisplay(r)), kpiTile(labels[1]!, vals[1]!), kpiTile(labels[2]!, vals[2]!)]),
        labelValue(labels[3]!, vals[3]!, { weight: "bold" }), labelValue(labels[4]!, vals[4]!, { weight: "bold" }), divider(), labelValue(labels[5]!, vals[5]!, { weight: "bold" }), labelValue(labels[6]!, vals[6]!)]),
      footBox([...(reference ? [detailsButton(`${r.ticker} 深度化分析`, `Top20 深度化分析 ${r.ticker} ${stamp} ${reference.snapshot} ${reference.reportSha256}`)] : [footnote("詳情入口未綁定 / Unbound detail reference")]), disclosure]),
    );
  });
  const msgs: LineOutboundMessage[] = [];
  for (let s = 0; s < bubbles.length; s += 5) msgs.push({ type: "flex", altText: altSummary({ topic: `Top20 第 ${s + 1}–${Math.min(s + 5, bubbles.length)} 名七欄摘要`, status: "研究候選，歷史報酬非預測", next: "點公司查看深度化分析", date: report.generated_at }), contents: { type: "carousel", contents: bubbles.slice(s, s + 5) } });
  assertLineMessages(msgs); return msgs;
}
async function sealedReportShaMatches(env: PresentationEnv, runId: string, sha: string): Promise<boolean> {
  const raw = await env.PUBLIC_CACHE.get(`snapshot:${runId}:v213:snapshot-seal:v1`), seal = raw ? parseJson(raw) as { run_id?: unknown; objects?: Record<string, { sha256?: unknown }> } | null : null;
  return seal?.run_id === runId && seal.objects?.["v213:top20-report:latest"]?.sha256 === sha;
}
export async function v213Top20LineAnswer(env: PresentationEnv, query: ParsedQuery): Promise<LineOutboundMessage[] | string | null> {
  const req = parseResearchProductRequest(query.normalized); if (req) return unavailableResearchProduct(req);
  const detailPfx = /^top\s*20\s+(?:深度化分析|證據詳情|公司文字)(?:\s|$)/i.test(query.normalized), companyOnly = /^top\s*20\s+公司文字(?:\s|$)/i.test(query.normalized);
  const detail = /^top\s*20\s+(?:深度化分析|證據詳情|公司文字)\s+([A-Z0-9][A-Z0-9.-]{0,14})\s+(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z)\s+(legacy|s:[A-Z0-9][A-Z0-9._-]{0,127})\s+([a-f0-9]{64})$/i.exec(query.normalized);
  if (detailPfx && !detail) return "請從卡片選擇有效的公司深度化分析。";
  const result = await loadV213FreshTop20Report(env, detail ? { ...query, ticker: null, intent: "ranking", normalized: "Top20" } : query);
  if (!result || typeof result === "string") return result;
  if (detail) {
    const ref = getV213ReportReference(result), sameRun = !!ref && detail[3] === ref.snapshot;
    const resealed = !!ref && !sameRun && detail[3]!.startsWith("s:") && ref.snapshot.startsWith("s:") && await sealedReportShaMatches(env, detail[3]!.slice(2), detail[4]!.toLowerCase());
    if (!ref || detail[2] !== new Date(result.generated_at).toISOString() || detail[4]!.toLowerCase() !== ref.reportSha256 || !(sameRun || resealed)) return "Top20 已更新或內容不符，請重新取得卡片；不把另一份報告冒充舊卡片的詳情。";
    const row = result.records.find(r => r.ticker === detail[1]!.toUpperCase()); if (!row) return "該公司不在本輪 Top20 快照，沒有改用舊資料或其他公司的報告。";
    if (!(await v213EvidenceWithinWindow([{ freshAsOf: row.orders_state_as_of, retrievedAt: row.retrieved_at, evidenceClass: row.evidence_class, sealTime: result.generated_at }]))) return V213_STALE_RECORDS_MESSAGE;
    try {
      const locale = v213FieldLocale(env.V213_FIELD_LOCALE);
      if (companyOnly) { const msgs: LineOutboundMessage[] = [{ type: "text", text: `本公司七欄摘要（不是完整深度分析）\n快照產生：${formatVisibleMoment(result.generated_at)}\n${v213AdmissionDisclosure(result, locale)}\n${NOTICE}\n\n${companyText(row, v213Top20DisplayHeader(locale))}\n\n${SCENARIO_STATUS}` }]; assertLineMessages(msgs); return msgs; }
      const view = await pinPublicSnapshot(env), sealedRaw = view.integrity === "sealed" && `s:${view.runId}` === ref.snapshot ? await view.text(["v213:top20-report:latest", "v213:bottleneck-report:latest"]) : null;
      return buildTop20DeepAnalysisMessages(result, row.ticker, companyDataReportFromSealed(sealedRaw, row.ticker), env.V213_LINE_PRESENTATION === "text" ? "text" : "flex");
    } catch { return "公司深度化分析未通過來源或訊息完整性檢查，已拒絕顯示。"; }
  }
  if (!(await v213EvidenceWithinWindow(result.records.map(r => ({ freshAsOf: r.orders_state_as_of, retrievedAt: r.retrieved_at, evidenceClass: r.evidence_class, sealTime: result.generated_at }))))) return V213_STALE_RECORDS_MESSAGE;
  return buildV213Top20Messages(result, v213FieldLocale(env.V213_FIELD_LOCALE), /文字|text/i.test(query.normalized) || env.V213_LINE_PRESENTATION === "text" ? "text" : "flex");
}