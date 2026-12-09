# Security policy / 安全政策

## 繁體中文安全摘要（v6.1.1）

- **支援範圍**：僅 [STATUS](state/STATUS.md) 所載經獨立驗證生效之正式線版本具備運作狀態；單一原始碼分支或歷史封存檔不自動保證為正式維運版本。
- **私密漏洞回報**：請使用 GitHub Private Vulnerability Reporting 或既核准之私密管道回報影響範圍與最小重現步驟；嚴禁於公開 Issue 張貼密鑰、帳號識別碼、私密 LINE／投資組合細節或完整利用載荷。
- **不可妥協邊界**：LINE 與 Cloudflare Worker 僅處理公開研究資料；IBKR 僅限本機唯讀使用，嚴禁流入 LINE、Worker 或公開 KV；禁止自動下單、雲端模型推論與付費資料源回退；實機憑證異動、KV 寫入、排程與部署皆須當次明確授權。
- **公開期權與全球延遲查詢**：僅支援 `disabled` 與 `allowlist` 准入，群組訊息與第一人稱財務揭露於入口前置拒絕；全球延遲即時查詢 `V342_GLOBAL_LIVE_ENABLED` 預設為 `"false"`（失效封閉），啟用時僅能連線白名單公開 HTTPS 主機且對 KV 零寫入。

## Supported scope

Only the **currently accepted and independently verified** release, if any, has an actionable release status in [STATUS](state/STATUS.md) and its immutable release receipts. This source branch or a historical ZIP is not automatically a supported Production version. No response-time SLA or continuing support for old releases is promised here.

## Report a vulnerability privately

Use the repository's **private vulnerability reporting** workflow if it is enabled. Otherwise contact the repository maintainers using an existing approved private channel; there is **no verified public security mailbox in this repository**, so none is invented. Do **not** publish credentials, account identifiers, private portfolio/LINE details, exploitable secrets or full proof-of-concept payloads in a public GitHub issue.

Provide the affected source revision, impact, minimal non-secret reproduction and mitigation recommendation. The maintainers review severity, scope and disclosure before remediation/release.

## Non-negotiable boundaries

LINE and Worker use public-only research data; IBKR is local read-only with no link to LINE, public KV or model context. There is no autonomous trading and no paid API fallback. Real credential changes, KV writes, production schedules, live LINE messages and deployments require **explicit current-session authorization**. This page is guidance, not an execution mandate.

## Normative boundary markers

Checked by `scripts/security_check.py` (consolidated documentation boundary gate); removing one fails the gate.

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

Secrets live only in protected machine environment variables or Cloudflare Worker Secrets, never in source, JSON/TOML, logs, issues, screenshots or release archives. Tenant ids are HMAC-derived; the public, tenant-private and ephemeral-security state use three independent KV bindings. Group and room events are rejected, first-person financial disclosures are rejected before any tool or memory use, and the Worker never reads a portfolio. Optional global delayed live lookup (`V342_GLOBAL_LIVE_ENABLED`) defaults to `"false"` (fail-closed) and reads only allowlisted public HTTPS hosts with zero KV writes when enabled.

## Public-options-only LINE architecture

Only `disabled` and `allowlist` are supported admission modes. Events from a non-allowlisted source are silently ignored before any reply, tenant/event KV write or rate-limit write. Independent public snapshot artifacts feed the Worker. Legacy files such as `scores_latest.json` are not read. The freshness timestamp comes from `public_snapshot_metadata.json`. Public KV synchronization is validation-only by default. Each manifest entry contains the artifact byte count, source path and SHA-256. Public option chains are deterministic-tool-only. First-person financial disclosures are rejected before model use or memory storage. Local-model egress is exact-host allowlisted. The unauthenticated `/health` endpoint exposes only static safety posture.

## Manual option calculator

The ephemeral calculator accepts a closed `key=value` schema; the quote is not written to public KV and not sent to the local model. Every answer is marked USER_SUPPLIED_NOT_VERIFIED, and it does not fetch or verify a quote.

## 繁體中文安全政策與不可逾越邊界摘要

- **支援範圍**：僅對在 [STATUS](state/STATUS.md) 記載且具不可變發布憑據的「當期已驗收正式版本」適用運作保證；原始碼分支或歷史封存壓縮檔不自動視為受支援的正式線版本。
- **私密通報漏洞**：如發現安全性問題，請優先透過 GitHub Private Vulnerability Reporting 或經核可的私人管道通報，**嚴禁**在公開 Issue 或 PR 中張貼憑證、帳號或 KV 識別碼、個人投資組合／LINE 資訊或完整可利用之攻擊載荷。
- **系統安全紅線**：LINE 與 Cloudflare Worker 僅處理公開研究資料；IBKR 僅限本機唯讀，嚴禁連結至 LINE、公開 KV 或模型推論上下文；系統採用零雲端推論（`CLOUD_INFERENCE=DISABLED`）與免費模式 Fail-Closed 機制，絕不自動啟用付費回退或自主下單；正式環境憑證、KV 寫入、排程、實機推播與部署一律須當次明確授權。
- **手動期權試算邊界**：臨時計算器僅接受封閉鍵值格式且不寫入公開 KV 亦不送入本機模型，每筆回覆均標註 `USER_SUPPLIED_NOT_VERIFIED`，不代表即時報價驗證。

