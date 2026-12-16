[CmdletBinding()] param([string]$SourceRoot='',[string]$RuntimeRoot='',[string]$ManifestPath='',[string]$ArchivePath='',[string]$ExpectedSha256='',[string]$StageRoot='',[string]$TaskName='InvestorIntelligenceSealedFreshness',[string[]]$LegacyTaskNames=@('InvestorIntelligence-v21-MorningRefresh','InvestorIntelligence-v21-EveningRefresh'),[ValidateSet('S4U','Interactive')][string]$LogonType='S4U',[switch]$ValidateOnly,[switch]$StageOnly)
$ErrorActionPreference='Stop';$ProgressPreference='SilentlyContinue';Set-StrictMode -Version Latest;Set-Alias _jp Join-Path;function _tl([string]$p){Test-Path -LiteralPath $p -PathType Leaf};function _tc([string]$p){Test-Path -LiteralPath $p -PathType Container};function _tp([string]$p){Test-Path -LiteralPath $p};
if(-not ('V342FastHash' -as [type])){try{Add-Type -TypeDefinition 'using System;using System.Collections;using System.Collections.Concurrent;using System.Collections.Generic;using System.IO;using System.Security.Cryptography;using System.Threading;using System.Threading.Tasks;public static class V342FastHash{static string H(byte[] b){const string x="0123456789abcdef";char[] c=new char[b.Length*2];for(int i=0;i<b.Length;i++){c[i*2]=x[b[i]>>4];c[i*2+1]=x[b[i]&15];}return new string(c);}public static string One(string p){using(SHA256 a=SHA256.Create())using(FileStream s=new FileStream(p,FileMode.Open,FileAccess.Read,FileShare.ReadWrite,65536))return H(a.ComputeHash(s));}public static Hashtable Tree(string r){string rf=Path.GetFullPath(r).TrimEnd(''\\'',''/'')+Path.DirectorySeparatorChar;if(!Directory.Exists(rf))throw new DirectoryNotFoundException(rf);var d=new ConcurrentDictionary<string,string>(StringComparer.OrdinalIgnoreCase);Parallel.ForEach(Directory.EnumerateFiles(rf,"*",SearchOption.AllDirectories),()=>SHA256.Create(),(f,l,a)=>{using(FileStream s=new FileStream(f,FileMode.Open,FileAccess.Read,FileShare.ReadWrite,65536))d[f.Substring(rf.Length).Replace(''\\'',''/'')]=H(a.ComputeHash(s));return a;},a=>a.Dispose());var h=new Hashtable(d.Count,StringComparer.OrdinalIgnoreCase);foreach(var k in d)h[k.Key]=k.Value;return h;}public static Hashtable Files(IEnumerable<string> ps){var d=new ConcurrentDictionary<string,string>(StringComparer.OrdinalIgnoreCase);Parallel.ForEach(ps,()=>SHA256.Create(),(f,l,a)=>{using(FileStream s=new FileStream(f,FileMode.Open,FileAccess.Read,FileShare.ReadWrite,65536))d[f]=H(a.ComputeHash(s));return a;},a=>a.Dispose());var h=new Hashtable(d.Count,StringComparer.OrdinalIgnoreCase);foreach(var k in d)h[k.Key]=k.Value;return h;}public static bool CopyVerify(string sr,string dr,string[] rels,string[] shas){var ds=new HashSet<string>(StringComparer.OrdinalIgnoreCase);for(int i=0;i<rels.Length;i++){string p=Path.GetDirectoryName(Path.Combine(dr,rels[i]));if(!string.IsNullOrEmpty(p)&&ds.Add(p))Directory.CreateDirectory(p);}int bad=0;Parallel.For(0,rels.Length,()=>SHA256.Create(),(i,l,a)=>{if(Volatile.Read(ref bad)!=0)return a;string t=Path.Combine(dr,rels[i]);File.Copy(Path.Combine(sr,rels[i]),t,true);using(FileStream s=new FileStream(t,FileMode.Open,FileAccess.Read,FileShare.ReadWrite,65536))if(!string.Equals(H(a.ComputeHash(s)),shas[i],StringComparison.Ordinal))Interlocked.Exchange(ref bad,1);return a;},a=>a.Dispose());return bad==0;}}'}catch {}}
if($ValidateOnly -and $StageOnly){throw 'V342_INSTALL_MODE_CONFLICT'}
if(!$SourceRoot){$SourceRoot=Split-Path -Parent $MyInvocation.MyCommand.Path};$SourceRoot=[IO.Path]::GetFullPath($SourceRoot)
if(!$RuntimeRoot){$RuntimeRoot=_jp $env:LOCALAPPDATA 'InvestorIntelligence\V213Runtime'};$RuntimeRoot=[IO.Path]::GetFullPath($RuntimeRoot)
$ProductVersion='';try{$ProductVersion=[string](Get-Content -LiteralPath (_jp $SourceRoot 'config\v342-publication-cadence.json') -Raw -Encoding UTF8|ConvertFrom-Json).version}catch{}
if($ProductVersion -cnotmatch '^\d+\.\d+\.\d+$'){throw 'V342_PRODUCT_VERSION_UNREADABLE'}
if(!$ManifestPath){$c=_jp (Split-Path -Parent $SourceRoot) ('investor-intelligence-'+$ProductVersion+'.manifest.json');if(!(_tl $c)){$c=_jp $SourceRoot ('investor-intelligence-'+$ProductVersion+'.manifest.json')};$ManifestPath=$c};$ManifestPath=[IO.Path]::GetFullPath($ManifestPath)
if(!$ArchivePath){$ArchivePath=_jp (Split-Path -Parent $ManifestPath) ('investor-intelligence-'+$ProductVersion+'.zip')};$ArchivePath=[IO.Path]::GetFullPath($ArchivePath)
function _anr([string]$Path){if($Path.StartsWith('\\.\',[StringComparison]4) -or $Path -match '[\x00-\x1f]'){throw 'V342_INSTALL_TOPOLOGY_INVALID'};$at=[IO.Path]::GetFullPath($Path);while($at){if((_tp $at) -and (((Get-Item -LiteralPath $at -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0)){throw 'V342_INSTALL_REPARSE_REFUSED'};$at=[IO.Path]::GetDirectoryName($at)}}
function Sha([string]$File){if(!(_tl $File)){throw 'V342_INSTALL_INPUT_MISSING'};if('V342FastHash' -as [type]){[V342FastHash]::One([IO.Path]::GetFullPath($File))}else{(Get-FileHash -LiteralPath $File -Algorithm SHA256 -EA Stop).Hash.ToLowerInvariant()}}
function RelPath([string]$Relative){if(!$Relative -or $Relative.StartsWith('/') -or $Relative.StartsWith('\') -or $Relative.Contains(':') -or $Relative.Contains('\') -or $Relative -match '(^|/)\.\.?(/|$)' -or $Relative -match '[\x00-\x1f]'){throw 'V342_INSTALL_RELATIVE_PATH_INVALID'};$Relative.Replace('/','\')}
function _vpk{
_anr $SourceRoot;_anr $ManifestPath;_anr $ArchivePath
if(!(_tc $SourceRoot)){throw 'V342_SOURCE_UNAVAILABLE'};if(!(_tl $ManifestPath)){throw 'V342_MANIFEST_MISSING'}
$m=Get-Content -LiteralPath $ManifestPath -Raw -Encoding UTF8|ConvertFrom-Json
if($m.schema -cne 'B37_V342_WIRED_PACKAGE_V1' -or $m.product_version -cne $ProductVersion -or $m.production_deploy_authorized -ne $false -or $null -eq $m.files -or @($m.files).Count -lt 2500 -or @($m.files).Count -gt 4200){throw 'V342_MANIFEST_NOT_ACCEPTED_FORMAT'}
$seen=New-Object 'System.Collections.Generic.HashSet[string]' ([StringComparer]::Ordinal);$okDirs=New-Object 'System.Collections.Generic.HashSet[string]' ([StringComparer]::OrdinalIgnoreCase);[void]$okDirs.Add($SourceRoot.TrimEnd('\'))
$paths=New-Object 'System.Collections.Generic.List[string]';$shas=New-Object 'System.Collections.Generic.List[string]'
foreach($r in @($m.files)){
$rel=RelPath ([string]$r.path);if(!$seen.Add([string]$r.path)){throw 'V342_MANIFEST_DUPLICATE'};$src=_jp $SourceRoot $rel
if($src.StartsWith('\\.\',[StringComparison]4) -or $src -match '[\x00-\x1f]'){throw 'V342_INSTALL_TOPOLOGY_INVALID'}
$d=[IO.Path]::GetDirectoryName($src);$chain=New-Object 'System.Collections.Generic.List[string]'
while($d -and -not $okDirs.Contains($d)){$chain.Add($d);$d=[IO.Path]::GetDirectoryName($d)}
for($i=$chain.Count-1;$i -ge 0;$i--){$cd=$chain[$i];if([IO.Directory]::Exists($cd) -or [IO.File]::Exists($cd)){if(([IO.File]::GetAttributes($cd) -band [IO.FileAttributes]::ReparsePoint) -ne 0){throw 'V342_INSTALL_REPARSE_REFUSED'}};[void]$okDirs.Add($cd)}
if([IO.File]::Exists($src) -or [IO.Directory]::Exists($src)){$attr=[IO.File]::GetAttributes($src);if(($attr -band [IO.FileAttributes]::ReparsePoint) -ne 0){throw 'V342_INSTALL_REPARSE_REFUSED'};if(($attr -band [IO.FileAttributes]::Directory) -ne 0){throw 'V342_MANIFEST_HASH_MISMATCH'}}else{throw 'V342_MANIFEST_HASH_MISMATCH'}
if((New-Object IO.FileInfo $src).Length -ne [int64]$r.bytes){throw 'V342_MANIFEST_HASH_MISMATCH'}
$paths.Add($src);$shas.Add([string]$r.sha256)
}
if('V342FastHash' -as [type]){$fh=[V342FastHash]::Files($paths);for($i=0;$i -lt $paths.Count;$i++){if([string]$fh[$paths[$i]] -cne $shas[$i]){throw 'V342_MANIFEST_HASH_MISMATCH'}}}else{for($i=0;$i -lt $paths.Count;$i++){if((Sha $paths[$i]) -cne $shas[$i]){throw 'V342_MANIFEST_HASH_MISMATCH'}}}
if((Sha $ArchivePath) -cnotmatch '^[0-9a-f]{64}$'){throw 'V342_ARCHIVE_DIGEST_INVALID'};return $m
}
function _cvp([string]$Destination,[object]$M){
_anr $Destination;if(_tp $Destination){throw 'V342_STAGE_COLLISION'};[void](New-Item -ItemType Directory -Path $Destination -Force)
$files=@($M.files)
if('V342FastHash' -as [type]){
$rels=New-Object 'string[]' $files.Count;$shas=New-Object 'string[]' $files.Count
for($i=0;$i -lt $files.Count;$i++){$rels[$i]=RelPath ([string]$files[$i].path);$shas[$i]=[string]$files[$i].sha256}
if(-not [V342FastHash]::CopyVerify($SourceRoot,$Destination,$rels,$shas)){throw 'V342_STAGED_BYTE_MISMATCH'}
}else{
foreach($r in $files){$rel=RelPath ([string]$r.path);$target=_jp $Destination $rel;$dir=Split-Path -Parent $target;if(!(_tc $dir)){[void](New-Item -ItemType Directory -Force -Path $dir)};Copy-Item -LiteralPath (_jp $SourceRoot $rel) -Destination $target -Force;if((Sha $target) -cne [string]$r.sha256){throw 'V342_STAGED_BYTE_MISMATCH'}}
}
}
$manifest=_vpk;_anr $RuntimeRoot
if($ValidateOnly){Write-Output 'V342_INSTALL_VALIDATION = PASS; source_manifest_hash_verified=true; mutation=false';exit 0}
if($StageOnly){if(!$StageRoot){throw 'V342_STAGE_ONLY_ROOT_REQUIRED'};$stage=[IO.Path]::GetFullPath($StageRoot);if([string]::Equals($stage.TrimEnd('\'),$RuntimeRoot.TrimEnd('\'),[StringComparison]5)){throw 'V342_STAGE_CANNOT_TARGET_RUNTIME'};_cvp $stage $manifest;Write-Output 'V342_INSTALL_STAGED_ONLY = PASS; mutation_limited_to_supplied_staging_root=true; scheduled_tasks_unchanged=true';exit 0}
if($ExpectedSha256 -cnotmatch '^[0-9a-f]{64}$'){throw 'V342_EXPECTED_SHA256_REQUIRED'};if((Sha $ArchivePath) -cne $ExpectedSha256){throw 'V342_ARCHIVE_SHA256_MISMATCH'}
$parent=Split-Path -Parent $RuntimeRoot;_anr $parent;$task=Get-ScheduledTask -TaskName $TaskName -EA 0;if($task -and [string]$task.State -ceq 'Running'){throw 'V342_INSTALL_TRUSTED_TASK_RUNNING'}
$stateDir=_jp $parent 'V342State';_anr $stateDir;$enableFile=_jp $stateDir 'publication-enabled.json';if(_tl $enableFile){Remove-Item -LiteralPath $enableFile -Force -EA Stop}
function Get-Py{if($env:PROJECT_PYTHON){$env:PROJECT_PYTHON}else{(Get-Command python -EA Stop).Source}}
function _ivl([string]$Command){& (Get-Py) -B (_jp $RuntimeRoot 'scripts\v342_put_ledger.py') $Command --runtime-root $RuntimeRoot|Out-Null;if($LASTEXITCODE -ne 0){throw ('V342_PUT_LEDGER_'+$Command.ToUpperInvariant()+'_FAILED')}}
function _rrt([switch]$Preflight){
$leg=@($LegacyTaskNames|ForEach-Object{([string]$_) -split ','}|Where-Object{$_});foreach($n in @($TaskName)+$leg){if([string]$n -cnotmatch '^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$'){throw 'V342_TASK_NAME_INVALID'}};if($leg -contains $TaskName){throw 'V342_TASK_NAME_INVALID'}
$runner=_jp $RuntimeRoot 'scripts\run_v342_scheduled_publication.ps1';if(!(_tl $runner) -or !(_tl (_jp $RuntimeRoot 'scripts\run_production_sealed_refresh.ps1')) -or !(_tl (_jp $RuntimeRoot 'scripts\v342_cycle.py'))){throw 'V342_INSTALLED_RUNTIME_INVALID'}
$start=[DateTime]::SpecifyKind([datetime]'2026-01-01T00:00:00',[DateTimeKind]::Utc);$trigger=New-ScheduledTaskTrigger -Once -At $start.ToLocalTime() -RepetitionInterval (New-TimeSpan -Hours 1) -RepetitionDuration (New-TimeSpan -Days 3650);$trigger.StartBoundary='2026-01-01T00:00:00+00:00';$trigger.Enabled=$true;$trigger.RandomDelay=$null
if([string]$trigger.CimClass.CimClassName -cne 'MSFT_TaskTimeTrigger' -or [string]$trigger.Repetition.Interval -cne 'PT1H' -or [string]$trigger.StartBoundary -cne '2026-01-01T00:00:00+00:00'){throw 'V342_HOURLY_OS_TRIGGER_INVALID'}
$ps=(Get-Command powershell.exe -EA Stop).Source;$args="-NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$runner`" -RuntimeRoot `"$RuntimeRoot`" -Mode Scheduled";$action=New-ScheduledTaskAction -Execute $ps -Argument $args -WorkingDirectory $RuntimeRoot;$settings=New-ScheduledTaskSettingsSet -StartWhenAvailable -WakeToRun -RunOnlyIfNetworkAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 55);if($Preflight){return}
$existing=Get-ScheduledTask -TaskName $TaskName -EA 0;$backup=if($existing){Export-ScheduledTask -TaskName $TaskName -EA Stop}else{$null};$oldStates=@{};foreach($name in $leg){$t=Get-ScheduledTask -TaskName $name -EA 0;if($t){$oldStates[$name]=[bool]$t.Settings.Enabled}}
$principal=if($existing -and $existing.Principal -and ([string]$existing.Principal.LogonType -in @('Password','S4U','ServiceAccount'))){$existing.Principal}else{New-ScheduledTaskPrincipal -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType $LogonType -RunLevel Limited}
try{
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force|Out-Null;$ins=Get-ScheduledTask -TaskName $TaskName -EA Stop;$ia=@($ins.Actions)|Select-Object -First 1
if($ins.Triggers.Count -ne 1 -or [string]$ins.Triggers[0].Repetition.Interval -cne 'PT1H' -or [DateTimeOffset]::Parse([string]$ins.Triggers[0].StartBoundary,[cultureinfo]::InvariantCulture) -ne [DateTimeOffset]::Parse('2026-01-01T00:00:00+00:00',[cultureinfo]::InvariantCulture) -or [string]$ia.Arguments -cne $args){throw 'V342_SCHEDULED_TASK_READBACK_MISMATCH'}
foreach($name in $leg){if(Get-ScheduledTask -TaskName $name -EA 0){Disable-ScheduledTask -TaskName $name -EA Stop|Out-Null}}
}catch{
try{if($backup){Register-ScheduledTask -TaskName $TaskName -Xml $backup -Force|Out-Null}elseif(Get-ScheduledTask -TaskName $TaskName -EA 0){Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false|Out-Null};foreach($name in $leg){if($oldStates.ContainsKey($name) -and $oldStates[$name]){Enable-ScheduledTask -TaskName $name -EA Stop|Out-Null}}}catch{throw 'V342_REGISTRATION_ROLLBACK_UNVERIFIED'}
throw 'V342_REGISTRATION_FAILED_RECOVERED'
}
}
$tag=[Guid]::NewGuid().ToString('N');$stageRoot=_jp $parent ('V342.stage.'+$tag);$backupRoot=_jp $parent ('V342.previous.'+$tag);$hadRuntime=_tc $RuntimeRoot;$swapped=$false
try{
_cvp $stageRoot $manifest
if($hadRuntime){$oldData=_jp $RuntimeRoot 'data';if(_tc $oldData){$newData=_jp $stageRoot 'data';[void](New-Item -ItemType Directory -Force -Path $newData);& robocopy.exe $oldData $newData /E /COPY:DAT /DCOPY:DAT /R:1 /W:1 /NFL /NDL /NP|Out-Null;if($LASTEXITCODE -gt 7){throw 'V342_MUTABLE_STATE_COPY_FAILED'}};Move-Item -LiteralPath $RuntimeRoot -Destination $backupRoot -EA Stop}
Move-Item -LiteralPath $stageRoot -Destination $RuntimeRoot -EA Stop;$swapped=$true;_ivl 'init';try{& (Get-Py) -B (_jp $RuntimeRoot 'scripts\sweep_cache_tmp.py') --runtime-root $RuntimeRoot|Out-Null}catch{}
try{_rrt -Preflight}catch{[Console]::Error.WriteLine($_.Exception.Message);throw 'V342_REGISTER_PREFLIGHT_FAILED'}
try{_rrt}catch{[Console]::Error.WriteLine($_.Exception.Message);throw 'V342_REGISTER_COMMIT_FAILED'}
_ivl 'enable'
}catch{
if($swapped -and (_tc $RuntimeRoot)){Move-Item -LiteralPath $RuntimeRoot -Destination (_jp $parent ('V342.unconfirmed.'+$tag)) -EA 0}
if($hadRuntime -and (_tc $backupRoot)){if(!(_tp $RuntimeRoot)){Move-Item -LiteralPath $backupRoot -Destination $RuntimeRoot -EA Stop}else{throw 'V342_INSTALL_ROLLBACK_UNPROVEN'}}
throw 'V342_INSTALL_FAILED_WITH_ROLLBACK_ATTEMPT'
}
Write-Output 'V342_INSTALLED_AND_REGISTERED = PASS; runtime_rollback_retained=true; unsigned_utc_day_put_ledger=true; publication_enable_file_written=true'
