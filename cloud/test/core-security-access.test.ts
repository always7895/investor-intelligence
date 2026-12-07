import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { HOSTS, assertAllowedEdgeUrl } from "../src/v213/global-live";
import { decryptTenantJson, deriveTenantId, encryptTenantJson, hmacSha256Hex, sha256Hex, verifyLineSignature } from "../src/v213/shared-kit";
import { FRIEND_PUBLIC_PER_MINUTE, HEARTBEAT_CRON, V342_FRIEND_ADDITIONAL_UTC_WRITES_MAX, boundedText, broadcastV342Sec, deleteTenantData, gateReserveV342FriendUtcWrites, getOwnerPushTarget, lineAccessMode, scheduledV342Sec, storeOwnerPairing, tenantWriteEpoch } from "../src/v213/v342-line";
import worker from "../src/v213/v342-production-worker";
import { FRIEND, NOW, OWNER, SECRET, lineWorld, signLine } from "./test-harness";

const CTX = { waitUntil() {}, passThroughOnException() {} } as unknown as ExecutionContext, KEY = "SYNTHETIC_DATA_KEY_NOT_REAL";
beforeEach(() => { vi.useFakeTimers({ toFake: ["Date"] }); vi.setSystemTime(NOW); vi.spyOn(globalThis, "fetch").mockRejectedValue(new Error("NETWORK_FORBIDDEN")); });
afterEach(() => { vi.restoreAllMocks(); vi.useRealTimers(); });
const tenantOf = (userId: string) => deriveTenantId({ type: "user", userId }, "SYNTHETIC_HASH_NOT_REAL");
const pairOwner = async (env: Record<string, any>) => storeOwnerPairing(env as never, await tenantOf(OWNER), OWNER);

describe("LINE webhook signature, replay and body caps", () => {
  it("HMAC-SHA256 over the exact body; a changed body, a wrong secret or no header fails", async () => {
    const body = JSON.stringify({ events: [] }), sig = signLine(body);
    expect(await verifyLineSignature(body, sig, SECRET)).toBe(true);
    for (const [b, s, k] of [[body + " ", sig, SECRET], [body, sig, "OTHER_SECRET"], [body, null, SECRET], [body, sig, ""]] as const) expect(await verifyLineSignature(b, s, k)).toBe(false);
  });
  it("a redelivered webhookEventId is answered once; oversized bodies, too many events and invalid JSON are refused", async () => {
    const w = await lineWorld(); await pairOwner(w.env);
    expect((await w.post(worker, OWNER, "說明", "valid", "same-event")).messages).not.toBeNull(); expect((await w.post(worker, OWNER, "說明", "valid", "same-event")).messages).toBeNull();
    const send = (body: string, headers: Record<string, string> = {}) => worker.fetch(new Request("https://worker.test/webhook", { method: "POST", headers: { "x-line-signature": signLine(body), ...headers }, body }), w.env as never, CTX);
    expect((await send("{}", { "content-length": "999999" })).status).toBe(413); expect((await send(JSON.stringify({ pad: "x".repeat(300_000) }))).status).toBe(413);
    expect((await send(JSON.stringify({ events: Array.from({ length: 21 }, () => ({ type: "unfollow" })) }))).status).toBe(413); expect((await send("{not json")).status).toBe(400);
  });
});

describe("tenant storage", () => {
  it("AES-GCM envelopes are bound to the tenant id and reject tampering", async () => {
    const env = await encryptTenantJson("tenant-A", { v: "private" }, KEY), p = JSON.parse(env);
    expect(await decryptTenantJson("tenant-A", env, KEY)).toEqual({ v: "private" }); expect(await decryptTenantJson("tenant-B", env, KEY)).toBeNull(); expect(await decryptTenantJson("tenant-A", env, "OTHER_KEY")).toBeNull();
    expect(await decryptTenantJson("tenant-A", JSON.stringify({ ...p, ciphertext: p.ciphertext.slice(0, -2) + (p.ciphertext.endsWith("AA") ? "BB" : "AA") }), KEY)).toBeNull(); expect(env).not.toContain("private");
  });
  it("deletion rotates the epoch first, then removes tenant rows and the owner target", async () => {
    const w = await lineWorld(), t = await tenantOf(OWNER); await pairOwner(w.env); const before = await tenantWriteEpoch(w.env as never, t);
    expect(await getOwnerPushTarget(w.env as never)).toMatchObject({ tenantId: t, lineUserId: OWNER }); expect([...w.priv.values.values()].join()).not.toContain(OWNER);
    expect(await deleteTenantData(w.env as never, t)).toBeGreaterThan(0); expect(await tenantWriteEpoch(w.env as never, t)).not.toBe(before); expect(await getOwnerPushTarget(w.env as never)).toBeNull();
  });
});

describe("access modes, friend gate and owner pairing", () => {
  it("only all_friends opens friends; anything else is owner_only", async () => {
    for (const [v, m] of [["all_friends", "all_friends"], ["owner_only", "owner_only"], ["public", "owner_only"], [undefined, "owner_only"]] as const) expect(lineAccessMode({ V213_LINE_ACCESS_MODE: v })).toBe(m);
    const solo = await lineWorld({}, { V213_LINE_ACCESS_MODE: "owner_only" }); expect((await solo.post(worker, FRIEND, "Top20")).messages).toBeNull();
    await pairOwner(solo.env); expect((await solo.post(worker, OWNER, "Top20 文字")).text).toContain("SEC 財報成長 Top20");
  });
  it(`the friend gate admits ${FRIEND_PUBLIC_PER_MINUTE} public reads per minute, then rate-limits`, async () => {
    const w = await lineWorld(); for (let i = 0; i < FRIEND_PUBLIC_PER_MINUTE; i++) expect((await w.post(worker, FRIEND, "說明")).text).not.toContain("請求過於頻繁");
    expect((await w.post(worker, FRIEND, "說明")).text).toContain("請求過於頻繁"); expect(w.writes()).toBe(0);
  });
  it("one-time pairing code: wrong code refused, right code pairs once, reuse refused", async () => {
    const code = "PAIRCODE123", w = await lineWorld({}, { V213_LINE_ACCESS_MODE: "owner_only", V21_OWNER_PAIRING_ENABLED: "true", V21_OWNER_PAIRING_CODE_HASH: await sha256Hex(code) });
    expect((await w.post(worker, OWNER, "配對 WRONGCODE1")).text).toContain("配對碼無效"); expect((await w.post(worker, OWNER, `配對 ${code}`)).text).toContain("通知已安全配對");
    expect((await getOwnerPushTarget(w.env as never))?.lineUserId).toBe(OWNER); expect((await w.post(worker, FRIEND, `配對 ${code}`)).messages).toBeNull();
  });
});

describe("edge SSRF allowlist and push-disabled invariant", () => {
  it("only https on the 9 allowlisted hosts, default port, no credentials", () => {
    for (const u of ["http://query1.finance.yahoo.com/", "https://169.254.169.254/", "https://127.0.0.1/", "https://[::1]/", "https://evil.com/", "https://u:p@fc.yahoo.com/", "https://fc.yahoo.com:81/", "https://finance.yahoo.com/", "https://api.frankfurter.app/latest", "file:///etc/passwd"])
      expect(() => assertAllowedEdgeUrl(u), u).toThrow("EDGE_URL_BLOCKED");
    const live = ["query1.finance.yahoo.com", "query2.finance.yahoo.com", "fc.yahoo.com", "openapi.twse.com.tw", "www.tpex.org.tw", "openapi.taifex.com.tw", "asx.api.markitdigital.com", "api.frankfurter.dev", "zh.wikipedia.org"];
    expect([...HOSTS].sort()).toEqual([...live].sort()); for (const h of live) expect(assertAllowedEdgeUrl(`https://${h}:443/x`).hostname).toBe(h);
  });
  it("scheduled broadcasts stay disabled unless explicitly enabled, without reading or writing KV", async () => {
    const w = await lineWorld(); await pairOwner(w.env); const writes = w.writes(), reads = vi.spyOn(w.pub, "get");
    for (const slot of ["morning", "evening"] as const) expect(await broadcastV342Sec(w.env as never, slot, NOW)).toEqual({ status: "disabled", sent: 0 });
    expect(await broadcastV342Sec(w.env as never, "noon" as never, NOW)).toEqual({ status: "unsupported_slot" }); expect(reads).not.toHaveBeenCalled(); expect(w.writes()).toBe(writes); expect(globalThis.fetch).not.toHaveBeenCalled();
  });
});

describe("admin HMAC auth, group/room rejection and friend UTC write quota", () => {
  it("POST /v213/admin/test-push requires valid non-replayed fresh HMAC and pushes only to the paired owner", async () => {
    const hmacKey = "SYNTHETIC_ADMIN_HMAC_SECRET_KEY_32B", chHash = await sha256Hex("U" + "c".repeat(32));
    const policy = JSON.stringify({ schema_version: 1, channel_sha256: chHash, billing_month: new Date(NOW).toISOString().slice(0, 7), billing_timezone: "Asia/Taipei", free_message_limit: 200, reviewed_at: new Date(NOW - 3600_000).toISOString(), free_plan_verified: true, paid_expansion_disabled: true });
    const w = await lineWorld({}, { V21_SYNC_HMAC_SECRET: hmacKey, LINE_FREE_PUSH_POLICY: policy }); await pairOwner(w.env);
    const pushTargets: string[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      const u = String(input);
      if (u.endsWith("/bot/info")) return new Response(JSON.stringify({ userId: "U" + "c".repeat(32) }), { status: 200, headers: { "content-type": "application/json" } });
      if (u.endsWith("/message/quota")) return new Response(JSON.stringify({ type: "limited", value: 200 }), { status: 200, headers: { "content-type": "application/json" } });
      if (u.endsWith("/message/quota/consumption")) return new Response(JSON.stringify({ totalUsage: 0 }), { status: 200, headers: { "content-type": "application/json" } });
      if (u.endsWith("/message/push")) { pushTargets.push(String(JSON.parse(String(init?.body)).to)); return new Response("{}", { status: 200 }); }
      throw new Error(`UNEXPECTED_FETCH:${u}`);
    });
    const tsNow = String(Math.floor(NOW / 1000)), nonce1 = "a".repeat(32), nonce2 = "b".repeat(32), forgedBody = JSON.stringify({ userId: FRIEND, owner: FRIEND });
    const req = async (ts: string, nonce: string, sig: string | null) => worker.fetch(new Request("https://worker.test/v213/admin/test-push", { method: "POST", headers: sig === null ? {} : { "x-ii-v21-timestamp": ts, "x-ii-v21-nonce": nonce, "x-ii-v21-signature": sig }, body: forgedBody }), w.env as never, CTX);
    expect((await req(tsNow, nonce1, null)).status).toBe(401);
    expect((await req(tsNow, nonce1, "0".repeat(64))).status).toBe(401);
    const staleTs = String(Math.floor(NOW / 1000) - 600);
    expect((await req(staleTs, nonce2, await hmacSha256Hex(hmacKey, `${staleTs}.${nonce2}.${forgedBody}`))).status).toBe(401);
    const goodSig = await hmacSha256Hex(hmacKey, `${tsNow}.${nonce1}.${forgedBody}`);
    const ok = await req(tsNow, nonce1, goodSig);
    expect(ok.status).toBe(200); expect(await ok.json()).toMatchObject({ status: "sent", slot: "test" }); expect(pushTargets).toEqual([OWNER]);
    const replay = await req(tsNow, nonce1, goodSig);
    expect(replay.status).toBe(401); expect(await replay.json()).toMatchObject({ ok: false, code: "V21_SYNC_REPLAY" });
  });
  it("silently rejects group and room events with zero replies and zero KV/DO writes", async () => {
    const w = await lineWorld(), writesBefore = w.writes();
    for (const src of [{ type: "group", groupId: "C" + "1".repeat(32), userId: OWNER }, { type: "room", roomId: "R" + "1".repeat(32), userId: FRIEND }]) {
      const body = JSON.stringify({ events: [{ type: "message", webhookEventId: `ev-${src.type}`, timestamp: NOW, source: src, replyToken: `rt-${src.type}`, message: { id: "m1", type: "text", text: "Top20" } }] }), tasks: Promise<unknown>[] = [];
      const res = await worker.fetch(new Request("https://worker.test/webhook", { method: "POST", headers: { "x-line-signature": signLine(body) }, body }), w.env as never, { waitUntil: (p: Promise<unknown>) => tasks.push(p), passThroughOnException() {} } as unknown as ExecutionContext);
      await Promise.all(tasks); expect(res.status).toBe(200);
    }
    expect(w.replies).toHaveLength(0); expect(w.writes()).toBe(writesBefore); expect(w.gate.objects.size).toBe(0);
  });
  it("enforces V342_FRIEND_ADDITIONAL_UTC_WRITES_MAX across gate reservations", async () => {
    const w = await lineWorld();
    expect(await gateReserveV342FriendUtcWrites(w.env as never, 0)).toBe(false);
    expect(await gateReserveV342FriendUtcWrites(w.env as never, -1)).toBe(false);
    expect(await gateReserveV342FriendUtcWrites(w.env as never, V342_FRIEND_ADDITIONAL_UTC_WRITES_MAX + 1)).toBe(false);
    expect(await gateReserveV342FriendUtcWrites(w.env as never, V342_FRIEND_ADDITIONAL_UTC_WRITES_MAX)).toBe(true);
    expect(await gateReserveV342FriendUtcWrites(w.env as never, 1)).toBe(false);
  });
});

describe("Wave 1 C2: heartbeat alert opt-in and streamed webhook body cap", () => {
  it("push disabled: the heartbeat cron reads KV only when V21_HEARTBEAT_ALERT_ENABLED opts in; slot crons stay disabled either way", async () => {
    for (const flag of [undefined, "false"]) { const w = await lineWorld({}, flag === undefined ? {} : { V21_HEARTBEAT_ALERT_ENABLED: flag }), reads = vi.spyOn(w.pub, "get"); expect(await scheduledV342Sec(w.env as never, HEARTBEAT_CRON, NOW)).toEqual({ status: "disabled", sent: 0 }); expect(reads).not.toHaveBeenCalled(); expect(w.writes()).toBe(0); }
    const w = await lineWorld({}, { V21_HEARTBEAT_ALERT_ENABLED: "true" }), reads = vi.spyOn(w.pub, "get"), writes = w.writes();
    expect(await scheduledV342Sec(w.env as never, "0 2 * * *", NOW)).toEqual({ status: "disabled", sent: 0 }); expect(reads).not.toHaveBeenCalled();
    const hb = await scheduledV342Sec(w.env as never, HEARTBEAT_CRON, NOW); expect(["fresh", "stale_pointer"]).toContain(hb.status); expect(hb.sent).toBe(0); expect(reads).toHaveBeenCalledWith("snapshot:current", "text"); expect(w.pub.writes).toBe(0); expect(w.writes()).toBe(writes); expect(globalThis.fetch).not.toHaveBeenCalled();
  });
  it("boundedText cancels a chunked body past the cap without buffering it; the webhook answers 413 with no Content-Length", async () => {
    const endless = () => { const s = { pulls: 0, cancelled: false }; return Object.assign(s, { stream: new ReadableStream<Uint8Array>({ pull(c) { s.pulls++; c.enqueue(new Uint8Array(1024).fill(32)); }, cancel() { s.cancelled = true; } }) }); };
    const req = (body: BodyInit) => new Request("https://worker.test/webhook", { method: "POST", body, duplex: "half" } as RequestInit), a = endless();
    expect(await boundedText(req(a.stream), 4096)).toBeNull(); expect(a.cancelled).toBe(true); expect(a.pulls).toBeLessThan(10); expect(await boundedText(req("短文字"), 4096)).toBe("短文字"); expect(await boundedText(req("x".repeat(4097)), 4096)).toBeNull();
    const w = await lineWorld(), b = endless(), res = await worker.fetch(req(b.stream), w.env as never, CTX); expect(res.status).toBe(413); expect(b.cancelled).toBe(true); expect(w.writes()).toBe(0);
  });
});
