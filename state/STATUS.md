# Live receipt

Facts only. Procedures: [RUNBOOK](../RUNBOOK.md). History: [CHANGELOG](../CHANGELOG.md) (history lives in Git; older status text: `git show 38860e7:state/STATUS.md` from the v3.4.2 era). The master updates this file at each cutover; a file in Git never proves a deployment.

| Field | Value |
|---|---|
| Live version | **v3.8.0**, Worker version `72e4bf0b` (`72e4bf0b-01c9-44d4-a6d6-64956826b0ed`) since `2026-12-03 10:26Z` (prior `80505edf` = v3.5.7); `/health` `product_version` `3.8.0` (`ok: true`, `line_access_mode: all_friends`, `ai_required: false`, `broadcast_enabled: false`) |
| Release & Verification | Branch `v3.8.0-opt` / Draft PR #43 (`review/v3.8.0-opt`); deterministic `--twice` package SHA-256 `b86d3bfa5ad847cafdb21d1ecb65e05618cdd10f6bf87941b25cccf701511a79` (`3,642` members); L1 sandbox `43/43` cases (`326/326` checks PASS, `0` loopback probes, `3` host-task skips); Gemini Web (`4 Carbon` Ego Lite) R1 audit fixes & R2 `GO` sign-off (`0 BLOCKER / 0 MAJOR`); Windows backup `20261203T1021Z-v380` (`14,041` files), KV pre-image `20261203T1026Z-v380-kv` (`16` keys), post-cutover `Verify` `40/40`, `kv_snapshot livecheck` `all_readable: true`, `OfflineCheck` `V345_OFFSLOT_CHECK_OK` |
| Flags | `V352_UX = "1"` live (`V352_UX` unset in shipped template; carried from owner live config), `R5_TOP20` moved to v4 research (D1), `V21_SCHEDULED_PUSH_ENABLED = "false"`, `V213_LINE_ACCESS_MODE = "all_friends"`, `V21_OWNER_PAIRING_ENABLED = "true"` |
| Cadence | Slots UTC 01, 09, 17 (start minute < 10); hourly off-slot collector `InvestorIntelligenceOffslotCollect` enabled (`:20`); 4 crons deployed on Worker (`0 2`, `0 10`, `0 18`, `40 * * * *`) |
| Last slot | Pre-cutover pointer `20261203T090449Z-845e2b2fbe46`, ledger `used` `30 / 600` (`Verify` at `10:27Z`); awaiting next scheduled slot (`17:00Z`) readback per RUNBOOK A7 / B1 |
| KV PUT cap | 549 per UTC day enforced by ledger (file cap 600); 630 market/other partition limit (D2); 102 retry-inclusive tries per cycle across up to 3 company shards (`active_pool.json` Top20+10, <= 65 max) |
| Rollback | never the Worker alone: RUNBOOK B3 order (Contain, KV restore from `20261203T1026Z-v380-kv` and verify, then Worker rollback to `80505edf-68a2-4bda-9870-01a1bb3593fd`, then runtime restore from `20261203T1021Z-v380`) |

## Owner decisions (PLAN-V42 D1–D5) & open gates

- D1: `R5_TOP20` deferred to v4 research (`delisting_coverage` 0.154 < 0.80); D2: market/other partition cap 600 -> 630; D3: Yahoo fundamentals-timeseries rights-gated (`operator_accepted_unlicensed`); D4/D5: whole-market Serenity r4 Top20 + 10 buffer (`active_pool.json`), quality gates only, no score printed; **v3.8.0** expands full-global daily Top 20 (`gt20`) & refreshed LINE Bot UX/text under strict 100x Serenity gates.
- Cutover gate completed `2026-12-03 10:26Z` per [RUNBOOK](../RUNBOOK.md) A5–A7 / B2; verify first post-cutover slot (`17:00Z`) at `17:10Z` per A7 before any manual merge to `main`.
- GitHub `main`, tag and release change only on an explicit operator decision.
