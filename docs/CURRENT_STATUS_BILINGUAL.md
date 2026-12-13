# Current status / 目前雙語狀態索引

## 繁體中文索引（v6.4.0）

- **最新單一壓縮包下載**（v6.4.0 源碼候選尚未發行，下列為本文件撰寫時的最新已發行版，以 Latest Release 為準）：請前往 [GitHub Latest Release](https://github.com/always7895/investor-intelligence/releases/latest) 下載 `investor-intelligence-6.1.2.zip`、`investor-intelligence-6.1.2.manifest.json` 與 `SHA256SUMS`。
- **正式線現況帳本**：請參閱 [state/STATUS.md](../state/STATUS.md)（記載正式線現行部署版本 `v6.1.0` Worker `b3d6e3e5`、`Verify 40/40 PASS`、r3 L3 `13/13` 與基準 `00931710` L1 `43/43` 沙盒實測、`/health` `6.1.0`、`sweden: "OPTIONS_SEALED_READY"` 與 `GLOBAL_DYNAMIC_SERENITY_UNIVERSE` 實機證據，以及經 `livecheck` 回讀確認之線上 KV `20261207T195748Z-b8303140ee97`）。
- **安裝、上線與回滾程序**：請參閱 [RUNBOOK.md](../RUNBOOK.md)（含繁體中文快速摘要與 Windows PowerShell 5.1 安裝／驗收步驟）。
- **v6.4.0 引擎加速**：`Cache/pit_eval_cache.sqlite`（29.2 MB）熱快取全宇宙評估 2.52 s，對未快取 26.00 s（10.3x，逐位元一致、無前視；細節見 CHANGELOG 與 RUNBOOK）。
- **安全邊界與規範政策**：請參閱 [SECURITY.md](../SECURITY.md)。
- **版本演進與更新紀錄**：請參閱 [CHANGELOG.md](../CHANGELOG.md)（含 `v6.4.0`、`v6.3.0`、`v6.2.0`、`v6.1.0`、`v6.0.1`、`v6.0.0`、`v5.4.1`、`v5.4.0`、`v5.2.0`、`v5.1.0` 與 `v5.0` 中英雙語說明）。
- **數學不變量形式化證明與反例**：請參閱 [V400-FORMAL-INVARIANTS-PROOF.md](../reports/V400-FORMAL-INVARIANTS-PROOF.md)（SymPy 定理 `Theorem 1-35` 與 `CE-1..145` 屬性測試）。

## English Status Index (v6.4.0)

- **Latest Single-Archive Download** (v6.4.0 is an unreleased source candidate; the files below were the latest release when written, Latest Release is authoritative): Download `investor-intelligence-6.1.2.zip`, `investor-intelligence-6.1.2.manifest.json`, and `SHA256SUMS` from [GitHub Latest Release](https://github.com/always7895/investor-intelligence/releases/latest).
- **Live Receipt**: See [state/STATUS.md](../state/STATUS.md) (live `v6.1.0` Worker `b3d6e3e5`, `Verify 40/40 PASS`, r3 L3 `13/13` and baseline `00931710` L1 `43/43` sandbox results, `/health` `6.1.0`, `sweden: "OPTIONS_SEALED_READY"`, `GLOBAL_DYNAMIC_SERENITY_UNIVERSE`, and `livecheck`-verified active KV `20261207T195748Z-b8303140ee97`).
- **Operations & Rollback**: See [RUNBOOK.md](../RUNBOOK.md) (bilingual quick summary plus full PowerShell 5.1 install, verification, and rollback procedures).
- **v6.4.0 engine speed-up**: `Cache/pit_eval_cache.sqlite` (29.2 MB): warm full-universe evaluation 2.52 s vs 26.00 s uncached (10.3x, bit-exact, no lookahead; see CHANGELOG and RUNBOOK).
- **Security Policy**: See [SECURITY.md](../SECURITY.md).
- **Release Notes**: See [CHANGELOG.md](../CHANGELOG.md) (bilingual zh-TW/EN `v6.4.0`, `v6.3.0` and `v6.2.0` notes and full version history).
- **Formal Invariants & Property Tests**: See [V400-FORMAL-INVARIANTS-PROOF.md](../reports/V400-FORMAL-INVARIANTS-PROOF.md) (SymPy `Theorem 1-35` and `CE-1..145`).
