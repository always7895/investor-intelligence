# Task #23 PRODUCTION_FRESHNESS_REPAIR — 60-minute sealed-snapshot refresh.
param(
    [switch]$CarryForwardTop20,
    [int]$RefreshTimeoutSeconds = 1800,
    [string]$TabbyUrl = 'http://127.0.0.1:8080',
    [string]$TabbyModel = 'Qwen3.8-27B',
    [string]$SnapshotRoot = '',
    [int]$PostSealBudgetSeconds = 2100,
    [int]$KeepRuns = 48,
    [switch]$RequireApprovedAllowance,
    [string]$ApprovedAllowancePath = '',
    [switch]$V342SecOnly,
    [switch]$V342Recovery,
    [switch]$GuidanceAutoUpdateEnabled,
    [switch]$GuidanceDirtyRebuildEnabled,
    [switch]$GuidanceMachinePublicationEnabled,
    [ValidateRange(1,600000)][long]$GuidanceBudgetMilliseconds = 600000
)
$ErrorActionPreference = "Stop"
$script:RolloutEntryUtc = [DateTimeOffset]::UtcNow
$script:RolloutWrapperStartedUtc = [Diagnostics.Process]::GetCurrentProcess().StartTime.ToUniversalTime()
$repo = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$stamp = Get-Date -Format "yyyy-MM-ddTHH:mm:ssK"; $runStarted = Get-Date
function Assert-PlainLocalRefreshPath([string]$Path) {
    if ($Path -notmatch '^[A-Za-z]:[\\/]' -or $Path -match '[\x00-\x1f]') { throw 'UNSAFE_ROOT' }
    $c = [IO.Path]::GetFullPath($Path)
    while ($c) { if ((Test-Path -LiteralPath $c) -and ((Get-Item -LiteralPath $c -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw 'UNSAFE_ROOT' }; $c = [IO.Path]::GetDirectoryName($c) }
}
try {
    $repo = [IO.Path]::GetFullPath($repo); $logDir = Join-Path $repo 'data\cache'; $log = Join-Path $logDir 'sealed-refresh.log'
    $runsRoot = [IO.Path]::GetFullPath($(if ([string]::IsNullOrWhiteSpace($SnapshotRoot)) { Join-Path $repo 'state\v213-snapshots' } elseif ([IO.Path]::IsPathRooted($SnapshotRoot)) { $SnapshotRoot } else { Join-Path $repo $SnapshotRoot }))
    foreach ($p in @($repo, $logDir, $log, $runsRoot, (Join-Path $repo 'scripts'))) { Assert-PlainLocalRefreshPath $p }
    foreach ($p in @($repo, $logDir, $runsRoot, (Join-Path $repo 'scripts'))) { if ((Test-Path -LiteralPath $p) -and -not (Test-Path -LiteralPath $p -PathType Container)) { throw 'ROOT_NOT_DIRECTORY' } }
    if ((Test-Path -LiteralPath $log) -and -not (Test-Path -LiteralPath $log -PathType Leaf)) { throw 'LOG_NOT_FILE' }
    if ($RefreshTimeoutSeconds -lt 1 -or $PostSealBudgetSeconds -lt 1 -or $KeepRuns -lt 0) { throw 'BUDGET_INVALID' }
    . (Join-Path $repo 'scripts\v213_operation_lock.ps1')
    if (-not (Test-Path -LiteralPath $logDir)) { New-Item -ItemType Directory -Path $logDir | Out-Null }
    $env:II_SNAPSHOT_ROOT = $runsRoot
} catch { Write-Host 'SEALED_REFRESH_FAILED phase=ROOT_OR_PREREQUISITE pointer_state=NOT_ATTEMPTED maintenance=NOT_ADMITTED'; exit 1 }

function Invoke-LoggedNative([scriptblock]$Command) {
    $prev = $ErrorActionPreference; $ErrorActionPreference = "Continue"
    try {
        $global:LASTEXITCODE = $null; $lines = @(. $Command 2>&1 | ForEach-Object { "$_" })
        $nc = $global:LASTEXITCODE; $code = if ($null -eq $nc) { 1 } else { $nc }
    } finally { $ErrorActionPreference = $prev }
    if ($lines.Count -gt 0) { try { Add-Content -Path $log -Value $lines } catch { $script:OperationalLogFailed = $true; Write-Host 'LOCAL_LOG_WRITE_FAILED' } }
    $lines | ForEach-Object { Write-Host $_ }
    return [pscustomobject]@{ Code = $code; NativeExitCode = $nc; Lines = $lines }
}
function Get-PrintedRunId([object]$Result) {
    $m = [regex]::Match(($Result.Lines -join "`n"), '"run_id":\s*"(\d{8}T\d{6}Z-[0-9a-f]{12})"')
    if ($m.Success) { return $m.Groups[1].Value }; return $null
}
function Read-RetainedPublisherOutcome([object]$Result) {
    $t = $Result.Lines -join "`n"; if ($t -notmatch '"status":\s*"RETAINED_LAST_GOOD"') { return $null }
    $r = $t | ConvertFrom-Json
    if ($Result.Code -ne 0 -or $r.status -cne 'RETAINED_LAST_GOOD' -or $r.retention_reason -cnotin @('NO_CHANGE','WRITE_BUDGET','CANDIDATE_UNAVAILABLE') -or $r.pointer_state -cne 'NOT_ATTEMPTED' -or $r.run_id -isnot [string] -or $r.run_id -cnotmatch '^\d{8}T\d{6}Z-[0-9a-f]{12}$' -or $r.retained_run_id -cne $r.run_id) { throw 'RETAINED_OUTCOME_INVALID' }
    return $r
}
function Invoke-BoundedScript([string]$Label, [string]$File, [string[]]$Arguments, [int]$TimeoutSeconds) {
    $out = [IO.Path]::GetTempFileName(); $err = [IO.Path]::GetTempFileName()
    $args = @('-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',$File) + $Arguments | ForEach-Object { if ($_ -match '\s') { '"' + $_ + '"' } else { $_ } }
    $p = Start-Process -FilePath 'powershell.exe' -ArgumentList $args -WorkingDirectory $repo -NoNewWindow -PassThru -RedirectStandardOutput $out -RedirectStandardError $err
    $null = $p.Handle
    if ($p.WaitForExit($TimeoutSeconds * 1000)) { $p.WaitForExit(); $code = $p.ExitCode }
    else { & taskkill.exe /PID $p.Id /T /F 2>&1 | Out-Null; $code = 124; Add-Content -Path $log -Value "[$stamp] $Label TIMEOUT after ${TimeoutSeconds}s (process tree killed)" }
    foreach ($f in @($out, $err)) { $c = @(Get-Content -LiteralPath $f -Encoding utf8 -ErrorAction SilentlyContinue); if ($c.Count -gt 0) { Add-Content -Path $log -Value $c }; Remove-Item -LiteralPath $f -Force -ErrorAction SilentlyContinue }
    Add-Content -Path $log -Value "[$stamp] $Label exit=$code"; return $code
}
function Get-LeftMs { return [long][Math]::Floor([Math]::Max(0, $PostSealBudgetSeconds * 1000.0 - ((Get-Date) - $runStarted).TotalMilliseconds)) }
function Get-GuidanceMs { return [long][Math]::Min($GuidanceBudgetMilliseconds, [Math]::Min($RefreshTimeoutSeconds * 1000L, (Get-LeftMs))) }
function Get-AdmissionArgs([bool]$Req, [string]$Path) {
    $a = @(); if ($Req) { $a += '--require-approved-allowance' }; if (-not [string]::IsNullOrWhiteSpace($Path)) { $a += @('--approved-allowance', $Path) }; return $a
}
function Invoke-GuidanceDaily([long]$LeftMs, [string[]]$ExtraArgs, [string]$MachineRunId = '') {
    Import-Module (Join-Path $repo 'scripts\revenue_guidance_backend.psm1') -ErrorAction Stop
    $a = @('-NoProfile','-NonInteractive','-File',(Join-Path $repo 'scripts\run_daily_data_refresh.ps1'),'-GuidanceAutoUpdateEnabled') + $ExtraArgs + @('-GuidanceBudgetMilliseconds',[string]$LeftMs)
    if ($MachineRunId) { return Invoke-GuidanceObservedProcess -Label 'DATA_REFRESH' -Executable 'C:\Program Files\PowerShell\7\pwsh.exe' -Arguments $a -WorkingDirectory $repo -RemainingMilliseconds $LeftMs -MachineRunId $MachineRunId }
    return Invoke-GuidanceObservedProcess -Label 'DATA_REFRESH' -Executable 'C:\Program Files\PowerShell\7\pwsh.exe' -Arguments $a -WorkingDirectory $repo -RemainingMilliseconds $LeftMs
}
function Get-LocalModel {
    try { $raw = & $py "scripts\local_model_endpoint.py" --want $TabbyModel --base $TabbyUrl 2>$null; if ($LASTEXITCODE -ne 0) { return $null }; return (($raw | Select-Object -Last 1) | ConvertFrom-Json) } catch { return $null }
}
function Invoke-MachinePresealDaily {
    if (-not $GuidanceAutoUpdateEnabled -or -not $GuidanceDirtyRebuildEnabled) { throw 'MACHINE_INPUTS_UNAVAILABLE' }
    $left = Get-GuidanceMs; if ($left -le 0) { throw 'MACHINE_EXPORT_UNAVAILABLE' }
    $ctx = [Guid]::NewGuid().ToString('N')
    $p = Invoke-GuidanceDaily $left @('-GuidanceDirtyRebuildEnabled','-GuidanceMachinePublicationEnabled','-GuidancePublicRunId',$ctx) $ctx; $script:presealDaily = $p
    if ($p.Completed -is [bool] -and $p.Completed -and $p.Attempted -is [bool] -and $p.Attempted -and $p.ExitCode -eq 0 -and $p.PublicationSuppressed -is [bool] -and $p.PublicationSuppressed -and $p.ServingLastGood -is [bool] -and $p.ServingLastGood -and $p.Reason -ceq 'NO_CHANGE' -and $null -eq $p.MachineBundle) {
        $hb = Invoke-LoggedNative { & $py 'scripts\ranking_confirmed_heartbeat.py' --snapshot-root $runsRoot }; if ($hb.Code -ne 0) { throw 'CONFIRMED_HEARTBEAT_UNAVAILABLE' }
        $script:MachineRetainedOutcome = Read-RetainedPublisherOutcome $hb
        if ($null -eq $script:MachineRetainedOutcome) {
            $script:MachineHeartbeatRunId = Get-PrintedRunId $hb; if (-not $script:MachineHeartbeatRunId) { throw 'CONFIRMED_HEARTBEAT_UNAVAILABLE' }
            if ((Invoke-LoggedNative { & $py 'scripts\stage_sealed_replay.py' --run-dir (Join-Path $runsRoot $script:MachineHeartbeatRunId) }).Code -ne 0) { throw 'CONFIRMED_HEARTBEAT_REPLAY_FAILED' }
        }; return
    }
    if (-not $p.Completed -or $p.ExitCode -ne 0 -or $null -eq $p.MachineBundle -or $p.MachineBundle.RunId -cne $ctx) {
        if ($p.PSObject.Properties['MachineReason'] -and $p.MachineReason -cin @('MACHINE_INPUTS_UNAVAILABLE','MACHINE_EVIDENCE_LIMIT','MACHINE_EXPORT_UNAVAILABLE','GUIDANCE_MACHINE_PROVIDER_UNAVAILABLE')) { throw $p.MachineReason }
        throw 'MACHINE_EXPORT_UNAVAILABLE'
    }
    $pub = $p.MachineBundle
    $script:MachinePublisherArgs = @('--guidance-machine','--guidance-public-token',$pub.Token,'--guidance-report-sha256',$pub.BodySha256,'--guidance-binding-sha256',$pub.BindingSha256)
}
function Invoke-IndependentProductsAfterMachineFailure {
    param([switch]$RequireApprovedAllowance, [string]$ApprovedAllowancePath = '')
    $adm = Get-AdmissionArgs $RequireApprovedAllowance $ApprovedAllowancePath
    $rcpt = [ordered]@{status='NOT_PUBLISHED';exit=1;pointer_state='NOT_ATTEMPTED';run_id=$null;reason='INDEPENDENT_PRODUCTS_UNAVAILABLE';cache_refresh='SKIPPED_BUDGET';cache_refresh_exit=$null}
    try {
        $sec = [int][Math]::Floor([Math]::Min([double]$RefreshTimeoutSeconds, [Math]::Floor((Get-LeftMs) / 1000.0)))
        if ($sec -ge 1) {
            try { $rcpt.cache_refresh_exit = Invoke-BoundedScript 'INDEPENDENT_PRODUCTS' (Join-Path $repo 'scripts\run_independent_product_refresh.ps1') @() $sec; $rcpt.cache_refresh = if ($rcpt.cache_refresh_exit -eq 0) {'COMPLETED'} else {'FAILED'} }
            catch { $rcpt.cache_refresh = 'FAILED'; $rcpt.cache_refresh_exit = 1 }
        }
        $staged = Invoke-LoggedNative { & $py 'scripts\ranking_confirmed_heartbeat.py' --snapshot-root $runsRoot --products-only }
        if ($staged.Code -ne 0) { $rcpt.status = 'STAGE_FAILED'; $rcpt.exit = $staged.Code; return [pscustomobject]$rcpt }
        $ret = Read-RetainedPublisherOutcome $staged
        if ($null -ne $ret) { $rcpt.status = 'RETAINED_LAST_GOOD'; $rcpt.exit = 0; $rcpt.reason = $ret.retention_reason; return [pscustomobject]$rcpt }
        $pRun = Get-PrintedRunId $staged; if (-not $pRun) { $rcpt.status = 'STAGED_RUN_UNCONFIRMED'; return [pscustomobject]$rcpt }
        $pDir = Join-Path $runsRoot $pRun; Assert-PlainLocalRefreshPath $pDir
        $rep = Invoke-LoggedNative { & $py 'scripts\stage_sealed_replay.py' --run-dir $pDir }
        if ($rep.Code -ne 0) { $rcpt.status = 'REPLAY_FAILED'; $rcpt.exit = $rep.Code; return [pscustomobject]$rcpt }
        $oPath = Join-Path $logDir ('sealed-sync-' + [guid]::NewGuid().ToString('N') + '.json'); $rcpt.pointer_state = 'UNKNOWN'
        $synced = Invoke-LoggedNative { & $py 'scripts\sync_sealed_snapshot_kv.py' --run-dir $pDir --outcome-path $oPath @adm }
        try { $o = Read-SafeSyncOutcome $oPath $pRun } finally { Remove-Item -LiteralPath $oPath -Force -ErrorAction SilentlyContinue }
        $rcpt.exit = $synced.Code; $rcpt.pointer_state = $o.pointer_state
        if ($synced.Code -eq 0 -and $o.status -ceq 'SUCCEEDED' -and $o.pointer_state -ceq 'READBACK_CONFIRMED' -and $o.error_category -ceq 'NONE') {
            $rcpt.status = 'PRODUCTS_PUBLISHED'; $rcpt.exit = 0; $rcpt.run_id = $pRun; $rcpt.reason = 'REMOTE_READBACK_CONFIRMED'
        } elseif ($synced.Code -eq 0 -and $o.status -ceq 'RETAINED_LAST_GOOD' -and $o.pointer_state -ceq 'NOT_ATTEMPTED' -and $o.error_category -ceq 'NONE') {
            $rcpt.status = 'RETAINED_LAST_GOOD'; $rcpt.exit = 0; $rcpt.reason = $o.retention_reason
        } else { $rcpt.status = 'SYNC_UNCONFIRMED'; if ($rcpt.exit -eq 0) { $rcpt.exit = 1 }; $rcpt.reason = 'INDEPENDENT_PRODUCTS_SYNC_FAILED' }
    } catch { $rcpt.status = 'UNAVAILABLE'; $rcpt.exit = 1; $rcpt.reason = 'INDEPENDENT_PRODUCTS_UNAVAILABLE' }
    return [pscustomobject]$rcpt
}
function Invoke-CarryForwardSeal {
    $tiers = if ($GuidanceMachinePublicationEnabled) {
        @([pscustomobject]@{ Stage = 'MACHINE_CARRIED'; Args = @('--top20-bundle','--identity-shards','--market-observations','--price-shards') + $script:MachinePublisherArgs })
    } else {
        @([pscustomobject]@{ Stage = 'OK'; Args = @('--top20-bundle','--identity-shards','--bottleneck-v3','--market-observations','--price-shards') },
          [pscustomobject]@{ Stage = 'WITHOUT_IDENTITY'; Args = @('--top20-bundle','--bottleneck-v3','--market-observations','--price-shards') },
          [pscustomobject]@{ Stage = 'INSUFFICIENT_FALLBACK'; Args = @('--top20-insufficient','TOP20_STAGED_REPLAY_FAILED','--market-observations','--price-shards') })
    }
    $last = [pscustomobject]@{ Code = 1; RunId = $null; Stage = 'REPLAY' }
    foreach ($t in $tiers) {
        $tArgs = $t.Args; $pub = Invoke-LoggedNative { & $py "scripts\publish_sealed_snapshot.py" --live-clock --reconcile-confirmed --snapshot-root $runsRoot @tArgs }
        $rid = if ($pub.Code -eq 0) { Get-PrintedRunId $pub } else { $null }
        if (-not $rid) { Add-Content -Path $log -Value "[$(Get-Date -Format o)] GENERATE FAILED tier=$($t.Stage) exit=$($pub.Code); trying the next tier"; $last = [pscustomobject]@{ Code = $(if ($pub.Code) { $pub.Code } else { 1 }); RunId = $null; Stage = 'GENERATE' }; continue }
        $ret = Read-RetainedPublisherOutcome $pub; if ($null -ne $ret) { return [pscustomobject]@{ Code = 0; RunId = $rid; Stage = 'RETAINED_LAST_GOOD'; Retained = $ret } }
        $rep = Invoke-LoggedNative { & $py "scripts\stage_sealed_replay.py" --run-dir (Join-Path $runsRoot $rid) }
        if ($rep.Code -eq 0) { return [pscustomobject]@{ Code = 0; RunId = $rid; Stage = $t.Stage } }
        Add-Content -Path $log -Value "[$stamp] REPLAY FAILED run=$rid tier=$($t.Stage); trying the next tier"; $last = [pscustomobject]@{ Code = $rep.Code; RunId = $null; Stage = 'REPLAY' }
    }
    return $last
}
function Remove-OldRuns {
    if ([string]::IsNullOrWhiteSpace($SnapshotRoot) -or -not (Test-Path -LiteralPath $runsRoot)) { return }
    $runs = @(Get-ChildItem -LiteralPath $runsRoot -Directory | Where-Object { $_.Name -match '^\d{8}T\d{6}Z-[0-9a-f]{12}$' } | Sort-Object Name -Descending)
    foreach ($old in ($runs | Select-Object -Skip $KeepRuns)) { if ($old.Name -ne $runId) { Remove-Item -LiteralPath $old.FullName -Recurse -Force -ErrorAction SilentlyContinue } }
}
function Invoke-Top20Refresh {
    $due = Invoke-LoggedNative { & $py 'scripts\top20_carry_forward.py' due }; if ($due.Code -ne 0) { return [pscustomobject]@{ Status = 'DUE_FAILED'; ExitCode = $due.Code } }
    if (($due.Lines -join "`n") -notmatch '"due":\s*true') { return [pscustomobject]@{ Status = 'NOT_DUE_OR_BACKOFF'; ExitCode = 0 } }
    $stageRoot = Join-Path ([IO.Path]::GetTempPath()) ('ii-top20-candidate-' + [Guid]::NewGuid().ToString('N')); Assert-PlainLocalRefreshPath $stageRoot
    $lm = Get-LocalModel; Add-Content -Path $log -Value $(if ($lm) { "[$stamp] LOCAL_MODEL_DETECTED $($lm.model) at $($lm.base_url) match=$($lm.match)" } else { "[$stamp] LOCAL_MODEL_UNAVAILABLE (translation label-only)" })
    $code = Invoke-BoundedScript 'TOP20_REFRESH' (Join-Path $repo 'run-v213-local.ps1') @('-ProjectRoot',$repo,'-NoModelBridge','-NoTunnel','-NoSync','-NoAutoActivation') $RefreshTimeoutSeconds
    if ($code -ne 0) { Invoke-LoggedNative { & $py 'scripts\top20_carry_forward.py' record --result fail --note "REFRESH_EXIT_$code" } | Out-Null; return [pscustomobject]@{ Status = 'REFRESH_FAILED'; ExitCode = $code } }
    $cand = Join-Path $repo 'data\cache\v213_activation_bundle_upload.json'
    try {
        $staged = Invoke-LoggedNative { & $py 'scripts\publish_sealed_snapshot.py' --live-clock --top20-bundle $cand --snapshot-root $stageRoot }
        $sRun = Get-PrintedRunId $staged; $ok = ($staged.Code -eq 0) -and $sRun -and (($staged.Lines -join "`n") -match '"top20_state":\s*"CARRIED_FORWARD"')
        $cCode = if ($staged.Code -ne 0) { $staged.Code } else { 1 }
        if ($ok) { $rep = Invoke-LoggedNative { & $py 'scripts\stage_sealed_replay.py' --run-dir (Join-Path $stageRoot $sRun) }; $ok = $rep.Code -eq 0; $cCode = $rep.Code }
        if ($ok) { $prom = Invoke-LoggedNative { & $py 'scripts\top20_carry_forward.py' promote --candidate $cand }; $ok = $prom.Code -eq 0; $cCode = $prom.Code }
        $res = if ($ok) { 'ok' } else { 'fail' }
        $rec = Invoke-LoggedNative { & $py 'scripts\top20_carry_forward.py' record --result $res --note "CANDIDATE_$($res.ToUpper())" }
        if ($rec.Code -ne 0 -and $cCode -eq 0) { $cCode = $rec.Code }
        return [pscustomobject]@{ Status = $(if ($ok -and $rec.Code -eq 0) {'LOCAL_LKG_PROMOTED'} else {'CANDIDATE_FAILED'}); ExitCode = $cCode }
    } finally { Remove-Item -LiteralPath $stageRoot -Recurse -Force -ErrorAction SilentlyContinue }
}
function Test-OutcomeInteger([object]$Value, [long]$Minimum, [long]$Maximum) { return (($Value -is [int32] -or $Value -is [int64]) -and $Value -ge $Minimum -and $Value -le $Maximum) }
function Remove-SyncOutcome([string]$Path, [switch]$KeepIfRetryable) {
    try {
        if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { return }
        if ($KeepIfRetryable) {
            $r = $null; try { $r = (Get-Content -LiteralPath $Path -Raw -Encoding utf8) | ConvertFrom-Json } catch { $r = $null }
            if ($null -ne $r -and $r.status -ceq 'FAILED' -and $r.pointer_state -ceq 'NOT_ATTEMPTED' -and $r.error_category -cin @('TRANSIENT_HTTP','AUTHENTICATION_ERROR') -and $r.phase -cin @('OBJECT_PUT','POINTER_PUT')) { return }
        }
        Remove-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue
    } catch {}
}
function Read-SafeSyncOutcome([string]$Path, [string]$ExpectedRun) {
    Assert-PlainLocalRefreshPath $Path
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf) -or (Get-Item -LiteralPath $Path).Length -gt 8192) { throw 'SYNC_OUTCOME_UNAVAILABLE' }
    $raw = Get-Content -LiteralPath $Path -Raw -Encoding utf8; if ($raw -notmatch '^\s*\{') { throw 'SYNC_OUTCOME_INVALID' }
    $r = $raw | ConvertFrom-Json
    foreach ($k in @('operation','run_id','status','pointer_state','error_category','phase')) { if ($r.$k -isnot [string]) { throw 'SYNC_OUTCOME_INVALID' } }
    $cats = @('NONE','AUTHENTICATION_ERROR','DAILY_KV_LIMIT','NETWORK_FAILURE','TRANSIENT_HTTP','TIMEOUT','UNKNOWN','CLI_UNAVAILABLE','CLI_LAUNCH_FAILED','READBACK_MISMATCH','INPUT_INVALID','LOCAL_IO_FAILURE','OUTCOME_WRITE_FAILED','BOOTSTRAP_REQUIRED','WRITE_BUDGET_UNAVAILABLE')
    $phases = @('INPUT','PREFLIGHT','OBJECT_PUT','OBJECT_READBACK','POINTER_PUT','POINTER_READBACK','LOCAL_LEDGER','COMPLETE')
    if (-not (Test-OutcomeInteger $r.schema_version 1 1) -or $r.operation -cne 'SYNC' -or $r.run_id -cne $ExpectedRun -or $r.status -cnotin @('SUCCEEDED','FAILED','RETAINED_LAST_GOOD') -or $r.pointer_state -cnotin @('NOT_ATTEMPTED','ATTEMPTED_UNCONFIRMED','READBACK_CONFIRMED') -or $r.error_category -cnotin $cats -or $r.phase -cnotin $phases -or -not (Test-OutcomeInteger $r.cli_attempts_total 0 2147483647) -or -not (Test-OutcomeInteger $r.last_cli_attempts 0 3) -or $r.last_cli_attempts -gt $r.cli_attempts_total -or -not (Test-OutcomeInteger $r.objects_uploaded 0 2147483647) -or -not (Test-OutcomeInteger $r.objects_reused 0 2147483647) -or -not (Test-OutcomeInteger $r.objects_verified 0 2147483647) -or ($null -ne $r.last_cli_exit_code -and -not (Test-OutcomeInteger $r.last_cli_exit_code -2147483648 4294967295))) { throw 'SYNC_OUTCOME_INVALID' }
    $reasons = @('NO_CHANGE','WRITE_BUDGET','DAILY_KV_LIMIT','CANDIDATE_UNAVAILABLE')
    if ($null -ne $r.retention_reason -and ($r.retention_reason -isnot [string] -or $r.retention_reason -cnotin $reasons)) { throw 'SYNC_OUTCOME_INVALID' }
    if ($r.status -ceq 'RETAINED_LAST_GOOD' -and ($r.pointer_state -cne 'NOT_ATTEMPTED' -or $r.error_category -cne 'NONE' -or $r.phase -cne 'COMPLETE' -or $r.retention_reason -cnotin $reasons -or $r.retained_run_id -isnot [string] -or $r.retained_run_id -cnotmatch '^\d{8}T\d{6}Z-[0-9a-f]{12}$')) { throw 'SYNC_OUTCOME_INVALID' }
    return $r
}
function Invoke-AdmittedLocalMaintenance([bool]$PublicationConfirmed) {
    $m = [ordered]@{data_status='NOT_RUN';data_exit=$null;top20_status='NOT_RUN';top20_exit=$null;prune_status='NOT_RUN'}
    if ($PublicationConfirmed) { try { Remove-OldRuns; $m.prune_status = 'DONE' } catch { $m.prune_status = 'FAILED' } } else { $m.prune_status = 'SKIPPED_PUBLICATION_UNCONFIRMED' }
    $el = [int]((Get-Date) - $runStarted).TotalSeconds
    if ($GuidanceMachinePublicationEnabled -and $null -ne $presealDaily) {
        $m.data_exit = $presealDaily.ExitCode; $m.data_status = if (-not $presealDaily.Completed) {$presealDaily.Status} elseif ($presealDaily.ExitCode -eq 0) {'LOCAL_REFRESH_COMPLETED_PRESEAL'} else {'FAILED_EXIT_OBSERVED'}
    } elseif ($el -lt $PostSealBudgetSeconds) {
        try {
            $budget = [Math]::Min($RefreshTimeoutSeconds, [Math]::Max(60, $PostSealBudgetSeconds - $el)); $ex = @(if ($GuidanceDirtyRebuildEnabled) { '-GuidanceDirtyRebuildEnabled' })
            if ($GuidanceAutoUpdateEnabled) {
                $d = Invoke-GuidanceDaily ([Math]::Max(1L, (Get-GuidanceMs))) $ex; $m.data_exit = $d.ExitCode
                $m.data_status = if (-not $d.Completed) {$d.Status} elseif ($d.ExitCode -eq 0) {'LOCAL_REFRESH_COMPLETED'} else {'FAILED_EXIT_OBSERVED'}
            } else { $m.data_exit = Invoke-BoundedScript 'DATA_REFRESH' (Join-Path $repo 'scripts\run_daily_data_refresh.ps1') $ex $budget; $m.data_status = if ($m.data_exit -eq 0) {'LOCAL_REFRESH_COMPLETED'} else {'FAILED'} }
        } catch { $m.data_status = 'LOCAL_EXCEPTION' }
    } else { $m.data_status = 'SKIPPED_BUDGET' }
    if ($null -ne $script:MachineRetainedOutcome -or $script:MachineHeartbeatRunId) { $m.top20_status = 'RETAINED_LAST_GOOD'; $m.top20_exit = 0; return $m }
    $el = [int]((Get-Date) - $runStarted).TotalSeconds
    if ($el -lt $PostSealBudgetSeconds) {
        try { $script:RefreshTimeoutSeconds = [Math]::Min($RefreshTimeoutSeconds, [Math]::Max(60, $PostSealBudgetSeconds - $el)); $top = Invoke-Top20Refresh; $m.top20_status = $top.Status; $m.top20_exit = $top.ExitCode }
        catch { $m.top20_status = 'LOCAL_EXCEPTION'; Invoke-LoggedNative { & $py 'scripts\top20_carry_forward.py' record --result fail --note 'LOCAL_MAINTENANCE_EXCEPTION' } | Out-Null }
    } else { $m.top20_status = 'SKIPPED_BUDGET' }
    return $m
}

if ($RequireApprovedAllowance) {
    try {
        $tn = 'InvestorIntelligenceSealedFreshness'; $sched = Get-ScheduledTask -TaskName $tn -ErrorAction Stop
        if ([string]$sched.State -cne 'Running') { throw 'ROLLOUT_TASK_NOT_RUNNING' }
        $lr = ([DateTimeOffset](Get-ScheduledTaskInfo -TaskName $tn -ErrorAction Stop).LastRunTime).ToUniversalTime(); $lr = $lr.AddTicks(-($lr.Ticks % 10000000L))
        $trigs = @($sched.Triggers); if ($trigs.Count -ne 1) { throw 'ROLLOUT_TRIGGER_COUNT' }; $t = $trigs[0]
        if ([string]$t.CimClass.CimClassName -cne 'MSFT_TaskTimeTrigger' -or $t.Enabled -ne $true -or [string]$t.Repetition.Interval -cne 'PT1H' -or -not [string]::IsNullOrEmpty([string]$t.RandomDelay)) { throw 'ROLLOUT_TRIGGER_INVALID' }
        $st = [string]$t.StartBoundary; if ($st -notmatch '^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(Z|[+-]\d{2}:\d{2})$') { throw 'ROLLOUT_TRIGGER_BOUNDARY' }
        $sUtc = ([DateTimeOffset]::Parse($st, [Globalization.CultureInfo]::InvariantCulture)).ToUniversalTime(); if ($lr -lt $sUtc) { throw 'ROLLOUT_LASTRUN_BEFORE_START' }
        $nom = $sUtc.AddTicks([long][Math]::Floor(($lr - $sUtc).Ticks / 36000000000L) * 36000000000L)
        if (($lr - $nom).TotalSeconds -lt 0 -or ($lr - $nom).TotalSeconds -gt 60 -or ($script:RolloutEntryUtc - $nom).TotalSeconds -lt 0 -or ($script:RolloutEntryUtc - $nom).TotalSeconds -gt 300) { throw 'ROLLOUT_TRIGGER_OUTSIDE_WINDOW' }
        $root = Join-Path $logDir 'approved-allowances'; Assert-PlainLocalRefreshPath $root; if (-not (Test-Path -LiteralPath $root)) { [void](New-Item -ItemType Directory -Path $root) }
        $proof = [ordered]@{schema='rollout-wrapper-launch-v1';task_name=$tn;trigger_utc=$nom.ToString('yyyy-MM-ddTHH:mm:ssZ');launch_utc=$script:RolloutEntryUtc.ToString('yyyy-MM-ddTHH:mm:ss.ffffffZ');wrapper_pid=[int]$PID;wrapper_started_utc=([DateTimeOffset]$script:RolloutWrapperStartedUtc).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ss.ffffffZ');wrapper_path=[IO.Path]::GetFullPath($MyInvocation.MyCommand.Path);scheduler_last_run_utc=$lr.ToString('yyyy-MM-ddTHH:mm:ssZ')}
        $bytes = (New-Object Text.UTF8Encoding($false)).GetBytes(($proof | ConvertTo-Json -Depth 3 -Compress))
        $sha = [Security.Cryptography.SHA256]::Create(); try { $hex = -join ($sha.ComputeHash($bytes) | ForEach-Object { $_.ToString('x2') }) } finally { $sha.Dispose() }
        $pPath = Join-Path $root ('rollout-launch-' + $hex + '.json'); $fs = New-Object IO.FileStream($pPath, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::None)
        try { $fs.Write($bytes,0,$bytes.Length); $fs.Flush($true) } finally { $fs.Dispose() }; $env:II_ROLLOUT_LAUNCH_PROOF = $pPath
    } catch { Write-Host 'SEALED_REFRESH_FAILED phase=ROLLOUT_LAUNCH_BINDING pointer_state=NOT_ATTEMPTED maintenance=NOT_ADMITTED'; exit 1 }
} else { Remove-Item Env:II_ROLLOUT_LAUNCH_PROOF -ErrorAction SilentlyContinue }

try { Enter-V213OperationLock -Owner 'SealedRefresh' -TimeoutSeconds 0 | Out-Null }
catch {
    $busy = $_.Exception.Message -like 'V213_OPERATION_LOCK_BUSY;*'
    if ($busy -and $V342SecOnly) { Write-Host 'V342_SCHEDULED_REFRESH_FAILED phase=LOCK code=V342_OPERATION_LOCK_BUSY pointer_state=NOT_ATTEMPTED'; exit 75 }
    Write-Host ('SEALED_REFRESH_SKIPPED phase=LOCK maintenance=NOT_ADMITTED busy=' + $busy); if ($busy) { exit 0 } else { exit 1 }
}
$script:OperationalLogFailed = $false; $primaryCode = 0; $outcomePath = $null; $primaryPhase = 'GENERATE'; $pointerState = 'NOT_ATTEMPTED'; $primaryCategory = 'NONE'; $runId = ''; $maintenance = $null; $retainedOutcome = $null; $presealDaily = $null; $script:MachinePublisherArgs = @(); $script:MachineRetainedOutcome = $null; $script:MachineHeartbeatRunId = $null; $script:IndependentProducts = $null; $maintenanceAdmitted = $true
$py = if ($env:PROJECT_PYTHON) { $env:PROJECT_PYTHON } else { 'python' }
try { $sp = Join-Path $repo 'scripts\sweep_cache_tmp.py'; if (Test-Path -LiteralPath $sp -PathType Leaf) { & $py -B $sp --runtime-root $repo 2>&1 | Out-Null } } catch {}
if ($V342SecOnly) {
    $cc = 1
    try {
        if ($RequireApprovedAllowance -or $ApprovedAllowancePath) { throw 'V342_SIGNED_ALLOWANCE_NOT_SUPPORTED' }
        $cp = Join-Path $repo 'scripts\v342_cycle.py'; if (-not (Test-Path -LiteralPath $cp -PathType Leaf)) { throw 'V342_INSTALLED_CYCLE_MISSING' }
        $lines = @(& $py -B $cp --runtime-root $repo --mode $(if ($V342Recovery) {'recovery'} else {'scheduled'}) 2>&1 | ForEach-Object { [string]$_ }); $cc = $LASTEXITCODE
        foreach ($l in $lines) { if ($l -match '^\{"(?:kv_plan_max|publication_attempted|pointer_state|real_sync|source|status)' -or $l -match '^V342_SCHEDULED_CYCLE_FAILED( code=V342_[A-Z0-9_]{1,60})?$') { Write-Host $l } }
        if ($cc -ne 0) { throw 'V342_CYCLE_NOT_CONFIRMED' }
    } catch { Write-Host 'V342_SCHEDULED_REFRESH_FAILED pointer_state=UNCONFIRMED'; $cc = 1 } finally { Exit-V213OperationLock }
    exit $cc
}
try {
    try {
        Set-Location $repo
        if ($GuidanceMachinePublicationEnabled) {
            $primaryPhase = 'MACHINE_PRESEAL'; Invoke-MachinePresealDaily; $primaryPhase = 'GENERATE'
            $retainedOutcome = $script:MachineRetainedOutcome; if ($null -ne $retainedOutcome) { $runId = $retainedOutcome.run_id }; if ($script:MachineHeartbeatRunId) { $runId = $script:MachineHeartbeatRunId }
        }
        if ($script:MachineHeartbeatRunId) {
        } elseif ($CarryForwardTop20 -and $null -eq $retainedOutcome) {
            Add-Content -Path $log -Value "[$stamp] CARRY_FORWARD_TOP20 seal first"; $sealed = Invoke-CarryForwardSeal
            if ($sealed.Code -ne 0) { $primaryCode = $sealed.Code; $primaryPhase = $sealed.Stage; $primaryCategory = 'GENERATION_OR_REPLAY_FAILED' } else { $runId = $sealed.RunId; $retainedOutcome = $sealed.Retained }
        } elseif ($null -eq $retainedOutcome) {
            if (-not $GuidanceMachinePublicationEnabled) {
                try {
                    $ex = @(if ($GuidanceDirtyRebuildEnabled) { '-GuidanceDirtyRebuildEnabled' })
                    if ($GuidanceAutoUpdateEnabled) { $presealDaily = Invoke-GuidanceDaily ([Math]::Max(1L, (Get-GuidanceMs))) $ex; Add-Content -Path $log -Value "[$stamp] ROTATION status=$($presealDaily.Status) exit=$($presealDaily.ExitCode)" }
                    else { & powershell -NoProfile -NonInteractive -ExecutionPolicy Bypass -File (Join-Path $repo 'scripts\run_daily_data_refresh.ps1') @ex 2>&1 | Tee-Object -FilePath $log -Append | Out-Null; Add-Content -Path $log -Value "[$stamp] ROTATION exit=$LASTEXITCODE" }
                } catch { Add-Content -Path $log -Value "[$stamp] ROTATION FAILED (publication continues)" }
            }
            $mArgs = $script:MachinePublisherArgs; $pArgs = @('--identity-shards','--market-observations','--price-shards') + @(if (-not $GuidanceMachinePublicationEnabled) { '--bottleneck-v3' })
            $pub = Invoke-LoggedNative { & $py 'scripts\publish_sealed_snapshot.py' --live-clock --reconcile-confirmed --snapshot-root $runsRoot @pArgs @mArgs }
            if ($pub.Code -ne 0) { $primaryCode = $pub.Code; $primaryCategory = 'GENERATION_FAILED' }
            else { $runId = Get-PrintedRunId $pub; if (-not $runId) { $primaryCode = 1; $primaryCategory = 'GENERATED_RUN_UNCONFIRMED' }; if ($primaryCode -eq 0) { $retainedOutcome = Read-RetainedPublisherOutcome $pub } }
        }
        if ($primaryCode -eq 0 -and $null -ne $retainedOutcome) { $primaryPhase = 'COMPLETE' }
        if ($primaryCode -eq 0 -and $null -eq $retainedOutcome) {
            $primaryPhase = 'SYNC'; $outcomePath = Join-Path $logDir ('sealed-sync-' + [guid]::NewGuid().ToString('N') + '.json'); $runDir = Join-Path $runsRoot $runId
            try { Assert-PlainLocalRefreshPath $runDir } catch { $maintenanceAdmitted = $false; $primaryCategory = 'UNSAFE_RUN_ROOT'; throw }
            $admissionArgs = Get-AdmissionArgs $RequireApprovedAllowance $ApprovedAllowancePath; $pointerState = 'UNKNOWN'
            $synced = Invoke-LoggedNative { & $py 'scripts\sync_sealed_snapshot_kv.py' --run-dir $runDir --outcome-path $outcomePath @admissionArgs }; $primaryCode = $synced.Code
            try {
                $o = Read-SafeSyncOutcome $outcomePath $runId; $pointerState = $o.pointer_state; $primaryCategory = $o.error_category; $primaryPhase = $o.phase
                if ($primaryCode -eq 0 -and $o.status -ceq 'RETAINED_LAST_GOOD') { $retainedOutcome = $o }
                elseif ($primaryCode -eq 0 -and ($o.status -cne 'SUCCEEDED' -or $pointerState -cne 'READBACK_CONFIRMED' -or $primaryCategory -cne 'NONE')) { $primaryCode = 1; $primaryCategory = 'SYNC_SUCCESS_UNPROVEN' }
                elseif ($primaryCode -ne 0 -and $primaryCategory -eq 'NONE') { $primaryCategory = 'SYNC_PROCESS_FAILED' }
            } catch { $pointerState = 'UNKNOWN'; $primaryCategory = 'SYNC_OUTCOME_UNAVAILABLE'; if ($primaryCode -eq 0) { $primaryCode = 1 } }
        }
    } catch {
        if ($GuidanceMachinePublicationEnabled -and $_.Exception.Message -cin @('MACHINE_INPUTS_UNAVAILABLE','MACHINE_EVIDENCE_LIMIT','MACHINE_EXPORT_UNAVAILABLE','GUIDANCE_MACHINE_PROVIDER_UNAVAILABLE','BOOTSTRAP_REQUIRED','CONFIRMED_HEARTBEAT_UNAVAILABLE')) {
            $primaryCode = 2; $primaryCategory = $_.Exception.Message
            if ($primaryPhase -eq 'MACHINE_PRESEAL' -and $primaryCategory -cin @('MACHINE_INPUTS_UNAVAILABLE','MACHINE_EVIDENCE_LIMIT','MACHINE_EXPORT_UNAVAILABLE','GUIDANCE_MACHINE_PROVIDER_UNAVAILABLE')) {
                $maintenanceAdmitted = $false; $script:IndependentProducts = Invoke-IndependentProductsAfterMachineFailure -RequireApprovedAllowance:$RequireApprovedAllowance -ApprovedAllowancePath $ApprovedAllowancePath
                if ($script:IndependentProducts.pointer_state -cin @('READBACK_CONFIRMED','ATTEMPTED_UNCONFIRMED','UNKNOWN')) { $pointerState = $script:IndependentProducts.pointer_state }
                if ($script:IndependentProducts.status -ceq 'PRODUCTS_PUBLISHED') { $runId = $script:IndependentProducts.run_id }
            }
        } elseif ($primaryCode -eq 0) { $primaryCode = 1; if ($primaryCategory -eq 'NONE') { $primaryCategory = 'PRIMARY_EXCEPTION' } }
    }
    if ($CarryForwardTop20 -and $maintenanceAdmitted) {
        try { $maintenance = Invoke-AdmittedLocalMaintenance ($primaryCode -eq 0 -and $pointerState -eq 'READBACK_CONFIRMED') }
        catch { $maintenance = [ordered]@{data_status='UNKNOWN';top20_status='UNKNOWN';error_category='MAINTENANCE_EXCEPTION'} }
    } elseif (-not $maintenanceAdmitted) { $maintenance = [ordered]@{data_status='NOT_ADMITTED';top20_status='NOT_ADMITTED'} }
    $summary = [ordered]@{schema_version=1;primary_exit=$primaryCode;primary_phase=$primaryPhase;error_category=$primaryCategory;pointer_state=$pointerState;run_id=$runId;local_maintenance=$maintenance;secondary_log_failure=$script:OperationalLogFailed;publication_confirmed=($pointerState -eq 'READBACK_CONFIRMED');publication_operation_succeeded=($primaryCode -eq 0 -and $pointerState -eq 'READBACK_CONFIRMED')}
    if ($null -ne $retainedOutcome) { $summary['retained_last_good'] = $true; $summary['retention_reason'] = $retainedOutcome.retention_reason; $summary['retained_run_id'] = $retainedOutcome.retained_run_id }
    if ($GuidanceAutoUpdateEnabled -and $null -ne $presealDaily) { $summary['daily_observation'] = [ordered]@{status=$presealDaily.Status;attempted=$presealDaily.Attempted;completed=$presealDaily.Completed;exit=$presealDaily.ExitCode} }
    if ($null -ne $script:IndependentProducts) { $summary['independent_products'] = $script:IndependentProducts }
    $line = 'SEALED_REFRESH_OUTCOME ' + ($summary | ConvertTo-Json -Depth 5 -Compress); Write-Host $line
    try { Add-Content -LiteralPath $log -Value $line -Encoding utf8 } catch { if ($primaryCode -eq 0) { $primaryCode = 1 }; Write-Host 'SEALED_REFRESH_STATUS_WRITE_FAILED' }
} finally {
    if ($outcomePath) { Remove-SyncOutcome $outcomePath -KeepIfRetryable }
    try { if ($GuidanceAutoUpdateEnabled -and $null -ne (Get-Command Wait-GuidanceCustody -ErrorAction SilentlyContinue)) { Wait-GuidanceCustody } } finally { Exit-V213OperationLock }
}
exit $primaryCode