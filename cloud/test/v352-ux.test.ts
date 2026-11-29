// v3.5.2 UX phase A: flag OFF = the 3a6ded9 payloads byte for byte; flag ON = the redesigned cards (no score, 「—」 plus reason, tokens only, AA contrast, byte limits).
// Set V352_WRITE_PREVIEWS=<dir> to write the proposed-card JSON (rendered to HTML by tools/flex_preview.py).
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { assertLineMessages, LINE_CAROUSEL_FRAME_BYTES } from "../src/line-messages";
import { OptionRightsNotAdmittedError } from "../src/v213/public-options-admission";
import { LINE_THEME as T } from "../src/v213/line-theme";
import { TOKENS } from "../src/v213/design-tokens";
import { buildCompanyCardFromViewModel, buildTop20FlexFromViewModel, parseEstimateLadders } from "../src/v213/v345-view-models";
import { V342_NO_FREE_FORM_REPLY } from "../src/v213/v342-sec-growth";
import { buildV342MenuMessages } from "../src/v213/v342-menu";
import { buildOptionsUxMessages, ANNUALISE_FROM_DTE } from "../src/v213/v352-options-ux";
import { V352_FREE_FORM_REPLY, type UxEvent } from "../src/v213/v352-ux";
import { admitSyntheticTickers, resetAdmissionToReal } from "./synthetic-option-admission";
import { fakeNow, hexOf, offPayloads, optionsCycle } from "./v352-world";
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

describe("flag ON: Top20", () => {
  it("21 bubbles (index + 20 cards) in at most 5 messages, each bubble and carousel inside the Flex limits, nothing built twice", async () => {
    const { top20, ux } = await uxWorld();
    const msgs = buildTop20FlexFromViewModel(top20, { ux });
    assertLineMessages(msgs);
    expect(msgs.length).toBeLessThanOrEqual(5);
    const bubbles = nodes(msgs, n => n.type === "bubble");
    expect(bubbles.length).toBe(21);
    for (const m of msgs) expect(bytes(m)).toBeLessThanOrEqual(46_000 + LINE_CAROUSEL_FRAME_BYTES);
    expect(bytes(bubbles[0])).toBeLessThanOrEqual(17_500);   // the index
    for (const b of bubbles.slice(1)) expect(bytes(b)).toBeLessThanOrEqual(10_500);
    expect(JSON.stringify(msgs)).not.toBe(JSON.stringify(buildTop20FlexFromViewModel(top20)));
  });

  it("no score anywhere (SEC growth score and capture score stay hidden) and no raw machine code", async () => {
    const { top20, ux } = await uxWorld();
    const all = texts(buildTop20FlexFromViewModel(top20, { ux })).join("\n");
    expect(all).not.toMatch(/成長分|分數|評分|score|SCORE/);
    expect(all.match(RAW_CODE)).toBeNull();
    expect(all).not.toMatch(/NO_QUOTE|NO_US_GAAP|PRICE_HISTORY/);
    expect(top20.rows[0]!.score).toBeGreaterThan(0);   // the score still exists in the model and orders the list
    expect(top20.rows.map(r => r.rank)).toEqual(Array.from({ length: 20 }, (_, i) => i + 1));
  });

  it("every company card has the five titled sections in order, each after a separator, and the index lists rank, name, 1Y, 2Y and one event tag", async () => {
    const { top20, ux } = await uxWorld();
    const msgs = buildTop20FlexFromViewModel(top20, { ux });
    const [index0, ...cards] = nodes(msgs, n => n.type === "bubble");
    const index = index0!;
    expect(cards.length).toBe(20);
    for (const [i, card] of cards.entries()) {
      const t = texts(card.body);
      const at = ["報酬", "基本面", "預估（12M）", "事件"].map(s => t.indexOf(s));
      expect(at.every(x => x >= 0), `rank ${i + 1}`).toBe(true);
      expect([...at].sort((a, b) => a - b)).toEqual(at);
      expect(nodes(card.body, n => n.type === "separator").length).toBeGreaterThanOrEqual(3);
      expect(["6M", "1Y", "2Y 年化", "營收 YoY", "淨利率", "ROIC", "負債比", "FCF 率", "預收款覆蓋", "股價成長估", "營收估", "訂單估"].filter(l => !t.includes(l)), `rank ${i + 1}`).toEqual([]);
      expect(nodes(card.footer, n => n.type === "button").length).toBeGreaterThanOrEqual(1);
    }
    const idx = texts(index.body).join("|");
    for (const s of ["MU", "美光", "2Y 年化", "+143%", "+61%"]) expect(idx).toContain(s);
    expect(nodes(index.body, n => n.type === "box" && n.cornerRadius === "xxl").length).toBeGreaterThan(5);
  });

  it("a missing figure is 「—」 with its reason in plain Chinese, never blank and never a code", async () => {
    const { top20, ux } = await uxWorld();
    const cards = nodes(buildTop20FlexFromViewModel(top20, { ux }), n => n.type === "bubble").slice(1);
    const byTicker = (t: string) => cards.find(c => texts(c.header).includes(t))!;
    const sei = texts(byTicker("SEI").body);
    expect(sei).toContain("—");
    expect(sei).toContain("非美國會計準則申報");
    expect(sei).toContain("股價歷史不足兩年");
    const mtsi = texts(byTicker("MTSI"));
    expect(mtsi).toContain("無報價");
    expect(texts(byTicker("MU").body)).not.toContain("—");   // the featured card is complete
  });

  it("events: up to 4, newest first, each with a tag, date and source; red = up, green = down, amber = ATM; the preview events are marked MOCK", async () => {
    const { top20, ux } = await uxWorld();
    const cards = nodes(buildTop20FlexFromViewModel(top20, { ux }), n => n.type === "bubble").slice(1);
    const mu = cards.find(c => texts(c.header).includes("MU"))!;
    const rows = nodes(mu.body, n => n.type === "box" && n.layout === "horizontal" && [TOKENS.upTint, TOKENS.downTint, TOKENS.alertTint, TOKENS.pill, T.accentTint].includes(n.backgroundColor) && n.cornerRadius === "md");
    expect(rows.length).toBe(4);
    const dates = rows.map(r => texts(r).find(x => /^\d{4}-\d{2}-\d{2}｜/.test(x))!.slice(0, 10));
    expect([...dates].sort().reverse()).toEqual(dates);
    const tint = (tag: string, r = rows) => r.find(x => texts(x).includes(tag))?.backgroundColor;
    expect(tint("利多")).toBe(TOKENS.upTint);
    expect(tint("利空")).toBe(TOKENS.downTint);
    expect(tint("訂單")).toBe(TOKENS.upTint);
    const aaoi = cards.find(c => texts(c.header).includes("AAOI"))!;
    const aaoiRows = nodes(aaoi.body, n => n.type === "box" && n.layout === "horizontal" && n.cornerRadius === "md" && n.backgroundColor !== undefined && n.backgroundColor !== T.soft);
    expect(tint("ATM", aaoiRows)).toBe(TOKENS.alertTint);
    expect(rows.filter(r => texts(r).some(x => x.startsWith(`${MOCK}｜`) || x.includes(`${MOCK} 新聞分類器`))).length).toBe(3);   // the 3 classified news rows; the SEC rows are real
    for (const r of rows) expect(texts(r).some(x => /SEC|MOCK/.test(x))).toBe(true);
    expect(texts(cards.find(c => texts(c.header).includes("NVDA"))!.body)).toContain("近期無已確認事件（來源：SEC 申報，非即時新聞）");
  });

  it("colours come from the design tokens only, and every text passes WCAG AA on its ground", async () => {
    const { top20, ux } = await uxWorld();
    const msgs = buildTop20FlexFromViewModel(top20, { ux });
    expect([...hexes(msgs)].filter(h => !PALETTE.has(h))).toEqual([]);
    expect(contrastFailures(msgs)).toEqual([]);
  });

  it("the estimate ladders of the synthetic world are valid, and a card without them still renders (base only, 「區間未提供」)", async () => {
    const { top20, ux } = await uxWorld();
    for (const c of Object.values(ux.cards!)) expect(parseEstimateLadders(structuredClone(c.estimate_ladders))).not.toBeNull();
    const thin = nodes(buildTop20FlexFromViewModel(top20, { ux: { news: ux.news, d1: ux.d1 } }), n => n.type === "bubble");
    expect(thin.length).toBe(21);
    expect(texts(thin[1]).join("|")).toContain("區間未提供");
  });
});

describe("flag ON: the five-message cap", () => {
  it("20 cards with four long events each still fit one LINE reply (events trim one level at a time when they do not)", async () => {
    const { top20, ux } = await uxWorld();
    const long = (t: string): UxEvent[] => [4, 3, 2, 1].map(d => ({ date: `2026-11-2${d}`, tag: "利多" as const, text: `${MOCK}｜${"長".repeat(60)}`, src: `${MOCK} 新聞分類器，來源名稱很長很長很長很長` }));
    const heavy = { ...ux, news: Object.fromEntries(top20.rows.map(r => [r.ticker, long(r.ticker)])) };
    const msgs = buildTop20FlexFromViewModel(top20, { ux: heavy });
    assertLineMessages(msgs);
    expect(msgs.length).toBeLessThanOrEqual(5);
    expect(nodes(msgs, n => n.type === "bubble").length).toBe(21);
  });
});

describe("flag ON: company card", () => {
  it("the full card has the same sections plus the 10-K block collapsed into one line", async () => {
    const { ux, env, shardOf } = await uxWorld();
    const { shard } = await shardOf("MU");
    shard.cards.MU = ux.cards!.MU;
    const msgs = buildCompanyCardFromViewModel(shard, "MU", { ux })!;
    assertLineMessages(msgs);
    const t = texts(msgs);
    for (const s of ["報酬", "基本面", "預估（12M）", "事件"]) expect(t).toContain(s);
    expect(t.filter(x => x.startsWith("10-K 申報"))).toHaveLength(1);
    expect(t.join("\n")).not.toMatch(/成長分|分數/);
    expect(t.join("\n").match(RAW_CODE)).toBeNull();
    expect(bytes(msgs)).toBeLessThan(12_000);
    expect(env).toBeDefined();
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

describe("flag ON: options card", () => {
  const short = (dte: number) => { const c = optionsCycle(); c.dte = dte; return c; };
  it("per share, distance from the spot, IV and delta; annualised and labelled from 7 days on", () => {
    admitSyntheticTickers("AAA");
    const msgs = buildOptionsUxMessages(optionsCycle(), "每月期權");
    assertLineMessages(msgs);
    const t = texts(msgs).join("\n");
    expect(t).toContain("每股權利金");
    expect(t).not.toContain("每口");
    expect(t).toMatch(/距現價 \+\d+\.\d%/);
    expect(t).toMatch(/Delta 0\.\d\d｜IV \d+\.\d%/);
    expect(t).toMatch(/期間收益 \d+\.\d\d%（28 天）｜年化 \d+\.\d%（非保證）/);
    expect(bytes(msgs)).toBeLessThan(10_000);
  });
  it("under 7 days only the period yield is shown, with the reason", () => {
    admitSyntheticTickers("AAA");
    expect(ANNUALISE_FROM_DTE).toBe(7);
    for (const dte of [0, 1, 6]) {
      const t = texts(buildOptionsUxMessages(short(dte), "每週期權")).join("\n");
      expect(t, `dte ${dte}`).not.toMatch(/年化 \d/);
      expect(t, `dte ${dte}`).toMatch(/期間收益 \d+\.\d\d%（(?:今日到期|\d 天)，天期短不年化）/);
      expect(t, `dte ${dte}`).toContain("只列期間收益，不年化");
    }
    expect(texts(buildOptionsUxMessages(short(7), "每週期權")).join("\n")).toMatch(/年化 \d+\.\d%（非保證）/);
  });
  it("the rights gate is the same: a non-admitted cycle throws the typed error, and colours / contrast hold", () => {
    const cycle = optionsCycle();
    cycle.provider_id = "not-in-the-rights-catalog";
    resetAdmissionToReal();
    expect(() => buildOptionsUxMessages(cycle, "每月期權")).toThrow(OptionRightsNotAdmittedError);
    admitSyntheticTickers("AAA");
    const msgs = buildOptionsUxMessages(optionsCycle(), "每月期權");
    expect([...hexes(msgs)].filter(h => !PALETTE.has(h))).toEqual([]);
    expect(contrastFailures(msgs)).toEqual([]);
  });
  it("a non-US (SEK) cycle keeps its notices", async () => {
    const { default: fx } = await import("./fixtures/v21-three-strategies.json");
    const { validateCoveredCallCycle } = await import("../src/v213/covered-call");
    const raw = structuredClone((fx as Json).cases.nordic_monthly_sek);
    admitSyntheticTickers(raw.ticker);
    const t = texts(buildOptionsUxMessages(validateCoveredCallCycle(raw, Date.parse((fx as Json).stamp) + 60_000, (fx as Json).stamp, "monthly") as never, "每月期權")).join("\n");
    expect(t).toContain("SEK 計價的非美國市場期權");
  });
});

describe("flag ON: free text", () => {
  it("the refusal is plain Chinese: no machine code, names the working commands", () => {
    expect(V352_FREE_FORM_REPLY).not.toMatch(RAW_CODE);
    expect(V352_FREE_FORM_REPLY).not.toContain("NO_QUOTE");
    for (const s of ["Top20", "選單", "宏觀產業分析"]) expect(V352_FREE_FORM_REPLY).toContain(s);
    expect(V342_NO_FREE_FORM_REPLY).toContain("NO_QUOTE");   // the flag-OFF text is untouched
  });
});

describe("preview JSON", () => {
  it.runIf(!!process.env.V352_WRITE_PREVIEWS)("writes the proposed cards and the current text replies", async () => {
    const dir = resolve(process.env.V352_WRITE_PREVIEWS!);
    mkdirSync(dir, { recursive: true });
    const { top20, ux, shardOf } = await uxWorld();
    admitSyntheticTickers("AAA");
    const { shard } = await shardOf("MU");
    shard.cards.MU = ux.cards!.MU;
    const unbound = Object.values(shard.cards as Record<string, Json>).find(c => c.state !== "SEC_10K_TWO_YEAR_BOUND")!;
    const put = (name: string, msgs: unknown) => writeFileSync(resolve(dir, `${name}.json`), JSON.stringify(msgs) + "\n", "utf-8");
    put("top20", buildTop20FlexFromViewModel(top20, { ux }));
    put("company-MU", buildCompanyCardFromViewModel(shard, "MU", { ux }));
    put("company-unbound", buildCompanyCardFromViewModel(shard, unbound.ticker, { ux }));
    put("options-monthly-28d", buildOptionsUxMessages(optionsCycle(), "每月期權"));
    const c1 = optionsCycle(); c1.dte = 1;
    put("options-weekly-1d", buildOptionsUxMessages(c1, "每週期權"));
    put("free-text", [{ type: "text", text: V352_FREE_FORM_REPLY }]);
    put("current-free-text", [{ type: "text", text: V342_NO_FREE_FORM_REPLY }]);
    put("current-menu", buildV342MenuMessages(false));
  });
});
