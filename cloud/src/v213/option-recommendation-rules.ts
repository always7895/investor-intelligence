import { clampNum, dayUtcMs } from "./shared-kit";
export const WEEKLY_DTE_BUCKET: readonly [number, number] = [0, 14], MONTHLY_DTE_BUCKET: readonly [number, number] = [0, 60], MONTHLY_TARGET_DTE = 30;
export const MONTHLY_RULES = ["THIRD_FRIDAY", "HOLIDAY_SHIFT", "LATER_LISTED"] as const;
export type MonthlyRule = typeof MONTHLY_RULES[number];
export const MIN_ANNUALIZATION_DAYS = 1, SHORT_DTE_NOTICE_MAX = 2, MIDDLE_DELTA = 0.25, MIDDLE_MONEYNESS = 1.025, MAX_QUOTE_IMPLIED_SPREAD_RATIO = 0.25, DELTA_MODEL_BASES = ["QUOTE_IMPLIED", "HISTORICAL_VOL"] as const;
export type WeeklyWeek = "CURRENT" | "NEXT";
export type OptionVenue = "US" | "STOCKHOLM" | "TAIFEX";
export const EXPIRY_DAY_CLOSE_LOCAL_MINUTES: Readonly<Record<OptionVenue, number>> = { US: 16 * 60, STOCKHOLM: 17 * 60 + 30, TAIFEX: 13 * 60 + 30 }, US_SESSION_OPEN_LOCAL_MINUTES = 9 * 60 + 30;
const DAY_MS = 86_400_000, mondayIndex = (ms: number): number => (new Date(ms).getUTCDay() + 6) % 7;
export const effectiveDays = (dte: number) => Math.max(Math.trunc(dte), MIN_ANNUALIZATION_DAYS), dayMs = (iso: unknown): number | null => dayUtcMs(iso), isoDay = (ms: number): string => new Date(ms).toISOString().slice(0, 10);
function nthWeekday(y: number, m: number, wd: number, n: number): number {
  const b = Date.UTC(y, m - (n > 0 ? 1 : 0), 1) - (n > 0 ? 0 : DAY_MS), d = (((n > 0 ? wd - mondayIndex(b) : mondayIndex(b) - wd) % 7 + 7) % 7);
  return n > 0 ? b + (d + 7 * (n - 1)) * DAY_MS : b - d * DAY_MS;
}
function utcOffsetHours(nowMs: number, venue: OptionVenue): number {
  const y = new Date(nowMs).getUTCFullYear();
  if (venue === "US") return nowMs >= nthWeekday(y, 3, 6, 2) + 7 * 3_600_000 && nowMs < nthWeekday(y, 11, 6, 1) + 6 * 3_600_000 ? -4 : -5;
  return venue === "STOCKHOLM" ? (nowMs >= nthWeekday(y, 3, 6, -1) + 3_600_000 && nowMs < nthWeekday(y, 10, 6, -1) + 3_600_000 ? 2 : 1) : 8;
}
export function exchangeLocal(nowMs: number, venue: OptionVenue): { date: string; minutes: number } {
  const l = new Date(nowMs + utcOffsetHours(nowMs, venue) * 3_600_000);
  return { date: l.toISOString().slice(0, 10), minutes: l.getUTCHours() * 60 + l.getUTCMinutes() };
}
export const exchangeDate = (nowMs: number, venue: OptionVenue): string => exchangeLocal(nowMs, venue).date;
export const expiryDayOpen = (nowMs: number, venue: OptionVenue): boolean => exchangeLocal(nowMs, venue).minutes < EXPIRY_DAY_CLOSE_LOCAL_MINUTES[venue];
export const usRegularSessionOpen = (nowMs: number): boolean => { const l = exchangeLocal(nowMs, "US"); return mondayIndex(Date.parse(`${l.date}T00:00:00Z`)) < 5 && l.minutes >= US_SESSION_OPEN_LOCAL_MINUTES && l.minutes < EXPIRY_DAY_CLOSE_LOCAL_MINUTES.US; };
export const weekEndMs = (ms: number): number => ms + (6 - mondayIndex(ms)) * DAY_MS, weeklyWindowEndMs = (asOfMs: number): number => weekEndMs(asOfMs) + 7 * DAY_MS;
export const weeklyWeekFor = (expiry: string, asOf: string): WeeklyWeek | null => { const e = dayMs(expiry), a = dayMs(asOf); return e === null || a === null || e < a || e > weeklyWindowEndMs(a) ? null : e <= weekEndMs(a) ? "CURRENT" : "NEXT"; };
export function selectWeeklyExpiry(expiries: readonly string[], asOf: string, expiryDayOpenNow = true): { expiry: string; week: WeeklyWeek } | null {
  const a = dayMs(asOf); if (a === null) return null; const end = weekEndMs(a), listed = [...new Set(expiries.filter(d => dayMs(d) !== null))].sort();
  for (const day of listed) { const e = dayMs(day)!; if (e >= a && (e > a || expiryDayOpenNow) && e <= end) return { expiry: day, week: "CURRENT" }; }
  for (const day of listed) { const e = dayMs(day)!; if (e > end && e <= end + 7 * DAY_MS) return { expiry: day, week: "NEXT" }; }
  return null;
}
export const thirdFridayMs = (year: number, month: number): number => nthWeekday(year, month, 4, 3);
export function monthlyRuleConsistent(expiry: string, rule: string): boolean {
  const e = dayMs(expiry); if (e === null || !(MONTHLY_RULES as readonly string[]).includes(rule)) return false;
  const fri = thirdFridayMs(new Date(e).getUTCFullYear(), new Date(e).getUTCMonth() + 1), onFri = e === fri, shifted = e >= fri - 4 * DAY_MS && e < fri;
  return rule === "THIRD_FRIDAY" ? onFri : rule === "HOLIDAY_SHIFT" ? shifted : onFri || shifted;
}
export function selectMonthly(expiries: readonly string[], asOf: string, expiryDayOpenNow = true, verifiedMonthlyExpiries: readonly string[] = []): { expiry: string; rule: MonthlyRule } | null {
  const a = dayMs(asOf); if (a === null) return null; const listed = new Set(expiries.filter(d => dayMs(d) !== null)), start = new Date(a);
  for (let off = 0; off < 4; off++) {
    const mi = start.getUTCFullYear() * 12 + start.getUTCMonth() + off, nom = thirdFridayMs(Math.floor(mi / 12), (mi % 12) + 1);
    let exp = nom;
    for (const d of verifiedMonthlyExpiries) { const sh = dayMs(d); if (sh !== null && sh >= nom - 4 * DAY_MS && sh < nom && (exp === nom || sh > exp)) exp = sh; }
    if (exp < a || (exp === a && !expiryDayOpenNow)) continue;
    return (exp - a) / DAY_MS > MONTHLY_DTE_BUCKET[1] || !listed.has(isoDay(exp)) ? null : { expiry: isoDay(exp), rule: exp !== nom ? "HOLIDAY_SHIFT" : "THIRD_FRIDAY" };
  }
  return null;
}
export const selectMonthlyExpiry = (expiries: readonly string[], asOf: string, expiryDayOpenNow = true, verifiedMonthlyExpiries: readonly string[] = []): string | null => selectMonthly(expiries, asOf, expiryDayOpenNow, verifiedMonthlyExpiries)?.expiry ?? null;
export const shortDteNoticeZh = (dte: number): string | null => !Number.isInteger(dte) || dte < 0 || dte > SHORT_DTE_NOTICE_MAX ? null : `${dte === 0 ? "今日到期" : `距到期僅 ${dte} 天`}：年化收益以至少 1 天換算，數字被大幅放大，只供比較，不代表可持續收益。`;
export function pickMiddle<T extends { strike: number; delta?: number | null }>(candidates: readonly T[], highStrike: number, balancedStrike: number, spot: number): T | null {
  const between = candidates.filter(r => balancedStrike < r.strike && r.strike < highStrike); if (!between.length) return null;
  const everyDelta = between.every(r => r.delta !== null && r.delta !== undefined), score = (r: T) => everyDelta ? Math.abs((r.delta as number) - MIDDLE_DELTA) : Math.abs(r.strike / spot - MIDDLE_MONEYNESS);
  return between.reduce((best, r) => { const [a, b] = [score(r), score(best)]; return a < b || (a === b && r.strike > best.strike) ? r : best; });
}
export const roundTick = (value: number, tick = 0.01): number => Number((Math.floor(value / tick + 0.5 + 1e-9) * tick).toFixed(2));
export const limitMiddle = (low: number, high: number, tick = 0.01): number => { const lo = Math.min(low, high), hi = Math.max(low, high); return clampNum(roundTick((lo + hi) / 2, tick), lo, hi); };
