// v3.4.8 <-> v3.4.9 payload contract at render level (7d81084 = live v3.4.8 Worker).
import { existsSync, readFileSync, rmSync } from "node:fs";
import { resolve } from "node:path";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { assertLineMessages } from "../src/line-messages";
import { buildCompanyCardFromViewModel, buildTop20FlexFromViewModel, parseV345CompanyViewModel, parseV345Top20ViewModel } from "../src/v213/v345-view-models";
import { GENERATED } from "./v345-vm-fixture";
import { clone, gitArchiveInto, vmBase, vmEmptyCard, vmRow, vmShard } from "./helpers/v342-world-helper";

const V348_REF = "7d81084", REF_DIR = resolve(__dirname, ".ref-v348"), T0 = Date.parse(GENERATED), PATH = "1633978/000119312526442758/d163169dex991.htm";
export const DC_ALL = { ly: ["memory", "記憶體"], f13: ["2026-09-30", "ADD", 0.5, 4e8], ev: [["2026-11-02", "標題", PATH, 1]], ca: ["ALL_STOCK", "PENDING", null, "MRVL", PATH], ma: [["425", "2026-11-02", PATH]],
  on: [["2026-11-20", "The Company received a purchase order for $85 million.", 85e6, null, PATH]], op: { w: ["ok", "2026-11-30", 2, 0.5935, 0.392, "QUOTED_IV"], m: ["no", "期權鏈讀取失敗"] },
  atm: { sh: ["S-3", "2026-06-01", PATH, 5e8], p: ["2026-10-01", PATH, 1, 1.5e8], q: ["2026-11-05", null, 7e7, "tag", PATH], ab: ["ATM_OVERHANG", 15] } };
export const BD_ALL = ["13F", "ATM", "MA", "ORD"];

describe("v3.4.8 <-> v3.4.9 payload contract", () => {
  let parseTop20Ref: any, parseCompanyRef: any, buildTop20Ref: any, buildCompanyRef: any;
  beforeAll(async () => {
    gitArchiveInto(V348_REF, REF_DIR); expect(existsSync(resolve(REF_DIR, "cloud/src/v213/v345-view-models.ts"))).toBe(true);
    ({ parseV345Top20ViewModel: parseTop20Ref, parseV345CompanyViewModel: parseCompanyRef, buildTop20FlexFromViewModel: buildTop20Ref, buildCompanyCardFromViewModel: buildCompanyRef } = await import(/* @vite-ignore */ resolve(REF_DIR, "cloud/src/v213/v345-view-models.ts")));
  });
  afterAll(() => rmSync(REF_DIR, { recursive: true, force: true }));
  const sha = "d".repeat(64), now = T0 + 60_000;
  it("a v3.4.8 Worker drops the estimate block of a card with the new L4 label (the card still renders); a v3.4.9 Worker accepts the old L4 label", () => {
    const ladders = JSON.parse(readFileSync(resolve(__dirname, "fixtures/v346-estimate-ladders.json"), "utf-8")).MU;
    const shard = (label: string) => vmShard({ AAOI: vmEmptyCard("AAOI", { estimate_ladders: { ...clone(ladders), ord: { ...clone(ladders.ord), lv: 4, label } } }) }, GENERATED, sha);
    const refNew = parseCompanyRef(clone(shard("預收款/合約負債(不是訂單)")), sha, now) as { cards: { AAOI: { estimate_ladders?: unknown } } };
    expect(refNew.cards.AAOI.estimate_ladders).toBeUndefined(); assertLineMessages(buildCompanyRef(refNew, "AAOI") as never);
    for (const label of ["預收款/合約負債(不是訂單)", "合約負債下限(非完整訂單)"]) {
      const cur = parseV345CompanyViewModel(clone(shard(label)), sha, now)!; expect(cur.cards.AAOI!.estimate_ladders, label).toBeDefined(); assertLineMessages(buildCompanyCardFromViewModel(cur, "AAOI")! as never);
    }
  });
  it("each Worker parses AND renders the other's Top20 and company bodies", () => {
    for (const [rowExtra, cardExtra, label] of [[{}, {}, "v3.4.8 body"], [{ bd: BD_ALL }, { dc: DC_ALL }, "v3.4.9 body"], [{ bd: ["NOPE", 1], op: "x" }, { dc: { ly: [1], f13: ["bad"] } }, "v3.4.9 body with invalid keys"]] as const) {
      const body = vmBase(GENERATED, sha, { rows: Array.from({ length: 20 }, (_, i) => vmRow(i + 1, rowExtra)) }), shard = vmShard({ AAOI: vmEmptyCard("AAOI", cardExtra) }, GENERATED, sha);
      const refTop = parseTop20Ref(clone(body), sha, now), refShard = parseCompanyRef(clone(shard), sha, now), curTop = parseV345Top20ViewModel(clone(body), sha, now), curShard = parseV345CompanyViewModel(clone(shard), sha, now);
      expect(refTop, `ref reads Top20 ${label}`).not.toBeNull(); expect(refShard, `ref reads card ${label}`).not.toBeNull(); expect(curTop, `cur reads Top20 ${label}`).not.toBeNull(); expect(curShard, `cur reads card ${label}`).not.toBeNull();
      assertLineMessages(buildCompanyRef(refShard, "AAOI") as never); assertLineMessages(buildTop20Ref(refTop) as never); assertLineMessages(buildCompanyCardFromViewModel(curShard!, "AAOI")! as never); assertLineMessages(buildTop20FlexFromViewModel(curTop!) as never);
    }
  });
});
