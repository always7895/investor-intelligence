// V3.4.4 UI Restore 1: Top20 Flex, macro industry product, rich-menu + Amendment A1 command table, and dynamic /health flags.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { assertLineMessages } from "../src/line-messages";
import { hasAll } from "./helpers/flex-assert";
import { buildSealedEnv, CATALOG_PATH, flat, GENERATED, loadV342World, macroBodyFor, makeSecReport, optFixture, runAuthorizedLineEvent, V342_NOW } from "./helpers/v342-world-helper";

const RUN = "20261019T080000Z-abcdefabcde4", envWith = (o: Parameters<typeof buildSealedEnv>[1] = {}) => buildSealedEnv(RUN, o);
const askW = (w: Awaited<ReturnType<typeof loadV342World>>, env: any, q: string) => w.sec.v342SecLineAnswer(env, w.core.parseQuery(q));
beforeEach(() => { vi.useFakeTimers({ toFake: ["Date"] }); vi.setSystemTime(V342_NOW); });
afterEach(() => { vi.useRealTimers(); vi.doUnmock(CATALOG_PATH); });
describe("V3.4.4 Top20 Flex from real v342 report fixture", () => {
  it("builds 5 valid Flex carousels (21 bubbles) with honest 無報價/未提供 and zero fabricated prices", async () => {
    const w = await loadV342World(), r = makeSecReport({ nullFirstMargin: true }), messages = w.top20.buildV342Top20FlexMessages(r as any), serialized = flat(messages);
    assertLineMessages(messages); expect(messages).toHaveLength(5); expect(messages.every(m => m.type === "flex")).toBe(true); expect(messages.reduce((sum, m: any) => sum + m.contents.contents.length, 0)).toBe(21);
    for (const m of messages as any[]) { expect(m.contents.contents.length).toBeLessThanOrEqual(5); expect(m.altText.length).toBeLessThanOrEqual(60); }
    hasAll(serialized, ["SEC 財報成長 Top20", "無報價", "未提供", r.ranks[0].ticker, r.ranks[19].ticker]);
    expect(serialized).not.toContain("瑞典報價：PAUSED"); expect(serialized).not.toContain("原期權模組不在此版新功能範圍"); expect(serialized).not.toMatch(/目標價：|last_price|market_cap|long_term_return/);
  });
  it("answers Top20 and 每日TOP20榜單 with Flex, Top20 文字 with text, and removes stale PAUSED header", async () => {
    const w = await loadV342World(), env = await envWith();
    for (const cmd of ["Top20", "每日TOP20榜單", "每日 TOP20 榜單"]) { const out = (await askW(w, env, cmd)) as any[]; expect(Array.isArray(out), cmd).toBe(true); expect(out[0].type, cmd).toBe("flex"); expect(flat(out)).toContain("SEC 財報成長 Top20"); }
    const textOut = (await askW(w, env, "Top20 文字")) as any[]; expect(textOut[0].type).toBe("text"); expect(flat(textOut)).not.toContain("瑞典報價：PAUSED"); expect(flat(textOut)).not.toContain("原期權模組不在此版新功能範圍");
  });
});
describe("v3.5.2 T3: no raw status code on any user text path", () => {
  it("Top20, company, menu, help, usage, macro and free-text answers (Flex, text and altText) never show NO_QUOTE or PAUSED", async () => {
    const w = await loadV342World(), env = await envWith({ macroBody: macroBodyFor(GENERATED, "2026-10-18") }), t = makeSecReport().ranks[0].ticker as string, STATUS = { version: "4.0.0", secStatus: "OK", secGeneratedAt: GENERATED, macroStatus: "OK", macroAsOf: GENERATED, optionsStatus: "OK", optionsAsOf: null };
    const seen = [w.sec.V342_HELP_TEXT, w.sec.V342_NO_FREE_FORM_REPLY, w.menu.V342_COMPANY_USAGE_TEXT, String(w.sec.formatV342Company(makeSecReport() as any, t)), flat(w.menu.buildV342MenuMessages(false)), flat(w.menu.buildV342MenuMessages(true)), flat(w.menu.buildV342SystemStatusMessages(STATUS, false)), flat(w.menu.buildV342SystemStatusMessages(STATUS, true))];
    const answers = await Promise.all(["Top20", "Top20 文字", `Top20 公司 ${t}`, "宏觀產業分析", "當輪產業分布", "當輪產業分布 文字", "潛力榜"].map(async c => flat(await askW(w, env, c))));
    expect(answers.map(x => x.length > 200), JSON.stringify(answers.map(x => x.slice(0, 60)))).toEqual(answers.map(() => true));
    for (const [i, x] of [...seen, ...answers].entries()) expect(x, `path ${i}`).not.toMatch(/[A-Z]{3,}_[A-Z_]{3,}/);
  });
});
describe("v3.5.4: no score on the macro card in either flag state", () => {
  it("flag OFF and ON both show no 機會分 (Flex, text, altText, an older stored event's points delta) and keep rank, rotation line and reason figures", async () => {
    const w = await loadV342World(), doc = JSON.parse(macroBodyFor(GENERATED, "2026-10-18"));
    doc.rotation_history = { v: 1, since: "2026-10-01", events: [{ d: "2026-10-12", in: [["networking", "網通", "最大變動：BLS PPI 年增 +3.1%→+12.3%（機會分 +9.2）"], ["semiconductors", "半導體", "本身各項分數與上次相同，名次來自其他產業的變動"], ["robotics", "機器人", "無法計算分數變動（設定檔沒有分數公式）"]], out: [] }] };
    const base = await envWith({ macroBody: JSON.stringify(doc) }), ask = async (cmd: string, ux: boolean) => flat(await askW(w, ux ? { ...base, V352_UX: "1" } : base, cmd));
    for (const cmd of ["宏觀產業分析", "宏觀產業分析 文字", "宏觀產業卡片 semiconductors", "宏觀產業卡片 semiconductors 文字"])
      for (const [lbl, val] of [["OFF", await ask(cmd, false)], ["ON", await ask(cmd, true)]] as const) { expect(val, `${lbl} ${cmd}`).not.toMatch(/機會分|分數構成|條長＝/); expect(val, `${lbl} ${cmd}`).toMatch(/第 ?1 ?名|"1"/); if (lbl === "ON") expect(val.length, cmd).toBeGreaterThan(300); }
    const on = await ask("宏觀產業分析", true), off = await ask("宏觀產業分析", false); hasAll(on, ["BLS PPI 年增 +3.1%→+12.3%", "上次重算"]); expect(off).toContain("BLS PPI 年增 +3.1%→+12.3%"); expect(off).not.toContain("機會分");
    for (const [name, t] of [["on", on], ["off", off]] as const) { expect(t, name).not.toMatch(/分數|評分|機會分/); expect(t, name).toContain("本身各項指標與上次相同"); }
  });
});
describe("V3.4.4 Macro industry product (present -> Flex; absent/stale -> honest card)", () => {
  it("renders Flex cards for all macro routes when sealed body is fresh and shows cached rotation as_of", async () => {
    const w = await loadV342World(), body = macroBodyFor(GENERATED, "2026-10-18"); expect(new TextEncoder().encode(body).byteLength).toBeLessThanOrEqual(100_000);
    const env = await envWith({ macroBody: body }), checkFlex = async (cmd: string, contains: string[], everyFlex = false) => { const out = (await askW(w, env, cmd)) as any[]; assertLineMessages(out); expect(everyFlex ? out.every(m => m.type === "flex") : out[0].type === "flex" || out.some(m => m.type === "flex"), cmd).toBe(true); hasAll(flat(out), contains, cmd); };
    for (const cmd of ["宏觀產業分析", "TOP5產業總覽"]) await checkFlex(cmd, ["TOP5產業總覽", "2026-10-18", "semiconductors"], true);
    for (const cmd of ["宏觀產業卡片 semiconductors", "宏觀產業 卡片 semiconductors"]) await checkFlex(cmd, ["Synthetic semiconductors"]);
    for (const cmd of ["宏觀產業深度化分析 semiconductors", "宏觀產業 深度化分析 semiconductors"]) await checkFlex(cmd, ["深度化分析"]);
    await checkFlex("產業爆發榜", ["TOP5產業總覽"]); await checkFlex("當輪產業分布", ["當輪產業分布", "家數占比"]); await checkFlex("宏觀資料說明", ["宏觀數據要求"]);
  });
  it("v3.5.2 M1: the Top5 shows the last rotation with its driving figure and the last recompute time; seals without history only lack the change lines", async () => {
    const w = await loadV342World(), body = (history?: unknown) => { const d = JSON.parse(macroBodyFor(GENERATED, "2026-10-18")); if (history !== undefined) d.rotation_history = history; return JSON.stringify(d); };
    const event = { d: "2026-10-12", in: [["networking", "網通", "BLS PPI 年增 +3.1%→+12.3%"]], out: [["aerospace", "航太", "SEC 營收年增 +9.0%→+1.2%"]] }, ask = async (macroBody: string, cmd: string) => (await askW(w, await envWith({ macroBody }), cmd)) as any[];
    for (const cmd of ["宏觀產業分析", "宏觀產業分析 文字"]) { const out = await ask(body({ v: 1, since: "2026-10-01", events: [event] }), cmd), s = flat(out); assertLineMessages(out); expect(out[0].type, cmd).toBe(cmd.endsWith("文字") ? "text" : "flex"); hasAll(s, ["TOP5 輪動紀錄", "最近一次輪動：2026-10-12", "移入 網通：BLS PPI 年增 +3.1%→+12.3%", "移出 航太：SEC 營收年增 +9.0%→+1.2%", "上次重算：10-19 16:00（台北）"], cmd); }
    expect(flat(await ask(body({ v: 1, since: "2026-10-01", events: [{ d: "2026-10-12", in: [], out: [], mv: [["networking", "網通", 3, 1]] }] }), "宏觀產業分析"))).toContain("名次變動 網通：#3→#1");
    expect(flat(await ask(body({ v: 1, since: "2026-10-01", events: [] }), "宏觀產業分析"))).toContain("自 2026-10-01 起 TOP5 無異動");
    for (const odd of [undefined, { v: 2 }, { v: 1, since: "2026-10-01", events: [{ d: "bad", in: [], out: [] }] }, { v: 1, since: "x", events: [event] }]) { const s = flat(await ask(body(odd), "宏觀產業分析")); expect(s).toContain("上次重算：10-19 16:00（台北）"); expect(s).not.toContain("最近一次輪動"); expect(s).not.toContain("無異動"); }
  });
  it("answers absent or stale macro with honest 本輪資料未收錄 Flex card (never free-form refusal)", async () => {
    const w = await loadV342World(), absentEnv = await envWith({ macroBody: null });
    for (const cmd of ["宏觀產業分析", "TOP5產業總覽", "產業爆發榜", "宏觀產業卡片 semiconductors", "宏觀產業深度化分析 semiconductors"]) { const out = (await askW(w, absentEnv, cmd)) as any[]; expect(Array.isArray(out) && out[0].type === "flex", cmd).toBe(true); assertLineMessages(out); expect(flat(out)).toContain("本輪資料未收錄"); expect(flat(out)).not.toContain(w.sec.V342_NO_FREE_FORM_REPLY); }
    const staleOut = (await askW(w, await envWith({ macroBody: macroBodyFor("2026-10-18T00:00:00Z", "2026-10-17") }), "宏觀產業分析")) as any[]; expect(staleOut[0].type).toBe("flex"); hasAll(flat(staleOut), ["本輪資料未收錄", "2026-10-18T00:00:00Z"]);
  });
});
describe("V3.4.4 Rich-menu & Amendment A1 table test through processAuthorizedLineEvent", () => {
  it("every V342_RICH_MENU_ACTIONS, v3.4.0 RICH_MENU_ACTIONS, Flex button text and A1 command works without hitting refusal", async () => {
    const w = await loadV342World(), freshMacro = macroBodyFor(GENERATED, "2026-10-18"), commands = new Set<string>([...w.menu.V342_RICH_MENU_ACTIONS.map(a => a.text), ...w.richMenu.RICH_MENU_ACTIONS.map(a => a.text), "宏觀產業分析", "TOP5產業總覽", "宏觀產業卡片 semiconductors", "宏觀產業 卡片 semiconductors", "宏觀產業深度化分析 semiconductors", "宏觀產業 深度化分析 semiconductors", "當輪產業分布", "當輪產業分布 文字", "宏觀資料說明", "宏觀資料說明 文字", "產業爆發榜", "選單", "選單 文字", "功能導覽", "期權教學", "全球期權來源狀態", "系統狀態", "系統狀態 文字", "瓶頸詳情 AAOI", "AAOI 詳情", "每日TOP20榜單", "Top20 文字", "Top20 公司 AAOI", "SIVE.ST 期權", "期權試算說明", "潛力榜", "訂單實現榜"]);
    for (const state of [{ label: "sealed", macroBody: freshMacro, optionsAt: GENERATED }, { label: "absent", macroBody: null, optionsAt: null }])
      for (const cmd of commands) { const res = await runAuthorizedLineEvent(RUN, cmd, state); expect(res.sent.length, `${state.label}:${cmd}`).toBeGreaterThan(0); expect(res.texts, `${state.label}:${cmd} hit refusal`).not.toBe(res.w.sec.V342_NO_FREE_FORM_REPLY); expect(res.flat, `${state.label}:${cmd} hit refusal`).not.toContain("LINE 自由問答已停用"); }
    expect((await runAuthorizedLineEvent(RUN, "請問明年股價會漲多少？", { macroBody: freshMacro, optionsAt: GENERATED })).texts).toBe(w.sec.V342_NO_FREE_FORM_REPLY);
  });
  it("V342_HELP_TEXT comes from V342_RICH_MENU_ACTIONS and names every action", async () => { const w = await loadV342World(); for (const action of w.menu.V342_RICH_MENU_ACTIONS) expect(w.menu.V342_HELP_TEXT).toContain(action.text); });
});
describe("V3.4.4 /health product_version and dynamic sweden flag", () => {
  it("reports 4.0.0 and reflects sealed options instead of hardcoded PAUSED", async () => {
    const w = await loadV342World(); for (const [opts, sweden] of [[{ optionsAt: GENERATED }, "OPTIONS_SEALED_QUOTES_PAUSED"], [{ optionsAt: GENERATED, optionsMap: { SYNTHUS00: optFixture.both.options.SYNTHUS00 } }, "OPTIONS_SEALED_NO_SWEDEN_ROWS"], [{ optionsAt: null }, "PAUSED"]] as const) { const h = await (await w.prod.fetch(new Request("https://unit.test.invalid/health"), await envWith(opts as any), {} as ExecutionContext)).json() as any; expect([h.product_version, h.sweden]).toEqual(["4.0.0", sweden]); }
  });
});
