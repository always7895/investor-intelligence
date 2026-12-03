# Changelog / 更新紀錄

Changes here describe source history, not installed, downloadable or Production equivalence. [STATUS](state/STATUS.md) is the current acceptance ledger.

## v3.8.0-opt (parallelized seal/refresh/TS routes, dynamic pool & SEC/TWSE backfill, code slimming) — candidate, not released

- Performance & efficiency: parallelized `v342_sec_seal.py` (`--workers`, batch quote/option index preload, combined `metric_blocks` / `ladder_blocks` / `u4_blocks` / `hv_blocks` passes, parallel worker routes in `v342-sec-growth.ts` and `v342-production-worker.ts`), optimized `run_daily_data_refresh.ps1` / `run_v342_sec_refresh.ps1` batching, and cached FX lookup in `v345_collect.py`.
- Coverage & Serenity alignment: expanded `dynamic_pool.py` entry/capacity throughput (`max_entries_per_day`, `max_entries_5day`), added point-in-time SEC 10-Q/10-K/20-F quarterly revenue backfill (`derive_quarterly_revenue` & TTM fallback across `us-gaap`/`ifrs-full` tags in `sec_core_b33.py`, `v351_metrics.py`, `nonus_revenue_t04a.py`, `sec_universe_t11a.py`), and implemented full-global 100x Serenity daily dynamic Top20 selection (`scripts/global_universe.py`, `dynamic_pool.py global-top20` / `seal`, `pool_quality.py`, `sec_filings_t12.py`, `yahoo_timeseries.py` multi-quarter accumulation, `v345_collect.py` full-market TW monthly raw feed caching & rotating global non-US fundamentals/bars backfill, FX-aware FPI/global USD parity, ATM `p[2]==1` fix + quarterly ATM sales / toxic financing / 8-K killer / NT late-filing / delisting / negative-GP / severe-margin-collapse / funding-runway / inventory-divergence gates, `sec_core_reserve` protection, and additive zero-extra-blob `gt20` Top20 view-model rendering in `v347_seal_blocks.py`, `v345-view-models.ts`, `v352-ux.ts`).
- Code slimming & verification: decoupled and removed unreachable legacy TS/Python modules and obsolete tests (`1,230` files / `365,062` lines in `v3.6.0` -> `154,943` lines before `v3.8.0-opt` -> second-pass slimming to `< 95,000` code lines), updated `MEMBER_RANGE` bounds for Lean runtime packaging, refreshed LINE Bot menu/help/status/usage/cover texts for global dynamic Top20, and bumped `/health` `product_version` to `"3.8.0"`.

## v3.6.0 (v3.5.9 + docs consolidation & U4 denylist alignment) — candidate, not released

- Consolidated documentation (`README.md`, `RUNBOOK.md`, `state/STATUS.md`, `CHANGELOG.md`) with structure gate (`documentation_structure_gate.py`) and U4-aligned denylist (`config/denylist-v1.json`, removing `股價成長預估`/`股價成長估`/`股價預估` and `ph` while keeping all banned score/target-price checks); bumped `/health` and package `product_version` to `"3.6.0"` and updated `run_l1.py` first-cycle PUT allowance (`19..21`) for O3 3-shard company view models.

## v3.5.9 (v3.5.8 + whole-market dynamic pool) — candidate, not released

- D5: the Top20 is the 20 names with the most growth potential in the whole market, chosen with the Serenity logic; cards are built for Top20 + 10 buffer (30 names) only, and the 61 hand-listed names are no longer a contract. `scripts/dynamic_pool.py` scores every SEC filer with the r4 SEC score point in time (gates, never points: dilution >= 20 %, ATM >= 50 % of market cap, DEAL_PENDING_TARGET, BROKEN phase, price >= US$1, 20-day median dollar volume >= US$5M; no momentum) and keeps a sticky daily ledger (a challenger needs +3.0 on 2 consecutive trading days, at most 2 entries a day and 6 in 5 days; a rerun is byte-identical) in `data/cache/active_pool.json`. Every threshold is in `config/dynamic-pool-v1.json`.
- The 61-name locks are gone: `v342_sec_universe.py`, `v342-sec-growth.ts` (20..65 names), `sec_core_b33.py`, `run_v342_sec_refresh.ps1` and the collectors and builders that read `bottleneck-layers-v3.json` read the pool through `scripts/active_pool.py`; the layers file is only a label source and the fallback before the first pool. A name that left the pool answers 「已於 YYYY-MM-DD 移出觀察池」 with its last sealed rank and value for 14 days (small rows in the company shard, never cards).

## v3.5.8 (v3.5.7 + ops hardening) — candidate, not released

- U4 (every displayed field is a number, or a labelled substitute number with its method): the option shards put the US Top20, then the other US names, before any non-US key, and a name with no listed weekly or monthly shows the nearest monthly or an HV30 7-day and 30-day +-1 sigma range (歷史波動推估、非期權報價; ADR chain only with a bid and open interest of 100 or more); revenue YoY, net margin, gross margin, ROIC, FCF rate and DSO substitutes from SEC us-gaap and ifrs-full rows, the Yahoo series (now also the Taiwan names, with receivables) and the TWSE/TPEx monthly feed (ADR parents included); the prepayment ratio shows its date and goes to DSO after 400 days or at 0.0 %; 估值位置 falls back to the price percentile (近 N 週); a name with no growth estimate of its own shows the peer-median growth (同業增速推估、非目標價, non-contracted order base); the APLD annual pair now follows the newest period across revenue tags; a checked one-day price jump keeps the last close and prints its note; English names from the SEC title. Additive `u4` on company cards, `pe` and `pk` on estimate blocks, `on` on quotes, `hv30` on price rows; no new blob.
- Ops: the heartbeat cron survives a standard install (4 crons); outcome temp files are deleted after use and swept (24 h); the company view model is sealed as up to 3 hash-routed shards (102 tries per cycle, 630 other-products cap owner-approved D2); same-day rollback to v3.5.7 lowers the cadence reservation 102 to 96 (`v342_rollback_state.py --target-scripts-dir`); the renderer keeps `V352_UX` from the live config; `tools/golive/build_v342_package.py` builds the B37 package from the repository (same zip bytes as the 3.5.7 package when run on its commit); the installers read the version from the package (no per-release edit); Yahoo fundamentals-timeseries is rights-gated (`operator_accepted_unlicensed`); the pytest baseline is green. `/health` reports `product_version: "3.5.8"`. Flag `V352_UX` stays OFF in every shipped config.

## v3.5.7 (v3.5.6 + UX view-model and source-coverage branches) — candidate, not released

- Merges v3.5.7-ux (company view model within the 85 KB budget, no blank markers) and v3.5.7-src (Nasdaq fetchers through curl_cffi, non-SEC fundamentals collector, jump-masked outliers). `/health` reports `product_version: "3.5.7"`. Flag `V352_UX` stays OFF in every shipped config (live ON comes from the private config).

## v3.5.6 (v3.5.5 + PIT quarantine, carry fixes, green baseline) — candidate, not released

- Merges v3.5.6-pit (point-in-time quarantine in the collector), v3.5.6-carry (lookup and metrics carry fixes) and v3.5.6-base (stale tests fixed, tests only). `/health` reports `product_version: "3.5.6"`; package and installer names move to `3.5.6`. `V352_UX` is still set in no shipped config (default OFF).

## Deploy order and rollback notes by version (moved from the go-live runbook, condensed)

The rollback order itself is [RUNBOOK](RUNBOOK.md) B3. Rule for every entry: Worker first and alone, read back at 100 percent, then the seal; never roll the Worker back alone while the pointer names a seal the older Worker cannot read.

- **v3.5.4**: the ledger enforces 549 PUTs per UTC day (`PUT_DAILY_LIMIT`); the file keeps cap 600. L1 starts only at minute 22 UTC; `run_v345_offslot_collect.ps1 -OfflineCheck` prints the STALE lines.
- **v3.5.2 and v3.5.3**: seals add keys only inside existing blobs and no lazy key, so a Worker-only rollback to the previous version is safe (`cloud/test/v352-old-worker-contract.test.ts` is the contract; a seal change that fails it brings the full order back). Flag `V352_UX` (default OFF, shipped OFF): set `V352_UX = "1"` in the private rendered config, deploy, read back; revert by removing it. It changes cards only, never sealed data.
- **v3.5.1**: the seal gains the lazy key `v213:vm:company-deep:v1` and the company view model is split (16 blobs, 96 tries per slot). A v3.5.0.x Worker rejects the whole seal that lists the deep key, so a Worker-only rollback is a full sealed-answer outage: Contain, stop the task, KV restore and verify, 60 s, pointer readback (pre-install seal without the deep key), Worker rollback, runtime Rollback. After a Worker-only mistake, fast forward by deploying the 3.5.1 Worker again. No production switch exists for `V351_SPLIT_COMPANY` or `V351_SEAL_METRICS` (local runs and L1 only).
- **v3.5.0**: `sc` rides inside existing blobs (no key); the cron list stays at 4 and the 3-cron render also passes the binding check. The scorecard ledger is written only by the off-slot collector.
- **v3.4.9**: no new key; `dc`, `bd` and the L4 label sit inside the Top20 and company blobs (dropped first when a blob would exceed 100 KB; `V347_SEAL_EXTRAS=0` stops them). 4th cron `40 * * * *` (heartbeat). Keep a 3-cron render for a v3.4.7 or v3.4.8 rollback. The free plan allows 5 cron triggers per account.
- **v3.4.8**: quote `q`/`nq`, rotation `rot` and non-US rows `lk` sit inside the Top20 and company blobs; a v3.4.7 Worker ignores them (`cloud/test/v348-quote.test.ts`).
- **v3.4.7**: the `l13f` block sits inside the Top20 blob; its input is written by the off-slot job `leopold_13f`, never by the slot. `V347_SEAL_EXTRAS=0` stops sealing it.
- **v3.4.6**: flags `V346_SEAL_LADDERS` and `V346_SEAL_PRICES` default ON, no production switch (the task environment is not managed). A v3.4.5 Worker refuses a CANADA price shard: Contain, KV restore, then Worker. The collector task registers ENABLED (`-KeepCollectorDisabled` keeps it off) and runs the `nonus_revenue` and `prices_fx` jobs.
- **v3.4.5**: ledger cap 600; Rollback downgrades the ledger and cadence state to cap 240 for v3.4.4. A v3.4.4 Worker rejects every sealed answer once a v3.4.5 seal is live (keys `v213:vm:*`, `v213:13f:*`, `v213:scorecard:v1`, `v213:estimates:v1*`, `v213:options:v2:s3`/`:s4`, `prices:v1:*`), so KV restore and verify come before the Worker rollback.
- **v3.4.4**: Top20 Flex carousels, macro industry product (eager key `v213:macro-industry:latest`, 100 KB or less), rich-menu routes, dynamic `/health` `sweden` flag. Deploy the Worker first and alone.
- **v3.4.3**: the seal may list `v213:options:v2:s1` and `:s2`; a v3.4.2 Worker rejects that whole seal, so the publisher never runs a slot against an old Worker. 20 PUTs per cycle; day cap 240 unchanged at the time.
- **v3.4.2**: go-live wrapper `tools/golive/v342.ps1`, 15-object SEC seal, rule "not green by 00:57Z means the new task stays disabled and the old runtime keeps running".

## v3.5.5 (v3.5.4 + withdrawn forecast prices) — candidate, not released

- Analyst target prices, EPS scenarios, 爆發力 and every forecast price or score figure are withdrawn on every path (revenue and order facts stay). `/health` reports `product_version: "3.5.5"`; package and installer names move to `3.5.5`. `V352_UX` is still set in no shipped config (default OFF).

## v3.5.4 (v3.5.3 + investor-facing correctness) — candidate, not released

- The 12M model price return is withdrawn everywhere (publisher `card_block`: `est.px` is null, `est.pb`/`est.ph` are gone, the company block carries a named reason; the old Workers print no figure). Replaced by the fact `估值位置：P/S 在自身兩年 N% 分位` (`pp`). No score text on any flag-OFF card or text. A capped (+100% clamp) or cyclical (inventory growth above revenue growth, or the memory layer) revenue estimate is not extrapolated: the card shows `近 12 月營收年增 +N%（不外推）` (`fy`). 8-K tags add 1.03, 2.04, 4.01 (利空) and 5.01 (中性). Top20 title `SEC 財報成長 Top20（觀察池 N 檔）`. Gross margin falls back to (revenue - cost of revenue) / revenue.
- `/health` reports `product_version: "3.5.4"`; package and installer names move to `3.5.4`. `V352_UX` is still set in no shipped config (default OFF); ops: r5 receipt fails closed, 549 PUT daily limit, collector STALE signal, L1 `:22` start rule and collector neutralization; R48 N1 (inventory anchor after the sealed basis) and N2 (no forecast prefix on a reported YoY fact) fixed.
- The flag-OFF output changes on purpose: `cloud/test/v354-flag-off-change.test.ts` lists every changed line against 74f25ca and replaces the byte identity test of 3.5.3.

## v3.5.3 (v3.5.2 + card polish and Top20 price band) — flag V352_UX, default OFF (candidate, not released)

- `/health` reports `product_version: "3.5.3"`; package and installer names move to `3.5.3`. `V352_UX` is still set in no shipped config: flag OFF output is byte-identical to 3.5.2 (contract test).
- Behind the flag: one section header component, range bar end labels, same-day same-title events collapse, 點開看原文 source link, Top20 row price band as additive `est.pb`/`est.ph` keys, lighter list bubble, backtest band over 100 points withheld (R45 P3-1..3 fixed).

## v3.5.2 (v3.5.1 + UX, news radar, macro and options, replica) — flag V352_UX, default OFF (candidate, not released)

- `/health` reports `product_version: "3.5.2"`; package and installer names move to `3.5.2`. `V352_UX` is set in no shipped config: with it unset every card and text is the v3.5.1 one, byte for byte; the owner switches it on later.
- Real data behind the flag: Top20 12M growth as the additive `rg` key (a v3.5.1 reader still renders every estimate line), gross margin, 8-K items (only 4.02, 3.01, 2.06 are 利空) and radar heat in the deep block, r5 receipt display, Serenity public-data replica, news radar collector.
- 8-K items (R44 C-1/C-2): one item takes one slot (its newest row, an 8-K/A counts with its original); the bad-news items first, each group newest first.

## v3.5.1 (v3.5.0.3 + P1 metrics and design system) — owner metrics on Top20 and company cards, split company blob (candidate, not released)

- `/health` reports `product_version: "3.5.1"`; package and installer names move to `3.5.1`.
- M1 `scripts/v351_metrics.py`: ROIC, ROE, debt ratio, net debt/EBITDA, FCF TTM and margin, 2Y revenue CAGR, 2Y annualised price return, prepayment coverage; each `[value, period end, filed]` or a named reason; sealed as `mx` inside the existing core cards and Top20 rows (`V351_SEAL_METRICS=0` turns it off).
- M2 the company blob is split: core `v213:vm:company:v1[:s1-4]` and deep `v213:vm:company-deep:v1` (own schema, own `as_of` day, no cross-key lock, SHA-deduped within a day). A v3.5.0.x Worker refuses a seal that lists the deep key (fail closed), so a rollback is the whole RUNBOOK B3 order (7.1, 7.2 KV restore, 7.3 Worker, 7.4 runtime), never the Worker alone; the split stays on. Per cycle 16 blobs / 96 PUTs (was 15 / 93); worst projected day 516 PUTs (< 550).
- M3-M6 design system (section titles with separators, grey pills, bold KPIs, grey footnotes, token colours) on Top20, company, macro and options cards; Top20 rows in two lines (22 bubbles, 5 messages); company card metrics block; zero-move grey and amber alerts kept. Previews in `docs/v351-card-previews/`.

## v3.5.0.3 (v3.5.0.2 + T2 research code) — Serenity r5 research code and R24 fixes (candidate, not released)

- `/health` reports `product_version: "3.5.0.3"`; package and installer names move to `3.5.0.3`.
- Collector: R24-01..06 fixes (SPAC/1.03 order, FPI acquisitions, backtest-member listing evidence, OTC members, bulk-file delete after PIT write, SPAC name fallback); terms schema bump re-asks once. Offline research code (r5 rows, walk-forward backtest, score, research price/universe stages); not wired to the Worker.

## v3.5.0.2 (v3.5.0.1 + T1 collector) — full-SEC point-in-time universe collector (candidate, not released)

- `/health` reports `product_version: "3.5.0.2"`; package and installer names move to `3.5.0.2`.
- Collector only (R24 PASS on a5c7a08): PIT store, SEC full-index historical members, universe_prices job; no Worker or seal change beyond the version string.

## v3.5.0.1 (v3.5.0b) — P0 fixes: method labels, non-US options route, design tokens (candidate, not released)

- `/health` reports `product_version: "3.5.0.1"`; package and installer names move to `3.5.0.1`.
- B1: estimate method labels show the Chinese name only (no internal code, no 資料暫不可用 on a row with a value); band reasons are translated.
- B2: a Nasdaq Stockholm chain read failure answers with the rights-matrix reason (SIVE and SIVE.ST, weekly and monthly); US unchanged.
- B3: `cloud/src/v213/design-tokens.ts` names the colours (Taiwan convention: up red, down green); the core/deep blob contract is documented where the company blob is written.

## v3.5.0 — estimate scorecard, heartbeat cron prep, minimal docs (candidate, not released)

- `/health` reports `product_version: "3.5.0"`; package and installer names move to `3.5.0`.
- 15 (T16): `scripts/estimate_scorecard.py` appends every sealed estimate (ticker, method, 6M or 12M horizon, value, band, as_of, seal run) to the local ledger `data/cache/estimate_scorecard/ledger.jsonl` (append-only, one row per ticker, method, horizon and anchor quarter or month) and scores it when the actual arrives (quarterly revenue from companyfacts, weekly closes from the price cache); `scored.json` rides in the existing blobs: `sc` inside the card's `estimate_ladders` block and one `sc` line on the Top20 view model (`cloud/src/v213/v350-scorecard.ts`). No new blob; a v3.4.9 Worker ignores `sc` (`cloud/test/v350-scorecard.test.ts`). The scoring step runs at the end of the hourly off-slot collector run.
- C: `tests/test_v350_heartbeat_cron.py` renders the 4-cron and the 3-cron Worker config offline and passes both through `verify_worker_binding`.
- 16 (T15): Markdown reduced to README (index), AGENTS, CLAUDE, SECURITY (carries the boundary markers), CHANGELOG, RUNBOOK, STATE/STATUS, the protected docs and the skills; the documentation gates read them; unreferenced scripts and 5 retired workflows removed.

## v3.4.9 — deep company card, M&A, ATM, order news, options (candidate, not released)

- `/health` reports `product_version: "3.4.9"`; package and installer names move to `3.4.9`. The Worker template lists a 4th cron, `40 * * * *` (heartbeat: one owner push per stale sealed pointer, DO key = run id + the UTC hour it first went stale; a KV read failure is its own status, one push per UTC day). `v342_cycle.verify_worker_binding` accepts the 3 slot crons or the 3 plus the heartbeat cron, so a rendered 3-cron config stays valid for a v3.4.8 rollback; the account's cron count is checked before deploy (free plan: 5 per account).
- 8 (T12): the company card gets a sourced block `dc` (`scripts/v349_seal_blocks.py`, `cloud/src/v213/v349-deep.ts`): layer, 13F position change (a lead, not a company fact), public events, registered corporate action, M&A filings, ATM, order news, options. Every line names its date and, for SEC documents, links the filing; a key that fails validation is dropped on its own. It rides inside the existing company blob (no new blob, no PUT) and is dropped first when the blob would exceed 100 KB; a v3.4.8 Worker ignores it (`cloud/test/v349-payload-contract.test.ts`).
- 9 / 10 / 12: one new off-slot job `sec_filings` (`scripts/v345_collect.py`, `scripts/sec_filings_t12.py`; daily, SEC lock + limiter <= 8 req/s + shared deadline + 800-request cap, no KV): merger forms (425, DEFM14A, PREM14A, S-4, SC TO-T, SC 14D9; 30 days), shelf (S-3 cover ceiling, S-3ASR none), newest 424B5 (ATM only when the words sit on its cover, program size via the T09a parser), 10-Q ATM sale (XBRL tag, else the company's own sentence), and the 8-K Item 1.01 / 7.01 / 8.01 + Ex.99 sentences about an order, supply agreement, backlog or award that carry an amount or a named customer and none of the financing, credit, loan, notes, underwriting, ATM, lease, litigation words. No remaining-balance figure is computed. The seal adds the thesis_phase entry-block reason (ATM_BLOCK >= 50 %, ATM_OVERHANG >= 5 % of the sealed market cap, UNKNOWN when size or cap is missing).
- 11: the L4 order estimate counts customer deposits (us-gaap `CustomerDepositsCurrent`/`Noncurrent`) beside the contract liability (us-gaap `ContractWithCustomerLiability` or its parts, ifrs-full `ContractLiabilities`) at one balance date and is labelled `預收款/合約負債(不是訂單)`; the Worker still accepts the v3.4.8 L4 wording, and a v3.4.8 Worker drops the estimate block of a card that carries the new L4 label (the card renders without it).
- 13: Top20 rows carry markers `bd` (13F / ATM / 併購 / 訂單消息) exactly when the card has the sourced line. 14: every US cohort name has its weekly and monthly cycle (IV and delta with the existing model label, or the sealed reason), every non-US name the options rights-matrix reason; no crawler was added.
- Per-commit L0: pins byte-identical, `test_v35_kv_budget` below 550 PUTs a day with no extra blob.

## v3.4.8 — quotes, rotation, non-US lookup (candidate, not released)

- `/health` reports `product_version: "3.4.8"`; package and installer names move to `3.4.8`.
- T11a/T11b (all-SEC universe, quarterly rotation with hysteresis): F05 universe ranks carry `SEC 分數代理，未經人工層級驗證` until the anchor audit passes (>= 70% of the 40 anchors in the same layer; `classified_pct` is no gate); F06 a cycle is complete only when no record is older than the 7-day floor and none is `FETCH_FAILED`, a partial run keeps the last complete rotation and the last good record.
- 8a: the sealed T05 quote (price, quote date, market cap, 6M/1Y return) rides in the existing Top20 and company view-model blobs (`q`, or `nq` with the named reason) and renders on Top20 rows and the company card; the report-level `price_state` stays `NO_QUOTE`, so a v3.4.7 Worker reads a v3.4.8 seal and a v3.4.8 Worker reads a v3.4.7 seal (`cloud/test/v348-quote.test.ts`).
- 8b: PS_HISTORY_SHORT came from the companyfacts collector: the 4 GiB size eviction dropped about two thirds of the universe, cohort files included, so the P/S band flip-flopped between slots. The capturer cohort is fetched first every run and is exempt from the size eviction (R1 F02). A P/S band too wide to show stays rejected with its reason (R1 F03: no narrower fallback); a quoted name with short P/S history says so instead of 無報價.
- 5b: the T11b rotation block (`rot`: reason per rank move, proxy label) rides in the Top20 view model, shows on Top20 rows and under the macro Top5. 6 (T13): the reviewed non-US lookup (`lk` in the company blob: LSE, Nordic, JP, KR, TW, CA; IQE / IQE.L, SIVE / SIVE.ST) answers; an unknown symbol gets `UNKNOWN_SYMBOL`; ISIN stays empty (no source in tree).
- R1: a symbol whose last bar is older than 7 days is `NO_QUOTE` (`QUOTE_STALE`); the v3.4.7 contract test renders the v3.4.8 body with `lk` and `rot`. The heartbeat cron moves to v3.4.9.

## v3.4.7 — Serenity / Leopold rules (candidate, not released)

- `/health` reports `product_version: "3.4.7"`. Package and installer names move to `3.4.7`; the L1 harness expects the `investor-intelligence-3.4.7.*` names.
- Collector: one failing non-SEC identity feed (live: `nasdaq-stockholm-main` HTTPError) now degrades `identity_shards` (exit 2, `degraded_feeds` names it, retried daily) instead of failing the job; the status names both reasons when the US fallback holds as well; `--offline-check` reads the cache name each job writes (`prices_fx` -> `data/cache/prices/latest.json`).
- T10 Leopold 13F (`scripts/leopold_13f_t10.py`, imports the byte-pinned `scripts/leopold_positions.py`, `config/leopold-13f-panel-v1.json`): every 13F-HR period of Situational Awareness LP with QoQ NEW/ADD/TRIM/EXIT on long shares plus call underlying (puts reported apart), the 45-day lag (weekend deadline rolls to Monday), a fixed 7-filer AI/technology 13F panel, 13D/G reconciliation (13G schema included), complete CUSIP map (58 of 58); the SALP-2026-07-30 review is closed by the 2026-09-30 13F.
- T09a/T09b (`scripts/serenity_data_t09a.py`, `serenity_rules_r4.py`, `serenity_backtest_r4.py`, `serenity_build_rows_r4.py`, `config/serenity-rules-r4-v1.json`, `config/serenity-r4-receipt-v1.json`): survivorship-safe universe from the EDGAR form index, 424B5/S-3 dilution parser, thesis-killer flags; the frozen r4 rules (SEC data only, invariance-tested) with a walk-forward point-in-time backtest (fit 2019-2023, test 2024-2026), three treatments (terminal -100 %, terminal excluded, terminal and silent non-filers -100 %) and the KEPT / KEPT_MARGINAL / DROPPED receipt, rebuilt offline from the cached inputs by `serenity_build_rows_r4.py`. Price rules stay UNVALIDATED (no prices in the SEC/BLS-only data); R11/R12 are UNDEFINED.
- Seal: the `l13f` block rides inside the existing Top20 view model (no new blob; per-cycle limits unchanged); L0: `cloud/test/v347-payload-contract.test.ts` (v3.4.6 <-> v3.4.7), budget test below 550 PUTs/day.
- Worker banner (production route `v342SecLineAnswer`: view-model and report cards, Top20, company, 瓶頸詳情; `cloud/src/v213/report-age.ts` `dataTimeText`): every sealed SEC card shows `資料時間`, plus `舊資料` when the seal is older than one slot interval plus grace (`SEAL_STALE_AFTER_MS`, 9 h). No payload field; `cloud/test/v347-stale-banner.test.ts`.
- Collector: new daily `leopold_13f` job (`scripts/v345_collect.py`: skip-if-fresh 20 h, SEC lock and limiter, 400-request cap, deadline) writes `data/cache/leopold_13f_t10_latest.json`, the cache the `l13f` block reads; the slot never calls SEC for it. `scripts/leopold_positions.py` stays byte-identical to v3.4.6 (pinned by the v3.4.2 SEC core; `tests/test_v347_pins.py`).

## v3.4.6 R2 — ledgers, L1 collector, deadline (candidate, not released)

- `/health` reports `product_version: "3.4.6"`. Package and installer names move to `3.4.6`; L1 harness expects the `investor-intelligence-3.4.6.*` names.
- T04a ledgers (6-K accessions, TW monthly history) are never dropped for age (schema + sha only); the max age applies to the derived bases. prices_fx is skipped when under 5 min of the 40 min collector deadline remain.
- L1 harness neutralizes the `<task>-collect` trigger after Install and checks that no harness collector trigger stays enabled.

## v3.4.6 R1 — review fixes (candidate, not released)

- Per-cycle PUT budget 93 (price shards counted: `v342_cadence.PRICE_MARKETS`, `CYCLE_BLOBS_MAX` 15; market_prices partition 135, options 75); the L0 budget test reads the cycle constants. Rollback tool accepts spent*93 as well as spent*66.
- Collector: T04a revenue and T05 price/FX jobs, 40 min deadline, no sleep in the SEC lock, rights gate per source; Install enables the collector task.
- render-check no longer swaps `globalThis.fetch`; slot-failure alert is keyed by UTC hour; price growth gets its own walk-forward backtest and a plausibility gate.

## v3.4.5 — T02 platform capacity (candidate, not released)

- Capacity: per-cycle SEC PUT budget 66 (cadence `reserved_tries` spent*66), UTC-day PUT ledger cap 600 (v3.4.2-v3.4.4 ledgers at cap 240 are migrated once under the ledger lock, backup `put-ledger.json.cap-<old>.<utc_day>.bak`), lazy keys up to 128 per publication.
- Rollback downgrade: `tools/golive/v342_rollback_state.py` (run by `v342.ps1` Do-Rollback and the Install-failure auto rollback) rewrites the ledger to cap 240 / used = min(used, 240) on the same UTC day and a same-day cadence-state spent*66 to spent*60, so the restored v3.4.4 runtime reads both. Return to v3.4.4 by Rollback only.
- Off-slot SEC companyfacts collector (`scripts/v345_collect.py`, `scripts/run_v345_offslot_collect.ps1`, shared lock `scripts/v345_sec_lock.py`): registered DISABLED by default, never runs in the 00/01/08/09/16/17 :20 windows; cache under `<install base>\Cache\sec_companyfacts` outside the runtime.
- View models: `scripts/v345_view_models.py` and `cloud/src/v213/v345-view-models.ts`.
- Rights pins: `config/public-data-provider-rights-v1.json` and `scripts/public_data_provider_gate.py` (gate not yet wired into the collector).
- `/health` reports `product_version: "3.4.5"`. Package and installer names move to `3.4.5`. Go-live L1 harness updated to the cap-600 / rollback-downgrade contract.

## v3.4.4 — UI restore 1: Top20 Flex, macro industry product, rich-menu contract (candidate, not released)

- Top20 Flex restored: `Top20` / `每日TOP20榜單` answers with the v3.4.0 Flex visual design (`v342-top20-card.ts`: summary bubble + 20 company bubbles packed into 5 carousels, validated by `assertLineMessages`, honest `NO_QUOTE` / `未提供` fields, zero fabricated price/return/forecast). Plain text remains only for `Top20 文字`, `V213_LINE_PRESENTATION=text`, or fallback on Flex build failure. Removed the stale header claim that options are paused/out of scope.
- Macro industry product restored: `v342_cycle.py` runs `industry_rotation.py --refresh --if-older-than-hours 20` as a best-effort subprocess (skipped when cached file is fresh or `V343_OPTIONS_DISABLED=1`/`V344_MACRO_DISABLED=1`; failures never block the SEC seal; slot time budget intact). `v342_sec_seal.py` builds the v3.4.0 macro product via `build_v213_macro_industry_research.py` and seals it into the existing eager key `v213:macro-industry:latest` (<= 100 KB; PUT bounds 48 ranking + 12 market = 60/cycle, cap 240 unchanged). Worker (`v342-macro.ts`) routes `宏觀產業分析`, `TOP5產業總覽`, `宏觀產業卡片 <id>`, `宏觀產業深度化分析 <id>`, `當輪產業分布`, `宏觀資料說明`, `產業爆發榜` (showing cached rotation `as_of`); absent/stale/invalid answers with an honest macro card (`本輪資料未收錄` + as-of), never the free-form refusal.
- Rich-menu & command contract (`v342-menu.ts`): single source for `V342_RICH_MENU_ACTIONS` and `V342_HELP_TEXT`; every rich-menu button text and `選單`, `功能導覽`, `期權教學`, `全球期權來源狀態`, `系統狀態`, `瓶頸詳情 <T>`, `<T> 詳情` resolves on the v342 path without silent refusal.
- `/health` reports `product_version: "3.4.4"` and derives `sweden` from the sealed options snapshot (never hardcoded `PAUSED` when options are sealed). Package and installer names move to `3.4.4`.

## v3.4.3 — cards restored: company Flex card, bare tickers, option cards (candidate, not released)

- Company answers are LINE Flex cards (NO_QUOTE, SEC filing dates, not-investment-advice line kept; text stays as the fallback). A bare ticker (`AAOI`, `sive`) returns that card plus the option card when option data exists; a token is accepted only if it is in the 61-name SEC universe or in the sealed option data, with a stoplist and a 4-character minimum for lowercase. Anything else keeps the free-form refusal.
- Option cards return: the 01/09/17Z publication run now also runs `build_market_quotes_options.py` as a best-effort step (Yahoo, Nasdaq Nordic and Nasdaq US chains and the Alpha Vantage quote fallback, for option cards only; rights status `operator_accepted_unlicensed`, not a licence). `v213:options:v2` (plus shards `v213:options:v2:s1` and `:s2` when the rows exceed 100 KB; every body is at most 100 KB) and `v213:options-coverage:v1` are sealed as blobs (up to 19 objects, 20 PUTs, retry-inclusive 60 per cycle, 180 per day, UTC-day PUT cap 240 unchanged); `v213:quotes:v1` is never sealed. The Worker reads shards when the seal lists them and still reads the older single-key seal, so it can be deployed first. A company without an option row this round gets its card plus a text "本輪期權資料未收錄" with the option data time. The blobs are uploaded first; if that fails or the builder fails, the 15-object SEC-only seal is published instead and Top20 is never blocked.
- The SEC network guard stays on for every SEC step; the option builder is a separate process.
- Worker: the v342 option path accepts observations up to 8 h 30 min old (frozen v213 default stays 6 h elsewhere); stale text no longer claims PAUSED.
- Harness: no case may start from :50 to :05 of any hour. Package and installer names move to 3.4.3.
- Review round R2: an option-caused plan rejection or a spent slot time budget publishes the 15-object SEC-only seal in the same slot; per-cycle PUT figures come from one constant source (ranking 48 + option blobs 12 = 60, ledger cap 240); the coverage object counts every option shard; the option age limit is a per-call argument (no module global); live help and fallback texts come from one source and name bare tickers; routing precedence has a table test; the RUNBOOK states Worker first and no Worker-only rollback while a shard seal is live; Alpha Vantage rows are no longer owner-only for option cards (operator 2026-11-26, documented and tested).

## v3.4.2: SEC-core, AI-free (live 2026-11-26 08:39Z)

- Top20 is the SEC accession-bound 13-layer Serenity/Leopold/bottleneck screen, re-ranked unattended with no AI or local model. NO_QUOTE (no approved prices), Sweden PAUSED and guidance NOT_VERIFIED are explicit states, not zeroes.
- Publication at UTC 01/09/17 only: 16 PUTs per cycle (pointer last, readback), a UTC-day PUT ledger (cap 240) and an enable file. The hourly task `InvestorIntelligenceSealedFreshness` skips safely outside the slots; a busy operation lock exits 75 and spends no slot. KV account ceiling 950/day.
- LINE: Top20 and company text for the owner and friends; free-form Q&A removed; scheduled push stays disabled. The Worker serves reports up to 14 h old.
- Go-live kit: `tools/golive/v342.ps1` (Quiesce, Install, Verify, Rollback, Uninstall, Contain), `RUNBOOK.md`, `kv_snapshot.py`, `render_worker_config.py`, harness `tests/golive`.
- Package sha256 `b2ae53369c55893834460c7bd5ae5d487411abe534f93a80a03577fed3fa570f`. Option cards, the company card and bare tickers return in v3.4.3; the rest of the restore is planned as v3.5.
- Older entries (v3.4.1 and v3.4.0 candidates) were folded into this release; see Git history.

## v3.4.1 and v3.4.0 — folded into v3.4.2

- v3.4.1 (G1 candidate) and v3.4.0 (Stage 2 integrated candidate) were never released on their own; their changes shipped in v3.4.2. See Git history for details.

## v3.3.0 — historical source release

- See the immutable Git history and release receipts for source changes and acceptance in their original contexts.
- The 2026-11-09 read-only release-lane check found no attached GitHub assets for v3.3.0. Treat ZIP/download claims as unverified until release attachments, digests, manifest and post-download evidence pass.
- Old authorizations and old deployment versions do not authorize another all-friends rollout.

Do not use this page as a substitute for fixed-source tests, reviewer acceptance, signed release metadata or current operator permission.
