# Release identity and delivery boundary / 交付界線

## Current candidate, historical installation

As of the G1 source task on 2026-11-11, the source candidate is **v3.4.1**, based on the reviewed v3.4.0 integration. It is not a published release or an installed upgrade. [STATUS](../state/STATUS.md) and the exact-source executor/reviewer receipts decide acceptance.

The installed root retains its **historical v2.1.3 package identity**. Do not rewrite that identity to make it appear aligned with a newer checkout. The wire-contract `product_version` stays `2.1.3`; source version, manifest identity, installed bytes and observed serving state must be recorded independently. Historical v2.0.0 direct delivery and v2.1.3 R75 release details remain in Git history, not as current download or Production authority.

## Local-source export is not a qualified release

Only after every mandatory gate passes may the executor use `scripts/export_local_source_checkout.ps1` against the exact clean accepted source. Create its ZIP once and retain its manifest and SPDX SBOM. Hash the ZIP, manifest and SBOM after finalization; do not rebuild, re-zip or edit an artifact after hashing. The local export remains **`release_qualified=false`**. A synthetic package, local test result or branch/tag name cannot substitute for independent release qualification.

The G1 executor may write only to its assigned `integ-r4` workspace. Accepted export artifacts belong in `integ-r4/release-v341/`; the master, not the executor, promotes the exact verified files to `_archive/release-v341/`. Missing or failed gates block packaging, not merely publication.

## Download verification and subsequent authority

Release publication is separate and requires exact-source independent acceptance, master GO/NO-GO and new explicit current-session operator authorization. Only then may release notes advertise attachments. Publish authoritative SHA-256 values for the ZIP, manifest and SBOM in those notes. A recipient must compare all three digests, source commit/tree, version and extracted file inventory before considering installation. The [English README](../README.md) and [繁體中文 README](../README.zh-TW.md) describe this check without inventing an asset URL or hash.

Never include credentials, personal account data, portfolio/watchlist data, raw user logs, model weights, caches, runner state, `.git` history or mixed installed/workspace trees in a distributable export. Public-source inputs are not permission to publish private runtime evidence.

A source export does not authorize Worker deployment, KV writes, real LINE traffic, scheduled-task changes, broker operations or cleanup. Worker source equivalence is first checked by a zero diff; the master separately performs the private bundle-hash comparison. See the [operator runbook](OPERATOR_RUNBOOK.md), [zero-cost policy](ZERO_COST_POLICY.md) and [workspace preservation protocol](WORKSPACE_MAINTENANCE.md).
