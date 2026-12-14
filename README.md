# Investor Intelligence

[Latest Release / 最新壓縮包下載][latest] · [RUNBOOK](RUNBOOK.md) (install / 安裝維運) · [STATUS](state/STATUS.md) (live receipt / 正式線現況) · [SECURITY](SECURITY.md) (boundaries / 安全邊界)

## 繁體中文說明（v12.0.0）

- **系統定位**：隱私優先、零雲端推論費用的公開市場研究系統。每日依 Serenity 準則篩選全球 30+ 市場與官方財報（跨幣別／ADR 市值與本益比、`PretaxIncome`）及公開期權（美股／ADR／ASX／TAIFEX／Nordic、HV `±1σ`），UTC `01/09/17` 封存輪替，Worker 自公開 KV 唯讀回覆中英雙語 LINE；程式碼 `90` 檔 `3.24 MB`（`CE-70 <= 3.25 MB`），SymPy `Theorem 1-45`／`CE-1..149`。
- **v12.0.0 零寫死自動輪替與無死角 Serenity**：任一時段觀察池補齊與單調支配排序（`Theorem 41`）、收盤後日線重抓與 `13..15` 碼代碼、美股 `20-F`/`40-F` 外國發行人優先收集、缺成本毛利上界回本（`Theorem 42`）、52/53 週正規化（`Theorem 43`）、高貶值實質成長平減（`Theorem 44`）、XBRL 重編無損壓縮（`Theorem 45`）、297 種業種繁中化與非美封存深度卡。
- **明確不做與硬紅線**：不自動下單、不暴露個人持倉、不提供報酬保證或股價預估（非目標價）、免費源失敗不付費回退；LINE 僅限公開研究，IBKR 僅限本機唯讀且與 Worker／KV 完全隔離；缺漏保留缺失不填零；正式環境變更須當次授權。
- **下載與驗證**：[Latest Release][latest] 提供 `investor-intelligence-<version>.zip`、`.manifest.json` 與 `SHA256SUMS`（需 Python 3.12 與 Node 20+）。

## English Overview (v12.0.0)

- **What it is**: Privacy-first, zero-AI public-market research in LINE (`v12.0.0`). Screens 30+ markets and official filings daily under Serenity standards (ADR/FX market cap & P/E, `PretaxIncome`, US/ADR/ASX/TAIFEX/Nordic options, `±1σ` HV bands), seals and rotates Top20 at `01/09/17 UTC`, and serves bilingual Worker replies from sealed KV. `90` files / `3.24 MB` (`CE-70 <= 3.25 MB`), SymPy `Theorem 1-45` & `CE-1..149`.
- **v12.0.0 zero-hardcode rotation & Serenity precision**: any-slot pool catch-up & descending dominance lift (`Theorem 41`), post-close bar re-fetch & `13..15`-char tickers, anti-starvation FPI (`20-F`/`40-F`) seeding, upper-bound GP payback (`Theorem 42`), 52/53-week normalization (`Theorem 43`), FX-devaluation deflator (`Theorem 44`), PIT-exact `compact_facts` (`Theorem 45`), 297 localized sectors, and sealed non-US deep cards.
- **Boundaries**: Never trades, exposes portfolios, forecasts prices/returns, or buys paid fallback data. LINE is public-only; IBKR is local read-only, isolated from Worker/LINE/KV; missing facts never default to zero; live changes need explicit authorization.
- **Download & Checks**: [Latest Release][latest] ships `.zip`, `.manifest.json` and `SHA256SUMS`. Checks: `python scripts/security_check.py`, `python scripts/documentation_structure_gate.py`, `python -B -m pytest -q tests`, and in `cloud/` `npm ci --ignore-scripts && npm run typecheck && npm test`.

[latest]: https://github.com/always7895/investor-intelligence/releases/latest

## Methodology attribution

A **Source view** is a dated summary of what the named source published (never an invented quote or rule). A **System operationalization** is a rule this project wrote (thresholds, gates, weights) and is labelled "not a verbatim rule or recommendation from Serenity or Leopold Aschenbrenner". A **User preference overlay** (a holding period of at least two years) is the owner's preference, applied after the research ranking, and never changes it.

## Documents

Every Markdown file is linked here (`scripts/documentation_structure_gate.py`): [AGENTS](AGENTS.md) · [CLAUDE](CLAUDE.md) · [CHANGELOG](CHANGELOG.md) · [formal invariants proof](reports/V400-FORMAL-INVARIANTS-PROOF.md) · [v5.0 Top1 Serenity master plan](reports/V500-TOP1-SERENITY-MASTER-PLAN.md) · [status pointer](docs/CURRENT_STATUS_BILINGUAL.md) · [options source review](docs/OPTIONS_SOURCE_REVIEW.md) · [public options provider rights review](docs/PUBLIC_OPTIONS_PROVIDER_RIGHTS_REVIEW.md) · [TSEM research note](docs/research/TSEM-20260909.md) · skills: [Serenity research](skills/serenity-public-research/SKILL.md) ([Aschenbrenner context](skills/serenity-public-research/references/ASCHENBRENNER_CONTEXT.md), [cross validation](skills/serenity-public-research/references/CROSS_VALIDATION.md), [research method](skills/serenity-public-research/references/RESEARCH_METHOD.md), [Serenity logic](skills/serenity-public-research/references/SERENITY_LOGIC.md)), [Aschenbrenner infra](skills/aschenbrenner-infra.md), [Serenity bottleneck](skills/serenity-bottleneck.md), [user long-term overlay](skills/user-long-term-overlay.md).
