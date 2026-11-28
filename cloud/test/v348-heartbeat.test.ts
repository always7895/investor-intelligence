// v3.4.8 (7): the hourly heartbeat cron pushes the owner once per stale sealed pointer (older than 9 h), never a fresh one, never a friend.
import { afterEach, describe, expect, it, vi } from "vitest";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { HEARTBEAT_CRON, scheduledV342Sec } from "../src/v213/v342-broadcast";
import { SEAL_STALE_AFTER_MS } from "../src/v213/report-age";
import { asKv, MemoryKv } from "./fake-kv";
import { deriveTenantId } from "../src/security";
import { storeOwnerPairing } from "../src/v21/owner-storage";
import { memoryPushNamespace, syntheticPushPolicy, withPushPreflight } from "./line-push-fixture";

const TENANT_KEY = "V348_SYNTHETIC_TENANT_KEY_NOT_REAL", DATA_KEY = "V348_SYNTHETIC_DATA_KEY_NOT_REAL";
const OWNER = String.fromCharCode(85) + "0".repeat(32);
const HOUR = 3600_000;
const NOW = Date.parse("2026-11-28T12:40:00Z");
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });

function makeEnv(push = "true") {
  return {
    PUBLIC_CACHE: asKv(new MemoryKv()), TENANT_PRIVATE_CACHE: asKv(new MemoryKv()), EPHEMERAL_SECURITY_CACHE: asKv(new MemoryKv()),
    TENANT_HASH_SECRET: TENANT_KEY, TENANT_DATA_ENCRYPTION_KEY: DATA_KEY,
    LINE_CHANNEL_ACCESS_TOKEN: "V348_SYNTHETIC_TOKEN_NOT_REAL", LINE_FREE_PUSH_POLICY: syntheticPushPolicy(),
    V21_SCHEDULED_PUSH_ENABLED: push, V213_BROADCAST_DEDUPE: memoryPushNamespace().namespace,
    FREE_ONLY_MODE: "true", PAID_FALLBACK_ENABLED: "false",
  } as any;
}
const pair = async (env: any) => storeOwnerPairing(env, await deriveTenantId({ type: "user", userId: OWNER }, TENANT_KEY), OWNER);
const pointer = (env: any, promotedAt: number, run = "20261128T020000Z-abcdefabcde4") =>
  env.PUBLIC_CACHE.put("snapshot:current", JSON.stringify({ schema_version: 2, run_id: run, promoted_at: new Date(promotedAt).toISOString().slice(0, 19) + "Z", seal_sha256: "a".repeat(64) }));

describe("heartbeat on the sealed pointer age", () => {
  it("a stale pointer pushes the owner once per episode; a fresh one never; a new stale pointer is a new episode", async () => {
    const env = makeEnv(); await pair(env);
    const sent: string[] = [];
    vi.stubGlobal("fetch", withPushPreflight(async (_i: any, init: any) => { sent.push(String(init.body)); return new Response("{}", { status: 200 }); }));
    await pointer(env, NOW - 2 * HOUR);
    expect((await scheduledV342Sec(env, HEARTBEAT_CRON, NOW)).status).toBe("fresh");
    await pointer(env, NOW - SEAL_STALE_AFTER_MS);                                         // exactly 9 h: still fresh (the banner boundary)
    expect((await scheduledV342Sec(env, HEARTBEAT_CRON, NOW)).status).toBe("fresh");
    expect(sent).toHaveLength(0);
    await pointer(env, NOW - 10 * HOUR);
    const first = await scheduledV342Sec(env, HEARTBEAT_CRON, NOW);
    expect([first.status, first.alert, first.age_hours]).toEqual(["stale_pointer", "alert_sent", 10]);
    expect((await scheduledV342Sec(env, HEARTBEAT_CRON, NOW + HOUR)).alert).toBe("alert_duplicate");   // the next hours of the same episode
    expect((await scheduledV342Sec(env, HEARTBEAT_CRON, NOW + 5 * HOUR)).alert).toBe("alert_duplicate");
    expect(sent).toHaveLength(1);
    const body = JSON.parse(sent[0]!);
    expect(body.to).toBe(OWNER);
    expect(body.messages[0].text).toContain("排程中斷");
    expect(body.messages[0].text).not.toContain(OWNER);
    await pointer(env, NOW + 6 * HOUR, "20261128T180000Z-abcdefabcde4");                 // a new seal lands: the episode ends ...
    expect((await scheduledV342Sec(env, HEARTBEAT_CRON, NOW + 7 * HOUR)).status).toBe("fresh");
    expect((await scheduledV342Sec(env, HEARTBEAT_CRON, NOW + 17 * HOUR)).alert).toBe("alert_sent");   // ... and a later stale pointer is a new one
    expect(sent).toHaveLength(2);
  });
  it("a missing or unreadable pointer is one episode per UTC day; the switch, an unpaired owner and the slot crons are untouched", async () => {
    const send = vi.fn(async () => new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", withPushPreflight(send));
    const env = makeEnv(); await pair(env);
    expect(await scheduledV342Sec(env, HEARTBEAT_CRON, NOW)).toMatchObject({ status: "pointer_unreadable", alert: "alert_sent" });
    expect((await scheduledV342Sec(env, HEARTBEAT_CRON, NOW + HOUR)).alert).toBe("alert_duplicate");
    await env.PUBLIC_CACHE.put("snapshot:current", "{not json");
    expect((await scheduledV342Sec(env, HEARTBEAT_CRON, NOW + 2 * HOUR)).status).toBe("pointer_unreadable");
    expect(send).toHaveBeenCalledTimes(1);
    const off = makeEnv("false"); await pair(off); await pointer(off, NOW - 20 * HOUR);
    expect(await scheduledV342Sec(off, HEARTBEAT_CRON, NOW)).toEqual({ status: "disabled", sent: 0 });
    const unpaired = makeEnv(); await pointer(unpaired, NOW - 20 * HOUR);
    expect((await scheduledV342Sec(unpaired, HEARTBEAT_CRON, NOW)).alert).toBe("alert_skipped");
    expect(send).toHaveBeenCalledTimes(1);
    expect((await scheduledV342Sec(unpaired, "5 5 * * *", NOW)).status).toBe("unsupported_cron");
  });
  it("v3.4.9: a KV read failure is named and pushes at most once per UTC day; a stale episode is keyed by run id and its first-stale hour", async () => {
    const send = vi.fn(async () => new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", withPushPreflight(send));
    const env = makeEnv(); await pair(env);
    env.PUBLIC_CACHE = { get: async () => { throw new Error("KV_DOWN"); }, put: async () => {} };
    expect(await scheduledV342Sec(env, HEARTBEAT_CRON, NOW)).toMatchObject({ status: "kv_read_failed", alert: "alert_sent" });
    for (let h = 1; h < 6; h++) expect((await scheduledV342Sec(env, HEARTBEAT_CRON, NOW + h * HOUR)).alert).toBe("alert_duplicate");
    expect(send).toHaveBeenCalledTimes(1);
    const env2 = makeEnv(); await pair(env2);
    await pointer(env2, NOW - 10 * HOUR);
    const keys: string[] = [];
    const ns = env2.V213_BROADCAST_DEDUPE; const idFromName = ns.idFromName.bind(ns);
    ns.idFromName = (k: string) => { keys.push(k); return idFromName(k); };
    await scheduledV342Sec(env2, HEARTBEAT_CRON, NOW);
    expect(keys[0]).toBe("v349:heartbeat:20261128T020000Z-abcdefabcde4:2026-11-28T11");   // promoted 02:40 + 9 h
  });
  it("the production wrangler template lists the heartbeat cron beside the three slot crons", () => {
    const toml = readFileSync(resolve(__dirname, "../wrangler.v342.production.template.toml"), "utf-8");
    expect(toml).toContain(`crons = ["0 2 * * *", "0 10 * * *", "0 18 * * *", "${HEARTBEAT_CRON}"]`);
  });
});
