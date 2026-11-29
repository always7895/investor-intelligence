"""T02 (v3.4.5) Platform Capacity tests: lazy-key parity, weekly identity refresh, off-slot collector runner,
seal-time pre-joined view models, non-options rights pins, installer wrapper checks, and offline L1-style slot simulation."""
from __future__ import annotations

import contextlib
import copy
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import build_identity_shards as id_shards  # noqa: E402
import fetch_live_public_snapshot as live_fetch  # noqa: E402
import macro_rotation_fixture as macro_fix  # noqa: E402
import public_data_provider_gate as data_gate  # noqa: E402
import publish_sealed_snapshot as pub  # noqa: E402
import sealed_product_policy as products  # noqa: E402
import stage_sealed_replay as replay_mod  # noqa: E402
import v342_cadence as cadence  # noqa: E402
import v342_cycle as cycle  # noqa: E402
import v342_put_ledger as pl  # noqa: E402
import v342_sec_seal as seal  # noqa: E402
import v345_collect as offslot  # noqa: E402
import v345_view_models as vm_mod  # noqa: E402

FIXTURE_REPORT = ROOT / "tests/golive/fixtures/kv-prior/k013.bin"
OPT_SAMPLE = json.dumps(
    {
        "schema": "v213-options-v2",
        "generated_at": "2026-11-26T09:00:00Z",
        "options": {
            "AAOI": {"monthly": {"spot": 25.0, "suggestions": [{"strike": 30.0}]}},
            "SIVE.ST": {"monthly": {"spot": 5.0, "suggestions": [{"strike": 6.0}]}},
            "MU": {"monthly": {"unavailable": "NO_TWO_SIDED"}},
        },
    },
    separators=(",", ":"),
)
COV_SAMPLE = json.dumps({"schema": "v213-options-coverage-v2", "generated_at": "2026-11-26T09:00:00Z"}, separators=(",", ":"))


def fresh_report(now: datetime) -> dict:
    report = json.loads(FIXTURE_REPORT.read_bytes())
    stamp = (now - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    report["generated_at"] = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    report["coverage"]["sec_identity_retrieved_at"] = stamp
    report["coverage"]["sec_annual_retrieved_at"] = stamp
    return report


class LazyKeyAndIdentityWeeklyTests(unittest.TestCase):
    def test_lazy_key_regex_mirrors_ts_and_fits_max_lazy_keys(self) -> None:
        ts = (ROOT / "cloud/src/v213/snapshot-seal.ts").read_text(encoding="utf-8")
        pattern = re.search(r"export const SNAPSHOT_LAZY_KEY_RE = /(.+)/;", ts).group(1)
        max_lazy = int(re.search(r"const MAX_LAZY_KEYS = (\d+);", ts).group(1))
        self.assertEqual(max_lazy, 128)

        good_keys = [
            "v213:vm:top20:v1",
            "v213:vm:company:v1",
            "v213:vm:company:v1:s1",
            "v213:vm:company:v1:s4",
            "v213:vm:macro:v1",
            "v213:13f:salp:v1",
            "v213:13f:panel:v1",
            "v213:13f:summary:v1",
            "v213:scorecard:v1",
            "v213:estimates:v1",
            "v213:estimates:v1:s4",
            "v213:prices:v1:US",
            "v213:prices:v1:US:s1",
            "v213:prices:v1:US:s2",
            "v213:prices:v1:CANADA",
            "v213:prices:v1:BENCHMARKS",
            "v213:prices:v1:FX",
            "v213:options:v2:s3",
            "v213:options:v2:s4",
        ]
        bad_keys = [
            "v213:vm:company:v1:s5",
            "v213:vm:unknown:v1",
            "v213:13f:other:v1",
            "v213:scorecard:v2",
            "v213:estimates:v1:s5",
            "v213:prices:v1:US:s3",
            "v213:prices:v1:MARS",
            "v213:options:v2:s5",
        ]
        for key in good_keys:
            self.assertTrue(re.fullmatch(pattern, key), f"ts {key}")
            self.assertTrue(live_fetch.LAZY_KEY.fullmatch(key), f"live {key}")
            self.assertTrue(replay_mod.LAZY_KEY_RE.fullmatch(key), f"replay {key}")
            self.assertTrue(products.is_market_partition_blob(key), f"partition {key}")
        for key in bad_keys:
            self.assertFalse(re.fullmatch(pattern, key), f"ts bad {key}")
            self.assertFalse(live_fetch.LAZY_KEY.fullmatch(key), f"live bad {key}")
            self.assertFalse(replay_mod.LAZY_KEY_RE.fullmatch(key), f"replay bad {key}")

        # Total maximum matching keys across all admitted families = 116 <= 128 (9 price markets incl. CANADA)
        possible = 37 + 16 + 8 + 1 + 2 + 4 + 1 + 1 + 1 + (9 * 3 + 2) + 7 + 3 + 1 + 5
        self.assertEqual(possible, 116)
        self.assertLessEqual(possible, max_lazy)

    def test_identity_shards_weekly_refresh_preserves_blob_reuse(self) -> None:
        self.assertEqual(id_shards.WEEKLY_REFRESH_HOURS, 168.0)
        self.assertEqual(id_shards.IDENTITY_MAX_AGE_DAYS, 8)
        self.assertEqual(pub.IDENTITY_MAX_AGE, timedelta(days=8))
        self.assertEqual(products.PERIOD_SECONDS["identity"], 7 * 86400)
        self.assertLess(products.PERIOD_SECONDS["identity"], products.MAX_AGE_SECONDS["identity"])

        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "identity_shards_latest.json"
            three_days_ago = (datetime.now(timezone.utc) - timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
            sample = {
                "schema": id_shards.SCHEMA,
                "generated_at": three_days_ago,
                "feeds": [{"id": "nasdaq-listed", "rows": 1}],
                "zh_names": None,
                "symbol_shards": {"A": {"rows": []}},
                "name_shards": {},
                "token_shards": {"0": {"rows": []}},
            }
            out_path.write_text(json.dumps(sample), encoding="utf-8")
            before_bytes = out_path.read_bytes()
            buf = io.StringIO()
            with mock.patch.object(id_shards, "load_zh_names", return_value=({}, None)), \
                    mock.patch.object(id_shards, "build", side_effect=AssertionError("MUST_NOT_REBUILD_BEFORE_7D")), \
                    contextlib.redirect_stdout(buf):
                rc = id_shards.main(["--output", str(out_path), "--weekly"])
            self.assertEqual(rc, 0)
            self.assertEqual(json.loads(buf.getvalue().strip())["status"], "SKIPPED_FRESH")
            self.assertEqual(out_path.read_bytes(), before_bytes)


class OffslotCollectorRunnerTests(unittest.TestCase):
    def test_stamped_cache_atomic_write_validation_and_expiry(self) -> None:
        now = datetime(2026, 11, 27, 1, 0, 0, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            p = offslot.write_stamped_cache(root, "macro_industry", {"ok": True, "n": 5}, now=now, max_age_hours=24)
            self.assertEqual(p, (root / "data/cache/macro_industry/latest.json").resolve())
            loaded = offslot.load_fresh_cache(root, "macro_industry", now + timedelta(hours=23))
            self.assertIsNotNone(loaded)
            assert loaded is not None
            self.assertEqual(loaded["payload"], {"ok": True, "n": 5})
            # Stale cache returns None
            self.assertIsNone(offslot.load_fresh_cache(root, "macro_industry", now + timedelta(hours=25)))
            # Tampered payload fails SHA check
            doc = json.loads(p.read_text(encoding="utf-8"))
            doc["payload"]["n"] = 999
            p.write_text(json.dumps(doc), encoding="utf-8")
            self.assertIsNone(offslot.load_fresh_cache(root, "macro_industry", now))

    def test_sec_rate_limiter_enforces_at_most_8_rps(self) -> None:
        with self.assertRaisesRegex(ValueError, "SEC_RATE_LIMIT_EXCEEDED"):
            offslot.SecRateLimiter(max_rps=8.1)
        with self.assertRaisesRegex(ValueError, "SEC_RATE_LIMIT_EXCEEDED"):
            offslot.SecRateLimiter(max_rps=0.0)

        t = [100.0]
        sleeps: list[float] = []

        def fake_sleep(s: float) -> None:
            sleeps.append(s)
            t[0] += s

        lim = offslot.SecRateLimiter(max_rps=8.0, clock_fn=lambda: t[0], sleep_fn=fake_sleep)
        for _ in range(5):
            lim.acquire()
        self.assertEqual(lim.requests, 5)
        self.assertEqual(len(sleeps), 4)
        self.assertTrue(all(abs(s - 0.125) < 1e-9 for s in sleeps))

    def test_sec_companyfacts_full_universe_incremental_batch_and_resume(self) -> None:
        now = datetime(2026, 11, 27, 2, 0, 0, tzinfo=timezone.utc)
        tickers_payload = json.dumps({
            "0": {"cik_str": 1001, "ticker": "AAA", "title": "Alpha"},
            "1": {"cik_str": 1002, "ticker": "BBB", "title": "Beta"},
            "2": {"cik_str": 1003, "ticker": "CCC", "title": "Gamma"},
        }).encode("utf-8")
        calls: list[str] = []

        def fake_fetch(url: str) -> bytes:
            calls.append(url)
            if url == offslot.SEC_TICKERS_URL:
                return tickers_payload
            m = re.search(r"CIK(\d{10})\.json$", url)
            assert m is not None
            cik = int(m.group(1))
            return json.dumps({"cik": cik, "facts": {"us-gaap": {}}}).encode("utf-8")

        t = [0.0]
        lim = offslot.SecRateLimiter(max_rps=8.0, clock_fn=lambda: t[0], sleep_fn=lambda s: t.__setitem__(0, t[0] + s))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "V213Runtime"
            root.mkdir()
            r1 = offslot.collect_sec_companyfacts(root, now, fetch=fake_fetch, limiter=lim, batch_size=2)
            self.assertEqual((r1["status"], r1["universe_count"], r1["fetched"], r1["cached_count"]), ("OK", 3, 2, 2))
            # Second hourly batch: the 3rd CIK has no PIT record yet, so it is fetched first (F5 queue); the cursor pass then finds the other two fresh, reusing company_tickers.json
            r2 = offslot.collect_sec_companyfacts(root, now + timedelta(hours=1), fetch=fake_fetch, limiter=lim, batch_size=2)
            self.assertEqual((r2["status"], r2["fetched"], r2["skipped_fresh"], r2["cached_count"]), ("OK", 1, 3, 3))
            # Third run skips all 3 as fresh
            r3 = offslot.collect_sec_companyfacts(root, now + timedelta(hours=2), fetch=fake_fetch, limiter=lim, batch_size=2)
            self.assertEqual((r3["fetched"], r3["skipped_fresh"]), (0, 3))
            cached = offslot.load_fresh_cache(root, "sec_companyfacts", now + timedelta(hours=2))
            self.assertIsNotNone(cached)
            assert cached is not None
            self.assertEqual(cached["payload"]["cached_count"], 3)

    def test_cycle_skips_in_slot_macro_when_offslot_cache_is_fresh(self) -> None:
        now = datetime(2026, 11, 27, 1, 2, 0, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "V213Runtime"
            (root / "scripts").mkdir(parents=True)
            (root / "scripts/v342_put_ledger.py").write_text("#", encoding="utf-8")
            stage = root / "stage"
            stage.mkdir()
            pl.init(pl.ledger_path(root), now)
            pl.enable(root, now)
            offslot.write_stamped_cache(root, "macro_industry", macro_fix.rotation(count=5, as_of="2026-11-27"), now=now)
            macro_called = []
            with mock.patch.object(cycle, "runtime_root", return_value=root), \
                    mock.patch.object(cycle, "config", return_value={}), \
                    mock.patch.object(cycle, "real_refresh", lambda _: None), \
                    mock.patch.object(cycle, "real_macro", lambda _, **kw: macro_called.append(True) or True), \
                    mock.patch.object(cycle, "real_options", lambda _, **kw: False), \
                    mock.patch.object(cycle, "real_assemble", lambda _: stage), \
                    mock.patch.object(cycle, "valid_plan", return_value=({}, "p", 48)), \
                    mock.patch.object(cycle, "actual_sync", return_value={"status": "PUBLISHED_READBACK_CONFIRMED", "pointer_state": "READBACK_CONFIRMED", "real_sync": True}), \
                    mock.patch.object(cycle.clock, "now", return_value=now):
                res = cycle.cycle(root, now=now)
            self.assertEqual(res["status"], "PUBLISHED_READBACK_CONFIRMED")
            self.assertEqual(macro_called, [])


class ViewModelsAndSimulatedSlotTests(unittest.TestCase):
    def test_view_models_build_under_100kb_prejoin_options_and_pass_valid_plan(self) -> None:
        now = datetime.now(timezone.utc).replace(microsecond=0)
        report = fresh_report(now)
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            out = base / "data/v342-sec-core/output"
            with mock.patch.object(seal, "SCRATCH", base), mock.patch.object(seal, "OUT", out):
                opt_lazy = {"v213:options:v2": OPT_SAMPLE, "v213:options-coverage:v1": COV_SAMPLE}
                vm_lazy = vm_mod.build_view_model_lazy(
                    report,
                    report_body=seal.jd(report),
                    option_lazy=opt_lazy,
                    zh_names={"AAOI": ["應用光電", "ZHWIKI"]},
                )
                self.assertEqual(set(vm_lazy), {vm_mod.VM_TOP20_KEY, vm_mod.VM_COMPANY_KEY})
                for key, body in vm_lazy.items():
                    self.assertLessEqual(len(body.encode("utf-8")), vm_mod.VM_BLOB_MAX_BYTES, key)
                top20_vm = json.loads(vm_lazy[vm_mod.VM_TOP20_KEY])
                comp_vm = json.loads(vm_lazy[vm_mod.VM_COMPANY_KEY])
                self.assertEqual(len(top20_vm["rows"]), 20)
                self.assertEqual(len(comp_vm["cards"]), 61)
                self.assertTrue(comp_vm["cards"]["AAOI"]["has_option_card"])
                self.assertEqual(comp_vm["cards"]["AAOI"]["option_shard"], "v213:options:v2")
                self.assertEqual(comp_vm["cards"]["AAOI"]["name_zh"], ["應用光電", "ZHWIKI"])
                self.assertFalse(comp_vm["cards"]["MU"]["has_option_card"])  # unavailable option is not live

                combined = {**opt_lazy, **vm_lazy}
                run_dir, count = seal.write_run(report, b"report", now, combined, salt="vm")
                self.assertEqual(count, 19)  # 15 core + 2 options + 2 view models
                objects = json.loads((run_dir / "objects.json").read_text(encoding="utf-8"))
                pointer = json.loads((run_dir / "pointer.raw.json").read_text(encoding="utf-8"))
                plan = products.write_plan(objects, pointer, {}, now, attempts=3)
                self.assertEqual(plan["counts"], {"ranking": 48, "market": 12})
                _, _, ranking = cycle.valid_plan(run_dir)
                self.assertEqual(ranking, 48)

    def test_simulated_offline_slot_completes_well_under_15_minutes(self) -> None:
        """L1-harness-style offline slot simulation with warm caches: assemble + seal + simulated KV sync + readback."""
        t0 = time.monotonic()
        now = datetime.now(timezone.utc).replace(microsecond=0)
        slot_now = now.replace(hour=1, minute=2, second=0)
        report = fresh_report(now)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "V213Runtime"
            (root / "scripts").mkdir(parents=True)
            (root / "scripts/v342_put_ledger.py").write_text("#", encoding="utf-8")
            (root / "config").mkdir(parents=True)
            shutil.copy2(ROOT / "config/v342-publication-cadence.json", root / "config/v342-publication-cadence.json")
            out = root / "data/v342-sec-core/output"
            out.mkdir(parents=True)
            (out / "v342-sec-growth-report.json").write_text(seal.jd(report), encoding="utf-8")
            # Warm off-slot macro cache
            offslot.write_stamped_cache(
                root,
                "macro_industry",
                macro_fix.rotation(count=5, as_of=now.strftime("%Y-%m-%d")),
                now=now,
            )
            pl.init(pl.ledger_path(root), slot_now)
            pl.enable(root, slot_now)

            kv_store: dict[str, str] = {}
            puts: list[str] = []

            def fake_assemble(_root: Path) -> Path:
                with mock.patch.object(seal, "SCRATCH", root), mock.patch.object(seal, "OUT", out):
                    vm_lazy = seal.view_model_lazy(report, {})
                    run_dir, _ = seal.write_run(report, seal.jd(report).encode("utf-8"), now, vm_lazy)
                    fallback, _ = seal.write_run(report, seal.jd(report).encode("utf-8"), now, {}, salt="FB")
                    (out / "v342-seal-latest.json").write_text(
                        json.dumps({
                            "local_seal_relative": str(run_dir.relative_to(root)),
                            "fallback_seal_relative": str(fallback.relative_to(root)),
                        }),
                        encoding="utf-8",
                    )
                    return run_dir

            def fake_put(key: str, fp: Path, ttl: int | None = None) -> bool:
                if not cycle.sync.ACTIVE_PUT_GATE.permit():
                    return False
                kv_store[key] = fp.read_bytes().decode("utf-8")
                puts.append(key)
                return True

            def fake_sync(_root: Path, run_dir: Path) -> dict:
                objects = json.loads((run_dir / "objects.json").read_text(encoding="utf-8"))
                ptr = (run_dir / "pointer.raw.json").read_text(encoding="utf-8")
                gate = pl.PutGate(root, lambda: slot_now)
                for k, v in objects.items():
                    if k.startswith("blob:v1:") and k in kv_store:
                        continue
                    self.assertTrue(gate.permit())
                    kv_store[k] = v
                    puts.append(k)
                self.assertTrue(gate.permit())
                kv_store["snapshot:current"] = ptr
                puts.append("snapshot:current")
                return {
                    "status": "PUBLISHED_READBACK_CONFIRMED",
                    "objects_verified": len(objects),
                    "pointer_state": "READBACK_CONFIRMED",
                    "real_sync": True,
                }

            with mock.patch.object(cycle, "runtime_root", return_value=root), \
                    mock.patch.object(cycle, "real_refresh", lambda _: None), \
                    mock.patch.object(cycle, "real_macro", side_effect=AssertionError("OFFSLOT_MACRO_SHOULD_SKIP")), \
                    mock.patch.object(cycle, "real_options", lambda _, **kw: False), \
                    mock.patch.object(cycle, "real_assemble", fake_assemble), \
                    mock.patch.object(cycle, "actual_sync", fake_sync), \
                    mock.patch.object(cycle.sync, "client_put", fake_put), \
                    mock.patch.object(cycle.sync, "client_get", kv_store.get), \
                    mock.patch.object(cycle.sync, "LEDGER", root / "data/cache/kv-blob-ledger.json"), \
                    mock.patch.object(cycle.clock, "now", return_value=slot_now):
                result = cycle.cycle(root, now=slot_now)

            elapsed = time.monotonic() - t0
            self.assertEqual(result["status"], "PUBLISHED_READBACK_CONFIRMED")
            self.assertLess(elapsed, 15 * 60)
            self.assertEqual(len(puts), 18)  # 2 VM blobs + 15 eager/seal + 1 pointer
            self.assertEqual(pl.read(pl.ledger_path(root), slot_now)["used"], 18)
            self.assertIn("snapshot:current", kv_store)


class NonOptionsRightsPinTests(unittest.TestCase):
    TODAY = date(2026, 11, 27)

    def test_canonical_non_options_catalog_passes_and_admits_expected_sources(self) -> None:
        findings, summary = data_gate.audit_public_data_providers(ROOT, today=self.TODAY)
        self.assertEqual(findings, [])
        self.assertEqual(summary["provider_count"], 8)
        self.assertEqual(summary["operator_accepted_ids"], ["yahoo_finance_daily_quotes", "yahoo_finance_earnings_trend"])
        self.assertEqual(
            summary["fully_eligible_ids"],
            [
                "bls_public_data_ppi",
                "tpex_openapi_public",
                "twse_openapi_public",
                "wikidata_zh_labels",
                "yahoo_finance_daily_quotes",
                "yahoo_finance_earnings_trend",
            ],
        )
        policy = data_gate.load_public_data_policy(ROOT, today=self.TODAY)
        self.assertIsNone(data_gate.public_data_source_admission({
            "provider_id": "yahoo_finance_daily_quotes",
            "jurisdiction": "US",
            "venue": "YAHOO_FINANCE_EQUITY",
            "data_kind": "equity_daily_adjusted_close",
            "publication_scope": "public_line_display",
        }, policy))
        self.assertIsNone(data_gate.public_data_source_admission({
            "provider_id": "yahoo_finance_earnings_trend",
            "jurisdiction": "GLOBAL",
            "venue": "YAHOO_EARNINGS_TREND",
            "data_kind": "analyst_consensus",
            "publication_scope": "public_line_display",
        }, policy))
        self.assertIsNone(data_gate.public_data_source_admission({
            "provider_id": "bls_public_data_ppi",
            "jurisdiction": "US",
            "venue": "BLS_PUBLIC_API",
            "data_kind": "macro_ppi_series",
            "publication_scope": "public_line_display",
        }, policy))
        # Disabled DART / EDINET stay refused until T04b adapter review
        for pid, jur, venue in (("fss_dart_public_filings", "KR", "FSS_DART"), ("fsa_edinet_public_filings", "JP", "FSA_EDINET")):
            self.assertEqual(
                data_gate.public_data_source_admission({
                    "provider_id": pid,
                    "jurisdiction": jur,
                    "venue": venue,
                    "data_kind": "statutory_financial_filings",
                    "publication_scope": "public_line_display",
                }, policy),
                data_gate.DATA_RIGHTS_NOT_ADMITTED,
            )

    def test_forged_operator_decision_or_scope_voids_entire_catalog(self) -> None:
        original = json.loads((ROOT / "config/public-data-provider-rights-v1.json").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            target = root / "config/public-data-provider-rights-v1.json"

            # Swapping D1 decision to D2 on yahoo_finance_daily_quotes must fail closed
            tampered = copy.deepcopy(original)
            tampered["providers"][0]["operator_decision"]["decision_item"] = "D2"
            target.write_text(json.dumps(tampered), encoding="utf-8")
            findings, _ = data_gate.audit_public_data_providers(root, today=self.TODAY)
            self.assertTrue(findings)
            self.assertEqual(data_gate.load_public_data_policy(root, today=self.TODAY).provider_ids(), [])

            # Claiming operator_accepted_unlicensed on an unpinned provider must fail closed
            tampered2 = copy.deepcopy(original)
            tampered2["providers"][4]["rights_status"] = data_gate.OPERATOR_ACCEPTED_STATUS
            tampered2["providers"][4]["automated_access_allowed"] = None
            target.write_text(json.dumps(tampered2), encoding="utf-8")
            findings2, _ = data_gate.audit_public_data_providers(root, today=self.TODAY)
            self.assertTrue(findings2)
            self.assertEqual(data_gate.load_public_data_policy(root, today=self.TODAY).provider_ids(), [])

    def test_rights_review_doc_folds_all_t02_provider_rows(self) -> None:
        doc = (ROOT / "docs/PUBLIC_OPTIONS_PROVIDER_RIGHTS_REVIEW.md").read_text(encoding="utf-8")
        for pid in (
            "yahoo_finance_daily_quotes",
            "yahoo_finance_earnings_trend",
            "twse_openapi_public",
            "tpex_openapi_public",
            "fss_dart_public_filings",
            "fsa_edinet_public_filings",
            "wikidata_zh_labels",
            "bls_public_data_ppi",
        ):
            self.assertIn(pid, doc, pid)

    def test_installer_wrapper_declares_the_collector_task_enabled_unless_kept_disabled_and_600_cap(self) -> None:
        ps = (ROOT / "tools/golive/v342.ps1").read_text(encoding="utf-8")
        self.assertIn("CollectorTaskName = 'InvestorIntelligenceOffslotCollect'", ps)
        self.assertIn("[switch]$EnableCollectorTask", ps)
        self.assertIn("[switch]$KeepCollectorDisabled", ps)
        self.assertIn("if (-not $CollectorEnabled) { [void](Disable-ScheduledTask -TaskName $CollectorTaskName) }", ps)
        self.assertIn("[int]$st.cap -eq 600", ps)
        self.assertTrue((ROOT / "scripts/run_v345_offslot_collect.ps1").is_file())


if __name__ == "__main__":
    unittest.main()
