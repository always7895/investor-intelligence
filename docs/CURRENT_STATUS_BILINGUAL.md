# Current status / 目前雙語狀態索引

## 繁體中文索引（v11.0.0）

- **最新單一壓縮包下載**（v11.0.0 源碼候選尚未發行，已發行版以 Latest Release 為準）：請前往 [GitHub Latest Release](https://github.com/always7895/investor-intelligence/releases/latest) 下載 `investor-intelligence-<version>.zip`、`.manifest.json` 與 `SHA256SUMS`。
- **正式線現況帳本**：請參閱 [state/STATUS.md](../state/STATUS.md)。
- **安裝、上線與回滾程序**：請參閱 [RUNBOOK.md](../RUNBOOK.md)（含繁體中文快速摘要與 Windows PowerShell 5.1 安裝／驗收步驟）。
- **v11.0.0 源碼候選**：美股外國發行人（`20-F`/`40-F`）季報疊加與跨來源核對、美股與非美拆股／無償配股免疫（`Theorem 36`）及拆股日線重定基、繼續營業與 ASC 321 未實現權益評價利益隔離（`Theorem 37`）、季度精確值只補不蓋（`Theorem 38`）、台股雙月營收季內確認、半年報 `trailing*` 橋接（`Theorem 39`）、LSE 官方 `Instrument list.xlsx` 1,596 檔股權與北歐五國產業接入、毛利回收年限估值不對稱乘數（`Theorem 40`）與自有 FCF 回購回饋；`rotation.model_version` 改為 `11.0.0` 單次重建（`POOL_CUTOVER`），0 個新 KV 鍵。
- **v10.0.0 源碼候選**：全球 Serenity 對等（非美 FY／H2 原子化殘差補季、同季配對、NT 期間防護、子幣別匯率、收集器防飢餓、資本支出膨脹與 FCF 浮存金防護、出場碼 `QUARTER_FEED_GAP`）；`rotation.model_version` 改為 `10.0.0` 單次重建（`POOL_CUTOVER`），0 個新 KV 鍵。
- **v9.0.0 源碼候選**：全球小型股 Discovery Radar（LINE `小型潛力`／`radar`，統一 Serenity v5 與完整鑑識閘鏈，無產業黑名單），美股 TTM `F1`／`F1b` PIT 缺季推導；`rdr` 併入既有 `vm:top20`，0 個新 KV 鍵，`rotation.model_version` 維持 `8.0.0`。
- **v8.0.0 源碼候選**：併購證據才折有機成長、高成長硬體存貨放寬、DEFAULT 先驗與主軸上限、美股預收款 YoY（1% 重大性門檻）、NT 遲報補正、單次 `model_version` 重建、LINE 卡片季度／年度 YoY 對齊；0 個新 KV 鍵。
- **v7.0.1 源碼候選**：正式線接線修正（SEC 深度報告訂單與毛利率、CIK 推定 US_SEC、台股注意／處置收集器與風險標記、台股缺 COGS 旗標、美債 `ty`），0 個新 KV 鍵。
- **v7.0.0 源碼候選**：單一市場登錄檔 `config/markets-v1.json`、非美基本面分片收集（上限 45,000）、Serenity 證據層、統一閘門尾段、Wikidata 9 交易所、美債殖利率曲線（僅總經）與台股注意／處置標記。實機唯讀 `asof=2026-12-11`：熱快取中位數 2.25 s、未快取 28.19 s（12.5x）、冷建 39.94 s，三種模式逐位元一致（細節見 CHANGELOG）。
- **安全邊界與規範政策**：請參閱 [SECURITY.md](../SECURITY.md)。
- **版本演進與更新紀錄**：請參閱 [CHANGELOG.md](../CHANGELOG.md)（含 `v11.0.0`、`v10.0.0`、`v9.0.0`、`v8.0.0`、`v7.0.1`、`v7.0.0` 與歷代版本中英雙語說明）。
- **數學不變量形式化證明與反例**：請參閱 [V400-FORMAL-INVARIANTS-PROOF.md](../reports/V400-FORMAL-INVARIANTS-PROOF.md)（SymPy 定理 `Theorem 1-40` 與 `CE-1..149` 屬性測試）。

## English Status Index (v11.0.0)

- **Latest Single-Archive Download** (v11.0.0 is a source candidate; Latest Release is authoritative): Download `investor-intelligence-<version>.zip`, `.manifest.json`, and `SHA256SUMS` from [GitHub Latest Release](https://github.com/always7895/investor-intelligence/releases/latest).
- **Live Receipt**: See [state/STATUS.md](../state/STATUS.md).
- **Operations & Rollback**: See [RUNBOOK.md](../RUNBOOK.md) (bilingual quick summary plus full PowerShell 5.1 install, verification, and rollback procedures).
- **v11.0.0 source candidate**: US FPI (`20-F`/`40-F`) quarterly overlay with cross-source validation, US/non-US split & bonus-issue immunity (`Theorem 36`) plus split bar re-basing, continuing-ops & ASC 321 unrealized-gain Sloan isolation (`Theorem 37`), fill-only residual bridge (`Theorem 38`), TW 2-month QTD confirmation, semi-annual `trailing*` TTM bridge (`Theorem 39`), official LSE `Instrument list.xlsx` (1,596 equities) & Nordic sectors, and gross-profit payback asymmetry (`Theorem 40`) with owner-FCF buyback credit; `rotation.model_version` `11.0.0` re-baselines once (`POOL_CUTOVER`), zero new KV keys.
- **v10.0.0 source candidate**: global Serenity parity (non-US atomic FY/H2 residual fill, paired-quarter fallback, NT period guard, sub-unit FX, anti-starvation collectors, capex-bloat and FCF-float guards, `QUARTER_FEED_GAP` exit); `rotation.model_version` `10.0.0` re-baselines once (`POOL_CUTOVER`), zero new KV keys.
- **v9.0.0 source candidate**: global small-cap Discovery Radar (LINE `小型潛力`/`radar`, unified Serenity v5 and the full forensic gate chain, no industry blacklist) and PIT-safe US TTM gap derivation (`F1`/`F1b`); compact `rdr` inside the existing `vm:top20`, zero new KV keys, `rotation.model_version` stays `8.0.0`.
- **v8.0.0 source candidate**: M&A-gated organic haircut, high-growth hardware inventory relief, DEFAULT prior and thesis cap, US prepayment YoY (1% materiality floor), NT late-filing cure, one-shot `model_version` re-baseline, LINE card quarterly/annual YoY alignment; zero new KV keys.
- **v7.0.1 source candidate**: production wiring fixes (SEC deep-report orders and gross margin, CIK-inferred US_SEC, TW attention/disposition collector and risk tags, TW COGS-missing flag, Treasury `ty`), zero new KV keys.
- **v7.0.0 source candidate**: one market registry `config/markets-v1.json`, market-sharded non-US fundamentals (cap 45,000), the Serenity evidence layer, one shared gate tail, Wikidata 9-exchange listings, a US Treasury curve (macro only) and TWSE/TPEx attention/disposition tags. Read-only live `asof=2026-12-11`: warm median 2.25 s vs 28.19 s uncached (12.5x), cold 39.94 s, bit-exact across all three (see CHANGELOG).
- **Security Policy**: See [SECURITY.md](../SECURITY.md).
- **Release Notes**: See [CHANGELOG.md](../CHANGELOG.md) (bilingual zh-TW/EN `v11.0.0`, `v10.0.0`, `v9.0.0`, `v8.0.0`, `v7.0.1`, `v7.0.0` notes and full version history).
- **Formal Invariants & Property Tests**: See [V400-FORMAL-INVARIANTS-PROOF.md](../reports/V400-FORMAL-INVARIANTS-PROOF.md) (SymPy `Theorem 1-40` and `CE-1..149`).
