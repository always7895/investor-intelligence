// v3.5.2 UX phase A: the synthetic sealed world of the v3.5.1 card tests, shared by the flag-OFF contract test and the preview writer.
// Tickers and SEC revenue come from the real k013 report fixture; names, quotes, estimates, metrics and events are synthetic (see MOCK_*).
import { vi } from "vitest";
import fixture from "./fixtures/v21-three-strategies.json";
import { pinPublicSnapshot } from "../src/v213/public-snapshot";
import { buildCoveredCallMessages, validateCoveredCallCycle } from "../src/v213/covered-call";
import { buildMacroTop5OverviewFlex } from "../src/v213/macro-industry-product";
import type { MacroIndustryCard } from "../src/v213/market-product-schema";
import {
  buildCompanyCardFromViewModel, buildTop20FlexFromViewModel, loadSealedCompanyViewModelFor, loadSealedTop20ViewModel,
} from "../src/v213/v345-view-models";
import { admitSyntheticTickers } from "./synthetic-option-admission";
import { sealedEnvWithViewModels, NOW } from "./v345-vm-fixture";

type Json = Record<string, any>;
export { NOW };
export const hexOf = async (v: unknown) => Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(JSON.stringify(v)))), b => b.toString(16).padStart(2, "0")).join("");

const PATH = "1633978/000119312526442758/d163169dex991.htm";
const ROW_MX = (i: number) => i % 4 === 0 ? { roic: "NO_US_GAAP_FACTS", dr: "NO_US_GAAP_FACTS", fm: "NO_US_GAAP_FACTS", r2: 41.4, pc: "NO_US_GAAP_FACTS" }
  : { roic: 22.1 + i, dr: 29.4, fm: i % 3 === 0 ? -12.5 : 44.3, r2: i % 5 === 0 ? -8.2 : 57.4, pc: 8.1 };
const CARD_MX = { roic: [80.5, "2026-09-03", "2026-10-09"], roe: [61.4, "2026-09-03", "2026-10-09"], dr: [29.4, "2026-09-03", "2026-10-09"], nde: "EBITDA_NONPOSITIVE",
  fcf: [58963000000, "2026-09-03", "2026-10-09"], fm: [-44.3, "2026-09-03", "2026-10-09"], rc: [130.3, "2026-09-03", "2026-10-09"], r2: [-8.2, "2026-11-27", "2026-11-27"], pc: "NO_PREPAYMENTS" };

/** The v3.5.1 world exactly as cloud/test/v351-p1.test.ts builds it (the flag-OFF baseline must not drift from it). */
export async function world351() {
  const probe = await sealedEnvWithViewModels({});
  const base = (await loadSealedTop20ViewModel((await pinPublicSnapshot(probe)) as any, NOW))!;
  const rowMx: Record<string, any> = {}, est: Record<string, any> = {}, bd: Record<string, string[]> = {}, mx: Record<string, any> = {};
  base.rows.forEach((r, i) => {
    rowMx[r.ticker] = ROW_MX(i);
    est[r.ticker] = { rev: [3, "USD", 1.2e9], ord: i % 2 ? null : [2, "USD", 5e8], px: i % 6 === 5 ? null : ["QUOTED", i % 3 ? 18 : -4.5] };
    if (i % 2 === 0) bd[r.ticker] = ["13F", "ATM", "MA", "ORD"].slice(0, 1 + (i % 4));
    mx[r.ticker] = CARD_MX;
  });
  const deep = { [base.rows[0]!.ticker]: { ly: ["memory", "記憶體"], ev: [["2026-11-02", "標題", PATH, 1]] } };
  const env = await sealedEnvWithViewModels({ bd, deep, extra: { rowMx, est, mx, split: true } });
  const top20 = (await loadSealedTop20ViewModel((await pinPublicSnapshot(env)) as any, NOW))!;
  return { env, top20, t: base.rows[0]!.ticker };
}

const macroCard = (rank: number): MacroIndustryCard => ({
  rank, industry_id: `ind_${rank}`, industry_name: `合成產業 ${rank} (Synthetic industry ${rank})`, current_state: "成員營收年增 +26.1%", outlook_12_36m: "價格年增 -3.2%",
  growth: { rate_pct: 26.1, units: "% YoY", period: "2026 Q2", type: "actual", publisher: "SEC", date: "2026-06-30", source_id: "sec-xbrl-frames-revenue", url: "https://example.com/growth", raw_passage: "Synthetic passage" },
  demand_drivers: ["需求 +10.0%"], supply_constraint_chokepoint: "RPO 年增 +86.3%", pricing: "PPI 年增 +45.0%", value_chain_position: "SIC 3571", beneficiaries_key_suppliers: ["A", "B"],
  catalysts: { m6: "下次檢查 2026-11-12", y1: "每季更新", y2: "無已公告事件" }, risks_lifecycle: "存貨年增超過營收 10 個百分點",
  opportunity_score: 90 - rank * 7, confidence: { data_completeness: 80, source_independence: 67, verification_status: "VERIFIED" },
});
export const macroOverview = () => ({ title: "TOP5產業總覽", generated_at: "2026-09-25T12:00:00Z", horizon: "12-36M", qualified_count: 5, shortfall: 0, status: "ADMITTED_TOP5", industries: [1, 2, 3, 4, 5].map(macroCard) }) as never;
export const macroMessages = () => buildMacroTop5OverviewFlex(macroOverview());

export function optionsCycle(): any {
  const stamp = (fixture as Json).stamp as string;
  const cycle = structuredClone((fixture as Json).cases.yahoo_monthly_full);
  admitSyntheticTickers(cycle.ticker);
  return validateCoveredCallCycle(cycle, Date.parse(stamp) + 60_000, stamp, "monthly");
}
export const optionsMessages = () => buildCoveredCallMessages(optionsCycle() as never, "每月期權", "flex");

export const fakeNow = () => { vi.useFakeTimers({ toFake: ["Date"] }); vi.setSystemTime(NOW); };

/** Every flag-OFF payload as built by the live code (no flag); `explicitOff` passes `ux: false` to the builders instead of omitting it. */
export async function offPayloads(explicitOff = false): Promise<Record<string, unknown>> {
  const { env, top20, t } = await world351();
  const got = await loadSealedCompanyViewModelFor((await pinPublicSnapshot(env)) as any, t, NOW);
  const o = explicitOff ? { ux: false as const } : {};
  return {
    Top20: buildTop20FlexFromViewModel(top20, explicitOff ? o : undefined),
    Company: buildCompanyCardFromViewModel(got!.shard, t, o),
    Macro: macroMessages(),
    Options: optionsMessages(),
  };
}
