import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import denylist from "../../config/denylist-v1.json";
import { parseQuery } from "../src/core";
import { assertLineMessages } from "../src/line-messages";
import { buildCompanyCardFromViewModel, parseV345CompanyViewModel, parseV345Top20ViewModel, sealedReportSha, VM_COMPANY_DEEP_KEY, VM_COMPANY_KEY, VM_TOP20_KEY, type V345Top20ViewModel } from "../src/v213/v345-view-models";
import { buildCompanyUxMessages, buildTop20UxBubbles, buildTop20UxMessages, V352_COMPANY_USAGE_TEXT, V352_FREE_FORM_REPLY } from "../src/v213/v352-ux";
import { uxWorld } from "./v352-ux-world";
import { buildV342MenuMessages, buildV342SystemStatusMessages, V342_HELP_TEXT } from "../src/v213/v342-menu";
import { V342_NO_FREE_FORM_REPLY, v342BareTickerToken, v342QueryKind, v342SecLineAnswer } from "../src/v213/v342-sec-growth";
import { v342LegacyOptionsAnswer, withHvFallback } from "../src/v213/v342-options-legacy";
import { optionsUnavailableReport } from "../src/v213/options-product";
import { NON_US_NOTE, parseLookup, resolveLookup, unknownSymbolReason } from "../src/v213/v348-lookup";
import { identitySymbolKey } from "../src/v213/identity-shards";
import { SNAPSHOT_SEAL_KEY } from "../src/v213/snapshot-seal";
import optFixture from "./fixtures/v13-nordic-options.json";
import { hasAll, nodesOf } from "./helpers/flex-assert";
import { GENERATED, NOW, sealedEnvWithViewModels } from "./v345-vm-fixture";
import { pinPublicSnapshot as pin } from "../src/v213/public-snapshot";

const BANNED = denylist.words.map(w => new RegExp(w));
describe("v4.0.0 global Serenity Top20 additive block (gt20)", () => {
  it("validates valid gt20, drops malformed gt20 without failing the view model, and renders denylist-clean global leaders", async () => {
    const view = await pin(await sealedEnvWithViewModels({})), rawVm = (await (view as any).json([VM_TOP20_KEY])) as Record<string, unknown>, sha = (await sealedReportSha(view as any))!;
    const validGt20 = { v: 1, asof: "2026-12-01", cov: [14935, 680, 42, 26, 8], mkts: { US: 10, AU: 2, IN: 2, FR: 2, NL: 2, CH: 1, SG: 1 }, rows: [[1, "MU", "US", 3.79, "BOTTLENECK_THESIS", "NONE", "COMMERCIAL_VALIDATION", "記憶體"], [2, "WTC.AX", "AU", 0.95, "BOTTLENECK_THESIS", "NONE", "COMMERCIAL_VALIDATION", "物流雲"], [3, "INFY.NS", "IN", 0.58, "HYBRID", "NONE", "EARLY_VALIDATION", "軟體服務"], [4, "MC.PA", "FR", 0.42, "HYBRID", "NONE", "EARLY_VALIDATION", "精品"], [5, "ASML.AS", "NL", 0.65, "BOTTLENECK_THESIS", "NONE", "COMMERCIAL_VALIDATION", "微影設備"], [6, "ABBN.SW", "CH", 0.38, "BOTTLENECK_THESIS", "NONE", "COMMERCIAL_VALIDATION", "電機"], [7, "D05.SI", "SG", 0.31, "HYBRID", "NONE", "EARLY_VALIDATION", "金融"]] };
    const parsed = parseV345Top20ViewModel({ ...structuredClone(rawVm), gt20: validGt20 }, sha, NOW)!; expect(parsed).not.toBeNull(); expect(parsed.gt20?.mkts).toEqual({ US: 10, AU: 2, IN: 2, FR: 2, NL: 2, CH: 1, SG: 1 });
    const msgs = buildTop20UxMessages(parsed, {}), bubbles = buildTop20UxBubbles(parsed, {}), serialized = JSON.stringify(bubbles); assertLineMessages(msgs);
    expect(msgs.length).toBeGreaterThan(1);
    expect((msgs[1] as any).altText).toContain("全球動態 Top20 接續");
    hasAll(serialized, ["全球動態 Top20（Serenity 嚴格標準，2026-12-01）", "全球 14,935 檔掃描", "澳2／印2／法2／荷2／瑞士1／星1", "WTC.AX", "INFY.NS", "MC.PA", "ASML.AS", "ABBN.SW", "D05.SI"]); for (const re of BANNED) expect(re.test(serialized + (msgs[1] as any).altText), `banned pattern ${re}`).toBe(false);
    const headJoined = nodesOf(bubbles[0], n => n.type === "text" && typeof n.text === "string" && !n.action && !n.uri).map(n => n.text).join("\n");
    expect(/N\/A|待補|待確認|\bundefined\b|\bNaN\b|\bnull\b/.test(headJoined)).toBe(false); expect(/\b[A-Z][A-Z0-9]{1,}(?:_[A-Z0-9]+)+\b/.test(headJoined)).toBe(false);
    const parsedBad = parseV345Top20ViewModel({ ...structuredClone(rawVm), gt20: { v: 1, asof: "bad-date", cov: [1], mkts: {}, rows: [] } }, sha, NOW); expect(parsedBad).not.toBeNull(); expect(parsedBad!.gt20).toBeUndefined();
    const oldBubbles = JSON.stringify(buildTop20UxBubbles(parseV345Top20ViewModel(structuredClone(rawVm), sha, NOW) as V345Top20ViewModel, {})); expect(oldBubbles).not.toContain("全球動態 Top20"); expect(oldBubbles).toContain("不代表整個美國股市。");
  });
  it("uses refreshed v4.0.0 global dynamic copy across menu, help, status, free-text, and usage strings", () => {
    const status = { version: "4.0.0", secStatus: "已封存有效", secGeneratedAt: "2026-12-03T08:00:00Z", macroStatus: "已封存有效", macroAsOf: "2026-12-03", optionsStatus: "已封存有效", optionsAsOf: "2026-12-03T07:55:00Z" };
    const samples = [V342_HELP_TEXT, V352_COMPANY_USAGE_TEXT, V352_FREE_FORM_REPLY, V342_NO_FREE_FORM_REPLY, JSON.stringify(buildV342MenuMessages(false)), JSON.stringify(buildV342MenuMessages(true)), JSON.stringify(buildV342SystemStatusMessages(status, false)), JSON.stringify(buildV342SystemStatusMessages(status, true))];
    for (const s of samples) { expect(s).not.toContain("原始 13 層"); expect(s).not.toContain("v2.1.3"); for (const re of BANNED) expect(re.test(s), `banned pattern ${re}`).toBe(false); }
    expect(V352_FREE_FORM_REPLY).toContain("全球動態成長榜"); hasAll(JSON.stringify(buildV342MenuMessages(false)), ["全球動態觀察池", "不自動下單", "不提供價格預測"]);
    expect(JSON.stringify(buildV342SystemStatusMessages({ version: "4.0.0", secStatus: "已封存有效", secGeneratedAt: null, macroStatus: "已封存有效", macroAsOf: null, optionsStatus: "已封存有效", optionsAsOf: null }, false))).toContain("全球動態 Top20 封存");
  });
  it("regression: ranks 6..20 with est.pt (hasPot) render a LINE-valid list bubble with no width/height on text", async () => {
    const view = await pin(await sealedEnvWithViewModels({})), rawVm = (await (view as any).json([VM_TOP20_KEY])) as Record<string, any>, sha = (await sealedReportSha(view as any))!;
    const vm = structuredClone(rawVm); expect(vm.rows.length).toBeGreaterThanOrEqual(20);
    for (const row of vm.rows.slice(5, 20)) row.est = { rev: null, ord: null, px: null, ...(row.est ?? {}), pt: ["高", "加速"] };
    const parsed = parseV345Top20ViewModel(vm, sha, NOW)!; expect(parsed).not.toBeNull(); expect(parsed.rows.slice(5, 20).every(r => (r.est as any)?.pt)).toBe(true);
    const msgs = buildTop20UxMessages(parsed, {}); expect(() => assertLineMessages(msgs)).not.toThrow();
    const serialized = JSON.stringify(msgs); expect(serialized).toContain("\"潛力\"");
    expect(nodesOf(msgs, n => n.type === "text" && ("width" in n || "height" in n))).toEqual([]);
  });
  it("assertLineMessages rejects Flex payloads LINE would 400 on", () => {
    const wrap = (node: Record<string, unknown>) => [{ type: "flex" as const, altText: "t", contents: { type: "carousel", contents: [{ type: "bubble", body: { type: "box", layout: "vertical", contents: [node] } }] } }];
    expect(() => assertLineMessages(wrap({ type: "text", text: "ok" }))).not.toThrow();
    for (const bad of [
      { type: "text", text: "潛力", width: "58px" },
      { type: "text", text: "" },
      { type: "text", text: "a", contents: [{ type: "span", text: "b" }] },
      { type: "button", height: "99px", action: { type: "message", label: "x", text: "y" } },
      { type: "button", height: "sm", action: {} },
      { type: "box", layout: "vertical", spacing: "10%", contents: [] },
    ])
      expect(() => assertLineMessages(wrap(bad)), JSON.stringify(bad)).toThrow("LINE_FLEX_SCHEMA_INVALID");
    for (const badBubble of [{ type: "bubble" }, { type: "bubble", body: { type: "text", text: "hi" } }])
      expect(() => assertLineMessages([{ type: "flex", altText: "t", contents: { type: "carousel", contents: [badBubble] } as any }]), JSON.stringify(badBubble)).toThrow("LINE_FLEX_SCHEMA_INVALID");
  });
  it("property: assertLineMessages rejects text.width at arbitrary depths and accepts listBubble & companyCard permutations", async () => {
    let seed = 20261204;
    const next = () => (seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0);
    const wrapBox = (leaf: Record<string, unknown>, depth: number): Record<string, unknown> =>
      depth <= 0 ? leaf : { type: "box", layout: next() % 2 ? "horizontal" : "vertical", contents: [wrapBox(leaf, depth - 1)] };
    for (let t = 0; t < 18; t++) {
      const slot = (["header", "body", "footer"] as const)[next() % 3]!, depth = (next() % 4) + 1;
      const bubble: Record<string, unknown> = { type: "bubble", [slot]: wrapBox({ type: "text", text: `n${t}`, width: `${20 + (next() % 80)}px` }, depth) };
      expect(() => assertLineMessages([{ type: "flex", altText: "p", contents: { type: "carousel", contents: [bubble] } as any }])).toThrow("LINE_FLEX_SCHEMA_INVALID");
    }
    const { top20, ux } = await uxWorld();
    for (const count of [1, 5, 6, 12, top20.rows.length]) {
      for (const withPot of [false, true]) {
        const sub: V345Top20ViewModel = { ...top20, rows: top20.rows.slice(0, count).map(r => (withPot ? r : { ...r, est: r.est ? { ...r.est, pt: undefined } : undefined })) };
        const msgs = buildTop20UxMessages(sub, withPot ? ux : { ...ux, potential: {} });
        assertLineMessages(msgs);
        expect(nodesOf(msgs, n => n.type === "text" && ("width" in n || "height" in n))).toEqual([]);
      }
    }
    for (const [i, row] of top20.rows.slice(0, 8).entries()) {
      const card = ux.cards?.[row.ticker];
      if (!card) continue;
      for (const hasOpt of [false, true]) {
        const msgs = buildCompanyUxMessages(card, top20.generated_at, top20.generated_at.slice(0, 10), ux, hasOpt, row);
        assertLineMessages(msgs);
        expect(nodesOf(msgs, n => n.type === "text" && ("width" in n || "height" in n)), `${row.ticker}:${i}:${hasOpt}`).toEqual([]);
      }
    }
  });
});
describe("v4.0.0 CE-37..CE-41 LINE Serenity, global options monthly fallback & numeric Asian tickers", () => {
  beforeEach(() => { vi.useFakeTimers({ toFake: ["Date"] }); vi.setSystemTime(NOW); });
  afterEach(() => { vi.useRealTimers(); });
  const sealWithNordicAndEvicted = async () => {
    const lk = { v: 1, rows: [{ s: "SIVE.ST", a: ["SIVE", "SIVEF"], n: "Sivers Semiconductors", x: "NASDAQ STOCKHOLM", c: "SEK", k: "SWEDEN", i: null, cv: 0, src: "REVIEWED+ID_SHARD" }, { s: "2337.TW", a: ["2337"], n: "旺宏電子", x: "TWSE", c: "TWD", k: "TAIWAN", i: null, cv: 0, src: "POOL+ID_SHARD" }] };
    const env0: any = await sealedEnvWithViewModels({ lk });
    const view0: any = await pin(env0);
    const one: any = await view0.json([VM_COMPANY_KEY]);
    const evicted = {
      AAOI: { ev: "2026-11-26", rk: null, v: null, n: "APPLIED OPTOELECTRONICS, INC.", rsn: "DILUTION_BLOCK", ec: "DESTROYED", ar: "HARDWARE_SUPPLY_BOTTLENECK", fl: "連續兩季營收年增低於 20%", yoy: 1.2749, sy: 0.3294, gm: 0.2822 },
      "SIVE.ST": { ev: "2026-11-26", rk: null, v: null, n: "Sivers Semiconductors", rsn: "REVENUE_TTM_BELOW_MIN", ec: "MATERIAL_OVERHANG", ar: "HARDWARE_SUPPLY_BOTTLENECK", fl: "連續兩季營收年增低於 20%", yoy: -0.1223, sy: 0.1243, gm: -0.3662 },
    };
    const cards = { ...one.cards }; delete cards["SIVE.ST"]; delete cards["AAOI"];
    const baseEnv = await sealedEnvWithViewModels({ lk, companyShards: [JSON.stringify({ ...one, cards, evicted })] });
    const optDoc = structuredClone((optFixture as any).both);
    optDoc.generated_at = GENERATED;
    optDoc.options["SIVE.ST"].weekly = { unavailable: "NO_WEEKLY_CYCLE" };
    const mo = optDoc.options["SIVE.ST"].monthly;
    mo.timestamp = GENERATED; mo.asof_date = GENERATED.slice(0, 10); mo.expiry = "2026-12-18"; mo.dte = 21;
    delete mo.delta_model; mo.suggestions = [];
    mo.quote_observation = { kind: "TWO_SIDED", strike: 17.0, bid: 0.14, ask: 0.16, last: null, annualized_yield: Number((0.14 / mo.spot * 365 / 21).toFixed(6)), oi: null, volume: null };
    mo.strategies = { cc: { unavailable: "未達篩選門檻" } };
    optDoc.options.SYNTHUS00.weekly.timestamp = GENERATED;
    optDoc.options.SYNTHUS00.weekly.asof_date = GENERATED.slice(0, 10);
    optDoc.options.SYNTHUS00.weekly.expiry = "2026-12-04";
    const covDoc = { schema: "v213-options-coverage-v2", generated_at: GENERATED, catalog_version: "sha256:test", providers: [], options_summary: [], adr_routing: {}, unavailable: [] };
    const rawPtr = JSON.parse(await baseEnv.PUBLIC_CACHE.get("snapshot:current", "text"));
    const run = rawPtr.run_id;
    const rawSeal = JSON.parse(await baseEnv.PUBLIC_CACHE.get(`snapshot:${run}:${SNAPSHOT_SEAL_KEY}`, "text"));
    const extras = new Map<string, string>();
    const optS2 = JSON.stringify({ schema: "v213-options-v2", generated_at: GENERATED, options: { "SIVE.ST": optDoc.options["SIVE.ST"] } });
    const optMain = JSON.stringify({ schema: "v213-options-v2", generated_at: GENERATED, options: { SYNTHUS00: optDoc.options.SYNTHUS00 } });
    const covRaw = JSON.stringify(covDoc);
    const enc = new TextEncoder();
    const shaHex = async (s: string) => Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", enc.encode(s))), b => b.toString(16).padStart(2, "0")).join("");
    for (const [k, raw] of [["v213:options:v2", optMain], ["v213:options:v2:s2", optS2], ["v213:options-coverage:v1", covRaw]] as const) {
      const d = await shaHex(raw); rawSeal.objects[k] = { sha256: d, utf8_bytes: enc.encode(raw).byteLength }; extras.set(`blob:v1:${d}`, raw);
    }
    const deep = JSON.stringify({ schema: "V351_COMPANY_DEEP_VIEW_MODEL_V1", as_of: GENERATED.slice(0, 10), cards: { "SIVE.ST": { op: { w: ["hv", 7, 145, 11.46, "USD", 9.3, 14.0, "D"] } } } });
    const dd = await shaHex(deep); rawSeal.objects[VM_COMPANY_DEEP_KEY] = { sha256: dd, utf8_bytes: enc.encode(deep).byteLength }; extras.set(`blob:v1:${dd}`, deep);
    const newSealStr = JSON.stringify(rawSeal); rawPtr.seal_sha256 = await shaHex(newSealStr);
    extras.set(`snapshot:${run}:${SNAPSHOT_SEAL_KEY}`, newSealStr); extras.set("snapshot:current", JSON.stringify(rawPtr));
    return {
      ...baseEnv,
      PUBLIC_CACHE: {
        get: async (k: string, o?: any) => {
          const hit = extras.get(k);
          if (hit !== undefined) return (o === "json" || o?.type === "json") ? JSON.parse(hit) : hit;
          return baseEnv.PUBLIC_CACHE.get(k, o);
        },
      },
    };
  };
  it("CE-37: SIVE / SIVE.ST / Top20 公司 SIVE resolves alias, evicted diagnosis + monthly option Flex; SIVE 期權 auto-falls back while explicit SIVE 每週期權 stays strict", async () => {
    const env = await sealWithNordicAndEvicted();
    for (const q of ["SIVE", "SIVE.ST", "Top20 公司 SIVE"]) {
      const res = await v342SecLineAnswer(env, parseQuery(q));
      expect(Array.isArray(res)).toBe(true);
      const msgs = res as any[]; assertLineMessages(msgs);
      expect(msgs.length).toBe(2);
      expect(msgs[0].type).toBe("text");
      hasAll(msgs[0].text, ["SIVE.ST", "已於 2026-11-26 移出觀察池", "Serenity 檢核：近四季營收未達 Serenity 規模門檻", "存在稀釋壓抑", "股數年增 +12.4%"]);
      expect(msgs[1].type).toBe("flex"); expect(msgs[1].altText).toContain("SIVE.ST"); expect(msgs[1].altText).not.toContain("不可用");
      const flat = JSON.stringify(msgs); expect(flat).toContain("2026-12-18"); for (const re of BANNED) expect(re.test(flat), `${q}:${re}`).toBe(false);
    }
    const bareOpt = (await v342LegacyOptionsAnswer(env, parseQuery("SIVE 期權"))) as any[];
    assertLineMessages(bareOpt); expect(bareOpt.some(m => m.type === "text" && m.text.includes("無每週期權"))).toBe(true);
    expect(bareOpt.some(m => m.type === "flex" && String(m.altText).includes("SIVE.ST"))).toBe(true);
    const strictWeekly = (await v342LegacyOptionsAnswer(env, parseQuery("SIVE 每週期權"))) as any[];
    assertLineMessages(strictWeekly); expect(strictWeekly[0]?.type).toBe("flex"); expect(strictWeekly[0]?.altText).toContain("期權報價不可用"); expect(JSON.stringify(strictWeekly)).not.toContain("2026-12-18");
  });
  it("CE-38: AAOI evicted renders exact v359-pool base prefix + Serenity DILUTION_BLOCK diagnosis and zero banned words", async () => {
    const env = await sealWithNordicAndEvicted();
    const res = await v342SecLineAnswer(env, parseQuery("AAOI"));
    expect(Array.isArray(res)).toBe(true);
    const txt = (res as any[])[0].text as string;
    hasAll(txt, ["AAOI（APPLIED OPTOELECTRONICS, INC.）已於 2026-11-26 移出觀察池。", "Serenity 檢核：股權稀釋硬門檻未過（股數年增達 20% 以上）", "嚴重稀釋否決", "營收 YoY +127.5%", "毛利率 28.2%", "股數年增 +32.9%"]);
    for (const re of BANNED) expect(re.test(txt), `AAOI:${re}`).toBe(false);
  });
  it("CE-39: numeric Asian tickers & aliases (2337, 2337.TW, 000660.KS) resolve cleanly while years 2025/2026 & non-tickers stay null", async () => {
    for (const tok of ["2337", "2337.TW", "000660", "000660.KS", "3110.T"]) expect(v342BareTickerToken(tok)).toBe(tok.toUpperCase());
    for (const bad of ["123", "1999", "2025", "2026", "12345", "not a ticker"]) expect(v342BareTickerToken(bad)).toBeNull();
    expect(unknownSymbolReason("whatever")).toBeNull(); expect(unknownSymbolReason("hello")).toBeNull();
    expect(unknownSymbolReason("9984.T")).toContain("UNKNOWN_SYMBOL"); expect(unknownSymbolReason("2337")).toContain("UNKNOWN_SYMBOL");
    const env = await sealWithNordicAndEvicted();
    expect(await v342SecLineAnswer(env, parseQuery("whatever"))).toBeNull();
    expect(await v342SecLineAnswer(env, parseQuery("hello"))).toBeNull();
    const tw = (await v342SecLineAnswer(env, parseQuery("2337"))) as any[];
    expect(tw[0].text).toContain("2337.TW"); expect(tw[0].text).toContain("旺宏電子");
    const unav = await withHvFallback({ hasSealedObject: (k: string) => k === VM_COMPANY_DEEP_KEY, json: async () => ({ schema: "V351_COMPANY_DEEP_VIEW_MODEL_V1", as_of: "2026-11-27", cards: { "000660.KS": { op: { w: ["hv", 7, 98.9, 1287000, "KRW", 1122000, 1476000, "W"] } } } }) } as any, optionsUnavailableReport("000660.KS", "weekly", "韓國市場：需另行授權", false, true));
    expect(JSON.stringify(unav)).toContain("歷史波動推估");
  });
  it("CE-41: buildCompanyUxMessages with randomized sr (Serenity 100x 檢核) passes assertLineMessages and denylist", async () => {
    const { top20, ux } = await uxWorld();
    const row = top20.rows[0]!, card = structuredClone(ux.cards![row.ticker]!);
    const archetypes = ["HARDWARE_SUPPLY_BOTTLENECK", "FINANCIAL_EXCHANGE_INFRA", "POWER_GRID_INFRA"] as const;
    const theses = ["BOTTLENECK_THESIS", "HYBRID", "EXPANSION_THESIS"] as const;
    const ecs = ["NONE", "MATERIAL_OVERHANG", "STRUCTURAL_DISQUALIFIER"] as const;
    for (let i = 0; i < 9; i++) {
      card.sr = { ar: archetypes[i % 3]!, th: theses[(i + 1) % 3]!, ec: ecs[i % 3]!, op: ["營業槓桿擴張", "自由現金流為正"], rf: i % 2 ? ["稀釋潛在壓抑"] : undefined, fl: ["連續兩季營收年增低於 20%"] };
      const msgs = buildCompanyUxMessages(card, top20.generated_at, top20.generated_at.slice(0, 10), ux, false, row);
      assertLineMessages(msgs);
      const s = JSON.stringify(msgs); expect(s).toContain("Serenity 100x 檢核");
      expect(nodesOf(msgs, n => n.type === "text" && ("width" in n || "height" in n))).toEqual([]);
      for (const re of BANNED) expect(re.test(s), `sr:${i}:${re}`).toBe(false);
    }
  });
  it("CE-45: R8 fixes — HK parseLookup parity, Top20 公司 option attach, NON_US_NOTE without lk, strictOptionKeys & monthly conflict label", async () => {
    // 1) BLOCKER-A: HK market must be accepted by parseLookup so HK rows never wipe out entire lk table
    const lk8 = {
      v: 1,
      rows: [
        ...(["UK", "SWEDEN", "EUROPE", "JAPAN", "KOREA", "TAIWAN", "CANADA", "HK"] as const).map((k, idx) => ({
          s: k === "HK" ? "0700.HK" : `T0${idx}.${k.slice(0, 2)}`,
          a: k === "HK" ? ["0700", "TENCENT"] : [`ALIAS${idx}`],
          n: `${k} Corp`, x: `${k}EX`, c: k === "HK" ? "HKD" : "USD", k, i: null, cv: 0 as const, src: "POOL+ID_SHARD",
        })),
        { s: "SIVE.ST", a: ["SIVE", "SIVEF"], n: "Sivers", x: "NASDAQ STOCKHOLM", c: "SEK", k: "SWEDEN", i: null, cv: 0 as const, src: "REVIEWED" },
      ],
    };
    const parsed = parseLookup(lk8);
    expect(parsed).not.toBeNull();
    expect(resolveLookup(parsed!, "0700")?.s).toBe("0700.HK");
    expect(resolveLookup(parsed!, "SIVE")?.s).toBe("SIVE.ST");

    // 2) BLOCKER-01 & BLOCKER-02: Top20 公司 attaches option card on vmHit; non-US card keeps NON_US_NOTE even when lk lacks cv=1
    const base = await sealWithNordicAndEvicted();
    const view0: any = await pin(base);
    const one: any = await view0.json([VM_COMPANY_KEY]);
    const siveOpt = (await view0.json(["v213:options:v2:s2"])).options["SIVE.ST"];
    const muCard = structuredClone(one.cards.MU);
    const twCard = { ...muCard, ticker: "2337.TW", rank: 2, has_option_card: true, option_shard: "v213:options:v2" };
    const cards2 = { ...one.cards, "2337.TW": twCard };
    const twOpt = structuredClone(siveOpt);
    twOpt.monthly.ticker = "2337.TW";
    const rawPtr = JSON.parse(await base.PUBLIC_CACHE.get("snapshot:current", "text"));
    const run = rawPtr.run_id;
    const rawSeal = JSON.parse(await base.PUBLIC_CACHE.get(`snapshot:${run}:${SNAPSHOT_SEAL_KEY}`, "text"));
    const extras = new Map<string, string>();
    const enc = new TextEncoder();
    const shaHex = async (s: string) => Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", enc.encode(s))), b => b.toString(16).padStart(2, "0")).join("");
    const optRaw = JSON.stringify({ schema: "v213-options-v2", generated_at: GENERATED, options: { "2337.TW": twOpt, "SIVE.ST": siveOpt } });
    const coRaw = JSON.stringify({ ...one, cards: cards2, lk: { v: 1, rows: lk8.rows } });
    for (const [k, raw] of [[VM_COMPANY_KEY, coRaw], ["v213:options:v2", optRaw]] as const) {
      const d = await shaHex(raw); rawSeal.objects[k] = { sha256: d, utf8_bytes: enc.encode(raw).byteLength }; extras.set(`blob:v1:${d}`, raw);
    }
    // 3) MAJOR-02: monthly fallback identity conflict must report 每月期權, not 每週期權
    const idS = JSON.stringify({
      schema: "v213-identity-shard-v2", kind: "symbol", bucket: "S", generated_at: GENERATED,
      feeds: [{ id: "nasdaq_nordic", url: "https://example.invalid/nordic", retrieved_at: GENERATED, sha256: "a".repeat(64) }],
      rows: [
        ["SIVE", "NASDAQ STOCKHOLM", "SWEDEN", "Sweden", "Sivers A", null, "COMMON_STOCK", "SEK", 0, null],
        ["SIVE", "NASDAQ STOCKHOLM", "SWEDEN", "Sweden", "Sivers B", null, "COMMON_STOCK", "SEK", 0, null],
      ],
    });
    const idDig = await shaHex(idS);
    rawSeal.objects[identitySymbolKey("S")] = { sha256: idDig, utf8_bytes: enc.encode(idS).byteLength };
    extras.set(`blob:v1:${idDig}`, idS);
    const newSealStr = JSON.stringify(rawSeal); rawPtr.seal_sha256 = await shaHex(newSealStr);
    extras.set(`snapshot:${run}:${SNAPSHOT_SEAL_KEY}`, newSealStr); extras.set("snapshot:current", JSON.stringify(rawPtr));
    const env2: any = {
      ...base,
      PUBLIC_CACHE: { get: async (k: string, o?: any) => (extras.has(k) ? ((o === "json" || o?.type === "json") ? JSON.parse(extras.get(k)!) : extras.get(k)!) : base.PUBLIC_CACHE.get(k, o)) },
    };

    const top20Co = (await v342SecLineAnswer(env2, parseQuery("Top20 公司 2337.TW"))) as any[];
    assertLineMessages(top20Co);
    expect(top20Co.length).toBe(2);
    expect(JSON.stringify(top20Co[0])).toContain(NON_US_NOTE);
    expect(top20Co[1]?.type).toBe("flex"); expect(top20Co[1]?.altText).toContain("2337.TW");

    // Card rendered via buildCompanyCardFromViewModel carries NON_US_NOTE without relying on lk.cv === 1
    expect(buildCompanyCardFromViewModel({ ...one, cards: cards2 }, "2337.TW")).not.toBeNull();

    // MAJOR-01: suffixed 000660.KS must NOT match unrelated bare/ST keys in company-deep HV fallback
    const hvMiss = await withHvFallback(
      { hasSealedObject: (k: string) => k === VM_COMPANY_DEEP_KEY, json: async () => ({ schema: "V351_COMPANY_DEEP_VIEW_MODEL_V1", as_of: GENERATED.slice(0, 10), cards: { "000660-KS.ST": { op: { w: ["hv", 7, 50, 100, "SEK", 90, 110, "W"] } } } }) } as any,
      optionsUnavailableReport("000660.KS", "weekly", "韓國市場：需另行授權", false, true),
    );
    expect(JSON.stringify(hvMiss)).not.toContain("SEK");

    // MAJOR-02: bare "SIVE 期權" auto monthly fallback reporting conflict uses 每月期權 label
    const moConflict = (await v342LegacyOptionsAnswer(env2, parseQuery("SIVE 期權"))) as any[];
    const conflictTxt = JSON.stringify(moConflict);
    expect(conflictTxt).toContain("身分資料存在衝突");
    expect(conflictTxt).toContain("每月期權");
    expect(conflictTxt).not.toContain("每週期權｜");
  });
  it("CE-46: R9 fixes — 13-market parseLookup parity, 2337 collision disambiguation, 2026 year guard, WTC.AX NON_US_NOTE & CONSUMER_BRAND_PLATFORM", async () => {
    const lk13 = {
      v: 1,
      rows: [
        ...(["UK", "SWEDEN", "EUROPE", "JAPAN", "KOREA", "TAIWAN", "CANADA", "HK", "AUSTRALIA", "SWITZERLAND", "INDIA", "SINGAPORE", "NORDIC"] as const).map((k, idx) => ({
          s: k === "AUSTRALIA" ? "WTC.AX" : k === "SINGAPORE" ? "D05.SI" : k === "SWITZERLAND" ? "NESN.SW" : k === "INDIA" ? "TCS.NS" : k === "NORDIC" ? "NOKIA.HE" : k === "HK" ? "2337.HK" : `M${idx}.TW`,
          a: k === "AUSTRALIA" ? ["WTC"] : k === "SINGAPORE" ? ["D05"] : k === "HK" ? ["2337"] : [`MK${idx}`],
          n: `${k} Corp`, x: `${k}EX`, c: k === "AUSTRALIA" ? "AUD" : k === "SINGAPORE" ? "SGD" : k === "HK" ? "HKD" : "USD", k, i: null, cv: 0 as const, src: "REVIEWED",
        })),
        { s: "2337.TW", a: ["2337", "MXIC"], n: "Macronix", x: "TWSE", c: "TWD", k: "TAIWAN", i: null, cv: 0 as const, src: "REVIEWED" },
        { s: "GALP.LS", a: ["GALP"], n: "Galp", x: "EURONEXT LISBON", c: "EUR", k: "EUROPE", i: null, cv: 0 as const, src: "REVIEWED" },
        { s: "RYA.IR", a: ["RYAAY"], n: "Ryanair", x: "EURONEXT DUBLIN", c: "EUR", k: "EUROPE", i: null, cv: 0 as const, src: "REVIEWED" },
        { s: "NOVO-B.CO", a: ["NOVO-B"], n: "Novo", x: "NASDAQ COPENHAGEN", c: "DKK", k: "NORDIC", i: null, cv: 0 as const, src: "REVIEWED" },
        { s: "EQNR.OL", a: ["EQNR"], n: "Equinor", x: "OSLO", c: "NOK", k: "NORDIC", i: null, cv: 0 as const, src: "REVIEWED" },
        { s: "MAREL.IC", a: ["MAREL"], n: "Marel", x: "ICELAND", c: "ISK", k: "NORDIC", i: null, cv: 0 as const, src: "REVIEWED" },
      ],
    };
    const parsed13 = parseLookup(lk13);
    expect(parsed13).not.toBeNull();
    expect(resolveLookup(parsed13!, "WTC")?.s).toBe("WTC.AX");
    expect(resolveLookup(parsed13!, "D05")?.s).toBe("D05.SI");
    expect(resolveLookup(parsed13!, "GALP.LS")?.k).toBe("EUROPE");
    expect(resolveLookup(parsed13!, "NOVO-B.CO")?.k).toBe("NORDIC");

    // MAJOR-02: 4-digit year 2026 must NOT resolve as a company lookup query
    expect(v342QueryKind(parseQuery("Top20 公司 2026"))).toBeNull();
    expect(v342QueryKind(parseQuery("2026"))).toBeNull();

    const base = await sealWithNordicAndEvicted();
    const view0: any = await pin(base);
    const one: any = await view0.json([VM_COMPANY_KEY]);
    const { option_shard: _drop, ...muNoOpt } = structuredClone(one.cards.MU);
    const wtcCard = {
      ...muNoOpt,
      ticker: "WTC.AX",
      has_option_card: false,
      option_shard: null,
      name_zh: ["WiseTech Global", "REVIEWED"],
      q: { p: 120.5, c: "AUD", d: GENERATED.slice(0, 10) },
      sr: { ar: "CONSUMER_BRAND_PLATFORM", th: "BOTTLENECK_THESIS", ec: "NONE", op: ["營運槓桿已確認"], rf: ["存在未量化併購"], fl: ["營收年增放緩"] },
    };
    const twCard = { ...muNoOpt, ticker: "2337.TW", has_option_card: false, option_shard: null, name_zh: ["旺宏", "REVIEWED"] };
    const cards3 = { ...one.cards, "2337.TW": twCard, "WTC.AX": wtcCard };
    const coRaw = JSON.stringify({ ...one, cards: cards3, lk: lk13 });
    const rawPtr = JSON.parse(await base.PUBLIC_CACHE.get("snapshot:current", "text"));
    const run = rawPtr.run_id;
    const rawSeal = JSON.parse(await base.PUBLIC_CACHE.get(`snapshot:${run}:${SNAPSHOT_SEAL_KEY}`, "text"));
    const extras = new Map<string, string>();
    const enc = new TextEncoder();
    const shaHex = async (s: string) => Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", enc.encode(s))), b => b.toString(16).padStart(2, "0")).join("");
    const coDig = await shaHex(coRaw);
    rawSeal.objects[VM_COMPANY_KEY] = { sha256: coDig, utf8_bytes: enc.encode(coRaw).byteLength };
    extras.set(`blob:v1:${coDig}`, coRaw);
    const newSealStr = JSON.stringify(rawSeal);
    rawPtr.seal_sha256 = await shaHex(newSealStr);
    extras.set(`snapshot:${run}:${SNAPSHOT_SEAL_KEY}`, newSealStr);
    extras.set("snapshot:current", JSON.stringify(rawPtr));
    const env3: any = {
      ...base,
      PUBLIC_CACHE: { get: async (k: string, o?: any) => (extras.has(k) ? ((o === "json" || o?.type === "json") ? JSON.parse(extras.get(k)!) : extras.get(k)!) : base.PUBLIC_CACHE.get(k, o)) },
    };

    expect(await v342SecLineAnswer(env3, parseQuery("Top20 公司 2026"))).toBeNull();

    // Numeric collision on "2337" asks user to clarify suffix instead of silently picking one market
    for (const q of ["2337", "Top20 公司 2337"]) {
      const col = (await v342SecLineAnswer(env3, parseQuery(q))) as any[];
      const colTxt = JSON.stringify(col);
      expect(colTxt).toContain("2337.HK");
      expect(colTxt).toContain("2337.TW");
    }

    // WTC.AX company card carries NON_US_NOTE in flag-off contract AND renders CONSUMER_BRAND_PLATFORM cleanly in V352_UX="1"
    const wtcRes = (await v342SecLineAnswer(env3, parseQuery("Top20 公司 WTC.AX"))) as any[];
    assertLineMessages(wtcRes);
    expect(JSON.stringify(wtcRes)).toContain(NON_US_NOTE);

    const wtcUxRes = (await v342SecLineAnswer({ ...env3, V352_UX: "1" }, parseQuery("Top20 公司 WTC.AX"))) as any[];
    assertLineMessages(wtcUxRes);
    const wtcUxTxt = JSON.stringify(wtcUxRes);
    expect(wtcUxTxt).toContain(NON_US_NOTE);
    expect(wtcUxTxt).toContain("消費品牌與平台複利");
    expect(wtcUxTxt).not.toContain("資料暫不可用");
    expect(wtcUxTxt).not.toContain("CONSUMER_BRAND_PLATFORM");

    // Direct buildCompanyUxMessages also renders CONSUMER_BRAND_PLATFORM with non-blank archetype text
    const uxMsgs = buildCompanyUxMessages(wtcCard as any, one.generated_at ?? GENERATED, (one.generated_at ?? GENERATED).slice(0, 10), {}, false);
    assertLineMessages(uxMsgs);
    const uxTxt = JSON.stringify(uxMsgs);
    expect(uxTxt).toContain("消費品牌與平台複利");
    expect(uxTxt).not.toContain("資料暫不可用");
  });
  it("CE-47: Frontier E sr.{ue, fq, lc, vg, rt} parses cleanly, drops poisoned/overlong optional fields, renders under V352_UX=\"1\", and leaves V352_UX=\"0\" untouched", async () => {
    const base = await sealWithNordicAndEvicted();
    const view0: any = await pin(base);
    const one: any = await view0.json([VM_COMPANY_KEY]);
    const sha = (await sealedReportSha(view0))!;
    const srFull = {
      ar: "HARDWARE_SUPPLY_BOTTLENECK", th: "BOTTLENECK_THESIS", ec: "NONE",
      op: ["營業槓桿擴張"], rf: ["毛利率收斂須觀察"], fl: ["毛利率年減達 10 個百分點以上"],
      ue: "營業槓桿擴張、自由現金流為正", fq: "應計品質穩健", lc: "供應鏈領先正向（2330.TW）",
      vg: "EV/營收｜無內在錨點（歷史實績）", rt: "連續兩季營收年增低於 20%",
    };
    const muPlain = structuredClone(one.cards.MU);
    delete muPlain.sr;
    const poisoned = { ...structuredClone(srFull), vg: "目標價 999", rt: "RAW_BAD_TOKEN", lc: "過長".repeat(40) };
    const parsedPoisoned = parseV345CompanyViewModel({ ...structuredClone(one), cards: { ...one.cards, MU: { ...muPlain, sr: poisoned } } }, sha, NOW)!;
    expect(parsedPoisoned.cards.MU!.sr).toEqual({ ar: srFull.ar, th: srFull.th, ec: srFull.ec, op: srFull.op, rf: srFull.rf, fl: srFull.fl, ue: srFull.ue, fq: srFull.fq });
    const parsedGood = parseV345CompanyViewModel({ ...structuredClone(one), cards: { ...one.cards, MU: { ...muPlain, sr: srFull } } }, sha, NOW)!;
    expect(parsedGood.cards.MU!.sr).toEqual(srFull);

    const envOf = async (muCard: any) => {
      const coRaw = JSON.stringify({ ...one, cards: { ...one.cards, MU: muCard } });
      const rawPtr = JSON.parse(await base.PUBLIC_CACHE.get("snapshot:current", "text"));
      const run = rawPtr.run_id;
      const rawSeal = JSON.parse(await base.PUBLIC_CACHE.get(`snapshot:${run}:${SNAPSHOT_SEAL_KEY}`, "text"));
      const enc = new TextEncoder(), shaHex = async (s: string) => Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", enc.encode(s))), b => b.toString(16).padStart(2, "0")).join("");
      const coDig = await shaHex(coRaw);
      rawSeal.objects[VM_COMPANY_KEY] = { sha256: coDig, utf8_bytes: enc.encode(coRaw).byteLength };
      const newSealStr = JSON.stringify(rawSeal); rawPtr.seal_sha256 = await shaHex(newSealStr);
      const ov = new Map([[`blob:v1:${coDig}`, coRaw], [`snapshot:${run}:${SNAPSHOT_SEAL_KEY}`, newSealStr], ["snapshot:current", JSON.stringify(rawPtr)]]);
      return { ...base, PUBLIC_CACHE: { get: async (k: string, o?: any) => ov.has(k) ? ((o === "json" || o?.type === "json") ? JSON.parse(ov.get(k)!) : ov.get(k)!) : base.PUBLIC_CACHE.get(k, o) } };
    };
    const [envPlain, envSr] = await Promise.all([envOf(muPlain), envOf({ ...muPlain, sr: srFull })]);
    const offPlain = await v342SecLineAnswer({ ...envPlain, V352_UX: "0" } as any, parseQuery("Top20 公司 MU"));
    const offSr = await v342SecLineAnswer({ ...envSr, V352_UX: "0" } as any, parseQuery("Top20 公司 MU"));
    expect(JSON.stringify(offSr)).toBe(JSON.stringify(offPlain));

    const onSr = (await v342SecLineAnswer({ ...envSr, V352_UX: "1" } as any, parseQuery("Top20 公司 MU"))) as any[];
    assertLineMessages(onSr);
    const flat = JSON.stringify(onSr);
    hasAll(flat, [srFull.ue, srFull.fq, srFull.lc, srFull.vg, srFull.rt]);
    expect(flat).not.toContain("資料暫不可用");
    const visibleText = nodesOf(onSr, n => n.type === "text" && typeof n.text === "string").map(n => n.text).join("\n");
    expect(/\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b/.test(visibleText)).toBe(false);
    expect(nodesOf(onSr, n => n.type === "text" && ("width" in n || "height" in n))).toEqual([]);
    for (const re of BANNED) expect(re.test(flat), `CE-47:${re}`).toBe(false);
  });
});
