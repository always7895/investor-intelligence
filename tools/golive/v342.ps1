# v3.4.2 go-live wrapper (Windows PowerShell 5.1, StrictMode, fail closed).
# One entry for Quiesce | Install | Verify | Rollback | Uninstall | Contain over the package's own
# install-v342-runtime.ps1 / register-v342-refresh-tasks.ps1 / uninstall.ps1 and the delta's
# enable file + UTC-day PUT ledger (scripts/v342_put_ledger.py). It never deploys or rolls back
# the Worker: it only PRINTS those commands (see RUNBOOK.md). Secrets are never printed.
[CmdletBinding()]
param(
  [Parameter(Mandatory=$true)][ValidateSet('Install','Verify','Rollback','Uninstall','Contain','Quiesce')][string]$Mode,
  [string]$InstallRoot = '',
  [string]$TaskName = 'InvestorIntelligenceSealedFreshness',
  # Off-slot hourly collector task (T02): v3.4.9 Install registers it ENABLED (it produces the T04a revenue and T05 price caches the seal reads);
  # -KeepCollectorDisabled registers it disabled (v3.4.5 behaviour). -EnableCollectorTask is kept for old command lines (now the default).
  [string]$CollectorTaskName = 'InvestorIntelligenceOffslotCollect',
  [switch]$EnableCollectorTask,
  [switch]$KeepCollectorDisabled,
  [string]$KvBaseUrl = 'https://api.cloudflare.com/client/v4',
  [string]$BackupDir = '',
  [string]$PackageZip = '',
  [string]$ExpectedSha256 = '',
  [string]$WorkerConfig = '',
  # Non-production KV base only: a wrangler .env (base URL + dummy credential) copied to <runtime>\cloud\.env.
  [string]$KvEnvFile = '',
  # Old writers this wrapper disables at cutover (master ruling 2026-11-24 Q5); Watchdog FIRST so it cannot restart the bridge.
  [string[]]$LegacyTaskNames = @('InvestorIntelligenceFreshnessWatchdog','InvestorIntelligence-v213-FreeRelay'),
  # Old writers the package registrar disables itself (v21 morning/evening).
  [string[]]$PackageLegacyTaskNames = @('InvestorIntelligence-v21-MorningRefresh','InvestorIntelligence-v21-EveningRefresh'),
  # S4U needs an elevated shell (or the batch-logon right); Interactive needs a logged-on user.
  [ValidateSet('S4U','Interactive')][string]$LogonType = 'S4U',
  # Not managed, but they run a script inside the runtime: disabled during the runtime swap, put back to the backed-up state afterwards (R08-P2-5).
  [string[]]$SwapGuardTaskNames = @('InvestorIntelligence-TaifexOptionsEod'),
  [switch]$ExpectContained,
  [switch]$DryRun
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
Set-StrictMode -Version Latest

$PRODUCTION_TASK = 'InvestorIntelligenceSealedFreshness'
$PRODUCTION_KV = 'https://api.cloudflare.com/client/v4'
$NS_ID = '96142af40b5d4213862d5483fe3a66da'   # public constant, same as scripts/sync_sealed_snapshot_kv.py NS
$TRIGGER_START = '2026-01-01T00:00:00+00:00'
$COLLECTOR_TRIGGER_START = '2026-01-01T00:20:00+00:00'
$ALLOWED_RUNTIME_EXTRAS = @('data/', 'cloud/wrangler.v342.production.toml', 'PROGRESS.log', 'Microsoft/Windows/PowerShell/')   # runner-written: data tree, step log, PS module-analysis cache

function Out-Line([string]$Text) { [Console]::Out.WriteLine($Text) }
function Fail([string]$Code) { throw $Code }
function Detail([string]$Text) {
  $t = ($Text -replace '(?i)[A-Z]:\\Users\\[^\\\s"'']+', '<profile>' -replace '\s+', ' ')
  if ($t.Length -gt 200) { $t = $t.Substring(0, 200) }
  $t
}
function Split-Names([string[]]$Names) { @($Names | ForEach-Object { ([string]$_) -split ',' } | ForEach-Object { $_.Trim() } | Where-Object { $_ }) }

function Test-Name([string]$Name) { $Name -cmatch '^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$' }
# T02-FIX-R3 item 7: the off-slot collector task name follows the SAME prefix mechanism as the other managed tasks. Only the production
# TaskName keeps the production collector name; any other -TaskName (the L1 harness uses IIHarness-<run>-...) derives it from that name
# unless -CollectorTaskName is passed explicitly, so a non-production run can never register or remove the real collector task.
if (-not $PSBoundParameters.ContainsKey('CollectorTaskName') -and $TaskName -cne 'InvestorIntelligenceSealedFreshness') { $CollectorTaskName = $TaskName + '-collect' }
$LegacyTaskNames = Split-Names $LegacyTaskNames
$PackageLegacyTaskNames = Split-Names $PackageLegacyTaskNames
foreach ($n in (@($TaskName, $CollectorTaskName) + $LegacyTaskNames + $PackageLegacyTaskNames)) { if (-not (Test-Name $n)) { Fail 'V342W_TASK_NAME_INVALID' } }
$Managed = @($TaskName, $CollectorTaskName) + $LegacyTaskNames + $PackageLegacyTaskNames
$CollectorEnabled = ([bool]$EnableCollectorTask) -or (-not [bool]$KeepCollectorDisabled)
# R08-P2-5: a task that runs a script INSIDE the runtime (Taifex EOD fetch, daily 09:30Z) is not managed, but it is disabled during the
# runtime swap and put back to its backed-up state afterwards (never re-registered).
$SwapGuardTasks = @(Split-Names $SwapGuardTaskNames)
foreach ($n in $SwapGuardTasks) { if (-not (Test-Name $n)) { Fail 'V342W_TASK_NAME_INVALID' }; if ($Managed -contains $n) { Fail 'V342W_TASK_NAME_COLLISION' } }
if ((@($Managed | Select-Object -Unique)).Count -ne $Managed.Count) { Fail 'V342W_TASK_NAME_COLLISION' }

if (-not $InstallRoot) { $InstallRoot = Join-Path $env:LOCALAPPDATA 'InvestorIntelligence' }
$InstallRoot = [IO.Path]::GetFullPath($InstallRoot).TrimEnd('\')
$RuntimeRoot = Join-Path $InstallRoot 'V213Runtime'
# R08-P1-1: a process working directory inside the runtime makes it impossible to rename or delete it. Before anything changes:
# refuse when the inherited location (PowerShell or process) is inside the install root, resolve every relative path argument,
# then move this process (and so every child: installer, robocopy, wrangler) to the wrapper's own folder.
foreach ($loc in @($(try { (Get-Location).ProviderPath } catch { '' }), [Environment]::CurrentDirectory)) {
  if ($loc -and (([IO.Path]::GetFullPath($loc).TrimEnd('\') + '\').StartsWith(($InstallRoot + '\'), [StringComparison]::OrdinalIgnoreCase))) {
    [Console]::Out.WriteLine('V342GOLIVE FAILED mode=' + $Mode + ' code=V342W_CWD_INSIDE_INSTALL_ROOT')
    exit 1
  }
}
foreach ($pn in @('BackupDir', 'PackageZip', 'WorkerConfig', 'KvEnvFile')) {
  $pv = [string](Get-Variable -Name $pn -ValueOnly)
  if ($pv) { Set-Variable -Name $pn -Value ([IO.Path]::GetFullPath($pv)) }
}
Set-Location -LiteralPath $PSScriptRoot
[Environment]::CurrentDirectory = $PSScriptRoot
$StateDir = Join-Path $InstallRoot 'V342State'
$EnableFile = Join-Path $StateDir 'publication-enabled.json'
$RecordFile = Join-Path $StateDir 'install-record.json'
$ManifestCopy = Join-Path $StateDir 'package-manifest.json'
# R1-F5: the full-universe SEC companyfacts cache (multi-GB) lives here, OUTSIDE the runtime root, so install backup, rollback
# copy and Tree-Hashes never touch it. Created by Install, never copied, hashed, removed or restored by this wrapper.
$CacheDir = Join-Path $InstallRoot 'Cache'
$RollbackStatePy = Join-Path $PSScriptRoot 'v342_rollback_state.py'
# T02-FIX-R3 item 3: the downgrade helper needs the stable ranking_write_policy lock/safe-path module. It is taken from the KIT (the
# checkout this wrapper runs from: <kit>/tools/golive/v342.ps1 -> <kit>/scripts), never required from the restored (older) runtime.
$KitScriptsDir = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..\scripts'))

# ---- KV base URL: production default, or https / http loopback; a stray override is refused.
$u = $null
if (-not [Uri]::TryCreate($KvBaseUrl, [UriKind]::Absolute, [ref]$u)) { Fail 'V342W_KV_BASE_URL_INVALID' }
if (-not (($u.Scheme -eq 'https') -or ($u.Scheme -eq 'http' -and @('127.0.0.1','localhost','[::1]') -contains $u.Host))) { Fail 'V342W_KV_BASE_URL_REFUSED' }
$KvBaseUrl = $KvBaseUrl.TrimEnd('/')
$envBase = [Environment]::GetEnvironmentVariable('CLOUDFLARE_API_BASE_URL', 'Process')
if ($KvBaseUrl -ceq $PRODUCTION_KV) {
  if ($envBase) { Fail 'V342W_KV_BASE_URL_ENV_CONFLICT' }
} else {
  if ($envBase) { Fail 'V342W_KV_BASE_URL_ENV_CONFLICT' }
}
$IsProductionKv = ($KvBaseUrl -ceq $PRODUCTION_KV)
$CloudEnvFile = Join-Path (Join-Path $RuntimeRoot 'cloud') '.env'
function Test-KvEnvFile([string]$Path) {
  if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { return $false }
  $line = @(Get-Content -LiteralPath $Path -Encoding UTF8 | Where-Object { $_ -like 'CLOUDFLARE_API_BASE_URL=*' })
  ($line.Count -eq 1) -and ($line[0].Substring('CLOUDFLARE_API_BASE_URL='.Length).TrimEnd('/') -ceq $KvBaseUrl)
}

# ---------------------------------------------------------------- helpers
function Sha-File([string]$Path) {
  if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { Fail 'V342W_INPUT_MISSING' }
  (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
}
function Write-Utf8([string]$Path, [string]$Text) {
  [IO.File]::WriteAllText($Path, $Text, (New-Object Text.UTF8Encoding($false)))
}
function Assert-NoReparse([string]$Path) {
  $at = [IO.Path]::GetFullPath($Path)
  while ($at) {
    if (Test-Path -LiteralPath $at) {
      if (((Get-Item -LiteralPath $at -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) { Fail 'V342W_REPARSE_REFUSED' }
    }
    $at = [IO.Path]::GetDirectoryName($at)
  }
}
function Quote-Arg([string]$A) { '"' + ($A -replace '(\\*)"', '$1$1\"' -replace '(\\+)$', '$1$1') + '"' }
function Invoke-Native([string]$Exe, [string[]]$ArgList) {
  $psi = New-Object Diagnostics.ProcessStartInfo
  $psi.FileName = $Exe
  $psi.Arguments = (($ArgList | ForEach-Object { Quote-Arg $_ }) -join ' ')
  $psi.UseShellExecute = $false
  $psi.RedirectStandardOutput = $true
  $psi.RedirectStandardError = $true
  $psi.CreateNoWindow = $true
  $p = [Diagnostics.Process]::Start($psi)
  $so = $p.StandardOutput.ReadToEndAsync()
  $se = $p.StandardError.ReadToEndAsync()
  $p.WaitForExit()
  [pscustomobject]@{ Code = $p.ExitCode; Out = $so.Result; Err = $se.Result }
}
function Get-Python {
  $py = if ($env:PROJECT_PYTHON) { $env:PROJECT_PYTHON } else { $c = Get-Command python -ErrorAction SilentlyContinue; if ($c) { $c.Source } else { $null } }
  if (-not $py -or -not (Test-Path -LiteralPath $py -PathType Leaf)) { Fail 'V342W_PYTHON_MISSING' }
  $py
}
function Get-PS51 { Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe' }
function Tree-Hashes([string]$Root) {
  $h = @{}
  $rootFull = [IO.Path]::GetFullPath($Root).TrimEnd('\') + '\'
  foreach ($f in (Get-ChildItem -LiteralPath $Root -Recurse -File -Force)) {
    $h[$f.FullName.Substring($rootFull.Length).Replace('\', '/')] = (Get-FileHash -LiteralPath $f.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
  }
  $h
}
function Same-Hashes($A, $B) {
  if ($A.Count -ne $B.Count) { return $false }
  foreach ($k in $A.Keys) { if (-not $B.ContainsKey($k) -or $B[$k] -cne $A[$k]) { return $false } }
  $true
}
function Assert-NoReparseTree([string]$Path) {
  # refuses when the path, an ancestor or ANY descendant is a reparse point (junction/symlink); walks without following links
  if (-not (Test-Path -LiteralPath $Path)) { return }
  Assert-NoReparse $Path
  $stack = New-Object Collections.Generic.Stack[string]
  $stack.Push([IO.Path]::GetFullPath($Path))
  while ($stack.Count -gt 0) {
    $d = $stack.Pop()
    foreach ($e in (New-Object IO.DirectoryInfo $d).GetFileSystemInfos()) {
      if (($e.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) { Fail 'V342W_REPARSE_REFUSED' }
      if (($e.Attributes -band [IO.FileAttributes]::Directory) -ne 0) { $stack.Push($e.FullName) }
    }
  }
}
function Remove-Tree([string]$Path) {
  if (-not (Test-Path -LiteralPath $Path)) { return }
  Assert-NoReparseTree $Path
  $empty = Join-Path ([IO.Path]::GetTempPath()) ('v342w-empty-' + [Guid]::NewGuid().ToString('N'))
  [void](New-Item -ItemType Directory -Path $empty)
  try {
    $r = Invoke-Native 'robocopy.exe' @($empty, $Path, '/MIR', '/XJ', '/NFL', '/NDL', '/NJH', '/NJS', '/NP', '/R:1', '/W:1')
    if ($r.Code -gt 7) { Fail 'V342W_REMOVE_FAILED' }
  } finally { Remove-Item -LiteralPath $empty -Force -ErrorAction SilentlyContinue }
  Remove-Item -LiteralPath $Path -Recurse -Force
}
function Wait-NoRuntimeProcess([int]$Seconds = 60) {
  $t0 = Get-Date
  $c = Get-RuntimeProcessCount
  while ($c -gt 0 -and ((Get-Date) - $t0).TotalSeconds -lt $Seconds) { Start-Sleep -Seconds 2; $c = Get-RuntimeProcessCount }
  $c
}
function Copy-Tree([string]$From, [string]$To) {
  $r = Invoke-Native 'robocopy.exe' @($From, $To, '/E', '/COPY:DAT', '/DCOPY:DAT', '/XJ', '/NFL', '/NDL', '/NJH', '/NJS', '/NP', '/R:1', '/W:1')
  if ($r.Code -gt 7) { Fail 'V342W_COPY_FAILED' }
}
function Assert-RuntimeRenameable {
  # R08-P1-1: the package installer swaps the runtime with Move-Item, which copies and deletes when the rename is refused: a process that holds
  # the runtime folder (working directory, open file) would leave a half-deleted runtime behind. Prove the rename works BEFORE any such step.
  if (-not (Test-Path -LiteralPath $RuntimeRoot)) { return }
  $probe = Join-Path $InstallRoot ('V342.previous.probe.' + [Guid]::NewGuid().ToString('N'))
  try { [IO.Directory]::Move($RuntimeRoot, $probe) } catch { Out-Line 'V342GOLIVE RUNTIME_IN_USE nothing changed; close whatever holds the runtime folder (a shell or tool working directory, an open file) and rerun the same command'; Fail 'V342W_RUNTIME_IN_USE' }
  try { [IO.Directory]::Move($probe, $RuntimeRoot) } catch { Fail 'V342W_RUNTIME_PROBE_RESTORE_FAILED' }
}
function Test-Inside([string]$Child, [string]$Parent) {
  $c = [IO.Path]::GetFullPath($Child).TrimEnd('\') + '\'
  $p = [IO.Path]::GetFullPath($Parent).TrimEnd('\') + '\'
  $c.StartsWith($p, [StringComparison]::OrdinalIgnoreCase)
}
function Get-TaskInfo([string]$Name) {
  $t = Get-ScheduledTask -TaskName $Name -ErrorAction SilentlyContinue
  if (-not $t) { return [pscustomobject]@{ Name = $Name; Exists = $false; Enabled = $false; State = 'Absent'; Xml = $null } }
  [pscustomobject]@{ Name = $Name; Exists = $true; Enabled = ([string]$t.State -ne 'Disabled'); State = [string]$t.State; Xml = [string](Export-ScheduledTask -TaskName $Name) }
}
function Get-RuntimeProcessCount {
  $rt = $RuntimeRoot.TrimEnd('\') + '\'
  $skip = @{}
  $cur = $PID
  $all = @(Get-CimInstance Win32_Process)
  while ($cur -and -not $skip.ContainsKey([int]$cur)) {
    $skip[[int]$cur] = $true
    $row = @($all | Where-Object { $_.ProcessId -eq $cur })
    $cur = if ($row.Count) { $row[0].ParentProcessId } else { 0 }
  }
  $n = 0
  foreach ($p in $all) {
    if ($skip.ContainsKey([int]$p.ProcessId) -or -not $p.CommandLine) { continue }
    if ($p.CommandLine.IndexOf($rt, [StringComparison]::OrdinalIgnoreCase) -ge 0) { $n++ }
  }
  $n
}
function Assert-NoRuntimeProcess { if ((Get-RuntimeProcessCount) -gt 0) { Fail 'V342W_RUNTIME_PROCESS_ACTIVE' } }
function Get-ZipInfo {
  if (-not $PackageZip -or -not $ExpectedSha256) { Fail 'V342W_PACKAGE_ARGS_REQUIRED' }
  if ($ExpectedSha256 -cnotmatch '^[0-9a-f]{64}$') { Fail 'V342W_EXPECTED_SHA_INVALID' }
  $zip = [IO.Path]::GetFullPath($PackageZip)
  Assert-NoReparse $zip
  if ((Sha-File $zip) -cne $ExpectedSha256) { Fail 'V342W_PACKAGE_SHA_MISMATCH' }
  # the manifest sits beside the zip under the same name (build_v342_package.py writes investor-intelligence-<version>.zip and .manifest.json)
  if ((Split-Path -Leaf $zip) -cnotmatch '^investor-intelligence-\d+\.\d+\.\d+\.zip$') { Fail 'V342W_PACKAGE_NAME_INVALID' }
  $manifest = Join-Path (Split-Path -Parent $zip) ((Split-Path -Leaf $zip) -creplace '\.zip$', '.manifest.json')
  if (-not (Test-Path -LiteralPath $manifest -PathType Leaf)) { Fail 'V342W_MANIFEST_MISSING' }
  [pscustomobject]@{ Zip = $zip; Manifest = $manifest; ManifestSha = (Sha-File $manifest) }
}
function Test-ZipEntries([string]$Zip) {
  Add-Type -AssemblyName System.IO.Compression.FileSystem
  $z = [IO.Compression.ZipFile]::OpenRead($Zip)
  try {
    $n = 0
    foreach ($e in $z.Entries) {
      $name = $e.FullName
      if ($name.StartsWith('/') -or $name.Contains('\') -or $name.Contains(':') -or $name -match '(^|/)\.\.(/|$)' -or $name -match '[\x00-\x1f]') { Fail 'V342W_ZIP_ENTRY_UNSAFE' }
      $n++
    }
    if ($n -lt 3450 -or $n -gt 3850) { Fail 'V342W_ZIP_ENTRY_COUNT' }
  } finally { $z.Dispose() }
}
function Expand-Zip([string]$Zip, [string]$Dest) {
  Add-Type -AssemblyName System.IO.Compression.FileSystem
  [void](New-Item -ItemType Directory -Path $Dest)
  $destFull = [IO.Path]::GetFullPath($Dest).TrimEnd('\') + '\'
  $z = [IO.Compression.ZipFile]::OpenRead($Zip)
  try {
    foreach ($e in $z.Entries) {
      $target = [IO.Path]::GetFullPath((Join-Path $Dest $e.FullName.Replace('/', '\')))
      if (-not $target.StartsWith($destFull, [StringComparison]::OrdinalIgnoreCase)) { Fail 'V342W_ZIP_ENTRY_UNSAFE' }
      if ($e.FullName.EndsWith('/')) { [void](New-Item -ItemType Directory -Force -Path $target); continue }
      $dir = Split-Path -Parent $target
      if (-not (Test-Path -LiteralPath $dir)) { [void](New-Item -ItemType Directory -Force -Path $dir) }
      # R4: Windows can answer one write with ERROR_NO_SYSTEM_RESOURCES (1450, seen in the L1 run on a reinstall) under load. Retry only
      # that IOException, a few times, removing the partial file this call created (overwrite stays $false, no check is relaxed).
      for ($try = 1; ; $try++) {
        try { [IO.Compression.ZipFileExtensions]::ExtractToFile($e, $target, $false); break }
        catch [IO.IOException] {
          if ($try -ge 4 -or $_.Exception.Message -notmatch 'Insufficient system resources') { throw }
          Remove-Item -LiteralPath $target -Force -ErrorAction SilentlyContinue
          Start-Sleep -Seconds (2 * $try)
        }
      }
    }
  } finally { $z.Dispose() }
}
function Invoke-RollbackStateDowngrade([string[]]$ScriptsDirs) {
  # R1-F1/F2: put the durable state back into a shape v3.4.4 (f6463c5) can read: ledger cap 240 / used = min(used, 240) under the
  # ledger lock (backup of the cap-600 file kept), same-day cadence reserved_tries spent*66 -> spent*60. Never prints a path.
  if (-not (Test-Path -LiteralPath $RollbackStatePy -PathType Leaf)) { Fail 'V342W_ROLLBACK_STATE_HELPER_MISSING' }
  # kit first; the restored runtime or the set-aside v3.4.5 copy are only fallbacks. Never silently skipped: no module anywhere = fail.
  $ScriptsDir = ''
  foreach ($d in $ScriptsDirs) { if ($d -and (Test-Path -LiteralPath (Join-Path $d 'ranking_write_policy.py') -PathType Leaf)) { $ScriptsDir = $d; break } }
  if (-not $ScriptsDir) { Fail 'V342W_ROLLBACK_STATE_MODULE_MISSING' }
  $helperArgs = @('-B', $RollbackStatePy, 'rollback-state', '--runtime-root', $RuntimeRoot, '--scripts-dir', $ScriptsDir)
  $targetScripts = Join-Path $RuntimeRoot 'scripts'
  if (Test-Path -LiteralPath (Join-Path $targetScripts 'v342_cadence.py') -PathType Leaf) { $helperArgs += @('--target-scripts-dir', $targetScripts) }
  $r = Invoke-Native (Get-Python) $helperArgs
  if ($r.Code -ne 0) { Fail 'V342W_ROLLBACK_LEDGER_DOWNGRADE_FAILED' }
  $o = $r.Out.Trim() | ConvertFrom-Json
  'ledger_' + [string]$o.ledger + '_cadence_' + [string]$o.cadence
}
function Ledger-Cmd([string]$Command) {
  $r = Invoke-Native (Get-Python) @('-B', (Join-Path $RuntimeRoot 'scripts\v342_put_ledger.py'), $Command, '--runtime-root', $RuntimeRoot)
  [pscustomobject]@{ Code = $r.Code; Out = $r.Out.Trim() }
}

# ---------------------------------------------------------------- Contain
function Test-IsV342Task([string]$Name) {
  $t = Get-ScheduledTask -TaskName $Name -ErrorAction SilentlyContinue
  if (-not $t) { return $false }
  foreach ($a in @($t.Actions)) { if (([string]$a.Arguments) -like '*run_v342_scheduled_publication*') { return $true } }
  $false
}
function Test-IsV345CollectorTask([string]$Name) {
  $t = Get-ScheduledTask -TaskName $Name -ErrorAction SilentlyContinue
  if (-not $t) { return $false }
  foreach ($a in @($t.Actions)) { if (([string]$a.Arguments) -like '*run_v345_offslot_collect*') { return $true } }
  $false
}
function Register-OffslotCollectorTask {
  # Registers the hourly off-slot collector task; enabled unless -KeepCollectorDisabled.
  $runner = Join-Path $RuntimeRoot 'scripts\run_v345_offslot_collect.ps1'
  $py = Join-Path $RuntimeRoot 'scripts\v345_collect.py'
  if (-not (Test-Path -LiteralPath $runner -PathType Leaf) -or -not (Test-Path -LiteralPath $py -PathType Leaf)) { return $false }
  $start = [DateTime]::SpecifyKind([datetime]'2026-01-01T00:20:00', [DateTimeKind]::Utc)
  $trigger = New-ScheduledTaskTrigger -Once -At $start.ToLocalTime() -RepetitionInterval (New-TimeSpan -Hours 1) -RepetitionDuration (New-TimeSpan -Days 3650)
  $trigger.StartBoundary = $COLLECTOR_TRIGGER_START
  $trigger.Enabled = $true
  $trigger.RandomDelay = $null
  $ps = Get-PS51
  $argStr = '-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' + $runner + '" -RuntimeRoot "' + $RuntimeRoot + '"'
  $action = New-ScheduledTaskAction -Execute $ps -Argument $argStr -WorkingDirectory $RuntimeRoot
  $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -WakeToRun -RunOnlyIfNetworkAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 45)
  $principal = New-ScheduledTaskPrincipal -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType $LogonType -RunLevel Limited
  [void](Register-ScheduledTask -TaskName $CollectorTaskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force)
  if (-not $CollectorEnabled) { [void](Disable-ScheduledTask -TaskName $CollectorTaskName) }
  $true
}
function Do-Contain([switch]$Standalone) {
  # Standalone: $TaskName is only disabled when it IS the v3.4.2 task (before cutover the same name is the OLD writer);
  # inside Install-failure / Rollback / Uninstall the task states are restored or removed afterwards, so it is always disabled there.
  if (Test-Path -LiteralPath $EnableFile -PathType Leaf) { Remove-Item -LiteralPath $EnableFile -Force }
  $own = $true
  if ($Standalone) { $own = Test-IsV342Task $TaskName }
  $t = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
  if ($t -and $own) { [void](Disable-ScheduledTask -TaskName $TaskName) }
  if (Test-IsV345CollectorTask $CollectorTaskName) { [void](Disable-ScheduledTask -TaskName $CollectorTaskName) }
  if (Test-Path -LiteralPath $EnableFile) { Fail 'V342W_CONTAIN_ENABLE_FILE_PRESENT' }
  $t = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
  if ($t -and $own -and [string]$t.State -ne 'Disabled') { Fail 'V342W_CONTAIN_TASK_STILL_ENABLED' }
  Out-Line ('V342GOLIVE CONTAIN PASS enable_file=absent task=' + $(if (-not $t) { 'absent' } elseif ($own) { 'disabled' } else { 'left_untouched_not_the_v342_task' }))
}

# ---------------------------------------------------------------- Task snapshots, Quiesce, Backup / Rollback
function Snapshot-Tasks([string]$Dir) {
  $tdir = Join-Path $Dir 'tasks'
  [void](New-Item -ItemType Directory -Force -Path $tdir)
  $names = @(Get-ScheduledTask | Where-Object { $_.TaskName -like 'InvestorIntelligence*' } | ForEach-Object { $_.TaskName }) + $Managed + $SwapGuardTasks
  $rows = @()
  foreach ($n in ($names | Select-Object -Unique)) {
    $i = Get-TaskInfo $n
    if ($i.Exists) { Write-Utf8 (Join-Path $tdir ($n + '.xml')) $i.Xml }
    $rows += [ordered]@{ name = $n; exists = $i.Exists; enabled = $i.Enabled; managed = ($Managed -contains $n) }
  }
  Write-Utf8 (Join-Path $Dir 'tasks.json') (ConvertTo-Json -InputObject @($rows) -Compress)
  $rows.Count
}
function Read-TaskRows([string]$Dir) {
  $parsed = Get-Content -LiteralPath (Join-Path $Dir 'tasks.json') -Raw -Encoding UTF8 | ConvertFrom-Json
  @($parsed | ForEach-Object { $_ })
}
function Restore-Tasks([string]$Dir, $Rows) {
  # managed names are written back (XML first, then the enabled state); other InvestorIntelligence* tasks are only compared
  foreach ($r in $Rows) {
    $n = [string]$r.name
    if ([bool]$r.managed) {
      if ([bool]$r.exists) {
        $xml = Get-Content -LiteralPath (Join-Path $Dir ('tasks\' + $n + '.xml')) -Raw -Encoding UTF8
        [void](Register-ScheduledTask -TaskName $n -Xml $xml -Force)
        if ([bool]$r.enabled) { [void](Enable-ScheduledTask -TaskName $n) } else { [void](Disable-ScheduledTask -TaskName $n) }
      } elseif (Get-ScheduledTask -TaskName $n -ErrorAction SilentlyContinue) {
        Unregister-ScheduledTask -TaskName $n -Confirm:$false
      }
    }
  }
  foreach ($r in $Rows) {
    $n = [string]$r.name
    $i = Get-TaskInfo $n
    if ($i.Exists -ne [bool]$r.exists) { Fail 'V342W_ROLLBACK_TASK_MISMATCH' }
    if ($i.Exists) {
      $xml = Get-Content -LiteralPath (Join-Path $Dir ('tasks\' + $n + '.xml')) -Raw -Encoding UTF8
      if ($i.Xml -cne $xml -or $i.Enabled -ne [bool]$r.enabled) { Fail 'V342W_ROLLBACK_TASK_MISMATCH' }
    }
  }
}
function Test-QuiesceIntegrity([switch]$PreOnly) {
  $q = Join-Path $BackupDir 'quiesce'
  if ($PreOnly) {
    $pc = Join-Path $q 'PRE-COMPLETE.json'
    if (-not (Test-Path -LiteralPath $pc -PathType Leaf) -or -not (Test-Path -LiteralPath (Join-Path $q 'pre\tasks.json') -PathType Leaf)) { Fail 'V342W_QUIESCE_INCOMPLETE' }
    $p = Get-Content -LiteralPath $pc -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($p.schema -cne 'V342_WRAPPER_QUIESCE_PRE_V1' -or (Sha-File (Join-Path $q 'pre\tasks.json')) -cne [string]$p.pre_sha256) { Fail 'V342W_QUIESCE_INCOMPLETE' }
    return
  }
  $done = Join-Path $q 'QUIESCE-COMPLETE.json'
  if (-not (Test-Path -LiteralPath $done -PathType Leaf)) { Fail 'V342W_QUIESCE_INCOMPLETE' }
  $d = Get-Content -LiteralPath $done -Raw -Encoding UTF8 | ConvertFrom-Json
  if ($d.schema -cne 'V342_WRAPPER_QUIESCE_V1' -or (Sha-File (Join-Path $q 'pre\tasks.json')) -cne [string]$d.pre_sha256 -or (Sha-File (Join-Path $q 'post\tasks.json')) -cne [string]$d.post_sha256) { Fail 'V342W_QUIESCE_INCOMPLETE' }
}
function Assert-QuiesceNoDrift {
  $post = Join-Path $BackupDir 'quiesce\post'
  foreach ($r in (Read-TaskRows $post)) {
    $n = [string]$r.name
    $i = Get-TaskInfo $n
    if ($i.Exists -ne [bool]$r.exists) { Fail 'V342W_QUIESCE_DRIFT' }
    if ($i.Exists) {
      $xml = Get-Content -LiteralPath (Join-Path $post ('tasks\' + $n + '.xml')) -Raw -Encoding UTF8
      if ($i.Xml -cne $xml -or $i.Enabled -ne [bool]$r.enabled) { Fail 'V342W_QUIESCE_DRIFT' }
    }
  }
}
function Do-Quiesce {
  if (-not $BackupDir) { Fail 'V342W_BACKUP_DIR_REQUIRED' }
  $script:BackupDir = [IO.Path]::GetFullPath($BackupDir).TrimEnd('\')
  if ((Test-Inside $BackupDir $RuntimeRoot) -or (Test-Inside $BackupDir $InstallRoot) -or (Test-Inside $RuntimeRoot $BackupDir)) { Fail 'V342W_BACKUP_DIR_INSIDE_RUNTIME' }
  $q = Join-Path $BackupDir 'quiesce'
  $count = 0
  if (Test-Path -LiteralPath $BackupDir) {
    # re-run on a completed quiesce: only the process re-check below
    if (Test-Path -LiteralPath (Join-Path $BackupDir 'BACKUP-COMPLETE.json')) { Fail 'V342W_QUIESCE_AFTER_BACKUP' }
    Test-QuiesceIntegrity
  } else {
    $tt = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($tt -and [string]$tt.State -ceq 'Running') { Fail 'V342W_QUIESCE_WRITER_RUNNING' }
    Assert-NoReparse $BackupDir
    [void](New-Item -ItemType Directory -Path $BackupDir)
    [void](New-Item -ItemType Directory -Path $q)
    $count = Snapshot-Tasks (Join-Path $q 'pre')
    Write-Utf8 (Join-Path $q 'PRE-COMPLETE.json') (([ordered]@{ schema = 'V342_WRAPPER_QUIESCE_PRE_V1'; pre_sha256 = (Sha-File (Join-Path $q 'pre\tasks.json')) }) | ConvertTo-Json -Compress)
    foreach ($n in $LegacyTaskNames) {            # Watchdog first (default order), then the other old writers
      $x = Get-ScheduledTask -TaskName $n -ErrorAction SilentlyContinue
      if ($x) {
        [void](Disable-ScheduledTask -TaskName $n)
        if ([string]$x.State -ceq 'Running') { Stop-ScheduledTask -TaskName $n }
      }
    }
    if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) { [void](Disable-ScheduledTask -TaskName $TaskName) }
    [void](Snapshot-Tasks (Join-Path $q 'post'))
    $d = [ordered]@{ schema = 'V342_WRAPPER_QUIESCE_V1'; created_utc = [DateTime]::UtcNow.ToString('yyyy-MM-ddTHH:mm:ssZ');
      pre_sha256 = (Sha-File (Join-Path $q 'pre\tasks.json')); post_sha256 = (Sha-File (Join-Path $q 'post\tasks.json')) }
    Write-Utf8 (Join-Path $q 'QUIESCE-COMPLETE.json') ($d | ConvertTo-Json -Compress)
  }
  $t0 = Get-Date
  $c = Get-RuntimeProcessCount
  while ($c -gt 0 -and ((Get-Date) - $t0).TotalSeconds -lt 60) { Start-Sleep -Seconds 2; $c = Get-RuntimeProcessCount }
  Out-Line ('V342GOLIVE QUIESCE processes_under_old_runtime=' + $c)
  if ($c -gt 0) { Fail 'V342W_QUIESCE_PROCESSES_ACTIVE' }
  Out-Line ('V342GOLIVE QUIESCE PASS tasks=' + $count + ' snapshot_kept=true')
}
function Do-Backup {
  Assert-NoReparse $BackupDir
  if (-not (Test-Path -LiteralPath $BackupDir)) { [void](New-Item -ItemType Directory -Path $BackupDir) }
  $doc = [ordered]@{ schema = 'V342_WRAPPER_BACKUP_V1'; created_utc = [DateTime]::UtcNow.ToString('yyyy-MM-ddTHH:mm:ssZ'); runtime_present = $false; runtime_files = 0 }
  if (Test-Path -LiteralPath $RuntimeRoot -PathType Container) {
    Copy-Tree $RuntimeRoot (Join-Path $BackupDir 'runtime')
    $src = Tree-Hashes $RuntimeRoot
    $dst = Tree-Hashes (Join-Path $BackupDir 'runtime')
    if (-not (Same-Hashes $src $dst)) { Fail 'V342W_BACKUP_RUNTIME_MISMATCH' }
    Write-Utf8 (Join-Path $BackupDir 'runtime-hashes.json') ($src | ConvertTo-Json -Compress)
    $doc.runtime_present = $true
    $doc.runtime_files = $src.Count
  }
  $cnt = Snapshot-Tasks $BackupDir
  # a quiesced cutover records the PRE-quiesce XML and enabled state, so Rollback brings the old writers back as they were
  $qpre = Join-Path $BackupDir 'quiesce\pre'
  if (Test-Path -LiteralPath (Join-Path $qpre 'tasks.json') -PathType Leaf) {
    $pre = Read-TaskRows $qpre
    $cur = Read-TaskRows $BackupDir
    $final = @()
    $seen = @{}
    foreach ($r in $cur) {
      $use = $r
      foreach ($pr in $pre) { if ([string]$pr.name -ceq [string]$r.name) { $use = $pr } }
      $seen[[string]$r.name] = $true
      $final += [ordered]@{ name = [string]$use.name; exists = [bool]$use.exists; enabled = [bool]$use.enabled; managed = [bool]$r.managed }
    }
    foreach ($pr in $pre) { if (-not $seen.ContainsKey([string]$pr.name)) { $final += [ordered]@{ name = [string]$pr.name; exists = [bool]$pr.exists; enabled = [bool]$pr.enabled; managed = [bool]$pr.managed } } }
    foreach ($f in $final) {
      $dstXml = Join-Path $BackupDir ('tasks\' + $f.name + '.xml')
      $srcXml = Join-Path $qpre ('tasks\' + $f.name + '.xml')
      if ($f.exists -and (Test-Path -LiteralPath $srcXml -PathType Leaf)) { Copy-Item -LiteralPath $srcXml -Destination $dstXml -Force }
      elseif ((-not $f.exists) -and (Test-Path -LiteralPath $dstXml)) { Remove-Item -LiteralPath $dstXml -Force }
    }
    Write-Utf8 (Join-Path $BackupDir 'tasks.json') (ConvertTo-Json -InputObject @($final) -Compress)
    $cnt = $final.Count
  }
  if (Test-Path -LiteralPath $StateDir -PathType Container) { Copy-Tree $StateDir (Join-Path $BackupDir 'v342state') }
  $doc.install_children = @(Get-ChildItem -LiteralPath $InstallRoot -Force | Where-Object { $_.Name -notlike 'V342Src.*' } | ForEach-Object { $_.Name })
  $doc.tasks_sha256 = (Sha-File (Join-Path $BackupDir 'tasks.json'))
  Write-Utf8 (Join-Path $BackupDir 'BACKUP-COMPLETE.json') ($doc | ConvertTo-Json -Compress)
  Out-Line ('V342GOLIVE BACKUP PASS runtime_files=' + $doc.runtime_files + ' tasks=' + $cnt)
}
function Do-QuiesceRollback([switch]$PreOnly) {
  # cutover abandoned before Install: restore the pre-quiesce task XML/states and touch nothing else
  # (-PreOnly: Quiesce stopped before QUIESCE-COMPLETE.json was written, only the hashed pre snapshot exists)
  if ($PreOnly) { Test-QuiesceIntegrity -PreOnly } else { Test-QuiesceIntegrity }
  $pre = Join-Path $BackupDir 'quiesce\pre'
  $rows = Read-TaskRows $pre
  Restore-Tasks $pre $rows
  Out-Line ('V342GOLIVE ROLLBACK PASS quiesce_only tasks=' + $rows.Count + ' runtime=untouched ledger=kept')
}
function Do-Rollback {
  $complete = Join-Path $BackupDir 'BACKUP-COMPLETE.json'
  if (-not (Test-Path -LiteralPath $complete -PathType Leaf)) {
    if (Test-Path -LiteralPath (Join-Path $BackupDir 'quiesce\QUIESCE-COMPLETE.json') -PathType Leaf) { Do-QuiesceRollback; return }
    if (Test-Path -LiteralPath (Join-Path $BackupDir 'quiesce\PRE-COMPLETE.json') -PathType Leaf) { Do-QuiesceRollback -PreOnly; return }
    Fail 'V342W_BACKUP_INCOMPLETE'
  }
  $doc = Get-Content -LiteralPath $complete -Raw -Encoding UTF8 | ConvertFrom-Json
  if ($doc.schema -cne 'V342_WRAPPER_BACKUP_V1') { Fail 'V342W_BACKUP_INCOMPLETE' }
  $tasksFile = Join-Path $BackupDir 'tasks.json'
  if ((Sha-File $tasksFile) -cne [string]$doc.tasks_sha256) { Fail 'V342W_BACKUP_TASKS_CORRUPT' }
  $rows = Read-TaskRows $BackupDir
  $want = $null
  if ($doc.runtime_present) {
    $want = @{}
    $o = Get-Content -LiteralPath (Join-Path $BackupDir 'runtime-hashes.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    foreach ($p in $o.PSObject.Properties) { $want[$p.Name] = [string]$p.Value }
    if (-not (Same-Hashes $want (Tree-Hashes (Join-Path $BackupDir 'runtime')))) { Fail 'V342W_BACKUP_RUNTIME_CORRUPT' }
  }
  if (-not (Test-Path -LiteralPath $RollbackStatePy -PathType Leaf)) { Fail 'V342W_ROLLBACK_STATE_HELPER_MISSING' }   # N2: before any change
  # nothing has changed up to here: reparse scan and process check BEFORE Contain (a failure leaves every task and file as it was)
  Assert-NoReparseTree $RuntimeRoot
  foreach ($c in @(Get-ChildItem -LiteralPath $InstallRoot -Force)) { if ($c.Name -cmatch '^(V342\.(unconfirmed|previous|stage)\.|V342Src\.)') { Assert-NoReparseTree $c.FullName } }
  if ((Wait-NoRuntimeProcess 60) -gt 0) { Fail 'V342W_RUNTIME_PROCESS_ACTIVE' }
  # disable EVERY managed task (v3.4.2 task, legacy and package legacy tasks) before the swap: a restored legacy task whose trigger fires
  # during the delete/copy would otherwise start on a half runtime. Remember which ones this step disabled.
  $disabledHere = @()
  foreach ($n in (@($Managed) + $SwapGuardTasks)) {
    $mt = Get-ScheduledTask -TaskName $n -ErrorAction SilentlyContinue
    if ($mt -and [string]$mt.State -ne 'Disabled') { [void](Disable-ScheduledTask -TaskName $n); $disabledHere += $n; if ($SwapGuardTasks -contains $n) { Out-Line ('V342GOLIVE SWAPGUARD disabled ' + $n) } }
  }
  if ((Wait-NoRuntimeProcess 10) -gt 0) {
    foreach ($n in $disabledHere) { [void](Enable-ScheduledTask -TaskName $n) }       # exactly the tasks this step disabled; nothing else changed yet
    Fail 'V342W_RUNTIME_PROCESS_ACTIVE'
  }
  # R08-P1-1: the runtime folder must be RENAMEABLE before anything is deleted. A process that holds it as its working directory or holds a
  # file open makes the rename fail atomically: nothing is deleted, exactly the tasks this run disabled are enabled again, V342W_RUNTIME_IN_USE.
  # The old runtime is kept as V342.previous.rbaside.<guid> until the backup copy is restored and verified (removed by step (i) below).
  # Remaining race: a process that opens a handle between the rename and the delete of the aside copy only makes that last delete fail,
  # after the runtime is already restored (rerun Rollback; the leftover is removed by step (i)).
  $aside = $null
  if (Test-Path -LiteralPath $RuntimeRoot) {
    $aside = Join-Path $InstallRoot ('V342.previous.rbaside.' + [Guid]::NewGuid().ToString('N'))
    try { [IO.Directory]::Move($RuntimeRoot, $aside) }       # one atomic rename, never copy-then-delete
    catch {
      foreach ($n in $disabledHere) { [void](Enable-ScheduledTask -TaskName $n) }
      Out-Line 'V342GOLIVE RUNTIME_IN_USE nothing deleted; close whatever holds the runtime folder (a shell or tool working directory, an open file) and rerun the same command'
      Fail 'V342W_RUNTIME_IN_USE'
    }
    if (Test-Path -LiteralPath $RuntimeRoot) { Fail 'V342W_RUNTIME_IN_USE' }
  }
  Do-Contain
  # runtime (if the swap fails every managed task stays disabled: no writer runs on a half runtime)
  try {
    if ($doc.runtime_present) {
      Copy-Tree (Join-Path $BackupDir 'runtime') $RuntimeRoot
      if (-not (Same-Hashes $want (Tree-Hashes $RuntimeRoot))) { Fail 'V342W_ROLLBACK_RUNTIME_MISMATCH' }
    }
  } catch {
    Out-Line 'V342GOLIVE ROLLBACK_SWAP_FAILED all managed tasks stay disabled; fix the cause and rerun Rollback (RUNBOOK 3 d)'
    throw
  }
  # (i-a) R1-F1/F2: the PUT ledger is NOT restored from the backup (used counts must survive) but it must stay readable by the runtime
  # that just came back: downgrade cap 600 -> 240 (and a same-day cadence-state) under the ledger lock, before any task can run.
  $stateDowngrade = 'skipped'
  try {
    $dgScripts = @($KitScriptsDir)
    if ($doc.runtime_present) { $dgScripts += (Join-Path $RuntimeRoot 'scripts') }
    if ($aside) { $dgScripts += (Join-Path $aside 'scripts') }
    # The helper reads the RESTORED runtime's own files (--target-scripts-dir, see Invoke-RollbackStateDowngrade): a v3.4.5+ target keeps the cap-600 ledger,
    # and the same-day cadence reservation is lowered to the per-slot figure that runtime accepts (v3.5.7: 96, so a v3.5.8 -> v3.5.7 rollback never leaves 102).
    $stateDowngrade = Invoke-RollbackStateDowngrade $dgScripts
  } catch {
    Out-Line 'V342GOLIVE ROLLBACK_SWAP_FAILED ledger downgrade failed; all managed tasks stay disabled; rerun Rollback (RUNBOOK 3 d)'
    throw
  }
  # (i) V342.* children this install left behind (installer staging/previous/unconfirmed copies) that the backup did not record
  $keep = @()
  if ($doc.PSObject.Properties.Name -contains 'install_children') { $keep = @($doc.install_children | ForEach-Object { [string]$_ }) }
  foreach ($c in @(Get-ChildItem -LiteralPath $InstallRoot -Force)) {
    if ($c.Name -cmatch '^(V342\.(unconfirmed|previous|stage)\.|V342Src\.)' -and ($keep -cnotcontains $c.Name)) { Remove-Tree $c.FullName; Out-Line ('V342GOLIVE REMOVED ' + $c.Name) }
  }
  # (ii) the enable file returns to its backed-up state; put-ledger.json and its lock are never touched
  $bkEnable = Join-Path $BackupDir 'v342state\publication-enabled.json'
  if (Test-Path -LiteralPath $bkEnable -PathType Leaf) {
    [void](New-Item -ItemType Directory -Force -Path $StateDir)
    Copy-Item -LiteralPath $bkEnable -Destination $EnableFile -Force
    if ((Sha-File $EnableFile) -cne (Sha-File $bkEnable)) { Fail 'V342W_ROLLBACK_ENABLE_FILE_MISMATCH' }
  } elseif (Test-Path -LiteralPath $EnableFile) {
    Remove-Item -LiteralPath $EnableFile -Force
  }
  # wrapper-owned records return to their backed-up state too (absent before = removed now)
  foreach ($f in @('install-record.json', 'package-manifest.json')) {
    $b = Join-Path $BackupDir ('v342state\' + $f)
    $t = Join-Path $StateDir $f
    if (Test-Path -LiteralPath $b -PathType Leaf) { [void](New-Item -ItemType Directory -Force -Path $StateDir); Copy-Item -LiteralPath $b -Destination $t -Force }
    elseif (Test-Path -LiteralPath $t) { Remove-Item -LiteralPath $t -Force }
  }
  # (iii) tasks last; swap-guard tasks first go back to the backed-up enabled state
  foreach ($n in $SwapGuardTasks) {
    $row = @($rows | Where-Object { [string]$_.name -ceq $n })
    if ($row.Count -eq 1 -and [bool]$row[0].exists -and [bool]$row[0].enabled) {
      $x = Get-ScheduledTask -TaskName $n -ErrorAction SilentlyContinue
      if ($x -and [string]$x.State -ceq 'Disabled') { [void](Enable-ScheduledTask -TaskName $n); Out-Line ('V342GOLIVE SWAPGUARD restored ' + $n) }
    }
  }
  Restore-Tasks $BackupDir $rows
  $stateNote = ''
  if ((-not (Test-Path -LiteralPath (Join-Path $BackupDir 'v342state'))) -and (Test-Path -LiteralPath $StateDir)) { $stateNote = ' v342state=ledger_only_by_design' }
  Out-Line ('V342GOLIVE ROLLBACK PASS runtime=' + $(if ($doc.runtime_present) { 'restored_byte_exact' } else { 'removed' }) + ' enable_file=' + $(if (Test-Path -LiteralPath $EnableFile) { 'restored' } else { 'absent' }) + ' tasks=' + $rows.Count + ' ledger=kept_downgraded_to_v344 state=' + $stateDowngrade + $stateNote)
}

# ---------------------------------------------------------------- Verify
function Do-Verify {
  $script:fails = New-Object Collections.Generic.List[string]
  $script:checks = 0
  function Chk([string]$Name, [bool]$Ok) { $script:checks++; if (-not $Ok) { $script:fails.Add($Name) } }
  if ((-not $ExpectContained) -and (-not $WorkerConfig)) { Fail 'V342W_WORKER_CONFIG_REQUIRED' }
  Chk 'runtime_root' (Test-Path -LiteralPath $RuntimeRoot -PathType Container)
  # manifest comparison
  $manifestPath = $null
  if ($PackageZip) {
    $zi = Get-ZipInfo
    $manifestPath = $zi.Manifest
  } elseif (Test-Path -LiteralPath $ManifestCopy -PathType Leaf) { $manifestPath = $ManifestCopy }
  Chk 'manifest_available' ([bool]$manifestPath)
  if ($IsProductionKv) { Chk 'no_kv_env_file_in_production' (-not (Test-Path -LiteralPath $CloudEnvFile)) } else { Chk 'kv_env_file_matches_base_url' (Test-KvEnvFile $CloudEnvFile) }
  if ($manifestPath -and (Test-Path -LiteralPath $RuntimeRoot -PathType Container)) {
    $m = Get-Content -LiteralPath $manifestPath -Raw -Encoding UTF8 | ConvertFrom-Json
    $known = @{}
    $bad = 0
    foreach ($f in @($m.files)) {
      $known[[string]$f.path] = $true
      $p = Join-Path $RuntimeRoot ([string]$f.path).Replace('/', '\')
      if (-not (Test-Path -LiteralPath $p -PathType Leaf) -or (Get-Item -LiteralPath $p).Length -ne [int64]$f.bytes -or (Sha-File $p) -cne [string]$f.sha256) { $bad++ }
    }
    Chk 'files_equal_manifest' ($bad -eq 0)
    $rootFull = $RuntimeRoot.TrimEnd('\') + '\'
    $extra = 0
    foreach ($f in (Get-ChildItem -LiteralPath $RuntimeRoot -Recurse -File -Force)) {
      $rel = $f.FullName.Substring($rootFull.Length).Replace('\', '/')
      if ($known.ContainsKey($rel)) { continue }
      $ok = $false
      foreach ($a in $ALLOWED_RUNTIME_EXTRAS) { if ($rel.StartsWith($a, [StringComparison]::Ordinal)) { $ok = $true } }
      if ((-not $IsProductionKv) -and $rel -ceq 'cloud/.env') { $ok = $true }
      # wrangler (also via kv_snapshot.py --wrangler-cloud) writes its account cache here; exactly this subtree, nothing else under node_modules
      if ($rel.StartsWith('cloud/node_modules/.cache/wrangler/', [StringComparison]::Ordinal)) { $ok = $true }
      if (-not $ok) { $extra++; if ($extra -le 10) { Out-Line ('V342GOLIVE UNEXPECTED_FILE ' + $rel) } }
    }
    Chk 'no_unexpected_runtime_files' ($extra -eq 0)
  }
  # task
  $t = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
  Chk 'task_registered' ([bool]$t)
  if ($t) {
    $runner = Join-Path $RuntimeRoot 'scripts\run_v342_scheduled_publication.ps1'
    $expArgs = '-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' + $runner + '" -RuntimeRoot "' + $RuntimeRoot + '" -Mode Scheduled'
    $acts = @($t.Actions)
    Chk 'task_one_action' ($acts.Count -eq 1)
    if ($acts.Count -eq 1) {
      Chk 'task_action_exe' ([IO.Path]::GetFileName([string]$acts[0].Execute) -ieq 'powershell.exe')
      Chk 'task_action_args' ([string]$acts[0].Arguments -ceq $expArgs)
      Chk 'task_workdir' ([string]$acts[0].WorkingDirectory -ieq $RuntimeRoot)
    }
    $trs = @($t.Triggers)
    Chk 'task_one_trigger' ($trs.Count -eq 1)
    if ($trs.Count -eq 1) {
      Chk 'task_trigger_class' ([string]$trs[0].CimClass.CimClassName -ceq 'MSFT_TaskTimeTrigger')
      Chk 'task_trigger_hourly' ([string]$trs[0].Repetition.Interval -ceq 'PT1H' -and [DateTimeOffset]::Parse([string]$trs[0].StartBoundary,[Globalization.CultureInfo]::InvariantCulture) -eq [DateTimeOffset]::Parse($TRIGGER_START,[Globalization.CultureInfo]::InvariantCulture))
    }
    $lt = [string]$t.Principal.LogonType
    Chk 'task_principal_type' (($lt -ceq $LogonType) -or ($LogonType -ceq 'S4U' -and @('Password', 'ServiceAccount') -contains $lt))
    Chk 'task_run_level' ([string]$t.Principal.RunLevel -ceq 'Limited')
    Chk 'task_single_instance' ([string]$t.Settings.MultipleInstances -ceq 'IgnoreNew')
    $isEnabled = ([string]$t.State -ne 'Disabled')
    Chk ('task_state_' + $(if ($ExpectContained) { 'disabled' } else { 'enabled' })) ($isEnabled -ne [bool]$ExpectContained)
  }
  # v3.4.5 off-slot collector task (when present in the runtime; disabled by default)
  if (Test-Path -LiteralPath (Join-Path $RuntimeRoot 'scripts\v345_collect.py') -PathType Leaf) {
    $ct = Get-ScheduledTask -TaskName $CollectorTaskName -ErrorAction SilentlyContinue
    Chk 'collector_task_registered' ([bool]$ct)
    if ($ct) {
      $cRunner = Join-Path $RuntimeRoot 'scripts\run_v345_offslot_collect.ps1'
      $cExpArgs = '-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' + $cRunner + '" -RuntimeRoot "' + $RuntimeRoot + '"'
      $cActs = @($ct.Actions)
      Chk 'collector_task_action' ($cActs.Count -eq 1 -and ([string]$cActs[0].Arguments -ceq $cExpArgs))
      $cEnabled = ([string]$ct.State -ne 'Disabled')
      # R1-F13: the intended state is the install record's collector_enabled (written by Install), the switch only overrides it
      $recordEnabled = $false
      if (Test-Path -LiteralPath $RecordFile -PathType Leaf) {
        $recRaw = Get-Content -LiteralPath $RecordFile -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($recRaw.PSObject.Properties.Name -contains 'collector_enabled') { $recordEnabled = [bool]$recRaw.collector_enabled }
      }
      $expectCollectorEnabled = (([bool]$EnableCollectorTask) -or $recordEnabled) -and (-not [bool]$ExpectContained)
      Chk 'collector_task_state' ($cEnabled -eq $expectCollectorEnabled)
    }
  }
  # enable file + ledger (python, read only)
  $st = $null
  if (Test-Path -LiteralPath (Join-Path $RuntimeRoot 'scripts\v342_put_ledger.py') -PathType Leaf) {
    $r = Ledger-Cmd 'status'
    Chk 'ledger_status' ($r.Code -eq 0)
    if ($r.Code -eq 0) {
      $st = $r.Out | ConvertFrom-Json
      Chk ('enable_file_' + $(if ($ExpectContained) { 'absent' } else { 'present' })) ([bool]$st.enabled -ne [bool]$ExpectContained)
      Chk 'ledger_sane' ([int]$st.used -ge 0 -and [int]$st.used -le [int]$st.cap -and [int]$st.cap -eq 600)
    }
  } else { Chk 'ledger_status' $false }
  Chk 'enable_file_matches_state' ((Test-Path -LiteralPath $EnableFile -PathType Leaf) -ne [bool]$ExpectContained)
  # old writers
  foreach ($n in ($LegacyTaskNames + $PackageLegacyTaskNames)) {
    $x = Get-ScheduledTask -TaskName $n -ErrorAction SilentlyContinue
    Chk ('old_writer_disabled:' + $n) ((-not $x) -or ([string]$x.State -ceq 'Disabled'))
  }
  $cfgInstalled = Join-Path $RuntimeRoot 'cloud\wrangler.v342.production.toml'
  Chk 'worker_config_present' (Test-Path -LiteralPath $cfgInstalled -PathType Leaf)
  if ($WorkerConfig -and (Test-Path -LiteralPath $cfgInstalled -PathType Leaf)) {
    Chk 'worker_config_equals_source' ((Test-Path -LiteralPath $WorkerConfig -PathType Leaf) -and ((Sha-File $cfgInstalled) -ceq (Sha-File ([IO.Path]::GetFullPath($WorkerConfig)))))
  }
  # the clock seam must never exist outside a harness: a user/machine V342_CLOCK_UTC would be inherited by the production task
  Chk 'no_clock_override_user_env' (-not [Environment]::GetEnvironmentVariable('V342_CLOCK_UTC', 'User') -and -not [Environment]::GetEnvironmentVariable('V342_CLOCK_UTC', 'Machine'))
  # install record read back against the arguments and the manifest copy
  Chk 'install_record_present' (Test-Path -LiteralPath $RecordFile -PathType Leaf)
  if (Test-Path -LiteralPath $RecordFile -PathType Leaf) {
    $rec = Get-Content -LiteralPath $RecordFile -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($ExpectedSha256) { Chk 'install_record_package_sha' ([string]$rec.package_sha256 -ceq $ExpectedSha256) }
    Chk 'install_record_manifest_sha' ((Test-Path -LiteralPath $ManifestCopy -PathType Leaf) -and ([string]$rec.manifest_sha256 -ceq (Sha-File $ManifestCopy)))
  }
  # operator environment the 01:00Z task needs (values never printed)
  Chk 'sec_contact_present_email_shaped' (Test-SecContactShape (Get-SecContact))
  if ($IsProductionKv) {
    Chk 'no_kv_base_url_override_any_scope' (Test-KvBaseOverrideAbsent @([Environment]::GetEnvironmentVariable('CLOUDFLARE_API_BASE_URL', 'Process'), [Environment]::GetEnvironmentVariable('CLOUDFLARE_API_BASE_URL', 'User'), [Environment]::GetEnvironmentVariable('CLOUDFLARE_API_BASE_URL', 'Machine')))
  }
  Chk 'node_on_machine_user_path' (Test-OnPath 'node.exe')
  Chk 'python_on_machine_user_path' (Test-OnPath 'python.exe')
  # python preflight + worker binding (no writes: python -B)
  if (Test-Path -LiteralPath (Join-Path $RuntimeRoot 'scripts\run_v342_scheduled_publication.ps1') -PathType Leaf) {
    $r = Invoke-Native (Get-PS51) @('-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $RuntimeRoot 'scripts\run_v342_scheduled_publication.ps1'), '-RuntimeRoot', $RuntimeRoot, '-PreflightOnly')
    Chk 'python_preflight' ($r.Code -eq 0 -and $r.Out -match 'V342_INSTALLED_PREFLIGHT_ONLY = PASS')
    $snippet = 'import sys;sys.dont_write_bytecode=True;from pathlib import Path;r=Path(sys.argv[1]);sys.path.insert(0,str(r/"scripts"));import v342_cycle as c;c.verify_worker_binding(c.runtime_root(r))'
    $r2 = Invoke-Native (Get-Python) @('-B', '-c', $snippet, $RuntimeRoot)
    Chk 'worker_binding_config' ($r2.Code -eq 0)
  } else { Chk 'python_preflight' $false }
  $fails = $script:fails; $checks = $script:checks
  Out-Line ('V342GOLIVE VERIFY ' + $(if ($fails.Count -eq 0) { 'PASS' } else { 'FAIL' }) + ' checks=' + $checks + ' mode=' + $(if ($ExpectContained) { 'contained' } else { 'active' }) + ' used=' + $(if ($st) { $st.used } else { 'n/a' }))
  if ($fails.Count -gt 0) { Out-Line ('V342GOLIVE VERIFY_FAILED ' + ($fails -join ',')); Fail 'V342W_VERIFY_FAILED' }
}

# ---------------------------------------------------------------- Install
$BindingSnippet = 'import sys;sys.dont_write_bytecode=True;from pathlib import Path;r=Path(sys.argv[1]);sys.path.insert(0,str(r/"scripts"));import v342_cycle as c;c.verify_worker_binding(r)'
function Get-SecContact([scriptblock]$Reader = { param($Scope) [Environment]::GetEnvironmentVariable('SEC_CONTACT_EMAIL', $Scope) }) {
  # the 01:00Z task inherits only the User and Machine environment, never the operator shell's process environment (reader injectable for tests)
  foreach ($scope in @('User', 'Machine')) {
    $v = & $Reader $scope
    if ($v) { return $v }
  }
  $null
}
function Test-SecContactShape($Value) { [bool]$Value -and ([string]$Value -match '^[^@\s]+@[^@\s]+\.[^@\s]+$') }
function Test-KvBaseOverrideAbsent([string[]]$Values) { @($Values | Where-Object { $_ }).Count -eq 0 }
function Test-OnPath([string]$Exe, [string[]]$PathValues = $null) {
  if ($null -eq $PathValues) { $PathValues = @([Environment]::GetEnvironmentVariable('Path', 'Machine'), [Environment]::GetEnvironmentVariable('Path', 'User')) }
  foreach ($path in $PathValues) {
    if (-not $path) { continue }
    foreach ($d in ($path -split ';')) {
      $dir = [Environment]::ExpandEnvironmentVariables($d.Trim().Trim('"'))
      if ($dir -and (Test-Path -LiteralPath (Join-Path $dir $Exe) -PathType Leaf)) { return $true }
    }
  }
  $false
}
function Print-WorkerCommands {
  # wrangler resolves `main` relative to the config file's directory: always the INSTALLED copy, run from <runtime>\cloud
  $wr = Join-Path $RuntimeRoot 'cloud'
  $cfg = 'wrangler.v342.production.toml'
  Out-Line ('V342GOLIVE PRINT worker_deploy  : cd "' + $wr + '" ; node node_modules\wrangler\bin\wrangler.js deploy -c ' + $cfg)
  Out-Line ('V342GOLIVE PRINT worker_dryrun  : cd "' + $wr + '" ; node node_modules\wrangler\bin\wrangler.js deploy --dry-run --outdir <empty dir> -c ' + $cfg)
  Out-Line ('V342GOLIVE PRINT worker_versions: cd "' + $wr + '" ; node node_modules\wrangler\bin\wrangler.js deployments list -c ' + $cfg)
  Out-Line ('V342GOLIVE PRINT worker_rollback: ONLY AFTER kv_snapshot.py restore + verify PASS (snapshot:current back on the pre-install seal; a v3.4.5 seal breaks the v3.4.4 Worker), never before: cd "' + $wr + '" ; node node_modules\wrangler\bin\wrangler.js rollback <prior version id> -c ' + $cfg)
}
function Do-Install {
  if (-not $BackupDir) { Fail 'V342W_BACKUP_DIR_REQUIRED' }
  if (-not $WorkerConfig) { Fail 'V342W_WORKER_CONFIG_REQUIRED' }
  $script:BackupDir = [IO.Path]::GetFullPath($BackupDir).TrimEnd('\')
  $script:WorkerConfig = [IO.Path]::GetFullPath($WorkerConfig)
  $quiesced = $false
  if (Test-Path -LiteralPath $BackupDir) {
    if ((Test-Path -LiteralPath (Join-Path $BackupDir 'quiesce\QUIESCE-COMPLETE.json') -PathType Leaf) -and -not (Test-Path -LiteralPath (Join-Path $BackupDir 'BACKUP-COMPLETE.json'))) { $quiesced = $true }
    else { Fail 'V342W_BACKUP_DIR_EXISTS' }
  }
  if ((Test-Inside $BackupDir $RuntimeRoot) -or (Test-Inside $BackupDir $InstallRoot) -or (Test-Inside $RuntimeRoot $BackupDir)) { Fail 'V342W_BACKUP_DIR_INSIDE_RUNTIME' }
  Assert-NoReparse $InstallRoot
  if (-not (Test-Path -LiteralPath $WorkerConfig -PathType Leaf)) { Fail 'V342W_WORKER_CONFIG_MISSING' }
  if ($IsProductionKv -and $KvEnvFile) { Fail 'V342W_KV_ENV_FILE_NOT_ALLOWED_IN_PRODUCTION' }
  if ((-not $IsProductionKv) -and ((-not $KvEnvFile) -or -not (Test-KvEnvFile ([IO.Path]::GetFullPath($KvEnvFile))))) { Fail 'V342W_KV_ENV_FILE_MISMATCH' }
  if (Test-Inside $WorkerConfig $RuntimeRoot) { Fail 'V342W_WORKER_CONFIG_INSIDE_RUNTIME' }
  $zi = Get-ZipInfo
  Test-ZipEntries $zi.Zip
  [void](Get-Python)
  if (-not (Test-Path -LiteralPath $RollbackStatePy -PathType Leaf)) { Fail 'V342W_ROLLBACK_STATE_HELPER_MISSING' }   # N2: before Do-Backup
  if ($PSVersionTable.PSVersion.Major -ne 5) { Fail 'V342W_POWERSHELL_51_REQUIRED' }
  $tt = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
  if ($tt -and [string]$tt.State -ceq 'Running') { Fail 'V342W_TASK_RUNNING' }
  foreach ($n in $LegacyTaskNames) { $x = Get-ScheduledTask -TaskName $n -ErrorAction SilentlyContinue; if ($x -and [string]$x.State -ceq 'Running') { Fail 'V342W_OLD_TASK_RUNNING' } }
  Assert-NoRuntimeProcess
  Assert-RuntimeRenameable
  if ($quiesced) { Test-QuiesceIntegrity; Assert-QuiesceNoDrift }
  Out-Line ('V342GOLIVE PLAN install_root=' + $InstallRoot + ' task=' + $TaskName + ' logon=' + $LogonType + ' package_sha256=' + $ExpectedSha256 + ' kv=' + $(if ($IsProductionKv) { 'production' } else { 'override' }))
  Print-WorkerCommands
  if ($DryRun) { Out-Line 'V342GOLIVE INSTALL DRYRUN PASS mutation=false'; return }
  [void](New-Item -ItemType Directory -Force -Path $InstallRoot)
  $tag = [Guid]::NewGuid().ToString('N')
  $src = Join-Path $InstallRoot ('V342Src.' + $tag)
  try {
    # pre-flight on the extracted package BEFORE any backup or state change: the private worker config must
    # pass the package's own verify_worker_binding (namespace id, crons, access mode / push flag preserved, friend DO binding)
    Expand-Zip $zi.Zip $src
    Copy-Item -LiteralPath $WorkerConfig -Destination (Join-Path $src 'cloud\wrangler.v342.production.toml') -Force
    $pre = Invoke-Native (Get-Python) @('-B', '-c', $BindingSnippet, $src)
    if ($pre.Code -ne 0) { Fail 'V342W_WORKER_CONFIG_INVALID' }
    Remove-Item -LiteralPath (Join-Path $src 'cloud\wrangler.v342.production.toml') -Force
    # the sibling manifest must describe exactly this ZIP: every entry size+sha equals the manifest and vice versa (before any backup)
    $mf = Get-Content -LiteralPath $zi.Manifest -Raw -Encoding UTF8 | ConvertFrom-Json
    $th = Tree-Hashes $src
    $badm = 0
    foreach ($f in @($mf.files)) { if (-not $th.ContainsKey([string]$f.path) -or $th[[string]$f.path] -cne [string]$f.sha256) { $badm++ } }
    if ($badm -ne 0 -or $th.Count -ne @($mf.files).Count) { Fail 'V342W_PACKAGE_MANIFEST_MISMATCH' }
    Do-Backup
    try {
      foreach ($n in $LegacyTaskNames) {
        if (Get-ScheduledTask -TaskName $n -ErrorAction SilentlyContinue) { [void](Disable-ScheduledTask -TaskName $n) }
      }
      foreach ($n in $LegacyTaskNames) {
        $x = Get-ScheduledTask -TaskName $n -ErrorAction SilentlyContinue
        if ($x -and [string]$x.State -ne 'Disabled') { Fail 'V342W_OLD_WRITER_NOT_DISABLED' }
      }
      Assert-RuntimeRenameable
      $guardOff = @()
      foreach ($n in $SwapGuardTasks) {
        $x = Get-ScheduledTask -TaskName $n -ErrorAction SilentlyContinue
        if ($x -and [string]$x.State -ne 'Disabled') { [void](Disable-ScheduledTask -TaskName $n); $guardOff += $n; Out-Line ('V342GOLIVE SWAPGUARD disabled ' + $n) }
      }
    $r = Invoke-Native (Get-PS51) @('-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $src 'install-v342-runtime.ps1'),
      '-SourceRoot', $src, '-RuntimeRoot', $RuntimeRoot, '-ManifestPath', $zi.Manifest, '-ArchivePath', $zi.Zip, '-ExpectedSha256', $ExpectedSha256,
      '-TaskName', $TaskName, '-LegacyTaskNames', ($PackageLegacyTaskNames -join ','), '-LogonType', $LogonType)
    if ($r.Code -ne 0) {
      $code = if ($r.Err -match '(V342_[A-Z0-9_]{3,60})') { $Matches[1] } else { 'UNKNOWN' }
      Fail ('V342W_INSTALLER_FAILED:' + $code)
    }
    if (-not (Test-Path -LiteralPath $StateDir)) { Fail 'V342W_STATE_DIR_MISSING' }
    Copy-Item -LiteralPath $WorkerConfig -Destination (Join-Path $RuntimeRoot 'cloud\wrangler.v342.production.toml') -Force
    if (-not $IsProductionKv) {
      if (-not $KvEnvFile) { Fail 'V342W_KV_ENV_FILE_REQUIRED' }
      Copy-Item -LiteralPath $KvEnvFile -Destination $CloudEnvFile -Force
      if (-not (Test-KvEnvFile $CloudEnvFile)) { Fail 'V342W_KV_ENV_FILE_MISMATCH' }
    }
    Copy-Item -LiteralPath $zi.Manifest -Destination $ManifestCopy -Force
    [void](New-Item -ItemType Directory -Force -Path $CacheDir)
    if (Register-OffslotCollectorTask) {
      Out-Line ('V342GOLIVE COLLECTOR_TASK registered=' + $CollectorTaskName + ' enabled=' + $(if ($CollectorEnabled) { 'true' } else { 'false' }))
    }
    Write-Utf8 $RecordFile (([ordered]@{ schema = 'V342_WRAPPER_INSTALL_RECORD_V1'; package_sha256 = $ExpectedSha256; manifest_sha256 = $zi.ManifestSha; task = $TaskName; collector_task = $CollectorTaskName; collector_enabled = [bool]$CollectorEnabled; installed_utc = [DateTime]::UtcNow.ToString('yyyy-MM-ddTHH:mm:ssZ') }) | ConvertTo-Json -Compress)
    Do-Verify
    foreach ($n in $guardOff) { [void](Enable-ScheduledTask -TaskName $n); Out-Line ('V342GOLIVE SWAPGUARD restored ' + $n) }
  } catch {
    $why = $_.Exception.Message
    Out-Line ('V342GOLIVE INSTALL FAILED ' + $(if ($why -match '^V342W?_[A-Z0-9_:]+$') { $why } else { 'V342W_UNEXPECTED' }) + ' -> containing and rolling back')
    try { Do-Contain } catch { Out-Line 'V342GOLIVE CONTAIN_AFTER_FAILURE_FAILED' }
    try { Do-Rollback } catch { Out-Line ('V342GOLIVE ROLLBACK_AFTER_FAILURE_FAILED detail=' + (Detail $_.Exception.Message) + ' run Rollback -BackupDir "' + $BackupDir + '" by hand') ; throw }
    throw $why
    }
  } finally {
    if (Test-Path -LiteralPath $src) { Remove-Tree $src }
  }
  Out-Line ('V342GOLIVE INSTALL PASS package_sha256=' + $ExpectedSha256)
}

# ---------------------------------------------------------------- Uninstall
function Do-Uninstall {
  # removes ONLY what the install put there: the task, the runtime tree, the install record and manifest copy and the V342.* staging
  # children. UserData, V342State (the PUT ledger) and every other child of $InstallRoot stay untouched. The package uninstall.ps1
  # -RemoveLocalData is deliberately NOT used: it deletes every other child of the install root.
  # ownership guard (before any change): only a v3.4.2 install may be uninstalled; to return to v3.3.0 use Rollback, never Rollback then Uninstall
  if (-not (Test-Path -LiteralPath $RecordFile -PathType Leaf) -or -not (Test-Path -LiteralPath $ManifestCopy -PathType Leaf) -or
      -not (Test-Path -LiteralPath (Join-Path $RuntimeRoot 'scripts\v342_cycle.py') -PathType Leaf) -or -not (Test-IsV342Task $TaskName)) { Fail 'V342W_UNINSTALL_NOT_V342' }
  Assert-NoReparse $InstallRoot
  Assert-NoReparseTree $RuntimeRoot
  foreach ($c in @(Get-ChildItem -LiteralPath $InstallRoot -Force)) { if ($c.Name -cmatch '^(V342\.(unconfirmed|previous|stage)\.|V342Src\.)') { Assert-NoReparseTree $c.FullName } }
  Assert-NoRuntimeProcess
  Do-Contain
  $others = @()
  if (Test-Path -LiteralPath $InstallRoot) {
    $others = @(Get-ChildItem -LiteralPath $InstallRoot -Force | Where-Object { $_.Name -cne 'V213Runtime' -and $_.Name -cnotmatch '^(V342\.|V342Src\.)' } | ForEach-Object { $_.Name })
  }
  if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) { Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false }
  if (Test-IsV345CollectorTask $CollectorTaskName) { Unregister-ScheduledTask -TaskName $CollectorTaskName -Confirm:$false }
  if (Test-Path -LiteralPath $RuntimeRoot) { Remove-Tree $RuntimeRoot }
  foreach ($f in @($RecordFile, $ManifestCopy)) { if (Test-Path -LiteralPath $f) { Remove-Item -LiteralPath $f -Force } }
  foreach ($c in @(Get-ChildItem -LiteralPath $InstallRoot -Force -ErrorAction SilentlyContinue)) {
    if ($c.Name -cmatch '^(V342\.(unconfirmed|previous|stage)\.|V342Src\.)') { Remove-Tree $c.FullName; Out-Line ('V342GOLIVE REMOVED ' + $c.Name) }
  }
  $left = @(Get-ChildItem -LiteralPath $InstallRoot -Force -ErrorAction SilentlyContinue | ForEach-Object { $_.Name })
  foreach ($o in $others) { if ($left -cnotcontains $o) { Fail 'V342W_UNINSTALL_LOST_OTHER_DATA' } }
  if (@($left | Where-Object { $_ -cmatch '^(V342\.|V342Src\.)' }).Count -ne 0) { Fail 'V342W_UNINSTALL_LEFTOVERS' }
  if (Test-Path -LiteralPath $RuntimeRoot) { Fail 'V342W_UNINSTALL_RUNTIME_PRESENT' }
  if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) { Fail 'V342W_UNINSTALL_TASK_PRESENT' }
  Out-Line ('V342GOLIVE UNINSTALL PASS left=' + ($left -join ',') + ' (UserData and every other child untouched; V342State keeps the UTC-day PUT ledger by design; old writers stay disabled, run Rollback to restore them)')
}

# ---------------------------------------------------------------- dispatch
try {
  switch ($Mode) {
    'Install'   { Do-Install }
    'Verify'    { Do-Verify }
    'Contain'   { Do-Contain -Standalone }
    'Rollback'  {
      if (-not $BackupDir) { Fail 'V342W_BACKUP_DIR_REQUIRED' }
      $script:BackupDir = [IO.Path]::GetFullPath($BackupDir).TrimEnd('\')
      Do-Rollback
    }
    'Uninstall' { Do-Uninstall }
    'Quiesce'   { Do-Quiesce }
  }
  exit 0
} catch {
  $m = $_.Exception.Message
  Out-Line ('V342GOLIVE FAILED mode=' + $Mode + ' code=' + $(if ($m -match '^V342W?_[A-Z0-9_:]+$') { $m } else { 'V342W_UNEXPECTED detail=' + (Detail $m) }))
  exit 1
}
