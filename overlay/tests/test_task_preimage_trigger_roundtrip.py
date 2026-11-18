"""Lossless task-preimage tests using only an in-memory scheduler replacement."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
LIBRARY = ROOT / "scripts/sealed_freshness_task_transaction.ps1"
NS = "http://schemas.microsoft.com/windows/2004/02/mit/task"

# Verbatim pre-fix TimeTrigger parser, apart from its name.
LEGACY = r"""
function Get-LegacyTimeTriggerXml([string]$Xml) {
    try {
        $document = [xml]$Xml
        $nodes = @($document.SelectNodes("/*[local-name()='Task']/*[local-name()='Triggers']/*"))
        if ($nodes.Count -ne 1 -or $nodes[0].LocalName -ne 'TimeTrigger' -or
            @($nodes[0].SelectNodes("./*[local-name()='StartBoundary']")).Count -ne 1 -or
            @($nodes[0].SelectNodes("./*[local-name()='Repetition']")).Count -ne 1) { throw 'TRIGGER_UNSUPPORTED' }
        return $nodes[0].OuterXml
    } catch { throw 'TRIGGER_UNSUPPORTED' }
}
"""
HARNESS = r"""
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$case = Get-Content -LiteralPath $args[0] -Raw -Encoding UTF8 | ConvertFrom-Json
$global:StoredXml = [string]$case.xml
$global:Calls = New-Object System.Collections.Generic.List[string]
$global:Changed = $false
function Get-ScheduledTask {
    [CmdletBinding()] param([string]$TaskName)
    $global:Calls.Add('GET')
    $d = [xml]$global:StoredXml
    $node = $d.SelectSingleNode("/*[local-name()='Task']/*[local-name()='Triggers']/*")
    $rep = $node.SelectSingleNode("./*[local-name()='Repetition']")
    $start = $node.SelectSingleNode("./*[local-name()='StartBoundary']")
    $trigger = [pscustomobject]@{
        StartBoundary = $(if ($start) { $start.InnerText } else { '' })
        Enabled = $false
        Repetition = $(if ($rep) { [pscustomobject]@{
            Interval = $rep.SelectSingleNode("./*[local-name()='Interval']").InnerText
            Duration = $(if ($rep.SelectSingleNode("./*[local-name()='Duration']")) { $rep.SelectSingleNode("./*[local-name()='Duration']").InnerText } else { '' })
        } } else { $null })
    }
    $triggers = @($trigger)
    if ($case.duplicate_live_trigger) { $triggers += $trigger }
    [pscustomobject]@{
        Triggers = $triggers
        Principal = [pscustomobject]@{ LogonType = 'Interactive' }
        Settings = [pscustomobject]@{ StartWhenAvailable = -not ($case.fail_readback -and $global:Changed); ExecutionTimeLimit = 'PT1H' }
    }
}
function Export-ScheduledTask {
    [CmdletBinding()] param([string]$TaskName)
    $global:Calls.Add('EXPORT')
    return $global:StoredXml
}
function Register-ScheduledTask {
    [CmdletBinding()] param([string]$TaskName, $Action, $Trigger, $Settings, $Principal, [string]$Description, [string]$Xml, [switch]$Force)
    if ($PSBoundParameters.ContainsKey('Xml')) {
        $global:Calls.Add('RESTORE')
        $global:StoredXml = $Xml
        $global:Changed = $false
    } else {
        $global:Calls.Add('REGISTER')
        $global:Changed = $true
    }
}
function Unregister-ScheduledTask {
    [CmdletBinding()] param([string]$TaskName, [switch]$Confirm)
    $global:Calls.Add('UNREGISTER')
    throw 'UNEXPECTED_UNREGISTER'
}
function New-ScheduledTaskPrincipal { return 'synthetic-principal' }
function New-ScheduledTaskSettingsSet { return 'synthetic-settings' }
function New-ScheduledTaskTrigger { throw 'EXISTING_TRIGGER_MUST_NOT_BE_REBUILT' }
. $args[1]
$errorText = $null; $preimage = $null; $legacy = $null; $legacyError = $null
try { $legacy = Get-LegacyTimeTriggerXml $case.xml } catch { $legacyError = $_.Exception.Message }
try {
    $preimage = Get-SealedFreshnessTaskPreimage 'SyntheticTask'
    if ($case.mode -eq 'restore') {
        Register-ScheduledTask -TaskName 'SyntheticTask' -Xml $preimage.Xml -Force
    } elseif ($case.mode -eq 'transaction') {
        Invoke-SealedFreshnessTaskTransaction -Definitions @(@{ Name = 'SyntheticTask'; RepetitionMinutes = 60; Description = 'synthetic' }) `
            -BuildAction { param($d) 'synthetic-action' } -CurrentUser 'synthetic'
    }
} catch { $errorText = $_.Exception.Message }
[pscustomobject]@{ error = $errorText; preimage = $preimage; calls = @($global:Calls); stored = $global:StoredXml;
    legacy = $legacy; legacy_error = $legacyError } | ConvertTo-Json -Depth 8 -Compress
"""


def document(trigger: str) -> str:
    return f'<Task xmlns="{NS}"><Triggers>{trigger}</Triggers><Settings><Enabled>false</Enabled></Settings></Task>'


def daily(*, enabled: str = "false", repetition: bool = True) -> str:
    rep = ('<Repetition><Interval>PT75M</Interval><Duration>P3D</Duration>'
           '<StopAtDurationEnd>true</StopAtDurationEnd></Repetition>') if repetition else ""
    return (f'<CalendarTrigger>{rep}<StartBoundary>2026-10-31T01:12:32+08:00</StartBoundary>'
            '<EndBoundary>2027-10-31T01:12:32+08:00</EndBoundary>'
            f'<Enabled>{enabled}</Enabled><ScheduleByDay><DaysInterval>3</DaysInterval></ScheduleByDay>'
            '<RandomDelay>PT5M</RandomDelay></CalendarTrigger>')


def timed() -> str:
    return ('<TimeTrigger><StartBoundary>2026-10-31T01:12:32Z</StartBoundary>'
            '<Enabled>false</Enabled><Repetition><Interval>PT75M</Interval>'
            '<Duration>P10000D</Duration></Repetition></TimeTrigger>')


@unittest.skipUnless(shutil.which("powershell.exe"), "Windows PowerShell not available")
class TaskPreimageTriggerRoundtripTests(unittest.TestCase):
    def run_case(self, xml: str, **options):
        case = dict(xml=xml, mode="restore", fail_readback=False, duplicate_live_trigger=False)
        case.update(options)
        with tempfile.TemporaryDirectory() as tmp:
            harness, data = Path(tmp) / "harness.ps1", Path(tmp) / "case.json"
            harness.write_text(LEGACY + HARNESS, encoding="utf-8")
            data.write_text(json.dumps(case), encoding="utf-8")
            done = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                 "-File", str(harness), str(data), str(LIBRARY)],
                capture_output=True, encoding="utf-8", errors="replace", timeout=60,
            )
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return json.loads(done.stdout.strip().splitlines()[-1])

    def assert_preserved(self, xml: str, result):
        self.assertIsNone(result["error"], result["error"])
        self.assertEqual(result["preimage"]["Xml"].encode("utf-8"), xml.encode("utf-8"))
        self.assertEqual(result["stored"].encode("utf-8"), xml.encode("utf-8"))
        expected = ET.fromstring(xml).find(f"{{{NS}}}Triggers")[0]
        actual = ET.fromstring(result["preimage"]["TriggerXml"])
        self.assertEqual(ET.tostring(actual), ET.tostring(expected))

    def test_daily_repetition_all_fields_roundtrip_without_reconstruction(self):
        for enabled in ("false", "true"):
            with self.subTest(enabled=enabled):
                xml = document(daily(enabled=enabled))
                result = self.run_case(xml)
                self.assert_preserved(xml, result)
                self.assertEqual(result["calls"].count("RESTORE"), 1)
                node = ET.fromstring(result["preimage"]["TriggerXml"])
                for path, expected in (("StartBoundary", "2026-10-31T01:12:32+08:00"),
                                       ("ScheduleByDay/DaysInterval", "3"),
                                       ("Repetition/Interval", "PT75M"),
                                       ("Repetition/Duration", "P3D"), ("Enabled", enabled)):
                    qualified = "/".join(f"{{{NS}}}{part}" for part in path.split("/"))
                    self.assertEqual(node.findtext(qualified), expected)

    def test_daily_without_repetition_roundtrip(self):
        xml = document(daily(repetition=False))
        self.assert_preserved(xml, self.run_case(xml))

    def test_daily_transaction_preserves_existing_trigger(self):
        xml = document(daily())
        result = self.run_case(xml, mode="transaction")
        self.assert_preserved(xml, result)
        self.assertEqual(result["calls"].count("REGISTER"), 1)
        self.assertNotIn("RESTORE", result["calls"])

    def test_daily_failed_readback_restores_exact_preimage(self):
        xml = document(daily())
        result = self.run_case(xml, mode="transaction", fail_readback=True)
        self.assertIn("rollback commands completed", result["error"])
        self.assertEqual(result["stored"], xml)
        self.assertEqual([x for x in result["calls"] if x in ("REGISTER", "RESTORE", "UNREGISTER")],
                         ["REGISTER", "RESTORE"])

    def test_time_trigger_output_matches_legacy_byte_for_byte(self):
        for xml in (document(timed()), document(timed()).replace(f' xmlns="{NS}"', ""),
                    document(timed().replace("PT75M", "PT17M").replace("false", "true"))):
            with self.subTest(xml=xml):
                result = self.run_case(xml)
                self.assertIsNone(result["error"])
                self.assertEqual(result["stored"], xml)
                self.assertEqual(result["preimage"]["TriggerXml"], result["legacy"])
                self.assertIsNone(result["legacy_error"])

    def test_time_trigger_rejection_matches_legacy(self):
        for trigger in (timed().replace("<Repetition>", "<Other>").replace("</Repetition>", "</Other>"),
                        timed().replace("<StartBoundary>", "<Other>").replace("</StartBoundary>", "</Other>")):
            with self.subTest(trigger=trigger):
                result = self.run_case(document(trigger))
                self.assertEqual(result["error"], result["legacy_error"])
                self.assertEqual(result["error"], "TRIGGER_UNSUPPORTED")
                self.assertNotIn("RESTORE", result["calls"])

    def assert_refused(self, trigger: str, **options):
        result = self.run_case(document(trigger), mode="transaction", **options)
        self.assertEqual(result["error"], "TRIGGER_UNSUPPORTED")
        self.assertFalse(set(result["calls"]) & {"REGISTER", "RESTORE", "UNREGISTER"})

    def test_mixed_time_and_daily_triggers_are_refused_without_mutation(self):
        self.assert_refused(timed() + daily())
        self.assert_refused(daily() + timed())

    def test_unknown_trigger_is_refused_without_mutation(self):
        self.assert_refused(timed().replace("TimeTrigger", "BootTrigger"))

    def test_unknown_calendar_schedule_is_refused(self):
        self.assert_refused(daily().replace("ScheduleByDay", "ScheduleByWeek"))

    def test_mixed_calendar_schedule_is_refused(self):
        self.assert_refused(daily().replace("</CalendarTrigger>", "<ScheduleByWeek/></CalendarTrigger>"))

    def test_duplicate_live_trigger_is_refused(self):
        self.assert_refused(daily(), duplicate_live_trigger=True)

    def test_daily_missing_or_duplicate_required_fields_are_refused(self):
        for trigger in (daily().replace("<DaysInterval>3</DaysInterval>", ""),
                        daily().replace("<DaysInterval>3</DaysInterval>", "<DaysInterval>3</DaysInterval><DaysInterval>4</DaysInterval>"),
                        daily().replace("<Enabled>false</Enabled>", "<Enabled>false</Enabled><Enabled>true</Enabled>")):
            with self.subTest(trigger=trigger):
                self.assert_refused(trigger)


if __name__ == "__main__":
    unittest.main()
