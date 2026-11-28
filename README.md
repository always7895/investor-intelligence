# Investor Intelligence

[Changelog](CHANGELOG.md) · [Status](state/STATUS.md) · [Go-live runbook](RUNBOOK-V342.md) · [Security](SECURITY.md) · [Agent rules](AGENTS.md)

Privacy-first public-market research shown in LINE. It ranks bottleneck-industry issuers from SEC-filed evidence. It does **not** execute broker trades, expose a private portfolio, guarantee returns or buy paid data when a free source fails.

## Version

**v3.5.0**, AI-free SEC-core Top20, re-ranked unattended. Live state is recorded only in [STATUS](state/STATUS.md); this README never proves a deployment. The wire-contract `product_version` stays `2.1.3`.

## What it does

- A hash-sealed Top20 is published three times a day (01/09/17 UTC, 16 KV writes per cycle, daily cap 240, account ceiling 950).
- LINE (owner and friends): Top20 and company text. Free-form Q&A is removed; scheduled push is disabled. The Worker answers reports up to 14 h old.
- Unsupported facts stay missing, never zero. Serenity is a public research lens and Leopold Aschenbrenner a contextual input, not proof of orders.
- Parts: Python collectors and gates (`scripts/`), Cloudflare Worker (`cloud/`), Windows runtime and go-live kit (`launcher/`, `tools/golive/`).

## Develop

Prerequisites: 64-bit CPython 3.12.10 (locked), Node.js 20 or newer, Git, PowerShell. Dependencies are hash-locked (`requirements-ci.txt`, `cloud/package-lock.json`).

```powershell
$env:PYTHONUTF8 = '1'
python scripts/security_check.py
python scripts/documentation_structure_gate.py
```

Worker: from `cloud/` run `npm ci --ignore-scripts --no-audit --no-fund`, `npm run typecheck`, `npm test`. No command here deploys, registers schedules or sends a real LINE message.

## Install, verify and roll back

Use [RUNBOOK-V342](RUNBOOK-V342.md) and `tools/golive/v342.ps1`. Compare the package ZIP sha256 with the value in the `SHA256SUMS` file published next to the ZIP (a ZIP cannot carry its own hash) using `Get-FileHash -Algorithm SHA256` before any install. `main`, tags and releases change only on an explicit operator request.

## Security and help

LINE is public-input only; IBKR is local read-only and never reaches the Worker, LINE or KV; no owner IDs, account details or credentials are stored. Vulnerabilities and the normative boundary markers: [SECURITY](SECURITY.md).

## Methodology attribution

A **Source view** is a dated summary of what the named source published (never an invented quote or rule). A **System operationalization** is a rule this project wrote (thresholds, gates, weights) and is labelled "not a verbatim rule or recommendation from Serenity or Leopold Aschenbrenner". A **User preference overlay** (a holding period of at least two years) is the owner's preference, computed after the research score, and never changes it.

## Documentation index

Every Markdown file is linked here (`scripts/documentation_structure_gate.py`): [AGENTS](AGENTS.md) · [CLAUDE](CLAUDE.md) · [CHANGELOG](CHANGELOG.md) · [SECURITY](SECURITY.md) · [RUNBOOK-V342](RUNBOOK-V342.md) · [STATUS](state/STATUS.md) · [public options provider rights review](docs/PUBLIC_OPTIONS_PROVIDER_RIGHTS_REVIEW.md) · [options source review](docs/OPTIONS_SOURCE_REVIEW.md) · [current status pointer](docs/CURRENT_STATUS_BILINGUAL.md) · [TSEM research note](docs/research/TSEM-20260909.md) · skills: [Serenity research](skills/serenity-public-research/SKILL.md) ([Aschenbrenner context](skills/serenity-public-research/references/ASCHENBRENNER_CONTEXT.md), [cross validation](skills/serenity-public-research/references/CROSS_VALIDATION.md), [research method](skills/serenity-public-research/references/RESEARCH_METHOD.md), [Serenity logic](skills/serenity-public-research/references/SERENITY_LOGIC.md)), [Aschenbrenner infra](skills/aschenbrenner-infra.md), [Serenity bottleneck](skills/serenity-bottleneck.md), [user long-term overlay](skills/user-long-term-overlay.md).
