import type { StorageEnv } from "../storage";
import { withAlphaVantageOwnerOnly } from "./alpha-vantage-viewer";
import { knownVerifiedLazy, rememberVerifiedLazy } from "./sealed-slice";
import { readLazySealedObject, readSealedSnapshot, SNAPSHOT_RUN_RE, SNAPSHOT_SEAL_KEY } from "./snapshot-seal";
import { hasOwn, isRecord } from "./shared-kit";
export { clearVerifiedLazyBodies } from "./sealed-slice";
export interface PublicSnapshotView {
  readonly runId: string | null; readonly sealRunId?: string; readonly sealSha256?: string; readonly kind: "snapshot" | "legacy" | "invalid"; readonly integrity: "sealed" | "legacy" | "invalid";
  json<T>(logicalKeys: string[]): Promise<T | null>; text(logicalKeys: string[]): Promise<string | null>; hasSealedObject?(logicalKey: string): boolean;
  sealedDigest?(logicalKey: string): { readonly sha256: string; readonly utf8_bytes: number } | undefined; withheldOptionKey?(key: string): Promise<boolean>;
}
const verifiedViews = new WeakSet<PublicSnapshotView>(), questionViews = new WeakMap<StorageEnv, { pending?: Promise<PublicSnapshotView> }>(), NON_OWNER_VIEWER = Symbol("v213.publicSnapshot.nonOwnerViewer");
const validRun = (v: unknown): v is string => typeof v === "string" && /^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/.test(v);
export const hasSealedManifestObject = (view: PublicSnapshotView, key: string): boolean => typeof view.hasSealedObject === "function" && view.hasSealedObject(key);
export const hasVerifiedSnapshotCustody = (view: PublicSnapshotView, key: string): boolean => verifiedViews.has(view) && view.kind === "snapshot" && view.integrity === "sealed" && hasSealedManifestObject(view, key);
const invalidView = (): PublicSnapshotView => Object.freeze({ runId: null, kind: "invalid", integrity: "invalid", hasSealedObject: () => false, json: async <T>() => null as T | null, text: async () => null });
export function scopePublicSnapshot<T extends StorageEnv>(env: T, viewer: "owner" | "friend" = "owner"): T {
  const scoped = { ...env }; if (viewer === "friend") (scoped as unknown as Record<symbol, unknown>)[NON_OWNER_VIEWER] = true; questionViews.set(scoped, {}); return scoped;
}
async function readViewerSnapshot(env: StorageEnv): Promise<PublicSnapshotView> {
  const view = await readPublicSnapshot(env), selected = (env as unknown as Record<symbol, unknown>)[NON_OWNER_VIEWER] === true ? withAlphaVantageOwnerOnly(view) : view;
  if (view.kind === "snapshot" && view.integrity === "sealed") verifiedViews.add(selected); return selected;
}
export const pinPublicSnapshot = (env: StorageEnv): Promise<PublicSnapshotView> => { const s = questionViews.get(env); return s ? (s.pending ??= readViewerSnapshot(env)) : readViewerSnapshot(env); };
async function readPublicSnapshot(env: StorageEnv): Promise<PublicSnapshotView> {
  const text = await env.PUBLIC_CACHE.get("snapshot:current", "text"); if (text !== null && (typeof text !== "string" || text.length > 2048)) return invalidView();
  let runId: string | null = null;
  if (text !== null) {
    let raw: unknown; try { raw = JSON.parse(text); } catch { raw = undefined; }
    if (isRecord(raw) && hasOwn(raw, "schema_version")) {
      try {
        const verified = await readSealedSnapshot(text, k => env.PUBLIC_CACHE.get(k, "text")), lazyBodies = new Map<string, Promise<string | null>>();
        const sealedBody = async (key: string): Promise<string | undefined> => {
          const body = verified.objects.get(key); if (body !== undefined) return body; const d = verified.lazy.get(key); if (!d) return undefined;
          let p = lazyBodies.get(key);
          if (!p) { const k = knownVerifiedLazy(d.sha256, d.utf8_bytes); p = k !== undefined ? Promise.resolve(k) : readLazySealedObject(d, bk => env.PUBLIC_CACHE.get(bk, "text")).then(b => { if (b !== null) rememberVerifiedLazy(d.sha256, d.utf8_bytes, b); return b; }); lazyBodies.set(key, p); }
          return (await p) ?? undefined;
        };
        return Object.freeze<PublicSnapshotView>({
          runId: verified.coreRunId, sealRunId: verified.pointer.run_id, sealSha256: verified.pointer.seal_sha256, kind: "snapshot", integrity: "sealed",
          hasSealedObject: key => verified.objects.has(key) || verified.lazy.has(key), sealedDigest: key => verified.lazy.get(key),
          async text(keys) { for (const k of keys) { const b = await sealedBody(k); if (b !== undefined) return b; } return null; },
          async json<T>(keys: string[]) { for (const k of keys) { const b = await sealedBody(k); if (b !== undefined) try { return JSON.parse(b) as T; } catch { return null; } } return null; },
        });
      } catch { return invalidView(); }
    }
    if (raw === undefined) { if (!validRun(text.trim())) return invalidView(); runId = text.trim(); }
    else {
      if (!isRecord(raw) || (text.match(/"(?:[^"\\]|\\.)*"\s*:/g) ?? []).length !== Object.keys(raw).length || Object.keys(raw).some(k => k !== "run_id" && k !== "runId")) return invalidView();
      const p = hasOwn(raw, "run_id"), l = hasOwn(raw, "runId"), sel = p ? raw.run_id : l ? raw.runId : undefined;
      if ((p && l && raw.run_id !== raw.runId) || !validRun(sel)) return invalidView(); runId = sel;
    }
    if (SNAPSHOT_RUN_RE.test(runId)) return invalidView();
    for (const k of [SNAPSHOT_SEAL_KEY, "v213:activation-claim"]) if (await env.PUBLIC_CACHE.get(`snapshot:${runId}:${k}`, "text") !== null) return invalidView();
  }
  const first = async <T>(ks: string[], type: "json" | "text") => { for (const k of ks) { const v = await env.PUBLIC_CACHE.get(runId === null ? k : `snapshot:${runId}:${k}`, type as "text"); if (v !== null) return v as T; } return null; };
  return Object.freeze<PublicSnapshotView>({ runId, kind: runId === null ? "legacy" : "snapshot", integrity: "legacy", hasSealedObject: () => false, json: <T>(ks: string[]) => first<T>(ks, "json"), text: ks => first<string>(ks, "text") });
}
export const publicJson = async <T>(env: StorageEnv, logicalKeys: string[]): Promise<T | null> => (await pinPublicSnapshot(env)).json<T>(logicalKeys);
export const publicText = async (env: StorageEnv, logicalKeys: string[]): Promise<string | null> => (await pinPublicSnapshot(env)).text(logicalKeys);