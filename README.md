# Investor Intelligence

[繁體中文](README.zh-TW.md) · [Documentation](docs/README.md) · [Changelog](CHANGELOG.md) · [Status](state/STATUS.md) · [Go-live runbook](RUNBOOK-V342.md) · [Support](SUPPORT.md)

Privacy-first public-market research shown in LINE. It ranks bottleneck-industry issuers from SEC-filed evidence. It does **not** execute broker trades, expose a private portfolio, guarantee returns or buy paid data when a free source fails.

## Version

**v3.4.2**, AI-free SEC-core Top20, re-ranked unattended; live since 2026-11-26. Live state is recorded only in [STATUS](state/STATUS.md); this README never proves a deployment. The wire-contract `product_version` stays `2.1.3`. v3.4.3 (option cards, company card, bare ticker) is in progress.

## What it does

- A hash-sealed Top20 is published three times a day (01/09/17 UTC, 16 KV writes per cycle, daily cap 240, account ceiling 950).
- LINE (owner and friends): Top20 and company text. Free-form Q&A is removed; scheduled push is disabled. The Worker answers reports up to 14 h old.
- Unsupported facts stay missing, never zero. Serenity is a public research lens and Leopold Aschenbrenner a contextual input, not proof of orders.
- Parts: Python collectors and gates (`scripts/`), Cloudflare Worker (`cloud/`), Windows runtime and go-live kit (`launcher/`, `tools/golive/`).

## Develop

Prerequisites: 64-bit CPython 3.12.10 (locked), Node.js 20 or newer, Git, PowerShell. See [dependency locking](docs/DEPENDENCY_LOCKING.md).

```powershell
$env:PYTHONUTF8 = '1'
python scripts/security_check.py
python scripts/documentation_structure_gate.py
```

Worker: from `cloud/` run `npm ci --ignore-scripts --no-audit --no-fund`, `npm run typecheck`, `npm test`. No command here deploys, registers schedules or sends a real LINE message.

## Install, verify and roll back

Use [RUNBOOK-V342](RUNBOOK-V342.md) and `tools/golive/v342.ps1`. Compare the package ZIP sha256 with the value in the `SHA256SUMS` file published next to the ZIP (a ZIP cannot carry its own hash) using `Get-FileHash -Algorithm SHA256` before any install. `main`, tags and releases change only on an explicit operator request.

## Security and help

LINE is public-input only; IBKR is local read-only and never reaches the Worker, LINE or KV; no owner IDs, account details or credentials are stored. Questions: [SUPPORT](SUPPORT.md); vulnerabilities: [SECURITY](SECURITY.md); contributions: [CONTRIBUTING](CONTRIBUTING.md).
