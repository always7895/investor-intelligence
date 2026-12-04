import { execFileSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { vi } from "vitest";
import { asKv, MemoryKv } from "../fake-kv";
import { sealUnboundReport } from "../sealed-report-migration";
import { SNAPSHOT_SEAL_KEY } from "../../src/v213/snapshot-seal";

export type Doc = Record<string, any>;
export const CATALOG_PATH = resolve(__dirname, "../../../config/public-options-provider-candidates.json");
const readJson = (rel: string) => JSON.parse(readFileSync(resolve(__dirname, rel), "utf-8")) as Doc;
export const historicalCatalog = readJson("../fixtures/options-provider-catalog-pre-v30.json");
export const optFixture = readJson("../fixtures/v13-nordic-options.json");
export const secReportFixture = readJson("../../../tests/golive/fixtures/kv-prior/k013.bin");
export const macroFixtureRaw = readFileSync(resolve(__dirname, "../fixtures/v344-macro-body.json"), "utf-8");
export const GENERATED = "2026-10-19T08:00:00Z", V342_NOW = Date.parse("2026-10-19T08:05:00Z");
export const clone = <T>(v: T): T => JSON.parse(JSON.stringify(v)) as T, flat = (x: unknown) => JSON.stringify(x);
const REPO = resolve(__dirname, "../../..").replace(/\\/g, "/");
const extractArchive = (ref: string, dir: string, paths: string[]) => execFileSync("tar", ["-x", "-C", dir], { input: execFileSync("git", ["-C", REPO, "archive", "--format=tar", ref, ...paths], { maxBuffer: 1 << 28 }) });
export const gitArchiveTemp = (ref: string, tag: string, paths = ["cloud/src", "config"]) => { const dir = mkdtempSync(join(tmpdir(), `ref-${tag}-`)).replace(/\\/g, "/"); extractArchive(ref, dir, paths); return dir; };
export const gitArchiveInto = (ref: string, dir: string, paths = ["cloud/src", "config"]) => { rmSync(dir, { recursive: true, force: true }); mkdirSync(dir, { recursive: true }); extractArchive(ref, dir, paths); return dir; };
export const gitShowFile = (ref: string, path: string) => execFileSync("git", ["show", `${ref}:${path}`], { cwd: resolve(__dirname, "../../..") }).toString();
export const vmBase = (generated: string, sha: string, extra: Doc = {}) => ({ schema: "V345_TOP20_VIEW_MODEL_V1", generated_at: generated, report_sha256: sha, price_state: "NO_QUOTE", coverage: { frozen_industry_layer_count: 13, screened_symbol_count: 61, sec_listing_identity_count: 36, annual_two_period_sec_bound_count: 28, latest_annual_filed_at: "2026-08-01", latest_annual_period_end: "2026-06-30", sec_identity_retrieved_at: generated, sec_annual_retrieved_at: generated }, ...extra });
export const vmRow = (i: number, extra: Doc = {}) => ({ rank: i, ticker: "T" + i, score: 50, original_layer: "L", revenue_yoy: 0.1, net_income_margin: null, annual_revenue_usd: 1e9, prior_annual_revenue_usd: 9e8, filed: "2026-08-01", period_end: "2026-06-30", price_state: "NO_QUOTE", has_option_card: false, option_shard: null, name_zh: null, ...extra });
export const vmShard = (cards: Doc, generated: string, sha: string, extra: Doc = {}) => ({ schema: "V345_COMPANY_VIEW_MODEL_V1", generated_at: generated, report_sha256: sha, price_state: "NO_QUOTE", sec_annual_retrieved_at: generated, shard_index: 0, shard_count: 1, cards, ...extra });
export const vmEmptyCard = (ticker = "AAOI", extra: Doc = {}) => ({ ticker, state: "SEC_IDENTITY_NO_BOUND_ANNUAL_FACTS", price_state: "NO_QUOTE", has_option_card: false, option_shard: null, name_zh: null, rank: null, score: null, original_layer: null, annual_revenue_usd: null, prior_annual_revenue_usd: null, ...extra });
export const shaHex = async (text: string) => Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text))), b => b.toString(16).padStart(2, "0")).join("");
export async function sealLazyObjects(kv: MemoryKv, run: string, lazy: Record<string, unknown>) {
  const sealKey = `snapshot:${run}:${SNAPSHOT_SEAL_KEY}`, seal = JSON.parse(kv.values.get(sealKey)!);
  for (const [k, v] of Object.entries(lazy)) { const b = typeof v === "string" ? v : JSON.stringify(v), d = await shaHex(b); seal.objects[k] = { sha256: d, utf8_bytes: new TextEncoder().encode(b).byteLength }; kv.values.set(`blob:v1:${d}`, b); }
  const text = JSON.stringify(seal); kv.values.set(sealKey, text);
  const ptr = JSON.parse(kv.values.get("snapshot:current")!); ptr.seal_sha256 = await shaHex(text); kv.values.set("snapshot:current", JSON.stringify(ptr));
}
export async function sealReportEnv(run: string, opts: { stamp: string; report?: unknown; lazy?: Record<string, unknown>; legacy?: Record<string, string>; kv?: MemoryKv; env?: Doc }): Promise<any> {
  const kv = opts.kv ?? new MemoryKv();
  kv.values.set("v213:top20-report:latest", JSON.stringify(opts.report ?? { synthetic: "report" })); kv.values.set("last_successful_pipeline_timestamp", opts.stamp);
  for (const [k, v] of Object.entries(opts.legacy ?? {})) kv.values.set(k, v);
  await sealUnboundReport(kv, run);
  if (opts.lazy && Object.keys(opts.lazy).length) await sealLazyObjects(kv, run, opts.lazy);
  return { PUBLIC_CACHE: asKv(kv), TENANT_PRIVATE_CACHE: asKv(new MemoryKv()), EPHEMERAL_SECURITY_CACHE: asKv(new MemoryKv()), V21_TOP20_MAX_AGE_SECONDS: "7200", V213_LINE_PRESENTATION: "text", ...(opts.env ?? {}) };
}
export const NASDAQ_UNADMITTED: Doc = {
  id: "nasdaq_public_option_chain", name: "Nasdaq public option-chain pages", authority: "Nasdaq", jurisdictions: ["US"], data_roles: ["delayed_quotes_candidate", "contract_reference"],
  official_url: "https://www.nasdaq.com/market-activity/stocks", rights_evidence_url: "https://www.nasdaq.com/market-activity/quotes/option-chain", rights_status: "review_before_enable",
  automated_access_allowed: null, rights_reviewed_at: null, review_notes: "Automated API access remains unverified.", adapter_status: "not_implemented", runtime_enabled: false, line_quote_eligible: false,
};
export function makeSecReport(opts: { nullFirstMargin?: boolean } = {}): Doc {
  const r = clone(secReportFixture); r.generated_at = GENERATED; r.coverage.sec_identity_retrieved_at = "2026-10-19T07:50:00Z"; r.coverage.sec_annual_retrieved_at = "2026-10-19T07:50:00Z";
  if (opts.nullFirstMargin) { r.ranks[0].net_income_margin = r.records[0].net_income_margin = null; const u = r.universe.find((row: Doc) => row.ticker === r.ranks[0].ticker); if (u) u.net_income_margin = null; }
  return r;
}
export function macroBodyFor(generatedAt: string, asOf: string): string {
  const doc = JSON.parse(macroFixtureRaw) as Doc; doc.generated_at = generatedAt; if (doc.data_basis) doc.data_basis.as_of = asOf; return JSON.stringify(doc);
}
export async function loadV342World() {
  const catalog = clone(historicalCatalog); catalog.providers = catalog.providers.map((p: Doc) => (p.id === "nasdaq_public_option_chain" ? clone(NASDAQ_UNADMITTED) : p));
  vi.resetModules(); vi.doMock(CATALOG_PATH, () => ({ default: catalog }));
  return {
    sec: await import("../../src/v213/v342-sec-growth"), top20: await import("../../src/v213/v342-top20-card"), card: await import("../../src/v213/v342-company-card"),
    legacy: await import("../../src/v213/v342-options-legacy"), macro: await import("../../src/v213/v342-macro"), menu: await import("../../src/v213/v342-menu"),
    richMenu: await import("../../src/v213/v342-public-answer"), worker: await import("../../src/v213/v342-line"), prod: (await import("../../src/v213/v342-production-worker")).default,
    core: await import("../../src/core"), status: await import("../../src/v213/status-labels"), age: await import("../../src/v213/options-max-age"),
  };
}
export async function buildSealedEnv(run: string, opts: { macroBody?: string | null; optionsAt?: string | null; optionsMap?: Doc; shards?: Doc[]; extraLazy?: Record<string, string>; nullFirstMargin?: boolean } = {}) {
  const kv = new MemoryKv(); kv.values.set("v213:top20-report:latest", JSON.stringify(makeSecReport({ nullFirstMargin: opts.nullFirstMargin }))); kv.values.set("last_successful_pipeline_timestamp", GENERATED);
  if (opts.macroBody) kv.values.set("v213:macro-industry:latest", opts.macroBody);
  await sealUnboundReport(kv, run);
  const lazy: Record<string, string> = { ...(opts.extraLazy ?? {}) };
  if (opts.optionsAt) (opts.shards ?? [opts.optionsMap ?? optFixture.both.options]).forEach((options, i) => { lazy[["v213:options:v2", "v213:options:v2:s1", "v213:options:v2:s2"][i]!] = JSON.stringify({ schema: "v213-options-v2", generated_at: opts.optionsAt, options }); });
  if (opts.macroBody) {
    kv.values.set(`snapshot:${run}:v213:macro-industry:latest`, opts.macroBody);
    const sealKey = `snapshot:${run}:${SNAPSHOT_SEAL_KEY}`, seal = JSON.parse(kv.values.get(sealKey)!);
    seal.objects["v213:macro-industry:latest"] = { sha256: await shaHex(opts.macroBody), utf8_bytes: new TextEncoder().encode(opts.macroBody).byteLength };
    kv.values.set(sealKey, JSON.stringify(seal));
  }
  if (opts.macroBody || Object.keys(lazy).length) await sealLazyObjects(kv, run, lazy);
  return { PUBLIC_CACHE: asKv(kv), V21_TOP20_MAX_AGE_SECONDS: "7200", V213_LINE_PRESENTATION: "flex" } as any;
}
export async function runAuthorizedLineEvent(run: string, text: string, opts: Parameters<typeof buildSealedEnv>[1] = {}, tenant = "tenant-v344-table") {
  const w = await loadV342World(), sent: any[] = [], env = { ...await buildSealedEnv(run, opts), TENANT_PRIVATE_CACHE: asKv(new MemoryKv()), EPHEMERAL_SECURITY_CACHE: asKv(new MemoryKv()), V342_SEC_ONLY_MODE: "true", LINE_CHANNEL_SECRET: "SYNTHETIC_NOT_REAL", LINE_CHANNEL_ACCESS_TOKEN: "SYNTHETIC_NOT_REAL", [w.worker.V342_SEC_CORE]: w.sec.v342SecLineAnswer, [Symbol("v213.request-scoped-general-qa")]: async () => { throw new Error("MODEL_CALLED"); } } as any;
  const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
    if (String(input) !== "https://api.line.me/v2/bot/message/reply") throw new Error("NETWORK_FORBIDDEN");
    sent.push(...(JSON.parse(String(init?.body)) as { messages: any[] }).messages); return new Response("{}", { status: 200 });
  });
  try { await w.worker.processAuthorizedLineEvent(env, { waitUntil: () => { throw new Error("JOB_LANE_FORBIDDEN"); } } as unknown as ExecutionContext, { type: "message", replyToken: "SYNTHETIC_NOT_REAL", message: { id: "SYNTHETIC_NOT_REAL", type: "text", text } } as any, tenant); }
  finally { fetchMock.mockRestore(); }
  return { w, sent, flat: flat(sent), texts: sent.map(m => m.text ?? "").join("\n") };
}
