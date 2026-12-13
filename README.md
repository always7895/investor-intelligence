# Investor Intelligence

[Latest Release / 最新壓縮包下載][latest] · [RUNBOOK](RUNBOOK.md) (install / 安裝維運) · [STATUS](state/STATUS.md) (live receipt / 正式線現況) · [SECURITY](SECURITY.md) (boundaries / 安全邊界)

## 繁體中文說明（v6.4.0）

- **系統定位**：隱私優先、零雲端推論費用的公開市場研究系統。每日依 Serenity 準則篩選全球 30+ 市場、SEC／TWSE／亞歐官方財報（含跨幣別／ADR／次單位股精確市值與本益比、銀行保險 `PretaxIncome`）及公開期權（美股／ADR／ASX `.AX`／TAIFEX `.TW`／Nasdaq Nordic 與原生 HV `±1σ` 區間），UTC `01:00`／`09:00`／`17:00` 封存並由 Cloudflare Worker 自公開 KV 唯讀回覆 LINE（無 AI 模型）；程式碼 `74` 檔 `5,281` 行（`CE-70` <= `5,290`），SymPy `Theorem 1-35`／`CE-1..145`；熱快取 2.5 s，未快取 26 s。
- **明確不做的事**：不自動下單、不暴露個人投資組合、不提供報酬保證或股價預估（非目標價）、不在免費資料源失敗時付費回退。
- **核心硬紅線**：LINE 僅限公開研究；IBKR 僅限本機唯讀且與 Worker、LINE 及公開 KV 完全隔離；缺漏事實保留為缺失不填零；任何正式環境變更（KV、排程、部署、推播）須當次授權。
- **下載與離線驗證**：至 [Latest Release][latest] 下載 `investor-intelligence-<version>.zip`（含 `.manifest.json` 與 `SHA256SUMS`；v6.4.0 為源碼候選，已發行版以 Latest Release 為準）；開發需 Python 3.12（`requirements-ci.txt`）、Node 20+、Git 與 PowerShell，執行 `python scripts/security_check.py`、`python scripts/documentation_structure_gate.py`、`python -B -m pytest -q tests` 及 `cloud/`（`npm run typecheck && npm test`）。

## English Overview (v6.4.0)

- **What it is**: Privacy-first, zero-AI public-market research in LINE (`v6.4.0`, one seat per cross-listed issuer). Screens 30+ markets and official filings daily under strict Serenity standards (cross-currency/ADR/subunit market cap & P/E, financial `PretaxIncome`, US/ADR/ASX/TAIFEX/Nordic options and native `±1σ` HV bands), seals Top20 at `01/09/17 UTC`, and serves Cloudflare Worker replies from sealed KV. `74` files / `5,281` lines (`CE-70` cap `5,290`), SymPy `Theorem 1-35` & `CE-1..145`; warm 2.5 s vs 26 s uncached.
- **What it is not**: Never trades, exposes private portfolios, forecasts prices/returns, or buys paid data when free sources fail.
- **Hard rules**: LINE accepts public inputs only; IBKR stays local read-only, isolated from Worker, LINE, and KV (no owner IDs or secrets stored). Unsupported facts stay missing, never zero. Serenity and Leopold Aschenbrenner are contextual research inputs, not order signals. Live changes require explicit authorization.
- **Download & Develop**: Fetch the single ZIP (`investor-intelligence-<version>.zip`, `.manifest.json`, `SHA256SUMS`; v6.4.0 is a source candidate, Latest Release is authoritative) from [Latest Release][latest]. Run offline checks with Python 3.12 (`requirements-ci.txt`) and Node 20+: `python scripts/security_check.py`, `python scripts/documentation_structure_gate.py`, `python -B -m pytest -q tests`, and in `cloud/` `npm ci --ignore-scripts && npm run typecheck && npm test`.

[latest]: https://github.com/always7895/investor-intelligence/releases/latest

## Methodology attribution

A **Source view** is a dated summary of what the named source published (never an invented quote or rule). A **System operationalization** is a rule this project wrote (thresholds, gates, weights) and is labelled "not a verbatim rule or recommendation from Serenity or Leopold Aschenbrenner". A **User preference overlay** (a holding period of at least two years) is the owner's preference, applied after the research ranking, and never changes it.

## Documents

Every Markdown file is linked here (`scripts/documentation_structure_gate.py`): [AGENTS](AGENTS.md) · [CLAUDE](CLAUDE.md) · [CHANGELOG](CHANGELOG.md) · [formal invariants proof](reports/V400-FORMAL-INVARIANTS-PROOF.md) · [v5.0 Top1 Serenity master plan](reports/V500-TOP1-SERENITY-MASTER-PLAN.md) · [status pointer](docs/CURRENT_STATUS_BILINGUAL.md) · [options source review](docs/OPTIONS_SOURCE_REVIEW.md) · [public options provider rights review](docs/PUBLIC_OPTIONS_PROVIDER_RIGHTS_REVIEW.md) · [TSEM research note](docs/research/TSEM-20260909.md) · skills: [Serenity research](skills/serenity-public-research/SKILL.md) ([Aschenbrenner context](skills/serenity-public-research/references/ASCHENBRENNER_CONTEXT.md), [cross validation](skills/serenity-public-research/references/CROSS_VALIDATION.md), [research method](skills/serenity-public-research/references/RESEARCH_METHOD.md), [Serenity logic](skills/serenity-public-research/references/SERENITY_LOGIC.md)), [Aschenbrenner infra](skills/aschenbrenner-infra.md), [Serenity bottleneck](skills/serenity-bottleneck.md), [user long-term overlay](skills/user-long-term-overlay.md).
