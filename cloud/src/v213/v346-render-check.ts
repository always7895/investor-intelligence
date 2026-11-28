/** T14: signed dry run. Drives every menu route through the real LINE event path from the current seal.
 * Replies are captured by a scoped fetcher on the dry env (only the two reply functions use it: any other fetch on a render route is not covered and would reach the network), and tenant/security KV is an in-memory stand-in: 0 LINE calls; the route's admin nonce is the only KV write (1 PUT per call). */
import { processAuthorizedLineEvent, type V211Env } from "../v211/worker";
import { V342_RICH_MENU_ACTIONS } from "./v342-menu";

const EXTRA_ROUTES = ["選單", "系統狀態", "公司查詢", "宏觀產業分析", "期權教學", "全球期權來源狀態"] as const;
export const V346_RENDER_ROUTES: readonly string[] = [...new Set([...V342_RICH_MENU_ACTIONS.map(a => a.text), ...EXTRA_ROUTES])];
const REPLY_URL = "https://api.line.me/v2/bot/message/reply";

function memoryKv(): KVNamespace {
  const m = new Map<string, string>();
  return { get: async (k: string) => m.get(k) ?? null, put: async (k: string, v: string) => { m.set(k, v); },
    delete: async (k: string) => { m.delete(k); }, list: async () => ({ keys: [], list_complete: true }) } as unknown as KVNamespace;
}

export async function renderCheckV346(env: V211Env): Promise<{ ok: boolean; routes: number; failed: string[]; line_calls: 0 }> {
  const failed: string[] = [];
  for (const text of V346_RENDER_ROUTES) {
    let replies = 0;
    // Scoped fetcher on the dry env only: globalThis.fetch is never touched, so concurrent requests are unaffected.
    const stub = (async (input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input) !== REPLY_URL) throw new Error("RENDER_CHECK_NETWORK_FORBIDDEN");
      replies += (JSON.parse(String(init?.body)) as { messages: unknown[] }).messages.length;
      return new Response("{}", { status: 200 });
    }) as typeof fetch;
    try {
      const dry = { ...env, TENANT_PRIVATE_CACHE: memoryKv(), EPHEMERAL_SECURITY_CACHE: memoryKv(), LINE_CHANNEL_ACCESS_TOKEN: "RENDER_CHECK_DRY_RUN", LINE_REPLY_FETCH: stub } as V211Env;
      const stubCtx = { waitUntil: () => { throw new Error("RENDER_CHECK_JOB_LANE_FORBIDDEN"); } } as unknown as ExecutionContext;
      await processAuthorizedLineEvent(dry, stubCtx,
        { type: "message", replyToken: "RENDER_CHECK", message: { id: "RENDER_CHECK", type: "text", text } } as never, "render-check");
      if (replies === 0) failed.push(text);
    } catch { failed.push(text); }
  }
  return { ok: failed.length === 0, routes: V346_RENDER_ROUTES.length, failed, line_calls: 0 };
}
