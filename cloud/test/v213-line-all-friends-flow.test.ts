/// <reference types="node" />
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  FRIEND_AI_BUSY_REPLY,
  FRIEND_AI_DAY_LIMIT_REPLY,
  FRIEND_AI_MINUTE_LIMIT_REPLY,
  FRIEND_AI_OWN_BUSY_REPLY,
  FRIEND_EDUCATION_SENTENCE,
  FRIEND_KV_ACTION_LIMIT_REPLY,
  FRIEND_PORTFOLIO_REFUSAL,
  FRIEND_RATE_REPLY,
  FRIEND_SERVICE_BUSY_REPLY,
  OWNER_ONLY_REPLY,
} from "../src/v211/line-access";
import { FRIEND_MODEL_PER_DAY, FRIEND_MODEL_PER_MINUTE } from "../src/v213/friend-qa-gate";
import { getOwnerPushTarget } from "../src/v21/owner-storage";
import { edgeReadiness } from "../src/v213/readiness";
import {
  FRIEND_A,
  FRIEND_B,
  FRIEND_C,
  MODEL_ANSWER,
  OWNER_USER,
  QUESTION,
  lineFixture,
  type FixtureOptions,
} from "./line-all-friends-fixture";

type Fixture = Awaited<ReturnType<typeof lineFixture>>;
const open: Fixture[] = [];
async function fixture(options: FixtureOptions = {}): Promise<Fixture> {
  for (const previous of open.splice(0)) previous.restore();
  const f = await lineFixture(options);
  open.push(f);
  return f;
}
const ALL = { mode: "all_friends" } satisfies FixtureOptions;
const OWNER_ONLY_MODES: Array<string | undefined> = [
  undefined,
  "owner_only",
  "",
  "ALL_FRIENDS",
  " all_friends",
  "all_friends ",
  "all-friends",
  "true",
  "1",
  "allowlist",
];

beforeEach(() => {
  // Fixed clock: Taipei 2026-10-12 04:00:30, a minute and a day boundary away from nothing special.
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-10-12T04:00:30+08:00"));
});
afterEach(() => {
  for (const f of open.splice(0)) f.restore();
  vi.restoreAllMocks();
  vi.useRealTimers();
});

/** A model that blocks every call until released, so a request can be held in flight. */
function heldModel(f: Fixture) {
  const resolvers: Array<() => void> = [];
  let holding = true;
  const answer = () => new Response(JSON.stringify({ choices: [{ message: { content: MODEL_ANSWER } }] }));
  f.model.handler = () => (holding ? new Promise<Response>((resolve) => resolvers.push(() => resolve(answer()))) : Promise.resolve(answer()));
  return {
    hold: () => {
      holding = true;
    },
    release: () => {
      holding = false;
      for (const resolve of resolvers.splice(0)) resolve();
    },
  };
}

const acquireCalls = (f: Fixture) => f.gate?.calls.filter((call) => call.action === "acquire") ?? [];

describe("rollback switch: anything but exactly all_friends is today's owner-only behaviour", () => {

  it("pairing enrolment keeps working for anyone while no owner is paired, in both modes", async () => {
    for (const mode of ["owner_only", "all_friends"]) {
      const f = await fixture({ mode, ownerPaired: false });
      await f.deliver(FRIEND_A, "配對 abcdefgh12");
      expect(f.replies.map((reply) => reply.text)).toEqual(["配對碼無效或已停用。"]);
    }
  });


  it("readiness reports the access mode without touching storage", async () => {
    const trap = new Proxy({}, { get() { throw new Error("READINESS_MUST_NOT_TOUCH_STORAGE"); } });
    const version = "12345678-1234-1234-1234-123456789abc";
    for (const [mode, expected] of [[undefined, "owner_only"], ["all_friends", "all_friends"], ["x", "owner_only"]] as const) {
      const response = await edgeReadiness(
        new Request(`https://synthetic.workers.dev/v213/readiness?challenge=${"1".repeat(32)}&expected_version=${version}`),
        { CF_VERSION_METADATA: { id: version }, V213_LINE_ACCESS_MODE: mode, PUBLIC_CACHE: trap, V213_FRIEND_QA_GATE: trap } as never,
      );
      expect(response.status).toBe(200);
      expect(await response.json()).toMatchObject({ ready: true, no_write: true, line_access_mode: expected });
    }
  });
});

describe("all_friends: public features for every direct-chat friend", () => {

  it("greets a new friend with the public text (no notification or pairing line) and not twice for a redelivery", async () => {
    const f = await fixture(ALL);
    await f.deliver(FRIEND_A, null, { type: "follow", eventId: "synthetic-follow-1" });
    await f.deliver(FRIEND_A, null, { type: "follow", eventId: "synthetic-follow-1" });
    expect(f.replies).toHaveLength(1);
    expect(f.replies[0]?.text).toContain(FRIEND_EDUCATION_SENTENCE);
    expect(f.replies[0]?.text).not.toContain("通知狀態");
    expect(f.replies[0]?.text).not.toContain("配對");
    expect(f.writes()).toBe(0);
    await f.deliver(OWNER_USER, null, { type: "follow" });
    expect(f.replies[1]?.text).toContain("通知狀態");
  });


  it("ignores groups and rooms before any storage in every mode", async () => {
    for (const mode of ["all_friends", "owner_only"]) {
      const f = await fixture({ mode });
      await f.deliver(FRIEND_A, "說明", { sourceType: "group" });
      await f.deliver(FRIEND_A, QUESTION, { sourceType: "room" });
      expect(f.replies).toHaveLength(0);
      expect(f.writes()).toBe(0);
      expect(f.gate?.calls).toHaveLength(0);
    }
  });

  it("never pushes, and the owner stays the only push target", async () => {
    const f = await fixture(ALL);
    await f.deliver(FRIEND_A, QUESTION);
    await f.deliver(FRIEND_B, "刪除我的資料");
    await f.deliver(FRIEND_C, null, { type: "follow" });
    expect(f.urls.some((url) => url.includes("/push"))).toBe(false);
    expect((await getOwnerPushTarget(f.env as never))?.lineUserId).toBe(OWNER_USER);
  });
});

describe("all_friends: owner-only features refuse a friend and leak nothing", () => {
  it.each(["取消配對", "取消配对", "unpair", "通知狀態", "通知状态", "notification status"])("%s gets the neutral owner-only text", async (text) => {
    const f = await fixture(ALL);
    const pairing = [...f.privateKv.values];
    await f.deliver(FRIEND_A, text);
    expect(f.replies.map((reply) => reply.text)).toEqual([OWNER_ONLY_REPLY]);
    expect([...f.privateKv.values]).toEqual(pairing);
    expect(f.spies.privateDelete).not.toHaveBeenCalled();
    expect(f.spies.privatePut).not.toHaveBeenCalled();
    expect(f.spies.securityPut).not.toHaveBeenCalled();
    expect(OWNER_ONLY_REPLY).not.toMatch(/PAIRED|已配對|未配對/);
  });

  it("answers identically whether or not an owner exists", async () => {
    const withOwner = await fixture(ALL);
    await withOwner.deliver(FRIEND_A, "通知狀態");
    await withOwner.deliver(FRIEND_A, "取消配對");
    const seen = withOwner.replies.map((reply) => reply.text);
    const noOwner = await fixture({ ...ALL, ownerPaired: false });
    await noOwner.deliver(FRIEND_A, "通知狀態");
    await noOwner.deliver(FRIEND_A, "取消配對");
    expect(seen).toHaveLength(2);
    expect(noOwner.replies.map((reply) => reply.text)).toEqual(seen);
  });

  it("stays silent and writes nothing for a pairing attempt while an owner is paired", async () => {
    const f = await fixture(ALL);
    await f.deliver(FRIEND_A, "配對 abcdefgh12");
    expect(f.replies).toHaveLength(0);
    expect(f.writes()).toBe(0);
    expect(f.gate?.calls).toHaveLength(0);
  });




  it("caps the KV-writing data commands per friend per Taipei day", async () => {
    const f = await fixture(ALL);
    for (let index = 0; index < 5; index += 1) await f.deliver(FRIEND_A, "刪除我的資料");
    expect(f.replies.every((reply) => reply.text.includes("已刪除"))).toBe(true);
    await f.deliver(FRIEND_A, "刪除我的資料");
    expect(f.replies.at(-1)?.text).toBe(FRIEND_KV_ACTION_LIMIT_REPLY);
    await f.deliver(FRIEND_B, "刪除我的資料");
    expect(f.replies.at(-1)?.text).toContain("已刪除");
  });
});




