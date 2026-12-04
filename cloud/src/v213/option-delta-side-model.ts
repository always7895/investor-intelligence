import type { HistoricalVolatility } from "./historical-volatility";
import { hasOwn, inRange, isFiniteNum, isRecord, positiveNum } from "./shared-kit";
export const SIDE_MODEL_SCHEMA = "STAGE1E_PER_SIDE_V1" as const, DELTA_UNCERTAINTY_TRIGGER = 0.10;
export type SideBasis = "QUOTE_IMPLIED" | "HISTORICAL_VOL" | null;
export type SideCompact = readonly [SideBasis, number, number | null];
export type SideCycleDeltaModel = string;
const RE = /^E1\|([QH-]),([0-9]{1,5}),(-|[0-9]+(?:\.[0-9]+)?)\|([QH-]),([0-9]{1,5}),(-|[0-9]+(?:\.[0-9]+)?)$/u;
const quoteOk = (leg: Record<string, unknown>) => positiveNum(leg.strike) && positiveNum(leg.bid) && positiveNum(leg.ask) && (leg.bid as number) <= (leg.ask as number);
export const isSideCycleDeltaModel = (v: unknown): v is SideCycleDeltaModel => typeof v === "string" && v.startsWith("E1|");
export function parseSideDeltaModel(value: unknown): { calls: SideCompact; puts: SideCompact } | null {
  if (typeof value !== "string" || value.length > 100) return null; const m = RE.exec(value); if (!m) return null;
  const decode = (a: string, b: string, c: string): SideCompact | null => { const basis: SideBasis = a === "H" ? "HISTORICAL_VOL" : a === "Q" ? "QUOTE_IMPLIED" : null, n = Number(b), ex = c === "-" ? null : Number(c); return !Number.isInteger(n) || n > 100000 || (ex !== null && (!positiveNum(ex) || n === 0)) ? null : [basis, n, ex]; };
  const calls = decode(m[1]!, m[2]!, m[3]!), puts = decode(m[4]!, m[5]!, m[6]!); return calls && puts ? { calls, puts } : null;
}
export const validSideCycleDeltaModel = (v: unknown, _h: HistoricalVolatility | undefined): v is SideCycleDeltaModel => parseSideDeltaModel(v) !== null;
function cdf(x: number): number {
  if (x <= -8) return 0; if (x >= 8) return 1; const mag = Math.abs(x); if (mag === 0) return 0.5;
  const sq = mag * mag; let term = mag, sum = term, corr = 0;
  for (let d = 3; ; d += 2) { term *= sq / d; const adj = term - corr, next = sum + adj; corr = (next - sum) - adj; sum = next; if (term <= sum * Number.EPSILON) break; }
  const int = Math.exp(-sq / 2) / Math.sqrt(2 * Math.PI) * sum; return Math.max(0, Math.min(1, x < 0 ? 0.5 - int : 0.5 + int));
}
function priceDelta(spot: number, strike: number, years: number, sigma: number, put: boolean): [number, number] | null {
  if (!positiveNum(spot) || !positiveNum(strike) || !positiveNum(years) || !isFiniteNum(sigma) || sigma < 0) return null;
  const disc = strike * Math.exp(-0.04 * years); if (!isFiniteNum(disc)) return null; if (sigma === 0) return [Math.max(put ? disc - spot : spot - disc, 0), 0];
  const sc = sigma * Math.sqrt(years); if (!positiveNum(sc)) return null; const d1 = (Math.log(spot) - Math.log(strike) + 0.04 * years) / sc + sc / 2, d2 = d1 - sc; if (!isFiniteNum(d1) || !isFiniteNum(d2)) return null;
  const delta = cdf(put ? -d1 : d1), price = put ? disc * cdf(-d2) - spot * cdf(-d1) : spot * cdf(d1) - disc * cdf(d2); return isFiniteNum(price) && isFiniteNum(delta) ? [Math.max(price, 0), delta] : null;
}
function inverse(price: number, spot: number, strike: number, years: number, put: boolean): number | null {
  if (!isFiniteNum(price) || price < 0 || !positiveNum(spot) || !positiveNum(strike) || !positiveNum(years)) return null;
  const min = priceDelta(spot, strike, years, 0, put)?.[0], max = put ? strike * Math.exp(-0.04 * years) : spot; if (min === undefined || !isFiniteNum(max) || price < min || price >= max) return null; if (price === min) return 0;
  let lo = 0, hi = 1; for (let n = 0; n < 1024; n++) { const hp = priceDelta(spot, strike, years, hi, put)?.[0]; if (hp === undefined) return null; if (hp >= price) break; lo = hi; hi *= 2; if (!isFiniteNum(hi)) return null; }
  for (let n = 0; n < 100; n++) { const mid = lo / 2 + hi / 2; if (mid === lo || mid === hi) break; const obs = priceDelta(spot, strike, years, mid, put)?.[0]; if (obs === undefined) return null; if (obs < price) lo = mid; else hi = mid; }
  const sigma = lo / 2 + hi / 2; return positiveNum(sigma) ? sigma : null;
}
const roundedIv = (sigma: number) => { const ts = sigma * 32; return Number.isSafeInteger(ts) && ts % 2 === 1 ? ((lo => (lo + lo % 2) / 10_000)(Math.floor(sigma * 10_000))) : Number(sigma.toFixed(4)); };
function deltaUncertainty(leg: Record<string, unknown>, spot: number, dte: number, put: boolean): number | null {
  if (!quoteOk(leg) || !positiveNum(spot) || !isFiniteNum(dte) || dte < 0) return null; const strike = Number(leg.strike), years = Math.max(dte, 1) / 365;
  const lo = inverse(Number(leg.bid), spot, strike, years, put), hi = inverse(Number(leg.ask), spot, strike, years, put); if (lo === null || hi === null || lo > hi) return null;
  const dl = priceDelta(spot, strike, years, lo, put)?.[1], dh = priceDelta(spot, strike, years, hi, put)?.[1]; return dl === undefined || dh === undefined ? null : Math.abs(dh - dl);
}
function ratio(value: number): readonly [bigint, bigint] | null {
  if (!isFiniteNum(value) || value < 0) return null; const [mantissa, expText] = value.toString().toLowerCase().split("e"), exp = expText === undefined ? 0 : Number(expText);
  if (!Number.isInteger(exp) || Math.abs(exp) > 32) return null; const [whole, frac = ""] = mantissa!.split("."); if (!/^\d+$/u.test(whole!) || !/^\d*$/u.test(frac)) return null;
  let num = BigInt(whole! + frac), places = frac.length - exp; if (places < 0) { num *= 10n ** BigInt(-places); places = 0; } return [num, 10n ** BigInt(places)];
}
export function decimalModelLimit(bid: number, ask: number, theoretical: number, buy: boolean): number | null {
  if (!positiveNum(bid) || !positiveNum(ask) || bid > ask || !isFiniteNum(theoretical) || theoretical < 0) return null;
  const b = ratio(bid), a = ratio(ask), rawModel = ratio(theoretical); if (!b || !a || !rawModel) return null;
  const scale = 1_000_000_000_000n, scaled = rawModel[0] * scale, whole = scaled / rawModel[1], rem = scaled % rawModel[1];
  const model = [whole + (2n * rem > rawModel[1] || (2n * rem === rawModel[1] && whole % 2n === 1n) ? 1n : 0n), scale] as const;
  const floorC = (n: bigint, d: bigint) => n * 100n / d, ceilC = (n: bigint, d: bigint) => (n * 100n + d - 1n) / d;
  const first = ceilC(b[0], b[1]), midNum = b[0] * a[1] + a[0] * b[1], midDen = 2n * b[1] * a[1], top = floorC(midNum, midDen); if (first > top) return null;
  const sel = model[0] * b[1] < b[0] * model[1] ? b : model[0] * midDen > midNum * model[1] ? [midNum, midDen] as const : model;
  const ticks = buy ? ceilC(sel[0], sel[1]) : floorC(sel[0], sel[1]); return Number(ticks < first ? first : ticks > top ? top : ticks) / 100;
}
export function sideModelLegConsistent(leg: Record<string, unknown>, model: SideCycleDeltaModel, history: HistoricalVolatility | undefined, spot: number, dte: number, put: boolean, band?: readonly [number, number], buy = false): boolean {
  try {
    if (!isRecord(leg) || !validSideCycleDeltaModel(model, history) || !quoteOk(leg) || !positiveNum(spot) || !isFiniteNum(dte) || dte < 0 || !inRange(leg.delta, 0, 1)) return false;
    const strike = Number(leg.strike), bid = Number(leg.bid), ask = Number(leg.ask), shown = Number(leg.delta), parsed = parseSideDeltaModel(model); if (!parsed) return false;
    const basis = (put ? parsed.puts : parsed.calls)[0], years = Math.max(dte, 1) / 365; let exact: number | null = null, sigma: number | null = null;
    if (basis === "HISTORICAL_VOL") {
      if (!history || history.observations !== 61 || !isFiniteNum(history.hv20) || history.hv20 < 0 || !isFiniteNum(history.hv60) || history.hv60 < 0 || leg.delta_basis !== "HISTORICAL_VOL" || (hasOwn(leg, "iv") && leg.iv !== null)) return false;
      const bidIv = inverse(bid, spot, strike, years, put), askIv = inverse(ask, spot, strike, years, put); if (bidIv === null || askIv === null || bidIv > askIv) return false;
      sigma = Math.min(askIv, Math.max(history.hv20, history.hv60, bidIv)); if (!positiveNum(sigma)) return false;
      const quote = priceDelta(spot, strike, years, sigma, put); exact = quote?.[1] ?? null;
      if (hasOwn(leg, "limit_price")) { if (!quote || !isFiniteNum(leg.limit_price)) return false; const exp = decimalModelLimit(bid, ask, quote[0], buy); if (exp === null || Math.abs(leg.limit_price - exp) > 1e-9 || !Number.isInteger(Math.round(leg.limit_price * 100)) || Math.abs(leg.limit_price * 100 - Math.round(leg.limit_price * 100)) > 1e-8) return false; }
    } else if (basis === "QUOTE_IMPLIED") {
      if ((deltaUncertainty(leg, spot, dte, put) ?? 0) > DELTA_UNCERTAINTY_TRIGGER || !["QUOTE_IMPLIED", "QUOTED_IV", "QUOTED"].includes(String(leg.delta_basis))) return false;
      if (leg.delta_basis === "QUOTED") { if (hasOwn(leg, "iv") && leg.iv !== null) return false; exact = leg.delta; }
      else if (leg.delta_basis === "QUOTED_IV" && !hasOwn(leg, "iv")) exact = leg.delta;
      else {
        if (leg.delta_basis === "QUOTED_IV") { if (!positiveNum(leg.iv)) return false; sigma = leg.iv; }
        else { sigma = inverse(bid / 2 + ask / 2, spot, strike, years, put); if (!positiveNum(sigma) || (hasOwn(leg, "iv") && (!isFiniteNum(leg.iv) || Math.abs(leg.iv - roundedIv(sigma)) > 0.00005 + 1e-12))) return false; }
        exact = priceDelta(spot, strike, years, sigma, put)?.[1] ?? null;
      }
    } else return false;
    if (exact === null || Math.abs(shown - exact) > 0.0005 + 1e-12) return false;
    return !band || (isFiniteNum(band[0]) && isFiniteNum(band[1]) && band[0] >= 0 && band[1] <= 1 && band[0] <= band[1] && exact >= band[0] - 1e-12 && exact <= band[1] + 1e-12);
  } catch { return false; }
}