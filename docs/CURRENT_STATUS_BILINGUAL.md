# Current status / 目前雙語狀態索引

## 繁體中文索引（v14.0.2）

- **最新壓縮包與正式線帳本**：請至 [GitHub Latest Release](https://github.com/always7895/investor-intelligence/releases/latest) 下載 `.zip`、`.manifest.json` 與 `SHA256SUMS`；現況見 [state/STATUS.md](../state/STATUS.md)，維運回滾程序見 [RUNBOOK.md](../RUNBOOK.md)。
- **v14.0.2 源碼候選**：全球週／月期權 24/7 Yahoo + `api.nasdaq.com`（美股與 `.ST`）雙源備援、`8h30m` 封存窗對齊與無週選回退月選（`CE-V14-12..15`）；暖評估快 `159x-581x`（`207-471 ms`）、`security_check` `~6-8 ms`、`SHA256` `181 ms`、`WeakMap` `>1,000x`；保留不可變收據與 Schema，全倉減半至 `<= 3,276,000 B`（`196` 檔、減逾 `50%`、行數減逾 `72%`、`CE-70 <= 2,700,000 B`、100% 明文、`788` Python + `119` Vitest 測試，`PF-1..12`、`CE-V14-01..15`、`Theorem 49-60`、`bnk` 13 主題搜尋瓶頸股）。
- **安全、更新紀錄與證明**：見 [SECURITY.md](../SECURITY.md)、[CHANGELOG.md](../CHANGELOG.md) 與 [V400-FORMAL-INVARIANTS-PROOF.md](../reports/V400-FORMAL-INVARIANTS-PROOF.md)。

## English Status Index (v14.0.2)

- **Latest Release & Ledger**: Download `.zip`, `.manifest.json`, and `SHA256SUMS` from [GitHub Latest Release](https://github.com/always7895/investor-intelligence/releases/latest). Live receipt: [state/STATUS.md](../state/STATUS.md); procedures: [RUNBOOK.md](../RUNBOOK.md).
- **v14.0.2 source candidate**: 24/7 Yahoo + `api.nasdaq.com` US & Nordic `.ST` weekly/monthly option fallback, `8h30m` seal max-age, flexible `全球期權` commands, and monthly-only fallback (`CE-V14-12..15`); `159x-581x` warm PIT eval (`207-471 ms`), `~6-8 ms` `security_check`, `181 ms` `SHA256`, `>1,000x` `WeakMap`; `>50%` footprint cut (`<= 3,276,000 B`, `196` files, `>72%` line cut, `CE-70 <= 2,700,000 B`, `100%` cleartext, `788` Python + `119` Vitest tests, `PF-1..12`, `CE-V14-01..15`, `Theorems 49-60`, `bnk` 13-theme Bottleneck Search).
- **Security, Changelog & Proofs**: [SECURITY.md](../SECURITY.md), [CHANGELOG.md](../CHANGELOG.md), [V400-FORMAL-INVARIANTS-PROOF.md](../reports/V400-FORMAL-INVARIANTS-PROOF.md).
