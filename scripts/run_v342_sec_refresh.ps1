# Installed v3.4.2 SEC-only 12-step publisher input. This is real original
# frozen B8.2 orchestration with protected allowlisted public SEC adapters.
# It makes NO KV/LINE/Cloudflare changes, starts NO model or shared service.
# Only a separately signed and cadenced publisher may promote its output.
[CmdletBinding()]
param(
 [ValidateRange(20,120)][int]$CohortLimit = 65,   # v3.5.9: >= 61 so dynamic pool (30) and static fallback (61) both run without truncation
 [ValidatePattern('^[A-Za-z0-9._-]{1,32}$')][string]$CohortSeed = 'V342-FULL',
 [ValidateSet('','b34-initial','b34-expanded')][string]$EvidenceLabel = ''
)
$ErrorActionPreference = 'Stop'
$start = Get-Date
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$repo = Split-Path -Parent $here
$scriptPath = Join-Path $repo 'scripts\sec_core_b33.py'
$original = Join-Path $repo 'scripts\run_daily_data_refresh.ps1'
$pythonExe = (Get-Command python -ErrorAction Stop).Source
$prevContact = $env:SEC_CONTACT_EMAIL
$prevUA = $env:SEC_CORE_USER_AGENT
$prevSeed = $env:B33_COHORT_SEED
$prevLimit = $env:B33_COHORT_LIMIT
$prevNoModel = $env:B33_NO_MODEL
$prevPythonPath = $env:PYTHONPATH
$prevCacheNamespace = $env:B33_CACHE_NAMESPACE
$env:PYTHONPATH = Join-Path $here "v342_guard"
$env:B33_CACHE_NAMESPACE = $CohortSeed
$env:B33_COHORT_SEED = $CohortSeed
$env:B33_COHORT_LIMIT = "$CohortLimit"
$env:B33_NO_MODEL = '1'
$env:PYTHONUTF8 = '1'
try {
    if ([string]::IsNullOrWhiteSpace($env:SEC_CONTACT_EMAIL)) {
        $env:SEC_CONTACT_EMAIL = [Environment]::GetEnvironmentVariable('SEC_CONTACT_EMAIL','User')
    }
    if ([string]::IsNullOrWhiteSpace($env:SEC_CORE_USER_AGENT)) {
        $env:SEC_CORE_USER_AGENT = [Environment]::GetEnvironmentVariable('SEC_CORE_USER_AGENT','User')
    }
    # The original accepted script detects dot-sourcing and does not start normal mode.
    . $original
    $runAdapter = {
        param([string]$Name,[string[]]$Arguments)
        # Original aggregation is preserved, but forbidden collectors are never called.
        $actual = @(& $pythonExe -B $scriptPath step $Name 2>&1)
        $status = $LASTEXITCODE
        $safe = @($actual | ForEach-Object { [string]$_ } |
                  Where-Object { $_ -match '^B32_STEP [a-z0-9_]+ (OK|DEGRADED_OPTIONAL|FAILED_REQUIRED) [A-Z0-9_]+$' })
        return [pscustomobject]@{ ExitCode=[int]$status; Lines=$safe }
    }
    $withSec = {
        param([scriptblock]$Work)
        # The B32 adapter independently refuses missing or invalid declared SEC contact.
        & $Work $true
    }
    $parameters = @{
        IfOlderThanHours = 0
        GuidanceAutoUpdateEnabled = $false
        GuidanceDirtyRebuildEnabled = $false
        GuidanceMachinePublicationEnabled = $false
        RunStep = $runAdapter
        RunGuidanceRanking = $null
        WithSecContact = $withSec
        GuidanceProvider = $null
    }
    $result = Invoke-DailyDataRefresh @parameters
    if ($null -eq $result) {
        Write-Host 'V342_SEC_12STEP FAILED NULL_RESULT'
        exit 2
    }
    if ($result.ExitCode -ne 0) {
        Write-Host ('V342_SEC_12STEP FAILED required=' + ($result.FailedSteps -join ','))
        exit 1
    }
    $verified = @(& $pythonExe -B $scriptPath verify 2>&1)
    $verificationCode = $LASTEXITCODE
    $safeVerify = @($verified | ForEach-Object { [string]$_ } |
                    Where-Object { $_ -match '^(B32|B33)_VERIFY (OK|FAILED) [a-zA-Z0-9_ =-]+$' })
    $safeVerify | ForEach-Object { Write-Host $_ }
    if ($verificationCode -ne 0) {
        Write-Host 'V342_SEC_12STEP FAILED VERIFICATION'
        exit 1
    }
    if ($EvidenceLabel) {
        $receipt = Join-Path $here ('integration-' + $EvidenceLabel + '-exit.json')
        if (Test-Path -LiteralPath $receipt) { throw 'B33_EVIDENCE_RECEIPT_EXISTS' }
        $record = [ordered]@{schema='B33_DIRECT_GUARDED_12STEP_RECEIPT_V1';run=$EvidenceLabel;exit_code=0;
            cohort_limit=$CohortLimit;cohort_seed=$CohortSeed;guard_active=$true;model_used=$false;
            external_writes=0;source_reads='ALLOWLIST_SEC_NASDAQTRADER';original_aggregate=$true;
            verified_twenty=$true;completed_utc=[DateTimeOffset]::UtcNow.ToString('o')}
        $record|ConvertTo-Json -Compress|Set-Content -LiteralPath $receipt -Encoding utf8
    }
    Write-Host ('V342_SEC_12STEP OK seconds=' + [int]((Get-Date)-$start).TotalSeconds)
    exit 0
}
finally {
    $env:SEC_CONTACT_EMAIL = $prevContact
    $env:SEC_CORE_USER_AGENT = $prevUA
    $env:B33_COHORT_SEED = $prevSeed
    $env:B33_COHORT_LIMIT = $prevLimit
    $env:B33_NO_MODEL = $prevNoModel
    $env:PYTHONPATH = $prevPythonPath
    $env:B33_CACHE_NAMESPACE = $prevCacheNamespace
}
