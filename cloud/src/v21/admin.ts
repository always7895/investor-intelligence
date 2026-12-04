import { hashOpaqueId, timingSafeEqual } from "../security";
import { type StorageEnv } from "../storage";
import { HEX64_RE, hasExactKeys, hmacSha256Hex, isRecord, numClamp, parseJson, sha256Hex, utf8Bytes } from "../v213/shared-kit";
import { parseV21Top20, type V21Top20Record } from "./top20";
export interface V21AdminEnv extends StorageEnv { V21_SYNC_HMAC_SECRET?: string; V21_MAX_SYNC_BODY_BYTES?: string; V21_MAX_SYNC_AGE_SECONDS?: string }
export interface V21SignedAdminRequest { body: string; timestamp: number; nonce: string; maxAgeSeconds: number }
const RUN_ID_RE = /^\d{8}T\d{6}Z-[0-9a-f]{12}$/, REQUIRED_REPORT_MARKERS = ["<!-- line-public-eligible: true -->", "<!-- provider-scope: public_only -->", "<!-- owner-watchlist-inherited: false -->", "<!-- scoring-version: serenity-first-v2.1.0 -->"];
const FORBIDDEN_PUBLIC_KEYS = new Set(["account", "account_id", "portfolio", "position", "positions", "holding", "holdings", "cost_basis", "pnl", "line_user_id", "raw_user_id", "tenant_id", "conversation", "private_message", "brokerage", "ibkr", "secret", "token"]);
function rejectPrivateKeys(value: unknown, path = "$"): void {
  if (Array.isArray(value)) { value.forEach((e, i) => rejectPrivateKeys(e, `${path}[${i}]`)); return; }
  if (isRecord(value)) for (const [k, child] of Object.entries(value)) { const norm = k.toLowerCase(); if (FORBIDDEN_PUBLIC_KEYS.has(norm) && !(path === "$.inventory.topic_counts" && norm === "positions")) throw new Error("V21_PUBLIC_SNAPSHOT_PRIVATE_FIELD"); rejectPrivateKeys(child, `${path}.${k}`); }
}
function parseJsonObject(text: string, label: string): Record<string, unknown> {
  let v: unknown; try { v = JSON.parse(text); } catch { throw new Error(`V21_${label}_JSON_INVALID`); }
  if (!isRecord(v)) throw new Error(`V21_${label}_OBJECT_REQUIRED`); rejectPrivateKeys(v); return v;
}
const derivedScores = (top20: V21Top20Record[]) => top20.map(i => ({ rank: i.rank, ticker: i.ticker, name: i.name, total_score: i.serenity_score, data_quality: i.data_quality, rating: i.rating, category: i.category, source_count: i.source_count, evidence_count: i.evidence_count, scoring_version: i.scoring_version, line_public_eligible: true, provider_scope: "public_only", owner_watchlist_inherited: false }));
function derivedSourceViews(top20: V21Top20Record[]): Array<Record<string, unknown>> {
  const seen = new Set<string>(), out: Array<Record<string, unknown>> = [];
  for (const item of top20) for (const ev of item.evidence) {
    if (seen.has(ev.url)) continue; seen.add(ev.url);
    out.push({ author: ev.source_id, title: ev.title, summary: `Public evidence for ${item.ticker}`, url: ev.url, published_at: ev.as_of, source_id: ev.source_id, tier: ev.tier, claim_type: ev.claim_type, line_public_eligible: true, provider_scope: "public_only", owner_watchlist_inherited: false });
    if (out.length >= 60) return out;
  }
  return out;
}
export async function authenticateV21AdminRequest(request: Request, env: V21AdminEnv): Promise<string> {
  const signed = await verifyV21AdminSignature(request, env), replayKey = `v21:sync-nonce:${await hashOpaqueId(signed.nonce)}`;
  if (await env.EPHEMERAL_SECURITY_CACHE.get(replayKey)) throw new Error("V21_SYNC_REPLAY");
  await env.EPHEMERAL_SECURITY_CACHE.put(replayKey, "used", { expirationTtl: signed.maxAgeSeconds * 2 }); return signed.body;
}
export async function verifyV21AdminSignature(request: Request, env: V21AdminEnv, purpose = ""): Promise<V21SignedAdminRequest> {
  const hmacKey = (env.V21_SYNC_HMAC_SECRET ?? "").trim(); if (hmacKey.length < 32) throw new Error("V21_SYNC_KEY_NOT_CONFIGURED");
  const ts = request.headers.get("x-ii-v21-timestamp") ?? "", nonce = request.headers.get("x-ii-v21-nonce") ?? "", sig = request.headers.get("x-ii-v21-signature") ?? "";
  if (!/^\d{10}$/.test(ts) || !/^[0-9a-f]{32}$/.test(nonce) || !HEX64_RE.test(sig)) throw new Error("V21_SYNC_AUTH_INVALID");
  const maxAge = numClamp(env.V21_MAX_SYNC_AGE_SECONDS, 300, 60, 900, true); if (Math.abs(Math.floor(Date.now() / 1000) - Number(ts)) > maxAge) throw new Error("V21_SYNC_REQUEST_STALE");
  const body = await request.text(); if (utf8Bytes(body) > numClamp(env.V21_MAX_SYNC_BODY_BYTES, 5_000_000, 4096, 5_000_000, true)) throw new Error("V21_SYNC_BODY_TOO_LARGE");
  if (purpose && !/^[a-z0-9][a-z0-9-]{2,63}$/.test(purpose)) throw new Error("V21_SYNC_PURPOSE_INVALID");
  if (!timingSafeEqual(await hmacSha256Hex(hmacKey, `${purpose ? `${purpose}\n` : ""}${ts}.${nonce}.${body}`), sig)) throw new Error("V21_SYNC_SIGNATURE_INVALID");
  return { body, timestamp: Number(ts), nonce, maxAgeSeconds: maxAge };
}
export async function ingestV21PublicSnapshot(body: string, env: V21AdminEnv): Promise<{ run_id: string; object_count: number }> {
  const raw = parseJsonObject(body, "SNAPSHOT_ENVELOPE");
  if (!hasExactKeys(raw, ["schema_version", "run_id", "generated_at", "public_data_as_of", "payloads", "sha256"])) throw new Error("V21_SNAPSHOT_ENVELOPE_KEYS_INVALID");
  if (raw.schema_version !== 1 || typeof raw.run_id !== "string" || !RUN_ID_RE.test(raw.run_id) || typeof raw.generated_at !== "string" || !Number.isFinite(Date.parse(raw.generated_at))
    || typeof raw.public_data_as_of !== "string" || !Number.isFinite(Date.parse(raw.public_data_as_of)) || !isRecord(raw.payloads) || !isRecord(raw.sha256)) throw new Error("V21_SNAPSHOT_ENVELOPE_INVALID");
  const genAt = Date.parse(raw.generated_at), asOf = Date.parse(raw.public_data_as_of); if (genAt > Date.now() + 300_000 || asOf > genAt + 300_000) throw new Error("V21_SNAPSHOT_TIMESTAMP_INVALID");
  const payloads = raw.payloads, digests = raw.sha256, names = ["top20_json", "source_plan_json", "report_text"];
  if (!hasExactKeys(payloads, names) || !hasExactKeys(digests, names)) throw new Error("V21_SNAPSHOT_PAYLOAD_KEYS_INVALID");
  for (const name of names) {
    if (typeof payloads[name] !== "string" || typeof digests[name] !== "string" || !HEX64_RE.test(String(digests[name]))) throw new Error("V21_SNAPSHOT_PAYLOAD_TYPE_INVALID");
    if (!timingSafeEqual(await sha256Hex(String(payloads[name])), String(digests[name]))) throw new Error(`V21_SNAPSHOT_DIGEST_MISMATCH_${name.toUpperCase()}`);
  }
  const topRaw = parseJson(String(payloads.top20_json)); if (topRaw === null && String(payloads.top20_json).trim() !== "null") throw new Error("V21_TOP20_JSON_INVALID");
  rejectPrivateKeys(topRaw); const top20 = parseV21Top20(topRaw); if (!top20) throw new Error("V21_TOP20_SCHEMA_INVALID");
  const plan = parseJsonObject(String(payloads.source_plan_json), "SOURCE_PLAN"), inv = plan.inventory as Record<string, unknown> | undefined;
  if (plan.schema_version !== 1 || plan.catalog_count !== 101 || plan.automatic_activation !== false || plan.owner_watchlist_inherited !== false || plan.provider_scope !== "public_only" || plan.line_public_eligible !== true || !inv || inv.runtime_enabled_count !== 0 || inv.source_count !== 101) throw new Error("V21_SOURCE_PLAN_INVALID");
  const report = String(payloads.report_text); if (report.length < 200 || report.length > 200_000 || REQUIRED_REPORT_MARKERS.some(m => !report.includes(m))) throw new Error("V21_REPORT_ATTESTATION_INVALID");
  const prefix = `snapshot:${raw.run_id}:`, objects: Array<[string, string]> = [
    ["v21:top20:latest", JSON.stringify(top20)], ["scores:latest", JSON.stringify(derivedScores(top20))], ["source_views:latest", JSON.stringify(derivedSourceViews(top20))],
    ["source_plan:latest", JSON.stringify(plan)], ["reports:latest", report], ["reports:morning:latest", report], ["reports:evening:latest", report], ["last_successful_pipeline_timestamp", raw.public_data_as_of],
  ];
  for (const [k, v] of objects) await env.PUBLIC_CACHE.put(`${prefix}${k}`, v, { expirationTtl: 259200 });
  await env.PUBLIC_CACHE.put("snapshot:current", JSON.stringify({ schema_version: 1, run_id: raw.run_id, public_data_as_of: raw.public_data_as_of, promoted_at: new Date().toISOString(), provider_scope: "public_only", owner_watchlist_inherited: false }));
  return { run_id: raw.run_id, object_count: objects.length };
}