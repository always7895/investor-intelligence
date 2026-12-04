import rotationPolicy from "../../../config/industry-rotation-v1.json";
import { MACRO_PRODUCT_KEY, macroOverviewState } from "./macro-industry-product";
import type { PublicSnapshotView } from "./public-snapshot";
import { v213TimesAreFresh, type V213Top20Env } from "./top20-report";
import { validateCompanyDataReport } from "./deep-analysis";
import type { PotentialRanking } from "./potential-ranking";
import { dayUtcMs, isRecord, isUtcIso } from "./shared-kit";
const DAY_MS = 86_400_000, taipeiDate = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Taipei", year: "numeric", month: "2-digit", day: "2-digit" });
const dayNumber = (raw: unknown): number => { const d = dayUtcMs(raw); return d === null ? NaN : d / DAY_MS; }, instant = (raw: unknown): number => isUtcIso(raw) ? Date.parse(raw) : NaN;
const taipeiDayNumber = (time: number): number => { const p = taipeiDate.formatToParts(new Date(time)), g = (t: string) => p.find(v => v.type === t)!.value; return dayNumber(`${g("year")}-${g("month")}-${g("day")}`); };
export function macroCalculationDayIsFresh(raw: unknown, maxAgeDays: number, generatedAt: string, now = Date.now()): boolean {
  const day = dayNumber(raw), today = taipeiDayNumber(now), generated = instant(generatedAt);
  return Number.isFinite(day) && Number.isFinite(generated) && day <= taipeiDayNumber(generated) && day <= today && today - day <= maxAgeDays;
}
export function freshPotentialCompanyData(ranking: PotentialRanking, generatedAt: string, now = Date.now()): PotentialRanking {
  const reports = Object.fromEntries(Object.entries(ranking.reports).filter(([ticker, raw]) => { const r = validateCompanyDataReport(raw, ticker); return r && macroCalculationDayIsFresh(r.as_of, 7, generatedAt, now); }));
  return { ...ranking, reports, records: ranking.records.map(row => Object.hasOwn(reports, row.ticker) ? row : { ...row, orders: null, orders_freshness: "STALE_OR_UNVERIFIED" as const }) };
}
export async function loadFreshMacroDocument(env: V213Top20Env, view: PublicSnapshotView): Promise<Record<string, unknown> | null> {
  if (view.integrity !== "sealed") return null;
  const raw = await view.json<unknown>([MACRO_PRODUCT_KEY]), seal = await view.text(["last_successful_pipeline_timestamp"]), now = Date.now(), doc = isRecord(raw) ? raw : null;
  if (!doc || typeof doc.generated_at !== "string" || !Number.isFinite(instant(doc.generated_at)) || !Number.isFinite(instant(seal))
    || !v213TimesAreFresh(env, [seal, doc.generated_at], now) || instant(doc.generated_at) > instant(seal) + 300_000) return null;
  const basis = isRecord(doc.data_basis) ? doc.data_basis : null, ranking = isRecord(doc.potential_ranking) ? doc.potential_ranking : null;
  if (doc.potential_ranking != null && !ranking) return null;
  if (!basis) {
    const state = macroOverviewState(doc), deep = isRecord(doc.deep_analyses) ? doc.deep_analyses : null;
    return doc.data_basis == null && !ranking && (doc.deep_analyses == null || (deep && !Object.keys(deep).length))
      && state.kind === "VALID" && state.overview.qualified_count === 0 && !state.overview.industries.length ? doc : null;
  }
  const maxDays = rotationPolicy.thresholds.rotation_max_age_days;
  return !macroCalculationDayIsFresh(basis.as_of, maxDays, doc.generated_at, now) || (ranking && (ranking.as_of !== basis.as_of || !macroCalculationDayIsFresh(ranking.as_of, maxDays, doc.generated_at, now))) ? null : doc;
}
