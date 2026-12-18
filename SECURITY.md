# Security policy / 安全政策

## 繁體中文安全摘要（v14.5.0）

- **支援範圍**：僅 [STATUS](state/STATUS.md) 所載且具不可變發布憑據之當期已驗收正式線版本具備運作狀態；單一原始碼分支或歷史封存壓縮包不自動視為受支援的正式線版本。
- **私密漏洞回報**：請透過 GitHub Private Vulnerability Reporting 或既核准之私密管道通報版本、影響範圍與最小非機密重現步驟；嚴禁於公開 Issue／PR 張貼密鑰、帳號或 KV 識別碼、個人投資組合／LINE 細節或完整攻擊載荷。
- **不可妥協邊界**：LINE 與 Cloudflare Worker 僅處理公開研究資料；IBKR 僅限本機唯讀，嚴禁流入 LINE、Worker、公開 KV 或模型上下文；零雲端推論、免費源失效封閉、禁止自動下單與付費回退；正式環境憑證、KV 寫入、排程、推播與部署一律須當次明確授權。
- **准入、延遲查詢與手動期權試算**：僅支援 `disabled` 與 `allowlist`，群組訊息與第一人稱財務揭露前置拒絕；全球延遲即時查詢 `V342_GLOBAL_LIVE_ENABLED` 預設 `"false"`（啟用時僅讀白名單公開 HTTPS 主機且零 KV 寫入）；手動期權試算僅接受封閉 `key=value`、零 KV 寫入並一律標註 `USER_SUPPLIED_NOT_VERIFIED`。

## Supported scope & vulnerability reporting

Only the **currently accepted and independently verified** release recorded in [STATUS](state/STATUS.md) with immutable receipts has actionable status; no SLA or legacy release support is promised. Report vulnerabilities privately via GitHub Private Vulnerability Reporting or an existing approved private channel (there is no public security mailbox in this repository, so none is invented). Never post credentials, account/KV IDs, private portfolio/LINE data, or exploit payloads in public issues.

## Non-negotiable boundaries & normative markers

LINE and Worker process public-only research data; IBKR is local read-only with zero path to LINE, Worker, public KV, or model context. Autonomous trading, cloud inference, and paid API fallbacks are forbidden. Live credential edits, KV writes, schedules, LINE delivery, and deployments require **explicit current-session authorization**. Checked by `scripts/security_check.py`:

```text
LINE_DATA_SCOPE=PUBLIC_ONLY
LINE_IBKR_BRIDGE=FORBIDDEN
LINE_PORTFOLIO_TOOLS=FORBIDDEN
LINE_PRIVATE_SYNC=FORBIDDEN
LINE_GROUP_ROOM=REJECTED
LINE_OWNER_DATA=FORBIDDEN
FREE_ONLY_MODE=FAIL_CLOSED
LINE_OPTIONS_SCOPE=PUBLIC_QUOTE_OBSERVATION_ONLY
LINE_POSITION_ELIGIBILITY=FORBIDDEN
LOCAL_POSITION_ANALYSIS=LOCAL_ONLY
IBKR_RUNTIME_SCOPE=LOCAL_READ_ONLY_ONLY
IBKR_TO_LINE=FORBIDDEN
IBKR_TO_WORKER=FORBIDDEN
IBKR_TO_PUBLIC_KV=FORBIDDEN
IBKR_TO_LINE_MODEL_CONTEXT=FORBIDDEN
IBKR_WRITE_PATHS=FORBIDDEN
CLOUD_INFERENCE=DISABLED
PAID_FALLBACK=FORBIDDEN
LINE_PUSH=DISABLED
GITHUB_HOSTED_RUNNERS=FORBIDDEN
```

Secrets reside strictly in protected machine environment variables or Cloudflare Worker Secrets. Tenant IDs are HMAC-derived across three isolated KV bindings (public, tenant-private, ephemeral-security). Optional delayed live lookup (`V342_GLOBAL_LIVE_ENABLED`) defaults to `"false"` (fail-closed) and performs zero KV writes over allowlisted public HTTPS hosts.

## Public-options-only LINE architecture & manual calculator

Only `disabled` and `allowlist` admission modes exist; non-allowlisted, group/room, and first-person financial disclosure events are dropped before reply, tool, memory, or KV rate-limit writes. Sealed public snapshots (`public_snapshot_metadata.json`, SHA-256 manifest, deterministic option tools; `scores_latest.json` unused) feed the Worker, and `/health` exposes only static safety posture. The ephemeral manual option calculator accepts a closed `key=value` schema, writes nothing to public KV or local models, and labels every response `USER_SUPPLIED_NOT_VERIFIED`.
