# v3.4.2 runtime: one cadenced SEC-only publication cycle under the machine-wide operation lock.
param([string]$SnapshotRoot = '', [switch]$V342SecOnly, [switch]$V342Recovery, [switch]$RequireApprovedAllowance, [string]$ApprovedAllowancePath = '')
$ErrorActionPreference = 'Stop'
function Assert-PlainLocalRefreshPath([string]$Path) {  # no UNC, control characters or junction on the way to the root
    if ($Path -notmatch '^[A-Za-z]:[\\/]' -or $Path -match '[\x00-\x1f]') { throw 'UNSAFE_ROOT' }
    for ($c = [IO.Path]::GetFullPath($Path); $c; $c = [IO.Path]::GetDirectoryName($c)) { if ((Test-Path -LiteralPath $c) -and ((Get-Item -LiteralPath $c -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw 'UNSAFE_ROOT' } }
}
function Enter-V213OperationLock([string]$Owner) {
    $m = New-Object Threading.Mutex($false, 'Local\InvestorIntelligence_V213_R75_OPERATION')
    try { $ok = $m.WaitOne(0) } catch [Threading.AbandonedMutexException] { $ok = $true }
    if (-not $ok) { $m.Dispose(); throw "V213_OPERATION_LOCK_BUSY requested_owner=$Owner" }
    $script:Lock = $m
}
function Exit-V213OperationLock { if ($script:Lock) { try { $script:Lock.ReleaseMutex() } catch {}; $script:Lock.Dispose(); $script:Lock = $null } }
try {
    if (-not $V342SecOnly) { throw 'V342_SEC_ONLY_REQUIRED' }  # the pre-v3.4.2 refresh pipeline is retired
    $repo = [IO.Path]::GetFullPath((Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)))
    $runs = if (-not $SnapshotRoot) { Join-Path $repo 'data\v342-snapshots' } elseif ([IO.Path]::IsPathRooted($SnapshotRoot)) { $SnapshotRoot } else { Join-Path $repo $SnapshotRoot }
    foreach ($p in @($repo, (Join-Path $repo 'scripts'), $runs)) { Assert-PlainLocalRefreshPath $p }
} catch { Write-Host 'SEALED_REFRESH_FAILED phase=ROOT_OR_PREREQUISITE pointer_state=NOT_ATTEMPTED maintenance=NOT_ADMITTED'; exit 1 }
try { Enter-V213OperationLock 'SealedRefresh' } catch {
    if ($_.Exception.Message -like 'V213_OPERATION_LOCK_BUSY*') { Write-Host 'V342_SCHEDULED_REFRESH_FAILED phase=LOCK code=V342_OPERATION_LOCK_BUSY pointer_state=NOT_ATTEMPTED'; exit 75 }
    Write-Host 'SEALED_REFRESH_SKIPPED phase=LOCK maintenance=NOT_ADMITTED busy=False'; exit 1
}
$py = if ($env:PROJECT_PYTHON) { $env:PROJECT_PYTHON } else { 'python' }
try { & $py -B (Join-Path $repo 'scripts\sweep_cache_tmp.py') --runtime-root $repo 2>&1 | Out-Null } catch {}
$cc = 1
try {
    if ($RequireApprovedAllowance -or $ApprovedAllowancePath) { throw 'V342_SIGNED_ALLOWANCE_NOT_SUPPORTED' }
    $lines = @(& $py -B (Join-Path $repo 'scripts\v342_cycle.py') --runtime-root $repo --mode $(if ($V342Recovery) { 'recovery' } else { 'scheduled' }) 2>&1 | ForEach-Object { [string]$_ })
    $cc = $LASTEXITCODE
    $lines | Where-Object { $_ -match '^\{"(?:kv_plan_max|publication_attempted|pointer_state|real_sync|source|status)' -or $_ -match '^V342_SCHEDULED_CYCLE_FAILED( code=V342_[A-Z0-9_]{1,60})?$' } | ForEach-Object { Write-Host $_ }
    if ($cc -ne 0) { throw 'V342_CYCLE_NOT_CONFIRMED' }
} catch { Write-Host 'V342_SCHEDULED_REFRESH_FAILED pointer_state=UNCONFIRMED'; $cc = 1 } finally { Exit-V213OperationLock }
exit $cc
