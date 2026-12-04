// v3.4.9 (8): the company deep card (dc): per-key validation, the production route, and "no claim without a sourced field" over a 10-name fixture.
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanDeep } from "../src/v213/v349-deep";
import { hasAll } from "./helpers/flex-assert";
import { askSec, GENERATED, sealedEnvWithViewModels } from "./v345-vm-fixture";

const T0 = Date.parse(GENERATED), PATH = "1633978/000119312526442758/d163169dex991.htm", EDGAR = "https://www.sec.gov/Archives/edgar/data/";
const ask = async (env: unknown, q: string, at = T0 + 3600_000) => (await askSec(env, q, at))!;
afterEach(() => { vi.useRealTimers(); });
describe("dc validation", () => {
  it("drops every invalid or unknown key on its own and the whole block when nothing is left", () => {
    const card: any = { dc: { ly: ["memory", "記憶體"], f13: ["2026-09-30", "ADD", 0.5, 4e8], ev: [["2026-11-02", "標題", PATH, 1]], ca: ["ALL_STOCK", "PENDING", null, "MRVL", PATH], ma: [["425", "2026-11-02", PATH]], atm: { p: ["2026-10-01", PATH, 1, 1.5e8], zz: 1 }, op: { w: ["no", "reason"], q: 1 }, on: [["2026-11-20", "We received a purchase order for $85 million.", 85e6, null, PATH]], bad: [1], xx: "y" } };
    cleanDeep(card); expect(Object.keys(card.dc)).toEqual(["ly", "f13", "ev", "ca", "ma", "atm", "op", "on"]); expect(Object.keys(card.dc.op)).toEqual(["w"]); expect(Object.keys(card.dc.atm)).toEqual(["p"]);
    const broken: any = { dc: { ly: ["memory"], f13: ["2026-13-45", "ADD", 0.5, 4e8], ev: [["2026-11-02", "標題", "https://evil.example/x", 1]], ca: ["a", "b", null, "MRVL", "../x"], ma: [["10-K", "2026-11-02", PATH]], atm: { sh: ["S-3", "2026-06-01", PATH, -5], p: ["x", PATH, 1, null], q: ["2026-11-05", null, 5, "text", null], ab: ["ATM_SAFE", 1] }, on: [["2026-11-20", "a sentence with neither an amount nor a customer", null, null, PATH]], op: { w: ["ok", "2026-11-30", 2, 99, 0.3, "NOT_A_BASIS"], r: ["SWEDEN", null, "x", null] } } };
    cleanDeep(broken); expect(broken.dc).toBeUndefined(); const notObj: any = { dc: [1] }; cleanDeep(notObj); expect(notObj.dc).toBeUndefined();
  });
});
const NAMES = ["MU", "SNDK", "ALAB", "CRDO", "SEI", "AAOI", "NVDA", "WDC", "STX", "FN", "AMD", "MRVL", "SIVE.ST", "3006.TW"];
const ATM_FULL = { sh: ["S-3", "2026-06-01", "1633978/000000000126000021/s3.htm", 5e8], p: ["2026-10-01", "1633978/000000000126000020/atm.htm", 1, 1.5e8], q: ["2026-11-05", "During the three months ended September 30, 2026, we sold 1,200,000 shares under the at-the-market program for gross proceeds of $45.2 million.", 45.2e6, "text", "1633978/000000000126000010/q.htm"], ab: ["ATM_OVERHANG", 15] };
const ON = [["2026-11-20", "The Company received a purchase order from Amazon Web Services, Inc. for $85 million of optical modules.", 85e6, null, "723125/000000000126000050/d1ex991.htm"], ["2026-11-10", "ACME announced a follow-on order from Lockheed Martin Corporation for production units.", null, "Lockheed Martin Corporation", "723125/000000000126000052/k101.htm"]], OP_US = { w: ["ok", "2026-11-30", 2, 0.5935, 0.392, "QUOTED_IV"], m: ["ok", "2026-12-18", 20, 0.8947, 0.299, "QUOTED_IV"] };
const DEEP: Record<string, any> = {
  AMD: { op: OP_US, on: [["2026-11-05", "The Company entered into a supply agreement with Dell Technologies Inc. under which Dell will supply GPU servers worth $200 million.", 200e6, "Dell Technologies Inc", "723125/000000000126000051/k101.htm"]] },
  MRVL: { op: { w: ["no", "Nasdaq 期權鏈讀取失敗"], m: ["ok", "2026-12-18", 20, null, 0.323, "HISTORICAL_VOL"] } }, "SIVE.ST": { op: { r: ["SE", "nasdaq_nordic_option_chain", "operator_accepted_unlicensed", "Nasdaq Nordic 期權鏈讀取或解析失敗"] } }, "2330.TW": { op: { r: ["TW", "taifex_public_options", "reviewed_public_access", null] } }, FN: { on: ON }, WDC: { atm: ATM_FULL },
  NVDA: { atm: { sh: ["S-3ASR", "2026-05-01", "1045810/000000000126000030/asr.htm", null], p: ["2026-09-01", "1045810/000000000126000031/plain.htm", 0, null] } }, STX: { atm: { q: ["2026-11-05", null, 7e7, "tag", null], ab: ["ATM_CAPACITY_UNKNOWN", null] } }, MU: { ly: ["memory", "記憶體（HBM／DRAM／NAND）"], f13: ["2026-09-30", "EXIT", -1, 5.57e9], ev: [["2026-11-20", "SEC 公告（內容待查）", PATH, 0]] },
  SNDK: { ly: ["memory", "記憶體"], f13: ["2026-09-30", "TRIM", -0.25, 1.2e8] }, IREN: { f13: ["2026-09-30", "NEW", null, 3e7] }, ALAB: { ly: ["optical", "光通訊"], ca: ["ALL_STOCK", "PENDING", "first half of calendar year 2028", "MRVL", PATH] },
  AAOI: { ly: ["optical", "光通訊"], ma: [["425", "2026-11-02", PATH], ["S-4", "2026-10-20", "1633978/000119312526000009/s4.htm"]] }, CRDO: { ly: ["optical", "光通訊"], ev: [["2026-11-02", "公布全股票合併計畫（待核准）", PATH, 1], ["2026-10-01", "SEC 公告（內容待查）", null, 0]] }, SEI: { ly: ["power", "電力"] },
};
describe("the company card on the production route", () => {
  it("shows each sourced key with its date and link, and nothing for a key that is absent (10-name spot check)", async () => {
    const env = await sealedEnvWithViewModels({ deep: DEEP });
    for (const name of NAMES) {
      const text = await ask(env, `Top20 公司 ${name}`), dc = DEEP[name];
      for (const [label, ok] of [["公司深度資料", !!dc], ["13F 持倉變動", !!dc?.f13], ["公司行動", !!dc?.ca], ["併購相關申報", !!dc?.ma], ["貨架註冊", !!dc?.atm?.sh], ["最新 424B5", !!dc?.atm?.p], ["10-Q 揭露 ATM 銷售", !!dc?.atm?.q], ["最新訂單消息", !!dc?.on], ["每週期權", !!dc?.op?.w], ["每月期權", !!dc?.op?.m], ["權利矩陣", !!dc?.op?.r], ["ATM 規模", !!dc?.atm?.ab]] as const) expect(text.includes(label), `${name}:${label}`).toBe(ok);
      expect(text).not.toMatch(/Gamma|Theta|Vega/i); expect(text).not.toMatch(/thesis_phase|阻擋進場|稀釋壓力/);
      for (const [filed, sentence, , customer, path] of dc?.on ?? []) { hasAll(text, [filed, "公司公告摘錄", sentence, "含未交貨訂單 / backlog 敘述", EDGAR + path]); expect(text).not.toContain("不是訂單總額"); if (customer) expect(text).toContain((/\b(?:from|by) /.test(sentence) ? "客戶 " : "相對方 ") + customer); }
      if (dc?.atm?.sh) hasAll(text, [dc.atm.sh[1], EDGAR + dc.atm.sh[2]]); if (dc?.atm?.q?.[1]) hasAll(text, ["gross proceeds of $45.2 million", "公司文件摘錄｜US$ 45.2M"]);
      if (dc?.atm) expect(text.replaceAll("註冊上限不是已售或剩餘金額", "")).not.toMatch(/剩餘|尚未售出|仍可發行/);
      for (const [form, filed, path] of dc?.ma ?? []) hasAll(text, [form, filed, EDGAR + path]); if (dc?.f13) hasAll(text, [dc.f13[0], "非公司事實", "含買權名目價值"]);
      for (const [date, headline, path] of dc?.ev ?? []) { hasAll(text, [date, headline]); expect(text.includes(EDGAR + path), `${name} link ${date}`).toBe(path !== null); }
      if (dc?.ca?.[4]) expect(text).toContain(EDGAR + dc.ca[4]); if (!dc) expect(text).not.toMatch(/13F|公司行動|瓶頸層/);
    }
  });
  it("US weekly and monthly show IV and delta with the existing model label or the named reason; a non-US name shows its rights-matrix reason", async () => {
    const env = await sealedEnvWithViewModels({ deep: { AMD: DEEP.AMD, MRVL: DEEP.MRVL, "SIVE.ST": DEEP["SIVE.ST"] } });
    hasAll(await ask(env, "Top20 公司 AMD"), ["2026-11-30（2 天）｜IV 59.4%｜Delta 0.39（來源 IV 模型）", "2026-12-18（20 天）｜IV 89.5%｜Delta 0.30（來源 IV 模型）", "延遲報價，非即時"]);
    hasAll(await ask(env, "Top20 公司 MRVL"), ["本輪無資料：Nasdaq 期權鏈讀取失敗", "IV 未提供｜Delta 0.32（逐腿歷史波動率模型）"]);
    const sive = await ask(env, "Top20 公司 SIVE.ST"); expect(sive).toContain("瑞典市場：營運者接受（未授權）的延遲來源；本輪讀取失敗（Nasdaq Nordic 期權鏈讀取或解析失敗）"); expect(sive).not.toContain("每週期權");
  });
  it("a card with every key stays inside the LINE size limits, and an invalid block is dropped without failing the card", async () => {
    const worst = { ly: ["memory", "記憶體（HBM／DRAM／NAND）"], f13: ["2026-09-30", "ADD", 0.4957, 4.4e8], ca: ["ALL_STOCK", "PENDING", "first half of calendar year 2028", "MRVL", PATH], ev: [["2026-11-02", "x".repeat(40), PATH, 1], ["2026-11-01", "y".repeat(40), PATH, 0]], ma: [["DEFM14A", "2026-11-10", PATH], ["425", "2026-11-02", PATH]], atm: ATM_FULL, on: ON, op: OP_US };
    const env = await sealedEnvWithViewModels({ deep: { MU: worst, SNDK: { f13: ["bad", "ADD", 1, 1] } } });
    expect(await ask(env, "Top20 公司 MU")).toContain("瓶頸層"); const sndk = await ask(env, "Top20 公司 SNDK"); expect(sndk).not.toContain("公司深度資料"); expect(sndk).toContain("SNDK");
  });
});
describe("Top20 row markers (bd)", () => {
  it("each marker shows on its row and in the overview line; a row without one shows none; an invalid list is dropped", async () => {
    const top = await ask(await sealedEnvWithViewModels({ bd: { MU: ["13F"], SNDK: ["13F", "ATM", "MA", "ORD"], ALAB: ["MA"], CRDO: ["NOPE", "ATM"], SEI: ["ATM", "ATM"] } }), "Top20");
    const rowOf = (ticker: string) => top.slice(top.indexOf(`"text":"${top.match(new RegExp(`\\d+\\. ${ticker}"`))?.[0]?.slice(0, -1) ?? ticker}"`), top.indexOf(`"text":"${top.match(new RegExp(`\\d+\\. ${ticker}"`))?.[0]?.slice(0, -1) ?? ticker}"`) + 3200);
    const pills = (ticker: string) => rowOf(ticker).split('"type":"text","text":"').slice(1).map(x => x.slice(0, x.indexOf('"'))).filter(x => ["13F", "ATM", "併購", "訂單消息", "13F｜ATM｜併購｜訂單消息"].includes(x));
    expect(pills("MU")).toEqual(["13F"]); expect(pills("SNDK").join("｜")).toBe("13F｜ATM｜併購｜訂單消息");
    expect(pills("ALAB")).toEqual(["併購"]); expect(pills("CRDO")).toEqual([]); expect(pills("SEI")).toEqual([]); expect(top.split("標記：").length - 1).toBe(3);
  });
  it("every row with every marker stays inside the LINE size limits, and a v3.4.8 body (no bd) shows no marker", async () => {
    const ranks = JSON.parse(readFileSync(resolve(__dirname, "../../tests/golive/fixtures/kv-prior/k013.bin"), "utf-8")).ranks as Array<{ ticker: string }>;
    expect((await ask(await sealedEnvWithViewModels({ bd: Object.fromEntries(ranks.map(r => [r.ticker, ["13F", "ATM", "MA", "ORD"]])) }), "Top20")).split("標記：").length - 1).toBe(20);
    expect(await ask(await sealedEnvWithViewModels(), "Top20")).not.toContain("標記：");
  });
});
const REAL = process.env.REAL_VM_DIR;
describe.skipIf(!REAL)("real sealed blobs (REAL_VM_DIR)", () => {
  it("every company card of the live-cache seal renders on its route within the limits; a card with dc shows its sourced lines", async () => {
    const read = (name: string) => readFileSync(resolve(REAL!, name), "utf-8"), real = { report: read("report.json"), top20: read("v213_vm_top20_v1.json"), company: read("v213_vm_company_v1.json") };
    const cards = JSON.parse(real.company).cards as Record<string, { dc?: Record<string, unknown> }>, env = await sealedEnvWithViewModels({ real }), at = Date.parse(JSON.parse(real.report).generated_at) + 3600_000;
    let rendered = 0, withDc = 0; for (const [ticker, card] of Object.entries(cards)) { const text = await ask(env, `Top20 公司 ${ticker}`, at); rendered++; if (card.dc) { withDc++; expect(text, ticker).toContain("公司深度資料"); } }
    console.log(`REAL company cards rendered ${rendered}/${Object.keys(cards).length}; with dc ${withDc}`); expect(rendered).toBe(Object.keys(cards).length);
  });
});
