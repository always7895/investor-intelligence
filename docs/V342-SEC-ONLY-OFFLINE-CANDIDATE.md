# Investor Intelligence 3.4.2 — B37 installed SEC-only runtime

## Product and evidence
The 3.4.2 core is the original 13-layer Serenity/Leopold/bottleneck
growth-screening method with SEC accession-bound annual revenue evidence.
This build is a **release candidate**, not an observed production deployment.
Annual filing dates, source acquisition dates and the seal publication clock
are independent. NO_QUOTE (no approved market prices), Sweden PAUSED and
guidance NOT_VERIFIED are explicit, not zeroes or predictive targets.
Original frozen B8.2 options-card code/data remain byte-identical. Global
options coverage expansion is separately tracked under later goal 9.

## Installed runtime
- Default root: %LOCALAPPDATA%/InvestorIntelligence/V213Runtime.
- Trusted installed outer scheduler:
  scripts/run_v342_scheduled_publication.ps1 (normal, NOT -PreflightOnly).
- Original OS-bound protection and run identity:
  scripts/run_production_sealed_refresh.ps1 -V342SecOnly -RequireApprovedAllowance.
- Installed SEC-only controller:
  scripts/v342_cycle.py (validates signed account allowance, runtime source,
  durable cadence, original seal plan, source age, original signed sync/readback).
- Original B8.2 12-step orchestration with strict public GET allowlist:
  scripts/run_v342_sec_refresh.ps1.
- Source-qualified Top20 and per-company original cohort states:
  scripts/v342_sec_universe.py.
- Original 13-core+macro SHA-256 seal/pointer:
  scripts/v342_sec_seal.py.
- Original signed sync: scripts/sync_sealed_snapshot_kv.py, invoked in-process
  by v342_cycle.py to preserve original wrapper PID binding.
- Read-only diagnostic: scripts/v342_offline_publish_plan.py.

New input/output state lives under data/v342-sec-core and data/v342-snapshots.
The installed bundle has no dependency on scratch-B35/B36/B37 directory names.
Python processes use -B. The production wrapper refuses to run unless the
original approved ROLLOUT allowance exists and matches the account-wide
950/day cap plus exact Task Scheduler/OS launch proof.

## Scheduled publication and quota
The **one** trusted Windows task name remains
InvestorIntelligenceSealedFreshness, now with the 3.4.2 wrapper as its action.
The required OS trigger is hourly, one MSFT_TaskTimeTrigger PT1H, no random
delay, offset-aware StartBoundary. The installed Python controller permits a
PUT publication ONLY once per UTC 01:00, 09:00, 17:00 window, plus no more
than two separately approved nonrefundable recovery admissions/day. The
hourly invocation outside those windows returns a safe SKIP. No stale or
invalid file can reset the ledger, a crash consumes the admission, and a
same-slot repeat cannot publish.

Original sealed writer: 13 core objects + one macro + one seal + final pointer
= 16 objects; retry-inclusive <=3 attempts each = 48/write cycle.
Three normal slots + two approved recovery slots = 5 cycles x 48 = 240
ranking attempts/day; unchanged original other-products partition <=600,
so combined conservative partition max <=840 and margin to 950 >=110.
The original 400 ranking cap, 600 other partition, native signed allowance,
daily AccountPutCap, O_EXCL reservation and readback gate are unchanged.
The actual go-live-day U/R/B/N/A signed account evidence and Master release
acceptance are separate mandatory prerequisites; this code does not create
or simulate live signatures for deployment.

## Worker, LINE and options
Source entry: cloud/src/v213/v342-production-worker.ts.
Cloudflare config: cloud/wrangler.v342.production.template.toml, which is
NOT deployed by this executor. owner_only, general/freeform QA OFF, free relay
OFF, no gateway calls. The actual B37 sealed SEC report has published=true,
qualification=SEC_ACC_BOUND_SOURCE_QUALIFIED, records=ranks and is bound to
the original v213 SHA-verified seal/pointer. No offline-preview flag is
needed. The LINE owner broadcast checks published state, evidence age, owner
pairing, existing LINE free policy and DO dedupe, and preserves the runtime
V21_SCHEDULED_PUSH_ENABLED toggle. Its Cloudflare crons are UTC 02/10/18,
one hour after the three publication windows. LINE Taipei-local quota date is
used, not a naive UTC calendar date. A repeated run/same sealed version
does not send twice; ambiguity stays uncertain, not silently retried.
If an options source is missing, stale, unlicensed or unsealed, the original
B8.2 options renderer stays behind a verified source/as-of refusal.

## Installer and accepted-source boundary
install-v342-runtime.ps1 validates the exact SHA256 of every manifest entry.
The real install requires a separately issued Master HMAC-approved package
receipt tied to the exact manifest and ZIP, with an expiring approval window.
A same-parent staged atomic directory promotion retains a previous version
for rollback and preserves old mutable data; trusted task registration
readback must succeed before declaring completion. In -ValidateOnly and
-StageOnly mode, no registered task or installed runtime is changed by the
installer. E25 executor uses disposable B37 roots only.

register-v342-refresh-tasks.ps1 creates the exact trusted hourly OS task
definition and rolls back schedule registration on failure. Under
-ValidateOnly, it constructs and validates the definition without calling
Register-ScheduledTask, Disable-ScheduledTask or any live operation.

## Offline acceptance proof
B37 receipts include the exact original 12-step SEC historical-replay success,
two distinct original SEC ranking results, full v213 local SHA seal,
signed-allowance/partition/account-cap execution through a local KV transport
emulator and two pointer-last readback-confirmed versions. A separate local
Worker test reads both resulting verified sealed snapshots, renders Top20 and
a company, and exercises the original LINE free quota/owner/DO-dedupe gates
through a mock sink: one send per new version, none on repeat, zero real LINE
calls. Synthetic test OS proof and approved allowance are explicitly marked
**test-only**, not credentials or proof of a live registered Windows task.
Production go-live remains subject to independent review, Master acceptance,
the exact signed account-day ledger and approved installation.
