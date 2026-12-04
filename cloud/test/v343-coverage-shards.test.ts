// V343-R2: sealed options coverage counts EVERY option shard (v213:options:v2, :s1, :s2).
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import adrMap from "../../config/option-adr-map-v1.json";
import catalogJson from "../../config/public-options-provider-candidates.json";
import { buildOptionsCoverageMessages, loadOptionsCoverage, OPTIONS_COVERAGE_KEY } from "../src/v213/options-coverage";
import * as admission from "../src/v213/public-options-admission";
import { pinPublicSnapshot } from "../src/v213/public-snapshot";
import { sealReportEnv, shaHex } from "./helpers/v342-world-helper";

vi.mock("../src/v213/public-options-admission", async importOriginal => { const real = await importOriginal<typeof import("../src/v213/public-options-admission")>(); return { ...real, admitPublicOption: vi.fn(real.admitPublicOption) }; });
const realAdmission = await vi.importActual<typeof import("../src/v213/public-options-admission")>("../src/v213/public-options-admission");
type Json = Record<string, any>;
const SYNTHETIC_ID = "synthetic_g1a_test_only", STAMP = "2026-09-30T17:00:00Z", RUN = "20260930T170000Z-abcdefabcde9", FIXED_NOW = Date.parse(STAMP);
const IDENTITY = { provider_id: SYNTHETIC_ID, jurisdiction: "US", venue: "SYNTHVENUE", instrument_kind: "equity_option", quote_basis: "delayed", publication_scope: "public_line_quote" };
const bridge = JSON.parse(readFileSync(resolve(__dirname, "fixtures/options-nonus-publisher.json"), "utf-8"));
const bytes = (s: string) => new TextEncoder().encode(s).byteLength, admittedByCatalog = (p: Json) => p.runtime_enabled === true && p.line_quote_eligible === true;
const textOf = (messages: readonly { type: string; text?: string }[]) => messages.map(m => m.text ?? "").join("\n");
const admitSyntheticProvider = () => vi.mocked(admission.admitPublicOption).mockImplementation((subject: unknown, nowMs?: number) => {
  const id = typeof subject === "object" && subject !== null ? (subject as { provider_id?: unknown }).provider_id : undefined;
  return id === SYNTHETIC_ID ? { ok: true, provider_id: SYNTHETIC_ID } : realAdmission.admitPublicOption(subject, nowMs);
});
function derivedBody(link: Json, observed: Json[]): Json {
  const providers = (catalogJson as Json).providers as Json[], byCode = new Map<string, string[]>();
  for (const p of providers) for (const code of p.jurisdictions as string[]) byCode.set(code, [...(byCode.get(code) ?? []), p.id]);
  return {
    schema: "v213-options-coverage-v1", generated_at: STAMP, purpose: "SOURCE_COVERAGE_METADATA_ONLY", options_link: link, observed, data_completeness: "NOT_REAUDITED",
    catalog_summary: { catalog_provider_count: providers.length, public_admitted_provider_count: providers.filter(admittedByCatalog).length, production_provider_selected: (catalogJson as Json).production_quote_provider_selected },
    providers: providers.map(p => ({ provider_id: p.id, name: p.name, authority: p.authority, jurisdictions: p.jurisdictions, data_roles: p.data_roles, rights_status: p.rights_status, rights_reviewed_at: p.rights_reviewed_at, adapter_status: p.adapter_status, runtime_enabled: p.runtime_enabled, line_quote_eligible: p.line_quote_eligible, public_admission: admittedByCatalog(p) ? "ADMITTED" : "NOT_ADMITTED", declared: "CATALOG_DECLARED_UNVERIFIED" })),
    jurisdictions: [...byCode.keys()].sort().map(code => ({ code, provider_ids: byCode.get(code)!, catalog_provider_count: byCode.get(code)!.length })),
    local_capabilities: Object.keys((adrMap as unknown as { covered_markets: Json }).covered_markets).sort().map(market => ({ market, capability: "COVERED_CALL_DELAYED_LOCAL_CANDIDATE", status: "LOCAL_UNADMITTED_NO_CATALOG_IDENTITY" })),
    notes: ["CATALOG_COUNT_IS_NOT_INDEPENDENT_CONFIRMATION", "DECLARED_IS_NOT_COLLECTED_OR_LIVE", "EOD_INDEX_AND_DELTA_NOT_ADMITTED_BY_THIS_VIEW", "NO_RAW_QUOTES_IN_THIS_OBJECT", "ORIGIN_LINEAGE_UNKNOWN_NO_CORROBORATION_METRIC", "UNCATALOGUED_JURISDICTIONS_ARE_NOT_COVERAGE"],
  };
}
function optionsDocument(tickers: string[]): Json {
  const source = JSON.parse(bridge.cases.dte_us_matrix.bodies.options).options as Json, options: Json = {};
  for (const t of tickers) options[t] = Object.fromEntries(["weekly", "monthly"].map(p => [p, { ...structuredClone(source[t in source ? t : "SYNTHUS00"][p]), ticker: t, ...IDENTITY, timestamp: STAMP }]));
  return { schema: "v213-options-v2", generated_at: STAMP, options };
}
async function loadSharded(coverage: unknown, shards: Json[]) {
  const lazy: Record<string, string> = { [OPTIONS_COVERAGE_KEY]: JSON.stringify(coverage) }; shards.forEach((doc, i) => { lazy[["v213:options:v2", "v213:options:v2:s1", "v213:options:v2:s2"][i]!] = JSON.stringify(doc); });
  return loadOptionsCoverage(await pinPublicSnapshot(await sealReportEnv(RUN, { stamp: new Date(FIXED_NOW - 60_000).toISOString().replace(/\.\d{3}Z$/, "Z"), lazy }) as never), FIXED_NOW);
}
beforeEach(() => { vi.useFakeTimers(); vi.setSystemTime(FIXED_NOW); vi.mocked(admission.admitPublicOption).mockImplementation(realAdmission.admitPublicOption); });
afterEach(() => { vi.useRealTimers(); vi.mocked(admission.admitPublicOption).mockImplementation(realAdmission.admitPublicOption); });
describe("coverage counts every option shard", () => {
  const makeLink = async (s0: Json) => ({ key: "v213:options:v2", sha256: await shaHex(JSON.stringify(s0)), utf8_bytes: bytes(JSON.stringify(s0)) });
  it("verifies the observed rows over shard 0 + 1 (+2) and still binds the link to shard 0", async () => {
    admitSyntheticProvider(); const s0 = optionsDocument(["SYNTHUS00"]), s1 = optionsDocument(["SYNTHUS01"]), s2 = optionsDocument(["SYNTHUS02"]), link = await makeLink(s0), all = { ...IDENTITY, cycle_count: 4, ticker_key_count: 2, quote_as_of_max: STAMP };
    expect(textOf(buildOptionsCoverageMessages(await loadSharded(derivedBody(link, [all]), [s0, s1])))).toContain("4 個週期、2 個代號鍵");
    expect(textOf(buildOptionsCoverageMessages(await loadSharded(derivedBody(link, [{ ...all, cycle_count: 6, ticker_key_count: 3 }]), [s0, s1, s2])))).toContain("6 個週期、3 個代號鍵");
  });
  it("a shard-0-only count no longer verifies when shard 1 is sealed (understated), and a shard with another clock is unprovable", async () => {
    admitSyntheticProvider(); const s0 = optionsDocument(["SYNTHUS00"]), s1 = optionsDocument(["SYNTHUS01"]), link = await makeLink(s0), all = { ...IDENTITY, cycle_count: 4, ticker_key_count: 2, quote_as_of_max: STAMP };
    expect(textOf(buildOptionsCoverageMessages(await loadSharded(derivedBody(link, [{ ...IDENTITY, cycle_count: 2, ticker_key_count: 1, quote_as_of_max: STAMP }]), [s0, s1])))).toContain("已准入資料筆數與時間：未知");
    expect(textOf(buildOptionsCoverageMessages(await loadSharded(derivedBody(link, [all]), [s0, { ...s1, generated_at: "2026-09-30T16:59:00Z" }])))).toContain("已准入資料筆數與時間：未知");
  });
});
