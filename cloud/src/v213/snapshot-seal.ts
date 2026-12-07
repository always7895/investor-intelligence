import contract from "../../../config/v213-r75-publication-mode-v2.json";
import { HEX64_RE, failIf, hasExactKeys, hasOwn, isRecord, isUtcIso, toHex } from "./shared-kit";
import type { StorageEnv } from "./v342-line";

export const SNAPSHOT_SEAL_KEY = "v213:snapshot-seal:v1", SNAPSHOT_RUN_RE = /^\d{8}T\d{6}Z-[0-9a-f]{12}$/, SNAPSHOT_LAZY_BLOB_PREFIX = "blob:v1:", SNAPSHOT_OBJECT_KEYS = ["v21:top20:latest", "scores:latest", "source_views:latest", "source_plan:latest", "reports:latest", "reports:morning:latest", "reports:evening:latest", "last_successful_pipeline_timestamp", "v212:top20-report:latest", "v213:top20-report:latest", "v213:source-federation:latest", "v213:source-independence:latest", "v213:activation-claim"] as const;
export const SNAPSHOT_OPTIONAL_KEYS = ["v213:macro-industry:latest"] as const;
export const SNAPSHOT_LAZY_KEY_RE = /^v213:(?:identity:v2:(?:sym:[A-Z0-9_]|name:(?:1[0-5]|[0-9])|tok:[0-7])|quotes:v1|options:v2:s[1-4]|options:v[12]|options-coverage:v1|taifex-eod:v1|bottleneck-top20:v3|revenue-guidance-binding:v1|prices:v1:(?:(?:US|TAIWAN|SWEDEN|EUROPE|JAPAN|KOREA|UK|HK|CANADA)(?::s[12])?|BENCHMARKS|FX)|vm:(?:top20:v1|company:v1(?::s[1-4])?|company-deep:v1|macro:v1)|13f:(?:salp|panel|summary):v1|scorecard:v1|estimates:v1(?::s[1-4])?)$/;
const MAX_LAZY_KEYS = 128, MAX_LAZY_TOTAL = 33_554_432, MAX_MANIFEST = 32_768, MAX_OBJECT = 2_097_152, MAX_TOTAL = 8_388_608, ENCODER = new TextEncoder(), DECODER = new TextDecoder("utf-8", { fatal: true }), TRANSACTION = /^[0-9a-f]{32}$/, CONTRACT = "v213-stored-snapshot-v1";
interface Digest { readonly sha256: string; readonly utf8_bytes: number }
interface SealMeta { run_id: string; transaction_id: string; generated_at: string; public_data_as_of: string; core_run_id?: string; ranking_persisted_at?: string }
interface SealedPointer { schema_version: 2; run_id: string; transaction_id: string; seal_sha256: string; public_data_as_of: string; promoted_at: string; provider_scope: "public_only"; owner_watchlist_inherited: false }

// ---- seal verification: pointer → manifest sha → per-object sha + activation claim ----
function requireSeal(ok: unknown): asserts ok { failIf(!ok, "V213_SNAPSHOT_SEAL_INVALID"); }
const asObj = (v: unknown) => { requireSeal(isRecord(v)); return v as Record<string, unknown>; }, reqKeys = (v: Record<string, unknown>, exp: readonly string[]) => requireSeal(hasExactKeys(v, exp)), time = (raw: unknown): raw is string => typeof raw === "string" && (raw.length === 20 || raw.length === 24) && isUtcIso(raw);
const bytes = (raw: string, limit: number): Uint8Array<ArrayBuffer> => { requireSeal(typeof raw === "string" && raw.length > 0 && raw.length <= limit); const val = ENCODER.encode(raw); requireSeal(val.byteLength <= limit && DECODER.decode(val) === raw); return val; }, sha = async (raw: string, limit = MAX_OBJECT) => toHex(await crypto.subtle.digest("SHA-256", bytes(raw, limit)));
const control = (raw: string, limit: number): Record<string, unknown> => { bytes(raw, limit); let v: unknown; try { v = JSON.parse(raw); } catch { throw new Error("V213_SNAPSHOT_SEAL_INVALID"); } requireSeal(raw.trim() === JSON.stringify(v)); return asObj(v); };
const extensionKeys = (v: Record<string, unknown>): readonly string[] => { const core = hasOwn(v, "core_run_id"); requireSeal(core === hasOwn(v, "ranking_persisted_at")); return [...(core ? ["core_run_id", "ranking_persisted_at"] : []), ...(hasOwn(v, "product_persisted_at") ? ["product_persisted_at"] : [])]; };
const validDigest = (val: unknown): Digest => { const e = asObj(val); reqKeys(e, ["sha256", "utf8_bytes"]); requireSeal(typeof e.sha256 === "string" && HEX64_RE.test(e.sha256) && typeof e.utf8_bytes === "number" && Number.isSafeInteger(e.utf8_bytes) && e.utf8_bytes > 0 && e.utf8_bytes <= MAX_OBJECT); return { sha256: e.sha256, utf8_bytes: e.utf8_bytes }; };
const bodyMatches = async (raw: string, entry: Digest): Promise<boolean> => { if (typeof raw !== "string" || !raw.length || raw.length > MAX_OBJECT) return false; let val: Uint8Array<ArrayBuffer>; try { val = ENCODER.encode(raw); if (DECODER.decode(val) !== raw) return false; } catch { return false; } return val.byteLength === entry.utf8_bytes && toHex(await crypto.subtle.digest("SHA-256", val)) === entry.sha256; };
const meta = (v: Record<string, unknown>): void => {
  requireSeal(typeof v.run_id === "string" && SNAPSHOT_RUN_RE.test(v.run_id) && typeof v.transaction_id === "string" && TRANSACTION.test(v.transaction_id) && time(v.generated_at) && time(v.public_data_as_of) && Date.parse(v.public_data_as_of) <= Date.parse(v.generated_at) + 300_000);
  if (hasOwn(v, "core_run_id")) requireSeal(typeof v.core_run_id === "string" && v.core_run_id.length === 29 && SNAPSHOT_RUN_RE.test(v.core_run_id) && time(v.ranking_persisted_at) && Date.parse(v.ranking_persisted_at) <= Date.parse(v.generated_at as string) && Date.parse(v.public_data_as_of as string) <= Date.parse(v.ranking_persisted_at) + 300_000);
  if (hasOwn(v, "product_persisted_at")) { const clocks = asObj(v.product_persisted_at); requireSeal(Object.keys(clocks).every(k => ["market", "prices", "identity"].includes(k)) && Object.values(clocks).every(s => time(s) && Date.parse(s) <= Date.parse(v.generated_at as string))); }
};
const claim = (raw: string, exp: SealMeta): void => {
  const v = control(raw, 8192); reqKeys(v, ["schema_version", "transaction_id", "run_id", "payload_digests", "claimed_at"]);
  requireSeal(v.schema_version === 1 && v.run_id === (exp.core_run_id ?? exp.run_id) && v.transaction_id === exp.transaction_id && time(v.claimed_at));
  if (exp.ranking_persisted_at !== undefined) requireSeal(Date.parse(v.claimed_at as string) <= Date.parse(exp.ranking_persisted_at) + 300_000);
  const d = asObj(v.payload_digests); reqKeys(d, contract.payload_names); requireSeal(Object.values(d).every(x => typeof x === "string" && HEX64_RE.test(x)));
};
const parseSealedPointer = (raw: string): SealedPointer => {
  const v = control(raw, 2048); reqKeys(v, ["schema_version", "run_id", "transaction_id", "seal_sha256", "public_data_as_of", "promoted_at", "provider_scope", "owner_watchlist_inherited"]);
  requireSeal(v.schema_version === 2 && typeof v.run_id === "string" && SNAPSHOT_RUN_RE.test(v.run_id) && typeof v.transaction_id === "string" && TRANSACTION.test(v.transaction_id) && typeof v.seal_sha256 === "string" && HEX64_RE.test(v.seal_sha256) && time(v.public_data_as_of) && time(v.promoted_at) && v.provider_scope === "public_only" && v.owner_watchlist_inherited === false);
  return Object.freeze(v) as unknown as SealedPointer;
};
export async function readSealedSnapshot(rawPointer: string, get: (key: string) => Promise<string | null>): Promise<{ pointer: SealedPointer; coreRunId: string; objects: ReadonlyMap<string, string>; lazy: ReadonlyMap<string, Digest> }> {
  const pointer = parseSealedPointer(rawPointer), prefix = `snapshot:${pointer.run_id}:`, raw = await get(prefix + SNAPSHOT_SEAL_KEY); requireSeal(raw !== null && await sha(raw, MAX_MANIFEST) === pointer.seal_sha256);
  const manifest = control(raw, MAX_MANIFEST); reqKeys(manifest, ["schema_version", "contract_id", "run_id", "transaction_id", "generated_at", "public_data_as_of", "provider_scope", "owner_watchlist_inherited", "objects", ...extensionKeys(manifest)]); meta(manifest);
  requireSeal(manifest.schema_version === 1 && manifest.contract_id === CONTRACT && manifest.run_id === pointer.run_id && manifest.transaction_id === pointer.transaction_id && manifest.public_data_as_of === pointer.public_data_as_of && manifest.provider_scope === "public_only" && manifest.owner_watchlist_inherited === false);
  const coreRunId = (manifest.core_run_id ?? pointer.run_id) as string, corePrefix = `snapshot:${coreRunId}:`, lazy = new Map<string, Digest>(), defs: Record<string, unknown> = {}; let lazyTotal = 0;
  for (const [k, val] of Object.entries(asObj(manifest.objects))) { if (!SNAPSHOT_LAZY_KEY_RE.test(k)) { defs[k] = val; continue; } const e = validDigest(val); lazyTotal += e.utf8_bytes; requireSeal(lazyTotal <= MAX_LAZY_TOTAL); lazy.set(k, Object.freeze(e)); }
  const allowed: readonly string[] = [...SNAPSHOT_OBJECT_KEYS, ...SNAPSHOT_OPTIONAL_KEYS], defKeys = Object.keys(defs);
  requireSeal(lazy.size <= MAX_LAZY_KEYS && (defKeys.length === SNAPSHOT_OBJECT_KEYS.length || defKeys.length === allowed.length) && defKeys.every(k => allowed.includes(k)));
  const present = allowed.filter(k => k in defs), objects = new Map<string, string>(); let total = 0;
  for (const k of present) { total += validDigest(defs[k]).utf8_bytes; requireSeal(total <= MAX_TOTAL); }
  // ≤14 parallel KV subrequests (free plan allows 50); verification stays in manifest order.
  const fetched = await Promise.all(present.map(async k => [k, await get((manifest.core_run_id !== undefined && k === "last_successful_pipeline_timestamp" ? prefix : corePrefix) + k)] as const));
  for (const [k, body] of fetched) { requireSeal(body !== null && await bodyMatches(body, defs[k] as Digest)); objects.set(k, body); }
  claim(objects.get("v213:activation-claim")!, manifest as unknown as SealMeta);
  requireSeal(objects.get("last_successful_pipeline_timestamp") === (manifest.core_run_id === undefined ? pointer.public_data_as_of : manifest.generated_at));
  return { pointer, coreRunId, objects, lazy };
}
export const readLazySealedObject = async (digest: Digest, get: (key: string) => Promise<string | null>): Promise<string | null> => { try { const body = await get(SNAPSHOT_LAZY_BLOB_PREFIX + digest.sha256); return body !== null && await bodyMatches(body, digest) ? body : null; } catch { return null; } };

// ---- member index: read one member of a multi-MB sealed object without JSON.parse of the whole body ----
interface SealedHeader { readonly generated_at: string; readonly bodyStart: number; readonly container: string } interface MemberIndex { readonly length: number; readonly spans: ReadonlyMap<string, readonly [number, number]> }
const MEMBER_KEY = /^[A-Z0-9][A-Z0-9.\- ]{0,15}$/, MAX_NESTING = 30, MAX_ENTRIES = 4, MAX_CHARS = 6_000_000;
export const sealedHeader = (text: string, schema: string, container: string): SealedHeader | undefined => { const head = `{"schema":"${schema}","generated_at":"`, end = text.indexOf('"', head.length), tail = `","${container}":{`; if (!text.startsWith(head) || end < 0 || end - head.length > 40) return undefined; const generated_at = text.slice(head.length, end); return /[\\"]/.test(generated_at) || !text.startsWith(tail, end) ? undefined : { generated_at, bodyStart: end + tail.length, container }; };
function scanMembers(text: string, start: number): MemberIndex | undefined {
  const n = text.length, spans = new Map<string, readonly [number, number]>(); let i = start;
  if (text.charCodeAt(i) !== 125) for (;;) {
    if (text.charCodeAt(i) !== 34) return undefined; const ks = ++i; for (;;) { if (i >= n) return undefined; const c = text.charCodeAt(i); if (c === 34) break; if (c === 92) return undefined; i += 1; }
    const key = text.slice(ks, i); if (text.charCodeAt(++i) !== 58) return undefined; const vs = ++i, first = text.charCodeAt(i);
    if (first === 123 || first === 91) { let kinds = 0, depth = 0, inStr = false; for (; i < n; i += 1) { const c = text.charCodeAt(i); if (inStr) { if (c === 92) i += 1; else if (c === 34) inStr = false; } else if (c === 34) inStr = true; else if (c === 123 || c === 91) { if (depth >= MAX_NESTING) return undefined; kinds = (kinds << 1) | (c === 91 ? 1 : 0); depth += 1; } else if (c === 125 || c === 93) { if ((kinds & 1) !== (c === 93 ? 1 : 0)) return undefined; kinds >>>= 1; depth -= 1; if (depth === 0) { i += 1; break; } } } if (depth !== 0) return undefined; }
    else if (first === 34) { for (i += 1; ;) { if (i >= n) return undefined; const c = text.charCodeAt(i); if (c === 92) i += 2; else { i += 1; if (c === 34) break; } } }
    else { if (!(first === 45 || (first >= 48 && first <= 57) || first === 116 || first === 102 || first === 110)) return undefined; while (i < n) { const c = text.charCodeAt(i); if (c === 44 || c === 125) break; i += 1; } if (i === vs) return undefined; }
    if (spans.has(key)) return undefined; spans.set(key, [vs, i]); const sep = text.charCodeAt(i); if (sep === 44) { i += 1; continue; } if (sep === 125) break; return undefined;
  }
  return i === n - 2 && text.charCodeAt(i) === 125 && text.charCodeAt(i + 1) === 125 ? { length: n, spans } : undefined;
}
const lruPut = <V>(cache: Map<string, { val: V; size: number }>, key: string, val: V, size: number): void => { cache.delete(key); cache.set(key, { val, size }); let total = 0; for (const e of cache.values()) total += e.size; for (const k of cache.keys()) { if (cache.size <= MAX_ENTRIES && total <= MAX_CHARS) break; if (k !== key) { total -= cache.get(k)!.size; cache.delete(k); } } };
const VERIFIED_LAZY = new Map<string, { val: { body: string; utf8Bytes: number }; size: number }>(), INDEXES = new Map<string, { val: MemberIndex | null; size: number }>();
export const clearVerifiedLazyBodies = () => { VERIFIED_LAZY.clear(); INDEXES.clear(); };
const memberIndexFor = (text: string, header: SealedHeader, sha256?: string): MemberIndex | undefined => {
  const key = sha256 === undefined ? undefined : `${sha256}:${header.container}`, known = key === undefined ? undefined : INDEXES.get(key);
  if (known && (known.val === null ? known.size === text.length : known.val.length === text.length)) return known.val ?? undefined;
  // A SHA-256-verified sealed body skips the whole-body parse (10 ms CPU budget); each sliced member is still parsed on lookup.
  let built = scanMembers(text, header.bodyStart); if (built !== undefined && sha256 === undefined) try { JSON.parse(text); } catch { built = undefined; }
  if (key !== undefined) lruPut(INDEXES, key, built ?? null, text.length); return built;
};
export const parseObjectMember = (text: string, header: SealedHeader, key: string, sha256?: string): unknown | null | undefined => { if (!MEMBER_KEY.test(key)) return undefined; const idx = memberIndexFor(text, header, sha256); if (!idx) return undefined; const span = idx.spans.get(key); if (span === undefined) return null; if (text.charCodeAt(span[0]) !== 123) return undefined; try { return JSON.parse(text.slice(span[0], span[1])); } catch { return undefined; } };

// ---- public snapshot view: sealed-only, pinned once per LINE event ----
export interface PublicSnapshotView { readonly runId: string | null; readonly sealRunId?: string; readonly sealSha256?: string; readonly kind: "snapshot" | "invalid"; readonly integrity: "sealed" | "invalid"; json<T>(logicalKeys: string[]): Promise<T | null>; text(logicalKeys: string[]): Promise<string | null>; hasSealedObject?(logicalKey: string): boolean; sealedDigest?(logicalKey: string): Digest | undefined }
const pinned = new WeakMap<StorageEnv, { pending?: Promise<PublicSnapshotView> }>();
export const hasSealedManifestObject = (view: PublicSnapshotView, key: string): boolean => typeof view.hasSealedObject === "function" && view.hasSealedObject(key);
export const invalidView = (): PublicSnapshotView => Object.freeze({ runId: null, kind: "invalid", integrity: "invalid", hasSealedObject: () => false, json: async <T>() => null as T | null, text: async () => null });
export const scopePublicSnapshot = <T extends StorageEnv>(env: T): T => { const scoped = { ...env }; pinned.set(scoped, {}); return scoped; };
export const pinPublicSnapshot = (env: StorageEnv): Promise<PublicSnapshotView> => { const s = pinned.get(env); return s ? (s.pending ??= readPublicSnapshot(env)) : readPublicSnapshot(env); };
async function readPublicSnapshot(env: StorageEnv): Promise<PublicSnapshotView> {
  const text = await env.PUBLIC_CACHE.get("snapshot:current", "text"); if (typeof text !== "string" || text.length > 2048) return invalidView();
  try {
    const kv = (k: string) => env.PUBLIC_CACHE.get(k, "text"), verified = await readSealedSnapshot(text, kv), lazyBodies = new Map<string, Promise<string | null>>();
    const body = async (key: string): Promise<string | undefined> => {
      const sealed = verified.objects.get(key); if (sealed !== undefined) return sealed; const d = verified.lazy.get(key); if (!d) return undefined;
      let p = lazyBodies.get(key); if (!p) { const hit = VERIFIED_LAZY.get(d.sha256)?.val; p = hit && hit.utf8Bytes === d.utf8_bytes ? Promise.resolve(hit.body) : readLazySealedObject(d, kv).then(b => { if (b !== null) lruPut(VERIFIED_LAZY, d.sha256, { body: b, utf8Bytes: d.utf8_bytes }, b.length); return b; }); lazyBodies.set(key, p); }
      return (await p) ?? undefined;
    };
    return Object.freeze<PublicSnapshotView>({ runId: verified.coreRunId, sealRunId: verified.pointer.run_id, sealSha256: verified.pointer.seal_sha256, kind: "snapshot", integrity: "sealed", hasSealedObject: key => verified.objects.has(key) || verified.lazy.has(key),
      sealedDigest: key => verified.lazy.get(key), async text(keys) { for (const k of keys) { const b = await body(k); if (b !== undefined) return b; } return null; },
      async json<T>(keys: string[]) { for (const k of keys) { const b = await body(k); if (b !== undefined) try { return JSON.parse(b) as T; } catch { return null; } } return null; } });
  } catch { return invalidView(); }
}
