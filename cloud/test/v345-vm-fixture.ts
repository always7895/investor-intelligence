// Shared by the v3.4.5 capacity test and the v3.4.7 stale-banner test: sealed snapshot with pre-joined Top20 and company view models.
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { vi } from "vitest";
import { parseQuery } from "../src/core";
import { assertLineMessages } from "../src/line-messages";
import { asKv, MemoryKv } from "./fake-kv";
import { sealUnboundReport } from "./sealed-report-migration";
import { sealLazyObjects } from "./helpers/v342-world-helper";
import { SNAPSHOT_SEAL_KEY } from "../src/v213/snapshot-seal";
import { MACRO_PRODUCT_KEY } from "../src/v213/macro-industry-product";
import { v342SecLineAnswer } from "../src/v213/v342-sec-growth";
import { sha256Hex, VM_COMPANY_DEEP_KEY, VM_COMPANY_SCHEMA, VM_COMPANY_SHARD_KEYS, VM_TOP20_KEY, VM_TOP20_SCHEMA } from "../src/v213/v345-view-models";

type Doc = Record<string, any>;
const secReport = JSON.parse(readFileSync(resolve(__dirname, "../../tests/golive/fixtures/kv-prior/k013.bin"), "utf-8")) as Doc, RUN = "20261127T010000Z-abcdef123456";
export const GENERATED = "2026-11-27T01:00:00Z", NOW = Date.parse("2026-11-27T01:05:00Z");
const freshReport = (): Doc => Object.assign(JSON.parse(JSON.stringify(secReport)), { generated_at: GENERATED, coverage: { ...secReport.coverage, sec_identity_retrieved_at: "2026-11-27T00:55:00Z", sec_annual_retrieved_at: "2026-11-27T00:55:00Z" } });
export interface VmExtra { mx?: Record<string, Doc>; rowMx?: Record<string, Doc>; split?: boolean; est?: Record<string, unknown>; top20?: Record<string, unknown> }
function buildVmBodies(report: Doc, reportSha: string, quotes: Record<string, Doc> = {}, rot?: unknown, lk?: unknown, deep: Record<string, Doc> = {}, bd: Record<string, string[]> = {}, extra: VmExtra = {}) {
  const covKeys = ["frozen_industry_layer_count", "screened_symbol_count", "sec_listing_identity_count", "annual_two_period_sec_bound_count", "latest_annual_filed_at", "latest_annual_period_end", "sec_identity_retrieved_at", "sec_annual_retrieved_at"];
  const common = (t: string) => ({ price_state: "NO_QUOTE", has_option_card: t === "AAOI", option_shard: t === "AAOI" ? "v213:options:v2" : null, name_zh: t === "AAOI" ? ["應用光電", "ZHWIKI"] : null, ...(quotes[t] ?? {}) });
  const top20 = {
    schema: VM_TOP20_SCHEMA, generated_at: report.generated_at, report_sha256: reportSha, price_state: "NO_QUOTE", coverage: Object.fromEntries(covKeys.map(k => [k, report.coverage[k]])),
    rows: report.ranks.map((row: Doc) => ({ rank: row.rank, ticker: row.ticker, score: row.score, original_layer: row.original_layer, revenue_yoy: row.revenue_yoy, net_income_margin: row.net_income_margin, annual_revenue_usd: row.annual_revenue_usd, prior_annual_revenue_usd: row.prior_annual_revenue_usd, filed: row.filed, period_end: row.period_end, ...common(row.ticker), ...(bd[row.ticker] ? { bd: bd[row.ticker] } : {}), ...(extra.rowMx?.[row.ticker] ? { mx: extra.rowMx[row.ticker] } : {}), ...(extra.est?.[row.ticker] ? { est: extra.est[row.ticker] } : {}) })),
    ...(rot ? { rot } : {}), ...(extra.top20 ?? {}),
  };
  const rankMap = new Map<string, Doc>(report.ranks.map((r: Doc) => [r.ticker, r]));
  const cards = Object.fromEntries(report.universe.map((row: Doc) => {
    const rk = rankMap.get(row.ticker);
    return [row.ticker, { ticker: row.ticker, state: row.state, ...common(row.ticker), rank: rk?.rank ?? null, score: rk?.score ?? null, original_layer: rk?.original_layer ?? null, annual_revenue_usd: rk?.annual_revenue_usd ?? null, prior_annual_revenue_usd: rk?.prior_annual_revenue_usd ?? null, ...(deep[row.ticker] && !extra.split ? { dc: deep[row.ticker] } : {}), ...(extra.mx?.[row.ticker] ? { mx: extra.mx[row.ticker] } : {}), ...(row.exchange ? { exchange: row.exchange } : {}), ...(row.state === "SEC_10K_TWO_YEAR_BOUND" ? { revenue_yoy: row.revenue_yoy, net_income_margin: row.net_income_margin, filed: row.filed, period_end: row.period_end } : {}) }];
  }));
  const company = { schema: VM_COMPANY_SCHEMA, generated_at: report.generated_at, report_sha256: reportSha, price_state: "NO_QUOTE", sec_annual_retrieved_at: report.coverage.sec_annual_retrieved_at, shard_index: 0, shard_count: 1, cards, ...(lk ? { lk } : {}) };
  return { top20: JSON.stringify(top20), company: JSON.stringify(company), deepBody: extra.split ? JSON.stringify({ schema: "V351_COMPANY_DEEP_VIEW_MODEL_V1", as_of: report.generated_at.slice(0, 10), cards: deep }) : undefined };
}
export async function sealedEnvWithViewModels(opts: { tamperSha?: boolean; omitVm?: boolean; quotes?: Record<string, Doc>; rot?: unknown; lk?: unknown; deep?: Record<string, Doc>; bd?: Record<string, string[]>; macro?: unknown; real?: { report: string; top20: string; company: string; deepBody?: string }; extra?: VmExtra; deepBody?: string; companyShards?: string[] } = {}) {
  const kv = new MemoryKv(), reportObj = opts.real ? JSON.parse(opts.real.report) as Doc : freshReport(), reportText = opts.real ? opts.real.report : JSON.stringify(reportObj);
  kv.values.set("v213:top20-report:latest", reportText); kv.values.set("last_successful_pipeline_timestamp", reportObj.generated_at); await sealUnboundReport(kv, RUN);
  if (!opts.omitVm) {
    const reportSha = opts.tamperSha ? "0".repeat(64) : await sha256Hex(reportText);
    const { top20, company, deepBody } = (opts.real ?? buildVmBodies(reportObj, reportSha, opts.quotes, opts.rot, opts.lk, opts.deep, opts.bd, opts.extra)) as { top20: string; company: string; deepBody?: string };
    const deepRaw = opts.deepBody ?? deepBody, lazy: Record<string, string> = { [VM_TOP20_KEY]: top20 };
    (opts.companyShards ?? [company]).forEach((b, i) => { lazy[VM_COMPANY_SHARD_KEYS[i]!] = b; }); if (deepRaw) lazy[VM_COMPANY_DEEP_KEY] = deepRaw;
    if (opts.macro) { const sealKey = `snapshot:${RUN}:${SNAPSHOT_SEAL_KEY}`, seal = JSON.parse(kv.values.get(sealKey)!), raw = JSON.stringify(opts.macro); seal.objects[MACRO_PRODUCT_KEY] = { sha256: await sha256Hex(raw), utf8_bytes: new TextEncoder().encode(raw).byteLength }; kv.values.set(sealKey, JSON.stringify(seal)); kv.values.set(`snapshot:${RUN}:${MACRO_PRODUCT_KEY}`, raw); }
    await sealLazyObjects(kv, RUN, lazy);
  }
  return { PUBLIC_CACHE: asKv(kv), V213_LINE_PRESENTATION: "flex" } as any;
}
export async function askSec(env: unknown, query: string, at = Date.parse(GENERATED) + 3600_000): Promise<string | null> {
  vi.useFakeTimers({ toFake: ["Date"] }); vi.setSystemTime(at);
  const out = await v342SecLineAnswer(env as never, parseQuery(query));
  if (Array.isArray(out) && out.every(m => (m as { type: string }).type === "flex")) assertLineMessages(out as never);
  return out === null ? null : typeof out === "string" ? out : JSON.stringify(out);
}
const shaHex = sha256Hex;
