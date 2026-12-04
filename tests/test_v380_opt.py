from __future__ import annotations
import json, sys, tempfile, unittest
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path: sys.path.insert(0, str(ROOT / "scripts"))
import bottleneck_top20_v3 as top20, dynamic_pool as dp, nonus_revenue_t04a as t04a, pool_quality as pq, revenue_trend, sec_core_b33 as b33, sec_universe_t11a as t11, v342_sec_seal as seal, v345_collect as collect, v351_metrics as m351  # noqa: E402

def _q_row(start: str, end: str, filed: str, val: float, form: str = "10-Q") -> dict:
    return {"start": start, "end": end, "filed": filed, "val": val, "form": form}

def _clean_8q_facts() -> dict:
    specs = (("2025-01-01","2025-03-31","2025-05-01",120e6,"10-Q"),("2025-04-01","2025-06-30","2025-08-01",130e6,"10-Q"),("2025-07-01","2025-09-30","2025-11-01",140e6,"10-Q"),("2025-10-01","2025-12-31","2026-02-15",160e6,"10-K"),("2026-01-01","2026-03-31","2026-05-01",180e6,"10-Q"),("2026-04-01","2026-06-30","2026-08-01",200e6,"10-Q"),("2026-07-01","2026-09-30","2026-11-01",220e6,"10-Q"),("2026-10-01","2026-12-31","2027-02-15",250e6,"10-K"))
    rev_q = [_q_row(*s) for s in specs]
    return {"cik": 999001, "facts": {"us-gaap": {
        "Revenues": {"units": {"USD": rev_q}},
        "GrossProfit": {"units": {"USD": [{**r, "val": round(r["val"] * 0.6)} for r in rev_q]}},
        "OperatingIncomeLoss": {"units": {"USD": [{**r, "val": round(r["val"] * (0.05 if i < 4 else 0.14))} for i, r in enumerate(rev_q)]}},
        "NetCashProvidedByUsedInOperatingActivities": {"units": {"USD": [{**r, "val": 20e6 if i < 4 else -10e6} for i, r in enumerate(rev_q)]}},
        "AccountsReceivableNetCurrent": {"units": {"USD": [{"end": "2025-12-31", "filed": "2026-02-15", "val": 100e6, "form": "10-K"}, {"end": "2026-12-31", "filed": "2027-02-15", "val": 220e6, "form": "10-K"}]}},
        "NetIncomeLoss": {"units": {"USD": [{**r, "val": 10e6} for r in rev_q]}},
    }, "dei": {"EntityCommonStockSharesOutstanding": {"units": {"shares": [{"end": "2025-12-31", "filed": "2026-02-15", "val": 100_000_000, "form": "10-K"}, {"end": "2026-12-31", "filed": "2027-02-15", "val": 108_000_000, "form": "10-K"}]}}}}}

class V380OptimizationTests(unittest.TestCase):
    def test_6m_minus_q2_q1_derivation_and_contig4_priority(self):
        older = [_q_row(s, e, f, v) for s, e, f, v in (("2025-01-01","2025-03-31","2025-05-01",80e6),("2025-04-01","2025-06-30","2025-08-01",85e6),("2025-07-01","2025-09-30","2025-11-01",90e6))]
        contig = [_q_row(s, e, f, v, fm) for s, e, f, v, fm in (("2025-10-01","2025-12-31","2026-02-15",95e6,"10-Q"),("2026-01-01","2026-06-30","2026-08-01",210e6,"10-Q"),("2026-04-01","2026-06-30","2026-08-01",110e6,"10-Q"),("2026-07-01","2026-09-30","2026-11-01",120e6,"10-Q"),("2026-01-01","2026-09-30","2026-11-01",330e6,"10-Q"),("2026-01-01","2026-12-31","2027-02-15",460e6,"10-K"))]
        facts = {"cik": 1, "facts": {"us-gaap": {"RevenueFromContractWithCustomerExcludingAssessedTax": {"units": {"USD": older}}, "Revenues": {"units": {"USD": contig}}}}}
        tag, unit, series, rejections = b33._extract_quarter_series_guarded(facts)
        self.assertEqual((tag, unit, rejections), ("us-gaap:Revenues", "USD", []))
        self.assertAlmostEqual(series["2026-03-31"]["val"], 100e6); self.assertEqual(series["2026-03-31"]["derived"], "6m_minus_q2")
        self.assertAlmostEqual(series["2026-12-31"]["val"], 130e6); self.assertEqual(series["2026-12-31"]["derived"], "annual_minus_9m")
        drv = b33.derive_quarterly_revenue(facts, "0" * 64, report_day=date(2027, 3, 1))
        self.assertEqual(drv["status"], "OK"); self.assertTrue(revenue_trend.validate_basis(drv["revenue_trend_basis"]))
        _, t20 = top20._quarter_series(facts, top20.REVENUE_TAGS)
        self.assertAlmostEqual(t20["2026-03-31"]["val"], 100e6); self.assertEqual(t20["2026-03-31"]["derived"], "6m_minus_q2")
        bad = [_q_row("2026-01-01","2026-06-30","2026-08-01",400e6), _q_row("2026-04-01","2026-06-30","2026-08-01",100e6), _q_row("2026-07-01","2026-09-30","2026-11-01",100e6)]
        _, _, ser_bad, rej_bad = b33._extract_quarter_series_guarded({"cik": 2, "facts": {"us-gaap": {"Revenues": {"units": {"USD": bad}}}}})
        self.assertNotIn("2026-03-31", ser_bad); self.assertIn("2026-03-31", [r["end"] for r in rej_bad])

    def test_v351_ipo_4q_ttm_fallback(self):
        rows = [_q_row(s, e, f, v) for s, e, f, v in (("2026-01-01","2026-03-31","2026-05-01",50e6),("2026-04-01","2026-06-30","2026-08-01",60e6),("2026-07-01","2026-09-30","2026-11-01",70e6),("2026-10-01","2026-12-31","2027-02-15",80e6))]
        val, end, _ = m351._ttm(rows, "2027-02-20"); self.assertAlmostEqual(val, 260e6); self.assertEqual(end, "2026-12-31")
        self.assertIsNone(m351._ttm([rows[0], rows[2], rows[3], _q_row("2027-01-01","2027-03-31","2027-05-01",90e6)], "2027-05-10"))

    def test_pool_quality_unit_isolation_and_serenity_flags(self):
        cfg, day, facts = json.loads((ROOT / "config/dynamic-pool-v1.json").read_text(encoding="utf-8")), date(2027, 3, 1), _clean_8q_facts()
        facts["facts"]["us-gaap"]["BusinessCombinationRevenueOfAcquireeSinceAcquisitionDateActual"] = {"units": {"JPY": [{"start": "2026-01-01", "end": "2026-12-31", "filed": "2027-02-15", "val": 999_000_000_000}]}}
        metrics, rev_series = t11.facts_metrics_bundle(facts, 999001, day); self.assertIsNotNone(metrics)
        reason, flags = pq.check(facts, {**metrics, "gross_margin_change": -0.04}, [["2027-01-10", "5.02"]], day, cfg, rev_series=rev_series)
        self.assertIsNone(reason)
        for f in ("GROSS_MARGIN_CONTRACTING", "OPERATING_LEVERAGE_CONFIRMED", "CASH_CONVERSION_WEAK", "RECEIVABLES_OUTPACING_REVENUE"): self.assertIn(f, flags)

    def test_dynamic_pool_severity_rank_why_and_multiday_cache_parity(self):
        cfg = json.loads((ROOT / "config/dynamic-pool-v1.json").read_text(encoding="utf-8"))
        limits = {"dilution_broken_pct": 20.0, "dilution_block_pct": 25.0, "atm_block_pct_of_market_cap": 50.0, "dilution_overhang_pct": 5.0, "atm_overhang_pct_of_market_cap": 5.0}
        for sy, gm, atm, has_atm, exp in ((0.02,0.01,2.0,False,("NONE",[])),(0.08,0.01,2.0,True,("MATERIAL_OVERHANG",["EQUITY_CAPTURE_OVERHANG"])),(0.04,-0.02,26.0,True,("STRUCTURAL_DISQUALIFIER",[])),(0.16,0.01,16.0,True,("STRUCTURAL_DISQUALIFIER",[])),(0.28,0.0,1.0,False,("DESTROYED",[]))):
            self.assertEqual(dp.equity_capture_severity({"shares_yoy": sy, "gross_margin_change": gm}, atm, has_atm, limits, cfg), exp)
        why = dp._why_zh({"revenue_yoy": 0.55, "revenue_acceleration": 0.12, "gross_margin_change": -0.04, "rpo_yoy": 0.4}, 88.5, ["OPERATING_LEVERAGE_CONFIRMED", "EQUITY_CAPTURE_OVERHANG"])
        for tok in ("營業槓桿擴張", "稀釋／ATM 潛在壓抑", "指標值"): self.assertIn(tok, why)
        for ban in ("評分", "分數"): self.assertNotIn(ban, why)
        self.assertLess(dp.rank_key({"symbol": "BBB", "score": 80.0, "phase": "ACCELERATING", "equity_capture": "NONE", "flags": [], "yoy": 0.4, "mom_3m": -0.5}, cfg),
                        dp.rank_key({"symbol": "AAA", "score": 80.0, "phase": "ACCELERATING", "equity_capture": "MATERIAL_OVERHANG", "flags": [], "yoy": 0.9, "mom_3m": 2.0}, cfg))
        facts, days = _clean_8q_facts(), [date(2027, 2, 10), date(2027, 2, 16), date(2027, 3, 1)]
        bars = [[20270101 + i, 40.0, 41.0, 39.0, 40.5, 2_000_000] for i in range(1, 25)] + [[int(d.strftime("%Y%m%d")), 40.0, 42.0, 39.0, 41.0, 2_000_000] for d in days]
        inp = SimpleNamespace(cfg=cfg, limits=limits, records={"0000999001": {"t": "TESTX", "n": "Test Co", "s": "3674"}}, static_layers={}, phases={"TESTX": "ACCELERATING"}, leads=set(),
                              filings={"TESTX": {"k8": [["2027-02-12", "5.02"]]}}, pending={}, facts=lambda c: facts if c == 999001 else None, bars=lambda s: bars if s == "TESTX" else [],
                              bulk_facts=lambda c: facts if c == 999001 else None, bulk_acq_facts=lambda c: facts if c == 999001 else None, facts_dir=Path("."))
        multi = dp.evaluate_us(inp, ["0000999001"], days)
        for d in days: self.assertEqual(multi[d]["TESTX"], dp.evaluate_us(inp, ["0000999001"], [d])[d]["TESTX"])
        tw_out = dp.evaluate_tw(SimpleNamespace(cfg=cfg, tw_rows=[{"symbol": "3661.TW", "name": "Alchip", "sector": "Semiconductors", "ytd_twd": 8e9, "yoy": 45.0, "ytd_yoy": 40.0, "ym": "2027-02"}], static_layers={}, nonus_bases=set(), tw_u4_ready={"3661.TW"}, leads=set()))
        self.assertEqual((tw_out["3661.TW"]["ready"], tw_out["3661.TW"]["wait_reason"]), (True, None))

    def test_fpi_dynamic_detection_and_collect_pool_catchup_and_seal_parity(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, cache = Path(tmp) / "runtime", Path(tmp) / "Cache"
            (root / "data/cache").mkdir(parents=True); (cache / "sec_companyfacts/ciks").mkdir(parents=True)
            (root / "data/cache/active_pool.json").write_text(json.dumps({"schema": "active-pool-v1", "members": [{"symbol": "TSM", "cik": 1046179, "rank": 1}, {"symbol": "ARM", "cik": 1973239, "rank": 2}]}), encoding="utf-8")
            (cache / "sec_companyfacts/ciks/CIK0001973239.json").write_text(json.dumps({"cik": 1973239, "facts": {"ifrs-full": {"Revenue": {"units": {"USD": [{"val": 1e9, "form": "20-F"}]}}}}}), encoding="utf-8")
            issuers = t04a.fpi_issuers(root); self.assertEqual((issuers.get("TSM"), issuers.get("ARM")), (1046179, 1973239))
            (root / "data/cache/sec_filings_latest.json").write_text(json.dumps({"fetched_utc": "2027-03-01T08:00:00Z", "payload": {"complete": True, "records": {"NVDA": {"u": "2027-03-01"}}}}), encoding="utf-8")
            self.assertNotEqual(collect.collect_sec_filings(root, datetime(2027, 3, 1, 9, 0, tzinfo=timezone.utc), fetch=lambda _u: b"{}").get("status"), "SKIPPED_FRESH")
        fund_map, tw_map = seal._nonsec_payload(datetime.now(timezone.utc))
        self.assertIsNone(fund_map); self.assertEqual(tw_map, {})

if __name__ == "__main__": unittest.main()
