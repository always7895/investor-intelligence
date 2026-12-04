# Register trusted hourly Task Scheduler identity (UTC 01/09/17 SEC PUT admission).
[CmdletBinding()]
param(
  [string]$RuntimeRoot='', [string]$TaskName='InvestorIntelligenceSealedFreshness',
  [string[]]$LegacyTaskNames=@('InvestorIntelligence-v21-MorningRefresh','InvestorIntelligence-v21-EveningRefresh'),
  [ValidateSet('S4U','Interactive')][string]$LogonType='S4U', [switch]$ValidateOnly)
$ErrorActionPreference='Stop'; Set-StrictMode -Version Latest
if([string]::IsNullOrWhiteSpace($RuntimeRoot)){ $RuntimeRoot=Join-Path $env:LOCALAPPDATA 'InvestorIntelligence\V213Runtime' }
$RuntimeRoot=[IO.Path]::GetFullPath($RuntimeRoot)
$LegacyTaskNames=@($LegacyTaskNames | ForEach-Object { ([string]$_) -split ',' } | Where-Object { $_ })
foreach($n in @($TaskName)+$LegacyTaskNames){ if([string]$n -cnotmatch '^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$'){ throw 'V342_TASK_NAME_INVALID' } }
if($LegacyTaskNames -contains $TaskName){ throw 'V342_TASK_NAME_INVALID' }
$runner=Join-Path $RuntimeRoot 'scripts\run_v342_scheduled_publication.ps1'
if (!(Test-Path -LiteralPath $runner -PathType Leaf) -or !(Test-Path -LiteralPath (Join-Path $RuntimeRoot 'scripts\run_production_sealed_refresh.ps1') -PathType Leaf) -or !(Test-Path -LiteralPath (Join-Path $RuntimeRoot 'scripts\v342_cycle.py') -PathType Leaf)) { throw 'V342_INSTALLED_RUNTIME_INVALID' }
$start=[DateTime]::SpecifyKind([datetime]'2026-01-01T00:00:00',[DateTimeKind]::Utc)
$trigger=New-ScheduledTaskTrigger -Once -At $start.ToLocalTime() -RepetitionInterval (New-TimeSpan -Hours 1) -RepetitionDuration (New-TimeSpan -Days 3650)
$trigger.StartBoundary='2026-01-01T00:00:00+00:00'; $trigger.Enabled=$true; $trigger.RandomDelay=$null
if ([string]$trigger.CimClass.CimClassName -cne 'MSFT_TaskTimeTrigger' -or [string]$trigger.Repetition.Interval -cne 'PT1H' -or [string]$trigger.StartBoundary -cne '2026-01-01T00:00:00+00:00') { throw 'V342_HOURLY_OS_TRIGGER_INVALID' }
$ps=(Get-Command powershell.exe -ErrorAction Stop).Source; $args="-NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$runner`" -RuntimeRoot `"$RuntimeRoot`" -Mode Scheduled"
$action=New-ScheduledTaskAction -Execute $ps -Argument $args -WorkingDirectory $RuntimeRoot
$settings=New-ScheduledTaskSettingsSet -StartWhenAvailable -WakeToRun -RunOnlyIfNetworkAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 55)
if($ValidateOnly){ Write-Output 'V342_SCHEDULED_TASK_DEFINITION = PASS; trusted_time_trigger=PT1H; publication_hours_UTC=01,09,17; model_disabled=true; mutation=false'; exit 0 }
$existing=Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
$backup=if($existing){Export-ScheduledTask -TaskName $TaskName -ErrorAction Stop}else{$null}
$oldStates=@{}; foreach($name in $LegacyTaskNames){ $t=Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue; if($t){$oldStates[$name]=[bool]$t.Settings.Enabled} }
$principal=if($existing -and $existing.Principal -and ([string]$existing.Principal.LogonType -in @('Password','S4U','ServiceAccount'))){ $existing.Principal }else{ New-ScheduledTaskPrincipal -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType $LogonType -RunLevel Limited }
try {
  Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null
  $installed=Get-ScheduledTask -TaskName $TaskName -ErrorAction Stop; $insAction=@($installed.Actions)|Select-Object -First 1
  if($installed.Triggers.Count -ne 1 -or [string]$installed.Triggers[0].Repetition.Interval -cne 'PT1H' -or [DateTimeOffset]::Parse([string]$installed.Triggers[0].StartBoundary,[Globalization.CultureInfo]::InvariantCulture) -ne [DateTimeOffset]::Parse('2026-01-01T00:00:00+00:00',[Globalization.CultureInfo]::InvariantCulture) -or [string]$insAction.Arguments -cne $args) { throw 'V342_SCHEDULED_TASK_READBACK_MISMATCH' }
  foreach($name in $LegacyTaskNames){ if(Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue){ Disable-ScheduledTask -TaskName $name -ErrorAction Stop | Out-Null } }
} catch {
  try {
    if($backup){Register-ScheduledTask -TaskName $TaskName -Xml $backup -Force | Out-Null} elseif(Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue){ Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false | Out-Null }
    foreach($name in $LegacyTaskNames){ if($oldStates.ContainsKey($name) -and $oldStates[$name]){ Enable-ScheduledTask -TaskName $name -ErrorAction Stop|Out-Null } }
  } catch {throw 'V342_REGISTRATION_ROLLBACK_UNVERIFIED'}
  throw 'V342_REGISTRATION_FAILED_RECOVERED'
}
Write-Output 'V342_INSTALLED_SCHEDULED_TASK = PASS; trusted_hourly_os_gate=true; v213_old_tasks_disabled=true; model_disabled=true'
