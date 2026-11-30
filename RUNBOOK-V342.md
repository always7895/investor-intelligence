# RUNBOOK-V342 (v3.4.2 go-live; replaces the retired B39..B51 ceremony kit)

> v3.4.5 (T02 platform capacity, candidate): package and manifest names read `investor-intelligence-3.4.5.*`. Ledger cap 600; Rollback downgrades the ledger and cadence-state for v3.4.4 (section 3 d); the go-live L1 harness asserts that contract.
>
> v3.4.4 (UI restore 1, candidate): package and manifest names read `investor-intelligence-3.4.4.*`. Restores Top20 Flex carousels, the macro industry product (`industry_rotation.py` -> `build_v213_macro_industry_research.py` sealed into the existing eager key `v213:macro-industry:latest`, <= 100 KB; eager count stays 14 and PUT bounds 48 ranking + 12 option blobs = 60 retry-inclusive per cycle, day cap 240 are unchanged), rich-menu routes (`選單`, `功能導覽`, `期權教學`, `全球期權來源狀態`, `系統狀態`, `瓶頸詳情 <T>`, `<T> 詳情`), and dynamic `/health` `sweden` status. Deploy Worker first and alone per the order rules below; macro refresh is best-effort and never blocks the 15-object SEC seal.
>
> v3.4.3 (cards restored, candidate): package and manifest names read `investor-intelligence-3.4.3.*`. The publication run also builds option observations (best effort, no SEC guard for that one step) and seals up to 19 objects (option rows in up to three bodies of at most 100 KB plus the coverage object; 20 PUTs; 60 retry-inclusive per cycle, 180 per day; day cap 240 unchanged). If the option blobs cannot be uploaded the 15-object SEC seal is published; a missing option key shows the Worker's honest refusal. Install/verify/rollback steps below are unchanged except the two v3.4.3 order rules in the next paragraph (a sharded seal needs the new Worker; the old Worker rejects it).
>
> **v3.4.3 order rules (mandatory).** (1) Worker first, deployed alone: the 3.4.3 Worker (section 2.3) is deployed and read back at 100 percent BEFORE the publisher is allowed to run a slot (the first natural slot is 01:00Z; the 00:57Z abort rule of section 3 stays the gate); it is deployed by itself, with no other change in the same step, and the publisher publishes shards only at the NEXT slot after that readback. A v3.4.2 Worker REJECTS a seal that lists `v213:options:v2:s1` or `:s2` (the whole seal, so Top20 is unavailable), so a publisher slot must never run against an old Worker. (2) No Worker-only rollback while a shard seal is live: roll back the pointer first (the KV pre-image restore, sections 3 c) and 7.2, or let a 15-object SEC-only seal be published), confirm the pointer readback names a seal WITHOUT shard keys, and only then roll the Worker back (sections 3 b) and 7.3). The existing order in sections 3 and 7 (contain, KV, Worker, runtime) already is that order; do not shorten it.

One wrapper, one backup, one rule: **not green by 00:57Z means the new task stays disabled and the old runtime keeps running.**
Wrapper: `tools\golive\v342.ps1` (Windows PowerShell 5.1). Modes: Quiesce, Install, Verify, Rollback, Uninstall, Contain.
Every command below is run from a fresh clone of the release branch in `powershell.exe` (not `pwsh`). The `L1`/`L3` tag after a command names the harness case that runs the same command against a sandbox.
All production Install/Verify/Rollback/Uninstall commands pass `-LogonType Interactive` explicitly (same principal type as the live tasks; the wrapper default S4U fails closed if the flag is forgotten, see Note 1 at the end).

## 0. Prerequisites (D-1, master, private; no mutation of the machine)

**Working directory rule (R08-P1-1).** The operator's or master's shell, including an agent tool shell that keeps its working directory between calls, must never sit under `$Base` during Install or Rollback: Windows cannot rename or delete a folder that is a process working directory. The wrapper refuses to start with `V342W_CWD_INSIDE_INSTALL_ROOT` (nothing changed); its Install and Rollback refuse with `V342W_RUNTIME_IN_USE` (nothing deleted, tasks as before the call) when another process holds the runtime folder as working directory or has a file in it open. `V342W_RUNTIME_IN_USE` means: close whatever holds it and rerun the same command. Every wrangler step below runs inside `Push-Location <path>; try { ... } finally { Pop-Location }`. Sections 0, 2, 3 and 7 start with this check (it prints nothing when the location is fine):
```powershell
Set-Location <clone root>; if ((Get-Location).ProviderPath.StartsWith($Base, 'OrdinalIgnoreCase')) { throw 'current location is inside $Base' }
```

**Accepted host limits** (operator decision `R/OPERATOR-DECISION-TIMESYNC-AND-HOST-LIMITS-20261125.txt`): the logged-on user requirement (a logoff or an unattended update reboot misses slots), about 20 min of "no data" at cutover, about 2 h of "no data" after one missed slot, and an unattended lock-busy slot lost until the next readback (now reported as a failed run, section 4). Time sync: Windows Time service on automatic start and one `w32tm /resync` (the operator runs it if administrator rights are needed).

**D-1 read-only live preflight (master, before the 22:30Z gate; no KV write, no Worker write; wrangler may refresh its local OAuth token).**
```powershell
$env:CLOUDFLARE_ACCOUNT_ID = '<account id>'
# P1: the live pointer and every key of the run it names must be readable (GET and list only; prints counts, never key names or values)
python <clone>\tools\golive\kv_snapshot.py livecheck --wrangler-cloud <live runtime>\cloud
#   expected: one JSON line {"all_readable": true, "pointer": "present", "run_id": "<UTC stamp>-<12 hex>", "run_keys": <n >= 1>, "writes": 0}, exit 0
# P2: the live Worker's deployment list (the new version does not exist yet). Only the newest deployment's version ids and percentages are printed: no author, no e-mail, no raw JSON.
Push-Location <live runtime>\cloud
try {
  $d = @(node node_modules\wrangler\bin\wrangler.js deployments list --name <live worker name> --json | ConvertFrom-Json)   # @() forces an array (PS 5.1 flattens a parsed array), so [-1] is the newest deployment
  $d[-1].versions | ForEach-Object { 'version ' + $_.version_id + ' percentage ' + $_.percentage }
} finally { Pop-Location }
#   expected: one or more lines `version <uuid> percentage <n>` adding up to 100; no deploy, no write
# P3: clock check, skew against an HTTP Date header must be <= 5 s (repeat it at every readback in sections 4 and 7)
$r = Invoke-WebRequest -Uri https://www.cloudflare.com/ -Method Head -UseBasicParsing
[math]::Round([math]::Abs(([DateTime]::UtcNow - [DateTimeOffset]::Parse($r.Headers['Date']).UtcDateTime).TotalSeconds), 1)    # expected: <= 5
```
Both P1 and P2 must succeed; a non-zero exit, percentages that do not add up to 100 or a skew above 5 s means: do not start the cutover, fix first. (`tests/golive/test_kv_livecheck.py`)

```powershell
$Pkg  = 'D:\release\investor-intelligence-3.4.2.zip'      # the manifest json sits next to it (same folder)
$Sha  = '35dc747ea319f4d6c9ffea827aa029b21ea71d00846e3cffe637a35af034fc4f'   # the accepted package sha256 (manifest sha256 3e55fb7a28f9e5edbabe437bfe26c16ecf9157d585c16ffb9f8739057e67e281)
$Base = Join-Path $env:LOCALAPPDATA 'InvestorIntelligence'
$Live = '<private: the CURRENT live Worker wrangler config>'                 # never printed, never committed
$Cfg  = '<private: output path of the rendered v342 config, outside $Base>'
$W    = 'D:\clone\tools\golive\v342.ps1'
$Bk   = 'D:\golive-backup\<UTC stamp>'                    # must not exist; must not be under $Base
$Snap = 'D:\golive-backup\<UTC stamp>-kv'                 # must not exist
# 0.1 (master, private) render the deploy config: template + live (name, KV ids, access mode, push flag and the carried tuning vars come from live)
python D:\clone\tools\golive\render_worker_config.py --template <package root>\cloud\wrangler.v342.production.template.toml --live $Live --out $Cfg   # <package root> = the ZIP unpacked once anywhere, or the same file of the clone's package copy; nothing is installed by this
# 0.2 names-only diff live vs rendered (read the added/removed/changed key names; ids and secrets are never shown)
python D:\clone\tools\golive\worker_config_diff.py --a $Live --b $Cfg
# 0.3 wrapper dry run
powershell.exe -NoProfile -ExecutionPolicy Bypass -File $W -Mode Install -LogonType Interactive -InstallRoot $Base -BackupDir $Bk -PackageZip $Pkg -ExpectedSha256 $Sha -WorkerConfig $Cfg -DryRun
```
The renderer keeps the live Worker NAME (the deploy updates the Worker LINE calls, never creates one) and the three live KV ids, takes everything else from the template, copies `V213_LINE_ACCESS_MODE` and `V21_SCHEDULED_PUSH_ENABLED` from live verbatim (present or absent) plus nine carried tuning vars, drops every other live-only var and lists the dropped NAMES. It refuses if the live last migration tag is not in the template, a live DO class is not exported by the v342 entry, or all_friends lacks the friend gate (L1 c01 for the wrapper side; `tests/golive/test_render_worker_config.py` for the renderer).
`-DryRun` checks the ZIP sha256 and entry names, the private config (the package's own binding check), no active process under the old runtime path, no old task running; it changes nothing and prints the four Worker commands. (L1 c01)

Also required: `SEC_CONTACT_EMAIL` set as a USER environment variable; `wrangler whoami` logged in (token refreshable by the task user); python 3.12 and node resolvable on the Machine or User PATH (Verify checks both; on this host node is on the Machine PATH and python on the User PATH, which an Interactive task merges).
The rendered config is copied into `<runtime>\cloud\wrangler.v342.production.toml` on every Install and Verify compares it byte-for-byte. Do not set `CLOUDFLARE_API_BASE_URL` anywhere and never set `V342_CLOCK_UTC` in the User/Machine environment: Verify refuses a stray override, a `cloud\.env` and a clock override (L1 c04).

## 1. D-1 23:20Z: quiesce old writers (one wrapper call)

Run it after the old hourly writer's 23:12Z run has ended (Quiesce refuses with `V342W_QUIESCE_WRITER_RUNNING` while `InvestorIntelligenceSealedFreshness` runs; just retry).
```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File $W -Mode Quiesce -LogonType Interactive -InstallRoot $Base -BackupDir $Bk      # L1 c30, c31
```
It first snapshots the XML and enabled state of every `InvestorIntelligence*` task into `$Bk\quiesce\pre`, then disables FreshnessWatchdog first (so it cannot restart the bridge), then FreeRelay, then the old `InvestorIntelligenceSealedFreshness` writer, stops a still-running legacy task, snapshots the result and waits up to 60 s for no process under the old runtime path (prints only the count). `InvestorDailyBriefing` and `InvestorIntelligence-TaifexOptionsEod` are not touched by Quiesce. (`InvestorIntelligence-TaifexOptionsEod` runs `scripts\fetch_public_source_observations.py` of the runtime daily at 09:30Z, writes only a local JSON under `<install root>\local-observations\taifex` and calls no KV or Worker; the wrapper disables it only for the duration of the Install and Rollback runtime swap and puts it back to the backed-up state, `V342GOLIVE SWAPGUARD disabled/restored` lines, L1 c42. Nothing else changes it; the package contains the script.) Stop this project's own local-model bridge process by hand if the count stays above 0.
The SAME `$Bk` is used by section 2.1: Install refuses (`V342W_QUIESCE_DRIFT`, before any change) if any quiesced task changed since, and records the PRE-quiesce states, so every Rollback (section 3 and 7.4) brings the old SealedFreshness, Watchdog and FreeRelay back exactly as they were before 23:20Z. Re-running Quiesce on the same `$Bk` only re-checks processes.
After a rollback the old writers are enabled again and run on their own triggers. To get the local-model bridge back start it explicitly with `Start-ScheduledTask -TaskName InvestorIntelligence-v213-FreeRelay`; I could not verify from the task XML that the Watchdog restarts it (it only reads freshness), so do not rely on that.

## 2. D 00:35-00:55Z cutover

Start with `Set-Location <clone root>` and the location check of section 0. Pre-2.1 check: `Get-ScheduledTask IIHarness-*` returns nothing (a leftover harness task would take the production-named operation mutex on its own trigger).

```powershell
# 2.1 install (backup, disable old writers, extract, verify, install, register one hourly task, ledger, enable file, Verify)
powershell.exe -NoProfile -ExecutionPolicy Bypass -File $W -Mode Install -LogonType Interactive -InstallRoot $Base -BackupDir $Bk -PackageZip $Pkg -ExpectedSha256 $Sha -WorkerConfig $Cfg      # L1 c03
# 2.2 KV pre-image (GET only; after the install because --wrangler-cloud needs the installed wrangler to refresh an expired OAuth token, output discarded; before 2.3 and the 01:00Z publish)
$env:CLOUDFLARE_ACCOUNT_ID = '<account id>'
python <clone>\tools\golive\kv_snapshot.py capture --dir $Snap --wrangler-cloud $Base\V213Runtime\cloud          # L1 c00
# 2.3 Worker: ALWAYS the installed copy, from inside <runtime>\cloud (wrangler resolves `main` next to the config file; a config outside cloud\ fails: L3)
Push-Location $Base\V213Runtime\cloud
try {
  node node_modules\wrangler\bin\wrangler.js deployments list -c wrangler.v342.production.toml      # note the prior version id
  node node_modules\wrangler\bin\wrangler.js deploy -c wrangler.v342.production.toml                # L3 (same bundle as the template dry run)
  node node_modules\wrangler\bin\wrangler.js deployments list -c wrangler.v342.production.toml      # readback BEFORE 00:57Z: the new version must serve 100 percent
} finally { Pop-Location }       # leave the runtime folder BEFORE 2.4 and any Rollback
# 2.3a v3.4.3 order rule: this deploy and its readback are the gate. Do not enable or leave enabled the publisher for any slot before the new Worker serves 100 percent;
#      if 2.3 is not green and read back by 00:57Z follow section 3 (a: contain removes the enable file) so no shard seal can meet an old Worker.
# 2.4 final green check
powershell.exe -NoProfile -ExecutionPolicy Bypass -File $W -Mode Verify -LogonType Interactive -InstallRoot $Base -PackageZip $Pkg -ExpectedSha256 $Sha -WorkerConfig $Cfg                   # L1 c04
```
Install failing at any step prints `INSTALL FAILED`, contains, restores runtime and task states from `$Bk` itself and exits 1 (L1 c02). Nothing has been PUT to KV in that case.

## 3. 00:57Z abort rule (one path for every partial state)

Start with `Set-Location <clone root>` and the location check of section 0.

Not green by 00:57Z (Quiesce, Install, Verify or the Worker deploy failed): do not wait. First find the state, then run only the steps that apply:
- **No `$Bk` folder exists** (Quiesce itself was refused, for example `V342W_QUIESCE_WRITER_RUNNING`): nothing was changed; do NOTHING to any task. If you already ran step a) by mistake, undo it with `Enable-ScheduledTask -TaskName InvestorIntelligenceSealedFreshness` (before cutover that name is the OLD writer, and standalone Contain leaves it alone since the wrapper checks the task is the v3.4.2 one).
- **`$Bk` exists but holds neither `quiesce\QUIESCE-COMPLETE.json` nor `quiesce\PRE-COMPLETE.json`** (Quiesce died while taking the first snapshot): d) refuses `V342W_BACKUP_INCOMPLETE` and nothing had changed; do nothing else.
- **`$Bk\quiesce\QUIESCE-COMPLETE.json` exists** (or `$Bk\quiesce\pre` plus `PRE-COMPLETE.json` if Quiesce died half way): run a) and d); Rollback restores the pre-quiesce states.
```powershell
# a) contain: removes the enable file and disables the task ONLY when it is the v3.4.2 task; any other task is reported untouched
powershell.exe -NoProfile -ExecutionPolicy Bypass -File $W -Mode Contain -InstallRoot $Base
# a2) if the v3.4.2 task is Running, stop IT (only the v3.4.2 task; a) already removed the enable file, so no new PUT launch can start), then confirm
Stop-ScheduledTask -TaskName InvestorIntelligenceSealedFreshness
(Get-ScheduledTask -TaskName InvestorIntelligenceSealedFreshness).State          # must not be Running
Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like "*$Base\V213Runtime\*" } | Measure-Object | ForEach-Object Count     # must be 0
# c) KV FIRST: verify; restore only if it reports a mismatch (nothing is PUT before the 01:00Z slot); skip when 2.2 did not run
python <clone>\tools\golive\kv_snapshot.py verify --dir $Snap --wrangler-cloud $Base\V213Runtime\cloud
python <clone>\tools\golive\kv_snapshot.py restore --dir $Snap --wrangler-cloud $Base\V213Runtime\cloud     # only after a mismatch
Start-Sleep -Seconds 60                                                                                       # KV propagation
python <clone>\tools\golive\kv_snapshot.py pointer --wrangler-cloud $Base\V213Runtime\cloud                  # read the pointer once more
# b) Worker back ONLY if the 2.3 deploy ran, and only AFTER c): rolling the Worker back first could let the old Worker read a late new-schema pointer.
#    v3.4.5 GATE (R1-F3): the v3.4.4 Worker rejects EVERY sealed answer while snapshot:current names a v3.4.5 seal (its lazy-key regex does not know
#    the v213:vm:, 13f:, scorecard:, estimates: and options:v2:s3/s4 keys). So c) is MANDATORY once any v3.4.5 slot has published: `restore` is NOT
#    optional, run `verify` after it, wait 60 s, read the pointer, and only then roll the Worker back. If `verify` still reports a mismatch do NOT roll the Worker back.
#    `-y` is declared but ignored by wrangler 4.123.0 (cli.js:425277-425320): in a console it still asks for the message (the -m text is the
#    default) and a confirmation; press Enter for both.
Push-Location $Base\V213Runtime\cloud
try {
  node node_modules\wrangler\bin\wrangler.js rollback <prior version id> -y -m "v342 rollback" -c wrangler.v342.production.toml
  node node_modules\wrangler\bin\wrangler.js deployments list -c wrangler.v342.production.toml                 # the prior version must serve 100 percent
} finally { Pop-Location }       # leave the runtime folder BEFORE the Rollback below
# d) runtime, tasks and the old writers back from $Bk
powershell.exe -NoProfile -ExecutionPolicy Bypass -File $W -Mode Rollback -LogonType Interactive -InstallRoot $Base -BackupDir $Bk
# optional, once, after d) printed ROLLBACK PASS: run the old writer once so its data is fresh before its next :12 run
Start-ScheduledTask -TaskName InvestorIntelligenceSealedFreshness
```
Order after a): a2 stop the v3.4.2 task if running and confirm no runtime process; c) KV verify (restore only on mismatch); wait 60 s and read the pointer; b) Worker rollback (only if 2.3 deployed); d) runtime and tasks; optionally start the old writer once.
**Before ANY retry after a rollback**: the old writer's next run has finished with LastTaskResult 0 and the pointer advanced (or the run you started yourself did), no process runs under the runtime path, `$Base\V342State\publication-enabled.json` is absent; only then Quiesce into a NEW `$Bk` and capture a NEW `$Snap` (never the old ones). After a KV restore wait at least 60 s before the pointer readback that declares the rollback clean.
What d) does, in this order. After a quiesce-only state: it restores the pre-quiesce task XML and states and touches nothing else. After a completed or auto-rolled-back Install: (1) read-only checks (backup hashes, junction scan of the runtime and the `V342.*` copies, no process under the runtime path, waiting up to 60 s); (2) it disables EVERY managed task (the v3.4.2 task, the old writers) and re-checks for a process for up to 10 s: if one appeared it re-enables exactly the tasks it just disabled and fails `V342W_RUNTIME_PROCESS_ACTIVE` with nothing else changed; (3) it removes the enable file, DELETES the runtime and copies the backed-up one back byte for byte (if this swap fails every managed task stays disabled and the output says to rerun d)); (4) it removes the `V342.*` copies, restores the enable file, install record and manifest copy to their backed-up state (the ledger is not restored but downgraded to cap 240 for v3.4.4, see section 7, R1-F1); (5) last, it restores every task XML and enabled state from the backup.
**If Install printed `ROLLBACK PASS` the state is already restored: run nothing else (no a), no d)).** If you do run d) and it answers `V342W_RUNTIME_PROCESS_ACTIVE` (nothing changed): stop this project's bridge (`Stop-ScheduledTask -TaskName InvestorIntelligence-v213-FreeRelay`; the old writer's own hourly run ends by itself) and run d) again. Skip c) when 2.2 (the KV capture) did not run: `kv_snapshot.py verify` has no snapshot to read. With quiesce only skip b) and c): nothing was deployed and no KV pre-image was captured (the old runtime does have wrangler; that is not the reason). The master picks the next attempt; the default is the 17Z slot (cutover 16:35-16:55Z, 01:00 Taiwan time, low LINE traffic), because the 09Z slot is 17:00 Taiwan time. (L1 c30, c31, c33, c34, c36, c40)

## 4. 01:00Z natural slot, 01:10Z readback

The hourly task runs `scripts\run_v342_scheduled_publication.ps1`; only UTC 01/09/17 minute < 10 publish (L1 c06, c07, c08).
```powershell
python <clone>\tools\golive\kv_snapshot.py pointer --wrangler-cloud $Base\V213Runtime\cloud     # run_id must be NEW (stamp >= ..T0100..Z) and differ from the pre-image
powershell.exe -NoProfile -ExecutionPolicy Bypass -File $W -Mode Verify -LogonType Interactive -InstallRoot $Base -WorkerConfig $Cfg
python -B $Base\V213Runtime\scripts\v342_put_ledger.py status --runtime-root $Base\V213Runtime   # used = 16 for a clean cycle (<= 48), day = today UTC
```
Right after this 01:10Z readback ask the operator for the owner LINE Top20 test (not at 02:00Z).
A clean cycle = 16 PUT launches (15 objects + pointer last), ledger `used` equals launches (retries included). (L1 c06, c11, c12)
**01:03Z early check** (no file is opened, see the :00-:09 rule below): if the task is Ready and EITHER `(Get-ScheduledTaskInfo -TaskName InvestorIntelligenceSealedFreshness).LastRunTime` is still earlier than 01:00Z OR it is 01:00Z or later with `LastTaskResult` 1 (a lock-busy run, or a failure before the slot was reserved), start it ONCE: `Start-ScheduledTask -TaskName InvestorIntelligenceSealedFreshness`, and only while the clock minute is < 8 (the cycle admits the slot only when its start minute is < 10, `scripts\v342_cadence.py:37`; a run needs about two minutes of margin). Harmless when the first run already spent the slot: the second run answers `DUPLICATE_SCHEDULED_SLOT` with zero PUTs (`scripts\v342_cadence.py:67`, `scripts\v342_cycle.py:212-213`).
**:00-:09 rule (R04-N4): never open the PUT ledger or the cadence files, not even to read them, between :00 and :09 of 01/09/17Z.** The runner takes locks on them in that window; read them from 01:10Z on.
**Transient Cloudflare KV failures.** On 2026-11-25 between 11:12Z and 13:12Z the live v3.3.0 writer's large KV PUTs (200 to 400 KB) were answered Cloudflare 504 / code 7009 three times per run while smaller PUTs succeeded. The v3.4.2 runner retries every key up to 3 times inside one run (48 attempts per cycle; `sync_sealed_snapshot_kv.py:180-183` treats code 7009 as retryable). If that is still not enough the run fails AFTER the slot was reserved (`scripts\v342_cycle.py:225-229`): a rerun inside the same slot answers `DUPLICATE_SCHEDULED_SLOT` with zero PUTs (`scripts\v342_cadence.py:67`), so a FAILED run after the reservation cannot be rerun in its slot; the pointer is written last, so the old pointer keeps serving. The next slot is 8 h later. The 01:15Z rule below applies at once.
**01:15Z rule**: pointer still not new and the task not Running: full rollback (section 3 order). Task still Running: wait until 01:30Z, then decide the same way.
If the pointer run id is NOT new, the first suspect is a busy operation lock. The runner takes the session-wide mutex `Local\InvestorIntelligence_V213_R75_OPERATION` without waiting; in v3.4.2 mode a busy holder is now a FAILED run: the runner prints `V342_SCHEDULED_REFRESH_FAILED phase=LOCK code=V342_OPERATION_LOCK_BUSY pointer_state=NOT_ATTEMPTED` and exits 75, `scripts\run_v342_scheduled_publication.ps1` (lines 44-48) turns that into `V342_SCHEDULED_PUBLICATION = FAILED` and exit 1, so Task Scheduler's `LastTaskResult` is 1 (L1 c38). Nothing is written and the slot stays UNSPENT: the slot stays UNSPENT, because the cycle reserves the slot only after the lock is taken (`scripts\v342_cycle.py:225-229`), so the only chance to rerun is the 01:03Z early check above (minute < 8); from 01:10Z on the slot is lost until the next one (accepted host limit). **No file keeps that line**: the task action in `register-v342-refresh-tasks.ps1` has no redirection, the v3.4.2 branch of `run_production_sealed_refresh.ps1` writes nothing to `data\cache\sealed-refresh.log`, and `PROGRESS.log` is written only after the lock is taken. The evidence is therefore: `(Get-ScheduledTaskInfo -TaskName InvestorIntelligenceSealedFreshness).LastTaskResult` = 1 while `kv_snapshot.py pointer` is unchanged, `python -B $Base\V213Runtime\scripts\v342_put_ledger.py status --runtime-root $Base\V213Runtime` shows `used` unchanged, `$Base\V213Runtime\data\v342-publication\cadence-state.json` lacks the slot in `scheduled_slots` and `PROGRESS.log` has no new lines (read all of these from 01:10Z on). To see the line itself run the runner by hand (`powershell.exe -NoProfile -ExecutionPolicy Bypass -File $Base\V213Runtime\scripts\run_v342_scheduled_publication.ps1 -RuntimeRoot $Base\V213Runtime -Mode Scheduled`) at minute 10 or later of an hour. Repeat the clock check of section 0 (skew <= 5 s). The master picks the next attempt; the default is the 17Z slot (cutover 16:35-16:55Z, 01:00 Taiwan time, low LINE traffic), because the 09Z slot is 17:00 Taiwan time.
**Standing rule: no harness PROCESS may be alive (not only: none started) on this host between slot-25 min and slot+25 min of any 01/09/17Z slot after cutover.** Before cutover a full L1 is started only so that no runner case holds the operation mutex across the old writer's :12:33 hourly start (the harness guard `production_window_safe()` also waits or skips by itself); the guard lets a runner case start only outside the window [:06.5, :27] of every hour (old writer :12:33 plus its hold time, and the 01/09/17Z slot minutes), so a full L1 simply waits (observed wait 1204 s) and takes about 70 to 80 minutes.
A manual re-run of the runner within 6 h of a publication exits 1 with 0 PUTs (`RETAINED_LAST_GOOD`, ranking unchanged inside the 6 h heartbeat): this is not a failure to act on. Slots are 8 h apart, so the scheduled runs publish. (L1 c08)

## 5. 02:00Z no-push check

The scheduled push stays DISABLED: the carried `V21_SCHEDULED_PUSH_ENABLED = "false"` (section 0 renderer) means the Worker cron at 02/10/18Z runs but sends nothing. Check that no LINE push arrived at 02:00Z; the owner's manual LINE Top20 test is asked right after the 01:10Z readback (section 4), not here. Data age: the Worker serves a report up to 14 h old (an older one answers the "no data" reply); the soak gate below is 8 h 10 min. (L3: cron owner-only, duplicate, stale refusal for the enabled case; the disabled case sends nothing)

## 6. Soak (24 h)

Three slots publish (01, 09, 17Z); data age <= 8h10m; the ledger never exceeds 240 and the dashboard KV writes stay <= 950/day:
```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File $W -Mode Verify -LogonType Interactive -InstallRoot $Base -WorkerConfig $Cfg
```
Any `FAILED` or a slot that did not publish: Contain (section 7) first, then diagnose.

**GitHub:** the release branch is pushed only after the first good slot (section 4 readback green) and the owner LINE test (plan V8 item 9); nothing is pushed before.

## 7. Contain and rollback (order matters)

Start with `Set-Location <clone root>` and the location check of section 0.

**v3.4.6 flags (order rule).** `V346_SEAL_LADDERS` and `V346_SEAL_PRICES` default ON (one constant source: `v342_cadence.v346_flag`); the Worker v3.4.6 is deployed and read back first, and only the next slot seals prices and ladders (a v3.4.5 Worker refuses a CANADA price shard). There is no production switch for the flags (the scheduled task environment is not managed), so the rollback order is: 7.1 Contain (disables the slot and collector tasks and removes the enable file, so no further slot can seal prices), 7.2 restore the KV pre-image and verify it (the pointer is back on the pre-install seal, which v3.4.5 can read), then 7.3 the Worker rollback. Never roll the Worker back before 7.2 passed. The flag env vars (`=0`) exist only for local runs and the L1 harness.

**v3.5.2 / v3.5.3 rule (seal additive, flag V352_UX).** Worker first, then the seal. The 3.5.2 and 3.5.3 seals add keys only inside the existing blobs (macro rotation, per-share options, news radar, est.pb / est.ph, the card fields behind the flag) and no lazy key, no blob: the 3.5.3 seal is additive, so a Worker-only rollback to `86e4cd9a` (3.5.2) is safe, and so is 3.5.2 -> 3.5.1 `e65367ce` per `cloud/test/v352-old-worker-contract.test.ts`; the old Worker ignores what it does not know. That test is the contract: a seal change that fails it brings back the 7.2 -> 7.3 order of the v3.5.1 rule below (KV restore, verify, 60 s, pointer readback, then the Worker; never the Worker alone). **Flip V352_UX (default OFF, shipped OFF in every config):** in the private rendered Worker config set `V352_UX = "1"` under `[vars]` (the Worker reads `env.V352_UX === "1"`, nothing else turns it on), `wrangler deploy -c wrangler.v342.production.toml`, `deployments list` readback (the new version serves 100 percent), then read one sealed Top20 and one company card through the Worker and compare with the preview of the same seal; no runtime change and no seal rewrite are needed. **Revert:** the same steps with `V352_UX = "0"` (or the line removed), deploy, readback; `wrangler rollback <prior version id>` also works because the var belongs to the version. The flag changes the cards only, never the sealed data. **v3.5.4 PUT limit:** `reserve()` refuses above 549 PUTs per UTC day (`v342_cadence.PUT_DAILY_LIMIT`); the ledger file still carries cap 600, so the 240 -> 600 migration, the Rollback downgrade to 240 and a 3.5.3 runtime read it unchanged. **L1 start rule (the :22 rule):** the live off-slot collector fires at :20 every hour and shares the SEC fair-access limit with the sandbox, so start `tests/golive/run_l1.py` only at minute 22 UTC (the harness refuses to start outside minute 20..25 unless `--force-time`), outside the 01/09/17Z slot windows. The harness switches the `<task>-collect` trigger off after every Install and Rollback and fails the run if any collector cache file (companyfacts, PIT, filings, universe) exists in the sandbox runtime at the end (case `o5_no_sandbox_collector_fetch`). **Collector stall readback (v3.5.4):** the run summary is only the scheduled task stdout; read the STALE lines (`stale` field: sec_companyfacts failed for 3 runs in a row, or PIT records unchanged for 6 h) with `scriptsun_v345_offslot_collect.ps1 -OfflineCheck`. `v342_put_ledger.py status` now also prints `limit` (549, what `reserve()` enforces) next to `cap` (600, the file value).

**v3.5.1 rule (M2, R30 F2).** Worker first, then the seal: deploy the 3.5.1 Worker and read it back before the 3.5.1 runtime's first slot. The seal gains one lazy key, `v213:vm:company-deep:v1` (the sourced deep blocks, own schema and own `as_of` day, SHA-deduped), and 3 view-model blobs per cycle (16 blobs, 96 tries per slot; the L1 first cycle is 19 PUTs). The split stays ON: there is no production switch (the scheduled task environment is not managed; `V351_SPLIT_COMPANY=0` and `V351_SEAL_METRICS=0` exist only for local runs and L1). A v3.5.0.x Worker rejects the whole seal that lists the deep key (`snapshot-seal.ts` requireSeal on the lazy key pattern), so a Worker-only rollback while the pointer names a v3.5.1 seal is a full sealed-answer outage. The rollback is therefore the whole order below, never the Worker alone: 7.1 Contain and Verify, 7.1b stop the v3.4.2 task and confirm process count 0, 7.2 `kv_snapshot` restore, verify, 60 s, read the pointer (it must name the pre-install seal, which has no `company-deep` key), 7.3 Worker rollback to the 3.5.0.3 version, 7.4 runtime Rollback. Never run 7.3 before 7.2 passed. After a Worker-only mistake the repair is a fast forward: deploy the 3.5.1 Worker again, or 7.2. The new Worker reads both shapes (inline `dc` of an older seal and the deep blob) and judges each key on its own schema and freshness (`cloud/test/v351-payload-contract.test.ts`); the deep blob is all or nothing at 100 KB (about 15 KB today), and a stale or invalid deep blob costs only the deep lines of a card, not the card.

**v3.5.0 rule (T16).** Worker first, then the seal. `sc` rides inside the existing blobs (no new key, no blob); a v3.4.9 Worker ignores it. The cron list stays at 4 (`tests/test_v350_heartbeat_cron.py` shows the 4-cron and the 3-cron render both pass `verify_worker_binding`, so an installed 3-cron config with a 4-cron deployed Worker is accepted). The scorecard ledger and `scored.json` live under `data/cache/estimate_scorecard/` and are written only by the off-slot collector run.

**v3.4.9 rule (T12, 9-14, heartbeat).** Worker first, then the seal. The seal gains no lazy key and no blob: `dc` (company card), `bd` (Top20 rows) and the L4 label sit inside `v213:vm:company:v1` and `v213:vm:top20:v1`, dropped before the other additions when a blob would exceed 100 KB (`V347_SEAL_EXTRAS=0` stops sealing them); a v3.4.8 Worker ignores them (`cloud/test/v349-payload-contract.test.ts`), except that a v3.4.8 Worker drops the whole estimate block of a card whose L4 order estimate carries the new label (the card still renders; 5 of 61 names on the real seal). Their input is the new off-slot job `sec_filings` (`data/cache/sec_filings/latest.json`, SEC only, no KV). **Cron rule:** the v3.4.9 template has 4 crons (`0 2`, `0 10`, `0 18`, `40 * * * *`). Render the live config from it (`tools/golive/render_worker_config.py`), and keep a 3-cron render (delete the 4th cron from a copy of the template) for a v3.4.7 or v3.4.8 rollback (the v3.4.7 package check rejects 4 crons). The free plan allows 5 cron triggers per ACCOUNT, other Workers included: count them before the deploy.

**v3.4.8 rule (8a, 5b, T13).** Worker first, then the seal. The seal gains no lazy key and no blob: the quote (`q`/`nq`), the rotation block (`rot`) and the non-US rows (`lk`) sit inside `v213:vm:top20:v1` and `v213:vm:company:v1`, dropped before the row estimates when a blob would exceed 100 KB; a v3.4.7 Worker ignores them (`cloud/test/v348-quote.test.ts`). Quotes follow `V346_SEAL_PRICES`, rotation and lookup follow `V347_SEAL_EXTRAS`.

**v3.4.7 rule (T09, T10).** The seal gains no lazy key and no blob: the `l13f` block sits inside `v213:vm:top20:v1` (additive; the v3.4.6 Worker ignores it: `cloud/test/v347-payload-contract.test.ts`), and its input `data/cache/leopold_13f_t10_latest.json` is written by the hourly off-slot collector job `leopold_13f` (`scripts/v345_collect.py`, daily skip-if-fresh, SEC lock and limiter, 400-request cap; `scripts/leopold_13f_t10.py`), never by the slot. The `--bottleneck-v3` path does not run in V342SecOnly, so no `qoq`/`panel` field is sealed through the `leopold` object in v3.4.7. So a v3.4.6 Worker reads a v3.4.7 seal and the reverse; the 7.2 -> 7.3 order below is unchanged and no seal rewrite is needed. `V347_SEAL_EXTRAS=0` (same `v342_cadence.v346_flag` source) stops sealing the block.

```powershell
# 7.1 CONTAIN: removes the enable file, disables the new task, reads both back; zero PUTs afterwards (L1 c16)
powershell.exe -NoProfile -ExecutionPolicy Bypass -File $W -Mode Contain -InstallRoot $Base
powershell.exe -NoProfile -ExecutionPolicy Bypass -File $W -Mode Verify -LogonType Interactive -InstallRoot $Base -WorkerConfig $Cfg -ExpectContained     # only when Install completed
# 7.1b if the v3.4.2 task is Running, stop IT (only the v3.4.2 task; 7.1 already removed the enable file, so no new PUT launch can start), then confirm
Stop-ScheduledTask -TaskName InvestorIntelligenceSealedFreshness
(Get-ScheduledTask -TaskName InvestorIntelligenceSealedFreshness).State          # must not be Running
Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like "*$Base\V213Runtime\*" } | Measure-Object | ForEach-Object Count     # must be 0
# 7.2 KV back to the pre-image FIRST (direct API PUT of the captured bytes, <= 16 PUTs, byte compare by GET; L1 c20)
python <clone>\tools\golive\kv_snapshot.py restore --dir $Snap --wrangler-cloud $Base\V213Runtime\cloud
python <clone>\tools\golive\kv_snapshot.py verify  --dir $Snap --wrangler-cloud $Base\V213Runtime\cloud
Start-Sleep -Seconds 60                                                                                       # KV propagation
python <clone>\tools\golive\kv_snapshot.py pointer --wrangler-cloud $Base\V213Runtime\cloud                  # read the pointer once more
# 7.3 Worker back to the prior version AFTER 7.2 (installed copy, from inside cloud\)   (`-y` is ignored by wrangler 4.123.0: press Enter at the two prompts)
#     v3.4.5 GATE (R1-F3): only after 7.2 restore AND verify both passed (snapshot:current back on the pre-install seal, which the v3.4.4 Worker can
#     read). A v3.4.5 seal under a v3.4.4 Worker fails every sealed answer (Top20, company, macro); v3.4.4 cannot publish a replacement seal quickly.
Push-Location $Base\V213Runtime\cloud
try {
  node node_modules\wrangler\bin\wrangler.js rollback <prior version id> -y -m "v342 rollback" -c wrangler.v342.production.toml
  node node_modules\wrangler\bin\wrangler.js deployments list -c wrangler.v342.production.toml                 # the prior version must serve 100 percent
} finally { Pop-Location }       # leave the runtime folder BEFORE the Rollback below
# 7.4 runtime and tasks byte-exact from the backup; old writers re-enabled as they were (L1 c20)
powershell.exe -NoProfile -ExecutionPolicy Bypass -File $W -Mode Rollback -LogonType Interactive -InstallRoot $Base -BackupDir $Bk
# optional, once, after 7.4 printed ROLLBACK PASS: run the old writer once so its data is fresh before its next :12 run
Start-ScheduledTask -TaskName InvestorIntelligenceSealedFreshness
```
v3.4.5 seal rule (R1-F3): the same applies to the v3.4.5 seal keys (`v213:vm:*`, `v213:13f:*`, `v213:scorecard:v1`, `v213:estimates:v1*`, `v213:options:v2:s3`/`:s4`, `prices:v1:*:s1`/`:s2`, BENCHMARKS, FX). Worker rollback is allowed only after the pointer was restored to the pre-install seal and read back. The wrapper prints this condition next to the `worker_rollback` command.
v3.4.3 shard rule: while the live pointer names a seal with `v213:options:v2:s1` or `:s2`, a Worker-only rollback (7.3 without 7.2) is an outage (the old Worker rejects the whole seal). Always 7.2 first, read the pointer back (no shard key in its seal), then 7.3. After a Worker-only mistake the repair is a fast forward: deploy the 3.4.3 Worker again, or restore the pointer (7.2).

The Worker and KV rollback matter because the v3.3.0 Worker cannot show a v3.4.2 Top20 and the v3.4.2 Worker shows "unavailable" on old KV until the first v342 publish (L3). A rollback day may exceed 950 KV writes (old runtime resumes hourly); the free plan only refuses writes beyond 1000.
Rollback also restores `V342State\publication-enabled.json` to its backed-up state and removes the `V342.*` copies this install left in `$Base`; the PUT ledger (`<install base>\V342State\put-ledger.json`) is never touched by Contain, Uninstall or a reinstall (L1 c20, c21, c30, c32). It is not restored from the backup either (the `used` count must survive), BUT Rollback (and the automatic rollback after a failed Install) downgrades it (R1-F1): under the ledger lock it rewrites cap 600 to 240 and `used` to min(used, 240) on the same UTC day, atomically, keeping the cap-600 file as `put-ledger.json.cap-600.<utc_day>.bak`, because v3.4.4 requires cap == 240 (f6463c5 `v342_put_ledger._load`) and would otherwise deny every PUT on every day. `tools\golive\v342_rollback_state.py` does it (the restored runtime is the OLD one and has no such command); the ROLLBACK PASS line ends with `ledger=kept_downgraded_to_v344 state=ledger_<DOWNGRADED|ALREADY_LEGACY|ABSENT|INVALID>_cadence_<...>`. `INVALID` means the ledger was already unreadable and was left alone (v3.4.4 stays fail-closed until the master re-inits it). `Verify` and `v342_put_ledger.py status` are read only and report `cap_state` LEGACY_CAP for a 240 ledger without migrating it. `cadence-state.json` lives in the runtime tree and is restored/removed with it (byte-exact from the pre-install backup, so v3.4.4-valid); if a same-day state still carries v3.4.5 reservations (spent x 66) the same step rewrites `reserved_tries` to spent x 60, the only value besides spent x 48 that v3.4.4 `read_state` accepts. Rolled-back runtime state means slots already spent that day may be admitted again; the downgraded ledger (used kept, cap 240) still bounds the day.
Off-slot collector (R1-F4, F5; v3.4.6): `Install` registers the task ENABLED (`-KeepCollectorDisabled` keeps it off; the install record's `collector_enabled` and `Verify` agree; Contain disables it, Rollback restores the pre-install state, Uninstall removes it). Besides companyfacts it runs two daily jobs that write the caches the seal reads: `nonus_revenue` (T04a 6-K quarters for the FPI issuers and the accumulating TWSE/TPEx monthly ledger, `data\cache\nonus_revenue\latest.json`) and `prices_fx` (T05 Yahoo daily closes + ECB FX, `data\cache\prices\latest.json`); each source passes the rights gate first, a run stops after 40 min, and the SEC lock is never held while waiting. Per-cycle PUT budget is 96 retry-inclusive tries (48 ranking + 4 options + 3 view models + 9 price shards, x3; v3.5.1 added the company-deep view model). The collector task skips every run whose 45 min window touches a slot (start minus 5 min to start plus 55 min of 01/09/17Z) and takes the shared SEC fair-access lock `data\v342-publication\sec-fair-access.lock` (also held by the slot SEC refresh and macro steps). Its multi-GB companyfacts cache is `<install base>\Cache\sec_companyfacts` (outside the runtime root, so never backed up, restored or hashed; capped at 4 GiB and 30 days, oldest first). `Install` creates `<install base>\Cache`; Rollback and Uninstall leave it alone (delete it by hand when the collector is retired). After enabling the collector run `Verify` as usual: it reads the intended collector state from `install-record.json` (`collector_enabled`, R1-F13).

## 8. Uninstall

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File $W -Mode Uninstall -LogonType Interactive -InstallRoot $Base      # L1 c22, c32, c35, c37
```
Only for a v3.4.2 install that must go. **To return to v3.3.0 use Rollback (section 7.4) and stop: never Rollback then Uninstall.** Uninstall refuses (`V342W_UNINSTALL_NOT_V342`, before any change) unless the v3.4.2 install record and manifest copy, the v3.4.2 runtime and the v3.4.2 task are all present, and it refuses on any junction or symlink inside what it would delete (`V342W_REPARSE_REFUSED`). It removes only what the install put there: the v3.4.2 task, `<runtime>`, the install record and manifest copy and the `V342.*` staging copies. `UserData`, `V342State` (the PUT ledger, by design) and every other child of `$Base` stay byte-unchanged (the package `uninstall.ps1 -RemoveLocalData` is deliberately not used: it deletes every other child). Old writers stay disabled. A reinstall validates and keeps that ledger.

## 9. Troubleshooting codes (wrapper)

`V342W_PACKAGE_SHA_MISMATCH` wrong ZIP; `V342W_BACKUP_DIR_EXISTS` / `_INSIDE_RUNTIME` choose a new `$Bk`; `V342W_WORKER_CONFIG_INVALID` the private config fails the package's own binding check (re-render); `V342W_RUNTIME_PROCESS_ACTIVE` something runs from the old runtime path (nothing was changed; stop it and rerun); `V342W_CWD_INSIDE_INSTALL_ROOT` the shell that started the wrapper sits under `$Base` (nothing changed; `Set-Location <clone root>` and rerun); `V342W_RUNTIME_IN_USE` another process holds the runtime folder as working directory or has a file open in it (nothing deleted, tasks as before the call; close it and rerun the same command); `V342W_BACKUP_INCOMPLETE` that `$Bk` holds no backup and no quiesce snapshot; `V342W_QUIESCE_WRITER_RUNNING` / `_PROCESSES_ACTIVE` / `_DRIFT` / `_INCOMPLETE` / `_AFTER_BACKUP` the Quiesce and Install guards (retry after the writer ends or stop the bridge; for `_INCOMPLETE` / `_DRIFT` FIRST run Rollback with the old `$Bk`, THEN Quiesce into a new `$Bk`; never re-quiesce while the old writers are disabled by a half quiesce, the new snapshot would record them as disabled); `V342W_UNINSTALL_NOT_V342` Uninstall of something that is not the v3.4.2 install; `V342W_REPARSE_REFUSED` a junction or symlink under a path the wrapper would delete; `V342W_INSTALLER_FAILED:<code>` the package installer's code (for example `V342_REGISTRATION_FAILED_RECOVERED`: S4U without elevation, see Note 1 at the end, or a task-scheduler readback mismatch); `V342W_KV_BASE_URL_ENV_CONFLICT` remove the stray `CLOUDFLARE_API_BASE_URL`. Verify `no_clock_override_user_env`: delete the User/Machine variable `V342_CLOCK_UTC`.

## 10. Accepted residuals

- A busy production operation mutex is a FAILED run (exit 75 inner, FAILED and exit 1 outer, nothing written, slot unspent); no file keeps the console line (section 4). An unattended lock-busy slot is lost until the next readback (accepted host limit).
- The package template omits the middle migration tag `v213-r75-free-relay-route-v1` (present in `wrangler.v213.production.template.toml:84`, absent from `wrangler.v342.production.template.toml`); wrangler 4.123.0 finds the live last tag at the template's last index and uploads no migration, so no class is dropped; no template change.
- The generic PowerShell runner makes read-only `GET /v1/models` and `/models` probes on loopback listeners (no inference); accepted.
- `<runtime>\PROGRESS.log` (SEC step log) grows without bound; accepted, trim by hand if it matters.
- A manual re-run inside the 6 h heartbeat exits 1 with 0 PUTs (section 4).
- The runner prints only `V342_SCHEDULED_REFRESH_FAILED pointer_state=UNCONFIRMED`; the fixed error code is visible only by running `python -B scripts\v342_cycle.py --runtime-root <runtime>` by hand.

**Note 1.** S4U (`-LogonType S4U`, the wrapper default) needs an elevated shell or the batch-logon right: a non-elevated `Register-ScheduledTask` is access-denied and the wrapper then fails closed and restores the prior state (L1 c02). The five live tasks are Interactive, so the cutover uses Interactive (the task then runs only while the user is logged on).
