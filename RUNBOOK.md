# RUNBOOK / 安裝與維運手冊（v13.0.0）

## 繁體中文快速摘要（v13.0.0）

- **取得發行包與前提**：可自 [GitHub Latest Release](https://github.com/always7895/investor-intelligence/releases/latest) 直接下載單一壓縮包 `investor-intelligence-<version>.zip`（含 `.manifest.json` 與 `SHA256SUMS`；v8.0.0 為源碼候選，已發行版以 Latest Release 為準），或自原始碼以 `tools\golive\build_v342_package.py --twice` 建置並核對 SHA-256；本機需 Windows PowerShell 5.1（`powershell.exe`，非 `pwsh`）、Python 3.12、Node 20+、已設置 `SEC_CONTACT_EMAIL` 且停用睡眠。
- **安裝、切換與回滾**：所有 `tools\golive\v342.ps1` 指令須於 `$Base` 以外路徑以 PowerShell 5.1 執行（依序 `kv_snapshot.py capture` -> `Quiesce` -> `Install -DryRun` -> `Install` -> 於 `cloud\` 執行 `wrangler deploy` -> `/health` -> `Verify`）；切換前備份與異常時皆依序先還原 KV 再行 Worker 回滾。

Install and operate Investor Intelligence on one Windows host. Every step has a command and a `Check:` line with the expected result. If a check does not match, stop and use section B6. Placeholders in angle brackets (`<ACCOUNT_ID>`, `<PUBLIC_CACHE_ID>`) are yours; never commit or paste them into logs.

**補發（v6.1.1）**：開機或排程遲到後，若同一 UTC 日有已過未發的時段（01/09/17），在 `:00-:14` 啟動的任務會補發一次並消耗所有錯過時段（正常時段發布也會一併消耗更早錯過的時段，故不會隔小時重複補發）；`:15` 之後不補發，隔小時再補。離峰收集器在 `cadence-state.json` 於 55 分鐘內被寫入時會以 `PUBLICATION_IN_FLIGHT` 跳過，避免與發布重疊。發布未啟用或 put ledger 不可讀時不嘗試補發（回 `CATCHUP_SKIPPED_PUBLICATION_UNAVAILABLE`，不寫 KV、不消耗時段）。不跨 UTC 日，每日上限仍為 3 次。
**Catch-up (v6.1.1)**: after a reboot or late start, if a UTC day has slots (01/09/17) already past and unspent, a task starting at `:00-:14` publishes once and consumes all missed slots (a normal slot publish also consumes earlier missed slots, so no repeat the next hour); from `:15` on it never catches up and the next hour does. The off-slot collector skips with `PUBLICATION_IN_FLIGHT` when `cadence-state.json` was written within 55 minutes, so the two never overlap. With publication disabled or the put ledger unreadable no catch-up is attempted (`CATCHUP_SKIPPED_PUBLICATION_UNAVAILABLE`, no KV write, no slot spent). Same UTC day only, still at most 3 cycles/day.
**v6.1.2 維運變更**：KV 讀回最多等待約 120 秒；若上一輪留下 `.ranking-pointer-pending.json`，下一輪同步會先比對 KV 現值並自動補完確認。每輪結果追加一行到 `data\v342-publication\run.log`（5 MB 輪替，只含固定代碼）。快照目錄保留最新 30 個。安裝後請執行一次 `scripts\set_taifex_eod_task_time.ps1`（預設 07:30，可先加 `-WhatIf`），讓 TAIFEX EOD 在發布方更新後才收取。安裝並驗證 v6.1.2 後可刪除 `V342.previous.*` 回滾副本。
**v6.2.0 維運變更**：新增設定 `config\supply-chain-lead-graph-v1.json`（安裝包已含，無新排程）；離峰收集遇 `IncompleteRead` 只重試一次並記為失敗、不中斷整輪；非美收集會補寫 PIT 庫缺的期間並維護 `filings_cursor`（首輪 `global_pit.sqlite` 列數會增加）；身分分片新增 SIX 瑞士與奧斯陸／里斯本／都柏林，選用來源失敗時沿用 30 天內上次成功的資料。安裝前可在執行環境的複本上唯讀重播：`python -B scripts\dynamic_pool.py global-top20 --root <V213Runtime 複本> --day <YYYY-MM-DD>`，確認前 20 名無同一發行人重複掛牌。
**v6.2.0 R2 維運變更**：`sec_filings` 快取保留 400 天，掃描觀察池＋365 天內退池美股＋池外前 120 名挑戰者（受既有請求預算限制，`complete` 只看前兩者）；SEC 重試的等待在鎖外；非美收集連續 8 次網路錯誤即停（`NETWORK_BREAKER`），`filings_cursor` 與同批財報同一交易提交；身分分片沿用失敗來源時一併沿用產業並輸出 `carried_forward_feeds`。供應鏈圖每條邊需 `verified_asof`（評估日之前才生效）且執行環境無此檔時讀發行包內建版。LINE 公司卡不再自動附期權，改由卡片「每週期權／每月期權」按鈕或輸入「代號 每週期權／每月期權」查詢。無新排程、無資料遷移。
**v6.2.0 operations**: new config `config\supply-chain-lead-graph-v1.json` (in the package, no new task); an off-slot `IncompleteRead` is retried once and then recorded as a failed collector without aborting the run; non-US collection backfills periods missing from the PIT store and maintains `filings_cursor` (the first run grows `global_pit.sqlite`); identity adds SIX Swiss and Oslo/Lisbon/Dublin, and a failed optional feed keeps its last good rows up to 30 days. Before install, replay read-only on a copy of the runtime: `python -B scripts\dynamic_pool.py global-top20 --root <copy of V213Runtime> --day <YYYY-MM-DD>` and check that no issuer holds two Top-20 seats.
**v6.2.0 R2 operations**: the `sec_filings` cache keeps records 400 days and screens the pool, US names evicted within 365 days and the top 120 out-of-pool challengers (inside the existing request budget; `complete` covers the first two only); SEC retry backoff sleeps outside the lock; non-US collection stops after 8 consecutive network errors (`NETWORK_BREAKER`) and commits `filings_cursor` in the same transaction as its rows; a carried-forward identity feed keeps its sectors and is reported in `carried_forward_feeds`. Supply-chain edges need `verified_asof` (active only on later evaluation days) and the packaged graph is read when the runtime has none. LINE company cards no longer attach options; the card's 每週期權 / 每月期權 buttons (or `<SYM> 每週期權` / `<SYM> 每月期權`) fetch them on demand. No new task, no data migration.
**v13.0.0 維運變更**：安裝後首次封存依 `rotation.model_version`（`13.0.0`）單次 `POOL_CUTOVER`（`changes 0`，0 新 KV 鍵、`PUTS_PER_CYCLE == 102`）：套用原型專屬主軸、業外利息與融資租賃資本支出還原、德股非歐元次級掛牌與雷達去重、FPI 防飢餓佇列（`tw_fund_priority_top = 25`）、PIT 訂單／合約負債直讀與宏觀最新時戳同步。
**v13.0.0 operations**: the first seal after install runs one `POOL_CUTOVER` to `rotation.model_version` `13.0.0` (`changes 0`, zero new KV keys, `PUTS_PER_CYCLE == 102`), activating archetype-specific theses, interest-windfall & finance-lease CapEx restoration, non-EUR Xetra & radar deduplication, anti-starvation FPI scheduling (`tw_fund_priority_top = 25`), PIT-direct order/deferred-revenue evidence, and newest-timestamp macro mirroring.
**v12.0.0 維運變更**：`real_pool` 改於任一發布時段（UTC `01/09/17`）執行，`rotation.model_version`（`12.0.0`）於安裝後首次封存單次重建觀察池（`POOL_CUTOVER`、當日 `changes 0`），`NO_CHANGE` 同步比對 `gt20`／`rdr` 摘要並重用半衰期內已存在之內容定址 blob。無新排程、0 個新 KV 鍵、`PUTS_PER_CYCLE` 維持 `102`。非美 `<5Q` 修補設 30 天冷卻並優先收集主要交易所美股 FPI（`20-F`/`40-F`），日線支援 `13..15` 字元代碼且於收盤後自動重抓更新，SEC `sec_pit` 透過 `.v12_compact_stamp` 自動增量升級至 `Theorem 45` 無損重編格式。

**v11.0.0 維運變更**：安裝後第一次 01 UTC 封存依 `rotation.model_version`（`11.0.0`）單次重建觀察池（`POOL_CUTOVER`、當日 `changes 0`）。無新排程、0 個新 KV 鍵、`PUTS_PER_CYCLE` 維持 `102`。`identity_shards` 改取倫敦證交所官方 `docs.londonstockexchange.com/reports/instruments/Instrument list.xlsx`（單次下載同時供 `lse-main-market` 與 `lse-aim`，並提取 ICB 產業與北歐五國產業）；`nonsec_fundamentals` 擴充美股 `20-F`/`40-F` 外國發行人季報子批次（`fpi_fund_batch_per_run = 40`，游標 `nonsec-timeseries-fpi` 與 `sec-edgar` 隔離）與半年報 `trailing*` 欄位；`universe_prices` 擷取拆股事件 `st["sp"]` 並對歷史未重定基之拆股日線執行每輪上限 50 檔自動修復。

**v8.0.0..v10.0.0 維運摘要**：`v8.0.0`/`v10.0.0` 皆透過 `rotation.model_version` 單次 `POOL_CUTOVER`（`changes 0`，0 新 KV 鍵、`PUTS_PER_CYCLE == 102`）；`v9.0.0` 將小型股 `discovery_radar` 以精簡 `rdr` 併入既有 `vm:top20`（`asof > 14d` 省略）；`v7.0.1` 新增 6h `tw_regulatory` 注意／處置收集器（詳見 [CHANGELOG](CHANGELOG.md)）。

**v7.0.0 維運變更**：新增設定 `config\markets-v1.json`（43 個交易所後綴的單一登錄檔，Python 與 Worker 共用，安裝包已含，無新排程）；非美基本面收集改為依市場分片儲存（上限 45,000 檔，重跑略過仍新鮮者）；身分分片多一個選用 Wikidata 交易所來源（`query.wikidata.org`，只補直接來源缺口，失敗即略過）；產業輪動輸出多 `treasury_yields`（`home.treasury.gov` 每日殖利率曲線，元月初自動改讀前一年，失敗即省略，不進公司分數）；台股注意／處置清單取不到時回傳未知，不視為乾淨。
**v6.4.0 維運變更**：首次完整評估會在 `Cache\` 建立單一加速庫 `pit_eval_cache.sqlite`（WAL，本機實測 29.2–36.3 MB；冷建約比未快取慢 20–40%，之後同一評估日熱跑約 2.52 s）；以檔案 mtime／大小、`global_pit.sqlite` stat、各表簽章與 `engine_sig`（程式碼＋設定）自動失效，收集器不需呼叫。可用 `II_FAST_CACHE_DIR` 指定目錄、`II_FAST_CACHE_DISABLE=1` 停用；目錄位於 `V213Runtime` 內會被拒用，加速庫缺失、毀損或唯讀時自動退回 `sec_pit\*.json.gz`、`bars\*.json` 與 `global_pit.sqlite` 原路徑，刪除即可重建。Wave 1 的 `sec_pit_slim.sqlite`／`bars_tail.sqlite` 不再使用，若存在可刪除。識別目錄新增上交所、深交所、B3 IBRA、NZX 選用來源（中國官方站 TLS 偶有逾時，該次跳過、30 天內沿用上次結果），SGX 加送 `Origin`／`Referer` 後恢復；LSE 舊 API 網域已失效，仍為選用。無新排程、無新 KV 鍵。
**v6.3.0 維運變更**：SEC PIT 允許清單新增 `PaymentsForRepurchaseOfCommonStock`、`PaymentsOfDividends(CommonStock)` 與 IFRS 買回／股利科目，安裝後下一次 `sec_bulk` 完整匯入才會在 `sec_pit` 出現美股回購與股利（之前全為 null），`sec_pit` 略增；`sec_universe` 紀錄對 Item 1 兩次以上提及 BNPL／消費信貸者加 `fk`（SIC 7389 據此走 `NON_OPERATING_FINANCIAL_SIC`，於紀錄刷新後生效）；`active_pool.json` 成員加 `shares_yoy`、`lead_confidence`，文件加 `lead_telemetry`；宏觀封存本體加 `serenity_context`（同一 KV 鍵，無新鍵），深度分析資本支出維度由下游需求節點的時點申報補上。無新排程或設定檔。安裝前在執行環境複本唯讀重播：`python -B scripts\dynamic_pool.py seal --root <複本> --out <空目錄>`，核對 Top20 與 `lead_telemetry`。
**v12.0.0 operations**: `real_pool` runs on any publication slot (`01/09/17 UTC`); the first seal after install re-baselines the pool once from `rotation.model_version` (`12.0.0`, `POOL_CUTOVER`, `changes 0`), while `NO_CHANGE` compares `gt20`/`rdr` digests and reuses live content-addressed blobs. No new task, zero new KV keys, `PUTS_PER_CYCLE` stays `102`. Non-US `<5Q` repairs cool down 30 days so major-exchange US FPIs (`20-F`/`40-F`) seed immediately, price bars admit `13..15`-char tickers and re-fetch post-close, and `sec_pit` upgrades incrementally via `.v12_compact_stamp` (`Theorem 45`).

**v11.0.0 operations**: the first 01 UTC seal after install re-baselines the pool once from `rotation.model_version` (`11.0.0`): `POOL_CUTOVER`, `changes 0`. No new task, zero new KV keys, `PUTS_PER_CYCLE` stays `102`. `identity_shards` switches LSE Main Market and AIM to LSE's official `docs.londonstockexchange.com/reports/instruments/Instrument list.xlsx` (one shared download plus ICB and Nasdaq Nordic sectors); `nonsec_fundamentals` adds a 40-symbol/run US FPI (`20-F`/`40-F`) sub-batch (`nonsec-timeseries-fpi` cursor isolated from `sec-edgar`) and semi-annual `trailing*` series; `universe_prices` records split events `st["sp"]` and repairs up to 50 split-unadjusted bar files per run.

**v8.0.0..v10.0.0 operations**: `v8.0.0`/`v10.0.0` re-baseline once on `rotation.model_version` (`POOL_CUTOVER`, `changes 0`, `0` new KV keys, `PUTS_PER_CYCLE == 102`); `v9.0.0` seals `discovery_radar` as compact `rdr` inside `vm:top20` (omitted when `asof > 14d`); `v7.0.1` adds 6h `tw_regulatory` notices (details in [CHANGELOG](CHANGELOG.md)).

**v7.0.0 operations**: new config `config\markets-v1.json` (one registry of 43 exchange suffixes shared by Python and the Worker; in the package, no new task); non-US fundamentals are stored per market (cap 45,000, a rerun skips fresh names); identity shards gain an optional Wikidata exchange feed (`query.wikidata.org`, fills gaps only, skipped on failure); the industry rotation output adds `treasury_yields` (daily `home.treasury.gov` curve, early January reads the prior year, omitted on failure, never a company score input); a missing TWSE/TPEx attention or disposition list reads as unknown, never clean.
**v6.4.0 operations**: the first full evaluation builds one cache, `Cache\pit_eval_cache.sqlite` (WAL, 29.2-36.3 MB here; the cold build is 20-40% slower than uncached, then a same-day warm run takes about 2.52 s). Rows invalidate themselves by file mtime/size, the `global_pit.sqlite` stat, table signatures and `engine_sig` (code + config); collectors no longer touch it. `II_FAST_CACHE_DIR` sets the directory and `II_FAST_CACHE_DISABLE=1` turns it off; a directory inside `V213Runtime` is refused, and a missing, corrupt or read-only cache falls back to `sec_pit\*.json.gz`, `bars\*.json` and `global_pit.sqlite` (deleting it is safe). Wave 1's `sec_pit_slim.sqlite` / `bars_tail.sqlite` are unused and can be deleted. The identity directory adds optional SSE, SZSE, B3 IBRA and NZX feeds (the China sites occasionally time out on TLS; that run skips them and carries the last copy for 30 days); SGX works again with `Origin`/`Referer`; the old LSE API domain no longer resolves and stays optional. No new task, no new KV key.
**v6.3.0 operations**: the SEC PIT allowlist adds `PaymentsForRepurchaseOfCommonStock`, `PaymentsOfDividends(CommonStock)` and the IFRS buyback / dividend concepts, so US buybacks and dividends (null until now) appear after the next full `sec_bulk` ingest (`sec_pit` grows slightly); `sec_universe` records whose Item 1 names a BNPL / consumer-lending keyword at least twice carry `fk` (a SIC 7389 issuer then takes `NON_OPERATING_FINANCIAL_SIC` once its record refreshes); `active_pool.json` members add `shares_yoy` and `lead_confidence` and the document adds `lead_telemetry`; the sealed macro body adds `serenity_context` (same KV key, no new key) and the deep-analysis capex dimension is filled from the PIT filings of the demand nodes feeding its leaders. No new task or config. Before install, replay read-only on a runtime copy: `python -B scripts\dynamic_pool.py seal --root <copy> --out <empty dir>` and check the Top20 and `lead_telemetry`.
**v6.1.2 operations**: KV readback waits up to ~120 s; a `.ranking-pointer-pending.json` left by an unconfirmed run is checked against the live KV value at the next sync and finished automatically. Each run appends one line to `data\v342-publication\run.log` (rotates at 5 MB, fixed codes only). The newest 30 snapshot dirs are kept. After install run `scripts\set_taifex_eod_task_time.ps1` once (default 07:30, add `-WhatIf` first) so the TAIFEX EOD run happens after the publisher's daily update. The `V342.previous.*` rollback copy can be deleted once v6.1.2 is verified.

Conventions: Windows PowerShell 5.1 (`powershell.exe`, not `pwsh`) for every wrapper call; the wrapper is `tools\golive\v342.ps1` (modes `Quiesce`, `Install`, `Verify`, `Rollback`, `Uninstall`, `Contain`). The shell must not sit under `$Base` during Install or Rollback (the wrapper refuses with `V342W_CWD_INSIDE_INSTALL_ROOT`). Version history: [CHANGELOG](CHANGELOG.md). Live state: [STATUS](state/STATUS.md).

```powershell
$Base = Join-Path $env:LOCALAPPDATA 'InvestorIntelligence'   # install root
$W    = '<clone>\tools\golive\v342.ps1'
$Bk   = 'D:\golive-backup\<UTC stamp>'      # new folder, not under $Base
$Snap = 'D:\golive-backup\<UTC stamp>-kv'   # new folder
$Pkg  = '<release dir>\investor-intelligence-<version>.zip'
$Cfg  = '<private dir outside $Base>\wrangler.rendered.toml'
```

## A. Install (zero to running)

### A1 Host prerequisites

```powershell
git --version; python --version; node --version
```
Check: Python 3.12.x, Node 20 or newer, Git prints a version. Python and Node must be on the Machine or User PATH (the scheduled task merges only those; Verify checks both).

```powershell
powercfg /query SCHEME_CURRENT SUB_SLEEP STANDBYIDLE
```
Check: AC power setting index `0x00000000` (never sleep). If not: `powercfg /change standby-timeout-ac 0`. A sleeping host misses slots.

```powershell
Get-ExecutionPolicy -List
```
Check: no scope is `AllSigned` or `Restricted` for `CurrentUser`/`LocalMachine`. Each wrapper call below passes `-ExecutionPolicy Bypass` itself; nothing to change.

```powershell
[Environment]::GetEnvironmentVariable('SEC_CONTACT_EMAIL','User')
```
Check: prints an email-shaped value (SEC fair-access User-Agent contact). If empty: `[Environment]::SetEnvironmentVariable('SEC_CONTACT_EMAIL','<your contact email>','User')`. The scheduled task reads only the User and Machine environment (Verify checks User, then Machine), never your shell. This runbook uses `-LogonType Interactive`: the task runs only while you are logged on (a logoff misses slots). The wrapper default S4U needs an elevated shell and fails closed otherwise.

```powershell
Get-Content Env:CLOUDFLARE_API_BASE_URL -ErrorAction SilentlyContinue; [Environment]::GetEnvironmentVariable('V342_CLOCK_UTC','User')
```
Check: both print nothing (Verify refuses a base-URL or clock override).

### A2 Code and package

```powershell
git clone <repo url> <clone>; Set-Location <clone>; git checkout <release branch or tag>
python scripts/security_check.py; python scripts/documentation_structure_gate.py
```
Check: both exit 0 (the doc gate prints `DOCUMENTATION STRUCTURE PASSED`).

Download `investor-intelligence-<version>.zip`, `investor-intelligence-<version>.manifest.json`, and `SHA256SUMS` directly from [GitHub Releases](https://github.com/always7895/investor-intelligence/releases/latest), or build deterministically from source:

```powershell
python tools/golive/build_v342_package.py --repo <clone> --rev HEAD --vendor-zip <prior package zip> --vendor-zip-sha256 <prior sha> --out <release dir> --twice
Get-FileHash -Algorithm SHA256 <release dir>\investor-intelligence-<version>.zip
```
Check: `twice_identical` is `true` from `build_v342_package.py`, and the ZIP hash equals the line for that ZIP in `SHA256SUMS` (a ZIP cannot carry its own hash). Put that value in `$Sha`; the wrapper compares it again at Install.

### A3 Cloudflare account, wrangler, KV

Create (or pick) a Cloudflare account and note `<ACCOUNT_ID>` (dashboard, Workers & Pages). Install the pinned wrangler and log in:
```powershell
Set-Location <clone>\cloud; npm ci --ignore-scripts --no-audit --no-fund
node node_modules\wrangler\bin\wrangler.js login
node node_modules\wrangler\bin\wrangler.js whoami
```
Check: `whoami` lists your account (it may print account details; do not share the output). The task user needs this OAuth login; `tools\golive\kv_snapshot.py` uses `CLOUDFLARE_API_TOKEN` when set (a token with Workers KV Storage edit rights on that account), otherwise the wrangler OAuth token file.

Create the three namespaces (public data, tenant-private, ephemeral security; they must be three different ids):
```powershell
foreach ($n in 'PUBLIC_CACHE','TENANT_PRIVATE_CACHE','EPHEMERAL_SECURITY_CACHE') { node node_modules\wrangler\bin\wrangler.js kv namespace create $n }
node node_modules\wrangler\bin\wrangler.js kv namespace list
```
Check: three namespaces are listed; copy each id from the create output. Pass `--remote` to any `kv key get`/`put` you run by hand against production.

Id wiring (the publisher is pinned to one public namespace id in code). Replace the existing id constant with `<PUBLIC_CACHE_ID>` in `scripts/sync_sealed_snapshot_kv.py` (`NS`), `tools/golive/kv_snapshot.py` (`DEFAULT_NS`) and `tools/golive/v342.ps1` (`$NS_ID`); commit that change on your release branch, then build the package (A2) from it.
```powershell
(Get-ChildItem scripts,tools -Recurse -File -Include *.py,*.ps1 | Select-String -SimpleMatch '<PUBLIC_CACHE_ID>' -List).Count
```
Check: `3`. The three ids must differ from each other.

Worker rendering input. The renderer takes the worker name and the three KV ids from a private "live" config. On a first install write a minimal one outside the repo and `$Base`:
```toml
name = "<your worker name>"
[vars]
V213_LINE_ACCESS_MODE = "owner_only"
V21_SCHEDULED_PUSH_ENABLED = "false"
V21_OWNER_PAIRING_ENABLED = "true"
[[kv_namespaces]]
binding = "PUBLIC_CACHE"
id = "<PUBLIC_CACHE_ID>"
[[kv_namespaces]]
binding = "TENANT_PRIVATE_CACHE"
id = "<TENANT_PRIVATE_CACHE_ID>"
[[kv_namespaces]]
binding = "EPHEMERAL_SECURITY_CACHE"
id = "<EPHEMERAL_SECURITY_CACHE_ID>"
```
```powershell
$Live = '<private dir>\wrangler.live.toml'
python <clone>\tools\golive\render_worker_config.py --template <clone>\cloud\wrangler.v342.production.template.toml --live $Live --out $Cfg
python <clone>\tools\golive\worker_config_diff.py --a $Live --b $Cfg
```
Check: `RENDER_OK sha256=...` and exit 0; the diff prints key names only. The rendered config has 4 crons (`0 2`, `0 10`, `0 18`, `40 * * * *`). The free plan allows 5 cron triggers per account across all Workers: count the others first (dashboard, Workers & Pages, Triggers). To use three crons, delete the fourth cron from a copy of the template before rendering (the publisher accepts both lists).

### A4 Quiesce (only when an older Investor Intelligence install exists)

```powershell
Get-ScheduledTask -TaskName 'InvestorIntelligence*' -ErrorAction SilentlyContinue | Select-Object TaskName,State
```
Check: empty on a clean host (skip A4). Otherwise, after the old hourly writer's run has ended:
```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File $W -Mode Quiesce -LogonType Interactive -InstallRoot $Base -BackupDir $Bk
```
Check: exit 0 and `quiesce\QUIESCE-COMPLETE.json` exists in `$Bk`. `V342W_QUIESCE_WRITER_RUNNING` means retry after the writer ends. The same `$Bk` is used by A5; Rollback restores the pre-quiesce task states from it.

### A5 Dry run, Install, Worker deploy

```powershell
$Sha = '<sha256 from A2>'
powershell.exe -NoProfile -ExecutionPolicy Bypass -File $W -Mode Install -LogonType Interactive -InstallRoot $Base -BackupDir $Bk -PackageZip $Pkg -ExpectedSha256 $Sha -WorkerConfig $Cfg -DryRun
```
Check: no `V342W_*` error; it prints the four Worker commands and changes nothing (verifies the ZIP hash and entry names, the config binding check, no process under the runtime path).

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File $W -Mode Install -LogonType Interactive -InstallRoot $Base -BackupDir $Bk -PackageZip $Pkg -ExpectedSha256 $Sha -WorkerConfig $Cfg
```
Check: ends without `INSTALL FAILED`, exit 0. It registers the hourly task `InvestorIntelligenceSealedFreshness` (one TimeTrigger, PT1H) and the collector task `InvestorIntelligenceOffslotCollect` (enabled unless `-KeepCollectorDisabled`), creates the PUT ledger and the enable file, and disables old writers. A failed Install rolls itself back and prints `ROLLBACK PASS`; nothing has been written to KV in that case.

Capture the KV pre-image (GET only; needs the installed wrangler to refresh an expired OAuth token):
```powershell
$env:CLOUDFLARE_ACCOUNT_ID = '<ACCOUNT_ID>'
python <clone>\tools\golive\kv_snapshot.py capture --dir $Snap --wrangler-cloud $Base\V213Runtime\cloud
```
Check: exit 0 and `$Snap` exists. On a first install the namespace has no pointer yet and `capture` fails with `KV_SNAPSHOT_POINTER_ABSENT`: that is expected, there is no pre-image to protect; skip it and skip step 7.2 of B3 later (the Worker rollback in B3 then has no older seal to protect either).

Deploy the Worker from the installed copy, from inside `cloud\` (wrangler resolves `main` next to the config):
```powershell
Push-Location $Base\V213Runtime\cloud
try {
  node node_modules\wrangler\bin\wrangler.js deployments list -c wrangler.v342.production.toml     # note the prior version id (none on a first deploy)
  node node_modules\wrangler\bin\wrangler.js deploy -c wrangler.v342.production.toml
  node node_modules\wrangler\bin\wrangler.js deployments list -c wrangler.v342.production.toml
} finally { Pop-Location }
```
Check: the newest deployment serves `100` percent. Worker gate: for upgrades (`v6.0.0+` or any release adding a lazy key such as `v213:taifex-eod:v1`), **deploy Worker `v6.0.0` and verify `/health` (`product_version: "6.0.0"`, `lazy_key_taifex_eod: true`) BEFORE running `v342.ps1 -Mode Install` or sealing snapshots containing `v213:taifex-eod:v1`** so the live Worker never meets an unrecognized lazy key. The new Worker must be deployed and read back at 100 percent at least 3 min before the next slot (UTC 01:00, 09:00 or 17:00). If it is not, run Contain (B3 7.1) at once so no new seal meets the old Worker (an old Worker rejects a newer seal, and Top20 is then unavailable). Install window: start Install after minute :10 of an hour and finish Install, capture and deploy well before the slot minus 3 min; never run it between :00 and :09 of a slot hour.

### A6 LINE channel, secrets, webhook (after the Worker is deployed)

1. In the LINE Developers console create a Messaging API channel. Turn auto-reply messages and greeting messages off in the LINE Official Account Manager (the Worker answers; a second auto-reply double-answers).
2. Store the secrets in Cloudflare (hidden prompts; values never in files or logs). `TENANT_HASH_SECRET` is a long random string you generate once; `V21_OWNER_PAIRING_CODE_HASH` is the SHA-256 hex of a pairing code you choose (8 to 80 characters of `A-Za-z0-9_-`).
```powershell
Push-Location $Base\V213Runtime\cloud
try {
  foreach ($s in 'LINE_CHANNEL_SECRET','LINE_CHANNEL_ACCESS_TOKEN','TENANT_HASH_SECRET','V21_OWNER_PAIRING_CODE_HASH') {
    node node_modules\wrangler\bin\wrangler.js secret put $s -c wrangler.v342.production.toml }
  node node_modules\wrangler\bin\wrangler.js secret list -c wrangler.v342.production.toml
} finally { Pop-Location }
```
Check: `secret list` shows the four names (names only).
3. Set the channel webhook URL to `https://<worker name>.<workers subdomain>.workers.dev/webhook` and press Verify in the console.
```powershell
Invoke-RestMethod https://<worker name>.<workers subdomain>.workers.dev/health
```
Check: `ok` is `True`, `line_access_mode` is `owner_only`, `ai_required` is `False`, `product_version` is the release version.
4. Pair the owner: from your LINE account send `pair <your code>` to the bot once. Check: the bot confirms the pairing (the code is single use; `取消配對` unpairs).
5. Rich menu (optional): create it in the LINE Official Account Manager with three buttons that send the texts `TOP20`, `宏觀產業分析`, `期權` (the actions in `cloud/src/v213/v342-menu.ts`). Check: tapping each answers with a card.
6. Friends: access stays `owner_only` until you set `V213_LINE_ACCESS_MODE` in the rendered config and redeploy. The scheduled push stays off (`V21_SCHEDULED_PUSH_ENABLED = "false"`).

### A7 Verify and first slot

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File $W -Mode Verify -LogonType Interactive -InstallRoot $Base -PackageZip $Pkg -ExpectedSha256 $Sha -WorkerConfig $Cfg
```
Check: `V342GOLIVE VERIFY PASS`. `V342GOLIVE VERIFY_FAILED <names>` lists failing checks (section B6).

Read-only preflight of the live pointer (prints counts, never key names or values):
```powershell
python <clone>\tools\golive\kv_snapshot.py livecheck --wrangler-cloud $Base\V213Runtime\cloud
```
Check: one JSON line `{"all_readable": true, "pointer": "present", "run_id": "<UTC stamp>-<12 hex>", "run_keys": <1 or more>, "writes": 0}`, exit 0. Before the first slot there is no pointer and it fails with `KV_SNAPSHOT_POINTER_ABSENT`: run it again after the first slot.

The task publishes at UTC 01:00, 09:00 and 17:00 (only start minute < 10; other hours are skipped). Wait for the next slot, then at slot +10 min:
```powershell
python <clone>\tools\golive\kv_snapshot.py pointer --wrangler-cloud $Base\V213Runtime\cloud
python -B $Base\V213Runtime\scripts\v342_put_ledger.py status --runtime-root $Base\V213Runtime
(Get-ScheduledTaskInfo -TaskName InvestorIntelligenceSealedFreshness).LastTaskResult
```
Check: pointer `run_id` is new (stamp at the slot), ledger `used` equals the PUT launches of the cycle (a clean cycle is about 16 to 21 launches across up to 3 company shards; never above the per-cycle budget in B1), `LastTaskResult` is `0`. Then send `Top20` from LINE. Check: a Top20 card answers.
Do not open the PUT ledger or cadence files between :00 and :09 of a slot hour (the runner holds locks); read them from :10 on.

### A8 Research receipt (r5, after the PIT store has filled, about 2 days)

The collector fills the point-in-time store in the background. When it covers the research universe:
```powershell
python scripts/serenity_backtest_r5.py --root $Base\V213Runtime --pit-dir <research dir>\sec_pit --run-on <YYYY-MM-DD>
```
Check: one JSON line `"status": "OK"` with `rows`, `kept`, `dropped`, `unvalidated`; `NO_UNIVERSE_STATE` or `NO_PRICES` mean the collector has not finished (wait and rerun). Rules in `config/serenity-rules-r5-v1.json`; the receipt is `config/serenity-r5-receipt-v1.json`.

## B. Operations

### B1 Daily

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File $W -Mode Verify -LogonType Interactive -InstallRoot $Base -WorkerConfig $Cfg
python -B $Base\V213Runtime\scripts\v342_put_ledger.py status --runtime-root $Base\V213Runtime
```
Check: `VERIFY PASS`; ledger `day` is today UTC and `used` stays at or below the daily limit 549 (ledger file cap 600; market/other partition limit 630 under owner decision D2; the account's free KV write ceiling is 1000/day). Per-cycle PUT budget is 102 retry-inclusive tries (48 ranking + 4 options + 3 view models (up to 5 across up to 3 company shards <= 60 KB each) + 9 price shards, each x3); a clean cycle is about 16 to 21 launches. Cohort: `data/cache/active_pool.json` dynamically maintains Top20 + 10 buffer (30 cards, <= 65 universe max; `bottleneck-layers-v3.json` serves as label source and cold-start fallback). Data age: the Worker serves a seal up to 14 h old; slots are 8 h apart.

A manual rerun of the runner inside the 6 h heartbeat exits 0 with 0 PUTs (`RETAINED_LAST_GOOD`); that is not a failure. A busy operation lock is a FAILED run: `LastTaskResult` 1, nothing written, slot unspent; rerun once with `Start-ScheduledTask -TaskName InvestorIntelligenceSealedFreshness` only while the clock minute is below 8.

### B2 Release loop (new version)

1. Build and check the package (A2) and render the config (A3); compare with `worker_config_diff.py`.
2. Install from the new ZIP with a NEW `$Bk` (A5 dry run, then Install). Install replaces the runtime and keeps the PUT ledger.
3. Capture a NEW `$Snap`, deploy the Worker alone (A5), read it back at 100 percent at least 3 min before the next slot (else Contain, B3 7.1), then run Verify. Install window as in A5.
4. Read back the next slot (A7). Do this order every time: Worker first, then the seal; the previous Worker may reject a newer seal.
5. Flag `V352_UX` (default OFF in every shipped config): set `V352_UX = "1"` under `[vars]` in the private rendered config, redeploy, read back, compare one Top20 and one company card. Revert by removing it and redeploying; no seal rewrite is needed.
6. Push, merge, tag and release happen only on an explicit operator decision after the first good slot.

### B3 Contain and rollback (order matters)

Run these in this order, from `Set-Location <clone>` (not under `$Base`):
```powershell
# 7.1 Contain: removes the enable file and disables the slot task; zero PUTs afterwards
powershell.exe -NoProfile -ExecutionPolicy Bypass -File $W -Mode Contain -InstallRoot $Base
powershell.exe -NoProfile -ExecutionPolicy Bypass -File $W -Mode Verify -LogonType Interactive -InstallRoot $Base -WorkerConfig $Cfg -ExpectContained
# 7.1b stop the slot task if Running, confirm no process under the runtime
Stop-ScheduledTask -TaskName InvestorIntelligenceSealedFreshness
(Get-ScheduledTask -TaskName InvestorIntelligenceSealedFreshness).State
Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like "*$Base\V213Runtime\*" } | Measure-Object | ForEach-Object Count
# 7.2 KV back to the pre-image FIRST
python <clone>\tools\golive\kv_snapshot.py restore --dir $Snap --wrangler-cloud $Base\V213Runtime\cloud
python <clone>\tools\golive\kv_snapshot.py verify  --dir $Snap --wrangler-cloud $Base\V213Runtime\cloud
Start-Sleep -Seconds 60
python <clone>\tools\golive\kv_snapshot.py pointer --wrangler-cloud $Base\V213Runtime\cloud
# 7.3 Worker back to the prior version AFTER 7.2 (wrangler asks twice: press Enter)
Push-Location $Base\V213Runtime\cloud
try {
  node node_modules\wrangler\bin\wrangler.js rollback <prior version id> -y -m "rollback" -c wrangler.v342.production.toml
  node node_modules\wrangler\bin\wrangler.js deployments list -c wrangler.v342.production.toml
} finally { Pop-Location }
# 7.4 runtime and tasks byte-exact from the backup
powershell.exe -NoProfile -ExecutionPolicy Bypass -File $W -Mode Rollback -LogonType Interactive -InstallRoot $Base -BackupDir $Bk
```
Check per step: 7.1 `VERIFY PASS` contained; 7.1b state is not `Running` and the count is `0`; 7.2 `verify` reports no mismatch and the pointer names the pre-install seal; 7.3 the prior version serves `100` percent; 7.4 `ROLLBACK PASS`.

Rules: never roll the Worker back alone and never run 7.3 before 7.2 passed. A seal that adds keys an older Worker does not know (for example the lazy key `v213:vm:company-deep:v1`, the `v213:options:v2:s1`/`:s2` shards, `v213:vm:*`, price shards) rejects the whole seal on that Worker, and every sealed answer then fails. Seals that only add fields inside existing blobs (contract tests: `cloud/test/v352-old-worker-contract.test.ts` and `cloud/test/v3*-payload-contract.test.ts`) are safe for a Worker-only rollback; when unsure use the full order. If the Worker deploy of A5 did not run, skip 7.3; if no `$Snap` was captured, skip 7.2. If Install already printed `ROLLBACK PASS`, run nothing else. After a Worker-only mistake the repair is a fast forward: deploy the newer Worker again, or restore the pointer (7.2).

Before any retry after a rollback: the old writer's next run finished with `LastTaskResult` 0, no process runs under the runtime path, `$Base\V342State\publication-enabled.json` is absent, then use a NEW `$Bk` and a NEW `$Snap`. The wrapper downgrades the PUT ledger (cap 600 to 240) and lowers same-day cadence reservations (102 to 96 via `v342_rollback_state.py --target-scripts-dir` on v3.5.8+ -> v3.5.7 rollback) so an older runtime can read it; the ledger is otherwise never touched by Contain, Uninstall or a reinstall.

### B4 Uninstall

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File $W -Mode Uninstall -LogonType Interactive -InstallRoot $Base
```
Check: exit 0; `Get-ScheduledTask InvestorIntelligenceSealedFreshness` finds nothing. It removes only the task, the runtime, the install record and the `V342.*` copies; `UserData`, `V342State` (the ledger) and every other folder under `$Base` stay. To go back to an older version use Rollback (B3) and stop: never Rollback then Uninstall. Delete the Worker and KV namespaces in the Cloudflare dashboard only if you also want the cloud side gone.

### B5 Off-slot collector

`InvestorIntelligenceOffslotCollect` runs hourly, skips any run whose 45 min window touches a slot (slot minus 5 min to slot plus 55 min), takes the shared SEC fair-access lock and stops a run after 40 min. It writes only local caches under `<runtime>\data\cache` (revenue ledgers, prices, SEC PIT store, filings, news radar). Contain disables it; Rollback restores its prior state.
```powershell
Get-ScheduledTask -TaskName InvestorIntelligenceOffslotCollect | Get-ScheduledTaskInfo | Select-Object LastRunTime,LastTaskResult
```
Check: `LastTaskResult` 0 (or 267009 while running). A skipped window is normal. No harness or test process may be alive within 25 min of a slot.
```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File $Base\V213Runtime\scripts\run_v345_offslot_collect.ps1 -OfflineCheck
```
Check: no `STALE` line (a `STALE sec_companyfacts` line means the SEC fill failed 3 runs in a row or stopped growing for 6 h). The L1 sandbox harness (`tests/golive/run_l1.py`) shares the SEC limit with the live collector, which fires at :20: start it only at minute 22 UTC (it refuses minutes outside 20 to 25 without `--force-time`).

### B6 Troubleshooting

| Code or sign | Meaning and action |
|---|---|
| `V342W_PACKAGE_SHA_MISMATCH` | Wrong ZIP; recompute the hash (A2). |
| `V342W_BACKUP_DIR_EXISTS`, `_INSIDE_RUNTIME` | Choose a new `$Bk` outside `$Base`. |
| `V342W_WORKER_CONFIG_INVALID` | The rendered config fails the binding check; re-render (A3). |
| `V342W_CWD_INSIDE_INSTALL_ROOT` | Your shell is under `$Base`; `Set-Location <clone>` and rerun. |
| `V342W_RUNTIME_IN_USE`, `_RUNTIME_PROCESS_ACTIVE` | A process holds the runtime; close it (or `Stop-ScheduledTask InvestorIntelligence-v213-FreeRelay`) and rerun the same command. Nothing was changed. |
| `V342W_QUIESCE_WRITER_RUNNING`, `_DRIFT`, `_INCOMPLETE` | Retry after the writer ends; for DRIFT or INCOMPLETE run Rollback with the old `$Bk` first, then Quiesce into a new `$Bk`. |
| `V342W_BACKUP_INCOMPLETE` | That `$Bk` holds no backup; nothing to restore from it. |
| `V342W_UNINSTALL_NOT_V342`, `_REPARSE_REFUSED` | Uninstall refuses an install it did not make, or a junction inside what it would delete. |
| `V342W_VERIFY_FAILED` | Read `VERIFY_FAILED <names>`: `sec_contact_*` fix A1; `node_on_*`/`python_on_*` fix PATH; `task_*` reinstall; `worker_config_*` copy the same rendered config. |
| Pointer `run_id` not new at slot +15 min, task not running | First suspect a busy operation lock (`LastTaskResult` 1); then full rollback (B3). Task still running: wait until +30 min, then decide the same way. |
| `V342_DEPLOYED_WORKER_BINDING_MISMATCH` | The deployed Worker config differs from the template shape (KV id not equal to the pinned id, crons not 3 or 4): re-render and redeploy. |
| `kv_snapshot.py livecheck` not `all_readable` | A key of the named run is unreadable; do not start a cutover; use `verify`/`restore` (B3 7.2). |
| Clock skew | `[math]::Round([math]::Abs(([DateTime]::UtcNow - [DateTimeOffset]::Parse((Invoke-WebRequest https://www.cloudflare.com/ -Method Head -UseBasicParsing).Headers['Date']).UtcDateTime).TotalSeconds),1)` must be 5 or less; run `w32tm /resync`. |

Accepted host limits: a logged-on user is required (Interactive tasks); about 20 min of "no data" at a cutover; about 2 h after one missed slot; `<runtime>\PROGRESS.log` grows without bound (trim by hand).
