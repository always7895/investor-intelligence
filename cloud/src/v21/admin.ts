import { hashOpaqueId, timingSafeEqual } from "../security";
import { type StorageEnv } from "../storage";
import { HEX64_RE, hmacSha256Hex, numClamp, utf8Bytes } from "../v213/shared-kit";
export interface V21AdminEnv extends StorageEnv { V21_SYNC_HMAC_SECRET?: string; V21_MAX_SYNC_BODY_BYTES?: string; V21_MAX_SYNC_AGE_SECONDS?: string }
export async function authenticateV21AdminRequest(request: Request, env: V21AdminEnv): Promise<string> {
  const hmacKey = (env.V21_SYNC_HMAC_SECRET ?? "").trim(); if (hmacKey.length < 32) throw new Error("V21_SYNC_KEY_NOT_CONFIGURED");
  const ts = request.headers.get("x-ii-v21-timestamp") ?? "", nonce = request.headers.get("x-ii-v21-nonce") ?? "", sig = request.headers.get("x-ii-v21-signature") ?? "";
  if (!/^\d{10}$/.test(ts) || !/^[0-9a-f]{32}$/.test(nonce) || !HEX64_RE.test(sig)) throw new Error("V21_SYNC_AUTH_INVALID");
  const maxAge = numClamp(env.V21_MAX_SYNC_AGE_SECONDS, 300, 60, 900, true); if (Math.abs(Math.floor(Date.now() / 1000) - Number(ts)) > maxAge) throw new Error("V21_SYNC_REQUEST_STALE");
  const body = await request.text(); if (utf8Bytes(body) > numClamp(env.V21_MAX_SYNC_BODY_BYTES, 5_000_000, 4096, 5_000_000, true)) throw new Error("V21_SYNC_BODY_TOO_LARGE");
  if (!timingSafeEqual(await hmacSha256Hex(hmacKey, `${ts}.${nonce}.${body}`), sig)) throw new Error("V21_SYNC_SIGNATURE_INVALID");
  const replayKey = `v21:sync-nonce:${await hashOpaqueId(nonce)}`; if (await env.EPHEMERAL_SECURITY_CACHE.get(replayKey)) throw new Error("V21_SYNC_REPLAY");
  await env.EPHEMERAL_SECURITY_CACHE.put(replayKey, "used", { expirationTtl: maxAge * 2 }); return body;
}
