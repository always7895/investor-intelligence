// v3.5.0 (T16): the estimate scorecard `sc` (card block and Top20): validation, rendering, and the contract against the live v3.4.9-r1 Worker (git ref 1419b45):
// the live builders parse AND render a body with sc (ignored), and the new builders render a body without sc with every text of the live ones (v3.5.1: no longer byte-identical, the cards were redesigned).
import { execFileSync } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, rmSync } from "node:fs";
import { resolve } from "node:path";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { assertLineMessages } from "../src/line-messages";
import {
  buildCompanyCardFromViewModel, buildTop20FlexFromViewModel, parseV345CompanyViewModel, parseV345Top20ViewModel,
} from "../src/v213/v345-view-models";
import { TOKENS } from "../src/v213/design-tokens";
import { isZeroMove } from "../src/v213/line-theme";
import { top20ScoreLine } from "../src/v213/v350-scorecard";
import { GENERATED } from "./v345-vm-fixture";

const LIVE_REF = "1419b45";
const REF_DIR = resolve(__dirname, ".ref-v349r1");
const T0 = Date.parse(GENERATED);
const clone = (v: unknown): any => JSON.parse(JSON.stringify(v));
const ladders = JSON.parse(readFileSync(resolve(__dirname, "fixtures/v346-estimate-ladders.json"), "utf-8")).MU;
const SC = { p: [["rev", 6, "L3", 310, 322, 1]], hr: { "rev:L3": [1, 1] } };
const TOP_SC = { rec: 40, n: 2, m: { "rev:L3": [1, 1] } };
const PX_SC = { p: [["px", 6, "QUOTED", 3, 10, 0], ["rev", 6, "L3", 310, 322, 1]], hr: { "px:QUOTED": [0, 1], "rev:L3": [1, 1] } };   // an old seal
const sha = "d".repeat(64);
const all = (v: unknown) => JSON.stringify(v);

describe("v3.5.0 scorecard", () => {
  let parseTop20Ref: (i: unknown, s: string, n?: number) => unknown;
  let parseCompanyRef: (i: unknown, s: string, n?: number) => unknown;
  let buildTop20Ref: (vm: unknown) => unknown;
  let buildCompanyRef: (shard: unknown, symbol: string) => unknown;
  beforeAll(async () => {
    rmSync(REF_DIR, { recursive: true, force: true }); mkdirSync(REF_DIR, { recursive: true });
    execFileSync("git", ["archive", "--format=tar", "-o", resolve(REF_DIR, "ref.tar"), LIVE_REF, "cloud/src", "config"], { cwd: resolve(__dirname, "../..") });
    execFileSync("tar", ["-xf", "ref.tar"], { cwd: REF_DIR });
    expect(existsSync(resolve(REF_DIR, "cloud/src/v213/v345-view-models.ts"))).toBe(true);
    const mod = await import(/* @vite-ignore */ resolve(REF_DIR, "cloud/src/v213/v345-view-models.ts"));
    parseTop20Ref = mod.parseV345Top20ViewModel; parseCompanyRef = mod.parseV345CompanyViewModel;
    buildTop20Ref = mod.buildTop20FlexFromViewModel; buildCompanyRef = mod.buildCompanyCardFromViewModel;
  });
  afterAll(() => rmSync(REF_DIR, { recursive: true, force: true }));

  const base = { schema: "V345_TOP20_VIEW_MODEL_V1", generated_at: GENERATED, report_sha256: sha, price_state: "NO_QUOTE",
    coverage: { frozen_industry_layer_count: 13, screened_symbol_count: 61, sec_listing_identity_count: 36, annual_two_period_sec_bound_count: 28,
      latest_annual_filed_at: "2026-08-01", latest_annual_period_end: "2026-06-30", sec_identity_retrieved_at: GENERATED, sec_annual_retrieved_at: GENERATED } };
  const row = (i: number) => ({ rank: i, ticker: "T" + i, score: 50, original_layer: "L", revenue_yoy: 0.1, net_income_margin: null, annual_revenue_usd: 1e9,
    prior_annual_revenue_usd: 9e8, filed: "2026-08-01", period_end: "2026-06-30", price_state: "NO_QUOTE", has_option_card: false, option_shard: null, name_zh: null });
  const top = (extra: object) => ({ ...base, rows: Array.from({ length: 20 }, (_, i) => row(i + 1)), ...extra });
  const shard = (block: unknown) => ({ schema: "V345_COMPANY_VIEW_MODEL_V1", generated_at: GENERATED, report_sha256: sha, price_state: "NO_QUOTE", sec_annual_retrieved_at: GENERATED,
    shard_index: 0, shard_count: 1, cards: { MU: { ticker: "MU", state: "SEC_IDENTITY_NO_BOUND_ANNUAL_FACTS", price_state: "NO_QUOTE", has_option_card: false, option_shard: null, name_zh: null,
      rank: null, score: null, original_layer: null, annual_revenue_usd: null, prior_annual_revenue_usd: null, estimate_ladders: block } } });
  const now = T0 + 60_000;

  it("renders 上期預估 vs 實際, the method hit rate and the Top20 summary line", () => {
    const cur = parseV345CompanyViewModel(shard({ ...clone(ladders), sc: SC }), sha, now)!;
    expect(cur.cards.MU!.estimate_ladders!.sc).toBeDefined();
    const text = all(buildCompanyCardFromViewModel(cur, "MU"));
    expect(text).toContain("預估 " + "USD 310");
    expect(text).toContain("命中率 營收 L3 1/1（100%）");
    expect(text).not.toMatch(/熊|牛|股價 P|上期預估 vs 實際（股價/);   // v3.5.4: no price row and no 熊牛 footnote
    expect(text.split("營收命中=實際落在回測帶內").length - 1).toBe(1);   // the rule is printed once per card, not per row
    const t = parseV345Top20ViewModel(top({ sc: TOP_SC }), sha, now)!;
    expect(all(buildTop20FlexFromViewModel(t))).toContain("預估核對｜已登錄 40 筆，已核對 2 筆｜命中率 營收 L3 1/1（100%）");
    expect(top20ScoreLine({ rec: 3, n: 0, m: {} })).toBe("預估核對｜已登錄 3 筆，尚無到期可核對");
  });

  it("v3.5.4: a scored price row or a price hit rate (an old seal) makes the sc invalid: it is dropped, the card keeps its block and prints no price figure", () => {
    const cur = parseV345CompanyViewModel(shard({ ...clone(ladders), sc: PX_SC }), sha, now)!;
    expect(cur.cards.MU!.estimate_ladders!.sc).toBeUndefined();
    expect(all(buildCompanyCardFromViewModel(cur, "MU"))).not.toMatch(/上期預估|熊|牛|股價 P\/S/);
    expect(parseV345Top20ViewModel(top({ sc: { rec: 1, n: 1, m: { "px:QUOTED": [0, 1] } } }), sha, now)!.sc).toBeUndefined();
  });

  it("drops an invalid sc on its own and keeps the estimate block and the Top20", () => {
    for (const bad of [{ ...SC, p: [["rev", 9, "L3", 1, 1, 1]] }, { ...SC, hr: { "rev:L9": [1, 1] } }, { ...SC, p: [] }, "x"]) {
      const cur = parseV345CompanyViewModel(shard({ ...clone(ladders), sc: bad }), sha, now)!;
      expect(cur.cards.MU!.estimate_ladders, JSON.stringify(bad)).toBeDefined();
      expect(cur.cards.MU!.estimate_ladders!.sc).toBeUndefined();
    }
    for (const bad of [{ rec: 1, n: 2, m: {} }, { rec: 1, n: 0, m: { "x:y": [0, 0] } }, 5]) {
      const t = parseV345Top20ViewModel(top({ sc: bad }), sha, now)!;
      expect(t).not.toBeNull();
      expect(t.sc).toBeUndefined();
    }
  });

  it("v3.4.9-r1 Worker parses AND renders a body with sc; the new builders render a body without sc exactly as the live ones", () => {
    // alternate rises and falls so the colour comparison below covers both signs
    const MIXED = Array.from({ length: 20 }, (_, i) => ({ ...row(i + 1), revenue_yoy: i % 2 ? -0.05 : 0.1 }));
    const body = top({ sc: TOP_SC, rows: MIXED }), sh = shard({ ...clone(ladders), sc: SC });
    const refTop = parseTop20Ref(clone(body), sha, now), refShard = parseCompanyRef(clone(sh), sha, now);
    expect(refTop).not.toBeNull(); expect(refShard).not.toBeNull();
    assertLineMessages(buildTop20Ref(refTop) as never);
    assertLineMessages(buildCompanyRef(refShard, "MU") as never);
    assertLineMessages(buildTop20FlexFromViewModel(parseV345Top20ViewModel(clone(body), sha, now)!) as never);
    assertLineMessages(buildCompanyCardFromViewModel(parseV345CompanyViewModel(clone(sh), sha, now)!, "MU")! as never);
    const plainTop = top({ rows: MIXED }), plainShard = shard(clone(ladders));
    // v3.5.0b: the live ref (1419b45) predates the up/down tokens (B3) and the method-label / band-reason texts (B1). Structure, layout and every other
    // text must still match; only these known deltas are normalised.
    // The live ref colours only the changed pairs: a signed fall B42318 -> down (green), a signed rise ink -> up (red), a signed zero ink -> neutral grey.
    // Mapped by the text beside the colour, so any other colour change, ink included, still fails the exact comparison.
    // v3.5.1 (M3-M5) redesigned both cards on purpose, so the byte comparison ends here: every TEXT of the live render must still be on the new card,
    // except the old one-line summary rows and their sub-title, which the two-line rows replace.
    const strings = (v: unknown): string[] => !v || typeof v !== "object" ? [] : Array.isArray(v) ? v.flatMap(strings)
      : [...(typeof (v as { text?: unknown }).text === "string" ? [(v as { text: string }).text] : []), ...Object.values(v).flatMap(strings)];
    // v3.5.2 T3: the live ref shows NO_QUOTE as the generic 資料暫不可用; the new text says 無報價
    const tone = (s: string) => s.replace("不提供目標價或預測", "不提供價格預測").replace("非實績，不提供目標價", "非實績，不提供價格預測").replace("歷史年增 歷史營收年增外推模型", "歷史年增").replace("±未定（資料暫不可用）", "±未定（訂單回測歷史不足）")
      .replace("價格 資料暫不可用", "價格 無報價").replace("SEC-only 資料暫不可用", "只用 SEC 財報（不含股價）").replace("市值：資料暫不可用", "市值：無報價").replace("報酬：資料暫不可用", "報酬：無報價").replace(/^資料暫不可用(?=$|（無已核准來源）)/, "無報價");
    // v3.5.4 withdrew, on purpose, the score text (「SEC 成長分」 and its value, which the fixture sets to 50) and the 12M model price return lines
    const REPLACED = /^\d+\. [A-Z0-9.-]+｜|^榜單一覽$|^排名｜SEC 成長分｜年度營收 YoY$|^SEC 成長分$|^50\.00$|^股價成長預估$|^.*（熊\/基\/牛）$|^6M .*｜僅百分比$|^as of .*｜覆蓋 \d+\/\d+$/;
    const lost = (now: string[], ref: string[]) => ref.map(tone).filter(t => !now.map(tone).includes(t) && !REPLACED.test(t));
    expect(lost(strings(buildTop20FlexFromViewModel(parseV345Top20ViewModel(clone(plainTop), sha, now)!)), strings(buildTop20Ref(parseTop20Ref(clone(plainTop), sha, now))))).toEqual([]);
    expect(lost(strings(buildCompanyCardFromViewModel(parseV345CompanyViewModel(clone(plainShard), sha, now)!, "MU")), strings(buildCompanyRef(parseCompanyRef(clone(plainShard), sha, now), "MU")))).toEqual([]);
    // the live Worker renders a body with sc exactly as one without it
    expect(all(buildCompanyRef(refShard, "MU"))).toBe(all(buildCompanyRef(parseCompanyRef(clone(plainShard), sha, now), "MU")));
    expect(all(buildTop20Ref(refTop))).toBe(all(buildTop20Ref(parseTop20Ref(clone(plainTop), sha, now))));
  });
});
