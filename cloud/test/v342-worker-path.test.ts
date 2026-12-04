import { describe, it, expect, vi } from "vitest";
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { V342_SEC_CORE, processAuthorizedLineEvent, type V211Env } from "../src/v213/v342-line";
import { v342SecLineAnswer } from "../src/v213/v342-sec-growth";
import { asKv, MemoryKv } from "./fake-kv";

const V211_GENERAL_QA = Symbol("v213.request-scoped-general-qa"), receipts = resolve(process.cwd(), "../../receipts");
const HAS_RECEIPTS = existsSync(join(receipts, "b37-e2e-cycle-2-kv.json"));
const data = (HAS_RECEIPTS ? JSON.parse(readFileSync(join(receipts, "b37-e2e-cycle-2-kv.json"), "utf8")).objects : { "snapshot:current": "{}" }) as Record<string, string>;
const doc = (HAS_RECEIPTS ? JSON.parse(data[`snapshot:${JSON.parse(data["snapshot:current"]!).run_id}:v213:top20-report:latest`]!) : { generated_at: "", ranks: [] }) as { generated_at: string; ranks: { ticker: string }[] };
const mkKv = (init: Record<string, string> = {}) => { const m = new MemoryKv(); for (const [k, v] of Object.entries(init)) m.values.set(k, v); return asKv(m); };

describe.skipIf(!HAS_RECEIPTS)("B37 actual v211 LINE event branch with offline stub-only replies", () => {
  it("Top20 + company + arbitrary free-form never reach gateway/model nor a real LINE endpoint", async () => {
    vi.useFakeTimers({ toFake: ["Date"] }); vi.setSystemTime(new Date(doc.generated_at));
    const sent: string[] = []; let externalCalls = 0, modelCalls = 0;
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input) !== "https://api.line.me/v2/bot/message/reply") throw new Error("NETWORK_FORBIDDEN");
      externalCalls++; sent.push((JSON.parse(String(init?.body)) as { messages: { text: string }[] }).messages.map(x => x.text ?? JSON.stringify(x)).join("\n")); return new Response("{}", { status: 200 });
    });
    const env = { PUBLIC_CACHE: mkKv(data), TENANT_PRIVATE_CACHE: mkKv(), EPHEMERAL_SECURITY_CACHE: mkKv(), V342_SEC_ONLY_MODE: "true", V342_OFFLINE_PREVIEW_ONLY: "false", LINE_CHANNEL_SECRET: "SYNTHETIC_NOT_REAL", LINE_CHANNEL_ACCESS_TOKEN: "SYNTHETIC_NOT_REAL", [V342_SEC_CORE]: v342SecLineAnswer, [V211_GENERAL_QA]: async () => { modelCalls++; throw new Error("MODEL_CALLED"); } } as unknown as V211Env;
    const ctx = { waitUntil: () => { throw new Error("JOB_LANE_FORBIDDEN"); } } as unknown as ExecutionContext;
    const run = (text: string) => processAuthorizedLineEvent(env, ctx, { type: "message", replyToken: "SYNTHETIC_NOT_REAL", message: { id: "SYNTHETIC_NOT_REAL", type: "text", text } }, "SYNTHETIC_NOT_REAL");
    try {
      for (const cmd of ["Top20", `Top20 公司 ${doc.ranks[0]!.ticker}`, "請問明年股價會漲多少？", "期權"]) await run(cmd);
      expect(modelCalls).toBe(0); expect(externalCalls).toBe(4);
      expect(sent[0]).toContain("SEC 財報成長 Top20"); expect(sent[0]).toContain("無報價"); expect(sent[1]).toContain("SEC 公司分析"); expect(sent[2]).toContain("自由問答已停用"); expect(sent[3]).toContain("原有 B8.2 期權卡片來源"); expect(sent[3]).toContain("來源日期：UNKNOWN");
      ([["v342-worker-top20-render.txt", sent[0]!], ["v342-worker-company-render.txt", sent[1]!], ["v342-worker-qa-disabled-render.txt", sent[2]!], ["b37-worker-options-stale-render.txt", sent[3]!]] as const).forEach(([f, c]) => writeFileSync(join(receipts, f), c, "utf8"));
    } finally { fetchMock.mockRestore(); vi.useRealTimers(); }
  });
});
