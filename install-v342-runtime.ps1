# Investor Intelligence 3.4.2 source-package installer (transactional, unattended).
# E25 executor only runs -ValidateOnly / -StageOnly on its disposable B37 copy.
# Real install requires an independently issued, HMAC authenticated Master
# package acceptance, the exact manifest/ZIP hashes and a stopped old task.
[CmdletBinding()]
param(
  [string]$SourceRoot='',
  [string]$RuntimeRoot='',
  [string]$ManifestPath='',
  [string]$ArchivePath='',
  [string]$AcceptancePath='',
  [string]$StageRoot='',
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
if(!$ManifestPath){
  $manifestCandidate=Join-Path (Split-Path -Parent $SourceRoot) 'investor-intelligence-3.4.2.manifest.json'
  if(!(Test-Path -LiteralPath $manifestCandidate -PathType Leaf)){
    $manifestCandidate=Join-Path $SourceRoot 'investor-intelligence-3.4.2.manifest.json'
  }
  $ManifestPath=$manifestCandidate
}
$ManifestPath=[IO.Path]::GetFullPath($ManifestPath)
if(!$ArchivePath){
  $ArchivePath=Join-Path (Split-Path -Parent $ManifestPath) 'investor-intelligence-3.4.2.zip'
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
     $m.product_version -cne '3.4.2' -or
     $m.production_deploy_authorized -ne $false -or
     $null -eq $m.files -or @($m.files).Count -lt 4300 -or @($m.files).Count -gt 5000){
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
function Assert-MasterAcceptance([string]$Path){
  if(!$Path){throw 'V342_MASTER_SIGNED_ACCEPTANCE_REQUIRED'}
  $Path=[IO.Path]::GetFullPath($Path)
  Assert-NoReparse $Path
  if(!(Test-Path -LiteralPath $Path -PathType Leaf) -or
     (Get-Item -LiteralPath $Path).Length -gt 4096){
    throw 'V342_MASTER_ACCEPTANCE_NOT_AVAILABLE'
  }
  $approval=Get-Content -LiteralPath $Path -Raw -Encoding UTF8 | ConvertFrom-Json
  $fields=@($approval.PSObject.Properties.Name)
  $required=@('schema','archive_sha256','manifest_sha256','approved_utc','expires_utc','signature')
  $missing=@($required | Where-Object { $fields -cnotcontains $_ })
  if($fields.Count -ne 6 -or $missing.Count -ne 0){
    throw 'V342_MASTER_ACCEPTANCE_SCHEMA_INVALID'
  }
  if($approval.schema -cne 'V342_MASTER_ACCEPTED_PACKAGE_HMAC_V1' -or
     $approval.archive_sha256 -cne (Sha $ArchivePath) -or
     $approval.manifest_sha256 -cne (Sha $ManifestPath)){
    throw 'V342_MASTER_ACCEPTANCE_TARGET_MISMATCH'
  }
  $now=[DateTimeOffset]::UtcNow
  try{
    if(([string]$approval.approved_utc) -cnotmatch '^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$' -or
       ([string]$approval.expires_utc) -cnotmatch '^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$'){
      throw 'V342_MASTER_ACCEPTANCE_CLOCK_INVALID'
    }
    $issued=[DateTimeOffset]::Parse([string]$approval.approved_utc,
             [Globalization.CultureInfo]::InvariantCulture,[Globalization.DateTimeStyles]::AssumeUniversal)
    $expiry=[DateTimeOffset]::Parse([string]$approval.expires_utc,
             [Globalization.CultureInfo]::InvariantCulture,[Globalization.DateTimeStyles]::AssumeUniversal)
  }catch{throw 'V342_MASTER_ACCEPTANCE_CLOCK_INVALID'}
  if($issued -gt $now -or $expiry -le $now -or ($expiry-$issued).TotalHours -gt 24){
    throw 'V342_MASTER_ACCEPTANCE_EXPIRED'
  }
  $rawKey=[string]$env:V342_INSTALL_APPROVAL_HMAC_KEY_BASE64
  if(!$rawKey){throw 'V342_MASTER_SIGNING_KEY_MISSING'}
  try{$key=[Convert]::FromBase64String($rawKey)}
  catch{throw 'V342_MASTER_SIGNING_KEY_INVALID'}
  if($key.Length -lt 32){throw 'V342_MASTER_SIGNING_KEY_INVALID'}
  $material=@([string]$approval.schema,[string]$approval.archive_sha256,
    [string]$approval.manifest_sha256,[string]$approval.approved_utc,
    [string]$approval.expires_utc) -join '|'
  $hmac=[Security.Cryptography.HMACSHA256]::new($key)
  try{$computed=$hmac.ComputeHash([Text.Encoding]::UTF8.GetBytes($material))}
  finally{$hmac.Dispose();[Array]::Clear($key,0,$key.Length)}
  if([string]$approval.signature -cnotmatch '^[0-9a-f]{64}$'){
    throw 'V342_MASTER_ACCEPTANCE_SIGNATURE_INVALID'
  }
  $expected=New-Object byte[] 32
  for($i=0;$i -lt 32;$i++){$expected[$i]=[Convert]::ToByte(([string]$approval.signature).Substring(2*$i,2),16)}
  if($expected.Length -ne $computed.Length){throw 'V342_MASTER_ACCEPTANCE_SIGNATURE_INVALID'}
  $diff=0
  for($i=0;$i -lt $expected.Length;$i++){
    $diff=$diff -bor ($expected[$i] -bxor $computed[$i])
  }
  if($diff -ne 0){throw 'V342_MASTER_ACCEPTANCE_SIGNATURE_INVALID'}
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
Assert-MasterAcceptance $AcceptancePath
$parent=Split-Path -Parent $RuntimeRoot
Assert-NoReparse $parent
$task=Get-ScheduledTask -TaskName 'InvestorIntelligenceSealedFreshness' -ErrorAction SilentlyContinue
if($task -and [string]$task.State -ceq 'Running'){
  throw 'V342_INSTALL_TRUSTED_TASK_RUNNING'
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
  $register=Join-Path $RuntimeRoot 'register-v342-refresh-tasks.ps1'
  if(!(Test-Path -LiteralPath $register -PathType Leaf)){throw 'V342_REGISTER_MISSING'}
  & powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File $register -RuntimeRoot $RuntimeRoot -ValidateOnly | Out-Null
  if($LASTEXITCODE -ne 0){throw 'V342_REGISTER_PREFLIGHT_FAILED'}
  & powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File $register -RuntimeRoot $RuntimeRoot | Out-Null
  if($LASTEXITCODE -ne 0){throw 'V342_REGISTER_COMMIT_FAILED'}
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
Write-Output 'V342_INSTALLED_AND_REGISTERED = PASS; runtime_rollback_retained=true; signed_account_launch_required=true'
