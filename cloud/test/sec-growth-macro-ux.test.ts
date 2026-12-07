import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { assertLineMessages, flexToText } from "../src/line-messages";
import { buildCompanyDataReportFlex, buildMacroDeepAnalysisFlex, buildMacroIndustryCardFlex, buildMacroTop5OverviewFlex, buildOrderRealizationFlex, buildPotentialRankingFlex, validateCompanyDataReport, validateMacroTop5Overview, validatePotentialRanking } from "../src/v213/macro-products";
import { parseQuery } from "../src/v213/shared-kit";
import { EVICT_REASON_ZH, parseV342SecGrowth, v342BareTickerToken, v342SecLineAnswer } from "../src/v213/v342-sec-growth";
import { withNote } from "../src/v213/v348-lookup";
import { buildCompanyCardFromViewModel, buildTop20UxBubbles, buildTop20UxMessages, customerLabel, factYoyText, hvText, ppText, reasonZh, top20Title } from "../src/v213/v352-ux";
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

const nodes = (n: any, out: any[] = []): any[] => { if (n && typeof n === "object") { out.push(n); Object.values(n).forEach(v => nodes(v, out)); } return out; };
describe("Wave 1 C2: LINE mobile UX", () => {
  it("global Top20: all 20 rows open the company report; no text node carries width/height", async () => {
    const vm = structuredClone((await viewModels())["v213:vm:top20:v1"]) as any; vm.gt20 = { v: 1, asof: "2026-11-22", cov: [12000, 5000, 7000, 120, 45], mkts: { US: 19, TW: 1 }, rows: Array.from({ length: 20 }, (_, i) => [i + 1, i ? `CO${i + 1}` : "00919.TW", i ? "US" : "TW", 0.3, "HYBRID", "NONE", "DISCOVERY", "細分產業"]) };
    const b = buildTop20UxBubbles(vm, {})[1], acts = nodes(b).filter(n => n.type === "box" && n.action).map(n => n.action);
    expect(acts).toHaveLength(20); expect(acts[0]).toEqual({ type: "message", label: "完整報告", text: "Top20 公司 00919.TW" }); expect(acts.every((a, i) => a.text === `Top20 公司 ${i ? `CO${i + 1}` : "00919.TW"}`)).toBe(true);
    expect(textOf(b)).toContain("點任一列看該公司完整報告"); expect(nodes(b).filter(n => n.type === "text" && ("width" in n || "height" in n))).toEqual([]); assertLineMessages(buildTop20UxMessages(vm, {}) as never);
  });
  it("company card: a non-US name outside Top20 shows the global watch pool, not missing SEC filings; a US one keeps the SEC wording", async () => {
    const shard = structuredClone((await viewModels())["v213:vm:company:v1"]) as any, base = Object.values(shard.cards).find((c: any) => c.rank === null) as any;
    for (const t of ["SIVE.ST", "ZZUS"]) shard.cards[t] = { ...base, ticker: t, state: "SEC_IDENTITY_NO_BOUND_ANNUAL_FACTS", rank: null, has_option_card: false, option_shard: null };
    const nonUs = textOf(buildCompanyCardFromViewModel(shard, "SIVE.ST")), us = textOf(buildCompanyCardFromViewModel(shard, "ZZUS"));
    for (const s of ["全球觀察池", "非美股標的：以當地與公開財報呈現，缺項標明原因，不代表零成長。"]) expect(nonUs).toContain(s); for (const s of ["未入 Top20", "缺兩期年度財報（SEC）"]) { expect(nonUs).not.toContain(s); expect(us).toContain(s); }
    shard.cards["BRK.B"] = { ...shard.cards.ZZUS, ticker: "BRK.B" }; const cls = textOf(buildCompanyCardFromViewModel(shard, "BRK.B")); // a US share class is not a foreign listing
    expect(cls).toContain("未入 Top20"); for (const s of ["全球觀察池", "非美股：當地財報缺項"]) expect(cls).not.toContain(s); expect(v342BareTickerToken("AI")).toBe("AI"); expect(v342BareTickerToken("ai")).toBeNull();
  });
  it("withNote keeps a bubble under 28 KB: an oversized card gets the note as its own text message", () => {
    const flex = (n: number) => ({ type: "flex", altText: "x", contents: { type: "carousel", contents: [{ type: "bubble", body: { type: "box", layout: "vertical", contents: [{ type: "text", text: "a".repeat(n) }] } }] } }) as any;
    expect(withNote([flex(27_990)], "註記")).toEqual([{ type: "text", text: "註記" }, flex(27_990)]); const small = withNote([flex(10)], "註記") as any[]; expect(small).toHaveLength(1); expect(small[0].contents.contents[0].body.contents[0]).toMatchObject({ type: "text", text: "註記" });
    expect(withNote(Array.from({ length: 5 }, () => flex(27_990)), "註記")).toHaveLength(5);
  });
  it("deepBubble over 28 KB drops extra events and rest lines, appends the trim note, stays LINE-valid with no width/height on text", async () => {
    const shard = structuredClone((await viewModels())["v213:vm:company:v1"]) as any, [t, base] = Object.entries(shard.cards)[0] as [string, any]; shard.cards[t] = { ...base, dc: { ly: ["L1", "瓶頸層說明".repeat(2_400)] } };
    const m = buildCompanyCardFromViewModel(shard, t) as any[], c = m[0].contents, b = c.type === "carousel" ? c.contents[0] : c; assertLineMessages(m as never);
    expect(new TextEncoder().encode(JSON.stringify(b)).length).toBeLessThanOrEqual(28_000); expect(textOf(m)).toContain("（部分事件與附註因 LINE 訊息大小上限省略）"); expect(textOf(m)).not.toContain("瓶頸層說明瓶頸層說明"); expect(nodes(m).filter(n => n.type === "text" && ("width" in n || "height" in n))).toEqual([]);
  });
  it("EVICT_REASON_ZH: every code translates to CJK with no raw UPPER_SNAKE, including the v6 Serenity exits", () => {
    for (const k of ["CYCLICAL_PEAK_TRAP", "CYCLICAL_PEAK_MARGIN_HIGH", "BASE_EFFECT_2Y_STACK", "CAPEX_BLOAT_LOW_IROIC", "INTEREST_COVERAGE_DISTRESS", "INTEREST_COVERAGE_DISTRESSED", "DILUTION_BLOCK", "UNAVAILABLE"]) expect(EVICT_REASON_ZH[k], k).toMatch(/[一-鿿]/);
    for (const [k, v] of Object.entries(EVICT_REASON_ZH)) { expect(v, k).toMatch(/[一-鿿]/); expect(v, k).not.toMatch(/[A-Z0-9]+_[A-Z0-9]/); }
  });
  it("macro: overview rows open their industry card; https source proofs become uri links, others stay plain text", () => {
    const overview = validateMacroTop5Overview({ title: "TOP5產業總覽", generated_at: "2026-11-22T19:00:00Z", horizon: "12-36M", industries: [1, 2, 3, 4, 5].map(card) }), acts = nodes(buildMacroTop5OverviewFlex(overview)[0]).filter(n => n.type === "box" && n.action?.text?.startsWith("宏觀產業 卡片 ")).map(n => n.action.text);
    expect(acts).toEqual(expect.arrayContaining([1, 2, 3, 4, 5].map(r => `宏觀產業 卡片 ind_${r}`)));
    const deep = buildMacroDeepAnalysisFlex({ industry_id: "ind_1", industry_name: "合成產業 1", demand: "d", supply: "s", bottleneck: "b", pricing: "p", capex: "c", competition: "c", beneficiaries: ["A"], catalysts: { m6: "a", y1: "b", y2: "c" }, risks: ["r"], killers: ["k"], source_references: [{ source: "SEC", url: "https://data.sec.gov/x.json" }, { source: "BLS", url: "not-a-url" }] } as never), links = nodes(deep).filter(n => n.type === "text" && n.action);
    assertLineMessages(deep); expect(links.map(n => n.action)).toEqual([{ type: "uri", label: "開啟來源", uri: "https://data.sec.gov/x.json" }]); expect(textOf(deep)).toContain("not-a-url");
  });
});
