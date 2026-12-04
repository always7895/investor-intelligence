export interface SecurityEnv { TENANT_HASH_SECRET?: string; TENANT_DATA_ENCRYPTION_KEY?: string; TENANT_HMAC_SECRET?: string; TENANT_ENCRYPTION_KEY?: string; LINE_ACCESS_MODE?: string; LINE_ALLOWED_TENANT_HASHES?: string }
export type LineAccessMode = "disabled" | "allowlist";
export interface LineSourceIdentity { type: "user" | "group" | "room"; userId?: string; groupId?: string; roomId?: string }
const encoder = new TextEncoder(), decoder = new TextDecoder();
function bytesToBase64Url(value: ArrayBuffer | Uint8Array): string {
  const bytes = value instanceof Uint8Array ? value : new Uint8Array(value); let binary = "";
  for (let i = 0; i < bytes.length; i += 0x8000) binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
}
function base64UrlToBytes(value: string): Uint8Array<ArrayBuffer> {
  const n = value.replace(/-/g, "+").replace(/_/g, "/"), bin = atob(n + "=".repeat((4 - (n.length % 4)) % 4)), out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i); return out;
}
const hmacSign = async (secret: string, data: string) => crypto.subtle.sign("HMAC", await crypto.subtle.importKey("raw", encoder.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]), encoder.encode(data));
const reqVal = (v: string | undefined, err: string): string => { if (!v) throw new Error(err); return v; };
export function timingSafeEqual(left: string, right: string): boolean {
  const a = encoder.encode(left), b = encoder.encode(right); if (a.length !== b.length) return false;
  let diff = 0; for (let i = 0; i < a.length; i++) diff |= a[i]! ^ b[i]!; return diff === 0;
}
export const tenantHashSecret = (env: SecurityEnv): string => reqVal(env.TENANT_HASH_SECRET ?? env.TENANT_HMAC_SECRET ?? "", "TENANT_HASH_SECRET is not configured");
export const tenantDataEncryptionKey = (env: SecurityEnv): string => reqVal(env.TENANT_DATA_ENCRYPTION_KEY ?? env.TENANT_ENCRYPTION_KEY ?? "", "TENANT_DATA_ENCRYPTION_KEY is not configured");
export const tenantSecretsConfigured = (env: SecurityEnv): boolean => Boolean((env.TENANT_HASH_SECRET ?? env.TENANT_HMAC_SECRET ?? "").trim() && (env.TENANT_DATA_ENCRYPTION_KEY ?? env.TENANT_ENCRYPTION_KEY ?? "").trim());
export const lineAccessMode = (env: SecurityEnv): LineAccessMode => (env.LINE_ACCESS_MODE ?? "disabled").trim().toLowerCase() === "allowlist" ? "allowlist" : "disabled";
export const lineAccessAllowed = (env: SecurityEnv, tenantId: string, chatType: LineSourceIdentity["type"]): boolean =>
  lineAccessMode(env) === "allowlist" && chatType === "user" && new Set((env.LINE_ALLOWED_TENANT_HASHES ?? "").split(",").map(s => s.trim()).filter(s => /^[A-Za-z0-9_-]{20,64}$/.test(s))).has(tenantId);
export async function verifyLineSignature(rawBody: string, signature: string | null, channelSecret: string): Promise<boolean> {
  if (!signature || !channelSecret) return false;
  const b64 = bytesToBase64Url(await hmacSign(channelSecret, rawBody)).replace(/-/g, "+").replace(/_/g, "/");
  return timingSafeEqual(`${b64}${"=".repeat((4 - (b64.length % 4)) % 4)}`, signature);
}
export const hashOpaqueId = async (value: string): Promise<string> => bytesToBase64Url(await crypto.subtle.digest("SHA-256", encoder.encode(value))).slice(0, 43);
export const deriveTenantId = async (source: LineSourceIdentity, secret: string): Promise<string> =>
  bytesToBase64Url(await hmacSign(reqVal(secret, "TENANT_HASH_SECRET is not configured"), [source.type, source.userId ?? "", source.groupId ?? "", source.roomId ?? ""].join("|"))).slice(0, 43);
const encryptionKey = async (secret: string, tenantId: string): Promise<CryptoKey> =>
  crypto.subtle.importKey("raw", await hmacSign(reqVal(secret, "TENANT_DATA_ENCRYPTION_KEY is not configured"), `tenant-data-key|${tenantId}`), { name: "AES-GCM" }, false, ["encrypt", "decrypt"]);
export async function encryptTenantJson(tenantId: string, value: unknown, secret: string): Promise<string> {
  const key = await encryptionKey(secret, tenantId), iv = crypto.getRandomValues(new Uint8Array(12));
  const ct = await crypto.subtle.encrypt({ name: "AES-GCM", iv, additionalData: encoder.encode(tenantId) }, key, encoder.encode(JSON.stringify(value)));
  return JSON.stringify({ v: 1, iv: bytesToBase64Url(iv), ciphertext: bytesToBase64Url(ct) });
}
export async function decryptTenantJson<T>(tenantId: string, envelope: string, secret: string): Promise<T | null> {
  let p: { v?: number; iv?: string; ciphertext?: string }; try { p = JSON.parse(envelope); } catch { return null; }
  if (p.v !== 1 || !p.iv || !p.ciphertext) return null;
  try {
    const pt = await crypto.subtle.decrypt({ name: "AES-GCM", iv: base64UrlToBytes(p.iv), additionalData: encoder.encode(tenantId) }, await encryptionKey(secret, tenantId), base64UrlToBytes(p.ciphertext));
    return JSON.parse(decoder.decode(pt)) as T;
  } catch { return null; }
}
export const randomReference = (length = 8): string => { const a = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"; return Array.from(crypto.getRandomValues(new Uint8Array(length)), v => a[v % a.length]).join(""); };
