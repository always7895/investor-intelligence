export type FieldLocale = "zh-TW" | "en" | "bilingual";
export interface BilingualFieldLabel { zh_TW: string; en: string }
const RAW_LABELS: Readonly<Record<string, readonly [string, string]>> = {
  schema_version: ["結構版本", "Schema version"], product_version: ["產品版本", "Product version"], generated_at: ["產生時間", "Generated at"],
  display_columns: ["顯示欄位", "Display columns"], long_term_definition: ["長期報酬定義", "Long-term return definition"], short_term_definition: ["短期報酬定義", "Short-term return definition"],
  records: ["資料列", "Records"], provider_scope: ["資料提供範圍", "Provider scope"], owner_watchlist_inherited: ["是否繼承擁有者觀察清單", "Owner watchlist inherited"],
  rank: ["排名", "Rank"], ticker: ["股票", "Ticker"], name: ["公司名稱", "Company name"],
  long_term_return_pct: ["長期投資報酬率（近2年年化）", "Long-term return (2Y annualized)"], short_term_return_pct: ["短期投資報酬率（近6個月）", "Short-term return (6M)"],
  industry: ["行業別", "Industry"], profit_summary: ["獲利簡述", "Profit summary"], current_orders: ["公司現在訂單", "Current orders"], future_orders_estimate: ["未來訂單預估", "Future order outlook"],
  long_term_window: ["長期報酬視窗", "Long-term return window"], short_term_window: ["短期報酬視窗", "Short-term return window"],
  market_source: ["市場資料來源", "Market data source"], profit_source: ["獲利資料來源", "Profit data source"],
  orders_as_of: ["訂單資料截至日", "Orders as of"], orders_confidence: ["訂單證據信心", "Order evidence confidence"],
  current_order_source_urls: ["現在訂單來源網址", "Current-order source URLs"], future_order_source_urls: ["未來訂單來源網址", "Future-order source URLs"],
  numeric_total_order_estimate_prohibited: ["禁止推估訂單總額", "Numeric total-order estimate prohibited"], retrieved_at: ["擷取時間", "Retrieved at"],
  serenity_score: ["系統量化分（舊欄位 serenity_score）", "System operationalization score (legacy serenity_score key)"],
  serenity_raw_score: ["系統量化原始分（舊欄位 serenity_raw_score）", "System operationalization raw score (legacy serenity_raw_score key)"],
  risk_penalty: ["風險扣分", "Risk penalty"], data_quality: ["資料品質", "Data quality"], rating: ["評級", "Rating"], category: ["分類", "Category"],
  serenity_factors: ["系統量化因子（舊欄位 serenity_factors）", "System operationalization factors (legacy serenity_factors key)"],
  risk_flags: ["風險旗標", "Risk flags"], aschenbrenner_overlay: ["Aschenbrenner 獨立覆蓋層", "Aschenbrenner independent overlay"],
  evidence: ["證據", "Evidence"], evidence_count: ["證據數", "Evidence count"], source_count: ["來源數", "Source count"],
  scoring_version: ["評分版本", "Scoring version"], line_public_eligible: ["LINE 公開推送資格", "LINE public eligibility"],
  source_id: ["來源識別碼", "Source ID"], tier: ["來源層級", "Source tier"], claim_type: ["主張類型", "Claim type"],
  title: ["標題", "Title"], url: ["網址", "URL"], as_of: ["截至時間", "As of"],
  demand_wave: ["需求浪潮", "Demand wave"], chokepoint: ["瓶頸", "Chokepoint"], pricing_power: ["定價能力", "Pricing power"],
  replacement_friction: ["替代摩擦", "Replacement friction"], tam_capture: ["TAM 捕捉能力", "TAM capture"],
  valuation_expectations: ["估值預期", "Valuation expectations"], evidence_quality: ["證據品質", "Evidence quality"],
  domain: ["領域", "Domain"], fit_score: ["適配分數", "Fit score"],
  included_in_serenity_score: ["是否納入舊 serenity_score 欄位", "Included in legacy serenity_score field"], attribution: ["歸因", "Attribution"],
};
export const INVESTOR_INTELLIGENCE_FIELD_LABELS: Readonly<Record<string, BilingualFieldLabel>> = Object.freeze(
  Object.fromEntries(Object.entries(RAW_LABELS).map(([k, [zh_TW, en]]) => [k, { zh_TW, en }])),
);
export const fieldLabel = (key: string, locale: FieldLocale = "bilingual"): string => { const l = INVESTOR_INTELLIGENCE_FIELD_LABELS[key]; return !l ? key : locale === "zh-TW" ? l.zh_TW : locale === "en" ? l.en : `${l.zh_TW} / ${l.en}`; };
