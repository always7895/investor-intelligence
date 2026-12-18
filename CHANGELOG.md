# Changelog / 更新紀錄

Changes here describe source history, not installed or Production equivalence. [STATUS](state/STATUS.md) is the acceptance ledger.

## v14.5.0 (2026-12-18: A15 Zero-Blind-Spot Fixes / A15 零死角修補)
- **繁中**：時段只封存、`dynamic_pool` 移至離峰，`run.log` 逐步記秒，未確認指標的時段於下一整點 `:00-:14` 自動重試一次（`RECOVERY_MAX`）；離峰 `pool`／Serenity 失敗計入 `failed`，Worker `V21_HEARTBEAT_ALERT_ENABLED` 開啟（僅 owner）；雷達移除 Serenity lead/layer `+15` 加分；鏡像最新貼文逾 `7` 天標 `STALE`/`DEAD` 並於雷達卡註明；產業輪動稀釋 `>=20%` 判 `BROKEN`；瓶頸清單未篩申報標「增資狀態未篩」並補抓；`model_version` 維持 `14.3.0`（`A15-01..15,18,19`）。
- **English**: slot seals only (pool runs off-slot), per-step `run.log` seconds, one automatic retry of an unconfirmed slot at the next hour `:00-:14` within `RECOVERY_MAX`; pool/Serenity failures count as off-slot failures; owner-only heartbeat alert flag; radar ranking without lead/layer bonus; dead-mirror `retrieval_status` and card note; rotation dilution `>=20%` is `BROKEN`; unscreened bottleneck label and filings fetch (`A15-01..15,18,19`).

## v14.4.0 .. v14.0.0 (2026-12-16 .. 2026-12-18)
- **v14.4.0 (`CE-V14-29..33`)**: `pit_eval_cache` commits every `1,000` symbols, 6h `@aleabitoreddit` post-step, stalest-first collectors with tighter TTLs, history-labelled eviction banner, `12h` `options_universe.json`.
- **v14.3.0 (`CE-V14-28`)**: intraday `refresh_numbers` for radar/watchlist, unified `小型股與瓶頸股雷達` card, `ASML.AS` canonicalization, `瓶頸 ASML` routing.
- **v14.2.0 (`CE-V14-24..27`)**: off-slot `refresh_dynamic_pool` pre-warm and day-by-day atomic catch-up; catalog-first strict `HARDWARE_SUPPLY_BOTTLENECK` `bnk` (`瓶頸 動態`, `瓶頸 <TICKER>`); `RADAR_KEYS` `sic`; 45k global cashtags.
- **v14.1.0 (`CE-V14-16..23`)**: 4 walrus `UnboundLocalError` fixes, monthly Nasdaq fallback, 24h `@aleabitoreddit` sync, per-share dilution relief, Q1 `INFLECTION_BRIDGE_CONFIRMED`, NT cure, `SIC 6199` split.
- **v14.0.2 / v14.0.1 (`CE-V14-11..15`)**: 24/7 Yahoo + Nasdaq US/Nordic options, `8h30m` seal window, weekly/monthly syntax; B33 mock signature fix.
- **v14.0.0 (`CE-V14-01..10`, `PF-1..12`, `T49-60`)**: `159x-581x` warm scoring, `>50%` repo cut (`6,552,853 B -> <= 3,276,000 B`, `196` files; pruned paths at `git show v13.0.0:<path>`), 73-capturer stack, zero-new-KV-key `bnk` search.

## v13.0.0 .. v3.4.2 (2026-11-22 .. 2026-12-15)
- **v13.0.0 .. v11.0.0**: 76 supply-chain edges, cash-interest/lease restoration, archetype theses & synthetic GM guard, dual-PIT M&A release (`T46-48`, `v13.0.0`); any-slot rotation, `sticky_rank`, GP payback, 52/53w YoY, FX deflator, `compact_facts`, 297 localized sectors (`T41-45`, `v12.0.0`); US FPI overlay, split immunity, Sloan disc-ops, fill-only merge, semi-annual bridge, LSE xlsx (`T36-40`, `v11.0.0`).
- **v10.0.0 .. v3.4.2**: NT cure, subunit FX, atomic residual quarters (`v10.0.0`); Discovery Radar `rdr` (`v9.0.0`); M&A haircut (`v8.0.0`); 43-suffix `markets-v1.json` & 45k store (`CE-146..149`, `v7.0.0`); `pit_eval_cache.sqlite`, ROA Sloan, relative WC, HAC/Kelly, Global PIT SQLite, continuous v5 kernel, 22-industry rotation, 4-way options, `B37_V342_WIRED_PACKAGE_V1`, 102-PUT/cycle sealed KV (`600/day` UTC cap, `T1-35`, `CE-1..145`).
