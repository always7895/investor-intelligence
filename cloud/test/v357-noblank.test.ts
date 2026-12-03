// v3.5.7 (S24) no-blank fields on the V352_UX path: N1 since-listing 2Y, N2 pool potential, N3 股價成長預估, N4 capped order estimate, N5 prepayment note, N6 近 N 週, N8 stale fact, N9 marker row, and the validators of every new sealed key.
import { beforeEach, afterEach, describe, expect, it, vi } from "vitest";
import { cleanCardMx, cleanRowMx } from "../src/v213/v351-metrics";
import { buildCompanyCardFromViewModel, buildTop20FlexFromViewModel, parseEstimateLadders, parseV345Top20ViewModel } from "../src/v213/v345-view-models";
import { resetAdmissionToReal } from "./synthetic-option-admission";
import { fakeNow } from "./v352-world";
import { uxWorld } from "./v352-ux-world";

vi.mock("../src/v213/public-options-admission", async importOriginal => {
  const real = await importOriginal<typeof import("../src/v213/public-options-admission")>();
  return { ...real, admitPublicOption: vi.fn(real.admitPublicOption) };
});
beforeEach(() => { resetAdmissionToReal(); fakeNow(); });
afterEach(() => { vi.useRealTimers(); });

type Json = Record<string, any>;
const nodes = (v: unknown, pred: (n: Json) => boolean): Json[] => !v || typeof v !== "object" ? [] : Array.isArray(v) ? v.flatMap(i => nodes(i, pred))
  : [...(pred(v as Json) ? [v as Json] : []), ...Object.values(v).flatMap(i => nodes(i, pred))];
const texts = (v: unknown): string[] => nodes(v, n => typeof n.text === "string" && n.type !== "button").map(n => n.text as string);
const BANNED = ["成長分", "機會分", "分數", "評分", "熊", "牛", "爆發力", "EPS 情境", "目標價"];
const banned = (v: unknown) => BANNED.filter(w => JSON.stringify(v).replaceAll("非目標價", "").includes(w));

describe("N1: the 2Y figure of a short history", () => {
  it("annualised from one year on, the total return below it; a real 2Y figure is never replaced", async () => {
    const { top20, ux } = await uxWorld();
    const [r0, r1] = top20.rows;
    for (const [row, since] of [[r0!, [341.2, 650]], [r1!, [-12.5, 120]]] as const) {
      row.mx = { ...row.mx, r2: "PRICE_HISTORY_UNDER_2Y", r2s: [since[0], since[1]] } as any;
      delete ux.cards![row.ticker]!.mx!.r2s;
      (ux.cards![row.ticker]!.mx as any).r2 = "PRICE_HISTORY_UNDER_2Y";
    }
    const t = texts(buildTop20FlexFromViewModel(top20, { ux })).join("|");
    expect(t).toContain("自上市年化 1.8 年，非預估");
    expect(t).toContain("+341%");
    expect(t).toContain("上市以來 4 月，非預估");
    expect(t).toContain("-12.5%");
    expect(banned(t)).toEqual([]);
    // the deep card (card cell = [value, last day, first day])
    const { shardOf } = await uxWorld();
    const { shard } = await shardOf(r0!.ticker);
    const card = structuredClone(ux.cards![r0!.ticker]!);
    (card.mx as any).r2 = "PRICE_HISTORY_UNDER_2Y";
    (card.mx as any).r2s = [341.2, "2026-11-27", "2025-02-05"];
    shard.cards[r0!.ticker] = card;
    const d = texts(buildCompanyCardFromViewModel(shard, r0!.ticker, { ux: {} })!).join("|");
    expect(d).toContain("自上市年化報酬|+341%|自上市年化 1.8 年");
  });
  it("the list row of a short history shows the figure over its note", async () => {
    const { top20, ux } = await uxWorld();
    const row = top20.rows[10]!;
    (row.mx as any) = { ...row.mx, r2: "PRICE_HISTORY_UNDER_2Y", r2s: [55, 400] };
    delete (ux.cards![row.ticker]!.mx as any).r2s;
    (ux.cards![row.ticker]!.mx as any).r2 = "PRICE_HISTORY_UNDER_2Y";
    const list = nodes(buildTop20FlexFromViewModel(top20, { ux }), n => n.type === "bubble")[6]!;
    expect(texts(list.body).join("|")).toMatch(/\+55%.*自上市年化 1\.1 年|自上市年化 1\.1 年/);
    expect(JSON.stringify(list)).toContain("自上市年化 1.1 年");
  });
  it("row and card validators", () => {
    const row: Json = { mx: { r2: 4.2, r2s: [12.5, 400] } };
    cleanRowMx(row);
    expect(row.mx.r2s).toEqual([12.5, 400]);
    for (const bad of [[1, 3], [1, 1.5], "X", [NaN, 400], [1, 400, 5]]) { const r: Json = { mx: { r2s: bad } }; cleanRowMx(r); expect(r.mx, JSON.stringify(bad)).toBeUndefined(); }
  });
});

describe("size: bare non-SEC cells", () => {
  it("xs is seven numbers or reasons; yb keeps its dates; a bare number elsewhere still fails", () => {
    const card: Json = { mx: { xs: [55, 0.1, 1.2e14, "YAHOO_NO_ITEM", 40, 23, "YAHOO_ONE_YEAR_ONLY"], yb: [1, "2026-03-31", "2026-03-31"], roic: 12 } };
    cleanCardMx(card);
    expect(Object.keys(card.mx).sort()).toEqual(["xs", "yb"]);
    for (const bad of [[1, 2], [1, 2, 3, 4, 5, 6, "bad"], [1, 2, 3, 4, 5, 6, NaN]]) { const c: Json = { mx: { xs: bad } }; cleanCardMx(c); expect(c.mx, JSON.stringify(bad)).toBeUndefined(); }
  });
});

describe("N2: 成長潛力 from the pool until the r5 receipt", () => {
  it("the pill and the list column carry the pool label; an r5 entry wins for its name", async () => {
    const { top20, ux } = await uxWorld();
    const levels = ["高", "中", "低"], trends = ["加速", "持平", "減速", "單期"];
    top20.rows.forEach((r, i) => { (r.est as any).pt = [levels[i % 3], trends[i % 4]]; });
    const t = texts(buildTop20FlexFromViewModel(top20, { ux: { ...ux, potential: undefined } })).join("|");
    expect(t).toContain("成長潛力 高・加速");
    expect(t).toContain("營收年增分位＋趨勢（非預測）");
    expect(t).toMatch(/成長潛力 [高中低]・單期/);
    const first = top20.rows[0]!.ticker;
    const r5 = texts(buildTop20FlexFromViewModel(top20, { ux: { ...ux, potential: { [first]: { level: "低", trend: "減速" } } } })).join("|");
    expect(r5).toContain("成長潛力 低・減速");
    expect(r5).not.toContain("成長潛力 高・加速");
  });
  it("a name with neither says so on the deep card", async () => {
    const { ux, shardOf, top20 } = await uxWorld();
    const { shard } = await shardOf("MU");
    shard.cards.MU = ux.cards!.MU;
    const d = texts(buildCompanyCardFromViewModel(shard, "MU", { ux: {}, row: undefined })!).join("|");
    expect(d).toContain("成長潛力|本檔無年增資料可排分位|無營收年增資料，無法排分位");
    expect(top20.rows.length).toBe(20);
  });
});

describe("N3: 股價成長預估 12M", () => {
  it("big card, list column and deep card carry the figure, the band and the method", async () => {
    const { top20, ux, shardOf } = await uxWorld();
    top20.rows.forEach((r, i) => { (r.est as any).pg = i % 2 ? ["A", 12.4, -5.1, 40.2] : ["B", 33, 21, 45]; });
    const msgs = buildTop20FlexFromViewModel(top20, { ux });
    const t = texts(msgs).join("|");
    expect(t).toContain("股價成長預估 12M");
    expect(t).toContain("B：營收增速×固定 P/S｜區間 +21.0% ~ +45.0%｜模型估、非目標價");
    expect(t).toContain("A：P/S 歷史分位｜區間 -5.1% ~ +40.2%｜模型估、非目標價");
    expect(t).toContain("+33.0%");
    expect(banned(msgs)).toEqual([]);
    const list = nodes(msgs, n => n.type === "bubble")[6]!;
    expect(texts(list.body)).toContain("股價成長預估");
    expect(JSON.stringify(list)).toContain("B 固定P/S");
    const { shard } = await shardOf("MU");
    const card = structuredClone(ux.cards!.MU!);
    (card.estimate_ladders as any).pg = ["B", 33, null, null];
    shard.cards.MU = card;
    const d = texts(buildCompanyCardFromViewModel(shard, "MU", { ux: {} })!).join("|");
    expect(d).toContain("股價成長預估 12M|+33.0%|B：營收增速×固定 P/S｜區間＝1 年波動 ±1σ（本檔無週收盤，只列基準值）｜模型估、非目標價");
  });
  it("a name without a revenue base shows 「—」 and the reason, never a blank", async () => {
    const { top20, ux } = await uxWorld();
    delete (top20.rows[0]!.est as any).pg;
    const t = texts(buildTop20FlexFromViewModel(top20, { ux })).join("|");
    expect(t).toMatch(/股價成長預估 12M\|[^|]*無法推估｜非目標價/);
  });
  it("validators: a bad pg, pt, pw or oc costs only itself", async () => {
    const { top20 } = await uxWorld();
    const sha = top20.report_sha256, base = JSON.parse(JSON.stringify(top20));
    base.rows[0].est = { ...base.rows[0].est, pg: ["B", 5, 9, 1], pt: ["極高", "加速"], pw: 0, oc: 4, pp: 50 };
    base.rows[1].est = { ...base.rows[1].est, pg: ["A", 5, 1, 9], pt: ["高", "單期"], pw: 40, oc: 3 };
    const vm = parseV345Top20ViewModel(base, sha, Date.parse("2026-11-27T01:05:00Z"))!;
    expect(vm.rows[0]!.est).toMatchObject({ pp: 50 });
    for (const k of ["pg", "pt", "pw", "oc"]) expect((vm.rows[0]!.est as any)[k], k).toBeUndefined();
    expect(vm.rows[1]!.est).toMatchObject({ pg: ["A", 5, 1, 9], pt: ["高", "單期"], pw: 40, oc: 3 });
  });
  it("estimate_ladders keeps a valid pg, pot and cap and drops invalid ones", async () => {
    const { ux } = await uxWorld();
    const b = structuredClone(ux.cards!.MU!.estimate_ladders) as any;
    Object.assign(b, { pg: ["B", 5, null, null], pot: ["高", "單期"] });
    b.ord = { ...b.ord, lv: 5, label: "營收推估需求量(非已簽約訂單)", cap: true };
    const ok = parseEstimateLadders(b)!;
    expect(ok.pg).toEqual(["B", 5, null, null]);
    expect(ok.pot).toEqual(["高", "單期"]);
    expect(ok.ord.cap).toBe(true);
    const bad = parseEstimateLadders({ ...structuredClone(b), pg: ["Z", 1, 0, 2], pot: ["高", "x"], ord: { ...b.ord, cap: 1 } })!;
    expect(bad.pg).toBeUndefined();
    expect(bad.pot).toBeUndefined();
    expect(bad.ord.cap).toBeUndefined();
  });
});

describe("N4, N5, N6, N8: order, prepayment, P/S weeks, stale fact", () => {
  it("a capped order estimate is worded as demand, never a signed order; no base says why", async () => {
    const { ux, shardOf } = await uxWorld();
    const { shard } = await shardOf("MU");
    const card = structuredClone(ux.cards!.MU!) as any;
    card.estimate_ladders.ord = { ...card.estimate_ladders.ord, lv: 5, label: "營收推估需求量(非已簽約訂單)", cap: true };
    shard.cards.MU = card;
    const capped = texts(buildCompanyCardFromViewModel(shard, "MU", { ux: {} })!);
    expect(capped[capped.indexOf("訂單估") + 2]).toBe("推估需求量（封頂，非已簽約）");
    const none = structuredClone(ux.cards!.MU!) as any;
    none.estimate_ladders.rev = { lv: null, reason: "KR_DART_KEY_MISSING" };
    none.estimate_ladders.ord = { lv: null, reason: "KR_DART_KEY_MISSING" };
    shard.cards.MU = none;
    const d = texts(buildCompanyCardFromViewModel(shard, "MU", { ux: {} })!).join("|");
    expect(d).toContain("訂單估|韓國財報來源待接入|同營收預估：無營收基礎，無法推估需求量");
    expect(d).toContain("營收成長預估|韓國財報來源待接入|來源：Yahoo fundamentals-timeseries 或 SEC，本輪不足 4 季");
    expect(d).not.toContain("無預估");
  });
  it("a prepayment tag the filer stopped reporting is dated; no reason says 期間不同", async () => {
    const { ux, shardOf } = await uxWorld();
    const { shard } = await shardOf("MU");
    const card = structuredClone(ux.cards!.MU!) as any;
    card.mx.pc = [14.4, "2020-07-03", "2020-08-20"];
    shard.cards.MU = card;
    expect(texts(buildCompanyCardFromViewModel(shard, "MU", { ux: {} })!).join("|")).toContain("預收款覆蓋|14.4%|截至 2020-07，其後未申報");
    card.mx.pc = "TTM_PERIOD_MISMATCH";
    const d = texts(buildCompanyCardFromViewModel(shard, "MU", { ux: {} })!).join("|");
    expect(d).not.toContain("期間不同");
    expect(d).toContain("組成項目的期末相差過大");
  });
  it("a short P/S history says how many weeks", async () => {
    const { top20, ux, shardOf } = await uxWorld();
    (top20.rows[0]!.est as any).pp = 71;
    (top20.rows[0]!.est as any).pw = 40;
    expect(texts(buildTop20FlexFromViewModel(top20, { ux })).join("|")).toContain("估值位置：P/S 在自身近 40 週 71% 分位");
    const { shard } = await shardOf("MU");
    const card = structuredClone(ux.cards!.MU!) as any;
    card.estimate_ladders.pp = [30, 40];
    shard.cards.MU = card;
    expect(texts(buildCompanyCardFromViewModel(shard, "MU", { ux: {} })!).join("|")).toContain("自身近 40 週 30% 分位");
    card.estimate_ladders.pp = [30, 104];
    expect(texts(buildCompanyCardFromViewModel(shard, "MU", { ux: {} })!).join("|")).toContain("自身兩年 30% 分位");
  });
  it("a stale revenue base still shows its reported YoY", async () => {
    const { top20, ux } = await uxWorld();
    const r = top20.rows[0]!;
    r.est = { rev: null, ord: null, px: null, fy: [18.4, "Q", "STALE"] } as any;
    ux.cards![r.ticker]!.estimate_ladders = undefined;
    expect(texts(buildTop20FlexFromViewModel(top20, { ux })).join("|")).toContain("最近一季營收年增 +18.4%（營收基礎已逾期，不外推）");
    const base = JSON.parse(JSON.stringify(top20));
    expect(parseV345Top20ViewModel(base, top20.report_sha256, Date.parse("2026-11-27T01:05:00Z"))!.rows[0]!.est!.fy).toEqual([18.4, "Q", "STALE"]);
  });
});

describe("N9: an undated marker sits on one row", () => {
  it("the pill and its text share a horizontal box and nothing sits above it", async () => {
    const { top20, ux } = await uxWorld();
    const r = top20.rows[0]!;
    delete ux.cards![r.ticker];
    delete ux.news![r.ticker];
    (r as any).bd = ["13F"];
    const big = nodes(buildTop20FlexFromViewModel(top20, { ux }), n => n.type === "bubble")[1]!;
    const marker = nodes(big.body, n => n.type === "box" && n.cornerRadius === "md" && texts(n).includes("13F"))[0]!;
    expect(marker.contents[0].layout).toBe("horizontal");
    expect(texts(marker.contents[0])).toEqual(["13F", "有已封存的申報或揭露，詳見完整報告"]);
    expect(marker.contents.length).toBe(2);
  });
});

describe("fix round 1: no non-number", () => {
  it("a non-SEC card reads the Yahoo fundamentals cells and says so; prepayments are a stated fact", async () => {
    const { ux, shardOf } = await uxWorld();
    const { shard } = await shardOf("MU");
    const card = structuredClone(ux.cards!.MU!) as any;
    card.state = "NOT_SEC_BOUND";
    const D = ["2026-09-30", "2026-09-30"];
    Object.assign(card.mx, { roic: "NO_FACTS_FILE", fm: "NO_FACTS_FILE", fcf: 1e12, pc: "NO_FACTS_FILE", xs: [3.1, 1, 1.15e12, "YAHOO_NO_ITEM", 41.2, 50, 1.6] }); delete card.mx.gm;
    delete card.q; card.nq = "OUTLIER_MOVE_GT_60PCT_NO_SPLIT";
    shard.cards.MU = card;
    const t = texts(buildCompanyCardFromViewModel(shard, "MU", { ux: {} })!);
    const j = t.join("|");
    expect(j).toContain("營收 YoY|+50.0%");
    expect(j).toContain("淨利率|1.6%");
    expect(j).toContain("非 SEC 申報者：基本面來自 Yahoo fundamentals-timeseries");
    expect(j).toContain("預收款覆蓋|非 SEC 申報者無此科目");
    expect(j).toContain("FCF 率|Yahoo 無此科目");
    expect(j).toContain("Yahoo 財報（當地幣別）");
    expect(j).toContain("自由現金流 USD 1.15T".replace("USD", "US$"));   // the card currency here is USD; a non-USD filer prints its own code
    expect(j).not.toContain("SEC XBRL");
    expect(j).toContain("價格查核隔離（單日漲跌逾 60% 且無拆股紀錄）");
    expect(j).not.toContain("缺兩期年度財報");
    for (const bad of ["—", "無報價", "尚未", "無預估", "未定"]) expect(j, bad).not.toContain(bad);
  });
  it("annual fallback: 年度 YoY (FY) and TTM＝FY年度值 are worded from yb and tb; a single year says so", async () => {
    const { ux, shardOf } = await uxWorld();
    const { shard } = await shardOf("MU");
    const card = structuredClone(ux.cards!.MU!) as any;
    card.state = "NOT_SEC_BOUND";
    const D = "2026-03-31";
    Object.assign(card.mx, { xs: [1, 1, 1, 1, 1, -33.5, -37.1], yb: [1, D, D], tb: [1, D, D] });
    shard.cards.MU = card;
    let j = texts(buildCompanyCardFromViewModel(shard, "MU", { ux: {} })!).join("|");
    expect(j).toContain("營收 YoY|-33.5%|年度 YoY（FY2026）");
    expect(j).toContain("TTM＝FY2026 年度值");
    card.mx.xs[5] = "YAHOO_ONE_YEAR_ONLY"; delete card.mx.yb;
    j = texts(buildCompanyCardFromViewModel(shard, "MU", { ux: {} })!).join("|");
    expect(j).toContain("營收 YoY|Yahoo 僅提供 4 季與 1 個年度，無年增可比");
  });
  it("a held name's price growth names the clamped growth it rests on; 6M and 1Y carry no reason under a real figure", async () => {
    const { ux, shardOf } = await uxWorld();
    const { shard } = await shardOf("MU");
    const card = structuredClone(ux.cards!.MU!) as any;
    card.estimate_ladders.pg = ["B", 100, null, null];
    card.estimate_ladders.ph = ["CAP", 100];
    shard.cards.MU = card;
    let j = texts(buildCompanyCardFromViewModel(shard, "MU", { ux: {} })!).join("|");
    expect(j).toContain("依封頂成長 +100% 推估");
    expect(j).not.toContain("此檔來源未提供");
    card.estimate_ladders.ph = ["MEM", 55.5];
    j = texts(buildCompanyCardFromViewModel(shard, "MU", { ux: {} })!).join("|");
    expect(j).toContain("依週期成長 +55.5% 推估（營收預估本身不外推）");
    delete card.q.r6;
    expect(texts(buildCompanyCardFromViewModel(shard, "MU", { ux: {} })!).join("|")).toContain("此檔來源未提供 6M");
  });
  it("a held name's order estimate names its hold; the volatility band says so", async () => {
    const { ux, shardOf } = await uxWorld();
    const { shard } = await shardOf("MU");
    for (const [hd, note] of [["INV", "庫存增速高於營收"], ["MEM", "週期性記憶體"]] as const) {
      const card = structuredClone(ux.cards!.MU!) as any;
      card.estimate_ladders.ord = { ...card.estimate_ladders.ord, lv: 5, label: "營收推估需求量(非已簽約訂單)", cap: true, hd };
      card.estimate_ladders.pg = ["B", 20, 0, 40, "V"];
      shard.cards.MU = card;
      const j = texts(buildCompanyCardFromViewModel(shard, "MU", { ux: {} })!).join("|");
      expect(j).toContain(note);
      expect(j).toContain("區間＝1 年波動 ±1σ +0.0% ~ +40.0%");
    }
  });
});

describe("real-data preview (read-only, offline)", () => {
  // V357_SEAL = a directory with v213_vm_top20_v1.json, v213_vm_company_v1.json and deep.json (the live seal plus the v3.5.7 publisher figures), V357_PREVIEWS = the output directory, V357_TICKERS = the company cards to write.
  it.runIf(!!process.env.V357_SEAL && !!process.env.V357_PREVIEWS)("renders the Top20 and the named company cards the way the Worker does (no joined cards, no overrides)", async () => {
    const { mkdirSync, readFileSync, writeFileSync } = await import("node:fs");
    const { resolve } = await import("node:path");
    const { uxFromVm } = await import("../src/v213/v352-ux");
    const dir = resolve(process.env.V357_SEAL!), out = resolve(process.env.V357_PREVIEWS!);
    const rd = (f: string) => JSON.parse(readFileSync(resolve(dir, f), "utf-8"));
    const vm = rd("v213_vm_top20_v1.json"), company = rd("v213_vm_company_v1.json"), deep = rd("deep.json");
    mkdirSync(out, { recursive: true });
    const put = (name: string, msgs: unknown) => writeFileSync(resolve(out, `${name}.json`), JSON.stringify(msgs) + "\n", "utf-8");
    const top = buildTop20FlexFromViewModel(vm, { ux: {} });
    put("top20", top);
    const bubbles = nodes(top, n => n.type === "bubble"), size = (v: unknown) => new TextEncoder().encode(JSON.stringify(v)).length;
    expect(size(bubbles[6])).toBeLessThanOrEqual(24_000);   // the live list bubble, wire format (compact JSON), against the same cap the fixture test uses
    for (const bb of bubbles) expect(size(bb)).toBeLessThan(30_000);
    for (const m of top as unknown[]) expect(size(m)).toBeLessThan(50_000);
    for (const t of (process.env.V357_TICKERS ?? "MU").split(",")) {
      company.cards[t].dc = company.cards[t].dc ?? deep[t];
      put(`company-${t}`, buildCompanyCardFromViewModel(company, t, { ux: uxFromVm(vm), row: vm.rows.find((r: any) => r.ticker === t) }));
    }
  });
});
