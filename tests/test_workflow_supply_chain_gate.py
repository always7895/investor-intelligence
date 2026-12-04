from __future__ import annotations
import importlib.util, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

def load_gate():
    spec = importlib.util.spec_from_file_location("workflow_supply_chain_gate_under_test", ROOT / "scripts/workflow_supply_chain_gate.py")
    if spec is None or spec.loader is None: raise RuntimeError("Unable to load scripts/workflow_supply_chain_gate.py")
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); return mod

gate = load_gate()
workflow_text = lambda run_lines, checkout_sha=None, concurrency_group="supply-chain-${{ github.ref }}": (
    f"name: Supply Chain Test\n\non:\n  workflow_dispatch:\n\npermissions:\n  contents: read\n\n"
    f"concurrency:\n  group: {concurrency_group}\n  cancel-in-progress: true\n\njobs:\n  audit:\n    if: ${{{{ false }}}}\n"
    f"    runs-on: [self-hosted, Windows, X64, investor-intelligence]\n    steps:\n      - name: Checkout\n"
    f"        uses: actions/checkout@{checkout_sha or gate.CHECKOUT_V6_SHA}\n        with:\n          persist-credentials: false\n"
    f"      - name: Exercise install command\n        shell: pwsh\n        run: |\n" + "\n".join(f"          {l}" for l in run_lines.splitlines()) + "\n")
SAFE_PIP = "& $env:PROJECT_PYTHON -m pip install --isolated --disable-pip-version-check --only-binary=:all: --index-url https://pypi.org/simple --require-hashes -r requirements-ci.txt\n& $env:PROJECT_PYTHON -m pip check"

class WorkflowSupplyChainGateTests(unittest.TestCase):
    def audit(self, text: str) -> list[str]:
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp) / ".github" / "workflows"; d.mkdir(parents=True); (d / "audit.yml").write_text(text, encoding="utf-8")
            return gate.audit_workflows(Path(tmp))
    _has = lambda self, needle, text: self.assertTrue(any(needle in item for item in self.audit(text)))
    def test_accepts_isolated_binary_only_hash_locked_official_index_install(self):
        self.assertEqual(self.audit(workflow_text(SAFE_PIP)), [])
    def test_rejects_pip_install_missing_each_required_control(self):
        for frag in ("--isolated ", "--disable-pip-version-check ", "--only-binary=:all: ", "--index-url https://pypi.org/simple ", "--require-hashes ", "-r requirements-ci.txt"):
            with self.subTest(fragment=frag): self._has("pip install is missing", workflow_text(SAFE_PIP.replace(frag, "", 1)))
    def test_rejects_dependency_install_without_pip_check(self):
        self._has("must run pip check", workflow_text(SAFE_PIP.splitlines()[0]))
    def test_accepts_powershell_npm_ci_with_all_required_flags(self):
        self.assertEqual(self.audit(workflow_text("& $env:PROJECT_NPM ci --ignore-scripts --no-audit --no-fund\nif ($LASTEXITCODE -ne 0) { throw 'npm ci failed.' }")), [])
    def test_rejects_unquoted_powershell_call_operator_after_run_key(self):
        self._has("use `run: |`", workflow_text("Write-Host 'safe'").replace("        run: |\n          Write-Host 'safe'", "        run: & $env:PROJECT_PYTHON scripts/security_check.py"))
    def test_rejects_powershell_npm_ci_missing_lifecycle_guard(self):
        self._has("--ignore-scripts", workflow_text("& $env:PROJECT_NPM ci --no-audit --no-fund"))
    def test_rejects_powershell_npm_install(self):
        self._has("npm install is forbidden", workflow_text("& $env:PROJECT_NPM install --no-audit --no-fund"))
    def test_rejects_checkout_sha_other_than_reviewed_v6(self):
        self._has("reviewed v6.0.3 SHA", workflow_text("Write-Host 'no install'", checkout_sha="11bd71901bbe5b1630ceea73d27597364c9af683"))
    def test_rejects_per_commit_concurrency_group(self):
        self._has("stable per branch/PR", workflow_text("Write-Host 'no install'", concurrency_group="supply-chain-${{ github.sha }}"))
    def test_rejects_untrusted_expressions_inside_run_scripts(self):
        for expr in ("${{ github.event.pull_request.title }}", "${{ github.head_ref }}", "${{ inputs.version }}", "${{ github.event.inputs.target }}"):
            with self.subTest(expression=expr): self._has("untrusted expression", workflow_text(f'Write-Host "{expr}"'))
        self._has("untrusted expression", workflow_text("Write-Host 'safe'").replace("        run: |\n          Write-Host 'safe'", '        run: Write-Host "${{ github.head_ref }}"'))
    def test_accepts_env_routed_untrusted_values_and_trusted_contexts(self):
        self.assertEqual(self.audit(workflow_text('Write-Host "$env:TITLE ${{ github.sha }} ${{ env.TARGET }}"').replace("        run: |", "        env:\n          TITLE: ${{ github.event.pull_request.title }}\n        run: |")), [])
    def test_retired_job_cannot_be_reenabled_by_condition_or_step_only_guard(self):
        good = workflow_text("Write-Host 'safe'")
        for rep in ("    if: ${{ true }}", "    if: false", "    if: ${{ false || true }}", "    # if: ${{ false }}"):
            with self.subTest(condition=rep): self._has("unconditional job-level", good.replace("    if: ${{ false }}", rep))
        self._has("unconditional job-level", good.replace("    if: ${{ false }}\n", "").replace("      - name: Checkout", "      - name: Checkout\n        if: ${{ false }}"))
    def test_retired_jobs_forbid_automatic_triggers_and_dynamic_runner_fallback(self):
        good = workflow_text("Write-Host 'safe'")
        for trig in ("push", "pull_request", "schedule", "workflow_run"): self._has("manual-only", good.replace("  workflow_dispatch:", "  workflow_dispatch:\n  " + trig + ":"))
        for runner in ("ubuntu-latest", "${{ inputs.runner }}", "[self-hosted, Windows, X64, other-project]"): self._has("fallback is forbidden", good.replace("[self-hosted, Windows, X64, investor-intelligence]", runner))
    def test_repository_workflows_route_untrusted_values_through_env(self):
        self.assertEqual([f for f in gate.audit_workflows(ROOT) if "untrusted expression" in f], [])

if __name__ == "__main__": unittest.main()
