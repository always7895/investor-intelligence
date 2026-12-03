// v3.4.9 (8): the company deep card (dc): per-key validation, the production route, and "no claim without a sourced field" over a 10-name fixture.
// With REAL_VM_DIR set (scratch-V347/realrun-v349/out) the same route checks run on the real sealed blobs.
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";
import { assertLineMessages } from "../src/line-messages";
import { parseQuery } from "../src/core";
import { v342SecLineAnswer } from "../src/v213/v342-sec-growth";
import { cleanDeep } from "../src/v213/v349-deep";
import { GENERATED, sealedEnvWithViewModels } from "./v345-vm-fixture";

const T0 = Date.parse(GENERATED);
const PATH = "1633978/000119312526442758/d163169dex991.htm";
afterEach(() => { vi.useRealTimers(); });

async function ask(env: unknown, query: string, at = T0 + 3600_000): Promise<string> {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(at);
  const out = await v342SecLineAnswer(env as never, parseQuery(query));
  if (Array.isArray(out) && out.every(m => (m as { type: string }).type === "flex")) assertLineMessages(out as never);
  return JSON.stringify(out);
}

describe("dc validation", () => {
  it("drops every invalid or unknown key on its own and the whole block when nothing is left", () => {
    const card: any = { dc: { ly: ["memory", "記憶體"], f13: ["2026-09-30", "ADD", 0.5, 4e8], ev: [["2026-11-02", "標題", PATH, 1]], ca: ["ALL_STOCK", "PENDING", null, "MRVL", PATH],
      ma: [["425", "2026-11-02", PATH]], atm: { p: ["2026-10-01", PATH, 1, 1.5e8], zz: 1 }, op: { w: ["no", "reason"], q: 1 },
      on: [["2026-11-20", "We received a purchase order for $85 million.", 85e6, null, PATH]], bad: [1], xx: "y" } };
    cleanDeep(card);
    expect(Object.keys(card.dc)).toEqual(["ly", "f13", "ev", "ca", "ma", "atm", "op", "on"]);
    expect(Object.keys(card.dc.op)).toEqual(["w"]);
    expect(Object.keys(card.dc.atm)).toEqual(["p"]);
    const broken: any = { dc: { ly: ["memory"], f13: ["2026-13-45", "ADD", 0.5, 4e8], ev: [["2026-11-02", "標題", "https://evil.example/x", 1]], ca: ["a", "b", null, "MRVL", "../x"], ma: [["10-K", "2026-11-02", PATH]],
      atm: { sh: ["S-3", "2026-06-01", PATH, -5], p: ["x", PATH, 1, null], q: ["2026-11-05", null, 5, "text", null], ab: ["ATM_SAFE", 1] },
      on: [["2026-11-20", "a sentence with neither an amount nor a customer", null, null, PATH]],
      op: { w: ["ok", "2026-11-30", 2, 99, 0.3, "NOT_A_BASIS"], r: ["SWEDEN", null, "x", null] } } };
    cleanDeep(broken);
    expect(broken.dc).toBeUndefined();
    const notObj: any = { dc: [1] }; cleanDeep(notObj); expect(notObj.dc).toBeUndefined();
  });
});

const NAMES = ["MU", "SNDK", "ALAB", "CRDO", "SEI", "AAOI", "NVDA", "WDC", "STX", "FN", "AMD", "MRVL", "SIVE.ST", "3006.TW"];
const ATM_FULL = { sh: ["S-3", "2026-06-01", "1633978/000000000126000021/s3.htm", 5e8], p: ["2026-10-01", "1633978/000000000126000020/atm.htm", 1, 1.5e8],
  q: ["2026-11-05", "During the three months ended September 30, 2026, we sold 1,200,000 shares under the at-the-market program for gross proceeds of $45.2 million.", 45.2e6, "text", "1633978/000000000126000010/q.htm"],
  ab: ["ATM_OVERHANG", 15] };
const ON = [["2026-11-20", "The Company received a purchase order from Amazon Web Services, Inc. for $85 million of optical modules.", 85e6, null, "723125/000000000126000050/d1ex991.htm"],
  ["2026-11-10", "ACME announced a follow-on order from Lockheed Martin Corporation for production units.", null, "Lockheed Martin Corporation", "723125/000000000126000052/k101.htm"]];
const ON_DELL = [
  ["2026-11-05", "The Company entered into a supply agreement with Dell Technologies Inc. under which Dell will supply GPU servers worth $200 million.", 200e6, "Dell Technologies Inc", "723125/000000000126000051/k101.htm"]]
const OP_US = { w: ["ok", "2026-11-30", 2, 0.5935, 0.392, "QUOTED_IV"], m: ["ok", "2026-12-18", 20, 0.8947, 0.299, "QUOTED_IV"] };
const DEEP: Record<string, any> = {
  AMD: { op: OP_US, on: ON_DELL },
  MRVL: { op: { w: ["no", "Nasdaq 期權鏈讀取失敗"], m: ["ok", "2026-12-18", 20, null, 0.323, "HISTORICAL_VOL"] } },
  "SIVE.ST": { op: { r: ["SE", "nasdaq_nordic_option_chain", "operator_accepted_unlicensed", "Nasdaq Nordic 期權鏈讀取或解析失敗"] } },
  "2330.TW": { op: { r: ["TW", "taifex_public_options", "reviewed_public_access", null] } },
  FN: { on: ON },
  WDC: { atm: ATM_FULL },
  NVDA: { atm: { sh: ["S-3ASR", "2026-05-01", "1045810/000000000126000030/asr.htm", null], p: ["2026-09-01", "1045810/000000000126000031/plain.htm", 0, null] } },
  STX: { atm: { q: ["2026-11-05", null, 7e7, "tag", null], ab: ["ATM_CAPACITY_UNKNOWN", null] } },
  MU: { ly: ["memory", "記憶體（HBM／DRAM／NAND）"], f13: ["2026-09-30", "EXIT", -1, 5.57e9], ev: [["2026-11-20", "SEC 公告（內容待查）", PATH, 0]] },
  SNDK: { ly: ["memory", "記憶體"], f13: ["2026-09-30", "TRIM", -0.25, 1.2e8] },
  IREN: { f13: ["2026-09-30", "NEW", null, 3e7] },
  ALAB: { ly: ["optical", "光通訊"], ca: ["ALL_STOCK", "PENDING", "first half of calendar year 2028", "MRVL", PATH] },
  AAOI: { ly: ["optical", "光通訊"], ma: [["425", "2026-11-02", PATH], ["S-4", "2026-10-20", "1633978/000119312526000009/s4.htm"]] },
  CRDO: { ly: ["optical", "光通訊"], ev: [["2026-11-02", "公布全股票合併計畫（待核准）", PATH, 1], ["2026-10-01", "SEC 公告（內容待查）", null, 0]] },
  SEI: { ly: ["power", "電力"] },
};

describe("the company card on the production route", () => {
  it("shows each sourced key with its date and link, and nothing for a key that is absent (10-name spot check)", async () => {
    const env = await sealedEnvWithViewModels({ deep: DEEP });
    for (const name of NAMES) {
      const text = await ask(env, `Top20 公司 ${name}`);
      const dc = DEEP[name];
      expect(text.includes("公司深度資料"), `${name} header`).toBe(!!dc);
      expect(text.includes("13F 持倉變動"), `${name} 13F`).toBe(!!dc?.f13);
      expect(text.includes("公司行動"), `${name} action`).toBe(!!dc?.ca);
      expect(text.includes("併購相關申報"), `${name} M&A filing`).toBe(!!dc?.ma);
      expect(text.includes("貨架註冊"), `${name} shelf`).toBe(!!dc?.atm?.sh);
      expect(text.includes("最新 424B5"), `${name} 424B5`).toBe(!!dc?.atm?.p);
      expect(text.includes("10-Q 揭露 ATM 銷售"), `${name} 10-Q sale`).toBe(!!dc?.atm?.q);
      expect(text.includes("最新訂單消息"), `${name} order news`).toBe(!!dc?.on);
      expect(text.includes("每週期權"), `${name} weekly`).toBe(!!dc?.op?.w);
      expect(text.includes("每月期權"), `${name} monthly`).toBe(!!dc?.op?.m);
      expect(text.includes("權利矩陣"), `${name} rights matrix`).toBe(!!dc?.op?.r);
      expect(text).not.toMatch(/Gamma|Theta|Vega/i);                    // Greeks are delta only (the existing model); no other Greek is invented
      for (const [filed, sentence, , customer, path] of dc?.on ?? []) {
        expect(text).toContain(filed); expect(text).toContain("公司公告摘錄"); expect(text).toContain(sentence); expect(text).toContain("含未交貨訂單 / backlog 敘述"); expect(text).not.toContain("不是訂單總額");
        expect(text).toContain("https://www.sec.gov/Archives/edgar/data/" + path);
        if (customer) expect(text).toContain((/\b(?:from|by) /.test(sentence) ? "客戶 " : "相對方 ") + customer);   // Dell sells to the registrant: counterparty, not customer
      }
      expect(text.includes("ATM 規模"), `${name} block reason`).toBe(!!dc?.atm?.ab);
      expect(text).not.toMatch(/thesis_phase|阻擋進場|稀釋壓力/);          // a neutral fact, no claim that a gate is applied
      if (dc?.atm?.sh) { expect(text).toContain(dc.atm.sh[1]); expect(text).toContain("https://www.sec.gov/Archives/edgar/data/" + dc.atm.sh[2]); }
      if (dc?.atm?.q?.[1]) { expect(text).toContain("gross proceeds of $45.2 million"); expect(text).toContain("公司文件摘錄｜US$ 45.2M"); }
      if (dc?.atm) expect(text.replaceAll("註冊上限不是已售或剩餘金額", "")).not.toMatch(/剩餘|尚未售出|仍可發行/);   // no remaining-balance claim (only the disclaimer names it)
      for (const [form, filed, path] of dc?.ma ?? []) { expect(text).toContain(form); expect(text).toContain(filed); expect(text).toContain("https://www.sec.gov/Archives/edgar/data/" + path); }
      if (dc?.f13) { expect(text).toContain(dc.f13[0]); expect(text).toContain("非公司事實"); expect(text).toContain("含買權名目價值"); }
      for (const [date, headline, path] of dc?.ev ?? []) {
        expect(text).toContain(date); expect(text).toContain(headline);
        expect(text.includes("https://www.sec.gov/Archives/edgar/data/" + path), `${name} link ${date}`).toBe(path !== null);
      }
      if (dc?.ca?.[4]) expect(text).toContain("https://www.sec.gov/Archives/edgar/data/" + dc.ca[4]);
      if (!dc) expect(text).not.toMatch(/13F|公司行動|瓶頸層/);
    }
  });

  it("US weekly and monthly show IV and delta with the existing model label or the named reason; a non-US name shows its rights-matrix reason", async () => {
    const env = await sealedEnvWithViewModels({ deep: { AMD: DEEP.AMD, MRVL: DEEP.MRVL, "SIVE.ST": DEEP["SIVE.ST"] } });
    const amd = await ask(env, "Top20 公司 AMD");
    expect(amd).toContain("2026-11-30（2 天）｜IV 59.4%｜Delta 0.39（來源 IV 模型）");
    expect(amd).toContain("2026-12-18（20 天）｜IV 89.5%｜Delta 0.30（來源 IV 模型）");
    expect(amd).toContain("延遲報價，非即時");
    const mrvl = await ask(env, "Top20 公司 MRVL");
    expect(mrvl).toContain("本輪無資料：Nasdaq 期權鏈讀取失敗");
    expect(mrvl).toContain("IV 未提供｜Delta 0.32（逐腿歷史波動率模型）");
    const sive = await ask(env, "Top20 公司 SIVE.ST");
    expect(sive).toContain("瑞典市場：營運者接受（未授權）的延遲來源；本輪讀取失敗（Nasdaq Nordic 期權鏈讀取或解析失敗）");
    expect(sive).not.toContain("每週期權");
  });

  it("a card with every key stays inside the LINE size limits, and an invalid block is dropped without failing the card", async () => {
    const worst = { ly: ["memory", "記憶體（HBM／DRAM／NAND）"], f13: ["2026-09-30", "ADD", 0.4957, 4.4e8], ca: ["ALL_STOCK", "PENDING", "first half of calendar year 2028", "MRVL", PATH],
      ev: [["2026-11-02", "x".repeat(40), PATH, 1], ["2026-11-01", "y".repeat(40), PATH, 0]], ma: [["DEFM14A", "2026-11-10", PATH], ["425", "2026-11-02", PATH]], atm: ATM_FULL, on: ON, op: OP_US };
    const env = await sealedEnvWithViewModels({ deep: { MU: worst, SNDK: { f13: ["bad", "ADD", 1, 1] } } });
    const mu = await ask(env, "Top20 公司 MU");
    expect(mu).toContain("瓶頸層");
    const sndk = await ask(env, "Top20 公司 SNDK");
    expect(sndk).not.toContain("公司深度資料");
    expect(sndk).toContain("SNDK");
  });
});

describe("Top20 row markers (bd)", () => {
  it("each marker shows on its row and in the overview line; a row without one shows none; an invalid list is dropped", async () => {
    const env = await sealedEnvWithViewModels({ bd: { MU: ["13F"], SNDK: ["13F", "ATM", "MA", "ORD"], ALAB: ["MA"], CRDO: ["NOPE", "ATM"], SEI: ["ATM", "ATM"] } });
    const top = await ask(env, "Top20");
    // v3.5.1 (M4): the markers are grey pills on the second line of the row, one pill each (or one shared pill when five messages would be exceeded)
    const rowOf = (ticker: string) => { const at = top.indexOf(`"text":"${top.match(new RegExp(`\\d+\\. ${ticker}"`))?.[0]?.slice(0, -1) ?? ticker}"`); return top.slice(at, at + 3200); };
    const pills = (ticker: string) => [...rowOf(ticker).split('"type":"text","text":"').slice(1).map(x => x.slice(0, x.indexOf('"')))].filter(x => ["13F", "ATM", "併購", "訂單消息", "13F｜ATM｜併購｜訂單消息"].includes(x));
    expect(pills("MU")).toEqual(["13F"]);
    expect(pills("SNDK").join("｜")).toBe("13F｜ATM｜併購｜訂單消息");
    expect(pills("ALAB")).toEqual(["併購"]);
    expect(pills("CRDO")).toEqual([]);                                  // the invalid list is dropped
    expect(pills("SEI")).toEqual([]);                                   // the duplicate list is dropped
    expect(top.split("標記：").length - 1).toBe(3);                    // MU, SNDK, ALAB only: the invalid CRDO and the duplicate SEI lists are dropped
  });

  it("every row with every marker stays inside the LINE size limits, and a v3.4.8 body (no bd) shows no marker", async () => {
    const all: Record<string, string[]> = {};
    const ranks = JSON.parse(readFileSync(resolve(__dirname, "../../tests/golive/fixtures/kv-prior/k013.bin"), "utf-8")).ranks as Array<{ ticker: string }>;
    for (const r of ranks) all[r.ticker] = ["13F", "ATM", "MA", "ORD"];
    const top = await ask(await sealedEnvWithViewModels({ bd: all }), "Top20");
    expect(top.split("標記：").length - 1).toBe(20);
    expect(await ask(await sealedEnvWithViewModels(), "Top20")).not.toContain("標記：");
  });
});

const REAL = process.env.REAL_VM_DIR;
describe.skipIf(!REAL)("real sealed blobs (REAL_VM_DIR)", () => {
  it("every company card of the live-cache seal renders on its route within the limits; a card with dc shows its sourced lines", async () => {
    const dir = REAL!;
    const read = (name: string) => readFileSync(resolve(dir, name), "utf-8");
    const real = { report: read("report.json"), top20: read("v213_vm_top20_v1.json"), company: read("v213_vm_company_v1.json") };
    const cards = JSON.parse(real.company).cards as Record<string, { dc?: Record<string, unknown> }>;
    const env = await sealedEnvWithViewModels({ real });
    const at = Date.parse(JSON.parse(real.report).generated_at) + 3600_000;
    let rendered = 0, withDc = 0;
    for (const [ticker, card] of Object.entries(cards)) {
      const text = await ask(env, `Top20 公司 ${ticker}`, at);
      rendered++;
      if (card.dc) { withDc++; expect(text, ticker).toContain("公司深度資料"); }
    }
    console.log(`REAL company cards rendered ${rendered}/${Object.keys(cards).length}; with dc ${withDc}`);
    expect(rendered).toBe(Object.keys(cards).length);
  });
});
