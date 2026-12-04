import type { CoveredCallCycle, CoveredCallSuggestion, StrategyLeg, DeltaModel } from "../src/v213/covered-call";

function normalCdf(x: number): number {
  if (x <= -8) return 0; if (x >= 8) return 1;
  const steps = 512, width = Math.abs(x) / steps; let sum = 1 + Math.exp(-x * x / 2);
  for (let i = 1; i < steps; i++) sum += (i % 2 === 0 ? 2 : 4) * Math.exp(-((i * width) ** 2) / 2);
  return 0.5 + Math.sign(x) * width * sum / (3 * Math.sqrt(2 * Math.PI));
}
function syntheticGreeks(spot: number, strike: number, dte: number, sigma: number, put = false) {
  const years = Math.max(dte, 1) / 365, vol = sigma * Math.sqrt(years), d1 = (Math.log(spot / strike) + (0.04 + sigma * sigma / 2) * years) / vol, d2 = d1 - vol, disc = strike * Math.exp(-0.04 * years);
  return put ? { delta: normalCdf(-d1), price: disc * normalCdf(-d2) - spot * normalCdf(-d1) } : { delta: normalCdf(d1), price: spot * normalCdf(d1) - disc * normalCdf(d2) };
}
interface QuoteSpec { strike: number; put: boolean; bid: number; ask: number }
function syntheticIv(price: number, spot: number, strike: number, dte: number, put: boolean): number {
  let low = 0, high = 1; while (syntheticGreeks(spot, strike, dte, high, put).price < price) high *= 2;
  for (let i = 0; i < 64; i++) { const mid = (low + high) / 2; if (syntheticGreeks(spot, strike, dte, mid, put).price < price) low = mid; else high = mid; }
  return (low + high) / 2;
}
function book(spot: number, dte: number, sigma: number, legs: { strike: number; put: boolean }[]) {
  const quotes: QuoteSpec[] = legs.map(leg => { const price = syntheticGreeks(spot, leg.strike, dte, sigma, leg.put).price, bid = Math.floor(price * 9800) / 10_000, ask = Math.ceil(price * 10200) / 10_000; if (bid <= 0 || (ask - bid) / ((bid + ask) / 2) > 0.25) throw new Error("Synthetic option price too small for a tight four-decimal book"); return { ...leg, bid, ask }; });
  const iv_bid = Math.max(...quotes.map(l => syntheticIv(l.bid, spot, l.strike, dte, l.put))), iv_ask = Math.min(...quotes.map(l => syntheticIv(l.ask, spot, l.strike, dte, l.put)));
  if (iv_bid > iv_ask) throw new Error("Synthetic option cohort has no common IV interval");
  return { quotes, delta_model: { basis: "QUOTE_IMPLIED", iv_bid, iv_ask, sigma: (iv_bid + iv_ask) / 2 } satisfies DeltaModel };
}
const quoteLimit = (bid: number, ask: number, buy = false) => { const mid = (bid + ask) / 2; return buy ? Math.min(ask, Math.max(mid, Math.round((mid + ask) * 50) / 100)) : Math.max(bid, Math.min(mid, Math.round((bid + mid) * 50) / 100)); };
function callItem(role: CoveredCallSuggestion["role"], { strike, bid, ask }: QuoteSpec, spot: number, dte: number): CoveredCallSuggestion {
  const limit = quoteLimit(bid, ask), mid = (bid + ask) / 2, ownSigma = syntheticIv(mid, spot, strike, dte, false);
  return { role, strike, bid, ask, mid, limit_price: limit, premium_per_contract: Math.round(limit * 10_000) / 100, period_yield: limit / spot, annualized_yield: limit / spot * 365 / Math.max(dte, 1), upside_to_strike: strike / spot - 1, delta: syntheticGreeks(spot, strike, dte, ownSigma).delta, delta_basis: "QUOTE_IMPLIED", iv: Number(ownSigma.toFixed(4)), oi: 1200, volume: 300, spread_pct: (ask - bid) / mid };
}
export function syntheticCalls(spot: number, dte: number, highStrike: number, balancedStrike?: number, middleStrike?: number) {
  const years = Math.max(dte, 1) / 365, sigma = (Math.sqrt(1.21 + 2 * (Math.log(highStrike / spot) - 0.04 * years)) - 1.1) / Math.sqrt(years);
  const strikes = [highStrike, ...(balancedStrike === undefined ? [] : [balancedStrike]), ...(middleStrike === undefined ? [] : [middleStrike])], { quotes } = book(spot, dte, sigma, strikes.map(strike => ({ strike, put: false }))), suggestions = [callItem("HIGH_STRIKE", quotes[0]!, spot, dte)];
  if (balancedStrike !== undefined) suggestions.push(callItem("BALANCED", quotes[1]!, spot, dte));
  const middle_suggestion = middleStrike === undefined ? undefined : callItem("MIDDLE", quotes.at(-1)!, spot, dte);
  return { delta_model: "E1|Q,0,-|-,0,-", suggestions, ...(middle_suggestion ? { middle_suggestion } : {}) };
}
export function repriceSyntheticCycle(cycle: CoveredCallCycle, dte: number): void {
  const existing = cycle.delta_model, first = cycle.suggestions[0];
  if (!existing || (typeof existing === "string" ? !existing.startsWith("E1|Q,") || existing.includes("|H,") : existing.basis !== "QUOTE_IMPLIED")) throw new Error("Expected a synthetic tight-book model");
  if (!first || first.ask === null) throw new Error("Synthetic retime requires a two-sided source-backed call");
  const sourceSigma = typeof existing === "string" ? (first.iv && first.iv > 0 ? first.iv : syntheticIv((first.bid + first.ask) / 2, cycle.spot, first.strike, cycle.dte, false)) : existing.sigma;
  const sigma = sourceSigma * Math.sqrt(Math.max(cycle.dte, 1) / Math.max(dte, 1)), csp = cycle.strategies?.csp, collar = cycle.strategies?.collar;
  const legs: { leg: StrategyLeg | CoveredCallSuggestion; put: boolean; buy: boolean }[] = [...cycle.suggestions, ...(cycle.middle_suggestion ? [cycle.middle_suggestion] : [])].map(leg => ({ leg, put: false, buy: false }));
  if (csp && "suggestions" in csp) for (const leg of csp.suggestions) legs.push({ leg, put: true, buy: false });
  if (collar && "items" in collar) { legs.push({ leg: collar.put, put: true, buy: true }); for (const item of collar.items) legs.push({ leg: item.call, put: false, buy: false }); }
  const { quotes, delta_model } = book(cycle.spot, dte, sigma, legs.map(({ leg, put }) => ({ strike: leg.strike, put }))), sideScoped = typeof existing === "string";
  cycle.dte = dte; cycle.delta_model = sideScoped ? `E1|Q,0,-|${legs.some(i => i.put) ? "Q" : "-"},0,-` : delta_model;
  legs.forEach(({ leg, put, buy }, i) => {
    const q = quotes[i]!, sel = sideScoped ? syntheticIv((q.bid + q.ask) / 2, cycle.spot, q.strike, dte, put) : delta_model.sigma;
    Object.assign(leg, { bid: q.bid, ask: q.ask, limit_price: quoteLimit(q.bid, q.ask, buy), delta: syntheticGreeks(cycle.spot, leg.strike, dte, sel, put).delta, delta_basis: sideScoped ? "QUOTE_IMPLIED" : delta_model.basis });
    if ("iv" in leg) Object.assign(leg, callItem(leg.role, q, cycle.spot, dte));
  });
  if (csp && "suggestions" in csp) for (const item of csp.suggestions) Object.assign(item, { premium_per_contract: Math.round(item.limit_price * 10_000) / 100, cash_required: item.strike * 100, annualized_yield: item.limit_price / item.strike * 365 / Math.max(dte, 1), breakeven: item.strike - item.limit_price, downside_buffer: 1 - item.strike / cycle.spot });
  if (collar && "items" in collar) for (const item of collar.items) { const net = item.call.limit_price - collar.put.limit_price; Object.assign(item, { net_premium_per_share: net, max_loss_per_share: cycle.spot - collar.put.strike - net, max_gain_per_share: item.call.strike - cycle.spot + net, break_even: cycle.spot - net, worst_case_net_per_share: item.call.bid - collar.put.ask }); }
}
