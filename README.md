# Investor Intelligence

[Latest Release / 最新壓縮包下載][latest] · [RUNBOOK](RUNBOOK.md) (install / 安裝維運) · [STATUS](state/STATUS.md) (live receipt / 正式線現況) · [SECURITY](SECURITY.md) (boundaries / 安全邊界)

## 繁體中文說明（v14.2.0）

- **系統定位**：隱私優先、零推論費用的公開市場研究系統。每日依 Serenity 準則篩選 30+ 市場官方財報（ADR／跨幣別市值、`PretaxIncome`）及 24/7 公開期權（美股／ADR Yahoo + Nasdaq US 備援、Nordic `.ST`、ASX、TAIFEX 週／月選、HV `±1σ`），UTC `01/09/17` 封存輪替（`8h30m` 期權窗），Worker 唯讀回覆雙語 LINE；保留不可變收據、`delivery/**`、證明與 Schema，授權清理退役模組與夾具（`git show v13.0.0:<path>`），全倉減半至 `<= 3.27 MB`（`196` 檔、`CE-70 <= 2.70 MB`、100% 明文、`790` Python + `119` Vitest 測試，`Theorem 1-60`、`CE-1..149`、`CE-V14-01..27`、`PF-1..12`）。
- **百倍加速、無邊界動態輪動與搜尋瓶頸股**：`21,928` 家暖評估快 `159x-581x`（`207-471 ms` 位元一致）、離峰優先預熱 `dynamic_pool` 與逐日原子追趕（`600s`/`180s`）、安全掃描 `~6-8 ms`（`>200x`）、`.NET` `SHA256` `181 ms`（`115x`）、`WeakMap` 檢索（`>1,000x`）；24h 同步 `@aleabitoreddit` 全球 45k 後綴訊號、巨觀新興產業納入非美雷達同業、每股營收高複利豁免硬稀釋否決、美／全球首季轉折橋接、單次 `NT` 補交解除、`SIC 6199` 分流、小型潛力雷達 `rdr` 與零新 KV 鍵 **搜尋瓶頸股** `bnk`（完整保留 13 主題名錄並以 `瓶頸 動態`／`瓶頸 <代號>` 收錄新興硬體瓶頸股、`個股 HBM`、`SanDisk -> SNDK`）；重述拆股免疫與 $C^0$ 阻尼（`Theorem 49-60`）。
- **硬紅線**：不自動下單、不暴露持倉、不預測股價（非目標價）、不付費回退；LINE 僅公開研究，IBKR 僅本機唯讀且與 Worker／KV 隔離；缺漏不填零；正式變更須當次授權。[Latest Release][latest] 提供 `.zip`、`.manifest.json` 與 `SHA256SUMS`。

## English Overview (v14.2.0)

- **What it is**: Privacy-first, zero-AI public-market research in LINE. Screens 30+ markets daily under Serenity standards, rotates Top20 at `01/09/17 UTC` (`8h30m` option window + 24/7 Yahoo/Nasdaq US & Nordic `.ST` live fallback), and serves bilingual replies from sealed KV. Tracked repo cut `> 50%` (`6.55 MB -> <= 3.27 MB`, `196` files; `CE-70 <= 2.70 MB`) retaining immutable receipts, `delivery/**`, proofs, failure journals, and schemas byte-identical (`git show v13.0.0:<path>`), `100%` cleartext, `790` Python + `119` Vitest tests (`Theorems 1-60`, `CE-1..149`, `CE-V14-01..27`, `PF-1..12`).
- **100x speedup, Borderless Dynamic Rotation & Search**: `159x-581x` warm `21,928`-company PIT eval (`207-471 ms`, bit-exact), off-slot `dynamic_pool` pre-warming + day-by-day atomic catch-up (`600s`/`180s`), `>200x` security scan (`~6-8 ms`), `115x` `.NET` SHA-256 (`181 ms`), `>1,000x` `WeakMap` lookup; 24h `@aleabitoreddit` 45k-global cashtag sync, non-US radar peers in macro emerging clusters, per-share compounding relief, US/Global Q1 `INFLECTION_BRIDGE_CONFIRMED`, single-NT cure, `SIC 6199` split, bottleneck-prioritized `rdr`, and 0-new-KV-key **Bottleneck Search** `bnk` (full 13-theme catalog + strict `HARDWARE_SUPPLY_BOTTLENECK` `dynamic` breakouts, `個股 HBM`, `SanDisk -> SNDK`).
- **Boundaries & Checks**: Never trades, exposes portfolios, forecasts prices, or buys paid fallback data. LINE is public-only; IBKR is local read-only; live changes need authorization. Checks: `python -B scripts/security_check.py`, `python -B scripts/documentation_structure_gate.py`, `python -B -m pytest -q -p no:cacheprovider`, and in `cloud/` `npm run typecheck && npm test`.

[latest]: https://github.com/always7895/investor-intelligence/releases/latest

## Methodology & Documents

**Source view**: dated summary of published source material. **System operationalization**: project-authored rule labelled "not a verbatim rule or recommendation from Serenity or Leopold Aschenbrenner". **User preference overlay** (`>= 2y` hold): applied post-ranking only.

Every Markdown file is linked here (`scripts/documentation_structure_gate.py`): [AGENTS](AGENTS.md) · [CLAUDE](CLAUDE.md) · [CHANGELOG](CHANGELOG.md) · [formal proof](reports/V400-FORMAL-INVARIANTS-PROOF.md) · [status index](docs/CURRENT_STATUS_BILINGUAL.md) · [options rights](docs/PUBLIC_OPTIONS_PROVIDER_RIGHTS_REVIEW.md) · [TSEM note](docs/research/TSEM-20260909.md) · skills: [Serenity research](skills/serenity-public-research/SKILL.md) ([Aschenbrenner](skills/serenity-public-research/references/ASCHENBRENNER_CONTEXT.md), [cross validation](skills/serenity-public-research/references/CROSS_VALIDATION.md), [research method](skills/serenity-public-research/references/RESEARCH_METHOD.md), [Serenity logic](skills/serenity-public-research/references/SERENITY_LOGIC.md)).
