# Live receipt / 正式線現況帳本

Facts only. Procedures: [RUNBOOK](../RUNBOOK.md). History: [CHANGELOG](../CHANGELOG.md) (history lives in Git; older status text: `git show 38860e7:state/STATUS.md` from the v3.4.2 era). A file in Git never proves a deployment.

## 繁體中文現況摘要

- **正式線基線與候選**：當期正式線為 **v14.3.0**（commit `127cfd1a`，Worker `29ae0718-b933-48e7-80ca-db5531c86001`，前版 `ea3a51d0-2237-4651-bb18-a3d467a08216`；封存快照 `20261218T010303Z-daec9720a90d`，皆由 master 回報），修補候選為 **v14.4.0**（`pit_eval_cache` 分批提交續算、`@aleabitoreddit` `6h` 補抓、離峰 TTL 收緊與最舊優先、退池橫幅標示歷史紀錄、自癒與 `options_universe.json` `12h`，`CE-V14-29..33`，`rotation.model_version = "14.4.0"`）。
- **候選動機（master 回報之正式線觀測）**：`pool` `17:10:42Z TimeoutExpired`、`18:58:17Z` rc `124`（`engine_sig` 變更後冷算未分批寫入）；X 訊號 `27.4h -> 36h`；`zh_names` `128.3h`、`sec_universe` `76.4h`、`price_shards` `21.9h`、`revenue_consensus` `21.0h`、`options_universe.json` `25.5h`。

| Field | Value |
|---|---|
| Live baseline | **v14.3.0**, commit `127cfd1a`, Worker `29ae0718-b933-48e7-80ca-db5531c86001` (prior v14.2.0 `ea3a51d0-2237-4651-bb18-a3d467a08216`), live snapshot `20261218T010303Z-daec9720a90d` (master-reported; package and go-live receipts live in the master release record) |
| v14.4.0 candidate | `pytest` `791 passed, 82 subtests passed` (`CE-V14-29..33`); `security_check.py` & `documentation_structure_gate.py` PASS; `cloud` `tsc` `0` errors + `vitest` (`8` files, `119 passed`); L3 `13/13 PASS`; `196` files `<= 3,276,000 B`; `CE-70 <= 2,700,000 B` (`76 <= 80` files, `100%` cleartext); `0` `__pycache__`/`.pyc`; `0` new KV keys, `PUTS_PER_CYCLE == 102` |
| Freshness contract | `pit_eval_cache` commits every `1,000` symbols; X cooldown `6h` + off-slot post-step; TTLs `sec_filings` `4h`/`72h`, `prices_fx` `6h`, `nonus_revenue`/`macro_industry` `8h`, `identity_shards` `24h`, `zh_names` `48h`, `sec_universe` max `72h`; stalest-first (lightweight `>= 2x refresh_hours` ahead of heavy `>= 0.5x max_age_hours`); self-heal `price_shards` `8h`, `revenue_consensus` `12h`; `options_universe.json` `12h` |
| Flags & slots | `V342_GLOBAL_LIVE_ENABLED="true"` (template `"false"`), `V213_LINE_ACCESS_MODE="all_friends"`, `V21_SCHEDULED_PUSH_ENABLED="false"`, `V342_SEC_ONLY_MODE="true"`, `PUBLIC_CACHE` `96142af40b5d4213862d5483fe3a66da`; slots UTC `01/09/17` (`PUTS_PER_CYCLE == 102`, `VIEW_MODEL_BLOBS == 3`), off-slot `:20`, crons `0 2`, `0 10`, `0 18`, `40 * * * *` |

## Owner decisions (D1-D5) & release gates / 擁有者決議與發布閘門

- D1: `R5_TOP20` research-only; D2: market partition cap `630`; D3: Yahoo rights-gated; D4/D5: global Serenity Top20 + 10 buffer (`active_pool.json`), non-target-price research only (非目標價公開研究)。
- GitHub `main`, remote tags, releases, and live changes require explicit operator authorization. / 公開分支、遠端標籤、Release 與正式線變更皆須維運者明確授權。
