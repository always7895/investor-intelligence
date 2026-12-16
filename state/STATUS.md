# Live receipt / 正式線現況帳本

Facts only. Procedures: [RUNBOOK](../RUNBOOK.md). History: [CHANGELOG](../CHANGELOG.md) (history lives in Git; older status text: `git show 38860e7:state/STATUS.md` from the v3.4.2 era). A file in Git never proves a deployment.

## 繁體中文現況摘要

- **正式線基線與候選**：當期正式線為 **v14.0.0**（Worker `a6b6a88e-1eeb-4e1e-9e12-7e65ed7e0dd2`，前版 `b3d6e3e5`，`/health` HTTP 200 `ok: true`、`ai_required: false`、`all_friends`、`global_live_enabled: true`、`scheduled_push_enabled: false`），修補候選為 **v14.0.1**（修復 `sec_core_b33.py` `rank_with_original_build` 替身簽章 `CE-V14-11`）。
- **封存與健檢**：快照 `20261215T172403Z-88d690ba8f64`（`16` 鍵、`livecheck` `all_readable: true`、`writes: 0`）；`Quiesce`/`Install`/`Verify` `40/40 PASS`（`0` `__pycache__`）；`dynamic_pool.py seal` `POOL_OK asof=2026-12-11 top20=20 radar=20 members=30`。

| Field | Value |
|---|---|
| Live baseline | **v14.0.0**, Worker `a6b6a88e-1eeb-4e1e-9e12-7e65ed7e0dd2` (prior `b3d6e3e5-a5c5-4c60-bf19-c5fbe81450a7`); `/health` HTTP 200 `ok: true`, `product_version: "14.0.0"`, `sec_screened_universe: "GLOBAL_DYNAMIC_SERENITY_UNIVERSE"`, `sweden: "OPTIONS_SEALED_READY"`, `global_live_enabled: true`, `scheduled_push_enabled: false`, `broadcast_enabled: false`, `line_access_mode: "all_friends"`, `lazy_key_taifex_eod: true`, `ai_required: false` |
| Package & harness | `investor-intelligence-14.0.0.zip` (`--twice` identical, SHA-256 `94ef4f5e2f2c7b918f5e401d1ea63270a5d1f0d7b8ba80321b580e63237f29b1`); L1 `43/43` (`326/326`) PASS; `v14.0.1` L3 `13/13 PASS`; `Verify` `40/40 PASS` |
| Caches & KV | Active KV `20261215T172403Z-88d690ba8f64` (`all_readable: true`, `writes: 0`; `put-ledger` cap `600`, limit `549`); `active_pool.json` sealed at `model_version="14.0.0"` (`top20=20`, `radar=20`, `members=30`) |
| v14.0.1 candidate | `pytest` `788 passed, 82 subtests passed` (`test_ce_v14_11_13`); `security_check.py` & `documentation_structure_gate.py` (`16` files) PASS; `cloud` `tsc` `0` errors + `vitest` (`8` files, `118 passed`); `196` tracked files `<= 3,276,000 B` (`>50%` byte cut, `>72%` line cut vs `v13.0.0` `6,552,853 B` / `51,639` lines; retains `serenity-r4-receipt-v1.json`, `data/sources/*/receipt.json` (3), `delivery/**` (5), `public-source-*-proof.json` (2), `model-profile-development-failure.json`, and schema byte-identical; prunes authorized `state/r75-qa-live*` (6, `159,859 B`), pre-v3.4.2 legacy `state/*.json` (7, `27,154 B`), `data/sources/*/*.txt` (3, `128,239 B`), and 18 retired fixtures at `git show v13.0.0:<path>`); `CE-70 <= 2,700,000 B` (`76 <= 80` files, `100%` cleartext); `0` `__pycache__`/`.pyc` |
| Flags & slots | `V342_GLOBAL_LIVE_ENABLED="true"` (template `"false"`), `V213_LINE_ACCESS_MODE="all_friends"`, `V21_SCHEDULED_PUSH_ENABLED="false"`, `V342_SEC_ONLY_MODE="true"`, `PUBLIC_CACHE` `96142af40b5d4213862d5483fe3a66da`; slots UTC `01/09/17` (`PUTS_PER_CYCLE == 102`, `VIEW_MODEL_BLOBS == 3`), off-slot `:20`, crons `0 2`, `0 10`, `0 18`, `40 * * * *` |

## Owner decisions (D1-D5) & release gates / 擁有者決議與發布閘門

- D1: `R5_TOP20` research-only; D2: market partition cap `630`; D3: Yahoo rights-gated; D4/D5: global Serenity Top20 + 10 buffer (`active_pool.json`), non-target-price research only (非目標價公開研究)。
- GitHub `main`, remote tags, releases, and live changes require explicit operator authorization. / 公開分支、遠端標籤、Release 與正式線變更皆須維運者明確授權。
