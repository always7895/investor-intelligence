# Investor Intelligence

[Latest Release / 最新壓縮包下載][latest] · [RUNBOOK](RUNBOOK.md) (install / 安裝維運) · [STATUS](state/STATUS.md) (live receipt / 正式線現況) · [SECURITY](SECURITY.md) (boundaries / 安全邊界)

## 繁體中文說明（v9.0.0）

- **系統定位**：隱私優先、零雲端推論費用的公開市場研究系統。每日依 Serenity 準則篩選全球 30+ 市場、SEC／TWSE／亞歐官方財報（跨幣別／ADR 市值與本益比、銀行保險 `PretaxIncome`）及公開期權（美股／ADR／ASX／TAIFEX／Nordic、HV `±1σ`），UTC `01/09/17` 封存，Cloudflare Worker 自公開 KV 唯讀回覆 LINE（無 AI 模型）；程式碼 `78` 檔 `3.18 MB`（`CE-70` <= `3.25 MB`），SymPy `Theorem 1-35`／`CE-1..149`。
- **v9.0.0 小型潛力雷達**：LINE `小型潛力`／`radar` 列全球小型股 Top 15，統一 Serenity v5 與完整鑑識閘鏈，不設產業黑名單；美股 TTM 營收以 PIT 安全的 YTD 缺季推導（`F1`）與 YTD 推 LTM（`F1b`）補齊。
- **明確不做的事**：不自動下單、不暴露個人投資組合、不提供報酬保證或股價預估（非目標價）、不在免費資料源失敗時付費回退。
- **核心硬紅線**：LINE 僅限公開研究；IBKR 僅限本機唯讀且與 Worker、LINE 及公開 KV 完全隔離；缺漏事實保留為缺失不填零；任何正式環境變更（KV、排程、部署、推播）須當次授權。
- **下載與離線驗證**：[Latest Release][latest] 提供 `investor-intelligence-<version>.zip`、`.manifest.json` 與 `SHA256SUMS`（v9.0.0 為源碼候選）；開發需 Python 3.12 與 Node 20+，驗證指令同下方英文段。

## English Overview (v9.0.0)

- **What it is**: Privacy-first, zero-AI public-market research in LINE (`v9.0.0`). Screens 30+ markets and official filings daily under Serenity standards (cross-currency/ADR market cap & P/E, `PretaxIncome`, US/ADR/ASX/TAIFEX/Nordic options, `±1σ` HV bands), seals Top20 at `01/09/17 UTC`, and serves Worker replies from sealed KV. `78` files / `3.18 MB` (`CE-70` cap `3.25 MB`), SymPy `Theorem 1-35` & `CE-1..149`.
- **v9.0.0 Discovery Radar**: LINE `小型潛力`/`radar` lists a global small-cap Top 15 under unified Serenity v5 and the full forensic gate chain, with zero industry blacklists; US TTM revenue is completed by PIT-safe YTD gap derivation (`F1`) and LTM-from-YTD (`F1b`).
- **What it is not**: Never trades, exposes portfolios, forecasts prices/returns, or buys paid data when free sources fail.
- **Hard rules**: LINE accepts public inputs only; IBKR stays local read-only, isolated from Worker, LINE, and KV (no owner IDs or secrets stored). Unsupported facts stay missing, never zero. Serenity and Leopold Aschenbrenner are contextual research inputs, not order signals. Live changes require explicit authorization.
- **Download & Develop**: [Latest Release][latest] ships `investor-intelligence-<version>.zip`, `.manifest.json` and `SHA256SUMS` (v9.0.0 is a source candidate). Offline checks (Python 3.12, `requirements-ci.txt`; Node 20+): `python scripts/security_check.py`, `python scripts/documentation_structure_gate.py`, `python -B -m pytest -q tests`, and in `cloud/` `npm ci --ignore-scripts && npm run typecheck && npm test`.

[latest]: https://github.com/always7895/investor-intelligence/releases/latest

## Methodology attribution

A **Source view** is a dated summary of what the named source published (never an invented quote or rule). A **System operationalization** is a rule this project wrote (thresholds, gates, weights) and is labelled "not a verbatim rule or recommendation from Serenity or Leopold Aschenbrenner". A **User preference overlay** (a holding period of at least two years) is the owner's preference, applied after the research ranking, and never changes it.

## Documents

Every Markdown file is linked here (`scripts/documentation_structure_gate.py`): [AGENTS](AGENTS.md) · [CLAUDE](CLAUDE.md) · [CHANGELOG](CHANGELOG.md) · [formal invariants proof](reports/V400-FORMAL-INVARIANTS-PROOF.md) · [v5.0 Top1 Serenity master plan](reports/V500-TOP1-SERENITY-MASTER-PLAN.md) · [status pointer](docs/CURRENT_STATUS_BILINGUAL.md) · [options source review](docs/OPTIONS_SOURCE_REVIEW.md) · [public options provider rights review](docs/PUBLIC_OPTIONS_PROVIDER_RIGHTS_REVIEW.md) · [TSEM research note](docs/research/TSEM-20260909.md) · skills: [Serenity research](skills/serenity-public-research/SKILL.md) ([Aschenbrenner context](skills/serenity-public-research/references/ASCHENBRENNER_CONTEXT.md), [cross validation](skills/serenity-public-research/references/CROSS_VALIDATION.md), [research method](skills/serenity-public-research/references/RESEARCH_METHOD.md), [Serenity logic](skills/serenity-public-research/references/SERENITY_LOGIC.md)), [Aschenbrenner infra](skills/aschenbrenner-infra.md), [Serenity bottleneck](skills/serenity-bottleneck.md), [user long-term overlay](skills/user-long-term-overlay.md).
