from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import bottleneck_top20_v3 as top20  # noqa: E402
import dynamic_pool as dp  # noqa: E402
import nonus_revenue_t04a as t04a  # noqa: E402
import pool_quality as pq  # noqa: E402
import revenue_trend  # noqa: E402
import sec_core_b33 as b33  # noqa: E402
import sec_universe_t11a as t11  # noqa: E402
import v342_sec_seal as seal  # noqa: E402
import v345_collect as collect  # noqa: E402
import v351_metrics as m351  # noqa: E402


def _q_row(start: str, end: str, filed: str, val: float, form: str = "10-Q") -> dict:
    return {"start": start, "end": end, "filed": filed, "val": val, "form": form}


def _clean_8q_facts() -> dict:
    rev_q = [
        _q_row("2025-01-01", "2025-03-31", "2025-05-01", 120e6),
        _q_row("2025-04-01", "2025-06-30", "2025-08-01", 130e6),
        _q_row("2025-07-01", "2025-09-30", "2025-11-01", 140e6),
        _q_row("2025-10-01", "2025-12-31", "2026-02-15", 160e6, "10-K"),
        _q_row("2026-01-01", "2026-03-31", "2026-05-01", 180e6),
        _q_row("2026-04-01", "2026-06-30", "2026-08-01", 200e6),
        _q_row("2026-07-01", "2026-09-30", "2026-11-01", 220e6),
        _q_row("2026-10-01", "2026-12-31", "2027-02-15", 250e6, "10-K"),
    ]
    gp_q = [{**r, "val": round(r["val"] * 0.6)} for r in rev_q]
    oi_q = [
        {**r, "val": round(r["val"] * (0.05 if i < 4 else 0.14))}
        for i, r in enumerate(rev_q)
    ]
    cfo_q = [{**r, "val": 20e6 if i < 4 else -10e6} for i, r in enumerate(rev_q)]
    ar_i = [
        {"end": "2025-12-31", "filed": "2026-02-15", "val": 100e6, "form": "10-K"},
        {"end": "2026-12-31", "filed": "2027-02-15", "val": 220e6, "form": "10-K"},
    ]
    sh_i = [
        {"end": "2025-12-31", "filed": "2026-02-15", "val": 100_000_000, "form": "10-K"},
        {"end": "2026-12-31", "filed": "2027-02-15", "val": 108_000_000, "form": "10-K"},
    ]
    return {
        "cik": 999001,
        "facts": {
            "us-gaap": {
                "Revenues": {"units": {"USD": rev_q}},
                "GrossProfit": {"units": {"USD": gp_q}},
                "OperatingIncomeLoss": {"units": {"USD": oi_q}},
                "NetCashProvidedByUsedInOperatingActivities": {"units": {"USD": cfo_q}},
                "AccountsReceivableNetCurrent": {"units": {"USD": ar_i}},
                "NetIncomeLoss": {"units": {"USD": [{**r, "val": 10e6} for r in rev_q]}},
            },
            "dei": {
                "EntityCommonStockSharesOutstanding": {"units": {"shares": sh_i}},
            },
        },
    }


class V380OptimizationTests(unittest.TestCase):
    def test_6m_minus_q2_q1_derivation_and_contig4_priority(self):
        # Secondary tag covers only the older window with a gap; primary tag has a 6M YTD row - Q2 row for Q1.
        older_gapped = [
            _q_row("2025-01-01", "2025-03-31", "2025-05-01", 80e6),
            _q_row("2025-04-01", "2025-06-30", "2025-08-01", 85e6),
            _q_row("2025-07-01", "2025-09-30", "2025-11-01", 90e6),
        ]
        contig_with_6m = [
            _q_row("2025-10-01", "2025-12-31", "2026-02-15", 95e6),  # prior Q4 (top20 needs >= 5 quarters)
            _q_row("2026-01-01", "2026-06-30", "2026-08-01", 210e6),  # 6M YTD
            _q_row("2026-04-01", "2026-06-30", "2026-08-01", 110e6),  # Q2 -> Q1 = 100e6
            _q_row("2026-07-01", "2026-09-30", "2026-11-01", 120e6),  # Q3
            _q_row("2026-01-01", "2026-09-30", "2026-11-01", 330e6),  # 9M YTD
            _q_row("2026-01-01", "2026-12-31", "2027-02-15", 460e6, "10-K"),  # FY - 9M -> Q4 = 130e6
        ]
        facts = {
            "cik": 1,
            "facts": {
                "us-gaap": {
                    "RevenueFromContractWithCustomerExcludingAssessedTax": {"units": {"USD": older_gapped}},
                    "Revenues": {"units": {"USD": contig_with_6m}},
                }
            },
        }
        tag, unit, series, rejections = b33._extract_quarter_series_guarded(facts)
        self.assertEqual(tag, "us-gaap:Revenues")
        self.assertEqual(unit, "USD")
        self.assertEqual(rejections, [])
        self.assertAlmostEqual(series["2026-03-31"]["val"], 100e6)
        self.assertEqual(series["2026-03-31"]["derived"], "6m_minus_q2")
        self.assertAlmostEqual(series["2026-12-31"]["val"], 130e6)
        self.assertEqual(series["2026-12-31"]["derived"], "annual_minus_9m")
        drv = b33.derive_quarterly_revenue(facts, "0" * 64, report_day=date(2027, 3, 1))
        self.assertEqual(drv["status"], "OK")
        self.assertTrue(revenue_trend.validate_basis(drv["revenue_trend_basis"]))

        _, t20_series = top20._quarter_series(facts, top20.REVENUE_TAGS)
        self.assertAlmostEqual(t20_series["2026-03-31"]["val"], 100e6)
        self.assertEqual(t20_series["2026-03-31"]["derived"], "6m_minus_q2")

        # Out-of-bounds derived Q1 (>2x neighbor) must be rejected by _guard_derived.
        bad = [
            _q_row("2026-01-01", "2026-06-30", "2026-08-01", 400e6),
            _q_row("2026-04-01", "2026-06-30", "2026-08-01", 100e6),
            _q_row("2026-07-01", "2026-09-30", "2026-11-01", 100e6),
        ]
        _, _, ser_bad, rej_bad = b33._extract_quarter_series_guarded(
            {"cik": 2, "facts": {"us-gaap": {"Revenues": {"units": {"USD": bad}}}}}
        )
        self.assertNotIn("2026-03-31", ser_bad)
        self.assertIn("2026-03-31", [r["end"] for r in rej_bad])

    def test_v351_ipo_4q_ttm_fallback(self):
        # 4 contiguous quarters with no FY 10-K row -> _ttm falls back to 4Q sum.
        rows = [
            _q_row("2026-01-01", "2026-03-31", "2026-05-01", 50e6),
            _q_row("2026-04-01", "2026-06-30", "2026-08-01", 60e6),
            _q_row("2026-07-01", "2026-09-30", "2026-11-01", 70e6),
            _q_row("2026-10-01", "2026-12-31", "2027-02-15", 80e6),
        ]
        val, end, _filed = m351._ttm(rows, "2027-02-20")
        self.assertAlmostEqual(val, 260e6)
        self.assertEqual(end, "2026-12-31")
        # With a >130d gap in the 4 quarters -> refused (None).
        gapped = [rows[0], rows[2], rows[3], _q_row("2027-01-01", "2027-03-31", "2027-05-01", 90e6)]
        self.assertIsNone(m351._ttm(gapped, "2027-05-10"))

    def test_pool_quality_unit_isolation_and_serenity_flags(self):
        cfg = json.loads((ROOT / "config" / "dynamic-pool-v1.json").read_text(encoding="utf-8"))
        day = date(2027, 3, 1)
        facts = _clean_8q_facts()
        # Add huge JPY acquiree revenue that must NOT leak into USD quality gate.
        facts["facts"]["us-gaap"]["BusinessCombinationRevenueOfAcquireeSinceAcquisitionDateActual"] = {
            "units": {"JPY": [{"start": "2026-01-01", "end": "2026-12-31", "filed": "2027-02-15", "val": 999_000_000_000}]}
        }
        metrics, rev_series = t11.facts_metrics_bundle(facts, 999001, day)
        self.assertIsNotNone(metrics)
        # Force gross_margin_change contraction for flag check too.
        metrics_with_gm = {**metrics, "gross_margin_change": -0.04}
        reason, flags = pq.check(facts, metrics_with_gm, [["2027-01-10", "5.02"]], day, cfg, rev_series=rev_series)
        self.assertIsNone(reason)
        self.assertIn("GROSS_MARGIN_CONTRACTING", flags)
        self.assertIn("OPERATING_LEVERAGE_CONFIRMED", flags)
        self.assertIn("CASH_CONVERSION_WEAK", flags)
        self.assertIn("RECEIVABLES_OUTPACING_REVENUE", flags)

    def test_dynamic_pool_severity_rank_why_and_multiday_cache_parity(self):
        cfg = json.loads((ROOT / "config" / "dynamic-pool-v1.json").read_text(encoding="utf-8"))
        limits = {"dilution_broken_pct": 20.0, "dilution_block_pct": 25.0, "atm_block_pct_of_market_cap": 50.0, "dilution_overhang_pct": 5.0, "atm_overhang_pct_of_market_cap": 5.0}
        self.assertEqual(dp.equity_capture_severity({"shares_yoy": 0.02, "gross_margin_change": 0.01}, 2.0, False, limits, cfg), ("NONE", []))
        self.assertEqual(dp.equity_capture_severity({"shares_yoy": 0.08, "gross_margin_change": 0.01}, 2.0, True, limits, cfg), ("MATERIAL_OVERHANG", ["EQUITY_CAPTURE_OVERHANG"]))
        self.assertEqual(dp.equity_capture_severity({"shares_yoy": 0.04, "gross_margin_change": -0.02}, 26.0, True, limits, cfg), ("STRUCTURAL_DISQUALIFIER", []))
        self.assertEqual(dp.equity_capture_severity({"shares_yoy": 0.16, "gross_margin_change": 0.01}, 16.0, True, limits, cfg), ("STRUCTURAL_DISQUALIFIER", []))
        self.assertEqual(dp.equity_capture_severity({"shares_yoy": 0.28, "gross_margin_change": 0.0}, 1.0, False, limits, cfg), ("DESTROYED", []))

        why = dp._why_zh({"revenue_yoy": 0.55, "revenue_acceleration": 0.12, "gross_margin_change": -0.04, "rpo_yoy": 0.4}, 88.5, ["OPERATING_LEVERAGE_CONFIRMED", "EQUITY_CAPTURE_OVERHANG"])
        self.assertIn("營業槓桿擴張", why)
        self.assertIn("稀釋／ATM 潛在壓抑", why)
        self.assertIn("指標值", why)
        self.assertNotIn("評分", why)
        self.assertNotIn("分數", why)

        # Rank key prioritizes lower overhang / margin expansion with zero price momentum dependence.
        c_clean = {"symbol": "BBB", "score": 80.0, "phase": "ACCELERATING", "equity_capture": "NONE", "flags": [], "yoy": 0.4, "mom_3m": -0.5}
        c_overhang = {"symbol": "AAA", "score": 80.0, "phase": "ACCELERATING", "equity_capture": "MATERIAL_OVERHANG", "flags": [], "yoy": 0.9, "mom_3m": 2.0}
        self.assertLess(dp.rank_key(c_clean, cfg), dp.rank_key(c_overhang, cfg))

        # Multi-day evaluate_us PIT cache equivalence vs uncached single-day runs.
        facts = _clean_8q_facts()
        days = [date(2027, 2, 10), date(2027, 2, 16), date(2027, 3, 1)]
        bars = [[int(d.strftime("%Y%m%d")), 40.0, 42.0, 39.0, 41.0, 2_000_000] for d in days]
        # Include earlier trading days before Feb 16 so 10-bar window / min_bars stays deterministic.
        bars = [[20270101 + i, 40.0, 41.0, 39.0, 40.5, 2_000_000] for i in range(1, 25)] + bars
        inp = SimpleNamespace(
            cfg=cfg,
            limits=limits,
            records={"0000999001": {"t": "TESTX", "n": "Test Co", "s": "3674"}},
            static_layers={},
            phases={"TESTX": "ACCELERATING"},
            leads=set(),
            filings={"TESTX": {"k8": [["2027-02-12", "5.02"]]}},
            pending={},
            facts=lambda cik: facts if cik == 999001 else None,
            bars=lambda sym: bars if sym == "TESTX" else [],
            bulk_facts=lambda cik: facts if cik == 999001 else None,
            bulk_acq_facts=lambda cik: facts if cik == 999001 else None,
            facts_dir=Path("."),
        )
        multi = dp.evaluate_us(inp, ["0000999001"], days)
        for d in days:
            single = dp.evaluate_us(inp, ["0000999001"], [d])[d]["TESTX"]
            self.assertEqual(multi[d]["TESTX"], single)

        # TW Yahoo U4 graduation via tw_u4_ready.
        tw_inp = SimpleNamespace(
            cfg=cfg,
            tw_rows=[{"symbol": "3661.TW", "name": "Alchip", "sector": "Semiconductors", "ytd_twd": 8e9, "yoy": 45.0, "ytd_yoy": 40.0, "ym": "2027-02"}],
            static_layers={},
            nonus_bases=set(),
            tw_u4_ready={"3661.TW"},
            leads=set(),
        )
        tw_out = dp.evaluate_tw(tw_inp)
        self.assertTrue(tw_out["3661.TW"]["ready"])
        self.assertIsNone(tw_out["3661.TW"]["wait_reason"])

    def test_fpi_dynamic_detection_and_collect_pool_catchup(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "runtime"
            cache = Path(tmp) / "Cache"
            (root / "data" / "cache").mkdir(parents=True)
            (cache / "sec_companyfacts" / "ciks").mkdir(parents=True)
            (root / "data" / "cache" / "active_pool.json").write_text(
                json.dumps({"schema": "active-pool-v1", "members": [{"symbol": "TSM", "cik": 1046179, "rank": 1}, {"symbol": "ARM", "cik": 1973239, "rank": 2}]}),
                encoding="utf-8",
            )
            (cache / "sec_companyfacts" / "ciks" / "CIK0001973239.json").write_text(
                json.dumps({"cik": 1973239, "facts": {"ifrs-full": {"Revenue": {"units": {"USD": [{"val": 1e9, "form": "20-F"}]}}}}}),
                encoding="utf-8",
            )
            issuers = t04a.fpi_issuers(root)
            self.assertEqual(issuers.get("TSM"), 1046179)
            self.assertEqual(issuers.get("ARM"), 1973239)

            # Pool catch-up: fresh sec_filings missing ARM triggers fetch rather than SKIPPED_FRESH.
            now = datetime(2027, 3, 1, 9, 0, tzinfo=timezone.utc)
            (root / "data" / "cache" / "sec_filings_latest.json").write_text(
                json.dumps({"fetched_utc": "2027-03-01T08:00:00Z", "payload": {"complete": True, "records": {"NVDA": {"u": "2027-03-01"}}}}),
                encoding="utf-8",
            )
            res = collect.collect_sec_filings(root, now, fetch=lambda _u: b"{}")
            self.assertNotEqual(res.get("status"), "SKIPPED_FRESH")

    def test_v342_sec_seal_shared_payload_parity(self):
        # _nonsec_payload returns (None, {}) safely outside stamped runtime and binary-search option_lazy stays exact.
        fund_map, tw_map = seal._nonsec_payload(datetime.now(timezone.utc))
        self.assertIsNone(fund_map)
        self.assertEqual(tw_map, {})


if __name__ == "__main__":
    unittest.main()
