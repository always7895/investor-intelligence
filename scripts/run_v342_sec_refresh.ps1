[CmdletBinding()] param([ValidateRange(20,120)][int]$CohortLimit = 65, [ValidatePattern('^[A-Za-z0-9._-]{1,32}$')][string]$CohortSeed = 'V342-FULL')
# v3.4.2 SEC-core refresh: the 12 B32/B33 steps in order, then B33 verification, under the v342_guard network guard and no model.
$ErrorActionPreference = 'Stop'; $start = Get-Date; $here = Split-Path -Parent $MyInvocation.MyCommand.Path; $repo = Split-Path -Parent $here; $scriptPath = Join-Path $repo 'scripts\sec_core_b33.py'; $pythonExe = (Get-Command python -ErrorAction Stop).Source
$saved = @{}; foreach ($n in 'SEC_CONTACT_EMAIL', 'SEC_CORE_USER_AGENT', 'B33_COHORT_SEED', 'B33_COHORT_LIMIT', 'B33_NO_MODEL', 'PYTHONPATH', 'B33_CACHE_NAMESPACE') { $saved[$n] = [Environment]::GetEnvironmentVariable($n, 'Process') }
$env:PYTHONPATH = Join-Path $here 'v342_guard'; $env:B33_CACHE_NAMESPACE = $CohortSeed; $env:B33_COHORT_SEED = $CohortSeed; $env:B33_COHORT_LIMIT = "$CohortLimit"; $env:B33_NO_MODEL = '1'; $env:PYTHONUTF8 = '1'
try {
    if ([string]::IsNullOrWhiteSpace($env:SEC_CONTACT_EMAIL)) { $env:SEC_CONTACT_EMAIL = [Environment]::GetEnvironmentVariable('SEC_CONTACT_EMAIL','User') }
    if ([string]::IsNullOrWhiteSpace($env:SEC_CORE_USER_AGENT)) { $env:SEC_CORE_USER_AGENT = [Environment]::GetEnvironmentVariable('SEC_CORE_USER_AGENT','User') }
    $failed = @(); Push-Location $repo
    try {
        foreach ($name in 'zh_names', 'identity_shards', 'serenity_signals', 'revenue_consensus', 'industry_rotation', 'company_reports', 'leopold_13f', 'public_events', 'guidance_release_check', 'bottleneck_v3', 'price_shards', 'market_observations') {
            $t0 = Get-Date; $out = @(& $pythonExe -B $scriptPath step $name 2>&1); $code = $LASTEXITCODE
            $out | ForEach-Object { [string]$_ } | Where-Object { $_ -match '^B32_STEP [a-z0-9_]+ (OK|DEGRADED_OPTIONAL|FAILED_REQUIRED) [A-Z0-9_]+$' } | ForEach-Object { Write-Host $_ }
            Write-Host ("STEP {0} exit={1} seconds={2}" -f $name, $code, [int]((Get-Date) - $t0).TotalSeconds)
            if ($code -ne 0) { $failed += $name }
        }
    } finally { Pop-Location }
    if ($failed.Count) { Write-Host ('V342_SEC_12STEP FAILED required=' + ($failed -join ',')); exit 1 }
    $verified = @(& $pythonExe -B $scriptPath verify 2>&1); $code = $LASTEXITCODE
    $verified | ForEach-Object { [string]$_ } | Where-Object { $_ -match '^(B32|B33)_VERIFY (OK|FAILED) [a-zA-Z0-9_ =-]+$' } | ForEach-Object { Write-Host $_ }
    if ($code -ne 0) { Write-Host 'V342_SEC_12STEP FAILED VERIFICATION'; exit 1 }
    Write-Host ('V342_SEC_12STEP OK seconds=' + [int]((Get-Date) - $start).TotalSeconds); exit 0
} finally { foreach ($n in $saved.Keys) { [Environment]::SetEnvironmentVariable($n, $saved[$n], 'Process') } }
