# Investor Intelligence

[RUNBOOK](RUNBOOK.md) (install and operate / 安裝與維運) · [STATUS](state/STATUS.md) (live receipt / 正式線現況) · [SECURITY](SECURITY.md) (boundaries / 安全邊界)

## 繁體中文說明（v5.4.0）

- **系統定位**：隱私優先、零雲端推論費用的公開市場研究系統。每日依嚴格 Serenity 成長與品質準則篩選全球 26 後綴股票、SEC／TWSE／亞歐官方財報與雙軌公開期權，於每日 UTC `01:00`、`09:00`、`17:00` 三次封存 Top 20，並由 Cloudflare Worker 從已封存公開 KV 唯讀回覆 LINE（不依賴任何 AI 模型）。
- **明確不做的事**：不執行券商自動下單、不暴露個人投資組合、不提供投資報酬保證或任何股價預估（非目標價）、不在免費資料源失敗時自動啟用付費回退。
- **核心硬紅線**：LINE 僅接受公開研究查詢；IBKR 僅限本機唯讀使用且完全隔離於 Worker、LINE 與公開 KV；缺漏事實一律保留為缺失不填零；任何正式環境變更（KV、排程、部署與實機推播）皆須當次明確授權。
- **本機開發與離線驗證**：需求 Python 3.12（雜湊鎖定 `requirements-ci.txt`）、Node 20+、Git 與 PowerShell；執行 `python scripts/security_check.py`、`python scripts/documentation_boundary_gate.py`、`python scripts/documentation_structure_gate.py`，Worker 測試位於 `cloud/`（`npm run typecheck && npm test`）。以上皆為離線驗證，不會部署或發送實機訊息。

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
