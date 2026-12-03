// v3.4.8 <-> v3.4.9 payload contract at render level (git ref 7d81084 = the live v3.4.8 Worker): the v3.4.8 builders parse AND render a v3.4.9 body
// (dc, bd and op are ignored), and the v3.4.9 builders parse AND render a v3.4.8 body (no dc, bd or op) and a body whose v3.4.9 keys are invalid.
import { execFileSync } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, rmSync } from "node:fs";
import { resolve } from "node:path";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { assertLineMessages } from "../src/line-messages";
import {
  buildCompanyCardFromViewModel, buildTop20FlexFromViewModel, parseV345CompanyViewModel, parseV345Top20ViewModel,
} from "../src/v213/v345-view-models";
import { GENERATED } from "./v345-vm-fixture";

const V348_REF = "7d81084";
const REF_DIR = resolve(__dirname, ".ref-v348");
const T0 = Date.parse(GENERATED);
const PATH = "1633978/000119312526442758/d163169dex991.htm";
// every v3.4.9 key at its sealed shape (extended with each item)
export const DC_ALL = { ly: ["memory", "記憶體"], f13: ["2026-09-30", "ADD", 0.5, 4e8], ev: [["2026-11-02", "標題", PATH, 1]], ca: ["ALL_STOCK", "PENDING", null, "MRVL", PATH], ma: [["425", "2026-11-02", PATH]],
  on: [["2026-11-20", "The Company received a purchase order for $85 million.", 85e6, null, PATH]],
  op: { w: ["ok", "2026-11-30", 2, 0.5935, 0.392, "QUOTED_IV"], m: ["no", "期權鏈讀取失敗"] },
  atm: { sh: ["S-3", "2026-06-01", PATH, 5e8], p: ["2026-10-01", PATH, 1, 1.5e8], q: ["2026-11-05", null, 7e7, "tag", PATH], ab: ["ATM_OVERHANG", 15] } };
export const BD_ALL = ["13F", "ATM", "MA", "ORD"];   // Top20 row markers (13)

describe("v3.4.8 <-> v3.4.9 payload contract", () => {
  let parseTop20Ref: (input: unknown, sha: string, nowMs?: number) => unknown;
  let parseCompanyRef: (input: unknown, sha: string, nowMs?: number) => unknown;
  let buildTop20Ref: (vm: unknown) => unknown;
  let buildCompanyRef: (shard: unknown, symbol: string) => unknown;
  beforeAll(async () => {
    rmSync(REF_DIR, { recursive: true, force: true }); mkdirSync(REF_DIR, { recursive: true });
    execFileSync("git", ["archive", "--format=tar", "-o", resolve(REF_DIR, "ref.tar"), V348_REF, "cloud/src", "config"], { cwd: resolve(__dirname, "../..") });
    execFileSync("tar", ["-xf", "ref.tar"], { cwd: REF_DIR });
    expect(existsSync(resolve(REF_DIR, "cloud/src/v213/v345-view-models.ts"))).toBe(true);
    const mod = await import(/* @vite-ignore */ resolve(REF_DIR, "cloud/src/v213/v345-view-models.ts"));
    parseTop20Ref = mod.parseV345Top20ViewModel; parseCompanyRef = mod.parseV345CompanyViewModel;
    buildTop20Ref = mod.buildTop20FlexFromViewModel; buildCompanyRef = mod.buildCompanyCardFromViewModel;
  });
  afterAll(() => rmSync(REF_DIR, { recursive: true, force: true }));

  const sha = "d".repeat(64);
  const base = { schema: "V345_TOP20_VIEW_MODEL_V1", generated_at: GENERATED, report_sha256: sha, price_state: "NO_QUOTE",
    coverage: { frozen_industry_layer_count: 13, screened_symbol_count: 61, sec_listing_identity_count: 36, annual_two_period_sec_bound_count: 28,
      latest_annual_filed_at: "2026-08-01", latest_annual_period_end: "2026-06-30", sec_identity_retrieved_at: GENERATED, sec_annual_retrieved_at: GENERATED } };
  const row = (i: number, extra: object) => ({ rank: i, ticker: "T" + i, score: 50, original_layer: "L", revenue_yoy: 0.1, net_income_margin: null, annual_revenue_usd: 1e9,
    prior_annual_revenue_usd: 9e8, filed: "2026-08-01", period_end: "2026-06-30", price_state: "NO_QUOTE", has_option_card: false, option_shard: null, name_zh: null, ...extra });
  const now = T0 + 60_000;
  const clone = (v: unknown): any => JSON.parse(JSON.stringify(v));

  it("a v3.4.8 Worker drops the estimate block of a card with the new L4 label (the card still renders); a v3.4.9 Worker accepts the old L4 label", () => {
    const ladders = JSON.parse(readFileSync(resolve(__dirname, "fixtures/v346-estimate-ladders.json"), "utf-8")).MU;
    const card = (label: string) => ({ ticker: "AAOI", state: "SEC_IDENTITY_NO_BOUND_ANNUAL_FACTS", price_state: "NO_QUOTE", has_option_card: false, option_shard: null, name_zh: null, rank: null,
      score: null, original_layer: null, annual_revenue_usd: null, prior_annual_revenue_usd: null, estimate_ladders: { ...clone(ladders), ord: { ...clone(ladders.ord), lv: 4, label } } });
    const shard = (label: string) => ({ schema: "V345_COMPANY_VIEW_MODEL_V1", generated_at: GENERATED, report_sha256: sha, price_state: "NO_QUOTE", sec_annual_retrieved_at: GENERATED,
      shard_index: 0, shard_count: 1, cards: { AAOI: card(label) } });
    const refNew = parseCompanyRef(clone(shard("預收款/合約負債(不是訂單)")), sha, now) as { cards: { AAOI: { estimate_ladders?: unknown } } };
    expect(refNew.cards.AAOI.estimate_ladders).toBeUndefined();
    assertLineMessages(buildCompanyRef(refNew, "AAOI") as never);
    for (const label of ["預收款/合約負債(不是訂單)", "合約負債下限(非完整訂單)"]) {
      const cur = parseV345CompanyViewModel(clone(shard(label)), sha, now)!;
      expect(cur.cards.AAOI!.estimate_ladders, label).toBeDefined();
      assertLineMessages(buildCompanyCardFromViewModel(cur, "AAOI")! as never);
    }
  });

  it("each Worker parses AND renders the other's Top20 and company bodies", () => {
    const bad = { bd: ["NOPE", 1], op: "x" };
    for (const [rowExtra, cardExtra, label] of [[{}, {}, "v3.4.8 body"], [{ bd: BD_ALL }, { dc: DC_ALL }, "v3.4.9 body"], [bad, { dc: { ly: [1], f13: ["bad"] } }, "v3.4.9 body with invalid keys"]] as const) {
      const body = { ...base, rows: Array.from({ length: 20 }, (_, i) => row(i + 1, rowExtra)) };
      const card = { ticker: "AAOI", state: "SEC_IDENTITY_NO_BOUND_ANNUAL_FACTS", price_state: "NO_QUOTE", has_option_card: false, option_shard: null, name_zh: null, rank: null,
        score: null, original_layer: null, annual_revenue_usd: null, prior_annual_revenue_usd: null, ...cardExtra };
      const shard = { schema: "V345_COMPANY_VIEW_MODEL_V1", generated_at: GENERATED, report_sha256: sha, price_state: "NO_QUOTE", sec_annual_retrieved_at: GENERATED,
        shard_index: 0, shard_count: 1, cards: { AAOI: card } };
      const refTop = parseTop20Ref(clone(body), sha, now);
      const refShard = parseCompanyRef(clone(shard), sha, now);
      expect(refTop, `ref reads Top20 ${label}`).not.toBeNull();
      expect(refShard, `ref reads card ${label}`).not.toBeNull();
      const curTop = parseV345Top20ViewModel(clone(body), sha, now);
      const curShard = parseV345CompanyViewModel(clone(shard), sha, now);
      expect(curTop, `cur reads Top20 ${label}`).not.toBeNull();
      expect(curShard, `cur reads card ${label}`).not.toBeNull();
      assertLineMessages(buildCompanyRef(refShard, "AAOI") as never);
      assertLineMessages(buildTop20Ref(refTop) as never);
      assertLineMessages(buildCompanyCardFromViewModel(curShard!, "AAOI")! as never);
      assertLineMessages(buildTop20FlexFromViewModel(curTop!) as never);
    }
  });
});
