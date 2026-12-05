# Live receipt / 正式線現況帳本

Facts only. Procedures: [RUNBOOK](../RUNBOOK.md). History: [CHANGELOG](../CHANGELOG.md) (history lives in Git; older status text: `git show 38860e7:state/STATUS.md` from the v3.4.2 era). A file in Git never proves a deployment.

## 繁體中文現況摘要

- **正式線現行版本**：**v5.2.0**（已於 UTC `2026-12-05T04:57Z` 完成切換，Worker `f0d94aa0` 100% 生效），`/health` 回傳 `ok: true`、`product_version: "5.2.0"`、`all_friends`、`ai_required: false`、`broadcast_enabled: false`。
- **切換實機驗收證據**：安裝已通過 L1 認證之 `investor-intelligence-5.2.0.zip`（`3,668` 檔、`Verify 40/40 PASS`）、KV `livecheck` 全數可讀（`15` 鍵、`writes=0`）、PUT 帳本 `26 / 549`（上限 `600`）、離槽檢查 `V345_OFFSLOT_CHECK_OK`（`13` 快取皆新鮮），以及實機唯讀 Owner Workbench 冒煙 `23/23` 份檔案 `verify_citations: PASS`（`30` 檔、`dashboard: true`）；備份位於 `20261205T045240Z-v520`（`10,678` 執行檔、`7` 排程與 `16` 鍵 KV 預先映像）。
- **排程與回滾基準**：最近一次已驗證實機槽位為切換前 `01:00Z`（`20261205T010401Z-643a3d461654`），切換後首個 `v5.2.0` `09:00Z` 排程槽位預定於 `2026-12-05T09:10Z` 執行 A7 Readback；回滾基準為 Worker `7f55eb82` 與備份 `20261205T045240Z-v520`。

| Field | Value |
|---|---|
| Live version | **v5.2.0**, Worker `f0d94aa0` (`f0d94aa0-cc7b-4f4a-a26a-f938a02fe7d2`, since `2026-12-05T04:57Z`, rollout `100%`; prior `7f55eb82`); `/health` `product_version` `5.2.0` (`ok: true`, `all_friends`, `ai_required: false`, `broadcast_enabled: false`) |
| Live proof & v5.2.0 cutover | `investor-intelligence-5.2.0.zip` (`--twice` identical, built from `29ab9f3f`, SHA-256 `c6d02177742c48740c614c975d1330a1983265e4c93f53a14e52ed9db1166d51`, `3,668` members); Windows backup `20261205T045240Z-v520\backup` (`10,678` files, `7` tasks); KV pre-image `20261205T045240Z-v520\kv-pre-deploy` (`16` keys, `run_id: 20261205T010401Z-643a3d461654`); `Verify` `40/40 PASS`; `livecheck` `all_readable=true` (`15` run keys, `writes=0`); `OfflineCheck` `V345_OFFSLOT_CHECK_OK` (`13` fresh, `stale: []`); live Workbench `--tickers NVDA,2330.TW,ASML.AS,6758.T` `23/23` dossiers `verify_citations: PASS` (`30` files, `public_kv: false`, `dashboard: true`) |
| Last verified live slot | **`01:00Z` pre-cutover verified**: `20261205T010401Z-643a3d461654` (`15` run keys, `all_readable=true`, `writes=0`), ledger `used=26 / 549` cap `600` (`utc_day: 2026-12-05`). First live `v5.2.0` `09:00Z` slot scheduled for RUNBOOK A7 readback at `2026-12-05T09:10Z` |
| Source verification (`v5.2.0`) | `392` code files / `27,401` lines (pinned `leopold_positions.py` + `serenity_signals.py` byte-exact); `pytest` `880 passed, 2 skipped` (`475` subtests), `test_v400_properties_and_invariants.py` `103 passed` (Theorems 1–22 / `CE-1..84`), Cloud `51 passed` (`487 passed \| 9 skipped`), L1 `43/43` cases (`326/326` checks PASS, `0` loopback probes) |
| Flags & cadence | `V352_UX="1"` live, `V213_LINE_ACCESS_MODE="all_friends"`, `V21_SCHEDULED_PUSH_ENABLED="false"`, `V21_OWNER_PAIRING_ENABLED="true"`; slots UTC 01/09/17, off-slot `:20`, Worker crons `0 2`, `0 10`, `0 18`, `40 * * * *`; KV ledger `549/day` (cap `600`) |
| Rollback | Never Worker alone (RUNBOOK B3): Contain, KV restore `20261205T045240Z-v520\kv-pre-deploy` + verify, Worker rollback (`7f55eb82-7a5c-48d2-bff5-fa9833402b01`), runtime restore `20261205T045240Z-v520\backup` |

## Owner decisions (D1–D5) & release gates

- D1: `R5_TOP20` research-only; D2: market partition cap `630`; D3: Yahoo rights-gated; D4/D5: global Serenity Top20 + 10 buffer (`active_pool.json`), non-target-price research only.
- GitHub `main`, tags, releases, and future live changes require explicit operator authorization.
