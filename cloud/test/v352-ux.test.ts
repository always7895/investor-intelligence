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
import { pickEvents, topEvent, V352_FREE_FORM_REPLY, type UxEvent } from "../src/v213/v352-ux";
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
const TAGS = new Set(["利多", "利空", "中性", "ATM", "併購", "訂單", "13F", "Serenity"]);
/** An event row: a tinted rounded box whose first child (a horizontal box) starts with the tag pill. */
const evRows = (v: unknown) => nodes(v, n => n.type === "box" && n.cornerRadius === "md" && n.contents?.[0]?.layout === "horizontal" && TAGS.has(texts(n.contents[0])[0]!));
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
    for (const b of bubbles.slice(0, 6)) expect(bytes(b)).toBeLessThanOrEqual(7_000);   // v3.5.3 visual layer: hero tint, bars, event chip
    expect(bytes(bubbles[6])).toBeLessThanOrEqual(24_000);   // the list of 15 rows with rank badge (v3.5.7: plus the 股價成長預估 column; the LINE limit is 30 KB)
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
    for (const b of bubblesOf(msgs)) expect(bytes(b)).toBeLessThan(30_000);   // hard limit of the v3.5.3 brief
  });

  it("the cover shows 規則組樣本外回測年化 (64 期) once, with the coverage line, and no card repeats it", async () => {
    const { top20, ux } = await uxWorld();
    const [head, ...rest] = bubblesOf(buildTop20FlexFromViewModel(top20, { ux }));
    const t = texts(head);
    expect(t).toContain("規則組樣本外回測年化（64 期）");
    expect(t).toContain("+18.4%");
    expect(t).not.toContain("MOCK");   // the code has no MOCK pill: previews are marked by their banner
    expect(t.some(x => x.startsWith("研究範圍：全市場動態觀察池") && x.includes("候選") && x.includes("最新年度申報"))).toBe(true);
    expect(rest.flatMap(c => texts(c)).filter(x => x.includes("樣本外"))).toEqual([]);
    const none = bubblesOf(buildTop20FlexFromViewModel(top20, { ux: { ...ux, oos: undefined } }))[0]!;
    expect(texts(none)).toContain("規則組回測進行中");   // B4: one grey line, no number, no MOCK
    expect(texts(none).join("|")).not.toMatch(/MOCK|—|尚未提供/);
  });

  it("a big card: header with the merged potential pill, then 營收成長預估, 2Y 年化; no model return, no 1Y row; an event row only when an event exists", async () => {
    const { top20, ux } = await uxWorld();
    const cards = bubblesOf(buildTop20FlexFromViewModel(top20, { ux })).slice(1, 6);
    for (const [i, card] of cards.entries()) {
      expect(texts(card.header)).toContain(`#${i + 1}`);
      expect(texts(card.header).some(x => /^成長潛力 [高中低]・(加速|持平|減速)$/.test(x)), `rank ${i + 1} pill`).toBe(true);
      const t = texts(card.body);
      const at = ["營收成長預估（12M）", "2Y 年化報酬（日收盤）"].map(s => t.indexOf(s));
      expect(at.every(x => x >= 0) && [...at].sort((a, b) => a - b).join() === at.join(), `rank ${i + 1} order`).toBe(true);
      expect(t, `rank ${i + 1} model return`).not.toContain("模型試算報酬（12M）");
      expect(t.filter(x => x === "成長潛力"), "no separate potential row").toEqual([]);
      for (const gone of ["1Y 報酬", "1Y", "6M", "ROIC", "FCF 率", "近期無已確認事件", "估值空間（模型）12M"]) expect(t, `rank ${i + 1} ${gone}`).not.toContain(gone);
      expect(nodes(card.footer, n => n.type === "button").map(b => b.action.label)).toEqual(["完整報告"]);
    }
    const mu = texts(cards[0]!.body).join("|");
    expect(mu).not.toMatch(/熊 |牛 |歷史倍數試算/);   // v3.5.4: no model return and no band
    expect(mu).toContain("+12.0%");
    expect(mu).toContain("US$ 6B｜趨勢法");
    expect(mu).toContain("+61.4%");
    expect(texts(cards[0]!.header)).toContain("成長潛力 高・加速");
    expect(evRows(cards[0]!.body).length).toBe(1);   // MU has an event
    expect(evRows(cards[4]!.body).length).toBe(0);   // SEI has none: no row, no empty-state line
  });

  it("the list bubble holds ranks 6-20, one tappable row each: rank, ticker, short name, 營收成長預估, 2Y 年化, potential pill", async () => {
    const { top20, ux } = await uxWorld();
    const list = bubblesOf(buildTop20FlexFromViewModel(top20, { ux }))[6]!;
    const rows = nodes(list.body, n => n.type === "box" && n.action?.type === "message");
    expect(rows.length).toBe(15);
    expect(rows.map(r => r.action.text)).toEqual(top20.rows.slice(5).map(r => `Top20 公司 ${r.ticker}`));
    const first = texts(rows[0]).join("|");   // AAOI, rank 6
    for (const s of ["6", "AAOI", "應用光電", "+70.1%", "高・減速"]) expect(first, s).toContain(s);
    expect(texts(list.header)).toContain("#6–20");
    for (const h of ["營收成長預估", "2Y 年化", "潛力"]) expect(texts(list.body), h).toContain(h);
    expect(texts(list.body)).not.toContain("試算 12M");
    const mtsi = texts(rows.find(r => r.action.text.endsWith("MTSI"))!);
    expect(mtsi.filter(x => x === "來源未提供").length).toBeGreaterThanOrEqual(1);   // fix round 1: a missing figure is a stated fact, never a dash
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
    expect(sei).not.toContain("—");
    expect(sei).toContain("股價歷史不足兩年");
    (top20.rows[0] as any).est = { ...(top20.rows[0] as any).est, rev: null };   // the sealed row carries no revenue estimate: the annual YoY, labelled
    const thin = bubblesOf(buildTop20FlexFromViewModel(top20, { ux: { news: ux.news, potential: ux.potential, oos: ux.oos } })).slice(1, 6);
    expect(texts(thin[0]!.body).join("|")).toMatch(/營收預估缺；改列年度營收 YoY \+\d+%（非預估）/);
    const noPot = bubblesOf(buildTop20FlexFromViewModel(top20, { ux: { ...ux, potential: undefined } }))[1]!;
    expect(texts(noPot.header).some(x => x.startsWith("成長潛力"))).toBe(false);   // B4: no receipt, no pill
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
    for (const s of ["報酬", "基本面", "預估（12M）", "重要事件", "6M", "1Y", "2Y 年化", "營收 YoY", "淨利率", "毛利率", "ROIC", "FCF 率", "預收款覆蓋", "營收成長預估", "估值位置", "成長潛力", "訂單估"]) expect(t, s).toContain(s);
    for (const gone of ["負債比", "估值空間（模型）", "模型試算報酬（12M）"]) expect(t, gone).not.toContain(gone);
    expect(t.join("\n")).not.toMatch(/ROE|年複合|營收 6M|估值 6M/);
    expect(t.join("|")).not.toMatch(/熊 |牛 |P\/S 中位法/);
    expect(t.filter(x => x.startsWith("10-K 申報"))).toHaveLength(1);
    const rows = evRows(msgs);
    expect(rows.length).toBe(5);   // 7 event types in the fixture, the cap is 5: the types in priority order
    expect(rows.map(r => texts(r)[0])).toEqual(expect.arrayContaining(["ATM", "利空", "訂單"]));
    expect(t.join("\n")).toContain("Serenity");
    for (const kept of ["其他資料", "市值 US$ 172", "淨負債／EBITDA EBITDA 不為正", "自由現金流 US$ 59B", "原篩選層 memory", "瓶頸層", "公司行動", "ATM 規模", "每週期權", "財務比率：期末 2026-09-03｜申報 2026-10-09", "覆蓋 營收 40/61、訂單 22/61", "營收回測帶 ±14%"]) expect(t.join("\n"), kept).toContain(kept);
    expect(t.join("\n")).not.toMatch(/模型試算回測帶|股價 36\/61/);
    expect(t.join("\n")).not.toMatch(SCORE);
    expect(t.join("\n").match(RAW_CODE)).toBeNull();
    expect(nodes(msgs, n => n.action?.type === "uri").every(n => n.action.uri.startsWith("https://www.sec.gov/Archives/edgar/data/"))).toBe(true);
    expect(nodes(msgs, n => n.action?.type === "uri").length).toBeGreaterThanOrEqual(3);   // every sourced event links its filing
    expect(bytes(msgs)).toBeLessThan(22_000);   // v3.5.3 visual layer (was 18 KB)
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
    expect(t).not.toContain("—");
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
    expect(evRows(msgs).length).toBe(5);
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
    // v3.5.4: the flag OFF texts carry no score either (v354-flag-off-change lists what moved)
    expect(JSON.stringify(buildV342Top20Messages(doc))).not.toMatch(SCORE);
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
    expect(texts(top).join("\n")).toContain("規則組回測進行中");   // no r5 receipt sealed in this world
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

  it("F6: the footer labels the revenue estimate as model-based, not every figure", async () => {
    const { top20, ux } = await uxWorld();
    const all = texts(buildTop20FlexFromViewModel(top20, { ux })).join("\n");
    expect(all).toContain("營收預估為模型估、非共識");
    expect(all).not.toContain("模型試算");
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
  it("G2: a known 毛利率 has no reason under it, a missing one names it; B4: no r5 receipt, no potential column", async () => {
    const { top20, ux, shardOf } = await uxWorld();
    const { shard } = await shardOf("MU");
    shard.cards.MU = ux.cards!.MU;
    const t = texts(buildCompanyCardFromViewModel(shard, "MU", { ux })!);
    expect(t).toContain("毛利率");
    expect(t).toContain("72.0%");
    expect(t).not.toContain("本輪封存未含");
    shard.cards.NVDA = structuredClone(ux.cards!.NVDA!);
    delete (shard.cards.NVDA as any).mx.gm;
    expect(texts(buildCompanyCardFromViewModel(shard, "NVDA", { ux })!)).toContain("本輪封存未含此科目");   // a seal without the cell
    (shard.cards.NVDA as any).mx.gm = "NO_GROSS_PROFIT_TTM";
    expect(texts(buildCompanyCardFromViewModel(shard, "NVDA", { ux })!)).toContain("缺毛利科目");   // the sealed reason in Chinese
    // B4: without the r5 receipt there is no pill and no potential column in the list
    const list = nodes(buildTop20FlexFromViewModel(top20, { ux: { ...ux, potential: undefined } }), n => n.type === "bubble")[6]!;
    expect(texts(list.body)).not.toContain("潛力");
    // v3.5.7: every row carries a 股價成長預估 cell: a figure with its method, or 「—」 with the stated reason (the fixture rows have no price growth)
    expect(nodes(list.body, n => n.type === "box" && n.action?.type === "message").every(r => texts(r).some(t => /無營收基礎|A 分位|B 固定P\/S/.test(t)))).toBe(true);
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
    expect(without.join("|")).toContain("營收成長預估|營收來源待補|來源：Yahoo fundamentals-timeseries 或 SEC，本輪不足 4 季");
  });
});

describe("phase B: real data behind the flag", () => {
  const PATH = "1633978/000119312526442758/d163169dex991.htm";
  const sealedWorld = async (extra: Record<string, unknown>) => {
    const { sealedEnvWithViewModels } = await import("./v345-vm-fixture");
    const { world351 } = await import("./v352-world");
    const base = (await world351()).top20;
    const est: Record<string, unknown> = {}, rowMx: Record<string, unknown> = {};
    base.rows.forEach((r, i) => { est[r.ticker] = { rev: [3, "USD", 1.2e9], ord: null, px: ["QUOTED", 10], rg: 20 + i }; rowMx[r.ticker] = { r2: 40 + i }; });
    return sealedEnvWithViewModels({ extra: { est, rowMx, split: true, ...extra } as any });
  };
  const ask = async (env: any, q: string) => { const { v342SecLineAnswer } = await import("../src/v213/v342-sec-growth"); return v342SecLineAnswer({ ...env, V352_UX: "1" } as any, { normalized: q, raw: q } as any) as Promise<any[]>; };

  it("B1: the row's growth is sealed with the estimate; the big card shows the percentage and the amount; a row without it shows the amount only", async () => {
    const { parseV345Top20ViewModel, sha256Hex } = await import("../src/v213/v345-view-models");
    const { pinPublicSnapshot } = await import("../src/v213/public-snapshot");
    const env = await sealedWorld({});
    const top = await ask(env, "Top20");
    const t1 = texts(nodes(top, n => n.type === "bubble")[1]!.body);
    expect(t1).toContain("+20.0%");
    expect(t1.join("|")).toContain("US$ 1.2B｜趨勢");
    expect(t1.join("|")).not.toContain("增速未提供");
    const view = (await pinPublicSnapshot(env)) as any;
    const raw = JSON.parse(await view.text(["v213:vm:top20:v1"]));
    delete raw.rows[0].est.rg;   // an older seal: no growth
    raw.rows[1].est.rg = "x";   // a bad growth: only the growth is dropped, the row keeps its estimate
    const vm = parseV345Top20ViewModel(raw, await sha256Hex(await view.text(["v213:top20-report:latest"])), Date.parse("2026-11-27T01:05:00Z"))!;
    expect(vm.rows[0]!.est!.rg).toBeUndefined();
    expect(vm.rows[1]!.est!.rev).toEqual([3, "USD", 1.2e9]);
    expect(vm.rows[1]!.est!.rg).toBeUndefined();
    raw.rows[2].est.rev = [3, "USD", 1.2e9, 20];   // a four-element revenue tuple is NOT a shape of any reader: the whole row estimate goes
    expect(parseV345Top20ViewModel(raw, await sha256Hex(await view.text(["v213:top20-report:latest"])), Date.parse("2026-11-27T01:05:00Z"))!.rows[2]!.est).toBeUndefined();
    const same = nodes(await ask(env, "Top20 公司 MU"), n => n.type === "bubble");
    expect(texts(same[0]!).join("|")).toContain("+20.0%");   // the deep card shows the same growth through the same row
  });

  it("v3.5.4: a sealed row of an older seal that still carries px, pb and ph shows no model return and no band; the pair is gone from the parsed row", async () => {
    const { parseV345Top20ViewModel, sha256Hex } = await import("../src/v213/v345-view-models");
    const { pinPublicSnapshot } = await import("../src/v213/public-snapshot");
    const { sealedEnvWithViewModels } = await import("./v345-vm-fixture");
    const { world351 } = await import("./v352-world");
    const base = (await world351()).top20;
    const est: Record<string, unknown> = {};
    base.rows.forEach((r, i) => { est[r.ticker] = { rev: [3, "USD", 1.2e9], ord: null, px: ["QUOTED", 10], rg: 20, ...(i === 0 ? { pb: 60, ph: [-20, 40] } : {}) }; });
    const env = await sealedEnvWithViewModels({ extra: { est, split: true } as any });
    const top = (await (await import("../src/v213/v342-sec-growth")).v342SecLineAnswer({ ...env, V352_UX: "1" } as any, { normalized: "Top20", raw: "Top20" } as any)) as any[];
    const b = nodes(top, n => n.type === "bubble");
    for (const i of [1, 2, 3, 4, 5]) expect(texts(b[i]!.body).join("|"), `card ${i}`).not.toMatch(/熊 |牛 |不試算/);
    expect(texts(b[6]!.body)).not.toContain("試算 12M");
    expect(texts(b[1]!.body)).toContain("+20.0%");   // the revenue growth is the hero
    const view = (await pinPublicSnapshot(env)) as any;
    const raw = JSON.parse(await view.text(["v213:vm:top20:v1"]));
    const vm = parseV345Top20ViewModel(raw, await sha256Hex(await view.text(["v213:top20-report:latest"])), Date.parse("2026-11-27T01:05:00Z"))!;
    expect(vm.rows[0]!.est).toMatchObject({ rev: [3, "USD", 1.2e9] });
  });

  it("B3: sealed 8-K items, radar heat and SEC events become tagged events with a date, a source and a link; unknown items and bad rows are dropped", async () => {
    const { cleanDeep } = await import("../src/v213/v349-deep");
    const holder: any = { dc: { k8: [["2026-11-20", "4.02", PATH], ["2026-11-18", "2.02", PATH]], hm: ["2026-11-26", 6, 3, 0] } };
    cleanDeep(holder);
    expect(Object.keys(holder.dc)).toEqual(["k8", "hm"]);
    for (const bad of [{ k8: [["2026-11-10", "9.99", PATH]] }, { k8: [["2026-11-20", "constructor", PATH]] }, { hm: ["2026-11-26", 6, 1, 0] }, { hm: ["2026-11-26", 0, 3, 0] }, { hm: ["x", 6, 3, 0] }]) {
      const h: any = { dc: structuredClone(bad) };
      cleanDeep(h);
      expect(h.dc, JSON.stringify(bad)).toBeUndefined();
    }
    const h8: any = { dc: { hm: ["2026-11-26", 2, 1, 1] } };   // one source group is enough with an 8-K
    cleanDeep(h8);
    expect(h8.dc.hm).toEqual(["2026-11-26", 2, 1, 1]);
  });

  it("B3: the deep card shows the 8-K item events (利空 for a restatement, 中性 for results), the radar heat as counts only, each with date, source and SEC link; no sentiment is invented", async () => {
    const { ux, shardOf } = await uxWorld();
    const { shard } = await shardOf("MU");
    const card = structuredClone(ux.cards!.MU!) as any;
    card.dc = { k8: [["2026-11-20", "4.02", PATH], ["2026-11-18", "2.02", PATH], ["2026-11-12", "5.02", PATH]], hm: ["2026-11-26", 6, 3, 1] };
    shard.cards.MU = card;
    const msgs = buildCompanyCardFromViewModel(shard, "MU", { ux: { ...ux, news: {} } })!;
    const rows = evRows(msgs);
    expect(rows.length).toBe(4);   // 4.02, 2.02, 5.02 and the heat (the cap is 5)
    const t = texts(rows).join("\n");
    for (const s of ["8-K 項目 4.02｜過往財報不可再依賴（重編）", "8-K 項目 2.02｜財報發布", "8-K 項目 5.02｜董事或高管異動", "新聞熱度：6 則、3 個來源（含 8-K）", "新聞雷達（只計數，不含標題）", "SEC 8-K 2026-11-20"]) expect(t, s).toContain(s);
    const tag = (item: string) => texts(rows.find(r => texts(r).join("").includes(`項目 ${item}`))!)[0];
    expect(tag("4.02")).toBe("利空");
    expect(tag("2.02")).toBe("中性");
    expect(nodes(rows, n => n.action?.type === "uri").every(n => n.action.uri.startsWith("https://www.sec.gov/Archives/edgar/data/"))).toBe(true);
    expect(nodes(rows, n => n.action?.type === "uri").length).toBe(3);   // every 8-K row links its filing; the heat has no link (a count, not a document)
    expect(t).not.toMatch(/MOCK|利多/);
  });

  it("B3: the 8-K item table is pinned: only 4.02, 3.01 and 2.06 are 利空, every other item is 中性, and no item is 利多", async () => {
    const { K8_ITEMS } = await import("../src/v213/v349-deep");
    expect(Object.fromEntries(Object.entries(K8_ITEMS).map(([k, v]) => [k, v.tag]))).toEqual({ "1.01": "中性", "1.02": "中性", "1.03": "利空", "2.02": "中性", "2.04": "利空", "2.05": "中性", "2.06": "利空", "3.01": "利空", "4.01": "利空", "4.02": "利空", "5.01": "中性", "5.02": "中性" });
  });

  it("B3: the Top20 card shows one event only when one exists: a sealed restatement beats results; no event, no row", async () => {
    const { top20 } = await uxWorld();
    const cards: Record<string, any> = {};
    const { ux } = await uxWorld();
    for (const [k, v] of Object.entries(ux.cards!)) cards[k] = structuredClone(v);
    cards.MU.dc = { k8: [["2026-11-20", "4.02", PATH], ["2026-11-25", "2.02", PATH]] };
    for (const k of ["SNDK"]) delete cards[k].dc;
    const big = nodes(buildTop20FlexFromViewModel(top20, { ux: { cards, potential: ux.potential, oos: ux.oos } }), n => n.type === "bubble").slice(1, 6);
    const mu = texts(big[0]!.body).join("|");
    expect(mu).toContain("利空");
    expect(mu).toContain("8-K 項目 4.02");
    expect(mu).not.toContain("8-K 項目 2.02");
    expect(evRows(big[1]!.body).length).toBe(0);
  });

  it("B4 both states: a sealed r5 block gives the cover line and the pills (header, list column); without it a grey 「規則組回測進行中」 and no pill, no MOCK", async () => {
    const withR5 = await sealedWorld({ top20: { r5: { oos: [12.3, 36], pot: { MU: ["高", "加速"], SNDK: ["中", "持平"], AAOI: ["低", "減速"] } } } });
    const top = await ask(withR5, "Top20");
    const bubbles = nodes(top, n => n.type === "bubble");
    const cover = texts(bubbles[0]!);
    expect(cover).toContain("規則組樣本外回測年化（36 期）");
    expect(cover).toContain("+12.3%");
    expect(cover).not.toContain("MOCK");
    expect(texts(bubbles[1]!.header)).toContain("成長潛力 高・加速");
    expect(texts(bubbles[2]!.header)).toContain("成長潛力 中・持平");
    expect(texts(bubbles[3]!.header).some(x => x.startsWith("成長潛力"))).toBe(false);   // a name without a pill: none, not a placeholder
    const list = texts(bubbles[6]!.body);
    expect(list).toContain("潛力");
    expect(list).toContain("低・減速");   // AAOI is rank 6
    const co = nodes(await ask(withR5, "Top20 公司 MU"), n => n.type === "bubble")[0]!;
    expect(texts(co.body).join("|")).toContain("高｜加速");   // the deep card reads the same sealed block
    const without = await sealedWorld({});
    const t2 = nodes(await ask(without, "Top20"), n => n.type === "bubble");
    expect(texts(t2[0]!)).toContain("規則組回測進行中");
    expect(texts(t2[0]!).join("|")).not.toMatch(/規則組樣本外回測年化|MOCK/);
    expect(t2.flatMap(b => texts(b)).some(x => x.startsWith("成長潛力") || x === "潛力")).toBe(false);
  });

  it("B4: an invalid r5 block is dropped half by half, never fatal; an out-of-range figure or an unknown level shows nothing", async () => {
    const { parseV345Top20ViewModel, sha256Hex } = await import("../src/v213/v345-view-models");
    const { pinPublicSnapshot } = await import("../src/v213/public-snapshot");
    const env = await sealedWorld({});
    const view = (await pinPublicSnapshot(env)) as any;
    const sha = await sha256Hex(await view.text(["v213:top20-report:latest"]));
    const base = JSON.parse(await view.text(["v213:vm:top20:v1"]));
    const run = (r5: unknown) => parseV345Top20ViewModel({ ...structuredClone(base), r5 }, sha, Date.parse("2026-11-27T01:05:00Z"))!.r5;
    expect(run({ oos: [1e9, 36], pot: { MU: ["高", "加速"] } })).toEqual({ pot: { MU: ["高", "加速"] } });
    expect(run({ oos: [5, 0], pot: { MU: ["極高", "加速"], mu: ["高", "加速"] } })).toBeUndefined();
    expect(run({ oos: [5.5, 12], extra: 1 })).toEqual({ oos: [5.5, 12] });
    expect(run("x")).toBeUndefined();
  });
});

describe("real-data preview (read-only)", () => {
  // V352_REAL_SEAL = a local sealed snapshot directory (v213_vm_top20_v1.json, v213_vm_company_v1.json, deep.json), V352_REAL_PREVIEWS = the output directory. Read only, offline.
  it.runIf(!!process.env.V352_REAL_SEAL && !!process.env.V352_REAL_PREVIEWS)("renders the Top20 and two deep cards from a real sealed snapshot the way the Worker does (no joined cards, no overrides)", async () => {
    const dir = resolve(process.env.V352_REAL_SEAL!), out = resolve(process.env.V352_REAL_PREVIEWS!);
    const rd = (f: string) => JSON.parse(readFileSync(resolve(dir, f), "utf-8"));
    const vm = rd("v213_vm_top20_v1.json"), company = rd("v213_vm_company_v1.json"), deep = rd("deep.json");
    mkdirSync(out, { recursive: true });
    const { uxFromVm } = await import("../src/v213/v352-ux");
    const put = (name: string, msgs: unknown) => writeFileSync(resolve(out, `${name}.json`), JSON.stringify(msgs) + "\n", "utf-8");
    put("top20", buildTop20FlexFromViewModel(vm, { ux: {} }));   // the Worker passes ux = {}
    for (const t of [vm.rows[0].ticker, vm.rows[1].ticker]) {
      company.cards[t].dc = company.cards[t].dc ?? deep[t];
      put(`company-${t}`, buildCompanyCardFromViewModel(company, t, { ux: uxFromVm(vm), row: vm.rows.find((r: any) => r.ticker === t) }));
    }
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

// v3.5.3 card polish (S16): U1 withhold an untrustworthy model return, U2 no label cut by 「…」, U3 the visual layer (decorative bars; every value is still text).
describe("v3.5.3 card polish", () => {
  const top = (m: unknown) => nodes(m, n => n.type === "bubble");
  /** The uxWorld with the model-return band of `ticker` set to `pct` (null = band missing). `mu` = the real MU values: base +128, band ±248. */
  async function world(pct: number | null, ticker = "MU", mu = false) {
    const w = await uxWorld();
    const px = (w.ux.cards![ticker] as any).estimate_ladders.px;
    px.band.pct = pct;
    if (mu) px.h12 = [-50, 128, 306];
    return w;
  }
  type W = Awaited<ReturnType<typeof world>>;
  const big = (w: W, i = 1) => top(buildTop20FlexFromViewModel(w.top20, { ux: w.ux }))[i]!;
  const deep = async (w: W, t = "MU") => { const { shard } = await w.shardOf(t); shard.cards[t] = w.ux.cards![t]; return buildCompanyCardFromViewModel(shard, t, { ux: w.ux })!; };
  const MARKER = (n: Json) => n.type === "box" && n.width === "4px" && n.height === "12px";
  const PCT = (n: Json) => typeof n.width === "string" && n.width.endsWith("%");

  it("v3.5.4: the model return is withdrawn on the Top20 card, the list and the deep card, whatever the sealed band says; the revenue growth estimate is the hero", async () => {
    for (const [pct, mu] of [[60, false], [100, false], [101, false], [null, false], [248, true]] as const) {
      const w = await world(pct, "MU", mu);
      const card = big(w), t = texts(card.body);
      expect(t, `${pct} big`).not.toContain("模型試算報酬（12M）");
      expect(t.join("|"), `${pct} no band`).not.toMatch(/熊 |牛 |不試算|\+128%/);
      expect(t[0], `${pct} hero is the revenue growth estimate`).toBe("營收成長預估（12M）");
      expect(card.body.contents[0].cornerRadius, String(pct)).toBe("md");   // the hero block keeps its tinted box
      expect(nodes(card.body, MARKER).length, `${pct} no range bar`).toBe(0);
      const d = texts(await deep(w));
      expect(d.join("|"), `${pct} deep`).not.toMatch(/熊 |牛 |不試算/);
    }
    // a Top20 row alone (the Worker path) carries no band and no model return either
    const w = await uxWorld(); delete w.ux.cards!.MU;
    expect(texts(big(w).body).join("|")).not.toMatch(/熊 |牛 |不試算/);
  });

  it("v3.5.4: the list has no model-return column; the facts: a withheld revenue estimate shows the reported YoY, and the P/S percentile has its own line on the card and the deep card", async () => {
    const w = await uxWorld();
    const list = big(w, 6);
    expect(texts(list.body)).not.toContain("試算 12M");
    expect(texts(list.body)).not.toContain("不試算");
    expect(texts(list.body)).toContain("營收成長預估");
    // pp on the card block and on the row: both renderers print the same sentence
    (w.ux.cards!.MU as any).estimate_ladders.pp = [85, 104];
    expect(texts(big(w).body)).toContain("估值位置：P/S 在自身兩年 85% 分位");
    expect(texts(await deep(w))).toContain("估值位置：P/S 在自身兩年 85% 分位");
    delete w.ux.cards!.MU;   // the Worker path: the row alone
    (w.top20.rows[0] as any).est.pp = 12;
    expect(texts(big(w).body)).toContain("估值位置：P/S 在自身兩年 12% 分位");
    // a withheld revenue estimate (capped or cyclical): the fact replaces the estimate, on both cards, with the exact sentence and no 12M amount
    const f = await uxWorld();
    const lad = (f.ux.cards!.MU as any).estimate_ladders;
    lad.rev = { lv: null, reason: "不外推：年增過高或屬週期性", fy: [256.3, "T", "CAP"] };
    (f.top20.rows[0] as any).est = { ...(f.top20.rows[0] as any).est, rev: null };   // the sealed row is withheld with its card
    const card = big(f), t = texts(card.body);
    expect(t).toContain("近 12 月營收年增 +256%（不外推）");
    expect(t[0]).toBe("營收年增（已實現，非預估）");
    expect(t).toContain("+256%");
    expect(t.join("|")).not.toMatch(/營收成長預估|US\$ 6B/);
    const d = texts(await deep(f));
    expect(d).toContain("近 12 月營收年增 +256%（不外推）");
    expect(d).not.toContain("營收成長預估");
    lad.rev.fy = [-12.34, "Q", "MEM"];
    expect(texts(big(f).body)).toContain("最近一季營收年增 -12.3%（不外推）");
    // the Worker path (a row alone): the row's own fy
    delete f.ux.cards!.MU;
    (f.top20.rows[0] as any).est = { rev: null, ord: null, px: null, fy: [256.3, "T", "CAP"] };
    expect(texts(big(f).body)).toContain("近 12 月營收年增 +256%（不外推）");
    // R47 P2-3: the list row (ranks 6-20) of a withheld name shows the fact, not a dash
    const l = await uxWorld();
    const row7 = l.top20.rows[6]!.ticker;   // rank 7, in the list bubble
    (l.ux.cards![row7] as any).estimate_ladders.rev = { lv: null, reason: "不外推：年增過高或屬週期性", fy: [175.3, "T", "CAP"] };
    (l.top20.rows[6] as any).est = { ...(l.top20.rows[6] as any).est, rev: null };
    const listRows = nodes(big(l, 6).body, n => n.type === "box" && n.action?.type === "message");
    const t7 = [...texts(listRows[1]!), ...nodes(listRows[1]!, n => n.type === "span").map(n => n.text as string)];   // the figure and its note are spans of one text since v3.5.7 (list size)
    expect(t7).toContain("+175%");
    expect(t7.join("")).toContain("近12月年增，不外推");
    (l.top20.rows[6] as any).est = { rev: null, ord: null, px: null, fy: [-12.34, "Q", "MEM"] };
    delete l.ux.cards![row7];   // the Worker path: the row's own fy
    const row2 = nodes(big(l, 6).body, n => n.type === "box" && n.action?.type === "message")[1]!, spans = nodes(row2, n => n.type === "span").map(n => n.text as string);
    expect(spans).toContain("-12.3%");
    expect(spans.join("")).toContain("最近一季年增，不外推");
    // a shown estimate never carries a fact beside it
    const g = await uxWorld();
    (g.ux.cards!.MU as any).estimate_ladders.rev.fy = [1, "T", "CAP"];
    expect(texts(big(g).body).join("|")).not.toContain("不外推");
  });

  it("U2: no text of 7 or more characters relies on ellipsis (wrap on) in the Top20 cards and the deep card; the known long labels wrap", async () => {
    const w = await uxWorld();
    (w.ux.cards!.MU as any).estimate_ladders.pp = [85, 104];
    const msgs = [buildTop20FlexFromViewModel(w.top20, { ux: w.ux }), await deep(w)];
    const loose = nodes(msgs, n => n.type === "text" && typeof n.text === "string" && Array.from(n.text as string).length >= 7 && n.wrap !== true).map(n => n.text);
    expect(loose).toEqual([]);
    const label = nodes(msgs[0], n => n.type === "text" && n.text === "營收成長預估（12M）");
    expect(label.length).toBeGreaterThan(0);
    for (const known of ["營收成長預估（12M）", "2Y 年化報酬（日收盤）", "估值位置：P/S 在自身兩年 85% 分位"]) for (const n of nodes(msgs, x => x.text === known)) expect(n.wrap, known).toBe(true);
  });

  it("U3: section headers (accent bar), hero block (tinted, label above, caption below), range bar weights, revenue bars, gauges, event chips", async () => {
    const w = await uxWorld();
    (w.ux.cards!.MU as any).mx.roic = [250, "2026-09-03", "2026-10-09"];
    const d = await deep(w);
    expect(nodes(d, n => n.width === "4px" && n.height === "14px" && n.backgroundColor === T.accent).length).toBe(5);   // 報酬, 基本面, 預估, 其他資料, 重要事件: one component
    // hero of the rank-1 card: the revenue growth estimate (+12% is a rise: red tint), label above, amount line below
    const card = big(w);
    const hero = card.body.contents[0];
    expect([hero.backgroundColor, hero.cornerRadius]).toEqual([TOKENS.upTint, "md"]);
    expect(texts(hero).slice(0, 2)).toEqual(["營收成長預估（12M）", "+12.0%"]);
    expect(texts(hero).at(-1)).toBe("US$ 6B｜趨勢法");
    // revenue bars: last 12M = estimate / (1 + 12%), the estimate is the longer bar; both amounts are text
    const bars = nodes(d, n => n.layout === "horizontal" && ["近 12M", "12M 預估"].includes(texts(n)[0]!));
    expect(bars.map(b => nodes(b, PCT)[0]!.width)).toEqual(["89%", "100%"]);
    expect(texts(bars)).toEqual(expect.arrayContaining(["US$ 5.36B", "US$ 6B"]));
    expect(nodes(card, n => n.type === "text" && n.text === "12M 預估").length).toBe(1);
    // gauges: 250 clamps to 100%; a negative FCF 率 is the down token; 預收款覆蓋 has none
    const tileOf = (label: string) => nodes(d, n => n.type === "box" && n.backgroundColor === T.soft && texts(n)[0] === label)[0]!;
    expect(nodes(tileOf("ROIC"), n => n.width === "100%").length).toBe(1);
    const fcf = nodes(tileOf("FCF 率"), PCT)[0]!;
    expect([fcf.width, fcf.backgroundColor]).toEqual(["13%", T.down]);
    expect(nodes(tileOf("預收款覆蓋"), PCT).length).toBe(0);
    // event chips: pill colour per tag, date right-aligned
    const FILL: Record<string, string> = { 利空: TOKENS.down, 利多: TOKENS.up, 中性: TOKENS.pillText, 訂單: TOKENS.alert, ATM: TOKENS.alert };
    const rows = evRows(d);
    expect(rows.length).toBeGreaterThan(0);
    for (const r of rows) {
      const [tag, date] = texts(r.contents[0]);
      if (FILL[tag!]) expect(nodes(r.contents[0], n => n.cornerRadius === "xxl")[0]!.backgroundColor, tag).toBe(FILL[tag!]);
      if (/^\d{4}-/.test(date ?? "")) expect(nodes(r.contents[0], n => n.text === date)[0]!.align).toBe("end");
    }
    expect(rows.map(r => texts(r.contents[0])[0])).toEqual(expect.arrayContaining(["ATM", "訂單"]));
  });

  it("G3/G4: two filings of one type, date and title are one event (newest accession link); a source link reads 「點開看原文」 and never shows the raw URL", async () => {
    const w = await uxWorld();
    const P = (n: number) => `1633978/00011931252644${n}/d1.htm`;
    (w.ux.cards!.MU as any).dc.ma = [["425", "2026-11-10", P(2758)], ["425", "2026-11-10", P(2759)], ["425", "2026-11-09", P(2700)]];
    const d = await deep(w);
    const ma = evRows(d).filter(r => texts(r)[0] === "併購");
    expect(ma.map(r => texts(r)[1])).toEqual(["2026-11-10"]);
    expect(nodes(ma[0]!, n => n.action?.type === "uri")[0]!.action.uri).toContain("442759");
    const ev = (date: string, text: string, url?: string): UxEvent => ({ date, tag: "併購", text, src: "s", ...(url ? { url } : {}) });
    const got = pickEvents([ev("2026-11-10", "425 申報", P(2758)), ev("2026-11-10", "425 申報", P(2759)), ev("2026-11-10", "424 申報", P(1)), ev("2026-11-09", "425 申報", P(2700))], 5);
    expect(got.map(e => `${e.date} ${e.text}`)).toEqual(["2026-11-10 425 申報", "2026-11-10 424 申報", "2026-11-09 425 申報"]);   // the 5 slots hold distinct events
    expect(got[0]!.url).toContain("442759");
    expect(got[0]!.src).toBe("s｜同日 2 件");   // P3-1: a merged row says how many
    expect(got[1]!.src).toBe("s");
    const agents = pickEvents([ev("2026-11-10", "x", "1633978/000162828026000001/d.htm"), ev("2026-11-10", "x", "1633978/000119312526442758/d.htm")], 5);
    expect(agents[0]!.url).toContain("000162828026000001");   // different filer agents: accessions are not comparable, the first seen stays
    const links = nodes(d, n => n.type === "text" && String(n.text).startsWith("登記來源"));
    expect(links.map(n => n.text)).toEqual(["登記來源｜點開看原文"]);
    expect(links[0]!.action.type).toBe("uri");
    expect(texts(d).some(t => t.includes("sec.gov/Archives"))).toBe(false);
  });

  it("P3-2: a card with an amount-only revenue figure draws it in ink, not the missing-grey", async () => {
    const w = await uxWorld(); delete w.ux.cards!.MU;   // the row alone: no growth rate, only the 12M amount
    const hero = big(w).body.contents[0];
    const amount = nodes(hero, n => n.type === "text" && n.text === "US$ 6B")[0]!;
    expect(amount.color).toBe(T.ink);
  });

  it("U3: the list rows have a rank badge and a right-aligned 營收成長預估 (mini bars and alternating tints were cut to keep the list small)", async () => {
    const w = await uxWorld();
    const rows = nodes(big(w, 6).body, n => n.type === "box" && n.action?.type === "message");
    for (const r of rows) {
      expect(nodes(r, n => n.width === "22px" && n.cornerRadius === "xxl").length).toBe(1);
      expect(nodes(r, n => n.type === "text" && /^[+-]\d/.test(n.text) && n.align === "end").length).toBeGreaterThan(0);
      expect(nodes(r, PCT).length).toBe(0);
    }
    expect(JSON.stringify(buildTop20FlexFromViewModel(w.top20, { ux: w.ux }))).not.toMatch(SCORE);
  });

  it("budgets, worst case (20 rows, 12-character names, 4 long events each): bubbles under 30 KB, carousels under 50 KB, 3 messages or fewer, 12 bubbles or fewer; render time per card", async () => {
    const w = await uxWorld();
    for (const r of w.top20.rows) (r as any).name_zh = ["長長長長長長長長長長長長", "MOCK"];
    const long = (): UxEvent[] => [4, 3, 2, 1].map(d => ({ date: `2026-11-2${d}`, tag: "利多" as const, text: `${MOCK}｜${"長".repeat(60)}`, src: `${MOCK} 新聞分類器，來源名稱很長很長很長很長` }));
    const heavy = { ...w.ux, news: Object.fromEntries(w.top20.rows.map(r => [r.ticker, long()])) };
    const msgs = buildTop20FlexFromViewModel(w.top20, { ux: heavy });
    assertLineMessages(msgs);
    expect(msgs.length).toBeLessThanOrEqual(3);
    expect(top(msgs).length).toBeLessThanOrEqual(12);
    for (const m of msgs) expect(bytes(m)).toBeLessThan(50_000);
    for (const b of top(msgs)) expect(bytes(b)).toBeLessThan(30_000);
    expect(bytes(top(msgs).at(-1))).toBeLessThanOrEqual(24_000);   // the list bubble, worst case (F3)
    const { shard } = await w.shardOf("MU"); shard.cards.MU = heavy.cards!.MU;
    const co = buildCompanyCardFromViewModel(shard, "MU", { ux: heavy })!;
    assertLineMessages(co);
    expect(bytes(co)).toBeLessThan(30_000);
    const time = (f: () => unknown) => { let best = Infinity; for (let k = 0; k < 5; k++) { const t = performance.now(); for (let i = 0; i < 50; i++) f(); best = Math.min(best, (performance.now() - t) / 50); } return best; };
    expect(time(() => buildTop20FlexFromViewModel(w.top20, { ux: heavy }))).toBeLessThan(3);   // ms; the free plan allows 10 ms CPU
    expect(time(() => buildCompanyCardFromViewModel(shard, "MU", { ux: heavy }))).toBeLessThan(3);
  });
});
