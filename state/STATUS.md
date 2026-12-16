# Live receipt / 正式線現況帳本

Facts only. Procedures: [RUNBOOK](../RUNBOOK.md). History: [CHANGELOG](../CHANGELOG.md) (history lives in Git; older status text: `git show 38860e7:state/STATUS.md` from the v3.4.2 era). A file in Git never proves a deployment.

## 繁體中文現況摘要

- **正式線基線與候選**：切換前基準為 **v6.1.0**（Worker `b3d6e3e5`、回滾 r2 `ca50c45c`／r1 `02f8bc99`，`/health` HTTP 200 `ok: true`、`sec_screened_universe: "GLOBAL_DYNAMIC_SERENITY_UNIVERSE"`、`sweden: "OPTIONS_SEALED_READY"`、`global_live_enabled: true`、`scheduled_push_enabled: false`、`broadcast_enabled: false`、`all_friends`、`lazy_key_taifex_eod: true`），歷經 `v7.0.0 .. v13.0.0` 升級，當期候選為 **v14.0.0**。
- **封存與健檢基準**：`v610-cutover-live-r3\kv-pre-deploy`（`16` 鍵、`20261207T195748Z-b8303140ee97`）與 `v610-cutover-live-r3\bk`（`20,109` 檔、`7` 排程）；`Quiesce`/`Install`/`Verify` `40/40 PASS`（`0` `__pycache__`）；`livecheck` `all_readable: true`、`writes: 0`；即時路徑覆蓋 30+ 市場市值／本益比、銀行 `PretaxIncome`、HV 波動區間及 ADR／ASX／TAIFEX 期權卡。

| Field | Value |
|---|---|
| Live baseline | **v6.1.0**, Worker `b3d6e3e5-a5c5-4c60-bf19-c5fbe81450a7` (r2 `ca50c45c-9005-4750-a7fe-84f1cae46850`, r1 `02f8bc99-01ce-4c3f-bd90-75b7ac5e8f95`); `/health` HTTP 200 `ok: true`, `sec_screened_universe: "GLOBAL_DYNAMIC_SERENITY_UNIVERSE"`, `sweden: "OPTIONS_SEALED_READY"`, `global_live_enabled: true`, `scheduled_push_enabled: false`, `broadcast_enabled: false`, `line_access_mode: "all_friends"`, `lazy_key_taifex_eod: true`, `ai_required: false` |
| Sandboxes & checks | `investor-intelligence-6.1.0.zip` (`--twice` identical, SHA-256 `44cca2c0c273d2a08f1176a4621619c064ae48e17ad2be5b4a93b21264c268ae`); L1 `43/43` cases / `326/326` checks PASS on base `00931710`; `v14.0.0` L3 `13/13 PASS` (`dry_run`/`render_dry_run`/`diff_tool` PASS); `Quiesce`/`Install`/`Verify` `40/40 PASS` |
| Caches & KV | Active KV `20261207T195748Z-b8303140ee97` (`livecheck` `all_readable: true`, `writes: 0`; `put-ledger` cap `600`, limit `549`); Worker live path covers 30+ markets |
| v14.0.0 candidate verification | `pytest` `787 passed, 82 subtests passed`; `security_check.py` PASS; `documentation_structure_gate.py` PASS (`16` files); `cloud` `tsc` `0` errors + `vitest` (`8` files, `118 passed`); tracked repo `196` files `<= 3,276,000 B` (`> 50%` byte cut, `> 72%` line cut from `6,552,853 B` / `51,639` lines in `v13.0.0`; retains `serenity-r4-receipt-v1.json`, `data/sources/*/receipt.json` (3), `delivery/**` (5), `public-source-*-proof.json` (2), `model-profile-development-failure.json`, and schema byte-identical while pruning operator-authorized `state/r75-qa-live*` (6), `2026-09-09` state observations (8), `data/sources/*/*.txt` (3), and 18 retired fixtures preserved at `git show v13.0.0:<path>`); `CE-70 <= 2,700,000 B` (`76 <= 80` files, `100%` cleartext literals); `0` `__pycache__`/`.pyc` |
| Flags & rollback | Private Worker config `V342_GLOBAL_LIVE_ENABLED="true"` (template `"false"`), `V213_LINE_ACCESS_MODE="all_friends"`, `V21_SCHEDULED_PUSH_ENABLED="false"`, `V342_SEC_ONLY_MODE="true"`, `PUBLIC_CACHE` `96142af40b5d4213862d5483fe3a66da`; slots UTC `01/09/17`, off-slot `:20`, crons `0 2`, `0 10`, `0 18`, `40 * * * *` |

- **源碼候選 / Source candidate v14.0.0**：`159x-581x` PIT 暖評估、`>200x` 安全掃描、`115x` `.NET` `SHA256`、`>1,000x` `WeakMap` 檢索；全倉減逾 `50%` 至 `<= 3,276,000 B`（`196` 檔、`787` Python + `118` Vitest 測試）；機械驗證 `PF-1..12`、`CE-V14-01..10`、`Theorem 49-60`；重述驗證拆股免疫、13 層 73 檔瓶頸與搜尋瓶頸股 `bnk`（`PUTS_PER_CYCLE == 102`、`VIEW_MODEL_BLOBS == 3`）。詳見 [CHANGELOG](../CHANGELOG.md)。

## Owner decisions (D1-D5) & release gates / 擁有者決議與發布閘門

- D1: `R5_TOP20` research-only; D2: market partition cap `630`; D3: Yahoo rights-gated; D4/D5: global Serenity Top20 + 10 buffer (`active_pool.json`), non-target-price research only (非目標價公開研究)。
- GitHub `main`, remote tags, releases, and live changes require explicit operator authorization. / 公開分支、遠端標籤、Release 與正式線變更皆須維運者明確授權。
