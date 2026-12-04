import { decryptTenantJson, encryptTenantJson, tenantDataEncryptionKey, type SecurityEnv } from "./security";
import { pinPublicSnapshot } from "./v213/public-snapshot";
import { envBool, numClamp, toHex } from "./v213/shared-kit";
export interface StorageEnv extends SecurityEnv { PUBLIC_CACHE: KVNamespace; TENANT_PRIVATE_CACHE: KVNamespace; EPHEMERAL_SECURITY_CACHE: KVNamespace; MEMORY_FEATURE_AVAILABLE?: string; PRIVATE_MEMORY_MAX_TTL_SECONDS?: string; JOB_RESULT_TTL_SECONDS?: string; TENANT_DELETION_EPOCH_TTL_SECONDS?: string }
export interface ConversationMessage { role: "user" | "assistant"; content: string; timestamp: string }
export interface JobRecord { status: "pending" | "complete" | "error"; createdAt: string; completedAt?: string; result?: string; errorCode?: string }
const EPOCH_RE = /^(?:0|[0-9a-f]{32})$/;
const memoryTtl = (e: StorageEnv) => numClamp(e.PRIVATE_MEMORY_MAX_TTL_SECONDS, 86400, 60, 86400), jobTtl = (e: StorageEnv) => numClamp(e.JOB_RESULT_TTL_SECONDS, 3600, 300, 86400), deletionEpochTtl = (e: StorageEnv) => numClamp(e.TENANT_DELETION_EPOCH_TTL_SECONDS, 86400, 86400, 172800);
const epochKey = (t: string) => `tenant-delete-epoch:${t}`, tKey = (t: string, ep: string, suf: string) => `tenant:${t}:${ep}:${suf}`;
export const memoryFeatureAvailable = (env: StorageEnv) => envBool(env.MEMORY_FEATURE_AVAILABLE, false);
export const publicJson = async <T>(env: StorageEnv, keys: string[]): Promise<T | null> => (await pinPublicSnapshot(env)).json<T>(keys);
export const publicText = async (env: StorageEnv, keys: string[]): Promise<string | null> => (await pinPublicSnapshot(env)).text(keys);
export async function tenantWriteEpoch(env: StorageEnv, tenantId: string): Promise<string> {
  const value = (await env.EPHEMERAL_SECURITY_CACHE.get(epochKey(tenantId)))?.trim() || "0";
  if (!EPOCH_RE.test(value)) throw new Error("TENANT_WRITE_EPOCH_INVALID");
  return value;
}
const memAtEpoch = async (env: StorageEnv, tenantId: string, ep: string) => memoryFeatureAvailable(env) && (await env.TENANT_PRIVATE_CACHE.get(tKey(tenantId, ep, "memory:enabled"))) === "1";
export const memoryEnabled = async (env: StorageEnv, tenantId: string) => memAtEpoch(env, tenantId, await tenantWriteEpoch(env, tenantId));
export async function setMemoryEnabled(env: StorageEnv, tenantId: string, enabled: boolean): Promise<void> {
  const ep = await tenantWriteEpoch(env, tenantId), key = tKey(tenantId, ep, "memory:enabled");
  if (!memoryFeatureAvailable(env) || !enabled) { await env.TENANT_PRIVATE_CACHE.delete(key); await env.TENANT_PRIVATE_CACHE.delete(tKey(tenantId, ep, "conversation")); return; }
  await env.TENANT_PRIVATE_CACHE.put(key, "1", { expirationTtl: memoryTtl(env) });
}
export async function conversation(env: StorageEnv, tenantId: string): Promise<ConversationMessage[]> {
  const ep = await tenantWriteEpoch(env, tenantId);
  if (!(await memAtEpoch(env, tenantId, ep))) return [];
  const enc = await env.TENANT_PRIVATE_CACHE.get(tKey(tenantId, ep, "conversation"));
  if (!enc) return [];
  const val = await decryptTenantJson<ConversationMessage[]>(tenantId, enc, tenantDataEncryptionKey(env));
  return Array.isArray(val) ? val.slice(-8) : [];
}
async function putEpochGuarded(env: StorageEnv, tenantId: string, suffix: string, payload: unknown, ttlSec: number, expectedEpoch?: string): Promise<boolean> {
  const ep = expectedEpoch ?? (await tenantWriteEpoch(env, tenantId));
  if ((await tenantWriteEpoch(env, tenantId)) !== ep) return false;
  const key = tKey(tenantId, ep, suffix);
  await env.TENANT_PRIVATE_CACHE.put(key, await encryptTenantJson(tenantId, payload, tenantDataEncryptionKey(env)), { expirationTtl: ttlSec });
  if ((await tenantWriteEpoch(env, tenantId)) !== ep) { await env.TENANT_PRIVATE_CACHE.delete(key); return false; }
  return true;
}
export async function saveConversation(env: StorageEnv, tenantId: string, messages: ConversationMessage[], expectedEpoch?: string): Promise<boolean> {
  const ep = expectedEpoch ?? (await tenantWriteEpoch(env, tenantId));
  return (await memAtEpoch(env, tenantId, ep)) ? putEpochGuarded(env, tenantId, "conversation", messages.slice(-8), memoryTtl(env), ep) : false;
}
export const clearConversation = async (env: StorageEnv, tenantId: string): Promise<void> => { await env.TENANT_PRIVATE_CACHE.delete(tKey(tenantId, await tenantWriteEpoch(env, tenantId), "conversation")); };
export const putJob = (env: StorageEnv, tenantId: string, referenceId: string, record: JobRecord, expectedEpoch?: string) => putEpochGuarded(env, tenantId, `job:${referenceId}`, record, jobTtl(env), expectedEpoch);
export async function getJob(env: StorageEnv, tenantId: string, referenceId: string): Promise<JobRecord | null> {
  const enc = await env.TENANT_PRIVATE_CACHE.get(tKey(tenantId, await tenantWriteEpoch(env, tenantId), `job:${referenceId}`));
  return enc ? decryptTenantJson<JobRecord>(tenantId, enc, tenantDataEncryptionKey(env)) : null;
}
export async function deleteTenantData(env: StorageEnv, tenantId: string): Promise<number> {
  await env.EPHEMERAL_SECURITY_CACHE.put(epochKey(tenantId), toHex(crypto.getRandomValues(new Uint8Array(16))), { expirationTtl: deletionEpochTtl(env) });
  const prefix = `tenant:${tenantId}:`, names: string[] = [];
  for (let cursor: string | undefined; ;) { const p = await env.TENANT_PRIVATE_CACHE.list({ prefix, cursor }); names.push(...p.keys.map(k => k.name)); if (p.list_complete) break; cursor = p.cursor; }
  for (const name of names) await env.TENANT_PRIVATE_CACHE.delete(name);
  return names.length;
}
export async function snapshotStatus(env: StorageEnv): Promise<Record<string, unknown>> { const { runId } = await pinPublicSnapshot(env); return { promoted_snapshot: runId, has_snapshot: Boolean(runId) }; }
