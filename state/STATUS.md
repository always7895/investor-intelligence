# Live receipt / 正式線現況帳本

Facts only. Procedures: [RUNBOOK](../RUNBOOK.md). History: [CHANGELOG](../CHANGELOG.md). A file in Git never proves a deployment.

## 繁體中文現況摘要

- **正式線現行版本**：**v4.0.0**（v5.0 Top1 Serenity 引擎，Worker `206f2f5d`），最近一次 `17:00Z` 排程已於台北時間 `2026-12-05 01:00:01` 成功執行（`LastTaskResult=0`），KV 指標指向 `20261204T170359Z-900f0a25d3fd`（15 鍵全數可讀、`writes=0`、PUT `70 / 549`、執行期 `Verify 40/40 PASS`）。
- **待審釋出候選（`v5.1.0`）**：分支 `v5.1-ultra`（待合併 PR 分支 `review/v5.1-ultra`）已完成 GAP-1..7 嚴格 Serenity／PIT 補強、熱點演算法百倍加速、程式碼精簡減半（`-52.22%` 至 `26,618` 行）、SymPy `Theorems 1–18` / `CE-1..70`（`85 passed`）、`pytest 861 passed`、`vitest 486 passed`、Owner Workbench 冒煙 `22/22 PASS` 及 L1 沙盒 `43/43`（`321/321 checks PASS`）；**尚未切換至正式線**，須待明確授權後方可部署或合併 `main`。

| Field | Value |
|---|---|
| Live version | **v4.0.0** (v5.0 Top1 Serenity), Worker `206f2f5d` (`206f2f5d-17fe-42b1-99cc-6c759f2ac2a4`, since `2026-12-04 10:26Z`; prior `ff682850`); `/health` `product_version` `4.0.0` (`ok: true`, `all_friends`, `ai_required: false`) |
| Live proof & v5.0 cutover | Tag `v4.0-ultra` / merged PR #44 (`c5f263e5`); `investor-intelligence-4.0.0.zip` SHA-256 `7936a4decd5e22b695da4341ceacf8ce014018a8ec34113692a789d50e92dcfc` (`3,665` members); Windows backup `20261204T102234Z-v500` (`10,271` files, KV pre-image `16` keys); `Verify` `40/40 PASS`, `OfflineCheck` `V345_OFFSLOT_CHECK_OK` (`13` dirs) |
| Last verified live slot | **`17:00Z` verified**: `InvestorIntelligenceSealedFreshness` `LastRun=2026-12-05T01:00:01+08:00`, `LastTaskResult=0`, pointer `20261204T170359Z-900f0a25d3fd` (`15` run keys, `all_readable=true`, `writes=0`), ledger `used=70 / 549` cap `600` (`utc_day: 2026-12-04`), `v342.ps1 -Mode Verify` `40/40 PASS` |
| Next candidate (`v5.1.0`, offline only) | Branches `v5.1-ultra` / `review/v5.1-ultra`: `389` code files / `26,618` lines (`-52.22%` vs `55,713`, pinned `leopold_positions.py` + `serenity_signals.py` byte-exact); `pytest` `861 passed, 2 skipped` (`475` subtests), `test_v400_properties_and_invariants.py` `85 passed` (Theorems 1–18 / CE-1..70), Cloud `51 passed` (`486 passed \| 9 skipped`); `--twice` `investor-intelligence-5.1.0.zip` SHA-256 `fecbebcd5bcd9270ba7a9688e70d78d9055fb0e177263b90b719da47d4c12033` (`3,665` members); L1 `43/43` cases (`321/321` checks PASS, `0` loopback probes); Workbench `--tickers AAOI,SIVE.ST` `22/22` dossiers `verify_citations: PASS` |
| Flags & cadence | `V352_UX="1"` live, `V213_LINE_ACCESS_MODE="all_friends"`, `V21_SCHEDULED_PUSH_ENABLED="false"`, `V21_OWNER_PAIRING_ENABLED="true"`; slots UTC 01/09/17, off-slot `:20`, Worker crons `0 2`, `0 10`, `0 18`, `40 * * * *`; KV ledger `549/day` (cap `600`) |
| Rollback | Never Worker alone (RUNBOOK B3): Contain, KV restore `20261204T102234Z-v500\kv-pre-deploy` + verify, Worker rollback (`ff682850-ee1f-4c2b-8bd2-54e11df01569`), runtime restore `20261204T102234Z-v500` |

## Owner decisions (D1–D5) & release gates

- D1: `R5_TOP20` research-only; D2: market partition cap `630`; D3: Yahoo rights-gated; D4/D5: global Serenity Top20 + 10 buffer (`active_pool.json`), non-target-price research only.
- GitHub `main`, tags, releases, and live `v5.1.0` deployment require explicit operator authorization.
