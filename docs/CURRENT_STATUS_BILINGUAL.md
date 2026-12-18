# Current status / 目前雙語狀態索引

## 繁體中文索引（v14.4.0）

- **最新壓縮包與正式線帳本**：請至 [GitHub Latest Release](https://github.com/always7895/investor-intelligence/releases/latest) 下載 `.zip`、`.manifest.json` 與 `SHA256SUMS`；現況見 [state/STATUS.md](../state/STATUS.md)，維運回滾程序見 [RUNBOOK.md](../RUNBOOK.md)。
- **v14.4.0 源碼候選**：`pit_eval_cache` 分批提交續算、`@aleabitoreddit` `6h` 補抓、離峰最舊優先與 TTL 收緊、退池橫幅標示歷史紀錄、自癒與 `options_universe.json` `12h`（`CE-V14-29..33`）；暖評估快 `159x-581x`（`207-471 ms`），全倉減半至 `<= 3,276,000 B`（`196` 檔、`CE-70 <= 2,700,000 B`、100% 明文、`791` Python + `119` Vitest 測試，`PF-1..12`、`CE-V14-01..33`、`Theorem 49-60`）。
- **安全、更新紀錄與證明**：見 [SECURITY.md](../SECURITY.md)、[CHANGELOG.md](../CHANGELOG.md) 與 [V400-FORMAL-INVARIANTS-PROOF.md](../reports/V400-FORMAL-INVARIANTS-PROOF.md)。

## English Status Index (v14.4.0)

- **Latest Release & Ledger**: Download `.zip`, `.manifest.json`, and `SHA256SUMS` from [GitHub Latest Release](https://github.com/always7895/investor-intelligence/releases/latest). Live receipt: [state/STATUS.md](../state/STATUS.md); procedures: [RUNBOOK.md](../RUNBOOK.md).
- **v14.4.0 source candidate**: checkpointed resumable `pit_eval_cache`, 6h `@aleabitoreddit` post-step, stalest-first off-slot collectors with tighter TTLs, history-labelled eviction banner, `8h`/`12h` self-heal and `12h` `options_universe.json` (`CE-V14-29..33`); `159x-581x` warm PIT eval (`207-471 ms`), `>50%` footprint cut (`<= 3,276,000 B`, `196` files, `CE-70 <= 2,700,000 B`, `100%` cleartext, `791` Python + `119` Vitest tests, `PF-1..12`, `CE-V14-01..33`, `Theorems 49-60`).
- **Security, Changelog & Proofs**: [SECURITY.md](../SECURITY.md), [CHANGELOG.md](../CHANGELOG.md), [V400-FORMAL-INVARIANTS-PROOF.md](../reports/V400-FORMAL-INVARIANTS-PROOF.md).
