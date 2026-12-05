import adrMap from "../../../config/option-adr-map-v1.json";
import taifex from "../../../config/taifex-stock-option-underlyings-v1.json";
import type { GlobalIdentityRecord } from "./global-identity";
export interface AdrRoute { listing: string; adr: string; ratio: number; name_zh: string }
const LISTINGS = adrMap.listings as Record<string, { adr: string; ratio: number; name_zh: string; aliases: string[] }>, COVERED = adrMap.covered_markets as Record<string, string>, MARKET_NAMES = adrMap.market_names as Record<string, string>, REVIEWED_MARKETS = new Set(["JAPAN", "KOREA", "UK", "EUROPE", "HK"]);
export function adrRoute(text: string): AdrRoute | null { const wanted = text.trim().toUpperCase(); for (const [listing, row] of Object.entries(LISTINGS)) if (listing === wanted || row.aliases.some(a => a.toUpperCase() === wanted)) return { listing, adr: row.adr, ratio: row.ratio, name_zh: row.name_zh }; return null; }
export const marketHasOptions = (market: string) => Object.hasOwn(COVERED, market), GLOBAL_SOURCE_STATUS_COMMAND = "全球期權來源與缺口", isGlobalSourceStatusCommand = (command: string) => /^(?:全球期權來源與缺口|全球期權來源|期權來源與缺口)(?:\s*文字)?$/.test(command.trim());
export const adrNote = (route: AdrRoute) => `${route.name_zh}（${route.listing}）以其美國 ADR ${route.adr}（1 ADR＝${route.ratio} 股普通股）的掛牌期權顯示；${/\.TWO?$/i.test(route.listing) ? "台股" : "當地掛牌"}個股期權沒有本服務可用的公開報價來源。賣出買權被履約時交付的是 ADR，不是${/\.TWO?$/i.test(route.listing) ? "台股" : "當地普通股"}。`;
export const nordicReadFailureReason = (key: string, sealedReason: string | undefined): string | null => !/\.ST$/i.test(key) || !sealedReason || !/期權鏈讀取或解析失敗/.test(sealedReason) ? null : `${key} 瑞典市場：營運者接受（未授權）的延遲來源；本輪未取得可驗證的期權鏈，不顯示推估值。各市場來源與缺口：輸入「${GLOBAL_SOURCE_STATUS_COMMAND}」（僅來源說明，不代表已涵蓋）。`;
export function uncoveredReason(record: Pick<GlobalIdentityRecord, "symbol" | "market" | "venue">): string {
  const pointer = `各市場來源與缺口：輸入「${GLOBAL_SOURCE_STATUS_COMMAND}」（僅來源說明，不代表已涵蓋）。`;
  if (record.market === "TAIWAN") { const code = record.symbol.toUpperCase().replace(/\.(?:TW|TWO)$/, ""); if (/^\d{4}$/.test(code)) return `截至 ${taifex.effective_date}，${record.symbol}：${Object.hasOwn(taifex.single_stock_options, code) ? "期交所列有此股個股選擇權，但本服務尚未提供期交所報價；免費資料僅每日收盤。" : "期交所未列有此股個股選擇權。"}${pointer}`; }
  const reason = REVIEWED_MARKETS.has(record.market) ? "本服務尚無可免費自動公開散布的授權個股期權報價來源（該股也可能沒有掛牌期權）。" : "本服務尚未採用此市場的個股期權報價來源（該股也可能沒有掛牌期權）。";
  return `${record.symbol} 在${MARKET_NAMES[record.market] ?? record.market}（${record.venue}）掛牌；${record.venue}無免費延遲個股期權報價來源。本服務的公開掛牌期權報價只涵蓋${Object.values(COVERED).join("與")}，${reason}${pointer}`;
}
