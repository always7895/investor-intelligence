from __future__ import annotations
import importlib.util, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

def load_scanner():
    spec = importlib.util.spec_from_file_location("security_check_under_test", ROOT / "scripts/security_check.py")
    if spec is None or spec.loader is None: raise RuntimeError("Unable to load scripts/security_check.py")
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); return mod

scanner = load_scanner()

class SecurityScannerTests(unittest.TestCase):
    PROFILE_LABEL = "user-specific Windows profile path"
    profile_path = staticmethod(lambda sep, name, tail="AppData": sep.join(["C:", "Users", name, tail]))
    def test_allows_explicit_non_secret_fixture(self):
        self.assertEqual(scanner.scan_text(Path("cloud/test/example.test.ts"), 'const secret = "EXAMPLE_CHANNEL_SECRET_NOT_REAL";\n'), [])
    def test_allows_generic_windows_discovery_glob(self):
        self.assertEqual(scanner.scan_text(Path("scripts/resolver.ps1"), 'Get-ChildItem "C:\\Users\\*\\AppData\\Local\\Programs\\Tool\\tool.exe"\n'), [])
    def test_does_not_join_assignments_across_lines(self):
        self.assertEqual(scanner.scan_text(Path("tests/meta_sample.py"), f'label = "{"Se" + "cret"}"\nordinary_value = "not-a-credential"\n'), [])
    def test_history_scanner_does_not_match_its_own_label_map(self):
        self.assertEqual(scanner.scan_text(Path("scripts/full_history_privacy_scan.py"), (ROOT / "scripts/full_history_privacy_scan.py").read_text(encoding="utf-8")), [])
    def test_rejects_literal_windows_profile(self):
        self.assertTrue(any(self.PROFILE_LABEL in i for i in scanner.scan_text(Path("scripts/unsafe.ps1"), f'Set-Location "{self.profile_path(chr(92), "named-profile", "private")}\\"\n')))
    def test_rejects_escaped_windows_profile_in_string_literals(self):
        for bs in (2, 3, 4):
            with self.subTest(backslashes=bs):
                self.assertEqual(scanner.scan_text(Path("cloud/test/unsafe.ts"), f'export const EXE = "{self.profile_path(chr(92) * bs, "synthetic-account")}";\n'), [f"{Path('cloud/test/unsafe.ts')}:1: possible {self.PROFILE_LABEL}"])
    def test_rejects_forward_slash_windows_profile(self):
        self.assertTrue(any(self.PROFILE_LABEL in i for i in scanner.scan_text(Path("scripts/unsafe.py"), f'EXE = "{self.profile_path("/", "synthetic-account")}/python.exe"\n')))
    def test_profile_path_findings_never_echo_the_account_name(self):
        acc = "synthetic-account-name"; f = scanner.scan_text(Path("cloud/test/unsafe.ts"), self.profile_path("\\" * 2, acc) + "\n")
        self.assertTrue(f); self.assertFalse(any(acc in item for item in f))
    def test_profile_path_exemptions_hold_in_every_form(self):
        for name in ("*", "Public", "Default", "Default User", "All Users", "<user>", "%USERNAME%"):
            for sep in ("\\", "\\" * 2, "/"):
                with self.subTest(name=name, separator=sep): self.assertEqual(scanner.scan_text(Path("scripts/placeholder.ps1"), self.profile_path(sep, name) + "\n"), [])
    def test_profile_path_without_following_separator_is_not_matched(self):
        self.assertEqual(scanner.scan_text(Path("scripts/placeholder.py"), "C:" + "\\" * 2 + "Users" + "\\" * 2 + "synthetic-account\n"), [])
    def test_rejects_realistic_assigned_secret(self):
        self.assertTrue(any("assigned sensitive value" in i for i in scanner.scan_text(Path("config/unsafe.ts"), f'const {"channel" + "Secret"} = "{"live-value-" + "that-must-not-be-committed"}";\n')))
    def test_rejects_uppercase_assigned_secret(self):
        self.assertTrue(any("assigned sensitive value" in i for i in scanner.scan_text(Path("config/unsafe.ts"), f'const {"se" + "cret"} = "{"QWERTYUIOPASDFGH" + "JKLZXCVBNM123456"}";\n')))
    def test_rejects_raw_line_identifier(self):
        self.assertTrue(any("raw LINE user identifier" in i for i in scanner.scan_text(Path("config/unsafe.json"), f'{{"user": "{"U0123456789abcdef" + "0123456789abcdef"}"}}\n')))
    def test_strict_equality_on_token_is_not_assigned_secret(self):
        self.assertEqual(scanner.scan_text(Path("cloud/test/sample.test.ts"), "return { reply: f.replies.find((r) => r.token === token)?.text ?? null };\n"), [])
        self.assertTrue(any("assigned sensitive value" in i for i in scanner.scan_text(Path("config/unsafe.ts"), f'const {"to" + "ken"} = "{"real_live_secret_value" + "_99"}";\n')))

class WorkersDevAccountTests(unittest.TestCase):
    LABEL, DOC = "workers.dev account subdomain", Path("docs/sample.md")
    host = staticmethod(lambda account: ".".join(["my-worker", account, "workers", "dev"]))
    def test_rejects_an_account_host_without_echoing_the_account(self):
        acc = "acct" + "label" + "42"
        for text in (f"https://{self.host(acc)}/v213/readiness\n", f"base `{self.host(acc).upper()}`\n", f"[string]$WorkerUrl = 'https://{self.host(acc)}',\n"):
            f = scanner.scan_text(self.DOC, text); self.assertEqual(f, [f"{self.DOC}:1: possible {self.LABEL}"]); self.assertNotIn(acc, f[0].lower())
    def test_allows_reserved_labels_single_label_hosts_and_placeholders(self):
        for acc in ("synthetic", "example", "test", "invalid", "placeholder", "SYNTHETIC"): self.assertEqual(scanner.scan_text(self.DOC, f"https://{self.host(acc)}\n"), [], acc)
        for text in ("https://" + ".".join(["stable-worker", "workers", "dev"]), "https://investor-intelligence-v21-owner-line.<account>.workers.dev", "'(?i)^[a-z0-9-]+(?:\\.[a-z0-9-]+)*\\.workers\\.dev$'"):
            self.assertEqual(scanner.scan_text(self.DOC, text + "\n"), [], text)
    def test_a_reserved_label_must_be_the_whole_label(self):
        self.assertEqual(len(scanner.scan_text(self.DOC, self.host("synthetic-" + "acct") + "\n")), 1)
    def test_the_rule_is_current_tree_only(self):
        self.assertNotIn(scanner.WORKERS_DEV_ACCOUNT_PATTERN, [p for _, p, _ in scanner.PATTERNS])
        self.assertIn(scanner.WORKERS_DEV_ACCOUNT_PATTERN, [p for _, p, _ in scanner.CURRENT_TREE_PATTERNS])

if __name__ == "__main__": unittest.main()
