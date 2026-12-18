# Investor Intelligence

[Latest Release / 最新壓縮包下載][latest] · [RUNBOOK](RUNBOOK.md) (install / 安裝維運) · [STATUS](state/STATUS.md) (live receipt / 正式線現況) · [SECURITY](SECURITY.md) (boundaries / 安全邊界)

## 繁體中文說明（v14.5.0）

- **系統定位**：隱私優先、零推論費用的公開市場研究系統。每日依 Serenity 準則篩選 30+ 市場官方財報（ADR／跨幣別市值、`PretaxIncome`）及 24/7 公開期權（美股／ADR Yahoo + Nasdaq US 備援、Nordic `.ST`、ASX、TAIFEX 週／月選、HV `±1σ`），UTC `01/09/17` 封存輪替（`8h30m` 期權窗），Worker 唯讀回覆雙語 LINE；保留不可變收據、`delivery/**`、證明與 Schema，授權清理退役模組與夾具（`git show v13.0.0:<path>`），全倉減半至 `<= 3.27 MB`（`196` 檔、`CE-70 <= 2.70 MB`、100% 明文、`791` Python + `119` Vitest 測試，`Theorem 1-60`、`CE-1..149`、`CE-V14-01..33`、`PF-1..12`）。
- **百倍加速、無邊界動態輪動與合併雷達**：`21,928` 家暖評估快 `159x-581x`（`207-471 ms` 位元一致）、離峰優先 `news_radar`/`dynamic_pool`（`600s`）與同日增量自動重算 `discovery_radar`/`bottleneck_watchlist`、分批提交續算與最舊優先離峰排程、安全掃描 `~6-8 ms`（`>200x`）、`.NET` `SHA256` `181 ms`（`115x`）、`WeakMap` 檢索（`>1,000x`）；Top20 末卡合併呈現 **小型股與瓶頸股雷達**（零新 KV 鍵 `rdr`+`bnk`，完整保留 13 主題名錄＋嚴格 `HARDWARE_SUPPLY_BOTTLENECK` 突圍、`瓶頸主題` 直達、`個股 HBM`、`SanDisk -> SNDK`）；重述拆股免疫與 $C^0$ 阻尼（`Theorem 49-60`）。
- **硬紅線**：不自動下單、不暴露持倉、不預測股價（非目標價）、不付費回退；LINE 僅公開研究，IBKR 僅本機唯讀且與 Worker／KV 隔離；缺漏不填零；正式變更須當次授權。[Latest Release][latest] 提供 `.zip`、`.manifest.json` 與 `SHA256SUMS`。

## English Overview (v14.5.0)

- **What it is**: Privacy-first, zero-AI public-market research in LINE. Screens 30+ markets daily under Serenity standards, rotates Top20 at `01/09/17 UTC` (`8h30m` option window + 24/7 Yahoo/Nasdaq US & Nordic `.ST` live fallback), and serves bilingual replies from sealed KV. Tracked repo cut `> 50%` (`6.55 MB -> <= 3.27 MB`, `196` files; `CE-70 <= 2.70 MB`) retaining immutable receipts, `delivery/**`, proofs, failure journals, and schemas byte-identical (`git show v13.0.0:<path>`), `100%` cleartext, `791` Python + `119` Vitest tests (`Theorems 1-60`, `CE-1..149`, `CE-V14-01..33`, `PF-1..12`).
- **100x Speedup, Unified Small-Cap & Bottleneck Radar**: `159x-581x` warm `21,928`-company PIT eval (`207-471 ms`, bit-exact), priority `news_radar`/off-slot `dynamic_pool` (`600s`), intraday `refresh_numbers` auto-updating `discovery_radar` + `bottleneck_watchlist`, checkpointed resumable eval and stalest-first off-slot collectors, `>200x` security scan (`~6-8 ms`), `115x` `.NET` SHA-256 (`181 ms`), `>1,000x` `WeakMap` lookup; Top20 merges small-cap radar `rdr` + dynamic `HARDWARE_SUPPLY_BOTTLENECK` `bnk` into one unified **Small-Cap & Bottleneck Radar** card (0 new KV keys, full 13-theme catalog, `個股 HBM`, `SanDisk -> SNDK`).
- **Boundaries & Checks**: Never trades, exposes portfolios, forecasts prices, or buys paid fallback data. LINE is public-only; IBKR is local read-only; live changes need authorization. Checks: `python -B scripts/security_check.py`, `python -B scripts/documentation_structure_gate.py`, `python -B -m pytest -q -p no:cacheprovider`, and in `cloud/` `npm run typecheck && npm test`.

[latest]: https://github.com/always7895/investor-intelligence/releases/latest

## Methodology & Documents

**Source view**: dated summary of published source material. **System operationalization**: project-authored rule labelled "not a verbatim rule or recommendation from Serenity or Leopold Aschenbrenner". **User preference overlay** (`>= 2y` hold): applied post-ranking only.

Every Markdown file is linked here (`scripts/documentation_structure_gate.py`): [AGENTS](AGENTS.md) · [CLAUDE](CLAUDE.md) · [CHANGELOG](CHANGELOG.md) · [formal proof](reports/V400-FORMAL-INVARIANTS-PROOF.md) · [status index](docs/CURRENT_STATUS_BILINGUAL.md) · [options rights](docs/PUBLIC_OPTIONS_PROVIDER_RIGHTS_REVIEW.md) · [TSEM note](docs/research/TSEM-20260909.md) · skills: [Serenity research](skills/serenity-public-research/SKILL.md) ([Aschenbrenner](skills/serenity-public-research/references/ASCHENBRENNER_CONTEXT.md), [cross validation](skills/serenity-public-research/references/CROSS_VALIDATION.md), [research method](skills/serenity-public-research/references/RESEARCH_METHOD.md), [Serenity logic](skills/serenity-public-research/references/SERENITY_LOGIC.md)).
