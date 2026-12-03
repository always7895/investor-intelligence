// V3.4.3: company Flex card, bare-ticker routing and the 8 h 30 min option freshness, through the real v342 modules on a sealed
// MemoryKv snapshot. Option rows are the byte-pinned producer slice cloud/test/fixtures/v13-nordic-options.json (SIVE.ST, SYNTHUS00).
// October clock + pre-V30 catalog, exactly like v13-nordic-options-operator-accepted.test.ts. No network.
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { asKv, MemoryKv } from "./fake-kv";
import { sealUnboundReport } from "./sealed-report-migration";
import { SNAPSHOT_SEAL_KEY } from "../src/v213/snapshot-seal";

type Doc = Record<string, any>;
const CATALOG_MODULE = "../../config/public-options-provider-candidates.json";
const historical = JSON.parse(readFileSync(resolve(__dirname, "fixtures/options-provider-catalog-pre-v30.json"), "utf-8")) as Doc;
const fixture = JSON.parse(readFileSync(resolve(__dirname, "fixtures/v13-nordic-options.json"), "utf-8")) as Doc;
const secReport = JSON.parse(readFileSync(resolve(__dirname, "../../tests/golive/fixtures/kv-prior/k013.bin"), "utf-8")) as Doc;
const clone = <T>(v: T): T => JSON.parse(JSON.stringify(v)) as T;
const GENERATED = "2026-10-19T08:00:00Z";
const NOW = Date.parse("2026-10-19T08:05:00Z");
const RUN = "20261019T080000Z-abcdefabcde3";
const NASDAQ_UNADMITTED: Doc = {
  id: "nasdaq_public_option_chain", name: "Nasdaq public option-chain pages", authority: "Nasdaq", jurisdictions: ["US"],
  data_roles: ["delayed_quotes_candidate", "contract_reference"], official_url: "https://www.nasdaq.com/market-activity/stocks",
  rights_evidence_url: "https://www.nasdaq.com/market-activity/quotes/option-chain", rights_status: "review_before_enable",
  automated_access_allowed: null, rights_reviewed_at: null, review_notes: "Automated API access remains unverified.",
  adapter_status: "not_implemented", runtime_enabled: false, line_quote_eligible: false,
};
const sha = async (text: string) => Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text))),
  b => b.toString(16).padStart(2, "0")).join("");

async function world() {
  const catalog = clone(historical);
  catalog.providers = catalog.providers.map((p: Doc) => (p.id === "nasdaq_public_option_chain" ? clone(NASDAQ_UNADMITTED) : p));
  vi.resetModules();
  vi.doMock(CATALOG_MODULE, () => ({ default: catalog }));
  return {
    sec: await import("../src/v213/v342-sec-growth"),
    card: await import("../src/v213/v342-company-card"),
    legacy: await import("../src/v213/v342-options-legacy"),
    core: await import("../src/core"),
    status: await import("../src/v213/status-labels"),
    age: await import("../src/v213/options-max-age"),
  };
}

function report(): Doc {
  const r = clone(secReport);
  r.generated_at = GENERATED;
  r.coverage.sec_identity_retrieved_at = "2026-10-19T07:50:00Z";
  r.coverage.sec_annual_retrieved_at = "2026-10-19T07:50:00Z";
  return r;
}

/** Sealed KV holding the v342 report; option blobs are present only when `optionsAt` is given. */
async function envWith(optionsAt: string | null, shards?: Doc[], extraLazy: Record<string, string> = {}) {
  const kv = new MemoryKv();
  kv.values.set("v213:top20-report:latest", JSON.stringify(report()));
  kv.values.set("last_successful_pipeline_timestamp", GENERATED);
  await sealUnboundReport(kv, RUN);
  if (optionsAt !== null) {
    const sealKey = `snapshot:${RUN}:${SNAPSHOT_SEAL_KEY}`;
    const seal = JSON.parse(kv.values.get(sealKey)!);
    // shards[0] = v213:options:v2, shards[1] = v213:options:v2:s1, shards[2] = v213:options:v2:s2; default = the old single key
    const bodies = shards ?? [fixture.both.options];
    for (const [i, options] of bodies.entries()) {
      const body = JSON.stringify({ schema: "v213-options-v2", generated_at: optionsAt, options });
      const digest = await sha(body);
      seal.objects[["v213:options:v2", "v213:options:v2:s1", "v213:options:v2:s2"][i]!] = { sha256: digest, utf8_bytes: new TextEncoder().encode(body).byteLength };
      kv.values.set(`blob:v1:${digest}`, body);
    }
    for (const [key, body] of Object.entries(extraLazy)) {
      const digest = await sha(body);
      seal.objects[key] = { sha256: digest, utf8_bytes: new TextEncoder().encode(body).byteLength };
      kv.values.set(`blob:v1:${digest}`, body);
    }
    const text = JSON.stringify(seal);
    kv.values.set(sealKey, text);
    const pointer = JSON.parse(kv.values.get("snapshot:current")!);
    pointer.seal_sha256 = await sha(text);
    kv.values.set("snapshot:current", JSON.stringify(pointer));
  }
  return { PUBLIC_CACHE: asKv(kv), V21_TOP20_MAX_AGE_SECONDS: "7200", V213_LINE_PRESENTATION: "flex" } as any;
}
const flat = (x: unknown) => JSON.stringify(x);

beforeEach(() => { vi.useFakeTimers({ toFake: ["Date"] }); vi.setSystemTime(NOW); });
afterEach(() => { vi.useRealTimers(); vi.doUnmock(CATALOG_MODULE); });

describe("company Flex card", () => {
  it("renders NO_QUOTE, the SEC filing dates and the not-investment-advice line for a ranked company", async () => {
    const w = await world();
    const rank = secReport.ranks[0];
    const messages = w.card.buildV342CompanyMessages(report() as any, rank.ticker.toLowerCase(), { hasOptionCard: true })!;
    expect(messages).toHaveLength(1);
    expect(messages[0]!.type).toBe("flex");
    const shown = flat(w.status.localizeLineMessages(messages));
    expect(shown).toContain("無報價");
    expect(shown).toContain(rank.filed);
    expect(shown).toContain(rank.period_end);
    expect(shown).toContain("非投資建議");
    expect(shown).toContain(`#${rank.rank}/20`);
    expect(shown).toContain(`${rank.ticker} 期權`);
    expect((messages[0] as any).altText.length).toBeLessThanOrEqual(60);
    expect(flat((messages[0] as any).contents).length).toBeLessThan(28000);
    // no price, target or forecast field
    expect(shown).not.toMatch(/目標價：|last_price|market_cap/);
  });
  it("covers the unbound and unverified states without numbers and is null outside the 61-name cohort", async () => {
    const w = await world();
    const unbound = secReport.universe.find((x: Doc) => x.state === "SEC_IDENTITY_NO_BOUND_ANNUAL_FACTS").ticker;
    const unverified = secReport.universe.find((x: Doc) => x.state === "SEC_US_LISTING_IDENTITY_UNVERIFIED").ticker;
    for (const t of [unbound, unverified]) {
      const shown = flat(w.card.buildV342CompanyMessages(report() as any, t)!);
      expect(shown).toContain("缺資料≠零成長");
      expect(shown).toContain("無報價");
      expect(shown).not.toContain("年度營收 YoY");
    }
    expect(w.card.buildV342CompanyMessages(report() as any, "NOTINUNIVERSE")).toBeNull();
  });
  it("Top20 公司 <T> now returns the card; the text builder stays as a fallback", async () => {
    const w = await world();
    const env = await envWith(null);
    const out = await w.sec.v342SecLineAnswer(env, w.core.parseQuery("Top20 公司 " + secReport.ranks[1].ticker));
    expect(Array.isArray(out)).toBe(true);
    expect((out as any)[0].type).toBe("flex");
    expect(w.sec.formatV342Company(report() as any, secReport.ranks[1].ticker)).toContain("無報價");
  });
});

describe("bare-ticker routing", () => {
  it("answers a ranked SEC company with the card (no option data present)", async () => {
    const w = await world();
    const env = await envWith(null);
    for (const text of ["AAOI", "aaoi", "Aaoi"]) {
      const out = (await w.sec.v342SecLineAnswer(env, w.core.parseQuery(text))) as any[];
      expect(Array.isArray(out), text).toBe(true);
      expect(out[0].type).toBe("flex");
      expect(flat(out)).toContain("AAOI");
      expect(flat(out)).not.toContain("AAOI 期權");       // no option card exists, so no option button
    }
  });
  it("answers an option-only symbol (SIVE.ST) with the option card, and adds it to a company card when both exist", async () => {
    const w = await world();
    const env = await envWith(GENERATED);
    const sive = (await w.sec.v342SecLineAnswer(env, w.core.parseQuery("sive.st"))) as any[];
    expect(Array.isArray(sive)).toBe(true);
    expect(sive.some(m => m.type === "flex")).toBe(true);
    expect(flat(sive)).toContain("SIVE");
    for (const text of ["SIVE.ST", "SIVE", "sive"]) {
      const bare = (await w.sec.v342SecLineAnswer(env, w.core.parseQuery(text))) as any[];
      expect(flat(bare), text).toContain("SIVE");
      expect(bare.some(m => m.type === "flex"), text).toBe(true);
    }
  });
  it("never catches normal words, commands, unknown symbols or short lowercase tokens", async () => {
    const w = await world();
    const env = await envWith(GENERATED);
    for (const text of ["hello", "Hello", "thanks", "help", "HELP", "status", "price", "what", "zzzzz", "on", "it",
      "ok", "OK", "test", "請問明年股價會漲多少", "hello world", "NVDA 會漲嗎", "期權", "Top20 文字 x", "a"]) {
      const out = await w.sec.v342SecLineAnswer(env, w.core.parseQuery(text));
      expect(out === null || (Array.isArray(out) === false && typeof out === "string" && !out.includes("SEC 公司分析")), text).toBe(true);
    }
    // v3.4.8 T13: a symbol-shaped unknown token (capitals as typed) gets a named reason, not the generic reply
    const unknown = await w.sec.v342SecLineAnswer(env, w.core.parseQuery("ZZZZ"));
    expect(JSON.stringify(unknown)).toContain("UNKNOWN_SYMBOL");
    expect(w.sec.v342BareTickerToken("hello world")).toBeNull();
    expect(w.sec.v342BareTickerToken("on")).toBeNull();
    expect(w.sec.v342BareTickerToken("ON")).toBe("ON");
    expect(w.sec.v342BareTickerToken("sive")).toBe("SIVE");
    expect(w.sec.v342BareTickerToken("help")).toBeNull();
    expect(w.sec.v342BareTickerToken("HELP")).toBeNull();
    expect(w.sec.v342BareTickerToken("123")).toBeNull();
  });
});

describe("option freshness is 8 h 30 min on the v342 path only", () => {
  const stampAt = (hoursAgo: number) => new Date(NOW - hoursAgo * 3600_000).toISOString().replace(/\.\d{3}Z$/, "Z");
  it("pure status: fresh at 8 h 29 min, STALE past 8 h 30 min, future still invalid", async () => {
    const w = await world();
    expect(w.legacy.v342OriginalOptionsSourceStatus({ generated_at: stampAt(8.4) }, NOW).reason).toBe("FRESH");
    expect(w.legacy.v342OriginalOptionsSourceStatus({ generated_at: stampAt(8.6) }, NOW).reason).toBe("STALE");
    expect(w.legacy.v342OriginalOptionsSourceStatus({ generated_at: stampAt(-1) }, NOW).fresh).toBe(false);
  });
  it("the age limit is a per-call argument: the helpers hold no module state", async () => {
    const w = await world();
    expect(w.age.OPTIONS_MAX_AGE_DEFAULT_MS).toBe(6 * 3600_000);
    expect(w.age.V342_OPTIONS_MAX_AGE_MS).toBe(8.5 * 3600_000);
    expect(w.age.optionsMaxAgeHoursText()).toBe("6");
    expect(w.age.optionsMaxAgeHoursText(w.age.V342_OPTIONS_MAX_AGE_MS)).toBe("8.5");
    expect("optionsMaxAgeMs" in w.age).toBe(false);
    expect("withOptionsMaxAge" in w.age).toBe(false);
  });
  it("concurrent answers never see each other's limit: a 7 h old set is a card on the v342 path and stale on the plain v213 path, in either order", async () => {
    const w = await world();
    const menu = await import("../src/v213/v342-public-answer");
    vi.setSystemTime(NOW + 7 * 3600_000 - 5 * 60_000);
    const env = await envWith(GENERATED);
    const query = w.core.parseQuery("SIVE.ST 期權");
    const plain = () => menu.v213PublicLineAnswer(env, query);
    const widened = () => w.legacy.v342LegacyOptionsAnswer(env, query);
    for (const order of [[plain, widened], [widened, plain]] as const) {
      const [a, b] = await Promise.all([order[0](), order[1]()]);
      const byName = new Map<unknown, unknown>([[order[0], a], [order[1], b]]);
      expect(flat(byName.get(plain))).toContain("超過 6 小時");
      expect(flat(byName.get(widened))).not.toContain("已逾時");
      expect(flat(byName.get(widened))).toContain("SIVE.ST");
      expect(flat(byName.get(widened))).not.toContain("超過 6 小時");
    }
    // nothing is left behind after the widened answers: the plain path is still 6 h
    expect(flat(await plain())).toContain("超過 6 小時");
  });
  it("a 7 h old row-set is still served as a card on the v342 path; a 9 h old one is refused", async () => {
    const w = await world();
    // the option rows keep their own 08:00 timestamps; the clock moves to 7 h later (15:00Z) and 9 h later (17:00Z)
    vi.setSystemTime(NOW + 7 * 3600_000 - 5 * 60_000);
    const fresh7 = await w.legacy.v342OptionCardFor(await envWith(GENERATED), "SIVE.ST");
    expect(fresh7 !== null && fresh7.some(m => m.type === "flex")).toBe(true);
    vi.setSystemTime(NOW + 9 * 3600_000 - 5 * 60_000);
    expect(await w.legacy.v342OptionCardFor(await envWith(GENERATED), "SIVE.ST")).toBeNull();
    const refusal = await w.legacy.v342LegacyOptionsAnswer(await envWith(GENERATED), w.core.parseQuery("SIVE.ST 期權"));
    expect(typeof refusal).toBe("string");
    expect(refusal as string).toContain("STALE");
    expect(refusal as string).not.toContain("PAUSED");
  });
});

describe("sharded option bodies and the not-covered message", () => {
  const split = () => ({ s0: { "SYNTHUS00": fixture.both.options["SYNTHUS00"] }, s1: { "SIVE.ST": fixture.both.options["SIVE.ST"] } });
  it("finds a ticker in shard 1 (card) and still reads the old single-key seal", async () => {
    const w = await world();
    const { s0, s1 } = split();
    const env = await envWith(GENERATED, [s0, s1]);
    const viaShard = await w.legacy.v342OptionCardFor(env, "SIVE.ST");
    expect(viaShard !== null && viaShard.some(m => m.type === "flex")).toBe(true);
    const bare = (await w.sec.v342SecLineAnswer(env, w.core.parseQuery("sive.st"))) as any[];
    expect(bare.some(m => m.type === "flex")).toBe(true);
    const typed = await w.legacy.v342LegacyOptionsAnswer(env, w.core.parseQuery("SIVE.ST 期權"));
    expect(Array.isArray(typed)).toBe(true);
    const old = await w.legacy.v342OptionCardFor(await envWith(GENERATED), "SIVE.ST");
    expect(old !== null && old.some(m => m.type === "flex")).toBe(true);
    // a third shard is read too
    const env3 = await envWith(GENERATED, [s0, {}, s1]);
    const third = await w.legacy.v342OptionCardFor(env3, "SIVE.ST");
    expect(third !== null && third.some(m => m.type === "flex")).toBe(true);
  });
  it("a dropped SEC company still gets its card plus a reasoned message with the option as-of; never a blank", async () => {
    const w = await world();
    const { s0, s1 } = split();
    const env = await envWith(GENERATED, [s0, s1]);
    const out = (await w.sec.v342SecLineAnswer(env, w.core.parseQuery("AAOI"))) as any[];
    expect(out[0].type).toBe("flex");
    const last = out[out.length - 1];
    expect(last.type).toBe("text");
    expect(last.text).toContain("本輪期權資料未收錄");
    expect(last.text).toContain("AAOI");
    expect(last.text).toContain(GENERATED);
    expect(flat(out)).not.toContain("AAOI 期權");
    const typed = await w.legacy.v342LegacyOptionsAnswer(env, w.core.parseQuery("AAOI 期權"));
    expect(flat(typed)).toContain("本輪期權資料未收錄");
    expect(flat(typed)).toContain(GENERATED);
    // no option source at all: nothing option-related is claimed (card only, as before)
    const none = (await w.sec.v342SecLineAnswer(await envWith(null), w.core.parseQuery("AAOI"))) as any[];
    expect(flat(none)).not.toContain("本輪期權資料未收錄");
  });
});

describe("live help and fallback texts come from one source and routing precedence is fixed", () => {
  async function route(text: string, optionsAt: string | null = GENERATED) {
    const w = await world();
    const worker = await import("../src/v213/v342-line");
    const base = await envWith(optionsAt);
    const env = { ...base, TENANT_PRIVATE_CACHE: asKv(new MemoryKv()), EPHEMERAL_SECURITY_CACHE: asKv(new MemoryKv()), V342_SEC_ONLY_MODE: "true",
      LINE_CHANNEL_SECRET: "SYNTHETIC_NOT_REAL", LINE_CHANNEL_ACCESS_TOKEN: "SYNTHETIC_NOT_REAL",
      [worker.V342_SEC_CORE]: w.sec.v342SecLineAnswer, [Symbol("v213.request-scoped-general-qa")]: async () => { throw new Error("MODEL_CALLED"); } } as any;
    const sent: any[] = [];
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input) !== "https://api.line.me/v2/bot/message/reply") throw new Error("NETWORK_FORBIDDEN");
      sent.push(...(JSON.parse(String(init?.body)) as { messages: any[] }).messages);
      return new Response("{}", { status: 200 });
    });
    try {
      await worker.processAuthorizedLineEvent(env, { waitUntil: () => { throw new Error("JOB_LANE_FORBIDDEN"); } } as unknown as ExecutionContext,
        { type: "message", replyToken: "SYNTHETIC_NOT_REAL", message: { id: "SYNTHETIC_NOT_REAL", type: "text", text } } as any, "tenant-precedence");
    } finally { fetchMock.mockRestore(); }
    return { w, sent, flat: flat(sent), texts: sent.map(m => m.text ?? "").join("\n") };
  }

  it("V342_HELP_TEXT and V342_NO_FREE_FORM_REPLY are the live texts and name bare tickers and every rich-menu action", async () => {
    const w = await world();
    const help = await route("說明");
    expect(help.texts).toBe(w.sec.V342_HELP_TEXT);
    const refusal = await route("請問明年股價會漲多少？");
    expect(refusal.texts).toBe(w.sec.V342_NO_FREE_FORM_REPLY);
    for (const text of [w.sec.V342_HELP_TEXT, w.sec.V342_NO_FREE_FORM_REPLY]) {
      expect(text).toContain("直接輸入股票代碼");
      expect(text).toContain("Top20");
    }
    for (const action of w.sec.V342_RICH_MENU_ACTIONS) {
      expect(w.sec.V342_HELP_TEXT.includes(action.text) || w.sec.V342_HELP_TEXT.includes(action.label)).toBe(true);
    }
  });

  // Order in processAuthorizedLineEvent: notification status -> manual calculator -> delete -> help -> SEC (Top20, company, bare) -> options -> refusal.
  const TABLE: [string, string][] = [
    ["通知狀態", "notification"],
    ["期權試算說明", "manual"],
    ["說明", "help"], ["help", "help"],
    ["Top20", "top20"],
    ["Top20 公司 AAOI", "company"],
    ["AAOI", "company"], ["aaoi", "company"],
    ["SIVE.ST", "option-card"],
    ["SIVE.ST 期權", "option-card"],
    ["hello", "refusal"], ["on", "refusal"], ["請問明年股價會漲多少？", "refusal"],
  ];
  it.each(TABLE)("routes %s to %s", async (text, expected) => {
    const r = await route(text);
    const w = r.w;
    const kind = r.texts === w.sec.V342_HELP_TEXT ? "help"
      : r.texts === w.sec.V342_NO_FREE_FORM_REPLY ? "refusal"
        : r.texts.startsWith("通知狀態") ? "notification"
          : r.texts.includes("手動") && text.includes("試算") ? "manual"
            : r.flat.includes("SEC 財報成長 Top20") ? "top20"
              : /^Top20 公司/i.test(text) || /^aaoi$/i.test(text) ? "company"
                : r.sent.some(m => m.type === "flex") && /SIVE/i.test(text) ? "option-card" : "other";
    expect(kind).toBe(expected);
  });
});

describe("Alpha Vantage rows and the friend view (D0 supersedes the 2026-10-11 owner-only line for option cards)", () => {
  const quotesWithAlphaVantageRow = (generated: string) => JSON.stringify({ schema: "v213-quotes-v1", generated_at: generated, quotes: {
    "SIVE.ST": { source: "Alpha Vantage GLOBAL_QUOTE（免費金鑰，最近交易日；Yahoo 備援）", source_url: "https://www.alphavantage.co/query?function=GLOBAL_QUOTE", price: 1 } } });
  const friendEnv = async (env: any) => {
    const { scopePublicSnapshot } = await import("../src/v213/public-snapshot");
    return { owner: scopePublicSnapshot(env, "owner"), friend: scopePublicSnapshot(env, "friend") };
  };

  it("v3.4.3 (no sealed quotes:v1): friends and the owner see the same option card; the owner-only filter has nothing to restrict", async () => {
    const w = await world();
    const { owner, friend } = await friendEnv(await envWith(GENERATED));
    const forOwner = await w.legacy.v342OptionCardFor(owner, "SIVE.ST");
    const forFriend = await w.legacy.v342OptionCardFor(friend, "SIVE.ST");
    expect(forOwner !== null && forOwner.some(m => m.type === "flex")).toBe(true);
    expect(flat(forFriend)).toBe(flat(forOwner));
    expect(flat(forFriend)).not.toContain("現價暫不可用");
  });

  it("a seal that DOES carry quotes:v1 with an Alpha Vantage row still withholds that underlying from friends only (the viewer is unchanged)", async () => {
    const w = await world();
    const { owner, friend } = await friendEnv(await envWith(GENERATED, undefined, { "v213:quotes:v1": quotesWithAlphaVantageRow(GENERATED) }));
    const forOwner = await w.legacy.v342OptionCardFor(owner, "SIVE.ST");
    expect(forOwner !== null && forOwner.some(m => m.type === "flex")).toBe(true);
    expect(flat(forOwner)).not.toContain("現價暫不可用");
    const typed = await w.legacy.v342LegacyOptionsAnswer(friend, w.core.parseQuery("SIVE.ST 期權"));
    expect(flat(typed)).toContain("現價暫不可用");
  });

  it("the supersession is recorded (LINE_ALL_FRIENDS_ACCESS.md was folded away in v3.5.0: source note + rights review)", () => {
    const src = readFileSync(resolve(__dirname, "../src/v213/alpha-vantage-viewer.ts"), "utf-8");
    expect(src).toContain("v3.4.3 NOTE");
    expect(src).toContain("never seals v213:quotes:v1");
    const doc = readFileSync(resolve(__dirname, "../../docs/PUBLIC_OPTIONS_PROVIDER_RIGHTS_REVIEW.md"), "utf-8");
    expect(doc).toContain("OPERATOR-DECISION-V35-RESTORE-SCOPE-20261126");
  });
});
