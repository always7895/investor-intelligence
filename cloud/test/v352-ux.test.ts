// v3.5.2 UX phase A: flag OFF = the merged flag-OFF payloads (T3 plus the S14 wording) byte for byte; flag ON = the minimal Top20 and the company deep card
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

describe("flag OFF: byte-identical to the merged flag-OFF output (d3ad15a plus the S14 wording fixes)", () => {
  for (const explicitOff of [false, true]) {
    it(`Top20, company, macro and options payloads match the merged flag-OFF baseline (${explicitOff ? "ux: false passed" : "no option passed"})`, async () => {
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

describe("flag ON: Top20 (phase A2: cover, five big cards, one list bubble)", () => {
  const bubblesOf = (msgs: unknown) => nodes(msgs, n => n.type === "bubble");
  it("7 bubbles in at most 3 messages; every bubble and carousel inside the Flex limits", async () => {
    const { top20, ux } = await uxWorld();
    const msgs = buildTop20FlexFromViewModel(top20, { ux });
    assertLineMessages(msgs);
    expect(msgs.length).toBeLessThanOrEqual(3);
    const bubbles = bubblesOf(msgs);
    expect(bubbles.length).toBe(7);
    for (const m of msgs) expect(bytes(m)).toBeLessThanOrEqual(46_000 + LINE_CAROUSEL_FRAME_BYTES);
    for (const b of bubbles.slice(0, 6)) expect(bytes(b)).toBeLessThanOrEqual(5_000);
    expect(bytes(bubbles[6])).toBeLessThanOrEqual(16_000);   // the list of 15 rows
    expect(JSON.stringify(msgs)).not.toBe(JSON.stringify(buildTop20FlexFromViewModel(top20)));
  });

  it("worst case: 12-character names, every event kind, long texts: still 3 messages or fewer and inside the limits", async () => {
    const { top20, ux } = await uxWorld();
    for (const r of top20.rows) (r as any).name_zh = ["長長長長長長長長長長長長", "MOCK"];
    const long = (): UxEvent[] => [4, 3, 2, 1].map(d => ({ date: `2026-11-2${d}`, tag: "利多" as const, text: `${MOCK}｜${"長".repeat(60)}`, src: `${MOCK} 新聞分類器，來源名稱很長很長很長很長` }));
    const heavy = { ...ux, news: Object.fromEntries(top20.rows.map(r => [r.ticker, long()])) };
    const msgs = buildTop20FlexFromViewModel(top20, { ux: heavy });
    assertLineMessages(msgs);
    expect(msgs.length).toBeLessThanOrEqual(3);
    for (const m of msgs) expect(bytes(m)).toBeLessThanOrEqual(46_000 + LINE_CAROUSEL_FRAME_BYTES);
    for (const b of bubblesOf(msgs)) expect(bytes(b)).toBeLessThanOrEqual(16_000);
  });

  it("the cover shows 規則組樣本外回測年化 (64 期) once, with the coverage line, and no card repeats it", async () => {
    const { top20, ux } = await uxWorld();
    const [head, ...rest] = bubblesOf(buildTop20FlexFromViewModel(top20, { ux }));
    const t = texts(head);
    expect(t).toContain("規則組樣本外回測年化（64 期）");
    expect(t).toContain("+18.4%");
    expect(t).toContain("MOCK");
    expect(t.some(x => x.startsWith("研究範圍：原 B8.2") && x.includes("候選") && x.includes("最新年度申報"))).toBe(true);
    expect(rest.flatMap(c => texts(c)).filter(x => x.includes("樣本外"))).toEqual([]);
    const none = bubblesOf(buildTop20FlexFromViewModel(top20, { ux: { ...ux, oos: undefined } }))[0]!;
    expect(texts(none)).toContain("—");
    expect(texts(none).some(x => x.startsWith("尚未提供"))).toBe(true);
  });

  it("a big card: header with the merged potential pill, then 模型試算報酬, 營收成長預估, 2Y 年化; no 1Y row; an event row only when an event exists", async () => {
    const { top20, ux } = await uxWorld();
    const cards = bubblesOf(buildTop20FlexFromViewModel(top20, { ux })).slice(1, 6);
    for (const [i, card] of cards.entries()) {
      expect(texts(card.header)).toContain(`#${i + 1}`);
      expect(texts(card.header).some(x => /^成長潛力 [高中低]・(加速|持平|減速)$/.test(x)), `rank ${i + 1} pill`).toBe(true);
      const t = texts(card.body);
      const at = ["模型試算報酬（12M）", "營收成長預估（12M）", "2Y 年化報酬（日收盤）"].map(s => t.indexOf(s));
      expect(at.every(x => x >= 0) && [...at].sort((a, b) => a - b).join() === at.join(), `rank ${i + 1} order`).toBe(true);
      expect(t.filter(x => x === "成長潛力"), "no separate potential row").toEqual([]);
      for (const gone of ["1Y 報酬", "1Y", "6M", "ROIC", "FCF 率", "近期無已確認事件", "估值空間（模型）12M"]) expect(t, `rank ${i + 1} ${gone}`).not.toContain(gone);
      expect(nodes(card.footer, n => n.type === "button").map(b => b.action.label)).toEqual(["完整報告"]);
    }
    const mu = texts(cards[0]!.body).join("|");
    expect(mu).toContain("-4.5%");   // the base of rank 1
    expect(mu).toContain("熊 -32.0% ／ 牛 +30.0%｜歷史倍數試算，非目標價");
    expect(mu).toContain("+12.0%");
    expect(mu).toContain("US$ 6B｜趨勢法");
    expect(mu).toContain("+61.4%");
    expect(texts(cards[0]!.header)).toContain("成長潛力 高・加速");
    expect(nodes(cards[0]!.body, n => n.type === "box" && n.layout === "horizontal" && n.cornerRadius === "sm").length).toBe(1);   // MU has an event
    expect(nodes(cards[4]!.body, n => n.type === "box" && n.layout === "horizontal" && n.cornerRadius === "sm").length).toBe(0);   // SEI has none: no row, no empty-state line
  });

  it("the list bubble holds ranks 6-20, one tappable row each: rank, ticker, short name, 模型試算 12M, 2Y 年化, potential pill", async () => {
    const { top20, ux } = await uxWorld();
    const list = bubblesOf(buildTop20FlexFromViewModel(top20, { ux }))[6]!;
    const rows = nodes(list.body, n => n.type === "box" && n.action?.type === "message");
    expect(rows.length).toBe(15);
    expect(rows.map(r => r.action.text)).toEqual(top20.rows.slice(5).map(r => `Top20 公司 ${r.ticker}`));
    const first = texts(rows[0]).join("|");   // AAOI, rank 6
    for (const s of ["6", "AAOI", "應用光電", "+70.1%", "高・減速"]) expect(first, s).toContain(s);
    expect(texts(list.header)).toContain("#6–20");
    for (const h of ["試算 12M", "2Y 年化", "潛力"]) expect(texts(list.body), h).toContain(h);
    const mtsi = texts(rows.find(r => r.action.text.endsWith("MTSI"))!);
    expect(mtsi.filter(x => x === "—").length).toBeGreaterThanOrEqual(1);   // no quote: no 2Y figure
  });

  it("no score anywhere and no raw machine code; the old names are gone; the list keeps its order", async () => {
    const { top20, ux } = await uxWorld();
    const msgs = buildTop20FlexFromViewModel(top20, { ux });
    const all = texts(msgs).join("\n");
    expect(all).not.toMatch(SCORE);
    expect(all.match(RAW_CODE)).toBeNull();
    expect(all).not.toMatch(/NO_QUOTE|NO_US_GAAP|PRICE_HISTORY|估值空間|OOS/);
    expect(top20.rows[0]!.score).toBeGreaterThan(0);   // the score still exists in the model and orders the list
    const order = [...bubblesOf(msgs).slice(1, 6).map(c => texts(c.header)[1]), ...nodes(bubblesOf(msgs)[6], n => n.action?.type === "message").map(r => r.action.text.replace("Top20 公司 ", ""))];
    expect(order).toEqual(top20.rows.map(r => r.ticker));
  });

  it("a missing figure is 「—」 with its reason in plain Chinese; without an estimate the card falls back to the annual YoY, labelled as not an estimate", async () => {
    const { top20, ux } = await uxWorld();
    const cards = bubblesOf(buildTop20FlexFromViewModel(top20, { ux })).slice(1, 6);
    const sei = texts(cards[4]!.body);
    expect(sei).toContain("—");
    expect(sei).toContain("股價歷史不足兩年");
    (top20.rows[0] as any).est = { ...(top20.rows[0] as any).est, rev: null };   // the sealed row carries no revenue estimate: the annual YoY, labelled
    const thin = bubblesOf(buildTop20FlexFromViewModel(top20, { ux: { news: ux.news, potential: ux.potential, oos: ux.oos } })).slice(1, 6);
    expect(texts(thin[0]!.body).join("|")).toMatch(/無預估；改列年度營收 YoY \+\d+%（非預估）/);
    const noPot = bubblesOf(buildTop20FlexFromViewModel(top20, { ux: { ...ux, potential: undefined } }))[1]!;
    expect(texts(noPot.header)).toContain("成長潛力 尚未提供");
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
    expect(bubblesOf(buildTop20FlexFromViewModel(top20, { ux: { news: ux.news, d1: ux.d1 } })).length).toBe(7);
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
    for (const s of ["報酬", "基本面", "預估（12M）", "重要事件", "6M", "1Y", "2Y 年化", "營收 YoY", "淨利率", "毛利率", "ROIC", "FCF 率", "預收款覆蓋", "營收成長預估", "模型試算報酬（12M）", "成長潛力", "訂單估"]) expect(t, s).toContain(s);
    for (const gone of ["負債比", "估值空間（模型）"]) expect(t, gone).not.toContain(gone);
    expect(t.join("\n")).not.toMatch(/ROE|年複合|營收 6M|估值 6M/);
    expect(t).toContain("熊 -32.0% ／ 牛 +30.0%｜歷史倍數試算，非目標價｜P/S 中位法");
    expect(t.filter(x => x.startsWith("10-K 申報"))).toHaveLength(1);
    const rows = nodes(msgs, n => n.type === "box" && n.layout === "horizontal" && n.cornerRadius === "md" && n.backgroundColor !== undefined && n.backgroundColor !== T.soft);
    expect(rows.length).toBe(5);   // 7 event types in the fixture, the cap is 5: the types in priority order
    expect(rows.map(r => texts(r)[0])).toEqual(expect.arrayContaining(["ATM", "利空", "訂單"]));
    expect(t.join("\n")).toContain("Serenity");
    for (const kept of ["其他資料", "市值 US$ 172", "淨負債／EBITDA —", "自由現金流 US$ 59B", "原篩選層 memory", "瓶頸層", "公司行動", "ATM 規模", "每週期權", "財務比率：期末 2026-09-03｜申報 2026-10-09", "覆蓋 營收 40/61、訂單 22/61、股價 36/61", "營收回測帶 ±14%", "模型試算回測帶 ±30%"]) expect(t.join("\n"), kept).toContain(kept);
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
  it("the refusal is plain Chinese: no machine code, names the working commands; the flag-OFF text is untouched", async () => {
    expect(V352_FREE_FORM_REPLY).not.toMatch(RAW_CODE);
    for (const s of ["Top20", "選單", "宏觀產業分析"]) expect(V352_FREE_FORM_REPLY).toContain(s);
    expect(await hexOf(V342_NO_FREE_FORM_REPLY)).toBe(baseline.FreeText.sha256);   // the flag-OFF text is the merged T3 text, byte for byte
    expect(V342_NO_FREE_FORM_REPLY).not.toBe(V352_FREE_FORM_REPLY);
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
    expect(t2).not.toContain("近期無已確認事件");   // no marker, no event: no event row at all (A2)
  });

  it("F2: the deep card keeps the 10-Q ATM sold amount and basis, the shelf cap, the 13F change and value, and the 8-K buyer label", async () => {
    const { ux } = await uxWorld();
    const t = await cardOf({ ...ux, news: {} }, "MU", c => {
      c.dc.atm = { sh: ["S-3", "2026-10-28", PATH, 5e8], q: ["2026-11-06", "sold shares", 1.2e8, "tag", PATH], p: ["2026-10-15", PATH, 1, 1.5e9] };
      c.dc.on = [["2026-11-02", "The Company received an order from Acme for chips.", 2.4e9, "Acme", PATH]];
    });
    for (const s of ["已售 US$ 120M（XBRL 標記）", "封面上限 US$ 500M", "SEC 13F-HR 2026-09-30｜變動 +12.0%｜US$ 310M（非即時，含買權名目價值）", "持倉加碼（季末）", "客戶 Acme"]) expect(t, s).toContain(s);
    const t2 = await cardOf(ux, "MU", c => { c.dc.atm = { sh: ["S-3ASR", "2026-10-28", PATH, null] }; });
    expect(t2).toContain("自動貨架，未載明金額上限");
  });

  it("F3: the newest event of every type is kept before news fills the rows, in the deep card and for the Top20 chip", async () => {
    const { top20, ux } = await uxWorld();
    const many: UxEvent[] = Array.from({ length: 12 }, (_, i) => ({ date: `2026-11-${String(26 - i).padStart(2, "0")}`, tag: "利多", text: `${MOCK}｜新聞 ${i}`, src: `${MOCK} 新聞分類器` }));
    const heavy = { ...ux, news: { MU: many } };
    const t = await cardOf(heavy, "MU", c => { c.dc.ma = [["425", "2026-09-01", PATH]]; c.dc.atm.sh = ["S-3", "2026-08-01", PATH, 5e8]; });
    for (const tag of ["ATM", "併購", "訂單", "13F"]) expect(t, tag).toContain(tag);   // all older than the 12 news rows
    const { shardOf } = await uxWorld();
    const { shard } = await shardOf("MU");
    shard.cards.MU = structuredClone(ux.cards!.MU);
    (shard.cards.MU as any).dc.ma = [["425", "2026-09-01", PATH]];
    const msgs = buildCompanyCardFromViewModel(shard, "MU", { ux: heavy })!;
    expect(nodes(msgs, n => n.type === "box" && n.layout === "horizontal" && n.cornerRadius === "md" && n.backgroundColor !== undefined && n.backgroundColor !== T.soft).length).toBe(5);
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
    expect(JSON.stringify(buildV342Top20Messages(doc))).toContain("SEC 成長分");
  });

  it("F9: the Worker layer with V352_UX unset or \"0\" equals the merged flag-OFF baseline; with \"1\" it answers with the new cards", async () => {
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
    expect(texts(top).join("\n")).toContain("規則組樣本外回測年化");
    expect(top.length).toBeLessThanOrEqual(3);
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
    expect(all).toContain("模型試算非目標價、非共識");
  });
});

describe("R39 fix round 2", () => {
  it("G1: on the Worker path (ux = {}) every big card shows the sealed 12M revenue estimate, never 「無預估」", async () => {
    const { world351 } = await import("./v352-world");
    const { v342SecLineAnswer } = await import("../src/v213/v342-sec-growth");
    const { env } = await world351();
    const top = (await v342SecLineAnswer({ ...env, V352_UX: "1" } as any, { normalized: "Top20", raw: "Top20" } as any)) as any[];
    const cards = nodes(top, n => n.type === "bubble").slice(1, 6);
    expect(cards.length).toBe(5);
    for (const [i, c] of cards.entries()) {
      const t = texts(c.body);
      expect(t, `rank ${i + 1}`).toContain("US$ 1.2B");
      expect(t.join("|"), `rank ${i + 1}`).toContain("12M 預估金額｜增速未提供｜趨勢");
      expect(t.join("|"), `rank ${i + 1}`).not.toContain("無預估");
    }
  });
  it("G1: the deep card with ladders shows the growth and the amount", async () => {
    const { ux, shardOf } = await uxWorld();
    const { shard } = await shardOf("MU");
    const card = shard.cards.MU as any;
    expect(card.estimate_ladders).toBeUndefined();
    shard.cards.MU = ux.cards!.MU;
    expect(texts(buildCompanyCardFromViewModel(shard, "MU", { ux })!)).toContain("+12.0%");
  });
  it("G2: a known 毛利率 has no 「資料源未提供」 under it; a missing one has; G3: an empty potential slot in the list shows 「—」", async () => {
    const { top20, ux, shardOf } = await uxWorld();
    const { shard } = await shardOf("MU");
    shard.cards.MU = ux.cards!.MU;
    const t = texts(buildCompanyCardFromViewModel(shard, "MU", { ux })!);
    expect(t).toContain("毛利率");
    expect(t).not.toContain("資料源未提供");
    shard.cards.NVDA = ux.cards!.NVDA;
    expect(texts(buildCompanyCardFromViewModel(shard, "NVDA", { ux: { ...ux, gross: {} } })!)).toContain("資料源未提供");
    const list = nodes(buildTop20FlexFromViewModel(top20, { ux: { ...ux, potential: undefined } }), n => n.type === "bubble")[6]!;
    const slots = nodes(list.body, n => n.type === "box" && n.action?.type === "message").map(r => texts(r).at(-1));
    expect(slots).toEqual(Array(15).fill("—"));
  });
});

describe("R41 H1: the deep card carries the sealed 12M estimates of its Top20 row", () => {
  it("on the flag-ON Worker path 「Top20 公司 MU」 and plain 「MU」 show the same revenue estimate as the Top20 card, never 「無預估」", async () => {
    const { world351 } = await import("./v352-world");
    const { v342SecLineAnswer } = await import("../src/v213/v342-sec-growth");
    const { env } = await world351();
    const on = { ...env, V352_UX: "1" } as any;
    const top = (await v342SecLineAnswer(on, { normalized: "Top20", raw: "Top20" } as any)) as any[];
    const bigCard = texts(nodes(top, n => n.type === "bubble")[1]!.body).join("|");
    expect(bigCard).toContain("US$ 1.2B");
    for (const q of ["Top20 公司 MU", "MU"]) {
      const deep = texts(await v342SecLineAnswer(on, { normalized: q, raw: q } as any));
      const at = deep.indexOf("營收成長預估");
      expect(at, q).toBeGreaterThanOrEqual(0);
      expect(deep[at + 1], q).toBe("US$ 1.2B");
      expect(deep[at + 2], q).toBe("12M 預估金額｜增速未提供｜趨勢");
      expect(deep.join("|"), q).not.toContain("營收成長預估|—");
      expect(deep, q).toContain("#1");   // the rank comes from the same row
    }
    // flag OFF reads no Top20 row and answers as before (the baseline hashes above)
    const off = texts(await v342SecLineAnswer(env, { normalized: "Top20 公司 MU", raw: "Top20 公司 MU" } as any));
    expect(off).not.toContain("營收成長預估");
  });
  it("builder level: a company card with the Top20 row but no ladders shows the row's amount; without the row it still says 「無預估」 honestly", async () => {
    const { top20, shardOf } = await uxWorld();
    const { shard } = await shardOf("MU");
    const row = top20.rows[0]!;
    const withRow = texts(buildCompanyCardFromViewModel(shard, "MU", { ux: {}, row })!);
    expect(withRow).toContain("US$ 6B");
    expect(withRow).toContain("12M 預估金額｜增速未提供｜趨勢");
    const without = texts(buildCompanyCardFromViewModel(shard, "MU", { ux: {} })!);
    expect(without.join("|")).toContain("營收成長預估|—|無預估");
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
