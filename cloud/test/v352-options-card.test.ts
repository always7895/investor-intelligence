// v3.5.2 T3 M2: US option card and one-line non-US answer. Synthetic values only.
import { beforeEach, describe, expect, it, vi } from "vitest";
import { buildCoveredCallMessages, validateCoveredCallCycle } from "../src/v213/covered-call";
import { optionsUnavailableReport } from "../src/v213/options-product";
import { uncoveredReason } from "../src/v213/option-routes";
import { assertLineMessages } from "../src/line-messages";
import { hasAll, lacksAll } from "./helpers/flex-assert";
import { admitSyntheticTickers, resetAdmissionToReal } from "./synthetic-option-admission";
import { syntheticCalls } from "./synthetic-coherent-options";

vi.mock("../src/v213/public-options-admission", async importOriginal => { const real = await importOriginal<typeof import("../src/v213/public-options-admission")>(); return { ...real, admitPublicOption: vi.fn(real.admitPublicOption) }; });
beforeEach(() => { resetAdmissionToReal(); });
const mu = (dte: number): any => ({ ticker: "MU", strategy: "COVERED_CALL", expiry: dte === 1 ? "2026-10-08" : "2026-10-16", dte, spot: 668, currency: "USD", multiplier: 100, quote_basis: "delayed", timestamp: "2026-10-07T14:00:00Z", source: "Yahoo Finance option chain (unofficial, delayed)", provenance: "https://finance.yahoo.com/quote/MU/options", rights_status: "unadmitted_third_party", asof_date: "2026-10-07", weekly_week: dte === 1 ? "CURRENT" : "NEXT", ...syntheticCalls(668, dte, 677.5, 672) });
const messagesFor = (dte: number, style: "flex" | "text") => {
  admitSyntheticTickers("MU"); const valid = validateCoveredCallCycle(mu(dte))!; expect(valid).not.toBeNull();
  Object.assign(valid.suggestions[0]!, { bid: 6.12, ask: 6.32, mid: 6.22, limit_price: 6.17, premium_per_contract: 617, period_yield: 6.17 / 668, annualized_yield: 6.17 / 668 * 365 });
  const out = buildCoveredCallMessages(valid, "每週期權", style); assertLineMessages(out); return style === "text" ? out.map(m => m.type === "text" ? m.text : "").join("\n") : JSON.stringify(out);
};
describe("M2 US option card: per share, period return under 7 days", () => {
  it("MU 677.5C at 1 DTE: $6.17 per share, 0.92% for the period, per contract only as a note, no annualised figure", () => { for (const style of ["text", "flex"] as const) { const s = messagesFor(1, style); hasAll(s, ["$677.50", "+1.4%", "$6.17", "0.92%", "$617.00", "不年化", "每口", "Delta"], style); expect(s, style).not.toContain("每口權利金"); expect(s, style).not.toMatch(/(?:LIMIT|Bid情境)年化 ?\d|｜年化 \d|332/); expect(s, style).not.toContain("以至少 1 天換算"); } });
  it("from 7 days the annualised yield is shown, labelled, beside the period return", () => { for (const style of ["text", "flex"] as const) { const s = messagesFor(9, style); expect(s, style).toMatch(/期間報酬 [\d.]+%｜年化 [\d.]+%/); if (style === "flex") expect(s).toMatch(/LIMIT年化 [\d.]+%／Bid情境年化 [\d.]+%/); expect(s, style).not.toContain("不年化"); } });
});
describe("v3.5.7 C4: a market without a free chain names the exchange as a fact", () => { it("says the exchange has no free delayed single-stock option source", () => { expect(uncoveredReason({ symbol: "6501.T", market: "JAPAN", venue: "TSE" })).toContain("TSE無免費延遲個股期權報價來源"); }); });
describe("M2 non-US: one reason line, no error panel", () => {
  const reason = uncoveredReason({ symbol: "2330.TW", market: "TAIWAN", venue: "TWSE" });
  it("flex: a short body and the reason once, in the footer", () => { const out = optionsUnavailableReport("2330.TW", "monthly", reason, false, true); assertLineMessages(out); const s = JSON.stringify(out); expect(s.split(reason).length - 1).toBe(1); expect(s).toContain("原因："); lacksAll(s, ["嚴格無猜測", "Black-Scholes", "暫無每月候選報價", "維持未提供"]); expect(JSON.stringify((out[0] as any).contents.contents[0].body).length).toBeLessThan(400); });
  it("text: headline plus the reason, nothing else", () => { const t = (optionsUnavailableReport("2330.TW", "weekly", reason, true, true)[0] as { text: string }).text; expect(t).toContain(reason); expect(t.split("\n").filter(Boolean)).toHaveLength(3); expect(t).not.toContain("系統嚴格拒絕"); });
  it("the default (US failure) report is unchanged", () => { expect(JSON.stringify(optionsUnavailableReport("MU", "weekly", "封存之期權觀察未通過驗證", false))).toContain("嚴格無猜測"); });
});
