# v3.4.5 off-slot hourly collector entrypoint (installed V213Runtime).
# Runs slow public-data collectors into data/cache/<name>/latest.json outside
# the 01/09/17Z publication slots. Zero KV PUTs, zero LINE calls, zero models.
[CmdletBinding()]
param(
  [string]$RuntimeRoot = '',
  [switch]$OfflineCheck
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
Set-StrictMode -Version Latest
$physicalRoot = [IO.Path]::GetFullPath((Split-Path -Parent $PSScriptRoot))
if ([string]::IsNullOrWhiteSpace($RuntimeRoot)) {
  $RuntimeRoot = Join-Path $env:LOCALAPPDATA 'InvestorIntelligence\V213Runtime'
}
$RuntimeRoot = [IO.Path]::GetFullPath($RuntimeRoot)
if (![string]::Equals($RuntimeRoot.TrimEnd('\'), $physicalRoot.TrimEnd('\'), [StringComparison]::OrdinalIgnoreCase)) {
  throw 'V345_COLLECT_RUNTIME_ROOT_MISMATCH'
}
$collector = Join-Path $RuntimeRoot 'scripts\v345_collect.py'
if (!(Test-Path -LiteralPath $collector -PathType Leaf)) {
  throw 'V345_COLLECT_SCRIPT_MISSING'
}
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONUTF8 = '1'
$python = if ($env:PROJECT_PYTHON) { $env:PROJECT_PYTHON } else { (Get-Command python -ErrorAction Stop).Source }
$pyArgs = @('-B', $collector, '--runtime-root', $RuntimeRoot)
if ($OfflineCheck) { $pyArgs += '--offline-check' }
& $python @pyArgs
if ($LASTEXITCODE -ne 0) {
  Write-Output 'V345_OFFSLOT_COLLECT = FAILED'
  exit 1
}
Write-Output 'V345_OFFSLOT_COLLECT = COMPLETE'
exit 0
