// v3.4.8 (8a): the sealed T05 quote on Top20 rows and company cards, through the production route (v342SecLineAnswer), plus the payload contract
// both ways with the v3.4.7 Worker (git ref ca47ef9): a v3.4.7 Worker reads a v3.4.8 seal (ignores q / nq), a v3.4.8 Worker reads a v3.4.7 seal
// (NO_QUOTE as before; LINE shows it as 無報價 (T3; it was the generic 資料暫不可用)). With REAL_VM_DIR set (scratch-V347/realrun-v348/out) the same checks run on the real sealed blobs.
import { execFileSync } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, rmSync } from "node:fs";
import { resolve } from "node:path";
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { assertLineMessages } from "../src/line-messages";
import { parseQuery } from "../src/core";
import { parseV345CompanyViewModel, parseV345Top20ViewModel } from "../src/v213/v345-view-models";
import { v342SecLineAnswer } from "../src/v213/v342-sec-growth";
import { GENERATED, sealedEnvWithViewModels } from "./v345-vm-fixture";

const T0 = Date.parse(GENERATED);
const Q = { q: { p: 40.9, c: "USD", d: "2026-11-27", mc: 3.7e9, r6: 12.3, r1: -45.6 } };
const NQ = { nq: "QUARANTINED" };
const V347_REF = "ca47ef9";
const REF_DIR = resolve(__dirname, ".ref-v347");
afterEach(() => { vi.useRealTimers(); });

async function ask(env: unknown, query: string, at = T0 + 3600_000): Promise<string> {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(at);
  const out = await v342SecLineAnswer(env as never, parseQuery(query));
  if (Array.isArray(out) && out.every(m => (m as { type: string }).type === "flex")) assertLineMessages(out as never);
  return JSON.stringify(out);
}

describe("sealed quote on the production route", () => {
  it("Top20 rows and the company card show price, date, market cap, 6M and 1Y; a row without a quote shows its reason", async () => {
    const env = await sealedEnvWithViewModels({ quotes: { AAOI: Q, MU: NQ } });
    const top = await ask(env, "Top20");
    expect(top).toContain("收盤價");
    expect(top).toContain("USD 40.9（2026-11-27）");
    expect(top).toContain("USD 3.7B");
    expect(top).toContain("+12.3%／-45.6%");
    expect(top).toContain("日收盤價，非即時");
    expect(top).toContain("無報價（QUARANTINED）");           // MU keeps NO_QUOTE with its reason
    expect(top).toContain("無報價（無已核准來源）");           // a row with neither q nor nq: the v3.4.7 line
    const card = await ask(env, "Top20 公司 AAOI");
    expect(card).toContain("USD 40.9（2026-11-27）");
    expect(card).toContain("日收盤價（非即時）");
    expect(card).not.toContain("價格 無報價");
    expect(await ask(env, "Top20 公司 MU")).toContain("無報價（QUARANTINED）");
  });

  it("a v3.4.7 seal (no q, no nq) renders NO_QUOTE exactly as before", async () => {
    const env = await sealedEnvWithViewModels();
    const top = await ask(env, "Top20");
    expect(top).toContain("價格 無報價｜非投資建議");
    expect(top).not.toContain("收盤價");
    const card = await ask(env, "Top20 公司 AAOI");
    expect(card).toContain("股價／已實現報酬：無報價");
    expect(card).not.toContain("收盤價");
  });

  it("an invalid quote is dropped, never fatal: the row and the card still render with NO_QUOTE", async () => {
    const bad = { q: { p: -1, c: "usd", d: "2026-11-27" }, nq: "x" };
    const env = await sealedEnvWithViewModels({ quotes: { AAOI: bad, MU: { q: { ...Q.q, r6: 1e9 } } } });
    const top = await ask(env, "Top20");
    expect(top).toContain("應用光電");
    expect(top).not.toContain("收盤價");
    expect(await ask(env, "Top20 公司 AAOI")).toContain("價格 無報價");
  });

  it("the stale banner and the quote line coexist within the render-check limits", async () => {
    const env = await sealedEnvWithViewModels({ quotes: { AAOI: Q } });
    const stale = await ask(env, "Top20", T0 + 10 * 3600_000);
    expect(stale).toContain("舊資料");
    expect(stale).toContain("收盤價");
  });
});

describe("v3.4.7 <-> v3.4.8 payload contract", () => {
  let parseTop20Ref: (input: unknown, sha: string, nowMs?: number) => unknown;
  let parseCompanyRef: (input: unknown, sha: string, nowMs?: number) => unknown;
  let buildTop20Ref: (vm: unknown) => unknown;
  let buildCompanyRef: (shard: unknown, symbol: string) => unknown;
  beforeAll(async () => {
    rmSync(REF_DIR, { recursive: true, force: true }); mkdirSync(REF_DIR, { recursive: true });
    execFileSync("git", ["archive", "--format=tar", "-o", resolve(REF_DIR, "ref.tar"), V347_REF, "cloud/src", "config"], { cwd: resolve(__dirname, "../..") });
    execFileSync("tar", ["-xf", "ref.tar"], { cwd: REF_DIR });
    expect(existsSync(resolve(REF_DIR, "cloud/src/v213/v345-view-models.ts"))).toBe(true);
    const mod = await import(/* @vite-ignore */ resolve(REF_DIR, "cloud/src/v213/v345-view-models.ts"));
    parseTop20Ref = mod.parseV345Top20ViewModel; parseCompanyRef = mod.parseV345CompanyViewModel;
    buildTop20Ref = mod.buildTop20FlexFromViewModel; buildCompanyRef = mod.buildCompanyCardFromViewModel;
  });
  afterAll(() => rmSync(REF_DIR, { recursive: true, force: true }));

  it("each Worker parses AND renders the other's Top20 and company bodies (price_state stays the NO_QUOTE literal; q, nq, rot and lk are additive)", () => {
    const sha = "d".repeat(64);
    const base = { schema: "V345_TOP20_VIEW_MODEL_V1", generated_at: GENERATED, report_sha256: sha, price_state: "NO_QUOTE",
      coverage: { frozen_industry_layer_count: 13, screened_symbol_count: 61, sec_listing_identity_count: 36, annual_two_period_sec_bound_count: 28,
        latest_annual_filed_at: "2026-08-01", latest_annual_period_end: "2026-06-30", sec_identity_retrieved_at: GENERATED, sec_annual_retrieved_at: GENERATED } };
    const row = (i: number, extra: object) => ({ rank: i, ticker: "T" + i, score: 50, original_layer: "L", revenue_yoy: 0.1, net_income_margin: null, annual_revenue_usd: 1e9,
      prior_annual_revenue_usd: 9e8, filed: "2026-08-01", period_end: "2026-06-30", price_state: "NO_QUOTE", has_option_card: false, option_shard: null, name_zh: null, ...extra });
    const now = T0 + 60_000;
    for (const [extra, label] of [[{}, "v3.4.7 body"], [Q, "v3.4.8 body with q"], [NQ, "v3.4.8 body with nq"]] as const) {
      const rot = { v: 1, q: "2026Q3", label: null, co: [["T1", 1, "NEW", "首次排名"]], ind: [["alpha", "Synthetic alpha", 1, "NEW", "首次排名"]] };   // 5b: additive top-level block
      const body = { ...base, rot, rows: Array.from({ length: 20 }, (_, i) => row(i + 1, extra)) };
      expect(parseTop20Ref(JSON.parse(JSON.stringify(body)), sha, now), `ref reads ${label}`).not.toBeNull();
      expect(parseV345Top20ViewModel(JSON.parse(JSON.stringify(body)), sha, now), `cur reads ${label}`).not.toBeNull();
      const card = { ticker: "AAOI", state: "SEC_IDENTITY_NO_BOUND_ANNUAL_FACTS", price_state: "NO_QUOTE", has_option_card: false, option_shard: null, name_zh: null, rank: null,
        score: null, original_layer: null, annual_revenue_usd: null, prior_annual_revenue_usd: null, ...extra };
      const shard = { schema: "V345_COMPANY_VIEW_MODEL_V1", generated_at: GENERATED, report_sha256: sha, price_state: "NO_QUOTE", sec_annual_retrieved_at: GENERATED,
        shard_index: 0, shard_count: 1, cards: { AAOI: card }, lk: JSON.parse(readFileSync(resolve(__dirname, "../../tests/fixtures/v348-lookup-lk.json"), "utf-8")) };   // 6: top-level lookup block
      const refTop = parseTop20Ref(JSON.parse(JSON.stringify(body)), sha, now);
      const refShard = parseCompanyRef(JSON.parse(JSON.stringify(shard)), sha, now);
      expect(refShard, `ref reads card ${label}`).not.toBeNull();
      expect(parseV345CompanyViewModel(JSON.parse(JSON.stringify(shard)), sha, now), `cur reads card ${label}`).not.toBeNull();
      // render level: the v3.4.7 card and Top20 builders produce valid LINE messages from the v3.4.8 body
      const refCard = buildCompanyRef(refShard, "AAOI") as never[] | null;
      expect(refCard, `ref renders card ${label}`).not.toBeNull();
      assertLineMessages(refCard as never);
      const refFlex = buildTop20Ref(refTop) as never[];
      expect(refFlex.length, `ref renders Top20 ${label}`).toBeGreaterThan(0);
      assertLineMessages(refFlex as never);
    }
  });
});

const REAL = process.env.REAL_VM_DIR;
describe.skipIf(!REAL)("real sealed blobs (REAL_VM_DIR)", () => {
  it("every company card of the live-cache seal is quoted or names why, and Top20 and company routes render", async () => {
    const dir = REAL!;
    const read = (name: string) => readFileSync(resolve(dir, name), "utf-8");
    const real = { report: read("report.json"), top20: read("v213_vm_top20_v1.json"), company: read("v213_vm_company_v1.json") };
    const cards = Object.values(JSON.parse(real.company).cards) as Array<{ q?: unknown; nq?: string }>;
    const quoted = cards.filter(c => c.q).length;
    console.log(`REAL cards quoted ${quoted}/${cards.length}; top20 rows quoted ${(JSON.parse(real.top20).rows as Array<{ q?: unknown }>).filter(r => r.q).length}/20`);
    expect(quoted).toBeGreaterThanOrEqual(58);
    expect(cards.filter(c => !c.q && !c.nq)).toHaveLength(0);
    const env = await sealedEnvWithViewModels({ real });
    const at = Date.parse(JSON.parse(real.report).generated_at) + 3600_000;
    const top = await ask(env, "Top20", at);
    expect(top).toContain("收盤價");
    const first = (JSON.parse(real.top20).rows as Array<{ ticker: string }>)[0]!.ticker;
    expect(await ask(env, `Top20 公司 ${first}`, at)).toContain("收盤價");
  });
});
