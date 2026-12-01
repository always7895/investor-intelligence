# Current State / 目前狀態 (handoff)

Facts only; history lives in Git and receipts.

## Live & Candidate
- Live: **v3.4.3** Worker `7ccfdbba` (deployed 2026-11-26 15:13Z; prior `1f16e7c5`; backup `D:\golive-backup\20261126T1520Z-v343`). Task `InvestorIntelligenceSealedFreshness` publishes UTC 01/09/17 (PUT ledger cap 240/day). Push off; all friends keep access.
- Branches: `v3.4.2` and `v3.4.3` (2aeb8db) are local, unpushed; `main` is still v3.3.0. Push/merge/tag/release wait for a passing owner LINE test.
- Candidate: **v3.4.4** (T01 UI restore 1, scratch-V344, not deployed). Package `investor-intelligence-3.4.4.zip` sha256 in sibling `SHA256SUMS`.
- Candidate: **v3.4.6** (T03-T08, T14: non-US and TW revenue ledgers, price/FX collector jobs, estimate ladders in the seal, collector task enabled by default, 93 tries per cycle; scratch-V346 R2, not deployed, L1 on the v3.4.6 package not yet run). Package `investor-intelligence-3.4.6.zip`.
- Candidate: **v3.5.7** (v3.5.6 plus the v3.5.7-ux and v3.5.7-src branches merged; flag V352_UX default OFF; scratch-V347 worktree wt-v357 branch v3.5.7, local commits only, not deployed)
- Candidate: **v3.5.6** (v3.5.5 plus the v3.5.6-pit, v3.5.6-carry and v3.5.6-base branches merged; flag V352_UX default OFF; scratch-V347 worktree wt-v356 branch v3.5.6, local commits only, not deployed)
- Candidate: **v3.5.5** (v3.5.4 plus withdrawn analyst target prices, EPS scenarios, 爆發力 and forecast price/score figures; flag V352_UX default OFF; scratch-V347 worktree wt-v355 branch v3.5.5, local commits only, not deployed)
- Candidate: **v3.5.4** (v3.5.3 plus the v3.5.4-ops and v3.5.4-truth branches merged, R48 N1/N2 fixed; flag V352_UX default OFF; scratch-V347 worktree wt-v354 branch v3.5.4, local commits only, not deployed)
- Candidate: **v3.5.3** (v3.5.2 plus card polish and the Top20 price band est.pb/est.ph; flag default OFF; scratch-V347 worktree wt-v353 branch v3.5.3, local commits only, not deployed)
- Candidate: **v3.5.2** (v3.5.1 plus the V352_UX cards, real-data blocks, news radar collector, macro/options, Serenity public-data replica; flag default OFF; scratch-V347 worktree wt-v352-int branch v3.5.2-int, local commits only, not deployed)
- Candidate: **v3.5.1** (v3.5.0.3 plus P1: metrics module, split company blob, design system, Top20 two-line rows, company metrics block, 96 tries per cycle; scratch-V347 worktree wt-v351 branch v3.5.1 on a573c04, local commits only, not deployed, no L1 yet)
- Candidate: **v3.5.0.3** (v3.5.0.2 plus R24-01..06 fixes and the T2 Serenity r5 research code, R24/R29 PASS; scratch-V347 branch v3.5.0.3 on v3.5.0.2 efc3f66, local commits only, not deployed)
- Candidate: **v3.5.0.2** (v3.5.0.1 plus the T1 full-SEC universe collector, R24 PASS collector-only; scratch-V347 branch v3.5.0.2 on v3.5.0b-r1 4ef685d, local commits only, not deployed)
- Candidate: **v3.5.0.1** (S6 v3.5.0b: P0 fixes B1 method labels, B2 non-US options route, B3 design tokens; scratch-V347 branch v3.5.0b on v3.5.0-r1, local commits only, not deployed, no L1 yet)
- Candidate: **v3.5.0** (S5: T16 estimate scorecard, heartbeat cron prep test, minimal docs and dead-code removal; scratch-V347 branch v3.5.0 on v3.4.9-r1, local commits only, not deployed, no L1 yet).
- Candidate: **v3.4.9** (S4: T12 deep company card, M&A notes, ATM, 預收款 in L4, order news excerpts, Top20 markers, US weekly + monthly option summary with non-US rights reason, heartbeat cron + F01 fix; scratch-V347 branch v3.4.9 on v3.4.8-r1, local commits only, not deployed, no L1 yet).
- Candidate: **v3.4.8** (S3b: sealed quotes on Top20 and company cards, T11 rotation reasons and F05/F06, PS_HISTORY_SHORT root cause (cache eviction), T13 non-US lookup; scratch-V347 branch v3.4.8-r1 on v3.4.7-r2, local commits only, not deployed, no L1 yet; Worker first, the cron list is unchanged at 3).
- Candidate: **v3.4.7** (T09-T10: frozen Serenity r4 rules + backtest receipt, Leopold 13F history/panel, stale-seal banner; scratch-V347 branch v3.4.7-r2 on v3.4.6-r1, local commits only, not deployed, L1 on the v3.4.7 package not yet run). T11 (all-SEC universe, rotation) moves to v3.4.8.
- Candidate: **v3.4.5** (T02 platform capacity: ledger cap 600 with rollback downgrade, lazy keys 128, off-slot collector disabled by default, view models, rights pins; scratch-T02, not deployed, L1 on the v3.4.5 package not yet run). Package `investor-intelligence-3.4.5.zip`.

## Works on LINE
- Live v3.4.3: company Flex card (`Top20 公司 <T>`), bare tickers (`AAOI`, `sive.st`), US/Stockholm option cards (8 h 30 min window), manual option calculator, Top20 text, notification status, friend access.
- Added in v3.4.4 candidate: Top20 Flex carousels (NO_QUOTE, honest `未提供`), macro industry Flex cards (`宏觀產業分析`, `TOP5產業總覽`, `宏觀產業卡片 <id>`, `宏觀產業深度化分析 <id>`, `當輪產業分布`, `宏觀資料說明`, `產業爆發榜`; honest `本輪資料未收錄` card when absent/stale), rich-menu routes (`選單`, `功能導覽`, `期權教學`, `全球期權來源狀態`, `系統狀態`, `瓶頸詳情 <T>`, `<T> 詳情`), dynamic `/health` `sweden` flag.

## Missing (restored in T02–T17)
- T02: cadence re-partition, PUT-ledger cap migration, wider lazy-key limits, off-slot collector runner, provider rights pins.
- T03–T05: quarterly SEC revenue, non-US fundamentals (TW/KR/JP/EU), Yahoo daily prices/returns + ECB FX + ADR ratios.
- T06–T08: revenue, order (RPO/claims), and price-growth estimate ladders (zero blank numbers).
- T09–T13: survivorship-safe Serenity rules, Leopold 13F-HR, full SEC-listed universe (~10,400) auto-rotation, deep company cards, global identity shards/zh names/reports/潛力榜.
- T14–T17: owner-only failure push, minimal docs cleanup, estimate scorecard, global options & TAIFEX on LINE.

## Next Subtask
- **T02 (v3.4.5 Platform capacity)** per `_workspace/work/out/PLAN-V35-RESTORE-V3.md`: after T01 (v3.4.4) L1 + Carbon review + Worker-first deploy + passing owner LINE test.

## How Another Model Resumes
1. Read control-plane `AGENTS.md` (Live state, roles, safety boundaries).
2. Read this `state/STATUS.md` and newest receipts in `_archive/rollout-v330-20261108/` (sorted by time).
3. Read `_workspace/work/out/PLAN-V35-RESTORE-V3.md` and continue at the first unfinished `T` (T02 next).
4. Per release: executor builds in scratch -> master L1 -> Carbon review -> Worker-first deploy (`RUNBOOK-V342.md`) -> owner LINE check.
5. Safety: no IBKR to Worker/LINE/KV, no secrets/IDs in logs, no unapproved production writes/merge/tag/release.
