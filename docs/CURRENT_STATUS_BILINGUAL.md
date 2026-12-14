# Current status / 目前雙語狀態索引

## 繁體中文索引（v10.0.0）

- **最新單一壓縮包下載**（v10.0.0 源碼候選尚未發行，下列為本文件撰寫時的最新已發行版，以 Latest Release 為準）：請前往 [GitHub Latest Release](https://github.com/always7895/investor-intelligence/releases/latest) 下載 `investor-intelligence-6.1.2.zip`、`investor-intelligence-6.1.2.manifest.json` 與 `SHA256SUMS`。
- **正式線現況帳本**：請參閱 [state/STATUS.md](../state/STATUS.md)（記載正式線現行部署版本 `v6.1.0` Worker `b3d6e3e5`、`Verify 40/40 PASS`、r3 L3 `13/13` 與基準 `00931710` L1 `43/43` 沙盒實測、`/health` `6.1.0`、`sweden: "OPTIONS_SEALED_READY"` 與 `GLOBAL_DYNAMIC_SERENITY_UNIVERSE` 實機證據，以及經 `livecheck` 回讀確認之線上 KV `20261207T195748Z-b8303140ee97`）。
- **安裝、上線與回滾程序**：請參閱 [RUNBOOK.md](../RUNBOOK.md)（含繁體中文快速摘要與 Windows PowerShell 5.1 安裝／驗收步驟）。
- **v10.0.0 源碼候選**：全球 Serenity 對等（非美 FY／H2 原子化殘差補季、同季配對、NT 期間防護、子幣別匯率、收集器防飢餓、資本支出膨脹與 FCF 浮存金防護、出場碼 `QUARTER_FEED_GAP`）；`rotation.model_version` 改為 `10.0.0` 單次重建（`POOL_CUTOVER`），0 個新 KV 鍵。
- **v9.0.0 源碼候選**：全球小型股 Discovery Radar（LINE `小型潛力`／`radar`，統一 Serenity v5 與完整鑑識閘鏈，無產業黑名單），美股 TTM `F1`／`F1b` PIT 缺季推導；`rdr` 併入既有 `vm:top20`，0 個新 KV 鍵，`rotation.model_version` 維持 `8.0.0`。
- **v8.0.0 源碼候選**：併購證據才折有機成長、高成長硬體存貨放寬、DEFAULT 先驗與主軸上限、美股預收款 YoY（1% 重大性門檻）、NT 遲報補正、單次 `model_version` 重建、LINE 卡片季度／年度 YoY 對齊；0 個新 KV 鍵。
- **v7.0.1 源碼候選**：正式線接線修正（SEC 深度報告訂單與毛利率、CIK 推定 US_SEC、台股注意／處置收集器與風險標記、台股缺 COGS 旗標、美債 `ty`），0 個新 KV 鍵。
- **v7.0.0 源碼候選**：單一市場登錄檔 `config/markets-v1.json`、非美基本面分片收集（上限 45,000）、Serenity 證據層、統一閘門尾段、Wikidata 9 交易所、美債殖利率曲線（僅總經）與台股注意／處置標記。實機唯讀 `asof=2026-12-11`：熱快取中位數 2.25 s、未快取 28.19 s（12.5x）、冷建 39.94 s，三種模式逐位元一致（細節見 CHANGELOG）。
- **安全邊界與規範政策**：請參閱 [SECURITY.md](../SECURITY.md)。
- **版本演進與更新紀錄**：請參閱 [CHANGELOG.md](../CHANGELOG.md)（含 `v10.0.0`、`v9.0.0`、`v8.0.0`、`v7.0.1`、`v7.0.0`、`v6.4.0`、`v6.3.0`、`v6.2.0`、`v6.1.0`、`v6.0.1`、`v6.0.0`、`v5.4.1`、`v5.4.0`、`v5.2.0`、`v5.1.0` 與 `v5.0` 中英雙語說明）。
- **數學不變量形式化證明與反例**：請參閱 [V400-FORMAL-INVARIANTS-PROOF.md](../reports/V400-FORMAL-INVARIANTS-PROOF.md)（SymPy 定理 `Theorem 1-35` 與 `CE-1..149` 屬性測試）。

## English Status Index (v10.0.0)

- **Latest Single-Archive Download** (v10.0.0 is an unreleased source candidate; the files below were the latest release when written, Latest Release is authoritative): Download `investor-intelligence-6.1.2.zip`, `investor-intelligence-6.1.2.manifest.json`, and `SHA256SUMS` from [GitHub Latest Release](https://github.com/always7895/investor-intelligence/releases/latest).
- **Live Receipt**: See [state/STATUS.md](../state/STATUS.md) (live `v6.1.0` Worker `b3d6e3e5`, `Verify 40/40 PASS`, r3 L3 `13/13` and baseline `00931710` L1 `43/43` sandbox results, `/health` `6.1.0`, `sweden: "OPTIONS_SEALED_READY"`, `GLOBAL_DYNAMIC_SERENITY_UNIVERSE`, and `livecheck`-verified active KV `20261207T195748Z-b8303140ee97`).
- **Operations & Rollback**: See [RUNBOOK.md](../RUNBOOK.md) (bilingual quick summary plus full PowerShell 5.1 install, verification, and rollback procedures).
- **v10.0.0 source candidate**: global Serenity parity (non-US atomic FY/H2 residual fill, paired-quarter fallback, NT period guard, sub-unit FX, anti-starvation collectors, capex-bloat and FCF-float guards, `QUARTER_FEED_GAP` exit); `rotation.model_version` `10.0.0` re-baselines once (`POOL_CUTOVER`), zero new KV keys.
- **v9.0.0 source candidate**: global small-cap Discovery Radar (LINE `小型潛力`/`radar`, unified Serenity v5 and the full forensic gate chain, no industry blacklist) and PIT-safe US TTM gap derivation (`F1`/`F1b`); compact `rdr` inside the existing `vm:top20`, zero new KV keys, `rotation.model_version` stays `8.0.0`.
- **v8.0.0 source candidate**: M&A-gated organic haircut, high-growth hardware inventory relief, DEFAULT prior and thesis cap, US prepayment YoY (1% materiality floor), NT late-filing cure, one-shot `model_version` re-baseline, LINE card quarterly/annual YoY alignment; zero new KV keys.
- **v7.0.1 source candidate**: production wiring fixes (SEC deep-report orders and gross margin, CIK-inferred US_SEC, TW attention/disposition collector and risk tags, TW COGS-missing flag, Treasury `ty`), zero new KV keys.
- **v7.0.0 source candidate**: one market registry `config/markets-v1.json`, market-sharded non-US fundamentals (cap 45,000), the Serenity evidence layer, one shared gate tail, Wikidata 9-exchange listings, a US Treasury curve (macro only) and TWSE/TPEx attention/disposition tags. Read-only live `asof=2026-12-11`: warm median 2.25 s vs 28.19 s uncached (12.5x), cold 39.94 s, bit-exact across all three (see CHANGELOG).
- **Security Policy**: See [SECURITY.md](../SECURITY.md).
- **Release Notes**: See [CHANGELOG.md](../CHANGELOG.md) (bilingual zh-TW/EN `v10.0.0`, `v9.0.0`, `v8.0.0`, `v7.0.1`, `v7.0.0`, `v6.4.0` and `v6.3.0` notes and full version history).
- **Formal Invariants & Property Tests**: See [V400-FORMAL-INVARIANTS-PROOF.md](../reports/V400-FORMAL-INVARIANTS-PROOF.md) (SymPy `Theorem 1-35` and `CE-1..149`).
