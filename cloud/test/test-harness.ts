/// <reference types="node" />
// Shared offline fixtures: fake KV + Durable Objects, LINE webhook signing, and a minimal sealed snapshot built on the real kv-cycle1 SEC report.
import { createHmac } from "node:crypto";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { beforeEach } from "vitest";
import { clearVerifiedLazyBodies } from "../src/v213/snapshot-seal";
import { sha256Hex } from "../src/v213/shared-kit";
import { V213BroadcastDedupe, V213FriendQaGate } from "../src/v213/v342-line";

beforeEach(() => clearVerifiedLazyBodies());
export type Doc = Record<string, any>;

// ---- storage fakes ----
export class MemoryKv {
  values = new Map<string, string>(); writes = 0;
  async get(k: string, type?: string) { const v = this.values.get(k); return v === undefined ? null : type === "json" ? JSON.parse(v) : v; }
  async put(k: string, v: string) { this.writes++; this.values.set(k, v); }
  async delete(k: string) { this.writes++; this.values.delete(k); }
  async list({ prefix = "" }: { prefix?: string } = {}) { return { keys: [...this.values.keys()].filter(k => k.startsWith(prefix)).map(name => ({ name })), list_complete: true }; }
}
export const asKv = (m: MemoryKv) => m as unknown as KVNamespace;
/** In-memory Durable Object namespace running the real class against a Map-backed transactional storage. */
export const doNamespace = (Cls: new (state: DurableObjectState) => { fetch(r: Request): Promise<Response> }) => {
  const objects = new Map<string, { obj: { fetch(r: Request): Promise<Response> }; data: Map<string, unknown> }>();
  const storage = (data: Map<string, unknown>) => { const s: Doc = { get: async (k: string) => structuredClone(data.get(k)), delete: async (k: string) => data.delete(k),
    put: async (k: string | Doc, v?: unknown) => { for (const [a, b] of typeof k === "string" ? [[k, v] as const] : Object.entries(k)) data.set(a, structuredClone(b)); },
    list: async ({ prefix = "" }: { prefix?: string } = {}) => new Map([...data].filter(([k]) => k.startsWith(prefix))) }; s.transaction = (fn: (t: Doc) => unknown) => fn(s); return s; };
  const get = (id: string) => { if (!objects.has(id)) { const data = new Map<string, unknown>(); objects.set(id, { obj: new Cls({ storage: storage(data) } as never), data }); } const o = objects.get(id)!; return { fetch: (u: string, init?: RequestInit) => o.obj.fetch(new Request(u, init)) }; };
  return Object.assign({ idFromName: (n: string) => n, get } as unknown as DurableObjectNamespace, { objects });
};

// ---- sealed snapshot ----
const FIXTURES = resolve(__dirname, "../../tests/golive/fixtures");
export const PRISTINE: Record<string, string> = JSON.parse(readFileSync(resolve(FIXTURES, "kv-cycle1.json"), "utf8")).objects;
const POINTER = JSON.parse(PRISTINE["snapshot:current"]!), PREFIX = `snapshot:${POINTER.run_id}:`, SEAL_KEY = "v213:snapshot-seal:v1";
export const REPORT_TEXT = PRISTINE[PREFIX + "v213:top20-report:latest"]!, REPORT: Doc = JSON.parse(REPORT_TEXT), GENERATED = REPORT.generated_at as string, NOW = Date.parse(GENERATED) + 3600_000;
const digest = async (body: string) => ({ sha256: await sha256Hex(body), utf8_bytes: new TextEncoder().encode(body).byteLength });
/** Test-only publisher seal, restored from cee78c8b cloud/src/v213/snapshot-seal.ts and extended with lazy (blob:v1) digests. */
export async function buildSnapshotSeal(meta: Doc, bodies: ReadonlyArray<[string, string]>, lazy: Record<string, string> = {}): Promise<{ text: string; sha256: string }> {
  const objects: Doc = {}; for (const [k, b] of [...bodies, ...Object.entries(lazy)]) objects[k] = await digest(b);
  const text = JSON.stringify({ schema_version: 1, contract_id: "v213-stored-snapshot-v1", ...meta, provider_scope: "public_only", owner_watchlist_inherited: false, objects }); return { text, sha256: await sha256Hex(text) };
}
/** PUBLIC_CACHE contents: the real sealed core objects plus the given lazy objects (stringified, sealed, stored as blob:v1:<sha>). */
export async function sealedStore(lazy: Record<string, unknown> = {}): Promise<Record<string, string>> {
  const { objects: _o, ...meta } = JSON.parse(PRISTINE[PREFIX + SEAL_KEY]!), bodies = Object.entries(PRISTINE).filter(([k]) => k.startsWith(PREFIX) && !k.endsWith(SEAL_KEY)).map(([k, v]) => [k.slice(PREFIX.length), v] as [string, string]);
  const lazyText = Object.fromEntries(Object.entries(lazy).map(([k, v]) => [k, typeof v === "string" ? v : JSON.stringify(v)])), seal = await buildSnapshotSeal(meta, bodies, lazyText), out = { ...PRISTINE, [PREFIX + SEAL_KEY]: seal.text, "snapshot:current": JSON.stringify({ ...POINTER, seal_sha256: seal.sha256 }) };
  for (const v of Object.values(lazyText)) out[`blob:v1:${await sha256Hex(v)}`] = v; return out;
}
export const kvOf = (store: Record<string, string>) => { const kv = new MemoryKv(); for (const [k, v] of Object.entries(store)) kv.values.set(k, v); return kv; };

// ---- sealed view models (v213:vm:*) and options over the real report ----
const COV_KEYS = ["frozen_industry_layer_count", "screened_symbol_count", "sec_listing_identity_count", "annual_two_period_sec_bound_count", "latest_annual_filed_at", "latest_annual_period_end", "sec_identity_retrieved_at", "sec_annual_retrieved_at"];
const ROW_KEYS = ["rank", "score", "original_layer", "revenue_yoy", "net_income_margin", "annual_revenue_usd", "prior_annual_revenue_usd", "filed", "period_end"], pick = (o: Doc, ks: string[]) => Object.fromEntries(ks.map(k => [k, o[k]]));
const opt = (t: string) => ({ price_state: "NO_QUOTE", has_option_card: t === "NVDA", option_shard: t === "NVDA" ? "v213:options:v2" : null, name_zh: t === "NVDA" ? ["輝達", "ZHWIKI"] : null });
export const EVICTED = { ZZEV: { ev: "2026-11-20", rk: 7, v: 12.5, n: "合成退池公司", rsn: "DILUTION_BLOCK", ec: "DESTROYED", yoy: 25, sy: 22, gm: 40 } };
export async function viewModels(): Promise<Record<string, unknown>> {
  const sha = await sha256Hex(REPORT_TEXT), head = (schema: string) => ({ schema, generated_at: GENERATED, report_sha256: sha, price_state: "NO_QUOTE" }), ranks = new Map<string, Doc>(REPORT.ranks.map((r: Doc) => [r.ticker, r]));
  const cards = Object.fromEntries(REPORT.universe.map((u: Doc) => { const r = ranks.get(u.ticker); return [u.ticker, { ticker: u.ticker, state: u.state, ...opt(u.ticker), rank: r?.rank ?? null, score: r?.score ?? null, original_layer: r?.original_layer ?? null, annual_revenue_usd: r?.annual_revenue_usd ?? null, prior_annual_revenue_usd: r?.prior_annual_revenue_usd ?? null,
    ...(u.exchange ? { exchange: u.exchange } : {}), ...(u.state === "SEC_10K_TWO_YEAR_BOUND" ? pick(u, ["revenue_yoy", "net_income_margin", "filed", "period_end"]) : {}) }]; }));
  return { "v213:vm:top20:v1": { ...head("V345_TOP20_VIEW_MODEL_V1"), coverage: pick(REPORT.coverage, COV_KEYS), rows: REPORT.ranks.map((r: Doc) => ({ ticker: r.ticker, ...pick(r, ROW_KEYS), ...opt(r.ticker) })) },
    "v213:vm:company:v1": { ...head("V345_COMPANY_VIEW_MODEL_V1"), sec_annual_retrieved_at: REPORT.coverage.sec_annual_retrieved_at, shard_index: 0, shard_count: 1, cards, evicted: EVICTED } };
}
export const OPT_STAMP = "2026-11-22T19:00:00Z";
const call = (spot: number, strike: number, bid: number, role: string) => { const lim = bid + 0.05; return { role, strike, bid, ask: bid + 0.1, mid: lim, limit_price: lim, delta: role === "HIGH_STRIKE" ? 0.18 : 0.3, delta_basis: "QUOTE_IMPLIED", premium_per_contract: lim * 100, period_yield: lim / spot, annualized_yield: lim / spot * 12, upside_to_strike: strike / spot - 1, iv: 0.45, oi: 1200, volume: 300, spread_pct: 0.1 / lim }; };
const cycle = (ticker: string, spot: number, expiry: string, dte: number, scope: Doc) => ({ ticker, strategy: "COVERED_CALL", expiry, dte, spot, currency: "USD", multiplier: 100, quote_basis: "delayed", timestamp: OPT_STAMP, source: "public option chain (delayed)", provenance: `https://example.com/${ticker}/options`,
  rights_status: "operator_accepted_unlicensed", provider_id: "yahoo_finance_option_chain", jurisdiction: "US", venue: "US_LISTED_OPTIONS", instrument_kind: "equity_option", publication_scope: "public_line_quote", suggestions: [call(spot, spot * 1.11, spot / 90, "HIGH_STRIKE"), call(spot, spot * 1.05, spot / 45, "BALANCED")], ...scope });
/** Admitted sealed cycles: NVDA monthly (US, third Friday of Dec 2026; weekly unavailable) and SIVE.ST weekly (Nasdaq Stockholm, SEK). */
export const optionsDoc = () => ({ schema: "v213-options-v2", generated_at: OPT_STAMP, options: { NVDA: { monthly: cycle("NVDA", 180, "2026-12-18", 26, {}), weekly: { unavailable: "本週無週選" } },
  "SIVE.ST": { weekly: cycle("SIVE.ST", 32, "2026-11-27", 5, { currency: "SEK", provider_id: "nasdaq_nordic_option_chain", jurisdiction: "SE", venue: "NASDAQ_STOCKHOLM_OPTIONS" }) } } });

// ---- LINE world: worker env, signed webhook, captured replies ----
export const SECRET = "SYNTHETIC_CHANNEL_SECRET_NOT_REAL", lineUser = (c: string) => "U" + c.repeat(32), OWNER = lineUser("1"), FRIEND = lineUser("a");
export const signLine = (body: string, hmacKey = SECRET) => createHmac("sha256", hmacKey).update(body).digest("base64");
export async function lineWorld(lazy: Record<string, unknown> = {}, extra: Doc = {}) {
  const pub = kvOf(await sealedStore(lazy)), priv = new MemoryKv(), sec = new MemoryKv(), replies: Array<{ replyToken: string; messages: Doc[] }> = [], gate = doNamespace(V213FriendQaGate), dedupe = doNamespace(V213BroadcastDedupe);
  const env: Doc = { PUBLIC_CACHE: asKv(pub), TENANT_PRIVATE_CACHE: asKv(priv), EPHEMERAL_SECURITY_CACHE: asKv(sec), TENANT_HASH_SECRET: "SYNTHETIC_HASH_NOT_REAL", TENANT_DATA_ENCRYPTION_KEY: "SYNTHETIC_DATA_KEY_NOT_REAL", LINE_CHANNEL_SECRET: SECRET, LINE_CHANNEL_ACCESS_TOKEN: "SYNTHETIC_TOKEN_NOT_REAL",
    V213_LINE_ACCESS_MODE: "all_friends", V213_FRIEND_QA_GATE: gate, V213_BROADCAST_DEDUPE: dedupe, V342_GLOBAL_LIVE_ENABLED: "false", V21_SCHEDULED_PUSH_ENABLED: "false",
    LINE_REPLY_FETCH: async (_u: string, init: RequestInit) => { replies.push(JSON.parse(String(init.body))); return new Response("{}"); }, ...extra };
  const writes = () => pub.writes + priv.writes + sec.writes;
  let seq = 0; const post = async (worker: { fetch: (...a: any[]) => Promise<Response> }, userId: string, text: string, sig: "valid" | "invalid" | "absent" = "valid", eventId = "") => {
    const replyTok = `reply-${++seq}`, body = JSON.stringify({ events: [{ type: "message", webhookEventId: eventId || `ev-${seq}`, timestamp: Date.now(), source: { type: "user", userId }, replyToken: replyTok, message: { id: `m${seq}`, type: "text", text } }] }), tasks: Promise<unknown>[] = [];
    const headers: Record<string, string> = sig === "absent" ? {} : { "x-line-signature": sig === "valid" ? signLine(body) : "NOT_A_SIGNATURE" };
    const res = await worker.fetch(new Request("https://worker.test/webhook", { method: "POST", headers, body }), env, { waitUntil: (p: Promise<unknown>) => tasks.push(p), passThroughOnException() {} });
    await Promise.all(tasks); const r = replies.find(x => x.replyToken === replyTok); return { status: res.status, messages: r?.messages ?? null, text: r ? JSON.stringify(r.messages) : null };
  };
  return { env, pub, priv, sec, gate, dedupe, replies, writes, post };
}

// ---- fake network for global-live ----
export type Route = [RegExp, unknown, number?];
/** Allowlisted-host fetch stub: first matching route answers (JSON body, optional status); records url + headers; unmatched is 404. */
export const fakeFetch = (routes: Route[]) => {
  const calls: Array<{ url: string; headers: Record<string, string> }> = [];
  const fn = (async (u: string, init?: RequestInit) => { const hit = routes.find(([re]) => re.test(u)); calls.push({ url: u, headers: { ...(init?.headers as Record<string, string>) } });
    return hit?.[1] instanceof Response ? hit[1].clone() : new Response(typeof hit?.[1] === "string" ? hit[1] : JSON.stringify(hit?.[1] ?? {}), { status: hit ? hit[2] ?? 200 : 404 }); }) as unknown as typeof fetch;
  return { fn, calls };
};
export const chart = (p: number, currency = "USD", extra: Doc = {}) => ({ chart: { result: [{ meta: { regularMarketPrice: p, currency, ...extra } }] } });
export const textOf = (m: unknown) => typeof m === "string" ? m : JSON.stringify(m);
