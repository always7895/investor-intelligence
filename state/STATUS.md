# Live receipt / 正式線現況帳本

Facts only. Procedures: [RUNBOOK](../RUNBOOK.md). History: [CHANGELOG](../CHANGELOG.md) (history lives in Git; older status text: `git show 38860e7:state/STATUS.md` from the v3.4.2 era). A file in Git never proves a deployment.

## 繁體中文現況摘要

- **正式線現行版本**：**v5.4.0**（已於 UTC `2026-12-05T18:42Z` 完成切換，Worker `ae845fd1` 100% 生效），`/health` 回傳 `ok: true`、`product_version: "5.4.0"`、`all_friends`、`ai_required: false`、`broadcast_enabled: false`。
- **切換實機驗收證據**：安裝 `investor-intelligence-5.4.0.zip`（`3,197` 檔、`--twice` 位元一致、`-ValidateOnly` PASS、`Verify 40/40 PASS`）、KV `livecheck` 全數可讀（`15` 鍵、`writes=0`）、PUT 帳本 `78 / 549`（上限 `600`）、離槽檢查 `V345_OFFSLOT_CHECK_OK`（`13` 快取皆新鮮），以及實機唯讀 Owner Workbench 冒煙 `23/23` 份檔案 `verify_citations: PASS`（`30` 檔、`dashboard: true`）；備份位於 `20261205T183752Z-v540`（`11,746` 執行檔、`7` 排程與 `16` 鍵 KV 預先映像）。本版未重跑 L1 沙盒。
- **排程與回滾基準**：最近一次已驗證實機槽位為切換前 `17:00Z`（`20261205T170434Z-c625d5064980`），切換後首個 `v5.4.0` `01:00Z` 排程槽位預定於 `2026-12-06T01:10Z` 執行 A7 Readback；回滾基準為 Worker `f0d94aa0` 與備份 `20261205T183752Z-v540`。

| Field | Value |
|---|---|
| Live version | **v5.4.0**, Worker `ae845fd1` (`ae845fd1-9909-4ed4-899c-d37be6e54b91`, since `2026-12-05T18:42Z`, rollout `100%`; prior `f0d94aa0`); `/health` `product_version` `5.4.0` (`ok: true`, `all_friends`, `ai_required: false`, `broadcast_enabled: false`) |
| Live proof & v5.4.0 cutover | `investor-intelligence-5.4.0.zip` (`--twice` identical, built from `658ebd0a`, SHA-256 `ac5ea5525a5cc8c49f7f4919cf3a170ffbda4a01370a581fff27c82dc41aefbd`, `3,197` members, manifest SHA-256 `a2250a81e86377dd9b300d585238ac11139b2df03e7f10e5855b0a54ba9cf387`, `-ValidateOnly` PASS); Windows backup `20261205T183752Z-v540\backup` (`11,746` files, `7` tasks); KV pre-image `20261205T183752Z-v540\kv-pre-deploy` (`16` keys, `run_id: 20261205T170434Z-c625d5064980`); `Verify` `40/40 PASS`; `livecheck` `all_readable=true` (`15` run keys, `writes=0`); `OfflineCheck` `V345_OFFSLOT_CHECK_OK` (`13` fresh, `stale: []`); live Workbench `--tickers NVDA,2330.TW,ASML.AS,6758.T` `23/23` dossiers `verify_citations: PASS` (`30` files, `public_kv: false`, `dashboard: true`) |
| Last verified live slot | **`17:00Z` pre-cutover verified**: `20261205T170434Z-c625d5064980` (`15` run keys, `all_readable=true`, `writes=0`), ledger `used=78 / 549` cap `600` (`utc_day: 2026-12-05`). First live `v5.4.0` `01:00Z` slot scheduled for RUNBOOK A7 readback at `2026-12-06T01:10Z` |
| Source verification (`v5.4.0`) | `122` code files / `16,057` lines (`CE-70` guard `16,157` / `130`; pinned `leopold_positions.py` + `serenity_signals.py` byte-exact, `CE-67` diff `0`); `pytest` `963 passed, 2 skipped` (`362` subtests, under `55s`), `test_v400_properties_and_invariants.py` `133 passed` (Theorems 1–28 / `CE-1..108`), `tsc` `0` errors, Cloud `13` files (`489 passed \| 9 skipped`) |
| Flags & cadence | `V352_UX="1"` live, `V213_LINE_ACCESS_MODE="all_friends"`, `V21_SCHEDULED_PUSH_ENABLED="false"`, `V21_OWNER_PAIRING_ENABLED="true"` (rendered Worker config unchanged from v5.2.0); slots UTC 01/09/17, off-slot `:20`, Worker crons `0 2`, `0 10`, `0 18`, `40 * * * *`; KV ledger `549/day` (cap `600`) |
| Rollback | Never Worker alone (RUNBOOK B3): Contain, KV restore `20261205T183752Z-v540\kv-pre-deploy` + verify, Worker rollback (`f0d94aa0-cc7b-4f4a-a26a-f938a02fe7d2`), runtime restore `20261205T183752Z-v540\backup` |
| Open items | `InvestorIntelligence-TaifexOptionsEod` last run `2026-12-05T09:30Z` returned `2`: its target `scripts/fetch_public_source_observations.py` is absent from both the v5.2.0 and v5.4.0 packages (pre-existing, not changed by this cutover). Deferred v5.4.0 follow-ups: see [CHANGELOG](../CHANGELOG.md) |

## Owner decisions (D1–D5) & release gates

- D1: `R5_TOP20` research-only; D2: market partition cap `630`; D3: Yahoo rights-gated; D4/D5: global Serenity Top20 + 10 buffer (`active_pool.json`), non-target-price research only.
- GitHub `main`, tags, releases, and future live changes require explicit operator authorization.
