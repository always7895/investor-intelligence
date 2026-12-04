// T02 (v3.4.5) Platform Capacity: widened SNAPSHOT_LAZY_KEY_RE / MAX_LAZY_KEYS (128) and seal-time pre-joined Top20 + company view models.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { NOW, sealedEnvWithViewModels } from "./v345-vm-fixture";
import { SNAPSHOT_LAZY_KEY_RE } from "../src/v213/snapshot-seal";
import { pinPublicSnapshot } from "../src/v213/public-snapshot";
import { assertLineMessages } from "../src/line-messages";
import { parseQuery } from "../src/core";
import { v342SecLineAnswer } from "../src/v213/v342-sec-growth";
import { buildCompanyCardFromViewModel, buildTop20FlexFromViewModel, loadSealedCompanyViewModelFor, loadSealedTop20ViewModel, parseV345CompanyViewModel, parseV345Top20ViewModel, VM_COMPANY_SCHEMA, VM_TOP20_SCHEMA } from "../src/v213/v345-view-models";

beforeEach(() => { vi.useFakeTimers({ toFake: ["Date"] }); vi.setSystemTime(NOW); });
afterEach(() => { vi.useRealTimers(); });

describe("T02 widened SNAPSHOT_LAZY_KEY_RE and MAX_LAZY_KEYS", () => {
  it("admits view-model, 13F, scorecard, estimate and widened price/option keys while refusing unknown keys", () => {
    for (const k of ["v213:vm:top20:v1", "v213:vm:company:v1", "v213:vm:company:v1:s1", "v213:vm:company:v1:s4", "v213:vm:macro:v1", "v213:13f:salp:v1", "v213:13f:panel:v1", "v213:13f:summary:v1", "v213:scorecard:v1", "v213:estimates:v1", "v213:estimates:v1:s4", "v213:prices:v1:US:s1", "v213:prices:v1:TAIWAN:s2", "v213:prices:v1:CANADA", "v213:prices:v1:BENCHMARKS", "v213:prices:v1:FX", "v213:options:v2:s3", "v213:options:v2:s4"]) expect(SNAPSHOT_LAZY_KEY_RE.test(k), k).toBe(true);
    for (const k of ["v213:vm:company:v1:s5", "v213:13f:other:v1", "v213:scorecard:v2", "v213:estimates:v1:s5", "v213:prices:v1:US:s3", "v213:prices:v1:PLUTO", "v213:options:v2:s5"]) expect(SNAPSHOT_LAZY_KEY_RE.test(k), k).toBe(false);
  });
});
describe("T02 seal-time pre-joined view models in Worker", () => {
  it("loads and renders Top20 and company cards directly from sealed view models with pre-joined zh name", async () => {
    const env = await sealedEnvWithViewModels(), view = await pinPublicSnapshot(env);
    const top20Vm = (await loadSealedTop20ViewModel(view, NOW))!, flexTop = buildTop20FlexFromViewModel(top20Vm);
    expect(top20Vm).not.toBeNull(); expect(top20Vm.rows).toHaveLength(20); assertLineMessages(flexTop); expect(flexTop).toHaveLength(5); expect(JSON.stringify(flexTop)).toContain("應用光電");
    const compHit = (await loadSealedCompanyViewModelFor(view, "AAOI", NOW))!, flexComp = buildCompanyCardFromViewModel(compHit.shard, "AAOI")!;
    expect(compHit).not.toBeNull(); expect(compHit.card.has_option_card).toBe(true); expect(compHit.card.option_shard).toBe("v213:options:v2");
    expect(flexComp).not.toBeNull(); assertLineMessages(flexComp); expect(JSON.stringify(flexComp)).toContain("AAOI 應用光電");
    for (const [q, needle] of [["Top20", "應用光電"], ["Top20 公司 AAOI", "AAOI 應用光電"]] as const) {
      const ans = (await v342SecLineAnswer(env, parseQuery(q))) as any[]; expect(Array.isArray(ans) && ans[0].type === "flex", q).toBe(true); expect(JSON.stringify(ans)).toContain(needle);
    }
  });
  it("fails closed on digest mismatch or stale view model and falls back cleanly to live report", async () => {
    const badEnv = await sealedEnvWithViewModels({ tamperSha: true }), view = await pinPublicSnapshot(badEnv);
    expect(await loadSealedTop20ViewModel(view, NOW)).toBeNull(); expect(await loadSealedCompanyViewModelFor(view, "AAOI", NOW)).toBeNull();
    const topFallback = (await v342SecLineAnswer(badEnv, parseQuery("Top20"))) as any[];
    expect(Array.isArray(topFallback) && topFallback[0].type === "flex").toBe(true); expect(JSON.stringify(topFallback)).not.toContain("應用光電");
    expect(parseV345Top20ViewModel({ schema: VM_TOP20_SCHEMA, generated_at: "2026-11-25T00:00:00Z" }, "a".repeat(64), NOW)).toBeNull();
    expect(parseV345CompanyViewModel({ schema: VM_COMPANY_SCHEMA, generated_at: "2026-11-25T00:00:00Z" }, "a".repeat(64), NOW)).toBeNull();
  });
});
