import { HEX64_RE, dayUtcMs, hasExactKeys, hasOwn, isFiniteNum, isRecord } from "./shared-kit";
export interface HistoricalVolatility { ticker: string; currency: string; hv20: number; hv60: number; observations: 61; start_date_20: string; start_date_60: string; asof_date: string; source_url: string; source_sha256: string; price_basis: "PROVIDER_ADJUSTED_CLOSE" }
const WIRE_KEYS = new Set(["ticker", "currency", "hv20", "hv60", "observations", "start_date_20", "start_date_60", "asof_date", "source_url", "source_sha256", "price_basis"]);
const QUERY_KEYS: Record<string, true> = { period1: true, period2: true, interval: true, events: true, includeAdjustedClose: true, range: true }, DAY_MS = 86_400_000;
const calendarDay = (v: unknown): number | null => { const ms = dayUtcMs(v); return ms === null ? null : ms / DAY_MS; };
function validSourceUrl(value: unknown, ticker: string): boolean {
  if (typeof value !== "string" || /[\s\\#\u0000-\u001f\u007f]/.test(value)) return false;
  const source = /^https:\/\/query1\.finance\.yahoo\.com(?::443)?(\/[^?]*)(?:\?(.*))?$/.exec(value);
  if (!source || source[1] !== `/v8/finance/chart/${ticker}`) return false;
  const url = new URL(value); if (url.pathname !== source[1] || url.username !== "" || url.password !== "") return false;
  for (const key of url.searchParams.keys()) if (!hasOwn(QUERY_KEYS, key)) return false;
  return true;
}
export function validHistoricalVolatility(value: unknown, ticker: string, currency: string, captureDate: string): value is HistoricalVolatility {
  try {
    if (!isRecord(value) || !hasExactKeys(value, WIRE_KEYS) || !/^[A-Z0-9][A-Z0-9.\-]{0,31}$/.test(ticker) || ticker.includes("..")
      || value.ticker !== ticker || (currency !== "USD" && currency !== "SEK") || value.currency !== currency
      || value.price_basis !== "PROVIDER_ADJUSTED_CLOSE" || value.observations !== 61 || !isFiniteNum(value.hv20) || value.hv20 < 0 || !isFiniteNum(value.hv60) || value.hv60 < 0) return false;
    const capture = calendarDay(captureDate), start20 = calendarDay(value.start_date_20), start60 = calendarDay(value.start_date_60), asof = calendarDay(value.asof_date);
    if (capture === null || start20 === null || start60 === null || asof === null) return false;
    for (const day of [start20, start60, asof]) { const wd = new Date(day * DAY_MS).getUTCDay(); if (wd === 0 || wd === 6) return false; }
    const age = capture - asof;
    if (age < 1 || age > 4 || start60 >= start20 || asof - start20 < 20 || asof - start20 > 47 || asof - start60 < 60 || asof - start60 > 127) return false;
    return typeof value.source_sha256 === "string" && HEX64_RE.test(value.source_sha256) && validSourceUrl(value.source_url, ticker);
  } catch { return false; }
}
