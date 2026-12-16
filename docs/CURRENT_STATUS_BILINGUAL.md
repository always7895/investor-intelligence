# Current status / 目前雙語狀態索引

## 繁體中文索引（v14.1.0）

- **最新壓縮包與正式線帳本**：請至 [GitHub Latest Release](https://github.com/always7895/investor-intelligence/releases/latest) 下載 `.zip`、`.manifest.json` 與 `SHA256SUMS`；現況見 [state/STATUS.md](../state/STATUS.md)，維運回滾程序見 [RUNBOOK.md](../RUNBOOK.md)。
- **v14.1.0 源碼候選**：修復 Python 收集器 4 處 AST 海象運算子錯誤與月選 Nasdaq 備援（`CE-V14-16..17`），並完成 Serenity 小型瓶頸股六大精準篩選（24h X 訊號同步、每股營收高複利豁免硬稀釋否決、美／全球首季轉折橋接、單次 `NT` 準時補交解除、`SIC 6199` 分流、雷達 `rdr` 與 `bnk` `bottleneck_watchlist`，`CE-V14-18..23`）；暖評估快 `159x-581x`（`207-471 ms`），全倉減半至 `<= 3,276,000 B`（`196` 檔、`CE-70 <= 2,700,000 B`、100% 明文、`789` Python + `119` Vitest 測試，`PF-1..12`、`CE-V14-01..23`、`Theorem 49-60`）。
- **安全、更新紀錄與證明**：見 [SECURITY.md](../SECURITY.md)、[CHANGELOG.md](../CHANGELOG.md) 與 [V400-FORMAL-INVARIANTS-PROOF.md](../reports/V400-FORMAL-INVARIANTS-PROOF.md)。

## English Status Index (v14.1.0)

- **Latest Release & Ledger**: Download `.zip`, `.manifest.json`, and `SHA256SUMS` from [GitHub Latest Release](https://github.com/always7895/investor-intelligence/releases/latest). Live receipt: [state/STATUS.md](../state/STATUS.md); procedures: [RUNBOOK.md](../RUNBOOK.md).
- **v14.1.0 source candidate**: fixes 4 Python collector AST walrus defects and monthly `NO_TWO_SIDED` Nasdaq fallback (`CE-V14-16..17`), plus six-point Serenity small-cap bottleneck precision (`@aleabitoreddit` 24h sync, per-share compounding relief, US/Global Q1 `INFLECTION_BRIDGE_CONFIRMED`, single-NT periodic cure, `SIC 6199` split, bottleneck-prioritized `rdr` & `bnk` `bottleneck_watchlist`, `CE-V14-18..23`); `159x-581x` warm PIT eval (`207-471 ms`), `>50%` footprint cut (`<= 3,276,000 B`, `196` files, `CE-70 <= 2,700,000 B`, `100%` cleartext, `789` Python + `119` Vitest tests, `PF-1..12`, `CE-V14-01..23`, `Theorems 49-60`).
- **Security, Changelog & Proofs**: [SECURITY.md](../SECURITY.md), [CHANGELOG.md](../CHANGELOG.md), [V400-FORMAL-INVARIANTS-PROOF.md](../reports/V400-FORMAL-INVARIANTS-PROOF.md).
