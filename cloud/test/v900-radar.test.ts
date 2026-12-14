import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"; import { assertLineMessages, packCarousels } from "../src/line-messages"; import { parseQuery, utf8Bytes } from "../src/v213/shared-kit"; import { classifyLineRequest } from "../src/v213/v342-line"; import { v342QueryKind, v342SecLineAnswer } from "../src/v213/v342-sec-growth"; import { buildTop20UxBubbles, buildTop20UxMessages, parseV345Top20ViewModel, radarBubble, radarText } from "../src/v213/v352-ux"; import { NOW, asKv, kvOf, sealedStore, viewModels } from "./test-harness";
const KEY = "v213:vm:top20:v1", rdr = () => ({ v: 1, asof: "2026-12-11", rows: Array.from({ length: 15 }, (_, i) => [i + 1, `ABCDEFGHIJ${i}.KS`, "KR", 123.4, i % 3 ? 0.4567 : null, 80 - i / 2, "SLEJF", "Semiconductor Equipment!"]) });
const base = async () => { const raw = (await viewModels())[KEY]; return typeof raw === "string" ? JSON.parse(raw) : structuredClone(raw) as any; };
const parse = (vm: any) => parseV345Top20ViewModel(structuredClone(vm), vm.report_sha256, NOW)!;
beforeEach(() => { vi.useFakeTimers({ toFake: ["Date"] }); vi.setSystemTime(NOW); }); afterEach(() => vi.useRealTimers());
describe("v9.0.0 T4: small-cap discovery radar on LINE", () => {
  it("old VM unchanged; valid rdr appends one radar bubble last within LINE limits", async () => {
    const old = parse(await base()), withR = parse({ ...(await base()), rdr: rdr() }), b0 = buildTop20UxBubbles(old, {}), b1 = buildTop20UxBubbles(withR, {});
    expect(old.rdr).toBeUndefined(); expect(b1.slice(0, -1)).toEqual(b0); expect(b1).toHaveLength(b0.length + 1);
    const rb = b1.at(-1), t = JSON.stringify(rb); expect(rb).toEqual(radarBubble(withR.rdr!));
    for (const s of ["小型潛力雷達（2026-12-11）", "全球規模門檻下、Serenity 其餘全部關卡通過｜依 v5 指標｜僅供觀察，非投資建議", "ABCDEFGHIJ14.KS 詳情", "（韓）", "・正FCF", "+45.7%", "—"]) expect(t).toContain(s);
    const sa = { ...withR.rdr!, rows: [[1, "2222.SR", "SA", 9.9, null, 50, "", ""]] } as never; expect(radarText(sa)).toContain("2222.SR（沙）");
    for (const out of [t, radarText(withR.rdr!), JSON.stringify(radarBubble(sa)), radarText(sa)]) expect(out).not.toMatch(/分數|評分|目標價/);
    expect(utf8Bytes(rb)).toBeLessThanOrEqual(12_000);
    const msgs = buildTop20UxMessages(withR, {}); assertLineMessages(msgs as never); expect(msgs.length).toBeLessThanOrEqual(5);
    for (const m of msgs) { expect(utf8Bytes(m)).toBeLessThanOrEqual(46_000); expect((m as any).contents.contents.length).toBeLessThanOrEqual(5); }
  });
  it("malformed rdr is stripped while Top20 stays intact", async () => {
    const ok = parse(await base()), bad = [{ ...rdr(), rows: [...rdr().rows, rdr().rows[0]] }, { ...rdr(), asof: "2026-13-40" }, { ...rdr(), v: 2 }, { ...rdr(), rows: [] }];
    for (const [c, v] of [[6, "SX"], [6, "LS"], [5, Number.NaN], [3, "1"], [4, Infinity], [1, "bad_sym"], [7, "x".repeat(25)]] as const) { const r = rdr(); (r.rows[2] as any)[c] = v; bad.push(r); }
    for (const x of bad) { const vm = parse({ ...(await base()), rdr: x }); expect(vm.rdr).toBeUndefined(); expect(buildTop20UxBubbles(vm, {})).toEqual(buildTop20UxBubbles(ok, {})); }
  });
  it("radar command parsing, public_read access, flex/text answers with zero KV writes", async () => {
    for (const q of ["小型潛力", "小型股", "小型潛力股", "潛力雷達", "雷達", "radar", "小型潜力", "小型潜力股", "潜力雷达", "雷达"]) expect(v342QueryKind(parseQuery(q))).toEqual({ kind: "radar", text: false });
    expect(v342QueryKind(parseQuery("Radar 文字"))).toEqual({ kind: "radar", text: true }); expect(v342QueryKind(parseQuery("NVDA"))?.kind).toBe("bare"); expect(v342QueryKind(parseQuery("2330"))?.kind).toBe("bare");
    expect(classifyLineRequest("message", "小型潛力")).toEqual({ scope: "ALL_FRIENDS", kind: "public_read" });
    const vms = await viewModels(), run = async (top: unknown, q: string) => { const kv = kvOf(await sealedStore({ ...vms, [KEY]: top })), a = await v342SecLineAnswer({ PUBLIC_CACHE: asKv(kv), V342_GLOBAL_LIVE_ENABLED: "false" } as never, parseQuery(q)); expect(kv.writes).toBe(0); return a; };
    expect(await run(await base(), "小型潛力")).toBe("本輪封存尚無小型潛力雷達資料。");
    const flex = await run({ ...(await base()), rdr: rdr() }, "雷達"); assertLineMessages(flex as never); expect(flex).toEqual(packCarousels([radarBubble(rdr() as never)], () => "小型潛力雷達（2026-12-11）｜非投資建議"));
    const text = await run({ ...(await base()), rdr: rdr() }, "Radar 文字"); expect(text).toContain("#15 ABCDEFGHIJ14.KS（韓）YoY +45.7%｜$123.4M｜v5 73｜Semiconductor Equipment!・小型・次流動・股權壓抑・單季跳躍・正FCF");
  });
});
