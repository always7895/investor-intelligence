from __future__ import annotations
import copy, importlib.util, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
def load_gate():
    spec = importlib.util.spec_from_file_location("documentation_boundary_gate", ROOT / "scripts" / "documentation_boundary_gate.py")
    if spec is None or spec.loader is None: raise RuntimeError("Unable to load documentation boundary gate")
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); return mod

class DocumentationBoundaryGateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.gate = load_gate(); self.documents, self.runtime, self.workflows = self.gate.load_documents(ROOT), self.gate.load_runtime(ROOT), self.gate.load_workflows(ROOT)
    def _audit(self, docs=None, rt=None, wf=None, extra=None): return self.gate.audit_loaded(docs or self.documents, rt or self.runtime, wf or self.workflows, extra or set())
    def test_current_repository_passes_documentation_boundary(self) -> None: self.assertEqual(self.gate.audit_repository(ROOT), [])
    def test_stale_private_sync_route_is_rejected(self) -> None:
        self.assertTrue(any("/internal/private-sync" in x for x in self._audit(docs={**self.documents, "SECURITY.md": self.documents["SECURITY.md"] + "\n/internal/private-sync\n"})))
    def test_missing_line_normative_marker_is_rejected(self) -> None:
        self.assertTrue(any("missing normative marker" in x for x in self._audit(docs={**self.documents, "SECURITY.md": self.documents["SECURITY.md"].replace("LINE_IBKR_BRIDGE=FORBIDDEN", "LINE_IBKR_BRIDGE=REMOVED_FOR_TEST")})))
    def test_missing_zero_cost_marker_is_rejected(self) -> None:
        self.assertTrue(any("SECURITY.md" in x and "CLOUD_INFERENCE=DISABLED" in x for x in self._audit(docs={**self.documents, "SECURITY.md": self.documents["SECURITY.md"].replace("CLOUD_INFERENCE=DISABLED", "CLOUD_INFERENCE=OPTIONAL_FOR_TEST")})))
    def test_missing_public_options_marker_is_rejected(self) -> None:
        self.assertTrue(any("SECURITY.md" in x and "LINE_POSITION_ELIGIBILITY=FORBIDDEN" in x for x in self._audit(docs={**self.documents, "SECURITY.md": self.documents["SECURITY.md"].replace("LINE_POSITION_ELIGIBILITY=FORBIDDEN", "LINE_POSITION_ELIGIBILITY=ENABLED_FOR_TEST")})))
    def test_runtime_policy_cannot_reenable_line_portfolio_tools(self) -> None:
        rt = copy.deepcopy(self.runtime); rt["line"]["portfolio_tools"] = True; self.assertTrue(any("line.portfolio_tools" in x for x in self._audit(rt=rt)))
    def test_runtime_policy_cannot_reenable_cloud_inference(self) -> None:
        rt = copy.deepcopy(self.runtime); rt["models"]["cloud"]["enabled"] = True; self.assertTrue(any("models.cloud.enabled" in x for x in self._audit(rt=rt)))
    def test_runtime_policy_cannot_enable_broker_lineage_in_public_options(self) -> None:
        rt = copy.deepcopy(self.runtime); rt["data"]["line_option_snapshot_rejects_broker_lineage"] = False
        self.assertTrue(any("data.line_option_snapshot_rejects_broker_lineage" in x for x in self._audit(rt=rt)))
    def test_workflow_must_execute_documentation_gate(self) -> None:
        wf = {**self.workflows, self.gate.WORKFLOW_PATH: self.workflows[self.gate.WORKFLOW_PATH].replace(self.gate.WORKFLOW_INVOCATION, "scripts/removed_gate.py")}
        self.assertTrue(any("must invoke" in x for x in self._audit(wf=wf)))
    def test_removed_delivery_asset_is_rejected(self) -> None: self.assertTrue(any("scripts/deliver.py" in x for x in self._audit(extra={"scripts/deliver.py"})))

if __name__ == "__main__": unittest.main()
