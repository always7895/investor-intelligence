// v3.5.7 (S24) no-blank fields on the V352_UX path: N1..N9 and validators.
import { beforeEach, afterEach, describe, expect, it, vi } from "vitest";
import { cleanCardMx, cleanRowMx } from "../src/v213/v351-metrics";
import { buildCompanyCardFromViewModel, buildTop20FlexFromViewModel, parseEstimateLadders, parseV345Top20ViewModel } from "../src/v213/v345-view-models";
import { resetAdmissionToReal } from "./synthetic-option-admission";
import { fakeNow } from "./v352-world";
import { uxWorld } from "./v352-ux-world";
import { bubblesOf, bytesOf, findBannedWords as banned, hasAll, lacksAll, type JsonDoc as Json, nodesOf as nodes, textsOf as texts } from "./helpers/flex-assert";

vi.mock("../src/v213/public-options-admission", async importOriginal => { const real = await importOriginal<typeof import("../src/v213/public-options-admission")>(); return { ...real, admitPublicOption: vi.fn(real.admitPublicOption) }; });
beforeEach(() => { resetAdmissionToReal(); fakeNow(); });
afterEach(() => { vi.useRealTimers(); });
const topFlex = (t20: any, ux: any) => buildTop20FlexFromViewModel(t20, { ux }), topStr = (t20: any, ux: any) => texts(topFlex(t20, ux)).join("|");
async function renderCard(ticker: string, patch: (card: Json) => void, uxOverride?: Json) {
  const { ux, shardOf } = await uxWorld(), { shard } = await shardOf(ticker), card = structuredClone(ux.cards![ticker]!) as Json;
  patch(card); shard.cards[ticker] = card as any; return texts(buildCompanyCardFromViewModel(shard, ticker, { ux: uxOverride ?? { cards: { [ticker]: card as any } } })!).join("|");
}
describe("N1: the 2Y figure of a short history", () => {
  it("annualised from one year on, the total return below it; a real 2Y figure is never replaced", async () => {
    const { top20, ux } = await uxWorld(), [r0, r1] = top20.rows;
    for (const [row, since] of [[r0!, [341.2, 650]], [r1!, [-12.5, 120]]] as const) { row.mx = { ...row.mx, r2: "PRICE_HISTORY_UNDER_2Y", r2s: [since[0], since[1]] } as any; delete ux.cards![row.ticker]!.mx!.r2s; (ux.cards![row.ticker]!.mx as any).r2 = "PRICE_HISTORY_UNDER_2Y"; }
    const t = topStr(top20, ux); hasAll(t, ["自上市年化 1.8 年，非預估", "+341%", "上市以來 4 月，非預估", "-12.5%"]); expect(banned(t)).toEqual([]);
    expect(await renderCard(r0!.ticker, c => { c.mx.r2 = "PRICE_HISTORY_UNDER_2Y"; c.mx.r2s = [341.2, "2026-11-27", "2025-02-05"]; }, {})).toContain("自上市年化報酬|+341%|自上市年化 1.8 年");
  });
  it("the list row of a short history shows the figure over its note", async () => {
    const { top20, ux } = await uxWorld(), row = top20.rows[10]!; (row.mx as any) = { ...row.mx, r2: "PRICE_HISTORY_UNDER_2Y", r2s: [55, 400] }; delete (ux.cards![row.ticker]!.mx as any).r2s; (ux.cards![row.ticker]!.mx as any).r2 = "PRICE_HISTORY_UNDER_2Y";
    const list = bubblesOf(topFlex(top20, ux))[6]!; expect(texts(list.body).join("|")).toMatch(/\+55%.*自上市年化 1\.1 年|自上市年化 1\.1 年/); expect(JSON.stringify(list)).toContain("自上市年化 1.1 年");
  });
  it("row and card validators", () => { const row: Json = { mx: { r2: 4.2, r2s: [12.5, 400] } }; cleanRowMx(row); expect(row.mx.r2s).toEqual([12.5, 400]); for (const bad of [[1, 3], [1, 1.5], "X", [NaN, 400], [1, 400, 5]]) { const r: Json = { mx: { r2s: bad } }; cleanRowMx(r); expect(r.mx, JSON.stringify(bad)).toBeUndefined(); } });
});
describe("size: bare non-SEC cells", () => {
  it("xs is seven numbers or reasons; yb keeps its dates; a bare number elsewhere still fails", () => {
    const card: Json = { mx: { xs: [55, 0.1, 1.2e14, "YAHOO_NO_ITEM", 40, 23, "YAHOO_ONE_YEAR_ONLY"], yb: [1, "2026-03-31", "2026-03-31"], roic: 12 } }; cleanCardMx(card); expect(Object.keys(card.mx).sort()).toEqual(["xs", "yb"]);
    for (const bad of [[1, 2], [1, 2, 3, 4, 5, 6, "bad"], [1, 2, 3, 4, 5, 6, NaN]]) { const c: Json = { mx: { xs: bad } }; cleanCardMx(c); expect(c.mx, JSON.stringify(bad)).toBeUndefined(); }
  });
});
describe("N2: 成長潛力 from the pool until the r5 receipt", () => {
  it("the pill and the list column carry the pool label; an r5 entry wins for its name", async () => {
    const { top20, ux } = await uxWorld(), levels = ["高", "中", "低"], trends = ["加速", "持平", "減速", "單期"]; top20.rows.forEach((r, i) => { (r.est as any).pt = [levels[i % 3], trends[i % 4]]; });
    const t = topStr(top20, { ...ux, potential: undefined }); hasAll(t, ["成長潛力 高・加速", "營收年增分位＋趨勢（非預測）"]); expect(t).toMatch(/成長潛力 [高中低]・單期/);
    const r5 = topStr(top20, { ...ux, potential: { [top20.rows[0]!.ticker]: { level: "低", trend: "減速" } } }); expect(r5).toContain("成長潛力 低・減速"); expect(r5).not.toContain("成長潛力 高・加速");
  });
  it("a name with neither says so on the deep card", async () => { const { ux, shardOf, top20 } = await uxWorld(), { shard } = await shardOf("MU"); shard.cards.MU = ux.cards!.MU; expect(texts(buildCompanyCardFromViewModel(shard, "MU", { ux: {}, row: undefined })!).join("|")).toContain("成長潛力|本檔無年增資料可排分位|無營收年增資料，無法排分位"); expect(top20.rows.length).toBe(20); });
});
describe("N3: 股價成長預估 12M", () => {
  it("big card, list column and deep card carry the figure, the band and the method", async () => {
    const { top20, ux } = await uxWorld(); top20.rows.forEach((r, i) => { (r.est as any).pg = i % 2 ? ["A", 12.4, -5.1, 40.2] : ["B", 33, 21, 45]; });
    const msgs = topFlex(top20, ux), t = texts(msgs).join("|"); hasAll(t, ["股價成長預估 12M", "B：營收增速×固定 P/S｜區間 +21.0% ~ +45.0%｜模型估、非目標價", "A：P/S 歷史分位｜區間 -5.1% ~ +40.2%｜模型估、非目標價", "+33.0%"]);
    expect(banned(msgs)).toEqual([]); const list = bubblesOf(msgs)[6]!; expect(texts(list.body)).toContain("股價成長預估"); expect(JSON.stringify(list)).toContain("B 固定P/S");
    expect(await renderCard("MU", c => { c.estimate_ladders.pg = ["B", 33, null, null]; }, {})).toContain("股價成長預估 12M|+33.0%|B：營收增速×固定 P/S｜區間＝1 年波動 ±1σ（本檔無週收盤，只列基準值）｜模型估、非目標價");
  });
  it("a name without a revenue base shows 「—」 and the reason, never a blank", async () => { const { top20, ux } = await uxWorld(); delete (top20.rows[0]!.est as any).pg; expect(topStr(top20, ux)).toMatch(/股價成長預估 12M\|[^|]*無法推估｜非目標價/); });
  it("validators: a bad pg, pt, pw or oc costs only itself", async () => {
    const { top20 } = await uxWorld(), base = JSON.parse(JSON.stringify(top20));
    base.rows[0].est = { ...base.rows[0].est, pg: ["B", 5, 9, 1], pt: ["極高", "加速"], pw: 0, oc: 4, pp: 50 }; base.rows[1].est = { ...base.rows[1].est, pg: ["A", 5, 1, 9], pt: ["高", "單期"], pw: 40, oc: 3 };
    const vm = parseV345Top20ViewModel(base, top20.report_sha256, Date.parse("2026-11-27T01:05:00Z"))!; expect(vm.rows[0]!.est).toMatchObject({ pp: 50 });
    for (const k of ["pg", "pt", "pw", "oc"]) expect((vm.rows[0]!.est as any)[k], k).toBeUndefined(); expect(vm.rows[1]!.est).toMatchObject({ pg: ["A", 5, 1, 9], pt: ["高", "單期"], pw: 40, oc: 3 });
  });
  it("estimate_ladders keeps a valid pg, pot and cap and drops invalid ones", async () => {
    const b = structuredClone((await uxWorld()).ux.cards!.MU!.estimate_ladders) as any; Object.assign(b, { pg: ["B", 5, null, null], pot: ["高", "單期"], ord: { ...b.ord, lv: 5, label: "營收推估需求量(非已簽約訂單)", cap: true } });
    const ok = parseEstimateLadders(b)!, bad = parseEstimateLadders({ ...structuredClone(b), pg: ["Z", 1, 0, 2], pot: ["高", "x"], ord: { ...b.ord, cap: 1 } })!;
    expect([ok.pg, ok.pot, ok.ord.cap]).toEqual([["B", 5, null, null], ["高", "單期"], true]); expect([bad.pg, bad.pot, bad.ord.cap]).toEqual([undefined, undefined, undefined]);
  });
});
describe("N4, N5, N6, N8: order, prepayment, P/S weeks, stale fact", () => {
  it("a capped order estimate is worded as demand, never a signed order; no base says why", async () => {
    const { ux, shardOf } = await uxWorld(), { shard } = await shardOf("MU"), card = structuredClone(ux.cards!.MU!) as Json;
    card.estimate_ladders.ord = { ...card.estimate_ladders.ord, lv: 5, label: "營收推估需求量(非已簽約訂單)", cap: true }; shard.cards.MU = card as any;
    const capped = texts(buildCompanyCardFromViewModel(shard, "MU", { ux: { cards: { MU: card as any } } })!); expect(capped[capped.indexOf("訂單估") + 2]).toBe("推估需求量（封頂，非已簽約）");
    const d = await renderCard("MU", c => { c.estimate_ladders.rev = { lv: null, reason: "KR_DART_KEY_MISSING" }; c.estimate_ladders.ord = { lv: null, reason: "KR_DART_KEY_MISSING" }; }, {});
    hasAll(d, ["訂單估|韓國財報來源待接入|同營收預估：無營收基礎，無法推估需求量", "營收成長預估|韓國財報來源待接入|來源：Yahoo fundamentals-timeseries 或 SEC，本輪不足 4 季"]); expect(d).not.toContain("無預估");
  });
  it("a prepayment tag the filer stopped reporting is dated; no reason says 期間不同", async () => {
    expect(await renderCard("MU", c => { c.mx.pc = [14.4, "2020-07-03", "2020-08-20"]; }, {})).toContain("預收款覆蓋|14.4%|截至 2020-07，其後未申報");
    const d = await renderCard("MU", c => { c.mx.pc = "TTM_PERIOD_MISMATCH"; }, {}); expect(d).not.toContain("期間不同"); expect(d).toContain("組成項目的期末相差過大");
  });
  it("a short P/S history says how many weeks", async () => {
    const { top20, ux } = await uxWorld(); (top20.rows[0]!.est as any).pp = 71; (top20.rows[0]!.est as any).pw = 40;
    expect(topStr(top20, ux)).toContain("估值位置：P/S 在自身近 40 週 71% 分位"); expect(await renderCard("MU", c => { c.estimate_ladders.pp = [30, 40]; }, {})).toContain("自身近 40 週 30% 分位"); expect(await renderCard("MU", c => { c.estimate_ladders.pp = [30, 104]; }, {})).toContain("自身兩年 30% 分位");
  });
  it("a stale revenue base still shows its reported YoY", async () => {
    const { top20, ux } = await uxWorld(), r = top20.rows[0]!; r.est = { rev: null, ord: null, px: null, fy: [18.4, "Q", "STALE"] } as any; ux.cards![r.ticker]!.estimate_ladders = undefined;
    expect(topStr(top20, ux)).toContain("最近一季營收年增 +18.4%（營收基礎已逾期，不外推）"); expect(parseV345Top20ViewModel(JSON.parse(JSON.stringify(top20)), top20.report_sha256, Date.parse("2026-11-27T01:05:00Z"))!.rows[0]!.est!.fy).toEqual([18.4, "Q", "STALE"]);
  });
});
describe("N9: an undated marker sits on one row", () => {
  it("the pill and its text share a horizontal box and nothing sits above it", async () => {
    const { top20, ux } = await uxWorld(), r = top20.rows[0]!; delete ux.cards![r.ticker]; delete ux.news![r.ticker]; (r as any).bd = ["13F"];
    const marker = nodes(bubblesOf(topFlex(top20, ux))[1]!.body, n => n.type === "box" && n.cornerRadius === "md" && texts(n).includes("13F"))[0]!;
    expect(marker.contents[0].layout).toBe("horizontal"); expect(texts(marker.contents[0])).toEqual(["13F", "有已封存的申報或揭露，詳見完整報告"]); expect(marker.contents.length).toBe(2);
  });
});
describe("fix round 1: no non-number", () => {
  it("a non-SEC card reads the Yahoo fundamentals cells and says so; prepayments are a stated fact", async () => {
    const t = Object.keys((await uxWorld()).ux.cards!)[10]!, j = await renderCard(t, c => { c.state = "NOT_SEC_BOUND"; Object.assign(c.mx, { roic: "NO_FACTS_FILE", fm: "NO_FACTS_FILE", fcf: 1e12, pc: "NO_FACTS_FILE", xs: [3.1, 1, 1.15e12, "YAHOO_NO_ITEM", 41.2, 50, 1.6] }); delete c.mx.gm; delete c.q; c.nq = "OUTLIER_MOVE_GT_60PCT_NO_SPLIT"; }, {});
    hasAll(j, ["營收 YoY|+50.0%", "淨利率|1.6%", "非 SEC 申報者：基本面來自 Yahoo fundamentals-timeseries", "預收款覆蓋|非 SEC 申報者無此科目", "FCF 率|Yahoo 無此科目", "Yahoo 財報（當地幣別）", "自由現金流 US$ 1.15T", "價格查核隔離（單日漲跌逾 60% 且無拆股紀錄）"]);
    lacksAll(j, ["SEC XBRL", "缺兩期年度財報", "—", "無報價", "尚未", "無預估", "未定"]);
  });
  it("annual fallback: 年度 YoY (FY) and TTM＝FY年度值 are worded from yb and tb; a single year says so", async () => {
    const t = Object.keys((await uxWorld()).ux.cards!)[10]!, D = "2026-03-31";
    hasAll(await renderCard(t, c => { c.state = "NOT_SEC_BOUND"; Object.assign(c.mx, { xs: [1, 1, 1, 1, 1, -33.5, -37.1], yb: [1, D, D], tb: [1, D, D] }); }, {}), ["營收 YoY|-33.5%|年度 YoY（FY2026）", "TTM＝FY2026 年度值"]);
    expect(await renderCard(t, c => { c.state = "NOT_SEC_BOUND"; Object.assign(c.mx, { xs: [1, 1, 1, 1, 1, "YAHOO_ONE_YEAR_ONLY", -37.1], tb: [1, D, D] }); delete c.mx.yb; }, {})).toContain("營收 YoY|Yahoo 僅提供 4 季與 1 個年度，無年增可比");
  });
  it("a held name's price growth names the clamped growth it rests on; 6M and 1Y carry no reason under a real figure", async () => {
    const j1 = await renderCard("MU", c => { c.estimate_ladders.pg = ["B", 100, null, null]; c.estimate_ladders.ph = ["CAP", 100]; }, {}); expect(j1).toContain("依封頂成長 +100% 推估"); expect(j1).not.toContain("此檔來源未提供");
    expect(await renderCard("MU", c => { c.estimate_ladders.pg = ["B", 100, null, null]; c.estimate_ladders.ph = ["MEM", 55.5]; }, {})).toContain("依週期成長 +55.5% 推估（營收預估本身不外推）");
    expect(await renderCard("MU", c => { delete c.q.r6; }, {})).toContain("此檔來源未提供 6M");
  });
  it("a held name's order estimate names its hold; the volatility band says so", async () => {
    for (const [hd, note] of [["INV", "庫存增速高於營收"], ["MEM", "週期性記憶體"]] as const) hasAll(await renderCard("MU", c => { c.estimate_ladders.ord = { ...c.estimate_ladders.ord, lv: 5, label: "營收推估需求量(非已簽約訂單)", cap: true, hd }; c.estimate_ladders.pg = ["B", 20, 0, 40, "V"]; }, {}), [note, "區間＝1 年波動 ±1σ +0.0% ~ +40.0%"]);
  });
});
describe("real-data preview (read-only, offline)", () => {
  it.runIf(!!process.env.V357_SEAL && !!process.env.V357_PREVIEWS)("renders the Top20 and the named company cards the way the Worker does (no joined cards, no overrides)", async () => {
    const { mkdirSync, readFileSync, writeFileSync } = await import("node:fs"), { resolve } = await import("node:path"), { uxFromVm } = await import("../src/v213/v352-ux");
    const dir = resolve(process.env.V357_SEAL!), out = resolve(process.env.V357_PREVIEWS!), rd = (f: string) => JSON.parse(readFileSync(resolve(dir, f), "utf-8"));
    const vm = rd("v213_vm_top20_v1.json"), company = rd("v213_vm_company_v1.json"), deep = rd("deep.json"), top = topFlex(vm, {}), bubbles = bubblesOf(top);
    mkdirSync(out, { recursive: true }); const put = (name: string, msgs: unknown) => writeFileSync(resolve(out, `${name}.json`), JSON.stringify(msgs) + "\n", "utf-8");
    put("top20", top); expect(bytesOf(bubbles[6])).toBeLessThanOrEqual(24_000); for (const bb of bubbles) expect(bytesOf(bb)).toBeLessThan(30_000); for (const m of top as unknown[]) expect(bytesOf(m)).toBeLessThan(50_000);
    for (const t of (process.env.V357_TICKERS ?? "MU").split(",")) { company.cards[t].dc = company.cards[t].dc ?? deep[t]; put(`company-${t}`, buildCompanyCardFromViewModel(company, t, { ux: uxFromVm(vm), row: vm.rows.find((r: any) => r.ticker === t) })); }
  });
});
