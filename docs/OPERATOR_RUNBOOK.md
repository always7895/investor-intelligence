Superseded for v3.4.2 by RUNBOOK-V342.md (repository root).

# Operator runbook — v3.4.1 candidate

## 1. Authority and observed-state boundaries

Authority first: an independent reviewer evaluates the exact source snapshot; the master issues GO/NO-GO; the operator then grants new explicit current-session authorization for the named live phase. A historical model label, an executor receipt or a previous approval is not current authority.

This runbook describes the 2026-11-11 source candidate, not a fresh live readback or a deployment authorization. The installed root keeps its historical **v2.1.3 package identity**, while the Worker wire `product_version` remains `2.1.3`. Source acceptance, package qualification, installed bytes and live serving state are separate. See [STATUS](../state/STATUS.md) for current blockers; a historical observation cannot reopen a paused rollout.

Every Production phase needs new explicit current-session operator authorization naming the exact accepted snapshot, scope and stopping conditions. Keep raw credentials, account identifiers, hostnames and user names out of logs and public evidence. LINE remains public-input-only; IBKR is local read-only, never shared through Worker/LINE/KV. No paid fallback, broker write or second model server is implied.

## 2. Local validation after runner retirement

All retained workflow jobs are manual-only and unconditionally disabled before runner assignment. They preserve historical reviewed commands, not live CI evidence. GitHub-hosted fallback is forbidden. Actual runner/service deregistration is a separate authorized step after acceptance; this source task does not perform it.

Use one clean candidate commit/tree and the explicitly selected hash-locked `PROJECT_PYTHON`. Keep every durable audit, profile and dependency-cache artifact under the executor lane. For native gate subprocesses, use a dedicated short **TEMP/TMP outside the literal `_workspace` path**; the native product guard checks path text, not only physical volume/inode identity, and a `subst` alias may hide a protected path name. Never rely on aliasing to make a production-guard violation acceptable. The test-only `RuntimeTemporaryDirectory` still supports old protected TEMP settings but must remove its **owned** drive mapping on context/finally and on graceful interpreter exit via `atexit`, and must never unmap a drive whose ownership has changed. Native installer audit roots must satisfy the documented short-path budget. For G1, complete sanitized logs and command/source/dependency receipts live under `_workspace/integ-r4/evidence/`; `REPORT-G1.txt` binds their final verdict. The master promotes accepted evidence to `_archive/rollout-v330-20261108/` without rewriting failed attempts.

From the clean source checkout, the mandatory local commands include:

```powershell
& $env:PROJECT_PYTHON -B scripts/security_check.py
& $env:PROJECT_PYTHON -B scripts/documentation_boundary_gate.py
& $env:PROJECT_PYTHON -B scripts/documentation_structure_gate.py
& $env:PROJECT_PYTHON -B scripts/workflow_supply_chain_gate.py
& $env:PROJECT_PYTHON -B -m unittest discover -s tests -p 'test_*.py'
```

From `cloud/`, run `npm ci --ignore-scripts --offline --no-audit --no-fund` using the owned pre-populated cache, then `npm run typecheck` and `npm test`. A missing offline dependency is a gate failure, not permission for an unpinned install. Run the three native PowerShell orchestration/backend/suppression tests, installer/coordinator modules and the repaired/bootstrap/admission/recovery modules specified by the binding task. Replay both frozen M4 recording sets and compare all seven output hashes with the accepted Stage 1G receipts. Full discovery must complete and be classified against the fixed 26-entry baseline; reduced failures do not mean acceptance.

The executor checks a zero Worker-source/config/lock diff and never runs the provider CLI. Only the master performs the private dry-run bundle comparison. No test command is authorization for a real remote read/write or scheduled-task action.

## 3. Rollout admission is an explicit mode

The future **SealedFreshness scheduled-task action** must invoke the bootstrap via `powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File <runtime>\scripts\ScheduledCollectorBootstrap.ps1`, followed by the exact captured `-Python`, `-RuntimeRoot`, `-SnapshotRoot` and other preserved options. The bootstrap now refuses a host process without the exact `-NonInteractive` argv token before it can start any child. Native offline tests verify both the accepted and rejected cases; no installed task was queried, created, edited or run. Any existing action that omits this flag requires a separately approved controller change preserving the rest of the captured action; this source task does not perform that change.

`ScheduledCollectorBootstrap.ps1` requires an existing absolute interpreter, runtime root and explicit `SnapshotRoot`. It exports `PROJECT_PYTHON` to the child. The runtime entry forwards `-RequireApprovedAllowance -ApprovedAllowancePath <approved-file>` to both normal and independent-product sync branches. Missing or unreadable evidence must refuse, never drop the switch. The sync consumer's corresponding flags are `--require-approved-allowance --approved-allowance <approved-file>`.

Normal mode remains the baseline algorithm. **Every single rollout-mode run**, including the first natural :12 run and each of the two observation runs, needs a **new, freshly written, one-use** controller-approved file; the fixed task-action file path does not make a consumed digest reusable. The budget reading must be no more than 30 minutes old **at signing**, which is distinct from the execution window. The execution window begins at the planned trigger and ends at trigger + RefreshTimeoutSeconds + PostSealBudgetSeconds + margin, entirely on the same UTC day, entirely outside 23:45–00:30Z, with a strict two-hour maximum. Both load and reserve must be in that window; later individual PUTs check UTC-day and immutable-reservation constraints, not elapsed window expiry. Actual retry-inclusive plan counts must fit R. Actual retry-inclusive plan counts must fit R, the account allowance, each approved partition allowance and both existing durable ledgers before any PUT. Recheck every launch, including retries; no cross-day renewal or reservation refund. A failed rollout cannot enter the old normal-mode watchdog retry. A new decision is required.

Before each natural scheduled :12 run the controller must atomically replace the fixed approved allowance **path** with a NEW content digest, new same-day observed account evidence and a newly signed one-use approval. This applies to the first natural publication **and both subsequent observation publications**; do not confuse a constant task-action path with authority to reuse a consumed document. If that fresh approval cannot be placed before the planned trigger, leave the writer disabled (NO-GO); never remove `--require-approved-allowance` or silently call normal publication. After observation and the explicit B-release receipt the controller can separately authorize normal schedule behavior. The local-only machine preseal does not accept any allowance parameters; each actual sync branch (primary and independent product) retains both explicit controls.

The master verifies account evidence age, stopped/unknown writers, `U + R + B + N + A <= 1000`, `A=150`, `N=R`, and `R=ceil(1.1*max(actual three-attempt preview,258))`. Ranking/market limits remain 400/600. The approved account allowance must exclude all other reserved uses; this file is not a substitute for account-wide evidence. See [the admission and recovery contract](SEALED_PUBLICATION_ADMISSION.md) for exact schemas, safety checks and test coverage.

## 4. Quiescence, first writes and recovery

Before an authorized first write, the master captures the actual task/service/process states and confirms disabled writers, no running or unclassified writers, rollback runtime and immutable prior serving proof. Task action edits must preserve explicit SnapshotRoot and all production options. Restoration of task/service states follows the captured journal, not a hard-coded recreation command. This runbook does not authorize creating, disabling, starting or deleting a task.

Unknown pointer or serving state means containment and classification only. A confirmed-old state does not require republishing. A confirmed-new incorrect state may use the separately reviewed recovery-only entry **only** with an exact named previous confirmation, approved remote preimage, two independently refreshed quiescence checks (preflight and immediately before pointer), code fingerprint and a one-use recovery allowance. The short quiescence receipt is NOT hash-pinned across the entire serial run; the separate operator approval window still bounds the run. Do not delete a confirmation record, restamp data, or relax normal anti-regression checks to make old data eligible. In particular, `rollback_sealed_snapshot.py --apply` (the legacy pointer-only manual tool) is **prohibited during rollout** unless explicitly supplied a newly issued one-use `purpose=RECOVERY` allowance and `--rollout-mode`. This legacy tool is not a substitute for the dedicated full-object recovery fence, remote preimage classification or operator authorization.

The recovery preview is offline. It calculates **B = 3 × every sealed object + 1 pointer attempt** and its partition reservations, ignoring reuse assumptions. It also exposes `5n+6` worst-case CLI launches for `n` objects; each offline outcome measures wall elapsed time, while an actual CLI timing upper bound is a separate GO prerequisite. Execution uploads/verifies all exact old objects, rechecks the forward preimage, then makes a single pointer-last attempt. It verifies pointer, all members and a stable pointer again before refreshing current confirmation. Preserve the previous confirmation and pending-marker bytes in recovery history. A failed or ambiguous pointer launch is not retried automatically; keep writers contained and obtain a new classification.

### Authorized post-action read-only validation

- Full post-action validation is a separately authorized operator/master phase, not part of this offline G1 executor task. Use `fetch_live_public_snapshot.py` only for the approved read-only live capture, then `stage_sealed_replay.py` for offline validation of that captured snapshot. Verify every declared member, the exact pointer and seals, freshness, provenance and the actual run's object count. These tools do not authorize publication: never run `sync_sealed_snapshot_kv.py` as a verification command; never apply rollback merely to obtain a validation result. Preserve the exact readback and replay receipts with the source identity and observation time.

Escalation: any unconfirmed/mismatching pointer, member, seal or source identity requires containment and master classification. Do not invent a successful serving state, retry a pointer automatically, republish an old run through the normal path or expand the authorization from readback to writes.

## 5. Package, download and post-acceptance work

Only an all-pass candidate may enter export/ZIP/manifest/SBOM creation. A source export remains `release_qualified=false`. Hash the finalized three assets once, record the source commit/tree, and never rebuild after hashing. The master promotes accepted assets and publishes authoritative digests in release notes only after separate publication approval. [Delivery boundaries](FORMAL_PRIVATE_RELEASE.md) and the READMEs describe recipient verification; no current candidate asset is presumed available.

Independent review, master source/bundle decisions, operator rollout approval and post-deploy readback are distinct gates. Retain the preflight journal, original runtime, sealed confirmations and failed receipts until explicit post-acceptance retention/cleanup approval. Follow [workspace maintenance](WORKSPACE_MAINTENANCE.md); never repair installed metadata or remove runner files simply to make a source report appear complete.
