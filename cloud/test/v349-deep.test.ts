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
      ma: [["425", "2026-11-02", PATH]], bad: [1], xx: "y" } };
    cleanDeep(card);
    expect(Object.keys(card.dc)).toEqual(["ly", "f13", "ev", "ca", "ma"]);
    const broken: any = { dc: { ly: ["memory"], f13: ["2026-13-45", "ADD", 0.5, 4e8], ev: [["2026-11-02", "標題", "https://evil.example/x", 1]], ca: ["a", "b", null, "MRVL", "../x"], ma: [["10-K", "2026-11-02", PATH]] } };
    cleanDeep(broken);
    expect(broken.dc).toBeUndefined();
    const notObj: any = { dc: [1] }; cleanDeep(notObj); expect(notObj.dc).toBeUndefined();
  });
});

const NAMES = ["MU", "SNDK", "ALAB", "CRDO", "SEI", "AAOI", "NVDA", "WDC", "STX", "FN"];
const DEEP: Record<string, any> = {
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
      for (const [form, filed, path] of dc?.ma ?? []) { expect(text).toContain(form); expect(text).toContain(filed); expect(text).toContain("https://www.sec.gov/Archives/edgar/data/" + path); }
      if (dc?.f13) { expect(text).toContain(dc.f13[0]); expect(text).toContain("非公司事實"); }
      for (const [date, headline, path] of dc?.ev ?? []) {
        expect(text).toContain(date); expect(text).toContain(headline);
        expect(text.includes("https://www.sec.gov/Archives/edgar/data/" + path), `${name} link ${date}`).toBe(path !== null);
      }
      if (dc?.ca?.[4]) expect(text).toContain("https://www.sec.gov/Archives/edgar/data/" + dc.ca[4]);
      if (!dc) expect(text).not.toMatch(/13F|公司行動|瓶頸層/);
    }
  });

  it("a card with every key stays inside the LINE size limits, and an invalid block is dropped without failing the card", async () => {
    const worst = { ly: ["memory", "記憶體（HBM／DRAM／NAND）"], f13: ["2026-09-30", "ADD", 0.4957, 4.4e8], ca: ["ALL_STOCK", "PENDING", "first half of calendar year 2028", "MRVL", PATH],
      ev: [["2026-11-02", "x".repeat(40), PATH, 1], ["2026-11-01", "y".repeat(40), PATH, 0]], ma: [["DEFM14A", "2026-11-10", PATH], ["425", "2026-11-02", PATH]] };
    const env = await sealedEnvWithViewModels({ deep: { MU: worst, SNDK: { f13: ["bad", "ADD", 1, 1] } } });
    const mu = await ask(env, "Top20 公司 MU");
    expect(mu).toContain("瓶頸層");
    const sndk = await ask(env, "Top20 公司 SNDK");
    expect(sndk).not.toContain("公司深度資料");
    expect(sndk).toContain("SNDK");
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
