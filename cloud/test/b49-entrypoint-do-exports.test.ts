import { describe, expect, it } from "vitest";
import {
  V213BroadcastDedupe as V342Broadcast,
  V213FreeRelayRoute as V342FreeRelay,
  V213FriendQaGate as V342FriendGate,
} from "../src/v213/v342-production-worker";
import { V213BroadcastDedupe as OriginalBroadcast } from "../src/v213/broadcast-dedupe";
import { V213FreeRelayRoute as OriginalFreeRelay } from "../src/v213/free-relay";
import { V213FriendQaGate as OriginalFriendGate } from "../src/v213/friend-qa-gate";

// B49: preserve every B8.2 production Durable Object binding class by name,
// not merely the class's source-module export. This catches the B48R-01 P0.
describe("B49 v342 deployment entrypoint retains all B8.2 Durable Object classes", () => {
  it("exports the unchanged broadcast dedupe class", () => {
    expect(V342Broadcast).toBe(OriginalBroadcast);
  });
  it("exports the unchanged free-relay route class even when relay is disabled", () => {
    expect(V342FreeRelay).toBe(OriginalFreeRelay);
  });
  it("exports the unchanged friend admission gate even though Q&A is disabled", () => {
    expect(V342FriendGate).toBe(OriginalFriendGate);
  });
});
