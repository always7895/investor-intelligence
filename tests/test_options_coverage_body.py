"""G1A callers: public metadata-only global options SOURCE and GAP object (v213:options-coverage:v1)."""
from __future__ import annotations
import copy, hashlib, json, sys, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT / "scripts"))
import public_options_provider_gate as option_rights, publish_sealed_snapshot as publisher, validate_v213_market_products as products  # noqa: E402

NOW = datetime(2026, 9, 30, 17, 0, 0, tzinfo=timezone.utc)
CATALOG_PATH, ADR_MAP_PATH = ROOT / "config/public-options-provider-candidates.json", ROOT / "config/option-adr-map-v1.json"
FIXTURE = json.loads((ROOT / "cloud/test/fixtures/options-nonus-publisher.json").read_text("utf-8"))
SYNTHETIC_ID = "synthetic_g1a_test_only"
SYNTHETIC_IDENTITY = {"provider_id": SYNTHETIC_ID, "jurisdiction": "US", "venue": "SYNTHVENUE", "instrument_kind": "equity_option", "quote_basis": "delayed", "publication_scope": "public_line_quote"}
FORBIDDEN_KEYS = {"strike", "bid", "ask", "mid", "delta", "premium", "premium_per_contract", "limit_price", "settlement", "suggestions"}
sha = lambda text: hashlib.sha256(text.encode("utf-8")).hexdigest()
fixture_document = lambda: json.loads(FIXTURE["cases"]["dte_us_matrix"]["bodies"]["options"])
body_of = lambda document: json.dumps(document, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
synthetic_policy = lambda: option_rights.PublicOptionPolicy({SYNTHETIC_ID: {"id": SYNTHETIC_ID, "admitted_scopes": [{k: SYNTHETIC_IDENTITY[k] for k in sorted(option_rights.SCOPE_KEYS)}]}})
keys_in = lambda v: (set(v) | {k for c in v.values() for k in keys_in(c)}) if isinstance(v, dict) else ({k for c in v for k in keys_in(c)} if isinstance(v, list) else set())

def admitted_options_document(extra: dict | None = None) -> dict:
    src = fixture_document()["options"]
    opts = {t: {p: {**copy.deepcopy(src[t][p]), **SYNTHETIC_IDENTITY} for p in ("weekly", "monthly")} for t in ("SYNTHUS00", "SYNTHUS01")}; opts.update(extra or {})
    return {"schema": "v213-options-v2", "generated_at": "2026-09-30T17:00:00Z", "options": opts}

def build(options_body: str | None, now: datetime = NOW) -> dict:
    if not (produced := publisher.lazy_options_coverage_body(options_body, now)): return {}
    assert list(produced) == [publisher.COVERAGE_KEY]; return json.loads(produced[publisher.COVERAGE_KEY])

class CatalogDerivedSectionsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.catalog = json.loads(CATALOG_PATH.read_text("utf-8"))
        self.before, self.document = (sha(CATALOG_PATH.read_text("utf-8")), sha(ADR_MAP_PATH.read_text("utf-8"))), build(None)
    def tearDown(self) -> None: self.assertEqual(self.before, (sha(CATALOG_PATH.read_text("utf-8")), sha(ADR_MAP_PATH.read_text("utf-8"))))
    def test_declared_sections_equal_an_independent_derivation_from_the_canonical_catalog(self):
        doc, fields = self.document, ("name", "authority", "jurisdictions", "data_roles", "rights_status", "rights_reviewed_at", "adapter_status", "runtime_enabled", "line_quote_eligible")
        self.assertEqual((doc["schema"], doc["catalog_version"], doc["purpose"], doc["generated_at"], doc["data_completeness"]),
                         ("v213-options-coverage-v2", "sha256:" + hashlib.sha256(CATALOG_PATH.read_bytes()).hexdigest(), "SOURCE_COVERAGE_METADATA_ONLY", "2026-09-30T17:00:00Z", "NOT_REAUDITED"))
        self.assertEqual((doc["notes"], doc["notes"], [r["provider_id"] for r in doc["providers"]]), (sorted(products.COVERAGE_NOTES), publisher.COVERAGE_NOTE_CODES, [p["id"] for p in self.catalog["providers"]]))
        for row, prov in zip(doc["providers"], self.catalog["providers"]):
            self.assertEqual((*(row[f] for f in fields), row["declared"]), (*(prov[f] for f in fields), "CATALOG_DECLARED_UNVERIFIED"))
        by_code: dict = {}
        for p in self.catalog["providers"]:
            for c in p["jurisdictions"]: by_code.setdefault(c, []).append(p["id"])
        self.assertEqual([(r["code"], r["provider_ids"], r["catalog_provider_count"]) for r in doc["jurisdictions"]], [(c, ids, len(ids)) for c, ids in sorted(by_code.items())])
        self.assertIn("GLOBAL", by_code); self.assertEqual({r["code"] for r in doc["jurisdictions"]}, set(by_code))
        routing = json.loads(ADR_MAP_PATH.read_text("utf-8"))
        self.assertEqual(([r["market"] for r in doc["local_capabilities"]], {(r["capability"], r["status"]) for r in doc["local_capabilities"]}),
                         (sorted(routing["covered_markets"]), {("COVERED_CALL_DELAYED_LOCAL_CANDIDATE", "LOCAL_UNADMITTED_NO_CATALOG_IDENTITY")}))
    def test_no_provider_is_admitted_and_no_observation_is_manufactured(self):
        doc, enabled = self.document, {p["id"] for p in self.catalog["providers"] if p["runtime_enabled"] is True and p["line_quote_eligible"] is True}
        self.assertTrue(enabled <= {"yahoo_finance_option_chain", "nasdaq_nordic_option_chain", "nasdaq_public_option_chain"}, enabled)
        self.assertEqual(({r["public_admission"] for r in doc["providers"]}, doc["options_link"], doc["observed"]), ({"NOT_ADMITTED"}, None, []))
        self.assertEqual(doc["catalog_summary"], {"catalog_provider_count": len(self.catalog["providers"]), "public_admitted_provider_count": 0, "production_provider_selected": self.catalog["production_quote_provider_selected"]})
    def test_the_operator_accepted_provider_is_admitted_only_from_its_decision_day(self):
        enabled = {p["id"] for p in self.catalog["providers"] if p["runtime_enabled"] is True and p["line_quote_eligible"] is True}
        if not enabled: self.skipTest("the catalog does not carry the operator-accepted entry")
        cases = ((datetime(2026, 10, 12, 23, 59, 59, tzinfo=timezone.utc), set()), (datetime(2026, 10, 13, 17, 0, 0, tzinfo=timezone.utc), {"yahoo_finance_option_chain"} & enabled),
                 (datetime(2026, 10, 17, 17, 0, 0, tzinfo=timezone.utc), {"yahoo_finance_option_chain", "nasdaq_nordic_option_chain"} & enabled), (datetime(2026, 10, 19, 17, 0, 0, tzinfo=timezone.utc), enabled))
        for instant, expected in cases:
            with self.subTest(instant=instant.isoformat()):
                doc = build(None, instant)
                self.assertEqual(({r["provider_id"] for r in doc["providers"] if r["public_admission"] == "ADMITTED"}, {r["public_admission"] for r in doc["providers"] if r["provider_id"] not in expected}, doc["catalog_summary"]["public_admitted_provider_count"]),
                                 (expected, {"NOT_ADMITTED"}, len(expected)))
    def test_the_object_validates_stays_bounded_is_byte_stable_and_holds_no_quote_field(self):
        produced = publisher.lazy_options_coverage_body(None, NOW)[publisher.COVERAGE_KEY]; products.validate_options_coverage_document(json.loads(produced))
        self.assertLessEqual(len(produced.encode("utf-8")), products.MAX_COVERAGE_BODY_BYTES)
        self.assertEqual(produced, publisher.lazy_options_coverage_body(None, NOW)[publisher.COVERAGE_KEY]); self.assertFalse(keys_in(json.loads(produced)) & FORBIDDEN_KEYS)
    def test_generated_at_is_the_utc_instant_of_a_non_utc_clock(self):
        self.assertEqual(build(None, datetime(2026, 9, 30, 19, 0, 0, tzinfo=timezone(timedelta(hours=2))))["generated_at"], "2026-09-30T17:00:00Z")

class ObservedRowsTests(unittest.TestCase):
    def test_a_valid_body_is_linked_by_digest_and_counts_nothing_without_an_admitted_provider(self):
        text = body_of(admitted_options_document()); doc = build(text)
        self.assertEqual((doc["options_link"], doc["observed"], doc["catalog_summary"]["public_admitted_provider_count"]), ({"key": "v213:options:v2", "sha256": sha(text), "utf8_bytes": len(text.encode("utf-8"))}, [], 0))
    def test_an_admitted_provider_gives_one_aggregated_row_per_identity(self):
        base = admitted_options_document()["options"]
        text = body_of(admitted_options_document({"UNAVAIL": {"weekly": {"unavailable": "producer says no"}, "monthly": {"unavailable": "producer says no"}}, "bad key!": base["SYNTHUS00"], "SYNTHUS02": {"daily": copy.deepcopy(base["SYNTHUS00"]["weekly"])}}))
        with mock.patch.object(option_rights, "load_public_option_policy", return_value=synthetic_policy()): doc = build(text)
        self.assertEqual(doc["observed"], [{**SYNTHETIC_IDENTITY, "cycle_count": 4, "ticker_key_count": 2, "quote_as_of_max": "2026-09-30T17:00:00Z"}])
        self.assertEqual((doc["options_link"]["sha256"], doc["catalog_summary"]["public_admitted_provider_count"], {r["public_admission"] for r in doc["providers"]}), (sha(text), 1, {"NOT_ADMITTED"}))
        self.assertFalse(keys_in(doc) & FORBIDDEN_KEYS)
    def test_invalid_claims_and_legacy_rows_are_excluded(self):
        d1, d2 = admitted_options_document(), admitted_options_document(); d1["options"]["SYNTHUS00"]["weekly"]["multiplier"] = 10; d1["options"]["SYNTHUS01"]["monthly"]["venue"] = "OTHERVENUE"; d2["options"]["SYNTHUS00"]["weekly"].pop("delta_model")
        with mock.patch.object(option_rights, "load_public_option_policy", return_value=synthetic_policy()):
            self.assertEqual([(r["venue"], r["cycle_count"], r["ticker_key_count"]) for r in build(body_of(d1))["observed"]], [("SYNTHVENUE", 2, 2)])
            self.assertEqual([(r["cycle_count"], r["ticker_key_count"]) for r in build(body_of(d2))["observed"]], [(3, 2)])
    def test_unprovable_options_body_and_bad_json_fail_closed(self):
        muts = (("stale", {"generated_at": "2026-09-30T10:59:59Z"}), ("future", {"generated_at": "2026-09-30T17:05:01Z"}), ("noncanonical clock", {"generated_at": "2026-09-30 17:00:00"}), ("wrong schema", {"schema": "v213-options-v1"}))
        corrupt = admitted_options_document(); corrupt["options"]["BROKEN"] = "not an object"; edge = {**admitted_options_document(), "generated_at": "2026-09-30T17:05:00Z"}
        with mock.patch.object(option_rights, "load_public_option_policy", return_value=synthetic_policy()):
            for label, val in [*((l, {**admitted_options_document(), **p}) for l, p in muts), ("corrupt ticker", corrupt), ("not a document", [1, 2, 3])]:
                with self.subTest(label): produced = build(body_of(val)); self.assertEqual((produced["observed"], produced["options_link"]), ([], None))
            self.assertIsNotNone(build(body_of(edge))["options_link"])
        self.assertEqual(publisher.lazy_options_coverage_body("{not json", NOW), {})

class RefusalTests(unittest.TestCase):
    def test_refusal_gates_and_forged_objects(self):
        with mock.patch.object(option_rights, "audit_public_options_providers", return_value=(["CATALOG_FINDING"], {})): self.assertEqual(publisher.lazy_options_coverage_body(None, NOW), {})
        size = len(publisher.lazy_options_coverage_body(None, NOW)[publisher.COVERAGE_KEY].encode("utf-8"))
        with mock.patch.object(products, "MAX_COVERAGE_BODY_BYTES", size - 1): self.assertEqual(publisher.lazy_options_coverage_body(None, NOW), {})
        with mock.patch.object(products, "MAX_COVERAGE_BODY_BYTES", size): self.assertEqual(list(publisher.lazy_options_coverage_body(None, NOW)), [publisher.COVERAGE_KEY])
        with mock.patch.object(products, "validate_options_coverage_document", side_effect=products.MarketProductValidationError("X")): self.assertEqual(publisher.lazy_options_coverage_body(None, NOW), {})
        good = build(None); products.validate_options_coverage_document(good); obs = {**SYNTHETIC_IDENTITY, "cycle_count": 1, "ticker_key_count": 1, "quote_as_of_max": "2026-09-30T17:00:00Z"}
        forged = {"extra top-level key": {**good, "strike": 1.0}, "extra observed field": {**good, "observed": [{**obs, "bid": 1.0}]}, "unknown note": {**good, "notes": [*good["notes"], "INVENTED"]},
                  "wrong completeness": {**good, "data_completeness": "AUDITED"}, "jurisdiction relation skewed": {**good, "jurisdictions": good["jurisdictions"][:-1]}, "non-canonical instant": {**good, "generated_at": "2026-02-30T00:00:00Z"}}
        for label, val in forged.items():
            with self.subTest(label), self.assertRaises(products.MarketProductValidationError): products.validate_options_coverage_document(val)

if __name__ == "__main__": unittest.main()