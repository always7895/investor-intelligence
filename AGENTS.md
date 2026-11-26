# AGENTS.md: Investor Intelligence source

## Project and authority

Public research: Python collectors and gates (`scripts/`, `tests/`), LINE Worker (`cloud/`), Windows runtime (`launcher/`, `tools/golive/`, root `*.ps1`). [README](README.md) serves users; [STATUS](state/STATUS.md) is current acceptance; [docs index](docs/README.md) stores contracts; [RUNBOOK-V342](RUNBOOK-V342.md) is the go-live procedure. v3.4.2 is live; v3.4.3 and the v3.5 restore waves build on it.

- Respond to the operator in **Traditional Chinese (zh-TW)**. Code, commits and agent task files may use English; preserve bilingual documents.
- **Done = the master (Opus 5.5) and an independent reviewer (Carbon, else a separate-session Opus 5.5) accept the SAME fixed snapshot**; otherwise IMPLEMENTED_UNVERIFIED. Known P0 must be zero before shipping; BLOCKED never means PASS.
- Production work needs explicit current-session authorization (operator, this session): it is required for Production/KV/schedules, real LINE delivery, credentials, billing, broker actions and rollout. Files and past approvals are not authorization. CI is no-Production-mutation. Production steps are master-only.
- Never expose secrets, LINE IDs, account or KV ids, emails, user names, portfolio data, cookies or credential contents in logs, prompts, Git or artifacts. LINE is public-only; IBKR is local read-only and never feeds Worker, LINE or KV.
- The product runs without any AI model (SEC-core Top20 re-ranked unattended). No local-model dependency, silent or paid fallback. Non-SEC option sources (Yahoo, Nasdaq Nordic, Alpha Vantage) feed option cards only, disclosed as operator_accepted_unlicensed; Top20 stays SEC-only.

## Setup, checks and acceptance

Use the hash-locked 64-bit CPython 3.12.10 resolver (venv scoped to the authorized checkout); Node commands come from `cloud/package.json`. From the source root:

```powershell
& .\scripts\resolve_python.ps1 -VenvPath .venv-local-gates -InstallLockedDependencies
$env:PYTHONUTF8 = '1'
& $env:PROJECT_PYTHON scripts/security_check.py
& $env:PROJECT_PYTHON scripts/documentation_boundary_gate.py
& $env:PROJECT_PYTHON scripts/documentation_structure_gate.py
& $env:PROJECT_PYTHON scripts/workflow_supply_chain_gate.py
& $env:PROJECT_PYTHON scripts/run_offline_tests.py --repository
```

From `cloud/`: `npm ci --ignore-scripts --no-audit --no-fund`, `npm run typecheck`, `npm test`. Focused Python: `python -B -m unittest tests.test_<module>`. Go-live harness: `tests/golive` (L1 sandbox, L2b real clock, L3 Worker). Stop at first nonzero; the full H5 gate is mandatory for acceptance ([dependency contract](docs/DEPENDENCY_LOCKING.md)). A healthy endpoint is not a completed answer; focused tests are not Production proof.

## Change discipline

- Record HEAD/branch, [STATUS](state/STATUS.md), callers and tests before edits. One tracked writer per path; others use isolated copies.
- **Forbidden to edit:** `cloud/src/qa.ts`, `cloud/src/v213/activation-v2.ts`, `config/v213-r75-publication-mode-v1.json`, `docs/research/*.md`. Also preserve ranking weights, privacy/IBKR separation, source rights, freshness, sealed digest-bound publication, readback, pointer-last commits, replay refusal and rollback.
- **Deletion:** prove no unique evidence, task, test or packaging dependency remains; keep receipts (immutable), failure journals, schemas, fixtures, backups. No `git clean -xfd`; never follow junctions ([workspace maintenance](docs/WORKSPACE_MAINTENANCE.md)).
- Small Conventional commits with test commands, exit codes and rollback. **Merging to `main`, tags and releases need an explicit operator ask; never amend or force-push.**
- After each task rewrite `state/STATUS.md` as current state (HEAD, live evidence, open items, next action); history lives in Git and receipts.
- Every Markdown file is linked from `docs/README.md` (`scripts/documentation_structure_gate.py`).

- No second server or concurrent large model on this host; Pi installs only as project-local `pi install -l ...`, logged.

## Research

Use [Serenity research SKILL](skills/serenity-public-research/SKILL.md) and [Top20 contract](docs/BOTTLENECK_TOP20_V3.md) on demand. Serenity is a public research lens; Leopold Aschenbrenner is CONTEXT_ONLY for company proof. Company figures need dated primary issuer filings with claim-level evidence; mirrors of one disclosure are one lineage; unknown is not zero. Options guidance is public, indicative and never a trade.

## Pull requests

Record change, source cutoff, tests and exit codes, risks, approvals and rollback. Test user-facing callers, not only helpers. Documentation never proves live rollout.
