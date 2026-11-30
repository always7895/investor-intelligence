import type { ParsedQuery } from "../core";
import { assertLineMessages, type LineOutboundMessage } from "../line-messages";
import type { FieldLocale } from "./field-labels";
import { buildCompanyEvidenceMessages } from "./company-evidence-report";
import { buildTop20DeepAnalysisMessages, companyDataReportFromSealed } from "./deep-analysis";
import { pinPublicSnapshot } from "./public-snapshot";
import { LINE_THEME as T, altSummary, chip, detailsButton, disclosureLine, divider, footnote, headerStyle, kpiTile, labelValue, uiBox, uiText } from "./line-theme";
import { parseResearchProductRequest, unavailableResearchProduct } from "./research-product-request";
import { getTwoYearTotalReturnDisplay } from "./top20-return-evidence";
import { formatTaipeiTimestamp, formatVisibleMoment } from "./line-formatters";
import { legacyCompanyNameLabel } from "./verified-legacy-company-names";
import {
  getV213ReportReference, loadV213FreshTop20Report, parseV213BoundedTop20Report, parseV213Top20Report, v213FieldLocale,
  v213EvidenceWithinWindow, v213AdmissionDisclosure, V213_STALE_RECORDS_MESSAGE,
  v213Top20DisplayHeader, v213Top20DisplayValues,
  type V213Top20Env, type V213Top20Report, type V213Top20ReportRecord,
} from "./top20-report";

type PresentationEnv = V213Top20Env & { V213_LINE_PRESENTATION?: string };
const NOTICE = "歷史報酬，非預測；公開研究，非投資建議。 / Historical returns, not forecasts. Public research, not investment advice.";
const SCENARIO_STATUS = "6個月／1年／2年：實現、延遲及未實現訂單的價格預測／漲跌幅，尚缺逐筆訂單與估值依據；不是零成長或零風險。時程見深度化分析。";
export const companyText = (record: V213Top20ReportRecord, labels: readonly string[]) =>
  `── ${record.rank}/20 · ${record.ticker}｜原文：${record.name} ──\n中文名稱：${legacyCompanyNameLabel(record.ticker, record.name)}\n` + v213Top20DisplayValues(record).map((value, i) => `${labels[i]}：${value}`).join("\n");


/** Pure presentation only. Callers retain freshness, sealed-publication and dedupe gates. */
export function buildV213Top20Messages(report: V213Top20Report, locale: FieldLocale = "bilingual", style: "flex" | "text" = "flex"): LineOutboundMessage[] {
  // Strict twenty-record contract first; sealed bottleneck-policy projections
  // (report reference bound) additionally accept 1..20 record payloads.
  const parsed = parseV213Top20Report(report) ??
    (getV213ReportReference(report) !== null ? parseV213BoundedTop20Report(report) : null);
  if (!parsed) throw new Error("V213_PRESENTATION_REPORT_INVALID");
  const reference = getV213ReportReference(report);
  const labels = v213Top20DisplayHeader(locale);
  const localTime = formatTaipeiTimestamp(report.generated_at);
  const generated = `報告產生（台北）：${localTime}`;
  // Every Top20 surface says what the rows are (test path or research candidates) and when data was captured.
  const admission = v213AdmissionDisclosure(report, locale);
  if (style === "text") {
    // Keep complete company blocks. Never truncate a row, drop a field or emit
    // only the first five messages as a seemingly complete Top20.
    const prefix = `Top20 · 七欄摘要 / Seven-field summary\n${generated}\n${admission}\n${NOTICE}`;
    const chunks: string[] = [];
    let chunk = prefix;
    for (const record of report.records) {
      const block = `\n\n${companyText(record, labels)}`;
      if (chunk.length + block.length > 4900) { chunks.push(chunk); chunk = prefix; }
      if (chunk.length + block.length > 4900) throw new Error("V213_PRESENTATION_ROW_TOO_LARGE");
      chunk += block;
    }
    chunks.push(chunk);
    const messages: LineOutboundMessage[] = chunks.map(value => ({ type: "text", text: value }));
    assertLineMessages(messages);
    return messages;
  }
  const testOnly = report.records.some(row => row.test_only_admission === true);
  // V20: the long banners (test path / research candidate, scenario status, notice) collapse into ONE disclosure line;
  // the full text stays one tap away in the company text message (`Top20 公司文字 ...`). The seven label/value pairs are
  // the external presentation contract (inspectSevenFieldFlex): verbatim, unclipped, each label once, value right after.
  const disclosure = disclosureLine([
    testOnly ? "僅供測試展示，尚未完成正式現況驗證" : "研究候選（未完成獨立核實），公司主張未達獨立雙來源驗證",
    `資料擷取 ${report.evidence_capture_at ? formatVisibleMoment(report.evidence_capture_at) : "-"}｜報告產生 ${localTime}`,
    "歷史報酬，非預測；公開研究，非投資建議",
    "6個月／1年／2年情境推算尚缺逐筆訂單與估值依據，不是零成長或零風險",
    "完整免責與英文版：輸入「Top20 文字」",
  ]);
  const bubbles = report.records.map(record => {
    const values = v213Top20DisplayValues(record);
    const stamp = new Date(report.generated_at).toISOString();
    return {
      type: "bubble", size: "mega",
      header: uiBox([
        uiBox([
          chip(`#${record.rank}`),
          uiText("研究候選 · 七欄摘要", "xs", T.headerMuted, { gravity: "center", flex: 1 }),
          ...(testOnly ? [chip("測試展示", T.cycleCaution, T.cycleCautionText)] : []),
        ], { layout: "horizontal", spacing: "md" }),
        uiBox([
          uiText(labels[0]!, "xs", T.headerMuted),
          uiText(values[0]!, "xl", T.headerText, { weight: "bold" }),
        ], { spacing: "none" }),
        uiText(`原文：${record.name}`, "lg", T.headerText, { weight: "bold" }),
        uiText(`中文名稱：${legacyCompanyNameLabel(record.ticker, record.name)}`, "xxs", T.headerSubtle),
        uiText("歷史報酬，非預測 / Not forecasts", "xxs", T.headerMuted, { weight: "bold" }),
      ], { ...headerStyle, spacing: "md" }),
      body: uiBox([
        uiBox([
          kpiTile("2Y 總報酬", getTwoYearTotalReturnDisplay(record)),
          kpiTile(labels[1]!, values[1]!),
          kpiTile(labels[2]!, values[2]!),
        ], { layout: "horizontal", spacing: "sm" }),
        labelValue(labels[3]!, values[3]!, { weight: "bold" }),
        labelValue(labels[4]!, values[4]!, { weight: "bold" }),
        divider(),
        labelValue(labels[5]!, values[5]!, { weight: "bold" }),
        labelValue(labels[6]!, values[6]!),
      ], { paddingAll: "lg", spacing: "md", backgroundColor: T.paper }),
      footer: uiBox([
        ...(reference ? [
          detailsButton(`${record.ticker} 深度化分析`, `Top20 深度化分析 ${record.ticker} ${stamp} ${reference.snapshot} ${reference.reportSha256}`),
        ] : [footnote("詳情入口未綁定 / Unbound detail reference")]),
        disclosure,
      ], { paddingAll: "lg", spacing: "sm", backgroundColor: T.paper }),
    };
  });
  const messages: LineOutboundMessage[] = [];
  for (let start = 0; start < bubbles.length; start += 5) {
    const end = Math.min(start + 5, bubbles.length);
    messages.push({ type: "flex", altText: altSummary({ topic: `Top20 第 ${start + 1}–${end} 名七欄摘要`,
      status: "研究候選，歷史報酬非預測", next: "點公司查看深度化分析", date: report.generated_at }),
      contents: { type: "carousel", contents: bubbles.slice(start, start + 5) } });
  }
  assertLineMessages(messages);
  return messages;
}

/** The card's run is a sealed snapshot whose sealed seven-field report has exactly this SHA. */
async function sealedReportShaMatches(env: PresentationEnv, runId: string, sha: string): Promise<boolean> {
  try {
    const raw = await env.PUBLIC_CACHE.get(`snapshot:${runId}:v213:snapshot-seal:v1`);
    const seal = raw ? JSON.parse(raw) as { run_id?: unknown; objects?: Record<string, { sha256?: unknown }> } : null;
    return seal?.run_id === runId && seal.objects?.["v213:top20-report:latest"]?.sha256 === sha;
  } catch {
    return false;
  }
}

export async function v213Top20LineAnswer(env: PresentationEnv, query: ParsedQuery): Promise<LineOutboundMessage[] | string | null> {
  const requested = parseResearchProductRequest(query.normalized);
  if (requested) return unavailableResearchProduct(requested);
  const detailPrefix = /^top\s*20\s+(?:深度化分析|證據詳情|公司文字)(?:\s|$)/i.test(query.normalized);
  const companyOnly = /^top\s*20\s+公司文字(?:\s|$)/i.test(query.normalized);
  const detail = /^top\s*20\s+(?:深度化分析|證據詳情|公司文字)\s+([A-Z0-9][A-Z0-9.-]{0,14})\s+(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z)\s+(legacy|s:[A-Z0-9][A-Z0-9._-]{0,127})\s+([a-f0-9]{64})$/i.exec(query.normalized);
  if (detailPrefix && !detail) return "請從卡片選擇有效的公司深度化分析。";
  const result = await loadV213FreshTop20Report(env, detail ? { ...query, ticker: null, intent: "ranking", normalized: "Top20" } : query);
  if (!result || typeof result === "string") return result;
  if (detail) {
    const reference = getV213ReportReference(result);
    // Hourly re-seals carry the same report bytes under a new run id: a card from an earlier run stays valid only
    // when that run is a real sealed snapshot whose sealed report has exactly the card's SHA (and the current
    // report has the same SHA and generation time). A forged or unsealed run id, or different bytes, still refuse.
    const sameRun = !!reference && detail[3] === reference.snapshot;
    const resealed = !!reference && !sameRun && detail[3]!.startsWith("s:") && reference.snapshot.startsWith("s:")
      && await sealedReportShaMatches(env, detail[3]!.slice(2), detail[4]!.toLowerCase());
    if (!reference || detail[2] !== new Date(result.generated_at).toISOString() || detail[4]!.toLowerCase() !== reference.reportSha256
        || !(sameRun || resealed)) return "Top20 已更新或內容不符，請重新取得卡片；不把另一份報告冒充舊卡片的詳情。";
    const row = result.records.find(record => record.ticker === detail[1]!.toUpperCase());
    if (!row) return "該公司不在本輪 Top20 快照，沒有改用舊資料或其他公司的報告。";
    if (!(await v213EvidenceWithinWindow([{ freshAsOf: row.orders_state_as_of, retrievedAt: row.retrieved_at, evidenceClass: row.evidence_class, sealTime: result.generated_at }]))) return V213_STALE_RECORDS_MESSAGE;
    try {
      if (companyOnly) {
        const messages: LineOutboundMessage[] = [{ type: "text", text:
          `本公司七欄摘要（不是完整深度分析）\n快照產生：${formatVisibleMoment(result.generated_at)}\n${v213AdmissionDisclosure(result, v213FieldLocale(env.V213_FIELD_LOCALE))}\n${NOTICE}\n\n${companyText(row, v213Top20DisplayHeader(v213FieldLocale(env.V213_FIELD_LOCALE)))}\n\n${SCENARIO_STATUS}` }];
        assertLineMessages(messages);
        return messages;
      }
      // The data report must come from the very snapshot the card referenced.
      const view = await pinPublicSnapshot(env);
      const sealedRaw = view.integrity === "sealed" && `s:${view.runId}` === reference.snapshot
        ? await view.text(["v213:top20-report:latest", "v213:bottleneck-report:latest"]) : null;
      return buildTop20DeepAnalysisMessages(result, row.ticker, companyDataReportFromSealed(sealedRaw, row.ticker),
        env.V213_LINE_PRESENTATION === "text" ? "text" : "flex");
    } catch { return "公司深度化分析未通過來源或訊息完整性檢查，已拒絕顯示。"; }
  }
  if (!(await v213EvidenceWithinWindow(result.records.map(row => ({ freshAsOf: row.orders_state_as_of, retrievedAt: row.retrieved_at, evidenceClass: row.evidence_class, sealTime: result.generated_at }))))) return V213_STALE_RECORDS_MESSAGE;
  const style = /文字|text/i.test(query.normalized) || env.V213_LINE_PRESENTATION === "text" ? "text" : "flex";
  return buildV213Top20Messages(result, v213FieldLocale(env.V213_FIELD_LOCALE), style);
}
