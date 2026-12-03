// V343-R2: the sealed options coverage object counts EVERY option shard (v213:options:v2, :s1, :s2), not shard 0 only. Same helpers
// and rules as v213-options-coverage.test.ts (synthetic provider admitted only inside a test through a partial mock). No network.
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { createHash } from "node:crypto";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import adrMap from "../../config/option-adr-map-v1.json";
import catalogJson from "../../config/public-options-provider-candidates.json";
import { parseQuery } from "../src/core";
import { assertLineMessages } from "../src/line-messages";
import { buildOptionsCoverageMessages, loadOptionsCoverage, OPTIONS_COVERAGE_KEY, type OptionsCoverageResult } from "../src/v213/options-coverage";
import { CURRENT_OPTIONS_CATALOG_VERSION } from "../src/v213/options-provider-catalog-version";
import * as admission from "../src/v213/public-options-admission";
import { pinPublicSnapshot } from "../src/v213/public-snapshot";
import { v213PublicLineAnswer } from "../src/v213/v342-public-answer";
import { SNAPSHOT_SEAL_KEY } from "../src/v213/snapshot-seal";
import { asKv, MemoryKv } from "./fake-kv";
import { sealUnboundReport } from "./sealed-report-migration";
vi.mock("../src/v213/public-options-admission", async importOriginal => {
  const real = await importOriginal<typeof import("../src/v213/public-options-admission")>();
  return { ...real, admitPublicOption: vi.fn(real.admitPublicOption) };
});
const realAdmission = await vi.importActual<typeof import("../src/v213/public-options-admission")>("../src/v213/public-options-admission");

const SYNTHETIC_ID = "synthetic_g1a_test_only";
const IDENTITY = { provider_id: SYNTHETIC_ID, jurisdiction: "US", venue: "SYNTHVENUE", instrument_kind: "equity_option",
  quote_basis: "delayed", publication_scope: "public_line_quote" };
function admitSyntheticProvider(): void {
  vi.mocked(admission.admitPublicOption).mockImplementation((subject: unknown, nowMs?: number) => {
    const id = typeof subject === "object" && subject !== null ? (subject as { provider_id?: unknown }).provider_id : undefined;
    return id === SYNTHETIC_ID ? { ok: true, provider_id: SYNTHETIC_ID } : realAdmission.admitPublicOption(subject, nowMs);
  });
}

const RUN = "20260930T170000Z-abcdefabcde9";
const FIXED_NOW = Date.parse("2026-09-30T17:00:00Z");
const MAX_BODY_BYTES = 200_000;
const bridge = JSON.parse(readFileSync(resolve(__dirname, "fixtures/options-nonus-publisher.json"), "utf-8"));
type Json = Record<string, any>;

async function sha(text: string): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, "0")).join("");
}

const clone = <T>(value: T): T => JSON.parse(JSON.stringify(value)) as T;
const bytes = (text: string) => new TextEncoder().encode(text).byteLength;

/** A provider the (audited) catalog enables for LINE display; the catalog audit already ties this to a rights review or the pinned decision. */
const admittedByCatalog = (provider: Json) => provider.runtime_enabled === true && provider.line_quote_eligible === true;

/** The catalog-derived sections, built the way scripts/publish_sealed_snapshot.py builds them. */
function derivedBody(generatedAt = "2026-09-30T17:00:00Z", link: Json | null = null, observed: Json[] = [],
  catalogRoot: Json = catalogJson): Json {
  const providers = catalogRoot.providers as Json[];
  const byCode = new Map<string, string[]>();
  for (const provider of providers) for (const code of provider.jurisdictions as string[]) byCode.set(code, [...(byCode.get(code) ?? []), provider.id as string]);
  const codes = [...byCode.keys()].sort((a, b) => (a < b ? -1 : a > b ? 1 : 0));
  return {
    schema: "v213-options-coverage-v1", generated_at: generatedAt, purpose: "SOURCE_COVERAGE_METADATA_ONLY", options_link: link,
    // V11: the catalog may enable the pinned operator-accepted provider, so the admitted count and the root selection follow the catalog.
    catalog_summary: { catalog_provider_count: providers.length, public_admitted_provider_count: providers.filter(admittedByCatalog).length,
      production_provider_selected: catalogRoot.production_quote_provider_selected },
    providers: providers.map(provider => ({ provider_id: provider.id, name: provider.name, authority: provider.authority, jurisdictions: provider.jurisdictions,
      data_roles: provider.data_roles, rights_status: provider.rights_status, rights_reviewed_at: provider.rights_reviewed_at,
      adapter_status: provider.adapter_status, runtime_enabled: provider.runtime_enabled, line_quote_eligible: provider.line_quote_eligible,
      public_admission: admittedByCatalog(provider) ? "ADMITTED" : "NOT_ADMITTED", declared: "CATALOG_DECLARED_UNVERIFIED" })),
    jurisdictions: codes.map(code => ({ code, provider_ids: byCode.get(code)!, catalog_provider_count: byCode.get(code)!.length })),
    local_capabilities: Object.keys((adrMap as unknown as { covered_markets: Json }).covered_markets).sort().map(market => ({
      market, capability: "COVERED_CALL_DELAYED_LOCAL_CANDIDATE", status: "LOCAL_UNADMITTED_NO_CATALOG_IDENTITY" })),
    observed, data_completeness: "NOT_REAUDITED",
    notes: ["CATALOG_COUNT_IS_NOT_INDEPENDENT_CONFIRMATION", "DECLARED_IS_NOT_COLLECTED_OR_LIVE", "EOD_INDEX_AND_DELTA_NOT_ADMITTED_BY_THIS_VIEW",
      "NO_RAW_QUOTES_IN_THIS_OBJECT", "ORIGIN_LINEAGE_UNKNOWN_NO_CORROBORATION_METRIC", "UNCATALOGUED_JURISDICTIONS_ARE_NOT_COVERAGE"],
  };
}

/** The Python-produced covered-call cycles SYNTHUS00 and SYNTHUS01 (weekly + monthly) of the nonus bridge fixture, each stamped with the
 * synthetic provider identity and the given quote instant. The document clock is `generatedAt`. */
function optionsDocument(generatedAt = "2026-09-30T17:00:00Z", quoteAt = generatedAt, tickers = ["SYNTHUS00", "SYNTHUS01"]): Json {
  const source = JSON.parse(bridge.cases.dte_us_matrix.bodies.options).options as Json;
  const options: Json = {};
  for (const ticker of tickers) {
    options[ticker] = {};
    for (const period of ["weekly", "monthly"]) {
      options[ticker][period] = { ...clone(source[ticker in source ? ticker : "SYNTHUS00"][period]), ticker, ...IDENTITY, timestamp: quoteAt };
    }
  }
  return { schema: "v213-options-v2", generated_at: generatedAt, options };
}

async function sealedEnv(lazy: Record<string, string>, flex = false) {
  const kv = new MemoryKv();
  kv.values.set("v213:top20-report:latest", JSON.stringify({ synthetic: "report" }));
  kv.values.set("last_successful_pipeline_timestamp", new Date(FIXED_NOW - 60_000).toISOString().replace(/\.\d{3}Z$/, "Z"));
  await sealUnboundReport(kv, RUN);
  const sealKey = `snapshot:${RUN}:${SNAPSHOT_SEAL_KEY}`;
  const seal = JSON.parse(kv.values.get(sealKey)!);
  for (const [key, body] of Object.entries(lazy)) {
    const digest = await sha(body);
    seal.objects[key] = { sha256: digest, utf8_bytes: bytes(body) };
    kv.values.set(`blob:v1:${digest}`, body);
  }
  const sealText = JSON.stringify(seal);
  kv.values.set(sealKey, sealText);
  const pointer = JSON.parse(kv.values.get("snapshot:current")!);
  pointer.seal_sha256 = await sha(sealText);
  kv.values.set("snapshot:current", JSON.stringify(pointer));
  return { PUBLIC_CACHE: asKv(kv), TENANT_PRIVATE_CACHE: asKv(new MemoryKv()), EPHEMERAL_SECURITY_CACHE: asKv(new MemoryKv()),
    V21_TOP20_MAX_AGE_SECONDS: "7200", V213_LINE_PRESENTATION: flex ? "flex" : "text" };
}


async function loadSharded(coverage: unknown, shards: Json[]) {
  const lazy: Record<string, string> = { [OPTIONS_COVERAGE_KEY]: JSON.stringify(coverage) };
  const keys = ["v213:options:v2", "v213:options:v2:s1", "v213:options:v2:s2"];
  shards.forEach((doc, i) => { lazy[keys[i]!] = JSON.stringify(doc); });
  const env = await sealedEnv(lazy);
  return loadOptionsCoverage(await pinPublicSnapshot(env as never), FIXED_NOW);
}
const textOf = (messages: readonly { type: string; text?: string }[]) => messages.map(message => message.text ?? "").join("\n");
beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(FIXED_NOW);
  vi.mocked(admission.admitPublicOption).mockImplementation(realAdmission.admitPublicOption);
});
afterEach(() => { vi.useRealTimers(); vi.mocked(admission.admitPublicOption).mockImplementation(realAdmission.admitPublicOption); });

describe("coverage counts every option shard", () => {
  it("verifies the observed rows over shard 0 + 1 (+2) and still binds the link to shard 0", async () => {
    admitSyntheticProvider();
    const s0 = optionsDocument("2026-09-30T17:00:00Z", undefined, ["SYNTHUS00"]);
    const s1 = optionsDocument("2026-09-30T17:00:00Z", undefined, ["SYNTHUS01"]);
    const link = { key: "v213:options:v2", sha256: await sha(JSON.stringify(s0)), utf8_bytes: bytes(JSON.stringify(s0)) };
    const all = { ...IDENTITY, cycle_count: 4, ticker_key_count: 2, quote_as_of_max: "2026-09-30T17:00:00Z" };
    const ok = await loadSharded(derivedBody("2026-09-30T17:00:00Z", link, [all]), [s0, s1]);
    expect(textOf(buildOptionsCoverageMessages(ok))).toContain("4 個週期、2 個代號鍵");
    // a third shard: a third ticker (2 more cycles) is counted as well
    const s2 = optionsDocument("2026-09-30T17:00:00Z", undefined, ["SYNTHUS02"]);
    const three = { ...all, cycle_count: 6, ticker_key_count: 3 };
    const ok3 = await loadSharded(derivedBody("2026-09-30T17:00:00Z", link, [three]), [s0, s1, s2]);
    expect(textOf(buildOptionsCoverageMessages(ok3))).toContain("6 個週期、3 個代號鍵");
  });
  it("a shard-0-only count no longer verifies when shard 1 is sealed (understated), and a shard with another clock is unprovable", async () => {
    admitSyntheticProvider();
    const s0 = optionsDocument("2026-09-30T17:00:00Z", undefined, ["SYNTHUS00"]);
    const s1 = optionsDocument("2026-09-30T17:00:00Z", undefined, ["SYNTHUS01"]);
    const link = { key: "v213:options:v2", sha256: await sha(JSON.stringify(s0)), utf8_bytes: bytes(JSON.stringify(s0)) };
    const only0 = { ...IDENTITY, cycle_count: 2, ticker_key_count: 1, quote_as_of_max: "2026-09-30T17:00:00Z" };
    const understated = await loadSharded(derivedBody("2026-09-30T17:00:00Z", link, [only0]), [s0, s1]);
    expect(textOf(buildOptionsCoverageMessages(understated))).toContain("已准入資料筆數與時間：未知");
    const skewed = { ...s1, generated_at: "2026-09-30T16:59:00Z" };
    const all = { ...IDENTITY, cycle_count: 4, ticker_key_count: 2, quote_as_of_max: "2026-09-30T17:00:00Z" };
    const bad = await loadSharded(derivedBody("2026-09-30T17:00:00Z", link, [all]), [s0, skewed]);
    expect(textOf(buildOptionsCoverageMessages(bad))).toContain("已准入資料筆數與時間：未知");
  });
});
