# Current source and release acceptance / 目前狀態

**As of 2026-11-11 (Asia/Taipei).** Source: **v3.4.1 candidate**, branch `release/v3.4.1`, based on dual-accepted `ffa65d4`. The exact final SHA/tree and gate receipts are recorded in `_workspace/integ-r4/REPORT-G1.txt`. This is not an installed upgrade, release attachment or new Production authorization. The installed root keeps its historical v2.1.3 package identity; wire `product_version` stays `2.1.3`.

## Current gates

- **G1 candidate: IMPLEMENTED_UNVERIFIED / packaging blocked.** Bootstrap, reviewed LINE pin, test-only path configuration, source runner retirement, explicit rollout allowance and recovery-only entry require final fixed-HEAD gates and independent review. Three existing TAIFEX daily-trigger preimage tests expose a TimeTrigger-only shared helper; they remain real defects, not environment exemptions. Every other baseline change requires evidence/classification. Master Worker bundle equivalence remains separate. Local-source export must retain `release_qualified=false`.

- **Options Stage 1G: DUAL-ACCEPTED for integration only.** Accepted source `76b9c40` (independent REVIEW-INTEG-R2-STAGE1G verdict ACCEPT and master ruling). Frozen saved/regular M4 option replays: 291 / 283 symbols with an eligible standard-monthly strategy; SIVE.ST retains CC, CSP and collar. Nearest standard monthly selection has no minimum DTE, and eligible CC/CSP have no annualized-yield floor. Quote-side limits remain on the Stage 1C rule; HISTORICAL_VOL model prices are bounded to executable cent ticks. Stage 2 integration is dual-accepted at ffa65d4 per the binding completion plan; the new G1 source still needs its own exact-snapshot acceptance.
- **R2B ranking: Round 5 DUAL-ACCEPTED for integration only (MASTER-R2B-ROUND5-ACCEPT).** Accepted source `8e88181` includes 2 × 720-hour offline machine cases, last-good serving, failure-safe independent product refresh, point-in-time corporate-action selection and two independent retry-inclusive free-KV ledgers (ranking 400 / market 600 out of 1,000). Ranking writes only on confirmed order change or at most a six-hour heartbeat; quotes/options/coverage refresh on a two-hour cadence. Simulations are not live KV evidence; the full unittest discover can retain classified baseline/environment failures.
- **Docs lane R5: ACCEPT as a documentation input, not a release.** Documentation rewrite and official-guidance references were integrated from `docs-min-r3/MD-OPTIMIZE.patch`; source instructions and research history retain their privacy/release boundaries. No installed-root mutation, release asset or cleanup is authorized.
- **Serenity/Leopold screener: UNVERIFIED.** Fourteen exploratory rules, RULES_KEPT=0; weight 0 for all until broad point-in-time SEC filings (>=3 years, including delisted issuers), >=5 years of prices, and independent out-of-sample tests justify adoption. Posts and 13F are dated leads/validation, never automatic source-based ranks.
- **Top20 numeric estimates:** show evidence-labelled modelling basis for 6-month and one-year fields or an explicit verification failure; no blank-as-zero, fabricated growth or unsupported filing attribution. MOD crossing-distribution return remains withheld until entitlement-adjusted verified basis; LITE/MRVL pending deal and MRVL independent score remain gated.
- **Acceptance rule:** IMPLEMENTED_UNVERIFIED until writer and independent reviewer accept the SAME fixed snapshot; known P0 must be zero. publication_eligible=false. Offline checks, a simulated answer, source tag or package metadata cannot replace external acceptance.

## Live and installed boundary

- Historical source v3.3.0, integrated v3.4.0, candidate v3.4.1 and installed/Production are different. The binding completion plan records Worker `ffa65d4` deployed on 2026-11-10 with readiness PASS and `all_friends`; that is a **dated controller observation**, not a fresh executor readback. **Actual current live mode remains UNKNOWN here** without new authorized observation. Worker redeployment is not part of G1.
- Combined all-friends rollout was **PAUSED** by operator on 2026-11-08. Candidate release requires independent review, master GO/NO-GO, and **new explicit current-session authorization** naming the final snapshot before any Worker/KV, schedule, broker, real LINE or release operation.
- The release-r2 report found no downloadable v3.3.0 GitHub assets; the installed tree still differs from integration and lacks required modules/catalog alignment. Coordinator closure, rollback, release ZIP/SHA-256 and source-to-installed parity remain unaccepted.

## Historical v3.3.0 source acceptance

- Historical dual-accepted source `8ff4b07`: H5 `rel1-g2` had 346 modules, 326 PASS, 20 pre-ruled BLOCKED, 0 FAIL (PASS_AS_RULED). This does not prove current installed bytes or attached release assets.

## Dated open follow-ups

- **AGLT:** 365-day listed-history admission gate; a recent listing does not confer immediate rank eligibility.
- **Q3 2026 Aschenbrenner 13F:** recheck the primary filing and reporting period **after 2026-11-16**; an earlier report is not a current holding.
- **LITE/MRVL:** `review_by=2026-12-07`; keep deal state pending until new primary evidence.
- **MOD/THRM:** withhold distribution-crossing return until entitlement-adjusted prices are verified.

## Ordered next actions (no automatic execution authority)

1. G1 executor: freeze atomic v3.4.1 source commits, complete final-HEAD local gates and both M4 replays, classify discovery against the fixed 26 baseline entries, and write REPORT-G1. No packaging while mandatory defects remain; no remote, scheduled-task, installed-root or runner-service action.
2. Independent reviewer: assess the identical v3.4.1 final HEAD, including recovery-only controls, allowance exhaustion/no fallback, preserved normal anti-regression and the known TAIFEX defect. Master records explicit ACCEPT/NO-GO and privately compares the Worker bundle.
3. Master: reconcile final version/manifest/SHA256SUMS, Worker catalog and installation ownership against one frozen source candidate; no source merge or offline gate grants Production authorization.
4. Reviewer/master: dry-run qualified sealed producer plus Worker compatibility, source catalog/installation manifest closure, rollback rehearsal, immutable release package and checksum; master GO/NO-GO.
5. Operator: new exact release/rollout and cleanup authorization; master executes only permitted phases and observes fresh Production readback. Only acceptance of completion-plan goals 1 through 6 can establish DELIVERY_ACCEPTED. Do not set FINAL_RELEASE_COMPLETE=true without a later operator ruling defining that flag; release_qualified=false remains unchanged.
6. Only after final release: archive evidence and backups, then separately authorized cleanup of confirmed-dead development files and runner.

## Dated references

Workspace review receipts: review-r2/REVIEW-STAGE2-INTEGRATED.md (963fdb2: ACCEPT_WITH_FIXES), review-r2/REVIEW-INTEG-R2-STAGE1G.md, review-r2/REVIEW-R2B-ROUND5.md, release-r2/REPORT.txt. The binding plan accepts baseline ffa65d4; G1 requires a new review at its own immutable HEAD. Prior baseline acceptance does not accept the G1 changes. These paths are outside the Git checkout and represent dated independent assessments, not current release approvals. Historical state remains in Git, e.g. git show 38860e7:state/STATUS.md.

Safety: public-only LINE, no private IBKR-to-Worker/LINE/KV, no paid fallback, no unauthorized cloud/broker operations, no secret or identifying value in logs, no forced push, no second large local model server.
