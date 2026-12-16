# Current status / 目前雙語狀態索引

## 繁體中文索引（v14.0.1）

- **最新壓縮包與正式線帳本**：請至 [GitHub Latest Release](https://github.com/always7895/investor-intelligence/releases/latest) 下載 `.zip`、`.manifest.json` 與 `SHA256SUMS`；現況見 [state/STATUS.md](../state/STATUS.md)，維運回滾程序見 [RUNBOOK.md](../RUNBOOK.md)。
- **v14.0.1 源碼候選**：修復 `sec_core_b33.py` 替身簽章（`CE-V14-11`）；100x 加速（`21,928` 家暖評估 `207-471 ms` 快 `159x-581x`、`security_check` `~6-8 ms`、`SHA256` `181 ms`、`WeakMap` `>1,000x`）；保留 `serenity-r4-receipt-v1.json`、3 份 `data/sources/*/receipt.json`、5 份 `delivery/**`、2 份 `public-source-*-proof.json`、失敗日誌與 Schema，授權移除退役模組、`state/r75-qa-live*`（6 檔，`159,859 B`）、v3.4.2 前舊版 `state/*.json`（7 檔，`27,154 B`）、`data/sources/*/*.txt`（3 檔，`128,239 B`）與 18 個退役夾具（留存於 `git show v13.0.0:<path>`），全倉砍半至 `<= 3,276,000 B`（`196` 檔、減逾 `50%`、行數減逾 `72%`、`CE-70 <= 2,700,000 B`、100% 明文、`788` Python + `118` Vitest 測試）；驗證 `PF-1..12`、`CE-V14-01..11`、`Theorem 49-60` 與零新 KV 鍵 **搜尋瓶頸股**（`bnk` 13 主題、`個股 HBM`、`SanDisk -> SNDK`、`rotation.model_version = "14.0.0"`）。
- **安全、更新紀錄與證明**：見 [SECURITY.md](../SECURITY.md)、[CHANGELOG.md](../CHANGELOG.md) 與 [V400-FORMAL-INVARIANTS-PROOF.md](../reports/V400-FORMAL-INVARIANTS-PROOF.md)。

## English Status Index (v14.0.1)

- **Latest Release & Ledger**: Download `.zip`, `.manifest.json`, and `SHA256SUMS` from [GitHub Latest Release](https://github.com/always7895/investor-intelligence/releases/latest). Live receipt: [state/STATUS.md](../state/STATUS.md); procedures: [RUNBOOK.md](../RUNBOOK.md).
- **v14.0.1 source candidate**: Fixes `sec_core_b33.py` mock keyword signatures (`CE-V14-11`); 100x speedup (`207-471 ms` across `21,928` companies = `159x-581x`, `~6-8 ms` `security_check`, `181 ms` `.NET` `SHA256`, `>1,000x` `WeakMap`); `>50%` footprint cut (`6.55 MB -> <= 3,276,000 B`, `196` files, `>72%` line cut, `CE-70 <= 2,700,000 B`) retaining `serenity-r4-receipt-v1.json`, `data/sources/*/receipt.json` (3), `delivery/**` (5), `public-source-*-proof.json` (2), failure journal, and schema byte-identical while pruning authorized `state/r75-qa-live*` (6), pre-v3.4.2 legacy `state/*.json` (7, `27,154 B`), `data/sources/*/*.txt` (3), and 18 retired fixtures (`git show v13.0.0:<path>`); `100%` cleartext, `788` Python + `118` Vitest tests, `PF-1..12`, `CE-V14-01..11`, `Theorems 49-60`, and zero-new-KV-key **Bottleneck Stock Search** (`bnk`, 13 themes, `個股 HBM`, `SanDisk -> SNDK`, `rotation.model_version = "14.0.0"`).
- **Security, Changelog & Proofs**: [SECURITY.md](../SECURITY.md), [CHANGELOG.md](../CHANGELOG.md), [V400-FORMAL-INVARIANTS-PROOF.md](../reports/V400-FORMAL-INVARIANTS-PROOF.md).
