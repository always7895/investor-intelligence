# Live receipt / 正式線現況帳本

Facts only. Procedures: [RUNBOOK](../RUNBOOK.md). History: [CHANGELOG](../CHANGELOG.md) (history lives in Git; older status text: `git show 38860e7:state/STATUS.md` from the v3.4.2 era). A file in Git never proves a deployment.

## 繁體中文現況摘要

- **正式線基線與候選**：當期正式線為 **v14.1.0**（Worker `1ed2031f-fcce-4e9d-992d-f28bc3b96c3d`，前版 `5104899e-0ffa-4af0-9b40-92ef5d8f06a8`，`/health` HTTP 200 `ok: true`、`product_version: "14.1.0"`、`ai_required: false`、`all_friends`、`global_live_enabled: true`、`scheduled_push_enabled: false`），修補候選為 **v14.2.0**（離峰首步動態池預熱與逐日原子追趕、保留 13 主題名錄且嚴格篩選 `HARDWARE_SUPPLY_BOTTLENECK` 之搜尋瓶頸股 `bnk` + `瓶頸 動態`／`瓶頸 <代號>` 置頂直達、巨觀新興產業納入非美雷達 `sic` 同業與全球 45k X／新聞雷達優先解析 `CE-V14-24..27`，`rotation.model_version = "14.2.0"`）。
- **封存與健檢**：快照 `20261216T135350Z-6f608818f5c0`（`31` 物件、`bnk=57`、`gt20=20`、`rdr=15`、`options=200`、`livecheck` `all_readable: true`、`writes: 0`）；`Quiesce`/`Install`/`Verify` `40/40 PASS`（`0` `__pycache__`）。

| Field | Value |
|---|---|
| Live baseline | **v14.1.0**, Worker `1ed2031f-fcce-4e9d-992d-f28bc3b96c3d` (prior `5104899e-0ffa-4af0-9b40-92ef5d8f06a8`); `/health` HTTP 200 `ok: true`, `product_version: "14.1.0"`, `sec_screened_universe: "GLOBAL_DYNAMIC_SERENITY_UNIVERSE"`, `global_live_enabled: true`, `scheduled_push_enabled: false`, `broadcast_enabled: false`, `line_access_mode: "all_friends"`, `lazy_key_taifex_eod: true`, `ai_required: false` |
| Package & harness | `investor-intelligence-14.1.0.zip` (`--twice` identical, SHA-256 `7a653e34017b21260904b4f5d4aafe843ec7cfb3eae7061ecd457c2cab0c6639`); `tests/golive` `25/25 PASS`; `v14.2.0` L3 `13/13 PASS`; `Verify` `40/40 PASS` |
| Caches & KV | Active KV `20261216T135350Z-6f608818f5c0` (`31` objects, `bnk=57`, `gt20=20`, `rdr=15`, `options=200`, `all_readable: true`, `writes: 0`; `put-ledger` cap `600`, limit `549`); `v14.2.0` candidate bumps `rotation.model_version="14.2.0"` |
| v14.2.0 candidate | `pytest` `790 passed, 82 subtests passed` (`CE-V14-24..27`); `security_check.py` & `documentation_structure_gate.py` (`16` files) PASS; `cloud` `tsc` `0` errors + `vitest` (`8` files, `119 passed`); `196` files `<= 3,276,000 B` (`>50%` byte cut, `>72%` line cut vs `v13.0.0` `6,552,853 B`, retaining immutable receipts/schemas; `git show v13.0.0:<path>`); `CE-70 <= 2,700,000 B` (`76 <= 80` files, `100%` cleartext); `0` `__pycache__`/`.pyc` |
| Flags & slots | `V342_GLOBAL_LIVE_ENABLED="true"` (template `"false"`), `V213_LINE_ACCESS_MODE="all_friends"`, `V21_SCHEDULED_PUSH_ENABLED="false"`, `V342_SEC_ONLY_MODE="true"`, `PUBLIC_CACHE` `96142af40b5d4213862d5483fe3a66da`; slots UTC `01/09/17` (`PUTS_PER_CYCLE == 102`, `VIEW_MODEL_BLOBS == 3`), off-slot `:20`, crons `0 2`, `0 10`, `0 18`, `40 * * * *` |

## Owner decisions (D1-D5) & release gates / 擁有者決議與發布閘門

- D1: `R5_TOP20` research-only; D2: market partition cap `630`; D3: Yahoo rights-gated; D4/D5: global Serenity Top20 + 10 buffer (`active_pool.json`), non-target-price research only (非目標價公開研究)。
- GitHub `main`, remote tags, releases, and live changes require explicit operator authorization. / 公開分支、遠端標籤、Release 與正式線變更皆須維運者明確授權。
