# Task #23 PRODUCTION_FRESHNESS_REPAIR — 60-minute sealed-snapshot refresh.
#
# Default pipeline (strict fail-closed): pre-pointer failures leave the previous pointer alone;
# an attempted pointer write stays unconfirmed until readback. Post-readback local failure
# still fails the task but does NOT undo observed pointer confirmation.
#   1. scripts/publish_sealed_snapshot.py --live-clock  (re-evaluates the multi-lineage
#      evidence pipeline at the current UTC clock; exits non-zero on corpus drift or
#      non-2/2 qualification — nothing is published in that case)
#   2. scripts/sync_sealed_snapshot_kv.py --run-dir <new run>  (14 objects FIRST,
#      readback sha verification, snapshot:current pointer LAST)
#
# -CarryForwardTop20 (single-writer design T5; off by default, so the flow above is unchanged):
#   1. seal first: publish --top20-bundle (newest validated last-known-good bundle, exact bytes; an invalid or
#      missing bundle seals an INSUFFICIENT Top20 with a reason code), then replay the staged run through the
#      real Worker readers (scripts/stage_sealed_replay.py);
#   2. a failed replay republishes with an INSUFFICIENT Top20 (macro still sealed) and replays again;
#   3. sync the printed run, pointer last;
#   4. only after the pointer: the daily data refresh, then — when the LKG is refresh_after_hours old and no
#      backoff is active — a data-only Top20 refresh (run-v213-local.ps1 -NoSync), each under a hard timeout with a
#      process-tree kill. The candidate becomes the LKG only after the bundle checks and a staged replay pass; a
#      failure records a 2 h backoff (data\cache\top20-lkg\refresh-state.json). Maintenance follows the publication
#      attempt even on failure, within the SAME budget; it never retries publication or changes its primary result.
#
# Scheduling: Windows Task Scheduler, every 60 minutes via
#   schtasks /Create /TN "InvestorIntelligenceSealedFreshness" /SC MINUTE /MO 60 /TR "<this file>"
# Evaluation remains hourly; ordered Top20 changes or a >=6 h heartbeat admit a seal/write plan.
# Cadence/quota suppression serves the exact dated last-good set, never a fabricated freshness confirmation.
param(
    [switch]$CarryForwardTop20,
    [int]$RefreshTimeoutSeconds = 1800,
    # Parameter names stay $TabbyUrl/$TabbyModel for compatibility with installed task actions; the defaults are
    # now ninfer (TabbyAPI :5000 removed 2026-09-27).
    [string]$TabbyUrl = 'http://127.0.0.1:8080',
    [string]$TabbyModel = 'Qwen3.8-27B',
    # Sealed runs directory (default state\v213-snapshots); an installed runtime uses data\v213-snapshots so its
    # attested payload never changes. Exported as II_SNAPSHOT_ROOT for the publisher and the company reports.
    [string]$SnapshotRoot = '',
    # Post-seal work may only start while the run is younger than this (the task limit is 1 h, the next trigger
    # would otherwise be skipped by the operation lock); each child is further capped by RefreshTimeoutSeconds.
    [int]$PostSealBudgetSeconds = 2100,
    # Sealed runs kept under -SnapshotRoot (hourly runs are not rollback targets; the pointer's run is always kept).
    [int]$KeepRuns = 48,
    # Normal mode is the unchanged default. Rollout never drops its requirement
    # merely because a path is missing/unreadable; the Python consumer refuses it.
    [switch]$RequireApprovedAllowance,
    [string]$ApprovedAllowancePath = '',
    # B37 packaged SEC-only entry; old v213 behavior remains unchanged when absent.
    [switch]$V342SecOnly,
    [switch]$V342Recovery,
    # F02D explicit local guidance opt-in. Disabled defaults preserve F01.
    [switch]$GuidanceAutoUpdateEnabled,
    [switch]$GuidanceDirtyRebuildEnabled,
    [switch]$GuidanceMachinePublicationEnabled,
    [ValidateRange(1,600000)][long]$GuidanceBudgetMilliseconds = 600000
)
$ErrorActionPreference = "Stop"
# The outermost entry captures a non-overridable clock before any refresh work.
$script:RolloutEntryUtc = [DateTimeOffset]::UtcNow
$script:RolloutWrapperStartedUtc = [Diagnostics.Process]::GetCurrentProcess().StartTime.ToUniversalTime()
$repo = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$stamp = Get-Date -Format "yyyy-MM-ddTHH:mm:ssK"
$runStarted = Get-Date
function Assert-PlainLocalRefreshPath([string]$Path) {
    if ($Path -notmatch '^[A-Za-z]:[\\/]' -or $Path -match '[\x00-\x1f]') { throw 'UNSAFE_ROOT' }
    $cursor = [IO.Path]::GetFullPath($Path)
    while ($cursor) {
        if (Test-Path -LiteralPath $cursor) {
            if ((Get-Item -LiteralPath $cursor -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'UNSAFE_ROOT' }
        }
        $cursor = [IO.Path]::GetDirectoryName($cursor)
    }
}
try {
    $repo = [IO.Path]::GetFullPath($repo)
    $logDir = Join-Path $repo 'data\cache'
    $log = Join-Path $logDir 'sealed-refresh.log'
    $runsRoot = if ([string]::IsNullOrWhiteSpace($SnapshotRoot)) { Join-Path $repo 'state\v213-snapshots' }
                elseif ([IO.Path]::IsPathRooted($SnapshotRoot)) { $SnapshotRoot } else { Join-Path $repo $SnapshotRoot }
    $runsRoot = [IO.Path]::GetFullPath($runsRoot)
    foreach ($path in @($repo, $logDir, $log, $runsRoot, (Join-Path $repo 'scripts'))) { Assert-PlainLocalRefreshPath $path }
    foreach ($path in @($repo, $logDir, $runsRoot, (Join-Path $repo 'scripts'))) {
        if ((Test-Path -LiteralPath $path) -and -not (Test-Path -LiteralPath $path -PathType Container)) { throw 'ROOT_NOT_DIRECTORY' }
    }
    if ((Test-Path -LiteralPath $log) -and -not (Test-Path -LiteralPath $log -PathType Leaf)) { throw 'LOG_NOT_FILE' }
    if ($RefreshTimeoutSeconds -lt 1 -or $PostSealBudgetSeconds -lt 1 -or $KeepRuns -lt 0) { throw 'BUDGET_INVALID' }
    . (Join-Path $repo 'scripts\v213_operation_lock.ps1')
    if (-not (Test-Path -LiteralPath $logDir)) { New-Item -ItemType Directory -Path $logDir | Out-Null }
    # Every protected-host launch inherits the resolved publication authority root.
    $env:II_SNAPSHOT_ROOT = $runsRoot
} catch {
    Write-Host 'SEALED_REFRESH_FAILED phase=ROOT_OR_PREREQUISITE pointer_state=NOT_ATTEMPTED maintenance=NOT_ADMITTED'
    exit 1
}

function Invoke-LoggedNative([scriptblock]$Command) {
    # Run a native command with Continue so stderr lines are logged, not thrown; return its lines and exit code.
    $previous = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        # PS5.1/7 native completion updates global:LASTEXITCODE. Clear and read
        # that exact scope; a local shadow would survive a child-scope invocation.
        # Dot-invoke the admitted single-native call in this frame, then capture
        # immediately (the string-conversion pipeline starts no native process).
        $global:LASTEXITCODE = $null
        $lines = @(. $Command 2>&1 | ForEach-Object { "$_" })
        $nativeCode = $global:LASTEXITCODE
        $code = if ($null -eq $nativeCode) { 1 } else { $nativeCode }
    } finally {
        $ErrorActionPreference = $previous
    }
    if ($lines.Count -gt 0) {
        try { Add-Content -Path $log -Value $lines }
        catch { $script:OperationalLogFailed=$true; Write-Host 'LOCAL_LOG_WRITE_FAILED' }
    }
    $lines | ForEach-Object { Write-Host $_ }
    return [pscustomobject]@{ Code = $code; NativeExitCode = $nativeCode; Lines = $lines }
}

function Get-PrintedRunId([object]$Result) {
    $match = [regex]::Match(($Result.Lines -join "`n"), '"run_id":\s*"(\d{8}T\d{6}Z-[0-9a-f]{12})"')
    if ($match.Success) { return $match.Groups[1].Value }
    return $null
}

function Read-RetainedPublisherOutcome([object]$Result) {
    $text = $Result.Lines -join "`n"
    if ($text -notmatch '"status":\s*"RETAINED_LAST_GOOD"') { return $null }
    $r = $text | ConvertFrom-Json
    if ($Result.Code -ne 0 -or $r.status -cne 'RETAINED_LAST_GOOD' -or
        $r.retention_reason -cnotin @('NO_CHANGE','WRITE_BUDGET','CANDIDATE_UNAVAILABLE') -or
        $r.pointer_state -cne 'NOT_ATTEMPTED' -or $r.run_id -isnot [string] -or
        $r.run_id -cnotmatch '^\d{8}T\d{6}Z-[0-9a-f]{12}$' -or
        $r.retained_run_id -cne $r.run_id) { throw 'RETAINED_OUTCOME_INVALID' }
    return $r
}

function Invoke-BoundedScript([string]$Label, [string]$File, [string[]]$Arguments, [int]$TimeoutSeconds) {
    # A child powershell.exe with a hard timeout; on timeout the whole process tree is killed. Output goes to the log.
    $out = [IO.Path]::GetTempFileName()
    $err = [IO.Path]::GetTempFileName()
    $argList = @('-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File', $File) + $Arguments |
        ForEach-Object { if ($_ -match '\s') { '"' + $_ + '"' } else { $_ } }
    $process = Start-Process -FilePath 'powershell.exe' -ArgumentList $argList -WorkingDirectory $repo -NoNewWindow -PassThru `
        -RedirectStandardOutput $out -RedirectStandardError $err
    $null = $process.Handle  # keeps ExitCode readable under Windows PowerShell 5.1
    if ($process.WaitForExit($TimeoutSeconds * 1000)) {
        $process.WaitForExit()
        $code = $process.ExitCode
    } else {
        & taskkill.exe /PID $process.Id /T /F 2>&1 | Out-Null
        $code = 124
        Add-Content -Path $log -Value "[$stamp] $Label TIMEOUT after ${TimeoutSeconds}s (process tree killed)"
    }
    foreach ($file in @($out, $err)) {
        $content = @(Get-Content -LiteralPath $file -Encoding utf8 -ErrorAction SilentlyContinue)
        if ($content.Count -gt 0) { Add-Content -Path $log -Value $content }
        Remove-Item -LiteralPath $file -Force -ErrorAction SilentlyContinue
    }
    Add-Content -Path $log -Value "[$stamp] $Label exit=$code"
    return $code
}

function Get-LocalModel {
    # Records the local model the business-profile translator will use. The translator finds it itself
    # (scripts/local_model_endpoint.py: -TabbyUrl, the launcher's saved address, known and listening loopback ports;
    # -TabbyModel exactly, else the same family or the only model served; operator 2026-09-26: the port and model
    # change). Without one the refresh runs label-only and the seal is never blocked.
    try {
        $raw = & $py "scripts\local_model_endpoint.py" --want $TabbyModel --base $TabbyUrl 2>$null
        if ($LASTEXITCODE -ne 0) { return $null }
        $found = ($raw | Select-Object -Last 1) | ConvertFrom-Json
        return $found
    } catch { return $null }
}

function Invoke-MachinePresealDaily {
    # Preseal is a local-only producer; admission belongs to each real KV sync.
    # Do not accept or silently discard unused rollout control operands here.
    if (-not $GuidanceAutoUpdateEnabled -or -not $GuidanceDirtyRebuildEnabled) { throw 'MACHINE_INPUTS_UNAVAILABLE' }
    Import-Module (Join-Path $repo 'scripts\revenue_guidance_backend.psm1') -ErrorAction Stop
    $remaining=[long][Math]::Floor([Math]::Max(0, $PostSealBudgetSeconds * 1000L - ((Get-Date) - $runStarted).TotalMilliseconds))
    $left=[long][Math]::Min($GuidanceBudgetMilliseconds,[Math]::Min($RefreshTimeoutSeconds * 1000L,$remaining))
    if ($left -le 0) { throw 'MACHINE_EXPORT_UNAVAILABLE' }
    $contextRun=[Guid]::NewGuid().ToString('N')
    $dailyArgs=@('-NoProfile','-NonInteractive','-File',(Join-Path $repo 'scripts\run_daily_data_refresh.ps1'),
        '-GuidanceAutoUpdateEnabled','-GuidanceDirtyRebuildEnabled','-GuidanceMachinePublicationEnabled',
        '-GuidancePublicRunId',$contextRun,'-GuidanceBudgetMilliseconds',[string]$left)
    $script:presealDaily=Invoke-GuidanceObservedProcess -Label 'DATA_REFRESH' -Executable 'C:\Program Files\PowerShell\7\pwsh.exe' `
        -Arguments $dailyArgs -WorkingDirectory $repo -RemainingMilliseconds $left -MachineRunId $contextRun
    # A context-bound protected-host suppression is NOT a completed model/export.
    # The backend independently observed the process and its settled private
    # retained result. Require an actual previously readback-confirmed seal too.
    if ($script:presealDaily.Completed -is [bool] -and $script:presealDaily.Completed -and
        $script:presealDaily.Attempted -is [bool] -and $script:presealDaily.Attempted -and
        $script:presealDaily.ExitCode -eq 0 -and
        $script:presealDaily.PublicationSuppressed -is [bool] -and $script:presealDaily.PublicationSuppressed -and
        $script:presealDaily.ServingLastGood -is [bool] -and $script:presealDaily.ServingLastGood -and
        $script:presealDaily.Reason -ceq 'NO_CHANGE' -and $null -eq $script:presealDaily.MachineBundle) {
        $heartbeat = Invoke-LoggedNative { & $py 'scripts\ranking_confirmed_heartbeat.py' --snapshot-root $runsRoot }
        if ($heartbeat.Code -ne 0) { throw 'CONFIRMED_HEARTBEAT_UNAVAILABLE' }
        $script:MachineRetainedOutcome=Read-RetainedPublisherOutcome $heartbeat
        if ($null -eq $script:MachineRetainedOutcome) {
            $script:MachineHeartbeatRunId=Get-PrintedRunId $heartbeat
            if (-not $script:MachineHeartbeatRunId) { throw 'CONFIRMED_HEARTBEAT_UNAVAILABLE' }
            $replayed=Invoke-LoggedNative { & $py 'scripts\stage_sealed_replay.py' --run-dir (Join-Path $runsRoot $script:MachineHeartbeatRunId) }
            if ($replayed.Code -ne 0) { throw 'CONFIRMED_HEARTBEAT_REPLAY_FAILED' }
        }
        return
    }
    if (-not $script:presealDaily.Completed -or $script:presealDaily.ExitCode -ne 0 -or
        $null -eq $script:presealDaily.MachineBundle -or $script:presealDaily.MachineBundle.RunId -cne $contextRun) {
        if ($script:presealDaily.PSObject.Properties['MachineReason'] -and
            $script:presealDaily.MachineReason -cin @('MACHINE_INPUTS_UNAVAILABLE','MACHINE_EVIDENCE_LIMIT','MACHINE_EXPORT_UNAVAILABLE','GUIDANCE_MACHINE_PROVIDER_UNAVAILABLE')) {
            throw $script:presealDaily.MachineReason
        }
        throw 'MACHINE_EXPORT_UNAVAILABLE' # no ordinary-body fallback / second producer
    }
    $public=$script:presealDaily.MachineBundle # independently captured channel result stays in THIS parent memory
    $script:MachinePublisherArgs=@('--guidance-machine','--guidance-public-token',$public.Token,
        '--guidance-report-sha256',$public.BodySha256,'--guidance-binding-sha256',$public.BindingSha256)
}

function Invoke-IndependentProductsAfterMachineFailure {
    param([switch]$RequireApprovedAllowance, [string]$ApprovedAllowancePath = '')
    $admissionArgs = @()
    if ($RequireApprovedAllowance) { $admissionArgs += '--require-approved-allowance' }
    if (-not [string]::IsNullOrWhiteSpace($ApprovedAllowancePath)) { $admissionArgs += @('--approved-allowance', $ApprovedAllowancePath) }
    # A typed machine export failure must not starve independent market/price/
    # identity cadence. This is NOT a second ranking producer or a machine
    # downgrade: it can only copy remote-readback-confirmed ranking + binding
    # by digest, then stage/sync an independently due product root.
    $receipt = [ordered]@{
        status='NOT_PUBLISHED'; exit=1; pointer_state='NOT_ATTEMPTED'
        run_id=$null; reason='INDEPENDENT_PRODUCTS_UNAVAILABLE'
        cache_refresh='SKIPPED_BUDGET'; cache_refresh_exit=$null
    }
    try {
        # This is the same independent zh-name/identity/price/quote collection
        # as ordinary daily maintenance, without its SEC/guidance/ranking work.
        # One bounded process tree, never beyond the actual remaining budget.
        $remainingMs = [long][Math]::Floor([Math]::Max(0,
            $PostSealBudgetSeconds * 1000.0 - ((Get-Date) - $runStarted).TotalMilliseconds))
        $refreshSeconds = [int][Math]::Floor([Math]::Min([double]$RefreshTimeoutSeconds,
            [Math]::Floor($remainingMs / 1000.0)))
        if ($refreshSeconds -ge 1) {
            try {
                $receipt.cache_refresh_exit = Invoke-BoundedScript 'INDEPENDENT_PRODUCTS' `
                    (Join-Path $repo 'scripts\run_independent_product_refresh.ps1') @() $refreshSeconds
                $receipt.cache_refresh = if ($receipt.cache_refresh_exit -eq 0) {'COMPLETED'} else {'FAILED'}
            } catch {
                $receipt.cache_refresh='FAILED'; $receipt.cache_refresh_exit=1
            }
        }
        # A failed/expired collector never restamps sources: the real sealer
        # will use only cache bodies still inside each product's hard age bound.
        $staged = Invoke-LoggedNative { & $py 'scripts\ranking_confirmed_heartbeat.py' --snapshot-root $runsRoot --products-only }
        if ($staged.Code -ne 0) {
            $receipt.status='STAGE_FAILED'; $receipt.exit=$staged.Code
            return [pscustomobject]$receipt
        }
        $retained = Read-RetainedPublisherOutcome $staged
        if ($null -ne $retained) {
            $receipt.status='RETAINED_LAST_GOOD'; $receipt.exit=0
            $receipt.reason=$retained.retention_reason
            return [pscustomobject]$receipt
        }
        $productRun = Get-PrintedRunId $staged
        if (-not $productRun) {
            $receipt.status='STAGED_RUN_UNCONFIRMED'
            return [pscustomobject]$receipt
        }
        $productDir = Join-Path $runsRoot $productRun
        Assert-PlainLocalRefreshPath $productDir
        $replayed = Invoke-LoggedNative { & $py 'scripts\stage_sealed_replay.py' --run-dir $productDir }
        if ($replayed.Code -ne 0) {
            $receipt.status='REPLAY_FAILED'; $receipt.exit=$replayed.Code
            return [pscustomobject]$receipt
        }
        $outcomePath = Join-Path $logDir ('sealed-sync-' + [guid]::NewGuid().ToString('N') + '.json')
        $receipt.pointer_state='UNKNOWN' # sync launched; pointer PUT/readback may have occurred
        $synced = Invoke-LoggedNative { & $py 'scripts\sync_sealed_snapshot_kv.py' --run-dir $productDir --outcome-path $outcomePath @admissionArgs }
        try { $outcome = Read-SafeSyncOutcome $outcomePath $productRun } finally { Remove-Item -LiteralPath $outcomePath -Force -ErrorAction SilentlyContinue }   # self-contained: a test extracts this function alone
        $receipt.exit = $synced.Code
        $receipt.pointer_state = $outcome.pointer_state
        if ($synced.Code -eq 0 -and $outcome.status -ceq 'SUCCEEDED' -and
            $outcome.pointer_state -ceq 'READBACK_CONFIRMED' -and $outcome.error_category -ceq 'NONE') {
            $receipt.status='PRODUCTS_PUBLISHED'; $receipt.exit=0
            $receipt.run_id=$productRun
            $receipt.reason='REMOTE_READBACK_CONFIRMED'
        } elseif ($synced.Code -eq 0 -and $outcome.status -ceq 'RETAINED_LAST_GOOD' -and
                  $outcome.pointer_state -ceq 'NOT_ATTEMPTED' -and $outcome.error_category -ceq 'NONE') {
            $receipt.status='RETAINED_LAST_GOOD'; $receipt.exit=0
            $receipt.reason=$outcome.retention_reason
        } else {
            $receipt.status='SYNC_UNCONFIRMED'
            if ($receipt.exit -eq 0) { $receipt.exit=1 }
            $receipt.reason='INDEPENDENT_PRODUCTS_SYNC_FAILED'
        }
    } catch {
        # Do not turn an unproven pointer into retained/success or print CLI data.
        $receipt.status='UNAVAILABLE'; $receipt.exit=1
        $receipt.reason='INDEPENDENT_PRODUCTS_UNAVAILABLE'
    }
    return [pscustomobject]$receipt
}

function Invoke-CarryForwardSeal {
    # Each fallback removes only the defective product; quotes/options/prices
    # retain their own cadence even when ranking or identity input is unavailable.
    $tiers = @(
        [pscustomobject]@{ Stage = 'OK'; Args = @('--top20-bundle', '--identity-shards', '--bottleneck-v3', '--market-observations', '--price-shards') },
        [pscustomobject]@{ Stage = 'WITHOUT_IDENTITY'; Args = @('--top20-bundle','--bottleneck-v3','--market-observations','--price-shards') },
        [pscustomobject]@{ Stage = 'INSUFFICIENT_FALLBACK'; Args = @('--top20-insufficient','TOP20_STAGED_REPLAY_FAILED','--market-observations','--price-shards') }
    )
    if ($GuidanceMachinePublicationEnabled) {
        # Requested machine body+binding are mandatory in EVERY candidate: no
        # Identity/INSUFFICIENT fallback may never discard the requested machine state.
        $tiers=@([pscustomobject]@{Stage='MACHINE_CARRIED';Args=@('--top20-bundle','--identity-shards','--market-observations','--price-shards')+$script:MachinePublisherArgs})
    }
    $last = [pscustomobject]@{ Code = 1; RunId = $null; Stage = 'REPLAY' }
    foreach ($tier in $tiers) {
        $tierArgs = $tier.Args
        $published = Invoke-LoggedNative { & $py "scripts\publish_sealed_snapshot.py" --live-clock --reconcile-confirmed --snapshot-root $runsRoot @tierArgs }
        $runId = if ($published.Code -eq 0) { Get-PrintedRunId $published } else { $null }
        if (-not $runId) {
            # A crash caused by an optional input must not cost the seal: fall through to the next tier.
            Add-Content -Path $log -Value "[$(Get-Date -Format o)] GENERATE FAILED tier=$($tier.Stage) exit=$($published.Code); trying the next tier"
            $last = [pscustomobject]@{ Code = $(if ($published.Code) { $published.Code } else { 1 }); RunId = $null; Stage = 'GENERATE' }
            continue
        }
        $retained = Read-RetainedPublisherOutcome $published
        if ($null -ne $retained) {
            return [pscustomobject]@{Code=0;RunId=$runId;Stage='RETAINED_LAST_GOOD';Retained=$retained}
        }
        $replayed = Invoke-LoggedNative { & $py "scripts\stage_sealed_replay.py" --run-dir (Join-Path $runsRoot $runId) }
        if ($replayed.Code -eq 0) { return [pscustomobject]@{ Code = 0; RunId = $runId; Stage = $tier.Stage } }
        Add-Content -Path $log -Value "[$stamp] REPLAY FAILED run=$runId tier=$($tier.Stage); trying the next tier"
        $last = [pscustomobject]@{ Code = $replayed.Code; RunId = $null; Stage = 'REPLAY' }
    }
    return $last
}

function Remove-OldRuns {
    # Keep the newest $KeepRuns sealed runs under an explicit -SnapshotRoot (generated hourly artifacts outside Git;
    # the tracked state\v213-snapshots tree is never pruned).
    if ([string]::IsNullOrWhiteSpace($SnapshotRoot) -or -not (Test-Path -LiteralPath $runsRoot)) { return }
    $runs = @(Get-ChildItem -LiteralPath $runsRoot -Directory | Where-Object { $_.Name -match '^\d{8}T\d{6}Z-[0-9a-f]{12}$' } |
        Sort-Object Name -Descending)
    foreach ($old in ($runs | Select-Object -Skip $KeepRuns)) {
        if ($old.Name -ne $runId) { Remove-Item -LiteralPath $old.FullName -Recurse -Force -ErrorAction SilentlyContinue }
    }
}

function Invoke-Top20Refresh {
    # Local-only candidate -> staged replay -> LKG. NEVER sync or retry publication.
    $due = Invoke-LoggedNative { & $py 'scripts\top20_carry_forward.py' due }
    if ($due.Code -ne 0) { return [pscustomobject]@{Status='DUE_FAILED';ExitCode=$due.Code} }
    if (($due.Lines -join "`n") -notmatch '"due":\s*true') { return [pscustomobject]@{Status='NOT_DUE_OR_BACKOFF';ExitCode=0} }
    $stageRoot = Join-Path ([IO.Path]::GetTempPath()) ('ii-top20-candidate-' + [Guid]::NewGuid().ToString('N'))
    Assert-PlainLocalRefreshPath $stageRoot
    $localModel = Get-LocalModel
    if ($localModel) { Add-Content -Path $log -Value "[$stamp] LOCAL_MODEL_DETECTED $($localModel.model) at $($localModel.base_url) match=$($localModel.match)" }
    else { Add-Content -Path $log -Value "[$stamp] LOCAL_MODEL_UNAVAILABLE (translation label-only)" }
    $code = Invoke-BoundedScript 'TOP20_REFRESH' (Join-Path $repo 'run-v213-local.ps1') `
        @('-ProjectRoot', $repo, '-NoModelBridge', '-NoTunnel', '-NoSync', '-NoAutoActivation') $RefreshTimeoutSeconds
    if ($code -ne 0) {
        Invoke-LoggedNative { & $py 'scripts\top20_carry_forward.py' record --result fail --note "REFRESH_EXIT_$code" } | Out-Null
        return [pscustomobject]@{Status='REFRESH_FAILED';ExitCode=$code}
    }
    $candidate = Join-Path $repo 'data\cache\v213_activation_bundle_upload.json'
    try {
        $staged = Invoke-LoggedNative { & $py 'scripts\publish_sealed_snapshot.py' --live-clock --top20-bundle $candidate --snapshot-root $stageRoot }
        $stagedRun = Get-PrintedRunId $staged
        $ok = ($staged.Code -eq 0) -and $stagedRun -and (($staged.Lines -join "`n") -match '"top20_state":\s*"CARRIED_FORWARD"')
        $candidateCode = if ($staged.Code -ne 0) { $staged.Code } else { 1 }
        if ($ok) {
            $replayed = Invoke-LoggedNative { & $py 'scripts\stage_sealed_replay.py' --run-dir (Join-Path $stageRoot $stagedRun) }
            $ok = $replayed.Code -eq 0
            $candidateCode = $replayed.Code
        }
        if ($ok) {
            $promoted = Invoke-LoggedNative { & $py 'scripts\top20_carry_forward.py' promote --candidate $candidate }
            $ok = $promoted.Code -eq 0
            $candidateCode = $promoted.Code
        }
        $result = if ($ok) { 'ok' } else { 'fail' }
        $recorded = Invoke-LoggedNative { & $py 'scripts\top20_carry_forward.py' record --result $result --note "CANDIDATE_$($result.ToUpper())" }
        if ($recorded.Code -ne 0 -and $candidateCode -eq 0) { $candidateCode = $recorded.Code }
        return [pscustomobject]@{Status=$(if ($ok -and $recorded.Code -eq 0) {'LOCAL_LKG_PROMOTED'} else {'CANDIDATE_FAILED'});ExitCode=$candidateCode}
    } finally { Remove-Item -LiteralPath $stageRoot -Recurse -Force -ErrorAction SilentlyContinue }
}

function Test-OutcomeInteger([object]$Value, [long]$Minimum, [long]$Maximum) {
    # Support the JSON integral CLR types on PS5.1/7 without accepting coercions.
    if ($Value -isnot [int32] -and $Value -isnot [int64]) { return $false }
    return ($Value -ge $Minimum -and $Value -le $Maximum)
}
function Remove-SyncOutcome([string]$Path, [switch]$KeepIfRetryable) {
    try {
        if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { return }
        if ($KeepIfRetryable) {
            # same shape sealed_sync_retry.py accepts; consumed and deleted by sealed_sync_retry.py after its one attempt (install sweep is only a backstop)
            $r = $null
            try { $r = (Get-Content -LiteralPath $Path -Raw -Encoding utf8) | ConvertFrom-Json } catch { $r = $null }
            if ($null -ne $r -and $r.status -ceq 'FAILED' -and $r.pointer_state -ceq 'NOT_ATTEMPTED' -and
                $r.error_category -cin @('TRANSIENT_HTTP','AUTHENTICATION_ERROR') -and $r.phase -cin @('OBJECT_PUT','POINTER_PUT')) { return }
        }
        Remove-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue
    } catch {}
}
function Read-SafeSyncOutcome([string]$Path, [string]$ExpectedRun) {
    Assert-PlainLocalRefreshPath $Path
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf) -or (Get-Item -LiteralPath $Path).Length -gt 8192) { throw 'SYNC_OUTCOME_UNAVAILABLE' }
    $raw = Get-Content -LiteralPath $Path -Raw -Encoding utf8
    if ($raw -notmatch '^\s*\{') { throw 'SYNC_OUTCOME_INVALID' }
    $r = $raw | ConvertFrom-Json
    if (-not (Test-OutcomeInteger $r.schema_version 1 1) -or
        $r.operation -isnot [string] -or $r.run_id -isnot [string] -or $r.status -isnot [string] -or
        $r.pointer_state -isnot [string] -or $r.error_category -isnot [string] -or $r.phase -isnot [string] -or
        $r.operation -cne 'SYNC' -or $r.run_id -cne $ExpectedRun -or
        $r.status -cnotin @('SUCCEEDED','FAILED','RETAINED_LAST_GOOD') -or
        $r.pointer_state -cnotin @('NOT_ATTEMPTED','ATTEMPTED_UNCONFIRMED','READBACK_CONFIRMED') -or
        $r.error_category -cnotin @('NONE','AUTHENTICATION_ERROR','DAILY_KV_LIMIT','NETWORK_FAILURE','TRANSIENT_HTTP','TIMEOUT','UNKNOWN','CLI_UNAVAILABLE','CLI_LAUNCH_FAILED','READBACK_MISMATCH','INPUT_INVALID','LOCAL_IO_FAILURE','OUTCOME_WRITE_FAILED','BOOTSTRAP_REQUIRED','WRITE_BUDGET_UNAVAILABLE') -or
        $r.phase -cnotin @('INPUT','PREFLIGHT','OBJECT_PUT','OBJECT_READBACK','POINTER_PUT','POINTER_READBACK','LOCAL_LEDGER','COMPLETE') -or
        -not (Test-OutcomeInteger $r.cli_attempts_total 0 2147483647) -or
        -not (Test-OutcomeInteger $r.last_cli_attempts 0 3) -or
        $r.last_cli_attempts -gt $r.cli_attempts_total -or
        -not (Test-OutcomeInteger $r.objects_uploaded 0 2147483647) -or
        -not (Test-OutcomeInteger $r.objects_reused 0 2147483647) -or
        -not (Test-OutcomeInteger $r.objects_verified 0 2147483647) -or
        ($null -ne $r.last_cli_exit_code -and -not (Test-OutcomeInteger $r.last_cli_exit_code -2147483648 4294967295))) { throw 'SYNC_OUTCOME_INVALID' }
    if ($null -ne $r.retention_reason -and
        ($r.retention_reason -isnot [string] -or
         $r.retention_reason -cnotin @('NO_CHANGE','WRITE_BUDGET','DAILY_KV_LIMIT','CANDIDATE_UNAVAILABLE'))) {
        throw 'SYNC_OUTCOME_INVALID'
    }
    if ($r.status -ceq 'RETAINED_LAST_GOOD' -and
        ($r.pointer_state -cne 'NOT_ATTEMPTED' -or $r.error_category -cne 'NONE' -or $r.phase -cne 'COMPLETE' -or
         $r.retention_reason -cnotin @('NO_CHANGE','WRITE_BUDGET','DAILY_KV_LIMIT','CANDIDATE_UNAVAILABLE') -or
         $r.retained_run_id -isnot [string] -or $r.retained_run_id -cnotmatch '^\d{8}T\d{6}Z-[0-9a-f]{12}$')) {
        throw 'SYNC_OUTCOME_INVALID'
    }
    return $r
}

function Invoke-AdmittedLocalMaintenance([bool]$PublicationConfirmed) {
    $m = [ordered]@{data_status='NOT_RUN';data_exit=$null;top20_status='NOT_RUN';top20_exit=$null;prune_status='NOT_RUN'}
    # Never prune against a guessed current pointer after failed/unconfirmed sync.
    if ($PublicationConfirmed) {
        try { Remove-OldRuns; $m.prune_status='DONE' } catch { $m.prune_status='FAILED' }
    } else { $m.prune_status='SKIPPED_PUBLICATION_UNCONFIRMED' }
    $elapsed = [int]((Get-Date) - $runStarted).TotalSeconds
    if ($GuidanceMachinePublicationEnabled -and $null -ne $presealDaily) {
        $m.data_exit=$presealDaily.ExitCode
        $m.data_status=if (-not $presealDaily.Completed) {$presealDaily.Status} elseif ($presealDaily.ExitCode -eq 0) {'LOCAL_REFRESH_COMPLETED_PRESEAL'} else {'FAILED_EXIT_OBSERVED'}
    } elseif ($elapsed -lt $PostSealBudgetSeconds) {
        try {
            $budget = [Math]::Min($RefreshTimeoutSeconds, [Math]::Max(60, $PostSealBudgetSeconds - $elapsed))
            if ($GuidanceAutoUpdateEnabled) {
                Import-Module (Join-Path $repo 'scripts\revenue_guidance_backend.psm1') -ErrorAction Stop
                # Actual millisecond remainder: no old Max(60) extension of a
                # nearly exhausted run. WHOLE daily-child observation is bounded
                # independently of its private host and ordinary step slices.
                $remaining=[long][Math]::Floor([Math]::Max(0, $PostSealBudgetSeconds * 1000L - ((Get-Date) - $runStarted).TotalMilliseconds))
                $left=[long][Math]::Min($GuidanceBudgetMilliseconds,[Math]::Min($RefreshTimeoutSeconds * 1000L,$remaining))
                $dailyArgs=@('-NoProfile','-NonInteractive','-File',(Join-Path $repo 'scripts\run_daily_data_refresh.ps1'),
                    '-GuidanceAutoUpdateEnabled','-GuidanceBudgetMilliseconds',[string][Math]::Max(1L,$left))
                if ($GuidanceDirtyRebuildEnabled) { $dailyArgs += '-GuidanceDirtyRebuildEnabled' }
                $daily=Invoke-GuidanceObservedProcess -Label 'DATA_REFRESH' -Executable 'C:\Program Files\PowerShell\7\pwsh.exe' `
                    -Arguments $dailyArgs -WorkingDirectory $repo -RemainingMilliseconds $left
                $m.data_exit=$daily.ExitCode
                $m.data_status=if (-not $daily.Completed) {$daily.Status} elseif ($daily.ExitCode -eq 0) {'LOCAL_REFRESH_COMPLETED'} else {'FAILED_EXIT_OBSERVED'}
            } else {
                # @(if ...): `$x = if (...) { @(...) } else { @() }` assigns $null, which Start-Process refuses.
                $dailyArgs = @(if ($GuidanceDirtyRebuildEnabled) { '-GuidanceDirtyRebuildEnabled' })
                $m.data_exit = Invoke-BoundedScript 'DATA_REFRESH' (Join-Path $repo 'scripts\run_daily_data_refresh.ps1') $dailyArgs $budget
                $m.data_status = if ($m.data_exit -eq 0) { 'LOCAL_REFRESH_COMPLETED' } else { 'FAILED' }
            }
        } catch { $m.data_status='LOCAL_EXCEPTION' }
    } else { $m.data_status='SKIPPED_BUDGET' }
    if ($null -ne $script:MachineRetainedOutcome -or $script:MachineHeartbeatRunId) {
        $m.top20_status='RETAINED_LAST_GOOD'; $m.top20_exit=0
        return $m # no second ranking/export/ACK after the protected host suppressed it
    }
    # Data failure does not silently starve the separate due/backoff-admitted Top20 path.
    $elapsed = [int]((Get-Date) - $runStarted).TotalSeconds
    if ($elapsed -lt $PostSealBudgetSeconds) {
        try {
            $script:RefreshTimeoutSeconds = [Math]::Min($RefreshTimeoutSeconds, [Math]::Max(60, $PostSealBudgetSeconds - $elapsed))
            $top = Invoke-Top20Refresh
            $m.top20_status = $top.Status
            $m.top20_exit = $top.ExitCode
        } catch {
            $m.top20_status='LOCAL_EXCEPTION'
            Invoke-LoggedNative { & $py 'scripts\top20_carry_forward.py' record --result fail --note 'LOCAL_MAINTENANCE_EXCEPTION' } | Out-Null
        }
    } else { $m.top20_status='SKIPPED_BUDGET' }
    return $m
}

# Only the real scheduled wrapper can create a process-bound, durable claim.
# CLI operands cannot supply launch time or schedule identity to the Python publisher.
if ($RequireApprovedAllowance) {
    try {
        $taskName = 'InvestorIntelligenceSealedFreshness'
        $scheduled = Get-ScheduledTask -TaskName $taskName -ErrorAction Stop
        if ([string]$scheduled.State -cne 'Running') { throw 'ROLLOUT_TASK_NOT_RUNNING' }
        $taskInfo = Get-ScheduledTaskInfo -TaskName $taskName -ErrorAction Stop
        $lastRunUtc = ([DateTimeOffset]$taskInfo.LastRunTime).ToUniversalTime()
        $lastRunUtc = $lastRunUtc.AddTicks(-($lastRunUtc.Ticks % 10000000L))
        # Trigger identity is the NOMINAL trigger from the task definition, not the jittered LastRunTime:
        # exactly one enabled time trigger, hourly repetition, no RandomDelay.
        $taskTriggers = @($scheduled.Triggers)
        if ($taskTriggers.Count -ne 1) { throw 'ROLLOUT_TRIGGER_COUNT' }
        $taskTrigger = $taskTriggers[0]
        if ([string]$taskTrigger.CimClass.CimClassName -cne 'MSFT_TaskTimeTrigger' -or $taskTrigger.Enabled -ne $true) { throw 'ROLLOUT_TRIGGER_KIND' }
        if ([string]$taskTrigger.Repetition.Interval -cne 'PT1H') { throw 'ROLLOUT_TRIGGER_INTERVAL' }
        if (-not [string]::IsNullOrEmpty([string]$taskTrigger.RandomDelay)) { throw 'ROLLOUT_TRIGGER_RANDOM_DELAY' }
        $startText = [string]$taskTrigger.StartBoundary
        if ($startText -notmatch '^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(Z|[+-]\d{2}:\d{2})$') { throw 'ROLLOUT_TRIGGER_BOUNDARY' }
        $startUtc = ([DateTimeOffset]::Parse($startText, [Globalization.CultureInfo]::InvariantCulture)).ToUniversalTime()
        if ($lastRunUtc -lt $startUtc) { throw 'ROLLOUT_LASTRUN_BEFORE_START' }
        $hourTicks = 36000000000L
        $nominalUtc = $startUtc.AddTicks([long][Math]::Floor(($lastRunUtc - $startUtc).Ticks / $hourTicks) * $hourTicks)
        $startJitter = ($lastRunUtc - $nominalUtc).TotalSeconds
        if ($startJitter -lt 0 -or $startJitter -gt 60) { throw 'ROLLOUT_START_JITTER_EXCEEDED' }
        $elapsedFromTrigger = ($script:RolloutEntryUtc - $nominalUtc).TotalSeconds
        if ($elapsedFromTrigger -lt 0 -or $elapsedFromTrigger -gt 300) { throw 'ROLLOUT_TRIGGER_OUTSIDE_WINDOW' }
        $root = Join-Path $logDir 'approved-allowances'
        Assert-PlainLocalRefreshPath $root
        if (-not (Test-Path -LiteralPath $root)) { [void](New-Item -ItemType Directory -Path $root) }
        $proof = [ordered]@{
            schema='rollout-wrapper-launch-v1'; task_name=$taskName
            trigger_utc=$nominalUtc.ToString('yyyy-MM-ddTHH:mm:ssZ')
            launch_utc=$script:RolloutEntryUtc.ToString('yyyy-MM-ddTHH:mm:ss.ffffffZ')
            wrapper_pid=[int]$PID
            wrapper_started_utc=([DateTimeOffset]$script:RolloutWrapperStartedUtc).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ss.ffffffZ')
            wrapper_path=[IO.Path]::GetFullPath($MyInvocation.MyCommand.Path)
            scheduler_last_run_utc=$lastRunUtc.ToString('yyyy-MM-ddTHH:mm:ssZ')
        }
        $json = ConvertTo-Json -InputObject $proof -Depth 3 -Compress
        $bytes = (New-Object Text.UTF8Encoding($false)).GetBytes($json)
        $sha = [Security.Cryptography.SHA256]::Create()
        try { $hex = -join ($sha.ComputeHash($bytes) | ForEach-Object { $_.ToString('x2') }) }
        finally { $sha.Dispose() }
        $path = Join-Path $root ('rollout-launch-' + $hex + '.json')
        $file = New-Object IO.FileStream($path, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::None)
        try { $file.Write($bytes,0,$bytes.Length); $file.Flush($true) } finally { $file.Dispose() }
        $env:II_ROLLOUT_LAUNCH_PROOF = $path
    } catch {
        Write-Host 'SEALED_REFRESH_FAILED phase=ROLLOUT_LAUNCH_BINDING pointer_state=NOT_ATTEMPTED maintenance=NOT_ADMITTED'
        exit 1
    }
} else { Remove-Item Env:II_ROLLOUT_LAUNCH_PROOF -ErrorAction SilentlyContinue }

try { Enter-V213OperationLock -Owner 'SealedRefresh' -TimeoutSeconds 0 | Out-Null }
catch {
    # No producer or CLI work without the owned operation lock.
    $busy = $_.Exception.Message -like 'V213_OPERATION_LOCK_BUSY;*'
    # v3.4.2 scheduled mode: a busy lock is an unconfirmed refresh, never a silent success.
    if ($busy -and $V342SecOnly) {
        Write-Host 'V342_SCHEDULED_REFRESH_FAILED phase=LOCK code=V342_OPERATION_LOCK_BUSY pointer_state=NOT_ATTEMPTED'
        exit 75
    }
    Write-Host ('SEALED_REFRESH_SKIPPED phase=LOCK maintenance=NOT_ADMITTED busy=' + $busy)
    if ($busy) { exit 0 } else { exit 1 }
}
$script:OperationalLogFailed = $false
$primaryCode = 0
$outcomePath = $null
$primaryPhase = 'GENERATE'
$pointerState = 'NOT_ATTEMPTED'
$primaryCategory = 'NONE'
$runId = ''
$maintenance = $null
$retainedOutcome = $null
$presealDaily = $null
$script:MachinePublisherArgs=@()
$script:MachineRetainedOutcome=$null
$script:MachineHeartbeatRunId=$null
$script:IndependentProducts=$null
$maintenanceAdmitted = $true
$py = if ($env:PROJECT_PYTHON) { $env:PROJECT_PYTHON } else { 'python' }
# v3.5.8: best-effort sweep of outcome temp files older than 24 h (a retryable sealed-sync outcome the :42 retry never consumed, a timed-out retry's leftover)
try {
    $sweepPath = Join-Path $repo 'scripts\sweep_cache_tmp.py'
    if (Test-Path -LiteralPath $sweepPath -PathType Leaf) { & $py -B $sweepPath --runtime-root $repo 2>&1 | Out-Null }
} catch {}
if ($V342SecOnly) {
    # v3.4.2 unsigned scheduled mode: the Python cycle enforces cadence, the
    # installer-written enable file and the UTC-day PUT ledger and runs the
    # unchanged sync in-process. No model, legacy seven-field publication or fallback.
    $cycleCode=1
    try {
        if ($RequireApprovedAllowance -or $ApprovedAllowancePath) { throw 'V342_SIGNED_ALLOWANCE_NOT_SUPPORTED' }
        $cyclePath = Join-Path $repo 'scripts\v342_cycle.py'
        if (-not (Test-Path -LiteralPath $cyclePath -PathType Leaf)) { throw 'V342_INSTALLED_CYCLE_MISSING' }
        $argsV342 = @('-B', $cyclePath, '--runtime-root', $repo, '--mode', $(if($V342Recovery){'recovery'}else{'scheduled'}))
        $cycleLines = @(& $py @argsV342 2>&1 | ForEach-Object { [string]$_ })
        $cycleCode = $LASTEXITCODE
        # The runner prints only bounded status categories; avoid raw upstream logs.
        foreach($line in $cycleLines) {
            if ($line -match '^\{"(?:kv_plan_max|publication_attempted|pointer_state|real_sync|source|status)' -or
                $line -match '^V342_SCHEDULED_CYCLE_FAILED( code=V342_[A-Z0-9_]{1,60})?$') { Write-Host $line }
        }
        if ($cycleCode -ne 0) { throw 'V342_CYCLE_NOT_CONFIRMED' }
    } catch {
        Write-Host 'V342_SCHEDULED_REFRESH_FAILED pointer_state=UNCONFIRMED'
        $cycleCode=1
    } finally {
        Exit-V213OperationLock
    }
    exit $cycleCode
}
try {
    try {
        Set-Location $repo
        if ($GuidanceMachinePublicationEnabled) {
            $primaryPhase='MACHINE_PRESEAL'
            Invoke-MachinePresealDaily # local preseal only; admission is bound at BOTH real sync branches
            $primaryPhase='GENERATE'
            $retainedOutcome=$script:MachineRetainedOutcome
            if ($null -ne $retainedOutcome) { $runId=$retainedOutcome.run_id }
            if ($script:MachineHeartbeatRunId) { $runId=$script:MachineHeartbeatRunId }
        }
        if ($script:MachineHeartbeatRunId) {
            # Already replayed exact confirmed evidence; no second producer/export.
        } elseif ($CarryForwardTop20 -and $null -eq $retainedOutcome) {
            Add-Content -Path $log -Value "[$stamp] CARRY_FORWARD_TOP20 seal first"
            $sealed = Invoke-CarryForwardSeal
            if ($sealed.Code -ne 0) { $primaryCode=$sealed.Code; $primaryPhase=$sealed.Stage; $primaryCategory='GENERATION_OR_REPLAY_FAILED' }
            else { $runId=$sealed.RunId; $retainedOutcome=$sealed.Retained }
        } elseif ($null -eq $retainedOutcome) {
            # Machine mode already observed ONE actual pre-seal daily above;
            # machine-off retains r3's original data-before-generation behavior.
            if (-not $GuidanceMachinePublicationEnabled) {
            try {
                if ($GuidanceAutoUpdateEnabled) {
                    Import-Module (Join-Path $repo 'scripts\revenue_guidance_backend.psm1') -ErrorAction Stop
                    $remaining=[long][Math]::Floor([Math]::Max(0, $PostSealBudgetSeconds * 1000L - ((Get-Date) - $runStarted).TotalMilliseconds))
                    $left=[long][Math]::Min($GuidanceBudgetMilliseconds,[Math]::Min($RefreshTimeoutSeconds * 1000L,$remaining))
                    $dailyArgs=@('-NoProfile','-NonInteractive','-File',(Join-Path $repo 'scripts\run_daily_data_refresh.ps1'),
                        '-GuidanceAutoUpdateEnabled','-GuidanceBudgetMilliseconds',[string][Math]::Max(1L,$left))
                    if ($GuidanceDirtyRebuildEnabled) { $dailyArgs += '-GuidanceDirtyRebuildEnabled' }
                    $presealDaily=Invoke-GuidanceObservedProcess -Label 'DATA_REFRESH' -Executable 'C:\Program Files\PowerShell\7\pwsh.exe' `
                        -Arguments $dailyArgs -WorkingDirectory $repo -RemainingMilliseconds $left
                    Add-Content -Path $log -Value "[$stamp] ROTATION status=$($presealDaily.Status) exit=$($presealDaily.ExitCode)"
                } else {
                    # Exact disabled native invocation/logging behavior retained.
                    $dailyArgs = @()
                    $dailyShell = 'powershell'
                    if ($GuidanceDirtyRebuildEnabled) { $dailyArgs += '-GuidanceDirtyRebuildEnabled' }
                    & $dailyShell -NoProfile -NonInteractive -ExecutionPolicy Bypass -File `
                        (Join-Path $repo 'scripts\run_daily_data_refresh.ps1') @dailyArgs 2>&1 |
                        Tee-Object -FilePath $log -Append | Out-Null
                    Add-Content -Path $log -Value "[$stamp] ROTATION exit=$LASTEXITCODE"
                }
            } catch { Add-Content -Path $log -Value "[$stamp] ROTATION FAILED (publication continues)" }
            }
            $machineArgs=$script:MachinePublisherArgs
            $productArgs=@('--identity-shards','--market-observations','--price-shards')
            if (-not $GuidanceMachinePublicationEnabled) { $productArgs += '--bottleneck-v3' }
            $published = Invoke-LoggedNative { & $py 'scripts\publish_sealed_snapshot.py' --live-clock --reconcile-confirmed --snapshot-root $runsRoot @productArgs @machineArgs }
            if ($published.Code -ne 0) { $primaryCode=$published.Code; $primaryCategory='GENERATION_FAILED' }
            else {
                $runId=Get-PrintedRunId $published
                if (-not $runId) { $primaryCode=1; $primaryCategory='GENERATED_RUN_UNCONFIRMED' }
                if ($primaryCode -eq 0) { $retainedOutcome=Read-RetainedPublisherOutcome $published }
            }
        }
        if ($primaryCode -eq 0 -and $null -ne $retainedOutcome) {
            $primaryPhase='COMPLETE' # retained is successful, but no new publication/readback is claimed
        }
        if ($primaryCode -eq 0 -and $null -eq $retainedOutcome) {
            $primaryPhase = 'SYNC'
            $outcomePath = Join-Path $logDir ('sealed-sync-' + [guid]::NewGuid().ToString('N') + '.json')
            $runDir = Join-Path $runsRoot $runId
            try { Assert-PlainLocalRefreshPath $runDir }
            catch { $maintenanceAdmitted=$false; $primaryCategory='UNSAFE_RUN_ROOT'; throw }
            $admissionArgs = @()
            if ($RequireApprovedAllowance) { $admissionArgs += '--require-approved-allowance' }
            if (-not [string]::IsNullOrWhiteSpace($ApprovedAllowancePath)) { $admissionArgs += @('--approved-allowance', $ApprovedAllowancePath) }
            $pointerState='UNKNOWN'
            $synced = Invoke-LoggedNative { & $py 'scripts\sync_sealed_snapshot_kv.py' --run-dir $runDir --outcome-path $outcomePath @admissionArgs }
            $primaryCode = $synced.Code
            try {
                $outcome = Read-SafeSyncOutcome $outcomePath $runId
                $pointerState=$outcome.pointer_state
                $primaryCategory=$outcome.error_category
                $primaryPhase=$outcome.phase
                if ($primaryCode -eq 0 -and $outcome.status -ceq 'RETAINED_LAST_GOOD') {
                    $retainedOutcome=$outcome
                } elseif ($primaryCode -eq 0 -and ($outcome.status -cne 'SUCCEEDED' -or $pointerState -cne 'READBACK_CONFIRMED' -or $primaryCategory -cne 'NONE')) {
                    $primaryCode=1; $primaryCategory='SYNC_SUCCESS_UNPROVEN'
                } elseif ($primaryCode -ne 0 -and $primaryCategory -eq 'NONE') {
                    $primaryCategory='SYNC_PROCESS_FAILED'
                }
            } catch {
                $pointerState='UNKNOWN'; $primaryCategory='SYNC_OUTCOME_UNAVAILABLE'
                if ($primaryCode -eq 0) { $primaryCode=1 }
            }
        }
    } catch {
        if ($GuidanceMachinePublicationEnabled -and $_.Exception.Message -cin @('MACHINE_INPUTS_UNAVAILABLE','MACHINE_EVIDENCE_LIMIT','MACHINE_EXPORT_UNAVAILABLE','GUIDANCE_MACHINE_PROVIDER_UNAVAILABLE','BOOTSTRAP_REQUIRED','CONFIRMED_HEARTBEAT_UNAVAILABLE')) {
            $primaryCode=2; $primaryCategory=$_.Exception.Message
            if ($primaryPhase -eq 'MACHINE_PRESEAL' -and $primaryCategory -cin @(
                'MACHINE_INPUTS_UNAVAILABLE','MACHINE_EVIDENCE_LIMIT',
                'MACHINE_EXPORT_UNAVAILABLE','GUIDANCE_MACHINE_PROVIDER_UNAVAILABLE')) {
                # Preserve the machine failure and its exit 2, but let a
                # separate product-only seal retain its own independent clocks.
                # No second model/ranking producer, local Top20 or fresh ACK.
                $maintenanceAdmitted=$false
                $script:IndependentProducts=Invoke-IndependentProductsAfterMachineFailure -RequireApprovedAllowance:$RequireApprovedAllowance -ApprovedAllowancePath $ApprovedAllowancePath
                # An attempted or confirmed product pointer remains visible
                # even when the unrelated machine computation failed.
                if ($script:IndependentProducts.pointer_state -cin @('READBACK_CONFIRMED','ATTEMPTED_UNCONFIRMED','UNKNOWN')) {
                    $pointerState=$script:IndependentProducts.pointer_state
                }
                if ($script:IndependentProducts.status -ceq 'PRODUCTS_PUBLISHED') {
                    $runId=$script:IndependentProducts.run_id
                }
            }
        } elseif ($primaryCode -eq 0) { $primaryCode=1; if ($primaryCategory -eq 'NONE') { $primaryCategory='PRIMARY_EXCEPTION' } }
    }
    # Preserve the first primary failure. This finally-shaped continuation has
    # no extra publication, no sync, no LINE, and cannot turn that failure green.
    if ($CarryForwardTop20 -and $maintenanceAdmitted) {
        try { $maintenance=Invoke-AdmittedLocalMaintenance ($primaryCode -eq 0 -and $pointerState -eq 'READBACK_CONFIRMED') }
        catch { $maintenance=[ordered]@{data_status='UNKNOWN';top20_status='UNKNOWN';error_category='MAINTENANCE_EXCEPTION'} }
    } elseif (-not $maintenanceAdmitted) { $maintenance=[ordered]@{data_status='NOT_ADMITTED';top20_status='NOT_ADMITTED'} }
    $summary = [ordered]@{schema_version=1;primary_exit=$primaryCode;primary_phase=$primaryPhase;error_category=$primaryCategory;pointer_state=$pointerState;run_id=$runId;local_maintenance=$maintenance;secondary_log_failure=$script:OperationalLogFailed;publication_confirmed=($pointerState -eq 'READBACK_CONFIRMED');publication_operation_succeeded=($primaryCode -eq 0 -and $pointerState -eq 'READBACK_CONFIRMED')}
    if ($null -ne $retainedOutcome) {
        $summary['retained_last_good']=$true
        $summary['retention_reason']=$retainedOutcome.retention_reason
        $summary['retained_run_id']=$retainedOutcome.retained_run_id
    }
    if ($GuidanceAutoUpdateEnabled -and $null -ne $presealDaily) {
        $summary['daily_observation']=[ordered]@{status=$presealDaily.Status;attempted=$presealDaily.Attempted;
            completed=$presealDaily.Completed;exit=$presealDaily.ExitCode}
    }
    if ($null -ne $script:IndependentProducts) { $summary['independent_products']=$script:IndependentProducts }
    $line='SEALED_REFRESH_OUTCOME ' + ($summary | ConvertTo-Json -Depth 5 -Compress)
    Write-Host $line
    try { Add-Content -LiteralPath $log -Value $line -Encoding utf8 }
    catch { if ($primaryCode -eq 0) { $primaryCode=1 }; Write-Host 'SEALED_REFRESH_STATUS_WRITE_FAILED' }
} finally {
    # v3.5.8: the primary sync outcome is read once above; leaving it leaked ~1,000 files. Keep it only when the :42 retry can use it.
    if ($outcomePath) { Remove-SyncOutcome $outcomePath -KeepIfRetryable }
    try {
        if ($GuidanceAutoUpdateEnabled -and $null -ne (Get-Command Wait-GuidanceCustody -ErrorAction SilentlyContinue)) {
            Wait-GuidanceCustody # after publication/Top20/status continuation, before owner graph/lock unload
        }
    } finally { Exit-V213OperationLock }
}
exit $primaryCode
