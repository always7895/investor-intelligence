# Investor Intelligence 3.4.2 source-package installer (transactional, unattended).
# E25 executor only runs -ValidateOnly / -StageOnly on its disposable B37 copy.
# Real install requires -ExpectedSha256 equal to the ZIP's SHA-256 (the HMAC approval
# ceremony is retired), the manifest-verified payload and a stopped old task.
[CmdletBinding()]
param(
  [string]$SourceRoot='',
  [string]$RuntimeRoot='',
  [string]$ManifestPath='',
  [string]$ArchivePath='',
  [string]$ExpectedSha256='',
  [string]$StageRoot='',
  [string]$TaskName='InvestorIntelligenceSealedFreshness',
  [string[]]$LegacyTaskNames=@('InvestorIntelligence-v21-MorningRefresh','InvestorIntelligence-v21-EveningRefresh'),
  [ValidateSet('S4U','Interactive')][string]$LogonType='S4U',
  [switch]$ValidateOnly,
  [switch]$StageOnly
)
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
Set-StrictMode -Version Latest
if($ValidateOnly -and $StageOnly){throw 'V342_INSTALL_MODE_CONFLICT'}
if(!$SourceRoot){$SourceRoot=Split-Path -Parent $MyInvocation.MyCommand.Path}
$SourceRoot=[IO.Path]::GetFullPath($SourceRoot)
if(!$RuntimeRoot){$RuntimeRoot=Join-Path $env:LOCALAPPDATA 'InvestorIntelligence\V213Runtime'}
$RuntimeRoot=[IO.Path]::GetFullPath($RuntimeRoot)
# The version is the one the package itself carries (config\v342-publication-cadence.json, written by tools/golive/build_v342_package.py); the manifest's
# product_version must equal it, so nothing here is edited per release.
$ProductVersion=''
try{$ProductVersion=[string](Get-Content -LiteralPath (Join-Path $SourceRoot 'config\v342-publication-cadence.json') -Raw -Encoding UTF8 | ConvertFrom-Json).version}catch{}
if($ProductVersion -cnotmatch '^\d+\.\d+\.\d+$'){throw 'V342_PRODUCT_VERSION_UNREADABLE'}
if(!$ManifestPath){
  $manifestCandidate=Join-Path (Split-Path -Parent $SourceRoot) ('investor-intelligence-'+$ProductVersion+'.manifest.json')
  if(!(Test-Path -LiteralPath $manifestCandidate -PathType Leaf)){
    $manifestCandidate=Join-Path $SourceRoot ('investor-intelligence-'+$ProductVersion+'.manifest.json')
  }
  $ManifestPath=$manifestCandidate
}
$ManifestPath=[IO.Path]::GetFullPath($ManifestPath)
if(!$ArchivePath){
  $ArchivePath=Join-Path (Split-Path -Parent $ManifestPath) ('investor-intelligence-'+$ProductVersion+'.zip')
}
$ArchivePath=[IO.Path]::GetFullPath($ArchivePath)

function Assert-NoReparse([string]$Path){
  if($Path.StartsWith('\\.\',[StringComparison]::Ordinal) -or $Path -match '[\x00-\x1f]'){throw 'V342_INSTALL_TOPOLOGY_INVALID'}
  $at=[IO.Path]::GetFullPath($Path)
  while($at){
    if(Test-Path -LiteralPath $at){
      $item=Get-Item -LiteralPath $at -Force
      if(($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0){
        throw 'V342_INSTALL_REPARSE_REFUSED'
      }
    }
    $at=[IO.Path]::GetDirectoryName($at)
  }
}
function Sha([string]$File){
  if(!(Test-Path -LiteralPath $File -PathType Leaf)){throw 'V342_INSTALL_INPUT_MISSING'}
  return (Get-FileHash -LiteralPath $File -Algorithm SHA256 -ErrorAction Stop).Hash.ToLowerInvariant()
}
function RelPath([string]$Relative){
  if(!$Relative -or $Relative.StartsWith('/') -or $Relative.StartsWith('\') -or
     $Relative.Contains(':') -or $Relative.Contains('\') -or
     $Relative -match '(^|/)\.\.?(/|$)' -or $Relative -match '[\x00-\x1f]'){
      throw 'V342_INSTALL_RELATIVE_PATH_INVALID'
  }
  return $Relative.Replace('/','\')
}
function Verify-Package {
  Assert-NoReparse $SourceRoot
  Assert-NoReparse $ManifestPath
  Assert-NoReparse $ArchivePath
  if(!(Test-Path -LiteralPath $SourceRoot -PathType Container)){throw 'V342_SOURCE_UNAVAILABLE'}
  if(!(Test-Path -LiteralPath $ManifestPath -PathType Leaf)){throw 'V342_MANIFEST_MISSING'}
  $raw=Get-Content -LiteralPath $ManifestPath -Raw -Encoding UTF8
  $m=$raw | ConvertFrom-Json
  if($m.schema -cne 'B37_V342_WIRED_PACKAGE_V1' -or
     $m.product_version -cne $ProductVersion -or
     $m.production_deploy_authorized -ne $false -or
     $null -eq $m.files -or @($m.files).Count -lt 3450 -or @($m.files).Count -gt 3850){
       throw 'V342_MANIFEST_NOT_ACCEPTED_FORMAT'
  }
  $seen=New-Object 'System.Collections.Generic.HashSet[string]' ([StringComparer]::Ordinal)
  foreach($r in @($m.files)){
    $rel=RelPath ([string]$r.path)
    if(!$seen.Add([string]$r.path)){throw 'V342_MANIFEST_DUPLICATE'}
    $src=Join-Path $SourceRoot $rel
    Assert-NoReparse $src
    if(!(Test-Path -LiteralPath $src -PathType Leaf) -or
       [int64](Get-Item -LiteralPath $src).Length -ne [int64]$r.bytes -or
       (Sha $src) -cne [string]$r.sha256){
      throw 'V342_MANIFEST_HASH_MISMATCH'
    }
  }
  if((Sha $ArchivePath) -cnotmatch '^[0-9a-f]{64}$'){
     throw 'V342_ARCHIVE_DIGEST_INVALID'
  }
  return $m
}
function Copy-VerifiedPayload([string]$Destination,[object]$M){
  Assert-NoReparse $Destination
  if(Test-Path -LiteralPath $Destination){throw 'V342_STAGE_COLLISION'}
  [void](New-Item -ItemType Directory -Path $Destination -Force)
  foreach($r in @($M.files)){
    $rel=RelPath ([string]$r.path)
    $src=Join-Path $SourceRoot $rel
    $target=Join-Path $Destination $rel
    $dir=Split-Path -Parent $target
    if(!(Test-Path -LiteralPath $dir -PathType Container)){
      [void](New-Item -ItemType Directory -Force -Path $dir)
    }
    Copy-Item -LiteralPath $src -Destination $target -Force
    if((Sha $target) -cne [string]$r.sha256){throw 'V342_STAGED_BYTE_MISMATCH'}
  }
}
# Verify every B37 included payload byte against its immutable manifest before
# accepting any trigger, cached state, approval or installed runtime mutation.
$manifest=Verify-Package
Assert-NoReparse $RuntimeRoot
if($ValidateOnly){
  Write-Output 'V342_INSTALL_VALIDATION = PASS; source_manifest_hash_verified=true; mutation=false'
  exit 0
}
if($StageOnly){
  if(!$StageRoot){throw 'V342_STAGE_ONLY_ROOT_REQUIRED'}
  $stage=[IO.Path]::GetFullPath($StageRoot)
  if([string]::Equals($stage.TrimEnd('\'),$RuntimeRoot.TrimEnd('\'),[StringComparison]::OrdinalIgnoreCase)){
    throw 'V342_STAGE_CANNOT_TARGET_RUNTIME'
  }
  Copy-VerifiedPayload $stage $manifest
  Write-Output 'V342_INSTALL_STAGED_ONLY = PASS; mutation_limited_to_supplied_staging_root=true; scheduled_tasks_unchanged=true'
  exit 0
}
if($ExpectedSha256 -cnotmatch '^[0-9a-f]{64}$'){throw 'V342_EXPECTED_SHA256_REQUIRED'}
if((Sha $ArchivePath) -cne $ExpectedSha256){throw 'V342_ARCHIVE_SHA256_MISMATCH'}
$parent=Split-Path -Parent $RuntimeRoot
Assert-NoReparse $parent
$task=Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if($task -and [string]$task.State -ceq 'Running'){
  throw 'V342_INSTALL_TRUSTED_TASK_RUNNING'
}
# v3.4.2 unsigned scheduled publication is safe only while the installer-written
# enable file exists. Contain first: remove it before any runtime swap; it is
# rewritten only as the very last step of a fully successful install. The PUT
# ledger lives in V342State beside the runtime root (never inside it), so a
# swap, rollback or reinstall cannot reset the current UTC-day ledger.
$stateDir=Join-Path $parent 'V342State'
Assert-NoReparse $stateDir
$enableFile=Join-Path $stateDir 'publication-enabled.json'
if(Test-Path -LiteralPath $enableFile -PathType Leaf){Remove-Item -LiteralPath $enableFile -Force -ErrorAction Stop}
function Invoke-V342Ledger([string]$Command){
  $python=if($env:PROJECT_PYTHON){$env:PROJECT_PYTHON}else{(Get-Command python -ErrorAction Stop).Source}
  $script=Join-Path $RuntimeRoot 'scripts\v342_put_ledger.py'
  & $python -B $script $Command --runtime-root $RuntimeRoot | Out-Null
  if($LASTEXITCODE -ne 0){throw ('V342_PUT_LEDGER_'+$Command.ToUpperInvariant()+'_FAILED')}
}
$tag=[Guid]::NewGuid().ToString('N')
$stageRoot=Join-Path $parent ('V342.stage.'+$tag)
$backupRoot=Join-Path $parent ('V342.previous.'+$tag)
$hadRuntime=Test-Path -LiteralPath $RuntimeRoot -PathType Container
$swapped=$false
try{
  Copy-VerifiedPayload $stageRoot $manifest
  if($hadRuntime){
    # Copy existing mutable user/runtime caches (do not reset signed admission,
    # owner pairing, publication ledgers or prior rollback state).
    $oldData=Join-Path $RuntimeRoot 'data'
    if(Test-Path -LiteralPath $oldData -PathType Container){
      $newData=Join-Path $stageRoot 'data'
      [void](New-Item -ItemType Directory -Force -Path $newData)
      & robocopy.exe $oldData $newData /E /COPY:DAT /DCOPY:DAT /R:1 /W:1 /NFL /NDL /NP | Out-Null
      if($LASTEXITCODE -gt 7){throw 'V342_MUTABLE_STATE_COPY_FAILED'}
    }
    Move-Item -LiteralPath $RuntimeRoot -Destination $backupRoot -ErrorAction Stop
  }
  Move-Item -LiteralPath $stageRoot -Destination $RuntimeRoot -ErrorAction Stop
  $swapped=$true
  # Explicit install-day PUT ledger: created only when absent (seeded with the
  # cadence tries already reserved today); an existing ledger is validated, never reset.
  Invoke-V342Ledger 'init'
  # v3.5.8: one-time best-effort sweep of leaked freshness-read-/sealed-sync- temp files older than 24 h (exact patterns, data\cache only)
  try{
    $sweepPy=if($env:PROJECT_PYTHON){$env:PROJECT_PYTHON}else{(Get-Command python -ErrorAction Stop).Source}
    & $sweepPy -B (Join-Path $RuntimeRoot 'scripts\sweep_cache_tmp.py') --runtime-root $RuntimeRoot | Out-Null
  }catch{}
  $register=Join-Path $RuntimeRoot 'register-v342-refresh-tasks.ps1'
  if(!(Test-Path -LiteralPath $register -PathType Leaf)){throw 'V342_REGISTER_MISSING'}
  & powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File $register -RuntimeRoot $RuntimeRoot -TaskName $TaskName -LegacyTaskNames ($LegacyTaskNames -join ',') -LogonType $LogonType -ValidateOnly | Out-Null
  if($LASTEXITCODE -ne 0){throw 'V342_REGISTER_PREFLIGHT_FAILED'}
  & powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File $register -RuntimeRoot $RuntimeRoot -TaskName $TaskName -LegacyTaskNames ($LegacyTaskNames -join ',') -LogonType $LogonType | Out-Null
  if($LASTEXITCODE -ne 0){throw 'V342_REGISTER_COMMIT_FAILED'}
  Invoke-V342Ledger 'enable'
}catch{
  # Roll back only paths involved in this exact install; retained old runtime
  # remains under the same parent. No broad cleanup or service restart.
  if($swapped -and (Test-Path -LiteralPath $RuntimeRoot -PathType Container)){
    $failed=Join-Path $parent ('V342.unconfirmed.'+$tag)
    Move-Item -LiteralPath $RuntimeRoot -Destination $failed -ErrorAction SilentlyContinue
  }
  if($hadRuntime -and (Test-Path -LiteralPath $backupRoot -PathType Container)){
    if(!(Test-Path -LiteralPath $RuntimeRoot)){
      Move-Item -LiteralPath $backupRoot -Destination $RuntimeRoot -ErrorAction Stop
    }else{throw 'V342_INSTALL_ROLLBACK_UNPROVEN'}
  }
  throw 'V342_INSTALL_FAILED_WITH_ROLLBACK_ATTEMPT'
}
Write-Output 'V342_INSTALLED_AND_REGISTERED = PASS; runtime_rollback_retained=true; unsigned_utc_day_put_ledger=true; publication_enable_file_written=true'
