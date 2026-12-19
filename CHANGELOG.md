# Changelog / 更新紀錄

Changes here describe source history, not installed or Production equivalence. [STATUS](state/STATUS.md) is the acceptance ledger.

## v14.5.3 (2026-12-19: Stale Pool First / 過期觀察池優先)
- **繁中**：觀察池逾 `8h` 時，離峰先封存觀察池再跑收集；長時間關機後收集會用光任務時間，v14.5.2 首次實跑即因此逾時。
- **English**: an off-slot run seals a stale (`>8h`) pool before the collectors, which used the whole task budget after a long power-off (first v14.5.2 run timed out).

## v14.5.2 (2026-12-19: Boot Catch-Up / 開機補跑)
- **繁中**：Install 對台指 EOD 排程自動開 `StartWhenAvailable`；離峰收集只在時段真的執行中才讓開（看 `run.log` 的 `cycle` 結束行），補發後的 `:20` 即重算觀察池；觀察池封存一次補最多 5 個漏掉的交易日。
- **English**: Install sets `StartWhenAvailable` on the TAIFEX EOD task; off-slot only yields while a cycle is really running (finished `cycle` line in `run.log`), so the first `:20` after a catch-up refreshes the pool; pool seal replays up to 5 missed trading days.

## v14.5.1 (2026-12-18: Serenity Logic Only / 只留 Serenity 邏輯)
- **繁中**：停抓 Serenity 公開貼文（移除離峰後置步驟、`6h` 補抓、鏡像停更 stale 行與「Serenity 來源停更」卡片字樣）；貼文不再准入候選、不再寫入 `lead`／`lifecycle`／`source_view` 欄位；`serenity_lead_admission` 與 news radar `serenity` 設定刪除。r4 SEC 評分、階段引擎、稀釋 `>=20%`／ATM `>=50%` `BROKEN`、併購待完成排除、供應鏈領先圖皆不變；`model_version` 仍為 `"14.3.0"`，名單變動走每日上限。
- **English**: stop fetching Serenity public posts (off-slot post-step, `6h` refresh, mirror stale line and "source stalled" card text removed); posts no longer admit candidates or emit `lead`/`lifecycle`/`source_view`; `serenity_lead_admission` and news-radar `serenity` config deleted. Method rules unchanged; `model_version` stays `"14.3.0"`, membership changes roll in through daily caps.

## v14.5.0 (2026-12-18: A15 Zero-Blind-Spot Fixes / A15 零死角修補)
- **繁中**：時段只封存、失敗重試一次；離峰失敗計數；觀察池逾 `8h` 標示與 owner 告警；雷達無 Serenity 加分或繞過；死鏡像不標 `FRESH`；輪動稀釋／ATM 判 `BROKEN`；暴跌只標示（`A15-01..19`）。
- **English**: seal-only slot, one retry; off-slot failure counting; stale-pool flag and owner alert; no Serenity bonus; dead-mirror state; dilution/ATM `BROKEN`; drawdown flag only.

## v14.4.0 .. v3.4.2 (2026-11-22 .. 2026-12-18)
- Per-version notes (`CE-1..149`, `CE-V14-01..33`, `T1-60`, `PF-1..12`): `git show a4803846:CHANGELOG.md`.
