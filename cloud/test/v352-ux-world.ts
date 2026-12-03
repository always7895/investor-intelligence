// v3.5.2 UX phase A: a Top20 world for the redesigned cards. Tickers and SEC revenue are the real k013 fixture; EVERYTHING else is synthetic and marked:
// quotes, 1-day change, estimates, 成長潛力, the rule-set OOS figure, metrics, the Chinese names (name_zh = [name, "MOCK"]) and every news event (text starts with "MOCK｜").
// Phase B data work: the news classifier (利多 / 利空 / 中性), the 1-day change and a batch loader for the 20 company cards.
import { pinPublicSnapshot } from "../src/v213/public-snapshot";
import { loadSealedCompanyViewModelFor, type V345CompanyCardViewModel, type V345Top20ViewModel } from "../src/v213/v345-view-models";
import type { UxContext, UxEvent } from "../src/v213/v352-ux";
import { NOW, world351 } from "./v352-world";

export const MOCK = "MOCK";
const PATH = "1633978/000119312526442758/d163169dex991.htm";
const DAY = "2026-11-27";
// ticker: [Chinese name, price, 6M %, 1Y %, 1D %, 2Y annualised % | reason]; undefined = missing
type Syn = [string, number | null, number | undefined, number | undefined, number | undefined, number | string];
const SYN: Record<string, Syn> = {
  MU: ["美光", 172.35, 38.2, 142.6, 2.3, 61.4], SNDK: ["晟碟", 58.12, 55.0, 210.3, -1.4, 88.2], ALAB: ["阿斯特拉實驗室", 127.4, -12.5, 96.8, 0, 52.9],
  CRDO: ["Credo", 48.9, 21.3, 75.4, 3.8, 52.0], SEI: ["Solaris 能源基建", 31.2, 9.8, -6.1, -2.2, "PRICE_HISTORY_UNDER_2Y"], AAOI: ["應用光電", 36.5, 64.0, 180.2, 5.1, 70.1],
  NVDA: ["輝達", 188.7, 14.2, 38.9, -0.6, 49.0], WDC: ["威騰電子", 71.0, 33.0, 120.5, 1.1, 41.3], STX: ["希捷", 124.3, undefined, 88.0, 0.9, 38.8],
  FN: ["法布里奈特", 295.6, 18.4, 52.7, -3.0, 36.2], MRVL: ["邁威爾", 84.2, -8.8, 12.0, 0.7, 18.5], AMD: ["超微", 171.3, 4.1, -4.5, -1.9, 22.0],
  BE: ["博隆能源", 40.1, 120.5, 340.0, 6.4, 150.2], MTSI: ["邁特", null, undefined, undefined, undefined, "NO_QUOTE"], COHR: ["高意", 92.7, 29.9, 66.0, -0.8, 30.7],
  AVGO: ["博通", 342.5, 17.7, 48.2, 1.5, 44.4], NVT: ["nVent", 99.4, 6.2, 20.1, 0, 19.2], IREN: ["IREN", 11.9, -25.1, 45.0, -4.7, "PRICE_HISTORY_UNDER_2Y"],
  VRT: ["維諦", 156.8, 26.4, 91.3, 2.0, 58.7], PWR: ["廣達服務", 402.2, 10.5, 31.6, -0.3, 28.4],
};
const REASON_ROWS = new Set(["SEI", "BE", "IREN"]);
const news = (date: string, tag: UxEvent["tag"], text: string): UxEvent => ({ date, tag, text: `${MOCK}｜${text}`, src: `${MOCK} 新聞分類器` });
const NEWS: Record<string, UxEvent[]> = {
  MU: [news("2026-11-24", "利多", "HBM 供不應求，法說上修下季毛利率指引"), news("2026-11-20", "利空", "分析師下修 DRAM 現貨價預期"), news("2026-11-18", "中性", "財務長出席科技大會，重申資本支出計畫"),
    { date: "2026-11-26", tag: "Serenity", text: `${MOCK}｜Serenity 公開文章再度提及記憶體缺貨`, src: `${MOCK} Serenity 公開檔` }],
  SNDK: [news("2026-11-25", "利多", "企業級 SSD 訂單增加，客戶預付款上升")], ALAB: [news("2026-11-22", "利空", "主要客戶延後新平台導入，營收認列遞延")],
  CRDO: [news("2026-11-23", "利多", "AEC 線纜新增雲端客戶")], AAOI: [news("2026-11-21", "利空", "公告增資，稀釋疑慮升高")], WDC: [news("2026-11-19", "中性", "董事會宣布股息不變")],
  AMD: [news("2026-11-26", "利多", "新一代加速器取得雲端客戶採用")], BE: [news("2026-11-24", "利多", "資料中心燃料電池訂單擴大")], IREN: [news("2026-11-25", "利空", "比特幣礦機折舊提列，毛利下滑")],
  VRT: [news("2026-11-20", "利多", "液冷方案取得大型 AI 資料中心訂單")], PWR: [news("2026-11-17", "中性", "宣布小型併購，金額未揭露")],
};
const DC: Record<string, any> = {
  MU: { ly: ["memory", "記憶體"], on: [["2026-11-02", "Micron announced a multi-year supply agreement for HBM4 with a hyperscale customer.", 2.4e9, null, PATH]],
    atm: { p: ["2026-10-15", PATH, 1, 1.5e9], ab: ["ATM_OVERHANG", 7.5] }, f13: ["2026-09-30", "ADD", 0.12, 3.1e8], ca: ["CASH", "PENDING", "2026-12-31", "Acme", PATH],
    op: { w: ["ok", "2026-12-04", 5, 0.5, 0.2, "QUOTED_IV"], m: ["no", "NO_CHAIN"] } },
  AAOI: { atm: { p: ["2026-11-10", PATH, 1, 3e8], q: ["2026-11-06", "The Company sold shares under its at-the-market program.", 1.2e8, "text", PATH] } },
  BE: { atm: { sh: ["S-3", "2026-10-28", PATH, 5e8] }, ma: [["425", "2026-11-12", PATH]] },
  CRDO: { ev: [["2026-11-14", "法說會公告", PATH, 1]] },
};
const ladders = (t: string, i: number, base: number | null): any => ({
  schema: "estimate-ladders-v1", as_of: DAY,
  rev: { lv: 3, label: "趨勢法", ccy: "USD", m12: 1.2e9 * (20 - i) / 4, m6: 5.6e8 * (20 - i) / 4, g12: 12 + i * 3, as_of: DAY, band: { pct: 14, n: 8, scope: "own", h: "12M" } },
  ord: i % 5 === 4 ? { lv: null, reason: "NO_ORDER_BASIS" }
    : { lv: i % 2 ? 4 : 2, label: i % 2 ? "預收款/合約負債(不是訂單)" : "公司指引", ccy: "USD", m12: 5e8 * (20 - i) / 4, m6: 2.4e8 * (20 - i) / 4, as_of: DAY, band: { pct: 22, n: 6, scope: "pool", h: "12M" } },
  px: base === null ? { v: null, reason: "NO_PS_HISTORY" } : { v: "QUOTED", label: "P/S 中位", as_of: DAY, h6: [base / 3 - 10, base / 3, base / 3 + 12], h12: [Math.round(base - 28), base, Math.round(base + 34)], band: { pct: 30, n: 10, scope: "pool", h: "12M" } },
  cov: { rev: [40, 61], ord: [22, 61], px: [36, 61] },
});

export async function uxWorld(): Promise<{ top20: V345Top20ViewModel; ux: UxContext; env: any; shardOf: (t: string) => Promise<{ shard: any; card: V345CompanyCardViewModel }> }> {
  const { env, top20 } = await world351();
  const view = (await pinPublicSnapshot(env)) as any;
  const cards: Record<string, V345CompanyCardViewModel> = {}, d1: Record<string, number> = {};
  for (const [i, row] of top20.rows.entries()) {
    const syn = SYN[row.ticker]!;
    const [zh, price, r6, r1, dd, r2] = syn;
    const reasonRow = REASON_ROWS.has(row.ticker);
    const base = i % 6 === 5 ? null : i % 3 ? 18 + i : -4.5;
    const mxRow: any = reasonRow ? { roic: "NO_US_GAAP_FACTS", dr: "NO_US_GAAP_FACTS", fm: "NO_US_GAAP_FACTS", pc: "NO_US_GAAP_FACTS", r2 }
      : { roic: 12.4 + i * 3.1, dr: 18 + (i * 7) % 40, fm: i % 3 === 0 ? -12.5 : 20 + i, pc: i % 3 === 1 ? "NO_PREPAYMENTS" : 3.5 + i * 0.6, r2 };
    const q = price === null ? undefined : { p: price, c: "USD", d: DAY, mc: price * 1e9, ...(r6 === undefined ? {} : { r6 }), ...(r1 === undefined ? {} : { r1 }) };
    Object.assign(row, { name_zh: [zh, MOCK], mx: mxRow, est: { rev: [3, "USD", 1.2e9 * (20 - i) / 4], ord: i % 5 === 4 ? null : [i % 2 ? 4 : 2, "USD", 5e8 * (20 - i) / 4], px: base === null ? null : ["QUOTED", base] }, ...(q ? { q } : {}) });
    delete (row as any).bd;
    if (dd !== undefined) d1[row.ticker] = dd;
    const card = (await loadSealedCompanyViewModelFor(view, row.ticker, NOW))!.card;
    const cellOf = (v: unknown) => typeof v === "number" ? [v, "2026-09-03", "2026-10-09"] : v;
    Object.assign(card, { name_zh: [zh, MOCK], exchange: "NASDAQ", mx: Object.fromEntries(Object.entries(mxRow).map(([k, v]) => [k, k === "r2" ? (typeof v === "number" ? [v, DAY, DAY] : v) : cellOf(v)])),
      estimate_ladders: ladders(row.ticker, i, base), ...(q ? { q } : {}), ...(DC[row.ticker] ? { dc: DC[row.ticker] } : {}) });
    if (!reasonRow) Object.assign((card as any).mx, { roe: [61.4, "2026-09-03", "2026-10-09"], nde: "EBITDA_NONPOSITIVE", fcf: [5.9e10, "2026-09-03", "2026-10-09"], rc: [130.3, "2026-09-03", "2026-10-09"] });
    if (!reasonRow && row.ticker !== "MTSI") (card as any).mx.gm = [72 - i * 2.1, "2026-09-03", "2026-10-09"];   // preview data: a sealed 毛利率 cell
    cards[row.ticker] = card;
  }
  const potential = Object.fromEntries(top20.rows.map((r, i) => [r.ticker, { level: i < 6 ? "高" : i < 14 ? "中" : "低", trend: (["加速", "持平", "減速"] as const)[i % 3] }])) as UxContext["potential"];
  return { top20, env, ux: { cards, news: NEWS, d1, potential, oos: { pct: 18.4, n: 64 } }, shardOf: async t => (await loadSealedCompanyViewModelFor(view, t, NOW))! };
}
