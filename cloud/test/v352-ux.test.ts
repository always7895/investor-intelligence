// v3.5.2 UX phase A: flag OFF = the 3a6ded9 payloads byte for byte; flag ON = the minimal Top20 and the company deep card
// (no score, 「—」 plus reason, tokens only, AA contrast, byte limits). Set V352_WRITE_PREVIEWS=<dir> to write the proposed-card JSON (rendered by tools/flex_preview.py).
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { assertLineMessages, LINE_CAROUSEL_FRAME_BYTES } from "../src/line-messages";
import { LINE_THEME as T } from "../src/v213/line-theme";
import { TOKENS } from "../src/v213/design-tokens";
import { buildCompanyCardFromViewModel, buildTop20FlexFromViewModel, parseEstimateLadders } from "../src/v213/v345-view-models";
import { buildV342MenuMessages } from "../src/v213/v342-menu";
import { V342_NO_FREE_FORM_REPLY } from "../src/v213/v342-sec-growth";
import { topEvent, V352_FREE_FORM_REPLY, type UxEvent } from "../src/v213/v352-ux";
import { resetAdmissionToReal } from "./synthetic-option-admission";
import { fakeNow, hexOf, offPayloads } from "./v352-world";
import { MOCK, uxWorld } from "./v352-ux-world";

vi.mock("../src/v213/public-options-admission", async importOriginal => {
  const real = await importOriginal<typeof import("../src/v213/public-options-admission")>();
  return { ...real, admitPublicOption: vi.fn(real.admitPublicOption) };
});
beforeEach(() => { resetAdmissionToReal(); fakeNow(); });
afterEach(() => { vi.useRealTimers(); });

type Json = Record<string, any>;
const bytes = (v: unknown) => new TextEncoder().encode(JSON.stringify(v)).length;
const nodes = (v: unknown, pred: (n: Json) => boolean): Json[] => !v || typeof v !== "object" ? [] : Array.isArray(v) ? v.flatMap(i => nodes(i, pred))
  : [...(pred(v as Json) ? [v as Json] : []), ...Object.values(v).flatMap(i => nodes(i, pred))];
/** Every visible string, spans included. */
const texts = (v: unknown): string[] => nodes(v, n => typeof n.text === "string" && n.type !== "button").map(n => n.text as string);
const baseline = JSON.parse(readFileSync(resolve(__dirname, "fixtures/v352-flag-off-baseline.json"), "utf-8")) as Json;
const RAW_CODE = /\b[A-Z][A-Z0-9]{1,}(?:_[A-Z0-9]+)+\b/;
const SCORE = /成長分|分數|評分|score|SCORE/;

describe("flag OFF: byte-identical to the live v3.5.1 (3a6ded9)", () => {
  for (const explicitOff of [false, true]) {
    it(`Top20, company, macro and options payloads match the 3a6ded9 hashes (${explicitOff ? "ux: false passed" : "no option passed"})`, async () => {
      for (const [name, payload] of Object.entries(await offPayloads(explicitOff))) {
        expect(await hexOf(payload), name).toBe(baseline[name].sha256);
        expect(bytes(payload), name).toBe(baseline[name].bytes);
      }
    });
  }
  it("the free-text refusal is the same text", async () => { expect(await hexOf(V342_NO_FREE_FORM_REPLY)).toBe(baseline.FreeText.sha256); });
});

const COLOR_KEYS = new Set(["color", "backgroundColor", "borderColor", "startColor", "endColor", "centerColor"]);
const hexes = (v: unknown, out = new Set<string>()): Set<string> => {
  if (Array.isArray(v)) v.forEach(i => hexes(i, out));
  else if (v && typeof v === "object") for (const [k, x] of Object.entries(v)) { if (COLOR_KEYS.has(k) && typeof x === "string" && x.startsWith("#")) out.add(x.toUpperCase()); else hexes(x, out); }
  return out;
};
const PALETTE = new Set<string>(([...Object.values(T), ...Object.values(TOKENS)] as unknown[]).filter((v): v is string => typeof v === "string" && v.startsWith("#")).map(v => v.toUpperCase()));
const lum = (hex: string) => { const [r, g, b] = [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16) / 255).map(c => c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4); return 0.2126 * r! + 0.7152 * g! + 0.0722 * b!; };
const ratio = (a: string, b: string) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x! + 0.05) / (y! + 0.05); };
const BIG = new Set(["xl", "xxl", "3xl", "4xl", "5xl"]);
/** WCAG AA of every text against its nearest ground (a gradient counts as the worst of its stops); large sizes need 3:1, the rest 4.5:1. */
function contrastFailures(v: unknown, grounds: string[] = ["#FFFFFF"], out: string[] = []): string[] {
  if (Array.isArray(v)) { v.forEach(i => contrastFailures(i, grounds, out)); return out; }
  if (!v || typeof v !== "object") return out;
  const n = v as Json;
  if (n.type === "button") return out;
  let g = grounds;
  if (n.type === "box" && (n.backgroundColor || n.background)) g = [...(n.backgroundColor ? [String(n.backgroundColor)] : []), ...(n.background ? [n.background.startColor, n.background.centerColor, n.background.endColor].filter(Boolean) : [])];
  const check = (text: string, color: string | undefined, size: string | undefined) => {
    if (!color) return;
    for (const bg of g) if (ratio(color, bg) < (BIG.has(size ?? "") ? 3 : 4.5)) out.push(`${text.slice(0, 20)} ${color} on ${bg} = ${ratio(color, bg).toFixed(2)}`);
  };
  if (n.type === "text" && typeof n.text === "string") check(n.text, n.color, n.size);
  if (n.type === "text" && Array.isArray(n.contents)) for (const s of n.contents) check(s.text, s.color ?? n.color, s.size ?? n.size);
  for (const x of Object.values(n)) if (x && typeof x === "object") contrastFailures(x, g, out);
  return out;
}

describe("flag ON: Top20 (minimal)", () => {
  it("21 bubbles (head + 20 cards) in at most 5 messages; every card is small, every carousel inside the Flex limits", async () => {
    const { top20, ux } = await uxWorld();
    const msgs = buildTop20FlexFromViewModel(top20, { ux });
    assertLineMessages(msgs);
    expect(msgs.length).toBeLessThanOrEqual(5);
    const bubbles = nodes(msgs, n => n.type === "bubble");
    expect(bubbles.length).toBe(21);
    for (const m of msgs) expect(bytes(m)).toBeLessThanOrEqual(46_000 + LINE_CAROUSEL_FRAME_BYTES);
    for (const b of bubbles) expect(bytes(b)).toBeLessThanOrEqual(5_000);
    expect(JSON.stringify(msgs)).not.toBe(JSON.stringify(buildTop20FlexFromViewModel(top20)));
  });

  it("the rule-set OOS figure appears once, at the top, and not on any card", async () => {
    const { top20, ux } = await uxWorld();
    const [head, ...cards] = nodes(buildTop20FlexFromViewModel(top20, { ux }), n => n.type === "bubble");
    const t = texts(head);
    expect(t).toContain("規則組 OOS 年化（n=64）");
    expect(t).toContain("+18.4%");
    expect(t.some(x => x.startsWith("研究範圍：原 B8.2") && x.includes("候選") && x.includes("最新年度申報"))).toBe(true);
    expect(t).toContain("MOCK");
    expect(cards.flatMap(c => texts(c)).filter(x => x.includes("OOS"))).toEqual([]);
    const none = nodes(buildTop20FlexFromViewModel(top20, { ux: { ...ux, oos: undefined } }), n => n.type === "bubble")[0]!;
    expect(texts(none)).toContain("—");
    expect(texts(none).some(x => x.startsWith("尚未提供"))).toBe(true);
  });

  it("each card shows only the five labelled figures and one event chip, and nothing from the deep card", async () => {
    const { top20, ux } = await uxWorld();
    const cards = nodes(buildTop20FlexFromViewModel(top20, { ux }), n => n.type === "bubble").slice(1);
    expect(cards.length).toBe(20);
    for (const [i, card] of cards.entries()) {
      const t = texts(card.body);
      for (const label of ["營收成長預估 12M", "估值空間（模型）12M", "成長潛力", "1Y 報酬", "2Y 年化報酬"]) expect(t, `rank ${i + 1} ${label}`).toContain(label);
      for (const deep of ["6M", "ROIC", "負債比", "FCF 率", "預收款覆蓋", "淨利率", "訂單估", "基本面", "報酬"]) expect(t, `rank ${i + 1} ${deep}`).not.toContain(deep);
      expect(texts(card.header)).toContain(`#${i + 1}`);
      expect(nodes(card.body, n => n.type === "box" && n.cornerRadius === "xxl").length, `rank ${i + 1} chips`).toBeLessThanOrEqual(1);
      const buttons = nodes(card.footer, n => n.type === "button");
      expect(buttons.map(b => b.action.label)).toEqual(["完整報告"]);
      expect(buttons[0]!.action.text).toBe(`Top20 公司 ${texts(card.header)[1]}`);
    }
  });

  it("the figures are the right ones: ladder growth, valuation band with its label, potential with its trend, 1Y and 2Y actuals", async () => {
    const { top20, ux } = await uxWorld();
    const cards = nodes(buildTop20FlexFromViewModel(top20, { ux }), n => n.type === "bubble").slice(1);
    const mu = texts(cards[0]!.body).join("|");
    expect(mu).toContain("+12.0%");   // rev.g12 of rank 1
    expect(mu).toMatch(/區間 -32\.?0?% ～ \+30\.?0?%｜模型估、非共識|區間 -32% ～ \+30%｜模型估、非共識/);
    expect(mu).toContain("高");
    expect(mu).toContain("加速");
    expect(mu).toContain("+143%");   // 1Y
    expect(mu).toContain("+61.4%");   // 2Y annualised
    const colorOfText = (card: Json, text: string) => nodes(card, n => n.text === text)[0]!.color;
    expect(colorOfText(cards[0]!, "加速")).toBe(TOKENS.up);
    expect(colorOfText(cards[1]!, "持平")).toBe(TOKENS.neutral);
    expect(colorOfText(cards[2]!, "減速")).toBe(TOKENS.down);
  });

  it("no score anywhere (the SEC growth score and the capture score stay hidden) and no raw machine code; the list keeps its order", async () => {
    const { top20, ux } = await uxWorld();
    const msgs = buildTop20FlexFromViewModel(top20, { ux });
    const all = texts(msgs).join("\n");
    expect(all).not.toMatch(SCORE);
    expect(all.match(RAW_CODE)).toBeNull();
    expect(all).not.toMatch(/NO_QUOTE|NO_US_GAAP|PRICE_HISTORY/);
    expect(top20.rows[0]!.score).toBeGreaterThan(0);   // the score still exists in the model and orders the list
    const order = nodes(msgs, n => n.type === "bubble").slice(1).map(c => texts(c.header)[1]);
    expect(order).toEqual(top20.rows.map(r => r.ticker));
  });

  it("a missing figure is 「—」 with its reason in plain Chinese; no estimate falls back to the annual YoY, labelled as not an estimate", async () => {
    const { top20, ux } = await uxWorld();
    const cards = nodes(buildTop20FlexFromViewModel(top20, { ux }), n => n.type === "bubble").slice(1);
    const byTicker = (t: string) => cards.find(c => texts(c.header).includes(t))!;
    const sei = texts(byTicker("SEI").body);
    expect(sei).toContain("—");
    expect(sei).toContain("股價歷史不足兩年");
    expect(texts(byTicker("MTSI").body)).toContain("無報價");
    expect(texts(byTicker("MU").body)).not.toContain("—");   // the featured card is complete
    const thin = nodes(buildTop20FlexFromViewModel(top20, { ux: { news: ux.news, potential: ux.potential, oos: ux.oos } }), n => n.type === "bubble").slice(1);
    const t = texts(thin[0]!.body).join("|");
    expect(t).toMatch(/無預估；改列年度營收 YoY \+\d+%（非預估）/);
    expect(t).toContain("模型估、非共識");
    const noPot = nodes(buildTop20FlexFromViewModel(top20, { ux: { ...ux, potential: undefined } }), n => n.type === "bubble")[1]!;
    expect(texts(noPot.body)).toContain("尚未提供");
  });

  it("the one chip is the most important event: dilution and bad news before deals, orders and good news; the newest of equals", () => {
    const ev = (tag: UxEvent["tag"], date: string): UxEvent => ({ date, tag, text: "t", src: "s" });
    expect(topEvent([ev("利多", "2026-11-26"), ev("ATM", "2026-10-01")])!.tag).toBe("ATM");
    expect(topEvent([ev("利多", "2026-11-26"), ev("利空", "2026-10-01"), ev("併購", "2026-11-01")])!.tag).toBe("利空");
    expect(topEvent([ev("訂單", "2026-11-26"), ev("利多", "2026-11-27")])!.tag).toBe("訂單");
    expect(topEvent([ev("利多", "2026-11-01"), ev("利多", "2026-11-20")])!.date).toBe("2026-11-20");
    expect(topEvent([])).toBeUndefined();
  });

  it("colours come from the design tokens only, and every text passes WCAG AA on its ground", async () => {
    const { top20, ux } = await uxWorld();
    const msgs = buildTop20FlexFromViewModel(top20, { ux });
    expect([...hexes(msgs)].filter(h => !PALETTE.has(h))).toEqual([]);
    expect(contrastFailures(msgs)).toEqual([]);
  });

  it("the estimate ladders of the synthetic world are valid, and a card without them still renders", async () => {
    const { top20, ux } = await uxWorld();
    for (const c of Object.values(ux.cards!)) expect(parseEstimateLadders(structuredClone(c.estimate_ladders))).not.toBeNull();
    expect(nodes(buildTop20FlexFromViewModel(top20, { ux: { news: ux.news, d1: ux.d1 } }), n => n.type === "bubble").length).toBe(21);
  });
});

describe("flag ON: company deep card", () => {
  it("returns, fundamentals, estimates with 成長潛力, dated events with sources, and the 10-K block in one line; no score", async () => {
    const { ux, shardOf } = await uxWorld();
    const { shard } = await shardOf("MU");
    shard.cards.MU = ux.cards!.MU;
    const msgs = buildCompanyCardFromViewModel(shard, "MU", { ux })!;
    assertLineMessages(msgs);
    const t = texts(msgs);
    for (const s of ["報酬", "基本面", "預估（12M）", "事件", "6M", "1Y", "2Y 年化", "營收 YoY", "淨利率", "ROIC", "負債比", "FCF 率", "預收款覆蓋", "營收成長預估", "估值空間（模型）", "成長潛力", "訂單估"]) expect(t, s).toContain(s);
    expect(t.filter(x => x.startsWith("10-K 申報"))).toHaveLength(1);
    const rows = nodes(msgs, n => n.type === "box" && n.layout === "horizontal" && n.cornerRadius === "md" && n.backgroundColor !== undefined && n.backgroundColor !== T.soft);
    expect(rows.length).toBe(7);   // 4 news + order + 424B5 + 13F, all kept (the cap is 8)
    expect(t.join("\n")).toContain("Serenity");
    for (const kept of ["其他資料", "市值 US$ 172", "ROE 61.4%", "淨負債／EBITDA —", "自由現金流 US$ 59B", "營收 2Y 年複合 +130.3%", "原篩選層 memory", "瓶頸層", "公司行動", "ATM 規模", "每週期權", "SEC 8-K 2026-11-02｜US$ 2.4B", "財務比率：期末 2026-09-03｜申報 2026-10-09", "覆蓋 營收 40/61、訂單 22/61、股價 36/61", "，回測帶 ±14%"]) expect(t.join("\n"), kept).toContain(kept);
    expect(t.join("\n")).not.toMatch(SCORE);
    expect(t.join("\n").match(RAW_CODE)).toBeNull();
    expect(nodes(msgs, n => n.action?.type === "uri").every(n => n.action.uri.startsWith("https://www.sec.gov/Archives/edgar/data/"))).toBe(true);
    expect(nodes(msgs, n => n.action?.type === "uri").length).toBeGreaterThanOrEqual(3);   // every sourced event links its filing
    expect(bytes(msgs)).toBeLessThan(18_000);
    expect([...hexes(msgs)].filter(h => !PALETTE.has(h))).toEqual([]);
    expect(contrastFailures(msgs)).toEqual([]);
  });

  it("a name without bound annual facts says so and shows 「—」, never zero growth", async () => {
    const { ux, shardOf } = await uxWorld();
    const { shard } = await shardOf("MU");
    const unbound = Object.values(shard.cards as Record<string, Json>).find(c => c.state !== "SEC_10K_TWO_YEAR_BOUND")!;
    const msgs = buildCompanyCardFromViewModel(shard, unbound.ticker, { ux })!;
    const t = texts(msgs);
    expect(t.some(x => x.startsWith("缺兩期年度財報"))).toBe(true);
    expect(t).toContain("—");
    expect(t.filter(x => x.startsWith("10-K 申報"))).toHaveLength(0);
    expect([...hexes(msgs)].filter(h => !PALETTE.has(h))).toEqual([]);
    expect(contrastFailures(msgs)).toEqual([]);
  });
});

describe("flag ON: free text", () => {
  it("the refusal is plain Chinese: no machine code, names the working commands; the flag-OFF text is untouched", () => {
    expect(V352_FREE_FORM_REPLY).not.toMatch(RAW_CODE);
    for (const s of ["Top20", "選單", "宏觀產業分析"]) expect(V352_FREE_FORM_REPLY).toContain(s);
    expect(V342_NO_FREE_FORM_REPLY).toContain("NO_QUOTE");
  });
});

describe("R34 fix round 1", () => {
  const cardOf = async (ux: any, ticker: string, patch: (c: Json) => void) => {
    const { shardOf } = await uxWorld();
    const { shard } = await shardOf(ticker);
    shard.cards[ticker] = structuredClone(ux.cards[ticker]);
    patch(shard.cards[ticker]);
    return texts(buildCompanyCardFromViewModel(shard, ticker, { ux })!).join("\n");
  };
  const PATH = "1633978/000119312526442758/d163169dex991.htm";

  it("F1: with no joined card (the Worker path) a sealed marker shows as a chip, never 「近期無已確認事件」", async () => {
    const { top20 } = await uxWorld();
    top20.rows[0]!.bd = ["13F", "ATM"];
    top20.rows[1]!.bd = ["ORD"];
    delete (top20.rows[2] as any).bd;
    const cards = nodes(buildTop20FlexFromViewModel(top20, { ux: {} }), n => n.type === "bubble").slice(1);
    const t0 = texts(cards[0]!.body), t1 = texts(cards[1]!.body), t2 = texts(cards[2]!.body);
    expect(t0).toContain("ATM");   // the most important marker is the chip
    expect(t0).toContain("有已封存的申報或揭露，詳見完整報告");
    expect(t0).not.toContain("近期無已確認事件");
    expect(t1).toContain("訂單");
    expect(t2).toContain("近期無已確認事件");   // no marker, no event: the honest empty state
  });

  it("F2: the deep card keeps the 10-Q ATM sold amount and basis, the shelf cap, the 13F change and value, and the 8-K buyer label", async () => {
    const { ux } = await uxWorld();
    const t = await cardOf(ux, "MU", c => {
      c.dc.atm = { sh: ["S-3", "2026-10-28", PATH, 5e8], q: ["2026-11-06", "sold shares", 1.2e8, "tag", PATH], p: ["2026-10-15", PATH, 1, 1.5e9] };
      c.dc.on = [["2026-11-02", "The Company received an order from Acme for chips.", 2.4e9, "Acme", PATH]];
    });
    for (const s of ["已售 US$ 120M（XBRL 標記）", "封面上限 US$ 500M", "SEC 13F-HR 2026-09-30｜變動 +12.0%｜US$ 310M（非即時，含買權名目價值）", "持倉加碼（季末）", "客戶 Acme"]) expect(t, s).toContain(s);
    const t2 = await cardOf(ux, "MU", c => { c.dc.atm = { sh: ["S-3ASR", "2026-10-28", PATH, null] }; });
    expect(t2).toContain("自動貨架，未載明金額上限");
  });

  it("F3: the newest event of every type is kept before news fills the rows, in the deep card and for the Top20 chip", async () => {
    const { top20, ux } = await uxWorld();
    const many: UxEvent[] = Array.from({ length: 12 }, (_, i) => ({ date: `2026-11-${String(26 - i).padStart(2, "0")}`, tag: i % 2 ? "利空" : "利多", text: `${MOCK}｜新聞 ${i}`, src: `${MOCK} 新聞分類器` }));
    const heavy = { ...ux, news: { MU: many } };
    const t = await cardOf(heavy, "MU", c => { c.dc.ma = [["425", "2026-09-01", PATH]]; c.dc.atm.sh = ["S-3", "2026-08-01", PATH, 5e8]; });
    for (const tag of ["ATM", "併購", "訂單", "13F"]) expect(t, tag).toContain(tag);   // all older than the 12 news rows
    const { shardOf } = await uxWorld();
    const { shard } = await shardOf("MU");
    shard.cards.MU = structuredClone(ux.cards!.MU);
    (shard.cards.MU as any).dc.ma = [["425", "2026-09-01", PATH]];
    const msgs = buildCompanyCardFromViewModel(shard, "MU", { ux: heavy })!;
    expect(nodes(msgs, n => n.type === "box" && n.layout === "horizontal" && n.cornerRadius === "md" && n.backgroundColor !== undefined && n.backgroundColor !== T.soft).length).toBe(8);
    expect(bytes(msgs)).toBeLessThan(20_000);
    const top = nodes(buildTop20FlexFromViewModel(top20, { ux: heavy }), n => n.type === "bubble").slice(1)[0]!;
    expect(texts(top.body)).toContain("ATM");   // an old ATM filing still wins the chip over 12 newer news rows
  });

  it("F4: with the flag ON the text path shows no score and no machine code", async () => {
    const { world351 } = await import("./v352-world");
    const { buildV342Top20Messages, formatV342Company, readV342Sealed, v342SecLineAnswer } = await import("../src/v213/v342-sec-growth");
    const { env } = await world351();
    const on = { ...env, V352_UX: "1" } as any;
    const doc = (await readV342Sealed(env))!;
    const all = [JSON.stringify(buildV342Top20Messages(doc, true)), formatV342Company(doc, "MU", true), formatV342Company(doc, "NVDA", true)].join("\n");
    expect(all).not.toMatch(SCORE);
    expect(all).not.toMatch(/NO_QUOTE/);
    expect(all).toContain("年度營收 YoY");
    for (const q of ["Top20 文字", "公司"]) {
      const out = await v342SecLineAnswer(on, { normalized: q, raw: q } as any);
      const flat = typeof out === "string" ? out : JSON.stringify(out);
      expect(flat, q).not.toMatch(SCORE);
      expect(flat, q).not.toMatch(/NO_QUOTE/);
    }
    // the flag OFF texts still carry them (the baseline hashes above prove it byte for byte)
    expect(JSON.stringify(buildV342Top20Messages(doc))).toContain("NO_QUOTE");
  });

  it("F9: the Worker layer with V352_UX unset or \"0\" equals the 3a6ded9 baseline; with \"1\" it answers with the new cards", async () => {
    const { world351 } = await import("./v352-world");
    const { buildV342Top20Messages, formatV342Company, readV342Sealed, v342SecLineAnswer } = await import("../src/v213/v342-sec-growth");
    const { V342_COMPANY_USAGE_TEXT } = await import("../src/v213/v342-menu");
    const { env } = await world351();
    const doc = (await readV342Sealed(env))!;
    for (const [k, v] of [["TextTop20", buildV342Top20Messages(doc)], ["TextCompany", formatV342Company(doc, "MU")], ["TextCompanyUnknown", formatV342Company(doc, "ZZZZ")], ["CompanyUsage", V342_COMPANY_USAGE_TEXT]] as const)
      expect(await hexOf(v), k).toBe(baseline[k].sha256);
    for (const [k, q] of [["WorkerTop20", "Top20"], ["WorkerTop20Text", "Top20 文字"], ["WorkerCompany", "Top20 公司 MU"], ["WorkerBare", "MU"]] as const)
      for (const flag of [undefined, "0"]) {
        const out = await v342SecLineAnswer({ ...env, ...(flag ? { V352_UX: flag } : {}) } as any, { normalized: q, raw: q } as any);
        expect(await hexOf(out), `${k} ${flag}`).toBe(baseline[`${k}${flag === undefined ? "" : "_0"}`].sha256);
      }
    const on = { ...env, V352_UX: "1" } as any;
    const top = (await v342SecLineAnswer(on, { normalized: "Top20", raw: "Top20" } as any)) as any[];
    expect(top.length).toBeLessThanOrEqual(5);
    expect(JSON.stringify(top)).not.toMatch(SCORE);
    expect(texts(top).join("\n")).toContain("規則組 OOS 年化");
    expect(texts(top).join("\n")).not.toContain("MOCK");   // nothing synthetic reaches the Worker
    const co = (await v342SecLineAnswer(on, { normalized: "Top20 公司 MU", raw: "Top20 公司 MU" } as any)) as any[];
    expect(texts(co)).toContain("基本面");
    expect(await v342SecLineAnswer(on, { normalized: "公司", raw: "公司" } as any)).not.toContain("NO_QUOTE");
  });

  it("F5: a negative figure keeps its sign and a rounded-up unit does not read 1000B", async () => {
    const { ux } = await uxWorld();
    const t = await cardOf(ux, "MU", c => { c.mx.fcf = [-5.9e10, "2026-09-03", "2026-10-09"]; c.q.mc = 999.6e9; });
    expect(t).toContain("自由現金流 -US$ 59B");
    expect(t).toContain("市值 US$ 1T");
    expect(t).not.toContain("1000B");
  });

  it("F6: the footer labels the valuation as model-based, not every figure", async () => {
    const { top20, ux } = await uxWorld();
    const all = texts(buildTop20FlexFromViewModel(top20, { ux })).join("\n");
    expect(all).toContain("估值為模型估、非共識");
  });
});

describe("preview JSON", () => {
  it.runIf(!!process.env.V352_WRITE_PREVIEWS)("writes the proposed cards and the current text replies", async () => {
    const dir = resolve(process.env.V352_WRITE_PREVIEWS!);
    mkdirSync(dir, { recursive: true });
    const { top20, ux, shardOf } = await uxWorld();
    const { shard } = await shardOf("MU");
    shard.cards.MU = ux.cards!.MU;
    shard.cards.AAOI = ux.cards!.AAOI;
    const unbound = Object.values(shard.cards as Record<string, Json>).find(c => c.state !== "SEC_10K_TWO_YEAR_BOUND")!;
    const put = (name: string, msgs: unknown) => writeFileSync(resolve(dir, `${name}.json`), JSON.stringify(msgs) + "\n", "utf-8");
    put("top20", buildTop20FlexFromViewModel(top20, { ux }));
    put("company-MU", buildCompanyCardFromViewModel(shard, "MU", { ux }));
    put("company-AAOI", buildCompanyCardFromViewModel(shard, "AAOI", { ux }));
    put("company-unbound", buildCompanyCardFromViewModel(shard, unbound.ticker, { ux }));
    put("free-text", [{ type: "text", text: V352_FREE_FORM_REPLY }]);
    put("current-free-text", [{ type: "text", text: V342_NO_FREE_FORM_REPLY }]);
    put("current-menu", buildV342MenuMessages(false));
  });
});
