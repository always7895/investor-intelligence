// V3.4.4 UI Restore 1: Top20 Flex, macro industry product (BLS PPI + SEC XBRL via build_v213_macro_industry_research),
// rich-menu + Amendment A1 command table through processAuthorizedLineEvent, and dynamic /health flags. Offline only.
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { asKv, MemoryKv } from "./fake-kv";
import { sealUnboundReport } from "./sealed-report-migration";
import { SNAPSHOT_SEAL_KEY } from "../src/v213/snapshot-seal";
import { assertLineMessages } from "../src/line-messages";

type Doc = Record<string, any>;
const CATALOG_MODULE = "../../config/public-options-provider-candidates.json";
const historical = JSON.parse(readFileSync(resolve(__dirname, "fixtures/options-provider-catalog-pre-v30.json"), "utf-8")) as Doc;
const optFixture = JSON.parse(readFileSync(resolve(__dirname, "fixtures/v13-nordic-options.json"), "utf-8")) as Doc;
const secReport = JSON.parse(readFileSync(resolve(__dirname, "../../tests/golive/fixtures/kv-prior/k013.bin"), "utf-8")) as Doc;
const macroFixtureRaw = readFileSync(resolve(__dirname, "fixtures/v344-macro-body.json"), "utf-8");
const clone = <T>(v: T): T => JSON.parse(JSON.stringify(v)) as T;
const GENERATED = "2026-10-19T08:00:00Z";
const NOW = Date.parse("2026-10-19T08:05:00Z");
const RUN = "20261019T080000Z-abcdefabcde4";
const NASDAQ_UNADMITTED: Doc = {
  id: "nasdaq_public_option_chain", name: "Nasdaq public option-chain pages", authority: "Nasdaq", jurisdictions: ["US"],
  data_roles: ["delayed_quotes_candidate", "contract_reference"], official_url: "https://www.nasdaq.com/market-activity/stocks",
  rights_evidence_url: "https://www.nasdaq.com/market-activity/quotes/option-chain", rights_status: "review_before_enable",
  automated_access_allowed: null, rights_reviewed_at: null, review_notes: "Automated API access remains unverified.",
  adapter_status: "not_implemented", runtime_enabled: false, line_quote_eligible: false,
};
const sha = async (text: string) => Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text))),
  b => b.toString(16).padStart(2, "0")).join("");

function report(opts: { nullFirstMargin?: boolean } = {}): Doc {
  const r = clone(secReport);
  r.generated_at = GENERATED;
  r.coverage.sec_identity_retrieved_at = "2026-10-19T07:50:00Z";
  r.coverage.sec_annual_retrieved_at = "2026-10-19T07:50:00Z";
  if (opts.nullFirstMargin) {
    r.ranks[0].net_income_margin = null;
    r.records[0].net_income_margin = null;
    const u = r.universe.find((row: Doc) => row.ticker === r.ranks[0].ticker);
    if (u) u.net_income_margin = null;
  }
  return r;
}

function macroBodyFor(generatedAt: string, asOf: string): string {
  const doc = JSON.parse(macroFixtureRaw) as Doc;
  doc.generated_at = generatedAt;
  if (doc.data_basis) doc.data_basis.as_of = asOf;
  return JSON.stringify(doc);
}

async function world() {
  const catalog = clone(historical);
  catalog.providers = catalog.providers.map((p: Doc) => (p.id === "nasdaq_public_option_chain" ? clone(NASDAQ_UNADMITTED) : p));
  vi.resetModules();
  vi.doMock(CATALOG_MODULE, () => ({ default: catalog }));
  return {
    sec: await import("../src/v213/v342-sec-growth"),
    top20: await import("../src/v213/v342-top20-card"),
    macro: await import("../src/v213/v342-macro"),
    menu: await import("../src/v213/v342-menu"),
    richMenu: await import("../src/v213/v342-public-answer"),
    worker: await import("../src/v213/v342-line"),
    prod: (await import("../src/v213/v342-production-worker")).default,
    core: await import("../src/core"),
  };
}

async function envWith(opts: { macroBody?: string | null; optionsAt?: string | null; optionsMap?: Doc; nullFirstMargin?: boolean } = {}) {
  const kv = new MemoryKv();
  kv.values.set("v213:top20-report:latest", JSON.stringify(report({ nullFirstMargin: opts.nullFirstMargin })));
  kv.values.set("last_successful_pipeline_timestamp", GENERATED);
  if (opts.macroBody !== undefined && opts.macroBody !== null) {
    kv.values.set("v213:macro-industry:latest", opts.macroBody);
  }
  await sealUnboundReport(kv, RUN);
  const sealKey = `snapshot:${RUN}:${SNAPSHOT_SEAL_KEY}`;
  const seal = JSON.parse(kv.values.get(sealKey)!);
  let mutated = false;
  if (opts.macroBody !== undefined && opts.macroBody !== null) {
    const key = `snapshot:${RUN}:v213:macro-industry:latest`;
    kv.values.set(key, opts.macroBody);
    seal.objects["v213:macro-industry:latest"] = {
      sha256: await sha(opts.macroBody),
      utf8_bytes: new TextEncoder().encode(opts.macroBody).byteLength,
    };
    mutated = true;
  }
  if (opts.optionsAt !== undefined && opts.optionsAt !== null) {
    const body = JSON.stringify({
      schema: "v213-options-v2",
      generated_at: opts.optionsAt,
      options: opts.optionsMap ?? optFixture.both.options,
    });
    const digest = await sha(body);
    seal.objects["v213:options:v2"] = { sha256: digest, utf8_bytes: new TextEncoder().encode(body).byteLength };
    kv.values.set(`blob:v1:${digest}`, body);
    mutated = true;
  }
  if (mutated) {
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

describe("V3.4.4 Top20 Flex from real v342 report fixture", () => {
  it("builds 5 valid Flex carousels (21 bubbles) with honest 無報價/未提供 and zero fabricated prices", async () => {
    const w = await world();
    const r = report({ nullFirstMargin: true });
    const messages = w.top20.buildV342Top20FlexMessages(r as any);
    assertLineMessages(messages);
    expect(messages).toHaveLength(5);
    expect(messages.every(m => m.type === "flex")).toBe(true);
    const bubbleCount = messages.reduce((sum, m: any) => sum + m.contents.contents.length, 0);
    expect(bubbleCount).toBe(21);
    for (const m of messages as any[]) {
      expect(m.contents.contents.length).toBeLessThanOrEqual(5);
      expect(m.altText.length).toBeLessThanOrEqual(60);
    }
    const serialized = flat(messages);
    expect(serialized).toContain("SEC 財報成長 Top20");
    expect(serialized).toContain("無報價");
    expect(serialized).toContain("未提供");
    expect(serialized).toContain(r.ranks[0].ticker);
    expect(serialized).toContain(r.ranks[19].ticker);
    expect(serialized).not.toContain("瑞典報價：PAUSED");
    expect(serialized).not.toContain("原期權模組不在此版新功能範圍");
    expect(serialized).not.toMatch(/目標價：|last_price|market_cap|long_term_return/);
  });

  it("answers Top20 and 每日TOP20榜單 with Flex, Top20 文字 with text, and removes stale PAUSED header", async () => {
    const w = await world();
    const env = await envWith();
    for (const cmd of ["Top20", "每日TOP20榜單", "每日 TOP20 榜單"]) {
      const out = (await w.sec.v342SecLineAnswer(env, w.core.parseQuery(cmd))) as any[];
      expect(Array.isArray(out), cmd).toBe(true);
      expect(out[0].type, cmd).toBe("flex");
      expect(flat(out)).toContain("SEC 財報成長 Top20");
    }
    const textOut = (await w.sec.v342SecLineAnswer(env, w.core.parseQuery("Top20 文字"))) as any[];
    expect(textOut[0].type).toBe("text");
    expect(flat(textOut)).not.toContain("瑞典報價：PAUSED");
    expect(flat(textOut)).not.toContain("原期權模組不在此版新功能範圍");
  });
});

describe("v3.5.2 T3: no raw status code on any user text path", () => {
  it("Top20, company, menu, help, usage, macro and free-text answers (Flex, text and altText) never show NO_QUOTE or PAUSED", async () => {
    const w = await world();
    const env = await envWith({ macroBody: macroBodyFor(GENERATED, "2026-10-18") });
    const t = report().ranks[0].ticker as string;
    const STATUS = { version: "3.8.0", secStatus: "OK", secGeneratedAt: GENERATED, macroStatus: "OK", macroAsOf: GENERATED, optionsStatus: "OK", optionsAsOf: null };
    const seen: string[] = [w.sec.V342_HELP_TEXT, w.sec.V342_NO_FREE_FORM_REPLY, w.menu.V342_COMPANY_USAGE_TEXT,
      String(w.sec.formatV342Company(report() as any, t)), flat(w.menu.buildV342MenuMessages(false)), flat(w.menu.buildV342MenuMessages(true)),
      flat(w.menu.buildV342SystemStatusMessages(STATUS, false)), flat(w.menu.buildV342SystemStatusMessages(STATUS, true))];
    const answers: string[] = [];
    for (const cmd of ["Top20", "Top20 文字", `Top20 公司 ${t}`, "宏觀產業分析", "當輪產業分布", "當輪產業分布 文字", "潛力榜"]) {
      answers.push(flat(await w.sec.v342SecLineAnswer(env, w.core.parseQuery(cmd))));
    }
    expect(answers.map(x => x.length > 200), JSON.stringify(answers.map(x => x.slice(0, 60)))).toEqual(answers.map(() => true));   // real answers, not an empty pass
    for (const [i, x] of [...seen, ...answers].entries()) expect(x, `path ${i}`).not.toMatch(/[A-Z]{3,}_[A-Z_]{3,}/);   // any machine code, not only the three seen first
  });
});

describe("v3.5.4: no score on the macro card in either flag state", () => {
  it("flag OFF and ON both show no 機會分 (Flex, text, altText, an older stored event's points delta) and keep rank, rotation line and reason figures", async () => {
    const w = await world();
    const hist = { v: 1, since: "2026-10-01", events: [{ d: "2026-10-12", in: [["networking", "網通", "最大變動：BLS PPI 年增 +3.1%→+12.3%（機會分 +9.2）"], ["semiconductors", "半導體", "本身各項分數與上次相同，名次來自其他產業的變動"], ["robotics", "機器人", "無法計算分數變動（設定檔沒有分數公式）"]], out: [] }] };   // two older stored reasons that say 分數
    const doc = JSON.parse(macroBodyFor(GENERATED, "2026-10-18")) as Doc;
    doc.rotation_history = hist;
    const base = await envWith({ macroBody: JSON.stringify(doc) });
    const ask = async (cmd: string, ux: boolean) => flat(await w.sec.v342SecLineAnswer(ux ? { ...base, V352_UX: "1" } : base, w.core.parseQuery(cmd)));
    for (const cmd of ["宏觀產業分析", "宏觀產業分析 文字", "宏觀產業卡片 semiconductors", "宏觀產業卡片 semiconductors 文字"]) {
      const off = await ask(cmd, false), on = await ask(cmd, true);
      expect(off, `OFF ${cmd}`).not.toMatch(/機會分|分數構成|條長＝/);
      expect(off, `OFF ${cmd}`).toMatch(/第 ?1 ?名|"1"/);
      expect(on, `ON ${cmd}`).not.toMatch(/機會分|分數構成|條長＝/);
      expect(on, `ON ${cmd}`).toMatch(/第 ?1 ?名|"1"/);
      expect(on.length, cmd).toBeGreaterThan(300);
    }
    const on = await ask("宏觀產業分析", true);
    expect(on).toContain("BLS PPI 年增 +3.1%→+12.3%");     // the figure move stays, its points do not
    expect(on).toContain("上次重算");
    const off = await ask("宏觀產業分析", false);
    for (const [name, t] of [["on", on], ["off", off]] as const) { expect(t, name).not.toMatch(/分數|評分|機會分/); expect(t, name).toContain("本身各項指標與上次相同"); }
    expect(off).toContain("BLS PPI 年增 +3.1%→+12.3%");
    expect(off).not.toContain("機會分");
  });
});

describe("V3.4.4 Macro industry product (present -> Flex; absent/stale -> honest card)", () => {
  it("renders Flex cards for all macro routes when sealed body is fresh and shows cached rotation as_of", async () => {
    const w = await world();
    const body = macroBodyFor(GENERATED, "2026-10-18");
    expect(new TextEncoder().encode(body).byteLength).toBeLessThanOrEqual(100_000);
    const env = await envWith({ macroBody: body });

    for (const cmd of ["宏觀產業分析", "TOP5產業總覽"]) {
      const out = (await w.sec.v342SecLineAnswer(env, w.core.parseQuery(cmd))) as any[];
      expect(Array.isArray(out), cmd).toBe(true);
      expect(out.every(m => m.type === "flex"), cmd).toBe(true);
      assertLineMessages(out);
      expect(flat(out)).toContain("TOP5產業總覽");
      expect(flat(out)).toContain("2026-10-18");
      expect(flat(out)).toContain("semiconductors");
    }

    for (const cmd of ["宏觀產業卡片 semiconductors", "宏觀產業 卡片 semiconductors"]) {
      const out = (await w.sec.v342SecLineAnswer(env, w.core.parseQuery(cmd))) as any[];
      expect(out[0].type, cmd).toBe("flex");
      assertLineMessages(out);
      expect(flat(out)).toContain("Synthetic semiconductors");
    }

    for (const cmd of ["宏觀產業深度化分析 semiconductors", "宏觀產業 深度化分析 semiconductors"]) {
      const out = (await w.sec.v342SecLineAnswer(env, w.core.parseQuery(cmd))) as any[];
      expect(out[0].type, cmd).toBe("flex");
      assertLineMessages(out);
      expect(flat(out)).toContain("深度化分析");
    }

    const explosion = (await w.sec.v342SecLineAnswer(env, w.core.parseQuery("產業爆發榜"))) as any[];
    assertLineMessages(explosion);
    expect(explosion.some(m => m.type === "flex")).toBe(true);
    expect(flat(explosion)).toContain("TOP5產業總覽");

    const dist = (await w.sec.v342SecLineAnswer(env, w.core.parseQuery("當輪產業分布"))) as any[];
    assertLineMessages(dist);
    expect(dist[0].type).toBe("flex");
    expect(flat(dist)).toContain("當輪產業分布");
    expect(flat(dist)).toContain("家數占比");

    const spec = (await w.sec.v342SecLineAnswer(env, w.core.parseQuery("宏觀資料說明"))) as any[];
    assertLineMessages(spec);
    expect(flat(spec)).toContain("宏觀數據要求");
  });

  it("v3.5.2 M1: the Top5 shows the last rotation with its driving figure and the last recompute time; seals without history only lack the change lines", async () => {
    const w = await world();
    const body = (history?: unknown) => {
      const d = JSON.parse(macroBodyFor(GENERATED, "2026-10-18")) as Doc;
      if (history !== undefined) d.rotation_history = history;
      return JSON.stringify(d);
    };
    const event = { d: "2026-10-12", in: [["networking", "網通", "BLS PPI 年增 +3.1%→+12.3%"]], out: [["aerospace", "航太", "SEC 營收年增 +9.0%→+1.2%"]] };
    const ask = async (macroBody: string, cmd: string) => (await w.sec.v342SecLineAnswer(await envWith({ macroBody }), w.core.parseQuery(cmd))) as any[];
    for (const cmd of ["宏觀產業分析", "宏觀產業分析 文字"]) {
      const out = await ask(body({ v: 1, since: "2026-10-01", events: [event] }), cmd);
      assertLineMessages(out);
      const s = flat(out);
      expect(out[0].type, cmd).toBe(cmd.endsWith("文字") ? "text" : "flex");
      for (const part of ["TOP5 輪動紀錄", "最近一次輪動：2026-10-12", "移入 網通：BLS PPI 年增 +3.1%→+12.3%", "移出 航太：SEC 營收年增 +9.0%→+1.2%", "上次重算：10-19 16:00（台北）"]) expect(s, `${cmd} ${part}`).toContain(part);
    }
    const mv = flat(await ask(body({ v: 1, since: "2026-10-01", events: [{ d: "2026-10-12", in: [], out: [], mv: [["networking", "網通", 3, 1]] }] }), "宏觀產業分析"));
    expect(mv).toContain("名次變動 網通：#3→#1");
    expect(flat(await ask(body({ v: 1, since: "2026-10-01", events: [] }), "宏觀產業分析"))).toContain("自 2026-10-01 起 TOP5 無異動");
    for (const odd of [undefined, { v: 2 }, { v: 1, since: "2026-10-01", events: [{ d: "bad", in: [], out: [] }] }, { v: 1, since: "x", events: [event] }]) {
      const s = flat(await ask(body(odd), "宏觀產業分析"));
      expect(s).toContain("上次重算：10-19 16:00（台北）");
      expect(s).not.toContain("最近一次輪動");
      expect(s).not.toContain("無異動");
    }
  });

  it("answers absent or stale macro with honest 本輪資料未收錄 Flex card (never free-form refusal)", async () => {
    const w = await world();
    const absentEnv = await envWith({ macroBody: null });
    for (const cmd of ["宏觀產業分析", "TOP5產業總覽", "產業爆發榜", "宏觀產業卡片 semiconductors", "宏觀產業深度化分析 semiconductors"]) {
      const out = (await w.sec.v342SecLineAnswer(absentEnv, w.core.parseQuery(cmd))) as any[];
      expect(Array.isArray(out), cmd).toBe(true);
      expect(out[0].type, cmd).toBe("flex");
      assertLineMessages(out);
      expect(flat(out)).toContain("本輪資料未收錄");
      expect(flat(out)).not.toContain(w.sec.V342_NO_FREE_FORM_REPLY);
    }

    const staleEnv = await envWith({ macroBody: macroBodyFor("2026-10-18T00:00:00Z", "2026-10-17") });
    const staleOut = (await w.sec.v342SecLineAnswer(staleEnv, w.core.parseQuery("宏觀產業分析"))) as any[];
    expect(staleOut[0].type).toBe("flex");
    expect(flat(staleOut)).toContain("本輪資料未收錄");
    expect(flat(staleOut)).toContain("2026-10-18T00:00:00Z");
  });
});

describe("V3.4.4 Rich-menu & Amendment A1 table test through processAuthorizedLineEvent", () => {
  async function runEvent(text: string, opts: { macroBody?: string | null; optionsAt?: string | null } = {}) {
    const w = await world();
    const base = await envWith(opts);
    const env = {
      ...base,
      TENANT_PRIVATE_CACHE: asKv(new MemoryKv()),
      EPHEMERAL_SECURITY_CACHE: asKv(new MemoryKv()),
      V342_SEC_ONLY_MODE: "true",
      LINE_CHANNEL_SECRET: "SYNTHETIC_NOT_REAL",
      LINE_CHANNEL_ACCESS_TOKEN: "SYNTHETIC_NOT_REAL",
      [w.worker.V342_SEC_CORE]: w.sec.v342SecLineAnswer,
      [Symbol("v213.request-scoped-general-qa")]: async () => { throw new Error("MODEL_CALLED"); },
    } as any;
    const sent: any[] = [];
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input) !== "https://api.line.me/v2/bot/message/reply") throw new Error("NETWORK_FORBIDDEN");
      sent.push(...(JSON.parse(String(init?.body)) as { messages: any[] }).messages);
      return new Response("{}", { status: 200 });
    });
    try {
      await w.worker.processAuthorizedLineEvent(
        env,
        { waitUntil: () => { throw new Error("JOB_LANE_FORBIDDEN"); } } as unknown as ExecutionContext,
        { type: "message", replyToken: "SYNTHETIC_NOT_REAL", message: { id: "SYNTHETIC_NOT_REAL", type: "text", text } } as any,
        "tenant-v344-table",
      );
    } finally {
      fetchMock.mockRestore();
    }
    return { w, sent, flat: flat(sent), texts: sent.map(m => m.text ?? "").join("\n") };
  }

  it("every V342_RICH_MENU_ACTIONS, v3.4.0 RICH_MENU_ACTIONS, Flex button text and A1 command works without hitting refusal", async () => {
    const w = await world();
    const freshMacro = macroBodyFor(GENERATED, "2026-10-18");
    const commands = new Set<string>([
      ...w.menu.V342_RICH_MENU_ACTIONS.map(a => a.text),
      ...w.richMenu.RICH_MENU_ACTIONS.map(a => a.text),
      // All macro routes (A1)
      "宏觀產業分析", "TOP5產業總覽", "宏觀產業卡片 semiconductors", "宏觀產業 卡片 semiconductors",
      "宏觀產業深度化分析 semiconductors", "宏觀產業 深度化分析 semiconductors",
      "當輪產業分布", "當輪產業分布 文字", "宏觀資料說明", "宏觀資料說明 文字", "產業爆發榜",
      // All A1 menu/status/options/detail commands
      "選單", "選單 文字", "功能導覽", "期權教學", "全球期權來源狀態", "系統狀態", "系統狀態 文字",
      "瓶頸詳情 AAOI", "AAOI 詳情",
      // Top20 & company & options buttons
      "每日TOP20榜單", "Top20 文字", "Top20 公司 AAOI", "SIVE.ST 期權", "期權試算說明", "潛力榜", "訂單實現榜",
    ]);

    for (const state of [
      { label: "sealed", macroBody: freshMacro, optionsAt: GENERATED },
      { label: "absent", macroBody: null, optionsAt: null },
    ]) {
      for (const cmd of commands) {
        const res = await runEvent(cmd, state);
        expect(res.sent.length, `${state.label}:${cmd}`).toBeGreaterThan(0);
        expect(res.texts, `${state.label}:${cmd} hit refusal`).not.toBe(res.w.sec.V342_NO_FREE_FORM_REPLY);
        expect(res.flat, `${state.label}:${cmd} hit refusal`).not.toContain("LINE 自由問答已停用");
      }
    }

    // Free-form still hits the refusal
    const refusal = await runEvent("請問明年股價會漲多少？", { macroBody: freshMacro, optionsAt: GENERATED });
    expect(refusal.texts).toBe(refusal.w.sec.V342_NO_FREE_FORM_REPLY);
  });

  it("V342_HELP_TEXT comes from V342_RICH_MENU_ACTIONS and names every action", async () => {
    const w = await world();
    for (const action of w.menu.V342_RICH_MENU_ACTIONS) {
      expect(w.menu.V342_HELP_TEXT).toContain(action.text);
    }
  });
});

describe("V3.4.4 /health product_version and dynamic sweden flag", () => {
  it("reports 3.8.0 and reflects sealed options instead of hardcoded PAUSED", async () => {
    const w = await world();
    const withStockholm = await envWith({ optionsAt: GENERATED });
    const r1 = await w.prod.fetch(new Request("https://unit.test.invalid/health"), withStockholm, {} as ExecutionContext);
    const h1 = await r1.json() as any;
    expect(h1.product_version).toBe("3.8.0");
    expect(h1.sweden).toBe("OPTIONS_SEALED_QUOTES_PAUSED");

    const usOnly = await envWith({ optionsAt: GENERATED, optionsMap: { SYNTHUS00: optFixture.both.options.SYNTHUS00 } });
    const r2 = await w.prod.fetch(new Request("https://unit.test.invalid/health"), usOnly, {} as ExecutionContext);
    const h2 = await r2.json() as any;
    expect(h2.product_version).toBe("3.8.0");
    expect(h2.sweden).toBe("OPTIONS_SEALED_NO_SWEDEN_ROWS");

    const withoutOptions = await envWith({ optionsAt: null });
    const r3 = await w.prod.fetch(new Request("https://unit.test.invalid/health"), withoutOptions, {} as ExecutionContext);
    const h3 = await r3.json() as any;
    expect(h3.product_version).toBe("3.8.0");
    expect(h3.sweden).toBe("PAUSED");
  });
});
