# Current status / 目前雙語狀態索引

## 繁體中文索引（v14.2.0）

- **最新壓縮包與正式線帳本**：請至 [GitHub Latest Release](https://github.com/always7895/investor-intelligence/releases/latest) 下載 `.zip`、`.manifest.json` 與 `SHA256SUMS`；現況見 [state/STATUS.md](../state/STATUS.md)，維運回滾程序見 [RUNBOOK.md](../RUNBOOK.md)。
- **v14.2.0 源碼候選**：新增離峰首步 `refresh_dynamic_pool` 預熱與 `seal_job` 逐日原子追趕（`600s`/`180s`，`CE-V14-24`）、100% 保留 13 主題名錄且嚴格篩選 `HARDWARE_SUPPLY_BOTTLENECK` 之動態搜尋瓶頸股 `bnk` 與 LINE `瓶頸 動態`／`瓶頸 <代號>` 置頂直達（`CE-V14-25`）、巨觀新興產業納入非美雷達同業與 `@aleabitoreddit` 全球 45k 後綴代號解析（`CE-V14-26..27`）；暖評估快 `159x-581x`（`207-471 ms`），全倉減半至 `<= 3,276,000 B`（`196` 檔、`CE-70 <= 2,700,000 B`、100% 明文、`790` Python + `119` Vitest 測試，`PF-1..12`、`CE-V14-01..27`、`Theorem 49-60`）。
- **安全、更新紀錄與證明**：見 [SECURITY.md](../SECURITY.md)、[CHANGELOG.md](../CHANGELOG.md) 與 [V400-FORMAL-INVARIANTS-PROOF.md](../reports/V400-FORMAL-INVARIANTS-PROOF.md)。

## English Status Index (v14.2.0)

- **Latest Release & Ledger**: Download `.zip`, `.manifest.json`, and `SHA256SUMS` from [GitHub Latest Release](https://github.com/always7895/investor-intelligence/releases/latest). Live receipt: [state/STATUS.md](../state/STATUS.md); procedures: [RUNBOOK.md](../RUNBOOK.md).
- **v14.2.0 source candidate**: adds first-post-step off-slot `refresh_dynamic_pool` pre-warming + day-by-day atomic catch-up (`600s`/`180s`, `CE-V14-24`), catalog-first strict `HARDWARE_SUPPLY_BOTTLENECK` dynamic Bottleneck Search `bnk` + pinned Worker `瓶頸 動態` / `瓶頸 <TICKER>` UX (`CE-V14-25`), non-US radar peers in macro emerging clusters, and 45k-global `@aleabitoreddit` cashtag + priority `news_radar` resolution (`CE-V14-26..27`); `159x-581x` warm PIT eval (`207-471 ms`), `>50%` footprint cut (`<= 3,276,000 B`, `196` files, `CE-70 <= 2,700,000 B`, `100%` cleartext, `790` Python + `119` Vitest tests, `PF-1..12`, `CE-V14-01..27`, `Theorems 49-60`).
- **Security, Changelog & Proofs**: [SECURITY.md](../SECURITY.md), [CHANGELOG.md](../CHANGELOG.md), [V400-FORMAL-INVARIANTS-PROOF.md](../reports/V400-FORMAL-INVARIANTS-PROOF.md).
