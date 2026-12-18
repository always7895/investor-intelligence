# Live receipt / 正式線現況帳本

Facts only. Procedures: [RUNBOOK](../RUNBOOK.md). History: [CHANGELOG](../CHANGELOG.md) (history lives in Git; older status text: `git show 38860e7:state/STATUS.md` from the v3.4.2 era). A file in Git never proves a deployment.

## 繁體中文現況摘要

- **正式線與候選**：正式線為 **v14.3.0**；候選 **v14.5.0**（含 v14.4.0 與 A15），未推送、未部署。

| Field | Value |
|---|---|
| Live baseline | **v14.3.0**, commit `127cfd1a` (master-reported) |
| v14.5.0 candidate | `pytest` `792 passed, 82 subtests`; security/doc gates PASS; `tsc` `0`, `vitest` `123 passed`; L3 `13/13`; `<= 3,276,000 B`; `0` new KV keys, `PUTS_PER_CYCLE == 102`, `ACCOUNT_WORST == 870` |
| Slot | refresh + seal only (pool off-slot, stale flagged `pst`); one retry via `RECOVERY_MAX` |
| Alerts | pool/Serenity failures counted; stale lines in `run.log`; owner-only alert: pointer `> 9h` or pool `> 8h` |
| Flags & slots | push `"false"`, SEC-only `"true"`; slots UTC `01/09/17`, off-slot `:20`; `rotation.model_version = "14.3.0"` |

## Owner decisions (D1-D5) & release gates / 擁有者決議與發布閘門

- D1: `R5_TOP20` research-only; D2: market partition cap `630`; D3: Yahoo rights-gated; D4/D5: global Serenity Top20 + 10 buffer (`active_pool.json`), non-target-price research only (非目標價公開研究)。
- GitHub `main`, remote tags, releases, and live changes require explicit operator authorization. / 公開分支、遠端標籤、Release 與正式線變更皆須維運者明確授權。
