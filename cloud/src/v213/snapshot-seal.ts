import contract from "../../../config/v213-r75-publication-mode-v2.json";
import { HEX64_RE, failIf, hasExactKeys, hasOwn, isRecord, isUtcIso, toHex } from "./shared-kit";
export const SNAPSHOT_SEAL_KEY = "v213:snapshot-seal:v1", SNAPSHOT_RUN_RE = /^\d{8}T\d{6}Z-[0-9a-f]{12}$/, SNAPSHOT_LAZY_BLOB_PREFIX = "blob:v1:";
export const SNAPSHOT_OBJECT_KEYS = ["v21:top20:latest", "scores:latest", "source_views:latest", "source_plan:latest", "reports:latest", "reports:morning:latest", "reports:evening:latest", "last_successful_pipeline_timestamp", "v212:top20-report:latest", "v213:top20-report:latest", "v213:source-federation:latest", "v213:source-independence:latest", "v213:activation-claim"] as const;
export const SNAPSHOT_OPTIONAL_KEYS = ["v213:macro-industry:latest"] as const;
export const SNAPSHOT_LAZY_KEY_RE = /^v213:(?:identity:v2:(?:sym:[A-Z0-9_]|name:(?:1[0-5]|[0-9])|tok:[0-7])|quotes:v1|options:v2:s[1-4]|options:v[12]|options-coverage:v1|bottleneck-top20:v3|revenue-guidance-binding:v1|prices:v1:(?:(?:US|TAIWAN|SWEDEN|EUROPE|JAPAN|KOREA|UK|HK|CANADA)(?::s[12])?|BENCHMARKS|FX)|vm:(?:top20:v1|company:v1(?::s[1-4])?|company-deep:v1|macro:v1)|13f:(?:salp|panel|summary):v1|scorecard:v1|estimates:v1(?::s[1-4])?)$/;
const MAX_LAZY_KEYS = 128, MAX_LAZY_TOTAL = 33_554_432, MAX_MANIFEST = 32_768, MAX_OBJECT = 2_097_152, MAX_TOTAL = 8_388_608, ENCODER = new TextEncoder(), DECODER = new TextDecoder("utf-8", { fatal: true }), TRANSACTION = /^[0-9a-f]{32}$/, CONTRACT = "v213-stored-snapshot-v1";
export interface LazyObjectDigest { readonly sha256: string; readonly utf8_bytes: number }
export interface SnapshotSealMeta { run_id: string; transaction_id: string; generated_at: string; public_data_as_of: string; core_run_id?: string; ranking_persisted_at?: string; product_persisted_at?: Partial<Record<"market" | "prices" | "identity", string>> }
interface ObjectDigest { sha256: string; utf8_bytes: number }
interface SnapshotSeal extends SnapshotSealMeta { schema_version: 1; contract_id: typeof CONTRACT; provider_scope: "public_only"; owner_watchlist_inherited: false; objects: Record<string, ObjectDigest> }
export interface SealedPointer { schema_version: 2; run_id: string; transaction_id: string; seal_sha256: string; public_data_as_of: string; promoted_at: string; provider_scope: "public_only"; owner_watchlist_inherited: false }
function requireSeal(ok: unknown): asserts ok { failIf(!ok, "V213_SNAPSHOT_SEAL_INVALID"); }
const asObj = (v: unknown) => { requireSeal(isRecord(v)); return v as Record<string, unknown>; }, reqKeys = (v: Record<string, unknown>, exp: readonly string[]) => { requireSeal(hasExactKeys(v, exp)); }, time = (raw: unknown): raw is string => typeof raw === "string" && (raw.length === 20 || raw.length === 24) && isUtcIso(raw);
const bytes = (raw: string, limit: number): Uint8Array<ArrayBuffer> => { requireSeal(typeof raw === "string" && raw.length > 0 && raw.length <= limit); const val = ENCODER.encode(raw); requireSeal(val.byteLength <= limit && DECODER.decode(val) === raw); return val; };
const sha = async (raw: string, limit = MAX_OBJECT) => toHex(await crypto.subtle.digest("SHA-256", bytes(raw, limit))), wellFormed = (raw: string) => { const fn = (raw as { isWellFormed?: () => boolean }).isWellFormed; return typeof fn === "function" ? fn.call(raw) : DECODER.decode(ENCODER.encode(raw)) === raw; };
async function bodyMatchesSealed(raw: string, limit: number, entry: LazyObjectDigest): Promise<boolean> { if (typeof raw !== "string" || !raw.length || raw.length > limit || !wellFormed(raw)) return false; const val = ENCODER.encode(raw); return val.byteLength <= limit && val.byteLength === entry.utf8_bytes && toHex(await crypto.subtle.digest("SHA-256", val)) === entry.sha256; }
const control = (raw: string, limit: number): Record<string, unknown> => { bytes(raw, limit); let v: unknown; try { v = JSON.parse(raw); } catch { throw new Error("V213_SNAPSHOT_SEAL_INVALID"); } requireSeal(raw.trim() === JSON.stringify(v)); return asObj(v); };
const extensionKeys = (v: Record<string, unknown>): readonly string[] => { const hasCore = hasOwn(v, "core_run_id"); requireSeal(hasCore === hasOwn(v, "ranking_persisted_at")); return [...(hasCore ? ["core_run_id", "ranking_persisted_at"] : []), ...(hasOwn(v, "product_persisted_at") ? ["product_persisted_at"] : [])]; };
function meta(v: Record<string, unknown>): void {
  requireSeal(typeof v.run_id === "string" && SNAPSHOT_RUN_RE.test(v.run_id) && typeof v.transaction_id === "string" && TRANSACTION.test(v.transaction_id) && time(v.generated_at) && time(v.public_data_as_of) && Date.parse(v.public_data_as_of) <= Date.parse(v.generated_at) + 300_000);
  if (hasOwn(v, "core_run_id")) requireSeal(typeof v.core_run_id === "string" && v.core_run_id.length === 29 && SNAPSHOT_RUN_RE.test(v.core_run_id) && time(v.ranking_persisted_at) && Date.parse(v.ranking_persisted_at) <= Date.parse(v.generated_at as string) && Date.parse(v.public_data_as_of as string) <= Date.parse(v.ranking_persisted_at) + 300_000);
  if (hasOwn(v, "product_persisted_at")) { const clocks = asObj(v.product_persisted_at); requireSeal(Object.keys(clocks).every(k => ["market", "prices", "identity"].includes(k)) && Object.values(clocks).every(s => time(s) && Date.parse(s) <= Date.parse(v.generated_at as string))); }
}
function claim(raw: string, exp: SnapshotSealMeta): void {
  const v = control(raw, 8192); reqKeys(v, ["schema_version", "transaction_id", "run_id", "payload_digests", "claimed_at"]);
  requireSeal(v.schema_version === 1 && v.run_id === (exp.core_run_id ?? exp.run_id) && v.transaction_id === exp.transaction_id && time(v.claimed_at));
  if (exp.ranking_persisted_at !== undefined) requireSeal(Date.parse(v.claimed_at as string) <= Date.parse(exp.ranking_persisted_at) + 300_000);
  const d = asObj(v.payload_digests); reqKeys(d, contract.payload_names); requireSeal(Object.values(d).every(x => typeof x === "string" && HEX64_RE.test(x)));
}
export function parseSealedPointer(raw: string): SealedPointer {
  const v = control(raw, 2048); reqKeys(v, ["schema_version", "run_id", "transaction_id", "seal_sha256", "public_data_as_of", "promoted_at", "provider_scope", "owner_watchlist_inherited"]);
  requireSeal(v.schema_version === 2 && typeof v.run_id === "string" && SNAPSHOT_RUN_RE.test(v.run_id) && typeof v.transaction_id === "string" && TRANSACTION.test(v.transaction_id) && typeof v.seal_sha256 === "string" && HEX64_RE.test(v.seal_sha256) && time(v.public_data_as_of) && time(v.promoted_at) && v.provider_scope === "public_only" && v.owner_watchlist_inherited === false);
  return Object.freeze(v) as unknown as SealedPointer;
}
export async function buildSnapshotSeal(metadata: SnapshotSealMeta, supplied: readonly [string, string][]): Promise<{ text: string; sha256: string }> {
  const exp = { ...metadata }; reqKeys(exp, ["run_id", "transaction_id", "generated_at", "public_data_as_of", ...extensionKeys(exp)]); meta(exp); if (exp.product_persisted_at !== undefined) exp.product_persisted_at = { ...exp.product_persisted_at };
  const entries = supplied.map(([k, b]) => [k, b] as [string, string]), allowed: string[] = [...SNAPSHOT_OBJECT_KEYS, ...SNAPSHOT_OPTIONAL_KEYS];
  requireSeal((entries.length === SNAPSHOT_OBJECT_KEYS.length || entries.length === allowed.length) && entries.every(([k]) => allowed.includes(k)));
  const bodies = Object.fromEntries(entries), manifestKeys = SNAPSHOT_OPTIONAL_KEYS.filter(k => k in bodies);
  reqKeys(bodies, [...SNAPSHOT_OBJECT_KEYS, ...manifestKeys]); requireSeal(entries.length === Object.keys(bodies).length);
  claim(bodies["v213:activation-claim"]!, exp); requireSeal(bodies.last_successful_pipeline_timestamp === (exp.core_run_id === undefined ? exp.public_data_as_of : exp.generated_at)); requireSeal(manifestKeys.length === 0 || manifestKeys.length === SNAPSHOT_OPTIONAL_KEYS.length);
  let total = 0; const digests: Record<string, ObjectDigest> = {};
  for (const k of [...SNAPSHOT_OBJECT_KEYS, ...manifestKeys]) { const raw = bodies[k]!, size = bytes(raw, MAX_OBJECT).byteLength; total += size; requireSeal(total <= MAX_TOTAL); digests[k] = { sha256: await sha(raw), utf8_bytes: size }; }
  const text = JSON.stringify({ schema_version: 1, contract_id: CONTRACT, ...exp, provider_scope: "public_only", owner_watchlist_inherited: false, objects: digests } as SnapshotSeal); return { text, sha256: await sha(text, 8192) };
}
const validDigest = (val: unknown): LazyObjectDigest => { const e = asObj(val); reqKeys(e, ["sha256", "utf8_bytes"]); requireSeal(typeof e.sha256 === "string" && HEX64_RE.test(e.sha256) && typeof e.utf8_bytes === "number" && Number.isSafeInteger(e.utf8_bytes) && e.utf8_bytes > 0 && e.utf8_bytes <= MAX_OBJECT); return { sha256: e.sha256, utf8_bytes: e.utf8_bytes }; };
export async function readSealedSnapshot(rawPointer: string, get: (key: string) => Promise<string | null>): Promise<{ pointer: SealedPointer; coreRunId: string; objects: ReadonlyMap<string, string>; lazy: ReadonlyMap<string, LazyObjectDigest> }> {
  const pointer = parseSealedPointer(rawPointer), prefix = `snapshot:${pointer.run_id}:`, raw = await get(prefix + SNAPSHOT_SEAL_KEY); requireSeal(raw !== null && await sha(raw, MAX_MANIFEST) === pointer.seal_sha256);
  const manifest = control(raw, MAX_MANIFEST); reqKeys(manifest, ["schema_version", "contract_id", "run_id", "transaction_id", "generated_at", "public_data_as_of", "provider_scope", "owner_watchlist_inherited", "objects", ...extensionKeys(manifest)]); meta(manifest);
  requireSeal(manifest.schema_version === 1 && manifest.contract_id === CONTRACT && manifest.run_id === pointer.run_id && manifest.transaction_id === pointer.transaction_id && manifest.public_data_as_of === pointer.public_data_as_of && manifest.provider_scope === "public_only" && manifest.owner_watchlist_inherited === false);
  const coreRunId = (manifest.core_run_id ?? pointer.run_id) as string, corePrefix = `snapshot:${coreRunId}:`, allDefs = asObj(manifest.objects), lazy = new Map<string, LazyObjectDigest>(), definitions: Record<string, unknown> = {}; let lazyTotal = 0;
  for (const [k, val] of Object.entries(allDefs)) { if (!SNAPSHOT_LAZY_KEY_RE.test(k)) { definitions[k] = val; continue; } const e = validDigest(val); lazyTotal += e.utf8_bytes; requireSeal(lazyTotal <= MAX_LAZY_TOTAL); lazy.set(k, Object.freeze(e)); }
  requireSeal(lazy.size <= MAX_LAZY_KEYS); const defKeys = Object.keys(definitions);
  requireSeal((defKeys.length === SNAPSHOT_OBJECT_KEYS.length || defKeys.length === SNAPSHOT_OBJECT_KEYS.length + SNAPSHOT_OPTIONAL_KEYS.length) && defKeys.every(k => SNAPSHOT_OBJECT_KEYS.includes(k as (typeof SNAPSHOT_OBJECT_KEYS)[number]) || SNAPSHOT_OPTIONAL_KEYS.includes(k as (typeof SNAPSHOT_OPTIONAL_KEYS)[number])));
  const presentKeys = [...SNAPSHOT_OBJECT_KEYS, ...SNAPSHOT_OPTIONAL_KEYS.filter(k => k in definitions)], objects = new Map<string, string>(); let total = 0;
  for (const k of presentKeys) { total += validDigest(definitions[k]).utf8_bytes; requireSeal(total <= MAX_TOTAL); }
  for (const k of presentKeys) { const body = await get((manifest.core_run_id !== undefined && k === "last_successful_pipeline_timestamp" ? prefix : corePrefix) + k); requireSeal(body !== null && await bodyMatchesSealed(body, MAX_OBJECT, definitions[k] as ObjectDigest)); objects.set(k, body); }
  claim(objects.get("v213:activation-claim")!, manifest as unknown as SnapshotSealMeta); requireSeal(objects.get("last_successful_pipeline_timestamp") === (manifest.core_run_id === undefined ? pointer.public_data_as_of : manifest.generated_at));
  return { pointer, coreRunId, objects, lazy };
}
export const readLazySealedObject = async (digest: LazyObjectDigest, get: (key: string) => Promise<string | null>): Promise<string | null> => { try { const body = await get(SNAPSHOT_LAZY_BLOB_PREFIX + digest.sha256); return body !== null && await bodyMatchesSealed(body, MAX_OBJECT, digest) ? body : null; } catch { return null; } };