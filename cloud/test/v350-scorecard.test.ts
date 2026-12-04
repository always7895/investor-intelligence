// v3.5.0 (T16): estimate scorecard `sc` validation, rendering, and contract against live v3.4.9-r1 Worker (1419b45).
import { existsSync, readFileSync, rmSync } from "node:fs";
import { resolve } from "node:path";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { assertLineMessages } from "../src/line-messages";
import { buildCompanyCardFromViewModel, buildTop20FlexFromViewModel, parseV345CompanyViewModel, parseV345Top20ViewModel } from "../src/v213/v345-view-models";
import { top20ScoreLine } from "../src/v213/v350-scorecard";
import { GENERATED } from "./v345-vm-fixture";
import { textsOf } from "./helpers/flex-assert";
import { clone, flat as all, gitArchiveInto, vmBase, vmEmptyCard, vmRow, vmShard } from "./helpers/v342-world-helper";

const LIVE_REF = "1419b45", REF_DIR = resolve(__dirname, ".ref-v349r1"), T0 = Date.parse(GENERATED), sha = "d".repeat(64);
const strings = (v: unknown) => textsOf(v, true), ladders = JSON.parse(readFileSync(resolve(__dirname, "fixtures/v346-estimate-ladders.json"), "utf-8")).MU;
const SC = { p: [["rev", 6, "L3", 310, 322, 1]], hr: { "rev:L3": [1, 1] } }, TOP_SC = { rec: 40, n: 2, m: { "rev:L3": [1, 1] } }, PX_SC = { p: [["px", 6, "QUOTED", 3, 10, 0], ["rev", 6, "L3", 310, 322, 1]], hr: { "px:QUOTED": [0, 1], "rev:L3": [1, 1] } };
describe("v3.5.0 scorecard", () => {
  let parseTop20Ref: any, parseCompanyRef: any, buildTop20Ref: any, buildCompanyRef: any;
  beforeAll(async () => { gitArchiveInto(LIVE_REF, REF_DIR); expect(existsSync(resolve(REF_DIR, "cloud/src/v213/v345-view-models.ts"))).toBe(true); ({ parseV345Top20ViewModel: parseTop20Ref, parseV345CompanyViewModel: parseCompanyRef, buildTop20FlexFromViewModel: buildTop20Ref, buildCompanyCardFromViewModel: buildCompanyRef } = await import(/* @vite-ignore */ resolve(REF_DIR, "cloud/src/v213/v345-view-models.ts"))); });
  afterAll(() => rmSync(REF_DIR, { recursive: true, force: true }));
  const top = (extra: object) => vmBase(GENERATED, sha, { rows: Array.from({ length: 20 }, (_, i) => vmRow(i + 1)), ...extra }), shard = (block: unknown) => vmShard({ MU: vmEmptyCard("MU", { estimate_ladders: block }) }, GENERATED, sha), now = T0 + 60_000;
  it("renders 上期預估 vs 實際, the method hit rate and the Top20 summary line", () => {
    const cur = parseV345CompanyViewModel(shard({ ...clone(ladders), sc: SC }), sha, now)!, text = all(buildCompanyCardFromViewModel(cur, "MU"));
    expect(cur.cards.MU!.estimate_ladders!.sc).toBeDefined(); expect(text).toContain("預估 USD 310"); expect(text).toContain("命中率 營收 L3 1/1（100%）"); expect(text).not.toMatch(/熊|牛|股價 P|上期預估 vs 實際（股價/);
    expect(text.split("營收命中=實際落在回測帶內").length - 1).toBe(1); expect(all(buildTop20FlexFromViewModel(parseV345Top20ViewModel(top({ sc: TOP_SC }), sha, now)!))).toContain("預估核對｜已登錄 40 筆，已核對 2 筆｜命中率 營收 L3 1/1（100%）"); expect(top20ScoreLine({ rec: 3, n: 0, m: {} })).toBe("預估核對｜已登錄 3 筆，尚無到期可核對");
  });
  it("v3.5.4: a scored price row or a price hit rate (an old seal) makes the sc invalid: it is dropped, the card keeps its block and prints no price figure", () => {
    const cur = parseV345CompanyViewModel(shard({ ...clone(ladders), sc: PX_SC }), sha, now)!; expect(cur.cards.MU!.estimate_ladders!.sc).toBeUndefined();
    expect(all(buildCompanyCardFromViewModel(cur, "MU"))).not.toMatch(/上期預估|熊|牛|股價 P\/S/); expect(parseV345Top20ViewModel(top({ sc: { rec: 1, n: 1, m: { "px:QUOTED": [0, 1] } } }), sha, now)!.sc).toBeUndefined();
  });
  it("drops an invalid sc on its own and keeps the estimate block and the Top20", () => {
    for (const bad of [{ ...SC, p: [["rev", 9, "L3", 1, 1, 1]] }, { ...SC, hr: { "rev:L9": [1, 1] } }, { ...SC, p: [] }, "x"]) { const cur = parseV345CompanyViewModel(shard({ ...clone(ladders), sc: bad }), sha, now)!; expect(cur.cards.MU!.estimate_ladders, JSON.stringify(bad)).toBeDefined(); expect(cur.cards.MU!.estimate_ladders!.sc).toBeUndefined(); }
    for (const bad of [{ rec: 1, n: 2, m: {} }, { rec: 1, n: 0, m: { "x:y": [0, 0] } }, 5]) { const t = parseV345Top20ViewModel(top({ sc: bad }), sha, now)!; expect(t).not.toBeNull(); expect(t.sc).toBeUndefined(); }
  });
  it("v3.4.9-r1 Worker parses AND renders a body with sc; the new builders render a body without sc exactly as the live ones", () => {
    const MIXED = Array.from({ length: 20 }, (_, i) => vmRow(i + 1, { revenue_yoy: i % 2 ? -0.05 : 0.1 })), body = top({ sc: TOP_SC, rows: MIXED }), sh = shard({ ...clone(ladders), sc: SC });
    const refTop = parseTop20Ref(clone(body), sha, now), refShard = parseCompanyRef(clone(sh), sha, now); expect(refTop).not.toBeNull(); expect(refShard).not.toBeNull();
    assertLineMessages(buildTop20Ref(refTop) as never); assertLineMessages(buildCompanyRef(refShard, "MU") as never);
    assertLineMessages(buildTop20FlexFromViewModel(parseV345Top20ViewModel(clone(body), sha, now)!) as never); assertLineMessages(buildCompanyCardFromViewModel(parseV345CompanyViewModel(clone(sh), sha, now)!, "MU")! as never);
    const plainTop = top({ rows: MIXED }), plainShard = shard(clone(ladders)), REPLACED = /^\d+\. [A-Z0-9.-]+｜|^榜單一覽$|^排名｜SEC 成長分｜年度營收 YoY$|^SEC 成長分$|^50\.00$|^股價成長預估$|^.*（熊\/基\/牛）$|^6M .*｜僅百分比$|^as of .*｜覆蓋 \d+\/\d+$/;
    const tone = (s: string) => s.replace("不提供目標價或預測", "不提供價格預測").replace("非實績，不提供目標價", "非實績，不提供價格預測").replace("歷史年增 歷史營收年增外推模型", "歷史年增").replace("±未定（資料暫不可用）", "±未定（訂單回測歷史不足）").replace("價格 資料暫不可用", "價格 無報價").replace("SEC-only 資料暫不可用", "只用 SEC 財報（不含股價）").replace("市值：資料暫不可用", "市值：無報價").replace("報酬：資料暫不可用", "報酬：無報價").replace(/^資料暫不可用(?=$|（無已核准來源）)/, "無報價");
    const lost = (nowXs: string[], refXs: string[]) => refXs.map(tone).filter(t => !nowXs.map(tone).includes(t) && !REPLACED.test(t));
    expect(lost(strings(buildTop20FlexFromViewModel(parseV345Top20ViewModel(clone(plainTop), sha, now)!)), strings(buildTop20Ref(parseTop20Ref(clone(plainTop), sha, now))))).toEqual([]);
    expect(lost(strings(buildCompanyCardFromViewModel(parseV345CompanyViewModel(clone(plainShard), sha, now)!, "MU")), strings(buildCompanyRef(parseCompanyRef(clone(plainShard), sha, now), "MU")))).toEqual([]);
    expect(all(buildCompanyRef(refShard, "MU"))).toBe(all(buildCompanyRef(parseCompanyRef(clone(plainShard), sha, now), "MU"))); expect(all(buildTop20Ref(refTop))).toBe(all(buildTop20Ref(parseTop20Ref(clone(plainTop), sha, now))));
  });
});
