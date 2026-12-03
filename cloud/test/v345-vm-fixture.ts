// Shared by the v3.4.5 capacity test and the v3.4.7 stale-banner test: a sealed snapshot with pre-joined Top20 and company view models.
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { asKv, MemoryKv } from "./fake-kv";
import { sealUnboundReport } from "./sealed-report-migration";
import { SNAPSHOT_SEAL_KEY } from "../src/v213/snapshot-seal";
import { MACRO_PRODUCT_KEY } from "../src/v213/macro-industry-product";
import { sha256Hex, VM_COMPANY_DEEP_KEY, VM_COMPANY_SCHEMA, VM_COMPANY_SHARD_KEYS, VM_TOP20_KEY, VM_TOP20_SCHEMA } from "../src/v213/v345-view-models";

type Doc = Record<string, any>;
const secReport = JSON.parse(readFileSync(resolve(__dirname, "../../tests/golive/fixtures/kv-prior/k013.bin"), "utf-8")) as Doc;
export const GENERATED = "2026-11-27T01:00:00Z";
export const NOW = Date.parse("2026-11-27T01:05:00Z");
const RUN = "20261127T010000Z-abcdef123456";

function freshReport(): Doc {
  const r = JSON.parse(JSON.stringify(secReport)) as Doc;
  r.generated_at = GENERATED;
  r.coverage.sec_identity_retrieved_at = "2026-11-27T00:55:00Z";
  r.coverage.sec_annual_retrieved_at = "2026-11-27T00:55:00Z";
  return r;
}

/** v3.5.1: `mx` = per-ticker card metrics; `split` seals the deep blocks as the company-deep blob instead of inline `dc` (the body is returned as `deepBody`). */
export interface VmExtra { mx?: Record<string, Doc>; rowMx?: Record<string, Doc>; split?: boolean; est?: Record<string, unknown>; top20?: Record<string, unknown> }
function buildVmBodies(report: Doc, reportSha: string, quotes: Record<string, Doc> = {}, rot?: unknown, lk?: unknown, deep: Record<string, Doc> = {}, bd: Record<string, string[]> = {}, extra: VmExtra = {}) {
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
      ...(quotes[row.ticker] ?? {}),
      ...(bd[row.ticker] ? { bd: bd[row.ticker] } : {}),
      ...(extra.rowMx?.[row.ticker] ? { mx: extra.rowMx[row.ticker] } : {}),
      ...(extra.est?.[row.ticker] ? { est: extra.est[row.ticker] } : {}),
    })),
    ...(rot ? { rot } : {}),
    ...(extra.top20 ?? {}),   // additive top-level blocks of the Top20 view model (r5, ...)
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
      ...(quotes[row.ticker] ?? {}),
      ...(deep[row.ticker] && !extra.split ? { dc: deep[row.ticker] } : {}),
      ...(extra.mx?.[row.ticker] ? { mx: extra.mx[row.ticker] } : {}),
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
    ...(lk ? { lk } : {}),
  };
  return { top20: JSON.stringify(top20), company: JSON.stringify(company), deepBody: extra.split ? JSON.stringify({ schema: "V351_COMPANY_DEEP_VIEW_MODEL_V1", as_of: report.generated_at.slice(0, 10), cards: deep }) : undefined };
}

export async function sealedEnvWithViewModels(opts: { tamperSha?: boolean; omitVm?: boolean; quotes?: Record<string, Doc>; rot?: unknown; lk?: unknown; deep?: Record<string, Doc>; bd?: Record<string, string[]>; macro?: unknown; real?: { report: string; top20: string; company: string; deepBody?: string }; extra?: VmExtra; deepBody?: string; companyShards?: string[] } = {}) {
  const kv = new MemoryKv();
  const reportObj = opts.real ? JSON.parse(opts.real.report) as Doc : freshReport();
  const reportText = opts.real ? opts.real.report : JSON.stringify(reportObj);
  kv.values.set("v213:top20-report:latest", reportText);
  kv.values.set("last_successful_pipeline_timestamp", reportObj.generated_at);
  await sealUnboundReport(kv, RUN);

  if (!opts.omitVm) {
    const reportSha = opts.tamperSha ? "0".repeat(64) : await sha256Hex(reportText);
    const { top20, company, deepBody } = (opts.real ?? buildVmBodies(reportObj, reportSha, opts.quotes, opts.rot, opts.lk, opts.deep, opts.bd, opts.extra)) as { top20: string; company: string; deepBody?: string };
    const deepRaw = opts.deepBody ?? deepBody;
    const sealKey = `snapshot:${RUN}:${SNAPSHOT_SEAL_KEY}`;
    const seal = JSON.parse(kv.values.get(sealKey)!);
    for (const [logical, body] of [[VM_TOP20_KEY, top20], ...(opts.companyShards ?? [company]).map((body, i) => [VM_COMPANY_SHARD_KEYS[i]!, body] as const), ...(deepRaw ? [[VM_COMPANY_DEEP_KEY, deepRaw] as const] : [])] as const) {
      const digest = await sha256Hex(body);
      seal.objects[logical] = { sha256: digest, utf8_bytes: new TextEncoder().encode(body).byteLength };
      kv.values.set(`blob:v1:${digest}`, body);
    }
    if (opts.macro) {   // the macro overview rides in the same seal (eager object, as in macro-freshness-fixture)
      const raw = JSON.stringify(opts.macro);
      seal.objects[MACRO_PRODUCT_KEY] = { sha256: await sha256Hex(raw), utf8_bytes: new TextEncoder().encode(raw).byteLength };
      kv.values.set(`snapshot:${RUN}:${MACRO_PRODUCT_KEY}`, raw);
    }
    const sealText = JSON.stringify(seal);
    kv.values.set(sealKey, sealText);
    const pointer = JSON.parse(kv.values.get("snapshot:current")!);
    pointer.seal_sha256 = await sha256Hex(sealText);
    kv.values.set("snapshot:current", JSON.stringify(pointer));
  }
  return { PUBLIC_CACHE: asKv(kv), V213_LINE_PRESENTATION: "flex" } as any;
}
