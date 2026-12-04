from __future__ import annotations

import json, shutil, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from public_options_provider_gate import audit_public_options_providers  # noqa: E402
FILES = ("config/public-options-provider-candidates.json", "config/public-options-development-provider.json", "config/runtime-policy.json", "cloud/wrangler.toml", "scripts/build_line_public_options.py")

class PublicOptionsProviderGateTests(unittest.TestCase):
    def _run_mutated(self, mutator) -> list[str]:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for rel in FILES:
                t = root / rel; t.parent.mkdir(parents=True, exist_ok=True); shutil.copy2(ROOT / rel, t)
            cpath = root / FILES[0]
            doc = json.loads(cpath.read_text(encoding="utf-8"))
            mutator(root, cpath, doc)
            cpath.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            return audit_public_options_providers(root)[0]

    def test_rejects_invalid_dates_and_non_bool_flags(self) -> None:
        for val in ("2026-02-30", "2026-99-99", "9999-01-01"):
            with self.subTest(value=val):
                findings = self._run_mutated(lambda _r, _p, d: d["providers"][0].__setitem__("rights_reviewed_at", val))
                self.assertTrue(any("requires a review date" in item for item in findings))
        for field in ("runtime_enabled", "line_quote_eligible", "automated_access_allowed"):
            for val in (0, 1, "false", "true"):
                with self.subTest(field=field, value=val):
                    findings = self._run_mutated(lambda _r, _p, d: d["providers"][0].__setitem__(field, val))
                    self.assertTrue(any(field + " must be" in item for item in findings))

    def test_repository_baseline_invariants(self) -> None:
        findings, s = audit_public_options_providers()
        eligible = s["fully_eligible_provider_ids"]
        self.assertEqual(findings, [])
        self.assertGreaterEqual(s["candidate_count"], 12); self.assertGreaterEqual(s["authority_count"], 10); self.assertGreaterEqual(s["jurisdiction_count"], 6)
        self.assertEqual((s["automation_prohibited_count"], s["pending_rights_count"], s["reviewed_public_access_count"]), (4, 2, 1))
        self.assertTrue(set(eligible) <= {"yahoo_finance_option_chain", "nasdaq_nordic_option_chain", "nasdaq_public_option_chain"}, eligible)
        self.assertEqual((s["fully_eligible_count"], s["runtime_enabled_count"], s["line_quote_eligible_count"]), (len(eligible),) * 3)
        self.assertIs(s["production_provider_selected"], bool(eligible))
        self.assertEqual(s["development_provider"], "yfinance_unreviewed_delayed")

    def test_policy_and_boundary_mutation_rejections(self) -> None:
        def _approve(p): p.update(rights_status="reviewed_public_access", automated_access_allowed=True, adapter_status="adapter_reviewed", runtime_enabled=True, line_quote_eligible=True)
        def _wrangler_and_partial(r, _p, d):
            d["providers"][2]["runtime_enabled"] = True
            wp = r / "cloud/wrangler.toml"; wp.write_text(wp.read_text(encoding="utf-8").replace('CURRENT_PUBLIC_DATA_ENABLED = "false"', 'CURRENT_PUBLIC_DATA_ENABLED = "true"'), encoding="utf-8")
        def _dev_promo(r, _p, _d):
            dp = r / FILES[1]; dev = json.loads(dp.read_text(encoding="utf-8")); dev.update(production_eligible=True, may_be_published_as_current=True); dp.write_text(json.dumps(dev), encoding="utf-8")
        def _broker_import(r, _p, _d):
            sp = r / FILES[4]; sp.write_text(sp.read_text(encoding="utf-8") + "\nfrom fetch_options_ibkr import fetch_options\n", encoding="utf-8")
        cases = (
            ("unreviewed", lambda _r, _p, d: d["providers"][2].update(runtime_enabled=True, line_quote_eligible=True), ("lacks rights review", "does not allow automation", "lacks reviewed adapter")),
            ("partial_wrangler", _wrangler_and_partial, ("must change atomically", "CURRENT_PUBLIC_DATA_ENABLED")),
            ("dev_promo", _dev_promo, ("production_eligible", "may_be_published_as_current")),
            ("broker_import", _broker_import, ("must not import broker",)),
            ("pinned_prohibition", lambda _r, _p, d: _approve(d["providers"][0]), ("pinned as automation-prohibited", "cannot allow automated access", "cannot receive an executable adapter")),
            ("pending_eurex", lambda _r, _p, d: next(i for i in d["providers"] if i["id"] == "eurex_public_derivatives").update(rights_status="review_before_enable", adapter_status="not_implemented", automated_access_allowed=True, rights_reviewed_at="2026-08-25"), ("requires automated_access_allowed=null", "requires rights_reviewed_at=null")),
            ("prohibited_evidence", lambda _r, _p, d: d["providers"][1].update(rights_evidence_url="http://example.test/terms", rights_reviewed_at=None, review_notes=""), ("rights_evidence_url must be safe HTTPS", "requires a review date", "review_notes are required")),
        )
        for name, mut, needles in cases:
            with self.subTest(case=name):
                findings = self._run_mutated(mut)
                for n in needles: self.assertTrue(any(n in item for item in findings), f"{name}: missing {n} in {findings}")
        f2 = self._run_mutated(lambda _r, _p, d: [_approve(p) for p in d["providers"] if p["id"] in ("marketdata_app_free_forever", "tradier_broker_market_data_api")])
        self.assertGreaterEqual(sum("pinned as automation-prohibited" in item for item in f2), 2)
        self.assertGreaterEqual(sum("cannot receive an executable adapter" in item for item in f2), 2)

if __name__ == "__main__": unittest.main()
