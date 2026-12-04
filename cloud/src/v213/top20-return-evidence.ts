import { dayUtcMs, hasOwn, isFiniteNum, isRecord, isUtcIso, positiveNum } from "./shared-kit";
import type { V213Top20ReportRecord } from "./top20-report";
export interface TwoYearReturnEvidence { ticker: string; window: "two_year"; actual_start: string; actual_end: string; start_adjusted_close: number; end_adjusted_close: number; elapsed_days: number; total_return_pct: number; market_source: "yfinance"; basis: "adjusted_close"; dividend_split_semantics: "auto_adjusted"; currency?: string }
export interface ReturnEvidenceValidationResult { valid: boolean; candidateTotalReturnPct: number | null; totalReturnPct: number | null; display: string; admitted: false; rejectionReason?: string }
const REQ_KEYS = ["ticker", "window", "actual_start", "actual_end", "start_adjusted_close", "end_adjusted_close", "elapsed_days", "total_return_pct", "market_source", "basis", "dividend_split_semantics"] as const;
const ALL_KEYS = new Set<string>([...REQ_KEYS, "currency"]), daysInMonth = (y: number, m: number) => [31, (y % 4 === 0 && y % 100 !== 0) || y % 400 === 0 ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m - 1] ?? 0;
const parseDay = (s: string) => { const utcMs = dayUtcMs(s); if (utcMs === null) return null; const year = Number(s.slice(0, 4)), month = Number(s.slice(5, 7)), day = Number(s.slice(8, 10)); return year < 1900 || year > 2100 ? null : { year, month, day, utcMs }; };
const fail = (rejectionReason: string): ReturnEvidenceValidationResult => ({ valid: false, candidateTotalReturnPct: null, totalReturnPct: null, display: "UNAVAILABLE", admitted: false, rejectionReason });
export function validateTwoYearReturnCandidate(evidence: unknown, expectedTicker: string, retrievedAt?: string): ReturnEvidenceValidationResult {
  if (evidence === null || evidence === undefined) return fail("EVIDENCE_MISSING"); if (!isRecord(evidence)) return fail("EVIDENCE_NOT_OBJECT");
  if (Object.keys(evidence).some(k => !ALL_KEYS.has(k))) return fail("EXTRA_OR_TAMPERED_KEY"); if (REQ_KEYS.some(k => !hasOwn(evidence, k))) return fail("MISSING_REQUIRED_KEY");
  for (const [bad, reason] of [[typeof evidence.ticker !== "string" || evidence.ticker.toUpperCase() !== expectedTicker.toUpperCase(), "TICKER_MISMATCH"],
    [evidence.window !== "two_year", "WINDOW_NOT_TWO_YEAR"], [evidence.market_source !== "yfinance", "UNVERIFIED_SOURCE"], [evidence.basis !== "adjusted_close", "BASIS_NOT_ADJUSTED_CLOSE"],
    [evidence.dividend_split_semantics !== "auto_adjusted", "SEMANTICS_NOT_AUTO_ADJUSTED"], [evidence.currency !== undefined && evidence.currency !== "USD", "CURRENCY_MISMATCH"]] as const) if (bad) return fail(reason);
  const startP = parseDay(String(evidence.actual_start)), endP = parseDay(String(evidence.actual_end));
  if (!startP || !endP) return fail("INVALID_CALENDAR_DATE"); if (startP.utcMs >= endP.utcMs) return fail("INVALID_DATE_RANGE");
  const elapsed = Math.round((endP.utcMs - startP.utcMs) / 86400000);
  if (typeof evidence.elapsed_days !== "number" || !Number.isInteger(evidence.elapsed_days)) return fail("INVALID_ELAPSED_DAYS");
  if (evidence.elapsed_days !== elapsed) return fail("ELAPSED_DAYS_MISMATCH");
  const ty = endP.year - 2, gap = Math.round((Date.UTC(ty, endP.month - 1, Math.min(endP.day, daysInMonth(ty, endP.month))) - startP.utcMs) / 86400000);
  if (gap < 0 || gap > 7) return fail("START_OBSERVATION_GAP"); if (elapsed < 720 || elapsed > 740) return fail("ELAPSED_DAYS_OUT_OF_BOUNDS");
  const refMs = retrievedAt === undefined ? Date.now() : isUtcIso(retrievedAt) ? Date.parse(retrievedAt) : NaN;
  if (!Number.isFinite(refMs)) return fail("INVALID_RETRIEVED_AT");
  const d = new Date(refMs), retMs = Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate());
  if (endP.utcMs > retMs) return fail("FUTURE_END_DATE");
  if (retrievedAt !== undefined && Math.round((retMs - endP.utcMs) / 86400000) > 7) return fail("STALE_END_DATE");
  const sp = evidence.start_adjusted_close, ep = evidence.end_adjusted_close, tp = evidence.total_return_pct;
  if (typeof sp === "boolean" || typeof ep === "boolean") return fail("BOOLEAN_PRICES"); if (!positiveNum(sp) || !positiveNum(ep)) return fail("INVALID_PRICES");
  if (typeof tp === "boolean" || !isFiniteNum(tp) || tp < -100) return fail("INVALID_TOTAL_RETURN_PCT");
  if (Math.abs(((ep / sp) - 1) * 100 - tp) > 0.05) return fail("CALCULATION_MISMATCH");
  return { valid: true, candidateTotalReturnPct: tp, totalReturnPct: tp, display: `${tp >= 0 ? "+" : ""}${tp.toFixed(1)}%`, admitted: false };
}
export const validateTwoYearReturnEvidence = (e: unknown, expectedTicker: string, retrievedAt?: string) => validateTwoYearReturnCandidate(e, expectedTicker, retrievedAt);
export const getTwoYearTotalReturnCandidateDisplay = (record: Pick<V213Top20ReportRecord, "ticker" | "retrieved_at"> & { two_year_total_return_pct?: number | null; two_year_return_evidence?: TwoYearReturnEvidence | null }) =>
  record.two_year_return_evidence ? validateTwoYearReturnCandidate(record.two_year_return_evidence, record.ticker, record.retrieved_at).display : "UNAVAILABLE";
export const getTwoYearTotalReturnDisplay = (_record?: Pick<V213Top20ReportRecord, "ticker" | "retrieved_at"> & { two_year_total_return_pct?: number | null; two_year_return_evidence?: TwoYearReturnEvidence | null }) => "UNAVAILABLE";
