# Live receipt / 正式線現況帳本

Facts only. Procedures: [RUNBOOK](../RUNBOOK.md). History: [CHANGELOG](../CHANGELOG.md) (history lives in Git; older status text: `git show 38860e7:state/STATUS.md` from the v3.4.2 era). A file in Git never proves a deployment.

## 繁體中文現況摘要

- **正式線基線與候選**：當期正式線為 **v14.0.2**（Worker `5104899e-0ffa-4af0-9b40-92ef5d8f06a8`，前版 `6f26d0cf-5f7a-48a1-8a1f-3c4d8c2205b0`，`/health` HTTP 200 `ok: true`、`product_version: "14.0.2"`、`ai_required: false`、`all_friends`、`global_live_enabled: true`、`scheduled_push_enabled: false`），修補候選為 **v14.1.0**（Python 收集器 4 處 AST 海象運算子修復、月選 Nasdaq 備援與 Serenity 小型瓶頸股六大精準篩選 `CE-V14-16..23`，`rotation.model_version = "14.1.0"`）。
- **封存與健檢**：快照 `20261216T061216Z-e2f5ddf15035`（`28` 物件、`bnk=18`、`gt20=20`、`rdr=15`、`livecheck` `all_readable: true`、`writes: 0`）；`Quiesce`/`Install`/`Verify` `40/40 PASS`（`0` `__pycache__`）；`dynamic_pool.py seal` `POOL_OK asof=2026-12-11 top20=20 radar=20 members=30`。

| Field | Value |
|---|---|
| Live baseline | **v14.0.2**, Worker `5104899e-0ffa-4af0-9b40-92ef5d8f06a8` (prior `6f26d0cf-5f7a-48a1-8a1f-3c4d8c2205b0`); `/health` HTTP 200 `ok: true`, `product_version: "14.0.2"`, `sec_screened_universe: "GLOBAL_DYNAMIC_SERENITY_UNIVERSE"`, `global_live_enabled: true`, `scheduled_push_enabled: false`, `broadcast_enabled: false`, `line_access_mode: "all_friends"`, `lazy_key_taifex_eod: true`, `ai_required: false` |
| Package & harness | `investor-intelligence-14.0.2.zip` (`--twice` identical, SHA-256 `b46a0151f55e2251c0abab33e7082ea1ec8e2579812b4af1c2ece6f9ccb27fd1`); L1 `43/43` (`326/326`) PASS; `v14.1.0` L3 `13/13 PASS`; `Verify` `40/40 PASS` |
| Caches & KV | Active KV `20261216T061216Z-e2f5ddf15035` (`28` objects, `bnk=18`, `gt20=20`, `rdr=15`, `all_readable: true`, `writes: 0`; `put-ledger` cap `600`, limit `549`); `v14.1.0` candidate bumps `rotation.model_version="14.1.0"` |
| v14.1.0 candidate | `pytest` `789 passed, 82 subtests passed` (`CE-V14-16..23`); `security_check.py` & `documentation_structure_gate.py` (`16` files) PASS; `cloud` `tsc` `0` errors + `vitest` (`8` files, `119 passed`); `196` files `<= 3,276,000 B` (`>50%` byte cut, `>72%` line cut vs `v13.0.0` `6,552,853 B`, retaining immutable receipts/schemas; `git show v13.0.0:<path>`); `CE-70 <= 2,700,000 B` (`76 <= 80` files, `100%` cleartext); `0` `__pycache__`/`.pyc` |
| Flags & slots | `V342_GLOBAL_LIVE_ENABLED="true"` (template `"false"`), `V213_LINE_ACCESS_MODE="all_friends"`, `V21_SCHEDULED_PUSH_ENABLED="false"`, `V342_SEC_ONLY_MODE="true"`, `PUBLIC_CACHE` `96142af40b5d4213862d5483fe3a66da`; slots UTC `01/09/17` (`PUTS_PER_CYCLE == 102`, `VIEW_MODEL_BLOBS == 3`), off-slot `:20`, crons `0 2`, `0 10`, `0 18`, `40 * * * *` |

## Owner decisions (D1-D5) & release gates / 擁有者決議與發布閘門

- D1: `R5_TOP20` research-only; D2: market partition cap `630`; D3: Yahoo rights-gated; D4/D5: global Serenity Top20 + 10 buffer (`active_pool.json`), non-target-price research only (非目標價公開研究)。
- GitHub `main`, remote tags, releases, and live changes require explicit operator authorization. / 公開分支、遠端標籤、Release 與正式線變更皆須維運者明確授權。
