# Changelog / 更新紀錄

Changes here describe source history, not installed or Production equivalence. [STATUS](state/STATUS.md) is the acceptance ledger.

## v14.5.0 (2026-12-18: A15 Zero-Blind-Spot Fixes / A15 零死角修補)
- **繁中**：時段只封存並逐步記秒、失敗時段下一整點重試一次；離峰失敗計數、觀察池逾 `8h` 標示與 owner 告警；雷達無 Serenity 加分或繞過；死鏡像不標 `FRESH`；輪動稀釋／ATM 判 `BROKEN`；暴跌只標示不扣分（`A15-01..19`）。
- **English**: seal-only slot with step timing and one retry; off-slot failure counting, pool-staleness flag and owner alert; no Serenity bonus or bypass; dead-mirror state; rotation dilution/ATM `BROKEN`; drawdown is a flag only (`A15-01..19`).

## v14.4.0 .. v3.4.2 (2026-11-22 .. 2026-12-18)
- Per-version notes (`CE-1..149`, `CE-V14-01..33`, `T1-60`, `PF-1..12`): `git show a4803846:CHANGELOG.md`.
