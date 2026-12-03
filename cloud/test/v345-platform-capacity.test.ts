// T02 (v3.4.5) Platform Capacity: widened SNAPSHOT_LAZY_KEY_RE / MAX_LAZY_KEYS (128) and
// seal-time pre-joined Top20 + company card view models (zero Worker joins). Offline only.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { NOW, sealedEnvWithViewModels } from "./v345-vm-fixture";
import { SNAPSHOT_LAZY_KEY_RE } from "../src/v213/snapshot-seal";
import { pinPublicSnapshot } from "../src/v213/public-snapshot";
import { assertLineMessages } from "../src/line-messages";
import { parseQuery } from "../src/core";
import { v342SecLineAnswer } from "../src/v213/v342-sec-growth";
import {
  buildCompanyCardFromViewModel, buildTop20FlexFromViewModel,
  loadSealedCompanyViewModelFor, loadSealedTop20ViewModel,
  parseV345CompanyViewModel, parseV345Top20ViewModel,
  VM_COMPANY_SCHEMA, VM_TOP20_SCHEMA,
} from "../src/v213/v345-view-models";

beforeEach(() => { vi.useFakeTimers({ toFake: ["Date"] }); vi.setSystemTime(NOW); });
afterEach(() => { vi.useRealTimers(); });

describe("T02 widened SNAPSHOT_LAZY_KEY_RE and MAX_LAZY_KEYS", () => {
  it("admits view-model, 13F, scorecard, estimate and widened price/option keys while refusing unknown keys", () => {
    const admitted = [
      "v213:vm:top20:v1", "v213:vm:company:v1", "v213:vm:company:v1:s1", "v213:vm:company:v1:s4", "v213:vm:macro:v1",
      "v213:13f:salp:v1", "v213:13f:panel:v1", "v213:13f:summary:v1",
      "v213:scorecard:v1", "v213:estimates:v1", "v213:estimates:v1:s4",
      "v213:prices:v1:US:s1", "v213:prices:v1:TAIWAN:s2", "v213:prices:v1:CANADA", "v213:prices:v1:BENCHMARKS", "v213:prices:v1:FX",
      "v213:options:v2:s3", "v213:options:v2:s4",
    ];
    for (const k of admitted) expect(SNAPSHOT_LAZY_KEY_RE.test(k), k).toBe(true);

    const refused = [
      "v213:vm:company:v1:s5", "v213:13f:other:v1", "v213:scorecard:v2",
      "v213:estimates:v1:s5", "v213:prices:v1:US:s3", "v213:prices:v1:PLUTO", "v213:options:v2:s5",
    ];
    for (const k of refused) expect(SNAPSHOT_LAZY_KEY_RE.test(k), k).toBe(false);
  });
});

describe("T02 seal-time pre-joined view models in Worker", () => {
  it("loads and renders Top20 and company cards directly from sealed view models with pre-joined zh name", async () => {
    const env = await sealedEnvWithViewModels();
    const view = await pinPublicSnapshot(env);
    const top20Vm = await loadSealedTop20ViewModel(view, NOW);
    expect(top20Vm).not.toBeNull();
    expect(top20Vm!.rows).toHaveLength(20);
    const flexTop = buildTop20FlexFromViewModel(top20Vm!);
    assertLineMessages(flexTop);
    expect(flexTop).toHaveLength(5);
    expect(JSON.stringify(flexTop)).toContain("應用光電");

    const compHit = await loadSealedCompanyViewModelFor(view, "AAOI", NOW);
    expect(compHit).not.toBeNull();
    expect(compHit!.card.has_option_card).toBe(true);
    expect(compHit!.card.option_shard).toBe("v213:options:v2");
    const flexComp = buildCompanyCardFromViewModel(compHit!.shard, "AAOI");
    expect(flexComp).not.toBeNull();
    assertLineMessages(flexComp!);
    expect(JSON.stringify(flexComp)).toContain("AAOI 應用光電");

    // End-to-end through v342SecLineAnswer uses view models seamlessly
    const topAnswer = (await v342SecLineAnswer(env, parseQuery("Top20"))) as any[];
    expect(Array.isArray(topAnswer)).toBe(true);
    expect(topAnswer[0].type).toBe("flex");
    expect(JSON.stringify(topAnswer)).toContain("應用光電");

    const compAnswer = (await v342SecLineAnswer(env, parseQuery("Top20 公司 AAOI"))) as any[];
    expect(Array.isArray(compAnswer)).toBe(true);
    expect(compAnswer[0].type).toBe("flex");
    expect(JSON.stringify(compAnswer)).toContain("AAOI 應用光電");
  });

  it("fails closed on digest mismatch or stale view model and falls back cleanly to live report", async () => {
    const badEnv = await sealedEnvWithViewModels({ tamperSha: true });
    const view = await pinPublicSnapshot(badEnv);
    expect(await loadSealedTop20ViewModel(view, NOW)).toBeNull();
    expect(await loadSealedCompanyViewModelFor(view, "AAOI", NOW)).toBeNull();

    // Still answers via fallback to v213:top20-report:latest without the tampered VM's zh name
    const topFallback = (await v342SecLineAnswer(badEnv, parseQuery("Top20"))) as any[];
    expect(Array.isArray(topFallback)).toBe(true);
    expect(topFallback[0].type).toBe("flex");
    expect(JSON.stringify(topFallback)).not.toContain("應用光電");

    // Direct parser rejects stale timestamps
    expect(parseV345Top20ViewModel({ schema: VM_TOP20_SCHEMA, generated_at: "2026-11-25T00:00:00Z" }, "a".repeat(64), NOW)).toBeNull();
    expect(parseV345CompanyViewModel({ schema: VM_COMPANY_SCHEMA, generated_at: "2026-11-25T00:00:00Z" }, "a".repeat(64), NOW)).toBeNull();
  });
});
