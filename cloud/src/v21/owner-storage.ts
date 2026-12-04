import { decryptTenantJson, encryptTenantJson, tenantDataEncryptionKey } from "../security";
import { tenantWriteEpoch, type StorageEnv } from "../storage";
interface EncryptedOwnerTarget { lineUserId: string; pairedAt: string }
export interface OwnerPushTarget { tenantId: string; lineUserId: string; pairedAt: string }
const OWNER_POINTER_KEY = "v21:owner-line:tenant", TENANT_ID_RE = /^[A-Za-z0-9_-]{43}$/, LINE_USER_ID_RE = /^U[0-9a-f]{32}$/i;
const targetKey = (tenantId: string, epoch: string) => `tenant:${tenantId}:${epoch}:v21:owner-line:push-target`;
export async function storeOwnerPairing(env: StorageEnv, tenantId: string, lineUserId: string): Promise<void> {
  if (!TENANT_ID_RE.test(tenantId) || !LINE_USER_ID_RE.test(lineUserId)) throw new Error("V21_OWNER_PAIRING_INPUT_INVALID");
  const existing = await env.TENANT_PRIVATE_CACHE.get(OWNER_POINTER_KEY); if (existing && existing !== tenantId) throw new Error("V21_OWNER_ALREADY_PAIRED");
  const epoch = await tenantWriteEpoch(env, tenantId), key = targetKey(tenantId, epoch);
  await env.TENANT_PRIVATE_CACHE.put(key, await encryptTenantJson(tenantId, { lineUserId, pairedAt: new Date().toISOString() } satisfies EncryptedOwnerTarget, tenantDataEncryptionKey(env)));
  const abortIfChanged = async (delPtr: boolean) => { if ((await tenantWriteEpoch(env, tenantId)) !== epoch) { await env.TENANT_PRIVATE_CACHE.delete(key); if (delPtr) await env.TENANT_PRIVATE_CACHE.delete(OWNER_POINTER_KEY); throw new Error("V21_OWNER_PAIRING_EPOCH_CHANGED"); } };
  await abortIfChanged(false); await env.TENANT_PRIVATE_CACHE.put(OWNER_POINTER_KEY, tenantId); await abortIfChanged(true);
}
export async function getOwnerPushTarget(env: StorageEnv): Promise<OwnerPushTarget | null> {
  const tenantId = (await env.TENANT_PRIVATE_CACHE.get(OWNER_POINTER_KEY))?.trim() ?? ""; if (!TENANT_ID_RE.test(tenantId)) return null;
  const encrypted = await env.TENANT_PRIVATE_CACHE.get(targetKey(tenantId, await tenantWriteEpoch(env, tenantId))); if (!encrypted) return null;
  const target = await decryptTenantJson<EncryptedOwnerTarget>(tenantId, encrypted, tenantDataEncryptionKey(env));
  return target && LINE_USER_ID_RE.test(target.lineUserId) && Number.isFinite(Date.parse(target.pairedAt)) ? { tenantId, lineUserId: target.lineUserId, pairedAt: target.pairedAt } : null;
}
export const isOwnerTenant = async (env: StorageEnv, tenantId: string): Promise<boolean> => TENANT_ID_RE.test(tenantId) && (await getOwnerPushTarget(env))?.tenantId === tenantId;
export async function removeOwnerPairing(env: StorageEnv, tenantId: string): Promise<boolean> {
  if (((await env.TENANT_PRIVATE_CACHE.get(OWNER_POINTER_KEY))?.trim() ?? "") !== tenantId) return false;
  const epoch = await tenantWriteEpoch(env, tenantId); await env.TENANT_PRIVATE_CACHE.delete(OWNER_POINTER_KEY); await env.TENANT_PRIVATE_CACHE.delete(targetKey(tenantId, epoch));
  return true;
}
export const ownerPairingStatus = async (env: StorageEnv): Promise<boolean> => (await getOwnerPushTarget(env)) !== null;
