# Current status / 目前雙語狀態索引

## 繁體中文索引（v14.3.0）

- **最新壓縮包與正式線帳本**：請至 [GitHub Latest Release](https://github.com/always7895/investor-intelligence/releases/latest) 下載 `.zip`、`.manifest.json` 與 `SHA256SUMS`；現況見 [state/STATUS.md](../state/STATUS.md)，維運回滾程序見 [RUNBOOK.md](../RUNBOOK.md)。
- **v14.3.0 源碼候選**：`refresh_numbers` 同日增量自動重算 `discovery_radar` 與 `bottleneck_watchlist`、`news_radar`（24h `@aleabitoreddit`）前移防飢餓、Top20 合併單一 **小型股與瓶頸股雷達** 並恢復英文片語查詢（`CE-V14-28`）；暖評估快 `159x-581x`（`207-471 ms`），全倉減半至 `<= 3,276,000 B`（`196` 檔、`CE-70 <= 2,700,000 B`、100% 明文、`790` Python + `119` Vitest 測試，`PF-1..12`、`CE-V14-01..28`、`Theorem 49-60`）。
- **安全、更新紀錄與證明**：見 [SECURITY.md](../SECURITY.md)、[CHANGELOG.md](../CHANGELOG.md) 與 [V400-FORMAL-INVARIANTS-PROOF.md](../reports/V400-FORMAL-INVARIANTS-PROOF.md)。

## English Status Index (v14.3.0)

- **Latest Release & Ledger**: Download `.zip`, `.manifest.json`, and `SHA256SUMS` from [GitHub Latest Release](https://github.com/always7895/investor-intelligence/releases/latest). Live receipt: [state/STATUS.md](../state/STATUS.md); procedures: [RUNBOOK.md](../RUNBOOK.md).
- **v14.3.0 source candidate**: intraday incremental `refresh_numbers` auto-updating `discovery_radar` + `bottleneck_watchlist`, prioritized `news_radar` (`@aleabitoreddit` 24h sync), unified Top20 **Small-Cap & Bottleneck Radar** card (`rdr`+`bnk`), and multi-word English phrase matching (`CE-V14-28`); `159x-581x` warm PIT eval (`207-471 ms`), `>50%` footprint cut (`<= 3,276,000 B`, `196` files, `CE-70 <= 2,700,000 B`, `100%` cleartext, `790` Python + `119` Vitest tests, `PF-1..12`, `CE-V14-01..28`, `Theorems 49-60`).
- **Security, Changelog & Proofs**: [SECURITY.md](../SECURITY.md), [CHANGELOG.md](../CHANGELOG.md), [V400-FORMAL-INVARIANTS-PROOF.md](../reports/V400-FORMAL-INVARIANTS-PROOF.md).
