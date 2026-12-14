# Current status / 目前雙語狀態索引

## 繁體中文索引（v12.0.0）

- **最新單一壓縮包下載**（已發行版以 Latest Release 為準）：請前往 [GitHub Latest Release](https://github.com/always7895/investor-intelligence/releases/latest) 下載 `investor-intelligence-<version>.zip`、`.manifest.json` 與 `SHA256SUMS`。
- **正式線現況帳本**：請參閱 [state/STATUS.md](../state/STATUS.md)。
- **安裝、上線與回滾程序**：請參閱 [RUNBOOK.md](../RUNBOOK.md)（含繁體中文快速摘要與 Windows PowerShell 5.1 安裝／驗收步驟）。
- **v12.0.0 源碼候選**：零寫死全自動輪替（任一時段補齊觀察池、`NO_CHANGE` 納入 `gt20`/`rdr`、`<5Q` 修補 30 天冷卻解鎖 FPI 收集、收盤後日線自動重抓、`13..15` 碼全球代碼、動態共識池與過期來源隔離）、全球無死角 Serenity 定理 `Theorem 41-45`（單調支配排序、缺成本毛利上界回本、52/53 週曆法正規化、高貶值匯率實質成長平減、`compact_facts` 重編與維度衝突無損等價）、297 種全球交易所業種繁中在地化、非美封存深度小卡與中英雙語完整顯示；`rotation.model_version` 升為 `12.0.0`（單次 `POOL_CUTOVER`），0 個新 KV 鍵。
- **v11.0.0 源碼候選**：美股外國發行人（`20-F`/`40-F`）季報疊加與跨來源核對、美股與非美拆股／無償配股免疫（`Theorem 36`）及拆股日線重定基、繼續營業與 ASC 321 未實現權益評價利益隔離（`Theorem 37`）、季度精確值只補不蓋（`Theorem 38`）、台股雙月營收季內確認、半年報 `trailing*` 橋接（`Theorem 39`）、LSE 官方 `Instrument list.xlsx` 1,596 檔股權與北歐五國產業接入、毛利回收年限估值不對稱乘數（`Theorem 40`）與自有 FCF 回購回饋；`rotation.model_version` 改為 `11.0.0` 單次重建（`POOL_CUTOVER`），0 個新 KV 鍵。
- **v10.0.0 源碼候選**：全球 Serenity 對等（非美 FY／H2 原子化殘差補季、同季配對、NT 期間防護、子幣別匯率、收集器防飢餓、資本支出膨脹與 FCF 浮存金防護、出場碼 `QUARTER_FEED_GAP`）；`rotation.model_version` 改為 `10.0.0` 單次重建（`POOL_CUTOVER`），0 個新 KV 鍵。
- **v9.0.0 源碼候選**：全球小型股 Discovery Radar（LINE `小型潛力`／`radar`，統一 Serenity v5 與完整鑑識閘鏈，無產業黑名單），美股 TTM `F1`／`F1b` PIT 缺季推導；`rdr` 併入既有 `vm:top20`，0 個新 KV 鍵，`rotation.model_version` 維持 `8.0.0`。
- **v8.0.0 源碼候選**：併購證據才折有機成長、高成長硬體存貨放寬、DEFAULT 先驗與主軸上限、美股預收款 YoY（1% 重大性門檻）、NT 遲報補正、單次 `model_version` 重建、LINE 卡片季度／年度 YoY 對齊；0 個新 KV 鍵。
- **v7.0.1 / v7.0.0**：正式線接線修正、單一市場登錄檔 `config/markets-v1.json`、非美基本面分片收集（上限 45,000）、Serenity 證據層、統一閘門尾段、Wikidata 9 交易所、美債殖利率曲線與台股注意／處置標記（細節見 CHANGELOG）。
- **安全邊界與規範政策**：請參閱 [SECURITY.md](../SECURITY.md)。
- **版本演進與更新紀錄**：請參閱 [CHANGELOG.md](../CHANGELOG.md)（含 `v12.0.0`、`v11.0.0`、`v10.0.0`、`v9.0.0`、`v8.0.0`、`v7.0.1`、`v7.0.0` 與歷代版本中英雙語說明）。
- **數學不變量形式化證明與反例**：請參閱 [V400-FORMAL-INVARIANTS-PROOF.md](../reports/V400-FORMAL-INVARIANTS-PROOF.md)（SymPy 定理 `Theorem 1-45` 與 `CE-1..149` 屬性測試）。

## English Status Index (v12.0.0)

- **Latest Single-Archive Download** (Latest Release is authoritative): Download `investor-intelligence-<version>.zip`, `.manifest.json`, and `SHA256SUMS` from [GitHub Latest Release](https://github.com/always7895/investor-intelligence/releases/latest).
- **Live Receipt**: See [state/STATUS.md](../state/STATUS.md).
- **Operations & Rollback**: See [RUNBOOK.md](../RUNBOOK.md) (bilingual quick summary plus full PowerShell 5.1 install, verification, and rollback procedures).
- **v12.0.0 source candidate**: zero-hardcode autonomous rotation (any-slot pool catch-up, `gt20`/`rdr`-aware `NO_CHANGE`, 30-day `<5Q` repair cooldown unblocking NYSE/Nasdaq FPI seeding, post-close bar re-fetch, `13..15`-char global tickers, dynamic consensus universe & per-provider expiry isolation), universal Serenity `Theorems 41-45` (descending dominance lift, upper-bound GP payback under `cogs_gap`, 52/53-week day-count normalization, FX-devaluation real-growth deflator, PIT-exact `compact_facts` restatement equivalence), 297 localized global exchange sectors, sealed offline non-US deep cards, and full bilingual ZH/EN UX; `rotation.model_version` `12.0.0` (`POOL_CUTOVER`), zero new KV keys.
- **v11.0.0 source candidate**: US FPI (`20-F`/`40-F`) quarterly overlay with cross-source validation, US/non-US split & bonus-issue immunity (`Theorem 36`) plus split bar re-basing, continuing-ops & ASC 321 unrealized-gain Sloan isolation (`Theorem 37`), fill-only residual bridge (`Theorem 38`), TW 2-month QTD confirmation, semi-annual `trailing*` TTM bridge (`Theorem 39`), official LSE `Instrument list.xlsx` (1,596 equities) & Nordic sectors, and gross-profit payback asymmetry (`Theorem 40`) with owner-FCF buyback credit; `rotation.model_version` `11.0.0` re-baselines once (`POOL_CUTOVER`), zero new KV keys.
- **v10.0.0 source candidate**: global Serenity parity (non-US atomic FY/H2 residual fill, paired-quarter fallback, NT period guard, sub-unit FX, anti-starvation collectors, capex-bloat and FCF-float guards, `QUARTER_FEED_GAP` exit); `rotation.model_version` `10.0.0` re-baselines once (`POOL_CUTOVER`), zero new KV keys.
- **v9.0.0 source candidate**: global small-cap Discovery Radar (LINE `小型潛力`/`radar`, unified Serenity v5 and the full forensic gate chain, no industry blacklist) and PIT-safe US TTM gap derivation (`F1`/`F1b`); compact `rdr` inside the existing `vm:top20`, zero new KV keys, `rotation.model_version` stays `8.0.0`.
- **v8.0.0 source candidate**: M&A-gated organic haircut, high-growth hardware inventory relief, DEFAULT prior and thesis cap, US prepayment YoY (1% materiality floor), NT late-filing cure, one-shot `model_version` re-baseline, LINE card quarterly/annual YoY alignment; zero new KV keys.
- **v7.0.1 / v7.0.0**: production wiring fixes, one market registry `config/markets-v1.json`, market-sharded non-US fundamentals (cap 45,000), Serenity evidence layer, shared gate tail, Wikidata 9-exchange listings, US Treasury curve, and TWSE/TPEx attention/disposition tags (see CHANGELOG).
- **Security Policy**: See [SECURITY.md](../SECURITY.md).
- **Release Notes**: See [CHANGELOG.md](../CHANGELOG.md) (bilingual zh-TW/EN `v12.0.0`, `v11.0.0`, `v10.0.0`, `v9.0.0`, `v8.0.0`, `v7.0.1`, `v7.0.0` notes and full version history).
- **Formal Invariants & Property Tests**: See [V400-FORMAL-INVARIANTS-PROOF.md](../reports/V400-FORMAL-INVARIANTS-PROOF.md) (SymPy `Theorem 1-45` and `CE-1..149`).
