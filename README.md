# Investor Intelligence

[繁體中文](README.zh-TW.md) · [Documentation](docs/README.md) · [Changelog](CHANGELOG.md) · [Status](state/STATUS.md) · [Support](SUPPORT.md)

Privacy-first public-market research shown in LINE. It ranks bottleneck-industry issuers from SEC-filed evidence. It does **not** execute broker trades, expose a private portfolio, guarantee returns or buy paid data when a free source fails.

## Version

**v3.4.2**, AI-free SEC-core Top20, re-ranked unattended. Live deployment state is recorded in [STATUS](state/STATUS.md) of the repository; this README never proves a deployment. The wire-contract `product_version` stays `2.1.3`.

## What it does

- A hash-sealed Top20 is published three times a day (01/09/17 UTC, 16 objects per cycle, ledger cap 240 attempts a day, account ceiling 950).
- LINE (owner and friends): Top20 and company cards. Free-form Q&A is removed; scheduled push is disabled. The Worker answers reports up to 14 h old.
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

Use `RUNBOOK-V342.md` (repository root) and `tools/golive/v342.ps1` (Quiesce, Install, Verify, Rollback, Uninstall, Contain). The package ZIP's sha256 is recorded in its manifest and SHA256SUMS; compare it with `Get-FileHash -Algorithm SHA256` before any install. A local-source export carries `release_qualified=false`. `main`, tags and releases change only on an explicit operator request.

## Security and help

LINE is public-input only; IBKR is local read-only and never reaches the Worker, LINE or KV; no owner IDs, account details or credentials are stored. Questions: [SUPPORT](SUPPORT.md); vulnerabilities: [SECURITY](SECURITY.md). Contributions: [CONTRIBUTING](CONTRIBUTING.md), [CODE_OF_CONDUCT](CODE_OF_CONDUCT.md).
