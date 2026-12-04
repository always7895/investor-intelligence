import { taipeiDateTime } from "./shared-kit";
const CURRENCY: Readonly<Record<string, string>> = Object.freeze({ USD: "US$", TWD: "NT$", NTD: "NT$", JPY: "¥", HKD: "HK$", KRW: "₩", EUR: "€", GBP: "£" });
const finite = (v: number): boolean => Number.isFinite(v), fixed = (n: number, d: number): string => n.toLocaleString("en-US", { useGrouping: true, minimumFractionDigits: d, maximumFractionDigits: d });
export const formatCount = (n: number): string => !finite(n) ? "未提供" : Number.isInteger(n) && Math.abs(n) >= 10000 ? fixed(n, 0) : String(n);
export function formatPercent(n: number, ratio = false, signed = true): string {
  if (!finite(n)) return "未提供"; const pct = ratio ? n * 100 : n, d = Object.is(pct, -0) ? 0 : pct;
  return `${signed && d >= 0 ? "+" : ""}${fixed(d, Math.abs(d) < 10 ? 1 : 0)}%`;
}
export function formatCurrency(n: number, currency = "USD", decimals = 2): string {
  if (!finite(n)) return "未提供";
  const p = CURRENCY[currency.toUpperCase()] ?? `${currency} `, a = Math.abs(n), div = a >= 1e8 ? 1e8 : a >= 1e4 ? 1e4 : 1, sfx = div === 1e8 ? "億" : div === 1e4 ? "萬" : "";
  return `${p}${fixed(n / div, div === 1 ? decimals : (n / div % 1 === 0 ? 0 : 1))}${sfx}`;
}
export function formatQuotePrice(n: number, currency = "USD"): string {
  if (!finite(n)) return "未提供"; const d = currency.toUpperCase() === "JPY" || currency.toUpperCase() === "KRW" ? 0 : 2;
  return fixed(Math.abs(n) < 0.5 * 10 ** -d ? 0 : n, d);
}
export function formatDate(value: string | number | Date | null | undefined): string {
  if (value == null || value === "") return "日期未揭露";
  const raw = value instanceof Date ? (Number.isFinite(value.getTime()) ? value.toISOString().slice(0, 10) : "") : String(value), c = /^\d{4}-\d{2}-\d{2}/.exec(raw)?.[0];
  return c && Number.isFinite(Date.parse(c + "T00:00:00Z")) && new Date(c + "T00:00:00Z").toISOString().slice(0, 10) === c ? c : "日期未揭露";
}
export function formatTaipeiTimestamp(value: string | number | Date | null | undefined): string {
  if (value == null || value === "") return "時間未知";
  const d = value instanceof Date ? value : new Date(value); if (!Number.isFinite(d.getTime())) return "時間未知";
  const dt = taipeiDateTime(d.getTime()); return `${dt.slice(5, 16)}（台北）`;
}
export const formatVisibleMoment = (value: string | null | undefined): string =>
  !value ? "時間未知" : value.replace(/\b\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})\b/g, formatTaipeiTimestamp);
