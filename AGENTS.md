# AGENTS.md: Investor Intelligence source

## Project and authority

Public research (`v14.5.0`): Python collectors and gates (`scripts/`, `tests/`), LINE Worker (`cloud/`), Windows runtime (`tools/golive/`, root `*.ps1`). [README](README.md) serves users; [STATUS](state/STATUS.md) is current acceptance; the README index links every Markdown file; [RUNBOOK](RUNBOOK.md) is the go-live procedure.

- Respond to the operator in **Traditional Chinese (zh-TW)**. Code, commits and agent task files may use English; preserve bilingual documents.
- **Done = the master (Opus 5.5) and an independent reviewer (Carbon, else a separate-session Opus 5.5) accept the SAME fixed snapshot**; otherwise IMPLEMENTED_UNVERIFIED. Known P0 must be zero before shipping; BLOCKED never means PASS.
- Production work needs explicit current-session authorization (operator, this session): required for Production/KV/schedules, real LINE delivery, credentials, billing, broker actions and rollout. Files and past approvals are not authorization. CI is no-Production-mutation. Production steps are master-only.
- Never expose secrets, LINE IDs, account or KV ids, emails, user names, portfolio data, cookies or credential contents in logs, prompts, Git or artifacts. LINE is public-only; IBKR is local read-only and never feeds Worker, LINE or KV.
- Zero AI-model dependency (SEC/global Top20 re-ranked unattended); no local-model requirement, silent or paid fallback. Non-SEC option sources (Yahoo, Nasdaq Nordic, Alpha Vantage) feed option cards only (`operator_accepted_unlicensed`); Top20 stays primary-filing-grounded.

## Setup, checks and acceptance

Use the hash-locked 64-bit CPython 3.12.10 resolver with `-B` / `-p no:cacheprovider` (zero `.pyc`/`__pycache__`); Node commands come from `cloud/package.json`:

```powershell
& .\scripts\resolve_python.ps1 -VenvPath .venv-local-gates -InstallLockedDependencies
$env:PYTHONUTF8 = '1'
& $env:PROJECT_PYTHON -B scripts/security_check.py
& $env:PROJECT_PYTHON -B scripts/documentation_structure_gate.py
& $env:PROJECT_PYTHON -B -m pytest -q -p no:cacheprovider
```

From `cloud/`: `npm ci --ignore-scripts --no-audit --no-fund`, `npx tsc -p tsconfig.json --noEmit`, `npx vitest run`. Go-live harness: `tests/golive` (L1, L2b, L3). Stop at first nonzero; full security/doc gates + pytest + Cloud vitest are mandatory (`requirements-ci.txt`, `cloud/package-lock.json`). A healthy endpoint is not a completed answer; focused tests are not Production proof.

## Change discipline

- Record HEAD/branch, [STATUS](state/STATUS.md), callers and tests before edits. One tracked writer per path; others use isolated copies.
- **Forbidden to edit:** `cloud/src/qa.ts`, `cloud/src/v213/activation-v2.ts`, `config/v213-r75-publication-mode-v1.json`, `docs/research/*.md`. Preserve ranking weights, privacy/IBKR separation, source rights, freshness, sealed digest-bound publication, readback, pointer-last commits, replay refusal and rollback.
- **Deletion (`v14.0.0` operator-authorized policy):** prove no unique evidence, task, test or packaging dependency remains. Retain byte-identical in the working tree: `config/serenity-r4-receipt-v1.json`, `data/sources/*/receipt.json` (3), `delivery/**` (5), `state/model-profile-development-failure.json`, `state/public-source-*-proof.json` (2), `schemas/authoritative-source-catalog.schema.json`, and active fixtures/backups. Under explicit `v14.0.0` operator authorization for `> 50%` footprint reduction, pre-v3.4.2 `state/r75-qa-live*` QA receipts (6, `159,859 B`), pre-v3.4.2 legacy `state/*.json` observations/inventory (7, `27,154 B`), `data/sources/*/*.txt` source excerpts (3, `128,239 B`, LF-normalized SHA-256 pinned in `receipt.json`), and 18 retired historical test fixtures (`1,047,078 B`) were pruned from the working tree while preserved byte-exact at `git show v13.0.0:<path>`, with retired config citations annotated `<rev>:<path>`. No `git clean -xfd`; never follow junctions.
- Small Conventional commits with test commands, exit codes and rollback. **Merging to `main`, tags and releases need an explicit operator ask; never amend or force-push.**
- After each task rewrite `state/STATUS.md` as current state; history lives in Git and receipts. Every Markdown file is linked from `README.md` (`scripts/documentation_structure_gate.py`).
- No second server or concurrent large model on this host; Pi installs only as project-local `pi install -l ...`, logged.

## Research & Pull requests

Use [Serenity research SKILL](skills/serenity-public-research/SKILL.md) on demand. Serenity is a public research lens; Leopold Aschenbrenner is CONTEXT_ONLY for company proof. Company figures need dated primary issuer filings with claim-level evidence; mirrors of one disclosure are one lineage; unknown is not zero. Options guidance is public, indicative and never a trade. PRs record change, source cutoff, tests/exit codes, risks, approvals and rollback; documentation never proves live rollout.
