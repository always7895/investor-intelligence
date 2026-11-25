# Changelog / 更新紀錄

Changes here describe source history, not installed, downloadable or Production equivalence. [STATUS](state/STATUS.md) is the current acceptance ledger.

## v3.4.2 — SEC-core, AI-free (cutover planned 2026-11-26; result in STATUS)

- Top20 is the SEC accession-bound 13-layer Serenity/Leopold/bottleneck screen, re-ranked unattended with no AI or local model. NO_QUOTE (no approved prices), Sweden PAUSED and guidance NOT_VERIFIED are explicit states, not zeroes.
- Publication at UTC 01/09/17 only: 16 objects per cycle (13 core, macro, seal, pointer last, readback; up to 3 attempts each), a UTC-day PUT ledger (cap 240) and an enable file; the hourly task `InvestorIntelligenceSealedFreshness` skips safely outside the slots; a busy operation lock exits 75 with one `V342_SCHEDULED_REFRESH_FAILED` line and spends no slot. A busy operation lock in scheduled mode exits 75 with one `V342_SCHEDULED_REFRESH_FAILED` line and spends no slot. KV account ceiling 950/day.
- LINE: Top20 and company cards for the owner and friends; free-form Q&A removed; scheduled push stays disabled. The Worker serves reports up to 14 h old.
- Go-live kit: `tools/golive/v342.ps1` (Quiesce, Install, Verify, Rollback, Uninstall, Contain), `RUNBOOK-V342.md`, `kv_snapshot.py`, `render_worker_config.py`, harness `tests/golive`.
- Package sha256: see its manifest and SHA256SUMS. Deferred to v3.5: global options cards, TAIFEX EOD options, 13F and LITE/MRVL tracking, local-model enrichment.

## v3.4.1 and v3.4.0 — folded into v3.4.2

- v3.4.1 (G1 candidate) and v3.4.0 (Stage 2 integrated candidate) were never released on their own; their changes shipped in v3.4.2. See Git history for details.

## v3.3.0 — historical source release

- See the immutable Git history and release receipts for source changes and acceptance in their original contexts.
- The 2026-11-09 read-only release-lane check found no attached GitHub assets for v3.3.0. Treat ZIP/download claims as unverified until release attachments, digests, manifest and post-download evidence pass.
- Old authorizations and old deployment versions do not authorize another all-friends rollout.

Do not use this page as a substitute for fixed-source tests, reviewer acceptance, signed release metadata or current operator permission.
