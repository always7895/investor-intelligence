# Investor Intelligence

[RUNBOOK](RUNBOOK.md) (install and operate) · [STATUS](state/STATUS.md) (live receipt) · [SECURITY](SECURITY.md) (boundaries)

## What it is

Privacy-first public-market research shown in LINE. It screens global equities and SEC-filed evidence daily under strict Serenity growth standards, seals the Top20 three times a day (01/09/17 UTC), and a Cloudflare Worker answers LINE from that sealed data. It runs without an AI model.

## What it is not

It does not execute broker trades, expose a private portfolio, give target prices or score forecasts, guarantee returns, or buy paid data when a free source fails.

## Hard rules

- LINE is public-input only. IBKR is local read-only and never reaches the Worker, LINE or KV. No owner IDs, account details or credentials are stored.
- Unsupported facts stay missing, never zero. Serenity is a public research lens and Leopold Aschenbrenner a contextual input, not proof of orders.
- Production work (KV, schedules, deploys, real LINE messages) needs explicit operator authorization. This README never proves a deployment.

## Develop

Python 3.12 (hash-locked `requirements-ci.txt`), Node 20 or newer, Git, PowerShell. `python scripts/security_check.py`, `python scripts/documentation_structure_gate.py`; Worker: from `cloud/` run `npm ci --ignore-scripts --no-audit --no-fund`, `npm run typecheck`, `npm test`. None of these deploys, registers schedules or sends a LINE message.

## Methodology attribution

A **Source view** is a dated summary of what the named source published (never an invented quote or rule). A **System operationalization** is a rule this project wrote (thresholds, gates, weights) and is labelled "not a verbatim rule or recommendation from Serenity or Leopold Aschenbrenner". A **User preference overlay** (a holding period of at least two years) is the owner's preference, applied after the research ranking, and never changes it.

## Documents

Every Markdown file is linked here (`scripts/documentation_structure_gate.py`): [AGENTS](AGENTS.md) · [CLAUDE](CLAUDE.md) · [CHANGELOG](CHANGELOG.md) · [formal invariants proof](reports/V400-FORMAL-INVARIANTS-PROOF.md) · [v5.0 Top1 Serenity master plan](reports/V500-TOP1-SERENITY-MASTER-PLAN.md) · [status pointer](docs/CURRENT_STATUS_BILINGUAL.md) · [options source review](docs/OPTIONS_SOURCE_REVIEW.md) · [public options provider rights review](docs/PUBLIC_OPTIONS_PROVIDER_RIGHTS_REVIEW.md) · [TSEM research note](docs/research/TSEM-20260909.md) · skills: [Serenity research](skills/serenity-public-research/SKILL.md) ([Aschenbrenner context](skills/serenity-public-research/references/ASCHENBRENNER_CONTEXT.md), [cross validation](skills/serenity-public-research/references/CROSS_VALIDATION.md), [research method](skills/serenity-public-research/references/RESEARCH_METHOD.md), [Serenity logic](skills/serenity-public-research/references/SERENITY_LOGIC.md)), [Aschenbrenner infra](skills/aschenbrenner-infra.md), [Serenity bottleneck](skills/serenity-bottleneck.md), [user long-term overlay](skills/user-long-term-overlay.md).
