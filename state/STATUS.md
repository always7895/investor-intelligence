# Current source and release status / 目前狀態

Rewritten each task; history lives in Git and receipts.

## Source

- Product **v3.4.2**: AI-free SEC-core Top20, re-ranked unattended. Branch `v3.4.2`; `main` is still v3.3.0 (merge, tags and releases need an explicit operator ask).
- Package ZIP sha256: see its manifest and SHA256SUMS. Installed runtime `%LOCALAPPDATA%/InvestorIntelligence/V213Runtime`; wire `product_version` unchanged.
- Acceptance: master plus independent reviewer on the same snapshot; receipts live outside Git. Earlier candidate status: `git show 38860e7:state/STATUS.md`.

## Live

- Cutover: planned for 2026-11-26 01:00Z (first slot); the result is recorded here after it.
- Soak (24 h, three slots): recorded here after the cutover.
- Publishes at 01/09/17 UTC, 16 objects per cycle (retry-inclusive up to 48 attempts), daily PUT ledger cap 240, KV account ceiling 950/day. The Worker answers reports up to 14 h old.
- LINE: Top20 and company cards for the owner and friends (access mode carried from live); free-form Q&A removed; scheduled push disabled.
- Tasks kept: `InvestorIntelligenceSealedFreshness` (hourly), `InvestorDailyBriefing`, `TaifexOptionsEod`. The v3.3.0 runtime is the rollback backup.

## Deferred (operator: accept or move to v3.5)

Global options cards; TAIFEX EOD options data; 13F and LITE/MRVL tracking; local-model enrichment.

## Next action

Run the cutover from `RUNBOOK-V342.md`; after a clean soak the operator decides on merge to `main`, tag and release.

Safety: public-only LINE, no IBKR to Worker/LINE/KV, no paid fallback, no secrets or ids in logs, no forced push.
