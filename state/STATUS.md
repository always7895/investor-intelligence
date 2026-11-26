# Current source and release status / 目前狀態

Rewritten each task; history lives in Git and receipts.

## Source

- Product **v3.4.2** live; **v3.4.3** is a candidate on branch `v3.4.3` (not deployed). v3.4.2: AI-free SEC-core Top20, re-ranked unattended. Branch `v3.4.2` (local, not yet pushed); `main` is still v3.3.0 (merge, tags and releases need an explicit operator ask).
- v3.4.2 (live) package ZIP sha256 `b2ae53369c55893834460c7bd5ae5d487411abe534f93a80a03577fed3fa570f`; the v3.4.3 package hash is in the `SHA256SUMS` next to its ZIP, not in the tree. Installed runtime `%LOCALAPPDATA%/InvestorIntelligence/V213Runtime`; wire `product_version` unchanged.
- Acceptance: master plus independent reviewer on the same snapshot; receipts live outside Git. Earlier candidate status: `git show 38860e7:state/STATUS.md`.

## Live

- v3.4.2 live since 2026-11-26 08:39Z. 24 h soak (three slots) in progress; result goes here when read.
- Task `InvestorIntelligenceSealedFreshness` runs hourly and publishes only at 01/09/17 UTC: 16 KV PUTs per cycle, daily PUT ledger cap 240, KV account ceiling 950/day. The Worker answers reports up to 14 h old.
- LINE: Top20 and company text for the owner and friends (access mode carried from live). Free-form Q&A removed; push disabled. Known gap: option cards, company card and bare ticker are absent (the v3.4.2 seal carries no option blobs).
- Tasks kept: `InvestorDailyBriefing`, `TaifexOptionsEod`. The v3.3.0 runtime is the rollback backup.

## In progress

- **v3.4.3 (candidate; not deployed)** (operator 2026-11-26, v3.4.2 stays live meanwhile): option cards for US, Swedish and HV options (Yahoo US options, Nasdaq Nordic, Alpha Vantage quote fallback, option cards only), company Flex card, bare ticker returns the card. Path: executor, tests, Carbon review, master acceptance, Worker-first deploy.
- **v3.5 restore** (`PLAN-V35-RESTORE-V3`, outside Git): waves W0 (budget and audience gate), W1 (= v3.4.3), W2a (13F, revenue trend, RPO, Flex, reports), W2b (industry rotation), W2c (Serenity/Leopold rule engine, AI-free, point-in-time validated), W3 (prices, consensus, non-US names), W4 (global options, TAIFEX), W5 (optional second source).

## Next action

Owner LINE check after v3.4.3 deploy; operator decision on merge to `main`, tag and release after a clean soak.

Safety: public-only LINE, no IBKR to Worker/LINE/KV, no paid fallback, no secrets or ids in logs, no forced push.
