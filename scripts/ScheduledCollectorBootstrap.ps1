# Future master-approved SealedFreshness task action. This source does NOT
# register, edit or invoke a scheduled task. The action's PowerShell host MUST
# include: powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass
# before -File <runtime>\scripts\ScheduledCollectorBootstrap.ps1.
# SnapshotRoot remains explicit and unchanged from the captured action.
param(
 [Parameter(Mandatory=$true)][string]$Python,
 [Parameter(Mandatory=$true)][string]$RuntimeRoot,
 [switch]$ValidateOnly,
 [switch]$CarryForwardTop20,
 [int]$RefreshTimeoutSeconds=1800,
 [string]$TabbyUrl,
 [string]$TabbyModel,
 [Parameter(Mandatory=$true)][ValidateNotNullOrEmpty()][string]$SnapshotRoot,
 [int]$PostSealBudgetSeconds=2100,
 [int]$KeepRuns=48,
    [switch]$RequireApprovedAllowance,
    [string]$ApprovedAllowancePath = '',
 [switch]$GuidanceAutoUpdateEnabled,
 [switch]$GuidanceDirtyRebuildEnabled,
 [switch]$GuidanceMachinePublicationEnabled,
 [long]$GuidanceBudgetMilliseconds=600000
)
# An installed task action missing the exact host flag must fail closed
# before running any child, even if a caller bypasses the source action review.
# Compare exact argv, not a substring that could appear in a file path.
if (-not ([Environment]::GetCommandLineArgs() -contains '-NonInteractive')) {
    throw 'SEALED_FRESHNESS_ACTION_NONINTERACTIVE_REQUIRED'
}
$env:PSModulePath=[Environment]::GetFolderPath('MyDocuments')+'\WindowsPowerShell\Modules;'+$env:ProgramFiles+'\WindowsPowerShell\Modules;'+$env:SystemRoot+'\System32\WindowsPowerShell\v1.0\Modules'
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
if (-not $PSBoundParameters.ContainsKey('SnapshotRoot') -or [string]::IsNullOrWhiteSpace($SnapshotRoot)) { throw 'SNAPSHOT_ROOT_REQUIRED_FROM_ORIGINAL_ACTION' }
if (-not [IO.Path]::IsPathRooted($Python) -or -not (Test-Path -LiteralPath $Python -PathType Leaf)) { throw 'PROJECT_PYTHON_INVALID' }
if (-not [IO.Path]::IsPathRooted($RuntimeRoot) -or -not (Test-Path -LiteralPath $RuntimeRoot -PathType Container)) { throw 'RUNTIME_ROOT_INVALID' }
$env:PROJECT_PYTHON=[IO.Path]::GetFullPath($Python)
$env:PYTHONDONTWRITEBYTECODE='1'
if ($ValidateOnly) {
    $child = '& $env:PROJECT_PYTHON -B -c "import os,sys; assert os.path.samefile(sys.executable,os.environ[''PROJECT_PYTHON'']); print(''COLLECTOR_CHILD_PYTHON=PASS'')"; exit $LASTEXITCODE'
    $encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($child))
    & powershell.exe -NoProfile -NonInteractive -EncodedCommand $encoded
    if ($LASTEXITCODE -ne 0) { throw 'COLLECTOR_CHILD_PYTHON_FAILED' }
    exit 0
}
$forward=@{}
foreach ($key in $PSBoundParameters.Keys) { if ($key -notin @('Python','RuntimeRoot','ValidateOnly')) { $forward[$key]=$PSBoundParameters[$key] } }
# Forward the original action's explicit SnapshotRoot verbatim; no injected default.
& (Join-Path $RuntimeRoot 'scripts\run_production_sealed_refresh.ps1') @forward
exit $LASTEXITCODE
