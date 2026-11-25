# Sealed publication admission and recovery-only contract

This is a v3.4.1 **source-candidate** interface, not authorization to execute it. The [operator runbook](OPERATOR_RUNBOOK.md) defines authority, local validation and live-state boundaries. All G1 tests use synthetic local files and guarded in-memory transport; no remote read/write is an executor acceptance shortcut.

## 1. Explicit rollout allowance

Normal publication is the baseline algorithm. Explicit rollout uses:

```text
sync_sealed_snapshot_kv.py --run-dir <new-sealed-run> --outcome-path <new-outcome-file>
  --require-approved-allowance --approved-allowance <controller-approved-file>
```

Both the scheduled bootstrap and the production-refresh source accept `-RequireApprovedAllowance -ApprovedAllowancePath <file>`. They forward the mode to normal and independent-product sync branches. A missing path does not remove the mode. Supplying a path without the explicit mode is also refused. Do not run these commands during the offline executor task.

An approval is UTF-8 JSON, at most 16 KiB, with no duplicate or unknown keys:

```json
{
  "schema": "publication-allowance-v1",
  "purpose": "ROLLOUT",
  "utc_day": "<UTC calendar date>",
  "valid_from": "<UTC timestamp ending Z or +00:00>",
  "valid_until": "<planned trigger plus 1800+2100+600 seconds>",
  "signed_at": "<controller signing UTC instant>",
  "evidence_observed_at": "<account budget reading UTC instant>",
  "refresh_timeout_seconds": 1800,
  "post_seal_budget_seconds": 2100,
  "margin_seconds": 600,
  "approved_r": 300,
  "account_allowance": 300,
  "partition_allowance": {"ranking": 300, "market": 300}
}
```

The numbers above illustrate the data types, **not an approved budget**. The controller computes the actual values from same-UTC-day account evidence no older than 30 minutes, the actual three-attempt write preview and reserved uses. The governing calculation is `U + R + B + N + A <= 1000`, with `A=150`, `N=R`, and `R=ceil(1.1*max(preview,258))`. The account allowance is the portion explicitly left for this operation after other approved uses; it is not simply the provider's headline daily quota. Each partition allowance is additionally bounded by the existing ranking 400 / market 600 limits.

The rollout `valid_from` is the **planned scheduled trigger**, and `valid_until` must equal that trigger plus `refresh_timeout_seconds + post_seal_budget_seconds + margin_seconds`. The refresh and post-seal durations are individually 1–3,600 seconds, margin 0–1,800 seconds, and the entire window is **at most 7,200 seconds (two hours)**. Both endpoints and the `signed_at` / `evidence_observed_at` stamps must be on `utc_day`. The window must be entirely outside the UTC 23:45–00:30 blackout: start at or after 00:30 and end at or before 23:45. The controller checks evidence age **at signing**, `0 <= signed_at - evidence_observed_at <= 1,800 seconds`, separately from the later run. Neither a 30-minute-old signing receipt nor a short execution window is allowed to abort a legitimate run at trigger+28–35 minutes. **Loading and reserving** must occur within the execution window; an early attempt refuses without consuming the one-use digest. Counts must be JSON integers, not booleans. R must be positive and no greater than 1,000. A rollout may optionally include **both** `objects_sha256` and `pointer_sha256` to bind a previously known seal; a single digest field is invalid. Without them, a pre-signed budget/window can admit the next newly generated seal, and its actual exact bytes are pinned in the consumption receipt before any write. Recovery always requires both digests.

After normal eligibility and immutable-object validation, the consumer computes the actual whole plan including every permitted retry. Before the first PUT, the whole plan must fit R, the account allowance, both approved partition allowances and both existing durable ledgers. It creates an exclusive, fsynced one-use marker under the publication ledger's `approved-allowances/` directory, keyed by the approval document's content SHA-256. The marker binds actual object/pointer file hashes and full per-partition reservations. Renaming or copying the same approval cannot create another allowance.

After a successful reserve, every PUT/retry rechecks the **UTC day** (but not the elapsed wall-clock execution window), approval and target hashes, consumption receipt, remaining authorized per-product plan and durable partition reservation. The execution cutoff applies to **load and reserve only**; an admitted multi-PUT publication is never cut off merely because 75 minutes elapsed while retaining its same-day immutable plan. A failed or interrupted operation does not refund reservations or delete the marker. Cross-day rollover does not renew the approved account allowance. A new controller decision is required; edit/reuse of consumed evidence is not a retry procedure.

The outcome uses the existing wire error category `WRITE_BUDGET_UNAVAILABLE` with a fixed `admission_reason`, and explicit rollout adds `publication_mode=ROLLOUT`. Missing argument/file, unreadable evidence, invalid schema, expired/future/wrong-day windows, target mismatch and account/R/ranking/market shortages all refuse before any PUT. A mid-operation refusal stops further writes and preserves the already incurred reservation. The legacy whole-run watchdog refuses a rollout outcome instead of restarting it in normal mode. Normal-mode outcomes and eligibility remain unchanged.

## 2. Recovery-only target and preview

Normal anti-regression stays enabled. Never make an old ranking publishable by changing its clock, deleting confirmation state, using the normal sync entry or modifying the producer's comparison logic. The legacy manual `rollback_sealed_snapshot.py --apply` is **forbidden during rollout** unless explicitly invoked with `--rollout-mode --approved-allowance <fresh RECOVERY file>`. Rollout mode refuses before any pointer PUT if the allowance is missing, wrong-purpose, expired or insufficient; the pointer-only operation is allowed just one approved B/partition write. Plain manual mode remains unchanged outside rollout but is **not** a rollout escape route. Prefer the dedicated full-object recover entry with fresh quiescence and operator approval for an actual rollout restoration.

The separate offline preview is:

```text
recover_confirmed_sealed_snapshot.py --preview --target-run-dir <named-previous-run>
  --confirmation-receipt <preserved-previous-confirmation>
  --outcome-path <new-preview-file>
```

It requires the original exact `objects.json` and `pointer.raw.json`, the historical schema-1 confirmation whose run and digests match those files, and a fully valid sealed ranking. All declared members, blob digests and eager core objects must validate. The preview performs no remote call and does not update confirmation state.

The implementation restores every sealed object, including inherited core and old lazy blobs; it never reduces recovery cost from an assumed TTL or local reuse ledger. Its worst-case reserve is:

**B = 3 × number of sealed objects + 1 pointer PUT.**

The pointer has a one-attempt ceiling, deliberately excluding an automatic retry after an uncertain pointer result. The preview returns B, the complete per-partition reservations, target/confirmation hashes and an aggregate source fingerprint of the recovery, allowance, sync, budget, product, confirmation and operation-lock implementations. The controller uses the **actual named target's preview**, not a fixed example object count, in the account inequality. Recovery readbacks are not PUTs.

## 3. Approved recovery execution

Execution requires all of these explicit operands:

```text
recover_confirmed_sealed_snapshot.py --execute --target-run-dir <named-previous-run>
  --confirmation-receipt <preserved-previous-confirmation>
  --approval <recovery-approval-file> --approval-sha256 <approved-file-digest>
  --quiescence-receipt <refreshable-fresh-proof> --approved-allowance <recovery-budget-file>
  --outcome-path <new-outcome-file>
```

The recovery approval has exactly these fields:

| Field | Required meaning |
|---|---|
| `schema` | `sealed-recovery-approval-v1` |
| `operator_authorized` | Literal JSON `true`, from the explicit operator-approved control record |
| `classification` | `CONFIRMED_NEW_INCORRECT`; UNKNOWN is never sufficient |
| `target_run`, `forward_run` | Exact distinct sealed run names; the target is the preserved previous confirmation |
| `remote_preimage_sha256` | Exact current forward-pointer body hash observed and classified by the controller |
| `target_confirmation_sha256` | Exact preserved target-confirmation file hash |
| `allowance_sha256` | Exact approved one-use budget-file hash; quiescence intentionally has NO pinned digest |
| `source_fingerprint_sha256` | Exact aggregate code fingerprint returned by the preview |
| `utc_day`, `valid_from`, `valid_until` | Same UTC day and at most a 30-minute approval window |

The separately supplied `--approval-sha256` pins the complete approval file. Approval files are operator-controlled local evidence, not cryptographic proof of provider state; protect their write ownership and record the author's decision outside public logs. The executable never manufactures that decision from an unverified local receipt.

Quiescence has exactly `schema=sealed-recovery-quiescence-v1`, `writer_tasks_disabled=true`, integer `running_writers=0`, integer `unclassified_processes=0`, `observed_at` and `valid_until`. Its interval must be positive and at most 300 seconds, with `observed_at <= now < valid_until`. The controller must cover all relevant writers and Windows sessions. The entry acquires the publisher's session-scoped operation mutex, refuses a busy or abandoned lock, checks a **fresh independent quiescence receipt at preflight before remote I/O**, and checks it **again directly before the pointer PUT**. The receipt can be replaced by a newly controller-checked schema/recency-valid receipt at the same path during a long run; its digest is deliberately **not pinned to the recovery approval**. The approval file itself remains hash-pinned and its 30-minute same-day window is checked for every object launch and at the pointer fence. The quiescence receipt's own maximum 300 seconds is a recency bound per observation, not the wall-clock limit on the entire serial run. That local mutex alone is **not** proof that other sessions or unknown remote writers are absent.

The recovery allowance uses `publication-allowance-v1`, `purpose=RECOVERY`, `approved_b` instead of `approved_r`, and mandatory exact object and pointer SHA-256 fields. Other day/window/account/partition and one-use rules are identical. Wrong target, wrong preimage, unknown classification, stale/non-quiescent control evidence, code mismatch or a short account/B/partition budget refuses before any PUT.

## 4. Pointer-last and failure semantics

Under the lock and approved control evidence, read the remote forward pointer twice and require the exact approved preimage and newer forward run. Reserve the whole recovery plan. Preserve the previous current-confirmation and pending-marker bytes, plus the target confirmation, in a new `.recovery-history/<approval-digest>/` directory; no original confirmation is deleted to bypass eligibility.

Upload the original object bodies with bounded retries, read back every member, and recheck the forward preimage. Only then mark the pointer pending and make **one** pointer-last PUT. Read back the pointer, every sealed member and a stable pointer again. Only exact success permits refreshing current serving confirmation to the restored old run; historical data/report/pointer timestamps remain unchanged. Archive the resulting confirmation as well.

An attempted pointer without confirmed readback remains `ATTEMPTED_UNCONFIRMED`, retains the pending marker and leaves the old current-confirmation bytes unchanged. No automatic pointer retry, second recovery, fabricated success, confirmation deletion or timestamp refresh follows. Keep writers contained and classify actual remote state again. An object failure before pointer promotion also stops; spent reservations remain spent. If the proof becomes stale/non-quiescent after object uploads but before the pointer, the outcome says `status=NEEDS_RECLASSIFY`, `next_action=CONTAIN_AND_RECLASSIFY`, `pointer_state=NOT_ATTEMPTED`; it reports the actual object PUT attempts and the full nonrefundable partition reservation, and never attempts the pointer. A new invocation needs a separately approved decision and fresh evidence, not removal of the consumed marker.

**Serial wall-time accounting.** With `n` sealed objects, the worst-case **CLI launch count** is `3n` object PUT attempts, `2n` object GET readbacks, five pointer GETs and one pointer PUT: `L(n) = 5n + 6`. With measured worst-case single-call duration `t_cli,max`, retry delays `d1` and `d2`, and local staging/validation cost `t_local(n)`, the conservative wall-time estimate is `T(n) <= (5n+6)*t_cli,max + n*(d1+d2) + t_local(n)`. The outcome records **measured** `wall_elapsed_seconds` and `object_count` for each offline rehearsal; preview records the object count and launch ceiling. Synthetic transport cannot establish live `t_cli,max` or a production worst-case bound: the master must measure the real named-target rehearsal and verify it fits the **approval window** before GO. Never treat a 300-second proof as the run's time budget.

## 5. Offline acceptance evidence

`tests.test_publication_allowance` drives the real plan/reservation/retry path through a guarded in-memory transport. It covers each refusal independently, account/R shortage despite partition room, durable consumption, normal mode, expiration/day changes and post-approval mutation. `tests.test_rollout_approval_wiring` checks both native PowerShell shells and fake child parameter forwarding. `tests.test_sealed_sync_retry` verifies that a failed rollout cannot be downgraded to normal retry.

`tests.test_recover_confirmed_sealed_snapshot` checks exact successful restoration and B, wrong target/preimage, short budgets, quiescence/authorization/source guards, pre-pointer and post-pointer failures, one-attempt pointer uncertainty, history preservation and unchanged normal anti-regression. These are offline mechanism tests; they do not prove live quiescence, account usage, serving state or operator release approval.
