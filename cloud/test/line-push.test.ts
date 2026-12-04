import { afterEach, describe, expect, it, vi } from "vitest";
import { pushMessages, pushText } from "../src/v21/line-push";
import { localDate, PUSH_DEADLINE_MS } from "../src/v21/line-push-policy";
import { memoryPushNamespace, SYNTHETIC_BOT_ID, syntheticPushPolicy, withPushPreflight } from "./line-push-fixture";

const TARGET = "U" + "0".repeat(32), MESSAGE = [{ type: "text" as const, text: "Synthetic public report" }], LEDGER = (h: ReturnType<typeof memoryPushNamespace>) => [...h.stores.values()][0]!;
const setup = (faults = {}) => { const h = memoryPushNamespace(faults), env = { LINE_CHANNEL_ACCESS_TOKEN: "SYNTHETIC_ACCESS_NOT_REAL", LINE_FREE_PUSH_POLICY: syntheticPushPolicy(), V213_BROADCAST_DEDUPE: h.namespace }, post = vi.fn(async () => new Response("{}")), network = withPushPreflight(post); vi.stubGlobal("fetch", network); return { h, env, post, network }; };
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); vi.useRealTimers(); });
describe("shared LINE free-only push admission (no real transport)", () => {
  it.each([{}, { free_plan_verified: false }, { free_plan_verified: "true" }, { paid_expansion_disabled: false }, { paid_expansion_disabled: "true" }, { free_message_limit: "200" }, { free_message_limit: true }, { free_message_limit: 0 }, { free_message_limit: 1.5 }, { billing_month: "2000-01" }, { billing_timezone: "Not/AZone" }, { reviewed_at: "2099-01-01T00:00:00.000Z" }, { extra: true }])("does not fabricate a free entitlement from invalid review %j", async override => {
    const { env, network } = setup(); env.LINE_FREE_PUSH_POLICY = Object.keys(override).length ? syntheticPushPolicy(override) : "{}";
    Object.defineProperty(env, "LINE_CHANNEL_ACCESS_TOKEN", { get() { throw new Error("CREDENTIAL_MUST_NOT_BE_READ"); } });
    await expect(pushMessages(env, TARGET, MESSAGE)).rejects.toThrow("LINE_FREE_PLAN_REVIEW"); expect(network).not.toHaveBeenCalled();
  });
  it.each(["literal", "escaped"])("rejects %s duplicate entitlement keys before network", async kind => { const { env, network } = setup(), key = kind === "literal" ? '"free_plan_verified"' : '"\\u0066ree_plan_verified"'; env.LINE_FREE_PUSH_POLICY = env.LINE_FREE_PUSH_POLICY.replace("{", `{${key}:false,`); await expect(pushMessages(env, TARGET, MESSAGE)).rejects.toThrow("LINE_FREE_PLAN_REVIEW_INVALID_OR_EXPIRED"); expect(network).not.toHaveBeenCalled(); });
  it("rejects contradictory escaped provider quota keys without reserving or sending", async () => { const { env, h } = setup(), net = vi.fn(async (u: string) => u.endsWith("/info") ? Response.json({ userId: SYNTHETIC_BOT_ID }) : new Response('{"type":"limited","value":5000,"\\u0076alue":200}', { headers: { "content-type": "application/json" } })); vi.stubGlobal("fetch", net); await expect(pushMessages(env, TARGET, MESSAGE)).rejects.toThrow("LINE_PUSH_PREFLIGHT_INVALID"); expect(net).toHaveBeenCalledTimes(2); expect(h.stores.size).toBe(0); });
  it.each([{ PAID_FALLBACK_ENABLED: "true" }, { FREE_ONLY_MODE: "false" }, { FREE_ONLY_MODE: "1" }])("has no paid/mode opt-out %j", async flags => { const { env, network } = setup(); Object.assign(env, flags); await expect(pushMessages(env, TARGET, MESSAGE)).rejects.toThrow("LINE_FREE_ONLY_REQUIRED"); expect(network).not.toHaveBeenCalled(); });
  it("requires the existing shared budget namespace before credential/network use", async () => { const { env, network } = setup(); delete (env as any).V213_BROADCAST_DEDUPE; await expect(pushMessages(env, TARGET, MESSAGE)).rejects.toThrow("LINE_PUSH_BUDGET_REQUIRED"); expect(network).not.toHaveBeenCalled(); });
  it.each([[{ type: "none" }, { totalUsage: 0 }], [{ type: "limited", value: 5000 }, { totalUsage: 0 }], [{ type: "limited", value: "200" }, { totalUsage: 0 }], [{ type: "limited", value: 200 }, { totalUsage: "0" }], [{ type: "limited", value: 200 }, { totalUsage: false }], [{ type: "limited", value: 200 }, { totalUsage: -1 }], [{ type: "limited", value: 200 }, { totalUsage: 0.5 }], [{ type: "limited", value: 200 }, { totalUsage: 200 }], [{ type: "limited", value: 200 }, { totalUsage: 0, extra: true }]])("refuses unknown/expanded/exhausted provider quota %j", async (quota, usage) => {
    const { env, h, post } = setup(); vi.stubGlobal("fetch", vi.fn(async (url: string) => Response.json(url.endsWith("/info") ? { userId: SYNTHETIC_BOT_ID } : url.endsWith("/consumption") ? usage : quota)));
    await expect(pushMessages(env, TARGET, MESSAGE)).rejects.toThrow("LINE_FREE_QUOTA"); expect(post).not.toHaveBeenCalled(); expect(h.stores.size).toBe(0);
  });
  it.each(["identity", "redirect", "oversized", "invalid_json", "bad_utf8", "unavailable"])("fails closed for %s preflight without a push", async fault => {
    const { env, h } = setup(), H = { headers: { "content-type": "application/json" } };
    const net = vi.fn(async () => fault === "redirect" ? new Response(null, { status: 302, headers: { location: "https://not-line.invalid/" } }) : fault === "oversized" ? new Response(" ".repeat(4097), H) : fault === "invalid_json" ? new Response("{", H) : fault === "bad_utf8" ? new Response(new Uint8Array([255]), H) : fault === "unavailable" ? Response.json({ error: "SYNTHETIC_PRIVATE_ERROR" }, { status: 503 }) : Response.json({ userId: TARGET }));
    vi.stubGlobal("fetch", net); await expect(pushMessages(env, TARGET, MESSAGE)).rejects.toThrow(/LINE_PUSH_(?:CHANNEL|PREFLIGHT)/); expect(net).toHaveBeenCalledTimes(1); expect(h.stores.size).toBe(0); expect(net.mock.calls[0]).toBeDefined();
  });
  it("counts one recipient, not four message objects, and never stores payloads or identifiers", async () => {
    const { env, h, post, network } = setup(); await pushMessages(env, TARGET, Array.from({ length: 4 }, (_, i) => ({ type: "text" as const, text: `SYNTHETIC_PAYLOAD_${i}` })));
    expect(post).toHaveBeenCalledTimes(1); expect(network).toHaveBeenCalledTimes(4); const values = LEDGER(h), entries = JSON.stringify([...values]), retryKey = new Headers(network.mock.calls[3]![1]!.headers).get("X-Line-Retry-Key");
    expect(values.get("push:ledger")).toMatchObject({ reserved_month: 1, reserved_day: 1 }); for (const forbidden of [TARGET, SYNTHETIC_BOT_ID, env.LINE_CHANNEL_ACCESS_TOKEN, "SYNTHETIC_PAYLOAD"]) expect(entries).not.toContain(forbidden);
    expect(retryKey).toMatch(/^[a-f0-9-]{36}$/); expect(entries).toContain(retryKey); for (const [, req] of network.mock.calls) { expect(req!.redirect).toBe("manual"); expect(req!.signal).toBeInstanceOf(AbortSignal); }
  });
  it("localizes every displayed push field before reserving the exact transported body", async () => {
    const { env, h, network } = setup(), code = "SYNTHETIC_EDUCATIONAL";
    const messages = [{ type: "text" as const, text: code }, { type: "flex" as const, altText: code, contents: { type: "carousel", contents: [{ type: "bubble", body: { type: "box", layout: "vertical", contents: [{ type: "text", text: code }] }, footer: { type: "box", layout: "vertical", contents: [{ type: "button", action: { type: "postback", label: code, title: code, displayText: code, data: code } }] } }] } }], before = JSON.stringify(messages);
    await pushMessages(env, TARGET, messages); const sent = JSON.parse(String(network.mock.calls[3]![1]!.body)).messages, bubble = sent[1].contents.contents[0], action = bubble.footer.contents[0].action;
    for (const v of [sent[0].text, sent[1].altText, bubble.body.contents[0].text, action.label, action.title, action.displayText]) { expect(v).not.toContain(code); expect(v).toMatch(/[\u3400-\u9fff]/); }
    expect(action.data).toBe(code); expect(JSON.stringify(messages)).toBe(before); await expect(pushMessages(env, TARGET, sent)).rejects.toThrow("LINE_PUSH_ALREADY_ATTEMPTED");
    expect(network.mock.calls.filter(([url]) => String(url).endsWith("/message/push"))).toHaveLength(1); expect(LEDGER(h).get("push:ledger")).toMatchObject({ reserved_day: 1 });
  });
  it("validates localized size rather than rejecting an oversized untranslated text", async () => { const { env, network } = setup(); await pushMessages(env, TARGET, [{ type: "text", text: "SYNTHETIC_EDUCATIONAL ".repeat(240) }]); const text = JSON.parse(String(network.mock.calls[3]![1]!.body)).messages[0].text; expect(text.length).toBeLessThan(4900); expect(text).not.toContain("SYNTHETIC_EDUCATIONAL"); });
  it("captures exact message bytes before asynchronous preflight", async () => {
    const { env } = setup(), messages = [{ type: "text" as const, text: "original public message" }], post = vi.fn(async (_u, init) => { expect(JSON.parse(init.body).messages[0].text).toBe("original public message"); return new Response("{}"); }), allowed = withPushPreflight(post);
    vi.stubGlobal("fetch", vi.fn(async (url, init) => { messages[0]!.text = "mutated after admission"; return allowed(url, init); })); await pushMessages(env, TARGET, messages); expect(post).toHaveBeenCalledTimes(1);
  });
  it("refuses a budget acknowledgement arriving on another Taipei day", async () => {
    vi.useFakeTimers(); vi.setSystemTime(new Date("2026-09-10T15:59:59Z")); const { env, h, post } = setup(), base = h.namespace;
    env.V213_BROADCAST_DEDUPE = { idFromName: (n: string) => base.idFromName(n), get: (id: DurableObjectId) => ({ fetch: async (i: RequestInfo | URL, init?: RequestInit) => { const r = await base.get(id).fetch(i, init); vi.setSystemTime(new Date("2026-09-10T16:00:01Z")); return r; } }) } as unknown as DurableObjectNamespace;
    await expect(pushMessages(env, TARGET, MESSAGE)).rejects.toThrow("LINE_PUSH_DAY_CHANGED"); expect(post).not.toHaveBeenCalled();
  });
  it("blocks manual retries even after the provider's 24-hour key window", async () => { vi.useFakeTimers(); vi.setSystemTime(new Date("2026-09-10T04:00:00Z")); const { env, post } = setup(); await pushText(env, TARGET, "Synthetic public report"); vi.setSystemTime(new Date("2026-09-13T04:00:00Z")); await expect(pushMessages(env, TARGET, MESSAGE)).rejects.toThrow("LINE_PUSH_ALREADY_ATTEMPTED"); expect(post).toHaveBeenCalledTimes(1); });
  it("prevents changing a scheduled slot's body and shares the two-per-day budget with manual sends", async () => { const { env, post } = setup(), slot = { date: localDate(Date.now()), slot: "morning" as const }; await pushMessages(env, TARGET, MESSAGE, slot); await expect(pushText(env, TARGET, "Changed body", slot)).rejects.toThrow("LINE_PUSH_PAYLOAD_CONFLICT"); await pushText(env, TARGET, "One manual verification"); await expect(pushMessages(env, TARGET, MESSAGE, { ...slot, slot: "evening" })).rejects.toThrow("LINE_PUSH_DAILY_LIMIT"); expect(post).toHaveBeenCalledTimes(2); });
  it("atomically reserves one budget across concurrent distinct send callers", async () => { const { env, post } = setup(), results = await Promise.allSettled(["a", "b", "c"].map(text => pushText(env, TARGET, text))); expect(results.filter(x => x.status === "fulfilled")).toHaveLength(2); expect(results.filter(x => x.status === "rejected")).toHaveLength(1); expect(post).toHaveBeenCalledTimes(2); });
  it("never refunds the API high-water mark when a later usage response decreases", async () => { const { env, post } = setup(); vi.stubGlobal("fetch", withPushPreflight(post, 199)); await pushMessages(env, TARGET, MESSAGE); vi.stubGlobal("fetch", withPushPreflight(post, 0)); await expect(pushText(env, TARGET, "different")).rejects.toThrow("LINE_FREE_QUOTA_EXHAUSTED"); expect(post).toHaveBeenCalledTimes(1); });
  it("requires a fresh monthly review, retains old attempts and does not reset the Taipei day across a billing boundary", async () => {
    vi.useFakeTimers(); vi.setSystemTime(new Date("2026-09-30T23:30:00Z")); const { env, post } = setup(); env.LINE_FREE_PUSH_POLICY = syntheticPushPolicy({ billing_month: "2026-09", billing_timezone: "UTC" }); await pushText(env, TARGET, "before boundary");
    vi.setSystemTime(new Date("2026-10-01T00:30:00Z")); await expect(pushText(env, TARGET, "after boundary")).rejects.toThrow("LINE_FREE_PLAN_REVIEW_INVALID_OR_EXPIRED");
    env.LINE_FREE_PUSH_POLICY = syntheticPushPolicy({ billing_month: "2026-10", billing_timezone: "UTC" }); await expect(pushText(env, TARGET, "before boundary")).rejects.toThrow("LINE_PUSH_ALREADY_ATTEMPTED");
    await pushText(env, TARGET, "after boundary"); await expect(pushText(env, TARGET, "third")).rejects.toThrow("LINE_PUSH_DAILY_LIMIT"); expect(post).toHaveBeenCalledTimes(2);
  });
  it.each(["failBudgetCommit", "loseBudgetAck"])("does not send after %s; atomic failure and committed uncertainty stay distinct", async fault => {
    const { env, h, post } = setup({ [fault]: true }); await expect(pushMessages(env, TARGET, MESSAGE)).rejects.toThrow("LINE_PUSH_BUDGET_UNAVAILABLE"); expect(post).not.toHaveBeenCalled(); const store = LEDGER(h);
    if (fault === "failBudgetCommit") { expect(store.size).toBe(0); await pushMessages(env, TARGET, MESSAGE); expect(post).toHaveBeenCalledTimes(1); } else { expect(store.has("push:ledger")).toBe(true); await expect(pushMessages(env, TARGET, MESSAGE)).rejects.toThrow("LINE_PUSH_ALREADY_ATTEMPTED"); expect(post).not.toHaveBeenCalled(); }
  });
  it.each(["missing", "malformed", "calendar", "timezone"])("does not reconstruct/reset %s ledger state", async mutation => {
    const { env, h, post } = setup(); await pushMessages(env, TARGET, MESSAGE); const store = LEDGER(h), ledger = store.get("push:ledger") as any;
    if (mutation === "missing") store.delete("push:ledger"); else if (mutation === "malformed") store.set("push:ledger", { ...ledger, reserved_month: false }); else if (mutation === "calendar") store.set("push:ledger", { ...ledger, day: "2000-02-31" }); else env.LINE_FREE_PUSH_POLICY = syntheticPushPolicy({ billing_timezone: "Asia/Tokyo" });
    await expect(pushText(env, TARGET, "different")).rejects.toThrow("LINE_PUSH_LEDGER"); expect(post).toHaveBeenCalledTimes(1);
  });
  it.each(["network", "http", "redirect", "conflict", "quota_rejected"])("retains reservation on %s failure, without exposing provider error content", async fault => {
    const { env, h } = setup(), codeMap: Record<string, number> = { http: 503, redirect: 307, conflict: 409, quota_rejected: 429 };
    const post = vi.fn(async () => fault === "network" ? (() => { throw new Error("SYNTHETIC_PRIVATE_TRANSPORT"); })() : new Response("SYNTHETIC_PRIVATE_BODY", { status: codeMap[fault], headers: { "x-line-request-id": "SYNTHETIC_PRIVATE_HEADER", location: "https://not-line.invalid/" } }));
    vi.stubGlobal("fetch", withPushPreflight(post)); await expect(pushMessages(env, TARGET, MESSAGE)).rejects.toMatchObject({ message: fault === "network" ? "LINE_PUSH_TRANSPORT_UNCERTAIN" : `V21_LINE_PUSH_${codeMap[fault]}` });
    await expect(pushMessages(env, TARGET, MESSAGE)).rejects.toThrow("LINE_PUSH_ALREADY_ATTEMPTED"); expect(post).toHaveBeenCalledTimes(1); expect(LEDGER(h).has("push:ledger")).toBe(true);
  });
  it("bounds a stalled preflight and does not issue a late POST after it resolves", async () => {
    vi.useFakeTimers(); const { env, h } = setup(); let resolve!: (value: Response) => void; const network = vi.fn(() => new Promise<Response>(yes => { resolve = yes; })); vi.stubGlobal("fetch", network);
    const stopped = expect(pushMessages(env, TARGET, MESSAGE)).rejects.toThrow("LINE_PUSH_DEADLINE_EXCEEDED"); await vi.advanceTimersByTimeAsync(PUSH_DEADLINE_MS + 1); await stopped;
    resolve(Response.json({ userId: SYNTHETIC_BOT_ID })); await vi.advanceTimersByTimeAsync(0); expect(network).toHaveBeenCalledTimes(1); expect(h.stores.size).toBe(0);
  });
  it("bounds an ambiguous POST without retrying or refunding its reservation", async () => {
    vi.useFakeTimers(); const { env, h } = setup(), post = vi.fn(async () => new Promise<Response>(() => {})), network = withPushPreflight(post); vi.stubGlobal("fetch", network);
    const stopped = expect(pushMessages(env, TARGET, MESSAGE)).rejects.toThrow("LINE_PUSH_DEADLINE_EXCEEDED"); await vi.waitFor(() => expect(post).toHaveBeenCalledTimes(1)); await vi.advanceTimersByTimeAsync(PUSH_DEADLINE_MS + 1); await stopped;
    expect(network.mock.calls[3]![1]!.signal!.aborted).toBe(true); expect(LEDGER(h).has("push:ledger")).toBe(true); await expect(pushMessages(env, TARGET, MESSAGE)).rejects.toThrow("LINE_PUSH_ALREADY_ATTEMPTED"); expect(post).toHaveBeenCalledTimes(1);
  });
});
