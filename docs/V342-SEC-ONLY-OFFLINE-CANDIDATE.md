# Investor Intelligence 3.4.2: SEC-only runtime design

Production design of the v3.4.2 SEC-core publisher and Worker. Live deployment state is recorded only in [STATUS](../state/STATUS.md); this document never proves a deployment. The go-live procedure is `RUNBOOK-V342.md` in the repository root.

## Product and evidence
The 3.4.2 core is the 13-layer Serenity/Leopold/bottleneck growth-screening method with SEC accession-bound annual revenue evidence, re-ranked unattended with no AI or local model. Annual filing dates, source acquisition dates and the seal publication clock are independent. NO_QUOTE (no approved market prices), Sweden PAUSED and guidance NOT_VERIFIED are explicit states, not zeroes or predictive targets. The frozen options-card code and data stay byte-identical; global options coverage is not part of this release.

## Installed runtime
- Default root: `%LOCALAPPDATA%/InvestorIntelligence/V213Runtime`.
- Scheduled entry: `scripts/run_v342_scheduled_publication.ps1` starts `scripts/run_production_sealed_refresh.ps1 -V342SecOnly`. There is no signed allowance or HMAC receipt in scheduled mode: the wrapper refuses `-RequireApprovedAllowance` and `-ApprovedAllowancePath` with `V342_SIGNED_ALLOWANCE_NOT_SUPPORTED`.
- Controller: `scripts/v342_cycle.py` validates the runtime source, the installer-written enable file, the UTC-day PUT ledger, durable cadence, the seal plan and source age, then runs the unchanged sync with readback in-process. Recovery mode is disabled and refused with `V342_RECOVERY_DISABLED`; a missed slot waits for the next one.
- Refresh and seal: `scripts/run_v342_sec_refresh.ps1` (12-step SEC orchestration, strict public GET allowlist), `scripts/v342_sec_universe.py` (source-qualified Top20 and per-company states), `scripts/v342_sec_seal.py` (13 core objects plus macro, SHA-256 seal, pointer last). Read-only diagnostic: `scripts/v342_offline_publish_plan.py`.
- State: `<install base>/V342State` (outside the runtime root) holds `put-ledger.json` (reserved before every PUT launch, never refunded; missing or corrupt means zero PUTs) and `publication-enabled.json` (written last by the installer; delete it to contain). Reinstall, rollback and uninstall never reset the day's ledger. Data lives under `data/v342-sec-core` and `data/v342-snapshots`.
- Python processes use `-B`. The only environment seam is the clock (`V342_CLOCK_UTC`).

## Scheduled publication and quota
One trusted Windows task, `InvestorIntelligenceSealedFreshness`, runs hourly (one MSFT_TaskTimeTrigger PT1H, no random delay). The controller publishes only in the UTC 01:00, 09:00 and 17:00 windows; other hourly runs skip safely. A crash consumes the admission and a same-slot repeat cannot publish.

Each cycle writes 16 objects (13 core, macro, seal, pointer) with up to 3 attempts each. Three slots give 48 objects a day; the retry-inclusive worst case is 144 attempts. The ledger cap is 240 (`scripts/v342_put_ledger.py`), the other-products partition is at most 600, and the Cloudflare account ceiling is 950 a day.

**Lock busy.** If the operation lock is held, `-V342SecOnly` prints `V342_SCHEDULED_REFRESH_FAILED phase=LOCK code=V342_OPERATION_LOCK_BUSY pointer_state=NOT_ATTEMPTED` and exits 75 before any cadence or ledger work, so the slot is not spent. Legacy mode keeps `SEALED_REFRESH_SKIPPED` and exit 0. The outer `run_v342_scheduled_publication.ps1` maps any non-zero runner exit to `V342_SCHEDULED_PUBLICATION = FAILED` and exit 1.

## Worker, LINE and options
- Worker: `cloud/src/v213/v342-production-worker.ts`; config template `cloud/wrangler.v342.production.template.toml`. Free-form Q&A, compact Q&A, free relay and activation commit are off.
- LINE access mode is carried from the live configuration (owner and friends); the template does not set it. The Worker serves Top20 and company cards from sealed reports up to 14 hours old (`cloud/src/v213/v342-sec-growth.ts`).
- Scheduled push exists in code (`cloud/src/v213/v342-broadcast.ts`, crons 02/10/18 UTC) but stays disabled by the carried `V21_SCHEDULED_PUSH_ENABLED="false"`. When enabled it checks published state, evidence age, owner pairing and the LINE free policy, dedupes by sealed version and uses the Taipei-local quota date.
- If an options source is missing, stale, unlicensed or unsealed, the options renderer refuses with a verified source/as-of message.

## Installer
`install-v342-runtime.ps1` validates the SHA-256 of every manifest entry and requires `-ExpectedSha256` equal to the package ZIP's hash (no receipt ceremony). It stops if the trusted task is running, promotes a staged directory atomically, keeps the previous version for rollback and preserves mutable data; task registration readback must succeed before completion. `-ValidateOnly` and `-StageOnly` change no registered task or installed runtime. `register-v342-refresh-tasks.ps1` creates the exact trusted hourly task and rolls back on failure.
