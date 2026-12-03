// v3.5.8 U4: every displayed field is a number or a labelled substitute number. Validators of u4 / pe / pk / the option cycles, and the company card that prints them.
import { beforeEach, afterEach, describe, expect, it, vi } from "vitest";
import { buildCompanyCardFromViewModel } from "../src/v213/v345-view-models";
import { optionsUnavailableReport } from "../src/v213/options-product";
import { withHvFallback } from "../src/v213/v342-options-legacy";
import { cleanDeep, deepLines } from "../src/v213/v349-deep";
import { cleanU4, dsoNote, marginNote, peerNote, validPe, yoyNote } from "../src/v213/v358-u4";
import { ppText, validRevFact, factYoyText } from "../src/v213/v351-metrics";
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

describe("u4 validator", () => {
  it("keeps a valid cell, drops an unknown key, a bad kind, a bad date and a non-number, and the block when nothing is left", () => {
    const card: Json = { u4: { y: [12.3, "Q", "2026-09-30"], n: [1, "Q", "2026-09-30"], g: [1, "X", "2026-9-30"], r: ["1", "E", "2026-09-30"], f: [1, "Y", "2025-12-31"], d: [70.7, "T", "2026-06"], z: [1, "Q", "2026-09-30"] } };
    cleanU4(card);
    expect(Object.keys(card.u4).sort()).toEqual(["d", "f", "y"]);
    const none: Json = { u4: { y: [1, "Z", "2026-09-30"] } };
    cleanU4(none);
    expect(none.u4).toBeUndefined();
    const bad: Json = { u4: [1] };
    cleanU4(bad);
    expect(bad.u4).toBeUndefined();
  });
  it("pe, pk and the revenue fact kinds are checked on their own", () => {
    expect(validPe({ g: 49.2, n: 37, sc: "P" })).toBe(true);
    expect(validPe({ g: 49.2, n: 37, sc: "P", m12: 1e9, ccy: "EUR", an: "2026-03-31" })).toBe(true);
    for (const bad of [{ g: 49.2, n: 0, sc: "P" }, { g: 49.2, n: 3, sc: "X" }, { g: 49.2, n: 3, sc: "L", m12: 5 }, { g: -100, n: 3, sc: "L" }]) expect(validPe(bad), JSON.stringify(bad)).toBe(false);
    for (const kind of ["T", "Q", "Y", "X", "M", "C"]) expect(validRevFact([5, kind, "STALE"]), kind).toBe(true);
    expect(validRevFact([5, "Z", "STALE"])).toBe(false);
    expect(factYoyText([4.3, "M", "STALE"])).toContain("最新單月");
    expect(ppText(77, 104, true)).toBe("估值位置：股價在自身近 104 週 77% 分位（營收取最近四季固定，P/S 分位同價格分位）");
    expect(ppText(77, 104)).toBe("估值位置：P/S 在自身兩年 77% 分位");
  });
  it("every substitute names its method", () => {
    expect(yoyNote([4.3, "M", "2026-10"])).toContain("台灣單月營收 YoY");
    expect(yoyNote([20, "T", "2026-09-30"])).toContain("期間不同");
    expect(marginNote("g", [30.6, "X", "2026-09-30"])).toContain("未含折舊");
    expect(marginNote("r", [-2, "S", "2026-08-31"])).toContain("總資產");
    expect(dsoNote([70.7, "T", "2025-12-31"])).toContain("非預收款覆蓋");
    expect(peerNote({ g: 49.2, n: 38, sc: "P" })).toContain("非目標價");
    expect(peerNote({ g: 50, n: 0, sc: "S", o: 430.1 })).toContain("+430.1% 已封頂為 +50%");
    expect(peerNote({ g: -12.2, n: 0, sc: "S" })).toContain("自身已實現年增延續");
    const x: Json = { u4: { x: ["TWD", 0.0304, "2026-12-01", "src"] } };
    cleanU4(x);
    expect(x.u4.x).toEqual(["TWD", 0.0304, "2026-12-01", "src"]);
    const bad: Json = { u4: { x: ["twd", 0.0304, "2026-12-01", "src"] } };
    cleanU4(bad);
    expect(bad.u4).toBeUndefined();
  });
});

describe("option cycles of the deep block", () => {
  const dc = (op: Json) => { const c: Json = { dc: { op } }; cleanDeep(c); return c.dc; };
  it("accepts the nearest-monthly and the HV30 cycles beside a rights reason; rejects malformed ones", () => {
    const good = dc({ r: ["KR", "p", "licence_required", null], w: ["hv", 7, 98.9, 1287000, "KRW", 1122000, 1476000, "W"], m: ["hv", 30, 98.9, 1287000, "KRW", 969300, 1709000, "W"] });
    expect(Object.keys(good.op).sort()).toEqual(["m", "r", "w"]);
    const mixed = { w: ["nm", "2026-12-18", 18, 0.858, 0.28, "QUOTED_IV"], m: ["ok", "2026-12-18", 18, 0.858, 0.28, "QUOTED_IV"], h: 62.3, a: "UMC" };
    expect(dc(structuredClone(mixed)).op).toEqual(mixed);
    for (const bad of [["hv", 7, 98.9, 1, "KRW", 5, 3, "W"], ["hv", 7, 98.9, 1, "krw", 1, 2, "W"], ["hv", 0, 98.9, 1, "KRW", 1, 2, "W"], ["hv", 7, 98.9, 1, "KRW", 1, 2, "Q"], ["hv", 7]]) expect(dc({ w: bad }), JSON.stringify(bad)).toBeUndefined();
  });
  it("prints the HV30 range with its label, the nearest monthly with its note, HV30 beside a missing IV, and keeps the old footnote otherwise", () => {
    const t = (op: Json) => texts(deepLines({ op } as any)).join("|");
    const hv = t({ w: ["hv", 7, 98.9, 1287000, "KRW", 1122000, 1476000, "W"], m: ["hv", 30, 98.9, 1287000, "KRW", 969300, 1709000, "D"] });
    expect(hv).toContain("歷史波動推估（非期權報價）｜7 日 ±1σ KRW 1122000～1476000（±13.7%）｜HV30 98.9%（26 週週收盤）｜現價 1287000");
    expect(hv).toContain("30 日 ±1σ KRW 969300～1709000（±28.4%）｜HV30 98.9%｜現價 1287000");
    expect(hv).toContain("歷史波動推估為價格區間，不是期權報價");
    const nm = t({ w: ["nm", "2026-12-18", 18, 0.858, 0.28, "QUOTED_IV"], m: ["ok", "2026-12-18", 18, 0.858, 0.28, "QUOTED_IV"] });
    expect(nm).toContain("IV 85.8%｜Delta 0.28（來源 IV 模型）｜本週無合格週選，改列最近月選");
    const noIv = t({ w: ["no", "x"], m: ["ok", "2026-12-18", 18, null, 0.31, "HISTORICAL_VOL"], h: 103.2 });
    expect(noIv).toContain("IV 未提供（HV30 103.2%）｜Delta 0.31");
    expect(noIv).not.toContain("歷史波動推估為價格區間");   // the flag-OFF footnote stays byte for byte when no substitute is on the card
    const rights = t({ r: ["KR", "p", "licence_required", null], w: ["hv", 7, 98.9, 1, "KRW", 0.9, 1.1, "D"] });
    expect(rights).toContain("韓國市場：需另行授權；本服務不抓取");
    expect(rights).toContain("歷史波動推估（非期權報價）");
  });
});

describe("the standalone option card", () => {
  const deep = (op: Json) => ({ schema: "V351_COMPANY_DEEP_VIEW_MODEL_V1", as_of: new Date().toISOString().slice(0, 10), cards: { MRVL: { op } } });
  const view = (op: Json) => ({ hasSealedObject: (k: string) => k === "v213:vm:company-deep:v1", json: async () => deep(op) }) as any;
  const reason = "備兌買權：2026-12-04：缺少有效賣出 Bid";
  const HV7 = ["hv", 7, 137.4, 144.9, "USD", 119.8, 175.3, "D"];
  it("shows the HV30 range in place of the no-quote banner and keeps the reject reasons as the reason line", async () => {
    const out = texts(await withHvFallback(view({ w: ["nm", "2026-12-18", 18, 0.8, 0.3, "QUOTED_IV"], m: ["ok", "2026-12-18", 18, 0.8, 0.3, "QUOTED_IV"], v: HV7 }), optionsUnavailableReport("MRVL", "weekly", reason)));
    expect(out.join("|")).toContain("每週：歷史波動推估（非期權報價）｜7 日 ±1σ USD 119.8～175.3（±19.0%）｜HV30 137.4%｜現價 144.9");
    expect(out.join("|")).not.toContain("暫無每週候選報價");
    expect(out.join("|")).toContain("原因：" + reason);
    const monthly = texts(await withHvFallback(view({ w: HV7, m: ["hv", 30, 137.4, 144.9, "USD", 100, 200, "D"] }), optionsUnavailableReport("MRVL", "monthly", reason)));
    expect(monthly.join("|")).toContain("每月：歷史波動推估（非期權報價）｜30 日 ±1σ USD 100～200");
    expect(monthly.join("|")).not.toContain("每週：");
    const bare = texts(await withHvFallback(view({ w: HV7, m: ["hv", 30, 137.4, 144.9, "USD", 100, 200, "D"] }), optionsUnavailableReport("MRVL", null, reason)));
    expect(bare.join("|")).toMatch(/每週：.*每月：/);
    const text = await withHvFallback(view({ w: HV7 }), optionsUnavailableReport("MRVL", "weekly", reason, true));
    expect(JSON.stringify(text)).toContain("每週：歷史波動推估");
    expect(banned(text)).toEqual([]);
  });
  it("also fills the compact no-quote card of a non-US or Nordic name (flex and text)", async () => {
    const op = { w: ["hv", 7, 98.9, 1287000, "KRW", 1122000, 1476000, "W"], m: ["hv", 30, 98.9, 1287000, "KRW", 969300, 1709000, "W"] };
    const v = (async () => ({ hasSealedObject: () => true, json: async () => ({ schema: "V351_COMPANY_DEEP_VIEW_MODEL_V1", as_of: new Date().toISOString().slice(0, 10), cards: { "000660.KS": { op } } }) }) as any);
    for (const [period, want] of [["weekly", "每週：歷史波動推估（非期權報價）｜7 日"], ["monthly", "每月：歷史波動推估（非期權報價）｜30 日"], [null, "每週：歷史波動推估"]] as const) {
      const flex = texts(await withHvFallback(await v(), optionsUnavailableReport("000660.KS", period, "韓國市場：需另行授權", false, true))).join("|");
      expect(flex, String(period)).toContain(want);
      expect(flex).toContain("原因：韓國市場：需另行授權");
      expect(flex).not.toContain("目前沒有可顯示的公開");
      const text = JSON.stringify(await withHvFallback(await v(), optionsUnavailableReport("000660.KS", period, "韓國市場：需另行授權", true, true)));
      expect(text, String(period)).toContain(want.slice(0, 3));
      expect(text).toContain("原因：韓國市場：需另行授權");
    }
  });
  it("is unchanged without a sealed range, without the deep blob, or for a card that is not the no-quote card", async () => {
    const card = optionsUnavailableReport("MRVL", "weekly", reason);
    expect(await withHvFallback(view({ w: ["no", "x"] }), card)).toEqual(card);
    expect(await withHvFallback({ hasSealedObject: () => false, json: async () => null } as any, card)).toEqual(card);
    expect(await withHvFallback({ hasSealedObject: () => true, json: async () => { throw new Error("x"); } } as any, card)).toEqual(card);
    const other = [{ type: "text", text: "別的訊息" }] as any;
    expect(await withHvFallback(view({ w: HV7 }), other)).toEqual(other);
  });
});

describe("Neon R1 F7: the Worker hot path", () => {
  it("hashes the sealed top20-report once per view, whatever mix of Top20 and company cards one request reads", async () => {
    const { pinPublicSnapshot } = await import("../src/v213/public-snapshot");
    const { loadSealedCompanyViewModelFor, loadSealedTop20ViewModel } = await import("../src/v213/v345-view-models");
    const { NOW, sealedEnvWithViewModels } = await import("./v345-vm-fixture");
    const view = (await pinPublicSnapshot(await sealedEnvWithViewModels({}))) as any;
    const digest = vi.spyOn(crypto.subtle, "digest");
    const top = await loadSealedTop20ViewModel(view, NOW);
    await loadSealedCompanyViewModelFor(view, top!.rows[0]!.ticker, NOW);
    await loadSealedCompanyViewModelFor(view, top!.rows[1]!.ticker, NOW);
    const shaOfReport = digest.mock.calls.filter(c => (c[1] as ArrayBuffer | Uint8Array).byteLength > 20_000).length;
    digest.mockRestore();
    expect(shaOfReport).toBe(1);
  });
  it("a non-US lookup plus its company card hash the report once, and the card judges only its own deep block", async () => {
    const { pinPublicSnapshot } = await import("../src/v213/public-snapshot");
    const { loadSealedCompanyViewModelFor, loadSealedTop20ViewModel } = await import("../src/v213/v345-view-models");
    const { loadSealedLookup } = await import("../src/v213/v348-lookup");
    const { NOW, sealedEnvWithViewModels } = await import("./v345-vm-fixture");
    const view = (await pinPublicSnapshot(await sealedEnvWithViewModels({}))) as any;
    const digest = vi.spyOn(crypto.subtle, "digest");
    const top = await loadSealedTop20ViewModel(view, NOW);
    await loadSealedLookup(view, "SIVE.ST", NOW);
    await loadSealedLookup(view, "000660.KS", NOW);
    await loadSealedCompanyViewModelFor(view, top!.rows[0]!.ticker, NOW);
    const big = digest.mock.calls.filter(c => (c[1] as ArrayBuffer | Uint8Array).byteLength > 20_000).length;
    digest.mockRestore();
    expect(big).toBe(1);
  });
  it("a quoted option card costs no KV get and is returned as is; a no-quote card costs one, and only its own ticker is judged", async () => {
    const quoted = [{ type: "flex", altText: "MRVL 每週期權｜QUOTED", contents: { type: "carousel", contents: [] } }] as any;
    const gets: string[] = [];
    const deepDoc = { schema: "V351_COMPANY_DEEP_VIEW_MODEL_V1", as_of: new Date().toISOString().slice(0, 10), cards: {
      MRVL: { op: { w: ["hv", 7, 137.4, 144.9, "USD", 119.8, 175.3, "D"] } }, BROKEN: { op: "not an object", ly: 7 } } };
    const view = { hasSealedObject: () => true, json: async (k: string[]) => { gets.push(k[0]!); return deepDoc; } } as any;
    expect(await withHvFallback(view, quoted)).toBe(quoted);
    expect(gets).toEqual([]);
    const card = optionsUnavailableReport("MRVL", "weekly", "備兌買權：缺少有效賣出 Bid");
    const out = await withHvFallback(view, card);
    expect(gets).toEqual(["v213:vm:company-deep:v1"]);
    expect(texts(out).join("|")).toContain("每週：歷史波動推估（非期權報價）");
    expect(JSON.stringify(card)).not.toContain("每週：歷史波動推估");      // the input card is not mutated
  });
});

describe("Neon R1 F4 and F8: market cap wording and extreme ratios", () => {
  it("a quote without a market cap says the share count is missing, a Yahoo cap says so, an extreme ratio says why", async () => {
    const { ux, shardOf } = await uxWorld();
    const t = Object.keys(ux.cards!)[10]!;
    const { shard } = await shardOf(t);
    const more = (q: Json) => {
      const card = structuredClone(ux.cards![t]!) as Json;
      card.q = q;
      shard.cards[t] = card as any;
      return texts(buildCompanyCardFromViewModel(shard, t, { ux: { cards: { [t]: card as any } } })!).find(x => x.startsWith("市值 "))!;
    };
    expect(more({ p: 12.89, c: "SEK", d: "2026-12-01" })).toContain("市值 缺股數（有股價）");
    expect(more({ p: 12.89, c: "SEK", d: "2026-12-01" })).not.toContain("價格來源");
    expect(more({ p: 12.89, c: "SEK", d: "2026-12-01", mc: 2.6e8, ms: "Y" })).toContain("（依 Yahoo 股數）");
    expect(more({ p: 12.89, c: "SEK", d: "2026-12-01", mc: 2.6e8 })).not.toContain("Yahoo 股數");
    expect(marginNote("g", [-5857.8, "P", "2025-12-31"])).toContain("極端值");
    expect(yoyNote([2494.6, "A", "2025-12-31"])).toContain("極端值");
    expect(marginNote("n", [6.4, "T", "2025-12-31"])).not.toContain("極端值");
  });
});

describe("U5: the Taiwan reason code the seal writes has no TW_ prefix", () => {
  it("names the reason in Chinese instead of the generic 營收來源待補", async () => {
    const { ux, shardOf } = await uxWorld();
    const t = Object.keys(ux.cards!)[10]!;
    const { shard } = await shardOf(t);
    const card = structuredClone(ux.cards![t]!) as Json;
    card.estimate_ladders = { ...card.estimate_ladders, rev: { lv: null, reason: "MONTHLY_HISTORY_INSUFFICIENT" }, ord: { lv: null, reason: "MONTHLY_HISTORY_INSUFFICIENT" }, px: { v: null, reason: "MONTHLY_HISTORY_INSUFFICIENT" } };
    for (const k of ["pg", "pp", "pot", "ph", "pe", "pk"]) delete card.estimate_ladders[k];
    shard.cards[t] = card as any;
    const out = texts(buildCompanyCardFromViewModel(shard, t, { ux: { cards: { [t]: card as any } } })!).join("|");
    expect(out).toContain("台灣月營收歷史不足");
    expect(out).not.toContain("營收來源待補");
  });
});

describe("U7: a checked one-day jump", () => {
  it("shows the note, drops the windows that hold the jump and prints the return since it in their place", async () => {
    const { ux, shardOf } = await uxWorld();
    const t = Object.keys(ux.cards!)[10]!;
    const { shard } = await shardOf(t);
    const card = structuredClone(ux.cards![t]!) as Json;
    card.q = { p: 12.89, c: "SEK", d: "2026-12-01", r6: -86.8, on: "含 2026-03-16 單日 +74%，已查核" };
    card.mx = { ...card.mx, r2: "PRICE_HISTORY_UNDER_2Y", r2s: [-85.6, "2026-11-30", "2026-06-08"] };
    shard.cards[t] = card as any;
    const out = texts(buildCompanyCardFromViewModel(shard, t, { ux: { cards: { [t]: card as any } } })!);
    const at = (label: string) => out[out.indexOf(label) + 1];
    expect(at("6M")).toBe("-86.8%");
    expect(at("6 月內查核後")).toBe("-85.6%");                                     // the 1Y window holds the jump: the return since it, the months from the sealed days (never a plain 1Y cell, never a fixed 6M)
    expect(out).not.toContain("上市以來報酬");
    expect(at("查核後報酬")).toBe("-85.6%");
    expect(out.join("|")).toContain("1Y 窗含單日跳動，改列查核後報酬（自 2026-06-08 起，約 6 月）");
    expect(out.join("|")).toContain("含 2026-03-16 單日 +74%，已查核");
    expect(out.join("|")).not.toContain("不足 1 年");
    // a jump 10 months back: the 1Y cell says 10 months, the 6M window is untouched
    card.q = { p: 12.89, c: "SEK", d: "2026-12-01", r6: -30, on: "含 2026-02-02 單日 +74%，已查核" };
    card.mx = { ...card.mx, r2s: [-40, "2026-11-30", "2026-02-02"] };
    shard.cards[t] = card as any;
    const later = texts(buildCompanyCardFromViewModel(shard, t, { ux: { cards: { [t]: card as any } } })!);
    expect(later[later.indexOf("10 月內查核後") + 1]).toBe("-40.0%");
    expect(later[later.indexOf("6M") + 1]).toBe("-30.0%");
    expect(later.join("|")).not.toContain("6 月內查核後");
  });
});

describe("the company card prints the substitutes with their method", () => {
  it("revenue growth, margins, DSO, peer growth, order base and the price percentile", async () => {
    const { ux, shardOf } = await uxWorld();
    const t = Object.keys(ux.cards!)[10]!;
    const { shard } = await shardOf(t);
    const card = structuredClone(ux.cards![t]!) as Json;
    card.state = "SEC_IDENTITY_NO_BOUND_ANNUAL_FACTS";
    for (const k of ["revenue_yoy", "net_income_margin", "filed", "period_end"]) delete card[k];
    card.mx = { roic: "NO_OPERATING_INCOME_TTM", fm: "NO_CAPEX_TAG", pc: "PREPAY_STALE", gm: "NO_GROSS_PROFIT_TTM", r2: card.mx?.r2 ?? "PRICE_HISTORY_UNDER_2Y" };
    card.u4 = { y: [8.4, "A", "2025-12-31"], n: [6.4, "T", "2025-12-31"], g: [22.8, "O", "2026-09-30"], r: [5.7, "E", "2026-09-30"], f: [4.4, "Y", "2025-12-31"], d: [70.7, "T", "2026-09-30"] };
    card.mx = { ...card.mx, fcf: [26475510206, "2024-12-31", "2025-04-17"] };
    card.u4 = { ...card.u4, x: ["TWD", 0.0304, "2026-12-01", "yahoo_fx_fallback_unofficial"] };
    card.estimate_ladders = { ...card.estimate_ladders, rev: { lv: null, reason: "ANCHOR_STALE", fy: [8.4, "Y", "STALE"] }, ord: { lv: null, reason: "ANCHOR_STALE" }, px: { v: null, reason: "ANCHOR_STALE" },
      pe: { g: 49.2, n: 38, sc: "P", m12: 1.5e10, ccy: "USD", an: "2025-12-31" }, pg: ["B", 49.2, -10.5, 108.9, "V"], pp: [77, 104], pk: 1 };
    delete card.estimate_ladders.pot; delete card.estimate_ladders.ph;
    shard.cards[t] = card as any;
    const out = texts(buildCompanyCardFromViewModel(shard, t, { ux: { cards: { [t]: card as any } } })!);
    const at = (label: string) => out[out.indexOf(label) + 1];
    expect(at("營收 YoY")).toBe("+8.4%");
    expect(out.join("|")).toContain("年度 YoY（FY2025，最近兩個財年）");
    expect(at("淨利率")).toBe("6.4%");
    expect(at("毛利率")).toBe("22.8%");
    expect(out.join("|")).toContain("無毛利科目，改列營業利益率（替代指標）");
    expect(at("ROIC")).toBe("5.7%");
    expect(at("FCF 率")).toBe("+4.4%");
    expect(at("預收款覆蓋（改列 DSO）")).toBe("70.7 天");
    expect(at("營收成長預估（同業增速推估）")).toBe("+49.2%");
    expect(at("股價成長預估 12M")).toBe("+49.2%");
    expect(at("訂單估")).toBe("US$ 15B");
    expect(out.join("|")).toContain("估值位置：股價在自身近 104 週 77% 分位");
    expect(out.join("|")).toContain("同業增速推估（全池中位數，38 檔，上限 +30%），非公司預估、非目標價");
    expect(banned(out)).toEqual([]);
  });
});
