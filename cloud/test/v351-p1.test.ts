// v3.5.1 P1 (M3-M6): the Top20 two-line rows, the company metrics block, the design system on every card type, zero-move grey and amber alerts.
// Set V351_WRITE_PREVIEWS=<dir> to write one JSON preview per card type (docs/v351-card-previews in the repo).
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import fixture from "./fixtures/v21-three-strategies.json";
import { assertLineMessages, LINE_CAROUSEL_FRAME_BYTES } from "../src/line-messages";
import { pinPublicSnapshot } from "../src/v213/public-snapshot";
import { buildCoveredCallMessages, validateCoveredCallCycle } from "../src/v213/covered-call";
import { LINE_THEME as T, noticeBanner, pill, signColor } from "../src/v213/line-theme";
import { TOKENS } from "../src/v213/design-tokens";
import { buildMacroTop5OverviewFlex } from "../src/v213/macro-industry-product";
import type { MacroIndustryCard } from "../src/v213/market-product-schema";
import {
  buildCompanyCardFromViewModel, buildTop20Bubbles, buildTop20FlexFromViewModel, loadSealedCompanyViewModelFor, loadSealedTop20ViewModel, TOP20_SUMMARY_BUDGET,
  parseV345CompanyViewModel, parseV345Top20ViewModel, sha256Hex,
} from "../src/v213/v345-view-models";
import { admitSyntheticTickers, resetAdmissionToReal } from "./synthetic-option-admission";
import { sealedEnvWithViewModels, NOW } from "./v345-vm-fixture";

vi.mock("../src/v213/public-options-admission", async importOriginal => {
  const real = await importOriginal<typeof import("../src/v213/public-options-admission")>();
  return { ...real, admitPublicOption: vi.fn(real.admitPublicOption) };
});
beforeEach(() => { resetAdmissionToReal(); vi.useFakeTimers({ toFake: ["Date"] }); vi.setSystemTime(NOW); });
afterEach(() => { vi.useRealTimers(); });

type Json = Record<string, any>;
const bytes = (v: unknown) => new TextEncoder().encode(JSON.stringify(v)).length;
/** Every visible string, spans included. */
const texts = (v: unknown): string[] => !v || typeof v !== "object" ? [] : Array.isArray(v) ? v.flatMap(texts)
  : [...(typeof (v as Json).text === "string" ? [(v as Json).text as string] : []), ...Object.values(v).flatMap(texts)];
const nodes = (v: unknown, pred: (n: Json) => boolean): Json[] => !v || typeof v !== "object" ? [] : Array.isArray(v) ? v.flatMap(i => nodes(i, pred))
  : [...(pred(v as Json) ? [v as Json] : []), ...Object.values(v).flatMap(i => nodes(i, pred))];
const colorsOf = (v: unknown, text: string) => nodes(v, n => n.text === text).map(n => n.color);

const PATH = "1633978/000119312526442758/d163169dex991.htm";
const ROW_MX = (i: number) => i % 4 === 0 ? { roic: "NO_US_GAAP_FACTS", dr: "NO_US_GAAP_FACTS", fm: "NO_US_GAAP_FACTS", r2: 41.4, pc: "NO_US_GAAP_FACTS" }
  : { roic: 22.1 + i, dr: 29.4, fm: i % 3 === 0 ? -12.5 : 44.3, r2: i % 5 === 0 ? -8.2 : 57.4, pc: 8.1 };
const CARD_MX = { roic: [80.5, "2026-09-03", "2026-10-09"], roe: [61.4, "2026-09-03", "2026-10-09"], dr: [29.4, "2026-09-03", "2026-10-09"], nde: "EBITDA_NONPOSITIVE",
  fcf: [58963000000, "2026-09-03", "2026-10-09"], fm: [-44.3, "2026-09-03", "2026-10-09"], rc: [130.3, "2026-09-03", "2026-10-09"], r2: [-8.2, "2026-11-27", "2026-11-27"], pc: "NO_PREPAYMENTS" };

/** A sealed world: `plain` = a v3.5.0.x seal (no mx, no est, no markers); `markers` = how many markers every row carries. */
async function world(opts: { markers?: number; plain?: boolean } = {}) {
  const probe = await sealedEnvWithViewModels({});
  const base = (await loadSealedTop20ViewModel((await pinPublicSnapshot(probe)) as any, NOW))!;
  const rowMx: Record<string, any> = {}, est: Record<string, any> = {}, bd: Record<string, string[]> = {}, mx: Record<string, any> = {};
  base.rows.forEach((r, i) => {
    rowMx[r.ticker] = ROW_MX(i);
    est[r.ticker] = { rev: [3, "USD", 1.2e9], ord: i % 2 ? null : [2, "USD", 5e8], px: i % 6 === 5 ? null : ["QUOTED", i % 3 ? 18 : -4.5] };
    if (opts.markers !== undefined || i % 2 === 0) bd[r.ticker] = ["13F", "ATM", "MA", "ORD"].slice(0, opts.markers ?? 1 + (i % 4));
    mx[r.ticker] = CARD_MX;
  });
  const deep = { [base.rows[0]!.ticker]: { ly: ["memory", "記憶體"], ev: [["2026-11-02", "標題", PATH, 1]] } };
  const env = opts.plain ? probe : await sealedEnvWithViewModels({ bd, deep, extra: { rowMx, est, mx, split: true } });
  const top20 = (await loadSealedTop20ViewModel((await pinPublicSnapshot(env)) as any, NOW))!;
  return { env, top20, t: base.rows[0]!.ticker };
}
const company = async (env: any, t: string) => {
  const got = await loadSealedCompanyViewModelFor((await pinPublicSnapshot(env)) as any, t, NOW);
  return buildCompanyCardFromViewModel(got!.shard, t, {})!;
};

describe("M4 Top20 two-line rows", () => {
  it("line 1 carries the four labelled figures, line 2 the grey pills; 20 rows stay inside the Flex limits and the 5-message cap", async () => {
    const { top20 } = await world();
    const bubbles = buildTop20Bubbles(top20);
    const msgs = buildTop20FlexFromViewModel(top20);
    assertLineMessages(msgs);
    expect(bubbles.length).toBe(22);   // two summary bubbles (ranks 1-10, 11-20) and one bubble per rank
    expect(msgs.length).toBeLessThanOrEqual(5);
    for (const m of msgs) expect(bytes(m)).toBeLessThanOrEqual(46_000 + LINE_CAROUSEL_FRAME_BYTES);
    const all = texts(msgs);
    for (const label of ["營收 YoY ", "｜2Y 年化 "]) expect(all.filter(t => t === label || t === label.slice(1)).length, label).toBe(20);   // v3.5.4: no score and no model price return on a row
    expect(all.some(t => /成長分|股價成長估/.test(t))).toBe(false);
    for (const label of ["訂單估 12M ", "ROIC ", "負債比 ", "FCF 率 ", "預收款覆蓋 "]) expect(all.filter(t => t.startsWith(label)).length, label).toBe(20);
    expect(all).toContain("ROIC 23.1%");
    expect(all).toContain("FCF 率 -12.5%");
    expect(all).toContain("訂單估 12M USD 500M");
  });

  it("a missing figure prints 「—」 on its own label, never a blank, undefined or the machine reason", async () => {
    const { top20 } = await world();
    const all = texts(buildTop20FlexFromViewModel(top20));
    for (const label of ["ROIC —", "負債比 —", "FCF 率 —", "預收款覆蓋 —", "訂單估 12M —"]) expect(all, label).toContain(label);
    expect(all.some(t => /undefined|NaN|null|NO_US_GAAP_FACTS|資料暫不可用/.test(t) && /^(ROIC|負債比|FCF|預收款|訂單估)/.test(t))).toBe(false);
    for (const p of nodes(buildTop20Bubbles(top20), n => n.backgroundColor === T.pill)) expect(texts(p).join("").trim().length).toBeGreaterThanOrEqual(2);
    const { top20: old } = await world({ plain: true });
    const oldAll = texts(buildTop20FlexFromViewModel(old));
    for (const label of ["ROIC —", "負債比 —", "FCF 率 —", "預收款覆蓋 —", "訂單估 12M —"]) expect(oldAll.filter(t => t === label).length, label).toBe(20);
    expect(oldAll.filter(t => t === "—").length).toBeGreaterThanOrEqual(20);   // the 2Y 年化 of every row (the withdrawn 股價成長估 no longer adds a second dash)
  });

  it("four markers on every row still fit five messages and no marker is lost (the rank bubbles keep them)", async () => {
    const { top20 } = await world({ markers: 4 });
    const msgs = buildTop20FlexFromViewModel(top20);
    assertLineMessages(msgs);
    expect(msgs.length).toBeLessThanOrEqual(5);
    const all = texts(msgs).join("\n");
    for (const marker of ["13F", "ATM", "併購", "訂單消息"]) expect(all).toContain(marker);
  });

  // R30 F3: Chinese names, 3-digit percents, 3 or 4 markers on every row, large order amounts: the first message used to overflow and the Worker silently served the legacy Top20.
  it.each([3, 4])("the R30 worst case (%i markers per row, names, 3-digit values) renders without any fallback: 5 messages, every summary bubble inside its byte budget, all line-1 values present", async markers => {
    const probe = await sealedEnvWithViewModels({});
    const base = (await loadSealedTop20ViewModel((await pinPublicSnapshot(probe)) as any, NOW))!;
    const rowMx: Record<string, any> = {}, est: Record<string, any> = {}, bd: Record<string, string[]> = {};
    base.rows.forEach(r => {
      rowMx[r.ticker] = { roic: -123.4, dr: 101.2, fm: -112.5, r2: 157.4, pc: 108.1 };
      est[r.ticker] = { rev: [3, "USD", 1.2e9], ord: [2, "USD", 12.3e9], px: ["QUOTED", -18.5] };
      bd[r.ticker] = ["13F", "ATM", "MA", "ORD"].slice(0, markers);
    });
    const env = await sealedEnvWithViewModels({ bd, extra: { rowMx, est, split: true } });
    const vm = (await loadSealedTop20ViewModel((await pinPublicSnapshot(env)) as any, NOW))!;
    vm.rows.forEach(r => { r.name_zh = ["應用光電科技股份有限公司", "ZHWIKI"]; });
    const bubbles = buildTop20Bubbles(vm);
    expect(bytes(bubbles[0])).toBeLessThanOrEqual(TOP20_SUMMARY_BUDGET[0]);
    expect(bytes(bubbles[1])).toBeLessThanOrEqual(TOP20_SUMMARY_BUDGET[1]);
    const msgs = buildTop20FlexFromViewModel(vm);
    assertLineMessages(msgs);
    expect(msgs.length).toBe(5);
    for (const m of msgs) expect(bytes(m)).toBeLessThanOrEqual(46_000);
    const all = texts(msgs);
    for (const label of ["營收 YoY ", "2Y 年化 "]) expect(all.filter(t => t.replace("｜", "") === label).length, label).toBe(20);
    expect(all.some(t => /成長分|股價成長估/.test(t))).toBe(false);
    expect(all.filter(t => t === "-123.4%" || t === "+157.4%").length, "ROIC pill and 2Y value present").toBeGreaterThan(0);
    expect(all.filter(t => /^ROIC /.test(t)).length, "the ROIC pill survives the trimming on every row").toBe(20);
    expect(all.filter(t => /^訂單估 12M /.test(t)).length).toBe(20);
    expect(all.filter(t => /^(13F|ATM|併購|訂單消息)$/.test(t)).length, "the marker pills went first, from the right").toBeLessThan(20 * markers);
    expect(JSON.stringify(buildTop20Bubbles(vm))).toBe(JSON.stringify(bubbles));   // deterministic
  });

  // R31 G2: the Worker (free plan, 10 ms CPU) must not serialise a 23 KB bubble once per trimmed pill
  async function worstVm(markers: number, nameChars: number) {
    const probe = await sealedEnvWithViewModels({});
    const base = (await loadSealedTop20ViewModel((await pinPublicSnapshot(probe)) as any, NOW))!;
    const rowMx: Record<string, any> = {}, est: Record<string, any> = {}, bd: Record<string, string[]> = {};
    base.rows.forEach(r => {
      rowMx[r.ticker] = { roic: -123.4, dr: 101.2, fm: -112.5, r2: 157.4, pc: 108.1 };
      est[r.ticker] = { rev: [3, "USD", 1.2e9], ord: [2, "USD", 12.3e9], px: ["QUOTED", -18.5] };
      bd[r.ticker] = ["13F", "ATM", "MA", "ORD"].slice(0, markers);
    });
    const vm = (await loadSealedTop20ViewModel((await pinPublicSnapshot(await sealedEnvWithViewModels({ bd, extra: { rowMx, est, split: true } }))) as any, NOW))!;
    vm.rows.forEach(r => { r.name_zh = ["應".repeat(nameChars), "ZHWIKI"]; });
    return vm;
  }

  it("the trimming serialises each summary bubble at most 4 times, however many pills it drops, and gives the same bytes as the exact check", async () => {
    for (const [markers, chars] of [[3, 24], [4, 12], [4, 6]] as const) {
      const vm = await worstVm(markers, chars);
      buildTop20Bubbles(vm);   // warm: the fixed pill sizes are measured once per isolate
      const spy = vi.spyOn(JSON, "stringify");
      const bubbles = buildTop20Bubbles(vm);
      const calls = spy.mock.calls.length;
      spy.mockRestore();
      expect(calls, `${markers} markers, ${chars} chars`).toBeLessThanOrEqual(8);   // two summary bubbles x 4 (the estimate plus up to three exact checks)
      expect(bytes(bubbles[0])).toBeLessThanOrEqual(TOP20_SUMMARY_BUDGET[0]);
      expect(bytes(bubbles[1])).toBeLessThanOrEqual(TOP20_SUMMARY_BUDGET[1]);
      expect(bytes(bubbles[0]), "trimmed no more than needed").toBeGreaterThan(TOP20_SUMMARY_BUDGET[0] - 700);
    }
  });

  it("the worst case builds in a few milliseconds (warm median under the 10 ms CPU limit; the number goes to the handback)", async () => {
    const vm = await worstVm(4, 12);
    buildTop20Bubbles(vm);
    const times: number[] = [];
    for (let i = 0; i < 9; i++) { const t0 = performance.now(); buildTop20Bubbles(vm); times.push(performance.now() - t0); }
    times.sort((a, b) => a - b);
    process.stderr.write(`TOP20_WORST_WARM_MS median ${times[4]!.toFixed(2)} max ${times[8]!.toFixed(2)}\n`);
    expect(times[4]!).toBeLessThan(5);
  });

  it("the normal fixture (small enough to need no trimming) still builds the committed preview", async () => {
    const { top20 } = await world();
    expect(JSON.stringify(buildTop20FlexFromViewModel(top20)) + "\n").toBe(readFileSync(resolve(__dirname, "../../docs/v351-card-previews/top20.json"), "utf-8"));
  });

  it("figures follow 紅漲綠跌 and a zero move is neutral grey with no red", async () => {
    const { top20 } = await world();
    const msgs = buildTop20FlexFromViewModel(top20);
    expect(colorsOf(msgs, "+57.4%")).toContain(T.up);
    expect(colorsOf(msgs, "-8.2%")).toContain(T.down);
    expect(colorsOf(msgs, "—").every(c => c === T.subtle)).toBe(true);
    const flat = structuredClone(top20);
    flat.rows[0]!.revenue_yoy = 0; flat.rows[0]!.mx = { ...flat.rows[0]!.mx, r2: 0 }; flat.rows[0]!.est = { rev: null, ord: null, px: null };
    const zero = buildTop20FlexFromViewModel(flat);
    for (const text of ["+0.0%"]) { const c = colorsOf(zero, text); expect(c.length, text).toBeGreaterThan(0); expect(c.every(x => x === T.flat), text).toBe(true); }
    expect([signColor("+0.0%"), signColor("-0.0%"), signColor("+0%")]).toEqual([T.flat, T.flat, T.flat]);
  });

  it("a pill is a grey token chip; an alert pill is amber, never the up red", () => {
    expect((pill("ROIC 22.1%") as Json).backgroundColor).toBe(TOKENS.pill);
    const alert = pill("風險", "alert") as Json;
    expect([alert.backgroundColor, alert.contents[0].color]).toEqual([TOKENS.alertTint, TOKENS.alert]);
    expect(TOKENS.alert).not.toBe(TOKENS.up);
  });
});

describe("M5 company card metrics block", () => {
  it("shows ROIC, ROE, debt ratio, FCF, 2Y price and the prepayment coverage with period end and filing, and a dash with a reason for each missing one", async () => {
    const { env, t } = await world();
    const msgs = await company(env, t);
    assertLineMessages(msgs);
    const all = texts(msgs);
    expect(all).toContain("財務體質指標（SEC XBRL，附期末與申報日）");
    for (const x of ["ROIC（投入資本報酬）", "80.5%", "負債比（負債／資產）", "29.4%", "自由現金流（近四季）", "US$ 59B", "FCF 率（自由現金流／營收）", "-44.3%",
      "股價 2Y 年化報酬", "-8.2%", "營收 2Y 年複合成長", "+130.3%", "as of 2026-09-03｜申報 2026-10-09", "價格 as of 2026-11-27（日收盤，非即時）",
      "—（EBITDA 不為正）", "—（無預收款科目）", "預收款／合約負債覆蓋（占近四季營收）", "公司深度資料（逐項附日期與來源）"]) expect(all, x).toContain(x);
    expect(all.some(x => /NO_PREPAYMENTS|EBITDA_NONPOSITIVE|資料暫不可用/.test(x) && x.includes("—"))).toBe(false);
    expect(colorsOf(msgs, "-8.2%")[0]).toBe(T.down);   // a fall is green
  });

  it("a v3.5.0.x seal (no mx) still renders the block as one dash line", async () => {
    const { env, t } = await world({ plain: true });
    const all = texts(await company(env, t));
    expect(all).toContain("財務體質指標（SEC XBRL，附期末與申報日）");
    expect(all).toContain("—（本輪封存未含此資料）");
  });

  it("every metric label stays on the card: a cell the Worker dropped or the seal never sent prints 「—」 (R30 F7)", async () => {
    const { env, t } = await world();
    const view = (await pinPublicSnapshot(env)) as any;
    const raw = JSON.parse(await view.text(["v213:vm:company:v1"]));
    raw.cards[t].mx = { roic: [Infinity, "x", "y"], dr: [29.4, "2026-09-03", "2026-10-09"] };   // roic is invalid, the other seven were never sealed
    const shard = parseV345CompanyViewModel(raw, await sha256Hex(await view.text(["v213:top20-report:latest"])), NOW)!;
    const all = texts(buildCompanyCardFromViewModel(shard, t)!);
    for (const label of ["ROIC（投入資本報酬）", "ROE（股東權益報酬）", "負債比（負債／資產）", "淨負債／EBITDA", "自由現金流（近四季）", "FCF 率（自由現金流／營收）",
      "營收 2Y 年複合成長", "股價 2Y 年化報酬", "預收款／合約負債覆蓋（占近四季營收）"]) expect(all, label).toContain(label);
    expect(all.filter(x => x.startsWith("—（")).length).toBe(8);
    expect(all).toContain("29.4%");
  });

  it("a malformed mx cell is dropped on its own; the card and its other cells survive", async () => {
    const { env, t } = await world();
    const view = (await pinPublicSnapshot(env)) as any;
    const sha = await sha256Hex(await view.text(["v213:top20-report:latest"]));
    const raw = JSON.parse(await view.text(["v213:vm:company:v1"]));
    raw.cards[t].mx = { ...CARD_MX, roic: [Infinity, "x", "y"], dr: "lowercase reason", fcf: [1, "2026-09-03"], r2: [3, "2026-11-27", "2026-11-27"], evil: [1, "2026-01-01", "2026-01-01"] };
    const shard = parseV345CompanyViewModel(raw, sha, NOW)!;
    expect(Object.keys(shard.cards[t]!.mx!).sort()).toEqual(["fm", "nde", "pc", "r2", "rc", "roe"]);
    const top = JSON.parse(await view.text(["v213:vm:top20:v1"]));
    top.rows[0].mx = { roic: "x", dr: 1e9, fm: null, r2: 5, bogus: 1 };
    expect(parseV345Top20ViewModel(top, sha, NOW)!.rows[0]!.mx).toEqual({ r2: 5 });
  });
});

const COLOR_KEYS = new Set(["color", "backgroundColor", "borderColor", "startColor", "endColor", "centerColor"]);
const hexes = (v: unknown, out = new Set<string>()): Set<string> => {
  if (Array.isArray(v)) v.forEach(i => hexes(i, out));
  else if (v && typeof v === "object") for (const [k, x] of Object.entries(v)) { if (COLOR_KEYS.has(k) && typeof x === "string" && x.startsWith("#")) out.add(x.toUpperCase()); else hexes(x, out); }
  return out;
};
/** The palette: every LINE_THEME / TOKENS value plus four documented decorative greys (timeline rail, stacked bars, caution panel border). */
const PALETTE = new Set<string>(([...Object.values(T), ...Object.values(TOKENS)] as unknown[]).filter((v): v is string => typeof v === "string" && v.startsWith("#")).map(v => v.toUpperCase())
  .concat(["#B8BEC6", "#8A919B", "#D5D9DF", "#FED7AA"]));
const macroCard = (rank: number): MacroIndustryCard => ({
  rank, industry_id: `ind_${rank}`, industry_name: `合成產業 ${rank} (Synthetic industry ${rank})`, current_state: "成員營收年增 +26.1%", outlook_12_36m: "價格年增 -3.2%",
  growth: { rate_pct: 26.1, units: "% YoY", period: "2026 Q2", type: "actual", publisher: "SEC", date: "2026-06-30", source_id: "sec-xbrl-frames-revenue", url: "https://example.com/growth", raw_passage: "Synthetic passage" },
  demand_drivers: ["需求 +10.0%"], supply_constraint_chokepoint: "RPO 年增 +86.3%", pricing: "PPI 年增 +45.0%", value_chain_position: "SIC 3571", beneficiaries_key_suppliers: ["A", "B"],
  catalysts: { m6: "下次檢查 2026-11-12", y1: "每季更新", y2: "無已公告事件" }, risks_lifecycle: "存貨年增超過營收 10 個百分點",
  opportunity_score: 90 - rank * 7, confidence: { data_completeness: 80, source_independence: 67, verification_status: "VERIFIED" },
});

describe("M3 design system on the Top20, company, macro and options cards", () => {
  const cards = async () => {
    const { env, top20, t } = await world();
    const stamp = (fixture as Json).stamp as string;
    const cycle = structuredClone((fixture as Json).cases.yahoo_monthly_full);
    admitSyntheticTickers(cycle.ticker);
    const options = buildCoveredCallMessages(validateCoveredCallCycle(cycle, Date.parse(stamp) + 60_000, stamp, "monthly") as never, "每月期權", "flex");
    const macro = buildMacroTop5OverviewFlex({ title: "TOP5產業總覽", generated_at: "2026-09-25T12:00:00Z", horizon: "12-36M", qualified_count: 5, shortfall: 0, status: "ADMITTED_TOP5", industries: [1, 2, 3, 4, 5].map(macroCard) });
    return { Top20: buildTop20FlexFromViewModel(top20), Company: await company(env, t), Macro: macro, Options: options } as Record<string, unknown[]>;
  };

  it("every card has the dark header band, bold figures, a separator, pill badges and grey footnotes", async () => {
    for (const [name, msgs] of Object.entries(await cards())) {
      assertLineMessages(msgs as any);
      const bubbles = nodes(msgs, n => n.type === "bubble");
      expect(bubbles.length, name).toBeGreaterThan(0);
      for (const b of bubbles) expect(b.header?.backgroundColor, `${name} header band`).toBe(T.headerBackground);
      expect(nodes(msgs, n => n.weight === "bold").length, `${name} bold`).toBeGreaterThan(0);
      expect(nodes(msgs, n => n.type === "separator").length, `${name} separators`).toBeGreaterThan(0);
      expect(nodes(msgs, n => n.type === "box" && n.cornerRadius === "xxl" && typeof n.backgroundColor === "string").length, `${name} pills`).toBeGreaterThan(0);
      expect(nodes(msgs, n => n.type === "text" && n.size === "xxs" && n.color === T.subtle).length, `${name} footnotes`).toBeGreaterThan(0);
    }
  });

  it("the Top20 and company bodies title every section", async () => {
    const c = await cards();
    for (const title of ["10-K 申報資料", "收盤報價"]) expect(texts(c.Top20), title).toContain(title);
    for (const title of ["10-K 申報資料", "財務體質指標（SEC XBRL，附期末與申報日）", "公司深度資料（逐項附日期與來源）"]) expect(texts(c.Company), title).toContain(title);
  });

  it("colours come only from the design tokens (and four documented decorative greys)", async () => {
    for (const [name, msgs] of Object.entries(await cards())) expect([...hexes(msgs)].filter(h => !PALETTE.has(h)), name).toEqual([]);
  });

  it("every message of every card type stays under the carousel byte limit", async () => {
    for (const [name, msgs] of Object.entries(await cards())) for (const m of msgs) expect(bytes(m), name).toBeLessThanOrEqual(46_000 + LINE_CAROUSEL_FRAME_BYTES);
  });

  it.runIf(!!process.env.V351_WRITE_PREVIEWS)("writes one JSON preview per card type", async () => {
    const dir = resolve(process.env.V351_WRITE_PREVIEWS!);
    mkdirSync(dir, { recursive: true });
    for (const [name, msgs] of Object.entries(await cards())) writeFileSync(resolve(dir, `${name.toLowerCase()}.json`), JSON.stringify(msgs) + "\n", "utf-8");   // compact: paste it into the LINE Flex Simulator
  });
});

describe("M6 carry-over: zero-move grey and amber alerts survive the redesign", () => {
  it("red means up and nothing else: alert, shortfall and risk tokens are amber and differ from the up red", () => {
    expect([T.negative, T.paleNegative, T.headerAlert]).toEqual([TOKENS.alert, TOKENS.alertTint, TOKENS.alertOnDark]);
    for (const c of [TOKENS.alert, TOKENS.alertTint, TOKENS.alertOnDark, T.caution, T.paleCaution, T.cycleCaution, T.cycleCautionText]) expect(c.toUpperCase()).not.toBe(TOKENS.up.toUpperCase());
    const alert = hexes(noticeBanner("negative", "短缺", "內容"));
    expect([...alert].sort()).toEqual([T.ink, TOKENS.alert, TOKENS.alertTint].map(c => c.toUpperCase()).sort());   // amber rail and title on the amber tint, ink body text
    expect([...hexes(noticeBanner("caution", "注意", "內容"))].includes(TOKENS.up.toUpperCase())).toBe(false);
  });

  it("the caution banner of a name without bound annual facts renders in the caution tokens, never the up red", async () => {
    const { env } = await world();
    const view = (await pinPublicSnapshot(env)) as any;
    const raw = JSON.parse(await view.text(["v213:vm:company:v1"]));
    const unbound = Object.values(raw.cards as Record<string, Json>).find(c => c.state !== "SEC_10K_TWO_YEAR_BOUND");
    expect(unbound, "the fixture universe must hold a name without bound annual facts").toBeDefined();
    const shard = parseV345CompanyViewModel(raw, await sha256Hex(await view.text(["v213:top20-report:latest"])), NOW)!;
    const msgs = buildCompanyCardFromViewModel(shard, unbound!.ticker)!;
    const banner = nodes(msgs, n => n.type === "box" && n.layout === "horizontal" && n.backgroundColor === T.paleCaution);
    expect(banner.length).toBeGreaterThan(0);
    expect([...hexes(banner)].includes(TOKENS.up.toUpperCase())).toBe(false);
  });
});
