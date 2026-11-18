# Workspace maintenance / 工作區精簡

## Authoritative layout and ownership

The single project home is `D:/Investor-Intelligence-LINE-Pi`. Its installed root retains the historical **v2.1.3 package identity**; it is not automatically updated by source changes. The G1 candidate checkout is `_workspace/integ-r4/wt` on `release/v3.4.1`, with tools, dependency caches, temporary fixtures and receipts only under `_workspace/integ-r4/`. That is the executor's entire write boundary.

The accepted baseline checkout `_workspace/integ-r3/wt`, its receipts, independent reviews and `_workspace/deploy-plan-r3` are read-only inputs. Other worktrees, the installed runtime, rollback originals and unrelated projects have different owners. Do not absorb unmerged work or repair another lane without explicit authorization. The master owns promotion of accepted evidence to `_archive/rollout-v330-20261108/` and release artifacts to `_archive/release-v341/`.

`_workspace` and `_archive` remain protected non-runtime trees. Never recursively package or install the project home. Runtime destinations must still pass the product's protected-path, junction and foreign-file checks. Native unit tests may use a temporary unused DOS drive mapped exclusively to their fresh owned TEMP fixture; they verify ownership, keep all physical writes in the executor lane and remove only that mapping at teardown. This test configuration is not a runtime path bypass or a production alias.

## Validation retention

Installer tests preserve their cases and failure receipts (`tests/installer_parse_harness.py`). Set `V213_INSTALLER_TEST_AUDIT_ROOT` to a new path inside the active executor lane, with a short absolute name no longer than 75 characters for the existing deep-copy Windows fixtures. Set TEMP/TMP, profile/cache roots and native module-analysis caches to owned paths. Sanitized complete logs, command exits, source/dependency hashes and classification receipts remain evidence even when a later attempt passes.

Failed receipts are never rewritten into successes. Do not delete first-attempt failures, immutable recorded M4 inputs, historical sealed data, confirmation proofs, original rollback trees or transaction journals as test cleanup. A recovery entry can update current serving proof only after exact readback and must preserve the prior proof byte-for-byte in recovery history.

## Runner and cleanup boundary

All retained runner-dependent workflow jobs are disabled in v3.4.1 source. This does not prove that a runner registration, service, scheduled task or executable has been removed. Actual retirement and workspace minimization are separate operator-authorized post-acceptance steps; no source executor may change those resources merely to match documentation.

Before any later deletion, record exact paths, Git HEAD/tree and dirty state, tracked/untracked inventory, ownership, process references and service/task use without exposing command-line secrets. Refuse symlinks/junctions, unknown ownership, unreadable inventories and ancestor escapes. Preserve unmerged changes and recovery material. Delete only explicitly authorized reproducible artifacts under named roots; never perform drive-wide, mixed-runtime or global TEMP cleanup. Record counts and retained blockers. Deletion is not a performance benchmark.

## Documentation architecture

`AGENTS.md` is the engineering authority; `state/STATUS.md` is the bounded acceptance ledger. `skills/*/SKILL.md` routes work to detailed references, [README](../README.md) identifies the source candidate, and [the index](README.md) links contracts without duplicating mutable version tables. Historical state stays in Git. Source edits do not update installed skills or runtime files; inspect divergence and installation ownership in a separately authorized phase.
