<# Moves the daily trigger of the existing InvestorIntelligence-TaifexOptionsEod task (v6.1.2). Changes StartBoundary only; action, principal and settings stay. Run by the operator at install time; -WhatIf shows the change. #>
[CmdletBinding(SupportsShouldProcess = $true)]
param([ValidatePattern('^([01]\d|2[0-3]):[0-5]\d$')][string]$DailyTime = '07:30', [string]$TaskName = 'InvestorIntelligence-TaifexOptionsEod')
Set-StrictMode -Version Latest; $ErrorActionPreference = 'Stop'; try {
$time = [datetime]::ParseExact($DailyTime, 'HH:mm', [Globalization.CultureInfo]::InvariantCulture).TimeOfDay; if ($time -ge [timespan]::Parse('07:45') -and $time -le [timespan]::Parse('08:30')) { throw 'TAIFEX_TIME_IN_BRIEFING_WINDOW' }
$task = Get-ScheduledTask -TaskName $TaskName; $triggers = @($task.Triggers); if ($triggers.Count -ne 1) { throw 'TAIFEX_TRIGGER_COUNT' }
$old = [datetime]$triggers[0].StartBoundary; $new = $old.Date.Add($time); if ($old -eq $new) { 'TAIFEX_TRIGGER_UNCHANGED'; return }
if ($PSCmdlet.ShouldProcess($TaskName, ('StartBoundary ' + $old.ToString('s') + ' -> ' + $new.ToString('s')))) { $triggers[0].StartBoundary = $new.ToString('s'); Set-ScheduledTask -TaskName $TaskName -Trigger $triggers | Out-Null; 'TAIFEX_TRIGGER_MOVED ' + $DailyTime }
} catch { 'TAIFEX_TASK_TIME_FAILED ' + $_.Exception.Message; exit 1 }
