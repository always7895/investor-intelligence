# v3.4.2 actual scheduled publication entrypoint (installed V213Runtime).
# Python enforces B37 UTC cadence, the installer-written enable file and the
# durable UTC-day PUT ledger, then calls the unchanged sync in-process.
# No signed allowance exists in v3.4.2; Recovery mode is refused by the cycle.
[CmdletBinding()]
param(
  [string]$RuntimeRoot = '',
  [switch]$PreflightOnly,
  [ValidateSet('Scheduled','Recovery')][string]$Mode = 'Scheduled'
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
Set-StrictMode -Version Latest
$physicalRoot=[IO.Path]::GetFullPath((Split-Path -Parent $PSScriptRoot))
if ([string]::IsNullOrWhiteSpace($RuntimeRoot)) {
  $RuntimeRoot=Join-Path $env:LOCALAPPDATA 'InvestorIntelligence\V213Runtime'
}
$RuntimeRoot=[IO.Path]::GetFullPath($RuntimeRoot)
if (![string]::Equals($RuntimeRoot.TrimEnd('\'),$physicalRoot.TrimEnd('\'),[StringComparison]::OrdinalIgnoreCase)) {
  throw 'V342_WRAPPER_RUNTIME_ROOT_MISMATCH'
}
$cycle=Join-Path $RuntimeRoot 'scripts\v342_cycle.py'
$trusted=Join-Path $RuntimeRoot 'scripts\run_production_sealed_refresh.ps1'
if (!(Test-Path -LiteralPath $cycle -PathType Leaf) -or !(Test-Path -LiteralPath $trusted -PathType Leaf)) {
  throw 'V342_PUBLISH_CHAIN_MISSING'
}
if ($PreflightOnly) {
  $python=if ($env:PROJECT_PYTHON) {$env:PROJECT_PYTHON} else {(Get-Command python -ErrorAction Stop).Source}
  & $python -B $cycle --runtime-root $RuntimeRoot --preflight-only
  if ($LASTEXITCODE -ne 0) { throw 'V342_INSTALLED_PREFLIGHT_FAILED' }
  Write-Output 'V342_INSTALLED_PREFLIGHT_ONLY = PASS'
  exit 0
}
$env:PYTHONDONTWRITEBYTECODE='1'
$env:B33_NO_MODEL='1'
$cmd=@('-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',$trusted,
       '-V342SecOnly',
       '-SnapshotRoot',(Join-Path $RuntimeRoot 'data\v342-snapshots'))
if($Mode -ceq 'Recovery'){$cmd+='-V342Recovery'}
# This branch performs SEC refresh, SHA seal, cadence/PUT-ledger admission and
# the PUT/readback transaction. A missing enable file or PUT ledger fails with
# zero remote PUTs.
& powershell.exe @cmd
$code=$LASTEXITCODE
if ($code -ne 0) {
  Write-Output 'V342_SCHEDULED_PUBLICATION = FAILED'
  exit 1
}
Write-Output 'V342_SCHEDULED_PUBLICATION = COMPLETE'
exit 0
