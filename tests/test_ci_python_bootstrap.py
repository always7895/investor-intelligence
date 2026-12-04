from __future__ import annotations

import os, re, shutil, subprocess, unittest, zipfile
from pathlib import Path
from tests.runtime_test_directory import RuntimeTemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]; RESOLVER, BOOTSTRAP = ROOT / "scripts/resolve_python.ps1", ROOT / "scripts/bootstrap_portable_python.ps1"

def native_shells(case):
    shells = [shutil.which(n) for n in ("powershell.exe", "pwsh.exe")]
    if not all(shells):
        reason = "Native PS5.1+7 behavioral acceptance requires both shells on PATH; run II_REQUIRE_NATIVE_SHELLS=1 outside H5"
        if os.environ.get("II_REQUIRE_NATIVE_SHELLS") == "1": case.fail(reason)
        case.skipTest(reason)
    return shells

class CiPythonBootstrapPolicyTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows PowerShell runtime contract")
    def test_destinations_fail_closed_before_download_and_preserve_foreign_files(self):
        for sh in native_shells(self):
            with self.subTest(shell=sh), RuntimeTemporaryDirectory(prefix="ii-bootstrap-safety-") as tmp:
                root = Path(tmp); foreign, shared = root / "foreign", root / ".portable-python-downloads"; foreign.mkdir(); shared.mkdir()
                (foreign / "sentinel").write_text("keep", encoding="utf-8"); (shared / "sentinel").write_text("shared", encoding="utf-8")
                script = root / "check.ps1"
                script.write_text(r'''param([string]$Bootstrap, [string]$Root, [string]$Checkout)
$ErrorActionPreference='Stop'; $global:downloads=0
function Invoke-WebRequest { $global:downloads++; throw 'OFFLINE_TEST' }
function Expect-Refusal([string]$Path) {
    $b=$global:downloads; try { & $Bootstrap -DestinationPath $Path; throw 'UNEXPECTED_SUCCESS' } catch { if ($_.Exception.Message -eq 'UNEXPECTED_SUCCESS') { throw } }
    if ($global:downloads -ne $b) { throw 'NETWORK_BEFORE_PREFLIGHT' }
}
foreach($p in @((Join-Path $Root 'foreign'),$Checkout,(Split-Path -Parent $Checkout),$env:USERPROFILE,$env:SystemRoot,([IO.Path]::GetPathRoot($Root)))){ Expect-Refusal $p }
$env:GITHUB_ENV=$Root
try { & $Bootstrap -DestinationPath (Join-Path $Root 'bad-export') -ExportGitHubEnvironment; throw 'UNEXPECTED_SUCCESS' } catch { if($_.Exception.Message -ne 'PORTABLE_ENV_EXPORT_TARGET_INVALID'){throw} }
if($global:downloads -ne 0 -or (Test-Path (Join-Path $Root 'bad-export'))){throw 'BAD_EXPORT_MUTATED_RUNTIME'}; Remove-Item Env:GITHUB_ENV
$target=Join-Path $Root 'new-runtime'
try { & $Bootstrap -DestinationPath $target; throw 'UNEXPECTED_SUCCESS' } catch { if ($_.Exception.Message -ne 'OFFLINE_TEST') { throw } }
if ($global:downloads -ne 1 -or (Test-Path $target) -or @(Get-ChildItem $Root -Directory -Filter '.portable-python-downloads-*').Count -ne 0) { throw 'FAILED_DOWNLOAD_LEAK' }
$link=Join-Path $Root 'junction'; New-Item -ItemType Junction -Path $link -Target (Join-Path $Root 'foreign') | Out-Null
try { Expect-Refusal (Join-Path $link 'runtime') } finally { [IO.Directory]::Delete($link) }
if ((Get-Content (Join-Path $Root 'foreign/sentinel')) -ne 'keep' -or (Get-Content (Join-Path $Root '.portable-python-downloads/sentinel')) -ne 'shared') { throw 'SENTINEL_CHANGED' }
Write-Output 'SAFE_DESTINATION_PASS' ''', encoding="utf-8")
                res = subprocess.run([sh, "-NoProfile", "-NonInteractive", "-File", str(script), str(BOOTSTRAP), str(root), str(ROOT)], capture_output=True, text=True, errors="backslashreplace", timeout=45)
                self.assertEqual(res.returncode, 0, res.stdout + res.stderr); self.assertIn("SAFE_DESTINATION_PASS", res.stdout)

    @unittest.skipUnless(os.name == "nt", "Windows PowerShell runtime contract")
    def test_unique_ci_caller_paths_allow_repeat_success_without_deleting_prior_runtime(self):
        shells = native_shells(self)
        with RuntimeTemporaryDirectory(prefix="ii-bootstrap-repeat-") as tmp:
            root = Path(tmp); cs, exe = root / "compile.ps1", root / "fake-python.exe"
            cs.write_text("param($Output)\nAdd-Type -TypeDefinition 'public class FakePython { public static int Main(string[] a) { return 0; } }' -OutputAssembly $Output -OutputType ConsoleApplication", encoding="utf-8")
            built = subprocess.run([shells[0], "-NoProfile", "-NonInteractive", "-File", str(cs), str(exe)], capture_output=True, text=True, errors="backslashreplace", timeout=45)
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            with zipfile.ZipFile(root / "python.zip", "w") as z: z.write(exe, "python.exe"); z.writestr("python312._pth", ".\n#import site\n")
            with zipfile.ZipFile(root / "pip.zip", "w") as z: z.writestr("pip/__init__.py", "__version__='mock'\n")
            script = root / "repeat.ps1"
            script.write_text(r'''param([string]$Bootstrap,[string]$Root,[string]$Checkout)
$ErrorActionPreference='Stop'; Import-Module Microsoft.PowerShell.Utility -ErrorAction Stop; $env:RUNNER_TEMP=$Root; $env:GITHUB_ENV=Join-Path $Root 'exports.txt'
function Invoke-WebRequest { param($Uri,$OutFile,$MaximumRedirection,$Headers) Copy-Item -LiteralPath (Join-Path $Root $(if($Uri -like '*embed*'){'python.zip'}else{'pip.zip'})) -Destination $OutFile }
function Get-FileHash { param($LiteralPath,$Algorithm) if ($LiteralPath -like '*embed*') { return @{Hash='4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3'} }; return @{Hash='382ff9f685ee3bc25864f820aa50505825f10f5458ffff07e30a6d96e5715cab'} }
foreach($caller in @('scripts/resolve_python.ps1','scripts/ci_v213_r75_validate.ps1')) {
    $tokens=$null; $errors=$null; $ast=[Management.Automation.Language.Parser]::ParseFile((Join-Path $Checkout $caller),[ref]$tokens,[ref]$errors)
    $name=if($caller -like '*resolve_python*'){'destination'}else{'portableRoot'}
    $asg=$ast.Find({param($n) $n -is [Management.Automation.Language.AssignmentStatementAst] -and $n.Left -is [Management.Automation.Language.VariableExpressionAst] -and $n.Left.VariablePath.UserPath -eq $name},$true)
    if(-not $asg){throw 'CALLER_DESTINATION_ASSIGNMENT_MISSING'}; $runtimeRoot=$Root; $runtimeName='repeat'; $prior=$null
    foreach($run in 1..2) {
        Invoke-Expression $asg.Extent.Text; $chosen=Get-Variable -Name $name -ValueOnly; if ($chosen -eq $prior) { throw 'CALLER_REUSED_DESTINATION' }
        $ans=@(& $Bootstrap -DestinationPath $chosen -ExportGitHubEnvironment) | Select-Object -Last 1
        if (-not (Test-Path -LiteralPath $ans -PathType Leaf)) { throw 'RUNTIME_NOT_COMMITTED' }
        if ($prior -and -not (Test-Path -LiteralPath (Join-Path $prior 'sentinel'))) { throw 'PRIOR_RUNTIME_DELETED' }
        Set-Content -LiteralPath (Join-Path $chosen 'sentinel') -Value 'keep'; $prior=$chosen
    }
}
function Out-File { throw 'MOCK_EXPORT_WRITE_FAILURE' }; $orphan=Join-Path $Root ('export-failure-'+[guid]::NewGuid().ToString('N'))
try { & $Bootstrap -DestinationPath $orphan -ExportGitHubEnvironment; throw 'UNEXPECTED_SUCCESS' } catch { if($_.Exception.Message -ne 'PORTABLE_ENV_EXPORT_FAILED_RUNTIME_PRESERVED'){throw} }
if(-not (Test-Path (Join-Path $orphan 'python.exe'))){throw 'VERIFIED_RUNTIME_REMOVED_AFTER_EXPORT_FAILURE'}; Write-Output 'REPEAT_CALLER_SUCCESS_HASH_AND_IDENTITY_MOCKED' ''', encoding="utf-8")
            for sh in shells:
                res = subprocess.run([sh, "-NoProfile", "-NonInteractive", "-File", str(script), str(BOOTSTRAP), str(root), str(ROOT)], capture_output=True, text=True, errors="backslashreplace", timeout=45)
                self.assertEqual(res.returncode, 0, res.stdout + res.stderr); self.assertIn("REPEAT_CALLER_SUCCESS_HASH_AND_IDENTITY_MOCKED", res.stdout)

    def test_resolver_and_bootstrap_contracts(self):
        rt, bt = RESOLVER.read_text(encoding="utf-8"), BOOTSTRAP.read_text(encoding="utf-8")
        for tok in ('$env:GITHUB_ACTIONS -eq "true"', 'bootstrap_portable_python.ps1', '-ExportGitHubEnvironment', 'portable-python-3.12.10-', 'PROJECT_PYTHON configured from reviewed portable CPython 3.12.10', 'PYTHON_FOR_RUNNER', 'C:\\Users\\*\\AppData\\Local\\Programs\\Python', '-m venv --copies', '[switch]$InstallLockedDependencies'):
            self.assertIn(tok, rt)
        self.assertNotRegex(rt, r"Remove-Item[^\n]*-Recurse")
        self.assertEqual(len(re.findall(r"-m pip install --isolated --disable-pip-version-check `\s+--only-binary=:all: --index-url https://pypi\.org/simple `\s+--require-hashes -r \$requirements", rt)), 2)
        for tok in ("$PythonVersion = '3.12.10'", "$PipVersion = '26.1.2'", 'Get-FileHash -LiteralPath $OutputPath -Algorithm SHA256', 'SHA-256 verification failed'): self.assertIn(tok, bt)
        for pat in (r"\$PythonArchiveSha256 = '[0-9a-f]{64}'", r"\$PipWheelSha256 = '[0-9a-f]{64}'"): self.assertRegex(bt, pat)
        urls = re.findall(r"https://[^\"']+", bt); self.assertTrue(urls and all(u.startswith(('https://www.python.org/', 'https://files.pythonhosted.org/')) for u in urls))

if __name__ == "__main__": unittest.main()
