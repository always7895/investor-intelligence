/** Report-age bound shared with Python publisher (config/v213-top20-report-freshness-v1.json). */
import reportFreshness from "../../../config/v213-top20-report-freshness-v1.json";
import { formatTaipeiTimestamp } from "./line-formatters";
import { clampNum } from "./shared-kit";
export function v213ReportMaxAgeSeconds(): number {
  const hours = Number((reportFreshness as { report_max_age_hours?: unknown }).report_max_age_hours);
  return clampNum(Number.isFinite(hours) ? hours * 3600 : 7200, 3600, 86400);
}
export const SEAL_STALE_AFTER_MS = (8 + 1) * 3600_000;
export const dataTimeText = (generatedAt: string, now = Date.now()): string =>
  `資料時間 ${formatTaipeiTimestamp(generatedAt)}` + (now - Date.parse(generatedAt) > SEAL_STALE_AFTER_MS ? "｜舊資料：封存資料已超過一個更新週期，數字可能已過時" : "");
export function v213ReportAgeFresh(times: readonly (string | null | undefined)[], observedAt = Date.now()): boolean {
  const limit = v213ReportMaxAgeSeconds();
  return times.length > 0 && times.every(value => { const age = (observedAt - Date.parse(value ?? "")) / 1000; return Number.isFinite(age) && age >= -300 && age <= limit; });
}
