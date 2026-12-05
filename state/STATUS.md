# Live receipt / 正式線現況帳本

Facts only. Procedures: [RUNBOOK](../RUNBOOK.md). History: [CHANGELOG](../CHANGELOG.md) (history lives in Git; older status text: `git show 38860e7:state/STATUS.md` from the v3.4.2 era). A file in Git never proves a deployment.

## 繁體中文現況摘要

- **正式線現行版本**：**v5.1.0**（已於 UTC `2026-12-04T22:41Z` 完成切換，Worker `7f55eb82` 100% 生效），`/health` 回傳 `ok: true`、`product_version: "5.1.0"`、`all_friends`、`ai_required: false`、`broadcast_enabled: false`。
- **切換實機驗收證據**：安裝已通過 L1 認證之 `investor-intelligence-5.1.0.zip`（`3,665` 檔、`Verify 40/40 PASS`）、KV `livecheck` 全數可讀（`15` 鍵、`writes=0`）、PUT 帳本 `70 / 549`（上限 `600`）、離槽檢查 `V345_OFFSLOT_CHECK_OK`（`13` 快取皆新鮮），以及實機唯讀 Owner Workbench 冒煙 `22/22` 份檔案 `verify_citations: PASS`；備份位於 `20261204T223611Z-v510`（`10,638` 執行檔、`7` 排程與 `16` 鍵 KV 預先映像）。
- **排程與回滾基準**：最近一次已驗證實機槽位為切換前 `17:00Z`（`20261204T170359Z-900f0a25d3fd`），切換後首個 `v5.1.0` `01:00Z` 排程槽位預定於 `2026-12-05T01:10Z` 執行 A7 Readback；回滾基準為 Worker `206f2f5d` 與備份 `20261204T223611Z-v510`。

| Field | Value |
|---|---|
| Live version | **v5.1.0**, Worker `7f55eb82` (`7f55eb82-7a5c-48d2-bff5-fa9833402b01`, since `2026-12-04 22:41Z`, rollout `100%`; prior `206f2f5d`); `/health` `product_version` `5.1.0` (`ok: true`, `all_friends`, `ai_required: false`, `broadcast_enabled: false`) |
| Live proof & v5.1.0 cutover | `investor-intelligence-5.1.0.zip` (`--twice` identical, built from `8796b573`, SHA-256 `fecbebcd5bcd9270ba7a9688e70d78d9055fb0e177263b90b719da47d4c12033`, `3,665` members); Windows backup `20261204T223611Z-v510\backup` (`10,638` files, `7` tasks); KV pre-image `20261204T223611Z-v510\kv-pre-deploy` (`16` keys, `run_id: 20261204T170359Z-900f0a25d3fd`); `Verify` `40/40 PASS`; `livecheck` `all_readable=true` (`15` run keys, `writes=0`); `OfflineCheck` `V345_OFFSLOT_CHECK_OK` (`13` fresh, `stale: []`); live Workbench `--tickers AAOI,SIVE.ST` `22/22` dossiers `verify_citations: PASS` (`public_kv: false`, `dashboard: true`) |
| Last verified live slot | **`17:00Z` pre-cutover verified**: `20261204T170359Z-900f0a25d3fd` (`15` run keys, `all_readable=true`, `writes=0`), ledger `used=70 / 549` cap `600` (`utc_day: 2026-12-04`). First live `v5.1.0` `01:00Z` slot scheduled for RUNBOOK A7 readback at `2026-12-05T01:10Z` |
| Source verification (`v5.1.0`) | `389` code files / `26,618` lines (`-52.22%` vs `55,713`, pinned `leopold_positions.py` + `serenity_signals.py` byte-exact); `pytest` `861 passed, 2 skipped` (`475` subtests), `test_v400_properties_and_invariants.py` `85 passed` (Theorems 1–18 / CE-1..70), Cloud `51 passed` (`486 passed \| 9 skipped`), L1 `43/43` cases (`321/321` checks PASS, `0` loopback probes) |
| Flags & cadence | `V352_UX="1"` live, `V213_LINE_ACCESS_MODE="all_friends"`, `V21_SCHEDULED_PUSH_ENABLED="false"`, `V21_OWNER_PAIRING_ENABLED="true"`; slots UTC 01/09/17, off-slot `:20`, Worker crons `0 2`, `0 10`, `0 18`, `40 * * * *`; KV ledger `549/day` (cap `600`) |
| Rollback | Never Worker alone (RUNBOOK B3): Contain, KV restore `20261204T223611Z-v510\kv-pre-deploy` + verify, Worker rollback (`206f2f5d-17fe-42b1-99cc-6c759f2ac2a4`), runtime restore `20261204T223611Z-v510\backup` |

## Owner decisions (D1–D5) & release gates

- D1: `R5_TOP20` research-only; D2: market partition cap `630`; D3: Yahoo rights-gated; D4/D5: global Serenity Top20 + 10 buffer (`active_pool.json`), non-target-price research only.
- GitHub `main`, tags, releases, and future live changes require explicit operator authorization.
