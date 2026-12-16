# Investor Intelligence

[Latest Release / 最新壓縮包下載][latest] · [RUNBOOK](RUNBOOK.md) (install / 安裝維運) · [STATUS](state/STATUS.md) (live receipt / 正式線現況) · [SECURITY](SECURITY.md) (boundaries / 安全邊界)

## 繁體中文說明（v14.0.0）

- **系統定位**：隱私優先、零推論費用的公開市場研究系統。每日依 Serenity 準則篩選 30+ 市場官方財報（ADR／跨幣別市值與本益比、`PretaxIncome`）及公開期權（美股／ADR／ASX／TAIFEX／Nordic、HV `±1σ`），UTC `01/09/17` 封存輪替，Worker 唯讀回覆雙語 LINE；原地保留 `serenity-r4-receipt-v1.json`、`data/sources/*/receipt.json`、`delivery/**`、`public-source-*-proof.json`、失敗日誌與 Schema，並經授權移除退役模組、`state/r75-qa-live*`、`2026-09-09` 觀測檔、`data/sources/*/*.txt` 與 18 個歷史夾具（留存於 `git show v13.0.0:<path>`），結合共用目錄、識別字縮短與空白精簡，全倉砍半至 `<= 3.27 MB`（`196` 檔、減逾 `50%`、行數減逾 `72%`、`CE-70 <= 2.70 MB`、100% 明文、`787` Python + `118` Vitest 測試），涵蓋 `Theorem 1-60`、`CE-1..149`、`CE-V14-01..10` 與 `PF-1..12`。
- **百倍加速、零死角 Serenity 與搜尋瓶頸股**：`21,928` 家暖評估快 `159x-581x`（`207-471 ms` 位元一致）、安全掃描快逾 `200x`（`~6-8 ms`）、`.NET` `SHA256` 快 `115x`（`181 ms`）、`WeakMap` 檢索（`>1,000x`）；零新 KV 鍵 **搜尋瓶頸股**（`瓶頸`／`搜尋瓶頸股`／`bottleneck` 及 `HBM`、`CPO`、`液冷`、`CoWoS`、`EUV`、`變壓器`、`核電`、`eSSD`、`量子` 等 13 主題，含 `個股 HBM` 消歧與 `SanDisk -> SNDK`）；重述驗證拆股免疫、13 層 73 檔瓶頸與 $C^0$ 阻尼（`Theorem 49-60`）。
- **硬紅線**：不自動下單、不暴露持倉、不預測股價（非目標價）、不付費回退；LINE 僅公開研究，IBKR 僅本機唯讀且與 Worker／KV 隔離；缺漏不填零；正式變更須當次授權。[Latest Release][latest] 提供 `.zip`、`.manifest.json` 與 `SHA256SUMS`。

## English Overview (v14.0.0)

- **What it is**: Privacy-first, zero-AI public-market research in LINE (`v14.0.0`). Screens 30+ markets daily under Serenity standards, rotates Top20 at `01/09/17 UTC`, and serves bilingual replies from sealed KV. Tracked repo cut `> 50%` (`6.55 MB -> <= 3.27 MB`, `196` files, `> 72%` fewer lines; `CE-70 <= 2.70 MB`) retaining `serenity-r4-receipt-v1.json`, `data/sources/*/receipt.json`, `delivery/**`, `public-source-*-proof.json`, failure journals, and schemas byte-identical while pruning dead modules and authorized `state/r75-qa-live*`, `2026-09-09` observations, `data/sources/*/*.txt`, and 18 retired fixtures (`git show v13.0.0:<path>`), plus catalog consolidation, identifier shortening, and AST/tokenizer compaction (`100%` cleartext, `787` Python + `118` Vitest tests, `Theorems 1-60`, `CE-1..149`, `CE-V14-01..10`, `PF-1..12`).
- **100x speedup, Serenity & Bottleneck Search**: `159x-581x` warm `21,928`-company PIT eval (`207-471 ms`, bit-exact), `>200x` security scan (`~6-8 ms`), `115x` `.NET` SHA-256 (`181 ms`), `>1,000x` Worker `WeakMap` lookup; zero-new-KV-key **Bottleneck Stock Search** (`搜尋瓶頸股` / `bottleneck` across 13 themes incl. `HBM` vs `個股 HBM`, `SanDisk -> SNDK`); ASC 260-10-55-12 split immunity, 73-capturer / 13-layer stack, Worker v5 parity, and $C^0$ dampers (`Theorems 49-60`).
- **Boundaries & Checks**: Never trades, exposes portfolios, forecasts prices, or buys paid fallback data. LINE is public-only; IBKR is local read-only; live changes need authorization. Checks: `python -B scripts/security_check.py`, `python -B scripts/documentation_structure_gate.py`, `python -B -m pytest -q -p no:cacheprovider`, and in `cloud/` `npm run typecheck && npm test`.

[latest]: https://github.com/always7895/investor-intelligence/releases/latest

## Methodology & Documents

**Source view**: dated summary of published source material. **System operationalization**: project-authored rule labelled "not a verbatim rule or recommendation from Serenity or Leopold Aschenbrenner". **User preference overlay** (`>= 2y` hold): applied post-ranking only.

Every Markdown file is linked here (`scripts/documentation_structure_gate.py`): [AGENTS](AGENTS.md) · [CLAUDE](CLAUDE.md) · [CHANGELOG](CHANGELOG.md) · [formal proof](reports/V400-FORMAL-INVARIANTS-PROOF.md) · [status index](docs/CURRENT_STATUS_BILINGUAL.md) · [options rights](docs/PUBLIC_OPTIONS_PROVIDER_RIGHTS_REVIEW.md) · [TSEM note](docs/research/TSEM-20260909.md) · skills: [Serenity research](skills/serenity-public-research/SKILL.md) ([Aschenbrenner](skills/serenity-public-research/references/ASCHENBRENNER_CONTEXT.md), [cross validation](skills/serenity-public-research/references/CROSS_VALIDATION.md), [research method](skills/serenity-public-research/references/RESEARCH_METHOD.md), [Serenity logic](skills/serenity-public-research/references/SERENITY_LOGIC.md)).
