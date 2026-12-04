import { afterEach, describe, expect, it, vi } from "vitest";
import { createHmac } from "node:crypto";
import v342Worker from "../src/v213/v342-production-worker";
import { scheduledV342Sec } from "../src/v213/v342-broadcast";
import { V346_RENDER_ROUTES } from "../src/v213/v346-render-check";
import { asKv, MemoryKv } from "./fake-kv";
import { deriveTenantId } from "../src/security";
import { storeOwnerPairing } from "../src/v21/owner-storage";
import { memoryPushNamespace, syntheticPushPolicy, withPushPreflight } from "./line-push-fixture";

const ADMIN_KEY = "V346_SYNTHETIC_ADMIN_HMAC_64_CHAR_NOT_REAL_AAAABBBBCCCCDDDDEEEE", TENANT_KEY = "V346_SYNTHETIC_TENANT_KEY_NOT_REAL", OWNER = "U" + "0".repeat(32);
const ctx = { waitUntil() {} } as unknown as ExecutionContext;
const makeEnv = (push = "true") => ({
  PUBLIC_CACHE: asKv(new MemoryKv()), TENANT_PRIVATE_CACHE: asKv(new MemoryKv()), EPHEMERAL_SECURITY_CACHE: asKv(new MemoryKv()),
  TENANT_HASH_SECRET: TENANT_KEY, TENANT_DATA_ENCRYPTION_KEY: "V346_SYNTHETIC_DATA_KEY_NOT_REAL", LINE_CHANNEL_ACCESS_TOKEN: "V346_SYNTHETIC_TOKEN_NOT_REAL",
  LINE_FREE_PUSH_POLICY: syntheticPushPolicy(), V21_SCHEDULED_PUSH_ENABLED: push, V213_BROADCAST_DEDUPE: memoryPushNamespace().namespace,
  V21_SYNC_HMAC_SECRET: ADMIN_KEY, V342_OFFLINE_PREVIEW_ONLY: "false", V213_LINE_ACCESS_MODE: "owner_only", FREE_ONLY_MODE: "true", PAID_FALLBACK_ENABLED: "false",
} as any);
const pair = async (env: any) => storeOwnerPairing(env, await deriveTenantId({ type: "user", userId: OWNER }, TENANT_KEY), OWNER);
const req = (path: string, sign: boolean) => { const body = "{}", stamp = String(Math.floor(Date.now() / 1000)), nonce = "7".repeat(32); return new Request("https://v346.unit.invalid" + path, { method: "POST", body, headers: sign ? { "x-ii-v21-timestamp": stamp, "x-ii-v21-nonce": nonce, "x-ii-v21-signature": createHmac("sha256", ADMIN_KEY).update(`${stamp}.${nonce}.${body}`).digest("hex") } : {} }); };
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });
describe("T14 owner-only slot failure push", () => {
  it("a failed slot pushes the owner once; a rerun and the other slot rules hold; text carries no ids", async () => {
    const env = makeEnv(), sent: string[] = [], now = Date.now(); await pair(env);
    vi.stubGlobal("fetch", withPushPreflight(async (_i: any, init: any) => { sent.push(String(init.body)); return new Response("{}", { status: 200 }); }));
    expect(await scheduledV342Sec(env, "0 2 * * *", now)).toMatchObject({ status: "sealed_source_unavailable", alert: "alert_sent" });
    expect((await scheduledV342Sec(env, "0 2 * * *", now)).alert).toBe("alert_duplicate"); expect(sent).toHaveLength(1);
    expect(JSON.parse(sent[0]!).to).toBe(OWNER); expect(JSON.parse(sent[0]!).messages[0].text).not.toContain(OWNER);
    expect((await scheduledV342Sec(env, "0 18 * * *", now)).alert).toBe("alert_sent"); expect(sent).toHaveLength(2);
  });
  it("10Z and 18Z are both evening slots: each failure alerts once (F7)", async () => {
    const env = makeEnv(), day0 = Math.floor(Date.now() / 864e5) * 864e5, t10 = day0 + 10 * 36e5, t18 = day0 + 18 * 36e5; await pair(env);
    vi.stubGlobal("fetch", withPushPreflight(async () => new Response("{}", { status: 200 })));
    expect((await scheduledV342Sec(env, "0 10 * * *", t10)).alert).toBe("alert_sent"); expect((await scheduledV342Sec(env, "0 18 * * *", t18)).alert).toBe("alert_sent"); expect((await scheduledV342Sec(env, "0 18 * * *", t18)).alert).toBe("alert_duplicate");
  });
  it("disabled switch, unpaired owner and unsupported cron never push", async () => {
    const send = vi.fn(async () => new Response("{}")); vi.stubGlobal("fetch", withPushPreflight(send));
    const off = makeEnv("false"); await pair(off); expect((await scheduledV342Sec(off, "0 2 * * *", Date.now())).alert).toBeUndefined();
    const unpaired = makeEnv(); expect((await scheduledV342Sec(unpaired, "0 2 * * *", Date.now())).alert).toBe("alert_skipped");
    expect((await scheduledV342Sec(unpaired, "5 5 * * *", Date.now())).status).toBe("unsupported_cron"); expect(send).not.toHaveBeenCalled();
  });
});
describe("T14 signed render-check dry run", () => {
  it("unsigned is 401; signed renders every menu route with 0 LINE calls", async () => {
    const fetchSpy = vi.fn(async () => new Response("{}")); vi.stubGlobal("fetch", fetchSpy); const env = makeEnv(); await pair(env);
    expect((await v342Worker.fetch(req("/v213/admin/render-check", false), env, ctx)).status).toBe(401);
    const res = await v342Worker.fetch(req("/v213/admin/render-check", true), env, ctx);
    expect(res.status).toBe(200); expect(await res.json()).toMatchObject({ ok: true, line_calls: 0, routes: V346_RENDER_ROUTES.length, failed: [] }); expect(fetchSpy).not.toHaveBeenCalled();
  });
  it("never swaps globalThis.fetch: concurrent requests keep the real fetcher (F4)", async () => {
    const fetchSpy = vi.fn(async () => new Response("{}")); vi.stubGlobal("fetch", fetchSpy); const env = makeEnv(); await pair(env);
    const run = v342Worker.fetch(req("/v213/admin/render-check", true), env, ctx); let swapped = false;
    for (let i = 0; i < 50; i++) { await new Promise(r => setTimeout(r, 0)); if (globalThis.fetch !== fetchSpy) swapped = true; }
    await globalThis.fetch("https://example.invalid/concurrent");
    expect(fetchSpy).toHaveBeenCalledTimes(1); expect(swapped).toBe(false); expect(((await (await run).json()) as any).ok).toBe(true); expect(globalThis.fetch).toBe(fetchSpy);
  });
});
