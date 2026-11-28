// T02 (v3.4.5) Platform Capacity: widened SNAPSHOT_LAZY_KEY_RE / MAX_LAZY_KEYS (128) and
// seal-time pre-joined Top20 + company card view models (zero Worker joins). Offline only.
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { asKv, MemoryKv } from "./fake-kv";
import { sealUnboundReport } from "./sealed-report-migration";
import { SNAPSHOT_LAZY_KEY_RE, SNAPSHOT_SEAL_KEY } from "../src/v213/snapshot-seal";
import { pinPublicSnapshot } from "../src/v213/public-snapshot";
import { assertLineMessages } from "../src/line-messages";
import { parseQuery } from "../src/core";
import { v342SecLineAnswer } from "../src/v213/v342-sec-growth";
import {
  buildCompanyCardFromViewModel, buildTop20FlexFromViewModel,
  loadSealedCompanyViewModelFor, loadSealedTop20ViewModel,
  parseV345CompanyViewModel, parseV345Top20ViewModel,
  sha256Hex, VM_COMPANY_KEY, VM_COMPANY_SCHEMA, VM_TOP20_KEY, VM_TOP20_SCHEMA,
} from "../src/v213/v345-view-models";

type Doc = Record<string, any>;
const secReport = JSON.parse(readFileSync(resolve(__dirname, "../../tests/golive/fixtures/kv-prior/k013.bin"), "utf-8")) as Doc;
const GENERATED = "2026-11-27T01:00:00Z";
const NOW = Date.parse("2026-11-27T01:05:00Z");
const RUN = "20261127T010000Z-abcdef123456";

function freshReport(): Doc {
  const r = JSON.parse(JSON.stringify(secReport)) as Doc;
  r.generated_at = GENERATED;
  r.coverage.sec_identity_retrieved_at = "2026-11-27T00:55:00Z";
  r.coverage.sec_annual_retrieved_at = "2026-11-27T00:55:00Z";
  return r;
}

function buildVmBodies(report: Doc, reportSha: string) {
  const top20 = {
    schema: VM_TOP20_SCHEMA,
    generated_at: report.generated_at,
    report_sha256: reportSha,
    price_state: "NO_QUOTE",
    coverage: {
      frozen_industry_layer_count: report.coverage.frozen_industry_layer_count,
      screened_symbol_count: report.coverage.screened_symbol_count,
      sec_listing_identity_count: report.coverage.sec_listing_identity_count,
      annual_two_period_sec_bound_count: report.coverage.annual_two_period_sec_bound_count,
      latest_annual_filed_at: report.coverage.latest_annual_filed_at,
      latest_annual_period_end: report.coverage.latest_annual_period_end,
      sec_identity_retrieved_at: report.coverage.sec_identity_retrieved_at,
      sec_annual_retrieved_at: report.coverage.sec_annual_retrieved_at,
    },
    rows: report.ranks.map((row: Doc) => ({
      rank: row.rank,
      ticker: row.ticker,
      score: row.score,
      original_layer: row.original_layer,
      revenue_yoy: row.revenue_yoy,
      net_income_margin: row.net_income_margin,
      annual_revenue_usd: row.annual_revenue_usd,
      prior_annual_revenue_usd: row.prior_annual_revenue_usd,
      filed: row.filed,
      period_end: row.period_end,
      price_state: "NO_QUOTE",
      has_option_card: row.ticker === "AAOI",
      option_shard: row.ticker === "AAOI" ? "v213:options:v2" : null,
      name_zh: row.ticker === "AAOI" ? ["應用光電", "ZHWIKI"] : null,
    })),
  };
  const rankMap = new Map<string, Doc>(report.ranks.map((r: Doc) => [r.ticker, r]));
  const cards: Record<string, any> = {};
  for (const row of report.universe) {
    const rk = rankMap.get(row.ticker);
    cards[row.ticker] = {
      ticker: row.ticker,
      state: row.state,
      price_state: "NO_QUOTE",
      has_option_card: row.ticker === "AAOI",
      option_shard: row.ticker === "AAOI" ? "v213:options:v2" : null,
      name_zh: row.ticker === "AAOI" ? ["應用光電", "ZHWIKI"] : null,
      rank: rk ? rk.rank : null,
      score: rk ? rk.score : null,
      original_layer: rk ? rk.original_layer : null,
      annual_revenue_usd: rk ? rk.annual_revenue_usd : null,
      prior_annual_revenue_usd: rk ? rk.prior_annual_revenue_usd : null,
      ...(row.exchange ? { exchange: row.exchange } : {}),
      ...(row.state === "SEC_10K_TWO_YEAR_BOUND"
        ? { revenue_yoy: row.revenue_yoy, net_income_margin: row.net_income_margin, filed: row.filed, period_end: row.period_end }
        : {}),
    };
  }
  const company = {
    schema: VM_COMPANY_SCHEMA,
    generated_at: report.generated_at,
    report_sha256: reportSha,
    price_state: "NO_QUOTE",
    sec_annual_retrieved_at: report.coverage.sec_annual_retrieved_at,
    shard_index: 0,
    shard_count: 1,
    cards,
  };
  return { top20: JSON.stringify(top20), company: JSON.stringify(company) };
}

async function sealedEnvWithViewModels(opts: { tamperSha?: boolean; omitVm?: boolean } = {}) {
  const kv = new MemoryKv();
  const reportObj = freshReport();
  const reportText = JSON.stringify(reportObj);
  kv.values.set("v213:top20-report:latest", reportText);
  kv.values.set("last_successful_pipeline_timestamp", GENERATED);
  await sealUnboundReport(kv, RUN);

  if (!opts.omitVm) {
    const reportSha = opts.tamperSha ? "0".repeat(64) : await sha256Hex(reportText);
    const { top20, company } = buildVmBodies(reportObj, reportSha);
    const sealKey = `snapshot:${RUN}:${SNAPSHOT_SEAL_KEY}`;
    const seal = JSON.parse(kv.values.get(sealKey)!);
    for (const [logical, body] of [[VM_TOP20_KEY, top20], [VM_COMPANY_KEY, company]] as const) {
      const digest = await sha256Hex(body);
      seal.objects[logical] = { sha256: digest, utf8_bytes: new TextEncoder().encode(body).byteLength };
      kv.values.set(`blob:v1:${digest}`, body);
    }
    const sealText = JSON.stringify(seal);
    kv.values.set(sealKey, sealText);
    const pointer = JSON.parse(kv.values.get("snapshot:current")!);
    pointer.seal_sha256 = await sha256Hex(sealText);
    kv.values.set("snapshot:current", JSON.stringify(pointer));
  }
  return { PUBLIC_CACHE: asKv(kv), V213_LINE_PRESENTATION: "flex" } as any;
}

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
