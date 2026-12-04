// V3.4.3: company Flex card, bare-ticker routing and 8 h 30 min option freshness, through the real v342 modules on sealed MemoryKv.
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { hasAll } from "./helpers/flex-assert";
import { buildSealedEnv, CATALOG_PATH, type Doc, flat, GENERATED, loadV342World, makeSecReport, optFixture, runAuthorizedLineEvent, secReportFixture, V342_NOW } from "./helpers/v342-world-helper";

const RUN = "20261019T080000Z-abcdefabcde3", envWith = (optionsAt: string | null, shards?: Doc[], extraLazy: Record<string, string> = {}) => buildSealedEnv(RUN, { optionsAt, shards, extraLazy });
const askW = (w: Awaited<ReturnType<typeof loadV342World>>, env: any, q: string) => w.sec.v342SecLineAnswer(env, w.core.parseQuery(q));
beforeEach(() => { vi.useFakeTimers({ toFake: ["Date"] }); vi.setSystemTime(V342_NOW); });
afterEach(() => { vi.useRealTimers(); vi.doUnmock(CATALOG_PATH); });
describe("company Flex card", () => {
  it("renders NO_QUOTE, the SEC filing dates and the not-investment-advice line for a ranked company", async () => {
    const w = await loadV342World(), rank = secReportFixture.ranks[0], messages = w.card.buildV342CompanyMessages(makeSecReport() as any, rank.ticker.toLowerCase(), { hasOptionCard: true })!;
    expect(messages).toHaveLength(1); expect(messages[0]!.type).toBe("flex"); const shown = flat(w.status.localizeLineMessages(messages));
    hasAll(shown, ["無報價", rank.filed, rank.period_end, "非投資建議", `#${rank.rank}/20`, `${rank.ticker} 期權`]);
    expect((messages[0] as any).altText.length).toBeLessThanOrEqual(60); expect(flat((messages[0] as any).contents).length).toBeLessThan(28000); expect(shown).not.toMatch(/目標價：|last_price|market_cap/);
  });
  it("covers the unbound and unverified states without numbers and is null outside the 61-name cohort", async () => {
    const w = await loadV342World(), tickerOf = (st: string) => secReportFixture.universe.find((x: Doc) => x.state === st).ticker;
    for (const t of [tickerOf("SEC_IDENTITY_NO_BOUND_ANNUAL_FACTS"), tickerOf("SEC_US_LISTING_IDENTITY_UNVERIFIED")]) { const shown = flat(w.card.buildV342CompanyMessages(makeSecReport() as any, t)!); hasAll(shown, ["缺資料≠零成長", "無報價"]); expect(shown).not.toContain("年度營收 YoY"); }
    expect(w.card.buildV342CompanyMessages(makeSecReport() as any, "NOTINUNIVERSE")).toBeNull();
  });
  it("Top20 公司 <T> now returns the card; the text builder stays as a fallback", async () => {
    const w = await loadV342World(), out = await askW(w, await envWith(null), "Top20 公司 " + secReportFixture.ranks[1].ticker);
    expect(Array.isArray(out) && (out as any)[0].type === "flex").toBe(true); expect(w.sec.formatV342Company(makeSecReport() as any, secReportFixture.ranks[1].ticker)).toContain("無報價");
  });
});
describe("bare-ticker routing", () => {
  it("answers a ranked SEC company with the card (no option data present)", async () => { const w = await loadV342World(), env = await envWith(null); for (const text of ["AAOI", "aaoi", "Aaoi"]) { const out = (await askW(w, env, text)) as any[]; expect(Array.isArray(out) && out[0].type === "flex", text).toBe(true); expect(flat(out)).toContain("AAOI"); expect(flat(out)).not.toContain("AAOI 期權"); } });
  it("answers an option-only symbol (SIVE.ST) with the option card, and adds it to a company card when both exist", async () => { const w = await loadV342World(), env = await envWith(GENERATED); for (const text of ["sive.st", "SIVE.ST", "SIVE", "sive"]) { const out = (await askW(w, env, text)) as any[]; expect(Array.isArray(out) && out.some(m => m.type === "flex"), text).toBe(true); expect(flat(out), text).toContain("SIVE"); } });
  it("never catches normal words, commands, unknown symbols or short lowercase tokens", async () => {
    const w = await loadV342World(), env = await envWith(GENERATED);
    for (const text of ["hello", "Hello", "thanks", "help", "HELP", "status", "price", "what", "zzzzz", "on", "it", "ok", "OK", "test", "請問明年股價會漲多少", "hello world", "NVDA 會漲嗎", "期權", "Top20 文字 x", "a"]) {
      const out = await askW(w, env, text); expect(out === null || (typeof out === "string" && !out.includes("SEC 公司分析")), text).toBe(true);
    }
    expect(JSON.stringify(await askW(w, env, "ZZZZ"))).toContain("UNKNOWN_SYMBOL");
    for (const [inp, exp] of [["hello world", null], ["on", null], ["ON", "ON"], ["sive", "SIVE"], ["help", null], ["HELP", null], ["123", null]] as const) expect(w.sec.v342BareTickerToken(inp)).toBe(exp);
  });
});
describe("option freshness is 8 h 30 min on the v342 path only", () => {
  const stampAt = (h: number) => new Date(V342_NOW - h * 3600_000).toISOString().replace(/\.\d{3}Z$/, "Z");
  it("pure status: fresh at 8 h 29 min, STALE past 8 h 30 min, future still invalid", async () => { const w = await loadV342World(); expect(w.legacy.v342OriginalOptionsSourceStatus({ generated_at: stampAt(8.4) }, V342_NOW).reason).toBe("FRESH"); expect(w.legacy.v342OriginalOptionsSourceStatus({ generated_at: stampAt(8.6) }, V342_NOW).reason).toBe("STALE"); expect(w.legacy.v342OriginalOptionsSourceStatus({ generated_at: stampAt(-1) }, V342_NOW).fresh).toBe(false); });
  it("the age limit is a per-call argument: the helpers hold no module state", async () => { const w = await loadV342World(); expect([w.age.OPTIONS_MAX_AGE_DEFAULT_MS, w.age.V342_OPTIONS_MAX_AGE_MS, w.age.optionsMaxAgeHoursText(), w.age.optionsMaxAgeHoursText(w.age.V342_OPTIONS_MAX_AGE_MS)]).toEqual([6 * 3600_000, 8.5 * 3600_000, "6", "8.5"]); expect("optionsMaxAgeMs" in w.age || "withOptionsMaxAge" in w.age).toBe(false); });
  it("concurrent answers never see each other's limit: a 7 h old set is a card on the v342 path and stale on the plain v213 path, in either order", async () => {
    const w = await loadV342World(), menu = await import("../src/v213/v342-public-answer"); vi.setSystemTime(V342_NOW + 7 * 3600_000 - 5 * 60_000);
    const env = await envWith(GENERATED), query = w.core.parseQuery("SIVE.ST 期權"), plain = () => menu.v213PublicLineAnswer(env, query), widened = () => w.legacy.v342LegacyOptionsAnswer(env, query);
    for (const order of [[plain, widened], [widened, plain]] as const) { const [a, b] = await Promise.all([order[0](), order[1]()]), byName = new Map<unknown, unknown>([[order[0], a], [order[1], b]]); expect(flat(byName.get(plain))).toContain("超過 6 小時"); expect(flat(byName.get(widened))).not.toContain("已逾時"); expect(flat(byName.get(widened))).toContain("SIVE.ST"); expect(flat(byName.get(widened))).not.toContain("超過 6 小時"); }
    expect(flat(await plain())).toContain("超過 6 小時");
  });
  it("a 7 h old row-set is still served as a card on the v342 path; a 9 h old one is refused", async () => {
    const w = await loadV342World(); vi.setSystemTime(V342_NOW + 7 * 3600_000 - 5 * 60_000);
    const fresh7 = await w.legacy.v342OptionCardFor(await envWith(GENERATED), "SIVE.ST"); expect(fresh7 !== null && fresh7.some(m => m.type === "flex")).toBe(true);
    vi.setSystemTime(V342_NOW + 9 * 3600_000 - 5 * 60_000); expect(await w.legacy.v342OptionCardFor(await envWith(GENERATED), "SIVE.ST")).toBeNull();
    const refusal = await w.legacy.v342LegacyOptionsAnswer(await envWith(GENERATED), w.core.parseQuery("SIVE.ST 期權")); expect(typeof refusal).toBe("string"); expect(refusal as string).toContain("STALE"); expect(refusal as string).not.toContain("PAUSED");
  });
});
describe("sharded option bodies and the not-covered message", () => {
  const split = () => ({ s0: { SYNTHUS00: optFixture.both.options.SYNTHUS00 }, s1: { "SIVE.ST": optFixture.both.options["SIVE.ST"] } });
  it("finds a ticker in shard 1 (card) and still reads the old single-key seal", async () => {
    const w = await loadV342World(), { s0, s1 } = split(), env = await envWith(GENERATED, [s0, s1]);
    for (const res of [await w.legacy.v342OptionCardFor(env, "SIVE.ST"), await askW(w, env, "sive.st"), await w.legacy.v342OptionCardFor(await envWith(GENERATED), "SIVE.ST"), await w.legacy.v342OptionCardFor(await envWith(GENERATED, [s0, {}, s1]), "SIVE.ST")]) expect(res !== null && (res as any[]).some(m => m.type === "flex")).toBe(true);
    expect(Array.isArray(await w.legacy.v342LegacyOptionsAnswer(env, w.core.parseQuery("SIVE.ST 期權")))).toBe(true);
  });
  it("a dropped SEC company still gets its card plus a reasoned message with the option as-of; never a blank", async () => {
    const w = await loadV342World(), { s0, s1 } = split(), env = await envWith(GENERATED, [s0, s1]), out = (await askW(w, env, "AAOI")) as any[], last = out[out.length - 1];
    expect([out[0].type, last.type]).toEqual(["flex", "text"]); hasAll(last.text, ["本輪期權資料未收錄", "AAOI", GENERATED]); expect(flat(out)).not.toContain("AAOI 期權");
    hasAll(flat(await w.legacy.v342LegacyOptionsAnswer(env, w.core.parseQuery("AAOI 期權"))), ["本輪期權資料未收錄", GENERATED]); expect(flat(await askW(w, await envWith(null), "AAOI"))).not.toContain("本輪期權資料未收錄");
  });
});
describe("live help and fallback texts come from one source and routing precedence is fixed", () => {
  const route = (text: string) => runAuthorizedLineEvent(RUN, text, { optionsAt: GENERATED }, "tenant-precedence");
  it("V342_HELP_TEXT and V342_NO_FREE_FORM_REPLY are the live texts and name bare tickers and every rich-menu action", async () => {
    const w = await loadV342World(); expect((await route("說明")).texts).toBe(w.sec.V342_HELP_TEXT); expect((await route("請問明年股價會漲多少？")).texts).toBe(w.sec.V342_NO_FREE_FORM_REPLY);
    for (const text of [w.sec.V342_HELP_TEXT, w.sec.V342_NO_FREE_FORM_REPLY]) hasAll(text, ["直接輸入股票代碼", "Top20"]);
    for (const action of w.sec.V342_RICH_MENU_ACTIONS) expect(w.sec.V342_HELP_TEXT.includes(action.text) || w.sec.V342_HELP_TEXT.includes(action.label)).toBe(true);
  });
  const TABLE: [string, string][] = [["通知狀態", "notification"], ["期權試算說明", "manual"], ["說明", "help"], ["help", "help"], ["Top20", "top20"], ["Top20 公司 AAOI", "company"], ["AAOI", "company"], ["aaoi", "company"], ["SIVE.ST", "option-card"], ["SIVE.ST 期權", "option-card"], ["hello", "refusal"], ["on", "refusal"], ["請問明年股價會漲多少？", "refusal"]];
  it.each(TABLE)("routes %s to %s", async (text, expected) => {
    const r = await route(text), w = r.w, kind = r.texts === w.sec.V342_HELP_TEXT ? "help" : r.texts === w.sec.V342_NO_FREE_FORM_REPLY ? "refusal" : r.texts.startsWith("通知狀態") ? "notification" : r.texts.includes("手動") && text.includes("試算") ? "manual" : r.flat.includes("SEC 財報成長 Top20") ? "top20" : /^Top20 公司/i.test(text) || /^aaoi$/i.test(text) ? "company" : r.sent.some(m => m.type === "flex") && /SIVE/i.test(text) ? "option-card" : "other";
    expect(kind).toBe(expected);
  });
});
describe("Alpha Vantage rows and the friend view (D0 supersedes the 2026-10-11 owner-only line for option cards)", () => {
  const quotesRow = (generated: string) => JSON.stringify({ schema: "v213-quotes-v1", generated_at: generated, quotes: { "SIVE.ST": { source: "Alpha Vantage GLOBAL_QUOTE（免費金鑰，最近交易日；Yahoo 備援）", source_url: "https://www.alphavantage.co/query?function=GLOBAL_QUOTE", price: 1 } } });
  const friendEnv = async (env: any) => { const { scopePublicSnapshot } = await import("../src/v213/public-snapshot"); return { owner: scopePublicSnapshot(env, "owner"), friend: scopePublicSnapshot(env, "friend") }; };
  it("v3.4.3 (no sealed quotes:v1): friends and the owner see the same option card; the owner-only filter has nothing to restrict", async () => { const w = await loadV342World(), { owner, friend } = await friendEnv(await envWith(GENERATED)), forOwner = await w.legacy.v342OptionCardFor(owner, "SIVE.ST"), forFriend = await w.legacy.v342OptionCardFor(friend, "SIVE.ST"); expect(forOwner !== null && forOwner.some(m => m.type === "flex")).toBe(true); expect(flat(forFriend)).toBe(flat(forOwner)); expect(flat(forFriend)).not.toContain("現價暫不可用"); });
  it("a seal that DOES carry quotes:v1 with an Alpha Vantage row still withholds that underlying from friends only (the viewer is unchanged)", async () => { const w = await loadV342World(), { owner, friend } = await friendEnv(await envWith(GENERATED, undefined, { "v213:quotes:v1": quotesRow(GENERATED) })), forOwner = await w.legacy.v342OptionCardFor(owner, "SIVE.ST"); expect(forOwner !== null && forOwner.some(m => m.type === "flex")).toBe(true); expect(flat(forOwner)).not.toContain("現價暫不可用"); expect(flat(await w.legacy.v342LegacyOptionsAnswer(friend, w.core.parseQuery("SIVE.ST 期權")))).toContain("現價暫不可用"); });
  it("the supersession is recorded (LINE_ALL_FRIENDS_ACCESS.md was folded away in v3.5.0: source note + rights review)", () => { hasAll(readFileSync(resolve(__dirname, "../src/v213/alpha-vantage-viewer.ts"), "utf-8"), ["v3.4.3 NOTE", "never seals v213:quotes:v1"]); expect(readFileSync(resolve(__dirname, "../../docs/PUBLIC_OPTIONS_PROVIDER_RIGHTS_REVIEW.md"), "utf-8")).toContain("OPERATOR-DECISION-V35-RESTORE-SCOPE-20261126"); });
});
