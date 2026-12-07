import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { assertLineMessages, flexToText } from "../src/line-messages";
import { buildCompanyDataReportFlex, buildMacroIndustryCardFlex, buildMacroTop5OverviewFlex, buildOrderRealizationFlex, buildPotentialRankingFlex, validateCompanyDataReport, validateMacroTop5Overview, validatePotentialRanking } from "../src/v213/macro-products";
import { parseQuery } from "../src/v213/shared-kit";
import { parseV342SecGrowth, v342SecLineAnswer } from "../src/v213/v342-sec-growth";
import { buildTop20UxBubbles, buildTop20UxMessages, customerLabel, factYoyText, hvText, ppText, reasonZh, top20Title } from "../src/v213/v352-ux";
import { NOW, REPORT, asKv, kvOf, optionsDoc, sealedStore, textOf, viewModels } from "./test-harness";

const BANNED = ["成長分", "機會分", "評分", "目標價", "EPS 情境"], banned = (m: unknown) => BANNED.filter(w => textOf(m).replaceAll("非目標價", "").includes(w));
const envOf = async (lazy: Record<string, unknown> = {}) => ({ PUBLIC_CACHE: asKv(kvOf(await sealedStore(lazy))), V342_GLOBAL_LIVE_ENABLED: "false" }) as never;
const ask = async (env: unknown, q: string) => v342SecLineAnswer(env as never, parseQuery(q));
beforeEach(() => { vi.useFakeTimers({ toFake: ["Date"] }); vi.setSystemTime(NOW); });
afterEach(() => vi.useRealTimers());

describe("sealed SEC Top20 and company answers", () => {
  it("the real sealed report parses; a tampered price or flag fails closed", () => {
    expect(parseV342SecGrowth(structuredClone(REPORT))?.ranks).toHaveLength(20);
    for (const mutate of [(r: any) => { r.ranks[0].last_price = 100; }, (r: any) => { r.published = false; }, (r: any) => { r.ranks.pop(); }]) { const r = structuredClone(REPORT); mutate(r); expect(parseV342SecGrowth(r)).toBeNull(); }
  });
  it("Top20 renders Flex from the sealed view model and text from the report; both pass LINE limits with no banned words", async () => {
    const env = await envOf(await viewModels()), flex = await ask(env, "Top20"), text = await ask(env, "Top20 文字");
    expect(Array.isArray(flex) && (flex as any)[0].type).toBe("flex"); expect(textOf(flex)).toContain("MU");
    expect(textOf(text)).toContain("SEC 財報成長 Top20"); for (const m of [flex, text]) { assertLineMessages(m as never); expect(banned(m)).toEqual([]); }
    expect(textOf(await ask(await envOf(), "Top20"))).toContain("1. MU｜年度營收 YoY");
  });
  it("company cards come from the sealed view model in any ticker case; options attach when sealed", async () => {
    const env = await envOf({ ...await viewModels(), "v213:options:v2": optionsDoc() });
    for (const q of ["Top20 公司 NVDA", "nvda", "NVDA 詳情"]) { const m = await ask(env, q) as any[]; assertLineMessages(m as never); expect(m[0].type).toBe("flex"); expect(textOf(m)).toContain("輝達"); expect(textOf(m)).toContain("每月期權"); }
    const mu = await ask(env, "mu") as any[]; expect(mu[0].type).toBe("flex"); expect(textOf(mu)).toContain("本輪期權資料未收錄 MU");
  });
  it("an evicted symbol answers with its exit day, Serenity reason and last sealed figures", async () => {
    const t = textOf(await ask(await envOf(await viewModels()), "ZZEV"));
    for (const s of ["ZZEV（合成退池公司）已於 2026-11-20 移出觀察池", "股權稀釋硬門檻未過", "嚴重稀釋否決", "最後封存名次 7", "即時公開報價暫不可用"]) expect(t).toContain(s);
  });
  it("lowercase chatter is not a symbol query; uppercase NOW is", async () => {
    const env = await envOf(await viewModels());
    for (const q of ["now", "it", "so"]) expect(await ask(env, q)).toBeNull();
    expect(await ask(env, "NOW")).not.toBeNull();
  });
});

const card = (rank: number) => ({ rank, industry_id: `ind_${rank}`, industry_name: `合成產業 ${rank} (Synthetic ${rank})`, current_state: "成員營收年增 +26.1%", outlook_12_36m: "價格年增 -3.2%", growth: { rate_pct: 26.1, units: "% YoY", period: "2026 Q2", type: "actual", publisher: "SEC", date: "2026-06-30", source_id: "sec-xbrl-frames-revenue", url: "https://example.com/growth", raw_passage: "Synthetic passage" },
  demand_drivers: ["需求 +10.0%"], supply_constraint_chokepoint: "RPO 年增 +86.3%", pricing: "PPI 年增 +45.0%", value_chain_position: "SIC 3571", beneficiaries_key_suppliers: ["A", "B"], catalysts: { m6: "下次檢查 2026-11-12", y1: "每季更新", y2: "無已公告事件" }, risks_lifecycle: "存貨年增超過營收 10 個百分點", opportunity_score: 90 - rank * 7, confidence: { data_completeness: 80, source_independence: 67, verification_status: "VERIFIED" } });
const QUOTED = `O'Brien "Ace" & Sons, Inc.`, row = (rank: number, ticker: string, name: string) => ({ rank, ticker, name, industry_name: "合成產業", phase: rank === 1 ? "COMMERCIAL_VALIDATION" : "DISCOVERY", strength: 70 - rank, revenue_yoy_pct: 25.5, rpo_yoy_pct: rank === 1 ? 68.4 : null, gross_margin_change_pp: 2.5, operating_margin_change_pp: -1.2, dilution_yoy_pct: 1.0, next_review_at: "2026-12-08" });
const report = { ticker: "SYNA", name: QUOTED, as_of: "2026-09-25", boundary: "官方資料的計算與整理；不是投資建議、價格預測或機率", phase: { phase: "COMMERCIAL_VALIDATION", next_review_at: "2026-12-08" }, kpis: [{ label: "營收年增", value: 25.5, unit: "%", signed: true }],
  sections: [{ title: "營運動能", text: "營收年增 +25.5%（合成）" }, { title: "獲利結構", text: "毛利率年增 2.5 個百分點（合成）" }, { title: "證偽條件", text: "RPO 年增降至 -10% 以下（合成）" }], source_references: [{ source: "SEC XBRL company facts", url: "https://data.sec.gov/api/xbrl/companyfacts/CIK0000000001.json" }] };

describe("macro products render valid, banned-word-free LINE messages", () => {
  it("TOP5 overview, industry card, potential ranking, order realization and company data report", () => {
    const overview = validateMacroTop5Overview({ title: "TOP5產業總覽", generated_at: "2026-11-22T19:00:00Z", horizon: "12-36M", industries: [1, 2, 3, 4, 5].map(card) }), ranking = validatePotentialRanking({ as_of: "2026-09-25", quarter: "2026 Q2", records: [row(1, "SYNA", QUOTED), row(2, "SYNB", "Synthetic SYNB Corp.")] })!, data = validateCompanyDataReport(report, "syna")!;
    expect(overview.status).toBe("ADMITTED_TOP5"); expect(ranking.records[0]!.name).toBe(QUOTED); expect(data.sections).toHaveLength(3);
    const outputs = [buildMacroTop5OverviewFlex(overview), buildMacroIndustryCardFlex(overview.industries[0]!), buildPotentialRankingFlex(ranking), buildOrderRealizationFlex(ranking), buildCompanyDataReportFlex(data, "2026-11-22T19:00:00Z")];
    for (const m of outputs) { if (typeof m !== "string") assertLineMessages(m); expect(banned(m)).toEqual([]); }
    expect(textOf(outputs[0])).toContain("合成產業 1"); expect(textOf(outputs[2])).toContain(JSON.stringify(QUOTED).slice(1, -1));
    const plain = flexToText(outputs[4] as never); expect(plain.every(x => x.type === "text")).toBe(true); expect(textOf(plain)).toContain("證偽條件");
  });
  it("invalid inputs are refused", () => {
    expect(() => validateMacroTop5Overview({ title: "x", industries: [] })).toThrow(); expect(validatePotentialRanking({ as_of: "bad", quarter: "Q", records: [] })).toBeNull();
    expect(validateCompanyDataReport({ ...report, sections: report.sections.slice(0, 2) }, "SYNA")).toBeNull(); expect(validateCompanyDataReport(report, "OTHER")).toBeNull();
  });
});

describe("v352-ux formatting", () => {
  it("HV band, fact YoY, P/S percentile, reasons, title and counter-party label", () => {
    expect(hvText(["hv", 30, 45, 100, "USD", 88, 113, "D"])).toMatch(/30.*USD/);
    expect(factYoyText([35.24, "Q", "OK"] as never)).toContain("+35.2%"); expect(factYoyText([-120, "Q", "STALE"] as never)).toContain("-120%");
    expect(ppText(42, 52)).toContain("近 52 週 42% 分位"); expect(reasonZh("__NOPE__")).toBe("原因未列"); expect(top20Title(61)).toBe("SEC 財報成長 Top20（觀察池 61 檔）");
    expect(customerLabel("Received orders from Acme Corp.", "Acme")).toBe("客戶"); expect(customerLabel("Signed with Acme", "Acme")).toBe("相對方");
  });
  it("gt20 inserts globalTop20Bubble cleanly with zero banned words, zero raw codes, and LINE Flex compliance", async () => {
    const vms = await viewModels(), raw = vms["v213:vm:top20:v1"], vm = typeof raw === "string" ? JSON.parse(raw) : structuredClone(raw) as any;
    vm.gt20 = { v: 1, asof: "2026-11-22", cov: [12000, 5000, 7000, 120, 45], mkts: { US: 16, TW: 2, HK: 1, KR: 1 }, rows: Array.from({ length: 20 }, (_, i) => [i + 1, i === 1 ? "2330.TW" : i === 2 ? "0700.HK" : i === 3 ? "000660.KS" : `CO${i + 1}`, i === 1 ? "TW" : i === 2 ? "HK" : i === 3 ? "KR" : "US", 0.45 - i * 0.01, "BOTTLENECK_THESIS", "NONE", "COMMERCIAL_VALIDATION", i === 1 ? "AI 高階載板與晶片" : "CPO 與高速光通訊"]) };
    const bubbles = buildTop20UxBubbles(vm, {}), msgs = buildTop20UxMessages(vm, {}), checkTextSizes = (n: any) => { if (!n || typeof n !== "object") return; if (n.type === "text") expect(n.width ?? n.height).toBeUndefined(); Object.values(n).forEach(checkTextSizes); };
    expect(bubbles).toHaveLength(8); assertLineMessages(msgs as never); expect(banned(msgs)).toEqual([]); checkTextSizes(bubbles);
    const t = textOf(bubbles[1]); expect(t).toContain("全球動態 Top20"); expect(t).toContain("2330.TW"); expect(t).toContain("0700.HK"); expect(t).toContain("供給瓶頸主軸"); expect(t).not.toMatch(/\b[A-Z][A-Z0-9]+_[A-Z0-9]+\b/);
  });
});
