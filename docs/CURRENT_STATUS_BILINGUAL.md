# Current status / 目前雙語狀態索引

## 繁體中文索引（v14.5.0）

- **最新壓縮包與正式線帳本**：請至 [GitHub Latest Release](https://github.com/always7895/investor-intelligence/releases/latest) 下載 `.zip`、`.manifest.json` 與 `SHA256SUMS`；現況見 [state/STATUS.md](../state/STATUS.md)，維運回滾程序見 [RUNBOOK.md](../RUNBOOK.md)。
- **v14.5.0 源碼候選（A15）**：時段只封存並逐步記秒、失敗時段下一整點自動重試一次、離峰失敗計數與 owner 心跳告警、雷達移除 Serenity 加分、死鏡像標示、輪動稀釋 `>=20%` 判 `BROKEN`、瓶頸未篩標示；全倉 `<= 3,276,000 B`（`CE-70 <= 2,700,000 B`），測試數見 [STATUS](../state/STATUS.md)。
- **安全、更新紀錄與證明**：見 [SECURITY.md](../SECURITY.md)、[CHANGELOG.md](../CHANGELOG.md) 與 [V400-FORMAL-INVARIANTS-PROOF.md](../reports/V400-FORMAL-INVARIANTS-PROOF.md)。

## English Status Index (v14.5.0)

- **Latest Release & Ledger**: Download `.zip`, `.manifest.json`, and `SHA256SUMS` from [GitHub Latest Release](https://github.com/always7895/investor-intelligence/releases/latest). Live receipt: [state/STATUS.md](../state/STATUS.md); procedures: [RUNBOOK.md](../RUNBOOK.md).
- **v14.5.0 source candidate (A15)**: seal-only slot with per-step seconds, one automatic retry of a failed slot, off-slot failure counting and owner heartbeat alert, radar without Serenity bonus, dead-mirror labelling, rotation dilution `>=20%` `BROKEN`, unscreened bottleneck label; footprint `<= 3,276,000 B` (`CE-70 <= 2,700,000 B`); test counts in [STATUS](../state/STATUS.md).
- **Security, Changelog & Proofs**: [SECURITY.md](../SECURITY.md), [CHANGELOG.md](../CHANGELOG.md), [V400-FORMAL-INVARIANTS-PROOF.md](../reports/V400-FORMAL-INVARIANTS-PROOF.md).
